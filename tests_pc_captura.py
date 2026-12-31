"""Pruebas de pc_captura (la foto de UNA ventana en Wayland por el cuadro del sistema): CONTRATO-VISTA-WAYLAND §6.1.

Nada de aquí habla con el portal del escritorio, PipeWire, GStreamer ni el lector de verdad: las puertas de pc_captura se
cambian por las de MENTIRA de testkit_pc (PortalF, VideoF, PuertasCapturaF, con un reloj falso), y el blindaje de
testkit_pc está encendido. Las imágenes se generan aquí mismo (fotograma_falso).
"""
import testkit  # noqa: F401
import testkit_pc
import ast
import importlib
import io
import re
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import pc_base as B
import pc_captura as C

from testkit_pc import Parada, PortalF, VideoF, fotograma_falso  # noqa: E402

AQUI = Path(__file__).resolve().parent
FUENTE = (AQUI / "pc_captura.py").read_text(encoding="utf-8")
SC = "org.freedesktop.portal.ScreenCast"
PETICION = "org.freedesktop.portal.Request"
SESION = "org.freedesktop.portal.Session"
PROPS = "org.freedesktop.DBus.Properties"
RUTA_PETICION = "/org/freedesktop/portal/desktop/request/1_42/"
TOKEN = re.compile(r"^vista_[0-9a-f]{16}$")


def nada():
    return False


class Base(testkit_pc.CasoPC):
    def setUp(self):
        super().setUp()
        self.sistema.entorno_["XDG_SESSION_TYPE"] = "wayland"
        self.assertEqual(C._SESIONES, {}, "otra prueba ha dejado una sesión abierta")

    def puertas(self, **k):
        return self.captura_falsa(**k)

    def tomar(self, clave="k", parar=nada, **k):
        return C.tomar(clave, parar=parar, **k)

    def metodos(self, p):
        return [(i, m) for (i, m, _) in p.portal.llamadas]

    def assertNadaVivo(self, p, clave="k"):
        self.assertFalse(C.abierta(clave))
        self.assertEqual(p.portal.vivas(), 0)
        self.assertEqual(p.fds_abiertos(), set())
        self.assertEqual(p.portal.subs_vivas(), 0)
        self.assertEqual(C._SESIONES, {})


# ================================================================ C-1, C-2, C-4, C-18: lo que se ve en el código

class Codigo(Base):
    def test_c1_importar_no_carga_gi_ocr_ni_pil(self):
        arbol = ast.parse(FUENTE)
        arriba, dentro = set(), set()

        def nombres(n):
            if isinstance(n, ast.Import):
                return {a.name.split(".")[0] for a in n.names}
            if isinstance(n, ast.ImportFrom):
                return {(n.module or "").split(".")[0]}
            return set()

        def mirar(nodos, en_funcion):
            for n in nodos:
                (dentro if en_funcion else arriba).update(nombres(n))
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                    mirar(ast.iter_child_nodes(n), True)
                else:
                    mirar(ast.iter_child_nodes(n), en_funcion)
        mirar(arbol.body, False)
        self.assertFalse(arriba & {"gi", "ocr", "PIL"}, arriba)
        self.assertTrue(arriba <= {"io", "queue", "secrets", "threading", "time", "pc_base"}, arriba)
        self.assertTrue({"gi", "ocr", "PIL"} <= dentro, dentro)
        antes = set(sys.modules)
        importlib.reload(C)                 # (con el blindaje encendido: cargar gi.repository reventaría)
        nuevos = {m.split(".")[0] for m in set(sys.modules) - antes}
        self.assertFalse(nuevos & {"gi", "ocr", "PIL"}, nuevos)

    def test_c2_las_puertas_de_verdad_revientan_bajo_las_pruebas(self):
        reales = C._PuertasReales()
        for hacer, texto in ((reales.bus, "el portal del escritorio"), (reales.video, "PipeWire y GStreamer"),
                             (lambda: reales.leer(b"x"), "el lector de pantalla"),
                             (lambda: reales.cerrar_fd(1000), "un descriptor del sistema")):
            with self.salta_cerrojo(texto):
                hacer()

    def test_c4_sin_trucos_en_el_codigo(self):
        for prohibido in ("org.gnome.Mutter", "org.gnome.Shell", "Remote" + "Desktop", "Screen" + "shot",
                          "persist" + "_mode", "restore" + "_token", "cursor" + "_mode", "target" + "-object"):
            self.assertNotIn(prohibido, FUENTE, prohibido)
        self.assertEqual(C.VENTANA, 2)
        m = re.search(r'f"pipewiresrc ([^"]*)"\s*"([^"]*)"\s*"([^"]*)"', FUENTE)
        self.assertIsNotNone(m)
        tuberia = "".join(m.groups())
        self.assertIn("path={int(nodo)}", tuberia)
        self.assertTrue(tuberia.split("!")[1].strip() == "video/x-raw", tuberia)
        self.assertIn("format=RGBx", tuberia)

    def test_c18_ningun_archivo_ni_en_el_codigo_ni_en_la_casa(self):
        for prohibido in ("open(", "tempfile", "mkstemp", "NamedTemporaryFile"):
            self.assertNotIn(prohibido, FUENTE, prohibido)
        guardados = re.findall(r"\.save\((\w+)", FUENTE)
        self.assertTrue(guardados)
        for nombre in guardados:
            self.assertRegex(FUENTE, rf"\b{nombre} = io\.BytesIO\(\)")
        antes = testkit_pc.arbol(self.base)
        p = self.puertas(textos=[{"text": "Hola", "x": 1, "y": 1, "w": 20, "h": 8}])
        self.assertTrue(self.tomar()["ok"])
        C.cerrar_todas()
        self.assertEqual(testkit_pc.arbol(self.base), antes)
        self.assertEqual(len(p.leidos), 1)


# ================================================================ C-3, C-5, C-22: el flujo con el portal

class Flujo(Base):
    def test_c3_las_llamadas_y_sus_opciones_exactas(self):
        p = self.puertas()
        r = self.tomar()
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["cuadro"])
        self.assertEqual(self.metodos(p), [(SC, "CreateSession"), (SC, "SelectSources"), (SC, "Start"),
                                           (SC, "OpenPipeWireRemote")])
        crear, fuentes, inicio, remoto = (a for (_, _, a) in p.portal.llamadas)
        self.assertEqual(len(crear), 1)
        self.assertEqual(set(crear[0]), {"handle_token", "session_handle_token"})
        self.assertTrue(all(v[0] == "s" for v in crear[0].values()))
        sesion = p.portal.rutas_sesion()[0]
        self.assertEqual(sesion, "/org/freedesktop/portal/desktop/session/1_42/" + crear[0]["session_handle_token"][1])
        self.assertEqual(fuentes[0], sesion)
        self.assertEqual(set(fuentes[1]), {"handle_token", "types", "multiple"})
        self.assertEqual(fuentes[1]["types"], ("u", 2))
        self.assertEqual(fuentes[1]["multiple"], ("b", False))
        self.assertEqual(len(fuentes), 2)
        self.assertEqual(inicio[:2], (sesion, ""))
        self.assertEqual(set(inicio[2]), {"handle_token"})
        self.assertEqual(remoto, (sesion, {}))
        self.assertEqual((r["ancho"], r["alto"]), (300, 200))
        C.disponible("es", refrescar=True)
        C.cerrar_todas()
        self.assertTrue({i for (i, _) in self.metodos(p)} <= {SC, PETICION, SESION, PROPS})

    def test_c5_suscrito_antes_de_llamar_y_tokens_unicos(self):
        for distinta in (False, True):
            with self.subTest(ruta_distinta=distinta):
                p = self.puertas(portal=PortalF(ruta_distinta=distinta))
                self.assertTrue(self.tomar()["ok"])
                tokens = []
                for (_, metodo, args) in p.portal.llamadas[:3]:
                    tok = args[-1]["handle_token"][1]
                    tokens.append(tok)
                    i = p.portal.orden.index(("llamar", metodo))
                    self.assertIn(("suscribir", RUTA_PETICION + tok), p.portal.orden[:i], metodo)
                    if distinta:
                        self.assertIn(("suscribir", RUTA_PETICION + "otra_" + tok), p.portal.orden[i:], metodo)
                tokens.append(p.portal.llamadas[0][2][0]["session_handle_token"][1])
                self.assertTrue(all(TOKEN.match(t) for t in tokens), tokens)
                self.assertEqual(len(set(tokens)), 4)
                self.assertEqual(p.portal.subs_vivas(), 1)      # (la de Closed, con la sesión viva)
                self.assertTrue(C.abierta("k"))
                C.cerrar_todas()
                self.assertEqual(p.portal.subs_vivas(), 0)

    def test_c22_todo_el_bus_desde_el_hilo_pc_captura(self):
        p = self.puertas(textos=[{"text": "a", "x": 0, "y": 0, "w": 5, "h": 5}])
        self.assertTrue(C.disponible("es", refrescar=True)["hay"])
        self.assertTrue(self.tomar()["ok"])
        self.assertTrue(self.tomar()["ok"])
        self.assertEqual(C.cerrar("k"), True)
        self.assertEqual(p.portal.hilos, {"pc-captura"})
        self.assertEqual(p.video.hilos, {"pc-captura"})
        self.assertEqual(p.hilos_lector, {"pc-captura-lector"})


# ================================================================ C-6 a C-9: las sesiones

class Sesiones(Base):
    def test_c6_misma_clave_un_cuadro_otra_clave_cierra_la_vieja_antes(self):
        p = self.puertas()
        avisos = []

        def avisar():
            avisos.append((threading.current_thread().name, len(p.portal.llamadas)))
        r1 = self.tomar(avisar=avisar)
        r2 = self.tomar(avisar=avisar)
        self.assertTrue(r1["ok"] and r2["ok"])
        self.assertEqual((r1["cuadro"], r2["cuadro"]), (True, False))
        self.assertEqual(p.portal.cuadros, 1)
        self.assertEqual([m for (_, m) in self.metodos(p)].count("OpenPipeWireRemote"), 1)
        self.assertEqual(len(p.video.pedidos), 2)
        self.assertEqual(p.video.pedidos[0], p.video.pedidos[1])
        self.assertEqual([e for e in p.eventos if e[0] == "empieza"], [("empieza", 0), ("empieza", 1)])
        self.assertEqual(avisos, [(threading.current_thread().name, 0)])   # (una vez, aquí y ANTES de CreateSession)
        r3 = self.tomar("otra", avisar=avisar)
        self.assertTrue(r3["ok"] and r3["cuadro"])
        self.assertEqual(len(avisos), 2)
        cierre = self.metodos(p).index((SESION, "Close"))
        segunda = [k for k, x in enumerate(self.metodos(p)) if x == (SC, "CreateSession")][1]
        self.assertLess(cierre, segunda)
        self.assertEqual(p.portal.max_vivas, 1)
        self.assertFalse(C.abierta("k"))
        self.assertTrue(C.abierta("otra"))
        self.assertIn(1000, p.fds_cerrados)

    def test_c7_cerrar_en_orden_y_sin_repetir(self):
        for como in ("cerrar", "cerrar_todas"):
            with self.subTest(como=como):
                p = self.puertas()
                self.assertTrue(self.tomar()["ok"])
                ruta = p.portal.rutas_sesion()[0]
                fd = p.portal.fds_dados[0]
                self.assertEqual(C.cerrar("k") if como == "cerrar" else C.cerrar_todas(), 1 if como != "cerrar" else True)
                acaba = max(i for i, e in enumerate(p.eventos) if e[0] == "acaba")
                self.assertLess(acaba, p.eventos.index(("fd_cerrado", fd)))
                self.assertLess(p.eventos.index(("fd_cerrado", fd)), p.eventos.index(("sesion_cerrada", ruta)))
                self.assertNadaVivo(p)
                antes = list(p.eventos), list(p.portal.llamadas)
                self.assertEqual(C.cerrar("k") if como == "cerrar" else C.cerrar_todas(), False if como == "cerrar" else 0)
                self.assertEqual((list(p.eventos), list(p.portal.llamadas)), antes)
        p = self.puertas()
        self.assertEqual(C.cerrar_todas(), 0)
        self.assertEqual(C.cerrar("nadie"), False)
        self.assertEqual(C.caducar(), 0)
        self.assertEqual(p.buses, 0)

    def test_c7_sin_sesiones_ni_doble_no_salta_el_cerrojo(self):
        self.assertIsInstance(C.PUERTAS, C._PuertasReales)
        self.assertEqual(C.cerrar_todas(), 0)
        self.assertEqual(C.cerrar(("w", 1, "x")), False)
        self.assertEqual(C.caducar(), 0)
        self.assertFalse(C.abierta(("w", 1, "x")))
        # (y _comprobar_cerrojo, al acabar, mira que nada ha saltado)

    def test_c8_cerrada_por_el_sistema(self):
        p = self.puertas()
        self.assertTrue(self.tomar()["ok"])
        p.portal.cerrar_desde_sistema()
        r = self.tomar()
        self.assertTrue(r["ok"] and r["cuadro"], r)
        self.assertEqual(p.portal.cuadros, 2)
        self.assertIn(p.portal.fds_dados[0], p.fds_cerrados)
        self.assertEqual(p.portal.vivas(), 1)
        C.cerrar_todas()
        # durante la espera del cuadro
        portal = PortalF(inicio=None)
        portal.al_inicio = lambda: portal.cerrar_desde_sistema()
        p = self.puertas(portal=portal)
        r = self.tomar()
        self.assertEqual(r, {"ok": False, "motivo": "cerrada", "cuadro": True})
        self.assertNadaVivo(p)
        self.assertLess(p.t, 1.0)
        self.assertEqual(p.video.pedidos, [])

    def test_c9_caduca_a_los_180_s_sin_uso(self):
        with mock.patch.object(C, "_VUELTA", 60.0):           # (que el hilo no caduque por su cuenta a mitad)
            p = self.puertas()
            self.assertTrue(self.tomar()["ok"])
            p.t = 179.0
            self.assertEqual(C.caducar(), 0)
            self.assertTrue(C.abierta("k"))
            p.t = 181.0
            self.assertEqual(C.caducar(), 1)
            self.assertFalse(C.abierta("k"))
            self.assertNadaVivo(p)


# ================================================================ C-10 a C-15, C-19: los «no» y los topes

class Nos(Base):
    def test_c10_dijo_no_en_el_cuadro(self):
        for codigo in (1, 2):
            with self.subTest(codigo=codigo):
                p = self.puertas(portal=PortalF(inicio=codigo))
                self.assertEqual(self.tomar(), {"ok": False, "motivo": "dijo_no", "cuadro": True})
                self.assertNadaVivo(p)
                self.assertEqual(p.video.pedidos, [])
                self.assertEqual(p.portal.fds_dados, [])

    def test_c11_tope_del_cuadro(self):
        for tope in (C.TOPE_CUADRO, 30.0):
            with self.subTest(tope=tope):
                p = self.puertas(portal=PortalF(inicio=None))
                r = self.tomar(tope_cuadro=tope)
                self.assertEqual(r, {"ok": False, "motivo": "tope_cuadro", "cuadro": True})
                self.assertGreaterEqual(p.t, tope)
                self.assertLess(p.t, tope + 0.2)
                inicio = next(a for (_, m, a) in p.portal.llamadas if m == "Start")
                # (medido de verdad: cerrar la PETICIÓN tumba el servicio del cuadro; se corta cerrando la SESIÓN)
                self.assertEqual(p.portal.cerradas_peticion, [])
                self.assertEqual(p.portal.cerradas_sesion, [inicio[0]])
                self.assertEqual(p.video.pedidos, [])
                self.assertNadaVivo(p)

    def test_c12_parar_durante_el_cuadro(self):
        p = self.puertas(portal=PortalF(inicio=None))
        parada, marca = Parada(tras=40), {}

        def parar():
            si = parada()
            if si:
                marca.setdefault("t", p.t)
            return si
        self.assertEqual(self.tomar(parar=parar), {"ok": False, "motivo": "parado", "cuadro": True})
        self.assertLess(p.t - marca["t"], 1.0)
        self.assertEqual(p.portal.cerradas_peticion, [])     # (nunca la petición: se cierra la sesión)
        self.assertEqual(len(p.portal.cerradas_sesion), 1)
        self.assertNadaVivo(p)

    def test_c12_cerrar_todas_desde_otro_hilo_durante_el_cuadro(self):
        p = self.puertas(portal=PortalF(inicio=None))
        caja = {}
        h = threading.Thread(target=lambda: caja.update(r=self.tomar(tope_cuadro=10 ** 9)))
        h.start()
        fin = time.monotonic() + 10
        while p.portal.cuadros == 0 and time.monotonic() < fin:
            time.sleep(0.01)
        self.assertEqual(p.portal.cuadros, 1)
        self.assertEqual(C.cerrar_todas(), 1)
        h.join(10)
        self.assertFalse(h.is_alive())
        self.assertEqual(caja["r"], {"ok": False, "motivo": "parado", "cuadro": True})
        self.assertNadaVivo(p)

    def test_c12_parar_al_entrar_cierra_la_sesion_de_esa_clave(self):
        p = self.puertas()
        avisos = []
        self.assertTrue(self.tomar()["ok"])
        r = self.tomar(parar=lambda: True, avisar=lambda: avisos.append(1))
        self.assertEqual(r, {"ok": False, "motivo": "parado", "cuadro": False})
        self.assertEqual(avisos, [])
        self.assertNadaVivo(p)

        def revienta():
            raise RuntimeError("parar que lanza")
        self.assertEqual(self.tomar(parar=revienta)["motivo"], "parado")    # (si parar lanza, cuenta como parar)
        self.assertEqual(p.portal.cuadros, 1)

    def test_c13_solo_un_stream_de_tipo_ventana(self):
        casos = {"vacío": [], "dos": [(57, {"source_type": 2}), (58, {"source_type": 2})],
                 "pantalla": [(57, {"source_type": 1})], "virtual": [(57, {"source_type": 4})],
                 "sin tipo": [(57, {"id": "0"})], "tipo en texto": [(57, {"source_type": "2"})]}
        for nombre, streams in casos.items():
            with self.subTest(nombre):
                p = self.puertas(portal=PortalF(streams=streams))
                self.assertEqual(self.tomar(), {"ok": False, "motivo": "no_es_ventana", "cuadro": True})
                self.assertEqual(p.video.pedidos, [])
                self.assertNadaVivo(p)

    def test_c14_fallos_y_topes_de_las_peticiones(self):
        casos = {"crear sin respuesta": dict(crear=None), "fuentes sin respuesta": dict(fuentes=None),
                 "crear dice 2": dict(crear=2), "fuentes dice 2": dict(fuentes=2), "start dice 3": dict(inicio=3),
                 "sin descriptor": dict(falla={"OpenPipeWireRemote": RuntimeError("falla")})}
        for nombre, k in casos.items():
            with self.subTest(nombre):
                p = self.puertas(portal=PortalF(**k))
                r = self.tomar()
                self.assertEqual(r["motivo"], "fallo", r)
                self.assertFalse(r["ok"])
                if nombre.endswith("sin respuesta"):
                    self.assertGreaterEqual(p.t, C.TOPE_PETICION)
                    self.assertLess(p.t, C.TOPE_PETICION + 0.2)
                self.assertEqual(p.portal.cerradas_peticion, [])     # (nunca se cierra una petición)
                self.assertEqual(p.video.pedidos, [])
                self.assertNadaVivo(p)

    def test_c14b_crear_la_sesion_se_reintenta_si_el_servicio_falla_en_seguida(self):
        # MEDIDO: tras un corte, el servicio del cuadro vuelve a arrancar y el primer CreateSession contesta 2
        p = self.puertas(portal=PortalF(crear=[2, 0]))
        r = self.tomar()
        self.assertTrue(r["ok"], r)
        self.assertEqual([m for (_, m, _a) in p.portal.llamadas].count("CreateSession"), 2)
        self.assertGreaterEqual(p.t, C.CREAR_ESPERA)
        C.cerrar_todas()
        # … y también si la llamada da error; a la tercera sin suerte, «fallo» y nada vivo
        p = self.puertas(portal=PortalF(crear=[2, 2, 2]))
        r = self.tomar()
        self.assertEqual((r["ok"], r["motivo"]), (False, "fallo"))
        self.assertEqual([m for (_, m, _a) in p.portal.llamadas].count("CreateSession"), C.CREAR_INTENTOS)
        self.assertEqual(p.portal.cuadros, 0)
        self.assertNadaVivo(p)
        # … y si pulsan Parar entre un intento y el siguiente, no se insiste
        p = self.puertas(portal=PortalF(crear=[2, 0]))
        veces = []

        def parar():
            veces.append(1)
            return [m for (_, m, _a) in p.portal.llamadas].count("CreateSession") >= 1 and p.portal._cola == []
        r = self.tomar(parar=parar)
        self.assertEqual((r["ok"], r["motivo"]), (False, "parado"))
        self.assertEqual([m for (_, m, _a) in p.portal.llamadas].count("CreateSession"), 1)
        self.assertNadaVivo(p)

    def test_c15_el_fotograma(self):
        negro = (100, 100, bytes(100 * 100 * 4))
        video = VideoF(fotogramas=[None, (800, 600, b"x" * 10), negro, fotograma_falso(), fotograma_falso()])
        p = self.puertas(video=video)
        r = self.tomar()
        self.assertEqual(r, {"ok": False, "motivo": "sin_imagen", "cuadro": True})
        self.assertTrue(C.abierta("k"))                      # (la sesión SIGUE)
        for _ in range(2):
            self.assertEqual(self.tomar(), {"ok": False, "motivo": "imagen_mala", "cuadro": False})
            self.assertTrue(C.abierta("k"))
        with mock.patch.object(C, "MAX_PIXELES", 100 * 100):
            self.assertEqual(self.tomar(), {"ok": False, "motivo": "imagen_mala", "cuadro": False})
        self.assertTrue(C.abierta("k"))
        self.assertTrue(self.tomar()["ok"])
        self.assertEqual(p.portal.cuadros, 1)
        video.falla = {"fotograma"}
        self.assertEqual(self.tomar(), {"ok": False, "motivo": "fallo", "cuadro": False})
        self.assertNadaVivo(p)

    def test_c19_otra_toma_a_la_vez_es_ocupado(self):
        ev = threading.Event()
        p = self.puertas(video=VideoF(espera=ev))
        caja = {}
        h = threading.Thread(target=lambda: caja.update(r=self.tomar()))
        h.start()
        try:
            fin = time.monotonic() + 10
            while not p.video.pedidos and time.monotonic() < fin:
                time.sleep(0.01)
            avisos = []
            t0 = time.monotonic()
            r = self.tomar("otra", avisar=lambda: avisos.append(1))
            self.assertLess(time.monotonic() - t0, 1.0)
            self.assertEqual(r, {"ok": False, "motivo": "ocupado", "cuadro": False})
            self.assertEqual(avisos, [])
        finally:
            ev.set()
            h.join(10)
        self.assertTrue(caja["r"]["ok"])
        self.assertTrue(C.abierta("k"))
        self.assertEqual(p.portal.cuadros, 1)


# ================================================================ C-16, C-17: el recorte y el lector

class Imagen(Base):
    def test_c16_recortar(self):
        img = C.recortar(*fotograma_falso())
        self.assertEqual(img.size, (300, 200))
        self.assertEqual(img.mode, "RGB")
        self.assertNotIn((0, 0, 0), {c for _, c in img.getcolors(10 ** 6)})
        img.close()
        img = C.recortar(*fotograma_falso(ventana=(800, 600), sombra=0))
        self.assertEqual(img.size, (800, 600))
        img.close()
        self.assertIsNone(C.recortar(*fotograma_falso(ventana=(19, 200))))
        self.assertIsNone(C.recortar(*fotograma_falso(ventana=(300, 10))))
        self.assertIsNone(C.recortar(800, 600, fotograma_falso()[2][:-4]))
        self.assertIsNone(C.recortar(100, 100, bytes(100 * 100 * 4)))
        self.assertIsNone(C.recortar(10, 10, bytes(400)))
        self.assertIsNone(C.recortar("800", 600, fotograma_falso()[2]))
        self.assertIsNone(C.recortar(800, 600, None))
        with mock.patch.object(C, "MAX_PIXELES", 800 * 600 - 1):
            self.assertIsNone(C.recortar(*fotograma_falso()))

    def test_c17_textos_del_lector_y_png_en_memoria(self):
        from PIL import Image
        bueno = {"text": "Hola", "x": 1, "y": 2, "w": 30, "h": 10}
        textos = [bueno, {"text": 5, "x": 1, "y": 2, "w": 3, "h": 4}, {"text": "a", "x": "1", "y": 2, "w": 3, "h": 4},
                  {"text": "b", "x": 1, "y": 2, "w": 3}, {"text": "c", "x": 1, "y": 2, "w": True, "h": 4},
                  {"text": "Adiós", "x": 0, "y": 0, "w": 1, "h": 1, "otra": 9}]
        p = self.puertas(textos=textos)
        r = self.tomar()
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["textos"], [bueno, {"text": "Adiós", "x": 0, "y": 0, "w": 1, "h": 1}])
        with Image.open(io.BytesIO(r["png"])) as img:
            self.assertEqual(img.size, (r["ancho"], r["alto"]))
        self.assertEqual(p.leidos, [len(r["png"])])
        self.assertIsInstance(r["segundos"], float)
        self.assertEqual(set(r), {"ok", "png", "ancho", "alto", "textos", "cuadro", "segundos"})

    def test_c17_sin_lector_no_hay_png(self):
        for k in ({"lector_falla": True}, {"lector_tarda": True}):
            with self.subTest(**k), mock.patch.object(C, "TOPE_LECTOR", 0.2):
                p = self.puertas(**k)
                r = self.tomar()
                self.assertEqual(r, {"ok": False, "motivo": "sin_lector", "cuadro": True})
                self.assertTrue(C.abierta("k"))              # (la sesión sigue)
                self.assertEqual(len(p.leidos), 1)
                C.cerrar_todas()


# ================================================================ C-20: ¿se puede mirar aquí?

TEXTOS_C20 = {
    "sin_wayland": ("Esto solo sirve en escritorios Wayland.", "Això només serveix en escriptoris Wayland.",
                    "This only works on Wayland desktops."),
    "sin_piezas": ("En este ordenador falta una pieza del sistema para ver ventanas (PipeWire o GStreamer): no puedo "
                   "mirarlas.", "En aquest ordinador falta una peça del sistema per veure finestres (PipeWire o "
                   "GStreamer): no les puc mirar.", "This computer is missing a system part to see windows (PipeWire "
                   "or GStreamer): I can't look at them."),
    "sin_portal": ("Tu escritorio no deja compartir ventanas con los programas: no puedo mirarlas.",
                   "El teu escriptori no deixa compartir finestres amb els programes: no les puc mirar.",
                   "Your desktop doesn't let programs share windows: I can't look at them."),
    "sin_ventanas": ("Tu escritorio solo deja compartir la pantalla entera, y yo solo miro una ventana: no puedo "
                     "mirarla.", "El teu escriptori només deixa compartir la pantalla sencera, i jo només miro una "
                     "finestra: no la puc mirar.", "Your desktop only lets you share the whole screen, and I only look "
                     "at one window: I can't look at it."),
}


class Disponible(Base):
    def test_c20_los_cuatro_motivos_y_la_cache(self):
        p = self.puertas()
        self.sistema.entorno_["XDG_SESSION_TYPE"] = "x11"
        self.assertEqual(C.disponible("es"), {"hay": False, "motivo": "sin_wayland", "texto": TEXTOS_C20["sin_wayland"][0]})
        self.assertEqual((p.buses, p.video.hilos), (0, set()))
        self.sistema.entorno_["XDG_SESSION_TYPE"] = "wayland"
        B._CACHE_CAPS.update(t=None, v=None)
        p.video.hay_ = False
        self.assertEqual(C.disponible("es", refrescar=True)["motivo"], "sin_piezas")
        p.video.hay_ = True
        p.portal.props_falla = True
        self.assertEqual(C.disponible("es", refrescar=True)["motivo"], "sin_portal")
        p.portal.props_falla = False
        p.portal.tipos = 1
        self.assertEqual(C.disponible("es", refrescar=True)["motivo"], "sin_ventanas")
        p.portal.tipos = 7
        self.assertEqual(C.disponible("es", refrescar=True), {"hay": True, "motivo": None, "texto": ""})
        buses = p.buses
        p.portal.tipos = 1
        self.assertTrue(C.disponible("ca")["hay"])           # (la caché: no se vuelve a mirar)
        self.assertEqual(p.buses, buses)
        self.assertEqual(C.disponible("ca", refrescar=True)["motivo"], "sin_ventanas")
        self.assertEqual(p.buses, buses + 1)
        for motivo, frases in TEXTOS_C20.items():
            for idioma, frase in zip(("es", "ca", "en"), frases):
                self.assertEqual(C.texto(motivo, idioma), frase)
        self.assertEqual(C.texto("sin_portal", "fr"), TEXTOS_C20["sin_portal"][0])
        self.assertEqual(C.disponible("en")["texto"], TEXTOS_C20["sin_ventanas"][2])

    def test_c20_algo_raro_es_sin_portal_y_no_lanza(self):
        p = self.puertas(video=VideoF(falla="hay"))
        self.assertEqual(C.disponible("es", refrescar=True)["motivo"], "sin_portal")
        p.video.falla = set()
        p.portal.falla = {"propiedad": RuntimeError("x")}
        self.assertEqual(C.disponible("es", refrescar=True)["motivo"], "sin_portal")


# ================================================================ C-21: cada puerta que falla

class Puertas(Base):
    def test_c21_cada_metodo_que_lanza_da_un_no_sin_lanzar(self):
        for metodo in ("nombre_unico", "suscribir", "llamar", "llamar_fd", "girar", "CreateSession", "SelectSources",
                       "Start", "OpenPipeWireRemote"):
            with self.subTest(metodo=metodo):
                p = self.puertas(portal=PortalF(falla={metodo: RuntimeError("falla de mentira")}))
                r = self.tomar()
                self.assertFalse(r["ok"], r)
                self.assertIn(r["motivo"], C.MOTIVOS)
                self.assertNotIn("png", r)
                self.assertNadaVivo(p)
        for metodo in ("hay", "fotograma"):
            with self.subTest(video=metodo):
                p = self.puertas(video=VideoF(falla=metodo))
                if metodo == "fotograma":
                    r = self.tomar()
                    self.assertEqual(r, {"ok": False, "motivo": "fallo", "cuadro": True})
                else:
                    self.assertEqual(C.disponible("es", refrescar=True)["motivo"], "sin_portal")
                self.assertNadaVivo(p)

    def test_c21_lo_que_falla_al_cerrar_no_deja_la_sesion_a_medias(self):
        for metodo in ("desuscribir", "cerrar"):
            with self.subTest(metodo=metodo):
                p = self.puertas()
                self.assertTrue(self.tomar()["ok"])
                p.portal.falla = {metodo: RuntimeError("falla de mentira")}
                self.assertEqual(C.cerrar_todas(), 1)
                self.assertFalse(C.abierta("k"))
                self.assertEqual(p.portal.vivas(), 0)
                self.assertEqual(p.fds_abiertos(), set())
                p.portal.falla = {}
        # Session.Close que falla: el descriptor se cierra igual y la sesión sale de la tabla (en el sistema de verdad
        # la cierra él al cortarse la conexión PROPIA de esa sesión, bus.cerrar(): ver test_r_bus_propio_y_se_corta;
        # el portal de mentira no imita eso, así que aquí se hace a mano)
        p = self.puertas()
        self.assertTrue(self.tomar()["ok"])
        p.portal.falla = {"Close": RuntimeError("falla de mentira")}
        self.assertEqual(C.cerrar_todas(), 1)
        self.assertFalse(C.abierta("k"))
        self.assertEqual(p.fds_abiertos(), set())
        self.assertEqual(p.portal.vivas(), 1)
        p.portal.falla = {}
        p.portal.cerrar_desde_sistema()

    def test_c21_el_cerrojo_de_pruebas_pasa_tal_cual(self):
        p = self.puertas(portal=PortalF(falla={"Start": B.PruebaTocaOrdenador("puerta de mentira")}))
        with self.assertRaises(B.PruebaTocaOrdenador):
            self.tomar()
        self.assertNadaVivo(p)
        p = self.puertas()

        def leer(png):
            raise B.PruebaTocaOrdenador("lector de mentira")
        p.leer = leer
        with self.assertRaises(B.PruebaTocaOrdenador):
            self.tomar()
        C.cerrar_todas()
        p.portal.falla = {}
        p2 = self.puertas(video=VideoF(fotogramas=lambda fd, nodo: (_ for _ in ()).throw(B.PruebaTocaOrdenador("v"))))
        with self.assertRaises(B.PruebaTocaOrdenador):
            self.tomar()
        self.assertNadaVivo(p2)

    def test_una_clave_que_no_vale_no_rompe_nada(self):
        p = self.puertas()
        self.assertEqual(C.tomar(["no", "hashable"], parar=nada)["motivo"], "fallo")
        self.assertFalse(C.abierta(["x"]))
        self.assertFalse(C.cerrar(["x"]))
        self.assertEqual(p.buses, 0)


# ================================================================ lo que encontraron los revisores (remate)

class Revisores(Base):
    """Cada prueba, un hallazgo de las revisiones de privacidad y de «realidad» (lo que con los dobles pasaba y en un
    escritorio de verdad fallaría)."""

    def test_r_lector_de_verdad_da_decimales(self):
        """El lector de verdad (ocr.read) da x, y, w, h con decimales y un "score": antes se tiraban TODOS los textos
        (y con ellos la comprobación de lo que se ve y la de «es la ventana pedida»)."""
        self.assertEqual(C._limpios([{"text": "Guardar", "x": 20.4, "y": 39.6, "w": 60.0, "h": 15.5, "score": 0.97}]),
                         [{"text": "Guardar", "x": 20, "y": 40, "w": 60, "h": 16}])

        class NumeroRaro:                          # (como un número de numpy: no es int ni float, pero se convierte)
            def __float__(self):
                return 7.2
        self.assertEqual(C._limpios([{"text": "a", "x": NumeroRaro(), "y": 1, "w": 2, "h": 3}])[0]["x"], 7)
        for malo in (True, "1", None, float("nan"), float("inf"), b"1"):
            self.assertEqual(C._limpios([{"text": "a", "x": malo, "y": 1, "w": 2, "h": 3}]), [], malo)
        # y de punta a punta, con el lector de mentira que da la forma del de verdad (el de PuertasCapturaF)
        p = self.puertas(textos=[{"text": "Hola", "x": 3, "y": 4, "w": 30, "h": 10}])
        self.assertEqual(p.leer(b"png")[0]["x"], 3.25)
        r = self.tomar()
        self.assertEqual(r["textos"], [{"text": "Hola", "x": 3, "y": 4, "w": 30, "h": 10}])

    def test_r_parar_antes_de_start_no_saca_el_cuadro(self):
        """Parar pulsado entre la respuesta de SelectSources y la llamada a Start: antes, Start salía igual (el cuadro
        en pantalla) y luego se cerraba."""
        p = self.puertas()
        estado = {"parar": False}
        girar = p.portal.girar

        def girar_y_parar():
            hubo = girar()
            if hubo and ("llamar", "SelectSources") in p.portal.orden:
                estado["parar"] = True              # (justo al llegar la respuesta de SelectSources)
            return hubo
        p.portal.girar = girar_y_parar
        r = self.tomar(parar=lambda: estado["parar"])
        self.assertEqual(r, {"ok": False, "motivo": "parado", "cuadro": False})
        self.assertEqual(p.portal.cuadros, 0)
        self.assertNotIn("Start", [m for (_, m) in self.metodos(p)])
        self.assertNadaVivo(p)

    def test_r_no_y_cerrada_a_la_vez_sigue_siendo_no(self):
        """Cancelar en el cuadro y `Closed` llegan en la misma vuelta: es un «No» (que pc_ventanas recuerda), no un
        «cerrada». Y un «Sí» con la sesión ya cerrada por el sistema es «cerrada» (sin pedir el descriptor)."""
        portal = PortalF(inicio=1)
        portal.al_inicio = lambda: portal.cerrar_desde_sistema()
        p = self.puertas(portal=portal)
        self.assertEqual(self.tomar(), {"ok": False, "motivo": "dijo_no", "cuadro": True})
        self.assertNadaVivo(p)
        portal = PortalF(inicio=0)
        portal.al_inicio = lambda: portal.cerrar_desde_sistema()
        p = self.puertas(portal=portal)
        self.assertEqual(self.tomar(), {"ok": False, "motivo": "cerrada", "cuadro": True})
        self.assertEqual(p.portal.fds_dados, [])
        self.assertNadaVivo(p)

    def test_r_cerrar_todas_no_congela_si_el_hilo_esta_atascado(self):
        """El hilo dentro de GStreamer (que no mira Parar): cerrar_todas() vuelve enseguida, el cierre queda apuntado,
        y la toma en marcha acaba como «parado» (la imagen que llega tarde se tira)."""
        def atascado(fd, nodo):
            time.sleep(1.5)
            return fotograma_falso()
        p = self.puertas(video=VideoF(fotogramas=atascado))
        caja = {}
        h = threading.Thread(target=lambda: caja.update(r=self.tomar()))
        h.start()
        try:
            fin = time.monotonic() + 10
            while not p.video.pedidos and time.monotonic() < fin:
                time.sleep(0.01)
            t0 = time.monotonic()
            self.assertEqual(C.cerrar_todas(), 1)
            self.assertLess(time.monotonic() - t0, 1.0)
        finally:
            h.join(10)
        self.assertEqual(caja["r"], {"ok": False, "motivo": "parado", "cuadro": True})
        fin = time.monotonic() + 5
        while (C._SESIONES or p.portal.vivas()) and time.monotonic() < fin:
            time.sleep(0.02)
        self.assertNadaVivo(p)

    def test_r_los_lectores_no_se_amontonan(self):
        """Un lector que no contesta a tiempo: la siguiente mirada no lanza otro encima (cada uno retiene su imagen)."""
        with mock.patch.object(C, "TOPE_LECTOR", 0.2):
            p = self.puertas(lector_tarda=True)
            vivos = []
            for _ in range(3):
                self.assertEqual(self.tomar()["motivo"], "sin_lector")
                vivos.append(sum(1 for h in threading.enumerate() if h.name == "pc-captura-lector" and h.is_alive()))
            self.assertLessEqual(max(vivos), 1, vivos)
            self.assertLessEqual(len(p.leidos), 2)
            fin = time.monotonic() + 5
            while any(h.name == "pc-captura-lector" for h in threading.enumerate()) and time.monotonic() < fin:
                time.sleep(0.05)

    def test_r_dos_miradas_sin_imagen_cierran_la_sesion(self):
        """El nodo de una ventana cerrada no manda nada: tras dos miradas seguidas sin fotograma, la sesión se cierra y
        la siguiente vuelve a sacar el cuadro (antes se repetía «sin imagen» hasta los 180 s). Una buena en medio
        pone la cuenta a cero."""
        p = self.puertas(video=VideoF(fotogramas=[None, fotograma_falso(), None, None, fotograma_falso()]))
        self.assertEqual(self.tomar()["motivo"], "sin_imagen")
        self.assertTrue(self.tomar()["ok"])
        self.assertEqual(self.tomar()["motivo"], "sin_imagen")
        self.assertTrue(C.abierta("k"))
        self.assertEqual(self.tomar(), {"ok": False, "motivo": "sin_imagen", "cuadro": False})
        self.assertNadaVivo(p)
        r = self.tomar()
        self.assertTrue(r["ok"] and r["cuadro"], r)
        self.assertEqual(p.portal.cuadros, 2)

    def test_r_cuadro_sin_aviso_si_la_sesion_cae_justo_antes(self):
        """La sesión parecía viva al mirarla y el sistema la cierra antes de que el hilo empiece: sale el cuadro, y
        el aviso «elige X» también (antes salía sin él)."""
        with mock.patch.object(C, "_VUELTA", 60.0):
            p = self.puertas()
            self.assertTrue(self.tomar()["ok"])
            p.portal.cerrar_desde_sistema()
            avisos = []
            with mock.patch.object(C, "_vigente_en_hilo", lambda clave: True):
                r = self.tomar(avisar=lambda: avisos.append(threading.current_thread().name))
            self.assertTrue(r["ok"] and r["cuadro"], r)
            self.assertEqual(len(avisos), 1)
            self.assertEqual(p.portal.cuadros, 2)

    def test_r_cabe_un_4k_escalado(self):
        """Un 4K al 125 % da un vídeo de 6144×3456 (monitor lógico × 2): antes, «imagen mala» para cualquier ventana."""
        self.assertGreaterEqual(C.MAX_PIXELES, 6144 * 3456)
        self.assertLessEqual(C.MAX_PIXELES, 7680 * 4320)

    def test_r_bus_propio_y_se_corta(self):
        """La puerta del bus usa una conexión PROPIA (no la compartida del programa) y la corta al cerrar: el portal
        cierra entonces las sesiones de ese cliente (H-18), aunque Session.Close haya fallado. Con módulos gi de
        mentira: nada del bus de verdad."""
        import types
        reg = []

        class Contexto:
            def push_thread_default(self):
                reg.append("empuja")

            def pop_thread_default(self):
                reg.append("saca")

        class Conexion:
            def close_sync(self, cancelable):
                reg.append("corta")

        gio = types.SimpleNamespace(
            BusType=types.SimpleNamespace(SESSION="sesion"),
            DBusConnectionFlags=types.SimpleNamespace(AUTHENTICATION_CLIENT=1, MESSAGE_BUS_CONNECTION=8),
            dbus_address_get_for_bus_sync=lambda tipo, c: reg.append(("direccion", tipo)) or "unix:path=/falsa",
            DBusConnection=types.SimpleNamespace(
                new_for_address_sync=lambda d, f, o, c: reg.append(("propia", d, f)) or Conexion()),
            bus_get_sync=lambda *a: reg.append("compartida") or Conexion())
        glib = types.SimpleNamespace(MainContext=types.SimpleNamespace(new=Contexto))
        gi = types.ModuleType("gi")
        repo = types.ModuleType("gi.repository")
        repo.Gio, repo.GLib = gio, glib
        gi.repository = repo
        with mock.patch.dict(sys.modules, {"gi": gi, "gi.repository": repo}):
            bus = C._BusReal()
            bus.cerrar()
            bus.cerrar()                            # (dos veces: nada más)
        self.assertEqual(reg, ["empuja", ("direccion", "sesion"), ("propia", "unix:path=/falsa", 9), "corta", "saca"])


# ================================================================ los dobles de alto nivel (los de pc_ventanas)

class DoblesAltos(Base):
    def test_toma_falsa(self):
        from PIL import Image
        t = self.toma_falsa(textos=[{"text": "Guardar", "x": 5, "y": 5, "w": 40, "h": 12}],
                            resultados=["bien", "ocupado", "sin_imagen", "dijo_no"])
        avisos = []
        r = C.tomar("a", parar=nada, avisar=lambda: avisos.append("a"))
        self.assertTrue(r["ok"] and r["cuadro"])
        with Image.open(io.BytesIO(r["png"])) as img:
            self.assertEqual(img.size, (400, 300))
            self.assertEqual(img.getpixel((399, 299)), (235, 235, 235))
            self.assertEqual(img.getpixel((0, 0)), (30, 30, 60))
        self.assertEqual(r["textos"][0]["text"], "Guardar")
        self.assertEqual(C.tomar("a", parar=nada)["motivo"], "ocupado")
        self.assertEqual(C.tomar("a", parar=nada), {"ok": False, "motivo": "sin_imagen", "cuadro": False})
        self.assertTrue(C.abierta("a"))
        self.assertEqual(C.tomar("a", parar=nada), {"ok": False, "motivo": "dijo_no", "cuadro": False})
        self.assertFalse(C.abierta("a"))
        self.assertTrue(C.tomar("b", parar=nada, avisar=lambda: avisos.append("b"))["ok"])
        self.assertTrue(C.tomar("c", parar=nada)["ok"])
        self.assertEqual((t.cuadros, t.avisos, avisos), (3, ["a", "b"], ["a", "b"]))
        self.assertEqual(t.cerradas, ["a", "b"])
        self.assertEqual(C.cerrar_todas(), 1)
        self.assertEqual(C.tomar("c", parar=lambda: True)["motivo"], "parado")
        self.assertEqual((t.todas, t.llamadas), (1, ["a", "a", "a", "a", "b", "c", "c"]))
        t2 = self.toma_falsa(hay=False, motivo_no="sin_piezas")
        self.assertEqual(C.disponible("ca"), {"hay": False, "motivo": "sin_piezas", "texto": C.TEXTOS["sin_piezas"][1]})
        self.assertEqual(t2.disponibles, 1)

    def test_captura_falsa_avisa_si_queda_algo_vivo(self):
        p = self.puertas()
        p.portal._sesiones["/sesion/olvidada"] = True
        with self.assertRaises(self.failureException):
            self._comprobar_captura(p)
        p.portal._sesiones["/sesion/olvidada"] = False
        p.portal.fds_dados.append(1999)
        with self.assertRaises(self.failureException):
            self._comprobar_captura(p)
        p.fds_cerrados.append(1999)
        self._comprobar_captura(p)

    def test_fotograma_falso(self):
        ancho, alto, datos = fotograma_falso()
        self.assertEqual((ancho, alto, len(datos)), (800, 600, 800 * 600 * 4))
        self.assertEqual(datos[:3], b"\x00\x00\x00")


if __name__ == "__main__":
    unittest.main()
