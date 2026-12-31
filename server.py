#!/usr/bin/env python3
"""Scripts ASIX: el servidor local de la app. Sirve la página (pestañas «Asistente» y «Código») y sus direcciones /api/.

La pestaña Código ejecuta el código de práctica (una lista de pasos) dentro de las máquinas de VirtualBox: escribe, hace
clic, espera, captura la pantalla y monta el documento. La pestaña Asistente habla con el agente (agente.py), que usa el
mismo puesto de ejecución (`RUN`, una práctica a la vez) a través de `Puesto`. Este archivo solo traduce JSON a llamadas.
"""
import base64
import binascii
import errno
import inspect
import json
import os
import re
import secrets
import select
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import agente
import ai
import conversaciones
import desatasco
import engine
import eyes
import ia_local
import motores
import peligro
import report
import vbox
import ventana      # (solo biblioteca estándar: importarlo no abre nada; para la huella del código, APP-7)
import vm as vmlib
from conversaciones import CANAL, Ocupado
# el lenguaje de pasos vive en dsl.py (sin dependencias, para copiarlo a la skill); aquí se ofrece con los mismos nombres
from dsl import (ARITY, AUTO_VARS, COND_CODE, COND_NAME, COND_RE, DINS_OK, FUNCS, HEADERS, MARK, MOUSE, NAMES, NO_COND,  # noqa: F401
                 OPTIONAL, RESERVED, SHELL, SPEC, STUDENT_VARS, SYSTEMS, TEXTCLICK, build_doc, check_body, clean, import_script,
                 quote, scan_line)

APP = Path(__file__).resolve().parent
PORT = int(os.environ.get("SCRIPTS_ASIX_PORT", "8765"))
DATA = Path(os.environ.get("SCRIPTS_ASIX_DATA", Path.home() / ".local/share/scripts-asix"))
OUT = Path(os.environ.get("SCRIPTS_ASIX_OUT", Path.home() / "practiques"))
DOCS = DATA / "practiques"
TOKEN = secrets.token_urlsafe(24)

# los archivos de la página que se sirven (lista cerrada: lo que no está aquí no sale, aunque exista en web/)
STATIC = {"/app.js": "text/javascript; charset=utf-8", "/app.css": "text/css; charset=utf-8",
          "/asistente.js": "text/javascript; charset=utf-8", "/md.js": "text/javascript; charset=utf-8",
          "/asistente.css": "text/css; charset=utf-8", "/icono.svg": "image/svg+xml",
          "/personajes.js": "text/javascript; charset=utf-8", "/personajes.css": "text/css; charset=utf-8"}
# las únicas webs de fuera que la app abre: donde se saca la clave gratuita de cada motor
SITIOS = {"gemini": "https://aistudio.google.com/apikey", "nvidia": "https://build.nvidia.com",
          "buscador": "https://dashboard.exa.ai/mcp-key"}
MAX_CUERPO = 1024 * 1024               # lo que puede traer una petición del Asistente…
MAX_CUERPO_ADJUNTO = 21 * 1024 * 1024  # …salvo un adjunto (15 MB en base64 ocupan unos 20)
MAX_MENSAJE = 20_000
EVENTOS_SEG = 25                        # una petición de eventos dura como mucho esto; la página vuelve a pedir
OCUPADO_TXT = "Ya estoy con otra tarea. Espera a que acabe o pulsa «Parar»."
OCUPADO_OTRA_TXT = "Ya estoy con otra tarea en otra conversación. Espera a que acabe o ábrela y pulsa «Parar»."      # (PAG-5)
HUELLA = ventana.huella()      # la del código de ESTE servidor, al arrancar: la ventana la compara con la de los archivos (APP-7)
NO_VALE = "petición no válida"
# el Asistente en el ordenador de la persona (CONTRATO-PC2 §3.4, §4): la tarjeta PC se contesta con su id y una de estas
# respuestas (nunca con «si»: así un clic perdido no aprueba otra tarjeta); cada fila del panel se deshace por su id
RESPUESTAS_PC = ("vez", "siempre", "no")
RE_TARJETA_PC = re.compile(r"c-[0-9a-f]{12}")
RE_DIARIO_PC = re.compile(r"[dg][0-9]{1,9}")
CAMPOS_DIARIO_PC = ("id", "op", "texto", "cuando", "deshecho", "se_puede", "motivo")   # (I.2) motivo: por qué aún no
NO_VALE_TARJETA = "Esa tarjeta ya no vale."
NO_HAY_DIARIO = "No hay nada que deshacer en esta conversación."
# (vista) los permisos «Siempre» de ver fotos de ventanas: se ven y se quitan en Ajustes (también con el interruptor apagado)
NO_SE_QUITA_AQUI = "Eso no se quita aquí."
MOTORES_FOTO = ("gemini", "nvidia")
CAMPOS_FOTO = ("clave", "vista", "motor", "nombre_motor", "desde")

# ---------------------------------------------------------------- lo que sabe la ventana del lenguaje

# nombre corto de cada paso para los botones y las filas del editor (el resto de cada paso sale de dsl.SPEC)
TITLES = {
    "titol": "Título", "text": "Texto", "context": "Nota para la IA", "vm": "Cambiar de máquina", "terminal": "Terminal abierta",
    "xarxa_nat": "Crear red NAT", "connecta_xarxa": "Conectar a una red NAT", "connecta_pont": "Conectar en puente",
    "sessio": "Iniciar sesión (prueba)", "sessio_alumne": "Volver a mi sesión (prueba)", "executa": "Comanda",
    "executa_tot": "Comanda con páginas", "repeteix_fins": "Repetir hasta que salga", "executa_error": "Comanda que debe fallar",
    "neteja": "Limpieza", "fitxer": "Escribir un archivo", "linia": "Línea del archivo", "fi_fitxer": "Fin del archivo",
    "escriu": "Respuesta", "tecleja": "Escribir sin Enter", "tecla": "Tecla", "llegeix": "Leer un dato", "obre": "Abrir programa",
    "obre_admin": "Abrir como administrador", "clic_text": "Clic en texto", "doble_clic_text": "Doble clic en texto",
    "clic_dret_text": "Clic derecho en texto", "clic_prop": "Clic junto a un texto", "omple": "Rellenar campo",
    "marca": "Marcar casilla", "desmarca": "Desmarcar casilla", "tria": "Elegir en un desplegable",
    "marca_cella": "Marcar casilla de rejilla", "desmarca_cella": "Desmarcar casilla de rejilla", "roda": "Rueda del ratón",
    "roda_fins": "Rueda hasta ver un texto", "clic_icona": "Clic en icono", "doble_clic_icona": "Doble clic en icono",
    "clic_dret_icona": "Clic derecho en icono", "clic": "Clic en un punto", "doble_clic": "Doble clic", "clic_dret": "Clic derecho",
    "mou": "Mover el ratón", "espera_text": "Esperar un texto", "espera_no_text": "Esperar a que se vaya un texto",
    "espera_calma": "Esperar a que se calme", "ha_de_sortir": "Debe salir…", "ressalta": "Recuadrar texto",
    "captura_vm": "Captura de la VM", "captura": "Captura manual", "pc": "Ventana de este PC", "pc_obre": "Abrir aparato",
    "pc_ip": "Poner IP a un PC", "manual": "Acción manual", "pregunta": "Pregunta", "ip_de": "IP de una máquina", "espera": "Esperar",
}
GROUPS = [("document", "Documento"), ("maquines", "Máquinas y redes"), ("ordres", "Órdenes y teclado"),
          ("finestres", "Ventanas y ratón"), ("comprovacions", "Comprobaciones y capturas"), ("pc", "Packet Tracer"), ("altres", "Otros")]


def spec_payload():
    """Lo que el editor necesita para pintar sus pasos, sacado de la tabla del lenguaje: nada de esto está copiado en app.js."""
    return {"spec": {fn: {**s, "nombre": TITLES.get(fn, fn)} for fn, s in SPEC.items()},
            "grupos": [{"id": g, "titulo": t} for g, t in GROUPS],
            "condiciones": {k: {"codigo": COND_CODE[k], "nombre": COND_NAME[k]} for k in COND_CODE},
            "sin_condicion": list(NO_COND), "dins": list(DINS_OK), "orden": list(SHELL), "raton": list(MOUSE), "ocultos": ["final"],
            "cabecera": [h.lower() for h in HEADERS],
            "vars_alumne": ["ALUMNE", "COGNOM", "INICIALS", "USUARI"],
            "vars_app": [v for v in ("NOM", "USUARI_VM", "HOST_VM") if v in AUTO_VARS]}


# ---------------------------------------------------------------- prácticas guardadas

LOCK = threading.Lock()
LAST_PING = time.time()
# N1 · con la ventana cerrada, lo que espera al alumno (una pregunta, un paso que le toca, «Empezar», el permiso) no acabaría
# nunca: el vigilante lo para a los ESPERA_ALUMNO s y luego la aplicación se cierra. El README dice «Si no vuelves en 15
# minutos» y la ventana lo lee de /api/ocupado («espera_alumno»): si se cambia, cambia lo que se le promete al alumno.
ESPERA_ALUMNO = 900
# ¿La ventana está cerrada? Con el adiós (/api/adios: lo mandan la ventana al cerrarse Chrome y la página al cerrarse la
# pestaña) y ninguna petición después, sí, enseguida. Sin adiós, solo tras VENTANA_MUDA s sin ninguna petición: la página
# pide algo cada 20 s, pero minimizada o en segundo plano el navegador la frena (una vez por minuto) o la congela, y eso no
# es estar cerrada.
ADIOS = False            # la última petición de la página fue el adiós
VENTANA_MUDA = 1800
ESPERA_PARADA = 4.0      # al apagar, lo que se espera a que lo parado acabe de pararse (la ventana espera 5 s antes de cortarlo)
ESPERA_IA_LOCAL = 5.0    # al salir, lo que se espera como mucho a que la IA integrada se pare (si no acaba, el sistema la para al morir el servidor)
OCUPADO_QUITAR_TXT = "Ahora mismo el Asistente está trabajando. Espera a que termine para quitarla."
SIN_CLAVE_LOCAL_TXT = "La IA integrada no lleva clave."
NO_EMPIEZA_TXT = "No se ha podido empezar la instalación de la IA integrada. Prueba otra vez en un momento."


def doc_path(did):
    if not re.fullmatch(r"[a-f0-9]{12}", did or ""):
        raise ValueError("práctica no válida")
    return DOCS / f"{did}.json"


def load_doc(did):
    return json.loads(doc_path(did).read_text(encoding="utf-8"))


def list_docs():
    items = []
    for p in DOCS.glob("*.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            items.append({k: d.get(k) for k in ("id", "practica", "titol", "updated")})
        except Exception:
            pass
    return sorted(items, key=lambda d: -(d.get("updated") or 0))


def load_settings():
    try:
        return json.loads((DATA / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        # quien todavía no ha elegido nada y ya tiene una IA puesta con su clave: que la IA resuelva y revise, sin preguntar.
        # (la de este ordenador no cuenta: viene activada de serie aunque no esté instalada)
        return {"onfail": "ia", "verify": True} if ai.hay_clave() else {}


def run_settings(conf=None):
    """Los ajustes de la práctica que lee el motor (`Run(settings=…)`). Lo que falta vale lo de siempre: aceptar sola el aviso
    de administrador, mantener despiertas las máquinas y el documento propio de la app."""
    conf = load_settings() if conf is None else conf
    return {"uac_auto": bool(conf.get("uac_auto", True)), "latido": bool(conf.get("latido", True)),
            "plantilla": str(conf.get("plantilla") or "").strip()}


def template_state(path):
    """None si no hay plantilla; si la hay, si se puede abrir (si no, el documento sale con el formato propio de la app)."""
    return report.template_ok(path) if path else None


def ia_today():
    """Lo gastado hoy de la IA, como lo cuenta el motor durante la práctica: {"hoy", "tope"}."""
    try:
        u = ai.usage()
        return {"hoy": u.get("total", 0), "tope": u.get("limite")}
    except Exception:  # noqa: BLE001  (la ventana funciona igual sin este dato)
        return None


def save_doc(d):
    with LOCK:
        doc = {"id": d.get("id") or uuid.uuid4().hex[:12], "practica": clean(d.get("practica"))[:60],
               "titol": clean(d.get("titol"))[:200], "steps": [], "updated": time.time()}
        for key in HEADERS[2:]:      # módulo, RA, profesor y curso: opcionales
            doc[key.lower()] = clean(d.get(key.lower()))[:200]
        for st in (d.get("steps") or [])[:2000]:
            fn = st.get("fn")
            if fn in ARITY:
                new = {"fn": fn, "a": [str(x)[:4000] for x in (list(st.get("a") or []) + [""] * 4)[:ARITY[fn]]]}
                if st.get("c") in COND_CODE:
                    new["c"] = st["c"]
                    if st["c"] != "falla":
                        new["ct"] = str(st.get("ct") or "")[:300]
                if st.get("w"):
                    new["w"] = str(st["w"])[:300]
                doc["steps"].append(new)
        errors, warnings, code, stats = build_doc(doc)
        path = doc_path(doc["id"])
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)
    return {"id": doc["id"], "errors": errors, "warnings": warnings, "code": code, "stats": stats}


RUN = None   # la ejecución en marcha (solo una a la vez)
_CARD = {"obj": None, "n": 0}      # la última tarjeta (pregunta) vista y su número
_CARD_LOCK = threading.Lock()


def card_id(prompt):
    """Número de la tarjeta que tiene puesta la práctica: cambia con cada pregunta nueva, aunque diga lo mismo que la
    anterior. La ventana lo devuelve con la respuesta y así el segundo clic de un doble clic no contesta la siguiente."""
    if prompt is None:
        return None
    with _CARD_LOCK:
        if prompt is not _CARD["obj"]:      # (se guarda la tarjeta misma: su número no se confunde con el de otra)
            _CARD["obj"], _CARD["n"] = prompt, _CARD["n"] + 1
        return _CARD["n"]


def pick_file():
    """Abre el selector de archivos de Word del escritorio y devuelve {"path"} ("" si se cancela o no hay selector)."""
    cmd = ["zenity", "--file-selection", "--title=Plantilla de Word (.docx)", "--file-filter=Word | *.docx"]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired):
        return {"path": "", "why": "No puedo abrir el selector de archivos: escribe la ruta a mano."}
    return {"path": p.stdout.strip() if p.returncode == 0 else ""}


SHOT_SECS = 15      # lo más que se espera a VirtualBox para la captura de antes de ejecutar


def idle_screen():
    """Pantalla de la primera VM encendida, para verla antes de ejecutar. Pasa por la puerta de `vbox.py`
    (`vbox.captura`, que va por la única que llama a VBoxManage): con tope de tiempo, sin las variables de Qt de la app y,
    bajo las pruebas, sin llegar nunca al VirtualBox de verdad."""
    names = vmlib.running_vms()
    if not names:
        return None
    tmp = DATA / "pantalla.png"
    ok = vbox.captura(names[0], tmp, timeout=SHOT_SECS)
    return tmp.read_bytes() if ok and tmp.exists() else None


# ---------------------------------------------------------------- el puesto de ejecución, compartido con el Asistente

class Puesto:
    """La única plaza para ejecutar una práctica (`RUN`), tal como la ve el agente. El agente no importa este archivo (lanzado
    es `__main__` y tendría otro `RUN`): recibe este objeto en `agente.iniciar(PUESTO)`."""

    @property
    def conf(self):
        s = load_settings()
        return {"layout": s.get("layout", "es"), "settings": run_settings(s), "out": OUT}

    def libre(self):
        return not (RUN and RUN.status in ("running", "waiting"))

    def actual(self):
        return RUN

    suyo = None      # el último Run que lanzó el Asistente (para saber de quién es la práctica que espera: N1)

    def ocupar(self, fabrica):
        """Con el mismo cerrojo que «Ejecutar» de la pestaña Código: o se queda la plaza o lanza Ocupado, nunca dos a la vez."""
        global RUN
        with LOCK:
            if not self.libre():
                raise Ocupado("Ya hay una práctica ejecutándose.")
            RUN = self.suyo = fabrica(self.conf)
            return RUN

    def adoptar(self, doc_id):
        r = RUN
        if r is not None and r.status in ("running", "waiting") and (getattr(r, "doc", None) or {}).get("id") == doc_id:
            return r
        return None

    def guardar_doc(self, doc):
        return save_doc(doc)

    def cargar_doc(self, doc_id):
        return load_doc(doc_id)

    def errores_doc(self, doc):
        return build_doc(doc)[0]


PUESTO = Puesto()


def ocupado_ahora():
    """"tarea" si el Asistente trabaja, "práctica" si hay una práctica en marcha (de la pestaña Código), "instalación" si se
    está instalando (o quitando) la IA integrada, "" si nada. Con la instalación en marcha el vigilante no apaga la aplicación
    a mitad de la descarga y la ventana pregunta antes de cerrar. Lo que trabaja el alumno manda sobre la instalación."""
    try:
        if agente.ocupado().get("conv"):
            return "tarea"
    except Exception:  # noqa: BLE001  (sin este dato se mira solo la práctica)
        pass
    if RUN and RUN.status in ("running", "waiting"):
        return "práctica"
    try:
        return "instalación" if ia_local.instalando() else ""
    except Exception:  # noqa: BLE001  (si la IA integrada no contesta, no cuenta como ocupado)
        return ""


def ia_local_quitando():
    """¿La «instalación» en marcha es en realidad un quitar? (nunca lanza: si no se sabe, es que no)"""
    try:
        return bool(ia_local.quitando())
    except Exception:  # noqa: BLE001
        return False


def ocupados_ahora():
    """(C1) TODO lo que está en marcha a la vez, por orden: "tarea", "práctica" (solo la de la pestaña Código: la que lanzó
    el Asistente es parte de su tarea) e "instalación". `ocupado_ahora()` da solo una; la ventana necesita saber si hay
    dos, para no prometer que la aplicación se cerrará cuando aún seguirá la otra."""
    out, oc = [], _turno()
    if oc.get("conv"):
        out.append("tarea")
    if RUN and RUN.status in ("running", "waiting") and not oc.get("practica"):
        out.append("práctica")
    try:
        if ia_local.instalando():
            out.append("instalación")
    except Exception:  # noqa: BLE001
        pass
    return out


def que_manda(cosas):
    """(C1) De lo que está en marcha (`ocupados_ahora`), aquello de lo que hay que avisar al alumno: lo que le espera a él
    (una práctica de Código parada en una pregunta mientras una charla trabaja: es la práctica la que espera) y, si nada
    le espera o le esperan las dos, lo primero."""
    if "práctica" in cosas and "tarea" in cosas and RUN is not None and RUN.status == "waiting" \
            and not _turno_espera(_turno()):
        return "práctica"
    return cosas[0] if cosas else ""


def esperando_ahora():
    """¿Lo que está en marcha espera al alumno? Sin él no sigue y, con la ventana cerrada, no acabaría nunca (N1):
    - la práctica (de «Código» o la que lanzó el Asistente) parada en una pregunta, un paso que le toca a él o «Han
      fallado… ¿qué hago?» (Run.status «waiting»);
    - el turno del Asistente parado en una tarjeta que espera su clic: «Empezar» de la cuenta atrás o el permiso «¿Lo
      hago?». Se ve en los eventos de ese turno (los mismos que pinta la página) y también si el agente lo dice
      (agente.ocupado()["esperando"])."""
    r = RUN
    return (r is not None and r.status == "waiting") or _turno_espera(_turno())


def _turno():
    """agente.ocupado(), sin que un fallo del agente tumbe a quien pregunta ({} si falla: se mira solo la práctica)."""
    try:
        oc = agente.ocupado()
    except Exception:  # noqa: BLE001
        return {}
    return oc if isinstance(oc, dict) else {}


def _turno_espera(oc):
    """¿El turno del Asistente (`oc` = agente.ocupado()) está parado esperando un clic del alumno?"""
    cid = oc.get("conv")
    if not cid:
        return False
    try:
        return bool(oc.get("esperando")) or CANAL.espera_al_alumno(cid, oc.get("tarea"))
    except Exception:  # noqa: BLE001
        return False


def _hilo_de(r):
    """El hilo que corre la práctica `r`: `Run.hilo` si el motor lo da; si no, el hilo vivo que ejecuta su `_main` (el
    motor lo lanza con `threading.Thread(target=self._main)` y no lo guarda; Python guarda el destino de cada hilo mientras
    corre). None si no se encuentra."""
    hilo = getattr(r, "hilo", None)
    if isinstance(hilo, threading.Thread):
        return hilo
    main = getattr(r, "_main", None)
    if main is None:
        return None
    for t in threading.enumerate():
        if getattr(t, "_target", None) == main:
            return t
    return None


def run_vivo():
    """¿La práctica sigue viva? En marcha o esperando, o su hilo aún acabando de pararse: el motor escribe el Word a medias
    y el registro DESPUÉS de decir «stopped»."""
    r = RUN
    if r is None:
        return False
    if r.status in ("running", "waiting"):
        return True
    hilo = _hilo_de(r)
    return hilo is not None and hilo.is_alive()


_PARADA_HASTA = None      # hasta cuándo se espera, como mucho, a lo parado al cerrar (lo fija la primera espera)


def esperar_a_que_pare(tope=None):
    """Espera hasta `tope` s (ESPERA_PARADA) a que no quede nada vivo: ni práctica (con su Word a medias) ni turno del
    Asistente (con su final guardado). Así cerrar la aplicación no corta a medias lo que se acaba de parar. Las esperas de
    un mismo cierre (la de /api/apagar y la de main al salir) comparten el tope: entre todas, como mucho `tope` s desde la
    primera (la ventana termina el servidor a los ESPERA_APAGADO = 5 s)."""
    global _PARADA_HASTA
    fin = time.monotonic() + (ESPERA_PARADA if tope is None else tope)
    if _PARADA_HASTA is not None:
        fin = min(fin, _PARADA_HASTA)
    _PARADA_HASTA = fin
    while time.monotonic() < fin and (run_vivo() or ocupado_ahora()):
        time.sleep(0.1)


def abrir_externo(destino):
    """xdg-open de una web de SITIOS o de un resultado ya comprobado; aparte para que las pruebas no abran nada."""
    subprocess.Popen(["xdg-open", str(destino)], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def bajo_out(ruta):
    """La ruta real (siguiendo enlaces) si existe y está dentro de la carpeta de prácticas; si no, None. Así una ruta guardada
    en una conversación no puede servir para abrir ni leer nada de fuera de ~/practiques."""
    if not isinstance(ruta, str) or not ruta:
        return None
    try:
        p = Path(ruta).resolve(strict=True)
        p.relative_to(Path(OUT).resolve())
        return p
    except (OSError, ValueError, RuntimeError):
        return None


def _id(d, k):
    """Un id que llega de fuera: o tiene la forma buena o ni se mira el disco."""
    v = d.get(k)
    if not conversaciones.id_valido(v):
        raise ValueError(NO_VALE)
    return v


def _admite(f, nombre):
    """¿La función `f` admite el argumento `nombre` por nombre? Se mira la firma en vez de probar y capturar TypeError:
    así un TypeError de dentro de la función no se confunde con una firma de antes."""
    try:
        params = inspect.signature(f).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(p.name == nombre or p.kind is inspect.Parameter.VAR_KEYWORD for p in params)


def _reintentar(cid, desde, tarea):
    """agente.reintentar con la tarea por nombre si el agente ya la admite; si no (un agente de antes), la llamada antigua."""
    f = agente.reintentar
    if tarea is not None and _admite(f, "tarea"):
        return f(cid, desde, tarea=tarea)
    return f(cid, desde)


def _parar_por_ausencia():
    """Para el turno del Asistente porque el alumno no ha vuelto (N1). Con `ausente=True` si el agente ya lo admite: su
    final dice que se cortó porque no volvió, no «Parado por ti» (P4). Si no (un agente de antes), como «Parar»."""
    f = agente.parar
    return f(ausente=True) if _admite(f, "ausente") else f()


def _confirmar(cid, d):
    """POST /api/asistente/confirmar. Dos formas (CONTRATO-PC2 §3.4), nunca mezcladas: la de siempre {conv, si: bool}, y
    la de las tarjetas del ordenador {conv, id: "c-<12 hex>", respuesta: "vez"|"siempre"|"no"}."""
    nueva = "respuesta" in d or "id" in d
    if nueva:
        if "si" in d:
            raise ValueError(NO_VALE)
        eid, resp = d.get("id"), d.get("respuesta")
        if not isinstance(eid, str) or not RE_TARJETA_PC.fullmatch(eid) or not isinstance(resp, str) or resp not in RESPUESTAS_PC:
            raise ValueError(NO_VALE)
        if not _admite(agente.confirmar, "respuesta"):      # (un agente de antes no sabe de tarjetas del ordenador)
            raise ValueError(NO_VALE_TARJETA)
        agente.confirmar(cid, None, respuesta=resp, id=eid)
        return
    if not isinstance(d.get("si"), bool):
        raise ValueError(NO_VALE)
    agente.confirmar(cid, d["si"])


def _filas_pc(lista):
    """Las filas del panel «En tu ordenador», solo con sus campos (nada más del agente llega a la página) y con el texto
    pasado otra vez por el filtro de claves (segunda red: el agente ya lo limpia)."""
    out = []
    for x in lista if isinstance(lista, list) else []:
        if not isinstance(x, dict):
            continue
        f = {k: x[k] for k in CAMPOS_DIARIO_PC if k in x}
        for k in ("id", "op", "texto", "cuando"):
            f[k] = str(f.get(k) or "")
        f["texto"] = peligro.quitar_claves(f["texto"])
        f["deshecho"], f["se_puede"] = f.get("deshecho") is True, f.get("se_puede") is True
        # (I.2) por qué todavía no se puede deshacer («Deshaz antes: «…».»): solo en una fila sin deshacer que no se puede
        motivo = peligro.quitar_claves(str(f.pop("motivo", "") or ""))[:300]
        if motivo and not f["se_puede"] and not f["deshecho"]:
            f["motivo"] = motivo
        if x.get("vista") is True:          # (vista) «He mirado la ventana de X»: sin Deshacer
            f["vista"], f["se_puede"] = True, False
        out.append(f)
    return out


def _fotos_pc():
    """(vista) La lista de Ajustes: las ventanas que la IA puede ver siempre, solo con sus campos y sin claves."""
    import pc_base
    fotos = (pc_base.permisos("es") or {}).get("fotos") or []
    out = []
    for x in fotos if isinstance(fotos, list) else []:
        if isinstance(x, dict):
            out.append({k: peligro.quitar_claves(str(x.get(k) or "")) for k in CAMPOS_FOTO})
    return out


def _quitar_permiso_pc(d):
    """(vista) POST /api/asistente/pc/quitar_permiso: quita el «Siempre» de ver fotos de una aplicación con un motor."""
    if d.get("tipo") != "foto":
        raise ValueError(NO_SE_QUITA_AQUI)
    clave, motor = d.get("clave"), d.get("motor")
    if not isinstance(clave, str) or not clave or len(clave) > 200 or any(c in clave for c in "/\\\x00\n"):
        raise ValueError(NO_VALE)
    if motor is not None and motor not in MOTORES_FOTO:
        raise ValueError(NO_VALE)
    import pc_base
    n = pc_base.quitar_foto(clave, motor)
    return {"ok": True, "quitados": int(n or 0), "fotos": _fotos_pc()}


def _diario_pc(cid):
    f = getattr(agente, "diario_pc", None)
    if f is None:                                  # (un agente de antes: no hay panel)
        return {"ok": True, "tarea": None, "lista": []}
    r = f(cid) or {}
    tarea = r.get("tarea")
    return {"ok": True, "tarea": tarea if conversaciones.id_valido(tarea) else None, "lista": _filas_pc(r.get("lista"))}


def _deshacer_pc(cid, d):
    ident = d.get("id")
    if not isinstance(ident, str) or not RE_DIARIO_PC.fullmatch(ident):
        raise ValueError(NO_VALE)
    f = getattr(agente, "deshacer_pc", None)
    if f is None:
        raise ValueError(NO_HAY_DIARIO)
    r = f(cid, ident) or {}
    return {"ok": True, "estado": str(r.get("estado") or ""), "texto": peligro.quitar_claves(str(r.get("texto") or "")),
            "lista": _filas_pc(r.get("lista"))}


def _servicio(d):
    s = d.get("servicio")
    if s not in motores.SERVICIOS:
        raise ValueError(NO_VALE)
    return s


# ---------------------------------------------------------------- la IA integrada (instalar, cancelar, quitar)

def _estado_ia():
    """Lo que la página enseña de la IA integrada: su estado tal cual (rápido, la página lo pide cada segundo)."""
    return {"ok": True, "estado": ia_local.estado()}


def ia_instalar():
    """(código, respuesta) de «Instalar». Pulsarlo con una instalación en marcha no hace nada raro: contesta lo mismo.
    Con un PC que no vale, 409 con el motivo llano del plan (el que ya dice la tarjeta de Ajustes)."""
    if ia_local.instalar() or ia_local.instalando():
        return 200, _estado_ia()
    pl = ia_local.plan()
    if not pl.get("apto", True):
        return 409, {"error": str(pl.get("motivo") or NO_EMPIEZA_TXT)}
    est = ia_local.estado()
    if est.get("fase") == "error" and est.get("error"):
        return 409, {"error": str(est["error"])}
    if est.get("instalada") and est.get("fase") == "lista":      # acabó justo entre una cosa y otra: ya está
        return 200, {"ok": True, "estado": est}
    return 409, {"error": NO_EMPIEZA_TXT}


def ia_cancelar():
    """(código, respuesta) de «Cancelar»: para la instalación (los trozos bajados se quedan para seguir luego)."""
    ia_local.cancelar()
    return 200, _estado_ia()


def ia_quitar():
    """(código, respuesta) de «Quitar». Con una tarea del Asistente en marcha no se quita: podría estar usándola."""
    if agente.ocupado().get("conv"):
        raise Ocupado(OCUPADO_QUITAR_TXT)
    ia_local.quitar()
    return 200, _estado_ia()


def cerrar_ia_local(plazo=None):
    """Al salir: corta la instalación en curso y para el proceso de la IA integrada. Con plazo corto (la ventana espera
    solo unos segundos antes de cortar el servidor) y sin que un fallo aquí impida cerrar: si no acaba a tiempo, el proceso
    muere con el servidor (lo pide al sistema al nacer)."""
    def cierre():
        for paso in (ia_local.cancelar, ia_local.parar):
            try:
                paso()
            except Exception:  # noqa: BLE001
                traceback.print_exc()
    hilo = threading.Thread(target=cierre, daemon=True, name="cerrar-ia-local")
    hilo.start()
    hilo.join(ESPERA_IA_LOCAL if plazo is None else plazo)


def limpiar_huerfanos_ia_local():
    """Al arrancar: si una copia anterior dejó su proceso de la IA integrada vivo (se cortó de golpe), se para. En otro hilo:
    no retrasa el arranque, y un fallo ahí no lo impide."""
    def limpiar():
        try:
            ia_local.limpiar_huerfanos()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
    hilo = threading.Thread(target=limpiar, daemon=True, name="ia-local-huerfanos")
    hilo.start()
    return hilo


# ---------------------------------------------------------------- servidor web

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json; charset=utf-8"):
        if not isinstance(body, (bytes, str)):
            body = json.dumps(body, ensure_ascii=False)
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data: blob:")
        self.end_headers()
        self.wfile.write(body)

    def allowed(self, api):
        """Host bueno siempre (contra el «DNS rebinding»). En /api/, además: el testigo de esta sesión, y que la petición no
        venga de otra web (Origin ajeno o Sec-Fetch-Site same-site/cross-site). Sin Origin vale: así llama la ventana."""
        if self.headers.get("Host") not in (f"127.0.0.1:{PORT}", f"localhost:{PORT}"):
            return False
        if not api:
            return True
        token = self.headers.get("X-Token", "").encode("latin-1", "replace")      # compare_digest no admite letras raras
        if not secrets.compare_digest(token, TOKEN.encode()):
            return False
        origin = self.headers.get("Origin")
        if origin is not None and origin not in (f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"):
            return False
        sitio = self.headers.get("Sec-Fetch-Site")
        return sitio is None or sitio in ("same-origin", "none")

    def do_GET(self):
        global LAST_PING, ADIOS
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        api = u.path.startswith("/api/")
        if not self.allowed(api):
            return self.send(403, {"error": "no permitido"})
        if api:
            LAST_PING, ADIOS = time.time(), False
        if u.path.startswith("/api/asistente/") or u.path == "/api/ocupado":
            return self.asistente_get(u.path, q)
        try:
            if u.path == "/":
                html = (APP / "web/index.html").read_text(encoding="utf-8").replace("__TOKEN__", TOKEN)
                return self.send(200, html, "text/html; charset=utf-8")
            if u.path in STATIC:
                return self.send(200, (APP / "web" / u.path[1:]).read_bytes(), STATIC[u.path])
            if u.path == "/api/spec":
                return self.send(200, spec_payload())
            if u.path == "/api/ping":
                LAST_PING = time.time()
                return self.send(200, {"ok": True})
            if u.path == "/api/state":
                LAST_PING = time.time()
                return self.send(200, {"docs": list_docs(), "vms": vmlib.running_vms(), "out": str(OUT),
                                       "student": engine.load_student(), "layout": load_settings().get("layout", "es"),
                                       "onfail": load_settings().get("onfail", "ask"),
                                       "verify": bool(load_settings().get("verify")),
                                       **run_settings(), "plantilla_ok": template_state(run_settings()["plantilla"]),
                                       "ia_uso": ia_today(), "reiniciar": desatasco.permiso_reiniciar() or "preguntar",
                                       "ia": ai.status() if load_settings().get("onfail") == "ia" or load_settings().get("verify") else None,
                                       "eye": eyes.installed()})
            if u.path == "/api/run":
                LAST_PING = time.time()
                if not RUN:
                    return self.send(200, {"status": "idle"})
                st = RUN.state()
                return self.send(200, {**st, "pid": card_id(st.get("prompt"))})
            if u.path == "/api/screen":
                busy = RUN and RUN.status in ("running", "waiting")
                png = (RUN.screen if busy else None) or idle_screen()
                if not png:
                    return self.send(404, {"error": "sin pantalla"})
                return self.send(200, png, "image/png")
            if u.path == "/api/doc":
                return self.send(200, load_doc(q.get("id")))
        except (ValueError, FileNotFoundError):
            return self.send(404, {"error": "no existe"})
        self.send(404, {"error": "no existe"})

    def do_POST(self):
        global RUN, LAST_PING, ADIOS
        if not self.allowed(True):
            return self.send(403, {"error": "no permitido"})
        LAST_PING, ADIOS = time.time(), False      # (el adiós lo vuelve a poner: asistente_ruta)
        ruta = urlparse(self.path).path
        if ruta.startswith("/api/asistente/") or ruta in ("/api/apagar", "/api/adios"):
            return self.asistente_post(ruta)
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if n > 30_000_000:
                return self.send(413, {"error": "Demasiado grande."})
            d = json.loads(self.rfile.read(n) or b"{}")
            path = urlparse(self.path).path
            if path == "/api/save":
                return self.send(200, save_doc(d.get("doc") or {}))
            if path == "/api/import":
                doc, problems = import_script(str(d.get("text") or "")[:2_000_000])
                return self.send(200, {"doc": doc, "problems": problems})
            if path == "/api/folder":
                folder = Path(RUN.result).parent if RUN and RUN.result else OUT
                folder.mkdir(parents=True, exist_ok=True)
                subprocess.Popen(["xdg-open", str(folder)], start_new_session=True,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return self.send(200, {"ok": True})
            if path == "/api/iaconf":
                subprocess.Popen(["xdg-open", str(ai.ensure_conf())], start_new_session=True,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return self.send(200, {"ok": True})
            if path == "/api/iatest":      # una pregunta de prueba a cada IA activada (dos casos de ejemplo, nada del alumno)
                return self.send(200, {"ia": ai.selftest()})
            if path == "/api/settings":
                # solo cambia lo que viene: un ajuste suelto no borra los datos del alumno ni devuelve lo demás al de fábrica
                if isinstance(d.get("student"), dict):
                    engine.save_student({**engine.load_student(), **d["student"]})
                old = load_settings()

                def pick(k, valid, default):
                    ok = [v for v in (d.get(k), old.get(k)) if isinstance(v, str) and v in valid]
                    return ok[0] if ok else default
                layout = pick("layout", vmlib.LAYOUTS, "es")
                onfail = pick("onfail", ("ask", "auto", "ia"), "ask")
                verify = bool(d["verify"] if "verify" in d else old.get("verify"))
                new = run_settings({**old, **{k: d[k] for k in ("uac_auto", "latido", "plantilla") if k in d}})
                if d.get("reiniciar") in ("preguntar",) + desatasco.REINICIAR:      # (el permiso, en la memoria de la app)
                    desatasco.poner_permiso_reiniciar(d["reiniciar"])
                new["plantilla"] = os.path.expanduser(new["plantilla"])[:500]
                (DATA / "settings.json").write_text(
                    json.dumps({"layout": layout, "onfail": onfail, "verify": verify, **new}), encoding="utf-8")
                return self.send(200, {"ok": True, "plantilla_ok": template_state(new["plantilla"])})
            if path == "/api/pickfile":      # el selector de archivos del escritorio: un navegador no dice la ruta de lo que se elige
                return self.send(200, pick_file())
            if path == "/api/run/answer":
                # solo cuenta la respuesta a la tarjeta que se ve ahora (no la de un clic que llega tarde)
                if RUN and RUN.status == "waiting" and d.get("pid") is not None and d.get("pid") == card_id(RUN.prompt):
                    RUN.answer(d.get("value"))
                return self.send(200, {"ok": True})
            if path == "/api/run/stop":
                if RUN:
                    RUN.stop()
                return self.send(200, {"ok": True})
            doc = load_doc(d.get("id"))
            if path == "/api/delete":
                doc_path(doc["id"]).unlink(missing_ok=True)
                return self.send(200, {"ok": True})
            if path == "/api/run/start":
                with LOCK:
                    if RUN and RUN.status in ("running", "waiting"):
                        return self.send(409, {"error": "Ya hay una práctica ejecutándose."})
                    if build_doc(doc)[0]:
                        return self.send(400, {"error": "La práctica tiene errores. Corrígelos antes de ejecutarla."})
                    start = max(0, min(int(d.get("from") or 0), len(doc["steps"])))
                    conf = load_settings()
                    RUN = engine.Run(doc, conf.get("layout", "es"), start, OUT, conf.get("onfail", "ask"), bool(conf.get("verify")),
                                     run_settings(conf))
                return self.send(200, {"ok": True})
        except (ValueError, FileNotFoundError, KeyError, TypeError):
            return self.send(400, {"error": "petición no válida"})
        self.send(404, {"error": "no existe"})

    # ------------------------------------------------------------ el Asistente

    def asistente_get(self, path, q):
        try:
            if path == "/api/ocupado":
                # (N1) la ventana, al cerrarse Chrome, dice al alumno lo que va a pasar de verdad. «esperando» (bool): algo
                # le espera ahora; «espera_alumno» (segundos): lo que el vigilante le espera con la ventana cerrada antes
                # de pararlo; «vigila_tarea»: el vigilante también ve lo que espera el Asistente («Empezar», el permiso,
                # su práctica), no solo la práctica de «Código»: el tope vale también para una tarea que pida algo luego
                # (C1) con dos cosas a la vez, «que» es la que espera al alumno (o la primera) y «tambien», las demás
                que = ocupado_ahora()
                cosas = ocupados_ahora() if que else []
                if cosas:
                    que = que_manda(cosas)
                tambien = [c for c in cosas if c != que]
                # «quitando»: la «instalación» en marcha es un quitar (la ventana no debe decir «se está instalando»)
                quita = "instalación" in cosas and ia_local_quitando()
                return self.send(200, {"ocupado": bool(que), "que": que, "huella": HUELLA,
                                       "esperando": bool(que) and esperando_ahora(), "espera_alumno": ESPERA_ALUMNO,
                                       "vigila_tarea": True, **({"tambien": tambien} if tambien else {}),
                                       **({"quitando": True} if quita else {})})
            if path == "/api/asistente/estado":
                return self.send(200, {**motores.estado(), "ajustes": conversaciones.ajustes(), "ocupado": agente.ocupado(),
                                       "pdf": conversaciones.hay_pdf()})
            if path == "/api/asistente/ia_local":      # la página lo pide cada segundo mientras instala: nada lento aquí
                return self.send(200, ia_local.estado())
            if path == "/api/asistente/conversaciones":
                return self.send(200, conversaciones.lista())
            if path == "/api/asistente/conversacion":
                cid = _id(q, "id")
                seq = CANAL.ultimo()      # ANTES de leer el disco: lo que llegue mientras tanto vendrá otra vez por eventos
                return self.send(200, {"conv": conversaciones.cargar(cid), "seq": seq,
                                       "ocupada": agente.ocupado().get("conv") == cid, "parcial": CANAL.parcial(cid)})
            if path == "/api/asistente/eventos":
                return self.eventos(q)
            if path == "/api/asistente/adjunto":
                datos, mime = conversaciones.adjunto_bytes(_id(q, "conv"), _id(q, "id"))
                return self.send(200, datos, mime)
            if path == "/api/asistente/captura":
                res = conversaciones.resultado(_id(q, "conv"), _id(q, "tarea")) or {}
                n = q.get("n", "0")
                if n not in ("0", "1", "2", "3"):
                    raise ValueError(NO_VALE)
                capturas = res.get("capturas") or []
                p = bajo_out(capturas[int(n)]) if int(n) < len(capturas) else None
                if p is None or not p.is_file() or p.suffix.lower() != ".png":
                    raise FileNotFoundError(n)
                return self.send(200, p.read_bytes(), "image/png")
        except (ValueError, FileNotFoundError, OSError):
            return self.send(404, {"error": "no existe"})
        except Exception:  # noqa: BLE001  (un fallo del Asistente no tumba la pestaña Código)
            return self.send(500, {"error": "Algo ha fallado en el servidor."})
        return self.send(404, {"error": "no existe"})

    def asistente_post(self, path):
        tope = MAX_CUERPO_ADJUNTO if path == "/api/asistente/adjunto" else MAX_CUERPO
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0:
            self.close_connection = True
            return self.send(400, {"error": NO_VALE})
        if n > tope:
            self.close_connection = True      # el cuerpo no se lee: la conexión no puede servir para otra petición
            return self.send(413, {"error": "Demasiado grande."})
        try:
            d = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self.send(400, {"error": NO_VALE})
        if not isinstance(d, dict):
            return self.send(400, {"error": NO_VALE})
        try:
            code, body = self.asistente_ruta(path, d)
        except Ocupado as e:
            code, body = 409, {"error": str(e) or OCUPADO_TXT}
        except FileNotFoundError:
            code, body = 404, {"error": "no existe"}
        except ValueError as e:
            code, body = 400, {"error": str(e) or NO_VALE}
        except Exception:  # noqa: BLE001  (sin el detalle: podría llevar algo del alumno o una clave)
            code, body = 500, {"error": "Algo ha fallado en el servidor."}
        return self.send(code, body)

    def asistente_ruta(self, path, d):
        """(código, respuesta) de cada POST del Asistente. Solo traduce JSON a llamadas de agente, conversaciones y motores."""
        global LAST_PING, ADIOS
        ok = {"ok": True}
        if path == "/api/asistente/nueva":
            return 200, {"id": conversaciones.nueva()["id"]}
        if path == "/api/asistente/renombrar":
            cid = _id(d, "id")
            conversaciones.renombrar(cid, str(d.get("titulo") or ""))
            return 200, ok
        if path == "/api/asistente/borrar":
            cid = _id(d, "id")
            if agente.ocupado().get("conv") == cid:
                raise Ocupado(OCUPADO_TXT)
            conversaciones.borrar(cid)
            return 200, ok
        if path == "/api/asistente/enviar":
            cid = _id(d, "conv")
            texto, modo, adjuntos = d.get("texto", ""), d.get("modo"), d.get("adjuntos", [])
            if not isinstance(texto, str) or modo not in ("preguntar", "hacer", "olvidar") or not isinstance(adjuntos, list):
                raise ValueError(NO_VALE)
            if len(texto) > MAX_MENSAJE:
                return 413, {"error": "Mensaje demasiado largo: adjúntalo como archivo."}
            if len(adjuntos) > 20 or not all(conversaciones.id_valido(a) for a in adjuntos):
                raise ValueError(NO_VALE)
            if not conversaciones.existe(cid):
                raise FileNotFoundError(cid)
            otra = agente.ocupado().get("conv")
            if otra and otra != cid:      # el turno en marcha es de otra conversación: en esta no hay Parar (PAG-5)
                raise Ocupado(OCUPADO_OTRA_TXT)
            # el agente también las quita; aquí otra vez, por si acaso: ni claves ni contraseñas llegan al disco ni al motor
            texto = peligro.quitar_claves(peligro.quitar_contrasenas(texto))
            r = agente.enviar(cid, texto, modo, list(adjuntos))
            return 202, {"ok": True, "turno": r["turno"]}
        if path == "/api/asistente/cuenta":
            cid = _id(d, "conv")
            if d.get("accion") not in ("empezar", "parar", "cambiar"):
                raise ValueError(NO_VALE)
            agente.cuenta(cid, d["accion"])
            return 200, ok
        if path == "/api/asistente/confirmar":
            _confirmar(_id(d, "conv"), d)
            return 200, ok
        if path == "/api/asistente/pc/diario":
            return 200, _diario_pc(_id(d, "conv"))
        if path == "/api/asistente/pc/deshacer":
            return 200, _deshacer_pc(_id(d, "conv"), d)
        if path == "/api/asistente/pc/permisos":
            return 200, {"ok": True, "fotos": _fotos_pc()}
        if path == "/api/asistente/pc/quitar_permiso":
            return 200, _quitar_permiso_pc(d)
        if path == "/api/asistente/parar":
            agente.parar()
            return 200, ok
        if path == "/api/asistente/reintentar":
            cid = _id(d, "conv")
            desde = d.get("desde")
            if isinstance(desde, bool) or not isinstance(desde, int) or desde < 1:
                raise ValueError("No se puede reintentar desde ese paso.")
            tarea = d.get("tarea")            # opcional: la tarea de la tarjeta donde se pulsó (el agente comprueba que es la última)
            if tarea is not None and not conversaciones.id_valido(tarea):
                raise ValueError(NO_VALE)
            return 202, {"ok": True, "turno": _reintentar(cid, desde, tarea)["turno"]}
        if path == "/api/asistente/mira_texto":
            texto = d.get("texto")
            if not isinstance(texto, str):
                raise ValueError(NO_VALE)
            if len(texto) > MAX_MENSAJE:
                return 413, {"error": "Mensaje demasiado largo: adjúntalo como archivo."}
            return 200, {"contrasena": bool(peligro.contrasena_en_texto(texto)), "limpio": peligro.quitar_contrasenas(texto)}
        if path == "/api/asistente/adjunto":
            cid = _id(d, "conv")
            if not isinstance(d.get("nombre"), str) or not isinstance(d.get("datos"), str):
                raise ValueError(NO_VALE)
            try:
                datos = base64.b64decode(d["datos"], validate=True)
            except (binascii.Error, ValueError):
                raise ValueError(conversaciones.E_VACIO) from None
            if len(datos) > conversaciones.MAX_ADJUNTO:
                return 413, {"error": "Demasiado grande."}
            meta = conversaciones.adjunto_guardar(cid, d["nombre"], datos)
            return 200, {k: meta.get(k) for k in ("id", "nombre", "clase", "chars", "aviso", "clave_quitada")}
        if path == "/api/asistente/claves":
            return self.claves(d)
        if path == "/api/asistente/ia_local/instalar":
            return ia_instalar()
        if path == "/api/asistente/ia_local/cancelar":
            return ia_cancelar()
        if path == "/api/asistente/ia_local/quitar":
            return ia_quitar()
        if path == "/api/asistente/probar":
            return 200, motores.probar(_servicio(d))
        if path == "/api/asistente/ajustes":
            preferido = d.get("preferido")
            if "preferido" in d and preferido not in motores.SERVICIOS:
                raise ValueError(NO_VALE)
            if "ordenador" in d and not isinstance(d["ordenador"], bool):      # (antes de guardar nada: nada a medias)
                raise ValueError(NO_VALE)
            cambios = {k: d[k] for k in ("arranque", "segundos", "buscar", "ordenador") if k in d}
            aj = conversaciones.guardar_ajustes(cambios) if cambios else conversaciones.ajustes()
            if "preferido" in d:
                motores.poner_preferido(preferido)
            return 200, {"ok": True, "ajustes": aj, "preferido": motores.estado().get("preferido")}
        if path == "/api/asistente/abrir":
            if d.get("sitio") not in SITIOS:
                raise ValueError(NO_VALE)
            abrir_externo(SITIOS[d["sitio"]])
            return 200, ok
        if path == "/api/asistente/abrir_resultado":
            cid, tarea = _id(d, "conv"), _id(d, "tarea")
            que = d.get("que")
            if que not in ("word", "carpeta"):
                raise ValueError(NO_VALE)
            res = conversaciones.resultado(cid, tarea) or {}
            p = bajo_out(res.get(que))
            if p is None or not (p.is_file() if que == "word" else p.is_dir()):
                return 404, {"error": "Ya no está ese archivo."}
            abrir_externo(p)
            return 200, ok
        if path == "/api/apagar":
            try:
                if RUN:
                    RUN.stop()
                if ocupado_ahora() == "tarea":
                    # solo el turno en marcha: una tarea que espera la respuesta a una pregunta no está en marcha; se queda
                    # guardada y, al volver a abrir, el alumno la contesta («Vuelve a abrir la aplicación para contestar»)
                    agente.parar()
            finally:
                # el apagado va en otro hilo y un poco después (así esta respuesta llega antes), cuando lo parado ha acabado
                # de pararse: la práctica escribe su Word a medias y el turno su final; como mucho ESPERA_PARADA s. Pase lo
                # que pase arriba: quien pide apagar cuenta con que el servidor se cierre
                threading.Thread(target=_apagar_cuando_pare, args=(self.server,), daemon=True).start()
            return 200, ok
        if path == "/api/adios":
            # la ventana se ha cerrado: el vigilante apaga en ~30 s si no hay nada en marcha; y si algo espera al alumno,
            # empieza a contar sus ESPERA_ALUMNO s (hasta que la página vuelva a pedir algo)
            LAST_PING, ADIOS = time.time() - 270, True
            return 200, ok
        return 404, {"error": "no existe"}

    def claves(self, d):
        """Guardar, usar o quitar una clave de motor. La clave entra y no vuelve: ni en la respuesta ni en un error."""
        if d.get("servicio") == "buscador":
            return self.clave_buscador(d)
        s = _servicio(d)
        clave, aviso, hecho = d.get("clave"), "", True
        if s == "local":      # la IA integrada no lleva clave: solo se enciende o se apaga
            if "clave" in d or d.get("quitar"):
                raise ValueError(SIN_CLAVE_LOCAL_TXT)
            if not isinstance(d.get("usar"), bool):
                raise ValueError(NO_VALE)
            motores.usar(s, d["usar"])
        elif "clave" in d:
            if not isinstance(clave, str):
                raise ValueError(NO_VALE)
            r = motores.guardar_clave(s, clave)
            hecho, aviso = bool(r.get("ok")), str(r.get("aviso") or "")
        elif "usar" in d:
            motores.usar(s, bool(d["usar"]))
        elif d.get("quitar"):
            motores.quitar_clave(s)
        else:
            raise ValueError(NO_VALE)
        return 200, self._cuerpo_claves(hecho, aviso, clave)

    def clave_buscador(self, d):
        """La clave opcional del buscador de la web: solo se pone o se quita (no es un motor: no se enciende ni se prueba)."""
        clave, aviso, hecho = d.get("clave"), "", True
        if "clave" in d:
            if not isinstance(clave, str):
                raise ValueError(NO_VALE)
            r = motores.guardar_clave_buscador(clave)
            hecho, aviso = bool(r.get("ok")), str(r.get("aviso") or "")
        elif d.get("quitar"):
            motores.quitar_clave_buscador()
        else:
            raise ValueError(NO_VALE)
        return 200, self._cuerpo_claves(hecho, aviso, clave)

    @staticmethod
    def _cuerpo_claves(hecho, aviso, clave):
        body = json.dumps({"ok": hecho, "estado": motores.estado(), "aviso": aviso}, ensure_ascii=False)
        if isinstance(clave, str) and len(clave.strip()) >= 8 and clave.strip() in body:      # por si un doble la soltara
            body = body.replace(clave.strip(), "…")
        return body

    def eventos(self, q):
        """Los eventos del agente como NDJSON: una línea JSON por evento, enviada en cuanto llega (sin Content-Length, y se
        cierra la conexión al acabar). Acaba tras `fin_turno`, a los 25 s, enseguida si la conversación no trabaja y no hay
        nada, o cuando el cliente se va."""
        cid = q.get("conv")
        if not conversaciones.id_valido(cid) or not conversaciones.existe(cid):
            return self.send(404, {"error": "no existe"})
        try:
            desde = int(q.get("desde") or 0)
        except ValueError:
            return self.send(400, {"error": NO_VALE})
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'none'")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        fin = time.monotonic() + EVENTOS_SEG
        try:
            self.wfile.flush()
            while True:
                trabaja = self._trabaja(cid)
                evs = CANAL.leer(cid, desde, min(1.0, max(0.0, fin - time.monotonic())) if trabaja else 0)
                acabar = False
                for ev in evs:
                    self.wfile.write((json.dumps(ev, ensure_ascii=False) + "\n").encode("utf-8"))
                    desde = max(desde, int(ev.get("seq") or 0))
                    acabar = acabar or ev.get("tipo") in ("fin_turno", "recargar")
                if evs:
                    self.wfile.flush()
                if acabar or time.monotonic() >= fin:
                    return
                if not evs and (not trabaja or self._cliente_ido()):
                    return
        except (BrokenPipeError, ConnectionError, socket.timeout, OSError):
            return      # la página se ha ido: ya volverá a pedir desde el último seq que vio

    @staticmethod
    def _trabaja(cid):
        try:
            return agente.ocupado().get("conv") == cid
        except Exception:  # noqa: BLE001
            return False

    def _cliente_ido(self):
        """¿Ha cerrado el otro lado? Se mira sin esperar: si el enchufe se puede leer y no trae nada, se ha ido."""
        try:
            listo, _, _ = select.select([self.connection], [], [], 0)
            return bool(listo) and self.connection.recv(1, socket.MSG_PEEK) == b""
        except (OSError, ValueError):
            return True


def debe_apagarse(tope=300):
    """Ni el Asistente ni una práctica trabajan, y la ventana lleva `tope` segundos sin dar señales."""
    return not ocupado_ahora() and time.time() - LAST_PING > tope


def ventana_cerrada(ahora=None):
    """¿Nadie mira la aplicación? Con el adiós (y nada después), sí; si no, solo tras VENTANA_MUDA s sin ninguna petición
    (una página minimizada o congelada por el navegador calla un rato y sigue abierta; un PC que despierta de una suspensión
    vuelve a dar señales enseguida)."""
    ahora = time.time() if ahora is None else ahora
    return ADIOS or ahora - LAST_PING > VENTANA_MUDA


def parar_si_nadie_contesta(desde, ahora=None, tope=None):
    """Una vuelta del vigilante para lo que espera al alumno con la ventana cerrada (N1). `desde`: cuándo vio por primera
    vez «ventana cerrada y algo esperando al alumno» (None si no). Devuelve el `desde` nuevo.
    - Ventana cerrada: el adiós sin ninguna petición después, o VENTANA_MUDA s sin ninguna petición (ventana_cerrada()).
    - Cualquier señal de la página (vuelve a estar abierta), o que deje de esperar, pone la cuenta a cero.
    - Se cuenta desde que el vigilante lo ve, nunca desde antes: así no se para antes de lo prometido, ni si empieza a
      esperar horas después de cerrar («Lo mismo si te pide algo más tarde»), ni al despertar el PC de una suspensión con la
      ventana abierta (la página vuelve a dar señales antes de que pase nada).
    - Si lleva `tope` s así (ESPERA_ALUMNO), para SOLO lo que espera: la práctica que espera, como con «Parar» (deja su
      progreso y su Word a medias), y el turno del Asistente si es él quien espera o si la práctica que espera es suya.
      Lo que trabaja sigue (una práctica de «Código» en marcha, una charla). En las vueltas siguientes, ya sin nada en
      marcha, debe_apagarse() cierra la aplicación."""
    ahora = time.time() if ahora is None else ahora
    tope = ESPERA_ALUMNO if tope is None else tope
    if not (ocupado_ahora() and ventana_cerrada(ahora) and esperando_ahora()):
        return None
    if desde is None or desde > ahora:      # (desde > ahora: el reloj del PC ha ido hacia atrás)
        return ahora
    if ahora - desde < tope:
        return desde
    r, oc = RUN, _turno()
    run_espera = r is not None and r.status == "waiting"
    if run_espera:
        r.stop()
    # solo el turno vivo: una tarea que espera respuesta en otra conversación (sin turno) no se toca aquí
    if oc.get("conv") and (_turno_espera(oc) or (run_espera and (r is PUESTO.suyo or oc.get("practica")))):
        _parar_por_ausencia()
    return None


def watchdog(server, pausa=20):
    """Se cierra solo cuando la ventana lleva un rato cerrada y no hay nada en marcha (ni práctica ni tarea del Asistente).
    Lo que espera al alumno con la ventana cerrada lo para a los ESPERA_ALUMNO s (N1): si no, no se cerraría nunca. Una
    vuelta que falla no acaba con el vigilante (sin él, la aplicación quedaría abierta para siempre)."""
    desde = None
    while True:
        time.sleep(pausa)
        try:
            if debe_apagarse():
                server.shutdown()
                return
            desde = parar_si_nadie_contesta(desde)
        except Exception:  # noqa: BLE001
            traceback.print_exc()


def _apagar_cuando_pare(server):
    """Cierra el servidor 0,3 s después como pronto (la respuesta de /api/apagar llega antes) y en cuanto lo parado ha
    acabado de pararse, como mucho ESPERA_PARADA s."""
    time.sleep(0.3)
    try:
        try:
            ia_local.cancelar()      # una instalación en curso se corta ya: así no hace esperar al cierre
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        esperar_a_que_pare()
    finally:
        try:
            cerrar_ia_local(ESPERA_IA_LOCAL / 2)
        finally:
            server.shutdown()


def main():
    DOCS.mkdir(parents=True, exist_ok=True)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError as e:
        if e.errno == errno.EADDRINUSE:      # ya hay una copia abierta (u otro programa): la ventana cuenta con el 0 (APP-4)
            print(f"El puerto {PORT} ya está en uso (otra copia de Scripts ASIX u otro programa).", file=sys.stderr)
            sys.exit(0)
        print(f"No he podido abrir el puerto {PORT}: {e}", file=sys.stderr)
        sys.exit(1)
    limpiar_huerfanos_ia_local()      # (con el puerto ya nuestro: ninguna otra copia está usando su proceso)
    agente.iniciar(PUESTO)
    try:
        conversaciones.limpiar_vacias(menos={agente.ocupado().get("conv")} - {None})      # (PAG-9)
    except OSError:
        pass
    if "--stay" not in sys.argv:
        threading.Thread(target=watchdog, args=(server,), daemon=True).start()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))      # al cerrar, que se apague también el modelo local
    try:
        server.serve_forever()
    finally:
        try:
            if not ocupado_ahora():
                esperar_a_que_pare()      # lo que se acaba de parar termina de escribir su Word a medias antes de salir
        finally:
            try:
                cerrar_ia_local()
            finally:
                eyes.stop()


if __name__ == "__main__":
    main()
