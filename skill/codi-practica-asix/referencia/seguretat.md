# Seguretat: Kali, Metasploitable, nmap, hashes

Tot el que hi ha aquí és per a pràctiques dins les màquines virtuals pròpies de l'alumne (Kali contra
Metasploitable o contra una altra VM seva, en una Red NAT aïllada de VirtualBox). El codi no ha d'apuntar
mai a una adreça pública ni a una màquina que no sigui de la pràctica, amb UNA excepció: `scanme.nmap.org`,
el servidor públic que el projecte nmap ofereix per provar, només si l'enunciat el demana. Hi pot sortir tot
«filtered»: no és cap fallada. Per comprovar que hi ha Internet: `executa "curl -sI -m 10 https://nmap.org | head -1"`
+ `ha_de_sortir "HTTP"`. Kali usa zsh i l'usuari no és root: `sudo` (la contrasenya, la de l'alumne).

## Les màquines

- `vm kali "Kali Linux" kali`, `vm meta "Metasploitable2" metasploitable` (o `windows`/`linux` si la víctima
  és un altre client). Kali és en anglès i XFCE: el teclat i l'idioma del sistema no canvien res del que hi
  ha en aquest full (tot va per `executa`, no per clics).
- La IP de la víctima SEMPRE amb `ip_de IP_META meta "Metasploitable2"`, encara que l'apartat sigui
  «descobreix la IP»: fes-la servir per comprovar amb `ha_de_sortir "$IP_META"` que l'eina de descobriment
  l'ha trobat de veritat, no per preguntar-la. Metasploitable no porta Guest Additions, però `ip_de` també
  mira la IP que li ha repartit el DHCP de la Red NAT (és el normal; sense provar amb ella).
- Metasploitable2 no té escriptori: tota la feina és `executa`, mai `obre`.

## Descobriment de màquines

- `sudo netdiscover -i eth0 -r 10.20.30.0/24 -P`: escaneja el RANG (`-r`; sense rang pot trigar molt), treu la
  taula i ACABA SOL (`-P` = sortida en llista per parsejar). Sense `-P` es queda en pantalla interactiva i no
  acaba; `-p` és el mode passiu (no l'usis). Necessita `sudo`. `ha_de_sortir "$IP_META"` (60-90 s).
- `arp-scan`: `sudo arp-scan --localnet` escaneja tota la xarxa connectada; `sudo arp-scan -I eth0 10.0.10.0/24`
  amb una xarxa concreta. Acaba sol en pocs segons.
- `fping -g 10.0.10.0/24 -a 2>/dev/null`: `-g` fa un escombrat del rang, `-a` només ensenya les que contesten.
- Totes tres acaben soles: `executa` amb unes desenes de segons n'hi ha prou (20-40). `sudo` demana la
  contrasenya de l'alumne: l'aplicació s'atura sola, mai un `escriu` darrere.

## nmap: tipus d'escaneig i els seus temps

- `-sn` (ping scan, no escaneja ports): ràpid, uns 15-30 s en una xarxa petita.
- `-sS` (SYN, «silenciós»): necessita `sudo`. Més ràpid que `-sT` (TCP connect, sense `sudo`).
- `-sV`: a més de trobar el port obert, pregunta al servei per saber programa i versió; triga més que un
  escaneig simple perquè obre una connexió real a cada port.
- `-O`: detecció de sistema operatiu; necessita `sudo`.
- `-p-`: escaneja els 65535 ports (per defecte només en fa ~1000 amb `-F` o a l'atzar sense `-p`): pot trigar
  deu minuts o més. `-T0`/`-T1` (lent, per no cridar l'atenció d'un IDS) encara més: poden passar de l'hora. Per comparar `-T0` amb `-T5` no esperis que `-T0` acabi: `executa "timeout 40 nmap -v -Pn -T0 -p 22,80 $IP_META" 60` ensenya l'inici i el `text` diu que s'ha tallat als 40 s.
  `-T4`/`-T5` van més ràpit a canvi de poder perdre algun port en xarxes lentes; dins d'una Red NAT local és
  segur fer-los servir.
- `-Pn`: no fa el ping previ (per si el tallafocs el bloqueja i la màquina sembla «apagada»).
- `-sC`: scripts per defecte (banners, informació extra dels serveis).
- `-A`: equival a `-O -sV -sC` més traceroute; triga la suma de tots tres.
- `-sL`: només llista els objectius (resol noms), no envia cap paquet.
- Posa SEMPRE un segon argument generós a `executa`: amb `-p-` o `-T0`/`-T1`, 600-900; amb `-sV`/`-A` normal,
  120-180; amb `-sn`/`-sS` bàsic, 30-60. Ja no cal cap `manual` perquè l'alumne esperi: l'aplicació s'està
  quieta sola fins que torna l'indicador, encara que siguin molts minuts.
- `ha_de_sortir "open"` després d'un escaneig de ports confirma que almenys n'hi ha un; amb un servei
  concret, `ha_de_sortir "21/tcp|22/tcp"` (tria el port de l'enunciat).

## Hashes de contrasenyes

- Linux: `sudo cat /etc/shadow` ensenya cada línia com a `usuari:$ID$cost$sal$hash:...`. `$1$`=MD5, `$5$`=
  SHA-256, `$6$`=SHA-512, `$y$`/`yescrypt`=yescrypt (ni hashcat ni john antics l'accepten: cal fer-ho com si
  fos SHA-512, o actualitzar les regles de hash). `unshadow /etc/passwd /etc/shadow > combinat.txt` ajunta
  els dos fitxers quan calgui l'usuari i el hash junts.
- Per a una pràctica autocontinguda sense dependre d'un `/etc/shadow` real, genera tu mateix un hash amb
  `openssl passwd -6 -salt practica2027 "Contrasenya_Prova1"` i llegeix la línia de sortida amb
  `llegeix HASH "linia"`: és el mateix format `$6$...` que trobaries a `/etc/shadow`.
- Comprovació ràpida d'integritat (no és crackeig): `md5sum fitxer`, `sha256sum fitxer`; útil per demostrar
  que una còpia no ha canviat, no per trencar contrasenyes.
- Diccionari: a Kali hi sol haver `/usr/share/wordlists/rockyou.txt.gz` (cal `sudo gunzip
  /usr/share/wordlists/rockyou.txt.gz` la primera vegada que es fa servir, i prou perquè queda descomprimit
  per sempre). Per a una pràctica curta és millor fer un diccionari propi i petit amb `fitxer` … `linia` …
  `fi_fitxer`, amb la contrasenya certa dins perquè el crackeig no trigui.
- `john --wordlist=diccionari.txt hash.txt`: quan troba la contrasenya l'escriu per pantalla (per això
  `ha_de_sortir` amb la contrasenya mateixa, no amb un text fix que pot canviar de versió a versió).
  `john --show hash.txt` repeteix el que ja ha trobat sense tornar a intentar-ho. Val entre segons i minuts
  segons la mida del diccionari: amb un diccionari propi i curt, 20-60 s solen bastar.
- `hashcat -m N -a 0 hash.txt diccionari.txt`: `-m` diu el tipus de hash (1800=sha512crypt, 500=md5crypt,
  1400=sha256 pur, 0=md5 pur), `-a 0` és «per diccionari». `hashcat ... --show` repeteix el resultat. Sol
  demanar acceptar la llicència la primera vegada que s'executa a la màquina: posa-hi davant
  `si_veu "terms of use|EULA" escriu "YES"` (text exacte «sense provar»; si falla, comprova primer amb
  `executa "hashcat --version"` quin avís treu realment aquesta versió).
- `zip2john fitxer.zip > hash.txt` treu el hash d'un ZIP amb contrasenya; després `john` igual que amb un
  hash normal. `unzip -P contrasenya fitxer.zip` comprova que la contrasenya trobada és la bona.
- `hydra -l usuari -P diccionari.txt ssh://$IP_META -t 4 -V`: força bruta contra un servei viu (SSH, FTP…);
  `-l` un usuari fix, `-P` el diccionari, `-t` fils en paral·lel. Només dins la xarxa de la pràctica: mai
  contra un servidor que no sigui la pròpia VM.

## Serveis vulnerables (per identificar-los, no per explicar-los tots)

Metasploitable2 porta a propòsit serveis vells i mal configurats perquè es vegin amb `nmap -sV`: un vsftpd
molt antic al port 21, telnet obert al 23, Samba antic, un dimoni distcc… No cal memoritzar-los: amb
`nmap -sV` l'enunciat que demani «identifica un servei vulnerable» es respon amb la línia de sortida
(programa i versió) i, si cal, buscant què es coneix d'aquesta versió. Mai explotar-ho de debò sense que
l'enunciat ho demani explícitament: identificar el servei ja compleix l'objectiu de la majoria de pràctiques
de descobriment.

## Ordres que triguen molt

Res de `manual "Espera que acabi"`: posa el segon argument d'`executa` prou gran (fins a 900 o més si cal) i
l'aplicació espera sola fins que torna l'indicador. Si una ordre no acaba mai sola (un servidor, una captura
contínua), para-la amb `tecla "ctrl+c"` just després, mai deixant-la oberta sense pla.

## Capturar els paquets d'un escaneig (SYN, SYN-ACK, RST) (sense provar)
Captura en segon pla amb `tshark` (acaba sol amb `-a duration`), genera el trànsit, espera i llegeix el `.pcap`; Wireshark només s'obre per MIRAR el fitxer. Wireshark no es pot tornar a posar al davant: obre'l DESPRÉS, amb `-r`, i tanca'l des de la terminal.
```bash
vm meta "Metasploitable2" "metasploitable"
ip_de IP_META meta "Metasploitable2"
vm kali "Kali Linux" kali
terminal
executa "sudo -v" 5
executa "sudo tshark -i eth0 -f 'tcp port 21' -a duration:40 -w /tmp/c.pcap >/dev/null 2>&1 &" 5
executa "sleep 4" 10
executa "sudo nmap -sS -p 21 $IP_META" 60
ha_de_sortir "21/tcp"
executa "wait" 60
executa "sudo chmod 644 /tmp/c.pcap" 5
executa "clear" 3
executa "tshark -r /tmp/c.pcap -Y 'ip.addr==$IP_META'" 20
ha_de_sortir "SYN"
captura_vm "els paquets SYN, SYN/ACK i RST entre Kali i Metasploitable al port 21" "El half scan envia SYN, rep SYN/ACK i tanca amb RST sense acabar la connexió." "terminal"
executa "wireshark -r /tmp/c.pcap >/dev/null 2>&1 &" 5
espera_text "c.pcap" 30
captura_vm "Wireshark amb el fitxer c.pcap i els paquets del port 21" "Obro la captura a Wireshark per veure els mateixos paquets." "finestra"
terminal
executa "pkill -x wireshark" 3
```
