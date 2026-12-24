"""La «IA integrada»: un Ollama PROPIO de la app, con un solo modelo, que vive en la carpeta de datos del alumno.

Por qué existe: así el Asistente funciona sin clave, sin cuenta y sin internet una vez instalado. La app baja el
programa (con su huella fijada aquí: nunca se ejecuta nada sin comprobarlo), baja el modelo, lo pone a punto, lo arranca
solo cuando hace falta y lo para al cerrar. Un Ollama que el alumno ya tenga (puerto 11434) no se toca jamás.

Reglas de la casa: solo biblioteca estándar; nada se calcula al importar (la carpeta y el puerto se leen del entorno en
cada uso); hilos daemon; un cerrojo para el estado; `estado()` nunca bloquea ni lanza; los procesos se paran por PID
(y el grupo de su sesión), nunca por nombre.
"""
import atexit
import ctypes
import errno
import hashlib
import http.client
import json
import math
import os
import platform
import queue
import shutil
import signal
import socket
import subprocess
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

VERSION = "0.40.25"
PROGRAMAS = {
    "x86_64": {"url": "https://github.com/ollama/ollama/releases/download/v0.40.25/ollama-linux-amd64.tar.zst",
               "bytes": 1756992961, "sha256": "48dae470e2cf4a5d42d36dcf8a9364facef4bd277bf2a7a5e7518a9991d4ef99"},
    "aarch64": {"url": "https://github.com/ollama/ollama/releases/download/v0.40.25/ollama-linux-arm64.tar.zst",
                "bytes": 1822796688, "sha256": "cdc2e8b70f6550fc42979eafc2dc1b8d1d2ed9343f430660696bb0a81027c373"},
}
MODELO = "nemotron-3.5-bolt:e2b"
MODELO_MB = 3900                    # lo que baja de verdad el modelo (medido: 3.905 MB)
NOMBRE_MODELO = "Nemotron 3.5 Bolt"
PUERTO_DEFECTO = 8792
PUERTO_SISTEMA = 11434          # el de un Ollama del sistema: nunca lo usamos
CONTEXTO_GRAFICA, CONTEXTO_PROCESADOR = 24576, 16384

# --- textos para el alumno (castellano llano, tal como vienen en el contrato)
TXT_NO_COMPATIBLE = "Este PC no es compatible con la IA integrada. Usa una clave gratuita."
TXT_SIN_ZSTD = "Falta una pieza del sistema (zstd). Vuelve a ejecutar instalar.sh y prueba otra vez."
TXT_POCA_RAM = "Este PC tiene poca memoria para llevar una IA dentro. Usa una clave gratuita (es gratis y va mejor)."
TXT_DISCO = "Hacen falta unos {n} GB libres en el disco y quedan {m}."
TXT_AVISO_GRAFICA = "Tu PC tiene gráfica NVIDIA: la IA integrada irá rápida."
TXT_AVISO_PROCESADOR = ("Tu PC no tiene gráfica NVIDIA: la IA integrada funciona, pero va más lenta (una práctica puede "
                        "tardar unos minutos).")
TXT_AVISO_VM = " Con una máquina virtual encendida puede ir justa de memoria."
TXT_DANADA = "La descarga ha llegado dañada. Pulsa Instalar para repetirla."
TXT_CORTE = "Se ha cortado la descarga. Pulsa Instalar y sigue por donde iba."
TXT_MEDIAS = "Instalación a medias: pulsa Instalar para seguir."
TXT_PRIMERA = "Preparándola por primera vez (puede tardar un par de minutos)…"
TXT_PONIENDO = "Poniéndola en marcha…"
TXT_SIN_MEMORIA = ("Ahora no hay memoria libre para la IA integrada: hacen falta unos 5 GB y quedan {n}. Cierra alguna "
                   "máquina virtual o usa una clave gratuita.")
TXT_LLENO = "No queda sitio en el disco. Libera espacio y pulsa Instalar para seguir."
TXT_NO_EXTRAE = "No se ha podido colocar el programa en el disco. Comprueba que queda sitio y pulsa Instalar otra vez."
TXT_NO_INSTALADA = "La IA integrada no está instalada. Instálala desde Ajustes."
TXT_SIN_MODELO = "Falta el modelo de la IA integrada. Pulsa Instalar en Ajustes para bajarlo."
TXT_NO_ARRANCA = ("La IA integrada no ha podido ponerse en marcha. Prueba otra vez; si sigue igual, quítala y vuelve a "
                  "instalarla.")
TXT_TARDA = "La IA integrada tarda demasiado en ponerse en marcha. Prueba otra vez en un momento."
TXT_SIN_HUECO = ("La IA integrada no encuentra un hueco libre en este PC para ponerse en marcha. Cierra otros programas y "
                 "prueba otra vez.")
TXT_NO_CARGA = "La IA integrada no ha podido cargar el modelo. Prueba otra vez en un momento."
TXT_FALLO = "No se ha podido instalar la IA integrada. Pulsa Instalar para repetirlo."
TXT_NO_QUITA = "No se ha podido quitar del todo la IA integrada. Cierra la app y prueba otra vez."

# --- ajustes que las pruebas cambian (nunca la página)
_ESPERA_RED = (3, 10, 30)       # esperas entre los 3 reintentos tras un corte de red
_PLAZO_RED = 20                 # sin recibir nada en este tiempo, la descarga se da por cortada
_PLAZO_PULL = 300               # el modelo puede callar un rato mientras comprueba lo bajado
_ESPERA_LISTO = 40              # lo que puede tardar en contestar al arrancar
_ESPERA_PARAR = 8               # entre SIGTERM y SIGKILL
_PLAZO_PUESTA = 300             # la primera consulta tras instalar tarda ~1 min
_TROZO = 1 << 20
_PUERTOS_EXTRA = 5
_VIDA_GRAFICA = 60              # lo que vale la lectura de nvidia-smi para estado() (es lenta)


class ErrorIA(Exception):
    """Un fallo con una frase para el alumno en `texto`."""

    def __init__(self, texto):
        super().__init__(texto)
        self.texto = texto


class NoInstalada(ErrorIA):
    pass


class SinMemoria(ErrorIA):
    pass


class NoArranca(ErrorIA):
    pass


class Cancelado(Exception):
    """Lo ha pedido quien llama (botón Cancelar, Parar del Asistente, cierre de la app)."""


class _Corte(Exception):
    """Un corte de red (o del proceso) que merece reintento."""


# ------------------------------------------------------------------------------------------ estado en memoria

_cerrojo = threading.Lock()         # protege todo lo de abajo; nunca se tiene mientras se espera a la red o a un proceso
_arranque = threading.Lock()        # un solo arranque/carga del modelo a la vez (doble comprobación dentro)
_cancelar = threading.Event()


def _vacio():
    return {"fase": "nada", "paso": 0, "hecho_mb": 0, "total_mb": 0, "texto": "", "error": ""}


_est = _vacio()
_hilo = None
_quitando = False
_proc = None
_puerto = None
_donde = None                       # dónde está cargado el modelo ahora (la guardia puede elegir procesador)
_donde_proc = None                  # con qué «donde» nació el proceso: uno que no ve la gráfica no vale para cargar en ella
_atexit_puesto = False
_cache_grafica = None               # (instante, lectura) para estado()
_refrescando = False
_lanzador_cola = None


def _olvidar():
    """Deja la memoria como recién importado (para las pruebas: «cerrar y volver a abrir la app»)."""
    global _est, _hilo, _quitando, _puerto, _donde, _donde_proc, _cache_grafica
    with _cerrojo:
        _est, _hilo, _quitando, _puerto, _donde, _cache_grafica = _vacio(), None, False, None, None, None
        _donde_proc = None
        _cancelar.clear()


# ------------------------------------------------------------------------------------------ rutas y puerto

def carpeta():
    """La carpeta de la IA integrada. Se calcula en cada uso: así las pruebas la cambian con el entorno."""
    propia = os.environ.get("SCRIPTS_ASIX_IA_LOCAL")
    if propia:
        return Path(propia)
    datos = os.environ.get("SCRIPTS_ASIX_DATA") or str(Path.home() / ".local" / "share" / "scripts-asix")
    return Path(datos) / "ia-local"


def _binario():
    return carpeta() / "programa" / "bin" / "ollama"


def _puerto_base():
    try:
        return int(os.environ.get("SCRIPTS_ASIX_IA_PORT", PUERTO_DEFECTO))
    except ValueError:
        return PUERTO_DEFECTO


def puerto():
    """El puerto en uso (el elegido al arrancar, si el primero estaba ocupado) o el de partida."""
    return _puerto or _puerto_base()


def direccion():
    return f"http://127.0.0.1:{puerto()}"


# ------------------------------------------------------------------------------------------ el equipo

def _leer_meminfo():
    """(MemTotal, MemAvailable) en MB."""
    datos = {}
    with open("/proc/meminfo", encoding="ascii", errors="replace") as f:
        for linea in f:
            clave, _, valor = linea.partition(":")
            if clave in ("MemTotal", "MemAvailable"):
                datos[clave] = int(valor.split()[0]) // 1024
    return datos.get("MemTotal", 0), datos.get("MemAvailable", 0)


def _grafica_de(texto):
    """Lee la salida de nvidia-smi (nombre, total, libre por renglón). Con varias, la de más memoria."""
    mejor = None
    for linea in (texto or "").splitlines():
        partes = [p.strip() for p in linea.rsplit(",", 2)]
        if len(partes) != 3:
            continue
        try:
            g = {"nombre": partes[0], "vram_mb": int(float(partes[1])), "libre_mb": int(float(partes[2]))}
        except ValueError:
            continue
        if mejor is None or g["vram_mb"] > mejor["vram_mb"]:
            mejor = g
    return mejor


def _leer_grafica():
    """La gráfica NVIDIA (solo esas se aceleran) o None. Plazo de 4 s: con el controlador atascado no esperamos más."""
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=4, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    return _grafica_de(r.stdout) if r.returncode == 0 else None


def _leer_disco(ruta):
    """MB libres donde irá la carpeta (sube hasta la primera carpeta que exista)."""
    p = Path(ruta)
    while not p.exists() and p != p.parent:
        p = p.parent
    return shutil.disk_usage(p).free // (1024 * 1024)


def _leer_nucleos():
    """Núcleos físicos (los hilos de verdad que rinden); si no se sabe, los lógicos."""
    pares, fisico, nucleo = set(), None, None
    try:
        with open("/proc/cpuinfo", encoding="ascii", errors="replace") as f:
            for linea in list(f) + [""]:
                clave, _, valor = linea.partition(":")
                clave = clave.strip()
                if clave == "physical id":
                    fisico = valor.strip()
                elif clave == "core id":
                    nucleo = valor.strip()
                elif not linea.strip():
                    if nucleo is not None:
                        pares.add((fisico, nucleo))
                    fisico = nucleo = None
    except OSError:
        pass
    return len(pares) or os.cpu_count() or 2


def _leer_arquitectura():
    m = platform.machine().lower()
    return {"amd64": "x86_64", "x64": "x86_64", "arm64": "aarch64"}.get(m, m)


def _hay_zstd():
    return bool(shutil.which("zstd") and shutil.which("tar"))


def _a_salvo(funcion, defecto, *args):
    try:
        return funcion(*args)
    except Exception:
        return defecto


def _grafica_rapida():
    """La gráfica para estado(): nvidia-smi puede tardar (hasta 4 s con el controlador atascado), así que se lee en
    otro hilo y se guarda un rato. La primera vez se espera como mucho 1 s; si no ha contestado, se sigue sin ella."""
    global _refrescando
    with _cerrojo:
        cache, lanzar = _cache_grafica, False
        if not _refrescando and (cache is None or time.monotonic() - cache[0] > _VIDA_GRAFICA):
            _refrescando = lanzar = True
    if lanzar:
        hecho = threading.Event()

        def refrescar():
            global _cache_grafica, _refrescando
            valor = _a_salvo(_leer_grafica, cache[1] if cache else None)
            with _cerrojo:
                _cache_grafica, _refrescando = (time.monotonic(), valor), False
            hecho.set()
        threading.Thread(target=refrescar, daemon=True, name="ia-local-grafica").start()
        if cache is None:
            hecho.wait(1.0)
    with _cerrojo:
        cache = _cache_grafica
    return cache[1] if cache else None


def _equipo(rapido=False):
    ram, libre = _a_salvo(_leer_meminfo, (0, 0))
    return {"ram_mb": ram, "libre_mb": libre, "nucleos": _a_salvo(_leer_nucleos, 2),
            "grafica": _grafica_rapida() if rapido else _a_salvo(_leer_grafica, None),
            "disco_libre_mb": _a_salvo(_leer_disco, 0, carpeta()), "arquitectura": _a_salvo(_leer_arquitectura, ""),
            "zstd": bool(_a_salvo(_hay_zstd, False))}


def equipo():
    """Lo que tiene este PC (memoria, núcleos, gráfica NVIDIA, disco, arquitectura, zstd). Nunca lanza."""
    try:
        return _equipo()
    except Exception:
        return {"ram_mb": 0, "libre_mb": 0, "nucleos": 2, "grafica": None, "disco_libre_mb": 0, "arquitectura": "",
                "zstd": False}


# ------------------------------------------------------------------------------------------ el plan

def _mb(n_bytes):
    return int(round(n_bytes / (1024 * 1024)))


def _miles(n):
    return f"{int(n):,}".replace(",", ".")


def _gb(mb):
    """«3,2 GB» (GB de 1.000 MB, como el botón «baja 5,8 GB»)."""
    return f"{mb / 1000:.1f}".replace(".", ",") + " GB"


def _hilos(eq):
    return min(6, max(2, int(eq.get("nucleos") or 2) // 2))


def _grafica_buena(eq):
    """¿Va en la gráfica? Solo una NVIDIA con 3,5 GB o más. `SCRIPTS_ASIX_IA_DONDE=procesador` la descarta a mano:
    sirve para probar el camino lento y para quien tenga problemas con su gráfica."""
    if os.environ.get("SCRIPTS_ASIX_IA_DONDE", "").strip().lower() == "procesador":
        return False
    g = eq.get("grafica")
    return bool(g and int(g.get("vram_mb") or 0) >= 3500)


def _ocupado_ya_mb():
    """Lo que ya hay bajado o colocado en la carpeta: al seguir una instalación a medias no se vuelve a pedir ese sitio."""
    total = 0
    for raiz, _, nombres in os.walk(carpeta()):
        for n in nombres:
            try:
                total += os.lstat(os.path.join(raiz, n)).st_size
            except OSError:
                pass
    return _mb(total)


def _libs_grafica():
    """¿El programa que hay puesto trae las librerías de la gráfica? Se apunta en estado.json al extraerlo (`grafica`);
    en una instalación anterior, que no lo apuntaba, se mira el disco. Sin programa puesto no hay nada que mirar: el plan
    es el de lo que se va a instalar."""
    if not _binario().is_file():
        return True
    dato = _leer_json(carpeta() / "estado.json").get("grafica")
    if isinstance(dato, bool):
        return dato
    return any((carpeta() / "programa" / "lib" / "ollama").glob("cuda_*"))


def plan(eq=None, puesto=True):
    """Si este PC puede llevar la IA integrada y cómo (gráfica o procesador, hilos, contexto, cuánto baja y ocupa).

    Los campos de «cómo» se rellenan siempre, aunque no sea apta: asegurar() los usa con la IA ya instalada. Un programa
    instalado SIN las librerías de la gráfica (con SCRIPTS_ASIX_IA_DONDE=procesador, o antes de poner el controlador de
    NVIDIA) solo puede ir por el procesador, con su guardia de memoria: `puesto=False` da el plan de lo que se va a
    instalar, sin mirar lo que haya puesto."""
    eq = equipo() if eq is None else eq
    prog = PROGRAMAS.get(eq.get("arquitectura") or "")
    grafica = _grafica_buena(eq) and (not puesto or _libs_grafica())
    baja = (_mb(prog["bytes"]) if prog else _mb(PROGRAMAS["x86_64"]["bytes"])) + MODELO_MB
    ocupa = MODELO_MB + (2800 if grafica else 100)     # (medido: 6,7 GB con las librerías de NVIDIA; 4,0 sin ellas)
    if grafica:
        p = {"donde": "grafica", "hilos": 0, "contexto": CONTEXTO_GRAFICA, "lenta": False, "aviso": TXT_AVISO_GRAFICA}
    else:
        aviso = TXT_AVISO_PROCESADOR + (TXT_AVISO_VM if int(eq.get("ram_mb") or 0) < 11500 else "")
        p = {"donde": "procesador", "hilos": _hilos(eq), "contexto": CONTEXTO_PROCESADOR, "lenta": True, "aviso": aviso}
    p.update(apto=True, motivo="", baja_mb=baja, ocupa_mb=ocupa)
    falta = baja + ocupa + 1500
    if not prog:
        p.update(apto=False, motivo=TXT_NO_COMPATIBLE)
    elif not eq.get("zstd"):
        p.update(apto=False, motivo=TXT_SIN_ZSTD)
    elif int(eq.get("ram_mb") or 0) < 7500:
        p.update(apto=False, motivo=TXT_POCA_RAM)
    elif not _a_salvo(instalada, False) and int(eq.get("disco_libre_mb") or 0) < falta - _a_salvo(_ocupado_ya_mb, 0):
        necesita = falta - _a_salvo(_ocupado_ya_mb, 0)
        p.update(apto=False, motivo=TXT_DISCO.format(n=math.ceil(necesita / 1000), m=_gb(int(eq.get("disco_libre_mb") or 0))))
    return p


def _plan_rapido():
    return plan(_equipo(rapido=True))


def _opciones_para(donde, eq):
    if donde == "grafica":
        return {"num_ctx": CONTEXTO_GRAFICA}
    return {"num_ctx": CONTEXTO_PROCESADOR, "num_gpu": 0, "num_thread": _hilos(eq)}


def _donde_ahora():
    return _donde or _plan_rapido()["donde"]


def opciones():
    """Lo que va en `options` de cada consulta. Sigue a la carga de verdad (la guardia puede haber elegido procesador)."""
    return _opciones_para(_donde_ahora(), _equipo(rapido=True))


def _mantener(donde):
    return "5m" if donde == "grafica" else "2m"


def mantener():
    """Cuánto se queda cargado el modelo sin uso: menos en procesador, que ocupa la memoria de todos."""
    return _mantener(_donde_ahora())


# ------------------------------------------------------------------------------------------ disco: estado.json

def _leer_json(ruta):
    try:
        with open(ruta, encoding="utf-8") as f:
            dato = json.load(f)
        return dato if isinstance(dato, dict) else {}
    except (OSError, ValueError):
        return {}


def _escribir_json(ruta, dato):
    """De un golpe (archivo nuevo + os.replace): cortar la luz a mitad no deja un estado.json roto."""
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_name(ruta.name + ".tmp")
    tmp.write_text(json.dumps(dato, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, ruta)


def instalada():
    """¿Está entera? El programa en su sitio y el estado.json que solo se escribe al terminar."""
    return _binario().is_file() and _leer_json(carpeta() / "estado.json").get("modelo") == MODELO


def _a_medias():
    c = carpeta()
    if not c.is_dir():
        return False
    for sitio in ("descargas", "modelos", "programa.nuevo", "programa.viejo", "programa"):
        p = c / sitio
        if p.is_dir() and any(p.iterdir()):
            return True
    return False


def _programa_listo(eq=None):
    """¿El programa ya está y es de esta VERSION? Así instalar otra vez no lo vuelve a bajar. Con `eq`, también debe traer
    las librerías de la gráfica si este PC la va a usar: si se instaló sin ellas, Instalar lo coloca otra vez."""
    b = _binario()
    if not b.is_file():
        return False
    if eq is not None and _grafica_buena(eq) and not _libs_grafica():
        return False
    if _leer_json(carpeta() / "estado.json").get("version") == VERSION:
        return True
    try:       # (con OLLAMA_HOST propio: ni preguntando la versión se toca un Ollama del sistema)
        r = subprocess.run([str(b), "-v"], capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL,
                           env={**os.environ, "OLLAMA_HOST": f"127.0.0.1:{puerto()}", "HOME": str(carpeta() / "casa")})
        return VERSION in (r.stdout + r.stderr)
    except (OSError, subprocess.SubprocessError):
        return False


# ------------------------------------------------------------------------------------------ estado público

def _poner(fase, **cambios):
    """Cambia el estado en memoria. Mientras se quita, el estado es de quitar; tras pedir cancelar, el hilo de instalar
    ya solo puede dejar un final (nada, error o lista), no volver a poner «Bajando…»."""
    with _cerrojo:
        if _quitando or (_cancelar.is_set() and fase not in ("nada", "error", "lista")):
            return
        _est["fase"] = fase
        _est.update(cambios)


def _texto_progreso(que, paso, hecho, total):
    return f"Bajando {que} ({paso} de 2): {_miles(hecho)} de {_miles(total)} MB"


def _ocupado():
    return bool((_hilo and _hilo.is_alive()) or _quitando)


def instalando():
    """¿Hay una instalación (o un quitar) en curso? El servidor lo cuenta como «ocupado»: no se apaga a mitad."""
    with _cerrojo:
        return _ocupado()


def quitando():
    """¿Se está QUITANDO (no instalando)? El servidor lo usa para que, al cerrar la ventana, no se hable de «instalar»."""
    with _cerrojo:
        return _quitando


def estado():
    """Todo lo que la página enseña. Nunca bloquea (no espera al hilo de instalar) y nunca lanza."""
    try:
        with _cerrojo:
            e, ocupado, proc, donde = dict(_est), _ocupado(), _proc, _donde
        inst = instalada()
        pl = _plan_rapido()
        fase, texto = e["fase"], e["texto"]
        if not ocupado and fase in ("nada", "lista", "cancelando"):
            if inst:
                fase, texto, e["paso"] = "lista", "Lista", 0
            else:
                fase, texto, e["paso"] = "nada", (TXT_MEDIAS if _a_medias() else ""), 0
        if fase == "error":
            texto = e["error"] or texto
        en_marcha = bool(proc is not None and proc.poll() is None)
        return {"fase": fase, "instalada": inst, "paso": e["paso"], "hecho_mb": e["hecho_mb"], "total_mb": e["total_mb"],
                "texto": texto, "error": e["error"] if fase == "error" else "", "modelo": NOMBRE_MODELO, "version": VERSION,
                "ocupa_mb": _ocupado_ya_mb() if inst else pl["ocupa_mb"], "en_marcha": en_marcha,
                "donde": (donde if en_marcha and donde else pl["donde"]), "plan": pl}
    except Exception:
        return {"fase": "error", "instalada": False, "paso": 0, "hecho_mb": 0, "total_mb": 0, "texto": TXT_FALLO,
                "error": TXT_FALLO, "modelo": NOMBRE_MODELO, "version": VERSION, "ocupa_mb": 0, "en_marcha": False,
                "donde": "procesador", "plan": {"apto": False, "motivo": TXT_FALLO, "donde": "procesador", "hilos": 2,
                                                "contexto": CONTEXTO_PROCESADOR, "aviso": "", "baja_mb": 0,
                                                "ocupa_mb": 0, "lenta": True}}


# ------------------------------------------------------------------------------------------ instalar / cancelar / quitar

def instalar():
    """Arranca UN hilo de instalación y vuelve enseguida. Si ya hay uno (o se está quitando), no hace nada.

    Devuelve True si ha empezado. Con el plan no apto no empieza y deja el motivo como error."""
    global _hilo
    pl = plan(puesto=False)         # (lo que se va a instalar: si faltan las librerías de la gráfica, se colocan)
    with _cerrojo:
        if _ocupado():
            return False
        if not pl["apto"]:
            _est.update(_vacio(), fase="error", error=pl["motivo"], texto=pl["motivo"])
            return False
        _cancelar.clear()
        _est.update(_vacio(), fase="comprobando", paso=1, texto="Preparando la instalación…")
        _hilo = threading.Thread(target=_instalar, daemon=True, name="ia-local-instalar")
        _hilo.start()
    return True


def cancelar():
    """Para la instalación en curso. Los trozos ya bajados se quedan para seguir luego."""
    with _cerrojo:
        if not (_hilo and _hilo.is_alive()) or _quitando:
            return False
        _cancelar.set()
        _est.update(fase="cancelando", texto="Cancelando…")
    return True


def quitar():
    """Para el proceso y borra la carpeta entera (programa, modelos, descargas). Trabaja en otro hilo: esperar a que
    acabe una descarga cortada puede tardar unos segundos y la página no debe quedarse colgada."""
    global _quitando
    with _cerrojo:
        if _quitando:
            return False
        _quitando = True
        hilo = _hilo
        _cancelar.set()
        _est.update(_vacio(), fase="quitando", texto="Quitando la IA integrada…")
    threading.Thread(target=_quitar, args=(hilo,), daemon=True, name="ia-local-quitar").start()
    return True


def _quitar(hilo):
    global _quitando, _donde, _hilo
    try:
        if hilo is not None:
            hilo.join()
        parar()
        limpiar_huerfanos()
        c = carpeta()
        if _se_puede_borrar(c):
            shutil.rmtree(c, ignore_errors=True)
        ok = not c.exists()
    except Exception:
        traceback.print_exc()
        ok = False
    with _cerrojo:
        _donde, _hilo = None, None
        _cancelar.clear()
        _est.update(_vacio()) if ok else _est.update(_vacio(), fase="error", error=TXT_NO_QUITA, texto=TXT_NO_QUITA)
        _quitando = False


def _se_puede_borrar(c):
    """Por si el entorno apuntara a un sitio absurdo: nunca se borra la raíz, el home ni una carpeta de primer nivel."""
    try:
        r = c.resolve()
    except OSError:
        return False
    return len(r.parts) >= 3 and r != Path.home().resolve()


def _instalar():
    """Los cuatro pasos: programa, arrancar + modelo, puesta a punto, estado.json. Cada paso mira «cancelar»."""
    corta = _cancelar.is_set
    try:
        ya_estaba = instalada()     # (para el texto: la puesta a punto larga solo pasa la primera vez)
        eq = equipo()
        _limpiar_restos()
        if not _programa_listo(eq):
            final = _bajar_programa(eq, corta)
            _extraer(final, plan(eq, puesto=False), corta)
        pl = plan(eq)               # (ya con el programa que hay de verdad: lo de la gráfica sale de lo extraído)
        _mirar(corta)
        _poner("arrancando", paso=2, hecho_mb=0, total_mb=0, texto="Poniendo en marcha la IA integrada…")
        with _tomar(_arranque, corta, None):
            base = _arrancar(corta, None, pl["donde"])
        _bajar_modelo(base, corta)
        _poner("preparando", paso=2, hecho_mb=0, total_mb=0, texto=TXT_PONIENDO if ya_estaba else TXT_PRIMERA)
        fin = time.monotonic() + _PLAZO_PUESTA
        with _tomar(_arranque, corta, fin):
            base = _arrancar(corta, fin, pl["donde"])
            donde = _en_hilo(_guardia, corta, fin, "ia-local-guardia")
            _cargar(base, donde, corta, fin, consulta=True)
            _poner_donde(donde)
        datos = _leer_json(carpeta() / "estado.json")
        datos.update(version=VERSION, modelo=MODELO, donde=donde, fecha=time.strftime("%Y-%m-%d %H:%M"))
        _escribir_json(carpeta() / "estado.json", datos)
        _poner("lista", paso=0, hecho_mb=0, total_mb=0, texto="Lista", error="")
    except Cancelado:
        parar()
        _poner("nada", paso=0, hecho_mb=0, total_mb=0,
               texto=TXT_MEDIAS if _a_medias() else "", error="")
    except ErrorIA as e:
        parar()
        _poner("error", paso=0, texto=e.texto, error=e.texto)
    except Exception:
        traceback.print_exc()
        parar()
        _poner("error", paso=0, texto=TXT_FALLO, error=TXT_FALLO)


def _poner_donde(donde):
    global _donde
    with _cerrojo:
        _donde = donde


def _limpiar_restos():
    """Lo que deja una extracción cortada (luz, cierre): nunca se aprovecha, se borra y se repite."""
    c = carpeta()
    for sitio in ("programa.nuevo", "programa.viejo"):
        shutil.rmtree(c / sitio, ignore_errors=True)


def _mirar(corta):
    if corta and corta():
        raise Cancelado()


def _dormir(segundos, corta):
    fin = time.monotonic() + segundos
    while time.monotonic() < fin:
        _mirar(corta)
        time.sleep(min(0.2, max(0.0, fin - time.monotonic())))
    _mirar(corta)


class _tomar:
    """Toma un cerrojo sin dejar de mirar «cancelar» ni el plazo (otro hilo puede estar cargando el modelo un minuto)."""

    def __init__(self, cerrojo, corta, fin):
        self.cerrojo, self.corta, self.fin = cerrojo, corta, fin

    def __enter__(self):
        while not self.cerrojo.acquire(timeout=0.2):
            _mirar(self.corta)
            if self.fin is not None and time.monotonic() > self.fin:
                raise NoArranca(TXT_TARDA)
        return self

    def __exit__(self, *exc):
        self.cerrojo.release()


# ------------------------------------------------------------------------------------------ paso 1: el programa

def _comprobar_url(url):
    """Solo https (o 127.0.0.1, que es lo que usan las pruebas)."""
    partes = urllib.parse.urlsplit(url)
    if partes.scheme == "https" or (partes.scheme == "http" and partes.hostname == "127.0.0.1"):
        return
    raise ErrorIA(TXT_FALLO)


def _bajar_programa(eq, corta):
    """Baja el programa a descargas/<nombre>.part (reanudando), comprueba tamaño y huella y lo deja como <nombre>."""
    prog = PROGRAMAS[eq["arquitectura"]]
    url, total, huella = prog["url"], int(prog["bytes"]), prog["sha256"].lower()
    _comprobar_url(url)
    descargas = carpeta() / "descargas"
    descargas.mkdir(parents=True, exist_ok=True)
    nombre = urllib.parse.urlsplit(url).path.rsplit("/", 1)[-1] or "ollama.tar.zst"
    final, parte = descargas / nombre, descargas / (nombre + ".part")
    total_mb = _mb(total)
    if final.is_file() and final.stat().st_size == total:
        bajado = final              # (una extracción cortada lo dejó entero: se comprueba otra vez y se aprovecha)
    else:
        final.unlink(missing_ok=True)

        def aviso(hecho):
            _poner("bajando_programa", paso=1, hecho_mb=_mb(hecho), total_mb=total_mb,
                   texto=_texto_progreso("el programa", 1, _mb(hecho), total_mb))
        _descargar(url, parte, total, corta, aviso)
        bajado = parte
    _poner("comprobando", paso=1, hecho_mb=total_mb, total_mb=total_mb, texto="Comprobando el programa (1 de 2)…")
    if bajado.stat().st_size != total or _sha256(bajado, corta) != huella:
        bajado.unlink(missing_ok=True)
        raise ErrorIA(TXT_DANADA)
    if bajado != final:
        os.replace(bajado, final)
    return final


def _descargar(url, parte, total, corta, aviso):
    """Baja hasta tener `total` bytes. Un corte se reintenta 3 veces (con espera); si se avanzó algo, la cuenta empieza
    de nuevo. Luego, error que se puede seguir con Instalar."""
    fallos = 0
    while True:
        _mirar(corta)
        tengo = parte.stat().st_size if parte.exists() else 0
        if tengo > total:           # más grande de lo que debe: no es lo que esperamos
            parte.unlink()
            raise ErrorIA(TXT_DANADA)
        aviso(tengo)
        if tengo == total:
            return
        try:
            _un_tiron(url, parte, tengo, total, corta, aviso)
            continue
        except urllib.error.HTTPError as e:
            if e.code == 416:
                parte.unlink(missing_ok=True)       # lo que teníamos ya no cuadra con el servidor: de cero
            elif e.code not in (408, 429, 500, 502, 503, 504):
                raise ErrorIA(TXT_CORTE) from e
            error = e
        except (OSError, http.client.HTTPException, _Corte) as e:
            if getattr(e, "errno", None) in (errno.ENOSPC, errno.EDQUOT):
                raise ErrorIA(TXT_LLENO) from e      # sin sitio no sirve reintentar: se dice la causa de verdad
            error = e
        ahora = parte.stat().st_size if parte.exists() else 0
        fallos = 1 if ahora > tengo else fallos + 1
        if fallos > len(_ESPERA_RED):
            raise ErrorIA(TXT_CORTE) from error
        espera = _ESPERA_RED[fallos - 1]
        _poner("bajando_programa", texto=f"Se ha cortado la descarga: vuelvo a probar en {espera:g} s…")
        _dormir(espera, corta)


def _un_tiron(url, parte, tengo, total, corta, aviso):
    cabeceras = {"User-Agent": "scripts-asix", "Accept-Encoding": "identity"}
    if tengo:
        cabeceras["Range"] = f"bytes={tengo}-"
    with urllib.request.urlopen(urllib.request.Request(url, headers=cabeceras), timeout=_PLAZO_RED) as r:
        modo = "ab"
        if r.status == 206:
            rango = r.headers.get("Content-Range", "")
            if not rango.startswith(f"bytes {tengo}-"):
                raise _Corte("rango inesperado")
        else:                       # el servidor no reanuda: se empieza de cero
            modo, tengo = "wb", 0
        with open(parte, modo) as f:
            while True:
                _mirar(corta)
                trozo = r.read1(_TROZO)
                if not trozo:
                    break
                f.write(trozo)
                tengo += len(trozo)
                if tengo > total:
                    break
                aviso(tengo)
    if tengo < total:
        raise _Corte("descarga incompleta")


def _sha256(ruta, corta):
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        while True:
            _mirar(corta)
            trozo = f.read(4 << 20)
            if not trozo:
                return h.hexdigest()
            h.update(trozo)


def _extraer(final, pl, corta):
    """Extrae en programa.nuevo/ y lo cambia de un golpe por programa/: nunca queda un programa a medias.
    Sin gráfica NVIDIA no se sacan las librerías de CUDA (unos 2,4 GB que no se usarían)."""
    _poner("extrayendo", paso=1, texto="Instalando el programa (1 de 2)…")
    c = carpeta()
    nuevo, viejo, programa = c / "programa.nuevo", c / "programa.viejo", c / "programa"
    shutil.rmtree(nuevo, ignore_errors=True)
    nuevo.mkdir(parents=True)
    orden = ["tar", "--zstd", "-x", "--no-same-owner"]
    if pl["donde"] != "grafica":
        orden.append("--exclude=lib/ollama/cuda_*")
    orden += ["-f", str(final), "-C", str(nuevo)]
    with tempfile.TemporaryFile() as errores:
        try:
            p = subprocess.Popen(orden, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errores)
        except OSError as e:
            shutil.rmtree(nuevo, ignore_errors=True)
            raise ErrorIA(TXT_SIN_ZSTD) from e
        while p.poll() is None:
            if corta():
                p.kill()
                p.wait()
                shutil.rmtree(nuevo, ignore_errors=True)
                raise Cancelado()
            time.sleep(0.2)
    if p.returncode != 0 or not (nuevo / "bin" / "ollama").is_file():
        shutil.rmtree(nuevo, ignore_errors=True)
        raise ErrorIA(TXT_NO_EXTRAE)
    b = nuevo / "bin" / "ollama"
    b.chmod(b.stat().st_mode | 0o755)
    parar()                         # (si corría un programa viejo, se para antes de cambiarlo)
    shutil.rmtree(viejo, ignore_errors=True)
    if programa.exists():
        os.replace(programa, viejo)
    os.replace(nuevo, programa)
    shutil.rmtree(viejo, ignore_errors=True)
    final.unlink(missing_ok=True)
    datos = _leer_json(c / "estado.json")
    datos.pop("modelo", None)
    datos.update(version=VERSION, grafica=pl["donde"] == "grafica")     # (con o sin las librerías de la gráfica)
    _escribir_json(c / "estado.json", datos)


# ------------------------------------------------------------------------------------------ paso 2: el modelo

def _abrir_local(ruta, cuerpo=None, plazo=5.0):
    """Petición al Ollama propio. Sin proxy: un proxy del centro no debe ver (ni romper) lo que va a 127.0.0.1."""
    datos = json.dumps(cuerpo).encode("utf-8") if cuerpo is not None else None
    req = urllib.request.Request(direccion() + ruta, data=datos, headers={"Content-Type": "application/json"})
    abridor = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return abridor.open(req, timeout=plazo)


def _pedir(ruta, cuerpo=None, plazo=5.0):
    with _abrir_local(ruta, cuerpo, plazo) as r:
        return json.loads(r.read().decode("utf-8") or "{}")


def _contesta(plazo=1.5):
    try:
        return "version" in _pedir("/api/version", plazo=plazo)
    except (OSError, ValueError, http.client.HTTPException):
        return False


def _tiene_modelo():
    try:
        modelos = _pedir("/api/tags", plazo=10).get("models") or []
    except (OSError, ValueError, http.client.HTTPException):
        return False
    return any(MODELO in (m.get("name"), m.get("model")) for m in modelos)


def _cargado():
    try:
        modelos = _pedir("/api/ps", plazo=5).get("models") or []
    except (OSError, ValueError, http.client.HTTPException):
        return False
    return any(MODELO in (m.get("name"), m.get("model")) for m in modelos)


def _sumar_capas(capas, dato):
    """El progreso del modelo: suma de lo bajado entre suma de lo que hay que bajar, capa por capa (por `digest`)."""
    d, total = dato.get("digest"), dato.get("total")
    if d and total:
        hecho = dato.get("completed")
        hecho = capas.get(d, (0, 0))[0] if hecho is None else int(hecho)
        capas[d] = (min(max(hecho, 0), int(total)), int(total))
    return sum(h for h, _ in capas.values()), sum(t for _, t in capas.values())


def _leer_pull(capas, corta):
    """Lee el NDJSON de /api/pull. True si llega «success»; False si la conexión se acaba antes (corte)."""
    with _abrir_local("/api/pull", {"model": MODELO, "stream": True}, _PLAZO_PULL) as r:
        for linea in r:
            if corta():
                return False
            linea = linea.strip()
            if not linea:
                continue
            try:
                dato = json.loads(linea)
            except ValueError:
                continue
            if dato.get("error"):
                if "space" in str(dato["error"]).lower():
                    raise ErrorIA(TXT_LLENO)
                raise _Corte(str(dato["error"]))
            hecho, total = _sumar_capas(capas, dato)
            if total:
                _poner("bajando_modelo", paso=2, hecho_mb=_mb(hecho), total_mb=_mb(total),
                       texto=_texto_progreso("el modelo", 2, _mb(hecho), _mb(total)))
            if dato.get("status") == "success":
                return True
    return False


def _bajar_modelo(base, corta):
    """POST /api/pull leyendo el progreso. Si ya está bajado, ni se pide (así funciona también sin internet)."""
    _poner("bajando_modelo", paso=2, hecho_mb=0, total_mb=MODELO_MB, texto="Bajando el modelo (2 de 2)…")
    if _tiene_modelo():
        _poner("bajando_modelo", paso=2, hecho_mb=MODELO_MB, total_mb=MODELO_MB,
               texto=_texto_progreso("el modelo", 2, MODELO_MB, MODELO_MB))
        return
    fallos = 0
    while True:
        capas = {}
        try:
            if _en_hilo(lambda: _leer_pull(capas, corta), corta, None, "ia-local-pull"):
                return
            _mirar(corta)
            raise _Corte("se acabó sin terminar")
        except (OSError, http.client.HTTPException, _Corte, ValueError) as e:
            fallos += 1
            if fallos > len(_ESPERA_RED):
                raise ErrorIA(TXT_CORTE) from e
        espera = _ESPERA_RED[fallos - 1]
        _poner("bajando_modelo", texto=f"Se ha cortado la descarga: vuelvo a probar en {espera:g} s…")
        _dormir(espera, corta)
        with _tomar(_arranque, corta, None):
            _arrancar(corta, None, _donde_ahora())       # (si el proceso se cayó, vuelve a arrancar)


def _en_hilo(funcion, corta, fin, nombre):
    """Hace algo que puede tardar (una petición larga) en otro hilo y espera mirando «cancelar» y el plazo cada 0,2 s:
    así «Parar» corta en menos de 1,5 s aunque el modelo tarde un minuto en cargar."""
    caja = {}

    def correr():
        try:
            caja["ok"] = funcion()
        except BaseException as e:      # (se relanza en el hilo que espera)
            caja["mal"] = e

    t = threading.Thread(target=correr, daemon=True, name=nombre)
    t.start()
    while t.is_alive():
        t.join(0.2)
        if t.is_alive():
            _mirar(corta)
            if fin is not None and time.monotonic() > fin:
                raise NoArranca(TXT_TARDA)
    if "mal" in caja:
        raise caja["mal"]
    return caja.get("ok")


# ------------------------------------------------------------------------------------------ §3: no sobrecargar

def _guardia():
    """Antes de cargar: en gráfica hacen falta 2.400 MB libres en ella (si no, esta carga va al procesador); en
    procesador, 5.200 MB de memoria disponible. Nunca se carga «a ver si cabe»."""
    eq = equipo()
    pl = plan(eq)
    if pl["donde"] == "grafica" and int((eq.get("grafica") or {}).get("libre_mb") or 0) >= 2400:
        return "grafica"
    if int(eq.get("libre_mb") or 0) >= 5200:
        return "procesador"
    raise SinMemoria(TXT_SIN_MEMORIA.format(n=_gb(int(eq.get("libre_mb") or 0))))


def _cargar(base, donde, corta, fin, consulta=False):
    """Carga el modelo con las opciones de donde va. Con `consulta`, una pregunta mínima (la puesta a punto)."""
    op = _opciones_para(donde, _equipo(rapido=True))
    if consulta:
        ruta, cuerpo = "/api/chat", {"model": MODELO, "messages": [{"role": "user", "content": "Di solo: listo"}],
                                     "stream": False, "think": False, "keep_alive": _mantener(donde),
                                     "options": {**op, "num_predict": 2}}
    else:
        ruta, cuerpo = "/api/generate", {"model": MODELO, "stream": False, "keep_alive": _mantener(donde), "options": op}
    plazo = max(1.0, (fin - time.monotonic()) if fin is not None else _PLAZO_PUESTA)
    try:
        respuesta = _en_hilo(lambda: _pedir(ruta, cuerpo, plazo), corta, fin, "ia-local-carga")
    except urllib.error.HTTPError as e:
        try:
            error = json.loads(e.read().decode("utf-8") or "{}").get("error", "")
        except (OSError, ValueError):
            error = ""
        raise _error_carga(e.code, error) from e
    except (OSError, http.client.HTTPException, ValueError) as e:
        raise NoArranca(TXT_NO_CARGA) from e
    if isinstance(respuesta, dict) and respuesta.get("error"):
        raise _error_carga(500, respuesta["error"])
    return respuesta


def _error_carga(codigo, error):
    texto = str(error).lower()
    if codigo == 404 or "not found" in texto:
        return NoInstalada(TXT_SIN_MODELO)
    if "memory" in texto:
        return SinMemoria(TXT_SIN_MEMORIA.format(n=_gb(_a_salvo(_leer_meminfo, (0, 0))[1])))
    return NoArranca(TXT_NO_CARGA)


def asegurar(cancelar=None, plazo=300):
    """Devuelve la dirección base con el proceso en marcha y el modelo CARGADO. Dos hilos a la vez no arrancan dos
    procesos (cerrojo y doble comprobación). Mira el hueco ANTES de arrancar nada. Lanza NoInstalada, SinMemoria,
    NoArranca o Cancelado (si `cancelar()` da True: corta en menos de 1,5 s)."""
    corta = cancelar or (lambda: False)
    fin = time.monotonic() + plazo
    with _cerrojo:
        quitando = _quitando
    if quitando or not instalada():
        raise NoInstalada(TXT_NO_INSTALADA)
    with _tomar(_arranque, corta, fin):
        _mirar(corta)
        if _vivo() and _contesta() and _cargado():
            return direccion()
        donde = _en_hilo(_guardia, corta, fin, "ia-local-guardia")
        base = _arrancar(corta, fin, donde)
        if not _cargado():
            _cargar(base, donde, corta, fin)
        _poner_donde(donde)
        return base


# ------------------------------------------------------------------------------------------ §2: arrancar y parar

def _vivo():
    with _cerrojo:
        p = _proc
    return bool(p is not None and p.poll() is None)


def _proc_caido():
    """¿Hubo un proceso nuestro que ya no corre? (su grupo aún puede tener hijos vivos)"""
    with _cerrojo:
        p = _proc
    return p is not None and p.poll() is not None


def _libre(numero):
    """¿Se puede escuchar en 127.0.0.1:numero? (con SO_REUSEADDR, como hará el programa)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", numero))
        return True
    except OSError:
        return False
    finally:
        s.close()


def _entorno(numero, donde):
    """El entorno del hijo: el del servidor (sin OLLAMA_* que el alumno tuviera puestos) más lo nuestro."""
    c = carpeta()
    env = {k: v for k, v in os.environ.items() if not k.startswith("OLLAMA_")}
    env.update(OLLAMA_HOST=f"127.0.0.1:{numero}", OLLAMA_MODELS=str(c / "modelos"), HOME=str(c / "casa"),
               OLLAMA_NO_CLOUD="1", OLLAMA_KEEP_ALIVE=_mantener(donde), OLLAMA_MAX_LOADED_MODELS="1",
               OLLAMA_NUM_PARALLEL="1", OLLAMA_MAX_QUEUE="8", OLLAMA_LOAD_TIMEOUT="10m")
    for clave in ("NO_PROXY", "no_proxy"):
        previo = env.get(clave, "")
        env[clave] = (previo + "," if previo else "") + "127.0.0.1,localhost"
    if donde != "grafica":
        env.update(CUDA_VISIBLE_DEVICES="-1", OLLAMA_VULKAN="0")
    return env


def _al_nacer():
    """Lo que hace el hijo antes de ser Ollama: morir si muere la app (PR_SET_PDEATHSIG) y prioridad baja (nice 10).
    prctl se busca AQUÍ, en el padre: en el hijo recién creado no se debe cargar nada."""
    try:
        prctl = ctypes.CDLL(None, use_errno=True).prctl
    except (OSError, AttributeError):
        prctl = None
    padre = os.getpid()

    def hijo():
        if prctl is not None:
            try:
                prctl(1, int(signal.SIGTERM), 0, 0, 0)       # PR_SET_PDEATHSIG
                if os.getppid() != padre:                     # la app murió justo antes: no quedarse huérfano
                    os.kill(os.getpid(), signal.SIGTERM)
            except Exception:
                pass
        try:
            os.nice(10)
        except OSError:
            pass
    return hijo


def _lanzador():
    while True:
        tarea, caja, hecho = _lanzador_cola.get()
        try:
            caja["ok"] = tarea()
        except BaseException as e:
            caja["mal"] = e
        hecho.set()


def _en_lanzador(tarea):
    """Crea el hijo desde un hilo que vive tanto como la app. Por qué: PR_SET_PDEATHSIG avisa al hijo cuando muere el
    HILO que lo creó, no el proceso; si lo crease un hilo de una petición, el hijo moriría al acabar la petición."""
    global _lanzador_cola
    with _cerrojo:
        if _lanzador_cola is None:
            _lanzador_cola = queue.Queue()
            threading.Thread(target=_lanzador, daemon=True, name="ia-local-lanzador").start()
        cola = _lanzador_cola
    caja, hecho = {}, threading.Event()
    cola.put((tarea, caja, hecho))
    hecho.wait()
    if "mal" in caja:
        raise caja["mal"]
    return caja["ok"]


def _lanzar(numero, donde):
    global _atexit_puesto
    c = carpeta()
    for sitio in ("casa", "modelos"):
        (c / sitio).mkdir(parents=True, exist_ok=True)
    env, al_nacer = _entorno(numero, donde), _al_nacer()
    with open(c / "ollama.log", "wb") as log:      # de cero en cada arranque: si no, crece sin parar
        proc = _en_lanzador(lambda: subprocess.Popen(
            [str(_binario()), "serve"], env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log, cwd=str(c / "casa"),
            start_new_session=True, preexec_fn=al_nacer))
    with _cerrojo:
        if not _atexit_puesto:
            atexit.register(parar)
            _atexit_puesto = True
    return proc


def _cola_log():
    try:
        with open(carpeta() / "ollama.log", "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 4000))
            return f.read().decode("utf-8", "replace").lower()
    except OSError:
        return ""


def _arrancar(corta, fin, donde):
    """Pone el proceso en marcha si no lo está y espera a que conteste. Quien llama tiene `_arranque`.
    Si el puerto está ocupado por otro programa, prueba los 5 siguientes y recuerda el elegido."""
    global _proc, _puerto, _donde_proc
    if _vivo():
        if _contesta() and (donde != "grafica" or _donde_proc == "grafica"):
            return direccion()
        parar()                     # colgado, o nacido sin ver la gráfica cuando ahora se va a cargar en ella
    elif _proc_caido():
        parar()                     # se cayó: lo que dejara vivo en su grupo (el que carga el modelo) se acaba con él
    if not _binario().is_file():
        raise NoInstalada(TXT_NO_INSTALADA)
    base = _puerto_base()
    candidatos = [base + i for i in range(_PUERTOS_EXTRA + 1)]
    if _puerto and _puerto not in candidatos:
        candidatos.insert(0, _puerto)
    for numero in candidatos:
        _mirar(corta)
        if numero == PUERTO_SISTEMA or not _libre(numero):
            continue
        proc = _lanzar(numero, donde)
        with _cerrojo:
            _proc, _puerto, _donde_proc = proc, numero, donde
        _escribir_pid(proc.pid)
        if _esperar_listo(proc, corta, fin):
            return direccion()
        parar()                     # se fue porque otro programa le ganó el puerto: el siguiente
    raise NoArranca(TXT_SIN_HUECO)


def _escribir_pid(pid):
    try:
        (carpeta() / "ollama.pid").write_text(str(pid), encoding="ascii")
    except OSError:
        pass


def _esperar_listo(proc, corta, fin):
    """True cuando /api/version contesta; False si el proceso se fue porque el puerto estaba ocupado."""
    limite = time.monotonic() + _ESPERA_LISTO
    if fin is not None:
        limite = min(limite, fin)
    while True:
        if corta and corta():
            parar()
            raise Cancelado()
        if proc.poll() is not None:
            if "address already in use" in _cola_log():
                return False
            parar()
            raise NoArranca(TXT_NO_ARRANCA)
        if _contesta(1.0) and proc.poll() is None:
            return True
        if time.monotonic() > limite:
            parar()
            raise NoArranca(TXT_TARDA)
        try:
            _dormir(0.5, corta)         # (mirando «cancelar» cada 0,2 s)
        except Cancelado:
            parar()
            raise


def _matar_grupo(pgid, sig):
    try:
        os.killpg(pgid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def parar():
    """SIGTERM al grupo del hijo, espera, SIGKILL al grupo; borra el pid. Idempotente.
    (Linux no reutiliza un número mientras sea el de un grupo vivo: matar el grupo tras morir el jefe es seguro.)"""
    global _proc, _donde, _donde_proc
    with _cerrojo:
        p, _proc, _donde, _donde_proc = _proc, None, None, None
    if p is not None:
        grupo = p.pid               # start_new_session: el hijo es jefe de su grupo
        if p.poll() is None or _grupo_vivo(grupo):
            _matar_grupo(grupo, signal.SIGTERM)
            _esperar_fin(p, grupo, _ESPERA_PARAR)
        if p.poll() is None or _grupo_vivo(grupo):
            _matar_grupo(grupo, signal.SIGKILL)   # lo que quede del grupo (el jefe colgado o algún hijo suyo)
            _esperar_fin(p, grupo, 3)
    limpiar_huerfanos()


def _esperar_fin(p, grupo, segundos):
    """Espera a que se vaya el jefe y, tras él, el resto de su grupo (Ollama para sus propios hijos al recibir SIGTERM)."""
    fin = time.monotonic() + segundos
    try:
        p.wait(segundos)
    except subprocess.TimeoutExpired:
        return
    while _grupo_vivo(grupo) and time.monotonic() < fin:
        time.sleep(0.1)


def _grupo_vivo(pgid):
    """¿Queda algún proceso (no zombi) en ese grupo? Se mira /proc antes de mandar señales a un grupo cuyo jefe ya se
    fue: así nunca se manda nada a un número que el sistema hubiera dado a otro."""
    try:
        nombres = os.listdir("/proc")
    except OSError:
        return False
    for nombre in nombres:
        if not nombre.isdigit():
            continue
        try:
            with open(f"/proc/{nombre}/stat", encoding="ascii", errors="replace") as f:
                campos = f.read().rsplit(")", 1)[1].split()
        except (OSError, IndexError):
            continue
        if len(campos) > 2 and campos[2] == str(pgid) and campos[0] not in ("Z", "X"):
            return True
    return False


def _exe_de(pid):
    try:
        exe = os.readlink(f"/proc/{pid}/exe")
    except OSError:
        return None
    return exe[:-len(" (deleted)")] if exe.endswith(" (deleted)") else exe


def _sigue_vivo(pid):
    """¿Existe y no es un zombi? (un zombi ya no hace nada: solo espera a que lo recojan)."""
    try:
        with open(f"/proc/{pid}/stat", encoding="ascii", errors="replace") as f:
            estado_proc = f.read().rsplit(")", 1)[1].split()[0]
        return estado_proc not in ("Z", "X")
    except (OSError, IndexError):
        return False


def _es_nuestro(pid):
    exe = _exe_de(pid)
    if not exe:
        return False
    try:
        return os.path.realpath(exe) == os.path.realpath(_binario())
    except OSError:
        return False


def limpiar_huerfanos():
    """Si ollama.pid apunta a un proceso vivo cuyo /proc/<pid>/exe es NUESTRO programa/bin/ollama (una app que se
    cerró mal), lo para; si no, solo borra el archivo. Nunca se mata por nombre. Devuelve True si paró algo."""
    archivo = carpeta() / "ollama.pid"
    try:
        pid = int(archivo.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        try:
            archivo.unlink(missing_ok=True)
        except OSError:
            pass
        return False
    with _cerrojo:
        mio = _proc is not None and _proc.pid == pid and _proc.poll() is None
    if mio:
        return False                # es el que está en marcha ahora, no un huérfano
    parado = False
    if pid > 1 and _sigue_vivo(pid) and _es_nuestro(pid):
        try:
            grupo = os.getpgid(pid)
        except OSError:
            grupo = None
        mandar = (lambda s: _matar_grupo(grupo, s)) if grupo == pid else (lambda s: _matar(pid, s))
        mandar(signal.SIGTERM)
        fin = time.monotonic() + _ESPERA_PARAR
        while _sigue_vivo(pid) and time.monotonic() < fin:
            time.sleep(0.1)
        if _sigue_vivo(pid) and _es_nuestro(pid):
            mandar(signal.SIGKILL)
        elif grupo == pid and _grupo_vivo(grupo):
            _matar_grupo(grupo, signal.SIGKILL)     # el jefe se fue pero dejó hijos suyos (los que cargan el modelo)
        parado = True
    archivo.unlink(missing_ok=True)
    return parado


def _matar(pid, sig):
    try:
        os.kill(pid, sig)
    except (ProcessLookupError, PermissionError):
        pass
