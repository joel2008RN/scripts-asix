"""Pruebas de la ronda 2 del ordenador (lado del puente): lo visto en las pruebas de verdad (CONTRATO-RONDA2).

A: que no pida una carpeta más grande de la que hace falta (y que nunca mire más de lo que ha dicho la persona).
B: una sola tarjeta para un cambio en una carpeta nueva. C.3: una orden que solo mira no es un cambio.
D: deshacer «crear carpeta» sin llenar la papelera. G: «mirar ventanas» apagado si no se enciende a propósito.

Todo con la Sesion de verdad, la casa de mentira de testkit_pc y nombres inventados: nada sale a la red, nada se abre
y no se llama a ninguna IA."""
import testkit  # noqa: F401  (lo primero: carpetas temporales y variables de las pruebas)

import os
import re
import unittest
from pathlib import Path
from unittest import mock

import testkit_pc
import pc_archivos as A
import pc_base as B
import pc_puente as P
import tests_pc_orden as TO
import tests_pc_puente as TP

AQUI = Path(__file__).resolve().parent

# Los nombres que hay en las carpetas de la casa de mentira: ninguno puede salir si la persona no lo ha escrito
OTROS = ("notas.csv", "datos.json", "UF1", "practica.md", "trabajo.docx", "hoja.xlsx", "guion.sh", "programa.py",
         "vacío.txt", "id_rsa", "contraseñas.txt", "informe.pdf", "foto.png", "paquete.zip", "cancion.mp3",
         "enlace-fuera", "enlace-ssh", "bucle-a", "tuberia", "apuntes.txt", "T1")


def m(x):
    """Un nombre como sale en la obs (entre marcas de dato)."""
    return B.MARCA + x + B.MARCA


class Caso(TP.Comun, testkit_pc.CasoPC):
    def ver_ref(self, s, ref):
        e = s.ctx.refs.ver(ref)
        self.assertIsNotNone(e, ref)
        return os.path.realpath(e["valor"])

    def refs_de(self, s):
        return set(s.ctx.refs._por_ref)

    def limpio(self, r, *suyos):
        """(A.0) Ni la obs ni el texto para la persona llevan otro nombre de la carpeta que el que escribió ella."""
        todo = r["obs"] + "\n" + r["texto"]
        for n in OTROS:
            if n not in suyos:
                self.assertNotIn(n, todo, f"ha salido «{n}»")

    def tarjeta_de(self, r, rel):
        self.assertEqual(r["estado"], "necesita_permiso", r["obs"])
        self.assertEqual(r["tarjeta"]["clase"], "carpeta")
        self.assertIn("~/" + rel, r["tarjeta"]["titulo"] + "\n".join(r["tarjeta"]["cuerpo"]))


def _falla(*a, **k):
    raise AssertionError("no se puede llamar a pc_base.entradas: eso es mirar qué más hay")


# ================================================================ A.1

class A1(Caso):
    def test_nombre_de_la_persona_hijo_directo(self):
        s = self.sesion(peticion="crea una carpeta Parada dentro de mi carpeta Documentos/ASIX")
        with mock.patch.object(B, "entradas", _falla):
            r = self.pedir(s, {"op": "archivos.buscar", "en": "documentos", "nombre": "ASIX"})
        self.assertEqual(r["estado"], "hecho", r["obs"])
        self.assertIsNone(r["tarjeta"])
        ref = self.ref(r["obs"], r"\b(c\d+)\b")
        self.assertEqual(self.ver_ref(s, ref), os.path.realpath(self.casa.ruta("Documentos/ASIX")))
        self.assertIn(P.NOTA_ATAJO, r["obs"])
        self.assertEqual(r["texto"], A._t("r_buscar", "es", n=1, vista="~/Documentos"))
        self.limpio(r)

    def test_ultimo_trozo_de_su_ruta(self):
        s = self.sesion(peticion="tira a la papelera apuntes.txt de mi carpeta Documentos/ASIX")
        with mock.patch.object(B, "entradas", _falla):
            r = self.pedir(s, {"op": "archivos.buscar", "en": "documentos", "nombre": "apuntes.txt"})
        self.assertEqual(r["estado"], "hecho", r["obs"])
        self.assertIsNone(r["tarjeta"])
        ref = self.ref(r["obs"], r"\b(a\d+)\b")
        self.assertEqual(self.ver_ref(s, ref), os.path.realpath(self.casa.ruta("Documentos/ASIX/apuntes.txt")))
        self.limpio(r, "apuntes.txt")

    def test_su_ruta_entera_aunque_sea_el_ultimo_trozo(self):
        s = self.sesion(peticion="mira lo que hay en Documentos/ASIX/UF1")
        r = self.pedir(s, {"op": "archivos.buscar", "en": "documentos", "nombre": "UF1"})
        self.assertEqual(r["estado"], "hecho", r["obs"])
        ref = self.ref(r["obs"], r"\b(c\d+)\b")
        self.assertEqual(self.ver_ref(s, ref), os.path.realpath(self.casa.ruta("Documentos/ASIX/UF1")))

    def hasta_la_tarjeta(self, s, accion):
        r = self.pedir(s, accion)
        if r["estado"] == "no_puedo":                 # (una pista, una vez) y si insiste, la tarjeta de hoy
            self.assertIn("rechazado", r["obs"])
            r = self.pedir(s, accion)
        return r

    def test_sin_atajo(self):
        casos = (
            ("busca algo en documentos", {"nombre": "ASIX"}),                      # no lo ha escrito
            ("busca Inventada en documentos", {"nombre": "Inventada"}),            # no está ahí
            ("busca ASIX en documentos", {"nombre": "ASIX", "contiene": "redes"}),  # con «contiene»
            ("busca ASIX en documentos", {"nombre": "ASIX", "tipo": "pdf"}),        # con otro tipo
            ("busca ASIX en documentos", {"nombre": "ASIX", "tipo": "archivo"}),    # el tipo no cuadra
        )
        for peticion, extra in casos:
            with self.subTest(peticion=peticion, extra=extra):
                s = self.sesion(peticion=peticion)
                r = self.hasta_la_tarjeta(s, {"op": "archivos.buscar", "en": "documentos", **extra})
                self.tarjeta_de(r, "Documentos")
        # dos coincidencias: ~/Documentos/apuntes.txt y ~/Documentos/ASIX/apuntes.txt
        self.casa.escribir("Documentos/apuntes.txt", "otro\n")
        s = self.sesion(peticion="lee apuntes.txt de Documentos/ASIX")
        r = self.hasta_la_tarjeta(s, {"op": "archivos.buscar", "en": "documentos", "nombre": "apuntes.txt"})
        self.tarjeta_de(r, "Documentos")

    def test_enlace_o_zona_vedada_sin_atajo(self):
        for peticion, nombre in (("busca enlace-fuera.txt en documentos", "enlace-fuera.txt"),
                                 ("busca .ssh en mi carpeta personal", ".ssh")):
            with self.subTest(nombre=nombre):
                s = self.sesion(peticion=peticion)
                self.assertIsNone(s._atajo_buscar({"en": "documentos" if "documentos" in peticion else "personal",
                                                   "nombre": nombre}))


# ================================================================ A.2

class A2(Caso):
    PISTA = ("La persona ha nombrado «" + m("documentos/ASIX/apuntes.txt") + "»: úsala tal cual; no hace falta mirar "
             "toda la carpeta Documentos.")

    def test_pista_y_luego_tarjeta(self):
        for vuelta in range(2):                       # (otra Sesion: la pista otra vez)
            with self.subTest(vuelta=vuelta):
                s = self.sesion(peticion="lee Documentos/ASIX/apuntes.txt")
                antes = self.refs_de(s)
                r = self.pedir(s, {"op": "archivos.listar", "ref": "documentos"})
                self.assertEqual(r["estado"], "no_puedo", r["obs"])
                self.assertEqual(self.refs_de(s), antes)          # (A.8: mirar su ruta no crea referencias)
                self.assertIsNone(r["tarjeta"])
                self.assertIn(self.PISTA, r["obs"])
                self.assertEqual(r["texto"], P._t("pista_sitio", "es"))
                self.limpio(r, "apuntes.txt")
                r = self.pedir(s, {"op": "archivos.listar", "ref": "documentos"})
                self.tarjeta_de(r, "Documentos")

    def test_carpeta_personal(self):
        s = self.sesion(peticion="lee Documentos/ASIX/apuntes.txt")
        r = self.pedir(s, {"op": "archivos.buscar", "en": "personal", "nombre": "apuntes"})
        self.assertEqual(r["estado"], "no_puedo", r["obs"])
        self.assertIn("La persona ha nombrado «" + m("documentos/ASIX/apuntes.txt") + "»: úsala tal cual; no hace "
                      "falta mirar toda tu carpeta personal.", r["obs"])
        self.limpio(r, "apuntes.txt")
        r = self.pedir(s, {"op": "archivos.buscar", "en": "personal", "nombre": "apuntes"})
        self.assertEqual(r["estado"], "necesita_permiso")
        self.assertEqual(r["tarjeta"]["aviso"], B.t("aviso_casa", "es"))

    def test_un_nombre_suyo_justo_ahi(self):
        s = self.sesion(peticion="busca ASIX en documentos y mira qué hay")
        r = self.pedir(s, {"op": "archivos.listar", "ref": "documentos"})
        self.assertEqual(r["estado"], "no_puedo", r["obs"])
        self.assertIn("La persona ha nombrado «" + m("documentos/ASIX") + "»", r["obs"])

    def test_con_algo_de_dentro_no_hay_pista(self):
        s = self.sesion(peticion="lee Documentos/ASIX/apuntes.txt")
        r = self.pedir(s, {"op": "archivos.leer", "ref": "documentos/ASIX/apuntes.txt"})
        self.assertEqual(r["estado"], "necesita_permiso", r["obs"])     # (la tarjeta de ESA carpeta, sin pista)
        self.assertIn("~/Documentos/ASIX", r["tarjeta"]["titulo"] + "\n".join(r["tarjeta"]["cuerpo"]))


# ================================================================ A.3

class A3(Caso):
    def test_sin_en(self):
        s = self.sesion(peticion="busca el archivo Inventado")
        r = self.pedir(s, {"op": "archivos.buscar", "nombre": "Inventado"})
        self.assertEqual(r["estado"], "no_puedo")
        self.assertIn(A.MOTIVO_SIN_EN, r["obs"])
        self.assertEqual(r["texto"], P._t("rechazo", "es"))
        r = self.pedir(s, {"op": "archivos.buscar", "nombre": "Inventado", "en": "personal"})
        self.assertEqual(r["estado"], "necesita_permiso")                 # (toda la casa: la tarjeta de hoy)
        self.assertEqual(r["tarjeta"]["aviso"], B.t("aviso_casa", "es"))
        # con «prácticas» nombrada: busca ahí
        s = self.sesion(peticion="busca el archivo T1 en mis prácticas")
        r = self.pedir(s, {"op": "archivos.buscar", "nombre": "T1"})
        self.assertEqual(r["estado"], "hecho", r["obs"])
        self.assertIn("buscar en " + m("~/practiques"), r["obs"])
        ref = self.ref(r["obs"], r"\b(c\d+)\b")
        self.assertEqual(self.ver_ref(s, ref), os.path.realpath(os.path.join(self.casa.practicas, "T1")))
        # con dos: que elija
        s = self.sesion(peticion="busca Inventado en mis prácticas o en Documentos/ASIX")
        r = self.pedir(s, {"op": "archivos.buscar", "nombre": "Inventado"})
        self.assertEqual(r["estado"], "no_puedo")
        self.assertIn("archivos.buscar: la persona ha nombrado «prácticas» y «documentos/ASIX»: busca en una de ellas con «en» (por ejemplo, \"en\": \"practicas\").", r["obs"])

    def test_validar_sin_en(self):
        self.assertEqual(A.validar("buscar", {"nombre": "x"}, self.ctx), (None, A.MOTIVO_SIN_EN))
        self.assertEqual(A.MOTIVO_SIN_EN, "di dónde buscar con «en»: la carpeta que ha dicho la persona, una carpeta de "
                                          "siempre (descargas, documentos, escritorio, imagenes, musica, videos, "
                                          'practicas) o una referencia (c3); toda la carpeta personal, solo con "en": '
                                          '"personal"')


# ================================================================ A.4

class A4(Caso):
    def preparar(self, s):
        for para in B.MODOS_CARPETA:
            self.conceder("~/Descargas", para, ctx=s.ctx)

    def nombres(self, obs):
        return sorted(re.findall(re.escape(B.MARCA) + r"([^\n" + re.escape(B.MARCA) + r"]+)" + re.escape(B.MARCA), obs))

    def test_tipo_todos_es_sin_filtro(self):
        s = self.sesion()
        entera = self.pedir(s, {"op": "archivos.listar", "ref": "descargas"})
        self.assertEqual(entera["estado"], "hecho", entera["obs"])
        self.assertIn("informe.pdf", entera["obs"])
        for tipo in ("todos", "all", "", "cualquiera", "*", "Todo", "tots"):
            with self.subTest(tipo=tipo):
                r = self.pedir(s, {"op": "archivos.listar", "ref": "descargas", "tipo": tipo})
                self.assertEqual(r["estado"], "hecho", r["obs"])
                for n in ("informe.pdf", "foto.png", "paquete.zip", "cancion.mp3"):
                    self.assertIn(n, r["obs"])
        r = self.pedir(s, {"op": "archivos.listar", "ref": "descargas", "tipo": "zzz"})
        self.assertEqual(r["estado"], "no_puedo")
        self.assertIn(A.MOTIVO_TIPO.format(v="zzz"), r["obs"])
        self.assertEqual(A.MOTIVO_TIPO.format(v="zzz"),
                         "«tipo» no vale «zzz»: carpeta, archivo, un tipo (imagenes, pdf, documentos, hojas, "
                         "presentaciones, comprimidos, musica, videos, discos, instaladores, codigo) o una extensión "
                         "con punto («.iso»); para verlo todo, no pongas «tipo»")
        for tipo in ("pdf", ".iso", "iso", "imagenes", "carpeta", ".PDF"):
            with self.subTest(tipo=tipo):
                r = self.pedir(s, {"op": "archivos.listar", "ref": "descargas", "tipo": tipo})
                self.assertEqual(r["estado"], "hecho", r["obs"])
        r = self.pedir(s, {"op": "archivos.listar", "ref": "descargas", "tipo": "pdf"})
        self.assertIn("informe.pdf", r["obs"])
        self.assertNotIn("foto.png", r["obs"])


# ================================================================ A.5

class A5(unittest.TestCase):
    REGLA = ("Si la persona dice dónde está, usa esa carpeta directamente («documentos/Nombre», «descargas/archivo.pdf»). "
             "Buscar por nombre es para cuando no lo ha dicho, y busca primero donde ella ha dicho. Toda la carpeta "
             "personal, el último recurso.")

    def test_guias(self):
        for nombre in ("pc.md", "pc-mixta.md", "pc-local.md"):
            texto = (AQUI / "instrucciones" / nombre).read_text(encoding="utf-8")
            with self.subTest(guia=nombre):
                self.assertIn("Si la persona dice dónde está", texto)
                self.assertIn("Toda la carpeta personal, el último recurso.", texto)
                self.assertNotIn("primero busca", texto)
        pc = (AQUI / "instrucciones" / "pc.md").read_text(encoding="utf-8")
        self.assertIn(self.REGLA, pc)
        # el caso «ha dicho el nombre entero y dónde»: se lee directamente, sin archivos.buscar
        linea = pc.index("ha dicho el nombre entero y dónde está")
        siguiente = pc[linea:].split("\n")[1]
        self.assertIn('"op":"docs.leer","ref":"descargas/<nombre>.pdf"', siguiente)
        self.assertNotIn("archivos.buscar", siguiente)
        self.assertEqual(P.PISTAS[("archivos", "listar")],
                         "orden: nombre|fecha|tamaño · tipo: carpeta|archivo|pdf|imagenes… (sin tipo = todo)")
        self.assertEqual(P.PISTAS[("archivos", "buscar")],
                         "en: donde ha dicho la persona (obligatorio); nombre o contiene · si ha escrito la ruta, no "
                         "busques: usa documentos/Nombre")


# ================================================================ A.6

class A6(Caso):
    def test_otra_carpeta_de_siempre(self):
        s = self.sesion(peticion="lee la carpeta T1 de mis prácticas")
        r = self.pedir(s, {"op": "archivos.buscar", "en": "documentos", "nombre": "T1"})
        self.assertEqual(r["estado"], "no_puedo", r["obs"])
        self.assertIn("La persona ha dicho «" + m("prácticas") + "»: mira ahí primero (practicas).", r["obs"])
        self.assertEqual(r["texto"], P._t("pista_sitio", "es"))
        self.limpio(r, "T1")
        r = self.pedir(s, {"op": "archivos.buscar", "en": "documentos", "nombre": "T1"})
        self.tarjeta_de(r, "Documentos")

    def test_si_ha_nombrado_esa_no(self):
        s = self.sesion(peticion="busca Inventada en documentos o en prácticas")
        r = self.pedir(s, {"op": "archivos.buscar", "en": "documentos", "nombre": "Inventada"})
        self.tarjeta_de(r, "Documentos")


# ================================================================ A.7

class A7(Caso):
    def test_errata(self):
        s = self.sesion(peticion="busca la carpeta ASIX-prueba-1 en documentos")
        antes = self.refs_de(s)
        r = self.pedir(s, {"op": "archivos.buscar", "en": "documentos", "nombre": "ASIX-prueba-l"})
        self.assertEqual(r["estado"], "no_puedo", r["obs"])
        self.assertIn("La persona ha escrito «ASIX-prueba-1», no «ASIX-prueba-l».", r["obs"])
        self.assertEqual(self.refs_de(s), antes)
        self.limpio(r)
        r = self.pedir(s, {"op": "archivos.buscar", "en": "documentos", "nombre": "ASIX-prueba-l"})
        self.tarjeta_de(r, "Documentos")                                   # (insiste: como hoy)

    def test_errata_en_una_ruta(self):
        s = self.sesion(peticion="lee apuntes.txt de Documentos/ASIX-prueba-1")
        r = self.pedir(s, {"op": "archivos.leer", "ref": "~/Documentos/ASIX-prueba-l/apuntes.txt"})
        self.assertEqual(r["estado"], "no_puedo", r["obs"])
        self.assertIn("La persona ha escrito «ASIX-prueba-1», no «ASIX-prueba-l».", r["obs"])

    def test_casi_igual(self):
        si = (("asix-prueba-1", "asix-prueba-l"), ("Apuntes", "apuntez"), ("informe", "informes"), ("redes", "rdes"),
              ("practicas-redes", "practicas-reds2"))
        no = (("asix", "asix"), ("ASIX", "asix"), ("abc", "abd"), ("redes", "rodas"), ("informe", "informal"),
              ("practicas-redes", "practicas-r"), ("UF1", "UF2"))
        for a, b in si:
            self.assertTrue(P._casi_igual(a, b), (a, b))
        for a, b in no:
            self.assertFalse(P._casi_igual(a, b), (a, b))


# ================================================================ A.0

class NuncaMirarMas(Caso):
    """(A.0) En ningún caso de A llegan al modelo ni a la persona otros nombres de la carpeta."""

    def casos(self):
        return (("crea una carpeta Parada dentro de mi carpeta Documentos/ASIX",
                 {"op": "archivos.buscar", "en": "documentos", "nombre": "ASIX"}, ()),
                ("tira a la papelera apuntes.txt de mi carpeta Documentos/ASIX",
                 {"op": "archivos.buscar", "en": "documentos", "nombre": "apuntes.txt"}, ("apuntes.txt",)),
                ("lee Documentos/ASIX/apuntes.txt", {"op": "archivos.listar", "ref": "documentos"}, ("apuntes.txt",)),
                ("lee Documentos/ASIX/apuntes.txt", {"op": "archivos.buscar", "en": "personal", "nombre": "x"},
                 ("apuntes.txt",)),
                ("busca el archivo Inventado", {"op": "archivos.buscar", "nombre": "Inventado"}, ()),
                ("busca Inventado en mis prácticas o en descargas", {"op": "archivos.buscar", "nombre": "Inventado"}, ()),
                ("lee la carpeta T1 de mis prácticas", {"op": "archivos.buscar", "en": "documentos", "nombre": "T1"},
                 ("T1",)),
                ("busca la carpeta ASIX-prueba-1 en documentos",
                 {"op": "archivos.buscar", "en": "documentos", "nombre": "ASIX-prueba-l"}, ()))

    def test_ni_la_obs_ni_el_texto_llevan_otros_nombres(self):
        for peticion, accion, suyos in self.casos():
            with self.subTest(peticion=peticion, accion=accion):
                s = self.sesion(peticion=peticion)
                with mock.patch.object(B, "entradas", _falla):
                    r = self.pedir(s, accion)
                self.assertIn(r["estado"], ("hecho", "no_puedo"), r["obs"])
                self.limpio(r, *suyos)

    def test_el_atajo_no_lista_la_carpeta(self):
        s = self.sesion(peticion="tira a la papelera apuntes.txt de mi carpeta Documentos/ASIX")
        with mock.patch.object(B, "entradas", _falla), mock.patch.object(os, "scandir", _falla):
            self.assertIsNotNone(s._atajo_buscar({"en": "documentos", "nombre": "apuntes.txt"}))


# ================================================================ B

class UnaTarjeta(Caso):
    PETICION = "crea una carpeta Parada dentro de Documentos/ASIX"

    def setUp(self):
        super().setUp()
        self.asix = os.path.realpath(self.casa.ruta("Documentos/ASIX"))

    def preparar(self, s):
        self.conceder("~/Documentos/ASIX", "leer", ctx=s.ctx)          # mirar sí; cambiar, aún no

    def crear(self, s, nombre="Parada"):
        return self.pedir(s, {"op": "archivos.crear_carpeta", "en": "documentos/ASIX", "nombre": nombre})

    def test_crear_dentro_una_sola_tarjeta(self):
        antes = B.permisos()
        s = self.sesion(peticion=self.PETICION)
        r = self.crear(s)
        self.assertEqual(r["estado"], "necesita_permiso", r["obs"])
        t = r["tarjeta"]
        self.assertEqual(t["clase"], "tanda")
        self.assertEqual(t["titulo"], P._t("tanda_titulo", "es"))
        self.assertEqual(t["botones"], ["vez", "siempre", "no"])
        self.assertEqual(t["etiquetas"], {"vez": P._t("b_si", "es"), "siempre": "Siempre en esta carpeta",
                                          "no": P._t("b_no", "es")})
        self.assertEqual(t["aviso"], "")
        linea = "Es la primera vez que cambio algo en ~/Documentos/ASIX."
        self.assertIn(linea, t["cuerpo"])
        self.assertEqual(t["cuerpo"][-2:], [linea, P._t("tanda_pie", "es")])          # (justo antes del pie)
        r = self.responder(s, r, "vez")
        self.assertEqual(r["estado"], "hecho", r["obs"])
        self.assertIsNone(r["tarjeta"])
        self.assertTrue(os.path.isdir(self.casa.ruta("Documentos/ASIX/Parada")))
        self.assertEqual(B.permisos(), antes)
        # otro cambio ahí en la misma tarea: ya no es la primera vez
        r = self.crear(s, "Otra")
        self.assertEqual(r["estado"], "necesita_permiso", r["obs"])
        self.assertNotIn(linea, r["tarjeta"]["cuerpo"])
        self.assertEqual(r["tarjeta"]["botones"], ["vez", "no"])

    def test_en_catalan_y_en_ingles(self):
        for idioma, linea, siempre in (
                ("ca", "És la primera vegada que canvio alguna cosa a ~/Documentos/ASIX.", "Sempre en aquesta carpeta"),
                ("en", "This is the first time I change something in ~/Documentos/ASIX.", "Always in this folder")):
            with self.subTest(idioma=idioma):
                r = self.crear(self.sesion(peticion=self.PETICION, idioma=idioma))
                self.assertIn(linea, r["tarjeta"]["cuerpo"])
                self.assertEqual(r["tarjeta"]["etiquetas"]["siempre"], siempre)

    def test_siempre_en_esta_carpeta(self):
        s = self.sesion(peticion=self.PETICION)
        r = self.responder(s, self.crear(s), "siempre")
        self.assertEqual(r["estado"], "hecho", r["obs"])
        self.assertEqual(B.permiso_carpeta(self.asix, "escribir", None), "si")
        self.assertEqual([(c["vista"], c["para"]) for c in B.permisos()["carpetas"]], [("~/Documentos/ASIX", "escribir")])
        s2 = self.sesion(peticion="crea una carpeta Otra dentro de Documentos/ASIX")
        r = self.crear(s2, "Otra")
        self.assertEqual(r["estado"], "necesita_permiso", r["obs"])
        self.assertEqual(r["tarjeta"]["clase"], "tanda")
        self.assertEqual(r["tarjeta"]["botones"], ["vez", "no"])
        self.assertFalse(any("primera vez" in x for x in r["tarjeta"]["cuerpo"]))

    def test_carpeta_personal(self):
        s = self.sesion(peticion="crea una carpeta Parada en mi carpeta personal")
        r = self.pedir(s, {"op": "archivos.crear_carpeta", "en": "personal", "nombre": "Parada"})
        self.assertEqual(r["estado"], "necesita_permiso", r["obs"])
        self.assertEqual(r["tarjeta"]["clase"], "tanda")
        self.assertEqual(r["tarjeta"]["botones"], ["vez", "no"])
        self.assertEqual(r["tarjeta"]["aviso"], B.t("aviso_casa", "es"))
        r = self.responder(s, r, "vez")
        self.assertEqual(r["estado"], "hecho", r["obs"])
        self.assertTrue(os.path.isdir(self.casa.ruta("Parada")))

    def test_dos_carpetas_como_hoy(self):
        s = self.sesion(peticion="crea una carpeta Parada dentro de Documentos/ASIX y otra en descargas")
        r = self.pedir(s, {"ops": [{"op": "archivos.crear_carpeta", "en": "documentos/ASIX", "nombre": "Parada"},
                                   {"op": "archivos.crear_carpeta", "en": "descargas", "nombre": "Parada"}]})
        self.assertEqual(r["tarjeta"]["clase"], "tanda")
        self.assertEqual(r["tarjeta"]["botones"], ["vez", "no"])
        self.assertFalse(any("primera vez" in x for x in r["tarjeta"]["cuerpo"]))
        vistas = []
        while r["estado"] == "necesita_permiso":
            vistas.append(r["tarjeta"]["clase"])
            r = self.responder(s, r, "vez")
        self.assertEqual(r["estado"], "hecho", r["obs"])
        self.assertEqual(vistas.count("carpeta"), 2, vistas)

    def test_no(self):
        s = self.sesion(peticion=self.PETICION)
        r = self.crear(s)
        with mock.patch.object(B, "dar_carpeta", wraps=B.dar_carpeta) as dar:
            r = self.responder(s, r, "no")
        self.assertEqual(r["estado"], "cortado")
        dar.assert_not_called()
        self.assertFalse(os.path.exists(self.casa.ruta("Documentos/ASIX/Parada")))
        self.assertEqual(B.permiso_carpeta(self.asix, "escribir", s.ctx), "preguntar")

    def test_vez_sin_usar_se_retira(self):
        s = self.sesion(peticion=self.PETICION)
        r = self.crear(s)
        antes = set(s.ctx.concedido)
        self.parada.pulsar()
        r = self.responder(s, r, "vez")
        self.assertNotEqual(r["estado"], "hecho")
        self.assertFalse(os.path.exists(self.casa.ruta("Documentos/ASIX/Parada")))
        self.assertEqual(set(s.ctx.concedido), antes)
        self.assertEqual(B.permiso_carpeta(self.asix, "escribir", s.ctx), "preguntar")


# ================================================================ C.3

class OrdenQueMira(TP.Comun, TO.Base):
    def test_una_orden_que_solo_mira(self):
        self.programas("python3")
        self.lanzador.guion.update({"python3": (0, "Python 3.12.0\n", "")})
        for idioma, texto in (("es", "Ejecutar «python3 --version»"), ("ca", "Executar «python3 --version»"),
                              ("en", "Run «python3 --version»")):
            with self.subTest(idioma=idioma):
                s = self.sesion(idioma=idioma)
                r = self.pedir(s, {"op": "orden.orden", "orden": "python3 --version"})
                self.assertEqual(r["estado"], "hecho", r["obs"])
                self.assertEqual(len(r["hechos"]), 1)
                h = r["hechos"][0]
                self.assertIs(h["solo_mira"], True)
                self.assertEqual(h["texto"], texto)
                for x in ("en tu ordenador", "al teu ordinador", "on your computer"):
                    self.assertNotIn(x, h["texto"])

    def test_una_orden_que_cambia(self):
        self.programas("git")
        self.lanzador.guion.update({"git": (0, "Hecho\n", "")})
        s = self.sesion()
        r = self.todo_si(s, self.pedir(s, {"op": "orden.orden", "orden": "git init", "carpeta": "practicas"}))
        self.assertEqual(r["estado"], "hecho", r["obs"])
        h = r["hechos"][0]
        self.assertIs(h["solo_mira"], False)
        self.assertEqual(h["texto"], "Ejecutar «git init»")

    def test_lo_demas_no_solo_mira(self):
        s = self.sesion()
        self.conceder("~/Documentos/ASIX", "leer", ctx=s.ctx)
        r = self.pedir(s, {"op": "archivos.leer", "ref": "~/Documentos/ASIX/apuntes.txt"})
        for h in r["hechos"]:
            self.assertIs(h["solo_mira"], False)


# ================================================================ D (por el puente)

class DeshacerPorElPuente(Caso):
    def test_crear_carpeta_y_deshacer_no_llena_la_papelera(self):
        s = self.sesion(peticion="crea una carpeta Parada dentro de Documentos/ASIX")
        r = self.todo_si(s, self.pedir(s, {"op": "archivos.crear_carpeta", "en": "documentos/ASIX", "nombre": "Parada"}))
        self.assertEqual(r["estado"], "hecho", r["obs"])
        d = r["hechos"][0]["deshacer"]
        self.assertTrue(d)
        r = self.mirar(s, s.deshacer(d))
        self.assertEqual(r["estado"], "hecho", r["obs"])
        self.assertFalse(os.path.exists(self.casa.ruta("Documentos/ASIX/Parada")))
        self.assertEqual(self.papelera.mandados, [])
        self.assertNotIn("papelera", r["texto"])

    def test_con_algo_dentro_lo_dice(self):
        # (remate de la ronda 2: §D decía «con algo dentro, a la papelera y decirlo»; el punto I.1 del encargo, más nuevo,
        # manda lo contrario: NUNCA se manda a la papelera una carpeta con cosas como forma de deshacer. Gana I.1: no se
        # toca nada y se dice qué hacer antes)
        s = self.sesion(peticion="crea una carpeta Parada dentro de Documentos/ASIX")
        r = self.todo_si(s, self.pedir(s, {"op": "archivos.crear_carpeta", "en": "documentos/ASIX", "nombre": "Parada"}))
        self.casa.escribir("Documentos/ASIX/Parada/nota.txt", "algo\n")
        r = self.mirar(s, s.deshacer(r["hechos"][0]["deshacer"]))
        self.assertEqual(r["estado"], "no_puedo", r["obs"])
        self.assertEqual(self.papelera.mandados, [])
        self.assertTrue(os.path.isfile(self.casa.ruta("Documentos/ASIX/Parada/nota.txt")))
        self.assertEqual(r["texto"], B.t("deshacer_lleno_1", "es", vista="~/Documentos/ASIX/Parada"))
        self.assertNotIn("papelera", r["texto"])


# ================================================================ G

class VistaApagada(TP.VistaBase):
    """(G.5) Sin SCRIPTS_ASIX_VISTA=1 no hay NINGÚN camino a la foto (la quita a propósito tras la preparación)."""

    def setUp(self):
        super().setUp()
        p = mock.patch.dict(os.environ)
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop("SCRIPTS_ASIX_VISTA", None)

    def test_apagada_no_hay_camino(self):
        s = self.con_vista(self.sesion())
        self.assertIsNone(s.vision)
        self.assertIsNone(s.ctx.vision)
        self.assertNotIn("ventanas.mirar", s.catalogo("pulsa el icono de la lupa"))
        r = self.mirar_(s, self.ventana(s))
        self.assertEqual(r["estado"], "no_puedo")
        self.assertIn(P.NO_VISTA, r["obs"])
        self.assertEqual(r["texto"], P._t("mirar_apagado", "es"))
        self.assertEqual(self.ojos.llamadas, [])
        self.assertEqual(self.llamadas_pieza, [])
        # en un lote, tampoco
        r = self.pedir(s, {"ops": [{"op": "ventanas.abiertas"}, {"op": "ventanas.mirar", "ventana": "v1",
                                                                  "pregunta": "¿qué icono es?"}]})
        self.assertEqual(r["estado"], "no_puedo")
        self.assertEqual(self.ojos.llamadas, [])

    def test_apagada_ajustes_y_guia(self):
        with mock.patch.dict(os.environ, {"SCRIPTS_ASIX_VISTA": "1"}):
            self.assertIsNotNone(B.dar_foto(self.app_id, "gemini", "siempre", None, "Editor X"))
            self.assertTrue(B.permisos()["fotos"])
        self.assertEqual(B.permisos()["fotos"], [])
        self.assertNotIn("ventanas.mirar", (AQUI / "instrucciones" / "pc.md").read_text(encoding="utf-8"))

    def test_los_textos(self):
        self.assertEqual(P.TEXTOS["mirar_apagado"],
                         ("Mirar ventanas en foto no está disponible en esta versión.",
                          "Mirar finestres en foto no està disponible en aquesta versió.",
                          "Looking at windows in a photo is not available in this version."))

    def test_encendida_como_hoy(self):
        with mock.patch.dict(os.environ, {"SCRIPTS_ASIX_VISTA": "1"}):
            s = self.con_vista(self.sesion())
            self.assertEqual(s.ctx.vision["servicio"], "gemini")
            self.assertIn(P.LINEA_MIRAR, s.catalogo("pulsa el icono de la lupa"))
            r = self.mirar_(s, self.ventana(s))
            self.assertEqual(r["estado"], "necesita_permiso", r["obs"])
            self.assertEqual(r["tarjeta"]["clase"], "vista")


# ================================================================ remate de la ronda 2 (hallazgos de los revisores)

class VistaApagadaEnVivo(TP.VistaBase):
    """(G) «mirar» se decide en cada llamada: si la variable se apaga a media tarea (sin otra poner_vision), la Sesion
    ya no ofrece «mirar», la pieza no hace la foto y no llega nada a `ojos`."""

    def test_apagarla_a_media_tarea(self):
        s = self.con_vista(self.sesion())                  # (VistaBase la ha encendido en su preparación)
        self.assertIsNotNone(s.vision)
        self.permiso_foto(s)
        v = self.ventana(s)
        self.assertIn("ventanas.mirar", s.catalogo("pulsa el icono de la lupa"))
        with mock.patch.dict(os.environ):
            os.environ.pop("SCRIPTS_ASIX_VISTA", None)
            r = self.mirar_(s, v)
            self.assertEqual(r["estado"], "no_puedo", r["obs"])
            self.assertIn(P.NO_VISTA, r["obs"])
            self.assertEqual(r["texto"], P._t("mirar_apagado", "es"))
            self.assertNotIn("ventanas.mirar", s.catalogo("pulsa el icono de la lupa"))
        self.assertEqual(self.ojos.llamadas, [])
        self.assertEqual(self.llamadas_pieza, [])


class AtajoSinDatosDeDentro(Caso):
    """(A.1) El atajo contesta sin tarjeta de la carpeta: solo el nombre que escribió la persona y dónde está; ni el
    tamaño ni la fecha (son datos de dentro de una carpeta que aún no se ha dejado mirar)."""

    def test_sin_tamano(self):
        s = self.sesion(peticion="lee Documentos/ASIX/apuntes.txt")
        r = self.pedir(s, {"op": "archivos.buscar", "en": "documentos", "nombre": "apuntes.txt"})
        self.assertEqual(r["estado"], "hecho", r["obs"])
        self.assertNotRegex(r["obs"] + r["texto"], r"\d\s?(B|KB|MB|GB|bytes)\b")
        self.assertRegex(r["obs"], r"a\d+ apuntes\.txt · en ~/Documentos/ASIX")


class ErrataNoEsOtraCifra(Caso):
    """(A.7) «practica1» / «practica2» no es una errata: es otro de la serie (el modelo puede buscarlo con razón)."""

    def test_otra_cifra(self):
        self.casa.escribir("Documentos/ASIX/practica2", "")
        s = self.sesion(peticion="compara practica1 con la siguiente en Documentos/ASIX")
        r = self.pedir(s, {"op": "archivos.buscar", "en": "documentos/ASIX", "nombre": "practica2"})
        self.assertNotIn("La persona ha escrito", r["obs"])
        self.assertFalse(P._otra_cifra("asix-prueba-1", "asix-prueba-l"))          # (una letra por una cifra: sí errata)
        self.assertTrue(P._otra_cifra("practica1", "practica2"))
        self.assertTrue(P._otra_cifra("UF12", "UF13"))
        self.assertFalse(P._otra_cifra("practica1", "practica12"))


class PistaConTextoLargo(Caso):
    """(A.2) Un texto largo de la persona no hace leer la carpeta una vez por palabra: se lee una sola vez."""

    def test_la_carpeta_se_lee_una_vez(self):
        for i in range(300):
            self.casa.escribir(f"Descargas/relleno{i}.txt", "")
        s = self.sesion(peticion="x")
        s.alumno("mira esto: " + " ".join(f"palabra{i}" for i in range(400)))
        n = []
        real = os.listdir

        def cuenta(*a, **k):
            n.append(a)
            return real(*a, **k)
        with mock.patch.object(os, "listdir", cuenta):
            r = s.pedir({"op": "archivos.listar", "ref": "descargas"})
        self.assertEqual(r["estado"], "necesita_permiso", r["obs"])       # (nada de dentro: la tarjeta de hoy)
        self.assertLessEqual(len(n), 1, n[:3])


class PistaConTrozosConBarra(Caso):
    """(A.2, arreglo final) Un texto pegado con muchos trozos con barra («12/05/2026», «TCP/IP», rutas) no hace que la
    pista cueste el cuadrado: cada trozo se mira una vez, como mucho los TOPE_NOMBRES_A2 primeros, y cada carpeta se lee
    una sola vez. (Antes: con 240 trozos, decenas de segundos con la sesión cogida.)"""

    def setUp(self):
        super().setUp()
        for i in range(50):
            self.casa.escribir(f"Descargas/relleno{i}.txt", "")

    def contar(self, s, accion):
        vistos, leidas = [], []
        de_siempre, listdir = P._de_siempre, os.listdir

        def cuenta_siempre(t):
            vistos.append(t)
            return de_siempre(t)

        def cuenta_listdir(*a, **k):
            leidas.append(a)
            return listdir(*a, **k)
        with mock.patch.object(P, "_de_siempre", cuenta_siempre), mock.patch.object(os, "listdir", cuenta_listdir):
            r = s.pedir(accion)
        return r, vistos, leidas

    def test_cada_trozo_una_vez(self):
        n = 80
        s = self.sesion(peticion="x")
        s.alumno("facturas: " + " ".join(f"{1 + i % 28:02d}/{1 + i % 12:02d}/{2000 + i}" for i in range(n)))
        r, vistos, leidas = self.contar(s, {"op": "archivos.listar", "ref": "descargas"})
        self.assertEqual(r["estado"], "necesita_permiso", r["obs"])       # (nada de dentro: la tarjeta de hoy)
        self.assertLess(len(vistos), 4 * n, "se mira cada trozo muchas veces")
        self.assertLessEqual(len(leidas), 2, leidas[:3])

    def test_como_mucho_los_primeros(self):
        n = P.TOPE_NOMBRES_A2 + 40
        s = self.sesion(peticion="x")
        s.alumno("lista: " + " ".join(f"zq{i}/wv{i}" for i in range(n)))
        llamadas = []
        ruta = P.Sesion._ruta_de_la_persona

        def cuenta(self_, x, *a, **k):
            llamadas.append(x)
            return ruta(self_, x, *a, **k)
        with mock.patch.object(P.Sesion, "_ruta_de_la_persona", cuenta):
            r = s.pedir({"op": "archivos.listar", "ref": "descargas"})
        self.assertEqual(r["estado"], "necesita_permiso", r["obs"])
        self.assertLessEqual(len(set(llamadas)), P.TOPE_NOMBRES_A2)
        self.assertNotIn(f"zq{n - 1}/wv{n - 1}", llamadas)             # (lo de después del tope ni se mira)
        self.assertLessEqual(len(llamadas), 2 * P.TOPE_NOMBRES_A2)

    def test_su_ruta_sigue_dando_la_pista(self):
        # (lo de siempre sigue: con trozos con barra delante, la ruta suya da la pista)
        self.casa.escribir("Descargas/Pack/uno.txt", "uno\n")
        s = self.sesion(peticion="x")
        s.alumno(" ".join(f"{1 + i % 28:02d}/{1 + i % 12:02d}/{2000 + i}" for i in range(30)) + " Descargas/Pack")
        r, _, _ = self.contar(s, {"op": "archivos.listar", "ref": "descargas"})
        self.assertEqual(r["estado"], "no_puedo", r["obs"])
        self.assertIn("La persona ha nombrado «" + m("descargas/Pack") + "»", r["obs"])


if __name__ == "__main__":
    unittest.main()
