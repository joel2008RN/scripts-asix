"""El ejecutor: recorre los pasos de una práctica y los hace dentro de la VM.

Va en un hilo propio. Cuando necesita a la persona (acción manual, un dato, un
fallo) deja una pregunta en `prompt` y espera la respuesta.
"""
import base64
import datetime
import json
import os
import re
import threading
import time
from pathlib import Path

import ai
import eyes
import icons
import rescue
import vm as vmlib

STUDENT_VARS = ("ALUMNE", "COGNOM", "INICIALS", "USUARI")
STUDENT_ASK = {"ALUMNE": "Nombre y apellidos", "COGNOM": "Primer apellido, sin acentos ni espacios",
               "INICIALS": "Iniciales en minúsculas", "USUARI": "Usuario de la máquina virtual (el que sale con whoami)"}
CONF = Path(os.environ.get("SCRIPTS_ASIX_CONF", Path.home() / ".config/practiques-asix.conf"))
VAR_RE = re.compile(r"\$(\{)?([A-Za-z_][A-Za-z0-9_]*)(\})?")


MEM = Path(os.environ.get("SCRIPTS_ASIX_MEM", Path.home() / ".local" / "share" / "scripts-asix" / "memoria"))


def mem_load():
    try:
        return json.loads((MEM / "soluciones.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def mem_save(key, actions):
    data = mem_load()
    data[key] = actions[-3:]
    try:
        MEM.mkdir(parents=True, exist_ok=True)
        (MEM / "soluciones.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def icon_file(desc):
    slug = re.sub(r"[^a-z0-9]+", "-", vmlib.norm(desc)).strip("-")[:60] or "icono"
    return MEM / "iconos" / (slug + ".png")


class Stopped(Exception):
    pass


def load_student():
    try:
        lines = CONF.read_text(encoding="utf-8").split("\n")
    except OSError:
        lines = []
    return {k: (lines[i].strip() if i < len(lines) else "") for i, k in enumerate(STUDENT_VARS)}


def save_student(d):
    CONF.parent.mkdir(parents=True, exist_ok=True)
    CONF.write_text("\n".join(str(d.get(k, "")).replace("\n", " ").strip() for k in STUDENT_VARS) + "\n", encoding="utf-8")


class Run:
    def __init__(self, doc, layout="es", start=0, out_root=None, onfail="ask"):
        self.doc, self.layout, self.start, self.onfail = doc, layout, start, onfail
        self.failed, self.notes = [], []     # pasos que no han salido y avisos para repasar
        self.vm_real, self.err_prev, self.last_png = {}, {}, None
        self.steps = doc.get("steps") or []
        self.status, self.i, self.log, self.prompt = "running", start, [], None
        self.screen, self.result, self.done_steps = None, None, []
        self._answer, self._event, self._stop = None, threading.Event(), False
        self.vars = {k: v for k, v in load_student().items() if v}
        self.vms, self.vm_names, self.cur = {}, {"vm": "la máquina virtual"}, "vm"
        self.entries, self.n = [], 0
        self.outdir = Path(out_root or Path.home() / "practiques") / (doc.get("practica") or "practica")
        self._last_shot = 0
        self.progress = self.outdir / "progres.json"
        self.vm_hint = {}
        self.swap = {}       # paso → texto que hay que buscar en su lugar (el mismo botón con otro nombre)
        self.last_point = None
        if start > 0:
            self.load_progress()
        else:      # al repetir la práctica entera se recuerda qué máquina era cada una, si sigue encendida
            try:
                self.vm_hint = json.loads(self.progress.read_text(encoding="utf-8")).get("vms") or {}
            except (OSError, ValueError, AttributeError):
                pass
        # qué variables existen en cada paso: las del alumno y las de las preguntas anteriores
        known, self.known = set(STUDENT_VARS), []
        for st in self.steps:
            self.known.append(set(known))
            if st["fn"] == "pregunta":
                known.add(st["a"][0].strip())
        threading.Thread(target=self._main, daemon=True).start()

    # ---------------------------------------------------------------- comunicación con la ventana

    def state(self):
        return {"status": self.status, "i": self.i, "log": self.log[-200:], "prompt": self.prompt,
                "result": self.result, "done": self.done_steps, "failed": self.failed, "notes": self.notes[-40:], "doc": self.doc.get("id"),
                "vm": self.vms[self.cur].name if self.cur in self.vms else None}

    def answer(self, value):
        self._answer = value
        self._event.set()

    def stop(self):
        self._stop = True
        self._event.set()

    def say(self, msg, kind="info"):
        self.log.append({"i": self.i, "msg": msg, "kind": kind})

    def note(self, msg):
        """Aviso que no para la práctica pero conviene repasar al final."""
        self.say(msg, "warn")
        self.notes.append({"i": self.i, "msg": msg})

    def add(self, kind, *rest):
        self.entries.append((self.i, kind, *rest))

    def load_progress(self):
        """Al retomar desde un paso, recupera lo que ya se había hecho antes de ese paso."""
        try:
            d = json.loads(self.progress.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        self.entries = [tuple(e) for e in d.get("entries", []) if e[0] < self.start]
        self.n = sum(1 for e in self.entries if e[1] == "img")
        for k, v in (d.get("vars") or {}).items():
            self.vars.setdefault(k, v)
        self.vm_real = d.get("vms") or {}

    def save_progress(self):
        try:
            self.outdir.mkdir(parents=True, exist_ok=True)
            self.progress.write_text(json.dumps({"entries": self.entries, "vars": self.vars, "vms": self.vm_real},
                                                ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    def ask(self, kind, text, **extra):
        self._event.clear()
        self._answer = None
        self.prompt = {"kind": kind, "text": text, **extra}
        self.status = "waiting"
        while not self._event.wait(1.0):
            self.refresh()
        self.prompt, self.status = None, "running"
        if self._stop:
            raise Stopped()
        return self._answer

    def refresh(self, force=False):
        """Actualiza la imagen de la VM que se ve en la ventana."""
        if self.cur in self.vms and (force or time.time() - self._last_shot > 1.2):
            try:
                self.screen = self.vms[self.cur].screenshot()
            except Exception:  # noqa: BLE001
                pass
            self._last_shot = time.time()

    def sleep(self, secs):
        end = time.time() + secs
        while True:
            if self._stop:
                raise Stopped()
            self.refresh()
            left = end - time.time()
            if left <= 0:
                return
            time.sleep(min(0.2, left))

    # ---------------------------------------------------------------- piezas

    def value(self, name):
        if not self.vars.get(name):
            self.vars[name] = str(self.ask("pregunta", STUDENT_ASK.get(name, f"Hace falta el dato {name}"), var=name) or "").strip()
            if name in STUDENT_VARS:
                save_student({**load_student(), **{k: self.vars.get(k, "") for k in STUDENT_VARS if self.vars.get(k)}})
        return self.vars[name]

    def subst(self, s):
        known = self.known[self.i]

        def rep(m):
            if m.group(2) in known and bool(m.group(1)) == bool(m.group(3)):
                return self.value(m.group(2))
            return m.group(0)
        return VAR_RE.sub(rep, re.sub(r"[\r\n\t]+", " ", s or "").strip())

    def machine(self):
        if self.cur not in self.vms:
            label = self.vm_names.get(self.cur, self.cur)
            taken = {v.name for v in self.vms.values()}
            name = self.vm_real.get(self.cur)
            hint = self.vm_hint.get(self.cur)
            if not name and hint in vmlib.running_vms() and hint not in taken:
                name = hint
                self.say(f"Uso «{name}» como {label}, igual que la última vez.")
            while name not in vmlib.running_vms():
                free = [n for n in vmlib.running_vms() if n not in taken]
                ids = {st["a"][0].strip() for st in self.steps if st["fn"] == "vm"} | {"vm"}
                if name:      # ya sabíamos cuál era, pero está apagada
                    self.ask("manual", f"La máquina «{name}» no está encendida. Enciéndela y pulsa Continuar.")
                elif not free:
                    self.ask("manual", f"No hay ninguna máquina libre encendida en VirtualBox. Enciende {label} y pulsa Continuar.")
                elif len(free) == 1 and len(ids) <= 2 and not taken:
                    name = free[0]
                else:
                    name = self.ask("vm", f"¿Cuál de estas es {label}?", options=free)
            self.vms[self.cur] = vmlib.VM(name, self.layout)
            self.vm_real[self.cur] = name
            self.say(f"{label} = «{name}»")
            for n in self.vms[self.cur].ready():
                self.note(n)
            self.refresh(force=True)
        return self.vms[self.cur]

    def reconnect(self):
        """Se suelta de la VM para volver a conectar en el siguiente intento."""
        m = self.vms.pop(self.cur, None)
        if m:
            m.close()

    def awake(self):
        """Pantalla de la VM; si está apagada o en negro, intenta despertarla."""
        m = self.machine()
        png = m.screenshot()
        if vmlib.is_blank(png):
            m.wake()
            self.sleep(1.5)
            png = m.screenshot()
            if vmlib.is_blank(png):
                if getattr(self, "_blank_at", None) != self.i:
                    self._blank_at = self.i
                    self.note("La pantalla de la VM está en negro o apagada.")
        return png

    def settle(self, limit=8):
        """Espera a que la pantalla de la VM deje de cambiar (la comanda ha acabado de escribir su salida)."""
        m, end = self.machine(), time.time() + limit
        prev, calm = m.screenshot(), 0
        while time.time() < end:
            self.sleep(0.4)
            cur = m.screenshot()
            calm = calm + 1 if vmlib.same_screen(prev, cur) else 0
            prev = cur
            if calm >= 2:
                break
        self.screen = prev
        return prev

    def after_command(self, cmd, next_fn):
        """Mira la pantalla después de una comanda: contraseña pendiente, errores, o que no se haya escrito."""
        # se espera a que la terminal vuelva a mostrar su indicador: la comanda ha terminado
        m, end = self.machine(), time.time() + 12
        height = m.size()[1]
        while True:
            png = self.settle(4)
            items = vmlib.read_screen(png)
            if vmlib.prompt_back(items, height) or vmlib.asks_password(items, height) or time.time() > end:
                break
            self.sleep(0.8)
        self.last_cmd, self._err_stale = cmd, False
        if vmlib.asks_admin(items):
            self.admin_prompt(items)
            return
        if next_fn != "escriu" and vmlib.asks_password(items, self.machine().size()[1]):
            self.ask("manual", "La VM está pidiendo una contraseña. Escríbela tú en la VM, pulsa Enter allí y luego Continuar.")
            return
        errs = vmlib.error_counts(items)
        new = [e for e, n in errs.items() if n > self.err_prev.get(e, 0)]
        self.err_prev = errs
        if new:
            self.note(f"Después de «{cmd[:50]}» aparece en pantalla: {', '.join(new)}.")
        first = cmd.split()[0] if cmd.split() else ""
        if first not in ("clear", "cls", "reset", "exit", "logout") and not errs and not vmlib.shows_command(items, cmd):
            self.sleep(1.2)       # segunda lectura antes de avisar: a veces la pantalla aún se estaba pintando
            items = vmlib.read_screen(self.machine().screenshot(), scale=3)
        if first not in ("clear", "cls", "reset", "exit", "logout") and not errs and not vmlib.shows_command(items, cmd):
            same = re.sub(r"[^a-z0-9]", "", vmlib.norm(cmd))[:20]
            seen = re.sub(r"[^a-z0-9]", "", vmlib.norm(" ".join(it["text"] for it in items)))
            if same and same in seen:
                self.note(f"«{cmd[:50]}» se ha escrito con símbolos distintos: revisa que el teclado elegido en «Tus datos y teclado» sea el de la VM.")
            elif len(items) < 25:     # con la pantalla llena de salida, la comanda simplemente ha quedado arriba
                self.note(f"No veo «{cmd[:50]}» escrita en la pantalla: puede que la terminal no estuviera delante.")

    def admin_prompt(self, items):
        """Si Windows pide permiso de administrador, lo contesta el alumno: el programa no lo acepta por su cuenta."""
        while vmlib.asks_admin(items):
            self.say("Windows pide permiso de administrador.", "warn")
            self.ask("manual", "Windows pregunta si permites que la aplicación haga cambios (permiso de administrador). "
                               "Contesta tú en la VM (Sí, o escribe la contraseña si la pide) y pulsa Continuar.")
            items = vmlib.read_screen(self.machine().screenshot())

    def unlocked(self):
        """Antes de escribir nada: si la VM está en la pantalla de bloqueo, se para y lo pide al alumno.
        Así nunca se escribe una comanda dentro de un campo de contraseña."""
        if time.time() - getattr(self, "_lock_checked", 0) < 20:
            return
        while True:
            self.screen = self.awake()
            items = vmlib.read_screen(self.screen)
            self.admin_prompt(items)
            if not vmlib.is_locked(items):
                break
            self.say("La VM está bloqueada o sin sesión iniciada.", "warn")
            self.ask("manual", "La VM está en la pantalla de bloqueo. Inicia sesión tú en la VM y pulsa Continuar. "
                               "(Consejo: en la VM, desactiva el bloqueo automático de pantalla.)")
        self._lock_checked = time.time()

    def type(self, text, enter=False):
        self.unlocked()
        m = self.machine()
        missing = m.type(text, slow=len(text) > 60)
        if missing:
            self.say("No he podido escribir estos caracteres: " + " ".join(sorted(set(missing))), "warn")
        if enter:
            m.enter()

    def locate(self, text, nth, timeout, warn=False, skip_cmd=None):
        """Espera a que el texto aparezca en la pantalla de la VM y devuelve dónde está."""
        m, end, turn = self.machine(), time.time() + timeout, 0
        while True:
            if self._stop:
                raise Stopped()
            self.screen = self.awake()
            self._last_shot = time.time()
            turn += 1      # se alternan dos ampliaciones: la letra pequeña a veces se lee bien solo con una
            items = vmlib.read_screen(self.screen, scale=None if turn % 2 else 3)
            if skip_cmd:      # la comanda recién escrita no cuenta: se ve en la terminal aunque no haya pasado nada
                items = [it for it in items if not vmlib.shows_command([it], skip_cmd)]
            point = vmlib.find_text(items, text, nth)
            last = time.time() > end
            if not point and last and timeout > 3:
                # último intento: leer la pantalla más ampliada, por si la letra es muy pequeña
                items = vmlib.read_screen(self.screen, scale=3)
                point = vmlib.find_text(items, text, nth)
            if warn and point and nth == 1 and "|" not in text and vmlib.count_text(items, text) > 1:
                self.note(f"«{text}» sale {vmlib.count_text(items, text)} veces en la pantalla; uso la primera.")
            if point or last:
                return point
            time.sleep(0.6)

    def shot(self, png, text):
        if vmlib.is_blank(png):
            self.note(f"La captura {self.n + 1} ha salido en negro o vacía.")
        elif self.last_png and vmlib.same_screen(self.last_png, png):
            self.note(f"La captura {self.n + 1} es igual que la anterior: puede que el paso de en medio no hiciera nada.")
        self.last_png = png
        self.n += 1
        self.outdir.mkdir(parents=True, exist_ok=True)
        path = self.outdir / f"captura-{self.n}.png"
        path.write_bytes(png)
        self.add("p", text)
        self.add("img", str(path))
        self.say(f"Captura {self.n} guardada", "ok")

    def changed(self, before, limit=3.0):
        """Espera hasta `limit` segundos a que la pantalla sea distinta de `before`."""
        m, end = self.machine(), time.time() + limit
        while time.time() < end:
            self.sleep(0.35)
            if not vmlib.same_screen(before, m.screenshot()):
                return True
        return False

    def click(self, x, y, button=1, double=False, quiet=False):
        """Hace clic y comprueba que la pantalla ha reaccionado; si no, lo repite una vez. Devuelve si ha reaccionado."""
        m = self.machine()
        self.last_point = (x, y)
        before = m.screenshot()
        m.click(x, y, button, double)
        if self.changed(before):
            return True
        m.move(x + 6, y + 4)      # un pequeño movimiento, por si el botón necesitaba notar el ratón encima
        self.sleep(0.3)
        m.click(x, y, button, double)
        if self.changed(before):
            return True
        if not quiet:
            self.note("He hecho clic pero la pantalla no ha cambiado.")
        return False

    def park(self):
        """Aparta el ratón a una zona vacía. Después de pulsar un icono, su cartelito («Papelera», «Propiedades»…) no debe
        salir en la captura ni hacer creer al paso siguiente que «ya ha salido el texto» que espera."""
        m = self.machine()
        try:
            x, y = vmlib.quiet_spot(m.screenshot())
        except Exception:  # noqa: BLE001
            x, y = m.size()[0] * 0.5, m.size()[1] * 0.62
        m.move(x, y)
        self.sleep(0.5)

    # ---------------------------------------------------------------- pasos

    def step(self, st):
        fn = st["fn"]
        if fn not in ("executa", "titol", "text", "espera", "captura_vm", "espera_text", "pregunta"):
            self._err_stale = True
        a = [self.subst(x) for x in st["a"]]
        if self.i in self.swap and self.i < len(self.steps) and st is self.steps[self.i]:
            a[0] = self.swap[self.i]      # el rescate vio que aquí ese botón se llama de otra manera
        num = lambda v, d: float(v.replace(",", ".")) if v else d  # noqa: E731
        if fn == "titol":
            self.add("h", a[0].count(".") + 1, f"{a[0]} {a[1]}")
        elif fn == "text":
            self.add("p", a[0])
        elif fn == "manual":
            self.ask("manual", a[0])
        elif fn == "pregunta":
            self.vars[st["a"][0].strip()] = str(self.ask("pregunta", a[1], var=st["a"][0].strip()) or "").strip()
        elif fn == "vm":
            self.cur = a[0]
            self.last_point, self._err_stale = None, True
            self.vm_names[a[0]] = a[1] or a[0]
            self.machine()
        elif fn == "executa":
            if getattr(self, "_err_stale", True):     # la pantalla ha cambiado por otra vía: se anota lo que ya había
                self.unlocked()
                self.err_prev = vmlib.error_counts(vmlib.read_screen(self.machine().screenshot()))
            self.type(a[0], enter=True)
            self.sleep(num(a[1], 2))
            nxt = self.steps[self.i + 1]["fn"] if self.i + 1 < len(self.steps) else ""
            self.after_command(a[0], nxt)
        elif fn == "escriu":
            self.type(a[0], enter=True)
            self.sleep(1)
        elif fn == "tecleja":
            self.type(a[0])
            self.sleep(0.5)
        elif fn == "tecla":
            self.unlocked()
            self.machine().key(a[0])
            self.sleep(1)
        elif fn == "espera":
            self.sleep(num(a[0], 1))
        elif fn in ("clic", "doble_clic", "clic_dret", "mou"):
            m = self.machine()
            w, h = m.size()
            x, y = w * num(a[0], 0) / 100, h * num(a[1], 0) / 100
            if fn == "mou":
                m.move(x, y)
            else:
                self.click(x, y, 2 if fn == "clic_dret" else 1, fn == "doble_clic")
            self.sleep(num(a[2], 1) if fn != "mou" else 0.3)
        elif fn in ("clic_text", "doble_clic_text", "clic_dret_text"):
            point = self.locate(a[0], int(num(a[1], 1)), 15, warn=True)
            if not point:
                raise vmlib.VMError(f"No encuentro el texto «{a[0]}» en la pantalla de la VM.")
            button, double = 2 if fn == "clic_dret_text" else 1, fn == "doble_clic_text"
            if not self.click(point[0], point[1], button, double, quiet=not a[1]) and not a[1]:
                # no ha pasado nada: si el texto sale más veces, el primero puede ser un título y el bueno otro
                items = vmlib.read_screen(self.machine().screenshot())
                for nth in (2, 3):
                    other = vmlib.find_text(items, a[0], nth)
                    if not other:
                        self.note("He hecho clic pero la pantalla no ha cambiado.")
                        break
                    if self.click(other[0], other[1], button, double, quiet=True):
                        if self.notes and self.notes[-1]["i"] == self.i and self.notes[-1]["msg"].endswith("uso la primera."):
                            self.notes.pop()      # ese aviso ya no es verdad: al final se ha usado otra
                        self.note(f"«{a[0]}» sale varias veces: el primero no hacía nada y he pulsado el {nth}.º, que sí. "
                                  f"Para ir directo, indica cuál en el paso (clic_text \"{a[0]}\" \"{nth}\").")
                        break
                else:
                    self.note(f"«{a[0]}» sale varias veces y ninguno ha reaccionado al clic.")
            self.sleep(0.7)
        elif fn == "obre":
            m = self.machine()
            self.unlocked()
            if m.os_kind() == "windows":
                m.key("super+r")
                self.locate("Ejecutar|Run|Executar|Abrir", 1, 6)
                self.type(a[0], enter=True)
            else:
                m.key("super")
                self.sleep(1.5)
                self.type(a[0])
                self.sleep(2)
                m.enter()
            self.sleep(2.5)
            self.admin_prompt(vmlib.read_screen(self.settle(6)))
        elif fn in ("omple", "marca", "desmarca"):
            for _ in range(60):
                self.screen = self.awake()
                items = vmlib.read_screen(self.screen, scale=3 if _ % 2 else None)
                # una etiqueta es un texto corto: se descartan primero los renglones largos (p. ej. la terminal)
                short = [it for it in items if len(it["text"]) <= len(a[0]) + (25 if fn == "omple" else 60)]
                spans = vmlib.find_all(short, a[0]) or vmlib.find_all(items, a[0])
                if fn == "omple":     # de todas las apariciones, la que tiene un campo a su derecha
                    spans = [s for s in spans if vmlib.field_right_of(self.screen, s[3], s[1], s[4])] or spans
                span = spans[0] if spans else None
                if not span and fn == "omple":
                    span = vmlib.closest_label(self.screen, items, a[0])
                    if span:
                        self.note(f"La etiqueta «{a[0]}» no se lee bien; uso la que más se parece y tiene un campo al lado.")
                if span or _ >= 12:
                    break
                self.sleep(0.6)
            if not span:
                raise vmlib.VMError(f"No encuentro la etiqueta «{a[0]}» en la pantalla de la VM.")
            cx, cy, left, right, h = span
            m = self.machine()
            if fn in ("marca", "desmarca"):
                box = vmlib.checkbox_near(self.screen, left, cy, h)
                state = vmlib.checkbox_checked(self.screen, *box) if box else None
                if state is (fn == "marca"):
                    self.say(f"La casilla «{a[0]}» ya estaba {'marcada' if state else 'desmarcada'}: no la toco.", "info")
                else:
                    if state is None:
                        self.note(f"No distingo si la casilla «{a[0]}» está marcada; hago clic igualmente. Repásala.")
                    spot = box or (left - max(12, h * 0.9), cy)
                    self.click(spot[0], spot[1])
                    after = vmlib.checkbox_checked(self.machine().screenshot(), *spot) if box else None
                    if after is not None and after is not (fn == "marca"):
                        self.note(f"He hecho clic en la casilla «{a[0]}» pero no ha cambiado (puede estar bloqueada). Repásala.")
            else:
                spot = vmlib.field_right_of(self.screen, right, cy, h) or (right + max(60, h * 4), cy)
                m.click(spot[0], spot[1])
                self.sleep(0.4)
                m.key("ctrl+a")
                self.sleep(0.2)
                self.type(a[1])
            self.sleep(0.5)
        elif fn == "roda":
            m = self.machine()
            w, h = m.size()
            n = int(num(a[1], 3))
            x, y = getattr(self, "last_point", None) or (w / 2, h / 2)   # sobre la ventana del último clic
            before = m.screenshot()
            m.scroll(x, y, -n if vmlib.norm(a[0]).startswith(("am", "ar", "up", "pu")) else n)
            self.sleep(0.8)
            if vmlib.same_screen(before, m.screenshot()):
                self.note("He movido la rueda pero la pantalla no ha cambiado: puede que la lista ya estuviera al final o que el ratón no estuviera encima.")
        elif fn == "clic_icona" and not a[1] and icons.window_key(a[0], self.machine().os_kind()):
            key = icons.window_key(a[0], self.machine().os_kind())
            self.unlocked()
            self.say(f"«{a[0]}» es un botón de ventana: uso el teclado ({key}), que actúa sobre la ventana de delante.")
            self.machine().key(key)
            self.sleep(1)
        elif fn in ("clic_icona", "doble_clic_icona", "clic_dret_icona"):
            point = self.find_icon(a[0], a[1])
            if not point:
                seen = getattr(self, "icon_seen", [])
                raise vmlib.VMError(f"No encuentro el icono «{a[0]}»." + (" Rótulos que sí he leído: " + ", ".join(seen[:15]) + "." if seen else
                                                                         " No he podido leer ningún rótulo en esta pantalla."))
            self.click(point[0], point[1], 2 if fn == "clic_dret_icona" else 1, fn == "doble_clic_icona")
            self.sleep(0.7)
            self.park()
        elif fn == "espera_text":
            prev = self.steps[self.i - 1] if 0 < self.i < len(self.steps) else {}
            cmd = getattr(self, "last_cmd", None) if prev.get("fn") == "executa" else None
            if not self.locate(a[0], 1, num(a[1], 60), skip_cmd=cmd if cmd and len(cmd) > 8 else None):
                raise vmlib.VMError(f"He esperado y no aparece «{a[0]}» en la pantalla de la VM.")
        elif fn == "captura_vm":
            self.settle(8)
            self.shot(self.awake(), a[1])
        elif fn == "captura":
            self.machine()
            ans = self.ask("captura", a[0]) or {}
            png = base64.b64decode(ans["image"]) if isinstance(ans, dict) and ans.get("image") else self.machine().screenshot()
            self.shot(png, a[1])

    def line(self, st):
        return st["fn"] + "".join(f' "{x}"' for x in st["a"] if x)

    def do_action(self, action, marks=None):
        """Ejecuta una acción corta de las que puede proponer la IA (o de las recordadas)."""
        m = re.match(r'^([a-z_]+)(?: "(.*)")?$', action)
        fn, arg = m.group(1), (m.group(2) or "").replace("$", "")
        if fn == "clic_marca":
            b = next((x for x in (marks or []) if str(x["n"]) == arg), None)
            if b:
                self.click(b["x"] + b["w"] / 2, b["y"] + b["h"] / 2)
        elif fn in ("clic_text", "doble_clic_text", "clic_dret_text", "tecla", "espera"):
            self.step({"fn": fn, "a": [arg, "", ""]})
        elif fn == "igual":       # el texto del paso, aquí, se llama de otra manera
            self.swap[self.i] = arg
        elif fn == "roda":
            way, _, n = arg.partition(" ")
            self.step({"fn": "roda", "a": [way, n or "5", ""]})

    def key(self, i):
        return (self.doc.get("practica") or "") + " | " + self.line(self.steps[i])

    def remembered(self, i, tried):
        """Aplica la solución que funcionó otra vez para este mismo paso. True si ha hecho algo."""
        actions = mem_load().get(self.key(i))
        if not actions or "(memoria)" in tried:
            return False
        tried.append("(memoria)")
        self.note("Aplico la solución que funcionó la otra vez: " + ", ".join(actions))
        for a in actions:
            try:
                self.do_action(a)
            except Stopped:
                raise
            except Exception:  # noqa: BLE001
                pass
        self.sleep(1)
        return True

    def hover_label(self, box, base, park):
        """Deja el ratón sobre un candidato y lee el rótulo que saca el sistema («Papelera», «Cerrar»…)."""
        m = self.machine()
        x, y = box["x"] + box["w"] / 2, box["y"] + box["h"] / 2
        slow = m.os_kind() == "windows"
        base = m.screenshot()       # foto justo antes: así no cuenta lo que cambia solo (reloj, el tiempo, anuncios)
        for _ in range(6 if slow else 0):       # en Windows el rótulo anterior se borra poco a poco: se espera a que no quede
            self.sleep(0.2)
            again = m.screenshot()
            if again == base:
                break
            base = again
        m.move(x - 3, y - 2)
        time.sleep(0.15)
        m.move(x, y)
        # en Windows el rótulo tarda 1,5 s en salir y aparece poco a poco: se da por bueno cuando dos lecturas coinciden
        end, got, prev = time.time() + (3.4 if slow else 1.3), [], None
        while time.time() < end and not self._stop:
            self.sleep(0.4)
            shot = m.screenshot()
            self.screen, self._last_shot = shot, time.time()
            got = vmlib.new_labels(base, shot, box)
            if got and (not slow or got == prev):
                break
            if got and prev is None:
                end = max(end, time.time() + 1.6)
            prev = got or prev
        got = got or prev or []
        m.move(*park)
        self.sleep(0.25)
        return " ".join(got)

    def icon_memory(self, desc, zone):
        f = icon_file(desc + (" " + zone if zone else ""))
        try:
            rec = json.loads(f.with_suffix(".json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            rec = {}
        return f, rec

    def icon_remember(self, f, png, box, label, how, size):
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(vmlib.crop(png, {k: int(box[k]) for k in ("x", "y", "w", "h")}))
            f.with_suffix(".json").write_text(json.dumps({
                "label": label, "how": how, "x": (box["x"] + box["w"] / 2) / size[0], "y": (box["y"] + box["h"] / 2) / size[1]},
                ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    def find_icon(self, desc, zone=""):
        """Dónde está un icono sin texto. Por capas, de la más barata a la más cara:
        1) de memoria (recorte guardado), 2) el modelo local señala y el rótulo del sistema lo confirma,
        3) leyendo los rótulos de todos los candidatos al pasar el ratón, 4) una IA configurada,
        5) lo que señala el modelo local donde no hay rótulo, 6) que el alumno lo señale una vez.
        Lo que se aprende se guarda para la próxima."""
        m = self.machine()
        self.unlocked()
        size = m.size()
        park = (size[0] * 0.5, size[1] * 0.62)
        m.move(*park)
        self.sleep(0.6)
        png = self.awake()
        self.screen = png
        boxes = icons.complete(vmlib.icon_boxes(png, vmlib.read_screen(png), limit=90))
        zones = icons.parse_zone(zone)
        f, rec = self.icon_memory(desc, zone)
        self.icon_seen = []

        # 1) de memoria
        if f.exists():
            point = vmlib.find_image(png, f.read_bytes(), 0.93)
            if point:
                self.say(f"Icono «{desc}» encontrado de memoria" + (f" («{rec['label']}»)." if rec.get("label") else "."))
                return point
        if not boxes:
            return None
        thumb = vmlib.thumb(png)
        miss = getattr(self, "_icon_miss", None)
        if self.onfail != "ask" and miss and miss[0] == (desc, zone) and vmlib.same_thumb(miss[1], thumb):
            self.icon_seen = miss[2]        # ya se buscó en esta misma pantalla: repetirlo no cambia nada
            return None

        # 2) el ojo local (un modelo que mira la captura) propone sitios y el rótulo del sistema los confirma.
        #    Se le pregunta de tres maneras y mira dos veces cada una: medido con 114 iconos, el bueno sale en el 79 %.
        labels, spots, looks, hovered = {}, [], 0, set()
        for nq, q in enumerate(self.eye_queries(desc, zones)):
            if self._stop:
                break
            g = eyes.locate(png, q)
            if not g:
                break
            for px, py in (g["first"], (g["x"], g["y"])):
                looks += 1
                spot = icons.spot_at(spots, px, py)
                if spot:
                    spot["votes"] += 1
                    spot["main"] += nq == 0
                    continue
                b = icons.box_at(boxes, px, py)
                if len(spots) >= 4 or not icons.in_zone(b, zones, size) or (px < 8 and py < 8):
                    continue
                label = self.hover_label(b, png, park)
                spots.append({"box": b, "label": label, "votes": 1, "main": int(nq == 0)})
                hovered.add((b["x"], b["y"]))
                if label and b.get("n"):
                    labels[b["n"]] = label
                if label and icons.score(desc, label) >= 0.62:
                    self.say(f"Icono «{desc}» encontrado: lo ha señalado el modelo local y el rótulo lo confirma («{label[:40]}»).", "ok")
                    self.icon_remember(f, png, b, label, "ojo+rotulo", size)
                    return b["x"] + b["w"] / 2, b["y"] + b["h"] / 2
        spots.sort(key=lambda s: (-s["main"], -s["votes"]))

        # 3) el sistema dice cómo se llama: se pasa el ratón por encima de cada candidato
        near = (rec["x"] * size[0], rec["y"] * size[1]) if "x" in rec else None
        if not near and spots:      # si el modelo se ha quedado cerca, el bueno suele ser un vecino
            near = (spots[0]["box"]["x"] + spots[0]["box"]["w"] / 2, spots[0]["box"]["y"] + spots[0]["box"]["h"] / 2)
        cands = [b for b in icons.order(boxes, size, zones, near) if (b["x"], b["y"]) not in hovered][:45]
        self.say(f"Busco el icono «{desc}» leyendo los rótulos de {len(cands)} iconos…")
        best, base, base_at, deadline = (0.0, None, ""), png, time.time(), time.time() + 150
        for b in cands:
            if time.time() > deadline or self._stop:
                break
            if time.time() - base_at > 25:      # el reloj y la pantalla cambian: foto de referencia nueva
                base, base_at = m.screenshot(), time.time()
            label = self.hover_label(b, base, park)
            if not label:
                continue
            labels[b["n"]] = label
            sc = icons.score(desc, label)
            if sc > best[0]:
                best = (sc, b, label)
            if sc >= 0.93:
                break
        self.icon_seen = sorted({v for v in list(labels.values()) + [g["label"] for g in spots] if v and len(v) < 40})
        if best[0] >= 0.62:
            sc, b, label = best
            self.say(f"Icono «{desc}» encontrado por su rótulo: «{label[:40]}».", "ok")
            self.icon_remember(f, png, b, label, "rotulo", size)
            return b["x"] + b["w"] / 2, b["y"] + b["h"] / 2

        # 4) una IA: con vista mira la captura numerada; sin vista elige entre los rótulos leídos
        n, who = ai.find_icon(desc, vmlib.draw_marks(png, boxes), len(boxes), labels)
        if n:
            b = next(x for x in boxes if x["n"] == n)
            label = labels.get(n) or self.hover_label(b, m.screenshot(), park)
            self.note(f"IA ({who}): el icono «{desc}» es el número {n}" + (f", con rótulo «{label[:40]}»." if label else ", sin rótulo: repásalo."))
            self.icon_remember(f, png, b, label, "ia", size)
            return b["x"] + b["w"] / 2, b["y"] + b["h"] / 2
        self.say(f"No lo encuentro por el rótulo y la IA tampoco: {who}.", "warn")
        m.move(*park)
        self.sleep(0.5)
        self._icon_miss = ((desc, zone), vmlib.thumb(m.screenshot()), self.icon_seen)

        # 5) lo que ha señalado el ojo sin rótulo que lo confirme: solo si está bastante seguro (icons.blind_pick).
        #    Acierta 8 de cada 10, por eso se avisa en el informe y no se guarda en la memoria.
        blind, maybe = icons.blind_pick(spots, looks)
        if blind and self.onfail != "ask":
            self.note(f"El icono «{desc}» lo ha señalado el modelo local, sin rótulo del sistema que lo confirme: repásalo.")
            self.say(f"Icono «{desc}»: voy donde señala el modelo local (ahí el sistema no da nombre). Repásalo.", "warn")
            return blind["x"] + blind["w"] / 2, blind["y"] + blind["h"] / 2

        # 6) que lo señale el alumno una vez (o diga si el modelo ha acertado); a partir de ahí se recuerda
        if self.onfail == "ask":
            if maybe:
                gx, gy = maybe["x"] + maybe["w"] / 2, maybe["y"] + maybe["h"] / 2
                ans = self.ask("icona", f"Creo que el icono «{desc}» es el que he marcado en la imagen de la VM, pero el sistema no me "
                                        "dice su nombre. Si es ese, pulsa «Sí, es ese»; si no, haz clic encima del bueno.",
                               labels=self.icon_seen[:24], guess={"x": gx / size[0], "y": gy / size[1]})
            else:
                ans = self.ask("icona", f"No encuentro solo el icono «{desc}». Haz clic encima de él en la imagen de la VM de aquí "
                                        "abajo; me lo apunto para la próxima vez.", labels=self.icon_seen[:24])
            if isinstance(ans, dict) and "x" in ans:
                x, y = float(ans["x"]) * size[0], float(ans["y"]) * size[1]
                self.icon_remember(f, png, icons.box_at(boxes, x, y), "", "alumno", size)
                self.say(f"Apuntado dónde está el icono «{desc}».", "ok")
                return x, y
        return None

    def eye_queries(self, desc, zones):
        """Cómo preguntarle al ojo local por un icono: en inglés (es como mejor entiende), tal cual, y las dos cosas juntas."""
        if not eyes.installed():
            return []
        if not eyes.up():
            self.say("Pongo en marcha el modelo local que mira la pantalla (unos 20 segundos la primera vez)…")
        if not eyes.start():
            self.say("El modelo local no ha arrancado (¿falta memoria en la tarjeta gráfica?). Sigo sin él.", "warn")
            return []
        first = str(desc).split("|")[0].strip()
        en, quality = icons.english(desc)
        if quality < 2:      # la tabla no tiene el nombre entero: que lo traduzca el propio modelo
            en = eyes.english(first) or (en if quality == 1 else "")
        where = icons.zone_english(zones)
        if en and vmlib.norm(en) != vmlib.norm(first):
            return [f"{en}{where}", f"{first}{where}", f"{first} ({en}){where}"]
        return [f"{first}{where}"]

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
        if st["fn"] == "espera_text" and i > 0 and self.steps[i - 1]["fn"] == "executa":
            cmd = getattr(self, "last_cmd", None)      # la orden recién escrita no cuenta como «ya ha salido el texto»
            skip = cmd if cmd and len(cmd) > 8 else None

        def look(wait=0.0):
            """Lee la pantalla: (el texto con el que seguir —el buscado u otro que dice lo mismo— o None, lo leído)."""
            if wait:
                self.sleep(wait)
            self.screen = self.awake()
            items = vmlib.read_screen(self.screen)
            if skip:
                items = [it for it in items if not vmlib.shows_command([it], skip)]
            if vmlib.find_text(items, wanted):
                return wanted, items
            hit = rescue.same(wanted, items, extra)
            if hit:
                nice[hit[0]] = hit[1]      # el lector puede haber pegado las palabras: para contarlo se usa el nombre limpio
            return (hit[0] if hit else None), items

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
                    or vmlib.asks_password(items, m.size()[1]))

        text, items = look()
        if secret(items):
            if getattr(self, "_secret_asked", None) == i:      # ya se le pidió en este paso y sigue ahí: el paso falla sin tocar nada
                return False
            self._secret_asked = i
            if vmlib.is_locked(items) or vmlib.asks_admin(items):
                self._lock_checked = 0
                self.unlocked()
            else:
                self.say("La VM está pidiendo una contraseña.", "warn")
                self.ask("manual", "La VM está pidiendo una contraseña. Escríbela tú en la VM (o cancela) y pulsa Continuar.")
            tried.remove("(rescate)")      # resuelto eso, el paso se repite y, si hace falta, se puede rescatar de verdad
            return True
        if text == wanted:      # ya está a la vista (la pantalla tardó): basta con repetir el paso
            return True
        self.say(f"No veo «{wanted}». Pruebo a encontrarlo de otra manera…", "warn")

        # 1. el mismo botón con otro nombre o en otro idioma
        if not text and st["fn"] != "espera_text" and len(wanted) <= 60:
            asked = [q.strip() for q in wanted.split("|") if q.strip()]
            extra = [n for q in asked for n in eyes.translate(q) if vmlib.norm(n) not in map(vmlib.norm, asked)]
            hit = rescue.same(wanted, items, extra) if extra else None
            if hit:
                text, nice[hit[0]] = hit
        if text:
            return found(text, "El botón está en pantalla con otro nombre: uso ese. Si no era lo mismo, corrige el paso.")

        # 2. está en la ventana de detrás
        if "ventana" in rungs:
            self.say("Miro en la ventana de detrás (Alt+Tab)…")
            m.key("alt+Tab")
            text, _ = look(1.3)
            if text:
                return found(text, f"«{text}» no estaba a la vista y ha aparecido al cambiar de ventana con Alt+Tab (estaba en la "
                                   "ventana de detrás, o algo la tapaba). Conviene que el paso anterior deje delante la ventana correcta.",
                             'tecla "alt+Tab"')
            m.key("alt+Tab")
            self.sleep(1.2)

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
            for x, y, left in rescue.scroll_points(items, m.size(), self.last_point):      # encima de cada lista que se ve
                m.move(x, y)
                self.sleep(1.2)      # que salga ya el cartelito del ratón, si lo hay, y no se confunda con un movimiento
                for way, name, word in ((1, "bajando", "avall"), (-1, "subiendo", "amunt")):
                    moved = 0
                    for _ in range(looks):
                        if time.time() > end:      # una lista larguísima: no se pasa aquí toda la tarde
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

        # 6. algo lo tapa. Escape no se puede deshacer: con el alumno delante se le ofrece; sin nadie, se pulsa
        if "escape" in rungs:
            if self.onfail == "ask":
                self._offer_escape = i
                return False
            text, items = look()
            if text:
                return found(text, f"«{text}» ha aparecido al volver a mirar la pantalla.")
            if secret(items):      # no se cierra con Escape una ventana que pide contraseña: el paso falla y ya está
                return False
            self.say("Pulso Escape por si algo lo tapa…")
            m.key("Escape")
            text, _ = look(1.2)
            if text:
                return found(text, f"Algo tapaba «{text}» (un aviso o un menú abierto): lo he cerrado con Escape. Repasa las capturas de ese punto.",
                             'tecla "Escape"')
        return False

    def try_unstick(self, i, tried):
        try:
            return self.unstick(i, tried)
        except Stopped:
            raise
        except Exception as e:  # noqa: BLE001
            self.say(f"No he podido probar otras maneras: {e}", "warn")
            return False

    def ai_help(self, i, error, tried):
        """Pide a la IA una acción para desatascar el paso. True si ha hecho algo y hay que reintentar."""
        try:
            self.screen = self.awake()
            items = vmlib.read_screen(self.screen)
            texts = [it["text"] for it in sorted(items, key=lambda t: (t["y"], t["x"]))]
            boxes = vmlib.icon_boxes(self.screen, items)
            image = vmlib.draw_marks(self.screen, boxes) if boxes else self.screen
        except Exception:  # noqa: BLE001
            return False
        self.say("Pregunto a la IA qué hacer…")
        nxt = [self.line(s) for s in self.steps[i + 1:i + 4]]
        fn, arg, who = ai.advise(self.line(self.steps[i]), error, nxt, texts,
                                 [t for t in tried if not t.startswith("(")], image, len(boxes))
        if not fn:
            self.say(f"La IA no ha ayudado: {who}.", "warn")
            return False
        action = fn + (f' "{arg}"' if arg else "")
        self.note(f"IA ({who}): {action}")
        tried.append(action)
        if fn == "salta" or action in tried[:-1]:
            return False
        if fn != "reintenta":
            try:
                self.do_action(action, boxes)
            except Stopped:
                raise
            except Exception as e:  # noqa: BLE001
                self.say(f"La acción de la IA no ha salido: {e}", "warn")
        self.sleep(1.5)
        return True

    def _main(self):
        try:
            for k in STUDENT_VARS:
                self.value(k)
            i, prev_failed, tries, tried = self.start, False, 0, []
            while i < len(self.steps):
                self.i = i
                if self._stop:
                    raise Stopped()
                st = self.steps[i]
                cond = st.get("c") or ""
                has_plan_b = i + 1 < len(self.steps) and self.steps[i + 1].get("c") == "falla"
                try:
                    # pasos con condición: plan B del anterior, o solo si se ve un texto
                    if cond == "falla" and not prev_failed:
                        i += 1
                        continue
                    if cond == "veu" and not self.locate(self.subst(st.get("ct", "")), 1, 1.5):
                        prev_failed, i = False, i + 1
                        continue
                    self.step(st)
                    fixes = [t for t in tried if not t.startswith(("(", "reintenta", "clic_marca"))]
                    if fixes and "(memoria)" not in tried:
                        mem_save(self.key(i), fixes)
                        self.say("Guardo esta solución para la próxima vez.")
                    prev_failed, tries, tried = False, 0, []
                except Stopped:
                    raise
                except Exception as e:  # noqa: BLE001
                    if not isinstance(e, vmlib.VMError):
                        self.reconnect()     # fallo de conexión con VirtualBox: se vuelve a conectar al reintentar
                    if has_plan_b:
                        self.say(f"{e} Pruebo el plan B.", "warn")
                        prev_failed, i = True, i + 1
                        continue
                    if self.onfail in ("ia", "auto") and self.remembered(i, tried):
                        continue
                    if isinstance(e, vmlib.VMError) and self.try_unstick(i, tried):
                        continue
                    if self.onfail == "ia":
                        tries += 1
                        if tries == 1 and "(rescate)" not in tried:      # si ya se ha buscado de todas las maneras, repetir no aporta
                            self.say(f"{e} Reintento.", "warn")
                            self.sleep(3)
                            continue
                        if tries <= 4 and self.ai_help(i, str(e), tried):
                            continue
                        self.say(f"{e} Sigo sin este paso.", "error")
                        self.failed.append({"i": i, "msg": str(e)})
                        prev_failed, tries, tried, i = True, 0, [], i + 1
                        continue
                    if self.onfail == "auto":
                        tries += 1
                        if tries <= 2 and "(rescate)" not in tried:
                            self.say(f"{e} Reintento ({tries}/2).", "warn")
                            self.sleep(3)
                            continue
                        self.say(f"{e} Sigo sin este paso.", "error")
                        self.failed.append({"i": i, "msg": str(e)})
                        prev_failed, tries, tried, i = True, 0, [], i + 1
                        continue
                    self.say(str(e), "error")
                    choice = self.ask("error", str(e), escape=getattr(self, "_offer_escape", None) == i)
                    if choice == "escape":      # el alumno ve la pantalla y decide cerrar lo que tapa
                        self._offer_escape = None      # se ofrece una sola vez por paso
                        tried.append('tecla "Escape"')
                        try:
                            self.do_action('tecla "Escape"')
                        except vmlib.VMError:
                            pass
                        continue
                    if choice == "retry":
                        continue
                    if choice == "stop":
                        raise Stopped()
                    prev_failed, tries, tried = False, 0, []      # lo probado en este paso no es del siguiente
                self.done_steps.append(i)
                self.save_progress()
                i += 1
            self.i = len(self.steps)
            self.result = self.write_docx()
            self.say("Documento creado: " + self.result, "ok")
            self.status = "done"
        except Stopped:
            self.say("Parado.", "warn")
            self.status = "stopped"
        except Exception as e:  # noqa: BLE001
            self.say(f"Error: {e}", "error")
            self.status = "error"
        finally:
            self.prompt = None
            for m in self.vms.values():
                m.close()

    def write_docx(self):
        from docx import Document
        from docx.shared import Cm
        d = Document()
        d.add_heading(self.doc.get("titol") or self.doc.get("practica") or "Pràctica", 0)
        d.add_paragraph(f"{self.vars.get('ALUMNE', '')} · {datetime.date.today().strftime('%d/%m/%Y')}")
        for _, kind, *rest in self.entries:
            if kind == "h":
                d.add_heading(rest[1], min(rest[0], 4))
            elif kind == "p":
                d.add_paragraph(rest[0])
            elif Path(rest[0]).exists():
                d.add_picture(rest[0], width=Cm(16))
            else:
                d.add_paragraph(f"[Falta la imagen {Path(rest[0]).name}]")
        self.outdir.mkdir(parents=True, exist_ok=True)
        cognom = re.sub(r"[^A-Za-z0-9_-]", "", self.vars.get("COGNOM", "")) or "alumne"
        path = self.outdir / f"{self.doc.get('practica') or 'practica'}-{cognom}.docx"
        try:
            d.save(str(path))
        except OSError:       # el documento anterior está abierto en otro programa
            path = path.with_name(path.stem + datetime.datetime.now().strftime("-%H%M%S") + ".docx")
            d.save(str(path))
        return str(path)
