"""pc_docs: los DOCUMENTOS del ordenador del alumno (capacidad B): leerlos, crearlos, convertirlos y juntar o partir PDF.

Se apoya en `pc_base` para todo lo delicado (rutas, permisos, escritura segura, diario con «Deshacer», la única puerta
a los programas, lo que va al modelo) y en los lectores que ya tiene `conversaciones.py` para Word y OpenDocument.

QUÉ HACE DE VERDAD (todo con la biblioteca estándar, python-docx y lo que haya instalado):
  - LEER: txt, md, csv, json, log, docx, odt, pdf (con `pdftotext`, si está), xlsx, ods, pptx y odp. El texto va al
    modelo por trozos (como mucho 1.200 letras por observación; 700 con la IA integrada), marcado como DATO, con la nota
    «SIGUE: leer a3 desde=…» para el trozo siguiente.
  - CREAR, desde un Markdown sencillo (títulos `#`, párrafos, listas `-` y `1.`, tablas `| a | b |`, código con ```,
    negrita `**`, cursiva `*`, `---` para saltar de página o de diapositiva): docx (python-docx), odt (escrito a mano),
    md, txt, csv, xlsx sencillo (escrito a mano), PDF sencillo (escritor propio: Helvetica, castellano, catalán y €) y
    PRESENTACIÓN en PDF «de diapositivas» (una página apaisada por diapositiva). Un .pptx o .odp a mano NO: no se ha
    podido abrir en PowerPoint ni en LibreOffice para comprobarlo, así que no se promete (se ofrece el PDF de diapositivas).
  - CONVERTIR: por la vía propia (se lee la estructura y se vuelve a escribir: solo texto, títulos, listas y tablas,
    sin imágenes ni diseño) o, solo si se pide «con formato» y como último recurso, con LibreOffice si está instalado y
    el alumno deja usarlo (perfil propio, sin ventanas, en una carpeta de trabajo propia).
  - JUNTAR, SACAR PÁGINAS y SEPARAR PDF con `pdfunite` y `pdfseparate` (poppler), si están.
  - Después de crear o convertir, se RELEE lo escrito desde el disco: solo es «hecho» si se lee bien.

Los programas de fuera (pdftotext, pdfinfo, pdfunite, pdfseparate, LibreOffice) NUNCA ven las carpetas del alumno:
trabajan sobre una copia en una carpeta de trabajo propia, que se borra al acabar, y lo que sale se escribe en su sitio
con `pc_base.escribir_archivo` (sin pisar, sin enlaces, con copia y diario).

Forma común (ENC-PCTODO): OPS · validar(op, args, ctx) · describir(op, args, idioma) · hacer(op, args, ctx).
Para la oleada 2 (resumir con el papel redactor, o `pc_archivos.leer`): `texto_de(entrada, ctx, pagina=1, tope=…)`
devuelve el texto entero ya marcado como dato.
"""
import csv
import io
import os
import re
import secrets
import shutil
import stat
import threading
import time
import unicodedata
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
import zlib
from datetime import datetime, timedelta
from xml.sax.saxutils import escape as _escape

import conversaciones as CV
import pc_base as B

# ================================================================ 1. TOPES

TOPE_ARCHIVO = 50 * 1024 * 1024        # un documento que se abre para leer o convertir
TOPE_PLANO = 5 * 1024 * 1024           # un archivo de texto
TOPE_PDF = 100 * 1024 * 1024           # un PDF para juntar o partir
TOPE_JUNTOS = 200 * 1024 * 1024        # lo que suman los PDF que se juntan
TOPE_SALIDA = 200 * 1024 * 1024        # lo que sale de un programa de fuera
TOPE_LECTURA = CV.TOPE_LECTURA         # letras que se juntan como mucho al leer (las mismas que el adjunto)
TOPE_CONTENIDO = 100_000               # letras del Markdown que manda el modelo para crear
MAX_XML = CV.MAX_XML                   # una parte XML de dentro de un documento
MAX_ENTRADAS_ZIP = 5000
MAX_TOTAL_ZIP = 400 * 1024 * 1024      # lo que dicen sumar, descomprimidas, todas las partes
MAX_RELACION = 200                     # compresión sospechosa (bomba) en una parte de más de 1 MB
MAX_FILAS = 2000                       # filas por hoja al leer
MAX_FILAS_CREAR = 5000
MAX_COLUMNAS = 50
MAX_HOJAS = 20
MAX_DIAPOSITIVAS = 300
MAX_PAGINAS_PDF = 500                  # páginas que escribe el escritor propio
PAGINAS_POR_LECTURA = 40               # páginas de PDF por lectura (como el adjunto)
MAX_PDF_JUNTAR = 20
MAX_PAGINAS_PARTIR = 300
SEGUNDOS_PDF = 30
SEGUNDOS_LIBREOFFICE = 150

# ================================================================ 2. TEXTOS (castellano, catalán, inglés)

TEXTOS = {
    "op_desconocida": ("No sé hacer «{op}» con documentos.", "No sé fer «{op}» amb documents.",
                       "I can't do «{op}» with documents."),
    "leido": ("He leído «{vista}» ({que}).", "He llegit «{vista}» ({que}).", "I read «{vista}» ({que})."),
    "vacio": ("«{vista}» no tiene texto que leer.", "«{vista}» no té text per llegir.", "«{vista}» has no text to read."),
    "escaneado": ("«{vista}» parece escaneado (son imágenes): no tiene texto que pueda leer.",
                  "«{vista}» sembla escanejat (són imatges): no té text que pugui llegir.",
                  "«{vista}» looks scanned (it is images): it has no text I can read."),
    "tipo_no": ("Ese tipo de archivo no lo leo. Leo: txt, md, csv, docx, odt, pdf, xlsx, ods, pptx y odp.",
                "Aquest tipus de fitxer no el llegeixo. Llegeixo: txt, md, csv, docx, odt, pdf, xlsx, ods, pptx i odp.",
                "I can't read that type of file. I read: txt, md, csv, docx, odt, pdf, xlsx, ods, pptx and odp."),
    "antiguo": ("«{vista}» es de un formato antiguo de Office: solo lo puedo pasar a uno nuevo con LibreOffice.",
                "«{vista}» és d'un format antic d'Office: només el puc passar a un de nou amb LibreOffice.",
                "«{vista}» is an old Office format: I can only turn it into a new one with LibreOffice."),
    "imagen": ("«{vista}» es una imagen: aquí no leo imágenes.", "«{vista}» és una imatge: aquí no llegeixo imatges.",
               "«{vista}» is a picture: I don't read pictures here."),
    "grande": ("«{vista}» es demasiado grande para abrirlo aquí ({mb} MB).",
               "«{vista}» és massa gran per obrir-lo aquí ({mb} MB).", "«{vista}» is too big to open here ({mb} MB)."),
    "danado": ("«{vista}» no se puede leer: está dañado o no es lo que dice su nombre.",
               "«{vista}» no es pot llegir: està malmès o no és el que diu el seu nom.",
               "«{vista}» can't be read: it is damaged or not what its name says."),
    "bomba": ("«{vista}» está hecho para colapsar el ordenador al abrirlo (una «bomba»): no lo abro.",
              "«{vista}» està fet per col·lapsar l'ordinador en obrir-lo (una «bomba»): no l'obro.",
              "«{vista}» is built to choke the computer when opened (a «bomb»): I won't open it."),
    "protegido": ("«{vista}» está protegido con contraseña: eso es cosa tuya, no lo abro.",
                  "«{vista}» està protegit amb contrasenya: això és cosa teva, no l'obro.",
                  "«{vista}» is password-protected: that is up to you, I won't open it."),
    "sin_pdftotext": ("No puedo leer PDF en este ordenador: falta pdftotext (paquete poppler-utils).",
                      "No puc llegir PDF en aquest ordinador: falta pdftotext (paquet poppler-utils).",
                      "I can't read PDFs on this computer: pdftotext is missing (poppler-utils package)."),
    "sin_poppler": ("No puedo {que} PDF en este ordenador: falta {prog} (paquete poppler-utils).",
                    "No puc {que} PDF en aquest ordinador: falta {prog} (paquet poppler-utils).",
                    "I can't {que} PDFs on this computer: {prog} is missing (poppler-utils package)."),
    "lento": ("El programa ha tardado demasiado y lo he parado.", "El programa ha trigat massa i l'he aturat.",
              "The program took too long and I stopped it."),
    "programa_fallo": ("El programa de fuera no lo ha conseguido.", "El programa de fora no ho ha aconseguit.",
                       "The outside program didn't manage it."),
    "no_pdf": ("«{vista}» no es un PDF.", "«{vista}» no és un PDF.", "«{vista}» is not a PDF."),
    "paginas_fuera": ("El PDF «{vista}» tiene {n} páginas: esas no están.", "El PDF «{vista}» té {n} pàgines: aquestes no hi són.",
                      "The PDF «{vista}» has {n} pages: those aren't there."),
    "muchas_paginas": ("Son demasiadas páginas de golpe (como mucho {n}).", "Són massa pàgines de cop (com a molt {n}).",
                       "Too many pages at once (at most {n})."),
    "ya_formato": ("«{vista}» ya está en ese formato.", "«{vista}» ja és en aquest format.", "«{vista}» is already in that format."),
    "par_no": ("De {de} a {a} no lo sé convertir aquí.", "De {de} a {a} no ho sé convertir aquí.",
               "I can't convert from {de} to {a} here."),
    "sin_libreoffice": ("Para eso hace falta LibreOffice, y no está instalado en este ordenador.",
                        "Per això cal LibreOffice, i no està instal·lat en aquest ordinador.",
                        "That needs LibreOffice, and it isn't installed on this computer."),
    "lo_carpeta": ("LibreOffice (de la tienda snap) solo ve carpetas visibles de tu carpeta personal, y la de prácticas no lo es.",
                   "LibreOffice (de la botiga snap) només veu carpetes visibles de la teva carpeta personal, i la de pràctiques no ho és.",
                   "LibreOffice (snap) only sees visible folders in your home, and the practicals folder isn't one."),
    "pedir_lo": ("¿Dejas que el Asistente use LibreOffice para convertir documentos? Lo hace sin abrir ventanas y no toca tus ajustes de LibreOffice.",
                 "Deixes que l'Assistent faci servir LibreOffice per convertir documents? Ho fa sense obrir finestres i no toca els teus ajustos de LibreOffice.",
                 "Do you let the Assistant use LibreOffice to convert documents? It opens no windows and doesn't touch your LibreOffice settings."),
    "no_pptx": ("Una presentación de PowerPoint o de Impress no la sé hacer bien aquí: te la hago en PDF de diapositivas (se proyecta igual).",
                "Una presentació de PowerPoint o d'Impress no la sé fer bé aquí: te la faig en PDF de diapositives (es projecta igual).",
                "I can't make a proper PowerPoint or Impress file here: I'll make it as a slides PDF (it projects the same)."),
    "no_ods": ("Una hoja .ods no la escribo yo: te la hago en .xlsx (LibreOffice la abre igual), o la convierto «con formato» si está LibreOffice.",
               "Un full .ods no l'escric jo: te'l faig en .xlsx (LibreOffice l'obre igual), o el converteixo «amb format» si hi ha LibreOffice.",
               "I don't write .ods sheets myself: I'll make an .xlsx (LibreOffice opens it the same), or convert «with format» if LibreOffice is there."),
    "sin_tabla": ("Para {que} hace falta al menos una tabla (líneas como «| a | b |»).",
                  "Per a {que} cal com a mínim una taula (línies com «| a | b |»).",
                  "{que} needs at least one table (lines like «| a | b |»)."),
    "es_carpeta": ("«{vista}» es una carpeta, no un archivo.", "«{vista}» és una carpeta, no un fitxer.",
                   "«{vista}» is a folder, not a file."),
    "existe": ("Ya hay un archivo «{vista}»: no lo piso. Dime otro nombre, o que lo sustituya (guardo una copia).",
               "Ja hi ha un fitxer «{vista}»: no el trepitjo. Digues-me un altre nom, o que el substitueixi (en guardo una còpia).",
               "There is already a file «{vista}»: I won't overwrite it. Give me another name, or tell me to replace it (I keep a copy)."),
    "creado_ok": ("He creado {tipo} «{vista}» y lo he vuelto a leer: está bien.",
                  "He creat {tipo} «{vista}» i l'he tornat a llegir: està bé.",
                  "I created {tipo} «{vista}» and read it back: it is fine."),
    "creado_mal": ("He creado {tipo} «{vista}», pero al volver a leerlo no sale bien: puede estar mal. Puedes deshacerlo.",
                   "He creat {tipo} «{vista}», però en tornar-lo a llegir no surt bé: pot estar malament. Ho pots desfer.",
                   "I created {tipo} «{vista}», but reading it back doesn't look right: it may be wrong. You can undo it."),
    "creados_ok": ("He creado {n} archivos en «{vista}» y los he comprobado.", "He creat {n} fitxers a «{vista}» i els he comprovat.",
                   "I created {n} files in «{vista}» and checked them."),
    "aviso_letras": ("{n} letras que el PDF sencillo no sabe poner han salido como «?».",
                     "{n} lletres que el PDF senzill no sap posar han sortit com a «?».",
                     "{n} characters the simple PDF can't show came out as «?»."),
    "aviso_propia": ("Solo pasa el texto, los títulos, las listas y las tablas (sin imágenes ni el diseño). Si quieres el mismo aspecto, pídelo «con formato».",
                     "Només passa el text, els títols, les llistes i les taules (sense imatges ni el disseny). Si vols el mateix aspecte, demana-ho «amb format».",
                     "Only the text, headings, lists and tables go across (no pictures or design). For the same look, ask for it «with format»."),
    "aviso_imagenes": ("Tenía {n} imágenes que no se han pasado.", "Tenia {n} imatges que no s'han passat.",
                       "It had {n} pictures that weren't carried over."),
    "aviso_csv": ("El CSV solo guarda una tabla: he puesto la primera de {n}.", "El CSV només guarda una taula: hi he posat la primera de {n}.",
                  "A CSV holds only one table: I used the first of {n}."),
    "formatos": ("Esto es lo que sé hacer con documentos en este ordenador:", "Això és el que sé fer amb documents en aquest ordinador:",
                 "This is what I can do with documents on this computer:"),
    # tipos (para las frases)
    "t_docx": ("el documento Word", "el document Word", "the Word document"),
    "t_odt": ("el documento de texto", "el document de text", "the text document"),
    "t_md": ("el archivo Markdown", "el fitxer Markdown", "the Markdown file"),
    "t_txt": ("el archivo de texto", "el fitxer de text", "the text file"),
    "t_csv": ("el archivo CSV", "el fitxer CSV", "the CSV file"),
    "t_xlsx": ("la hoja de cálculo", "el full de càlcul", "the spreadsheet"),
    "t_ods": ("la hoja de cálculo", "el full de càlcul", "the spreadsheet"),
    "t_pdf": ("el PDF", "el PDF", "the PDF"),
    "t_diapositivas": ("la presentación en PDF", "la presentació en PDF", "the slides PDF"),
    "t_pptx": ("la presentación", "la presentació", "the presentation"),
    "t_odp": ("la presentación", "la presentació", "the presentation"),
    # lo que hace (para la tarjeta; lo escribe el programa)
    "d_leer": ("Leer el documento {vista}.", "Llegir el document {vista}.", "Read the document {vista}."),
    "d_formatos": ("Ver qué documentos sé leer, crear y convertir en este ordenador.",
                   "Veure quins documents sé llegir, crear i convertir en aquest ordinador.",
                   "See which documents I can read, create and convert on this computer."),
    "d_crear": ("Crear {tipo} {vista} ({resumen}).", "Crear {tipo} {vista} ({resumen}).", "Create {tipo} {vista} ({resumen})."),
    "d_reemplazar": (" Sustituye el que ya hay; antes se guarda una copia para deshacer.",
                     " Substitueix el que ja hi ha; abans se'n guarda una còpia per desfer.",
                     " It replaces the existing one; a copy is kept first to undo."),
    "d_convertir": ("Hacer {destino} a partir de {vista}: {como}.", "Fer {destino} a partir de {vista}: {como}.",
                    "Make {destino} from {vista}: {como}."),
    "d_propia": ("solo el texto, los títulos, las listas y las tablas", "només el text, els títols, les llistes i les taules",
                 "only the text, headings, lists and tables"),
    "d_lo": ("con LibreOffice, con su formato", "amb LibreOffice, amb el seu format", "with LibreOffice, keeping its format"),
    "d_juntar": ("Juntar {n} PDF en uno nuevo, {destino}: {lista}.", "Ajuntar {n} PDF en un de nou, {destino}: {lista}.",
                 "Join {n} PDFs into a new one, {destino}: {lista}."),
    "d_sacar": ("Sacar las páginas {paginas} de {vista} a un PDF nuevo, {destino}.",
                "Treure les pàgines {paginas} de {vista} a un PDF nou, {destino}.",
                "Take pages {paginas} of {vista} into a new PDF, {destino}."),
    # (I.4, H20) una sola: «la página 1»
    "d_sacar_1": ("Sacar la página {paginas} de {vista} a un PDF nuevo, {destino}.",
                  "Treure la pàgina {paginas} de {vista} a un PDF nou, {destino}.",
                  "Take page {paginas} of {vista} into a new PDF, {destino}."),
    "y": (" y ", " i ", " and "),
    "d_separar": ("Separar {vista} en un PDF por página, dentro de la carpeta nueva {destino}.",
                  "Separar {vista} en un PDF per pàgina, dins de la carpeta nova {destino}.",
                  "Split {vista} into one PDF per page, inside the new folder {destino}."),
    "r_titulos": ("{n} títulos", "{n} títols", "{n} headings"),
    "r_tablas": ("{n} tablas", "{n} taules", "{n} tables"),
    "r_palabras": ("{n} palabras", "{n} paraules", "{n} words"),
    "r_diapos": ("{n} diapositivas", "{n} diapositives", "{n} slides"),
    # (I.4, H19) en singular cuando es una
    "r_titulos_1": ("1 título", "1 títol", "1 heading"),
    "r_tablas_1": ("1 tabla", "1 taula", "1 table"),
    "r_palabras_1": ("1 palabra", "1 paraula", "1 word"),
    "r_diapos_1": ("1 diapositiva", "1 diapositiva", "1 slide"),
    "hoja": ("Hoja", "Full", "Sheet"),
}


def _t(clave, idioma, **datos):
    return B.t(clave, idioma, tabla=TEXTOS, **datos)


def _cuantos(clave, n, idioma):
    """(I.4, H19) «1 título», «3 títulos»: el singular cuando es uno."""
    return _t(clave + "_1", idioma) if n == 1 else _t(clave, idioma, n=n)


def _tramos(paginas):
    """[1, 2, 3, 5] -> ["1-3", "5"]: las páginas seguidas, juntas."""
    out, k = [], 0
    while k < len(paginas):
        j = k
        while j + 1 < len(paginas) and paginas[j + 1] == paginas[j] + 1:
            j += 1
        out.append(str(paginas[k]) if j == k else f"{paginas[k]}-{paginas[j]}")
        k = j + 1
    return out


def _paginas_texto(paginas, idioma):
    """(I.4, H20) Las páginas para la persona: «1», «1 y 3», «1-3, 5 y 7» (nunca «[1]»)."""
    t = _tramos(paginas)
    if len(t) <= 1:
        return "".join(t)
    return ", ".join(t[:-1]) + _t("y", idioma) + t[-1]


def _no(clave, estado="no_puedo", **datos):
    """Un NoSePuede con los textos de esta pieza."""
    return B.NoSePuede(clave, estado=estado, tabla=TEXTOS, **datos)


# ================================================================ 3. FORMATOS

TEXTO_EXT = {"txt": "txt", "md": "md", "markdown": "md", "csv": "csv", "tsv": "csv", "json": "txt", "log": "txt",
             "ini": "txt", "conf": "txt", "cfg": "txt", "yaml": "txt", "yml": "txt", "text": "txt"}
LEO = ("txt", "md", "csv", "docx", "odt", "pdf", "xlsx", "ods", "pptx", "odp")
ESCRIBO = ("docx", "odt", "md", "txt", "csv", "xlsx", "pdf", "diapositivas")
ANTIGUOS = ("doc", "xls", "ppt", "rtf")
IMAGENES = ("png", "jpg", "jpeg", "gif", "webp", "bmp", "tif", "tiff", "svg", "heic")
EXTENSION = {"docx": "docx", "odt": "odt", "md": "md", "txt": "txt", "csv": "csv", "xlsx": "xlsx", "pdf": "pdf",
             "diapositivas": "pdf", "pptx": "pptx", "odp": "odp", "ods": "ods"}
ALIAS = {"word": "docx", "doc": "docx", "docx": "docx", "documento": "docx", "document": "docx",
         "odt": "odt", "writer": "odt", "opendocument": "odt",
         "md": "md", "markdown": "md", "txt": "txt", "texto": "txt", "text": "txt", "plano": "txt",
         "csv": "csv", "xlsx": "xlsx", "excel": "xlsx", "hoja": "xlsx", "hoja de calculo": "xlsx", "full": "xlsx",
         "full de calcul": "xlsx", "spreadsheet": "xlsx", "sheet": "xlsx", "xls": "xlsx",
         "pdf": "pdf", "diapositivas": "diapositivas", "diapositives": "diapositivas", "slides": "diapositivas",
         "presentacion": "diapositivas", "presentacio": "diapositivas", "presentation": "diapositivas",
         "pptx": "pptx", "powerpoint": "pptx", "ppt": "pptx", "odp": "odp", "impress": "odp", "ods": "ods", "calc": "ods"}
# Lo que LibreOffice sabe hacer (de -> a), solo «con formato» o si no hay vía propia
LO_PARES = {"doc": ("pdf", "docx", "odt"), "docx": ("pdf", "odt"), "odt": ("pdf", "docx"), "rtf": ("pdf", "docx", "odt"),
            "xls": ("pdf", "xlsx", "ods"), "xlsx": ("pdf", "ods"), "ods": ("pdf", "xlsx"), "csv": ("ods",),
            "ppt": ("pdf", "pptx", "odp"), "pptx": ("pdf", "odp"), "odp": ("pdf", "pptx")}
TABLAS_SOLO = ("csv", "xlsx")       # formatos que solo guardan tablas


def _plegar(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[\s_.-]+", " ", s).strip()


def formato_de_nombre(nombre):
    """El formato por la extensión: "docx", "pdf", "txt"… (los de texto se reducen a txt/md/csv), o la extensión tal
    cual si no es de las que se leen (para decir qué es), o "" si no tiene."""
    ext = os.path.splitext(str(nombre or ""))[1].lower().lstrip(".")
    return TEXTO_EXT.get(ext, ext)


def _formato_por_dentro(datos):
    """Lo que dice el propio archivo (por si el nombre miente o no tiene extensión)."""
    if datos.startswith(b"%PDF-"):
        return "pdf"
    if datos.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(datos)) as zf:
                nombres = set(zf.namelist()[:MAX_ENTRADAS_ZIP])
                if "word/document.xml" in nombres:
                    return "docx"
                if "xl/workbook.xml" in nombres:
                    return "xlsx"
                if "ppt/presentation.xml" in nombres:
                    return "pptx"
                if "mimetype" in nombres:
                    tipo = zf.read("mimetype")[:100]
                    for f, m in (("odt", b"opendocument.text"), ("ods", b"opendocument.spreadsheet"),
                                 ("odp", b"opendocument.presentation")):
                        if m in tipo:
                            return f
        except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, EOFError, ValueError, KeyError, RuntimeError):
            return ""
    return ""


# ================================================================ 4. CARPETA DE TRABAJO PROPIA (para los programas de fuera)

def _dentro(real, raiz):
    return real == raiz or real.startswith(raiz.rstrip(os.sep) + os.sep)


def _guardia(ruta):
    """Bajo las pruebas, una carpeta de trabajo fuera de la carpeta de las pruebas revienta (antes de usarla)."""
    if B.en_pruebas():
        raiz = B.raiz_pruebas()
        if not raiz or not _dentro(os.path.realpath(ruta), raiz):
            B.cerrojo("una carpeta de trabajo fuera de la carpeta de las pruebas")


class _Trabajo:
    """Una carpeta de trabajo NUEVA y propia para los programas de fuera: les llega una copia de lo que tienen que leer
    y escriben solo aquí; al salir se borra entera. Normalmente va en los datos de la app; para LibreOffice de la tienda
    snap (que no ve las carpetas ocultas) va, visible, dentro de la carpeta de prácticas."""

    PREFIJOS = ("t-", "Asistente-temporal-")

    def __init__(self, visible=False):
        self.visible = visible
        self.ruta = None

    def __enter__(self):
        if self.visible:
            base, casa = B.practicas(), B.casa()
            if (not base or not casa or not _dentro(base, casa) or not os.path.isdir(base)
                    or any(p.startswith(".") for p in os.path.relpath(base, casa).split(os.sep))):
                raise _no("lo_carpeta")
        else:
            base = os.path.join(B.datos(), "asistente", "pc", "docs")
        _guardia(base)
        if not self.visible:
            os.makedirs(base, mode=0o700, exist_ok=True)
        nombre = self.PREFIJOS[1 if self.visible else 0] + secrets.token_hex(6)
        self.ruta = os.path.join(os.path.realpath(base), nombre)
        _guardia(self.ruta)
        os.mkdir(self.ruta, 0o700)
        return self

    def __exit__(self, *exc):
        self.tirar()
        return False

    def tirar(self):
        """Borra la carpeta de trabajo (solo la nuestra: nombre con el prefijo y recién creada por nosotros)."""
        r = self.ruta
        if r and os.path.basename(r).startswith(self.PREFIJOS) and not os.path.islink(r):
            _guardia(r)
            shutil.rmtree(r, ignore_errors=True)        # (rmtree no sigue enlaces)
        self.ruta = None

    def poner(self, nombre, datos):
        """Escribe una copia nueva dentro (nunca pisa ni sigue enlaces). Devuelve su ruta."""
        ruta = os.path.join(self.ruta, nombre)
        fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(datos)
        return ruta

    def carpeta(self, nombre):
        ruta = os.path.join(self.ruta, nombre)
        os.mkdir(ruta, 0o700)
        return ruta

    def sacar(self, rel, tope=TOPE_SALIDA):
        """Lo que ha dejado un programa (sin seguir enlaces, solo un archivo normal, con tope). None si no está."""
        try:
            fd = os.open(os.path.join(self.ruta, rel), os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
        except OSError:
            return None
        with os.fdopen(fd, "rb") as f:
            st = os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode):
                return None
            if st.st_size > tope:
                raise _no("grande", vista="…", mb=st.st_size // (1024 * 1024))
            return f.read(tope + 1)


_PLAZO = threading.local()          # .fin: cuándo se acaba el tiempo de la operación que está en marcha en este hilo
_ahora = time.monotonic


def _segundos(tope):
    """Los segundos que puede tardar el siguiente programa de fuera: su tope, pero nunca más de lo que le queda a la
    operación entera (pdfinfo + pdftotext, o un pdfinfo por PDF, se reparten el tiempo de OPS[op]["segundos"])."""
    fin = getattr(_PLAZO, "fin", None)
    if fin is None:
        return tope
    queda = fin - _ahora()
    if queda < 1:
        raise _no("lento", estado="fallo")
    return min(tope, max(1, int(queda)))


def _ejecutar(args, segundos, ctx, max_salida=4 * 1024 * 1024, cwd=None):
    """Un programa de fuera por la única puerta (pc_base.ejecutar). Lanza NoSePuede si no ha ido bien."""
    r = B.ejecutar(args, _segundos(segundos), cwd, ctx, max_salida=max_salida)
    if r["parado"]:
        raise B.NoSePuede("parado", estado="fallo")
    if r["agotado"]:
        raise _no("lento", estado="fallo")
    if r["no_encontrado"] or r["rechazo"]:
        raise _no("programa_fallo", estado="fallo")
    return r


# ================================================================ 5. LEER (dentro de los documentos)

class _Leido:
    """Lo leído de un documento: texto llano, y la estructura (bloques) cuando hace falta para convertir."""

    def __init__(self, formato, texto="", bloques=None, partes=0, imagenes=0, aviso="", mas_paginas=0):
        self.formato, self.texto, self.bloques = formato, texto, bloques
        self.partes, self.imagenes, self.aviso, self.mas_paginas = partes, imagenes, aviso, mas_paginas


def _zip(datos, vista):
    """Abre un documento de oficina (zip) mirando antes que no sea una bomba ni esté cifrado."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(datos))
        infos = zf.infolist()
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, EOFError, ValueError, RuntimeError):
        raise _no("danado", vista=vista) from None
    if len(infos) > MAX_ENTRADAS_ZIP or sum(i.file_size for i in infos) > MAX_TOTAL_ZIP:
        raise _no("bomba", vista=vista)
    for i in infos:
        if i.flag_bits & 0x1:
            raise _no("protegido", vista=vista)
        if i.file_size > 1024 * 1024 and i.file_size > MAX_RELACION * max(1, i.compress_size):
            raise _no("bomba", vista=vista)
    return zf


def _xml(zf, nombre, vista):
    """Una parte XML pequeña, con los topes de conversaciones (sin entidades propias, sin gigantes)."""
    try:
        return CV._xml(zf, nombre)
    except ValueError as e:
        raise _no("grande" if str(e) == CV.E_GRANDE else "danado", vista=vista, mb=MAX_XML // (1024 * 1024)) from None
    except (zipfile.BadZipFile, OSError, EOFError, RuntimeError, NotImplementedError, zlib.error):
        raise _no("danado", vista=vista) from None


def _xml_a_trozos(zf, nombre, vista, tope=MAX_XML):
    """Recorre una parte XML grande SIN cargarla entera (hojas de cálculo): da (evento, elemento). Sin DOCTYPE ni
    entidades propias en ningún sitio, y con tope de lo que se lee de verdad (no solo de lo que dice el zip)."""
    try:
        info = zf.getinfo(nombre)
    except KeyError:
        raise _no("danado", vista=vista) from None
    if info.file_size > tope:
        raise _no("grande", vista=vista, mb=info.file_size // (1024 * 1024))
    parser = ET.XMLPullParser(events=("start", "end"))
    leidos, cola = 0, b""
    try:
        with zf.open(info) as f:
            while True:
                b = f.read(64 * 1024)
                if not b:
                    break
                leidos += len(b)
                if leidos > tope:
                    raise _no("grande", vista=vista, mb=leidos // (1024 * 1024))
                ventana = cola + b
                if b"<!DOCTYPE" in ventana or b"<!ENTITY" in ventana:
                    raise _no("danado", vista=vista)
                cola = b[-16:]
                parser.feed(b)
                yield from parser.read_events()
        parser.close()
        yield from parser.read_events()
    except (ET.ParseError, zipfile.BadZipFile, OSError, EOFError, RuntimeError, NotImplementedError, zlib.error):
        raise _no("danado", vista=vista) from None


class _Cuenta:
    """Letras que aún caben al juntar bloques (contra documentos enormes)."""

    def __init__(self, tope=TOPE_LECTURA):
        self.quedan = tope

    def cabe(self, s):
        self.quedan -= len(s) + 1
        return self.quedan > 0


# --- espacios de nombres
WNS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
SS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
RNS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PKG = "{http://schemas.openxmlformats.org/package/2006/relationships}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
OF, T, TB, DR = CV.OF, CV.T, CV.TB, CV.DR
PR = "{urn:oasis:names:tc:opendocument:xmlns:presentation:1.0}"


def _odf_texto(el):
    """El texto de un párrafo de OpenDocument, con sus espacios (text:s con tope), tabuladores y saltos."""
    trozos = [el.text or ""]
    for h in el:
        if h.tag == T + "s":
            trozos.append(CV._espacios(h.get(T + "c", "1")))
        elif h.tag == T + "tab":
            trozos.append("\t")
        elif h.tag == T + "line-break":
            trozos.append("\n")
        elif h.tag not in (T + "note", T + "annotation"):
            trozos.append(_odf_texto(h))
        trozos.append(h.tail or "")
        if sum(map(len, trozos)) > TOPE_LECTURA:
            break
    return "".join(trozos)[:TOPE_LECTURA]


def _rels(zf, nombre, vista):
    """Id -> parte de un archivo de relaciones de OOXML (solo partes de dentro: nada de «..» ni de fuera)."""
    base = os.path.dirname(os.path.dirname(nombre))
    try:
        raiz = _xml(zf, nombre, vista)
    except B.NoSePuede:
        return {}
    out = {}
    for r in raiz.iter(PKG + "Relationship"):
        destino = r.get("Target") or ""
        if r.get("TargetMode") == "External" or ".." in destino.split("/"):
            continue
        out[r.get("Id")] = destino.lstrip("/") if destino.startswith("/") else (base + "/" + destino if base else destino)
    return out


# --- Word y OpenDocument de texto: el texto con los lectores de conversaciones; la estructura, para convertir

def _leer_docx(datos, vista, estructura):
    zf = _zip(datos, vista)
    with zf:
        try:
            texto, imagenes = CV._docx(zf)
        except ValueError as e:
            raise _no("grande" if str(e) == CV.E_GRANDE else "danado", vista=vista, mb=MAX_XML // (1024 * 1024)) from None
        except (zipfile.BadZipFile, OSError, EOFError, RuntimeError, NotImplementedError, zlib.error):
            raise _no("danado", vista=vista) from None
    bloques = _docx_bloques(datos, vista) if estructura else None
    return _Leido("docx", CV._ordenar(texto), bloques, imagenes=imagenes)


def _docx_bloques(datos, vista):
    """La estructura de un Word con python-docx: títulos, párrafos (con negrita y cursiva), listas y tablas."""
    import docx
    try:
        doc = docx.Document(io.BytesIO(datos))
        cuenta, out = _Cuenta(), []
        for el in doc.iter_inner_content():
            if cuenta.quedan <= 0:
                break
            if hasattr(el, "rows"):
                filas = []
                for fila in el.rows[:MAX_FILAS_CREAR]:
                    celdas = [c.text.strip() for c in fila.cells[:MAX_COLUMNAS]]
                    cuenta.cabe(" ".join(celdas))
                    filas.append(celdas)
                if filas:
                    out.append(("tabla", filas, True))
                continue
            texto = el.text.strip()
            if not texto:
                continue
            cuenta.cabe(texto)
            estilo = (el.style.name if el.style is not None else "") or ""
            m = re.match(r"(?:Heading|T[ií]tulo|T[ií]tol)\s*(\d)", estilo, re.I)
            pPr = el._p.pPr
            numerado = pPr is not None and pPr.numPr is not None
            if estilo == "Title":
                out.append(("titulo", 1, texto))
            elif m:
                out.append(("titulo", min(6, max(1, int(m.group(1)))), texto))
            elif estilo.startswith("List") or numerado:
                nivel = 0
                n = re.search(r"(\d)$", estilo)
                if n:
                    nivel = int(n.group(1)) - 1
                elif numerado and pPr.numPr.ilvl is not None:
                    nivel = int(pPr.numPr.ilvl.val or 0)
                ordenada = "Number" in estilo
                item = (min(2, max(0, nivel)), _runs_docx(el))
                if out and out[-1][0] == "lista" and out[-1][1] == ordenada:
                    out[-1][2].append(item)
                else:
                    out.append(("lista", ordenada, [item]))
            elif estilo in ("Quote", "Intense Quote"):
                out.append(("cita", [(texto, "i")]))
            else:
                out.append(("parrafo", _runs_docx(el)))
        return out
    except B.PruebaTocaOrdenador:
        raise
    except Exception:  # noqa: BLE001  (un Word raro: se dice que no se puede, sin más)
        raise _no("danado", vista=vista) from None


def _runs_docx(p):
    runs = []
    for r in p.runs:
        if r.text:
            estilo = ("b" if r.bold else "") + ("i" if r.italic else "")
            runs.append((r.text, estilo))
    return _juntar_runs(runs) or [(p.text, "")]


def _leer_odt(datos, vista, estructura):
    zf = _zip(datos, vista)
    with zf:
        try:
            texto, imagenes = CV._odt(zf)
        except ValueError as e:
            raise _no("grande" if str(e) == CV.E_GRANDE else "danado", vista=vista, mb=MAX_XML // (1024 * 1024)) from None
        except (zipfile.BadZipFile, OSError, EOFError, RuntimeError, NotImplementedError, zlib.error, AttributeError):
            raise _no("danado", vista=vista) from None
        bloques = _odt_bloques(zf, vista) if estructura else None
    return _Leido("odt", CV._ordenar(texto), bloques, imagenes=imagenes)


def _odt_bloques(zf, vista):
    raiz = _xml(zf, "content.xml", vista)
    cuerpo = raiz.find(f"{OF}body")
    texto = cuerpo.find(f"{OF}text") if cuerpo is not None else None
    out, cuenta = [], _Cuenta()

    def lista(el, nivel, items):
        for item in el:
            if item.tag not in (T + "list-item", T + "list-header"):
                continue
            for h in item:
                if h.tag in (T + "p", T + "h"):
                    s = _odf_texto(h).strip()
                    if s and cuenta.cabe(s):
                        items.append((min(2, nivel), [(s, "")]))
                elif h.tag == T + "list":
                    lista(h, nivel + 1, items)

    def bloques(padre):
        for el in padre if padre is not None else ():
            if cuenta.quedan <= 0:
                return
            if el.tag == T + "h":
                s = _odf_texto(el).strip()
                if s and cuenta.cabe(s):
                    try:
                        nivel = int(el.get(T + "outline-level", "1"))
                    except ValueError:
                        nivel = 1
                    out.append(("titulo", min(6, max(1, nivel)), s))
            elif el.tag == T + "p":
                s = _odf_texto(el).strip()
                if s and cuenta.cabe(s):
                    out.append(("parrafo", [(s, "")]))
            elif el.tag == T + "list":
                items = []
                lista(el, 0, items)
                if items:
                    out.append(("lista", False, items))
            elif el.tag == TB + "table":
                filas = []
                for fila in el.iter(TB + "table-row"):
                    celdas = [" ".join(_odf_texto(p).strip() for p in c.iter(T + "p")).strip()
                              for c in fila if c.tag == TB + "table-cell"][:MAX_COLUMNAS]
                    cuenta.cabe(" ".join(celdas))
                    filas.append(celdas)
                    if len(filas) >= MAX_FILAS_CREAR:
                        break
                if filas:
                    out.append(("tabla", filas, True))
            elif el.tag == T + "section":
                bloques(el)

    bloques(texto)
    return out


# --- hojas de cálculo

def _col(ref):
    """«C7» -> 2 (la columna, desde 0)."""
    n = 0
    for c in re.match(r"[A-Za-z]*", ref or "").group(0).upper():
        n = n * 26 + (ord(c) - 64)
    return n - 1


def _num_texto(v):
    """Un número guardado en una hoja, como texto corto: 8.0 -> «8», 0.30000000000000004 -> «0.3»."""
    try:
        x = float(v)
    except (TypeError, ValueError):
        return str(v)
    if x != x or x in (float("inf"), float("-inf")):
        return str(v)
    if x.is_integer() and abs(x) < 1e15:
        return str(int(x))
    return f"{x:.15g}"


def _fecha_serie(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return str(v)
    if not 0 < x < 2958466:
        return _num_texto(v)
    d = datetime(1899, 12, 30) + timedelta(days=x)
    return d.strftime("%Y-%m-%d") if abs(x - round(x)) < 1e-9 else d.strftime("%Y-%m-%d %H:%M")


def _estilos_fecha(zf, vista):
    """Qué estilos de celda de un xlsx son fechas (para enseñar 2026-12-30 y no 46386)."""
    if "xl/styles.xml" not in zf.namelist():
        return set()
    try:
        raiz = _xml(zf, "xl/styles.xml", vista)
    except B.NoSePuede:
        return set()
    propios = {}
    for nf in raiz.iter(SS + "numFmt"):
        propios[nf.get("numFmtId")] = nf.get("formatCode") or ""
    fechas = set()
    xfs = raiz.find(SS + "cellXfs")
    for i, xf in enumerate(xfs.findall(SS + "xf") if xfs is not None else ()):
        fid = xf.get("numFmtId") or "0"
        codigo = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", propios.get(fid, ""))
        if (fid.isdigit() and (14 <= int(fid) <= 22 or 45 <= int(fid) <= 47)) or (
                fid in propios and re.search(r"[dy]", codigo, re.I) and "general" not in codigo.lower()):
            fechas.add(str(i))
    return fechas


def _leer_xlsx(datos, vista, estructura):
    zf = _zip(datos, vista)
    out, cuenta = [], _Cuenta()
    with zf:
        nombres = zf.namelist()
        hojas = []
        if "xl/workbook.xml" in nombres:
            libro = _xml(zf, "xl/workbook.xml", vista)
            rels = _rels(zf, "xl/_rels/workbook.xml.rels", vista)
            for h in libro.iter(SS + "sheet"):
                parte = rels.get(h.get(RNS + "id"), "")
                if parte in nombres and re.fullmatch(r"xl/worksheets/[^/]+\.xml", parte):
                    hojas.append((h.get("name") or "", parte))
        if not hojas:
            sueltas = sorted((n for n in nombres if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)),
                             key=lambda n: int(re.search(r"(\d+)", n).group(1)))
            hojas = [("", n) for n in sueltas]
        if not hojas:
            raise _no("danado", vista=vista)
        compartidas = []
        if "xl/sharedStrings.xml" in nombres:
            for ev, el in _xml_a_trozos(zf, "xl/sharedStrings.xml", vista):
                if ev == "end" and el.tag == SS + "si":
                    trozos = []          # (el texto, y el de cada trozo con formato; la guía de lectura «rPh», no)
                    for h in el:
                        if h.tag == SS + "t":
                            trozos.append(h.text or "")
                        elif h.tag == SS + "r":
                            trozos.append(h.findtext(SS + "t") or "")
                    compartidas.append("".join(trozos)[:32767])
                    el.clear()
                    if len(compartidas) > 500_000:
                        break
        fechas = _estilos_fecha(zf, vista)
        for n_hoja, (nombre, parte) in enumerate(hojas[:MAX_HOJAS], 1):
            filas, fila, pendientes = [], {}, 0
            for ev, el in _xml_a_trozos(zf, parte, vista):
                if ev != "end":
                    continue
                if el.tag == SS + "c":
                    col = _col(el.get("r")) if el.get("r") else len(fila)
                    if 0 <= col < MAX_COLUMNAS:
                        tipo, v = el.get("t") or "n", el.findtext(SS + "v")
                        if tipo == "s":
                            try:
                                valor = compartidas[int(v)]
                            except (TypeError, ValueError, IndexError):
                                valor = ""
                        elif tipo == "inlineStr":
                            valor = "".join(t.text or "" for t in el.iter(SS + "t"))
                        elif tipo == "b":
                            valor = "TRUE" if v == "1" else "FALSE"
                        elif tipo in ("str", "e"):
                            valor = v or ""
                        elif v is None:
                            valor = ""
                        elif el.get("s") in fechas:
                            valor = _fecha_serie(v)
                        else:
                            valor = _num_texto(v)
                        fila[col] = valor.replace("\r", " ").replace("\n", " ").strip()
                    el.clear()
                elif el.tag == SS + "row":
                    celdas = [fila.get(i, "") for i in range(max(fila) + 1)] if fila else []
                    while celdas and not celdas[-1]:
                        celdas.pop()
                    if celdas:
                        filas.extend([[]] * min(pendientes, 20))
                        pendientes = 0
                        filas.append(celdas)
                        cuenta.cabe(" | ".join(celdas))
                    else:
                        pendientes += 1
                    fila = {}
                    el.clear()
                    if len(filas) >= MAX_FILAS or cuenta.quedan <= 0:
                        break
            out.append(("hoja", nombre or f"{n_hoja}"))
            if filas:
                out.append(("tabla", filas, False))
            if cuenta.quedan <= 0:
                break
    return _Leido("xlsx", _a_txt(out), out, partes=len([b for b in out if b[0] == "hoja"]))


def _leer_ods(datos, vista, estructura):
    zf = _zip(datos, vista)
    out, cuenta = [], _Cuenta()
    with zf:
        hoja_abierta, filas, fila, vacias_col, vacias_fila, en_fila, n_hojas = False, [], [], 0, 0, False, 0

        def cerrar_hoja():
            if filas:
                out.append(("tabla", [list(f) for f in filas], False))

        for ev, el in _xml_a_trozos(zf, "content.xml", vista):
            tag = el.tag
            if ev == "start":
                if tag == TB + "table":
                    if hoja_abierta:
                        cerrar_hoja()
                    n_hojas += 1
                    if n_hojas > MAX_HOJAS or cuenta.quedan <= 0:
                        hoja_abierta = False
                        break
                    hoja_abierta, filas, vacias_fila = True, [], 0
                    out.append(("hoja", el.get(TB + "name") or str(n_hojas)))
                elif tag == TB + "table-row":
                    en_fila, fila, vacias_col = True, [], 0
                continue
            if not hoja_abierta:
                continue
            if tag in (TB + "table-cell", TB + "covered-table-cell") and en_fila:
                tipo = el.get(OF + "value-type") or ""
                if tipo in ("float", "percentage", "currency"):
                    valor = _num_texto(el.get(OF + "value"))
                elif tipo == "date":
                    valor = (el.get(OF + "date-value") or "").replace("T00:00:00", "").replace("T", " ")[:16]
                elif tipo == "boolean":
                    valor = "TRUE" if el.get(OF + "boolean-value") == "true" else "FALSE"
                else:
                    valor = " ".join(_odf_texto(p).strip() for p in el.iter(T + "p")).strip()
                try:
                    rep = max(1, int(el.get(TB + "number-columns-repeated") or 1))
                except ValueError:
                    rep = 1
                if valor:
                    if len(fila) + vacias_col < MAX_COLUMNAS:
                        fila.extend([""] * vacias_col)
                        fila.extend([valor] * min(rep, MAX_COLUMNAS - len(fila)))
                    vacias_col = 0
                else:
                    vacias_col = min(vacias_col + rep, MAX_COLUMNAS)
                el.clear()
            elif tag == TB + "table-row":
                en_fila = False
                try:
                    rep = max(1, int(el.get(TB + "number-rows-repeated") or 1))
                except ValueError:
                    rep = 1
                if fila:
                    filas.extend([[]] * min(vacias_fila, 20))
                    vacias_fila = 0
                    for _ in range(min(rep, MAX_FILAS - len(filas))):
                        filas.append(list(fila))
                        cuenta.cabe(" | ".join(fila))
                else:
                    vacias_fila = min(vacias_fila + rep, 10_000)
                el.clear()
                if len(filas) >= MAX_FILAS:
                    en_fila = False
            elif tag == TB + "table":
                cerrar_hoja()
                hoja_abierta = False
                el.clear()
        if hoja_abierta:
            cerrar_hoja()
    if not out:
        raise _no("vacio", vista=vista)
    return _Leido("ods", _a_txt(out), out, partes=len([b for b in out if b[0] == "hoja"]))


def _leer_csv(datos, vista, estructura):
    try:
        texto = CV._plano(datos)
    except ValueError:
        raise _no("danado", vista=vista) from None
    muestra = texto[:4096]
    try:
        delim = csv.Sniffer().sniff(muestra, delimiters=",;\t|").delimiter
    except csv.Error:
        primera = muestra.split("\n", 1)[0]
        delim = max(",;\t|", key=primera.count)
    filas, cuenta = [], _Cuenta()
    try:
        for fila in csv.reader(io.StringIO(texto), delimiter=delim):
            celdas = [c.strip() for c in fila[:MAX_COLUMNAS]]
            filas.append(celdas)
            if len(filas) >= MAX_FILAS_CREAR or not cuenta.cabe(" | ".join(celdas)):
                break
    except csv.Error:
        raise _no("danado", vista=vista) from None
    filas = [f for f in filas if any(f)]
    bloques = [("tabla", filas, True)] if filas else []
    return _Leido("csv", _a_txt(bloques), bloques)


# --- presentaciones

def _leer_pptx(datos, vista, estructura):
    zf = _zip(datos, vista)
    out, cuenta = [], _Cuenta()
    with zf:
        nombres = zf.namelist()
        partes = []
        if "ppt/presentation.xml" in nombres:
            pres = _xml(zf, "ppt/presentation.xml", vista)
            rels = _rels(zf, "ppt/_rels/presentation.xml.rels", vista)
            for s in pres.iter(P + "sldId"):
                parte = rels.get(s.get(RNS + "id"), "")
                if parte in nombres and re.fullmatch(r"ppt/slides/[^/]+\.xml", parte):
                    partes.append(parte)
        if not partes:
            partes = sorted((n for n in nombres if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                            key=lambda n: int(re.search(r"(\d+)", n).group(1)))
        for n, parte in enumerate(partes[:MAX_DIAPOSITIVAS], 1):
            if cuenta.quedan <= 0:
                break
            raiz = _xml(zf, parte, vista)
            out.append(("diapositiva", n))
            items = []
            for el in raiz.iter():
                if el.tag == P + "sp":
                    ph = el.find(f"{P}nvSpPr/{P}nvPr/{P}ph")
                    titulo = ph is not None and ph.get("type") in ("title", "ctrTitle")
                    textos = [s for s in ("".join(t.text or "" for t in p_.iter(A + "t")).strip()
                                          for p_ in el.iter(A + "p")) if s]
                    if titulo and textos:
                        s = " ".join(textos)
                        if cuenta.cabe(s):
                            out.append(("titulo", 2, s))
                    else:
                        items.extend((0, [(s, "")]) for s in textos if cuenta.cabe(s))
                elif el.tag == A + "tbl":
                    if items:
                        out.append(("lista", False, items))
                        items = []
                    filas = [[" ".join(t.text or "" for t in tc.iter(A + "t")).strip() for tc in tr.iter(A + "tc")][:MAX_COLUMNAS]
                             for tr in el.iter(A + "tr")][:MAX_FILAS]
                    if filas:
                        cuenta.cabe(" ".join(" ".join(f) for f in filas))
                        out.append(("tabla", filas, True))
            if items:
                out.append(("lista", False, items))
    return _Leido("pptx", _a_txt(out), out, partes=len([b for b in out if b[0] == "diapositiva"]))


def _leer_odp(datos, vista, estructura):
    zf = _zip(datos, vista)
    out, cuenta = [], _Cuenta()
    with zf:
        raiz = _xml(zf, "content.xml", vista)
        cuerpo = raiz.find(f"{OF}body")
        pres = cuerpo.find(f"{OF}presentation") if cuerpo is not None else None
        for n, pagina in enumerate((pres.findall(DR + "page") if pres is not None else [])[:MAX_DIAPOSITIVAS], 1):
            if cuenta.quedan <= 0:
                break
            out.append(("diapositiva", n))
            items = []
            for marco in pagina.iter(DR + "frame"):
                clase = marco.get(PR + "class") or ""
                if clase in ("notes", "page-number", "date-time", "footer", "header"):
                    continue
                tabla = marco.find(f".//{TB}table")
                if tabla is not None:
                    filas = [[" ".join(_odf_texto(p).strip() for p in c.iter(T + "p")).strip()
                              for c in f if c.tag == TB + "table-cell"][:MAX_COLUMNAS]
                             for f in tabla.iter(TB + "table-row")][:MAX_FILAS]
                    if filas:
                        cuenta.cabe(" ".join(" ".join(f) for f in filas))
                        out.append(("tabla", filas, True))
                    continue
                textos = [s for s in (_odf_texto(p).strip() for p in marco.iter() if p.tag in (T + "p", T + "h")) if s]
                if clase == "title" and textos:
                    s = " ".join(textos)
                    if cuenta.cabe(s):
                        out.append(("titulo", 2, s))
                else:
                    items.extend((0, [(s, "")]) for s in textos if cuenta.cabe(s))
            if items:
                out.append(("lista", False, items))
    return _Leido("odp", _a_txt(out), out, partes=len([b for b in out if b[0] == "diapositiva"]))


# --- texto y PDF

def _leer_plano(datos, vista, estructura, formato="txt"):
    try:
        texto = CV._plano(datos)
    except ValueError:
        raise _no("danado", vista=vista) from None
    texto = CV._ordenar(texto[:TOPE_LECTURA])
    bloques = _md_bloques(texto, marcas=(formato == "md")) if estructura else None
    return _Leido(formato, texto, bloques)


def _paginas_pdf(ruta_copia, ctx):
    """Cuántas páginas tiene (con pdfinfo, si está), o None."""
    if not B.programa("pdfinfo"):
        return None
    r = B.ejecutar(["pdfinfo", ruta_copia], _segundos(SEGUNDOS_PDF), None, ctx, max_salida=65536)
    m = re.search(r"^Pages:\s+(\d+)", r.get("salida") or "", re.M)
    return int(m.group(1)) if r.get("ok") and m else None


def _pdftotext(ruta_copia, ctx, vista, desde=1, hasta=None, crudo=False):
    """El texto de un PDF (de una COPIA en la carpeta de trabajo), con pdftotext, por la única puerta."""
    if not B.programa("pdftotext"):
        raise _no("sin_pdftotext")
    args = ["pdftotext", "-enc", "UTF-8", "-f", str(desde)] + (["-l", str(hasta)] if hasta else [])
    args += (["-raw"] if crudo else ["-layout"]) + [ruta_copia, "-"]
    r = _ejecutar(args, SEGUNDOS_PDF, ctx, max_salida=4 * 1024 * 1024)
    if r["codigo"] != 0:
        if re.search(r"password", r.get("errores") or "", re.I):
            raise _no("protegido", vista=vista)
        raise _no("danado", vista=vista)
    return r["salida"]


def _leer_pdf(datos, vista, estructura, ctx=None, pagina=1):
    if not datos.startswith(b"%PDF-"):
        raise _no("danado", vista=vista)
    if not B.programa("pdftotext"):
        raise _no("sin_pdftotext")
    with _Trabajo() as tr:
        copia = tr.poner("entrada.pdf", datos)
        total = _paginas_pdf(copia, ctx)
        if total is not None and pagina > max(1, total):
            raise _no("paginas_fuera", vista=vista, n=total)
        hasta = pagina + PAGINAS_POR_LECTURA - 1
        crudo = _pdftotext(copia, ctx, vista, pagina, hasta)
    paginas = crudo.split("\f")
    if paginas and not paginas[-1].strip():
        paginas.pop()
    texto = CV._ordenar(re.sub(r" {4,}", "   ", crudo.replace("\f", "\n\n")))[:TOPE_LECTURA]
    letras = sum(c.isalnum() for c in texto)
    aviso = "escaneado" if paginas and letras < 5 * len(paginas) else ""      # (casi nada de texto por página)
    mas = 0
    if total is not None and hasta < total:
        mas = total - hasta
    elif total is None and len(paginas) >= PAGINAS_POR_LECTURA:
        mas = -1                                              # (puede haber más: no se sabe cuántas)
    bloques = _md_bloques(texto, marcas=False) if estructura else None
    return _Leido("pdf", texto, bloques, partes=total or len(paginas), aviso=aviso, mas_paginas=mas)


LECTORES = {"docx": _leer_docx, "odt": _leer_odt, "xlsx": _leer_xlsx, "ods": _leer_ods, "csv": _leer_csv,
            "pptx": _leer_pptx, "odp": _leer_odp}


def _leer_ruta(ruta, ctx, estructura=False, pagina=1):
    """Lee un archivo ya resuelto (pc_base.Ruta). Devuelve _Leido; lanza NoSePuede si no se puede."""
    if ruta.tipo != "archivo":
        raise _no("es_carpeta", vista=ruta.vista)
    formato = formato_de_nombre(ruta.nombre)
    tope = TOPE_PLANO if formato in ("txt", "md", "csv") else TOPE_ARCHIVO
    if ruta.bytes > tope:
        raise _no("grande", vista=ruta.vista, mb=ruta.bytes // (1024 * 1024))
    if formato in IMAGENES:
        raise _no("imagen", vista=ruta.vista)
    if formato in ANTIGUOS:
        raise _no("antiguo", vista=ruta.vista)
    datos, total = B.leer_bytes(ruta, tope + 1)
    if total > tope or len(datos) > tope:
        raise _no("grande", vista=ruta.vista, mb=total // (1024 * 1024))
    dentro = _formato_por_dentro(datos)
    if dentro and dentro != formato and not (formato == "pdf" and dentro == "pdf"):
        formato = dentro                                       # (el nombre miente: manda lo de dentro)
    if formato == "pdf":
        return _leer_pdf(datos, ruta.vista, estructura, ctx, pagina)
    if formato in LECTORES:
        return LECTORES[formato](datos, ruta.vista, estructura)
    if formato in ("txt", "md"):
        return _leer_plano(datos, ruta.vista, estructura, formato)
    if formato == "" and b"\x00" not in datos[:8192]:
        return _leer_plano(datos, ruta.vista, estructura, "txt")
    raise _no("tipo_no")


# ================================================================ 6. MARKDOWN -> BLOQUES (y bloques -> texto)
#
# Un bloque es una tupla: ("titulo", nivel, texto) · ("parrafo", runs) · ("cita", runs) · ("lista", ordenada, [(nivel,
# runs)]) · ("tabla", filas, cabecera) · ("codigo", texto) · ("salto",) · ("hoja", nombre) · ("diapositiva", n).
# runs = [(texto, estilo)], estilo: "" | "b" (negrita) | "i" (cursiva) | "bi" | "c" (código).

_INLINE = re.compile(r"`([^`\n]+)`|\*\*(.+?)\*\*|__(.+?)__|\*([^*\s](?:[^*]*[^*\s])?)\*"
                     r"|(?<![\w])_([^_\s](?:[^_]*[^_\s])?)_(?![\w])|!?\[([^\]\n]*)\]\(([^)\s]*)\)")


def _juntar_runs(runs):
    out = []
    for texto, estilo in runs:
        if not texto:
            continue
        if out and out[-1][1] == estilo:
            out[-1] = (out[-1][0] + texto, estilo)
        else:
            out.append((texto, estilo))
    return out


def _runs(texto, marcas=True):
    """Las marcas de un renglón de Markdown (**negrita**, *cursiva*, `código`, [enlace](dirección)) en trozos."""
    if not marcas:
        return [(texto, "")] if texto else []
    out, pos = [], 0
    for m in _INLINE.finditer(texto):
        out.append((texto[pos:m.start()].replace("\\*", "*").replace("\\_", "_"), ""))
        codigo, negrita1, negrita2, cursiva1, cursiva2, enlace, destino = m.groups()
        if codigo is not None:
            out.append((codigo, "c"))
        elif negrita1 is not None or negrita2 is not None:
            out.append((re.sub(r"(?<!\w)[*_]|[*_](?!\w)", "", negrita1 or negrita2), "b"))
        elif cursiva1 is not None or cursiva2 is not None:
            out.append((cursiva1 or cursiva2, "i"))
        else:
            imagen = m.group(0).startswith("!")
            texto_enlace = enlace or destino
            out.append((texto_enlace if imagen or not destino or destino == enlace else f"{texto_enlace} ({destino})", ""))
        pos = m.end()
    out.append((texto[pos:].replace("\\*", "*").replace("\\_", "_"), ""))
    return _juntar_runs(out)


def _plano_runs(runs):
    return "".join(t for t, _ in runs)


_LISTA = re.compile(r"^(\s*)([-*+•]|\d{1,3}[.)])\s+(.*)$")
_HOJA = re.compile(r"^(?:hoja|full|sheet)\s*[:：]\s*(.+)$", re.I)


def _celdas(linea):
    s = linea.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    return [c.replace("\\|", "|").strip() for c in re.split(r"(?<!\\)\|", s)]


def _md_bloques(md, marcas=True):
    """Un Markdown sencillo a bloques. Con `marcas=False` (texto de un .txt o de un PDF) no se miran * ni `."""
    lineas = str(md or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out, parrafo, i = [], [], 0

    def cerrar():
        if parrafo:
            out.append(("parrafo", _runs(" ".join(parrafo), marcas)))
            parrafo.clear()

    while i < len(lineas):
        linea = lineas[i]
        s = linea.strip()
        if marcas and s.startswith("```"):
            cerrar()
            codigo, i = [], i + 1
            while i < len(lineas) and not lineas[i].strip().startswith("```"):
                codigo.append(lineas[i].rstrip().expandtabs(4))
                i += 1
            out.append(("codigo", "\n".join(codigo)))
            i += 1
            continue
        if not s:
            cerrar()
            i += 1
            continue
        m = re.match(r"^(#{1,6})\s+(.*?)\s*#*\s*$", s)
        if m and (marcas or len(m.group(1)) <= 3):
            cerrar()
            texto = _plano_runs(_runs(m.group(2), marcas)).strip()
            h = _HOJA.match(texto)
            out.append(("hoja", h.group(1).strip()) if h else ("titulo", len(m.group(1)), texto))
            i += 1
            continue
        if re.fullmatch(r"(-{3,}|\*{3,}|_{3,})", s.replace(" ", "")):
            cerrar()
            out.append(("salto",))
            i += 1
            continue
        if s.startswith("|"):
            cerrar()
            filas, cabecera = [], False
            while i < len(lineas) and lineas[i].strip().startswith("|"):
                celdas = _celdas(lineas[i])
                if all(re.fullmatch(r":?-{2,}:?", c.replace(" ", "")) for c in celdas if c) and any(celdas):
                    cabecera = len(filas) == 1 or cabecera
                else:
                    filas.append([_plano_runs(_runs(c, marcas)) for c in celdas][:MAX_COLUMNAS])
                i += 1
            if filas:
                ancho = max(len(f) for f in filas)
                out.append(("tabla", [f + [""] * (ancho - len(f)) for f in filas], cabecera))
            continue
        m = _LISTA.match(linea.expandtabs(4))
        if m and (marcas or m.group(2) in "-*•"):
            cerrar()
            ordenada = m.group(2)[0].isdigit()
            items, base = [], len(m.group(1))
            while i < len(lineas):
                m2 = _LISTA.match(lineas[i].expandtabs(4))
                if m2:
                    if len(m2.group(1)) <= base and m2.group(2)[0].isdigit() != ordenada:
                        break
                    nivel = min(2, max(0, (len(m2.group(1)) - base) // 2))
                    items.append((nivel, _runs(m2.group(3).strip(), marcas)))
                    i += 1
                elif lineas[i].strip() and lineas[i][:1] in (" ", "\t") and items:
                    items[-1] = (items[-1][0], _juntar_runs(items[-1][1] + [(" ", "")] + _runs(lineas[i].strip(), marcas)))
                    i += 1
                else:
                    break
            out.append(("lista", ordenada, items))
            continue
        if marcas and s.startswith(">"):
            cerrar()
            cita = []
            while i < len(lineas) and lineas[i].strip().startswith(">"):
                cita.append(lineas[i].strip()[1:].strip())
                i += 1
            out.append(("cita", [(t_, "i" if not e else e) for t_, e in _runs(" ".join(cita), marcas)]))
            continue
        parrafo.append(s if marcas else linea.rstrip())
        if not marcas:
            cerrar()
        i += 1
    cerrar()
    return out


def _a_txt(bloques, solo_texto=False):
    """Los bloques como texto llano (para leer hojas y presentaciones y para escribir .txt). Con `solo_texto`, sin
    viñetas, números de lista, separadores ni nombres de hoja: lo que TIENE que salir al releer cualquier formato."""
    out = []
    for b in bloques:
        k = b[0]
        if k == "titulo":
            out += ["", b[2], ""]
        elif k in ("parrafo", "cita"):
            out += [("> " if k == "cita" and not solo_texto else "") + _plano_runs(b[1]), ""]
        elif k == "lista":
            for n, (nivel, runs) in enumerate(b[2], 1):
                marca = "" if solo_texto else "  " * nivel + (f"{n}. " if b[1] else "- ")
                out.append(marca + _plano_runs(runs))
            out.append("")
        elif k == "tabla":
            out += [" | ".join(f) for f in b[1]] + [""]
        elif k == "codigo":
            out += [("" if solo_texto else "    ") + linea for linea in b[1].split("\n")] + [""]
        elif solo_texto:
            continue
        elif k == "salto":
            out += ["", "----", ""]
        elif k in ("hoja", "diapositiva"):
            out += ["", f"— {b[1]} —", ""]
    return CV._ordenar("\n".join(out))


def _resumen(bloques):
    return {"titulos": sum(1 for b in bloques if b[0] == "titulo"), "tablas": sum(1 for b in bloques if b[0] == "tabla"),
            "palabras": len(re.findall(r"\w+", _a_txt(bloques))), "diapositivas": len(_diapositivas(bloques))}


# ================================================================ 7. ESCRIBIR CADA FORMATO

_XML_MALO = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿\ud800-\udfff]")


def _x(s):
    """Texto seguro dentro de un XML (escapado y sin caracteres que el XML no admite)."""
    return _escape(_XML_MALO.sub("", str(s)), {'"': "&quot;"})


def _a_md(bloques, titulo=""):
    out = [f"# {titulo}", ""] if titulo else []

    def r(runs):
        marca = {"b": "**", "i": "*", "bi": "***", "c": "`"}
        return "".join(f"{marca[e]}{t_}{marca[e]}" if e in marca and t_.strip() else t_ for t_, e in runs)

    for b in bloques:
        k = b[0]
        if k == "titulo":
            out += ["#" * b[1] + " " + b[2], ""]
        elif k == "parrafo":
            out += [r(b[1]), ""]
        elif k == "cita":
            out += ["> " + _plano_runs(b[1]), ""]
        elif k == "lista":
            for n, (nivel, runs) in enumerate(b[2], 1):
                out.append("  " * nivel + (f"{n}. " if b[1] else "- ") + r(runs))
            out.append("")
        elif k == "tabla":
            filas = [[c.replace("|", "\\|") for c in f] for f in b[1]]
            ancho = max(len(f) for f in filas)
            filas = [f + [""] * (ancho - len(f)) for f in filas]
            out.append("| " + " | ".join(filas[0]) + " |")
            out.append("|" + "---|" * ancho)
            out += ["| " + " | ".join(f) + " |" for f in filas[1:]]
            out.append("")
        elif k == "codigo":
            out += ["```", b[1], "```", ""]
        elif k == "salto":
            out += ["---", ""]
        elif k == "hoja":
            out += [f"## Hoja: {b[1]}", ""]
        elif k == "diapositiva":
            out += ["---", ""]
    return ("\n".join(out).strip() + "\n").encode("utf-8")


def _tablas(bloques):
    """[(nombre o "", filas, cabecera)] de los bloques: el nombre sale de la «hoja» o del título de antes."""
    out, nombre = [], ""
    for b in bloques:
        if b[0] in ("hoja", "titulo"):
            nombre = b[1] if b[0] == "hoja" else b[2]
        elif b[0] == "tabla":
            out.append((nombre, b[1], b[2]))
            nombre = ""
    return out


def _celda_csv(c):
    """Una celda de CSV que no se pueda tomar por una fórmula al abrirla (=, +, -, @ al principio)."""
    if c[:1] in ("=", "+", "-", "@", "\t", "\r") and not re.fullmatch(r"[-+]?\d+([.,]\d+)?", c):
        return "'" + c
    return c


def _a_csv(bloques, titulo=""):
    tablas = _tablas(bloques)
    if not tablas:
        raise _no("sin_tabla", que="CSV")
    s = io.StringIO()
    w = csv.writer(s, delimiter=";", lineterminator="\r\n")
    for fila in tablas[0][1][:MAX_FILAS_CREAR]:
        w.writerow([_celda_csv(c) for c in fila])
    return ("﻿" + s.getvalue()).encode("utf-8")


_NUMERO = re.compile(r"-?(0|[1-9]\d{0,14})([.,]\d{0,9}[1-9])?")


def _nombre_hoja(nombre, usados, n, idioma):
    s = re.sub(r"[\[\]:*?/\\]", " ", str(nombre or "")).strip().strip("'")[:31].strip()
    if not s:
        s = f"{_t('hoja', idioma)} {n}"
    base, k = s, 2
    while s.lower() in usados:
        sufijo = f" ({k})"
        s = base[:31 - len(sufijo)] + sufijo
        k += 1
    usados.add(s.lower())
    return s


def _a_xlsx(bloques, titulo="", idioma="es"):
    """Una hoja de cálculo sencilla (zip + XML a mano): una hoja por tabla, números como números, la primera fila en
    negrita si es cabecera, sin fórmulas (todo texto es texto: nada se calcula al abrirlo)."""
    tablas = _tablas(bloques)
    if not tablas:
        raise _no("sin_tabla", que="xlsx")
    usados, hojas = set(), []
    for n, (nombre, filas, cabecera) in enumerate(tablas[:MAX_HOJAS], 1):
        hojas.append((_nombre_hoja(nombre, usados, n, idioma), filas[:MAX_FILAS_CREAR], cabecera))
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    nsr = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    cab = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    tipos = (cab + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
             '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
             '<Default Extension="xml" ContentType="application/xml"/>'
             '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
             '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
             + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                       for i in range(1, len(hojas) + 1)) + "</Types>")
    rels = (cab + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>")
    libro = (cab + f"<workbook {ns} {nsr}><sheets>"
             + "".join(f'<sheet name="{_x(h[0])}" sheetId="{i}" r:id="rId{i}"/>' for i, h in enumerate(hojas, 1))
             + "</sheets></workbook>")
    libro_rels = (cab + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                  + "".join(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
                            for i in range(1, len(hojas) + 1))
                  + f'<Relationship Id="rId{len(hojas) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
                  "</Relationships>")
    estilos = (cab + f"<styleSheet {ns}>"
               '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
               '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
               '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
               '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
               '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
               '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs>'
               '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')

    def letra(i):
        s = ""
        i += 1
        while i:
            i, r = divmod(i - 1, 26)
            s = chr(65 + r) + s
        return s

    def hoja_xml(filas, cabecera):
        anchos = {}
        for f in filas:
            for j, c in enumerate(f):
                anchos[j] = max(anchos.get(j, 0), len(c))
        cols = "".join(f'<col min="{j + 1}" max="{j + 1}" width="{min(60, max(8, w + 2))}" customWidth="1"/>'
                       for j, w in sorted(anchos.items()))
        filas_xml = []
        for i, f in enumerate(filas, 1):
            celdas = []
            for j, c in enumerate(f[:MAX_COLUMNAS]):
                if c == "":
                    continue
                ref = f"{letra(j)}{i}"
                negrita = ' s="1"' if cabecera and i == 1 else ""
                if _NUMERO.fullmatch(c):
                    celdas.append(f'<c r="{ref}"{negrita}><v>{c.replace(",", ".")}</v></c>')
                else:
                    celdas.append(f'<c r="{ref}"{negrita} t="inlineStr"><is><t xml:space="preserve">{_x(c[:32767])}</t></is></c>')
            filas_xml.append(f'<row r="{i}">{"".join(celdas)}</row>')
        return (cab + f"<worksheet {ns}>" + (f"<cols>{cols}</cols>" if cols else "")
                + f"<sheetData>{''.join(filas_xml)}</sheetData></worksheet>")

    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", tipos)
        z.writestr("_rels/.rels", rels)
        z.writestr("xl/workbook.xml", libro)
        z.writestr("xl/_rels/workbook.xml.rels", libro_rels)
        z.writestr("xl/styles.xml", estilos)
        for i, (_, filas, cabecera) in enumerate(hojas, 1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", hoja_xml(filas, cabecera))
    return b.getvalue()


def _a_docx(bloques, titulo="", idioma="es"):
    """Un Word con python-docx: títulos, párrafos con negrita y cursiva, listas (las numeradas empiezan en 1 cada vez),
    tablas con rejilla y cabecera en negrita, código en letra de máquina y saltos de página."""
    import docx
    from docx.shared import Pt
    doc = docx.Document()
    cp = doc.core_properties
    cp.author, cp.last_modified_by, cp.comments, cp.title = "", "", "", _XML_MALO.sub("", titulo)[:200]
    cp.created = cp.modified = datetime.now()

    def runs(p, rs):
        for texto, estilo in rs:
            r = p.add_run(_XML_MALO.sub("", texto))
            r.bold = "b" in estilo or None
            r.italic = "i" in estilo or None
            if estilo == "c":
                r.font.name = "Courier New"

    if titulo:
        doc.add_heading(_XML_MALO.sub("", titulo), 0)
    for b in bloques:
        k = b[0]
        if k == "titulo":
            doc.add_heading(_XML_MALO.sub("", b[2]), min(9, b[1]))
        elif k == "hoja":
            doc.add_heading(_XML_MALO.sub("", b[1]), 2)
        elif k == "parrafo":
            runs(doc.add_paragraph(), b[1])
        elif k == "cita":
            runs(doc.add_paragraph(style="Quote"), b[1])
        elif k == "lista":
            base = "List Number" if b[1] else "List Bullet"
            primero = True
            for nivel, rs in b[2]:
                p = doc.add_paragraph(style=base + (f" {nivel + 1}" if nivel else ""))
                runs(p, rs)
                if b[1] and primero and nivel == 0:
                    _docx_reiniciar(doc, p)
                primero = False
        elif k == "tabla":
            filas = b[1]
            ancho = max(len(f) for f in filas)
            tabla = doc.add_table(rows=len(filas), cols=ancho)
            tabla.style = "Table Grid"
            for i, f in enumerate(filas):
                for j in range(ancho):
                    celda = tabla.cell(i, j)
                    celda.text = _XML_MALO.sub("", f[j] if j < len(f) else "")
                    if i == 0 and b[2]:
                        for r in celda.paragraphs[0].runs:
                            r.bold = True
        elif k == "codigo":
            p = doc.add_paragraph(style="No Spacing")
            for n, linea in enumerate(b[1].split("\n")):
                r = p.add_run(_XML_MALO.sub("", linea))
                r.font.name = "Courier New"
                r.font.size = Pt(9)
                if n < b[1].count("\n"):
                    r.add_break()
        elif k in ("salto", "diapositiva"):
            doc.add_page_break()
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def _docx_reiniciar(doc, parrafo):
    """Que esta lista numerada empiece en 1 (python-docx sigue la cuenta de la lista anterior si no se le dice)."""
    try:
        from docx.oxml.ns import qn
        numeracion = doc.part.numbering_part.element
        estilo = doc.styles["List Number"].element
        num_id = estilo.pPr.numPr.numId.val
        abstracto = None
        for num in numeracion.findall(qn("w:num")):
            if num.get(qn("w:numId")) == str(num_id):
                abstracto = num.find(qn("w:abstractNumId")).get(qn("w:val"))
        if abstracto is None:
            return
        nuevo = numeracion.add_num(int(abstracto))
        nuevo.add_lvlOverride(ilvl=0).add_startOverride(1)
        numpr = parrafo._p.get_or_add_pPr().get_or_add_numPr()
        numpr.get_or_add_ilvl().val = 0
        numpr.get_or_add_numId().val = nuevo.numId
    except Exception:  # noqa: BLE001  (si no se puede, la lista sigue la cuenta: no es grave)
        return


def _a_odt(bloques, titulo="", idioma="es"):
    """Un documento de texto OpenDocument escrito a mano (zip + XML): títulos, párrafos con negrita y cursiva, listas,
    tablas con borde, código en letra de máquina y saltos de página."""
    def texto(s):
        s = _XML_MALO.sub("", s)
        partes = []
        delante = len(s) - len(s.lstrip(" "))
        if delante:                          # (los espacios del principio, como text:s: si no, se pierden)
            partes.append(f'<text:s text:c="{delante}"/>')
            s = s[delante:]
        for trozo in re.split(r"(\t|\n| {2,})", s):
            if trozo == "\t":
                partes.append("<text:tab/>")
            elif trozo == "\n":
                partes.append("<text:line-break/>")
            elif trozo.startswith("  "):
                partes.append(f' <text:s text:c="{len(trozo) - 1}"/>')
            else:
                partes.append(_x(trozo))
        return "".join(partes)

    def runs(rs):
        nombres = {"b": "T1", "i": "T2", "bi": "T3", "c": "T4"}
        return "".join(f'<text:span text:style-name="{nombres[e]}">{texto(t_)}</text:span>' if e in nombres else texto(t_)
                       for t_, e in rs)

    cuerpo, n_tabla, saltar = [], 0, False
    if titulo:
        cuerpo.append(f'<text:h text:style-name="Title" text:outline-level="1">{texto(titulo)}</text:h>')
    for b in bloques:
        k = b[0]
        if k in ("salto", "diapositiva"):
            saltar = True
            continue
        pendiente, saltar = saltar, False
        if pendiente and not (k == "parrafo" or (k == "titulo" and b[1] == 1)):
            cuerpo.append('<text:p text:style-name="P_salto"/>')           # (un párrafo vacío que salta de página)
        if k in ("titulo", "hoja"):
            nivel = min(3, b[1]) if k == "titulo" else 2
            estilo = "H1_salto" if pendiente and nivel == 1 else f"Heading_20_{nivel}"
            cuerpo.append(f'<text:h text:style-name="{estilo}" text:outline-level="{nivel}">'
                          f'{texto(b[2] if k == "titulo" else b[1])}</text:h>')
        elif k == "parrafo":
            cuerpo.append(f'<text:p text:style-name="{"P_salto" if pendiente else "Standard"}">{runs(b[1])}</text:p>')
        elif k == "cita":
            cuerpo.append(f'<text:p text:style-name="Cita">{runs(b[1])}</text:p>')
        elif k == "lista":
            estilo = "L2" if b[1] else "L1"
            xml, nivel_actual = [f'<text:list text:style-name="{estilo}">'], 0
            for nivel, rs in b[2]:
                while nivel_actual < nivel:
                    xml.append("<text:list-item><text:list>")
                    nivel_actual += 1
                while nivel_actual > nivel:
                    xml.append("</text:list></text:list-item>")
                    nivel_actual -= 1
                xml.append(f'<text:list-item><text:p text:style-name="Lista">{runs(rs)}</text:p></text:list-item>')
            while nivel_actual > 0:
                xml.append("</text:list></text:list-item>")
                nivel_actual -= 1
            xml.append("</text:list>")
            cuerpo.append("".join(xml))
        elif k == "tabla":
            n_tabla += 1
            filas = b[1]
            ancho = max(len(f) for f in filas)
            xml = [f'<table:table table:name="Tabla{n_tabla}" table:style-name="Tabla">'
                   f'<table:table-column table:number-columns-repeated="{ancho}"/>']
            for i, f in enumerate(filas):
                estilo = "Cabecera" if i == 0 and b[2] else "Celda_20_texto"
                xml.append("<table:table-row>" + "".join(
                    f'<table:table-cell table:style-name="Celda" office:value-type="string">'
                    f'<text:p text:style-name="{estilo}">{texto(f[j] if j < len(f) else "")}</text:p></table:table-cell>'
                    for j in range(ancho)) + "</table:table-row>")
            xml.append("</table:table>")
            cuerpo.append("".join(xml))
        elif k == "codigo":
            for linea in b[1].split("\n"):
                cuerpo.append(f'<text:p text:style-name="Codigo">{texto(linea)}</text:p>')
    ns = ('xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
          'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
          'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
          'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
          'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" '
          'xmlns:meta="urn:oasis:names:tc:opendocument:xmlns:meta:1.0" '
          'xmlns:dc="http://purl.org/dc/elements/1.1/" office:version="1.2"')
    cab = '<?xml version="1.0" encoding="UTF-8"?>\n'
    negrita = 'fo:font-weight="bold" style:font-weight-asian="bold" style:font-weight-complex="bold"'
    cursiva = 'fo:font-style="italic" style:font-style-asian="italic" style:font-style-complex="italic"'
    sangria = ('<style:list-level-properties text:list-level-position-and-space-mode="label-alignment">'
               '<style:list-level-label-alignment text:label-followed-by="listtab" text:list-tab-stop-position="{m}cm" '
               'fo:text-indent="-0.6cm" fo:margin-left="{m}cm"/></style:list-level-properties>')
    vinetas = "".join(f'<text:list-level-style-bullet text:level="{n}" text:bullet-char="{c}">'
                      + sangria.format(m=round(0.6 + 0.6 * n, 1)) + "</text:list-level-style-bullet>"
                      for n, c in ((1, "•"), (2, "◦"), (3, "▪")))
    numeros = "".join(f'<text:list-level-style-number text:level="{n}" style:num-suffix="." style:num-format="1">'
                      + sangria.format(m=round(0.6 + 0.6 * n, 1)) + "</text:list-level-style-number>" for n in (1, 2, 3))
    automaticos = (
        "<office:automatic-styles>"
        f'<style:style style:name="T1" style:family="text"><style:text-properties {negrita}/></style:style>'
        f'<style:style style:name="T2" style:family="text"><style:text-properties {cursiva}/></style:style>'
        f'<style:style style:name="T3" style:family="text"><style:text-properties {negrita} {cursiva}/></style:style>'
        '<style:style style:name="T4" style:family="text"><style:text-properties style:font-name="Liberation Mono" fo:font-family="\'Liberation Mono\'"/></style:style>'
        '<style:style style:name="P_salto" style:family="paragraph" style:parent-style-name="Standard"><style:paragraph-properties fo:break-before="page"/></style:style>'
        '<style:style style:name="H1_salto" style:family="paragraph" style:parent-style-name="Heading_20_1"><style:paragraph-properties fo:break-before="page"/></style:style>'
        '<style:style style:name="Tabla" style:family="table"><style:table-properties style:width="17cm" table:align="margins"/></style:style>'
        '<style:style style:name="Celda" style:family="table-cell"><style:table-cell-properties fo:padding="0.1cm" fo:border="0.5pt solid #000000"/></style:style>'
        f'<text:list-style style:name="L1">{vinetas}</text:list-style>'
        f'<text:list-style style:name="L2">{numeros}</text:list-style>'
        "</office:automatic-styles>")
    contenido = (cab + f"<office:document-content {ns}>{automaticos}<office:body><office:text>"
                 + "".join(cuerpo) + "</office:text></office:body></office:document-content>")

    def p_estilo(nombre, visible, propiedades="", texto_prop="", padre="Standard"):
        return (f'<style:style style:name="{nombre}" style:display-name="{visible}" style:family="paragraph" '
                f'style:parent-style-name="{padre}">' + (f"<style:paragraph-properties {propiedades}/>" if propiedades else "")
                + (f"<style:text-properties {texto_prop}/>" if texto_prop else "") + "</style:style>")

    estilos = (cab + f"<office:document-styles {ns}><office:styles>"
               '<style:default-style style:family="paragraph"><style:paragraph-properties fo:margin-bottom="0.2cm"/>'
               '<style:text-properties style:font-name="Liberation Sans" fo:font-family="\'Liberation Sans\'" fo:font-size="11pt"/></style:default-style>'
               '<style:style style:name="Standard" style:family="paragraph" style:class="text"/>'
               + p_estilo("Title", "Title", 'fo:margin-bottom="0.4cm"', f'fo:font-size="22pt" {negrita}')
               + p_estilo("Heading_20_1", "Heading 1", 'fo:margin-top="0.5cm" fo:margin-bottom="0.2cm" fo:keep-with-next="always"', f'fo:font-size="17pt" {negrita}')
               + p_estilo("Heading_20_2", "Heading 2", 'fo:margin-top="0.4cm" fo:margin-bottom="0.2cm" fo:keep-with-next="always"', f'fo:font-size="14pt" {negrita}')
               + p_estilo("Heading_20_3", "Heading 3", 'fo:margin-top="0.3cm" fo:margin-bottom="0.15cm" fo:keep-with-next="always"', f'fo:font-size="12pt" {negrita}')
               + p_estilo("Lista", "List Contents", 'fo:margin-bottom="0.1cm"')
               + p_estilo("Cita", "Quotations", 'fo:margin-left="1cm"', cursiva)
               + p_estilo("Codigo", "Preformatted Text", 'fo:margin-bottom="0cm"', 'style:font-name="Liberation Mono" fo:font-family="\'Liberation Mono\'" fo:font-size="9pt"')
               + p_estilo("Celda_20_texto", "Table Contents", 'fo:margin-bottom="0cm"')
               + p_estilo("Cabecera", "Table Heading", 'fo:margin-bottom="0cm"', negrita)
               + "</office:styles><office:automatic-styles>"
               '<style:page-layout style:name="pm1"><style:page-layout-properties fo:page-width="21cm" fo:page-height="29.7cm" '
               'fo:margin-top="2cm" fo:margin-bottom="2cm" fo:margin-left="2cm" fo:margin-right="2cm"/></style:page-layout>'
               '</office:automatic-styles><office:master-styles><style:master-page style:name="Standard" style:page-layout-name="pm1"/>'
               "</office:master-styles></office:document-styles>")
    meta = (cab + f"<office:document-meta {ns}><office:meta><meta:generator>Scripts ASIX</meta:generator>"
            + (f"<dc:title>{_x(titulo[:200])}</dc:title>" if titulo else "")
            + f"<meta:creation-date>{datetime.now().strftime('%Y-%m-%dT%H:%M:%S')}</meta:creation-date>"
            "</office:meta></office:document-meta>")
    manifiesto = (cab + '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.2">'
                  '<manifest:file-entry manifest:full-path="/" manifest:version="1.2" manifest:media-type="application/vnd.oasis.opendocument.text"/>'
                  '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>'
                  '<manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>'
                  '<manifest:file-entry manifest:full-path="meta.xml" manifest:media-type="text/xml"/>'
                  "</manifest:manifest>")
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/vnd.oasis.opendocument.text", compress_type=zipfile.ZIP_STORED)
        z.writestr("content.xml", contenido)
        z.writestr("styles.xml", estilos)
        z.writestr("meta.xml", meta)
        z.writestr("META-INF/manifest.xml", manifiesto)
    return b.getvalue()


def _a_txt_bytes(bloques, titulo="", idioma="es"):
    texto = _a_txt(([("titulo", 1, titulo)] if titulo else []) + list(bloques))
    return (texto + "\n").encode("utf-8")


# ================================================================ 8. EL ESCRITOR PROPIO DE PDF

# Anchos de letra de Helvetica y Helvetica-Bold (las fuentes de serie de todo lector de PDF), en milésimas, para la
# codificación WinAnsi (cp1252): de 32 a 126, de 160 a 255 y los especiales de 128 a 159.
_W_REG = [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556, 556,
          556, 556, 556, 556, 278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667,
          556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556,
          556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722,
          500, 500, 500, 334, 260, 334, 584]
_W_NEG = [278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556, 556,
          556, 556, 556, 556, 333, 333, 584, 584, 584, 611, 975, 722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722,
          611, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 333, 278, 333, 584, 556, 333, 556,
          611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611, 611, 611, 389, 556, 333, 611, 556, 778,
          556, 556, 500, 389, 280, 389, 584]
_W_REG_L = [278, 333, 556, 556, 556, 556, 260, 556, 333, 737, 370, 556, 584, 333, 737, 333, 400, 584, 333, 333, 333, 556,
            537, 278, 333, 333, 365, 556, 834, 834, 834, 611] + [667] * 6 + [1000, 722] + [667] * 4 + [278] * 4 + \
           [722, 722] + [778] * 5 + [584, 778] + [722] * 4 + [667, 667, 611] + [556] * 6 + [889, 500] + [556] * 4 + \
           [278] * 4 + [556, 556] + [556] * 5 + [584, 611] + [556] * 4 + [500, 556, 500]
_W_NEG_L = [278, 333, 556, 556, 556, 556, 280, 556, 333, 737, 370, 556, 584, 333, 737, 333, 400, 584, 333, 333, 333, 611,
            556, 278, 333, 333, 365, 556, 834, 834, 834, 611] + [722] * 6 + [1000, 722] + [667] * 4 + [278] * 4 + \
           [722, 722] + [778] * 5 + [584, 778] + [722] * 4 + [667, 667, 611] + [556] * 6 + [889, 556] + [556] * 4 + \
           [278] * 4 + [611, 611] + [611] * 5 + [584, 611] + [611] * 4 + [556, 611, 556]
_W_ESP = {0x80: (556, 556), 0x82: (222, 278), 0x83: (556, 556), 0x84: (333, 500), 0x85: (1000, 1000), 0x86: (556, 556),
          0x87: (556, 556), 0x88: (333, 333), 0x89: (1000, 1000), 0x8A: (667, 667), 0x8B: (333, 333), 0x8C: (1000, 1000),
          0x8E: (611, 611), 0x91: (222, 278), 0x92: (222, 278), 0x93: (333, 500), 0x94: (333, 500), 0x95: (350, 350),
          0x96: (556, 556), 0x97: (1000, 1000), 0x98: (333, 333), 0x99: (1000, 1000), 0x9A: (500, 556), 0x9B: (333, 333),
          0x9C: (944, 944), 0x9E: (500, 500), 0x9F: (667, 667)}
_FUENTES = {"": "F1", "b": "F2", "i": "F3", "bi": "F5", "c": "F4"}
_BASES = {"F1": "Helvetica", "F2": "Helvetica-Bold", "F3": "Helvetica-Oblique", "F4": "Courier", "F5": "Helvetica-BoldOblique"}
_CAMBIOS = {"ŀ": "l·", "Ŀ": "L·", "→": "->", "←": "<-", "⇒": "=>", "≤": "<=", "≥": ">=", "≠": "!=", "−": "-", "‐": "-",
            "‑": "-", "✓": "v", "✔": "v", "✗": "x", "✘": "x", "◦": "-", "▪": "-", "·": "·", " ": " ", " ": " ",
            " ": " ", "\t": "    ", "​": ""}


def _a_winansi(s):
    """(bytes en cp1252, cuántas letras no caben y salen como «?»)."""
    s = unicodedata.normalize("NFC", "".join(_CAMBIOS.get(c, c) for c in str(s)))
    s = re.sub(r"[\x00-\x1f\x7f]", " ", s)
    malas = 0
    out = bytearray()
    for c in s:
        try:
            out += c.encode("cp1252")
        except UnicodeEncodeError:
            base = unicodedata.normalize("NFKD", c).encode("ascii", "ignore")
            if base:
                out += base[:1]
            else:
                out += b"?"
            malas += 1
    return bytes(out), malas


def _ancho(b, estilo, tam):
    if estilo == "c":
        return len(b) * 600 * tam / 1000
    neg = "b" in estilo
    total = 0
    for x in b:
        if 32 <= x <= 126:
            total += (_W_NEG if neg else _W_REG)[x - 32]
        elif 160 <= x <= 255:
            total += (_W_NEG_L if neg else _W_REG_L)[x - 160]
        else:
            total += _W_ESP.get(x, (556, 556))[1 if neg else 0]
    return total * tam / 1000 * 1.03          # (un 3 % de holgura: nunca se sale del margen)


def _cabe(b, estilo, tam, sitio):
    """Cuántos bytes del principio de `b` caben en `sitio` (al menos uno, para avanzar siempre)."""
    total = 0.0
    for i in range(len(b)):
        total += _ancho(b[i:i + 1], estilo, tam)
        if total > sitio:
            return max(1, i)
    return max(1, len(b))


def _cadena(b):
    """Una cadena de PDF: ( ) y \\ escapados, y lo que no es ASCII imprimible en octal."""
    out = bytearray(b"(")
    for x in b:
        if x in (0x28, 0x29, 0x5C):
            out += b"\\" + bytes([x])
        elif 32 <= x <= 126:
            out.append(x)
        else:
            out += b"\\%03o" % x
    return bytes(out + b")")


class _Lienzo:
    """Las páginas de un PDF sencillo, que se van llenando de arriba abajo."""

    def __init__(self, ancho, alto, margen, idioma="es"):
        self.ancho, self.alto, self.margen, self.idioma = ancho, alto, margen, idioma
        self.paginas, self.malas = [], 0
        self.nueva()

    @property
    def util(self):
        return self.ancho - 2 * self.margen

    def nueva(self):
        if len(self.paginas) >= MAX_PAGINAS_PDF:
            raise _no("muchas_paginas", n=MAX_PAGINAS_PDF)
        self.ops = []
        self.paginas.append(self.ops)
        self.y = self.alto - self.margen
        self.vacia = True

    def sitio(self, alto):
        if self.y - alto < self.margen + 14 and not self.vacia:
            self.nueva()

    def texto(self, x, y, trozos, tam):
        partes = [b"BT"]
        actual = None
        primero = True
        for b, estilo in trozos:
            f = _FUENTES.get(estilo, "F1")
            if f != actual:
                partes.append(b"/%s %.1f Tf" % (f.encode(), tam))
                actual = f
            if primero:
                partes.append(b"%.2f %.2f Td" % (x, y))
                primero = False
            partes.append(_cadena(b) + b" Tj")
        partes.append(b"ET")
        self.ops.append(b" ".join(partes))
        self.vacia = False

    def raya(self, x1, y1, x2, y2, grosor=0.5):
        self.ops.append(b"%.2f w %.2f %.2f m %.2f %.2f l S" % (grosor, x1, y1, x2, y2))

    def caja(self, x, y, w, h, gris=0.92):
        self.ops.append(b"%.2f g %.2f %.2f %.2f %.2f re f 0 g" % (gris, x, y, w, h))

    def partir(self, runs, tam, ancho):
        """Los trozos (runs) en renglones que caben en `ancho`: [[(bytes, estilo)…]…]."""
        palabras = []
        for texto, estilo in runs:
            b, malas = _a_winansi(texto)
            self.malas += malas
            for m in re.finditer(rb"\S+\s*|\s+", b):
                palabras.append((m.group(0), estilo))
        renglones, actual, usado = [], [], 0.0
        for palabra, estilo in palabras:
            limpia = palabra.rstrip()
            if usado + _ancho(limpia, estilo, tam) > ancho and actual:
                renglones.append(actual)
                actual, usado = [], 0.0
                if not limpia:
                    continue
            espacio = palabra[len(limpia):]
            while _ancho(limpia, estilo, tam) > ancho - usado:   # más larga que el renglón entero: a trozos
                corte = _cabe(limpia, estilo, tam, ancho - usado)
                actual.append((limpia[:corte], estilo))
                renglones.append(actual)
                actual, usado = [], 0.0
                limpia = limpia[corte:]
            palabra = limpia + espacio
            if palabra:
                actual.append((palabra, estilo))
                usado += _ancho(palabra, estilo, tam)
        if actual:
            renglones.append(actual)
        out = []
        for r in renglones:
            juntos = []
            for b, e in r:
                if juntos and juntos[-1][1] == e:
                    juntos[-1] = (juntos[-1][0] + b, e)
                else:
                    juntos.append((b, e))
            if juntos:
                juntos[-1] = (juntos[-1][0].rstrip(), juntos[-1][1])
            out.append(juntos)
        return out or [[]]

    def parrafo(self, runs, tam, x=None, sangria=0.0, despues=None, marca=None):
        x = self.margen if x is None else x
        interlinea = tam * 1.35
        renglones = self.partir(runs, tam, self.ancho - self.margen - x - sangria)
        for n, r in enumerate(renglones):
            self.sitio(interlinea)
            self.y -= interlinea
            if n == 0 and marca:
                self.texto(x, self.y + tam * 0.3, [marca], tam)
            if r:
                self.texto(x + sangria, self.y + tam * 0.3, r, tam)
        self.y -= tam * 0.5 if despues is None else despues

    def tabla(self, filas, cabecera, tam):
        ancho_total = self.util
        n = max(len(f) for f in filas)
        filas = [f + [""] * (n - len(f)) for f in filas]
        natural = [max(_ancho(_a_winansi(f[j])[0], "b" if cabecera and i == 0 else "", tam)
                       for i, f in enumerate(filas)) + 8 for j in range(n)]
        if sum(natural) > ancho_total:
            minimo = min(60.0, ancho_total / n)
            fijo = [w for w in natural if w <= minimo]
            resto = ancho_total - sum(fijo)
            grandes = sum(w for w in natural if w > minimo) or 1
            natural = [w if w <= minimo else max(minimo, resto * w / grandes) for w in natural]
            escala = ancho_total / sum(natural)
            natural = [w * escala for w in natural]
        interlinea = tam * 1.3

        def fila_alto(f, negrita):
            partidas = [self.partir([(c, "b" if negrita else "")], tam, natural[j] - 8)[:30] for j, c in enumerate(f)]
            return partidas, max(len(p) for p in partidas) * interlinea + 6

        def pintar(f, negrita):
            partidas, alto = fila_alto(f, negrita)
            if self.y - alto < self.margen + 14 and not self.vacia:
                self.nueva()
                if cabecera and not negrita:
                    pintar(filas[0], True)
            arriba = self.y
            if negrita:
                self.caja(self.margen, arriba - alto, sum(natural), alto)
            x = self.margen
            for j, renglones in enumerate(partidas):
                y = arriba - 3
                for r in renglones:
                    y -= interlinea
                    if r:
                        self.texto(x + 4, y + tam * 0.3, r, tam)
                x += natural[j]
            abajo = arriba - alto
            self.raya(self.margen, arriba, self.margen + sum(natural), arriba)
            self.raya(self.margen, abajo, self.margen + sum(natural), abajo)
            x = self.margen
            for w in [0.0] + natural:
                x += w
                self.raya(x, arriba, x, abajo)
            self.y = abajo

        for i, f in enumerate(filas):
            pintar(f, cabecera and i == 0)
        self.y -= tam

    def bloques(self, bloques, base=11.0):
        tams = {1: base * 1.65, 2: base * 1.35, 3: base * 1.18}
        for b in bloques:
            k = b[0]
            if k in ("titulo", "hoja"):
                nivel = b[1] if k == "titulo" else 2
                tam = tams.get(nivel, base * 1.08)
                self.y -= tam * 0.6
                self.sitio(tam * 1.4 + base * 3)                 # (un título no se queda solo al pie)
                self.parrafo([(b[2] if k == "titulo" else b[1], "b")], tam, despues=tam * 0.35)
            elif k == "parrafo":
                self.parrafo(b[1], base)
            elif k == "cita":
                self.parrafo([(t_, "i") for t_, _ in b[1]], base, x=self.margen + 20)
            elif k == "lista":
                for n, (nivel, runs) in enumerate(b[2], 1):
                    x = self.margen + 18 * nivel
                    marca = (f"{n}.".encode(), "") if b[1] else (b"\x95", "")
                    self.parrafo(runs, base, x=x, sangria=base * (2.1 if b[1] else 1.4), despues=base * 0.15, marca=marca)
                self.y -= base * 0.4
            elif k == "tabla":
                self.tabla(b[1], b[2], base * 0.9)
            elif k == "codigo":
                tam = base * 0.82
                por_renglon = max(10, int((self.util - 10) / (tam * 0.6)))
                for linea in b[1].split("\n"):
                    trozos = [linea[i:i + por_renglon] for i in range(0, max(1, len(linea)), por_renglon)] or [""]
                    for trozo in trozos:
                        self.sitio(tam * 1.25)
                        self.y -= tam * 1.25
                        bb, malas = _a_winansi(trozo)
                        self.malas += malas
                        if bb.strip():
                            self.texto(self.margen + 10, self.y + tam * 0.3, [(bb, "c")], tam)
                self.y -= base * 0.5
            elif k in ("salto", "diapositiva"):
                if not self.vacia:
                    self.nueva()

    def pdf(self, titulo=""):
        """El archivo PDF entero (con número de página al pie)."""
        total = len(self.paginas)
        for n, ops in enumerate(self.paginas, 1):
            pie = f"{n} / {total}".encode()
            x = (self.ancho - _ancho(pie, "", 9)) / 2
            ops.append(b"BT /F1 9.0 Tf %.2f %.2f Td %s Tj ET" % (x, self.margen / 2, _cadena(pie)))
        objetos = [b"<< /Type /Catalog /Pages 2 0 R >>", None]
        for f in ("F1", "F2", "F3", "F4", "F5"):
            objetos.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /%s /Encoding /WinAnsiEncoding >>" % _BASES[f].encode())
        info = b"<< /Producer (Scripts ASIX) /CreationDate (D:%s)" % datetime.now().strftime("%Y%m%d%H%M%S").encode()
        if titulo:
            info += b" /Title <FEFF" + titulo[:200].encode("utf-16-be").hex().upper().encode() + b">"
        objetos.append(info + b" >>")
        fuentes = b"<< " + b" ".join(b"/%s %d 0 R" % (f.encode(), 3 + i) for i, f in enumerate(("F1", "F2", "F3", "F4", "F5"))) + b" >>"
        hijos = []
        for ops in self.paginas:
            n_pagina = len(objetos) + 1
            hijos.append(n_pagina)
            objetos.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] /Resources << /Font %s >> /Contents %d 0 R >>"
                           % (self.ancho, self.alto, fuentes, n_pagina + 1))
            flujo = zlib.compress(b"\n".join(ops), 6)
            objetos.append(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(flujo) + flujo + b"\nendstream")
        objetos[1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R" % h for h in hijos), len(hijos))
        out = io.BytesIO()
        out.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        posiciones = []
        for i, o in enumerate(objetos, 1):
            posiciones.append(out.tell())
            out.write(b"%d 0 obj\n" % i + o + b"\nendobj\n")
        xref = out.tell()
        out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objetos) + 1))
        for p in posiciones:
            out.write(b"%010d 00000 n \n" % p)
        out.write(b"trailer\n<< /Size %d /Root 1 0 R /Info 8 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objetos) + 1, xref))
        return out.getvalue()


def _a_pdf(bloques, titulo="", idioma="es"):
    lienzo = _Lienzo(595, 842, 56, idioma)
    if titulo:
        lienzo.parrafo([(titulo, "b")], 20, despues=14)
    lienzo.bloques(bloques)
    return lienzo.pdf(titulo), lienzo.malas


def _diapositivas(bloques):
    """Los bloques partidos en diapositivas: por «---» (o «— Diapositiva —» de una presentación leída) y, si no hay
    ninguno, por cada título de nivel 1 o 2."""
    if any(b[0] in ("salto", "diapositiva") for b in bloques):
        partes, actual = [], []
        for b in bloques:
            if b[0] in ("salto", "diapositiva"):
                if actual:
                    partes.append(actual)
                actual = []
            else:
                actual.append(b)
        if actual:
            partes.append(actual)
        return partes
    partes, actual = [], []
    for b in bloques:
        if b[0] == "titulo" and b[1] <= 2 and actual:
            partes.append(actual)
            actual = []
        actual.append(b)
    if actual:
        partes.append(actual)
    return partes


def _a_diapositivas(bloques, titulo="", idioma="es"):
    """Una presentación como PDF apaisado: una página por diapositiva, con el título grande y el resto en letra de
    proyectar. Si una diapositiva no cabe, sigue en la página siguiente."""
    lienzo = _Lienzo(842, 595, 50, idioma)
    partes = _diapositivas(bloques)
    if titulo:
        lienzo.y = lienzo.alto / 2 + 40
        lienzo.parrafo([(titulo, "b")], 34)
        if partes:
            lienzo.nueva()
    for n, parte in enumerate(partes[:MAX_DIAPOSITIVAS]):
        if n:
            lienzo.nueva()
        cabeza = parte[0][2] if parte and parte[0][0] == "titulo" else ""
        cuerpo = parte[1:] if cabeza else parte
        if cabeza:
            lienzo.parrafo([(cabeza, "b")], 28, despues=16)
        lienzo.bloques(cuerpo, base=18.0)          # (lo que no cabe sigue en la página siguiente)
    return lienzo.pdf(titulo), lienzo.malas


def _texto_pdf_propio(datos):
    """El texto de un PDF hecho por el escritor propio (para comprobarlo sin programas de fuera): mira que el índice
    (xref) apunta a los objetos, descomprime el contenido de cada página en su orden y saca las cadenas. Devuelve None
    si el PDF no es como lo escribe el escritor propio."""
    if not datos.startswith(b"%PDF-1.4"):
        return None
    m = re.search(rb"startxref\s+(\d+)\s+%%EOF\s*$", datos[-200:])
    if not m:
        return None
    xref = int(m.group(1))
    if datos[xref:xref + 4] != b"xref":
        return None
    cab = re.match(rb"xref\s+0 (\d+)\s+", datos[xref:xref + 40])
    if not cab:
        return None
    n = int(cab.group(1))
    tabla = datos[xref + cab.end():xref + cab.end() + 20 * n]
    pos = [int(tabla[i * 20:i * 20 + 10]) for i in range(n)]
    objetos = {}
    for i in range(1, n):
        if not datos.startswith(b"%d 0 obj\n" % i, pos[i]):
            return None
        fin = datos.find(b"\nendobj\n", pos[i])
        objetos[i] = datos[pos[i]:fin]
    paginas = re.search(rb"/Kids \[([^\]]*)\]", objetos.get(2, b""))
    if not paginas:
        return None
    lineas = []
    for ref in re.findall(rb"(\d+) 0 R", paginas.group(1)):
        pagina = objetos.get(int(ref), b"")
        c = re.search(rb"/Contents (\d+) 0 R", pagina)
        flujo = objetos.get(int(c.group(1)), b"") if c else b""
        m2 = re.search(rb"/Length (\d+) /Filter /FlateDecode >>\nstream\n", flujo)
        if not m2:
            return None
        try:
            ops = zlib.decompressobj().decompress(flujo[m2.end():m2.end() + int(m2.group(1))], 50 * 1024 * 1024)
        except zlib.error:
            return None
        for bt in ops.split(b"\n"):              # (el escritor pone cada BT … ET en su renglón)
            if not (bt.startswith(b"BT ") and bt.endswith(b" ET")):
                continue
            cadenas = re.findall(rb"\(((?:\\[0-7]{3}|\\.|[^\\()])*)\) Tj", bt)
            linea = b"".join(re.sub(rb"\\([0-7]{3}|.)", lambda x: bytes([int(x.group(1), 8)]) if len(x.group(1)) == 3
                                    else x.group(1), c_) for c_ in cadenas)
            lineas.append(linea.decode("cp1252", "replace"))
        lineas.append("\f")
    return "\n".join(lineas)


# ================================================================ 9. COMPROBAR LO ESCRITO

def _alfanum(s):
    return "".join(c for c in unicodedata.normalize("NFKC", str(s)).casefold() if c.isalnum())


def _subsecuencia(esperado, leido):
    """¿Están todas las letras y números de lo esperado, en orden, dentro de lo leído? (lo leído puede tener de más:
    números de página, viñetas, separadores…)."""
    it = iter(leido)
    return all(c in it for c in esperado)


def _parecido(esperado, leido):
    """De 0 a 1: cuántas palabras de lo esperado salen en lo leído (para lo que convierte LibreOffice)."""
    from collections import Counter
    a = Counter(re.findall(r"\w+", unicodedata.normalize("NFKC", esperado).casefold()))
    b = Counter(re.findall(r"\w+", unicodedata.normalize("NFKC", leido).casefold()))
    total = sum(a.values())
    return 1.0 if not total else sum(min(v, b[k]) for k, v in a.items()) / total


def _esperado(bloques, titulo, formato):
    """El texto que tiene que salir al volver a leer lo escrito."""
    if formato in TABLAS_SOLO:
        tablas = _tablas(bloques)
        filas = tablas[0][1] if formato == "csv" else [f for t_ in tablas[:MAX_HOJAS] for f in t_[1]]
        return "\n".join(" ".join(f) for f in filas)
    texto = _a_txt(([("titulo", 1, titulo)] if titulo else []) + list(bloques), solo_texto=True)
    if formato in ("pdf", "diapositivas"):
        texto = _a_winansi(texto)[0].decode("cp1252")
    return texto


def _releer(ruta, formato, ctx):
    """Vuelve a leer desde el disco lo que se acaba de escribir: (texto, cómo se ha leído)."""
    ruta2, fallo = B.resolver(ruta.real, "leer", ctx)
    if fallo:
        return "", ""
    datos, _ = B.leer_bytes(ruta2, TOPE_SALIDA)
    if formato in ("pdf", "diapositivas"):
        if B.programa("pdftotext"):
            with _Trabajo() as tr:
                copia = tr.poner("leer.pdf", datos)
                try:
                    return _pdftotext(copia, ctx, ruta.vista, crudo=True), "pdftotext"
                except B.NoSePuede:
                    return "", "pdftotext"
        return _texto_pdf_propio(datos) or "", "propio"
    lector = {"docx": _leer_docx, "odt": _leer_odt, "xlsx": _leer_xlsx, "csv": _leer_csv, "ods": _leer_ods,
              "pptx": _leer_pptx, "odp": _leer_odp}.get(formato)
    try:
        if lector:
            return lector(datos, ruta.vista, False).texto, formato
        return CV._plano(datos), formato
    except (B.NoSePuede, ValueError):
        return "", formato


# ================================================================ 10. EL CATÁLOGO

OPS = {
    "leer": {"nivel": 0, "args": ("ruta", "desde", "pagina"), "segundos": 40},
    "formatos": {"nivel": 0, "args": (), "segundos": 2},
    "crear": {"nivel": 1, "args": ("ruta", "formato", "contenido", "titulo", "reemplazar"), "segundos": 40},
    "convertir": {"nivel": 1, "args": ("ruta", "a", "destino", "con_formato", "reemplazar"), "segundos": 180},
    "juntar_pdf": {"nivel": 1, "args": ("rutas", "destino"), "segundos": 90},
    "sacar_paginas": {"nivel": 1, "args": ("ruta", "paginas", "destino"), "segundos": 90},
    "separar_pdf": {"nivel": 1, "args": ("ruta", "destino"), "segundos": 120},
}

ESCRITORES = {"docx": _a_docx, "odt": _a_odt, "md": lambda b, t_="", i="es": _a_md(b, t_), "txt": _a_txt_bytes,
              "csv": lambda b, t_="", i="es": _a_csv(b, t_), "xlsx": _a_xlsx}


def _si(v):
    if isinstance(v, bool):
        return v
    return _plegar(v) in ("si", "yes", "true", "1", "vale", "ok", "s", "y")


def _formato(v):
    return ALIAS.get(_plegar(v), "") if isinstance(v, str) and v.strip() else ""


def _ruta_texto(v, nombre="ruta"):
    if v is not None and not isinstance(v, str):
        return None, f"«{nombre}» tiene que ser un texto: una referencia como «a3» o una ruta como «~/Documentos/x.docx»"
    if not isinstance(v, str) or not v.strip():
        return None, f"falta «{nombre}» (una ruta como «~/Documentos/x.docx» o una referencia como «a3»)"
    if len(v) > B.MAX_RUTA:
        return None, f"«{nombre}» es demasiado larga"
    return v.strip(), None


def _vista_de(entrada, ctx):
    """Cómo se enseña en la tarjeta lo que ha pedido el modelo (el programa la saca de su tabla si es una referencia)."""
    if B.es_ref(entrada):
        e = ctx.refs.ver(entrada) if getattr(ctx, "refs", None) is not None else None
        return e["vista"] if e else entrada
    s = entrada.strip()
    if os.path.isabs(s):
        return B.vista(os.path.normpath(s))
    return B.limpiar(s, 160, lineas=False)


_DE_DOCUMENTO = set(EXTENSION.values()) | set(ANTIGUOS)


def _con_extension(ruta, formato, nombre="la ruta"):
    """(ruta con la extensión del formato, None) o (None, motivo): «apuntes» -> «apuntes.docx»; «notas.pdf» con formato
    docx -> motivo (no se cambia en silencio lo que se ha pedido); «datos.json» como texto se deja."""
    ext = EXTENSION[formato]
    actual = os.path.splitext(ruta)[1].lower().lstrip(".")
    if actual == ext or (formato in ("txt", "md") and TEXTO_EXT.get(actual) == formato) or (formato == "txt" and actual in TEXTO_EXT):
        return ruta, None
    if actual in _DE_DOCUMENTO or actual in TEXTO_EXT:
        return None, f"{nombre} acaba en .{actual} pero el formato es {formato}"
    return ruta.rstrip("/") + "." + ext, None


def _bloques_de(contenido):
    if isinstance(contenido, list):
        filas = [[str(c) if c is not None else "" for c in f][:MAX_COLUMNAS] for f in contenido if isinstance(f, (list, tuple))]
        return [("tabla", filas[:MAX_FILAS_CREAR], True)] if filas else []
    return _md_bloques(contenido or "")


def _paginas(texto):
    """«1-3,5» -> [1, 2, 3, 5] (en orden, sin repetir), o None si no vale. También vale la lista que sale de aquí
    ([1, 2, 3, 5]): `validar` tiene que poder pasar dos veces por lo mismo."""
    if isinstance(texto, list) and texto and all(isinstance(x, (int, str)) and not isinstance(x, bool) for x in texto):
        texto = ",".join(str(x) for x in texto)
    if isinstance(texto, bool) or not isinstance(texto, (str, int)) or not str(texto).strip():
        return None
    out = []
    for parte in str(texto).replace(" ", "").split(","):
        m = re.fullmatch(r"(\d{1,4})(?:-(\d{1,4}))?", parte)
        if not m:
            return None
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        if a < 1 or b < a:
            return None
        for p in range(a, b + 1):
            if p not in out:
                out.append(p)
            if len(out) > MAX_PAGINAS_PARTIR:
                return out
    return out


@B.validador
def validar(op, args, ctx):
    """(args_normalizados, None) o (None, motivo corto y exacto para el modelo). No toca el disco salvo para mirar la
    tabla de referencias. Deja en los args lo que necesita `describir` (`_vista`, `_destino`, `_resumen`…)."""
    if op not in OPS:
        return None, f"operación desconocida: {B.limpiar(op, 30, lineas=False)}; hay: {', '.join(OPS)}"
    a = dict(args or {}) if isinstance(args, dict) else {}
    if op == "formatos":
        return {}, None
    if a.get("ruta") is None:           # (los nombres que usan las otras piezas para lo mismo)
        for alias in ("ref", "archivo", "fichero", "file", "documento"):
            if a.get(alias) is not None:
                a["ruta"] = a.pop(alias)
                break
    out = {}
    if op in ("leer", "crear", "convertir", "sacar_paginas", "separar_pdf"):
        ruta, motivo = _ruta_texto(a.get("ruta"))
        if motivo:
            return None, motivo
        out["ruta"], out["_vista"] = ruta, _vista_de(ruta, ctx)
    if op == "leer":
        for clave in ("desde", "pagina"):
            n, motivo = B.numero(a.get(clave), clave, -10**9, 10**12, defecto=1)
            if motivo:
                return None, motivo
            if n < 1:
                return None, f"«{clave}» empieza en 1"
            out[clave] = n
        return out, None
    if op == "crear":
        formato = _formato(a.get("formato")) or _formato(formato_de_nombre(out["ruta"]))
        if not formato:
            return None, "falta «formato»: docx, odt, md, txt, csv, xlsx, pdf o diapositivas"
        if formato in ("pptx", "odp"):
            return None, "pptx y odp no los sé hacer bien: usa formato «diapositivas» (un PDF de diapositivas)"
        if formato == "ods":
            return None, "ods no lo escribo: usa «xlsx» (LibreOffice lo abre igual)"
        if not B.es_ref(out["ruta"]):
            ruta, motivo = _con_extension(out["ruta"], formato)
            if motivo:
                return None, motivo
            out["ruta"], out["_vista"] = ruta, _vista_de(ruta, ctx)
        contenido = a.get("contenido", a.get("markdown", a.get("texto", "")))
        if contenido is None:
            contenido = ""
        if not isinstance(contenido, (str, list)):
            return None, "«contenido» tiene que ser un texto en Markdown (o una lista de filas para una tabla)"
        if isinstance(contenido, str) and len(contenido) > TOPE_CONTENIDO:
            return None, f"«contenido» es demasiado largo (como mucho {TOPE_CONTENIDO} letras)"
        titulo = a.get("titulo") or ""
        if not isinstance(titulo, str) or len(titulo) > 200:
            return None, "«titulo» tiene que ser un texto corto (hasta 200 letras)"
        bloques = _bloques_de(contenido)
        if not bloques and not titulo.strip():
            return None, "no hay nada que escribir: pon el texto en «contenido» (Markdown)"
        if formato in TABLAS_SOLO and not _tablas(bloques):
            return None, f"para {formato} hace falta una tabla en «contenido» (líneas como «| a | b |»)"
        if sum(len(b[1]) for b in bloques if b[0] == "tabla") > MAX_FILAS_CREAR * 2:
            return None, "demasiadas filas"
        out.update(formato=formato, contenido=contenido, titulo=titulo.strip(), reemplazar=_si(a.get("reemplazar", False)),
                   _resumen=_resumen(bloques))
        return out, None
    if op == "convertir":
        destino_fmt = _formato(a.get("a") or a.get("formato") or "")
        if not destino_fmt:
            return None, "falta «a»: el formato nuevo (docx, odt, md, txt, csv, xlsx, pdf, diapositivas; con LibreOffice también ods, pptx, odp)"
        out["a"] = destino_fmt
        out["con_formato"] = _si(a.get("con_formato", False)) or destino_fmt in ("pptx", "odp", "ods")
        out["reemplazar"] = _si(a.get("reemplazar", False))
        destino = a.get("destino")
        if destino:
            destino, motivo = _ruta_texto(destino, "destino")
            if motivo:
                return None, motivo
            destino, motivo = _con_extension(destino, destino_fmt, "el destino")
            if motivo:
                return None, motivo
            out["destino"], out["_destino"] = destino, _vista_de(destino, ctx)
        else:
            out["destino"], out["_destino"] = None, os.path.splitext(out["_vista"])[0] + "." + EXTENSION[destino_fmt]
        return out, None
    if op == "juntar_pdf":
        rutas = a.get("rutas")
        if not isinstance(rutas, list) or not 2 <= len(rutas) <= MAX_PDF_JUNTAR:
            return None, f"«rutas» tiene que ser una lista de 2 a {MAX_PDF_JUNTAR} PDF"
        limpias = []
        for r in rutas:
            r, motivo = _ruta_texto(r, "rutas")
            if motivo:
                return None, motivo
            limpias.append(r)
        out["rutas"], out["_vistas"] = limpias, [_vista_de(r, ctx) for r in limpias]
        destino = a.get("destino")
        if destino:
            destino, motivo = _ruta_texto(destino, "destino")
            if motivo:
                return None, motivo
            if formato_de_nombre(destino) not in ("pdf", ""):
                return None, "el destino tiene que ser un .pdf"
            destino = destino if destino.lower().endswith(".pdf") else destino + ".pdf"
            out["destino"], out["_destino"] = destino, _vista_de(destino, ctx)
        else:
            base = os.path.splitext(out["_vistas"][0])[0]
            out["destino"], out["_destino"] = None, base + "-junto.pdf"
        return out, None
    if op == "sacar_paginas":
        paginas = _paginas(a.get("paginas"))
        if not paginas:
            return None, "«paginas» como «2-5» o «1,3,7-9»"
        if len(paginas) > MAX_PAGINAS_PARTIR:
            return None, f"como mucho {MAX_PAGINAS_PARTIR} páginas de golpe"
        # (I.4, H20) «1-3,5», salga de lo que escribió el modelo o de la lista de una pasada anterior (nunca «[1]»)
        out["paginas"], texto_pags = paginas, ",".join(_tramos(paginas))
        out["_paginas"] = texto_pags
        destino = a.get("destino")
        if destino:
            destino, motivo = _ruta_texto(destino, "destino")
            if motivo:
                return None, motivo
            if formato_de_nombre(destino) not in ("pdf", ""):
                return None, "el destino tiene que ser un .pdf"
            destino = destino if destino.lower().endswith(".pdf") else destino + ".pdf"
            out["destino"], out["_destino"] = destino, _vista_de(destino, ctx)
        else:
            out["destino"], out["_destino"] = None, os.path.splitext(out["_vista"])[0] + f" (págs {texto_pags}).pdf"
        return out, None
    # separar_pdf
    destino = a.get("destino")
    if destino:
        destino, motivo = _ruta_texto(destino, "destino")
        if motivo:
            return None, motivo
        out["destino"], out["_destino"] = destino.rstrip("/"), _vista_de(destino.rstrip("/"), ctx)
    else:
        out["destino"], out["_destino"] = None, os.path.splitext(out["_vista"])[0] + " (páginas)"
    return out, None


def describir(op, args, idioma="es"):
    """La frase llana de la tarjeta y del diario. La escribe el programa: del modelo solo salen las rutas (ya vistas
    como «~/…»), nunca el contenido ni el título."""
    a = args or {}
    v = B.limpiar(a.get("_vista", a.get("ruta", "")), 160, lineas=False)
    d = B.limpiar(a.get("_destino", "") or "", 160, lineas=False)
    if op == "leer":
        return _t("d_leer", idioma, vista=v)
    if op == "formatos":
        return _t("d_formatos", idioma)
    if op == "crear":
        r = a.get("_resumen") or {}
        partes = [_cuantos("r_palabras", r.get("palabras", 0), idioma)]
        if r.get("titulos"):
            partes.insert(0, _cuantos("r_titulos", r["titulos"], idioma))
        if r.get("tablas"):
            partes.append(_cuantos("r_tablas", r["tablas"], idioma))
        if a.get("formato") == "diapositivas":
            partes.insert(0, _cuantos("r_diapos", r.get("diapositivas", 0), idioma))
        frase = _t("d_crear", idioma, tipo=_t("t_" + str(a.get("formato", "txt")), idioma), vista=v, resumen=", ".join(partes))
        return frase + (_t("d_reemplazar", idioma) if a.get("reemplazar") else "")
    if op == "convertir":
        como = _t("d_lo" if a.get("con_formato") else "d_propia", idioma)
        return _t("d_convertir", idioma, destino=d, vista=v, como=como) + (_t("d_reemplazar", idioma) if a.get("reemplazar") else "")
    if op == "juntar_pdf":
        vistas = [B.limpiar(x, 120, lineas=False) for x in a.get("_vistas", [])]
        return _t("d_juntar", idioma, n=len(vistas), destino=d, lista=", ".join(vistas))
    if op == "sacar_paginas":
        lista = _paginas(a.get("paginas")) or _paginas(a.get("_paginas")) or []
        texto = _paginas_texto(lista, idioma) if lista else B.limpiar(a.get("_paginas", ""), 40, lineas=False)
        return _t("d_sacar_1" if len(lista) == 1 else "d_sacar", idioma, paginas=B.limpiar(texto, 60, lineas=False),
                  vista=v, destino=d)
    if op == "separar_pdf":
        return _t("d_separar", idioma, vista=v, destino=d)
    return _t("op_desconocida", idioma, op=B.limpiar(op, 30, lineas=False))


# ================================================================ 11. HACER

@B.seguro
def hacer(op, args, ctx):
    idioma = B.idioma_de(ctx)
    args, motivo = validar(op, args, ctx)
    if motivo:
        return B.rechazado(motivo, ctx)
    if ctx is not None and ctx.parar():
        raise B.NoSePuede("parado", estado="fallo")
    antes = getattr(_PLAZO, "fin", None)
    _PLAZO.fin = _ahora() + OPS[op]["segundos"]
    try:
        return {"leer": _hacer_leer, "formatos": _hacer_formatos, "crear": _hacer_crear, "convertir": _hacer_convertir,
                "juntar_pdf": _hacer_juntar, "sacar_paginas": _hacer_sacar,
                "separar_pdf": _hacer_separar}[op](args, ctx, idioma)
    finally:
        _PLAZO.fin = antes


def _archivo(entrada, ctx):
    """resolver para leer, y que sea un archivo. (Ruta, None) o (None, resultado)."""
    ruta, fallo = B.resolver(entrada, "leer", ctx)
    if fallo:
        return None, fallo
    if ruta.tipo != "archivo":
        return None, _no("es_carpeta", vista=ruta.vista).como_resultado(B.idioma_de(ctx))
    return ruta, None


_CACHE = {}          # (real, ino, tamaño, fecha, página) -> _Leido: para leer por trozos sin repetir pdftotext


def _leido_de(ruta, ctx, pagina=1, estructura=False):
    clave = (ruta.real, ruta.dev, ruta.ino, ruta.bytes, ruta.mtime, pagina, estructura)
    if clave in _CACHE:
        return _CACHE[clave]
    leido = _leer_ruta(ruta, ctx, estructura, pagina)
    if len(_CACHE) >= 4:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[clave] = leido
    return leido


def _que(leido, idioma):
    """«docx, 2 imágenes sin leer» / «pdf, 12 páginas»…"""
    nombres = {"pdf": ("páginas", "pàgines", "pages"), "xlsx": ("hojas", "fulls", "sheets"), "ods": ("hojas", "fulls", "sheets"),
               "pptx": ("diapositivas", "diapositives", "slides"), "odp": ("diapositivas", "diapositives", "slides")}
    i = B.IDIOMAS.index(idioma) if idioma in B.IDIOMAS else 0
    partes = [leido.formato]
    if leido.partes and leido.formato in nombres:
        partes.append(f"{leido.partes} {nombres[leido.formato][i]}")
    if leido.imagenes:
        partes.append(f"{leido.imagenes} " + ("imágenes sin leer", "imatges sense llegir", "pictures not read")[i])
    return ", ".join(partes)


def _hacer_leer(args, ctx, idioma):
    ruta, fallo = _archivo(args["ruta"], ctx)
    if fallo:
        return fallo
    leido = _leido_de(ruta, ctx, args["pagina"])
    ref = ctx.refs.poner("a", ruta.real, ruta.vista, origen=ruta.origen)
    if leido.aviso == "escaneado":
        return B.resultado("hecho", _t("escaneado", idioma, vista=ruta.vista),
                           B.obs(f"leer {ref} {B.marcado(ruta.vista)} (pdf, {leido.partes} páginas): escaneado, sin texto que leer",
                                 ctx=ctx), refs={ref: ruta.vista}, comprobado=True)
    texto = B.limpiar(leido.texto)
    if not texto.strip():
        return B.resultado("hecho", _t("vacio", idioma, vista=ruta.vista),
                           B.obs(f"leer {ref} {B.marcado(ruta.vista)} ({leido.formato}): vacío, sin texto", ctx=ctx),
                           refs={ref: ruta.vista}, comprobado=True)
    desde = min(args["desde"], len(texto))
    tope = B.TOPE_OBS_LOCAL if getattr(ctx, "local", False) else B.TOPE_OBS
    cabeza = (f"leer {ref} {B.marcado(ruta.vista)} ({_que(leido, 'es')}, {len(texto)} letras): letras {desde}-")
    origen = f"documento {B.marcado(ruta.vista)}"
    nota_max = f"SIGUE: leer {ref} desde={len(texto)}" + (f" pagina={args['pagina']}" if args["pagina"] > 1 else "")
    fijo = len(cabeza) + 8 + 1 + len(B.dato("", origen)) + len(nota_max) + 40
    sitio = max(80, tope - fijo)
    trozo = texto[desde - 1:desde - 1 + sitio]
    if desde - 1 + len(trozo) < len(texto):
        corte = max(trozo.rfind("\n"), trozo.rfind(" "))
        if corte > sitio * 0.6:
            trozo = trozo[:corte + 1]
    hasta = desde - 1 + len(trozo)
    notas = []
    if hasta < len(texto):
        notas.append(f"SIGUE: leer {ref} desde={hasta + 1}" + (f" pagina={args['pagina']}" if args["pagina"] > 1 else ""))
    elif leido.mas_paginas:
        sig = args["pagina"] + PAGINAS_POR_LECTURA
        notas.append(f"SIGUE: leer {ref} pagina={sig}" + (f" (quedan {leido.mas_paginas} páginas)" if leido.mas_paginas > 0 else ""))
    else:
        notas.append("FIN: no hay más")
    obs = B.obs(cabeza + str(hasta), trozo, origen=origen, notas=notas, ctx=ctx)
    return B.resultado("hecho", _t("leido", idioma, vista=ruta.vista, que=_que(leido, idioma)), obs,
                       refs={ref: ruta.vista}, comprobado=True)


def _hacer_formatos(args, ctx, idioma):
    caps = B.capacidades(idioma)
    hay = {k: caps.get(k, {}).get("hay", False) for k in ("pdftotext", "pdfunite", "pdfseparate", "libreoffice")}
    i = B.IDIOMAS.index(idioma)
    filas = [("Leo", "Llegeixo", "I read")[i] + ": txt, md, csv, docx, odt, xlsx, ods, pptx, odp" + (", pdf" if hay["pdftotext"] else ""),
             ("Creo", "Creo", "I create")[i] + ": docx, odt, md, txt, csv, xlsx, pdf, " + ("diapositivas en PDF", "diapositives en PDF", "slides as PDF")[i],
             ("Convierto entre ellos (solo texto y estructura)", "Converteixo entre ells (només text i estructura)",
              "I convert between them (text and structure only)")[i]]
    if hay["libreoffice"]:
        filas.append(("Con LibreOffice, con su formato: Word, hojas y presentaciones a PDF y entre Office y OpenDocument",
                      "Amb LibreOffice, amb el seu format: Word, fulls i presentacions a PDF i entre Office i OpenDocument",
                      "With LibreOffice, keeping the format: Word, sheets and slides to PDF and between Office and OpenDocument")[i])
    if hay["pdfunite"] and hay["pdfseparate"]:
        filas.append(("Junto PDF, saco páginas y separo PDF por páginas", "Ajunto PDF, trec pàgines i separo PDF per pàgines",
                      "I join PDFs, take out pages and split PDFs by page")[i])
    for k in ("pdftotext", "libreoffice", "pdfunite", "pdfseparate"):
        if not hay[k]:
            filas.append(caps[k]["frase"])
    texto = _t("formatos", idioma) + "\n- " + "\n- ".join(filas)
    obs = B.obs("formatos (ok) · " + " · ".join(f"{k}={'sí' if v else 'no'}" for k, v in hay.items()),
                notas=["leer: " + ", ".join(LEO), "crear: " + ", ".join(ESCRIBO),
                       "convertir con_formato (LibreOffice): " + ("sí" if hay["libreoffice"] else "no")], ctx=ctx)
    return B.resultado("hecho", texto, obs, comprobado=True)


def _destino(entrada, ctx, reemplazar):
    """resolver para escribir, y que no sea una carpeta ni algo que ya hay (salvo «reemplazar»)."""
    ruta, fallo = B.resolver(entrada, "escribir", ctx)
    if fallo:
        return None, fallo
    idioma = B.idioma_de(ctx)
    if ruta.tipo == "carpeta":
        return None, _no("es_carpeta", vista=ruta.vista).como_resultado(idioma)
    if ruta.existe and not reemplazar:
        return None, B.resultado("no_puedo", _t("existe", idioma, vista=ruta.vista),
                                 f"rechazado: ya existe {B.marcado(ruta.vista)}; pon otro «destino»/«ruta» o «reemplazar»: true")
    return ruta, None


def _escribir_y_comprobar(ruta, datos, formato, esperado, ctx, op, frase, avisos=(), lo=False):
    """Escribe (sin pisar salvo que se haya pedido, con copia y diario), vuelve a leer desde el disco y dice si está bien."""
    idioma = B.idioma_de(ctx)
    if ctx.parar():
        raise B.NoSePuede("parado", estado="fallo")
    pasos = B.escribir_archivo(ruta, datos, ctx, pisar=ruta.existe)
    id_diario = B.apuntar(ctx, op, frase, pasos)
    leido, como = _releer(ruta, formato, ctx)
    if lo:
        bien = bool(leido.strip()) and _parecido(esperado, leido) >= 0.85
    else:
        bien = bool(leido.strip()) and _subsecuencia(_alfanum(esperado), _alfanum(leido))
    tipo = _t("t_" + formato, idioma)
    ref = ctx.refs.poner("a", ruta.real, ruta.vista)
    texto = _t("creado_ok" if bien else "creado_mal", idioma, tipo=tipo, vista=ruta.vista)
    if avisos:
        texto += " " + " ".join(avisos)
    comprobado = f"COMPROBADO: releído ({como}) y coincide" if bien else f"NO COMPROBADO: al releerlo ({como or 'nada'}) no coincide"
    obs = B.obs(f"{op} {ref} {B.marcado(ruta.vista)} ({formato}, {len(datos)} bytes) " + ("(ok)" if bien else "(fallo)"),
                notas=[comprobado] + [f"deshacer: {id_diario}"] * bool(id_diario), ctx=ctx)
    return B.resultado("hecho" if bien else "fallo", texto, obs, refs={ref: ruta.vista}, comprobado=bien, deshacer=id_diario)


def _escribir(formato, bloques, titulo, idioma):
    """(bytes, avisos) del formato pedido."""
    if formato == "pdf":
        datos, malas = _a_pdf(bloques, titulo, idioma)
    elif formato == "diapositivas":
        datos, malas = _a_diapositivas(bloques, titulo, idioma)
    else:
        return ESCRITORES[formato](bloques, titulo, idioma), []
    return datos, ([_t("aviso_letras", idioma, n=malas)] if malas else [])


def _hacer_crear(args, ctx, idioma):
    ruta, fallo = _destino(args["ruta"], ctx, args["reemplazar"])
    if fallo:
        return fallo
    formato = args["formato"]
    bloques = _bloques_de(args["contenido"])
    datos, avisos = _escribir(formato, bloques, args["titulo"], idioma)
    if formato == "csv" and len(_tablas(bloques)) > 1:
        avisos.append(_t("aviso_csv", idioma, n=len(_tablas(bloques))))
    titulo = args["titulo"] if formato not in TABLAS_SOLO else ""
    return _escribir_y_comprobar(ruta, datos, formato, _esperado(bloques, titulo, formato), ctx, "crear",
                                 describir("crear", {**args, "_vista": ruta.vista}, idioma), avisos)


def _via(fmt_o, fmt_a, con_formato):
    """"propia" | "libreoffice" | None (no se puede)."""
    if not con_formato and fmt_o in LEO and fmt_a in ESCRIBO:
        return "propia"
    if EXTENSION.get(fmt_a, fmt_a) in LO_PARES.get(fmt_o, ()):
        return "libreoffice"
    return None


def _tarjeta_lo(idioma):
    return {"tipo": "app", "clave": "libreoffice", "vista": "LibreOffice", "para": "manejar",
            "texto": _t("pedir_lo", idioma), "aviso": "", "toda_casa": False, "opciones": ["vez", "siempre", "no"]}


def _libreoffice(datos, ext_o, ext_a, ctx):
    """Convierte con LibreOffice, sin ventanas y con un perfil propio, en una carpeta de trabajo propia. Bytes."""
    nombre = next((n for n in ("libreoffice", "soffice") if B.programa(n)), None)
    if not nombre:
        raise _no("sin_libreoffice")
    snap = B.programa(nombre).startswith("/snap/")
    cwd = None
    if snap:                                   # (el de snap no ve las carpetas ocultas: trabaja en la de prácticas)
        cwd, fallo = B.resolver(B.practicas() or "~/practiques", "leer", ctx)
        if fallo or cwd.tipo != "carpeta":
            raise _no("lo_carpeta")
    with _Trabajo(visible=snap) as tr:
        entrada = tr.poner("entrada." + ext_o, datos)
        perfil = tr.carpeta("perfil")          # (un perfil propio: los ajustes de LibreOffice del alumno, ni se ven)
        tr.carpeta("salida")
        args = [nombre, "--headless", "--norestore", "--nolockcheck", "--nologo", "--nodefault",
                "-env:UserInstallation=file://" + urllib.parse.quote(perfil), "--convert-to", ext_a,
                "--outdir", os.path.join(tr.ruta, "salida"), entrada]
        r = _ejecutar(args, SEGUNDOS_LIBREOFFICE, ctx, max_salida=65536, cwd=cwd)
        salida = tr.sacar(os.path.join("salida", "entrada." + ext_a))
        if r["codigo"] != 0 or not salida:
            raise _no("programa_fallo", estado="fallo")
        return salida


def _hacer_convertir(args, ctx, idioma):
    origen, fallo = _archivo(args["ruta"], ctx)
    if fallo:
        return fallo
    fmt_o = formato_de_nombre(origen.nombre)
    fmt_a = args["a"]
    if fmt_o == EXTENSION.get(fmt_a) and not (fmt_a == "diapositivas"):
        return _no("ya_formato", vista=origen.vista).como_resultado(idioma)
    via = _via(fmt_o, fmt_a, args["con_formato"])
    if via is None:
        if fmt_a in ("pptx", "odp") and fmt_o not in LO_PARES:
            return _no("no_pptx").como_resultado(idioma)
        return _no("par_no", de=fmt_o or "?", a=fmt_a).como_resultado(idioma)
    destino_entrada = args["destino"] or os.path.join(origen.padre, os.path.splitext(origen.nombre)[0] + "." + EXTENSION[fmt_a])
    destino, fallo = _destino(destino_entrada, ctx, args["reemplazar"])
    if fallo:
        return fallo
    frase = describir("convertir", {**args, "_vista": origen.vista, "_destino": destino.vista}, idioma)
    if via == "propia":
        leido = _leido_de(origen, ctx, 1, estructura=True)
        bloques = leido.bloques or []
        if fmt_a in TABLAS_SOLO and not _tablas(bloques):
            return _no("sin_tabla", que=fmt_a).como_resultado(idioma)
        if not bloques:
            return _no("vacio", vista=origen.vista).como_resultado(idioma)
        datos, avisos = _escribir(fmt_a, bloques, "", idioma)
        avisos = [_t("aviso_propia", idioma)] + avisos
        if leido.imagenes:
            avisos.append(_t("aviso_imagenes", idioma, n=leido.imagenes))
        if fmt_a == "csv" and len(_tablas(bloques)) > 1:
            avisos.append(_t("aviso_csv", idioma, n=len(_tablas(bloques))))
        return _escribir_y_comprobar(destino, datos, fmt_a, _esperado(bloques, "", fmt_a), ctx, "convertir", frase, avisos)
    # LibreOffice: solo si está y el alumno deja
    if not any(B.programa(n) for n in ("libreoffice", "soffice")):
        return _no("sin_libreoffice").como_resultado(idioma)
    permiso = B.permiso_app("libreoffice", "manejar", ctx)
    if permiso != "si":
        tarjeta = _tarjeta_lo(idioma)
        return B.resultado("necesita_permiso", tarjeta["texto"],
                           "pide-permiso: falta el permiso del alumno para usar LibreOffice. No se ha hecho nada.",
                           permiso=tarjeta)
    datos_o, total = B.leer_bytes(origen, TOPE_ARCHIVO + 1)
    if total > TOPE_ARCHIVO:
        return _no("grande", vista=origen.vista, mb=total // (1024 * 1024)).como_resultado(idioma)
    salida = _libreoffice(datos_o, fmt_o, EXTENSION[fmt_a], ctx)
    try:                         # (de un formato antiguo no se sabe leer el original: basta con que salga texto)
        esperado = _leido_de(origen, ctx).texto if fmt_o in LEO else ""
    except B.NoSePuede:
        esperado = ""
    return _escribir_y_comprobar(destino, salida, EXTENSION[fmt_a], esperado, ctx, "convertir", frase, lo=True)


def _pdf_de(entrada, ctx):
    """Un PDF del alumno, resuelto y leído (con tope). (Ruta, bytes)."""
    ruta, fallo = _archivo(entrada, ctx)
    if fallo:
        raise _Rechazo(fallo)
    if ruta.bytes > TOPE_PDF:
        raise _no("grande", vista=ruta.vista, mb=ruta.bytes // (1024 * 1024))
    datos, total = B.leer_bytes(ruta, TOPE_PDF + 1)
    if total > TOPE_PDF:
        raise _no("grande", vista=ruta.vista, mb=total // (1024 * 1024))
    if not datos.startswith(b"%PDF-"):
        raise _no("no_pdf", vista=ruta.vista)
    return ruta, datos


class _Rechazo(Exception):
    """Para devolver un resultado ya hecho (de resolver) desde dentro."""

    def __init__(self, r):
        super().__init__("rechazo")
        self.r = r


def _poppler(prog, que, idioma):
    if not B.programa(prog):
        raise _no("sin_poppler", que=que, prog=prog)


def _que_poppler(clave, idioma):
    return {"juntar": ("juntar", "ajuntar", "join"), "partir": ("partir", "partir", "split")}[clave][B.IDIOMAS.index(idioma)]


def _comprobar_pdf(datos, paginas_esperadas, ctx):
    """¿Es un PDF con esas páginas? (con pdfinfo, si está). (bien, cómo)."""
    if not datos.startswith(b"%PDF-") or b"%%EOF" not in datos[-2048:]:
        return False, "cabecera"
    if not B.programa("pdfinfo"):
        return True, "cabecera (sin pdfinfo no cuento las páginas)"
    with _Trabajo() as tr:
        n = _paginas_pdf(tr.poner("comprobar.pdf", datos), ctx)
    return (n == paginas_esperadas if paginas_esperadas else n is not None), f"pdfinfo: {n} páginas"


def _guardar_pdf(destino, datos, paginas, ctx, op, frase):
    idioma = B.idioma_de(ctx)
    if ctx.parar():
        raise B.NoSePuede("parado", estado="fallo")
    pasos = B.escribir_archivo(destino, datos, ctx)
    id_diario = B.apuntar(ctx, op, frase, pasos)
    _, fallo = B.resolver(destino.real, "leer", ctx)
    bien, como = _comprobar_pdf(datos, paginas, ctx) if not fallo else (False, "no se relee")
    ref = ctx.refs.poner("a", destino.real, destino.vista)
    tipo = _t("t_pdf", idioma)
    texto = _t("creado_ok" if bien else "creado_mal", idioma, tipo=tipo, vista=destino.vista)
    obs = B.obs(f"{op} {ref} {B.marcado(destino.vista)} ({paginas or '?'} páginas) " + ("(ok)" if bien else "(fallo)"),
                notas=[("COMPROBADO: " if bien else "NO COMPROBADO: ") + como] + [f"deshacer: {id_diario}"] * bool(id_diario), ctx=ctx)
    return B.resultado("hecho" if bien else "fallo", texto, obs, refs={ref: destino.vista}, comprobado=bien, deshacer=id_diario)


def _hacer_juntar(args, ctx, idioma):
    _poppler("pdfunite", _que_poppler("juntar", idioma), idioma)
    pdfs, total = [], 0
    try:
        for r in args["rutas"]:
            ruta, datos = _pdf_de(r, ctx)
            total += len(datos)
            if total > TOPE_JUNTOS:
                raise _no("grande", vista=ruta.vista, mb=total // (1024 * 1024))
            pdfs.append((ruta, datos))
    except _Rechazo as e:
        return e.r
    primero = pdfs[0][0]
    entrada = args["destino"] or os.path.join(primero.padre, os.path.splitext(primero.nombre)[0] + "-junto.pdf")
    destino, fallo = _destino(entrada, ctx, False)
    if fallo:
        return fallo
    with _Trabajo() as tr:
        copias = [tr.poner(f"e{i:02d}.pdf", d) for i, (_, d) in enumerate(pdfs, 1)]
        paginas = 0
        for c in copias:
            n = _paginas_pdf(c, ctx)
            paginas = paginas + n if (n is not None and paginas is not None) else None
        r = _ejecutar(["pdfunite"] + copias + [os.path.join(tr.ruta, "salida.pdf")], 60, ctx, max_salida=65536)
        salida = tr.sacar("salida.pdf")
        if r["codigo"] != 0 or not salida:
            if re.search(r"password|encrypt", r.get("errores") or "", re.I):
                raise _no("protegido", vista=", ".join(p.vista for p, _ in pdfs))
            raise _no("programa_fallo", estado="fallo")
    frase = describir("juntar_pdf", {**args, "_vistas": [p.vista for p, _ in pdfs], "_destino": destino.vista}, idioma)
    return _guardar_pdf(destino, salida, paginas, ctx, "juntar_pdf", frase)


def _separar(tr, copia, desde, hasta, ctx):
    """pdfseparate de esas páginas a la carpeta de trabajo: rutas p-N.pdf en orden."""
    patron = os.path.join(tr.ruta, "p-%d.pdf")
    r = _ejecutar(["pdfseparate", "-f", str(desde), "-l", str(hasta), copia, patron], 90, ctx, max_salida=65536)
    if r["codigo"] != 0:
        if re.search(r"password|encrypt", r.get("errores") or "", re.I):
            raise _no("protegido", vista="PDF")
        raise _no("programa_fallo", estado="fallo")
    return {p: os.path.join(tr.ruta, f"p-{p}.pdf") for p in range(desde, hasta + 1)}


def _hacer_sacar(args, ctx, idioma):
    _poppler("pdfseparate", _que_poppler("partir", idioma), idioma)
    _poppler("pdfunite", _que_poppler("partir", idioma), idioma)
    try:
        origen, datos = _pdf_de(args["ruta"], ctx)
    except _Rechazo as e:
        return e.r
    entrada = args["destino"] or os.path.join(origen.padre, os.path.splitext(origen.nombre)[0] + f" (págs {args['_paginas']}).pdf")
    destino, fallo = _destino(entrada, ctx, False)
    if fallo:
        return fallo
    paginas = args["paginas"]
    with _Trabajo() as tr:
        copia = tr.poner("entrada.pdf", datos)
        total = _paginas_pdf(copia, ctx)
        if total is not None and max(paginas) > total:
            raise _no("paginas_fuera", vista=origen.vista, n=total)
        sueltas = _separar(tr, copia, min(paginas), max(paginas), ctx)
        if any(tr.sacar(os.path.basename(sueltas[p]), TOPE_PDF) is None for p in paginas):
            raise _no("paginas_fuera", vista=origen.vista, n=total or "?")
        if len(paginas) == 1:
            salida = tr.sacar(os.path.basename(sueltas[paginas[0]]))
        else:
            r = _ejecutar(["pdfunite"] + [sueltas[p] for p in paginas] + [os.path.join(tr.ruta, "salida.pdf")], 60, ctx,
                          max_salida=65536)
            salida = tr.sacar("salida.pdf")
            if r["codigo"] != 0 or not salida:
                raise _no("programa_fallo", estado="fallo")
    frase = describir("sacar_paginas", {**args, "_vista": origen.vista, "_destino": destino.vista}, idioma)
    return _guardar_pdf(destino, salida, len(paginas), ctx, "sacar_paginas", frase)


def _hacer_separar(args, ctx, idioma):
    _poppler("pdfseparate", _que_poppler("partir", idioma), idioma)
    try:
        origen, datos = _pdf_de(args["ruta"], ctx)
    except _Rechazo as e:
        return e.r
    base = os.path.splitext(origen.nombre)[0]
    entrada = args["destino"] or os.path.join(origen.padre, base + " (páginas)")
    carpeta, fallo = B.resolver(entrada, "escribir", ctx)
    if fallo:
        return fallo
    if carpeta.existe:
        return B.resultado("no_puedo", _t("existe", idioma, vista=carpeta.vista),
                           f"rechazado: ya existe {B.marcado(carpeta.vista)}; pon otro «destino» (una carpeta nueva)")
    with _Trabajo() as tr:
        copia = tr.poner("entrada.pdf", datos)
        total = _paginas_pdf(copia, ctx)
        if total is not None and total > MAX_PAGINAS_PARTIR:
            raise _no("muchas_paginas", n=MAX_PAGINAS_PARTIR)
        if total is None:
            r = _ejecutar(["pdfseparate", copia, os.path.join(tr.ruta, "p-%d.pdf")], 90, ctx, max_salida=65536)
            if r["codigo"] != 0:
                raise _no("programa_fallo", estado="fallo")
            total = len([n for n in os.listdir(tr.ruta) if re.fullmatch(r"p-\d+\.pdf", n)])
            sueltas = {p: os.path.join(tr.ruta, f"p-{p}.pdf") for p in range(1, total + 1)}
        else:
            sueltas = _separar(tr, copia, 1, total, ctx)
        if not sueltas or total > MAX_PAGINAS_PARTIR:
            raise _no("muchas_paginas", n=MAX_PAGINAS_PARTIR)
        trozos = []
        for p in sorted(sueltas):
            b = tr.sacar(os.path.basename(sueltas[p]), TOPE_PDF)
            if b is None or not b.startswith(b"%PDF-"):
                raise _no("programa_fallo", estado="fallo")
            trozos.append((p, b))
    frase = describir("separar_pdf", {**args, "_vista": origen.vista, "_destino": carpeta.vista}, idioma)
    pasos = B.crear_carpeta(carpeta, ctx)
    cifras = max(2, len(str(len(trozos))))
    pagina_txt = ("página", "pàgina", "page")[B.IDIOMAS.index(idioma)]
    escritos = []
    try:
        for p, b in trozos:
            if ctx.parar():
                raise B.NoSePuede("parado", estado="fallo")
            carpeta2, fallo = B.resolver(carpeta.real, "escribir", ctx)
            if fallo:
                raise _Rechazo(fallo)
            hijo, fallo = B.hijo(carpeta2, f"{base} - {pagina_txt} {p:0{cifras}d}.pdf", "escribir", ctx)
            if fallo:
                raise _Rechazo(fallo)
            pasos += B.escribir_archivo(hijo, b, ctx)
            escritos.append((hijo.real, b))
    except (_Rechazo, B.NoSePuede) as e:
        id_diario = B.apuntar(ctx, "separar_pdf", frase, pasos)            # (lo hecho a medias también se deshace)
        r = e.r if isinstance(e, _Rechazo) else e.como_resultado(idioma)
        r["deshacer"] = id_diario
        return r
    id_diario = B.apuntar(ctx, "separar_pdf", frase, pasos)
    bien = True
    for real, b in escritos:                      # (releídos desde el disco: que estén y sean lo que se escribió)
        r2, fallo = B.resolver(real, "leer", ctx)
        leido = B.leer_bytes(r2, len(b) + 1)[0] if not fallo else b""
        bien = bien and leido == b and b.startswith(b"%PDF-") and b"%%EOF" in b[-2048:]
    ref = ctx.refs.poner("c", carpeta.real, carpeta.vista)
    texto = _t("creados_ok", idioma, n=len(trozos), vista=carpeta.vista)
    obs = B.obs(f"separar_pdf {ref} {B.marcado(carpeta.vista)} ({len(trozos)} PDF de una página) " + ("(ok)" if bien else "(fallo)"),
                notas=["COMPROBADO: cada uno es un PDF" if bien else "NO COMPROBADO", f"deshacer: {id_diario}"], ctx=ctx)
    return B.resultado("hecho" if bien else "fallo", texto, obs, refs={ref: carpeta.vista}, comprobado=bien, deshacer=id_diario)


# ================================================================ 12. PARA LA OLEADA 2

def texto_de(entrada, ctx, pagina=1, tope=None):
    """El texto ENTERO de un documento (para resumirlo con el papel redactor, o para `pc_archivos.leer`), ya limpio y
    marcado como dato: (texto_marcado, None) o (None, resultado de siempre si no se puede). `tope`: letras como mucho."""
    idioma = B.idioma_de(ctx)
    ruta, fallo = _archivo(entrada, ctx)
    if fallo:
        return None, fallo
    try:
        leido = _leido_de(ruta, ctx, pagina)
    except B.NoSePuede as e:
        return None, e.como_resultado(idioma)
    return B.dato(leido.texto, f"documento {B.marcado(ruta.vista)}", tope), None
