# Finestres: obrir, omplir, marcar i esperar

Llegeix-ho si la pràctica té passos gràfics. Un pas de finestra busca el text a la pantalla amb un lector (OCR) i hi fa clic o hi escriu: per això el text ha de ser EXACTE, en l'idioma de la màquina i només un text que es vegi de debò. Si no n'estàs segur, no el posis: dona alternatives amb `|` i avisa al resum (sense provar).

## 1. Ordre de preferència
1. Una ordre de terminal (`executa`): l'aplicació comprova que s'ha escrit bé i que ha acabat. Si l'enunciat no obliga a l'entorn gràfic, configura per ordre i obre la finestra només per a la captura.
2. `obre`: molt més fiable que buscar una finestra amb clics.
3. Clics per text (`clic_text`, `omple`, `marca`, `tria`…) amb el text exacte del botó o de l'etiqueta.
4. `clic_icona`, només per a botons sense text.
5. MAI coordenades (`clic`, `doble_clic`, `clic_dret`, `mou`): no saps on cauran.
Si l'enunciat diu «a través de l'entorn gràfic», fes-ho per finestres de debò (i, si vols, comprova-ho per ordre).

## 2. Obrir: obre, obre_admin, terminal
- `obre "programa" "text"`. Windows: Win+R i escriu el que posis (`lusrmgr.msc`, `secpol.msc`, `ncpa.cpl`, `services.msc`, `mstsc`, `C:`). Una ruta de xarxa va entre cometes SIMPLES: `obre '\\localhost\dades'` (entre dobles, `\\` es queda en una barra). Ubuntu d'escriptori: una ordre (`gnome-control-center users`) va per Alt+F2; un nom («Terminal») va pel cercador, que el mostra tallat. Servidors sense escriptori: res d'`obre`.
- El 2n argument és un text que s'ha de veure quan s'obre (espera fins a 40 s). Només no l'obre un altre cop si la finestra de DAVANT ja és la del programa (el títol porta el nom o el text, i el text es veu a dins). Tria un text que només tingui la finestra NOVA (el seu títol, o un text del seu panell), mai un que ja surti a la consola, a l'escriptori o en una altra finestra: confon l'espera. Mai genèrics com «Home», «Archivos», «File System», «Inicio», «Escritorio», «Red», «Usuarios» o «Configuración»: el validador avisa.
- Configuració de GNOME: obre DIRECTAMENT l'apartat que vols, `obre "gnome-control-center network" "Cableado|VPN"`. S'obre amb aquest apartat triat i la llista de l'esquerra pot quedar baixada: obrir-ne un altre i fer clic a la llista falla (`linux.md`).
- `obre_admin` (només Windows): Ctrl+Maj+Intro. El «Control de cuentas de usuario» el contesta l'aplicació si és un Sí/No que ha provocat el codi (ajust activat per defecte); si demana contrasenya, l'escriu l'alumne. Mai `clic_text "Sí"` per a això.
- Per tornar a escriure ordres després d'una finestra: tanca-la amb els seus botons (`Cerrar`, `Aceptar`) i posa `terminal` (o `terminal "admin"`). Si la consola ja és davant, no fa res; si no, n'obre una de nova.
```bash
vm w10 "Windows 10" "windows"
terminal "admin"
obre "ncpa.cpl" "Conexiones de red"
obre_admin "lusrmgr.msc" "Usuarios y grupos locales"
obre '\\localhost\dades' "localhost"
vm ubu "Ubuntu Desktop" "ubuntu"
obre "gnome-control-center users" "Desbloquear|Iniciar sesión automáticamente"
```

## 3. dins: buscar només dins d'una finestra
`dins "Títol"` abans d'un pas: només busca dins la finestra amb aquest títol (el de la seva barra). Fes-lo servir SEMPRE que hi hagi finestres apilades o textos repetits: «Aceptar» i «Cancelar» (pare i fill), «Descripción» (columna i etiqueta), «Usuarios» (arbre, capçalera, carpeta de C:), «Compartir» (cinta i pestanya). Ordre: `[si_falla | si_veu "T"] [dins "V"] pas`. Si el títol porta un nom variable, posa només el principi (`dins "Propiedades:"`, sense provar). Dues finestres amb el mateix títol («Permisos de…» del recurs compartit i de NTFS): tanca la primera abans d'obrir l'altra.
```bash
dins "Usuario nuevo" omple "Nombre de usuario" "alumne1"
dins "Usuario nuevo" clic_text "Crear"
si_veu "Usuario nuevo" dins "Usuario nuevo" clic_text "Cerrar"
```

## 4. Clics per text
- Text COMPLET i exacte, amb els punts suspensius i els signes: «Agregar...» i «Agregar» són botons diferents, «Editar...» és el botó i «Editar» surt en una frase; «Siguiente >», «< Anterior».
- Curt (2-3 paraules) i sense ñ si pots. El lector perd els accents, llegeix la ñ com «ni» o «n», enganxa paraules i confon «rm»/«m» i «ri»/«n» («Pemisos», «Descnipcion»). L'aplicació compara sense accents ni espais i ho tolera, però un text llarg falla més.
- Mai un tros d'una paraula ni d'un altre text: «Habilitar» no és «Deshabilitar», «Permitir» no és «No permitir». Escriu el text sencer.
- Alternatives per idioma o versió: `|`. El número `n` tria quina aparició si el text surt diverses vegades, però millor `dins`.
- Després d'un `clic_dret_text` (o `clic_dret_icona`), el pas següent és el clic a l'entrada del menú (`clic_text "Propiedades"`) o un `espera_text` d'una entrada del menú; mai un `espera_text` d'una altra cosa: el menú tapa la pantalla i l'aplicació creuria que el clic dret ha anat malament.
- No premis botons amb l'escut d'administrador (el «Continuar» de «Actualmente no tiene permiso de acceso a esta carpeta»).
- `clic_prop "text" "on" [píxels]`: clic al costat d'un text (`sobre`, `sota`, `esquerra`, `dreta`), per a icones enganxades a un nom (l'engranatge d'una connexió d'Ubuntu: `clic_prop "Conectado" "dreta"`, sense provar a quina distància cau; millor configurar per `nmcli`).
```bash
clic_text "Agregar..."
clic_text "Siguiente >|Següent >|Next >"
clic_text "Aceptar" 2
doble_clic_text "Protocolo de Internet versión 4 (TCP/IPv4)"
clic_dret_text "Ethernet"
clic_prop "Conectado" "dreta"
```

## 5. Formularis: omple, marca, desmarca, tria, marca_cella
- `omple "Etiqueta" "valor" ["on"] [n]`: escriu al camp de la DRETA de l'etiqueta (si no, a sota). `"sota"`: etiqueta a sobre del camp (Configuració d'Ubuntu, selector d'objectes de Windows). `"dins"`: el text és dins el camp (RustDesk, «Introduzca el ID remoto»). `n`: quina etiqueta si en surten diverses. Comprova que ha quedat escrit (menys en contrasenyes, que mostren punts) i no prem Intro.
- Etiqueta sense els dos punts. «Contraseña» i «Confirmar contraseña» són dues etiquetes: l'aplicació tria la que ÉS el que demanes (provat amb pantalles fabricades, sense provar en una màquina).
- Contrasenyes de la pràctica sí; la de l'alumne MAI.
- `marca` / `desmarca`: caselles, opcions (botons rodons) i interruptors. Si ja són com es demana, no hi toquen, i mai fan dos clics. `n` si l'etiqueta surt dues vegades (a Red d'Ubuntu, `desmarca "Automático" 1` és el de DNS i el 2 el de Rutas).
- Compte amb l'ordre: «Usuario nuevo» porta marcada «El usuario debe cambiar la contraseña en el siguiente inicio de sesión» i, mentre ho està, «La contraseña nunca expira» és grisa. Primer `desmarca`, després `marca`.
- Botons d'opció: text sencer i únic («Usar la siguiente dirección IP», «Manual»).
- `tria "Etiqueta" "Opció"`: desplegable («Tipo:», «Se aplica a:» a Windows).
- `marca_cella "fila" "columna"`: casella d'una rejilla de permisos (les cel·les «Permitir» i «Denegar» no tenen text propi). Compara la cel·la abans i després. La fila és un text: si és part d'un altre («Lectura» dins «Lectura y ejecución»), escriu la fila sencera que vols (`windows.md` §5).
```bash
dins "Usuario nuevo" omple "Contraseña" "Practica2027!"
dins "Usuario nuevo" desmarca "El usuario debe cambiar la contraseña en el siguiente inicio de sesión"
dins "Usuario nuevo" marca "La contraseña nunca expira"
dins "Seleccionar Usuarios" omple "Escriba los nombres de objeto" "alumne1; alumne2" "sota"
marca "Usar la siguiente dirección IP"
tria "Tipo" "Permitir"
dins "Permisos de dades" marca_cella "Cambiar" "Permitir"
dins "Permisos de dades" desmarca_cella "Leer" "Denegar"
desmarca "Automático" 1
```

## 6. Esperar, rodar i finestres que a vegades surten
- `espera_text "T" [s]` després de cada pas que canvia la pantalla, amb un text que només surti si ha anat bé (el títol nou). Mai un tros de l'ordre acabada d'escriure ni un text que ja es veia. En un assistent els noms de les pàgines es queden a l'esquerra tota l'estona: espera la frase de la pàgina nova.
- `ha_de_sortir "A|B" [s]` darrere d'una acció mira la finestra de davant: ho confirma tot sol sense tornar a buscar.
- `espera_no_text "T" [s]`: fins que un text DEIXI de veure's (un diàleg que es tanca).
- `espera_calma [s]`: pantalla quieta 1,5 s. Entre pàgines d'un assistent. Abans de cada captura ja la fa sola.
- `roda_fins "T" ["avall"]`: gira fins que es vegi el text (llistes llargues). Millor que `roda "avall" 5` a cegues (`roda` gira on s'ha fet l'últim clic: fes abans un `clic_text` dins la llista).
- `espera N`: només si no hi ha cap text per esperar (la pantalla no canvia); sempre és millor `espera_text`, `repeteix_fins` o `espera_calma`.
- `si_veu "T" pas` i `si_no_veu "T" pas`: finestres que de vegades surten. Només miren 1,5 s: abans, un `espera_calma`.
- Si un clic pot obrir una confirmació, preveu-la just darrere: `clic_text "Aplicar"` i `si_veu "Confirmar cambios" clic_text "Sí"`. L'aplicació respecta el que el codi ja preveu i no ho desfà.
```bash
vm w10 "Windows 10" "windows"
terminal
obre "services.msc" "Servicios (locales)|Servicios (local)"
roda_fins "Windows Update" "avall"
clic_text "Windows Update"
roda "amunt" 2
espera 2
captura_vm "La llista de serveis amb Windows Update" "He baixat per la llista fins a trobar el servei."
dins "Servicios" clic_icona "Tancar"
espera_no_text "Servicios (locales)" 15
executa "mstsc /v:10.0.2.15" 5
espera_calma 10
si_veu "No puede comprobarse la identidad" clic_text "Sí"
espera_text "Papelera de reciclaje" 120
```

## 7. Icones sense text
- `clic_icona "Nom" ["zona"]`: l'aplicació passa el ratolí per sobre de cada icona i llegeix el rètol que treu el sistema. El primer argument és EL NOM («Papelera», «Configuración», «Exportar lista»), mai la forma («rodona», «blava»). Pot ser en català, castellà o anglès. Zona: `dalt`, `baix`, `esquerra`, `dreta`, `centre` o dos junts (`"dalt dreta"`): posa-la sempre.
- `doble_clic_icona` i `clic_dret_icona` igual. Si el botó té text, `clic_text`.
- Tancar, minimitzar i maximitzar: `clic_icona "Tancar"` (sense zona) fa servir el teclat sobre la finestra de davant.
- Una icona sense rètol (barra de dalt d'Ubuntu) pot fallar: busca una altra via (ordre, `clic_prop` des d'un text proper). `manual` és l'últim recurs.
```bash
clic_icona "Papelera" "baix dreta"
doble_clic_icona "Papelera" "baix dreta"
clic_dret_icona "Configuración" "dalt dreta"
clic_icona "Tancar"
```

## 8. Què fa sola l'aplicació (i què no)
- Abans de cada clic: mira la pantalla, tria la finestra de DAVANT, acota amb `dins`, no repeteix mai un clic sobre caselles o interruptors i comprova el que ha escrit en un camp.
- Si un pas de finestra no troba el seu text: segona mirada, el mateix botó en un altre idioma («Desa» → «Guardar»), finestra de darrere, baixar i pujar per la llista, menús (Archivo, Edición…), Escape i, al final, la IA (màxim 2 consultes per pas). Tot el que rescata surt als avisos de l'informe.
- És una xarxa de seguretat, no una excusa: escriu igualment el text exacte, amb `espera_text` o `ha_de_sortir` darrere de cada pas important.
- NO arregla: un botó d'una pestanya on encara no s'ha entrat, un programa que no és obert, un text inventat. Això ha d'estar bé al codi.
- Si l'alumne t'enganxa avisos de l'informe («està dins del menú Archivo», «en aquesta màquina es diu…», «indica quin amb el número»), corregeix el codi amb el que diuen (`comprovacio.md`).

## 9. Textos exactes de finestres corrents (castellà)
- Botons: «Aceptar», «Cancelar», «Aplicar», «Siguiente >», «< Anterior», «Finalizar», «Agregar...», «Quitar», «Cerrar», «Sí», «No». Català i anglès (sense provar): `"Aceptar|Accepta|OK"`, `"Cancelar|Cancel·la|Cancel"`, `"Aplicar|Aplica|Apply"`, `"Finalizar|Finalitza|Finish"`, `"Agregar...|Afegeix...|Add..."`, `"Cerrar|Tanca|Close"`, `"Sí|Yes"`.
- Selector d'objectes («Seleccionar Usuarios» / «Seleccionar Grupos»): «Seleccionar este tipo de objeto:», «Desde esta ubicación:», «Escriba los nombres de objeto que desea seleccionar (ejemplos):» (el camp és a SOTA; diversos noms amb `;`), «Tipos de objeto...», «Ubicaciones...», «Comprobar nombres», «Opciones avanzadas...».
- «Control de cuentas de usuario» (permís d'administrador): el gestiona l'aplicació.
- «Se necesita autenticación» (Ubuntu): camp «Contraseña», botons «Cancelar» i «Autenticar»: contrasenya de l'ALUMNE, la fa sola l'espera.
- Pantalla d'inici de sessió de Windows: llista d'usuaris a baix a l'esquerra i camp «Contraseña»: la porta `sessio` / l'alumne.
- Aviso de certificat de Escritorio remoto: «No puede comprobarse la identidad del equipo remoto. ¿Desea conectarse de todos modos?», casella «No volver a preguntarme sobre conexiones a este equipo», botons «Sí» i «No» (el lector llegeix «Sí» com «SI»; «No» surt moltes vegades: `dins`).
- Les finestres de Windows (lusrmgr, permisos, secpol, ncpa.cpl, assistent de rols) són a `windows.md`; Configuració d'Ubuntu, a `linux.md`.
