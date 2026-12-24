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
# la pieza que lee la pantalla (rapidocr-onnxruntime) solo se instala hasta Python 3.12
PYV=$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')
PYMIN=${PYV#*.}
{ [ "${PYV%%.*}" = 3 ] && [ "$PYMIN" -ge 10 ]; } 2>/dev/null || fail "Hace falta Python 3.10, 3.11 o 3.12 (tienes el $PYV)."
[ "$PYMIN" -le 12 ] || fail "Tu Python $PYV es demasiado nuevo para la pieza que lee la pantalla, que solo funciona hasta Python 3.12. Por ahora la aplicación necesita un Ubuntu con Python 3.10, 3.11 o 3.12 (Ubuntu 22.04 o 24.04)."
ok "Ubuntu y Python $(python3 -c 'import platform; print(platform.python_version())')"

echo "2/5 · Paquetes del sistema (te pedirá tu contraseña de administrador)"
PKGS="python3-venv curl wmctrl x11-utils x11-xserver-utils python3-gi gir1.2-gstreamer-1.0 gstreamer1.0-pipewire zstd"
MISSING=""
for p in $PKGS; do dpkg -s "$p" >/dev/null 2>&1 || MISSING="$MISSING $p"; done
if [ -n "$MISSING" ]; then
  echo "  Faltan:$MISSING"
  sudo apt-get install -y $MISSING || warn "No se han podido instalar todos los paquetes."
  # Qué se pierde sin cada pieza: no es lo mismo. zstd coloca la IA integrada; las demás, la parte de Packet Tracer.
  SIN_ZSTD=""
  SIN_OTROS=""
  for p in $MISSING; do
    dpkg -s "$p" >/dev/null 2>&1 && continue
    if [ "$p" = zstd ]; then SIN_ZSTD=1; else SIN_OTROS="$SIN_OTROS $p"; fi
  done
  [ -z "$SIN_OTROS" ] || warn "Siguen sin instalar:$SIN_OTROS. Sin ellos no funciona la parte de Packet Tracer."
  [ -z "$SIN_ZSTD" ] || warn "Sigue sin instalar zstd. Sin él la aplicación no ofrece la IA integrada (las claves gratuitas funcionan igual)."
else
  ok "Ya estaban todos"
fi
# Los de la ventana propia (WebKit) y de leer enunciados en PDF (pdftotext) van aparte: si este Ubuntu no los tiene,
# la aplicación funciona igual (se abre en Chrome o en el navegador; los PDF no se pueden adjuntar).
EXTRA="gir1.2-webkit2-4.1 poppler-utils"
MISSING=""
for p in $EXTRA; do dpkg -s "$p" >/dev/null 2>&1 || MISSING="$MISSING $p"; done
if [ -n "$MISSING" ]; then
  echo "  Para la ventana propia y los PDF faltan:$MISSING"
  if sudo apt-get install -y $MISSING; then
    ok "Ventana propia y lector de PDF instalados"
  else
    warn "No se han podido instalar. La aplicación se abrirá en Chrome o en el navegador, y los PDF no se podrán adjuntar."
  fi
fi

echo "3/5 · VirtualBox"
if ! command -v VBoxManage >/dev/null; then
  warn "VirtualBox no está instalado. Instálalo desde https://www.virtualbox.org/wiki/Linux_Downloads y vuelve a ejecutar esto."
elif ! python3 -c 'import vboxapi' 2>/dev/null; then
  warn "VirtualBox está, pero le falta su pieza de Python (vboxapi)."
  case "$(VBoxManage --version 2>/dev/null)" in
    *_Ubuntu*|*_Debian*)      # el de la tienda de Ubuntu lleva esa palabra en su número de versión
      warn "Es el VirtualBox de la tienda de Ubuntu, que no la trae: desinstálalo e instala el de"
      warn "https://www.virtualbox.org/wiki/Linux_Downloads (el paso a paso está en INSTALAR.md, paso 2)." ;;
    *)                        # el paquete de virtualbox.org la trae dentro, hecha para el Python de UNA versión de Ubuntu
      warn "La trae dentro el paquete de virtualbox.org hecho para tu versión de Ubuntu: suele faltar si se instaló"
      warn "el de otra versión o si Ubuntu se actualizó después. Vuelve a instalar VirtualBox encima (no pierdes"
      warn "tus máquinas): INSTALAR.md, paso 2, «Comprueba la pieza de Python»." ;;
  esac
else
  ok "VirtualBox $(VBoxManage --version 2>/dev/null | cut -d_ -f1 | cut -dr -f1) con su pieza de Python"
fi

echo "4/5 · La aplicación (la primera vez descarga unos 300 MB y tarda unos minutos)"
[ -x .venv/bin/python ] || python3 -m venv --system-site-packages .venv || fail "No he podido crear la carpeta .venv"
.venv/bin/pip install -q --upgrade pip >/dev/null 2>&1
.venv/bin/pip install -q -r requirements.txt || fail "No se han podido instalar las piezas de Python: mira el mensaje de arriba (¿hay internet?)."
ok "Piezas de Python instaladas"
chmod +x abrir.sh
# Solo unas pruebas rápidas (unos 20 s): las de la ventana, el servidor, el validador y lo que protege al alumno.
# La batería entera tarda más de 5 minutos; se pasa a mano:  .venv/bin/python -m unittest tests
LOG="${TMPDIR:-/tmp}/scripts-asix-pruebas.log"
PRUEBAS="tests_dsl tests_server tests_skill tests_peligro tests_conversaciones tests_asistente_server tests_ventana"
timeout 180 .venv/bin/python -m unittest $PRUEBAS >"$LOG" 2>&1
case $? in
  0)   ok "Las pruebas rápidas pasan" ;;
  124) warn "Las pruebas rápidas tardan demasiado en este ordenador y las he cortado a los 3 minutos: no es un fallo." ;;
  *)   warn "Alguna prueba rápida falla: mira $LOG (la app puede funcionar igualmente)" ;;
esac

echo "5/5 · Acceso directo con su icono"
APPS="$HOME/.local/share/applications"
ICONS="$HOME/.local/share/icons/hicolor"
mkdir -p "$APPS" "$ICONS/scalable/apps"
if cp web/icono.svg "$ICONS/scalable/apps/scripts-asix.svg"; then
  ok "Icono copiado"
else
  warn "No he podido copiar el icono: el acceso directo saldrá con uno genérico"
fi
# En la línea Exec de un .desktop, dentro de las comillas, \ " ` $ van con dos barras delante (cuatro para la barra) y
# el % se escribe %%: si no, una carpeta como «Mis prácticas 100%» o «curso "23-24"» deja un icono que no abre nada.
NL='
'
case "$PWD" in
  *"$NL"*) warn "La carpeta de la aplicación tiene un salto de línea en el nombre: no puedo hacer el acceso directo. Ábrela con  ./abrir.sh" ;;
  *)
RUTA_EXEC=$(printf '%s' "$PWD/abrir.sh" | sed -e 's/\\/\\\\\\\\/g' -e 's/["`$]/\\\\&/g' -e 's/%/%%/g')
# StartupWMClass = el nombre que se pone la ventana (ventana.py): así el escritorio la junta con este lanzador
cat > "$APPS/scripts-asix.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Scripts ASIX
Comment=Pregunta dudas y haz prácticas en tus máquinas virtuales
Exec="$RUTA_EXEC"
Icon=scripts-asix
Terminal=false
Categories=Education;
StartupWMClass=scripts-asix
DESK
command -v update-desktop-database >/dev/null && update-desktop-database "$APPS" >/dev/null 2>&1
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -f -t "$ICONS" >/dev/null 2>&1
ok "«Scripts ASIX» ya sale en el menú de aplicaciones"
    ;;
esac

echo
echo "Listo. Para abrirla: búscala en el menú como «Scripts ASIX», o ejecuta  ./abrir.sh"
echo "Después:"
echo "  · Para hablar con el Asistente tienes dos salidas, en la aplicación, «Ajustes»:"
echo "      - pega tu clave gratuita de Gemini o de NVIDIA (si no tienes ninguna, te explica en tres pasos cómo sacarla), o"
echo "      - instala la IA integrada desde Ajustes, sin clave (se baja una vez, desde la propia aplicación; no la baja este instalador)."
echo "  · En «Código» → «Tus datos y teclado», pon tu nombre y el usuario de la máquina virtual."
echo "  · En cada máquina de VirtualBox: Configuración → Sistema → Dispositivo apuntador → «Tableta USB»."
echo "  · Para actualizar más adelante: cierra la aplicación,  git pull  y vuelve a ejecutar  bash instalar.sh"
echo "  · Opcional, si usas Claude: puedes subirle la skill  skill/codi-practica-asix.skill"
