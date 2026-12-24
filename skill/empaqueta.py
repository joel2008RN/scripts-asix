#!/usr/bin/env python3
"""Rehace skill/codi-practica-asix.skill: un zip con la carpeta codi-practica-asix/ dentro.

Sin __pycache__ ni archivos ocultos, en orden alfabético y con fechas fijas: si el contenido no cambia, el zip tampoco.
Uso: python skill/empaqueta.py
"""
import zipfile
from pathlib import Path

AQUI = Path(__file__).resolve().parent
CARPETA = AQUI / "codi-practica-asix"
DESTINO = AQUI / "codi-practica-asix.skill"
FECHA = (2026, 1, 1, 0, 0, 0)


def archivos():
    """Los archivos de la skill (ruta relativa a `skill/`), sin ocultos ni __pycache__."""
    out = []
    for p in sorted(CARPETA.rglob("*")):
        rel = p.relative_to(AQUI)
        if p.is_file() and not any(x.startswith(".") or x == "__pycache__" for x in rel.parts):
            out.append(rel)
    return out


def main():
    with zipfile.ZipFile(DESTINO, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in archivos():
            info = zipfile.ZipInfo(rel.as_posix(), FECHA)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, (AQUI / rel).read_bytes())
    print(f"{DESTINO.name}: {len(archivos())} archivos")


if __name__ == "__main__":
    main()
