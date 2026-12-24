---
name: codi-practica-asix
description: "Escriu el codi de pràctica per a l'aplicació Scripts ASIX a partir de l'enunciat d'una activitat d'ASIX (Linux, Windows, xarxes de VirtualBox, Packet Tracer, seguretat, administració remota): una llista de passos que l'app executa dins les màquines virtuals (ordres, clics, captures) i munta el Word. Fes-la servir quan et passin un enunciat i demanin «el codi de la pràctica», «el codi per a l'app», «el codi per a Scripts ASIX», «l'script de captures», «fes-me la pràctica amb l'app» o «el código de la práctica», i quan enganxin els avisos o el registre de l'app per corregir un codi. El codi no demana res a l'alumne llevat de les contrasenyes."
---

# Codi de pràctica per a Scripts ASIX

Objectiu: a partir de l'enunciat d'una activitat, donar el CODI de la pràctica (un pas per línia) que l'alumne enganxa a Scripts ASIX. Ha de funcionar a la primera i sense tocar res a mà, llevat de les contrasenyes de l'alumne.

## Què és l'aplicació
- Executa el codi DINS les màquines virtuals de VirtualBox: escriu ordres, fa clics buscant textos a la pantalla (OCR), fa captures i munta el Word amb els títols, els textos i les captures. No pensa: fa el que diu el codi.
- Ho fa SOLA: encén i desperta les màquines i sap quina és quina; obre terminals (Ctrl+Alt+T, Win+R); comprova el que ha teclejat abans de prémer Intro; espera que acabi cada ordre; accepta l'avís d'administrador de Windows quan només és Sí/No; quan cal una contrasenya de l'alumne (sudo, inici de sessió, «Se necesita autenticación») s'atura, espera que l'escrigui i segueix sola; reintenta i rescata clics; fa les captures.
- NO fa: escriure les contrasenyes de l'alumne, ni muntar la topologia de Packet Tracer, ni inventar res (si el codi no ho diu, no ho fa).
- Hi ha una IA (Gemini) que revisa i desatasca: llegeix els `context`, el que s'espera de cada ordre i el primer argument de `captura_vm`. Com més hi expliquis, millor.
- Només escrius CODI DE PASSOS: res de bash, funcions, bucles ni variables pròpies.

## Abans d'escriure
- Llegeix l'enunciat SENCER, també imatges i taules (les dades sovint són en una imatge). Corregeix els errors evidents (ordre mal escrita, IP que no quadra) i digues-ho al resum.
- Si hi ha la skill de l'assignatura (Implantació de SO → `tasques-implantacio-so-asix`; hacking ètic → `tasques-ciberseguretat-asix`; maquinari → `tasques-fonaments-maquinari-asix`; la resta → `tasques-asix` o `tasques-seguretat-asix`), fes-la servir per al contingut i per saber quines captures importen. Si no n'hi ha, no t'aturis: treballa només amb l'enunciat.
- Noms que posa l'enunciat: `Cognom` → `$COGNOM`, `Nom` → `$NOM`, `Inicials` → `$INICIALS`, també dins un nom compost (`adminCognom` → `admin$COGNOM`; si hi va enganxat un número o lletres, amb claus: `${NOM}1`). Un nom que l'enunciat dona sencer (un usuari, la contrasenya, un grup) és de la pràctica: es copia literal. Si dubtes entre `$NOM` i `$COGNOM`, fes cas de la paraula de l'enunciat i digues-ho al resum.
- Una màquina que l'alumne no té (la del professor, un servidor extern) no la inventis: deixa l'apartat fora amb un `context` que ho digui i apunta-ho al resum. Mai un `manual` ni una `pregunta` per suplir-la.
- Pregunta NOMÉS el que no es pot deduir: sistema i idioma de cada màquina i, en feina per parelles, quina part toca. Si no contesten, suposa el normal del curs (Windows i Ubuntu en castellà, Kali en anglès) i digues-ho.
- Mira quin tipus de pràctica és (taula del final) i llegeix la referència i l'exemple que toquen ABANS d'escriure.

## Forma del codi
Capçalera (`PRACTICA`, `TITOL`, i si se saben `MODUL`, `RA`, `PROFESSOR`, `CURS`), un pas per línia i `final`. L'esquelet:
`context` general → `vm` de CADA màquina amb el seu sistema → (xarxa) → per apartat: `titol`, `context` si aporta, `neteja` si cal repetir, ordres amb la seva comprovació, `captura_vm`.

```bash
PRACTICA="ISO-DEMO"
TITOL="Exemple: un usuari i un grup a Ubuntu Server"
context "Objectiu: crear l'usuari alumne1 i el grup grupprova a Ubuntu Server (consola, sense escriptori) i comprovar que alumne1 hi és."
vm srv "Ubuntu Server" ubuntu-server
terminal
neteja "sudo userdel -r alumne1" 10
neteja "sudo groupdel grupprova" 10
titol "1" "Crea un usuari i un grup"
context "Correcte: useradd i groupadd no escriuen res; es comprova amb grep."
executa "clear"
executa "sudo useradd -m -s /bin/bash alumne1"
executa "sudo groupadd grupprova"
executa "grep alumne1 /etc/passwd"
ha_de_sortir "alumne1:x:"
captura_vm "la línia d'alumne1 a /etc/passwd amb el shell /bin/bash" "Creo l'usuari amb useradd i comprovo amb grep que surt a /etc/passwd." "terminal"
final
```

## Regles d'or (i el perquè)
1. Cap `manual` ni `pregunta` evitable: l'app ja encén, inicia sessió, obre terminals i llegeix IP i noms. Cada parada és un pas que pot encallar l'alumne. Única `pregunta` acceptada: un número personal que cap màquina no té (el XX d'un bloc d'adreces): la primera de tot, i al resum.
2. La contrasenya de l'ALUMNE (sudo, inici de sessió, «Se necesita autenticación») MAI al codi: l'app espera que l'escrigui. Mai `escriu` darrere d'un `sudo` (l'única excepció: les contrasenyes NOVES que demanen `sudo passwd X` i `sudo adduser X`, amb dos `escriu`; el validador no avisa). Les contrasenyes de la PRÀCTICA (les dona l'enunciat o te les inventes, `Practica2027!`) sí, amb `escriu` o dins l'ordre.
3. Dades de l'alumne amb variables (`$ALUMNE`, `$COGNOM`, `$NOM`, `$INICIALS`, `$USUARI`, `$USUARI_VM`, `$HOST_VM`): el codi serveix per a qualsevol alumne. Res de personal escrit; mai `$USER` o `$HOME` sense escapar (`\$HOME`).
4. Cada ordre important porta la seva comprovació (`ha_de_sortir "A|B"`), i cada error buscat, `executa_error`: sense això l'app (i la IA) no saben què és «bé».
5. Les dades que surten per pantalla es llegeixen (`llegeix`, `ip_de`): no es pregunten ni s'inventen.
6. Fitxers de configuració amb `fitxer … linia … fi_fitxer`, no amb `nano`/`vi` (el sagnat es perdria).
7. Finestres: `obre "x" "text que s'ha de veure"` (el TÍTOL de la finestra nova o un text del seu panell, mai un que ja pugui ser a la pantalla: «Home», «Archivos», «Red»…; només no l'obre un altre cop si la finestra de DAVANT ja és la del programa), `dins "Títol"` per acotar, textos EXACTES en l'idioma de la màquina i alternatives amb `|`. Mai coordenades. Mai un text inventat: si no n'estàs segur, dona alternatives i digues-ho. Si es pot fer per ordre, fes-ho per ordre. Després d'un `clic_dret_text`, el pas següent és el clic a l'entrada del menú; una confirmació que pot sortir es preveu amb `si_veu "…" clic_text "…"` (`finestres.md`).
8. `captura_vm "què es veu" "text"`: el primer es comprova (concret, amb noms reals), el segon va al Word.
9. Títols i numeració de l'enunciat; cap títol buit; teoria amb `text`; textos d'alumne breus, en primera persona, sense inventar resultats.
10. Ordres que acaben soles (`ping -c 4`) i amb un màxim de segons generós a les llargues (`apt`, `nmap`: 300-900); els segons són un màxim, no una espera.
11. Es pot repetir la pràctica: `neteja` al principi de tot el que es crea (usuaris, grups, carpetes, regles).
12. Valida SEMPRE abans de lliurar: `python3 scripts/valida.py codi.txt` (cap error, cap avís; si un avís no procedeix, explica-ho al resum). 0 i 0 només vol dir que la sintaxi és bona: rellegeix cada `text` en veu alta i comprova cada sortida esperada contra la màquina de l'enunciat.
13. El llenguatge no té pas per a tot (taules de Word, la finestra de VirtualBox, muntar cables, escriure un fitxer a Windows). No n'inventis cap: resol-ho amb el que hi ha (`text` per fila, ordres) i digues-ho al resum. Cada parada que l'alumne no pot evitar, també.

14. Tres paranys vistos a les màquines reals. (a) Les xifres i les adreces es casen ENTERES: `repeteix_fins "date +%S" "5" 20` no casa mai (surt «56» o «05»); bé: `repeteix_fins "ip -4 -br addr show eth0" "10.10.10.60" 40`. (b) `espera_no_text` mira TOTA la pantalla: `espera_no_text "Servicios"` no acaba si «Servicios» també és a l'ordre escrita a la terminal; tria un text que només surti a la finestra. (c) Un programa amb finestra llançat des de la terminal va amb `&` al final (`executa "gnome-calculator &" 3`, no sense `&`) i la seva finestra s'espera amb `espera_text`.

## Quin fitxer llegir
| Si la pràctica té… | Llegeix |
|---|---|
| Tots els passos, amb arguments i valors | `referencia/passos.md` |
| Ordres, sudo, contrasenyes, `llegeix`, `fitxer`, paginadors, errors buscats | `referencia/terminal.md` |
| Finestres: `obre`, `dins`, `omple`, `marca`, `tria`, textos de botons | `referencia/finestres.md` |
| Usuaris, grups, permisos, serveis, netplan, GNOME, Kali, Debian | `referencia/linux.md` |
| Windows: net user, lusrmgr, secpol, carpetes compartides, ISE, `sessio` | `referencia/windows.md` |
| Windows Server: Escritorio remoto, rols, IIS, tallafocs | `referencia/windows-server.md` |
| IP, DHCP, DNS, ping, Red NAT, Wireshark | `referencia/xarxes.md` |
| Routers, switches, IOS, `pc_obre`, `pc_ip` | `referencia/packet-tracer.md` |
| Kali contra una víctima, nmap, Wireshark/tshark, hashes | `referencia/seguretat.md` |
| Títols, textos, captures, `ressalta`, capçalera | `referencia/document.md` |
| Revisar el codi o corregir-lo amb avisos | `referencia/comprovacio.md` |

Exemples complets i validats (copia'n l'estil, no el contingut):
- `exemples/iso-linux-usuaris.txt`: usuaris, grups i permisos a Ubuntu Server, amb un error buscat.
- `exemples/iso-linux-grafic.txt`: Xarxa i Usuaris de GNOME per finestres.
- `exemples/iso-windows-usuaris.txt`: usuaris i grups a Windows 10, per consola i per `lusrmgr.msc`, amb `sessio`.
- `exemples/iso-xarxa.txt`: Red NAT, IP fixa a Windows i a Ubuntu, pings entre màquines.
- `exemples/xarxes-packet-tracer.txt`: dos routers per sèrie i dos PC.
- `exemples/seguretat-escaneig.txt`: Kali contra una víctima, descobriment i `nmap -sV`.
- `exemples/ciber-hashes.txt`: hashes i `john` a Kali.
- `exemples/sad-escriptori-remot.txt`: Windows Server + Windows 10 amb Escritorio remoto.
`referencia/context-ia.md` NO és per a tu: és la xuleta que l'app dona a Gemini.

## Entrega
1. El codi en UN sol bloc de codi (etiqueta bash), sencer; si pots, desa'l també com a `codi-<assignatura>-<id>.txt`.
2. Després, 4-6 línies: màquines que fa servir (amb sistema i idioma suposats), quantes captures, QUINES CONTRASENYES haurà d'escriure l'alumne i quan (sudo, inici de sessió; amb `sessio`, la de tornada, una sola vegada si encadenes les sessions), què has corregit de l'enunciat, els avisos pendents qualsevol pas fora de les màquines (la captura de VirtualBox, el `manual` de Packet Tracer, el XX) i el que el llenguatge no cobreix (taules, ISE a cegues…).
3. Com es fa servir: obrir Scripts ASIX, enganxar el codi, «Preparar práctica» i «Ejecutar». Les màquines les encén l'app.
4. Si l'alumne enganxa avisos o el registre de l'app: `referencia/comprovacio.md`; corregeix només el que diuen i dona el codi sencer.
