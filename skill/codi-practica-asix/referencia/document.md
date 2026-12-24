# El document: capçalera, títols, textos i captures

L'aplicació munta el Word només amb tres coses: els `titol`, els `text` i les captures (`captura_vm` / `captura`). Els `context` NO hi surten: són per a la IA de l'aplicació. Tot el que escriguis aquí ho llegirà el professor.

## Capçalera
- `PRACTICA` (obligatòria): codi curt, sense espais ni accents (`ISO-A2.3`, `XARXES-3`). `TITOL` (obligatòria): el títol de l'activitat tal com surt a l'enunciat.
- Opcionals, si l'enunciat o l'alumne les donen: `MODUL`, `RA`, `PROFESSOR`, `CURS`. Surten a la portada del document. `CURS` és el curs acadèmic (2026-2027), no el grup; `RA` només si l'enunciat el diu. Si no les saps, no les posis i no te les inventis; si l'alumne et diu el nom del professor, escriu-lo tal qual (no el deduïs mai).
- Dins de les cometes d'una capçalera, un `"`, un `$` o una barra s'escapen amb barra (`\"`, `\$`, `\\`).

## Títols: els de l'enunciat
- `titol "id" "títol"`: mateixa numeració i mateix nom que l'enunciat, sense afegir-ne ni ajuntar-ne. Un apartat sense numerar → ids correlatius (`"1"`, `"2"`).
- Cap títol buit: just sota hi va contingut (ordres, `text` o captura). Un títol pare seguit dels seus subapartats és correcte.
- Mai dos apartats en una sola captura (2.d i 2.e van separats).
- Un enunciat que només numera «Exercici N» i fa servir lletres (a, b, c…) per a frases d'una mateixa tasca: un `titol` per exercici i una captura per cada cosa que es demostra; si cada lletra demana la seva evidència (captura o resposta), un `titol` per lletra («1.a»).
- Si l'enunciat porta errors evidents (una ordre amb una lletra de més, una IP que no quadra amb la taula), corregeix-los al codi i digues-ho al resum.

## text: una resposta d'alumne
- Una o dues frases, en primera persona, català natural d'estudiant: «Creo l'usuari alumne1 amb useradd; -m crea la home i -s posa el shell.» Les ordres, com a text normal; sense negretes ni frases solemnes (que no sembli feta per una IA).
- Preguntes teòriques («Què és el UID?»): `text` curt (2-4 frases: què és, per a què serveix i, si l'enunciat enumera opcions, una frase per opció) amb la resposta. Si parla d'una ordre (`pwd`, `df -h`, una opció de `nmap`), executa-la i captura-la; si és pura teoria, només `text`. Sense skill d'assignatura, suposa el nivell d'ASIX1 i apunta al resum el que no has pogut verificar.
- Taula a omplir de l'enunciat: l'aplicació no munta taules de Word; un `text` per fila («Equip: valor, valor») i digues-ho al resum.
- Mai inventar resultats: si el text diu una dada real (IP, UID, versió, error, temps), llegeix-la amb `llegeix` i posa `$VAR` al text.
- Les contrasenyes no surten mai als `text` ni al segon argument de `captura_vm`.

```bash
executa "id -u alumne1"
llegeix UID_A "numero"
text "El UID d'alumne1 és $UID_A: és el número que identifica l'usuari dins del sistema."
```

## captura_vm "què es veu" "text" ["retall"]
- Primer argument = el que HA DE VEURE'S a la pantalla (és el que l'aplicació i la IA comproven): concret, amb els noms reals («la finestra Usuario nuevo amb alumne1 i la casella La contraseña nunca expira marcada»). Mai buit ni igual al segon (el validador ho avisa).
- Segon argument = el text que va al Word, sota la imatge: una frase d'alumne.
- Retall (opcional): `finestra` (només la finestra de davant: la millor per a diàlegs), `terminal` (només la terminal: la millor per a ordres), `tot` (tota la pantalla de la VM). A Packet Tracer ja surt només la seva finestra.
- Abans de capturar: `executa "clear"` (a Windows `cls`) perquè només es vegi l'ordre i la seva sortida; la captura la fa l'aplicació quan la pantalla ja està quieta i mai d'un bloqueig.
- Va DESPRÉS de l'ordre o de l'acció que mostra, i la sortida ha de cabre a la pantalla (si no, `| head`, `| tail` o `executa_tot`).

```bash
executa "clear"
executa "ls -l /tmp/informe.txt"
captura_vm "ls -l amb els permisos del fitxer informe.txt" "Amb ls -l veig els permisos: lectura i escriptura per al propietari." "terminal"
```

## ressalta "A|B": recuadre vermell
Va ABANS de la `captura_vm` que ha de dur-lo; es poden posar diversos seguits (s'acumulen). Serveix per ensenyar el que demana l'enunciat (la IP, el permís, l'error). El text ha d'estar a la pantalla en aquell moment; amb `|` dones alternatives.

```bash
executa "ip -4 -br addr show enp0s3"
ressalta "10.20.30.60"
captura_vm "la IP 10.20.30.60 de la targeta enp0s3" "La targeta té la IP fixa que he posat." "terminal"
```

## Quantes captures
- Les que demana l'enunciat («captura de pantalla de…») i les que demostren una cosa (el resultat d'una ordre, la finestra final d'una configuració). No una per ordre.
- Una per apartat que ho demani, en l'ordre de l'enunciat. Un apartat de teoria pot no en portar. Com a ordre de magnitud, 15-25 captures per a una activitat de 6-8 exercicis.
- Si l'enunciat diu «primer configura la xarxa» sense demanar captura, no en posis (l'app ja fa `xarxa_nat`); ofereix-la al resum.
- `captura "què" "text"` només per a coses de FORA de les màquines (la configuració de la xarxa NAT de VirtualBox): l'aplicació s'atura i l'alumne la fa. És l'únic pas manual que queda a part de les contrasenyes; digues-ho al resum.

```bash
captura "la configuració de la Red NAT LAB1 a VirtualBox" "Aquesta és la xarxa NAT que he creat a VirtualBox."
```

## context: per a la IA, no per al Word
- El primer `context`, abans de qualsevol `titol`, és l'objectiu de la pràctica (sistemes, què es fa, què és «bé»). Els següents valen per a l'apartat en curs.
- Digues-hi el que no es veu: «useradd no escriu res si va bé», «el ping ha de fallar (cortafuegos)», «contrasenya de la pràctica, no de l'alumne». Escrit en castellà o català, curt. Un `context` per apartat quan hi ha una ordre muda, una sortida tallada (`head`, `-L 2`), una dada que varia entre màquines o un error buscat.
- Plantilles: ordre muda («X no escriu res; es comprova amb Y»); finestra («Correcte: la finestra T mostra A, B i C; no s'ha de tocar D»); error buscat («L'error E és el resultat correcte»); error de l'enunciat («L'enunciat diu -sL per idle scan: és -sI; es fa -sI»).
- Dades que surten de l'ordre no es posen a `context` (no es substitueixen): ves al `text` amb `$VAR`.
- No hi posis contrasenyes de l'alumne.

```bash
context "Objectiu: crear alumne1 i grupprova a Ubuntu Server i demostrar que un usuari de fora del grup no pot llegir el fitxer (error de permís buscat)."
titol "1" "Usuaris i grups"
context "Correcte: useradd i groupadd no escriuen res; es comprova amb grep."
```

## Plantilla de Word pròpia
L'alumne pot triar un `.docx` propi als ajustos de l'aplicació («Plantilla de Word propia»): el codi no ho toca. Si l'enunciat demana un format concret (portada, peu), digues-ho al resum perquè l'alumne triï la plantilla.
