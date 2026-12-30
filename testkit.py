"""Lo que comparten todas las pruebas.

Se importa ANTES que cualquier módulo del programa: así las pruebas escriben en una carpeta temporal
y nunca tocan los datos del alumno, sus claves ni su memoria.

Debajo están los ayudantes de mentira (una VM, un escritorio, un servicio de IA). Cada uno importa
dentro lo que usa del programa: así `import testkit` no arrastra el motor y las pruebas de un módulo suelto
no dependen de que los demás estén sanos.
"""
import atexit
import contextlib
import os
import shutil
import tempfile
import time

TMP = tempfile.mkdtemp()
tempfile.tempdir = TMP      # lo que otras pruebas creen con mkdtemp() también cae aquí y se borra con ella al terminar
if not os.environ.get("SCRIPTS_ASIX_KEEP_TMP"):      # (para mirar a mano lo que dejó una pasada: SCRIPTS_ASIX_KEEP_TMP=1)
    atexit.register(shutil.rmtree, TMP, True)
os.environ.update(SCRIPTS_ASIX_DATA=TMP, SCRIPTS_ASIX_OUT=TMP, SCRIPTS_ASIX_CONF=TMP + "/conf",
                  SCRIPTS_ASIX_IA=TMP + "/ia.json", SCRIPTS_ASIX_MEM=TMP + "/mem",
                  SCRIPTS_ASIX_EYE="off", SCRIPTS_ASIX_MODELS=TMP + "/modelos",       # las pruebas no encienden el modelo
                  # la IA integrada, también aparte: aunque alguien tenga puesta la variable en su entorno, ninguna prueba
                  # toca (ni lee, ni arranca) la instalación de verdad del PC
                  SCRIPTS_ASIX_IA_LOCAL=TMP + "/ia-local",
                  # y ninguna prueba abre el Packet Tracer de verdad de este ordenador (`host.launch_pt` lo mira)
                  SCRIPTS_ASIX_PRUEBAS="1")


def isolate():
    """Si algún módulo del programa se importó ANTES que este archivo (un guion suelto que hace `import engine` y luego
    `from testkit import loop`), sus rutas ya apuntan a los archivos DE VERDAD del alumno. Aquí se corrigen todas: pasó
    de verdad (23-12-2026) que un guion así vació los datos del alumno. Se llama al importar y antes de cada escritura."""
    import sys
    from pathlib import Path
    tmp = Path(TMP)
    paths = {"core": {"CONF": tmp / "conf", "MEM": tmp / "mem"}, "engine": {"CONF": tmp / "conf", "MEM": tmp / "mem"},
             "fleet": {"MEM": tmp / "mem"}, "ai": {"CONF": tmp / "ia.json"}, "server": {"DATA": tmp, "OUT": tmp},
             "eyes": {"MODELS": tmp / "modelos", "MODE": "off"}, "ocr": {"MODELS": tmp / "modelos"}}
    for name, values in paths.items():
        mod = sys.modules.get(name)
        for key, value in values.items():
            if mod is not None and hasattr(mod, key) and getattr(mod, key) != value:
                setattr(mod, key, value)


def inside(path):
    """¿Esa ruta está dentro de la carpeta temporal de las pruebas? Lo que no lo esté NO se escribe."""
    from pathlib import Path
    try:
        Path(path).resolve().relative_to(Path(TMP).resolve())
        return True
    except ValueError:
        return False


isolate()


def box(text, x, y, w=200, h=16):
    return {"text": text, "x": x, "y": y, "w": w, "h": h}


CODE = '''PRACTICA="T1"
TITOL="Prova"

manual "Engega la VM"
obre "lusrmgr.msc"
espera_text "Usuarios y grupos locales" 20
si_falla manual "Obre-la tu"
omple "Nombre de usuario" "admin$COGNOM"
desmarca "El usuario debe cambiar"
marca "La contraseña nunca expira"
clic_icona "Paperera" "esquerra"
clic_dret_icona "Fitxers"
clic_icona "X de tancar"
si_falla tecla "alt+F4"
si_veu "¿Desea continuar?" escriu "s"
roda "avall" "3"
captura_vm "a" "b"
final'''


class FakeVM:
    """Una VM de mentira: cada «pantalla» es una lista de textos, y `moves` dice a qué pantalla lleva cada tecla o clic.
    Como `vm.VM`, apunta cuándo se le mandó lo último (`last_input`: teclas, texto y clics, no el ratón suelto) y dónde
    quedó el ratón (`pointer`). Para las pruebas del bucle principal: `name`, `state` (el de VirtualBox) y `ostype`. Con
    `images` ({pantalla: PNG fabricado con PIL}) y `size`, la captura es esa imagen (para medir píxeles de verdad)."""

    def __init__(self, screens, moves, now="a", name="VM", state="running", ostype="Windows10_64", os="windows", images=None,
                 size=(1000, 800)):
        self.screens, self.moves, self.now, self.did = screens, moves, now, []
        self.images, self._size = images or {}, size
        self.name, self.state, self.ostype, self.os, self.layout, self.windows = name, state, ostype, os, "es", os == "windows"
        self.last_input, self.pointer = 0.0, None

    def go(self, what):
        self.did.append(what)
        self.last_input = time.time()
        self.now = self.moves.get((self.now, what), self.now)

    size = lambda self: self._size  # noqa: E731
    os_kind = lambda self: self.os  # noqa: E731
    screenshot = lambda self: self.images.get(self.now) or self.now.encode()  # noqa: E731
    key = lambda self, combo: self.go("tecla " + combo.lower())  # noqa: E731
    enter = lambda self: self.go("intro")  # noqa: E731
    ready = lambda self: []  # noqa: E731
    close = release_keys = lambda self: None  # noqa: E731

    def type(self, text, slow=False):
        self.go("escribe " + text)
        return []

    def move(self, x, y, buttons=0):
        self.pointer = (int(x), int(y))

    def wake(self):
        self.did.append("despierta")
        self.now = self.moves.get((self.now, "despierta"), self.now)

    def scroll(self, x, y, n):      # cada 5 muescas de rueda, una pantalla
        for _ in range(abs(n) // 5):
            self.go("rueda abajo" if n > 0 else "rueda arriba")

    def click(self, x, y, button=1, double=False):
        self.pointer = (int(x), int(y))
        hit = next((it["text"] for it in self.screens[self.now] if it["x"] <= x <= it["x"] + it["w"] and it["y"] <= y <= it["y"] + it["h"]), "nada")
        self.go("clic " + hit)


def fake_run(line, screens, moves, onfail="auto"):
    """Un ejecutor con un solo paso delante de una VM de mentira (sin hilo, sin esperas de verdad)."""
    import dsl      # (el lector de prácticas: sin el servidor, que no hace falta aquí)
    import engine
    doc, problems = dsl.import_script('PRACTICA="T"\nTITOL="t"\n' + line + "\nfinal")
    assert not problems, problems
    import threading
    run = engine.Run.__new__(engine.Run)
    run.steps, run.onfail, run.i, run.cur = doc["steps"], onfail, 0, "vm"
    run.swap, run.log, run.notes, run.vars, run.known = {}, [], [], {}, [set()] * len(doc["steps"])
    run.last_point, run._stop, run._last_shot, run.screen, run.asked = None, False, 0, None, []
    # lo que el motor nuevo mira antes de tocar (guard, look): sin máquinas ni ajustes guardados
    run.settings, run.busy, run.heart, run.by_ai, run.win = dict(engine.SETTINGS), threading.RLock(), None, False, None
    run._looks, run._good, run.terms, run.cards, run.vm_os, run._mstate = {}, {}, {}, {}, {}, {}
    run.vm_names, run.last_out, run.last_kind = {"vm": "la máquina virtual"}, None, None
    fake = FakeVM(screens, moves)
    run.vms = {"vm": fake}
    run.cards = {"vm": {}}      # la ficha sin preguntar a VirtualBox: el resultado no depende de las máquinas de este PC
    run.sleep = lambda secs: None
    run.ask = lambda kind, text, **extra: (run.asked.append(kind), fake.go("alumno"))[0]
    # esperar al alumno: se apunta como «espera» y el alumno «hace lo suyo» (la máquina pasa por la jugada «alumno»)
    run.wait_student = lambda msg, check=None, extra=None: (run.asked.append("espera"), fake.go("alumno"))[0]
    return run, fake


def items_state(items, size=(1000, 800)):
    """Qué pantalla es, solo por sus textos (sin imagen): lo que dirían `screen.state` con esos textos. Las pantallas de
    mentira no tienen píxeles: una petición de contraseña se reconoce por su último renglón."""
    import screen
    w, h = size
    st = screen._uac(items, w, h) or screen._auth(items, h) or screen._lock(items, w, h) or screen._tty(items, False)
    last = max(items, key=lambda it: it["y"]) if items else None
    if not st and last and screen._ask(last, screen._ending(last["text"])):
        st = screen._out("password", "La terminal pide una contraseña: escríbela tú en la máquina.",
                         detail={"sudo": "sudo" in last["text"].lower(), "line": last["text"]})
    return st or screen._out("desktop")


class fake_screen:
    """Mientras dura, «leer la pantalla» devuelve los textos de la pantalla de mentira (`ocr.read`, `ocr.read_union` y
    `screen.state`, que la clasifica por sus textos). Con `images` (las de `FakeVM`), una imagen da los textos de su pantalla."""

    def __init__(self, screens, images=None):
        self.screens, self.names = screens, {png: name for name, png in (images or {}).items()}

    def __enter__(self):
        import glyphs
        import ocr
        import screen
        import vm
        self.old = vm.is_blank, vm.changed_share, ocr.read, ocr.read_union, screen.state, glyphs.console_text
        texts = lambda png, *a, **k: self.screens.get(self.names.get(png) or _screen_name(png), [])  # noqa: E731
        vm.is_blank, vm.changed_share = (lambda png: False), (lambda a, b: 0.0 if a == b else 1.0)
        ocr.read = ocr.read_union = texts
        screen.state = lambda png, items=None, os_kind="linux", size=None: items_state(texts(png) if items is None else items)
        glyphs.console_text = lambda png: None
        return self

    def __exit__(self, *exc):
        import glyphs
        import ocr
        import screen
        import vm
        vm.is_blank, vm.changed_share, ocr.read, ocr.read_union, screen.state, glyphs.console_text = self.old


class fixed_state:
    """Mientras dura, `screen.state` contesta lo que diga la prueba: un tipo («lock», «desktop»…) o un diccionario
    entero, uno por mirada (el último se repite). `seen` cuenta las miradas."""

    def __init__(self, *states):
        self.states, self.seen = list(states), 0

    def answer(self, png, items=None, os_kind="linux", size=None):
        import screen
        st = self.states[min(self.seen, len(self.states) - 1)]
        self.seen += 1
        return dict(st) if isinstance(st, dict) else screen._out(st, f"({st})")

    def __enter__(self):
        import glyphs
        import screen
        self.old = screen.state, glyphs.console_text
        screen.state, glyphs.console_text = self.answer, (lambda png: None)
        return self

    def __exit__(self, *exc):
        import glyphs
        import screen
        screen.state, glyphs.console_text = self.old


def _screen_name(png):
    """El nombre de la pantalla de mentira (sus bytes son el nombre), o None si es una captura de verdad."""
    try:
        return png.decode() if isinstance(png, bytes) else None
    except UnicodeDecodeError:
        return None


class fake_fronts:
    """Mientras dura, `gui.front` (la ventana de delante) contesta según la pantalla de mentira: {pantalla: {"box", "title"}
    o None}. Una pantalla que no está en la lista no tiene ventana delante (None), como el escritorio. El título se da
    tal cual: sirve para probar que nadie se lo cree (el de verdad a veces es el de la fila de detrás). Con `images`, como
    `fake_screen`."""

    def __init__(self, fronts, images=None):
        self.fronts, self.names = fronts, {png: name for name, png in (images or {}).items()}

    def answer(self, png, items=None):
        got = self.fronts.get(self.names.get(png) or _screen_name(png))
        return {"box": tuple(got["box"]), "title": got.get("title", "")} if got else None

    def __enter__(self):
        import gui
        self.old = gui.front
        gui.front = self.answer
        return self

    def __exit__(self, *exc):
        import gui
        gui.front = self.old


class fake_toggle:
    """Mientras dura, `gui.toggle` (el control de marcar de una fila) contesta según la pantalla de mentira: {pantalla: True,
    False o None}: un interruptor en el sitio del acierto, encendido, apagado o sin estado claro. Una pantalla que no está
    en la lista no tiene control (None)."""

    def __init__(self, states):
        self.states = states

    def answer(self, png, hit):
        name = _screen_name(png)
        if name not in self.states:
            return None
        x, y = int(hit["x"]), int(hit["y"])
        return {"x": x, "y": y, "kind": "switch", "state": self.states[name], "box": (x - 12, y - 8, x + 12, y + 8)}

    def __enter__(self):
        import gui
        self.old = gui.toggle
        gui.toggle = self.answer
        return self

    def __exit__(self, *exc):
        import gui
        gui.toggle = self.old


def stuck(line, screens, moves, onfail="auto"):
    """Deja un paso atascado delante de una VM de mentira y prueba el rescate: (¿lo saca?, la VM, el ejecutor, lo probado)."""
    run, fake = fake_run(line, screens, moves, onfail)
    run.locate = lambda text, nth, timeout, **kw: run.asked.append(f"espera {timeout:g} s")      # esperar de verdad no hace falta aquí
    tried = []
    with fake_screen(screens):
        return run.unstick(0, tried), fake, run, tried


class FakeDesk:
    """Un escritorio de mentira para probar la ventana del PC sin tocar el de verdad: `wins` es
    {número: (título, clase) o (título, instancia, clase)}; apunta las teclas, los clics y las órdenes que se le dan."""

    def __init__(self, wins, active=None):
        self.wins, self.active, self.root = dict(wins), active, (2560, 1600)
        self.geo = {w: (100, 100, 1000, 800) for w in wins}
        self.keys, self.buttons, self.ran, self.stops = [], 0, [], 0
        self.steal_at = self.focus_after = None
        desk = self

        class S:
            monitor = {"connector": "eDP-1", "x": 0, "y": 0, "scale": 1.0}
            stream = "/stream"

            def frame(self):
                from PIL import Image
                return Image.new("RGB", (2560, 1600))

            def call(self, method, sig, *args):
                if method == "NotifyKeyboardKeysym" and args[1]:
                    desk.keys.append(args[0])
                    if len(desk.keys) == desk.steal_at:
                        desk.active = 0x99
                if method == "NotifyPointerButton" and args[1]:
                    desk.buttons += 1
        self.session = S()

    def run(self, *a):
        self.ran.append(a)
        if a[:2] == ("wmctrl", "-l"):
            return "".join(f"{hex(w)}  0 pc {v[0]}\n" for w, v in self.wins.items())
        if a[:3] == ("wmctrl", "-i", "-r") and a[4] == "-e":
            self.geo[int(a[3], 16)] = tuple(int(n) for n in a[5].split(",")[1:])
            return ""
        if a[:3] == ("wmctrl", "-i", "-a"):
            if self.focus_after is not None:
                self.focus_after -= 1
                if self.focus_after <= 0:
                    self.active = int(a[3], 16)
            return ""
        if a[:2] == ("xprop", "-id"):
            v = self.wins.get(int(a[2], 16))
            return f'WM_CLASS(STRING) = "{v[-2] if len(v) > 2 else v[-1]}", "{v[-1]}"\n' if v else ""
        if a[:2] == ("xprop", "-root"):
            return f"_NET_ACTIVE_WINDOW(WINDOW): window id # {hex(self.active or 0)}\n"
        if a[:2] == ("xwininfo", "-root"):
            return f"  Width: {self.root[0]}\n  Height: {self.root[1]}\n"
        if a[:2] == ("xwininfo", "-id"):
            if int(a[2], 16) not in self.wins:
                return ""
            x, y, w, h = self.geo[int(a[2], 16)]
            return f"  Absolute upper-left X:  {x}\n  Absolute upper-left Y:  {y}\n  Width: {w}\n  Height: {h}\n  Map State: IsViewable\n"
        return "  Caps Lock:   off\n" if a[0] == "xset" else ""

    def window(self, title):
        import host
        return host.Window(title)

    def __enter__(self):
        import host
        import types
        self.old = host._run, host.session, host.stop, host.time
        host._run, host.session = self.run, lambda: self.session
        host.stop = lambda: setattr(self, "stops", self.stops + 1)
        host.time = types.SimpleNamespace(sleep=lambda s: None, time=self.old[3].time)
        return self

    def __exit__(self, *exc):
        import host
        host._run, host.session, host.stop, host.time = self.old


class FakeAI:
    """Un servicio de IA de mentira que habla el formato de siempre (el de «chat completions»), para probar sin claves.
    `plan` es una lista de respuestas, una por petición: un texto (lo que contesta) o un número (el error que da)."""

    def __init__(self, plan, models=("modelo-a",)):
        import http.server
        import json
        import threading
        fake = self
        self.plan, self.models, self.seen, self.lists = list(plan), list(models), [], 0

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, code, data):
                body = json.dumps(data).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                if code == 429:
                    self.send_header("Retry-After", "30")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                fake.lists += 1
                self.reply(200, {"data": [{"id": m} for m in fake.models]})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.seen.append({"model": body["model"], "key": self.headers.get("Authorization"), "body": body})
                step = fake.plan.pop(0) if fake.plan else "1 OK"
                if isinstance(step, int):
                    return self.reply(step, {"error": {"message": "no"}})
                if isinstance(step, dict) and "to" in step:          # redirige a otra dirección
                    self.send_response(302)
                    self.send_header("Location", step["to"])
                    self.send_header("Content-Length", "0")
                    return self.end_headers()
                if isinstance(step, dict) and "cut" in step:         # promete más de lo que manda y corta
                    self.send_response(200)
                    self.send_header("Content-Length", "500")
                    self.end_headers()
                    return self.wfile.write(b'{"choices": [')
                if isinstance(step, dict):                           # una respuesta con otra forma
                    return self.reply(200, step["raw"])
                self.reply(200, {"choices": [{"message": {"content": step}}]})

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class fake_services:
    """Mientras dura, el archivo de claves tiene estos servicios. Se tratan como de internet (no como locales), salvo
    con `local`; y como los de mentira no tienen https, esa comprobación se salta salvo con `strict`."""

    def __init__(self, *services, local=False, strict=False):
        self.services = [{"on": True, "key": "clave-de-prueba", "rpm": 0, **s} for s in services]
        self.as_local, self.strict = local, strict

    def __enter__(self):
        import json
        import ai
        isolate()
        if not inside(ai.CONF):
            raise RuntimeError("Las pruebas no escriben en el archivo de claves de verdad: " + str(ai.CONF))
        self.old = ai.CONF.read_text(encoding="utf-8") if ai.CONF.exists() else None
        self.local, self.open = ai._local, ai._open
        ai.CONF.write_text(json.dumps({"servicios": self.services}), encoding="utf-8")
        if not self.as_local:
            ai._local = lambda s: False
        if not self.strict:
            ai._open = lambda s, req, timeout: ai._opener.open(req, timeout=timeout)      # (sigue sin seguir redirecciones)
        ai._auto.clear(), ai._skip.clear(), ai._calls.clear()
        ai._replied = ()      # (MPR-5: quién contestó la última consulta de advise; que no venga de otra prueba. Al salir
        #  se deja: alguna prueba lo mira después)

    def __exit__(self, *exc):
        import ai
        ai._local, ai._open = self.local, self.open
        ai._auto.clear(), ai._skip.clear(), ai._calls.clear()
        if self.old is None:
            ai.CONF.unlink(missing_ok=True)
        else:
            ai.CONF.write_text(self.old, encoding="utf-8")


# ---------------------------------------------------------------- el bucle principal de verdad, con máquinas de mentira

class Clock:
    """Un reloj de mentira: `sleep` no espera, solo adelanta la hora. Se pone en lugar del módulo `time` de las piezas
    del motor (lo demás de `time`, como `strftime`, sigue siendo el de verdad)."""

    def __init__(self):
        self.real = time
        self.now = time.time()

    def time(self):
        return self.now

    def sleep(self, secs):
        self.now += max(0.0, secs)

    def __getattr__(self, name):
        return getattr(self.real, name)


TIMED = ("engine", "steps_term", "steps_gui", "recover", "review", "rectify", "fleet", "desatasco", "testkit")      # módulos que miran la hora


@contextlib.contextmanager
def clock():
    """Mientras dura, el motor y las máquinas de mentira usan un reloj de mentira (las esperas no esperan)."""
    import importlib
    c, old = Clock(), {}
    for name in TIMED:
        mod = importlib.import_module(name)
        if getattr(mod, "time", None) is time:
            old[mod], mod.time = mod.time, c
    try:
        yield c
    finally:
        for mod, t in old.items():
            mod.time = t


@contextlib.contextmanager
def loop(code, vms, answers=(), settings=None, onfail="auto", start=0, student=None, ram=(True, ""), memory=None, header=""):
    """Un `Run` DE VERDAD (su __init__, su _main, su step) delante de máquinas de mentira, sin hilo y con reloj de mentira.

    `vms` = {nombre en VirtualBox: máquina de mentira (FakeVM, Consola…, con `state` y `ostype` si se quiere)}: forman el
    inventario de VirtualBox y `vm.VM(nombre)` las devuelve. `answers` contesta, por orden, las preguntas (`ask`); una
    pregunta sin respuesta para la práctica (como si el alumno pulsara «Parar»). En las tarjetas de espera (`espera`) se
    llama a `student(run, prompt)`: ahí la prueba hace lo que haría el alumno (cambiar la pantalla de la máquina).
    Lo que pasa queda en `run.asked` [(tipo, texto, tarjeta)], `run.started` (las que ha encendido) y `run.learned`
    (lo que se ha apuntado con `fleet.remember`).
    Uso:  with loop(code, {"Kali": vm}) as run: run._main()"""
    import core
    import dsl
    import engine
    import fleet
    import vm as vmlib
    doc, problems = dsl.import_script('PRACTICA="T"\nTITOL="t"\n' + header + code + "\nfinal")
    assert not problems, problems
    script = list(answers)

    class LoopRun(engine.Run):
        autostart = False

        def idle(self, secs):
            c.sleep(secs)
            p = self.prompt
            if p and not self._event.is_set():
                if not self.asked or self.asked[-1][2] is not p:
                    self.asked.append((p["kind"], p["text"], p))
                if p["kind"] == "espera":
                    if student:
                        student(self, p)
                elif script:
                    self.answer(script.pop(0))
                else:
                    self.stop()
            return self._event.is_set()

    def inventory():
        return [{"name": n, "state": getattr(v, "state", "running"), "ostype": getattr(v, "ostype", "Ubuntu_64"),
                 "family": "windows" if "windows" in getattr(v, "ostype", "").lower() else "linux", "ram": 2048, "cpus": 1}
                for n, v in vms.items()]

    def start_vm(name):
        started.append(name)
        vms[name].state = "running"
        return True, f"He encendido «{name}»."

    def connect(name, layout="es"):
        if getattr(vms[name], "state", "running") not in ("running", "paused"):
            raise vmlib.VMError(f"La máquina «{name}» no está encendida.")
        vms[name].name = name
        return vms[name]

    started, remembered = [], []
    isolate()
    if not inside(core.CONF):
        raise RuntimeError("Las pruebas no escriben en los datos de verdad del alumno: " + str(core.CONF))
    core.save_student({})      # sin datos guardados de otras pruebas: el nombre del alumno se pregunta siempre
    saved = (fleet.inventory, fleet.start, fleet.ram_ok, fleet.memory, fleet.remember, fleet.card, vmlib.VM)
    fleet.inventory, fleet.start, fleet.ram_ok = inventory, start_vm, (lambda names, inv: ram)
    fleet.memory, fleet.remember = (lambda: dict(memory or {})), (lambda label, name: remembered.append((label, name)))
    fleet.card = lambda name, vm=None: {"name": name, "system": name, "user": getattr(vms.get(name), "user", None), "ips": []}
    vmlib.VM = connect
    check_api, vmlib.check_api = vmlib.check_api, (lambda: None)      # sin mirar la VirtualBox de verdad
    try:
        with clock() as c:
            run = LoopRun(doc, "es", start, TMP + "/out", onfail, False, {"latido": False, **(settings or {})})
            run.asked, run.started, run.learned, run.clock = [], started, remembered, c
            yield run
    finally:
        fleet.inventory, fleet.start, fleet.ram_ok, fleet.memory, fleet.remember, fleet.card, vmlib.VM = saved
        vmlib.check_api = check_api
        if run.heart:
            run.heart.stop()
