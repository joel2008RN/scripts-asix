"""Control directo de una máquina de VirtualBox: pantalla, teclado y ratón.

No usa el escritorio del portátil (ni xdotool ni capturas de ventana), así que
funciona igual en Wayland y en X11, y aunque la ventana de la VM esté tapada.
Todos los métodos se llaman desde un mismo hilo.
"""
import io
import re
import subprocess
import time
import unicodedata

# ---------------------------------------------------------------- teclado (scancodes, set 1)

SHIFT, CTRL, ALT, ALTGR, SUPER = [0x2A], [0x1D], [0x38], [0xE0, 0x38], [0xE0, 0x5B]

KEYS = {
    "return": [0x1C], "enter": [0x1C], "tab": [0x0F], "escape": [0x01], "esc": [0x01], "space": [0x39],
    "backspace": [0x0E], "delete": [0xE0, 0x53], "insert": [0xE0, 0x52], "up": [0xE0, 0x48], "down": [0xE0, 0x50],
    "left": [0xE0, 0x4B], "right": [0xE0, 0x4D], "home": [0xE0, 0x47], "end": [0xE0, 0x4F],
    "prior": [0xE0, 0x49], "page_up": [0xE0, 0x49], "next": [0xE0, 0x51], "page_down": [0xE0, 0x51],
    "pageup": [0xE0, 0x49], "pagedown": [0xE0, 0x51], "repag": [0xE0, 0x49], "avpag": [0xE0, 0x51], "supr": [0xE0, 0x53],
    "menu": [0xE0, 0x5D], "print": [0xE0, 0x37],
    "ctrl": CTRL, "control": CTRL, "shift": SHIFT, "alt": ALT, "altgr": ALTGR,
    "super": SUPER, "win": SUPER, "windows": SUPER, "meta": SUPER,
    "f11": [0x57], "f12": [0x58],
}
KEYS.update({f"f{i}": [0x3A + i] for i in range(1, 11)})
LETTERS = dict(zip("qwertyuiop", range(0x10, 0x1A)))
LETTERS.update(zip("asdfghjkl", range(0x1E, 0x27)))
LETTERS.update(zip("zxcvbnm", range(0x2C, 0x33)))
DIGITS = dict(zip("1234567890", range(0x02, 0x0C)))
KEYS.update({k: [v] for k, v in {**LETTERS, **DIGITS}.items()})


def _layout_es():
    """carácter → (scancode, shift, altgr, tecla muerta)"""
    m = {}
    for c, s in LETTERS.items():
        m[c] = (s, 0, 0, 0); m[c.upper()] = (s, 1, 0, 0)
    for c, s in DIGITS.items():
        m[c] = (s, 0, 0, 0)
    for c, s in zip('!"·$%&/()=', range(0x02, 0x0C)):
        m[c] = (s, 1, 0, 0)
    m.update({"|": (0x02, 0, 1, 0), "@": (0x03, 0, 1, 0), "#": (0x04, 0, 1, 0), "~": (0x05, 0, 1, 0),
              "€": (0x12, 0, 1, 0), "¬": (0x07, 0, 1, 0),
              "'": (0x0C, 0, 0, 0), "?": (0x0C, 1, 0, 0), "¡": (0x0D, 0, 0, 0), "¿": (0x0D, 1, 0, 0),
              "º": (0x29, 0, 0, 0), "ª": (0x29, 1, 0, 0), "\\": (0x29, 0, 1, 0),
              "`": (0x1A, 0, 0, 1), "^": (0x1A, 1, 0, 1), "[": (0x1A, 0, 1, 0),
              "+": (0x1B, 0, 0, 0), "*": (0x1B, 1, 0, 0), "]": (0x1B, 0, 1, 0),
              "ñ": (0x27, 0, 0, 0), "Ñ": (0x27, 1, 0, 0),
              "´": (0x28, 0, 0, 1), "¨": (0x28, 1, 0, 1), "{": (0x28, 0, 1, 0),
              "ç": (0x2B, 0, 0, 0), "Ç": (0x2B, 1, 0, 0), "}": (0x2B, 0, 1, 0),
              "<": (0x56, 0, 0, 0), ">": (0x56, 1, 0, 0),
              ",": (0x33, 0, 0, 0), ";": (0x33, 1, 0, 0), ".": (0x34, 0, 0, 0), ":": (0x34, 1, 0, 0),
              "-": (0x35, 0, 0, 0), "_": (0x35, 1, 0, 0), " ": (0x39, 0, 0, 0)})
    return m


def _layout_us():
    m = {}
    for c, s in LETTERS.items():
        m[c] = (s, 0, 0, 0); m[c.upper()] = (s, 1, 0, 0)
    for c, s in DIGITS.items():
        m[c] = (s, 0, 0, 0)
    for c, s in zip("!@#$%^&*()", range(0x02, 0x0C)):
        m[c] = (s, 1, 0, 0)
    for plain, shifted, s in (("-", "_", 0x0C), ("=", "+", 0x0D), ("[", "{", 0x1A), ("]", "}", 0x1B), (";", ":", 0x27),
                              ("'", '"', 0x28), ("`", "~", 0x29), ("\\", "|", 0x2B), (",", "<", 0x33),
                              (".", ">", 0x34), ("/", "?", 0x35)):
        m[plain] = (s, 0, 0, 0); m[shifted] = (s, 1, 0, 0)
    m[" "] = (0x39, 0, 0, 0)
    return m


LAYOUTS = {"es": _layout_es(), "us": _layout_us()}
# letras con acento en teclado español: tecla muerta + vocal
DEAD_ES = {"´": "áéíóúÁÉÍÓÚ", "`": "àèìòùÀÈÌÒÙ", "¨": "äëïöüÄËÏÖÜ", "^": "âêîôûÂÊÎÔÛ"}
PLAIN = "aeiouAEIOU"


def release(codes):
    return codes[:-1] + [codes[-1] | 0x80]


class VMError(Exception):
    pass


def running_vms():
    out = subprocess.run(["VBoxManage", "list", "runningvms"], capture_output=True, text=True).stdout
    return re.findall(r'^"(.+)" \{', out, re.M)


_mgr = None


def manager():
    """Una sola conexión con VirtualBox para todo el programa.

    No se crea una por máquina: cuando Python desecha una, deja inservible la conexión para las siguientes."""
    global _mgr
    if _mgr is None:
        from vboxapi import VirtualBoxManager
        _mgr = VirtualBoxManager(None, None)
    return _mgr


class VM:
    def __init__(self, name, layout="es"):
        self.name, self.layout = name, layout
        self.mgr = manager()
        try:
            self.mgr.initPerThread()      # cada práctica va en su propio hilo
        except Exception:  # noqa: BLE001
            pass
        try:
            machine = self.mgr.getVirtualBox().findMachine(name)
            self.session = self.mgr.getSessionObject()
            machine.lockMachine(self.session, self.mgr.constants.LockType_Shared)
            self.console = self.session.console
            self.os_type = str(machine.OSTypeId or "")
            self.windows = "windows" in str(machine.OSTypeId).lower()
        except Exception as e:  # noqa: BLE001
            raise VMError(f"No puedo conectar con la máquina «{name}». ¿Está encendida? ({e})")
        if self.console is None:
            raise VMError(f"La máquina «{name}» no está encendida.")

    def os_kind(self):
        return "windows" if "windows" in getattr(self, "os_type", "").lower() else "linux"

    def scroll(self, x, y, notches):
        """Rueda del ratón sobre un punto: positivo baja, negativo sube."""
        self.move(x, y)
        time.sleep(0.15)
        step = 1 if notches > 0 else -1      # medido en Ubuntu y en Windows: positivo baja
        for _ in range(abs(int(notches))):
            self.console.mouse.putMouseEventAbsolute(int(x) + 1, int(y) + 1, step, 0, 0)
            time.sleep(0.08)

    def ready(self):
        """Deja la VM lista para recibir órdenes: la reanuda si está en pausa y quita el bloqueo de mayúsculas."""
        notes = []
        try:
            if self.console.state == self.mgr.constants.MachineState_Paused:
                self.console.resume()
                time.sleep(1)
                notes.append("La VM estaba en pausa: la he reanudado.")
        except Exception:  # noqa: BLE001
            pass
        try:
            if self.mgr.constants.KeyboardLED_CapsLock in list(self.mgr.getArray(self.console.keyboard, 'keyboardLEDs')):
                self._send([0x3A, 0xBA])
                time.sleep(0.2)
                notes.append("La VM tenía el bloqueo de mayúsculas puesto: lo he quitado.")
        except Exception:  # noqa: BLE001
            pass
        return notes

    def wake(self):
        """Pulsa una tecla que no escribe nada, para despertar una pantalla apagada."""
        self._send(SHIFT + release(SHIFT))

    def close(self):
        try:
            self.session.unlockMachine()
        except Exception:  # noqa: BLE001
            pass

    # ---- pantalla
    def size(self):
        r = self.console.display.getScreenResolution(0)
        return int(r[0]), int(r[1])

    def screenshot(self):
        """PNG de la pantalla de la VM, tal como la ve ella."""
        w, h = self.size()
        if not w or not h:
            raise VMError("La máquina todavía no tiene pantalla.")
        for attempt in range(4):
            try:
                return bytes(self.console.display.takeScreenShotToArray(0, w, h, self.mgr.constants.BitmapFormat_PNG))
            except Exception:  # noqa: BLE001
                # Windows apaga la pantalla al rato de no usarse y entonces no se puede fotografiar: se la despierta
                if attempt == 3:
                    raise VMError("No puedo ver la pantalla de la máquina: está apagada o suspendida. "
                                  "Haz clic dentro de la VM para despertarla.")
                try:
                    self.wake()
                    if attempt:
                        self.console.mouse.putMouseEventAbsolute(w - 3, h // 2 + attempt, 0, 0, 0)
                except Exception:  # noqa: BLE001
                    pass
                time.sleep(2)

    # ---- ratón
    def move(self, x, y, buttons=0):
        self.console.mouse.putMouseEventAbsolute(int(x) + 1, int(y) + 1, 0, 0, buttons)

    def click(self, x, y, button=1, double=False):
        if not self.console.mouse.absoluteSupported:
            raise VMError("Esta máquina no acepta ratón absoluto. En VirtualBox: Configuración → Sistema → "
                          "Dispositivo apuntador → «Tableta USB».")
        self.move(x, y); time.sleep(0.25)
        for _ in range(2 if double else 1):
            self.move(x, y, button); time.sleep(0.06)
            self.move(x, y, 0); time.sleep(0.09)

    # ---- teclado
    def _send(self, codes):
        self.console.keyboard.putScancodes(codes)

    def _stroke(self, scan, shift=0, altgr=0):
        mods = (SHIFT if shift else []), (ALTGR if altgr else [])
        seq = mods[0] + mods[1] + [scan, scan | 0x80]
        if altgr:
            seq += release(ALTGR)
        if shift:
            seq += release(SHIFT)
        self._send(seq)
        time.sleep(getattr(self, "pause", 0.03))

    def type(self, text, slow=False):
        """Escribe el texto. Devuelve los caracteres que este teclado no sabe escribir."""
        table, missing = LAYOUTS[self.layout], []
        self.pause = 0.09 if slow else 0.03
        for ch in text:
            if ch in table:
                scan, shift, altgr, dead = table[ch]
                self._stroke(scan, shift, altgr)
                if dead or (ch == "~" and self.windows and self.layout == "es"):
                    self._stroke(0x39)  # tecla muerta + espacio = el símbolo solo
                continue
            done = False
            if self.layout == "es":
                for dead_key, chars in DEAD_ES.items():
                    if ch in chars:
                        scan, shift, altgr, _ = table[dead_key]
                        self._stroke(scan, shift, altgr)
                        self._stroke(*table[PLAIN[chars.index(ch)]][:2])
                        done = True
            if not done:
                missing.append(ch)
        return missing

    def key(self, combo):
        """Pulsa una tecla o combinación con formato «ctrl+alt+t», «Return», «super»."""
        parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
        codes = []
        for p in parts:
            if p not in KEYS:
                raise VMError(f"No conozco la tecla «{p}».")
            codes.append(KEYS[p])
        seq = [c for k in codes for c in k]
        for k in reversed(codes):
            seq += release(k)
        self._send(seq)

    def enter(self):
        self._send([0x1C, 0x9C])


# ---------------------------------------------------------------- leer el texto de la pantalla

_ocr = None


def norm(s):
    s = unicodedata.normalize("NFD", s.lower())
    return re.sub(r"\s+", " ", "".join(c for c in s if unicodedata.category(c) != "Mn")).strip()


def gray(png, size=None):
    """La imagen en grises como matriz de números, opcionalmente reducida."""
    import numpy as np
    from PIL import Image
    img = Image.open(io.BytesIO(png)).convert("L")
    if size:
        img = img.resize(size)
    return np.asarray(img, dtype="int16")


def is_blank(png):
    """Pantalla apagada o de un solo color."""
    return float(gray(png, (160, 100)).std()) < 2.5


def same_screen(a, b):
    """Dos pantallas iguales salvo detalles mínimos (el cursor que parpadea, el reloj)."""
    ga, gb = gray(a), gray(b)
    if ga.shape != gb.shape:
        return False
    return int((abs(ga - gb) > 30).sum()) < 60


def quiet_spot(png):
    """Un sitio tranquilo donde dejar el ratón: la zona más lisa de la parte central de la pantalla (fondo vacío),
    donde no hay nada que saque un cartelito por tener el ratón encima. Lejos de los bordes y las esquinas."""
    g = gray(png)
    h, w = g.shape
    r = max(16, w // 64)
    best, where = None, (w * 0.5, h * 0.62)
    for fy in (0.62, 0.5, 0.7, 0.4, 0.3):
        for fx in (0.5, 0.6, 0.4, 0.7, 0.3, 0.8, 0.2):
            x, y = int(w * fx), int(h * fy)
            rough = float(g[y - r:y + r, x - r:x + r].std())
            if best is None or rough < best - 1:      # a igualdad, el primero: el más cerca del centro
                best, where = rough, (x, y)
    return where


def changed_share(a, b):
    """Qué parte de la pantalla es distinta entre dos capturas, de 0 a 1 (1 si no tienen el mismo tamaño)."""
    ga, gb = gray(a), gray(b)
    if ga.shape != gb.shape:
        return 1.0
    return float((abs(ga - gb) > 30).mean())


def read_screen(png, scale=None):
    """Lista de textos que se ven: [{text, x, y, w, h}] en píxeles de la pantalla de la VM."""
    global _ocr
    import numpy as np
    from PIL import Image
    if _ocr is None:
        from rapidocr_onnxruntime import RapidOCR
        _ocr = RapidOCR()
    img = Image.open(io.BytesIO(png)).convert("RGB")
    scale = scale or (2 if img.width < 3000 else 1)   # las letras pequeñas se leen mejor ampliadas
    if scale > 1:
        img = img.resize((int(img.width * scale), int(img.height * scale)), Image.LANCZOS)
    result, _ = _ocr(np.array(img))
    items = []
    for box, text, _score in result or []:
        xs, ys = [p[0] for p in box], [p[1] for p in box]
        items.append({"text": text, "x": min(xs) / scale, "y": min(ys) / scale,
                      "w": (max(xs) - min(xs)) / scale, "h": (max(ys) - min(ys)) / scale})
    return items


def find_text(items, query, nth=1):
    """Punto (x, y) del texto buscado, o None. Admite alternativas separadas por «|»."""
    span = find_span(items, query, nth)
    return (span[0], span[1]) if span else None


def find_span(items, query, nth=1):
    """(x centro, y centro, x izquierda, x derecha, alto) del texto buscado, o None."""
    for option in query.split("|"):
        span = _find_one(items, option, nth)
        if span:
            return span
    return None


def _find_one(items, query, nth, every=False):
    q = norm(query)
    if not q:
        return None
    hits = []
    for it in items:
        t = norm(it["text"])
        if t == q:
            hits.append((0, it["y"], it["x"], it["x"] + it["w"] / 2, it["y"] + it["h"] / 2, it["x"], it["x"] + it["w"], it["h"]))
        elif q in t:
            # el texto buscado es un trozo de una línea más larga: se calcula su posición dentro
            pos = (t.index(q) + len(q) / 2) / max(len(t), 1)
            rank = 1 if re.search(r"(^|\W)" + re.escape(q) + r"($|\W)", t) else 2
            a, n = t.index(q) / max(len(t), 1), len(q) / max(len(t), 1)
            hits.append((rank, it["y"], it["x"], it["x"] + it["w"] * pos, it["y"] + it["h"] / 2,
                         it["x"] + it["w"] * a, it["x"] + it["w"] * (a + n), it["h"]))
    if not hits:
        # el lector a veces confunde alguna letra: se acepta un texto casi igual
        import difflib
        for it in items:
            t = norm(it["text"])
            if len(q) >= 5 and abs(len(t) - len(q)) <= 2 and difflib.SequenceMatcher(None, q, t).ratio() >= 0.8:
                hits.append((3, it["y"], it["x"], it["x"] + it["w"] / 2, it["y"] + it["h"] / 2, it["x"], it["x"] + it["w"], it["h"]))
    if not hits and len(q) >= 8:
        # letra pequeña mal leída: se busca un trozo de renglón que se parezca mucho al texto
        import difflib
        for it in items:
            t = norm(it["text"])
            if len(t) < len(q) - 2:
                continue
            best_r, best_i = 0, 0
            for i in range(0, max(1, len(t) - len(q) + 1)):
                r = difflib.SequenceMatcher(None, q, t[i:i + len(q)], autojunk=False).ratio()
                if r > best_r:
                    best_r, best_i = r, i
            if best_r >= 0.8:
                a, n = best_i / max(len(t), 1), len(q) / max(len(t), 1)
                hits.append((4, it["y"], it["x"], it["x"] + it["w"] * (a + n / 2), it["y"] + it["h"] / 2,
                             it["x"] + it["w"] * a, it["x"] + it["w"] * min(1, a + n), it["h"]))
    if not hits:
        return None
    if every:
        return [h[3:8] for h in sorted(hits)]
    best = min(h[0] for h in hits)
    hits = sorted(h for h in hits if h[0] == best)
    if nth > len(hits):
        return None
    return hits[nth - 1][3:8]


def find_all(items, query):
    """Todas las apariciones del texto, de la más exacta a la menos: [(cx, cy, izquierda, derecha, alto)]."""
    out = []
    for option in query.split("|"):
        out += _find_one(items, option, 1, every=True) or []
    return out


def count_text(items, query):
    """Cuántas veces sale el texto en pantalla (para avisar si hay más de una)."""
    n = 0
    for option in query.split("|"):
        q = norm(option)
        n = max(n, sum(1 for it in items if q and q in norm(it["text"])))
    return n


PASSWORD_RE = re.compile(r"(\[sudo\]|password|contrasena|contrasenya|passphrase)")
ERROR_TEXTS = ("command not found", "orden no encontrada", "no se encontro la orden", "permission denied",
               "permiso denegado", "no such file or directory", "no existe el archivo o el directorio", "no existe el archivo o directorio", "no existeix el fitxer",
               "is not recognized as", "no se reconoce como", "commandnotfoundexception", "fullyqualifiederrorid", "unable to locate package",
               "no se ha podido localizar el paquete", "sorry, try again", "lo siento, pruebe otra vez",
               "authentication failure", "fallo de autenticacion", "syntax error", "error de sintaxis",
               "access is denied", "acceso denegado", "connection refused", "conexion rehusada",
               "name or service not known", "temporary failure in name resolution", "is not in the sudoers file",
               "no esta en el archivo sudoers")


def asks_password(items, height):
    """True si lo último escrito en pantalla es una petición de contraseña."""
    body = [it for it in items if it["y"] + it["h"] < height * 0.94]   # sin la barra de tareas
    for it in body:
        t = norm(it["text"])
        if not (PASSWORD_RE.search(t) and t.rstrip().endswith(":")):
            continue
        below = [o for o in body if o["y"] > it["y"] + it["h"] * 0.6
                 and o["x"] < it["x"] + max(it["w"], 300) and o["x"] + o["w"] > it["x"]]
        if not below:
            return True
    return False


def prompt_back(items, height):
    """True si la última línea de texto de la pantalla es un indicador de terminal esperando (… $, … #, C:\\…>)."""
    body = [it for it in items if it["y"] + it["h"] < height * 0.94 and it["text"].strip()]
    if not body:
        return False
    low = max(it["y"] for it in body)
    last = min((it for it in body if it["y"] >= low - 6), key=lambda it: it["x"])["text"].strip()
    if re.search(r"[$#>]\s*$", last):
        return True
    return ("@" in last and last[-1] in "sS5") or bool(re.match(r"^(PS )?[A-Za-z]:\\.*[>)]$", last))


def is_locked(items):
    """Pantalla de bloqueo o de inicio de sesión: casi sin texto y con un campo de contraseña."""
    texts = [norm(it["text"]).strip(" :") for it in items]
    if len(texts) <= 10 and any(t in ("contrasena", "password", "contrasenya", "pin", "nombre de usuario", "username",
                                      "nom d'usuari", "iniciar sesion", "sign in", "inicia la sessio") for t in texts):
        return True
    # la lista de usuarios de Ubuntu antes de elegir uno: aún no hay campo de contraseña, pero es el inicio de sesión
    if len(texts) <= 10 and any(re.search(r"no esta en la lista|not listed|no (sou|ets|es) a la llista", t) for t in texts):
        return True
    # inicio de sesión de Windows (puede listar muchos usuarios): un campo «Contraseña» suelto y ningún reloj a la vista
    import difflib
    clock = any(re.search(r"\b\d{1,2}:\d{2}\b", it["text"]) for it in items)
    shell = any(re.search(r"[\w.-]+@[\w.-]+:|^(PS )?[A-Za-z]:\\\\", it["text"].strip()) for it in items)   # hay una terminal abierta
    if not clock and not shell and len(texts) <= 45 and any(
            difflib.SequenceMatcher(None, t, w).ratio() >= 0.86 for t in texts for w in ("contrasena", "password", "contrasenya")):
        return True
    # la «cortina» de bloqueo: solo un reloj enorme (la primera tecla la quita y lo siguiente iría a la contraseña)
    for it in items:
        if re.fullmatch(r"\d{1,2}[:.]\d{2}", it["text"].strip()) and it["h"] >= 45 and len(items) <= 14:
            others = sorted(o["h"] for o in items if o is not it) or [0]
            if it["h"] >= others[len(others) // 2] * 1.8:
                return True
    return False


def error_counts(items):
    """Cuántas veces sale cada mensaje de error conocido."""
    text = " \n ".join(norm(it["text"]) for it in items)
    return {e: text.count(e) for e in ERROR_TEXTS if e in text}


def shows_command(items, cmd):
    """True si la comanda (o casi) se ve escrita en la pantalla."""
    import difflib
    q = re.sub(r"\s+", "", norm(cmd))[:28]
    if len(q) < 5:
        return True
    for it in items:
        t = re.sub(r"\s+", "", norm(it["text"]))
        m = difflib.SequenceMatcher(None, q, t, autojunk=False).find_longest_match(0, len(q), 0, len(t))
        if m.size >= max(4, int(len(q) * 0.6)):
            return True
    return False


# ---------------------------------------------------------------- iconos (botones sin texto)

def icon_boxes(png, items, limit=70):
    """Zonas de la pantalla que parecen iconos o botones sin texto: [{n, x, y, w, h}] (x, y = esquina)."""
    import cv2
    import numpy as np
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_GRAYSCALE)
    raw = cv2.Canny(img, 18, 60)
    edges = cv2.dilate(raw, np.ones((5, 5), np.uint8))
    # todos los contornos, no solo los de fuera: el marco de una ventana encierra todo lo que tiene dentro
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    texts = [(it["x"], it["y"], it["x"] + it["w"], it["y"] + it["h"]) for it in items if len(it["text"].strip()) >= 3]
    rects = [cv2.boundingRect(c) for c in contours]
    # segunda pasada para barras de herramientas: allí los iconos son pequeños y los bordes de la barra los unen,
    # así que se buscan por lo que destaca del fondo (color o contraste) y se quitan las líneas rectas
    bgr = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    sat = bgr.max(axis=2).astype(int) - bgr.min(axis=2).astype(int)
    dev = np.abs(img.astype(int) - cv2.medianBlur(img, 31).astype(int))
    mask = ((dev > 45) | ((sat > 70) & (dev > 12))).astype(np.uint8) * 255
    lines = (cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((1, 26), np.uint8))
             | cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((26, 1), np.uint8)))
    loose = cv2.dilate(mask & ~lines, np.ones((3, 3), np.uint8))
    for c in cv2.findContours(loose, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, w, h = cv2.boundingRect(c)
        if 13 <= w <= 34 and 13 <= h <= 34 and 0.7 <= w / h <= 1.45:      # más o menos cuadrado: una palabra no lo es
            rects.append((x, y, w, h))
    out = []
    for x, y, w, h in rects:
        if not (10 <= w <= 72 and 10 <= h <= 72 and 0.4 <= w / h <= 2.5):
            continue
        cx, cy = x + w / 2, y + h / 2
        if any(a - 3 <= cx <= c2 + 3 and b - 3 <= cy <= d + 3 for a, b, c2, d in texts):
            continue      # es parte de un texto, no un icono
        if w <= 34 and h <= 34 and any(
                max(0, min(x + w, c2) - max(x, a)) * max(0, min(y + h, d) - max(y, b)) >= 0.35 * w * h
                for a, b, c2, d in texts):
            continue      # un trozo de una línea de texto (una palabra de color, el cursor)
        out.append({"x": x, "y": y, "w": w, "h": h})
    kept = []          # un botón y el dibujo de dentro son el mismo icono: se queda el de fuera
    for b in sorted(out, key=lambda b: -b["w"] * b["h"]):
        def inside(k):
            ix = max(0, min(b["x"] + b["w"], k["x"] + k["w"]) - max(b["x"], k["x"]))
            iy = max(0, min(b["y"] + b["h"], k["y"] + k["h"]) - max(b["y"], k["y"]))
            return ix * iy >= 0.6 * b["w"] * b["h"]
        if not any(inside(k) for k in kept):
            kept.append(b)
    out = kept
    out.sort(key=lambda b: (round(b["y"] / 24), b["x"]))
    out = out[:limit]
    for n, b in enumerate(out, 1):
        b["n"] = n
    return out


def thumb(png):
    """Miniatura en gris de una captura, para saber si la pantalla sigue igual."""
    import cv2
    import numpy as np
    return cv2.resize(cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_GRAYSCALE), (96, 60), interpolation=cv2.INTER_AREA)


def same_thumb(a, b):
    import numpy as np
    return a.shape == b.shape and float(np.abs(a.astype(int) - b.astype(int)).mean()) < 2.5


def draw_marks(png, boxes):
    """La captura con cada icono recuadrado y numerado, para enseñársela a una IA con vista."""
    from PIL import Image, ImageDraw, ImageFont
    img = Image.open(io.BytesIO(png)).convert("RGB")
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 13)
    except OSError:
        font = ImageFont.load_default()
    for b in boxes:
        d.rectangle([b["x"] - 2, b["y"] - 2, b["x"] + b["w"] + 2, b["y"] + b["h"] + 2], outline=(255, 0, 200), width=2)
        label = str(b["n"])
        tw = int(d.textlength(label, font=font)) + 4
        lx, ly = max(0, b["x"] - tw - 3), max(0, b["y"] - 8)
        d.rectangle([lx, ly, lx + tw, ly + 15], fill=(255, 0, 200))
        d.text((lx + 2, ly), label, fill=(255, 255, 255), font=font)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def crop(png, b, pad=3):
    from PIL import Image
    img = Image.open(io.BytesIO(png))
    buf = io.BytesIO()
    img.crop((max(0, b["x"] - pad), max(0, b["y"] - pad), b["x"] + b["w"] + pad, b["y"] + b["h"] + pad)).save(buf, "PNG")
    return buf.getvalue()


def find_image(png, piece, threshold=0.92):
    """Centro (x, y) de un recorte guardado dentro de la pantalla, o None si ya no se ve igual."""
    import cv2
    import numpy as np
    big = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_GRAYSCALE)
    small = cv2.imdecode(np.frombuffer(piece, np.uint8), cv2.IMREAD_GRAYSCALE)
    if small is None or small.shape[0] > big.shape[0] or small.shape[1] > big.shape[1]:
        return None
    res = cv2.matchTemplate(big, small, cv2.TM_CCOEFF_NORMED)
    _, score, _, loc = cv2.minMaxLoc(res)
    if score < threshold:
        return None
    return loc[0] + small.shape[1] / 2, loc[1] + small.shape[0] / 2


def field_right_of(png, right, cy, h):
    """Punto (x, y) dentro del campo de texto que hay a la derecha de una etiqueta, o None si no se distingue."""
    import cv2
    import numpy as np
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_GRAYSCALE)
    edges = cv2.dilate(cv2.Canny(img, 12, 40), np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    best = None
    for c in contours:
        x, y, w, hh = cv2.boundingRect(c)
        if w < 60 or not (max(14, h) <= hh <= max(70, h * 5)) or not (y <= cy <= y + hh):
            continue
        if x < right - 4 or x > right + 420:
            continue
        if best is None or x < best[0]:
            best = (x, y, w, hh)
    if not best:
        return None
    return best[0] + min(40, best[2] / 2), best[1] + best[3] / 2


def checkbox_near(png, left, cy, h):
    """Centro (x, y) de la casilla cuadrada que hay justo a la izquierda (o al principio) de un texto, o None."""
    import cv2
    import numpy as np
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_GRAYSCALE)
    x0, y0 = int(max(0, left - 45)), int(max(0, cy - h * 1.2))
    roi = img[y0:int(cy + h * 1.2), x0:int(left + 30)]
    if roi.size == 0:
        return None
    edges = cv2.dilate(cv2.Canny(roi, 20, 70), np.ones((2, 2), np.uint8))
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    best = None
    for c in contours:
        x, y, w, hh = cv2.boundingRect(c)
        if not (9 <= w <= 26 and 9 <= hh <= 26 and 0.8 <= w / hh <= 1.25):
            continue
        dy = abs((y0 + y + hh / 2) - cy)
        if dy > max(5, h * 0.4):
            continue
        score = dy + 0.2 * abs((x0 + x + w / 2) - left)
        if best is None or score < best[4]:
            best = (x, y, w, hh, score)
    if not best:
        return None
    return x0 + best[0] + best[2] / 2, y0 + best[1] + best[3] / 2


def closest_label(png, items, query, floor=0.58):
    """Etiqueta con un campo a su derecha que más se parece al texto, para letra pequeña mal leída.

    Solo vale si gana con claridad a las demás etiquetas. Devuelve (cx, cy, izquierda, derecha, alto) o None."""
    import difflib
    q, scored = norm(query).rstrip(":").strip(), []
    for it in items:
        t = norm(it["text"]).rstrip(":").strip()
        if not t or abs(len(t) - len(q)) > max(3, len(q) // 3):
            continue
        r = difflib.SequenceMatcher(None, q, t, autojunk=False).ratio()
        cy = it["y"] + it["h"] / 2
        if r >= floor and field_right_of(png, it["x"] + it["w"], cy, it["h"]):
            scored.append((r, it))
    scored.sort(key=lambda s: -s[0])
    if not scored or (len(scored) > 1 and scored[0][0] - scored[1][0] < 0.12):
        return None
    it = scored[0][1]
    return it["x"] + it["w"] / 2, it["y"] + it["h"] / 2, it["x"], it["x"] + it["w"], it["h"]


def checkbox_checked(png, x, y):
    """True si la casilla con centro en (x, y) está marcada, False si está vacía, None si no se distingue."""
    import cv2
    import numpy as np
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    patch = img[int(y) - 4:int(y) + 5, int(x) - 4:int(x) + 5].astype(int)
    if patch.shape[:2] != (9, 9):
        return None
    gray = patch.mean(axis=2)
    colour = (patch.max(axis=2) - patch.min(axis=2)).mean()      # relleno de color (Ubuntu) = marcada
    return bool(gray.std() > 22 or colour > 60 or gray.mean() < 110)


def asks_admin(items):
    """True si Windows está mostrando el aviso de permiso de administrador (Control de cuentas de usuario)."""
    text = norm(" ".join(it["text"] for it in items))
    return len(items) <= 14 and ("control de cuentas de usuario" in text or "user account control" in text
                                 or "control de comptes d'usuari" in text)


def new_labels(before_png, after_png, box, reach=(460, 230)):
    """Textos que han aparecido cerca de un icono entre dos fotos (el rótulo que saca el sistema al pasar el ratón).

    Solo se lee la zona que ha cambiado, sin contar el propio icono: así no se confunde con lo que ya había."""
    import cv2
    import numpy as np
    from PIL import Image
    a = cv2.imdecode(np.frombuffer(before_png, np.uint8), cv2.IMREAD_COLOR)
    b = cv2.imdecode(np.frombuffer(after_png, np.uint8), cv2.IMREAD_COLOR)
    if a is None or b is None or a.shape != b.shape:
        return []
    H, W = a.shape[:2]
    cx, cy = box["x"] + box["w"] / 2, box["y"] + box["h"] / 2
    x0, y0 = int(max(0, cx - reach[0])), int(max(0, cy - reach[1]))
    x1, y1 = int(min(W, cx + reach[0])), int(min(H, cy + reach[1]))
    diff = (np.abs(a[y0:y1, x0:x1].astype(int) - b[y0:y1, x0:x1].astype(int)).max(axis=2) > 26).astype(np.uint8)
    pad = 5      # el icono suele iluminarse al pasar por encima: eso no es un rótulo
    diff[max(0, int(box["y"]) - pad - y0):int(box["y"] + box["h"]) + pad - y0,
         max(0, int(box["x"]) - pad - x0):int(box["x"] + box["w"]) + pad - x0] = 0
    blobs, _ = cv2.findContours(cv2.dilate(diff, np.ones((9, 27), np.uint8)), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    def gap(r):       # distancia del recuadro que ha cambiado al icono
        x, y, w, h = r
        dx = max(box["x"] - (x0 + x + w), (x0 + x) - (box["x"] + box["w"]), 0)
        dy = max(box["y"] - (y0 + y + h), (y0 + y) - (box["y"] + box["h"]), 0)
        return (dx * dx + dy * dy) ** 0.5
    rects = sorted((r for r in map(cv2.boundingRect, blobs) if r[2] >= 26 and 12 <= r[3] <= 300), key=gap)
    out = []
    for x, y, w, h in rects[:2]:
        if out and gap((x, y, w, h)) > 90:
            break         # ya hay rótulo y esto queda lejos: es otra cosa (el cursor de una terminal, el reloj)
        ys, xs = np.where(diff[y:y + h, x:x + w])       # el recuadro justo de lo que ha cambiado, sin el margen añadido
        if len(xs) == 0:
            continue
        x, w, y, h = x + int(xs.min()), int(xs.max() - xs.min()) + 1, y + int(ys.min()), int(ys.max() - ys.min()) + 1
        piece = b[max(0, y0 + y - 2):y0 + y + h + 2, max(0, x0 + x - 2):x0 + x + w + 2]
        if piece.shape[0] < 60:      # un rótulo de una línea: sin algo de aire alrededor el lector no ve las letras
            piece = cv2.copyMakeBorder(piece, 14, 14, 14, 14, cv2.BORDER_REPLICATE)
        buf = io.BytesIO()
        Image.fromarray(piece[:, :, ::-1]).save(buf, "PNG")
        for it in read_screen(buf.getvalue(), scale=3 if h < 40 else 2):
            t = it["text"].strip()
            if (len(t) >= 2 and t not in out and not re.fullmatch(r"\d{1,2}[:.]\d{2}", t)
                    and re.search(r"[A-Za-zÀ-ÿ]{2}", t)):       # un nombre tiene letras; lo demás son dibujos mal leídos
                out.append(t)
    return out
