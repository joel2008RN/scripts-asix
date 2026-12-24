# Xarxes: VirtualBox, IP, DHCP, DNS i Wireshark

Llegeix-ho quan l'enunciat parli d'IP, DHCP, DNS, ping, xarxes NAT, netplan, `netsh` o Wireshark. Exemple complet: `exemples/iso-xarxa.txt`. Xarxes de Packet Tracer: `packet-tracer.md`.

## Quina xarxa de VirtualBox
| L'enunciat demana | Què fer | Per què |
|---|---|---|
| «Red NAT» amb nom i adreça, o màquines que s'han de veure | `xarxa_nat` + `connecta_xarxa` | dóna Internet i deixa que es vegin; el DHCP el posa l'aplicació (de .100 a .200) i la porta és la .1 |
| Només Internet | cap pas | el NAT per defecte ja ho fa, però les màquines no es veuen entre elles |
| «Adaptador pont» | `connecta_pont` | surt a la xarxa real de l'alumne: només si ho demana l'enunciat; mai en atacs (`seguretat.md`) |
| «Xarxa interna» o «només amfitrió» | cap pas | no existeix: usa una Red NAT i digues-ho al resum |

L'adreça surt de l'enunciat; si no en dóna, una privada (`10.20.30.0/24`). Els exemples usen la xarxa `LAB1`.

## 1. Muntar la xarxa (tot al principi)
Declara i connecta TOTES les màquines abans del primer apartat: el DHCP té temps de repartir i, si una està apagada o bloquejada, es veu de seguida.

```bash
xarxa_nat "LAB1" "10.20.30.0/24"
vm win "Windows 10" "windows"
connecta_xarxa "LAB1"
vm srv "Ubuntu Server" "ubuntu-server"
connecta_xarxa "LAB1"
vm kali "Kali Linux" "kali"
connecta_xarxa "LAB1"
```

`connecta_pont` (adaptador pont) només si l'enunciat el demana, en lloc de `connecta_xarxa`:

```bash
vm kali "Kali Linux" "kali"
connecta_pont
```

IP fixes: dins la xarxa, entre la .10 i la .99 (fora del DHCP i de la .1), diferents entre màquines i diferents de la rebuda per DHCP; si hi ha varis camins (finestres, `netsh`, PowerShell), una per camí perquè es noti el canvi (.10 servidor, .50 finestres, .60 `netsh`, .70 PowerShell, .80 Ubuntu, .20 Kali).

## 2. Llegir IP i noms (res de `pregunta`)
```bash
vm srv "Ubuntu Server" "ubuntu-server"
executa "ip -br a" 5
llegeix NIC "re:(\S+)\s+UP\b"
executa "ip -4 -br a show $NIC" 5
llegeix IP_SRV "ip"
vm kali "Kali Linux" "kali"
ip_de IP_KALI kali "Kali Linux"
executa "ping -c 4 $IP_SRV" 20
ha_de_sortir "0% packet loss|0% de pérdida" 10
```

- `llegeix` va sempre (mira la sortida de l'última ordre). `ip_de` pregunta a VirtualBox: mira les Guest Additions i, si no n'hi ha, la IP que ha repartit el DHCP de la xarxa; per això val per a Metasploitable i Ubuntu amb IP per DHCP, però NO per a una IP fixa que hagis posat tu en una màquina sense Guest Additions (si no la sap, ho pregunta a l'alumne: un pas manual). Una IP fixa, sempre `llegeix` dins la màquina.
- El nom de la targeta (`enp0s3`, `ens33`, `eth0`) es llegeix amb la `re:` de dalt, mai escrit a mà. A Kali és `eth0`. A Windows és «Ethernet» (comprova-ho amb `netsh interface show interface` si l'enunciat en diu un altre).

## 3. Windows per ordres (consola d'administrador)
`netsh` i PowerShell exigeixen administrador: `terminal "powershell admin"` (l'aplicació accepta sola l'avís Sí/No); `netsh` també va des d'aquí. Les cometes de dins de l'ordre, amb `\"`; el `$` de PowerShell, amb `\$`.

```bash
vm win "Windows 10" "windows"
terminal "powershell admin"
executa "netsh interface ip set address name=\"Ethernet\" static 10.20.30.60 255.255.255.0 10.20.30.1" 15
executa "netsh interface ip set dns name=\"Ethernet\" static 9.9.9.9" 15
repeteix_fins "ipconfig /all | findstr /i \"IPv4 DNS\"" "10.20.30.60" 40
executa "Set-NetIPInterface -InterfaceAlias \"Ethernet\" -Dhcp Disabled" 15
executa "Remove-NetIPAddress -InterfaceAlias \"Ethernet\" -AddressFamily IPv4 -Confirm:\$false" 15
executa "Remove-NetRoute -InterfaceAlias \"Ethernet\" -DestinationPrefix 0.0.0.0/0 -Confirm:\$false" 15
executa "New-NetIPAddress -InterfaceAlias \"Ethernet\" -IPAddress 10.20.30.70 -PrefixLength 24 -DefaultGateway 10.20.30.1 | Format-Table IPAddress,PrefixLength,InterfaceAlias" 20
executa "Set-DnsClientServerAddress -InterfaceAlias \"Ethernet\" -ServerAddresses 1.1.1.1,8.8.8.8" 15
executa "Get-DnsClientServerAddress -InterfaceAlias \"Ethernet\" -AddressFamily IPv4" 15
```

- Comprova amb `Test-Connection www.google.com -Count 4` (és el ping de PowerShell). `ipconfig /all` no hi cap en 30 renglons i la IP se'n va per dalt: filtra amb `findstr`. `New-NetIPAddress` treu uns 28 renglons: acaba'l amb `| Format-Table …` perquè la captura hi vegi l'ordre.
- Sense `-Confirm:\$false`, `Remove-…` pregunta i la consola es queda parada. `Remove-…` que l'enunciat no demana ensenyar, `neteja`; si surt a la captura, `executa` (pot dir «No hi ha ruta»: surt als avisos). Esperar un DHCP a Windows: `repeteix_fins "ipconfig /all | findstr /i DHCP" "Servidor DHCP|DHCP Server" 60` (la porta .1 també surt amb IP fixa: no serveix de prova). Per tornar a DHCP: amb `netsh`, `… set address name="Ethernet" dhcp` i `… set dns name="Ethernet" dhcp`; en PowerShell, `-Dhcp Enabled` i `Set-DnsClientServerAddress … -ResetServerAddresses`.

## 4. Windows per finestres
Textos en castellà [anglès]: «Conexiones de red» [Network Connections] · «Propiedades» [Properties] · «Protocolo de Internet versión 4» [Internet Protocol Version 4] · «Obtener una dirección IP automáticamente» [Obtain an IP address automatically] · «Usar la siguiente dirección IP» [Use the following IP address] · «Dirección IP» [IP address] · «Máscara de subred» [Subnet mask] · «Puerta de enlace predeterminada» [Default gateway] · «Usar las siguientes direcciones de servidor DNS» [Use the following DNS server addresses] · «Servidor DNS preferido» [Preferred DNS server] · «Aceptar» [OK] · «Cerrar» [Close]. Català `(sense provar)`: «Connexions de xarxa», «Propietats», «Utilitza l'adreça IP següent», «Passarel·la predeterminada».

```bash
vm win "Windows 10" "windows"
obre "ncpa.cpl" "Conexiones de red|Network Connections"
clic_dret_text "Ethernet"
clic_text "Propiedades"
espera_text "Protocolo de Internet versión 4" 20
doble_clic_text "Protocolo de Internet versión 4"
espera_text "Usar la siguiente dirección IP" 15
marca "Usar la siguiente dirección IP"
omple "Dirección IP" "10.20.30.50"
omple "Máscara de subred" "255.255.255.0"
omple "Puerta de enlace predeterminada" "10.20.30.1"
marca "Usar las siguientes direcciones de servidor DNS"
omple "Servidor DNS preferido" "8.8.8.8"
ressalta "10.20.30.50"
captura_vm "Propietats d'IPv4 amb la IP fixa 10.20.30.50" "Poso una IP fixa de la xarxa LAB1." "finestra"
dins "Protocolo de Internet versión 4" clic_text "Aceptar"
clic_text "Cerrar|Aceptar"
si_veu "Conexiones de red" tecla "alt+F4"
terminal "powershell admin"
```

- Per DHCP: `marca "Obtener una dirección IP automáticamente"` i `marca "Obtener la dirección del servidor DNS automáticamente"`. Per un segon DNS: `omple "Servidor DNS alternativo" "8.8.4.4"`.
- Hi ha dos «Aceptar» apilats (el d'IPv4 i el de la targeta): `dins` tria el bo. L'`alt+F4` va sempre darrere un `si_veu`: sense cap finestra al davant, a Windows obre el diàleg d'apagar. `dins`, `alt+F4` i els textos catalans, sense provar.
- «Ethernet» surt tres cops: si el clic falla, afegeix el número (`clic_dret_text "Ethernet" 2`).

## 5. Linux per ordres
Ubuntu Server (netplan): el nom del fitxer NO és fix (`00-installer-config.yaml`, `50-cloud-init.yaml`…): llegeix-lo amb `ls /etc/netplan` + `llegeix`, fes còpia i escriu-lo sencer amb `fitxer` (amb `tecleja` el sagnat del YAML es perd). Recepta sencera a `exemples/iso-xarxa.txt`: `dhcp4: false`, `addresses`, `routes` (`to: default`, `via`), `nameservers`; després `sudo chmod 600`, `sudo netplan apply` i `repeteix_fins`. Els avisos «gateway4 has been deprecated», «systemd-networkd is not running» i «Failed to reload network settings» són normals.

```bash
vm ubu "Ubuntu Desktop" "ubuntu"
terminal
executa "ip -br a" 5
llegeix NIC "re:(\S+)\s+UP\b"
executa "nmcli -g GENERAL.CONNECTION device show $NIC" 5
llegeix CON "linia"
executa "nmcli connection modify \"$CON\" ipv4.method manual ipv4.addresses 10.20.30.80/24 ipv4.gateway 10.20.30.1 ipv4.dns 8.8.8.8,1.1.1.1" 15
executa "nmcli connection up \"$CON\"" 20
repeteix_fins "ip -4 -br a show $NIC" "10.20.30.80" 40
```

- Kali (`(sense provar)`; una versió recent pot ignorar-ho): `fitxer "/etc/network/interfaces"` amb `auto eth0`, `iface eth0 inet static`, `    address 10.20.30.20/24`, `    gateway 10.20.30.1`, i `sudo systemctl restart networking`. Tornar a DHCP: `sudo dhclient -r eth0` i `sudo dhclient eth0`; a Ubuntu Server, `sudo networkctl renew $NIC`.
- Ubuntu Desktop: si l'enunciat diu «entorn gràfic», finestres de debò (`exemples/iso-linux-grafic.txt`, `linux.md`) i, darrere d'Aplicar, el `si_surt "dynamic"` d'aquell exemple (l'Ubuntu instal·lat porta `dhcp4: true` i la IP fixa no s'aplica); `nmcli` només si diu «per línia d'ordres». Tot aquest bloc (`nmcli`, `llegeix … "linia"` i el fitxer de Kali, que Kali recent pot ignorar) és `(sense provar)`.

## 6. DHCP i DNS
```bash
vm win "Windows 10" "windows"
terminal "powershell admin"
executa "ipconfig /release" 15
executa "ipconfig /renew" 30
executa "ipconfig /displaydns | findstr /i google" 10
executa "ipconfig /flushdns" 10
executa "nslookup www.google.com" 15
ha_de_sortir "Address|Direcci" 8
vm srv "Ubuntu Server" "ubuntu-server"
executa "resolvectl query www.google.com --no-pager" 15
```

- `ipconfig /displaydns` treu centenars de renglons: filtra per un nom amb `findstr /i`. Després de `/flushdns` repeteix-la: surt buida.
- `ipconfig /release` sense IP dóna «Error al liberar»: normal. A Linux `nslookup` pot no estar instal·lat: `resolvectl query` (sempre amb `--no-pager`) i `resolvectl dns $NIC` ja demostren el DNS. A Windows, «no pudo encontrar el host» és un error de debò.

## 7. Wireshark a Kali
Obre'l des de la terminal, ja capturant i filtrat, i tanca'l des de la terminal (cap finestra pregunta «desar»). Ha de capturar ABANS de l'ordre que genera els paquets.

```bash
vm kali "Kali Linux" "kali"
terminal
neteja "sudo pkill wireshark" 3
executa "sudo -v" 5
executa "sudo wireshark -i eth0 -k -Y dhcp >/dev/null 2>&1 &" 5
espera_text "Capturing|Capturando" 40
vm win "Windows 10" "windows"
terminal "powershell admin"
executa "ipconfig /renew" 30
vm kali "Kali Linux" "kali"
espera_calma 3
ressalta "Discover"
captura_vm "Wireshark capturant a eth0 amb els paquets DHCP Discover, Offer, Request i ACK" "Wireshark veu els paquets DHCP mentre Windows demana la IP." "finestra"
terminal
executa "sudo pkill wireshark" 3
```

`-Y dhcp` filtra la vista; `-f 'udp port 53'` és el filtre de captura (DNS). `sudo -v` abans: una ordre `sudo … &` en segon pla no pot demanar la contrasenya (l'alumne l'escriu a `sudo -v` i la resta va sola). Sense `sudo`, Wireshark pot dir que no hi ha interfícies.

## 8. Comprovar després de cada canvi i trampes
- Patró: esperar a la xarxa (`repeteix_fins`, mai `espera 8`) → `clear`/`cls` → ensenyar la IP → ping → `ressalta` de la IP i del «0% packet loss» → `captura_vm`. Un ping que ha de fallar: `executa_error "ping -c 2 -W 2 10.20.30.99" "Destination Host Unreachable|100% packet loss" 20`. Veure l'exemple.
- Un ping a Windows falla per defecte (el tallafocs bloqueja l'eco), amb la xarxa bé. Si l'enunciat el demana: `executa "netsh advfirewall firewall add rule name=\"Eco ICMP\" protocol=icmpv4:8,any dir=in action=allow" 15` i, al final, `neteja "netsh advfirewall firewall delete rule name=\"Eco ICMP\"" 15`.
- `ping` de Linux no s'atura sol: `-c 4`. A Windows, `-n 4`. `ha_de_sortir`: «perdidos = 0|Lost = 0» (Windows), «0% packet loss» (Linux). El primer ping pot perdre un paquet: `repeteix_fins "ping -c 4 …" "0% packet loss"`. Domini del ping: el de l'enunciat, si no `www.google.com`; mai un d'inventat.
- La captura de VirtualBox (finestra «Redes NAT») no es pot automatitzar: només si l'enunciat la demana de debò, `captura "què" "text"` i digues al resum que és l'únic pas de l'alumne a part de les contrasenyes. Si només diu «primer configura la xarxa», no en posis (`xarxa_nat` ho fa) i ofereix-la al resum.
- Capturar paquets d'un escaneig (SYN/RST): `seguretat.md`.
