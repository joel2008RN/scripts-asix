"""Lectura EXACTA de terminales (letra de ancho fijo), sin el lector de pantalla.

Dos partes:
- `console_text`: la consola de texto de Linux dibuja cada letra con un tipo de mapa de bits del sistema
  (/usr/share/consolefonts/*-Fixed16.psf.gz, celdas de 8×16 desde la esquina): cada celda se busca tal cual en ese tipo.
- `Reader`: en una terminal con ventana (letra suavizada) aprende el dibujo de cada letra de lo que el programa teclea
  (texto conocido) y luego lee comparando celda a celda. `check_typed` comprueba lo tecleado antes del Enter.
No depende de ningún otro módulo del programa.
"""
import functools
import gzip
import hashlib
import io
import struct
import unicodedata
from collections import OrderedDict
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

FONTS = Path("/usr/share/consolefonts")
UNKNOWN = "�"     # celda con tinta que no casa con ninguna letra conocida

EMPTY = 40      # una celda cuya tinta no pasa de esto (0-255, diferencia con el fondo) está vacía
NEAR = 60       # dos dibujos (normalizados 0-255) son la misma letra si ningún píxel difiere más que esto
SAME = 24       # al aprender: un dibujo tan cerca de otro ya guardado no se guarda otra vez
FAR = 110       # para dar por SEGURO que una celda NO es una letra, su dibujo tiene que alejarse al menos esto
VARIANTS = 12   # dibujos como mucho por letra (la misma letra cambia un poco según el subpíxel donde cae)
OPS = set("&|<>-=!:/*+.;~#%?_\\")    # signos que la letra puede dibujar juntos (ligaduras: «&&», «<>», «->», «//»)

# ---------------------------------------------------------------- consola de texto (tipos PSF)


def _psf(path):
    """{dibujo (16 bytes, una fila de 8 píxeles por byte): letra} de un tipo de consola de 8×16, o {}."""
    data = gzip.decompress(path.read_bytes())
    if data[:2] == b"\x36\x04":                                     # PSF1: siempre 8 de ancho
        n, h, off, uni = (512 if data[2] & 1 else 256), data[3], 4, bool(data[2] & 6)
        names, pos = [], off + n * h
        for _ in range(n if uni else 0):
            seq = []
            while pos + 1 < len(data):
                v = struct.unpack_from("<H", data, pos)[0]
                pos += 2
                if v == 0xFFFF:
                    break
                seq.append(v)
            names.append([chr(v) for v in (seq[:seq.index(0xFFFE)] if 0xFFFE in seq else seq)])
        size = h
    elif data[:4] == b"\x72\xb5\x4a\x86":                           # PSF2
        _v, off, flags, n, size, h, w = struct.unpack_from("<7I", data, 4)
        if w != 8:
            return {}
        uni = bool(flags & 1)
        tail = data[off + n * size:].split(b"\xff")[:n] if uni else []
        names = [list(t.split(b"\xfe")[0].decode("utf-8", "ignore")) for t in tail]
    else:
        return {}
    if h != 16:
        return {}
    table = {}
    for i in range(n):
        key = data[off + i * size: off + i * size + 16]
        chars = [c for c in (names[i] if uni and i < len(names) else [chr(i)]) if c.isprintable()]
        if chars and any(key):
            c = min(chars)                                          # el ASCII antes que sus gemelas griegas o cirílicas
            if key not in table or c < table[key]:
                table[key] = c
    return table


@functools.lru_cache(maxsize=1)
def _console_font():
    """Los dibujos de Lat15-Fixed16 y Uni2-Fixed16 juntos (el segundo trae los que faltan en el primero). {} si no están."""
    table = {}
    for name in ("Lat15-Fixed16.psf.gz", "Uni2-Fixed16.psf.gz"):
        try:
            for k, c in _psf(FONTS / name).items():
                table.setdefault(k, c)
        except (OSError, ValueError, struct.error):
            pass
    return table


def console_text(png):
    """Los renglones exactos de una consola de texto de Linux (uno por fila de 16 px, sin espacios al final), o None si
    la imagen no lo es o faltan los tipos. Las celdas que no casan salen como U+FFFD. (Se guardan las últimas: la misma
    captura la miran varias piezas, y con una pantalla grande cuesta.)"""
    key = hashlib.blake2b(png, digest_size=16).digest()
    if key not in _tty_cache:
        _tty_cache[key] = _console_text(png)
        while len(_tty_cache) > 6:
            _tty_cache.popitem(last=False)
    out = _tty_cache[key]
    return list(out) if out is not None else None


_tty_cache = OrderedDict()


def _console_text(png):
    table = _console_font()
    if not table:
        return None
    v = np.asarray(Image.open(io.BytesIO(png)).convert("RGB")).max(axis=2)
    rows, cols = v.shape[0] // 16, v.shape[1] // 8
    if not rows or not cols:
        return None
    c = v[:rows * 16, :cols * 8].reshape(rows, 16, cols, 8).transpose(0, 2, 1, 3)
    lo, hi = c.min(axis=(2, 3)).astype(np.int16), c.max(axis=(2, 3)).astype(np.int16)
    # cada celda tiene dos colores (letra y fondo, de cualquier color): lo más claro de los dos es la letra
    on = (c > ((lo + hi) // 2)[:, :, None, None]) & (hi - lo > EMPTY)[:, :, None, None]
    keys = np.packbits(on, axis=3).reshape(rows, cols, 16)
    out, ink, bad = [], 0, 0
    for r in range(rows):
        line = []
        for k in map(bytes, keys[r]):
            if not any(k):
                line.append(" ")
                continue
            ink += 1
            inv = bytes(255 - b for b in k)
            # tal cual; en vídeo inverso (barras de man, less, nano, o el cursor de bloque encima); con el cursor de
            # raya (las dos filas de abajo) encima de una letra o solo
            under = k[:14] + inv[14:]
            ch = table.get(k) or table.get(inv) or (" " if not any(under) else table.get(under))
            if ch is None:
                bad += 1
            line.append(ch or UNKNOWN)
        out.append("".join(line).rstrip())
    if ink < 3 or bad > 0.05 * ink:          # casi todo tiene que casar: si no, no es una consola de texto
        return None
    return out


# ---------------------------------------------------------------- terminal con ventana: rejilla


def _wide(ch):
    return unicodedata.east_asian_width(ch) in "WF"


def _prep(png, area):
    """(colores, tinta) del rectángulo `area` de la captura, con un margen de 3 px de ceros alrededor de la tinta.
    La tinta es la diferencia media con el fondo de alrededor, 0-255: vale para cualquier color de letra y también con
    el fondo medio transparente (Kali) o con un degradado: el fondo de cada sitio es el de su alrededor sin los trazos
    finos (letras claras sobre fondo oscuro, o al revés según el color más repetido)."""
    img = np.asarray(Image.open(io.BytesIO(png)).convert("RGB"))
    x0, y0, x1, y1 = area
    rgb = img[max(0, y0):y1, max(0, x0):x1].astype(np.int16)
    s = rgb[::3, ::3].reshape(-1, 3).astype(np.int32)
    # el color de fondo: el más repetido dentro del tono más repetido (en un degradado no se repite ningún color exacto,
    # y el de las letras sí)
    tone = ((s[:, 0] >> 4) << 8) | ((s[:, 1] >> 4) << 4) | (s[:, 2] >> 4)
    vals, counts = np.unique(tone, return_counts=True)
    s = s[tone == vals[counts.argmax()]]
    vals, counts = np.unique((s[:, 0] << 16) | (s[:, 1] << 8) | s[:, 2], return_counts=True)      # (en un número: deprisa)
    top = int(vals[counts.argmax()])
    color = np.array([top >> 16, (top >> 8) & 255, top & 255], np.int16)
    bg = np.broadcast_to(color, rgb.shape)
    if min(rgb.shape[:2]) > 15:
        op = cv2.MORPH_OPEN if color.mean() < 128 else cv2.MORPH_CLOSE
        local = cv2.morphologyEx(rgb.astype(np.uint8), op, np.ones((15, 15), np.uint8)).astype(np.int16)
        # solo donde el fondo de alrededor se aparta poco a poco del liso (un degradado, una mancha): lo que se aparta
        # mucho es un bloque (el cursor, un vídeo inverso) y se queda como tinta
        near = np.abs(local - color).max(axis=2, keepdims=True) <= 3 * EMPTY
        bg = np.where(near, local, color)
    ink = np.abs(rgb - bg).mean(axis=2).astype(np.float32)
    return rgb, np.pad(ink, 3)


_cache = OrderedDict()      # las 6 últimas: la misma captura la miran grid, read_row, learn y check_typed


def _load(png, area):
    key = (hashlib.blake2b(png, digest_size=16).digest(), tuple(int(v) for v in area))
    if key not in _cache:
        _cache[key] = _prep(png, key[1])
        while len(_cache) > 6:
            _cache.popitem(last=False)
    return _cache[key]


def _strong(ink):
    """(tinta fuerte sin rayas largas, tinta fuerte con ellas) o None. La fuerte es el cuerpo de las letras; las rayas
    largas, subrayados, marcos y barras en vídeo inverso."""
    vals = ink[ink > EMPTY]
    if vals.size < 20:
        return None
    m = (ink > max(EMPTY, 0.5 * float(np.percentile(vals, 99)))).astype(np.uint8)
    lines = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((1, 26), np.uint8))
    lines |= cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((48, 1), np.uint8))
    return (m & (1 - lines)).astype(bool), m.astype(bool)


def _spans(flags):
    """Tramos seguidos de True [(inicio, fin incluido)]."""
    d = np.diff(np.r_[0, np.asarray(flags, np.int8), 0])
    return list(zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1) - 1))


def _unline(band, cw):
    """(renglón de celdas sin rayas, filas con raya [alto, columnas]). Una raya horizontal fina (1-2 px de grueso) que
    cruza tres celdas o más en la misma fila de píxeles no es de ninguna letra: un subrayado (zsh subraya lo que no
    reconoce y las rutas) o un «───». Se quita, y se apunta en qué filas de qué celdas estaba: ahí no se compara."""
    ch, width = band.shape
    on = (band > EMPTY).astype(np.uint8)
    k = 3 * cw - 1 if (3 * cw) % 2 == 0 else 3 * cw      # (impar: la apertura no se corre)
    hit = cv2.morphologyEx(on, cv2.MORPH_OPEN, np.ones((1, k), np.uint8)) > 0 if on.sum() >= k else np.zeros_like(on, bool)
    for a, b in _spans(hit.any(axis=1)):
        if b - a + 1 > max(2, ch // 6):
            hit[a:b + 1] = False                          # una franja gruesa es un bloque (vídeo inverso), no una raya
    if not hit.any():
        return band, np.zeros((ch, width // cw), bool)
    return np.where(hit, 0, band), hit.reshape(ch, width // cw, cw).any(axis=2)


def _fold(p, step):
    """(nota, fase) del perfil `p` plegado cada `step`: la nota es la tinta en la mejor frontera, relativa a la media."""
    mean = p.mean() or 1.0
    scores = [p[ph::step].mean() / mean for ph in range(step)]
    ph = int(np.argmin(scores))
    return scores[ph], ph


def _phase(p, w):
    """Dónde empieza una celda: entre las dos columnas seguidas con menos tinta del perfil plegado (así no salta de
    una a otra cuando el hueco entre letras es de dos columnas)."""
    f = np.array([p[k::w].sum() for k in range(w)])
    return int(np.argmin(f + np.roll(f, 1)))


def _block(s, m=None):
    """El cursor de bloque (un rectángulo lleno de una celda) si se ve: (x, y, ancho, alto), o None. Da el ancho y la
    esquina exactos de una celda (y su alto, o algo menos: hay terminales que dejan 1 px entre renglones), y se quita
    de la tinta para que no ensucie los perfiles. Un subrayado que lo cruza se quitó con las rayas y lo parte: se
    completa por arriba y por abajo con la tinta de antes de quitarlas (`m`)."""
    n, labels, stats, _c = cv2.connectedComponentsWithStats(s.astype(np.uint8), connectivity=4)
    for i in range(1, n):
        x, y, w, h, area = (int(v) for v in stats[i])
        if not (5 <= w <= 24 and w <= h <= 3 * w and area >= 0.95 * w * h):
            continue
        top, bottom = y, y + h
        if m is not None:
            while top > 0 and m[top - 1, x:x + w].all():
                top -= 1
            while bottom < m.shape[0] and m[bottom, x:x + w].all():
                bottom += 1
        if 1.4 * w <= bottom - top <= 3 * w:
            s[labels == i] = False
            s[top:bottom, x:x + w] = False
            return x, top, w, bottom - top
    return None


def _pitch(q, w):
    """El alto de renglón (lo que más se repite en el perfil vertical `q`, entre los que dejan fronteras limpias), o
    None si hay menos de tres renglones o no se ve claro. Si con la tinta de cada fila no se ve (renglones muy cortos
    entre otros largos: «kali» bajo una orden larga), se mira solo qué filas tienen tinta."""
    bands = np.diff(np.flatnonzero(np.diff(np.r_[0, q > 0, 0])))[::2]
    if len(bands) < 3:
        return None
    for prof in (q, (q > 0).astype(np.float64)):
        d = prof - prof.mean()
        r = np.correlate(d, d, mode="full")[len(d) - 1:]
        ks = range(int(np.ceil(1.4 * w)), min(3 * w, len(prof) - 1) + 1)
        if not ks or r[0] <= 0:
            continue
        low = min(_fold(prof, k)[0] for k in ks)
        k = max((k for k in ks if _fold(prof, k)[0] <= low + 0.05), key=lambda k: r[k])
        if low <= 0.25 and r[k] / r[0] >= 0.1:
            return k
    return None


def _pitch_rough(q, w):
    """Una ESTIMACIÓN del alto de renglón cuando `_pitch` no lo puede medir porque hay renglones en blanco en medio (la
    cabecera de PowerShell en el Terminal de Windows 11): entre los altos que dejan fronteras limpias, el que más se
    repite, aunque el parecido salga bajo (los renglones en blanco lo hunden). Nunca da el alto por seguro: quien lo use
    lo trata como supuesto. None con menos de tres renglones o sin fronteras limpias."""
    bands = np.diff(np.flatnonzero(np.diff(np.r_[0, q > 0, 0])))[::2]
    ks = range(int(np.ceil(1.4 * w)), min(3 * w, len(q) - 1) + 1)
    if len(bands) < 3 or not ks:
        return None
    d = q - q.mean()
    r = np.correlate(d, d, mode="full")[len(d) - 1:]
    folds = {k: _fold(q, k)[0] for k in ks}
    low = min(folds.values())
    if low > 0.25:
        return None
    return max((k for k in ks if folds[k] <= low + 0.05), key=lambda k: r[k])


def _clean_min(p, w):
    """¿El ancho `w` deja fronteras limpias, y claramente más que los anchos vecinos?"""
    if len(p) < 4 * w:
        return False
    score = _fold(p, w)[0]
    return score <= 0.35 and all(score <= 0.5 * _fold(p, k)[0] for k in (w - 1, w + 1))


def _measure(ink, cw=None, ch=None):
    """(ancho, alto, fase x, fase y, alto seguro, alto medido en varios renglones) de las celdas en la tinta, o None si
    no hay rejilla de ancho fijo. `cw`/`ch` son los ya sabidos de esta máquina: se usan si la imagen no da para
    medirlos. El cursor de bloque da la esquina; su alto puede quedarse 1-3 px corto (QTerminal deja 1 px entre
    renglones): entonces manda el alto de renglón medido en varios renglones o, si no se ve, el ya sabido."""
    got = _strong(ink)
    if got is None:
        return None
    s, full = got
    cur = _block(s, full)
    p, q = s.sum(axis=0).astype(np.float64), s.sum(axis=1).astype(np.float64)
    xs, ys = np.flatnonzero(p), np.flatnonzero(q)
    if not len(xs):
        return None
    p, q = p[xs[0]:xs[-1] + 1], q[ys[0]:ys[-1] + 1]
    w = next((k for k in range(5, 25) if _clean_min(p, k)), None)     # el más pequeño (sus múltiplos también valen)
    if w is None and cw and len(p) >= 2 * cw and _fold(p, cw)[0] <= 0.35:
        w = cw
    if w is None and cur:
        w = cur[2]                                        # poco texto (la terminal recién limpiada): el cursor es una celda
    if w is None:
        return None
    # un múltiplo del ancho del cursor de bloque (o del ya sabido) es el de dos celdas: signos que llenan la celda,
    # negritas y ligaduras («<>», «&&») ensucian las fronteras de una en una
    for k in {cur[2] if cur else 0, cw or 0} - {0, w}:
        if w % k == 0 and _fold(p, k)[0] <= 0.5:
            w = k
            break
    xph = (xs[0] + _phase(p, w)) % w
    # el alto que más se repite (autocorrelación) entre los que dejan fronteras limpias; con menos de tres renglones no
    # se puede medir
    k = _pitch(q, w)
    if cur and abs(cur[2] - w) <= 1:                     # el cursor de bloque da la esquina exacta
        h, many = cur[3], False
        if k and h <= k <= h + 3:
            h, many = k, True
        elif ch and w == cw and h <= ch <= h + 3:
            h = ch
        return w, h, cur[0] % w, cur[1] % h, True, many
    # sin cursor de bloque: sin el alto medido vale el ya sabido de esta máquina o uno provisional
    bands = np.diff(np.flatnonzero(np.diff(np.r_[0, q > 0, 0])))[::2]
    sure, h = bool(k), k
    if h is None:      # sin medirlo: el ya sabido de esta máquina o uno supuesto
        h = ch if (ch and w == cw) else _pitch_rough(q, w) or int(np.median(bands)) + 2
    # fase vertical: en medio del hueco entre renglones (perfil plegado, suavizado)
    fold = np.array([q[k::h].sum() for k in range(h)])
    smooth = fold + np.roll(fold, 1) + np.roll(fold, -1)
    yph = (ys[0] + int(np.argmin(smooth))) % h
    return w, h, xph, yph, sure, sure


def _rows_of(holes, n, ch):
    """Las filas tapadas [n, ch] tal como se guardaron, o ninguna si faltan o no cuadran."""
    out = np.zeros((n, ch), bool)
    if holes is not None and holes.ndim == 2 and holes.shape[1] == ch:
        out[:min(n, len(holes))] = holes[:n]
    return out


class Reader:
    """Lector de una terminal con letra de ancho fijo que aprende el dibujo de cada letra de lo que se teclea.
    Lo aprendido vale para una máquina y un tamaño de letra: si la rejilla cambia, empieza de cero con ese tamaño, pero
    guarda lo del otro y vuelve a él si vuelve a verlo (la cmd y la PowerShell de una misma máquina)."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.cw = self.ch = None
        self._tty = False                                  # la última captura era una consola de texto
        self.chars = []                                   # la letra de cada dibujo
        self.pics = np.zeros((0, 0), np.uint8)            # los dibujos normalizados, uno por fila (alto × ancho)
        self.holes = np.zeros((0, 0), bool)               # de cada dibujo, las filas tapadas por un subrayado al aprenderlo
        self._fonts = {}                                  # otros tamaños de letra: (ancho, alto) → (letras, dibujos, filas)
        self._loose = set()                               # tamaños cuyo alto salió solo del cursor (puede ser 1-3 px corto)
        if self.path and self.path.exists():
            self.load()

    # ------------------------------------------------ guardar

    def save(self):
        """Guarda lo aprendido en `path` (si lo hay). `learn` ya guarda solo cuando aprende algo nuevo."""
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp.npz")
        more = {}
        for i, ((cw, ch), (chars, pics, holes)) in enumerate(self._fonts.items()):
            more.update({f"cw{i}": cw, f"ch{i}": ch, f"chars{i}": np.array(chars, dtype="U1"), f"pics{i}": pics,
                         f"holes{i}": holes})
        np.savez_compressed(tmp, cw=self.cw or 0, ch=self.ch or 0, chars=np.array(self.chars, dtype="U1"), pics=self.pics,
                            holes=self._holes(), loose=np.array(sorted(self._loose), np.int32).reshape(-1, 2), **more)
        tmp.replace(self.path)

    def load(self):
        """Carga lo aprendido de `path`; si el archivo está roto, se queda como estaba."""
        fonts = []
        try:
            with np.load(self.path) as z:
                for k in [""] + [str(i) for i in range(len(z.files))]:
                    if f"cw{k}" not in z.files:
                        break
                    fonts.append((int(z[f"cw{k}"]), int(z[f"ch{k}"]), [str(c) for c in z[f"chars{k}"]],
                                  z[f"pics{k}"].astype(np.uint8), z[f"holes{k}"].astype(bool) if f"holes{k}" in z.files else None))
                loose = {tuple(int(v) for v in k) for k in z["loose"]} if "loose" in z.files else set()
        except (OSError, ValueError, KeyError):
            return                                        # archivo roto: se empieza de cero
        good = [f[:4] + (_rows_of(f[4], len(f[3]), f[1]),) for f in fonts
                if f[0] and f[1] and len(f[2]) == len(f[3]) and f[3].shape[1:] == (f[0] * f[1],)]
        if good:
            self.cw, self.ch, self.chars, self.pics, self.holes = good[0]
            self._fonts = {(cw, ch): (chars, pics, holes) for cw, ch, chars, pics, holes in good[1:]}
            self._loose = loose

    def _use(self, cw, ch, fresh=False, loose=False):
        """Pasa a la letra de celdas `cw`×`ch`: la ya aprendida de ese tamaño o, con `fresh`, una vacía (con `loose`: su
        alto sale solo del cursor). Lo de la letra de ahora se guarda aparte. False si no la conoce (y no se pide vacía)."""
        if (cw, ch) == (self.cw, self.ch):
            return True
        if (cw, ch) not in self._fonts and not fresh:
            return False
        if self.cw and self.ch and len(self.chars):
            self._fonts[(self.cw, self.ch)] = (self.chars, self.pics, self._holes())
        if (cw, ch) not in self._fonts and loose:
            self._loose.add((cw, ch))
        self.chars, self.pics, self.holes = self._fonts.pop((cw, ch), ([], np.zeros((0, cw * ch), np.uint8),
                                                                       np.zeros((0, ch), bool)))
        self.cw, self.ch = cw, ch
        return True

    def _holes(self):
        """Las filas tapadas de cada dibujo aprendido (ninguna en lo aprendido antes de saberlo)."""
        self.holes = _rows_of(self.holes, len(self.pics), self.ch or 0)
        return self.holes

    def _near(self, cw, ch, sure, many):
        """La letra ya aprendida de esta máquina que es la de una rejilla de `cw`×`ch`, o None: la del mismo tamaño; si
        el alto no se ha podido medir, la de ese ancho; si lo da el cursor solo (puede quedarse 1-3 px corto), una de ese
        ancho y hasta 3 px más alta; si se ha medido en varios renglones, una cuyo alto salió solo del cursor y es hasta
        3 px más baja (entonces era el cursor el que se quedaba corto)."""
        known = [k for k in ([(self.cw, self.ch)] if self.cw else []) + list(self._fonts) if k[0] == cw]
        if (cw, ch) in known:
            return cw, ch
        if not sure:
            return min(known, key=lambda k: abs(k[1] - ch), default=None)
        if many:
            return next((k for k in known if k in self._loose and k[1] < ch <= k[1] + 3), None)
        return next((k for k in known if ch <= k[1] <= ch + 3), None)

    def _rekey(self, ch):
        """Lo aprendido de la letra de ahora pasa a celdas de `ch` px de alto (más filas vacías por abajo): su alto
        salió del cursor, que se quedaba corto."""
        n, old = len(self.pics), self.ch
        add = max(0, ch - old)
        self.pics = np.pad(self.pics.reshape(n, old, self.cw), ((0, 0), (0, add), (0, 0)))[:, :ch].reshape(n, ch * self.cw)
        self.holes = np.pad(self._holes(), ((0, 0), (0, add)))[:, :ch]
        self._loose.discard((self.cw, old))
        self.ch = ch
        self.save()

    def snapshot(self):
        """Lo aprendido hasta ahora, para volver a ello con `restore` (si resulta que lo de después no valía)."""
        return self.cw, self.ch, list(self.chars), self.pics.copy(), dict(self._fonts), self._holes().copy(), set(self._loose)

    def restore(self, snap):
        """Vuelve a lo aprendido en `snapshot` y lo guarda."""
        self.cw, self.ch, chars, pics, fonts, holes, loose = snap
        self.chars, self.pics, self._fonts, self.holes, self._loose = list(chars), pics.copy(), dict(fonts), holes.copy(), set(loose)
        self.save()

    def knows(self, png, area):
        """¿Ve la rejilla de esta terminal y ya ha aprendido letras de ese tamaño?"""
        g = self._grid(png, area)[0]
        return bool(g) and bool(self._usable(g))

    def coverage(self):
        """Cuántos caracteres distintos sabe leer."""
        return len(set(self.chars))

    # ------------------------------------------------ rejilla y celdas

    def _seed(self):
        """Empieza un abecedario con todas las letras del tipo de la consola de texto (celdas de 8×16)."""
        table = _console_font()
        keys = np.frombuffer(b"".join(table), np.uint8).reshape(-1, 16)
        self.cw, self.ch, self.chars = 8, 16, list(table.values())
        self.pics = (np.unpackbits(keys, axis=1) * 255).astype(np.uint8)

    def _grid(self, png, area):
        """(rejilla, tinta, sure) o (None, None, False)."""
        _rgb, ink = _load(png, area)
        self._tty = console_text(png) is not None
        if self._tty:                                      # consola de texto: celdas de 8×16 desde la esquina, y el
            if (self.cw, self.ch) != (8, 16) or not self.chars:      # tipo ya trae todas las letras
                self._seed()
            x0, y0 = -(-area[0] // 8) * 8, -(-area[1] // 16) * 16
            return {"cw": 8, "ch": 16, "x0": x0, "y0": y0, "cols": (area[2] - x0) // 8, "rows": (area[3] - y0) // 16}, ink, True
        m = _measure(ink, self.cw, self.ch)
        if not m:
            return None, None, False
        cw, ch, xph, yph, sure, many = (int(v) for v in m)
        alt = self._near(cw, ch, sure, many) if (cw, ch) != (self.cw, self.ch) else None
        if alt:                                           # una letra ya aprendida de esta máquina
            self._use(*alt)
            if many and alt[1] != ch:
                self._rekey(ch)                           # su alto salió del cursor, que se quedaba corto
            elif (cw, ch) != alt:
                m = _measure(ink, self.cw, self.ch)
                if not m:
                    return None, None, False
                cw, ch, xph, yph, sure, many = (int(v) for v in m)
        guess = not sure
        if cw == self.cw and not sure and self.ch:
            sure = True                                   # el alto ya sabido de esta máquina
        x0, y0, x1, y1 = area
        bx, by = (xph - 3) % cw, (yph - 3) % ch           # la tinta lleva 3 px de margen
        cols = (ink.shape[1] - 6 - bx) // cw
        rows = (ink.shape[0] - 3 - by) // ch              # (el último renglón puede quedar cortado 1-3 px por abajo)
        if cols < 1 or rows < 1:
            return None, None, False
        return {"cw": cw, "ch": ch, "x0": int(x0 + bx), "y0": int(y0 + by), "cols": int(cols), "rows": int(rows),
                "loose": not many, "guess": guess}, ink, sure

    def grid(self, png, area):
        """{"cw", "ch", "x0", "y0", "cols", "rows"} de la terminal en `area` (x0, y0 = esquina de la primera celda, en
        píxeles de la pantalla), o None si no se ve letra de ancho fijo."""
        return self._grid(png, area)[0]

    @staticmethod
    def _cells(ink, g, area, rows, dx=0, dy=0):
        """(dibujos normalizados uint8 [filas, columnas, alto*ancho], vacía [filas, columnas], filas tapadas por una raya
        [filas, columnas, alto]) de las filas pedidas. Los subrayados y «───» se quitan antes (`_unline`)."""
        cw, ch = g["cw"], g["ch"]
        bx, by = g["x0"] - area[0] + 3 + dx, g["y0"] - area[1] + 3 + dy
        pics, empty, holes = [], [], []
        for r in rows:
            y = by + r * ch
            band = ink[max(0, y):y + ch, max(0, bx):bx + g["cols"] * cw]
            band = np.pad(band, ((0, ch - band.shape[0]), (0, g["cols"] * cw - band.shape[1])))
            band, lined = _unline(band, cw)
            c = band.reshape(ch, g["cols"], cw).transpose(1, 0, 2).reshape(g["cols"], ch * cw)
            top = c.max(axis=1)
            pics.append(np.clip(np.rint(255 * c / np.maximum(top, 1)[:, None]), 0, 255).astype(np.uint8))
            # vacía si no hay tinta por dentro: el borde de la letra de al lado puede asomar en la primera o la última
            # columna (el suavizado de Windows desborda la celda)
            empty.append(c.reshape(g["cols"], ch, cw)[:, :, 1:-1].max(axis=(1, 2)) < EMPTY)
            holes.append(lined.T)
        return np.array(pics), np.array(empty), np.array(holes)

    def _dist(self, pics, holes=None):
        """Distancia (el píxel que más difiere) de cada dibujo a cada dibujo aprendido: [n, aprendidos]. Las filas tapadas
        por una raya (las de `holes`, de cada dibujo, y las de lo aprendido) no cuentan."""
        a = pics.reshape(-1, pics.shape[-1]).astype(np.int16)
        if pics.shape[-1] != self.pics.shape[-1]:      # lo aprendido es de otro tamaño de letra: no se parece a nada
            return np.full((len(a), len(self.pics)), 999, np.int16)
        out = np.empty((len(a), len(self.pics)), np.int16)
        known = self.pics.astype(np.int16)
        ch = self.ch or 1
        mine = self._holes()
        theirs = holes.reshape(len(a), -1) if holes is not None and holes.size else np.zeros((len(a), ch), bool)
        for i in range(0, len(a), 64):
            diff = np.abs(a[i:i + 64, None, :] - known[None])
            skip = theirs[i:i + 64, None, :] | mine[None]
            if skip.any():
                diff = diff.reshape(len(diff), len(known), ch, -1) * ~skip[..., None]
            out[i:i + 64] = diff.reshape(len(diff), len(known), -1).max(axis=2, initial=0)
        return out

    def _usable(self, g):
        return len(self.chars) and (self.cw, self.ch) == (g["cw"], g["ch"])

    def _align(self, ink, g, area, rows, want=None):
        """La rejilla corrida (±1 px a lo ancho, ±2 a lo alto) a donde mejor casan las celdas con lo aprendido. Con
        `want` = {(fila, col): letra} cuenta solo las celdas donde casa la letra esperada."""
        if not self._usable(g) or not rows or self._tty:  # en la consola de texto la rejilla es exacta
            return g
        best = None
        for dy in (0, -1, 1, -2, 2):
            for dx in (0, -1, 1):
                pics, empty, holes = self._cells(ink, g, area, rows, dx, dy)
                d = self._dist(pics, holes).reshape(len(rows), g["cols"], -1)
                if want:
                    labels = np.array(self.chars)
                    hits = sum(int(d[rows.index(r), c][labels == ch].min(initial=999) <= NEAR) for (r, c), ch in want.items()
                               if ch in self.chars)
                else:
                    hits = int(((d.min(axis=2) <= NEAR) & ~empty).sum())
                score = (hits, -int(np.where(empty, 0, d.min(axis=2)).sum()))
                if best is None or score > best[0]:
                    best = (score, dx, dy)
        if not best[0][0]:
            return g                                      # ninguna celda casa con nada: vale la rejilla medida
        return dict(g, x0=g["x0"] + best[1], y0=g["y0"] + best[2])

    def _decode(self, pics, empty, ch, holes=None):
        """Texto de una fila de celdas: letra aprendida, espacio o U+FFFD. El cursor (si no es una letra) es un espacio."""
        d = self._dist(pics, holes) if self.chars else np.full((len(pics), 1), 999, np.int16)
        labels = np.array(self.chars or [UNKNOWN])
        out = []
        for e, row, pic in zip(empty, d, pics):
            i = int(row.argmin())
            other = row[labels != labels[i]].min(initial=999)
            if e:
                out.append(" ")
            elif row[i] <= NEAR and other - row[i] >= 20:
                out.append(labels[i])
            else:
                out.append(" " if self._cursor(pic, ch, len(pic) // ch) else UNKNOWN)
        return "".join(out)

    # ------------------------------------------------ aprender y leer

    def learn(self, png, area, y, text, x=None):
        """Aprende las letras de un renglón cuyo texto se conoce (lo tecleado). `y` = dentro del renglón; `x` = donde
        empieza el texto (si no se da, el texto acaba donde acaba la tinta del renglón). Devuelve cuántos dibujos nuevos
        ha guardado (0 si el texto no encaja con las celdas con tinta: entonces no aprende nada)."""
        g, ink, sure = self._grid(png, area)
        if not g or not text.strip() or any(_wide(c) or not c.isprintable() for c in text):
            return 0
        if (self.cw, self.ch) != (g["cw"], g["ch"]):
            if not sure:
                return 0                                  # sin el alto de celda medido no se empieza un abecedario
            self._use(g["cw"], g["ch"], fresh=True, loose=g.get("loose"))
        r = int((y - g["y0"]) // g["ch"])
        if not 0 <= r < g["rows"]:
            return 0
        g = self._align(ink, g, area, [r])
        pics, empty, holes = self._cells(ink, g, area, [r])
        pics, empty, holes = pics[0], empty[0], holes[0]
        n = len(text)
        if x is not None:
            starts = [int(round((x - g["x0"]) / g["cw"]))]
        else:
            filled = np.flatnonzero(~empty)
            if not len(filled):
                return 0
            ends = [filled[-1], filled[-1] - 1]           # la última celda con tinta puede ser el cursor
            starts = [e - len(text.rstrip()) + 1 for e in ends]
        for c0 in starts:
            if c0 < 0 or c0 + n > g["cols"]:
                continue
            # (un «_» bajo un subrayado se queda sin tinta al quitar la raya: no se sabe, pero no estorba)
            if all(empty[c0 + i] == (ch == " ") or (ch == "_" and holes[c0 + i].any()) for i, ch in enumerate(text)):
                break
        else:
            return 0
        new = 0
        for i, ch in enumerate(text):
            if ch == " " or empty[c0 + i]:
                continue
            pic, hole = pics[c0 + i], holes[c0 + i]
            if len(self.chars):
                d = self._dist(pic[None], hole[None])[0]
                labels = np.array(self.chars)
                mine, other = d[labels == ch], d[labels != ch]
                if mine.size and (mine.min() <= SAME or mine.size >= VARIANTS):
                    continue
                if other.size and other.min() <= SAME:
                    continue                              # se parece a otra letra: mejor no aprenderlo
            self.chars.append(ch)
            self.pics = np.vstack([self.pics, pic[None]])
            self.holes = np.vstack([self._holes()[:len(self.pics) - 1], hole[None]])
            new += 1
        if new:
            self.save()
        return new

    def read_row(self, png, area, y):
        """(texto del renglón que pasa por `y`, cuántas celdas con tinta no reconoce). Sin espacios al final."""
        g, ink, _ = self._grid(png, area)
        if not g:
            return "", 0
        r = int((y - g["y0"]) // g["ch"])
        if not 0 <= r < g["rows"]:
            return "", 0
        g = self._align(ink, g, area, [r])
        pics, empty, holes = self._cells(ink, g, area, [r])
        text = self._decode(pics[0], empty[0], g["ch"], holes[0]).rstrip()
        return text, text.count(UNKNOWN)

    def read(self, png, area):
        """Todos los renglones con texto: [{"text", "x", "y", "h", "unknown"}], de arriba abajo."""
        g, ink, _ = self._grid(png, area)
        if not g:
            return []
        rows = list(range(g["rows"]))
        _p, empty, _h = self._cells(ink, g, area, rows)
        full = [r for r in rows if not empty[r].all()]
        sample = sorted(full, key=lambda r: empty[r].sum())[:3]
        g = self._align(ink, g, area, sample)
        pics, empty, holes = self._cells(ink, g, area, rows)
        out = []
        for r in rows:
            if empty[r].all():
                continue
            text = self._decode(pics[r], empty[r], g["ch"], holes[r]).rstrip()
            lead = len(text) - len(text.lstrip())
            out.append({"text": text.lstrip(), "x": g["x0"] + lead * g["cw"], "y": g["y0"] + r * g["ch"], "h": g["ch"],
                        "unknown": text.count(UNKNOWN)})
        return out

    # ------------------------------------------------ comprobar lo tecleado

    def check_typed(self, before, after, area, text):
        """¿Lo que se ve tecleado en `after` (y no estaba en `before`) es exactamente `text`?
        {"ok": True|False|None, "seen", "why", "left", "y", "front", "cells", "unsure", "lost"}. ok=False SOLO si es seguro
        (celdas de más o de menos, o una letra ya aprendida que muestra otra letra aprendida, y con la celda medida, no
        supuesta); None si no se puede saber.
        «lost»: las posiciones de los «_» que un subrayado deja sin tinta (en esa celda no hay más que la raya)."""
        res = {"ok": None, "seen": "", "why": "", "left": None, "y": None, "front": "", "cells": 0}
        g, ink, sure = self._grid(after, area)
        if not sure or g.get("guess"):                        # la celda se ve en la de antes (allí estaba el cursor solo): es
            gb, _ink, sure_b = self._grid(before, area)   # la misma terminal (con lo tecleado, el cursor puede tapar
            if gb and sure_b and not gb.get("guess"):         # una letra)
                g, sure, ink = gb, True, _load(after, area)[1]
        if g and (self.cw, self.ch) != (g["cw"], g["ch"]):  # una letra que aún no conoce (otra terminal): se empieza con
            if sure:                                      # ella (lo aprendido de la otra queda guardado aparte)
                self._use(g["cw"], g["ch"], fresh=True, loose=g.get("loose"))
        if not g:
            return dict(res, why="no veo una terminal de letra fija")
        if self.chars and (self.cw, self.ch) != (g["cw"], g["ch"]):      # otra letra (otra máquina, zoom): no la conoce
            return dict(res, why="la letra ha cambiado de tamaño: aún no la conozco")
        if any(_wide(c) or not c.isprintable() for c in text) or not text.strip():
            return dict(res, why="el texto lleva signos que no ocupan una celda")
        rgb_b, ink_b = _load(before, area)
        rgb_a, _ = _load(after, area)
        if rgb_a.shape != rgb_b.shape:
            return dict(res, why="las dos capturas no son del mismo tamaño")
        out = self._check(rgb_b, rgb_a, ink_b, ink, g, area, text, res)
        if out["ok"] is False and g.get("guess"):
            # Con pocos renglones a la vista (una terminal recién abierta, con su cabecera y renglones en blanco, o tras
            # un «cls») el alto de la celda es una suposición, y un «no» sacado de ella no es seguro: en el Terminal de
            # Windows 11 daba por mal tecleadas órdenes bien tecleadas («sobra alguna tecla»: la barrita del cursor).
            # Sin esa opinión decide el lector de pantalla, como cuando aún no se conoce la letra.
            out = dict(out, ok=None, unsure=None, why="no estoy segura del tamaño de la celda: " + out["why"])
        elif out["ok"] is None and g.get("guess") and out.get("unsure") is not None:
            out = dict(out, unsure=None)      # (con la celda supuesta, ninguna letra cuenta como comprobada)
        return out

    def _changed(self, rgb_b, rgb_a, g, area):
        """(celdas que han cambiado [filas, columnas], filas que ha subido la pantalla)."""
        cw, ch, rows, cols = g["cw"], g["ch"], g["rows"], g["cols"]
        bx, by = g["x0"] - area[0], g["y0"] - area[1]

        def grid_of(rgb):
            a = rgb[by:by + rows * ch, bx:bx + cols * cw]
            a = np.pad(a, ((0, rows * ch - a.shape[0]), (0, cols * cw - a.shape[1]), (0, 0)), mode="edge")
            return a.reshape(rows, ch, cols, cw, 3)

        a, b = grid_of(rgb_a), grid_of(rgb_b)
        best = None
        for s in range(min(4, rows)):                      # al dar la vuelta en el último renglón, la pantalla sube
            bb = np.concatenate([b[s:], np.repeat(b[-1:], s, axis=0)]) if s else b
            diff = np.abs(a - bb).max(axis=(1, 3, 4)) > EMPTY
            if best is None or diff.sum() < best[0].sum():
                best = (diff, s)
        return best

    @staticmethod
    def _cursor(pic, ch, cw):
        """¿Parece el cursor? Bloque lleno o hueco, raya de abajo o barra a la izquierda."""
        on = pic.reshape(ch, cw) > 127
        if on.mean() >= 0.85:
            return True
        # bloque encima de una letra (zsh: la letra de la sugerencia sale oscura dentro): las dos columnas del borde
        # llenas en casi todo el alto, y lleno en buena parte (el bloque puede ser 1 px más bajo que el renglón)
        edge = on[:, 0] & on[:, -1]
        if edge.sum() >= 0.75 * ch and on[edge].mean() >= 0.55 and on[~edge].sum() <= 0.3 * on[~edge].size:
            return True
        rows, cols = on.mean(axis=1), on.mean(axis=0)
        if rows[0] >= 0.85 and rows[-1] >= 0.85 and cols[0] >= 0.85 and cols[-1] >= 0.85:
            return True                                    # bloque hueco (ventana sin el foco)
        full = rows >= 0.85                                # raya de abajo (puede caer una fila más arriba o más abajo)
        if full.any() and rows[~full].max(initial=0) <= 0.05:
            ys = np.flatnonzero(full)
            if ys[-1] - ys[0] + 1 == len(ys) <= max(2, ch // 4) and ys[0] >= 0.6 * ch:
                return True
        # barra a la izquierda: 1 o 2 columnas pegadas al borde izquierdo (a 1 px como mucho), seguidas de arriba abajo
        # en al menos el 60 % del alto (la del Terminal de Windows 11 no llega al 85 %: se ha visto al 78 %) y nada más
        # en la celda. Ninguna letra es así: la «|» va en el centro de su celda, y la «l», la «I» y el «1» llevan patas
        # o remates en otras columnas (la «i», la «!» y los «:» van partidos)
        bar = cols >= 0.6
        if bar.any() and cols[~bar].max(initial=0) <= 0.05:
            xs = np.flatnonzero(bar)
            if not (xs[-1] - xs[0] + 1 == len(xs) <= 2 and xs[0] <= 1):
                return False
            ys = np.flatnonzero(on[:, xs].any(axis=1))
            return ys[-1] - ys[0] + 1 >= 0.6 * ch and on[ys[0]:ys[-1] + 1, xs].any(axis=1).all()
        return False

    def _check(self, rgb_b, rgb_a, ink_b, ink, g, area, text, res):
        diff, s = self._changed(rgb_b, rgb_a, g, area)
        spots = np.argwhere(diff)
        if not len(spots):
            return dict(res, why="no ha cambiado nada en la terminal")
        # lo tecleado empieza donde estaba el cursor antes de teclear; si no se veía, en la primera celda cambiada
        r0, c0 = (int(v) for v in spots[0])
        for r, c in spots:
            if r + s < g["rows"]:
                pic, e, _h = (v[0][c] for v in self._cells(ink_b, g, area, [r + s]))
                if not e and self._cursor(pic, g["ch"], g["cw"]):
                    r0, c0 = int(r), int(c)
                    break
        spots = spots[(spots[:, 0] > r0) | ((spots[:, 0] == r0) & (spots[:, 1] >= c0))]
        lead = len(text) - len(text.lstrip(" "))
        n = len(text)
        later = spots[spots[:, 0] > r0]
        wraps = len(later) > 0
        first_row_end = int(spots[spots[:, 0] == r0][:, 1].max())
        # anchos de renglón posibles (cuántas celdas caben antes de dar la vuelta) y dónde empieza el renglón siguiente
        restart = int(later[:, 1].min()) if wraps else 0
        widths = range(first_row_end + 1, g["cols"] + 1) if wraps else [g["cols"]]
        best = None
        for start in [c0 - j for j in range(lead, -1, -1) if c0 - j >= 0]:
            for wd in widths:
                pos = self._layout(r0, start, restart, wd, n + 1, g)
                if pos is None:
                    continue
                want = {p: ch for p, ch in zip(pos, text) if ch != " "}
                rows = sorted({p[0] for p in pos})
                al = self._align(ink, g, area, rows, want)
                verdict = self._judge(ink, al, area, rows, pos, text, diff, s)
                if best is None or verdict[0] < best[0][0]:
                    best = (verdict, al, pos)
                if verdict[0] == 0:
                    break
            if best and best[0][0] == 0:
                break
        if best is None:
            return dict(res, why="lo tecleado no cabe en la terminal")
        (rank, why, seen, cells, verified, unknown, *rest), al, pos = best
        # «unsure»: con las celdas encajando, las posiciones de las letras que no ha podido confirmar (None si alguna
        # se parece a otra letra ya aprendida); no se dice nada de ellas si las celdas no encajan
        res["unsure"] = rest[0] if rank == 0 and rest else None
        res["lost"] = rest[1] if rank == 0 and len(rest) > 1 else []
        res.update(seen=seen, why=why, cells=cells, left=al["x0"] + pos[0][1] * al["cw"],
                   y=al["y0"] + pos[0][0] * al["ch"] + al["ch"] // 2)
        pics, empty, holes = self._cells(ink, al, area, [pos[0][0]])
        res["front"] = self._decode(pics[0][:pos[0][1]], empty[0][:pos[0][1]], al["ch"], holes[0][:pos[0][1]]).rstrip()
        letters = sum(c != " " for c in text)
        if rank == 2:
            res["ok"] = False
        elif rank == 0 and verified == letters:          # todas las letras comprobadas una a una
            res["ok"] = True
        elif rank == 0:
            res["why"] = f"las celdas encajan; letras comprobadas {verified} de {letters} ({unknown} sin aprender)"
        return res

    @staticmethod
    def _layout(r0, c0, restart, width, n, g):
        """Las celdas (fila, col) de `n` letras seguidas desde (r0, c0), dando la vuelta tras `width` celdas."""
        pos, r, c = [], r0, c0
        for _ in range(n):
            if c >= width:
                r, c = r + 1, restart
            if r >= g["rows"]:
                return None
            pos.append((r, c))
            c += 1
        return pos

    def _judge(self, ink, g, area, rows, pos, text, diff, s):
        """(rango, por qué, visto, celdas, letras comprobadas, letras sin aprender). Rango 0 = las celdas encajan (y
        ninguna letra conocida lo contradice), 2 = seguro que no es lo esperado."""
        pics, empty, holes = self._cells(ink, g, area, rows)
        at = {r: i for i, r in enumerate(rows)}

        def cell(p):
            return (pics[at[p[0]], p[1]], empty[at[p[0]], p[1]]) if p[0] in at else (None, True)

        def hole(p):
            return holes[at[p[0]], p[1]] if p[0] in at else np.zeros(g["ch"], bool)

        n = len(text)
        tail = pos[n]
        cursor_at = None
        # ¿dónde está el cursor? la primera celda cambiada con forma de cursor, desde el principio de lo tecleado
        for i, p in enumerate(pos):
            pic, e = cell(p)
            if not e and diff[p] and (i >= n or text[i] != "_") and self._cursor(pic, g["ch"], g["cw"]):
                cursor_at = i                              # (un «_» esperado no se toma por el cursor de raya)
                break
        seen = self._decode(np.array([cell(p)[0] if cell(p)[0] is not None else np.zeros(g["ch"] * g["cw"], np.uint8)
                                      for p in pos[:n]]), np.array([cell(p)[1] for p in pos[:n]]), g["ch"],
                            np.array([hole(p) for p in pos[:n]]))
        # cuántas celdas ocupa lo tecleado: hasta el cursor o hasta la última cambiada con tinta
        changed_ink = [i for i, p in enumerate(pos) if diff[p] and not cell(p)[1]]
        cells = cursor_at if cursor_at is not None else (changed_ink[-1] + 1 if changed_ink else 0)
        if cursor_at is not None and cursor_at < len(text.rstrip()):
            return 2, f"celdas: se ven {cursor_at} y se esperaban {n} (falta alguna tecla)", seen, cells, 0, 0
        lost = set()                                      # «_» bajo un subrayado: al quitar la raya no queda tinta
        for i, ch in enumerate(text):
            pic, e = cell(pos[i])
            if ch == "_" and e and hole(pos[i]).any():
                lost.add(i)
            elif (ch == " ") != e:
                if ch == " ":
                    return 2, f"celdas: hay tinta donde va un espacio (posición {i + 1})", seen, cells, 0, 0
                return 2, f"celdas: falta tinta en la posición {i + 1} («{ch}»)", seen, cells, 0, 0
        pic, e = cell(tail)
        if not e and diff[tail] and cursor_at != n:
            # una letra de más al final... o una sugerencia de la shell (zsh), que sale más apagada y no cuenta
            if self._level(ink, g, area, [tail], "x") >= 0.8 * self._level(ink, g, area, pos[:n], text):
                return 2, f"celdas: se ven {n + 1} o más y se esperaban {n} (sobra alguna tecla)", seen, cells, 0, 0
        # letras: una aprendida que muestra OTRA aprendida es un error seguro
        verified = unknown = 0
        unsure, clash = [], False                         # sin confirmar; ¿alguna se parece a otra letra aprendida?
        if self._usable(g):
            labels = np.array(self.chars)
            for i, ch in enumerate(text):
                if ch == " ":
                    continue
                pic, _e = cell(pos[i])
                d = self._dist(pic[None], hole(pos[i])[None])[0]
                j = int(d.argmin())
                wrong = 2, f"letra: en la posición {i + 1} se ve «{labels[j]}» y se esperaba «{ch}»", seen, cells, 0, 0
                if i in lost or (ch in OPS and OPS & set(text[max(0, i - 1):i] + text[i + 1:i + 2])):
                    # «no lo sé», nunca un error: un «_» tapado, o un signo pegado a otro (la letra puede dibujar los
                    # dos juntos: «&&», «<>», «->», «==», «//»… en Fira Code ocupan sus celdas, pero no son las sueltas)
                    if d[labels == ch].min(initial=999) <= NEAR or (i in lost and self._hidden(hole(pos[i]))):
                        verified += 1
                    else:
                        unknown += ch not in self.chars
                        unsure.append(i)
                    continue
                if ch not in self.chars:
                    # una letra aún sin aprender: solo es seguro que NO está si la celda es, clavada, otra ya aprendida
                    if d[j] <= SAME + 16:
                        return wrong
                    unknown += 1
                    unsure.append(i)
                    clash = clash or d[j] <= NEAR
                    continue
                mine = d[labels == ch].min()
                if mine <= NEAR:
                    verified += 1
                elif labels[j] != ch and d[j] <= SAME + 16 and mine >= FAR:
                    return wrong
                else:
                    unsure.append(i)
                    clash = clash or (labels[j] != ch and d[j] <= NEAR)
        else:
            unknown = sum(c != " " for c in text)
            unsure = [i for i, c in enumerate(text) if c != " "]
        return 0, "encaja", seen, cells, verified, unknown, (None if clash else unsure), sorted(lost)

    def _hidden(self, hole):
        """¿Algún «_» aprendido cae entero bajo la raya (filas `hole`) de una celda que se ha quedado sin tinta al quitarla?
        Entonces esa celda es el «_» (la QTerminal de Kali dibuja el subrayado de zsh en su misma fila): cualquier otro
        signo dejaría tinta fuera de la raya. (Se mira el «_» aprendido y no la celda: en ella solo queda, si acaso, el
        suavizado de la letra de al lado en su borde.)"""
        ch = self.ch or 1
        for k in np.flatnonzero(np.array(self.chars) == "_"):
            pic, under = self.pics[k].reshape(ch, -1)[:, 1:-1], hole & ~self._holes()[k]
            if pic[under].max(initial=0) > NEAR and pic[~under].max(initial=0) <= NEAR:
                return True
        return False


    @staticmethod
    def _level(ink, g, area, pos, text):
        """Lo fuerte que es la tinta de esas celdas (mediana de su máximo): una sugerencia de la shell sale apagada."""
        vals = []
        for (r, c), ch in zip(pos, text):
            if ch == " ":
                continue
            y, x = g["y0"] - area[1] + 3 + r * g["ch"], g["x0"] - area[0] + 3 + c * g["cw"]
            vals.append(float(ink[y:y + g["ch"], x:x + g["cw"]].max(initial=0)))
        return float(np.median(vals)) if vals else 0.0
