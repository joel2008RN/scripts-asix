#!/usr/bin/env bash
# Abre Scripts ASIX: arranca el servidor local si hace falta y abre la ventana.
cd "$(dirname "$(readlink -f "$0")")" || exit 1
URL="http://127.0.0.1:8765/"
if ! curl -s -o /dev/null --max-time 1 "$URL"; then
  nohup .venv/bin/python server.py >/dev/null 2>&1 &
  for _ in $(seq 1 30); do curl -s -o /dev/null --max-time 1 "$URL" && break; sleep 0.2; done
fi
if command -v google-chrome >/dev/null; then
  exec google-chrome --app="$URL" --window-size=1400,850 >/dev/null 2>&1
else
  exec xdg-open "$URL"
fi
