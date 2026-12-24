# Terminal: ordres, contrasenyes, errors buscats i fitxers (Linux i Windows)

Tot el que s'escriu a una terminal va amb `executa`: l'aplicació comprova que la comanda ha quedat ben escrita abans de prémer Intro i espera que torni l'indicador. Cada pas té la seva fitxa a `passos.md`; aquí hi ha les receptes.

## Obrir la terminal
- `terminal` deixa una terminal oberta i al davant a la màquina actual (si ja hi és, no fa res). A Ubuntu d'escriptori i a Kali l'obre amb Ctrl+Alt+T; a Windows, amb Win+R. En un servidor sense escriptori la pantalla ja és la terminal: `terminal` només comprova que hi ha indicador.
- Cap `manual` per encendre la màquina, iniciar sessió o obrir la terminal: ho fa l'aplicació (si cal iniciar sessió, s'atura i ho demana a l'alumne; ell escriu la contrasenya).
- Windows amb permisos d'administrador (`net user`, `netsh`, `New-NetIPAddress`…): `terminal "admin"`; modes: `admin`, `powershell`, `powershell admin`. L'avís d'administrador l'accepta l'aplicació quan només és Sí/No. Amb una consola ja al davant, `terminal` sense mode la fa servir; amb mode, només si és la que demana (`powershell`: l'indicador comença per `PS`; `admin`: el títol diu «Administrador»), i si no n'obre una de nova. Tria `powershell admin` des del principi si necessites PowerShell (`net`, `netsh` i `icacls` també hi van). Si l'enunciat demana cmd i PowerShell, veure `windows.md` §1.

```bash
vm w10 "Windows 10" windows
terminal "powershell admin"
executa "Get-LocalUser | Format-Table Name,Enabled"
```

## sudo i contrasenyes
- sudo: escriu la comanda amb `sudo` i prou. Si la màquina demana la contrasenya de l'alumne, l'aplicació s'atura, l'alumne l'escriu a la VM i la pràctica segueix sola. Si sudo ja la té en memòria (15 min), no demana res: el mateix codi serveix. Mai `escriu` darrere d'un sudo, ni `manual`; `sudo -v` només davant d'una ordre en segon pla (més avall).
- Contrasenyes de la pràctica (les dona l'enunciat o te les inventes, p. ex. `Practica2027!`): van amb `escriu`, només quan qui pregunta NO és sudo.
- Contrasenyes de l'alumne (inici de sessió, «Se necesita autenticación», `su -` a root, `passwd` del seu propi usuari): cap `escriu`; l'aplicació espera i segueix.
- `su - usuari`: `escriu` la contrasenya, comprova amb `whoami` que has entrat (si no, un `exit` de més tancaria la terminal) i surt amb `exit` quan acabis.

```bash
executa "su - alumne1"
escriu "Practica2027!"
executa "whoami"
ha_de_sortir "alumne1"
executa "exit"
```
- Posar contrasenya a un usuari de la pràctica: `executa "sudo passwd alumne1"` amb dos `escriu` (la nova i la repetició) no dona avís; si l'ordre demana abans la contrasenya de sudo, l'escriu l'alumne i l'app segueix. Un tercer `escriu` seguit sí que avisa (seria la de sudo). El validador avisa de qualsevol altre `sudo` seguit d'`escriu`. Alternativa, des d'una shell de root (sense provar); si no cal ensenyar `passwd`, `chpasswd` no pregunta res.

```bash
executa "sudo passwd alumne1"
escriu "Practica2027!"
escriu "Practica2027!"
ha_de_sortir "actualizada correctamente|updated successfully"
```
```bash
executa "sudo su"
executa "passwd alumne1"
escriu "Practica2027!"
escriu "Practica2027!"
ha_de_sortir "actualizada correctamente|updated successfully"
executa "exit"
executa "echo 'alumne2:Practica2027!' | sudo chpasswd"
```
- `passwd` d'un usuari sobre si mateix (dins d'un `su -`) demana primer «Contraseña actual»: tres `escriu` (actual, nova, nova).
- Un paquet que la pràctica instal·la i s'ha de poder repetir: `neteja "sudo apt remove -y tree" 60` (demana la contrasenya de l'alumne al principi: és normal). Carpetes de la home: `neteja "rm -rf ~/Carpeta"`.
- Preguntes que potser no surten (`[S/n]`, `Overwrite?`): millor l'opció que no pregunta (`apt -y`, `rm -f`, `cp -f`). Si no n'hi ha, posa l'`escriu` a la línia següent; si la comanda acaba sense preguntar, l'aplicació se'l salta.

## Comprovar què ha passat
- `ha_de_sortir "A|B" [segons]` va just després d'una comanda: ha de sortir algun d'aquests textos a la SORTIDA (no val la comanda escrita). Si no, el pas falla. És una subcadena, no una expressió regular (`(`, `%` i `.` són literals), no distingeix majúscules ni accents, i les xifres i IP han de coincidir exactes. Els segons són un màxim. Posa'n els dos idiomes (bash i apt parlen castellà; `cat`, `ls`, `id` en anglès).
- Comandes mudes (`useradd`, `chmod`, `cp`, `mkdir`, `netsh`): no hi posis `ha_de_sortir`; comprova l'efecte amb una segona comanda (`grep`, `ls -l`, `id`).
- Error que es busca (permís denegat, ping que no ha d'arribar): `executa_error "ordre" "A|B" [segons]`. Si l'error surt, no és cap avís; si NO surt, el pas falla. A Windows: `"Acceso denegado|Access is denied"`.

```bash
executa_error "cat /etc/shadow" "Permission denied|Permiso denegado"
executa_error "ping -c 2 10.99.99.99" "100% packet loss|Destination Host Unreachable|Network is unreachable" 20
```
- `llegeix VAR "tipus" ["a prop de"]` desa un valor de la sortida de l'última comanda: `ip`, `mac`, `numero`, `paraula`, `linia` o `re:EXPRESSIÓ` amb UN grup. L'ancla serveix quan hi ha més d'un valor (la IP de `lo` i la de la targeta). Si no ho troba, el pas falla: mai s'inventa res. Ho fas servir als `text`, `captura_vm` i comandes en lloc d'un `pregunta`. Per a un número d'una línia llarga, `re:` (nmap: `re:scanned in ([\d.]+) seconds`, `re:(\d+) open`). `nslookup`: la 1a «Address» és el servidor DNS i la del nom va sota de «Name»: `llegeix IP_WEB "ip" "Name"` (sense provar). Sense cap dada llegible, el `text` no cita xifres.

```bash
executa "id -u alumne1"
llegeix UID_A "numero"
executa "ip -4 -br addr"
llegeix IP_ETH "ip" "enp0s3"
executa "ip link show enp0s3"
llegeix MAC_ETH "mac"
executa "getent group grupprova"
llegeix GID_G "re:grupprova:x:(\d+):"
text "alumne1 té el UID $UID_A, la targeta té la IP $IP_ETH i la MAC $MAC_ETH; grupprova té el GID $GID_G."
```
- `repeteix_fins "ordre" "text" [segons]` repeteix la comanda cada ~6 s fins que el text surt (60 s per defecte): serveix en lloc d'un `espera` fix quan una IP o un servei triga. El text ha de ser únic (`active` surt també dins `inactive`: millor `active (running)`).

```bash
executa "sudo systemctl restart ssh" 30
repeteix_fins "systemctl status ssh --no-pager" "active (running)" 30
repeteix_fins "ping -c 1 10.10.10.1" "bytes from" 60
```
- `si_surt "T" pas` (només si T surt a l'última comanda): per a imprevistos que només passen de vegades.

```bash
executa "ip -4 addr show enp0s3"
si_surt "dynamic" executa "sudo sed -i 's/dhcp4: true/dhcp4: false/' /etc/netplan/*.yaml && sudo netplan apply" 30
```

## Sortides per pàgines i editors
- `man`, `less`, `more`, `systemctl status`, `journalctl` obren un paginador. Millor que no n'obrin: `systemctl status ssh --no-pager`, `man ls | cat`, `| head -20`, `| tail`, `| wc -l`.
- Si l'enunciat demana ensenyar la paginació (`cat /var/log/syslog | more`), `executa_tot "ordre" "peu" [pàgines]`: captura cada pàgina (6 com a màxim per defecte) amb aquest peu i surt sola al final.

```bash
executa_tot "cat /var/log/syslog | more" "Fitxer /var/log/syslog amb paginació" 3
```
- Editors (`nano`, `vi`, `vim`) només si l'enunciat els demana; per escriure un fitxer fes servir `fitxer`. S'han de tancar amb teclat dins el mateix codi (si no, la comanda següent s'escriuria dins l'editor). Textos (castellà | anglès): nano «GNU nano», cerca «Buscar:|Search:»; vi «-- INSERTAR --|-- INSERT --», desat «escrito|written». A Ubuntu `vim` pot no ser-hi: `vi` o `nano`. Una obertura per cada cosa que es demostra (`:w`, `:q!`, `:wq`), cadascuna tancada amb teclat; després d'obrir nano, `espera_text "GNU nano" 10` si l'indicador triga. Una vegada tancat, `ha_de_sortir` no cal: la comanda següent comprova l'indicador.

```bash
executa "nano ~/prova.txt" 3
tecleja "Hola"
tecla "ctrl+w"
tecleja "Hola"
captura_vm "nano amb el quadre de cerca de text obert" "A nano busco un text amb Ctrl+W."
tecla "ctrl+c"
tecla "ctrl+x"
si_veu "modificado|modified" tecla "n"
executa "vi ~/prova.txt" 3
tecla "i"
tecleja "Hola"
tecla "Escape"
tecleja ":q!"
tecla "Return"
```

## Escriure un fitxer: fitxer … linia … fi_fitxer
- Només Linux (a Windows, `Set-Content`/`Add-Content` per `executa`). Entre `fitxer "ruta"` i `fi_fitxer` només hi ha `linia`, una per línia; els espais del principi es conserven (YAML) i `linia ""` és un línia buida. `afegeix` afegeix al final en lloc de substituir. L'aplicació usa `sudo` sola si la ruta no és de la teva home ni de `/tmp`, i al final comprova que el fitxer diu exactament això.
- La ruta ha de començar per `/` o `~/`; pot dur una variable ja omplerta per `llegeix` (`/etc/netplan/$FITXER`), no una de la VM. Dins una `linia`: `$` de la VM com `\$`, cometes dobles com `\"`; evita el signe d'exclamació (a bash interactiu pot donar «event not found»; sense provar).

```bash
fitxer "~/prova/notes.txt"
linia "Primera línia"
linia "  amb sagnat, \$HOME i \"cometes\""
linia ""
fi_fitxer
fitxer "~/prova/notes.txt" "afegeix"
linia "Una línia més"
fi_fitxer
executa "cat ~/prova/notes.txt"
```

## Segons, comandes llargues i que no acaben
- Els `segons` d'`executa` són un MÀXIM: si la comanda acaba abans, segueix. Si s'acaba el temps, segueix igualment i ho apunta com a avís: posa-hi màxims generosos. Per defecte: 12 s; `apt`/`dnf`/`snap` instal·lar o actualitzar: 300 s; `ping -c N`: N+6 s; `ping` de Windows: 25 s; `nmap`, `wget`, `curl`, `git clone`, `systemctl restart`: 60 s.
- Més de 10 minuts (`nmap -p-`, actualització sencera): `executa "…" 900`; cap `manual` per esperar. Una ordre que no val la pena esperar (`nmap -T0`): `timeout 40 ordre` i un `text` que ho digui.
- Sortida que no cap a la pantalla (`cat` d'un fitxer gran, `tree ~`): `| tail -20`, `| head -20`, `-L 2`, i un `context` que ho digui. Un log com `/var/log/syslog` el llegeix el grup `adm` (el primer usuari): `tail` sense `sudo` (sense provar).
- Comandes que no acaben soles: millor la variant que acaba (`ping -c 4`, `ping -n 4` a Windows, `netdiscover -P`, `timeout 10 ordre`). Si no n'hi ha, ordre en segon pla amb `&` i sortida redirigida, o `executa` amb pocs segons i després `tecla "ctrl+c"`.

```bash
executa "ping -c 20 10.10.10.1 > ~/ping.txt" 90
executa "timeout 10 tcpdump -i enp0s3 -c 5" 20
executa "sudo -v" 5
executa "sudo wireshark -i enp0s3 -k >/dev/null 2>&1 &" 5
```
- Una comanda `sudo … &` (en segon pla) no pot demanar la contrasenya: posa-hi davant `executa "sudo -v"` (l'alumne l'escriu i sudo la recorda). És l'únic cas on `sudo -v` fa falta.
- Si la comanda reinicia o apaga (`reboot`, `poweroff`), l'aplicació espera que torni sola i demana només la contrasenya d'inici de sessió; la terminal es torna a obrir al pas següent.

## Netejar i repetir la pràctica
- `neteja "ordre" [segons]` a l'inici, per a tot el que la pràctica crea (els errors «no existeix» no compten ni es revisen). Primer els usuaris, després els grups (un grup primari no s'esborra). Una comanda de neteja amb `executa` al principi dona avís.
- Abans de capturar, `executa "clear"` (a Windows `cls`): la captura només ensenya l'ordre i la seva sortida.

```bash
neteja "sudo userdel -r alumne1" 10
neteja "sudo groupdel grupprova" 10
executa "clear"
```

## Cometes i caràcters especials
- Argument entre cometes dobles. Dins, NOMÉS aquestes escapades: `\"` (unes cometes), `\\` (una barra), `\$` (un `$` que ha d'arribar a la VM: `\$HOME`, `awk '{print \$1}'`), `` \` `` (un accent greu). Qualsevol altra `\x` es queda tal qual: `C:\noms.txt`, `\d` o `\S` d'una regex són literals (una barra o dues donen igual; fes servir una), menys just davant de `$`. Un `$NOM` sense barra és una variable de l'aplicació i ha d'estar definida abans; seguida de text, amb claus: `${COGNOM}1.txt` (`$COGNOM1` seria una altra variable).
- Cometes simples: tot és literal (cap escapada, cap `'` a dins), però les variables de l'aplicació s'hi substitueixen igualment. Una ordre amb cometes simples a dins va entre dobles (`"Get-Service | Where-Object Name -like 'W*'"`); amb cometes dobles a dins, `\"`.
- Rutes de Windows: una sola barra (`C:\Users\Public`); no acabis l'argument en barra. Davant d'una variable, DUES barres: `"C:\dades\\$COGNOM"`, `"C:\Users\\$USUARI_VM\Desktop"` (amb una, `\$` vol dir un `$` tal qual i la barra es perd: el validador ho avisa); davant d'un `$` que va tal qual, tres (`C:\Users\\\$env:USERNAME`). Rutes de xarxa (`\\SRV\dades`): quatre barres al principi i dues al mig, perquè dues se'n mengen.
- PowerShell: `\$false`, `\$_`; les canonades `|` van dins les cometes.
- Variables que fixa l'aplicació: `$ALUMNE`, `$COGNOM`, `$NOM`, `$INICIALS`, `$USUARI`, `$USUARI_VM`, `$HOST_VM` (usuari i equip de la màquina actual; dins d'un `su` poden canviar: sense provar). `$NOM` és el primer nom i `$COGNOM` es demana sense accents ni espais.

```bash
executa "grep '/bin/bash' /etc/passwd | grep -c bash"
executa "echo \$HOME > ~/ruta.txt"
executa "net use Z: \\\\SRV\\dades"
executa "Remove-LocalUser -Name alumne1 -Confirm:\$false"
executa "touch ~/${COGNOM}1.txt"
executa "Get-Service | Where-Object Name -like 'W*'" 15
```
