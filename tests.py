"""Puerta única de las pruebas: lanza todos los `tests_*.py` de esta carpeta. Ninguna necesita una máquina virtual.

    .venv/bin/python -m unittest tests                  # todas
    .venv/bin/python -m unittest tests_steps_term -v    # solo un área (el nombre del archivo, sin «.py»)

Cada área tiene su archivo (`tests_vm.py`, `tests_ai.py`, `tests_recover.py`…) y lo que comparten está en `testkit.py`.
"""
import testkit  # noqa: F401
import unittest
from pathlib import Path


def load_tests(loader, tests, pattern):
    if pattern:      # la ha encontrado un «discover» (o `python -m unittest` a secas), que ya recoge él cada tests_*.py
        return tests
    return loader.discover(str(Path(__file__).resolve().parent), pattern="tests_*.py")


if __name__ == "__main__":
    unittest.main()
