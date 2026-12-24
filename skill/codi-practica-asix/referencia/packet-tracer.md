# Cisco Packet Tracer

Llegeix-ho quan l'enunciat parli de routers, switches, IOS, RIP, rutes estàtiques, DCE/DTE o «Packet Tracer». Exemple complet: `exemples/xarxes-packet-tracer.txt`.

Packet Tracer és al PC de l'alumne (Linux amb GNOME), no en una VM: res de `vm` ni de `terminal` aquí. Si està instal·lat al Windows real, l'aplicació no el pot manejar.

## Què fa l'aplicació i què no

- FA: obrir la finestra d'un aparell i la seva pestanya (`pc_obre`), posar la IP d'un PC (`pc_ip`), escriure ordres IOS amb `executa` (segueix l'indicador i els modes sola), passar les pàgines de `--More--` (`executa_tot`), esperar els avisos del router (`espera_calma`) i fer captures NOMÉS de la finestra de Packet Tracer.
- NO FA: muntar la topologia (aparells, mòduls, cables, noms): és el `manual` únic del principi (apartat següent). Tampoc obre Packet Tracer ni el `.pkt`: l'alumne el té obert. La primera vegada que veu un `pc`, l'aplicació demana un permís (un clic a «Continuar», no una contrasenya).
- NO ES POT: `obre`, `obre_admin`, `clic_icona`, `alt+F4`, combinacions Ctrl+Alt+tecla ni coordenades. A la IA no li arriben imatges d'aquest ordinador, només text: el `context` i els textos esperats hi pesen molt.

## Topologia: UN `manual` al principi

Una sola parada, amb TOT el que l'alumne ha de muntar: models, noms, cables, ports i quin extrem és el DCE. Si l'enunciat dóna un `.pkt` fet, el `manual` és només «obre aquest fitxer». Cap `manual` més: ni per obrir finestres ni per posar IP.

```bash
manual "Munta a Packet Tracer: dos Router-PT anomenats R1 i R2 i dos PC-PT anomenats PC0 i PC1. Cables: Copper Cross-Over de PC0 FastEthernet0 a R1 FastEthernet0/0; Serial DCE de R1 Serial2/0 a R2 Serial2/0 (comença el cable pel R1); Copper Cross-Over de R2 FastEthernet0/0 a PC1 FastEthernet0. Quan acabis, pulsa Continuar"
pc "Cisco Packet Tracer"
captura_vm "La topologia amb R1, R2, PC0 i PC1 i els enllaços" "Aquesta és la topologia que he muntat." "finestra"
```

```text
Router-PT         FastEthernet0/0, Serial2/0, Serial3/0 (sense mòduls: el recomanat)
1841 + WIC-2T     FastEthernet0/0, Serial0/0/0 (el mòdul es posa amb el router apagat)
1941 + HWIC-2T    GigabitEthernet0/0, 0/1, Serial0/0/0, Serial0/0/1
PC-PT             FastEthernet0
Switch 2960-24TT  FastEthernet0/1 … 0/24, GigabitEthernet0/1
Cables            Copper Straight-Through (PC-switch, switch-router), Copper Cross-Over (PC-router,
                  router-router per Ethernet), Serial DCE (entre routers)
```

- Usa Router-PT si l'enunciat no imposa el model: afegir un mòdul és arrossegar-lo, i això no s'automatitza. Els dibuixos dels enunciats diuen G0/1 o S0/0/0, però deixen adaptar-ho: usa els noms d'interfície del model que triïs i digues-ho al resum.
- DCE és l'extrem on COMENÇA el cable «Serial DCE»: digues amb quin router s'ha de començar.
- Els noms dels aparells són els de l'etiqueta de la topologia (els de la imatge de l'enunciat: R0, R1, Router0…); `pc_obre` els busca per aquest nom i l'`hostname` d'IOS convé que sigui el mateix. Si adaptes el model o les interfícies, escriu-ho en un `text` de l'apartat de muntatge («Faig servir Router-PT, FastEthernet0/0 i Serial2/0 en lloc de G0/0 i S0/0/0») perquè el professor no ho prengui per un error.
- Si l'enunciat demana accés per CONSOLA: al `manual` afegeix un cable «Console» del PC (RS 232) al router (Console) i, després, `pc_obre "PC0" "Desktop" "Terminal"`; si surt «Terminal Configuration», `si_veu "Bits Per Second" clic_text "OK"` (sense provar); les ordres IOS hi van amb `executa` com a la CLI.

## PC i consola de cada aparell

```bash
pc "Cisco Packet Tracer"
pc_ip "PC0" "192.168.10.2" "255.255.255.0" "192.168.10.1"
pc_obre "R1" "CLI"
si_veu "initial configuration dialog" escriu "no"
tecla "Return"
executa "enable"
executa "configure terminal"
executa "interface serial 2/0"
executa "ip address 10.0.0.1 255.255.255.252"
executa "do show controllers serial 2/0"
si_surt "DCE" executa "clock rate 64000"
executa "no shutdown"
executa "end"
espera_calma 3
executa "copy running-config startup-config"
tecla "Return"
executa_tot "show running-config" "Configuració en execució de R1" 3
pc_obre "PC0" "Desktop" "Command Prompt"
```

- `pc_obre "R1" "CLI"` porta la finestra davant (l'obre si cal) i deixa el teclat a dins; pestanyes: `CLI`, `Desktop`, `Config`. En `Desktop`, la utilitat: `Command Prompt`, `IP Configuration`, `Terminal`.
- Els noms curts es llegeixen malament («R1» com «RI», «PC0» com «PCO», «CLI» com «CLT»): no usis mai `clic_text "R1"`; `pc_obre` i `pc_ip` ja ho toleren.
- Els `$VAR` (`llegeix`, `pregunta`) valen a `executa`, `text`, `captura_vm` i `pc_ip`; a `context` no (hi va tal qual: escriu-hi la xifra si cal). La IP del PC, per `pc_ip` (escriu `ipconfig IP MÀSCARA PORTA` al Command Prompt i ho comprova). La finestra «IP Configuration» té quatre etiquetes repetides i una «X» confusa: només si el professor la vol veure, `pc_obre "PC0" "Desktop" "IP Configuration"` + `captura_vm` `(sense provar)`.
- Un router nou pregunta «Would you like to enter the initial configuration dialog?»: respon `no` (només la primera vegada que s'obre cada router) i `Return`. El `tecla "Return"` sempre s'executa; si no hi ha diàleg, és un Intro buit a l'indicador, sense mal.
- `copy running-config startup-config` pregunta «Destination filename [startup-config]?»: `tecla "Return"` a la línia següent.
- `show running-config`, `show startup-config`, `show interfaces` i `show controllers` surten per pàgines (`--More--`): `executa_tot "ordre" "peu" 3` (fa ell mateix les captures: no hi afegeixis `captura_vm`; si en surten menys pàgines que les indicades, para sol; si la sortida hi cap sencera, millor `executa` + `captura_vm`), mai `tecla "space"` a mà. `terminal length` no existeix a Packet Tracer.
- Després de `no shutdown`, `end` i `clock rate` l'aplicació ja espera 1,5 s; afegeix `espera_calma 3` quan activis el segon extrem d'un enllaç: els avisos `%LINK-5-CHANGED` i `%LINEPROTO-5-UPDOWN` surten sols i parteixen l'ordre següent.
- `clock rate` només al DCE. `do show controllers serial 2/0` va DINS de la configuració de la interfície (el `do` executa ordres d'EXEC) i el `si_surt` mira la sortida d'aquesta ordre; si fessis `show controllers` abans de `configure terminal`, les ordres següents canviarien «l'última sortida». La paraula «DCE» és `(sense provar)`.

## Plantilles d'ordres IOS per tasca

```bash
pc "Cisco Packet Tracer"
pc_obre "R1" "CLI"
executa "configure terminal"
executa "hostname R1"
executa "interface fastEthernet 0/0"
executa "ip address 192.168.10.1 255.255.255.0"
executa "no shutdown"
executa "exit"
executa "router rip"
executa "version 2"
executa "no auto-summary"
executa "network 192.168.10.0"
executa "exit"
executa "ip route 192.168.20.0 255.255.255.0 10.0.0.2"
executa "ip host R2 10.0.0.2"
executa "end"
executa "show ip interface brief"
executa "show ip route"
executa "show hosts"
```

- RIP: una `network` per cada xarxa directament connectada. Ruta estàtica: `ip route XARXA MÀSCARA SEGÜENT_SALT`, i una de tornada a l'altre router. `ip host NOM IP` deixa fer `ping R2`. Entre interfícies és `exit` (no `end`: surt de la configuració).
- Una `executa` per ordre: l'aplicació va seguint `R1(config)#`, `R1(config-if)#`, `R1(config-router)#`.

## Fallos buscats, pings i esperes

```bash
pc "Cisco Packet Tracer"
pc_obre "PC0" "Desktop" "Command Prompt"
executa_error "ping 192.168.20.2" "Destination host unreachable|Request timed out" 40
repeteix_fins "ping 192.168.20.2" "Lost = 0" 90
pc_obre "R1" "CLI"
repeteix_fins "ping 10.0.0.2" "Success rate is 100 percent" 90
repeteix_fins "show ip route" "via 10.0.0.2" 90
```

- El fallo que l'enunciat busca (ping abans de les rutes, `ping B` sense taula de host) va amb `executa_error`, un `text` just abans que ho digui («ha de fallar») i un `context`; si no, la IA ho marcaria com a error.
- Un ping que falla tarda més de 14 s: dóna 40 segons. El primer ping perd un paquet (ARP; al router surt `.!!!!`): `repeteix_fins` amb «Lost = 0» o «Success rate is 100 percent»; mai textos amb `%`. Els ports d'un 2960 triguen uns 30 s a posar-se en verd, i RIP triga a mostrar les rutes `R`: `repeteix_fins`, mai `espera` fix.
- Missatges normals: avisos `%LINK-…`, `startup-config is not present` abans de guardar, `down/down` mentre l'altre extrem no és actiu, primer ping perdut. Posa'ls al `context` de la pràctica.
- Contrasenyes de la pràctica (`enable secret`, `line vty`, telnet): les dóna l'enunciat o te les inventes (`Practica2027!`), van amb `escriu` just després de l'ordre que les demana i no es veuen en teclejar-les. L'indicador canvia a cada salt de telnet `(sense provar)`:

```bash
pc "Cisco Packet Tracer"
pc_obre "PC0" "Desktop" "Command Prompt"
executa "telnet 10.0.0.1" 20
escriu "Practica2027!"
```

## Dades de l'enunciat i càlculs

- Topologia i taula d'adreces solen ser una IMATGE: llegeix-la sencera. Corregeix els errors evidents (falta «interface» davant de «fastEthernet 0/0», `end` entre interfícies en lloc d'`exit`, una IP de l'exemple que no quadra amb la taula) i digues-ho al resum.
- L'aplicació no calcula: tu fas l'adreçament (primera IP útil, màscara, subxarxes) i el deixes escrit al `context`, al `text` i a les ordres.
- Un número per alumne (XX): és l'única `pregunta` acceptada (cap màquina no el té): la primera de tot, no el fixis tu (el document ha de ser personal) i digues-ho al resum. `$XX` a les ordres i als `text` (`${XX}` si va enganxat a lletres o xifres):

```bash
pregunta XX "Quin número XX et toca?"
pc "Cisco Packet Tracer"
pc_obre "R1" "CLI"
executa "ip address 192.168.${XX}.1 255.255.255.224"
```

```text
/24 255.255.255.0 (254 equips)   /27 255.255.255.224 (30)    /30 255.255.255.252 (2, enllaços sèrie)
/25 255.255.255.128 (126)        /28 255.255.255.240 (14)    8 subxarxes d'un /24: /27, salt de 32
/26 255.255.255.192 (62)         /29 255.255.255.248 (6)
```

- Les respostes de teoria («Definicions», «Repte IA»): `titol` + `text` breu amb la teva resposta (`document.md`); no inventis el que l'enunciat demana que l'alumne contrasti amb una IA: digues-ho al resum.
- Capturas: topologia (`pc "Cisco Packet Tracer"`), `show ip interface brief`, `show ip route`, ping correcte i ping fallit, `show running-config`. `captura_vm` surt només d'aquella finestra. Si l'enunciat demana els LEDs/enllaços en verd, fes una SEGONA captura de la topologia al final (primer argument «tots els enllaços en verd»); la del muntatge pot ensenyar-los encara en taronja.
- Taules a omplir de l'enunciat (segments, adreces, rutes): l'aplicació no munta taules de Word; un `text` per fila amb el format «R0 Fa0/0: 192.168.${XX}.1/24» i digues-ho al resum.
- Sortides de Packet Tracer (sense provar; si dubtes, `ha_de_sortir` amb alternatives): `show ip route` marca `C` i `S` (Router-PT no sol treure `L`); ping d'un PC: «Lost = 0»; d'un router: «Success rate is 100 percent»; `tracert`: acaba amb «Trace complete.»; `show controllers serial 2/0` diu «DCE» o «DTE».
