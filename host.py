"""La pantalla de ESTE ordenador: una ventana concreta, vista y manejada como si fuera una máquina virtual.

Hace falta para las prácticas con programas que no van dentro de una máquina (Cisco Packet Tracer). Como aquí lo
que se toca es el ordenador de verdad, las reglas son más estrictas que con una máquina virtual:

  · Solo ventanas de los programas permitidos (ALLOWED). Un guion no puede manejar tu terminal ni tu navegador.
  · Solo se toca esa ventana: los clics no salen de ella y las capturas son el trozo de pantalla que ocupa (si en
    ese momento el sistema pinta algo encima, como el aviso de un mensaje, sale también: conviene «No molestar»).
  · Antes de cada tecla y de cada clic se comprueba que esa ventana es la que está delante; si deja de estarlo a
    media frase, se para en vez de seguir escribiendo en otro sitio.
  · No pulsa combinaciones del sistema (Super, Alt+Tab, Alt+F4 y cualquier Alt+tecla de función).
  · Solo abre un programa: Packet Tracer, y solo si no hay ninguna ventana suya abierta y el alumno ha dado el permiso
    (`launch_pt`). Lanza únicamente su ejecutable (el que `pt_executable` encuentra), sin intérprete de órdenes y sin ningún
    argumento (ni del guion ni de la IA), desligado de la app, y no lo cierra al acabar. Ningún otro programa.
  · Mientras se comparte la pantalla, ninguna imagen sale hacia la IA (`ai.NO_IMAGES`): ni de esta ventana ni de otra.
  · Si la pantalla está ampliada (escala distinta del 100 %) y las posiciones no cuadran, no se toca nada.

Funciona en el escritorio GNOME (el de Ubuntu) por su vía oficial de «compartir pantalla y control remoto»: no hay
que instalar nada y, mientras está en marcha, GNOME lo indica en la barra de arriba.
"""
import io
import os
import re
import shutil
import subprocess
import threading
import time

import ai
import core
from vm import VMError

ALLOWED = ("packettracer",)      # clase de ventana de los programas permitidos, en minúsculas y sin número de versión
# Dónde está Packet Tracer en este ordenador si no sale en el PATH (la ruta del lanzador de siempre y la de la AppImage)
PT_PATHS = ("/usr/local/bin/packettracer", "/opt/pt/packettracer", "/opt/pt/packettracer.AppImage", "/opt/pt/bin/PacketTracer")
GONE = ("Se ha dejado de compartir la pantalla de este ordenador (se ha parado desde la barra de arriba, o la pantalla "
        "se ha bloqueado).")
BUTTON = {1: 0x110, 2: 0x111, 4: 0x112}      # izquierdo, derecho, central (códigos de Linux)
KEYSYM = {"return": 0xff0d, "enter": 0xff0d, "tab": 0xff09, "escape": 0xff1b, "esc": 0xff1b, "space": 0x20, "espacio": 0x20,
          "backspace": 0xff08, "delete": 0xffff, "supr": 0xffff, "insert": 0xff63, "up": 0xff52, "down": 0xff54,
          "left": 0xff51, "right": 0xff53, "home": 0xff50, "end": 0xff57, "prior": 0xff55, "page_up": 0xff55,
          "pageup": 0xff55, "repag": 0xff55, "next": 0xff56, "page_down": 0xff56, "pagedown": 0xff56, "avpag": 0xff56,
          "ctrl": 0xffe3, "control": 0xffe3, "shift": 0xffe1, "alt": 0xffe9, "altgr": 0xfe03,
          **{f"f{n}": 0xffbd + n for n in range(1, 13)}}
SYSTEM_KEYS = {"super", "win", "windows", "meta", "menu", "print"}

class Unavailable(VMError):
    """En este ordenador no se puede manejar la pantalla (no es GNOME, o falta una pieza del sistema)."""


_lock = threading.Lock()
_session = None


def _run(*args):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def wm_class(wid):
    """La clase de una ventana (el nombre del programa que la ha abierto), en minúsculas. "" si ya no existe."""
    found = re.findall(r'"((?:[^"\\]|\\.)*)"', _run("xprop", "-id", hex(wid), "WM_CLASS"))
    return found[-1].casefold() if found else ""


def allowed(wid):
    """True si esa ventana es de un programa permitido. Se compara la clase entera, no un trozo: una ventana de otro
    programa que lleve «packettracer» en alguna parte de su nombre no vale."""
    return re.sub(r"[\d._ -]+$", "", wm_class(wid)) in ALLOWED


def windows(only=None):
    """Las ventanas abiertas de los programas permitidos: [{"id", "title"}]. Con `only`, solo las que se llaman así (mira
    la clase de menos ventanas: es lo que hay que hacer cuando se pregunta muchas veces seguidas)."""
    found = []
    for line in _run("wmctrl", "-l").splitlines():
        p = line.split(None, 3)      # identificador, escritorio, equipo, título
        try:
            wid = int(p[0], 16)
        except (ValueError, IndexError):
            continue
        title = p[3].strip() if len(p) > 3 else ""
        if (only is None or matches(only, [{"title": title}])) and allowed(wid):
            found.append({"id": wid, "title": title})
    return found


def pt_executable():
    """La ruta del ejecutable de Packet Tracer en este ordenador, o None si no se encuentra. Primero lo que dé el PATH y
    luego las rutas conocidas (`PT_PATHS`); solo vale un archivo que se pueda ejecutar."""
    found = shutil.which("packettracer")
    for path in ((found,) if found else ()) + PT_PATHS:
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def can_launch():
    """True si se puede lanzar Packet Tracer con sentido: hay una herramienta con la que ver sus ventanas (`wmctrl`). Sin
    ella `windows()` siempre sale vacía y se abriría Packet Tracer aunque ya estuviera abierto."""
    return bool(shutil.which("wmctrl"))


_POPEN = subprocess.Popen      # la de verdad, para saber en las pruebas si alguien la ha cambiado por un doble


def launch_pt():
    """Abre Packet Tracer. Es lo único que esta app abre en este ordenador, y por eso es tan estrecho: se lanza SOLO el
    ejecutable que encuentra `pt_executable`, sin intérprete de órdenes, SIN argumentos (nada que venga de un guion ni de
    la IA puede llegar a la orden), en su propia sesión para que no dependa de esta app, y sin ligar su entrada ni su salida.
    No se cierra después. VMError, con un texto llano para el alumno, si no se encuentra o no arranca."""
    path = pt_executable()
    if not path:
        raise VMError("Packet Tracer no está instalado en este ordenador (o no lo encuentro).")
    if os.environ.get("SCRIPTS_ASIX_PRUEBAS") and subprocess.Popen is _POPEN:
        # (pasó de verdad: unas pruebas abrieron dos Packet Tracer en el ordenador del dueño) bajo las pruebas solo se
        # llega a lanzar si `subprocess.Popen` es un doble; la de verdad, nunca, la llame quien la llame
        raise AssertionError("una prueba ha intentado abrir el Packet Tracer de verdad de este ordenador")
    try:
        subprocess.Popen([path], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    except OSError as e:
        raise VMError("No he podido abrir Packet Tracer en este ordenador.") from e


def matches(title, wins):
    """Las ventanas con ese título. Vale el título entero (sin mirar mayúsculas) o su principio seguido de un separador:
    «Cisco Packet Tracer» sirve para «Cisco Packet Tracer - red.pkt», pero «R1» no sirve para «R10»."""
    q = title.strip().casefold()
    if not q:
        return list(wins)
    for test in (lambda t: t == q, lambda t: t.startswith(q) and not t[len(q):len(q) + 1].isalnum()):
        hits = [w for w in wins if test(w["title"].casefold())]
        if hits:
            return hits
    return []


def pick(title, wins):
    """La ventana con ese título (ver `matches`). None si no hay ninguna o si hay más de una: no se adivina a qué
    aparato se le va a escribir."""
    hits = matches(title, wins)
    return hits[0] if len(hits) == 1 or (hits and not title.strip()) else None


def title_of(wid):
    """El título que tiene ahora esa ventana, o None si ya no está en la lista de ventanas."""
    for line in _run("wmctrl", "-l").splitlines():
        p = line.split(None, 3)
        try:
            if int(p[0], 16) == wid:
                return p[3].strip() if len(p) > 3 else ""
        except (ValueError, IndexError):
            continue
    return None


def keysym(ch):
    """El código de tecla (keysym) de un carácter."""
    cp = ord(ch)
    return cp if 0x20 <= cp <= 0xff else 0x01000000 | cp


def parse_combo(combo):
    """«ctrl+c» → ([modificadores], tecla) en keysyms. Las combinaciones del sistema no se permiten aquí."""
    parts = [p.strip() for p in combo.split("+") if p.strip()] or [combo]
    low = [p.lower() for p in parts]
    mods, key = low[:-1], low[-1]
    # con Alt solo se deja una letra o un número (los menús del programa): Alt+Tab, Alt+F1…F10, Alt+Espacio y
    # Alt+Escape son del escritorio (cambiar de ventana, vista de actividades, mover, cerrar…)
    if set(low) & SYSTEM_KEYS or ("alt" in mods and not (len(key) == 1 and key.isalnum())) \
            or ("alt" in mods and ("ctrl" in mods or "control" in mods)):
        raise VMError(f"En la pantalla de este ordenador no se pulsa «{combo}»: es una combinación del sistema.")
    syms = []
    for name, raw in zip(low, parts):
        if name in KEYSYM:
            syms.append(KEYSYM[name])
        elif len(raw) == 1:
            syms.append(keysym(raw))
        else:
            raise VMError(f"No conozco la tecla «{raw}».")
    return syms[:-1], syms[-1]


class Session:
    """La sesión de «compartir pantalla y control remoto» con GNOME. Hay una sola, compartida."""

    def __init__(self):
        self.rd = self.pipe = self.bus = None
        try:
            self._open()
        except BaseException:
            self.stop()      # que no quede una sesión a medias, con el indicador de GNOME encendido y sin dueño
            raise

    def _open(self):
        try:
            import gi
            gi.require_version("Gst", "1.0")
            from gi.repository import Gio, GLib, Gst
        except (ImportError, ValueError) as e:
            raise Unavailable(f"En este ordenador no puedo manejar la pantalla (falta una pieza del sistema: {e}).") from e
        self.GLib, self.Gst = GLib, Gst
        Gst.init(None)
        ctx = GLib.MainContext.new()
        ctx.push_thread_default()
        try:
            bus = self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)

            def proxy(name, path, iface):
                return Gio.DBusProxy.new_sync(bus, Gio.DBusProxyFlags.NONE, None, name, path, iface, None)
            rd, sc = "org.gnome.Mutter.RemoteDesktop", "org.gnome.Mutter.ScreenCast"
            path = proxy(rd, "/org/gnome/Mutter/RemoteDesktop", rd).call_sync("CreateSession", None, 0, 5000, None).unpack()[0]
            self.rd, self.path = proxy(rd, path, rd + ".Session"), path
            sid = self.rd.get_cached_property("SessionId").unpack()
            opts = GLib.Variant("(a{sv})", ({"remote-desktop-session-id": GLib.Variant("s", sid)},))
            sc_path = proxy(sc, "/org/gnome/Mutter/ScreenCast", sc).call_sync("CreateSession", opts, 0, 5000, None).unpack()[0]
            self.monitor = self._monitor(proxy)
            rec = GLib.Variant("(sa{sv})", (self.monitor["connector"], {"cursor-mode": GLib.Variant("u", 0)}))
            self.stream = proxy(sc, sc_path, sc + ".Session").call_sync("RecordMonitor", rec, 0, 5000, None).unpack()[0]
            node = []
            stream = proxy(sc, self.stream, sc + ".Stream")
            stream.connect("g-signal", lambda _p, _s, signal, params: node.append(params.unpack()[0])
                           if signal == "PipeWireStreamAdded" else None)
            self.rd.call_sync("Start", None, 0, 5000, None)
            end = time.time() + 8
            while not node and time.time() < end:
                ctx.iteration(False)
                time.sleep(0.02)
            if not node:
                raise Unavailable("El escritorio no me ha dado la imagen de la pantalla de este ordenador.")
        except GLib.Error as e:
            if "inhibited" in (e.message or "").lower():      # GNOME no deja compartir ahora (pantalla bloqueada, o lo acaban de cortar)
                raise Unavailable("El escritorio no deja compartir la pantalla ahora mismo (pasa con la pantalla "
                                  "bloqueada o justo después de cortar la compartición).") from e
            if any(w in (e.message or "").lower() for w in ("denied", "not allowed", "permission")):
                raise Unavailable("El escritorio no me deja ver ni manejar la pantalla de este ordenador. Si GNOME te "
                                  "pregunta si permites compartirla, acéptalo y vuelve a empezar.") from e
            raise Unavailable("En este ordenador no puedo manejar la pantalla: hace falta el escritorio GNOME "
                              f"(el de Ubuntu). Detalle: {e.message}") from e
        finally:
            ctx.pop_thread_default()
        self.pipe = Gst.parse_launch(f"pipewiresrc path={node[0]} always-copy=true ! video/x-raw ! "
                                     "appsink name=sink max-buffers=1 drop=true sync=false")
        self.sink = self.pipe.get_by_name("sink")
        self.pipe.set_state(Gst.State.PLAYING)

    def _monitor(self, proxy):
        """El monitor principal: su conector y dónde empieza dentro del escritorio."""
        dc = "org.gnome.Mutter.DisplayConfig"
        _serial, _monitors, logical, _props = proxy(dc, "/org/gnome/Mutter/DisplayConfig", dc).call_sync(
            "GetCurrentState", None, 0, 5000, None).unpack()
        for x, y, scale, _transform, primary, mons, _p in logical:
            if primary:
                return {"connector": mons[0][0], "x": x, "y": y, "scale": scale}
        x, y, scale, _t, _pr, mons, _p = logical[0]
        return {"connector": mons[0][0], "x": x, "y": y, "scale": scale}

    def alive(self):
        """Comprueba que GNOME sigue compartiendo la pantalla: el alumno puede cortarlo cuando quiera desde la barra de
        arriba, y entonces hay que parar y volver a pedirle permiso (no seguir con la última imagen que quedó)."""
        try:
            self.bus.call_sync("org.gnome.Mutter.RemoteDesktop", self.path, "org.freedesktop.DBus.Properties", "Get",
                               self.GLib.Variant("(ss)", ("org.gnome.Mutter.RemoteDesktop.Session", "SessionId")),
                               None, 0, 2000, None)
        except self.GLib.Error as e:
            raise Unavailable(GONE) from e

    def frame(self):
        """La pantalla entera como imagen (PIL). Solo se usa para recortar de ella la ventana permitida."""
        from PIL import Image
        self.alive()
        sample, end = None, time.time() + 5
        while sample is None and time.time() < end:
            sample = self.sink.get_property("last-sample")
            if sample is None:
                time.sleep(0.05)
        if sample is None:
            raise Unavailable("El escritorio no está dando la imagen de la pantalla de este ordenador (pasa si la "
                              "pantalla está bloqueada o apagada, o si la tarjeta gráfica se ha quedado colgada: "
                              "entonces hay que reiniciar el ordenador).")
        s = sample.get_caps().get_structure(0)
        w, h, fmt = s.get_value("width"), s.get_value("height"), s.get_value("format")
        buf = sample.get_buffer()
        ok, info = buf.map(self.Gst.MapFlags.READ)
        if not ok:
            raise VMError("No puedo leer la imagen de la pantalla de este ordenador.")
        try:
            data = bytes(info.data)
        finally:
            buf.unmap(info)
        modes = {"BGRx": ("RGB", "BGRX"), "RGBx": ("RGB", "RGBX"), "BGRA": ("RGBA", "BGRA"), "RGBA": ("RGBA", "RGBA"),
                 "RGB": ("RGB", "RGB"), "BGR": ("RGB", "BGR")}
        if fmt not in modes:
            raise VMError(f"Formato de imagen de pantalla que no conozco: {fmt}")
        mode, raw = modes[fmt]
        return Image.frombuffer(mode, (w, h), data, "raw", raw, len(data) // h, 1).convert("RGB")

    def call(self, method, sig, *args):
        try:
            self.rd.call_sync(method, self.GLib.Variant(sig, args), 0, 3000, None)
        except self.GLib.Error as e:
            self.alive()      # si es que GNOME ha cortado la sesión, se dice eso
            raise VMError(f"El escritorio no ha aceptado la acción ({e.message}).") from e

    def stop(self):
        for close in (lambda: self.pipe.set_state(self.Gst.State.NULL),
                      lambda: self.rd.call_sync("Stop", None, 0, 3000, None)):
            try:
                close()
            except Exception:  # noqa: BLE001  (puede estar a medio abrir, o cerrada ya por GNOME)
                pass


def session():
    global _session
    with _lock:
        if _session is None:
            ai.NO_IMAGES.set()      # desde que se comparte la pantalla de este ordenador, ninguna imagen va a la IA
            try:
                _session = Session()
            except BaseException:
                ai.NO_IMAGES.clear()
                raise
        return _session


def stop():
    """Cierra la sesión con el escritorio (y GNOME quita su indicador)."""
    global _session
    with _lock:
        if _session is not None:
            _session.stop()
            _session = None
        ai.NO_IMAGES.clear()


class Window:
    """Una ventana de este ordenador con la misma cara que una máquina (vm.VM): captura, ratón y teclado."""

    windows, layout, host = False, "es", True
    kind = "cisco"      # lo que hay dentro: una consola Cisco ("cisco") o el Command Prompt de un PC ("windows")

    s = property(lambda self: session())      # la sesión con el escritorio es una sola, compartida por todas las ventanas

    def __init__(self, title):
        self.title, self.name, self.wid, self.last = title, f"este ordenador · {title}", None, None
        self.find()
        self.same_pixels()
        self.fit()

    def same_pixels(self):
        """Con la pantalla ampliada, el sistema puede dar la posición de las ventanas en una medida y la imagen en
        otra: los recortes y los clics caerían en otro sitio. Si no cuadran, aquí no se toca nada."""
        scale = float(self.s.monitor.get("scale") or 1)
        if abs(scale - 1) < 0.01:
            return
        root = re.search(r"Width:\s+(\d+)\s+Height:\s+(\d+)", _run("xwininfo", "-root"))
        if not root or (int(root.group(1)), int(root.group(2))) != tuple(self.s.frame().size):
            raise Unavailable(f"La pantalla de este ordenador está ampliada al {round(scale * 100)} % y así no puedo saber "
                              "con seguridad dónde está cada cosa. Ponla al 100 % en Configuración → Pantallas.")

    def find(self):
        wins = windows(self.title)
        w = pick(self.title, wins)
        if not w:
            many = len(matches(self.title, wins))
            if many > 1:
                raise VMError(f"Hay {many} ventanas de Packet Tracer llamadas «{self.title}»: cierra las que sobren y sigo.")
            gone = [t for t in ("wmctrl", "xprop", "xwininfo") if not shutil.which(t)]
            raise VMError(f"No encuentro en este ordenador la ventana «{self.title}» de Packet Tracer."
                          + (f" Además faltan estas herramientas del sistema: {', '.join(gone)}." if gone else ""))
        self.wid = w["id"]

    def fit(self):
        """Deja la ventana entera dentro de la pantalla y con un tamaño que se pueda leer: lo que queda fuera no se
        puede ver ni tocar, y una ventana diminuta (como la de un aparato recién abierto) da capturas ilegibles.
        Devuelve True si ha tenido que moverla o agrandarla. Se repite cada vez que la ventana vuelve delante, porque
        Packet Tracer a veces la devuelve a su tamaño pequeño, y entonces lo último de la consola deja de verse."""
        if not getattr(self, "_screen", None):
            self._screen = self.s.frame().size
        sw, sh = self._screen
        x, y, w, h = self.rect()
        nw, nh = min(max(w, 940), sw - 20), min(max(h, 760), sh - 90)
        nx, ny = min(max(x, 10), sw - nw - 10), min(max(y, 60), sh - nh - 20)
        if (nx, ny, nw, nh) == (x, y, w, h):
            return False
        mon = self.s.monitor
        _run("wmctrl", "-i", "-r", hex(self.wid), "-b", "remove,maximized_vert,maximized_horz")
        _run("wmctrl", "-i", "-r", hex(self.wid), "-e", f"0,{nx + mon['x']},{ny + mon['y']},{nw},{nh}")
        time.sleep(0.8)
        return True

    def rect(self):
        """Dónde está la ventana en la pantalla: (x, y, ancho, alto)."""
        for attempt in range(3):
            out = _run("xwininfo", "-id", hex(self.wid))
            got = {k: int(v) for k, v in re.findall(r"(Absolute upper-left X|Absolute upper-left Y|Width|Height):\s+(-?\d+)", out)}
            if len(got) == 4 and "IsViewable" in out:
                mon = self.s.monitor
                return (got["Absolute upper-left X"] - mon["x"], got["Absolute upper-left Y"] - mon["y"], got["Width"], got["Height"])
            if attempt == 0:
                self.find()      # puede que la hayan cerrado y vuelto a abrir
            elif attempt == 1 and allowed(self.wid):
                _run("wmctrl", "-i", "-a", hex(self.wid))      # minimizada: se trae (solo esta ventana, que es de Packet Tracer)
                time.sleep(0.6)
        raise VMError(f"La ventana «{self.title}» no está a la vista (¿minimizada?).")

    def front(self):
        """Comprueba que la ventana es la que está delante; si no, la trae. Nunca se actúa sobre otra ventana."""
        now = title_of(self.wid)
        if now is None or not allowed(self.wid) or not matches(self.title, [{"title": now}]):
            self.find()      # se ha cerrado (y su número es de otro programa) o ya no se llama así: se busca otra vez
        for attempt in range(4):
            if self.active():
                if self.fit() and not self.active():      # (al agrandarla no debe perder el sitio)
                    continue
                return
            if attempt < 3:
                _run("wmctrl", "-i", "-a", hex(self.wid))
                time.sleep(0.4)
        raise VMError(f"No consigo poner delante la ventana «{self.title}»: déjala a la vista y sin nada encima.")

    def size(self):
        return self.rect()[2:]

    def active(self):
        m = re.search(r"window id # (0x[0-9a-fA-F]+)", _run("xprop", "-root", "_NET_ACTIVE_WINDOW"))
        return bool(m) and int(m.group(1), 16) == self.wid

    def screenshot(self):
        """PNG del trozo de pantalla que ocupa la ventana. Antes la pone delante, así que otra ventana normal no la
        tapa; lo que el sistema pinte encima en ese instante (el aviso de un mensaje) sí saldría."""
        self.front()
        time.sleep(0.05)
        x, y, w, h = self.rect()
        img = self.s.frame().crop((x, y, x + w, y + h))
        buf = io.BytesIO()
        img.save(buf, "PNG", compress_level=1)
        self.last = buf.getvalue()
        return self.last

    def peek(self):
        """La ventana tal como está, sin traerla delante (para enseñarla mientras se espera al alumno). Si ahora mismo
        no es la que está delante, se devuelve la última imagen buena: nunca se recorta lo que tenga encima."""
        if self.last is None or self.active():
            return self.screenshot() if self.active() else (self.last or b"")
        return self.last

    def _point(self, x, y):
        wx, wy, w, h = self.rect()
        return float(wx + min(max(int(x), 1), w - 2)), float(wy + min(max(int(y), 1), h - 2))

    def move(self, x, y, buttons=0):
        self.s.call("NotifyPointerMotionAbsolute", "(sdd)", self.s.stream, *self._point(x, y))

    def lost(self):
        """El foco se ha ido a otra ventana: se para (repetir no arregla nada) y se dice por qué."""
        return core.NoRetry(f"La ventana «{self.title}» ha dejado de estar delante mientras trabajaba en ella y he parado. "
                            "No toques el ratón ni el teclado mientras la app la maneja.")

    def click(self, x, y, button=1, double=False):
        self.front()
        self.move(x, y)
        time.sleep(0.25)
        if not self.active():
            raise self.lost()
        for _ in range(2 if double else 1):
            self.s.call("NotifyPointerButton", "(ib)", BUTTON.get(button, 0x110), True)
            time.sleep(0.06)
            self.s.call("NotifyPointerButton", "(ib)", BUTTON.get(button, 0x110), False)
            time.sleep(0.09)

    def scroll(self, x, y, notches):
        self.front()
        self.move(x, y)
        time.sleep(0.15)
        for _ in range(abs(int(notches))):
            self.s.call("NotifyPointerAxisDiscrete", "(ui)", 0, 1 if notches > 0 else -1)
            time.sleep(0.08)

    def _tap(self, sym, pause=0.012):
        self.s.call("NotifyKeyboardKeysym", "(ub)", sym, True)
        time.sleep(pause)
        self.s.call("NotifyKeyboardKeysym", "(ub)", sym, False)
        time.sleep(pause)

    def caps_on(self):
        """True si el Bloq Mayús del teclado de este ordenador está encendido."""
        return bool(re.search(r"Caps Lock:\s+on", _run("xset", "q")))

    def type(self, text, slow=False):
        """Escribe el texto. Devuelve los caracteres que no ha podido escribir. Si el Bloq Mayús del ordenador está
        encendido no se toca: se compensa (las letras se mandan al revés y salen bien)."""
        self.front()
        missing, caps = [], self.caps_on()
        for n, ch in enumerate(text):
            if ch in "\r\n\t" or ord(ch) < 0x20:
                missing.append(ch)
                continue
            if n and not self.active():      # antes de cada tecla: si otra ventana se ha puesto delante, no se sigue
                raise self.lost()
            if n % 12 == 11:
                caps = self.caps_on()
            self._tap(keysym(ch.swapcase() if caps and ch.isalpha() else ch), 0.04 if slow else 0.012)
        return missing

    def key(self, combo):
        if combo.strip().lower() in ("capslock", "bloqmayus"):
            return      # el Bloq Mayús de este ordenador es del alumno: no se toca (al escribir ya se compensa)
        mods, key = parse_combo(combo)
        self.front()
        for m in mods:
            self.s.call("NotifyKeyboardKeysym", "(ub)", m, True)
            time.sleep(0.03)
        self._tap(key, 0.04)
        for m in reversed(mods):
            self.s.call("NotifyKeyboardKeysym", "(ub)", m, False)
            time.sleep(0.03)

    def enter(self):
        self.front()
        self._tap(KEYSYM["return"], 0.03)

    def backspace(self, n):
        self.front()
        for k in range(n):
            if k % 6 == 5 and not self.active():
                raise self.lost()
            self._tap(KEYSYM["backspace"], 0.006)

    release_keys = lambda self: None  # noqa: E731  (aquí las teclas se pulsan y se sueltan siempre a pares)

    wake = lambda self: None  # noqa: E731  (la pantalla de este ordenador no se «despierta» desde aquí)
    os_kind = lambda self: self.kind  # noqa: E731
    ready = lambda self: []  # noqa: E731

    def close(self):
        """Soltar una ventana no corta la sesión con el escritorio: es de todas, y la cierra el motor al acabar."""
