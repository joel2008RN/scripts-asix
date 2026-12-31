"""Lo que comparten todas las piezas del motor: los datos del alumno, la memoria de lo aprendido y los dos
fallos con nombre propio (parar la práctica, y «repetir esto no lo arregla»).

El motor llama siempre a estas funciones como `core.x(...)`: así, si una prueba cambia una (`core.kb_save = …`),
el cambio vale en todos los archivos. `engine.py` las vuelve a ofrecer con el mismo nombre para quien las usa desde fuera.
"""
import json
import os
import re
from pathlib import Path

import vm as vmlib

STUDENT_VARS = ("ALUMNE", "COGNOM", "INICIALS", "USUARI")
STUDENT_ASK = {"ALUMNE": "Nombre y apellidos", "COGNOM": "Primer apellido, sin acentos ni espacios",
               "INICIALS": "Iniciales en minúsculas", "USUARI": "Usuario de la máquina virtual (el que sale con whoami)"}
CONF = Path(os.environ.get("SCRIPTS_ASIX_CONF", Path.home() / ".config/practiques-asix.conf"))
VAR_RE = re.compile(r"\$(\{)?([A-Za-z_][A-Za-z0-9_]*)(\})?")
MEM = Path(os.environ.get("SCRIPTS_ASIX_MEM", Path.home() / ".local" / "share" / "scripts-asix" / "memoria"))


class Stopped(Exception):
    pass


# Por qué no ha salido un paso, cuando el motor lo sabe nombrar. Lo lleva apuntado el propio fallo (`e.motivo`), para que
# quien lo vaya a desatascar ataque cada causa por su lado en vez de adivinarla por la frase:
#   sin_terminal      no se consigue una terminal lista en la máquina
#   terminal_ocupada  la terminal está con un programa que no devuelve el indicador
#   tapado            algo (un aviso, un cuadro, otra ventana) tapa lo que hace falta
#   sin_foco          la ventana del paso no está delante, o lo tecleado no llega a ella
#   no_responde       un programa no responde
#   colgada           la máquina entera no responde
#   negra             la pantalla está en negro o no da imagen
#   vbox              hace falta cambiar algo en VirtualBox (un ajuste de la máquina, la red…)
#   no_encuentro      no está en pantalla lo que el paso busca (un texto, un icono, un campo)
#   orden_fallida     la orden se ha ejecutado y ha dado error
#   de_alumno         de verdad hace falta la persona (una contraseña, la sesión, un permiso, una decisión suya)
#   sin_orden         una comprobación de la salida de una orden que no se llegó a teclear o no terminó
MOTIVOS = ("sin_terminal", "terminal_ocupada", "tapado", "sin_foco", "no_responde", "colgada", "negra", "vbox",
           "no_encuentro", "orden_fallida", "de_alumno", "sin_orden")


def con_motivo(e, motivo, **detalle):
    """Apunta en el fallo `e` (cualquier error del motor) por qué no ha salido el paso —uno de `MOTIVOS`; otro valor se
    queda en ""— y lo que se ha visto (`detalle`: datos sueltos y llanos, p. ej. visto="PS C:\\…>", ventanas=2).
    Devuelve el mismo `e`, para lanzarlo: `raise core.con_motivo(core.NoRetry("…"), "sin_terminal", visto=…)`."""
    e.motivo = motivo if motivo in MOTIVOS else ""
    e.detalle = dict(getattr(e, "detalle", None) or {}, **detalle)
    return e


def motivo_de(e):
    """El motivo apuntado en un fallo ("" si no lleva ninguno)."""
    return getattr(e, "motivo", "") or ""


def detalle_de(e):
    """Lo que se apuntó que se veía al fallar ({} si nada)."""
    return dict(getattr(e, "detalle", None) or {})


class NoRetry(vmlib.VMError):
    """Un fallo que repetir no arregla (por ejemplo, el programa no está instalado en esa máquina)."""


class Stuck(vmlib.VMError):
    """(sin alumno) Con `hazlo_tu` False (el Asistente) la máquina necesita algo que no es una contraseña (pantalla en negro,
    un programa que no responde, el aviso de administrador que no se acepta solo…), el motor ya lo ha intentado él solo y
    ha esperado un tiempo acotado: el paso falla con esta frase llana (qué se ve y qué se ha intentado), sin tarjeta para
    el alumno, y el Asistente lo replantea por otro camino (el mismo final que HR-15)."""


class Vetoed(vmlib.VMError):
    """El único sitio donde se ve el texto del paso es uno que ya se pulsó y abrió algo que no tocaba (rectify, J): buscarlo
    de otras maneras (Alt+Tab, rueda, Escape) no sirve; la escalera va directa a la IA o a dar el paso por perdido."""


class Misstep(vmlib.VMError):
    """La acción del paso `k` se hizo y salió mal (la IA o la captura dicen «no» y lo abierto no tocaba): hay que volver
    atrás y rectificarla. Vive aquí, y no en rectify, para que el revisor y los pasos de ventana la lancen sin importar el
    motor. El mensaje es `why`."""

    def __init__(self, k, why):
        super().__init__(why)
        self.k, self.why = k, why


def load_student():
    try:
        lines = CONF.read_text(encoding="utf-8").split("\n")
    except OSError:
        lines = []
    return {k: (lines[i].strip() if i < len(lines) else "") for i, k in enumerate(STUDENT_VARS)}


def save_student(d):
    CONF.parent.mkdir(parents=True, exist_ok=True)
    CONF.write_text("\n".join(str(d.get(k, "")).replace("\n", " ").strip() for k in STUDENT_VARS) + "\n", encoding="utf-8")


def mem_load():
    try:
        data = json.loads((MEM / "soluciones.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}      # (tocado a mano con otra forma: como si no hubiera nada)


def mem_save(key, actions):
    data = mem_load()
    data[key] = actions[-3:]
    try:
        MEM.mkdir(parents=True, exist_ok=True)
        (MEM / "soluciones.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def kb_load():
    """El teclado que se ha visto que tiene cada máquina (cuando no es el elegido en los ajustes)."""
    try:
        return json.loads((MEM / "teclados.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def kb_save(name, layout):
    data = {**kb_load(), name: layout}
    try:
        MEM.mkdir(parents=True, exist_ok=True)
        (MEM / "teclados.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def icon_file(desc):
    slug = re.sub(r"[^a-z0-9]+", "-", vmlib.norm(desc)).strip("-")[:60] or "icono"
    return MEM / "iconos" / (slug + ".png")


def num(v, d):
    """El número que trae un paso («2,5» o «2.5»); `d` si viene vacío."""
    return float(v.replace(",", ".")) if v else d


# ---- el idioma de lo que se escribe (catalán, castellano o inglés): las mismas señales que `herramientas.idioma_texto`

PALABRAS_CA = set("""amb i els dels als pels usuari usuaris grup grups fitxer fitxers contrasenya contrasenyes comprovar
comprova comprovo comprovem afegir afegeixo sortida ordre ordres existeix mostra veig faig aquest aquesta aquests també
però perquè què és són seu seva nou nova poso instal·lar instal·lo paquet paquets xarxa finestra obrir obro tancar tanco
propietari només dins sense fer fet apartat activitat carpetes directori permisos surt servei
captures comanda comandes resultat resultats connectat connectats muntat recull veu veuen adreça""".split())
PALABRAS_ES = set("""los las con y usuario usuarios grupo grupos archivo archivos fichero ficheros contraseña contraseñas
comprobar compruebo comprueba comprobamos añadir añado salida orden órdenes existe muestra veo hago este esta estos
también pero porque qué está nuevo nueva pongo instalar instalo paquete paquetes red ventana abrir abro cerrar cierro
propietario solo sólo dentro sin hacer hecho apartado actividad carpetas directorio sale servicio
capturas comando comandos resultado resultados conectado conectados montado recoge dirección""".split())
PALABRAS_EN = set("""the and with of to is are this that create check folder file user users group permissions show
screenshot then for into from your it in on make sure""".split())

PROSA_MIN_PALABRAS = 30     # menos palabras de prosa que estas no dicen el idioma de un documento
PROSA_MIN_ES = 4            # señales de castellano que hacen falta (y el triple que las de catalán)
PROSA_MIN_EN = 6            # señales de inglés que hacen falta (y el triple que las de catalán y castellano juntas)


def puntos_idioma(texto):
    """(señales de catalán, señales de castellano) de un texto: palabras que solo existen en uno de los dos, l'/d'…,
    ç, à, è, ò, l·l, -ció (catalán) y ñ, á, ¿, ¡, -ción (castellano)."""
    t = str(texto or "").lower()
    ca = len(re.findall(r"\b[ldsmtn]['’](?=\w)", t)) + len(re.findall(r"[çàèòï]|l·l", t))
    es = len(re.findall(r"[ñá¿¡]", t))
    for w in re.findall(r"[a-zà-ÿ·]+", t.replace("'", " ").replace("’", " ")):
        ca += (w in PALABRAS_CA) + w.endswith(("ció", "cions"))
        es += (w in PALABRAS_ES) + w.endswith(("ción", "ciones"))
    return ca, es


def idioma_texto(texto, minimo=2):
    """"ca", "es" o "" (no se sabe): un idioma solo si tiene al menos `minimo` señales y el triple que el otro."""
    ca, es = puntos_idioma(texto)
    if ca >= minimo and ca >= 3 * es:
        return "ca"
    if es >= minimo and es >= 3 * ca:
        return "es"
    return ""


def idioma_largo(texto, minimo=2):
    """Como `idioma_texto`, pero también ve el inglés ("en"): al menos `minimo` (y 3) palabras solo inglesas y el triple
    que las de catalán y castellano juntas. "" si no se sabe."""
    t = str(texto or "")
    en = sum(w in PALABRAS_EN for w in re.findall(r"[a-z]+", t.lower()))
    ca, es = puntos_idioma(t)
    if en >= max(minimo, 3) and en >= 3 * (ca + es):
        return "en"
    return idioma_texto(t, minimo)


def idioma_de_prosa(textos):
    """El idioma ("ca", "es" o "en") en que está escrito un documento, a partir de su prosa (`textos`: una lista de
    cadenas; ni órdenes ni salidas de pantalla). Prudente: "ca" salvo que el castellano o el inglés ganen con claridad
    y haya texto de sobra: al menos `PROSA_MIN_PALABRAS` palabras; castellano con `PROSA_MIN_ES` señales y el triple
    que el catalán; inglés con `PROSA_MIN_EN` y el triple que catalán y castellano juntos. Corto, mezclado o vacío: "ca"."""
    t = " . ".join(str(x) for x in (textos or ()) if x)
    if len(re.findall(r"[^\W\d_]{2,}", t)) < PROSA_MIN_PALABRAS:
        return "ca"
    en = sum(w in PALABRAS_EN for w in re.findall(r"[a-z]+", t.lower()))
    ca, es = puntos_idioma(t)
    if en >= PROSA_MIN_EN and en >= 3 * (ca + es):
        return "en"
    if es >= PROSA_MIN_ES and es >= 3 * ca and es > en:
        return "es"
    return "ca"
