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
