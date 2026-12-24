"""Ventanas y controles: qué ventana está delante, dónde está el campo de una etiqueta, si una casilla, una opción o un
interruptor está marcado, y si un clic ha cambiado algo de verdad.

Todo se mira en los píxeles de la captura (no hay modelos): se buscan zonas de color liso (el interior de un campo, el
fondo de una ventana) y contornos (el borde de una casilla). Las etiquetas vienen de `ocr.find`: un `hit` con
{"x", "y", "left", "right", "top", "bottom", "h"}. Un `box` es (x0, y0, x1, y1) en píxeles de la pantalla.
Solo depende de `ocr` (para leer el título de una ventana).
"""
import functools
import io

import cv2
import numpy as np
from PIL import Image, ImageDraw

import ocr

FLAT = 6           # un píxel es «liso» si ninguno de sus vecinos se diferencia de él en más de esto (en algún canal)
INK = 70           # distancia de color a partir de la cual un píxel es «tinta» (la marca de una casilla)
DIFF = 24          # distancia de color a partir de la cual un píxel ha cambiado entre dos capturas
FAINT = 6          # lo mismo para un cambio flojito (una fila que se resalta en gris claro): ver `stirred`

# ---------------------------------------------------------------- píxeles


@functools.lru_cache(maxsize=4)
def _img(png):
    """La captura como matriz BGR (solo lectura). Las 4 últimas se guardan: varias funciones miran la misma."""
    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("la captura no es una imagen")
    img.setflags(write=False)
    return img


def _flat(img, lim=FLAT):
    """Máscara de los píxeles de color liso."""
    g = img.astype(np.int16)
    dx = np.abs(g[:, 1:] - g[:, :-1]).max(axis=2) >= lim
    dy = np.abs(g[1:] - g[:-1]).max(axis=2) >= lim
    edge = np.zeros(img.shape[:2], bool)
    edge[:, :-1] |= dx
    edge[:, 1:] |= dx
    edge[:-1] |= dy
    edge[1:] |= dy
    return ~edge


def _pieces(mask, x0=0, y0=0):
    """Los trozos conexos de una máscara: [(x0, y0, x1, y1, píxeles, etiqueta)] y la matriz de etiquetas."""
    n, lab, st, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=4)
    found = [(x0 + int(x), y0 + int(y), x0 + int(x + w), y0 + int(y + h), int(a), i) for i, (x, y, w, h, a) in enumerate(st)]
    return found[1:], lab


def _dist(a, b):
    return int(np.abs(np.asarray(a, int) - np.asarray(b, int)).max())


def _mode(pix):
    """El color más repetido de una lista de píxeles (agrupados de 8 en 8 niveles)."""
    pix = np.asarray(pix).reshape(-1, 3)
    if not len(pix):
        return np.zeros(3, int)
    key = (pix // 8).astype(np.int32)
    key = key[:, 0] * 1024 + key[:, 1] * 32 + key[:, 2]
    top = np.bincount(key).argmax()
    return np.median(pix[key == top], axis=0).astype(int)


def _frame(img, x0, y0, x1, y1, col):
    """Qué parte del contorno de una zona (de 1 a 3 px por fuera) tiene un color distinto del de dentro: un campo de texto
    tiene borde o fondo propio. Devuelve (media de los cuatro lados, el peor lado)."""
    bands = (img[max(0, y0 - 3):y0, x0 + 3:x1 - 3], img[y1:y1 + 3, x0 + 3:x1 - 3],
             img[y0 + 3:y1 - 3, max(0, x0 - 3):x0].transpose(1, 0, 2), img[y0 + 3:y1 - 3, x1:x1 + 3].transpose(1, 0, 2))
    sides = []
    for band in bands:
        far = np.abs(band.astype(np.int16) - np.asarray(col, np.int16)).max(axis=-1) >= FLAT if band.size else np.zeros((1, 1))
        sides.append(float(far.any(axis=0).mean()))
    return sum(sides) / 4, min(sides)


# ---------------------------------------------------------------- campos


def _fields(img, region, h):
    """Los campos de texto que hay en una región: [(x0, y0, x1, y1)]. Un campo es un trozo liso, ancho (≥ 60 px), de
    alto entre 0,75 y 5 veces el de la letra, con un borde o un fondo distinto del de alrededor."""
    x0, y0, x1, y1 = region
    pieces, _ = _pieces(_flat(img[y0:y1, x0:x1]), x0, y0)
    out = []
    for a, b, c, d, area, _i in pieces:
        w, hh = c - a, d - b
        if w < 60 or not (max(12, h * 0.75) <= hh <= max(70, h * 5)) or area < 0.55 * w * hh:
            continue
        col = _mode(img[b:d, a:c])
        mean, worst = _frame(img, a, b, c, d, col)
        if mean >= 0.85 and worst >= 0.6:
            out.append((a, b, c, d))
    return out


def field(png, hit, where="auto"):
    """Un punto (x, y) dentro del campo de texto de una etiqueta, o None. `where`: "dreta" (a su derecha, en su fila),
    "sota" (debajo, bajo la etiqueta), "dins" (la etiqueta está escrita dentro del propio campo), "auto" (a la derecha
    y, si no hay, debajo). El punto cae en la parte de la izquierda del campo (a lo sumo 40 px del borde)."""
    if where not in ("auto", "dreta", "sota", "dins"):
        raise ValueError(f"posición desconocida: {where}")
    img = _img(png)
    H, W = img.shape[:2]
    h, left, right, top, bottom, cy = hit["h"], hit["left"], hit["right"], hit["top"], hit["bottom"], hit["y"]
    region = (0, max(0, int(top - 5 * h)), W, min(H, int(bottom + 10 * h)))        # a lo ancho entero: un campo no se corta
    found = _fields(img, region, h)
    pick = None
    for mode in (("dreta", "sota") if where == "auto" else (where,)):
        if mode == "dreta":
            side = [f for f in found if f[1] <= cy <= f[3] and right - 6 <= f[0] <= right + 480]
            pick = min(side, key=lambda f: f[0], default=None)
        elif mode == "sota":
            side = [f for f in found if bottom - 4 <= f[1] <= bottom + 3.5 * h + 10
                    and min(f[2], right) - max(f[0], left) >= 0.4 * (right - left)]
            pick = min(side, key=lambda f: (f[1], f[0]), default=None)
        elif mode == "dins":
            side = [f for f in found if f[0] <= left + 4 and f[2] >= right - 4 and f[1] <= cy <= f[3]]
            pick = min(side, key=lambda f: (f[2] - f[0]) * (f[3] - f[1]), default=None)
        if pick:
            break
    if not pick:
        return None
    return int(pick[0] + min(40, (pick[2] - pick[0]) / 2)), int((pick[1] + pick[3]) / 2)


# ---------------------------------------------------------------- casillas, opciones e interruptores


def _around(img, box):
    """El color de fondo alrededor de una caja: el más repetido en el anillo de 2 a 5 px por fuera."""
    x0, y0, x1, y1 = box
    ring = [img[max(0, y0 - 5):max(0, y0 - 2), x0:x1], img[y1 + 2:y1 + 5, x0:x1], img[y0:y1, max(0, x0 - 5):max(0, x0 - 2)],
            img[y0:y1, x1 + 2:x1 + 5]]
    return _mode(np.concatenate([r.reshape(-1, 3) for r in ring]))


def _ink(img, region, bg, part=0.0):
    """La «tinta» de una región: los píxeles que se diferencian del color de fondo `bg`. Es el trazo de una casilla, de una
    opción o de un interruptor, sin su alrededor. Con `part`, solo los que se diferencian al menos esa parte del máximo."""
    x0, y0, x1, y1 = region
    far = np.abs(img[y0:y1, x0:x1].astype(np.int16) - bg).max(axis=2)
    return far >= max(20, part * int(far.max()))


def _enclosed(ink):
    """Qué parte de una figura de tinta queda encerrada por su trazo (el trazo y lo de dentro): un aro o una casilla,
    con su punto o su marca, casi toda la caja; una letra abierta, poca."""
    pad = np.pad(1 - ink, 1, constant_values=1).astype(np.uint8)
    cv2.floodFill(pad, np.zeros((pad.shape[0] + 2, pad.shape[1] + 2), np.uint8), (0, 0), 2, flags=4)
    return float((pad != 2).sum()) / (ink.size + 2 * sum(ink.shape) + 4)


def _outlines(img, region, bg, hollow=0.3, clean=True):
    """Los controles huecos de una región (el borde de una casilla, de una opción, de un interruptor): [(x0, y0, x1, y1)].
    Son trozos de tinta con el interior liso o casi todo encerrado por el trazo, así no se confunden con una letra. Con
    `clean`, se quitan las rayas largas y los rabillos de 1 px que se le pegan (el marco de un grupo): no vale para
    un interruptor, que tiene tramos macizos largos."""
    x0, y0, x1, y1 = region
    flat = _flat(img[y0:y1, x0:x1])
    ink = _ink(img, region, bg).astype(np.uint8)
    for line in ((1, 30), (30, 1)) if clean else ():       # las rayas largas (el marco de un grupo) no son parte de un control
        ink &= ~cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones(line, np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    out = []
    for i, (x, y, w, h, _a) in enumerate(st):
        if not i or w < 11 or h < 11 or w > 100 or h > 50:
            continue
        mask = lab[y:y + h, x:x + w] == i
        thin = 1 if clean else 0                                     # con `clean`, los rabillos de 1 px no cuentan
        cols, rows = np.where(mask.sum(axis=0) > thin)[0], np.where(mask.sum(axis=1) > thin)[0]
        if not len(cols) or not len(rows):
            continue
        a, b, c, d = x + cols[0], y + rows[0], x + cols[-1] + 1, y + rows[-1] + 1
        if c - a < 11 or d - b < 11:
            continue
        inner = flat[b + 2:d - 2, a + 2:c - 2]
        if (inner.size and inner.mean() >= hollow) or _enclosed(ink[b:d, a:c]) >= 0.5:
            out.append((x0 + int(a), y0 + int(b), x0 + int(c), y0 + int(d)))
    return out


def _state(img, box, shape):
    """True / False si la casilla (o la opción) con ese contorno está marcada o no; None si no se distingue.
    Marcada = relleno de color (acento) o marca (tinta) dentro; se compara con el propio relleno, no con un gris fijo,
    así vale en temas claros y oscuros."""
    x0, y0, x1, y1 = box
    sub = img[y0 + 2:y1 - 2, x0 + 2:x1 - 2].astype(int)
    if sub.shape[0] < 4 or sub.shape[1] < 4:
        return None
    mask = np.ones(sub.shape[:2], bool)
    if shape == "radio":
        mask = cv2.ellipse(np.zeros(sub.shape[:2], np.uint8), (sub.shape[1] // 2, sub.shape[0] // 2),
                           (sub.shape[1] // 2, sub.shape[0] // 2), 0, 0, 360, 1, -1).astype(bool)
    pix = sub[mask]
    fill = _mode(pix)
    bg = _around(img, box)
    if int(fill.max() - fill.min()) >= 60 and _dist(fill, bg) >= 50:
        return True                                           # relleno de color: marcada
    ink = float((np.abs(pix - fill).max(axis=1) > INK).mean())
    if ink >= 0.07:
        return True
    return False if ink <= 0.02 else None


def _round(img, box):
    """True si el contorno es un círculo y no un cuadrado: en las esquinas de la caja un círculo deja hueco."""
    ink = _ink(img, box, _around(img, box), 0.5)          # solo el trazo fuerte: el borde suave de un círculo relleno no cuenta
    gap = []
    for sub in (ink, ink[:, ::-1], ink[::-1], ink[::-1, ::-1]):
        gap.append(next((k for k in range(min(sub.shape)) if sub[k, k]), min(sub.shape)))
    return sum(gap) / 4 >= 0.12 * (box[2] - box[0])


def _switch(img, hit):
    """El interruptor (una píldora de proporción 2:1) que hay a la derecha de la etiqueta, en su fila. Su estado es el lado
    donde está el botón redondo: a la derecha, encendido."""
    H, W = img.shape[:2]
    cy, h = hit["y"], hit["h"]
    band = max(16, int(h * 1.3))
    region = (int(hit["right"]) + 2, max(0, int(cy - band)), W, min(H, int(cy + band)))
    best = None
    bg = _mode(img[int(hit["top"]):int(hit["bottom"]), int(hit["left"]):int(hit["right"])])      # el fondo de la fila
    for a, b, c, d in _outlines(img, region, bg, 0.2, False):
        w, hh = c - a, d - b
        on_row = abs((b + d) / 2 - cy) <= max(10, h * 0.8)
        if 1.5 <= w / hh <= 2.9 and 14 <= hh <= 44 and on_row and (best is None or a < best[0]):
            best = (a, b, c, d)
    if not best:
        return None
    a, b, c, d = best
    sub = img[b + 2:d - 2, a + 2:c - 2].astype(int)
    track = _mode(sub)
    cols = (np.abs(sub - track).max(axis=2) > 40).mean(axis=0) > 0.35        # columnas donde hay botón (no las esquinas)
    runs, start = [], None
    for i, on in enumerate(list(cols) + [False]):
        if on and start is None:
            start = i
        elif not on and start is not None:
            runs.append((i - start, start + (i - start) / 2))
            start = None
    if not runs:                     # sin botón redondo no es un interruptor (un botón con texto, una etiqueta con fondo)
        return None
    side = (max(runs)[1] + 2) / (c - a) - 0.5
    state = True if side > 0.12 else False if side < -0.12 else None
    return {"x": (a + c) // 2, "y": (b + d) // 2, "kind": "switch", "state": state, "box": (a, b, c, d)}


def toggle(png, hit):
    """El control de marcar de una etiqueta: {"x", "y", "kind": "check"|"radio"|"switch", "state": True|False|None, "box"}.
    Casilla u opción a la izquierda del texto (o dentro del principio de su renglón); interruptor a la derecha, en su
    fila. `state` es None si no se distingue: entonces conviene comparar el recorte antes y después del clic."""
    img = _img(png)
    H, W = img.shape[:2]
    cy, h, left = hit["y"], hit["h"], hit["left"]
    region = (max(0, int(left - 52)), max(0, int(cy - h * 1.4)), min(W, int(left + 30)), min(H, int(cy + h * 1.4)))
    best = None
    bg = _mode(img[region[1]:region[3], region[0]:region[2]])            # el fondo: lo más repetido alrededor
    shapes = _outlines(img, region, bg)
    row = _mode(img[int(hit["top"]):int(hit["bottom"]), int(left):int(hit["right"])])      # el fondo de la fila del texto
    if _dist(row, bg) >= 20:      # fila resaltada (la elegida de una lista): su casilla se ve contra el color de la fila
        shapes += _outlines(img, region, row)
    for a, b, c, d in shapes:
        w, hh = c - a, d - b
        if not (12 <= w <= 34 and 12 <= hh <= 34 and 0.8 <= w / hh <= 1.25 and c <= left + 14):
            continue
        score = abs((b + d) / 2 - cy) + 0.15 * abs((a + c) / 2 - left)
        if abs((b + d) / 2 - cy) <= max(6, h * 0.5) and (best is None or score < best[0]):
            best = (score, (a, b, c, d))
    if best:
        a, b, c, d = best[1]
        shape = "radio" if _round(img, (a, b, c, d)) else "check"
        state = _state(img, (a, b, c, d), shape)
        return {"x": (a + c) // 2, "y": (b + d) // 2, "kind": shape, "state": state, "box": (a, b, c, d)}
    return _switch(img, hit)


# ---------------------------------------------------------------- ventanas


def _groups(img):
    """Las «superficies» de la pantalla (zonas lisas y grandes: el fondo de una ventana, de una barra de título, la terminal)
    pegadas entre sí, que forman una ventana: [{"box", "fill", "col", "area", "ids"}] y la matriz de trozos."""
    pieces, lab = _pieces(_flat(img))
    big = []
    for a, b, c, d, area, i in pieces:
        if c - a >= 120 and d - b >= 16 and area >= 3000:
            col = cv2.mean(img[b:d, a:c], mask=(lab[b:d, a:c] == i).astype(np.uint8))[:3]
            big.append([a, b, c, d, area, col, i])
    root = list(range(len(big)))

    def top(i):
        while root[i] != i:
            i = root[i]
        return i
    for i, p in enumerate(big):
        for j in range(i):
            q = big[j]
            gx, gy = max(p[0], q[0]) - min(p[2], q[2]), max(p[1], q[1]) - min(p[3], q[3])
            alike = _dist(p[5], q[5]) < 40          # dos zonas del mismo color separadas por una raya: ¿misma ventana?
            side_by_side = (0 <= gx <= 4 and -gy >= 0.5 * min(p[3] - p[1], q[3] - q[1])
                            and (not alike or _aligned(p[1], p[3], q[1], q[3])))
            stacked = (0 <= gy <= 4 and -gx >= 0.5 * min(p[2] - p[0], q[2] - q[0])
                       and (not alike or _aligned(p[0], p[2], q[0], q[2])))
            if side_by_side or stacked:
                root[top(i)] = top(j)
    out = {}
    for i, p in enumerate(big):
        out.setdefault(top(i), []).append(p)
    groups = []
    for ps in out.values():
        x0, y0, x1, y1 = min(p[0] for p in ps), min(p[1] for p in ps), max(p[2] for p in ps), max(p[3] for p in ps)
        area = sum(p[4] for p in ps)
        head = [p[:4] for p in ps if p[1] <= y0 + 3 and p[2] - p[0] >= 0.85 * (x1 - x0) and p[3] - p[1] <= 60
                and _dist(p[5], max(ps, key=lambda q: q[4])[5]) >= FLAT and not _row(p, ps)]
        groups.append({"box": (x0, y0, x1, y1), "fill": area / ((x1 - x0) * (y1 - y0)), "area": area,
                       "col": max(ps, key=lambda p: p[4])[5], "ids": [p[6] for p in ps],
                       "bar": bool(head), "head": tuple(head[0]) if head else None, "parts": ps})
    return groups, lab


def _row(p, ps):
    """True si la zona `p` es una fila de una lista (la tarjeta de filas de Configuración de GNOME): hay al menos otras
    dos del mismo ancho y alto en su grupo. Una barra de título no se repite; la primera fila de una lista no es una."""
    return sum(q is not p and abs(q[0] - p[0]) <= 3 and abs(q[2] - p[2]) <= 3
               and abs((q[3] - q[1]) - (p[3] - p[1])) <= 3 for q in ps) >= 2


def _aligned(a0, a1, b0, b1, slack=4):
    """True si dos tramos (de dos zonas pegadas) son de la misma ventana: empiezan o acaban a la vez, o uno cabe en el
    otro. La barra de título de un diálogo puesto justo debajo de la de otra ventana no es de esa ventana."""
    return abs(a0 - b0) <= slack or abs(a1 - b1) <= slack or (a0 >= b0 - slack and a1 <= b1 + slack) \
        or (b0 >= a0 - slack and b1 <= a1 + slack)


def _inside(a, b, slack=3):
    """True si la caja `a` está dentro de la caja `b`."""
    return a[0] >= b[0] - slack and a[1] >= b[1] - slack and a[2] <= b[2] + slack and a[3] <= b[3] + slack


def _size(box):
    return (box[2] - box[0]) * (box[3] - box[1])


def _title(png, box, items):
    """El título de una ventana: el texto más largo del primer renglón de la ventana (con los botones del mismo renglón,
    que son cortos, y a igualdad el más cerca del centro). Solo cuenta lo que empieza DENTRO de la caja: un renglón de la
    ventana de detrás pegado por encima al borde no es su título. Si un texto del renglón está centrado (la cabecera
    partida de GNOME: «Configuración» a la izquierda y el apartado, «Sistema», en el centro), el título es ese."""
    x0, y0, x1, _y1 = box
    if items is None:
        items = ocr.read(png, zone=(x0, y0, x1, y0 + 70))
    top = [i for i in items if y0 - 2 <= i["y"] and i["y"] + i["h"] / 2 <= y0 + 70 and x0 <= i["x"] + i["w"] / 2 <= x1
           and len(i["text"].strip()) >= 3]
    if not top:
        return ""
    first = min(i["y"] + i["h"] / 2 for i in top)
    row = [i for i in top if i["y"] + i["h"] / 2 <= first + max(10, i["h"] * 0.7)]
    # centrado en la ventana o en el panel de la derecha (lo que deja una barra lateral de hasta un 30 % del ancho)
    mid = [i for i in row if min(abs(i["x"] + i["w"] / 2 - c) for c in ((x0 + x1) / 2, x1 - 0.35 * (x1 - x0))) <= 0.1 * (x1 - x0)]
    best = max(mid or row, key=lambda i: len(i["text"]) - abs(i["x"] + i["w"] / 2 - (x0 + x1) / 2) / 100)
    return best["text"].strip()


def _covered(lab, g, other):
    """True si `g` está tapada por `other` donde se solapan: en la zona común, `other` conserva más píxeles suyos."""
    x0, y0 = max(g["box"][0], other["box"][0]), max(g["box"][1], other["box"][1])
    x1, y1 = min(g["box"][2], other["box"][2]), min(g["box"][3], other["box"][3])
    if x1 <= x0 or y1 <= y0:
        return False
    common = lab[y0:y1, x0:x1]
    return np.isin(common, g["ids"]).sum() < np.isin(common, other["ids"]).sum()


def _closes(img, g):
    """True si `g` es una ventana con barra de título clásica (Windows, XFCE): una barra de 18 a 36 px de alto que
    ocupa todo el ancho y, en su extremo derecho, la ✕ del botón de cerrar."""
    if not g["head"] or not 18 <= g["head"][3] - g["head"][1] <= 36:
        return False
    return _cross(img, g["head"][1], g["head"][3], g["box"][2])


def _plain_bar(img, g):
    """True si `g` tiene su propia barra de título del mismo color que el cuerpo (Windows 10: una ventana blanca sobre
    otra blanca, sin franja de otro color arriba): en sus 34 px de arriba, la ✕ de cerrar en el extremo derecho y un
    título a la izquierda."""
    x0, y0, x1, _y1 = g["box"]
    if g["head"] or not _cross(img, y0, y0 + 34, x1):
        return False
    sub = img[y0:y0 + 34, x0 + 4:x0 + (x1 - x0) // 2].astype(np.int16)
    return int((np.abs(sub - _mode(sub)).max(axis=-1) >= 40).sum()) >= 30


def _dialogs(img, g):
    """Los diálogos de GNOME que han quedado pegados a lo de detrás (GNOME apenas lo oscurece y queda de un color
    parecido, así que sus zonas se unen en un grupo): una zona del grupo metida en él (no en su borde de arriba ni en el
    de la derecha), con marco propio y su barra (la ✕ arriba a la derecha y el título). Como grupos sueltos."""
    gx0, gy0, gx1, gy1 = g["box"]
    out = []
    for a, b, c, d, _area, col, _i in g["parts"]:
        if c - a < 200 or d - b < 100 or b <= gy0 + 3 or c >= gx1 - 3:
            continue
        inner = [q for q in g["parts"] if _inside(q[:4], (a, b, c, d))]
        area = sum(q[4] for q in inner)
        part = {"box": (a, b, c, d), "fill": area / ((c - a) * (d - b)), "area": area, "col": col,
                "ids": [q[6] for q in inner], "bar": False, "head": None, "parts": inner}
        mean, worst = _frame(img, a, b, c, d, col)
        if mean >= 0.9 and worst >= 0.75 and _plain_bar(img, part):
            out.append(part)
    return out


def _cross(img, y0, y1, x1):
    """True si en la franja de `y0` a `y1`, en sus 60 px de la izquierda de `x1`, hay una ✕ (el botón de cerrar)."""
    sub = img[y0:y1, max(0, x1 - 60):x1].astype(np.int16)
    if not sub.size:
        return False
    ink = (np.abs(sub - _mode(sub)).max(axis=-1) >= 40).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    for i, (x, y, w, h, _a) in enumerate(st[1:], 1):
        if not (7 <= w <= 16 and abs(w - h) <= 2):
            continue
        k = np.arange(w)
        rows = y + np.round(k * (h - 1) / max(1, w - 1)).astype(int)
        one = lab[rows, x + k] == i
        two = lab[rows, x + w - 1 - k] == i
        if one.mean() >= 0.8 and two.mean() >= 0.8 and (lab[y:y + h, x:x + w] == i).sum() <= 6 * w:
            return True
    return False


def front(png, items=None):
    """La ventana que está DELANTE: {"box", "title"}, o None si no se distingue (quien llama usa la pantalla entera).
    Es una preferencia, no una certeza. Una ventana de delante es una superficie que cae dentro de otra y se distingue de
    ella: por el color (un diálogo claro sobre su ventana atenuada, un cmd sobre el escritorio) o por tener barra de
    título y marco propios (un diálogo de Windows sobre otra ventana clara). También lo es una ventana con barra de
    título clásica y su ✕ aunque no quepa dentro de otra (una PowerShell que llena la pantalla, un diálogo que sobresale
    de la ventana de detrás), y un diálogo de GNOME con su ✕ y su título aunque lo de detrás apenas se oscurezca (una
    tarjeta de filas de dentro de una ventana no es ninguna). Entre varias, la más metida; entre dos que se solapan, la
    que tiene sus propios píxeles en la zona común (la de detrás está tapada)."""
    img = _img(png)
    gs, lab = _groups(img)
    cand = []
    for g in gs:
        up = [p for p in gs if p is not g and _inside(g["box"], p["box"]) and _size(p["box"]) > _size(g["box"])]
        w, h = g["box"][2] - g["box"][0], g["box"][3] - g["box"][1]
        if w < 200 or h < 100:
            continue
        cand += _dialogs(img, g)
        mean, worst = _frame(img, *g["box"], g["col"])
        framed = g["bar"] and mean >= 0.9 and worst >= 0.75
        if not up:
            if framed and _closes(img, g):
                cand.append(g)
            continue
        if _dist(g["col"], min(up, key=lambda p: _size(p["box"]))["col"]) >= 40 or framed \
                or (mean >= 0.9 and worst >= 0.75 and _plain_bar(img, g)):     # ventana blanca con barra propia sobre otra blanca
            cand.append(g)
    cand = [g for g in cand if not any(c is not g and _inside(c["box"], g["box"]) for c in cand)]
    cand = [g for g in cand if not any(o is not g and _covered(lab, g, o) for o in cand)]
    cand.sort(key=lambda g: -g["fill"])
    if cand and not (len(cand) > 1 and cand[1]["fill"] > cand[0]["fill"] - 0.05):
        box = cand[0]["box"]
        title = _title(png, box, items)
        if title or cand[0]["bar"]:          # sin título ni barra es un bloque liso del fondo de escritorio, no una ventana
            return {"box": box, "title": title}
    box = _bar_window(png)
    title = box and _title(png, box, items)
    return {"box": box, "title": title} if title else None


@functools.lru_cache(maxsize=4)
def _bar_window(png):
    """Una ventana con barra de título de botones redondos (XFCE, Kali, también con tema oscuro, donde la barra no se
    distingue del panel ni del cuerpo por el color): dos o más círculos iguales en fila en un extremo de una franja lisa
    de más de 200 px, a media altura de una barra de 20 a 36 px. La caja va desde el borde de arriba de esa barra hasta
    donde llega la ventana: su zona lisa o el borde oscuro de su lado izquierdo; si ninguno se ve (cuerpo transparente),
    hasta el final de la pantalla, y lo que se sale de la pantalla se corta en su borde. Devuelve la caja o None (quien
    llama exige además un título en la barra)."""
    img = _img(png)
    H, W = img.shape[:2]
    pieces, lab = _pieces(_flat(img))
    dots = [p for p in pieces if 10 <= p[2] - p[0] <= 22 and abs((p[2] - p[0]) - (p[3] - p[1])) <= 1
            and 0.6 <= p[4] / ((p[2] - p[0]) * (p[3] - p[1])) <= 0.86]
    for p in dots:
        w = p[2] - p[0]
        row = [q for q in dots if abs(q[1] - p[1]) <= 1 and abs((q[2] - q[0]) - w) <= 1 and w < q[0] - p[0] <= 3 * w]
        if not row:
            continue
        xl, xr, cy = p[0], max(q[2] for q in row), (p[1] + p[3]) // 2
        for xs in (range(xl - 3, max(0, xl - 40), -1), range(xr + 3, min(W, xr + 40))):   # la barra, a un lado de los botones
            i = next((lab[cy, x] for x in xs if lab[cy, x]), 0)
            if not i:
                continue
            x0, y0, x1, y1 = pieces[i - 1][:4]
            if x1 - x0 < 200 or not 8 <= cy - y0 <= 20 or (x1 - xr > 60 and xl - x0 > 60):
                continue
            col = img[cy, max(0, xl - 6) if xs.step < 0 else min(W - 1, xr + 6)].astype(int)
            for c in range(max(0, x0 - 3), x0):                              # el borde del lado izquierdo, hacia abajo
                edge = img[cy, c].astype(int)
                if _dist(edge, col) >= 12:
                    ok = np.abs(img[cy:, c].astype(int) - edge).max(axis=1) <= 12
                    y1 = max(y1, cy + (len(ok) if ok.all() else int(ok.argmin())))
            if y1 - y0 < 100:
                y1 = H
            return (0 if x0 <= 4 else x0, y0, W if W - x1 <= 4 else x1, H if H - y1 <= 4 else y1)
    return None


def window(png, items, title):
    """La caja de la ventana cuyo título contiene `title` (tolerante a lo que lea mal el lector), o None. Si el texto está
    en una barra de título con botones redondos (`_bar_window`), es esa ventana."""
    gs, _lab = _groups(_img(png))
    hits = ocr.find_all(items, title)
    bar = hits and _bar_window(png)
    for hit in hits:
        if bar and bar[0] <= hit["x"] <= bar[2] and bar[1] - 4 <= hit["y"] <= bar[1] + 36:
            return bar
        around = [g["box"] for g in gs if g["box"][0] <= hit["x"] <= g["box"][2] and g["box"][1] - 4 <= hit["y"] <= g["box"][1] + 60
                  and g["box"][3] - g["box"][1] >= 60]
        if around:
            return min(around, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
    return None


# ---------------------------------------------------------------- cambios entre dos capturas


def _diff(before, after):
    """Máscara de los píxeles que han cambiado, o None si las capturas no tienen el mismo tamaño."""
    a, b = _img(before), _img(after)
    if a.shape != b.shape:
        return None
    return np.abs(a.astype(np.int16) - b).max(axis=2) > DIFF


def changed(before, after, box=None):
    """Qué parte de la imagen (o de `box`) es distinta entre dos capturas, de 0 a 1 (1 si no tienen el mismo tamaño)."""
    m = _diff(before, after)
    if m is None:
        return 1.0
    if box:
        m = m[box[1]:box[3], box[0]:box[2]]
    return float(m.mean()) if m.size else 0.0


def _cursor(sub, w, h):
    """True si un cambio pequeño parece el cursor que parpadea: un bloque macizo o hueco, o una raya fina."""
    if not (h >= 8 and h <= 30 and w <= 16):
        return False
    if w <= 3 or sub.mean() >= 0.85:
        return True
    return (w >= 5 and sub[0].mean() > 0.8 and sub[-1].mean() > 0.8 and sub[:, 0].mean() > 0.8 and sub[:, -1].mean() > 0.8
            and sub[2:-2, 2:-2].mean() < 0.2)                    # bloque hueco


def effect(before, after, point=None, box=None):
    """Lo que ha hecho un clic: {"changed", "share", "near", "big"}. `changed`: la pantalla ha cambiado de verdad (no cuentan
    el cursor que parpadea ni el reloj); `share`: parte de la pantalla que ha cambiado; `near`: el cambio está a menos de
    80 px del punto; `big`: más del 3 % de la pantalla (se ha abierto o cerrado una ventana). Nota cambios pequeños:
    una cifra de un campo (45 píxeles) cuenta. Con `box`, solo dentro de ese rectángulo (como si fueran recortes)."""
    m = _diff(before, after)
    if m is None:
        return {"changed": True, "share": 1.0, "near": True, "big": True}
    if box:
        m = m[max(0, box[1]):box[3], max(0, box[0]):box[2]]
        if not m.size:
            return {"changed": False, "share": 0.0, "near": False, "big": False}
    H, W = m.shape
    pieces, _ = _pieces(cv2.dilate(m.astype(np.uint8), np.ones((5, 9), np.uint8)))
    keep, kept = [], 0
    for a, b, c, d, _area, _i in pieces:
        sub = m[b:d, a:c]
        n = int(sub.sum())
        if not n:
            continue
        ys, xs = np.where(sub)                                    # la caja real del cambio, sin el margen de la dilatación
        a, c, b, d = a + int(xs.min()), a + int(xs.max()) + 1, b + int(ys.min()), b + int(ys.max()) + 1
        sub = m[b:d, a:c]
        w, h = c - a, d - b
        cx, cy = (a + c) / 2, (b + d) / 2
        aimed = point is not None and np.hypot(max(a - point[0], 0, point[0] - c), max(b - point[1], 0, point[1] - d)) <= 80
        clock = not aimed and w <= 160 and h <= 28 and ((cy < H * 0.04 and (abs(cx - W / 2) < W * 0.12 or cx > W * 0.8))
                                                        or (cy > H * 0.94 and cx > W * 0.8))
        if _cursor(sub, w, h) or clock or n < 4:
            continue
        keep.append((a, b, c, d, aimed))
        kept += n
    share = kept / (H * W)
    return {"changed": kept >= 12, "share": share,
            "near": any(k[4] for k in keep) if point is not None else False, "big": share > 0.03}


def stirred(before, after, point, reach=80, least=600):
    """(M89) ¿Ha cambiado algo, aunque sea flojito, a menos de `reach` px de `point`? Una fila que se resalta en gris muy
    claro o un botón que se hunde: `effect` no los ve (colores casi iguales) y son la señal de que el clic llegó aunque el
    programa tarde. Hacen falta `least` píxeles: el cursor que parpadea no llega."""
    a, b = _img(before), _img(after)
    if a.shape != b.shape:
        return True
    x, y = int(point[0]), int(point[1])
    a = a[max(0, y - reach):y + reach + 1, max(0, x - reach):x + reach + 1]
    b = b[max(0, y - reach):y + reach + 1, max(0, x - reach):x + reach + 1]
    return int((np.abs(a.astype(np.int16) - b).max(axis=2) > FAINT).sum()) >= least


# ---------------------------------------------------------------- rejillas y puntos junto a un texto


def cell(items, row, col):
    """El cruce de la fila `row` con la columna `col` de una rejilla (los permisos «Permitir» / «Denegar»): (x, y), con la x
    de la cabecera de la columna y la y del renglón. Los dos son un texto (o un `hit`); la cabecera tiene que estar encima.
    Para saber si esa casilla está marcada: `toggle(png, {"x": x, "y": y, "left": x, "right": x, "top": y - 8, "bottom": y + 8,
    "h": 16})`."""
    def best(found):      # solo los del mejor rango: la fila «Lectura» antes que «Lectura y ejecución»
        found = [h for h in found if h["rank"] < 5]
        return [h for h in found if h["rank"] == found[0]["rank"]]
    rows = [row] if isinstance(row, dict) else best(ocr.find_all(items, row))
    cols = [col] if isinstance(col, dict) else best(ocr.find_all(items, col))
    pairs = [(r["y"] - c["y"], r, c) for r in rows for c in cols if r["y"] > c["y"]]
    if not pairs:
        return None
    _gap, r, c = min(pairs, key=lambda p: p[0])
    return int(c["x"]), int(r["y"])


def near(hit, where, dist=None):
    """Un punto junto a un texto: "sobre", "sota", "esquerra" o "dreta". `dist` por defecto: 2,5 veces el alto del texto
    (arriba o abajo: el icono que hay encima de su nombre) o medio ancho más 30 px (a los lados)."""
    x, y = hit["x"], hit["y"]
    if where in ("sobre", "sota"):
        d = 2.5 * hit["h"] if dist is None else dist
        return int(x), int(y - d if where == "sobre" else y + d)
    d = (hit["right"] - hit["left"]) / 2 + 30 if dist is None else dist
    if where in ("esquerra", "dreta"):
        return int(x - d if where == "esquerra" else x + d), int(y)
    raise ValueError(f"posición desconocida: {where}")


# ---------------------------------------------------------------- recuadros y recortes


def _png(img):
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def mark(png, boxes, color=(220, 0, 0), width=3):
    """La captura con un recuadro de color alrededor de cada caja (los rojos que se ponen en las capturas de un informe)."""
    img = Image.open(io.BytesIO(png)).convert("RGB")
    draw = ImageDraw.Draw(img)
    for x0, y0, x1, y1 in boxes:
        draw.rectangle([x0 - width, y0 - width, x1 + width, y1 + width], outline=tuple(color), width=width)
    return _png(img)


def crop(png, box, pad=6):
    """El recorte de una caja con `pad` píxeles de margen (sin salirse de la imagen)."""
    img = Image.open(io.BytesIO(png))
    x0, y0, x1, y1 = box
    return _png(img.crop((max(0, x0 - pad), max(0, y0 - pad), min(img.width, x1 + pad), min(img.height, y1 + pad))))


def quiet_spot(png):
    """Un sitio tranquilo donde dejar el ratón: la zona más lisa de la parte central de la pantalla, lejos de los bordes,
    donde no hay nada que saque un cartelito por tener el ratón encima."""
    g = cv2.cvtColor(_img(png), cv2.COLOR_BGR2GRAY).astype(float)
    h, w = g.shape
    r = max(16, w // 64)
    best, where = None, (int(w * 0.5), int(h * 0.62))
    for fy in (0.62, 0.5, 0.7, 0.4, 0.3):
        for fx in (0.5, 0.6, 0.4, 0.7, 0.3, 0.8, 0.2):
            x, y = int(w * fx), int(h * fy)
            rough = float(g[y - r:y + r, x - r:x + r].std())
            if best is None or rough < best - 1:
                best, where = rough, (x, y)
    return where
