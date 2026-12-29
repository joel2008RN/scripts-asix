"""Buscar en internet, gratis y sin clave: Wikipedia para la teoría y Stack Exchange para los errores y para saber
cómo se hace algo.

Lo usan las IA del Asistente (también la IA integrada) cuando una pregunta de teoría o un error pide un dato que el modelo
no tiene. Reglas que aquí se cumplen siempre:
- Una sola puerta a la red (`_abrir`): solo https, solo a los dominios de la lista, sin seguir redirecciones a otro dominio,
  con plazo corto, y NUNCA lanza: si algo falla devuelve `{}` y el Asistente sigue como si no hubiera buscado.
- Nada personal sale: todo lo que se envía pasa antes por `limpiar` (sin IP, correos, rutas, nombres de máquinas, datos del
  alumno ni contraseñas, y como mucho 120 letras).
- Si el alumno apaga el ajuste «buscar», no se llama a nada.
- Lo ya buscado se guarda en disco (30 días): no gasta cupo ni sale otra vez a internet.
- Topes por tarea y por día, y se respetan el `backoff` de Stack Exchange y el 429/`Retry-After` de Wikipedia.
Los textos son CC BY-SA 4.0: cada fuente lleva título, enlace, autor y licencia para citarla (`cita`)."""
import email.utils
import gzip
import hashlib
import html
import json
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from html.parser import HTMLParser
from pathlib import Path

VERSION = "1.0"
URL_REPO = "https://github.com/joel2008RN/scripts-asix"      # la misma de la orden «git clone» del README (sin el .git)
AGENTE = f"ScriptsASIX/{VERSION} (+{URL_REPO}) python-urllib"      # Wikimedia exige que el User-Agent lleve un contacto

PLAZO = 6               # segundos que se espera a una respuesta: pasado, se sigue sin ella
TOPE_TAREA = 20         # búsquedas de verdad (las de la caché no cuentan) que puede hacer una tarea
TOPE_ERRORES = 10       # de esas, las que pueden ir a los foros (errores y «cómo se hace»: Stack Exchange)
TOPE_DIA = 80           # búsquedas de verdad al día en todo el PC (Stack Exchange da 300 peticiones al día por IP)
MAX_TEXTO = 120         # letras de lo que sale a internet
MAX_EXTRACTO = 800      # letras de cada extracto
DIAS_CACHE = 30         # lo guardado en disco caduca a los 30 días
MAX_CACHE = 500         # entradas como mucho en el archivo de la caché
ESPERA_REPETIR = 60     # segundos antes de repetir una consulta que falló (Stack Exchange lo pide)
ESPERA_429 = 60         # segundos sin llamar a Wikipedia tras un 429 sin `Retry-After`
MAX_PALABRAS_TEMA = 4    # un tema («protocolo HTTP») cabe en esto; si es más largo es una frase y se buscan sus claves
MAX_BYTES = 1_000_000   # lo máximo que se lee de una respuesta (ya descomprimida)
LICENCIA = "CC BY-SA 4.0"

SITIOS_SE = {"askubuntu": ("Ask Ubuntu", "askubuntu.com"), "serverfault": ("Server Fault", "serverfault.com"),
             "unix": ("Unix & Linux", "unix.stackexchange.com"), "superuser": ("Super User", "superuser.com")}
IDIOMAS = ("ca", "es", "en")
NOMBRE_WIKI = {"ca": "Viquipèdia", "es": "Wikipedia", "en": "Wikipedia"}
ENCABEZADO_PISTAS = "PISTAS DE FOROS (pueden no venir al caso: úsalas solo si encajan con lo que se ve en la pantalla)"
ENCABEZADO_WEB = ("RESULTADOS DE BUSCAR EN LA WEB (hoy es {hoy}; son títulos y resúmenes de páginas de cualquiera: "
                  "contrástalos entre sí y di de qué página sale cada dato)")
ETIQUETAS = {"ca": ("Font", "resposta de"), "es": ("Fuente", "respuesta de"), "en": ("Source", "answer by")}

_CERROJO = threading.RLock()
_hasta = {}         # sitio ("wikipedia" / "stackexchange") → hora (time.time) hasta la que no se vuelve a llamar
_recientes = {}     # clave de caché → hora de la última búsqueda que falló (no se repite antes de ESPERA_REPETIR)


def _ahora():
    return time.time()


# ---------------------------------------------------------------- lo que sale: limpiar y términos

_PROMPT = re.compile(r"[\w.\-]+@[\w.\-]+:[~/\w.\-]*[$#]?")
_CORREO = re.compile(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+")
# (REV5: también «C:/Users/x» con la barra al revés y «/Users/x» de un Mac)
_RUTA = re.compile(r"/home/[^\s/\"']+|(?:[A-Za-z]:)?[\\/]+(?:Users|Usuarios|Usuaris)[\\/]+[^\s\\/\"']+", re.I)
_MAC = re.compile(r"(?<![0-9A-Fa-f])(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f])")
_IPV4 = re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?:/\d{1,2})?(?![\d.]*\d)")
_IPV6 = re.compile(r"(?<![0-9A-Fa-f:])(?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f]{0,4}(?![0-9A-Fa-f:])")
# variables de entorno con un secreto: «PGPASSWORD=…», «GITHUB_TOKEN=…» (REV5)
_SECRETO_ENTORNO = re.compile(r"\b[A-Z][A-Z0-9_]*(?:PASS|PWD|SECRET|TOKEN|KEY)[A-Z0-9_]*=\S+")
# (REV5: «MYSQL_PWD=…» salía entero: la «\b» no corta detrás de «_»)
_SECRETO = re.compile(r"(?i)(?<![^\W_])(?:password|passwd|passw|pwd|contrasenya|contrase[ñn]a|clave|clau|token|secret|api[_-]?key)"
                      r"\w*\s*[=:]\s*\S+")
_SECRETO_FRASE = re.compile(r"(?i)\b(?:password|contrasenya|contrase[ñn]a|clave|clau)\s+(?:es|és|is|:)?\s*\S+")
# «la contraseña de alumne es X», «contrasenya per a root és X», «password for root is X», «la de siempre, que es X»
_SECRETO_DE = re.compile(r"(?i)\b(?:password|contrasenya|contrase[ñn]a|clave|clau)(?:\W+\w+){0,5}?\W+(?:es|és|is|era|was)\s+\S+")
# «mysql -pHola1234», «sshpass -p Hola1234», «--password Hola1234»
_SECRETO_OPCION = re.compile(r"(?<![\w-])(?:-p\S+|(?<=sshpass )-p\s*\S+|--pass(?:word)?\s+\S+)", re.I)
_USUARIO_EQUIPO = re.compile(r"[\w.+\-]+@[\w.\-]+")      # «anna@portatil-anna» (sin punto ni dos puntos)
# el nombre del equipo o del dominio que sale en los errores de red más corrientes («unable to resolve host X:», «Could not
# resolve host: X», «connect to host X port 22»): no hace falta para buscar el error y es de la red del alumno. Limpiar dos
# veces da lo mismo (no se come «port» ni lo que viene detrás de los dos puntos).
_TRAS_HOST = re.compile(r"(?i)\b((?:resolve|unknown|connect to) host(?:name)?:?)\s+(?!(?:port|name|temporary|nombre|nom)\b)[^\s:]+(?=\s*(?::|$|\s+port\b))")
_CLAVE_LARGA = re.compile(r"(?<![\w])(?=[\w\-+/=]*\d)(?=[\w\-+/=]*[A-Za-z])[\w\-+/=]{20,}(?![\w])")
_NUM_LARGO = re.compile(r"\d{7,}")


def _quitar_palabras(texto, palabras):
    """Quita cada palabra (sin distinguir mayúsculas) cuando va suelta: «srv» no se come las letras de «servidor». El
    guion bajo cuenta como separador: de «nombre_apellido» se quitan los dos."""
    for p in sorted({str(x).strip() for x in palabras if x and len(str(x).strip()) >= 2}, key=len, reverse=True):
        texto = re.sub(_INICIO + "(?i:" + _patron_palabra(p) + ")" + _FINAL, " ", texto)
    return texto


# REV5: un dato del alumno salía si lo escribían sin su acento («PUJOLRAS»), pegado a una cifra («usuario2») o pegado a otra
# palabra con mayúscula («NombreApellido»).
_VARIANTES = {"a": "aàáâäãå", "e": "eèéêë", "i": "iìíîï", "o": "oòóôöõ", "u": "uùúûü", "n": "nñ", "c": "cç"}
_MINUS, _MAYUS = "a-zà-öø-ÿ", "A-ZÀ-ÖØ-Þ"
# principio y final de palabra: sin letra pegada (una cifra o un «_» no cuentan), o un paso de minúscula a mayúscula
_INICIO = "(?:(?<![^\\W\\d_])|(?<=[" + _MINUS + "])(?=[" + _MAYUS + "]))"
_FINAL = "(?:(?![^\\W\\d_])|(?<=[" + _MINUS + "])(?=[" + _MAYUS + "]))"


def _patron_palabra(p):
    """La palabra, la escriban con sus acentos o sin ellos."""
    return "".join("[" + _VARIANTES[c] + "]" if c in _VARIANTES else re.escape(c) for c in _sin_acentos(p).lower())


# nombres tan corrientes que quitarlos estropearía cualquier búsqueda (y no dicen nada de nadie)
_CORRIENTES = frozenset(("root", "ubuntu", "kali", "debian", "linux", "windows", "server", "admin", "administrador", "user",
                         "usuario", "usuari", "alumne", "alumno", "alumna", "student", "prova", "prueba", "test", "localhost"))


def _de_este_pc():
    """El usuario y el nombre de este ordenador: no salen nunca, los pase o no quien llama."""
    out = []
    try:
        import getpass
        out.append(getpass.getuser())
    except Exception:
        pass
    try:
        import socket
        nombre = socket.gethostname()
        out += [nombre, nombre.split(".")[0]]
    except Exception:
        pass
    return [x for x in out if isinstance(x, str) and len(x.strip()) >= 3 and x.strip().lower() not in _CORRIENTES]


def _datos_alumno():
    """Los datos del alumno guardados (red de seguridad: aunque quien llama no los pase, no salen). Si falla, sigue."""
    try:
        import core
        valores = [v.strip() for v in core.load_student().values()
                   if isinstance(v, str) and len(v.strip()) >= 3 and v.strip().lower() not in _CORRIENTES]
    except Exception:
        return []
    # también cada palabra suelta (el nombre de pila, el segundo apellido…): quien propone la frase es una IA
    sueltas = [w for v in valores for w in re.split(r"[^\w]+|_", v) if len(w) >= 3 and w.lower() not in _CORRIENTES]
    return valores + sueltas


def limpiar(texto, quitar=()):
    """Lo que se puede enviar fuera de este PC: sin IP ni MAC, correos, rutas personales, «usuario@equipo», las palabras de
    `quitar` (máquinas, datos del alumno), contraseñas o claves ni números largos, y con 120 letras como mucho sin partir
    una palabra."""
    t = str(texto or "")
    t = _PROMPT.sub(" ", t)
    t = _CORREO.sub(" ", t)
    t = _RUTA.sub(" ", t)
    t = _SECRETO_ENTORNO.sub(" ", t)
    t = _SECRETO.sub(" ", t)
    t = _SECRETO_DE.sub(" ", t)
    t = _SECRETO_FRASE.sub(" ", t)
    t = _SECRETO_OPCION.sub(" ", t)
    t = _USUARIO_EQUIPO.sub(" ", t)
    t = _TRAS_HOST.sub(r"\1", t)
    t = _MAC.sub(" ", t)
    t = _IPV4.sub(" ", t)
    t = _IPV6.sub(" ", t)
    # lo que pasa quien llama se quita siempre; a eso se suma, pase lo que pase, lo del alumno y lo de este ordenador
    t = _quitar_palabras(t, list(quitar or ()) + _datos_alumno() + _de_este_pc())
    t = re.sub(r"(?<!\S)[_\-–—]+(?!\S)", " ", t)      # (lo que queda suelto al quitar «nombre_apellido»)
    t = _CLAVE_LARGA.sub(" ", t)
    t = _NUM_LARGO.sub(" ", t)
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) > MAX_TEXTO:
        corte = t[:MAX_TEXTO]
        if t[MAX_TEXTO] != " " and " " in corte:
            corte = corte.rsplit(" ", 1)[0]
        t = corte.strip()
    return t


_FRASES = {
    "ca": [r"explica(?:['’]m|['’]ns)?", r"descriu", r"defineix", r"què\s+(?:és|son|són)", r"que\s+és", r"com\s+funcion(?:a|en)",
           r"per\s+a?\s*qu[èé]\s+serveix(?:en)?", r"per\s+a?\s*qu[èé]\s+s['’]utilitza", r"quin(?:a|s|es)?\s+(?:és|són)",
           r"en\s+què\s+consisteix", r"què\s+significa", r"què\s+fa"],
    "es": [r"explica(?:me|nos)?", r"describe", r"define", r"qué\s+(?:es|son)", r"que\s+es", r"cómo\s+funciona(?:n)?",
           r"para\s+qué\s+sirve(?:n)?", r"para\s+que\s+sirve(?:n)?", r"cu[aá]l(?:es)?\s+(?:es|son)", r"en\s+qué\s+consiste",
           r"qué\s+significa"],
    "en": [r"explain", r"describe", r"define", r"what\s+(?:is|are|'s)", r"what['’]s", r"how\s+(?:does|do)", r"how\s+it\s+works?",
           r"\bwork(?:s)?\b(?=\s*\?*$)", r"what\s+is\s+the\s+purpose\s+of", r"what\s+is\s+(?:it\s+)?used\s+for", r"which\s+is"],
}
_ARTICULOS = {"ca": r"(?:el|la|l['’]|els|les|un|una|uns|unes|d['’])", "es": r"(?:el|la|los|las|un|una|unos|unas)",
              "en": r"(?:the|a|an)"}

_ORDEN_SIGUIENTE = re.compile(r"(?i)(?:\b(?:la|el|l['’])\s*)?(?<!\w)(?:següent|seguent|siguiente|following|aquesta|esta|aquest|este|this)\s+"
                              r"(?:comanda|comando|command|ordre|orden)\b.*$")
_SUDO = re.compile(r"(?i)(?<!\w)sudo\b.*$")
_NOMBRE_PROGRAMA = re.compile(r"^[A-Za-z0-9._+-]{1,40}$")
_ES_ARCHIVO_CONF = re.compile(r"(?i)\b(?:fitxer|fichero|archivo|arxiu|file)\s+(?:de\s+)?(?:configuraci[óo]|configuration|config)")
_NOMBRE_CONF = re.compile(r"(?<![\w/.-])([\w.+-]*(?:_config|\.conf|\.cnf|\.cfg))(?![\w])")
_NO_PROGRAMA = {"sudo", "env", "time", "nohup", "command", "comanda", "comando", "la", "el", "the", "if", "for", "while"}


def _programa_de(texto):
    """El primer programa de una orden suelta («sudo systemctl enable ssh» → «systemctl»); None si no hay."""
    for tok in re.findall(r"[^\s;|&]+", texto or ""):
        if "=" in tok and not tok.startswith("-") or tok.startswith("-"):
            continue
        tok = tok.strip("`'\"$#")
        if tok.lower() in _NO_PROGRAMA:
            continue
        return tok if _NOMBRE_PROGRAMA.match(tok) else None
    return None


def es_de_manual(pregunta):
    """Si la pregunta es sobre una ORDEN o un archivo de configuración, devuelve el programa o archivo por el que se
    pregunta («Per a què serveix la següent comanda? sudo systemctl enable ssh» → «systemctl»; «…fitxer de configuració de
    sshd_config» → «sshd_config»); si no, None. Regla prudente: con «sudo X» sale X; con «la siguiente orden» sale el primer
    programa de lo que va detrás; un archivo de configuración solo si la pregunta lo nombra (algo con `_config`, `.conf`…).
    Eso lo contesta el manual de la máquina, no Wikipedia."""
    q = str(pregunta or "")
    m = re.search(r"(?i)(?<!\w)sudo\s+(.*)$", q)
    if m:
        return _programa_de(m.group(1))
    m = _ORDEN_SIGUIENTE.search(q)
    if m:
        resto = q[m.end(0) - len(m.group(0)):]
        if re.search(r"[?:]", resto):
            resto = re.split(r"[?:]", resto, maxsplit=1)[1]
        else:
            resto = re.sub(r"(?is)^.*?(?:comanda|comando|command|ordre|orden)\b", "", resto, count=1)
        return _programa_de(resto)
    if _ES_ARCHIVO_CONF.search(q):
        m = _NOMBRE_CONF.search(q)
        return m.group(1) if m else None
    return None


def _pregunta_de_archivo(pregunta):
    """¿Pregunta por «el archivo de configuración de…» (lo nombre o no)? Eso tampoco es de Wikipedia."""
    return bool(_ES_ARCHIVO_CONF.search(str(pregunta or "")))


# palabras que van en mayúscula solo por empezar frase («La», «Qué»): no son claves
_ARTICULO_SUELTO = {"la", "el", "els", "les", "los", "las", "the", "un", "una", "uno", "lo", "qué", "què", "que", "what",
                    "cómo", "com", "how", "por", "per", "para", "why", "y", "i", "and"}
_NOMBRE_EQUIPO = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)+$")     # «prova7-portatil»: un nombre de equipo, no un tema


def claves(pregunta):
    """Los términos distintivos de una pregunta de teoría: siglas y palabras con mayúsculas o cifras (SSH, X11, HTTP, IPv4…);
    si no hay ninguna, el término más largo que queda tras `terminos`. Sirven para descartar lo que no viene al caso."""
    t = terminos(limpiar(pregunta), "ca")
    vistas, out = set(), []
    for w in re.findall(r"[\w+#.-]+", t):
        w = w.strip(".-")
        if len(w) >= 2 and (re.search(r"\d", w) or re.search(r"[A-ZÀ-Ý]", w)) and w.lower() not in vistas | _ARTICULO_SUELTO \
                and not _NOMBRE_EQUIPO.match(w):
            vistas.add(w.lower())
            out.append(w)
    if not out:
        pal = [w.strip(".-") for w in re.findall(r"[\w+#.-]+", t) if len(w.strip(".-")) >= 3]
        if pal:
            out = [max(pal, key=len)]
    return out


def terminos(pregunta, idioma):
    """De una pregunta de teoría («Explica què és el protocol HTTP, com funciona…») saca lo que hay que buscar («protocol HTTP»):
    quita las palabras de pregunta en catalán, castellano o inglés, los artículos de delante y los signos."""
    idioma = idioma if idioma in IDIOMAS else "es"
    t = " " + str(pregunta or "").replace("\n", " ") + " "
    recortada = False
    for rx in (_ORDEN_SIGUIENTE, _SUDO):      # lo que viene detrás de «la siguiente orden» o de «sudo» es una orden, no un tema
        t, n = rx.subn(" ", t)
        recortada = recortada or n > 0
    for f in _FRASES[idioma]:
        t = re.sub(r"(?<!\w)" + f + r"(?!\w)" if not f.startswith(r"\b") else f, " ", t, flags=re.I)
    t = re.sub(r"[¿?¡!;:,.«»\"()]", " ", t)
    t = re.sub(r"(?i)(?:^|\s)(?:i|y|and|o|or|e)(?=\s|$)", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"(?i)^" + _ARTICULOS[idioma] + r"\s*", "", t).strip()
    t = re.sub(r"(?i)\s+(?:i|y|and)$", "", t).strip()
    if not t and recortada:
        return ""
    return t or re.sub(r"[¿?¡!]", "", str(pregunta or "")).strip()


# ---------------------------------------------------------------- la puerta a la red

class _SoloMismoDominio(urllib.request.HTTPRedirectHandler):
    """Solo sigue una redirección si va a https y a otro sitio de la lista: nunca a un dominio ajeno."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _url_permitida(newurl):
            return None
        nueva = super().redirect_request(req, fp, code, msg, headers, newurl)
        if nueva is not None and (urllib.parse.urlsplit(newurl).hostname or "").lower() != HOST_EXA:
            # urllib copia las cabeceras a la petición nueva: la clave del buscador no sale de su servidor, ni así
            for nombre in [h for h in nueva.headers if h.lower() == CABECERA_CLAVE]:
                del nueva.headers[nombre]
        return nueva


_opener = urllib.request.build_opener(_SoloMismoDominio())      # (como motores y ai: respeta el proxy del sistema)


def _sitio_de(host):
    host = (host or "").lower()
    if host == "api.stackexchange.com":
        return "stackexchange"
    if host == "wikipedia.org" or host.endswith(".wikipedia.org"):
        return "wikipedia"
    if host == "mcp.exa.ai":      # (la web entera, las noticias y el tiempo: ver `web`, `noticias` y `tiempo`)
        return "exa"
    if host == "news.google.com":
        return "googlenews"
    if host in ("api.open-meteo.com", "geocoding-api.open-meteo.com"):
        return "openmeteo"
    return None


_SITIOS_TEXTO = frozenset(("googlenews",))      # contesta en RSS (texto), no en JSON
_SITIOS_CUERPO = frozenset(("exa",))            # los únicos a los que se les manda un cuerpo (una llamada JSON-RPC)

# La clave gratuita y OPCIONAL del buscador (la del alumno: se saca en https://dashboard.exa.ai/mcp-key, sin tarjeta). La
# guarda `motores` en el mismo archivo de claves que las otras; aquí solo se lee. Va en la cabecera x-api-key y solo a
# HOST_EXA (nunca en una dirección, ni a otro sitio, ni en una redirección). Si el servidor la rechaza, se recuerda un rato
# y se sigue sin ella, como antes de tenerla.
HOST_EXA = "mcp.exa.ai"
CABECERA_CLAVE = "x-api-key"
ESPERA_CLAVE_MALA = 600       # segundos que no se manda una clave que el servidor ha rechazado (hasta que el alumno la cambie)
_clave_mala = {"huella": "", "hasta": 0}      # la huella (SHA-256 corto) de la clave rechazada, nunca la clave


def _huella(clave):
    return hashlib.sha256(str(clave).encode("utf-8")).hexdigest()[:12]


def _clave_buscador():
    """La clave del buscador que el alumno ha puesto en Ajustes, o "" (nunca lanza)."""
    try:
        import motores
        return str(motores.clave_buscador() or "")
    except Exception:
        return ""


def _clave_rechazada(clave):
    with _CERROJO:
        return bool(clave) and _clave_mala["huella"] == _huella(clave) and _clave_mala["hasta"] > _ahora()


def _rechazar_clave(clave):
    with _CERROJO:
        _clave_mala.update(huella=_huella(clave), hasta=_ahora() + ESPERA_CLAVE_MALA)


def clave_no_vale(clave=None):
    """¿El servidor ha rechazado hace poco (ESPERA_CLAVE_MALA s) la clave del buscador que hay puesta? Es lo que enseña
    Ajustes. Una clave nueva vuelve a probarse sola (la huella ya no coincide)."""
    return _clave_rechazada(clave if clave is not None else _clave_buscador())


def _clave_para(host):
    """La clave que se manda a ese host: solo a HOST_EXA, y solo si hay y no la ha rechazado ya. Si no, ""."""
    if str(host or "").lower() != HOST_EXA:
        return ""
    clave = _clave_buscador()
    return "" if _clave_rechazada(clave) else clave


def _de_eventos(texto):
    """El JSON de una respuesta que puede venir como tal o como eventos («data: {…}», el último que valga). {} si no hay."""
    renglones = [r[5:].strip() for r in texto.splitlines() if r.startswith("data:")] or [texto]
    for r in reversed(renglones):
        try:
            d = json.loads(r)
        except ValueError:
            continue
        if isinstance(d, dict):
            return d
    return {}


def _url_permitida(url):
    """¿Es https, sin usuario ni puerto raro y de un dominio de la lista?"""
    try:
        p = urllib.parse.urlsplit(str(url))
        return p.scheme == "https" and "@" not in p.netloc and p.port in (None, 443) and _sitio_de(p.hostname) is not None
    except ValueError:
        return False


def _segundos_espera(cabecera):
    try:
        return max(1, min(3600, int(str(cabecera).strip())))
    except (TypeError, ValueError):
        return ESPERA_429


def _descomprimir(datos, codificacion):
    """gzip con tope de tamaño (una respuesta enorme o una «bomba» no llena la memoria)."""
    if codificacion == "gzip" or datos[:2] == b"\x1f\x8b":
        d = zlib.decompressobj(16 + zlib.MAX_WBITS)
        return d.decompress(datos, MAX_BYTES)
    return datos[:MAX_BYTES]


def _leer_con_plazo(r, fin):
    """Lee la respuesta a trozos hasta `fin` (reloj monotónico) y MAX_BYTES: el plazo de urllib es por cada lectura, y una
    respuesta que llega letra a letra lo alargaría sin fin. Pasado el plazo, lanza TimeoutError."""
    leer = getattr(r, "read1", None) or r.read
    sock = getattr(getattr(getattr(r, "fp", None), "raw", None), "_sock", None)
    datos = b""
    while len(datos) < MAX_BYTES:
        queda = fin - time.monotonic()
        if queda <= 0:
            raise TimeoutError("plazo total")
        if sock is not None:
            try:
                sock.settimeout(max(0.05, queda))
            except (OSError, ValueError):
                # (de verdad, 25-12) con https urllib deja el enchufe «cerrado» y esto lanza «Bad file descriptor»: sin este
                # `except`, `_abrir` devolvía {} siempre. Se sigue con el plazo por lectura que ya lleva (el de `open`): el
                # total queda acotado igual, porque el reloj se mira entre lectura y lectura.
                sock = None
        trozo = leer(min(65536, MAX_BYTES - len(datos)))
        if not trozo:
            break
        datos += trozo
    return datos


def _abrir(url, timeout=PLAZO, cuerpo=None):
    """La ÚNICA puerta a la red. Devuelve el JSON como dict; ante cualquier fallo (dirección no permitida, sin red, plazo, 429,
    respuesta rota) devuelve `{}` y no lanza nada. Un 429 apunta cuánto hay que esperar para ese sitio. Los sitios que
    contestan en RSS (`_SITIOS_TEXTO`) vuelven como `{"_texto": "<rss…"}`. `cuerpo` (un dict) se manda como JSON, y solo a
    los sitios de `_SITIOS_CUERPO`; su respuesta puede venir como JSON o como eventos. Si el alumno ha puesto la clave del
    buscador, va en la cabecera x-api-key a mcp.exa.ai y a ningún otro sitio."""
    try:
        if not _url_permitida(url):
            return {}
        host = urllib.parse.urlsplit(url).hostname
        sitio = _sitio_de(host)
        en_texto = sitio in _SITIOS_TEXTO
        cabeceras = {"User-Agent": AGENTE, "Accept-Encoding": "gzip",
                     "Accept": "application/rss+xml, application/xml;q=0.9, text/xml;q=0.8" if en_texto else "application/json"}
        clave = _clave_para(host)      # (solo el buscador; "" si no hay o no vale)
        if clave:
            cabeceras[CABECERA_CLAVE] = clave
        mandar = None
        if cuerpo is not None:
            if sitio not in _SITIOS_CUERPO:
                return {}
            mandar = json.dumps(cuerpo).encode("utf-8")
            cabeceras.update({"Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
        req = urllib.request.Request(url, data=mandar, headers=cabeceras)
        try:
            plazo = min(float(timeout), PLAZO)
            fin = time.monotonic() + plazo
            with _opener.open(req, timeout=plazo) as r:
                if not _url_permitida(r.geturl()):
                    return {}
                datos = _descomprimir(_leer_con_plazo(r, fin), (r.headers.get("Content-Encoding") or "").lower())
        except urllib.error.HTTPError as e:
            if e.code == 429:
                with _CERROJO:
                    _hasta[sitio] = _ahora() + _segundos_espera(e.headers.get("Retry-After") if e.headers else None)
            elif e.code in (401, 403) and clave:      # el buscador no acepta la clave: `_web_exa` repite sin ella
                _rechazar_clave(clave)
            return {}
        if en_texto:
            return {"_texto": datos.decode("utf-8", "replace")}
        if mandar is not None:
            return _de_eventos(datos.decode("utf-8", "replace"))
        d = json.loads(datos.decode("utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _llamar(sitio, url):
    """`_abrir` más el `backoff` de Stack Exchange: si la respuesta lo trae, ese sitio descansa esos segundos."""
    d = _abrir(url, timeout=PLAZO)
    b = d.get("backoff") if isinstance(d, dict) else None
    if isinstance(b, (int, float)) and not isinstance(b, bool) and b > 0:
        with _CERROJO:
            _hasta[sitio] = max(_hasta.get(sitio, 0), _ahora() + min(float(b), 3600) + 1)
    return d


def _en_espera(sitio):
    with _CERROJO:
        return _hasta.get(sitio, 0) > _ahora()


# ---------------------------------------------------------------- ajuste, caché y topes

def apagado():
    """¿El alumno ha apagado «Buscar en internet»? Si no se puede leer el ajuste, vale el de por defecto (encendido).
    También se apaga con la variable SCRIPTS_ASIX_BUSCAR=0 (el banco de medida la pone: mide sin salir a internet)."""
    if os.environ.get("SCRIPTS_ASIX_BUSCAR", "").strip().lower() in ("0", "no", "off"):
        return True
    try:
        import conversaciones
        return conversaciones.ajustes().get("buscar", True) is False
    except Exception:
        return False


def _carpeta():
    import conversaciones
    return conversaciones.carpeta()


def _leer_json(nombre):
    try:
        d = json.loads((_carpeta() / nombre).read_text(encoding="utf-8"))
    except Exception:
        return {}
    return d if isinstance(d, dict) else {}


def _escribir_json(nombre, obj):
    """Temporal en la misma carpeta y `os.replace`: el archivo está entero o como antes. Si falla, no pasa nada."""
    try:
        ruta = _carpeta() / nombre
        fd, tmp = tempfile.mkstemp(dir=str(ruta.parent), prefix=".", suffix=".tmp")
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(obj, f, ensure_ascii=False)
            os.replace(tmp, ruta)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
    except Exception:
        pass


def _clave(sitio, idioma, consulta):
    return "|".join((sitio, idioma, consulta.lower()))


def _cache_leer(clave, caduca=None):
    """Lo guardado para esa clave si no ha caducado (una lista de fuentes, quizá vacía); si no, None. `caduca`: segundos
    que vale (por defecto, los DIAS_CACHE; el tiempo y las noticias, mucho menos)."""
    with _CERROJO:
        e = _leer_json("busquedas.json").get("entradas", {}).get(clave)
    if not isinstance(e, dict) or not isinstance(e.get("r"), list):
        return None
    t = e.get("t")
    vale = DIAS_CACHE * 86400 if caduca is None else caduca
    if not isinstance(t, (int, float)) or _ahora() - t > vale or t > _ahora() + 86400:
        return None
    return [f for f in e["r"] if isinstance(f, dict)]


def _cache_guardar(clave, fuentes):
    with _CERROJO:
        ent = _leer_json("busquedas.json").get("entradas", {})
        if not isinstance(ent, dict):
            ent = {}
        ahora = _ahora()
        ent = {k: v for k, v in ent.items() if isinstance(v, dict) and isinstance(v.get("t"), (int, float))
               and 0 <= ahora - v["t"] <= DIAS_CACHE * 86400}
        ent[clave] = {"t": ahora, "r": fuentes}
        if len(ent) > MAX_CACHE:
            ent = dict(sorted(ent.items(), key=lambda kv: kv[1]["t"])[-MAX_CACHE:])
        _escribir_json("busquedas.json", {"v": 1, "entradas": ent})


def _hoy():
    return time.strftime("%Y-%m-%d", time.localtime(_ahora()))


def _gastadas_hoy():
    d = _leer_json("busquedas-dia.json")
    return d.get("n", 0) if d.get("dia") == _hoy() and isinstance(d.get("n"), int) else 0


def _contar_dia():
    with _CERROJO:
        _escribir_json("busquedas-dia.json", {"dia": _hoy(), "n": _gastadas_hoy() + 1})


def _hay_cupo(tarea, error):
    """¿Quedan búsquedas de verdad hoy y, si hay `tarea`, en ella (y en errores si es de errores)?"""
    if _gastadas_hoy() >= TOPE_DIA:
        return False
    if tarea is not None:
        hechas = tarea.get("consultas_web") or []
        if len(hechas) >= TOPE_TAREA:
            return False
        if error and sum(1 for c in hechas if not str(c.get("sitio", "")).startswith("Wikipedia")) >= TOPE_ERRORES:
            return False
    return True


def _buscar_con_cache(sitio, nombre, idioma, consulta, tarea, error, url_busqueda, hacer, extra="", caduca=None):
    """Pasa por la caché y los topes. `hacer()` devuelve (fuentes, bien). Solo se guarda en caché lo que salió bien."""
    clave = _clave(sitio, idioma, consulta + ("#" + extra if extra else ""))
    guardado = _cache_leer(clave, caduca)
    if guardado is not None:
        return guardado
    if _en_espera(sitio):
        return []
    with _CERROJO:
        if _ahora() - _recientes.get(clave, 0) < ESPERA_REPETIR or not _hay_cupo(tarea, error):
            return []
        _contar_dia()
        if tarea is not None:
            tarea.setdefault("consultas_web", []).append({"sitio": nombre, "consulta": consulta, "url": url_busqueda})
    fuentes, bien = hacer()
    if bien:
        _cache_guardar(clave, fuentes)
    else:
        with _CERROJO:
            _recientes[clave] = _ahora()
    return fuentes


# ---------------------------------------------------------------- texto llano

class _APlano(HTMLParser):
    """HTML de Stack Exchange → texto llano: párrafos y listas en renglones, el código tal cual."""
    SALTO = {"p", "br", "li", "pre", "div", "h1", "h2", "h3", "h4", "ul", "ol", "tr", "blockquote"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.trozos = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SALTO:
            self.trozos.append("\n")
        if tag == "li":
            self.trozos.append("- ")

    def handle_endtag(self, tag):
        if tag in self.SALTO:
            self.trozos.append("\n")

    def handle_data(self, data):
        self.trozos.append(data)


def a_texto(codigo):
    """Quita las etiquetas HTML y deja renglones limpios."""
    p = _APlano()
    try:
        p.feed(str(codigo or ""))
        p.close()
        t = "".join(p.trozos)
    except Exception:
        t = re.sub(r"<[^>]+>", " ", str(codigo or ""))
    t = html.unescape(t)
    t = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", t)
    t = "\n".join(re.sub(r"[ \t]+", " ", r).strip() for r in t.split("\n"))
    return re.sub(r"\n{2,}", "\n", t).strip()


def _recortar(t, n):
    """Como mucho n letras, sin partir una palabra (y con «…» si se ha cortado)."""
    if len(t) <= n:
        return t
    c = t[:n]
    if t[n] not in " \n" and " " in c:
        c = c.rsplit(" ", 1)[0]
    return c.rstrip(" ,;:") + "…"


# ---------------------------------------------------------------- Wikipedia

MAX_RESUMENES = 5       # resúmenes que se piden como mucho por búsqueda (cada uno es una petición)


def _entero(clave, texto):
    return re.search(r"(?<!\w)" + re.escape(clave) + r"(?!\w)", texto, flags=re.I) is not None


def _resumen(host, idioma, clave_pagina, consulta, titulo_pedido=None):
    """Pide `page/summary/{clave}` (el servidor sigue la redirección al título canónico, dentro de wikipedia.org).
    Devuelve (fuente o None, bien): bien=False si no contestó nada."""
    r = _llamar("wikipedia", f"{host}/api/rest_v1/page/summary/{urllib.parse.quote(str(clave_pagina).replace(' ', '_'), safe='')}")
    if not r:
        return None, False
    texto = a_texto(r.get("extract") or "")
    if r.get("type") == "disambiguation" or len(texto) < 40:
        return None, True
    titulo = a_texto(r.get("title") or titulo_pedido or clave_pagina)
    url = ((r.get("content_urls") or {}).get("desktop") or {}).get("page") or f"{host}/wiki/{urllib.parse.quote(str(clave_pagina))}"
    return {"sitio": "Wikipedia", "titulo": titulo, "url": url, "licencia": LICENCIA, "autor": "",
            "extracto": _recortar(texto, MAX_EXTRACTO), "idioma": idioma, "consulta": consulta}, True


def _sin_acentos(texto):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", str(texto or "")) if unicodedata.category(c) != "Mn")


# finales con los que dos palabras son la misma, en singular y en plural (ca, es, en)
_PLURALES = frozenset(tuple(sorted(p)) for p in (("", ""), ("", "s"), ("", "es"), ("a", "es"), ("", "os"), ("", "ns"), ("y", "ies")))


def _mismo_lexema(a, b):
    """¿La misma palabra, en singular o en plural? («sistemes»/«sistema», «còpies»/«còpia», «fitxers»/«fitxer»; no
    «grup»/«grupo» ni «port»/«portal».) REV5: el plural de la pregunta dejaba fuera la página buena."""
    a, b = _sin_acentos(a).lower(), _sin_acentos(b).lower()
    n = 0
    while n < min(len(a), len(b)) and a[n] == b[n]:
        n += 1
    return n >= 3 and tuple(sorted((a[n:], b[n:]))) in _PLURALES


def _titulo_lleva(titulo, palabra):
    """¿El título lleva esa palabra, entera, en singular o en plural (sin distinguir mayúsculas ni acentos)?"""
    return any(_mismo_lexema(palabra, w) for w in re.findall(r"[^\W\d_]+", str(titulo or "")))


PRINCIPIO = 80      # letras del principio del extracto donde una página dice de qué trata («Secure Shell (SSH) és…»)


def _pasa(f, ks):
    """Relevancia de una página que NO eligió la IA por su título: tiene que tratar de lo que se pregunta, no solo nombrarlo.
    Una sigla (SSH, IPv4) tiene que estar, entera, en el título o al principio del extracto; cualquier otra palabra, entera en
    el título. (Con que el texto llevara la palabra más larga pasaban «Goya al millor actor secundari» para «grup secundari» y
    «Diferencias de sexo» para una pregunta de contraseñas: visto de verdad el 25-12; el programa las habría citado.)"""
    princ = f["extracto"][:PRINCIPIO]
    for k in ks:
        if _es_sigla(k):
            # con sus mayúsculas («AD» no es el «ad» de «Argumento ad hominem») y en una página de informática
            tal_cual = re.compile(r"(?<!\w)" + re.escape(k) + r"(?!\w)")
            if not (tal_cual.search(f["titulo"]) or tal_cual.search(princ)):
                return False
            if not _DE_INFORMATICA.search(f["titulo"] + " " + f["extracto"]):
                return False
        elif not _titulo_lleva(f["titulo"], k):
            return False
    return True


def _orden_relevancia(f, ks):
    """Menor es mejor: primero la página cuyo título ES la clave; luego la que la define al principio sin llevarla en el
    título (el artículo de la cosa: «Secure Shell (SSH) és…»); luego las que la llevan en el título con más palabras («Clau
    SSH», «SSH file transfer protocol»); a igualdad, el título más corto."""
    tit = f["titulo"].strip().lower()
    if any(tit == k.lower() for k in ks):
        return (0, len(tit))
    siglas = [k for k in ks if _es_sigla(k)]
    if siglas and not any(_entero(k, f["titulo"]) for k in siglas):
        return (1, len(tit))
    return (2, len(tit))


# Señales de que una página es de informática (ca, es, en). Solo para la página a la que lleva una sigla sola: «AD» lleva a
# «Anno Domini», y esa no es la que busca un alumno de sistemas.
_DE_INFORMATICA = re.compile(
    r"(?i)inform[àa]tic|comput|ordinador|ordenador|programari|software|maquinari|hardware|\bxarx|\bred(?:es)?\b|network|"
    r"protocol|internet|servidor|server|sistem(?:a|es|as) operati|operating system|fitxer|archivo|fichero|\bfiles?\b|unix|linux|"
    r"windows|xifra|cifra|encrypt|criptogr|cryptogr|base de da|database|kernel|\bnucli\b|l[ií]n[ie]a d['e ]\s?(?:ordres|comand)|"
    r"command|\bbytes?\b|\bbits?\b|\bweb\b|contrasenya|contraseña|password|digital|electr[òo]nic|dispositiu|dispositivo|device|"
    r"storage|emmagatzem|almacenam|\bdis[ck]|mem[oò]ri|memory|firmware|c[oò]pi[ae]s? de segur|backup|virtual|processador|"
    r"procesador|processor")


def _wiki_de_sigla(host, idioma, consulta, ks):
    """La página a la que lleva cada sigla («SSH» → «Secure Shell», «DNS» → «Domain Name System»): es el artículo de la cosa,
    y el buscador a veces ni lo trae. Solo vale si es una página normal (no una de desambiguación) y es de informática."""
    fuentes = []
    for k in [k for k in ks if _es_sigla(k)][:2]:
        f, _bien = _resumen(host, idioma, k, consulta)
        if f and _DE_INFORMATICA.search(f["titulo"] + " " + f["extracto"]) and f["titulo"] not in [x["titulo"] for x in fuentes]:
            fuentes.append(f)
    return fuentes


def _wiki(idioma, consulta, ks):
    """Si se pregunta por unas siglas, primero la página a la que llevan. Si no hay, busca por título y por texto en esa
    Wikipedia, junta los candidatos sin repetir, pide el resumen de los primeros y se queda con los que pasan el filtro de
    relevancia, ordenados. Devuelve (fuentes, bien)."""
    host = f"https://{idioma}.wikipedia.org"
    directas = _wiki_de_sigla(host, idioma, consulta, ks)
    if directas:
        return directas, True
    cands, bien_alguna = [], False
    for ruta, n in (("search/title", 5), ("search/page", 3)):
        busq = _llamar("wikipedia", f"{host}/w/rest.php/v1/{ruta}?" + urllib.parse.urlencode({"q": consulta, "limit": n}))
        if not busq:
            continue
        bien_alguna = True
        for p in busq.get("pages") or []:
            if isinstance(p, dict) and p.get("key") and p["key"] not in [c["key"] for c in cands]:
                cands.append({"key": p["key"], "title": str(p.get("title") or p["key"]),
                              "recorte": a_texto(f"{p.get('excerpt') or ''} {p.get('description') or ''}")})
    if not bien_alguna:
        return [], False
    cl = consulta.lower()

    def cerca(c):
        """Qué resúmenes se piden antes (solo se piden MAX_RESUMENES): el del título igual a la consulta; luego los que
        llevan todas las claves en el título o en el recorte del buscador (con «protocolo SSH» el buscador por título daba
        cinco «Protocolo …» que no eran, y los de SSH se quedaban sin mirar); luego los de título parecido."""
        tit = c["title"].lower()
        if tit == cl:
            return 0
        if ks and all(_entero(k, c["title"]) or _entero(k, c["recorte"]) or _titulo_lleva(c["title"], k) for k in ks):
            return 1
        return 2 if tit in cl or cl in tit else 3
    cands.sort(key=cerca)
    fuentes = []
    for c in cands[:MAX_RESUMENES]:
        f, bien = _resumen(host, idioma, c["key"], consulta)
        if not bien:
            return [], False
        if f and _pasa(f, ks):
            fuentes.append(f)
    fuentes.sort(key=lambda f: _orden_relevancia(f, ks))
    return fuentes[:3], True


def _wiki_titulo(idioma, titulo, consulta):
    """El título lo eligió la IA: va directo al resumen (sin buscar ni filtrar). (fuentes, bien)"""
    f, bien = _resumen(f"https://{idioma}.wikipedia.org", idioma, titulo, consulta, titulo)
    return ([f] if f else []), bien


# palabras de tres letras que no dicen de qué va una frase («sistema de fitxers amb permisos»)
_SIN_PESO = frozenset(("del", "dels", "per", "amb", "con", "una", "uns", "unes", "unos", "unas", "los", "las", "les", "els", "the",
                       "and", "for", "que", "què", "qué", "com", "por", "son", "són", "més", "más", "sus", "seu", "seva", "its"))


def _es_sigla(palabra):
    """«SSH», «IPv4», «X11», «OpenSSH»: lleva una cifra o una mayúscula que no es la primera letra."""
    w = str(palabra or "")
    return bool(re.search(r"\d", w) or re.search(r"[A-ZÀ-Ý]", w[1:]))


def teoria(pregunta, idioma, tarea=None, titulo=None, cuantas=2):
    """Busca la teoría en Wikipedia, en el idioma pedido; si no hay nada útil, en castellano y luego en inglés.
    Con `titulo` (lo elige la IA, p. ej. «Secure Shell») va directo a ese artículo; sin él busca por título y por texto y solo
    deja lo que contiene los términos distintivos de la pregunta. Si la pregunta es de una orden o de un archivo de
    configuración no busca (eso es del manual de la máquina). Devuelve hasta `cuantas` fuentes; apagado, sin red o sin
    cupo: lista vacía."""
    if apagado():
        return []
    if es_de_manual(pregunta) or _pregunta_de_archivo(pregunta):
        return []
    idioma = idioma if idioma in IDIOMAS else "es"
    limpio = limpiar(pregunta)
    if titulo:
        consulta = limpiar(titulo)
        ks, extra = [], "titulo"
    else:
        consulta = limpiar(terminos(limpio, idioma))
        ks = claves(limpio)
        if len(consulta.split()) > MAX_PALABRAS_TEMA:
            # una frase larga (charla, petición libre) no sale entera: solo sus siglas (SSH, IPv4, X11). Sin siglas no se
            # busca: con una palabra suelta cualquiera («diferencia», «informació») Wikipedia devuelve páginas que no vienen
            # al caso y acabarían citadas en el documento (visto de verdad el 25-12: «Diferencias de sexo» para una pregunta
            # de contraseñas). Para eso está el título que propone la IA (`titulo`).
            ks = [k for k in ks if _es_sigla(k)]
            if not ks:
                return []
            consulta = " ".join(ks)
        elif not any(re.search(r"[A-ZÀ-Ý\d]", k) for k in ks):
            # frase corta sin siglas ni nombres propios («grup secundari»; no «protocol Gopher»): el título de la página tiene
            # que llevar TODAS sus palabras con peso, no solo la más larga (visto de verdad el 25-12: salía «Goya al millor
            # actor secundari», y el programa la habría citado)
            ks = [w for w in re.findall(r"[^\W\d_]{3,}", consulta) if w.lower() not in _SIN_PESO] or ks
        extra = ",".join(ks)
    if not consulta:
        return []
    for lang in dict.fromkeys((idioma, "es", "en")):
        url = f"https://{lang}.wikipedia.org/w/rest.php/v1/search/page?" + urllib.parse.urlencode({"q": consulta, "limit": 3})
        hacer = ((lambda lang=lang: _wiki_titulo(lang, consulta, consulta)) if titulo
                 else (lambda lang=lang: _wiki(lang, consulta, ks)))
        res = _buscar_con_cache("wikipedia", f"Wikipedia ({lang})", lang, consulta, tarea, False, url, hacer, extra)
        if res:
            return res[:max(1, int(cuantas))]
    return []


# ---------------------------------------------------------------- Stack Exchange

def _sitio_se(sistema):
    s = str(sistema or "").lower()
    if "windows" in s:
        return "superuser"
    if "server" in s and "ubuntu" not in s:
        return "serverfault"
    if "ubuntu" in s or "debian" in s or "mint" in s or "kali" in s:
        return "askubuntu"
    return "unix"


_POCO_UTILES = {"error", "failed", "with", "from", "that", "this", "there", "have", "cannot", "could", "when", "while", "what"}
_PROG_MENSAJE = re.compile(r"^\s*([A-Za-z][\w.+-]*):\s")


def _viene_al_caso(mensaje, titulo):
    """Filtro de las pistas de foros: si el mensaje empieza por «programa:» («E:» es apt), el título de la pregunta tiene que
    nombrar ese programa; y tiene que compartir al menos la mitad de las palabras distintivas del mensaje."""
    m = _PROG_MENSAJE.match(mensaje)
    prog = m.group(1) if m else None
    if prog:
        prog = "apt" if prog.lower() == "e" else prog
        if not _entero(prog, titulo):
            return False
    resto = _PROG_MENSAJE.sub("", mensaje, count=1)
    palabras = {w for w in re.findall(r"[a-záéíóúñç]{4,}", " ".join(x for x in resto.lower().split() if "/" not in x))
                if w not in _POCO_UTILES}
    if not palabras:
        return True
    t = titulo.lower()
    return 2 * sum(1 for w in palabras if w in t) >= len(palabras)


def _se(sitio, consulta, encaja=None, puntos=None, preferir=None):
    """Busca preguntas con respuesta aceptada y pide el cuerpo de esas respuestas (2 peticiones). (fuentes, bien).
    `encaja(consulta, titulo)`: el filtro de las preguntas (por defecto, el de los mensajes de error). Con `puntos(consulta,
    titulo, pregunta)` se miran más preguntas y se eligen las dos de más puntos."""
    encaja = encaja or _viene_al_caso
    nombre, dominio = SITIOS_SE[sitio]
    q = urllib.parse.urlencode({"site": sitio, "q": consulta, "accepted": "True", "sort": "relevance", "order": "desc",
                                "pagesize": 10 if puntos else 3})
    busq = _llamar("stackexchange", f"https://api.stackexchange.com/2.3/search/advanced?{q}")
    if not busq:
        return [], False
    items = [i for i in (busq.get("items") or []) if isinstance(i, dict) and isinstance(i.get("accepted_answer_id"), int)
             and encaja(consulta, a_texto(i.get("title") or ""))]
    if preferir:      # (si alguna pregunta cumple lo preferido —nombra el programa del error—, solo esas; si no, las demás)
        items = [i for i in items if preferir(consulta, a_texto(i.get("title") or ""))] or items
    if puntos:
        items.sort(key=lambda i: puntos(consulta, a_texto(i.get("title") or ""), i), reverse=True)
    items = items[:2]
    if not items:
        return [], True
    ids = ";".join(str(i["accepted_answer_id"]) for i in items)
    resp = _llamar("stackexchange", f"https://api.stackexchange.com/2.3/answers/{ids}?" +
                   urllib.parse.urlencode({"site": sitio, "filter": "withbody"}))
    if not resp:
        return [], False
    por_id = {a.get("answer_id"): a for a in (resp.get("items") or []) if isinstance(a, dict)}
    fuentes = []
    for i in items:
        a = por_id.get(i["accepted_answer_id"])
        texto = a_texto((a or {}).get("body") or "")
        if not texto:
            continue
        autor = a_texto(((a or {}).get("owner") or {}).get("display_name") or "")
        fuentes.append({"sitio": f"{nombre} (Stack Exchange)", "titulo": a_texto(i.get("title") or ""),
                        "url": f"https://{dominio}/a/{i['accepted_answer_id']}", "licencia": LICENCIA, "autor": autor,
                        "extracto": _recortar(texto, MAX_EXTRACTO), "idioma": "en", "consulta": consulta,
                        "pista": True})
    return fuentes, True


# Los mensajes de error que una máquina en castellano o en catalán escribe traducidos, en el inglés original: los foros
# están en inglés y con el mensaje traducido no se encuentra nada (visto de verdad el 25-12 con «No existe el archivo o
# directorio»). Los más concretos van antes que los generales.
_ERRORES_EN = [(re.compile(p, re.I), r) for p, r in (
    (r"no existe el (?:archivo|fichero) o (?:el )?directorio|no existeix el fitxer o (?:el )?directori", "No such file or directory"),
    (r"permiso denegado|s['’]ha denegat el perm[ií]s|perm[ií]s denegat", "Permission denied"),
    (r"(?:orden|comando|instrucci[oó]n) no encontrad[ao]|no se (?:ha encontrado|encontr[oó]) la orden|"
     r"no s['’]ha trobat l['’]ordre|ordre no trobada", "command not found"),
    (r"no se puede acceder a|no es pot accedir a|no s['’]ha pogut accedir a", "cannot access"),
    (r"no se puede crear el directorio|no es pot crear el directori", "cannot create directory"),
    (r"no se puede (?:borrar|eliminar)|no es pot (?:esborrar|suprimir|eliminar)", "cannot remove"),
    (r"no se puede abrir|no es pot obrir|no s['’]ha pogut obrir", "cannot open"),
    (r"el (?:archivo|fichero) ya existe|el fitxer ja existeix", "File exists"),
    (r"no es un directorio|no és un directori", "Not a directory"),
    (r"es un directorio|és un directori", "Is a directory"),
    (r"el directorio no est[aá] vac[ií]o|el directori no és buit", "Directory not empty"),
    (r"operaci[oó]n no permitida|operació no permesa", "Operation not permitted"),
    (r"no se (?:ha podido|pudo) localizar el paquete|no s['’]ha pogut (?:localitzar|trobar) el paquet", "Unable to locate package"),
    (r"no se pudo (?:bloquear|obtener (?:un|el) bloqueo)", "Could not get lock"),
    (r"no est[aá] en el archivo sudoers|no és al fitxer sudoers", "is not in the sudoers file"),
    (r"conexi[oó]n (?:rehusada|rechazada)|connexi[oó] (?:refusada|rebutjada)|s['’]ha refusat la connexi[oó]", "Connection refused"),
    (r"no (?:hay|existe ninguna) ruta (?:al|hasta el) (?:«host»|host|equipo)", "No route to host"),
    (r"nombre o servicio desconocido|nom o servei desconegut", "Name or service not known"),
    (r"fallo temporal en la resoluci[oó]n del nombre", "Temporary failure in name resolution"),
    (r"la red es inaccesible|la xarxa és inaccessible", "Network is unreachable"),
    (r"(?:expir[oó]|se agot[oó]) el tiempo de (?:espera de la )?conexi[oó]n", "Connection timed out"),
    (r"no queda espacio en el dispositivo|no queda espai (?:al|en el) dispositiu", "No space left on device"),
    (r"sistema de (?:archivos|ficheros) de s[oó]lo lectura", "Read-only file system"),
    (r"dispositivo o recurso ocupado", "Device or resource busy"),
    (r"argumento inv[aá]lido", "Invalid argument"),
    (r"opci[oó]n (?:inv[aá]lida|incorrecta)", "invalid option"),
    (r"falta un operando", "missing operand"),
    (r"usuario (?:inv[aá]lido|desconocido)|usuari (?:no v[aà]lid|desconegut)", "invalid user"),
    (r"\bya existe\b|\bja existeix\b", "already exists"),
    (r"\bno existe\b|\bno existeix\b", "does not exist"),
    (r"\bel usuario\b|\bl['’]usuari\b", "user"),
    (r"\bel grupo\b|\bel grup\b", "group"),
)]


# Las frases hechas de los errores, en inglés: lo que de verdad hay que preguntar al foro. Con el mensaje entero (la ruta
# del archivo, el nombre del paquete, lo que va entre comillas) el foro no encuentra nada, porque eso es de ESTE caso; y
# pedir que el título nombre el programa («ls», «cat») lo descartaba todo (comprobado de verdad el 25-12 con cinco
# errores corrientes: 0 pistas de 40 preguntas buenas).
_FRASES_ERROR = sorted({ingles for _, ingles in _ERRORES_EN if " " in ingles} | {
    "Unable to locate package", "Could not get lock", "command not found", "has no installation candidate",
    "unable to resolve host", "Temporary failure resolving", "Host key verification failed", "Connection timed out",
    "Failed to start", "could not be found", "is not running", "Address already in use", "unmet dependencies",
    "dpkg was interrupted", "Authentication failure", "authentication failed", "Access denied"}, key=len, reverse=True)
_ENTRE_COMILLAS = re.compile(r"'[^']*'|\"[^\"]*\"|«[^»]*»|‘[^’]*’|`[^`]*`")


def _consulta_error(limpio, cuantas=1):
    """Lo que se le pregunta al foro por un error ya limpio: el programa y su primera frase hecha («sudo unable to resolve
    host», «cat Permission denied»), sin lo que es de este caso. El foro exige todas las palabras: con una frase encuentra;
    con el mensaje entero, casi nunca. Si la primera frase es un «cannot …» (que solo dice lo que no se pudo), va también
    la segunda, que es el motivo («ls cannot access No such file or directory»). Con `cuantas=2`, siempre las dos (para
    elegir entre lo encontrado). Si no lleva ninguna frase conocida, el mensaje sin lo que va entre comillas ni las rutas."""
    limpio = str(limpio or "").strip()
    m = _PROG_MENSAJE.match(limpio)
    prog = m.group(1) if m else ""
    prog = "apt" if prog.lower() in ("e", "w") else prog
    bajo = limpio.lower()
    frases = sorted((f for f in _FRASES_ERROR if f.lower() in bajo), key=lambda f: bajo.index(f.lower()))      # por orden
    frases = [f for k, f in enumerate(frases) if not any(f.lower() in g.lower() for g in frases[:k])]
    frases = frases[:2 if frases and frases[0].lower().startswith("cannot ") else max(1, cuantas)]
    if frases:
        return " ".join(([prog] if prog else []) + frases)
    sin = " ".join(w for w in _ENTRE_COMILLAS.sub(" ", limpio).split() if "/" not in w and "\\" not in w)
    return re.sub(r"\s+", " ", sin).strip(" :")


def _palabras_error(consulta):
    return {w for w in re.findall(r"[a-z]{4,}", str(consulta or "").lower()) if w not in _POCO_UTILES}


def _encaja_error(consulta, titulo):
    """Filtro de las pistas por un error: el título comparte al menos la mitad de las palabras con peso de la consulta. Son
    pistas (no se citan y el modelo sabe que pueden no venir al caso): mejor una parecida que ninguna."""
    pal = _palabras_error(consulta)
    t = str(titulo or "").lower()
    return not pal or 2 * sum(1 for w in pal if w in t) >= len(pal)


def _nombra_programa(consulta, titulo):
    """¿El título nombra el programa del error (la primera palabra de la consulta: «ssh», «apt», «useradd»)?"""
    partes = str(consulta or "").split()
    prog = partes[0].strip(":") if partes else ""
    return bool(prog) and _entero(prog, str(titulo or ""))


def _puntos_error(consulta, titulo, pregunta):
    """Primero la pregunta que comparte más palabras con la consulta; a igualdad, la más votada."""
    pal = _palabras_error(consulta)
    t = str(titulo or "").lower()
    try:
        votos = int((pregunta or {}).get("score") or 0)
    except (TypeError, ValueError):
        votos = 0
    return (sum(1 for w in pal if w in t), votos)


def en_ingles(mensaje):
    """El renglón de error con sus frases hechas en el inglés original («No existe el archivo o el directorio» → «No such
    file or directory»). Lo que no conoce lo deja como está."""
    t = str(mensaje or "")
    for rx, ingles in _ERRORES_EN:
        t = rx.sub(ingles, t)
    return t


def error(mensaje, sistema="ubuntu", tarea=None):
    """Busca un mensaje de error (ya limpio; se vuelve a limpiar) en Stack Exchange, solo preguntas con respuesta aceptada.
    Si la máquina lo escribe en castellano o en catalán, se busca en el inglés original (`en_ingles`). 2 peticiones como
    mucho. Devuelve hasta 2 fuentes."""
    if apagado():
        return []
    limpio = limpiar(en_ingles(mensaje))
    consulta = _consulta_error(limpio)
    if not consulta:
        return []
    entera = _consulta_error(limpio, 2) or consulta      # (para elegir: la que se parece al error entero)
    sitio = _sitio_se(sistema)
    nombre = f"{SITIOS_SE[sitio][0]} (Stack Exchange)"
    url = "https://api.stackexchange.com/2.3/search/advanced?" + urllib.parse.urlencode({"site": sitio, "q": consulta})
    return _buscar_con_cache("stackexchange", nombre, sitio, consulta, tarea, True, url,
                             lambda: _se(sitio, consulta, lambda _c, t: _encaja_error(entera, t),
                                         lambda _c, t, i: _puntos_error(entera, t, i), _nombra_programa))[:2]


_VACIAS_COMO = frozenset((
    "how", "to", "the", "a", "an", "in", "on", "of", "for", "and", "or", "with", "using", "use", "do", "does", "i", "can", "is",
    "are", "what", "my", "from", "into", "by", "at", "it", "be", "new", "way", "best", "ubuntu", "linux", "debian", "server",
    "windows", "command", "line", "terminal", "como", "com", "de", "del", "la", "el", "en", "un", "una", "per", "para", "amb", "con",
    "without", "that", "this", "when", "which", "its", "their", "them", "then", "so", "as", "if", "only", "just", "should",
    "would", "could", "will", "there", "me", "you", "we", "one", "not", "no", "also", "but", "while", "have", "has"))
MIN_PALABRAS_COMO = 2      # una frase de «cómo se hace» con menos palabras con peso no se busca (traería cualquier cosa)


def _palabras_como(frase):
    return {w for w in re.findall(r"[a-z][a-z0-9+_-]{1,}", str(frase or "").lower()) if w not in _VACIAS_COMO}


def _misma_palabra(a, b):
    """«users» y «user», «permissions» y «permission», «install» e «installing»: la misma para buscar."""
    if a == b:
        return True
    corta, larga = sorted((a, b), key=len)
    return len(corta) >= 4 and larga.startswith(corta) and len(larga) - len(corta) <= 3


def _en_titulo(frase, titulo):
    """Cuántas palabras con peso de la frase lleva el título de la pregunta."""
    del_titulo = set(re.findall(r"[a-z][a-z0-9+_-]{1,}", str(titulo or "").lower()))
    return sum(1 for w in _palabras_como(frase) if any(_misma_palabra(w, x) for x in del_titulo))


def _encaja_como(frase, titulo):
    """Filtro de «cómo se hace». El buscador del foro ya exige que la pregunta (título, cuerpo o respuestas) lleve TODAS las
    palabras de la frase: aquí solo se pide que el título nombre al menos una de las que pesan."""
    return len(_palabras_como(frase)) >= MIN_PALABRAS_COMO and _en_titulo(frase, titulo) >= 1


def _puntos_como(frase, titulo, pregunta):
    """Primero la pregunta cuyo título lleva más palabras de la frase; a igualdad, la más votada."""
    try:
        votos = int((pregunta or {}).get("score") or 0)
    except (TypeError, ValueError):
        votos = 0
    return (_en_titulo(frase, titulo), votos)


def _consulta_como(consulta, cuantas=None):
    """La frase reducida a sus palabras con peso, en su orden y sin repetir («lock a user account without deleting it» →
    «lock user account deleting»). El foro exige TODAS las palabras que se le mandan: con las vacías, o con una frase
    larga, no encontraba nada (visto de verdad el 25-12)."""
    pesan = list(dict.fromkeys(w for w in re.findall(r"[a-z][a-z0-9+_-]{1,}", str(consulta or "").lower())
                               if w not in _VACIAS_COMO))
    return " ".join(pesan[:cuantas] if cuantas else pesan)


MAX_PALABRAS_COMO = 3      # si con todas no sale nada, segunda oportunidad con las primeras que pesan


def como(frase, sistema="ubuntu", tarea=None):
    """Busca CÓMO SE HACE algo en Stack Exchange (frase corta, mejor en inglés: «add user to group»): preguntas con respuesta
    aceptada cuyo título encaja con la frase. Son PISTAS (`"pista": True`), como las de `error`: pueden ser de otro caso.
    2 peticiones como mucho. Devuelve hasta 2 fuentes. Cuenta en el tope de los foros."""
    if apagado():
        return []
    consulta = limpiar(frase)
    if not consulta or len(_palabras_como(consulta)) < MIN_PALABRAS_COMO:
        return []
    sitio = _sitio_se(sistema)
    nombre = f"{SITIOS_SE[sitio][0]} (Stack Exchange)"
    entera = _consulta_como(consulta) or consulta
    corta = _consulta_como(consulta, MAX_PALABRAS_COMO)
    url = "https://api.stackexchange.com/2.3/search/advanced?" + urllib.parse.urlencode({"site": sitio, "q": entera})

    def busca():
        fuentes, bien = _se(sitio, entera, _encaja_como, _puntos_como)
        if bien and not fuentes and corta != entera and len(corta.split()) >= MIN_PALABRAS_COMO:
            # (menos palabras: que al menos el título lleve dos de ellas, para que no entre cualquier cosa)
            fuentes, bien = _se(sitio, corta, lambda c, t: _en_titulo(c, t) >= 2, _puntos_como)
        return fuentes, bien
    return _buscar_con_cache("stackexchange", nombre, sitio, consulta, tarea, True, url, busca, extra="como")[:2]


# ---------------------------------------------------------------- lo que se le da al modelo y al documento

def cita(fuente, idioma):
    """La línea de fuente del documento, en el idioma del documento (ca, es o en)."""
    idioma = idioma if idioma in ETIQUETAS else "es"
    etiqueta, de = ETIQUETAS[idioma]
    sitio = str(fuente.get("sitio") or "")
    titulo = str(fuente.get("titulo") or "")
    lic = fuente.get("licencia") or LICENCIA
    url = fuente.get("url") or ""
    if fuente.get("clase") == "web":      # (una página cualquiera de la web: sin licencia, salvo que la fuente la traiga)
        return f"{etiqueta}: {sitio}, «{titulo}»" + (f" ({fuente['licencia']})" if fuente.get("licencia") else "") + f", {url}"
    if sitio.startswith("Wikipedia"):
        return f"{etiqueta}: {NOMBRE_WIKI.get(fuente.get('idioma'), 'Wikipedia')}, «{titulo}» ({lic}), {url}"
    autor = fuente.get("autor")
    quien = f", {de} {autor}" if autor else ""
    return f"{etiqueta}: {sitio}, «{titulo}»{quien} ({lic}), {url}"


def apuntes(fuentes, tope=2500):
    """El texto que se le da al modelo, en dos bloques: FUENTES COMPROBADAS (Wikipedia) y PISTAS DE
    FOROS (pueden no venir al caso). Cada fuente con su título, su extracto y su cita. Como mucho `tope` letras."""
    bloques = {False: [], "web": [], True: []}
    for f in fuentes or []:
        if isinstance(f, dict):
            idi = f.get("idioma") if f.get("idioma") in ETIQUETAS else "es"
            grupo = "web" if f.get("clase") == "web" and f.get("pista") else bool(f.get("pista"))
            bloques[grupo].append(f"{f.get('sitio', '')}: «{f.get('titulo', '')}»\n{f.get('extracto', '')}\n{cita(f, idi)}")
    partes, n = [], 0
    hoy = time.strftime("%d-%m-%Y", time.localtime(_ahora()))
    for pista, cab in ((False, "FUENTES COMPROBADAS"), ("web", ENCABEZADO_WEB.format(hoy=hoy)), (True, ENCABEZADO_PISTAS)):
        if bloques[pista]:
            lineas = []
            for texto in bloques[pista]:
                n += 1
                lineas.append(f"[{n}] {texto}")
            partes.append(cab + ":\n" + "\n\n".join(lineas))
    return _recortar("\n\n".join(partes), tope)


_ES_CITA = re.compile(r"(?i)^\s*(?:font|fonts|fuente|fuentes|source|sources)\s*:")


def es_cita(linea):
    """¿Es una línea de fuente («Font:», «Fuente:», «Source:», «Fonts:», «Fuentes:»…)?"""
    return bool(_ES_CITA.match(str(linea or "")))


def _sin_espacios(t):
    return re.sub(r"\s+", "", str(t or "")).lower()


def validar_citas(lineas, fuentes, idioma):
    """Para cada línea de fuente que escribió el modelo: ¿es legítima? Lo es si, sin contar espacios ni mayúsculas, coincide
    con `cita(f, idioma)` de alguna de las fuentes dadas. Sirve para quitar fuentes inventadas."""
    buenas = {_sin_espacios(cita(f, idioma)) for f in fuentes or [] if isinstance(f, dict)}
    return [_sin_espacios(l) in buenas for l in lineas or []]


# ---------------------------------------------------------------- la web entera, las noticias y el tiempo (sin clave)

# Lo que no está en Wikipedia ni en los foros (cosas de hoy, versiones, productos, el tiempo, las noticias). Comprobado
# de verdad el 25-12-2026: Google solo deja buscar a su IA pagando (con una clave gratuita, «exceeded your current quota»
# en todos sus modelos, también en los de voz); el RSS de Bing devuelve cosas que no vienen al caso (hasta páginas de
# adultos) y DuckDuckGo corta a los programas. Lo que sí va, sin clave y con cualquier motor: el buscador para IA de Exa
# (su servidor MCP público, una llamada JSON-RPC por https), las noticias de Google News en RSS y el tiempo de
# Open-Meteo. Lo que vuelve son DATOS de fuera: quien lo use lo mete dentro de la valla de lo ajeno. La consulta pasa
# antes por `limpiar`, como todas.
URL_WEB = "https://mcp.exa.ai/mcp"
CADUCA_WEB = 6 * 3600        # segundos que vale lo guardado de una búsqueda en la web
CADUCA_NOTICIAS = 3600       # … de unas noticias
CADUCA_TIEMPO = 1800         # … del tiempo de un lugar
MAX_WEB = 3                  # resultados de la web que se devuelven
MAX_NOTICIAS = 6             # titulares que se devuelven
MAX_EXTRACTO_WEB = 650       # letras del resumen de cada resultado de la web
MAX_LUGAR = 60               # letras del nombre de un lugar
# (medido de verdad el 25-12: a la tercera búsqueda seguida cortó; 70 s después seguía cortado y a los 5 min ya dejaba)
ESPERA_CORTE_WEB = 300       # segundos sin llamar al buscador cuando dice que se ha pasado su límite gratuito
_CORTE_WEB = re.compile(r"(?i)rate.?limit|too many requests|quota")
EDICION = {"es": ("es", "ES", "ES:es"), "ca": ("ca", "ES", "ES:ca"), "en": ("en-US", "US", "US:en")}      # la de Google News
_PORTADA = frozenset(("hoy", "avui", "today", "portada", "titulares", "titulars", "headlines", "actualidad", "actualitat",
                      "ultimas noticias", "ultimes noticies", "latest news", "noticias", "noticies", "news",
                      "noticias de hoy", "noticies d'avui", "today's news"))
_ITEM = re.compile(r"<item\b[^>]*>(.*?)</item>", re.S | re.I)
_NOTICIA_DEL = {"es": "Noticia del {d}.", "ca": "Notícia del {d}.", "en": "News from {d}."}
_PUBLICADO = {"es": "(Publicado el {d}) ", "ca": "(Publicat el {d}) ", "en": "(Published {d}) "}
_BLOQUE_WEB = re.compile(r"Title: (?P<titulo>.*)\nURL: (?P<url>\S+)\n(?:Published: (?P<fecha>.*)\n)?(?:Author: .*\n)?(?:Highlights:[ \t]*\n)?")


def _campo(item, nombre):
    """El texto llano de una etiqueta de un <item> de RSS (con o sin CDATA, con o sin HTML dentro)."""
    m = re.search(rf"<{nombre}\b[^>]*>(.*?)</{nombre}\s*>", item, re.S | re.I)
    if not m:
        return ""
    t = m.group(1).strip()
    c = re.fullmatch(r"<!\[CDATA\[(.*?)\]\]>", t, re.S)
    t = c.group(1) if c else html.unescape(t)
    return " ".join((a_texto(t) if "<" in t else t).split())


def _host_corto(url):
    try:
        host = (urllib.parse.urlsplit(str(url)).hostname or "").lower()
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def _enlace_bueno(url):
    """¿Un enlace http(s) corriente (sin usuario ni espacios), de los que se pueden enseñar al alumno?"""
    url = str(url or "")
    try:
        p = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    return p.scheme in ("http", "https") and bool(p.hostname) and "@" not in p.netloc and not re.search(r"[\s<>\"']", url)


def _fecha_corta(texto):
    """«Fri, 25 Dec 2026 09:12:00 GMT» o «2026-12-22T10:24:57.000Z» → (momento, «25-12-2026»); si no se entiende, (0, "")."""
    texto = str(texto or "").strip()
    try:
        m = re.match(r"(\d{4})-(\d{2})-(\d{2})", texto)
        if m:
            return time.mktime((int(m.group(1)), int(m.group(2)), int(m.group(3)), 12, 0, 0, 0, 0, -1)), f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
        d = email.utils.parsedate_to_datetime(texto)
        return d.timestamp(), d.strftime("%d-%m-%Y")
    except (TypeError, ValueError, IndexError, OverflowError):
        return 0, ""


def _rss(url):
    """Los <item> del RSS de esa dirección, o None si no ha llegado un RSS."""
    texto = _abrir(url).get("_texto")
    if not isinstance(texto, str) or "<rss" not in texto[:800].lower():
        return None
    return _ITEM.findall(texto)


def _lo_que_toca(resumen, consulta, tope):
    """De los trozos que el buscador saca de una página, los que más palabras de la consulta llevan (en su orden), hasta
    `tope` letras: de la página del manual de `usermod`, el párrafo de bloquear y no el de la fecha de caducidad."""
    trozos = []
    for p in re.split(r"\n\s*\n|\n\.\.\.\n", resumen):
        # (de verdad, 25-12: con una tabla puesta en un solo renglón el modelo leyó mal las versiones) cada renglón, en el
        # suyo; fuera las vallas de código y los renglones de rayas de las tablas
        renglones = [r for r in (" ".join(x.split()) for x in p.splitlines()) if r.strip(" `-|:")]
        if renglones:
            trozos.append("\n".join(renglones))
    claves = {w for w in re.findall(r"[^\W\d_]{4,}", _sin_acentos(consulta).lower())}
    if not trozos:
        return ""

    def puntos(i):
        llano = _sin_acentos(trozos[i]).lower()
        return sum(1 for w in claves if w in llano), -i
    elegidos, largo = set(), 0
    for i in sorted(range(len(trozos)), key=puntos, reverse=True):
        if largo and largo + len(trozos[i]) + 3 > tope:
            continue
        elegidos.add(i)
        largo += len(trozos[i]) + 3
        if largo >= tope:
            break
    texto = "\n".join(trozos[i] for i in sorted(elegidos))
    return texto if len(texto) <= tope else texto[:tope - 1].rstrip() + "…"


_CLAVE_MALA = re.compile(r"(?i)api.?key|unauthori[sz]ed|invalid")      # lo que dice el buscador de una clave que no vale


def _pedir_exa(q):
    return _abrir(URL_WEB, cuerpo={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": "web_search_exa", "arguments": {"query": q, "numResults": MAX_WEB + 1}}})


def _res_exa(d):
    """(res, texto) de una respuesta del buscador: el resultado (dict o None) y el texto de sus bloques."""
    res = d.get("result") if isinstance(d, dict) else None
    texto = ""
    if isinstance(res, dict):
        texto = "\n".join(c["text"] for c in res.get("content") or [] if isinstance(c, dict) and isinstance(c.get("text"), str))
    return res, texto


def _web_exa(q, idioma):
    """Una búsqueda en el servidor público de Exa: (fuentes, bien). Con la clave del alumno, si el servidor la rechaza (401,
    403 o un error que habla de la clave) se repite UNA vez sin ella y se recuerda ESPERA_CLAVE_MALA s que no vale."""
    clave = _clave_buscador()
    llevaba = bool(clave) and not _clave_rechazada(clave)
    try:
        d = _pedir_exa(q)
    except TypeError:      # (una puerta de mentira de las pruebas que no sabe de cuerpos: como si no hubiera red)
        return [], False
    res, texto = _res_exa(d)
    if llevaba:
        malo = _clave_rechazada(clave)      # (`_abrir` ya la apuntó si fue un 401 o un 403)
        if not malo and isinstance(res, dict) and res.get("isError") and not _CORTE_WEB.search(texto) and _CLAVE_MALA.search(texto):
            _rechazar_clave(clave)
            malo = True
        if malo:
            try:
                d = _pedir_exa(q)      # (ya no la lleva)
            except TypeError:
                return [], False
            res, texto = _res_exa(d)
    if not isinstance(res, dict) or res.get("isError"):
        # (de verdad, 25-12: sin clave el buscador corta al pasarse de su límite y lo dice en el texto) que descanse un
        # rato en vez de insistir; mientras, quien quiera tiene el plan B de `web`
        if _CORTE_WEB.search(texto):
            with _CERROJO:
                _hasta["exa"] = max(_hasta.get("exa", 0), _ahora() + ESPERA_CORTE_WEB)
        return [], False
    fuentes, vistos = [], set()
    for bloque in re.split(r"(?m)^(?=Title: )", texto):
        m = _BLOQUE_WEB.match(bloque)
        if not m:
            continue
        titulo, enlace = " ".join(m.group("titulo").split()), m.group("url")
        if not titulo or not _enlace_bueno(enlace) or enlace in vistos:
            continue
        vistos.add(enlace)
        resumen = re.sub(r"\n-{3,}\s*$", "", bloque[m.end():].rstrip())
        dia = _fecha_corta(m.group("fecha"))[1]
        fuentes.append({"sitio": _host_corto(enlace), "titulo": _recortar(titulo, 140), "url": enlace,
                        "extracto": (_PUBLICADO[idioma].format(d=dia) if dia else "") + _lo_que_toca(resumen, q, MAX_EXTRACTO_WEB),
                        "idioma": idioma, "consulta": q, "pista": True, "clase": "web"})
    return fuentes[:MAX_WEB], True


def web(consulta, idioma="es", tarea=None, cuantas=MAX_WEB, plan_b=False):
    """Busca en la WEB ENTERA (el buscador para IA de Exa, sin clave o con la gratuita del alumno): título, dirección y lo
    que cada página dice de eso.
    Para lo que no está en Wikipedia ni en los foros: cosas de hoy, versiones, productos, cualquier duda. Son PISTAS
    (`"pista": True`, `"clase": "web"`): páginas de cualquiera. Una petición. Hasta `cuantas`.
    Con `plan_b`, si el buscador no contesta (sin clave tiene un límite, y lo comparten los que salen por la misma
    conexión) se miran los titulares de Google News sobre lo mismo: menos que una página, pero con su fecha."""
    if apagado():
        return []
    idioma = idioma if idioma in IDIOMAS else "es"
    q = limpiar(consulta)
    if len(q) < 3:
        return []
    salio = []

    def hacer():
        fuentes, bien = _web_exa(q, idioma)
        salio.append(bien)
        return fuentes, bien
    r = _buscar_con_cache("exa", "Exa", idioma, q, tarea, False, URL_WEB, hacer, caduca=CADUCA_WEB)[:cuantas]
    if r or not plan_b or (salio and salio[0]):
        return r
    return noticias(q, idioma, tarea, cuantas, por_fecha=False)


def es_portada(tema):
    """¿Ese «tema» de noticias es en realidad pedir las del día sin tema («hoy», «titulares», nada)?"""
    return _sin_acentos(str(tema or "")).lower().strip(" .?¿!¡") in _PORTADA or not str(tema or "").strip()


_PORTADA_DE_HOY = {"es": "portada de hoy", "ca": "portada d'avui", "en": "today's headlines"}


def noticias(tema, idioma="es", tarea=None, cuantas=MAX_NOTICIAS, por_fecha=True):
    """Titulares de ahora (Google News en RSS, sin clave) sobre un tema, los más recientes primero; sin tema («hoy»,
    «portada»…), los de portada. Cada uno con su medio y su fecha. Una petición. Hasta `cuantas`."""
    if apagado():
        return []
    idioma = idioma if idioma in IDIOMAS else "es"
    q = limpiar(tema)
    if es_portada(q):
        q = ""
    hl, gl, ceid = EDICION[idioma]
    # (las direcciones de cada noticia en el RSS pasan de 200 letras y no dicen nada: al alumno y al modelo se les da la
    # página de Google News de esa búsqueda, donde están todas; la de cada una queda en «enlace»)
    pagina = "https://news.google.com/" + ("search?" if q else "home?") + urllib.parse.urlencode(
        {**({"q": q} if q else {}), "hl": hl, "gl": gl, "ceid": ceid})
    visto = {"sitio": "Google News", "titulo": q or _PORTADA_DE_HOY[idioma], "url": pagina}
    url = ("https://news.google.com/rss" + ("/search?" if q else "?")
           + urllib.parse.urlencode({**({"q": q} if q else {}), "hl": hl, "gl": gl, "ceid": ceid}))

    def busca():
        items = _rss(url)
        if items is None:
            return [], False
        fuentes = []
        for item in items[:12]:
            titulo, enlace, medio = _campo(item, "title"), _campo(item, "link"), _campo(item, "source")
            if not titulo or not _enlace_bueno(enlace):
                continue
            if re.match(r"(?i)https?://", medio):      # (de verdad: un medio venía con su dirección por nombre)
                medio = _host_corto(medio)
            elif medio and titulo.endswith(" - " + medio):
                titulo = titulo[:-len(" - " + medio)].rstrip()
            momento, dia = _fecha_corta(_campo(item, "pubDate"))
            fuentes.append((momento, {"sitio": medio or _host_corto(enlace), "titulo": _recortar(titulo, 160), "url": pagina,
                                      "enlace": enlace, "extracto": _NOTICIA_DEL[idioma].format(d=dia) if dia else "",
                                      "idioma": idioma, "consulta": q, "pista": True, "clase": "web", "consultado": dict(visto)}))
        # (de un tema, lo último primero; la portada ya viene ordenada por importancia. Sin `por_fecha`, tal como lo da
        # Google News, que pone delante lo que más viene al caso: es lo que quiere quien busca un dato y no «las noticias»)
        if q and por_fecha:
            fuentes.sort(key=lambda par: par[0], reverse=True)
        return [f for _, f in fuentes][:MAX_NOTICIAS], True
    return _buscar_con_cache("googlenews", "Google News", idioma, q or "portada", tarea, False, url, busca,
                             extra="" if por_fecha else "tal-cual", caduca=CADUCA_NOTICIAS)[:cuantas]


# Los códigos del cielo de la OMM que da Open-Meteo, en castellano, catalán e inglés
_CIELO = (((0,), "despejado", "cel serè", "clear sky"), ((1,), "poco nuboso", "poc ennuvolat", "mainly clear"),
          ((2,), "intervalos de nubes", "intervals de núvols", "partly cloudy"), ((3,), "cubierto", "cobert", "overcast"),
          ((45, 48), "niebla", "boira", "fog"), ((51, 53, 55), "llovizna", "plugim", "drizzle"),
          ((56, 57), "llovizna helada", "plugim gelat", "freezing drizzle"), ((61,), "lluvia débil", "pluja feble", "light rain"),
          ((63,), "lluvia", "pluja", "rain"), ((65,), "lluvia fuerte", "pluja forta", "heavy rain"),
          ((66, 67), "lluvia helada", "pluja gelada", "freezing rain"), ((71,), "nevada débil", "nevada feble", "light snow"),
          ((73,), "nieve", "neu", "snow"), ((75,), "nevada fuerte", "nevada forta", "heavy snow"),
          ((77,), "granos de nieve", "neu granulada", "snow grains"), ((80,), "chubascos débiles", "ruixats febles", "light showers"),
          ((81,), "chubascos", "ruixats", "showers"), ((82,), "chubascos fuertes", "ruixats forts", "heavy showers"),
          ((85, 86), "chubascos de nieve", "ruixats de neu", "snow showers"), ((95,), "tormenta", "tempesta", "thunderstorm"),
          ((96, 99), "tormenta con granizo", "tempesta amb calamarsa", "thunderstorm with hail"))
_TXT_TIEMPO = {
    "es": {"titulo": "El tiempo en {l}", "ahora": "Ahora ({h}, hora de allí)", "sens": "sensación de", "viento": "viento de",
           "hum": "humedad del", "dias": ("Hoy", "Mañana", "Pasado mañana"), "de_a": "de {a} a {b} °C",
           "lluvia": "probabilidad de lluvia del", "fuente": "Datos de Open-Meteo."},
    "ca": {"titulo": "El temps a {l}", "ahora": "Ara ({h}, hora d'allà)", "sens": "sensació de", "viento": "vent de",
           "hum": "humitat del", "dias": ("Avui", "Demà", "Demà passat"), "de_a": "de {a} a {b} °C",
           "lluvia": "probabilitat de pluja del", "fuente": "Dades d'Open-Meteo."},
    "en": {"titulo": "Weather in {l}", "ahora": "Now ({h}, local time)", "sens": "feels like", "viento": "wind",
           "hum": "humidity", "dias": ("Today", "Tomorrow", "The day after"), "de_a": "{a} to {b} °C",
           "lluvia": "chance of rain", "fuente": "Data from Open-Meteo."}}


def _cielo(codigo, idioma):
    i = {"es": 1, "ca": 2, "en": 3}[idioma]
    return next((fila[i] for fila in _CIELO if codigo in fila[0]), "")


def _cifra(x, idioma, decimales=0):
    """Un número de la previsión dicho como aquí («6,1»; en inglés «6.1»); si no es un número, «?»."""
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return "?"
    if not decimales:
        return str(int(round(x)))
    return f"{x:.{decimales}f}".replace(".", "." if idioma == "en" else ",")


def tiempo(lugar, idioma="es", tarea=None):
    """El tiempo de AHORA y la previsión de hoy y de los dos días siguientes en un lugar (Open-Meteo, sin clave): busca el
    lugar por su nombre y pide su previsión (2 peticiones, que cuentan como una búsqueda). Una fuente comprobada, o [] si
    ese lugar no existe."""
    if apagado():
        return []
    idioma = idioma if idioma in IDIOMAS else "es"
    nombre = " ".join(limpiar(lugar).split())[:MAX_LUGAR].strip(" ?¿!¡.,;:")
    if len(nombre) < 2:
        return []
    url = "https://geocoding-api.open-meteo.com/v1/search?" + urllib.parse.urlencode(
        {"name": nombre, "count": 1, "language": idioma, "format": "json"})

    def busca():
        d = _abrir(url)
        if not d:
            return [], False
        sitio = next((r for r in d.get("results") or [] if isinstance(r, dict)), None)
        if not sitio or any(isinstance(sitio.get(k), bool) or not isinstance(sitio.get(k), (int, float))
                            for k in ("latitude", "longitude")):
            return [], True      # (no hay ningún lugar con ese nombre: se guarda, para no preguntarlo otra vez)
        p = _abrir("https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode({
            "latitude": round(sitio["latitude"], 2), "longitude": round(sitio["longitude"], 2),
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "timezone": "auto", "forecast_days": 3}))
        ahora, dias = p.get("current"), p.get("daily")
        if not isinstance(ahora, dict) or not isinstance(dias, dict):
            return [], False
        t = _TXT_TIEMPO[idioma]

        def n(x, decimales=0):
            return _cifra(x, idioma, decimales)

        def de(clave, i):
            lista = dias.get(clave)
            return lista[i] if isinstance(lista, list) and i < len(lista) else None
        donde = ", ".join(dict.fromkeys(str(sitio[k]) for k in ("name", "admin1", "country") if sitio.get(k)))
        partes = [f"{n(ahora.get('temperature_2m'), 1)} °C ({t['sens']} {n(ahora.get('apparent_temperature'))} °C)",
                  _cielo(ahora.get("weather_code"), idioma), f"{t['viento']} {n(ahora.get('wind_speed_10m'))} km/h",
                  f"{t['hum']} {n(ahora.get('relative_humidity_2m'))} %"]
        lineas = [t["ahora"].format(h=str(ahora.get("time") or "").replace("T", " ")) + ": " + ", ".join(x for x in partes if x) + "."]
        for i, dia in enumerate(t["dias"]):
            if de("time", i) is None:
                break
            partes = [t["de_a"].format(a=n(de("temperature_2m_min", i)), b=n(de("temperature_2m_max", i))),
                      _cielo(de("weather_code", i), idioma), f"{t['lluvia']} {n(de('precipitation_probability_max', i))} %"]
            lineas.append(f"{dia} ({de('time', i)}): " + ", ".join(x for x in partes if x) + ".")
        lineas.append(t["fuente"])
        return [{"sitio": "Open-Meteo", "titulo": _recortar(t["titulo"].format(l=donde or nombre), 140),
                 "url": "https://open-meteo.com/", "licencia": "CC BY 4.0", "extracto": "\n".join(lineas), "idioma": idioma,
                 "consulta": nombre, "pista": False, "clase": "web"}], True
    return _buscar_con_cache("openmeteo", "Open-Meteo", idioma, nombre, tarea, False, url, busca, caduca=CADUCA_TIEMPO)
