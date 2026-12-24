"""El lector de pantalla: lee el texto de una captura, lo compara tolerando lo que el lector confunde y busca textos.

Tres partes, de arriba abajo: leer (`read`, `read_union`, `read_line`, `rows`), comparar (`norm`, `fold`, `similar`,
`same`) y buscar (`find`, `find_all`, `count`), más `values`, que saca datos con forma (una IP, una MAC, un número).
Los «items» son lo que devuelve `read`: [{"text", "x", "y", "w", "h", "score"}], en píxeles de la pantalla completa.
No depende de ningún otro módulo del programa.
"""
import difflib
import functools
import hashlib
import io
import os
import re
import threading
import unicodedata
from collections import OrderedDict
from pathlib import Path

MODELS = Path(os.environ.get("SCRIPTS_ASIX_MODELS", Path.home() / ".local" / "share" / "scripts-asix" / "modelos"))
SMALL = 6          # letra pequeña: el cuerpo de las letras (el alto de una «x») no llega a 6 px; entonces se lee ampliada
EDGE = 736         # por debajo de este lado el lector estira la imagen por su cuenta: se le da ya con ese tamaño

# ---------------------------------------------------------------- leer

_engine = None
_lock = threading.RLock()      # el lector se usa de uno en uno: lo llaman el motor y el revisor desde hilos distintos
_cache = OrderedDict()         # las 8 últimas lecturas: la misma captura la miran el clasificador, el buscador y el revisor
_WIDE = str.maketrans({"《": "«", "》": "»", "“": '"', "”": '"', "‘": "'", "’": "'", "′": "'", "。": "."})
_CJK = re.compile(r"[\u2e80-\u9fff\uf900-\ufaff]+")          # los signos chinos y japoneses


def _reader():
    """El lector, uno solo para todo el programa. Se crea sin el tope de fábrica (encoge lo que pase de 2000 px) y con
    el detector algo menos exigente (0,4 en vez de 0,5): con 0,5 se deja renglones enteros de letra de color apagado."""
    global _engine
    if _engine is None:
        from rapidocr_onnxruntime import RapidOCR
        own = {}
        if (MODELS / "ocr-rec.onnx").exists():        # un modelo que sepa tildes y eñes, si el alumno lo ha añadido
            own["rec_model_path"] = str(MODELS / "ocr-rec.onnx")
            if (MODELS / "ocr-rec.txt").exists():
                own["rec_keys_path"] = str(MODELS / "ocr-rec.txt")
        try:
            _engine = RapidOCR(max_side_len=100000, det_box_thresh=0.4, **own)
        except Exception:
            if not own:
                raise
            _engine = RapidOCR(max_side_len=100000, det_box_thresh=0.4)      # el modelo añadido no carga: el de fábrica
    return _engine


@functools.lru_cache(maxsize=2)
def _open(png):
    """La imagen de la captura (se guardan las dos últimas: la de antes y la de después de cada paso)."""
    from PIL import Image
    return Image.open(io.BytesIO(png)).convert("RGB")


def _clean(text):
    """Lo leído sin las rarezas del lector, que está hecho para chino: signos «anchos» y comillas curvas por los
    normales, y un hueco en vez de los signos chinos que pone donde hay un icono o una casilla."""
    return " ".join(_CJK.sub(" ", unicodedata.normalize("NFKC", text).translate(_WIDE)).split())


def _scan(png, zone, scale):
    """Una lectura de verdad de la captura (o de `zone`), a tamaño real o ampliada."""
    from PIL import Image
    img, x0, y0 = _open(png), 0, 0
    if zone:
        x0, y0 = max(0, int(zone[0])), max(0, int(zone[1]))
        img = img.crop((x0, y0, min(img.width, int(zone[2])), min(img.height, int(zone[3]))))
    if img.width < 4 or img.height < 4:
        return []
    if scale > 1:
        img = img.resize((img.width * scale, img.height * scale), Image.LANCZOS)
    if min(img.size) < EDGE:
        # un trozo pequeño: el lector lo estiraría hasta EDGE (una escala que no es entera, y lee peor). Se le da sobre
        # un lienzo de ese tamaño relleno con su color de fondo, y así lo lee tal cual
        back = max(img.getcolors(img.width * img.height), key=lambda c: c[0])[1]      # su color más repetido
        canvas = Image.new("RGB", (max(img.width, EDGE), max(img.height, EDGE)), back)
        canvas.paste(img, (0, 0))
        img = canvas
    result, _ = _reader()(img, use_cls=False)
    items = []
    for box, text, score in result or []:
        text = _clean(text)
        if text:
            xs, ys = [p[0] for p in box], [p[1] for p in box]
            items.append({"text": text, "x": min(xs) / scale + x0, "y": min(ys) / scale + y0,
                          "w": (max(xs) - min(xs)) / scale, "h": (max(ys) - min(ys)) / scale, "score": float(score)})
    return items


def _small(png, items):
    """¿Es pequeña la letra de estos textos? Dentro de cada caja se mide el cuerpo de las letras: de la primera a la
    última fila con mucha tinta (lo que sube o baja de ahí son palos y rabos sueltos). Decide la mediana."""
    import numpy as np
    gray = np.asarray(_open(png).convert("L"), dtype="int16")
    sizes = []
    for it in items:
        g = gray[int(it["y"]):int(it["y"] + it["h"]) + 1, int(it["x"]):int(it["x"] + it["w"]) + 1]
        if len(it["text"]) < 4 or g.shape[0] < 4:
            continue
        ink = abs(g - int(np.median(g)))                 # lo que se aparta del fondo
        if ink.max() >= 40:
            per_row = (ink > ink.max() * 0.5).sum(axis=1)
            dense = np.where(per_row >= np.sort(per_row)[-3] * 0.5)[0]      # la 3.ª fila más llena: un subrayado no manda
            sizes.append(dense[-1] - dense[0] + 1)
    return bool(sizes) and float(np.median(sizes)) < SMALL


def _cached(png, zone, scale):
    key = (hashlib.blake2b(png, digest_size=16).digest(), zone, scale)
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]
    if scale is None:
        items = _cached(png, zone, 1)
        if _small(png, items):
            items = _cached(png, zone, 2)
    else:
        items = _scan(png, zone, scale)
    _cache[key] = items
    while len(_cache) > 8:
        _cache.popitem(last=False)
    return items


def read(png, zone=None, scale=None):
    """Los textos que se ven en la captura, o solo en `zone`: [{"text", "x", "y", "w", "h", "score"}], siempre en píxeles
    de la pantalla completa. `scale` 1 lee a tamaño real y 2 ampliada al doble; sin él se lee a tamaño real y, si la
    letra es pequeña, se relee ampliada y vale esa lectura."""
    with _lock:
        return [dict(it) for it in _cached(png, tuple(zone) if zone else None, scale)]


def _overlap(a, b):
    """Qué parte de la caja más pequeña de las dos queda dentro de la otra (0..1)."""
    w = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
    h = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
    return max(w, 0) * max(h, 0) / max(min(a["w"] * a["h"], b["w"] * b["h"]), 1e-6)


def read_union(png, zone=None):
    """Las dos lecturas juntas, a tamaño real y ampliada: lo que una se deja o lee mal, a veces lo acierta la otra. Si
    dos textos ocupan el mismo sitio se queda el de más nota (a igualdad, el más largo). Tarda como tres lecturas."""
    out = []
    for it in sorted(read(png, zone, 1) + read(png, zone, 2), key=lambda it: (-it["score"], -len(it["text"]))):
        if not any(_overlap(it, o) > 0.6 for o in out):
            out.append(it)
    return sorted(out, key=lambda it: (it["y"], it["x"]))


def read_line(png, box, scale=2):
    """Un renglón ENTERO leído de una vez, sin buscar antes dónde hay texto: (texto, nota). `box` es el rectángulo
    justo del renglón; sin bordes de más, que estropean la lectura. ("", 0.0) si no hay nada."""
    from PIL import Image
    full = _open(png)
    img = full.crop((max(0, int(box[0])), max(0, int(box[1])), min(full.width, int(box[2])), min(full.height, int(box[3]))))
    if img.width < 2 or img.height < 2:
        return "", 0.0
    if scale > 1:
        img = img.resize((img.width * scale, img.height * scale), Image.LANCZOS)
    with _lock:
        result, _ = _reader()(img, use_det=False, use_cls=False, use_rec=True)
    text, score = result[0] if result else ("", 0.0)
    return _clean(text), float(score)


def _lines(items):
    """Los textos repartidos por renglones (de arriba abajo, y cada renglón de izquierda a derecha)."""
    out = []
    for it in sorted(items, key=lambda i: i["y"] + i["h"] / 2):
        cy = it["y"] + it["h"] / 2
        if out and abs(out[-1][0] - cy) < max(it["h"], 8) * 0.6:
            out[-1][1].append(it)
        else:
            out.append([cy, [it]])
    return [sorted(its, key=lambda i: i["x"]) for _, its in out]


def rows(items):
    """Los textos agrupados por renglones, de arriba abajo: [{"text", "x", "y", "h"}]. La `x` es donde empieza el
    renglón de verdad: un simbolito suelto leído a su izquierda (un icono de la barra lateral) no cuenta."""
    out = []
    for its in _lines(items):
        y0 = min(i["y"] for i in its)
        main = next((i for i in its if len(i["text"].strip()) >= 6), its[0])
        out.append({"text": " ".join(i["text"] for i in its), "x": main["x"], "y": y0,
                    "h": max(i["y"] + i["h"] for i in its) - y0})
    return out


# ---------------------------------------------------------------- comparar

_QUOTES = "'\"`«»“”‘’′"
_ILL = str.maketrans("i|", "ll")
_TWINS = str.maketrans("01i|5", "ollls")           # lo que el lector no distingue: 0=o, 1=l=i=|, 5=s
# parejas de letras que el lector junta o parte (con la «i» ya vuelta «l»): rr=r, rn=m, rm=m, ri=n, ni=n («contrasenia»),
# fi=n («contrasefia») y q=g. Solo se miran en textos de 5 letras o más
_PAIRS = (("rr", "r"), ("rn", "m"), ("rm", "m"), ("rl", "n"), ("nl", "n"), ("fl", "n"), ("q", "g"))
_DIGITS = str.maketrans("olis|", "01151")


@functools.lru_cache(maxsize=4096)                 # los textos de una pantalla se comparan una y otra vez
def norm(s):
    """En minúsculas, sin acentos y con espacios simples."""
    s = unicodedata.normalize("NFKD", s).lower()
    return re.sub(r"\s+", " ", "".join(c for c in s if unicodedata.category(c) != "Mn")).strip()


@functools.lru_cache(maxsize=4096)
def _squash(s):
    """`norm` sin espacios ni comillas, y con el 6 que el lector pone por una «ó» («informaci6n», «sesi6n») arreglado."""
    return re.sub(r"(?<=[a-z])6(?=n)", "o", "".join(c for c in norm(s) if c != " " and c not in _QUOTES))


def fold(s):
    """El texto tal como lo confunde el lector: sin espacios, mayúsculas, acentos ni comillas, y con 0=o, 1=l=i=|, 5=s."""
    return _squash(s).translate(_TWINS)


@functools.lru_cache(maxsize=4096)
def _skel(s):
    """`fold` con las parejas de letras igualadas («Adrninistrador» y «Administrador» quedan iguales). Las parejas se
    miran antes de igualar las cifras: «Router1» no es «Routen»."""
    f = _squash(s).translate(_ILL)
    for a, b in _PAIRS:
        f = f.replace(a, b)
    return f.translate(_TWINS)


def _seen(s):
    """El texto con la «í» de final de palabra como la suele dejar el lector: una «f» («Sf», «aquf»)."""
    return re.sub(r"[íÍ]\b", "f", unicodedata.normalize("NFC", s))


def _nums(s):
    """Las cifras de un texto, con sus gemelas ya arregladas («l0» es «10»). Dos textos con cifras distintas son dos
    textos distintos, por mucho que se parezcan."""
    return [n.translate(_DIGITS) for n in re.findall(r"[olis|]*\d[\dolis|]*", _squash(s))]


def similar(a, b):
    """Cuánto se parecen dos textos tal como los ve el lector (sobre `fold`): de 0 a 1, y 1.0 si son iguales."""
    fa, fb = fold(a), fold(b)
    return 1.0 if fa == fb else difflib.SequenceMatcher(None, fa, fb, autojunk=False).ratio()


def _near(a, b, floor=0.0):
    """(letras sueltas distintas, parecido 0..1) entre dos textos, quitado ya lo que el lector confunde siempre. Las
    letras son None si no pueden ser el mismo texto mal leído: cifras distintas, un trozo entero distinto (más de dos
    letras seguidas), dos letras que aparecen o desaparecen de golpe («no», «in», «es») o una letra de más o de menos
    en una punta (un prefijo o un plural: «Apagar» / «Pagar», «Usuario» / «Usuarios»). Si ni con todas las letras en
    su sitio llegarían a parecerse `floor`, no se molesta en echar la cuenta."""
    ka, kb = _skel(a), _skel(b)
    if ka == kb:
        return 0, 1.0
    m = difflib.SequenceMatcher(None, ka, kb, autojunk=False)
    if m.real_quick_ratio() < floor or m.quick_ratio() < floor or _nums(a) != _nums(b):
        return None, 0.0
    n = 0
    for tag, i1, i2, j1, j2 in m.get_opcodes():
        if tag != "equal":
            da, db = i2 - i1, j2 - j1
            tip = i1 + j1 == 0 or (i2, j2) == (len(ka), len(kb))
            if max(da, db) > 2 or abs(da - db) > 1 or (da != db and tip and any(c.isalnum() for c in ka[i1:i2] + kb[j1:j2])):
                return None, m.ratio()
            n += max(da, db)
    return n, m.ratio()


def _same(a, b, tol):
    fa, fb = fold(a), fold(b)
    size = min(len(fa), len(fb))
    if fa == fb or size < 5:                        # en textos cortos una letra distinta es otro texto («CLT» no es «CLI»)
        return fa == fb
    if tol is None:
        tol = 0 if size < 8 else 1 if size < 16 else 2 if size < 32 else 3
    typos = _near(a, b)[0] if tol else 0 if _skel(a) == _skel(b) else None
    return typos is not None and typos <= tol


def same(a, b, tol=None):
    """¿Son el mismo texto, tolerando lo que el lector confunde? Siempre: espacios, mayúsculas, acentos, comillas, las
    gemelas de `fold` y la «í» final leída «f». En textos de 5 letras o más, además, las parejas (rn=m, ri=n, rr=r,
    ñ=ni=n, g=q) y hasta `tol` letras sueltas cambiadas: por defecto ninguna hasta 7 letras, 1 hasta 15, 2 hasta 31 y 3
    de ahí en adelante. Nunca da por iguales dos textos con cifras distintas, ni uno que es el otro con algo delante o
    detrás («Deshabilitar» / «Habilitar», «No permitir» / «Permitir», «Aceptar» / «Aceptar todo»)."""
    return _same(a, b, tol) or _same(_seen(a), _seen(b), tol)


# ---------------------------------------------------------------- buscar

# lo que, justo delante de lo buscado, lo convierte en otra cosa: una negación («No permitir»), una palabra que hace
# de él otro campo («Confirmar contraseña») o un prefijo contrario pegado («Deshabilitar»)
_NOT = {_skel(w) for w in ("no", "not", "don't", "sin", "sense", "without", "nunca", "never", "mai", "confirmar", "confirma",
                           "confirme", "confirmeu", "confirm", "repetir", "repite", "repita", "repeteix", "repeat", "retype")}
_PREFIX = {"des", "in", "im", "dis", "un", "no", "anti"}
# la marca de agua de un Windows sin activar («Activar Windows» / «Ve a Configuración para activar Windows.», entera o
# partida en renglones) está siempre en pantalla y nunca es lo que se busca. Así queda después de `fold`
_MARK = re.compile(r"^actlva(r|te)wlndows\W*$|(raclonparaactlvar|tlngstoactlvate)(wlndows)?\W*$")


def _tail(s):
    """(el texto sin los dos puntos ni los puntos del final, ¿acababa en algún punto?)"""
    end = re.search(r"[\s.:]*$", s).start()
    return (s[:end], "." in s[end:]) if end else (s, False)


def _flips(nt, start):
    """¿Lo que hay justo delante de lo buscado, en un texto corto, lo convierte en otra cosa?"""
    before = nt[:start].split()
    return len(nt.split()) <= 5 and bool(before) and _skel(before[-1].strip(".,;:()")) in _NOT


def _part(nt, q, fq, dots, near):
    """Lo buscado como PALABRAS ENTERAS de un texto más largo: (rango, nota, dónde empieza, dónde acaba) del mejor
    trozo, o None. El trozo nunca parte una palabra. Sin `near` tiene que ser igual, tolerando lo que el lector
    confunde (rango 2); con `near`, parecerse mucho (rango 4). Si lo que lleva delante le da la vuelta, rango 5."""
    flat, at = fold(nt), [0]
    for c in nt:                                    # cuántas letras de `flat` hay antes de cada sitio del texto
        at.append(at[-1] + (c != " " and c not in _QUOTES))
    words = [m.span() for m in re.finditer(r"\w+|[^\w\s]", nt)]
    slack = max(2, len(fq) // 8) if len(fq) >= 5 else 0      # las letras de más o de menos que puede tener el trozo
    best = None
    for i, (a, _) in enumerate(words):
        for _, b in words[i:]:
            size = at[b] - at[a]
            if size > len(fq) + slack:
                break
            if size < len(fq) - slack or (dots and not nt[b:].replace(" ", "").startswith("..")):
                continue
            piece = nt[a:b]
            if near:
                typos, score = _near(q, piece, 0.8)
                rank = 4 if typos is not None and score >= 0.8 else None
            else:                                   # letra por letra; con gemelas (3 letras o más) o con parejas (5 o más)
                score = 1.0 if piece == q else 0.9
                twins = flat[at[a]:at[b]] == fq and len(fq) > 2
                rank = 2 if piece == q or twins or (len(fq) >= 5 and _skel(piece) == _skel(q)) else None
            if rank and (best is None or score > best[1]):
                best = (rank, score, a, b)
    if best and _flips(nt, best[2]):
        return (5, 0.0) + best[2:]
    if not best and not near and len(nt.split()) <= 5:      # «Deshabilitar» para «Habilitar»
        m = re.search(r"(?<![^\W_])([^\W\d_]+)" + re.escape(q) + r"(?!\w)", nt)
        if m and m.group(1) in _PREFIX:
            return 5, 0.0, m.start(), m.end()
    return best


def _places(text, nt):
    """Dónde cae en `text` cada letra de `nt` (= norm(text)): pos[k] = índice en `text` de la letra k, y pos[len(nt)] =
    el final. `norm` junta los espacios seguidos: sin esto, el sitio de un trozo en un renglón con columnas
    («enp0s3      UP      22.22.22.10/24») saldría corrido hacia la izquierda. None si no se puede casar."""
    if len(nt) == len(text):
        return None                                 # nada se ha juntado ni quitado: la proporción ya es exacta
    out, pos, gap = [], [], False
    for i, ch in enumerate(text):
        for c in unicodedata.normalize("NFKD", ch).lower():
            if unicodedata.category(c) == "Mn":
                continue
            if c.isspace():
                gap = bool(out)                     # los espacios del principio no cuentan; los seguidos, como uno
                continue
            if gap:
                out.append(" ")
                pos.append(i - 1)                   # el espacio que queda es el último de la tira
                gap = False
            out.append(c)
            pos.append(i)
    if "".join(out) != nt:
        return None
    return pos + [pos[-1] + 1 if pos else 0]


def _hits(items, query, strict):
    """Los aciertos de UNA forma de escribir lo buscado: [(rango, nota 0..1, item, dónde empieza, dónde acaba)], con
    el sitio como parte del ancho del texto (0..1)."""
    nq = norm(query)
    q, dots = _tail(nq)                             # lo buscado sin «:» ni «...» finales
    dots = dots and ".." in nq                      # ¿llevaba puntos suspensivos?
    fq, out = fold(q), []
    mark = re.search("actlva(r|te)wlndows", fq)
    for it in items if fq else ():
        nt = norm(it["text"])
        if not nt or (not mark and _MARK.search(fold(nt))):
            continue
        t, tdots = _tail(nt)
        # si se piden los puntos suspensivos, solo vale un texto que acabe en punto (el lector se suele comer alguno)
        if t == q and (tdots or not dots):
            hit = 0, 1.0 if nt == nq else 0.99, 0, len(nt)
        elif (tdots or not dots) and _same(q, t, 0):
            hit = 1, similar(q, t), 0, len(nt)
        else:
            hit = None if strict and len(fold(nt)) > len(fq) + 3 else _part(nt, q, fq, dots, False)
            if not hit and not strict and not dots and len(fq) >= 5:
                typos, score = _near(q, t, 0.84)
                if typos is not None and score >= 0.84:
                    hit = 3, score, 0, len(nt)
                elif len(fq) >= 8:
                    hit = _part(nt, q, fq, dots, True)
        if hit:
            a, b, size = hit[2], hit[3], len(nt)
            pos = _places(it["text"], nt) if (a, b) != (0, len(nt)) else None
            if pos:                                 # el sitio, sobre el texto tal como está escrito (con sus espacios)
                a, b, size = pos[a], pos[b - 1] + 1, max(len(it["text"]), 1)
            out.append((hit[0], hit[1], it, a / size, b / size))
    return out


_WILD = "\x00"                                     # el comodín: sobrevive a `norm` y a `fold` tal cual


def _accent(c):
    """¿Es una letra con tilde, diéresis, ñ, ç o el punto volado, que el lector general no conoce?"""
    return c == "·" or any(unicodedata.category(x) == "Mn" for x in unicodedata.normalize("NFKD", c))


def _wild_hits(items, query, strict):
    """Los aciertos de lo buscado con sus letras con tilde como comodín: el lector las cambia por su letra sin tilde,
    pero también por una cifra o un signo («cami6», «Espafia», «Polfticas»). En cada sitio donde el resto casa (sobre
    `fold`), se busca otra vez con la letra que se ha leído ahí, por el camino de siempre (`_hits`). Nada si apenas
    queda texto fijo (en «sí» o «més» un comodín casaría con cualquier cosa)."""
    marked = "".join(_WILD if _accent(c) else c for c in unicodedata.normalize("NFC", query))
    nm, fm = norm(marked), fold(marked)
    wild = fm.count(_WILD)
    if not wild or len(fm) - wild < max(3, 2 * wild):
        return []
    keep = [i for i, c in enumerate(nm) if c != " " and c not in _QUOTES]      # dónde cae en `nm` cada letra de `fm`
    pat = re.compile("(?=(" + "".join("." if c == _WILD else re.escape(c) for c in fm) + "))", re.S)
    out = []
    for it in items:
        ft, tried = fold(it["text"]), set()
        for m in pat.finditer(ft):
            form = list(nm)
            for k, c in enumerate(fm):
                if c == _WILD:
                    form[keep[k]] = ft[m.start() + k]
            form = "".join(form)
            if form not in tried:
                tried.add(form)
                out += _hits([it], form, strict)
    return out


def _inside(x, y, box):
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


def find_all(items, query, zone=None, prefer=None, strict=False):
    """Todos los sitios donde sale el texto, del mejor al peor: [{"x", "y", "left", "right", "top", "bottom", "h",
    "text", "score", "rank"}] (x, y = el centro; `score` de 0 a 1). `query` admite alternativas con «|»: gana la que
    tenga el acierto de mejor rango y, a igualdad, la primera. `zone`: solo los textos cuyo centro cae dentro.
    `prefer`: a igual rango, primero los de dentro de ese rectángulo. `rank`, de mejor a peor:
      0  el texto ES lo buscado (no cuentan los «:» ni los «...» finales, salvo que lo buscado lleve «...»)
      1  igual salvo lo que el lector confunde (gemelas, palabras pegadas, parejas de letras)
      2  lo buscado son palabras enteras de un texto más largo (el sitio se calcula por proporción de letras)
      3  casi igual: alguna letra suelta distinta        4  palabras enteras de un texto más largo que se parecen mucho
      5  lo CONTRARIO u OTRA cosa («No permitir» o «Deshabilitar» para «Permitir»/«Habilitar», «Confirmar contraseña»
         para «Contraseña»): va al final para poder explicarlo, nunca para pulsarlo (`find` no lo da).
    Con `strict` solo valen 0 y 1, y el 2 si al texto no le sobran más de 3 letras.
    `loose`: acierto FLOJO, una palabra corta suelta dentro de una frase de 4 palabras o más y no al principio (el «red»
    de «Acceso a la red por SSH» cuando se busca «Red»). Para mirar vale; para hacer clic no (ver steps_gui)."""
    if zone:
        items = [it for it in items if _inside(it["x"] + it["w"] / 2, it["y"] + it["h"] / 2, zone)]
    row = {id(it): n for n, line in enumerate(_lines(items)) for it in line}
    best = []
    for option in query.split("|"):
        hits = []
        word = _tail(norm(option))[0]
        short = bool(word) and " " not in word and len(fold(word)) <= 10
        found = [(max(rank, n), score, it, a, b, False)                    # también como lo deja el lector: «Sí» → «Sf»
                 for n, form in enumerate(dict.fromkeys((option, _seen(option))))
                 for rank, score, it, a, b in _hits(items, form, strict)]
        # con las letras con tilde como comodín: es «lo que el lector confunde» (rango 1 como poco), detrás de lo demás
        found += [(max(rank, 1), score, it, a, b, True) for rank, score, it, a, b in _wild_hits(items, option, strict)]
        for rank, score, it, a, b, wild in found:
            left, right = it["x"] + it["w"] * a, it["x"] + it["w"] * b
            loose = short and rank in (2, 4) and a > 0 and len(norm(it["text"]).split()) >= 4
            hits.append({"x": (left + right) / 2, "y": it["y"] + it["h"] / 2, "left": left, "right": right, "top": it["y"],
                         "bottom": it["y"] + it["h"], "h": it["h"], "text": it["text"], "score": score,
                         "rank": rank, "loose": loose, "_row": row[id(it)], "_wild": wild})
        # a igual rango: sin comodín antes que con él, los de `prefer`, el más parecido y el orden de lectura
        hits.sort(key=lambda h: (h["rank"], h["_wild"], not (prefer and _inside(h["x"], h["y"], prefer)), -round(h["score"], 2),
                                 h["_row"], h["left"]))
        if hits and (not best or hits[0]["rank"] < best[0]["rank"]):
            best = hits
    out = []
    for h in best:                                  # el mismo sitio leído dos veces (lecturas unidas) cuenta una vez
        box = {"x": h["left"], "y": h["top"], "w": h["right"] - h["left"], "h": h["h"]}
        if not any(_overlap(box, o) > 0.5 for o, _ in out):
            out.append((box, {k: v for k, v in h.items() if k not in ("_row", "_wild")}))
    return [h for _, h in out]


def find(items, query, nth=1, zone=None, prefer=None, strict=False):
    """El sitio del texto buscado (el `nth` por orden de calidad y de lectura), o None. Antes no encontrar que
    devolver otro: lo contrario de lo pedido (rango 5 de `find_all`) no vale."""
    hits = [h for h in find_all(items, query, zone, prefer, strict) if h["rank"] < 5]
    return hits[nth - 1] if 0 < nth <= len(hits) else None


def count(items, query, zone=None):
    """Entre cuántos sitios igual de buenos hay que elegir: los aciertos del mejor rango encontrado. Un «Ethernet»
    exacto y otro dentro de una frase cuentan 1; dos exactos, 2. Si no sale, 0."""
    hits = [h for h in find_all(items, query, zone) if h["rank"] < 5]
    return sum(h["rank"] == hits[0]["rank"] for h in hits)


# ---------------------------------------------------------------- valores con forma

_Q = r"[\dOolIi|Ss]{1,3}"
_H = r"[\dA-Fa-fOolI|Ss]{2}"
_SHAPES = {
    # pegados a su etiqueta («DNS8.8.8.8», «física08:00:…») también valen, pero entonces el primer número empieza por una cifra
    "ip": (re.compile(r"(?:(?<![\w.])" + _Q + r"|(?<![\d.])\d{1,3})(?:\s?\.\s?" + _Q + r"){3}(?!\.?\w)"),
           str.maketrans("OolIi|Ss", "00111155")),
    "mac": (re.compile(r"(?:(?<![\w:-])" + _H + r"|(?<![\d:-])\d[\dA-Fa-f])([:-])" + _H + r"(?:\1" + _H + r"){4}(?![\w:-])"),
            str.maketrans("OolI|Ss", "0011155")),
    "numero": (re.compile(r"(?<![\w.,])-?[\dOolI|]*\d(?:[\dOolI|.,]*[\dOolI|])?"), str.maketrans("OolI|", "00111")),
}


def values(text, kind):
    """Los datos de un tipo que hay en un texto, con las letras gemelas arregladas según la forma: «22.22.22.l00» es la
    IP 22.22.22.100 y «O8:00:27:AB:CD:EF» la MAC 08:00:27:AB:CD:EF. `kind`: "ip", "mac", "numero" o "paraula" (las
    palabras, sin los signos de alrededor). Nunca inventa: si después de arreglar no encaja en la forma, no lo da."""
    if kind == "paraula":
        return [w for w in (w.strip(".,;:!?¿¡()[]{}<>\"'«»=") for w in text.split()) if w]
    if kind not in _SHAPES:
        return []
    shape, fix = _SHAPES[kind]
    out = []
    for m in shape.finditer(text):
        raw = re.sub(r"\s", "", m.group())
        v = raw.translate(fix)
        twins = sum(a != b for a, b in zip(raw, v))
        if twins and twins >= sum(c.isdigit() for c in raw):
            continue                                # tantas letras gemelas como cifras de verdad: sería inventar
        if kind == "mac" or (kind == "ip" and all(int(n) <= 255 for n in v.split("."))) or \
                (kind == "numero" and re.fullmatch(r"-?\d+([.,]\d{3})*([.,]\d+)?", v)):
            out.append(v)
    return out
