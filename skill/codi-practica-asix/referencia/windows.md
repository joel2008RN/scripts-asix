# Windows 10/11 i Windows Server

Textos de pantalla en castellà (el curs fa servir Windows en castellà); en una VM en un altre idioma, comprova-los. Tot el que porta (sense provar) surt dels informes d'anàlisi, no d'una execució en una màquina.

## 1. Normes
- Una consola d'administrador al principi (`terminal "admin"` o `terminal "powershell admin"`) i tota la pràctica en ella: `net user`, `net localgroup`, `netsh`, `icacls`, `secedit` i `New-NetIPAddress` donen «Error de sistema 5» sense permisos. Una sola consola per màquina: `terminal "powershell admin"` des del principi serveix també per a `net`, `netsh` i `icacls`. Després d'una finestra, tanca-la pels seus botons i torna a posar el mateix `terminal`: si la consola que demana ja és davant, no en obre una altra (si no ho és, n'obre una de nova).
- L'enunciat demana cmd i PowerShell a la mateixa màquina: comença amb `terminal "admin"` (cmd) i fes-hi tota la part de cmd; per a la de PowerShell, `terminal "powershell admin"`, que n'obre una de nova perquè la de davant no és PowerShell. Després ja no es torna a cmd: `terminal "admin"` es queda al PowerShell, que també és d'administrador. Si no cal veure l'indicador de cmd, tot en `powershell admin` i digues-ho al resum.
- Les ordres es comproven sense distingir majúscules (`whoami` escriu en minúscules). Una ruta de Windows amb `\n` o `\t` (`C:\noms.txt`) no és cap escapada: es queda tal qual (veure `terminal.md`); davant d'una variable, en canvi, dues barres: `"C:\Users\\$USUARI_VM"`.
- Els noms dels grups canvien amb l'idioma («Administradores», «Usuarios», «Usuarios de escritorio remoto»). Si el codi ha de valer en qualsevol idioma, a PowerShell tria el grup pel seu SID: 544 administradors, 545 usuaris, 555 escriptori remot (`Get-LocalGroup -SID S-1-5-32-555 | Add-LocalGroupMember -Member alumne1`).
- PowerShell amb `$`, `"` o `(`: tot l'argument entre cometes SIMPLES. L'aplicació hi substitueix igualment `$COGNOM`, `$NOM`…, així que cap variable de PowerShell pot dir-se com una variable de l'alumne. Si l'ordre porta cometes simples, ves entre dobles i escapa `\"` i `\$`. Rutes de xarxa: sempre entre simples.
- Contrasenyes de la pràctica: lletres i xifres (es tecleja igual amb teclat espanyol o anglès) i que compleixin la directiva (3 tipus de caràcter, la longitud mínima i sense el nom d'usuari). Mai la de l'alumne.
- Errors que surten sols i el revisor podria prendre per fallades: «Error de sistema 1378» (ja és membre del grup), «Error de sistema 5» (sense permisos), «NET HELPMSG 2245» (la contrasenya no compleix la directiva), «Acceso denegado». Si es busquen: `executa_error`.
- Un fitxer sense extensió (`hosts`, `lmhosts`) no s'obre amb doble clic al Bloc de notas: obre'l des del Bloc de notas, `obre_admin "notepad C:\Windows\System32\drivers\etc\hosts" "hosts"` (sense provar), o millor per ordre (`type`, `Add-Content`).
- `cls` abans del que es captura. Ordres llargues: màxim generós (`executa "…" 900`).

## 2. Usuaris i grups per ordre
`net user x pass /add` també fica l'usuari a «Usuarios»; `New-LocalUser` NO (per això en surt l'error 1378 si l'hi tornes a afegir). Sense «debe cambiar la contraseña»: és el normal amb `net user`.
```bash
vm w10 "Windows 10" "windows"
terminal "powershell admin"
neteja "net user alumne1 /delete" 10
neteja "net localgroup grupprova /delete" 10
executa "net user alumne1 Practica2027! /add" 10
ha_de_sortir "correctamente|correctly"
executa "net localgroup grupprova /add" 10
executa "net localgroup grupprova alumne1 /add" 10
executa "net localgroup Administradores alumne1 /add" 10
executa_error "net localgroup Usuarios alumne1 /add" "1378" 10
executa "net user alumne1" 10
neteja "net user alumne2 /delete" 10
executa 'New-LocalUser -Name alumne2 -Password (ConvertTo-SecureString "Practica2027!" -AsPlainText -Force) -Description "Usuari de prova"' 20
executa "Get-LocalGroup -SID S-1-5-32-545 | Add-LocalGroupMember -Member alumne2" 10
executa "Get-LocalGroupMember -SID S-1-5-32-545" 10
ha_de_sortir "alumne2"
```
- PowerShell ISE (si l'enunciat el demana; sense provar): `executa` NO val dins ISE: Ctrl+D porta el cursor al panell d'ordres de baix, `tecleja` + `Return` i `ha_de_sortir` mira la finestra. Acaba l'ordre amb un valor (`… | Format-Table Name,Enabled`): si acabés en un nom d'ordre, el desplegable d'IntelliSense podria agafar l'Intro. Una ordre per `tecleja`.
```bash
obre_admin "powershell_ise" "Administrador: Windows PowerShell ISE"
tecla "ctrl+d"
tecleja "Get-LocalUser | Format-Table Name,Enabled"
tecla "Return"
espera_calma 5
ha_de_sortir "Enabled" 15
captura_vm "PowerShell ISE amb la taula d'usuaris locals i la columna Enabled" "A l'ISE llisto els usuaris locals." "finestra"
clic_icona "Tancar"
espera_no_text "Windows PowerShell ISE" 15
```
- 200 usuaris d'un fitxer (no hi ha `fitxer` a Windows: res d'escriure un `.ps1` ni una llista a mà): genera els noms amb una sola línia i crea'ls amb un bucle: `executa '1..200 | ForEach-Object { "alumne$_" } | Set-Content C:\noms.txt'`, i `executa 'Get-Content C:\noms.txt | ForEach-Object { New-LocalUser -Name $_ -NoPassword | Out-Null }' 120`; comprova amb `executa '(Get-LocalUser | Where-Object Name -like "alumne*").Count'` (sense provar).

## 3. Usuaris i grups per lusrmgr.msc
Textos comprovats en captures: finestra «lusrmgr - [Usuarios y grupos locales (local)]»; arbre «Usuarios y grupos locales (local)», «Usuarios», «Grupos»; panell «Acciones» (repeteix «Usuarios» o «Grupos» com a capçalera); menú «Archivo», «Acción», «Ver», «Ayuda». «Usuario nuevo»: «Nombre de usuario:», «Nombre completo:», «Descripción:», «Contraseña:», «Confirmar contraseña:», les caselles «El usuario debe cambiar la contraseña en el siguiente inicio de sesión» (VE MARCADA), «El usuario no puede cambiar la contraseña», «La contraseña nunca expira», «La cuenta está deshabilitada», botons «Crear» i «Cerrar». Després de «Crear» el diàleg queda obert i buit (amb la primera casella marcada altra vegada): crea'ls tots seguits. «Grupo nuevo»: «Nombre de grupo:» (a 1024x768 es parteix en dos renglons), «Descripción:», «Miembros:», «Agregar...», «Quitar», «Crear», «Cerrar». Selector: veure `finestres.md`. L'entrada del menú «Usuario nuevo...» / «Grupo nuevo...» no surt a cap captura (sense provar).
```bash
executa "lusrmgr.msc" 5
espera_text "Usuarios y grupos locales" 40
doble_clic_text "Usuarios" 1
clic_text "Acción"
clic_text "Usuario nuevo"
espera_text "Nombre de usuario" 15
dins "Usuario nuevo" omple "Nombre de usuario" "alumne1"
dins "Usuario nuevo" omple "Contraseña" "Practica2027!"
dins "Usuario nuevo" omple "Confirmar contraseña" "Practica2027!"
dins "Usuario nuevo" desmarca "El usuario debe cambiar la contraseña en el siguiente inicio de sesión"
dins "Usuario nuevo" marca "La contraseña nunca expira"
dins "Usuario nuevo" clic_text "Crear"
dins "Usuario nuevo" clic_text "Cerrar"
espera_no_text "Confirmar contraseña" 15
doble_clic_text "alumne1"
espera_text "Propiedades: alumne1" 15
dins "Propiedades: alumne1" clic_text "Miembro de"
dins "Propiedades: alumne1" clic_text "Agregar..."
espera_text "Seleccionar Grupos" 15
dins "Seleccionar Grupos" omple "Escriba los nombres de objeto" "Administradores" "sota"
dins "Seleccionar Grupos" clic_text "Aceptar"
dins "Propiedades: alumne1" clic_text "Aceptar"
```
Tanca lusrmgr amb `clic_icona "Tancar"` quan la finestra sigui al davant, i `terminal "admin"`.

## 4. Directives (secpol.msc, gpedit.msc)
Les finestres de propietats de cada directiva NO surten a cap captura: configura per ordre i obre secpol només per a la captura. `net accounts` cobreix longitud, vigència i bloqueig (la vigència màxima ha de ser MAJOR que la mínima; la mínima per defecte és 0 i `/minpwage` no cal); la complexitat va per `secedit` (sense provar). Si l'enunciat vol veure la política per finestres, obre secpol i captura la llista de la dreta (les files i els seus valors surten tal com els deixa l'ordre); amb `executa "gpupdate /force" 60` es refresca. La sortida en castellà de `net accounts` («Longitud mínima de la contraseña», «Umbral de bloqueo», «Duración del bloqueo») és (sense provar): si només necessites que s'hi vegi el valor, `ha_de_sortir` amb el número. Textos de secpol: «Directiva de seguridad local», «Directivas de cuenta», «Directiva de contraseñas», «Directiva de bloqueo de cuenta», «La contraseña debe cumplir los requisitos de complejidad», «Longitud mínima de la contraseña» (hi ha tres files que la contenen), «Vigencia máxima de la contraseña», «Umbral de bloqueo de cuenta», «Duración del bloqueo de cuenta». `gpedit.msc` només a Pro/Enterprise («Editor de directivas de grupo local», sense provar).
```bash
terminal "powershell admin"
executa "net accounts /minpwlen:8 /maxpwage:90 /lockoutthreshold:5 /lockoutduration:30 /lockoutwindow:30" 10
executa "secedit /export /cfg C:\Windows\Temp\sec.inf" 20
executa "(Get-Content C:\Windows\Temp\sec.inf) -replace 'PasswordComplexity = 0','PasswordComplexity = 1' | Set-Content -Encoding Unicode C:\Windows\Temp\sec.inf" 20
executa "secedit /configure /db C:\Windows\security\local.sdb /cfg C:\Windows\Temp\sec.inf /areas SECURITYPOLICY" 60
executa_error "net user prova abc /add" "2245" 10
executa "secpol.msc" 5
espera_text "Directiva de seguridad local" 40
doble_clic_text "Directivas de cuenta"
clic_text "Directiva de contraseñas"
ha_de_sortir "Longitud mínima de la contraseña" 15
```

## 5. Carpetes compartides i permisos
Per ordre (`icacls`: `F` total, `M` modificar, `RX` lectura i execució, `(R,W)` lectura i escriptura; `(OI)(CI)` arriba a subcarpetes i fitxers). Amb PowerShell, els parèntesis van entre cometes (`"grupprova:(OI)(CI)M"`) i tot l'argument entre cometes simples.
```bash
terminal "powershell admin"
neteja "net share dades /delete" 10
executa "mkdir C:\dades" 10
executa "net share dades=C:\dades /grant:grupprova,CHANGE" 10
executa 'icacls C:\dades /grant "grupprova:(OI)(CI)M"' 10
executa 'icacls C:\dades /deny "alumne3:(OI)(CI)F"' 10
executa "icacls C:\dades" 10
ha_de_sortir "grupprova"
```
Per finestres (sense provar excepte els textos que ho diuen). Propiedades: `clic_text` sobre la carpeta i `alt+Return`. Pestanyes «General», «Compartir», «Seguridad»; «Compartir» surt també a la cinta: `dins`. «Uso compartido avanzado...» obre «Uso compartido avanzado» («Compartir esta carpeta», «Nombre del recurso compartido:», «Permisos»); allà «Permisos de dades» (recurs: files «Control total», «Cambiar», «Leer»); a «Seguridad», «Editar...» obre un altre «Permisos de dades» (NTFS: «Control total», «Modificar», «Lectura y ejecución», «Mostrar el contenido de la carpeta», «Lectura», «Escritura»); mateix títol: tanca el primer abans d'obrir l'altre. «Agregar...» obre «Seleccionar Usuarios o Grupos» (`dins "Seleccionar Usuarios"`); el grup acabat d'afegir queda seleccionat. Columnes «Permitir» i «Denegar»; «Denegar» a «Control total» marca les altres i en acceptar surt una confirmació («Desea continuar», no capturada). Per no donar permisos a «Todos», `clic_text "Todos"` + `clic_text "Quitar"`.
- `marca_cella "Lectura" …`: «Lectura» és part de «Lectura y ejecución», que és MÉS amunt: per donar lectura marca «Lectura y ejecución» (marca també «Lectura»); per escriure, «Modificar» o «Escritura». Al recurs compartit, «Cambiar» o «Leer».
- Si es denega l'accés, l'Explorador diu «Actualmente no tiene permiso de acceso a esta carpeta»: el botó «Continuar» té l'escut d'administrador, NO el premis. Per comprovar-ho com un altre usuari, millor per ordre (`executa_error "dir C:\dades" "Acceso denegado|Access is denied"`) dins una `sessio`.
```bash
vm w10 "Windows 10" "windows"
terminal "powershell admin"
neteja "net share dades /delete" 10
executa "mkdir C:\dades" 10
obre "C:" "Disco local (C:)"
clic_text "dades"
tecla "alt+Return"
espera_text "Propiedades: dades" 15
dins "Propiedades: dades" clic_text "Compartir"
dins "Propiedades: dades" clic_text "Uso compartido avanzado..."
espera_text "Uso compartido avanzado" 15
dins "Uso compartido avanzado" marca "Compartir esta carpeta"
dins "Uso compartido avanzado" clic_text "Permisos"
espera_text "Permisos de dades" 15
dins "Permisos de dades" clic_text "Agregar..."
espera_text "Seleccionar Usuarios" 15
dins "Seleccionar Usuarios" omple "Escriba los nombres de objeto" "grupprova" "sota"
dins "Seleccionar Usuarios" clic_text "Comprobar nombres"
dins "Seleccionar Usuarios" clic_text "Aceptar"
dins "Permisos de dades" marca_cella "Cambiar" "Permitir"
dins "Permisos de dades" clic_text "Aceptar"
dins "Uso compartido avanzado" clic_text "Aceptar"
dins "Propiedades: dades" clic_text "Seguridad"
dins "Propiedades: dades" clic_text "Editar..."
espera_text "Permisos de dades" 15
dins "Permisos de dades" clic_text "Agregar..."
dins "Seleccionar Usuarios" omple "Escriba los nombres de objeto" "grupprova" "sota"
dins "Seleccionar Usuarios" clic_text "Aceptar"
dins "Permisos de dades" marca_cella "Lectura y ejecución" "Permitir"
dins "Permisos de dades" clic_text "Aceptar"
si_veu "Desea continuar" clic_text "Sí"
```

## 6. Xarxa
`obre "ncpa.cpl" "Conexiones de red"` (textos vistos en captures). Els quatre camps d'IP són un control especial: `omple` ja ho sap. «Ethernet» surt 3 cops: `clic_dret_text "Ethernet"` va bé. La pestanya «Configuración alternativa» només hi és amb la IP automàtica. IP fixes entre la .10 i la .99 (el DHCP de `xarxa_nat` reparteix .100-.200); veure `xarxes.md`.
```bash
vm w10 "Windows 10" "windows"
terminal "powershell admin"
obre "ncpa.cpl" "Conexiones de red"
clic_dret_text "Ethernet"
clic_text "Propiedades"
espera_text "Propiedades de Ethernet" 15
doble_clic_text "Protocolo de Internet versión 4 (TCP/IPv4)"
espera_text "Usar la siguiente dirección IP" 15
dins "Propiedades: Protocolo" marca "Usar la siguiente dirección IP"
dins "Propiedades: Protocolo" omple "Dirección IP" "22.22.22.50"
dins "Propiedades: Protocolo" omple "Máscara de subred" "255.255.255.0"
dins "Propiedades: Protocolo" omple "Puerta de enlace predeterminada" "22.22.22.1"
dins "Propiedades: Protocolo" marca "Usar las siguientes direcciones de servidor DNS"
dins "Propiedades: Protocolo" omple "Servidor DNS preferido" "8.8.8.8"
dins "Propiedades: Protocolo" clic_text "Aceptar"
dins "Propiedades de Ethernet" clic_text "Cerrar|Aceptar"
si_veu "Conexiones de red" clic_icona "Tancar"
terminal "powershell admin"
repeteix_fins "ipconfig" "22.22.22.50" 60
```
DHCP: `marca "Obtener una dirección IP automáticamente"` i `marca "Obtener la dirección del servidor DNS automáticamente"`. Per `netsh` (sense sortida si va bé) i PowerShell (a PowerShell, neteja abans l'IP vella):
```bash
executa "netsh interface ip set address name=Ethernet static 22.22.22.60 255.255.255.0 22.22.22.1" 15
executa "netsh interface ip set dns name=Ethernet static 8.8.8.8" 15
repeteix_fins "ipconfig" "22.22.22.60" 60
neteja 'Remove-NetRoute -InterfaceAlias "Ethernet" -DestinationPrefix 0.0.0.0/0 -Confirm:$false' 15
neteja 'Remove-NetIPAddress -InterfaceAlias "Ethernet" -AddressFamily IPv4 -Confirm:$false' 15
executa 'New-NetIPAddress -InterfaceAlias "Ethernet" -IPAddress 22.22.22.70 -PrefixLength 24 -DefaultGateway 22.22.22.1' 20
executa 'Set-DnsClientServerAddress -InterfaceAlias "Ethernet" -ServerAddresses 1.1.1.1,8.8.8.8' 15
ha_de_sortir "1.1.1.1"
```

## 7. Configuració i serveis
Configuració de Windows 10 amb una URI per Win+R (sense provar): `obre "ms-settings:signinoptions" "Opciones de inicio de sesión"`; també `ms-settings:otherusers` («Familia y otros usuarios») i `ms-settings:yourinfo` («Su información»). Serveis, per ordre: `Get-Service -Name Spooler`, `Stop-Service`, `Set-Service -Name Spooler -StartupType Disabled`; a PowerShell, `sc` és un àlies: fes servir `sc.exe`. Les sortides diuen `Running` / `Stopped`. Per finestres: `obre "services.msc" "Servicios (locales)|Servicios (local)"` i `roda_fins` (veure `finestres.md`).

## 8. sessio i sessio_alumne (experimental)
`sessio "usuari" "contrasenya"` fa `tsdiscon` (la sessió de l'alumne es queda oberta al darrere), tria l'usuari a la pantalla d'inici i escriu la contrasenya de la PRÀCTICA; `sessio_alumne` tanca la sessió de la pràctica, torna a la pantalla d'inici i espera que l'alumne escrigui la seva: és l'única parada.
- Es poden encadenar: `sessio "A"` … `sessio "B"` … i UN sol `sessio_alumne` al final (cada `sessio` deixa l'anterior desconnectada; sense provar). Així l'alumne escriu la seva contrasenya UNA vegada, no una per usuari. Una captura de «sessió real» de cada usuari només si l'enunciat ho exigeix; si no, `runas`.
- Només usuaris creats per la pràctica (mai `$USUARI`), sense «debe cambiar la contraseña…» (si no, el primer inici la demana i bloqueja el codi) i amb una contrasenya que compleixi la directiva.
- UN sol intent: 5 errors bloquegen el compte 30 minuts, també els administradors, si hi ha directiva de bloqueig.
- El primer inici d'un usuari nou triga minuts (espera fins a 300 s). Agrupa tot el que cal fer amb un usuari en UNA sessió.
- Dins la sessió nova la consola és nova: `terminal` (o `terminal "admin"`).
- Si l'enunciat no exigeix una sessió real, `runas /user:alumne1 cmd` + `escriu` amb la contrasenya de la pràctica obre una consola com aquell usuari (sense provar).
```bash
sessio "alumne1" "Practica2027!"
terminal
executa "whoami" 10
ha_de_sortir "alumne1"
executa_error "dir C:\Users\Administrador" "Acceso denegado|Access is denied" 10
sessio_alumne
```
