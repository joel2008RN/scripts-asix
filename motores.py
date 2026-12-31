"""El motor de IA del Asistente: habla con NVIDIA (Nemotron) y con Gemini usando la clave gratuita de cada alumno.

- Un repartidor: para cada papel (charla, agente, escritor, resumen, compactar) prueba por orden los modelos del motor
  preferido y luego los del otro; para escribir código y decidir, los más listos; para charlar y resumir, los rápidos.
- La respuesta llega poco a poco (SSE): NVIDIA por /chat/completions, Gemini por su API nativa streamGenerateContent.
- Cupos: un 429 aparta ese modelo (en NVIDIA, el servicio entero) un rato o hasta mañana y se pasa al siguiente; se avisa
  UNA vez del cambio de motor.
  Lo apartado se guarda en disco (`cupos.json`) para que sobreviva a cerrar la app.
- El contador diario de `ai.py` (1500) es el mismo para el Asistente y el motor de prácticas: aquí cada papel solo llega
  a un 70 % o un 90 % de él, y el 10 % final se guarda para que el motor de prácticas pueda desatascarse.
- La clave nunca sale entera: ni en errores, ni en registros, ni en lo que se devuelve. Fuera de este PC solo https.
- Aparte de los motores, el alumno puede poner una clave gratuita OPCIONAL del buscador de la web (`buscar.py`): se guarda
  en el mismo archivo («clave_buscador»), con los mismos permisos y la misma máscara («…» y 4 letras).

NVIDIA no se ha probado con una clave de verdad: la lectura es tolerante (líneas data:, [DONE], trozos sin choices,
razonamiento aparte, respuesta sin SSE, campo opcional que da 400 → otra vez sin él) y está probada con un servicio de
mentira (testkit_asistente.FakeMotor).

El tercer servicio, "local", es la «IA integrada» (`ia_local.py`: un Ollama propio de la app en 127.0.0.1, sin clave):
- Disponible si está instalada y el alumno no la ha apagado. Es la ÚLTIMA reserva salvo que sea el preferido; sin
  ninguna clave, trabaja sola. No ve imágenes ni gasta contador, cupo ni ritmo por minuto (sí se apunta su tiempo).
- Antes de cada intento, `ia_local.asegurar()` la pone en marcha (esa espera no cuenta contra el primer byte). Habla
  por la vía nativa de Ollama (`POST /api/chat`, NDJSON), por http y solo a 127.0.0.1, nunca por un proxy.
- Si la petición no cabe en su contexto (estimado a 3 letras por token), no se le manda: se sigue con el siguiente.
- Sus fallos nunca la apartan más de un minuto (no es la red: es este PC).
"""
import base64
import copy
import dataclasses
import hashlib
import http.client
import io
import json as _json
import math
import os
import queue
import re
import socket
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Callable

import ai
import ia_local

PAPELES = ("charla", "agente", "escritor", "resumen", "compactar")
# El orden es el de `estado()` y el de reserva: la IA integrada ("local") va la última salvo que sea la preferida.
SERVICIOS = ("gemini", "nvidia", "local")
NOMBRES = {"gemini": "Gemini", "nvidia": "NVIDIA (Nemotron)", "local": "IA integrada"}      # como se le dicen al alumno
ENTRADAS = {"gemini": "Gemini", "nvidia": "NVIDIA", "local": "IA integrada"}   # el "name" de su entrada en el archivo de claves
PERMITIR_HTTP_LOCAL = False      # solo las pruebas (servidor de mentira en 127.0.0.1) hablan sin https

# Modelos por papel y servicio, de mejor a peor. Delante van los que el alumno haya escrito en el archivo de claves.
RAPIDOS = {"nvidia": ("nvidia/nemotron-3.5-lightning-30b-a3b", "nvidia/nemotron-3.5-bolt-e4b"),
           "gemini": ("gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite",
                      "gemini-2.5-flash-lite"),
           "local": (ia_local.MODELO,)}
LISTOS = {"nvidia": ("nvidia/nemotron-3.5-lightning-30b-a3b",),
          "gemini": ("gemini-helium", "gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.6-flash"),
          "local": (ia_local.MODELO,)}

# Por papel: parte del tope diario que puede usar, tokens de salida, temperatura, segundos hasta el primer trozo de
# texto, cuánto piensa Gemini, si quiere los modelos listos y el tope de segundos de toda la llamada (sin contar las
# esperas por el cupo del minuto).
PAPEL = {
    "charla": {"parte": 0.70, "max_tokens": 3000, "temperatura": 0.7, "primer_byte": 45, "pensar": "LOW", "listo": False,
               "tope": 180},
    "resumen": {"parte": 0.70, "max_tokens": 1500, "temperatura": 0.3, "primer_byte": 45, "pensar": "LOW", "listo": False,
                "tope": 180},
    "compactar": {"parte": 0.70, "max_tokens": 1500, "temperatura": 0.3, "primer_byte": 45, "pensar": "LOW", "listo": False,
                  "tope": 180},
    "agente": {"parte": 0.90, "max_tokens": 1500, "temperatura": 0.3, "primer_byte": 60, "pensar": "LOW", "listo": True,
               "tope": 240},
    "escritor": {"parte": 0.90, "max_tokens": 12000, "temperatura": 0.3, "primer_byte": 90, "pensar": "MEDIUM", "listo": True,
                 "tope": 360},
}
PLAZO_PROBAR = 20          # «Probar» en Ajustes no espera más que esto
ENTRE_TROZOS = 60          # segundos sin que llegue nada a mitad de respuesta: se da por cortada
# Cómo acaba una respuesta: estos finales son normales; los de FIN_BLOQUEO son el filtro del servicio (no la red); con
# cualquier otro (MAX_TOKENS, length, OTHER…) la respuesta está a medias.
FIN_BUENOS = ("stop", "end_turn", "eos", "stop_sequence")
FIN_BLOQUEO = ("prompt_blocked", "safety", "prohibited_content", "blocklist", "recitation", "spii", "image_safety",
               "image_prohibited_content", "content_filter")
MIN_MINUTO = 30            # un 429 del minuto aparta ese modelo al menos esto
ESPERA_MAX = 90            # si todo está apartado solo por el minuto y se libera antes de esto, se espera
ESPERAS_MAX = 3            # (y como mucho tantas veces en una misma llamada)
APARTAR = {"nvidia_429": 900, "404": 86400, "servicio": 120, "red": 600, "clave": 30 * 86400,
           "local": 60,      # la IA integrada nunca se aparta más que esto: sus fallos son de este PC, no de la red
           # (RONDA 2, E) un servicio que no da ni un trozo a tiempo, habiendo otro listo: fuera para TODA la app
           "no_contesta": 300}
# (RONDA 2, E) segundos hasta el primer trozo en el PRIMER intento de una llamada cuando hay otro servicio listo al que
# pasar: así un motor que no contesta cuesta medio minuto, no dos (visto de verdad: 130 s y 66 s en blanco)
PRIMER_BYTE_CORTO = {"charla": 20, "resumen": 20, "compactar": 20, "agente": 30, "escritor": 45}
RPM = {"gemini": 8, "nvidia": 30, "local": 0}      # peticiones por minuto si la entrada no dice «rpm» (0 = sin límite)
# IA integrada: plazos propios (un PC sin gráfica NVIDIA tarda en leer una petición larga), el tope de la llamada es
# TOPE_LOCAL veces el del papel y «Probar» puede tardar PLAZO_PROBAR_LOCAL (la primera carga del modelo).
PRIMER_BYTE_LOCAL = {"grafica": 120, "procesador": 600}
TOPE_LOCAL = 3
PLAZO_PROBAR_LOCAL = 180
LETRAS_POR_TOKEN = 3       # estimación prudente (por lo alto) de lo que ocupa la entrada en su contexto
MARGEN_LOCAL = 1500        # tokens del contexto que se dejan para la respuesta: si la entrada no deja esto, no se le manda
IMAGEN_MAX = 4 * 1024 * 1024
TOKENS_MAX = 1024 * 1024   # tokens.jsonl se renombra a tokens.1.jsonl al llegar a 1 MB
LOCALES = ("127.0.0.1", "localhost", "::1")

# Campos opcionales que algún modelo puede no admitir: si un 400 los nombra, se repite sin ellos y se recuerda.
CAMPOS = (("thinkingConfig", ("thinkingconfig", "thinking_config", "thinkinglevel", "thinking_level")),
          ("responseMimeType", ("responsemimetype", "response_mime_type")),
          ("chat_template_kwargs", ("chat_template_kwargs", "enable_thinking")),
          ("stream_options", ("stream_options", "include_usage")),
          ("systemInstruction", ("systeminstruction", "system_instruction")),
          ("thinkingConfig", ("thinking",)),
          ("stream", (re.compile(r"\bstream\b(?!_)"),)))
# Los de la IA integrada (Ollama): «no admite pensar» o un formato que no entiende → otra vez sin ese campo.
CAMPOS_LOCAL = (("think", ("think",)), ("format", ("format",)))

TEXTO_SIN_CLAVES = "No tienes ningún motor de IA: instala la IA integrada o pon una clave gratuita en Ajustes."
TEXTO_LOCAL_LARGO = "Es demasiado largo para la IA integrada."
TEXTO_LOCAL_SIN_CLAVE = "La IA integrada no lleva clave."
TEXTO_IMAGEN = "Ninguno de tus motores puede ver imágenes ahora mismo. Describe lo que sale o pega el texto."
TEXTO_IMAGEN_GRANDE = "La imagen es demasiado grande (máx. 4 MB)."
# (PC-2) mientras `ai.NO_IMAGES` está puesto (se comparte la pantalla de este ordenador), ninguna imagen sale a la IA
TEXTO_IMAGEN_BLOQUEADA = "No mando imágenes de tu ordenador."
TEXTO_ESPERA = "Espero {n} s: el motor gratuito pide una pausa."
CAMBIO = {"dia": "{a} se ha quedado sin cupo por hoy. Sigo con {b}.",
          "minuto": "{a} no tiene cupo ahora mismo. Sigo con {b}.",
          "red": "{a} no contesta. Sigo con {b}.",
          "servicio": "{a} no contesta. Sigo con {b}.",
          "clave": "La clave de {a} no vale. Sigo con {b}. Revísala en Ajustes."}
CAMBIO["verificar"] = CAMBIO["pais"] = CAMBIO["clave"]      # también son cosa de la clave o de su cuenta
CAMBIO["vacia"] = "{a} ha contestado en blanco. Sigo con {b}."
CAMBIO["bloqueo"] = "{a} no contesta esta pregunta (su filtro la ha bloqueado). Sigo con {b}."
CAMBIO["no_contesta"] = CAMBIO["red"]      # (RONDA 2, E: el mismo aviso, y una sola vez por servicio y día con «red»)
# Los motivos propios de la IA integrada (solo pasan cuando ella es la preferida y se sigue con otro motor).
CAMBIO.update({"sin_instalar": "La {a} no está instalada del todo. Sigo con {b}.",
               "memoria": "La {a} no cabe ahora en la memoria de este PC. Sigo con {b}.",
               "no_arranca": "La {a} no ha podido ponerse en marcha. Sigo con {b}.",
               "ocupada": "La {a} está ocupada con otra consulta. Sigo con {b}.",
               "largo": "Esto es demasiado largo para la {a}. Sigo con {b}."})
# Los generales, dichos de la IA integrada (con su artículo: «La IA integrada no contesta»).
CAMBIO_LOCAL = {"red": "La {a} no contesta. Sigo con {b}.", "servicio": "La {a} ha dado un error. Sigo con {b}.",
                "vacia": "La {a} ha contestado en blanco. Sigo con {b}."}
# Lo que se dice en Ajustes (estado y «Probar») de un servicio que ahora no se puede usar, según por qué.
CORTO = {"dia": "Sin cupo por hoy: se renueva a las 09:00.", "minuto": "Sin cupo ahora mismo: vuelve a probar en un rato.",
         "clave": "La clave no vale.",
         "verificar": "Google pide verificar tu cuenta con el móvil antes de usar la clave gratuita.",
         "pais": "El nivel gratuito no está disponible en este país o en esta cuenta.",
         "red": "No contesta: mira tu conexión a internet.",
         "servicio": "El servicio ha dado un error: vuelve a probar en un rato.",
         "404": "Sus modelos no están disponibles para tu cuenta.", "https": "Su dirección no empieza por https://.",
         "apagado": "Apagado: pulsa «Usar este motor».", "reserva": "Hoy ya se han gastado casi todas las consultas.",
         "vacia": "Ha contestado en blanco: vuelve a probar en un rato.",
         "bloqueo": "Su filtro ha bloqueado la pregunta de prueba.",
         "no_contesta": "No contesta: lo vuelvo a probar en unos minutos."}
# Lo mismo para la IA integrada (en femenino y sin hablar de internet ni de claves: vive en este PC).
CORTO_LOCAL = {"sin_instalar": "No está instalada del todo: pulsa Instalar.",
               "memoria": "Ahora no hay memoria libre para ella: cierra alguna máquina virtual.",
               "no_arranca": "No ha podido ponerse en marcha: prueba otra vez en un momento.",
               "ocupada": "Está ocupada con otra consulta: prueba otra vez en un momento.",
               "largo": TEXTO_LOCAL_LARGO,
               "red": "No contesta: prueba otra vez en un momento.",
               "servicio": "Ha dado un error: prueba otra vez en un momento.",
               "vacia": "Ha contestado en blanco: prueba otra vez.",
               "apagado": "Apagada: pulsa «Usar este motor».",
               "nada": "Sin instalar."}
# Por qué no ha contestado la IA integrada, en una frase entera (si era el único motor, es el error que ve el alumno).
POR_QUE_LOCAL = {"red": "La IA integrada no contesta: prueba otra vez en un momento",
                 "servicio": "La IA integrada ha dado un error: prueba otra vez en un momento",
                 "ocupada": "La IA integrada está ocupada con otra consulta: prueba otra vez en un momento",
                 "memoria": ("Ahora no hay memoria libre para la IA integrada. Cierra alguna máquina virtual o usa una "
                             "clave gratuita"),
                 "sin_instalar": ia_local.TXT_SIN_MODELO.rstrip("."),
                 "vacia": "La IA integrada ha contestado en blanco: prueba otra vez",
                 "corte": "La IA integrada ha cortado la respuesta: prueba otra vez en un momento",
                 "apagado": "La IA integrada está apagada en Ajustes"}
# NVIDIA no tiene un cupo «del día» que se renueve a las 09:00: su 429 es que está saturado o que se ha pasado del
# ritmo, y se le vuelve a probar a los 15 minutos.
CORTO_NVIDIA_429 = "Saturado ahora: vuelvo a probar en unos minutos."
POR_QUE_NVIDIA_429 = "{a}: está saturado ahora (vuelvo a probar en unos minutos)"
CAMBIO_NVIDIA_429 = "{a} está saturado ahora: vuelvo a probarlo en unos minutos. Sigo con {b}."
TEXTO_BLOQUEO = "{a} no contesta esta pregunta: su filtro la ha bloqueado. Prueba a preguntarlo de otra forma."
TEXTO_FILTRO_CORTE = "{a} ha cortado la respuesta con su filtro: lo que ha salido está a medias."
TEXTO_ROTO = "El archivo de claves está estropeado: arréglalo o bórralo y vuelve a poner las claves."


class SinMotor(Exception):
    """Ningún motor puede contestar. `texto` es para el alumno; `motivo`: "sin_claves" (ni claves ni IA integrada
    instalada), "todos", "imagen", "reserva" o "bloqueo". `motivos` = {servicio: (motivo corto, texto)}: por qué no ha
    contestado cada uno (los de la IA integrada: "sin_instalar", "memoria", "no_arranca", "ocupada", "largo", "red"…)."""

    def __init__(self, texto: str, sin_claves: bool = False, motivo: str = "todos"):
        super().__init__(texto)
        self.texto, self.sin_claves, self.motivo = texto, sin_claves, motivo
        self.motivos = {}


class Cancelado(Exception):
    """Se ha marcado `cancelar` mientras se esperaba al motor."""


@dataclasses.dataclass
class Respuesta:
    texto: str
    servicio: str        # "gemini" | "nvidia" | "local"
    modelo: str
    cortada: bool
    segundos: float
    etiqueta: str        # "Gemini · gemini-3.8-flash" | "NVIDIA · …" | "IA integrada · Nemotron 3.5 Bolt"
    rapido: bool         # el modelo usado es de la lista de rápidos (la IA integrada: False; avisa el agente)
    consultas: int       # las sumadas al contador de ai.py en esta llamada (la IA integrada no suma)
    tokens: dict         # {"entrada": int|None, "salida": int|None}


# ---------------------------------------------------------------- rutas y archivo de claves

def _datos():
    """La carpeta de datos, leída EN CADA USO (un guion que importe esto antes que testkit no toca la de verdad)."""
    return Path(os.environ.get("SCRIPTS_ASIX_DATA", Path.home() / ".local" / "share" / "scripts-asix"))


def _carpeta():
    d = _datos() / "asistente"
    d.mkdir(parents=True, exist_ok=True)
    try:
        d.chmod(0o700)
    except OSError:
        pass
    return d


def _conf():
    """El archivo de claves entero (con los campos que `ai.py` ignora: «preferido», «modelo_rapido», «modelo_listo»).
    Si existe pero está mal escrito (el alumno lo ha tocado a mano), {"_roto": True}: así no se le dice que no tiene
    claves cuando sí las tiene."""
    try:
        ai.ensure_conf()
        texto = Path(ai.CONF).read_text(encoding="utf-8")
    except OSError:
        return {}
    if not texto.strip():
        return {}
    try:
        data = _json.loads(texto)
    except ValueError:
        return {"_roto": True}
    return data if isinstance(data, dict) else {"_roto": True}


def _fabrica(servicio):
    if servicio == "local":
        return _fabrica_local()
    return copy.deepcopy(next(d for d in ai.DEFAULT["servicios"] if d["name"] == ENTRADAS[servicio]))


def _fabrica_local():
    """La entrada de la IA integrada. Se hace aquí y no se busca en `ai.DEFAULT`: el Asistente no depende de que el
    motor de prácticas la tenga. Su «on» es el del motor de prácticas (que no la usa) y se deja apagado; el interruptor
    del Asistente es «asistente» (si falta, encendido): así encenderla aquí nunca la mete en el motor de prácticas."""
    return {"name": ENTRADAS["local"], "on": False, "asistente": True, "vision": False,
            "url": ia_local.direccion() + "/v1", "key": "", "model": ia_local.MODELO, "rpm": 0}


def _servicio(servicio, data=None):
    """La entrada de ese servicio (la de fábrica si falta), con "_s" = "gemini"|"nvidia"|"local"."""
    data = _conf() if data is None else data
    s = next((dict(e) for e in data.get("servicios") or [] if isinstance(e, dict) and e.get("name") == ENTRADAS[servicio]
              and (e.get("url") or servicio == "local")), None) or _fabrica(servicio)
    if servicio == "local":
        return _servicio_local(s)
    s = ai._fresh(s)
    s["key"] = str(s.get("key") or "").strip()
    s["_s"] = servicio
    return s


def _servicio_local(e):
    """La IA integrada vista como un servicio más: sin clave, su modelo fijo, sin ritmo por minuto y sin ver imágenes,
    aunque alguien haya tocado su entrada a mano. «on» es el interruptor del Asistente («asistente», encendido si falta).
    La dirección del archivo solo sirve de nombre para lo apartado: las peticiones van a la que da `ia_local`."""
    s = {**e, "key": "", "model": ia_local.MODELO, "vision": False, "rpm": 0, "_s": "local"}
    s["url"] = str(s.get("url") or _fabrica_local()["url"])
    s["on"] = e.get("asistente", True) is not False
    return s


def _instalada():
    """¿Está instalada la IA integrada? (nunca lanza: un fallo al mirar es «no»)."""
    try:
        return bool(ia_local.instalada())
    except Exception:  # noqa: BLE001
        return False


def _tiene_motor(s):
    """¿Puede contestar ese servicio si está encendido? Los de la nube, con su clave; la IA integrada, si está instalada."""
    return _instalada() if s["_s"] == "local" else bool(s["key"])


def _preferido(data):
    """El elegido en Ajustes. Si no hay ninguno elegido, sin ninguna clave y con la IA integrada instalada, ella sola
    (no se escribe nada: en cuanto el alumno elija, manda lo suyo)."""
    p = data.get("preferido")
    solo_local = _instalada() and not any(_servicio(serv, data)["key"] for serv in SERVICIOS if serv != "local")
    if p in SERVICIOS and not (solo_local and p != "local"):
        return p        # (un servicio de la nube al que ya se le quitó la clave no manda si solo queda la IA integrada)
    return "local" if solo_local else "nvidia"


def _orden(data):
    """El preferido primero; luego los demás por orden de SERVICIOS, con la IA integrada siempre la última."""
    p = _preferido(data)
    return [p] + [s for s in SERVICIOS if s not in (p, "local")] + (["local"] if p != "local" else [])


def final_de_clave(clave: str) -> str:
    """Lo único que se enseña de una clave: «…» y sus 4 últimas letras."""
    clave = str(clave or "").strip()
    return "…" + clave[-4:] if clave else ""


def _huella(clave):
    """Para saber si la clave ha cambiado desde que se vio que no valía, sin guardarla (12 letras de su SHA-256)."""
    return hashlib.sha256(str(clave).encode("utf-8")).hexdigest()[:12]


# ---------------------------------------------------------------- modelos por papel

def _limpia(lista):
    out = []
    for m in lista:
        m = str(m or "").strip()
        if m and m not in out:
            out.append(m)
    return out


def _ve(servicio, modelo):
    """Qué modelos ven imágenes: todos los Gemini; de NVIDIA, los «-vl-»; la IA integrada, ninguno."""
    if servicio == "local":
        return False
    return servicio == "gemini" or bool(re.search(r"-vl(-|$)", modelo.lower()))


def _modelos(s, papel, imagen=False):
    """Los modelos de ese papel en ese servicio, de mejor a peor (los de último recurso van aparte: `_reserva`)."""
    serv = s["_s"]
    if serv == "local":      # un solo modelo, el instalado, para todos los papeles; con una imagen, ninguno
        return [] if imagen else [ia_local.MODELO]
    if PAPEL[papel]["listo"]:
        lista = [s.get("model"), s.get("modelo_listo"), *LISTOS[serv]]
    elif serv == "nvidia":      # el «model» de NVIDIA es el grande (con vista): para charlar, los rápidos
        lista = [s.get("modelo_rapido"), *RAPIDOS[serv]]
    else:
        lista = [s.get("model"), s.get("modelo_rapido"), *RAPIDOS[serv]]
    lista = _limpia(lista)
    return [m for m in lista if _ve(serv, m)] if imagen else lista


def _reserva(s, papel, imagen=False):
    """Los de último recurso, que solo se prueban cuando no ha contestado ningún modelo de `_modelos` (de ningún
    servicio): para los papeles listos, los rápidos del mismo servicio (mejor un modelo pequeño que ninguno: el agente
    avisa con `Respuesta.rapido`); para charlar con una imagen, el modelo grande de NVIDIA, que sí ve imágenes."""
    serv = s["_s"]
    if serv == "local":      # no tiene otro modelo de reserva
        return []
    ya = set(_modelos(s, papel, imagen))
    if PAPEL[papel]["listo"]:
        lista = [s.get("modelo_rapido"), *RAPIDOS[serv]]
    elif imagen and not ya:      # (solo si ningún rápido de ese servicio ve imágenes: hoy, NVIDIA)
        lista = [s.get("model"), s.get("modelo_listo")]
    else:
        return []
    return [m for m in _limpia(lista) if m not in ya and (not imagen or _ve(serv, m))]


def modelos(servicio: str, papel: str, imagen: bool = False, *, reserva: bool = False, data: dict | None = None) -> list:
    """Los modelos que se probarían para ese papel en ese servicio, en orden (sin mirar la clave, si está encendido ni lo
    apartado por cupo). Con `reserva=True`, los de último recurso, que se prueban después de todos los demás."""
    if servicio not in SERVICIOS:
        raise ValueError(f"servicio desconocido: {servicio}")
    if papel not in PAPELES:
        raise ValueError(f"papel desconocido: {papel}")
    s = _servicio(servicio, _conf() if data is None else data)
    return (_reserva if reserva else _modelos)(s, papel, bool(imagen))


def _es_rapido(s, modelo):
    """El modelo usado es de la lista de rápidos (salvo que el alumno lo haya escrito como su modelo listo). La IA
    integrada no: su aviso propio («es más sencilla…») lo da el agente, y así no se avisa dos veces."""
    if s["_s"] == "local":
        return False
    propios = set(_limpia([s.get("model"), s.get("modelo_listo")]))
    return modelo in set(RAPIDOS[s["_s"]]) | set(_limpia([s.get("modelo_rapido")])) and modelo not in propios


def etiqueta(servicio, modelo):
    if servicio == "local":
        return f"{NOMBRES['local']} · {ia_local.NOMBRE_MODELO}"
    return ("NVIDIA · " + modelo.split("/", 1)[-1]) if servicio == "nvidia" else "Gemini · " + modelo


def candidatos(papel: str, imagen: bool = False) -> list:
    """Los modelos que se probarían para ese papel, en orden (preferido primero y, al final, los de último recurso), de
    los servicios encendidos que pueden contestar (con clave; la IA integrada, instalada). No mira si alguno está
    apartado por cupo ni si la petición cabe en la IA integrada: eso lo decide `conversar`."""
    if papel not in PAPELES:
        raise ValueError(f"papel desconocido: {papel}")
    data, out = _conf(), []
    orden = _orden(data)
    al_final = orden[0] != "local"      # (la IA integrada, si no es la preferida, después de todo lo demás)
    for vuelta in ("papel", "reserva", "final"):
        for serv in orden:
            if (vuelta == "final") != (al_final and serv == "local"):
                continue
            s = _servicio(serv, data)
            if s.get("on") and _tiene_motor(s):
                out += [{"servicio": serv, "modelo": m, "rapido": _es_rapido(s, m)}
                        for m in modelos(serv, papel, imagen, reserva=vuelta == "reserva", data=data)]
    return out


# ---------------------------------------------------------------- lo apartado (cupos.json), el ritmo y lo recordado

_lock = threading.RLock()
_ritmo = {}        # dirección → horas de las peticiones del último minuto
_sin = {}          # (dirección, modelo) → campos opcionales que ese modelo ha rechazado con un 400
_avisados = set()  # (servicio, motivo, día): avisos de cambio ya dados


def _olvidar(disco=False):
    """Olvida lo que se recuerda en memoria (y, con `disco`, lo apartado en cupos.json). Para las pruebas."""
    with _lock:
        _ritmo.clear(), _sin.clear(), _avisados.clear()
        if disco:
            (_datos() / "asistente" / "cupos.json").unlink(missing_ok=True)


def _iso(ts):
    return datetime.fromtimestamp(ts).isoformat(timespec="seconds")


def _leer_cupos():
    """{"url|modelo": {"hasta": segundos, "motivo", ...}} sin lo ya vencido. Un modelo "*" es el servicio entero."""
    try:
        data = _json.loads((_datos() / "asistente" / "cupos.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out, now = {}, time.time()
    for k, v in (data.items() if isinstance(data, dict) else ()):
        try:
            hasta = datetime.fromisoformat(str(v["hasta"])).timestamp()
        except (KeyError, TypeError, ValueError):
            continue
        if hasta > now:
            out[str(k)] = {**v, "hasta": hasta}
    return out


def _guardar_cupos(cupos):
    data = {k: {**v, "hasta": _iso(v["hasta"])} for k, v in cupos.items() if v["hasta"] > time.time()}
    _escribir_atomico(_carpeta() / "cupos.json", _json.dumps(data, ensure_ascii=False, indent=1))


def _escribir_atomico(ruta, texto):
    """Temporal 0600 en la misma carpeta + os.replace: nunca queda un archivo a medias ni legible por otros."""
    tmp = ruta.with_name(f".{ruta.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(texto)
        os.chmod(tmp, 0o600)
        os.replace(tmp, ruta)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _apartado(s, modelo, cupos):
    """La entrada que aparta ese modelo (o su servicio entero) ahora mismo, o None. Lo apartado por «clave» deja de
    valer en cuanto la clave cambia."""
    for k in (f"{s['url']}|{modelo}", f"{s['url']}|*"):
        v = cupos.get(k)
        if v and not (v.get("motivo") == "clave" and v.get("huella") != _huella(s["key"])):
            return v
    return None


def _apartar(s, modelo, motivo, hasta, por_que, todo=False, detalle=""):
    """Aparta ese modelo (o el servicio entero) hasta `hasta`. La IA integrada, como mucho APARTAR["local"]: lo que le
    pasa es cosa de este PC (no arranca, no hay memoria…) y en un minuto puede haber cambiado."""
    if s["_s"] == "local":
        hasta = min(hasta, time.time() + APARTAR["local"])
    with _lock:
        cupos = _leer_cupos()
        v = {"hasta": hasta, "motivo": motivo, "por_que": por_que}
        if motivo == "clave":
            v["huella"] = _huella(s["key"])
        if detalle:
            v["detalle"] = detalle
        cupos[f"{s['url']}|{'*' if todo else modelo}"] = v
        try:
            _guardar_cupos(cupos)
        except OSError:
            pass


def _soltar(url, motivos=("clave", "red", "no_contesta")):
    """Al cambiar la clave, lo apartado por la clave, la red o por no contestar de ese servicio deja de valer."""
    with _lock:
        cupos = _leer_cupos()
        quedan = {k: v for k, v in cupos.items() if not (k.split("|", 1)[0] == url and v.get("motivo") in motivos)}
        if quedan != cupos:
            try:
                _guardar_cupos(quedan)
            except OSError:
                pass


def _corto(servicio, motivo):
    """La frase corta de Ajustes para ese motivo (NVIDIA no tiene «cupo del día» ni «09:00»; la IA integrada tiene las
    suyas)."""
    if servicio == "local":
        return CORTO_LOCAL.get(motivo, CORTO_LOCAL["servicio"])
    if servicio == "nvidia" and motivo in ("dia", "minuto"):
        return CORTO_NVIDIA_429
    return CORTO.get(motivo, CORTO["servicio"])


REGISTRO_MAX = 256 * 1024


def _registrar(texto):
    """Apunta un detalle técnico (el nombre del error de Python…) en asistente/registro.txt, que no ve el alumno. Nunca
    lleva la clave. A 256 KB se renombra a registro.1.txt."""
    try:
        ruta = _carpeta() / "registro.txt"
        if ruta.exists() and ruta.stat().st_size >= REGISTRO_MAX:
            os.replace(ruta, ruta.with_name("registro.1.txt"))
        fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now().isoformat(timespec='seconds')} {str(texto)[:300]}\n")
    except OSError:
        pass


def _simulado(servicio):
    """SCRIPTS_ASIX_SIMULAR_CUPO=nvidia|gemini: ese servicio contesta como si se hubiera acabado el cupo del día."""
    return servicio in re.split(r"[\s,]+", os.environ.get("SCRIPTS_ASIX_SIMULAR_CUPO", "").lower())


def _turno(s):
    """Segundos que hay que esperar para no pasar de las peticiones por minuto del servicio (y reserva el hueco). La IA
    integrada no tiene ritmo: es de este PC (una consulta a la vez ya la ordena ella)."""
    if s["_s"] == "local":
        return 0.0
    try:
        rpm = int(s.get("rpm", RPM[s["_s"]]))
    except (TypeError, ValueError):
        rpm = RPM[s["_s"]]
    if rpm <= 0:
        return 0.0
    with _lock:
        now = time.time()
        calls = [t for t in _ritmo.get(s["url"], []) if t > now - 60]
        wait = max(0.0, calls[-rpm] + 60 - now) if len(calls) >= rpm else 0.0
        _ritmo[s["url"]] = calls + [now + wait]
    return wait


def _mil(n):
    return f"{int(n):,}".replace(",", ".")


def _presupuesto(s, papel):
    """None si este papel aún puede gastar; si no, (motivo, texto). El 10 % final del día es del motor de prácticas.
    La IA integrada no gasta nada (ni frena por lo gastado con las claves)."""
    if s["_s"] == "local":
        return None
    used, limit = ai._used(), ai._limit(s)
    if used >= limit:
        return "agotado", f"{NOMBRES[s['_s']]}: hoy ya se han hecho las {_mil(limit)} consultas permitidas (mañana se renuevan)"
    if used >= limit * PAPEL[papel]["parte"]:
        return "reserva", (f"Hoy ya llevas {_mil(used)} de {_mil(limit)} consultas a la IA. Guardo las que quedan para que "
                           "el motor de prácticas pueda desatascarse. Mañana se renuevan (a las 09:00).")
    return None


def _apuntar_tokens(servicio, modelo, papel, tokens, segundos):
    """Una línea por consulta en tokens.jsonl (nunca texto). A 1 MB se renombra a tokens.1.jsonl."""
    try:
        ruta = _carpeta() / "tokens.jsonl"
        if ruta.exists() and ruta.stat().st_size >= TOKENS_MAX:
            os.replace(ruta, ruta.with_name("tokens.1.jsonl"))
        linea = _json.dumps({"t": datetime.now().isoformat(timespec="seconds"), "servicio": servicio, "modelo": modelo,
                             "papel": papel, "entrada": tokens.get("entrada"), "salida": tokens.get("salida"),
                             "segundos": round(segundos, 2)}, ensure_ascii=False)
        fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(linea + "\n")
    except OSError:
        pass


# ---------------------------------------------------------------- la red: una petición, poco a poco

class _Red(Exception):
    """No se ha podido hablar con el servicio. `texto`: una frase llana para el alumno. `todo`: ni siquiera se ha podido
    conectar (vale para el servicio entero). `apartar`: False si se ha acabado el tiempo de la llamada (no es culpa del
    modelo: no se le aparta). `tarde` (RONDA 2, E): no ha llegado ni un trozo de texto antes del plazo del primero."""

    def __init__(self, texto, todo=False, apartar=True, tarde=False):
        super().__init__(texto)
        self.todo, self.apartar, self.tarde = todo, apartar, tarde


class _Corte(Exception):
    """La respuesta se ha cortado a mitad (sin el final). Lleva lo que ya había llegado y cuántos objetos del servicio
    se han leído (0: no ha llegado nada)."""

    def __init__(self, texto, tokens=None, eventos=0):
        super().__init__("cortada")
        self.texto, self.tokens, self.eventos = texto, tokens or {}, eventos


class _Bloqueo(Exception):
    """El filtro del servicio no deja contestar (Gemini: promptFeedback.blockReason, o fin SAFETY/RECITATION… sin
    texto). Es una respuesta del servicio, no un fallo de red: no se aparta nada."""

    def __init__(self, fin):
        super().__init__(fin)
        self.fin = fin


class _Vacia(Exception):
    """El servicio ha acabado bien pero sin texto (p. ej. solo razonamiento): como si ese modelo no contestara."""


class _Local(Exception):
    """La IA integrada no puede con esta petición antes de preguntarle (no está instalada, no hay memoria, no arranca o
    la petición no cabe en su contexto). `motivo` corto y `texto` para el alumno. Se sigue con el siguiente servicio."""

    def __init__(self, motivo, texto):
        super().__init__(texto)
        self.motivo, self.texto = motivo, texto


def _texto_red(e):
    """Un error de conexión, en llano (el nombre técnico va solo al registro interno)."""
    dicho = str(e).lower()
    if isinstance(e, ssl.SSLCertVerificationError):
        return "la conexión segura ha fallado (¿está bien puesta la hora del PC?)"
    if isinstance(e, ssl.SSLError):
        return "la conexión segura ha fallado"
    if isinstance(e, (TimeoutError, socket.timeout)):
        return "no contesta a tiempo"
    if "tunnel" in dicho:
        return "el proxy de la red no le deja pasar"
    if isinstance(e, socket.gaierror) or getattr(e, "errno", None) in (101, 113):      # sin DNS, red inalcanzable
        return "no hay conexión a internet"
    return "no se puede conectar"


class _SinPensar:
    """Quita un bloque <think>…</think> del principio de la respuesta mientras va llegando (por si un modelo piensa en
    voz alta aunque se le haya pedido que no)."""

    def __init__(self):
        self.modo, self.buf = "inicio", ""

    def add(self, t):
        if self.modo == "fuera":
            return t
        self.buf += t
        if self.modo == "inicio":
            s = self.buf.lstrip()
            if not s or "<think>".startswith(s):
                return ""
            if not s.startswith("<think>"):
                out, self.buf, self.modo = self.buf, "", "fuera"
                return out
            self.modo = "dentro"
        k = self.buf.find("</think>")
        if k < 0:
            return ""
        out, self.buf, self.modo = self.buf[k + 8:].lstrip(), "", "fuera"
        return out

    def fin(self):
        out = self.buf if self.modo == "inicio" else ""
        self.buf = ""
        return out


def _tapar(texto, clave):
    """Un texto que viene del servicio, sin la clave (por si la repitiera)."""
    texto = str(texto)
    return texto.replace(clave, "•••") if clave and len(clave) >= 4 else texto


def _error_http(url, code, cuerpo, cabeceras, clave):
    """Un error del servicio como `urllib.error.HTTPError` (lo que entienden `ai._quota` y `ai._why`), sin la clave."""
    body = _tapar(cuerpo.decode("utf-8", "replace") if isinstance(cuerpo, bytes) else str(cuerpo), clave)
    return urllib.error.HTTPError(url, code, f"respuesta {code}", cabeceras, io.BytesIO(body.encode("utf-8")))


class _Lector:
    """Lee la respuesta de un servicio, en SSE, en NDJSON (Ollama) o entera, en formato OpenAI (NVIDIA, imagen), Gemini
    nativo u Ollama nativo (`nativa` = "ollama"). Va dejando el texto nuevo en la cola."""

    def __init__(self, nativa, cola, url, clave):
        self.ollama = nativa == "ollama"
        self.nativa = bool(nativa) and not self.ollama      # (Gemini nativo)
        self.cola, self.url, self.clave = cola, url, clave
        self.texto, self.fin, self.tokens, self.trozos = "", "", {"entrada": None, "salida": None}, 0
        self.eventos = 0      # objetos JSON leídos (aunque no traigan texto)
        self.filtro = _SinPensar()

    def _dar(self, t):
        t = self.filtro.add(t)
        if t:
            self.texto += t
            self.trozos += 1
            self.cola.put(("trozo", t))

    def objeto(self, obj):
        if isinstance(obj, list):
            for o in obj:
                self.objeto(o)
            return
        if not isinstance(obj, dict):
            return
        self.eventos += 1
        if obj.get("error"):      # un error a mitad de stream
            err = obj["error"]
            code = err.get("code") if isinstance(err, dict) and isinstance(err.get("code"), int) else 500
            raise _error_http(self.url, code if 400 <= code < 600 else 500, _json.dumps(obj), None, self.clave)
        if self.ollama:
            self._ollama(obj)
            return
        if self.nativa:
            pf = obj.get("promptFeedback")
            if isinstance(pf, dict) and pf.get("blockReason"):      # Gemini no contesta la pregunta: su filtro la bloquea
                self.fin = "PROMPT_BLOCKED"
            for c in (obj.get("candidates") or [])[:1]:
                for p in ((c or {}).get("content") or {}).get("parts") or []:
                    if isinstance(p, dict) and not p.get("thought") and isinstance(p.get("text"), str):
                        self._dar(p["text"])
                if (c or {}).get("finishReason"):
                    self.fin = str(c["finishReason"])
            u = obj.get("usageMetadata")
            if isinstance(u, dict):
                self.tokens = {"entrada": u.get("promptTokenCount"), "salida": u.get("candidatesTokenCount")}
            return
        for ch in (obj.get("choices") or [])[:1]:      # puede venir sin «choices» (el trozo final con el uso)
            ch = ch or {}
            delta = ch.get("delta") or ch.get("message") or {}
            content = delta.get("content")            # «reasoning_content» va aparte y no se enseña
            if isinstance(content, list):
                content = "".join(str(p.get("text", "")) if isinstance(p, dict) else str(p) for p in content)
            if content:
                self._dar(str(content))
            if ch.get("finish_reason"):
                self.fin = str(ch["finish_reason"])
        u = obj.get("usage")
        if isinstance(u, dict):
            self.tokens = {"entrada": u.get("prompt_tokens"), "salida": u.get("completion_tokens")}

    def _ollama(self, obj):
        """Un objeto de `/api/chat` de Ollama: el texto en message.content (message.thinking, si llega, no se enseña);
        el último trae done, done_reason y los tokens (prompt_eval_count, eval_count)."""
        msg = obj.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        if isinstance(content, str) and content:
            self._dar(content)
        if obj.get("done"):
            self.fin = str(obj.get("done_reason") or "stop")
            self.tokens = {"entrada": obj.get("prompt_eval_count"), "salida": obj.get("eval_count")}

    def ndjson(self, resp, sock, primer_limite=None):
        """NDJSON de Ollama: un objeto JSON por renglón (un renglón puede llegar partido en varios trozos de HTTP:
        readline lo junta). Los plazos, como en `sse`: hasta el primer trozo de texto manda `primer_limite`; después,
        el de entre trozos. Acaba con el objeto que dice «done»; si se corta antes, es una respuesta cortada."""
        entre = False
        while not self.fin:
            if self.trozos == 0 and primer_limite is not None:
                queda = primer_limite - time.monotonic()
                if queda <= 0:
                    raise _Red("no contesta a tiempo", tarde=True)
                if sock is not None:
                    sock.settimeout(queda)
            elif not entre and sock is not None:
                sock.settimeout(ENTRE_TROZOS)
                entre = True
            raw = resp.readline()
            if not raw:
                break
            linea = raw.decode("utf-8", "replace").strip()
            if not linea:
                continue
            try:
                obj = _json.loads(linea)
            except ValueError:      # un renglón roto se tira (como un evento SSE roto)
                continue
            self.objeto(obj)
        self.cerrar()
        if not self.fin:
            raise _Corte(self.texto, self.tokens, self.eventos)

    def cerrar(self):
        resto = self.filtro.fin()
        if resto:
            self.texto += resto
            self.trozos += 1
            self.cola.put(("trozo", resto))

    def sse(self, resp, sock, primer_limite=None):
        """SSE tolerante: líneas «data:» (una o varias por evento), comentarios, «[DONE]». Hasta el primer trozo de texto
        manda `primer_limite` (hora de time.monotonic()), aunque lleguen comentarios «: ping» o razonamiento: así un
        servicio que solo dice «sigo vivo» no deja esperando para siempre. Tras el primer trozo, el plazo pasa a ser el
        de entre trozos."""
        datos, hecho, entre = [], False, False
        while True:
            if self.trozos == 0 and primer_limite is not None:
                queda = primer_limite - time.monotonic()
                if queda <= 0:
                    raise _Red("no contesta a tiempo", tarde=True)
                if sock is not None:
                    sock.settimeout(queda)
            elif not entre and sock is not None:
                sock.settimeout(ENTRE_TROZOS)
                entre = True
            raw = resp.readline()
            if not raw:
                break
            linea = raw.decode("utf-8", "replace").rstrip("\r\n")
            if not linea:
                if datos:
                    self._datos(datos, final=True)
                    datos = []
                continue
            if linea.startswith(":") or not linea.startswith("data:"):
                continue
            carga = linea[5:][1:] if linea[5:6] == " " else linea[5:]
            if carga.strip() == "[DONE]":
                hecho = True
                break
            datos.append(carga)
            if self._datos(datos, final=False):
                datos = []
        if datos:
            self._datos(datos, final=True)
        self.cerrar()
        if not hecho and not self.fin:
            raise _Corte(self.texto, self.tokens, self.eventos)
        if not self.fin:      # «[DONE]» sin finish_reason: ha acabado bien
            self.fin = "stop"

    def _datos(self, datos, final):
        try:
            obj = _json.loads("\n".join(datos))
        except ValueError:
            return False if not final else True      # a medias: se espera al resto; al final, se tira
        self.objeto(obj)
        return True

    def entera(self, cuerpo):
        try:
            obj = _json.loads(cuerpo.decode("utf-8", "replace") or "null")
        except ValueError as e:
            raise _error_http(self.url, 502, b'{"error": "respuesta que no es JSON"}', None, self.clave) from e
        self.objeto(obj)
        self.cerrar()
        if not self.fin:
            self.fin = "stop"


def _proxy(esquema, host):
    """El proxy del sistema para ir a `host` (variables HTTPS_PROXY/HTTP_PROXY y NO_PROXY, como hace urllib y por tanto
    ai.py), o None: (equipo, puerto, cabeceras para el proxy)."""
    try:
        px = urllib.request.getproxies().get(esquema)
        if not px or urllib.request.proxy_bypass(host):
            return None
        q = urllib.parse.urlsplit(px if "://" in px else "http://" + px)
        if not q.hostname:
            return None
        cab = {}
        if q.username:
            cuenta = urllib.parse.unquote(q.username) + ":" + urllib.parse.unquote(q.password or "")
            cab["Proxy-Authorization"] = "Basic " + base64.b64encode(cuenta.encode("utf-8")).decode("ascii")
        return q.hostname, q.port or (443 if q.scheme == "https" else 80), cab
    except (ValueError, OSError):
        return None


def _hablar(url, cuerpo, cabeceras, clave, nativa, stream, primer_byte, cola, ctl):
    """En su propio hilo: una petición POST y su lectura. Deja en la cola ("trozo", t), ("fin", lector) o ("error", e).
    El hilo que llama hace de vigía: al cancelar, cierra el enchufe (`ctl["conn"].sock.shutdown`) y se va. Si el PC
    sale a internet por un proxy (HTTPS_PROXY…), va por él, como el motor de prácticas. La IA integrada (`nativa` =
    "ollama") va por http, solo a este mismo PC y NUNCA por un proxy (un proxy del centro no la ve y se llevaría las
    preguntas fuera)."""
    conn = lector = resp = None
    primer_limite = time.monotonic() + primer_byte
    try:
        p = urllib.parse.urlsplit(url)
        local = (p.hostname or "") in LOCALES
        ruta = p.path + ("?" + p.query if p.query else "")
        if nativa == "ollama":
            if p.scheme != "http" or not local:
                raise ai.Refused("la IA integrada solo habla dentro de este PC")
            conn = http.client.HTTPConnection(p.hostname, p.port or 80, timeout=primer_byte)
        elif p.scheme == "https":
            px = _proxy("https", p.hostname or "")
            if px:      # un túnel (CONNECT) a través del proxy; el cifrado sigue siendo de punta a punta
                conn = http.client.HTTPSConnection(px[0], px[1], timeout=primer_byte, context=ssl.create_default_context())
                conn.set_tunnel(p.hostname, p.port or 443, headers=px[2] or None)
            else:
                conn = http.client.HTTPSConnection(p.hostname, p.port or 443, timeout=primer_byte,
                                                   context=ssl.create_default_context())
        elif p.scheme == "http" and local and PERMITIR_HTTP_LOCAL:
            px = _proxy("http", p.hostname or "")
            if px:      # por http el proxy recibe la dirección entera
                conn = http.client.HTTPConnection(px[0], px[1], timeout=primer_byte)
                ruta = f"http://{p.netloc}{ruta}"
                cabeceras = {**cabeceras, **px[2]}
            else:
                conn = http.client.HTTPConnection(p.hostname, p.port or 80, timeout=primer_byte)
        else:
            raise ai.Refused("su dirección no empieza por https://")
        ctl["conn"] = conn
        try:
            conn.connect()
        except OSError as e:
            _registrar(f"conectar con {p.hostname}: {type(e).__name__}: {_tapar(e, clave)}")
            raise _Red(_texto_red(e), todo=True) from None
        # el enchufe se guarda aparte: si la respuesta no dice su largo y el servicio cierra al acabar (HTTP/1.0,
        # «Connection: close»), http.client se lo pasa a la respuesta y deja `conn.sock` en None; sin esto, el vigía no
        # podría cortarlo al pulsar «Parar» y el plazo entre trozos no se aplicaría
        ctl["sock"] = conn.sock
        if ctl.get("fuera"):
            return
        conn.request("POST", ruta, body=_json.dumps(cuerpo).encode("utf-8"), headers=cabeceras)
        resp = conn.getresponse()
        if 300 <= resp.status < 400:
            raise _error_http(url, resp.status, b'{"error": "redirige a otra parte (no se sigue)"}', resp.msg, clave)
        if resp.status >= 400:
            raise _error_http(url, resp.status, resp.read(20000), resp.msg, clave)
        lector = _Lector(nativa, cola, url, clave)
        sock = ctl["sock"]
        if stream and nativa == "ollama":
            lector.ndjson(resp, sock, primer_limite)
        elif stream and "event-stream" in (resp.getheader("Content-Type") or "").lower():
            lector.sse(resp, sock, primer_limite)
        else:      # sin SSE (o el servicio no lo ha hecho): un solo trozo
            if sock is not None:
                sock.settimeout(max(primer_byte, ENTRE_TROZOS))
            lector.entera(resp.read())
        cola.put(("fin", lector))
    except (http.client.IncompleteRead, ConnectionResetError, BrokenPipeError, http.client.RemoteDisconnected) as e:
        _registrar(f"cortada: {type(e).__name__}")
        cola.put(("error", _Corte(lector.texto, lector.tokens, lector.eventos) if lector
                  else _Red("se ha cortado la conexión")))
    except (TimeoutError, socket.timeout):
        cola.put(("error", _Corte(lector.texto, lector.tokens, lector.eventos) if lector and lector.trozos
                  else _Red("no contesta a tiempo", tarde=True)))
    except (http.client.HTTPException, OSError) as e:
        if not isinstance(e, urllib.error.HTTPError):
            _registrar(f"red: {type(e).__name__}: {_tapar(e, clave)}")
        cola.put(("error", e if isinstance(e, urllib.error.HTTPError) else _Red(_texto_red(e) if isinstance(e, OSError)
                                                                               else "ha fallado la conexión")))
    except Exception as e:  # noqa: BLE001  (_Red, _Corte, Refused, HTTPError…)
        cola.put(("error", e))
    finally:
        # la respuesta también: su lector guarda una referencia al enchufe y, sin cerrarla, la conexión seguiría abierta
        # (y el servicio, escribiendo una respuesta que ya nadie lee)
        for cosa in (resp, conn):
            if cosa is not None:
                try:
                    cosa.close()
                except Exception:  # noqa: BLE001
                    pass


def _pedir(url, cuerpo, cabeceras, clave, nativa, stream, primer_byte, al_trozo, cancelar, limite=None):
    """Una petición con la lectura en otro hilo y este de vigía: reparte los trozos y, si se marca `cancelar`, corta el
    enchufe y lanza Cancelado enseguida (antes de 1,5 s). `limite` (hora de time.time()): pasada, corta también y da lo
    que haya llegado como respuesta cortada (o, sin nada, «no contesta a tiempo»). Devuelve el lector o lanza el error
    de la petición."""
    cola, ctl, salido = queue.Queue(), {}, []
    hilo = threading.Thread(target=_hablar, args=(url, cuerpo, cabeceras, clave, nativa, stream, primer_byte, cola, ctl),
                            daemon=True)
    hilo.start()

    def cortar():
        ctl["fuera"] = True
        sock = ctl.get("sock") or getattr(ctl.get("conn"), "sock", None)
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
    while True:
        try:
            tipo, valor = cola.get(timeout=0.1)
        except queue.Empty:
            tipo = None
        if cancelar is not None and cancelar.is_set():
            cortar()
            raise Cancelado()
        if tipo == "trozo":
            salido.append(valor)
            if al_trozo is not None:
                al_trozo(valor)
        elif tipo == "fin":
            return valor
        elif tipo == "error":
            raise valor
        if limite is not None and time.time() >= limite:
            cortar()
            if salido:
                raise _Corte("".join(salido), eventos=len(salido))
            raise _Red("no contesta a tiempo", apartar=False)


# ---------------------------------------------------------------- una consulta a un modelo

def _cuerpo(s, modelo, papel, mensajes, sistema, json_mode, imagen, max_tokens, quitar):
    """(url, cuerpo, cabeceras, nativa, stream) de la petición, sin los campos de `quitar`."""
    serv, conf = s["_s"], PAPEL[papel]
    base = s["url"].rstrip("/")
    if serv == "local":
        return _cuerpo_local(s, modelo, conf, mensajes, sistema, json_mode, max_tokens, quitar)
    if imagen:      # sin stream, por la capa compatible con OpenAI (la de ai.py)
        b, mime = imagen
        url_img = "data:" + mime + ";base64," + base64.b64encode(b).decode("ascii")
        msgs = ([{"role": "system", "content": sistema}] if sistema else []) + mensajes[:-1] + [{"role": "user", "content": [
            {"type": "text", "text": mensajes[-1]["content"]}, {"type": "image_url", "image_url": {"url": url_img}}]}]
        cuerpo = {"model": modelo, "messages": msgs, "temperature": conf["temperatura"],
                  "max_tokens": max_tokens + 2000 if serv == "gemini" else max_tokens}
        return base + "/chat/completions", cuerpo, {"Authorization": "Bearer " + s["key"]}, False, False
    if serv == "nvidia":
        msgs = ([{"role": "system", "content": sistema}] if sistema else []) + mensajes
        cuerpo = {"model": modelo, "messages": msgs, "max_tokens": max_tokens, "temperature": conf["temperatura"],
                  "top_p": 0.95, "stream": True, "stream_options": {"include_usage": True},
                  "chat_template_kwargs": {"enable_thinking": False}}
        if "stream" in quitar:
            quitar = quitar | {"stream_options"}
        for campo in quitar:
            cuerpo.pop(campo, None)
        return (base + "/chat/completions", cuerpo, {"Authorization": "Bearer " + s["key"]}, False,
                cuerpo.get("stream") is True)
    # Gemini por su API nativa: la dirección del archivo de claves es la de su capa OpenAI (…/v1beta/openai)
    base = re.sub(r"/openai$", "", base)
    contents = [{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]} for m in mensajes]
    gen = {"maxOutputTokens": max_tokens + 2000, "temperature": conf["temperatura"],
           "thinkingConfig": {"thinkingLevel": conf["pensar"]}}
    if json_mode:
        gen["responseMimeType"] = "application/json"
    for campo in ("thinkingConfig", "responseMimeType"):
        if campo in quitar:
            gen.pop(campo, None)
    cuerpo = {"contents": contents, "generationConfig": gen}
    if sistema:
        if "systemInstruction" in quitar:      # sin él, las instrucciones van delante del primer mensaje del alumno
            primero = contents[0] if contents and contents[0]["role"] == "user" else None
            if primero:
                primero["parts"][0]["text"] = "INSTRUCCIONES:\n" + sistema + "\n\n" + primero["parts"][0]["text"]
            else:
                contents.insert(0, {"role": "user", "parts": [{"text": "INSTRUCCIONES:\n" + sistema}]})
        else:
            cuerpo = {"systemInstruction": {"parts": [{"text": sistema}]}, **cuerpo}
    stream = "stream" not in quitar
    ruta = f"/models/{modelo}:streamGenerateContent?alt=sse" if stream else f"/models/{modelo}:generateContent"
    return base + ruta, cuerpo, {"x-goog-api-key": s["key"]}, True, stream


def _cuerpo_local(s, modelo, conf, mensajes, sistema, json_mode, max_tokens, quitar):
    """La petición a la IA integrada por la vía nativa de Ollama (`/api/chat`): sin pensar en voz alta, con las opciones
    de este PC (contexto, y procesador e hilos si no hay gráfica NVIDIA), lo que se queda cargada y, si el papel pide
    JSON, `format: json`. Sin clave ni `Authorization`. `num_predict` nunca pasa de lo que queda de contexto
    (`s["_queda"]`). La dirección es la que ha dado `ia_local.asegurar` (`s["_base"]`), nunca la del archivo."""
    msgs = ([{"role": "system", "content": sistema}] if sistema else []) + mensajes
    opciones = dict(s.get("_opciones") or ia_local.opciones())
    num_predict = int(max_tokens)
    if s.get("_queda"):
        num_predict = max(1, min(num_predict, int(s["_queda"])))
    cuerpo = {"model": modelo, "messages": msgs, "stream": True, "think": False,
              "keep_alive": s.get("_mantener") or ia_local.mantener(),
              "options": {**opciones, "num_predict": num_predict, "temperature": conf["temperatura"]}}
    if json_mode:
        cuerpo["format"] = "json"
    for campo in quitar:
        cuerpo.pop(campo, None)
    base = str(s.get("_base") or ia_local.direccion()).rstrip("/")
    return base + "/api/chat", cuerpo, {}, "ollama", True


def _nombrado(texto, cuerpo, url, quitar, campos=CAMPOS):
    """El campo opcional que nombra un 400 (y que de verdad se ha mandado), o None."""
    mandado = _json.dumps(cuerpo).lower() + " " + url.lower()
    for campo, palabras in campos:
        if campo in quitar or campo.lower() not in mandado:
            continue
        for p in palabras:
            if (p.search(texto) if hasattr(p, "search") else p in texto):
                return campo
    return None


def _intentar(s, modelo, papel, mensajes, sistema, json_mode, imagen, max_tokens, al_trozo, cancelar, ctx):
    """Una consulta a un modelo, con sus repeticiones: sin el campo opcional que un 400 nombre (recordado por dirección y
    modelo) y, si llega vacía y cortada por tamaño, una vez más con el doble de tokens. Cada petición suma 1 al
    contador de ai.py (las de la IA integrada no: no gasta nada). Devuelve el lector."""
    clave_sin = (s["url"], modelo)
    local = s["_s"] == "local"
    # (RONDA 2, E: el plazo corto del primer intento, si lo ha puesto `_conversar`, vale solo para esta petición)
    primer_byte = ctx.pop("primer_byte_corto", None) or s.get("_primer_byte") or PAPEL[papel]["primer_byte"]
    doble = False
    while True:
        quitar = set(_sin.get(clave_sin, ()))
        url, cuerpo, cab, nativa, stream = _cuerpo(s, modelo, papel, mensajes, sistema, json_mode, imagen, max_tokens, quitar)
        acepta = "application/x-ndjson" if local else "text/event-stream" if stream else "application/json"
        cab = {"Content-Type": "application/json", "Accept": acepta, **cab}
        if not local:
            ai._count(modelo)
            ctx["consultas"] += 1
        try:
            lector = _pedir(url, cuerpo, cab, s["key"], nativa, stream, primer_byte, al_trozo, cancelar,
                            ctx.get("limite_local" if local else "limite"))
        except urllib.error.HTTPError as e:
            texto = ai._err_text(e)
            campo = _nombrado(texto, cuerpo, url, quitar, CAMPOS_LOCAL if local else CAMPOS) if e.code == 400 and not any(
                w in texto for w in ai._NOT_PARAM) else None
            if campo is None:
                raise
            with _lock:
                _sin.setdefault(clave_sin, set()).add(campo)
            continue
        fin = lector.fin.lower()
        if not lector.texto.strip():
            if not doble and fin in ("length", "max_tokens"):
                doble, max_tokens = True, max_tokens * 2
                continue
            if fin in FIN_BLOQUEO:      # el filtro del servicio no deja contestar: no es la red
                raise _Bloqueo(lector.fin)
            if fin not in ("length", "max_tokens"):      # ha acabado «bien» pero sin decir nada
                raise _Vacia()
        return lector


# ---------------------------------------------------------------- la IA integrada: que quepa, que esté en marcha

def tokens_estimados(mensajes, sistema: str = "") -> int:
    """Lo que ocuparía la entrada en el contexto de la IA integrada, contado por lo alto (3 letras por token): mejor
    pasar al siguiente motor que mandarle algo que no le cabe y que corte el principio sin avisar."""
    letras = len(str(sistema or "")) + sum(len(str((m or {}).get("content") or "")) for m in mensajes or ())
    return math.ceil(letras / LETRAS_POR_TOKEN)


def _contexto_local(opciones=None):
    try:
        return int((opciones if opciones is not None else ia_local.opciones()).get("num_ctx") or 0)
    except Exception:  # noqa: BLE001
        return 0


def cabe_en_ia_integrada(mensajes, sistema: str = "") -> bool:
    """¿Cabe esta petición en la IA integrada (dejando sitio para la respuesta)? Para quien prepara la petición (el
    agente puede recortar el historial antes); si no cabe, `conversar` se la salta y sigue con otro motor."""
    return tokens_estimados(mensajes, sistema) <= _contexto_local() - MARGEN_LOCAL


def _cabe_local(sistema, mensajes, opciones):
    """Lo que queda de contexto para la respuesta, o _Local("largo") si la entrada no deja ni MARGEN_LOCAL."""
    contexto = _contexto_local(opciones)
    entrada = tokens_estimados(mensajes, sistema)
    if entrada > contexto - MARGEN_LOCAL:
        raise _Local("largo", TEXTO_LOCAL_LARGO)
    return contexto - entrada


def _asegurar_local(cancelar, ctx):
    """La IA integrada en marcha y con el modelo cargado (`ia_local.asegurar`). Esta espera no cuenta contra el primer
    byte; en el chat tampoco gasta el tope de la llamada (como esperar turno), y en «Probar» sí (allí el tope es todo).
    Sus fallos pasan a `_Local` con el texto de `ia_local` tal cual; su Cancelado es el del alumno."""
    t0 = time.time()
    plazo = max(1.0, ctx["limite_local"] - t0) if ctx.get("arranque_cuenta") else 300
    try:
        return ia_local.asegurar(cancelar=cancelar.is_set if cancelar is not None else None, plazo=plazo)
    except ia_local.Cancelado:
        raise Cancelado() from None
    except ia_local.NoInstalada as e:
        raise _Local("sin_instalar", e.texto) from None
    except ia_local.SinMemoria as e:
        raise _Local("memoria", e.texto) from None
    except ia_local.ErrorIA as e:      # NoArranca (u otro fallo suyo con texto para el alumno)
        raise _Local("no_arranca", e.texto) from None
    except Exception as e:  # noqa: BLE001  (un fallo inesperado no rompe el chat: se sigue con otro motor)
        _registrar(f"IA integrada al ponerla en marcha: {type(e).__name__}: {e}")
        raise _Local("no_arranca", ia_local.TXT_NO_ARRANCA) from None
    finally:
        if not ctx.get("arranque_cuenta"):
            espera = time.time() - t0
            ctx["limite"] += espera
            ctx["limite_local"] += espera


def _preparar_local(s, sistema, mensajes, cancelar, ctx):
    """Antes de preguntar a la IA integrada: ¿cabe? (antes de arrancar nada), ponerla en marcha, y ¿sigue cabiendo con
    las opciones de la carga de verdad? (si la gráfica estaba llena, va al procesador, con menos contexto). Devuelve el
    servicio con la dirección, las opciones, lo que queda de contexto y el plazo del primer byte de dónde va."""
    _cabe_local(sistema, mensajes, ia_local.opciones())
    base = _asegurar_local(cancelar, ctx)
    opciones = dict(ia_local.opciones())
    queda = _cabe_local(sistema, mensajes, opciones)
    donde = str((ia_local.estado() or {}).get("donde") or "procesador")
    return {**s, "_base": base, "_opciones": opciones, "_mantener": ia_local.mantener(), "_queda": queda,
            "_primer_byte": PRIMER_BYTE_LOCAL.get(donde, PRIMER_BYTE_LOCAL["procesador"])}


def _intentar_local(s, modelo, papel, mensajes, sistema, json_mode, max_tokens, al_trozo, cancelar, ctx):
    """Una consulta a la IA integrada. Si su conexión se rehúsa o la respuesta se corta sin dar nada (el proceso se ha
    ido), se pone en marcha otra vez y se repite UNA vez; si sigue igual, el error sube (y `_conversar` la aparta un
    minuto). Una respuesta cortada con texto ya enseñado no se repite: lo enseñado se queda."""
    for vez in (1, 2):
        sl = _preparar_local(s, sistema, mensajes, cancelar, ctx)
        ctx["t0"] = time.time()      # el tiempo apuntado es el de contestar, sin el de ponerla en marcha
        try:
            return _intentar(sl, modelo, papel, mensajes, sistema, json_mode, None, max_tokens, al_trozo, cancelar, ctx)
        except _Red as e:
            if not e.todo or vez == 2:
                raise
            _registrar("IA integrada: conexión rehusada; se pone en marcha otra vez")
        except _Corte as e:
            if e.texto or e.eventos or vez == 2:
                raise
            _registrar("IA integrada: respuesta cortada sin dar nada; se pone en marcha otra vez")
    raise AssertionError("no se llega aquí")


def _tratar_http_local(s, modelo, e):
    """Un error HTTP de la IA integrada: 404 = falta el modelo; 503 = ocupada con otras consultas; uno que hable de
    memoria = no cabe ahora; cualquier otro = error suyo. Nada la aparta más de un minuto. (motivo, hasta, por qué)."""
    now, dicho = time.time(), ai._err_text(e).lower()
    if e.code == 404:
        motivo = "sin_instalar"
    elif e.code == 503:
        motivo = "ocupada"
    elif "memory" in dicho or "memoria" in dicho:
        motivo = "memoria"
    else:
        motivo = "servicio"
    por_que = POR_QUE_LOCAL[motivo]
    if motivo in ("sin_instalar", "servicio"):
        _apartar(s, modelo, motivo, now + APARTAR["local"], por_que, todo=True)
    return motivo, now + APARTAR["local"], por_que


# ---------------------------------------------------------------- el repartidor

def _porque(s, e):
    """El motivo de `ai._why` en llano: sin «(respuesta 401)», y «respuesta 400/500» como «error del servicio»."""
    texto = ai._why({**s, "name": NOMBRES[s["_s"]]}, e)
    texto = re.sub(r"\s*\(respuesta \d{3}\)", "", texto)
    return re.sub(r": respuesta \d{3}$", ": error del servicio", texto)


def _tratar_http(s, modelo, e):
    """Aparta lo que toque según el error del servicio. Devuelve (motivo, hasta, por qué)."""
    if s["_s"] == "local":
        return _tratar_http_local(s, modelo, e)
    now, code, name = time.time(), e.code, NOMBRES[s["_s"]]
    dicho = ai._err_text(e)
    if 300 <= code < 400:
        por_que = f"{name}: su dirección redirige a otra parte (no la sigo)"
        _apartar(s, modelo, "servicio", now + APARTAR["red"], por_que, todo=True)
        return "servicio", now + APARTAR["red"], por_que
    if code == 429:
        wait, dia = ai._quota(e)
        if s["_s"] == "nvidia":      # NVIDIA no tiene cupo «del día»: está saturado; se vuelve a probar a los 15 min
            motivo, hasta = "minuto", now + APARTAR["nvidia_429"]
            por_que = POR_QUE_NVIDIA_429.format(a=name)
        else:
            motivo, hasta = ("dia", ai._next_reset(now)) if dia else ("minuto", now + max(MIN_MINUTO, wait))
            por_que = (f"{name}: cupo de hoy agotado (se renueva a las 09:00)" if motivo == "dia"
                       else f"{name}: cupo gratuito agotado por ahora")
        # NVIDIA cuenta el cupo por clave, no por modelo: se aparta el servicio entero (probar otro modelo suyo solo
        # gastaría otra petición y otro 429). Gemini lo cuenta por modelo: se aparta solo ese.
        _apartar(s, modelo, motivo, hasta, por_que, todo=s["_s"] == "nvidia")
        return motivo, hasta, por_que
    if code == 404:
        por_que = f"{name}: el modelo {modelo} no está disponible para tu cuenta"
        _apartar(s, modelo, "404", now + APARTAR["404"], por_que)
        return "404", now + APARTAR["404"], por_que
    por_que = _porque(s, e)
    if code in (401, 403) and not _de_la_clave(code, dicho):
        # un 401/403 que no es la respuesta de la API (una página HTML de un cortafuegos, un 403 sin decir de qué):
        # no se deja el servicio fuera 30 días por eso, como cualquier otro error del servicio
        por_que = f"{name}: error del servicio"
        _apartar(s, modelo, "servicio", now + APARTAR["servicio"], por_que, todo=True)
        return "servicio", now + APARTAR["servicio"], por_que
    if code in (401, 403) or (code == 400 and any(w in dicho for w in ai._NOT_PARAM)):
        # fuera hasta que cambie la clave; al alumno se le dice si es la clave, verificar el móvil o el país
        detalle = "verificar" if "verif" in dicho else "pais" if (
            "location is not supported" in dicho or "failed_precondition" in dicho) else ""
        _apartar(s, modelo, "clave", now + APARTAR["clave"], por_que, todo=True, detalle=detalle)
        return detalle or "clave", now + APARTAR["clave"], por_que
    _apartar(s, modelo, "servicio", now + APARTAR["servicio"], por_que)
    return "servicio", now + APARTAR["servicio"], por_que


# Palabras de un 403 de la API que de verdad hablan de la clave o de la cuenta (Gemini: PERMISSION_DENIED, API key,
# SERVICE_DISABLED, verificar…; NVIDIA: «Authorization failed», «Forbidden»).
CLAVE_403 = ("permission", "api key", "api_key", "apikey", "key", "auth", "forbidden", "denied", "verif", "location",
             "precondition", "disabled", "billing", "free_tier", "credential", "unregistered")


def _de_la_clave(code, dicho):
    """¿Este 401/403 lo ha dicho la API (cuerpo JSON) y habla de la clave o la cuenta? Una página HTML no cuenta. (Se
    mira cómo empieza: `ai._err_text` guarda solo los 2000 primeros caracteres y un JSON largo quedaría a medias.)"""
    if not (dicho or "").lstrip().startswith(("{", "[")):
        return False
    return code == 401 or any(w in dicho for w in CLAVE_403)


def _validar(mensajes):
    if not isinstance(mensajes, (list, tuple)) or not mensajes:
        raise ValueError("no hay mensajes")
    out = []
    for m in mensajes:
        if not isinstance(m, dict) or m.get("role") not in ("user", "assistant"):
            raise ValueError("cada mensaje es {'role': 'user'|'assistant', 'content': texto}")
        out.append({"role": m["role"], "content": str(m.get("content") or "")})
    if out[-1]["role"] != "user":
        raise ValueError("el último mensaje tiene que ser del alumno (role «user»)")
    return out


def _dormir(segundos, cancelar):
    if segundos <= 0:
        return
    if cancelar is not None:
        if cancelar.wait(segundos):
            raise Cancelado()
    else:
        time.sleep(segundos)


def _imagenes_vedadas():
    """¿Está puesto `ai.NO_IMAGES`? Se mira en sys.modules (el módulo que haya cargado la app), sin cargar nada."""
    marca = getattr(sys.modules.get("ai"), "NO_IMAGES", None)
    try:
        return bool(marca is not None and marca.is_set())
    except Exception:  # noqa: BLE001  (si no se puede saber, ninguna imagen sale: es lo seguro)
        return True


def conversar(mensajes: list, papel: str, sistema: str = "", *, json: bool = False,
              imagen: tuple | None = None,
              al_trozo: Callable[[str], None] | None = None,
              al_aviso: Callable[[str, str, int], None] | None = None,
              cancelar: threading.Event | None = None,
              max_tokens: int | None = None,
              solo: str | None = None,
              foto=None,
              seguir: Callable[[], bool] | None = None) -> Respuesta:
    """Una respuesta del primer motor que pueda darla para ese papel (CONTRATOS §A).

    `al_trozo` recibe solo el texto nuevo, según llega. `al_aviso(texto, clase, segundos)`: "cambio" (una vez por motivo
    y día, al pasar a OTRO servicio) y "espera" (antes de esperar a que se libere el cupo del minuto). Lanza SinMotor,
    Cancelado o ValueError (papel desconocido, mensajes vacíos, imagen demasiado grande).

    `foto` (vista): una `pc_base.FotoVentana`, la foto de UNA ventana del ordenador que la persona ha dejado ver. Va solo
    al motor que dice la foto, una sola vez y sin plan B (`_conversar_foto`). No se puede juntar con `imagen`. `seguir`
    (solo con `foto`): se mira otra vez justo antes de mandarla (tras esperar el cupo); si da False, no sale."""
    if papel not in PAPELES:
        raise ValueError(f"papel desconocido: {papel}")
    if solo is not None and solo not in SERVICIOS:
        raise ValueError(f"servicio desconocido: {solo}")
    if foto is not None and imagen is not None:
        raise ValueError("foto e imagen no van juntas")
    mensajes = _validar(mensajes)
    if foto is not None:
        return _conversar_foto(mensajes, papel, sistema, json, foto, al_trozo, cancelar, max_tokens, seguir)
    if imagen is not None and imagen[0] and _imagenes_vedadas():
        raise SinMotor(TEXTO_IMAGEN_BLOQUEADA, motivo="imagen_bloqueada")
    if imagen is not None:
        if len(imagen[0]) > IMAGEN_MAX:
            raise ValueError(TEXTO_IMAGEN_GRANDE)
        imagen = (bytes(imagen[0]), str(imagen[1] or "image/png"))
    return _conversar(mensajes, papel, sistema, json, imagen, al_trozo, al_aviso, cancelar, max_tokens, solo)


def _vista_encendida():
    """(RONDA 2, G) ¿Está encendido «mirar una ventana»? Lo decide SOLO pc_base.vista_encendida() (se mira en
    sys.modules: motores no importa las piezas); si no está cargado o no se sabe, apagado."""
    try:
        return getattr(sys.modules.get("pc_base"), "vista_encendida", lambda: False)() is True
    except Exception:  # noqa: BLE001
        return False


def _clase_foto():
    """La clase FotoVentana de pc_base, si está cargado (se mira en sys.modules: motores no importa las piezas)."""
    return getattr(sys.modules.get("pc_base"), "FotoVentana", None)


def _modelos_foto(s, papel, data):
    """Los modelos de ese servicio que ven imágenes para ese papel, en orden (los del papel y luego los de reserva)."""
    serv = s["_s"]
    lista = modelos(serv, papel, True, data=data) + modelos(serv, papel, True, reserva=True, data=data)
    return [m for m in _limpia(lista) if _ve(serv, m)]


def _conversar_foto(mensajes, papel, sistema, json_mode, foto, al_trozo, cancelar, max_tokens, seguir=None):
    """(vista) La consulta con la foto de una ventana. Solo el motor de la foto, el primer modelo suyo que ve y no está
    apartado, UNA petición (sin repetir: la foto se gasta al sacarla) y, pase lo que pase, la foto se tira. Cualquier
    error (SinMotor, Cancelado, uno de red…) lleva `foto_salida`: True si la foto ya había salido hacia el motor (el
    error es de después), para que la persona lo vea en el panel."""
    imagen = datos = None
    salida = False
    try:
        if not _vista_encendida():
            # (RONDA 2, G: apagado hasta probarlo de verdad: ni configuración, ni cupos, ni red)
            raise SinMotor(TEXTO_IMAGEN_BLOQUEADA, motivo="imagen_bloqueada")
        # EXCEPCIÓN DE LA BARRERA DE IMÁGENES (vista): el único camino por el que sale una imagen del ordenador. No mira
        # `_imagenes_vedadas()` (esa marca la pone la propia captura de la pieza): lo que cubre, y todo lo demás, lo
        # comprueba `foto.vale(servicio)` justo antes de montar la petición (de verdad, sellada, sin usar, de este
        # motor, reciente y con la pantalla nuestra). Nada de esto se mira en el camino de `imagen`, que sigue cerrado.
        clase = _clase_foto()
        if clase is None or type(foto) is not clase:
            raise SinMotor(TEXTO_IMAGEN_BLOQUEADA, motivo="imagen_bloqueada")
        servicio = foto.motor
        if servicio not in SERVICIOS or servicio == "local":
            raise SinMotor(TEXTO_IMAGEN_BLOQUEADA, motivo="imagen_bloqueada")
        data = _conf()
        if data.get("_roto"):
            raise SinMotor(TEXTO_ROTO)
        s = _servicio(servicio, data)
        if not (s.get("on") and _tiene_motor(s)):
            raise SinMotor(TEXTO_IMAGEN, motivo="sin_vision")
        cupos = _leer_cupos()
        candidatos_ = [m for m in _modelos_foto(s, papel, data) if not _apartado(s, m, cupos)]
        if not candidatos_:
            raise SinMotor(TEXTO_IMAGEN, motivo="sin_vision")
        modelo = candidatos_[0]
        if _simulado(servicio):
            raise SinMotor(_corto(servicio, "dia"), motivo="dia")
        pres = _presupuesto(s, papel)
        if pres:
            raise SinMotor(pres[1], motivo=pres[0])
        espera = _turno(s)
        _dormir(espera, cancelar)
        if cancelar is not None and cancelar.is_set():
            raise Cancelado()
        if seguir is not None:          # (la espera del cupo puede ser larga: el interruptor se mira otra vez aquí)
            try:
                sigue = seguir() is True
            except Exception:  # noqa: BLE001  (si no se sabe, no)
                sigue = False
            if not sigue:
                raise SinMotor("interruptor apagado: la foto no ha salido", motivo="imagen_bloqueada")
        if not foto.vale(servicio):
            raise SinMotor(TEXTO_IMAGEN_BLOQUEADA, motivo="imagen_bloqueada")
        datos = foto.sacar()
        salida = True
        if not isinstance(datos, (bytes, bytearray)) or not datos or len(datos) > IMAGEN_MAX:
            raise SinMotor(TEXTO_IMAGEN_BLOQUEADA, motivo="imagen_bloqueada")
        imagen = (bytes(datos), str(foto.mime or "image/jpeg"))
        inicio = t0 = time.time()
        ctx = {"consultas": 0, "limite": inicio + PAPEL[papel]["tope"]}
        mt = int(max_tokens or PAPEL[papel]["max_tokens"])
        try:
            lector = _una_peticion(s, modelo, papel, mensajes, sistema, json_mode, imagen, mt, al_trozo, cancelar, ctx)
        except urllib.error.HTTPError as e:
            motivo, _hasta, por_que = _tratar_http(s, modelo, e)
            raise SinMotor(por_que, motivo=motivo) from None
        except ai.Refused as e:
            raise SinMotor(f"{NOMBRES[servicio]}: {e}", motivo="https") from None
        except _Red as e:
            raise SinMotor(f"{NOMBRES[servicio]}: {e}", motivo="red") from None
        except _Bloqueo:
            raise SinMotor(TEXTO_BLOQUEO.format(a=NOMBRES[servicio]), motivo="bloqueo") from None
        except _Vacia:
            raise SinMotor(f"{NOMBRES[servicio]}: ha contestado en blanco", motivo="vacia") from None
        except _Corte as e:
            if not e.texto:
                raise SinMotor(f"{NOMBRES[servicio]}: se ha cortado la respuesta", motivo="red") from None
            lector = e
            lector.fin = "corte"
        return _exito(s, modelo, papel, lector, inicio, t0, ctx, {}, None, [s])
    except BaseException as e:
        try:
            e.foto_salida = salida
        except Exception:  # noqa: BLE001  (una excepción que no deja apuntar nada)
            pass
        raise
    finally:
        try:
            foto.tirar()
        except Exception:  # noqa: BLE001
            pass
        del datos, imagen


def _una_peticion(s, modelo, papel, mensajes, sistema, json_mode, imagen, max_tokens, al_trozo, cancelar, ctx):
    """(vista) Una sola petición con la foto: sin quitar campos ni volver a pedir con más tokens (la foto no se manda
    dos veces). Suma 1 al contador de ai.py, como cualquier consulta con clave."""
    url, cuerpo, cab, nativa, stream = _cuerpo(s, modelo, papel, mensajes, sistema, json_mode, imagen, max_tokens, set())
    cab = {"Content-Type": "application/json", "Accept": "text/event-stream" if stream else "application/json", **cab}
    ai._count(modelo)
    ctx["consultas"] += 1
    try:
        lector = _pedir(url, cuerpo, cab, s["key"], nativa, stream, s.get("_primer_byte") or PAPEL[papel]["primer_byte"],
                        al_trozo, cancelar, ctx.get("limite"))
    finally:
        cuerpo = None
    fin = str(getattr(lector, "fin", "") or "").lower()
    if not str(getattr(lector, "texto", "") or "").strip():
        if fin in FIN_BLOQUEO:
            raise _Bloqueo(lector.fin)
        raise _Vacia()
    return lector


def motor_vision():
    """(vista) El motor que vería la foto de una ventana, sin llamar a nadie: el primero de `candidatos("charla",
    imagen=True)` que no es la IA integrada, tiene clave y ve imágenes. {"servicio", "nombre", "modelo"} o None.
    (RONDA 2, G) Con «mirar» apagado, None sin leer la configuración."""
    if not _vista_encendida():
        return None
    try:
        lista = candidatos("charla", imagen=True)
        data = _conf()
    except Exception:  # noqa: BLE001  (si no se sabe, no hay visión)
        return None
    for c in lista:
        serv, modelo = c.get("servicio"), str(c.get("modelo") or "")
        if serv == "local" or serv not in SERVICIOS:
            continue
        if not _servicio(serv, data).get("key") or not _ve(serv, modelo):
            continue
        return {"servicio": serv, "nombre": NOMBRES[serv], "modelo": modelo}
    return None


def _conversar(mensajes, papel, sistema, json_mode, imagen, al_trozo, al_aviso, cancelar, max_tokens, solo,
               forzar=False, uno=False, tope=None):
    """El repartidor. `forzar` (Probar): no mira lo apartado ni lo encendido; `uno`: solo el primer modelo; `tope`:
    segundos que puede durar la llamada (por defecto, los del papel; la IA integrada, TOPE_LOCAL veces eso), sin contar
    las esperas por el cupo del minuto ni la de poner en marcha la IA integrada.

    Primero prueba los modelos del papel de todos los servicios (preferido primero) y, si ninguno contesta, los de
    último recurso (`_reserva`): para los papeles listos, los rápidos; así, con el cupo del día de los listos agotado,
    contesta un modelo más pequeño en vez de nadie. La IA integrada va la última (salvo que sea la preferida)."""
    inicio = time.time()
    max_tokens = int(max_tokens or PAPEL[papel]["max_tokens"])
    data = _conf()
    if data.get("_roto"):      # no se le dice «no tienes ninguna clave» a quien sí las tiene en un archivo mal escrito
        err = SinMotor(TEXTO_ROTO)
        err.motivos = {serv: ("roto", TEXTO_ROTO) for serv in ([solo] if solo else SERVICIOS)}
        raise err
    todos = [_servicio(serv, data) for serv in ([solo] if solo else _orden(data))]
    con_clave = [s for s in todos if _tiene_motor(s)]      # (con clave; la IA integrada, instalada)
    if not con_clave:
        raise SinMotor(TEXTO_SIN_CLAVES, sin_claves=True, motivo="sin_claves")
    servs = [s for s in con_clave if s.get("on") or forzar]
    porque = {s["_s"]: ("apagado", _texto_apagado(s["_s"])) for s in con_clave if s not in servs}
    fases = [[(s, m) for s in servs for m in modelos(s["_s"], papel, bool(imagen), data=data)],
             [(s, m) for s in servs for m in modelos(s["_s"], papel, bool(imagen), reserva=True, data=data)], []]
    if todos[0]["_s"] != "local":      # la IA integrada, si no es la preferida, después de TODO lo demás
        fases[2] = [(s, m) for s, m in fases[0] if s["_s"] == "local"]
        fases[0] = [(s, m) for s, m in fases[0] if s["_s"] != "local"]
    if uno:
        fases = [(fases[0] + fases[1] + fases[2])[:1], [], []]
    if imagen and not any(fases) and servs:
        raise SinMotor(TEXTO_IMAGEN, motivo="imagen")
    ctx = {"consultas": 0, "limite": inicio + (tope or PAPEL[papel]["tope"]),
           "limite_local": inicio + (tope or TOPE_LOCAL * PAPEL[papel]["tope"]), "arranque_cuenta": bool(tope)}
    esperas, reserva, bloqueo, tarde = 0, None, None, False
    # servicios fuera para el resto de la llamada → (motivo, hasta): la clave, https, sin presupuesto, el filtro, el 429
    # de NVIDIA (que cuenta como «minuto»: no impide esperar a que se libere otro)…
    fuera = {}
    # (RONDA 2, E) los que no han dado ni un trozo en el plazo CORTO: [(s, modelo, por_que)]. Se apartan cinco minutos
    # para toda la app solo si luego contesta OTRO; si no contesta nadie, se les vuelve a probar con el plazo normal
    tarde_en = []

    def anotar(serv, motivo, texto):
        if serv not in porque or porque[serv][0] in ("404", "apagado"):
            porque[serv] = (motivo, texto)

    def dormir(segundos):
        t = time.time()
        _dormir(segundos, cancelar)
        ctx["limite"] += time.time() - t      # las esperas por el cupo no gastan el tope de la llamada
        ctx["limite_local"] += time.time() - t

    def limite(serv):
        return ctx["limite_local" if serv == "local" else "limite"]

    for lista in fases:
        while lista and not tarde:
            minutos, otros = [], 0      # lo apartado por el minuto (hasta cuándo); lo descartado por otras cosas
            pasado = False              # alguno se ha quedado sin tiempo (la IA integrada tiene más)
            cupos = _leer_cupos()
            for s, modelo in lista:
                if cancelar is not None and cancelar.is_set():
                    raise Cancelado()
                serv = s["_s"]
                if time.time() >= limite(serv):
                    pasado = True
                    otros += 1
                    continue
                if serv in fuera:
                    if fuera[serv][0] == "minuto":
                        minutos.append(fuera[serv][1])
                    else:
                        otros += 1
                    continue
                if serv != "local" and _simulado(serv):
                    anotar(serv, "dia" if serv == "gemini" else "minuto",
                           f"{NOMBRES[serv]}: cupo de hoy agotado (se renueva a las 09:00)" if serv == "gemini"
                           else POR_QUE_NVIDIA_429.format(a=NOMBRES[serv]))
                    otros += 1
                    continue
                ap = None if forzar else _apartado(s, modelo, cupos)
                if ap:
                    anotar(serv, ap.get("motivo", "servicio"), ap.get("por_que") or f"{NOMBRES[serv]}: no disponible ahora")
                    if ap.get("motivo") == "minuto":
                        minutos.append(ap["hasta"])
                    else:
                        otros += 1
                    continue
                pres = _presupuesto(s, papel)
                if pres:
                    reserva = reserva or pres
                    anotar(serv, pres[0], pres[1])
                    fuera[serv] = (pres[0], 0)
                    otros += 1
                    continue
                espera = _turno(s)
                if espera >= 5 and al_aviso is not None:
                    al_aviso(TEXTO_ESPERA.format(n=math.ceil(espera)), "espera", math.ceil(espera))
                dormir(espera)
                t0 = time.time()
                ctx.pop("t0", None)
                ctx.pop("primer_byte_corto", None)
                if serv != "local" and ctx["consultas"] == 0 and not forzar and _otro_listo(serv, fases, fuera, cupos,
                                                                                          papel):
                    ctx["primer_byte_corto"] = PRIMER_BYTE_CORTO[papel]      # (RONDA 2, E: el primer intento, corto)
                try:
                    if serv == "local":
                        lector = _intentar_local(s, modelo, papel, mensajes, sistema, json_mode, max_tokens, al_trozo,
                                                 cancelar, ctx)
                    else:
                        lector = _intentar(s, modelo, papel, mensajes, sistema, json_mode, imagen, max_tokens, al_trozo,
                                           cancelar, ctx)
                except _Local as e:      # la IA integrada no puede con esta petición: se sigue con el siguiente
                    anotar(serv, e.motivo, e.texto.rstrip("."))
                    fuera[serv] = (e.motivo, 0)
                    otros += 1
                    continue
                except urllib.error.HTTPError as e:
                    motivo, hasta, por_que = _tratar_http(s, modelo, e)
                    anotar(serv, motivo, por_que)
                    if motivo == "minuto":
                        minutos.append(hasta)
                    else:
                        otros += 1
                    if motivo in ("clave", "verificar", "pais") or 300 <= e.code < 400 or e.code in (401, 403) or (
                            e.code == 429 and serv == "nvidia") or serv == "local":
                        fuera[serv] = (motivo, hasta)
                    continue
                except ai.Refused as e:
                    anotar(serv, "https", f"{NOMBRES[serv]}: {e}")
                    fuera[serv] = ("https", 0)
                    otros += 1
                    continue
                except _Red as e:
                    por_que = POR_QUE_LOCAL["red"] if serv == "local" else f"{NOMBRES[serv]}: {e}"
                    if e.tarde and serv != "local" and not forzar and _otro_listo(serv, fases, fuera, _leer_cupos(),
                                                                                    papel):
                        # (RONDA 2, E) ni un trozo a tiempo y hay otro servicio listo: se sigue con el otro. Si el otro
                        # contesta, fuera el servicio ENTERO unos minutos, para toda la app (cupos.json; lo hace
                        # `_ganado`), no solo este modelo ni solo esta tarea
                        tarde_en.append((s, modelo, por_que))
                        anotar(serv, "no_contesta", por_que)
                        fuera[serv] = ("no_contesta", 0)
                        otros += 1
                        continue
                    if e.apartar:      # (la IA integrada, solo un minuto: lo recorta `_apartar`)
                        _apartar(s, modelo, "red", time.time() + APARTAR["red"], por_que, todo=e.todo)
                    anotar(serv, "red", por_que)
                    if e.todo:
                        fuera[serv] = ("red", 0)
                    otros += 1
                    continue
                except _Bloqueo:
                    # el filtro del servicio no deja contestar esa pregunta: otro modelo suyo diría lo mismo, pero no es
                    # culpa de la red ni del cupo; no se aparta nada (la siguiente pregunta va normal)
                    bloqueo = bloqueo or serv
                    porque[serv] = ("bloqueo", TEXTO_BLOQUEO.format(a=NOMBRES[serv]))
                    fuera[serv] = ("bloqueo", 0)
                    otros += 1
                    continue
                except _Vacia:      # ha acabado sin texto: se prueba el siguiente, sin apartar este
                    anotar(serv, "vacia", POR_QUE_LOCAL["vacia"] if serv == "local"
                           else f"{NOMBRES[serv]}: ha contestado en blanco")
                    otros += 1
                    continue
                except _Corte as e:
                    if not e.texto:      # cortada antes de enseñar nada: como si no contestara
                        por_que = POR_QUE_LOCAL["corte"] if serv == "local" else f"{NOMBRES[serv]}: se ha cortado la respuesta"
                        if not e.eventos:      # no ha llegado nada: la conexión (si algo había llegado, no se aparta)
                            _apartar(s, modelo, "red", time.time() + APARTAR["red"], por_que)
                        anotar(serv, "red" if not e.eventos else "servicio", por_que)
                        otros += 1
                        continue
                    lector = e      # lo enseñado se queda: respuesta cortada
                    lector.fin = "corte"
                return _ganado(_exito(s, modelo, papel, lector, inicio, ctx.pop("t0", t0), ctx, porque, al_aviso,
                                      todos), serv, tarde_en)
            if pasado and all(time.time() >= limite(x[0]["_s"]) for x in lista):
                tarde = True
            if (not tarde and minutos and not otros and esperas < ESPERAS_MAX
                    and min(minutos) - time.time() <= ESPERA_MAX):
                n = max(1, math.ceil(min(minutos) - time.time()))
                if al_aviso is not None:
                    al_aviso(TEXTO_ESPERA.format(n=n), "espera", n)
                esperas += 1
                dormir(min(minutos) - time.time() + 0.05)
                continue
            break
    for s, modelo, por_que in list(tarde_en):
        # (RONDA 2, E) no ha contestado nadie: el que solo tardaba más que el plazo corto se vuelve a probar UNA vez con
        # su plazo normal (sin apartarlo): un motor lento que funciona es mejor que ninguno
        serv = s["_s"]
        if cancelar is not None and cancelar.is_set():
            raise Cancelado()
        if time.time() >= limite(serv):
            break
        tarde_en.remove((s, modelo, por_que))
        dormir(_turno(s))
        t0 = time.time()
        ctx.pop("t0", None)
        ctx.pop("primer_byte_corto", None)
        try:
            lector = _intentar(s, modelo, papel, mensajes, sistema, json_mode, imagen, max_tokens, al_trozo, cancelar,
                               ctx)
        except urllib.error.HTTPError as e:
            motivo, _, por_que2 = _tratar_http(s, modelo, e)
            anotar(serv, motivo, por_que2)
            continue
        except _Red as e:
            if e.apartar:
                _apartar(s, modelo, "red", time.time() + APARTAR["red"], por_que, todo=e.todo)
            porque[serv] = ("red", por_que)
            continue
        except (ai.Refused, _Bloqueo, _Vacia):
            continue
        except _Corte as e:
            if not e.texto:
                continue
            lector = e
            lector.fin = "corte"
        return _ganado(_exito(s, modelo, papel, lector, inicio, ctx.pop("t0", t0), ctx, porque, al_aviso, todos),
                       serv, tarde_en)
    if bloqueo:
        texto = TEXTO_BLOQUEO.format(a=NOMBRES[bloqueo])
        demas = [porque[s["_s"]][1].rstrip(".") for s in con_clave if s["_s"] != bloqueo and s["_s"] in porque]
        if demas:
            texto += " Los demás motores tampoco han podido: " + "; ".join(demas) + "."
        err = SinMotor(texto, motivo="bloqueo")
    elif reserva and reserva[0] == "reserva":
        err = SinMotor(reserva[1], motivo="reserva")
    elif [s["_s"] for s in con_clave] == ["local"] and "local" in porque:
        # solo estaba la IA integrada: el error dice la causa de verdad (sin memoria, no arranca, demasiado largo…)
        err = SinMotor(porque["local"][1].rstrip(".") + ".")
    else:
        motivos = []
        for s in con_clave:
            t = porque.get(s["_s"], (None, f"{NOMBRES[s['_s']]}: no disponible ahora"))[1].rstrip(".")
            if t not in motivos:
                motivos.append(t)
        err = SinMotor("Ahora mismo no contesta ningún motor: " + "; ".join(motivos)
                       + ". Prueba en un rato o revisa tus claves en Ajustes.")
    err.motivos = dict(porque)
    raise err


def _ganado(res, serv, tarde_en):
    """(RONDA 2, E) Ha contestado `serv`: los OTROS servicios que no dieron ni un trozo en el plazo corto quedan fuera
    cinco minutos para toda la app (cupos.json). Devuelve `res` tal cual."""
    for s, modelo, por_que in tarde_en:
        if s["_s"] != serv:
            _apartar(s, modelo, "no_contesta", time.time() + APARTAR["no_contesta"], por_que, todo=True)
    return res


def _otro_listo(serv: str, fases: list, fuera: dict, cupos: dict, papel: str | None = None) -> bool:
    """¿Hay en esta llamada otro servicio con clave (nunca «local» ni `serv`), encendido, no apartado, no fuera y
    sin «cupo agotado» simulado, al que pasar? Sin red: solo mira lo que ya se sabe. Con `papel`, tampoco cuenta uno
    al que el presupuesto del día ya no deja gastar en ese papel (reserva o agotado): no contestaría."""
    for lista in fases or ():
        for s, modelo in lista or ():
            otro = s.get("_s")
            if otro in ("local", serv) or otro in fuera or _simulado(otro):
                continue
            if not (s.get("on") and _tiene_motor(s)):
                continue
            if _apartado(s, modelo, cupos):
                continue
            if papel and _presupuesto(s, papel):
                continue
            return True
    return False


def _texto_apagado(serv):
    """Por qué no contesta un servicio apagado en Ajustes (la IA integrada, en femenino)."""
    return POR_QUE_LOCAL["apagado"] if serv == "local" else f"{NOMBRES[serv]}: está apagado en Ajustes"


def _motivo_aviso(motivo):
    """El motivo con el que se recuerda un aviso de cambio ya dado: «no contesta» y «red» son el mismo aviso."""
    return "red" if motivo == "no_contesta" else motivo


def _exito(s, modelo, papel, lector, inicio, t0, ctx, porque, al_aviso, todos):
    serv = s["_s"]
    hoy = time.strftime("%Y-%m-%d")
    fin = str(getattr(lector, "fin", "") or "").lower()
    if al_aviso is not None:      # se ha pasado a OTRO servicio: se dice por qué, una vez por motivo y día
        for otro in todos:
            if otro["_s"] == serv:
                break
            motivo = porque.get(otro["_s"], (None,))[0]
            if otro["_s"] == "nvidia" and motivo == "dia":      # (un apunte viejo: NVIDIA no tiene cupo del día)
                motivo = "minuto"
            plantilla = CAMBIO_NVIDIA_429 if otro["_s"] == "nvidia" and motivo == "minuto" else CAMBIO.get(motivo)
            if otro["_s"] == "local":
                plantilla = CAMBIO_LOCAL.get(motivo, plantilla)
            b = "la " + NOMBRES[serv] if serv == "local" else NOMBRES[serv]      # «Sigo con la IA integrada.»
            if motivo == "bloqueo":      # depende de la pregunta: se dice siempre
                al_aviso(plantilla.format(a=NOMBRES[otro["_s"]], b=b), "cambio", 0)
            elif plantilla and (otro["_s"], _motivo_aviso(motivo), hoy) not in _avisados:
                _avisados.add((otro["_s"], _motivo_aviso(motivo), hoy))
                al_aviso(plantilla.format(a=NOMBRES[otro["_s"]], b=b), "cambio", 0)
        if fin in FIN_BLOQUEO:      # ha empezado a contestar y su filtro lo ha cortado: se dice en llano
            al_aviso(TEXTO_FILTRO_CORTE.format(a=NOMBRES[serv]), "cambio", 0)
    tokens = dict(lector.tokens or {"entrada": None, "salida": None})
    _apuntar_tokens(serv, modelo, papel, tokens, time.time() - t0)
    cortada = fin not in FIN_BUENOS      # «corte», MAX_TOKENS/length, SAFETY a media frase, OTHER…: está a medias
    return Respuesta(texto=lector.texto, servicio=serv, modelo=modelo, cortada=cortada,
                     segundos=round(time.time() - inicio, 2), etiqueta=etiqueta(serv, modelo), rapido=_es_rapido(s, modelo),
                     consultas=ctx["consultas"], tokens=tokens)


# ---------------------------------------------------------------- estado, probar y ajustes

def estado() -> dict:
    """Cómo están los motores, sin llamar a nadie (CONTRATOS §A). Nunca enseña la clave entera. La IA integrada sale
    en `servicios.local` («puesta» = instalada) y, aparte, todo lo suyo en `ia_local` (lo que enseña Ajustes)."""
    data = _conf()
    cupos = _leer_cupos()
    servicios = {}
    for serv in SERVICIOS:
        s = _servicio(serv, data)
        if serv == "local":
            servicios[serv] = _estado_local(s, data, cupos)
            continue
        puesta, usar_ = bool(s["key"]), bool(s.get("on"))
        if data.get("_roto"):
            por_que = TEXTO_ROTO
        elif not puesta:
            por_que = "Sin clave."
        elif not usar_:
            por_que = CORTO["apagado"]
        elif _simulado(serv):
            por_que = _corto(serv, "dia")
        else:
            vistos = [_apartado(s, m, cupos) for p in ("charla", "agente") for m in _modelos(s, p)]
            por_que = "" if not vistos or not all(vistos) else _corto(serv, vistos[0].get("detalle")
                                                                         or vistos[0].get("motivo"))
        servicios[serv] = {"puesta": puesta, "final": final_de_clave(s["key"]), "usar": usar_,
                           "listo": puesta and usar_ and not por_que, "por_que": por_que}
    orden = _orden(data)
    en_uso = next((serv for serv in orden if servicios[serv]["listo"]), "")
    # el tope del día es el de las claves (la IA integrada no gasta nada)
    primero = next((_servicio(serv, data) for serv in orden if servicios[serv]["puesta"] and serv != "local"), {})
    # «roto»: el archivo de claves está mal escrito (MOT-11, acuerdo A↔D1): la página no enseña la guía de «sin clave»
    return {"roto": bool(data.get("_roto")), "hay_motor": bool(en_uso), "preferido": _preferido(data), "en_uso": en_uso,
            "servicios": servicios, "uso": {"hoy": ai._used(), "tope": ai._limit(primero)}, "ia_local": _estado_ia_local(),
            "buscador": estado_buscador(data), "vision": motor_vision() is not None}


def _estado_local(s, data, cupos):
    """La tarjeta de la IA integrada en `estado()`: «puesta» es que está instalada; no tiene clave («final» vacío)."""
    puesta, usar_ = _instalada(), bool(s.get("on"))
    if data.get("_roto"):
        por_que = TEXTO_ROTO
    elif not puesta:
        por_que = CORTO_LOCAL["nada"]
    elif not usar_:
        por_que = CORTO_LOCAL["apagado"]
    else:
        ap = _apartado(s, ia_local.MODELO, cupos)
        por_que = _corto("local", ap.get("detalle") or ap.get("motivo")) if ap else ""
    return {"puesta": puesta, "final": "", "usar": usar_, "listo": puesta and usar_ and not por_que, "por_que": por_que}


def _estado_ia_local():
    """`ia_local.estado()` (nunca lanza ni espera; si fallara, un estado de «no instalada» para que la página no rompa)."""
    try:
        return ia_local.estado()
    except Exception:  # noqa: BLE001
        return {"fase": "error", "instalada": False, "texto": ia_local.TXT_FALLO, "error": ia_local.TXT_FALLO,
                "modelo": ia_local.NOMBRE_MODELO}


def probar(servicio: str) -> dict:
    """Una consulta corta a ese servicio (gasta 1, espera como mucho PLAZO_PROBAR s) para ver si la clave funciona. Si
    contesta, lo apartado de ese servicio por la clave, la red o un error suyo deja de valer: así «Probar» y el chat
    dicen lo mismo. La IA integrada no gasta nada y espera hasta PLAZO_PROBAR_LOCAL (puede tener que cargar el modelo);
    su «modelo» es el nombre para el alumno. Nunca lanza salvo ValueError."""
    if servicio not in SERVICIOS:
        raise ValueError(f"servicio desconocido: {servicio}")
    local = servicio == "local"
    t0 = time.time()
    try:
        r = _conversar([{"role": "user", "content": "Contesta solo con la palabra: listo"}], "charla", "", False, None,
                       None, None, None, 16, servicio, forzar=True, uno=True,
                       tope=PLAZO_PROBAR_LOCAL if local else PLAZO_PROBAR)
        _soltar(_servicio(servicio)["url"], motivos=("clave", "red", "servicio", "sin_instalar", "no_contesta"))
        return {"ok": True, "segundos": round(r.segundos, 1), "modelo": ia_local.NOMBRE_MODELO if local else r.modelo,
                "por_que": ""}
    except SinMotor as e:
        if e.sin_claves:
            por_que = CORTO_LOCAL["nada"] if local else "Sin clave."
        elif e.motivo == "reserva":
            por_que = e.texto
        else:
            motivo, texto = (list(e.motivos.get(servicio, ("servicio", ""))) + [""])[:2]
            if motivo == "roto":
                por_que = TEXTO_ROTO
            elif local and motivo in ("memoria", "no_arranca", "sin_instalar") and texto:
                por_que = texto.rstrip(".") + "."      # el texto de la IA integrada, tal cual (dice qué hacer)
            else:
                por_que = _corto(servicio, motivo)
        return {"ok": False, "segundos": round(time.time() - t0, 1), "modelo": "", "por_que": por_que}
    except Exception:  # noqa: BLE001  (Probar nunca rompe la página)
        return {"ok": False, "segundos": round(time.time() - t0, 1), "modelo": "", "por_que": _corto(servicio, "servicio")}


def _escribir(servicio=None, preferido=None, buscador=None, **campos):
    """Cambia solo esos campos del archivo de claves, conservando todo lo demás (temporal 0600 + os.replace). Si falta
    la entrada del servicio, se añade la de fábrica (la de la IA integrada la hace `_fabrica_local`). El «on» de la IA
    integrada se guarda como «asistente» (ver `_fabrica_local`). `buscador`: la clave opcional del buscador, aparte de los
    servicios, en «clave_buscador» (la de `ai.py` la ignora, como «preferido»); "" la quita."""
    if servicio == "local" and "on" in campos:
        campos = {**{k: v for k, v in campos.items() if k != "on"}, "asistente": bool(campos["on"])}
    with _lock:
        ruta = Path(ai.ensure_conf())
        try:
            data = _json.loads(ruta.read_text(encoding="utf-8") or "{}")
        except ValueError as e:      # no se pisa un archivo que el alumno ha tocado a mano y ha quedado mal
            raise ValueError(TEXTO_ROTO) from e
        if not isinstance(data, dict):
            raise ValueError(TEXTO_ROTO)
        if preferido is not None:
            data["preferido"] = preferido
        if buscador is not None:
            if buscador:
                data["clave_buscador"] = buscador
            else:
                data.pop("clave_buscador", None)
        if servicio is not None:
            lista = data.setdefault("servicios", [])
            if not isinstance(lista, list):
                lista = data["servicios"] = []
            entrada = next((e for e in lista if isinstance(e, dict) and e.get("name") == ENTRADAS[servicio]), None)
            if entrada is None:
                entrada = _fabrica(servicio)
                lista.append(entrada)
            entrada.update(campos)
        _escribir_atomico(ruta, _json.dumps(data, ensure_ascii=False, indent=2))


def _comprobar(servicio):
    if servicio not in SERVICIOS:
        raise ValueError(f"servicio desconocido: {servicio}")


def _comprobar_con_clave(servicio):
    """Solo los servicios de la nube llevan clave: con la IA integrada, ValueError con un texto llano."""
    _comprobar(servicio)
    if servicio == "local":
        raise ValueError(TEXTO_LOCAL_SIN_CLAVE)


def _clave_limpia(clave, minimo=20):
    """(clave sin espacios, "") o ("", el aviso de por qué no vale): entre `minimo` y 200 letras, y solo caracteres normales
    (nada que pueda colarse en una cabecera)."""
    clave = re.sub(r"\s+", "", str(clave or ""))
    if not minimo <= len(clave) <= 200:
        return "", f"La clave tiene que tener entre {minimo} y 200 letras."
    if not re.fullmatch(r"[\x21-\x7e]+", clave):
        return "", "La clave tiene letras raras: cópiala otra vez."
    return clave, ""


def guardar_clave(servicio: str, clave: str) -> dict:
    """Guarda la clave (y enciende el servicio). Devuelve {"ok", "aviso"}; nunca la clave."""
    _comprobar_con_clave(servicio)
    clave, malo = _clave_limpia(clave)
    if malo:
        return {"ok": False, "aviso": malo}
    _escribir(servicio, key=clave, on=True)
    _soltar(_servicio(servicio)["url"])
    with _lock:
        _avisados.difference_update({a for a in _avisados if a[0] == servicio})
    aviso = "Las claves de NVIDIA suelen empezar por nvapi-" if servicio == "nvidia" and not clave.startswith("nvapi-") else ""
    return {"ok": True, "aviso": aviso}


def usar(servicio: str, on: bool) -> None:
    """Enciende o apaga ese motor para el Asistente (también la IA integrada)."""
    _comprobar(servicio)
    _escribir(servicio, on=bool(on))
    if servicio == "local" and on:      # al volver a encenderla, lo apartado de antes deja de valer
        _soltar(_servicio("local")["url"], motivos=("red", "servicio", "sin_instalar"))


def quitar_clave(servicio: str) -> None:
    _comprobar_con_clave(servicio)
    _escribir(servicio, key="", on=False)
    _soltar(_servicio(servicio)["url"])


def poner_preferido(servicio: str) -> None:
    _comprobar(servicio)
    _escribir(preferido=servicio)


# ---------------------------------------------------------------- la clave opcional del buscador (la usa `buscar.py`)

TEXTO_BUSCADOR_NO_VALE = "La clave del buscador no vale: el servidor la ha rechazado. Revísala o quítala."
MIN_CLAVE_BUSCADOR = 16


def clave_buscador() -> str:
    """La clave del buscador puesta en Ajustes, o "" (sin clave, archivo mal escrito o clave rara). No crea el archivo ni
    lanza nada: la lee `buscar.py` en cada búsqueda a internet."""
    try:
        data = _json.loads(Path(ai.CONF).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    c = data.get("clave_buscador") if isinstance(data, dict) else ""
    if not isinstance(c, str):
        return ""
    c = c.strip()
    if re.search(r"\s", c):      # (escrita a mano con un salto de línea dentro: no se arregla, no vale)
        return ""
    c, malo = _clave_limpia(c, MIN_CLAVE_BUSCADOR)
    return "" if malo else c


def guardar_clave_buscador(clave: str) -> dict:
    """Guarda la clave del buscador (la misma forma y los mismos permisos que las de los motores). {"ok", "aviso"}; nunca
    la clave."""
    clave, malo = _clave_limpia(clave, MIN_CLAVE_BUSCADOR)
    if malo:
        return {"ok": False, "aviso": malo}
    _escribir(buscador=clave)
    return {"ok": True, "aviso": ""}


def quitar_clave_buscador() -> None:
    _escribir(buscador="")


def estado_buscador(data=None) -> dict:
    """La tarjeta del buscador en `estado()`: {"puesta", "final", "no_vale", "por_que"}. Nunca la clave entera."""
    data = _conf() if data is None else data
    c = "" if data.get("_roto") else str(data.get("clave_buscador") or "").strip()
    puesta = bool(c)
    try:
        import buscar
        no_vale = puesta and buscar.clave_no_vale(c)
    except Exception:  # noqa: BLE001
        no_vale = False
    return {"puesta": puesta, "final": final_de_clave(c), "no_vale": bool(no_vale),
            "por_que": TEXTO_BUSCADOR_NO_VALE if no_vale else ""}
