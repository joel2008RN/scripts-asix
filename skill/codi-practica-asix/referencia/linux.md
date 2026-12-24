# Linux: Ubuntu (servidor i escriptori), Kali i Debian

Les comandes de base (`executa`, sudo, `escriu`, `fitxer`, errors buscats) són a `terminal.md`. Aquí hi ha el que és propi de Linux. Els textos de les finestres de GNOME són els de l'Ubuntu en castellà (comprovats a la màquina, tret del que porti «(sense provar)»).

## Usuaris i grups
- `useradd`, `usermod`, `groupadd`, `chmod` i `chown` no escriuen res si van bé: comprova l'efecte amb una segona comanda (`grep` a `/etc/passwd`, `id`, `ls -l`) i fes `ha_de_sortir` sobre aquesta.
- `useradd -m -d /home/X -s /bin/bash X`: `-m` crea la home, `-d` la ruta, `-s` el shell. Contrasenya: vegeu `terminal.md` (shell de root + `passwd`, o `chpasswd`).
- `usermod -g G X` canvia el grup primari; `usermod -aG G X` n'afegeix un de secundari i no es nota fins que l'usuari torna a entrar (`su - X`). Administrador a Ubuntu: grup `sudo`.
- Les homes d'Ubuntu neixen amb `drwxr-x---`: un altre usuari no pot entrar-hi encara que el fitxer sigui 644. Per demostrar permisos de fitxer fes servir `/tmp` o canvia abans els de la carpeta.
- `chage -l X` mostra la caducitat; `chage -d 0 X` obliga a canviar la contrasenya al proper inici (no el posis abans de provar l'usuari). Neteja en aquest ordre: usuaris amb `userdel -r` i després els grups. L'avís «mail spool not found» de `userdel -r` no és cap error.

```bash
executa "sudo useradd -m -d /home/alumne1 -s /bin/bash alumne1"
executa "grep alumne1 /etc/passwd"
ha_de_sortir "alumne1:x:"
executa "sudo groupadd grupprova"
executa "sudo usermod -aG grupprova alumne1"
executa "su - alumne1"
escriu "Practica2027!"
executa "groups"
ha_de_sortir "grupprova"
executa "exit"
executa "sudo chage -l alumne1"
executa "sudo chage -d 0 alumne1"
```

## Permisos
- `chmod 770 f`, `chmod u+x f`, `chown usuari:grup f`, `chgrp grup f` (de root: `sudo su` i després la comanda sense sudo).
- ACL, quan l'enunciat les demana (sense provar si `acl` ve instal·lat):

```bash
executa "sudo apt install -y acl" 120
executa "touch /tmp/informe.txt"
executa "setfacl -m u:alumne2:r /tmp/informe.txt"
executa "getfacl /tmp/informe.txt"
ha_de_sortir "user:alumne2:r--"
executa "umask"
```

## Servidor sense escriptori (Ubuntu Server)
- La pantalla ÉS la terminal: cap `obre`, cap drecera. `vm` + `terminal` i `executa`. Si cal iniciar sessió (`login:`), l'aplicació demana l'alumne i segueix sola.
- No té retrocés de pantalla: una sortida llarga fa pujar la comanda. Fes sortides curtes (`| head -20`, `| tail`, `| wc -l`, `tree -L 2 ~`) o `executa_tot`.
- La consola s'omple de vegades d'avisos del nucli: l'aplicació els aparta; no els tractis com a errors.
- `find` des de l'arrel: `2>/dev/null` per amagar els «Permission denied». Un `ping -c 20 … > fitxer` calla un minut: dona-li 90 s.

```bash
executa "find / -type d -name Activitat 2>/dev/null | wc -l"
llegeix N_CARPETES "numero"
executa "find /etc -name '*.conf' 2>/dev/null | head -5"
executa "df -h"
executa "lsblk"
```

## Fitxers i carpetes (a la home)
- `mkdir`, `touch`, `cp`, `mv`, `rm` i `rmdir` són mudes: comprova amb `ls` (o `ls -l`) i captura això. `ls -lS` ordena de gran a petit, `ls -lSr` de petit a gran, `ls -lr` pel nom a l'inrevés. `cp -r origen/* destí` copia el contingut; `tree -L 2 ~` limita la profunditat; el recompte, amb `| wc -l` + `llegeix`. Neteja de la home: `neteja "rm -rf ~/Carpeta"`.
- Una ordre d'un apartat de teoria (`pwd`, `df -h`, `whoami`): executa-la i captura-la; si és pura teoria (`find`, `grep`, `fdisk`), només `text`. Cada apartat curt conserva el seu títol i pot ensenyar la mateixa comprovació (`ls`).

```bash
neteja "rm -rf ~/Activitat"
executa "mkdir -p ~/Activitat/docs ~/Activitat/img" 5
executa "touch ~/Activitat/docs/a.txt ~/Activitat/docs/b.txt" 5
executa "cp -r ~/Activitat/docs/* ~/Activitat/img" 5
executa "ls ~/Activitat/img" 5
ha_de_sortir "a.txt"
executa "ls | wc -l" 5
llegeix N_FITXERS "numero"
executa "ls -lSr /etc/*.conf | tail -5" 10
executa "tree -L 2 ~/Activitat" 10
```

## Paquets i serveis
- `apt` sempre amb `-y` i amb segons generosos; si pregunta alguna cosa de configuració, `sudo DEBIAN_FRONTEND=noninteractive apt install -y …`. Les línies de `needrestart` en anglès al final són normals.
- A l'escriptori, just després d'arrencar, `apt` pot dir «Could not get lock»/«No se pudo bloquear»: `repeteix_fins` amb un text que només surt si ha anat bé (sense provar).
- Serveis: `systemctl status X --no-pager` (sense `--no-pager` s'obre `less`). El servei d'SSH es diu `ssh`, no `sshd`; si no hi és, surt «Unit ssh.service could not be found».

```bash
executa "sudo apt update" 120
executa "sudo apt install -y tree" 300
executa "tree -L 2 ~"
executa "sudo apt install -y openssh-server" 300
executa "systemctl status ssh --no-pager"
ha_de_sortir "active (running)"
executa "sudo systemctl restart ssh" 30
```

## Xarxa per ordres: netplan i nmcli
- Netplan amb `fitxer`: ruta literal; la que digui l'enunciat o, si no, `/etc/netplan/99-practica.yaml` (netplan els llegeix per ordre de nom i l'últim guanya). El nom de la targeta (`enp0s3`, `ens33`…) llegeix-lo abans amb `llegeix`. Sagnat de 2 espais i `routes:` (`gateway4` és antic i dona avís).
- Els fitxers de netplan han de ser 600 o es queixa («too open»). Després, `netplan apply` i espera la IP amb `repeteix_fins`. A l'escriptori, `netplan apply` pot treure avisos («gateway4 has been deprecated», «systemd-networkd is not running») i funcionar igual.
- IP a la xarxa de l'enunciat, fora del rang del DHCP de la Red NAT (de la .100 a la .200): entre la .10 i la .99, diferent a cada màquina.

```bash
neteja "sudo rm -f /etc/netplan/99-practica.yaml"
neteja "sudo netplan apply" 30
executa "ip -br link"
llegeix NIC "re:\b(en[a-z]\w+|eth\d+)\b"
fitxer "/etc/netplan/99-practica.yaml"
linia "network:"
linia "  version: 2"
linia "  ethernets:"
linia "    $NIC:"
linia "      dhcp4: false"
linia "      addresses:"
linia "        - 10.10.10.60/24"
linia "      routes:"
linia "        - to: default"
linia "          via: 10.10.10.1"
linia "      nameservers:"
linia "        addresses:"
linia "          - 8.8.8.8"
fi_fitxer
executa "sudo chmod 600 /etc/netplan/99-practica.yaml"
executa "sudo netplan apply" 30
repeteix_fins "ip -4 -br addr show $NIC" "10.10.10.60" 40
executa "ip route"
ha_de_sortir "default via 10.10.10.1"
```
- `nmcli` (sense provar): el nom de la connexió depèn de la instal·lació (`netplan-enp0s3`, «Wired connection 1»); llegeix-lo i posa'l entre cometes simples.

```bash
executa "nmcli -g NAME connection show --active"
llegeix CONN "re:(netplan-\S+)"
executa "sudo nmcli connection modify '$CONN' ipv4.method manual ipv4.addresses 10.10.10.80/24 ipv4.gateway 10.10.10.1 ipv4.dns 8.8.8.8"
executa "sudo nmcli connection up '$CONN'" 30
```
- Si després de posar IP fixa per ventanes `ip` encara diu `dynamic` (el fitxer de netplan manté `dhcp4: true`; passa a l'Ubuntu instal·lat amb l'instal·lador), posa-ho sempre darrere d'Aplicar (`exemples/iso-linux-grafic.txt`); només actua si cal:

```bash
executa "ip -4 addr show enp0s3"
si_surt "dynamic" executa "sudo sed -i 's/dhcp4: true/dhcp4: false/' /etc/netplan/*.yaml && sudo netplan apply" 30
```

## Ubuntu d'escriptori (GNOME) per ventanes
- Obre cada apartat de Configuració amb la seva comanda (`network`, `bluetooth`, `sound`, `users`, `system`, `datetime`, `region`…), no amb el buscador ni amb `clic_text` a la barra lateral: Configuració s'obre a l'últim apartat visitat i la barra lateral pot estar desplaçada (llavors «Red» no es veu, o el lector agafa «Acceso a la red por SSH»). El 2n text d'`obre` ha de ser del PANELL de la dreta d'aquell apartat, mai un que també surti a la barra lateral: `obre "gnome-control-center network" "Cableado|VPN"`, `obre "gnome-control-center users" "Desbloquear|Iniciar sesión automáticamente"`. El buscador només sap noms i els ensenya tallats («Configurac…»). El panell triga uns segons.
- Gestor d'arxius: millor per ordre (`ls -l`). Si cal ensenyar-lo, el seu títol és el nom de la carpeta, i «Archivos» o «Carpeta personal» ja poden ser a la pantalla (escriptori): no els facis servir com a text d'`obre`.
- Si es pot fer per comanda, fes-ho per comanda i ensenya la finestra només per a la captura.
- Ctrl+Alt+T obre una terminal NOVA cada vegada; `terminal` reutilitza la que hi ha davant.
- **Xarxa.** Red → engranatge de la connexió (no té text: `clic_icona` pel nom, i de reserva `clic_prop` des del text «Conectado»; la distància en píxels depèn de l'amplada: sense provar) → finestra «Cableada» amb pestanyes «Detalles», «Identidad», «IPv4», «IPv6», «Seguridad». A «IPv4»: opcions «Automático (DHCP)», «Manual», «Compartida con otros equipos», «Sólo enlace local», «Desactivar»; els camps són SOTA les capçaleres «Dirección», «Máscara de red», «Puerta de enlace» (`omple … "sota"`); «DNS» i «Rutas» tenen cadascun un interruptor «Automático» (el primer és el de DNS: `desmarca "Automático" 1`); botons «Cancelar» i «Aplicar». «Eliminar perfil de conexión…» no es toca mai. A «Detalles» hi ha «Dirección IPv4», «Dirección física», «Ruta predeterminada» i «DNS». Sempre `dins "Cableada"` perquè «IPv4» i «Dirección» també surten a la finestra de darrere. Exemple complet: `exemples/iso-linux-grafic.txt`.
- **Usuaris.** El panell surt bloquejat: botó «Desbloquear…» (el text llarg «Desbloquear para cambiar la configuración» és un rètol flotant). En prémer-lo surt «Se necesita autenticación» (camp «Contraseña», botons «Cancelar» i «Autenticar»): és la contrasenya de l'ALUMNE; l'aplicació espera sola abans del clic següent, així que ni `manual` ni `escriu`. Després s'activa «Añadir usuario». A la primera pantalla: «Nombre completo», «Nombre de usuario», interruptor «Administrador», botons «Siguiente» i «Cancelar». GNOME passa el nom d'usuari a minúscules i conserva les majúscules al nom complet.

```bash
vm ub "Ubuntu Desktop" ubuntu
obre "gnome-control-center users" "Desbloquear|Iniciar sesión automáticamente"
clic_text "Desbloquear"
espera_text "Autenticar|Se necesita autenticación" 30
clic_text "Añadir usuario"
espera_text "Nombre completo" 20
omple "Nombre completo" "Alumne Dos" "sota"
omple "Nombre de usuario" "alumne2" "sota"
desmarca "Administrador"
captura_vm "el diàleg Añadir usuario amb Alumne Dos, alumne2 i Administrador desactivat" "Creo l'usuari alumne2 com a usuari estàndard, sense permisos d'administrador."
clic_text "Siguiente"
```
- Segona pantalla (sense provar): opció «Establecer una contraseña ahora», dos camps de contrasenya i un botó final a la capçalera. Si cal passar-hi la contrasenya de la pràctica:

```bash
marca "Establecer una contraseña ahora"
omple "Contraseña" "Practica2027!" "sota" 1
omple "Confirmar contraseña|Confirmar la contraseña" "Practica2027!" "sota"
clic_text "Añadir|Agregar"
executa "tail -n 1 /etc/passwd"
llegeix USR_NOU "re:(\w+):x:\d+:"
```
- «Automático (DHCP)» quan ja ho és: Aplicar surt gris i no fa res; marca'l, captura i `dins "Cableada" clic_text "Cancelar"` (sense provar). El panell «Red» es tanca amb `clic_icona "Tancar"`; `obre` amb el text ja visible no fa res.
- Després d'un panell, torna a la terminal amb `terminal`: no tanquis la finestra amb dreceres a cegues.

## Kali i Debian
- Kali (XFCE, en anglès): `terminal` l'obre amb Ctrl+Alt+T. L'indicador té dues línies (`┌──(kali㉿kali)-[~]` i `└─$`) i l'intèrpret suggereix l'ordre en gris: l'aplicació ho tolera. `sudo` demana la contrasenya de l'alumne (aquí també l'escriu ell). La pantalla de bloqueig surt amb «Switch User», «Cancel» i «Unlock»: és de l'alumne. Els errors surten en anglès («command not found», «Permission denied», «File exists»). Programes gràfics (comprovat): `obre "thunar" "Thunar"`, `obre "mousepad" "Mousepad"`; el text és el del TÍTOL («… - Thunar»): mai «Home», «File System» o «Trash», que ja són icones de l'escriptori. Si la sortida d'una ordre serà llarga, `executa "clear"` just abans de la que es captura (l'indicador ocupa dues línies).
- Debian: sovint no porta `sudo`; `su -` demana la contrasenya de root (és de l'alumne: cap `escriu`). En un Debian mínim les eines d'administració (`ip`, `useradd`…) són a `/usr/sbin`, que no surt al PATH d'un usuari normal: entra amb `su -` (sense provar).

```bash
vm kali "Kali Linux" kali
terminal
executa "sudo apt update" 120
executa "ip -4 -br addr"
ha_de_sortir "UP"
llegeix IP_KALI "ip" "eth0"
```
