#!/usr/bin/env bash
# Instala Scripts ASIX en este ordenador (Ubuntu con VirtualBox). Se puede ejecutar las veces que haga falta.
#     bash instalar.sh
cd "$(dirname "$(readlink -f "$0")")" || exit 1
ok()   { echo "  ✅ $*"; }
warn() { echo "  ⚠️  $*"; }
fail() { echo "  ❌ $*"; exit 1; }

echo "1/5 · Comprobando el ordenador"
command -v apt-get >/dev/null || fail "Este instalador es para Ubuntu (o Debian). En otros sistemas, mira el README."
command -v python3 >/dev/null || fail "Falta Python 3."
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || fail "Hace falta Python 3.10 o más nuevo."
ok "Ubuntu y Python $(python3 -c 'import platform; print(platform.python_version())')"

echo "2/5 · Paquetes del sistema (te pedirá tu contraseña de administrador)"
PKGS="python3-venv curl wmctrl x11-utils x11-xserver-utils python3-gi gir1.2-gstreamer-1.0 gstreamer1.0-pipewire"
MISSING=""
for p in $PKGS; do dpkg -s "$p" >/dev/null 2>&1 || MISSING="$MISSING $p"; done
if [ -n "$MISSING" ]; then
  echo "  Faltan:$MISSING"
  sudo apt-get install -y $MISSING || warn "No se han podido instalar todos. Sin ellos no funciona la parte de Packet Tracer."
else
  ok "Ya estaban todos"
fi

echo "3/5 · VirtualBox"
if ! command -v VBoxManage >/dev/null; then
  warn "VirtualBox no está instalado. Instálalo desde https://www.virtualbox.org/wiki/Linux_Downloads y vuelve a ejecutar esto."
elif ! python3 -c 'import vboxapi' 2>/dev/null; then
  warn "VirtualBox está, pero le falta su pieza de Python (vboxapi). La trae el instalador de virtualbox.org:"
  warn "desinstala el de la tienda de Ubuntu e instala el de https://www.virtualbox.org/wiki/Linux_Downloads"
else
  ok "VirtualBox $(VBoxManage --version 2>/dev/null | cut -d_ -f1 | cut -dr -f1) con su pieza de Python"
fi

echo "4/5 · La aplicación (la primera vez descarga unos 300 MB y tarda unos minutos)"
[ -x .venv/bin/python ] || python3 -m venv --system-site-packages .venv || fail "No he podido crear la carpeta .venv"
.venv/bin/pip install -q --upgrade pip >/dev/null 2>&1
.venv/bin/pip install -q -r requirements.txt || fail "No se han podido descargar las piezas de Python. ¿Hay internet?"
ok "Piezas de Python instaladas"
chmod +x abrir.sh
if timeout 300 .venv/bin/python -m unittest tests >/tmp/scripts-asix-pruebas.log 2>&1; then
  ok "Las pruebas pasan"
else
  warn "Alguna prueba falla: mira /tmp/scripts-asix-pruebas.log (la app puede funcionar igualmente)"
fi

echo "5/5 · Acceso directo"
APPS="$HOME/.local/share/applications"
mkdir -p "$APPS"
cat > "$APPS/scripts-asix.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Scripts ASIX
Comment=Ejecuta prácticas en las máquinas virtuales
Exec="$PWD/abrir.sh"
Terminal=false
Categories=Education;
DESK
ok "«Scripts ASIX» ya sale en el menú de aplicaciones"

echo
echo "Listo. Para abrirla: búscala en el menú como «Scripts ASIX», o ejecuta  ./abrir.sh"
echo "Después:"
echo "  · En «Tus datos y teclado», pon tu nombre y el usuario de la máquina virtual."
echo "  · En cada máquina de VirtualBox: Configuración → Sistema → Dispositivo apuntador → «Tableta USB»."
echo "  · Sube a Claude la skill:  skill/codi-practica-asix.skill"
echo "  · Opcional, la IA que revisa (gratis, con tu clave):  .venv/bin/python poner_clave.py"
