# Instalar Scripts ASIX en Ubuntu, paso a paso

Este manual deja la aplicación funcionando en un Ubuntu de escritorio partiendo de cero, orden a orden. Vale para **Ubuntu 22.04 y 24.04** en un ordenador de 64 bits con procesador Intel o AMD. Tardas unos 20 minutos y necesitas internet y tu contraseña de administrador.

**Cómo seguirlo.** Abre una terminal con `Ctrl+Alt+T`. Copia cada recuadro, pégalo en la terminal con `Ctrl+Mayús+V` y pulsa Intro. Las órdenes que empiezan por `sudo` te piden tu contraseña: mientras la escribes no se ve nada, es normal.

Scripts ASIX es una **aplicación con su propia ventana**: al acabar la abrirás desde el menú de aplicaciones, no desde el navegador.

## Si ya tienes VirtualBox 7 de virtualbox.org

Con estas tres órdenes basta. Si no lo tienes, o no sabes cuál tienes, sigue el manual desde el paso 0.

```bash
sudo apt update && sudo apt install -y git
```

```bash
git clone https://github.com/joel2008RN/scripts-asix.git ~/scripts-asix
```

```bash
bash ~/scripts-asix/instalar.sh
```

Si el instalador avisa de que a VirtualBox le falta su pieza de Python, haz «Comprueba la pieza de Python» del paso 2 y vuelve a ejecutarlo.

## Paso 0 · Comprueba tu Ubuntu

```bash
lsb_release -ds
```

Tiene que decir Ubuntu 22.04 o 24.04.

```bash
python3 --version
```

Tiene que decir Python 3.10, 3.11 o 3.12 (es el que traen esos dos Ubuntu). Con un Python más nuevo la aplicación todavía no se puede instalar, y el instalador te lo dirá.

```bash
df -h ~
```

Mira la columna «Disp»: la aplicación ocupa 1 GB aproximadamente. Si además vas a instalar la IA integrada (paso 7), hacen falta entre 12 y 14 GB libres en el momento de instalarla (ya instalada ocupa entre 4 y 7 GB).

## Paso 1 · Los paquetes del sistema

```bash
sudo apt update
```

```bash
sudo apt install -y git curl wget python3-venv python3-setuptools python3-gi wmctrl x11-utils x11-xserver-utils gir1.2-gstreamer-1.0 gstreamer1.0-pipewire zstd gir1.2-webkit2-4.1 poppler-utils
```

Para qué sirve cada uno:

| Paquete | Para qué |
|---|---|
| `git` | Descargar la aplicación y actualizarla |
| `python3-venv` | La carpeta propia donde la aplicación guarda sus piezas de Python |
| `python3-setuptools` | Una ayuda de Python que el instalador de VirtualBox puede necesitar para colocar su pieza de Python. Por eso va **antes** del paso 2 |
| `python3-gi`, `gir1.2-webkit2-4.1` | La ventana propia de la aplicación |
| `wmctrl`, `x11-utils`, `x11-xserver-utils`, `gir1.2-gstreamer-1.0`, `gstreamer1.0-pipewire` | Manejar ventanas y la parte de Packet Tracer |
| `zstd` | Colocar la IA integrada, si la instalas |
| `poppler-utils` | Leer los enunciados que adjuntes en PDF |
| `curl`, `wget` | Descargas (la clave de VirtualBox del paso 2, entre otras) |

Si alguno ya estaba instalado, no pasa nada: `apt` lo salta.

## Paso 2 · VirtualBox 7, el de virtualbox.org

La aplicación maneja tus máquinas a través de una pieza de Python que solo trae el VirtualBox de virtualbox.org. **El de la tienda de Ubuntu no sirve.**

Primero mira qué tienes:

```bash
VBoxManage --version
```

- Si responde con un número que empieza por `7.` y **no** lleva la palabra `Ubuntu`, ya tienes el bueno: salta a «Comprueba la pieza de Python».
- Si el número lleva `_Ubuntu`, es el de la tienda. Quítalo con la orden de abajo (tus máquinas virtuales no se borran) y sigue con la instalación.
- Si dice que no encuentra la orden, no lo tienes: sigue con la instalación.
- Si el número empieza por `6.`, es una versión antigua: sigue con la instalación, que la cambia por la 7 sin tocar tus máquinas.

```bash
sudo apt remove -y virtualbox virtualbox-qt virtualbox-dkms
```

### Instalarlo

Al instalarse, VirtualBox prepara una pieza para el núcleo de Linux, y para eso necesita el compilador y las cabeceras de tu núcleo. Normalmente `apt` los trae solo, pero con esta orden no falla:

```bash
sudo apt install -y gcc make linux-headers-$(uname -r)
```

Las cuatro siguientes son las órdenes oficiales de virtualbox.org. La primera guarda la clave con la que firman sus paquetes; la segunda añade su almacén de paquetes para tu versión de Ubuntu.

```bash
wget -O- https://www.virtualbox.org/download/oracle_vbox_2016.asc | sudo gpg --yes --output /usr/share/keyrings/oracle-virtualbox-2016.gpg --dearmor
```

```bash
echo "deb [arch=amd64 signed-by=/usr/share/keyrings/oracle-virtualbox-2016.gpg] https://download.virtualbox.org/virtualbox/debian $(. /etc/os-release && echo "$VERSION_CODENAME") contrib" | sudo tee /etc/apt/sources.list.d/virtualbox.list
```

```bash
sudo apt update
```

```bash
sudo apt install -y virtualbox-7.2
```

### Comprueba la pieza de Python

```bash
python3 -c "import vboxapi; print('La pieza de Python de VirtualBox está')"
```

Si sale ese mensaje, sigue con el paso 3. Si sale `ModuleNotFoundError`, la pieza no está donde tu Python la busca. Viene dentro del paquete de VirtualBox hecho para tu versión de Ubuntu, así que suele faltar si instalaste el paquete de otra versión o si actualizaste Ubuntu después. Se arregla volviendo a instalar VirtualBox encima (no pierdes tus máquinas); la primera orden solo asegura la ayuda de Python del paso 1:

```bash
sudo apt install -y python3-setuptools
```

```bash
sudo apt install --reinstall -y virtualbox-7.2
```

Si instalaste VirtualBox con un archivo `.deb` que te bajaste a mano, la segunda orden es con ese archivo: `sudo apt install --reinstall -y ./nombre-del-archivo.deb`.

Si la pieza sigue faltando, repite las órdenes de la clave y del almacén de este mismo paso (dejan puesto el almacén de tu versión de Ubuntu), después `sudo apt update` y otra vez la orden de reinstalar.

## Paso 3 · Descarga la aplicación

```bash
git clone https://github.com/joel2008RN/scripts-asix.git ~/scripts-asix
```

```bash
cd ~/scripts-asix
```

Queda en la carpeta `scripts-asix` de tu carpeta personal. Si `git` responde que esa carpeta ya existe, es que ya la habías descargado: salta a «Actualizar». Si la quieres en otro sitio, cambia `~/scripts-asix` por la carpeta que prefieras, aquí y en el resto del manual.

## Paso 4 · Instálala

```bash
bash instalar.sh
```

El instalador hace cinco cosas y te las va contando:

1. Comprueba tu Ubuntu y tu Python.
2. Mira si falta algún paquete del paso 1 y lo instala. Solo en ese caso pide tu contraseña.
3. Comprueba VirtualBox y su pieza de Python.
4. Descarga las piezas de Python de la aplicación (la primera vez son unos 300 MB y tarda unos minutos) y pasa unas pruebas rápidas de unos 20 segundos.
5. Pone «Scripts ASIX» en el menú de aplicaciones, con su icono.

Una línea con ✅ es que ese paso ha ido bien. Una línea con ⚠️ es un aviso: léelo, dice qué falta y qué dejará de funcionar. Puedes ejecutar el instalador las veces que haga falta.

### Lo mismo, a mano

Solo si el instalador se para en el punto 4 y quieres ver qué falla. Dentro de la carpeta de la aplicación:

```bash
python3 -m venv --system-site-packages .venv
```

```bash
.venv/bin/pip install --upgrade pip
```

```bash
.venv/bin/pip install -r requirements.txt
```

```bash
chmod +x abrir.sh
```

Con eso ya se abre con `./abrir.sh`. Para tener el icono en el menú, vuelve a ejecutar `bash instalar.sh`.

## Paso 5 · Ábrela

Búscala en el menú de aplicaciones como «Scripts ASIX», o ábrela desde la terminal:

```bash
~/scripts-asix/abrir.sh
```

Se abre en su propia ventana. Al cerrar la ventana, la aplicación se apaga.

## Paso 6 · Prepara cada máquina virtual

La aplicación necesita que cada máquina tenga el ratón en modo «Tableta USB». Se pone una vez por máquina, **con la máquina apagada**.

Mira cómo se llaman tus máquinas:

```bash
VBoxManage list vms
```

Y, para cada una, cambiando el nombre por el suyo:

```bash
VBoxManage modifyvm "NOMBRE DE LA MÁQUINA" --mouse=usbtablet
```

Para comprobarlo:

```bash
VBoxManage showvminfo "NOMBRE DE LA MÁQUINA" --machinereadable | grep hidpointing
```

Tiene que responder `hidpointing="usbtablet"`. También se puede hacer con el ratón, en VirtualBox: Configuración → Sistema → Dispositivo apuntador → «Tableta USB».

Cuando ya tengas el Asistente en marcha, también se lo puedes pedir a él («pon el ratón en Tableta USB en el servidor»): con la máquina apagada, te enseña lo que va a cambiar y lo cambia si le dices que sí.

## Paso 7 · Dale una IA al Asistente

Esto ya se hace dentro de la aplicación, en «Ajustes». Elige una de las dos salidas; las dos son gratuitas:

- **Una clave gratuita** de Gemini (se saca en aistudio.google.com/apikey) o de NVIDIA (en build.nvidia.com). La pegas en «Ajustes» y pulsas «Probar».
- **La IA integrada**, que no pide clave ni cuenta. Pulsas «Instalar» en «Ajustes» y la aplicación la baja y la coloca sola, sin contraseña de administrador. Necesita al menos 8 GB de memoria RAM. Baja unos 5,6 GB. Ya instalada ocupa unos 7 GB si tu ordenador tiene gráfica NVIDIA (va rápida) y unos 4 GB si no la tiene (va más despacio). Para instalarla hacen falta entre 12 y 14 GB libres en el disco, porque necesita sitio para bajarla y colocarla. La aplicación te dice las cifras de tu ordenador antes de empezar.

Con la IA integrada funciona el Asistente entero. El revisor de la pestaña «Código» sigue necesitando una clave gratuita.

**Opcional, una clave gratuita del buscador** (se saca en dashboard.exa.ai/mcp-key, sin tarjeta). No es un motor de IA: solo evita que el buscador de la web te corte cuando buscáis muchos desde la misma conexión, por ejemplo en clase. La pegas en «Ajustes», en «Buscar en internet». Si no la pones, todo funciona igual.

Después, en la pestaña «Código» → «Tus datos y teclado», pon tu nombre y el usuario de la máquina virtual.

## Packet Tracer (opcional)

Si tus prácticas usan Packet Tracer, instálalo como indica Cisco (se descarga con tu cuenta de NetAcad). Está probado con Packet Tracer 9, y la aplicación lo busca donde lo deja el instalador de Cisco. Necesita el escritorio de Ubuntu de siempre (GNOME) y, la primera vez, Ubuntu te pedirá permiso para compartir la pantalla: acéptalo. El detalle está en el apartado «Packet Tracer» del [README](README.md).

## Actualizar

Cierra la aplicación y:

```bash
cd ~/scripts-asix
```

```bash
git pull
```

```bash
bash instalar.sh
```

Tus conversaciones, tus claves y tus datos no se pierden: están fuera de esa carpeta.

## Desinstalar

Cierra antes la aplicación. Después borra la aplicación y su icono (si la pusiste en otra carpeta, borra esa en lugar de `~/scripts-asix`):

```bash
cd ~
```

```bash
rm -rf ~/scripts-asix
```

```bash
rm -f ~/.local/share/applications/scripts-asix.desktop ~/.local/share/icons/hicolor/scalable/apps/scripts-asix.svg
```

Tus datos de la aplicación: conversaciones, claves guardadas, ajustes, las prácticas que guardaste en la pestaña «Código» y la IA integrada. **Esto no se puede deshacer:**

```bash
rm -rf ~/.local/share/scripts-asix ~/.config/scripts-asix-ia.json ~/.config/practiques-asix.conf
```

Los documentos Word que te ha ido entregando están en la carpeta `practiques` de tu carpeta personal y no se tocan. VirtualBox y tus máquinas tampoco.

## Si algo falla

| Qué ves | Qué hacer |
|---|---|
| `E: No se ha podido localizar el paquete virtualbox-7.2` (en inglés, `Unable to locate package`) | Falta el almacén de virtualbox.org: repite las dos primeras órdenes de «Instalarlo» (paso 2) y después `sudo apt update` |
| El instalador dice que tu Python es demasiado nuevo | Tu Ubuntu es posterior al 24.04. Por ahora la aplicación necesita Ubuntu 22.04 o 24.04 |
| «VirtualBox no está instalado» | Haz el paso 2 y vuelve a ejecutar `bash instalar.sh` |
| «VirtualBox está, pero le falta su pieza de Python (vboxapi)» | Haz «Comprueba la pieza de Python» del paso 2 y vuelve a ejecutar `bash instalar.sh` |
| «No se han podido instalar las piezas de Python» | Suele ser internet. Compruébalo y vuelve a ejecutar `bash instalar.sh`: no repite lo que ya estaba hecho |
| «Siguen sin instalar: …» | Repite la orden larga del paso 1 y lee el error que dé `apt` |
| «Alguna prueba rápida falla» | Mira `/tmp/scripts-asix-pruebas.log`. La aplicación puede funcionar igualmente |
| La aplicación se abre en el navegador y no en su ventana | Falta la pieza de la ventana: `sudo apt install -y gir1.2-webkit2-4.1` y vuelve a abrirla |
| «El puerto 8765 lo usa otro programa» | Ábrela en otro puerto: `SCRIPTS_ASIX_PORT=8770 ~/scripts-asix/abrir.sh` |
| «La aplicación no ha podido arrancar» | El aviso enseña el motivo. Entero está en `~/.local/share/scripts-asix/servidor.log` |
| VirtualBox no arranca las máquinas y habla de «Kernel driver not installed» | A VirtualBox le falta su pieza del núcleo. Repite la orden de `gcc make linux-headers` del paso 2 y después ejecuta `sudo /sbin/vboxconfig`. Si tu ordenador tiene activado el arranque seguro (Secure Boot), ese mismo programa te dirá que hay que firmar la pieza: sigue lo que diga, o desactiva el arranque seguro en la BIOS |

Más problemas del día a día, en «Problemas frecuentes» del [README](README.md).
