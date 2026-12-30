"""El documento Word de la práctica.

    build(meta, entries, out_path, template=None)   escribe el .docx y devuelve su ruta
    template_ok(template)                           ¿se puede usar ese .docx como plantilla?
    highlight(png, boxes)                           la captura con recuadros rojos, como los que se ponen a mano
    crop(png, box, pad=8)                           la captura recortada a una zona

Sin plantilla sale un documento propio y sobrio: portada, índice, «Fitxa de l'activitat», el contenido, cabecera y
número de página. Con plantilla (un .docx del alumno, por ejemplo el de su centro) se conserva ese documento tal cual
(portada, cabecera, pie, estilos), se rellenan sus marcadores y se le añade el contenido:

    {{TITOL}} {{PRACTICA}} {{MODUL}} {{RA}} {{ALUMNE}} {{PROFESSOR}} {{CURS}} {{DATA}}    los datos de la práctica
    {{INDEX}}        la lista de títulos, uno por renglón (si no está, no se escribe)
    {{CONTINGUT}}    el contenido (si no está, va al final del documento)
"""
import datetime
import io
import itertools
import os
import re
import unicodedata
from pathlib import Path

import numpy as np

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH as ALIGN
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from PIL import Image, ImageDraw

FIELDS = ("titol", "practica", "modul", "ra", "alumne", "professor", "curs", "data")
MAX_W, MAX_H = 16.0, 20.0               # cm: lo más ancha y lo más alta que puede salir una imagen
PX_CM = 96 / 2.54                       # píxeles por centímetro de una captura a tamaño natural (96 por pulgada)
FONT, MONO = "Arial", "Courier New"     # están en Word, y LibreOffice las cambia por otras de las mismas medidas
BLUE, GREY = RGBColor(0x1F, 0x38, 0x64), RGBColor(0x66, 0x66, 0x66)
PALE = "F2F2F2"                         # gris muy claro: fondo de los bloques de código y de los rótulos de la ficha
RED = (220, 0, 0)
AIR = {"h": (14, 6), "p": (0, 6), "img": (3, 10), "code": (0, 6), "note": (0, 6)}     # puntos antes y después de cada cosa
MARK = re.compile(r"\{\{\s*(\w+)\s*\}\}")
STUFF = ".//w:br[@w:type] | .//w:drawing | .//w:pict | .//w:object"     # lo que ocupa sitio en un párrafo sin ser texto
BAD = re.compile(r"[\x00-\x08\x0b-\x1f\ud800-\udfff\ufffe\uffff]")     # lo que un .docx no admite (y el retorno de carro)
CARD = "Fitxa de l'activitat"
# los rótulos fijos del documento propio, por idioma (el catalán es el de siempre; `CARD` es el suyo para las pruebas)
LABELS = {
    "ca": {"index": "Índex", "card": CARD, "rows": ("Curs", "Mòdul", "RA", "Activitat", "Alumne", "Professor", "Data"),
           "teacher": "Professor: ", "page": "Pàgina ", "title": "Pràctica", "lang": "ca-ES"},
    "es": {"index": "Índice", "card": "Ficha de la actividad",
           "rows": ("Curso", "Módulo", "RA", "Actividad", "Alumno", "Profesor", "Fecha"),
           "teacher": "Profesor: ", "page": "Página ", "title": "Práctica", "lang": "es-ES"},
    "en": {"index": "Contents", "card": "Activity sheet",
           "rows": ("Course", "Module", "RA", "Activity", "Student", "Teacher", "Date"),
           "teacher": "Teacher: ", "page": "Page ", "title": "Practice", "lang": "en-GB"},
}


# (desatasco) el aviso en gris de un paso que no se ha podido hacer, en su sitio del documento: el rótulo, en el idioma
# del documento; el porqué, tal como lo dice la app
UNDONE = {"ca": "Pas {n} sense fer", "es": "Paso {n} sin hacer", "en": "Step {n} not done"}


def undone_text(lang, n, why=""):
    """«Paso 12 sin hacer: la terminal no se abre.» en el idioma del documento ("ca" si no se sabe)."""
    head = UNDONE.get(lang if lang in UNDONE else "ca").format(n=n)
    why = str(why or "").strip().rstrip(".")
    return f"{head}: {why}." if why else f"{head}."


# (desatasco) el aviso en gris de un paso que ha salido por otro camino (lo escribió la IA, no la práctica tal cual)
OTHER_WAY = {"ca": "Pas {n} fet per un altre camí: no tal com ho diu el guió, sinó d'una altra manera que ha proposat la IA.",
             "es": "Paso {n} hecho por otro camino: no tal como lo dice el guion, sino de otra manera que ha propuesto la IA.",
             "en": "Step {n} done another way: not exactly as the script says, but in another way the AI suggested."}


def other_way_text(lang, n):
    """«Paso 12 hecho por otro camino…» en el idioma del documento ("ca" si no se sabe)."""
    return OTHER_WAY.get(lang if lang in OTHER_WAY else "ca").format(n=n)


def build(meta, entries, out_path, template=None):
    """Escribe el documento y devuelve la ruta donde ha quedado.

    `meta`: titol, practica, modul, ra, alumne, professor, curs y data (texto ya formateado); puede faltar cualquiera.
    `meta["idioma"]`: "ca" (el de siempre), "es" o "en": el idioma de los rótulos fijos del documento propio.
    `entries`: (i, "h", nivel, texto) · (i, "p", texto) · (i, "img", ruta) · (i, "code", texto) · (i, "note", texto).
    `template`: un .docx del alumno; si no se puede abrir, sale el documento propio (ver `template_ok`)."""
    lang = meta.get("idioma")
    lang = lang if isinstance(lang, str) and lang in LABELS else "ca"        # otra cosa, vacío o sin la clave: catalán
    meta = {k: _clean(meta.get(k)).strip() for k in FIELDS}
    d = _open(template) if template else None
    if d is None:
        d = _own(meta, entries, LABELS[lang])
    else:
        _fill(d, meta, entries)
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        _save(d, path)
    except OSError:       # el documento anterior está abierto en otro programa
        path = path.with_name(path.stem + datetime.datetime.now().strftime("-%H%M%S") + path.suffix)
        _save(d, path)
    return str(path)


def _save(d, path):
    """Escribe el .docx en un temporal de la misma carpeta y luego lo pone en su sitio: si algo lo corta a medias (se
    cierra la aplicación, se apaga el PC), no queda un Word roto que no abre (nota de C, reparación 2)."""
    tmp = path.with_name(f".{path.stem}.{os.getpid()}.tmp{path.suffix}")
    try:
        d.save(str(tmp))
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def template_ok(template):
    """¿Sirve ese .docx como plantilla? Si no, `build` hace el documento propio: quien llama puede avisar al alumno."""
    return _open(template) is not None


def highlight(png, boxes):
    """La captura con un recuadro rojo alrededor de cada `box`. Con sitio, el trazo es de 3 px y queda separado 4 px de
    lo que rodea; donde no lo hay (los renglones apretados de una terminal, un texto pegado a otro) cada lado se arrima
    hasta el hueco limpio más amplio, para NO tachar las letras de al lado. Pegado al borde de la imagen si no cabe."""
    im = Image.open(io.BytesIO(png)).convert("RGB")
    px = np.asarray(im).astype(np.int16)
    draw = ImageDraw.Draw(im)
    for x0, y0, x1, y1 in boxes:
        x0, y0, x1, y1 = int(round(x0)), int(round(y0)), int(round(x1)), int(round(y1))
        pads = {side: _air(px, (x0, y0, x1, y1), side) for side in ("left", "top", "right", "bottom")}
        frame = (max(x0 - pads["left"], 0), max(y0 - pads["top"], 0),
                 min(x1 + pads["right"], im.width - 1), min(y1 + pads["bottom"], im.height - 1))
        if frame[0] <= frame[2] and frame[1] <= frame[3]:       # una caja que cae fuera de la imagen no se dibuja
            draw.rectangle(frame, outline=RED, width=_stroke(min(pads.values())))
    return _png(im)


def _stroke(pad):
    """El grosor del trazo: 3 px con sitio, 2 px cuando el marco va arrimado."""
    return 3 if pad >= 2 else 2


def _air(px, box, side, most=7):
    """Los píxeles de aire (de `most` a 0) que puede llevar el marco por ese lado sin que su trazo cruce letras ni
    bordes: el mayor margen cuya franja es lisa. Si ninguna lo es, 0 (el marco va justo en el borde de la caja)."""
    x0, y0, x1, y1 = box
    for pad in range(most, -1, -1):
        w = _stroke(pad)
        if side == "top":
            strip, axis = px[max(y0 - pad, 0):max(y0 - pad + w, 0), max(x0, 0):max(x1, 0)], 1
        elif side == "bottom":
            strip, axis = px[max(y1 + pad - w + 1, 0):max(y1 + pad + 1, 0), max(x0, 0):max(x1, 0)], 1
        elif side == "left":
            strip, axis = px[max(y0, 0):max(y1, 0), max(x0 - pad, 0):max(x0 - pad + w, 0)], 0
        else:
            strip, axis = px[max(y0, 0):max(y1, 0), max(x1 + pad - w + 1, 0):max(x1 + pad + 1, 0)], 0
        if strip.shape[0] == 0 or strip.shape[1] == 0 or strip.shape[axis] < 2:
            return pad                              # fuera de la imagen (o nada que mirar): no hay nada que tachar
        if not (np.abs(np.diff(strip, axis=axis)).sum(axis=-1) > 48).any():
            return pad
    return 0


def crop(png, box, pad=8):
    """La captura recortada a `box` con `pad` píxeles de margen, sin salirse de la imagen. Si la zona cae fuera de la
    imagen o está vacía, devuelve la captura como estaba."""
    im = Image.open(io.BytesIO(png))
    x0, y0, x1, y1 = box
    area = (max(x0 - pad, 0), max(y0 - pad, 0), min(x1 + pad, im.width), min(y1 + pad, im.height))
    return _png(im.crop(area)) if area[0] < area[2] and area[1] < area[3] else png


TTY_CELL = (8, 16)                      # la celda (ancho, alto) de una consola de texto de Linux
TTY_MIN = (80, 4)                       # lo menos que se enseña de ella: columnas y renglones
TTY_AIR = 12                            # píxeles de fondo alrededor de lo escrito
_KLOG = re.compile(r"^\[\s*\d+\.\d{3,}\]\s")             # un aviso del núcleo: «[ 3724.459649] rcu: …»
_KLOG_GLUED = re.compile(r"[$#>]\s*\[\s*\d+\.\d{3,}\]\s")   # …pegado al indicador, que estaba esperando una orden


def console_rows(lines):
    """Cuántos renglones de una consola de texto hay que enseñar: hasta el último escrito, sin los avisos del núcleo que
    el sistema ha soltado por su cuenta encima del indicador mientras esperaba una orden (no son de la práctica). Un
    «dmesg» pedido a propósito sí se enseña: sus renglones van detrás de la orden, no pegados a un indicador vacío."""
    last = max((i for i, t in enumerate(lines) if t.strip()), default=-1)
    k = last
    while k >= 0 and (not lines[k].strip() or _KLOG.match(lines[k].strip())):
        k -= 1
    if k > 0 and _KLOG_GLUED.search(lines[k]):
        return k
    return last + 1


# el indicador de una consola («alumne@servidor:~$ », «root@servidor:/etc# »): lo que le sigue lo ha tecleado alguien
_TTY_PROMPT = re.compile(r"^\s*(?:\([\w.-]+\)\s*)?[\w.-]+@[\w.-]+:[^$#]*[$#](?:\s|$)")


def console_find(lines, wanted, rows=None):
    """Dónde está, en una consola de texto, el dato que comprobó un `ha_de_sortir` (`wanted`, con sus alternativas
    «A|B» y sus «.*»): (x0, y0, x1, y1) en píxeles, o None. Se busca en lo que CONTESTA la máquina (no en las órdenes
    tecleadas, que también lo llevan) y de abajo arriba: lo último que ha salido es lo que se acaba de comprobar. Un
    dato muy corto («30», «L») se recuadra con su renglón entero: suelto no dice nada. `rows`: solo los primeros."""
    n = len(lines) if rows is None else min(rows, len(lines))
    cw, ch = TTY_CELL
    for alt in (a.strip() for a in (wanted or "").split("|")):
        parts = [p for p in re.split(r"\.\*", alt) if p.strip()]
        if not parts:
            continue
        body = ".*?".join(r"\s+".join(re.escape(w) for w in p.split()) for p in parts)
        for pat, flags in ((rf"(?<!\w){body}(?!\w)", 0), (rf"(?<!\w){body}(?!\w)", re.I), (body, 0), (body, re.I)):
            for r in range(n - 1, -1, -1):       # mejor como palabra entera («UP» no es «LOWER_UP») y con sus mayúsculas
                line = lines[r]
                if not line.strip() or _TTY_PROMPT.match(line):
                    continue
                m = re.search(pat, line, flags)
                if m:
                    a, b = m.span()
                    if b - a < 6:
                        a, b = len(line) - len(line.lstrip()), len(line.rstrip())
                    return a * cw, r * ch, b * cw, (r + 1) * ch
    return None


def tidy_console(png, lines, boxes=()):
    """La captura de una consola de texto sin ventanas (un servidor), lista para el documento: recortada a lo escrito
    —con un mínimo de 80 columnas y 4 renglones y un poco de fondo alrededor— en vez de la pantalla entera, que sale
    casi toda en negro y con la letra muy pequeña. `lines` son sus renglones (`glyphs.console_text`) y `boxes`, los
    recuadros rojos que lleva (en píxeles de la pantalla entera). Si lo escrito ya llena la pantalla, no se recorta."""
    n = console_rows(lines)
    if n <= 0:
        return highlight(png, boxes) if boxes else png
    im = Image.open(io.BytesIO(png)).convert("RGB")
    cw, ch = TTY_CELL
    cut = n < max((i for i, t in enumerate(lines) if t.strip()), default=-1) + 1      # se han quitado avisos del final
    cols = max(len(t.rstrip()) for t in lines[:n])
    # una celda de más a la derecha y media abajo: el cursor y el recuadro rojo de «ressalta» caben enteros
    w, h = (max(cols, TTY_MIN[0]) + 1) * cw, max(n, TTY_MIN[1]) * ch + ch // 2
    if w + TTY_AIR >= im.width and h + TTY_AIR >= im.height:
        return highlight(png, boxes) if boxes else png
    w, h = min(w, im.width), min(h, im.height)
    back = im.getpixel((im.width - 1, im.height - 1)) if n * ch < im.height else (0, 0, 0)
    part = im.crop((0, 0, w, h))
    if cut:
        ImageDraw.Draw(part).rectangle((0, n * ch, w, h), fill=back)
    out = Image.new("RGB", (w + TTY_AIR + cw // 2, h + TTY_AIR + cw // 2), back)
    out.paste(part, (TTY_AIR, TTY_AIR))
    inside = [tuple(v + TTY_AIR for v in b) for b in boxes if b[1] < n * ch and b[0] < w]      # (los de lo quitado, no)
    return highlight(_png(out), inside) if inside else _png(out)


def _png(im):
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def _clean(text):
    return BAD.sub("", str(text or ""))


def _open(template):
    try:
        return Document(str(template))
    except Exception:       # no existe, no es un .docx o está roto: python-docx da un error distinto en cada caso
        return None


def _level(n):
    return max(1, min(int(n), 4))       # de «Heading 1» a «Heading 4»; más adentro ya no se distingue


def _heads(entries):
    """Los títulos del contenido: [(nivel, texto)]."""
    return [(_level(e[2]), _clean(e[3])) for e in entries if e[1] == "h"]


# ---------------------------------------------------------------- el documento propio

def _own(meta, entries, lab):
    d = Document()
    _styles(d, lab["lang"])
    section = d.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.left_margin = section.right_margin = section.top_margin = section.bottom_margin = Cm(2.5)
    activity = meta["titol"] or meta["practica"]
    title = activity or lab["title"]
    props = d.core_properties
    props.title, props.author, props.comments = title[:255], meta["alumne"][:255], ""       # no admiten más de 255 letras
    props.created = props.modified = datetime.datetime.now(datetime.timezone.utc)
    _cover(d, title, meta, lab["teacher"])
    rows = [row for row in zip(lab["rows"], (meta["curs"], meta["modul"], meta["ra"], activity, meta["alumne"],
                                             meta["professor"], meta["data"])) if row[1]]
    heads = _heads(entries)
    front = []          # los párrafos con los que empiezan el índice y la ficha
    if heads:
        front.append(_line(d, lab["index"], 16, True, BLUE, align=None))
        _index(d, ([(1, lab["card"])] if rows else []) + heads)
    if rows:
        front.append(_card(d, rows, lab["card"]))
    body = _content(d, entries)
    for p in front[:1] + body[:1]:      # tres páginas: la portada, el índice con la ficha y el contenido
        p.paragraph_format.page_break_before = True
    _edges(d, " · ".join(x for x in (meta["modul"], meta["practica"]) if x) or meta["titol"], lab["page"])
    return d


def _styles(d, lang="ca-ES"):
    """Letra, tamaños y colores del documento propio, y el idioma del documento (para el corrector de Word; catalán si no se dice)."""
    styles = d.styles
    styles["Normal"].font.name, styles["Normal"].font.size = FONT, Pt(11)
    styles["Normal"].paragraph_format.space_after = Pt(8)
    for level, size in enumerate((16, 13, 12, 11), 1):
        style = styles[f"Heading {level}"]
        style.element.rPr.remove(style.element.rPr.rFonts)      # sin letra propia: la misma que el texto
        style.font.size, style.font.color.rgb, style.font.italic = Pt(size), BLUE, False
        style.paragraph_format.space_before, style.paragraph_format.space_after = Pt(20 if level == 1 else 12), Pt(6)
    for name in ("Header", "Footer"):
        styles[name].font.size, styles[name].font.color.rgb = Pt(9), GREY
    styles.element.find(f"{qn('w:docDefaults')}/{qn('w:rPrDefault')}/{qn('w:rPr')}/{qn('w:lang')}").set(qn("w:val"), lang)


def _line(d, text, size, bold=False, color=None, before=None, align=ALIGN.CENTER):
    """Un renglón con formato propio (portada, rótulo del índice)."""
    p = d.add_paragraph()
    p.alignment, p.paragraph_format.space_before = align, before
    run = p.add_run(text)
    run.font.size, run.bold = Pt(size), bold
    if color:
        run.font.color.rgb = color
    return p


def _cover(d, title, meta, teacher="Professor: "):
    """Portada: arriba el título, la práctica y el módulo; más abajo el alumno, el profesor y la fecha."""
    top = [(title, 28, True, BLUE), (meta["practica"] if meta["titol"] else "", 15, False, GREY),
           (" · ".join(x for x in (meta["modul"], meta["ra"]) if x), 13, False, GREY)]
    bottom = [(meta["alumne"], 16, True, None), (meta["professor"] and teacher + meta["professor"], 12, False, None),
              (meta["data"], 12, False, GREY)]
    for gap, group in ((Cm(7), top), (Cm(5), bottom)):
        for text, size, bold, color in group:
            if text:
                _line(d, text, size, bold, color, before=gap)
                gap = None      # el hueco solo va delante del primer renglón de cada grupo


def _index(d, heads):
    """El índice, escrito a mano con los títulos y sin números de página: así se ve bien en cualquier programa.
    Devuelve sus párrafos."""
    made = []
    for level, text in heads:
        p = d.add_paragraph(text)
        p.paragraph_format.left_indent, p.paragraph_format.space_after = Cm(0.7 * (level - 1)), Pt(3)
        made.append(p)
    return made


def _card(d, rows, card=CARD):
    """La tabla «Fitxa de l'activitat», con una fila por cada dato que se sabe. Devuelve el párrafo de su título."""
    title = d.add_paragraph(card, "Heading 1")
    table = d.add_table(rows=0, cols=2, style="Table Grid")
    table.columns[0].width, table.columns[1].width = Cm(4.5), Cm(11.5)      # LibreOffice mira el ancho de la columna
    for label, value in rows:
        left, right = table.add_row().cells
        left.text, right.text = label, value
        left.width, right.width = Cm(4.5), Cm(11.5)                         # y Word, el de cada celda
        left.paragraphs[0].runs[0].bold = True
        _shade(left._tc.get_or_add_tcPr(), "w:noWrap", "w:tcMar", "w:vAlign")
        for cell in (left, right):
            cell.paragraphs[0].paragraph_format.space_before = cell.paragraphs[0].paragraph_format.space_after = Pt(3)
    return title


def _edges(d, text, page="Pàgina "):
    """Cabecera (módulo · práctica) y pie con el número de página. La portada va sin ninguno de los dos."""
    section = d.sections[0]
    section.different_first_page_header_footer = True
    head = section.header.paragraphs[0]
    head.text, head.alignment = text, ALIGN.RIGHT
    foot = section.footer.paragraphs[0]
    foot.alignment = ALIGN.CENTER
    foot.add_run(page)
    field = OxmlElement("w:fldSimple")      # el campo PAGE: Word y LibreOffice ponen ahí el número de cada página
    field.set(qn("w:instr"), "PAGE")
    field.append(foot.add_run("1")._r)
    foot._p.append(field)


def _shade(props, *after):
    """Fondo gris claro para un párrafo o una celda (python-docx no lo trae). `after`: las propiedades que Word exige
    que vayan detrás del fondo, por si ya están puestas."""
    shade = OxmlElement("w:shd")
    for key, value in (("val", "clear"), ("color", "auto"), ("fill", PALE)):
        shade.set(qn("w:" + key), value)
    props.insert_element_before(shade, *after)


# ---------------------------------------------------------------- la plantilla del alumno

def _fill(d, meta, entries):
    """Rellena los marcadores de la plantilla (cuerpo, tablas, cabeceras y pies) y le pone el índice y el contenido."""
    values = {k.upper(): v for k, v in meta.items()} | {"INDEX": "", "CONTINGUT": ""}
    spots = _marks(d.element.body, values)
    for rel in d.part.rels.values():
        if rel.reltype in (RT.HEADER, RT.FOOTER):
            _marks(rel.target_part.element, values)
    # Las plantillas hechas con Google Docs no dejan aire entre párrafos (lo llevan puesto a mano en cada uno): si ni
    # el documento ni su estilo normal lo traen, se le pone al contenido para que no salga todo pegado.
    after = (d.styles.element.xpath("w:style[@w:type='paragraph'][@w:default='1']/w:pPr/w:spacing/@w:after")
             or d.styles.element.xpath("w:docDefaults/w:pPrDefault/w:pPr/w:spacing/@w:after"))       # manda el estilo
    air = not (after and after[0].strip("0"))
    if "INDEX" in spots:
        _place(_index(d, _heads(entries)), *spots["INDEX"])
    spot = spots.get("CONTINGUT")
    body = _content(d, entries, air, spot and spot[0])      # se añade al final; sin {{CONTINGUT}}, ahí se queda
    if spot:
        _place(body, *spot)


def _marks(root, values):
    """Cambia cada {{NOMBRE}} que cuelga de `root` por su valor. Devuelve {nombre: (párrafo, delante)} del primer sitio
    donde estaba cada uno; `delante` dice si en ese párrafo hay algo antes del marcador (un rótulo, un salto de página).

    Word casi nunca guarda un marcador de una pieza: lo parte en trozos («{{TI», «TOL», «}}») al corregir o al cambiar el
    formato. Por eso se busca en el texto del párrafo entero y el cambio se reparte: el valor va al trozo donde empieza
    el marcador (y hereda su formato) y de los demás trozos se quita lo que era del marcador."""
    spots = {}
    for p in root.iter(qn("w:p")):
        pieces = [t for t in p.iter(qn("w:t")) if next(t.iterancestors(qn("w:p"))) is p]     # no los de un cuadro de texto
        whole = "".join(t.text or "" for t in pieces)
        for m in reversed(list(MARK.finditer(whole))):                                       # del final al principio
            name = unicodedata.normalize("NFD", m.group(1)).encode("ascii", "ignore").decode().upper()    # {{Títol}} = {{TITOL}}
            if name not in values:
                continue
            pos, new, first = 0, values[name], None
            for t in pieces:
                text = t.text or ""
                lo, hi = max(m.start() - pos, 0), min(m.end() - pos, len(text))
                pos += len(text)
                if lo < hi:
                    first = t if first is None else first
                    t.text, new = text[:lo] + new + text[hi:], ""
                    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            if name not in spots or spots[name][0] is p:        # el primero del documento, y dentro del párrafo también
                stuff = p.xpath(STUFF)
                before = itertools.takewhile(lambda e: e is not first, p.iter())
                spots[name] = p, bool(whole[:m.start()].strip()) or any(e in stuff for e in before)
    return spots


def _place(made, spot, lead):
    """Lleva unos párrafos recién añadidos al sitio de su marcador: detrás del párrafo del marcador si en él hay algo
    delante (`lead`) y, si no, delante. Ese párrafo se quita si se ha quedado vacío; si mandaba empezar en página nueva,
    eso pasa a lo que se ha puesto."""
    for p in reversed(made) if lead else made:
        (spot.addnext if lead else spot.addprevious)(p._p)
    if made and not "".join(spot.itertext()).strip() and not spot.xpath(STUFF + " | .//w:sectPr"):
        if spot.pPr is not None and spot.pPr.pageBreakBefore_val:
            made[0].paragraph_format.page_break_before = True
        spot.getparent().remove(spot)


# ---------------------------------------------------------------- el contenido (igual en el propio y en la plantilla)

def _content(d, entries, air=False, spot=None):
    """Añade al final del documento los títulos, textos, imágenes, bloques de código y avisos. Devuelve sus párrafos.
    `air`: poner a mano el espacio entre párrafos (para las plantillas que no lo traen).
    `spot`: el párrafo de la plantilla a cuyo sitio se llevará luego el contenido."""
    room = _room(d, spot)
    made = []
    for n, (_, kind, *rest) in enumerate(entries):
        if kind not in AIR:         # una clase de entrada que no se conoce
            continue
        p = d.add_paragraph()
        made.append(p)
        text = _clean(rest[-1])
        if air:
            p.paragraph_format.space_before, p.paragraph_format.space_after = (Pt(v) for v in AIR[kind])
        if kind == "h":
            style = next((f"Heading {k}" for k in range(_level(rest[0]), 0, -1) if f"Heading {k}" in d.styles), None)
            p.style, p.paragraph_format.keep_with_next = style, True       # un título nunca se queda solo a pie de página
            p.add_run(text).bold = None if style else True      # plantilla sin estilos de título: al menos, negrita
            if style:       # también en el estilo: con algunas plantillas, LibreOffice no mira lo que dice el párrafo
                d.styles[style].paragraph_format.keep_with_next = True
        elif kind == "p":
            p.add_run(text)
            if n + 1 < len(entries) and entries[n + 1][1] == "img":
                p.paragraph_format.keep_with_next = True            # el texto, en la misma página que su captura
        elif kind == "img":
            _picture(p, rest[0], room)
        elif kind == "code":
            run = p.add_run(text.strip("\n"))
            run.font.name, run.font.size = MONO, Pt(9)
            p.alignment, p.paragraph_format.line_spacing = ALIGN.LEFT, 1.0
            _shade(p._p.get_or_add_pPr(), "w:tabs", "w:spacing", "w:ind", "w:jc", "w:rPr", "w:sectPr")
        else:
            _grey(p.add_run(text))
    return made


def _room(d, spot):
    """Ancho útil, en cm, de la página donde irá el contenido: la de la sección del párrafo `spot` o, sin él, la última.
    Nunca más de 16; una plantilla sin medidas de página, o con márgenes que no dejan sitio, cuenta como 16."""
    if spot is not None:
        found = spot.xpath("(descendant::w:sectPr | following::w:sectPr)[1]")
    else:
        found = d.element.xpath("(.//w:sectPr)[last()]")
    try:
        room = (found[0].page_width - found[0].left_margin - found[0].right_margin) / Cm(1)
    except (IndexError, TypeError):
        return MAX_W
    return room if 0 < room < MAX_W else MAX_W


def _picture(p, path, room):
    """La imagen centrada y sin deformar: a tamaño natural, sin pasar del ancho útil ni de 20 cm de alto."""
    p.alignment, run = ALIGN.CENTER, p.add_run()
    try:
        with Image.open(path) as im:
            w, h = im.width / PX_CM, im.height / PX_CM
            k = min(1, room / w, MAX_H / h)
            try:
                run.add_picture(str(path), Cm(w * k), Cm(h * k))
            except Exception:       # un formato que un .docx no admite (WEBP…): se guarda como PNG
                run.add_picture(io.BytesIO(_png(im.convert("RGBA"))), Cm(w * k), Cm(h * k))
    except Exception:       # no está, no es una imagen o está a medias: cada caso da un error distinto
        run.text = f"[Falta la imatge {Path(str(path)).name}]"
        _grey(run)


def _grey(run):
    run.italic, run.font.color.rgb = True, GREY
