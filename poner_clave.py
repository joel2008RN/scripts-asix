"""Guarda tu clave de una IA en el archivo de claves sin que se vea en pantalla ni quede en el historial.

    .venv/bin/python poner_clave.py            (Gemini)
    .venv/bin/python poner_clave.py Groq       (otro servicio de la lista)
"""
import getpass
import json
import os
import sys

import ai

name = (sys.argv[1] if len(sys.argv) > 1 else "Gemini").lower()
path = ai.ensure_conf()
data = json.loads(path.read_text(encoding="utf-8"))
found = [s for s in data.get("servicios", []) if str(s.get("name", "")).lower().startswith(name)]
if not found:
    sys.exit("No hay ningún servicio con ese nombre. Los que hay: " + ", ".join(s.get("name", "?") for s in data.get("servicios", [])))
key = getpass.getpass(f"Pega la clave de {found[0]['name']} y pulsa Enter (no se verá): ").strip()
if not key:
    sys.exit("No has escrito nada: no cambio nada.")
found[0]["key"], found[0]["on"] = key, True
path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
os.chmod(path, 0o600)
print(f"Guardada y activada. Probando {found[0]['name']}…")
for row in ai.selftest():
    if row["name"] == found[0]["name"]:
        print("✅ contesta y acierta" if row["ok"] else "❌ " + row["why"], f"({row['secs']} s, {row['model']})")
