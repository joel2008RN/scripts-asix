import testkit  # noqa: F401
import base64
import io
import json
import os
import re
import shutil
import socket
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock


def _doble(nombre):
    """Mientras otra zona no entrega su módulo, uno mínimo para poder importar server (las pruebas ponen sus dobles encima)."""
    m = types.ModuleType(nombre)
    if nombre == "peligro":
        claves = re.compile(r"AIza[0-9A-Za-z_\-]{30,}|nvapi-[A-Za-z0-9_\-]{20,}|sk-[A-Za-z0-9_\-]{20,}")
        clave = re.compile(r"""\b(contrase(?:ñ|n)a|contrasenya|password|passwd|clau|clave)\b\s*(?:es|és|era|:|=)\s*["'«]?([^\s"'»]{3,})""",
                           re.I)
        m.quitar_claves = lambda t: claves.sub("(clave quitada)", t or "")
        m.quitar_contrasenas = lambda t: clave.sub(lambda x: x.group(0)[: x.start(2) - x.start(0)] + "(contraseña quitada)", t or "")
    elif nombre == "motores":
        m.SERVICIOS = ("gemini", "nvidia")
    elif nombre == "agente":
        m.iniciar = lambda puesto: None
        m.ocupado = lambda: {"conv": None, "tarea": None, "practica": False}
    return m


for _nombre in ("peligro", "motores", "agente"):
    try:
        __import__(_nombre)
    except ModuleNotFoundError as e:
        if e.name != _nombre:
            raise
        sys.modules[_nombre] = _doble(_nombre)

import conversaciones  # noqa: E402
import server  # noqa: E402
import ventana  # noqa: E402
from conversaciones import CANAL  # noqa: E402

try:                       # el peligro.py de verdad si ya está relleno; si aún es la cara, el doble
    sys.modules["peligro"].quitar_claves("x")
    sys.modules["peligro"].quitar_contrasenas("x")
    PELIGRO = sys.modules["peligro"]
except (AttributeError, NotImplementedError):
    PELIGRO = _doble("peligro")

CLAVE = "nvapi-" + "PRUEBAclavedeprueba0123456789"      # inventada, con forma de clave de NVIDIA
OCUPADO = "Ya estoy con otra tarea. Espera a que acabe o pulsa «Parar»."


class AgenteFalso:
    """Lo que server.py usa de agente.py (CONTRATOS §B). `enviar` lanza un turno en un hilo que emite `guion` por el CANAL."""

    def __init__(self):
        self.llamadas, self.conv, self.pausa, self.soltar = [], None, 0.0, None
        self.guion = [{"tipo": "pensando", "texto": "Pensando…"}, {"tipo": "fin_turno", "estado_tarea": None}]

    def iniciar(self, puesto):
        self.llamadas.append(("iniciar", puesto))

    def ocupado(self):
        return {"conv": self.conv, "tarea": "3c4d5e6f7a8b" if self.conv else None, "practica": False}

    def enviar(self, cid, texto, modo, adjuntos):
        self.llamadas.append(("enviar", cid, texto, modo, adjuntos))
        if self.conv:
            raise conversaciones.Ocupado(OCUPADO)
        if not texto and not adjuntos:
            raise ValueError("Escribe algo o adjunta un archivo.")
        self.conv = cid
        threading.Thread(target=self._turno, args=(cid,), daemon=True).start()
        return {"turno": "9a8b7c6d5e4f"}

    def _turno(self, cid):
        for ev in self.guion:
            if ev["tipo"] == "fin_turno" and self.soltar is not None:
                self.soltar.wait(10)
            time.sleep(self.pausa)
            CANAL.emitir(cid, ev)
        self.conv = None

    def cuenta(self, cid, accion):
        self.llamadas.append(("cuenta", cid, accion))
        raise ValueError("No hay ninguna cuenta atrás.")

    def confirmar(self, cid, si):
        self.llamadas.append(("confirmar", cid, si))

    def reintentar(self, cid, desde):
        self.llamadas.append(("reintentar", cid, desde))
        if desde > 9:
            raise ValueError("No se puede reintentar desde ese paso.")
        return {"turno": "1a2b3c4d5e6f"}

    def parar(self):
        self.llamadas.append(("parar",))


class MotoresFalso:
    """Lo que server.py usa de motores.py (CONTRATOS §A), sin red ni archivo de claves."""
    SERVICIOS = ("gemini", "nvidia")

    def __init__(self, suelta=False):
        self.claves, self.on, self.preferido, self.suelta = {}, {}, "nvidia", suelta

    def estado(self):
        def uno(s):
            k = self.claves.get(s, "")
            return {"puesta": bool(k), "final": (k if self.suelta else "…" + k[-4:]) if k else "", "usar": self.on.get(s, bool(k)),
                    "listo": bool(k), "por_que": "" if k else "Sin clave."}
        return {"roto": False, "hay_motor": bool(self.claves), "preferido": self.preferido, "en_uso": next(iter(self.claves), ""),
                "servicios": {s: uno(s) for s in self.SERVICIOS}, "uso": {"hoy": 312, "tope": 1500}}

    def guardar_clave(self, s, clave):
        clave = clave.strip()
        if not 20 <= len(clave) <= 200:
            return {"ok": False, "aviso": "La clave tiene que tener entre 20 y 200 letras."}
        self.claves[s] = clave
        rara = s == "nvidia" and not clave.startswith("nvapi-")
        return {"ok": True, "aviso": "Las claves de NVIDIA suelen empezar por nvapi-" if rara else ""}

    def usar(self, s, on):
        self.on[s] = on

    def quitar_clave(self, s):
        self.claves.pop(s, None)

    def poner_preferido(self, s):
        self.preferido = s

    def probar(self, s):
        if s not in self.SERVICIOS:
            raise ValueError("servicio desconocido")
        return {"ok": True, "segundos": 1.8, "modelo": "gemini-3.8-flash", "por_que": ""}


def png():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (32, 20), (13, 122, 114)).save(buf, "PNG")
    return buf.getvalue()


class RunQuieto:
    def __init__(self, doc=None, status="running"):
        self.doc, self.status, self.paradas = doc or {"id": "5e6f7a8b9c0d"}, status, 0

    def stop(self):
        self.paradas += 1
        self.status = "stopped"


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.saved = (server.DATA, server.DOCS, server.OUT, server.PORT, server.RUN)
        cls.running, server.vmlib.running_vms = server.vmlib.running_vms, (lambda: [])
        server.DATA, server.DOCS, server.OUT, server.RUN = Path(cls.tmp), Path(cls.tmp) / "practiques", Path(cls.tmp) / "out", None
        server.DOCS.mkdir(parents=True)
        server.OUT.mkdir(parents=True)
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        server.PORT = cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        server.DATA, server.DOCS, server.OUT, server.PORT, server.RUN = cls.saved
        server.vmlib.running_vms = cls.running
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.agente, self.motores, self.abiertos = AgenteFalso(), MotoresFalso(), []
        for nombre, valor in (("agente", self.agente), ("motores", self.motores)):
            p = mock.patch.object(server, nombre, valor)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(server, "abrir_externo", lambda d: self.abiertos.append(str(d)))
        p.start()
        self.addCleanup(p.stop)
        for modulo in (server, conversaciones):
            self.enterContext(mock.patch.object(modulo, "peligro", PELIGRO))
        server.RUN = None
        self.addCleanup(setattr, server, "RUN", None)
        server.ADIOS = False                    # (N1) ninguna prueba hereda el adiós de otra
        self.addCleanup(setattr, server, "ADIOS", False)
        server._PARADA_HASTA = None             # ni el tope de la espera al cerrar de otra prueba (cada una es un cierre)
        self.addCleanup(setattr, server, "_PARADA_HASTA", None)
        datos = Path(self.tmp) / "datos" / self.id().rsplit(".", 1)[-1]      # cada prueba con sus conversaciones
        p = mock.patch.dict(os.environ, {"SCRIPTS_ASIX_DATA": str(datos)})
        p.start()
        self.addCleanup(p.stop)

    def call(self, path, body=None, token=True, headers=None, raw=None):
        """(código, respuesta, cabeceras): JSON ya leído, o los bytes si no es JSON."""
        h = {"X-Token": server.TOKEN} if token else {}
        h.update(headers or {})
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", headers=h)
        if body is not None or raw is not None:
            req.data, req.method = raw if raw is not None else json.dumps(body).encode(), "POST"
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                code, data, hs = r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            code, data, hs = e.code, e.read(), e.headers
        return code, (json.loads(data) if "json" in hs.get("Content-Type", "") and data else data), hs

    def conv(self):
        code, r, _ = self.call("/api/asistente/nueva", {})
        self.assertEqual(code, 200)
        return r["id"]

    def crudo(self, peticion, hasta_cierre=True, espera=10):
        """Una petición escrita a mano por un enchufe de verdad. Devuelve (cabecera, [(momento, línea)]) con la hora de
        llegada de cada línea del cuerpo: así se ve si llegan de una en una o todas de golpe."""
        s = socket.create_connection(("127.0.0.1", self.port), timeout=espera)
        s.sendall(peticion.encode())
        buf, cabecera, lineas, t0 = b"", None, [], time.monotonic()
        try:
            while True:
                trozo = s.recv(65536)
                if not trozo:
                    break
                buf += trozo
                if cabecera is None and b"\r\n\r\n" in buf:
                    cabecera, buf = buf.split(b"\r\n\r\n", 1)
                    cabecera = cabecera.decode("latin-1")
                while cabecera is not None and b"\n" in buf:
                    linea, buf = buf.split(b"\n", 1)
                    lineas.append((time.monotonic() - t0, linea.decode("utf-8")))
                if not hasta_cierre and cabecera is not None:
                    break
        finally:
            s.close()
        if buf.strip():
            lineas.append((time.monotonic() - t0, buf.decode("utf-8")))
        return cabecera, lineas

    def get_eventos(self, cid, desde, extra=""):
        return self.crudo(f"GET /api/asistente/eventos?conv={cid}&desde={desde} HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n"
                          f"X-Token: {server.TOKEN}\r\n{extra}\r\n")


class Seguridad(Base):
    def test_host_malo(self):
        for ruta in ("/api/asistente/estado", "/", "/asistente.js"):
            self.assertEqual(self.call(ruta, headers={"Host": "otro.com"})[0], 403, ruta)
        self.assertEqual(self.call("/api/asistente/nueva", {}, headers={"Host": f"evil.com:{self.port}"})[0], 403)

    def test_get_de_la_propia_web_sin_origin_vale(self):
        code, r, _ = self.call("/api/asistente/estado")
        self.assertEqual(code, 200)
        self.assertEqual(r["uso"], {"hoy": 312, "tope": 1500})
        for origen in (f"http://127.0.0.1:{self.port}", f"http://localhost:{self.port}"):
            self.assertEqual(self.call("/api/asistente/estado", headers={"Origin": origen})[0], 200, origen)
        self.assertEqual(self.call("/api/asistente/estado", headers={"Host": f"localhost:{self.port}"})[0], 200)

    def test_origin_ajeno_no_pasa(self):
        for origen in ("http://evil.com", f"http://127.0.0.1:{self.port + 1}", "null", f"https://127.0.0.1:{self.port}",
                       f"http://127.0.0.1:{self.port}.evil.com"):
            self.assertEqual(self.call("/api/asistente/estado", headers={"Origin": origen})[0], 403, origen)
            code, r, _ = self.call("/api/asistente/nueva", {}, headers={"Origin": origen})
            self.assertEqual((code, r), (403, {"error": "no permitido"}), origen)
        self.assertEqual(conversaciones.lista(), [])           # ninguna se ha creado

    def test_sec_fetch_site(self):
        for sitio in ("cross-site", "same-site"):
            self.assertEqual(self.call("/api/asistente/nueva", {}, headers={"Sec-Fetch-Site": sitio})[0], 403, sitio)
            self.assertEqual(self.call("/api/asistente/estado", headers={"Sec-Fetch-Site": sitio})[0], 403, sitio)
        for sitio in ("same-origin", "none"):
            self.assertEqual(self.call("/api/asistente/nueva", {}, headers={"Sec-Fetch-Site": sitio})[0], 200, sitio)

    def test_sin_testigo_no_pasa(self):
        self.assertEqual(self.call("/api/asistente/nueva", {}, token=False)[0], 403)
        self.assertEqual(self.call("/api/asistente/nueva", {}, token=False, headers={"X-Token": "otro"})[0], 403)
        self.assertEqual(self.call("/api/asistente/conversaciones", token=False)[0], 403)
        # un testigo con letras raras tampoco tumba el servidor
        cab, _ = self.crudo(f"POST /api/asistente/parar HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nX-Token: ñandú€\r\n"
                            "Content-Length: 2\r\nConnection: close\r\n\r\n{}")
        self.assertIn(" 403 ", cab.split("\r\n")[0])
        self.assertNotIn(("parar",), self.agente.llamadas)

    def test_las_rutas_de_la_pestana_codigo_tambien_miran_origin(self):
        server.RUN = RunQuieto()
        self.assertEqual(self.call("/api/run/stop", {}, headers={"Origin": "http://evil.com"})[0], 403)
        self.assertEqual(self.call("/api/run", headers={"Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(server.RUN.paradas, 0)
        self.assertEqual(self.call("/api/run/stop", {})[0], 200)
        self.assertEqual(server.RUN.paradas, 1)

    def test_cada_api_actualiza_el_latido(self):
        server.LAST_PING = 0
        self.call("/api/asistente/conversaciones")
        self.assertGreater(server.LAST_PING, time.time() - 5)
        server.LAST_PING = 0
        self.call("/api/asistente/estado", headers={"Origin": "http://evil.com"})     # una rechazada no cuenta
        self.assertEqual(server.LAST_PING, 0)
        server.LAST_PING = time.time()

    def test_ids_malos_antes_del_disco(self):
        for malo in ("../../etc", "ABCDEF123456", "abc", "a" * 13):
            self.assertEqual(self.call("/api/asistente/renombrar", {"id": malo, "titulo": "x"})[0], 400, malo)
            self.assertEqual(self.call("/api/asistente/enviar", {"conv": malo, "texto": "hola", "modo": "preguntar"})[0], 400)
            self.assertEqual(self.call(f"/api/asistente/conversacion?id={malo}")[0], 404)
            self.assertEqual(self.call(f"/api/asistente/adjunto?conv={malo}&id=abcdefabcdef")[0], 404)
            self.assertEqual(self.call(f"/api/asistente/eventos?conv={malo}&desde=0")[0], 404)
        self.assertEqual([x[0] for x in self.agente.llamadas], [])
        self.assertFalse(any(p.name.startswith("..") for p in conversaciones.carpeta().rglob("*")))


class Claves(Base):
    def test_la_clave_entra_y_no_vuelve(self):
        code, r, _ = self.call("/api/asistente/claves", {"servicio": "nvidia", "clave": f"  {CLAVE} "})
        self.assertEqual(code, 200)
        self.assertEqual((r["ok"], r["aviso"]), (True, ""))
        self.assertEqual(r["estado"]["servicios"]["nvidia"]["final"], "…" + CLAVE[-4:])
        self.assertEqual(self.motores.claves["nvidia"], CLAVE)
        for ruta in ("/api/asistente/estado",):
            self.assertNotIn(CLAVE, json.dumps(self.call(ruta)[1]))
        code, r, _ = self.call("/api/asistente/claves", {"servicio": "nvidia", "clave": "corta"})
        self.assertEqual((code, r["ok"], r["aviso"]), (200, False, "La clave tiene que tener entre 20 y 200 letras."))
        self.assertNotIn("corta", json.dumps(r))

    def test_aunque_el_motor_la_soltara_no_sale(self):
        self.motores.suelta = True
        raw = self.call("/api/asistente/claves", {"servicio": "gemini", "clave": CLAVE})[1]
        self.assertNotIn(CLAVE, json.dumps(raw))

    def test_un_error_al_guardar_no_la_ensena(self):
        def revienta(s, c):
            raise RuntimeError(f"no puedo guardar {c}")
        self.motores.guardar_clave = revienta
        code, r, _ = self.call("/api/asistente/claves", {"servicio": "nvidia", "clave": CLAVE})
        self.assertEqual(code, 500)
        self.assertNotIn(CLAVE, json.dumps(r))

    def test_usar_quitar_y_servicios_raros(self):
        self.call("/api/asistente/claves", {"servicio": "gemini", "clave": "A" * 30})
        r = self.call("/api/asistente/claves", {"servicio": "gemini", "usar": False})[1]
        self.assertEqual(r["estado"]["servicios"]["gemini"]["usar"], False)
        r = self.call("/api/asistente/claves", {"servicio": "gemini", "quitar": True})[1]
        self.assertEqual((r["ok"], r["estado"]["servicios"]["gemini"]["puesta"]), (True, False))
        for malo in ({"servicio": "openai", "clave": CLAVE}, {"servicio": "gemini"}, {"servicio": "gemini", "clave": 5}):
            self.assertEqual(self.call("/api/asistente/claves", malo)[0], 400, malo)

    def test_probar(self):
        self.assertEqual(self.call("/api/asistente/probar", {"servicio": "gemini"})[1],
                         {"ok": True, "segundos": 1.8, "modelo": "gemini-3.8-flash", "por_que": ""})
        self.assertEqual(self.call("/api/asistente/probar", {"servicio": "x"})[0], 400)

    def test_con_el_motores_de_verdad_tampoco_sale(self):
        import motores as real
        if not hasattr(real, "guardar_clave") or "testkit_asistente" not in sys.modules and not _hay("testkit_asistente"):
            self.skipTest("motores.py o testkit_asistente.py todavía no están")
        import testkit_asistente
        with testkit_asistente.servicios_falsos(), mock.patch.object(server, "motores", real):
            code, r, _ = self.call("/api/asistente/claves", {"servicio": "nvidia", "clave": CLAVE})
            if not real.estado()["servicios"]["nvidia"]["puesta"]:
                self.skipTest("motores.py aún no guarda claves (cara provisional)")
            self.assertEqual(code, 200)
            self.assertNotIn(CLAVE, json.dumps(r))
            self.assertNotIn(CLAVE, json.dumps(self.call("/api/asistente/estado")[1]))


def _hay(nombre):
    try:
        __import__(nombre)
        return True
    except ImportError:
        return False


class Conversaciones(Base):
    def test_nueva_lista_renombrar_borrar(self):
        cid = self.conv()
        self.assertEqual(self.call("/api/asistente/renombrar", {"id": cid, "titulo": "IP del servidor"})[1], {"ok": True})
        code, r, _ = self.call("/api/asistente/renombrar", {"id": cid, "titulo": ""})
        self.assertEqual((code, r["error"]), (400, "El nombre tiene que tener entre 1 y 80 letras."))
        lst = self.call("/api/asistente/conversaciones")[1]
        self.assertEqual([(c["id"], c["titulo"], c["n"]) for c in lst], [(cid, "IP del servidor", 0)])
        code, r, _ = self.call(f"/api/asistente/conversacion?id={cid}")
        self.assertEqual((code, r["conv"]["id"], r["ocupada"], r["parcial"]), (200, cid, False, None))
        self.assertGreaterEqual(r["seq"], CANAL.ultimo() - 0)
        self.agente.conv = cid
        self.assertEqual(self.call("/api/asistente/borrar", {"id": cid}), (409, {"error": OCUPADO}, mock.ANY))
        self.agente.conv = None
        self.assertEqual(self.call("/api/asistente/borrar", {"id": cid})[1], {"ok": True})
        self.assertEqual(self.call("/api/asistente/borrar", {"id": cid})[0], 404)
        self.assertEqual(self.call(f"/api/asistente/conversacion?id={cid}")[0], 404)

    def test_conversacion_dice_si_trabaja_y_lo_que_va_saliendo(self):
        cid = self.conv()
        self.agente.conv = cid
        CANAL.emitir(cid, {"tipo": "trozo", "id": "r-1a2b3c4d5e6f", "texto": "## RAID"})
        r = self.call(f"/api/asistente/conversacion?id={cid}")[1]
        self.assertEqual((r["ocupada"], r["parcial"]), (True, {"id": "r-1a2b3c4d5e6f", "texto": "## RAID"}))
        CANAL.emitir(cid, {"tipo": "fin_turno", "estado_tarea": None})
        self.agente.conv = None

    def test_estado_y_ajustes(self):
        r = self.call("/api/asistente/estado")[1]
        self.assertEqual((r["ajustes"], r["ocupado"], r["pdf"]), ({"arranque": "cuenta", "segundos": 5},
                                                                  {"conv": None, "tarea": None, "practica": False},
                                                                  bool(shutil.which("pdftotext"))))
        self.assertEqual(r["preferido"], "nvidia")
        code, r, _ = self.call("/api/asistente/ajustes", {"preferido": "gemini", "arranque": "clic", "segundos": 7})
        self.assertEqual(r, {"ok": True, "ajustes": {"arranque": "clic", "segundos": 7}, "preferido": "gemini"})
        code, r, _ = self.call("/api/asistente/ajustes", {"preferido": "nvidia", "segundos": 99})
        self.assertEqual((code, self.motores.preferido), (400, "gemini"))      # lo malo no deja nada a medias
        self.assertEqual(self.call("/api/asistente/ajustes", {"preferido": "openai"})[0], 400)
        self.assertEqual(self.call("/api/asistente/ajustes", {})[1]["ajustes"], {"arranque": "clic", "segundos": 7})
        conversaciones.guardar_ajustes({"arranque": "cuenta", "segundos": 5})


class Enviar(Base):
    def test_enviar_y_eventos_hasta_fin_turno(self):
        cid = self.conv()
        desde = self.call(f"/api/asistente/conversacion?id={cid}")[1]["seq"]
        self.agente.guion = [{"tipo": "alumno", "id": "m-0a1b2c3d4e5f", "texto": "¿RAID?", "modo": "preguntar", "adjuntos": []},
                             {"tipo": "pensando", "texto": "Pensando…"},
                             {"tipo": "trozo", "id": "r-1a2b3c4d5e6f", "texto": "RAID 0 "},
                             {"tipo": "respuesta", "id": "r-1a2b3c4d5e6f", "texto": "RAID 0 reparte.", "motor": "Gemini · x",
                              "cortada": False, "chip_hacer": False},
                             {"tipo": "fin_turno", "estado_tarea": None}]
        code, r, _ = self.call("/api/asistente/enviar", {"conv": cid, "texto": "¿RAID?", "modo": "preguntar", "adjuntos": []})
        self.assertEqual((code, r), (202, {"ok": True, "turno": "9a8b7c6d5e4f"}))
        cab, lineas = self.get_eventos(cid, desde)
        self.assertIn(" 200 ", cab.split("\r\n")[0])
        self.assertIn("Content-Type: application/x-ndjson", cab)
        self.assertIn("Connection: close", cab)
        self.assertNotIn("Content-Length", cab)
        evs = [json.loads(linea) for _, linea in lineas]
        self.assertEqual([e["tipo"] for e in evs], ["alumno", "pensando", "trozo", "respuesta", "fin_turno"])
        self.assertTrue(all(e["conv"] == cid and e["seq"] > desde for e in evs))
        self.assertEqual([e["seq"] for e in evs], sorted(e["seq"] for e in evs))
        # al abrirla otra vez, lo persistente está en el disco; lo de paso no
        conv = self.call(f"/api/asistente/conversacion?id={cid}")[1]["conv"]
        self.assertEqual([m["tipo"] for m in conv["mensajes"]], ["alumno", "respuesta"])
        self.assertEqual(conv["titulo"], "¿RAID?")

    def test_las_lineas_llegan_de_una_en_una(self):
        cid = self.conv()
        desde = CANAL.ultimo()
        self.agente.pausa = 0.25
        self.agente.guion = [{"tipo": "trozo", "id": "r-1", "texto": str(i)} for i in range(3)] + [{"tipo": "fin_turno"}]
        self.call("/api/asistente/enviar", {"conv": cid, "texto": "hola", "modo": "preguntar"})
        _, lineas = self.get_eventos(cid, desde)
        momentos = [t for t, _ in lineas]
        self.assertEqual(len(momentos), 4)
        for a, b in zip(momentos, momentos[1:]):
            self.assertGreater(b - a, 0.12, momentos)       # separadas en el tiempo: no se juntan al final

    def test_contrasenas_y_claves_se_quitan_antes_del_agente(self):
        cid = self.conv()
        self.call("/api/asistente/enviar", {"conv": cid, "texto": f"mi contraseña es Secreta99 y la clave {CLAVE}", "modo": "hacer"})
        texto = [x for x in self.agente.llamadas if x[0] == "enviar"][0][2]
        self.assertNotIn("Secreta99", texto)
        self.assertNotIn(CLAVE, texto)
        self.assertIn("(contraseña quitada)", texto)
        self.assertIn("(clave quitada)", texto)
        self.get_eventos(cid, 0)

    def test_409_413_y_mal_formadas(self):
        cid = self.conv()
        self.agente.conv = "bbbbbbbbbbbb"
        r = self.call("/api/asistente/enviar", {"conv": cid, "texto": "hola", "modo": "hacer"})
        # (PAG-5) el turno es de OTRA conversación: en esta no hay Parar, y el aviso lo dice (antes: el texto de siempre)
        self.assertEqual(r[:2], (409, {"error": server.OCUPADO_OTRA_TXT}))
        self.assertEqual(server.OCUPADO_OTRA_TXT,
                         "Ya estoy con otra tarea en otra conversación. Espera a que acabe o ábrela y pulsa «Parar».")
        self.agente.conv = cid      # el de esta misma conversación: el de siempre (lo da el agente)
        r = self.call("/api/asistente/enviar", {"conv": cid, "texto": "hola", "modo": "hacer"})
        self.assertEqual(r[:2], (409, {"error": OCUPADO}))
        self.agente.conv = None
        code, r, _ = self.call("/api/asistente/enviar", {"conv": cid, "texto": "x" * 20_001, "modo": "hacer"})
        self.assertEqual((code, r), (413, {"error": "Mensaje demasiado largo: adjúntalo como archivo."}))
        self.assertEqual(self.call("/api/asistente/enviar", {"conv": cid, "texto": "x" * 20_000, "modo": "olvidar"})[0], 202)
        self.get_eventos(cid, 0)
        for malo in ({"conv": cid, "texto": "hola", "modo": "borrar"}, {"conv": cid, "texto": 5, "modo": "hacer"},
                     {"conv": cid, "texto": "hola", "modo": "hacer", "adjuntos": ["../x"]},
                     {"conv": cid, "texto": "hola", "modo": "hacer", "adjuntos": "abcdefabcdef"}):
            self.assertEqual(self.call("/api/asistente/enviar", malo)[0], 400, malo)
        code, r, _ = self.call("/api/asistente/enviar", {"conv": cid, "texto": "", "modo": "hacer"})
        self.assertEqual((code, r), (400, {"error": "Escribe algo o adjunta un archivo."}))
        self.assertEqual(self.call("/api/asistente/enviar", {"conv": "abcdefabcdef", "texto": "x", "modo": "hacer"})[0], 404)
        self.assertEqual(self.call("/api/asistente/nueva", raw=b"no es json")[0], 400)
        self.assertEqual(self.call("/api/asistente/nueva", raw=b"[1, 2]")[0], 400)

    def test_cuerpo_demasiado_grande_sin_leerlo(self):
        for ruta, tam in (("/api/asistente/enviar", 1024 * 1024 + 1), ("/api/asistente/adjunto", 21 * 1024 * 1024 + 1)):
            cab, lineas = self.crudo(f"POST {ruta} HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nX-Token: {server.TOKEN}\r\n"
                                     f"Content-Length: {tam}\r\n\r\n{{")
            self.assertIn(" 413 ", cab.split("\r\n")[0], ruta)
            self.assertIn("Demasiado grande.", "".join(x for _, x in lineas) + cab)
        self.assertEqual(self.call("/api/asistente/adjunto", raw=b"{" + b" " * (2 * 1024 * 1024) + b"}")[0], 400)  # cabe: se lee

    def test_cuenta_confirmar_reintentar_parar(self):
        cid = self.conv()
        code, r, _ = self.call("/api/asistente/cuenta", {"conv": cid, "accion": "empezar"})
        self.assertEqual((code, r), (400, {"error": "No hay ninguna cuenta atrás."}))
        self.assertEqual(self.call("/api/asistente/cuenta", {"conv": cid, "accion": "volar"})[0], 400)
        self.assertEqual(self.call("/api/asistente/confirmar", {"conv": cid, "si": False})[1], {"ok": True})
        self.assertEqual(self.call("/api/asistente/confirmar", {"conv": cid, "si": "no"})[0], 400)
        r = self.call("/api/asistente/reintentar", {"conv": cid, "desde": 7})
        self.assertEqual(r[:2], (202, {"ok": True, "turno": "1a2b3c4d5e6f"}))
        for desde in (0, -1, "7", True, None, 10):
            code, r, _ = self.call("/api/asistente/reintentar", {"conv": cid, "desde": desde})
            self.assertEqual((code, r), (400, {"error": "No se puede reintentar desde ese paso."}), desde)
        self.assertEqual(self.call("/api/asistente/parar", {})[1], {"ok": True})
        self.assertIn(("confirmar", cid, False), self.agente.llamadas)
        self.assertIn(("reintentar", cid, 7), self.agente.llamadas)
        self.assertIn(("parar",), self.agente.llamadas)


    def test_reintentar_lleva_la_tarea(self):
        """A4 (REC-1): la tarea de la tarjeta llega al agente, por nombre; con un agente de antes, la llamada antigua."""
        cid = self.conv()
        nuevas = []

        def reintentar(cid_, desde, tarea=None):
            nuevas.append((cid_, desde, tarea))
            if tarea is not None and tarea != "3c4d5e6f7a8b":
                raise ValueError("Esa práctica ya no se puede repetir desde aquí: pídemela otra vez.")
            return {"turno": "1a2b3c4d5e6f"}
        with mock.patch.object(self.agente, "reintentar", reintentar):
            r = self.call("/api/asistente/reintentar", {"conv": cid, "desde": 7, "tarea": "3c4d5e6f7a8b"})
            self.assertEqual(r[:2], (202, {"ok": True, "turno": "1a2b3c4d5e6f"}))
            code, r, _ = self.call("/api/asistente/reintentar", {"conv": cid, "desde": 7, "tarea": "0a0a0a0a0a0a"})
            self.assertEqual((code, r), (400, {"error": "Esa práctica ya no se puede repetir desde aquí: pídemela otra vez."}))
            self.assertEqual(self.call("/api/asistente/reintentar", {"conv": cid, "desde": 2})[0], 202)        # sin tarea: vale
            self.assertEqual(self.call("/api/asistente/reintentar", {"conv": cid, "desde": 2, "tarea": None})[0], 202)
            for mala in ("../x", 5, "ABCDEF123456", ["3c4d5e6f7a8b"]):
                code, r, _ = self.call("/api/asistente/reintentar", {"conv": cid, "desde": 7, "tarea": mala})
                self.assertEqual((code, r), (400, {"error": "petición no válida"}), mala)
        self.assertEqual(nuevas, [(cid, 7, "3c4d5e6f7a8b"), (cid, 7, "0a0a0a0a0a0a"), (cid, 2, None), (cid, 2, None)])

        def con_kwargs(cid_, desde, **extra):          # un agente que admite argumentos por nombre también la recibe
            nuevas.append(("kw", extra))
            return {"turno": "1a2b3c4d5e6f"}
        with mock.patch.object(self.agente, "reintentar", con_kwargs):
            self.assertEqual(self.call("/api/asistente/reintentar", {"conv": cid, "desde": 3, "tarea": "3c4d5e6f7a8b"})[0], 202)
        self.assertEqual(nuevas[-1], ("kw", {"tarea": "3c4d5e6f7a8b"}))

        # el agente de antes (reintentar(cid, desde)): la tarea no rompe nada, se llama como siempre
        r = self.call("/api/asistente/reintentar", {"conv": cid, "desde": 7, "tarea": "3c4d5e6f7a8b"})
        self.assertEqual(r[:2], (202, {"ok": True, "turno": "1a2b3c4d5e6f"}))
        self.assertEqual(self.agente.llamadas[-1], ("reintentar", cid, 7))

        def roto(cid_, desde, tarea=None):              # un TypeError de dentro del agente no se toma por «firma antigua»
            nuevas.append(("roto", tarea))
            raise TypeError("fallo de dentro")
        with mock.patch.object(self.agente, "reintentar", roto):
            code, r, _ = self.call("/api/asistente/reintentar", {"conv": cid, "desde": 7, "tarea": "3c4d5e6f7a8b"})
        self.assertEqual((code, r), (500, {"error": "Algo ha fallado en el servidor."}))
        self.assertEqual(nuevas[-1], ("roto", "3c4d5e6f7a8b"))
        self.assertEqual(sum(1 for x in nuevas if x[0] == "roto"), 1)            # una sola llamada, sin repetir a la antigua

    def test_mira_texto(self):
        """A7: la página pregunta al servidor si el texto lleva una contraseña (una sola fuente: peligro.py)."""
        code, r, _ = self.call("/api/asistente/mira_texto", {"texto": "Entra en Ubuntu; mi contraseña es Secreta99, gracias"})
        self.assertEqual(code, 200)
        self.assertIs(r["contrasena"], True)
        self.assertNotIn("Secreta99", r["limpio"])
        self.assertEqual(r["limpio"], PELIGRO.quitar_contrasenas("Entra en Ubuntu; mi contraseña es Secreta99, gracias"))
        self.assertTrue(r["limpio"].startswith("Entra en Ubuntu; mi contraseña es "))
        code, r, _ = self.call("/api/asistente/mira_texto", {"texto": "¿Qué IP tiene el servidor?"})
        self.assertEqual((code, r), (200, {"contrasena": False, "limpio": "¿Qué IP tiene el servidor?"}))
        self.assertEqual(self.call("/api/asistente/mira_texto", {"texto": ""})[1], {"contrasena": False, "limpio": ""})
        for malo in ({}, {"texto": None}, {"texto": 5}, {"texto": ["a"]}):
            self.assertEqual(self.call("/api/asistente/mira_texto", malo)[:2], (400, {"error": "petición no válida"}), malo)
        code, r, _ = self.call("/api/asistente/mira_texto", {"texto": "x" * 20_001})
        self.assertEqual((code, r), (413, {"error": "Mensaje demasiado largo: adjúntalo como archivo."}))
        # las mismas reglas que las demás rutas: testigo y nada de otras webs
        self.assertEqual(self.call("/api/asistente/mira_texto", {"texto": "a"}, token=False)[0], 403)
        self.assertEqual(self.call("/api/asistente/mira_texto", {"texto": "a"}, headers={"Origin": "http://evil.com"})[0], 403)
        self.assertEqual(self.call("/api/asistente/mira_texto", {"texto": "a"}, headers={"Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(self.agente.llamadas, [])          # mirar no llama al agente ni guarda nada
        self.assertEqual(conversaciones.lista(), [])


class Eventos(Base):
    def test_sin_trabajo_y_sin_nada_acaba_enseguida(self):
        cid = self.conv()
        t0 = time.monotonic()
        cab, lineas = self.get_eventos(cid, CANAL.ultimo())
        self.assertLess(time.monotonic() - t0, 1)
        self.assertIn(" 200 ", cab.split("\r\n")[0])
        self.assertEqual(lineas, [])
        self.assertEqual(self.call("/api/asistente/eventos?conv=abcdefabcdef&desde=0")[0], 404)
        self.assertEqual(self.call(f"/api/asistente/eventos?conv={cid}&desde=x")[0], 400)

    def test_corta_a_los_25_segundos(self):
        cid = self.conv()
        self.agente.conv = cid
        try:
            with mock.patch.object(server, "EVENTOS_SEG", 0.6):
                t0 = time.monotonic()
                _, lineas = self.get_eventos(cid, CANAL.ultimo())
                dura = time.monotonic() - t0
        finally:
            self.agente.conv = None
        self.assertEqual(lineas, [])
        self.assertTrue(0.5 < dura < 2.5, dura)
        self.assertEqual(server.EVENTOS_SEG, 25)

    def test_nota_que_el_cliente_se_ha_ido(self):
        cid = self.conv()
        self.agente.conv = cid
        acabado = threading.Event()
        original = server.Handler.eventos

        def vigilado(handler, q):
            try:
                return original(handler, q)
            finally:
                acabado.set()
        try:
            with mock.patch.object(server.Handler, "eventos", vigilado):
                s = socket.create_connection(("127.0.0.1", self.port))
                s.sendall(f"GET /api/asistente/eventos?conv={cid}&desde={CANAL.ultimo()} HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n"
                          f"X-Token: {server.TOKEN}\r\n\r\n".encode())
                s.recv(4096)                    # llegan las cabeceras
                s.close()                       # y la página se va (sin fin_turno, con el agente trabajando)
                self.assertTrue(acabado.wait(4))
        finally:
            self.agente.conv = None

    def test_reanudar_desde_el_ultimo_y_recargar(self):
        cid = self.conv()
        a = CANAL.emitir(cid, {"tipo": "aviso", "id": "a-000000000001", "texto": "uno", "nivel": "info"})
        CANAL.emitir(cid, {"tipo": "aviso", "id": "a-000000000002", "texto": "dos", "nivel": "info"})
        _, lineas = self.get_eventos(cid, a["seq"])
        self.assertEqual([json.loads(x)["texto"] for _, x in lineas], ["dos"])
        _, lineas = self.get_eventos(cid, 3)          # de antes de arrancar el servidor
        self.assertEqual([json.loads(x)["tipo"] for _, x in lineas], ["recargar"])


class Adjuntos(Base):
    def test_subir_y_leer(self):
        cid = self.conv()
        b64 = base64.b64encode("Crea el usuario prova1\n".encode()).decode()
        code, r, _ = self.call("/api/asistente/adjunto", {"conv": cid, "nombre": "enunciado.txt", "datos": b64})
        self.assertEqual(code, 200)
        self.assertEqual(set(r), {"id", "nombre", "clase", "chars", "aviso", "clave_quitada"})
        self.assertEqual((r["nombre"], r["clase"], r["chars"], r["clave_quitada"]), ("enunciado.txt", "texto", 22, False))
        self.assertEqual(self.call(f"/api/asistente/adjunto?conv={cid}&id={r['id']}")[0], 404)     # de texto no se sirve
        imagen = png()
        code, i, _ = self.call("/api/asistente/adjunto",
                               {"conv": cid, "nombre": "pantalla.png", "datos": base64.b64encode(imagen).decode()})
        self.assertEqual(i["clase"], "imagen")
        code, datos, hs = self.call(f"/api/asistente/adjunto?conv={cid}&id={i['id']}")
        self.assertEqual((code, datos, hs["Content-Type"]), (200, imagen, "image/png"))
        self.call("/api/asistente/enviar", {"conv": cid, "texto": "", "modo": "hacer", "adjuntos": [r["id"]]})
        self.assertEqual([x for x in self.agente.llamadas if x[0] == "enviar"][0][4], [r["id"]])
        self.get_eventos(cid, 0)

    def test_errores(self):
        cid = self.conv()
        casos = [({"conv": cid, "nombre": "a.exe", "datos": base64.b64encode(b"MZ").decode()},
                  (400, "Ese tipo de archivo no lo leo. Sirven .txt, .md, .docx, .odt, .pdf, .png y .jpg.")),
                 ({"conv": cid, "nombre": "a.txt", "datos": "esto no es base64!!"}, (400, "El archivo está vacío o no se puede leer.")),
                 ({"conv": cid, "nombre": "a.txt", "datos": ""}, (400, "El archivo está vacío o no se puede leer.")),
                 ({"conv": cid, "nombre": "a.txt"}, (400, "petición no válida")),
                 ({"conv": "abcdefabcdef", "nombre": "a.txt", "datos": "aG9sYQ=="}, (404, "no existe"))]
        for cuerpo, (code, error) in casos:
            c, r, _ = self.call("/api/asistente/adjunto", cuerpo)
            self.assertEqual((c, r["error"]), (code, error), cuerpo)
        with mock.patch.object(conversaciones, "MAX_ADJUNTO", 10):
            c, r, _ = self.call("/api/asistente/adjunto", {"conv": cid, "nombre": "a.txt", "datos": base64.b64encode(b"x" * 11).decode()})
        self.assertEqual((c, r), (413, {"error": "Demasiado grande."}))

    def test_clave_en_el_adjunto(self):
        cid = self.conv()
        datos = base64.b64encode(f"clave {CLAVE}".encode()).decode()
        r = self.call("/api/asistente/adjunto", {"conv": cid, "nombre": "a.txt", "datos": datos})[1]
        self.assertEqual((r["clave_quitada"], r["aviso"]), (True, "He quitado del adjunto algo que parecía una clave."))


class Resultados(Base):
    def setUp(self):
        super().setUp()
        self.cid = self.conv()
        self.tarea = "3c4d5e6f7a8b"
        self.dentro = server.OUT / "ISO-PROVA1"
        self.dentro.mkdir(exist_ok=True)
        (self.dentro / "ISO-PROVA1.docx").write_bytes(b"PK falso")
        (self.dentro / "cap1.png").write_bytes(png())
        (self.dentro / "nota.txt").write_text("hola")
        self.fuera = Path(self.tmp) / "fuera"
        self.fuera.mkdir(exist_ok=True)
        (self.fuera / "secreto.png").write_bytes(png())
        (self.fuera / "X.docx").write_bytes(b"PK")
        enlace = self.dentro / "enlace.png"
        if not enlace.exists():
            enlace.symlink_to(self.fuera / "secreto.png")

    def guardar(self, word, carpeta, capturas):
        conversaciones.guardar_resultado(self.cid, self.tarea, {"word": word, "carpeta": carpeta, "capturas": capturas})

    def abrir(self, que):
        return self.call("/api/asistente/abrir_resultado", {"conv": self.cid, "tarea": self.tarea, "que": que})[:2]

    def test_abrir_resultado_solo_bajo_out(self):
        self.guardar(str(self.dentro / "ISO-PROVA1.docx"), str(self.dentro), [])
        self.assertEqual(self.abrir("word"), (200, {"ok": True}))
        self.assertEqual(self.abrir("carpeta"), (200, {"ok": True}))
        self.assertEqual(self.abrir_externos(), [str((self.dentro / "ISO-PROVA1.docx").resolve()), str(self.dentro.resolve())])
        self.abiertos.clear()
        no_esta = (404, {"error": "Ya no está ese archivo."})
        for word, carpeta in ((str(self.fuera / "X.docx"), str(self.fuera)), ("/etc/passwd", "/etc"),
                              (str(self.dentro / "../fuera/X.docx"), str(server.OUT / "..")),
                              (str(self.dentro / "no-existe.docx"), str(self.dentro / "no-existe")), (None, "")):
            self.guardar(word, carpeta, [])
            self.assertEqual(self.abrir("word"), no_esta, word)
            self.assertEqual(self.abrir("carpeta"), no_esta, carpeta)
        self.guardar(str(self.dentro), str(self.dentro / "ISO-PROVA1.docx"), [])      # al revés: una carpeta no es un Word
        self.assertEqual(self.abrir("word"), no_esta)
        self.assertEqual(self.abrir("carpeta"), no_esta)
        self.assertEqual(self.abiertos, [])
        self.assertEqual(self.abrir("registro")[0], 400)
        self.assertEqual(self.call("/api/asistente/abrir_resultado", {"conv": self.cid, "tarea": "000000000000", "que": "word"})[0], 404)
        self.assertEqual(self.call("/api/asistente/abrir_resultado", {"conv": self.cid, "tarea": "../../x", "que": "word"})[0], 400)

    def abrir_externos(self):
        return list(self.abiertos)

    def test_captura_solo_las_guardadas_y_bajo_out(self):
        self.guardar(None, str(self.dentro), [str(self.dentro / "cap1.png"), str(self.fuera / "secreto.png"),
                                             str(self.dentro / "enlace.png"), str(self.dentro / "nota.txt")])
        code, datos, hs = self.call(f"/api/asistente/captura?conv={self.cid}&tarea={self.tarea}&n=0")
        self.assertEqual((code, hs["Content-Type"], datos[:4]), (200, "image/png", b"\x89PNG"))
        for n in ("1", "2", "3", "4", "-1", "../0", "x"):
            self.assertEqual(self.call(f"/api/asistente/captura?conv={self.cid}&tarea={self.tarea}&n={n}")[0], 404, n)
        self.assertEqual(self.call(f"/api/asistente/captura?conv={self.cid}&tarea=000000000000&n=0")[0], 404)


class Abrir(Base):
    def test_solo_dos_sitios(self):
        self.assertEqual(self.call("/api/asistente/abrir", {"sitio": "gemini"})[:2], (200, {"ok": True}))
        self.assertEqual(self.call("/api/asistente/abrir", {"sitio": "nvidia"})[:2], (200, {"ok": True}))
        for malo in ("https://evil.com", "file:///etc/passwd", "google", "", None):
            self.assertEqual(self.call("/api/asistente/abrir", {"sitio": malo})[0], 400, malo)
        self.assertEqual(self.abiertos, ["https://aistudio.google.com/apikey", "https://build.nvidia.com"])


class Cierre(Base):
    def test_ocupado(self):
        h = {"huella": ventana.huella(), "esperando": False,       # (APP-7) la huella del código, la misma cuenta que la ventana
             "espera_alumno": 900, "vigila_tarea": True}          # (N1) lo que se espera al alumno con la ventana cerrada
        self.assertEqual(self.call("/api/ocupado")[1], {"ocupado": False, "que": "", **h})
        server.RUN = RunQuieto()
        self.assertEqual(self.call("/api/ocupado")[1], {"ocupado": True, "que": "práctica", **h})
        self.agente.conv = "abcdefabcdef"
        self.assertEqual(self.call("/api/ocupado")[1], {"ocupado": True, "que": "tarea", **h})
        self.agente.conv = None
        server.RUN.status = "done"
        self.assertEqual(self.call("/api/ocupado")[1], {"ocupado": False, "que": "", **h})
        self.assertEqual(self.call("/api/ocupado", token=False)[0], 403)

    def test_n1_ocupado_dice_si_espera_al_alumno(self):
        """N1: «esperando» es true (un bool de verdad) cuando la práctica espera al alumno (status «waiting») o el turno
        del Asistente está parado en «Empezar» o en el permiso; «espera_alumno» = ESPERA_ALUMNO, lo que la ventana le
        promete («Si no vuelves en 15 minutos…»)."""
        def oc():
            r = self.call("/api/ocupado")[1]
            self.assertIs(type(r["esperando"]), bool)
            self.assertEqual(r["espera_alumno"], server.ESPERA_ALUMNO)
            self.assertIs(r["vigila_tarea"], True)       # el vigilante también ve lo que espera el Asistente
            return r["que"], r["esperando"]
        self.assertEqual(server.ESPERA_ALUMNO, 900)          # = «15 minutos» del README (tests_ventana.Readme lo vigila)
        server.RUN = RunQuieto(status="waiting")
        self.assertEqual(oc(), ("práctica", True))
        server.RUN.status = "running"
        self.assertEqual(oc(), ("práctica", False))
        server.RUN.status = "stopped"
        self.assertEqual(oc(), ("", False))
        # la tarea del Asistente esperando «Empezar»: se ve en los eventos de su turno
        cid = self.agente.conv = self.conv()
        t = "3c4d5e6f7a8b"                                    # (la tarea que da AgenteFalso.ocupado)
        cuenta = {"tipo": "cuenta", "id": f"cuenta-{t}", "tarea": t, "segundos": 5, "solo_lectura": False, "pc": False}
        CANAL.emitir(cid, {**cuenta, "modo": "auto", "estado": "contando", "por_que_clic": ""})
        self.assertEqual(oc(), ("tarea", False))              # la cuenta «auto» arranca sola
        CANAL.emitir(cid, {**cuenta, "modo": "clic", "segundos": 0, "estado": "contando", "por_que_clic": "ajuste"})
        self.assertEqual(oc(), ("tarea", True))
        CANAL.emitir(cid, {**cuenta, "modo": "clic", "segundos": 0, "estado": "empezada", "por_que_clic": "ajuste"})
        self.assertEqual(oc(), ("tarea", False))
        CANAL.emitir(cid, {"tipo": "confirmar", "id": "c-0a1b2c3d4e5f", "tarea": t, "texto": "¿Lo hago?", "ordenes": [],
                           "estado": "esperando"})
        self.assertEqual(oc(), ("tarea", True))
        CANAL.emitir(cid, {"tipo": "fin_turno", "estado_tarea": None})
        self.assertEqual(oc(), ("tarea", False))              # lo de un turno acabado ya no espera a nadie
        # la práctica que lanzó la tarea es la que espera
        server.RUN = RunQuieto(status="waiting")
        self.assertEqual(oc(), ("tarea", True))
        server.RUN = None
        # si el agente ya lo dice él (agente.ocupado()["esperando"]), también vale
        with mock.patch.object(self.agente, "ocupado", lambda: {"conv": cid, "tarea": t, "practica": False, "esperando": True}):
            self.assertEqual(oc(), ("tarea", True))
        # un agente que falla al contestar no tumba /api/ocupado
        with mock.patch.object(self.agente, "ocupado", mock.Mock(side_effect=RuntimeError("x"))):
            self.assertEqual(oc(), ("", False))
        self.agente.conv = None
        self.assertEqual(oc(), ("", False))

    def cerrar_ventana(self, t):
        """Lo que deja /api/adios en el momento `t`: la ventana se acaba de cerrar (y nada ha pedido nada después)."""
        server.LAST_PING, server.ADIOS = t - 270, True
        self.addCleanup(setattr, server, "LAST_PING", time.time())

    def test_n1_el_vigilante_para_lo_que_espera_al_alumno_a_los_15_minutos(self):
        """N1: con la ventana cerrada y algo esperando al alumno, el vigilante cuenta desde que lo ve; a los 14:59 no para
        nada, a los 15:00 para la práctica (como «Parar») y, ya sin nada en marcha, debe_apagarse() cierra."""
        f = server.parar_si_nadie_contesta
        t0 = time.time()
        self.cerrar_ventana(t0)                               # /api/adios: la ventana se acaba de cerrar
        server.RUN = run = RunQuieto(status="waiting")
        self.assertEqual(f(None, t0), t0)                     # empieza a contar cuando lo ve
        self.assertEqual(f(t0, t0 + 899), t0)
        self.assertEqual(run.paradas, 0)
        self.assertIsNone(f(t0, t0 + 900))
        self.assertEqual((run.paradas, run.status), (1, "stopped"))
        self.assertNotIn(("parar",), self.agente.llamadas)   # no había turno del Asistente: no se toca
        with mock.patch.object(server.time, "time", return_value=t0 + 920):
            self.assertTrue(server.debe_apagarse())
        self.assertIsNone(f(None, t0 + 940))                  # ya no hay nada que esperar
        # V1 · trabajaba al cerrar y pregunta horas después: se cuenta desde que pregunta, no desde que se cerró
        server.RUN = run = RunQuieto(status="running")
        for k in range(0, 3 * 3600, 20):
            self.assertIsNone(f(None, t0 + k))                # trabajando nunca se para por esto
        run.status = "waiting"
        desde = f(None, t0 + 3 * 3600)
        self.assertEqual(desde, t0 + 3 * 3600)
        self.assertEqual(f(desde, desde + 899), desde)
        self.assertIsNone(f(desde, desde + 900))
        self.assertEqual(run.paradas, 1)
        # si la página vuelve a dar señales (se vuelve a abrir), la cuenta se pone a cero
        server.RUN = run = RunQuieto(status="waiting")
        self.assertEqual(f(None, t0), t0)
        server.LAST_PING, server.ADIOS = t0 + 600, False      # (lo que hace cualquier petición de la página)
        self.assertIsNone(f(t0, t0 + 600))
        self.assertIsNone(f(None, t0 + 700))                  # abierta
        # una página callada (minimizada, congelada por el navegador) sin adiós sigue abierta: solo tras VENTANA_MUDA s
        # sin ninguna petición se da por cerrada (la página murió sin avisar)
        for k in range(0, server.VENTANA_MUDA + 1, 20):
            self.assertIsNone(f(None, t0 + 600 + k))
        self.assertEqual(f(None, t0 + 600 + server.VENTANA_MUDA + 1), t0 + 600 + server.VENTANA_MUDA + 1)
        self.assertEqual(run.paradas, 0)
        # el reloj del PC va hacia atrás: se vuelve a contar, no se para antes de tiempo
        self.assertEqual(f(t0 + 5000, t0 + 4000), t0 + 4000)
        self.assertEqual(run.paradas, 0)

    def test_n1_el_vigilante_para_la_tarea_que_espera_empezar(self):
        """V2 · la tarea del Asistente espera el clic en «Empezar» con la ventana cerrada: a los 15 min el vigilante para
        el turno (como «Parar»), con `ausente=True` si el agente lo admite; la cuenta «auto» nunca."""
        f = server.parar_si_nadie_contesta
        cid = self.agente.conv = self.conv()
        self.addCleanup(setattr, self.agente, "conv", None)
        t0 = time.time()
        self.cerrar_ventana(t0)                               # (después de crear la conversación: toda petición da señal)
        t = "3c4d5e6f7a8b"
        cuenta = {"tipo": "cuenta", "id": f"cuenta-{t}", "tarea": t, "segundos": 5, "solo_lectura": False, "pc": False}
        CANAL.emitir(cid, {**cuenta, "modo": "auto", "estado": "contando", "por_que_clic": ""})
        for k in range(0, 3600, 20):
            self.assertIsNone(f(None, t0 + k))                # la cuenta «auto» arranca sola: no se para
        CANAL.emitir(cid, {**cuenta, "modo": "clic", "segundos": 0, "estado": "contando", "por_que_clic": "editado"})
        desde = None
        for k in range(0, 900, 20):
            desde = f(desde, t0 + k)
        self.assertEqual(desde, t0)
        self.assertNotIn(("parar",), self.agente.llamadas)
        self.assertIsNone(f(desde, t0 + 900))
        self.assertEqual(self.agente.llamadas.count(("parar",)), 1)      # el agente de antes: como «Parar»
        # un agente que ya admite «ausente»: se le dice que es porque no ha vuelto (su final no dirá «Parado por ti»)
        paradas = []
        with mock.patch.object(self.agente, "parar", lambda ausente=False: paradas.append(ausente)):
            self.assertIsNone(f(t0, t0 + 900))
        self.assertEqual(paradas, [True])
        # V2d · la práctica que lanzó la tarea (por el puesto) espera: se para la práctica y también el turno que la lanzó
        CANAL.emitir(cid, {**cuenta, "modo": "clic", "estado": "empezada", "por_que_clic": "editado"})
        self.addCleanup(setattr, server.PUESTO, "suyo", None)
        run = server.PUESTO.ocupar(lambda conf: RunQuieto(status="waiting"))
        self.assertIs(server.RUN, run)
        self.assertIsNone(f(t0, t0 + 900))
        self.assertEqual((run.paradas, self.agente.llamadas.count(("parar",))), (1, 2))

    def test_n1_el_vigilante_solo_para_lo_que_espera(self):
        """Se para lo que espera, no lo que trabaja: la práctica de «Código» que espera no se lleva por delante la charla
        del Asistente que va saliendo, y la tarea que espera «Empezar» no se lleva por delante la práctica de «Código» que
        está trabajando."""
        f = server.parar_si_nadie_contesta
        cid = self.agente.conv = self.conv()
        self.addCleanup(setattr, self.agente, "conv", None)
        t0 = time.time()
        self.cerrar_ventana(t0)
        # una charla (sin tarjeta que espere) y la práctica de «Código» esperando: solo la práctica
        server.RUN = run = RunQuieto(status="waiting")
        self.assertEqual(f(None, t0), t0)
        self.assertIsNone(f(t0, t0 + 900))
        self.assertEqual(run.paradas, 1)
        self.assertNotIn(("parar",), self.agente.llamadas)
        # la tarea espera «Empezar» y la práctica de «Código» trabaja: solo el turno
        t = "3c4d5e6f7a8b"
        CANAL.emitir(cid, {"tipo": "cuenta", "id": f"cuenta-{t}", "tarea": t, "segundos": 0, "modo": "clic",
                           "estado": "contando", "solo_lectura": False, "pc": False, "por_que_clic": "ajuste"})
        server.RUN = run = RunQuieto(status="running")
        self.assertEqual(f(None, t0), t0)
        self.assertIsNone(f(t0, t0 + 900))
        self.assertEqual((run.paradas, run.status), (0, "running"))
        self.assertEqual(self.agente.llamadas.count(("parar",)), 1)

    def test_n1_el_vigilante_de_verdad_cierra_la_aplicacion(self):
        """De punta a punta, con el vigilante de verdad (server.watchdog) y el reloj adelantado: práctica esperando con la
        ventana cerrada → se para a los 15:00-15:20 de cerrar y la aplicación se cierra unos segundos después. Con la
        ventana abierta (señales cada 20 s), minimizada y congelada un rato por el navegador, o al despertar de una
        suspensión, nunca."""
        class Fin(Exception):
            pass

        class Reloj:
            def __init__(self, t0, senales_desde=None):
                self.t, self.senales_desde = t0, senales_desde

            def time(self):
                return self.t

            def sleep(self, s):
                self.t += s
                if self.senales_desde is not None and self.t >= self.senales_desde:
                    server.LAST_PING, server.ADIOS = self.t, False      # la página pide algo cada 20 s
                if self.t > t0 + 3 * 3600:
                    raise Fin()

        def vigilar(reloj):
            apagado = []
            srv = types.SimpleNamespace(shutdown=lambda: apagado.append(reloj.t))
            with mock.patch.object(server, "time", reloj):
                try:
                    server.watchdog(srv, 20)
                except Fin:
                    pass
            return apagado
        self.addCleanup(setattr, server, "LAST_PING", time.time())
        t0 = time.time()
        server.RUN = run = RunQuieto(status="waiting")
        self.cerrar_ventana(t0)                           # /api/adios
        apagado = vigilar(Reloj(t0))
        self.assertEqual(run.paradas, 1)
        self.assertEqual(len(apagado), 1)
        self.assertTrue(15 * 60 <= apagado[0] - t0 <= 16 * 60, (apagado[0] - t0) / 60)
        # sin adiós (la página murió sin avisar): a los VENTANA_MUDA s (30 min) se da por cerrada; unos 45 min
        server.RUN = run = RunQuieto(status="waiting")
        server.LAST_PING, server.ADIOS = t0, False
        apagado = vigilar(Reloj(t0))
        self.assertEqual(run.paradas, 1)
        self.assertTrue(45 * 60 <= apagado[0] - t0 <= 46 * 60, (apagado[0] - t0) / 60)
        # minimizada: el navegador congela la página 25 min (ni una petición) y luego vuelve a pedir: no se para nada
        server.RUN = run = RunQuieto(status="waiting")
        server.LAST_PING, server.ADIOS = t0, False
        self.assertEqual(vigilar(Reloj(t0, senales_desde=t0 + 25 * 60)), [])
        self.assertEqual(run.paradas, 0)
        # con la ventana abierta: nunca se para ni se cierra
        server.RUN = run = RunQuieto(status="waiting")
        server.LAST_PING = t0
        self.assertEqual(vigilar(Reloj(t0, senales_desde=t0)), [])
        self.assertEqual(run.paradas, 0)
        # al despertar de 1 h de suspensión con la ventana abierta: la página vuelve a dar señales y no pasa nada
        server.LAST_PING = t0 - 3600
        self.assertEqual(vigilar(Reloj(t0, senales_desde=t0 + 40)), [])
        self.assertEqual(run.paradas, 0)

    def test_n1_una_vuelta_que_falla_no_acaba_con_el_vigilante(self):
        """Si una vuelta del vigilante falla (un Run raro, un agente que se queja), sigue vigilando: si muriera, la
        aplicación quedaría abierta para siempre."""
        class Srv:
            apagado = threading.Event()

            def shutdown(self):
                self.apagado.set()
        srv = Srv()
        fallos = []

        def debe(tope=300):
            if len(fallos) < 3:
                fallos.append(1)
                raise RuntimeError("una vuelta rara")
            return True
        server.LAST_PING = time.time() - 1000
        self.addCleanup(setattr, server, "LAST_PING", time.time())
        salida = io.StringIO()
        with mock.patch.object(server, "debe_apagarse", debe), mock.patch.object(sys, "stderr", salida):
            hilo = threading.Thread(target=server.watchdog, args=(srv, 0.01), daemon=True)
            hilo.start()
            self.assertTrue(srv.apagado.wait(3))
            hilo.join(2)
        self.assertEqual(len(fallos), 3)
        self.assertIn("una vuelta rara", salida.getvalue())

    def test_app4_puerto_en_uso_lo_dice_en_el_registro(self):
        """APP-4 (nota de D2): si el puerto está cogido, una línea llana en stderr (la ventana la guarda en
        servidor.log) y sale con 0 como siempre; otro fallo al abrir el puerto, su línea y código 1."""
        import errno
        for err, codigo, texto in ((errno.EADDRINUSE, 0, f"El puerto {server.PORT} ya está en uso"),
                                   (errno.EACCES, 1, f"No he podido abrir el puerto {server.PORT}")):
            salida = io.StringIO()
            with mock.patch.object(server, "ThreadingHTTPServer", side_effect=OSError(err, "x")), \
                    mock.patch.object(sys, "stderr", salida), self.assertRaises(SystemExit) as e:
                server.main()
            self.assertEqual(e.exception.code, codigo)
            self.assertIn(texto, salida.getvalue())

    def test_adios(self):
        self.assertEqual(self.call("/api/adios", {})[1], {"ok": True})
        self.assertAlmostEqual(server.LAST_PING, time.time() - 270, delta=5)
        self.assertIs(server.ADIOS, True)                     # (N1) la ventana está cerrada desde ya
        self.assertTrue(server.ventana_cerrada())
        self.assertFalse(server.debe_apagarse())
        with mock.patch.object(server.time, "time", return_value=time.time() + 40):
            self.assertTrue(server.debe_apagarse())
        # cualquier petición de la página después (se ha vuelto a abrir, otra pestaña): ya no está cerrada
        for peticion in (("/api/ping",), ("/api/ocupado",), ("/api/asistente/nueva", {})):
            self.call("/api/adios", {})
            self.call(*peticion)
            self.assertIs(server.ADIOS, False, peticion)
            self.assertFalse(server.ventana_cerrada())
        server.LAST_PING = time.time()

    def test_el_vigilante_no_apaga_con_una_tarea_en_marcha(self):
        class Srv:
            apagado = threading.Event()

            def shutdown(self):
                self.apagado.set()
        srv = Srv()
        server.LAST_PING = time.time() - 1000
        self.agente.conv = "abcdefabcdef"
        try:
            self.assertFalse(server.debe_apagarse())
            hilo = threading.Thread(target=server.watchdog, args=(srv, 0.02), daemon=True)
            hilo.start()
            self.assertFalse(srv.apagado.wait(0.2))           # con la tarea en marcha, no
            self.agente.conv = None
            self.assertTrue(srv.apagado.wait(2))              # al acabar, sí
            hilo.join(2)
        finally:
            self.agente.conv = None
            server.LAST_PING = time.time()

    def apagar(self, espera=8):
        """POST /api/apagar a un servidor propio; devuelve los segundos que tarda en dejar de servir (None si no para)."""
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        puerto = httpd.server_address[1]
        hilo = threading.Thread(target=httpd.serve_forever, daemon=True)
        hilo.start()
        try:
            with mock.patch.object(server, "PORT", puerto):
                req = urllib.request.Request(f"http://127.0.0.1:{puerto}/api/apagar", data=b"{}", method="POST",
                                             headers={"X-Token": server.TOKEN, "Host": f"127.0.0.1:{puerto}"})
                t0 = time.monotonic()
                with urllib.request.urlopen(req, timeout=5) as r:
                    self.assertEqual(json.loads(r.read()), {"ok": True})
                hilo.join(espera)
                return None if hilo.is_alive() else time.monotonic() - t0
        finally:
            if hilo.is_alive():
                httpd.shutdown()
            httpd.server_close()

    def test_apagar(self):
        server.RUN = run = RunQuieto()
        self.assertIsNotNone(self.apagar(3))                  # el servidor se ha apagado solo
        self.assertEqual(run.paradas, 1)
        # sin turno del Asistente en marcha no se llama a agente.parar(): una tarea que espera la respuesta a una pregunta
        # no está en marcha, se queda guardada para contestarla al volver a abrir
        self.assertNotIn(("parar",), self.agente.llamadas)

    def test_apagar_para_el_turno_en_marcha(self):
        self.agente.conv = "abcdefabcdef"

        def parar():
            self.agente.llamadas.append(("parar",))
            self.agente.conv = None                          # el turno acaba enseguida, como el de verdad
        with mock.patch.object(self.agente, "parar", parar):
            self.assertIsNotNone(self.apagar(3))
        self.assertEqual(self.agente.llamadas.count(("parar",)), 1)

    def test_apagar_espera_a_que_lo_parado_acabe_de_pararse(self):
        """La práctica parada escribe su Word a medias (y el turno su final) DESPUÉS de pedirle parar: el servidor no se
        cierra hasta que acaba (como mucho ESPERA_PARADA s), así no se queda un Word cortado a medio escribir."""
        class RunLento(RunQuieto):
            def stop(self):
                self.paradas += 1
                threading.Timer(1.0, setattr, (self, "status", "stopped")).start()
        server.RUN = run = RunLento()
        t = self.apagar()
        self.assertEqual(run.paradas, 1)
        self.assertIsNotNone(t)
        self.assertGreaterEqual(t, 0.9)                       # esperó a que se parase…
        self.assertLess(t, server.ESPERA_PARADA)              # …y no más
        # y el hilo del motor, si lo da (Run.hilo), también: su Word a medias va después de decir «stopped»
        hilo = threading.Thread(target=time.sleep, args=(1.0,), daemon=True)
        server.RUN = run = RunQuieto()
        run.hilo = hilo
        hilo.start()
        t = self.apagar()
        self.assertGreaterEqual(t, 0.9)
        self.assertFalse(hilo.is_alive())

    def test_apagar_espera_al_word_a_medias_del_motor_de_hoy(self):
        """Como el motor de verdad (engine.Run): su hilo corre `_main`, se lanza sin guardarlo, dice «stopped» y DESPUÉS
        escribe el Word a medias y el registro. El servidor encuentra ese hilo y no se cierra hasta que acaba."""
        escrito = threading.Event()

        class RunComoElMotor:
            def __init__(self):
                self.status, self.doc, self._stop = "running", {"id": "5e6f7a8b9c0d"}, threading.Event()
                threading.Thread(target=self._main, daemon=True).start()      # (engine.Run.__init__, sin guardarlo)

            def stop(self):
                self._stop.set()

            def _main(self):
                self._stop.wait(10)
                self.status = "stopped"                       # (engine.Run._main: primero «stopped»…)
                time.sleep(1.0)                               # …luego partial_docx() y write_record()
                escrito.set()
        server.RUN = RunComoElMotor()
        t = self.apagar()
        self.assertIsNotNone(t)
        self.assertTrue(escrito.is_set())                     # el Word a medias se ha escrito entero antes de cerrar
        self.assertGreaterEqual(t, 0.9)
        self.assertLess(t, server.ESPERA_PARADA + 1)
        # sin práctica viva (ni hilo), no espera nada de más
        server.RUN = RunQuieto(status="stopped")
        self.assertLess(self.apagar(), 1.5)

    def test_al_salir_deja_acabar_lo_que_se_acaba_de_parar(self):
        """Cuando el vigilante cierra el servidor, la práctica ya parada puede estar escribiendo aún su Word a medias:
        main() no sale hasta que su hilo acaba (si el motor lo da en Run.hilo; como mucho ESPERA_PARADA s)."""
        class Srv:
            def __init__(self, *a, **k):
                pass

            def serve_forever(self):
                return                                        # el vigilante acaba de llamar a shutdown()
        hilo = threading.Thread(target=time.sleep, args=(1.0,), daemon=True)
        server.RUN = run = RunQuieto(status="stopped")
        run.hilo = hilo
        paradas = []
        with mock.patch.object(server, "ThreadingHTTPServer", Srv), mock.patch.object(sys, "argv", ["server.py", "--stay"]), \
                mock.patch.object(server.signal, "signal"), mock.patch.object(server.eyes, "stop", lambda: paradas.append(1)), \
                mock.patch.object(conversaciones, "limpiar_vacias", lambda **k: None):
            hilo.start()
            t0 = time.monotonic()
            server.main()
        self.assertGreaterEqual(time.monotonic() - t0, 0.9)
        self.assertFalse(hilo.is_alive())
        self.assertEqual(paradas, [1])

    def test_apagar_no_espera_para_siempre(self):
        class RunTerco(RunQuieto):
            def stop(self):
                self.paradas += 1                            # nunca deja de estar «running»
        server.RUN = RunTerco()
        with mock.patch.object(server, "ESPERA_PARADA", 1.0):
            t = self.apagar()
            self.assertIsNotNone(t)
            self.assertTrue(1.0 <= t < 3.0, t)
            # la espera de main al salir comparte el tope con la de /api/apagar: no se suman (la ventana termina el
            # servidor a los 5 s de pedirle que se apague, y lo cortaría a medias)
            t0 = time.monotonic()
            server.esperar_a_que_pare()
            self.assertLess(time.monotonic() - t0, 0.5)

    def test_apagar_se_cierra_aunque_falle_el_agente(self):
        self.agente.conv = "abcdefabcdef"
        with mock.patch.object(self.agente, "parar", mock.Mock(side_effect=RuntimeError("x"))), \
                mock.patch.object(server, "ESPERA_PARADA", 0.5):
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
            puerto = httpd.server_address[1]
            hilo = threading.Thread(target=httpd.serve_forever, daemon=True)
            hilo.start()
            try:
                with mock.patch.object(server, "PORT", puerto):
                    req = urllib.request.Request(f"http://127.0.0.1:{puerto}/api/apagar", data=b"{}", method="POST",
                                                 headers={"X-Token": server.TOKEN, "Host": f"127.0.0.1:{puerto}"})
                    with self.assertRaises(urllib.error.HTTPError) as e:
                        urllib.request.urlopen(req, timeout=5)
                    self.assertEqual(e.exception.code, 500)
                    hilo.join(4)
                self.assertFalse(hilo.is_alive())             # quien pide apagar cuenta con que se cierre
            finally:
                if hilo.is_alive():
                    httpd.shutdown()
                httpd.server_close()
        self.agente.conv = None


class Estaticos(Base):
    def test_estaticos_nuevos_con_su_tipo(self):
        app = Path(self.tmp) / "app"
        (app / "web").mkdir(parents=True, exist_ok=True)
        for nombre in ("index.html", "app.js", "app.css", "asistente.js", "md.js", "asistente.css", "icono.svg", "secreto.txt"):
            (app / "web" / nombre).write_text(f"/* {nombre} */ __TOKEN__")
        (app / "server.py").write_text("no")
        with mock.patch.object(server, "APP", app):
            tipos = {"/asistente.js": "text/javascript; charset=utf-8", "/md.js": "text/javascript; charset=utf-8",
                     "/asistente.css": "text/css; charset=utf-8", "/icono.svg": "image/svg+xml",
                     "/app.js": "text/javascript; charset=utf-8", "/app.css": "text/css; charset=utf-8"}
            for ruta, tipo in tipos.items():
                code, datos, hs = self.call(ruta, token=False)
                self.assertEqual((code, hs["Content-Type"]), (200, tipo), ruta)
                self.assertIn(ruta[1:].encode(), datos)
            code, datos, hs = self.call("/", token=False)
            self.assertIn(server.TOKEN.encode(), datos)
            for ruta in ("/secreto.txt", "/index.html", "/web/app.js", "/../server.py", "/server.py", "/%2e%2e/server.py", "/favicon.ico"):
                self.assertEqual(self.call(ruta, token=False)[0], 404, ruta)


class PuestoCompartido(Base):
    def test_ocupar_adoptar_y_la_pestana_codigo(self):
        puesto = server.PUESTO
        self.assertIsInstance(puesto, server.Puesto)
        self.assertTrue(puesto.libre())
        self.assertIsNone(puesto.actual())
        confs = []

        def fabrica(conf):
            confs.append(conf)
            return RunQuieto({"id": "5e6f7a8b9c0d"})
        run = puesto.ocupar(fabrica)
        self.assertIs(server.RUN, run)
        self.assertIs(puesto.actual(), run)
        self.assertEqual(set(confs[0]), {"layout", "settings", "out"})
        self.assertEqual((confs[0]["layout"], confs[0]["out"]), ("es", server.OUT))
        self.assertEqual(set(confs[0]["settings"]), {"uac_auto", "latido", "plantilla"})
        self.assertFalse(puesto.libre())
        with self.assertRaises(conversaciones.Ocupado) as e:
            puesto.ocupar(fabrica)
        self.assertEqual(str(e.exception), "Ya hay una práctica ejecutándose.")
        self.assertIs(puesto.adoptar("5e6f7a8b9c0d"), run)
        self.assertIsNone(puesto.adoptar("000000000000"))
        # la pestaña Código ve la misma plaza ocupada
        doc = puesto.guardar_doc({"practica": "T1", "titol": "Prova", "steps": [{"fn": "espera", "a": ["1"]}]})
        self.assertEqual(self.call("/api/run/start", {"id": doc["id"], "from": 0})[0], 409)
        run.status = "done"
        self.assertTrue(puesto.libre())
        self.assertIsNone(puesto.adoptar("5e6f7a8b9c0d"))
        self.assertEqual(puesto.cargar_doc(doc["id"])["practica"], "T1")
        self.assertEqual(puesto.errores_doc({"practica": "T1", "titol": "P", "steps": [{"fn": "executa", "a": ["", "x"]}]}) != [], True)
        with self.assertRaises(ValueError):
            puesto.cargar_doc("../x")

    def test_main_le_da_el_puesto_al_agente(self):
        class Parado(Exception):
            pass
        srv = mock.MagicMock()
        srv.serve_forever.side_effect = Parado
        with mock.patch.object(server, "ThreadingHTTPServer", return_value=srv), \
                mock.patch.object(server.signal, "signal"), mock.patch.object(server.eyes, "stop"), \
                mock.patch.object(server.sys, "argv", ["server.py", "--stay"]):
            with self.assertRaises(Parado):
                server.main()
        self.assertIn(("iniciar", server.PUESTO), self.agente.llamadas)


if __name__ == "__main__":
    unittest.main()
