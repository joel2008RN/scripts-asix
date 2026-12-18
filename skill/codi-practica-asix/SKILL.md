---
name: "codi-practica-asix"
description: "Dona el codi d'una pràctica d'ASIX (comandes, captures i textos, pas a pas) perquè l'aplicació Scripts ASIX el llegeixi i l'executi dins la màquina virtual (comandes, clics i captures). Fes-la servir quan Joel passi un enunciat i demani el codi de la pràctica, el codi per a l'app o l'script de captures."
---

# Codi de pràctica per a Scripts ASIX

Objectiu: a partir de l'enunciat d'una activitat d'ASIX, donar el CODI de la pràctica: una llista curta de passos, un per línia. Joel l'enganxa a la seva aplicació Scripts ASIX i prem «Ejecutar».

L'aplicació és un executor: controla directament la màquina virtual de VirtualBox. Escriu les comandes, fa clics buscant un text a la pantalla de la VM, espera que apareguin coses, fa les captures i al final crea un .docx amb els títols de l'enunciat, el text explicatiu i cada captura. No pensa: fa exactament el que diu el codi, pas a pas. Per això el codi ha de ser complet i precís. Quan un pas no troba un text, l'aplicació prova unes quantes coses sola (vegeu «Què arregla sola l'aplicació») i, si no se'n surt, s'atura i ho demana a la persona.

Tu NO escrius cap script de bash ni cap funció: només el codi amb les crides permeses. Serveix per a qualsevol alumne (Joel o els seus amics), per això les dades personals no van mai escrites dins el codi.

## Abans de generar
- Llegeix l'enunciat sencer i fes servir els seus apartats i títols (mateixa numeració i mateix nom, sense afegir-ne).
- Si existeix la skill de l'assignatura (tasques-asix, tasques-ciberseguretat-asix, tasques-implantacio-so-asix, tasques-seguretat-asix, tasques-fonaments-maquinari-asix), fes-la servir per decidir quines captures són les importants.
- Si falta una dada imprescindible (SO de la VM, quina part li toca si és per parelles...), pregunta-la abans.
- Si la pràctica té passos gràfics i no saps en quin idioma està el sistema de la VM (castellà, català, anglès), pregunta-ho abans: els clics busquen el text exacte que es veu a la pantalla.

## Format del codi
- Primera línia: `PRACTICA="..."`, curt i sense espais ni accents (p. ex. `ISO-A2.3`).
- Segona línia: `TITOL="..."`, el títol de l'activitat tal com surt a l'enunciat.
- Després, una crida per línia a les funcions permeses, i `final` com a última línia.
- Res més: ni `#!/usr/bin/env bash`, ni funcions, ni bucles, ni variables pròpies, ni punt i coma o canonades fora de les cometes, ni `$( )`. Cada crida ocupa una sola línia.

### Funcions permeses
- `titol "id" "títol"`: un per apartat, amb el mateix id i nom que l'enunciat.
- `text "..."`: paràgraf sense captura (respostes teòriques).
- `pregunta VAR "..."`: dada que l'alumne ha d'escriure (IP, resultat, versió...).
- `manual "..."`: acció que fa l'alumne (clics, finestres, esperar que acabi alguna cosa).
- `vm "id" "Nom visible"`: tria a quina màquina van les comandes i captures a partir d'aquell punt (p. ex. `vm kali "Kali Linux"`, `vm meta "Metasploitable 2"`, `vm ws "Windows Server"`). La primera vegada, l'aplicació pregunta quina màquina de VirtualBox és; després ho recorda. En pràctiques d'una sola màquina no cal.
- `executa "cmd" [segons]`: escriu la comanda a la terminal de la VM actual, comprova que ha quedat ben escrita, prem Enter i espera que la terminal torni a demanar ordres. Els segons són el MÀXIM que pot trigar (2 per defecte): si acaba abans, segueix de seguida. Posa-hi un màxim generós a les comandes llargues (`executa "sudo apt install -y vsftpd" 300`, `executa "nmap -sV $IP_META" 180`).
- `ip_de VAR id "Nom visible"`: desa a la variable la IP d'una màquina (l'aplicació la demana a VirtualBox, sense entrar a la màquina; si no la sap, la pregunta a l'alumne). Exemple: `ip_de IP_META meta "Metasploitable 2"` i després `executa "ping -c 4 $IP_META" 15`. Fes-ho servir en lloc de `pregunta` sempre que la dada sigui la IP d'una de les màquines de la pràctica.
- `xarxa_nat "Nom" "22.22.22.0/24"`: deixa creada a VirtualBox la xarxa «Red NAT» amb aquest nom, aquesta adreça i el DHCP activat. Ho fa l'aplicació sola, sense tocar la finestra de VirtualBox. Si ja existeix igual, no fa res; si existeix amb una altra adreça, no la toca i avisa. Va al principi del codi, abans de cap `vm`.
- `connecta_xarxa "Nom"`: connecta l'adaptador de xarxa de la màquina actual (la de l'últim `vm`) a aquesta xarxa NAT, encara que estigui engegada, i espera uns segons que agafi adreça. Queda apuntat a l'informe on estava abans. Posa'l just després del primer `vm` de cada màquina quan l'enunciat demani que totes estiguin a la mateixa xarxa.
- `pc "Títol de la finestra"`: a partir d'aquí, les comandes, clics i captures van a una finestra de Cisco Packet Tracer de l'ordinador de l'alumne (no a una VM). El títol és el de la finestra: `pc "Cisco Packet Tracer"` (la principal) o el nom de l'aparat que s'ha obert amb un clic (`pc "R1"`, `pc "PC0"`). Només funciona amb Packet Tracer. Per tornar a una màquina virtual, `vm`.
- `escriu "text"`: respon a una comanda que pregunta alguna cosa (contrasenyes de passwd o su, confirmacions s/n).
- `tecleja "text"`: escriu un text a la VM sense prémer Enter (p. ex. en un quadre de cerca).
- `espera 5`: espera aquests segons sense fer res.
- `clic_text "Text"`: busca aquest text a la pantalla de la VM i hi fa clic (botons, menús, enllaços, pestanyes, noms d'icones). Espera fins a 15 s que aparegui. Si el mateix text surt més d'un cop, un número al final diu quin: `clic_text "Acceptar" 2`.
- `doble_clic_text "Text"` i `clic_dret_text "Text"`: el mateix amb doble clic i amb el botó dret.
- `obre "programa"`: obre un programa pel nom. A Windows fa Win+R i escriu el que li posis (`lusrmgr.msc`, `secpol.msc`, `cmd`, `powershell`, `mstsc`, `control`…); a Linux obre el cercador i l'escriu (`Terminal`, `Configuración`…). És la manera preferida d'obrir qualsevol eina: molt més fiable que buscar-la amb clics. Posa-hi un `espera_text` a sota amb el títol de la finestra.
- `omple "Etiqueta" "text"`: escriu en el camp que hi ha a la DRETA d'una etiqueta (per exemple `omple "Nombre de usuario" "adminRubio"`). Esborra el que hi hagués. No prem Enter.
- `marca "Etiqueta"`: deixa MARCADA la casella que hi ha al costat d'un text (per exemple `marca "La contraseña nunca expira"`). Si ja estava marcada no la toca.
- `desmarca "Etiqueta"`: deixa DESMARCADA la casella. Si ja estava desmarcada no la toca. Compte: al diàleg «Usuario nuevo» de Windows, «El usuario debe cambiar la contraseña en el siguiente inicio de sesión» ja ve marcada i s'ha de fer `desmarca` abans de poder fer `marca "La contraseña nunca expira"`.
- Permís d'administrador de Windows (finestra «Control de cuentas de usuario»): l'aplicació NO el contesta mai; s'atura sola i demana a l'alumne que premi Sí. No cal posar-hi cap `clic_text "Sí"`. El mateix amb la pantalla de bloqueig o d'inici de sessió i amb la finestra d'Ubuntu que demana la contrasenya per donar permís («Se necesita autenticación», per exemple en prémer «Desbloquear» a Usuaris): s'atura i ho demana. Després del pas que fa sortir aquesta finestra posa-hi igualment un `manual "Escriu la teva contrasenya a la VM"`, i mai un `escriu` ni un `tecleja` amb la contrasenya de l'alumne.
- `roda "avall" 3`: mou la roda del ratolí allà on s'ha fet l'últim clic (`avall` o `amunt`, i quants passos); fes abans un `clic_text` dins de la llista que vols desplaçar. Per a llistes llargues abans d'un `clic_text`.
- `clic_icona "Nom" "zona"`: clic en un botó que NO té text (la paperera de la barra, l'engranatge, la lupa, un botó d'una barra d'eines). L'aplicació passa el ratolí per sobre de cada icona i llegeix el rètol que treu el sistema («Papelera», «Configuración», «Exportar lista»…), així que el primer argument ha de ser EL NOM de la icona, no la seva forma: `clic_icona "Paperera"`, `clic_icona "Configuració"`, `clic_icona "Exportar lista"`. Regles:
  - Escriu el nom curt, tal com el diria el sistema. Pots posar-lo en català, castellà o anglès: els noms habituals (paperera, configuració, fitxers, cerca, xarxa, so, ajuda, desar, eliminar, propietats, nou, actualitzar, enrere…) es tradueixen sols. Si dubtes entre dos noms, posa'ls amb `|`: `clic_icona "Usuario nuevo|Nuevo usuario"`.
  - No hi posis paraules de forma ni de lloc dins del nom («rodona», «blava», «a dalt»). El lloc va al segon argument, que és opcional: `"dalt"`, `"baix"`, `"esquerra"`, `"dreta"`, `"centre"` o dos junts (`"dalt dreta"`). Posa'l sempre que sàpigues on és: va més ràpid i no es confon.
  - `doble_clic_icona` i `clic_dret_icona` funcionen igual, amb doble clic i clic dret.
  - Tancar, minimitzar i maximitzar una finestra: `clic_icona "Tancar"` (o «Minimitzar», «Maximitzar») ho fa amb el teclat sobre la finestra de davant; no cal buscar la X.
  - Hi ha icones sense rètol (per exemple les de la barra de dalt d'Ubuntu: xarxa, so, apagar). Si l'alumne té instal·lat el model local, l'aplicació les troba mirant la pantalla i avisa a l'informe que s'ha de repassar; posa-hi sempre la zona (`"dalt dreta"`). Si no el té, demana a l'alumne que la senyali un cop amb un clic i se la guarda per sempre, i amb el mode «no parar» el pas falla: per això posa-hi a sota un `si_falla` (una tecla o un `manual`) quan la icona no sigui d'una barra d'eines, de la barra de tasques o del dock.
  - Si un botó té text escrit, fes servir `clic_text`, no `clic_icona`.
- `espera_text "Text" 120`: espera fins que aquest text es vegi a la pantalla (màxim els segons indicats; 60 per defecte). Serveix per saber que una finestra ja s'ha obert o que una instal·lació ha acabat.
- `tecla "ctrl+c"`: prem una tecla a la VM (aturar una comanda, etc.).
- `captura_vm "què es veu" "text"`: captura automàtica de la pantalla de la VM en aquell moment.
- `captura "què ha de sortir" "text"`: captura que prepara la persona: l'aplicació s'atura, i ella captura la VM quan està a punt o enganxa una imatge d'una altra finestra (p. ex. la configuració de VirtualBox).
- `final`: última línia, sempre.

### Pla B i condicions (perquè l'executor no s'aturi)
L'executor no pensa: si un pas falla i no té pla B, s'atura i demana ajuda (o se'l salta). Per això el pla B l'has de deixar escrit tu:
- Alternatives de text amb `|`: `clic_text "Siguiente|Next|Següent"` prova cada text per ordre. Fes-ho servir quan el botó pot tenir més d'un nom (idioma, versió).
- `si_falla` davant d'un pas: aquest pas només es fa si l'anterior ha fallat. Se'n poden encadenar diversos, del més fiable al menys:
  ```
  clic_text "Agregar usuario"
  si_falla tecla "alt+a"
  si_falla manual "Prem tu el botó Agregar usuario"
  ```
- `si_veu "Text"` davant d'un pas: aquest pas només es fa si aquest text es veu a la pantalla en aquell moment. Serveix per a finestres que de vegades surten i de vegades no:
  ```
  si_veu "¿Desea continuar?" escriu "s"
  si_veu "Actualizaciones disponibles" clic_text "Recordar más tarde"
  ```
- Després de cada pas que canvia la pantalla (obrir un programa, prémer un botó, passar de pàgina en un assistent) posa un `espera_text` amb un text que només surti si ha anat bé. És l'única manera que l'executor sàpiga que el pas ha funcionat de veritat.
- El text d'un `espera_text` no pot ser un tros de la comanda que s'acaba d'escriure: la comanda es veu a la terminal i l'executor creuria que ja ha sortit. Tria un text que només aparegui al resultat (el títol de la finestra, un missatge de la sortida).
- Posa pla B a tots els `clic_text` i `espera_text` importants. L'últim `si_falla` d'una cadena pot ser un `manual`, que és l'única manera segura que la pràctica no quedi a mitges.
- `si_falla` i `si_veu` no es posen davant de `titol`, `text` ni `final`.

### Packet Tracer (pràctiques de xarxes)
Packet Tracer és a l'ordinador de l'alumne, no en una VM. L'aplicació hi pot escriure a la consola dels aparats i fer les captures; muntar la topologia no.
- Muntar la topologia (posar aparats, cablejar, canviar-los el nom) és sempre `manual`, amb una acció concreta per línia i dient el nom exacte que ha de tenir cada aparat (`manual "Posa un router 2911 i canvia-li el nom a R1"`).
- Consola d'un router o switch (provat): `manual "Fes clic sobre R1, obre la pestanya CLI i fes un clic dins de la consola"`, `pc "R1"`, i després `executa` per a cada comanda de l'IOS (`enable`, `configure terminal`, `interface gigabitEthernet 0/0`, `ip address ...`, `no shutdown`, `end`, `show ip interface brief`, `copy running-config startup-config`). L'aplicació espera l'indicador (`Router>`, `R1#`, `R1(config-if)#`) igual que en una terminal.
- Un router acabat de posar pregunta «Would you like to enter the initial configuration dialog?»: posa `si_veu "initial configuration dialog" escriu "no"` i després `tecla "Return"` abans del primer `executa`.
- `copy running-config startup-config` pregunta el nom del fitxer: posa `tecla "Return"` a la línia següent. Les sortides llargues (`show running-config`) s'aturen a `--More--`: posa `tecla "space"` les vegades que calgui o `tecla "q"`; si la sortida cap sencera, l'aplicació se'ls salta sola.
- Els noms de les interfícies depenen del model (un 2911 té `gigabitEthernet 0/0`, un 1841 té `fastEthernet 0/0`): fes servir el model que digui l'enunciat i, si no en diu cap, digues-lo tu al `manual` de la topologia.
- Configurar la IP d'un PC i fer-hi ping des del seu «Command Prompt» no està provat amb l'aplicació: fes-ho amb `manual` (una acció per línia amb les dades exactes) i després `pc "PC0"` + `captura_vm`.
- Les captures es fan amb `captura_vm` després d'un `pc`: surt només aquella finestra.

### Què arregla sola l'aplicació (i què no)
Quan un `clic_text`, `omple`, `marca` o `espera_text` no troba el seu text, abans de fallar l'aplicació prova, per aquest ordre: el mateix botó en un altre idioma («Desa» → «Guardar»), la finestra de darrere (Alt+Tab), baixar i pujar per la llista, obrir els menús de la finestra (Archivo, Edición…) i, si no hi ha ningú al davant, Escape per si alguna cosa ho tapa. Si un text surt més d'un cop i el primer no reacciona al clic, prova el següent. Tot el que ha hagut de rescatar surt als avisos de l'informe.
- Això és una xarxa de seguretat, no una excusa: escriu igualment el text exacte en l'idioma de la VM, posa el `roda` i el `clic_text` del menú que toquin, i deixa el pla B escrit. Cada rescat costa entre 5 i 60 segons.
- NO arregla: un botó que és en un apartat o una pestanya on encara no s'ha entrat, un programa que no està obert, ni un text inventat. Això ha d'estar bé al codi.
- Si Joel t'enganxa els avisos de l'informe («està dins del menú Archivo», «en aquesta màquina es diu…», «indica quin amb el número»), corregeix el codi amb el que diuen.

### Dades de l'alumne (ja disponibles)
L'script ja pregunta i recorda aquestes variables. Al codi es fan servir directament i NO es tornen a preguntar:
- `$ALUMNE`: nom i cognoms.
- `$COGNOM`: primer cognom (per a noms com viladomsCognom → `viladoms$COGNOM`).
- `$INICIALS`: inicials en minúscules (per a usuaris amb les inicials).
- `$USUARI`: usuari de la màquina virtual (en lloc de "el meu usuari" o `nomUsuari`).

Qualsevol altra dada personal o de la pràctica (company de parella, nom de la màquina, domini, IP...) es demana amb `pregunta` al principi del codi o just abans d'usar-la.

### Pràctiques de xarxa (IP, DHCP, DNS)
- Si l'enunciat demana una xarxa «Red NAT» concreta, crea-la amb `xarxa_nat` i posa-hi cada màquina amb `connecta_xarxa`; no ho deixis com a `manual`. La captura de la xarxa a VirtualBox sí que és de l'alumne (`captura`).
- Les IP estàtiques han de ser de la xarxa de l'enunciat, diferents entre màquines i diferents de la porta d'enllaç (a una Red NAT de VirtualBox la porta d'enllaç és la .1 i el DHCP reparteix a partir de la .4 aproximadament: tria adreces altes, .50, .60…).
- Windows: `netsh` i les comandes `New-NetIPAddress`/`Set-DnsClientServerAddress` necessiten una consola d'administrador. Obre-la amb `obre "cmd"`, i a dins `executa "powershell Start-Process cmd -Verb RunAs"` (o `Start-Process powershell -Verb RunAs`); l'aplicació s'aturarà sola al permís d'administrador perquè l'alumne premi Sí. Després tanca la consola vella o segueix a la nova (és la que queda davant).
- Windows, configuració gràfica de la targeta: `obre "ncpa.cpl"`, `clic_dret_text "Ethernet"`, `clic_text "Propiedades"`, `doble_clic_text "Protocolo de Internet versión 4"`. Les caselles són textos: `clic_text "Obtener una dirección IP automáticamente"`, `clic_text "Usar la siguiente dirección IP"`. Els camps de la IP s'omplen amb `omple "Dirección IP" "22.22.22.50"`; posa-hi sempre un `si_falla manual` perquè són camps especials.
- Després de canviar la IP o demanar-ne una de nova, deixa-hi un `espera 8` abans de comprovar-la: la targeta triga uns segons.
- Wireshark a Kali: obre'l ja capturant i filtrat des de la terminal, per exemple `executa "sudo wireshark -i eth0 -k -f 'udp port 67 or udp port 68' >/dev/null 2>&1 &" 5` després d'un `executa "sudo -v"` (la contrasenya la posa l'alumne), i `espera_text "Capturing|Capturando" 40`.
- Netplan a Ubuntu Server: `executa "sudo vi /etc/netplan/*.yaml"`, buida el fitxer amb `tecleja ":%d"` i `tecla "Return"`, desactiva el sagnat automàtic amb `tecleja ":set paste"` i `tecla "Return"`, entra en mode inserció amb `tecla "i"` i escriu cada línia amb `tecleja "…"` seguit de `tecla "Return"`, amb els espais del començament dins de les cometes. Acaba amb `tecla "Escape"`, `tecleja ":wq"`, `tecla "Return"`. El nom de la targeta (enp0s3, enp0s8…) mira'l abans amb `ip a` i, si no el saps, demana'l amb `pregunta`.

### Exemple de codi complet

```bash
PRACTICA="ISO-A2.3"
TITOL="Activitat 2.3: Usuaris i grups en Linux"

manual "Engega la VM d'Ubuntu, obre una terminal i deixa-la en primer pla"
executa "sudo -v" 1
manual "Si et demana la contrasenya de sudo, escriu-la a la VM"

titol "1" "Creació d'usuaris"
titol "1.a" "Crea un usuari anomenat jv1 amb la home a /home/jv1 i el shell /bin/bash"
executa "clear" 1
executa "sudo useradd -m -d /home/jv1 -s /bin/bash jv1" 2
executa "grep jv1 /etc/passwd" 1
captura_vm "useradd i la línia de jv1 a /etc/passwd" "Creo l'usuari jv1 amb useradd. L'opció -m crea la home, -d indica quina és i -s posa el shell. Amb grep comprovo que surt a /etc/passwd."
titol "1.b" "Posa-li password"
executa "clear" 1
executa "sudo passwd jv1" 1
escriu "JVjv2027"
escriu "JVjv2027"
captura_vm "passwd amb el missatge de contrasenya actualitzada" "Amb sudo passwd jv1 li poso contrasenya a l'usuari jv1."
titol "1.c" "Crea l'usuari viladomsCognom des de l'entorn gràfic"
manual "A la VM, obre Configuració > Usuaris i crea l'usuari viladoms$COGNOM com a usuari estàndard"
pregunta USR_VILADOMS "Nom d'usuari exacte que ha quedat (sovint en minúscules)"
captura "La finestra d'usuaris amb $USR_VILADOMS com a usuari estàndard" "Des de l'eina gràfica he creat l'usuari $USR_VILADOMS com a usuari estàndard."
titol "2" "Teoria"
titol "2.a" "Què és el UID?"
text "El UID és el número que identifica cada usuari dins del sistema."
final
```

## Regles
- Abans del primer `executa`: `manual` perquè l'alumne engegui la VM i deixi una terminal oberta en primer pla.
- sudo: al principi de cada exercici que en faci servir, `executa "sudo -v" 1` seguit de `manual "Si et demana la contrasenya de sudo, escriu-la a la VM"`. Mai escriure la contrasenya de sudo de l'alumne amb `escriu`.
- Contrasenyes de la pràctica: si l'enunciat en dona una (p. ex. JVjv2027), es pot escriure amb `escriu`. Si no, `pregunta CONTRASENYA` abans. La contrasenya no surt mai als textos del document.
- `su - usuari`: `executa "su - usuari" 1`, `escriu` la contrasenya i, quan s'acaben les comandes d'aquell usuari, `executa "exit" 1`.
- Captures netes: abans de les comandes que es capturen, `executa "clear" 1`, i després `captura_vm` quan la sortida ja és a la pantalla.
- Temps d'espera: els segons d'`executa` són un màxim, no una espera fixa. Comandes ràpides, 2 s; xarxa i instal·lacions, un màxim generós (60-300 s). Només si pot trigar més de 10 minuts (nmap -p-, -T0, actualitzacions senceres) posa `executa` amb 600 i després `manual "Espera que acabi la comanda"` abans de la captura.
- Editors i paginadors (`nano`, `vi`, `more`, `less`, `man`, `top`): s'obren amb `executa` i el que s'hi escriu va amb `tecleja` i `tecla` (a nano: `tecla "ctrl+o"`, `tecla "Return"`, `tecla "ctrl+x"`; a vi: `tecla "i"`, `tecleja "text"`, `tecla "Escape"`, `tecleja ":wq"`, `tecla "Return"`). A Ubuntu `vim` no ve instal·lat: fes servir `vi` o `nano`, o instal·la'l abans. Si el programa no s'obre, l'aplicació no escriu res del que anava a dins.
- Preguntes que potser no surten (`rm -i`, «¿Desea continuar? [S/n]», «Overwrite?»): posa igualment l'`escriu` amb la resposta a la línia següent; si la comanda acaba sense preguntar, l'aplicació se'l salta sola.
- Errors que es busquen a propòsit (demostrar que un usuari no pot llegir un fitxer, que un ping no respon amb el tallafocs activat): digues-ho al `text` d'abans («ha de donar error de permís»). L'aplicació ho anota com a avís igualment, i si l'alumne té activada la revisió amb IA, així sap que no és cap fallada.
- Servidors sense escriptori (Ubuntu Server, Metasploitable): la pantalla ja és la terminal. No hi posis `obre` ni dreceres; només `vm`, un `manual` perquè l'alumne hi iniciï sessió, i `executa`.
- El teclat de cada màquina el detecta l'aplicació sola a la primera comanda; no cal avisar de res.
- Comandes que no s'acaben soles: millor opcions que acabin (ping -c 4, netdiscover -P). Si no hi ha alternativa, `executa` amb uns segons d'espera i després `tecla "ctrl+c"`.
- Passos gràfics, per ordre de preferència:
  1. Si es pot fer amb una comanda a la terminal de la VM, fes-ho amb `executa` (és el més segur, amb molta diferència: l'aplicació comprova que s'ha escrit bé i que ha acabat). A Windows moltes eines s'obren des del cmd o PowerShell: `lusrmgr.msc`, `ncpa.cpl`, `compmgmt.msc`, `services.msc`, `control`.
  2. Per teclat amb dreceres conegudes: `tecla "super"` + `tecleja "nom del programa"` + `tecla "Return"` per obrir un programa; `tecla "super+r"` + `tecleja "ordre"` + `tecla "Return"` a Windows; `tecla "ctrl+alt+t"` per a la terminal a Ubuntu; `tecla "Tab"` per passar de camp; `tecla "alt+F4"` per tancar.
  3. Amb clics sobre text: `clic_text` amb el text EXACTE que es veu al botó, menú o enllaç, en l'idioma de la VM. Fes servir textos curts i que només surtin un cop a la pantalla (millor `clic_text "Agregar usuario"` que `clic_text "Agregar"`). Per omplir un camp: `clic_text` sobre l'etiqueta o el camp, i després `tecleja`.
  4. Només el que no es pot fer de cap d'aquestes maneres (icones sense text, arrossegar, coses que es fan fora de la VM com la configuració de VirtualBox): `manual` amb una acció concreta per línia.
- Després de cada pas que obre una finestra o canvia de pantalla, posa `espera_text` amb un text que només surti a la pantalla nova. Així el pas següent no comença abans d'hora. No facis servir `espera` amb segons fixos si pots esperar un text.
- No t'inventis textos de botons: fes servir només els que coneixes segur d'aquell sistema i versió. Si no n'estàs segur, `manual`.
- Les comandes s'escriuen allà on hi hagi el focus dins la VM. Després de treballar amb finestres, abans del següent `executa` torna a la terminal (p. ex. `clic_text` sobre el títol de la terminal, o `tecla "alt+Tab"`) i comprova-ho amb `espera_text`.
- Clics per coordenades: l'aplicació té `clic`, `doble_clic`, `clic_dret` i `mou` amb percentatges de la pantalla, però tu no pots saber les coordenades: no els escriguis mai.
- Noms de tecles: `Return`, `Tab`, `Escape`, `space`, `BackSpace`, `Delete`, `Up`, `Down`, `Left`, `Right`, `F1`...`F12`, `super`, i combinacions amb `+` (`ctrl+c`, `alt+F4`, `ctrl+alt+t`, `shift+Tab`). Cap altre format.
- VMs Windows: `executa` també funciona en una finestra de PowerShell o cmd oberta a la VM.
- Res s'executa al portàtil: totes les comandes van a la VM amb `executa`. L'única excepció és la consola dels aparats de Packet Tracer, després d'un `pc`.
- Pràctiques amb diverses màquines (Kali + Metasploitable, Kali + Windows Server, client + servidor...): al principi, un `manual` perquè l'alumne les engegui totes i obri una terminal a cadascuna. Després, `vm "id" "Nom"` cada vegada que es canvia de màquina, sempre abans de l'`executa` o la `captura_vm`. Fes servir sempre el mateix id i nom per a la mateixa màquina dins l'script.
- Títols: només els de l'enunciat, amb la seva numeració.
- Cap títol buit: cada apartat porta el seu propi contingut just a sota. Mai ajuntar dos apartats en una sola captura (p. ex. 2.d i 2.e van separats).
- Preguntes teòriques ("Què és...?", "En quin fitxer...?"): resposta curta amb `text`. Afegeix-hi una comanda i `captura_vm` només si ho demostra (p. ex. `id` per al UID).
- Captures: només les importants o les que demana l'enunciat, en l'ordre en què es fan. El primer argument diu clarament què ha de veure's a la pantalla.
- Text explicatiu: una o dues frases curtes en català natural d'estudiant, en primera persona, explicant què es veu a la captura i, si hi ha una comanda, què fa cada opció. Sense negretes, sense frases solemnes, que no sembli IA. Les comandes com a text normal.
- Mai inventar resultats: si el text necessita una dada real (IP, versió, error, temps), fes `pregunta VAR "..."` després que surti a la pantalla i posa `$VAR` al text.
- Si una dada preguntada es fa servir dins d'una comanda (ports, IPs, rangs), la `pregunta` ha de dir el format exacte (p. ex. "separats per comes i sense espais").
- Mai dades personals escrites a mà dins el codi (noms, cognoms, usuaris): sempre `$ALUMNE`, `$COGNOM`, `$INICIALS`, `$USUARI` o una `pregunta`.
- Mai variables de l'entorn al codi (`$USER`, `$HOME`, `$HOSTNAME`...): l'script s'executa al portàtil i la pràctica es fa a la VM, així que tindrien el valor del portàtil.
- Noms d'usuari amb majúscules (p. ex. viladomsCognom): les eines gràfiques d'Ubuntu solen passar-los a minúscules. Si l'usuari es crea des de l'entorn gràfic, després fes `pregunta` del nom exacte que ha quedat i fes servir aquesta variable a les comandes i als textos. Avisa-ho també al resum final.
- Cometes: arguments entre cometes dobles; dins dels textos i comandes, escapa `\"`, `\$` i `` \` `` que no siguin variables de l'script. Si una comanda porta cometes dobles, posa-la entre cometes simples.
- Rutes de Windows: s'escriuen normals, amb una sola barra invertida (`obre "C:\Windows\System32"`, `executa "dir C:\Users\Public"`). L'única cosa prohibida és acabar l'argument en barra (`"C:\Users\"`), perquè tancaria malament les cometes: treu la barra final.

## Comprovació abans de lliurar
- Només hi ha `PRACTICA`, `TITOL` i crides a les funcions permeses, una per línia, acabant amb `final`.
- Cap `clic`, `doble_clic`, `clic_dret` ni `mou` amb coordenades (sí `clic_text`).
- Després de cada clic o drecera que obre una finestra hi ha un `espera_text`.
- Cap text de botó inventat.
- Els clics i les esperes importants tenen pla B (`|` o `si_falla`).
- Hi ha un `manual` per obrir la terminal de la VM (o de cada VM) abans del primer `executa`.
- A Packet Tracer: la topologia és `manual`, cada aparat té un `manual` per obrir-ne la finestra abans del seu `pc`, i els noms dels aparats són els mateixos al `manual` i al `pc`.
- Les IP de les màquines de la pràctica es prenen amb `ip_de`, no amb `pregunta`.
- Si hi ha més d'una màquina, cada canvi de màquina va precedit de `vm` i cap comanda va a la màquina equivocada.
- Cap `titol` seguit directament d'un altre `titol` del mateix nivell o inferior sense contingut entremig (un títol pare seguit dels seus subapartats sí que és correcte).
- No es tornen a preguntar ALUMNE, COGNOM, INICIALS ni USUARI.
- Cada variable nova s'omple amb `pregunta` abans de fer-se servir.
- Cometes equilibrades a cada línia.

## Lliurament
- Dona el codi en UN únic bloc de codi `bash`, sense res tallat. Si l'entorn permet desar fitxers, desa'l també com a `codi-<assignatura>-<id>.txt`.
- Després, en 3-4 línies: quantes captures té (automàtiques i manuals), quines dades noves haurà d'escriure l'alumne, quins passos ha de fer la persona a mà, i els avisos de la pràctica (p. ex. que a «Tus datos y teclado» de l'aplicació ha de triar el teclat que té la VM).
- Recorda-li com es fa servir: engegar la VM, obrir Scripts ASIX, enganxar el codi, «Preparar práctica» i «Ejecutar».
