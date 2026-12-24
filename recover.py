"""Qué hace el ejecutor cuando un paso no sale: lo recordado de otra vez, el rescate por su cuenta y la ayuda de la IA."""
import json
import re
import time

import ai
import core
import eyes
import gui
import ocr
import rescue
import screen
import term
import undo
import vm as vmlib

AI_STEP, AI_RUN = 2, 12      # consultas a la IA como mucho por paso y por práctica
UNSAVED_KEYS = {"alt+tab", "return", "enter", "space"}      # teclas que se prueban pero no se recuerdan (cambian de ventana o confirman)
RUNGS = {"mismo": "otro nombre del botón", "ventana": "la ventana de detrás (Alt+Tab)", "espera": "esperar un rato más",
         "lista": "subir y bajar por la lista", "menu": "abrir los menús", "escape": "Escape"}
CMD_STEPS = ("executa", "executa_error", "repeteix_fins")      # pasos cuyo primer dato es una orden de la terminal
CLICKS = {"clic_n": 1, "doble_clic_n": 1, "clic_dret_n": 2, "clic_text": 1, "doble_clic_text": 1, "clic_dret_text": 2}
LIST_TIME = 15      # segundos como mucho girando una lista en un sentido (el rescate entero, 75): que las demás se prueben
# (M75) lo que cerraría el Escape del rescate, si se pulsara: (lo que se le dice al alumno, el pronombre). A la IA, lo mismo
# salvo el título del `dins` (`SHUT_AI`)
SHUT = {"dins": ("delante está la ventana «{win}» del paso", "la"),
        "bar": ("delante hay una ventana con su barra de título", "la"),
        "buttons": ("delante hay un diálogo con botones de aceptar o cancelar", "lo"),
        "opened": ("delante hay una ventana que abrió la práctica", "la")}
SHUT_AI = {"dins": "delante está la ventana del paso, la de su «dins»"}
# los botones de un diálogo (aceptar, cancelar, una pregunta): con uno a la vista, Escape lo cancelaría o contestaría
_ANSWERS = {re.sub(r"[^a-z0-9]", "", ocr.fold(c)) for c in undo.CANCEL + undo.OK_WORDS + ("sí", "yes", "no")}


def _banned(text):
    """Lo que la IA no pulsa nunca: un botón de riesgo (`ai.risky`) o el que fuerza la salida de un programa que no
    responde (`ai.force_quit`, M82c)."""
    return ai.risky(text) or ai.force_quit(text)


class _Blocked(Exception):
    """En mitad del rescate ha salido una pantalla que es del alumno (una contraseña, un permiso): se deja de tocar."""


def _shift(a, b, box=None):
    """Cuánto ha cambiado la pantalla (o el rectángulo `box`) entre dos capturas, de 0 a 1 (1 si no se pueden comparar)."""
    if a == b:
        return 0.0
    try:
        return gui.changed(a, b, box)
    except Exception:  # noqa: BLE001
        return 1.0


def _moved(a, b):
    """True si algo ha cambiado de verdad entre dos capturas (no cuentan el cursor que parpadea ni el reloj)."""
    if a == b:
        return False
    try:
        return bool(gui.effect(a, b)["changed"])
    except Exception:  # noqa: BLE001
        return True


def _win_box(png, items, title):
    """La caja de la ventana del `dins` (la de `gui.window`), o None si no se ve."""
    try:
        return gui.window(png, items, title)
    except Exception:  # noqa: BLE001
        return None


def _in_box(it, b):
    x, y = it["x"] + it.get("w", 0) / 2, it["y"] + it.get("h", 0) / 2
    return b[0] <= x <= b[2] and b[1] <= y <= b[3]


def _work_box(png, items, win):
    """La caja de la ventana con la que se trabaja, para girar la rueda solo dentro de ella: la del `dins` (False si no
    se ve: lo de otra ventana no vale para el paso) o, sin `dins`, la de delante (`gui.front`); None si no se distingue
    ninguna (entonces, en toda la pantalla)."""
    if win:
        return _win_box(png, items, win) or False
    try:
        fr = gui.front(png, items)
    except Exception:  # noqa: BLE001
        fr = None
    return tuple(fr["box"]) if fr and fr.get("box") else None


def _win_front(png, items, title):
    """¿La ventana del `dins` es la de delante? True; False si no se ve o delante hay otra; None si no se sabe cuál está
    delante (`gui.front` no la distingue)."""
    b = _win_box(png, items, title)
    if not b:
        return False
    try:
        fr = gui.front(png, items)
    except Exception:  # noqa: BLE001
        fr = None
    if not fr or not fr.get("box"):
        return None
    if fr.get("title") and vmlib.norm(title) in vmlib.norm(fr["title"]):
        return True
    f = fr["box"]
    common = max(0, min(b[2], f[2]) - max(b[0], f[0])) * max(0, min(b[3], f[3]) - max(b[1], f[1]))
    both = (b[2] - b[0]) * (b[3] - b[1]) + (f[2] - f[0]) * (f[3] - f[1]) - common
    return common >= 0.7 * both      # las dos cajas son la misma ventana


class Recovery:
    """La parte del ejecutor que desatasca un paso. Se mezcla en `engine.Run`."""

    def run_action(self, action, marks=None):
        """Ejecuta una acción corta de las que puede proponer la IA (o de las recordadas)."""
        if self._stop:
            raise core.Stopped()      # tras «Parar» no se aplica ninguna, ni de la IA ni de la memoria
        m = re.match(r'^([a-z_]+)(?: "(.*)")?$', action)
        fn, arg = m.group(1), (m.group(2) or "").replace("$", "")
        if fn == "clic_marca":
            b = next((x for x in (marks or []) if str(x["n"]) == arg), None)
            if b:
                self.click(b["x"] + b["w"] / 2, b["y"] + b["h"] / 2)
        elif fn in ("clic_n", "doble_clic_n", "clic_dret_n"):      # el elemento número N de la lista que vio la IA
            el = (getattr(self, "_els", None) or {}).get(int(arg)) if arg.isdigit() else None
            if el:
                self.click(el["x"] + el["w"] / 2, el["y"] + el["h"] / 2, CLICKS[fn], fn == "doble_clic_n")
        elif fn in ("clic_text", "doble_clic_text", "clic_dret_text", "tecla", "espera"):
            self.step({"fn": fn, "a": [arg, "", ""]})
        elif fn == "igual":       # el texto del paso, aquí, se llama de otra manera
            self.swap[self.i] = arg
        elif fn == "roda":
            way, _, n = arg.partition(" ")
            self.step({"fn": "roda", "a": [way, n or "5", ""]})
        elif fn == "roda_n":      # la rueda sobre la lista del elemento N que vio la IA (ella elige la lista y el sentido)
            n, _, way = arg.partition(" ")
            el = (getattr(self, "_els", None) or {}).get(int(n)) if n.isdigit() else None
            if el:
                self.roll(el, -1 if way == "amunt" else 1)
        elif fn == "atras":       # lo deshace el programa con su lista cerrada (rectify.py), nunca la IA
            self.back_last()

    def roll(self, el, way):
        """El `roda_n` de la IA: la IA decide sobre qué lista (la del elemento `el`) y en qué sentido; cuánto, el programa.
        Si el paso busca un texto, se gira hasta que sale o la lista se acaba (`_wheel_find`); si no, 5 muescas. Nunca
        fuera de la ventana con la que se trabaja (la del `dins` o, si no se ve, la de delante): si `el` cae fuera (la tira
        de una terminal de detrás), se gira sobre las listas de dentro de esa ventana."""
        st = self.steps[self.i] if 0 <= self.i < len(self.steps) else {}
        win = self.subst(st.get("w") or "").strip() or None
        lk = self.look(fresh=True)
        box = _work_box(lk["png"], lk["items"], win)
        seen = bool(box)      # la ventana del `dins` (o, sin `dins`, la de delante) se ve
        box = box if box is not False else _work_box(lk["png"], lk["items"], None)
        spots = [(int(el["x"] + el["w"] / 2), int(el["y"] + el["h"] / 2))]
        if box and not _in_box(el, box):
            self.say("La IA ha elegido algo de otra ventana: giro la rueda sobre las listas de la ventana con la que trabajo.")
            spots = [(int(x), int(y)) for x, y, _ in rescue.scroll_points(lk["items"], self.machine().size(), None, box)]
        wanted = (self.swap.get(self.i) or self.subst(st["a"][0])).strip() if st.get("fn") in rescue.TEXT_STEPS else ""
        if not wanted:
            self._wheel(way, 5, spots[0])
            return
        old, end = self.win, time.time() + 2 * LIST_TIME
        self.win = win if seen else None      # `find` mira solo dentro de la ventana del `dins`
        try:
            for spot in spots:
                if time.time() > end or self._wheel_find(wanted, (way,), [spot], turns=8):
                    return
        finally:
            self.win = old

    def stable(self, action, els=None):
        """Lo que se recuerda de una acción que ha funcionado, o None si no se recuerda: un clic en un número se guarda con
        el texto de ese elemento (el número no vale otro día); ni Alt+Tab, ni teclas que confirman, ni clics en el
        indicador de una terminal (dependen del usuario y del equipo), ni textos de riesgo, ni esperas."""
        fn, _, arg = action.partition(" ")
        arg = arg.strip('"')
        if fn in ("clic_n", "doble_clic_n", "clic_dret_n"):
            el = (els or {}).get(int(arg)) if arg.isdigit() else None
            if not el or el["kind"] != "text":
                return None
            fn, arg = fn.replace("_n", "_text"), el["text"]
        if fn in ("clic_text", "doble_clic_text", "clic_dret_text"):
            bad = not arg or _banned(arg) or term.is_prompt(arg) or re.search(r"[>$#]\s*$", arg)
            return None if bad else f'{fn} "{arg}"'
        if fn == "tecla":
            return None if arg.strip().lower().replace(" ", "") in UNSAVED_KEYS else action
        return None if fn in ("espera", "reintenta", "clic_marca", "roda_n", "atras") else action      # (roda_n: el número)

    def mem_ok(self, action):
        """Una solución recordada solo se repite si pasa el mismo cerrojo que lo que propone la IA."""
        fn, _, arg = action.partition(" ")
        arg = arg.strip('"')
        if fn == "tecla":
            return ai.safe_key(arg)
        return not (fn in ("clic_text", "doble_clic_text", "clic_dret_text") and _banned(arg))

    def remembered(self, i, tried):
        """Aplica la solución que funcionó otra vez para este mismo paso (con su número: el mismo texto en otro paso no vale).
        True si ha hecho algo. Una que ya se aplicó y el paso sigue fallando se apunta, y a la segunda vez se olvida."""
        key = self.key(i)
        actions = core.mem_load().get(key)
        # (un archivo tocado a mano puede traer otra forma: solo vale una lista de textos)
        actions = [a for a in actions if isinstance(a, str) and a] if isinstance(actions, list) else []
        if not actions or self.on_pc():      # (en este ordenador no se repiten atajos de memoria)
            return False
        if "(memoria)" in tried:
            self.mem_failed(key, actions, tried)
            return False
        if screen.needs_student(self.look(fresh=True)["state"]):      # nunca se toca una pantalla del alumno con lo recordado
            return False
        actions = [a for a in actions if self.mem_ok(a)]
        if not actions:
            return False
        tried.append("(memoria)")
        self.note("Aplico la solución que funcionó la otra vez: " + ", ".join(actions))
        for a in actions:
            try:
                self.run_action(a)
            except core.Stopped:
                raise
            except Exception:  # noqa: BLE001
                pass
        self.sleep(1)
        return True

    def mem_failed(self, key, actions, tried):
        """La solución recordada se aplicó y el paso falló igual: se apunta (una vez por intento) y a la segunda se olvida."""
        if "(memoria falló)" in tried:
            return
        tried.append("(memoria falló)")
        path = core.MEM / "soluciones-fallos.json"
        try:
            fails = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            fails = {}
        fails = fails if isinstance(fails, dict) else {}
        old = fails.get(key) if isinstance(fails.get(key), dict) else {}
        n = (old.get("n") or 0) + 1 if old.get("actions") == actions else 1      # si la solución es otra, se empieza de cero
        if n >= 2:
            fails.pop(key, None)
            data = core.mem_load()
            data.pop(key, None)
            self.write_mem("soluciones.json", data)
            # y la trampa de ese paso (rectify.py): las dos salieron de la misma vez. En esta pasada se sigue esquivando
            # el sitio malo: quitarlo ahora de `self.avoid` haría el mal clic enseguida
            traps = self._traps_file()
            if traps.pop(key, None) is not None:
                self.write_mem("evitar.json", traps)
            self.note("La solución que recordaba para este paso ha fallado dos veces: la olvido.")
        else:
            fails[key] = {"actions": actions, "n": n}
        self.write_mem("soluciones-fallos.json", fails)

    def write_mem(self, name, data):
        try:
            core.MEM.mkdir(parents=True, exist_ok=True)
            (core.MEM / name).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass

    # ---------------------------------------------------------------- rescate de un paso que no encuentra su texto

    def unstick(self, i, tried):
        """Un paso no encuentra su texto: prueba, de lo más inocente a lo más atrevido, a dejarlo a la vista.

        True si lo ha conseguido y hay que repetir el paso. Cada prueba se comprueba sola (¿se ve ahora el texto?) y,
        si no sirve, se deshace. Lo que ha funcionado queda en `tried` (para recordarlo) y en los avisos del informe."""
        st = self.steps[i]
        rungs = rescue.ladder(st["fn"])
        wanted = (self.swap.get(i) or self.subst(st["a"][0])).strip()
        if not rungs or not wanted or "(rescate)" in tried:
            return False
        tried.append("(rescate)")
        m, extra, skip, nice = self.machine(), [], None, {}
        win = self.subst(st.get("w") or "").strip() or None      # con `dins`, solo vale lo que salga dentro de esa ventana
        picky = st["fn"] != "espera_text"      # los pasos que pulsan: un acierto flojo o un sitio malo no está «a la vista»
        if st["fn"] == "espera_text" and i > 0 and self.steps[i - 1]["fn"] == "executa":
            cmd = (self.last_out or {}).get("cmd")      # la orden recién escrita no cuenta como «ya ha salido el texto»
            skip = cmd if cmd and len(cmd) > 8 else None

        def look(wait=0.0, first=False):
            """Lee la pantalla: (el texto con el que seguir —el buscado u otro que dice lo mismo— o None, lo leído).
            La primera lectura es la doble (a tamaño real y ampliada): lo que una no ve, a veces lo lee la otra."""
            if wait:
                self.sleep(wait)
            self.screen = self.awake()
            items = (ocr.read_union if first else ocr.read)(self.screen)
            if skip:
                items = [it for it in items if not vmlib.shows_command([it], skip)]
            if not first and secret(items):      # en mitad del rescate ha salido algo del alumno: no se toca nada más
                raise _Blocked()
            mine = inside(items)
            if any(not (picky and (h.get("loose") or self.avoided(i, h))) for h in ocr.find_all(mine, wanted) if h["rank"] < 5):
                return wanted, items
            hit = rescue.same(wanted, mine, extra)
            if hit:
                nice[hit[0]] = hit[1]      # el lector puede haber pegado las palabras: para contarlo se usa el nombre limpio
            return (hit[0] if hit else None), items

        def inside(items):
            """Lo leído que cuenta: con `dins`, solo lo que está dentro de esa ventana (en otra no es lo que pide el paso)."""
            if not win:
                return items
            b = _win_box(self.screen, items, win)
            return [it for it in items if _in_box(it, b)] if b else []

        def found(text, how, action=None):
            if text != wanted:
                self.swap[i] = text
                tried.append(f'igual "{text}"')
                how = how.replace(f"«{text}»", f"«{nice.get(text, text)}»")
                how += f" (En el código pone «{wanted}»; en esta máquina se llama «{nice.get(text, text)}».)"
            if action:
                tried.append(action)
            self.note(how)
            return True

        def secret(items):
            """La pantalla pide una contraseña o un permiso: eso lo contesta el alumno, nunca el rescate."""
            return (vmlib.is_locked(items) or vmlib.asks_admin(items) or rescue.asks_auth(items)
                    or vmlib.asks_password(items, self.floor())
                    or screen.needs_student(screen.state(self.screen, items, self.os_kind(), m.size())))

        text, items = look(first=True)
        if secret(items):
            if getattr(self, "_secret_asked", None) == i:      # ya se le pidió en este paso y sigue ahí: el paso falla sin tocar nada
                return False
            self._secret_asked = i
            if vmlib.is_locked(items) or vmlib.asks_admin(items):
                self.guard()
            else:      # la escribe el alumno: se le espera mirando, sin que tenga que pulsar nada

                def gone():
                    self.screen = self.awake()
                    return not secret(ocr.read(self.screen))
                self.wait_student("La máquina está pidiendo una contraseña: escríbela tú en ella (o cancela). Sigo sola.", gone)
            tried.remove("(rescate)")      # resuelto eso, el paso se repite y, si hace falta, se puede rescatar de verdad
            return True
        if text == wanted:      # ya está a la vista (la pantalla tardó): basta con repetir el paso
            return True
        self.say(f"No veo «{wanted}». Pruebo a encontrarlo de otra manera…", "warn")

        # 1. el mismo botón con otro nombre o en otro idioma
        if not text and st["fn"] != "espera_text" and len(wanted) <= 60:
            asked = [q.strip() for q in wanted.split("|") if q.strip()]
            extra = [n for q in asked for n in eyes.translate(q) if vmlib.norm(n) not in map(vmlib.norm, asked)]
            hit = rescue.same(wanted, inside(items), extra) if extra else None
            if hit:
                text, nice[hit[0]] = hit
        if text:
            return found(text, "El botón está en pantalla con otro nombre: uso ese. Si no era lo mismo, corrige el paso.")

        # 2. está en la ventana de detrás. Con `dins`: si esa ventana ya está delante, lo que falta no está en otra (estará
        # más arriba o más abajo); y tras Alt+Tab solo vale si delante ha quedado ESA ventana
        if "ventana" in rungs and not (win and _win_front(self.screen, items, win)):
            self.say("Miro en la ventana de detrás (Alt+Tab)…")
            before, sent = self.screen, getattr(m, "last_input", None)
            m.key("alt+Tab")
            text, now = look(1.3)
            if text and win and _win_front(self.screen, now, win) is False:
                self.say(f"Delante ha quedado otra ventana, no «{win}»: vuelvo a la de antes.")
                text = None
            if text:
                return found(text, f"«{text}» no estaba a la vista y ha aparecido al cambiar de ventana con Alt+Tab (estaba en la "
                                   "ventana de detrás, o algo la tapaba). Conviene que el paso anterior deje delante la ventana correcta.",
                             '(tecla "alt+Tab")')
            m.key("alt+Tab")
            self.sleep(1.2)
            back = vmlib.changed_share(before, m.screenshot()) <= 0.03
            if back:      # (M85) de ida y vuelta y delante lo mismo de antes: no ha abierto nada (rectify.snap_keep)
                self.snap_keep(sent)
            if win and not back:      # no ha vuelto la de antes: no se toca nada más
                self.note(f"Después de mirar con Alt+Tab no ha vuelto delante la ventana de antes; no sigo probando. "
                          f"Deja delante «{win}» y repite el paso.")
                return False

        # 3. puede que la orden aún no haya acabado: se espera otra vez lo mismo (entre 10 y 90 segundos)
        if "espera" in rungs:
            try:
                more = min(max(float(str(st["a"][1]).replace(",", ".") or 60), 10), 90)
            except ValueError:
                more = 60
            self.say(f"Espero {int(more)} s más, por si aún no ha terminado…")
            if self.locate(wanted, 1, more, skip_cmd=skip):
                return found(wanted, f"«{wanted}» ha tardado en salir más de lo que decía el paso: he esperado otra vez. "
                                     "Sube el tiempo de ese espera_text.")

        # 4. está más abajo o más arriba en la lista
        if "lista" in rungs:
            # cuánto girar de cada vez: que lo de antes y lo de después se solapen, para no saltarse nada
            linux = m.os_kind() != "windows"
            notch, looks = (3, 12) if linux else (max(5, round(m.size()[1] / 150)), 8)
            end = time.time() + 75
            text, items = look()
            if text:
                return found(text, f"«{text}» ha aparecido al volver a mirar la pantalla.")
            # solo sobre las listas de la ventana con la que se trabaja (nunca sobre otra, y menos sobre una terminal de detrás)
            box = _work_box(self.screen, items, win)
            for x, y, left in (rescue.scroll_points(items, m.size(), self.last_point, box) if box is not False else ()):
                m.move(x, y)
                self.sleep(1.2)      # que salga ya el cartelito del ratón, si lo hay, y no se confunda con un movimiento
                for way, name, word in ((1, "bajando", "avall"), (-1, "subiendo", "amunt")):
                    moved, stop = 0, min(end, time.time() + LIST_TIME)
                    for _ in range(looks):
                        if time.time() > stop:      # una lista larguísima: ni toda la tarde aquí ni sin probar las demás
                            break
                        before = m.screenshot()
                        m.scroll(x, y, way * notch)
                        self.sleep(0.7)
                        if vmlib.changed_share(before, m.screenshot()) < 0.003:      # no se mueve: no hay lista o se ha acabado
                            break
                        text, now = look()
                        if not text and rescue.same_rows(items, now, left, m.size()[0]):      # los textos siguen en su sitio
                            break
                        items = now
                        if not moved:
                            self.say(f"Lo busco {name} en la lista…")
                        moved += notch
                        if text:
                            self.last_point = (x, y)      # para que un «roda» recordado gire sobre la misma lista
                            return found(text, f"«{text}» no estaba a la vista: lo he encontrado {name} en la lista. "
                                               "Añade antes un paso «roda» para que no haga falta buscarlo.", f'roda "{word} {moved}"')
                    if moved:
                        m.scroll(x, y, -way * moved)      # se deja la lista donde estaba
                        self.sleep(0.7)

        # 5. es una entrada de un menú que está cerrado
        if "menu" in rungs:
            text, items = look()
            if text:
                return found(text, f"«{text}» ha aparecido al volver a mirar la pantalla.")
            bar = rescue.menu_bar(items)
            if bar:
                self.say("Lo busco dentro de los menús de la ventana…")
                before = self.screen
                for name, x, y in bar[:8]:
                    m.click(x, y)
                    text, _ = look(0.8)
                    if text:
                        return found(text, f"«{text}» está dentro del menú «{name.capitalize()}»: lo he abierto antes. "
                                           "Añade al código un clic_text con ese menú.", f'clic_text "{name}"')
                    m.click(x, y)      # volver a pulsar el nombre cierra el menú
                    self.sleep(0.5)
                if vmlib.changed_share(before, m.screenshot()) > 0.03:      # al pulsar se ha puesto delante otra ventana
                    m.key("alt+Tab")
                    self.sleep(1.2)

        # 6. algo lo tapa. Escape no se puede deshacer y cierra lo que esté delante: solo se pulsa si eso puede ser algo que
        # tapa (un menú, un aviso sin barra ni botones) o no se reconoce nada; si es una ventana o un diálogo de la práctica,
        # lo decide la IA, que tiene `atras` (M75; segundo añadido, M). Con el alumno delante se le ofrece, avisándole
        if "escape" in rungs:
            text, items = look()
            if text:
                return found(text, f"«{text}» ha aparecido al volver a mirar la pantalla.")
            if secret(items):      # no se cierra con Escape una ventana que pide contraseña: el paso falla y ya está
                return False
            risk = self.escape_risk(items, win)
            what, it = SHUT[risk] if risk else ("", "")
            what = what.format(win=win)
            if self.onfail == "ask":
                self._offer_escape = i
                if risk:      # (detrás de lo que ya haya apuntado rectificar para esa tarjeta, que se queda)
                    old = self.__dict__.get("_why_extra")
                    self._why_extra = (i, (old[1] if old and old[0] == i else "") + f" (Ojo: {what}: si pulsas «Pulsar "
                                       "Escape y reintentar», puede cerrarse y perderse lo que tenga.)")
                return False
            if risk:
                tried.append(f"(sin escape: {SHUT_AI.get(risk, what)})")      # (la IA lo sabrá: `tried_text`)
                self.say(f"No pulso Escape: {what} y podría cerrar{it}.")
                return False
            self.say("Pulso Escape por si algo lo tapa…")
            before, sent = self.screen, getattr(m, "last_input", None)
            m.key("Escape")
            text, _ = look(1.2)
            if vmlib.changed_share(before, self.screen) <= 0.03:      # (M85) no ha cambiado nada: no ha cerrado ni abierto nada
                self.snap_keep(sent)
            if text:
                return found(text, f"Algo tapaba «{text}» (un aviso o un menú abierto): lo he cerrado con Escape. Repasa las capturas de ese punto.",
                             'tecla "Escape"')
        return False

    def escape_risk(self, items, win):
        """Qué cerraría el Escape del rescate en la pantalla de ahora (`self.screen`, leída en `items`), o "" si lo de delante
        puede ser algo que tapa (un menú, un desplegable, un aviso sin barra ni botones) o no se reconoce ninguna ventana:
        "dins" (delante está la ventana del `dins` del paso), "buttons" (a la vista hay botones de aceptar, cancelar o de una
        pregunta: un diálogo o una hoja de Propiedades, que Escape cancelaría; se miran en toda la pantalla, por si
        `gui.front` se equivoca), "bar" (lo de delante tiene barra de título propia: es una ventana, `undo.own_bar`) u
        "opened" (lo de delante ya estaba delante después de la última acción del guion, la foto de rectify.py: lo abrió la
        práctica). M75; segundo añadido, M y N.
        Revisión 3: un menú no cambia la ventana de delante. Si lo de delante es el MENÚ que abrió la última acción del
        guion (lo natural de un clic derecho, F) y sigue abierto, Escape lo cierra a él solo: ni el `dins`, ni la barra ni
        los botones de la ventana de detrás cuentan. Con una caja pequeña sin barra delante, solo cuentan sus botones. Y
        "opened" solo si esa ventana no estaba ya delante ANTES de la última acción."""
        png = self.screen
        snap = self._snaps().get(self.cur)
        if self._menu_open(snap, png, items):
            return ""
        if win and _win_front(png, items, win):
            return "dins"
        try:
            fr = gui.front(png, items)
        except Exception:  # noqa: BLE001  (sin imagen de verdad o sin ventana clara: no se reconoce nada delante)
            fr = None
        box = tuple(fr["box"]) if fr and fr.get("box") else None
        bar = bool(box) and undo.own_bar(items, png, box)
        w, h = self.machine().size()
        small = bool(box) and not bar and undo._area(box) < undo.MENU_MAX * w * h      # un menú o un desplegable delante
        if any(re.sub(r"[^a-z0-9]", "", ocr.fold(it["text"])) in _ANSWERS and (not small or _in_box(it, box)) for it in items):
            return "buttons"
        if not box:
            return ""
        if bar:
            return "bar"
        after = snap.get("after") if snap else None
        if after is not None:
            fa = self._front_of(after, items if after == png else None)
            fb = self._front_of(snap["png"]) if snap.get("png") is not None else None
            if undo._same(fa, {"box": box}) and not undo._same(fb, {"box": box}):
                return "opened"
        return ""

    def _menu_open(self, snap, png, items):
        """¿Lo de delante es el menú que abrió la acción de la última foto (de este paso o de los 4 de antes) y sigue
        abierto? Se mide como `atras` (`rectify.back_last`): el efecto con las dos capturas de la foto y si sigue ahí con
        la pantalla de ahora. Un menú dentro de una hoja que ya estaba con sus botones a la vista no es "menu" (`undo.kind`)."""
        if not snap or not self._snap_near(snap, self.i):
            return False
        own = self._own_effect(snap)
        if not own or own["kind"] != "menu" or own.get("bar"):
            return False
        # (revisión 4) solo lo natural de un clic derecho (F) o lo que abrió un acierto flojo; nunca una caja con barra propia
        # (un diálogo con su título y su ✕, aunque `undo.kind` lo lea como menú) ni, salvo tras un clic derecho, lo que
        # `gui.front` ve como una ventana nueva delante: con acierto firme no se cierra nada por su cuenta (regla M)
        fn = str(snap.get("action") or "").split(" ", 1)[0] if snap.get("fn") == "ia" else str(snap.get("fn") or "")
        right = fn.startswith("clic_dret")
        if not right and not self._weak(snap, own):
            return False
        fr = self._front_of(png, items)
        frbox = tuple(fr["box"]) if fr and fr.get("box") else None
        if frbox and not undo._same(fr, own.get("fb")) and (not right or undo.own_bar(items, png, frbox)):
            return False
        if own.get("box") and undo.own_bar(items, png, tuple(own["box"])):
            return False
        return self._still_open(own, {"png": png, "items": items})

    def try_unstick(self, i, tried):
        if self.on_pc():
            return False      # en este ordenador no se prueban atajos ni se cambia de ventana: se pregunta al alumno
        try:
            return self.unstick(i, tried)
        except core.Stopped:
            raise
        except _Blocked:
            self.guard()      # ha salido algo del alumno en mitad del rescate: se le espera y se repite el paso
            return True
        except Exception as e:  # noqa: BLE001
            self.say(f"No he podido probar otras maneras: {e}", "warn")
            return False

    # ---------------------------------------------------------------- la IA

    def elements(self, lk):
        """Lo que se ve, numerado, para la IA: los textos (lectura doble) y los iconos sin texto, cada uno con dónde está
        («ventana X», «barra de tareas», «escritorio…»). Devuelve (lista, imagen con esos números dibujados o None)."""
        png, m = lk["png"], self.machine()
        items = ocr.read_union(png)
        try:
            front = gui.front(png, items)
        except Exception:  # noqa: BLE001
            front = None
        w, h = m.size()

        def where(x, y):
            if front and front["box"][0] <= x <= front["box"][2] and front["box"][1] <= y <= front["box"][3]:
                return f"ventana «{front['title'][:30]}»" if front.get("title") else "ventana de delante"
            if self.os_kind() == "windows" and y > self.floor():
                return "barra de tareas"
            return "barra superior" if self.os_kind() != "windows" and y < 0.035 * h else "escritorio o ventana de detrás"

        texts = [it for it in items if it["text"].strip() and (len(it["text"].strip()) > 1 or it["text"].strip().isalnum())]
        inside = lambda it: bool(front) and front["box"][0] <= it["x"] <= front["box"][2] and front["box"][1] <= it["y"] <= front["box"][3]  # noqa: E731
        texts = sorted(texts, key=lambda it: not inside(it))[:100]      # lo de la ventana de delante, primero
        try:
            icons = vmlib.icon_boxes(png, items)[:25]
        except Exception:  # noqa: BLE001  (sin imagen de verdad no hay iconos)
            icons = []
        rows = [("text", it["text"].strip(), it["x"], it["y"], it["w"], it["h"]) for it in texts]
        rows += [("icon", "", b["x"], b["y"], b["w"], b["h"]) for b in icons]
        rows.sort(key=lambda r: (round(r[3] / 12), r[2]))      # de arriba abajo y de izquierda a derecha
        els = [{"n": n, "kind": k, "text": t, "where": where(x + bw / 2, y + bh / 2), "x": x, "y": y, "w": bw, "h": bh}
               for n, (k, t, x, y, bw, bh) in enumerate(rows, 1)]
        try:
            image = None if self.on_pc() else vmlib.draw_marks(png, els)
        except Exception:  # noqa: BLE001
            image = None
        return els, image, front

    def tried_text(self, i, tried):
        """Lo ya probado, para que la IA no lo repita: lo que dice `tried` y lo que probó solo el rescate."""
        out = [t for t in tried if not t.startswith("(")]
        out += ["la IA ya propuso " + t[5:-1] for t in tried if t.startswith("(ia: ")]
        for t in tried:      # lo que apunta rectificar (rectify.py) y el motivo de una respuesta que no valía
            if t.startswith("(ia rechazada: "):
                out.append("tu respuesta anterior no se podía hacer: " + t[15:-1])
            elif t.startswith("(ia deshecha: "):      # (solo la clase, «un diálogo»: lo leído en la pantalla va en lo visto)
                act, _, que = t[14:-1].partition(" | ")
                out.append(f"tu acción anterior ({act}) abrió {que or 'algo'}, que no tocaba; el programa lo ha cerrado")
            elif t.startswith("(memoria deshecha: "):      # (S5c-10: rectify, lo recordado de otro día, ya olvidado)
                act, _, que = t[19:-1].partition(" | ")
                out.append(f"la solución recordada de otra vez ({act}) abrió {que or 'algo'}, que no tocaba; el programa "
                           "lo ha cerrado y la ha olvidado")
            elif t.startswith("(ia atras: "):      # (rectify.back_last: solo la clase; el título va en lo visto)
                out.append(f"pediste atras y el programa ya ha cerrado {t[11:-1]}, sin aceptar nada")
            elif t.startswith("(el paso "):
                out.append(t[1:-1])
            elif t.startswith("(sin escape: "):      # (M75: lo de delante es de la práctica; el título va en lo visto)
                out.append(f"el rescate NO ha pulsado Escape: {t[13:-1]}, que Escape podría cerrar (si sobra, pide atras)")
        if "(rescate)" in tried:
            no_esc = any(t.startswith("(sin escape: ") for t in tried)
            rungs = [RUNGS[r] for r in rescue.ladder(self.steps[i]["fn"]) if r in RUNGS and not (no_esc and r == "escape")]
            out.append("el rescate automático ya probó: " + ", ".join(rungs))
        if "(memoria)" in tried:
            out.append("la solución que se recordaba de otra vez")
        return out

    def ai_context(self, i):
        """Lo que se le cuenta a la IA además de la pantalla, la parte de confianza: la ficha de la práctica, dónde está el
        paso, qué se esperaba y lo que el programa ya ha comprobado. La ficha va siempre la primera. (Nada leído de la
        pantalla ni escrito por la IA: eso va en `ai_seen`, dentro de la valla.)"""
        want = self.expect(i)
        known = []
        out = self.last_out if isinstance(self.last_out, dict) else None
        if out and self.last_kind == "orden":
            known.append(f"la última orden fue «{str(out.get('cmd', ''))[:80]}» y " + (
                "el indicador de la terminal ha vuelto" if out.get("back") else "el indicador de la terminal NO ha vuelto"))
        rows = [self.review_brief(), self.story(i, "head")]
        rows += [f"Lo que se esperaba ver: {want['expect']}"] if want["expect"] else []
        rows += [f"El error «{want['must_fail']}» se busca a propósito: que salga es lo correcto"] if want["must_fail"] else []
        rows += ["Lo que el programa ya ha comprobado: " + "; ".join(known)] if known else []
        if self.steps[i]["fn"] == "repeteix_fins":
            rows.append("Este paso ya es un bucle: el programa YA ha repetido la orden varias veces, esperando entre intentos "
                        "(el error dice cuántas veces, en cuántos segundos y qué ha ido saliendo). No contestes «reintenta» "
                        "ni «espera»: repetirla otra vez no arregla nada.")
        return "\n\n".join(r for r in rows if r)

    def ai_seen(self, i, front):
        """Lo que se le cuenta a la IA y sale de la pantalla o de la propia IA (el título de la ventana de delante lo lee
        el OCR; los avisos de los pasos anteriores pueden traer lo que dijo la IA): va dentro de la valla, como datos."""
        rows = [self.story(i, "past")]
        if front and front.get("title"):
            rows.append(f"Título de la ventana de delante (leído por el programa, puede estar mal): «{front['title'][:60]}»")
        return "\n".join(r for r in rows if r)

    def ai_help(self, i, error, tried):
        """Pide a la IA una acción para desatascar el paso. True si ha hecho algo y hay que reintentar el paso.

        Máximo 2 consultas por paso y 12 por práctica. Con todos los cerrojos: se mira de nuevo la pantalla antes de ejecutar
        nada (si es del alumno, se le espera); solo teclas seguras; ningún clic en un texto de riesgo; ante una contraseña
        o un permiso, `pide_alumno`. Mientras se ejecuta lo que propone, `by_ai` es True (así no se acepta ningún aviso
        de administrador). En este ordenador no decide nada la IA."""
        if self.on_pc() or not ai.ready():
            return False      # una IA no decide teclas ni clics en este ordenador, ni recibe su pantalla: solo en las máquinas
        calls = self.__dict__.setdefault("_ai_calls", {})
        if calls.get(i, 0) >= AI_STEP:
            return False
        if sum(calls.values()) >= AI_RUN:
            if not self.__dict__.get("_ai_full"):
                self._ai_full = True
                self.note(f"Ya he consultado a la IA {AI_RUN} veces en esta práctica: no la llamo más (si no, se acaba el cupo del día).")
            return False
        rest = ai.resting()      # sin cupo: ni se mira la pantalla ni se pregunta, y se dice una sola vez
        if rest:
            return self.ai_rest(rest)
        try:
            lk = self.look(fresh=True)
            if screen.needs_student(lk["state"]):      # no se le pregunta a la IA por lo que tiene que hacer el alumno
                self.wait_student(lk["state"].get("why") or "La máquina necesita que hagas algo en ella.")
                return True
            els, image, front = self.elements(lk)
        except core.Stopped:
            raise
        except Exception:  # noqa: BLE001
            return False
        if not els:
            return False      # pantalla negra o sin nada que leer: no hay nada que enseñarle a la IA (y cada consulta gasta cupo)
        by_n = self._els = {e["n"]: e for e in els}      # (run_action busca ahí el elemento que elija la IA)
        nxt = [self.safe_line(s) for s in self.steps[i + 1:i + 6]]
        context, seen, extra = self.ai_context(i), self.ai_seen(i, front), []
        r = self.__dict__.get("_rect")
        if r and r["k"] == i:      # rectificando ese paso (rectify.py): lo que ha pasado, lo leído siempre dentro de la valla
            error, more, before = self.rect_query(i, error, tried)
            context, seen = f"{context}\n\n{more}", f"{before}\n{seen}"
            extra = ["el clic de la primera vez (está en «Lo que ha pasado»): no lo repitas"]
        undone = self.__dict__.pop("_undone_seen", "")
        if undone and any(t.startswith(("(ia deshecha: ", "(ia atras: ", "(memoria deshecha: ")) for t in tried):      # el título de lo que abrió, DENTRO de la valla
            seen = f"{ai.mask(undone, self.hidden())}\n{seen}".strip()
        while True:      # una respuesta que no se puede hacer se le cuenta (con su motivo) en la consulta siguiente del paso
            calls[i] = calls.get(i, 0) + 1
            self.say("Pregunto a la IA qué hacer…")
            fn, arg, who = self.cancellable(ai.advise, self.safe_line(self.steps[i]), error, nxt,
                                            [e["text"] for e in els if e["text"]], self.tried_text(i, tried) + extra, image, 0,
                                            self.hidden(), context=context, elements=els, seen=seen)
            if ai.small and not self.__dict__.get("_ai_small_said"):      # los listos sin cupo hoy: una vez por práctica
                self._ai_small_said = True
                self.say("Hoy ya se ha gastado el cupo gratis de los modelos más listos de Gemini; sigo con el pequeño "
                         "(acierta menos). Se renueva a las 09:00.", "info")
            if ai.thought:
                self.say(f"La IA piensa: {ai.thought}", "ia")
            if fn == "atras":      # (revisión 3) si no hay nada que cerrar sin riesgo, se le cuenta en otra consulta del paso
                action = fn + (f' "{arg}"' if arg else "")
                self.note(f"IA ({who}): {action}")
                n = len(tried)
                if self.ai_do(i, fn, arg, action, tried, lk, by_n, who):
                    return True
                if not any(t.startswith("(ia rechazada: atras") for t in tried[n:]) \
                        or calls[i] >= AI_STEP or sum(calls.values()) >= AI_RUN:
                    return False      # (lo que no se ha podido cerrar ya lo ha dicho su tarjeta)
                continue
            if fn:
                break
            rest = ai.resting()
            if rest:
                return self.ai_rest(rest)
            self.say(f"La IA no ha ayudado: {who}.", "warn")
            why = ai.refused
            if not why:
                return False
            tried.append(f"(ia rechazada: {why})")
            if calls[i] >= AI_STEP or sum(calls.values()) >= AI_RUN:
                return False
        if fn in ("reintenta", "espera") and self.steps[i]["fn"] == "repeteix_fins":
            calls[i] = max(calls[i], AI_STEP)      # el paso ya lo ha repetido solo: como un «no sé», y no se vuelve a preguntar
            self.say("La IA solo propone repetirlo, y el paso ya lo ha repetido varias veces: sigo sin ella.", "info")
            return False
        el = by_n.get(int(arg)) if fn.endswith("_n") and arg.isdigit() else None
        action = fn + (f' "{arg}"' if arg else "")
        self.note(f"IA ({who}): " + (f"{fn.replace('_n', '').replace('_', ' ')} en «{el['text'] or 'un icono'}»" if el else action))
        return self.ai_do(i, fn, arg, action, tried, lk, by_n, who)

    def ai_rest(self, why):
        """La IA no tiene cupo: se dice una sola vez en la práctica (no en cada paso que falla). Devuelve False."""
        if not self.__dict__.get("_ai_rest_said"):
            self._ai_rest_said = True
            self.say(f"La IA no tiene cupo ahora mismo ({why}): no le pregunto mientras dure.", "warn")
        return False

    def ai_do(self, i, fn, arg, action, tried, lk, by_n, who):
        """Lo que propone la IA, pasado por el cerrojo y ejecutado. True si hay que repetir el paso."""
        if fn in ("no_se", "salta"):
            return False
        if fn == "pide_alumno":
            # el programa no ve nada del alumno en esta pantalla (si no, no habría preguntado): se sigue cuando el alumno
            # la cambie de verdad respecto a la que vio la IA, no porque «ya no necesita al alumno» (eso ya era así)
            def done():
                now = self.look(fresh=True)
                return _shift(lk["png"], now["png"]) > 0.05 and not screen.needs_student(now["state"])
            msg, extra = self.yours(i, arg)
            self.wait_student(msg, done, extra)
            return True
        if f"(ia: {action})" in tried:
            return False      # ya se probó: otra vez lo mismo no arregla nada
        tried.append(f"(ia: {action})")
        if fn == "ya_esta":
            return self.done_by_ai(i)
        if fn == "atras":      # lo deshace el programa con su lista cerrada (rectify.py); si no hay nada, lo dice
            return self.back_last(tried)
        if fn == "reintenta":
            if arg:      # el indicador que la IA ve libre: lo comprueba `term_ready` (steps_term) en el reintento de ESTE paso
                self._ai_prompt = (i, arg)
            self.sleep(1.5)
            return True
        if fn == "tecla" and not ai.safe_key(arg):
            return False
        try:
            now = self.look(fresh=True)      # la mirada nueva: la pantalla pudo cambiar mientras la IA pensaba
        except core.Stopped:
            raise
        except Exception:  # noqa: BLE001
            return False
        if screen.needs_student(now["state"]):
            self.wait_student(now["state"].get("why") or "La máquina necesita que hagas algo en ella.")
            return True
        if fn in CLICKS or fn == "roda_n":
            n = arg.split(" ")[0] if fn == "roda_n" else arg
            el = by_n.get(int(n)) if fn.endswith("_n") and n.isdigit() else None
            if (fn.endswith("_n") and not el) or (fn != "roda_n" and _banned((el or {}).get("text") if el else arg)):
                return False      # (girar la rueda no pulsa nada: no pasa por `risky`)
            if not el and any(_banned(h["text"]) for h in ocr.find_all(now["items"], arg) if h["rank"] < 5):
                return False      # el texto que se pulsaría de verdad, en la pantalla de ahora, es de riesgo
            # un aviso pequeño que sale encima del elemento cambia poco la pantalla entera: se mira también su sitio
            spot = el and (max(0, int(el["x"]) - 10), max(0, int(el["y"]) - 10),
                           int(el["x"] + el["w"]) + 10, int(el["y"] + el["h"]) + 10)
            if _shift(lk["png"], now["png"]) > 0.10 or (spot and _shift(lk["png"], now["png"], spot) > 0.02):
                self.note("La pantalla ha cambiado mientras la IA pensaba: no hago " + ("girar la rueda" if fn == "roda_n" else
                          "clic") + " a ciegas, vuelvo a mirar.")
                return True
        elif fn == "tecla" and _moved(lk["png"], now["png"]):      # una tecla (Intro) confirmaría un aviso nuevo
            self.note("La pantalla ha cambiado mientras la IA pensaba: no pulso ninguna tecla a ciegas, vuelvo a mirar.")
            return True
        keep = self.stable(action, by_n)
        # la foto de antes (rectify.py): si abre algo que no tocaba y el paso sigue fallando, se deshace (añadido D)
        photo = (fn in CLICKS or fn in ("roda_n", "tecla")) and self.snap_begin("ia", [action], by_ai=True)
        self.by_ai = True
        try:
            self.run_action(action)
        except core.Stopped:
            raise
        except Exception as e:  # noqa: BLE001
            self.say(f"La acción de la IA no ha salido: {e}", "warn")
        finally:
            self.by_ai = False
            if photo:
                self.snap_end()
        if keep:
            tried.append(keep)      # (si el paso sale, el motor lo recuerda para la próxima vez)
            snap = self.__dict__.get("_snap", {}).get(self.cur) if photo else None
            if snap and snap.get("by_ai") and snap.get("i") == self.i:
                snap["keep"] = keep      # (si hay que deshacerla, se quita de ahí: rectify._forget_keep)
        self.sleep(1.5)
        return True

    def yours(self, i, said):
        """La tarjeta de «esto hazlo tú» (la IA contestó `pide_alumno`): la escribe el programa con el paso REAL (la orden
        exacta del guion, que se puede copiar) y lo que dice la IA va debajo, como comentario. La IA ve tachados los
        datos del alumno y puede inventarse lo que falta: un texto suyo con «•••» o con otra orden no se enseña."""
        st = self.steps[i]
        where = self.vm_names.get(self.cur) or "la máquina"
        extra, said = {}, str(said or "").strip()
        if st["fn"] in CMD_STEPS and st["a"] and str(st["a"][0]).strip():
            cmd = self.subst(st["a"][0]).strip()
            extra["cmd"] = cmd
            what = "escribe en la terminal esta orden y pulsa Intro"
            word = cmd.split()[0]
            if cmd not in said and re.search(rf"(?<![\w-]){re.escape(word)}(?![\w-])", said):
                said = ""      # la IA la ha copiado cambiada: la buena es la del recuadro
        else:
            fn = st["fn"]
            what = (self.ACTIONS.get(fn) or "").format(self.subst(str(st["a"][0] if st["a"] else ""))[:200]).strip()
            what = what or self.safe_line(st)
        if "•••" in said:
            said = ""
        msg = f"Esto tienes que hacerlo tú en «{where}»: {what}."
        return (f"{msg} La IA dice: {said}" if said else msg), extra

    def done_by_ai(self, i):
        """La IA dice que lo que pedía el paso ya estaba hecho: se da por bueno con un aviso. Si el paso tenía algo que
        tenía que verse y no se ve, no se da por bueno."""
        if i in self.__dict__.get("not_done", ()):      # el programa sabe que no está hecho (lo canceló él: steps_term)
            self.say("La IA dice que ya estaba hecho, pero lo había cancelado yo y no se ha hecho: sigo tratándolo como fallo.",
                     "warn")
            return False
        want = self.expect(i)
        if want["expect"] and not self.locate(want["expect"], 1, 2):
            self.say(f"La IA dice que ya estaba hecho, pero no veo «{want['expect'][:60]}»: sigo tratándolo como fallo.", "warn")
            return False
        self.__dict__.setdefault("skip", set()).add(i)
        self.note(f"La IA dice que ya estaba hecho: {self.safe_line(self.steps[i])[:80]}. Compruébalo en la máquina.")
        return True
