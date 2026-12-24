"""El repositorio es PÚBLICO: aquí se comprueba que nada de lo que se subiría lleva claves de API, testigos ni correos.

Se recorre lo que git subiría (lo ya seguido más lo nuevo que no está en .gitignore); sin git, todos los archivos de texto
del proyecto menos .venv y __pycache__. También la carpeta de este PC (la del usuario que pasa las pruebas): una ruta así
dentro de un archivo diría el nombre de quien lo escribió. Esa ruta se mira en el momento: no queda escrita aquí.
"""
import testkit  # noqa: F401  (antes que nada: datos y claves a una carpeta temporal)

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parent
EXTENSIONES = {".py", ".md", ".js", ".html", ".css", ".sh", ".svg", ".json", ".txt"}
FUERA = {".venv", "__pycache__", ".git", "node_modules"}

# Lo que delata un secreto. (Escritas de forma que estas mismas líneas no casen con ellas.)
PATRONES = {
    "clave de Gemini/Google": re.compile(r"AIza[0-9A-Za-z_\-]{30,}"),
    "clave de NVIDIA": re.compile(r"nvapi-[A-Za-z0-9_\-]{20,}"),
    "clave sk-": re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}"),
    "testigo de GitHub": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"),
    "testigo de Slack": re.compile(r"\bxox[abposr]-[A-Za-z0-9\-]{10,}"),
    "correo": re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}\b"),
}
# Correos de ejemplo que sí pueden salir (dominios reservados para ejemplos y pruebas).
CORREOS_PERMITIDOS = re.compile(r"@(?:[\w\-]+\.)*(?:example\.(?:com|org|net)|ejemplo\.(?:com|es|cat)|exemple\.cat"
                                r"|[\w\-]+\.(?:example|invalid|test|localhost|local))$", re.I)


def archivos(carpeta):
    """Los archivos de texto que se subirían de `carpeta`: con git, `git ls-files` (seguidos y nuevos no ignorados); sin
    git, todos menos .venv, __pycache__ y .git."""
    carpeta = Path(carpeta)
    nombres = None
    if shutil.which("git") and (carpeta / ".git").exists():
        try:
            out = subprocess.run(["git", "-C", str(carpeta), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                                 capture_output=True, timeout=30, check=True).stdout
            nombres = [n for n in out.decode("utf-8", "replace").split("\0") if n]
        except (OSError, subprocess.SubprocessError):
            nombres = None
    if nombres is None:
        nombres = []
        for raiz, dirs, files in os.walk(carpeta):
            dirs[:] = [d for d in dirs if d not in FUERA]
            nombres += [str((Path(raiz) / f).relative_to(carpeta)) for f in files]
    out = []
    for n in sorted(set(nombres)):
        ruta = carpeta / n
        if ruta.suffix.lower() in EXTENSIONES and ruta.is_file() and not FUERA & set(Path(n).parts):
            out.append(ruta)
    return out


def buscar(carpeta, casa=None):
    """[(ruta relativa, número de línea, qué)] de todo lo que parece un secreto, un correo o la carpeta de este PC."""
    casa = str(Path.home()) if casa is None else casa
    mirar_casa = len(casa) > 6 and casa not in ("/root",)      # «/home/x» corto o /root dirían poco y darían falsos avisos
    hallado = []
    for ruta in archivos(carpeta):
        try:
            texto = ruta.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        rel = str(ruta.relative_to(carpeta))
        for n, linea in enumerate(texto.splitlines(), 1):
            for que, patron in PATRONES.items():
                for m in patron.finditer(linea):
                    if que == "correo" and CORREOS_PERMITIDOS.search(m.group(0)):
                        continue
                    hallado.append((rel, n, que))
            if mirar_casa and casa + "/" in linea:
                hallado.append((rel, n, "ruta de la carpeta de este PC"))
    return hallado


class RepoPublico(unittest.TestCase):
    def test_nada_secreto_en_el_proyecto(self):
        hallado = buscar(APP)
        self.assertEqual(hallado, [], "Esto no puede subirse a un repositorio público:\n" +
                         "\n".join(f"  {r}:{n}: {q}" for r, n, q in hallado))

    def test_detecta_lo_metido_a_proposito(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "bien.py").write_text("CLAVE = 'clave-de-prueba'\ncorreo = 'alumne" + "@" + "example.com'\n", encoding="utf-8")
            (d / "mal.md").write_text("la mía: " + "nvap" + "i-" + "Ab3" * 10 + "\n", encoding="utf-8")
            (d / "mal.json").write_text('{"k": "' + "AI" + "za" + "x" * 35 + '"}\n', encoding="utf-8")
            (d / "correo.txt").write_text("escribe a " + "alguien" + "@" + "gmail.com\n", encoding="utf-8")
            (d / "ruta.sh").write_text("cd /home/alguien-de-prueba/proyecto\n", encoding="utf-8")
            (d / "imagen.png").write_bytes(b"nvap" + b"i-" + b"x" * 30)      # no es de texto: no se mira
            (d / ".venv").mkdir()
            (d / ".venv" / "otro.py").write_text("nvap" + "i-" + "y" * 30, encoding="utf-8")
            hallado = buscar(d, casa="/home/alguien-de-prueba")
            self.assertEqual(sorted(hallado), [("correo.txt", 1, "correo"), ("mal.json", 1, "clave de Gemini/Google"),
                                               ("mal.md", 1, "clave de NVIDIA"),
                                               ("ruta.sh", 1, "ruta de la carpeta de este PC")])

    def test_estas_lineas_no_se_delatan_solas(self):
        hallado = [h for h in buscar(APP) if h[0] == Path(__file__).name]
        self.assertEqual(hallado, [])


if __name__ == "__main__":
    unittest.main()
