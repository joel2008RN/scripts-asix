"""La terminal: dónde está, qué espera, qué se ha tecleado y qué ha contestado la última orden.

Partes, de arriba abajo:
- el rectángulo de la terminal (`area`): todo se lee SOLO ahí dentro, nunca a todo lo ancho de la pantalla;
- sus últimos renglones (`tail`) y qué espera (`is_prompt`, `prompt_row`, `waiting`, `noise`, `dirty`);
- la «foto» del indicador (`Photo`): saber en milisegundos, sin leer, que el indicador ha vuelto;
- lo tecleado antes del Intro (`typed`) y la salida de la orden (`output`, `ERRORS`, `expected`);
- las órdenes (`stays_open`, `is_pager`, `asks_sudo`, `restarts`, `cisco_next`) y leer un dato (`pick`).
En la consola de texto de Linux se lee EXACTO con `glyphs.console_text`; con un `glyphs.Reader` que ya conoce las
letras, también; si no, con el lector (`ocr.read_line`, renglón a renglón).
"""
import difflib
import functools
import re
import shlex
import unicodedata

import cv2
import numpy as np

import glyphs
import ocr

INK = 40           # un píxel con tinta se aparta al menos esto (0-255) del color de fondo
MATCH = 0.92       # parecido mínimo de la foto del indicador
MIN_H = 120        # alto mínimo (px) del interior de una terminal: menos es una fila de una lista, no una terminal

# ---------------------------------------------------------------- imágenes


@functools.lru_cache(maxsize=4)
def _img(png):
    """La captura en color (BGR) y en gris; se guardan las últimas (antes y después de cada paso)."""
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    return img, cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


@functools.lru_cache(maxsize=4)
def _console(png):
    return glyphs.console_text(png)


def _bg(gray):
    """El color de fondo de un trozo en gris: el valor más repetido."""
    return int(np.bincount(gray.ravel(), minlength=256).argmax())


def _runs(flags, gap=1):
    """Tramos seguidos de True [(inicio, fin incluido)], uniendo huecos de hasta `gap`."""
    idx = np.where(flags)[0]
    if not len(idx):
        return []
    out, start = [], int(idx[0])
    for a, b in zip(idx, idx[1:]):
        if b - a > gap + 1:
            out.append((start, int(a)))
            start = int(b)
    out.append((start, int(idx[-1])))
    return out


# ---------------------------------------------------------------- el rectángulo de la terminal


def _fill(img, seed, tol=8, body=False):
    """(rectángulo, máscara) del fondo liso que contiene `seed`: filas y columnas con al menos el 30 % de relleno
    alrededor del punto. Rectángulo None si sale menor de 200×30.
    Con `body`, si el punto ha caído en un saliente estrecho del mismo color, vale el cuerpo ancho del relleno: en
    el Terminal de Windows 11 la pestaña activa es del color del fondo de la terminal y va pegada a él, y la primera
    semilla de la rejilla cae siempre en ella (visto de verdad: no se reconocía ninguna terminal en Windows 11)."""
    h, w = img.shape[:2]
    mask = np.zeros((h + 2, w + 2), np.uint8)
    cv2.floodFill(img, mask, seed, (0, 0, 0), (tol,) * 3, (tol,) * 3,
                  4 | cv2.FLOODFILL_FIXED_RANGE | cv2.FLOODFILL_MASK_ONLY | (255 << 8))
    m = mask[1:-1, 1:-1] > 0
    rows, cols = m.sum(axis=1), m.sum(axis=0)

    def run(ok, at):
        a = b = at
        while a > 0 and ok[a - 1]:
            a -= 1
        while b < len(ok) - 1 and ok[b + 1]:
            b += 1
        return a, b
    okr, okc = rows >= max(8, 0.3 * rows.max()), cols >= max(8, 0.3 * cols.max())
    sx, sy = seed
    # (con la letra al 150 % la pestaña es tan ancha que sus filas cuentan como llenas: si el tramo del punto no llega a
    # la fila más rellena, el punto también está en el saliente)
    off = body and rows.max() and not okr[min(sy, int(rows.argmax())):max(sy, int(rows.argmax())) + 1].all()
    if not okr[sy] or not okc[sx] or off:
        if not body or not rows.max():
            return None, m
        sy = int(rows.argmax())                         # la fila más rellena y, de ella, la columna más rellena
        xs = np.where(m[sy])[0]
        sx = int(xs[np.argmax(cols[xs])])
        if not okc[sx]:
            return None, m
    (y0, y1), (x0, x1) = run(okr, sy), run(okc, sx)
    if body:      # y sin las filas de arriba que son solo la pestaña (el relleno no llega ni a la mitad del ancho)
        def wide(y):
            xs = np.flatnonzero(m[y, x0:x1 + 1])
            return len(xs) and xs[-1] - xs[0] >= 0.6 * (x1 - x0)
        while y0 < sy and not wide(y0):
            y0 += 1
    if x1 - x0 < 200 or y1 - y0 < 30:
        return None, m
    return (int(x0), int(y0), int(x1) + 1, int(y1) + 1), m


def _texty(m, box):
    """¿Hay dentro renglones de texto que empiezan alineados a la izquierda? (`m` = el relleno del fondo)."""
    x0, y0, x1, y1 = box
    ink = ~m[y0:y1, x0:x1]
    starts = []
    for a, b in _runs(ink.sum(axis=1) >= 2):
        if b - a > max(40, m.shape[0] // 32):            # un dibujo grande (un icono, una foto), no un renglón (con la
            continue                                     # pantalla al doble, un renglón con el cursor mide 41 px)
        cols = np.where(ink[a:b + 1].any(axis=0))[0]
        starts.append(int(cols[0]))
    if not starts:
        return False
    common = max(set(starts), key=lambda s: sum(abs(s - t) <= 2 for t in starts))
    return common <= max(40, 0.08 * (x1 - x0))


def area(png, hint=None, os_kind="linux"):
    """El rectángulo (x0, y0, x1, y1) del interior de la terminal. Consola de texto: la pantalla entera. Con `hint`
    (un punto de dentro, p. ej. donde se vio el indicador), el fondo liso que lo contiene; sin él, la mayor zona de
    fondo liso (oscuro o claro) con renglones de texto alineados a la izquierda. None si no se ve ninguna.
    Una zona de menos de `MIN_H` px de alto (una fila de una lista) no cuenta. Fuera de un aparato Cisco (`os_kind`),
    un renglón con la forma «nombre>» no basta para elegirla (ver `cisco_only`)."""
    img, gray = _img(png)
    h, w = gray.shape
    if _console(png) is not None:
        return (0, 0, w, h)
    if hint is not None:
        x, y = int(min(max(hint[0], 0), w - 1)), int(min(max(hint[1], 0), h - 1))
        # el punto puede caer sobre una letra: se arranca del píxel de fondo (el color más repetido) más cercano
        x0, y0 = max(0, x - 30), max(0, y - 12)
        patch = gray[y0:y + 13, x0:x + 31]
        ys, xs = np.where(patch == _bg(patch))
        k = int(np.argmin((xs + x0 - x) ** 2 + (ys + y0 - y) ** 2))
        box = _fill(img, (int(xs[k] + x0), int(ys[k] + y0)))[0]
        return box if box and box[3] - box[1] >= MIN_H else None
    # fondos lisos: píxeles iguales a todos sus vecinos de 5×5; se rellena desde una rejilla de semillas
    flat = (cv2.dilate(gray, np.ones((5, 5), np.uint8)) - cv2.erode(gray, np.ones((5, 5), np.uint8))) <= 1
    seen, found = np.zeros_like(flat), []
    for y in range(8, h - 8, 16):
        for x in range(8, w - 8, 16):
            if not flat[y, x] or seen[y, x]:
                continue
            box, m = _fill(img, (x, y), body=True)
            seen |= m
            if box and box[3] - box[1] >= MIN_H and _texty(m, box):      # (una fila de una lista no es una terminal)
                found.append(box)
    found.sort(key=_size, reverse=True)
    # una ventana con texto no siempre es una terminal (el Explorador, Configuración): gana la mayor cuyo último
    # renglón es un indicador o una petición conocida; si ninguna lo tiene, la mayor
    for box in found[:6]:
        last = next((t for t in (_read_band(png, b) for b in _bands(png, box)[-2:][::-1]) if not _empty(t)), "")
        shape = _split(_bare(last)) and (os_kind == "cisco" or not cisco_only(last))
        if shape or _ask(last) or _KALI_HEAD.match(_bare(last)):
            return box
    if os_kind == "windows":
        # el escritorio de Windows, liso y con las etiquetas de sus iconos alineadas a la izquierda, parece un fondo con
        # renglones; pero empieza en la esquina de arriba a la izquierda, y una ventana no (lleva su barra de título),
        # salvo a pantalla completa. Por eso solo se descarta aquí, sin indicador a la vista: una ventana maximizada
        # con el tema claro (la barra de las pestañas, del color del fondo, va dentro) también empieza en la esquina y
        # acaba en la barra de tareas, como el escritorio, pero lleva su indicador
        found = [b for b in found if not (b[0] <= 2 and b[1] <= 2 and (b[2] - b[0] < 0.9 * w or b[3] < h - 8))]
    return found[0] if found else None


def _size(box):
    return (box[2] - box[0]) * (box[3] - box[1])


# ---------------------------------------------------------------- renglones


def _unbar(ink):
    """La tinta sin las rayas verticales que no son letras (la barrita de desplazamiento de GNOME, la de Windows, un
    borde de ventana): hasta 8 columnas de ancho con tinta seguida en vertical más de 2 renglones y medio, pegadas al
    borde derecho (a menos de 24 px) o, si no, sin ninguna otra tinta a menos de 30 px a su izquierda y sin nada pegado
    a los lados (las rayas «│ ├ └» de `tree` o de una tabla llevan sus brazos y texto al lado: se quedan)."""
    h, w = ink.shape
    tall = sorted(b - a + 1 for a, b in _runs(ink.sum(axis=1) >= 2, gap=0) if b - a >= 4)
    size = max(40, int(2.5 * tall[len(tall) // 2])) | 1 if tall else 41      # (impar: la apertura no se corre)
    if h < size:
        return ink
    vert = cv2.morphologyEx(ink.astype(np.uint8), cv2.MORPH_OPEN, np.ones((size, 1), np.uint8)) > 0
    out = None
    for a, b in _runs(vert.any(axis=0), gap=0):
        if b - a + 1 > 8:
            continue
        for ya, yb in _runs(vert[:, a:b + 1].any(axis=1), gap=0):
            near = ink[ya:yb + 1, max(0, a - 30):max(0, a - 2)].any() or ink[ya:yb + 1, b + 1:b + 3].any() or \
                ink[ya:yb + 1, max(0, a - 2):a].any()
            if w - 1 - b < 24 or not near:
                out = ink.copy() if out is None else out
                out[ya:yb + 1, a:b + 1] = False
    return ink if out is None else out


CORNER = 16        # lado (px) del cuadro de cada esquina donde se buscan las motas de una ventana de esquinas redondas


def _uncorner(ink):
    """La tinta sin las motas de las esquinas. En Windows 11 las ventanas tienen las esquinas redondeadas: en las del
    rectángulo de la terminal asoman el borde de la ventana y lo que haya detrás. Son manchas que caben en un cuadro
    de `CORNER` px y tocan a la vez los dos lados del rectángulo que forman esa esquina; una letra no toca los dos.
    (Leídas como un renglón más, el último, tapaban el indicador: «no he conseguido abrir una terminal».)"""
    h, w = ink.shape
    if h < 3 * CORNER or w < 3 * CORNER:
        return ink
    out = None
    for top in (True, False):
        for left in (True, False):
            ys = slice(0, CORNER) if top else slice(h - CORNER, h)
            xs = slice(0, CORNER) if left else slice(w - CORNER, w)
            patch = ink[ys, xs]
            if not patch.any():
                continue
            n, lab = cv2.connectedComponents(patch.astype(np.uint8), connectivity=8)
            edge_y, far_y = (0, CORNER - 1) if top else (CORNER - 1, 0)       # la fila pegada al lado y la de dentro
            edge_x, far_x = (0, CORNER - 1) if left else (CORNER - 1, 0)
            for k in range(1, n):
                blob = lab == k
                if blob[edge_y].any() and blob[:, edge_x].any() and not blob[far_y].any() and not blob[:, far_x].any():
                    out = ink.copy() if out is None else out
                    out[ys, xs][blob] = False
    return ink if out is None else out


def _bands(png, box, raw=False, light=False):
    """Los renglones con tinta dentro de `box`, por proyección horizontal: [(y0, y1, x0, x1)] (y1, x1 incluidos).
    Lo que no es texto de la consola no cuenta (salvo con `raw`): la marca de agua de Windows sin activar (`_mark`) y,
    debajo de todo, renglones sueltos que empiezan muy a la derecha lejos de lo demás (un aviso flotante).
    Con `light`, la tinta es lo más claro que el fondo de SU alrededor, no que un único fondo para todo `box` (la letra
    clara de la marca de agua sobre media esquina negra y media del color del escritorio); sin las manchas gruesas,
    que no son letra (el pico donde acaba una barra clara)."""
    x0, y0, x1, y1 = box
    g = _img(png)[1][y0:y1, x0:x1]
    if light:
        ink = (g.astype(np.int16) - cv2.medianBlur(np.ascontiguousarray(g), 21) > INK).astype(np.uint8)
        thick = cv2.dilate(cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)), np.ones((3, 3), np.uint8))
        ink = (ink > 0) & (thick == 0)
    else:
        ink = np.abs(g.astype(np.int16) - _bg(g)) > INK
    ink[:, ink.mean(axis=0) > 0.8] = False             # rayas verticales (un borde, la barra de desplazamiento)
    ink = _unbar(_uncorner(ink))
    mark = None if raw else _mark(png)
    if mark:
        ink[max(0, mark[1] - y0):max(0, mark[3] - y0), max(0, mark[0] - x0):max(0, mark[2] - x0)] = False
    prof = ink.sum(axis=1)
    runs = []
    for a, b in _runs(prof >= 2, gap=0):
        # dos renglones unidos por una raya fina (los «┌» y «└» del indicador de Kali): se cortan donde casi no hay tinta
        parts = [(a + p, a + q) for p, q in _runs(prof[a:b + 1] > max(3, 0.05 * prof[a:b + 1].max()), gap=0)] or [(a, b)]
        merged = [parts[0]]
        for p in parts[1:]:
            if p[1] - p[0] < 3 or merged[-1][1] - merged[-1][0] < 3:
                merged[-1] = (merged[-1][0], p[1])       # un trozo de 1-3 px es un acento o un rabo, no un renglón
            else:
                merged.append(p)
        runs += merged
    k = 0
    while k < len(runs):                                 # una raya de 1-3 px suelta (la «_» de «a~b_c-d» por debajo
        a, b = runs[k]                                   # de su renglón, un acento por encima) no es un renglón: va
        if b - a < 3 and len(runs) > 1:                  # con el renglón más cercano, si está a 3 px o menos
            up = a - runs[k - 1][1] if k else 99
            down = runs[k + 1][0] - b if k + 1 < len(runs) else 99
            if min(up, down) <= 4:
                j = k - 1 if up <= down else k + 1
                runs[j] = (min(runs[j][0], a), max(runs[j][1], b))
                del runs[k]
                continue
        k += 1
    tall = sorted(b - a + 1 for a, b in runs if b - a >= 4)
    pitch = tall[len(tall) // 2] if tall else 0
    out = []
    for a, b in runs:
        parts = round((b - a + 1) / pitch) if pitch and b - a + 1 > 1.7 * pitch else 1
        for k in range(parts):                          # dos renglones pegados: se parten en trozos iguales
            pa, pb = a + (b - a + 1) * k // parts, a + (b - a + 1) * (k + 1) // parts - 1
            cols = np.where(ink[pa:pb + 1].any(axis=0))[0]
            out.append((pa + y0, pb + y0, int(cols[0]) + x0, int(cols[-1]) + x0))
    if raw or not pitch:
        return out
    # un renglón de la consola empieza en su margen izquierdo: los últimos renglones que empiezan pasado el 40 % del
    # ancho y quedan muy por debajo de lo demás (3 renglones vacíos o más) son algo pintado encima, no la consola
    k = len(out)
    while k > 1 and out[k - 1][2] - x0 > 0.4 * (x1 - x0):
        k -= 1
    if 0 < k < len(out) and out[k][0] - out[k - 1][1] >= 3 * pitch:
        out = out[:k]
    return out


# la marca de agua de Windows sin activar («Activar Windows» / «Activate Windows» / «Activa el Windows» y debajo
# «Ve a Configuración para activar Windows.»): se pinta ENCIMA de todo, abajo a la derecha de la pantalla
_MARK_WORDS = (ocr.fold("activ"), ocr.fold("ndows"))


@functools.lru_cache(maxsize=4)
def _mark(png):
    """El rectángulo (x0, y0, x1, y1) de la marca de agua de Windows en la pantalla, o None. Se busca solo en la
    esquina de abajo a la derecha (encima de la barra de tareas): un renglón que empieza dentro de la esquina (no es
    la cola de un renglón más largo) y lee «activ…» o «…ndows»; con él, los renglones que empiezan a su misma altura
    de columna justo encima y debajo (el lector a veces lee mal uno de los dos). La letra se busca clara sobre lo que
    tenga debajo (`light`): una ventana puede cruzar la esquina y dejarla media negra y media del escritorio."""
    h, w = _img(png)[1].shape
    corner = (max(0, w - 360), max(0, h - 140), w, max(1, h - 40))
    if corner[2] - corner[0] < 100 or corner[3] - corner[1] < 40:
        return None
    bands = [b for b in _bands(png, corner, raw=True, light=True)
             if b[2] - corner[0] >= 6 and 6 <= b[1] - b[0] + 1 <= 30]
    hits = [b for b in bands if any(m in ocr.fold(_read_band(png, b)) for m in _MARK_WORDS)]
    if not hits:
        return None
    keep = [b for b in bands if any(abs(b[2] - c[2]) <= 8 and abs(b[0] - c[0]) <= 40 for c in hits)]
    return (min(b[2] for b in keep) - 3, min(b[0] for b in keep) - 3, max(b[3] for b in keep) + 4,
            max(b[1] for b in keep) + 4)


def _read_band(png, band, scale=None):
    """El renglón leído con el lector de pantalla. Las columnas separadas por un hueco ancho (más de unas 3 celdas:
    `ip -br addr`, `dir`) se leen cada una por su lado y se juntan con un espacio: leído de una vez, el lector se come
    los huecos («eth0UP22.22.22.101/24»). Un quinto número en `band`: nada desde esa x (el cursor de detrás)."""
    y0, y1, x0, x1 = band[:4]
    stop = band[4] if len(band) > 4 else None
    scale = scale or (2 if y1 - y0 < 24 else 1)
    g = _img(png)[1][y0:y1 + 1, x0:x1 + 1]
    cols = (np.abs(g.astype(np.int16) - _bg(g)) > INK).any(axis=0) if g.size else np.zeros(0, bool)
    parts = _runs(cols, gap=max(12, int(1.5 * (y1 - y0 + 1))))
    right = stop or x1 + 3      # (hasta el cursor, sin él: el margen ayuda al lector, que si no lee «cd ..» como «cd .:»)
    if len(parts) < 2:
        return ocr.read_line(png, (x0 - 2, y0 - 2, right, y1 + 3), scale)[0]
    return " ".join(t for t in (ocr.read_line(png, (x0 + a - 2, y0 - 2, min(x0 + b + 3, right), y1 + 3), scale)[0]
                                for a, b in parts) if t.strip())


_CURSOR = "_~.-|□■▮▌█▁I"


def _bare(text):
    """El renglón sin el cursor (o su resto mal leído) pegado al final, y sin signos «anchos» del lector."""
    t, cur = unicodedata.normalize("NFKC", text).strip(), "[" + re.escape(_CURSOR) + "]"
    # (una «~» detrás de «:» es la carpeta de casa, como en el título «alumne@pc: ~», no el cursor)
    t = re.sub(r"(?<=[$#>\]?])\s?" + cur + "$|(?<=:)\\s?" + cur.replace("~", "") + "$", "", t)
    return re.sub(r"(:[~/]\S*[sS5])\s?" + cur + "$", r"\1", t).strip()     # «anna@anna:~S_»


def _empty(text):
    """Un renglón que solo es el cursor."""
    return not text.strip() or all(c in _CURSOR + " " for c in text.strip())


def _typed_end(png, band, bar=True):
    """zsh pinta a la derecha del cursor, en gris apagado, el resto de una orden del historial («who» + «ami && …»):
    eso no está tecleado. Si en el renglón hay un bloque de cursor (relleno, del alto del renglón; puede llevar una
    letra oscura dentro) y todo lo que hay a su derecha es mucho más apagado (menos del 60 % del contraste de lo de su
    izquierda), devuelve (x donde acaba lo tecleado, x donde empieza lo que no lo es); si no, None. Sin el cursor (en
    su parpadeo) no se corta nada: PowerShell pinta en gris los parámetros tecleados («-Force»).
    Con `bar`, también el cursor de raya (`_bar_cursor`, el del Terminal de Windows 11): lo de antes de la raya es lo
    tecleado y desde ella no hay nada (leída, la raya era una letra más: «ipconfigl», «cd .:»)."""
    y0, y1, x0, x1 = band
    h = y1 - y0 + 1
    img, gray = _img(png)[0][y0:y1 + 1, x0:x1 + 1].astype(np.int16), _img(png)[1][y0:y1 + 1, x0:x1 + 1]
    if h < 8 or img.shape[1] < 4 * h:
        return None
    bg = np.median(img[gray == _bg(gray)], axis=0)
    con = np.abs(img - bg).max(axis=2)
    ink = con > INK
    fill = ink.mean(axis=0)
    blocks = [(a, b) for a, b in _runs(fill >= 0.6, gap=0) if 0.3 * h <= b - a + 1 <= 0.9 * h]
    peak = lambda part: np.percentile(part[part > INK], 90) if (part > INK).sum() >= 4 else 0.0
    for a, b in reversed(blocks):
        left, right = con[:, :a], con[:, b + 1:]
        lp, rp = peak(left), peak(right)
        if lp and rp and rp < 0.6 * lp and (right > INK).any(axis=0).sum() >= h // 2 and \
                not (right >= 0.6 * lp).any():
            while a > 0 and fill[a - 1] >= 0.3:          # (el borde suavizado del cursor tampoco)
                a -= 1
            cols = np.where(ink[:, :a].any(axis=0))[0]
            return (int(x0 + cols[-1]), int(x0 + a)) if len(cols) else None
    a = _bar_cursor(ink) if bar else None
    if a is not None:
        cols = np.where(ink[:, :a].any(axis=0))[0]
        return (int(x0 + cols[-1]), int(x0 + a)) if len(cols) else None
    return None


def _bar_cursor(ink):
    """La columna donde empieza el cursor de raya al final de un renglón (`ink`: la tinta del renglón), o None. Es lo
    último con tinta del renglón: una raya vertical lisa de 1-2 px de ancho, sin cortes y con el mismo ancho de arriba
    abajo, de al menos el 60 % del alto del renglón. Puede ir pegada a la última letra (la raya ocupa el borde izquierdo
    de su celda y la letra de antes puede llegar al borde derecho de la suya): entonces la columna de su izquierda no
    llega ni al 80 % de su alto (es la letra, no la misma raya más gruesa). Ninguna letra de terminal es así salvo la
    «|» (la «l», la «I» y el «1» llevan patas o remates más anchos; la «i», la «!» y los «:» van partidos): quien sepa
    que lo tecleado acaba en «|» no la corta (`bar=False` en `_typed_end`).
    Pegada a la letra, en cambio, no se distingue del palo derecho de una «d» o una «q» (o de una «H», una «N»…) con el
    cursor apagado en su parpadeo: quien la corte tiene que mirar también el renglón entero (`_glued`)."""
    h = ink.shape[0]
    runs = _runs(ink.any(axis=0), gap=0)
    if not runs:
        return None
    a0, b = runs[-1]
    for a in (b, b - 1):      # la raya: la última columna o las dos últimas
        if a < a0 or (a == a0 and len(runs) < 2):
            continue
        ys = np.flatnonzero(ink[:, a:b + 1].any(axis=1))
        seg = ink[ys[0]:ys[-1] + 1, a:b + 1]
        widths = seg.sum(axis=1)
        tall = ys[-1] - ys[0] + 1
        if tall < 0.6 * h or not widths.all() or widths.max() != widths.min() or widths[0] != b - a + 1:
            continue
        if a > a0 and np.ptp(np.flatnonzero(ink[:, a - 1])) + 1 > 0.8 * tall:
            continue      # la columna de al lado es tan alta como la raya: es una letra (o la raya es más gruesa)
        return int(a)
    return None


# letras que acaban, a la derecha, en un palo recto y alto: sin el cursor a la vista, ese palo parece la raya del
# cursor pegada a la letra de antes («pwd» se leía «pwc», «cd» «cc», «ssh -q» «ssh -0»)
_STEM_END = "dqHJMNU"


def _glued(png, band, cut):
    """Si `cut` (lo que da `_typed_end` para el renglón `band`) corta una raya PEGADA a la última letra, el renglón sin
    ese corte (para leerlo también así: la raya puede ser el palo de una «d»); si no, None (nada que dudar: sin raya, o
    con un hueco entre la raya y la letra, o el corte es el de un cursor de bloque)."""
    if not cut or cut[1] - cut[0] > 1:
        return None
    plain = _typed_end(png, band, bar=False)
    if plain == cut:
        return None
    return band[:3] + plain if plain else band


def tail(png, box, n=8):
    """Los últimos `n` renglones con texto de la terminal (los avisos del sistema no cuentan para `n`, pero salen):
    [{"text", "x", "y", "h", "w"}]. Consola de texto: exactos; si no, cada renglón se lee ENTERO con el lector."""
    rows = _console_rows(png, box)
    if rows is not None:
        keep, count = [], 0
        for r, bad in reversed(list(zip(rows, _marks(rows)))):
            keep.append(r)
            count += not bad
            if count >= n:
                break
        return keep[::-1]
    out, count, known = [], 0, {}
    bands = _bands(png, box)
    cut = _typed_end(png, bands[-1]) if bands else None  # el renglón del cursor: sin la sugerencia gris de zsh
    if cut:
        whole = _glued(png, bands[-1], cut)
        bands[-1] = bands[-1][:3] + cut
        if whole is not None:      # raya pegada a la letra: si entero acaba en «d», «q»…, era su palo y no el cursor
            text = _read_band(png, whole)
            if text.rstrip()[-1:] in _STEM_END:
                bands[-1], known[whole] = whole, text
    for band in reversed(bands):
        text = known[band] if band in known else _read_band(png, band)
        if _empty(text):
            continue
        out.append({"text": text, "x": float(band[2]), "y": float(band[0]), "h": float(band[1] - band[0] + 1),
                    "w": float(band[3] - band[2] + 1), "full": _full(band, box)})
        count += not noise(text)
        if count >= n or len(out) >= 2 * n + 4:
            break
    return _painted(out[::-1], box)


def _painted(rows, box):
    """`rows` sin lo pintado ENCIMA de la consola justo debajo de un indicador libre (un aviso, la marca de agua de
    Windows si no se ha reconocido): los últimos renglones, si todos empiezan pasado el 40 % del ancho y ninguno cae en
    la rejilla de la consola, que va a paso fijo (otra altura de letra, u otro paso respecto del indicador). Lo que pide
    algo («(S/N)?», «Password:», «--Más--») sí cuenta, y sin saber el paso, en la duda, también."""
    k = len(rows)
    while k > 1 and rows[k - 1]["x"] - box[0] > 0.4 * (box[2] - box[0]):
        k -= 1
    if k == len(rows) or not is_prompt(_text(rows[k - 1])) or any(_ask(_text(r)) for r in rows[k:]):
        return rows
    hs = sorted(r["h"] for r in rows[:k])
    h, top = hs[len(hs) // 2], rows[k - 1]["y"]
    gaps = [b["y"] - a["y"] for a, b in zip(rows[:k - 1], rows[1:k]) if b["y"] - a["y"] >= 1.1 * h]
    steps = [min(gaps) / d for d in range(1, 7) if min(gaps) / d >= 1.1 * h] if gaps else []

    def grid(r):
        if r["h"] > 1.3 * h or r["h"] < 0.5 * h:
            return False                                 # otra letra
        off = r["y"] - top
        return not steps or any(min(off % s, s - off % s) <= max(3, s / 4) for s in steps)
    return rows if any(grid(r) for r in rows[k:]) else rows[:k]


def _console_rows(png, box):
    """Los renglones de una consola de texto dentro de `box` (None si no es una consola)."""
    lines = _console(png)
    if lines is None:
        return None
    x0, y0, x1, y1 = box
    c0, c1 = -(-x0 // 8), x1 // 8
    out = []
    for r, line in enumerate(lines):
        if r * 16 < y0 or r * 16 + 16 > y1:
            continue
        part = line[c0:c1].rstrip()
        if part.strip() and not _empty(part):
            lead = len(part) - len(part.lstrip())
            out.append({"text": part.strip(), "x": float((c0 + lead) * 8), "y": float(r * 16), "h": 16.0,
                        "w": float(len(part.strip()) * 8), "full": len(part) >= c1 - c0})
    return out


# ---------------------------------------------------------------- qué espera la terminal

# (los de Cisco tal como los lee el lector con la letra fina: «sSYS-5-CoNFIG_I:», «8LINEPROTO-5-UPDOWN:», «&SYs-5-coNFIG I:»)
# y los de los programas gráficos lanzados con «&», que escriben DETRÁS del indicador («LibEGL warning: …»,
# «Gtk-Message: …», «(zenity:5636): Gtk-WARNING **: …»)
_NOISE = re.compile(r"^\[\s*\d+\.\d+\]|^[%s8&$]?[A-Za-z][A-Za-z0-9_]+-\d-[A-Za-z0-9_ ]+:"
                    r"|^(?:\([\w.-]+:\d+\):\s*)?(?:Lib|lib)?(?:EGL|Gtk|Gdk|GLib|GLib-GIO|dbind|MESA|Qt\w*)[-: ]+"
                    r"(?:warning|message|critical|error)\b", re.I)


def noise(text):
    """¿Es un aviso que el sistema escribe por su cuenta? (núcleo de Linux «[ 7476.099496] rcu: …», aparatos Cisco
    «%LINK-5-CHANGED: …»)."""
    return bool(_NOISE.match(text.strip()))


def _text(r):
    """El texto de un renglón (vale un row o un texto suelto)."""
    return r["text"] if isinstance(r, dict) else r


def _full(band, box):
    """¿La tinta del renglón llega al borde derecho de la terminal? (solo entonces puede seguir en el de debajo)"""
    return band[3] >= box[2] - max(24, 1.5 * (band[1] - band[0] + 1))


def _marks(rows):
    """Qué renglones son ruido: los avisos y sus renglones de continuación (un aviso largo que da la vuelta). Un aviso
    solo sigue en el renglón de debajo si llena todo el ancho (`full` del renglón; sin ese dato, si mide 70 letras o
    más); un aviso que no llega al borde termina ahí y lo de debajo es la salida."""
    out = []
    for r in rows:
        t = _text(r)
        cont = False
        if out and out[-1][0] and not _split(t) and not _ask(t):
            prev, kind = out[-1][1], out[-1][2]
            full = prev.get("full") if isinstance(prev, dict) else None
            # sin saber el ancho, solo detrás del propio aviso (no se encadena)
            cont = bool(full) if full is not None else (kind == "noise" and len(_text(prev)) >= 70)
        bad = noise(t) or cont
        out.append((bad, r, "noise" if noise(t) else "cont"))
    return [bad for bad, _, _ in out]


# El indicador de Windows: «C:\ruta>» (cmd) y, con «PS» delante, el de PowerShell. El lector puede pegar el «PS» a la
# unidad («PSC:\…>») o leer más espacios (HR-5): entre «PS» y la unidad, cualquier número de espacios, también ninguno.
# El «C:\>» pelado del Command Prompt de un PC de Packet Tracer (letra fina) se lee a menudo sin la barra o con otro signo
# en su sitio («C:>», «C:(>»): la unidad, como mucho UN signo y el «>» también son un indicador (HR-19, visto de verdad).
_PS = r"[Pp][Ss5]\s*"
_WIN = r"[A-Za-z]: ?\\[^>]*>"
_WIN_BARE = r"[A-Za-z]:\s?(?:[^\w\s>]|[1lIi])?>"      # «C:\>» leído sin la barra o con otro signo en su sitio (HR-19)
_PS_PROMPT = re.compile(r"^" + _PS + _WIN)
_WIN_PROMPT = re.compile(r"^(?:" + _PS + r")?(?:" + _WIN + r"|" + _WIN_BARE + r")")
# los indicadores que se reconocen al principio de un renglón (el grupo 1 es el indicador; lo de detrás, lo tecleado)
_PROMPTS = [re.compile(p) for p in (
    r"^((?:\([\w.-]+\)\s?)?[\w.@-]+(?: [\w.@-]+)?:[~/][^\s$#]*\s?[$#])(?=\s|$)",      # usuario@equipo:ruta$
    r"^([\w.@-]+(?: [\w.@-]+)?:[~/][^\s$#]*[sS5])(?=\s|$)",                          # … con el «$» leído S/5/s
    r"^(\[[\w.-]+@[\w.-]+ [^\]]+\][$#])",                                            # [usuario@equipo ruta]$
    r"^((?:ba|z)?sh-[\d.]+[$#])",                                                    # bash-5.2$
    r"^((?:" + _PS + r")?(?:" + _WIN + r"|" + _WIN_BARE + r"))",                          # C:\ruta>  PS C:\ruta>  C:>
    r"^(\S{0,3}\([^()]+\)-\[[^\]]*\]\s*\S{0,3}[$#])(?=\s|$)",                          # (kali㉿kali)-[~] + $
    r"^([└L|lT\\─—_-]{1,4}\s?[$#])(?=\s|$)",                                         # └─$  └─# («L$», «T$»)
    r"^(>>>)(?=\s|$)",                                                               # python
    r"^(mysql>|sqlite>|MariaDB \[[^\]]*\]>|\w+=[#>]|msf\d?(?: \w+\([^)]*\))? >)",    # mysql> msf6 > postgres=#
    r"^([A-Za-z][\w.-]{0,30}(?:\([\w-]+\))?[>#])",                                   # Router> R1(config-if)#
)]
_KALI_HEAD = re.compile(r"^\S{0,3}\s?\([^()]+\)\s?-\s?\[[^\]]*\]$")   # ┌──(kali㉿kali)-[~] (o «—(kali kali) - [~]»)
_KALI_TAIL = re.compile(r"^(\S{0,3}[$#]|[└L|lT\\─—_-]{1,3}[sS5])(?=\s|$)")    # el «└─$» de debajo («$», «-#», «L-s»)
# el intérprete pide más renglones de una orden sin terminar: «>» o «>>» (bash, sh) o, en zsh, lo que falta cerrar
# («heredoc>», «dquote>», apilado «cmdsubst dquote>»; el lector exacto puede dejar el «>» como letra dudosa)
_ZSH_OPEN = (r"(?:heredocd?|quote|dquote|bquote|pipe|cmdand|cmdor|cmdsubst|mathsubst|cursh|subsh|braceparam|array|then|"
             r"else|elif|if|for|foreach|while|until|repeat|select|case|function|always)")
_CONT = re.compile(r"^(>{1,2}|(?:%s )*%s ?[>%s])(?=\s|$)" % (_ZSH_OPEN, _ZSH_OPEN, glyphs.UNKNOWN))


def _split_at(rows, n, text=None):
    """`_split` del renglón `n` de `rows`; además, justo debajo de la cabecera de Kali, «$ …» o «# …» aunque el lector
    no haya visto el «└─» (los dos renglones son UN indicador)."""
    text = _text(rows[n]) if text is None else text
    sp = _split(text)
    if sp or n < 1 or not _KALI_HEAD.match(_bare(_text(rows[n - 1]))):
        return sp
    m = _KALI_TAIL.match(unicodedata.normalize("NFKC", text).strip())
    return (m.group(1), m.string[m.end(1):].strip()) if m else None


def _split(text):
    """(indicador, lo que hay detrás) si el renglón empieza por un indicador; None si no."""
    t = unicodedata.normalize("NFKC", text).strip()
    if _CONT.match(t) or re.search(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b", t[:12]):
        return None                                      # «>», «heredoc>» piden más renglones; una fecha delante es un dir
    for rx in _PROMPTS:
        m = rx.match(t)
        if m:
            return m.group(1), t[m.end(1):].strip()
    return None


# programas que, fuera de Cisco, ponen un indicador «nombre>»
_NAMED = re.compile(r"^(s?ftp|tftp|ncftp|telnet|diskpart|netsh)>", re.I)


def cisco_only(text):
    """¿El renglón parece un indicador SOLO por la forma de Cisco («Router>», «R1(config)#») y no es de un programa
    conocido («ftp>», «DISKPART>»)? Fuera de un aparato Cisco eso no basta: la fila «Proxy   Apagado >» de
    Configuración se lee «ProxyApagado>»."""
    t = unicodedata.normalize("NFKC", _bare(text)).strip()
    return bool(_split(t)) and not any(rx.match(t) for rx in _PROMPTS[:-1]) and not _NAMED.match(t)


def shell(text):
    """¿El renglón empieza por el indicador de un intérprete de órdenes (bash, zsh, fish, cmd, PowerShell, el de Kali) y
    no por el de otro programa («mysql>», «>>>», «ftp>», un aparato Cisco)?"""
    t = unicodedata.normalize("NFKC", _bare(text)).strip()
    return any(rx.match(t) for rx in _PROMPTS[:7])


def powershell(text):
    """¿El renglón empieza por el indicador de PowerShell («PS C:\\…>», también leído pegado, «PSC:\\…>», o con espacios
    de más) y no por el de la consola cmd («C:\\…>»)? La única regla para distinguirlas (HR-5)."""
    return bool(_PS_PROMPT.match(unicodedata.normalize("NFKC", _bare(text)).strip()))


def windows_prompt(text):
    """¿El renglón empieza por un indicador de Windows (el de cmd, «C:\\…>», o el de PowerShell, «PS C:\\…>»)? Dentro de
    una sesión abierta desde esa terminal (ssh a otra máquina) el indicador es el de la otra y esto dice que no."""
    return bool(_WIN_PROMPT.match(unicodedata.normalize("NFKC", _bare(text or "")).strip()))


def indicador(text):
    """¿El renglón es el indicador de una terminal, también el primer renglón del de Kali («┌──(kali㉿kali)-[~]», que
    `shell` no cuenta porque no lleva el «$»)? Es la única fuente de verdad para quien tenga que distinguir un renglón de
    la terminal de un aviso con botones (`ai._terminal`, M1): la misma regla con la que el motor teclea."""
    t = unicodedata.normalize("NFKC", _bare(text)).strip()
    return shell(t) or bool(_KALI_HEAD.match(t))


def _clean_rest(rest):
    """Lo que hay detrás del indicador, sin el cursor ni un aviso pegado."""
    if noise(rest) or _empty(rest):
        return ""
    return rest


def is_prompt(text, cmd=None):
    """¿Es un indicador esperando una orden? Tolera el cursor detrás (o su resto mal leído). El renglón donde está
    escrita la propia orden (`cmd`) no cuenta. No lo es un renglón que pregunta («…:», «…?»), «login:» ni
    «--More--»."""
    t = _bare(text)
    if not t or re.search(r"[:?]$", t) or re.search(r"<[^<>]*>$", t):
        return False
    if cmd and ocr.fold(cmd) and ocr.fold(t).endswith(ocr.fold(cmd)[-12:]):
        return False
    sp = _split(t)
    return bool(sp) and not _clean_rest(sp[1])


def _body(rows):
    """Los renglones que no son ruido."""
    return [r for r, bad in zip(rows, _marks(rows)) if not bad]


def prompt_row(rows):
    """El renglón del indicador (el último renglón que no es ruido, si empieza por un indicador), o None."""
    body = _body(rows)
    if not body:
        return None
    last = body[-1]
    t = _text(last)
    if _split_at(body, len(body) - 1, _bare(t)) or (_KALI_HEAD.match(_bare(t)) and len(body) == len(rows)):
        return last
    return None


_SUDO = re.compile(r"\[sudo|sudo:|password for [\w.-]+\s?:|contrase\w{0,3}[ae] para [\w.-]+\s?:")
_PASS = re.compile(r"(password|passwort|contrase\w{0,3}[ae]|contrasenya|passphrase|pass phrase|\bclave|\bpin)\b[^:]*:$")
_YESNO = re.compile(r"\[[syo]/n\]|\([syo]/n\)$|\((yes|si|s)/no\)|\(yes/no(/\[fingerprint\])?\)|desea continuar|"
                    r"do you want to continue|voleu continuar")
_PAGER = re.compile(r"\(end\)$|^:$|\blines? \d+-\d+|manual page .* line \d+|pagina de manual .* linea \d+|"
                    r"press h for help or q to quit")
_MORE = re.compile(r"--\s*(more|mas)\s*--")


def _ask(text):
    """¿El renglón pide algo (contraseña, sí/no, usuario…)? Para no tomarlo por continuación de un aviso."""
    t = ocr.norm(_bare(text))
    return bool(_MORE.search(t) or _PAGER.search(t) or _YESNO.search(t) or (re.search(r"[:?]$", t) and
                                                                          not _NOT_ASKING.search(t)))


def waiting(rows, cmd=""):
    """Qué espera la terminal, mirando su último renglón (sin contar los avisos): "prompt", "sudo", "password",
    "login", "more", "pager", "leftover" (indicador con algo tecleado detrás sin ejecutar, que no es `cmd`), "yesno",
    "input" (el intérprete pide más renglones: «>» o «>>»; en zsh «heredoc>», «dquote>»…), "question" (otro renglón
    que acaba en «:» o «?») o None (sigue trabajando / no se sabe)."""
    body = _body(rows)
    if not body:
        return None
    text = _bare(_text(body[-1]))
    t = ocr.norm(text)
    if _MORE.search(t):
        return "more"
    if _PAGER.search(t):
        return "pager"
    if t.endswith(":") and _SUDO.search(t):
        return "sudo"
    if _PASS.search(t):
        return "password"
    if t.endswith("login:"):
        return "login"
    if _YESNO.search(t):
        return "yesno"
    sp = _split_at(body, len(body) - 1, text)
    if sp:
        rest = _clean_rest(sp[1])
        if not rest:
            return "prompt"
        if cmd and (ocr.same(rest, cmd) or ocr.fold(rest) == ocr.fold(cmd)):
            return None                                  # la orden escrita: aún no se ha ejecutado
        return "leftover"
    if _KALI_HEAD.match(text) and len(body) == len(rows):
        return "prompt"                                  # la cabecera de Kali; el «└─$» de debajo no se ha leído
    if len(body) >= 2 and _KALI_HEAD.match(_bare(_text(body[-2]))) and len(text) <= 4:
        return "prompt"                                  # «└─$» mal leído debajo de la cabecera de Kali
    if _CONT.match(unicodedata.normalize("NFKC", text)):
        return "input"
    if re.search(r"[:?]$", t) and not _NOT_ASKING.search(t):
        return "question"
    return None


# renglones que acaban en «:» y no preguntan nada: la cabecera de ping de Windows, que sale antes de las respuestas
# («Haciendo ping a 10.0.0.1 con 32 bytes de datos:», «Pinging … with 32 bytes of data:», en catalán «… de dades:»)
_NOT_ASKING = re.compile(r"\b\d+ bytes (de datos|of data|de dades):$")


def dirty(rows):
    """¿Hay avisos del sistema DESPUÉS del indicador (o pegados a él)? Entonces conviene un Intro para tener un
    indicador limpio antes de teclear."""
    texts = [_text(r) for r in rows]
    marks = _marks(rows)
    for i in range(len(texts) - 1, -1, -1):
        if marks[i]:
            continue
        sp = _split(_bare(texts[i]))
        return bool(sp) and (noise(sp[1]) or any(marks[i + 1:]))
    return False


# ---------------------------------------------------------------- una pregunta que el guion no contesta
# Intro contesta con lo que propone la propia pregunta: «[S/n]», «[Y/n]», «(S/n)» (la letra en mayúscula es lo que vale
# Intro: sí, seguir con lo que la práctica ya quería hacer) o un campo con su valor entre corchetes al final («Nombre
# completo []:», «Country Name (2 letter code) [AU]:»). Se mira el texto tal cual: la mayúscula cuenta.
_DEFAULT_YES = re.compile(r"[\[(]\s*[SYO]\s*/\s*n\s*[\])]")
# (un corchete con forma de elección, «[s/N]:», «[y/n]:», «[yes/no]:», «[1/2]:», no es un campo con su valor: Intro diría «no» o
# nada; ese solo vale si la mayúscula es el «sí», `_DEFAULT_YES`)
_DEFAULT_FIELD = re.compile(r"\[(?!\s*\w{1,4}\s*/)[^\[\]]{0,40}\]\s*:$")
# nunca se contesta sola: una pregunta que pide un secreto…
_SECRET_ASK = re.compile(r"contrase|password|passwd|passphrase|pass phrase|clave|\bclau|frase de pas|\bpin\b|secret|token|"
                         r"\bkey\b|\bllave")
# …ni una que habla de borrar, sobrescribir, reemplazar o perder algo, o de reiniciar o apagar (en la pregunta o en la
# orden que pregunta: `apt remove`, `cp -i` con su «¿sobrescribir…?»)
_ERASE_ASK = re.compile(r"\b(sobre?e?scri|overwrit|replac|reemplaz|substitu|sustitu|remov|autoremov|borr|esborr|elimin|"
                        r"delet|suprim|purg|desinstal|uninstal|format|wipe|erase|destru|destroy|perd|pierd|lose|lost|"
                        r"truncat|reset|reinici|restart|reboot|shutdown|poweroff|apag|reformat)")
_ERASE_CMD = re.compile(r"(^|[\s;&|(/])(rm|rmdir|del|erase|rd|dd|shred|mkfs[\w.]*|fdisk|gdisk|parted|wipefs|truncate|userdel|"
                        r"deluser|delgroup|groupdel|format)(\s|$)")
# …ni una debajo de un aviso de la orden de que algo se va a perder («Los siguientes paquetes se ELIMINARÁN:», «The
# following packages will be REMOVED:», «… will be overwritten»)
_ERASE_SOON = re.compile(r"\b(removed|deleted|overwritten|replaced|erased|destroyed|lost)\b|eliminaran|borraran|"
                         r"desinstalaran|sobrescribiran|sobreescribiran|reemplazaran|perderan|esborraran|perdran|"
                         r"suprimiran|\b[1-9]\d* (?:to remove|para eliminar|per eliminar|a eliminar)\b")
# las opciones que enseña: «[S/n]», «(yes/no)», «(yes/no/[fingerprint])», «[y/N]»
_CHOICES = re.compile(r"[\[(]\s*([^\W\d_]{1,4})\s*/\s*([^\W\d_]{1,4})\s*(?:/[^\])]*)?[\])]")
# la confirmación de antes de empezar: mientras no se contesta, la orden no ha hecho nada todavía
_BEFORE = re.compile(r"desea continuar|do you want to continue|voleu continuar|vols continuar|continue connecting|"
                     r"want to proceed|desea proceder")


def _ask_text(text):
    return ocr.norm(_bare(str(text.get("text", "") if isinstance(text, dict) else text or "")))


def ask_risk(question, cmd="", rows=()):
    """Por qué NO se puede contestar sin el alumno esa pregunta de la terminal (en llano), o "" si nada lo impide: no se
    lee, pide un secreto (contraseña, clave, PIN), habla de borrar, sobrescribir, reemplazar, perder, reiniciar o apagar
    algo, la orden que pregunta borra (`rm`, `apt remove`…) o lo que ha escrito encima (`rows`, renglones o textos) avisa
    de que algo se va a perder. No mira si se entiende: eso lo dice `default_enter` (o la IA)."""
    q = _ask_text(question)
    if not q:
        return "no se lee la pregunta"
    secret = _SECRET_ASK.search(q)
    if secret and asks_secret(question):
        return "pide una contraseña o una clave"
    if _ERASE_ASK.search(q):
        return "la pregunta habla de borrar, sobrescribir o perder algo"
    if secret:      # (de sí o no, o una ruta, pero sobre una clave o un secreto: «Token expired. Retry? [y/N]»)
        return "la pregunta habla de una contraseña o una clave"
    c = ocr.norm(str(cmd or ""))
    if _ERASE_CMD.search(c) or _ERASE_ASK.search(c):
        return "la orden borra o cambia algo que no tiene vuelta atrás"
    if any(_ERASE_SOON.search(_ask_text(r)) for r in rows or ()):      # (todo lo que se ve: la lista puede ser larga)
        return "la orden avisa de que se va a borrar o perder algo"
    return ""


def default_enter(question):
    """¿Intro contesta la pregunta con lo que ella misma propone y a la vista? «¿Desea continuar? [S/n]» (sí, en
    mayúscula), «Nombre completo []:», «Country Name (2 letter code) [AU]:». «[s/N]» no (Intro diría que no a lo que la
    práctica quería hacer), ni «(S/N)», ni lo que no enseña ninguna propuesta. Sin mirar el riesgo (`ask_risk`)."""
    t = _bare(str(question or "")).strip()
    return bool(_DEFAULT_YES.search(t) or _DEFAULT_FIELD.search(t))


def answer_keys(question):
    """(lo que se teclea para «sí», lo que se teclea para «no») según las opciones que enseña la pregunta: «[S/n]» →
    ("s", "n"), «(yes/no/[fingerprint])» → ("yes", "no"), «[y/N]» → ("y", "n"). ("", "") si no enseña unas que se
    entiendan: entonces no se teclea ni sí ni no."""
    m = _CHOICES.search(_ask_text(question))
    if not m:
        return "", ""
    yes, no = m.group(1), m.group(2)
    if yes[0] not in "syo" or no[0] != "n":
        return "", ""
    return yes, no


def asks_first(question):
    """¿Es la confirmación de antes de empezar («¿Desea continuar? [S/n]», «Do you want to continue?», el «(yes/no)» de
    ssh)? Mientras no se contesta, la orden no ha hecho nada todavía: cancelarla con Ctrl+C no deja nada a medias."""
    return bool(_BEFORE.search(_ask_text(question)))


_FILE_ASK = re.compile(r"\b(file|archivo|fichero|fitxer)\b")


def asks_secret(question):
    """¿La pregunta pide escribir un secreto (contraseña, clave, PIN) y no es de sí o no? Esa va por la tarjeta de la
    contraseña de siempre: nunca por la de decidir."""
    q = _ask_text(question)
    # (lo que se escribe acaba en «:»; «Replace the 'key.pem' file?» o «Enter file in which to save the key (…):» piden
    # otra cosa: una decisión o una ruta)
    return bool(_SECRET_ASK.search(q)) and not any(answer_keys(question)) and q.rstrip().endswith(":") and \
        not _FILE_ASK.search(q)


def _ask_start(rows):
    """Dónde empieza la pregunta del último renglón: el último, o antes si viene partida desde renglones llenos."""
    k = len(rows) - 1
    while k > 0 and isinstance(rows[k - 1], dict) and rows[k - 1].get("full"):
        k -= 1
    return max(0, k)


def nothing_before(out):
    """(encargo «preguntas», B) ¿La orden aún no ha escrito NADA antes de su pregunta? Se mira la salida de `output`
    (`rows`: lo que hay debajo del renglón —o renglones, si es larga— de la orden, con la pregunta al final): solo si se
    ha encontrado el renglón de la orden y entre él y la pregunta no hay ningún renglón con texto. Sin poder saberlo
    (no se ve el renglón de la orden), False: no se da por hecho que no ha hecho nada."""
    rows = list((out or {}).get("rows") or ())
    if not (out or {}).get("found") or not rows:
        return False
    return not any(_text(r).strip() for r in rows[:_ask_start(rows)])


def ask_context(rows):
    """(encargo «preguntas», B) Una pregunta que está esperando en el último renglón de una terminal y que no ha lanzado
    el paso de ahora (de un paso anterior, o de otra vez que se usó la app): {"cmd": la orden que la ha hecho ("" si su
    renglón ya no se ve), "nada": True si entre ese renglón y la pregunta no ha salido nada, False si sí, None si no se
    sabe, "encima": los últimos renglones de lo que ha escrito (para la tarjeta)}. Una orden larga sigue en los renglones
    de debajo del indicador mientras el de arriba llega al borde: eso es la orden, no su salida."""
    body = _body(list(rows or ()))
    if len(body) < 2:
        return {"cmd": "", "nada": None, "encima": []}
    start = _ask_start(body)
    for n in range(start - 1, -1, -1):
        sp = _split_at(body, n)
        if not sp or not sp[1]:
            continue
        cmd, m = sp[1], n
        while m + 1 < start and body[m].get("full") and not _split_at(body, m + 1):
            m += 1
            cmd += _text(body[m])
        between = [_text(r).strip() for r in body[m + 1:start]]
        return {"cmd": cmd.strip(), "nada": not any(between), "encima": [t for t in between if t][-3:]}
    return {"cmd": "", "nada": None, "encima": [_text(r).strip() for r in body[:start] if _text(r).strip()][-3:]}


# ---------------------------------------------------------------- la foto del indicador


class Photo:
    """La «foto» del indicador de una terminal: sus píxeles, para saber sin leer que ha vuelto."""

    def __init__(self):
        self.pic, self.x, self.bg = None, 0, 0

    def take(self, png, row, box, upto=None):
        """Guarda el recorte del indicador del renglón `row` (sin el cursor de detrás; con `upto`, hasta esa x: donde
        empieza lo tecleado). True si ha podido."""
        gray = _img(png)[1]
        x0, y0, x1, y1 = box
        self.bg = _bg(gray[y0:y1, x0:x1])
        top, bottom = max(y0, int(row["y"])), min(y1, int(row["y"] + row["h"]) + 1)
        right = min(x1, int(upto) - 1 if upto else int(row["x"] + row["w"]) + 2 if row.get("w") else x1)
        ink = np.abs(gray[top:bottom, x0:right].astype(np.int16) - self.bg) > INK
        ys = np.where(ink.any(axis=1))[0]
        if not len(ys):
            return False
        ink = ink[ys[0]:ys[-1] + 1]
        h = len(ink)
        blobs = _runs(ink.any(axis=0), gap=max(2, int(0.3 * h)))
        if not upto and len(blobs) > 1:
            a, b = blobs[-1]
            part = ink[:, a:b + 1]
            rows_on = np.where(part.any(axis=1))[0]
            if b - a + 1 <= 0.8 * h and (part.mean() >= 0.7 or rows_on[0] >= 0.7 * h):
                blobs = blobs[:-1]                       # el último borrón es el cursor (bloque o raya)
        a, b = blobs[0][0], blobs[-1][1]
        self.pic = gray[top + ys[0]:top + ys[-1] + 1, x0 + a:x0 + b + 1].astype(np.float32)
        self.x = x0 + a
        return True

    def seen(self, png, box):
        """(x, y) del indicador si está en la ÚLTIMA línea con tinta de la terminal y detrás solo hay el cursor; None
        si no. Barato: compara píxeles solo en la franja de abajo."""
        if self.pic is None:
            return None
        x0, y0, x1, y1 = box
        g = _img(png)[1][y0:y1, x0:x1]
        ph, pw = self.pic.shape
        ink = _unbar(_uncorner(np.abs(g.astype(np.int16) - self.bg) > INK))      # (como `_bands`: las esquinas no son renglón)
        runs = _runs(ink.sum(axis=1) >= 2, gap=0)
        while runs:                                     # un renglón que solo es el cursor no cuenta
            a, b = runs[-1]
            cols = np.where(ink[a:b + 1].any(axis=0))[0]
            if cols[-1] - cols[0] + 1 > 0.8 * ph:
                break
            runs.pop()
        if not runs:
            return None
        a, b = runs[-1]
        lx = self.x - x0
        ta, tb, la = max(0, b - ph - 4), min(g.shape[0], b + 5), max(0, lx - 4)
        band = g[ta:tb, la:lx + pw + 4].astype(np.float32)
        if band.shape[0] < ph or band.shape[1] < pw:
            return None
        _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(band, self.pic, cv2.TM_CCOEFF_NORMED))
        if score < MATCH:
            return None
        patch, s0 = band[loc[1]:loc[1] + ph, loc[0]:loc[0] + pw], float(self.pic.std())
        if abs(float(patch.mean()) - float(self.pic.mean())) > 20 or not 0.75 * s0 <= float(patch.std()) <= 1.33 * s0 + 1:
            return None                                  # casa la forma, pero más apagada: un cuadro encima la atenúa
        mx, my = la + loc[0], ta + loc[1]
        if my + ph < a:                                  # la foto casa, pero más arriba del último renglón
            return None
        right = np.where(ink[my:my + ph, mx + pw + 1:].any(axis=0))[0]
        if len(right) and (right[-1] - right[0] > 0.8 * ph or right[0] > 2.5 * ph):
            return None                                  # detrás hay algo escrito, no solo el cursor
        return int(mx + x0), int(my + y0 + ph // 2)


# ---------------------------------------------------------------- lo tecleado


def _strip_cursor(text, wanted):
    """Quita del final el cursor mal leído, salvo que la orden acabe justo en ese signo."""
    t = text.rstrip()
    if t and t[-1] in _CURSOR and not wanted.rstrip().endswith(t[-1]):
        t = t[:-1].rstrip()
    return t


def _other(text, layout):
    """Cómo se vería `text` tecleado con el otro teclado (es ↔ us)."""
    import vm      # (las tablas de teclado viven en vm.py)
    return vm.as_typed(text, layout, "us" if layout == "es" else "es")


def _verdict_exact(new, text, layout):
    """Veredicto cuando se sabe EXACTAMENTE lo que hay escrito (consola de texto)."""
    if not new:
        return "nada"
    if new.rstrip() == text.rstrip():
        return "ok"
    if new.rstrip() == _other(text, layout).rstrip() and new.strip():
        return "otro"
    if new.rstrip() == text.swapcase().rstrip() and text.swapcase() != text:
        return "mayus"
    return "duda"


def _typed_console(before, after, text, layout, box):
    """Lo nuevo entre dos capturas de una consola de texto, comparado exacto con `text`; None si no son consolas."""
    a, b = _console(after), _console(before)
    if a is None or b is None or len(a) != len(b):
        return None
    cols = _img(after)[1].shape[1] // 8
    # la pantalla puede haber subido algún renglón al dar la vuelta lo tecleado
    s = max(range(4), key=lambda k: sum(x == y for x, y in zip(b[k:], a)))
    old = b[s:] + [""] * s
    changed = [i for i, (x, y) in enumerate(zip(old, a)) if x != y and box[1] <= i * 16 < box[3]]
    res = {"verdict": "nada", "score": 0.0, "left": None, "y": None, "front": "", "seen": "", "exact": True}
    if not changed:
        return res
    first, last = changed[0], changed[-1]
    prev = old[first].rstrip(" █" + glyphs.UNKNOWN)
    k = 0
    while k < min(len(prev), len(a[first])) and prev[k] == a[first][k]:
        k += 1
    new = a[first][k:].ljust(cols - k if last > first else 0) +"".join(a[i].ljust(cols) for i in range(first + 1, last))
    new = (new + (a[last] if last > first else "")).rstrip()
    extra = (len(new) - len(new.lstrip(" "))) - (len(text) - len(text.lstrip(" ")))
    if extra > 0:                                        # el espacio de detrás del indicador (antes, sin tinta)
        new, k = new[extra:], k + extra
    v = _verdict_exact(new, text, layout)
    seen_ok = new.rstrip() == text.rstrip()
    short = bool(new) and text.startswith(new) and len(new) < len(text.rstrip())
    return dict(res, verdict=v, score=1.0 if seen_ok else difflib.SequenceMatcher(None, new, text).ratio(),
                left=k * 8, y=first * 16 + 8, front=a[first][:k].rstrip(), seen=new, short=short)


def changed_box(a, b, box, right=16):
    """(x0, y0, x1, y1) de lo que ha cambiado entre dos capturas dentro de `box` (x1, y1 incluidos), o None si nada. La
    tira del borde derecho (`right` px: la barra de desplazamiento, que sale al teclear) no cuenta."""
    x0, y0, x1, y1 = box
    ga, gb = _img(a)[1][y0:y1, x0:x1 - right], _img(b)[1][y0:y1, x0:x1 - right]
    if ga.shape != gb.shape:
        return x0, y0, x1, y1
    diff = np.abs(ga.astype(np.int16) - gb) > 30
    ys, xs = np.where(diff.any(axis=1))[0], np.where(diff.any(axis=0))[0]
    return (int(xs[0]) + x0, int(ys[0]) + y0, int(xs[-1]) + x0, int(ys[-1]) + y0) if len(ys) else None


def _changed_bands(before, after, box):
    """Los renglones de `after` (dentro de `box`) donde ha cambiado algo, y el ancho de lo cambiado (None si nada)."""
    x0, y0, x1, y1 = box
    ga, gb = _img(after)[1][y0:y1, x0:x1], _img(before)[1][y0:y1, x0:x1]
    if ga.shape != gb.shape:
        return None, 0
    mask = np.abs(ga.astype(np.int16) - gb) > 30
    if int(mask.sum()) < 12:
        return [], 0
    rows = np.where(mask.any(axis=1))[0] + y0
    cols = np.where(mask.any(axis=0))[0]
    bands = [b for b in _bands(after, box) if ((rows >= b[0] - 2) & (rows <= b[1] + 2)).any()]
    return bands[-3:], int(cols[-1] - cols[0] + 1)


def _ocr_verdict(rows, text, layout):
    """El veredicto por lector, como el de siempre (vm.typed_verdict) pero exigente: «ok» solo si lo leído es la
    orden tal cual (tolerando solo las confusiones fijas del lector). (veredicto, parecido, renglón, delante, visto)."""
    texts = [_strip_cursor(r["text"], text) for r in rows]
    cands = [(t, n) for n, t in enumerate(texts)] + [(a + b, n) for n, (a, b) in enumerate(zip(texts, texts[1:]))]
    q = ocr.fold(text)

    def score(target):
        fq, best = ocr.fold(target), (0.0, None, "", "")
        for c, n in cands:
            f = ocr.fold(c)
            sp = _split(c)
            if sp and fq and ocr.fold(sp[1]).startswith(fq) and len(ocr.fold(sp[1])) >= len(fq) + 3:
                best = max(best, (1.0, n, ocr.fold(sp[0]), fq))     # detrás, una sugerencia gris (zsh, PowerShell 7)
            for extra in (0, 1, 2, -1):
                size = len(fq) + extra
                part = f[-size:] if size > 0 else ""
                r = difflib.SequenceMatcher(None, fq, part, autojunk=False).ratio() if part else 0.0
                if r > best[0]:
                    best = (r, n, f[:-size], part)
        return best

    if not q:
        return "ok", 1.0, None, "", ""
    ok, where, front, seen = score(text)
    row = rows[where] if where is not None else None
    if ok >= 0.6 and (seen == q or ocr.same(seen, text, tol=0)):
        return "ok", ok, row, front, seen
    other = score(_other(text, layout))[0]
    if other >= 0.95 and other > ok + 0.05:
        return "otro", other, row, front, seen
    if sum(ch.isalpha() for ch in text) >= 2 and text.swapcase() != text:
        sw = re.sub(r"\s+", "", text.swapcase())
        if any(re.sub(r"\s+", "", c).endswith(sw) for c, _ in cands):
            return "mayus", 1.0, row, front, seen
    return ("duda" if ok >= 0.6 else "no"), ok, row, front, seen


def _bare_key(ch, layout):
    """Lo que sale con la misma tecla sin el AltGr («4» por «~», «3» por «#» en el teclado español): lo que se ve si se
    pierde. "" si `ch` no lleva AltGr o no se sabe. (La Mayús perdida no se puede ver así: el lector lee «&» como «6».)"""
    import vm      # (las tablas de teclado viven en vm.py)
    keys = vm.LAYOUTS.get(layout, {})
    k = keys.get(ch)
    if not k or not k[2]:
        return ""
    return next((c for c, v in keys.items() if v[0] == k[0] and not v[1] and not v[2]), "")


def _few_unsure(chk, text, layout, seen):
    """El lector exacto ve las celdas justas (tantas como letras, con tinta y huecos en su sitio: un carácter que no
    llega lo desplaza todo) y ninguna letra ya aprendida lo contradice; solo le faltan letras que aún no sabe leer («&»,
    «@» o «www» con letra pequeña; en Windows «~» y «;», que el otro lector no lee). Vale si: las letras y cifras sin
    confirmar las ha leído tal cual el otro lector (`seen`, lo que ha leído); en el sitio de un signo sin confirmar (su
    celda tiene tinta) el otro lector no ha leído otro signo ni lo que sale con su tecla sin el AltGr («4» donde va «~»);
    y, si alguna sin confirmar cambia con el otro teclado, otra que también cambia se ha visto bien. Un «_» que un
    subrayado ha dejado sin tinta (`chk["lost"]`: en su celda no hay más que la raya; otro signo, o el del otro teclado,
    dejaría tinta) no hace falta que lo lea el otro lector, que ahí ve un espacio o nada."""
    un = chk.get("unsure")
    letters = [i for i, c in enumerate(text) if c != " "]
    if not un:
        return False
    f, at = "", []
    for i, c in enumerate(text):
        k = ocr.fold(c)
        f, at = f + k, at + [i] * len(k)
    good, read = set(), {}                               # las que el otro lector ha leído tal cual; y lo leído en vez de otras
    for op, a1, a2, b1, b2 in difflib.SequenceMatcher(None, f, seen, autojunk=False).get_opcodes():
        if op == "equal" or (op == "delete" and len(set(f[a1:a2])) == 1 and f[a1] in f[a1 - 1:a1] + f[a2:a2 + 1]):
            good.update(at[a1:a2])                       # (en «www» leído «ww» las celdas ya dicen cuántas hay)
        elif op == "replace" and a2 - a1 == b2 - b1:
            read.update((at[a1 + k], seen[b1 + k]) for k in range(a2 - a1))
    loose = [i for i in un if i not in good and i not in chk.get("lost", ())]
    if any(text[i].isalnum() for i in loose):
        return False                                     # una letra o una cifra que nadie ha visto bien
    if any(text[i].isalpha() and (text[i] != text[i].lower() or unicodedata.normalize("NFD", text[i]) != text[i])
           for i in un if i not in chk.get("lost", ())):
        # una mayúscula o una letra con tilde sin confirmar: el otro lector compara sin mayúsculas ni tildes (`fold`), así
        # que no la ha visto de verdad; darla por buena haría aprender a `learn` el dibujo de «v» como «V» (nota de E2, R2)
        return False
    for i in loose:
        got, bare = read.get(i, ""), ocr.fold(_bare_key(text[i], layout))
        if (got and not got.isalnum()) or (bare and got == bare):
            return False                                 # ahí se ha leído otro signo, o se ha perdido el AltGr

    def swaps(i):
        return _other(text[i], layout) != text[i]
    return not any(swaps(i) for i in loose) or any(swaps(i) for i in letters if i not in loose)


def typed(before, after, text, layout, box=None, reader=None):
    """¿Ha salido `text` tecleado en la terminal? {"verdict", "score", "left", "y", "front", "seen", "exact",
    "short"}. verdict: "ok" bien escrito · "otro" sale como con el otro teclado · "mayus" con las mayúsculas cambiadas
    · "duda" se parece pero no es (o falta el final: `short`; la pantalla va con retraso, conviene volver a mirar) ·
    "no" hay otra cosa · "nada" no ha cambiado nada en la terminal. `exact`: comprobado letra a letra."""
    box = box or area(after) or (0, 0, _img(after)[1].shape[1], _img(after)[1].shape[0])
    res = {"verdict": "nada", "score": 0.0, "left": None, "y": None, "front": "", "seen": "", "exact": False,
           "short": False}
    con = _typed_console(before, after, text, layout, box)
    if con is not None:
        return dict(res, **con)
    bands, span = _changed_bands(before, after, box)
    if not bands or (len(text.strip()) >= 2 and span <= max(12, 0.9 * (bands[-1][1] - bands[-1][0] + 1))):
        return res                                       # nada (o solo ha parpadeado el cursor)
    if reader is not None:
        chk = reader.check_typed(before, after, box, text)
        base = dict(res, left=chk["left"], y=chk["y"], front=chk["front"], seen=chk["seen"])
        if chk["ok"] is True:
            return dict(base, verdict="ok", score=1.0, exact=True)
        if chk["ok"] is False:
            return dict(base, verdict="duda", score=0.5, short="falta" in chk["why"])
        end = chk["left"] + len(text) * reader.cw - 1 if chk["left"] is not None and reader.cw else box[2]
        if chk.get("cells") == len(text) and end < box[2]:
            # lo tecleado llega hasta el cursor: lo de su derecha (la sugerencia de zsh, en gris) no está tecleado
            bands = [(b[0], b[1], b[2], min(b[3], end)) if b[0] - 2 <= chk["y"] <= b[1] + 2 and b[2] < end else b
                     for b in bands]
    cut = _typed_end(after, bands[-1], bar=not text.rstrip().endswith("|"))      # (lo de detrás del cursor, en gris o
    # el propio cursor de raya, no está tecleado)
    whole = _glued(after, bands[-1], cut)
    if cut:
        bands[-1] = bands[-1][:3] + cut

    def read(bands):
        return [{"text": _read_band(after, b), "x": float(b[2]), "y": float(b[0]), "h": float(b[1] - b[0] + 1),
                 "w": float(b[3] - b[2] + 1), "band": b} for b in bands]
    rows = read(bands)
    v, score, row, front, seen = _ocr_verdict(rows, text, layout)
    if v != "ok" and whole is not None:
        # la raya cortada iba pegada a la última letra y podía ser su palo («pwd» leído «pwc», con el cursor apagado en
        # su parpadeo): leído entero, si sale la orden tal cual, era eso
        alt = _ocr_verdict(rows[:-1] + read([whole]), text, layout)
        if alt[0] == "ok":
            v, score, row, front, seen = alt
    if v in ("duda", "no") and row is not None and score >= 0.85:
        # segunda opinión: el mismo renglón leído a otra escala; si ahora es la orden tal cual, era cosa de la lectura
        again = dict(row, text=_read_band(after, row["band"], 1 if row["h"] < 24 else 2))
        v2 = _ocr_verdict([again], text, layout)
        if v2[0] == "ok":
            v, score, front, seen = v2[0], v2[1], v2[3], v2[4]
    if v in ("no", "otro", "mayus") and reader is not None and chk["ok"] is None and chk.get("unsure") is not None:
        # «no», «otro» y «mayus» solo con prueba: si el lector exacto ve las celdas justas y ha comprobado al menos la
        # mitad de las letras (o alguna que cambiaría con el otro teclado o con las mayúsculas), lo que no sabe leer
        # no es un error de tecleo («&&» leído «66», una «i» leída «l»): solo una duda
        sure = [i for i, c in enumerate(text) if c != " " and i not in chk["unsure"]]
        if (v == "no" and 2 * len(sure) >= sum(c != " " for c in text)) or \
                (v == "otro" and any(_other(text[i], layout) != text[i] for i in sure)) or \
                (v == "mayus" and any(text[i].swapcase() != text[i] for i in sure)):
            v = "duda"
    if v in ("duda", "no") and reader is not None and _few_unsure(chk, text, layout, seen):
        reader.learn(after, box, chk["y"], text, x=chk["left"])
        return dict(base, verdict="ok", score=1.0)
    q = ocr.fold(text)
    typed_part = ocr.fold(_split(row["text"])[1]) if row and _split(row["text"]) else seen
    out = dict(res, verdict=v, score=round(float(score), 3), front=front, seen=seen,
               short=v == "duda" and bool(typed_part) and q.startswith(typed_part) and len(typed_part) < len(q))
    if row is not None:
        t = row["text"]
        out["left"] = row["x"] + row["w"] * max(0, len(t) - len(text)) / max(len(t), 1)
        out["y"] = row["y"] + row["h"] / 2
        if v == "ok" and reader is not None:      # (desde donde empieza lo tecleado, si se sabe: no desde la sugerencia)
            reader.learn(after, box, chk["y"] or out["y"], text, x=chk["left"])
    return out


# ---------------------------------------------------------------- la salida de la orden

# mensajes de error conocidos (sin acentos, en minúsculas; «…» = cualquier cosa en medio)
ERRORS = (
    "command not found", "orden no encontrada", "no se encontro la orden", "no se ha encontrado la orden",
    "orden … no encontrada",
    "not found, but can be installed", "not found, did you mean", "does not exist", "no existe o la entrada", "permission denied",
    "permiso denegado", "no such file or directory", "no existe el archivo o el directorio", "no existe el archivo o directorio",
    "no existeix el fitxer", "is not recognized as", "no se reconoce como", "commandnotfoundexception", "fullyqualifiederrorid",
    "unable to locate package", "no se ha podido localizar el paquete", "sorry, try again", "lo siento, pruebe otra vez",
    "authentication failure", "fallo de autenticacion", "syntax error", "error de sintaxis", "access is denied",
    "acceso denegado", "connection refused", "conexion rehusada", "name or service not known",
    "temporary failure in name resolution", "is not in the sudoers file", "no esta en el archivo sudoers",
    "error de manipulacion del testigo de autenticacion", "no se ha cambiado la contrasena", "could not be found",
    "request dismissed", "ya existe", "already exists", "no existe", "file exists", "el archivo ya existe",
    "directory not empty", "el directorio no esta vacio", "no se pudo bloquear", "could not get lock",
    "fallo temporal en la resolucion del nombre", "error de sistema", "system error", "net helpmsg",
    "destination host unreachable", "host de destino inaccesible", "100% packet loss", "100% perdidos",
    "could not find host", "no se pudo encontrar el host", "no pudo encontrar el host", "error al liberar la interfaz",
    "error al renovar la interfaz", "unknown host", "network is unreachable",
    "la red es inaccesible", "failed to start", "unit … not found", "could not resolve", "operacion no permitida",
    "operation not permitted", "usuario … no existe",
    # la consola de los aparatos Cisco (Packet Tracer)
    "invalid input detected", "incomplete command", "ambiguous command", "unknown command or computer name",
    "bad mask", "overlaps with")
# Los fallos de los coreutils (los de siempre y los nuevos, uutils, que dicen algunos con otras palabras: «El archivo
# existe», sin «ya»), cada uno con sus tres idiomas en la misma fila (inglés, castellano, catalán; sin acentos, como los
# deja `ocr.norm`), para que no vuelva a faltar uno (HR-12).
_COREUTILS = (
    ("file exists", "el archivo existe", "el fitxer existeix"),
    ("already exists", "el archivo ya existe", "el fitxer ja existeix"),
    ("cannot create", "no se puede crear", "no es pot crear"),
    ("directory not empty", "el directorio no esta vacio", "el directori no es buit"),
    ("not a directory", "no es un directorio", "no es un directori"),
    ("is a directory", "es un directorio", "es un directori"),
    ("invalid argument", "argumento invalido", "argument no valid"),
    ("invalid option", "opcion invalida", "opcio no valida"),
    ("unrecognized option", "opcion no reconocida", "opcio no reconeguda"),
    ("missing operand", "falta un operando", "falta un operand"),
)
# (M1) Lo que dice Ubuntu cuando a una orden le faltan permisos de administrador, en inglés, castellano y catalán (sin
# acentos ni apóstrofos, como los deja `ocr.norm`): los de la biblioteca de C («Permission denied», «Operation not
# permitted»; en catalán «S'ha denegat el permís» y «L'operació no és permesa») y los de los programas que avisan con
# sus palabras (apt: «are you root?» / «¿es usted superusuario?»; mount, ufw, dmidecode… «must be root», «only root»)
ROOT_ERRORS = (
    "permission denied", "permiso denegado", "denegat el permis", "permis denegat",
    "operation not permitted", "operacion no permitida", "operacio no es permesa", "operacio no permesa",
    "are you root", "es usted superusuario", "eres superusuario", "sou root", "sou superusuari",
    "must be root", "must be run as root", "must be superuser", "need to be root", "only root can",
    "requires root privileges", "superuser privileges", "privilegios de superusuario", "privilegis de superusuari",
    "debe ser root", "tiene que ser root", "ha de ser root", "cal ser root")
# (REV-10) `ROOT_ERRORS` NO se suma a `ERRORS`: sirve solo a `needs_root` (el Asistente). La pestaña «Código» ve los
# mismos errores que antes de M1 (notas, revisor, `NoRetry`): cambiar eso es decisión del dueño
ERRORS = tuple(dict.fromkeys(ERRORS + tuple(e for fila in _COREUTILS for e in fila)))


def _err_rx(e):
    """La expresión con la que se busca un error en el texto aplanado (sin espacios; «…» = cualquier trozo corto)."""
    return re.compile(".{0,40}?".join(re.escape(p.replace(" ", "")) for p in e.split("…")))


_ERR_RX = [(e, _err_rx(e)) for e in ERRORS]
_ROOT_RX = [_err_rx(e) for e in ROOT_ERRORS]


def errors_in(text):
    """Los mensajes de `ERRORS` que salen en un texto (tolerando espacios perdidos o de más). Uno que sale DENTRO de otro
    más largo no se repite («ya existe» dentro de «el archivo ya existe», «es un directorio» dentro de «no es un
    directorio»): el aviso dice cada fallo una vez."""
    flat = ocr.norm(text).replace(" ", "")
    vistos = [(e, m.span()) for e, rx in _ERR_RX for m in [rx.search(flat)] if m]
    return [e for e, (a, b) in vistos
            if not any(a2 <= a and b <= b2 and b2 - a2 > b - a for _, (a2, b2) in vistos)]


def _merge(exact, seen):
    """Un renglón que el lector exacto lee a medias (U+FFFD en las celdas que no conoce: los dibujos de `tree`, un
    emoji) completado con lo que lee el lector de pantalla en esos huecos. Las celdas que el exacto conoce mandan: así
    0/O, 1/l/I/|, 5/S y 8/B no se confunden."""
    # se comparan sin espacios (el lector de pantalla se come los huecos entre columnas: «loUNKNOWN127.0.0.1/8») y los
    # huecos se ponen después donde el exacto ve celdas vacías
    flat, s = exact.replace(" ", ""), "".join(seen.split())
    got = list(flat)
    for op, a1, a2, b1, b2 in difflib.SequenceMatcher(None, flat, s, autojunk=False).get_opcodes():
        if op in ("delete", "replace"):                  # cada desconocida, con lo que el otro lee en su sitio
            scale = (b2 - b1) / (a2 - a1)
            for i in range(a1, a2):
                if flat[i] == glyphs.UNKNOWN:
                    got[i] = s[b1 + round((i - a1) * scale):b1 + round((i - a1 + 1) * scale)] if op == "replace" else ""
        # («insert»: lo que el otro lector pone de más; el exacto ve todas las celdas con tinta)
    it = iter(got)
    return " ".join("".join(c if c == " " else next(it) for c in exact).split())


def _exact(reader, png, box):
    """(renglones del lector exacto, ancho de celda) si ya conoce la letra de esta terminal; si no, ([], 0)."""
    if reader is None or not reader.knows(png, box):
        return [], 0
    return reader.read(png, box), reader.grid(png, box)["cw"]


def _all_rows(before, after, box, reader):
    """Los renglones de la terminal que hacen falta para la salida: exactos si se puede (consola de texto, o un `reader`
    que ya conoce la letra de esta terminal: lo que no conoce de un renglón lo completa el lector de pantalla, y lo que
    sí conoce manda); si no, los que han cambiado leídos uno a uno con el lector de pantalla (o la zona entera de una
    vez si son muchos). Los leídos enteros por el exacto llevan "exact"."""
    rows = _console_rows(after, box)
    if rows is not None:
        return [dict(r, exact=True) for r in rows]
    bands = _bands(after, box)
    x0, y0, x1, y1 = box
    ga, gb = _img(after)[1][y0:y1, x0:x1], _img(before)[1][y0:y1, x0:x1]
    if ga.shape == gb.shape:
        ys = np.where((np.abs(ga.astype(np.int16) - gb) > 30).any(axis=1))[0]
        if len(ys):                                      # desde un renglón por encima de lo cambiado (la orden)
            top = ys[0] + y0
            above = [b for b in bands if b[1] < top]
            bands = above[-1:] + [b for b in bands if b[1] >= top]
    exact, cw = _exact(reader, after, box)

    def mine(b):                                         # lo que lee el exacto en esa franja (solo dentro de ella)
        yc = (b[0] + b[1]) / 2
        r = next((r for r in exact if r["y"] - 1 <= yc < r["y"] + r["h"] + 1), None)
        if r is None:
            return None
        text = r["text"][max(0, int((b[2] - r["x"]) // cw)):max(0, int((b[3] - r["x"]) // cw) + 1)]
        return text.strip(), text.count(glyphs.UNKNOWN)
    found = [mine(b) for b in bands]
    if sum(f is None or f[1] > 0 for f in found) > 12:
        mark = _mark(after) or (0, 0, 0, 0)               # (lo que cae en la marca de agua no es de la consola)
        items = [it for it in ocr.read(after, zone=box) if it["y"] + it["h"] >= bands[0][0] - 2
                 and not (it["x"] >= mark[0] - 4 and it["y"] + it["h"] / 2 >= mark[1] and it["y"] + it["h"] / 2 <= mark[3])]
        lines = ocr.rows(items)
        if not exact:
            return [dict(r, w=0.0) for r in lines]

        def seen(b):
            return " ".join(r["text"] for r in lines if b[0] - 2 <= r["y"] + r["h"] / 2 <= b[1] + 2)
    else:
        def seen(b):
            return _read_band(after, b)
    rows = []
    for b, f in zip(bands, found):
        text, unknown = f or ("", 1)
        if unknown or not text:
            text = _merge(text, seen(b)) if text and unknown < len(text.replace(" ", "")) else seen(b).strip()
        rows.append({"text": " ".join(text.split()) if f and not unknown else text, "x": float(b[2]), "y": float(b[0]),
                     "h": float(b[1] - b[0] + 1), "w": float(b[3] - b[2] + 1), "full": _full(b, box),
                     "exact": bool(f and text and not unknown)})
    return [r for r in rows if not _empty(r["text"])]


def _cmd_end(rows, cmd):
    """Número del primer renglón de la salida de `cmd` (después del renglón —o renglones— donde está escrita)."""
    q = ocr.fold(cmd)
    if not q:
        return 0
    for n in range(len(rows) - 1, -1, -1):
        sp = _split_at(rows, n)
        if not sp or not sp[1]:
            continue
        got, m = ocr.fold(sp[1]), n
        if not (q.startswith(got[:max(3, len(got) - 2)]) or difflib.SequenceMatcher(None, q[:len(got)], got).ratio() >= 0.8):
            continue
        while len(got) < len(q) - 2 and m + 1 < len(rows) and not _split(rows[m + 1]["text"]) and \
                not _KALI_HEAD.match(_bare(rows[m + 1]["text"])):
            m += 1                                       # la orden larga sigue en el renglón de debajo
            got += ocr.fold(rows[m]["text"])
        return m + 1
    # sin indicador reconocible: el último renglón que acaba como la orden
    for n in range(len(rows) - 1, -1, -1):
        f = ocr.fold(rows[n]["text"])
        if len(f) > len(q) and difflib.SequenceMatcher(None, q, f[-len(q):], autojunk=False).ratio() >= 0.9:
            return n + 1
    return 0


def output(before, after, box, cmd, prompt="", reader=None):
    """La salida de la última orden: {"rows", "text", "errors", "back", "last", "waiting"}. `rows` = los renglones
    por debajo del de la orden (si ya no se ve, todos), sin los avisos del sistema y sin el indicador del final.
    `errors` = mensajes de error conocidos de ESA salida; `back` = ha vuelto el indicador. (`prompt`, el indicador
    conocido, se acepta por compatibilidad: el renglón de la orden se reconoce por su forma.)"""
    rows = _painted(_all_rows(before, after, box, reader), box)
    body = _body(rows)
    wait = waiting(rows, cmd)
    start = _cmd_end(body, cmd)      # 0: no se ha encontrado el renglón de la orden (`found` False: son todos)
    out = body[start:]
    if out and wait in ("prompt", "leftover") and _split_at(out, len(out) - 1, _bare(out[-1]["text"])):
        out = out[:-1]
    if out and wait in ("prompt", "leftover") and _KALI_HEAD.match(_bare(out[-1]["text"])):
        out = out[:-1]                                   # el indicador de Kali es de dos renglones: la cabecera tampoco
    text = "\n".join(r["text"] for r in out)
    return {"rows": out, "text": text, "errors": errors_in(text), "back": wait == "prompt",
            "last": body[-1]["text"] if body else "", "waiting": wait, "found": bool(start)}


def expected(out, wanted):
    """¿Sale en la salida alguno de los textos `A|B`? Cada uno, entero en un mismo renglón (o en uno que llega al borde
    y sigue en el siguiente), con sus cifras exactas y en su sitio («0% packet loss» no está en «100% packet loss») y
    las palabras como palabra entera («UP» no está en «DOWN» ni en «LOWER_UP»). Tolerante a la lectura."""
    lines = _out_lines(out)
    for alt in (a.strip() for a in wanted.split("|")):
        if alt and any(_has(line, alt) for line in lines):
            return True
        if alt and _ANYTHING.search(alt):
            # (práctica real del 25-12: `ha_de_sortir "1.*tornavisos 12"` tras `cat -n`) un «.*» en medio no es texto que
            # vaya a salir: quiere decir «lo que sea». Vale si TODOS los trozos están en un mismo renglón.
            parts = [p for p in _ANYTHING.split(alt) if p.strip()]
            if parts and any(_in_order(line, parts) for line in lines):
                return True
    if any(_perm_seen(out, alt.strip()) for alt in wanted.split("|")):
        return True
    return _expected_translated(lines, wanted)


def _expected_translated(lines, wanted):
    """(Práctica real del 25-12: se esperaba «No such file or directory» y el servidor, que está en castellano, escribió «No
    existe el archivo o el directorio»: paso dudoso sin motivo.) Un mensaje de error del sistema es el mismo en el idioma
    que sea: se mira también la salida con sus frases de error puestas en inglés. Solo cambia renglones que las lleven."""
    try:
        import buscar
        moved = [en for line, en in ((line, buscar.en_ingles(line)) for line in lines) if en != line]
    except Exception:
        return False
    return any(alt and any(_has(line, alt) for line in moved) for alt in (a.strip() for a in wanted.split("|")))


def _in_order(line, parts):
    """¿Están los trozos en el renglón, cada uno DETRÁS del anterior? (REV5: «root.*1000» se daba por bueno con «1000 x
    root», y «ok.*ok» con un solo «ok».) Se corta por palabras enteras, que es como compara `_has`."""
    rest = line
    for p in parts:
        cut = next((m.end() for m in re.finditer(r"\S+", rest) if _has(rest[:m.end()], p)), None)
        if cut is None:
            return False
        rest = rest[cut:]
    return True


_ANYTHING = re.compile(r"\s*\.[*+]\??\s*")      # «.*», «.+», «.*?» escritos en una comprobación como si fuera una expresión regular


_PERM_FIELD = re.compile(r"^\s*([-dlbcps1|][-rwxsStT5—–]{9})[.+@]?(?=\s|$)")


def perm_string(octal):
    """«2770» → «rwxrws---», «644» → «rw-r--r--»: unos permisos en número, como los escribe `ls -l`. "" si no son tres
    o cuatro cifras del 0 al 7."""
    o = str(octal or "").strip()
    if not re.fullmatch(r"[0-7]{3,4}", o):
        return ""
    special, out = (int(o[0]) if len(o) == 4 else 0), ""
    for k, c in enumerate(o[-3:]):
        v = int(c)
        if special & (4 >> k):
            x = ("s" if k < 2 else "t") if v & 1 else ("S" if k < 2 else "T")
        else:
            x = "x" if v & 1 else "-"
        out += ("r" if v & 4 else "-") + ("w" if v & 2 else "-") + x
    return out


def _perm_seen(out, alt):
    """(Práctica real del 25-12: `ls -ld carpeta` y `ha_de_sortir "2770"`.) `ls -l` no escribe los permisos en número:
    «2770» es «drwxrws---». Se da por visto si la salida es UN solo renglón de listado y sus permisos son justo esos; con
    varios renglones no se sabe de cuál se habla (decide quien mira la pantalla)."""
    want = perm_string(alt)
    if not want:
        return False
    if isinstance(out, dict):
        rows = [r["text"] for r in out["rows"]] if out.get("rows") else str(out.get("text") or "").splitlines()
    else:
        rows = str(out or "").splitlines()
    seen = [m.group(1) for m in (_PERM_FIELD.match(row) for row in rows) if m]
    return len(seen) == 1 and seen[0][1:].translate({ord("5"): "s", ord("—"): "-", ord("–"): "-"}) == want


def _out_lines(out):
    """Los renglones de una salida, y además unidos los que llegan al borde con el que los sigue."""
    if not isinstance(out, dict):
        return out.splitlines()
    if not out.get("rows"):
        return out["text"].splitlines()
    lines, cur = [], ""
    for r in out["rows"]:
        lines.append(r["text"])
        cur += r["text"]
        if not r.get("full"):
            if cur != r["text"]:
                lines.append(cur)
            cur = ""
    if cur:
        lines.append(cur)
    return lines


_TWIN_RX = {c: "[o0]" for c in "o0"} | {c: "[l1i|]" for c in "l1i|"} | {c: "[s5]" for c in "s5"}
_EDGES = ".,;:!?¿¡()[]{}<>\"'«»"


@functools.lru_cache(maxsize=512)
def _pattern(alt):
    """`alt` como expresión: espacios opcionales, letras gemelas iguales y palabras y cifras enteras en los bordes
    («active» no está en «inactive», ni «reachable» en «unreachable»). Una letra con tilde o diéresis, la ñ o la ç
    casan también con su letra sin tilde o con otro carácter cualquiera (el lector lee «cami6 placa Espana pingui»), y el
    punto volado de «l·l», con uno o con ninguno; lo demás, igual de exigente («camio» no está en «camión»)."""
    a = ocr.norm(alt)
    parts = []
    for c in re.sub(r"\s+", " ", alt.strip()).lower():
        n = ocr.norm(c)
        if c == " ":
            parts.append(r"\s*")
        elif c == "·":
            parts.append(r"\S?")
        elif n != c and len(n) == 1 and n.isalpha():
            parts.append(r"\S")
        else:
            parts.extend(_TWIN_RX.get(k, re.escape(k)) for k in n)
    body = "".join(parts)
    head = r"(?<![\w.])" if a[0].isdigit() else r"(?<!\w)" if a[0].isalpha() else ""
    tail = r"(?!\w|[.,]\d)" if a[-1].isdigit() else r"(?!\w)" if a[-1].isalpha() else ""
    return re.compile(head + body + tail)


def _has(line, alt):
    """¿Sale `alt` entero en el renglón, tolerando lo que el lector confunde?"""
    if _pattern(alt).search(ocr.norm(line)):
        return True
    k, words, want = len(alt.split()), line.split(), alt.strip(_EDGES)
    return any(ocr.same(" ".join(words[i:i + size]).strip(_EDGES), want)
               for size in (k - 1, k, k + 1) if size > 0 for i in range(len(words) - size + 1))


# ---------------------------------------------------------------- órdenes

_STAYS = {"nano", "vi", "vim", "nvim", "less", "more", "man", "top", "htop", "watch", "telnet", "ftp", "sftp", "ssh", "su",
          "netdiscover", "msfconsole", "visudo", "cfdisk", "wireshark", "tcpdump", "adduser", "passwd", "screen", "tmux",
          "nmtui", "mc", "xfreerdp", "xfreerdp3", "remmina", "vipw", "vigr"}
_SHELLS = {"mysql", "mariadb", "psql", "python", "python3", "bash", "sh", "zsh", "powershell", "pwsh", "cmd", "nslookup",
           "bc", "diskpart", "sqlite3", "irb", "node"}
_DISKS = {"fdisk", "gdisk", "parted"}


def _words(cmd):
    """Las palabras de la última orden de una cadena, sin sudo, time, nohup, env ni VAR=valor delante."""
    w = re.split(r"&&|;|\|\|", cmd)[-1].split()
    while w and (w[0] in ("sudo", "time", "nohup", "env", "exec") or re.fullmatch(r"\w+=\S*", w[0])):
        w = w[1:]
        while w and w[0].startswith("-") and w[0] not in ("-i", "-s"):
            w = w[2:] if w[0] in ("-u", "-g") else w[1:]
    return w


def stays_open(cmd):
    """¿Después de esta orden la terminal NO vuelve a su indicador de siempre? (editor, paginador, otra sesión, un
    servidor que no acaba…)."""
    last = cmd.split("|")[-1].split()
    if "|" in cmd and last and last[0] in ("more", "less"):
        return True
    w = _words(cmd)
    if not w:
        return False
    first = w[0].split("/")[-1].lower().removesuffix(".exe")
    if first in ("-i", "-s"):
        return True                                      # sudo -i, sudo -s: otra sesión
    if first in _STAYS:
        return not (first == "netdiscover" and "-P" in w) and not (first == "top" and "-b" in w)
    if first in ("tail", "journalctl") and ("-f" in w or "--follow" in w):
        return True
    if first in _DISKS:
        return "-l" not in w and len(w) >= 2
    if first == "crontab":
        return "-e" in w
    if first in ("nc", "ncat", "netcat"):
        return "-l" in w or any(a.startswith("-") and "l" in a for a in w[1:])
    if first in ("python", "python3") and "-m" in w and "http.server" in w:
        return True
    if first == "ping" and "-t" in w:
        return True
    if first in ("mysql", "mariadb", "psql", "sqlite3"):
        return not any(a in ("-e", "--execute", "-c") for a in w)
    return first in _SHELLS and len(w) == 1


def is_pager(cmd):
    """¿La orden enseña algo página a página (more, less, man) y se sale con q?"""
    w = _words(cmd.split("|")[-1])
    return bool(w) and w[0] in ("more", "less", "man")


def asks_sudo(cmd):
    """¿La orden empieza por sudo (o lleva «| sudo», «&& sudo», «; sudo»)?"""
    return bool(re.search(r"(^|[|;&]\s*)sudo\b", cmd.strip()))


# (M1) delante de estas no se pone sudo: las internas de la shell («sudo cd» no existe: sudo solo lanza programas, y
# «sudo export…» no cambiaría esta shell), los alias de Ubuntu (sudo no los conoce), lo que ya cambia de usuario y lo que
# conecta con otro equipo (su «Permission denied (publickey)» es de la otra máquina: con sudo sigue igual)
_NO_SUDO = frozenset((
    "cd", "source", ".", "export", "alias", "unalias", "set", "unset", "exit", "logout", "history", "pushd", "popd",
    "dirs", "umask", "ulimit", "read", "eval", "exec", "type", "hash", "jobs", "fg", "bg", "wait", "trap", "shopt",
    "declare", "typeset", "local", "readonly", "builtin", "command", "let", "disown", "suspend", "enable", "complete",
    "shift", "return", "ll", "la", "l", "sudo", "su", "doas", "pkexec", "runuser",
    "ssh", "scp", "sftp", "rsync", "git", "ftp", "telnet", "smbclient", "mysql", "psql",
    # (REV-11) intérpretes (si el guion falla a medias, repetirlo entero como root rehace lo ya hecho), editores,
    # paginadores y órdenes que preguntan (con sudo abren un editor o esperan una respuesta que nadie escribe)
    "sh", "bash", "dash", "zsh", "fish", "ksh", "csh", "tcsh", "python", "python2", "python3", "perl", "ruby", "node",
    "nodejs", "php", "lua", "irb", "ipython", "ipython3", "visudo", "vipw", "vigr", "crontab", "passwd", "chpasswd",
    "adduser", "nano", "pico", "vi", "vim", "nvim", "view", "vimdiff", "emacs", "ed", "joe", "mcedit", "sudoedit",
    "less", "more", "most", "man", "info", "fdisk", "gdisk", "cfdisk", "parted", "dpkg-reconfigure"))
_ASKS_APT = frozenset(("install", "reinstall", "remove", "purge", "upgrade", "full-upgrade", "dist-upgrade",
                       "autoremove", "autopurge", "build-dep"))


def _apt_asks(words):
    """(REV-11) ¿Es apt/apt-get/aptitude/dpkg y va a preguntar [Y/n]? (instala, quita o actualiza sin -y/--yes/
    --assume-yes). dpkg no tiene -y: cuando instala o quita siempre se da por que puede preguntar."""
    prog = words[0].lower()
    if prog == "dpkg":
        return any(w.lstrip("-") in _ASKS_APT or w in ("-i", "-r", "-P", "--configure", "-a") for w in words[1:])
    if prog not in ("apt", "apt-get", "aptitude"):
        return False
    yes = any(w in ("--yes", "--assume-yes") or re.fullmatch(r"-[a-z]*y[a-z]*", w) for w in words[1:])
    return not yes and any(w in _ASKS_APT for w in words[1:])


def needs_root(text):
    """(M1) ¿La salida de una orden dice que le faltaban permisos de administrador (`ROOT_ERRORS`)?"""
    flat = ocr.norm(text or "").replace(" ", "")
    return any(rx.search(flat) for rx in _ROOT_RX)


def with_sudo(cmd):
    """(M1) La misma orden con «sudo » delante, o "" si ponérselo no es correcto o no está claro: si ya lleva sudo (o es
    otra manera de cambiar de usuario), si es una orden interna de la shell o un alias (`_NO_SUDO`), si el programa es
    una ruta («./guion.sh», «/srv/x/notas.txt»: el permiso que falta es el de ejecutarlo, y sudo no lo da), si empieza
    por una variable («LANG=C ls»), y si lleva redirecciones (`>`, `>>`, `<`: el archivo lo abre la shell del alumno, no
    la orden; sudo delante no lo arregla), tuberías, `&&`, `;`, `&` o `$( )` (sudo solo valdría para el primer trozo y no
    se sabe cuál ha fallado). Lo que no está claro sigue el camino de siempre."""
    cmd = str(cmd or "").strip()
    if not cmd or "\n" in cmd or "`" in cmd or "$(" in cmd:
        return ""
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        words = list(lex)
    except ValueError:      # comillas sin cerrar
        return ""
    if not words or any(w and all(c in "();<>|&" for c in w) for w in words):
        return ""
    prog = words[0]
    if "=" in prog or not re.fullmatch(r"[A-Za-z0-9_.+-]+", prog) or prog.lower() in _NO_SUDO:
        return ""
    if re.fullmatch(r"(python|perl|ruby|php|node)[0-9.]*", prog.lower()) or _apt_asks(words):
        return ""
    return "sudo " + cmd


_HOPS = frozenset(("telnet", "login", "newgrp", "machinectl", "rlogin", "mosh"))
_ROOTS = ("sudo", "doas", "pkexec")
_INNER_SHELLS = frozenset(("bash", "sh", "zsh", "dash", "fish", "ksh"))
_BOXES = ("docker", "podman", "lxc", "kubectl", "incus", "vagrant")
_SSH_VALUE = frozenset("bcDEeFIiJLlmOopQRSWw")      # opciones de ssh que llevan un valor detrás


def changes_session(cmd):
    """(REV-1b) ¿Después de esta orden la terminal ya no es la de la sesión del alumno? `su`, `sudo -i`/`-s`,
    `sudo su`, `sudo bash`, `ssh equipo`, `docker exec -it`… (otro usuario, otro equipo u otro sistema dentro). NO lo
    que hace su trabajo y vuelve (práctica real del 25-12: tras `sudo sh -c "echo … > archivo"` ya no se repetía nada
    con sudo en toda la terminal): `sudo sh -c "…"`, `sudo bash guion.sh`, `su -c "…" usuario`, `ssh equipo orden`,
    `sudo -i orden`. De una orden encadenada (`;`, `&&`, tuberías) se mira cada trozo. Si no se entiende la orden, se
    da por que sí: lo que viene detrás no se repite solo con sudo."""
    try:
        lex = shlex.shlex(str(cmd or ""), posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        toks = list(lex)
    except ValueError:
        return True
    parts, cur = [], []
    for tok in toks:
        if tok and set(tok) <= set(";&|()"):
            parts.append(cur)
            cur = []
        else:
            cur.append(tok)
    return any(_hops(p) for p in parts + [cur] if p)


def _prog(word):
    return word.rsplit("/", 1)[-1].lower()


def _hops(words, other=False):
    """¿Este trozo (una orden sola) deja la terminal en otra sesión? `other`: ya se ejecuta como otro usuario o en otro
    equipo (detrás de sudo, ssh, chroot…): ahí un intérprete que se queda abierto también cuenta."""
    words = _unwrap(words)
    while words and _prog(words[0]) in _ROOTS:
        words, other = words[1:], True
        while words and words[0].startswith("-"):
            words = words[1:] if not re.fullmatch(r"-[ugCDhpRrTt]|--(user|group)", words[0]) else words[2:]
        if not words:
            return True      # «sudo», «sudo -i», «sudo -s», «sudo -u usuario -i»: una sesión de otro
        words = _unwrap(words)
    if not words:
        return False
    prog, rest = _prog(words[0]), words[1:]
    if prog in _INNER_SHELLS:
        return other and _shell_stays(rest)
    if prog in ("screen", "tmux", "byobu"):
        return other      # (como otro usuario, lo de dentro ya no es la sesión del alumno)
    if prog == "su":
        return not any(w in ("-c", "--command", "--session-command")
                       or w.startswith(("--command=", "--session-command=")) for w in rest)
    if prog == "runuser":
        if "--" in rest:
            return _hops(rest[rest.index("--") + 1:], True)
        return not any(w in ("-c", "--command", "--session-command") or w.startswith("--command=") for w in rest)
    if prog == "ssh":
        remote = _ssh_command(rest)
        return _hops(remote, True) if remote else True
    if prog == "chroot":
        args = [w for w in rest if not w.startswith("-")]
        return _hops(args[1:], True) if len(args) > 1 else True
    if prog in _HOPS:
        return True
    if prog in _BOXES:
        low = [w.lower() for w in rest]
        if any(w in ("attach", "shell", "ssh") for w in low):
            return True
        if any(w in ("exec", "run") for w in low):
            if "--" in rest:
                return _hops(rest[rest.index("--") + 1:], True)
            return any(w in ("--interactive", "--tty", "--stdin") or re.fullmatch(r"-[a-z]*[it][a-z]*", w) for w in low)
    return False


_WRAPS = frozenset(("env", "exec", "command", "builtin", "nohup", "time", "setsid", "nice", "ionice", "stdbuf", "timeout"))


def _unwrap(words):
    """Sin lo que solo envuelve a la orden de verdad: `VAR=valor`, `env`, `nohup`, `time`, `nice -n 5`, `timeout 10`…"""
    words = list(words)
    while words:
        p = _prog(words[0])
        if re.fullmatch(r"[A-Za-z_]\w*=.*", words[0]):
            words = words[1:]
        elif p in _WRAPS:
            words = words[1:]
            while words and (words[0].startswith("-") or re.fullmatch(r"[A-Za-z_]\w*=.*", words[0])
                             or (p in ("timeout", "nice") and re.fullmatch(r"[\d.]+[smhd]?", words[0]))):
                words = words[1:]
        else:
            break
    return words


def _shell_stays(rest):
    """¿`bash`/`sh` con esos argumentos se queda abierto? No si lleva `-c "orden"` o un guion: hace su trabajo y vuelve."""
    return not any(not w.startswith("-") or re.fullmatch(r"-[A-Za-z]*c[A-Za-z]*", w) for w in rest if w != "--")


def _ssh_command(rest):
    """Lo que `ssh` ejecuta en el otro equipo, o [] si abre una sesión. Las opciones pueden ir delante o detrás del
    destino (`ssh equipo -t` abre una sesión; `ssh equipo -p 22 hostname` ejecuta `hostname` y vuelve)."""
    k, host = 0, False
    while k < len(rest):
        w = rest[k]
        if w == "--" and not host:
            k += 1
        elif w.startswith("-") and len(w) > 1:
            k += 2 if len(w) == 2 and w[1] in _SSH_VALUE else 1
        elif host:
            return rest[k:]
        else:
            host, k = True, k + 1
    return []


def restarts(cmd):
    """"reboot" o "poweroff" si la orden reinicia o apaga la máquina; None si no."""
    for part in re.split(r"&&|;|\|\|", cmd):
        w = [x.lower() for x in _words(part)]
        if not w:
            continue
        head, args = w[0], w[1:]
        if head == "shutdown":
            if any(a in ("-c", "/a", "/l", "--help", "/?") for a in args):
                continue
            if any(a in ("-r", "/r", "--reboot", "/g") for a in args):
                return "reboot"
            return "poweroff"
        if head == "reboot" or (head == "systemctl" and args[:1] == ["reboot"]) or (head == "init" and args == ["6"]) \
                or head == "restart-computer":
            return "reboot"
        if head in ("poweroff", "halt") or (head == "systemctl" and args[:1] in (["poweroff"], ["halt"])) \
                or (head == "init" and args == ["0"]) or head == "stop-computer":
            return "poweroff"
    return None


def _ab(word, full, least=2):
    """¿`word` es `full` abreviada como deja el IOS de Cisco («conf» por «configure»)?"""
    return len(word) >= least and full.startswith(word)


def cisco_next(prompt, cmd):
    """El indicador que debe salir en una consola Cisco tras `cmd` estando en `prompt`; None si no cambia de modo."""
    m = re.match(r"^([A-Za-z][\w.-]*)(?:\(([\w-]+)\))?([>#])", _bare(prompt))
    w = cmd.strip().lower().split()
    if not m or not w:
        return None
    name, mode, sign = m.group(1), m.group(2), m.group(3)
    new = (name, mode, sign)
    if sign == ">":
        if _ab(w[0], "enable"):
            new = (name, None, "#")
    elif mode is None:
        if _ab(w[0], "configure", 4) and (len(w) == 1 or _ab(w[1], "terminal", 1)):
            new = (name, "config", "#")
        elif _ab(w[0], "disable", 4):
            new = (name, None, ">")
    else:
        if w[0] == "end" or (_ab(w[0], "exit") and mode == "config"):
            new = (name, None, "#")
        elif _ab(w[0], "exit", 2):
            new = (name, "config", "#")
        elif _ab(w[0], "hostname", 4) and len(w) > 1 and mode == "config":
            new = (cmd.split()[1], mode, "#")
        elif _ab(w[0], "interface", 3) and len(w) > 1:
            new = (name, "config-if-range" if _ab(w[1], "range", 1) else "config-if", "#")
        elif w[0] == "router" and len(w) > 1:
            new = (name, "config-router", "#")
        elif w[0] == "line" and len(w) > 1:
            new = (name, "config-line", "#")
        elif w[0] == "vlan" and len(w) > 1 and mode == "config":
            new = (name, "config-vlan", "#")
    if new == (name, mode, sign):
        return None
    return f"{new[0]}({new[1]}){new[2]}" if new[1] else f"{new[0]}{new[2]}"


# ---------------------------------------------------------------- leer un dato


def _plain(s):
    """En minúsculas y sin acentos, con el mismo largo (para buscar y luego cortar el texto original)."""
    return "".join(unicodedata.normalize("NFKD", c)[:1] or c for c in s).lower()


def _value(text, kind):
    if kind.startswith("re:"):
        m = re.search(kind[3:], text)
        return (m.group(1) if m.groups() else m.group()) if m else None
    if kind == "linia":
        return text.strip(" .:=\t") or None
    got = ocr.values(text, kind)
    return got[0] if got else None


def _right_of(line, anchor):
    """Lo que hay a la derecha del ancla en el renglón, o None si el ancla no está (tolerando la lectura)."""
    i = _plain(line).find(_plain(anchor))
    if i >= 0:
        return line[i + len(anchor):]
    k = len(anchor.split())
    spans = [m.span() for m in re.finditer(r"\S+", line)]
    for i in range(len(spans) - k + 1):
        if ocr.same(line[spans[i][0]:spans[i + k - 1][1]], anchor):
            return line[spans[i + k - 1][1]:]
    return None


def pick(rows, kind, near=""):
    """Un dato de la salida: `kind` = "ip", "mac", "numero", "paraula", "linia" o "re:<expresión con un grupo>".
    Con `near` (ancla; alternativas con «|»): a la derecha del ancla en su renglón o, si no, en el renglón siguiente.
    Sin él: el primero de ese tipo de arriba abajo. None si no está."""
    lines = [_text(r) for r in rows]
    if not near:
        return next((v for v in (_value(t, kind) for t in lines) if v), None)
    for anchor in (a.strip() for a in near.split("|") if a.strip()):
        for n, line in enumerate(lines):
            right = _right_of(line, anchor)
            if right is None:
                continue
            v = _value(right, kind)
            if v is None and n + 1 < len(lines):
                v = _value(lines[n + 1], kind)
            if v:
                return v
    return None


# ---------------------------------------------------------------- «orden no encontrada»
# (integridad, tarea 1) Para UNA clase de error no hay duda de que la orden no ha hecho nada: el intérprete dice que el
# PROGRAMA de la orden tecleada no existe. Solo cuentan los avisos del propio intérprete (bash, sh, dash, zsh, sudo, el
# «command-not-found» de Ubuntu, cmd y PowerShell) y solo sobre un programa de ESA orden: un «not found» cualquiera de la
# salida (un grep, un registro, apt, cat…) no vale. Los textos van como los deja `ocr.norm` (minúsculas, sin acentos).
_Q = r"['\"«»“”‘’`´]"
_P = r"(?P<p>[^\s:'\"«»“”‘’`´]+)"
_NOT_FOUND = (r"command not found|orden no encontrada|no se encontro la orden|no se ha encontrado la orden|"
              r"no s'ha trobat l'ordre|ordre no trobada|no s'ha trobat l'ordre")
_SHELL = r"(?:-?(?:ba|da|k|z)?sh(?:: line \d+)?: (?:\d+: )?)"
_MISSING_LINE = [re.compile(p) for p in (
    # bash, sh, dash, sudo: «bash: X: command not found», «-bash: X: no se encontró la orden», «X: orden no encontrada»,
    # «sudo: X: command not found»
    r"^(?:%s)?(?:sudo: )?%s: (?:%s)$" % (_SHELL, _P, _NOT_FOUND),
    # dash: «sh: 1: X: not found» (el «not found» a secas, solo con el intérprete delante)
    r"^%s(?:sudo: )?%s: not found$" % (_SHELL, _P),
    # zsh: «zsh: command not found: X»
    r"^zsh: (?:%s): %s$" % (_NOT_FOUND, _P),
    # el «command-not-found» de Ubuntu: «Command 'X' not found, did you mean:», «No se ha encontrado la orden «X»…»,
    # «No s'ha trobat l'ordre «X»…»
    r"^command %s%s%s not found\b" % (_Q, _P, _Q),
    r"^no se ha encontrado la orden %s%s%s" % (_Q, _P, _Q),
    r"^la orden %s%s%s no se ha encontrado" % (_Q, _P, _Q),
    r"^no s'ha trobat l'ordre %s%s%s" % (_Q, _P, _Q),
)]
# cmd y PowerShell: el aviso puede ocupar varios renglones (se busca en todo el texto junto)
_MISSING_TEXT = [re.compile(p) for p in (
    r"(?:^|\s)%s?%s%s? (?:is not recognized as an internal or external command|no se reconoce como un comando interno o "
    r"externo|no es reconeix com (?:a )?(?:una )?ordre interna o externa)" % (_Q, _P, _Q),
    r"(?:^|\s)\S+ ?: (?:the term %s%s%s is not recognized as (?:the|a) name of a cmdlet|el termino %s%s%s no se reconoce "
    r"como nombre de un cmdlet|el terme %s%s%s no es reconeix com a nom d'un cmdlet)"
    % (_Q, _P, _Q, _Q, _P.replace("?P<p>", "?P<p2>"), _Q, _Q, _P.replace("?P<p>", "?P<p3>"), _Q),
    r"(?:^|\s)(?:the term %s%s%s is not recognized as (?:the|a) name of a cmdlet|el termino %s%s%s no se reconoce como "
    r"nombre de un cmdlet)" % (_Q, _P, _Q, _Q, _P.replace("?P<p>", "?P<p2>"), _Q),
)]
# lo que propone el aviso de Ubuntu («command 'mkdir' from deb coreutils», «la orden «mkdir» del paquete deb …»)
_SUGGEST = re.compile(r"^(?:command|la orden|l'ordre) %s(?P<s>[^\s'\"«»“”‘’`´]+)%s (?:from|del paquete|del paquet|de) "
                      % (_Q, _Q))
# «… but can be installed with:» / «… pero se puede instalar con:» / «… però es pot instal·lar amb:»
_CAN_INSTALL = re.compile(r"can be installed with|se puede instalar con|es pot instal\W?lar amb|puede instalarlo con")
_SAYS_MISSING = re.compile(_NOT_FOUND + r"|not recognized|no se reconoce|no es reconeix")
_INSTALL = re.compile(r"^(?:sudo )?(?:apt|apt-get|snap|dnf|yum|zypper|pacman) (?:install|-s) [\w.+-]+(?: [\w.+-]+)*$")


# los separadores de los trozos de una orden (el «&» de «2>&1» o de «&>» no lo es)
_PIECE_SEP = r"\|\||&&|\||;|(?<![<>])&(?!>)"


def pieces(cmd):
    """Los trozos de una orden (tuberías, `&&`, `||`, `;`, `&`), cada uno como sus palabras desde el programa: sin
    `sudo`/`doas` (ni sus opciones), `env`, `VAR=valor`, `nohup`, `time`… delante. Tal como se teclearon."""
    out = []
    for part in re.split(_PIECE_SEP, str(cmd or "")):
        try:
            words = shlex.split(part)
        except ValueError:
            words = part.split()
        words = _unwrap(words)
        while words and _prog(words[0]) in _ROOTS:
            words = words[1:]
            while words and words[0].startswith("-"):
                words = words[1:] if not re.fullmatch(r"-[ugCDhpRrTt]|--(user|group)", words[0]) else words[2:]
            words = _unwrap(words)
        if words and words[0] not in ("(", ")", "{", "}") and words[0].strip("()"):
            out.append([words[0].strip("()"), *words[1:]])
    return out


def programs(cmd):
    """Los programas de una orden: el de cada trozo (`pieces`). Tal como se teclearon."""
    return [w[0] for w in pieces(cmd)]


def _same_prog(seen, typed):
    """¿El programa que nombra el aviso es el tecleado? (como lo deja `ocr.norm`; o, si no, como lo confunde el lector)"""
    a, b = ocr.norm(seen), ocr.norm(typed)
    base = b.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    return bool(a) and (a in (b, base) or ocr.fold(a) in (ocr.fold(b), ocr.fold(base)))


def command_missing(cmd, text):
    """(integridad) Si la salida `text` de la orden `cmd` dice que el programa de la orden (el de cualquiera de sus trozos)
    no existe, {"prog" (como se tecleó), "line" (el renglón del aviso, tal cual), "propone" (la ÚNICA orden que propone
    el propio aviso, o ""), "instalar" (cómo se instala, si el aviso lo dice, o "")}; si no, None."""
    progs = programs(cmd)
    if not progs or _SAYS_MISSING.search(ocr.norm(cmd)):      # (la orden misma escribe la frase: no se puede saber)
        return None
    lines = [ln.strip() for ln in str(text or "").splitlines() if ln.strip()]
    found, at = None, -1
    for n, ln in enumerate(lines):
        t = ocr.norm(ln).replace("’", "'")
        for rx in _MISSING_LINE:
            m = rx.search(t)
            if m:
                prog = next((p for p in progs if _same_prog(m.group("p"), p)), None)
                if prog:
                    found, at = (prog, ln), n
                    break
        if found:
            break
    if not found:
        flat = ocr.norm(" ".join(lines)).replace("’", "'")
        for rx in _MISSING_TEXT:
            for m in rx.finditer(flat):
                names = [v for k, v in m.groupdict().items() if v]
                prog = next((p for p in progs for v in names if _same_prog(v, p)), None)
                if prog:
                    word = ocr.norm(prog)
                    at = next((n for n, ln in enumerate(lines) if word in ocr.norm(ln)), 0)
                    found = (prog, lines[at])
                    break
            if found:
                break
    if not found:
        return None
    prog, line = found
    after = [ocr.norm(ln).replace("’", "'") for ln in lines[at:at + 8]]
    sugg = list(dict.fromkeys(m.group("s") for t in after[1:] for m in [_SUGGEST.search(t)] if m))
    install = ""
    if any(_CAN_INSTALL.search(t) for t in after):
        install = next((ln.strip() for ln in lines[at:at + 8] if _INSTALL.match(ocr.norm(ln)) and "<" not in ln), "")
        install = install or "sudo apt install " + prog.rsplit("/", 1)[-1]
    return {"prog": prog, "line": line, "propone": sugg[0] if len(sugg) == 1 and not install else "", "instalar": install}


def ran_nothing(cmd, prog):
    """(integridad) Con el programa `prog` sin existir, ¿la orden no ha hecho NADA? Solo si `prog` es el programa del
    primer trozo y lo de detrás va todo con `&&` (que no corre si el primero falla). Con `;`, `||`, `&` o una tubería,
    los otros trozos sí se han ejecutado: la orden se ha quedado a medias. Ante la duda (comillas raras), no."""
    parts = re.split("(" + _PIECE_SEP + ")", str(cmd or ""))
    pieces, seps = parts[0::2], parts[1::2]
    if not pieces or any(s != "&&" for s in seps):
        return False
    first = programs(pieces[0])
    return bool(first) and _same_prog(ocr.norm(prog), first[0])
