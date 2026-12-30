"""El clasificador de pantallas: qué se ve en la captura de una máquina y quién tiene que hacer algo.

`state(png, items, os_kind, size)` mira la captura (y sus textos, que si no se dan los lee `ocr.read`) y dice qué es:
apagada, arrancando, cortina de bloqueo, bloqueo, inicio de sesión, consola pidiendo usuario o contraseña, una terminal
pidiendo contraseña, una ventana de autenticación, el aviso de administrador de Windows (con contraseña o solo Sí/No), el
aviso de que un programa no responde («busy») o «desktop», que es todo lo demás. `needs_student` dice si hay que esperar al alumno y `gone` si una petición ya pasó.
Se reconoce por el CONTENIDO de la pantalla (no por cuántos textos hay), y ante la duda gana lo que para el motor es lo
más seguro: nunca teclear dentro de un bloqueo o de un campo de contraseña.
Depende de `ocr` y, para las consolas de texto, de `glyphs`.
"""
import io
import re

import numpy as np
from PIL import Image

import glyphs
import ocr

# quién tiene que actuar en cada tipo de pantalla
WHO = {"curtain": "student", "lock": "student", "login": "student", "tty_login": "student", "tty_password": "student",
       "password": "student", "auth": "student", "uac_cred": "student", "uac_consent": "app"}

_NOISE = re.compile(r"^\[\s*(\d+\.\d+|ok|failed|\*+)\s*\]|^(starting|started|reached target|mounting|mounted)\b", re.I)
_SHELL = re.compile(r"\w@[\w.-]+[:\s]|\(\w+\W\w+\)-\[|[A-Za-z]:\\|^PS\s|[$#]\s*$")      # hay una terminal abierta
_ASK = re.compile(r"contras[a-z]{1,5}|passw|passphrase|passcode|\[sudo")       # sobre ocr.fold: lo que pide una contraseña
# «Nueva contraseña:», «Retype…», «Vuelva a escribir…»: esas las contesta el guion
_NEW = re.compile(r"\b(new|nueva|nuevo|nova|nou|retype|re-?enter|confirm\w*|repeat|repita|repite|vuelva)\b")
_CLOCK = re.compile(r"\d{1,2}[:.]\d{2}")
_JUNK = " _|~.-▌█■□"                       # lo que deja el cursor detrás de un renglón
_BUTTONS = ("Aceptar", "OK", "Cancelar", "Cancel", "Aplicar", "Apply", "Guardar", "Save", "Cerrar", "Close", "Siguiente",
            "Next", "Sí", "Yes", "No", "Conectar", "Connect", "Continuar", "Continue", "Enviar", "Submit", "Abrir", "Open",
            "Instalar", "Install")      # un cuadro con botones así es un diálogo, no un bloqueo
_BOOT = re.compile(r"press f12|boot device|booting|iniciando|starting|loading|cargando|arrancando|preparando|preparing|"
                   r"please wait|espere|un momento|windows is starting|aplicando|instalando|installing|actualizaciones|"
                   r"updates|reiniciando|restarting|apagando|shutting down|bienvenido|welcome|cerrando sesion|signing out|"
                   r"grub|enter to boot|"
                   r"virtualbox|\boracle\b")      # el logotipo de VirtualBox solo (al fundirse aún no se lee «Press F12»)
_CTRL_ALT = re.compile(r"ctrl\s*\+\s*alt\s*\+\s*(supr|del)")

_UAC_TITLE = "Control de cuentas de usuario|User Account Control|Control de comptes d'usuari"
_UAC_ASK = ("permitir que esta aplicacion|allow this app|permetre que aquesta aplicacio|cambios en el dispositivo|"
            "changes to your device|canvis al dispositiu")
_UAC_MORE = ("Mostrar mas detalles|Show more details|Mostra mes detalls|Editor comprobado|Verified publisher|"
             "Editor verificado|Editor desconocido|Unknown publisher")
_AUTH = ("se necesita autenticacion", "autenticacion necesaria", "autenticacion requerida", "authentication is required",
         "authentication is needed", "authentication required", "cal autenticacio", "necessita autenticacio",
         "desbloquear llavero", "unlock keyring", "unlock login keyring", "anillo de claves", "desbloqueja el clauer")
_AUTH_BUTTONS = "Autenticar|Authenticate|Autentica|Cancelar|Cancel|Cancel·la"


_LOCKED = "La máquina está bloqueada: escribe tu contraseña en ella."
_LOGIN = "Hay que iniciar sesión: elige tu usuario y escribe tu contraseña en la máquina."


def _out(kind, why="", yes=None, field=None, detail=None):
    who = WHO.get(kind)
    if kind == "uac_consent" and yes is None:
        who = "student"                          # sin el punto del «Sí» el motor no hace clic: contesta el alumno
    return {"kind": kind, "who": who, "why": why, "yes": yes, "field": field, "detail": detail or {}}


def needs_student(st):
    """¿Hay que esperar al alumno (contraseña, bloqueo, inicio de sesión…)?"""
    return st["who"] == "student"


def gone(before, now):
    """¿Ya no está la petición que mostraba la pantalla `before` en `now`? Es otra clase de pantalla, o la misma petición
    ha cambiado de sitio (la segunda «Contraseña:» de `passwd` es una petición nueva)."""
    if before["kind"] != now["kind"]:
        return True
    a, b = before["field"], now["field"]
    return bool(a and b and (abs(a[0] - b[0]) > 8 or abs(a[1] - b[1]) > 8))


# ---------------------------------------------------------------- la imagen

def _ink(rgb):
    """(píxeles que se apartan de su color de fondo, su centro (0..1, 0..1), qué parte de la pantalla es ese fondo). Una
    pantalla apagada no tiene ninguno; una consola con una sola línea tiene unos cientos."""
    top = rgb.max(axis=2)
    back = int(np.bincount(top.ravel(), minlength=256).argmax())
    ys, xs = np.nonzero(abs(top.astype(np.int16) - back) > 30)
    uniform = float((abs(top.astype(np.int16) - back) <= 12).mean())
    if not len(xs):
        return 0, (0.5, 0.5), 1.0
    return len(xs), ((xs.min() + xs.max()) / 2 / rgb.shape[1], (ys.min() + ys.max()) / 2 / rgb.shape[0]), uniform


def _bg(rgb, it):
    """El color del fondo a la izquierda de un texto (para saber si dos textos están sobre el mismo fondo)."""
    y, x = int(it["y"] + it["h"] / 2), int(it["x"]) - 5
    return rgb[min(max(y, 0), rgb.shape[0] - 1), min(max(x, 0), rgb.shape[1] - 1)].astype(int)


def _console_items(lines):
    """Los renglones exactos de una consola de texto como textos (celdas de 8×16)."""
    out = []
    for n, line in enumerate(lines):
        if line.strip():
            left = len(line) - len(line.lstrip())
            out.append({"text": line.strip(), "x": 8.0 * left, "y": 16.0 * n, "w": 8.0 * len(line.strip()), "h": 16.0, "score": 1.0})
    return out


# ---------------------------------------------------------------- piezas

def _is(it, words, strict=False):
    """¿Es este texto (entero) una de las palabras de `words` (alternativas con «|»), aunque venga con una letra mal leída?"""
    return bool(ocr.find([it], words, strict=strict))


def _label(it):
    """¿Es el texto solo la etiqueta de un campo de contraseña («Contraseña», «Password», «PIN», «Enter password»)? Sin dos
    puntos al final: con ellos es lo que pide una terminal."""
    t = it["text"].strip()
    if t.endswith(":") or len(t) > 28 or _NEW.search(ocr.norm(t)):
        return False
    return bool(_ASK.search(ocr.fold(t)) or re.search(r"\bpin\b", ocr.norm(t)))


def _user(items, anchor, width):
    """El nombre del usuario: el texto de más abajo, por encima de `anchor`, que está hacia el centro de la pantalla."""
    near = [o for o in items if o["y"] + o["h"] <= anchor["y"] + 2 and abs(o["x"] + o["w"] / 2 - width / 2) <= 0.1 * width
            and 2 <= len(o["text"].strip()) <= 32 and re.search(r"[^\W\d_]{2}", o["text"]) and not _CLOCK.search(o["text"])]
    return max(near, key=lambda o: o["y"])["text"].strip() if near else None


def _point(it):
    return round(it["x"] + it["w"] / 2), round(it["y"] + it["h"] / 2)


def _below(items, ask, rgb, height, os_kind, console):
    """¿Hay algo escrito debajo de este renglón? En una terminal con ventana solo cuenta lo que empieza en la misma
    columna y sobre el mismo fondo (no la barra de tareas, ni iconos, ni otras ventanas); en una consola, todo."""
    for b in items:
        if b is ask or b["y"] + b["h"] / 2 <= ask["y"] + ask["h"] * 0.7 or not re.search(r"\w", b["text"]):
            continue
        if _NOISE.match(b["text"].strip()) or (os_kind == "windows" and b["y"] >= height - 48):
            continue
        if console or (abs(b["x"] - ask["x"]) <= 24 and abs(_bg(rgb, ask) - _bg(rgb, b)).max() <= 40):
            return True
    return False


# ---------------------------------------------------------------- aviso de administrador de Windows

def _uac(items, width, height):
    """El aviso de administrador, por lo que dice: el título o la pregunta MÁS los botones (o el campo de contraseña)."""
    title, ask, more = (ocr.find(items, q) for q in (_UAC_TITLE, _UAC_ASK, _UAC_MORE))
    if title and title["rank"] not in (0, 1, 3):
        title = None                                   # el título tiene que ser un texto suelto, no parte de una frase
    seen = [h for h in (title, ask, more) if h]
    if not seen:
        return None
    top = min(seen, key=lambda h: h["top"])
    # lo del cuadro: debajo de lo que se ha leído y dentro de su ancho (detrás, atenuado, sigue el escritorio)
    box = [it for it in items if 0 < it["y"] - top["top"] < 0.5 * height and -40 < it["x"] - top["left"] < 520]
    program = None
    if ask:                                            # el programa: lo primero que sigue a la pregunta
        end = max(h["bottom"] for h in ocr.find_all(items, _UAC_ASK) if h["rank"] < 5)
        rest = [it for it in box if it["y"] > end - 4 and not _CLOCK.fullmatch(it["text"].strip())
                and not ocr.find([it], "|".join((_UAC_MORE, _UAC_ASK, _UAC_TITLE)))]
        program = min(rest, key=lambda it: it["y"])["text"].strip() if rest else None
    detail = {"program": program}
    field = next((it for it in box if re.search(r"contras|password|\bpin\b", ocr.norm(it["text"]))), None)
    if field:
        return _out("uac_cred", "Windows pide la contraseña de administrador: escríbela tú en la máquina.",
                    field=_point(field), detail=detail)
    strong = len(seen) >= 2                            # con una sola pista, los botones tienen que leerse los dos
    pairs = []                                         # cada «No» con el texto corto de su izquierda, a su altura (el «Sí»)
    for no in (it for it in box if ocr.same(it["text"], "No")):
        cy = no["y"] + no["h"] / 2
        left = [it for it in items if it is not no and abs(it["y"] + it["h"] / 2 - cy) <= max(no["h"], 8) * 0.8
                and it["x"] + it["w"] <= no["x"] and re.search(r"\w", it["text"]) and len(it["text"].strip()) <= 3]
        left.sort(key=lambda it: (not any(ocr.same(it["text"], w) for w in ("Sí", "Yes")), -it["x"]))
        if left or strong:
            pairs.append((not left, -no["y"], no, left[0] if left else None))
    if pairs:
        _, _, no, yes = min(pairs, key=lambda p: p[:2])
        cx, cy = _point(no)
        return _out("uac_consent", "Windows pregunta si se permite un cambio: la app lo acepta.",
                    yes=_point(yes) if yes else (round(width - cx), cy), detail=detail)   # sin el «Sí»: el simétrico de «No»
    if title and ask:                                  # el título y la pregunta sin botones a la vista: que conteste el alumno
        return _out("uac_consent", "Windows pregunta si se permite un cambio: contesta tú en la máquina.", detail=detail)
    return None


def _auth(items, height):
    """La ventana que pide autenticarse («Se necesita autenticación»): su texto y, debajo, un botón suyo."""
    for it in items:
        f = ocr.fold(it["text"])
        if any(ocr.fold(p) in f for p in _AUTH):
            buttons = [b for b in items if b["y"] > it["y"] and b["y"] - it["y"] < 0.5 * height and _is(b, _AUTH_BUTTONS)]
            if buttons:
                field = next((o for o in items if o["y"] > it["y"] and _label(o)), None)
                return _out("auth", "Una ventana pide autenticarse: escribe tu contraseña en ella.",
                            field=_point(field) if field else None)
    return None


# ---------------------------------------------------------------- un programa que no responde

_HUNG = re.compile(r"(norespon|notrespond)\w{0,3}\W*$")         # sobre ocr.fold: «no responde», «no respon», «is not responding»
_HUNG_AT = re.compile(r"(?i)n\s*o\s*(t\s*)?r\s*e\s*s\s*p\s*o\s*n")   # dónde empieza en el texto leído (sin tildes)
_FORCE = "Forzar la salida|Forzar salida|Force Quit|Força la sortida|Forçar la sortida|Cerrar el programa|Close the program|Tanca el programa"
_WAIT = ("Esperar|Wait|Espera|Esperar a que el programa responda|Wait for the program to respond|Espera que el programa respongui|"
         "Espera fins que el programa respongui")


def _busy(items, width, height):
    """El aviso de que un programa no responde, el de GNOME («"X" no responde · Forzar la salida · Esperar») o el de
    Windows («X no responde · Cerrar el programa · Esperar a que el programa responda»). Tienen que verse la frase y un
    botón suyo debajo, o los dos botones juntos: una terminal o una página que solo digan «no responde» no cuentan."""
    def button(query, near):
        hits = [h for h in ocr.find_all(near, query, strict=True) if h["rank"] <= 2]
        return hits[0] if hits else None

    for it in items:
        text = it["text"].strip()
        if len(text) > 70 or not _HUNG.search(ocr.fold(text)):
            continue
        cx = it["x"] + it["w"] / 2
        near = [o for o in items if 0 < o["y"] - it["y"] <= 0.45 * height and abs(o["x"] + o["w"] / 2 - cx) <= 0.35 * width]
        force, wait = button(_FORCE, near), button(_WAIT, near)
        if force or wait:
            m = _HUNG_AT.search(text)
            program = text[:m.start()].rstrip() if m else ""
            if m and m.group(1):                                       # «“Settings” is not responding»
                program = re.sub(r"(?i)\s*is$", "", program)
            return _hung(program.strip(" «»\"“”„'‘’<>‹›()[]:.-"), wait)
    for force in ocr.find_all(items, _FORCE, strict=True):           # la frase sin leer: los dos botones, uno cerca del otro
        if force["rank"] > 2:
            continue
        near = [o for o in items if abs(o["y"] + o["h"] / 2 - force["y"]) <= 120 and abs(o["x"] + o["w"] / 2 - force["x"]) <= 0.5 * width]
        wait = button(_WAIT, near)
        if wait:
            return _hung("", wait)
    return None


def _hung(program, wait):
    why = ("«%s» no responde" % program if program else "Un programa no responde") + ": espero a que vuelva."
    return _out("busy", why, detail={"wait": (round(wait["x"]), round(wait["y"])) if wait else None, "program": program})


# ---------------------------------------------------------------- bloqueo, cortina e inicio de sesión

def _curtain(items, height):
    """La cortina de bloqueo: solo un reloj enorme y la fecha. La primera tecla la quita."""
    if len(items) > 6:
        return None
    for it in items:
        if _CLOCK.fullmatch(it["text"].strip()) and it["h"] >= 0.05 * height:
            others = sorted(o["h"] for o in items if o is not it)
            if not others or it["h"] >= 1.4 * others[len(others) // 2]:
                return _out("curtain", "La pantalla de bloqueo está cerrada: pulsa una tecla en la máquina para quitarla.")
    return None


def _ventana_de_dialogo(items):
    """¿Es una ventana corriente con su barra de título y sus botones («Propiedades de Bloquear ping ICMPv4», con
    Aceptar, Cancelar y Aplicar)? La pantalla de bloqueo de verdad nunca lleva un título «Propiedades…» / «…
    Properties» ni los botones Aceptar, OK o Aplicar (XFCE lleva Unlock, Switch User y Cancel). Así una regla del
    cortafuegos cuyo nombre se parece a «Desbloquear» no para la práctica como si la máquina estuviera bloqueada."""
    for it in items:
        t = ocr.norm(it["text"]).strip()
        if re.match(r"(propiedades|properties|propietats)\b", t) or t.endswith(" properties"):
            return True
        if _is(it, "Aceptar|OK|Aplicar|Apply|Accepta|D'acord", True):
            return True
    return False


def _lock(items, width, height):
    """El bloqueo o el inicio de sesión de una pantalla gráfica: casi sin textos, y un campo de contraseña, los botones
    «Unlock / Switch User» de XFCE o «Ctrl+Alt+Supr». Si hay una terminal abierta, no."""
    n = len(items)
    if any(_SHELL.search(it["text"].strip()) for it in items):
        return None
    texts = [ocr.norm(it["text"]) for it in items]
    unlock = next((it for it in items if _is(it, "Unlock|Desbloquear|Desbloqueja")), None)
    others = "Switch User|Cambiar de usuario|Canvia d'usuari|Cancel|Cancelar|Cancel·la"
    if unlock and n <= 14 and any(_is(it, others) for it in items) and not _ventana_de_dialogo(items):
        return _out("lock", _LOCKED, detail={"user": _user(items, unlock, width)})
    # La pantalla de entrada de Kali y de otros escritorios ligeros: casi sin textos, el usuario en el centro y los
    # botones «Cancel» y «Log In» (prueba de verdad: recién encendida se tomaba por escritorio y no salía la tarjeta).
    entrar = next((it for it in items if _is(it, "Log In|Iniciar sesión|Inicia la sessió")), None)
    if entrar and n <= 14 and any(_is(it, "Cancel|Cancelar|Cancel·la") for it in items) and not _ventana_de_dialogo(items):
        return _out("login", _LOGIN, detail={"user": _user(items, entrar, width)})
    if n <= 14 and any(_CTRL_ALT.search(t) for t in texts):
        login = any(re.search(r"iniciar sesion|sign in|inicia la sessio", t) for t in texts)
        return _out("login" if login else "lock", "Hace falta Ctrl+Alt+Supr y tu contraseña, en la máquina.", detail={"user": None})
    curtain = _curtain(items, height)
    if curtain:
        return curtain
    if n <= 14 and any(re.search(r"no esta en la lista|not listed|no (sou|ets|es) a la llista", t) for t in texts):
        return _out("login", _LOGIN, detail={"user": None})
    field = next((it for it in items if _label(it)), None)
    if field and not any(_is(it, "|".join(_BUTTONS), True) for it in items):
        sizes = sorted(it["h"] for it in items)
        names = [it for it in items if it["x"] < 0.3 * width and len(it["text"].strip()) <= 24 and re.search(r"[^\W\d_]", it["text"])]
        listed = max((sum(abs(o["x"] - it["x"]) <= 10 for o in names) for it in names), default=0) >= 3
        big = any(it["h"] >= 1.5 * sizes[n // 2] and it["y"] < field["y"] and abs(it["x"] + it["w"] / 2 - width / 2) <= 0.2 * width
                  for it in items)
        user = _user(items, field, width)
        if listed and big and n <= 60:
            return _out("login", _LOGIN, field=_point(field), detail={"user": user})
        if n <= 8:
            return _out("lock", _LOCKED, field=_point(field), detail={"user": user})
    return None


# ---------------------------------------------------------------- consola y terminal

def _ending(text):
    """El texto de un renglón sin el cursor que lo sigue y en minúsculas sin acentos."""
    return ocr.norm(text).rstrip(_JUNK)


def _tty(items, console):
    """La consola de texto esperando usuario («equipo login:») o contraseña de inicio, o None. Es el último renglón,
    pegado al borde izquierdo de la pantalla (una terminal con ventana que hace telnet no empieza ahí)."""
    rows = [it for it in items if re.search(r"\w", it["text"]) and not _NOISE.match(it["text"].strip())]
    if not rows:
        return None
    last = max(rows, key=lambda it: it["y"])
    text = _ending(last["text"])
    if last["x"] > 16 and not console:
        return None
    if re.search(r"\blogin:$", text) or re.search(r"\S\s+login$", text):
        return _out("tty_login", "La consola pide el usuario para entrar: escríbelo tú en la máquina.")
    prev = [o for o in rows if o["y"] < last["y"] - 2]
    if _ask(last, text) and prev and re.search(r"login:\s*\S+", _ending(max(prev, key=lambda o: o["y"])["text"])):
        return _out("tty_password", "La consola pide la contraseña para entrar: escríbela tú en la máquina.", field=_point(last))
    return None


def _ask(it, text):
    """¿Es este renglón una petición de contraseña de las que contesta el alumno? («Nueva contraseña:» no). Acaba en dos
    puntos (con o sin un cursor mal leído detrás), o es «[sudo] …» sin ellos, o es solo la etiqueta."""
    if len(text) > 90 or _NEW.search(text) or not _ASK.search(ocr.fold(text)):
        return False
    return bool(re.search(r"[:;]\s*\S?$", text)) or text.startswith("[sudo") or (len(text) <= 14 and _label(it))


def _password(items, rgb, height, os_kind, console):
    """Una terminal que pide contraseña: el ÚLTIMO renglón escrito es la petición, y no hay nada escrito debajo."""
    asks = [it for it in items if _ask(it, _ending(it["text"]))]
    if not asks:
        return None
    ask = max(asks, key=lambda it: it["y"])
    if _below(items, ask, rgb, height, os_kind, console):
        return None
    sudo = bool(re.search(r"sud[o0]", ocr.norm(ask["text"])))
    return _out("password", "La terminal pide una contraseña" + (" (sudo)" if sudo else "") + ": escríbela tú en la máquina.",
                field=(round(ask["x"] + ask["w"]), round(ask["y"] + ask["h"] / 2)),
                detail={"sudo": sudo, "line": ask["text"].strip()})


def _boot(items, centre, uniform, height):
    """Arrancando: un logotipo en medio de un fondo liso, el texto de arranque o el listado de arranque de Linux."""
    words = [it for it in items if re.search(r"\w", it["text"])]
    if not words and uniform >= 0.9 and 0.25 <= centre[0] <= 0.75 and 0.25 <= centre[1] <= 0.75:
        return True
    if (len(words) <= 14 and uniform >= 0.5 and any(_BOOT.search(ocr.norm(it["text"])) for it in words)
            and not any(_SHELL.search(it["text"].strip()) or _WEB.search(it["text"]) for it in words)
            and not _bar(words, height)):
        return True
    return len(words) >= 3 and all(_NOISE.match(it["text"].strip()) for it in words) and not _late(words)


_WEB = re.compile(r"https?://|\bwww\.|\blocalhost\b|^\d{1,3}(\.\d{1,3}){3}(:\d+)?(/\S*)?$")      # la dirección de un navegador


def _bar(words, height):
    """¿Hay una barra del sistema (la de arriba de GNOME o XFCE, la de tareas de Windows) con su reloj? Al arrancar no la
    hay: una página web de «Bienvenido» o «Loading» en el navegador no es estar arrancando."""
    return any(re.search(r"(?<![\d:])\d{1,2}:\d{2}(?![\d:])", it["text"]) and (it["y"] + it["h"] / 2 <= 0.06 * height
               or it["y"] + it["h"] / 2 >= 0.92 * height) for it in words)


def _late(words):
    """Avisos del núcleo con la máquina ya en marcha: su marca de tiempo (segundos desde el arranque) pasa de 5 minutos.
    Una consola que lleva horas encendida se llena de ellos y tapa el indicador: eso no es estar arrancando."""
    stamps = [float(m.group(1)) for m in (re.match(r"\[\s*(\d+\.\d+)\]", it["text"].strip()) for it in words) if m]
    return bool(stamps) and max(stamps) > 300


def state(png, items=None, os_kind="linux", size=None):
    """Qué pantalla es: {"kind", "who", "why", "yes", "field", "detail"}.
    `kind`: off · boot · curtain · lock · login · tty_login · tty_password · password · auth · uac_cred · uac_consent ·
    busy · desktop. `who`: "student" (hay que esperarle), "app" (la app puede contestar) o None. `why`: una frase para el alumno.
    `yes`: en `uac_consent`, el punto donde pulsar «Sí». `field`: el punto del campo donde se escribiría, si se ve.
    `detail`: en `password` {"sudo", "line"}; en `lock` y `login` {"user"}; en `uac_*` {"program"};
    en `busy` (un programa no responde: se espera) {"wait": el centro del botón «Esperar» o None, "program"}.
    `items` son los textos ya leídos (si no, se leen); `size` = (ancho, alto), por defecto el de la imagen."""
    rgb = np.asarray(Image.open(io.BytesIO(png)).convert("RGB"))
    width, height = size or (rgb.shape[1], rgb.shape[0])
    ink, centre, uniform = _ink(rgb)
    if ink < 50:
        return _out("off", "La pantalla está en negro (apagada o dormida).")
    lines = glyphs.console_text(png)
    console = lines is not None
    if console:
        items = _console_items(lines)              # una consola de texto se lee exacta, sin el lector
    elif items is None:
        items = ocr.read(png)
    items = [it for it in items if it["text"].strip()]
    st = (_uac(items, width, height) or _auth(items, height) or _lock(items, width, height) or _tty(items, console)
          or _password(items, rgb, height, os_kind, console) or (not console and _busy(items, width, height)))
    if st:
        return st
    if _boot(items, centre, uniform, height):
        return _out("boot", "La máquina está arrancando: espero a que termine.")
    return _out("desktop")
