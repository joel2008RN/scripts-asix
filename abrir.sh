#!/usr/bin/env bash
# Abre Scripts ASIX en su propia ventana. ventana.py arranca el servidor local (o usa el que ya esté abierto)
# y lo apaga al cerrar la ventana.
# Va con el Python DEL SISTEMA, no con el del .venv: el del sistema es el que trae la ventana nativa (GTK + WebKit).
cd "$(dirname "$(readlink -f "$0")")" || exit 1
if [ -x /usr/bin/python3 ]; then
  exec /usr/bin/python3 ventana.py "$@"
fi
exec python3 ventana.py "$@"
