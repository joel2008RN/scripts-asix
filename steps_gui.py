"""Los pasos de ventana: buscar un texto o un icono en la pantalla, hacer clic, rellenar campos, marcar casillas y
cambiar de sesión.

Regla de todo este archivo: la pantalla va con RETRASO. Después de mandar algo se espera a ver su efecto (`after_input`),
y un clic nunca se repite sin esperar y sin volver a buscar el objetivo. Casillas, opciones e interruptores, jamás dos veces."""
import base64
import difflib
import json
import math
import re
import time

import cv2

import ai
import core
import eyes
import glyphs
import gui
import icons
import ocr
import report
import term
import vm as vmlib

SAME = 6                  # dos sitios a menos de esto (en píxeles) son el mismo
SIDES = {"sobre": "sobre", "arriba": "sobre", "encima": "sobre", "up": "sobre", "sota": "sota", "abajo": "sota", "debajo": "sota",
         "down": "sota", "esquerra": "esquerra", "izquierda": "esquerra", "left": "esquerra", "dreta": "dreta",
         "derecha": "dreta", "right": "dreta", "dins": "dins", "dentro": "dins", "inside": "dins"}
UP = ("amunt", "arriba", "up", "pujar", "subir", "sube", "dalt", "superior")
DOWN = ("avall", "abajo", "down", "baixar", "bajar", "baja", "inferior")
SECRET = re.compile(r"contrase|contrasen|password|passwd|clau\b|clave|pin\b|secret", re.I)
RUN_WIN = "Ejecutar|Run|Executar|Abrir:|Open:|Obrir:"
RUN_GNOME = "Ejecutar una orden|Executa una ordre|Run a Command|Esc para cerrar|Esc per tancar|ESC to close"
RUN_XFCE = "Application Finder|Buscador de aplicaciones|Cercador d'aplicacions"      # lo que abre Alt+F2 en XFCE (Kali)
# el aviso de que la orden no existe (GNOME lo escribe bajo el campo; XFCE saca una ventana)
RUN_FAIL = ("No such file|Failed to execute|al ejecutar el proceso|No existe el archivo|No existe el fichero|No se pudo ejecutar|"
            "No s'ha pogut executar|No existeix|command not found|Unable to find")
COMMANDS = ("gnome-", "xfce4-", "nautilus", "firefox", "wireshark", "xterm", "code", "libreoffice", "gedit", "remmina", "eog",
            "evince", "kate", "vlc", "thunderbird", "ghex", "mate-", "kde-", "lxterminal", "konsole", "zenmap", "burpsuite")
PANEL = "Modo de energía|Cableado|No molestar|Power Mode|Wired|Do Not Disturb|Mode d'energia|No molesteu"
# programas que SON una terminal, y títulos de ventana de una terminal («usuario@equipo: ~», «Símbolo del sistema»…)
TERM_PROG = re.compile(r"term|konsole|\bcmd\b|powershell|tilix|alacritty|kitty|console", re.I)
# (el lector de pantalla lee a veces mal o cortado el título de cmd, «C:\Windowslsystem32)..x», y el de la terminal de
# administrador, «Administrador: Windo… x»: también valen; la carpeta «System32» del explorador (ni una de dentro,
# «C:\Windows\System32\drivers»), el «Administrador de tareas» o «Administrador: Windows Update», no)
TERM_TITLE = re.compile(r"\w@[\w.-]+:|terminal|powershell|s[ií]mbolo del sistema|command prompt|cmd\.exe|"
                        r"windows.?system32(?![\\/]\w)|administra[dt]or:\s*windo(?!ws\s+\w)", re.I)
# teclas de moverse entre ventanas o abrir el lanzador: van siempre, también con la terminal delante
MOVE_KEYS = re.compile(r"(super|win|meta)(\+.*)?|esc(ape)?|alt\+(shift\+)?tab|shift\+alt\+tab|ctrl\+alt\+.+|alt\+f[12]|print")
# los pasos que mandan el teclado a una ventana (`obre`, y los clics y campos), y los que no lo mueven de donde está
TO_WINDOW = ("obre", "obre_admin", "clic", "doble_clic", "clic_dret", "clic_text", "doble_clic_text", "clic_dret_text", "clic_prop",
             "clic_icona", "doble_clic_icona", "clic_dret_icona", "tria", "marca", "desmarca", "marca_cella", "desmarca_cella", "omple")
KEEP_KEYS = ("titol", "text", "context", "espera", "captura_vm", "captura", "espera_text", "espera_no_text", "espera_calma",
             "ressalta", "ha_de_sortir", "llegeix", "pregunta", "ip_de", "tecleja", "tecla", "escriu", "roda", "roda_fins", "mou")
# (HR-4) los pasos que no cambian nada en la máquina: si entre dos capturas solo hay de estos, que la segunda salga igual
# es cosa del código (la ha pedido dos veces), no que un paso de en medio «no hiciera nada». Un paso que no está aquí
# cuenta como que actúa (con la duda, el aviso sale como siempre).
NO_CHANGE = ("titol", "text", "context", "espera", "captura_vm", "captura", "espera_text", "espera_no_text", "espera_calma",
             "ressalta", "ha_de_sortir", "llegeix", "pregunta", "ip_de", "vm", "pc", "final")


def _arg(a, k, default=""):
    """El argumento k del paso (el paso puede traer menos de los que admite)."""
    return a[k] if k < len(a) and a[k] is not None else default


def _spot(hit):
    return hit["x"], hit["y"]


def _same_spot(p, q, tol=SAME):
    return abs(p[0] - q[0]) <= tol and abs(p[1] - q[1]) <= tol


def _is_image(png):
    try:
        gui.changed(png, png)
        return True
    except (ValueError, cv2.error):
        return False


QUIET_TRIES = 3          # (R14) sitios donde se prueba a dejar el ratón antes de una captura limpia, como mucho
QUIET_EDGE = (0.12, 0.88, 0.12, 0.86)      # (R14) dónde puede quedarse el ratón (fracción del ancho y del alto): nunca en
#                          las esquinas activas ni en la barra de arriba de GNOME, ni en el dock, ni en la barra de tareas


def _calm_spots(png, keep_out=()):
    """(R14) Sitios donde dejar el ratón, del mejor al peor: primero los que quedan fuera de `keep_out` (la ventana que se
    va a capturar y la de delante, con 40 px de margen) y fuera de las superficies lisas y grandes que parecen ventanas o
    paneles (`gui._groups`: sus zonas lisas pueden ser botones planos, y el de la calculadora sacó su cartelito «Modo
    subíndice» en medio de la captura); entre ellos, los más lisos (sin iconos ni letras debajo). Nunca en los bordes
    (`QUIET_EDGE`). [] si la captura no es una imagen."""
    try:
        img = gui._img(png)
    except (ValueError, cv2.error):
        return []
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(float)
    h, w = gray.shape
    r = max(16, w // 64)
    keep = [(b[0] - 40, b[1] - 40, b[2] + 40, b[3] + 40) for b in keep_out if b]
    try:
        flat = [(b[0] - 24, b[1] - 24, b[2] + 24, b[3] + 24) for b in (g["box"] for g in gui._groups(img)[0])
                if b[2] - b[0] >= 200 and b[3] - b[1] >= 100 and (b[2] - b[0]) * (b[3] - b[1]) < 0.85 * w * h]   # (no el fondo)
    except Exception:  # noqa: BLE001      (`gui._groups` es interna de gui.py: si cambia, solo se pierde esta pista)
        flat = []

    def inside(x, y, boxes):
        return any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for b in boxes)

    def shades(x, y):      # ¿un cartelito que saliera ahí (debajo del ratón, sobre todo a la derecha) taparía lo capturado?
        return any(x - 100 <= b[2] and b[0] <= x + 260 and y <= b[3] and b[1] <= y + 70 for b in keep_out if b)

    def steps(a, b):
        return sorted({round(a + k * 0.04, 2) for k in range(int((b - a) / 0.04) + 1)} | {b})
    x0, x1, y0, y1 = QUIET_EDGE
    found = []
    for fy in steps(y0, y1):
        for fx in steps(x0, x1):
            x, y = int(w * fx), int(h * fy)
            rough = float(gray[max(0, y - r):y + r, max(0, x - r):x + r].std())
            found.append((inside(x, y, keep), inside(x, y, flat), shades(x, y), round(rough / 4),
                          round(abs(fx - 0.5) + abs(fy - 0.62), 3), (x, y)))
    return [spot for *_, spot in sorted(found)]


def _stirs(before, first, later, point, box=None):
    """(R14) ¿Ha salido algo en lo que se va a capturar (`box`; None: la pantalla entera) por dejar el ratón en `point`?
    Algo que cambia junto a él nada más dejarlo (`before` → `first`: un botón que se resalta) o un poco después (`first`
    → `later`, ~1 s: el cartelito, que tarda medio segundo en salir), y que llega dentro de `box` (un cartelito que
    sale fuera no molesta). No cuentan el cursor que parpadea ni el reloj (`gui.effect`), ni lo que cambia lejos del
    ratón (una ventana que se mueve sola no es cosa suya)."""
    try:
        for a, b in ((first, later), (before, first)):
            e = gui.effect(a, b, point)
            if e["changed"] and e["near"] and (box is None or gui.effect(a, b, None, box)["changed"]):
                return True
        return False
    except (ValueError, cv2.error):
        return first != later


def _effect(before, after, point=None):
    """`gui.effect`; con las máquinas de mentira (que no dan imágenes) solo se sabe si las dos capturas son distintas."""
    try:
        return gui.effect(before, after, point)
    except (ValueError, cv2.error):
        same = before == after
        return {"changed": not same, "share": 0.0 if same else 1.0, "near": not same, "big": not same}


def _reacted(before, after, point):
    """(M89) ¿Ha hecho algo el clic? Un cambio de verdad (`_effect`) o, aunque sea flojito, junto al punto pulsado (la fila
    que se resalta, el botón que se hunde: `gui.stirred`). Con las máquinas de mentira, solo lo primero."""
    if _effect(before, after, point)["changed"]:
        return True
    try:
        return gui.stirred(before, after, point)
    except (ValueError, cv2.error):
        return False


def _changed(before, after, box=None):
    try:
        return gui.changed(before, after, box)
    except (ValueError, cv2.error):
        return 0.0 if before == after else 1.0


def _in(hit, box):
    return box is not None and box[0] <= hit["x"] <= box[2] and box[1] <= hit["y"] <= box[3]


def _same_box(a, b, tol=12):
    return a is not None and b is not None and all(abs(p - q) <= tol for p, q in zip(a, b))


def _typed_line(it, text, cmds):
    """¿Este texto leído es un renglón de terminal con una orden tecleada por la app que contiene `text`? Hace falta que
    la orden contenga `text` y que su programa (la primera palabra) salga en el mismo renglón ANTES que `text`: así el
    título «notas.txt - gedit» de una ventana no se confunde con la orden «gedit notas.txt»."""
    ft, fq = ocr.fold(it["text"]), ocr.fold(text)
    k = ft.find(fq) if fq else -1
    if k < 0:
        return False
    for cmd in cmds:
        words = cmd.split()
        prog = ocr.fold(words[0].rsplit("/", 1)[-1]) if words else ""
        if words[:1] == ["sudo"] and len(words) > 1:
            prog = ocr.fold(words[1].rsplit("/", 1)[-1])
        if len(prog) >= 2 and fq in ocr.fold(cmd) and prog in ft[:k]:
            return True
    return False


def _starts(whole, part):
    """¿`whole` empieza por `part` (los dos ya pasados por `ocr.fold`), con alguna letra mal leída como mucho?"""
    head = whole[:len(part)]
    return head == part or (len(part) >= 4 and difflib.SequenceMatcher(None, head, part, autojunk=False).ratio() >= 0.85)


def _wrapped(items, cmds):
    """Los textos (sus `id`) que siguen una orden tecleada por la app que no cabe en un renglón de la terminal: el renglón
    del indicador lleva el principio de la orden y los de debajo, pegados al borde izquierdo, lo que falta. En esos
    renglones ya no sale el nombre del programa, así que `_typed_line` no los reconoce."""
    lines, out = ocr._lines(items), set()
    for cmd in cmds:
        whole = ocr.fold(cmd)
        if len(whole) < 8:
            continue
        k = 0
        while k < len(lines):
            f = ocr.fold(" ".join(it["text"] for it in lines[k]))
            at = [p for p in (m.start() for m in re.finditer(re.escape(whole[:4]), f))
                  if 4 <= len(f) - p < len(whole) and _starts(whole, f[p:])]
            j = k + 1
            if at:                                       # la orden empieza aquí y no acaba en este renglón
                left, x = whole[len(f) - at[0]:], lines[k][0]["x"]
                while left and j < len(lines):
                    prev, nxt = lines[j - 1], lines[j]
                    h = max(it["h"] for it in prev)
                    g = ocr.fold(" ".join(it["text"] for it in nxt))
                    if (not g or nxt[0]["y"] - prev[0]["y"] > 2.2 * h or abs(nxt[0]["x"] - x) > 3 * h
                            or not _starts(left, g)):
                        break
                    out.update(id(it) for it in nxt)
                    left, j = left[len(g):], j + 1
            k = j
    return out


def _box(hit, pad=0):
    return int(hit["left"] - pad), int(hit["top"] - pad), int(hit["right"] + pad), int(hit["bottom"] + pad)


def _command(prog):
    """¿El programa que se pide parece una ORDEN (`gnome-control-center users`, `nautilus`) y no un nombre («Configuración»)?"""
    words = prog.split()
    if not words or not re.fullmatch(r"[a-z0-9][a-z0-9._+/-]*", words[0]):
        return False
    return len(words) == 1 or bool(re.search(r"[-./]", words[0])) or words[0].startswith(COMMANDS)


def _names(prog, expect):
    """Cómo puede llamarse la ventana de un programa: su orden sin ruta («thunar», «notepad») o su nombre, y lo esperado."""
    words = prog.split()
    name = re.sub(r"\.exe$", "", re.split(r"[/\\]", words[0])[-1], flags=re.I) if _command(prog) else prog
    return [n for n in [name, *expect.split("|")] if n.strip()]


def _titled(title, names):
    """¿El título de una ventana lleva alguno de esos nombres como palabras enteras? Las rutas y el «usuario@equipo:» de
    una terminal no cuentan: «alumne@srv01: /home/alumne» no es la ventana «Home»."""
    def words(s):
        return re.sub(r"[^a-z0-9]+", " ", ocr.norm(s)).split()
    have = words(" ".join(w for w in (title or "").split() if not re.search(r"[/\\@~]", w)))
    for n in names:
        q = words(n)
        if q and any(have[k:k + len(q)] == q for k in range(len(have) - len(q) + 1)):
            return True
    return False


class GuiSteps:
    """La parte del ejecutor que trabaja con ratón sobre ventanas. Se mezcla en `engine.Run`."""

    # ---------------------------------------------------------------- buscar

    def _union(self, lk):
        """Las dos lecturas juntas (tamaño real y ampliada) de esta mirada: lo que una se deja, a veces lo lee la otra."""
        if "union" not in lk:
            lk["union"] = ocr.read_union(lk["png"])
        return lk["union"]

    def _front(self, lk):
        """La caja de la ventana de delante de esta mirada (la de `gui.front`), o None si no se distingue."""
        if "front" not in lk:
            try:
                lk["front"] = gui.front(lk["png"], dict.get(lk, "items"))
            except (ValueError, cv2.error):
                lk["front"] = None
        return lk["front"]

    def _term_front(self, lk):
        """¿Lo de delante en esta mirada es una terminal? Lo es una ventana con título de terminal («usuario@equipo: ~»,
        «Símbolo del sistema»…) o la que tiene dentro el indicador libre de la terminal de la app, a la vista: una ventana
        de otro programa que lo tapara no lo dejaría ver, y la que solo está encima del centro de una terminal grande (con
        el indicador visible por debajo) no es la terminal (M80). Si no se distingue ninguna ventana, cuenta el indicador
        libre de la terminal de la app (ante la duda, es la terminal)."""
        front = self._front(lk)
        if front and TERM_TITLE.search(front.get("title") or ""):
            return True
        ts = self.ts() if hasattr(self, "ts") else {}
        box, photo = ts.get("box"), ts.get("photo")
        try:
            spot = photo.seen(lk["png"], box) if box and photo else None
        except (ValueError, cv2.error, TypeError, IndexError):
            spot = None
        if not spot or not front:
            return bool(spot)
        return front["box"][0] <= spot[0] <= front["box"][2] and front["box"][1] <= spot[1] <= front["box"][3]

    def _window(self, lk, items):
        """La caja de la ventana del `dins` del paso: None si no hay `dins`, False si esa ventana no se ve."""
        if not self.win:
            return None
        key = "window:" + self.win
        if key not in lk:
            try:
                lk[key] = gui.window(lk["png"], items, self.win) or False
            except (ValueError, cv2.error):
                lk[key] = False
        return lk[key]

    def _exact(self, lk):
        """(caja, renglones, ancho de celda, x de la primera columna) de la terminal de la app leída en esta mirada con
        las letras que ya ha aprendido (`glyphs.Reader`), o None: sin terminal localizada, en la consola de texto (que ya
        se lee exacta), en el ordenador o si aún no conoce esa letra. Los renglones son los de `Reader.read`."""
        if "exact" not in lk:
            lk["exact"] = None
            ts = self.ts() if hasattr(self, "_reader") and not self.on_pc() else {}
            if ts.get("box") and not ts.get("tty"):
                box = tuple(ts["box"])
                try:
                    reader = self._reader()
                    rows, cw = term._exact(reader, lk["png"], box)
                    x0 = reader.grid(lk["png"], box)["x0"] if rows and cw else 0
                except (ValueError, cv2.error, TypeError, IndexError, KeyError, OSError):
                    rows, cw, x0 = [], 0, 0
                if rows and cw:
                    lk["exact"] = (box, rows, cw, x0)
        return lk["exact"]

    def _exact_items(self, lk, items):
        """Los textos de la mirada con los renglones de la terminal que el lector exacto lee enteros (sin ninguna letra
        desconocida) en lugar de lo que leyó ahí el lector general, que confunde 8/B, 0/O, 1/l, los acentos… Solo para
        BUSCAR texto (`espera_text`, `si_veu`, `espera_no_text`): los clics siguen con el lector general."""
        ex = self._exact(lk)
        good = [r for r in (ex[1] if ex else []) if not r.get("unknown") and r["text"].strip()]
        if not good:
            return items
        cw = ex[2]

        def covered(it):
            cx, cy = it["x"] + it["w"] / 2, it["y"] + it["h"] / 2
            return any(r["y"] <= cy < r["y"] + r["h"] and r["x"] - cw <= cx <= r["x"] + (len(r["text"]) + 1) * cw for r in good)
        return [it for it in items if not covered(it)] + [
            {"text": r["text"], "x": float(r["x"]), "y": float(r["y"]), "w": float(len(r["text"]) * cw), "h": float(r["h"]),
             "score": 1.0, "exact": True} for r in good]

    def _hits(self, lk, items, text, strict=False, zone=None):
        """Los sitios donde sale `text` (sin lo contrario de lo pedido), del mejor al peor. Si hay varios buenos, van
        primero los de la ventana de delante: una terminal de detrás no gana a la ventana con la que se trabaja."""
        hits = [h for h in ocr.find_all(items, text, zone=zone, strict=strict) if h["rank"] < 5]
        front = self._front(lk) if zone is None and len(hits) > 1 else None
        if front:
            good = [h for h in hits if h["rank"] <= 2]
            hits = ([h for h in good if _in(h, front["box"])] + [h for h in good if not _in(h, front["box"])]
                    + [h for h in hits if h["rank"] > 2])
        self.vetoed_seen = []      # (lo descartado por eso, para el mensaje de `_not_loose`)
        if (self.__dict__.get("avoid") or {}).get(self.i):      # ahí ya se pulsó y salió algo que no tocaba (rectify.py)
            self.vetoed_seen = [h for h in hits if self.avoided(self.i, h)]
            hits = [h for h in hits if not self.avoided(self.i, h)]
        return hits

    def _seek(self, text, timeout, strict=False, skip_cmd=None, watch=True, turn0=0, firm=False, typed=(), exact=False):
        """Mira la pantalla hasta que sale `text`: (los sitios, la mirada, ¿la ventana del `dins` no se ve?). Entre intentos
        alterna `ocr.read` y `ocr.read_union`, y a partir del tercero aparta el ratón por si tapa el texto. Con `watch`,
        si la pantalla pide algo al alumno (contraseña, bloqueo, aviso de administrador) se le espera. Con `firm` (los pasos
        que hacen clic) no cuentan los aciertos flojos (`loose` de `ocr.find_all`): quedan en `self.loose_seen`. Con
        `exact` (solo para mirar), la terminal de la app se lee con sus letras aprendidas (`_exact_items`)."""
        m, end, turn, parked = self.machine(), time.time() + timeout, turn0, False
        self.loose_seen = []
        while True:
            if self._stop:
                raise core.Stopped()
            turn += 1
            if turn >= 3 and not parked and not self.on_pc():
                parked = True
                try:      # (R14) fuera de la ventana de delante: dentro, lo liso puede ser un botón con cartelito
                    png = self.look()["png"]
                    front = self._front({"png": png})
                    m.move(*(_calm_spots(png, [front["box"]] if front else []) or [gui.quiet_spot(png)])[0])
                except (ValueError, cv2.error):
                    pass
                self.sleep(0.3)
            lk = self.look(fresh=turn > 1)
            if watch and lk["state"].get("kind") != "desktop":
                lk = self.guard()
            items = lk["items"] if turn % 2 else self._union(lk)
            if exact:
                items = self._exact_items(lk, items)
            if skip_cmd:      # la orden recién escrita no cuenta: se ve en la terminal aunque no haya pasado nada
                items = [it for it in items if not vmlib.shows_command([it], skip_cmd)]
            if typed:         # ni las órdenes que ha tecleado la app en la terminal (`_typed_line`), con sus renglones
                wrapped = _wrapped(items, typed)      # de continuación si no caben en uno
                items = [it for it in items if id(it) not in wrapped and not _typed_line(it, text, typed)]
            zone = self._window(lk, items)
            hits = [] if zone is False else self._hits(lk, items, text, strict, zone)
            if firm:
                self.loose_seen = [h for h in hits if h.get("loose")] or self.loose_seen
                hits = [h for h in hits if not h.get("loose")]
            if hits or time.time() >= end:
                return hits, lk, zone is False
            self.sleep(0.4)

    def _pick(self, text, nth, timeout, strict=False, warn=False, skip_cmd=None, firm=False, exact=False):
        hits, _lk, lost = self._seek(text, timeout, strict, skip_cmd, firm=firm, exact=exact)
        if lost and not hits:
            self.fail_step(f"No veo la ventana «{self.win}».", motivo="sin_foco")
        same = sum(h["rank"] == hits[0]["rank"] for h in hits) if hits else 0
        if warn and nth == 1 and same > 1 and "|" not in text:
            self.note(f"«{text}» sale {same} veces en la pantalla; uso la primera.")
        self._last_hit = hits[nth - 1] if 0 < nth <= len(hits) else None      # (lo apunta la foto de `_press`)
        if self._last_hit and nth == 1 and same > 1 and "|" not in text:      # (rectify.py: otro igual de bueno, acierto flojo)
            self._last_hit = {**self._last_hit, "tie": True}
        return self._last_hit

    def _not_loose(self, text):
        """Si un paso que hace clic no ha visto `text` más que dentro de una frase, falla diciéndolo (sin pulsar ahí). Si
        lo que se ve ya se pulsó en este paso y abrió algo que no tocaba (vetado, rectify.py), nunca «No encuentro»."""
        vetoed = getattr(self, "vetoed_seen", None) or ()
        if vetoed:      # (rectify.py, J) el único que se ve tal cual es el que ya se pulsó
            self.vetoed(text)
        if any(not h.get("loose") for h in vetoed):
            # (J, MPR-12) lo que queda a la vista es PARECIDO (otro renglón con el texto dentro) y también se pulsó ya: un
            # fallo normal (el bueno puede estar más abajo en la lista: la escalera sigue buscando), pero que diga la verdad
            que = ((self.__dict__.get("_rect") or {}).get("first") or {}).get("what") or "algo que no tocaba"
            self.fail_step(f"Lo que veo parecido a «{text}» ya lo pulsé y abrió {que}: no lo vuelvo a pulsar.", motivo="no_encuentro")
        if getattr(self, "loose_seen", None):
            self.fail_step(f"No veo ningún «{text}» suelto; el único sitio donde sale es dentro de «{self.loose_seen[0]['text']}»: "
                           "no hago clic ahí. Puede que esté más arriba o más abajo en la lista; si de verdad es esa frase, "
                           "pon la frase entera en el paso.", motivo="no_encuentro")

    def _first(self, text, timeout, strict=False, watch=True):
        """El mejor sitio del texto o None; con `watch=False` no se espera al alumno (para las pantallas de inicio de sesión)."""
        return next(iter(self._seek(text, timeout, strict, watch=watch)[0]), None)

    def find(self, text, nth=1, timeout=6.0, strict=False):
        """El sitio del texto (el `hit` de `ocr.find`) o None. Busca dentro de la ventana del `dins` del paso y prefiere la
        de delante. Si la ventana del `dins` no se ve, falla el paso."""
        return self._pick(text, nth, timeout, strict)

    def locate(self, text, nth, timeout, warn=False, skip_cmd=None):
        """Espera a que el texto aparezca en la pantalla de la VM y devuelve dónde está (x, y), o None. Es para MIRAR
        (`espera_text`, `si_veu`): la terminal de la app se lee con sus letras aprendidas si ya las conoce."""
        hit = self._pick(text, nth, timeout, False, warn, skip_cmd, exact=True)
        return _spot(hit) if hit else None

    # ---------------------------------------------------------------- clics

    def _base(self, png):
        """Que `after_input` compare con esta captura y no con la última mirada (hecha con el ratón en otro sitio)."""
        old = self._looks.get(self.cur)
        lk = type(old)(old) if old is not None else {"vm": self.machine()}
        lk.update(png=png, t=time.time())
        self._looks[self.cur] = lk

    def _press(self, x, y, button=1, double=False, wait=4.0, guard=True):
        """UN clic y la espera a ver qué hace la pantalla: (efecto, captura de antes, captura de después). El ratón se pone
        encima antes de la foto de «antes», así el resaltado del botón no cuenta como efecto."""
        m = self.machine()
        if guard:      # (en la pantalla de inicio de sesión no: ahí `guard` esperaría al alumno)
            self.guard()
        self.last_point = (x, y)
        m.move(x, y)
        self.sleep(0.15)
        before = m.screenshot()
        self._base(before)
        self.snap_aim(png=before, pointer=(x, y), point=(x, y), hit=self._last_hit)      # (solo cuenta el primer clic del paso)
        m.click(x, y, button, double)
        after = self.after_input(limit=wait)
        return _effect(before, after, (x, y)), before, after

    def click(self, x, y, button=1, double=False, quiet=False, refind=None):
        """Hace clic y comprueba que la pantalla ha reaccionado. Si en 4 s no ha cambiado nada: vuelve a buscar el objetivo
        (`refind()` da su sitio de ahora o None) y solo si sigue en el mismo sitio mueve 3 px y repite UNA vez. Si ya no
        está o se ha movido, el clic se da por hecho: la pantalla tardó. (M89) Tampoco se repite si cambió algo junto al
        punto, aunque sea flojito (la fila resaltada: el programa va lento), ni antes de ~6 s de pantalla quieta: con el
        programa atascado, el segundo clic se queda en cola y cae DENTRO de lo que salga. Devuelve si ha reaccionado."""
        if any(math.hypot(x - b["x"], y - b["y"]) <= 20 for b in (self.__dict__.get("avoid") or {}).get(self.i, ())
               if b.get("x") is not None):
            self.fail_step("Ahí ya pulsé antes y salió algo que no tocaba: no vuelvo a pulsar ese sitio.", motivo="no_encuentro")
        m = self.machine()
        eff, before, after = self._press(x, y, button, double)
        if eff["changed"] or _reacted(before, after, (x, y)):
            return True
        if refind is not None:
            now = refind()
            if now is None or not _same_spot(_spot(now), (x, y)):
                return True
        end = time.time() + 2.0      # (los 4 s de `after_input` más estos: ~6 s quieta desde el clic)
        while True:
            if _reacted(before, m.screenshot(), (x, y)):      # reaccionó mientras se miraba
                return True
            if time.time() >= end:
                break
            self.sleep(0.5)
        e2, b2, a2 = self._press(x + 3, y + 3, button, double)
        if e2["changed"] or _reacted(b2, a2, (x + 3, y + 3)):
            return True
        if not quiet:
            self.note("He hecho clic pero la pantalla no ha cambiado.")
        return False

    def _wait_calm(self, still=1.5, limit=10.0):
        """Espera a que la pantalla lleve `still` segundos quieta (como mucho `limit`) y devuelve la captura."""
        m = self.machine()
        prev = m.screenshot()
        if not _is_image(prev):      # máquinas de mentira: nada que esperar
            return prev
        since, end = time.time(), time.time() + limit
        while time.time() < end and time.time() - since < still:
            self.sleep(0.3)
            cur = m.screenshot()
            if _effect(prev, cur)["changed"]:
                since = time.time()
            prev = cur
        self.screen = prev
        return prev

    # ---------------------------------------------------------------- iconos

    def park(self, keep_out=None, watch=None, shot=None):
        """Aparta el ratón a una zona vacía. Después de pulsar un icono, su cartelito («Papelera», «Propiedades»…) no debe
        salir en la captura ni hacer creer al paso siguiente que «ya ha salido el texto» que espera.
        (R14) Fuera de la ventana de delante (o de las cajas de `keep_out`) y de lo que parezca otra ventana, si se puede
        (`_calm_spots`); nunca en los bordes. Con `watch` (el recuadro que se va a capturar; True: la pantalla entera),
        después mira dos veces con ~1 s entre medias: si junto al ratón ha salido algo ahí (`_stirs`), lo lleva a otro sitio
        lejos del anterior, como mucho `QUIET_TRIES` sitios en total. `shot`: la captura de ahora, si ya se tiene."""
        m = self.machine()
        png = shot or m.screenshot()
        if keep_out is None:
            front = self._front({"png": png})
            keep_out = [front["box"]] if front else []
        spots = _calm_spots(png, keep_out)
        if not spots:
            try:
                spots = [gui.quiet_spot(png)]
            except Exception:  # noqa: BLE001
                spots = [(m.size()[0] * 0.5, m.size()[1] * 0.62)]
        box = tuple(watch) if watch not in (None, True) else None
        tried = []
        for x, y in spots:
            if any(abs(x - a) + abs(y - b) < 160 for a, b in tried):
                continue
            m.move(x, y)
            tried.append((x, y))
            if watch is None:
                self.sleep(0.5)
                return
            self.sleep(0.2)
            first = m.screenshot()
            self.sleep(1.0)
            later = m.screenshot()
            if not _stirs(png, first, later, (x, y), box) or len(tried) >= QUIET_TRIES:
                return
            self.say("Con el ratón quieto ahí sale un cartelito en lo que voy a capturar: lo aparto a otro sitio.", "info")
            png = later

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
        f = core.icon_file(desc + (" " + zone if zone else ""))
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
        self.guard()
        size = m.size()
        park = (size[0] * 0.5, size[1] * 0.62)
        m.move(*park)
        self.sleep(0.6)
        png = self.awake()
        self.screen = png
        boxes = icons.complete(vmlib.icon_boxes(png, ocr.read(png), limit=90))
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
        # (la capa de IA no se usa en las ventanas de este ordenador: la imagen no sale de aquí)
        n, who = (None, "en este ordenador no se usa la IA") if self.on_pc() else ai.find_icon(desc, vmlib.draw_marks(png, boxes), len(boxes), labels, self.review_brief(), self.hidden())
        if n:
            b = next(x for x in boxes if x["n"] == n)
            label = labels.get(n) or self.hover_label(b, m.screenshot(), park)
            # (P3) lo que ha elegido la IA es del registro, no de la tarjeta final del alumno
            self.note(f"IA ({who}): el icono «{desc}» es el número {n}" + (f", con rótulo «{label[:40]}»." if label else ", sin rótulo: repásalo."),
                      interno=True)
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

    # ---------------------------------------------------------------- pasos: clics

    def do_clic(self, a, st):
        fn = st["fn"]
        m = self.machine()
        w, h = m.size()
        x, y = w * core.num(a[0], 0) / 100, h * core.num(a[1], 0) / 100
        if fn == "mou":
            m.move(x, y)
        else:
            self.click(x, y, 2 if fn == "clic_dret" else 1, fn == "doble_clic")
        self.sleep(core.num(a[2], 1) if fn != "mou" else 0.3)

    do_doble_clic = do_clic_dret = do_mou = do_clic

    def do_clic_text(self, a, st):
        fn, text = st["fn"], a[0]
        nth = int(core.num(_arg(a, 1), 1))
        button, double = 2 if fn == "clic_dret_text" else 1, fn == "doble_clic_text"
        self.guard()
        hit = self._pick(text, nth, 15, warn=True, firm=True)
        if not hit:
            self._not_loose(text)
            self.fail_step(f"No encuentro el texto «{text}» en la pantalla de la VM.", motivo="no_encuentro")
        again = lambda k=nth: self._pick(text, k, 1.0, firm=True)  # noqa: E731
        if self.click(hit["x"], hit["y"], button, double, quiet=True, refind=again):
            return
        if _arg(a, 1):
            return self.note("He hecho clic pero la pantalla no ha cambiado.")
        # no ha pasado nada: si el texto sale más veces, el primero puede ser un título y el bueno otro
        for k in (2, 3):
            other = self._pick(text, k, 1.0, firm=True)
            if not other or _same_spot(_spot(other), _spot(hit)):
                return self.note("He hecho clic pero la pantalla no ha cambiado.")
            if self.click(other["x"], other["y"], button, double, quiet=True, refind=lambda k=k: self._pick(text, k, 1.0, firm=True)):
                if self.ai_acting():      # (A9) el clic lo pidió la IA, no el paso del alumno: nada que indicar en el paso
                    return self.note(f"«{text}» sale varias veces: el primero no hacía nada y he pulsado el {k}.º, que sí.")
                if self.notes and self.notes[-1]["i"] == self.i and self.notes[-1]["msg"].endswith("uso la primera."):
                    self.notes.pop()      # ese aviso ya no es verdad: al final se ha usado otra
                return self.note(f"«{text}» sale varias veces: el primero no hacía nada y he pulsado el {k}.º, que sí. "
                                 f"Para ir directo, indica cuál en el paso (clic_text \"{text}\" \"{k}\").")
        self.note(f"«{text}» sale varias veces y ninguno ha reaccionado al clic.")

    do_doble_clic_text = do_clic_dret_text = do_clic_text

    def do_clic_prop(self, a, st):
        where = SIDES.get(_arg(a, 1).strip().lower())
        if where not in ("sobre", "sota", "esquerra", "dreta"):
            self.fail_step(f"«{_arg(a, 1)}» no es un sitio: usa sobre, sota, esquerra o dreta.")
        self.guard()
        hit = self._pick(a[0], 1, 15, warn=True, firm=True)
        if not hit:
            self._not_loose(a[0])
            self.fail_step(f"No encuentro el texto «{a[0]}» en la pantalla de la VM.", motivo="no_encuentro")
        dist = core.num(_arg(a, 2), 0)
        x, y = gui.near(hit, where, int(dist) if dist else None)
        w, h = self.machine().size()
        if not (0 <= x < w and 0 <= y < h):
            self.fail_step(f"Junto a «{a[0]}» ({where}) ya no hay pantalla donde hacer clic.")
        self.click(x, y, refind=lambda: self.find(a[0], 1, 1.0))

    def do_clic_icona(self, a, st):
        fn = st["fn"]
        if fn == "clic_icona" and not a[1] and icons.window_key(a[0], self.machine().os_kind()):
            key = icons.window_key(a[0], self.machine().os_kind())
            lk = self.guard()
            if key.lower() == "alt+f4":      # sin ventana delante, Alt+F4 abre «Apagar» (Windows) o «Cerrar sesión» (XFCE)
                front, zone = self._front(lk), self._window(lk, lk["items"])
                fx, fy = ((front["box"][0] + front["box"][2]) / 2, (front["box"][1] + front["box"][3]) / 2) if front else (0, 0)
                if not front or zone is False or (zone and not (zone[0] <= fx <= zone[2] and zone[1] <= fy <= zone[3])):
                    return self.note(f"No veo {'la ventana «' + self.win + '» delante' if self.win else 'ninguna ventana delante'}: "
                                     f"no pulso {key} (sin ventana, abre el menú de apagar o de cerrar sesión). "
                                     "Si había que cerrar algo, puede que ya esté cerrado.")
            self.say(f"«{a[0]}» es un botón de ventana: uso el teclado ({key}), que actúa sobre la ventana de delante.")
            self.machine().key(key)
            self.after_input()
            return
        point = self.find_icon(a[0], a[1])
        if not point:
            seen = getattr(self, "icon_seen", [])
            raise core.con_motivo(vmlib.VMError(f"No encuentro el icono «{a[0]}»." + (" Rótulos que sí he leído: " + ", ".join(seen[:15]) + "." if seen else
                                                                     " No he podido leer ningún rótulo en esta pantalla.")), "no_encuentro")
        self.click(point[0], point[1], 2 if fn == "clic_dret_icona" else 1, fn == "doble_clic_icona")
        self.park()

    do_doble_clic_icona = do_clic_dret_icona = do_clic_icona

    # ---------------------------------------------------------------- pasos: abrir programas

    def _error_window(self, lk):
        """El texto de la ventana de error de Windows cuando la orden de Win+R no existe, o None."""
        hit = ocr.find(lk["items"], "Windows no puede encontrar|Windows cannot find|Windows no pot trobar")
        return hit["text"] if hit else None

    def _sight(self, hit, lk, pre, prog):
        """¿Este sitio de lo esperado es del programa recién lanzado? Sí si ahí la pantalla ha cambiado desde antes de
        lanzarlo (`pre`), o si está dentro de la ventana de delante y esta no es una terminal. Un texto que ya estaba fuera
        de la ventana de delante (el rótulo de un icono del escritorio, el panel, la terminal) no prueba nada."""
        if pre is None or _changed(pre, lk["png"], _box(hit, 3)) > 0.05:
            return True
        front = self._front(lk)
        return bool(front and _in(hit, front["box"]) and (TERM_PROG.search(prog) or not self._term_front(lk)))

    def _launched(self, prog, expect, admin, before=None, pre=None):
        """Después de lanzar un programa: espera a que se vea (`expect`; sin él, a que la pantalla se quede quieta), atiende
        el aviso de administrador y detecta el error de «Windows no puede encontrar…». `before`: la caja de la ventana de
        delante antes de lanzarlo (para saber si se ha abierto una ventana nueva aunque no se vea `expect`); `pre`: la
        captura de antes de lanzarlo (lo esperado que ya estaba ahí no cuenta: ver `_sight`)."""
        m = self.machine()
        self.after_input(limit=4.0)      # el cuadro de Ejecutar se va (o sale el aviso de administrador, que tarda en atenuar)
        if not expect:
            for _ in range(2 if admin else 1):
                self._wait_calm(2.0, 12)
                self.guard()
            lk = self.look(fresh=True)
            if self.os_kind() == "windows" and self._error_window(lk):
                m.key("escape")
                raise core.con_motivo(core.NoRetry(f"Windows no encuentra «{prog}»: mira cómo se escribe (o si está instalado)."), "orden_fallida")
            return
        end = time.time() + 40
        while True:
            self.guard()      # el aviso de administrador: lo acepta solo si toca; si pide contraseña, espera al alumno
            hits, lk, _lost = self._seek(expect, 1.0)
            if any(self._sight(h, lk, pre, prog) for h in hits):
                return
            if hits:      # solo lo que ya estaba: se espera un poco antes de volver a mirar
                self.sleep(0.5)
            if self.os_kind() == "windows" and self._error_window(self.look()):
                m.key("escape")
                raise core.con_motivo(core.NoRetry(f"Windows no encuentra «{prog}»: mira cómo se escribe (o si está instalado)."), "orden_fallida")
            if time.time() > end:
                front = self._front(self.look(fresh=True))
                if not front or _same_box(front["box"], before):
                    self.fail_step(f"He abierto «{prog}» pero en 40 s no veo «{expect}».", motivo="no_encuentro")
                self._opened = {"i": self.i, "prog": prog, "box": front["box"]}      # el reintento no lo vuelve a lanzar
                self._aim["ok"] = True      # (su ventana está: lo de dentro se busca ahora)
                return self._look_inside(prog, expect, front["box"])

    def _look_inside(self, prog, expect, box):
        """El programa se ha abierto (su ventana está delante) pero no se ve `expect`: suele ser otro apartado con la barra
        lateral desplazada. Se busca girando la rueda hacia arriba y hacia abajo encima de cada lista de la ventana y en sus
        paneles (`_list_spots`); si no sale, se dice la verdad (sin volver a lanzarlo)."""
        self.say(f"«{prog}» está abierto pero no veo «{expect}»: lo busco en las listas de su ventana.")
        if self._wheel_find(expect, (-1, 1), self._list_spots(box), turns=20):
            return
        self.fail_step(f"He abierto «{prog}», pero no veo «{expect}» en su ventana (puede que haya salido en otro apartado).", motivo="no_encuentro")

    def _listed(self, items, prog, height):
        """¿Entre los resultados del buscador de GNOME hay un programa? Sale su rótulo (cortado: «Configurac…») empezando por
        las mismas letras que lo tecleado. El primer renglón de arriba es el propio campo de búsqueda y no cuenta."""
        key = ocr.fold(prog)[:6]
        found = sorted((it for it in items if ocr.fold(it["text"]).startswith(key)), key=lambda it: it["y"])
        if found and found[0]["y"] < 0.15 * height:
            found = found[1:]
        return bool(found)

    def _typed_in_box(self, prog, hit, zone=None):
        """¿Se lee la orden entera en el cuadro de ejecutar (cerca de su rótulo `hit`)? Devuelve (sí/no, la mirada)."""
        lk = self.look(fresh=True)
        zone = zone or (hit["left"] - 400, hit["top"] - 160, hit["right"] + 400, hit["bottom"] + 160)
        near = sorted((it for it in lk["items"] if zone[0] <= it["x"] + it["w"] / 2 <= zone[2]
                       and zone[1] <= it["y"] + it["h"] / 2 <= zone[3]), key=lambda it: (round(it["y"] / 12), it["x"]))
        return ocr.fold(prog) in ocr.fold(" ".join(it["text"] for it in near)), lk

    def _keep_before(self, png):
        """Guarda la pantalla del momento del fallo antes de cerrar nada (la que se guarda al final ya no lo enseña)."""
        try:
            self.outdir.mkdir(parents=True, exist_ok=True)
            (self.outdir / f"fallo-paso-{self.i + 1}-antes.png").write_bytes(png)
        except Exception:  # noqa: BLE001
            pass

    def _run_box_gone(self, prog, boxes):
        """Tras el Intro en el cuadro de Alt+F2: si se ha ido, la orden se ha lanzado. Si sigue: con el aviso de que la orden
        no existe → NoRetry; sin aviso, el Intro se ha perdido y se pulsa UNA vez más (en el cuadro no hay nada más que
        pueda recibirlo). La foto del fallo se guarda antes de cerrar el cuadro."""
        m = self.machine()
        for again in (True, False):
            self.after_input(limit=3.0)
            if not self.find(boxes, 1, 1.0):
                return
            lk = self.look(fresh=True)
            error = ocr.find(lk["items"], RUN_FAIL)
            if again and not error:
                self.say(f"El cuadro sigue ahí sin ningún error: el Intro con «{prog}» no ha llegado, lo pulso otra vez.")
                m.enter()
                continue
            self._keep_before(lk["png"])
            m.key("escape")
            self.after_input(limit=2.0)
            if self.find(boxes, 1, 1.0):      # XFCE: se cierra la ventana del error y queda el buscador
                m.key("escape")
            if error:
                raise core.con_motivo(core.NoRetry(f"No he podido ejecutar «{prog}»: la orden no existe o no está instalada."), "orden_fallida")
            self.fail_step(f"He escrito «{prog}» y pulsado Intro dos veces, pero el cuadro «Ejecutar una orden» no lo ha lanzado.")

    def _win_enter_lost(self, prog):
        """Win+R: si tras el Intro el cuadro «Ejecutar» sigue con la orden escrita (y sin la ventana de error), el Intro se ha
        perdido: se pulsa UNA vez más. Se exige el rótulo del campo («Abrir:») con la orden a su derecha, para no pulsar
        Intro en otra ventana."""
        self.after_input(limit=3.0)
        hit = self.find("Abrir:|Open:|Obrir:", 1, 1.0, strict=True)
        if not hit:
            return
        typed, lk = self._typed_in_box(prog, hit, (hit["left"] - 10, hit["top"] - 14, hit["right"] + 520, hit["bottom"] + 14))
        if typed and not self._error_window(lk):
            self.say(f"El cuadro «Ejecutar» sigue con «{prog}» escrito: el Intro no ha llegado, lo pulso otra vez.")
            self.machine().enter()

    def do_obre(self, a, st):
        self._open(a, st, False)

    def do_obre_admin(self, a, st):
        if self.os_kind() != "windows":
            raise core.NoRetry("obre_admin solo vale en Windows: en Linux usa sudo en la terminal.")
        self._open(a, st, True)

    def _open(self, a, st, admin):
        m = self.machine()
        if getattr(m, "host", False):
            raise core.NoRetry("En este ordenador la app no abre programas: ábrelo tú (pon antes un paso manual).")
        prog, expect = a[0], _arg(a, 1)
        self._aim = {"i": self.i, "prog": prog, "ok": False}      # adónde van las teclas de los pasos de detrás (`keys_aim`)
        self.guard()
        lk = self.look()
        front = self._front(lk) if expect else None
        if front and self._is_open(lk, front, prog, expect):      # su VENTANA, no un texto suelto (el rótulo de un icono…)
            self._aim["ok"] = True
            return self.say(f"La ventana de «{prog}» ya está delante: no la abro otra vez.")
        before = front["box"] if front else None
        memo = getattr(self, "_opened", None)
        if expect and memo and (memo["i"], memo["prog"]) == (self.i, prog) and _same_box(before, memo["box"]):
            self.say(f"La ventana de «{prog}» sigue delante (de la vez anterior): no lo abro otra vez.")
            self._aim["ok"] = True
            return self._look_inside(prog, expect, before)
        pre = lk["png"]
        if self.os_kind() == "windows":
            m.key("super+r")
            if not self.find(RUN_WIN, 1, 6):
                self.fail_step("No ha salido el cuadro «Ejecutar» de Windows; no escribo nada para no teclear donde no toca.", motivo="sin_foco")
            self.type(prog)
            if admin:
                m.key("ctrl+shift+enter")
            else:
                m.enter()
                self._win_enter_lost(prog)
        elif _command(prog):
            m.key("alt+f2")
            boxes = RUN_GNOME + "|" + RUN_XFCE
            hit = self.find(boxes, 1, 6)
            if not hit:
                m.key("escape")
                self.fail_step("No ha salido el cuadro «Ejecutar una orden» (Alt+F2); no escribo nada para no teclear donde no toca.", motivo="sin_foco")
            self.type(prog)
            self.after_input(limit=2.0)
            if not self._typed_in_box(prog, hit)[0]:      # falta alguna letra: se borra y se teclea otra vez (una sola)
                m.key("ctrl+a")
                self.type(prog)
                self.after_input(limit=2.0)
            m.enter()
            self._run_box_gone(prog, boxes)
        else:
            m.key("super")
            self.after_input(limit=4.0)
            self.type(prog)
            self._wait_calm(1.0, 3.5)      # los resultados del buscador tardan en salir
            lk = self.look(fresh=True)
            if not self._listed(lk["items"], prog, m.size()[1]):
                m.key("escape")
                m.key("escape")
                raise core.con_motivo(core.NoRetry(f"En el buscador no sale ningún programa llamado «{prog}»: no pulso Intro porque buscaría en "
                                   "internet. Mira el nombre (o usa la orden, como `gnome-control-center`)."), "no_encuentro")
            m.enter()
        self._launched(prog, expect, admin, before, pre)
        self._aim["ok"] = True

    def _is_open(self, lk, front, prog, expect):
        """¿La ventana de delante ya es la del programa? Su título lleva el nombre del programa o lo esperado, y lo esperado
        se ve en ella. Una terminal delante no vale (salvo si lo que se abre es una terminal): en su título y en lo que ha
        escrito puede salir cualquier palabra."""
        if not TERM_PROG.search(prog) and self._term_front(lk):
            return False
        if not _titled(front["title"], _names(prog, expect)):
            return False
        return _titled(front["title"], expect.split("|")) or bool(self._hits(lk, lk["items"], expect, zone=front["box"]))

    def keys_aim(self, fn, key):
        """Antes de un `tecleja` o un `tecla` (lo llama el motor): ¿el teclado está donde lo quiere el guion? Si lo último
        que se quiso fue una ventana (un `obre`, un clic, un campo…): con el `obre` sin abrir y su ventana sin verse, no se
        teclea nada (lo dice y lo salta el motor, como con un programa de la terminal que no se abrió); con la terminal
        delante, el paso falla sin teclear: ahí lo tecleado se ejecutaría. Las teclas de moverse entre ventanas (Alt+Tab,
        Super, Escape…) van siempre, y tras `terminal` o `executa` el teclado es de la terminal."""
        if fn not in ("tecleja", "tecla") or self.on_pc() or (fn == "tecla" and MOVE_KEYS.fullmatch(key.replace(" ", ""))):
            return
        done = self.__dict__.get("done_steps") or ()
        j = next((j for j in range(min(self.i, len(self.steps)) - 1, -1, -1) if self.steps[j]["fn"] not in KEEP_KEYS
                  and not (self.steps[j].get("c") and j not in done)), None)      # (un plan B que no corrió no cuenta)
        if j is None or self.steps[j]["fn"] not in TO_WINDOW:
            return
        st, aim = self.steps[j], self.__dict__.get("_aim")
        prog = aim["prog"] if aim and aim["i"] == j else (st["a"][0] if st["fn"] in ("obre", "obre_admin") else "")
        if prog and TERM_PROG.search(prog):
            return      # lo que se abrió ES una terminal
        lk = self.look(fresh=True)
        front = self._front(lk)
        if aim and aim["i"] == j and not aim["ok"]:
            if not (front and _titled(front["title"], _names(prog, _arg(st["a"], 1))) and not self._term_front(lk)):      # (ni a mano)
                self._dead = self.__dict__.get("_dead") or prog
                return
        p = self.last_point
        box = (self.ts() if hasattr(self, "ts") else {}).get("box")
        if st["fn"] not in ("obre", "obre_admin") and p and box and box[0] <= p[0] <= box[2] and box[1] <= p[1] <= box[3]:
            return      # el último clic fue dentro de la terminal: el teclado es suyo
        if self._term_front(lk):
            where = f"la ventana de «{prog}»" if prog else (f"la ventana «{st['w']}»" if st.get("w") else "la ventana del paso "
                                                                                                         f"{j + 1}")
            self.fail_step(f"Delante está la terminal, no {where}: no tecleo ahí.", motivo="sin_foco")

    # ---------------------------------------------------------------- pasos: campos y casillas

    def _candidates(self, label, nth, timeout=12):
        """Los sitios de la etiqueta entre los que elegir (solo el n-ésimo si se dice cuál) y la mirada."""
        self.guard()
        hits, lk, lost = self._seek(label, timeout, firm=True)
        if lost and not hits:
            self.fail_step(f"No veo la ventana «{self.win}».", motivo="sin_foco")
        if not hits:
            self._not_loose(label)
            self.fail_step(f"No encuentro la etiqueta «{label}» en la pantalla de la VM.", motivo="no_encuentro")
        if nth:
            if nth > len(hits):
                self.fail_step(f"«{label}» sale {len(hits)} veces y se pide la {nth}.ª.")
            hits = hits[nth - 1:nth]
        return hits, lk

    def _read_field(self, png, point, hit):
        """Lo que se lee en el campo donde se acaba de escribir (una franja a su alrededor)."""
        hh = max(14, int(hit["h"]))
        items = ocr.read(png, zone=(max(0, point[0] - 46), max(0, point[1] - hh), point[0] + 420, point[1] + hh))
        return items

    def _shows(self, items, value):
        shown = " ".join(it["text"] for it in items)
        fv, fs = ocr.fold(value), ocr.fold(shown)
        return bool(ocr.find(items, value) or fv in fs or (len(fs) >= 6 and fs in fv)), shown

    def _type_ip(self, value):
        """Campo de dirección IP de Windows: son cuatro casillas. Se va al final de la última, se borra todo hacia atrás
        (el retroceso salta de casilla en casilla) y se escribe desde la primera."""
        m = self.machine()
        for _ in range(16):
            m.key("right")
        for _ in range(20):
            m.key("backspace")
        self.sleep(0.2)
        parts = value.strip().split(".")
        for k, part in enumerate(parts):
            self.type(part)
            if k < 3 and len(part) < 3:      # con tres cifras Windows ya salta solo a la casilla siguiente
                self.type(".")
            self.sleep(0.15)

    def do_omple(self, a, st):
        label, value = a[0], a[1]
        side = _arg(a, 2).strip().lower()
        where = SIDES.get(side) if side else "auto"
        if where not in ("auto", "dreta", "sota", "dins"):
            self.fail_step(f"«{_arg(a, 2)}» no es un sitio: usa dreta, sota o dins.")
        hits, lk = self._candidates(label, int(core.num(_arg(a, 3), 0)))
        pick = None
        for h in hits:      # de las veces que sale la etiqueta, la primera que tiene un campo
            point = gui.field(lk["png"], h, where)
            if point:
                pick = h, point
                break
        if not pick:
            self.fail_step(f"No veo dónde escribir junto a «{label}».", motivo="no_encuentro")
        hit, point = pick
        m = self.machine()
        is_ip = self.os_kind() == "windows" and re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", value.strip()) is not None
        shown = " ".join(it["text"] for it in self._read_field(lk["png"], point, hit)) if is_ip else ""
        control = is_ip and shown.count(".") >= 2 and re.fullmatch(r"[\d\s.,:·]*", shown) is not None      # cuatro casillas
        self._last_hit = hit
        self.snap_aim(field={"point": point, "h": hit["h"], "secret": bool(SECRET.search(label))})
        eff, _before, _after = self._press(point[0], point[1], wait=1.0)
        if eff["changed"] and not eff["near"]:
            self.fail_step(f"Al hacer clic en el campo de «{label}» ha cambiado otra cosa de la pantalla: no escribo nada.", motivo="tapado")
        for attempt in (0, 1):
            if control:
                self._type_ip(value)
            else:
                m.key("ctrl+a")
                self.sleep(0.2)
                m.release_keys()
                missing = m.type(value, slow=bool(attempt) or len(value) > 60) if value else m.key("backspace")
                if missing:
                    self.say("No he podido escribir estos caracteres: " + " ".join(sorted(set(missing))), "warn")
            png = self.after_input(limit=2.0)
            if SECRET.search(label) or not value:      # una contraseña se ve como puntos: no hay nada que leer
                return
            ok, shown = self._shows(self._read_field(png, point, hit), value)
            if ok:
                return
            if is_ip and not control and not attempt:
                control = True      # era el campo de cuatro casillas: se vuelve a escribir casilla a casilla
        if re.search(r"\w", shown):
            self.fail_step(f"He escrito «{value}» en «{label}» pero el campo dice «{shown[:40]}».")
        self.note(f"No he podido comprobar que «{value}» ha quedado escrito en «{label}»: repásalo.")

    def _set_toggle(self, label, hit, ctl, want):
        """Pone una casilla, opción o interruptor como se pide, con UN solo clic: antes de pulsar mira cómo está y después
        comprueba que ha quedado así."""
        names = {"check": "casilla", "radio": "opción", "switch": "interruptor"}
        what, now = names[ctl["kind"]], ctl["state"]
        if now is want:
            return self.say(f"La {what} «{label}» ya estaba {'marcada' if now else 'desmarcada'}: no la toco.", "info")
        if ctl["kind"] == "radio" and not want:
            self.fail_step(f"Una opción no se puede desmarcar: marca otra en su lugar (la de «{label}» está elegida).")
        if now is None:
            self.note(f"No distingo si la {what} «{label}» está marcada; la pulso una vez. Repásala.")
        self._last_hit = hit
        eff, before, after = self._press(ctl["x"], ctl["y"], wait=3.0)
        try:
            new = gui.toggle(after, hit)
        except (ValueError, cv2.error):
            new = None
        if new and new["state"] is not None:
            if new["state"] is not want:
                self.fail_step(f"He pulsado la {what} «{label}» pero sigue {'desmarcada' if want else 'marcada'}: "
                               "puede estar bloqueada o no ser la que buscaba.")
        elif _changed(before, after, ctl["box"]) < 0.02 and not eff["big"]:
            self.note(f"He hecho clic en la {what} «{label}» pero no ha cambiado (puede estar bloqueada). Repásala.")

    def do_marca(self, a, st):
        label, want, nth = a[0], st["fn"] == "marca", int(core.num(_arg(a, 1), 0))
        hits, lk = self._candidates(label, nth)
        found = [(h, gui.toggle(lk["png"], h)) for h in hits]
        found = [(h, c) for h, c in found if c]
        if not found:
            self.fail_step(f"No veo ninguna casilla, opción ni interruptor junto a «{label}».", motivo="no_encuentro")
        if not nth and len(found) > 1 and found[0][0]["rank"] == found[1][0]["rank"]:
            self.note(f"«{label}» sale {len(found)} veces: uso la primera. Para elegir, indica cuál en el paso.")
        self._set_toggle(label, *found[0], want)

    do_desmarca = do_marca

    def do_marca_cella(self, a, st):
        row, col, want = a[0], a[1], st["fn"] == "marca_cella"
        self.guard()
        hrow, hcol = self.find(row, 1, 12), self.find(col, 1, 6)
        if not hrow or not hcol:
            self.fail_step(f"No encuentro «{row if not hrow else col}» en la pantalla de la VM.", motivo="no_encuentro")
        lk = self.look()
        point = gui.cell(lk["items"], hrow, hcol)
        if not point:
            self.fail_step(f"«{col}» no está encima de «{row}»: no sé dónde está la casilla.")
        x, y = point
        spot = {"x": x, "y": y, "left": x, "right": x, "top": y - 8, "bottom": y + 8, "h": 16}
        ctl = gui.toggle(lk["png"], spot)
        if not ctl:
            self.fail_step(f"No veo ninguna casilla en el cruce de «{row}» y «{col}».", motivo="no_encuentro")
        self._set_toggle(f"{row} · {col}", spot, ctl, want)

    do_desmarca_cella = do_marca_cella

    def do_tria(self, a, st):
        label, option = a[0], a[1]
        hits, lk = self._candidates(label, 0)
        hit = hits[0]
        point = gui.field(lk["png"], hit, "auto")
        if not point:
            self.fail_step(f"No veo el desplegable junto a «{label}».", motivo="no_encuentro")
        here = [_spot(h) for h in ocr.find_all(lk["items"], option) if h["rank"] < 5]      # lo que ya se ve elegido
        self._last_hit = hit
        self._press(point[0], point[1], wait=3.0)
        hits2, lk2, _lost = self._seek(option, 3.0, strict=True)
        new = [h for h in hits2 if not any(_same_spot(_spot(h), p) for p in here)]
        m = self.machine()
        if new:
            self.click(new[0]["x"], new[0]["y"])
        elif here and hits2:
            m.key("escape")
            self.after_input(limit=2.0)
            return self.say(f"«{label}» ya estaba en «{option}»: no cambio nada.")
        else:
            self.say(f"No veo «{option}» en la lista: tecleo sus primeras letras.")
            m.release_keys()
            m.type(option[:4])
            m.enter()
            self.after_input(limit=3.0)
        png = self._wait_calm(0.8, 4)
        ok, shown = self._shows(self._read_field(png, point, hit), option)
        if not ok:
            if re.search(r"\w", shown):
                self.fail_step(f"He elegido «{option}» en «{label}» pero el desplegable dice «{shown[:40]}».")
            self.note(f"No he podido comprobar que «{option}» ha quedado elegido en «{label}»: repásalo.")

    # ---------------------------------------------------------------- pasos: rueda y esperas

    def _wheel_box(self):
        """La caja sobre la que girar la rueda: la ventana del `dins`, la de delante o None (la pantalla entera)."""
        lk = self.look()
        box = self._window(lk, lk["items"]) if self.win else None
        front = self._front(lk)
        return box or (front["box"] if front else None)

    def _wheel_spot(self):
        """Dónde poner el ratón para girar la rueda: en la ventana del `dins`, en la de delante o donde se hizo el último clic."""
        box = self._wheel_box()
        if box:
            return (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
        w, h = self.machine().size()
        return self.last_point or (w // 2, h // 2)

    def _clicked_in(self, box):
        """El sitio del último clic si cae dentro de la caja (o de la pantalla, sin caja), o None."""
        p = self.last_point
        if not p:
            return None
        box = box or (0, 0, *self.machine().size())
        return p if box[0] <= p[0] <= box[2] and box[1] <= p[1] <= box[3] else None

    def _wheel_spots(self):
        """Dónde probar la rueda, por orden: donde fue el último clic (si cae en la ventana: la lista con la que se trabaja)
        y luego las listas que se ven en la ventana y sus paneles (`_list_spots`)."""
        box = self._wheel_box()
        return self._list_spots(box, [p for p in (self._clicked_in(box),) if p])

    def _list_spots(self, box, out=None):
        """Dónde girar la rueda dentro de `box` (o de la pantalla), detrás de los sitios de `out`: encima de cada lista que
        se ve, de izquierda a derecha (una columna de tres renglones o más que empiezan a la misma x, ± 8 px; el sitio, a
        unos 40 px de su borde izquierdo y a la altura de su renglón del medio), y al final el centro, un cuarto y tres
        cuartos del ancho. Así el primer sitio no cae en la raya entre una barra lateral estrecha y el panel."""
        x0, y0, x1, y1 = box or (0, 0, *self.machine().size())
        out, cols = list(out or ()), []
        for it in sorted(self.look()["items"], key=lambda t: t["x"]):
            if len(it["text"].strip()) >= 2 and x0 <= it["x"] + it["w"] / 2 <= x1 and y0 <= it["y"] + it["h"] / 2 <= y1:
                col = next((c for c in cols if abs(c[0]["x"] - it["x"]) <= 8), None)
                cols.append([it]) if col is None else col.append(it)
        for col in sorted((c for c in cols if len(c) >= 3), key=lambda c: c[0]["x"]):
            mid = sorted(col, key=lambda t: t["y"])[len(col) // 2]
            p = (int(mid["x"] + min(40, mid["w"] / 2)), int(mid["y"] + mid["h"] / 2))
            if not any(abs(p[0] - q[0]) < 60 for q in out):
                out.append(p)
        for x in ((x0 + x1) // 2, x0 + (x1 - x0) // 4, x0 + 3 * (x1 - x0) // 4):
            if not any(abs(x - q[0]) < (x1 - x0) // 8 for q in out):
                out.append((x, (y0 + y1) // 2))
        return out

    def _way(self, word):
        """+1 hacia abajo, -1 hacia arriba (lista cerrada: «subir» no puede acabar bajando)."""
        w = word.strip().lower()
        if w in UP:
            return -1
        if w in DOWN or not w:
            return 1
        self.fail_step(f"«{word}» no es una dirección: usa avall o amunt.")

    def _wheel(self, way, notches, spot=None):
        """Gira la rueda (sobre `spot` o la ventana de delante) y dice si la pantalla ha cambiado."""
        m = self.machine()
        x, y = spot or self._wheel_spot()
        before = m.screenshot()
        self.snap_aim(wheel=(x, y, way * notches))
        m.scroll(x, y, way * notches)
        return _effect(before, self.after_input(limit=2.0), (x, y))["changed"]

    def _wheel_find(self, text, ways, spots, turns=40):
        """Gira la rueda en cada sitio (y en cada sentido) hasta ver `text`, volviendo a mirar tras cada giro: True si sale.
        En cada sitio se para al llegar al final (la pantalla ya no se mueve) o a las `turns` vueltas. Si en un sitio la
        pantalla no se mueve a la primera, antes de darlo por «al final» se prueba UNA vez 30 px más adentro (el ratón
        podía estar en la raya entre dos paneles)."""
        for spot in spots:
            nudged = False
            for way in ways:
                for k in range(turns):
                    moved = self._wheel(way, 5, spot)
                    if self.find(text, 1, 0.5 if moved else 1.0):
                        return True
                    if not moved and k == 0 and not nudged:
                        nudged, spot = True, (spot[0] + 30, spot[1])
                        moved = self._wheel(way, 5, spot)
                        if self.find(text, 1, 0.5 if moved else 1.0):
                            return True
                    if not moved:
                        break
        return False

    def do_roda(self, a, st):
        self.guard()
        way, notches = self._way(a[0]), int(core.num(_arg(a, 1), 3))
        if self._wheel(way, notches):
            return
        spot = self._clicked_in(self._wheel_box())      # la lista del último clic puede no estar en el centro de la ventana
        if spot and not _same_spot(spot, self._wheel_spot(), 40) and self._wheel(way, notches, spot):
            return
        self.note("He movido la rueda pero la pantalla no ha cambiado: puede que la lista ya estuviera al final o que el ratón no estuviera encima.")

    def do_roda_fins(self, a, st):
        """Gira hasta ver el texto: primero donde fue el último clic (la lista con la que se trabaja) y, si al llegar al final
        no ha salido, en los otros paneles de la ventana (una barra lateral y su panel de contenido giran por separado)."""
        way = self._way(_arg(a, 1, "avall"))
        self.guard()
        if self.find(a[0], 1, 0.5):
            return
        spots = self._wheel_spots()
        if self._wheel_find(a[0], (way,), spots):
            return
        self.fail_step(f"He llegado al final de la lista y no sale «{a[0]}»" +
                       (f" (he probado la rueda en {len(spots)} sitios de la ventana)." if len(spots) > 1 else "."), motivo="no_encuentro")

    def do_espera_text(self, a, st):
        self._sin_orden(f"que salga «{a[0][:60]}»")
        self.guard()
        prev = self.steps[self.i - 1] if 0 < self.i < len(self.steps) else {}
        cmd = (self.last_out or {}).get("cmd") if prev.get("fn") == "executa" else None      # (la orden tecleada no cuenta)
        if not self.locate(a[0], 1, core.num(a[1], 60), skip_cmd=cmd if cmd and len(cmd) > 8 else None):
            self.fail_step(f"He esperado y no aparece «{a[0]}» en la pantalla de la VM.", motivo="no_encuentro")

    def do_espera_no_text(self, a, st):
        """Espera a que el texto DEJE de verse: hacen falta dos miradas seguidas (con las dos lecturas) sin verlo, porque
        el lector se deja textos a veces."""
        end, gone, turn = time.time() + core.num(_arg(a, 1), 60), 0, 0
        self.guard()
        typed = self._typed_cmds()
        while True:
            hits, _lk, _lost = self._seek(a[0], 0, turn0=turn, typed=typed, exact=True)
            turn += 1
            gone = 0 if hits else gone + 1
            if gone >= 2:
                return
            if time.time() >= end:
                self.fail_step(f"«{a[0]}» sigue en la pantalla después de esperar {core.num(_arg(a, 1), 60):g} s.")
            self.sleep(0.6)

    def _typed_cmds(self):
        """Las órdenes que la app ha tecleado en la terminal en esta práctica (hasta este paso), con sus variables puestas."""
        out = [(self.last_out or {}).get("cmd") or ""]
        for st in self.steps[:self.i]:
            if st["fn"] in ("executa", "executa_tot", "executa_error", "repeteix_fins") and st.get("a"):
                try:
                    out.append(self.subst(st["a"][0]))
                except Exception:  # noqa: BLE001
                    out.append(st["a"][0] or "")
        return [c for c in dict.fromkeys(out) if c.strip()]

    def do_espera_calma(self, a, st):
        self._wait_calm(1.5, core.num(_arg(a, 0), 10))

    # ---------------------------------------------------------------- pasos: cambio de sesión

    def _not_student(self, user):
        """`sessio` es para usuarios que crea la práctica: nunca para la cuenta del alumno (su contraseña la escribe él)."""
        mine = self.card().get("user")
        if mine and ocr.fold(user) == ocr.fold(mine):
            self.fail_step(f"«{user}» es tu cuenta: sessio solo vale para usuarios creados por la práctica. "
                           "Para volver a tu sesión usa sessio_alumne.")

    def _menu(self, m):
        """GNOME: abre el menú del sistema (esquina de arriba a la derecha) y pulsa el último botón redondo de la primera fila
        (el apagado; el penúltimo es el candado y BLOQUEA: jamás se pulsa). Si no sale lo esperado, nada de clics a ciegas."""
        w, _h = m.size()
        self._press(w - 52, 16, wait=3.0)
        if not self.find(PANEL, 1, 6):
            return False
        lk = self.look(fresh=True)
        panel = ocr.find(lk["items"], PANEL)
        if not panel:
            return False
        boxes = [b for b in vmlib.icon_boxes(lk["png"], lk["items"], limit=90)
                 if 30 <= b["w"] <= 60 and abs(b["w"] - b["h"]) <= 3 and b["y"] < panel["y"] and b["x"] > w * 0.5]
        rows = {}
        for b in boxes:
            rows.setdefault(round(b["y"] / 8), []).append(b)
        row = min((r for r in rows.values() if len(r) >= 3), key=lambda r: r[0]["y"], default=None)
        if not row:
            return False
        last = max(row, key=lambda b: b["x"])
        self._press(last["x"] + last["w"] / 2, last["y"] + last["h"] / 2, wait=3.0)
        return bool(self.find("Apagar|Power Off|Apaga", 1, 6))

    def _give_up(self, m, why):
        m.key("escape")
        m.key("escape")
        raise core.con_motivo(core.NoRetry(f"No he podido cambiar de usuario en esta máquina ({why}); hazlo tú en la máquina y pulsa "
                           "«Ya lo he hecho yo, seguir»."), "no_encuentro")

    def _signin(self, m, timeout=40):
        """Espera a la pantalla de inicio de sesión (con la lista de usuarios); si sale la cortina, la quita con un clic."""
        end, clicked = time.time() + timeout, False
        while time.time() < end:
            lk = self.look(fresh=True)
            kind = lk["state"]["kind"]
            if kind == "login":
                return lk
            if kind == "curtain" and not clicked:
                clicked = True
                w, h = m.size()
                m.click(w // 2, h // 2)
            self.sleep(1.5)
        return None

    def _pick_user(self, m, user, strict=True):
        """Hace clic en el usuario de la lista de la izquierda (buscado con texto estricto: «adminanna» no es «Anna»). Si no se
        ve, gira la rueda sobre la lista, hasta 6 veces."""
        w, h = m.size()
        for turn in range(7):
            lk = self.look(fresh=True)
            hits = ocr.find_all(lk["items"], user, zone=(0, 0, int(w * 0.4), h), strict=strict)
            hits = [x for x in hits if x["rank"] < 5]
            if hits:
                self._press(hits[0]["x"], hits[0]["y"], wait=3.0, guard=False)
                return True
            if turn < 6:
                m.scroll(w * 0.2, h * 0.5, 3)
                self.after_input(limit=1.5)
        return False

    def _taskbar(self, lk):
        """¿Se ve la barra de tareas de Windows (con la hora abajo a la derecha)?"""
        w, h = self.machine().size()
        return any(re.match(r"\d{1,2}[:.]\d{2}", it["text"].strip()) and it["y"] > 0.9 * h and it["x"] > 0.7 * w for it in lk["items"])

    def _enter(self, m, user, password):
        """Teclea la contraseña en la pantalla de inicio de sesión (UN solo intento: las cuentas se bloquean) y espera al
        escritorio: un primer inicio tarda minutos."""
        who = self._chosen(user)
        if who is not True:      # el clic no ha llegado: la contraseña iría a la cuenta de otro (y las cuentas se bloquean)
            self._give_up(m, f"he elegido a «{user}» pero la pantalla sigue con " + (f"«{who}»" if who else "otro usuario"))
        end = time.time() + 10
        while time.time() < end:
            lk = self.look(fresh=True)
            field = ocr.find(lk["items"], "Contraseña|Password|Contrasenya|Clau")
            if field:
                break
            self.sleep(1)
        else:
            self.fail_step(f"No sale el campo de la contraseña de «{user}» en la pantalla de inicio; hazlo a mano.", motivo="no_encuentro")
        point = lk["state"].get("field")
        if point:
            self._press(point[0], point[1], wait=1.0, guard=False)
        m.release_keys()
        m.type(password)
        m.enter()
        start, still, prev = time.time(), 0, None
        wait = ("boot", "login", "lock", "curtain")
        while time.time() - start < 300:
            lk = self.guard(allow=wait)
            kind = lk["state"]["kind"]
            if kind in ("login", "lock") and time.time() - start > 12:
                self.fail_step(f"La contraseña de «{user}» no ha servido (hago un solo intento para no bloquear la cuenta). "
                               "Mira la contraseña y entra a mano.", motivo="de_alumno")
            quiet = not _is_image(lk["png"]) or (prev is not None and not _effect(prev, lk["png"])["changed"])
            still = still + 1 if kind == "desktop" and self._taskbar(lk) and quiet else 0
            prev = lk["png"]
            if still >= 2:
                return
            self.sleep(2)
        self.fail_step(f"«{user}» no llega a entrar en 5 minutos; mira la máquina.", motivo="no_responde")

    def do_sessio(self, a, st):
        user, password = a[0], a[1]
        kind, m = self.os_kind(), self.machine()
        if self.on_pc() or kind not in ("windows", "linux"):
            raise core.NoRetry("sessio aún no sabe cambiar de usuario en este sistema; hazlo a mano.")
        self._not_student(user)
        self.guard()
        self._leave(m, kind, False)
        if not self._pick_user(m, user):
            self._give_up(m, f"no veo a «{user}» en la pantalla de inicio")
        self._enter(m, user, password)

    def _chosen(self, user, timeout=8):
        """¿La pantalla de inicio enseña elegido a `user` (el nombre en grande encima del campo)? True, o el nombre que se
        ve (None si no se lee ninguno) cuando en `timeout` segundos no ha cambiado a ese usuario."""
        end, who = time.time() + timeout, None
        while True:
            who = (self.look(fresh=True)["state"].get("detail") or {}).get("user") or who
            if who and ocr.same(who, user):
                return True
            if time.time() > end:
                return who
            self.sleep(1)

    def do_sessio_alumne(self, a, st):
        kind, m = self.os_kind(), self.machine()
        if self.on_pc() or kind not in ("windows", "linux"):
            raise core.NoRetry("sessio_alumne aún no sabe cambiar de usuario en este sistema; hazlo a mano.")
        mine = self.card().get("user") or ""
        self.guard()
        self._leave(m, kind, True)
        if mine and self._pick_user(m, mine):
            self.wait_student("Escribe tu contraseña en la máquina para volver a tu sesión.")
        else:
            self.wait_student("Elige tu usuario y escribe tu contraseña en la máquina para volver a tu sesión.")

    def _leave(self, m, kind, close):
        """Sale de la sesión de ahora hasta la pantalla de inicio: Windows, `tsdiscon` (deja abierta la sesión) o `logoff`
        (la cierra) con Win+R, y si no cambia nada, Ctrl+Alt+Supr; GNOME, por el menú del sistema."""
        if kind == "windows":
            m.key("super+r")
            if not self.find(RUN_WIN, 1, 6):
                self.fail_step("No ha salido el cuadro «Ejecutar» de Windows; no escribo nada para no teclear donde no toca.", motivo="sin_foco")
            self.type("logoff" if close else "tsdiscon", enter=True)
            for _ in range(8):
                self.sleep(1)
                if self.look(fresh=True)["state"]["kind"] != "desktop":
                    break
            else:
                cad = getattr(m, "cad", None)
                cad() if cad else m.key("ctrl+alt+supr")
                hit = self._first("Cerrar sesión|Sign out|Tanca la sessió" if close else "Cambiar de usuario|Switch user|Canviar d'usuari",
                                  6, watch=False)
                if not hit:
                    self._give_up(m, "no sale el menú de Ctrl+Alt+Supr")
                self._press(hit["x"], hit["y"], wait=3.0, guard=False)
        elif not self._menu(m):
            self._give_up(m, "el menú del sistema no es el esperado")
        else:
            hit = self.find("Cerrar sesión|Log Out|Tanca la sessió" if close else "Cambiar de usuario|Switch User|Canviar d'usuari", 1, 4,
                            strict=True)
            if not hit:
                self._give_up(m, "no sale esa opción en el menú")
            self._press(hit["x"], hit["y"], wait=3.0)
            if close:      # pide confirmación: el botón «Cerrar sesión» es el de más abajo
                again = [h for h in self._seek("Cerrar sesión|Log Out|Tanca la sessió", 4, True)[0]]
                if again:
                    last = max(again, key=lambda h: h["y"])
                    self._press(last["x"], last["y"], wait=3.0)
        if self._signin(m) is None:
            self._give_up(m, "no llega la pantalla de inicio de sesión")

    # ---------------------------------------------------------------- pasos: capturas

    def do_ressalta(self, a, st):
        self.marks.append(a[0])

    def shot(self, png, text, tty=None):
        """Guarda la captura y la apunta en el documento. `tty` ({"png", "lines", "boxes"}): la pantalla de una consola de
        texto sin ventanas, sus renglones y sus recuadros; con eso se guarda recortada a lo escrito (las comparaciones
        se siguen haciendo con la pantalla entera)."""
        self.snap_cut()      # lo capturado ya está en el documento: no se deshace nada de antes
        if vmlib.is_blank(png):
            self.note(f"La captura {self.n + 1} ha salido en negro o vacía.")
        elif self.last_png and vmlib.same_screen(self.last_png, png):
            if self._acted_since_shot():
                self.note(f"La captura {self.n + 1} es igual que la anterior: puede que el paso de en medio no hiciera nada.")
            else:      # (HR-4) sin ningún paso que actúe en medio: solo al registro, no es un aviso ni una duda
                self.say(f"La captura {self.n + 1} repite la anterior.")
        self.outdir.mkdir(parents=True, exist_ok=True)
        path = self.outdir / f"captura-{self.n + 1}.png"
        saved = png
        if tty:
            try:
                saved = report.tidy_console(tty["png"], tty["lines"], tty["boxes"])
            except Exception:      # dejarla bonita nunca puede costar la captura
                saved = png
        path.write_bytes(saved)      # (si no se puede guardar, ni se numera ni cuenta como la anterior)
        self.last_png, self._shot_at = png, self.i
        self.n += 1
        self.add("p", text)
        self.add("img", str(path))
        self.say(f"Captura {self.n} guardada", "ok")

    def _acted_since_shot(self):
        """¿Desde la captura anterior ha habido algún paso que actúa en la máquina (no está en `NO_CHANGE`)? Si no se sabe
        dónde fue la anterior, si es del mismo paso (las páginas de `executa_tot`) o se ha vuelto atrás, sí: el aviso de
        siempre."""
        k = getattr(self, "_shot_at", None)
        if k is None or not k < self.i <= len(self.steps):
            return True
        return any(st.get("fn") not in NO_CHANGE for st in self.steps[k + 1:self.i])

    def _grab(self, crop):
        """La captura limpia: pantalla quieta, sin cartelitos del ratón, sin bloqueo delante, con los recuadros de `ressalta`
        y recortada como se pide. Devuelve (png, textos de la pantalla, la mirada)."""
        m = self.machine()
        self.settle(8)
        if not self.on_pc():
            self._clear_view(crop)
        lk = self.guard()
        png, items = lk["png"], lk["items"]
        zone = self._window(lk, items) or None
        boxes = []
        for text in self.marks:
            hit = next(iter(self._hits(lk, items, text, False, zone)), None)
            if hit:
                boxes.append(_box(hit))
            else:
                self.note(f"No he encontrado «{text}» para recuadrarlo en la captura {self.n + 1}.")
        tty = None if self.on_pc() else glyphs.console_text(lk["png"])
        if not self.marks:      # nadie ha pedido recuadro: se recuadra lo que han comprobado los `ha_de_sortir`
            boxes = self._evidence_boxes(lk, items, zone, tty)
        if boxes:
            png = report.highlight(png, boxes)
        box = None
        if crop == "finestra" and not self.on_pc():
            # (en este ordenador la «máquina» ya es solo la ventana del aparato: no hay pantalla entera ni ventana de
            # delante que distinguir, así que ni se intenta ni se avisa de algo que no es verdad)
            front = self._front(lk)
            box = front["box"] if front else None
            if not box:
                self.note("No distingo la ventana de delante: capturo la pantalla entera.")
        elif crop == "terminal":
            box = self.ts().get("box") or self._scan(lk["png"])[0]      # (sin órdenes antes: se busca en la captura)
            if not box:
                self.note("No sé dónde está la terminal: capturo la pantalla entera.")
        # una consola de texto sin ventanas (un servidor) y nada que recortar: al documento irá lo escrito, no la pantalla
        # entera en negro con cuatro renglones arriba (salvo que se pida «tot»). Se apunta aquí y lo hace `shot`.
        self._console_shot = {"png": lk["png"], "lines": tty, "boxes": boxes} if tty is not None and crop != "tot" else None
        # la ventana, justa (con margen se ve una tira de lo de detrás); la terminal, con un poco de su propio fondo
        return (report.crop(png, box, pad=0 if crop == "finestra" else 4) if box else png), items, lk

    def _evidence_boxes(self, lk, items, zone, tty):
        """Los recuadros que nadie ha pedido: el dato que comprobó cada `ha_de_sortir` desde la captura anterior (lo que
        demuestra el apartado), hasta tres, del más reciente al más antiguo. En una consola de texto (`tty`: sus
        renglones) se busca exacto en lo que contesta la máquina; en una ventana, solo si el texto se ve tal cual: un
        recuadro en mal sitio es peor que ninguno. Lo que ya no está en la pantalla no se recuadra ni se avisa."""
        out = []
        rows = report.console_rows(tty) if tty is not None else None
        for text in reversed(self.__dict__.get("evidence") or []):
            if tty is not None:
                box = report.console_find(tty, text, rows)
            else:
                hits = [h for h in self._hits(lk, items, text, True, zone) if h["rank"] <= 2 and not h.get("loose")]
                box = _box(max(hits, key=lambda h: h["top"])) if hits else None
            if box and box not in out:
                out.append(box)
            if len(out) >= 3:
                break
        return out

    def _clear_view(self, crop):
        """(R14) Antes de la captura limpia, el ratón fuera de lo que se va a capturar (la ventana de delante con
        «finestra», la terminal con «terminal»; si es la pantalla entera, fuera de la ventana de delante) y sin nada que
        haya salido por tenerlo encima: `park` con ese recuadro vigilado."""
        lk = {"png": self.machine().screenshot()}
        front = self._front(lk)
        box = None
        if crop == "finestra":
            box = front["box"] if front else None
        elif crop == "terminal":
            box = self.ts().get("box")
        keep = [b for b in (box, front["box"] if front else None) if b]
        self.park(keep_out=keep, watch=tuple(box) if box else True, shot=lk["png"])

    def _screen_text(self, items, lk=None):
        """El texto de la pantalla para la IA, renglón a renglón. Una consola de texto va tal cual y la terminal de la app,
        si se lee con sus letras aprendidas, con sus espacios del principio (el lector general los pierde)."""
        lines = dict.get(lk, "lines") if lk is not None else None
        if lines is not None:
            return "\n".join(line.rstrip() for line in lines if line.strip())
        ex = self._exact(lk) if lk is not None else None
        if not ex:
            return "\n".join(r["text"] for r in ocr.rows(items))
        (x0, y0, x1, y1), rows, cw, gx = ex
        out = [it for it in items if not (x0 <= it["x"] + it["w"] / 2 <= x1 and y0 <= it["y"] + it["h"] / 2 <= y1)]
        mine = []
        for r in rows:
            text = r["text"]
            if r.get("unknown"):      # lo que no conoce, con lo que lee ahí el lector general
                seen = " ".join(it["text"] for it in items if r["y"] <= it["y"] + it["h"] / 2 < r["y"] + r["h"]
                                and x0 <= it["x"] + it["w"] / 2 <= x1)
                text = term._merge(text, seen) if seen.strip() else text.replace(glyphs.UNKNOWN, "?")
            mine.append(" " * max(0, round((r["x"] - gx) / cw)) + text)
        head = "\n".join(r["text"] for r in ocr.rows(out))
        return (head + "\n" if head else "") + "Terminal (texto exacto, con sus espacios):\n" + "\n".join(mine)

    def _sees(self, what, png, items, lk=None):
        """Si la revisión con IA está activada: ¿se ve en la captura lo que dice el primer argumento? (respuesta, confianza),
        o ("", 0.0) si no se pregunta. Qué hacer con un «no» seguro lo decide quien llama (`do_captura_vm`)."""
        if not what or not self.verifier or self.verifier.off or self.on_pc():
            return "", 0.0
        rows = self._screen_text(items, lk)
        answer, conf, _who = ai.check(f"¿Se ve esto en la imagen?: {what}", "Se ve claramente lo que se pide",
                                      "No se ve, o se ve otra cosa", rows, png, self.hidden(), brief=self.review_brief())
        return answer, conf

    def _sin_orden(self, what):
        """(encargo «preguntas», C) Lo que mira la pantalla justo detrás de una orden que no se ha hecho (no se tecleó, falló,
        se canceló, se quedó preguntando) no vale: falla diciendo de qué paso depende (`TermSteps._sin_su_orden`)."""
        check = getattr(self, "_sin_su_orden", None)
        if check:
            check(what)

    def do_captura_vm(self, a, st):
        self._sin_orden(f"la captura «{a[1][:60] if len(a) > 1 else a[0][:60]}»")
        crop = _arg(a, 2).strip().lower()
        why = f"la captura no parece enseñar «{a[0][:80]}»"
        try:
            png, items, lk = self._grab(crop)
            # en «parar y preguntarte» no se deshace nada (`misstep_now` no actúa): se pregunta una sola vez, al final
            ask = self.onfail == "ask"
            answer, conf = ("", 0.0) if ask else self._sees(a[0], png, items, lk)
            # (D4) la acción de antes abrió algo que no tocaba: se vuelve atrás ANTES de guardarla y antes de mandarla al
            # revisor por tandas (si no, su veredicto de una captura descartada quedaría en el resumen final)
            if answer == "no" and conf >= 0.8 and self.misstep_now(why):
                raise core.Misstep(self._misstep["k"], why)
            again = self.review_capture(png, a[1])
            if again:      # el alumno ha tocado algo: la captura buena es la de ahora
                png, items, lk = self._grab(crop)
            if again or ask:
                answer, conf = self._sees(a[0], png, items, lk)
        finally:
            self.marks, self.evidence = [], []
        if answer == "no" and conf >= 0.9:      # (un aviso que asusta: solo si la IA está muy segura)
            if getattr(self, "hazlo_tu", True):
                self.note(f"La captura {self.n + 1} no parece enseñar «{a[0][:80]}»: repásala.")      # (se guarda: el alumno decide)
            else:
                # el Asistente (práctica real del 25-12: una captura VACÍA acabó en el documento y la tarea dijo «hecho»):
                # nadie la va a repasar a mano, así que queda como paso sin comprobar; el final lo dice y una ronda la repite
                self.doubt(f"La captura {self.n + 1} no enseña «{a[0][:80]}»: en la pantalla no se ve. Hay que hacer antes "
                           "la orden que lo enseña y repetir la captura.")
        self.shot(png, a[1], tty=getattr(self, "_console_shot", None))

    def do_captura(self, a, st):
        self.machine()
        if self.automatico():      # («auto», «ia», el Asistente) sin preguntas: se captura lo que hay y se deja apuntado
            self.settle(6)
            ans = None
            self.note(f"Captura hecha sin preguntarte («{a[0][:80]}»): comprueba en el documento que enseña lo que toca.")
        else:
            ans = self.ask("captura", a[0]) or {}
        png = base64.b64decode(ans["image"]) if isinstance(ans, dict) and ans.get("image") else self.machine().screenshot()
        self.shot(png, a[1])
