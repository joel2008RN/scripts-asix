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
import ia_local  # noqa: E402
import server  # noqa: E402
from conversaciones import CANAL  # noqa: E402

try:                       # el peligro.py de verdad si ya está relleno; si aún es la cara, el doble
    sys.modules["peligro"].quitar_claves("x")
    sys.modules["peligro"].quitar_contrasenas("x")
    PELIGRO = sys.modules["peligro"]
except (AttributeError, NotImplementedError):
    PELIGRO = _doble("peligro")

CLAVE = "nvapi-" + "PRUEBAclavedeprueba0123456789"      # inventada, con forma de clave de NVIDIA
# CONTRATO-PC2 §5.1: el interruptor «ordenador» (apagado por defecto) lo pone conversaciones.py, que es del otro equipo.
# Mientras su AJUSTES no lo tenga, lo esperado va sin él; en cuanto lo tenga, tiene que salir False
AJ_PC = {"ordenador": False} if "ordenador" in conversaciones.AJUSTES else {}
OCUPADO = "Ya estoy con otra tarea. Espera a que acabe o pulsa «Parar»."


class AgenteFalso:
    """Lo que server.py usa de agente.py (CONTRATOS §B). `enviar` lanza un turno en un hilo que emite `guion` por el CANAL."""

    def __init__(self):
        self.llamadas, self.conv, self.pausa, self.soltar = [], None, 0.0, None
        self.guion = [{"tipo": "pensando", "texto": "Pensando…"}, {"tipo": "fin_turno", "estado_tarea": None}]
        # el ordenador de la persona (CONTRATO-PC2 §1): la tarjeta que espera, el diario de cada conversación y si la
        # tarea en marcha lo está usando
        self.tarjeta, self.diarios, self.usando_pc, self.falla_confirmar = None, {}, False, None

    def iniciar(self, puesto):
        self.llamadas.append(("iniciar", puesto))

    def ocupado(self):
        return {"conv": self.conv, "tarea": "3c4d5e6f7a8b" if self.conv else None, "practica": False,
                "pc": bool(self.conv) and self.usando_pc}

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

    def confirmar(self, cid, si=None, *, respuesta=None, id=None):
        if respuesta is None:                                # la forma de siempre (posicional, como hoy)
            self.llamadas.append(("confirmar", cid, si))
            return
        self.llamadas.append(("confirmar_pc", cid, respuesta, id))
        if self.falla_confirmar:
            raise ValueError(self.falla_confirmar)
        if id != self.tarjeta:                               # (como el buzón: otra clave o ninguna espera)
            raise ValueError("Esa tarjeta ya no vale.")

    def diario_pc(self, cid):
        self.llamadas.append(("diario_pc", cid))
        return self.diarios.get(cid) or {"tarea": None, "lista": []}

    def deshacer_pc(self, cid, ident):
        self.llamadas.append(("deshacer_pc", cid, ident))
        d = self.diarios.get(cid)
        if not d:
            raise ValueError("No hay nada que deshacer en esta conversación.")
        fila = next((x for x in d["lista"] if x["id"] == ident), None)
        if fila is None:
            return {"estado": "no_puedo", "texto": "Eso no es de esta tarea.", "lista": d["lista"]}
        fila.update(deshecho=True, se_puede=False)
        return {"estado": "hecho", "texto": "Deshecho: " + fila["texto"], "lista": d["lista"]}

    def reintentar(self, cid, desde):
        self.llamadas.append(("reintentar", cid, desde))
        if desde > 9:
            raise ValueError("No se puede reintentar desde ese paso.")
        return {"turno": "1a2b3c4d5e6f"}

    def parar(self):
        self.llamadas.append(("parar",))


class MotoresFalso:
    """Lo que server.py usa de motores.py (CONTRATOS §A), sin red ni archivo de claves."""
    SERVICIOS = ("gemini", "nvidia", "local")

    def __init__(self, suelta=False):
        self.claves, self.on, self.preferido, self.suelta = {}, {}, "nvidia", suelta
        self.buscador = ""
        self.llamadas = []

    def estado(self):
        def uno(s):
            k = self.claves.get(s, "")
            return {"puesta": bool(k), "final": (k if self.suelta else "…" + k[-4:]) if k else "", "usar": self.on.get(s, bool(k)),
                    "listo": bool(k), "por_que": "" if k else "Sin clave."}
        kb = self.buscador
        return {"roto": False, "hay_motor": bool(self.claves), "preferido": self.preferido, "en_uso": next(iter(self.claves), ""),
                "servicios": {s: uno(s) for s in self.SERVICIOS}, "uso": {"hoy": 312, "tope": 1500},
                "buscador": {"puesta": bool(kb), "final": (kb if self.suelta else "…" + kb[-4:]) if kb else "",
                             "no_vale": False, "por_que": ""}}

    def guardar_clave_buscador(self, clave):
        self.llamadas.append(("guardar_clave_buscador",))
        clave = clave.strip()
        if not 16 <= len(clave) <= 200:
            return {"ok": False, "aviso": "La clave tiene que tener entre 16 y 200 letras."}
        self.buscador = clave
        return {"ok": True, "aviso": ""}

    def quitar_clave_buscador(self):
        self.llamadas.append(("quitar_clave_buscador",))
        self.buscador = ""

    def guardar_clave(self, s, clave):
        self.llamadas.append(("guardar_clave", s))
        if s == "local":
            raise ValueError("La IA integrada no lleva clave.")
        clave = clave.strip()
        if not 20 <= len(clave) <= 200:
            return {"ok": False, "aviso": "La clave tiene que tener entre 20 y 200 letras."}
        self.claves[s] = clave
        rara = s == "nvidia" and not clave.startswith("nvapi-")
        return {"ok": True, "aviso": "Las claves de NVIDIA suelen empezar por nvapi-" if rara else ""}

    def usar(self, s, on):
        self.llamadas.append(("usar", s, on))
        self.on[s] = on

    def quitar_clave(self, s):
        self.llamadas.append(("quitar_clave", s))
        self.claves.pop(s, None)

    def poner_preferido(self, s):
        self.preferido = s

    def probar(self, s):
        if s not in self.SERVICIOS:
            raise ValueError("servicio desconocido")
        return {"ok": True, "segundos": 1.8, "modelo": "gemini-3.8-flash", "por_que": ""}


class IaLocalFalso:
    """Lo que server.py usa de ia_local.py (CONTRATO §11), sin procesos ni descargas: apuntan lo que se les pide."""
    NOMBRES = ("estado", "plan", "instalando", "quitando", "instalar", "cancelar", "quitar", "parar", "limpiar_huerfanos")

    def __init__(self):
        self.llamadas, self.apto, self.en_curso, self.fase = [], True, False, "nada"
        self.motivo = "Este PC tiene poca memoria para llevar una IA dentro. Usa una clave gratuita (es gratis y va mejor)."
        self.limpio, self.suelta_parar, self.falla_parar = threading.Event(), None, False

    def plan(self, eq=None):
        self.llamadas.append("plan")
        return {"apto": self.apto, "motivo": "" if self.apto else self.motivo, "donde": "procesador", "hilos": 2,
                "contexto": 16384, "lenta": True, "aviso": "", "baja_mb": 5600, "ocupa_mb": 4000}

    def estado(self):
        pl = self.plan()
        self.llamadas.pop()                                 # (mirar el estado no cuenta como llamada de la prueba)
        return {"fase": self.fase, "instalada": self.fase == "lista", "paso": 0, "hecho_mb": 0, "total_mb": 0,
                "texto": "" if self.fase == "nada" else self.fase, "error": "", "modelo": "Nemotron 3.5 Bolt", "version": "0.40.25",
                "ocupa_mb": 4000, "en_marcha": False, "donde": "procesador", "plan": pl}

    def instalando(self):
        return self.en_curso

    def quitando(self):
        return self.en_curso and self.fase == "quitando"

    def instalar(self):
        self.llamadas.append("instalar")
        if self.en_curso or not self.apto:
            return False
        self.en_curso, self.fase = True, "bajando_programa"
        return True

    def cancelar(self):
        self.llamadas.append("cancelar")
        hubo, self.en_curso = self.en_curso, False
        return hubo

    def quitar(self):
        self.llamadas.append("quitar")
        self.fase = "quitando"
        return True

    def parar(self):
        self.llamadas.append("parar")
        if self.suelta_parar is not None:
            self.suelta_parar.wait(10)
        if self.falla_parar:
            raise RuntimeError("no se deja parar")

    def limpiar_huerfanos(self):
        self.llamadas.append("limpiar_huerfanos")
        self.limpio.set()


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
        # la IA integrada de mentira: ninguna prueba arranca, descarga ni para un proceso de verdad (las funciones de
        # ia_local.py se parchean una a una: si el módulo de verdad perdiera alguna que usa el servidor, esto fallaría)
        self.ia = IaLocalFalso()
        self.enterContext(mock.patch.multiple(ia_local, **{n: getattr(self.ia, n) for n in IaLocalFalso.NOMBRES}))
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

    CLAVE_BUSCADOR = "clave-de-prueba-buscador-" + "0003"

    def test_la_clave_del_buscador_entra_y_no_vuelve(self):
        k = self.CLAVE_BUSCADOR
        code, r, _ = self.call("/api/asistente/claves", {"servicio": "buscador", "clave": f"  {k} "})
        self.assertEqual((code, r["ok"], r["aviso"]), (200, True, ""))
        self.assertEqual(r["estado"]["buscador"]["final"], "…0003")
        self.assertEqual(self.motores.buscador, k)
        self.assertNotIn(k, json.dumps(r))
        self.assertNotIn(k, json.dumps(self.call("/api/asistente/estado")[1]))
        self.motores.suelta = True                      # aunque el motor la soltara, la respuesta no la lleva
        raw = self.call("/api/asistente/claves", {"servicio": "buscador", "clave": k})[1]
        self.assertNotIn(k, json.dumps(raw))
        self.motores.suelta = False
        code, r, _ = self.call("/api/asistente/claves", {"servicio": "buscador", "clave": "corta"})
        self.assertEqual((code, r["ok"], r["aviso"]), (200, False, "La clave tiene que tener entre 16 y 200 letras."))
        self.assertNotIn("corta", json.dumps(r))
        r = self.call("/api/asistente/claves", {"servicio": "buscador", "quitar": True})[1]
        self.assertEqual((r["ok"], r["estado"]["buscador"]["puesta"], self.motores.buscador), (True, False, ""))
        # no es un motor: ni se enciende, ni va sin clave ni sin nada, ni con una clave que no es texto
        for malo in ({"servicio": "buscador"}, {"servicio": "buscador", "usar": True}, {"servicio": "buscador", "clave": 5}):
            self.assertEqual(self.call("/api/asistente/claves", malo)[0], 400, malo)
        self.assertEqual(self.call("/api/asistente/probar", {"servicio": "buscador"})[0], 400)

    def test_un_error_al_guardar_la_del_buscador_no_la_ensena(self):
        def revienta(c):
            raise RuntimeError(f"no puedo guardar {c}")
        self.motores.guardar_clave_buscador = revienta
        code, r, _ = self.call("/api/asistente/claves", {"servicio": "buscador", "clave": self.CLAVE_BUSCADOR})
        self.assertEqual(code, 500)
        self.assertNotIn(self.CLAVE_BUSCADOR, json.dumps(r))

    def test_la_del_buscador_con_el_motores_de_verdad(self):
        import motores as real
        import testkit_asistente
        k = self.CLAVE_BUSCADOR
        with testkit_asistente.servicios_falsos() as ruta, mock.patch.object(server, "motores", real):
            code, r, _ = self.call("/api/asistente/claves", {"servicio": "buscador", "clave": k})
            self.assertEqual((code, r["ok"], r["estado"]["buscador"]["final"]), (200, True, "…0003"))
            self.assertNotIn(k, json.dumps(r))
            self.assertNotIn(k, json.dumps(self.call("/api/asistente/estado")[1]))
            self.assertEqual(json.loads(ruta.read_text(encoding="utf-8"))["clave_buscador"], k)
            self.assertEqual(oct(ruta.stat().st_mode & 0o777), "0o600")
            r = self.call("/api/asistente/claves", {"servicio": "buscador", "quitar": True})[1]
            self.assertEqual(r["estado"]["buscador"]["puesta"], False)
            self.assertNotIn("clave_buscador", json.loads(ruta.read_text(encoding="utf-8")))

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
        self.assertEqual((r["ajustes"], r["ocupado"], r["pdf"]), ({"arranque": "cuenta", "segundos": 5, "buscar": True, **AJ_PC},
                                                                  {"conv": None, "tarea": None, "practica": False, "pc": False},
                                                                  bool(shutil.which("pdftotext"))))
        self.assertEqual(r["preferido"], "nvidia")
        code, r, _ = self.call("/api/asistente/ajustes", {"preferido": "gemini", "arranque": "clic", "segundos": 7})
        self.assertEqual(r, {"ok": True, "ajustes": {"arranque": "clic", "segundos": 7, "buscar": True, **AJ_PC}, "preferido": "gemini"})
        code, r, _ = self.call("/api/asistente/ajustes", {"preferido": "nvidia", "segundos": 99})
        self.assertEqual((code, self.motores.preferido), (400, "gemini"))      # lo malo no deja nada a medias
        self.assertEqual(self.call("/api/asistente/ajustes", {"preferido": "openai"})[0], 400)
        self.assertEqual(self.call("/api/asistente/ajustes", {})[1]["ajustes"],
                         {"arranque": "clic", "segundos": 7, "buscar": True, **AJ_PC})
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
    def test_solo_tres_sitios(self):
        self.assertEqual(self.call("/api/asistente/abrir", {"sitio": "gemini"})[:2], (200, {"ok": True}))
        self.assertEqual(self.call("/api/asistente/abrir", {"sitio": "nvidia"})[:2], (200, {"ok": True}))
        self.assertEqual(self.call("/api/asistente/abrir", {"sitio": "buscador"})[:2], (200, {"ok": True}))
        for malo in ("https://evil.com", "file:///etc/passwd", "google", "", None):
            self.assertEqual(self.call("/api/asistente/abrir", {"sitio": malo})[0], 400, malo)
        self.assertEqual(self.abiertos, ["https://aistudio.google.com/apikey", "https://build.nvidia.com",
                                         "https://dashboard.exa.ai/mcp-key"])


class Cierre(Base):
    def test_ocupado(self):
        # (APP-7) la huella del código con que arrancó este servidor, de la misma cuenta que la ventana (ventana.huella()). Se
        # compara con la guardada al arrancar y no con la de ahora: si alguien edita un archivo durante la prueba, la de ahora cambia
        self.assertRegex(server.HUELLA, r"^[0-9a-f]{16}$")
        h = {"huella": server.HUELLA, "esperando": False,
             "espera_alumno": 900, "vigila_tarea": True}          # (N1) lo que se espera al alumno con la ventana cerrada
        self.assertEqual(self.call("/api/ocupado")[1], {"ocupado": False, "que": "", **h})
        server.RUN = RunQuieto()
        self.assertEqual(self.call("/api/ocupado")[1], {"ocupado": True, "que": "práctica", **h})
        self.agente.conv = "abcdefabcdef"
        # (C1) la práctica de «Código» sigue a la vez: se dice también, para que la ventana no prometa cerrarse antes
        self.assertEqual(self.call("/api/ocupado")[1], {"ocupado": True, "que": "tarea", "tambien": ["práctica"], **h})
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
        # la práctica que lanzó la tarea es la que espera (agente.ocupado()["practica"]: es parte de la tarea)
        server.RUN = RunQuieto(status="waiting")
        with mock.patch.object(self.agente, "ocupado", lambda: {"conv": cid, "tarea": t, "practica": True}):
            self.assertEqual(oc(), ("tarea", True))
        # (C1) la de «Código» (no la de la tarea) espera mientras la tarea trabaja: es ella la que espera
        self.assertEqual(oc(), ("práctica", True))
        self.assertEqual(self.call("/api/ocupado")[1]["tambien"], ["tarea"])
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

    # ------------------------------------------------------------ la IA integrada al arrancar y al salir

    class _Srv:
        """Un servidor de mentira para `main()`: `serve_forever` hace lo que se le diga y vuelve."""
        accion = None

        def __init__(self, *a, **k):
            pass

        def serve_forever(self):
            if type(self).accion:
                type(self).accion()

    def correr_main(self, accion=None, eyes_stop=None, argv=("server.py", "--stay")):
        """`main()` con un servidor de mentira cuyo `serve_forever` ejecuta `accion`; devuelve los manejadores de señal."""
        manejadores = {}
        srv = type("Srv", (self._Srv,), {"accion": staticmethod(accion) if accion else None})
        with mock.patch.object(server, "ThreadingHTTPServer", srv), mock.patch.object(sys, "argv", list(argv)), \
                mock.patch.object(server.signal, "signal", lambda sig, f: manejadores.__setitem__(sig, f)), \
                mock.patch.object(server.eyes, "stop", eyes_stop or (lambda: None)), \
                mock.patch.object(conversaciones, "limpiar_vacias", lambda **k: None):
            server.main()
        return manejadores

    def test_al_arrancar_limpia_huerfanos_sin_retrasar_el_arranque(self):
        suelta, visto = threading.Event(), []
        self.ia.limpiar_huerfanos = lambda: (self.ia.llamadas.append("limpiar_huerfanos"), suelta.wait(10))
        with mock.patch.object(ia_local, "limpiar_huerfanos", self.ia.limpiar_huerfanos):
            t0 = time.monotonic()
            self.correr_main(lambda: visto.append(time.monotonic() - t0))      # (lo que tarda en estar sirviendo)
            self.assertLess(visto[0], 1.0)                   # el arranque no esperó a que acabara de limpiar
            self.assertEqual(self.ia.llamadas.count("limpiar_huerfanos"), 1)
            suelta.set()

    def test_limpiar_huerfanos_con_fallo_no_impide_arrancar(self):
        servido = []
        salida = io.StringIO()
        with mock.patch.object(ia_local, "limpiar_huerfanos", mock.Mock(side_effect=RuntimeError("roto"))), \
                mock.patch.object(sys, "stderr", salida):
            self.correr_main(lambda: servido.append(1))
            time.sleep(0.2)
        self.assertEqual(servido, [1])

    def test_con_el_puerto_ocupado_no_toca_el_proceso_de_otra_copia(self):
        """Si ya hay otra copia (el puerto está cogido), no se limpia nada: su proceso de la IA integrada es suyo."""
        with mock.patch.object(server, "ThreadingHTTPServer", side_effect=OSError(98, "x")), \
                mock.patch.object(sys, "stderr", io.StringIO()), self.assertRaises(SystemExit):
            server.main()
        self.assertEqual(self.ia.llamadas, [])

    def test_al_salir_corta_la_instalacion_y_para_la_ia_integrada(self):
        self.ia.en_curso = True
        paradas = []
        self.correr_main(eyes_stop=lambda: paradas.append("eyes"))
        self.assertEqual(self.ia.llamadas[-2:], ["cancelar", "parar"])        # primero corta lo que baja, luego para
        self.assertFalse(self.ia.en_curso)
        self.assertEqual(paradas, ["eyes"])

    def test_al_salir_por_la_senal_de_terminar_tambien_para(self):
        """SIGTERM → sys.exit(0) → el `finally` de main: se para la IA integrada y el servidor sale con 0."""
        manejadores = {}

        def servir():
            manejadores[server.signal.SIGTERM]()             # llega la señal en mitad de serve_forever
            self.fail("la señal tenía que sacar al servidor")
        with mock.patch.object(server, "ThreadingHTTPServer", type("S", (self._Srv,), {"accion": staticmethod(servir)})), \
                mock.patch.object(sys, "argv", ["server.py", "--stay"]), \
                mock.patch.object(server.signal, "signal", lambda sig, f: manejadores.__setitem__(sig, f)), \
                mock.patch.object(server.eyes, "stop"), mock.patch.object(conversaciones, "limpiar_vacias", lambda **k: None), \
                self.assertRaises(SystemExit) as e:
            server.main()
        self.assertEqual(e.exception.code, 0)
        self.assertEqual(self.ia.llamadas[-2:], ["cancelar", "parar"])

    def test_si_parar_falla_o_se_cuelga_el_servidor_se_cierra_igual(self):
        paradas = []
        self.ia.falla_parar = True
        with mock.patch.object(sys, "stderr", io.StringIO()):
            self.correr_main(eyes_stop=lambda: paradas.append(1))
        self.assertEqual((self.ia.llamadas[-1], paradas), ("parar", [1]))
        # y una parada que no acaba no retiene al servidor más que el plazo corto
        self.ia.falla_parar, self.ia.suelta_parar = False, threading.Event()
        self.addCleanup(self.ia.suelta_parar.set)
        with mock.patch.object(server, "ESPERA_IA_LOCAL", 0.3):
            t0 = time.monotonic()
            self.correr_main(eyes_stop=lambda: paradas.append(2))
            self.assertLess(time.monotonic() - t0, 2.0)
        self.assertEqual(paradas, [1, 2])
        # y un fallo al cancelar tampoco impide parar
        self.ia.suelta_parar = None
        with mock.patch.object(ia_local, "cancelar", mock.Mock(side_effect=RuntimeError("x"))), \
                mock.patch.object(sys, "stderr", io.StringIO()):
            self.correr_main()
        self.assertEqual(self.ia.llamadas[-1], "parar")

    def test_apagar_corta_la_instalacion_y_para_la_ia_integrada(self):
        self.ia.en_curso = True
        t = self.apagar(5)
        self.assertIsNotNone(t)                               # el servidor se ha cerrado
        self.assertIn("cancelar", self.ia.llamadas)
        self.assertEqual(self.ia.llamadas[-1], "parar")
        self.assertLess(t, 3.0)
        # con la parada colgada, /api/apagar cierra igual (no espera más que el plazo corto)
        self.ia.llamadas.clear()
        self.ia.suelta_parar = threading.Event()
        self.addCleanup(self.ia.suelta_parar.set)
        with mock.patch.object(server, "ESPERA_IA_LOCAL", 0.6):
            t = self.apagar(5)
        self.assertIsNotNone(t)
        self.assertLess(t, 3.0)
        # y con un fallo al cancelar o al parar, también
        self.ia.suelta_parar.set()                            # (la parada colgada de antes acaba aquí, sin fallo)
        time.sleep(0.2)
        self.ia.suelta_parar, self.ia.falla_parar = None, True
        with mock.patch.object(sys, "stderr", io.StringIO()):
            self.assertIsNotNone(self.apagar(5))

    def test_la_instalacion_en_curso_no_alarga_el_cierre(self):
        """Una instalación cuenta como «ocupado», pero al pedir apagar se corta y el cierre no la espera de más."""
        def instalando():
            return True                                       # no acaba ni cancelada: el tope de ESPERA_PARADA manda
        with mock.patch.object(ia_local, "instalando", instalando), mock.patch.object(server, "ESPERA_PARADA", 0.5):
            t = self.apagar(5)
        self.assertIsNotNone(t)
        self.assertLess(t, 3.0)
        self.assertIn("parar", self.ia.llamadas)


RUTAS_IA = ("/api/asistente/ia_local/instalar", "/api/asistente/ia_local/cancelar", "/api/asistente/ia_local/quitar")
QUITAR_OCUPADO = "Ahora mismo el Asistente está trabajando. Espera a que termine para quitarla."


TARJETA_PC = "c-0a1b2c3d4e5f"
FILAS_PC = [{"id": "d12", "op": "archivos.mover", "texto": "Mover 3 archivos a ~/Descargas/PDF", "cuando": "10:31",
             "deshecho": False, "se_puede": True, "clave": "/home/alguien/Descargas"},
            {"id": "g3", "op": "archivos.crear", "texto": "Crear la carpeta PDF", "cuando": "10:30", "deshecho": True,
             "se_puede": False}]


class OrdenadorPC(Base):
    """CONTRATO-PC2 §3.4, §4 y §5.3: la tarjeta del ordenador con «Solo esta vez / Siempre / No», el panel «En tu
    ordenador» con Deshacer y el interruptor de Ajustes. El servidor solo comprueba y traduce; el agente es de mentira."""

    def pc(self):
        return [x for x in self.agente.llamadas if x[0] in ("confirmar", "confirmar_pc", "diario_pc", "deshacer_pc")]

    def test_confirmar_forma_de_siempre_igual(self):
        cid = self.conv()
        for si in (True, False):
            self.assertEqual(self.call("/api/asistente/confirmar", {"conv": cid, "si": si})[:2], (200, {"ok": True}))
        for malo in ("no", 1, 0, None, "vez"):
            self.assertEqual(self.call("/api/asistente/confirmar", {"conv": cid, "si": malo})[:2], (400, {"error": server.NO_VALE}), malo)
        self.assertEqual(self.call("/api/asistente/confirmar", {"conv": cid})[0], 400)
        # posicional y sin nada más, como hoy (un agente de antes también la entiende)
        self.assertEqual(self.pc(), [("confirmar", cid, True), ("confirmar", cid, False)])

    def test_confirmar_tarjeta_pc(self):
        cid = self.conv()
        self.agente.tarjeta = TARJETA_PC
        for resp in ("vez", "siempre", "no"):
            r = self.call("/api/asistente/confirmar", {"conv": cid, "id": TARJETA_PC, "respuesta": resp})
            self.assertEqual(r[:2], (200, {"ok": True}), resp)
        self.assertEqual(self.pc(), [("confirmar_pc", cid, r, TARJETA_PC) for r in ("vez", "siempre", "no")])

    def test_confirmar_tarjeta_pc_mal_formada_no_llega_al_agente(self):
        cid = self.conv()
        self.agente.tarjeta = TARJETA_PC
        malos = [{"id": i, "respuesta": "vez"} for i in ("c-0A1B2C3D4E5F", "c-0a1b2c3d4e5", "c-0a1b2c3d4e5f0", "x-0a1b2c3d4e5f",
                                                          "t0a1b2c3d4e5f6789", "c-0a1b2c3d4e5f\n", "../c-0a1b2c3d4e5f", "", 5,
                                                          None, ["c-0a1b2c3d4e5f"])]
        malos += [{"id": TARJETA_PC, "respuesta": r} for r in ("si", "sí", "Siempre", "VEZ", "", " vez", True, False, 1, None,
                                                               ["vez"], {"vez": 1})]
        malos += [{"id": TARJETA_PC}, {"respuesta": "vez"},
                  {"id": TARJETA_PC, "respuesta": "vez", "si": True},          # las dos formas a la vez
                  {"id": TARJETA_PC, "respuesta": "no", "si": False}, {"respuesta": "vez", "si": True}]
        for m in malos:
            r = self.call("/api/asistente/confirmar", {"conv": cid, **m})
            self.assertEqual(r[:2], (400, {"error": server.NO_VALE}), m)
        self.assertEqual(self.call("/api/asistente/confirmar", {"conv": "../x", "id": TARJETA_PC, "respuesta": "vez"})[0], 400)
        self.assertEqual(self.pc(), [])

    def test_confirmar_tarjeta_pc_que_ya_no_vale(self):
        cid = self.conv()
        self.agente.tarjeta = "c-ffffffffffff"                # la que espera es otra (de otra tarea o de antes de reiniciar)
        r = self.call("/api/asistente/confirmar", {"conv": cid, "id": TARJETA_PC, "respuesta": "vez"})
        self.assertEqual(r[:2], (400, {"error": "Esa tarjeta ya no vale."}))
        self.agente.tarjeta, self.agente.falla_confirmar = TARJETA_PC, "No hay nada que confirmar."
        r = self.call("/api/asistente/confirmar", {"conv": cid, "id": TARJETA_PC, "respuesta": "no"})
        self.assertEqual(r[:2], (400, {"error": "No hay nada que confirmar."}))      # el texto del agente, tal cual

    def test_confirmar_tarjeta_pc_con_un_agente_de_antes(self):
        cid = self.conv()
        viejo = []
        with mock.patch.object(self.agente, "confirmar", lambda cid_, si: viejo.append((cid_, si))):
            r = self.call("/api/asistente/confirmar", {"conv": cid, "id": TARJETA_PC, "respuesta": "vez"})
            self.assertEqual(r[:2], (400, {"error": "Esa tarjeta ya no vale."}))      # ni un 500 ni un «sí» por error
            self.assertEqual(self.call("/api/asistente/confirmar", {"conv": cid, "si": True})[0], 200)
        self.assertEqual(viejo, [(cid, True)])

    def test_diario_con_el_motivo_de_por_que_aun_no(self):
        # (I.2) una fila de la que depende otra posterior sin deshacer llega con se_puede false y su motivo; el motivo no
        # sale en una fila que se puede deshacer o ya deshecha, pasa por el filtro de claves y va recortado
        cid = self.conv()
        motivo = "Deshaz antes: «Mover «foto.png» a «Fotos»»."
        filas = [dict(FILAS_PC[0], se_puede=False, motivo=motivo + " " + CLAVE),
                 dict(FILAS_PC[0], id="d13", se_puede=True, motivo="no sale"),
                 dict(FILAS_PC[1], motivo="tampoco"),
                 dict(FILAS_PC[0], id="d14", se_puede=False, motivo="x" * 900)]
        self.agente.diarios[cid] = {"tarea": "3c4d5e6f7a8b", "lista": filas}
        code, r, _ = self.call("/api/asistente/pc/diario", {"conv": cid})
        self.assertEqual(code, 200)
        self.assertEqual(r["lista"][0]["motivo"], motivo + " (clave quitada)")
        self.assertFalse(r["lista"][0]["se_puede"])
        self.assertNotIn("motivo", r["lista"][1])
        self.assertNotIn("motivo", r["lista"][2])
        self.assertEqual(len(r["lista"][3]["motivo"]), 300)
        self.assertNotIn(CLAVE, json.dumps(r))

    def test_diario_sin_sesion_y_con_filas(self):
        cid = self.conv()
        code, r, _ = self.call("/api/asistente/pc/diario", {"conv": cid})
        self.assertEqual((code, r), (200, {"ok": True, "tarea": None, "lista": []}))
        filas = [dict(FILAS_PC[0], texto=FILAS_PC[0]["texto"] + " " + CLAVE), dict(FILAS_PC[1])]
        self.agente.diarios[cid] = {"tarea": "3c4d5e6f7a8b", "lista": filas}
        code, r, _ = self.call("/api/asistente/pc/diario", {"conv": cid})
        self.assertEqual((code, r["ok"], r["tarea"]), (200, True, "3c4d5e6f7a8b"))
        self.assertEqual([x["id"] for x in r["lista"]], ["d12", "g3"])                # el orden del agente (lo nuevo, primero)
        for x in r["lista"]:
            self.assertEqual(set(x), {"id", "op", "texto", "cuando", "deshecho", "se_puede"})      # nada más del agente
        self.assertNotIn(CLAVE, json.dumps(r))
        self.assertNotIn("/home/", json.dumps(r))
        self.assertEqual(r["lista"][0]["texto"], "Mover 3 archivos a ~/Descargas/PDF (clave quitada)")
        self.assertEqual([(x["deshecho"], x["se_puede"]) for x in r["lista"]], [(False, True), (True, False)])
        for malo in ("../x", "ABCDEF123456", None, 5):
            self.assertEqual(self.call("/api/asistente/pc/diario", {"conv": malo})[0], 400, malo)
        self.assertEqual(self.call("/api/asistente/pc/diario", {})[0], 400)
        # una tarea que no tiene la forma de un id no sale; un agente de antes, panel vacío
        self.agente.diarios[cid]["tarea"] = "../otra"
        self.assertIsNone(self.call("/api/asistente/pc/diario", {"conv": cid})[1]["tarea"])
        with mock.patch.object(server, "agente", types.SimpleNamespace(ocupado=self.agente.ocupado)):
            self.assertEqual(self.call("/api/asistente/pc/diario", {"conv": cid})[1], {"ok": True, "tarea": None, "lista": []})

    def test_deshacer(self):
        cid = self.conv()
        code, r, _ = self.call("/api/asistente/pc/deshacer", {"conv": cid, "id": "d12"})
        self.assertEqual((code, r), (400, {"error": "No hay nada que deshacer en esta conversación."}))      # sin Sesion
        self.agente.diarios[cid] = {"tarea": "3c4d5e6f7a8b", "lista": [dict(x) for x in FILAS_PC]}
        code, r, _ = self.call("/api/asistente/pc/deshacer", {"conv": cid, "id": "d12"})
        self.assertEqual(code, 200)
        self.assertEqual((r["ok"], r["estado"], r["texto"]), (True, "hecho", "Deshecho: Mover 3 archivos a ~/Descargas/PDF"))
        self.assertEqual([(x["id"], x["deshecho"], x["se_puede"]) for x in r["lista"]], [("d12", True, False), ("g3", True, False)])
        self.assertNotIn("clave", r["lista"][0])
        self.assertEqual(self.call("/api/asistente/pc/deshacer", {"conv": cid, "id": "g999"})[1]["estado"], "no_puedo")
        antes = len(self.pc())
        for malo in ("../", "../d1", "x1", "d", "g", "d1234567890", "D1", "d-1", "d1\n", " d1", "d1 ", "", 5, None, ["d1"]):
            r = self.call("/api/asistente/pc/deshacer", {"conv": cid, "id": malo})
            self.assertEqual(r[:2], (400, {"error": server.NO_VALE}), malo)
        self.assertEqual(self.call("/api/asistente/pc/deshacer", {"conv": "../x", "id": "d1"})[0], 400)
        self.assertEqual(len(self.pc()), antes)                # ninguno de los malos llegó al agente
        self.assertIn(("deshacer_pc", cid, "d12"), self.agente.llamadas)

    def test_las_rutas_nuevas_miran_testigo_origen_y_host(self):
        cid = self.conv()
        self.agente.tarjeta = TARJETA_PC
        self.agente.diarios[cid] = {"tarea": "3c4d5e6f7a8b", "lista": [dict(x) for x in FILAS_PC]}
        pedidas = [("/api/asistente/pc/diario", {"conv": cid}), ("/api/asistente/pc/deshacer", {"conv": cid, "id": "d12"}),
                   ("/api/asistente/confirmar", {"conv": cid, "id": TARJETA_PC, "respuesta": "siempre"}),
                   ("/api/asistente/ajustes", {"ordenador": True})]
        guardados = []
        with mock.patch.object(conversaciones, "guardar_ajustes", lambda c: guardados.append(c) or {}):
            for ruta, cuerpo in pedidas:
                self.assertEqual(self.call(ruta, cuerpo, token=False)[0], 403, ruta)
                self.assertEqual(self.call(ruta, cuerpo, headers={"Host": f"evil.com:{self.port}"})[0], 403, ruta)
                for origen in ("http://evil.com", "null", f"http://127.0.0.1:{self.port + 1}", f"https://127.0.0.1:{self.port}"):
                    self.assertEqual(self.call(ruta, cuerpo, headers={"Origin": origen})[0], 403, (ruta, origen))
                for sitio in ("cross-site", "same-site"):
                    self.assertEqual(self.call(ruta, cuerpo, headers={"Sec-Fetch-Site": sitio})[0], 403, (ruta, sitio))
            self.assertEqual(self.pc(), [])
            self.assertEqual(guardados, [])
            self.assertTrue(all(x["se_puede"] for x in self.agente.diarios[cid]["lista"][:1]))      # nada deshecho
            for ruta, cuerpo in pedidas:                       # con todo en regla, pasan
                self.assertEqual(self.call(ruta, cuerpo, headers={"Origin": f"http://127.0.0.1:{self.port}"})[0], 200, ruta)
        self.assertEqual([x[0] for x in self.pc()], ["diario_pc", "deshacer_pc", "confirmar_pc"])

    def test_interruptor_del_ordenador_en_ajustes(self):
        guardados, real = [], conversaciones.guardar_ajustes

        def guardar(c):
            guardados.append(dict(c))
            return real(c)
        with mock.patch.object(conversaciones, "guardar_ajustes", guardar):
            for v in (True, False):
                code, r, _ = self.call("/api/asistente/ajustes", {"ordenador": v})
                self.assertEqual(code, 200, v)
                if AJ_PC:
                    self.assertIs(r["ajustes"]["ordenador"], v)
            self.assertEqual(guardados, [{"ordenador": True}, {"ordenador": False}])
            for malo in ("si", "true", 1, 0, None, [], {}):
                code, r, _ = self.call("/api/asistente/ajustes", {"ordenador": malo, "segundos": 9, "preferido": "gemini"})
                self.assertEqual((code, r), (400, {"error": server.NO_VALE}), malo)
            self.assertEqual(len(guardados), 2)                 # lo malo no guarda nada, ni lo bueno que venía al lado
            self.assertEqual(self.motores.preferido, "nvidia")
        self.assertEqual(conversaciones.ajustes()["segundos"], 5)

    def test_estado_dice_si_la_tarea_usa_el_ordenador(self):
        self.agente.conv, self.agente.usando_pc = "a1b2c3d4e5f6", True
        self.assertIs(self.call("/api/asistente/estado")[1]["ocupado"]["pc"], True)
        self.agente.usando_pc = False
        self.assertIs(self.call("/api/asistente/estado")[1]["ocupado"]["pc"], False)
        self.agente.conv = None


class IaLocal(Base):
    """Las rutas de la IA integrada (CONTRATO §6): el servidor solo traduce; `ia_local` es de mentira."""

    def test_estado_tal_cual(self):
        self.ia.fase = "bajando_programa"
        code, r, _ = self.call("/api/asistente/ia_local")
        self.assertEqual((code, r), (200, self.ia.estado()))
        self.assertEqual(r["fase"], "bajando_programa")
        self.assertEqual(self.ia.llamadas, [])              # mirar el estado no instala ni para nada

    def test_las_cuatro_rutas_heredan_token_origen_y_host(self):
        pedidas = [("/api/asistente/ia_local", None)] + [(r, {}) for r in RUTAS_IA]
        for ruta, cuerpo in pedidas:
            self.assertEqual(self.call(ruta, cuerpo, token=False)[0], 403, ruta)
            self.assertEqual(self.call(ruta, cuerpo, token=False, headers={"X-Token": "otro"})[0], 403, ruta)
            self.assertEqual(self.call(ruta, cuerpo, headers={"Host": "otro.com"})[0], 403, ruta)
            self.assertEqual(self.call(ruta, cuerpo, headers={"Host": f"evil.com:{self.port}"})[0], 403, ruta)
            for origen in ("http://evil.com", "null", f"http://127.0.0.1:{self.port + 1}", f"https://127.0.0.1:{self.port}"):
                self.assertEqual(self.call(ruta, cuerpo, headers={"Origin": origen})[0], 403, (ruta, origen))
            for sitio in ("cross-site", "same-site"):
                self.assertEqual(self.call(ruta, cuerpo, headers={"Sec-Fetch-Site": sitio})[0], 403, (ruta, sitio))
        self.assertEqual(self.ia.llamadas, [])              # ni una sola llamada a la IA integrada
        # con todo en regla (con y sin Origin propio) pasan
        for ruta, cuerpo in pedidas:
            self.assertEqual(self.call(ruta, cuerpo)[0], 200, ruta)
            self.assertEqual(self.call(ruta, cuerpo, headers={"Origin": f"http://localhost:{self.port}",
                                                              "Host": f"localhost:{self.port}"})[0], 200, ruta)

    def test_testigo_con_letras_raras_no_tumba(self):
        cab, _ = self.crudo(f"POST /api/asistente/ia_local/instalar HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nX-Token: ñandú€\r\n"
                            "Content-Length: 2\r\nConnection: close\r\n\r\n{}")
        self.assertIn(" 403 ", cab.split("\r\n")[0])
        self.assertNotIn("instalar", self.ia.llamadas)

    def test_instalar_apto(self):
        code, r, _ = self.call("/api/asistente/ia_local/instalar", {})
        self.assertEqual(code, 200)
        self.assertIs(r["ok"], True)
        self.assertEqual(r["estado"], self.ia.estado())
        self.assertEqual(r["estado"]["fase"], "bajando_programa")
        self.assertEqual(self.ia.llamadas, ["instalar"])

    def test_instalar_dos_veces_no_hace_nada_raro(self):
        primera = self.call("/api/asistente/ia_local/instalar", {})
        segunda = self.call("/api/asistente/ia_local/instalar", {})
        self.assertEqual((primera[0], segunda[0]), (200, 200))
        self.assertEqual(segunda[1], primera[1])
        self.assertTrue(self.ia.en_curso)
        self.assertEqual(self.ia.llamadas.count("instalar"), 2)      # (el módulo de verdad sabe que ya hay uno y no hace nada)
        self.assertNotIn("plan", self.ia.llamadas)                   # y la segunda no lo toma por un PC que no vale

    def test_instalar_no_apto_da_409_con_el_motivo(self):
        self.ia.apto = False
        code, r, _ = self.call("/api/asistente/ia_local/instalar", {})
        self.assertEqual((code, r), (409, {"error": self.ia.motivo}))
        self.assertFalse(self.ia.en_curso)
        # el motivo es el llano del plan, tal cual
        self.ia.motivo = "Hacen falta unos 12 GB libres en el disco y quedan 3."
        self.assertEqual(self.call("/api/asistente/ia_local/instalar", {})[1], {"error": self.ia.motivo})

    def test_instalar_que_no_empieza_sin_motivo_no_es_un_exito(self):
        with mock.patch.object(ia_local, "instalar", lambda: False):
            code, r, _ = self.call("/api/asistente/ia_local/instalar", {})
        self.assertEqual(code, 409)
        self.assertIn("No se ha podido empezar", r["error"])

    def test_cancelar(self):
        self.call("/api/asistente/ia_local/instalar", {})
        code, r, _ = self.call("/api/asistente/ia_local/cancelar", {})
        self.assertEqual((code, r["ok"], self.ia.en_curso), (200, True, False))
        self.assertEqual(r["estado"], self.ia.estado())
        self.assertEqual(self.ia.llamadas, ["instalar", "cancelar"])
        # sin nada que cancelar, tampoco da error
        self.assertEqual(self.call("/api/asistente/ia_local/cancelar", {})[0], 200)

    def test_quitar_libre(self):
        code, r, _ = self.call("/api/asistente/ia_local/quitar", {})
        self.assertEqual((code, r["ok"]), (200, True))
        self.assertEqual(r["estado"]["fase"], "quitando")
        self.assertEqual(self.ia.llamadas, ["quitar"])

    def test_quitar_con_una_tarea_en_marcha_da_409(self):
        self.agente.conv = "abcdefabcdef"
        code, r, _ = self.call("/api/asistente/ia_local/quitar", {})
        self.assertEqual((code, r), (409, {"error": QUITAR_OCUPADO}))
        self.assertEqual(self.ia.llamadas, [])              # no se ha tocado nada
        self.agente.conv = None
        self.assertEqual(self.call("/api/asistente/ia_local/quitar", {})[0], 200)
        self.assertEqual(self.ia.llamadas, ["quitar"])

    def test_metodos_equivocados_dan_el_mismo_error_que_las_otras_rutas(self):
        viejo_get = self.call("/api/asistente/claves")            # GET a una ruta que es solo POST
        viejo_post = self.call("/api/asistente/estado", {})       # POST a una ruta que es solo GET
        self.assertEqual((viejo_get[0], viejo_get[1]), (404, {"error": "no existe"}))
        self.assertEqual((viejo_post[0], viejo_post[1]), (404, {"error": "no existe"}))
        for ruta in RUTAS_IA:
            code, r, _ = self.call(ruta)
            self.assertEqual((code, r), (404, {"error": "no existe"}), ruta)
        code, r, _ = self.call("/api/asistente/ia_local", {})
        self.assertEqual((code, r), (404, {"error": "no existe"}))
        for rara in ("/api/asistente/ia_local/arrancar", "/api/asistente/ia_local/parar", "/api/asistente/ia_local/otra"):
            self.assertEqual(self.call(rara, {})[0], 404, rara)
            self.assertEqual(self.call(rara)[0], 404, rara)
        self.assertEqual(self.ia.llamadas, [])              # ni «arrancar» ni «parar» a mano: no existen

    def test_cuerpo_malo_se_trata_como_en_las_demas(self):
        for ruta in RUTAS_IA:
            self.assertEqual(self.call(ruta, raw=b"esto no es json")[0], 400, ruta)
            self.assertEqual(self.call(ruta, raw=b"[1, 2]")[0], 400, ruta)
        self.assertEqual(self.ia.llamadas, [])
        # sin cuerpo (Content-Length 0) vale: la página no manda nada
        cab, _ = self.crudo(f"POST /api/asistente/ia_local/cancelar HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n"
                            f"X-Token: {server.TOKEN}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        self.assertIn(" 200 ", cab.split("\r\n")[0])

    def test_un_fallo_dentro_no_ensena_detalles(self):
        with mock.patch.object(ia_local, "quitar", mock.Mock(side_effect=RuntimeError("/home/alguien/secreto"))):
            code, r, _ = self.call("/api/asistente/ia_local/quitar", {})
        self.assertEqual((code, r), (500, {"error": "Algo ha fallado en el servidor."}))
        with mock.patch.object(ia_local, "estado", mock.Mock(side_effect=RuntimeError("x"))):
            self.assertEqual(self.call("/api/asistente/ia_local")[0], 500)

    # ------------------------------------------------------------ claves, probar y ajustes con «local»

    def test_claves_local_solo_admite_usar(self):
        for on in (True, False):
            code, r, _ = self.call("/api/asistente/claves", {"servicio": "local", "usar": on})
            self.assertEqual((code, r["ok"], r["aviso"]), (200, True, ""))
            self.assertEqual(r["estado"]["servicios"]["local"]["usar"], on)
            self.assertEqual(self.motores.llamadas[-1], ("usar", "local", on))

    def test_claves_local_con_clave_da_400_y_no_la_repite(self):
        for cuerpo in ({"servicio": "local", "clave": CLAVE}, {"servicio": "local", "clave": ""}, {"servicio": "local", "clave": 5},
                       {"servicio": "local", "clave": CLAVE, "usar": True}, {"servicio": "local", "quitar": True}):
            code, r, _ = self.call("/api/asistente/claves", cuerpo)
            self.assertEqual((code, r), (400, {"error": "La IA integrada no lleva clave."}), cuerpo)
            self.assertNotIn(CLAVE, json.dumps(r))
        self.assertEqual([m for m in self.motores.llamadas if m[0] in ("guardar_clave", "quitar_clave")], [])
        self.assertEqual(self.motores.claves, {})
        for cuerpo in ({"servicio": "local"}, {"servicio": "local", "usar": "si"}, {"servicio": "local", "usar": 1}):
            self.assertEqual(self.call("/api/asistente/claves", cuerpo)[0], 400, cuerpo)
        self.assertEqual([m for m in self.motores.llamadas if m[0] == "usar"], [])

    def test_servicio_local_se_valida_contra_motores_en_el_momento(self):
        """Mientras motores.SERVICIOS no lo traiga, «local» no vale; cuando lo trae, vale: no se copia al importar."""
        self.motores.SERVICIOS = ("gemini", "nvidia")
        for ruta, cuerpo in (("/api/asistente/claves", {"servicio": "local", "usar": True}),
                             ("/api/asistente/probar", {"servicio": "local"}), ("/api/asistente/ajustes", {"preferido": "local"})):
            self.assertEqual(self.call(ruta, cuerpo)[0], 400, ruta)
        self.motores.SERVICIOS = ("gemini", "nvidia", "local")
        for ruta, cuerpo in (("/api/asistente/claves", {"servicio": "local", "usar": True}),
                             ("/api/asistente/probar", {"servicio": "local"}), ("/api/asistente/ajustes", {"preferido": "local"})):
            self.assertEqual(self.call(ruta, cuerpo)[0], 200, ruta)

    def test_probar_local_puede_tardar_sin_que_la_ruta_la_corte(self):
        def lenta(servicio):
            time.sleep(1.5)                                  # (de verdad la primera vez son hasta 3 minutos)
            return {"ok": True, "segundos": 1.5, "modelo": "Nemotron 3.5 Bolt", "por_que": ""}
        self.motores.probar = lenta
        t0 = time.monotonic()
        code, r, _ = self.call("/api/asistente/probar", {"servicio": "local"})
        self.assertEqual((code, r["ok"], r["modelo"]), (200, True, "Nemotron 3.5 Bolt"))
        self.assertGreaterEqual(time.monotonic() - t0, 1.4)
        self.assertEqual(self.call("/api/asistente/probar", {"servicio": "x"})[0], 400)

    def test_preferido_local(self):
        code, r, _ = self.call("/api/asistente/ajustes", {"preferido": "local"})
        self.assertEqual((code, r["preferido"], self.motores.preferido), (200, "local", "local"))
        for malo in ("otro", "", None, 5, ["local"]):
            self.assertEqual(self.call("/api/asistente/ajustes", {"preferido": malo})[0], 400, malo)
        self.assertEqual(self.motores.preferido, "local")

    # ------------------------------------------------------------ «ocupado»

    def test_una_instalacion_en_curso_cuenta_como_ocupado(self):
        h = {"huella": server.HUELLA, "esperando": False, "espera_alumno": 900, "vigila_tarea": True}
        self.assertEqual(self.call("/api/ocupado")[1], {"ocupado": False, "que": "", **h})
        self.call("/api/asistente/ia_local/instalar", {})
        self.assertEqual(self.call("/api/ocupado")[1], {"ocupado": True, "que": "instalación", **h})
        self.assertEqual(server.ocupado_ahora(), "instalación")
        # el vigilante no apaga a mitad aunque la ventana lleve rato cerrada
        server.LAST_PING = time.time() - 5000
        self.addCleanup(setattr, server, "LAST_PING", time.time())
        self.assertFalse(server.debe_apagarse())
        # lo que trabaja el alumno manda sobre la instalación
        server.RUN = RunQuieto()
        self.assertEqual(server.ocupado_ahora(), "práctica")
        self.agente.conv = "abcdefabcdef"
        self.assertEqual(server.ocupado_ahora(), "tarea")
        self.agente.conv, server.RUN = None, None
        # al cancelar o acabar, deja de contar y el vigilante vuelve a poder apagar
        self.call("/api/asistente/ia_local/cancelar", {})
        self.assertEqual(self.call("/api/ocupado")[1], {"ocupado": False, "que": "", **h})
        server.LAST_PING = time.time() - 5000                # (cada petición de arriba da señal de vida)
        self.assertTrue(server.debe_apagarse())

    def test_c1_dos_cosas_a_la_vez_se_dicen_las_dos(self):
        """C1: con dos cosas en marcha, /api/ocupado da en «que» la que espera al alumno (o la primera) y en «tambien»
        las demás; con una sola, «tambien» no sale (como antes)."""
        self.assertNotIn("tambien", self.call("/api/ocupado")[1])
        self.ia.en_curso = True
        self.agente.conv = "abcdefabcdef"
        r = self.call("/api/ocupado")[1]
        self.assertEqual((r["que"], r["tambien"]), ("tarea", ["instalación"]))
        server.RUN = RunQuieto()
        r = self.call("/api/ocupado")[1]
        self.assertEqual((r["que"], r["tambien"]), ("tarea", ["práctica", "instalación"]))
        server.RUN.status = "waiting"      # la práctica de Código espera y la tarea trabaja: manda la práctica
        r = self.call("/api/ocupado")[1]
        self.assertEqual((r["que"], r["tambien"], r["esperando"]), ("práctica", ["tarea", "instalación"], True))
        self.agente.conv, self.ia.en_curso = None, False
        r = self.call("/api/ocupado")[1]
        self.assertEqual(r["que"], "práctica")
        self.assertNotIn("tambien", r)
        server.RUN = None

    def test_b4_quitar_en_curso_se_dice_quitando_y_no_instalando(self):
        """B-4: mientras se QUITA la IA integrada, /api/ocupado sigue contándola como «instalación» (no se apaga a mitad)
        pero avisa con «quitando» para que la ventana no diga «se está instalando»."""
        self.assertNotIn("quitando", self.call("/api/ocupado")[1])
        self.call("/api/asistente/ia_local/instalar", {})                  # instalando: sin «quitando»
        self.assertNotIn("quitando", self.call("/api/ocupado")[1])
        self.ia.fase = "quitando"                                          # ahora quita
        r = self.call("/api/ocupado")[1]
        self.assertEqual((r["ocupado"], r["que"], r["quitando"]), (True, "instalación", True))
        self.agente.conv = "abcdefabcdef"                                  # con una tarea manda la tarea; sigue «tambien»
        r = self.call("/api/ocupado")[1]
        self.assertEqual((r["que"], r["tambien"], r["quitando"]), ("tarea", ["instalación"], True))
        self.agente.conv = None
        self.ia.en_curso, self.ia.fase = False, "nada"
        self.assertNotIn("quitando", self.call("/api/ocupado")[1])

    def test_b4_variante_un_fallo_de_quitando_no_tumba_ocupado(self):
        self.ia.en_curso = True
        with mock.patch.object(ia_local, "quitando", mock.Mock(side_effect=RuntimeError("x"))):
            r = self.call("/api/ocupado")[1]
        self.assertEqual((r["que"], "quitando" in r), ("instalación", False))

    def test_quitar_en_curso_tambien_cuenta_y_un_fallo_de_ia_local_no_tumba(self):
        self.ia.en_curso = True
        self.assertEqual(server.ocupado_ahora(), "instalación")
        with mock.patch.object(ia_local, "instalando", mock.Mock(side_effect=RuntimeError("x"))):
            self.assertEqual(server.ocupado_ahora(), "")
            self.assertEqual(self.call("/api/ocupado")[1]["que"], "")

    def test_las_rutas_viejas_siguen_igual(self):
        self.assertEqual(self.call("/api/asistente/estado")[0], 200)
        self.assertEqual(self.call("/api/asistente/conversaciones")[1], [])
        self.assertEqual(self.call("/api/asistente/ajustes", {"preferido": "gemini"})[1]["preferido"], "gemini")
        self.call("/api/asistente/claves", {"servicio": "gemini", "clave": "A" * 30})
        self.assertEqual(self.call("/api/asistente/claves", {"servicio": "gemini", "usar": False})[1]["estado"]
                         ["servicios"]["gemini"]["usar"], False)
        self.assertEqual(self.call("/api/asistente/claves", {"servicio": "gemini", "quitar": True})[1]["ok"], True)
        self.assertEqual(self.call("/api/asistente/claves", {"servicio": "gemini", "clave": 5})[0], 400)
        self.assertEqual(self.call("/api/asistente/probar", {"servicio": "nvidia"})[1]["ok"], True)
        self.assertEqual(self.call("/api/asistente/claves", {"servicio": "openai", "clave": CLAVE})[0], 400)
        self.assertEqual(self.call("/api/asistente/nada")[0], 404)
        self.assertEqual(self.ia.llamadas, [])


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



# ================================================================ (vista) los permisos «Siempre» de ver fotos, en Ajustes
# CONTRATO-VISTA §5.3 (S-1): con la casa de mentira de testkit_pc y el pc_base de verdad (permisos.json de la prueba).

import testkit_pc  # noqa: E402
import pc_base  # noqa: E402


class VistaPermisosFoto(Base, testkit_pc.CasoPC):
    APP, OTRA = "org.ejemplo.Dibujo", "org.ejemplo.Fotos"

    def setUp(self):
        testkit_pc.CasoPC.setUp(self)
        Base.setUp(self)
        # (RONDA 2, G.4: «mirar una ventana» está apagado de fábrica —pc_base.vista_encendida—: estas pruebas lo encienden)
        p = mock.patch.dict(os.environ, {"SCRIPTS_ASIX_VISTA": "1"})
        p.start()
        self.addCleanup(p.stop)

    def dar(self, app, motor, vista):
        self.assertIsNotNone(pc_base.dar_foto(app, motor, "siempre", None, vista))

    def test_s1_lista_y_quitar(self):
        self.assertEqual(self.call("/api/asistente/pc/permisos", {})[:2], (200, {"ok": True, "fotos": []}))
        self.dar(self.APP, "gemini", "Dibujo")
        self.dar(self.APP, "nvidia", "Dibujo")
        self.dar(self.OTRA, "gemini", "Fotos")
        code, r, _ = self.call("/api/asistente/pc/permisos", {})
        self.assertEqual(code, 200)
        self.assertEqual(sorted((f["clave"], f["motor"], f["vista"], f["nombre_motor"]) for f in r["fotos"]),
                         [(self.APP, "gemini", "Dibujo", "Gemini"), (self.APP, "nvidia", "Dibujo", "NVIDIA (Nemotron)"),
                          (self.OTRA, "gemini", "Fotos", "Gemini")])
        for f in r["fotos"]:
            self.assertEqual(set(f), {"clave", "vista", "motor", "nombre_motor", "desde"})
        code, r, _ = self.call("/api/asistente/pc/quitar_permiso", {"tipo": "foto", "clave": self.APP, "motor": "gemini"})
        self.assertEqual((code, r["ok"], r["quitados"]), (200, True, 1))
        self.assertEqual(sorted((f["clave"], f["motor"]) for f in r["fotos"]), [(self.APP, "nvidia"), (self.OTRA, "gemini")])
        self.assertEqual(pc_base.permiso_foto(self.APP, "gemini"), "falta")
        self.assertEqual(pc_base.permiso_foto(self.APP, "nvidia"), "si")
        code, r, _ = self.call("/api/asistente/pc/quitar_permiso", {"tipo": "foto", "clave": self.OTRA})      # (todos)
        self.assertEqual((code, r["quitados"]), (200, 1))
        self.assertEqual([(f["clave"], f["motor"]) for f in r["fotos"]], [(self.APP, "nvidia")])

    def test_s1_otro_tipo_no_se_quita_aqui(self):
        pc_base.dar_app(self.APP, "manejar", "siempre", None)
        for cuerpo in ({"tipo": "app", "clave": self.APP}, {"tipo": "carpeta", "clave": "~/Documentos"}, {"clave": self.APP},
                       {"tipo": "FOTO", "clave": self.APP}):
            self.assertEqual(self.call("/api/asistente/pc/quitar_permiso", cuerpo)[:2], (400, {"error": "Eso no se quita aquí."}),
                             cuerpo)
        self.assertEqual(pc_base.permiso_app(self.APP, "manejar", None), "si")
        for malo in ({"tipo": "foto"}, {"tipo": "foto", "clave": ""}, {"tipo": "foto", "clave": 5},
                     {"tipo": "foto", "clave": "../x"}, {"tipo": "foto", "clave": self.APP, "motor": "local"},
                     {"tipo": "foto", "clave": self.APP, "motor": "otro"}, {"tipo": "foto", "clave": "x" * 300}):
            self.assertEqual(self.call("/api/asistente/pc/quitar_permiso", malo)[0], 400, malo)

    def test_s1_origen_testigo_y_host(self):
        self.dar(self.APP, "gemini", "Dibujo")
        for ruta, cuerpo in (("/api/asistente/pc/permisos", {}),
                             ("/api/asistente/pc/quitar_permiso", {"tipo": "foto", "clave": self.APP, "motor": "gemini"})):
            self.assertEqual(self.call(ruta, cuerpo, token=False)[0], 403, ruta)
            self.assertEqual(self.call(ruta, cuerpo, headers={"Host": f"evil.com:{self.port}"})[0], 403, ruta)
            for origen in ("http://evil.com", "null", f"http://127.0.0.1:{self.port + 1}"):
                self.assertEqual(self.call(ruta, cuerpo, headers={"Origin": origen})[0], 403, (ruta, origen))
            self.assertEqual(self.call(ruta, cuerpo, headers={"Sec-Fetch-Site": "cross-site"})[0], 403, ruta)
        self.assertEqual(pc_base.permiso_foto(self.APP, "gemini"), "si")          # (nada quitado por los de fuera)

    def test_s1_con_el_interruptor_apagado(self):
        conversaciones.guardar_ajustes({"ordenador": False})
        self.dar(self.APP, "gemini", "Dibujo")
        self.assertEqual(len(self.call("/api/asistente/pc/permisos", {})[1]["fotos"]), 1)
        code, r, _ = self.call("/api/asistente/pc/quitar_permiso", {"tipo": "foto", "clave": self.APP, "motor": "gemini"})
        self.assertEqual((code, r["quitados"], r["fotos"]), (200, 1, []))

    def test_s1_la_fila_de_mirar_va_sin_deshacer(self):
        cid = self.conv()
        filas = [{"id": "m1", "op": "ventanas.mirar", "texto": "He mirado la ventana de Dibujo", "cuando": "10:00",
                  "deshecho": False, "se_puede": True, "vista": True}, dict(FILAS_PC[0])]
        self.agente.diarios[cid] = {"tarea": "3c4d5e6f7a8b", "lista": filas}
        r = self.call("/api/asistente/pc/diario", {"conv": cid})[1]
        self.assertEqual((r["lista"][0]["vista"], r["lista"][0]["se_puede"]), (True, False))
        self.assertNotIn("vista", r["lista"][1])


if __name__ == "__main__":
    unittest.main()
