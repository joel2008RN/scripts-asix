"""Pruebas de ayuda_orden.py: la ayuda de una orden está en UNA sola copia, la usan el Asistente (herramientas) y el
desatasco del motor (consulta) con los mismos nombres de siempre, y el módulo es neutro (no carga ni el motor ni el
Asistente). Lo que hacen las piezas ya lo prueban tests_herramientas (XAyuda) y tests_consulta (el manual de la máquina).
Sin máquinas, sin red y sin ventanas."""
import testkit  # noqa: F401  (lo primero: aísla los datos del alumno)
import ast
import subprocess
import sys
import unittest
from pathlib import Path

import ayuda_orden
import consulta
import herramientas

APP = Path(__file__).resolve().parent
FUNCIONES = ("_programas_de", "orden_ayuda", "_orden_ayuda_grep", "error_de_uso")
VALORES = ("_DELANTE", "_RE_PROGRAMA_AYUDA", "_RE_PALABRA_AYUDA", "_RE_CONFIG_AYUDA", "_CONFIG_AYUDA", "MAX_LINEAS_AYUDA",
           "_RUTAS_AYUDA", "_RE_ERROR_USO", "_RE_OPCION_MALA", "_RE_CONFIG_MALA", "_RE_NO_ENCONTRADO")


def definidos(archivo):
    """Los nombres que `archivo` define él mismo arriba del todo (funciones y asignaciones)."""
    arbol = ast.parse((APP / archivo).read_text(encoding="utf-8"))
    out = set()
    for n in arbol.body:
        if isinstance(n, (ast.FunctionDef, ast.ClassDef)):
            out.add(n.name)
        elif isinstance(n, ast.Assign):
            out |= {t.id for t in n.targets if isinstance(t, ast.Name)}
    return out


class UnaSolaCopia(unittest.TestCase):
    def test_herramientas_y_consulta_usan_la_misma(self):
        for nombre in FUNCIONES + VALORES:
            pieza = getattr(ayuda_orden, nombre)
            self.assertIs(getattr(herramientas, nombre), pieza, nombre)
            self.assertIs(getattr(consulta, nombre), pieza, nombre)

    def test_ninguno_la_vuelve_a_escribir(self):
        for archivo in ("herramientas.py", "consulta.py"):
            self.assertEqual(definidos(archivo) & set(FUNCIONES + VALORES), set(), archivo)
        self.assertTrue(set(FUNCIONES + VALORES) <= definidos("ayuda_orden.py"))

    def test_es_neutro_no_carga_ni_el_motor_ni_el_asistente(self):
        """Solo `re`: ni el motor, ni el Asistente, ni nada que toque máquinas (así no hay ciclos de importación)."""
        importa = set()
        for n in ast.walk(ast.parse((APP / "ayuda_orden.py").read_text(encoding="utf-8"))):
            if isinstance(n, ast.Import):
                importa |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                importa.add((n.module or "").split(".")[0])
        self.assertEqual(importa, {"re"})
        # y cargado solo, en un Python aparte, no arrastra nada del proyecto
        codigo = ("import sys; sys.path.insert(0, sys.argv[1]); import ayuda_orden; "
                  "print(' '.join(sorted(m for m in sys.modules if m in sys.argv[2:])))")
        propios = sorted(p.stem for p in APP.glob("*.py") if p.stem != "ayuda_orden")
        r = subprocess.run([sys.executable, "-I", "-c", codigo, str(APP), *propios], capture_output=True, text=True,
                           timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "")

    def test_las_piezas_hacen_lo_de_siempre(self):
        self.assertEqual(ayuda_orden._programas_de("sudo env A=1 nohup ls -l | grep a && cd /"),
                         ["sudo", "ls", "grep", "cd"])
        self.assertEqual(ayuda_orden.error_de_uso("ls --colour", "ls: unrecognized option '--colour'"),
                         ("ls", "--colour"))
        self.assertEqual(ayuda_orden.error_de_uso("ls", "todo bien"), None)
        self.assertTrue(ayuda_orden.orden_ayuda("scp", "-P").startswith("man scp 2>/dev/null | grep -m 4 -A 2 -- '-P'"))
        self.assertEqual(ayuda_orden.orden_ayuda("ipconfig", "", "Windows 11"), "")


if __name__ == "__main__":
    unittest.main()
