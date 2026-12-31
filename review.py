"""La revisión con IA: el revisor (un hilo aparte que pregunta por tandas) y lo que el motor le cuenta de cada paso."""
import re
import threading
import time

import ai
import core
import ocr
import term
import vm as vmlib

PASS_RE = re.compile(r"PASS|CONTRAS|CLAU|CLAVE|PWD|SECRET", re.I)      # nombres de variable que guardan una contraseña
FIELD_PASS_RE = re.compile(r"contras|password|passwd|\bclau\b|\bclave\b|\bpin\b|\bpwd\b", re.I)      # campos de contraseña
ORDERS = ("executa", "executa_error", "neteja", "executa_tot", "repeteix_fins")
CHECKED = ("ha_de_sortir", "espera_text", "espera_no_text", "captura_vm")      # pasos que ya comprueban lo anterior ellos solos
OS_NAMES = {"windows": "Windows", "linux": "Linux", "cisco": "la consola de un aparato de Cisco Packet Tracer"}


class Verifier:
    """El revisor: una IA (la que cada uno tenga puesta con su clave) mira lo que ha salido después de cada orden y de
    cada captura y dice si está bien. Solo opina: no toca la máquina ni para la práctica por su cuenta.

    Trabaja en un hilo aparte y manda los pasos en tandas, para no frenar la práctica ni gastar el cupo gratuito. Un
    cupo del minuto no lo apaga: descansa lo que diga la IA y vuelve con lo que tenía pendiente. Solo se apaga con el
    cupo del DÍA (o si no hay ninguna IA), y lo dice una sola vez; la práctica sigue igual que sin él."""
    BATCH, HOLD, QUEUE, QUIET = 8, 20.0, 40, ("clear", "cls", "exit", "reset", "logout")
    REST, LOST, TRIES = 60.0, 6, 3      # descanso si la IA no dice cuánto, fallos seguidos para rendirse, intentos por punto

    def __init__(self, run):
        self.run, self.q, self.lock, self.wake = run, [], threading.Lock(), threading.Event()
        self.busy = self.urgent = self.off = self.closed = False
        self.count = {"OK": 0, "FALLO": 0, "DUDA": 0, "sin": 0}
        self.marks, self.fails, self.told, self.misses = {}, [], 0, 0
        self.rest_until, self.silent = 0.0, False      # hasta cuándo descansa, y si ya se avisó de ese descanso
        threading.Thread(target=self._loop, daemon=True).start()

    def add(self, i, kind, what, screen=None, shots=None, **more):
        """Apunta un paso para revisar. `screen` es el texto ya leído; si no lo hay, `shots` = (captura de antes,
        captura de después) y el texto lo lee el propio revisor, en su hilo. En `more` van `expect` (lo que tenía que
        verse), `must_fail` (el error que se busca a propósito) y `local` (lo que el programa ya ha comprobado).
        Devuelve lo apuntado (en él se pone, cuando llega, su "veredicto": `wait_for`), o None si no se revisa."""
        if kind == "orden" and what.strip().lower() in self.QUIET:
            return None      # no hay nada que juzgar en un «clear»
        if self.off or self.closed:
            self.count["sin"] += 1
            return None
        it = {"i": i, "n": i + 1, "kind": kind, "what": what, "screen": screen, "shots": shots, "t": time.time(), **more}
        with self.lock:
            self.q = [x for x in self.q if x["i"] != i]      # si el paso se ha repetido, vale el último intento
            self.q.append(it)
            while len(self.q) > self.QUEUE:      # descansando mucho rato: lo más antiguo se queda sin revisar
                self.q.pop(0)
                self.count["sin"] += 1
        self.wake.set()
        return it

    def wait_for(self, it, wait):
        """(integridad, tarea 3) Pide revisar YA lo pendiente y espera el veredicto de `it` (lo que devolvió `add`) como
        mucho `wait` segundos: ("OK" | "FALLO" | "DUDA", por qué), o None si no llega (descansa, se ha apagado, no
        contesta…): entonces se sigue como siempre."""
        if not it or self.off or self.closed:
            return None
        end = time.time() + wait
        if self.rest_until > end:      # descansa más de lo que se puede esperar: no se espera
            return it.get("veredicto")
        self.urgent = True
        self.wake.set()
        try:
            while not it.get("veredicto") and not self.off and time.time() < end and not it.get("perdido"):
                self.run.sleep(0.2)
        finally:
            self.urgent = False
        return it.get("veredicto")

    def pending(self):
        with self.lock:
            return len(self.q) + (1 if self.busy else 0)

    def resting(self):
        return time.time() < self.rest_until

    def flush(self, wait):
        """Pide revisar ya lo pendiente y espera la respuesta como mucho `wait` segundos (la práctica no se cuelga)."""
        if self.rest_until > time.time() + wait:      # descansa más de lo que se puede esperar: no se espera
            return
        self.urgent = True
        self.wake.set()
        end = time.time() + wait
        while self.pending() and not self.off and time.time() < end and (not self.resting() or self.rest_until <= end):
            self.run.sleep(0.2)
        self.urgent = False

    def news(self):
        """Los fallos que la IA ha encontrado y todavía no se le han contado al alumno."""
        fresh, self.told = self.fails[self.told:], len(self.fails)
        return fresh

    def summary(self):
        c = self.count
        if not sum(c.values()):
            return ""
        bad = ", ".join(str(f["i"] + 1) for f in self.fails)
        parts = [f"{c['OK']} bien", f"{c['FALLO']} con fallo" + (f" (pasos {bad})" if bad else "")]
        parts += [f"{c['DUDA']} dudosos"] if c["DUDA"] else []
        parts += [f"{c['sin']} sin revisar"] if c["sin"] else []
        return "Revisión de la IA: " + ", ".join(parts) + "."

    def close(self):
        self.closed = True
        self.wake.set()

    def _read(self, it):
        """El texto de la pantalla de un paso: la orden y lo que ha salido debajo."""
        if it["screen"] is None and it.get("png") and not it["shots"]:      # una acción: todo lo que se lee en la pantalla
            return "\n".join(r["text"] for r in vmlib.text_rows(ocr.read(it.pop("png"))))
        if it["screen"] is not None or not it["shots"]:
            return it["screen"] or ""
        before, after = it.pop("shots")
        items, tall = it.pop("items", None), vmlib.changed_height(before, after) if before else None
        if not items or tall is None or tall > 120:      # lo que ya leyó el motor (el final) no lo cubre todo: se lee entero
            items = (vmlib.read_changed_tail(before, after, tall=None) if before else None) or ocr.read(after)
        return vmlib.output_text(items, it["what"], it.get("prompt", ""))

    def _loop(self):
        while not self.closed:
            self.wake.wait(0.5)
            self.wake.clear()
            with self.lock:
                go = (self.q and not self.off and not self.resting()
                      and (self.urgent or len(self.q) >= self.BATCH or time.time() - self.q[0]["t"] >= self.HOLD))
                batch = self.q[:self.BATCH] if go else []
                del self.q[:len(batch)]
                self.busy = bool(batch)
            if not batch:
                continue
            try:
                size = 0
                for k, it in enumerate(batch):
                    it["screen"] = self._read(it)
                    size += min(len(it["screen"]), 2600)
                    if size > 9000 and k:      # demasiado texto para una sola pregunta: el resto va en la siguiente
                        with self.lock:
                            self.q[:0] = batch[k:]
                        del batch[k:]
                        self.wake.set()
                        break
                image = next(((it["n"], it["png"]) for it in reversed(batch) if it["kind"] == "captura" and it.get("png")), None)
                verdicts, who, problem = ai.judge(batch, self.run.hidden(), image, brief=batch[0].get("brief", ""))
            except Exception as e:  # noqa: BLE001  (el revisor nunca tumba la práctica)
                verdicts, who, problem = {}, None, "ha contestado algo que no entiendo"
            self._report(batch, verdicts, who, problem)
            with self.lock:
                queued = {id(it) for it in self.q}
            for it in batch:
                if id(it) not in queued:
                    it.pop("png", None)      # (lo que vuelve a la cola conserva su imagen)
            self.busy = False

    def _report(self, batch, verdicts, who, problem):
        run, good = self.run, []
        if not verdicts:
            return self._miss(batch, problem)
        self.misses, self.silent = 0, False
        for it in batch:
            verdict, why = verdicts.get(it["n"], ("", ""))
            if not verdict:
                self.count["sin"] += 1
                it["perdido"] = True
                continue
            if verdict == "FALLO" and it.get("must_ok"):
                verdict, why = "OK", ""      # el error que se buscaba a propósito ha salido (el programa lo ha visto): es un acierto
            it["veredicto"] = (verdict, why)
            self.count[verdict] += 1
            self.marks[str(it["i"])] = [verdict, why]
            what = ("la captura «" if it["kind"] == "captura" else "«") + it["what"][:60] + "»"
            if verdict == "DUDA" and it["kind"] == "accion":
                continue      # en un clic o al abrir un programa, «no lo sé» no aporta nada al alumno: solo se cuenta
            if verdict == "OK":
                good.append(it["n"])
            elif verdict == "FALLO":
                msg = f"La IA ({who}) cree que {what} no ha salido bien: {why or 'no dice por qué'}."
                self.fails.append({"i": it["i"], "msg": msg})
                run.note(msg, it["i"])
            else:
                run.say(f"IA ({who}): no lo tiene claro en {what}: {why or 'sin motivo'}.", "info", it["i"])
        if good:
            nums = ", ".join(map(str, good[:-1])) + (" y " if len(good) > 1 else "") + str(good[-1])
            run.say(f"IA ({who}): {'pasos' if len(good) > 1 else 'paso'} {nums} bien ✓", "ia", batch[-1]["i"])

    @staticmethod
    def kind(problem):
        """Qué clase de «no contesta» es: «nada» (no hay IA), «dia» (cupo o presupuesto del día: hasta mañana), «minuto»
        (cupo del minuto: se descansa y se vuelve) u «otro» (un tropiezo)."""
        p = str(problem or "").lower()
        if "no hay ninguna ia" in p:
            return "nada"
        if "hoy" in p or "mañana" in p:
            return "dia"
        return "minuto" if p.startswith("cupo") or "sin cupo" in p else "otro"

    def _wait(self):
        """Cuánto descansa un cupo del minuto: lo que diga la IA (el modelo que antes vuelve a estar libre), o REST."""
        now = time.time()
        ends = [until for until, code in getattr(ai, "_skip", {}).values() if code == 429 and until > now]
        return max(5.0, min(min(ends) - now if ends else self.REST, 600.0))

    def _miss(self, batch, problem):
        """Nadie ha contestado a la tanda: se apaga solo si no hay nada que hacer (sin IA, o sin cupo hasta mañana); si no,
        descansa y la tanda vuelve a la cola."""
        run, kind, i = self.run, self.kind(problem), batch[-1]["i"]
        if kind != "minuto":
            self.misses += 1
        if kind in ("nada", "dia") or self.misses >= self.LOST:
            self.off = True
            with self.lock:
                self.count["sin"] += len(self.q) + len(batch)
                self.q = []
            run.say(f"La IA deja de revisar ({problem.replace('cupo: ', '')}). La práctica sigue igual, sin su revisión.", "warn", i)
            return
        if kind == "minuto":
            wait = self._wait()
            if not self.silent:      # un solo aviso por descanso, no uno por cada intento
                run.say(f"La IA descansa {int(wait)} s ({problem.replace('cupo: ', '')}). Sigo con la práctica y luego repaso lo pendiente.",
                        "info", i)
        else:
            wait = 15.0 if self.misses < 3 else 120.0
            if self.misses == 1:
                run.say(f"La IA no ha podido revisar esta tanda ({problem}). Lo intento otra vez enseguida.", "info", i)
        self.silent = True
        keep = []
        for it in batch:
            it["tries"] = it.get("tries", 0) + 1
            if it["tries"] > self.TRIES:
                self.count["sin"] += 1
            else:
                keep.append(it)
        with self.lock:
            newer = {it["i"] for it in self.q}
            self.q[:0] = [it for it in keep if it["i"] not in newer]
        self.rest_until = time.time() + wait
        self.wake.set()


class Review:
    """La parte del ejecutor que habla con el revisor y con la IA: qué se sabe del paso y qué no sale de este ordenador.
    Se mezcla en `engine.Run`."""

    # ---------------------------------------------------------------- lo que no sale de este ordenador

    def _fill(self, text):
        """El texto con las variables que ya se conocen puestas ($USUARI…), sin preguntar nada."""
        return core.VAR_RE.sub(lambda m: self.vars.get(m.group(2)) or m.group(0), str(text))

    def secrets(self):
        """Lo que no se manda a ninguna IA: todo lo que el guion contesta con `escriu` (también lo que aún no se ha
        escrito), la contraseña de `sessio`, las contraseñas escritas dentro de una orden (`ai.secrets_in`) y los datos
        del alumno con nombre de contraseña. Las respuestas de menos de 4 letras («s», «no») son confirmaciones."""
        found = [v for k, v in self.vars.items() if PASS_RE.search(k)]
        for st in self.steps:
            fn, a = st["fn"], st["a"]
            if fn == "escriu" and a:
                found.append(a[0])
            elif fn == "sessio" and len(a) > 1:
                found.append(a[1])
            elif fn in ORDERS and a:
                found += ai.secrets_in(self._fill(a[0]))
        found += [v for v in map(self._typed_secret, self.steps) if v]
        found += getattr(self, "_answered", ())
        out = []
        for v in found:
            v = self._fill(v).strip()
            if len(v) >= 4 and v not in out:
                out.append(v)
        return out

    def hidden(self):
        """Todo lo que se tacha antes de hablar con una IA: las contraseñas y el nombre y apellido del alumno."""
        names = [w for k in ("ALUMNE", "COGNOM") for w in str(self.vars.get(k) or "").split() if len(w) >= 4]
        return [*self.secrets(), *names]

    def _typed_secret(self, st):
        """Lo que un paso escribe en un campo de contraseña: `omple "Contraseña" "X"`, o un `tecleja` justo después de
        hacer clic en un campo de contraseña. None si el paso no es de esos."""
        a = st["a"]
        if st["fn"] == "omple" and len(a) > 1 and FIELD_PASS_RE.search(str(a[0] or "")):
            return a[1]
        if st["fn"] == "tecleja" and a:
            k = next((n for n, x in enumerate(self.steps) if x is st), 0)
            prev = next((x for x in reversed(self.steps[:k]) if x["fn"] not in ("titol", "text", "context", "espera", "espera_calma")), None)
            if prev and prev["a"] and FIELD_PASS_RE.search(str(prev["a"][0] or "")):
                return a[0]
        return None

    def safe_line(self, st):
        """El paso en una línea para la IA, sin lo que se teclea como contraseña."""
        if st["fn"] == "escriu" and len(st["a"][0] or "") >= 4:
            return 'escriu "•••"'
        if st["fn"] == "sessio" and len(st["a"]) > 1:
            return f'sessio "{st["a"][0]}" "•••"'
        typed = self._typed_secret(st)
        if typed:
            return self.line(st).replace(str(typed), "•••")
        return self.line(st)

    # ---------------------------------------------------------------- qué se pretendía

    def review_brief(self):
        """La ficha fija de la práctica para el revisor (vacía si no se puede montar: es un extra)."""
        try:
            return self.brief()
        except Exception:  # noqa: BLE001
            return ""

    def context(self, i=None):
        """Qué se pretendía en el paso `i` (por defecto el actual): el objetivo de la práctica, el apartado, la explicación
        más cercana, lo que se esperaba ver y las últimas órdenes. NO lleva el pie de una captura futura: eso es de
        otro paso y haría exigirle a esta orden lo que hará otra."""
        i = self.i if i is None else i
        want = self.expect(i)
        title = next((s["a"][-1] for s in reversed(self.steps[:i + 1]) if s["fn"] == "titol"), "")
        cmds = [s["a"][0][:80] for s in self.steps[max(0, i - 8):i] if s["fn"] in ("executa", "executa_error")][-3:]
        parts = (title, getattr(self, "ctx_all", "") and f"objetivo: {self.ctx_all}", want["goal"], want["expect"] and f"se espera ver: «{want['expect']}»",
                 want["must_fail"] and f"el error «{want['must_fail']}» se busca a propósito", cmds and "órdenes anteriores: " + " ; ".join(cmds))
        return " · ".join(x[:150] for x in parts if x)

    def os_name(self):
        return OS_NAMES.get(self.os_kind(), "Linux")

    # ---------------------------------------------------------------- lo que se le cuenta al revisor

    def checked(self, cmd, new, want):
        """Lo que el programa ya ha comprobado de la última orden, para que el revisor no lo dude: [(textos), ¿salió el error
        buscado?]. Sale de `last_out` (lo que leyó `term.output`)."""
        out = self.last_out if isinstance(self.last_out, dict) and self.last_out.get("cmd") == cmd else None
        facts = []
        if out is not None:
            facts.append("ha vuelto el indicador" if out.get("back") else
                         "el indicador NO ha vuelto: la orden seguía en marcha y la salida puede estar a medias")
        seen = list(dict.fromkeys([*(new or ()), *((out or {}).get("errors") or ())]))
        if seen:
            facts.append("errores vistos en la salida: " + ", ".join(seen))
        got = False
        if out is not None and want["expect"]:
            ok = term.expected(out, want["expect"])
            facts.append(f"el texto esperado «{want['expect']}» " + ("SÍ sale en la salida" if ok else "no se ha leído en la salida"))
        if out is not None and want["must_fail"]:
            got = term.expected(out, want["must_fail"])
            facts.append(f"el error buscado «{want['must_fail']}» " + ("SÍ ha salido: es lo que se quería" if got else "no ha salido"))
        return facts, got

    def review_command(self, cmd, sent, png, prompt, new, items=None, local=None):
        """Apunta una orden para el revisor, con lo que se esperaba de ella y lo que el programa ya ha comprobado. Devuelve
        lo apuntado (para esperar su veredicto: `Verifier.wait_for`), o None."""
        if not self.verifier:
            return None
        want = self.expect()
        facts, must_ok = self.checked(cmd, new, want)
        out = self.last_out if isinstance(self.last_out, dict) and self.last_out.get("cmd") == cmd else None
        screen = None
        if out is not None and out.get("text") is not None:      # lo que ya leyó term.output vale más que volver a leerlo
            screen = "\n".join(x for x in (f"{prompt or ''}{cmd}", out["text"], out.get("last") if out.get("back") else "") if x)
        return self.verifier.add(self.i, "orden", cmd, screen=screen, shots=None if screen is not None else (sent, png),
                                 os=self.os_name(), ctx=self.context(), prompt=prompt, seen=", ".join(new or ()), items=items,
                                 expect=want["expect"], must_fail=want["must_fail"], local=[*(local or ()), *facts],
                                 must_ok=must_ok, brief=self.review_brief())

    ACTIONS = {"obre": "Abrir el programa «{0}»", "obre_admin": "Abrir el programa «{0}» como administrador",
               "terminal": "Abrir una terminal {0}", "clic_text": "Hacer clic en «{0}»",
               "doble_clic_text": "Hacer doble clic en «{0}»", "clic_dret_text": "Hacer clic derecho en «{0}»",
               "clic_prop": "Hacer clic junto a «{0}»", "clic_icona": "Hacer clic en el icono «{0}»",
               "doble_clic_icona": "Hacer doble clic en el icono «{0}»", "clic_dret_icona": "Hacer clic derecho en el icono «{0}»",
               "omple": "Rellenar el campo «{0}»", "tria": "Elegir una opción en la lista «{0}»", "marca": "Marcar la casilla «{0}»",
               "desmarca": "Desmarcar la casilla «{0}»", "marca_cella": "Marcar la casilla de la fila «{0}»",
               "desmarca_cella": "Desmarcar la casilla de la fila «{0}»",
               "tecleja": "Escribir dentro del programa abierto: «{0}»"}

    # (REV-T) acciones que el propio paso ya comprueba sin dudas y que el revisor no puede juzgar por la pantalla: el paso
    # `terminal` acaba solo si hay un indicador libre para escribir (`term_ready`), y lo demás que se ve (en la consola
    # de texto, los errores de órdenes de ANTES de la práctica) no es suyo: con la foto, la IA lo daba por fallado
    SELF_CHECKED = frozenset(("terminal",))

    # (HR-15, regla 3) cada paso del lenguaje dicho en llano para el alumno (la tarjeta de «esto hazlo tú», un motivo):
    # nunca el código del guion. {0}, {1}…: los datos del paso (sin los que pueden ser una contraseña: `escriu`, `tecleja`,
    # la de `sessio`). `tests_recover` comprueba que están TODOS los de `dsl.SPEC` y que ninguno suena a código
    SAY = {**ACTIONS, "terminal": "Abrir una terminal",
           "titol": "Empezar el apartado «{1}»", "text": "Añadir un párrafo al documento",
           "context": "Tener en cuenta una nota de la práctica", "vm": "Pasar a la máquina «{1}»",
           "xarxa_nat": "Crear en VirtualBox la red NAT «{0}»", "connecta_xarxa": "Conectar la máquina a la red NAT «{0}»",
           "connecta_pont": "Poner el adaptador de red de la máquina en «Adaptador puente»",
           "sessio": "Iniciar sesión con el usuario «{0}»", "sessio_alumne": "Volver a tu sesión con tu contraseña",
           "executa": "Escribir en la terminal la orden «{0}» y pulsar Intro",
           "executa_tot": "Escribir en la terminal la orden «{0}» y pasar sus páginas",
           "repeteix_fins": "Repetir la orden «{0}» hasta que salga «{1}»",
           "executa_error": "Escribir en la terminal la orden «{0}», que tiene que dar el error «{1}»",
           "neteja": "Escribir en la terminal la orden de limpieza «{0}»", "fitxer": "Escribir el archivo «{0}»",
           "linia": "Escribir un renglón del archivo", "fi_fitxer": "Comprobar que el archivo ha quedado bien escrito",
           "escriu": "Contestar lo que pregunta la orden de la terminal", "tecleja": "Escribir el texto en el programa abierto",
           "tecla": "Pulsar la tecla {0}", "llegeix": "Leer un dato en la pantalla",
           "roda": "Girar la rueda del ratón", "roda_fins": "Girar la rueda del ratón hasta ver «{0}»",
           "clic": "Hacer clic en un punto de la ventana", "doble_clic": "Hacer doble clic en un punto de la ventana",
           "clic_dret": "Hacer clic derecho en un punto de la ventana", "mou": "Mover el ratón a un punto de la ventana",
           "espera_text": "Esperar a que salga «{0}» en la pantalla", "espera_no_text": "Esperar a que deje de verse «{0}»",
           "espera_calma": "Esperar a que la pantalla se quede quieta", "ha_de_sortir": "Comprobar que sale «{0}»",
           "no_ha_de_sortir": "Comprobar que no sale «{0}»",
           "ressalta": "Recuadrar «{0}» en la captura", "captura_vm": "Capturar la pantalla, donde tiene que verse «{0}»",
           "captura": "Preparar la captura, donde tiene que salir «{0}»", "pc": "Pasar a la ventana «{0}» de Packet Tracer",
           "pc_obre": "Abrir en Packet Tracer el aparato «{0}»", "pc_ip": "Poner la IP del PC «{0}»",
           "manual": "Hacer a mano: {0}", "pregunta": "Contestar la pregunta: {1}",
           "ip_de": "Buscar la IP de la máquina «{2}»", "espera": "Esperar {0} segundos", "final": "Acabar la práctica"}

    def plain(self, st):
        """El paso en llano para el alumno (`SAY`), con sus datos ya sustituidos y recortados. «A|B» se dice «A» o «B». Sin
        frase (un paso nuevo que aún no la tenga): una genérica, nunca la línea del código."""
        args = [str(self.subst(str(x if x is not None else ""))).replace("|", "» o «")[:200] for x in st.get("a") or ()]
        what = self.SAY.get(st["fn"]) or "Hacer el paso {n} de la práctica"
        try:
            return what.format(*args, *[""] * 4, n=self.i + 1).replace("«»", "").strip()
        except (IndexError, KeyError):
            return "Hacer este paso de la práctica"

    def review_action(self, fn, a):
        """Después de abrir un programa, hacer clic, rellenar o teclear: el revisor mira cómo ha quedado la pantalla. Si
        nada más comprueba esa acción, además se pregunta ya a la IA si ha salido (`check_action`)."""
        if not self.verifier or self.verifier.off or fn not in self.ACTIONS or fn in self.SELF_CHECKED:
            return
        if self.__dict__.get("_undoing"):      # volviendo atrás (p. ej. el `obre` repetido): ni revisión ni IA que actúe
            return
        try:
            png = self.settle(3)      # la pantalla ya quieta, para no juzgar una ventana a medio abrir
            if self.busy_now():
                self.guard()      # (M85) con el aviso «no responde» delante ni se revisa ni se pregunta: primero se le espera
                png = self.settle(3)
            self._review_shot = (self.i, png)      # (rectify: su marca solo vale con esta misma pantalla)
            what = self.ACTIONS[fn].format((a[0] if a else "")[:200]).strip()
            want = self.expect()
            self.verifier.add(self.i, "accion", what, png=png, os=self.os_name(), ctx=self.context(), expect=want["expect"],
                              brief=self.review_brief())
            self.check_action(fn, a, what, png)
        except (core.Stopped, core.Misstep):      # (Misstep: la acción ha abierto algo que no tocaba; lo trata el motor)
            raise
        except Exception:  # noqa: BLE001  (revisar es un extra: si no se puede mirar, el paso ya está hecho)
            pass

    def check_action(self, fn, a, what, png):
        """Pregunta ya (con `ai.check`) si una acción de ventana que nada más comprueba ha dejado la pantalla como tenía que
        quedar. Un «no» seguro deja un aviso claro y, con «si falla: ia», da UNA oportunidad al consejero de arreglarlo
        sin repetir el paso. Lo que hace la propia IA no se vuelve a comprobar."""
        nxt = self.steps[self.i + 1]["fn"] if self.i + 1 < len(self.steps) else ""
        if self.by_ai or nxt in CHECKED or (fn == "obre" and len(a) > 1 and a[1]) or getattr(self, "_checked", None) == self.i:
            return
        self._checked = self.i
        rows = ocr.rows(ocr.read(png))
        text = "\n".join(r["text"] for r in rows)
        asked = f"{self.context()}\nSe acaba de hacer esto en la máquina: {what}. ¿La pantalla de ahora encaja con haberlo hecho?"
        answer, conf, who = ai.check(asked, "se ve el resultado normal de hacerlo (el programa, la ventana, el menú o el campo)",
                                     "se ve un error, o claramente no se ha hecho (la pantalla sigue como antes o es otra cosa)",
                                     text, None if self.on_pc() else png, self.hidden(), brief=self.review_brief())
        if ai.SLOW in str(who) and not self.__dict__.get("_slow_said"):
            self._slow_said = True
            self.say("La IA no contesta a tiempo: sigo sin sus comprobaciones durante un rato (la práctica no se para).", "warn")
        if answer != "no" or conf < 0.8:
            return
        why = f"la IA cree que no ha salido «{what[:60]}»"
        self._doubt_yes = False
        if self.misstep_now(why):      # (D2) y además hay otra prueba de que abrió algo que no tocaba: se vuelve atrás
            raise core.Misstep(self._misstep["k"], why)
        if self.__dict__.get("_doubt_yes"):      # la segunda pregunta (la del caso dudoso) dice «sí» con confianza, o lo
            return                               # abierto lo esperan los pasos siguientes (F2) o es el menú de un clic
            #                                      derecho (F): el «no» era un error; ni aviso ni consulta (su `atras`
            #                                      cerraría lo bueno)
        self.note(f"La IA ({who}) cree que no ha salido «{what[:60]}»: mira cómo ha quedado la pantalla en ese paso.")
        if self.onfail == "ia":
            self.ai_help(self.i, f"Después de «{what[:80]}» la pantalla no encaja con lo esperado.", ["(acción ya hecha: no se repite)"])

    def review_capture(self, png, caption, expect=None, local=None):
        """Antes de guardar una captura, que el revisor la mire (y, de paso, lo que tuviera pendiente). Devuelve True
        si el alumno ha tenido que intervenir: entonces la pantalla ha podido cambiar y hay que volver a capturar.
        `expect` = lo que debía verse (el primer argumento de `captura_vm`; por defecto sale del paso)."""
        if not self.verifier or self.verifier.off:
            return False
        text = "\n".join(r["text"] for r in ocr.rows(ocr.read(png)))
        # la imagen solo se manda si es de una máquina virtual: la de este ordenador no sale de aquí
        own = self.on_pc() or getattr(self.machine(), "host", False)
        want = self.expect()
        # justo después de un `executa_error`, lo que enseña la captura es el error que se buscaba a propósito
        k = next((n for n in range(self.i - 1, -1, -1) if self.steps[n]["fn"] not in ("titol", "text", "context")), None)
        must_fail, must_ok, facts = "", False, []
        if k is not None and self.steps[k]["fn"] == "executa_error":
            before = self.expect(k)
            must_fail = before["must_fail"]
            facts, must_ok = self.checked(self._filled(self.steps[k]["a"][0]), None, {**before, "expect": ""})
        self.verifier.add(self.i, "captura", caption, screen=text, ctx=self.context(), png=None if own else png,
                          expect=want["expect"] if expect is None else expect, local=[*(local or ()), *facts] or local,
                          os=self.os_name(), must_fail=must_fail, must_ok=must_ok, brief=self.review_brief())
        self.verifier.flush(15)
        return self.review_pause()

    def review_pause(self):
        """Cuenta al alumno los fallos nuevos que ha visto el revisor. En modo «parar y preguntarme» espera a que los
        mire; en los modos sin parar ya han quedado apuntados como avisos. True si se ha parado a preguntar."""
        fresh = self.verifier.news() if self.verifier else []
        if not fresh or self.onfail != "ask":
            return False
        lines = "\n".join(f"· Paso {f['i'] + 1}: {f['msg']}" for f in fresh[:4])
        self.ask("manual", f"{lines}\nMíralo en la máquina y arréglalo a mano si hace falta. Después pulsa «Hecho, continuar» "
                           "(si la IA se equivoca, también).")
        return True

    def story(self, i, part=None):
        """Lo que la IA necesita saber de dónde está el paso `i`: en qué máquina estamos, de qué va el apartado y qué se ha
        hecho en los pasos anteriores (con lo que salió mal en cada uno). La ficha de la práctica va aparte (`brief`).
        `part="head"`: solo la máquina y el apartado; `part="past"`: solo los pasos anteriores (sus avisos traen textos
        de la pantalla y de la IA: van dentro de la valla, no en la parte de confianza)."""
        rows = [f"Máquina actual: {self.vm_names.get(self.cur, self.cur)} ({self.os_name()})"]
        ctx = self.context(i)
        if ctx:
            rows.append("Apartado: " + ctx)
        if part == "head":
            return "\n".join(rows)
        if part == "past":
            rows = []
        said = {}
        for e in self.log:
            if e["kind"] in ("warn", "error") and i - 10 <= e["i"] < i:
                said.setdefault(e["i"], []).append(e["msg"])
        done = []
        for k in range(max(0, i - 10), i):
            if self.steps[k]["fn"] in ("titol", "text", "context"):
                continue
            done.append(f"{k + 1}. {self.safe_line(self.steps[k])[:140]} → " + ("; ".join(said[k])[:200] if k in said else "hecho"))
        if done:
            rows.append("Pasos anteriores y cómo han salido:\n" + "\n".join(done))
        return "\n".join(rows)
