"""Pruebas de la IA integrada (ia_local.py). Sin red y sin descargas de verdad.

El «Ollama» es un guion Python de mentira (FALSO) puesto como programa/bin/ollama; la descarga del programa sale de un
servidor de mentira en 127.0.0.1 que sabe reanudar (Range) y sirve un .tar.zst pequeño fabricado aquí. Todo pasa en
carpetas temporales y en puertos libres elegidos al azar: nunca se toca la carpeta del alumno ni un Ollama de verdad.
Uso: python tests_ia_local.py   (fuera del proyecto: SCRIPTS_ASIX_PROYECTO=<carpeta del proyecto> para hallar testkit)
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
if os.environ.get("SCRIPTS_ASIX_PROYECTO"):
    sys.path.insert(1, os.environ["SCRIPTS_ASIX_PROYECTO"])
import testkit  # noqa: E402  (antes que cualquier módulo del programa: aísla la carpeta de datos)

import errno  # noqa: E402
import hashlib  # noqa: E402
import http.server  # noqa: E402
import json  # noqa: E402
import random  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import signal  # noqa: E402
import socket  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
import unittest  # noqa: E402
from pathlib import Path  # noqa: E402

import ia_local  # noqa: E402

HAY_ZSTD = bool(shutil.which("zstd") and shutil.which("tar"))
MIB = 1024 * 1024

# El «ollama serve» de mentira. Lo que hace lo dice el JSON de IA_FALSA_CONF (se relee en cada petición) y apunta lo
# que le pasa en IA_FALSA_REGISTRO (una línea JSON por suceso).
FALSO = r'''#!/usr/bin/env python3
import ctypes, json, os, signal, subprocess, sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
MODELO = "nemotron-3.5-bolt:e2b"
CLAVES = ["OLLAMA_HOST", "OLLAMA_MODELS", "HOME", "OLLAMA_NO_CLOUD", "OLLAMA_KEEP_ALIVE", "OLLAMA_MAX_LOADED_MODELS",
          "OLLAMA_NUM_PARALLEL", "OLLAMA_MAX_QUEUE", "OLLAMA_LOAD_TIMEOUT", "CUDA_VISIBLE_DEVICES", "OLLAMA_VULKAN",
          "NO_PROXY", "no_proxy", "OLLAMA_CONTEXT_LENGTH"]

def conf():
    try:
        with open(os.environ["IA_FALSA_CONF"]) as f:
            return json.load(f)
    except Exception:
        return {}

def apunta(**d):
    p = os.environ.get("IA_FALSA_REGISTRO")
    if p:
        with open(p, "a") as f:
            f.write(json.dumps(d) + "\n")

if sys.argv[1:] == ["-v"]:
    print("ollama version is 0.40.25")
    sys.exit(0)
if sys.argv[1:] != ["serve"]:
    sys.exit(2)
c = conf()
if c.get("ignorar_term"):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
v = ctypes.c_int(-1)
try:
    ctypes.CDLL(None).prctl(2, ctypes.byref(v), 0, 0, 0)     # PR_GET_PDEATHSIG
except Exception:
    pass
apunta(evento="arranque", pid=os.getpid(), pgid=os.getpgid(0), sid=os.getsid(0), nice=os.nice(0), pdeath=v.value,
       cwd=os.getcwd(), env={k: os.environ.get(k) for k in CLAVES})
if c.get("fallar_arranque"):
    print("Error: no puedo", file=sys.stderr)
    sys.exit(1)
if c.get("hijo"):
    h = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"])
    apunta(evento="hijo", pid=h.pid)
host, puerto = os.environ["OLLAMA_HOST"].rsplit(":", 1)
modelos = os.environ["OLLAMA_MODELS"]
os.makedirs(modelos, exist_ok=True)
HECHO, PARCIAL = os.path.join(modelos, "falso-modelo.json"), os.path.join(modelos, "falso-parcial.json")
cargados, pulls = set(), [0]

class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def envia(self, codigo, dato):
        cuerpo = json.dumps(dato).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def linea(self, dato):
        self.wfile.write((json.dumps(dato) + "\n").encode())
        self.wfile.flush()

    def do_GET(self):
        if self.path == "/api/version":
            return self.envia(200, {"version": "0.40.25"})
        if self.path == "/api/tags":
            return self.envia(200, {"models": [{"name": MODELO, "model": MODELO, "size": 1}] if os.path.exists(HECHO) else []})
        if self.path == "/api/ps":
            if conf().get("descargado"):        # (como el de verdad al pasar el keep_alive sin uso: suelta el modelo)
                cargados.clear()
            return self.envia(200, {"models": [{"name": m, "model": m, "size_vram": 0} for m in cargados]})
        self.envia(404, {"error": "no"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        cuerpo = json.loads(self.rfile.read(n) or b"{}")
        c = conf()
        apunta(evento="peticion", ruta=self.path, cuerpo=cuerpo)
        if self.path == "/api/pull":
            return self.pull(c)
        if self.path in ("/api/chat", "/api/generate"):
            if not os.path.exists(HECHO) or cuerpo.get("model") != MODELO:
                return self.envia(404, {"error": "model '%s' not found" % cuerpo.get("model")})
            if c.get("error_carga"):
                return self.envia(500, {"error": c["error_carga"]})
            if MODELO not in cargados:
                time.sleep(c.get("carga_s", 0))
                cargados.add(MODELO)
            if self.path == "/api/generate":
                return self.envia(200, {"model": MODELO, "response": "", "done": True, "done_reason": "load"})
            if cuerpo.get("stream", True):
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.end_headers()
                for trozo in ("lis", "to"):
                    self.linea({"model": MODELO, "message": {"role": "assistant", "content": trozo}, "done": False})
                return self.linea({"model": MODELO, "message": {"role": "assistant", "content": ""}, "done": True,
                                   "done_reason": "stop", "prompt_eval_count": 5, "eval_count": 2})
            return self.envia(200, {"model": MODELO, "message": {"role": "assistant", "content": "listo"}, "done": True})
        self.envia(404, {"error": "no"})

    def pull(self, c):
        pulls[0] += 1
        capas = c.get("capas", [["sha256:" + "a" * 64, 3 * 1048576], ["sha256:" + "b" * 64, 1048576]])
        try:
            with open(PARCIAL) as f:
                progreso = json.load(f)
        except Exception:
            progreso = {}
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        self.linea({"status": "pulling manifest"})
        if c.get("error_pull"):
            return self.linea({"error": c["error_pull"]})
        cortar = c.get("cortar_tras") if pulls[0] <= c.get("cortes", 0) else None
        enviadas, pasos = 0, c.get("pasos", 4)
        for d, total in capas:
            hecho = progreso.get(d, 0)
            self.linea({"status": "pulling " + d[7:19], "digest": d, "total": total})
            while hecho < total:
                hecho = min(total, hecho + total // pasos)
                progreso[d] = hecho
                with open(PARCIAL, "w") as f:
                    json.dump(progreso, f)
                self.linea({"status": "pulling " + d[7:19], "digest": d, "total": total, "completed": hecho})
                enviadas += 1
                time.sleep(c.get("paso_s", 0))
                if cortar is not None and enviadas >= cortar:
                    return                  # se corta sin «success» (HTTP/1.0: se cierra la conexión)
        for s in ("verifying sha256 digest", "writing manifest", "success"):
            self.linea({"status": s})
        with open(HECHO, "w") as f:
            f.write("{}")

try:
    servidor = ThreadingHTTPServer((host, int(puerto)), H)
except OSError:
    print("Error: listen tcp %s: bind: address already in use" % os.environ["OLLAMA_HOST"], file=sys.stderr)
    sys.exit(1)
servidor.daemon_threads = True
servidor.serve_forever()
'''


def _puerto_libre():
    """Un puerto de partida con él y sus 5 siguientes libres (lejos de 8792, 11434 y 11535)."""
    for _ in range(200):
        base = random.randint(20000, 40000)
        if all(ia_local._libre(base + i) for i in range(6)):
            return base
    raise RuntimeError("no hay puertos libres")


def fabricar_tar(destino, relleno_mb=0, roto=False):
    """Un .tar.zst como el de verdad pero pequeño: bin/ollama (el de mentira) y lib/ollama con sus carpetas cuda_*."""
    if roto:
        Path(destino).write_bytes(b"esto no es un tar.zst" * 1000)
        return Path(destino).read_bytes()
    raiz = Path(tempfile.mkdtemp(prefix="tar-"))
    (raiz / "bin").mkdir()
    (raiz / "bin" / "ollama").write_text(FALSO)
    (raiz / "bin" / "ollama").chmod(0o755)
    for sub in ("", "cuda_v12", "cuda_v13", "vulkan"):
        d = raiz / "lib" / "ollama" / sub
        d.mkdir(parents=True, exist_ok=True)
        (d / f"lib{sub or 'ggml-base'}.so").write_bytes(b"x" * 1000)
    if relleno_mb:
        (raiz / "lib" / "ollama" / "relleno.bin").write_bytes(os.urandom(int(relleno_mb * MIB)))
    subprocess.run(["tar", "--zstd", "-cf", str(destino), "-C", str(raiz), "."], check=True)
    shutil.rmtree(raiz)
    return Path(destino).read_bytes()


class ServidorDescarga:
    """Sirve unos bytes en cualquier ruta, con Range. `cortar_en` (bytes desde el principio del archivo) corta las
    primeras `cortes` peticiones; `lento` espera tras cada trozo de 64 KB. Apunta el Range de cada petición."""

    def __init__(self, datos, cortar_en=None, cortes=0, lento=0.0):
        self.datos, self.cortar_en, self.cortes, self.lento, self.rangos = datos, cortar_en, cortes, lento, []
        srv = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                srv.rangos.append(self.headers.get("Range"))
                n, total = len(srv.rangos), len(srv.datos)
                inicio = 0
                m = re.match(r"bytes=(\d+)-$", self.headers.get("Range") or "")
                if m:
                    inicio = int(m[1])
                if inicio >= total:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{total}")
                    self.send_header("Content-Length", "0")
                    return self.end_headers()
                cuerpo = srv.datos[inicio:]
                self.send_response(206 if inicio else 200)
                if inicio:
                    self.send_header("Content-Range", f"bytes {inicio}-{total - 1}/{total}")
                self.send_header("Content-Length", str(len(cuerpo)))
                self.end_headers()
                limite = len(cuerpo)
                if srv.cortar_en is not None and n <= srv.cortes:
                    limite = max(0, srv.cortar_en - inicio)
                try:
                    for i in range(0, limite, 65536):
                        self.wfile.write(cuerpo[i:min(limite, i + 65536)])
                        self.wfile.flush()
                        if srv.lento:
                            time.sleep(srv.lento)
                    if limite < len(cuerpo):
                        self.close_connection = True
                        self.connection.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/ollama-linux-amd64.tar.zst"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def cerrar(self):
        self.httpd.shutdown()
        self.httpd.server_close()


PARCHEADOS = ("_leer_meminfo", "_leer_grafica", "_leer_disco", "_leer_nucleos", "_leer_arquitectura", "_hay_zstd",
              "PROGRAMAS", "_ESPERA_RED", "_ESPERA_PARAR", "_TROZO", "_libre", "_poner", "_PLAZO_RED")
ENTORNO = ("SCRIPTS_ASIX_IA_LOCAL", "SCRIPTS_ASIX_IA_PORT", "IA_FALSA_CONF", "IA_FALSA_REGISTRO", "OLLAMA_CONTEXT_LENGTH")


class Base(unittest.TestCase):
    """Cada prueba: carpeta y puertos propios, equipo de mentira (16 GB, sin gráfica, 8 núcleos) y, al acabar, ningún
    proceso vivo (se comprueba por PID con lo que apuntó el programa de mentira)."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="ia-local-"))
        self.assertTrue(testkit.inside(self.dir), "las pruebas solo escriben en la carpeta temporal")
        self.carpeta = self.dir / "ia-local"
        self.conf, self.registro = self.dir / "falso.json", self.dir / "registro.jsonl"
        self.puerto = _puerto_libre()
        self.viejo_entorno = {k: os.environ.get(k) for k in ENTORNO}
        os.environ.update(SCRIPTS_ASIX_IA_LOCAL=str(self.carpeta), SCRIPTS_ASIX_IA_PORT=str(self.puerto),
                          IA_FALSA_CONF=str(self.conf), IA_FALSA_REGISTRO=str(self.registro))
        os.environ.pop("OLLAMA_CONTEXT_LENGTH", None)
        self.viejos = {k: getattr(ia_local, k) for k in PARCHEADOS}
        self.ram, self.grafica, self.disco, self.nucleos, self.arq, self.zstd = (16000, 12000), None, 500000, 8, "x86_64", True
        ia_local._leer_meminfo = lambda: self.ram
        ia_local._leer_grafica = lambda: self.grafica
        ia_local._leer_disco = lambda ruta: self.disco
        ia_local._leer_nucleos = lambda: self.nucleos
        ia_local._leer_arquitectura = lambda: self.arq
        ia_local._hay_zstd = lambda: self.zstd
        ia_local._ESPERA_RED, ia_local._ESPERA_PARAR, ia_local._TROZO, ia_local._PLAZO_RED = (0.05, 0.05, 0.05), 2, 65536, 5
        ia_local._olvidar()
        self.falso({})
        self.servidores, self.otros_pids = [], []
        self.assertTrue(testkit.inside(ia_local.carpeta()))

    def tearDown(self):
        ia_local.cancelar()
        self.esperar(lambda: not ia_local.instalando(), 60)
        ia_local.parar()
        for s in self.servidores:
            s.cerrar()
        for pid in self.otros_pids:         # (los que lanzó la propia prueba: por PID, nunca por nombre)
            if ia_local._sigue_vivo(pid):
                os.kill(pid, signal.SIGKILL)
        vivos = [p for p in self.pids() + self.otros_pids if self.esperar(lambda p=p: not ia_local._sigue_vivo(p), 5) is False]
        for k, v in self.viejos.items():
            setattr(ia_local, k, v)
        for k, v in self.viejo_entorno.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        ia_local._olvidar()
        self.assertEqual(vivos, [], "no puede quedar ningún proceso vivo")

    # --- ayudantes
    def falso(self, conf):
        self.conf.write_text(json.dumps(conf))

    def eventos(self, tipo=None, ruta=None):
        if not self.registro.exists():
            return []
        evs = [json.loads(linea) for linea in self.registro.read_text().splitlines() if linea.strip()]
        return [e for e in evs if (tipo is None or e["evento"] == tipo) and (ruta is None or e.get("ruta") == ruta)]

    def pids(self):
        return [e["pid"] for e in self.eventos() if e["evento"] in ("arranque", "hijo")]

    def esperar(self, cond, plazo=20):
        fin = time.monotonic() + plazo
        while time.monotonic() < fin:
            if cond():
                return True
            time.sleep(0.05)
        return False

    def esperar_instalacion(self, plazo=60):
        self.assertTrue(self.esperar(lambda: not ia_local.instalando(), plazo), "la instalación no acaba")
        return ia_local.estado()

    def preinstalar(self, modelo=True, estado=True, libs=True):
        """Deja el programa (de mentira) puesto, sin bajarlo; con `estado`, el estado.json de una instalación entera;
        con `modelo`, también el modelo «bajado»; `libs`: si el programa trae las librerías de la gráfica."""
        b = self.carpeta / "programa" / "bin" / "ollama"
        b.parent.mkdir(parents=True, exist_ok=True)
        b.write_text(FALSO)
        b.chmod(0o755)
        (self.carpeta / "programa" / "lib" / "ollama").mkdir(parents=True, exist_ok=True)
        if estado:
            ia_local._escribir_json(self.carpeta / "estado.json", {"version": ia_local.VERSION, "modelo": ia_local.MODELO,
                                                                   "donde": "procesador", "fecha": "2026-12-24 10:00",
                                                                   "grafica": libs})
        if modelo:
            (self.carpeta / "modelos").mkdir(parents=True, exist_ok=True)
            (self.carpeta / "modelos" / "falso-modelo.json").write_text("{}")

    def servir(self, datos, huella=None, **op):
        s = ServidorDescarga(datos, **op)
        self.servidores.append(s)
        ia_local.PROGRAMAS = {"x86_64": {"url": s.url, "bytes": len(datos),
                                         "sha256": huella or hashlib.sha256(datos).hexdigest()}}
        return s

    def tar(self, **op):
        return fabricar_tar(self.dir / "fabricado.tar.zst", **op)

    def espiar_estados(self):
        """Apunta estado() tras cada cambio de estado del hilo de instalar (así se ven también las fases rápidas)."""
        vistos, original = [], self.viejos["_poner"]

        def espia(fase, **cambios):
            original(fase, **cambios)
            vistos.append(ia_local.estado())
        ia_local._poner = espia
        return vistos


# ====================================================================================== el plan y el equipo

class TestPlan(Base):
    def eq(self, **cambios):
        e = {"ram_mb": 16000, "libre_mb": 12000, "nucleos": 8, "grafica": None, "disco_libre_mb": 500000,
             "arquitectura": "x86_64", "zstd": True}
        e.update(cambios)
        return e

    def test_grafica_nvidia(self):
        p = ia_local.plan(self.eq(grafica={"nombre": "RTX 5060", "vram_mb": 8151, "libre_mb": 7600}))
        self.assertTrue(p["apto"])
        self.assertEqual((p["donde"], p["contexto"], p["hilos"], p["lenta"]), ("grafica", 24576, 0, False))
        self.assertEqual(p["aviso"], "Tu PC tiene gráfica NVIDIA: la IA integrada irá rápida.")
        self.assertEqual(p["baja_mb"], 1676 + 3900)
        self.assertEqual(p["ocupa_mb"], 3900 + 2800)
        self.assertEqual(p["motivo"], "")

    def test_sin_grafica_16_gb(self):
        p = ia_local.plan(self.eq())
        self.assertTrue(p["apto"])
        self.assertEqual((p["donde"], p["contexto"], p["hilos"], p["lenta"]), ("procesador", 16384, 4, True))
        self.assertEqual(p["aviso"], "Tu PC no tiene gráfica NVIDIA: la IA integrada funciona, pero va más lenta (una "
                                     "práctica puede tardar unos minutos).")
        self.assertEqual(p["ocupa_mb"], 3900 + 100)      # (4,0 GB: lo que dicen el contrato y el README)

    def test_sin_grafica_10_gb_avisa_de_la_maquina_virtual(self):
        p = ia_local.plan(self.eq(ram_mb=10000))
        self.assertTrue(p["apto"])
        self.assertTrue(p["aviso"].endswith(" Con una máquina virtual encendida puede ir justa de memoria."))
        self.assertTrue(p["aviso"].startswith("Tu PC no tiene gráfica NVIDIA"))

    def test_6_gb_no_es_apto(self):
        p = ia_local.plan(self.eq(ram_mb=6000))
        self.assertFalse(p["apto"])
        self.assertEqual(p["motivo"], "Este PC tiene poca memoria para llevar una IA dentro. Usa una clave gratuita "
                                      "(es gratis y va mejor).")

    def test_sin_zstd(self):
        p = ia_local.plan(self.eq(zstd=False))
        self.assertFalse(p["apto"])
        self.assertEqual(p["motivo"], "Falta una pieza del sistema (zstd). Vuelve a ejecutar instalar.sh y prueba otra vez.")

    def test_sin_disco(self):
        p = ia_local.plan(self.eq(disco_libre_mb=2000))
        self.assertFalse(p["apto"])     # 5.776 + 4.300 + 1.500 = 11.576 MB → «unos 12 GB»
        self.assertEqual(p["motivo"], "Hacen falta unos 12 GB libres en el disco y quedan 2,0 GB.")
        p = ia_local.plan(self.eq(disco_libre_mb=2000, grafica={"nombre": "g", "vram_mb": 8000, "libre_mb": 8000}))
        self.assertEqual(p["motivo"], "Hacen falta unos 14 GB libres en el disco y quedan 2,0 GB.")
        self.assertTrue(ia_local.plan(self.eq(disco_libre_mb=11576))["apto"])

    def test_disco_descuenta_lo_ya_bajado(self):
        parte = self.carpeta / "descargas" / "x.part"
        parte.parent.mkdir(parents=True)
        with open(parte, "wb") as f:
            f.truncate(5000 * MIB)      # (disperso: no ocupa de verdad)
        self.assertTrue(ia_local.plan(self.eq(disco_libre_mb=7000))["apto"])
        self.assertFalse(ia_local.plan(self.eq(disco_libre_mb=6000))["apto"])

    def test_instalada_no_mira_el_disco(self):
        self.preinstalar()
        p = ia_local.plan(self.eq(disco_libre_mb=10))
        self.assertTrue(p["apto"])

    def test_arquitectura_rara(self):
        p = ia_local.plan(self.eq(arquitectura="riscv64", zstd=False, ram_mb=4000))
        self.assertFalse(p["apto"])
        self.assertEqual(p["motivo"], "Este PC no es compatible con la IA integrada. Usa una clave gratuita.")
        self.assertTrue(ia_local.plan(self.eq(arquitectura="aarch64"))["apto"])

    def test_grafica_pequena_va_por_procesador(self):
        p = ia_local.plan(self.eq(grafica={"nombre": "MX150", "vram_mb": 2048, "libre_mb": 2000}))
        self.assertEqual((p["donde"], p["ocupa_mb"]), ("procesador", 4000))
        self.assertEqual(ia_local.plan(self.eq(grafica={"nombre": "x", "vram_mb": 3500, "libre_mb": 1}))["donde"], "grafica")

    def test_hilos_entre_2_y_6(self):
        self.assertEqual(ia_local.plan(self.eq(nucleos=2))["hilos"], 2)
        self.assertEqual(ia_local.plan(self.eq(nucleos=1))["hilos"], 2)
        self.assertEqual(ia_local.plan(self.eq(nucleos=6))["hilos"], 3)
        self.assertEqual(ia_local.plan(self.eq(nucleos=32))["hilos"], 6)

    def test_campos_completos_aunque_no_sea_apto(self):
        p = ia_local.plan(self.eq(ram_mb=4000))
        self.assertEqual(set(p), {"apto", "motivo", "donde", "hilos", "contexto", "aviso", "baja_mb", "ocupa_mb", "lenta"})
        self.assertEqual(p["donde"], "procesador")


class TestEquipo(Base):
    def test_lee_nvidia_smi(self):
        g = ia_local._grafica_de("NVIDIA GeForce RTX 5060 Laptop GPU, 8151, 7600\n")
        self.assertEqual(g, {"nombre": "NVIDIA GeForce RTX 5060 Laptop GPU", "vram_mb": 8151, "libre_mb": 7600})
        g = ia_local._grafica_de("Tesla T4, 15360, 15000\nQuadro P400, 2048, 2000\n")
        self.assertEqual(g["nombre"], "Tesla T4")
        self.assertIsNone(ia_local._grafica_de("NVIDIA-SMI has failed because it couldn't communicate"))
        self.assertIsNone(ia_local._grafica_de(""))

    def test_equipo_junta_las_lecturas(self):
        self.grafica = {"nombre": "RTX", "vram_mb": 8000, "libre_mb": 7000}
        e = ia_local.equipo()
        self.assertEqual(e, {"ram_mb": 16000, "libre_mb": 12000, "nucleos": 8, "grafica": self.grafica,
                             "disco_libre_mb": 500000, "arquitectura": "x86_64", "zstd": True})

    def test_equipo_nunca_lanza(self):
        def roto(*a):
            raise OSError("roto")
        for nombre in ("_leer_meminfo", "_leer_grafica", "_leer_disco", "_leer_nucleos", "_leer_arquitectura", "_hay_zstd"):
            setattr(ia_local, nombre, roto)
        e = ia_local.equipo()
        self.assertEqual((e["ram_mb"], e["grafica"], e["zstd"]), (0, None, False))
        self.assertFalse(ia_local.plan(e)["apto"])
        self.assertIn(ia_local.estado()["fase"], ("nada", "error"))

    def test_lecturas_de_verdad_de_este_pc(self):
        # (solo lee /proc y el disco: no arranca nada)
        total, libre = self.viejos["_leer_meminfo"]()
        self.assertGreater(total, 0)
        self.assertGreaterEqual(total, libre)
        self.assertGreaterEqual(self.viejos["_leer_nucleos"](), 1)
        self.assertGreater(self.viejos["_leer_disco"](self.carpeta / "no" / "existe"), 0)

    def test_opciones_y_mantener(self):
        self.assertEqual(ia_local.opciones(), {"num_ctx": 16384, "num_gpu": 0, "num_thread": 4})
        self.assertEqual(ia_local.mantener(), "2m")
        self.grafica = {"nombre": "RTX", "vram_mb": 8000, "libre_mb": 7000}
        ia_local._olvidar()
        self.assertEqual(ia_local.opciones(), {"num_ctx": 24576})
        self.assertEqual(ia_local.mantener(), "5m")

    def test_carpeta_y_puerto_se_leen_en_cada_uso(self):
        self.assertEqual(ia_local.carpeta(), self.carpeta)
        self.assertEqual(ia_local.direccion(), f"http://127.0.0.1:{self.puerto}")
        os.environ.pop("SCRIPTS_ASIX_IA_LOCAL")
        self.assertEqual(ia_local.carpeta(), Path(testkit.TMP) / "ia-local")
        os.environ["SCRIPTS_ASIX_IA_LOCAL"] = str(self.carpeta)

    def test_solo_https_o_local(self):
        ia_local._comprobar_url("https://github.com/ollama/ollama/releases/download/v0.40.25/x.tar.zst")
        ia_local._comprobar_url("http://127.0.0.1:9/x.tar.zst")
        with self.assertRaises(ia_local.ErrorIA):
            ia_local._comprobar_url("http://example.com/x.tar.zst")
        for prog in self.viejos["PROGRAMAS"].values():
            self.assertTrue(prog["url"].startswith("https://github.com/ollama/ollama/releases/download/v0.40.25/"))
            self.assertNotIn("latest", prog["url"])
            self.assertRegex(prog["sha256"], r"^[0-9a-f]{64}$")


class TestEstado(Base):
    def test_sin_nada(self):
        e = ia_local.estado()
        self.assertEqual((e["fase"], e["instalada"], e["paso"], e["texto"], e["error"], e["en_marcha"]),
                         ("nada", False, 0, "", "", False))
        self.assertEqual((e["modelo"], e["version"], e["donde"], e["ocupa_mb"]), ("Nemotron 3.5 Bolt", "0.40.25", "procesador", 4000))
        self.assertTrue(e["plan"]["apto"])

    def test_instalada_al_abrir(self):
        self.preinstalar()
        e = ia_local.estado()
        self.assertEqual((e["fase"], e["instalada"], e["texto"]), ("lista", True, "Lista"))
        self.assertTrue(ia_local.instalada())

    def test_instalacion_a_medias_al_reabrir(self):
        for resto in ("descargas/ollama-linux-amd64.tar.zst.part", "programa.nuevo/bin/ollama", "modelos/blobs/x-partial"):
            shutil.rmtree(self.carpeta, ignore_errors=True)
            (self.carpeta / resto).parent.mkdir(parents=True)
            (self.carpeta / resto).write_bytes(b"x")
            ia_local._olvidar()
            e = ia_local.estado()
            self.assertEqual((e["fase"], e["texto"], e["instalada"]), ("nada", "Instalación a medias: pulsa Instalar para seguir.", False), resto)

    def test_nunca_lanza(self):
        os.environ["SCRIPTS_ASIX_IA_LOCAL"] = "/proc/1/no-se-puede"
        ia_local._leer_meminfo = None       # (llamarlo lanza)
        e = ia_local.estado()
        self.assertIn("fase", e)
        self.assertIn("plan", e)

    def test_instalar_no_apto_no_empieza(self):
        self.ram = (6000, 4000)
        self.assertFalse(ia_local.instalar())
        e = ia_local.estado()
        self.assertEqual((e["fase"], e["error"]), ("error", ia_local.TXT_POCA_RAM))
        self.assertFalse(ia_local.instalando())


# ====================================================================================== descarga del programa

@unittest.skipUnless(HAY_ZSTD, "hace falta zstd para fabricar el .tar.zst")
class TestDescarga(Base):
    def test_descarga_entera_extrae_sin_cuda(self):
        datos = self.tar(relleno_mb=1)
        s = self.servir(datos)
        self.assertTrue(ia_local.instalar())
        e = self.esperar_instalacion()
        self.assertEqual((e["fase"], e["instalada"], e["texto"]), ("lista", True, "Lista"), e)
        c = self.carpeta
        self.assertTrue((c / "programa" / "bin" / "ollama").is_file())
        self.assertTrue((c / "programa" / "lib" / "ollama" / "libggml-base.so").is_file())
        self.assertTrue((c / "programa" / "lib" / "ollama" / "vulkan").is_dir())
        self.assertFalse((c / "programa" / "lib" / "ollama" / "cuda_v12").exists())
        self.assertFalse((c / "programa" / "lib" / "ollama" / "cuda_v13").exists())
        self.assertFalse((c / "programa.nuevo").exists())
        self.assertEqual(list((c / "descargas").iterdir()), [])      # ni .part ni .tar.zst
        est = json.loads((c / "estado.json").read_text())
        self.assertEqual((est["version"], est["modelo"], est["donde"]), ("0.40.25", "nemotron-3.5-bolt:e2b", "procesador"))
        self.assertRegex(est["fecha"], r"^\d{4}-\d\d-\d\d \d\d:\d\d$")
        self.assertEqual(s.rangos, [None])
        self.assertTrue(e["en_marcha"])
        self.assertGreater(e["ocupa_mb"], 0)

    def test_con_nvidia_extrae_cuda(self):
        self.grafica = {"nombre": "RTX", "vram_mb": 8000, "libre_mb": 7000}
        self.servir(self.tar())
        ia_local.instalar()
        e = self.esperar_instalacion()
        self.assertEqual(e["fase"], "lista", e)
        self.assertTrue((self.carpeta / "programa" / "lib" / "ollama" / "cuda_v12" / "libcuda_v12.so").is_file())
        self.assertTrue((self.carpeta / "programa" / "lib" / "ollama" / "cuda_v13").is_dir())
        self.assertEqual(json.loads((self.carpeta / "estado.json").read_text())["donde"], "grafica")

    def test_cortada_y_reanudada_con_range(self):
        datos = self.tar(relleno_mb=1)
        mitad = len(datos) // 2
        s = self.servir(datos, cortar_en=mitad, cortes=1)
        ia_local.instalar()
        e = self.esperar_instalacion()
        self.assertEqual(e["fase"], "lista", e)
        self.assertEqual(len(s.rangos), 2)
        self.assertIsNone(s.rangos[0])
        self.assertRegex(s.rangos[1], r"^bytes=\d+-$")
        self.assertGreater(int(s.rangos[1][6:-1]), 0)
        self.assertLessEqual(int(s.rangos[1][6:-1]), mitad)

    def test_huella_mala_se_borra_y_avisa(self):
        self.servir(self.tar(), huella="0" * 64)
        ia_local.instalar()
        e = self.esperar_instalacion()
        self.assertEqual((e["fase"], e["error"], e["texto"]),
                         ("error", "La descarga ha llegado dañada. Pulsa Instalar para repetirla.",
                          "La descarga ha llegado dañada. Pulsa Instalar para repetirla."))
        self.assertEqual(list((self.carpeta / "descargas").iterdir()), [])
        self.assertFalse((self.carpeta / "programa").exists())
        self.assertEqual(self.eventos("arranque"), [])          # nada sin comprobar se ejecuta

    def test_cortes_seguidos_dan_error_reintentable(self):
        datos = self.tar(relleno_mb=1)
        s = self.servir(datos, cortar_en=300000, cortes=999)
        ia_local.instalar()
        e = self.esperar_instalacion()
        self.assertEqual((e["fase"], e["error"]), ("error", "Se ha cortado la descarga. Pulsa Instalar y sigue por donde iba."))
        self.assertEqual(len(s.rangos), 4)          # el primer intento y 3 reintentos sin avanzar
        partes = list((self.carpeta / "descargas").glob("*.part"))
        self.assertEqual([p.stat().st_size for p in partes], [300000])
        s.cortes = 0                                  # vuelve la red: Instalar sigue por donde iba
        ia_local.instalar()
        self.assertEqual(self.esperar_instalacion()["fase"], "lista")
        self.assertEqual(s.rangos[-1], "bytes=300000-")

    def test_programa_danado_no_deja_programa_a_medias(self):
        self.servir(self.tar(roto=True))
        ia_local.instalar()
        e = self.esperar_instalacion()
        self.assertEqual((e["fase"], e["error"]), ("error", ia_local.TXT_NO_EXTRAE))
        self.assertFalse((self.carpeta / "programa").exists())
        self.assertFalse((self.carpeta / "programa.nuevo").exists())

    def test_cambia_un_programa_viejo_entero(self):
        self.preinstalar(modelo=False, estado=False)
        (self.carpeta / "programa" / "bin" / "ollama").write_text("#!/bin/sh\necho 'ollama version is 0.1.0'\n")
        (self.carpeta / "programa" / "lib" / "ollama" / "viejo.so").write_text("x")
        s = self.servir(self.tar())
        ia_local.instalar()
        self.assertEqual(self.esperar_instalacion()["fase"], "lista")
        self.assertEqual(s.rangos, [None])
        self.assertFalse((self.carpeta / "programa" / "lib" / "ollama" / "viejo.so").exists())
        self.assertFalse((self.carpeta / "programa.viejo").exists())

    def test_dos_instalar_seguidos_un_solo_hilo(self):
        s = self.servir(self.tar(relleno_mb=1), lento=0.01)
        self.assertTrue(ia_local.instalar())
        self.assertFalse(ia_local.instalar())
        self.assertEqual(len([t for t in threading.enumerate() if t.name == "ia-local-instalar"]), 1)
        self.assertEqual(self.esperar_instalacion()["fase"], "lista")
        self.assertEqual(len(s.rangos), 1)
        self.assertEqual(len(self.eventos("peticion", "/api/pull")), 1)

    def test_con_todo_puesto_no_vuelve_a_bajar(self):
        s = self.servir(self.tar())
        ia_local.instalar()
        self.assertEqual(self.esperar_instalacion()["fase"], "lista")
        bajadas, pulls = len(s.rangos), len(self.eventos("peticion", "/api/pull"))
        ia_local.parar()
        t = time.monotonic()
        self.assertTrue(ia_local.instalar())
        self.assertEqual(self.esperar_instalacion()["fase"], "lista")
        self.assertLess(time.monotonic() - t, 10)
        self.assertEqual(len(s.rangos), bajadas)
        self.assertEqual(len(self.eventos("peticion", "/api/pull")), pulls)
        self.assertEqual(len(self.eventos("peticion", "/api/chat")), 2)     # la puesta a punto, siempre

    def test_programa_puesto_sin_estado_mira_su_version(self):
        self.preinstalar(modelo=True, estado=False)
        s = self.servir(self.tar())
        ia_local.instalar()
        self.assertEqual(self.esperar_instalacion()["fase"], "lista")
        self.assertEqual(s.rangos, [])          # «ollama -v» dice 0.40.25: no se baja

    def test_cancelar_a_mitad_deja_el_part_y_luego_sigue(self):
        datos = self.tar(relleno_mb=3)
        s = self.servir(datos, lento=0.02)
        ia_local.instalar()
        parte = self.carpeta / "descargas" / "ollama-linux-amd64.tar.zst.part"
        self.assertTrue(self.esperar(lambda: parte.exists() and parte.stat().st_size > 200000))
        t = time.monotonic()
        self.assertTrue(ia_local.cancelar())
        self.assertIn(ia_local.estado()["fase"], ("cancelando", "nada"))      # (según lo rápido que reaccione el hilo)
        e = self.esperar_instalacion()
        self.assertLess(time.monotonic() - t, 3)
        self.assertEqual((e["fase"], e["texto"]), ("nada", "Instalación a medias: pulsa Instalar para seguir."))
        tengo = parte.stat().st_size
        self.assertTrue(0 < tengo < len(datos))
        self.assertFalse((self.carpeta / "programa").exists())
        s.lento = 0
        ia_local.instalar()
        self.assertEqual(self.esperar_instalacion()["fase"], "lista")
        self.assertEqual(s.rangos[-1], f"bytes={tengo}-")

    def test_cerrar_a_mitad_y_volver_a_abrir(self):
        datos = self.tar(relleno_mb=3)
        s = self.servir(datos, lento=0.02)
        ia_local.instalar()
        parte = self.carpeta / "descargas" / "ollama-linux-amd64.tar.zst.part"
        self.assertTrue(self.esperar(lambda: parte.exists() and parte.stat().st_size > 100000))
        ia_local.cancelar()                  # (la app se cierra: el servidor cancela y para)
        self.esperar_instalacion()
        ia_local.parar()
        (self.carpeta / "programa.nuevo" / "bin").mkdir(parents=True)        # y una extracción cortada de otra vez
        (self.carpeta / "programa.nuevo" / "bin" / "ollama").write_text("a medias")
        ia_local._olvidar()                  # ... y se vuelve a abrir: nada en memoria
        e = ia_local.estado()
        self.assertEqual((e["fase"], e["texto"], e["instalada"]), ("nada", "Instalación a medias: pulsa Instalar para seguir.", False))
        s.lento = 0
        ia_local.instalar()
        self.assertEqual(self.esperar_instalacion()["fase"], "lista")
        self.assertFalse((self.carpeta / "programa.nuevo").exists())
        self.assertEqual((self.carpeta / "programa" / "bin" / "ollama").read_text(), FALSO)

    def test_quitar_durante_la_instalacion(self):
        self.servir(self.tar(relleno_mb=3), lento=0.02)
        ia_local.instalar()
        self.assertTrue(self.esperar(lambda: ia_local.estado()["fase"] == "bajando_programa"))
        self.assertTrue(ia_local.quitar())
        self.assertEqual(ia_local.estado()["fase"], "quitando")
        self.assertFalse(ia_local.instalar())        # mientras se quita, no se instala
        e = self.esperar_instalacion()
        self.assertEqual((e["fase"], e["texto"], e["instalada"]), ("nada", "", False))
        self.assertFalse(self.carpeta.exists())

    def test_estado_en_cada_fase(self):
        datos = self.tar(relleno_mb=3)
        self.servir(datos, lento=0.005)
        self.falso({"capas": [["sha256:" + "a" * 64, 8 * MIB], ["sha256:" + "b" * 64, 4 * MIB]], "paso_s": 0.02})
        vistos = self.espiar_estados()
        ia_local.instalar()
        self.assertEqual(self.esperar_instalacion()["fase"], "lista")
        fases = [v["fase"] for i, v in enumerate(vistos) if i == 0 or vistos[i - 1]["fase"] != v["fase"]]
        orden = ["bajando_programa", "comprobando", "extrayendo", "arrancando", "bajando_modelo", "preparando", "lista"]
        self.assertEqual([f for f in fases if f in orden], orden, fases)
        total_programa = round(len(datos) / MIB)
        hechos = []
        for v in vistos:
            self.assertLessEqual(v["hecho_mb"], v["total_mb"], v)
            if v["fase"] in ("bajando_programa", "comprobando", "extrayendo"):
                self.assertEqual(v["paso"], 1, v)
            if v["fase"] in ("arrancando", "bajando_modelo", "preparando"):
                self.assertEqual(v["paso"], 2, v)
            if v["fase"] == "bajando_programa":
                self.assertRegex(v["texto"], r"^Bajando el programa \(1 de 2\): \d+ de \d+ MB$")
                self.assertEqual(v["total_mb"], total_programa)
                hechos.append(v["hecho_mb"])
            if v["fase"] == "bajando_modelo" and ":" in v["texto"]:
                self.assertRegex(v["texto"], r"^Bajando el modelo \(2 de 2\): \d+ de \d+ MB$")
            if v["fase"] == "preparando":
                self.assertEqual(v["texto"], "Preparándola por primera vez (puede tardar un par de minutos)…")
            self.assertFalse(v["instalada"] and v["fase"] != "lista", v)
        self.assertEqual(hechos, sorted(hechos))
        self.assertEqual(hechos[-1], total_programa)
        self.assertEqual((vistos[-1]["texto"], vistos[-1]["instalada"], vistos[-1]["paso"]), ("Lista", True, 0))


# ====================================================================================== el modelo

class TestModelo(Base):
    def test_el_progreso_suma_capas(self):
        capas = {}
        self.assertEqual(ia_local._sumar_capas(capas, {"status": "pulling manifest"}), (0, 0))
        self.assertEqual(ia_local._sumar_capas(capas, {"digest": "a", "total": 100}), (0, 100))
        self.assertEqual(ia_local._sumar_capas(capas, {"digest": "a", "total": 100, "completed": 40}), (40, 100))
        self.assertEqual(ia_local._sumar_capas(capas, {"digest": "b", "total": 50, "completed": 10}), (50, 150))
        self.assertEqual(ia_local._sumar_capas(capas, {"digest": "a", "total": 100}), (50, 150))     # sin completed: sigue
        self.assertEqual(ia_local._sumar_capas(capas, {"digest": "a", "total": 100, "completed": 100}), (110, 150))
        self.assertEqual(ia_local._sumar_capas(capas, {"status": "success"}), (110, 150))

    def test_progreso_del_pull_en_el_estado(self):
        self.preinstalar(modelo=False, estado=False)
        self.falso({"capas": [["sha256:" + "a" * 64, 8 * MIB], ["sha256:" + "b" * 64, 4 * MIB]]})
        vistos = self.espiar_estados()
        ia_local.instalar()
        self.assertEqual(self.esperar_instalacion()["fase"], "lista")
        modelo = [(v["hecho_mb"], v["total_mb"]) for v in vistos if v["fase"] == "bajando_modelo" and ":" in v["texto"]]
        self.assertIn((8, 8), modelo)            # la primera capa entera...
        self.assertIn((10, 12), modelo)          # ...y la segunda a medias: se suman
        self.assertEqual(modelo[-1], (12, 12))
        self.assertEqual(len(self.eventos("peticion", "/api/pull")), 1)
        self.assertEqual(self.eventos("peticion", "/api/pull")[0]["cuerpo"], {"model": "nemotron-3.5-bolt:e2b", "stream": True})

    def test_pull_cortado_se_reanuda(self):
        self.preinstalar(modelo=False, estado=False)
        self.falso({"cortes": 1, "cortar_tras": 2})
        ia_local.instalar()
        e = self.esperar_instalacion()
        self.assertEqual(e["fase"], "lista", e)
        self.assertEqual(len(self.eventos("peticion", "/api/pull")), 2)

    def test_pull_sin_red_da_error_reintentable(self):
        self.preinstalar(modelo=False, estado=False)
        self.falso({"error_pull": "pull model manifest: dial tcp: lookup registry.ollama.ai: no such host"})
        ia_local.instalar()
        e = self.esperar_instalacion()
        self.assertEqual((e["fase"], e["error"]), ("error", ia_local.TXT_CORTE))
        self.assertEqual(len(self.eventos("peticion", "/api/pull")), 4)
        self.assertFalse(e["en_marcha"])       # al fallar no se deja el proceso encendido

    def test_disco_lleno_en_el_pull(self):
        self.preinstalar(modelo=False, estado=False)
        self.falso({"error_pull": "write /x: no space left on device"})
        ia_local.instalar()
        self.assertEqual(self.esperar_instalacion()["error"], ia_local.TXT_LLENO)

    def test_piezas_ya_puestas_queda_lista_en_segundos(self):
        self.preinstalar(modelo=True, estado=True)
        ia_local._escribir_json(self.carpeta / "estado.json", {"version": ia_local.VERSION})
        t = time.monotonic()
        ia_local.instalar()
        self.assertEqual(self.esperar_instalacion()["fase"], "lista")
        self.assertLess(time.monotonic() - t, 10)
        self.assertEqual(self.eventos("peticion", "/api/pull"), [])
        chat = self.eventos("peticion", "/api/chat")
        self.assertEqual(len(chat), 1)
        c = chat[0]["cuerpo"]
        self.assertEqual((c["model"], c["stream"], c["think"], c["keep_alive"]), ("nemotron-3.5-bolt:e2b", False, False, "2m"))
        self.assertEqual(c["options"], {"num_ctx": 16384, "num_gpu": 0, "num_thread": 4, "num_predict": 2})
        self.assertTrue(ia_local.instalada())

    def test_puesta_a_punto_sin_memoria(self):
        self.preinstalar(modelo=True, estado=False)
        self.ram = (16000, 3000)
        ia_local.instalar()
        e = self.esperar_instalacion()
        self.assertEqual(e["fase"], "error")
        self.assertTrue(e["error"].startswith("Ahora no hay memoria libre para la IA integrada"))
        self.assertFalse(ia_local.instalada())


# ====================================================================================== el proceso

class TestProceso(Base):
    def test_entorno_del_hijo(self):
        self.preinstalar()
        os.environ["OLLAMA_CONTEXT_LENGTH"] = "999"      # lo que el alumno tenga puesto no se cuela
        base = ia_local.asegurar()
        self.assertEqual(base, f"http://127.0.0.1:{self.puerto}")
        ev = self.eventos("arranque")
        self.assertEqual(len(ev), 1)
        a, env = ev[0], ev[0]["env"]
        c = self.carpeta
        self.assertEqual(env["OLLAMA_HOST"], f"127.0.0.1:{self.puerto}")
        self.assertEqual((env["OLLAMA_MODELS"], env["HOME"]), (str(c / "modelos"), str(c / "casa")))
        self.assertEqual((env["OLLAMA_NO_CLOUD"], env["OLLAMA_KEEP_ALIVE"], env["OLLAMA_MAX_LOADED_MODELS"],
                          env["OLLAMA_NUM_PARALLEL"], env["OLLAMA_MAX_QUEUE"], env["OLLAMA_LOAD_TIMEOUT"]),
                         ("1", "2m", "1", "1", "8", "10m"))
        self.assertEqual((env["CUDA_VISIBLE_DEVICES"], env["OLLAMA_VULKAN"]), ("-1", "0"))
        self.assertIn("127.0.0.1", env["NO_PROXY"].split(","))
        self.assertIn("127.0.0.1", env["no_proxy"].split(","))
        self.assertIsNone(env["OLLAMA_CONTEXT_LENGTH"])
        self.assertEqual(a["pid"], a["pgid"])           # su propio grupo y sesión
        self.assertEqual(a["pid"], a["sid"])
        self.assertEqual(a["nice"], min(19, os.nice(0) + 10))
        self.assertEqual(a["pdeath"], int(signal.SIGTERM))
        self.assertEqual(a["cwd"], str(c / "casa"))
        self.assertEqual((c / "ollama.pid").read_text(), str(a["pid"]))
        self.assertTrue((c / "ollama.log").exists())
        gen = self.eventos("peticion", "/api/generate")
        self.assertEqual(len(gen), 1)
        self.assertEqual(gen[0]["cuerpo"]["options"], {"num_ctx": 16384, "num_gpu": 0, "num_thread": 4})
        self.assertEqual(gen[0]["cuerpo"]["keep_alive"], "2m")
        e = ia_local.estado()
        self.assertTrue(e["en_marcha"])
        self.assertEqual(e["donde"], "procesador")

    def test_dos_hilos_a_la_vez_un_solo_arranque(self):
        self.preinstalar()
        self.falso({"carga_s": 0.5})
        salida, barrera = [], threading.Barrier(2)

        def uno():
            barrera.wait()
            salida.append(ia_local.asegurar())
        hilos = [threading.Thread(target=uno) for _ in range(2)]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join(30)
        self.assertEqual(salida, [f"http://127.0.0.1:{self.puerto}"] * 2)
        self.assertEqual(len(self.eventos("arranque")), 1)
        self.assertEqual(len(self.eventos("peticion", "/api/generate")), 1)

    def test_ya_cargado_no_recarga(self):
        self.preinstalar()
        ia_local.asegurar()
        ia_local.asegurar()
        self.assertEqual(len(self.eventos("arranque")), 1)
        self.assertEqual(len(self.eventos("peticion", "/api/generate")), 1)

    def test_poca_memoria_no_arranca_nada(self):
        self.preinstalar()
        self.ram = (16000, 3000)
        with self.assertRaises(ia_local.SinMemoria) as cm:
            ia_local.asegurar()
        self.assertEqual(cm.exception.texto, "Ahora no hay memoria libre para la IA integrada: hacen falta unos 5 GB y "
                                             "quedan 3,0 GB. Cierra alguna máquina virtual o usa una clave gratuita.")
        self.assertEqual(self.eventos("arranque"), [])
        self.assertFalse(ia_local.estado()["en_marcha"])

    def test_grafica_sin_hueco_carga_en_procesador(self):
        self.preinstalar()
        self.grafica = {"nombre": "RTX", "vram_mb": 8000, "libre_mb": 1000}
        ia_local.asegurar()
        gen = self.eventos("peticion", "/api/generate")[0]["cuerpo"]
        self.assertEqual(gen["options"], {"num_ctx": 16384, "num_gpu": 0, "num_thread": 4})
        self.assertEqual((ia_local.opciones(), ia_local.mantener()), ({"num_ctx": 16384, "num_gpu": 0, "num_thread": 4}, "2m"))
        self.assertEqual(ia_local.estado()["donde"], "procesador")

    def test_grafica_con_hueco(self):
        self.preinstalar()
        self.grafica = {"nombre": "RTX", "vram_mb": 8000, "libre_mb": 6000}
        ia_local.asegurar()
        gen = self.eventos("peticion", "/api/generate")[0]["cuerpo"]
        self.assertEqual((gen["options"], gen["keep_alive"]), ({"num_ctx": 24576}, "5m"))
        self.assertEqual(self.eventos("arranque")[0]["env"]["OLLAMA_KEEP_ALIVE"], "5m")
        self.assertNotEqual(self.eventos("arranque")[0]["env"]["OLLAMA_VULKAN"], "0")
        self.assertEqual((ia_local.opciones(), ia_local.mantener()), ({"num_ctx": 24576}, "5m"))
        self.assertEqual(ia_local.estado()["donde"], "grafica")

    def test_sin_instalar(self):
        with self.assertRaises(ia_local.NoInstalada):
            ia_local.asegurar()
        self.preinstalar(modelo=False)       # el programa está pero alguien borró el modelo
        with self.assertRaises(ia_local.NoInstalada) as cm:
            ia_local.asegurar()
        self.assertEqual(cm.exception.texto, ia_local.TXT_SIN_MODELO)

    def test_no_arranca(self):
        self.preinstalar()
        self.falso({"fallar_arranque": True})
        with self.assertRaises(ia_local.NoArranca) as cm:
            ia_local.asegurar()
        self.assertEqual(cm.exception.texto, ia_local.TXT_NO_ARRANCA)
        self.assertFalse(ia_local.estado()["en_marcha"])

    def test_error_de_memoria_al_cargar(self):
        self.preinstalar()
        self.falso({"error_carga": "model requires more system memory (5.1 GiB) than is available (3.0 GiB)"})
        with self.assertRaises(ia_local.SinMemoria):
            ia_local.asegurar()

    def test_cancelar_corta_en_menos_de_1_5_s(self):
        self.preinstalar()
        self.falso({"carga_s": 20})
        parar, fuera = threading.Event(), {}

        def uno():
            try:
                ia_local.asegurar(cancelar=parar.is_set)
            except BaseException as e:
                fuera["e"], fuera["t"] = e, time.monotonic()
        h = threading.Thread(target=uno)
        h.start()
        self.assertTrue(self.esperar(lambda: self.eventos("peticion", "/api/generate")))
        t = time.monotonic()
        parar.set()
        h.join(5)
        self.assertIsInstance(fuera.get("e"), ia_local.Cancelado)
        self.assertLess(fuera["t"] - t, 1.5)

    def test_plazo_de_asegurar(self):
        self.preinstalar()
        self.falso({"carga_s": 20})
        t = time.monotonic()
        with self.assertRaises(ia_local.NoArranca):
            ia_local.asegurar(plazo=2)
        self.assertLess(time.monotonic() - t, 4)

    def test_puerto_ocupado_usa_el_siguiente(self):
        self.preinstalar()
        ocupado = socket.socket()
        ocupado.bind(("127.0.0.1", self.puerto))
        ocupado.listen()
        try:
            base = ia_local.asegurar()
        finally:
            ocupado.close()
        self.assertEqual(base, f"http://127.0.0.1:{self.puerto + 1}")
        self.assertEqual(ia_local.puerto(), self.puerto + 1)
        self.assertEqual(ia_local.direccion(), base)
        self.assertEqual([e["env"]["OLLAMA_HOST"] for e in self.eventos("arranque")], [f"127.0.0.1:{self.puerto + 1}"])

    def test_puerto_ganado_justo_al_arrancar(self):
        self.preinstalar()
        ia_local._libre = lambda n: True        # la comprobación previa no lo ve: lo descubre el programa al arrancar
        ocupado = socket.socket()
        ocupado.bind(("127.0.0.1", self.puerto))
        ocupado.listen()
        try:
            base = ia_local.asegurar()
        finally:
            ocupado.close()
        self.assertEqual(base, f"http://127.0.0.1:{self.puerto + 1}")
        self.assertEqual(len(self.eventos("arranque")), 2)

    def test_sin_ningun_puerto_libre(self):
        self.preinstalar()
        tomados = []
        for i in range(6):
            s = socket.socket()
            s.bind(("127.0.0.1", self.puerto + i))
            s.listen()
            tomados.append(s)
        try:
            with self.assertRaises(ia_local.NoArranca) as cm:
                ia_local.asegurar()
        finally:
            for s in tomados:
                s.close()
        self.assertEqual(cm.exception.texto, ia_local.TXT_SIN_HUECO)
        self.assertEqual(self.eventos("arranque"), [])

    def test_parar_mata_el_grupo_y_es_idempotente(self):
        self.preinstalar()
        self.falso({"hijo": True})
        ia_local.asegurar()
        self.assertTrue(self.esperar(lambda: self.eventos("hijo")))
        jefe, hijo = self.eventos("arranque")[0]["pid"], self.eventos("hijo")[0]["pid"]
        self.assertTrue(ia_local._sigue_vivo(hijo))
        ia_local.parar()
        self.assertTrue(self.esperar(lambda: not ia_local._sigue_vivo(jefe) and not ia_local._sigue_vivo(hijo), 5))
        self.assertFalse((self.carpeta / "ollama.pid").exists())
        ia_local.parar()
        ia_local.parar()
        self.assertFalse(ia_local.estado()["en_marcha"])

    def test_parar_a_la_fuerza_si_no_hace_caso(self):
        self.preinstalar()
        self.falso({"ignorar_term": True})
        ia_local._ESPERA_PARAR = 1
        ia_local.asegurar()
        jefe = self.eventos("arranque")[0]["pid"]
        t = time.monotonic()
        ia_local.parar()
        self.assertLess(time.monotonic() - t, 5)
        self.assertTrue(self.esperar(lambda: not ia_local._sigue_vivo(jefe), 3))

    def test_sigue_vivo_aunque_acabe_el_hilo_que_lo_creo(self):
        self.preinstalar()
        h = threading.Thread(target=ia_local.asegurar)
        h.start()
        h.join(30)
        time.sleep(0.6)
        jefe = self.eventos("arranque")[0]["pid"]
        self.assertTrue(ia_local._sigue_vivo(jefe))
        self.assertTrue(ia_local.estado()["en_marcha"])

    def test_arranca_otra_vez_si_se_cae(self):
        self.preinstalar()
        ia_local.asegurar()
        jefe = self.eventos("arranque")[0]["pid"]
        os.killpg(jefe, signal.SIGKILL)         # (el nuestro, por su PID)
        self.assertTrue(self.esperar(lambda: not ia_local.estado()["en_marcha"], 5))
        ia_local.asegurar()
        self.assertEqual(len(self.eventos("arranque")), 2)

    def test_quitar_lo_borra_todo_y_para(self):
        self.preinstalar()
        ia_local.asegurar()
        jefe = self.eventos("arranque")[0]["pid"]
        self.assertTrue(ia_local.quitar())
        e = self.esperar_instalacion()
        self.assertEqual((e["fase"], e["instalada"], e["texto"], e["en_marcha"]), ("nada", False, "", False))
        self.assertFalse(self.carpeta.exists())
        self.assertTrue(self.esperar(lambda: not ia_local._sigue_vivo(jefe), 3))
        with self.assertRaises(ia_local.NoInstalada):
            ia_local.asegurar()


# ====================================================================================== huérfanos

class TestHuerfanos(Base):
    def huerfano(self, exe):
        """Un proceso que ya no es hijo nuestro (doble salto), con su propia sesión, como el de una app que se cerró mal."""
        codigo = ("import subprocess, sys; p = subprocess.Popen([sys.argv[1], '-c', 'import time; time.sleep(120)'], "
                  "start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL);"
                  " print(p.pid)")
        pid = int(subprocess.run([sys.executable, "-c", codigo, str(exe)], capture_output=True, text=True,
                                 timeout=30, check=True).stdout)
        self.otros_pids.append(pid)
        self.assertTrue(self.esperar(lambda: ia_local._exe_de(pid) is not None and ia_local._exe_de(pid).endswith(Path(exe).name), 5))
        return pid

    def test_para_el_nuestro(self):
        b = self.carpeta / "programa" / "bin" / "ollama"
        b.parent.mkdir(parents=True)
        shutil.copy2(os.path.realpath(sys.executable), b)       # un ejecutable de verdad cuyo exe ES nuestro programa
        pid = self.huerfano(b)
        self.assertTrue(ia_local._es_nuestro(pid))
        (self.carpeta / "ollama.pid").write_text(str(pid))
        self.assertTrue(ia_local.limpiar_huerfanos())
        self.assertTrue(self.esperar(lambda: not ia_local._sigue_vivo(pid), 5))
        self.assertFalse((self.carpeta / "ollama.pid").exists())

    def test_nunca_toca_otro_proceso(self):
        self.preinstalar()
        otro = Path(self.dir / "otro" / "ollama")         # se llama igual pero NO es nuestro programa
        otro.parent.mkdir()
        shutil.copy2(os.path.realpath(sys.executable), otro)
        for exe in (os.path.realpath(sys.executable), otro):
            pid = self.huerfano(exe)
            (self.carpeta / "ollama.pid").write_text(str(pid))
            self.assertFalse(ia_local.limpiar_huerfanos())
            self.assertFalse((self.carpeta / "ollama.pid").exists())
            time.sleep(0.3)
            self.assertTrue(ia_local._sigue_vivo(pid), exe)
            os.kill(pid, signal.SIGKILL)

    def test_pid_muerto_o_roto(self):
        self.carpeta.mkdir(parents=True)
        for texto in ("999999999", "basura", "", "1"):
            (self.carpeta / "ollama.pid").write_text(texto)
            self.assertFalse(ia_local.limpiar_huerfanos())
            self.assertFalse((self.carpeta / "ollama.pid").exists())
        self.assertFalse(ia_local.limpiar_huerfanos())          # sin archivo: nada

    def test_no_para_el_que_esta_en_marcha(self):
        self.preinstalar()
        ia_local.asegurar()
        self.assertFalse(ia_local.limpiar_huerfanos())
        self.assertTrue(ia_local.estado()["en_marcha"])


class TestRevisionRF(Base):
    """Lo que halló el revisor A (A-1…A-4) y B-6: cada caso exacto y sus variantes."""
    GRAFICA_LIBRE = {"nombre": "RTX", "vram_mb": 8000, "libre_mb": 7000}
    GRAFICA_LLENA = {"nombre": "RTX", "vram_mb": 8000, "libre_mb": 1000}

    def soltar_modelo(self):
        """Pasa el keep_alive sin uso: el proceso sigue vivo pero el modelo ya no está cargado."""
        self.falso({"descargado": True})
        self.assertFalse(ia_local._cargado())
        self.falso({})

    def ultima_carga(self):
        cargas = [e for e in self.eventos("peticion") if e["ruta"] in ("/api/generate", "/api/chat")]
        return cargas[-1]["cuerpo"]

    def env_ultimo(self):
        return self.eventos("arranque")[-1]["env"]

    # ------------------------------------------------------------------------------------ A-1
    def test_a1_proceso_nacido_sin_grafica_no_carga_en_ella(self):
        """Primera carga con la gráfica ocupada: el proceso nace sin ver la gráfica. Luego se libera y la memoria se
        llena: la guardia dice «gráfica» y NO mira la memoria; hay que relanzar el proceso (con la gráfica a la vista)
        y no cargar «a ver si cabe» en uno que la va a llevar a la RAM."""
        self.preinstalar()
        self.grafica, self.ram = dict(self.GRAFICA_LLENA), (16000, 12000)
        ia_local.asegurar(plazo=60)
        self.assertEqual(self.env_ultimo()["CUDA_VISIBLE_DEVICES"], "-1")
        self.soltar_modelo()
        self.grafica, self.ram = dict(self.GRAFICA_LIBRE), (16000, 1000)
        ia_local.asegurar(plazo=60)
        self.assertEqual(len(self.eventos("arranque")), 2, "el proceso ciego se relanza")
        self.assertIsNone(self.env_ultimo()["CUDA_VISIBLE_DEVICES"])
        self.assertEqual(self.ultima_carga()["options"], {"num_ctx": 24576})
        self.assertEqual((ia_local._donde, ia_local.mantener()), ("grafica", "5m"))
        self.assertEqual(ia_local._donde_proc, "grafica")

    def test_a1_variante_proceso_ciego_y_gpu_aun_ocupada_se_reaprovecha(self):
        """Sin cambio en la gráfica (sigue ocupada) no hay motivo para relanzar: un solo arranque."""
        self.preinstalar()
        self.grafica = dict(self.GRAFICA_LLENA)
        ia_local.asegurar(plazo=60)
        self.soltar_modelo()
        ia_local.asegurar(plazo=60)
        self.assertEqual(len(self.eventos("arranque")), 1)
        self.assertEqual(self.ultima_carga()["options"], {"num_ctx": 16384, "num_gpu": 0, "num_thread": 4})

    def test_a1_variante_proceso_con_grafica_y_gpu_llena_va_al_procesador_sin_relanzar(self):
        """Al revés: un proceso que SÍ ve la gráfica, ahora ocupada: se carga en el procesador con sus opciones (num_gpu 0)
        en el mismo proceso, y con la guardia de memoria."""
        self.preinstalar()
        self.grafica = dict(self.GRAFICA_LIBRE)
        ia_local.asegurar(plazo=60)
        self.assertIsNone(self.env_ultimo()["CUDA_VISIBLE_DEVICES"])
        self.soltar_modelo()
        self.grafica = dict(self.GRAFICA_LLENA)
        ia_local.asegurar(plazo=60)
        self.assertEqual(len(self.eventos("arranque")), 1)
        self.assertEqual(self.ultima_carga()["options"], {"num_ctx": 16384, "num_gpu": 0, "num_thread": 4})
        self.soltar_modelo()
        self.ram = (16000, 1000)
        with self.assertRaises(ia_local.SinMemoria):
            ia_local.asegurar(plazo=60)

    def test_a1_variante_relanzar_no_deja_procesos(self):
        """Tras el relanzado queda un solo proceso nuestro vivo (el viejo y su grupo se han ido)."""
        self.preinstalar()
        self.grafica = dict(self.GRAFICA_LLENA)
        ia_local.asegurar(plazo=60)
        viejo = self.eventos("arranque")[0]["pid"]
        self.soltar_modelo()
        self.grafica = dict(self.GRAFICA_LIBRE)
        ia_local.asegurar(plazo=60)
        self.assertFalse(ia_local._sigue_vivo(viejo))
        nuevo = self.eventos("arranque")[-1]["pid"]
        self.assertTrue(ia_local._sigue_vivo(nuevo))
        self.assertEqual(ia_local._proc.pid, nuevo)

    # ------------------------------------------------------------------------------------ A-2
    @unittest.skipUnless(HAY_ZSTD, "hace falta zstd para fabricar el .tar.zst")
    def test_a2_instalada_sin_librerias_de_la_grafica_va_por_el_procesador_y_instalar_las_coloca(self):
        """Instalar con SCRIPTS_ASIX_IA_DONDE=procesador (lo que dice el README) no extrae cuda_*. Abrir luego la app sin
        la variable: el plan es de procesador (con su guardia de memoria) y no se carga con 1 GB libre; pulsar Instalar
        otra vez coloca las librerías que faltaban."""
        self.servir(self.tar())
        self.grafica = dict(self.GRAFICA_LIBRE)
        os.environ["SCRIPTS_ASIX_IA_DONDE"] = "procesador"
        try:
            self.assertTrue(ia_local.instalar())
            self.assertEqual(self.esperar_instalacion()["fase"], "lista")
        finally:
            os.environ.pop("SCRIPTS_ASIX_IA_DONDE", None)
        lib = self.carpeta / "programa" / "lib" / "ollama"
        self.assertEqual(sorted(p.name for p in lib.glob("cuda_*")), [])
        self.assertIs(json.loads((self.carpeta / "estado.json").read_text())["grafica"], False)
        ia_local.parar()
        ia_local._olvidar()
        pl = ia_local.plan()
        self.assertEqual((pl["donde"], pl["ocupa_mb"], pl["contexto"]), ("procesador", 4000, 16384))
        self.assertEqual(ia_local.estado()["donde"], "procesador")
        self.ram = (16000, 1000)
        with self.assertRaises(ia_local.SinMemoria):
            ia_local.asegurar(plazo=60)
        self.ram = (16000, 12000)
        self.assertTrue(ia_local.instalar())
        self.assertEqual(self.esperar_instalacion()["fase"], "lista")
        self.assertTrue((lib / "cuda_v12").is_dir())
        self.assertIs(json.loads((self.carpeta / "estado.json").read_text())["grafica"], True)
        self.assertEqual(ia_local.plan()["donde"], "grafica")
        ia_local.parar()
        ia_local.asegurar(plazo=60)
        self.assertEqual(self.ultima_carga()["options"], {"num_ctx": 24576})

    def test_a2_variante_instalacion_antigua_sin_apuntar_se_mira_el_disco(self):
        """Un estado.json de antes (sin «grafica»): sin carpetas cuda_* es procesador; con ellas, gráfica."""
        self.grafica = dict(self.GRAFICA_LIBRE)
        self.preinstalar()
        datos = json.loads((self.carpeta / "estado.json").read_text())
        datos.pop("grafica")
        (self.carpeta / "estado.json").write_text(json.dumps(datos))
        self.assertEqual(ia_local.plan()["donde"], "procesador")
        (self.carpeta / "programa" / "lib" / "ollama" / "cuda_v12").mkdir()
        self.assertEqual(ia_local.plan()["donde"], "grafica")

    def test_a2_variante_lo_apuntado_manda_sobre_el_disco(self):
        self.grafica = dict(self.GRAFICA_LIBRE)
        self.preinstalar(libs=False)
        (self.carpeta / "programa" / "lib" / "ollama" / "cuda_v12").mkdir()
        self.assertEqual(ia_local.plan()["donde"], "procesador")      # (apuntado: se extrajo sin ellas)
        self.preinstalar(libs=True)
        self.assertEqual(ia_local.plan()["donde"], "grafica")

    def test_a2_variante_el_plan_de_lo_que_se_va_a_instalar_no_mira_lo_puesto(self):
        """Para extraer (o para saber cuánto sitio hace falta) se pregunta por la gráfica del PC, no por un programa viejo
        que no la traía; y sin nada puesto, `puesto` da igual."""
        eq = {"ram_mb": 16000, "libre_mb": 12000, "nucleos": 8, "disco_libre_mb": 500000, "arquitectura": "x86_64",
              "zstd": True, "grafica": dict(self.GRAFICA_LIBRE)}
        self.assertEqual(ia_local.plan(eq)["donde"], "grafica")                 # sin programa puesto
        self.preinstalar(libs=False)
        self.assertEqual(ia_local.plan(eq)["donde"], "procesador")
        self.assertEqual(ia_local.plan(eq, puesto=False)["donde"], "grafica")
        self.assertEqual(ia_local.plan(eq, puesto=False)["ocupa_mb"], 3900 + 2800)

    def test_a2_variante_programa_listo_pide_las_librerias_si_hay_gpu(self):
        eq = {"ram_mb": 16000, "libre_mb": 12000, "nucleos": 8, "disco_libre_mb": 500000, "arquitectura": "x86_64",
              "zstd": True, "grafica": dict(self.GRAFICA_LIBRE)}
        sin_gpu = {**eq, "grafica": None}
        self.preinstalar(libs=False)
        self.assertTrue(ia_local._programa_listo())                       # (sin mirar el PC: como siempre)
        self.assertTrue(ia_local._programa_listo(sin_gpu))
        self.assertFalse(ia_local._programa_listo(eq))
        self.preinstalar(libs=True)
        self.assertTrue(ia_local._programa_listo(eq))

    @unittest.skipUnless(HAY_ZSTD, "hace falta zstd para fabricar el .tar.zst")
    def test_a2_variante_la_instalacion_apunta_si_trae_las_librerias(self):
        for grafica, quiere in ((dict(self.GRAFICA_LIBRE), True), (None, False)):
            with self.subTest(grafica=bool(grafica)):
                ia_local.parar()
                shutil.rmtree(self.carpeta, ignore_errors=True)
                ia_local._olvidar()
                self.servir(self.tar())
                self.grafica = grafica
                self.assertTrue(ia_local.instalar())
                self.assertEqual(self.esperar_instalacion()["fase"], "lista")
                self.assertIs(json.loads((self.carpeta / "estado.json").read_text())["grafica"], quiere)

    def test_b6_sin_grafica_ocupa_4_0_gb(self):
        """B-6: sin gráfica NVIDIA la tarjeta dice 4,0 GB (3.900 + 100), como el contrato y el README; con gráfica, 6,7."""
        eq = {"ram_mb": 16000, "libre_mb": 12000, "nucleos": 8, "grafica": None, "disco_libre_mb": 500000,
              "arquitectura": "x86_64", "zstd": True}
        self.assertEqual(ia_local._gb(ia_local.plan(eq)["ocupa_mb"]), "4,0 GB")
        eq["grafica"] = dict(self.GRAFICA_LIBRE)
        self.assertEqual(ia_local._gb(ia_local.plan(eq)["ocupa_mb"]), "6,7 GB")
        eq["grafica"] = {"nombre": "MX", "vram_mb": 2048, "libre_mb": 2000}
        self.assertEqual(ia_local._gb(ia_local.plan(eq)["ocupa_mb"]), "4,0 GB")

    # ------------------------------------------------------------------------------------ A-3
    def test_a3_el_hijo_del_proceso_caido_no_queda_huerfano(self):
        """El jefe se cae (SIGKILL) y deja vivo un hijo de su grupo (el que carga el modelo): al volver a arrancar se
        acaba también con él."""
        self.preinstalar()
        self.falso({"hijo": True})
        ia_local.asegurar(plazo=60)
        jefe = self.eventos("arranque")[0]["pid"]
        hijo = self.eventos("hijo")[0]["pid"]
        self.otros_pids.append(hijo)
        self.falso({})
        os.kill(jefe, signal.SIGKILL)
        self.assertTrue(self.esperar(lambda: not ia_local._sigue_vivo(jefe), 10))
        self.assertTrue(ia_local._sigue_vivo(hijo), "(el hijo sobrevive al jefe: es lo que se quiere cubrir)")
        ia_local.asegurar(plazo=60)
        self.assertEqual(len(self.eventos("arranque")), 2)
        self.assertTrue(self.esperar(lambda: not ia_local._sigue_vivo(hijo), 10), "el hijo del proceso caído sigue vivo")

    def test_a3_variante_tras_parar_y_limpiar_tampoco_queda(self):
        self.preinstalar()
        self.falso({"hijo": True})
        ia_local.asegurar(plazo=60)
        jefe, hijo = self.eventos("arranque")[0]["pid"], self.eventos("hijo")[0]["pid"]
        self.otros_pids.append(hijo)
        self.falso({})
        os.kill(jefe, signal.SIGKILL)
        self.assertTrue(self.esperar(lambda: not ia_local._sigue_vivo(jefe), 10))
        ia_local.asegurar(plazo=60)
        ia_local.parar()
        ia_local._olvidar()
        ia_local.limpiar_huerfanos()
        self.assertFalse(ia_local._sigue_vivo(hijo))

    def test_a3_variante_proceso_caido_sin_hijos_arranca_otro_sin_ruido(self):
        """El caso de siempre (sin hijos) sigue igual: se cae, se vuelve a arrancar, un proceso vivo."""
        self.preinstalar()
        ia_local.asegurar(plazo=60)
        jefe = self.eventos("arranque")[0]["pid"]
        os.killpg(jefe, signal.SIGKILL)
        self.assertTrue(self.esperar(lambda: not ia_local.estado()["en_marcha"], 5))
        ia_local.asegurar(plazo=60)
        self.assertEqual(len(self.eventos("arranque")), 2)
        self.assertTrue(ia_local.estado()["en_marcha"])

    # ------------------------------------------------------------------------------------ A-4
    def instalar_con_disco_lleno(self, codigo, datos=None, **op):
        """Baja el programa con un disco que se llena al escribir el .part."""
        datos = datos or b"x" * (2 * MIB)
        s = self.servir(datos, **op)
        real_open = open

        class Lleno:
            def __init__(self, f):
                self.f = f

            def __enter__(self):
                return self

            def __exit__(self, *a):
                self.f.close()

            def write(self, b):
                raise OSError(codigo, os.strerror(codigo))

        def abrir(ruta, modo="r", *a, **k):
            f = real_open(ruta, modo, *a, **k)
            return Lleno(f) if str(ruta).endswith(".part") and ("w" in modo or "a" in modo) else f
        ia_local.open = abrir
        try:
            self.assertTrue(ia_local.instalar())
            return s, self.esperar_instalacion()
        finally:
            del ia_local.open

    def test_a4_disco_lleno_al_bajar_el_programa_lo_dice_y_no_reintenta(self):
        s, e = self.instalar_con_disco_lleno(errno.ENOSPC)
        self.assertEqual((e["fase"], e["texto"]), ("error", ia_local.TXT_LLENO))
        self.assertEqual(len(s.rangos), 1, "sin sitio no sirve reintentar")

    def test_a4_variante_cuota_de_disco_agotada(self):
        s, e = self.instalar_con_disco_lleno(errno.EDQUOT)
        self.assertEqual(e["texto"], ia_local.TXT_LLENO)
        self.assertEqual(len(s.rangos), 1)

    def test_a4_variante_otro_fallo_de_escritura_sigue_siendo_corte(self):
        """Un fallo de disco que no es «sin sitio» (EIO) sigue el camino de siempre: reintentos y «se ha cortado»."""
        s, e = self.instalar_con_disco_lleno(errno.EIO)
        self.assertEqual(e["texto"], ia_local.TXT_CORTE)
        self.assertGreaterEqual(len(s.rangos), 4)

    def test_a4_variante_un_corte_de_red_sigue_siendo_corte(self):
        self.servir(b"y" * (2 * MIB), cortar_en=MIB // 2, cortes=99)
        self.assertTrue(ia_local.instalar())
        e = self.esperar_instalacion()
        self.assertEqual(e["texto"], ia_local.TXT_CORTE)


class DondeAMano(unittest.TestCase):
    """SCRIPTS_ASIX_IA_DONDE=procesador descarta la gráfica aunque sea buena (pruebas y gráficas con problemas)."""

    def test_la_variable_manda_al_procesador(self):
        eq = {"ram_mb": 16000, "libre_mb": 12000, "nucleos": 8, "disco_libre_mb": 90000, "arquitectura": "x86_64",
              "zstd": True, "grafica": {"nombre": "NVIDIA de prueba", "vram_mb": 8000, "libre_mb": 7000}}
        viejo = os.environ.pop("SCRIPTS_ASIX_IA_DONDE", None)
        try:
            self.assertEqual(ia_local.plan(dict(eq))["donde"], "grafica")
            os.environ["SCRIPTS_ASIX_IA_DONDE"] = "procesador"
            pl = ia_local.plan(dict(eq))
            self.assertEqual((pl["donde"], pl["hilos"], pl["lenta"]), ("procesador", 4, True))
        finally:
            os.environ.pop("SCRIPTS_ASIX_IA_DONDE", None)
            if viejo is not None:
                os.environ["SCRIPTS_ASIX_IA_DONDE"] = viejo


if __name__ == "__main__":
    unittest.main(verbosity=2)
