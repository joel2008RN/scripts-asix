import testkit  # noqa: F401
import io
import json
import os
import re
import shutil
import stat
import sys
import threading
import time
import types
import unittest
import zipfile
from pathlib import Path
from unittest import mock

# mientras la zona B no rellena peligro.py: lo mínimo que usa conversaciones (las expresiones del contrato)
_doble = types.ModuleType("peligro")
_CLAVES = re.compile(r"AIza[0-9A-Za-z_\-]{30,}|nvapi-[A-Za-z0-9_\-]{20,}|sk-[A-Za-z0-9_\-]{20,}")
_doble.quitar_claves = lambda t: _CLAVES.sub("(clave quitada)", t or "")
try:
    import peligro
    peligro.quitar_claves("x")
    PELIGRO = peligro
except (ImportError, NotImplementedError):
    sys.modules.setdefault("peligro", _doble)
    PELIGRO = _doble

import conversaciones as cv  # noqa: E402

CLAVE = "nvapi-" + "PRUEBA0123456789abcdefXYZ"      # forma de clave de NVIDIA, inventada


def zip_de(archivos):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for nombre, datos in archivos.items():
            zf.writestr(nombre, datos)
    return buf.getvalue()


W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def docx(parrafos, tabla=(), imagenes=0, extra=""):
    p = "".join(f"<w:p><w:r><w:t>{t}</w:t></w:r></w:p>" for t in parrafos)
    filas = "".join("<w:tr>" + "".join(f"<w:tc><w:p><w:r><w:t>{c}</w:t></w:r></w:p></w:tc>" for c in fila) + "</w:tr>"
                    for fila in tabla)
    t = f"<w:tbl>{filas}</w:tbl>" if tabla else ""
    img = "<w:p><w:r><w:drawing/></w:r></w:p>" * imagenes
    xml = f'<?xml version="1.0" encoding="UTF-8"?><w:document {W}><w:body>{p}{t}{img}{extra}</w:body></w:document>'
    return zip_de({"[Content_Types].xml": "<Types/>", "word/document.xml": xml})


def odt(parrafos, tabla=(), imagenes=0):
    ns = ('xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
          'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
          'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
          'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"')
    p = "".join(f"<text:p>{t}</text:p>" for t in parrafos)
    filas = "".join("<table:table-row>" + "".join(f"<table:table-cell><text:p>{c}</text:p></table:table-cell>" for c in fila)
                    + "</table:table-row>" for fila in tabla)
    t = f"<table:table>{filas}</table:table>" if tabla else ""
    img = '<text:p><draw:frame><draw:image/></draw:frame></text:p>' * imagenes
    xml = (f'<?xml version="1.0" encoding="UTF-8"?><office:document-content {ns}><office:body><office:text>'
           f'<text:h>Títol</text:h>{p}{t}{img}<text:p>a<text:s text:c="3"/>b</text:p></office:text></office:body>'
           '</office:document-content>')
    return zip_de({"mimetype": "application/vnd.oasis.opendocument.text", "content.xml": xml})


def pdf(texto):
    """Un PDF mínimo hecho a mano (una página con una línea), con su tabla de posiciones bien calculada."""
    flujo = f"BT /F1 18 Tf 20 100 Td ({texto}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 200] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(flujo) + flujo + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, pos = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        pos.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % p for p in pos)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)


def imagen(formato):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), (13, 122, 114)).save(buf, formato)
    return buf.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.data = Path(testkit.TMP) / f"datos-{self.id().rsplit('.', 1)[-1]}"
        self.env = mock.patch.dict(os.environ, {"SCRIPTS_ASIX_DATA": str(self.data)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(shutil.rmtree, self.data, True)
        self.enterContext(mock.patch.object(cv, "peligro", PELIGRO))

    def modo(self, p):
        return stat.S_IMODE(os.stat(p).st_mode)


class Disco(Base):
    def test_la_carpeta_se_calcula_en_cada_uso(self):
        self.assertEqual(cv.carpeta(), self.data / "asistente")
        otra = Path(testkit.TMP) / "otra-data"
        with mock.patch.dict(os.environ, {"SCRIPTS_ASIX_DATA": str(otra)}):
            self.assertEqual(cv.carpeta(), otra / "asistente")
        shutil.rmtree(otra, True)
        self.assertEqual(self.modo(cv.carpeta()), 0o700)

    def test_nueva_se_guarda_0600_y_se_lee(self):
        c = cv.nueva()
        self.assertTrue(cv.id_valido(c["id"]))
        ruta = cv.carpeta() / "conversaciones" / f"{c['id']}.json"
        self.assertEqual(self.modo(ruta), 0o600)
        self.assertEqual(self.modo(ruta.parent), 0o700)
        back = cv.cargar(c["id"])
        self.assertEqual((back["v"], back["mensajes"], back["tarea"], back["resultados"], back["resumen_hasta"]), (1, [], None, {}, 0))
        self.assertTrue(cv.existe(c["id"]))

    def test_escritura_atomica_si_falla_queda_como_antes(self):
        c = cv.nueva()
        cv.guardar_tarea(c["id"], {"id": "3c4d5e6f7a8b", "estado": "abierta"})
        antes = (cv.carpeta() / "conversaciones" / f"{c['id']}.json").read_bytes()
        with mock.patch.object(cv.os, "replace", side_effect=OSError("disco lleno")):
            with self.assertRaises(OSError):
                cv.guardar_tarea(c["id"], {"id": "3c4d5e6f7a8b", "estado": "terminada"})
        carpeta = cv.carpeta() / "conversaciones"
        self.assertEqual((carpeta / f"{c['id']}.json").read_bytes(), antes)
        self.assertEqual([p.name for p in carpeta.iterdir()], [f"{c['id']}.json"])      # ni rastro del temporal
        self.assertEqual(cv.cargar(c["id"])["tarea"]["estado"], "abierta")

    def test_ids_malos_no_tocan_el_disco(self):
        malos = ["../" + "a" * 9, "ABCDEF123456", "abcdef12345", "abcdef1234567", "abcdef12345g", "", None, 123, "a/b/c/d/e/f/"]
        for m in malos:
            self.assertFalse(cv.id_valido(m), m)
            with self.assertRaises(ValueError):
                cv.cargar(m)
            with self.assertRaises(ValueError):
                cv.borrar(m)
            with self.assertRaises(ValueError):
                cv.guardar_tarea(m, {})
            with self.assertRaises((ValueError, FileNotFoundError)):
                cv.adjunto_guardar(m, "a.txt", b"hola")
            self.assertFalse(cv.existe(m))
        c = cv.nueva()
        with self.assertRaises(FileNotFoundError):
            cv.adjunto_meta(c["id"], "../../x")
        self.assertIsNone(cv.resultado(c["id"], "../x"))
        self.assertFalse((self.data / "a").exists())
        self.assertLessEqual({p.name for p in cv.carpeta().iterdir()}, {"adjuntos", "conversaciones"})

    def test_que_no_existe(self):
        with self.assertRaises(FileNotFoundError):
            cv.cargar("abcdefabcdef")
        with self.assertRaises(FileNotFoundError):
            cv.borrar("abcdefabcdef")
        with self.assertRaises(FileNotFoundError):
            cv.renombrar("abcdefabcdef", "x")
        with self.assertRaises(FileNotFoundError):
            cv.adjunto_guardar("abcdefabcdef", "a.txt", b"hola")

    def test_lista_titulo_renombrar(self):
        horas = iter(f"2026-12-24T10:{m:02d}:00" for m in range(60))      # las fechas van por segundos: un reloj de mentira
        self.enterContext(mock.patch.object(cv, "_ahora", lambda: next(horas)))
        a = cv.nueva()
        b = cv.nueva()
        cv.CANAL.emitir(a["id"], {"tipo": "alumno", "id": "m-0a1b2c3d4e5f", "texto": "¿Qué IP\ntiene   el servidor? " + "x" * 80,
                                  "modo": "hacer", "adjuntos": []})
        cv.CANAL.emitir(a["id"], {"tipo": "alumno", "id": "m-1a1b2c3d4e5f", "texto": "otra", "modo": "hacer", "adjuntos": []})
        lst = cv.lista()
        self.assertEqual([c["id"] for c in lst], [a["id"], b["id"]])      # la última tocada primero
        self.assertEqual(lst[0]["n"], 2)
        self.assertEqual(lst[0]["titulo"], ("¿Qué IP tiene el servidor? " + "x" * 80)[:60])
        self.assertEqual(lst[1], {"id": b["id"], "titulo": "Conversación nueva", "actualizada": b["actualizada"], "n": 0})
        cv.renombrar(a["id"], "  IP del\nservidor ")
        self.assertEqual(cv.cargar(a["id"])["titulo"], "IP del servidor")
        for malo in ("", "   ", "x" * 81):
            with self.assertRaises(ValueError):
                cv.renombrar(a["id"], malo)
        cv.renombrar(a["id"], "x" * 80)

    def test_borrar_se_lleva_los_adjuntos(self):
        c = cv.nueva()
        meta = cv.adjunto_guardar(c["id"], "enunciado.txt", "Crea el usuario prova1".encode())
        self.assertTrue((cv.carpeta() / "adjuntos" / c["id"] / f"{meta['id']}.txt").exists())
        cv.borrar(c["id"])
        self.assertFalse((cv.carpeta() / "conversaciones" / f"{c['id']}.json").exists())
        self.assertFalse((cv.carpeta() / "adjuntos" / c["id"]).exists())
        self.assertNotIn(c["id"], [x["id"] for x in cv.lista()])

    def test_resumen_y_resultados(self):
        c = cv.nueva()
        cv.guardar_resumen(c["id"], "Pidió la IP.", 6)
        self.assertEqual((cv.cargar(c["id"])["resumen"], cv.cargar(c["id"])["resumen_hasta"]), ("Pidió la IP.", 6))
        capturas = [f"/x/{i}.png" for i in range(6)]
        cv.guardar_resultado(c["id"], "3c4d5e6f7a8b", {"word": "/x/P.docx", "carpeta": "/x", "capturas": capturas})
        r = cv.resultado(c["id"], "3c4d5e6f7a8b")
        self.assertEqual((r["word"], r["carpeta"], len(r["capturas"])), ("/x/P.docx", "/x", 4))
        self.assertIsNone(cv.resultado(c["id"], "000000000000"))
        with self.assertRaises(ValueError):
            cv.guardar_resultado(c["id"], "../tarea", {})

    def test_ajustes(self):
        B = {"arranque": "cuenta", "segundos": 5, "buscar": True, "ordenador": False}      # (PC-2: apagado por defecto)
        self.assertEqual(cv.ajustes(), B)
        self.assertEqual(cv.guardar_ajustes({"arranque": "clic"}), {**B, "arranque": "clic"})
        self.assertEqual(cv.guardar_ajustes({"segundos": 15}), {**B, "arranque": "clic", "segundos": 15})
        for malo in ({"segundos": 2}, {"segundos": 16}, {"segundos": "5"}, {"segundos": True}, {"segundos": 4.5}, {"arranque": "ya"},
                     {"buscar": "no"}, {"buscar": 0}, {"buscar": None},
                     {"ordenador": "si"}, {"ordenador": 1}, {"ordenador": None}, {"ordenador": "true"}):
            with self.assertRaises(ValueError, msg=malo):
                cv.guardar_ajustes(malo)
        self.assertEqual(cv.ajustes(), {**B, "arranque": "clic", "segundos": 15})
        self.assertEqual(cv.guardar_ajustes({"buscar": False})["buscar"], False)
        self.assertEqual(cv.ajustes()["buscar"], False)
        self.assertEqual(self.modo(cv.carpeta() / "ajustes.json"), 0o600)
        self.assertEqual(cv.guardar_ajustes({"ordenador": True})["ordenador"], True)
        self.assertEqual(cv.ajustes()["ordenador"], True)
        self.assertEqual(cv.guardar_ajustes({"buscar": True}), {**B, "arranque": "clic", "segundos": 15, "ordenador": True})
        (cv.carpeta() / "ajustes.json").write_text('{"arranque": "raro", "segundos": 99, "buscar": "x", "ordenador": "x"}')
        self.assertEqual(cv.ajustes(), B)
        (cv.carpeta() / "ajustes.json").write_text('{"ordenador": 1}')
        self.assertIs(cv.ajustes()["ordenador"], False)
        (cv.carpeta() / "ajustes.json").write_text('basura {')
        self.assertEqual(cv.ajustes(), B)

    def test_la_franja_del_ordenador_no_se_guarda(self):
        """(PC-2) El evento «pc» («usando» / «libre») va a la página en vivo pero no se guarda en la conversación."""
        c = cv.nueva()["id"]
        cv.CANAL.emitir(c, {"tipo": "pc", "estado": "usando", "tarea": "a" * 12})
        cv.CANAL.emitir(c, {"tipo": "aviso", "id": "w-" + "b" * 12, "texto": "hola"})
        self.assertIn("pc", cv.NO_PERSISTENTES)
        tipos = [m.get("tipo") for m in cv.cargar(c).get("mensajes") or []]
        self.assertNotIn("pc", tipos)
        self.assertIn("aviso", tipos)

    def test_hay_pdf(self):
        with mock.patch.object(cv.shutil, "which", return_value=None):
            self.assertFalse(cv.hay_pdf())
        with mock.patch.object(cv.shutil, "which", return_value="/usr/bin/pdftotext"):
            self.assertTrue(cv.hay_pdf())


class Adjuntos(Base):
    def setUp(self):
        super().setUp()
        self.c = cv.nueva()["id"]

    def guardar(self, nombre, datos):
        return cv.adjunto_guardar(self.c, nombre, datos)

    def test_docx_con_parrafos_tabla_e_imagenes(self):
        m = self.guardar("enunciado.docx", docx(["Pràctica 3", "Crea l'usuari prova1"], [["Usuari", "Grup"], ["prova1", "alumnes"]], 3))
        self.assertEqual((m["clase"], m["aviso"], m["clave_quitada"]), ("texto", "tiene 3 imágenes que no puedo leer", False))
        texto = cv.adjunto_texto(self.c, m["id"])
        self.assertIn("Pràctica 3\nCrea l'usuari prova1", texto)
        self.assertIn("Usuari | Grup\nprova1 | alumnes", texto)
        self.assertEqual(m["chars"], len(texto))
        self.assertEqual(cv.adjunto_meta(self.c, m["id"])["nombre"], "enunciado.docx")
        self.assertEqual(self.guardar("b.docx", docx(["x"], imagenes=1))["aviso"], "tiene 1 imagen que no puedo leer")
        self.assertEqual(self.guardar("c.docx", docx(["x"]))["aviso"], "")

    def test_odt(self):
        m = self.guardar("enunciat.odt", odt(["Configura la xarxa"], [["IP", "Màscara"], ["10.0.0.1", "255.0.0.0"]], 2))
        texto = cv.adjunto_texto(self.c, m["id"])
        self.assertIn("Títol\nConfigura la xarxa", texto)
        self.assertIn("IP | Màscara\n10.0.0.1 | 255.0.0.0", texto)
        self.assertIn("a   b", texto)
        self.assertEqual(m["aviso"], "tiene 2 imágenes que no puedo leer")

    def test_txt_utf8_latin1_y_md(self):
        m = self.guardar("a.txt", "Configuració de la xarxa".encode("latin-1"))
        self.assertEqual(cv.adjunto_texto(self.c, m["id"]), "Configuració de la xarxa")
        m = self.guardar("b.md", "\ufeff# Títol\n\n\n\n\ntext  ".encode("utf-8"))
        self.assertEqual(cv.adjunto_texto(self.c, m["id"]), "# Títol\n\ntext")

    @unittest.skipUnless(shutil.which("pdftotext"), "sin pdftotext no se leen PDF")
    def test_pdf(self):
        m = self.guardar("enunciat.pdf", pdf("Crea el usuario prova1"))
        self.assertIn("Crea el usuario prova1", cv.adjunto_texto(self.c, m["id"]))

    def test_pdf_sin_lector(self):
        with mock.patch.object(cv, "hay_pdf", return_value=False):
            with self.assertRaises(ValueError) as e:
                self.guardar("enunciat.pdf", pdf("Hola"))
        self.assertEqual(str(e.exception), "No puedo leer PDF en este PC. Guárdalo como .docx o .txt.")

    def test_imagenes_por_su_firma(self):
        png, jpg = imagen("PNG"), imagen("JPEG")
        m = self.guardar("captura.png", png)
        self.assertEqual((m["clase"], m["mime"], m["chars"]), ("imagen", "image/png", 0))
        self.assertEqual(cv.adjunto_bytes(self.c, m["id"]), (png, "image/png"))
        m = self.guardar("foto.txt", jpg)           # el nombre engaña; manda la firma
        self.assertEqual((m["clase"], m["mime"]), ("imagen", "image/jpeg"))
        self.assertEqual(cv.adjunto_bytes(self.c, m["id"])[0], jpg)
        with self.assertRaises(ValueError):
            cv.adjunto_texto(self.c, m["id"])
        t = self.guardar("a.txt", b"hola")
        with self.assertRaises(ValueError):
            cv.adjunto_bytes(self.c, t["id"])
        i = cv.imagen_guardar(self.c, png, "pantalla de Ubuntu Server.png")
        self.assertEqual(cv.adjunto_bytes(self.c, i["id"]), (png, "image/png"))
        with self.assertRaises(ValueError):
            cv.imagen_guardar(self.c, b"no soy png", "x.png")

    def test_tipos_que_no_se_leen(self):
        casos = [("programa.exe", b"MZ\x90\x00", cv.E_TIPO), ("vacio.txt", b"", cv.E_VACIO), ("blancos.txt", b"  \n\t ", cv.E_VACIO),
                 ("falsa.png", b"esto no es una imagen", cv.E_VACIO), ("roto.docx", b"PK no es un zip", cv.E_VACIO),
                 ("sin_documento.docx", zip_de({"otra.xml": "<a/>"}), cv.E_VACIO), ("falso.pdf", b"hola", cv.E_VACIO),
                 ("vacio.docx", docx([]), cv.E_VACIO)]
        for nombre, datos, error in casos:
            with self.assertRaises(ValueError, msg=nombre) as e:
                self.guardar(nombre, datos)
            self.assertEqual(str(e.exception), error, nombre)
        self.assertEqual(cv.E_TIPO, "Ese tipo de archivo no lo leo. Sirven .txt, .md, .docx, .odt, .pdf, .png y .jpg.")
        self.assertEqual(cv.E_VACIO, "El archivo está vacío o no se puede leer.")
        self.assertEqual(list((cv.carpeta() / "adjuntos" / self.c).glob("*")), [])      # nada a medias en el disco

    def test_demasiado_grande(self):
        with self.assertRaises(ValueError) as e:
            self.guardar("a.txt", b"x" * (cv.MAX_ADJUNTO + 1))
        self.assertEqual(str(e.exception), "Demasiado grande.")

    def test_xml_gigante_o_con_entidades(self):
        gigante = zip_de({"word/document.xml": f"<w:document {W}><w:body>" + " " * (21 * 1024 * 1024) + "</w:body></w:document>"})
        self.assertLess(len(gigante), 200_000)        # comprimido es pequeño: la trampa está dentro
        with self.assertRaises(ValueError) as e:
            self.guardar("bomba.docx", gigante)
        self.assertEqual(str(e.exception), "Demasiado grande.")
        risas = ('<?xml version="1.0"?><!DOCTYPE w [<!ENTITY a "jajajajaja"><!ENTITY b "&a;&a;&a;&a;&a;&a;">]>'
                 f'<w:document {W}><w:body><w:p><w:r><w:t>&b;&b;&b;</w:t></w:r></w:p></w:body></w:document>')
        with self.assertRaises(ValueError) as e:
            self.guardar("risas.docx", zip_de({"word/document.xml": risas}))
        self.assertEqual(str(e.exception), cv.E_VACIO)

    def test_clave_en_un_adjunto_se_quita_y_se_avisa(self):
        for nombre, datos in (("enunciado.txt", f"Pon esta clave: {CLAVE}\nY sigue.".encode()),
                              ("enunciado.docx", docx(["Mi clave", CLAVE]))):
            m = self.guardar(nombre, datos)
            self.assertTrue(m["clave_quitada"], nombre)
            self.assertIn("He quitado del adjunto algo que parecía una clave.", m["aviso"])
            texto = cv.adjunto_texto(self.c, m["id"])
            self.assertNotIn(CLAVE, texto)
            self.assertIn("(clave quitada)", texto)
        for p in (cv.carpeta() / "adjuntos" / self.c).iterdir():        # tampoco se queda el archivo original con la clave
            self.assertNotIn(CLAVE.encode(), p.read_bytes(), p.name)
            self.assertEqual(self.modo(p), 0o600, p.name)

    def test_texto_largo_se_avisa_y_se_corta(self):
        m = self.guardar("largo.txt", ("palabra " * 40_000).encode())
        self.assertIn("cortado: solo uso las primeras 30.000 letras", m["aviso"])
        self.assertLessEqual(len(cv.adjunto_texto(self.c, m["id"])), cv.TOPE_TEXTO)
        avisos = self.guardar("ambos.docx", docx(["x " * 40_000], imagenes=3))["aviso"]
        self.assertEqual(avisos, "tiene 3 imágenes que no puedo leer; cortado: solo uso las primeras 30.000 letras")

    def test_pag9_se_borran_las_vacias_viejas_y_nada_mas(self):
        """PAG-9 (nota de D1): al arrancar se borran las conversaciones sin mensajes ni tarea de hace más de un día; las
        de hoy, las que tienen algo y la que trabaja se quedan."""
        import datetime as dt
        vieja = (dt.datetime.now() - dt.timedelta(days=2)).isoformat(timespec="seconds")
        ids = {k: cv.nueva()["id"] for k in ("vacia_vieja", "vacia_hoy", "con_mensaje", "con_tarea", "trabaja")}
        self.guardar("enunciado.txt", b"Enunciat")      # (self.c: con un adjunto pero sin mensajes, y de hoy)
        for k in ("vacia_vieja", "con_mensaje", "con_tarea", "trabaja"):
            ruta = cv._ruta(ids[k])
            c = json.loads(ruta.read_text(encoding="utf-8"))
            c["actualizada"] = vieja
            if k == "con_mensaje":
                c["mensajes"] = [{"tipo": "alumno", "texto": "hola"}]
            if k == "con_tarea":
                c["tarea"] = {"id": "3c4d5e6f7a8b"}
            cv._json(ruta, c)
        adj = cv._adjuntos(ids["vacia_vieja"])
        (adj / "x.txt").write_text("x")
        self.assertEqual(cv.limpiar_vacias(menos={ids["trabaja"]}), 1)
        self.assertFalse(cv.existe(ids["vacia_vieja"]))
        self.assertFalse(adj.exists())
        for k in ("vacia_hoy", "con_mensaje", "con_tarea", "trabaja"):
            self.assertTrue(cv.existe(ids[k]), k)
        self.assertTrue(cv.existe(self.c))

    def test_age8_el_aviso_de_corte_da_la_cifra_del_corte_de_verdad(self):
        """AGE-8 (nota de B1): el agente y el escritor usan 30.000 letras de los adjuntos; el aviso dice esa cifra y sale
        ya con 31.000 letras (antes, con 60.000, un enunciado de 45.000 se cortaba sin avisar)."""
        import herramientas
        self.assertEqual(cv.AVISO_CORTE, herramientas.MAX_ADJUNTOS_ESCRITOR)
        m = self.guardar("enunciat.txt", ("a" * 31_000).encode())
        self.assertEqual(m["aviso"], cv.A_CORTE)
        self.assertIn("30.000", cv.A_CORTE)
        self.assertEqual(self.guardar("curt.txt", ("a" * 29_000).encode())["aviso"], "")

    def test_odt_con_bomba_de_espacios_no_gasta_memoria(self):
        """SEG-7: <text:s text:c="N"/> con N enorme. Antes se montaba una cadena de N espacios y luego se recortaba: un .odt de
        400 bytes pedía gigas. Ahora N tiene tope (200) y se cuenta lo leído mientras se lee."""
        import tracemalloc
        datos = odt(['Hola<text:s text:c="5000000"/>a<text:s text:c="5000000"/>b<text:s text:c="5000000"/>c'])
        self.assertLess(len(datos), 1000)
        tracemalloc.start()
        try:
            m = self.guardar("enunciat.odt", datos)
            pico = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(pico, 8 * 1024 * 1024, pico)          # sin el tope: más de 15 millones de espacios en memoria
        texto = cv.adjunto_texto(self.c, m["id"])
        self.assertIn("Hola" + " " * 200 + "a" + " " * 200 + "b" + " " * 200 + "c", texto)   # se lee entero, sin perder nada
        self.assertLess(m["chars"], 1000)
        self.assertNotIn("cortado", m["aviso"])
        # N que no es un número: un espacio, no un error raro de Python
        m = self.guardar("raro.odt", odt(['Hola<text:s text:c="mucho"/>adios<text:s text:c="-5"/>!']))
        self.assertIn("Hola adios!", cv.adjunto_texto(self.c, m["id"]))

    def test_docx_y_odt_dejan_de_leer_al_llegar_al_tope(self):
        """SEG-7: el tope se aplica mientras se lee (en _docx y en _odt), no al final sobre todo lo juntado."""
        largo = "x" * (cv.TOPE_LECTURA * 3)
        texto, _ = cv._oficina(docx([largo, "fin"]), cv._docx)
        self.assertLessEqual(len(texto), cv.TOPE_LECTURA + 2)
        texto, _ = cv._oficina(docx([], tabla=[["celda " * 1000] * 3] * 200), cv._docx)
        self.assertLessEqual(len(texto), cv.TOPE_LECTURA + 10)
        muchos = '<text:s text:c="200"/>' * 20_000            # 4 millones de espacios desde ~0,5 MB de XML
        texto, _ = cv._oficina(odt(["a" + muchos + "b"]), cv._odt)
        self.assertLessEqual(len(texto), cv.TOPE_LECTURA + 10)
        texto, _ = cv._oficina(odt([], tabla=[["celda " * 1000] * 3] * 200), cv._odt)
        self.assertLessEqual(len(texto), cv.TOPE_LECTURA + 10)
        m = self.guardar("largo.docx", docx([largo]))           # y el alumno lo ve como siempre: cortado y avisado
        self.assertIn("cortado: solo uso las primeras 30.000 letras", m["aviso"])
        self.assertEqual(m["chars"], cv.TOPE_TEXTO)

    def test_txt_en_utf16_del_bloc_de_notas(self):
        """REC-11: el «Unicode» del Bloc de notas (UTF-16 con BOM) se lee bien; sin BOM, error claro en vez de basura."""
        frase = "Crea l'usuari prova1 a Ubuntu Server i comprova que existeix."
        for codif in ("utf-16", "utf-16-le", "utf-16-be"):
            datos = frase.encode(codif)
            if codif != "utf-16":
                datos = (b"\xff\xfe" if codif.endswith("le") else b"\xfe\xff") + datos
            m = self.guardar("enunciat.txt", datos)
            self.assertEqual(cv.adjunto_texto(self.c, m["id"]), frase, codif)
            self.assertEqual((m["chars"], m["aviso"]), (len(frase), ""), codif)
        for nombre, datos in (("sin_bom.txt", frase.encode("utf-16-le")), ("impar.txt", frase.encode("utf-16") + b"x"),
                              ("binario.md", b"hola\x00\x00\x00mundo")):
            with self.assertRaises(ValueError, msg=nombre) as e:
                self.guardar(nombre, datos)
            self.assertEqual(str(e.exception), cv.E_VACIO, nombre)

    def test_el_nombre_se_limpia(self):
        m = self.guardar("../../etc/passwd\x07.txt", b"hola")
        self.assertEqual(m["nombre"], "passwd.txt")
        sufijos = sorted(p.suffix for p in (cv.carpeta() / "adjuntos" / self.c).iterdir())
        self.assertEqual(sufijos, [".json", ".txt"])      # de un .txt basta su texto


class CanalEventos(Base):
    def setUp(self):
        super().setUp()
        self.canal = cv.Canal()
        self.c = cv.nueva()["id"]

    def test_seq_crece_y_lleva_conv_y_hora(self):
        a = self.canal.emitir(self.c, {"tipo": "pensando", "texto": "Pensando…"})
        b = self.canal.emitir("bbbbbbbbbbbb", {"tipo": "pensando", "texto": "Pensando…"})
        c = self.canal.emitir(self.c, {"tipo": "aviso", "id": "a-000000000001", "texto": "x", "nivel": "info"})
        self.assertLess(a["seq"], b["seq"])
        self.assertLess(b["seq"], c["seq"])
        self.assertEqual(self.canal.ultimo(), c["seq"])
        self.assertEqual((a["conv"], a["tipo"]), (self.c, "pensando"))
        self.assertRegex(a["t"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d$")
        self.assertEqual([e["seq"] for e in self.canal.leer(self.c, 0, 0)], [a["seq"], c["seq"]])
        self.assertEqual([e["seq"] for e in self.canal.leer(self.c, a["seq"], 0)], [c["seq"]])

    def test_solo_se_guardan_los_persistentes_y_el_mismo_id_sustituye(self):
        for tipo in ("pensando", "trozo", "espera", "fin_turno", "recargar"):
            self.canal.emitir(self.c, {"tipo": tipo, "id": "x-000000000000", "texto": "no se guarda"})
        self.canal.emitir(self.c, {"tipo": "plan", "id": "plan-3c4d5e6f7a8b", "objetivo": "A", "pasos": []})
        self.canal.emitir(self.c, {"tipo": "aviso", "id": "a-000000000001", "texto": "en medio", "nivel": "info"})
        self.canal.emitir(self.c, {"tipo": "plan", "id": "plan-3c4d5e6f7a8b", "objetivo": "B", "pasos": []})
        msgs = cv.cargar(self.c)["mensajes"]
        self.assertEqual([(m["tipo"], m.get("objetivo")) for m in msgs], [("plan", "B"), ("aviso", None)])
        self.assertTrue(all("seq" in m for m in msgs))
        self.assertNotIn("no se guarda", json.dumps(msgs))

    def test_leer_espera_a_que_llegue_algo(self):
        t0 = time.monotonic()
        self.assertEqual(self.canal.leer(self.c, self.canal.ultimo(), 0.3), [])
        self.assertGreaterEqual(time.monotonic() - t0, 0.25)
        desde = self.canal.ultimo()
        threading.Timer(0.2, self.canal.emitir, (self.c, {"tipo": "trozo", "id": "r-1", "texto": "hola"})).start()
        t0 = time.monotonic()
        evs = self.canal.leer(self.c, desde, 5)
        self.assertEqual([e["texto"] for e in evs], ["hola"])
        self.assertLess(time.monotonic() - t0, 2)
        # un evento de OTRA conversación no despierta con nada
        threading.Timer(0.1, self.canal.emitir, ("bbbbbbbbbbbb", {"tipo": "trozo", "id": "r-2", "texto": "x"})).start()
        self.assertEqual(self.canal.leer(self.c, evs[-1]["seq"], 0.4), [])

    def test_recargar_si_se_pide_algo_que_ya_no_esta(self):
        with mock.patch.object(cv, "EN_MEMORIA", 5):
            primero = self.canal.emitir(self.c, {"tipo": "trozo", "id": "r-1", "texto": "0"})
            for i in range(1, 8):
                self.canal.emitir(self.c, {"tipo": "trozo", "id": "r-1", "texto": str(i)})
        r = self.canal.leer(self.c, primero["seq"], 0)
        self.assertEqual([e["tipo"] for e in r], ["recargar"])
        self.assertEqual(len(self.canal.leer(self.c, self.canal.ultimo() - 3, 0)), 3)
        # de antes de arrancar el servidor (otra vuelta del canal): también recargar
        self.assertEqual(self.canal.leer(self.c, 5, 0)[0]["tipo"], "recargar")

    def test_parcial(self):
        self.assertIsNone(self.canal.parcial(self.c))
        self.canal.emitir(self.c, {"tipo": "trozo", "id": "r-1a2b3c4d5e6f", "texto": "## RAID 0\n"})
        self.canal.emitir(self.c, {"tipo": "trozo", "id": "r-1a2b3c4d5e6f", "texto": "reparte"})
        self.assertEqual(self.canal.parcial(self.c), {"id": "r-1a2b3c4d5e6f", "texto": "## RAID 0\nreparte"})
        self.canal.emitir(self.c, {"tipo": "trozo", "id": "r-1a2b3c4d5e6f", "texto": "x" * 5000})
        self.assertEqual(len(self.canal.parcial(self.c)["texto"]), 3000)
        self.canal.emitir(self.c, {"tipo": "respuesta", "id": "r-1a2b3c4d5e6f", "texto": "## RAID 0\nreparte", "motor": "Gemini"})
        self.assertIsNone(self.canal.parcial(self.c))

    def test_dos_escritores_a_la_vez_no_se_pisan(self):
        def eventos():
            for i in range(60):
                self.canal.emitir(self.c, {"tipo": "aviso", "id": f"a-{i:012x}", "texto": str(i), "nivel": "info"})

        def tareas():
            for i in range(60):
                cv.guardar_tarea(self.c, {"id": "3c4d5e6f7a8b", "estado": "abierta", "n": i})
                cv.guardar_resumen(self.c, f"resumen {i}", i)

        hilos = [threading.Thread(target=eventos), threading.Thread(target=tareas)]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join(30)
        conv = cv.cargar(self.c)
        self.assertEqual([m["texto"] for m in conv["mensajes"]], [str(i) for i in range(60)])
        self.assertEqual((conv["tarea"]["n"], conv["resumen"]), (59, "resumen 59"))

    def test_conversacion_borrada_solo_reparte(self):
        cv.borrar(self.c)
        ev = self.canal.emitir(self.c, {"tipo": "aviso", "id": "a-000000000009", "texto": "x", "nivel": "info"})
        self.assertEqual(self.canal.leer(self.c, ev["seq"] - 1, 0)[0]["texto"], "x")
        self.assertFalse(cv.existe(self.c))

    def test_n1_espera_al_alumno_las_tarjetas_que_esperan_su_clic(self):
        """N1: el turno parado en «Empezar» (cuenta que no arranca sola) o en el permiso «¿Lo hago?» espera al alumno; la
        cuenta «auto», una tarjeta ya contestada o lo de un turno ya acabado, no."""
        t, c = "3c4d5e6f7a8b", self.c
        cuenta = {"tipo": "cuenta", "id": f"cuenta-{t}", "tarea": t, "segundos": 5, "solo_lectura": False, "pc": False,
                  "por_que_clic": ""}
        espera = self.canal.espera_al_alumno
        self.assertFalse(espera(c))
        self.assertFalse(espera(c, t))
        self.canal.emitir(c, {**cuenta, "modo": "auto", "estado": "contando"})          # arranca sola: no espera a nadie
        self.assertFalse(espera(c, t))
        self.canal.emitir(c, {**cuenta, "modo": "clic", "segundos": 0, "estado": "contando", "por_que_clic": "editado"})
        self.assertTrue(espera(c, t))                                                   # el alumno abrió el código: «Empezar»
        self.assertTrue(espera(c))
        self.assertFalse(espera(c, "0000aaaa1111"))                                     # es de otra tarea
        self.assertFalse(espera("bbbbbbbbbbbb", t))                                     # otra conversación
        self.canal.emitir(c, {"tipo": "pensando", "texto": "Pensando…"})                # lo de paso no cambia nada
        self.assertTrue(espera(c, t))
        for estado in ("empezada", "parada", "cambiar"):
            self.canal.emitir(c, {**cuenta, "modo": "clic", "estado": estado})
            self.assertFalse(espera(c, t), estado)
        self.canal.emitir(c, {**cuenta, "modo": "clic", "estado": "contando", "por_que_clic": "ajuste"})
        self.assertTrue(espera(c, t))
        self.canal.emitir(c, {**cuenta, "estado": "contando"})                          # (sin «modo»: se toma como clic)
        self.assertTrue(espera(c, t))
        self.canal.emitir(c, {"tipo": "fin_turno", "estado_tarea": "error"})            # el turno murió con la tarjeta puesta
        self.assertFalse(espera(c, t))
        self.canal.emitir(c, {"tipo": "alumno", "id": "m-0a1b2c3d4e5f", "texto": "sigue", "modo": "hacer"})
        self.assertFalse(espera(c, t))                                                  # el turno nuevo aún no espera
        conf = {"tipo": "confirmar", "id": "c-0a1b2c3d4e5f", "tarea": t, "texto": "¿Lo hago?", "ordenes": []}
        self.canal.emitir(c, {**conf, "estado": "esperando"})
        self.assertTrue(espera(c, t))
        self.canal.emitir(c, {**conf, "estado": "no"})
        self.assertFalse(espera(c, t))
        self.canal.emitir(c, {**conf, "id": "c-111111111111", "estado": "esperando"})
        self.canal.emitir(c, {**conf, "id": "c-111111111111", "estado": "si"})
        self.assertFalse(espera(c, t))
        # una pregunta del agente acaba el turno (fin_turno «esperando_respuesta»): no hay turno que se quede colgado
        self.canal.emitir(c, {"tipo": "pregunta", "id": "q-0a1b2c3d4e5f", "tarea": t, "pregunta": "¿En qué máquina?",
                              "opciones": ["A", "B"], "contestada": None})
        self.assertFalse(espera(c, t))
        self.canal.olvidar(c)
        self.assertFalse(espera(c, t))

    def test_el_canal_del_modulo(self):
        self.assertIsInstance(cv.CANAL, cv.Canal)
        self.assertTrue(issubclass(cv.Ocupado, Exception))
        self.assertEqual(str(cv.Ocupado("Ya hay una práctica ejecutándose.")), "Ya hay una práctica ejecutándose.")


if __name__ == "__main__":
    unittest.main()
