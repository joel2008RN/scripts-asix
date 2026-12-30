"""Pruebas de `report.py`: el documento Word (propio y con plantilla), los recuadros rojos y los recortes.

    .venv/bin/python -m unittest tests_report -v

Las imágenes y las plantillas se fabrican aquí mismo; cada documento se escribe y se vuelve a abrir con python-docx.
"""
import testkit  # noqa: F401
import io
import shutil
import unittest
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt
from PIL import Image, ImageDraw, ImageFont

import report

TMP = Path(testkit.TMP) / "report"
TMP.mkdir(parents=True, exist_ok=True)
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
META = {"titol": "Usuaris i grups", "practica": "P-01", "modul": "MP00 – Mòdul de prova", "ra": "RA1",
        "alumne": "Alumne de Prova", "professor": "Professor de Prova", "curs": "2026 - 2027", "data": "23/12/2026"}
# el orden en que Word exige las propiedades de un párrafo (las que este programa llega a poner)
ORDER = ["pStyle", "keepNext", "keepLines", "pageBreakBefore", "shd", "tabs", "spacing", "ind", "jc", "rPr"]


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)      # ni documentos ni imágenes de prueba al acabar


def shot(name, size=(1280, 800), lines=("alumne@servidor:~$ id daw1", "uid=1003(daw1) gid=1004(DAW)")):
    """Una captura inventada: una terminal oscura con unos renglones. Devuelve su ruta."""
    im = Image.new("RGB", size, (24, 24, 32))
    draw = ImageDraw.Draw(im)
    for n, line in enumerate(lines):
        draw.text((12, 10 + 22 * n), line, font=ImageFont.truetype(MONO, 16), fill=(230, 230, 230))
    path = TMP / name
    im.save(path)
    return str(path)


def entries():
    return [(0, "h", 1, "1 Preparació"), (1, "p", "Primer comprovo la xarxa."), (2, "img", shot("ample.png")),
            (3, "h", 2, "1.1 Grups"), (4, "code", "  sudo groupadd DAW\n    grep DAW /etc/group\n"),
            (5, "note", "Aquesta ordre ha de fallar."), (6, "img", shot("alta.png", (400, 1600))),
            (7, "img", str(TMP / "no-hi-es.png")), (8, "h", 7, "1.1.1 Molt endins"), (9, "p", "Fi.")]


def texts(d):
    return [p.text for p in d.paragraphs]


def flow(d):
    """Los textos del documento, con «⏎» donde hay un salto de página y «▣» donde hay una imagen."""
    marks = ((".//w:br[@w:type='page'] | w:pPr/w:pageBreakBefore", "⏎"), (".//w:drawing", "▣"))
    return ["".join(sign for path, sign in marks if p._p.xpath(path)) + p.text for p in d.paragraphs]


def built(name, base, **meta):
    """Guarda `base` como plantilla, hace con ella un documento corto (título, texto y captura) y lo devuelve abierto."""
    base.save(str(TMP / f"{name}-plantilla.docx"))
    short = [(0, "h", 1, "1 Prova"), (1, "p", "Text."), (2, "img", shot("ample.png"))]
    return Document(report.build(META | meta, short, TMP / f"{name}.docx", template=TMP / f"{name}-plantilla.docx"))


def template(name, air=True):
    """Una plantilla inventada: cabecera y pie con marcadores, y en el cuerpo los marcadores PARTIDOS en trozos, como
    los deja Word. Con `air=False`, sin espacio entre párrafos (como las que salen de Google Docs)."""
    d = Document()
    d.sections[0].header.paragraphs[0].text = "Institut de Prova · {{Mòdul}}"       # con acento y minúsculas también vale
    foot = d.sections[0].footer.paragraphs[0]
    for piece in ("Lliurat el {", "{DA", "TA}", "}"):
        foot.add_run(piece)
    p = d.add_paragraph()
    for n, piece in enumerate(("Treball: ", "{{TI", "TOL", "}} (", "{", "{ra}", "}", ")", " {{ALTRE}} {{PROFESSOR}}.")):
        p.add_run(piece).bold = n == 1
    cell = d.add_table(rows=1, cols=2).rows[0].cells[1]
    for piece in ("{", "{", "ALUMNE", "}}"):
        cell.paragraphs[0].add_run(piece)
    d.add_paragraph("Sumari")
    d.add_paragraph("{{INDEX}}")
    d.add_paragraph("abans")
    p = d.add_paragraph()
    for piece in ("{{CONT", "INGUT}", "}"):
        p.add_run(piece)
    d.add_paragraph("després")
    if not air:
        spacing = d.styles.element.find(f"{qn('w:docDefaults')}/{qn('w:pPrDefault')}/{qn('w:pPr')}/{qn('w:spacing')}")
        spacing.getparent().remove(spacing)
    path = TMP / name
    d.save(str(path))
    return str(path)


class Propio(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = report.build(META, entries(), TMP / "propio" / "P-01.docx")      # la carpeta aún no existe
        cls.d = Document(cls.path)

    def test_devuelve_la_ruta_escrita(self):
        self.assertEqual(self.path, str(TMP / "propio" / "P-01.docx"))
        self.assertTrue(Path(self.path).exists())

    def test_titulos_con_los_estilos_de_word(self):
        heads = [(p.style.name, p.text) for p in self.d.paragraphs if p.style.name.startswith("Heading")]
        self.assertEqual(heads, [("Heading 1", "Fitxa de l'activitat"), ("Heading 1", "1 Preparació"),
                                 ("Heading 2", "1.1 Grups"), ("Heading 4", "1.1.1 Molt endins")])      # nivel 7 → 4

    def test_parrafos_codigo_y_aviso(self):
        ps = {p.text: p for p in self.d.paragraphs}
        self.assertIn("Primer comprovo la xarxa.", ps)
        self.assertIn("Fi.", ps)
        code = ps["  sudo groupadd DAW\n    grep DAW /etc/group"]       # un solo bloque, con sus renglones y su sangría
        self.assertEqual(code.runs[0].font.name, "Courier New")
        self.assertEqual(code._p.pPr.find(qn("w:shd")).get(qn("w:fill")), "F2F2F2")
        self.assertTrue(ps["Aquesta ordre ha de fallar."].runs[0].italic)
        self.assertTrue(ps["[Falta la imatge no-hi-es.png]"].runs[0].italic)        # la imagen que falta no rompe nada

    def test_imagenes_sin_deformar_y_dentro_de_los_topes(self):
        wide, tall = self.d.inline_shapes
        self.assertAlmostEqual(wide.width.cm, 16, places=2)
        self.assertAlmostEqual(wide.height.cm, 10, places=2)                # 1280×800 → 16×10
        self.assertAlmostEqual(tall.height.cm, 20, places=2)                # la muy alta se queda en 20 cm
        self.assertAlmostEqual(tall.width.cm, 5, places=2)                  # 400×1600 → 5×20
        small = Document(report.build({}, [(0, "img", shot("petita.png", (378, 189)))], TMP / "petita.docx"))
        self.assertAlmostEqual(small.inline_shapes[0].width.cm, 10, places=1)       # una pequeña no se agranda
        centred = [p.alignment for p in self.d.paragraphs if p._p.xpath(".//w:drawing")]
        self.assertEqual(centred, [WD_ALIGN_PARAGRAPH.CENTER] * 2)

    def test_imagen_estropeada_o_de_un_formato_raro(self):
        whole = Path(shot("sencera.png", (640, 400))).read_bytes()
        (TMP / "tallada.png").write_bytes(whole[:len(whole) // 2])          # una captura que se quedó a medio escribir
        Image.open(io.BytesIO(whole)).save(TMP / "rara.ppm")                # PIL la abre, pero un .docx no admite ese formato
        d = Document(report.build({}, [(0, "img", str(TMP / "tallada.png")), (1, "img", ""), (2, "p", "Segueixo."),
                                       (3, "img", str(TMP / "rara.ppm"))], TMP / "rares.docx"))
        self.assertEqual(texts(d)[1:], ["[Falta la imatge tallada.png]", "[Falta la imatge ]", "Segueixo.", ""])     # pero sale
        self.assertEqual(len(d.inline_shapes), 1)                           # y la rara entra, pasada a PNG
        self.assertAlmostEqual(d.inline_shapes[0].height.cm, 10, places=2)  # 640×400 → 16×10

    def test_titulo_larguisimo(self):
        long = ("Un títol molt llarg " * 15).strip()                        # las propiedades de un .docx no pasan de 255 letras
        d = Document(report.build({"titol": long, "alumne": long}, [], TMP / "llarg.docx"))
        self.assertEqual(texts(d)[:2], [long, long])
        self.assertEqual((d.core_properties.title, d.core_properties.author), (long[:255], long[:255]))

    def test_el_texto_va_pegado_a_su_captura(self):
        ps = {p.text: p for p in self.d.paragraphs}
        self.assertTrue(ps["Primer comprovo la xarxa."].paragraph_format.keep_with_next)
        self.assertFalse(ps["Fi."].paragraph_format.keep_with_next)

    def test_portada_indice_y_contenido_en_su_pagina(self):
        t = texts(self.d)
        self.assertEqual(t[:6], ["Usuaris i grups", "P-01", "MP00 – Mòdul de prova · RA1", "Alumne de Prova",
                                 "Professor: Professor de Prova", "23/12/2026"])
        start = t.index("Índex")
        self.assertEqual(t[start + 1:start + 5], ["Fitxa de l'activitat", "1 Preparació", "1.1 Grups", "1.1.1 Molt endins"])
        indent = [p.paragraph_format.left_indent for p in self.d.paragraphs[start + 2:start + 5]]
        self.assertTrue(indent[0] < indent[1] < indent[2])                  # cada nivel, más adentro
        breaks = [p.text for p in self.d.paragraphs if p.paragraph_format.page_break_before]
        self.assertEqual(breaks, ["Índex", "1 Preparació"])

    def test_ficha(self):
        rows = [[c.text for c in r.cells] for r in self.d.tables[0].rows]
        self.assertEqual(rows, [["Curs", "2026 - 2027"], ["Mòdul", "MP00 – Mòdul de prova"], ["RA", "RA1"],
                                ["Activitat", "Usuaris i grups"], ["Alumne", "Alumne de Prova"],
                                ["Professor", "Professor de Prova"], ["Data", "23/12/2026"]])

    def test_ficha_solo_con_las_filas_que_tienen_dato(self):
        d = Document(report.build({"practica": "P-02", "alumne": "Alumne de Prova", "ra": "  "}, entries(), TMP / "poc.docx"))
        self.assertEqual([[c.text for c in r.cells] for r in d.tables[0].rows],
                         [["Activitat", "P-02"], ["Alumne", "Alumne de Prova"]])
        self.assertEqual(texts(d)[:2], ["P-02", "Alumne de Prova"])         # sin título, la portada pone la práctica

    def test_sin_datos_ni_titulos_no_hay_ficha_ni_indice(self):
        d = Document(report.build({}, [(0, "p", "Només un text.")], TMP / "buit.docx"))
        self.assertEqual(texts(d), ["Pràctica", "Només un text."])
        self.assertEqual(len(d.tables), 0)
        self.assertEqual(d.sections[0].header.paragraphs[0].text, "")

    def test_cabecera_pie_y_pagina(self):
        section = self.d.sections[0]
        self.assertEqual(section.header.paragraphs[0].text, "MP00 – Mòdul de prova · P-01")
        self.assertTrue(section.different_first_page_header_footer)             # la portada va limpia
        foot = section.footer.paragraphs[0]
        self.assertEqual(foot.text, "Pàgina ")
        self.assertEqual(foot._p.find(qn("w:fldSimple")).get(qn("w:instr")), "PAGE")
        self.assertAlmostEqual(section.page_width.cm, 21, places=1)
        self.assertAlmostEqual((section.page_width - section.left_margin - section.right_margin) / Cm(1), 16, places=1)

    def test_propiedades_en_el_orden_que_exige_word(self):
        tight = Document(report.build(META, entries(), TMP / "ordre.docx", template=template("ordre-plantilla.docx", air=False)))
        for d in (self.d, tight):       # el propio, y uno con plantilla y el espacio entre párrafos puesto a mano
            for p in d.element.body.iter(qn("w:p")):
                tags = [child.tag.split("}")[1] for child in p.pPr] if p.pPr is not None else []
                self.assertEqual(tags, sorted(tags, key=ORDER.index), tags)

    def test_caracteres_que_un_docx_no_admite(self):
        meta = {"titol": "T\x00ítol", "alumne": None}
        d = Document(report.build(meta, [[0, "p", "a\x07b\x1bc"], [1, "code", "u\r\ndos\tx"]], TMP / "rars.docx"))
        self.assertEqual(texts(d)[0], "Títol")
        self.assertEqual(texts(d)[-2:], ["abc", "u\ndos\tx"])                # y las entradas valen también como listas

    def test_cortado_a_medias_no_deja_un_word_roto(self):
        """Nota de C (reparación 2): el .docx se escribe en un temporal y luego se pone en su sitio. Si algo lo corta a
        medias, el Word de antes sigue entero, y no quedan temporales en la carpeta."""
        from unittest import mock
        carpeta = TMP / "atomico"
        shutil.rmtree(carpeta, ignore_errors=True)
        path = Path(report.build(META, entries(), carpeta / "P.docx"))
        antes = path.read_bytes()

        def corta(self, destino):
            Path(destino).write_bytes(b"PK a medias")
            raise KeyboardInterrupt      # (lo que corta de verdad no es un OSError: no hay segundo intento)
        with mock.patch("docx.document.Document.save", corta), self.assertRaises(KeyboardInterrupt):
            report.build(META, [], carpeta / "P.docx")
        self.assertEqual(path.read_bytes(), antes)
        self.assertEqual(sorted(p.name for p in carpeta.iterdir()), ["P.docx"])

    def test_si_no_se_puede_escribir_le_pone_la_hora(self):
        busy = TMP / "ocupat.docx"
        busy.mkdir(exist_ok=True)                                           # una carpeta: guardar ahí da OSError
        path = Path(report.build(META, [], busy))
        self.assertRegex(path.name, r"^ocupat-\d{6}\.docx$")
        self.assertEqual(texts(Document(str(path)))[0], "Usuaris i grups")


class Plantilla(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        meta = {k: v for k, v in META.items() if k != "professor"}
        cls.d = Document(report.build(meta, entries(), TMP / "amb-plantilla.docx", template=template("plantilla.docx")))

    def test_conserva_la_cabecera_y_el_pie_y_los_rellena(self):
        section = self.d.sections[0]
        self.assertEqual(section.header.paragraphs[0].text, "Institut de Prova · MP00 – Mòdul de prova")
        self.assertEqual(section.footer.paragraphs[0].text, "Lliurat el 23/12/2026")
        self.assertFalse(section.different_first_page_header_footer)        # no se le pone nada del documento propio
        self.assertNotIn("Fitxa de l'activitat", texts(self.d))

    def test_marcadores_partidos_en_trozos(self):
        p = self.d.paragraphs[0]
        # {{ALTRE}} no es un marcador conocido: se deja; {{PROFESSOR}} no tiene dato: se queda vacío
        self.assertEqual(p.text, "Treball: Usuaris i grups (RA1) {{ALTRE}} .")
        self.assertEqual([r.text for r in p.runs if r.bold], ["Usuaris i grups"])        # con el formato de donde empieza
        self.assertEqual(self.d.tables[0].rows[0].cells[1].text, "Alumne de Prova")

    def test_el_contenido_va_donde_esta_el_marcador(self):
        t = texts(self.d)
        self.assertEqual(t[t.index("abans") + 1], "1 Preparació")
        self.assertEqual(t[t.index("després") - 1], "Fi.")
        self.assertEqual(t[-1], "després")
        self.assertFalse(any("{{" in x and "ALTRE" not in x for x in t))    # el párrafo del marcador desaparece
        self.assertEqual(len(self.d.inline_shapes), 2)
        styles = [p.style.name for p in self.d.paragraphs if p.text == "1.1 Grups"]
        self.assertEqual(styles, ["Normal", "Heading 2"])                   # el renglón del índice y el título

    def test_indice_donde_esta_su_marcador(self):
        t = texts(self.d)
        start = t.index("Sumari")
        self.assertEqual(t[start + 1:start + 5], ["1 Preparació", "1.1 Grups", "1.1.1 Molt endins", "abans"])

    def test_sin_marcador_el_contenido_va_al_final(self):
        base = Document()
        base.sections[0].header.paragraphs[0].text = "Institut de Prova"
        base.add_paragraph("Portada de la plantilla")
        base.save(str(TMP / "simple.docx"))
        d = Document(report.build(META, entries(), TMP / "amb-simple.docx", template=TMP / "simple.docx"))
        self.assertEqual(texts(d)[:2], ["Portada de la plantilla", "1 Preparació"])
        self.assertEqual(texts(d)[-1], "Fi.")
        self.assertEqual(d.sections[0].header.paragraphs[0].text, "Institut de Prova")
        self.assertNotIn("Índex", texts(d))

    def test_la_imagen_cabe_en_la_pagina_de_la_plantilla(self):
        self.assertAlmostEqual(self.d.inline_shapes[0].width.cm, 15.24, places=2)       # página carta: quedan 15,24 cm
        self.assertAlmostEqual(self.d.inline_shapes[0].height.cm, 15.24 * 800 / 1280, places=2)
        base = Document()
        base.sections[0].left_margin = base.sections[0].right_margin = Cm(1)           # caben 19,59: se queda en 16
        base.save(str(TMP / "ampla.docx"))
        d = Document(report.build(META, entries(), TMP / "amb-ampla.docx", template=TMP / "ampla.docx"))
        self.assertAlmostEqual(d.inline_shapes[0].width.cm, 16, places=2)

    def test_plantilla_sin_aire_entre_parrafos(self):
        tight = Document(report.build(META, entries(), TMP / "atapeida.docx", template=template("sense-aire.docx", air=False)))
        after = {p.text: p.paragraph_format.space_after for p in tight.paragraphs}
        self.assertEqual(after["Primer comprovo la xarxa."], Pt(6))         # se le pone a mano al contenido…
        self.assertIsNone(after["abans"])                                   # …y no a lo que ya traía la plantilla
        self.assertIsNone({p.text: p for p in self.d.paragraphs}["Primer comprovo la xarxa."].paragraph_format.space_after)

    def test_plantilla_sin_estilos_de_titulo(self):
        base = Document()
        for style in [s for s in base.styles if s.name.startswith("Heading")]:
            style.delete()
        base.save(str(TMP / "sense-titols.docx"))
        d = Document(report.build(META, entries(), TMP / "amb-sense-titols.docx", template=TMP / "sense-titols.docx"))
        head = next(p for p in d.paragraphs if p.text == "1.1 Grups")
        self.assertTrue(head.runs[0].bold)
        self.assertTrue(head.paragraph_format.keep_with_next)               # y no se queda solo a pie de página

    def test_salto_de_pagina_en_el_parrafo_del_marcador(self):
        base = Document()                       # como guarda LibreOffice un «página nueva»: el salto, al final del párrafo
        base.add_paragraph("Portada")           # de antes; al quitar el marcador no se puede perder
        for mark in ("{{INDEX}}", "{{CONTINGUT}}"):
            base.add_paragraph(mark).add_run().add_break(WD_BREAK.PAGE)
        base.add_paragraph("Annex")
        self.assertEqual(flow(built("salt-darrere", base)),
                         ["Portada", "1 Prova", "⏎", "1 Prova", "Text.", "▣", "⏎", "Annex"])
        base = Document()                       # el salto delante del marcador: el contenido va detrás del salto
        base.add_paragraph("Portada")
        base.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        base.paragraphs[-1].add_run("{{CONTINGUT}}")
        self.assertEqual(flow(built("salt-davant", base)), ["Portada", "⏎", "1 Prova", "Text.", "▣"])
        base = Document()                       # «empezar en página nueva» como propiedad del párrafo: pasa al contenido
        base.add_paragraph("Portada")
        base.add_paragraph("{{CONTINGUT}}").paragraph_format.page_break_before = True
        self.assertEqual(flow(built("salt-propietat", base)), ["Portada", "⏎1 Prova", "Text.", "▣"])

    def test_rotulo_delante_del_marcador(self):
        base = Document()
        base.add_paragraph("{{TITOL}}. Desenvolupament: {{CONTINGUT}}")
        base.add_paragraph("Annex")
        self.assertEqual(flow(built("retol", base)), ["Usuaris i grups. Desenvolupament: ", "1 Prova", "Text.", "▣", "Annex"])
        base = Document()                       # si lo de delante se queda en nada, el párrafo desaparece como siempre
        base.add_paragraph("{{PROFESSOR}}{{CONTINGUT}}")
        self.assertEqual(flow(built("retol-buit", base, professor="")), ["1 Prova", "Text.", "▣"])
        base = Document()                       # repetido: cuenta el primero, que aquí no tiene nada delante
        base.add_paragraph("{{CONTINGUT}}(fi){{CONTINGUT}}")
        base.add_paragraph("Annex {{CONTINGUT}}")
        self.assertEqual(flow(built("retol-repetit", base)), ["1 Prova", "Text.", "▣", "(fi)", "Annex "])

    def test_marcadores_en_cuadros_de_texto_y_controles_de_contenido(self):
        base = Document()                       # las portadas que trae Word están hechas con las dos cosas
        w, split = nsdecls("w"), "<w:p><w:r><w:t>{{%s</w:t></w:r><w:r><w:t>%s}}</w:t></w:r></w:p>"
        base.add_paragraph("Fora: {{DATA}}")._p.append(parse_xml(
            f'<w:r {w} xmlns:v="urn:schemas-microsoft-com:vml"><w:pict><v:shape><v:textbox><w:txbxContent>'
            + split % ("TI", "TOL") + "</w:txbxContent></v:textbox></v:shape></w:pict></w:r>"))
        base.element.body.insert(0, parse_xml(f"<w:sdt {w}><w:sdtContent>" + split % ("ALU", "MNE") + "</w:sdtContent></w:sdt>"))
        d = built("quadre", base)
        self.assertEqual([t.text for t in d.element.body.iter(qn("w:t")) if t.text],
                         ["Alumne de Prova", "Fora: 23/12/2026", "Usuaris i grups", "1 Prova", "Text."])

    def test_titulos_pegados_a_lo_que_sigue_tambien_en_el_estilo(self):
        base = Document()                       # las plantillas de Google Docs lo traen quitado, y LibreOffice, con algunas,
        base.styles["Heading 1"].paragraph_format.keep_with_next = False       # solo hace caso a lo que dice el estilo
        d = built("enganxats", base)
        self.assertTrue(d.styles["Heading 1"].paragraph_format.keep_with_next)
        self.assertTrue(d.paragraphs[0].paragraph_format.keep_with_next)

    def test_la_imagen_cabe_en_la_seccion_del_marcador(self):
        base = Document()                       # tres secciones: en la primera caben 15,24 cm; en la segunda, 11,59…
        base.add_paragraph("Portada")
        narrow = base.add_section(WD_SECTION.NEW_PAGE)
        narrow.left_margin = narrow.right_margin = Cm(5)
        mark = base.add_paragraph("{{CONTINGUT}}")
        wide = base.add_section(WD_SECTION.NEW_PAGE)
        wide.left_margin = wide.right_margin = Cm(1)                                # …y en la última, 19,59
        closing = base.paragraphs[-1]._p        # python-docx cierra la sección con un párrafo vacío de más; Word la cierra
        mark._p.get_or_add_pPr().append(closing.find(f"{qn('w:pPr')}/{qn('w:sectPr')}"))       # en su último párrafo: el marcador
        closing.getparent().remove(closing)
        d = built("seccions", base)
        self.assertAlmostEqual(d.inline_shapes[0].width.cm, 11.59, places=2)
        self.assertEqual(len(d.sections), 3)                                        # y su párrafo no se quita: lleva la sección
        self.assertEqual(flow(d), ["Portada", "", "1 Prova", "Text.", "▣", ""])

    def test_plantilla_con_medidas_raras(self):
        def default(base):
            return base.styles.element.find(f"{qn('w:docDefaults')}/{qn('w:pPrDefault')}/{qn('w:pPr')}/{qn('w:spacing')}")
        base = Document()
        default(base).set(qn("w:after"), "8pt")                             # una medida con unidad: vale, y es espacio
        self.assertIsNone(built("unitat", base).paragraphs[1].paragraph_format.space_after)
        base = Document()
        base.styles["Normal"].paragraph_format.space_after = Pt(0)          # el estilo normal manda sobre lo general
        self.assertEqual(built("zero", base).paragraphs[1].paragraph_format.space_after, Pt(6))
        base = Document()
        base.element.body.remove(base.element.body.find(qn("w:sectPr")))    # sin medidas de página
        self.assertAlmostEqual(built("sense-pagina", base).inline_shapes[0].width.cm, 16, places=2)
        base = Document()
        base.sections[0].left_margin = base.sections[0].right_margin = Cm(11)       # márgenes que se comen la página
        self.assertAlmostEqual(built("sense-lloc", base).inline_shapes[0].width.cm, 16, places=2)

    def test_plantilla_que_no_se_puede_abrir(self):
        fake = TMP / "no-es-un-docx.docx"
        fake.write_text("això no és un document")
        for bad in (TMP / "no-existeix.docx", fake, TMP):
            self.assertFalse(report.template_ok(bad))
            d = Document(report.build(META, entries(), TMP / "sense.docx", template=bad))
            self.assertIn("Índex", texts(d))                                # sale el documento propio
            self.assertEqual(len(d.tables), 1)
        self.assertTrue(report.template_ok(template("bona.docx")))


class Capturas(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.png = Path(shot("pantalla.png", (300, 200))).read_bytes()

    def test_recuadro_rojo_con_aire(self):
        out = Image.open(io.BytesIO(report.highlight(self.png, [(100, 80, 180, 110)])))
        before = Image.open(io.BytesIO(self.png))
        self.assertEqual(out.size, (300, 200))
        for x in (93, 94, 95, 185, 186, 187):                               # 3 px de trazo a cada lado…
            self.assertEqual(out.getpixel((x, 95)), report.RED, x)
        for x in (92, 96, 99, 100, 140, 181, 184, 188):                     # …4 px de aire, y lo de dentro, intacto
            self.assertEqual(out.getpixel((x, 95)), before.getpixel((x, 95)), x)
        self.assertEqual([out.getpixel((140, y)) == report.RED for y in (72, 73, 75, 76, 114, 115, 117, 118)],
                         [False, True, True, False, False, True, True, False])

    def test_en_renglones_apretados_el_recuadro_no_tacha_los_vecinos(self):
        # visto en máquinas reales: el marco de 7 px tachaba el renglón de arriba y el de abajo de una terminal
        from PIL import ImageDraw
        im = Image.new("RGB", (400, 120), (0, 0, 0))
        d = ImageDraw.Draw(im)
        for row in range(6):                                                # renglones cada 16 px, tinta en las filas 3..12
            for col in range(40):
                if not (row == 3 and 18 <= col < 22):                       # hueco a la izquierda del texto que se recuadra
                    d.rectangle((col * 8 + 1, row * 16 + 3, col * 8 + 6, row * 16 + 12), fill=(200, 200, 200))
        buf = io.BytesIO(); im.save(buf, "PNG")
        box = (22 * 8, 3 * 16, 33 * 8, 4 * 16)                              # once letras del renglón 3
        out = Image.open(io.BytesIO(report.highlight(buf.getvalue(), [box]))).convert("RGB")
        red = [(x, y) for y in range(out.height) for x in range(out.width) if out.getpixel((x, y)) == report.RED]
        self.assertTrue(red)
        for x, y in red:                                                    # el trazo no pisa tinta de nadie
            self.assertNotEqual(im.getpixel((x, y)), (200, 200, 200), (x, y))
        ys = [y for _, y in red]
        self.assertGreaterEqual(min(ys), 2 * 16 + 13)                       # por arriba no sube a las letras del renglón 2
        self.assertLessEqual(max(ys), 4 * 16 + 2)                           # ni baja a las del renglón 4
        self.assertLess(min(x for x, _ in red), box[0] - 3)                 # donde hay sitio (a la izquierda) deja aire

    def test_varios_recuadros_y_pegados_al_borde(self):
        out = Image.open(io.BytesIO(report.highlight(self.png, [(0, 0, 40, 20), (250, 180, 300, 200)])))
        self.assertEqual(out.getpixel((0, 10)), report.RED)                 # no cabe el aire: el trazo va en el borde
        self.assertEqual(out.getpixel((299, 190)), report.RED)
        self.assertTrue(any(out.getpixel((x, 10)) == report.RED for x in range(40, 48)))     # el otro lado, con el aire que quepa
        for boxes in ([], [(500, 500, 600, 600)], [(-90, -90, -50, -50)]):   # sin cajas, o fuera de la imagen: queda igual
            self.assertEqual(Image.open(io.BytesIO(report.highlight(self.png, boxes))).tobytes(),
                             Image.open(io.BytesIO(self.png)).convert("RGB").tobytes())

    def test_recorte(self):
        before = Image.open(io.BytesIO(self.png))
        out = Image.open(io.BytesIO(report.crop(self.png, (100, 80, 180, 110))))
        self.assertEqual(out.size, (96, 46))                                # la zona más 8 px por cada lado
        self.assertEqual(out.tobytes(), before.crop((92, 72, 188, 118)).tobytes())
        self.assertEqual(Image.open(io.BytesIO(report.crop(self.png, (100, 80, 180, 110), pad=0))).size, (80, 30))

    def test_recorte_que_se_sale(self):
        self.assertEqual(Image.open(io.BytesIO(report.crop(self.png, (0, 0, 20, 10)))).size, (28, 18))
        self.assertEqual(Image.open(io.BytesIO(report.crop(self.png, (280, 190, 400, 300)))).size, (28, 18))
        self.assertEqual(report.crop(self.png, (500, 500, 600, 600)), self.png)     # fuera de la imagen: se deja como estaba
        self.assertEqual(report.crop(self.png, (50, 50, 50, 50), pad=0), self.png)


def consola(lines, size=(1280, 800)):
    """Una consola de texto inventada: cada letra, un bloque gris en su celda de 8×16 (el recorte solo mira dónde hay
    tinta y qué renglones se le dan)."""
    im = Image.new("RGB", size, (0, 0, 0))
    draw = ImageDraw.Draw(im)
    for r, line in enumerate(lines):
        for c, ch in enumerate(line):
            if ch != " ":
                draw.rectangle((c * 8 + 1, r * 16 + 3, c * 8 + 6, r * 16 + 12), fill=(170, 170, 170))
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def rojos(im):
    return sum(1 for p in im.getdata() if p == report.RED)


class Consola(unittest.TestCase):
    """La captura de una consola de texto (un servidor sin ventanas): recortada a lo escrito y con el dato en rojo."""
    L = ["alumne@servidor:~$ id daw1", "uid=1003(daw1) gid=1004(DAW) groups=1004(DAW),1005(taller)", "alumne@servidor:~$"]
    AVISOS = ["alumne@servidor:~$ id daw1", "uid=1003(daw1) gid=1004(DAW)",
              "alumne@servidor:~$ [ 3724.459649] rcu: INFO: rcu_preempt detected stalls on CPUs/tasks:",
              "[ 3724.459713] rcu:     4-...!: (2 ticks this GP) idle=1db0/0/0x0", "[ 3724.460916] rcu: RCU grace-period kthread stack dump:"]

    def abrir(self, png):
        return Image.open(io.BytesIO(png)).convert("RGB")

    def test_recortada_a_lo_escrito_con_un_minimo_y_aire(self):
        out = self.abrir(report.tidy_console(consola(self.L), self.L))
        self.assertEqual(out.size, (81 * 8 + 12 + 4, 4 * 16 + 8 + 12 + 4))        # como poco 80 columnas y 4 renglones
        self.assertEqual(out.getpixel((5, 5)), (0, 0, 0))                           # aire arriba a la izquierda
        self.assertEqual(out.getpixel((12 + 1, 12 + 3)), (170, 170, 170))           # la primera letra, en su sitio
        self.assertEqual(out.getpixel((12 + 8 + 1, 12 + 16 + 3)), (170, 170, 170))  # y el segundo renglón
        ancha = ["alumne@servidor:~$ " + "x" * 101, "ok"]
        self.assertEqual(self.abrir(report.tidy_console(consola(ancha), ancha)).size, (121 * 8 + 16, 4 * 16 + 8 + 16))

    def test_la_que_ya_llena_la_pantalla_no_se_toca(self):
        llena = ["x" * 160] * 50
        png = consola(llena)
        self.assertEqual(report.tidy_console(png, llena), png)
        self.assertEqual(report.tidy_console(png, []), png)                         # sin nada escrito, tampoco

    def test_sin_los_avisos_del_nucleo_pegados_al_indicador(self):
        """(Prueba de verdad: la máquina soltó avisos «rcu: …» encima del indicador y salieron en el documento.)"""
        self.assertEqual(report.console_rows(self.AVISOS), 2)
        out = self.abrir(report.tidy_console(consola(self.AVISOS), self.AVISOS))
        self.assertEqual(out.size, (664, 88))
        self.assertEqual(out.getpixel((12 + 1, 12 + 16 + 3)), (170, 170, 170))      # lo de la práctica sigue
        for fila in (2, 3):                                                         # los avisos, no
            self.assertEqual(out.getpixel((12 + 1, 12 + 16 * fila + 3)), (0, 0, 0), fila)

    def test_un_dmesg_pedido_a_proposito_si_se_ensena(self):
        pedido = ["alumne@servidor:~$ sudo dmesg | tail -2", "[ 3724.459649] rcu: INFO: x", "[ 3724.459713] rcu: y"]
        self.assertEqual(report.console_rows(pedido), 3)
        self.assertEqual(report.console_rows(pedido + ["alumne@servidor:~$"]), 4)
        self.assertEqual(report.console_rows(["alumne@servidor:~$ [   12.345678] audit: x"]), 1)      # no hay más que eso
        self.assertEqual(report.console_rows(["", "  "]), 0)

    def test_donde_esta_el_dato_comprobado(self):
        f = report.console_find
        a = self.L[1].index("taller")
        self.assertEqual(f(self.L, "taller"), (a * 8, 16, (a + 6) * 8, 32))
        # la orden tecleada también lo lleva: se recuadra lo que CONTESTA la máquina
        self.assertEqual(f(["alumne@servidor:~$ getent group taller", "taller:x:1005:", "alumne@servidor:~$"], "taller"),
                         (0, 16, 48, 32))
        self.assertIsNone(f(["alumne@servidor:~$ echo hola"], "hola"))              # solo está en lo tecleado
        self.assertIsNone(f(["root@servidor:/etc# cat hola.txt", "adeu"], "hola"))
        self.assertIsNone(f(self.L, "no-esta"))
        self.assertIsNone(f(self.L, ""))
        # un dato muy corto, con su renglón entero
        corto = ["alumne@servidor:~$ sudo passwd -S daw1", "daw1 L 2026-12-29 0 99999 7 -1"]
        self.assertEqual(f(corto, "L"), (0, 16, len(corto[1]) * 8, 32))
        # de abajo arriba, y como palabra entera antes que como trozo
        self.assertEqual(f(["eth0 UP", "eth1 LOWER_UP"], "UP"), (0, 0, 7 * 8, 16))
        self.assertEqual(f(["drwxr-xr-x 2 root taller 4096", "drwxrws--- 2 root taller 4096"], "drwxrws---"), (0, 16, 80, 32))
        # alternativas, «.*» y mayúsculas
        self.assertEqual(f(["x", "active"], "activo|active"), (0, 16, 48, 32))
        self.assertEqual(f(["     1  tornavisos 12"], "1.*tornavisos 12"), (5 * 8, 0, 21 * 8, 16))
        self.assertEqual(f(["Active: active (running)"], "ACTIVE (RUNNING)"), (8 * 8, 0, 24 * 8, 16))
        # solo en los renglones que se van a enseñar
        self.assertIsNone(f(self.AVISOS, "rcu", report.console_rows(self.AVISOS)))

    def test_el_recuadro_va_sobre_la_captura_recortada(self):
        caja = report.console_find(self.L, "taller")
        out = self.abrir(report.tidy_console(consola(self.L), self.L, [caja]))
        self.assertEqual(out.size, (664, 88))
        self.assertGreater(rojos(out), 100)
        self.assertEqual(out.getpixel((12 + caja[0] + 1, 12 + 16 + 3)), (170, 170, 170))      # el dato, sin tachar
        self.assertEqual(rojos(out.crop((0, 0, 664, 12 + 8))), 0)                             # nada rojo en el renglón de la orden
        # un recuadro de un renglón que se ha quitado no se dibuja; y sin recorte, se dibuja sobre la pantalla entera
        self.assertEqual(rojos(self.abrir(report.tidy_console(consola(self.AVISOS), self.AVISOS, [(0, 48, 100, 64)]))), 0)
        llena = ["x" * 160] * 50
        self.assertGreater(rojos(self.abrir(report.tidy_console(consola(llena), llena, [(80, 160, 160, 176)]))), 50)


class Idioma(unittest.TestCase):
    """Los rótulos fijos del documento propio, en el idioma de `meta["idioma"]` (catalán si no se dice o no se entiende)."""
    ROWS = {"ca": ["Curs", "Mòdul", "RA", "Activitat", "Alumne", "Professor", "Data"],
            "es": ["Curso", "Módulo", "RA", "Actividad", "Alumno", "Profesor", "Fecha"],
            "en": ["Course", "Module", "RA", "Activity", "Student", "Teacher", "Date"]}
    CARD = {"ca": "Fitxa de l'activitat", "es": "Ficha de la actividad", "en": "Activity sheet"}
    INDEX = {"ca": "Índex", "es": "Índice", "en": "Contents"}
    TEACHER = {"ca": "Professor: ", "es": "Profesor: ", "en": "Teacher: "}
    PAGE = {"ca": "Pàgina ", "es": "Página ", "en": "Page "}
    LANG = {"ca": "ca-ES", "es": "es-ES", "en": "en-GB"}

    def make(self, name, **extra):
        return Document(report.build(META | extra, entries(), TMP / f"idioma-{name}.docx"))

    def lang_of(self, d):
        return d.styles.element.find(f"{qn('w:docDefaults')}/{qn('w:rPrDefault')}/{qn('w:rPr')}/{qn('w:lang')}").get(qn("w:val"))

    def check(self, d, code):
        first = [p.text for p in d.paragraphs]
        self.assertIn(self.INDEX[code], first)
        self.assertEqual([p.text for p in d.paragraphs if p.style.name == "Heading 1"][0], self.CARD[code])
        self.assertEqual([row.cells[0].text for row in d.tables[0].rows], self.ROWS[code])
        self.assertIn(self.TEACHER[code] + META["professor"], first)
        self.assertEqual(d.sections[0].footer.paragraphs[0].runs[0].text, self.PAGE[code])
        self.assertEqual(self.lang_of(d), self.LANG[code])
        for other in {"ca", "es", "en"} - {code}:       # y ningún rótulo de los otros idiomas
            self.assertNotIn(self.CARD[other], first)
            self.assertNotIn(self.INDEX[other], first)

    def test_castellano_e_ingles(self):
        for code in ("es", "en"):
            self.check(self.make(code, idioma=code), code)

    def test_catalan_con_la_clave_y_sin_ella(self):
        self.check(self.make("ca", idioma="ca"), "ca")
        self.check(self.make("sense"), "ca")

    def test_titulo_por_defecto(self):
        for code, title in (("ca", "Pràctica"), ("es", "Práctica"), ("en", "Practice")):
            d = Document(report.build({"idioma": code}, [], TMP / f"idioma-titol-{code}.docx"))
            self.assertEqual(d.core_properties.title, title)
            self.assertEqual(d.paragraphs[0].text, title)

    def test_valores_raros_son_catalan(self):
        for rare in ("fr", None, 7, "", "ES", ["es"]):
            d = self.make("rar", idioma=rare)
            self.check(d, "ca")

    def test_catalan_identico_con_y_sin_la_clave(self):
        import zipfile
        outs = {}
        for key, extra in (("sense", {}), ("ca", {"idioma": "ca"}), ("rar", {"idioma": "fr"})):
            path = report.build(META | extra, entries(), TMP / f"ident-{key}.docx")
            with zipfile.ZipFile(path) as z:
                outs[key] = {n: z.read(n) for n in z.namelist()
                             if n in ("word/document.xml", "word/styles.xml") or n.startswith(("word/header", "word/footer"))}
        self.assertTrue(any(n.startswith("word/footer") for n in outs["sense"]))
        self.assertEqual(outs["sense"], outs["ca"])
        self.assertEqual(outs["sense"], outs["rar"])

    def test_la_plantilla_no_cambia_con_el_idioma(self):
        base = Document()
        base.add_paragraph("{{TITOL}}")
        base.add_paragraph("{{CONTINGUT}}")
        base.save(str(TMP / "idioma-plantilla.docx"))
        outs = [texts(Document(report.build(META | extra, entries(), TMP / f"idioma-pl-{n}.docx",
                                            template=TMP / "idioma-plantilla.docx")))
                for n, extra in enumerate(({}, {"idioma": "es"}, {"idioma": "en"}))]
        self.assertEqual(outs[0], outs[1])
        self.assertEqual(outs[0], outs[2])


if __name__ == "__main__":
    unittest.main()
