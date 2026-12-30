"""Darse cuenta y volver atrás: lo que hace el motor cuando una acción de ventana ha salido mal (ver RECTIFICAR, §3-§7).

Antes de cada acción de ventana se guarda una «foto» (`snap_begin`, una captura y nada más: sin leer la pantalla ni preguntar
a nadie). Si después falla lo que comprobaba esa acción (`blame`), se mira qué abrió o cambió (`effect_of`, con `undo.kind`),
se pide otra prueba además del fallo y, si la hay, se deshace con la lista cerrada de `undo.MOVES` (`back_out`), mirando la
pantalla después de cada movimiento. Se mezcla en `engine.Run`.

Reglas de todo el archivo (mandan sobre lo demás):
- Deshacer es más peligroso que no hacer nada: solo lo que la app ha visto cambiar POR su última acción, y ante la duda no se
  toca y se avisa.
- Deshace el programa, nunca la IA; la IA (modo `ia`) contesta una pregunta de sí o no en el caso dudoso y, ya vuelto
  atrás, propone UNA acción para hacer bien el paso, con los cerrojos y topes de siempre.
- Por su cuenta, solo con acierto FLOJO (el programa dudaba al pulsar). Con acierto firme (pulsó lo que decía el paso) no
  deshace nada solo: lo decide la IA, con la pregunta del caso dudoso o pidiendo `atras` (segundo añadido, M y G).
- En una pantalla del alumno (contraseña, permiso, bloqueo) no se pulsa nada, tampoco su «Cancelar».
- En este ordenador (Packet Tracer) todo esto está apagado.
"""
import contextlib
import json
import math
import os
import re
import time

import ai
import core
import dsl
import gui
import icons
import ocr
import recover
import rescue
import screen
import steps_gui
import undo
import vm as vmlib

# las acciones de ventana que llevan foto: lo que hacen se puede ver y, a veces, deshacer
WINDOW_ACTIONS = ("clic", "doble_clic", "clic_dret", "clic_text", "doble_clic_text", "clic_dret_text", "clic_prop", "clic_icona",
                  "doble_clic_icona", "clic_dret_icona", "tria", "marca", "desmarca", "marca_cella", "desmarca_cella", "omple",
                  "tecla", "roda", "roda_fins")
# las que se pueden repetir esquivando el sitio malo (buscan un texto o un icono)
RETRY_FN = ("clic_text", "doble_clic_text", "clic_dret_text", "clic_prop", "clic_icona", "doble_clic_icona", "clic_dret_icona",
            "marca", "desmarca", "marca_cella", "desmarca_cella", "tria", "omple")
WANTED = ("marca", "desmarca", "marca_cella", "desmarca_cella", "tria")      # el paso quería cambiar un control
RECT_RUN, RECT_CHECKS = 4, 4         # acciones rectificadas y preguntas de sí o no por práctica
UNDO_MOVES, UNDO_SECS = 4, 20        # movimientos y segundos para volver atrás (sin contar lo que espera al alumno)
# (sin alumno) con `hazlo_tu` False (el Asistente), lo que se espera sin tarjeta a que se cierre solo lo que no se ha podido
# cerrar sin riesgo (C2-C6; la petición de contraseña C1 sigue siendo del alumno): un diálogo lento suele irse antes
SOLO_RECT_SECS = 60
SPAN = 4                             # pasos, como mucho, entre la acción y lo que la comprueba
AVOID_PX = 20                        # a esta distancia (o menos) de un sitio malo no se vuelve a pulsar
TRAPS, TRAP_MAX = "evitar.json", 5  # la trampa en la memoria: los renglones malos de cada paso, como mucho 5
# entre la acción y el paso que falla no puede haber nada de esto: cambia de máquina, captura o lo toca el alumno
BREAKS = ("vm", "pc", "captura_vm", "captura", "manual", "pregunta", "executa", "executa_error", "neteja", "executa_tot",
          "repeteix_fins", "fitxer", "pc_ip")
NO_PROBE = ("titol", "text", "context", "ressalta", "espera", "espera_calma")      # no dicen nada de lo que tenía que verse
UNDER = ("nothing", "minor", "value", "toggle", "text", "navigate")      # no ponen nada encima: `atras` mira la foto de antes
LABELLED = ("clic_text", "doble_clic_text", "clic_dret_text", "clic_prop", "omple", "marca", "desmarca", "marca_cella",
            "desmarca_cella", "tria")
ICONS = ("clic_icona", "doble_clic_icona", "clic_dret_icona")
# (revisión 3, F2) los botones que salen en cualquier diálogo: que el código pulse uno no dice que esperaba ESTE diálogo
GENERIC = {undo._key(w) for w in undo.CANCEL + undo.OK_WORDS + (
    "sí", "si", "no", "yes", "siguiente", "següent", "next", "anterior", "atrás", "enrere", "back", "finalizar", "finalitza",
    "finish", "terminar", "continuar", "continua", "continue", "guardar", "desa", "save", "abrir", "obre", "open", "instalar",
    "instal·la", "install", "omitir", "omet", "skip", "listo", "hecho", "fet", "done")}
# (V4-R2) una segunda capa pregunta algo: tiene alguno de estos botones. Y la de guardar se reconoce por lo que dice
ASK = GENERIC | {undo._key(w) for w in ("no guardar", "don't save", "no desis", "no desar")}
_SAVE = re.compile(r"\bguard|\bsave|\bdes(a|ar|is|at)\b")      # (sobre `ocr.norm`: con espacios)
FALLBACK = {"clic": "Hacer clic en un punto de la pantalla", "doble_clic": "Hacer doble clic en un punto de la pantalla",
            "clic_dret": "Hacer clic derecho en un punto de la pantalla", "tecla": "Pulsar la tecla {0}",
            "roda": "Girar la rueda del ratón", "roda_fins": "Girar la rueda del ratón hasta ver «{0}»"}
# las tarjetas y avisos de §10, tal cual
C1 = ("Me he equivocado de sitio y la máquina pide ahora una contraseña o un permiso que no hacía falta. No escribas nada: "
      "pulsa «Cancelar» en esa ventana y sigo sola.")
C2 = ("He pulsado «{donde}» y se ha abierto {que}, que no tocaba. No consigo cerrarlo sin aceptar nada. Ciérralo tú (con "
      "«Cancelar» o la X, sin guardar ni aceptar) y sigo sola en cuanto la pantalla vuelva a estar como antes.")
C3 = ("Al cerrar {que} me pregunta si quiero guardar los cambios. Eso no lo decido yo: he pulsado «Cancelar». Ciérralo tú como "
      "prefieras y sigo sola.")
# (la misma, cuando ya se han hecho los 4 movimientos y no se ha pulsado nada en la pregunta)
C3_HELD = ("Al cerrar {que} me pregunta si quiero guardar los cambios. Eso no lo decido yo y no he pulsado nada. Ciérralo tú como "
           "prefieras y sigo sola.")
C4 = "Al pulsar «{donde}» he cambiado sin querer «{fila}» y no he podido dejarlo como estaba. Déjalo tú {como} y sigo sola."
C5 = ("He escrito por error en el campo «{campo}» y no puedo dejarlo como estaba sin riesgo. Antes ponía «{antes}»: déjalo así y "
      "pulsa «Continuar».")
C5_SECRET = ("He escrito por error en el campo «{campo}» y no puedo dejarlo como estaba sin riesgo. Déjalo como estaba y pulsa "
             "«Continuar».")
C6 = "Al pulsar «{donde}» se ha cerrado «{ventana}» y no he podido volver a abrirla igual. Ábrela tú como estaba y sigo sola."
LEFT = "Has seguido con la pantalla distinta de antes: no rectifico este paso."
NOTHING_BACK = "La IA ha pedido volver atrás, pero no hay nada abierto por el programa que se pueda cerrar sin riesgo."
# (M85) lo mismo cuando se ve algo abierto delante que no se puede asegurar que abriera el programa: se dice qué es
NOTHING_BACK_SEEN = ("La IA ha pedido volver atrás, pero no puedo cerrar {que} sin riesgo: no puedo asegurar que lo haya abierto "
                     "el programa. Si sobra, ciérralo tú (con «Cancelar» o la X, sin aceptar nada).")
KEYBOARD = "(el teclado puede haberse quedado fuera de la ventana)"
ALREADY = "sin tocar nada (ya estaba como antes)"
TRAZA = os.environ.get("SCRIPTS_ASIX_TRAZA", "")      # diagnóstico (M85): un archivo donde apuntar cada decisión de este archivo


def _trace(what):
    """Apunta en el archivo de diagnóstico la hora y una decisión (a quién culpa y por qué no, qué clase ha medido y si
    miró tarde, cada movimiento al volver atrás y cómo quedó). Solo números de paso, clases y cajas: nunca lo tecleado ni
    lo leído en la pantalla. Sin la variable SCRIPTS_ASIX_TRAZA no hace nada (ni abre ningún archivo)."""
    if TRAZA:
        try:
            with open(TRAZA, "a", encoding="utf-8") as f:
                f.write("%.3f rectify %s\n" % (time.time(), what))
        except OSError:
            pass


def _key_of(a):
    return str(a[0] if a else "").strip().lower().replace(" ", "")


def _fn_of(s):
    """El paso que cuenta para reconocer el efecto: el de la foto o, si la acción era de la IA («ia»), el suyo."""
    if s["fn"] != "ia":
        return s["fn"]
    name = str(s.get("action") or "").split(" ", 1)[0]
    if name in ("roda", "roda_n"):
        return "roda"
    if name.startswith("clic_dret"):
        return "clic_dret_text"
    return "clic_text" if "clic" in name else name


def _dist(p, q):
    return math.hypot(p[0] - q[0], p[1] - q[1])


def _overlap(a, b):
    """Cuánto se solapan dos cajas: la parte común entre lo que ocupan las dos (1 = la misma caja, 0 = nada)."""
    if not a or not b:
        return 0.0
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    area = lambda r: max(0, r[2] - r[0]) * max(0, r[3] - r[1])  # noqa: E731
    return w * h / float(area(a) + area(b) - w * h)


class Rectify:
    """La foto de antes de cada acción de ventana, culpar a una acción con pruebas y volver atrás sin aceptar nada."""
    _rect, _rect_n, _rect_checks, _snap_open, _last_hit, _misstep = None, 0, 0, None, None, None

    # ---------------------------------------------------------------- la foto

    def _snaps(self):
        return self.__dict__.setdefault("_snap", {})

    def snap_begin(self, fn, a, by_ai=False):
        """La foto de antes de una acción de ventana: UNA captura, sin leer nada. False si no toca (este ordenador, otra foto
        abierta, deshaciendo, o teclas que cierran o confirman, que no se deshacen). `by_ai`: la acción la propuso la IA (o
        sale de la memoria, que también salió de ella): con `fn` "ia", `a[0]` es la acción tal cual."""
        if self.on_pc() or self.__dict__.get("_snap_open") or self.__dict__.get("_undoing"):
            return False
        key = _key_of(a) if fn == "tecla" else ""
        if fn == "ia":
            act = str(a[0] if a else "")
            key = act[7:-1].strip().lower().replace(" ", "") if act.startswith('tecla "') else ""
        if key in undo.CLOSE_KEYS:
            return False
        try:
            m = self.machine()      # (la que usará el paso: si aún no estaba lista, la prepara él igual)
            if fn == "clic_icona" and not (a[1:2] or [""])[0] and icons.window_key(a[0], m.os_kind()):
                return False      # (lo hace con el teclado sobre la ventana de delante: es cerrar o minimizar)
            png = m.screenshot()
        except core.Stopped:
            raise
        except Exception:  # noqa: BLE001  (sin foto, la acción se hace igual: solo no se podrá deshacer)
            return False
        rec = (self.__dict__.get("_ai_open") or {}).get(self.cur)
        if rec and not self._ai_front(rec[1], png):
            self._ai_open.pop(self.cur, None)      # (M87) lo que abrió la IA ya no está delante: lo que salga igual no es suyo
        by_ai = bool(by_ai or self.by_ai)
        self._last_hit = None
        self._snap_open = {"i": self.i, "fn": fn, "a": list(a), "vid": self.cur, "win": self.win, "by_ai": by_ai,
                           "action": (str(a[0]) if fn == "ia" else self.line({"fn": fn, "a": a})) if by_ai else None,
                           "png": png, "pointer": getattr(m, "pointer", None), "in0": getattr(m, "last_input", None),
                           "swap": self.i in (self.__dict__.get("swap") or {})}
        return True

    def snap_aim(self, **kw):
        """Lo completan los pasos: `_press` (png, pointer, point, hit; solo cuenta el PRIMER clic del paso), `do_omple` (field) y
        `_wheel` (wheel, uno por giro). Sin foto abierta no hace nada."""
        s = self.__dict__.get("_snap_open")
        if not s:
            return
        if "wheel" in kw:
            s.setdefault("wheel", []).append(tuple(kw.pop("wheel")))
        if "png" in kw:
            if s.get("pressed"):
                return
            s["pressed"] = True
            hit = kw.get("hit")
            if hit:
                kw["hit"] = {**hit, "swap": s["swap"]}
        if "field" in kw and s.get("field"):
            kw.pop("field")
        s.update(kw)

    def snap_end(self):
        """Cierra la foto (también si el paso ha fallado). Si no se mandó nada a la máquina, no se guarda (y sigue valiendo la
        de antes). Sin capturas nuevas: la de después es la última que se hizo."""
        s = self.__dict__.pop("_snap_open", None)
        if not s:
            return
        m = self.vms.get(s["vid"])
        in1 = getattr(m, "last_input", None)
        if m is None or in1 is None or in1 == s["in0"]:
            return
        s.update(in1=in1, after=self.screen if self.screen is not None else s["png"])
        prev = self._snaps().get(s["vid"])
        if prev is not None:      # (las de antes, para `atras`: solo las de los últimos 4 pasos)
            old = self.__dict__.setdefault("_snap_old", {}).setdefault(s["vid"], [])
            old[:] = [o for o in old + [prev] if 0 <= s["i"] - o["i"] <= SPAN][-SPAN:]
        self._snaps()[s["vid"]] = s

    def snap_cut(self, all_vms=False, student=False):
        """Ya no hay vuelta atrás (una captura, una pregunta, el alumno ha tocado la máquina o se ha colgado). Con `student`
        (una pregunta, una tarjeta o una máquina colgada: el alumno ha podido tocarla), también se olvida lo que abrió la IA
        (M87: una captura sola no lo borra)."""
        for name in ("_snap", "_snap_old") + (("_ai_open",) if student else ()):
            snaps = self.__dict__.get(name)
            if snaps:
                if all_vms:
                    snaps.clear()
                else:
                    snaps.pop(self.cur, None)

    def snap_keep(self, sent):
        """(M85) Lo que el propio programa acaba de mandar a la máquina no abre nada: el clic en «Esperar» del aviso «no
        responde», un Alt+Tab de ida y vuelta que deja delante lo mismo de antes, un Escape que no cambió nada. Las fotos que
        estaban al día antes de mandarlo (`sent`: el `last_input` de entonces) lo siguen estando: lo que se vea después sigue
        siendo de su acción (V1 de verdad: el diálogo sale tarde, con el aviso «no responde» y la escalera por medio). Lo
        demás que se mande, como siempre, las deja atrás."""
        m = self.vms.get(self.cur)
        now = getattr(m, "last_input", None)
        if m is None or now is None or now == sent:
            return
        snaps = [self._snaps().get(self.cur)] + list((self.__dict__.get("_snap_old") or {}).get(self.cur, []))
        for s in snaps:
            if s and s.get("in1") == sent:
                s["in1"] = now
                _trace(f"snap_keep paso {s['i'] + 1}: lo mandado no abre nada, la foto sigue al día")
        s = self.__dict__.get("_snap_open")
        if s and s["vid"] == self.cur and s.get("in0") == sent:
            s["in0"] = now      # (la acción de la foto abierta aún no ha mandado nada suyo)

    def snap_valid(self, s, i):
        """¿Sirve aún la foto para el paso `i`? Es de esta máquina, no se ha mandado nada desde entonces, está a 4 pasos o menos,
        no hay en medio un paso que cambie de máquina, capture o toque el alumno, y no se ha deshecho ya."""
        if not s or s.get("done") or s["vid"] != self.cur or not 0 <= i - s["i"] <= SPAN:
            return False
        m = self.vms.get(s["vid"])
        if m is None or getattr(m, "last_input", None) != s.get("in1"):
            return False
        return not any(self.steps[j]["fn"] in BREAKS for j in range(s["i"] + 1, min(i, len(self.steps))))

    def _why_not(self, s, i):
        """Por qué no vale la foto `s` para el paso `i` (solo para la traza)."""
        m = self.vms.get(s["vid"])
        if s.get("done"):
            return "ya deshecha"
        if s["vid"] != self.cur or not 0 <= i - s["i"] <= SPAN:
            return "de otra máquina o de hace más de 4 pasos"
        if m is None or getattr(m, "last_input", None) != s.get("in1"):
            return "después se mandó otra cosa a la máquina"
        return "en medio hay una captura, una orden, otra máquina o el alumno"

    @contextlib.contextmanager
    def at(self, k):
        """Mientras dura, el paso actual es `k` (para repetir o consultar un paso anterior); al acabar vuelve el de antes."""
        old = self.i
        self.i = k
        try:
            yield
        finally:
            self.i = old

    # ---------------------------------------------------------------- qué ha pasado

    def _front_of(self, png, items=None):
        try:
            return gui.front(png, items)
        except Exception:  # noqa: BLE001  (sin imagen de verdad o sin ventana clara: no hay ventana delante)
            return None

    def _toggle_of(self, png, hit):
        try:
            return gui.toggle(png, hit) if hit else None
        except Exception:  # noqa: BLE001
            return None

    def effect_of(self, s):
        """Qué hizo la acción de la foto: lo de `undo.kind` y, para quien deshace, lo leído antes y ahora (`items0`, `fb`,
        `items1`, `fa`, `state`, `png1`, `toggle0`, `toggle1`). Se calcula solo al culpar (rara vez) y se guarda en la foto: lo
        de antes se lee de su captura, lo de ahora con una mirada nueva. Lo guardado se vuelve a medir si no había nada
        abierto encima y la pantalla ha cambiado desde entonces sin que se mandara nada (M83, V1 de verdad: el diálogo sale
        5-8 s después del clic, y la primera medida solo veía la fila resaltada)."""
        old = s.get("eff")
        if old and (old["kind"] in undo.SURFACE or s.get("done") or not self._later(old)):
            return old
        m = self.machine()
        items0 = ocr.read_union(s["png"])
        hit = s.get("hit")
        b = {"png": s["png"], "items": items0, "front": self._front_of(s["png"], items0),
             "toggle": self._toggle_of(s["png"], hit)}
        if s.get("field"):
            b["field"] = s["field"]
        lk = self.look(fresh=True)
        items1 = self._union(lk)
        a = {"png": lk["png"], "items": items1, "front": self._front_of(lk["png"], items1), "state": lk["state"],
             "toggle": self._toggle_of(lk["png"], hit)}
        fn = _fn_of(s)
        point = s.get("point") or (tuple(s["wheel"][0][:2]) if s.get("wheel") else None)
        eff = undo.kind(fn, point, b, a, m.size(), fn in WANTED)
        eff.update(items0=items0, fb=b["front"], items1=items1, fa=a["front"], state=a["state"], png1=lk["png"],
                   toggle0=b["toggle"], toggle1=a["toggle"], size=m.size())
        s["eff"] = eff
        _trace(f"effect_of paso {s['i'] + 1}: clase {eff['kind']}, caja {eff.get('box')}"
               + (" (medida otra vez: la pantalla cambió después)" if old else ""))
        self._ai_seen(s, eff)
        return eff

    def _later(self, eff):
        """¿La pantalla de ahora es distinta de la que midió `eff` (sin contar el cursor ni el reloj)?"""
        try:
            return bool(steps_gui._effect(eff["png1"], self.machine().screenshot())["changed"])
        except core.Stopped:
            raise
        except Exception:  # noqa: BLE001  (sin poder mirar, vale lo medido)
            return False

    def probes(self, k):
        """Lo que tenía que verse después del paso `k`, mirando como mucho 4 pasos con contenido: [{"see"|"gone"|"window": texto,
        "i": paso que lo mira}]. Los esperas de texto siguen mirando; un paso de ventana con etiqueta (o un icono con `dins`)
        es el último que cuenta; cualquier otro paso corta."""
        out, seen = [], 0
        for j in range(k + 1, len(self.steps)):
            st = self.steps[j]
            fn = st["fn"]
            if st.get("c") or fn in NO_PROBE:
                continue
            seen += 1
            if seen > SPAN:
                break
            a = [self._filled(x) for x in st["a"]]
            win = self._filled(st.get("w") or "")
            if fn in ("espera_text", "espera_no_text"):
                out.append({"see" if fn == "espera_text" else "gone": a[0], "i": j})
                continue
            if fn in LABELLED and a and a[0]:
                out.append({"see": a[0], "i": j})
            if fn in LABELLED + ICONS and win:
                out.append({"window": win, "i": j})
            break
        return out

    def _translated(self, text):
        try:
            import eyes      # (el modelo local, si está: no es la IA de la nube ni gasta cupo)
            return [n for q in str(text).split("|") for n in eyes.translate(q)]
        except Exception:  # noqa: BLE001
            return []

    def probe_seen(self, p, items, png):
        """¿Se ve ahora lo esperado? Aquí sí valen los aciertos flojos (es para mirar, no para pulsar) y el mismo botón con otro
        nombre (`rescue.same`)."""
        if "see" in p:
            if any(h["rank"] < 5 for h in ocr.find_all(items, p["see"])):
                return True
            return bool(rescue.same(p["see"], items) or rescue.same(p["see"], items, self._translated(p["see"])))
        if "gone" in p:
            return not any(h["rank"] < 5 for h in ocr.find_all(items, p["gone"]))
        try:
            return bool(gui.window(png, items, p["window"]))
        except Exception:  # noqa: BLE001
            return False

    # ---------------------------------------------------------------- culpar

    def blame(self, i, e):
        """¿Hay que culpar a la acción de la última foto del fallo del paso `i`? (foto, efecto, disparador) o None. Disparadores
        (§5): «ia» (la acción de la IA abrió algo y el paso sigue fallando: solo se deshace), «d0» (el propio paso actuó y
        falló: solo se deshace lo que abrió), «d1» (falla lo que comprobaba la acción), «d2»/«d4» (ya decididos por
        `misstep_now`). Nunca por una sola señal: d1 necesita otra prueba."""
        if self.on_pc() or self.left_off() or isinstance(e, core.NoRetry) or type(e).__name__ == "AppError":
            return None
        if isinstance(e, core.Misstep):
            ms, self._misstep = self.__dict__.get("_misstep"), None
            if not ms or ms["k"] != e.k or ms["s"].get("done"):
                return None
            return ms["s"], ms["eff"], ms["trigger"]
        s = self._snaps().get(self.cur)
        if not self.snap_valid(s, i):
            _trace(f"blame paso {i + 1}: sin foto que valga" + (f" (la del paso {s['i'] + 1}: {self._why_not(s, i)})" if s else ""))
            return None
        judged = s.setdefault("judged", set())
        if i in judged:
            return None      # (cada vez que el paso vuelve a fallar se llega aquí: con una vez basta)
        judged.add(i)
        k = s["i"]
        if k < i and not s.get("by_ai") and not any(p["i"] == i for p in self.probes(k)):
            _trace(f"blame paso {i + 1}: no comprueba la acción del paso {k + 1}")
            return None      # el paso que falla no comprueba esa acción
        eff = self.effect_of(s)
        kind = eff["kind"]
        _trace(f"blame paso {i + 1}: mira la acción del paso {k + 1}, clase {kind}")
        if s.get("by_ai"):
            return (s, eff, "ia") if k == i and kind in undo.SURFACE + ("toggle", "value") else None
        if k == i:
            # (segundo añadido, M y F2) solo con acierto flojo y si los pasos siguientes no nombran lo abierto: con acierto
            # firme no se cierra nada por su cuenta (una confirmación que el autor esperaba; lo decide la IA con `atras`)
            if kind not in undo.SURFACE or not self._weak(s, eff):
                _trace(f"blame paso {i + 1}: el mismo paso, sin nada abierto o con acierto firme")
                return None
            if self._foreseen(k, eff):
                self.say(f"Lo que se ha abierto en el paso {k + 1} lo esperan los pasos siguientes del código: no deshago "
                         "nada.", i=k)
                return None
            return s, eff, "d0"
        return self._judge(s, eff, "d1")

    def author_b(self, i):
        """¿El paso `i` lleva detrás un plan B del autor que HACE algo (un `si_falla` que no es manual, ni una espera, ni
        un texto)? Entonces el autor ya previó lo que puede salir (p. ej. una confirmación) y su plan B va antes que
        deshacer: un Escape cancelaría justo lo que él pensaba pulsar."""
        if not 0 <= i < len(self.steps):
            return False
        end = self.block_end(i) + 1
        nxt = self.steps[end] if end < len(self.steps) else {}
        return nxt.get("c") == "falla" and nxt.get("fn") not in ("manual",) + NO_PROBE

    def _foreseen(self, k, eff):
        """(Segundo añadido, F2) ¿Los pasos siguientes del código, hasta la próxima comprobación (como mucho 4 con contenido),
        nombran el título o un texto NUEVO de lo que se ha abierto? Un `si_veu`/`si_no_veu` con una acción de ventana (su
        texto o su etiqueta), o un paso con `dins`, `espera_text` o `clic_*_text`. Entonces el autor contaba con ello (una
        confirmación: `clic_text "Aplicar"` · `si_veu "Confirmar cambios" clic_text "Sí"`)."""
        box = tuple(eff["box"]) if eff.get("box") else None
        new = [it for it in undo.new_texts(eff.get("items0") or [], eff.get("items1") or [])
               if box is None or undo._inside(undo._centre(it) * 2, box, 0)]
        if not new:
            return False
        seen = 0
        for j in range(k + 1, len(self.steps)):
            st = self.steps[j]
            fn, c = st["fn"], st.get("c")
            if c == "falla" or (not c and fn in NO_PROBE):
                continue
            seen += 1
            if seen > SPAN or (not c and fn in BREAKS):
                break
            a = [str(self._filled(x)) for x in st["a"]]
            names = []
            if c in ("veu", "noveu"):
                if fn in WINDOW_ACTIONS:
                    names += [self._filled(st.get("ct") or "")] + (a[:1] if fn in LABELLED else [])
            elif not c:
                names += [self._filled(st.get("w") or "")]
                if fn in ("espera_text", "clic_text", "doble_clic_text", "clic_dret_text"):
                    names += a[:1]
            for name in names:
                # (un botón genérico, «Aceptar» o «Sí», no nombra lo abierto: su título o un texto propio suyo, sí. También una
                # palabra suelta de una frase suya, como hace la skill con `si_veu "modificado"`, si no es de 3 letras o menos)
                if any(h["rank"] <= 2 and (not h.get("loose") or len(undo._key(alt)) >= 4) for alt in str(name).split("|")
                       if alt.strip() and undo._key(alt) not in GENERIC for h in ocr.find_all(new, alt.strip())):
                    return True
            if not c and fn not in ("espera_text", "espera_no_text"):
                break      # (la próxima acción o comprobación: lo de después ya no es por lo abierto)
        return False

    def _expected(self, probes):
        """Lo que tenía que verse, para los mensajes («Cableado» o «VPN»)."""
        see = next((p.get("see") or p.get("window") for p in probes if p.get("see") or p.get("window")), "")
        return "» o «".join(t.strip() for t in str(see).split("|") if t.strip())

    def _closing(self, s):
        """¿La acción era cerrar a propósito (una tecla de cierre o el botón de ventana de un icono)?"""
        if s["fn"] == "tecla":
            return _key_of(s["a"]) in undo.CLOSE_KEYS
        try:
            return s["fn"] == "clic_icona" and bool(icons.window_key(s["a"][0], self.machine().os_kind()))
        except Exception:  # noqa: BLE001
            return False

    def _judge(self, s, eff, trig):
        """Los filtros contra falsas alarmas y las pruebas (§5). (foto, efecto, disparador) si es SEGURO; si es DUDOSO, en
        modo `ia`, una pregunta de sí o no; si no, None."""
        k, kind = s["i"], eff["kind"]
        probes = self.probes(k)
        if kind in ("nothing", "minor"):
            self.say(f"El paso {k + 1} no cambió nada en la pantalla: no hay nada que deshacer.", i=k)
            if trig == "d1":
                self._tried_note = f"(el paso {k + 1} no cambió nada en la pantalla)"
            return None
        mark =(getattr(self.verifier, "marks", None) or {}).get(str(k)) if self.verifier else None
        if mark and not self._judged_here(k, eff):
            _trace(f"judge paso {k + 1}: la marca del revisor ({mark[0]}) es de otra pantalla, no cuenta")
            mark = None      # (M85) la dio mirando otra pantalla (antes de que saliera el diálogo tardío): no cuenta
        if mark and mark[0] == "OK" and kind not in ("toggle", "value"):
            self.say(f"El revisor dio por bueno el paso {k + 1}: no deshago nada.", i=k)
            return None
        if kind == "closed" and self._closing(s):
            return None
        if probes and all(self.probe_seen(p, eff["items1"], eff["png1"]) for p in probes):
            self.say(f"Después del paso {k + 1} no veo «{self._expected(probes)}» pero sí algo parecido: no deshago nada.", i=k)
            return None
        proof = self._proof(s, eff, probes, trig, mark)
        eff["proof"], eff["trigger"] = proof, trig
        weak = "W" in proof
        # (segundo añadido, F) un clic derecho abre un menú: es lo que se pidió. Sin acierto flojo ni FALLO del revisor no
        # se culpa ni se pregunta a la IA; la escalera del paso que falla sigue (su Escape ya lo cierra)
        if kind == "menu" and _fn_of(s).startswith("clic_dret"):
            if weak or (mark and mark[0] == "FALLO"):
                return s, eff, trig
            self.say("El menú es lo normal de un clic derecho: no deshago nada.", i=k)
            self._doubt_yes = True      # (R4-CHECK-F2) check_action: ni aviso ni consejero (su `atras` lo cerraría)
            return None
        # (segundo añadido, F2) lo abierto lo nombran los pasos siguientes del código: el autor contaba con ello
        if (kind in undo.SURFACE or kind == "student") and self._foreseen(k, eff):
            self.say(f"Lo que se ha abierto en el paso {k + 1} lo esperan los pasos siguientes del código: no deshago nada.",
                     i=k)
            self._doubt_yes = True      # (R4-CHECK-F2) check_action: ni aviso ni consejero (su `atras` lo cerraría)
            return None
        wanted = kind == "toggle" and eff.get("wanted")
        if (kind == "toggle" and not wanted) or kind in ("value", "closed"):
            return s, eff, trig      # un cambio sin querer es prueba por sí mismo (§5)
        if weak:      # (segundo añadido, M) el programa tenía dudas al pulsar: puede volver atrás él solo
            return s, eff, trig
        if wanted:      # la casilla que pedía el paso: nunca se deshace solo porque lo diga la IA
            return None
        # acierto FIRME: el programa pulsó lo que decía el paso. T y H solo son indicios y no deshace nada por su cuenta:
        # lo decide la IA con la pregunta del caso dudoso (con D2/D4, esa es el segundo «no» que hace falta)
        return self._doubt(s, eff, probes, trig)

    def _judged_here(self, k, eff):
        """(M85) ¿El revisor juzgó el paso `k` mirando la misma pantalla que ahora mide `eff`? Lo que miró lo deja
        `review_action` en `_review_shot`; si no se sabe (otro paso, sin revisor), vale como siempre."""
        shot = self.__dict__.get("_review_shot")
        if not shot or shot[0] != k or shot[1] is None or not eff.get("png1"):
            return True
        try:
            return not steps_gui._effect(shot[1], eff["png1"])["changed"]
        except Exception:  # noqa: BLE001  (sin poder comparar, vale como siempre)
            return True

    def _weak(self, s, eff):
        """¿Acierto FLOJO (prueba W)? Rango 2 o más, `loose`, `swap`, otro sitio igual de bueno (`tie`) o el punto fuera de la
        ventana del `dins`. Solo entonces el programa tenía dudas al pulsar y puede volver atrás por su cuenta (segundo
        añadido, M)."""
        hit, point = s.get("hit") or {}, s.get("point")
        if hit and (hit.get("rank", 0) >= 2 or hit.get("loose") or hit.get("swap")):
            return True
        # (revisión 3) en un empate el texto pulsado ES el pedido: solo es flojo si lo abierto no tiene nada que ver con el
        # paso (T). Si tiene que ver, puede ser lo bueno que tarda en cargar (un programa lento): no se cierra por su cuenta
        if hit.get("tie") and self._unrelated(s, eff, self.probes(s["i"])):
            return True
        if point and s.get("win"):
            # solo la ventana del `dins`: la de delante (`fb`) puede ser la terminal de la app, la barra o el escritorio, y
            # un acierto bueno fuera de ella no es un acierto flojo
            try:
                box = gui.window(s["png"], eff["items0"], s["win"]) or None
            except Exception:  # noqa: BLE001
                box = None
            if box and not (box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]):
                return True
        return False

    def _proof(self, s, eff, probes, trig, mark):
        """Las pruebas, además del fallo (§5): W acierto flojo o fuera de su ventana, H lo esperado SE VEÍA antes y ya no, T lo
        abierto no tiene nada que ver con el paso, A la IA (el revisor o el disparador) dice que no ha salido. Con acierto
        firme, T y H solo son indicios (se le dicen a la IA) y T, una condición para Alt+F4 (segundo añadido, M)."""
        out = {"W"} if self._weak(s, eff) else set()
        for p in probes:
            if "gone" not in p and self.probe_seen(p, eff["items0"], s["png"]) \
                    and not self.probe_seen(p, eff["items1"], eff["png1"]):
                out.add("H")
                eff.setdefault("was_seen", p.get("see") or p.get("window") or "")
                break
        if self._unrelated(s, eff, probes):
            out.add("T")
        if trig in ("d2", "d4") or (mark and mark[0] == "FALLO"):
            out.add("A")
        return out

    def _unrelated(self, s, eff, probes):
        """Prueba T: lo abierto tiene título y ninguna de sus palabras sale en el objetivo del paso, su `dins` ni lo esperado."""
        if eff.get("kind") not in undo.SURFACE or not eff.get("title"):
            return False
        words = [s["a"][0] if s["a"] else "", s.get("win") or ""] + [p.get("see") or p.get("window") or "" for p in probes]
        return not undo.shared_word(eff["title"], words)

    def _code_line(self, st):
        """El paso como está en el código, con su condición y su `dins` (sin contraseñas), para la IA."""
        c, ct = st.get("c"), str(st.get("ct") or "")
        pre = {"veu": f'si_veu "{ct}" ', "noveu": f'si_no_veu "{ct}" ', "surt": f'si_surt "{ct}" ', "falla": "si_falla "}
        win = f'dins "{st["w"]}" ' if st.get("w") else ""
        return pre.get(c, "") + win + self.safe_line(st)

    def _step_desc(self, s):
        """El paso, dicho como lo dice el revisor («Hacer clic en «Red»»)."""
        fn, arg = s["fn"], str(s["a"][0] if s["a"] else "")[:200]
        if fn == "ia":
            return f"La acción de la IA «{s.get('action') or arg}»"
        return (self.ACTIONS.get(fn) or FALLBACK.get(fn) or fn).format(arg).strip()

    def _doubt(self, s, eff, probes, trig):
        """El caso DUDOSO: sin ninguna prueba no se toca. En modo `ia`, con IA y preguntas libres, UNA pregunta de sí o no:
        «no» seguro es prueba; «sí» seguro, el texto del guion se llama distinto aquí (aviso A8)."""
        k = s["i"]
        if self.onfail != "ia" or self._rect_checks >= RECT_CHECKS or not ai.ready() or ai.resting():
            _trace(f"doubt paso {k + 1}: sin pregunta (modo, tope de {RECT_CHECKS} o sin IA)")
            return None
        if (eff.get("state") or {}).get("kind") == "busy":
            _trace(f"doubt paso {k + 1}: sin pregunta, el programa no responde")
            return None      # (M85) con el aviso «no responde» delante no se pregunta por esa pantalla (ni gasta del tope)
        self._rect_checks += 1
        want, proof = self._expected(probes), eff.get("proof") or set()
        question = f"Se acaba de hacer el paso «{self._step_desc(s)}»."
        if want:
            question += f" Después tenía que verse «{want}» y el programa no lo encuentra."
        # (segundo añadido, M) los indicios medidos, para que decida con ellos: lo del guion aquí; lo leído en la pantalla
        # (el título de lo abierto), con la pantalla
        if "H" in proof and eff.get("was_seen"):
            question += f" Antes se veía «{eff['was_seen']}» y ahora no."
        if trig in ("d2", "d4"):
            nxt = [self._code_line(st) for st in self.steps[k + 1:k + 4]]
            if nxt:
                question += (" Los pasos siguientes del código son: " + " · ".join(nxt) + ". Mira si lo que se ve ahora es "
                             "lo que esos pasos necesitan.")
        question += " ¿La pantalla de ahora es la que tenía que salir al hacer ese paso, aunque se llame un poco distinto?"
        rows = "\n".join(r["text"] for r in ocr.rows(eff["items1"]))
        if eff["kind"] in undo.SURFACE and eff.get("title"):
            rows = f"(medido por el programa: al hacer ese paso se ha abierto {undo.what(eff)})\n{rows}"
        answer, conf, _who = self.cancellable(ai.check, question,
                                              "sí: es la ventana o el apartado que tocaba, aunque con otro nombre",
                                              "no: se ha abierto o se ve otra cosa", rows, eff["png1"], self.hidden(),
                                              brief=self.review_brief())
        self._doubt_yes = answer == "si" and conf >= 0.8      # (check_action: lo ha dado por bueno, ni aviso ni consejero)
        _trace(f"doubt paso {k + 1}: la IA contesta {answer} ({conf:.2f})")
        if answer == "no" and conf >= 0.8:
            eff["proof"].add("A")
            return s, eff, trig
        if answer == "si" and conf >= 0.8 and want:
            self.note(f"La IA cree que el paso {k + 1} sí ha salido y que «{want}» aquí se llama de otra manera: no deshago "
                      "nada. Corrige ese texto en el código.", i=k)
        return None

    def misstep_now(self, why):
        """D2 y D4: la IA dice «no» con confianza sobre lo que se ve justo después de una acción (`check_action`) o en una
        captura (`_sees`). True si hay que culpar a la acción de la última foto: lo deja en `self._misstep` y quien llama lanza
        `core.Misstep` (en una captura, ANTES de guardarla). En modo «parar y preguntarte», nunca: el paso ya está hecho y
        la escalera lo volvería a pulsar; queda el aviso de siempre y el alumno decide. Un paso con su propio `si_falla`
        también: con culpa SEGURA se deshace y después corre ese plan B del autor (segundo añadido, F2)."""
        self._misstep = None
        if self.on_pc() or self.left_off() or self.onfail == "ask":
            return False
        s, i = self._snaps().get(self.cur), self.i
        if not self.snap_valid(s, i) or s.get("by_ai"):
            return False
        k = s["i"]
        trig = "d2" if k == i else "d4"
        if trig == "d4" and self.steps[i]["fn"] != "captura_vm":
            return False
        try:
            eff = self.effect_of(s)
            if eff["kind"] not in undo.SURFACE + ("toggle", "value") or not self._judge(s, eff, trig):
                return False
        except core.Stopped:
            raise
        except Exception:  # noqa: BLE001  (si no se puede mirar, se sigue como hoy: un aviso y nada más)
            return False
        self._misstep = {"k": k, "s": s, "eff": eff, "trigger": trig, "why": why}
        return True

    # ---------------------------------------------------------------- volver atrás

    def _needs_student(self, lk):
        try:
            texts = [it["text"] for it in sorted(lk["items"], key=lambda it: (it["y"], it["x"]))]
        except Exception:  # noqa: BLE001
            texts = []
        return screen.needs_student(lk["state"]) or ai.needs_student(texts)

    def back(self, s, eff):
        """¿La pantalla vuelve a estar como antes de la acción? Dos miradas seguidas (a 0,6 s), las dos buenas (`undo.is_back`).
        El título no se compara nunca."""
        t0 = eff.get("toggle0")
        crop = eff.get("box") if eff["kind"] in ("text", "value") else None
        for turn in (0, 1):
            if turn:
                self.sleep(0.6)
            lk = self.look(fresh=True)
            if self._needs_student(lk):
                return False
            fa = self._front_of(lk["png"], dict.get(lk, "items"))
            t1 = self._toggle_of(lk["png"], s.get("hit")) if t0 and t0.get("state") is not None else None
            if not undo.is_back(s["png"], lk["png"], eff.get("fb"), fa, lk["state"], t0, t1, crop, eff.get("box")) and not (
                    # (V4 de verdad) lo abierto encima ya no está y delante vuelve a estar la ventana de antes, aunque dentro
                    # haya cambiado la fila seleccionada o la barra de estado. (R4) Un control de marcar junto a lo pulsado
                    # (el icono de la fila «Shell segura» de V1 se lee como una casilla) no lo impide si sigue igual
                    eff["kind"] in ("menu", "dialog", "window")
                    and not (t0 and t0.get("state") is not None and (not t1 or t1.get("state") != t0["state"]))
                    and undo.gone_back(s["png"], lk["png"], eff.get("fb"), fa, eff.get("items0"), eff.get("items1"),
                                       self._union(lk), eff.get("box"), lk["state"])):
                return False
            # (segundo añadido, H) lo abierto que sigue a la vista no ha vuelto, aunque cambie poco: una ventana blanca
            # pequeña encima de otra blanca cambia menos de un 4 % de la de detrás
            if eff["kind"] in undo.SURFACE and eff.get("box") and self._still_open(eff, lk):
                return False
        return True

    def _wait_card(self, msg, check, solo=False, decide=False):
        """Una tarjeta para el alumno (`wait_student`): sigue sola cuando `check()` da dos síes. Devuelve lo que ha esperado.
        Lo esperado tampoco cuenta para el tope de tiempo de la IA (MPR-9: `recover.PAUSED`). `solo`: la tarjeta no es de
        una contraseña; en el Asistente (`hazlo_tu` False) no se enseña: se espera sin ella, como mucho `SOLO_RECT_SECS`.
        `decide`: la tarjeta pide una decisión del alumno (guardar o no los cambios, C3)."""
        t = time.time()
        try:
            # (desatasco) en «Código», antes de una tarjeta que no es de contraseña ni de una decisión del alumno (C3,
            # guardar o no): otra mirada con paciencia, sin tocar nada; si ya se ha arreglado, ni tarjeta ni espera (en el
            # Asistente no hay tarjeta: esa mirada ya es la espera acotada de abajo)
            # (con «auto» o «ia» en «Código», como en el Asistente: lo que no es una decisión del alumno no tiene tarjeta;
            # guardar o no unos cambios, sí, salvo en el Asistente, que no tiene a nadie delante y no lo cierra)
            sin_tarjeta = solo and (not getattr(self, "hazlo_tu", True) or (self.automatico() and not decide))
            if solo and not decide and not sin_tarjeta and self.desatascar_aqui("tapado", check):
                return time.time() - t
            if sin_tarjeta:
                self.wait_solo("rect", check, SOLO_RECT_SECS)
                return time.time() - t
            self.wait_student(msg, check)
        finally:
            self.__dict__[recover.PAUSED] = self.__dict__.get(recover.PAUSED, 0.0) + max(0.0, time.time() - t)
        return time.time() - t

    def _sin_tarjeta_rect(self, layer):
        """¿La tarjeta de rectificar de ahora se ha esperado sin enseñarla? (la misma regla que `_wait_card`: `layer` es el
        diálogo de guardar o no, que es una decisión del alumno)."""
        return not getattr(self, "hazlo_tu", True) or (self.automatico() and layer is None)

    def _where(self, s):
        """Dónde se pulsó, para los mensajes: el renglón (sin secretos), la tecla o el punto."""
        hit = s.get("hit")
        if hit and str(hit.get("text") or "").strip():
            return ai.mask(str(hit["text"]).strip(), self.hidden())
        if s["fn"] == "tecla":
            return f"la tecla {s['a'][0]}"
        p = s.get("point")
        return f"el punto ({int(p[0])}, {int(p[1])})" if p else "la pantalla"

    def _field_text(self, s, eff):
        """Lo que ponía el campo de `omple` antes de escribir (de la captura de antes; ya leída al culpar)."""
        f = s.get("field") or {}
        if not f.get("point"):
            return ""
        x, y, h = f["point"][0], f["point"][1], max(14, int(f.get("h") or 16))
        label = ocr.fold(s["a"][0] if s["a"] else "")
        inside = [it for it in eff["items0"] if x - 46 <= it["x"] + it["w"] / 2 <= x + 420
                  and y - h <= it["y"] + it["h"] / 2 <= y + h and ocr.fold(it["text"]) != label]
        return " ".join(it["text"].strip() for it in sorted(inside, key=lambda it: it["x"])).strip()

    def _reopen_step(self, k):
        """El último `obre` antes de `k` en el mismo apartado, o None."""
        for j in range(k - 1, -1, -1):
            fn = self.steps[j]["fn"]
            if fn == "titol":
                return None
            if fn in ("obre", "obre_admin") and not self.steps[j].get("c"):
                return j
        return None

    def _move(self, mv, s, eff, lk, used):
        """UN movimiento de la lista cerrada (`undo.MOVES`): cómo se dice lo hecho («con Escape»), None si este no se puede
        hacer sin riesgo (se pasa al siguiente) o "stop" si hay que dejarlo al alumno."""
        m = self.machine()
        if mv == "escape":
            used.add("escape")
            m.key("escape")
            return "con Escape"
        if mv == "cancel":
            # (solo un «Cancelar» que no estaba antes de la acción: el de la ventana de antes desharía lo hecho en ella)
            hit = None if "cancel" in used else undo.cancel_button(self._union(lk), eff.get("box"), eff["items0"])
            if not hit:
                return None
            used.add("cancel")      # (una vez: si se vuelve a mirar tras una pantalla del alumno, no se repite)
            self._press(hit["x"], hit["y"], wait=2.0)
            return f"con «{hit['text'].strip()}»"
        if mv == "alt+f4":
            if "alt+f4" in used or (eff["kind"] != "window" and not eff.get("bar")):
                return None
            # además de su cerrojo, una prueba de que esa ventana no es la del paso (T: nada que ver con él; H: lo que se
            # veía antes ya no se ve): un acierto bueno que abre un programa lento no se cierra por estar fuera de sitio.
            # Con barra propia dentro de la ventana de antes (segundo añadido, I), T: su título no tiene nada que ver
            proof = eff.get("proof")
            if proof is None:
                proof = self._proof(s, eff, self.probes(s["i"]), eff.get("trigger"), None)
            if not proof & ({"T"} if eff.get("bar") else {"T", "H"}):
                return None
            fa_now = self._front_of(lk["png"], dict.get(lk, "items"))
            self.sleep(0.5)
            again = self.look(fresh=True)
            if self._needs_student(again):
                return None
            fa_again = self._front_of(again["png"], dict.get(again, "items"))
            term = (self.terms.get(self.cur) or {}).get("box") if isinstance(self.terms.get(self.cur), dict) else None
            terms = [term] if term else []
            if not undo.may_close(eff, fa_now, fa_again, eff.get("fb"), eff["items0"], terms, s["png"], lk["png"],
                                  now=self._union(lk), again=self._union(again), escaped="escape" in used):
                return None
            used.add("alt+f4")
            m.key("alt+f4")
            return "con Alt+F4"
        if mv == "alt+tab":
            m.key("alt+tab")
            return "con Alt+Tab"
        if mv == "click_same":
            t0 = eff.get("toggle0")
            if not t0 or "click_same" in used:
                return None      # (jamás un segundo clic en un interruptor, tampoco tras una pantalla del alumno)
            used.add("click_same")
            self._press(t0["x"], t0["y"], wait=2.0)
            return "con un clic en el mismo sitio"
        if mv == "wheel_back":
            if not s.get("wheel"):
                return None
            for x, y, n in reversed(s["wheel"]):
                m.scroll(x, y, -n)
            return "girando la rueda al revés"
        if mv == "clear_field":
            f = s.get("field") or {}
            if not f.get("point") or f.get("secret") or self._field_text(s, eff):
                return "stop"      # con algo escrito antes (o de contraseña), dejarlo como estaba es cosa del alumno
            got, _b, _a = self._press(f["point"][0], f["point"][1], wait=1.0)
            if got["changed"] and not got["near"]:
                return "stop"
            m.key("ctrl+a")
            m.key("backspace")
            return "borrando lo que escribí"
        if mv == "reopen":
            j = self._reopen_step(s["i"])
            if j is None:
                return None
            try:
                with self.at(j):
                    self.step(self.steps[j])
            except core.Stopped:
                raise
            except vmlib.VMError:
                pass      # (si no se abre igual, lo dirá la tarjeta)
            return f"volviendo a abrir «{self.steps[j]['a'][0]}»"
        return None

    def _second_layer(self, lk, now, eff):
        """¿El movimiento ha sacado OTRA superficie nueva (p. ej. «¿Guardar los cambios?»)? Solo cuentan los textos que no
        estaban ni antes del movimiento ni antes de la acción: lo que vuelve a verse al cerrarse algo no es nuevo. Tiene
        que preguntar algo (botones de aceptar, cancelar, guardar…) y no ser lo que se está cerrando terminando de pintarse
        (V4 de verdad: una tarjeta C3 falsa, «me pregunta si quiero guardar los cambios»)."""
        new = [it for it in undo.new_texts(eff["items0"], undo.new_texts(lk["items"], now["items"]))
               if not undo._reread(it, eff["items0"]) and not undo._reread(it, lk["items"])]      # (no, el lector leyendo distinto)
        before, after = self._front_of(lk["png"], dict.get(lk, "items")), self._front_of(now["png"], dict.get(now, "items"))
        box, src = undo.surface(before, after, lk["png"], now["png"], new, eff["size"])
        # una caja que envuelve a lo que se acaba de cerrar, o que es la ventana de antes, es la de debajo volviendo a
        # quedar delante: su «Cancelar» desharía lo hecho en ella
        if not box or (eff.get("box") and undo._inside(tuple(eff["box"]), tuple(box))) or undo._same({"box": box}, eff.get("fb")):
            return None
        mine = [it for it in new if undo._inside(undo._centre(it) * 2, tuple(box), 0)]
        if not any(undo._key(it["text"]) in ASK or _SAVE.search(ocr.norm(it["text"])) for it in mine):
            return None      # nada que pregunte: unos textos sueltos que cambian (la barra de estado, la fila resaltada)
        # dentro de lo que se cierra, sin otra ventana delante y sin hablar de guardar: es lo mismo terminando de pintarse (su
        # «Cancelar» ya lo pulsa la lista de §6)
        if src == "texts" and eff.get("box") and undo._inside(tuple(box), tuple(eff["box"])) \
                and not any(_SAVE.search(ocr.norm(it["text"])) for it in mine):
            return None
        return box

    def _still_open(self, eff, lk):
        """Antes de cada movimiento: ¿sigue ahí lo que se abrió? (la ventana de delante es su caja, o siguen en su sitio más
        de la mitad de sus textos nuevos). Si no, lo de delante ya es otra cosa (quizá la ventana de antes con algo
        resaltado) y un Escape o su «Cancelar» caerían en ella. Solo para lo abierto encima (SURFACE)."""
        if eff["kind"] not in undo.SURFACE or not eff.get("box"):
            return True
        box = tuple(eff["box"])
        if undo._same(self._front_of(lk["png"], dict.get(lk, "items")), {"box": box}):
            return True
        mine = [it for it in undo.new_texts(eff["items0"], eff["items1"]) if undo._inside(undo._centre(it) * 2, box, 0)]
        still = len(mine) - len(undo.new_texts(self._union(lk), mine))
        return still * 2 > len(mine)

    def _closed_before(self, eff, now):
        """¿Ha desaparecido también la ventana de antes? (la mayoría de sus textos de fuera de lo abierto ya no están)"""
        fb, box = eff.get("fb"), tuple(eff["box"]) if eff.get("box") else None
        if not fb or not box:
            return False
        win = tuple(fb["box"])
        own = [it for it in eff["items0"] if undo._letters(it["text"]) >= 3 and undo._inside(undo._centre(it) * 2, win, 0)
               and not undo._inside(undo._centre(it) * 2, box, 0)]
        return bool(own) and 2 * len(undo.new_texts(self._union(now), own)) > len(own)

    def _card(self, s, eff):
        """La tarjeta para el alumno cuando no se ha podido volver atrás sin riesgo (§10), o None si no hay ninguna."""
        kind, que, donde = eff["kind"], undo.what(eff), self._where(s)
        if kind in undo.SURFACE or kind == "student":
            return C2.format(donde=donde, que=que)
        if kind == "toggle":
            t0 = eff.get("toggle0") or {}
            st, switch = t0.get("state"), t0.get("kind") == "switch"
            como = ("encendido" if switch else "marcado") if st else ("apagado" if switch else "sin marcar")
            return C4.format(donde=donde, fila=donde, como=como)
        if kind == "text":
            campo = s["a"][0] if s["a"] else ""
            if (s.get("field") or {}).get("secret"):
                return C5_SECRET.format(campo=campo)
            return C5.format(campo=campo, antes=ai.mask(self._field_text(s, eff), self.hidden()))
        if kind == "closed":
            fb = eff.get("fb")
            title = undo.title_in(eff["items0"], tuple(fb["box"])) if fb else ""
            return C6.format(donde=donde, ventana=title or "la ventana")
        return None

    def back_out(self, s, eff):
        """Vuelve atrás de la acción de la foto con la lista CERRADA de `undo.MOVES` (§6): "ok" si la pantalla vuelve a estar
        como antes, "skip" si no hay nada que se pueda deshacer sin riesgo (otro apartado, algo que no se sabe qué es) y
        "left" si el alumno ha seguido con la pantalla distinta. Como mucho 4 movimientos y 20 s (sin contar las esperas al
        alumno), mirando la pantalla antes y después de cada uno. Mientras dura no se acepta ningún aviso de administrador.
        La misma foto no se deshace dos veces. Lo hecho queda en `eff["how"]` («con Escape»…) y el resultado, en `s["out"]`."""
        _trace(f"back paso {s['i'] + 1}: empieza, clase {eff['kind']}, caja {eff.get('box')}")
        got = s["out"] = self._back_out(s, eff)
        _trace(f"back paso {s['i'] + 1}: termina, {got}")
        return got

    def _back_out(self, s, eff):
        s["done"] = True
        eff["how"] = ""
        kind = eff["kind"]
        plan = list(undo.MOVES.get(kind, ()))
        if not plan and kind != "student":
            return "skip"
        self._undoing = True
        how, used, moves, waited, start = [], set(), 0, 0.0, time.time()
        again, layer, ok, stop, cards, looked, held, closed = False, None, False, False, 0, False, False, False
        hung = False      # (M82) ya se ha esperado con tarjeta a un programa que no respondía
        try:
            while True:
                lk = self.look(fresh=True)
                student = self._needs_student(lk)
                if student:      # ni una tecla ni un clic: ni siquiera su «Cancelar»
                    if cards >= 2:      # ha seguido con la petición delante: él manda
                        self.note(LEFT, i=s["i"])
                        return "left"
                    cards += 1
                    waited += self._wait_card(C1, lambda: not self._needs_student(self.look(fresh=True)))
                if (student or eff["kind"] == "student") and not again:
                    again = True      # cuando se va, se vuelve a mirar UNA vez qué queda de la acción
                    s.pop("eff", None)
                    new = self.effect_of(s)
                    eff.clear()
                    eff.update(new, how="")
                    s["eff"] = eff
                    plan = list(undo.MOVES.get(eff["kind"], ()))
                if student:
                    ok = self.back(s, eff)
                    if ok:
                        how.append("cuando lo has cancelado tú")
                        break
                    continue
                if lk["state"].get("kind") == "busy":      # (M82) el programa no responde: ni una tecla; se le espera
                    if hung:      # ya se le esperó con tarjeta y ha seguido con el aviso delante: él manda
                        self.note(LEFT, i=s["i"])
                        return "left"
                    t = time.time()
                    hung = self.wait_busy(lk["state"])
                    waited += time.time() - t
                    continue
                self.guard()
                if stop or layer or not plan or moves >= UNDO_MOVES or time.time() - start - waited > UNDO_SECS:
                    break
                if not looked:      # §6: si ya ha vuelto (se cerró solo, o lo cerró el alumno mientras se decidía), se acaba
                    looked = True
                    if self.back(s, eff):
                        ok = True
                        how.append(ALREADY)
                        break
                    # (segundo añadido, N) esa mirada tarda: justo antes del primer movimiento, otra. Si ahora pide algo al
                    # alumno (la contraseña que el clic malo pidió con retraso), nada encima: tarjeta C1. (M83) Y antes, a
                    # que la pantalla se quede quieta (hasta 3 s): el programa puede ir lento y un Escape antes de que el
                    # diálogo acabe de salir se pierde
                    self.settle(3)
                    lk = self.look(fresh=True)
                    if self._needs_student(lk) or lk["state"].get("kind") == "busy":
                        continue
                if not self._still_open(eff, lk):
                    # lo abierto ya no está: no se mueve nada más (un Escape o un Alt+F4 caerían en lo de delante). Si
                    # delante vuelve a estar la ventana de antes, ha vuelto; si es otra cosa, no se toca (tarjeta)
                    ok = self.back(s, eff)
                    if not ok:      # (lo de detrás puede tardar un poco en quedar igual: GNOME lo va aclarando)
                        self.sleep(1.5)
                        ok = self.back(s, eff)
                    if ok and not how:
                        how.append(ALREADY)
                    break
                mv = plan.pop(0)
                done = self._move(mv, s, eff, lk, used)
                if done is None or done == "stop":
                    _trace(f"back paso {s['i'] + 1}: {mv} no se hace" + (" (lo hace el alumno)" if done else " (sin riesgo, no)"))
                if done is None:
                    continue
                if done == "stop":
                    stop = True
                    continue
                moves += 1
                how.append(done)
                self.after_input(limit=2.0)
                if s.get("pointer"):
                    self.machine().move(*s["pointer"])
                self.sleep(0.3)
                ok = self.back(s, eff)
                _trace(f"back paso {s['i'] + 1}: {mv} -> " + ("ha vuelto como antes" if ok else "aún no"))
                if ok:
                    break
                if mv in ("escape", "cancel", "alt+f4", "click_same"):
                    now = self.look(fresh=True)
                    if mv == "alt+f4" and not self._needs_student(now) and self._closed_before(eff, now):
                        # (segundo añadido, I) se ha cerrado también la de antes: nada más que volver a abrirla UNA vez
                        # con el `obre` del guion (§6, closed); si no, tarjeta C6
                        closed = True
                        if moves < UNDO_MOVES and self._reopen_step(s["i"]) is not None:
                            done = self._move("reopen", s, eff, now, used)
                            if done:
                                moves += 1
                                how.append(done)
                                self.after_input(limit=2.0)
                                ok = self.back(s, eff)
                        break
                    box = None if self._needs_student(now) or now["state"].get("kind") == "busy" else \
                        self._second_layer(lk, now, eff)
                    if box:      # segunda capa: su «Cancelar» (o Escape), UNA vez, y se para aunque se cierre
                        layer = box
                        if moves >= UNDO_MOVES:      # (N) el tope de 4 la cuenta: no se pulsa, lo decide el alumno
                            held = True
                        else:
                            hit = undo.cancel_button(self._union(now), box, list(eff["items0"]) + list(self._union(lk)))
                            if hit:
                                self._press(hit["x"], hit["y"], wait=2.0)
                            else:
                                self.machine().key("escape")
                            moves += 1
                            self.after_input(limit=2.0)
                            # (si con eso ya no queda nada abierto, no hay nada que preguntar al alumno: ni tarjeta C3)
                            ok = self.back(s, eff)
                            if ok:
                                how.append(f"con «{hit['text'].strip()}»" if hit else "con Escape")
                                break
                    elif mv == "alt+f4":
                        stop = True      # (I) si después del Alt+F4 sigue abierto, no se manda nada más: tarjeta
            if not ok and layer is None and not closed and eff["kind"] in undo.SURFACE + ("student",):
                # (M83) antes de dar por imposible el cierre (tarjeta C2), una última mirada pasados 2,5 s: los diálogos de
                # GNOME se cierran con animación y el programa puede ir lento
                self.sleep(2.5)
                ok = self.back(s, eff)
                if ok and not how:
                    how.append(ALREADY)
            if not ok:
                if layer is not None:
                    msg = (C3_HELD if held else C3).format(que=undo.what(eff))
                else:
                    msg = self._card(s, dict(eff, kind="closed") if closed else eff)
                if msg:
                    waited += self._wait_card(msg, lambda: self.back(s, eff), solo=True, decide=layer is not None)
                    ok = self.back(s, eff)
                    if ok:
                        how.append("a mano (lo has hecho tú)" if not self._sin_tarjeta_rect(layer) else ALREADY)
                    elif self._sin_tarjeta_rect(layer):      # (sin tarjeta) nadie lo ha cerrado: se dice y sigue la escalera
                        self.note(f"No he podido volver atrás del paso {s['i'] + 1}: {undo.what(eff)} sigue abierto "
                                  "y no lo cierro sin aceptar nada.", i=s["i"], interno=True)
                        return "left"
                    else:
                        self.note(LEFT, i=s["i"])
                        return "left"
                elif not how:
                    return "skip"
                else:      # (la rueda no tiene tarjeta: se avisa y no se toca más)
                    self.note("He girado la rueda al revés, pero la pantalla no ha vuelto a quedar como antes: repasa ese "
                              "desplegable.", i=s["i"], interno=False)      # (le pide algo al alumno: nunca interno, A9)
        finally:
            self._undoing = False
        eff["how"] = how[-1] if how else ""
        # (no lo ha cerrado la app: ni A2 ni A7, que dirían algo que no ha hecho)
        eff["by_student"] = eff["how"] in ("cuando lo has cancelado tú", "a mano (lo has hecho tú)", ALREADY)
        if not ok:
            return "skip"
        if undo.focus_lost(s.get("point"), eff.get("fb")):      # añadido B: se apunta, no se arregla con un clic a ciegas
            eff["how"] = f"{eff['how']} {KEYBOARD}".strip()
            self.say("El clic que he deshecho cayó fuera de la ventana de delante: " + KEYBOARD[1:-1] + ".", i=s["i"])
        return "ok"

    def back_last(self, tried=None):
        """La acción `atras` de la IA (segundo añadido, G): el programa vuelve atrás con sus propias reglas (§6).
        - Lo ABIERTO (menú, diálogo o ventana) por una acción de los últimos 4 pasos que SIGUE abierto: se cierra, se culpara
          o no y lo diera por bueno quien lo diera (cerrar con Escape o «Cancelar» no acepta nada). El efecto se mide con las
          dos capturas de la propia foto (no con la pantalla de ahora: la escalera ha podido mover cosas entre medias). Vale
          también si después la IA hizo algo que no puso nada encima (`_open_snap`). No culpa a ese paso ni abre una
          rectificación (A11). Lo que abrió una acción DE LA IA y se midió vale aunque esté más lejos o haya una captura en
          medio, mientras siga delante con su caja y su título (M87, `_ai_open_still`).
        - Lo demás (otra ventana delante, un interruptor), como siempre: solo si esa acción la hizo la IA o ya se culpó, y
          nunca la casilla que pedía un `marca`.
        True si la pantalla vuelve a estar como antes. `tried`: de ahí se quita la acción deshecha (no es una solución a
        recordar) y se apunta, para la IA, lo cerrado o por qué no se ha podido."""
        last = None if self.on_pc() else self._snaps().get(self.cur)
        s, own, top = self._open_snap(last)
        if not own:
            s, own = self._ai_open_still()      # (M87) lo que abrió la IA y sigue delante, aunque haya una captura en medio
        if own:
            _trace(f"atras: cierra {own['kind']} abierto en el paso {s['i'] + 1}")
            if self.back_out(s, own) != "ok":
                return False      # (lo que no se ha podido cerrar ya lo ha dicho su tarjeta)
            que, n = undo.what(own), s["i"] + 1
            if not own.get("by_student"):
                como = own["how"].replace(KEYBOARD, "").strip()
                self.say(f"La IA ha pedido cerrar {que}, que se abrió en el paso {n}: lo he cerrado sin aceptar nada "
                         f"({como}).", i=s["i"])
            self._forget_keep(s, tried)
            if tried is not None:      # (la consulta siguiente se lo cuenta a la IA; el título, dentro de la valla)
                tried.append(f"(ia atras: {undo.what(dict(own, title=''))}, que se abrió en el paso {n})")
                self._undone_seen = f"Lo que se ha cerrado al pedir atras: {que} (se abrió en el paso {n})."
            return True
        s = last
        if top not in ("menu", "dialog", "window") and self.snap_valid(s, self.i) and (s.get("by_ai") or s.get("blamed")):
            eff = self.effect_of(s)
            if eff["kind"] in undo.SURFACE or (eff["kind"] == "toggle" and not eff.get("wanted")):
                if self.back_out(s, eff) == "ok":
                    self._said_back(s, eff)
                    self._forget_keep(s, tried)
                    return True
                return False
        # (M85) si se ve algo abierto delante, se dice qué es (el alumno lo entiende y lo puede cerrar él); a la IA, sin el
        # título (va fuera de la valla), que no lo vuelva a pedir
        seen = self._seen_open(last)
        _trace("atras: no se cierra nada" + (f" (delante hay {seen['kind']}, caja {seen.get('box')})" if seen else ""))
        # (P3, MPR-6) no poder cerrar nada es un movimiento interno de la IA (va a «Ver detalles», no a la tarjeta); lo que
        # se ve abierto y no se puede cerrar sí lo ve el alumno, porque le pide que lo cierre él (aunque nazca de una
        # acción de la IA, A9)
        if seen:
            self.note(NOTHING_BACK_SEEN.format(que=undo.what(seen)), interno=False)
        else:
            self.note(NOTHING_BACK, interno=True)
        if tried is not None:      # (para que en la consulta siguiente no vuelva a pedir lo mismo)
            why = ("lo que hay abierto delante no se puede cerrar sin riesgo: el programa no puede asegurar que lo abriera él"
                   if seen else "no hay nada abierto por el programa que se pueda cerrar sin riesgo")
            tried.append(f"(ia rechazada: atras no se ha podido hacer porque {why}; no vuelvas a pedir atras)")
        return False

    def _open_snap(self, last):
        """La foto de `atras` con lo ABIERTO (menú, diálogo o ventana) que SIGUE abierto: (foto, efecto, clase de lo que hizo la
        última), o (None, None, clase). Empieza por la última foto de la máquina; si esa acción no puso nada encima (no cambió
        nada, o solo por dentro: la IA giró la rueda, pulsó Tab, marcó o escribió algo), lo que abrió ya no está o ya se
        deshizo, mira la de antes, siempre dentro de los 4 pasos (revisión 3: la foto de la IA tapaba la del paso que abrió el
        diálogo). Se para en lo que puso otra cosa delante o no se sabe qué es: un Escape caería ahí."""
        olds = (self.__dict__.get("_snap_old") or {}).get(self.cur, []) if last is not None else []
        top, lk = None, None
        for s in [last] + olds[::-1]:
            if s is None:
                break
            if s.get("out") == "ok":
                continue      # (ya cerrado: lo abierto antes puede seguir ahí)
            own = self._own_effect(s) if self._snap_near(s, self.i) else None
            if s is last:
                top = own and own["kind"]
            if not own:
                break
            if own["kind"] in ("menu", "dialog", "window"):
                lk = lk or self.look(fresh=True)
                if self._needs_student(lk):
                    break
                if self._still_open(own, lk):
                    return s, own, top
            elif own["kind"] not in UNDER:
                break
        return None, None, top

    def _snap_near(self, s, i):
        """¿La foto puede ser la de `atras` (G)? La de esta máquina, a 4 pasos o menos, sin captura, orden, máquina, alumno ni
        pregunta en medio y que no se haya cerrado ya (ni dejado el alumno): lo de `snap_valid` MENOS la regla de lo
        último mandado (la prueba de que es lo mismo es que lo abierto sigue ahí, medido ahora)."""
        if not s or s.get("out") in ("ok", "left") or s["vid"] != self.cur or not 0 <= i - s["i"] <= SPAN:
            return False
        return not any(self.steps[j]["fn"] in BREAKS for j in range(s["i"] + 1, min(i, len(self.steps))))

    def _own_effect(self, s, force=False):
        """El efecto de la acción de la foto con sus DOS capturas (`png` de antes, `after` del final de la acción), con las
        mismas claves que `effect_of` (sin guardarlo en la foto). None si no se puede medir. Si desde la acción no se ha
        mandado nada a la máquina (o solo lo que no abre nada: `snap_keep`), lo abierto que se ve AHORA manda sobre lo de
        `after` (M83, M85 y R4, V1 de verdad: el diálogo sale 5-8 s después del clic, y la captura del final de la acción
        aún no lo tiene o tiene el aviso «no responde» con otra caja). Si se ha mandado algo, vale lo abierto que midió
        `effect_of` al culpar, que lo mide siempre con la foto al día. Con `force`, solo lo de ahora aunque se haya mandado
        algo: para DECIR qué hay abierto (`_seen_open`), nunca para cerrarlo."""
        try:
            after = s.get("after")
            if after is None:
                return None
            items0 = ocr.read_union(s["png"])
            hit, m = s.get("hit"), self.machine()
            b = {"png": s["png"], "items": items0, "front": self._front_of(s["png"], items0),
                 "toggle": self._toggle_of(s["png"], hit)}
            fn = _fn_of(s)
            point = s.get("point") or (tuple(s["wheel"][0][:2]) if s.get("wheel") else None)
            eff, opened = None, ("menu", "dialog", "window")
            for late in ((True,) if force else (False, True)):
                if late:
                    if not force and (s.get("in1") is None or getattr(m, "last_input", None) != s["in1"]):
                        # (R4) sin mirada tardía vale lo que midió `effect_of` al culpar: lo mide siempre con la foto al día
                        # (nada mandado desde la acción), y la escalera ha podido mandar algo después (V1 de verdad)
                        old = s.get("eff")
                        if old and not s.get("done") and old["kind"] in opened:
                            eff = old
                        _trace(f"own_effect paso {s['i'] + 1}: sin mirada tardía (después se mandó otra cosa)"
                               + (f"; vale lo medido al culpar, clase {old['kind']}" if old is not None and eff is old else ""))
                        break
                    lk = self.look(fresh=True)
                    after, state, items1 = lk["png"], lk["state"], self._union(lk)
                else:
                    state, items1 = None, ocr.read_union(after)
                a = {"png": after, "items": items1, "front": self._front_of(after, items1), "state": state,
                     "toggle": self._toggle_of(after, hit)}
                got = undo.kind(fn, point, b, a, m.size(), fn in WANTED)
                got.update(items0=items0, fb=b["front"], items1=items1, fa=a["front"], state=state, png1=after,
                           toggle0=b["toggle"], toggle1=a["toggle"], size=m.size())
                # (R4) lo abierto que se ve AHORA manda sobre lo de la captura del final de la acción: allí puede salir el
                # aviso «no responde» o el diálogo a medio pintar, con otra caja (V1 de verdad)
                if eff is None or got["kind"] in opened:
                    eff = got
                _trace(f"own_effect paso {s['i'] + 1}: clase {got['kind']}" + (" (mirando ahora)" if late else ""))
            if not force and eff and eff["kind"] in opened:
                self._ai_seen(s, eff)
            return eff
        except core.Stopped:
            raise
        except Exception:  # noqa: BLE001  (sin poder medir, no se cierra nada)
            return None

    def _ai_seen(self, s, eff):
        """(M87) Lo que abrió encima una acción de la IA (o de la memoria, que también salió de ella), medido: un diálogo o
        una ventana con título. Se apunta (lo último de cada máquina) para `atras`, que lo puede cerrar más tarde aunque
        haya en medio una captura o más de 4 pasos, mientras siga delante (`_ai_open_still`)."""
        if s.get("by_ai") and eff["kind"] in ("dialog", "window") and eff.get("box") and len(undo._key(eff.get("title"))) >= 3:
            self.__dict__.setdefault("_ai_open", {})[s["vid"]] = (s, eff)

    def _ai_front(self, eff, png, items=None):
        """(M87) ¿La ventana de delante de `png` es lo abierto de `eff`? La caja de `gui.front` y la de `undo.kind` salen de
        sitios distintos y no siempre coinciden al píxel (V4 de verdad: la de «File Association Helper» sobresale 48 px por
        un lado y 16 por otro): basta con que se solapen en su mayor parte."""
        fa = self._front_of(png, items)
        return bool(fa) and _overlap(tuple(fa["box"]), tuple(eff["box"])) >= 0.6

    def _ai_open_still(self):
        """(M87, V4 de verdad) Para `atras`: lo que abrió una acción de la IA de esta práctica y se midió (`_ai_seen`), si
        SIGUE delante: la ventana de delante tiene su caja, su título sigue dentro y siguen la mayoría de sus textos. La
        prueba es esa (lo abrió la IA y no se ha ido), aunque haya en medio una captura o más de 4 pasos; lo que abrió un
        paso del autor no entra aquí. (foto, efecto) o (None, None)."""
        rec = None if self.on_pc() else (self.__dict__.get("_ai_open") or {}).get(self.cur)
        if not rec:
            return None, None
        s, eff = rec
        if s.get("done") or s.get("out") or s["vid"] != self.cur:
            return None, None
        lk = self.look(fresh=True)
        if self._needs_student(lk):
            return None, None
        box, title = tuple(eff["box"]), undo._key(eff.get("title"))
        titled = any(undo._key(it["text"]) == title and undo._inside(undo._centre(it) * 2, box, 0) for it in self._union(lk))
        if not titled or not self._ai_front(eff, lk["png"], dict.get(lk, "items")) or not self._still_open(eff, lk):
            _trace(f"atras: lo que abrió la IA en el paso {s['i'] + 1} ya no está delante")
            return None, None
        return s, eff

    def rect_ai_left(self, i, tried):
        """(M87, V4 de verdad) El paso `i` se da por perdido después de un rescate: si una acción de la IA (o de la memoria)
        de ese rescate dejó abierto encima un menú, un diálogo o una ventana que SIGUE abierto, se cierra antes de seguir,
        con las mismas pruebas y reglas que `atras` (§6: solo se deshace, sin aceptar nada), y se dice. Si delante se ve
        algo abierto que no se puede asegurar que abriera ella, solo se avisa con su título. Nunca lanza (salvo «Parar»)."""
        try:
            last = None if self.on_pc() else self._snaps().get(self.cur)
            olds = (self.__dict__.get("_snap_old") or {}).get(self.cur, []) if last is not None else []
            mine = [o for o in [last] + olds[::-1] if o and o.get("by_ai") and o["i"] == i]
            if not mine:
                return
            s, own, _top = self._open_snap(last)
            if own and s.get("by_ai") and s["i"] == i:
                _trace(f"paso {i + 1} perdido: cierra {own['kind']} que abrió la IA")
                if self.back_out(s, own) == "ok":
                    if not own.get("by_student"):
                        como = own["how"].replace(KEYBOARD, "").strip()
                        self.say(f"He cerrado {undo.what(own)}, que abrió la IA al intentar el paso {i + 1}, sin aceptar nada "
                                 f"({como}).", i=i)
                    self._forget_keep(s, tried)
                return      # (lo que no se ha podido cerrar ya lo ha dicho su tarjeta)
            seen = next((self._seen_open(o) for o in mine if not o.get("out")), None)
            if seen:
                self.note(f"Al intentar el paso {i + 1}, la IA ha podido dejar abierto {undo.what(seen)}, pero no puedo "
                          "asegurar que lo abriera ella: si sobra, ciérralo tú (con «Cancelar» o la X, sin aceptar nada).", i=i)
        except core.Stopped:
            raise
        except Exception as ex:  # noqa: BLE001  (un fallo aquí no puede parar la práctica)
            self._undoing = False
            _trace(f"rect_ai_left paso {i + 1}: {type(ex).__name__}: {ex}")

    def _seen_open(self, s):
        """(M85) Para el aviso de `atras` rechazado: lo que se ve abierto AHORA encima de lo que había antes de la última
        acción (un menú, un diálogo o una ventana), aunque no se pueda asegurar que lo abriera ella. Nunca se cierra por
        esto. None si no hay nada o no se puede medir."""
        if not self._snap_near(s, self.i):
            return None
        own = self._own_effect(s, force=True)
        return own if own and own["kind"] in ("menu", "dialog", "window") else None

    def _forget_keep(self, s, tried):
        """La acción de la IA que se ha tenido que deshacer no es una solución: se quita de lo probado que el motor guarda en
        la memoria (si no, la próxima vez se repetiría el mismo clic malo)."""
        keep = s.get("keep")
        while keep and tried is not None and keep in tried:
            tried.remove(keep)

    def _mem_undone(self, k, tried):
        """(S5c-10) La solución recordada para el paso `k` ha abierto algo que no tocaba y se deshace: se olvida ya, con su
        trampa y su cuenta de fallos (salieron de la misma vez), y se quita «(memoria)» de lo probado, para que la buena
        que salga ahora sí se guarde. En esta pasada se sigue esquivando el sitio malo (`self.avoid` no se toca)."""
        key = self.key(k)
        data = core.mem_load()
        if data.pop(key, None) is not None:
            self.write_mem("soluciones.json", data)
        traps = self._traps_file()
        if traps.pop(key, None) is not None:
            self.write_mem(TRAPS, traps)
        try:
            fails = json.loads((core.MEM / "soluciones-fallos.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            fails = {}
        if isinstance(fails, dict) and fails.pop(key, None) is not None:
            self.write_mem("soluciones-fallos.json", fails)
        while "(memoria)" in tried:
            tried.remove("(memoria)")
        self.note("La solución que recordaba para este paso abre algo que no tocaba: la olvido.", i=k, interno=True)  # (P3)

    def avoided(self, i, hit):
        """¿Ese acierto es un sitio malo del paso `i` (a 20 px o menos de donde ya se pulsó y salió algo que no tocaba, o el
        mismo renglón)? Lo de esta práctica y la trampa de otras veces (`evitar.json`, cargada en `self.avoid` al empezar)."""
        bad = (self.__dict__.get("avoid") or {}).get(i)
        if not bad or not hit:
            return False
        line = ocr.fold(str(hit.get("text") or ""))
        return any((b.get("x") is not None and _dist((hit["x"], hit["y"]), (b["x"], b["y"])) <= AVOID_PX)
                   or (b.get("line") and line == b["line"]) for b in bad)

    def vetoed(self, text):
        """(Segundo añadido, J) Un paso que no encuentra su texto porque el único que se ve tal cual (`vetoed_seen`, lo que
        `_hits` acaba de descartar por `avoided`) es el que ya se pulsó: nunca «No encuentro el texto», que no es verdad.
        Lanza `core.Vetoed` (buscarlo de otras maneras no sirve); si no, no hace nada."""
        if any(h.get("rank", 9) < 2 for h in self.__dict__.get("vetoed_seen") or ()):
            r = self.__dict__.get("_rect") or {}
            que = (r.get("first") or {}).get("what") or "algo que no tocaba"
            raise core.con_motivo(core.Vetoed(f"El único «{text}» que veo es el que ya pulsé y abrió {que}: no lo vuelvo a "
                                              "pulsar."), "no_encuentro")

    # ---------------------------------------------------------------- rectificar

    def _said_back(self, s, eff):
        """A2 (o A7, si era un interruptor): lo que se ha comprobado, nada más. Si lo ha deshecho el alumno, nada."""
        if eff.get("by_student"):
            return
        if eff["kind"] == "toggle":
            self.note(f"Sin querer he cambiado el interruptor de «{self._where(s)}»; lo he vuelto a dejar como estaba.", i=s["i"])
        else:
            como = eff["how"].replace(KEYBOARD, "").strip()
            self.say(f"He cerrado {undo.what(eff)} sin aceptar nada ({como}): la pantalla vuelve a estar como antes.", i=s["i"])

    def rect_rung(self, i, e, tried):
        """El peldaño de rectificar de la escalera (§7): culpar, volver atrás y decir al motor cómo seguir. None (la escalera
        de siempre sigue), "retry" (repetir `i`: lo esperado ya se ve), "rewind" (volver al paso de la acción y repetirlo con
        su escalera entera, esquivando el sitio malo) o "deps" (no ha salido: `rect_deps`). Nunca lanza (salvo «Parar»): un
        fallo aquí no puede parar la práctica."""
        try:
            if self.author_b(i) and not isinstance(e, core.Misstep):
                return None      # el autor ya previó qué hacer si este paso falla (su `si_falla`): primero lo suyo
            # (con D2/D4 el paso no ha fallado: su `si_falla` corre DESPUÉS de deshacer, como rectificación; F2)
            self._tried_note = None
            got = self.blame(i, e)
            note = self.__dict__.pop("_tried_note", None)
            if note and note not in tried:
                tried.append(note)      # (lo leerá la IA)
            if not got:
                return None
            s, eff, trig = got
            s["blamed"] = True
            k = s["i"]
            if trig in ("ia", "d0"):      # solo se deshace, para que el reintento empiece limpio
                mem = trig == "ia" and s["fn"] != "ia" and "(memoria)" in tried      # (la foto es de lo recordado)
                if mem:
                    self._mem_undone(k, tried)
                if self.back_out(s, eff) == "ok":
                    self._said_back(s, eff)
                    self._forget_keep(s, tried)
                    if trig == "ia":      # (la consulta siguiente se lo cuenta a la IA: `tried_text`)
                        # fuera de la valla, solo la clase («un diálogo»); su título, leído en la pantalla, va en lo
                        # visto (`undone_seen`), dentro de la valla
                        who = ("memoria deshecha", "la solución recordada de otra vez") if mem else \
                            ("ia deshecha", "tu acción anterior")
                        tried.append(f"({who[0]}: {s.get('action') or ''} | {undo.what(dict(eff, title=''))})")
                        self._undone_seen = f"Lo que abrió {who[1]} (el programa ya lo ha cerrado): {undo.what(eff)}."
                return None
            if self.onfail == "ask":      # no se deshace nada solo: se le cuenta al alumno y se le ofrece el Escape
                self._why_extra = (i, f" (Lo que ha pasado: al hacer el paso {k + 1} se ha abierto {undo.what(eff)}, que no "
                                      "tocaba.)")
                if eff["kind"] in ("menu", "dialog"):
                    self._offer_escape = i
                return None
            r, info = self._rect, self._rect_info(s, eff, i)
            hit = s.get("hit") or {}
            line = ocr.fold(hit["text"]) if hit.get("text") else ""
            if r is None or r["k"] != k:
                r = self._rect = {"k": k, "i": i, "tries": 0, "tried": [], "fixes": [], "ai": None, "how": "", "lines": [],
                                  "first": info, "last": info, "skip": False, "r1": False,
                                  "weak": "W" in (eff.get("proof") or ())}
                if self._rect_n >= RECT_RUN:      # (A9) a partir de la 5.ª solo se deshace: «deps» lo da por perdido
                    if self.back_out(s, eff) == "ok":
                        self._said_back(s, eff)
                    self.say(f"Ya he corregido {RECT_RUN} pasos en esta práctica: el paso {k + 1} lo dejo como estaba antes y "
                             "sigo sin él.", "warn", i=k)
                    return "deps"
                self._rect_n += 1
            else:
                r["i"], r["last"] = max(r["i"], i), info
            if line and line not in r["lines"] and "W" in (eff.get("proof") or ()) and (hit.get("rank", 0) >= 2 or hit.get("loose")):
                r["lines"].append(line)      # (J: la trampa, solo un renglón PARECIDO pulsado con acierto flojo)
            r["tries"] += 1
            self.say(f"Creo que el paso {k + 1} ({self._step_desc(s)}) no ha salido bien: {self._because(s, eff)}. Vuelvo atrás "
                     "para hacerlo otra vez.", "warn", i=k)
            got = self.back_out(s, eff)
            r["how"], r["skip"] = eff.get("how", ""), got == "skip"
            if got == "left":
                self._rect = None
                return None
            if got == "ok":
                self._said_back(s, eff)
            elif not eff.get("how"):      # (segundo añadido, H: A12) después de A1, nunca en silencio
                self.say(f"No sé qué ha cambiado en la pantalla al hacer el paso {k + 1}: no toco nada.", "warn", i=k)
            return self._rect_next(r, s, e, i)
        except core.Stopped:
            raise
        except Exception as ex:  # noqa: BLE001
            self._undoing = False
            self.say(f"No he podido comprobar si la acción anterior abrió algo que no tocaba ({type(ex).__name__}: {ex}).",
                     "warn")
            return None

    def why_extra(self, i):
        """Lo que se añade a la tarjeta de error del paso `i` en modo «parar y preguntarte» (§7, paso 2): una sola vez y solo
        para ese paso (si la escalera siguió por otro camino, no se cuela en la tarjeta de otro)."""
        got = self.__dict__.pop("_why_extra", None)
        return got[1] if got and got[0] == i else ""

    def _because(self, s, eff):
        """El «porque» del aviso A1."""
        kind = eff["kind"]
        if kind in undo.SURFACE or kind == "student":
            return f"he pulsado «{self._where(s)}» y se ha abierto {undo.what(eff)}, que no tocaba"
        if kind == "toggle":
            return f"ha cambiado sin querer el interruptor de «{self._where(s)}»"
        return f"después no aparece «{self._expected(self.probes(s['i']))}»"

    # ---------------------------------------------------------------- rectificar: R0, R1, R2 y «deps» (§7-§9)

    def _want(self, k, i):
        """Lo que tenía que verse después del paso `k`, para los mensajes («Cableado» o «VPN»): lo de `probes`, el «qué se
        ve» de la captura que lo ha visto mal (D4) o lo que espera el paso. "" si no se sabe."""
        want = self._expected(self.probes(k))
        if not want and i < len(self.steps) and self.steps[i]["fn"] == "captura_vm":
            want = self._filled(self.steps[i]["a"][0])
        want = want or self.expect(k)["expect"]
        return want if "» o «" in want else "» o «".join(t.strip() for t in str(want).split("|") if t.strip())

    def _rect_info(self, s, eff, i):
        """Lo que se cuenta de la acción culpada, en los avisos y a la IA (sin secretos). `after`: la pantalla con lo que abrió
        (la mirada de `effect_of`), la foto del fallo si no se consigue (la pantalla ya está como antes)."""
        return {"fn": s["fn"], "target": str(s["a"][0] if s["a"] else ""), "where": self._where(s), "what": undo.what(eff),
                "kind": eff["kind"], "desc": self._step_desc(s), "after": eff.get("png1") or s.get("after"),
                "want": self._want(s["i"], i)}

    def _targets(self, k):
        """Lo que busca el paso `k` (sus alternativas, sin mayúsculas ni acentos): eso nunca se apunta como sitio malo."""
        a = self.steps[k]["a"] if k < len(self.steps) else []
        want = [self.swap.get(k) or "", str(self._filled(a[0]) if a else "")]
        return {ocr.fold(t) for w in want for t in w.split("|") if t.strip()}

    def _rect_next(self, r, s, e, i):
        """Los pasos 4-8 de §7, con la pantalla ya vuelta atrás: apuntar el sitio malo; R0 (lo que tocaba ya se ve); R1 (el
        paso se repite con su escalera entera, sin IA de más y sin pulsar ahí); R2 (la IA dice cómo hacerlo bien); o «deps»."""
        k, fn = r["k"], s["fn"]
        point, hit = s.get("point"), s.get("hit") or {}
        eff = s.get("eff") or {}
        weak = r["weak"] = self._weak(s, eff)      # (medido otra vez: tras una pantalla del alumno, `eff` se vuelve a calcular)
        if point and hit and weak:      # 4. el sitio malo: `_hits`, `click` y `unstick` ya no lo usan en este paso
            # (J: solo con acierto flojo; si fue firme, el sitio es el bueno y vetarlo deja el paso sin poder repetirse)
            # (el renglón, solo si era un texto PARECIDO: el mismo texto que busca el paso se veta solo por su sitio)
            line = ocr.fold(hit.get("text") or "") if hit.get("rank", 0) >= 2 or hit.get("loose") else ""
            self.avoid.setdefault(k, []).append({"x": point[0], "y": point[1],
                                                 "line": "" if line in self._targets(k) else line})
        probes = self.probes(k)
        if probes:      # R0: al cerrar lo abierto, ya se ve lo que tocaba
            lk = self.look(fresh=True)
            if all(self.probe_seen(p, self._union(lk), lk["png"]) for p in probes):
                if k == i:
                    self.__dict__.setdefault("skip", set()).add(k)      # (lo que pedía ya está: no se vuelve a pulsar)
                return "retry"
        if r["tries"] == 1 and self.author_b(k):      # (F2) el plan B del autor para ese paso, en vez de R1
            r["planb"] = self.block_end(k) + 1
            return "rewind"
        # R1 solo si repetirlo puede salir distinto (J): hubo un sitio malo que esquivar, o lo de delante era otra ventana.
        # Con acierto firme el mismo clic abriría lo mismo
        again = fn in RETRY_FN and (weak or eff.get("kind") == "focus")
        if r["tries"] == 1 and again and self.onfail in ("ia", "auto"):      # R1, gratis
            r["tried"], r["r1"] = ["(rectificando)"], True
            return "rewind"
        if self.onfail == "ia" and (r["tries"] == 2 or (r["tries"] == 1 and not again)):      # R2, con la IA
            calls = self.__dict__.get("_ai_calls") or {}
            # (sin consultas libres en la práctica, no se dice «Pregunto a la IA» para luego no preguntar)
            per_step, per_run, _secs = recover.topes()      # (P1: el tope de tiempo lo lleva el propio `ai_help`)
            ready = bool(ai.ready()) and not ai.resting() and sum(calls.values()) < per_run
            # (NUEVO-E1-2) un paso por el que ya no se pregunta (R9, o un bucle que repite solo) está en `recover.CLOSED`,
            # con su cuenta de consultas de verdad: no se le pregunta otra vez al rectificar
            if ready and calls.get(k, 0) < per_step and k not in (self.__dict__.get(recover.CLOSED) or ()):
                self.say(f"Pregunto a la IA cómo se hace bien el paso {k + 1}…", i=k)
                with self.at(k):
                    ok = self.ai_help(k, str(e), r["tried"])
                if ok:
                    lk = self.look(fresh=True)
                    if probes and all(self.probe_seen(p, self._union(lk), lk["png"]) for p in probes):
                        self.__dict__.setdefault("skip", set()).add(k)      # la acción de la IA ya lo ha hecho: no se repite
                    return "rewind"
            elif not ready and not self.__dict__.get("_a10_said"):
                self._a10_said = True
                self.say("Lo he deshecho, pero no tengo la IA disponible para buscar la manera buena.", "warn", i=k)
        return "deps"

    def rect_query(self, k, error, tried):
        """Lo que recibe la IA al rectificar el paso `k` (§7), en lugar de lo de siempre: (error, lo que se añade al contexto,
        lo que se añade a lo visto). Lo leído en la pantalla (dónde se pulsó, qué se abrió) va en lo visto, DENTRO de la
        valla; en el contexto, solo lo del guion y del programa. Todo sin secretos. (`error` y `tried` los cuenta `ai_help`.)"""
        r = self.__dict__.get("_rect") or {}
        info, n, hide = r.get("last") or r.get("first") or {}, k + 1, self.hidden()
        want = info.get("want", "")
        if info.get("kind") == "toggle":
            err = f"Mi acción no ha dado lo esperado: después del paso {n} ha cambiado sin querer un interruptor."
        elif want:
            err = f"Mi acción no ha dado lo esperado: después del paso {n} no aparece «{want}»."
        else:
            err = f"Mi acción no ha dado lo esperado: después del paso {n} la pantalla no es la que tocaba."
        undone = ("No había nada que deshacer." if r.get("skip") else "El programa ya ha deshecho lo que abrió (sin aceptar "
                  "nada) y la pantalla vuelve a ser la de antes de ese paso.")
        weak = r.get("weak", True)
        extra = (f"RECTIFICAR UN PASO. El paso {n} se hizo y no dio lo esperado. {undone} Di UNA acción que lleve a hacer BIEN "
                 f"el paso {n} desde la pantalla de ahora; después el programa repetirá el paso {n} tal como está escrito"
                 + (", sin volver a pulsar donde se equivocó." if weak else ".") +
                 " Si lo que busca el paso no está a la vista, gira la rueda sobre la lista donde debería estar (roda_n). Si "
                 "algo abierto por error sigue estorbando, contesta atras.")
        if want:
            extra += f"\nLo que tenía que verse después: «{want}»."
        fn, where, target, kind = info.get("fn"), info.get("where", ""), info.get("target", ""), info.get("kind")
        if fn == "tecla":
            did = f"- Pulsé la tecla {target}."
        elif fn in ("roda", "roda_fins"):
            did = "- Giré la rueda."
        elif fn == "omple":
            did = f"- Escribí en el campo «{target}»."
        elif fn in LABELLED and target and not weak:      # (J) acierto firme: se pulsó justo lo que decía el paso
            did = f"- Hice clic en el texto exacto «{where}»."
        elif fn in LABELLED + ICONS and target:
            did = f"- Hice clic en «{where}» buscando «{target}»."
        else:
            did = f"- Hice clic en «{where}»."
        if kind in undo.SURFACE or kind == "student":
            got = f"- Se abrió {info.get('what')}."
        elif kind == "toggle":
            got = f"- Cambió el interruptor de «{where}»."
        else:
            got = "- Cambió la pantalla dentro de la misma ventana."
        how = str(r.get("how") or "").replace(KEYBOARD, "").strip()
        if r.get("skip") or not how:
            back = "- No había nada que cerrar."
        elif how.startswith(("cuando lo has", "a mano")):
            back = "- Lo cerró el alumno: la pantalla vuelve a ser la de antes."
        elif how == ALREADY:
            back = "- Ya se había cerrado sin tocar nada: la pantalla vuelve a ser la de antes."
        else:
            back = f"- Lo cerré {how}: la pantalla vuelve a ser la de antes."
        rows = [f"Lo que ha pasado en el paso {n} (medido por el programa; los textos son de la pantalla):", did, got, back]
        if r.get("r1") and r.get("tries", 0) >= 2:
            done = "; ".join(self.tried_text(k, r.get("tried") or [])) or "repetí el paso sin pulsar donde me equivoqué"
            rows.append(f"- Ya lo intenté otra vez sin la IA: {done[:300]}.")
        return ai.mask(err, hide), ai.mask(extra, hide), ai.mask("\n".join(rows), hide)

    def rect_rewind(self):
        """«rewind» (§9): se vuelve al paso de la acción. Devuelve (paso, lo probado): la MISMA lista de la rectificación, así
        lo que pruebe el paso repetido se va apuntando ahí."""
        r = self._rect
        self._back_to(r["k"], r["i"])
        planb = r.pop("planb", None)      # (F2) el `si_falla` del autor para ese paso: el motor lo corre como plan B
        if planb is not None:
            r["used_b"] = True
            return planb, r["tried"]
        return r["k"], r["tried"]

    def _back_to(self, k, last):
        """Para repetir desde el paso `k`: lo de los pasos k…last ya no cuenta como hecho (se va a repetir); lo de después,
        sí. Lo que sumaron sus `context` se quita: al repetirlos se vuelve a sumar (si no, la IA lo recibiría dos veces)."""
        for j in sorted((j for j in self.done_steps if k <= j <= last and self.steps[j]["fn"] == "context"), reverse=True):
            text = self.subst(self.steps[j]["a"][0]) if self.steps[j]["a"] else ""
            for name in ("ctx_part", "ctx_all"):
                cur = str(getattr(self, name, "") or "")
                at = cur.rfind(text) if text else -1
                if at >= 0:
                    setattr(self, name, f"{cur[:at].rstrip()} {cur[at + len(text):].lstrip()}".strip())
                    break
        # (solo k…last: en la segunda vuelta del desatasco, lo de los apartados de después ya está hecho y en el documento)
        self.done_steps[:] = [j for j in self.done_steps if not k <= j <= last]
        skip = self.__dict__.get("skip")
        if skip:
            skip.difference_update(range(k + 1, last + 1))
        self.failed[:] = [f for f in self.failed if not k <= f["i"] <= last]
        # (no hay capturas: una captura en medio corta la foto)
        self.entries[:] = [e for e in self.entries if not k <= e[0] <= last]
        self._checked = None

    def rect_step_ok(self, i, tried):
        """Un paso ha salido bien con una rectificación abierta (§9). El de la acción (`k`): sus arreglos se guardan aparte
        (van a la memoria solo si al final sale lo que lo comprueba) y no pone el FRENO a 0. El que lo comprueba, o uno de
        después: se cierra; la solución y la trampa van a la memoria y queda el aviso A4. True si `_main` no tiene que guardar
        nada de este paso ni poner el FRENO a 0 (ya lo hace esto)."""
        r = self.__dict__.get("_rect")
        if not r or i < r["k"]:
            return False
        held = i == r["k"]
        if held:
            r["fixes"] = [t for t in tried if not t.startswith(("(", "reintenta", "clic_marca"))]
            r["mem"] = "(memoria)" in tried
        if i < r["i"]:
            return held
        self._rect = None
        k, first = r["k"], r["first"]
        if r["fixes"] and not r.get("mem"):
            core.mem_save(self.key(k), r["fixes"])
        self._trap_save(k, r["lines"])
        acts = [t[5:-1] for t in r["tried"] if t.startswith("(ia: ")]
        done = "he seguido con el plan B del código" if r.get("used_b") and not acts else \
            f"lo he hecho bien{' con ayuda de la IA' if acts else ''}"
        self.note(f"Paso {k + 1}: la primera vez pulsé «{first['where']}» y salió {first['what']}, que no tocaba. Lo he "
                  f"deshecho y {done}. Repasa la captura de ese punto.", i=k)
        self._fails_row = 0
        how = str(r["how"] or "").replace(KEYBOARD, "").strip() or "sin tocar nada"
        way = f"con la IA ({acts[-1]})" if acts else "con el plan B del código" if r.get("used_b") else \
            "repetido sin IA" if r["r1"] else "sin repetir"
        self.say(f"RECTIFICA paso {k + 1}: {first['what']} · cerrado {how} · {way} · bien", i=k)
        return held

    def rect_deps(self, i, counted=False):
        """La rectificación no ha salido (§9): la pantalla se deja como estaba, el paso de la acción se da por perdido (cuenta
        UNA vez para el FRENO; con `counted` ya lo ha contado su escalera) y los que dependían de él, hasta `i`, van a los
        fallados sin contar (las variables que leyeron se olvidan: se leyeron en una pantalla equivocada). Devuelve el paso
        por el que seguir: el de la acción si el alumno elige «Reintentar» en el FRENO; si no, el de detrás de `i` (así corre
        su `si_falla`, si lo hay)."""
        r, self._rect = self._rect, None
        k, last = r["k"], max(i, r["i"])
        self._tidy(i)
        if not counted:
            first = r["first"]
            msg = (f"No he conseguido hacer bien el paso {k + 1} ({first['desc']}): he dejado la pantalla como estaba antes de "
                   "tocarlo. Al acabar, hazlo tú a mano.")
            if not r.get("weak", True) and first.get("want"):      # (J: A5b) se pulsó lo que decía el paso
                msg = (f"El paso {k + 1} ({first['desc']}) se ha hecho, pero después no aparece «{first['want']}»: puede que "
                       "en esta máquina se llame de otra manera o haga falta otro paso antes. He dejado la pantalla como "
                       "estaba. Al acabar, repásalo tú.")
            # (desatasco) ya ha tenido su segunda vez (vuelta atrás y repetición): no se deja para el final
            err = core.con_motivo(vmlib.VMError(msg), "no_encuentro", rectificado=True)
            with self.at(k):
                nxt = self.give_up(k, err, png=(r.get("last") or first).get("after"))
            if nxt <= k:      # «Reintentar» en el FRENO: el paso empieza de cero
                self._back_to(k, last)
                return k
        for j in range(k + 1, min(last + 1, len(self.steps))):
            st = self.steps[j]
            if st["fn"] in ("titol", "text"):
                if not any(e[0] == j for e in self.entries):      # (la vuelta atrás lo quitó del documento: vuelve)
                    with self.at(j):
                        self.step(st)
                continue
            if st.get("c") or st["fn"] == "context":
                continue
            # (P3) `por`: el paso que no salió; la tarjeta final los agrupa con él («y por eso tampoco los pasos 6 y 7»)
            self.failed.append({"i": j, "msg": f"dependía del paso {k + 1}", "por": k})
            self.note(f"No hago el paso {j + 1}: dependía del paso {k + 1}, que no ha salido.", i=j, interno=True)
            if st["fn"] in dsl.VAR_FIRST and st["a"]:
                self.vars.pop(str(st["a"][0]).strip(), None)
        self.done_steps[:] = [j for j in self.done_steps if not k <= j <= last]
        return self.block_end(last) + 1

    def _tidy(self, i):
        """Antes de dar por perdida una rectificación: si lo último que hizo la app (el paso repetido o la acción de la IA)
        dejó algo abierto encima, se cierra con la lista cerrada de siempre. Sin IA."""
        s = None if self.on_pc() else self._snaps().get(self.cur)
        if not self.snap_valid(s, i):
            return
        try:
            eff = self.effect_of(s)
            if eff["kind"] in undo.SURFACE + ("toggle",) and self.back_out(s, eff) == "ok":
                self._said_back(s, eff)
        except core.Stopped:
            raise
        except Exception:  # noqa: BLE001  (limpiar es un extra: si no se puede mirar, se sigue)
            self._undoing = False

    # ---------------------------------------------------------------- la trampa: los sitios malos de otras veces

    def _traps_file(self):
        try:
            data = json.loads((core.MEM / TRAPS).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def traps(self):
        """Los sitios malos que se recuerdan de otras veces (`evitar.json`), por paso: {i: [{"line"}]}. Se cargan al empezar
        en `self.avoid`: así `_hits` y `unstick` no vuelven a pulsar esos renglones."""
        data, out = self._traps_file(), {}
        for j in range(len(self.steps) if data else 0):
            lines = data.get(self.key(j))
            if isinstance(lines, list) and lines:
                out[j] = [{"line": str(x)} for x in lines[-TRAP_MAX:] if x]
        return out

    def _trap_save(self, k, lines):
        """La trampa del paso `k` en `evitar.json` ({clave del paso: [renglones]}): la próxima vez no se pulsan. Como mucho 5,
        y nunca lo que busca el propio paso."""
        lines = [x for x in lines if x and x not in self._targets(k)]
        if not lines:
            return
        data, key = self._traps_file(), self.key(k)
        old = data.get(key)      # (un archivo tocado a mano puede traer otra forma: solo vale una lista de textos)
        old = [x for x in old if isinstance(x, str)] if isinstance(old, list) else []
        data[key] = list(dict.fromkeys([*old, *lines]))[-TRAP_MAX:]
        self.write_mem(TRAPS, data)
