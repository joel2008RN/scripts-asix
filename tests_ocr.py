"""Pruebas de ocr.py. Casi todas son sin lector (textos de mentira); las que leen de verdad usan imágenes pequeñas fabricadas.

    .venv/bin/python -m unittest tests_ocr -v
"""
import testkit  # noqa: F401

import io
import unittest
from unittest import mock

from PIL import Image, ImageDraw, ImageFont

import ocr

SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def item(text, x=0, y=0, w=None, h=16, score=0.95):
    return {"text": text, "x": x, "y": y, "w": w if w is not None else 8 * len(text), "h": h, "score": score}


def png_of(size, lines, back="white", ink="black"):
    """Una captura fabricada: [(texto, x, y, tamaño de letra)]."""
    img = Image.new("RGB", size, back)
    draw = ImageDraw.Draw(img)
    for text, x, y, px in lines:
        draw.text((x, y), text, font=ImageFont.truetype(SANS, px), fill=ink)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


class FakeEngine:
    """Un lector de mentira: apunta cómo lo llaman y devuelve un solo texto en la esquina de lo que le dan."""

    def __init__(self, text="Hola mundo"):
        self.calls, self.text = [], text

    def __call__(self, img, **kw):
        self.calls.append((img.size, kw))
        return [[[[10, 20], [90, 20], [90, 40], [10, 40]], self.text, 0.9]], None


class Comparar(unittest.TestCase):
    def test_igual_tolerando_la_lectura(self):
        for a, b in (("Control decuentasdeusuario", "Control de cuentas de usuario"), ("contrasenia:", "Contraseña:"),
                     ("contrasefia", "contraseña"), ("Sf", "Sí"), ("PCO", "PC0"), ("RI", "R1"), ("Pemisos", "Permisos"),
                     ("usuanio", "usuario"), ("Adrninistrador", "Administrador"), ("  USUARIO ", "usuario")):
            with self.subTest(a=a, b=b):
                self.assertTrue(ocr.same(a, b))

    def test_distintos_aunque_se_parezcan(self):
        for a, b in (("Habilitar", "Deshabilitar"), ("Permitir", "No permitir"), ("Aceptar", "Aceptar todo"), ("CLT", "CLI"),
                     ("enp0s3", "enp0s8"), ("jv1", "jv2"), ("192.168.1.10", "192.168.1.100"), ("Router1", "Router2"),
                     ("Activar", "Desactivar"), ("Usuarios", "Apagar")):
            with self.subTest(a=a, b=b):
                self.assertFalse(ocr.same(a, b))

    def test_norm_fold_y_similar(self):
        self.assertEqual(ocr.norm("  Dirección   FÍSICA "), "direccion fisica")
        self.assertEqual(ocr.fold("Hola «Mundo» 10"), ocr.fold("h0la mundo lo"))     # sin espacios ni comillas; 0=o, 1=l
        self.assertEqual(ocr.similar("abc", "ABC"), 1.0)
        self.assertEqual(ocr.similar("PC0", "PCO"), 1.0)
        self.assertLess(ocr.similar("enp0s3", "xyz"), 0.5)

    def test_tolerancia_por_el_largo(self):
        self.assertFalse(ocr.same("Usuarios y gruzos locales", "Usuarios y grupos locales", tol=0))
        self.assertTrue(ocr.same("Usuarios y gruzos locales", "Usuarios y grupos locales", tol=1))
        self.assertFalse(ocr.same("Directiva de seguridad", "Directiva de seguridad local"))      # le falta una palabra


class Buscar(unittest.TestCase):
    def test_orden_de_calidad(self):
        items = [item("Cambiar la contraseña de usuario", 10, 10), item("Contraseña", 10, 50), item("C0ntraseña", 10, 90),
                 item("Contraseña nueva", 10, 130)]
        got = ocr.find_all(items, "Contraseña")
        self.assertEqual([h["text"] for h in got][:2], ["Contraseña", "C0ntraseña"])
        self.assertEqual([h["rank"] for h in got][:2], [0, 1])
        self.assertTrue(all(h["rank"] >= 2 for h in got[2:]))

    def test_agregar_frente_a_agregar_roles(self):
        items = [item("Agregar roles y características", 10, 10), item("Agregar", 10, 60)]
        self.assertEqual(ocr.find(items, "Agregar")["text"], "Agregar")
        self.assertEqual(ocr.find(items, "Agregar roles y características")["text"], "Agregar roles y características")

    def test_puntos_suspensivos(self):
        items = [item("Editar el archivo", 10, 10), item("Editar...", 10, 50)]
        self.assertEqual(ocr.find(items, "Editar...")["text"], "Editar...")
        self.assertEqual(ocr.find(items, "Editar")["text"], "Editar...")                 # los puntos del final no cuentan
        self.assertEqual(ocr.find(items, "Editar")["rank"], 0)
        self.assertIsNone(ocr.find([item("Editar", 10, 10)], "Editar..."))            # se piden puntos y el texto no los lleva
        sentence = ocr.find([item("Pulsa Editar para seguir", 10, 10, w=240)], "Editar")
        self.assertEqual(sentence["rank"], 2)

    def test_dentro_de_una_frase_calcula_el_sitio(self):
        h = ocr.find([item("Pulsa Editar para seguir", 100, 10, w=240)], "Editar")
        self.assertEqual(h["rank"], 2)
        self.assertTrue(100 + 240 * 0.2 < h["x"] < 100 + 240 * 0.5, h)
        self.assertTrue(h["left"] < h["x"] < h["right"])

    def test_palabra_entera(self):
        self.assertIsNone(ocr.find([item("Administrador del sistema", 10, 10)], "Admin"))        # media palabra no vale
        self.assertIsNotNone(ocr.find([item("Administrador del sistema", 10, 10)], "del sistema"))

    def test_lo_contrario_no_se_pulsa(self):
        for text, query in (("No permitir", "Permitir"), ("Deshabilitar", "Habilitar"), ("Desactivar", "Activar"),
                            ("Confirmar contraseña", "Contraseña"), ("Inhabilitar", "Habilitar")):
            with self.subTest(text=text):
                items = [item(text, 10, 10)]
                self.assertIsNone(ocr.find(items, query))
                self.assertEqual([h["rank"] for h in ocr.find_all(items, query)], [5])      # pero se puede explicar
        # y si está lo bueno, gana lo bueno aunque salga detrás
        items = [item("No permitir", 10, 10), item("Permitir", 10, 50)]
        self.assertEqual(ocr.find(items, "Permitir")["y"], 58)

    def test_parecido_alto_solo_en_textos_largos(self):
        self.assertEqual(ocr.find([item("Usuarios y gruzos locales", 10, 10)], "Usuarios y grupos locales")["rank"], 3)
        self.assertEqual(ocr.find([item("Aceptar todo", 10, 10)], "Aceptar")["rank"], 2)         # sí está, pero como palabra suelta
        self.assertIsNone(ocr.find([item("CLT", 10, 10)], "CLI"))
        self.assertEqual(ocr.find([item("CLT", 10, 10)], "CLI|CLT|CL!")["text"], "CLT")        # lo resuelve quien busca
        self.assertIsNone(ocr.find([item("enp0s8", 10, 10)], "enp0s3"))

    def test_no_confunde_cifras(self):
        items = [item("192.168.1.100", 10, 10), item("192.168.1.10", 10, 50)]
        self.assertEqual(ocr.find(items, "192.168.1.10")["y"], 58)
        self.assertIsNone(ocr.find([item("jv2", 10, 10)], "jv1"))

    def test_descripcion_etiqueta_o_cabecera_con_prefer(self):
        items = [item("Descripción", 100, 40), item("Descripción", 400, 300)]                # cabecera de columna y etiqueta
        self.assertEqual(ocr.find(items, "Descripción")["y"], 48)
        self.assertEqual(ocr.find(items, "Descripción", prefer=(300, 250, 700, 400))["y"], 308)
        self.assertEqual(len(ocr.find_all(items, "Descripción", prefer=(300, 250, 700, 400))), 2)        # no descarta los de fuera

    def test_pin_frente_a_huella(self):
        items = [item("Huella digital de Windows Hello", 10, 10, w=300), item("PIN de Windows Hello", 10, 60, w=200)]
        self.assertEqual(ocr.find(items, "PIN de Windows Hello")["text"], "PIN de Windows Hello")
        self.assertEqual(ocr.find(items, "Huella digital de Windows Hello")["y"], 18)
        self.assertIsNone(ocr.find([item("Huella digital de Windows Hello", 10, 10, w=300)], "PIN de Windows Hello"))

    def test_nth_sigue_el_orden_de_lectura(self):
        items = [item("Siguiente", 300, 200), item("Siguiente", 10, 100), item("Siguiente", 300, 100)]
        self.assertEqual([(ocr.find(items, "Siguiente", nth=n)["x"] // 1, ocr.find(items, "Siguiente", nth=n)["y"]) for n in (1, 2, 3)],
                         [(10 + 36, 108), (300 + 36, 108), (300 + 36, 208)])
        self.assertIsNone(ocr.find(items, "Siguiente", nth=4))
        self.assertIsNone(ocr.find(items, "Siguiente", nth=0))
        self.assertEqual(ocr.count(items, "Siguiente"), 3)

    def test_zona(self):
        items = [item("Aceptar", 10, 10), item("Aceptar", 500, 400)]
        self.assertEqual(ocr.find(items, "Aceptar", zone=(400, 300, 700, 500))["y"], 408)
        self.assertIsNone(ocr.find(items, "Aceptar", zone=(0, 100, 300, 300)))
        self.assertEqual(ocr.count(items, "Aceptar", zone=(0, 0, 100, 100)), 1)

    def test_alternativas(self):
        items = [item("Cancelar", 10, 10), item("Salir", 10, 50)]
        self.assertEqual(ocr.find(items, "Aceptar|Salir|Cancelar")["text"], "Salir")        # la primera que tenga algún acierto
        self.assertEqual(ocr.find(items, "Nada|Cancelar")["text"], "Cancelar")
        self.assertIsNone(ocr.find(items, "Nada|Tampoco"))
        self.assertEqual(ocr.find([item("Sf", 10, 10, w=16)], "Sí")["text"], "Sf")

    def test_strict(self):
        items = [item("Cambiar la contraseña de todos los usuarios locales", 10, 10, w=400)]
        self.assertIsNotNone(ocr.find(items, "contraseña"))
        self.assertIsNone(ocr.find(items, "contraseña", strict=True))
        self.assertIsNotNone(ocr.find([item("Contraseña:", 10, 10)], "contraseña", strict=True))
        self.assertIsNone(ocr.find([item("Usuarios y gruzos locales", 10, 10)], "Usuarios y grupos locales", strict=True))

    def test_marca_de_agua(self):
        items = [item("Activar Windows", 900, 700), item("Ve a Configuración para activar Windows.", 900, 720, w=320)]
        self.assertIsNone(ocr.find(items, "Activar"))
        self.assertIsNone(ocr.find(items, "Windows"))
        self.assertEqual(ocr.find(items, "Activar Windows")["text"], "Activar Windows")

    def test_dos_puntos_del_final(self):
        self.assertEqual(ocr.find([item("Contraseña:", 10, 10)], "Contraseña")["rank"], 0)
        self.assertEqual(ocr.find([item("Contraseña", 10, 10)], "Contraseña:")["rank"], 0)

    def test_acierto_flojo_una_palabra_en_medio_de_una_frase(self):
        """«Red» dentro de «Acceso a la red por SSH» sale, pero marcado como flojo; los casos buenos no."""
        def loose(text, query):
            h = ocr.find([item(text, 10, 10, w=8 * len(text))], query)
            return h and h["loose"]
        self.assertTrue(loose("Acceso a la red por SSH", "Red"))
        self.assertTrue(loose("Abrir la configuración de red", "red"))
        self.assertFalse(loose("Red", "Red"))
        self.assertFalse(loose("Propiedades de Ethernet", "Propiedades"))
        self.assertFalse(loose("Aceptar y continuar", "Aceptar"))
        self.assertFalse(loose("Configuración de red", "red"))                   # frase corta: vale
        self.assertFalse(loose("Red y conexiones de Internet", "Red"))           # al principio: vale
        self.assertFalse(loose("Usar la siguiente dirección IP", "dirección IP"))  # lo buscado son dos palabras

    def test_letra_con_tilde_leida_como_otra_cosa(self):
        """El lector cambia la letra con tilde por una cifra o un signo («cami6», «Espafia», «Polfticas»): lo buscado,
        bien escrito, se encuentra igual, y no más flojo que si el lector lo hubiera leído bien."""
        line = "camió plaça España güell"
        for text, good, query in (("cami6 placa Espana guell", line, "camió"), ("cami6 placa Espana guell", line, "plaça"),
                                  ("cami6 placa Espana guell", line, "güell"), ("cami6 placa Espafia guell", line, "España"),
                                  ("Panel de Configuraci6n", "Panel de Configuración", "Configuración"),
                                  ("Espa?a", "España", "España"), ("Polfticas de grupo", "Políticas de grupo", "Políticas de grupo"),
                                  ("col.legi", "col·legi", "col·legi"), ("Dirección 1P", "Dirección IP", "Dirección IP")):
            h, want = ocr.find([item(text, 10, 10)], query), ocr.find([item(good, 10, 10)], query)
            self.assertIsNotNone(h, (text, query))
            self.assertEqual(h["loose"], want["loose"], (text, query))
            self.assertAlmostEqual(h["x"], want["x"], delta=8)
        self.assertEqual(ocr.find([item("cami6", 10, 10)], "camió")["rank"], 1)
        self.assertEqual(ocr.find([item("cami6 de", 10, 10)], "camió")["rank"], 2)

    def test_el_comodin_no_hace_casar_otra_palabra(self):
        h = ocr.find([item("camino", 10, 10)], "camió")       # (ya hoy «casi igual», rango 3: el comodín no lo mejora)
        self.assertTrue(h is None or h["rank"] >= 3, h)
        for text, query in (("Instalaci6n completa", "Configuración"), ("cami6ns", "camió"),
                            ("se", "sí"), ("mas", "més"), ("Ajustes de la camara", "Configuración")):
            self.assertIsNone(ocr.find([item(text, 10, 10)], query), (text, query))
        self.assertEqual(ocr.find([item("El camino de la plaza", 10, 10)], "camió"), None)

    def test_gana_el_acierto_sin_comodin(self):
        """Dos sitios: uno con la tilde bien leída (o sin tilde) y otro con la tilde cambiada por una cifra."""
        items = [item("Configuraci6n", 10, 10), item("Configuración", 10, 50)]
        self.assertEqual(ocr.find(items, "Configuración")["y"], 58)
        items = [item("Configuraci6n", 10, 10), item("Configuracion", 10, 50)]
        self.assertEqual(ocr.find(items, "Configuración")["y"], 58)
        self.assertEqual(ocr.count([item("Configuraci6n", 10, 10)], "Configuración"), 1)

    def test_el_resultado_trae_lo_prometido(self):
        h = ocr.find([item("Aceptar", 100, 200, w=70, h=20)], "Aceptar")
        self.assertEqual({k: h[k] for k in ("x", "y", "left", "right", "top", "bottom", "h", "text", "rank")},
                         {"x": 135, "y": 210, "left": 100, "right": 170, "top": 200, "bottom": 220, "h": 20, "text": "Aceptar", "rank": 0})
        self.assertTrue(0 <= h["score"] <= 1)
        self.assertEqual(ocr.find_all([], "x"), [])
        self.assertEqual(ocr.find_all([item("a", 0, 0)], ""), [])


class SitioEnColumnas(unittest.TestCase):
    """Visto en una máquina real: en la salida de `ip -4 -br addr` el recuadro de la IP caía 100 px a la izquierda."""

    def test_un_trozo_de_un_renglon_con_columnas_cae_en_su_sitio(self):
        line = "enp0s3           UP             22.22.22.10/24"
        items = [{"text": line, "x": 0.0, "y": 320.0, "w": 8.0 * len(line), "h": 16.0, "score": 1.0}]
        hit = ocr.find_all(items, "22.22.22.10")[0]
        self.assertEqual((hit["left"], hit["right"]), (8.0 * line.index("22.22"), 8.0 * (line.index("22.22") + 11)))
        up = ocr.find_all(items, "UP")[0]
        self.assertEqual((up["left"], up["right"]), (8.0 * 17, 8.0 * 19))

    def test_con_acentos_y_espacios_al_principio(self):
        line = "  Dirección    física:   AA-BB"
        items = [{"text": line, "x": 100.0, "y": 0.0, "w": 10.0 * len(line), "h": 20.0, "score": 1.0}]
        hit = ocr.find_all(items, "física")[0]
        self.assertEqual((hit["left"], hit["right"]), (100.0 + 10.0 * line.index("física"), 100.0 + 10.0 * (line.index("física") + 6)))

    def test_el_texto_entero_sigue_ocupando_todo_el_ancho(self):
        items = [{"text": "Usuarios   y   grupos", "x": 10.0, "y": 0.0, "w": 200.0, "h": 20.0, "score": 1.0}]
        hit = ocr.find_all(items, "Usuarios y grupos")[0]
        self.assertEqual((hit["left"], hit["right"], hit["rank"]), (10.0, 210.0, 0))

    def test_sin_espacios_de_mas_nada_cambia(self):
        items = [{"text": "Conectado - 1.000 Mb/s", "x": 0.0, "y": 0.0, "w": 220.0, "h": 20.0, "score": 1.0}]
        hit = ocr.find_all(items, "Conectado")[0]
        self.assertAlmostEqual(hit["right"], 220.0 * 9 / 22)


class Renglones(unittest.TestCase):
    def test_agrupa_por_renglones(self):
        items = [item("derecha", 300, 12), item("abajo", 10, 100), item("izquierda larga", 10, 10)]
        got = ocr.rows(items)
        self.assertEqual([r["text"] for r in got], ["izquierda larga derecha", "abajo"])
        self.assertEqual(set(got[0]), {"text", "x", "y", "h"})

    def test_un_simbolo_suelto_no_cuenta_para_la_x(self):
        got = ocr.rows([item("§", 5, 10, w=8), item("Configuración", 40, 10)])
        self.assertEqual(got[0]["x"], 40)


class Valores(unittest.TestCase):
    def test_ip(self):
        self.assertEqual(ocr.values("22.22.22.l00", "ip"), ["22.22.22.100"])
        self.assertEqual(ocr.values("IP: 192.168.0.1 y 10.0.0.l", "ip"), ["192.168.0.1", "10.0.0.1"])
        self.assertEqual(ocr.values("DNS8.8.8.8 1.1.1.1", "ip"), ["8.8.8.8", "1.1.1.1"])          # pegado a su etiqueta

    def test_ip_no_inventa(self):
        for text in ("300.1.1.1", "1.2.3", "1.2.3.4.5", "SS.SS.SS.SS", "v2.3.4.5.6", "O.O.O.O"):
            with self.subTest(text=text):
                self.assertEqual(ocr.values(text, "ip"), [])

    def test_mac(self):
        self.assertEqual(ocr.values("O8:00:27:AB:CD:EF", "mac"), ["08:00:27:AB:CD:EF"])
        self.assertEqual(ocr.values("Dirección física08:00:27:FC:FA:AB", "mac"), ["08:00:27:FC:FA:AB"])
        self.assertEqual(ocr.values("08-00-27-ab-cd-ef", "mac"), ["08-00-27-ab-cd-ef"])
        self.assertEqual(ocr.values("08:00:27:AB:CD", "mac"), [])
        self.assertEqual(ocr.values("08:00:27:AB:CD:EG", "mac"), [])

    def test_numero_y_palabras(self):
        self.assertEqual(ocr.values("Mide l00 y 3,5 y -4 y 1.024", "numero"), ["100", "3,5", "-4", "1.024"])
        self.assertEqual(ocr.values("Hola, (mundo): ¿qué?", "paraula"), ["Hola", "mundo", "qué"])
        self.assertEqual(ocr.values("lo que sea", "otra"), [])


class Leer(unittest.TestCase):
    def setUp(self):
        ocr._cache.clear()

    def test_el_lector_es_uno_y_sin_tope(self):
        self.assertIs(ocr._reader(), ocr._reader())
        self.assertGreaterEqual(ocr._reader().max_side_len, 100000)         # de fábrica encoge lo que pase de 2000 px

    def test_sin_giro_y_con_zona(self):
        fake = FakeEngine()
        with mock.patch.object(ocr, "_engine", fake):
            items = ocr.read(png_of((800, 600), [("x", 5, 5, 12)]), zone=(100, 200, 500, 400), scale=1)
        self.assertFalse(fake.calls[0][1]["use_cls"])                       # el giro de renglones lo estropea
        self.assertEqual((items[0]["x"], items[0]["y"], items[0]["w"], items[0]["h"]), (110, 220, 80, 20))     # de la pantalla entera
        self.assertEqual(sorted(items[0]), ["h", "score", "text", "w", "x", "y"])

    def test_escala_dos_devuelve_pixeles_de_la_pantalla(self):
        fake = FakeEngine()
        with mock.patch.object(ocr, "_engine", fake):
            items = ocr.read(png_of((800, 600), [("x", 5, 5, 12)]), scale=2)
        self.assertEqual((items[0]["x"], items[0]["y"], items[0]["w"], items[0]["h"]), (5, 10, 40, 10))

    def test_cache_de_las_ocho_ultimas(self):
        fake = FakeEngine()
        pngs = [png_of((200, 100), [("n%d" % n, 5, 5, 12)]) for n in range(10)]
        with mock.patch.object(ocr, "_engine", fake):
            first = ocr.read(pngs[0], scale=1)
            n = len(fake.calls)
            first[0]["text"] = "tocado"                                    # lo que devuelve es una copia: la caché no se estropea
            self.assertEqual(ocr.read(pngs[0], scale=1)[0]["text"], "Hola mundo")
            self.assertEqual(len(fake.calls), n)                            # la misma captura no se vuelve a leer
            ocr.read(pngs[0], scale=2)
            ocr.read(pngs[0], zone=(0, 0, 100, 50), scale=1)
            self.assertEqual(len(fake.calls), n + 2)                        # otra escala u otra zona, sí
            for p in pngs[1:]:
                ocr.read(p, scale=1)
            n = len(fake.calls)
            ocr.read(pngs[0], scale=1)
            self.assertEqual(len(fake.calls), n + 1)                        # ya la había sacado la caché
            self.assertLessEqual(len(ocr._cache), 8)

    def test_modelo_propio_inexistente_es_el_de_fabrica(self):
        with mock.patch.object(ocr, "MODELS", ocr.Path("/no/existe/modelos")), mock.patch.object(ocr, "_engine", None):
            created = []
            with mock.patch("rapidocr_onnxruntime.RapidOCR", side_effect=lambda **kw: created.append(kw) or object()):
                ocr._reader()
        self.assertEqual(len(created), 1)
        self.assertNotIn("rec_model_path", created[0])

    def test_modelo_propio_que_no_carga_no_rompe(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            (ocr.Path(tmp) / "ocr-rec.onnx").write_bytes(b"esto no es un modelo")
            calls = []

            def fake(**kw):
                calls.append(kw)
                if "rec_model_path" in kw:
                    raise RuntimeError("no carga")
                return object()
            with mock.patch.object(ocr, "MODELS", ocr.Path(tmp)), mock.patch.object(ocr, "_engine", None), \
                    mock.patch("rapidocr_onnxruntime.RapidOCR", side_effect=fake):
                self.assertIsNotNone(ocr._reader())
        self.assertEqual(["rec_model_path" in kw for kw in calls], [True, False])

    def test_modelo_propio_se_engancha(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            (ocr.Path(tmp) / "ocr-rec.onnx").write_bytes(b"x")
            (ocr.Path(tmp) / "ocr-rec.txt").write_text("a\n")
            calls = []
            with mock.patch.object(ocr, "MODELS", ocr.Path(tmp)), mock.patch.object(ocr, "_engine", None), \
                    mock.patch("rapidocr_onnxruntime.RapidOCR", side_effect=lambda **kw: calls.append(kw) or object()):
                ocr._reader()
        self.assertTrue(calls[0]["rec_model_path"].endswith("ocr-rec.onnx"))
        self.assertTrue(calls[0]["rec_keys_path"].endswith("ocr-rec.txt"))

    def test_union_junta_sin_duplicados(self):
        a, b, c = item("Aceptar", 10, 10, score=0.8), item("Aceptar", 11, 10, score=0.9), item("Cancelar", 200, 10)
        with mock.patch.object(ocr, "read", side_effect=lambda png, zone=None, scale=None: [a, c] if scale == 1 else [b]):
            got = ocr.read_union(b"", None)
        self.assertEqual([(i["text"], i["score"]) for i in got], [("Aceptar", 0.9), ("Cancelar", 0.95)])


class LecturaReal(unittest.TestCase):
    """Lecturas de verdad, con imágenes pequeñas fabricadas (tardan unos segundos)."""

    def setUp(self):
        ocr._cache.clear()

    def test_letra_normal_y_sin_tope_de_tamano(self):
        # 2600 px de ancho: pasa del tope de fábrica (2000). La letra de 16 px se lee a tamaño real
        png = png_of((2600, 90), [("Usuarios y grupos locales", 40, 20, 16), ("Directiva de seguridad", 2250, 50, 16)])
        items = ocr.read(png)
        found = ocr.find(items, "Directiva de seguridad")
        self.assertIsNotNone(found, [i["text"] for i in items])
        self.assertGreater(found["x"], 2250)                                # coordenadas de la pantalla entera
        self.assertIsNotNone(ocr.find(items, "Usuarios y grupos locales"))
        self.assertEqual(ocr.read(png, scale=1), items)                     # a esta letra no le hace falta el doble

    def test_letra_pequena_se_lee_ampliada(self):
        lines = ["Control de cuentas de usuario", "Permitir cambios en el equipo", "Administrador del sistema", "Configuracion de red"]
        png = png_of((420, 150), [(t, 8, 8 + 34 * n, 8) for n, t in enumerate(lines)])
        auto = ocr.read(png)
        self.assertEqual(auto, ocr.read(png, scale=2))                      # la automática ha elegido el doble
        for line in lines:
            self.assertIsNotNone(ocr.find(auto, line), (line, [i["text"] for i in auto]))
        self.assertTrue(all(i["x"] < 420 and i["y"] < 150 for i in auto))   # sigue en píxeles de la captura

    def test_un_renglon_entero_sin_detector(self):
        png = png_of((500, 60), [("Direccion IPv4 22.22.22.80", 10, 12, 16)])
        text, score = ocr.read_line(png, (5, 8, 330, 40))
        self.assertTrue(ocr.same(text, "Direccion IPv4 22.22.22.80"), text)
        self.assertGreater(score, 0.5)
        self.assertEqual(ocr.read_line(png, (400, 5, 401, 6)), ("", 0.0))        # una caja sin sitio

    def test_pantalla_vacia(self):
        self.assertEqual(ocr.read(png_of((300, 200), [])), [])


if __name__ == "__main__":
    unittest.main()
