# Windows Server: Escritorio remoto, rols, IIS i tallafocs

Normes de consola, administrador i cometes: `windows.md` §1. Textos en castellà. Tot el que porta (sense provar) surt dels informes d'anàlisi, no d'una execució.

## 1. Escriptori remot (servidor i client)
Textos de «Propiedades del sistema» → pestanya «Acceso remoto»: «Permitir conexiones de Asistencia remota a este equipo», «No permitir las conexiones remotas a este equipo», «Permitir las conexiones remotas a este equipo», «Permitir solo las conexiones desde equipos que ejecuten Escritorio remoto con Autenticación a nivel de red (recomendado)», «Seleccionar usuarios...» (obre «Usuarios de escritorio remoto» amb «Agregar...» i «Quitar»; «Administrador ya tiene acceso.»). Drecera subratllada: `alt+m` = permetre. L'opció bona és dins de la dolenta («No permitir…»): escriu el text sencer i deixa `si_falla tecla "alt+m"`. Per ordre: `reg add "HKLM\SYSTEM\CurrentControlSet\Control\Terminal Server" /v fDenyTSConnections /t REG_DWORD /d 0 /f` (entre cometes simples) i `Get-NetFirewallRule -Name "RemoteDesktop-*" | Enable-NetFirewallRule` (sense provar).
```bash
vm ws "Windows Server" "windows-server"
terminal "powershell admin"
neteja "net user alumnerdp /delete" 10
executa "net user alumnerdp Practica2027! /add" 10
executa 'reg add "HKLM\SYSTEM\CurrentControlSet\Control\Terminal Server" /v fDenyTSConnections /t REG_DWORD /d 0 /f' 10
executa "Get-LocalGroup -SID S-1-5-32-555 | Add-LocalGroupMember -Member alumnerdp" 10
executa "Get-LocalGroupMember -SID S-1-5-32-555" 10
ha_de_sortir "alumnerdp"
obre_admin "SystemPropertiesRemote" "Propiedades del sistema"
dins "Propiedades del sistema" marca "Permitir las conexiones remotas a este equipo"
captura_vm "la pestaña Acceso remoto con las conexiones remotas permitidas" "He permitido las conexiones remotas." "finestra"
```
- Client Windows: `cmdkey /add:TERMSRV/$IP_WS /user:alumnerdp /pass:Practica2027!` abans de `executa "mstsc /v:$IP_WS" 10` evita la finestra de credencials (el seu aspecte no s'ha capturat). Surt l'avís del certificat («No puede comprobarse la identidad…»): `espera_calma 10` + `si_veu "No puede comprobarse la identidad" clic_text "Sí"`. Espera l'escriptori remot amb `espera_text "Papelera de reciclaje" 180`.
- Dins la sessió, a pantalla completa, el teclat va al SERVIDOR: `terminal` hi obre la consola (Win+R viatja al servidor), però l'aplicació creu que encara és el Windows 10 (`context` ho ha de dir) (sense provar). `query user` mostra «rdp-tcp#0». Surt amb `executa "logoff" 5`; `$USUARI_VM` pot quedar equivocat i el teclat de la sessió pot ser un altre («ENG»): només ordres sense símbols rars.
- Client Linux: `xfreerdp3 /v:IP /u:usuari /cert:ignore &` (amb `&`, perquè no acaba; l'enunciat porta sovint un error de lletra a l'ordre). Dins la finestra remota `terminal` NO val (prendria Ctrl+Alt+T per Ubuntu): entra amb `clic_text "Escribe aquí para buscar."`, `tecleja "cmd"` i `tecla "Return"` (sense provar).

## 2. Administrador del servidor i assistent de rols
Per instal·lar un rol, millor l'ordre: `Install-WindowsFeature -Name RDS-RD-Server,RDS-Licensing -IncludeManagementTools` amb màxim 900 s i `ha_de_sortir "Success|Exit Code"` (surt «Restart Needed»: avís normal). L'assistent només si l'enunciat el demana. `servermanager` triga a obrir: `espera_text`. Textos: «Agregar roles y características», pàgines «Antes de comenzar», «Tipo de instalación», «Selección de servidor», «Roles de servidor», «Servicios de rol»; botons «< Anterior», «Siguiente >», «Instalar», «Cerrar», «Cancelar». Els noms de les pàgines es veuen sempre a l'esquerra: espera la frase de la pàgina («Seleccione uno o varios roles…», «Seleccione los servicios de rol que desea instalar…»). La llista de rols surt apretada: el lector enganxa «ServiciosdeEscritorioremoto» i no veu les caselles marcades (sense provar que `marca` hi acerti). Marcar el host de virtualització pot donar l'error buscat «No se puede instalar Hyper-V…» (finestra «Resultados de la validación», botó «Aceptar»): captura'l i desmarca el servei. En acabar surt «Hay pendiente un reinicio…».
```bash
vm ws "Windows Server" "windows-server"
terminal "powershell admin"
executa "servermanager" 5
espera_text "Agregar roles y características" 120
clic_text "Agregar roles y características"
espera_text "Antes de comenzar" 30
clic_text "Siguiente >"
espera_text "Tipo de instalación" 15
clic_text "Siguiente >"
espera_text "Selección de servidor" 15
clic_text "Siguiente >"
espera_text "Seleccione uno o varios roles" 20
roda_fins "Servicios de Escritorio remoto" "avall"
marca "Servicios de Escritorio remoto"
si_veu "Agregar características" clic_text "Agregar características"
clic_text "Siguiente >"
si_veu "Resultados de la validación" clic_text "Aceptar"
espera_text "Hay pendiente un reinicio" 900
clic_text "Cerrar"
```

## 3. IIS i tallafocs (sense provar: tot surt de l'ordre, no d'una execució)
Servidor web: instal·la, mira el binding, canvia de port i obre el port al tallafocs. Les cometes simples de dins de l'ordre són normals (`'Default Web Site'`); `neteja` torna el binding a 80 perquè es pugui repetir. Una regla de tallafocs nova, amb nom propi, i es treu amb `neteja`. El tallafocs, en acabar, es deixa ACTIVAT (`executa`, no `neteja`: es veu a la captura).
```bash
vm ws "Windows Server" "windows-server"
terminal "powershell admin"
neteja "Set-WebBinding -Name 'Default Web Site' -BindingInformation '*:8000:' -PropertyName Port -Value 80" 20
neteja "Remove-NetFirewallRule -DisplayName 'IIS8000'" 15
executa "Install-WindowsFeature -Name Web-Server -IncludeManagementTools" 900
ha_de_sortir "Success|Exit Code"
executa "Import-Module WebAdministration" 30
executa "Get-WebBinding | Format-Table protocol,bindingInformation" 20
ha_de_sortir "80"
executa "Set-WebBinding -Name 'Default Web Site' -BindingInformation '*:80:' -PropertyName Port -Value 8000" 20
executa "New-NetFirewallRule -DisplayName 'IIS8000' -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow | Out-Null" 15
executa "Get-NetFirewallRule -DisplayName 'IIS8000' | Format-Table DisplayName,Enabled,Action" 15
ha_de_sortir "IIS8000"
executa "(Invoke-WebRequest http://localhost:8000 -UseBasicParsing).StatusCode" 30
ha_de_sortir "200"
executa "Set-NetFirewallProfile -Profile Domain,Private,Public -Enabled False" 15
executa "Get-NetFirewallProfile | Format-Table Name,Enabled" 15
executa "Set-NetFirewallProfile -Profile Domain,Private,Public -Enabled True" 15
executa "ipconfig | findstr /i IPv4" 10
llegeix IP_WS "ip"
```
