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
import host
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


class Verifier:
    """El revisor: una IA (la que cada uno tenga puesta con su clave) mira lo que ha salido después de cada orden y de
    cada captura y dice si está bien. Solo opina: no toca la máquina ni para la práctica por su cuenta.

    Trabaja en un hilo aparte y manda los pasos en tandas pequeñas, para no frenar la práctica ni gastar el cupo
    gratuito. Si se queda sin cupo o nadie contesta, se apaga con un aviso y la práctica sigue igual que sin él."""
    BATCH, HOLD, QUIET = 8, 8.0, ("clear", "cls", "exit", "reset", "logout")

    def __init__(self, run):
        self.run, self.q, self.lock, self.wake = run, [], threading.Lock(), threading.Event()
        self.busy = self.urgent = self.off = self.closed = False
        self.count = {"OK": 0, "FALLO": 0, "DUDA": 0, "sin": 0}
        self.marks, self.fails, self.told, self.misses = {}, [], 0, 0
        threading.Thread(target=self._loop, daemon=True).start()

    def add(self, i, kind, what, screen=None, shots=None, **more):
        """Apunta un paso para revisar. `screen` es el texto ya leído; si no lo hay, `shots` = (captura de antes,
        captura de después) y el texto lo lee el propio revisor, en su hilo."""
        if kind == "orden" and what.strip().lower() in self.QUIET:
            return      # no hay nada que juzgar en un «clear»
        if self.off or self.closed:
            self.count["sin"] += 1
            return
        with self.lock:
            self.q = [it for it in self.q if it["i"] != i]      # si el paso se ha repetido, vale el último intento
            self.q.append({"i": i, "n": i + 1, "kind": kind, "what": what, "screen": screen, "shots": shots,
                           "t": time.time(), **more})
        self.wake.set()

    def pending(self):
        with self.lock:
            return len(self.q) + (1 if self.busy else 0)

    def flush(self, wait):
        """Pide revisar ya lo pendiente y espera la respuesta como mucho `wait` segundos (la práctica no se cuelga)."""
        self.urgent = True
        self.wake.set()
        end = time.time() + wait
        while self.pending() and not self.off and time.time() < end:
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
            return "\n".join(r["text"] for r in vmlib.text_rows(vmlib.read_screen(it.pop("png"))))
        if it["screen"] is not None or not it["shots"]:
            return it["screen"] or ""
        before, after = it.pop("shots")
        items, tall = it.pop("items", None), vmlib.changed_height(before, after) if before else None
        if not items or tall is None or tall > 120:      # lo que ya leyó el motor (el final) no lo cubre todo: se lee entero
            items = (vmlib.read_changed_tail(before, after, tall=None) if before else None) or vmlib.read_screen(after)
        return vmlib.output_text(items, it["what"], it.get("prompt", ""))

    def _loop(self):
        while not self.closed:
            self.wake.wait(0.5)
            self.wake.clear()
            with self.lock:
                go = self.q and (self.urgent or len(self.q) >= self.BATCH or time.time() - self.q[0]["t"] >= self.HOLD)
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
                verdicts, who, problem = (ai.judge(batch, self.run.secrets(), image) if image
                                          else ai.judge(batch, self.run.secrets()))
                for it in batch:
                    it.pop("png", None)
            except Exception as e:  # noqa: BLE001  (el revisor nunca tumba la práctica)
                verdicts, who, problem = {}, None, f"error al revisar ({type(e).__name__})"
            self._report(batch, verdicts, who, problem)
            self.busy = False

    def _report(self, batch, verdicts, who, problem):
        run, good = self.run, []
        for it in batch:
            verdict, why = verdicts.get(it["n"], ("", ""))
            if not verdict:
                self.count["sin"] += 1
                continue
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
        if verdicts:
            self.misses = 0
            return
        self.misses += 1
        if problem.startswith("cupo") or self.misses >= 3:
            self.off = True
            with self.lock:
                self.count["sin"] += len(self.q)
                self.q = []
            run.say(f"La IA deja de revisar ({problem.replace('cupo: ', '')}). La práctica sigue igual, sin su revisión.",
                    "warn", batch[-1]["i"])
        elif self.misses == 1:
            run.say(f"La IA no ha podido revisar esta tanda ({problem}).", "info", batch[-1]["i"])


class NoRetry(vmlib.VMError):
    """Un fallo que repetir no arregla (por ejemplo, el programa no está instalado en esa máquina)."""


def kb_load():
    """El teclado que se ha visto que tiene cada máquina (cuando no es el elegido en los ajustes)."""
    try:
        return json.loads((MEM / "teclados.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def kb_save(name, layout):
    data = {**kb_load(), name: layout}
    try:
        MEM.mkdir(parents=True, exist_ok=True)
        (MEM / "teclados.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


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
    verify, verifier = False, None      # la revisión con IA es opcional: sin ella, nada cambia

    def __init__(self, doc, layout="es", start=0, out_root=None, onfail="ask", verify=False):
        self.doc, self.layout, self.start, self.onfail = doc, layout, start, onfail
        self.verify, self.verifier = verify, None
        self.failed, self.notes = [], []     # pasos que no han salido y avisos para repasar
        self.vm_real, self.err_prev, self.last_png = {}, {}, None
        self._dead = self._ended = None      # qué pasó con la última orden: no se abrió / ya había terminado
        self._odd_prompt, self._blurry = set(), set()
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
            if st["fn"] in ("pregunta", "ip_de"):
                known.add(st["a"][0].strip())
        threading.Thread(target=self._main, daemon=True).start()

    # ---------------------------------------------------------------- comunicación con la ventana

    def state(self):
        return {"status": self.status, "i": self.i, "log": self.log[-200:], "prompt": self.prompt,
                "result": self.result, "done": self.done_steps, "failed": self.failed, "notes": self.notes[-40:], "doc": self.doc.get("id"),
                "ai": dict(self.verifier.marks) if self.verifier else {}, "ai_summary": self.verifier.summary() if self.verifier else "",
                "vm": self.vms[self.cur].name if self.cur in self.vms else None}

    def answer(self, value):
        self._answer = value
        self._event.set()

    def stop(self):
        self._stop = True
        self._event.set()

    def secrets(self):
        """Lo que no se manda a ninguna IA: lo que la práctica ha contestado con `escriu` (suelen ser contraseñas) y
        los datos del alumno con nombre de contraseña. Una contraseña escrita dentro de una orden sí se ve."""
        named = [v for k, v in self.vars.items() if re.search(r"PASS|CONTRAS|CLAU|CLAVE|PWD|SECRET", k, re.I)]
        return [v for v in [*named, *getattr(self, "_answered", ())] if len(v) >= 4]

    def say(self, msg, kind="info", i=None):
        self.log.append({"i": self.i if i is None else i, "msg": msg, "kind": kind})

    def note(self, msg, i=None):
        """Aviso que no para la práctica pero conviene repasar al final."""
        self.say(msg, "warn", i)
        self.notes.append({"i": self.i if i is None else i, "msg": msg})

    # ---------------------------------------------------------------- revisión con IA

    def context(self):
        """El apartado y la explicación más cercana al paso: le dicen al revisor qué se pretendía."""
        before = self.steps[max(0, self.i - 40):self.i]
        title = next((self.subst(s["a"][-1]) for s in reversed(before) if s["fn"] == "titol"), "")
        text = next((self.subst(s["a"][0]) for s in reversed(before[-3:]) if s["fn"] == "text"), "")
        caption = next((self.subst(s["a"][-1]) for s in self.steps[self.i + 1:self.i + 5] if s["fn"] == "captura_vm"), "")
        cmds = [self.subst(s["a"][0])[:80] for s in before[-8:] if s["fn"] == "executa"][-3:]
        return " · ".join(x[:150] for x in (title, text, caption and f"después se captura: «{caption}»",
                                            cmds and "órdenes anteriores: " + " ; ".join(cmds)) if x)

    def review_command(self, cmd, sent, png, prompt, new, items=None):
        if self.verifier:
            m = self.machine()
            kind = ("la consola de un aparato de Cisco Packet Tracer" if getattr(m, "host", False)
                    else "Windows (cmd o PowerShell)" if m.os_kind() == "windows" else "Linux")
            self.verifier.add(self.i, "orden", cmd, shots=(sent, png), os=kind, ctx=self.context(), prompt=prompt,
                              seen=", ".join(new), items=items)

    ACTIONS = {"obre": "Abrir el programa «{0}»", "clic_text": "Hacer clic en «{0}»",
               "doble_clic_text": "Hacer doble clic en «{0}»", "clic_dret_text": "Hacer clic derecho en «{0}»",
               "clic_icona": "Hacer clic en el icono «{0}»", "doble_clic_icona": "Hacer doble clic en el icono «{0}»",
               "clic_dret_icona": "Hacer clic derecho en el icono «{0}»", "omple": "Rellenar el campo «{0}»",
               "marca": "Marcar la casilla «{0}»", "desmarca": "Desmarcar la casilla «{0}»",
               "tecleja": "Escribir dentro del programa abierto: «{0}»"}

    def review_action(self, fn, a):
        """Después de abrir un programa, hacer clic, rellenar o teclear: el revisor mira cómo ha quedado la pantalla."""
        if not self.verifier or self.verifier.off or fn not in self.ACTIONS:
            return
        try:
            m = self.machine()
            png = self.settle(3)      # la pantalla ya quieta, para no juzgar una ventana a medio abrir
            kind = ("una ventana de Cisco Packet Tracer" if getattr(m, "host", False)
                    else "Windows" if m.os_kind() == "windows" else "Linux")
            self.verifier.add(self.i, "accion", self.ACTIONS[fn].format(a[0][:200]), png=png, os=kind, ctx=self.context())
        except Stopped:
            raise
        except Exception:  # noqa: BLE001  (revisar es un extra: si no se puede mirar, el paso ya está hecho)
            pass

    def review_capture(self, png, caption):
        """Antes de guardar una captura, que el revisor la mire (y, de paso, lo que tuviera pendiente). Devuelve True
        si el alumno ha tenido que intervenir: entonces la pantalla ha podido cambiar y hay que volver a capturar."""
        if not self.verifier or self.verifier.off:
            return False
        text = "\n".join(r["text"] for r in vmlib.text_rows(vmlib.read_screen(png)))
        # la imagen solo se manda si es de una máquina virtual: la de este ordenador no sale de aquí
        own = getattr(self.machine(), "host", False)
        self.verifier.add(self.i, "captura", caption, screen=text, ctx=self.context(), png=None if own else png)
        self.verifier.flush(15)
        return self.review_pause()

    def review_pause(self):
        """Cuenta al alumno los fallos nuevos que ha visto el revisor. En modo «parar y preguntarme» espera a que los
        mire; en los modos sin parar ya han quedado apuntados como avisos. True si se ha parado a preguntar."""
        fresh = self.verifier.news() if self.verifier else []
        if not fresh or self.onfail != "ask":
            return False
        lines = "\n".join(f"· Paso {f['i'] + 1}: {f['msg']}" for f in fresh[:4])
        self.ask("manual", f"{lines}\nMíralo en la máquina y arréglalo a mano si hace falta. Después pulsa Continuar "
                           "(si la IA se equivoca, Continuar también).")
        return True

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
                m = self.vms[self.cur]      # una ventana de este ordenador se mira sin traerla delante
                self.screen = (m.peek() if hasattr(m, "peek") else m.screenshot()) or self.screen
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

    def open_pc(self, title):
        """Una ventana de Packet Tracer de este ordenador. Se pide permiso al alumno una vez por ejecución."""
        if not getattr(self, "_pc_ok", False):
            self.ask("manual", "Esta práctica va a manejar con el ratón y el teclado la ventana de Packet Tracer de ESTE "
                               "ordenador (solo esa ventana). Mientras trabaja, no toques el ratón ni el teclado. "
                               "Activa «No molestar» si no quieres que un aviso de mensaje salga en una captura. "
                               "Pulsa Continuar para permitirlo.")
            self._pc_ok = True
        for attempt in range(4):
            try:
                w = host.Window(title)
                break
            except host.Unavailable as e:      # no es cosa de esta ventana: aquí no se puede ver o manejar la pantalla
                host.stop()
                raise NoRetry(f"{e} Haz tú este apartado en Packet Tracer.") from e
            except vmlib.VMError as e:
                if attempt == 3:
                    raise NoRetry(f"{e} Haz tú este apartado en Packet Tracer.") from e
                self.ask("manual", f"{e} Ábrela (en Packet Tracer, haz clic en ese aparato), déjala a la vista y pulsa Continuar.")
        self.say(f"Manejo la ventana «{title}» de este ordenador.")
        return w

    def pc_lost(self):
        """Se ha cortado el permiso para ver y manejar la pantalla de este ordenador (el alumno ha dejado de
        compartirla, o se ha bloqueado): se suelta todo y, si se sigue, se le vuelve a pedir permiso."""
        for k in [k for k in self.vms if k.startswith("pc:")]:
            self.vms.pop(k)
        host.stop()
        self._pc_ok = False

    def on_pc(self):
        return self.cur.startswith("pc:")

    def machine(self):
        if self.cur.startswith("pc:"):
            if self.cur not in self.vms:
                self.vms[self.cur] = self.open_pc(self.cur[3:])
            return self.vms[self.cur]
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
            self.vms[self.cur] = vmlib.VM(name, kb_load().get(name) if kb_load().get(name) in vmlib.LAYOUTS else self.layout)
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

    def floor(self):
        """Hasta dónde llega la parte útil de la pantalla. En Windows se quita la barra de tareas; en Linux no se quita
        nada: una terminal llena llega hasta abajo del todo y ahí está su último renglón."""
        m = self.machine()
        return m.size()[1] * (0.94 if getattr(m, "windows", False) else 1.0)

    def settle(self, limit=8, step=0.4):
        """Espera a que la pantalla de la VM deje de cambiar (la comanda ha acabado de escribir su salida)."""
        m, end = self.machine(), time.time() + limit
        prev, calm = m.screenshot(), 0
        while time.time() < end:
            self.sleep(step)
            cur = m.screenshot()
            calm = calm + 1 if vmlib.same_screen(prev, cur) else 0
            prev = cur
            if calm >= 2:
                break
        self.screen = prev
        return prev

    def after_command(self, cmd, next_fn, limit=12.0, left=None, prompt="", sent=None):
        """Después de pulsar Enter: espera a que la terminal vuelva a pedir órdenes (como mucho `limit` segundos) y mira
        si hay una contraseña pendiente o errores nuevos. `left` es dónde empieza el renglón de la orden, `prompt` lo que
        había escrito delante de ella (el indicador de la terminal) y `sent` la captura de justo antes del Enter."""
        m = self.machine()
        height, stays, end, asked, gone = self.floor(), vmlib.stays_open(cmd), time.time() + limit, 0, False
        self.sleep(0.3)
        while True:
            png = self.settle(4, 0.3)
            items, last, back = None, "", False
            if sent:      # primero, solo la parte de abajo de lo que ha cambiado: casi siempre basta y es mucho más rápido
                tail = vmlib.read_changed_tail(sent, png)
                if tail and (left is None or any(abs(it["x"] - left) <= 14 for it in tail)):      # se ve la terminal
                    items, last = tail, vmlib.last_line(tail, height, left)
                    back = vmlib.is_prompt(last, cmd)
            if items is None:
                items = vmlib.read_screen(png)
                last = vmlib.last_line(items, height, left)
                back = vmlib.is_prompt(last, cmd)
            if vmlib.asks_admin(items):
                self.admin_prompt(items)
                self.last_cmd = cmd
                return
            if not back and (vmlib.asks_password(items, height) or rescue.asks_auth(items)):
                if next_fn == "escriu" or asked >= 2:
                    break
                asked += 1
                self.ask("manual", "La VM está pidiendo una contraseña. Escríbela tú en la VM, pulsa Enter allí y luego Continuar.")
                end = time.time() + limit      # ahora es cuando la orden empieza de verdad
                self.sleep(0.5)
                continue
            if back or stays or time.time() > end or vmlib.is_more(last):
                break      # (una salida paginada no va a seguir sola: el guion pulsa espacio o q en el paso siguiente)
            if sent and cmd.strip().lower() in ("exit", "logout") and vmlib.changed_share(sent, png) > 0.04:
                gone = True      # la ventana de la terminal se ha cerrado: ya no hay indicador que esperar
                break
            # la pregunta que el guion va a contestar en el paso siguiente
            asking = next_fn in ("escriu", "tecla", "tecleja") and re.search(r"[?:\])]\s*$", last)
            if asking:
                break
            # quieta y sin acabar: se espera a que cambie algo (mirar si cambia es barato; leerla, no)
            until = min(end, time.time() + (3 if next_fn == "escriu" else 10))
            while time.time() < until and vmlib.same_screen(png, m.screenshot()):
                self.sleep(0.5)
            if next_fn == "escriu" and time.time() >= until:
                break      # lleva un rato parada y el guion trae una respuesta: es que está preguntando
        self.last_cmd = cmd
        if back:
            self._prompts = {**getattr(self, "_prompts", {}), m.name: last}
        if not vmlib.is_locked(items):
            self._lock_checked = time.time()      # se acaba de ver la pantalla: no hace falta volver a mirarla para teclear
        new = vmlib.output_errors(items, cmd, last if back else prompt)
        ours = back and (not prompt or vmlib.same_prompt(prompt, last))      # el indicador de nuestra terminal, no el de otro programa
        if stays:      # un editor, un paginador u otra sesión
            if ours and new:
                w = cmd.split()
                self._dead = w[1] if w[0] == "sudo" and len(w) > 1 else w[0]
                raise NoRetry(f"«{cmd[:50]}» no se ha abierto: en la pantalla sale «{new[0]}».")
            if ours and vmlib.is_pager(cmd):
                self._ended = "pager"      # cabía en una pantalla y ya ha terminado: no hay que pulsar q
            return
        if ours:
            self._ended = "cmd"      # ha terminado sin preguntar nada
        if not gone and (back or next_fn not in ("escriu", "tecla", "tecleja")):      # (si aún está preguntando, no ha acabado)
            self.review_command(cmd, sent, png, prompt, new, items)
        if not back and not gone and left is not None and limit > 20 and next_fn != "escriu" and not vmlib.is_more(last):
            self.note(f"«{cmd[:50]}» seguía sin terminar después de {int(limit)} s y he continuado: dale más segundos a ese executa.")
        if new:
            self.note(f"Después de «{cmd[:50]}» aparece en pantalla: {', '.join(new)}.")

    def clear_typed(self, n, line=False):
        """Borra lo que se acaba de teclear, con retrocesos: vale en una terminal y en cualquier otro sitio.
        Con `line`, además vacía el renglón entero de la terminal (había algo escrito de antes)."""
        m = self.machine()
        m.backspace(n + 4)
        if line:
            m.key("Escape" if m.windows else "ctrl+u")
        self.sleep(0.4)

    def type_command(self, cmd):
        """Escribe una orden y, ANTES de pulsar Enter, comprueba que ha salido bien escrita (así trabaja openQA, con lo
        que openSUSE, Fedora y Debian prueban sus sistemas). Si sale como con el otro teclado, o con las mayúsculas
        cambiadas, lo corrige sola y lo recuerda para esa máquina. Devuelve (dónde empieza el renglón de la orden,
        qué había escrito delante: el indicador de la terminal, la captura con la orden ya escrita)."""
        import difflib
        m = self.machine()
        self.unlocked()
        m.release_keys()
        flipped, last_seen, dirty = False, None, 0
        if getattr(self, "_half", None) == m.name:      # la vez anterior se quedó a medio escribir: primero se vacía el renglón
            self._half = None
            self.clear_typed(len(cmd), line=True)
        known = getattr(self, "_prompts", {}).get(m.name, "")      # el indicador que tenía esa terminal la última vez
        for attempt in range(5):
            before = m.screenshot()
            try:
                missing = m.type(cmd, slow=attempt > 0)      # deprisa; como se comprueba antes del Enter, despacio solo si hace falta
            except vmlib.VMError:
                self._half = m.name
                raise
            self.sleep(0.4)
            after = m.screenshot()
            self.screen, self._last_shot = after, time.time()
            if missing:
                self.clear_typed(len(cmd))
                raise NoRetry("No sé escribir estos caracteres con el teclado de esa máquina: " + " ".join(sorted(set(missing))))
            verdict, score, row, front = "nada", 0.0, None, ""
            for wide in (False, True):      # primero la franja que ha cambiado; si no convence, la pantalla entera
                rows = vmlib.typed_rows(before, after, wide)
                if rows is None:
                    break
                got = vmlib.typed_verdict(rows, cmd, m.layout) if rows else ("nada", 0.0, None, "")
                if got[1] > score or verdict == "nada":
                    verdict, score, row, front = got
                if verdict in ("ok", "otro", "mayus"):
                    break
            if verdict == "no" and score < 0.35:
                verdict = "nada"
            if verdict == "ok":
                clean = re.search(r"[$#>%s]$", front) or vmlib.like_prompt(known, front)      # (la lectura a veces confunde el «#»)
                if front and not clean and not dirty and m.name not in self._odd_prompt:
                    dirty = 1      # delante de la orden había algo escrito que no es el indicador: se vacía el renglón
                    self.clear_typed(len(cmd), line=True)
                    continue
                if dirty and front and not clean:
                    self._odd_prompt.add(m.name)      # es que el indicador de esa terminal es así
                return (row["x"] if row else None), front, after
            seen = (row or {}).get("text", "")
            if verdict == "nada":
                items = vmlib.read_screen(after)
                if vmlib.asks_admin(items):
                    self.admin_prompt(items)
                    continue
                self.clear_typed(len(cmd))      # por si ha ido a parar a algún sitio: nunca se deja a medias
                if vmlib.is_locked(items) or vmlib.asks_password(items, self.floor()) or rescue.asks_auth(items):
                    self._lock_checked = 0
                    self.say("La VM está pidiendo una contraseña.", "warn")
                    self.ask("manual", "La VM está pidiendo una contraseña (o está bloqueada). Escríbela tú en la VM y pulsa Continuar.")
                    continue
                raise vmlib.VMError(f"He tecleado «{cmd[:50]}» y no ha salido en la pantalla: la terminal no está delante.")
            if verdict in ("duda", "no") and last_seen is not None and score >= 0.5 and \
                    difflib.SequenceMatcher(None, seen, last_seen).ratio() >= 0.9:
                # dos veces lo mismo y casi entera: se ha escrito igual las dos veces y es que no se puede leer mejor
                # (letra muy pequeña, algo que la tapa a medias, o un teclado que no es ni español ni inglés)
                if m.name not in self._blurry:
                    self._blurry.add(m.name)
                    self.note(f"No he podido comprobar del todo que «{cmd[:40]}» se ha escrito bien en «{m.name}»: en la pantalla "
                              f"leo «{seen[-50:]}». Puede que algo tape la terminal o que la letra sea muy pequeña. Repasa las capturas.")
                return (row["x"] if row else None), front, after
            self.clear_typed(len(cmd))
            if verdict == "otro" and not flipped and not getattr(m, "host", False):
                flipped = True
                m.layout = "us" if m.layout == "es" else "es"
                kb_save(m.name, m.layout)
                self.note(f"«{m.name}» tiene el teclado en {'inglés' if m.layout == 'us' else 'español'}, no el elegido en «Tus datos y "
                          "teclado»: lo he cambiado solo para esa máquina y lo recordaré.")
            elif verdict == "mayus":
                m.key("capslock")
                self.sleep(0.3)
                self.say("La VM tenía las mayúsculas bloqueadas: las he quitado.", "warn")
            elif attempt >= 2:
                raise vmlib.VMError(f"No consigo escribir bien «{cmd[:50]}»: en la pantalla sale «{seen[-60:]}». "
                                    "Revisa el teclado elegido en «Tus datos y teclado».")
            else:
                self.sleep(4)      # si lo tapaba un aviso del sistema, se le da tiempo a irse antes de volver a escribir
            last_seen = seen
        raise vmlib.VMError(f"No consigo escribir bien «{cmd[:50]}» en la VM.")

    def vm_name_of(self, vid, label=""):
        """El nombre en VirtualBox de la máquina con ese id, sin cambiar la máquina en la que se está trabajando."""
        cur = self.cur
        try:
            self.cur = vid
            if label:
                self.vm_names.setdefault(vid, label)
            return self.machine().name
        finally:
            self.cur = cur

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
        if time.time() - getattr(self, "_lock_checked", 0) < 20 or getattr(self.machine(), "host", False):
            return      # (este ordenador no se mira entero nunca, y si la app funciona es que no está bloqueado)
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
        m.release_keys()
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
        if fn in ("tecleja", "tecla", "escriu"):
            key = st["a"][0].strip().lower()
            if self._dead:      # el programa donde había que teclear esto no llegó a abrirse: en la terminal sería otra cosa
                if self._dead != "(dicho)":
                    self.note(f"No he tecleado los pasos que iban dentro de «{self._dead}», porque no se abrió.")
                    self._dead = "(dicho)"
                return
            if (fn == "escriu" and self._ended) or (fn == "tecla" and self._ended == "pager" and key in ("q", "space", "espacio", "return", "enter")):
                self.say("No hace falta: la orden anterior ya había terminado sin preguntar nada.")
                return
        elif fn not in ("titol", "text", "espera", "captura_vm", "captura", "espera_text", "pregunta", "ip_de", "pc", "xarxa_nat", "connecta_xarxa"):
            self._dead = self._ended = None
        if fn == "tecleja":
            self._ended = None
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
        elif fn == "ip_de":
            var, label = st["a"][0].strip(), a[2] or self.vm_names.get(a[1], a[1])
            ip = vmlib.guest_ip(self.vm_name_of(a[1] or "vm", a[2]))
            if ip:
                self.say(f"La IP de {label} es {ip} (me la da VirtualBox).")
            else:
                ip = str(self.ask("pregunta", f"No he podido saber sola la IP de {label}. Míralo en esa máquina (ip a, ipconfig) "
                                              "y escríbela aquí.", var=var) or "").strip()
            self.vars[var] = ip
        elif fn == "xarxa_nat":
            try:
                self.say(vmlib.nat_network(a[0].strip(), a[1]))
            except vmlib.VMError as e:
                raise NoRetry(str(e)) from None
        elif fn == "connecta_xarxa":
            if self.on_pc():
                raise NoRetry("connecta_xarxa va después de un paso «vm»: conecta una máquina virtual, no este ordenador.")
            try:
                done = vmlib.attach_nat(self.machine().name, a[0].strip())
            except vmlib.VMError as e:
                raise NoRetry(str(e)) from None
            (self.say if "ya estaba" in done else self.note)(done)
            if "ya estaba" not in done:
                end, ip = time.time() + 60, None      # se espera a que la red le dé dirección (si la máquina la pide)
                while time.time() < end and not ip:
                    self.sleep(3)
                    ip = vmlib.has_lease(self.machine().name, a[0].strip())
                if ip:
                    self.say(f"La red «{a[0].strip()}» le ha dado la dirección {ip}.")
                    self.sleep(6)      # y unos segundos para que el sistema termine de configurarla
                else:
                    self.say("La máquina no ha pedido dirección en un minuto (normal si tiene una IP fija puesta). Sigo.")
        elif fn == "pc":
            self.cur = "pc:" + a[0]
            self.last_point = None
            self.machine()
        elif fn == "vm":
            self.cur = a[0]
            self.last_point, self._err_stale = None, True
            self.vm_names[a[0]] = a[1] or a[0]
            self.machine()
        elif fn == "executa":
            left, prompt, sent = self.type_command(a[0])
            self.machine().enter()
            nxt = self.steps[self.i + 1]["fn"] if self.i + 1 < len(self.steps) else ""
            # los segundos son el máximo que puede tardar: en cuanto la terminal vuelve, se sigue
            self.after_command(a[0], nxt, num(a[1], 2) + 12, left, prompt, sent)
        elif fn == "escriu":
            self._answered = {*getattr(self, "_answered", ()), a[0]}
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
            if getattr(m, "host", False):
                raise NoRetry("En este ordenador la app no abre programas: ábrelo tú (pon antes un paso manual).")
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
                    if len(spans) > 1 and self.last_point:      # la misma etiqueta sale en otra ventana (p. ej. en la
                        px, py = self.last_point                 # salida de ipconfig): vale la más cercana al último clic
                        spans = sorted(spans, key=lambda s: (s[0] - px) ** 2 + (s[1] - py) ** 2)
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
                self.last_point = spot
                self.sleep(0.4)
                if m.os_kind() == "windows" and re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", a[1].strip()):
                    # campo de dirección IP de Windows: son cuatro casillas. Se va al final de la última, se borra
                    # todo hacia atrás (el retroceso salta de casilla en casilla) y se escribe desde la primera
                    for _ in range(16):
                        m.key("Right")
                    for _ in range(20):
                        m.key("BackSpace")
                    self.sleep(0.2)
                    parts = a[1].strip().split(".")
                    for k, part in enumerate(parts):
                        self.type(part)
                        if k < 3 and len(part) < 3:      # con tres cifras Windows ya salta solo a la casilla siguiente
                            self.type(".")
                        self.sleep(0.15)
                else:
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
            png = self.awake()
            if self.review_capture(png, a[1]):      # el alumno ha tocado algo: la captura buena es la de ahora
                self.settle(8)
                png = self.awake()
            self.shot(png, a[1])
        elif fn == "captura":
            self.machine()
            if self.onfail == "ia":      # sin preguntas: se captura lo que hay y se deja apuntado para repasarlo
                self.settle(6)
                ans = None
                self.note(f"Captura hecha sin preguntarte («{a[0][:80]}»): comprueba en el documento que enseña lo que toca.")
            else:
                ans = self.ask("captura", a[0]) or {}
            png = base64.b64decode(ans["image"]) if isinstance(ans, dict) and ans.get("image") else self.machine().screenshot()
            self.shot(png, a[1])
        self.review_action(fn, a)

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
        if not actions or "(memoria)" in tried or self.on_pc():      # (en este ordenador no se repiten atajos de memoria)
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
                    or vmlib.asks_password(items, self.floor()))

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

    def story(self, i):
        """Lo que la IA necesita saber para decidir: de qué va la práctica, en qué máquina estamos y qué se ha hecho
        en los pasos anteriores (con lo que salió mal en cada uno)."""
        m = self.machine()
        kind = "Windows" if m.os_kind() == "windows" else "Linux"
        doc = getattr(self, "doc", None) or {}
        rows = [f"Práctica: {doc.get('titol') or doc.get('practica') or '(sin título)'}",
                f"Máquina: {self.vm_names.get(self.cur, self.cur)} ({kind})" if hasattr(self, "vm_names") else f"Máquina: {kind}"]
        old, self.i = self.i, i
        try:
            ctx = self.context()
        finally:
            self.i = old
        if ctx:
            rows.append("Apartado: " + ctx)
        said = {}
        for e in self.log:
            if e["kind"] in ("warn", "error") and i - 10 <= e["i"] < i:
                said.setdefault(e["i"], []).append(e["msg"])
        done = []
        for k in range(max(0, i - 10), i):
            if self.steps[k]["fn"] in ("titol", "text"):
                continue
            done.append(f"{k + 1}. {self.line(self.steps[k])[:140]} → " + ("; ".join(said[k])[:200] if k in said else "hecho"))
        if done:
            rows.append("Pasos anteriores y cómo han salido:\n" + "\n".join(done))
        return "\n".join(rows)

    def try_unstick(self, i, tried):
        if self.on_pc():
            return False      # en este ordenador no se prueban atajos ni se cambia de ventana: se pregunta al alumno
        try:
            return self.unstick(i, tried)
        except Stopped:
            raise
        except Exception as e:  # noqa: BLE001
            self.say(f"No he podido probar otras maneras: {e}", "warn")
            return False

    def ai_help(self, i, error, tried):
        """Pide a la IA una acción para desatascar el paso. True si ha hecho algo y hay que reintentar."""
        if self.on_pc():
            return False      # una IA no decide teclas ni clics en este ordenador, ni recibe su pantalla: solo en las máquinas
        try:
            self.screen = self.awake()
            items = vmlib.read_screen(self.screen)
            texts = [it["text"] for it in sorted(items, key=lambda t: (t["y"], t["x"]))]
            boxes = vmlib.icon_boxes(self.screen, items)
            image = vmlib.draw_marks(self.screen, boxes) if boxes else self.screen
        except Exception:  # noqa: BLE001
            return False
        self.say("Pregunto a la IA qué hacer…")
        nxt = [self.line(s) for s in self.steps[i + 1:i + 6]]
        fn, arg, who = ai.advise(self.line(self.steps[i]), error, nxt, texts,
                                 [t for t in tried if not t.startswith("(")], image, len(boxes), self.secrets(),
                                 context=self.story(i))
        if ai.thought:
            self.say(f"La IA piensa: {ai.thought}", "ia")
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
            if self.verify:
                if ai.ready():
                    self.verifier = Verifier(self)
                    self.say("Revisión con IA activada: irá diciendo si cada orden y cada captura han salido bien.")
                else:
                    self.say("La revisión con IA está activada pero no hay ninguna IA lista (falta poner la clave en "
                             "«Tus datos y teclado»). Sigo sin ella.", "warn")
            while i < len(self.steps):
                self.i = i
                if self._stop:
                    raise Stopped()
                self.review_pause()      # si el revisor ha visto un fallo en un paso anterior, se cuenta antes de seguir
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
                    if isinstance(e, host.Unavailable) or (self.on_pc() and not isinstance(e, vmlib.VMError)):
                        self.pc_lost()       # ya no se puede ver o manejar la pantalla de este ordenador
                    elif not isinstance(e, vmlib.VMError):
                        self.reconnect()     # fallo de conexión con VirtualBox: se vuelve a conectar al reintentar
                    if has_plan_b:
                        self.say(f"{e} Pruebo el plan B.", "warn")
                        prev_failed, i = True, i + 1
                        continue
                    if isinstance(e, NoRetry) and self.onfail in ("ia", "auto"):
                        self.say(f"{e} Sigo sin este paso.", "error")
                        self.keep_fail(i)
                        self.failed.append({"i": i, "msg": str(e)})
                        prev_failed, tries, tried, i = True, 0, [], i + 1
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
                        self.keep_fail(i)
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
                        self.keep_fail(i)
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
            self.i = len(self.steps) - 1
            if self.verifier:
                self.verifier.flush(25)      # los últimos pasos, antes de cerrar
                self.review_pause()
                if self.verifier.summary():
                    self.say(self.verifier.summary(), "warn" if self.verifier.fails else "ia")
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
            if self.verifier:
                self.verifier.close()
            self.write_record()
            for m in self.vms.values():
                m.close()
            host.stop()      # deja de compartir la pantalla de este ordenador (y GNOME quita su indicador)

    def keep_fail(self, i):
        """Guarda cómo estaba la pantalla de la máquina cuando un paso se dio por perdido (para poder ver qué pasó)."""
        try:
            if self.on_pc():
                return      # la pantalla de este ordenador no se guarda
            self.outdir.mkdir(parents=True, exist_ok=True)
            (self.outdir / f"fallo-paso-{i + 1}.png").write_bytes(self.machine().screenshot())
        except Exception:  # noqa: BLE001
            pass

    def write_record(self):
        """Deja en la carpeta de la práctica un registro de lo que ha pasado, paso a paso, con las contraseñas tachadas.
        Sirve para averiguar por qué algo ha fallado sin tener que copiar los avisos a mano."""
        try:
            rows = [f"Scripts ASIX · registro del {time.strftime('%d-%m-%Y %H:%M')} · estado: {self.status} · "
                    f"si falla: {self.onfail} · revisor: {'sí' if self.verifier else 'no'}", ""]
            last = None
            for e in self.log:
                if e["i"] != last and 0 <= e["i"] < len(self.steps):
                    last = e["i"]
                    rows.append(f"[{last + 1}] {self.line(self.steps[last])}")
                rows.append(f"      {e['kind']}: {e['msg']}")
            rows += ["", "PASOS FALLIDOS: " + (", ".join(str(f["i"] + 1) for f in self.failed) or "ninguno")]
            self.outdir.mkdir(parents=True, exist_ok=True)
            (self.outdir / "registro.txt").write_text(ai.mask("\n".join(rows), self.secrets()), encoding="utf-8")
        except Exception:  # noqa: BLE001  (el registro es un extra)
            pass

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
