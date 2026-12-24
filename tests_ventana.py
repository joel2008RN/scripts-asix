"""Pruebas de la ventana propia (ventana.py), del lanzador (abrir.sh), del instalador (paso 5) y del icono.

Nada abre una ventana de verdad: `gi` es de mentira (unittest.mock en sys.modules), Chrome y xdg-open son programas falsos
o funciones que apuntan lo que les piden, y el servidor es uno de mentira en 127.0.0.1.
"""
import testkit  # noqa: F401  (antes que nada del programa: datos y claves a una carpeta temporal)

import ast
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import ventana

RAIZ = Path(__file__).resolve().parent
# las de verdad, antes de taparlas: sus pruebas las llaman con dobles
CARGAR_GTK, AVISO_PROGRAMA, TRAER_DELANTE = ventana.cargar_gtk, ventana._aviso_programa, ventana.traer_delante
AVISOS = []          # lo que habría salido en pantalla con zenity / notify-send durante las pruebas


def setUpModule():
    """Ningún aviso de verdad en el escritorio mientras se pasan las pruebas (aunque haya pantalla): sin GTK suelto, sin
    zenity ni notify-send y sin poner delante ninguna ventana. Las pruebas de esas piezas usan las de verdad con dobles."""
    for nombre, falso in (("cargar_gtk", lambda: None),
                          ("_aviso_programa", lambda texto, segundos=None, **_: AVISOS.append((texto, segundos)) or True),
                          ("traer_delante", lambda **_: False)):
        parche = mock.patch.object(ventana, nombre, falso)
        parche.start()
        unittest.addModuleCleanup(parche.stop)


def puerto_libre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def gi_de_mentira(versiones=("3.0", "4.1")):
    """Un paquete `gi` falso: require_version acepta solo las versiones dadas; gi.repository trae Gtk, WebKit2, GLib, Gdk."""
    gi = mock.MagicMock(name="gi")

    def require_version(nombre, version):
        if version not in versiones:
            raise ValueError(f"{nombre} {version} no está")
    gi.require_version.side_effect = require_version
    return {"gi": gi, "gi.repository": gi.repository}


class ServidorFalso:
    """Un servidor HTTP de mentira que se hace pasar por el de Scripts ASIX y apunta cada petición."""

    def __init__(self, ocupado=None, token="tok-de-prueba", viejo=False, apagable=False, run=None, asistente=None,
                 conversaciones=None, ia_local=None):
        self.peticiones = []
        self.ocupado = ocupado if ocupado is not None else {"ocupado": False, "que": ""}
        self.run = run if run is not None else {"status": "idle"}          # lo que contesta /api/run
        # /api/asistente/estado → {"ocupado": asistente} (lo de agente.ocupado()); None: esa ruta no existe (404)
        self.asistente = asistente
        self.conversaciones = conversaciones or {}     # /api/asistente/conversacion?id=X → {"conv": conversaciones[X]}
        self.ia_local = ia_local                       # /api/asistente/ia_local → su estado (None: esa ruta no existe, 404)
        falso = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def _responder(self, codigo, cuerpo, tipo="application/json"):
                datos = cuerpo.encode("utf-8")
                self.send_response(codigo)
                self.send_header("Content-Type", tipo)
                self.send_header("Content-Length", str(len(datos)))
                self.end_headers()
                self.wfile.write(datos)

            def _apuntar(self, metodo):
                n = int(self.headers.get("Content-Length") or 0)
                cuerpo = self.rfile.read(n).decode("utf-8") if n else ""
                falso.peticiones.append({"metodo": metodo, "ruta": self.path, "cabeceras": dict(self.headers),
                                         "cuerpo": cuerpo})

            def do_GET(self):
                self._apuntar("GET")
                if self.path == "/":
                    return self._responder(200, f'<html><head><meta name="token" content="{token}"></head></html>',
                                           "text/html; charset=utf-8")
                if self.headers.get("X-Token") != token:
                    return self._responder(403, '{"error":"no permitido"}')
                if self.path == "/api/ocupado" and not viejo:
                    return self._responder(200, json.dumps(falso.ocupado))
                if self.path == "/api/run":
                    return self._responder(200, json.dumps(falso.run))
                if self.path == "/api/asistente/ia_local" and falso.ia_local is not None:
                    return self._responder(200, json.dumps(falso.ia_local))
                if self.path == "/api/asistente/estado" and falso.asistente is not None:
                    return self._responder(200, json.dumps({"hay_motor": True, "ocupado": falso.asistente}))
                if self.path.startswith("/api/asistente/conversacion?id="):
                    cid = self.path.split("=", 1)[1]
                    if cid in falso.conversaciones:
                        return self._responder(200, json.dumps({"conv": falso.conversaciones[cid], "seq": 1,
                                                                "ocupada": True, "parcial": None}))
                self._responder(404, '{"error":"no existe"}')

            def do_POST(self):
                self._apuntar("POST")
                if self.headers.get("X-Token") != token:
                    return self._responder(403, '{"error":"no permitido"}')
                if viejo:                                   # la versión 2 no tenía /api/apagar
                    return self._responder(404, '{"error":"no existe"}')
                self._responder(200, '{"ok":true}')
                if self.path == "/api/apagar" and apagable:
                    threading.Thread(target=falso.cerrar).start()

        self.puerto = puerto_libre()
        self.srv = ThreadingHTTPServer(("127.0.0.1", self.puerto), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def cerrar(self):
        if self.srv is None:
            return
        srv, self.srv = self.srv, None
        srv.shutdown()
        srv.server_close()

    def rutas(self, metodo=None):
        return [p["ruta"] for p in self.peticiones if metodo is None or p["metodo"] == metodo]


# una tarea del Asistente como la ven las rutas de verdad (NUEVO-D2-r1-2: la ventana mira si espera «Empezar»)
CONV, TAREA = "a1b2c3d4e5f6", "3c4d5e6f7a8b"
TAREA_VIVA = {"conv": CONV, "tarea": TAREA, "practica": False}         # lo que da agente.ocupado() con la tarea en marcha


def cuenta(modo="clic", estado="contando", tarea=TAREA):
    """El evento de la cuenta atrás tal como lo emite herramientas.cuenta_atras (CONTRATOS §V)."""
    return {"seq": 7, "conv": CONV, "t": "2026-12-24T10:31:02", "tipo": "cuenta", "id": f"cuenta-{tarea}", "tarea": tarea,
            "segundos": 0 if modo == "clic" else 5, "modo": modo, "solo_lectura": False, "pc": False,
            "por_que_clic": "ajuste" if modo == "clic" else "", "estado": estado}


def conversacion(*eventos):
    """Una conversación como la guarda conversaciones.py: los eventos que se guardan van en «mensajes»."""
    return {"id": CONV, "titulo": "Haz la práctica", "actualizada": "2026-12-24T10:31:02",
            "mensajes": [{"tipo": "alumno", "id": "m-0a1b2c3d4e5f", "texto": "Haz la práctica", "modo": "hacer"},
                         {"tipo": "plan", "id": f"plan-{TAREA}", "tarea": TAREA, "objetivo": "x", "pasos": []}, *eventos]}


# un server.py de mentira para cuando ventana.py lo lanza él mismo (FALSO_MODO: bien · terco · sale)
SERVER_FALSO = r'''
import os, sys, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
PUERTO = int(os.environ["SCRIPTS_ASIX_PORT"])
MODO = os.environ.get("FALSO_MODO", "bien")
if MODO == "sale":
    sys.exit(3)
if MODO == "roto":
    print("arrancando...")
    import pieza_que_falta_de_verdad
if MODO == "mudo":
    import time
    time.sleep(60)
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass
    def _ok(self, cuerpo):
        self.send_response(200)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)
    def do_GET(self):
        self._ok(b'<meta name="token" content="tok-lanzado">')
    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self._ok(b'{"ok":true}')
        if self.path == "/api/apagar" and MODO == "bien":
            threading.Thread(target=srv.shutdown).start()
srv = HTTPServer(("127.0.0.1", PUERTO), H)
srv.serve_forever()
'''


class Rutas(unittest.TestCase):
    def test_datos_y_puerto_se_leen_en_cada_uso(self):
        self.assertTrue(testkit.inside(ventana.datos()), "las pruebas no deben tocar los datos del alumno")
        with mock.patch.dict(os.environ, {"SCRIPTS_ASIX_DATA": "/tmp/otra", "SCRIPTS_ASIX_PORT": "9001"}):
            self.assertEqual(ventana.datos(), Path("/tmp/otra"))
            self.assertEqual(ventana.puerto(), 9001)
            self.assertEqual(ventana.direccion(), "http://127.0.0.1:9001/")
        with mock.patch.dict(os.environ, {"SCRIPTS_ASIX_PORT": "nada"}):
            self.assertEqual(ventana.puerto(), 8765)

    def test_solo_biblioteca_estandar_y_gi_y_nunca_server(self):
        arbol = ast.parse((RAIZ / "ventana.py").read_text(encoding="utf-8"))
        modulos = set()
        for nodo in ast.walk(arbol):
            if isinstance(nodo, ast.Import):
                modulos |= {a.name.split(".")[0] for a in nodo.names}
            elif isinstance(nodo, ast.ImportFrom):
                modulos.add((nodo.module or "").split(".")[0])
        ajenos = {m for m in modulos if m not in sys.stdlib_module_names and m != "gi"}
        self.assertEqual(ajenos, set(), "ventana.py corre con el Python del sistema: solo biblioteca estándar y gi")
        self.assertNotIn("server", modulos)


class UnaSolaCopia(unittest.TestCase):
    def test_el_cerrojo_deja_abrir_una_sola_copia(self):
        primero = ventana.cerrojo()
        self.assertIsNotNone(primero)
        try:
            self.assertTrue((ventana.datos() / "ventana.lock").exists())
            self.assertIsNone(ventana.cerrojo(), "una segunda copia no debe abrirse")
        finally:
            primero.close()
        tercero = ventana.cerrojo()
        self.assertIsNotNone(tercero, "al cerrarse la primera, se puede volver a abrir")
        tercero.close()

    def test_con_otra_copia_abierta_lo_dice_y_no_arranca_el_servidor(self):
        cogido = ventana.cerrojo()
        try:
            with mock.patch.object(ventana, "elegir", return_value=("navegador", None)), \
                 mock.patch.object(ventana, "Servidor") as servidor, \
                 mock.patch.object(ventana, "traer_delante") as delante, \
                 mock.patch.object(ventana, "hay_pantalla", return_value=True), \
                 mock.patch("sys.stderr", new_callable=io.StringIO) as err:
                del AVISOS[:]
                self.assertEqual(ventana.main([]), 0)
            servidor.assert_not_called()
            delante.assert_called_once()                       # R10: intenta poner delante la que ya está
            self.assertIn("Scripts ASIX ya está abierto.", err.getvalue())
            # APP-3 + R10: sin WebKit el aviso también se ve (aquí, por el doble de zenity) y se cierra solo a los 4 s
            self.assertEqual(AVISOS, [("Scripts ASIX ya está abierto.", 4)])
        finally:
            cogido.close()


class Eleccion(unittest.TestCase):
    def setUp(self):
        self.entorno = mock.patch.dict(os.environ, {"DISPLAY": ":99"})
        self.entorno.start()
        os.environ.pop("SCRIPTS_ASIX_VENTANA", None)

    def tearDown(self):
        self.entorno.stop()

    def test_a_b_c_por_orden(self):
        mods = ("Gtk", "WebKit2", "GLib", "Gdk")
        self.assertEqual(ventana.elegir(lambda: mods, lambda: "/usr/bin/google-chrome"), ("webkit", mods))
        self.assertEqual(ventana.elegir(lambda: None, lambda: "/usr/bin/google-chrome"), ("chrome", "/usr/bin/google-chrome"))
        self.assertEqual(ventana.elegir(lambda: None, lambda: None), ("navegador", None))

    def test_se_puede_obligar_a_una_manera_para_probar_a_mano(self):
        mods = ("Gtk", "WebKit2", "GLib", "Gdk")
        with mock.patch.dict(os.environ, {"SCRIPTS_ASIX_VENTANA": "chrome"}):
            self.assertEqual(ventana.elegir(lambda: mods, lambda: "/opt/chrome"), ("chrome", "/opt/chrome"))
            self.assertEqual(ventana.elegir(lambda: mods, lambda: None), ("navegador", None))   # nunca sin ventana
        with mock.patch.dict(os.environ, {"SCRIPTS_ASIX_VENTANA": "navegador"}):
            self.assertEqual(ventana.elegir(lambda: mods, lambda: "/opt/chrome"), ("navegador", None))

    def test_webkit_con_gi_de_mentira(self):
        falso = gi_de_mentira()
        with mock.patch.dict(sys.modules, falso):
            mods = ventana.cargar_webkit()
        self.assertIsNotNone(mods)
        self.assertEqual(len(mods), 4)
        falso["gi.repository"].GLib.set_prgname.assert_called_with("scripts-asix")

    def test_webkit_40_si_no_hay_41(self):
        falso = gi_de_mentira(versiones=("3.0", "4.0"))
        with mock.patch.dict(sys.modules, falso):
            self.assertIsNotNone(ventana.cargar_webkit())
        llamadas = [c.args for c in falso["gi"].require_version.call_args_list]
        self.assertEqual(llamadas, [("Gtk", "3.0"), ("Gdk", "3.0"), ("WebKit2", "4.1"), ("WebKit2", "4.0")])

    def test_sin_webkit_sin_gi_o_sin_pantalla_no_hay_ventana_nativa(self):
        with mock.patch.dict(sys.modules, gi_de_mentira(versiones=("3.0",))):
            self.assertIsNone(ventana.cargar_webkit())
        with mock.patch.dict(sys.modules, {"gi": None}):          # como el Python del .venv: sin gi
            self.assertIsNone(ventana.cargar_webkit())
        sin_pantalla = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
        with mock.patch.dict(os.environ, sin_pantalla, clear=True), mock.patch.dict(sys.modules, gi_de_mentira()):
            self.assertIsNone(ventana.cargar_webkit())

    def test_chrome_de_la_tienda_se_descarta(self):
        with tempfile.TemporaryDirectory() as tmp:
            carpeta = Path(tmp)
            guion_snap = carpeta / "chromium-browser"
            guion_snap.write_text("#!/bin/sh\nexec /snap/bin/chromium \"$@\"\n")
            normal = carpeta / "chromium"
            normal.write_text("#!/bin/sh\nexit 0\n")
            for f in (guion_snap, normal):
                f.chmod(0o755)
            enlace = carpeta / "google-chrome"
            enlace.symlink_to("/usr/bin/snap")               # /snap/bin/* apuntan al programa snap
            busca = lambda n: shutil.which(n, path=str(carpeta))   # noqa: E731
            self.assertTrue(ventana.es_snap(str(guion_snap)))
            self.assertFalse(ventana.es_snap(str(normal)))
            self.assertTrue(ventana.es_snap("/snap/bin/chromium"))
            # google-chrome solo cuenta si `which` lo encuentra; aunque lo encuentre, apunta al snap
            if busca("google-chrome"):
                self.assertTrue(ventana.es_snap(busca("google-chrome")))
            self.assertEqual(ventana.buscar_chrome(busca), str(normal))
            normal.unlink()
            self.assertIsNone(ventana.buscar_chrome(busca), "solo snaps: se pasa al navegador")

    def test_el_orden_de_los_chrome(self):
        vistos = []
        ventana.buscar_chrome(lambda n: vistos.append(n))
        self.assertEqual(vistos, ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser"])


class ServidorFalsoMixin:
    def servidor_falso(self, **kw):
        falso = ServidorFalso(**kw)
        self.addCleanup(falso.cerrar)
        return falso


class HablarConElServidor(ServidorFalsoMixin, unittest.TestCase):
    def test_adopta_el_que_ya_contesta_y_lee_el_testigo(self):
        falso = self.servidor_falso()
        s = ventana.Servidor(falso.puerto)
        self.assertEqual(s.arrancar(), "")
        self.assertIsNone(s.proc, "uno adoptado no lo hemos lanzado nosotros")
        self.assertEqual(s.token, "tok-de-prueba")

    def test_ocupado_y_apagar_llevan_testigo_y_ningun_origin(self):
        falso = self.servidor_falso(ocupado={"ocupado": True, "que": "práctica"})
        s = ventana.Servidor(falso.puerto)
        s.arrancar()
        self.assertEqual(s.ocupado(), "práctica")
        s.apagar()
        s.adios()
        self.assertEqual(falso.rutas("POST"), ["/api/apagar", "/api/adios"])
        for p in falso.peticiones:
            if p["ruta"].startswith("/api/"):
                self.assertEqual(p["cabeceras"].get("X-Token"), "tok-de-prueba")
                self.assertNotIn("Origin", p["cabeceras"])
                self.assertEqual(p["cabeceras"].get("Host"), f"127.0.0.1:{falso.puerto}")

    def test_ocupado_sin_trabajo_o_sin_servidor_es_vacio(self):
        falso = self.servidor_falso()
        s = ventana.Servidor(falso.puerto)
        s.arrancar()
        self.assertEqual(s.ocupado(), "")
        falso.ocupado = {"ocupado": True, "que": "otra cosa"}
        self.assertEqual(s.ocupado(), "tarea")              # ocupado con algo raro: se pregunta igual
        nadie = ventana.Servidor(puerto_libre())
        self.assertEqual(nadie.ocupado(), "")
        nadie.apagar()                                      # sin servidor no se cuelga ni lanza nada

    def test_n1_trabajo_con_las_claves_nuevas_del_servidor(self):
        """/api/ocupado dice «esperando» y «espera_alumno» (PARA-C-R1): se usan tal cual, sin preguntar a /api/run."""
        falso = self.servidor_falso(ocupado={"ocupado": True, "que": "práctica", "esperando": True, "espera_alumno": 900},
                                    run={"status": "running"})
        s = ventana.Servidor(falso.puerto)
        s.arrancar()
        self.assertEqual(s.trabajo(), {"que": "práctica", "esperando": True, "espera_alumno": 900, "empezar": False})
        falso.ocupado = {"ocupado": True, "que": "práctica", "esperando": False, "espera_alumno": 900}
        self.assertEqual(s.trabajo(), {"que": "práctica", "esperando": False, "espera_alumno": 900, "empezar": False})
        # una tarea que trabaja: el tope solo vale si el servidor dice que vigila también lo que espera el Asistente
        # («Empezar», el permiso); si no, una tarea que más tarde espere «Empezar» no la pararía nadie (NUEVO-D2-r1-2)
        falso.ocupado = {"ocupado": True, "que": "tarea", "esperando": False, "espera_alumno": 900}
        self.assertEqual(s.trabajo(), {"que": "tarea", "esperando": False, "espera_alumno": None, "empezar": None})
        falso.ocupado["vigila_tarea"] = True
        self.assertEqual(s.trabajo(), {"que": "tarea", "esperando": False, "espera_alumno": 900, "empezar": None})
        self.assertNotIn("/api/run", falso.rutas(), "el servidor ya lo dice: no se le pregunta a la práctica")

    def test_n1_trabajo_con_un_servidor_que_aun_no_dice_si_espera(self):
        """Sin «esperando» (el server.py de antes de PARA-C-R1): se mira la práctica en /api/run; sin «espera_alumno», None
        (ese servidor no tiene tope: lo que espera al alumno esperaría para siempre)."""
        falso = self.servidor_falso(ocupado={"ocupado": True, "que": "práctica"}, run={"status": "waiting", "i": 3})
        s = ventana.Servidor(falso.puerto)
        s.arrancar()
        self.assertEqual(s.trabajo(), {"que": "práctica", "esperando": True, "espera_alumno": None, "empezar": False})
        self.assertIn("/api/run", falso.rutas("GET"))
        falso.run = {"status": "running"}
        self.assertEqual(s.trabajo(), {"que": "práctica", "esperando": False, "espera_alumno": None, "empezar": False})
        falso.run = {"status": "idle"}                       # una tarea del Asistente que aún no ha lanzado la práctica
        falso.ocupado = {"ocupado": True, "que": "tarea"}
        self.assertEqual(s.trabajo(), {"que": "tarea", "esperando": False, "espera_alumno": None, "empezar": None})
        for raro in ("sí", 1, None, [True]):                # «esperando» que no es un sí/no de verdad: se mira la práctica
            falso.ocupado = {"ocupado": True, "que": "práctica", "esperando": raro, "espera_alumno": 900}
            falso.run = {"status": "waiting"}
            t = s.trabajo()
            self.assertTrue(t["esperando"], raro)
            self.assertIsNone(t["espera_alumno"], f"{raro!r}: el servidor no ha dicho que vea esa espera")
        for raro in (True, 0, -5, "900", None, 10 ** 9, float("nan"), float("inf")):    # tope que no vale: como sin tope
            falso.ocupado = {"ocupado": True, "que": "práctica", "esperando": True, "espera_alumno": raro}
            self.assertIsNone(s.trabajo()["espera_alumno"], raro)

    def test_n1_trabajo_sin_nada_en_marcha_ni_pregunta_a_la_practica(self):
        falso = self.servidor_falso(ocupado={"ocupado": False, "que": "", "esperando": False}, run={"status": "waiting"},
                                    asistente=TAREA_VIVA, conversaciones={CONV: conversacion(cuenta())})
        s = ventana.Servidor(falso.puerto)
        s.arrancar()
        nada = {"que": "", "esperando": False, "espera_alumno": None, "empezar": False}
        self.assertEqual(s.trabajo(), nada)
        self.assertEqual(falso.rutas("GET")[-1], "/api/ocupado", "sin nada en marcha no se pregunta nada más")
        self.assertEqual(ventana.Servidor(puerto_libre()).trabajo(), nada)

    # --- NUEVO-D2-r1-2: una tarea que espera el clic en «Empezar» (cuenta atrás en modo «clic») no acaba sola

    def _tarea(self, ocupado, asistente=TAREA_VIVA, conv=None, **kw):
        """El servidor de mentira con una tarea en marcha (uno por prueba: las vueltas siguientes solo le cambian lo que
        contesta, así no se tarda en abrir y cerrar servidores)."""
        if getattr(self, "_falso", None) is None or kw:
            self._falso = self.servidor_falso(**kw)
            self._s = ventana.Servidor(self._falso.puerto)
            self._s.arrancar()
        falso = self._falso
        falso.ocupado = dict({"ocupado": True, "que": "tarea"}, **ocupado)
        falso.asistente = asistente
        falso.conversaciones = {CONV: conv if conv is not None else conversacion(cuenta())}
        del falso.peticiones[:]
        return falso, self._s

    def test_n1r2_la_ventana_ve_que_la_tarea_espera_empezar(self):
        """Como la página: /api/asistente/estado dice qué conversación y qué tarea trabajan, y en esa conversación su
        cuenta atrás («cuenta-<tarea>») está en modo «clic» y «contando». Así lo sabe aunque el servidor no lo vea."""
        falso, s = self._tarea({"esperando": False, "espera_alumno": 900})
        t = s.trabajo()
        self.assertEqual(t, {"que": "tarea", "esperando": True, "espera_alumno": None, "empezar": True},
                         "espera «Empezar» y el servidor dice que no espera nada: su tope no le alcanza")
        self.assertEqual(falso.rutas("GET"), ["/api/ocupado", "/api/asistente/estado",
                                              f"/api/asistente/conversacion?id={CONV}"])
        for p in falso.peticiones:
            self.assertEqual(p["cabeceras"].get("X-Token"), "tok-de-prueba")
            self.assertNotIn("Origin", p["cabeceras"])

    def test_n1r2_el_tope_vale_si_el_servidor_ve_la_espera_de_empezar(self):
        falso, s = self._tarea({"esperando": True, "espera_alumno": 900, "vigila_tarea": True})
        self.assertEqual(s.trabajo(), {"que": "tarea", "esperando": True, "espera_alumno": 900, "empezar": True})
        falso.ocupado["vigila_tarea"] = False      # lo que ya espera lo dice «esperando»: con eso basta para esta espera
        self.assertEqual(s.trabajo()["espera_alumno"], 900)

    def test_n1r2_sin_tope_en_el_servidor_la_espera_de_empezar_tambien_se_ve(self):
        """El server.py de hoy (sin «esperando» ni tope): «Empezar» no es una práctica en «waiting», pero espera igual."""
        falso, s = self._tarea({}, run={"status": "idle"})
        self.assertEqual(s.trabajo(), {"que": "tarea", "esperando": True, "espera_alumno": None, "empezar": True})
        self.assertIn("/api/run", falso.rutas("GET"))

    def test_n1r2_lo_que_no_es_esperar_empezar(self):
        """Solo la cuenta «clic» que sigue «contando» de ESA tarea: la cuenta «auto» arranca sola; una ya empezada,
        parada o cambiada no espera; la de otra tarea (o un evento de otro tipo con ese id) no cuenta."""
        casos = {"auto contando": cuenta(modo="auto"), "clic empezada": cuenta(estado="empezada"),
                 "clic parada": cuenta(estado="parada"), "clic cambiar": cuenta(estado="cambiar"),
                 "de otra tarea": cuenta(tarea="0f1e2d3c4b5a"), "otro tipo": dict(cuenta(), tipo="confirmar"),
                 "sin modo": {k: v for k, v in cuenta().items() if k != "modo"}}
        for nombre, ev in casos.items():
            falso, s = self._tarea({"esperando": False, "espera_alumno": 900, "vigila_tarea": True},
                                   conv=conversacion(ev))
            self.assertEqual(s.trabajo(), {"que": "tarea", "esperando": False, "espera_alumno": 900, "empezar": False},
                             nombre)
        falso, s = self._tarea({"esperando": False}, conv=conversacion())      # aún no ha llegado a la cuenta atrás
        self.assertIs(s.trabajo()["empezar"], False)

    def test_n1r2_si_no_se_puede_mirar_no_se_inventa(self):
        """Sin ruta del Asistente, sin conversación o con datos raros: None (no se sabe), nunca True ni False a ciegas.
        Un id de conversación con mala forma ni se pide (va en la dirección)."""
        falso, s = self._tarea({"esperando": False}, asistente=None)                  # servidor sin esa ruta
        self.assertIsNone(s.trabajo()["empezar"])
        for raro in ("c1", "../../etc", "A1B2C3D4E5F6", "a1b2c3d4e5f6?x=1", 5, ["a1b2c3d4e5f6"]):
            falso, s = self._tarea({"esperando": False}, asistente={"conv": raro, "tarea": TAREA, "practica": False})
            self.assertIsNone(s.trabajo()["empezar"], raro)
            self.assertFalse([r for r in falso.rutas() if "conversacion" in r], raro)
        for raro in ([1, 2], "sí", None, {"mensajes": "x"}):
            falso, s = self._tarea({"esperando": False}, conv={"mensajes": raro} if not isinstance(raro, dict) else raro)
            self.assertIsNone(s.trabajo()["empezar"], raro)
        falso, s = self._tarea({"esperando": False}, asistente={"conv": "0f1e2d3c4b5a", "tarea": TAREA})   # no existe
        self.assertIsNone(s.trabajo()["empezar"])
        for asistente in ({"conv": CONV, "tarea": 5}, {"conv": CONV, "tarea": ""}, {"conv": CONV, "tarea": []},
                          {"conv": 0, "tarea": None}, {"conv": "", "tarea": TAREA}, {"conv": [], "tarea": None}, [CONV],
                          "ocupado"):
            falso, s = self._tarea({"esperando": False}, asistente=asistente)
            self.assertIsNone(s.trabajo()["empezar"], asistente)
            self.assertFalse([r for r in falso.rutas() if "conversacion" in r], asistente)

    def test_n1r2_una_cuenta_vieja_en_el_disco_nunca_corta_una_tarea_que_trabaja(self):
        """Las cuentas que se quedan «contando» porque su turno murió a medias solo se cierran al arrancar la aplicación.
        Si otro turno de esa tarea ya ha guardado algo después, la cuenta no es de ahora: no se sabe (None) y, con un
        servidor que no lo dice, no se para nada; ni con el servidor de antes, que miraría /api/run."""
        luego = {"seq": 9, "tipo": "herramienta", "id": "h-0a1b2c3d4e5f", "tarea": TAREA, "estado": "en_marcha"}
        falso, s = self._tarea({}, conv=conversacion(cuenta(), luego), run={"status": "running"})
        self.assertEqual(s.trabajo(), {"que": "tarea", "esperando": False, "espera_alumno": None, "empezar": None})
        for sin_seq in ({k: v for k, v in cuenta().items() if k != "seq"}, dict(cuenta(), seq="7"), dict(cuenta(), seq=True)):
            falso, s = self._tarea({}, conv=conversacion(sin_seq))
            self.assertIsNone(s.trabajo()["empezar"], sin_seq.get("seq"))
        # lo de otras cosas sin número (o anteriores) no la hace vieja
        falso, s = self._tarea({}, conv=conversacion(dict(luego, seq=3), cuenta(), {"tipo": "aviso", "seq": "x"}))
        self.assertIs(s.trabajo()["empezar"], True)
        # al cerrar Chrome: adiós, nada de pararla ni de «la he parado»
        falso, s = self._tarea({}, conv=conversacion(cuenta(), luego))
        texto = ventana.al_cerrar_chrome(s)
        self.assertEqual(falso.rutas("POST"), ["/api/adios"])
        self.assertEqual(texto, ventana.SIGUE_EN_MARCHA.format(que="tarea") + " "
                         + ventana.SI_PIDE_ALGO_SIN_TOPE.format(pide=ventana.PIDE["tarea"]))

    def test_n1r2_si_el_servidor_vigila_en_vivo_y_dice_que_no_espera_manda_el(self):
        """Con «vigila_tarea» el servidor mira los eventos del turno en vivo (desde el último fin de turno): si dice que no
        espera nada, una cuenta «contando» del disco no basta para pararlo."""
        falso, s = self._tarea({"esperando": False, "espera_alumno": 900, "vigila_tarea": True})
        self.assertEqual(s.trabajo(), {"que": "tarea", "esperando": False, "espera_alumno": 900, "empezar": None})

    def test_n1r2_sin_turno_o_en_una_charla_no_hay_empezar(self):
        """Un turno sin tarea (una charla de «Preguntar») o que acaba justo entonces: no hay cuenta atrás que esperar."""
        for asistente in ({"conv": CONV, "tarea": None, "practica": False}, {"conv": None, "tarea": None, "practica": False}):
            falso, s = self._tarea({"esperando": False, "espera_alumno": 900, "vigila_tarea": True}, asistente=asistente)
            self.assertEqual(s.trabajo(), {"que": "tarea", "esperando": False, "espera_alumno": 900, "empezar": False})
            self.assertFalse([r for r in falso.rutas() if "conversacion" in r])

    def test_n1r2_la_practica_no_pregunta_al_asistente(self):
        falso = self.servidor_falso(ocupado={"ocupado": True, "que": "práctica", "esperando": False, "espera_alumno": 900},
                                    asistente=TAREA_VIVA, conversaciones={CONV: conversacion(cuenta())})
        s = ventana.Servidor(falso.puerto)
        s.arrancar()
        self.assertEqual(s.trabajo(), {"que": "práctica", "esperando": False, "espera_alumno": 900, "empezar": False})
        self.assertFalse([r for r in falso.rutas() if "/api/asistente/" in r])

    def test_n1r2_vigila_tarea_tiene_que_ser_un_si_de_verdad(self):
        for raro in ("sí", 1, "true", [True], None):
            falso, s = self._tarea({"esperando": False, "espera_alumno": 900, "vigila_tarea": raro}, conv=conversacion())
            self.assertIsNone(s.trabajo()["espera_alumno"], raro)

    def test_algo_en_el_puerto_que_no_es_la_app(self):
        # (antes decía «El servidor no responde. Cierra y vuelve a abrir.», que no lo arregla nunca: APP-4)
        falso = self.servidor_falso(token="")
        s = ventana.Servidor(falso.puerto)
        with mock.patch.object(ventana, "APP", Path(tempfile.mkdtemp())):
            r = s.arrancar()
        self.assertEqual(r, ventana.PUERTO_AJENO.format(p=falso.puerto, otro=8770))
        self.assertIn(f"El puerto {falso.puerto} lo usa otro programa", r)
        self.assertIn("SCRIPTS_ASIX_PORT=8770 ./abrir.sh", r)


class VersionDelServidor(ServidorFalsoMixin, unittest.TestCase):
    """APP-7: un servidor que ya contesta solo se adopta si es de esta versión (huella del código en /api/ocupado)."""

    def test_misma_huella_o_sin_huella_se_adopta(self):
        for extra in ({"huella": ventana.huella()}, {}):
            falso = self.servidor_falso(ocupado={"ocupado": False, "que": "", **extra})
            s = ventana.Servidor(falso.puerto)
            self.assertEqual(s.arrancar(), "", extra)
            self.assertEqual(falso.rutas("POST"), [])
            pedido = [p for p in falso.peticiones if p["ruta"] == "/api/ocupado"][0]
            self.assertEqual(pedido["cabeceras"].get("X-Token"), "tok-de-prueba")
            self.assertNotIn("Origin", pedido["cabeceras"])

    def test_version_2_sin_api_ocupado_no_se_adopta(self):
        falso = self.servidor_falso(viejo=True)
        s = ventana.Servidor(falso.puerto)
        self.assertEqual(s.arrancar(), ventana.VERSION_VIEJA)
        self.assertEqual(s.token, "", "no se adopta")
        self.assertEqual(falso.rutas("POST"), [], "no sabemos si trabaja: no se le apaga")

    def test_version_anterior_trabajando_no_se_toca(self):
        falso = self.servidor_falso(ocupado={"ocupado": True, "que": "práctica", "huella": "vieja"})
        s = ventana.Servidor(falso.puerto)
        self.assertEqual(s.arrancar(), ventana.VERSION_VIEJA)
        self.assertEqual(falso.rutas("POST"), [], "con una práctica en marcha no se apaga")

    def test_version_anterior_que_no_se_apaga(self):
        falso = self.servidor_falso(ocupado={"ocupado": False, "que": "", "huella": "vieja"})
        s = ventana.Servidor(falso.puerto)
        with mock.patch.object(ventana, "ESPERA_APAGADO", 0.3):
            self.assertEqual(s.arrancar(), ventana.VERSION_VIEJA)
        self.assertEqual(falso.rutas("POST"), ["/api/apagar"])

    def test_la_huella_cambia_con_el_codigo_y_no_con_las_pruebas(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp)
            (app / "server.py").write_text("A = 1\n")
            (app / "motores.py").write_text("B = 2\n")
            antes = ventana.huella(app)
            self.assertEqual(antes, ventana.huella(app))
            self.assertRegex(antes, r"^[0-9a-f]{16}$")
            (app / "tests_algo.py").write_text("x = 1\n")
            (app / "testkit.py").write_text("x = 1\n")
            (app / "notas.txt").write_text("x\n")
            self.assertEqual(ventana.huella(app), antes, "las pruebas y lo que no es .py no cuentan")
            (app / "motores.py").write_text("B = 3\n")
            self.assertNotEqual(ventana.huella(app), antes)


class LanzarElServidor(unittest.TestCase):
    """ventana.py lanza «server.py» con «.venv/bin/python»: aquí los dos son de mentira, en una carpeta temporal."""

    def setUp(self):
        self.app = Path(tempfile.mkdtemp())
        (self.app / ".venv" / "bin").mkdir(parents=True)
        (self.app / ".venv" / "bin" / "python").symlink_to(sys.executable)
        (self.app / "server.py").write_text(SERVER_FALSO, encoding="utf-8")
        self.puerto = puerto_libre()
        self.parches = [mock.patch.object(ventana, "APP", self.app),
                        mock.patch.dict(os.environ, {"SCRIPTS_ASIX_PORT": str(self.puerto)})]
        for p in self.parches:
            p.start()
        self.servidor = None

    def tearDown(self):
        if self.servidor and self.servidor.proc and self.servidor.proc.poll() is None:
            self.servidor.proc.kill()
            self.servidor.proc.wait()
        for p in reversed(self.parches):
            p.stop()
        os.environ.pop("FALSO_MODO", None)

    def test_lo_lanza_y_al_cerrar_lo_apaga_por_las_buenas(self):
        self.servidor = s = ventana.Servidor(self.puerto)
        self.assertEqual(s.arrancar(), "")
        self.assertEqual(s.token, "tok-lanzado")
        proc = s.proc
        self.assertIsNotNone(proc)
        s.apagar()
        self.assertIsNotNone(proc.poll(), "tras /api/apagar el servidor se ha cerrado")
        self.assertEqual(proc.returncode, 0, "se cerró solo, sin terminarlo a la fuerza")

    def test_si_no_se_apaga_a_los_5_s_se_termina(self):
        os.environ["FALSO_MODO"] = "terco"
        self.servidor = s = ventana.Servidor(self.puerto)
        self.assertEqual(s.arrancar(), "")
        proc = s.proc
        with mock.patch.object(ventana, "ESPERA_APAGADO", 0.3):
            s.apagar()
        self.assertIsNotNone(proc.poll())
        self.assertNotEqual(proc.returncode, 0, "lo ha terminado la ventana")

    def test_si_el_servidor_no_arranca_lo_dice_sin_esperar_de_mas(self):
        os.environ["FALSO_MODO"] = "sale"
        self.servidor = s = ventana.Servidor(self.puerto)
        inicio = time.monotonic()
        self.assertEqual(s.arrancar(), f"{ventana.SIN_ARRANCAR} {ventana.SIN_MENSAJE}")    # salió sin decir nada
        self.assertLess(time.monotonic() - inicio, ventana.ESPERA_SERVIDOR)

    def test_si_el_servidor_se_queda_mudo_no_se_deja_colgado(self):
        os.environ["FALSO_MODO"] = "mudo"
        lanzados = []
        popen_de_verdad = subprocess.Popen

        def popen(*a, **k):
            lanzados.append(popen_de_verdad(*a, **k))
            return lanzados[-1]
        self.servidor = s = ventana.Servidor(self.puerto)
        with mock.patch.object(ventana, "ESPERA_SERVIDOR", 0.6), mock.patch.object(ventana.subprocess, "Popen", popen):
            self.assertTrue(s.arrancar().startswith(ventana.SIN_ARRANCAR))
        self.assertEqual(len(lanzados), 1)
        self.assertIsNotNone(lanzados[0].poll(), "el servidor mudo se ha cerrado")
        self.assertIsNone(s.proc)

    def test_app4_si_no_arranca_ensena_lo_que_dijo(self):
        os.environ["FALSO_MODO"] = "roto"
        self.servidor = s = ventana.Servidor(self.puerto)
        r = s.arrancar()
        self.assertTrue(r.startswith(ventana.SIN_ARRANCAR), r)
        self.assertIn("ModuleNotFoundError", r, "el porqué de verdad llega al alumno")
        self.assertIn("pieza_que_falta_de_verdad", r)
        self.assertIn(str(ventana.registro_servidor()), r)
        self.assertTrue(testkit.inside(ventana.registro_servidor()))
        self.assertIn("arrancando...", ventana.registro_servidor().read_text(encoding="utf-8"))

    def test_app4_puerto_cogido_por_algo_que_no_contesta(self):
        mudo = socket.socket()
        mudo.bind(("127.0.0.1", self.puerto))
        mudo.listen(8)
        self.addCleanup(mudo.close)
        lanzados = []
        self.servidor = s = ventana.Servidor(self.puerto)
        with mock.patch.object(ventana, "ESPERA_SERVIDOR", 0.3), \
             mock.patch.object(ventana.subprocess, "Popen", lambda *a, **k: lanzados.append(a)):
            r = s.arrancar()
        self.assertEqual(r, ventana.PUERTO_AJENO.format(p=self.puerto, otro=8770))
        self.assertEqual(lanzados, [], "con el puerto cogido no se lanza un servidor que no podría abrirlo")

    def test_app7_version_anterior_parada_se_apaga_y_se_lanza_la_nueva(self):
        viejo = ServidorFalso(ocupado={"ocupado": False, "que": "", "huella": "de-otra-version"}, apagable=True)
        self.addCleanup(viejo.cerrar)
        os.environ["SCRIPTS_ASIX_PORT"] = str(viejo.puerto)       # el nuevo se abre en el mismo puerto (lo deshace tearDown)
        self.servidor = s = ventana.Servidor(viejo.puerto)
        r = s.arrancar()
        self.assertEqual(r, "")
        self.assertIn("/api/apagar", viejo.rutas("POST"))
        self.assertIsNotNone(s.proc, "ahora contesta el servidor nuevo, lanzado por la ventana")
        self.assertEqual(s.token, "tok-lanzado")

    def test_sin_venv_pide_instalar(self):
        shutil.rmtree(self.app / ".venv")
        self.servidor = s = ventana.Servidor(self.puerto)
        self.assertEqual(s.arrancar(), ventana.SIN_VENV)
        self.assertIn("instalar.sh", ventana.SIN_VENV)


class ServidorApuntado:
    """Doble de Servidor para las maneras de abrir: apunta qué se le pide."""

    def __init__(self, que="", esperando=False, tope=None, empezar=False, tambien=()):
        self.puerto, self.que, self.pedido = 8765, que, []
        self.esperando, self.tope, self.empezar, self.tambien = esperando, tope, empezar, list(tambien)

    def ocupado(self):
        self.pedido.append("ocupado")
        return self.que

    def trabajo(self):
        self.pedido.append("ocupado")
        r = {"que": self.que, "esperando": self.esperando if self.que else False,
             "espera_alumno": self.tope if self.que else None, "empezar": self.empezar if self.que else False}
        if self.tambien:
            r["tambien"] = list(self.tambien)
        return r

    def apagar(self):
        self.pedido.append("apagar")

    def adios(self):
        self.pedido.append("adios")


class Chrome(unittest.TestCase):
    def test_argumentos_exactos(self):
        args = ventana.argumentos_chrome("/usr/bin/google-chrome", "http://127.0.0.1:8765/", "/datos")
        self.assertEqual(args, ["/usr/bin/google-chrome", "--app=http://127.0.0.1:8765/", "--user-data-dir=/datos/navegador",
                                "--class=scripts-asix", "--window-size=1360,860", "--no-first-run",
                                "--no-default-browser-check"])

    def _correr(self, tiempos, codigo=0, que="", esperando=False, tope=None, senal=False, soltar=None, empezar=False):
        lanzado = []
        esperas = []

        class Proc:
            def wait(self):
                esperas.append(1)
                if senal and len(esperas) == 1:
                    raise KeyboardInterrupt          # Ctrl+C en la terminal mientras Chrome está abierto
                return -15 if senal else codigo

            def terminate(self):
                lanzado.append("terminate")

        def popen(args, **_):
            lanzado.append(args)
            return Proc()
        reloj = iter(tiempos)
        s = ServidorApuntado(que, esperando, tope, empezar)
        self.assertEqual(ventana.con_chrome(s, "/opt/chrome", reloj=lambda: next(reloj), popen=popen, soltar=soltar), 0)
        return s, lanzado

    def test_al_cerrar_chrome_se_apaga_el_servidor(self):
        s, lanzado = self._correr([100.0, 160.0])
        self.assertEqual(s.pedido, ["ocupado", "apagar"])          # (APP-1: antes de apagar, mira si algo trabaja)
        self.assertEqual(lanzado[0][0], "/opt/chrome")
        self.assertIn(f"--user-data-dir={ventana.datos() / 'navegador'}", lanzado[0])

    def test_si_otro_chrome_se_queda_la_ventana_solo_se_dice_adios(self):
        s, _ = self._correr([100.0, 101.0])
        self.assertEqual(s.pedido, ["adios"])

    def test_app5_chrome_roto_pasa_al_navegador_y_avisa(self):
        with mock.patch.object(ventana, "con_navegador", return_value=0) as nav, \
             mock.patch.object(ventana, "avisar") as avisar, mock.patch("sys.stderr", new_callable=io.StringIO):
            s, _ = self._correr([100.0, 100.4], codigo=21)
        nav.assert_called_once_with(s)
        avisar.assert_called_once_with(ventana.CHROME_ROTO, segundos=ventana.AVISO_LARGO)
        self.assertEqual(s.pedido, [], "ni adiós ni apagar: la página del navegador lo usa")

    def test_app1_al_cerrar_chrome_con_una_practica_en_marcha_no_se_corta(self):
        with mock.patch.object(ventana, "avisar") as avisar:
            s, _ = self._correr([100.0, 160.0], que="práctica")
        self.assertEqual(s.pedido, ["ocupado", "adios"], "nada de /api/apagar: el vigilante lo cierra cuando acabe")
        avisar.assert_called_once_with(ventana.SIGUE_EN_MARCHA.format(que="práctica") + " "
                                       + ventana.SI_PIDE_ALGO_SIN_TOPE.format(pide=ventana.PIDE["práctica"]),
                                       segundos=ventana.AVISO_CIERRE)
        self.assertIn("La práctica sigue en marcha", avisar.call_args.args[0])

    def test_app1_sin_nada_en_marcha_se_apaga_como_siempre(self):
        with mock.patch.object(ventana, "avisar") as avisar:
            s, _ = self._correr([100.0, 160.0], que="")
        self.assertEqual(s.pedido, ["ocupado", "apagar"])
        avisar.assert_not_called()

    # --- N1 (NUEVO-CD2-1): lo que ESPERA al alumno no acaba solo; la ventana nunca promete lo que no va a pasar (P4)

    PROMESA_FALSA = "se cerrará sola cuando acabe"          # lo que decía antes pasara lo que pasara

    def _avisa(self, **kw):
        with mock.patch.object(ventana, "avisar") as avisar:
            s, _ = self._correr([100.0, 160.0], **kw)
        avisar.assert_called_once()
        self.assertEqual(avisar.call_args.kwargs, {"segundos": ventana.AVISO_CIERRE})
        return s, avisar.call_args.args[0]

    def test_n1_practica_que_espera_al_alumno_sin_tope_en_el_servidor_se_para_y_lo_dice(self):
        """El caso del revisor: «Han fallado… ¿qué hago?» y se cierra Chrome, con un servidor que no tiene tope de espera.
        Sin nadie que conteste no acabaría nunca y el servidor quedaría vivo para siempre: se para (como antes de APP-1)."""
        s, texto = self._avisa(que="práctica", esperando=True)
        self.assertEqual(s.pedido, ["ocupado", "apagar"])
        self.assertEqual(texto, "La práctica te estaba esperando y, con la ventana cerrada, no podía seguir: la he parado y "
                                "he cerrado la aplicación. Lo hecho hasta ahí queda guardado: vuelve a abrir Scripts ASIX y "
                                "sigue desde ese paso.")
        self.assertEqual(texto, ventana.PARADA_AL_CERRAR.format(que="práctica"))
        self.assertIn("la he parado", texto)
        self.assertIn("Lo hecho hasta ahí queda guardado", texto)
        self.assertNotIn(self.PROMESA_FALSA, texto)
        self.assertNotIn("sigue en marcha", texto)

    def test_n1_tarea_que_espera_al_alumno_sin_tope_tambien(self):
        s, texto = self._avisa(que="tarea", esperando=True)
        self.assertEqual(s.pedido, ["ocupado", "apagar"])
        self.assertEqual(texto, ventana.PARADA_AL_CERRAR.format(que="tarea"))
        self.assertTrue(texto.startswith("La tarea te estaba esperando y, con la ventana cerrada, no podía seguir"), texto)

    def test_n1_espera_al_alumno_y_el_servidor_le_espera_15_minutos(self):
        """Con el tope del servidor («espera_alumno», PARA-C-R1): no se corta; se le dice que vuelva y cuánto se le espera."""
        s, texto = self._avisa(que="práctica", esperando=True, tope=900)
        self.assertEqual(s.pedido, ["ocupado", "adios"], "no se corta: el servidor la para solo si no vuelve")
        self.assertEqual(texto, ventana.TE_ESPERA.format(que="práctica", pide=ventana.PIDE["práctica"],
                                                         tiempo="15 minutos"))
        self.assertEqual(texto, "La práctica está esperando a que contestes una pregunta o hagas un paso que te toca a ti: "
                                "sin ti no puede seguir. Vuelve a abrir Scripts ASIX para seguir. Si no vuelves en 15 "
                                "minutos, se parará sola y la aplicación se cerrará; lo hecho hasta ahí queda guardado.")
        self.assertIn("Si no vuelves en 15 minutos, se parará sola y la aplicación se cerrará", texto)
        self.assertNotIn(self.PROMESA_FALSA, texto)

    def test_n1_en_marcha_y_el_servidor_tiene_tope(self):
        s, texto = self._avisa(que="tarea", esperando=False, tope=900)
        self.assertEqual(s.pedido, ["ocupado", "adios"])
        self.assertEqual(texto, "La tarea sigue en marcha aunque hayas cerrado la ventana. Para verla, vuelve a abrir "
                                "Scripts ASIX. Si necesita que contestes una pregunta, hagas un paso que te toca a ti o "
                                "pulses «Empezar» y no vuelves en 15 minutos, se parará sola. Cuando acabe, la aplicación "
                                "se cerrará sola.")

    def test_n1_en_marcha_sin_tope_no_promete_que_se_cierra_pase_lo_que_pase(self):
        """Variante cercana: la práctica trabaja al cerrar y MÁS TARDE pide algo. Sin tope en el servidor no se sabe si
        acabará: se dice llano que si pide algo hay que volver, sin prometer que se cierra sola."""
        s, texto = self._avisa(que="práctica", esperando=False)
        self.assertEqual(s.pedido, ["ocupado", "adios"])
        self.assertEqual(texto, ventana.SIGUE_EN_MARCHA.format(que="práctica") + " "
                         + ventana.SI_PIDE_ALGO_SIN_TOPE.format(pide=ventana.PIDE["práctica"]))
        self.assertIn("Si acaba sin necesitarte, la aplicación se cerrará sola", texto)
        self.assertIn("Si necesita que contestes una pregunta o hagas un paso que te toca a ti, sin ti no puede seguir: "
                      "vuelve a abrirla para hacerlo.", texto)
        self.assertNotIn(self.PROMESA_FALSA, texto)

    def test_n1_minutos_en_llano(self):
        self.assertEqual(ventana.en_minutos(900), "15 minutos")
        self.assertEqual(ventana.en_minutos(60), "1 minuto")
        self.assertEqual(ventana.en_minutos(5), "1 minuto")
        self.assertEqual(ventana.en_minutos(1800), "30 minutos")

    def test_n1_una_senal_para_y_cierra_sin_preguntar_ni_avisar(self):
        """Ctrl+C en la terminal o apagar el PC con algo en marcha: como la ventana propia, se para y se cierra (nadie va a
        contestar). Antes decía adiós, dejaba el servidor vivo y sacaba un aviso; y en los 3 primeros segundos un Chrome
        terminado así se tomaba por roto y abría el navegador."""
        for tiempos in ([100.0, 160.0], [100.0, 100.5]):
            with mock.patch.object(ventana, "avisar") as avisar, \
                 mock.patch.object(ventana, "con_navegador") as nav:
                s, lanzado = self._correr(tiempos, que="práctica", esperando=True, tope=900, senal=True)
            self.assertEqual(s.pedido, ["apagar"], tiempos)
            self.assertIn("terminate", lanzado)
            avisar.assert_not_called()
            nav.assert_not_called()

    def test_n1_el_cerrojo_se_suelta_antes_del_aviso(self):
        """El aviso dice «vuelve a abrir Scripts ASIX»: si el cerrojo siguiera cogido mientras se lee, al pulsar el icono
        saldría «Scripts ASIX ya está abierto». Se suelta después de decidir (adiós o apagar) y antes de avisar."""
        for kw in ({"que": "práctica", "esperando": True, "tope": 900}, {"que": "práctica", "esperando": True},
                   {"que": "tarea"}):
            orden = []
            with mock.patch.object(ventana, "avisar", lambda *a, **k: orden.append("aviso")):
                s, _ = self._correr([100.0, 160.0], soltar=lambda: orden.append("soltar"), **kw)
            self.assertEqual(orden, ["soltar", "aviso"], kw)
            self.assertIn(s.pedido[-1], ("adios", "apagar"))
        orden = []                                               # Chrome roto: igual, antes del aviso
        with mock.patch.object(ventana, "avisar", lambda *a, **k: orden.append("aviso")), \
             mock.patch.object(ventana, "con_navegador", lambda *_: orden.append("navegador")), \
             mock.patch("sys.stderr", new_callable=io.StringIO):
            self._correr([100.0, 100.4], codigo=21, soltar=lambda: orden.append("soltar"))
        self.assertEqual(orden, ["navegador", "soltar", "aviso"])

    def test_n1_main_suelta_el_cerrojo_de_verdad_antes_del_aviso(self):
        """Con el cerrojo de verdad: mientras se enseña el aviso, otra copia ya puede cogerlo (abrir la app de nuevo)."""
        con_chrome_de_verdad = ventana.con_chrome
        servidor = ServidorApuntado("práctica", esperando=True, tope=900)
        servidor.arrancar = lambda: ""
        libre_al_avisar = []

        def avisar(*_a, **_k):
            otro = ventana.cerrojo("chrome")
            libre_al_avisar.append(otro is not None)
            if otro is not None:
                otro.close()

        class Proc:
            def wait(self):
                return 0
        reloj = iter([100.0, 160.0])
        with mock.patch.object(ventana, "elegir", return_value=("chrome", "/opt/chrome")), \
             mock.patch.object(ventana, "Servidor", return_value=servidor), \
             mock.patch.object(ventana, "avisar", avisar), \
             mock.patch.object(ventana, "con_chrome",
                               lambda s, r, **kw: con_chrome_de_verdad(s, r, reloj=lambda: next(reloj),
                                                                       popen=lambda *a, **k: Proc(), **kw)):
            self.assertEqual(ventana.main([]), 0)
        self.assertEqual(libre_al_avisar, [True])
        self.assertEqual(servidor.pedido, ["ocupado", "adios"])

    def test_n1_de_punta_a_punta_con_un_servidor_que_aun_no_dice_si_espera(self):
        """Servidor de mentira por HTTP como el server.py de antes de PARA-C-R1 (sin «esperando» ni «espera_alumno») y
        una práctica esperando al alumno: la ventana lo ve en /api/run, la para y lo dice."""
        falso = ServidorFalso(ocupado={"ocupado": True, "que": "práctica", "huella": ventana.huella()},
                              run={"status": "waiting"})
        self.addCleanup(falso.cerrar)
        s = ventana.Servidor(falso.puerto)
        self.assertEqual(s.arrancar(), "")
        del falso.peticiones[:]

        class Proc:
            def wait(self):
                return 0
        reloj = iter([100.0, 160.0])
        with mock.patch.object(ventana, "avisar") as avisar:
            ventana.con_chrome(s, "/opt/chrome", reloj=lambda: next(reloj), popen=lambda *a, **k: Proc())
        self.assertEqual([(p["metodo"], p["ruta"]) for p in falso.peticiones],
                         [("GET", "/api/ocupado"), ("GET", "/api/run"), ("POST", "/api/apagar")])
        self.assertIn("la he parado", avisar.call_args.args[0])
        falso.peticiones.clear()                                   # y con el tope del servidor: adiós y cuánto se le espera
        falso.ocupado = {"ocupado": True, "que": "práctica", "esperando": True, "espera_alumno": 900}
        reloj = iter([100.0, 160.0])
        with mock.patch.object(ventana, "avisar") as avisar:
            ventana.con_chrome(s, "/opt/chrome", reloj=lambda: next(reloj), popen=lambda *a, **k: Proc())
        self.assertEqual([(p["metodo"], p["ruta"]) for p in falso.peticiones],
                         [("GET", "/api/ocupado"), ("POST", "/api/adios")])
        self.assertIn("Si no vuelves en 15 minutos", avisar.call_args.args[0])

    # --- NUEVO-D2-r1-2: «o pulses «Empezar»… en 15 minutos se parará sola» solo si el servidor de verdad la va a parar

    def test_n1r2_tarea_en_empezar_que_nadie_parara_se_para_y_lo_dice(self):
        """La tarea espera el clic en «Empezar» y el servidor no ve esa espera (sin tope, o con el tope de PARA-C-R1 pero
        sin mirar «Empezar»): esperaría para siempre con la máquina cogida. Se para (aún no había empezado) y se dice."""
        s, texto = self._avisa(que="tarea", esperando=True, empezar=True)
        self.assertEqual(s.pedido, ["ocupado", "apagar"])
        self.assertEqual(texto, "La tarea estaba esperando a que pulsaras «Empezar» y, con la ventana cerrada, no podía "
                                "seguir: la he parado sin empezar y he cerrado la aplicación. Lo hecho hasta ahí queda "
                                "guardado: vuelve a abrir Scripts ASIX y en el Asistente verás dónde se quedó.")
        self.assertEqual(texto, ventana.PARADA_EMPEZAR)
        self.assertNotIn("se parará sola", texto)
        self.assertNotIn("minutos", texto)

    def test_n1r2_tarea_en_empezar_que_el_servidor_espera_15_minutos(self):
        s, texto = self._avisa(que="tarea", esperando=True, tope=900, empezar=True)
        self.assertEqual(s.pedido, ["ocupado", "adios"], "no se corta: el servidor ve la espera y la para si no vuelve")
        self.assertEqual(texto, "La tarea está esperando a que pulses «Empezar»: sin ti no puede seguir. Vuelve a abrir "
                                "Scripts ASIX para seguir. Si no vuelves en 15 minutos, se parará sola y la aplicación se "
                                "cerrará; lo hecho hasta ahí queda guardado.")

    def test_n1r2_lo_que_espera_se_dice_justo(self):
        """Ya espera y el servidor lo ve: el aviso dice qué espera si se sabe (no «o pulses «Empezar»» si es una
        pregunta de la práctica; no «una pregunta» si es «Empezar»)."""
        for que, empezar, pide in (("tarea", False, "práctica"), ("tarea", None, "tarea"), ("tarea", True, "empezar"),
                                   ("práctica", False, "práctica"), ("práctica", True, "práctica")):
            s, texto = self._avisa(que=que, esperando=True, tope=900, empezar=empezar)
            self.assertEqual(texto, ventana.TE_ESPERA.format(que=que, pide=ventana.PIDE[pide], tiempo="15 minutos"),
                             (que, empezar))
        s, texto = self._avisa(que="tarea", esperando=True, empezar=False)          # sin tope y no es «Empezar»
        self.assertEqual(texto, ventana.PARADA_AL_CERRAR.format(que="tarea"))
        s, texto = self._avisa(que="tarea", esperando=True, empezar=None)
        self.assertEqual(texto, ventana.PARADA_AL_CERRAR.format(que="tarea"))

    def test_n1r2_tarea_trabajando_sin_vigilancia_no_promete_que_se_parara(self):
        """El caso del revisor tal cual: la tarea trabaja (o no se ha podido mirar si espera) y el servidor no vigila lo
        que espera el Asistente: ni «se parará sola» ni minutos; que si le pide algo, sin él no puede seguir."""
        for empezar in (False, None):
            s, texto = self._avisa(que="tarea", esperando=False, tope=None, empezar=empezar)
            self.assertEqual(s.pedido, ["ocupado", "adios"])
            self.assertEqual(texto, ventana.SIGUE_EN_MARCHA.format(que="tarea") + " "
                             + ventana.SI_PIDE_ALGO_SIN_TOPE.format(pide=ventana.PIDE["tarea"]))
            self.assertNotIn("se parará sola", texto)
            self.assertIn("pulses «Empezar», sin ti no puede seguir: vuelve a abrirla para hacerlo.", texto)

    def _por_http(self, falso):
        """con_chrome de verdad contra el servidor de mentira; devuelve (peticiones, aviso)."""
        s = ventana.Servidor(falso.puerto)
        self.assertEqual(s.arrancar(), "")
        del falso.peticiones[:]

        class Proc:
            def wait(self):
                return 0
        reloj = iter([100.0, 160.0])
        with mock.patch.object(ventana, "avisar") as avisar:
            ventana.con_chrome(s, "/opt/chrome", reloj=lambda: next(reloj), popen=lambda *a, **k: Proc())
        avisar.assert_called_once()
        return [f'{p["metodo"]} {p["ruta"]}' for p in falso.peticiones], avisar.call_args.args[0]

    def test_n1r2_de_punta_a_punta_el_caso_del_revisor(self):
        """V5 del revisor por HTTP: el servidor da su tope («espera_alumno»: 900) pero no ve que la tarea espera «Empezar»
        («esperando»: false, sin «vigila_tarea»). Antes: adiós y «…o pulses «Empezar» y no vuelves en 15 minutos, se
        parará sola», y nadie la paraba nunca. Ahora la ventana ve la espera en la conversación, la para y lo dice."""
        mirar = ["GET /api/ocupado", "GET /api/asistente/estado", f"GET /api/asistente/conversacion?id={CONV}"]
        falso = ServidorFalso(ocupado={"ocupado": True, "que": "tarea", "huella": ventana.huella(), "esperando": False,
                                       "espera_alumno": 900},
                              asistente=TAREA_VIVA, conversaciones={CONV: conversacion(cuenta())})
        self.addCleanup(falso.cerrar)
        rutas, aviso = self._por_http(falso)
        self.assertEqual(rutas, mirar + ["POST /api/apagar"])
        self.assertEqual(aviso, ventana.PARADA_EMPEZAR)
        self.assertNotIn("se parará sola", aviso)
        # el servidor sí ve la espera (lo dice «esperando»): no se corta y la promesa es verdad
        falso.ocupado.update(esperando=True, vigila_tarea=True)
        rutas, aviso = self._por_http(falso)
        self.assertEqual(rutas, mirar + ["POST /api/adios"])
        self.assertEqual(aviso, ventana.TE_ESPERA.format(que="tarea", pide="que pulses «Empezar»", tiempo="15 minutos"))
        # trabaja (la cuenta ya empezó) y el servidor no vigila lo que espera el Asistente: sin promesa de parar
        falso.conversaciones[CONV] = conversacion(cuenta(estado="empezada"))
        falso.ocupado = {"ocupado": True, "que": "tarea", "esperando": False, "espera_alumno": 900}
        rutas, aviso = self._por_http(falso)
        self.assertEqual(rutas, mirar + ["POST /api/adios"])
        self.assertNotIn("se parará sola", aviso)
        self.assertNotIn("15 minutos", aviso)
        # …y si lo vigila («vigila_tarea»), sí se le dice cuánto se le esperará, también para «Empezar»
        falso.ocupado["vigila_tarea"] = True
        rutas, aviso = self._por_http(falso)
        self.assertEqual(aviso, ventana.SIGUE_EN_MARCHA.format(que="tarea") + " "
                         + ventana.SI_PIDE_ALGO.format(pide=ventana.PIDE["tarea"], tiempo="15 minutos"))

    def test_n1r2_de_punta_a_punta_con_el_servidor_de_antes(self):
        """V2: el server.py sin «esperando» ni tope y la tarea esperando «Empezar» (no es una práctica en «waiting»):
        antes, adiós y la aplicación abierta para siempre; ahora se para y se dice."""
        falso = ServidorFalso(ocupado={"ocupado": True, "que": "tarea"}, run={"status": "idle"},
                              asistente=TAREA_VIVA, conversaciones={CONV: conversacion(cuenta())})
        self.addCleanup(falso.cerrar)
        rutas, aviso = self._por_http(falso)
        self.assertEqual(rutas, ["GET /api/ocupado", "GET /api/asistente/estado",
                                 f"GET /api/asistente/conversacion?id={CONV}", "GET /api/run", "POST /api/apagar"])
        self.assertEqual(aviso, ventana.PARADA_EMPEZAR)


class InstalacionAlCerrarChrome(unittest.TestCase):
    def test_el_servidor_dice_instalacion_y_se_reconoce(self):
        falso = ServidorFalso(ocupado={"ocupado": True, "que": "instalación"})
        self.addCleanup(falso.cerrar)
        s = ventana.Servidor(falso.puerto)
        self.assertEqual(s.arrancar(), "")
        self.assertEqual(s.ocupado(), "instalación")

    def test_cerrar_chrome_a_mitad_no_habla_de_preguntas_ni_de_empezar(self):
        s = ServidorApuntado("instalación")
        aviso = ventana.al_cerrar_chrome(s)
        self.assertEqual(s.pedido, ["ocupado", "adios"], "no se apaga: la instalación sigue")
        self.assertEqual(aviso, ventana.INSTALACION_SIGUE)
        self.assertIn("IA integrada", aviso)
        for no in ("Empezar", "pregunta", "se parará"):
            self.assertNotIn(no, aviso)


class QuitarLaIAIntegrada(unittest.TestCase):
    """B-4: para el servidor, quitar la IA integrada también es «instalación» (no se debe cortar a mitad), pero a quien cierra
    la ventana no se le dice «se está instalando» de algo que se está borrando."""

    def _servidor(self, ocupado, ia_local=None):
        falso = ServidorFalso(ocupado=ocupado, ia_local=ia_local)
        self.addCleanup(falso.cerrar)
        s = ventana.Servidor(falso.puerto)
        self.assertEqual(s.arrancar(), "")
        return s, falso

    def test_quitando_es_quitar_y_instalando_sigue_siendo_instalacion(self):
        ocupado = {"ocupado": True, "que": "instalación"}
        for fase, esperado in (("quitando", "quitar"), ("bajando_modelo", "instalación"), ("bajando_programa", "instalación"),
                               ("preparando", "instalación"), ("cancelando", "instalación"), ("lista", "instalación")):
            s, _ = self._servidor(ocupado, {"fase": fase, "instalada": fase == "quitando"})
            self.assertEqual(s.ocupado(), esperado, fase)
            self.assertEqual(s.trabajo()["que"], esperado, fase)

    def test_sin_esa_ruta_o_con_basura_se_queda_como_estaba(self):
        ocupado = {"ocupado": True, "que": "instalación"}
        for ia in (None, [], "quitando", {"fase": 5}, {}):
            s, _ = self._servidor(ocupado, ia)
            self.assertEqual(s.ocupado(), "instalación", ia)

    def test_un_servidor_que_ya_dice_quitar_se_entiende_y_no_se_pregunta_nada_mas(self):
        s, falso = self._servidor({"ocupado": True, "que": "quitar"}, {"fase": "bajando_modelo"})
        self.assertEqual(s.ocupado(), "quitar")
        self.assertNotIn("/api/asistente/ia_local", falso.rutas("GET"))

    def test_no_se_pregunta_por_la_ia_si_lo_que_trabaja_es_otra_cosa(self):
        s, falso = self._servidor({"ocupado": True, "que": "tarea"}, {"fase": "quitando"})
        self.assertEqual(s.ocupado(), "tarea")
        self.assertNotIn("/api/asistente/ia_local", falso.rutas("GET"))

    def test_con_otra_cosa_a_la_vez_tambien_se_distingue(self):
        s, _ = self._servidor({"ocupado": True, "que": "tarea", "tambien": ["instalación"], "esperando": False}, {"fase": "quitando"})
        self.assertEqual(s.trabajo()["tambien"], ["quitar"])
        s, _ = self._servidor({"ocupado": True, "que": "tarea", "tambien": ["instalación"], "esperando": False}, {"fase": "preparando"})
        self.assertEqual(s.trabajo()["tambien"], ["instalación"])

    def test_el_dialogo_y_el_aviso_dicen_quitando(self):
        self.assertEqual(ventana.CERRAR_TITULO["quitar"], "Se está quitando la IA integrada")
        s = ServidorApuntado("quitar")
        aviso = ventana.al_cerrar_chrome(s)
        self.assertEqual(s.pedido, ["ocupado", "adios"], "no se apaga: se sigue quitando")
        self.assertEqual(aviso, ventana.QUITAR_SIGUE)
        self.assertIn("quitando", aviso)
        for no in ("instal", "Empezar", "pregunta", "se parará"):
            self.assertNotIn(no, aviso)
        # y la de siempre no cambia
        self.assertEqual(ventana.al_cerrar_chrome(ServidorApuntado("instalación")), ventana.INSTALACION_SIGUE)
        # con una tarea a la vez, la otra se nombra como lo que es
        aviso = ventana.al_cerrar_chrome(ServidorApuntado("tarea", esperando=False, tope=900, tambien=["quitar"]))
        self.assertTrue(aviso.endswith(ventana.TAMBIEN_SIGUE.format(otra="retirada de la IA integrada")), aviso)
        self.assertNotIn("sigue en marcha la quitar", aviso)


class DosCosasALaVez(unittest.TestCase):
    """C1: con dos cosas en marcha a la vez (/api/ocupado «tambien»), el aviso al cerrar Chrome no promete que la
    aplicación se cerrará cuando aún seguirá la otra, y dice las dos."""

    def test_trabajo_lee_tambien(self):
        falso = ServidorFalso(ocupado={"ocupado": True, "que": "práctica", "tambien": ["tarea", "rara", "práctica"],
                                       "esperando": True, "espera_alumno": 900, "vigila_tarea": True})
        self.addCleanup(falso.cerrar)
        s = ventana.Servidor(falso.puerto)
        self.assertEqual(s.arrancar(), "")
        self.assertEqual(s.trabajo()["tambien"], ["tarea"])
        falso.ocupado = {"ocupado": True, "que": "práctica", "esperando": False, "espera_alumno": 900}
        self.assertNotIn("tambien", s.trabajo())      # un servidor sin «tambien»: como antes

    def test_espera_y_la_otra_sigue(self):
        s = ServidorApuntado("práctica", esperando=True, tope=900, tambien=["tarea"])
        aviso = ventana.al_cerrar_chrome(s)
        self.assertEqual(s.pedido, ["ocupado", "adios"])
        self.assertEqual(aviso, ventana.TE_ESPERA_Y.format(que="práctica", pide=ventana.PIDE["práctica"],
                                                           tiempo="15 minutos", otra="tarea"))
        self.assertNotIn("se parará sola y la aplicación se cerrará", aviso)
        self.assertIn("la aplicación no se cerrará hasta que acabe", aviso)

    def test_trabaja_y_la_otra_tambien(self):
        for que in ("tarea", "instalación"):
            s = ServidorApuntado(que, esperando=False, tope=900, tambien=["práctica"])
            aviso = ventana.al_cerrar_chrome(s)
            self.assertTrue(aviso.endswith(" " + ventana.TAMBIEN_SIGUE.format(otra="práctica")), aviso)

    def test_se_para_todo_y_lo_dice(self):
        s = ServidorApuntado("tarea", esperando=True, tope=None, tambien=["práctica", "instalación"])
        aviso = ventana.al_cerrar_chrome(s)
        self.assertEqual(s.pedido, ["ocupado", "apagar"])
        self.assertEqual(aviso, ventana.PARADA_AL_CERRAR.format(que="tarea") + " "
                         + ventana.TAMBIEN_PARADA.format(otra="práctica y la instalación"))

    def test_una_sola_como_antes(self):
        s = ServidorApuntado("tarea", esperando=True, tope=900)
        self.assertEqual(ventana.al_cerrar_chrome(s), ventana.TE_ESPERA.format(
            que="tarea", pide=ventana._lo_que_espera("tarea", False), tiempo="15 minutos"))


class Navegador(unittest.TestCase):
    def test_abre_la_pestana_y_no_apaga_nada(self):
        lanzado = []
        s = ServidorApuntado()
        self.assertEqual(ventana.con_navegador(s, popen=lambda args, **_: lanzado.append(args)), 0)
        self.assertEqual(lanzado, [["xdg-open", "http://127.0.0.1:8765/"]])
        self.assertEqual(s.pedido, [], "lo apaga la página (/api/adios) y el vigilante, no la ventana")

    def test_sin_xdg_open_dice_la_direccion(self):
        def popen(*_a, **_k):
            raise FileNotFoundError("xdg-open")
        with mock.patch("builtins.print") as imprime:
            ventana.con_navegador(ServidorApuntado(), popen=popen)
        self.assertIn("http://127.0.0.1:8765/", imprime.call_args.args[0])


class Politica(unittest.TestCase):
    def test_solo_la_propia_app(self):
        for uri in ("http://127.0.0.1:8765/", "http://127.0.0.1:8765/api/run", "http://localhost:8765/", "about:blank"):
            self.assertTrue(ventana.permitida(uri, 8765), uri)
        for uri in ("https://aistudio.google.com/apikey", "http://127.0.0.1:8766/", "http://127.0.0.1:8765.otra.com/",
                    "file:///etc/passwd", "http://localhost:8765" + "@" + "otra.com/", "javascript:alert(1)", "http://127.0.0.1/"):
            self.assertFalse(ventana.permitida(uri, 8765), uri)

    def test_la_pagina_de_error_escapa_el_texto(self):
        h = ventana.pagina_de_error("<b>hola</b>")
        self.assertIn("&lt;b&gt;hola&lt;/b&gt;", h)
        self.assertNotIn("http", h)


class VentanaNativa(unittest.TestCase):
    """VentanaWebKit con módulos de mentira (MagicMock): se mira qué pide a GTK y a WebKit, sin abrir nada."""

    def setUp(self):
        self.padre = mock.MagicMock()           # un padre común: así se ve en qué orden se llama a GLib y a Gtk
        self.Gtk, self.WebKit2, self.GLib, self.Gdk = self.padre.Gtk, self.padre.WebKit2, self.padre.GLib, self.padre.Gdk
        self.Gtk.events_pending.return_value = False
        T = self.WebKit2.PolicyDecisionType
        T.NAVIGATION_ACTION, T.NEW_WINDOW_ACTION, T.RESPONSE = "nav", "nueva", "respuesta"
        self.WebKit2.NetworkError.CANCELLED = 302
        self.WebKit2.PolicyError.FRAME_LOAD_INTERRUPTED_BY_POLICY_CHANGE = 102
        self.servidor = ServidorApuntado()
        self.v = ventana.VentanaWebKit(self.servidor, self.Gtk, self.WebKit2, self.GLib, self.Gdk).montar()
        self.win = self.Gtk.Window.return_value
        self.vista = self.WebKit2.WebView.return_value

    def manejador(self, objeto, senal):
        for c in objeto.connect.call_args_list:
            if c.args[0] == senal:
                return c.args[1]
        self.fail(f"no se conecta {senal}")

    def test_nombre_antes_de_la_ventana_titulo_tamano_e_icono(self):
        nombres = [c[0] for c in self.padre.mock_calls]
        self.assertIn("GLib.set_prgname", nombres)
        self.assertLess(nombres.index("GLib.set_prgname"), nombres.index("Gtk.Window"),
                        "el nombre va antes de crear la ventana (si no, el escritorio no la junta con el lanzador)")
        self.GLib.set_prgname.assert_called_once_with("scripts-asix")
        self.Gdk.set_program_class.assert_called_once_with("scripts-asix")
        self.Gtk.Window.assert_called_once_with(title="Scripts ASIX")
        self.win.set_default_size.assert_called_once_with(1360, 860)
        self.win.set_size_request.assert_called_once_with(900, 600)
        self.win.set_icon_from_file.assert_called_once_with(str(RAIZ / "web" / "icono.svg"))
        self.vista.load_uri.assert_called_once_with("http://127.0.0.1:8765/")
        ajustes = self.vista.get_settings.return_value
        ajustes.set_javascript_can_access_clipboard.assert_called_once_with(True)
        ajustes.set_javascript_can_open_windows_automatically.assert_called_once_with(False)
        self.win.show_all.assert_called_once()

    def test_senales_conectadas(self):
        for senal in ("decide-policy", "create", "load-failed", "notify::title"):
            self.manejador(self.vista, senal)
        self.manejador(self.win, "delete-event")
        senales = sorted(c.args[1] for c in self.GLib.unix_signal_add.call_args_list)
        # SIGUSR1 es nuevo (R10): la segunda copia pide así que la ventana se ponga delante
        self.assertEqual(senales, sorted([ventana.signal.SIGTERM, ventana.signal.SIGINT, ventana.signal.SIGUSR1]))

    def test_r10_la_segunda_copia_la_pone_delante(self):
        presentar = [c.args[2] for c in self.GLib.unix_signal_add.call_args_list if c.args[1] == ventana.signal.SIGUSR1][0]
        self.assertTrue(presentar(), "sigue atendiendo la señal la próxima vez")
        self.win.present.assert_called_once()
        self.servidor.que = ""
        self.v.cerrar(preguntar=False)
        presentar()
        self.win.present.assert_called_once()                         # cerrándose, ya no se pone delante

    def test_el_titulo_lo_pone_la_pagina(self):
        self.vista.get_title.return_value = "Scripts ASIX · el Asistente"
        self.manejador(self.vista, "notify::title")(self.vista, None)
        self.win.set_title.assert_called_with("Scripts ASIX · el Asistente")
        self.vista.get_title.return_value = None
        self.v.cambia_titulo(self.vista, None)
        self.win.set_title.assert_called_with("Scripts ASIX")

    def _decision(self, uri):
        d = mock.MagicMock()
        d.get_navigation_action.return_value.get_request.return_value.get_uri.return_value = uri
        return d

    def test_navega_solo_por_la_app_y_no_abre_ventanas(self):
        decidir = self.manejador(self.vista, "decide-policy")
        fuera = self._decision("https://example.com/")
        self.assertTrue(decidir(self.vista, fuera, "nav"))
        fuera.ignore.assert_called_once()
        dentro = self._decision("http://127.0.0.1:8765/")
        self.assertFalse(decidir(self.vista, dentro, "nav"))
        dentro.ignore.assert_not_called()
        nueva = self._decision("http://127.0.0.1:8765/")
        self.assertTrue(decidir(self.vista, nueva, "nueva"))
        nueva.ignore.assert_called_once()
        self.assertIsNone(self.manejador(self.vista, "create")(self.vista, mock.MagicMock()))

    def test_descargas_no(self):
        d = mock.MagicMock()
        d.is_mime_type_supported.return_value = False
        self.assertTrue(self.v.decidir(self.vista, d, "respuesta"))
        d.ignore.assert_called_once()
        d2 = mock.MagicMock()
        d2.is_mime_type_supported.return_value = True
        self.assertFalse(self.v.decidir(self.vista, d2, "respuesta"))

    def test_si_la_app_no_carga_lo_dice_en_llano(self):
        fallo = self.manejador(self.vista, "load-failed")
        error = mock.MagicMock(domain="WebKitNetworkError", code=7)
        self.assertTrue(fallo(self.vista, None, "http://127.0.0.1:8765/", error))
        html_ = self.vista.load_alternate_html.call_args.args[0]
        self.assertIn("El servidor no responde. Cierra y vuelve a abrir.", html_)

    def test_lo_que_corta_la_politica_no_es_un_fallo(self):
        for error in (mock.MagicMock(domain="WebKitNetworkError", code=302),
                      mock.MagicMock(domain="WebKitPolicyError", code=102)):
            self.assertFalse(self.v.fallo_al_cargar(self.vista, None, "http://127.0.0.1:8765/", error))
        self.assertFalse(self.v.fallo_al_cargar(self.vista, None, "https://example.com/",
                                                mock.MagicMock(domain="WebKitNetworkError", code=7)))
        self.vista.load_alternate_html.assert_not_called()

    def test_cerrar_sin_trabajo_apaga_y_sale(self):
        cerrar = self.manejador(self.win, "delete-event")
        self.assertTrue(cerrar(self.win, None), "la ventana no se destruye sola: la quita cerrar()")
        self.assertEqual(self.servidor.pedido, ["ocupado", "apagar"])
        self.win.hide.assert_called_once()
        self.Gtk.main_quit.assert_called_once()

    def test_cerrar_con_tarea_y_seguir_aqui(self):
        self.servidor.que = "tarea"
        with mock.patch.object(self.v, "preguntar", return_value=False) as pregunta:
            self.v.al_cerrar_ventana(self.win, None)
        pregunta.assert_called_once_with("tarea")
        self.assertEqual(self.servidor.pedido, ["ocupado"])
        self.Gtk.main_quit.assert_not_called()
        self.win.hide.assert_not_called()

    def test_cerrar_con_tarea_y_parar(self):
        self.servidor.que = "tarea"
        with mock.patch.object(self.v, "preguntar", return_value=True):
            self.v.al_cerrar_ventana(self.win, None)
            self.v.al_cerrar_ventana(self.win, None)       # un segundo clic mientras se apaga no hace nada más
        self.assertEqual(self.servidor.pedido, ["ocupado", "apagar"])
        self.Gtk.main_quit.assert_called_once()

    def test_cerrar_a_mitad_de_instalar_la_ia_integrada_pregunta_antes(self):
        """Una instalación en curso (/api/ocupado dice «instalación») se trata como una práctica en marcha: se pregunta."""
        self.assertEqual(ventana.CERRAR_TITULO["instalación"], "Se está instalando la IA integrada")
        self.servidor.que = "instalación"
        with mock.patch.object(self.v, "preguntar", return_value=False) as pregunta:
            self.v.al_cerrar_ventana(self.win, None)
        pregunta.assert_called_once_with("instalación")
        self.assertEqual(self.servidor.pedido, ["ocupado"])
        self.Gtk.main_quit.assert_not_called()
        dialogo = self.Gtk.MessageDialog.return_value
        dialogo.run.return_value = 1
        self.assertFalse(self.v.preguntar("instalación"))
        self.assertEqual(self.Gtk.MessageDialog.call_args.kwargs["text"], "Se está instalando la IA integrada")

    def test_b4_cerrar_a_mitad_de_quitar_la_ia_integrada_no_dice_que_se_instala(self):
        self.servidor.que = "quitar"
        with mock.patch.object(self.v, "preguntar", return_value=False) as pregunta:
            self.v.al_cerrar_ventana(self.win, None)
        pregunta.assert_called_once_with("quitar")
        self.assertEqual(self.servidor.pedido, ["ocupado"])
        dialogo = self.Gtk.MessageDialog.return_value
        dialogo.run.return_value = 1
        self.assertFalse(self.v.preguntar("quitar"))
        self.assertEqual(self.Gtk.MessageDialog.call_args.kwargs["text"], "Se está quitando la IA integrada")

    def test_el_dialogo(self):
        dialogo = self.Gtk.MessageDialog.return_value
        dialogo.run.return_value = 2
        self.assertTrue(self.v.preguntar("tarea"))
        kw = self.Gtk.MessageDialog.call_args.kwargs
        self.assertEqual(kw["text"], "Hay una tarea en marcha")
        self.assertTrue(kw["modal"])
        dialogo.format_secondary_text.assert_called_once_with("Si cierras ahora, se para.")
        self.assertEqual([c.args for c in dialogo.add_button.call_args_list], [("Seguir aquí", 1), ("Parar y cerrar", 2)])
        dialogo.set_default_response.assert_called_once_with(1)        # Intro/Esc: lo seguro
        dialogo.destroy.assert_called_once()
        dialogo.run.return_value = 1
        self.assertFalse(self.v.preguntar("práctica"))
        self.assertEqual(self.Gtk.MessageDialog.call_args.kwargs["text"], "Hay una práctica en marcha")
        dialogo.run.return_value = -4                                   # cerrar el diálogo con la X
        self.assertFalse(self.v.preguntar("tarea"))

    def test_una_senal_cierra_sin_preguntar(self):
        self.servidor.que = "tarea"
        manejador = self.GLib.unix_signal_add.call_args_list[0].args[2]
        self.assertFalse(manejador())
        self.assertEqual(self.servidor.pedido, ["apagar"])
        self.Gtk.main_quit.assert_called_once()

    def test_sin_lector_de_svg_la_ventana_sale_igual(self):
        padre = mock.MagicMock()
        padre.Gtk.Window.return_value.set_icon_from_file.side_effect = Exception("sin lector de SVG")
        ventana.VentanaWebKit(ServidorApuntado(), padre.Gtk, padre.WebKit2, padre.GLib, padre.Gdk).montar()
        padre.WebKit2.WebView.return_value.load_uri.assert_called_once()


class Arranque(unittest.TestCase):
    def test_main_elige_y_abre(self):
        servidor = mock.MagicMock()
        servidor.arrancar.return_value = ""
        with mock.patch.object(ventana, "elegir", return_value=("chrome", "/opt/chrome")), \
             mock.patch.object(ventana, "Servidor", return_value=servidor), \
             mock.patch.object(ventana, "con_chrome", return_value=0) as chrome:
            self.assertEqual(ventana.main([]), 0)
        chrome.assert_called_once_with(servidor, "/opt/chrome", soltar=mock.ANY)     # (N1: suelta el cerrojo antes de avisar)
        self.assertTrue(callable(chrome.call_args.kwargs["soltar"]))

    def test_main_sin_servidor_avisa_y_sale_con_error(self):
        servidor = mock.MagicMock()
        servidor.arrancar.return_value = ventana.SIN_SERVIDOR
        with mock.patch.object(ventana, "elegir", return_value=("navegador", None)), \
             mock.patch.object(ventana, "Servidor", return_value=servidor), \
             mock.patch.object(ventana, "con_navegador") as nav, \
             mock.patch.object(ventana, "avisar") as avisar:
            self.assertEqual(ventana.main([]), 1)
        avisar.assert_called_once_with(ventana.SIN_SERVIDOR, None)
        nav.assert_not_called()


class Avisos(unittest.TestCase):
    """APP-3 y R10: los avisos se ven aunque no haya WebKit (desde el menú no hay terminal) y «ya está abierto» se cierra
    solo. Todo con dobles: ningún diálogo de verdad."""

    def test_sin_webkit_un_dialogo_con_solo_gtk(self):
        falso = gi_de_mentira(versiones=("3.0",))                  # GTK 3 sí, WebKit no
        with mock.patch.dict(os.environ, {"DISPLAY": ":99"}), mock.patch.dict(sys.modules, falso):
            mods = CARGAR_GTK()
        self.assertIsNotNone(mods)
        Gtk = falso["gi.repository"].Gtk
        Gtk.events_pending.return_value = False         # (un MagicMock diría siempre que sí: ver test_nunca_vueltas_sin_fin)
        self.assertIs(mods[0], Gtk)
        falso["gi.repository"].GLib.set_prgname.assert_called_with("scripts-asix")
        with mock.patch.dict(os.environ, {"DISPLAY": ":99"}), mock.patch.object(ventana, "cargar_gtk", return_value=mods), \
             mock.patch("sys.stderr", new_callable=io.StringIO):
            ventana.avisar("Hola")
        Gtk.MessageDialog.assert_called_once()
        self.assertEqual(Gtk.MessageDialog.call_args.kwargs["text"], "Hola")
        Gtk.MessageDialog.return_value.run.assert_called_once()
        with mock.patch.dict(os.environ, {"DISPLAY": ":99"}), mock.patch.dict(sys.modules, {"gi": None}):
            self.assertIsNone(CARGAR_GTK())
        sin_pantalla = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
        with mock.patch.dict(os.environ, sin_pantalla, clear=True), mock.patch.dict(sys.modules, falso):
            self.assertIsNone(CARGAR_GTK())

    def test_el_dialogo_se_cierra_solo(self):
        padre = mock.MagicMock()
        Gtk, GLib = padre.Gtk, padre.GLib
        Gtk.events_pending.return_value = False
        self.assertTrue(ventana._dialogo("Scripts ASIX ya está abierto.", (Gtk, None, GLib, None), segundos=4))
        segundos, cerrar = GLib.timeout_add_seconds.call_args.args
        self.assertEqual(segundos, 4)
        d = Gtk.MessageDialog.return_value
        self.assertFalse(cerrar(), "el temporizador no se repite")
        d.response.assert_called_once_with(Gtk.ResponseType.OK)
        d.destroy.assert_called_once()
        padre.reset_mock()
        ventana._dialogo("Un error\n\nlínea 1\nlínea 2", (Gtk, None, GLib, None))
        GLib.timeout_add_seconds.assert_not_called()                  # los errores se quedan hasta que se aceptan
        self.assertEqual(Gtk.MessageDialog.call_args.kwargs["text"], "Un error")
        Gtk.MessageDialog.return_value.format_secondary_text.assert_called_once_with("línea 1\nlínea 2")

    def test_nunca_vueltas_sin_fin_vaciando_eventos(self):
        # Antes: «while Gtk.events_pending(): Gtk.main_iteration()». Con un events_pending que siempre dice que sí (aquí,
        # un doble que sin tope apuntaría llamadas hasta agotar la memoria del PC) no acababa nunca.
        llamadas = []

        def siempre_si():
            llamadas.append(1)
            if len(llamadas) > 20000:
                raise AssertionError("vueltas sin fin vaciando los eventos de GTK")
            return True
        Gtk = mock.MagicMock()
        Gtk.events_pending.side_effect = siempre_si
        self.assertTrue(ventana._dialogo("Hola", (Gtk, None, mock.MagicMock(), None)))
        self.assertLessEqual(len(llamadas), ventana.TOPE_EVENTOS)
        self.assertEqual(Gtk.main_iteration.call_count, len(llamadas))
        Gtk.events_pending.side_effect = [True, True, False]           # lo normal: para en cuanto no queda nada
        Gtk.main_iteration.reset_mock()
        ventana.vaciar_eventos(Gtk)
        self.assertEqual(Gtk.main_iteration.call_count, 2)
        # y lo mismo al cerrar la ventana propia
        llamadas.clear()
        Gtk.events_pending.side_effect = siempre_si
        v = ventana.VentanaWebKit(ServidorApuntado(), Gtk, mock.MagicMock(), mock.MagicMock())
        v.ventana = mock.MagicMock()
        v.cerrar(preguntar=False)
        self.assertLessEqual(len(llamadas), ventana.TOPE_EVENTOS)
        Gtk.main_quit.assert_called_once()

    def test_sin_gtk_zenity_y_si_no_notify_send(self):
        corrido = []
        hay = {"zenity", "notify-send"}
        which = lambda n: f"/usr/bin/{n}" if n in hay else None      # noqa: E731
        correr = lambda orden, **k: corrido.append((orden, k))       # noqa: E731
        self.assertTrue(AVISO_PROGRAMA("Ya está abierto", 4, which=which, correr=correr))
        orden = corrido[-1][0]
        self.assertEqual(orden[:3], ["zenity", "--info", "--no-markup"])
        self.assertIn("--text=Ya está abierto", orden)
        self.assertIn("--timeout=4", orden)
        hay.discard("zenity")
        self.assertTrue(AVISO_PROGRAMA("Ya está abierto", 4, which=which, correr=correr))
        orden = corrido[-1][0]
        self.assertEqual(orden[0], "notify-send")
        self.assertEqual(orden[-2:], ["Scripts ASIX", "Ya está abierto"])
        self.assertIn("--expire-time=4000", orden)
        hay.clear()
        self.assertFalse(AVISO_PROGRAMA("x", which=which, correr=correr))
        self.assertEqual(len(corrido), 2)

    def test_avisar_baja_por_la_lista_y_sin_pantalla_solo_escribe(self):
        with mock.patch.dict(os.environ, {"DISPLAY": ":99"}), mock.patch.object(ventana, "cargar_gtk", return_value=None), \
             mock.patch.object(ventana, "_aviso_programa") as programa, mock.patch("sys.stderr", new_callable=io.StringIO) as e:
            ventana.avisar("El puerto 8765 lo usa otro programa", segundos=None)
        programa.assert_called_once_with("El puerto 8765 lo usa otro programa", None)
        self.assertIn("El puerto 8765", e.getvalue())
        sin_pantalla = {k: v for k, v in os.environ.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY")}
        with mock.patch.dict(os.environ, sin_pantalla, clear=True), mock.patch.object(ventana, "cargar_gtk") as gtk, \
             mock.patch.object(ventana, "_aviso_programa") as programa, mock.patch("sys.stderr", new_callable=io.StringIO):
            ventana.avisar("x")
        gtk.assert_not_called()
        programa.assert_not_called()


class PonerDelante(unittest.TestCase):
    """R10: la segunda copia pide a la primera que se ponga delante, sin riesgo de avisar a otro proceso."""

    def test_el_cerrojo_dice_quien_lo_tiene_y_el_sistema_lo_confirma(self):
        if not Path("/proc/locks").exists():
            self.skipTest("sin /proc/locks")
        antes = ventana.signal.getsignal(ventana.signal.SIGUSR1)
        self.addCleanup(ventana.signal.signal, ventana.signal.SIGUSR1, antes)
        f = ventana.cerrojo("webkit")
        try:
            self.assertEqual(ventana.signal.getsignal(ventana.signal.SIGUSR1), ventana.signal.SIG_IGN,
                             "un «ponte delante» antes de tener ventana no debe matar a la primera copia")
            self.assertEqual(ventana.dueno_del_cerrojo(), (os.getpid(), "webkit"))
        finally:
            f.close()
        self.assertIsNone(ventana.dueno_del_cerrojo(), "nadie tiene el cerrojo: no se avisa a nadie (aunque quede el pid)")

    def test_un_pid_que_no_tiene_el_cerrojo_no_vale(self):
        with tempfile.TemporaryDirectory() as tmp:
            lock = Path(tmp) / "ventana.lock"
            lock.write_text("4242 webkit\n")
            inodo = lock.stat().st_ino
            locks = Path(tmp) / "locks"
            locks.write_text(f"1: FLOCK  ADVISORY  WRITE 4242 fd:01:{inodo} 0 EOF\n")
            self.assertEqual(ventana.dueno_del_cerrojo(lock, locks), (4242, "webkit"))
            locks.write_text(f"1: FLOCK  ADVISORY  WRITE 999 fd:01:{inodo} 0 EOF\n2: POSIX  ADVISORY  WRITE 4242 fd:01:{inodo} 0 EOF\n")
            self.assertIsNone(ventana.dueno_del_cerrojo(lock, locks))
            locks.write_text("1: FLOCK  ADVISORY  WRITE 4242 fd:01:1 0 EOF\n")
            self.assertIsNone(ventana.dueno_del_cerrojo(lock, locks), "otro archivo")
            lock.write_text("basura")
            self.assertIsNone(ventana.dueno_del_cerrojo(lock, locks))

    def test_webkit_por_senal_chrome_por_wmctrl_navegador_nada(self):
        matado, corrido = [], []
        kw = dict(matar=lambda pid, sen: matado.append((pid, sen)), correr=lambda o, **k: corrido.append(o),
                  which=lambda n: "/usr/bin/wmctrl" if n == "wmctrl" else None)
        self.assertTrue(TRAER_DELANTE(dueno=lambda: (4242, "webkit"), **kw))
        self.assertEqual(matado, [(4242, ventana.signal.SIGUSR1)])
        self.assertTrue(TRAER_DELANTE(dueno=lambda: (4242, "chrome"), **kw))
        self.assertEqual(corrido, [["wmctrl", "-x", "-a", "scripts-asix"]])
        self.assertFalse(TRAER_DELANTE(dueno=lambda: (4242, "navegador"), **kw))
        self.assertFalse(TRAER_DELANTE(dueno=lambda: None, **kw))
        kw["which"] = lambda n: None
        self.assertFalse(TRAER_DELANTE(dueno=lambda: (4242, "chrome"), **kw))
        self.assertEqual((len(matado), len(corrido)), (1, 1))

        def falla(*_a, **_k):
            raise ProcessLookupError()
        self.assertFalse(TRAER_DELANTE(dueno=lambda: (4242, "webkit"), matar=falla))

    def test_main_con_ventana_propia_avisa_en_su_dialogo_que_se_cierra_solo(self):
        cogido = ventana.cerrojo()
        mods = ("Gtk", "WebKit2", "GLib", "Gdk")
        try:
            with mock.patch.object(ventana, "elegir", return_value=("webkit", mods)), \
                 mock.patch.object(ventana, "traer_delante") as delante, \
                 mock.patch.object(ventana, "avisar") as avisar:
                self.assertEqual(ventana.main([]), 0)
            delante.assert_called_once()
            avisar.assert_called_once_with(ventana.YA_ABIERTO, mods, segundos=4)
        finally:
            cogido.close()


class Lanzador(unittest.TestCase):
    def test_abrir_sh_va_a_su_carpeta_y_usa_el_python_del_sistema(self):
        if not os.path.exists("/usr/bin/python3"):
            self.skipTest("sin /usr/bin/python3")
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "app con espacio"
            app.mkdir()
            shutil.copy(RAIZ / "abrir.sh", app)
            # un ventana.py de mentira: solo cuenta desde dónde y con qué lo han lanzado
            (app / "ventana.py").write_text("import os, sys, json\nprint(json.dumps([os.getcwd(), sys.executable, sys.argv[1:]]))\n")
            enlace = Path(tmp) / "otro" / "abrir"
            enlace.parent.mkdir()
            enlace.symlink_to(app / "abrir.sh")
            for lanzar in (app / "abrir.sh", enlace):
                r = subprocess.run(["bash", str(lanzar), "uno", "dos tres"], cwd="/", capture_output=True, text=True,
                                   timeout=30)
                self.assertEqual(r.returncode, 0, r.stderr)
                cwd, exe, args = json.loads(r.stdout)
                self.assertEqual(Path(cwd).resolve(), app.resolve())
                self.assertEqual(exe, "/usr/bin/python3")
                self.assertEqual(args, ["uno", "dos tres"])

    def test_sintaxis_y_respaldo(self):
        texto = (RAIZ / "abrir.sh").read_text(encoding="utf-8")
        self.assertIn("exec /usr/bin/python3 ventana.py \"$@\"", texto)
        self.assertIn("exec python3 ventana.py \"$@\"", texto)
        self.assertNotIn(".venv/bin/python", texto, "la ventana va con el Python del sistema (el del .venv no tiene gi)")
        for guion in ("abrir.sh", "instalar.sh"):
            r = subprocess.run(["bash", "-n", str(RAIZ / guion)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)

    def test_ventana_compila_con_el_python_del_sistema(self):
        if not os.path.exists("/usr/bin/python3"):
            self.skipTest("sin /usr/bin/python3")
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run(["/usr/bin/python3", "-c", "import py_compile, sys; py_compile.compile(sys.argv[1], "
                                "cfile=sys.argv[2], doraise=True)", str(RAIZ / "ventana.py"), str(Path(tmp) / "v.pyc")],
                               capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)


class Instalador(unittest.TestCase):
    """instalar.sh entero en una carpeta temporal, con TODO de mentira: python3 dice ser 3.12, dpkg dice qué falta, sudo
    apunta lo que le piden y falla, el .venv ya «existe», y HOME es temporal. Así se prueba el paso 5 sin tocar el PC."""

    def _corre(self, faltan="", carpeta="app con espacio", timeout=None, python="exit 0"):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        app = tmp / carpeta
        (app / "web").mkdir(parents=True)
        shutil.copy(RAIZ / "instalar.sh", app)
        shutil.copy(RAIZ / "web" / "icono.svg", app / "web")
        (app / "abrir.sh").write_text("#!/bin/sh\n")
        (app / "requirements.txt").write_text("")
        falso = tmp / "bin"
        falso.mkdir()
        apuntes = tmp / "apuntes.txt"
        programas = {
            "python3": "echo 3.12",
            "VBoxManage": "echo 7.0.0r1",          # nunca el de verdad
            "apt-get": "exit 0",
            "dpkg": f'for p in {faltan or "ninguno-falta"}; do [ "$2" = "$p" ] && exit 1; done; exit 0',
            "sudo": f'echo "sudo $*" >> "{apuntes}"; exit 1',
            "update-desktop-database": f'echo "udd $*" >> "{apuntes}"',
            "gtk-update-icon-cache": f'echo "guic $*" >> "{apuntes}"',
        }
        if timeout is not None:                    # un «timeout» que dice qué le han pedido y sale con ese código
            programas["timeout"] = f'echo "timeout $*" >> "{apuntes}"; exit {timeout}'
        venv = app / ".venv" / "bin"
        venv.mkdir(parents=True)
        for carpeta, nombre, cuerpo in [(falso, n, c) for n, c in programas.items()] + \
                [(venv, "python", python), (venv, "pip", "exit 0")]:
            (carpeta / nombre).write_text(f"#!/bin/sh\n{cuerpo}\n")
            (carpeta / nombre).chmod(0o755)
        casa = tmp / "casa"
        casa.mkdir()
        env = {"PATH": f"{falso}:/usr/bin:/bin", "HOME": str(casa), "TMPDIR": str(tmp), "LANG": "C.UTF-8"}
        r = subprocess.run(["bash", str(app / "instalar.sh")], env=env, capture_output=True, text=True, timeout=60)
        notas = apuntes.read_text() if apuntes.exists() else ""
        return r, app, casa, notas

    def test_acceso_directo_con_los_campos_del_contrato_e_icono(self):
        r, app, casa, notas = self._corre()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        desk = (casa / ".local/share/applications/scripts-asix.desktop").read_text(encoding="utf-8")
        lineas = desk.splitlines()
        self.assertEqual(lineas[0], "[Desktop Entry]")
        campos = dict(linea.split("=", 1) for linea in lineas[1:] if "=" in linea)
        self.assertEqual(campos, {
            "Type": "Application", "Name": "Scripts ASIX",
            "Comment": "Pregunta dudas y haz prácticas en tus máquinas virtuales",
            "Exec": f'"{app}/abrir.sh"', "Icon": "scripts-asix", "Terminal": "false", "Categories": "Education;",
            "StartupWMClass": "scripts-asix"})
        icono = casa / ".local/share/icons/hicolor/scalable/apps/scripts-asix.svg"
        self.assertEqual(icono.read_bytes(), (RAIZ / "web" / "icono.svg").read_bytes())
        self.assertIn(f"udd {casa}/.local/share/applications", notas)
        self.assertIn(f"guic -f -t {casa}/.local/share/icons/hicolor", notas)
        self.assertNotIn("sudo", notas, "si no falta nada, no pide la contraseña")
        self.assertIn("git pull", r.stdout)

    def test_pide_webkit_y_pdftotext_y_si_no_puede_sigue(self):
        r, _, casa, notas = self._corre(faltan="gir1.2-webkit2-4.1 poppler-utils")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("sudo apt-get install -y gir1.2-webkit2-4.1 poppler-utils", notas)
        self.assertIn("se abrirá en Chrome o en el navegador", r.stdout)
        self.assertIn("5/5", r.stdout)
        self.assertTrue((casa / ".local/share/applications/scripts-asix.desktop").exists())

    def test_zstd_esta_en_la_lista_y_se_pide_si_falta(self):
        """zstd coloca el programa de la IA integrada; el instalador NO descarga la IA."""
        texto = (RAIZ / "instalar.sh").read_text(encoding="utf-8")
        lista = re.search(r'^PKGS="([^"]*)"', texto, re.M).group(1).split()
        self.assertIn("zstd", lista)
        r, _, _, notas = self._corre(faltan="zstd")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("sudo apt-get install -y zstd", notas)
        for descarga in ("ollama", "nemotron"):
            self.assertNotIn(descarga, texto.lower(), "el instalador no baja la IA")

    def test_b11_zstd_tiene_su_propio_aviso_y_no_se_mezcla_con_packet_tracer(self):
        """B-11: si fallaba zstd, el aviso decía «sin ellos no funciona Packet Tracer» y no que sin él no hay IA integrada."""
        ZSTD = "Sin él la aplicación no ofrece la IA integrada"
        PT = "Sin ellos no funciona la parte de Packet Tracer"
        r, *_ = self._corre(faltan="zstd")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(ZSTD, r.stdout)
        self.assertIn("zstd", r.stdout.split(ZSTD)[0].splitlines()[-1])
        self.assertNotIn("Packet Tracer", r.stdout)
        r, *_ = self._corre(faltan="wmctrl x11-utils")
        self.assertIn(PT, r.stdout)
        self.assertIn("wmctrl x11-utils", r.stdout)           # (el nombre, tal cual, en lo que sigue sin instalar)
        self.assertNotIn("zstd", r.stdout)
        self.assertNotIn(ZSTD, r.stdout)
        r, *_ = self._corre(faltan="wmctrl zstd")
        self.assertIn(PT, r.stdout)
        self.assertIn(ZSTD, r.stdout)
        # guarda: si no falta nada, ningún aviso de esos
        r, *_ = self._corre()
        for aviso in (PT, ZSTD, "Siguen sin instalar", "Sigue sin instalar"):
            self.assertNotIn(aviso, r.stdout)

    def test_el_final_nombra_las_dos_salidas(self):
        r, *_ = self._corre()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("clave gratuita de Gemini o de NVIDIA", r.stdout)
        self.assertIn("instala la IA integrada desde Ajustes, sin clave", r.stdout)

    def test_bash_n_pasa(self):
        r = subprocess.run(["bash", "-n", str(RAIZ / "instalar.sh")], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_los_paquetes_de_siempre_siguen_aparte(self):
        r, _, _, notas = self._corre(faltan="wmctrl")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("sudo apt-get install -y wmctrl", notas)
        self.assertNotIn("gir1.2-webkit2-4.1", notas)

    def test_app2_solo_pruebas_rapidas_y_un_corte_por_tiempo_no_es_un_fallo(self):
        r, app, _, notas = self._corre(timeout=124)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("no es un fallo", r.stdout)
        self.assertNotIn("Alguna prueba", r.stdout)
        orden = [x for x in notas.splitlines() if x.startswith("timeout ")]
        self.assertEqual(len(orden), 1, notas)
        partes = orden[0].split()
        self.assertEqual(partes[1:5], ["180", ".venv/bin/python", "-m", "unittest"])
        modulos = partes[5:]
        self.assertNotIn("tests", modulos, "la batería entera (más de 5 minutos) ya no se pasa al instalar")
        self.assertIn("tests_ventana", modulos)
        for m in modulos:
            self.assertTrue((RAIZ / f"{m}.py").exists(), m)

    def test_app2_si_falla_una_prueba_rapida_lo_dice(self):
        r, _, _, _ = self._corre(python="exit 1")
        self.assertIn("Alguna prueba rápida falla", r.stdout)
        self.assertNotIn("no es un fallo", r.stdout)
        r, _, _, _ = self._corre(python="exit 0")
        self.assertIn("Las pruebas rápidas pasan", r.stdout)

    def test_app9_lanzador_con_por_ciento_comillas_y_simbolos_en_la_ruta(self):
        for carpeta in ("Mis prácticas 100%", 'curso "23-24"', "a$HOME`b`\\c d'e"):
            r, app, casa, _ = self._corre(carpeta=carpeta)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            desk = casa / ".local/share/applications/scripts-asix.desktop"
            exec_ = [x for x in desk.read_text(encoding="utf-8").splitlines() if x.startswith("Exec=")][0][5:]
            self.assertEqual(exec_desktop(exec_), [str(app / "abrir.sh")], (carpeta, exec_))
            validar = shutil.which("desktop-file-validate")
            if validar:
                v = subprocess.run([validar, str(desk)], capture_output=True, text=True)
                self.assertNotIn("error", (v.stdout + v.stderr).lower(), (carpeta, v.stdout + v.stderr))


def exec_desktop(valor):
    """Lee la línea Exec de un .desktop como el escritorio (especificación de freedesktop): primero las barras del texto
    (\\s \\n \\t \\r \\\\), luego los códigos con % (%% es un %, cualquier otro no vale aquí) y luego las comillas (dentro,
    \\ antes de " ` $ \\ deja ese carácter). Devuelve la lista de argumentos."""
    texto, i = "", 0
    while i < len(valor):
        c = valor[i]
        if c == "\\" and i + 1 < len(valor):
            texto += {"s": " ", "n": "\n", "t": "\t", "r": "\r", "\\": "\\"}.get(valor[i + 1], "\\" + valor[i + 1])
            i += 2
            continue
        texto += c
        i += 1
    sin_codigos, i = "", 0
    while i < len(texto):
        if texto[i] == "%":
            if texto[i + 1:i + 2] != "%":
                raise ValueError(f"código de campo no válido: {texto[i:i + 2]!r}")
            sin_codigos += "%"
            i += 2
            continue
        sin_codigos += texto[i]
        i += 1
    args, actual, dentro, i, hay = [], "", False, 0, False
    while i < len(sin_codigos):
        c = sin_codigos[i]
        if dentro:
            if c == "\\" and sin_codigos[i + 1:i + 2] in ('"', "`", "$", "\\"):
                actual += sin_codigos[i + 1]
                i += 2
                continue
            if c in "`$":
                raise ValueError(f"{c!r} sin escapar dentro de las comillas")
            if c == '"':
                dentro = False
            else:
                actual += c
        elif c == '"':
            dentro, hay = True, True
        elif c == " ":
            if actual or hay:
                args.append(actual)
            actual, hay = "", False
        else:
            actual += c
        i += 1
    if dentro:
        raise ValueError("comillas sin cerrar")
    if actual or hay:
        args.append(actual)
    return args


class Icono(unittest.TestCase):
    def test_el_dibujo_es_el_del_diseno(self):
        texto = (RAIZ / "web" / "icono.svg").read_text(encoding="utf-8")
        raiz = ET.fromstring(texto)
        self.assertEqual(raiz.tag, "{http://www.w3.org/2000/svg}svg")
        self.assertEqual(raiz.get("viewBox"), "0 0 64 64")
        for color in ("#0d7a72", "#0f1c21", "#5fe0d2", "#f5b83d", "#ffffff"):
            self.assertIn(color, texto)
        etiquetas = {e.tag.split("}")[1] for e in raiz.iter()}
        self.assertFalse(etiquetas & {"script", "text", "image", "foreignObject", "a", "use", "style"}, etiquetas)
        for a in ("onload", "onclick", "href", "style="):
            self.assertNotIn(a, texto)
        self.assertEqual(texto.count("http"), 1, "solo el espacio de nombres del SVG: ninguna dirección externa")
        for prohibido in ("Claude", "Anthropic", "Cowork", "#c4572f", "#e07a52", "#f6f4ef"):
            self.assertNotIn(prohibido, texto)


class Readme(unittest.TestCase):
    def test_el_asistente_va_arriba_y_se_explica_como_actualizar(self):
        readme = (RAIZ / "README.md").read_text(encoding="utf-8")
        self.assertLess(readme.index("## El Asistente"), readme.index("## Instalar"))
        for frase in ("git pull", "bash instalar.sh", "aistudio.google.com/apikey", "build.nvidia.com", "./abrir.sh",
                      "SCRIPTS_ASIX_VENTANA"):
            self.assertIn(frase, readme)
        self.assertIn("sin probar", readme.lower())
        for frase in ("ya se ve", "Python 3.10 o más nuevo", "Claude Cowork"):
            self.assertNotIn(frase, readme)

    def test_la_ia_integrada_esta_contada_y_sin_promesas(self):
        readme = (RAIZ / "README.md").read_text(encoding="utf-8")
        self.assertIn("### La IA integrada (sin clave)", readme)
        tramo = readme.split("### La IA integrada (sin clave)", 1)[1].split("\n### ", 1)[0]
        for frase in ("Nemotron 3.5 Bolt", "Ollama", "Ajustes → IA integrada → Instalar", "5,6 GB", "6,7 GB", "4 GB de memoria",
                      "No hace falta clave ni cuenta",
                      "no gasta cupo", "nada de lo que escribes sale de tu PC", "gráfica NVIDIA", "menos de 8 GB",
                      "un solo portátil", "no arrancan solas", "No ve imágenes",
                      "sigue necesitando una clave", "Quitar", "SCRIPTS_ASIX_IA_DONDE=procesador"):
            self.assertIn(frase, tramo)
        for promesa in ("igual de buena", "perfecta", "sin errores", "como las de pago", "siempre acierta"):
            self.assertNotIn(promesa, tramo.lower())
        # solo cifras de GB/segundos que están en el contrato: nada de GB sueltos inventados
        # (el dueño dio como únicas cifras medidas: 6,7 GB en disco, 5,6 GB de descarga y unos 4 GB de memoria; ni 4,0 ni 1,8 ni
        # 4,3-4,6 ni tiempos en segundos)
        permitidas = {"5,6", "6,7", "4", "8"}
        for n in re.findall(r"(\d+(?:,\d+)?) GB", tramo):
            self.assertIn(n, permitidas, n)
        self.assertNotRegex(tramo, r"\d+ (segundos|minutos)", "ningún tiempo medido que no esté en la lista")
        # y los sitios que decían «clave sí o sí» cuentan las dos salidas
        self.assertIn("instalar la IA integrada", readme.split("### Qué necesita", 1)[1].split("\n### ", 1)[0])
        self.assertIn("o instalar la IA integrada", readme.split("## Qué necesitas", 1)[1])
        self.assertNotIn("Para el Asistente: una clave gratuita de Gemini o de NVIDIA (ver arriba).", readme)

    def test_la_ia_integrada_dice_lo_que_hace_bien_y_lo_que_no(self):
        """Honradez: contestar y mirar datos, bien; prácticas largas, se deja órdenes (por eso no arrancan solas)."""
        readme = (RAIZ / "README.md").read_text(encoding="utf-8")
        tramo = readme.split("### La IA integrada (sin clave)", 1)[1].split("\n### ", 1)[0]
        for frase in ("Qué hace bien y qué no", "contestar preguntas", "mirar datos en una máquina", "tareas sencillas",
                      "las prácticas largas", "se deja órdenes", "Revisa lo que escribe", "revises el código",
                      "contesta una pregunta corta en pocos segundos", "Solo con el procesador va más lenta"):
            self.assertIn(frase, tramo)

    def test_packet_tracer_dice_que_version_que_toca_y_que_no_sale_ninguna_imagen(self):
        readme = (RAIZ / "README.md").read_text(encoding="utf-8")
        tramo = readme.split("## Packet Tracer", 1)[1].split("\n## ", 1)[0]
        for frase in ("Packet Tracer 9", "te pide permiso la primera vez", "solo toca las ventanas de Packet Tracer",
                      "Ninguna imagen de la pantalla sale hacia la IA", "el texto leído de esa ventana"):
            self.assertIn(frase, tramo)

    def test_app7_actualizar_empieza_por_cerrar_la_aplicacion(self):
        readme = (RAIZ / "README.md").read_text(encoding="utf-8")
        tramo = readme.split("## Actualizar", 1)[1].split("\n## ", 1)[0]
        self.assertLess(tramo.index("Cierra la aplicación"), tramo.index("git pull"))
        self.assertIn("cierra la aplicación,  git pull", (RAIZ / "instalar.sh").read_text(encoding="utf-8"))

    def test_app6_la_copia_aparte_aparta_tambien_tus_datos_y_la_memoria(self):
        readme = (RAIZ / "README.md").read_text(encoding="utf-8")
        ejemplo = [x for x in readme.splitlines() if x.startswith("SCRIPTS_ASIX_DATA=/tmp/sa-prueba")]
        self.assertEqual(len(ejemplo), 1)
        for var in ("SCRIPTS_ASIX_OUT=/tmp/sa-prueba/", "SCRIPTS_ASIX_IA=/tmp/sa-prueba/", "SCRIPTS_ASIX_CONF=/tmp/sa-prueba/",
                    "SCRIPTS_ASIX_MEM=/tmp/sa-prueba/", "SCRIPTS_ASIX_PORT=8766"):
            self.assertIn(var, ejemplo[0])
        # y que esas variables son las que leen de verdad core.py y fleet.py (si cambian, el README miente)
        for archivo, var in (("core.py", "SCRIPTS_ASIX_CONF"), ("core.py", "SCRIPTS_ASIX_MEM"), ("fleet.py", "SCRIPTS_ASIX_MEM")):
            self.assertIn(f'os.environ.get("{var}"', (RAIZ / archivo).read_text(encoding="utf-8"), archivo)

    def test_x5_cifras_sin_medir_y_lo_nuevo_que_nota_el_alumno(self):
        readme = (RAIZ / "README.md").read_text(encoding="utf-8")
        self.assertIn("sin medir", readme)
        self.assertIn("bench_asistente.py", readme)
        self.assertIn("No hay ninguna cifra publicada", readme)
        self.assertNotRegex(readme, r"\d+ ?%\s+de (JSON|aciertos|respuestas)", "ninguna cifra de modelos inventada")
        for frase in ("Hecho, con N pasos sin comprobar", "Terminada, con N pasos sin comprobar",
                      "Parado por ti en el paso N de M", "Seguir desde el paso N", "Olvidar esta tarea",
                      "No lo he hecho (dijiste que no)"):
            self.assertIn(frase, readme)

    def test_lo_que_promete_el_readme_de_la_ventana(self):
        readme = (RAIZ / "README.md").read_text(encoding="utf-8")
        self.assertIn("En Google Chrome no puede preguntarte antes de cerrar", readme)       # APP-1
        self.assertIn("pruebas rápidas", readme)                                             # APP-2
        self.assertNotIn("ejecuta `./abrir.sh` para ver el mensaje", readme)                  # APP-4
        self.assertIn("servidor.log", readme)
        self.assertIn("lo usa otro programa", readme)

    @staticmethod
    def _parrafo_chrome(readme):
        inicio = readme.index("En Google Chrome no puede preguntarte antes de cerrar")
        return readme[inicio:readme.index("\n## ", inicio)]

    def test_n1_el_readme_no_promete_que_se_cierra_pase_lo_que_pase(self):
        """N1: lo que espera al alumno no acaba solo. El README ya no dice que «sigue hasta acabar» y «se cierra sola
        después» sin más: dice qué pasa si te está esperando y que Ctrl+C para y cierra."""
        readme = (RAIZ / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("se cierra sola después", readme)
        self.assertNotIn("sigue hasta acabar", readme)
        parrafo = self._parrafo_chrome(readme)
        for frase in ("te está esperando", "sin ti no puede seguir", "Vuelve a abrir la aplicación para contestar",
                      "se para sola y la aplicación se cierra", "lo hecho hasta ahí queda guardado",
                      "Lo mismo si te pide algo más tarde", "Ctrl+C"):
            self.assertIn(frase, parrafo)

    def test_n1_los_minutos_del_readme_son_los_del_servidor(self):
        """Lo que promete el README al cerrar Chrome lo hace el servidor (ya no se salta nunca):
        - si dice que «se para sola» o da minutos, server.py tiene ESPERA_ALUMNO (lo que llega a la ventana en
          «espera_alumno») y los minutos son esos;
        - como lo promete también para «Empezar» y para lo que pida «más tarde» una tarea, server.py tiene que decir que
          vigila lo que espera el Asistente («vigila_tarea»: True). Sin eso la ventana no lo promete (NUEVO-D2-r1-2) y el
          README mentiría."""
        servidor = (RAIZ / "server.py").read_text(encoding="utf-8")
        valor = None
        for nodo in ast.parse(servidor).body:
            if isinstance(nodo, ast.Assign) and any(getattr(t, "id", "") == "ESPERA_ALUMNO" for t in nodo.targets):
                valor = ast.literal_eval(nodo.value)
        parrafo = self._parrafo_chrome((RAIZ / "README.md").read_text(encoding="utf-8"))
        minutos = re.findall(r"(\d+) minutos?", parrafo)
        if "se para sola" not in parrafo and not minutos:
            return                                   # no promete que se pare: nada que el servidor tenga que cumplir
        self.assertIsNotNone(valor, "el README promete que se para sola y server.py no tiene ESPERA_ALUMNO")
        self.assertIn(f"Si no vuelves en {ventana.en_minutos(valor)}", parrafo)
        self.assertEqual(set(minutos), {str(max(1, round(valor / 60)))}, minutos)
        if "Empezar" in parrafo or "más tarde" in parrafo:
            self.assertRegex(servidor, r'"vigila_tarea":\s*True',
                             "el README lo promete para «Empezar» y lo que pida más tarde una tarea, y server.py no dice "
                             "que vigile lo que espera el Asistente")


class ContratoConElServidor(unittest.TestCase):
    """La ventana lee lo que escriben otras zonas (NUEVO-D2-r1-2). Si cambian los nombres, la ventana dejaría de ver que una
    tarea espera «Empezar» sin que nada fallara: estas pruebas lo dicen. Se leen los archivos, sin importarlos."""

    @staticmethod
    def _fuente(nombre):
        return (RAIZ / nombre).read_text(encoding="utf-8")

    @staticmethod
    def _funcion(fuente, nombre):
        arbol = ast.parse(fuente)
        for nodo in ast.walk(arbol):
            if isinstance(nodo, ast.FunctionDef) and nodo.name == nombre:
                return nodo, ast.get_source_segment(fuente, nodo)
        raise AssertionError(f"no está la función {nombre}")

    def test_el_id_de_conversacion_tiene_la_misma_forma(self):
        m = re.search(r'^ID = re\.compile\(r"([^"]+)"\)', self._fuente("conversaciones.py"), re.M)
        self.assertIsNotNone(m)
        self.assertEqual(ventana.ID_CONVERSACION.pattern, m.group(1))

    def test_la_cuenta_atras_es_como_la_lee_la_ventana(self):
        """herramientas.cuenta_atras emite «cuenta-<id de la tarea>» con modo «clic»/«auto» y estado «contando»…"""
        nodo, _ = self._funcion(self._fuente("herramientas.py"), "cuenta_atras")
        textos = {n.value for n in ast.walk(nodo) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        for t in ("contando", "clic", "auto", "empezada", "parada", "cambiar", "cuenta"):
            self.assertIn(t, textos)
        fstrings = [n for n in ast.walk(nodo) if isinstance(n, ast.JoinedStr)]
        self.assertTrue(any(isinstance(f.values[0], ast.Constant) and f.values[0].value == "cuenta-" for f in fstrings),
                        "el id de la cuenta ya no es «cuenta-<tarea>»")

    def test_las_rutas_que_mira_la_ventana(self):
        """…se guarda en «mensajes» de la conversación (sustituyendo por id), y el servidor da agente.ocupado() en
        /api/asistente/estado y la conversación en /api/asistente/conversacion."""
        servidor = self._fuente("server.py")
        self.assertRegex(servidor, r'path == "/api/asistente/estado":\s*\n\s*return self\.send\(200, \{[^\n]*"ocupado": '
                                   r'agente\.ocupado\(\)')
        self.assertRegex(servidor, r'path == "/api/asistente/conversacion":[\s\S]{0,300}\{"conv": conversaciones\.cargar\(')
        self.assertIn('setdefault("mensajes"', self._fuente("conversaciones.py"))
        _, ocupado = self._funcion(self._fuente("agente.py"), "ocupado")
        for clave in ('"conv"', '"tarea"'):
            self.assertIn(clave, ocupado)

    def test_si_el_servidor_dice_que_vigila_la_tarea_lo_vigila_de_verdad(self):
        """La ventana se fía de «vigila_tarea» y de «esperando» para prometer los minutos. Si server.py los da, su
        «esperando» mira lo que espera el Asistente y su vigilante usa esa misma cuenta."""
        servidor = self._fuente("server.py")
        if not re.search(r'"vigila_tarea":\s*True', servidor):
            self.assertNotRegex(servidor, r'"vigila_tarea"', "«vigila_tarea» solo puede ser True o no estar")
            return
        _, esperando = self._funcion(servidor, "esperando_ahora")
        self.assertTrue("espera_al_alumno" in esperando or '"esperando"' in esperando, esperando)
        self.assertRegex(servidor, r'"esperando": bool\(que\) and esperando_ahora\(\)')
        _, vigilante = self._funcion(servidor, "parar_si_nadie_contesta")
        self.assertIn("esperando_ahora()", vigilante)


if __name__ == "__main__":
    unittest.main()
