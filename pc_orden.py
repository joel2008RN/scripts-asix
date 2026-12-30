"""pc_orden: órdenes, instalar, descargar y ajustes del escritorio en el ordenador del alumno (capacidad C).

Catálogo cerrado:
    orden            una orden en el ordenador. Va por cajas (lo decide `clasificar`, nunca el modelo):
                       · consulta   (nivel 0) lista blanca de programas de solo mirar con sus argumentos validados: se
                                    ejecuta sin tarjeta;
                       · tarjeta    (nivel 1 o 2) lo demás que se conoce, o lo que no se conoce (nivel 2, «no sé
                                    explicarte qué hace»): tarjeta con la orden exacta y qué hace (texto del programa);
                       · otra       hay una operación mejor para eso (borrar → papelera, instalar, descargar, leer…);
                       · prohibida  nunca, se pida como se pida: sudo/su, contraseñas en la orden, código en la línea
                                    (sh -c, python -c…), operadores de la consola (| ; & > < $ `), lanzadores (env,
                                    xargs…), leer lo vedado, apagar, bloquear, formatear, rm/dd/mkfs…
                     `peligro.peligrosa` va de SEGUNDA red: si dice algo de una consulta, pasa a tarjeta roja con su
                     motivo (está pensada para las máquinas y deja pasar demasiado; PC-ARCHIVOS 1.4).
    instalar         instalar un programa (apt por PackageKit o pkexec, snap, flatpak --user): tarjeta con nombre,
    desinstalar      descripción y tamaño; la contraseña la escribe el alumno en el cuadro del sistema. Sin con qué, se
                     dice y se da la orden para que la lance él.
    descargar        solo https, nunca a direcciones privadas, con tarjeta (qué, de dónde, cuánto); a la carpeta de
                     descargas, nunca ejecutable (0644), con su SHA-256 y «Deshacer» (a la papelera).
    ver_ajustes      los ajustes del escritorio de la lista cerrada `AJUSTES` y cómo están (nivel 0).
    ajuste           cambiar uno de esa lista (nivel 1, con tarjeta y «Deshacer»).
    deshacer_ajuste  volver a dejarlo como estaba.

LA TARJETA. Los módulos nunca preguntan ni esperan: lo que necesita el sí del alumno devuelve «necesita_permiso» con
la tarjeta en `permiso` ({"tipo": "orden"|"instalar"|"desinstalar"|"descargar"|"ajuste", "clave", "nivel", "titulo",
"texto", "detalle", "aviso", "opciones"}). Si el alumno dice que sí, quien llama hace `conceder(permiso["clave"], ctx)` y
vuelve a llamar a `hacer` con LOS MISMOS argumentos: el sí vale para esa orden exacta, en esa carpeta y en esa tarea, y
una sola vez. El sí va en `ctx.concedido`, donde el modelo no llega: nada de lo que ponga en los argumentos cuenta.
Los permisos de carpeta (tarjeta «Solo esta vez / Siempre / No») son los de pc_base y salen igual, antes.

Puertas al ordenador de verdad: pc_base.ejecutar (todas las órdenes), RED (las descargas; la de verdad revienta bajo
el cerrojo) y la escritura de la descarga, que se apoya en las piezas internas de pc_base (ver `_escribir_descarga`).
"""
import hashlib
import ipaddress
import json
import os
import re
import shlex
import socket
import ssl
import stat
import urllib.parse
from datetime import datetime

import pc_base as B
import pc_sistema

# ================================================================ catálogo

OPS = {
    # «orden»: el nivel de verdad sale de `clasificar` (0, 1 o 2); `validar` lo devuelve en args["nivel"]
    "orden": {"nivel": 2, "nivel_segun": "validar", "args": ("orden", "carpeta", "segundos"), "segundos": 600},
    "instalar": {"nivel": 2, "args": ("nombre", "fuente"), "segundos": 900},
    "desinstalar": {"nivel": 2, "args": ("nombre", "fuente"), "segundos": 900},
    "descargar": {"nivel": 2, "args": ("url", "nombre"), "segundos": 1800},
    "ver_ajustes": {"nivel": 0, "args": (), "segundos": 20},
    "ajuste": {"nivel": 1, "args": ("clave", "valor"), "segundos": 10},
    "deshacer_ajuste": {"nivel": 1, "args": ("id",), "segundos": 10},
}

MAX_ORDEN = 1000              # letras de una orden
MAX_PALABRAS = 40
SEGUNDOS_CONSULTA = (1, 120)  # tope de tiempo de una consulta (por defecto 15)
SEGUNDOS_TARJETA = (1, 600)   # y de una orden con tarjeta
TOPE_DESCARGA = 4 * 1024 ** 3          # 4 GB
TOPE_SIN_TAMANO = 500 * 1024 ** 2      # si el sitio no dice cuánto ocupa, se para a los 500 MB
MARGEN_DISCO = 1024 ** 3               # siempre queda 1 GB libre
MAX_REDIRECCIONES = 5

# ================================================================ textos (es, ca, en)

TEXTOS = {
    "op_mala": ("No sé hacer «{op}» con órdenes.", "No sé fer «{op}» amb ordres.", "I can't do «{op}» with commands."),
    "parado": ("Has pulsado Parar: he parado.", "Has premut Atura: he parat.", "You pressed Stop: I stopped."),
    "no_instalado": ("«{prog}» no está instalado en este ordenador.", "«{prog}» no està instal·lat en aquest ordinador.",
                     "«{prog}» is not installed on this computer."),
    # cajas
    "prohibida": ("Esa orden no la ejecuto: {motivo}", "Aquesta ordre no l'executo: {motivo}", "I won't run that command: {motivo}"),
    "otra": ("Para eso hay otra manera: {motivo}", "Per a això hi ha una altra manera: {motivo}", "There is another way for that: {motivo}"),
    # motivos de «prohibida» (lo que lee el alumno; el modelo lo recibe en castellano)
    "m_operadores": ("una orden cada vez, sin | ; & > < $ ni `: si hacen falta varias, van una a una.",
                     "una ordre cada cop, sense | ; & > < $ ni `: si en calen diverses, van una a una.",
                     "one command at a time, without | ; & > < $ or `: if you need several, one by one."),
    "m_comillas": ("las comillas no están bien cerradas.", "les cometes no estan ben tancades.", "the quotes are not closed properly."),
    "m_larga": ("es demasiado larga.", "és massa llarga.", "it is too long."),
    "m_ruta_prog": ("solo programas instalados, por su nombre; para un guion tuyo: «bash guion.sh» o «python3 programa.py».",
                    "només programes instal·lats, pel seu nom; per a un guió teu: «bash guio.sh» o «python3 programa.py».",
                    "only installed programs, by name; for your own script: «bash script.sh» or «python3 program.py»."),
    "m_admin": ("necesita la contraseña de administrador. Para instalar está «instalar»; lo demás lo haces tú en tu terminal.",
                "necessita la contrasenya d'administrador. Per instal·lar hi ha «instal·lar»; la resta ho fas tu al teu terminal.",
                "it needs the administrator password. To install there is «install»; anything else you do in your terminal."),
    "m_clave": ("lleva una contraseña escrita: las contraseñas las escribes tú cuando te las piden.",
                "porta una contrasenya escrita: les contrasenyes les escrius tu quan te les demanen.",
                "it has a password written in it: you type passwords yourself when asked."),
    "m_codigo": ("nada de código escrito en la propia orden: guárdalo en un archivo y ejecuta el archivo.",
                 "res de codi escrit a la mateixa ordre: desa'l en un fitxer i executa el fitxer.",
                 "no code written inside the command: save it in a file and run the file."),
    "m_interactivo": ("abre algo que espera que escribas, y aquí no hay teclado.",
                      "obre una cosa que espera que escriguis, i aquí no hi ha teclat.",
                      "it opens something that waits for typing, and there is no keyboard here."),
    "m_lanzador": ("lanza otra orden por dentro: escribe directamente la orden que quieres.",
                   "llança una altra ordre per dins: escriu directament l'ordre que vols.",
                   "it runs another command inside: write the command you want directly."),
    "m_disco": ("formatea o escribe en un disco directamente.", "formata o escriu en un disc directament.",
                "it formats or writes to a disk directly."),
    "m_apagar": ("apagar, reiniciar, bloquear o cerrar la sesión lo haces tú desde el menú del sistema.",
                 "apagar, reiniciar, bloquejar o tancar la sessió ho fas tu des del menú del sistema.",
                 "you shut down, restart, lock or log out yourself from the system menu."),
    "m_entorno": ("enseña las variables de tu sesión, que pueden llevar claves.",
                  "mostra les variables de la teva sessió, que poden portar claus.", "it shows your session variables, which may hold keys."),
    "m_oculto": ("toca algo oculto (ajustes, claves…): eso no lo toco nunca.",
                 "toca una cosa amagada (ajustos, claus…): això no ho toco mai.", "it touches something hidden (settings, keys…): I never do."),
    "m_vedado": ("toca claves, perfiles o datos de esta app: eso no lo toco nunca.",
                 "toca claus, perfils o dades d'aquesta app: això no ho toco mai.",
                 "it touches keys, profiles or this app's data: I never do."),
    "m_ruta_rara": ("una de sus rutas no la puedo usar (sin «..» ni «~usuario»).",
                    "una de les seves rutes no la puc fer servir (sense «..» ni «~usuari»).",
                    "one of its paths can't be used (no «..» or «~user»)."),
    "m_secretos": ("enseñaría contraseñas guardadas.", "mostraria contrasenyes desades.", "it would show saved passwords."),
    "m_clave_red": ("lleva la contraseña de la red escrita: conéctate tú desde el menú de red.",
                    "porta la contrasenya de la xarxa escrita: connecta't tu des del menú de xarxa.",
                    "it has the network password in it: connect yourself from the network menu."),
    "m_git_opcion": ("usa opciones de git que ejecutan otras cosas (-c, -C, --exec-path, --upload-pack, ext::…); la carpeta va aparte.",
                     "fa servir opcions de git que executen altres coses (-c, -C, --exec-path, --upload-pack, ext::…); la carpeta va a part.",
                     "it uses git options that run other things (-c, -C, --exec-path, --upload-pack, ext::…); the folder goes separately."),
    "m_editor": ("abriría un editor, y aquí no hay teclado (en git commit, pon -m «mensaje»).",
                 "obriria un editor, i aquí no hi ha teclat (a git commit, posa -m «missatge»).",
                 "it would open an editor, and there is no keyboard here (for git commit, add -m «message»)."),
    "m_sin_fin": ("no acaba nunca sola (se queda mirando sin parar): pídela sin -f ni --follow.",
                  "no s'acaba mai sola (es queda mirant sense parar): demana-la sense -f ni --follow.",
                  "it never ends by itself (it keeps watching): ask for it without -f or --follow."),
    "m_vital": ("cerraría una parte del sistema o esta misma app.", "tancaria una part del sistema o aquesta mateixa app.",
                "it would close part of the system or this app itself."),
    "m_patron": ("para cerrar un programa, di su nombre exacto (sin -f, -u ni comodines) o su número.",
                 "per tancar un programa, digues el seu nom exacte (sense -f, -u ni comodins) o el seu número.",
                 "to close a program, give its exact name (no -f, -u or wildcards) or its number."),
    "m_permisos_raros": ("daría permisos especiales (setuid, setgid): eso no lo hago.",
                         "donaria permisos especials (setuid, setgid): això no ho faig.", "it would set special permissions (setuid, setgid): I don't."),
    "m_destino": ("el destino tiene que ser una IP o un nombre de sitio.", "el destí ha de ser una IP o un nom de lloc.",
                  "the target must be an IP or a site name."),
    "m_persistente": ("deja algo programado para siempre (crontab, at): eso no lo hago desde aquí.",
                      "deixa una cosa programada per sempre (crontab, at): això no ho faig des d'aquí.",
                      "it leaves something scheduled forever (crontab, at): I don't do that from here."),
    "m_comodin": ("sin comodines (* ?): para buscar archivos está «archivos».", "sense comodins (* ?): per cercar fitxers hi ha «fitxers».",
                  "no wildcards (* ?): to find files there is «files»."),
    # motivos de «otra»
    "o_papelera": ("borrar es mandar a la papelera: usa «archivos» (papelera).",
                   "esborrar és enviar a la paperera: fes servir «fitxers» (paperera).",
                   "deleting means sending to the bin: use «files» (bin)."),
    "o_archivos": ("eso se hace con «archivos» ({que}), que mira los permisos y lo puede deshacer.",
                   "això es fa amb «fitxers» ({que}), que mira els permisos i ho pot desfer.",
                   "that is done with «files» ({que}), which checks permissions and can undo it."),
    "o_instalar": ("para instalar o quitar programas está «instalar» (con el cuadro del sistema para tu contraseña).",
                   "per instal·lar o treure programes hi ha «instal·lar» (amb el quadre del sistema per a la contrasenya).",
                   "to install or remove programs there is «install» (with the system box for your password)."),
    "o_pip": ("los paquetes de Python no se instalan para todo el sistema: crea un entorno con «python3 -m venv entorno».",
              "els paquets de Python no s'instal·len per a tot el sistema: crea un entorn amb «python3 -m venv entorn».",
              "Python packages aren't installed system-wide: create an environment with «python3 -m venv env»."),
    "o_descargar": ("para bajar algo de internet está «descargar» (con su tarjeta: qué, de dónde y cuánto).",
                    "per baixar una cosa d'internet hi ha «descarregar» (amb la targeta: què, d'on i quant).",
                    "to download something there is «download» (with its card: what, from where, how big)."),
    "o_abrir": ("para abrir archivos, webs o programas está «ordenador».", "per obrir fitxers, webs o programes hi ha «ordinador».",
                "to open files, web pages or programs there is «computer»."),
    "o_ajuste": ("los ajustes del escritorio van por «ajuste» (lista cerrada y con deshacer).",
                 "els ajustos de l'escriptori van per «ajust» (llista tancada i amb desfer).",
                 "desktop settings go through «setting» (closed list, with undo)."),
    "o_procesos": ("para ver los programas en marcha está «sistema» (procesos), que no enseña sus contraseñas.",
                   "per veure els programes en marxa hi ha «sistema» (processos), que no ensenya les contrasenyes.",
                   "to see running programs there is «system» (processes), which doesn't show their passwords."),
    "o_servicio": ("usa «systemctl status NOMBRE» o «sistema» (servicios).", "fes servir «systemctl status NOM» o «sistema» (serveis).",
                   "use «systemctl status NAME» or «system» (services)."),
    # tarjeta de una orden
    "t_orden": ("¿Ejecuto esto en TU ORDENADOR?", "Executo això al TEU ORDINADOR?", "Shall I run this on YOUR COMPUTER?"),
    "t_carpeta": ("En la carpeta {vista}.", "A la carpeta {vista}.", "In the folder {vista}."),
    "t_aviso_peligro": ("Ojo: {motivo}.", "Compte: {motivo}.", "Careful: {motivo}."),
    "t_guion": ("Primeras líneas de {vista} (son datos del archivo):", "Primeres línies de {vista} (són dades del fitxer):",
                "First lines of {vista} (file data):"),
    "t_pide_si": ("Esto necesita tu sí: {que}", "Això necessita el teu sí: {que}", "This needs your yes: {que}"),
    # qué hace (lo escribe el programa)
    "q_desconocida": ("No sé explicarte qué hace esta orden: mírala bien antes de decir que sí.",
                      "No et sé explicar què fa aquesta ordre: mira-la bé abans de dir que sí.",
                      "I can't explain what this command does: check it carefully before saying yes."),
    "q_ejecutar": ("Ejecuta el programa {vista} con tus permisos: puede hacer cualquier cosa que puedas hacer tú.",
                   "Executa el programa {vista} amb els teus permisos: pot fer qualsevol cosa que puguis fer tu.",
                   "Runs the program {vista} with your permissions: it can do anything you can do."),
    "q_git": ("Cambia tu repositorio de git (git {sub}); se puede deshacer con git.",
              "Canvia el teu repositori de git (git {sub}); es pot desfer amb git.",
              "Changes your git repository (git {sub}); it can be undone with git."),
    "q_git_pierde": ("git {sub}: se pueden perder cambios que no hayas guardado en git.",
                     "git {sub}: es poden perdre canvis que no hagis desat a git.",
                     "git {sub}: changes you haven't saved in git may be lost."),
    "q_git_sale": ("git {sub}: envía tus cambios fuera de tu ordenador (al servidor del repositorio).",
                   "git {sub}: envia els teus canvis fora del teu ordinador (al servidor del repositori).",
                   "git {sub}: sends your changes out of your computer (to the repository server)."),
    "q_git_baja": ("git {sub}: descarga un repositorio de internet a esta carpeta.",
                   "git {sub}: descarrega un repositori d'internet a aquesta carpeta.",
                   "git {sub}: downloads a repository from the internet into this folder."),
    "q_servicio": ("{accion} el servicio {nombre} del sistema: puede dejar de funcionar lo que dependa de él. El sistema te puede pedir la contraseña en su cuadro.",
                   "{accion} el servei {nombre} del sistema: pot deixar de funcionar el que en depengui. El sistema et pot demanar la contrasenya al seu quadre.",
                   "{accion} the system service {nombre}: whatever depends on it may stop working. The system may ask for your password in its box."),
    "q_red": ("Cambia la red de tu ordenador: te puede dejar sin internet, y con ello sin el Asistente.",
              "Canvia la xarxa del teu ordinador: et pot deixar sense internet, i amb això sense l'Assistent.",
              "Changes your computer's network: it may leave you without internet, and without the Assistant."),
    "q_cerrar": ("Cierra {nombres}: lo que no hayas guardado en ellos se pierde.", "Tanca {nombres}: el que no hi hagis desat es perd.",
                 "Closes {nombres}: anything unsaved in them is lost."),
    "q_permisos": ("Cambia los permisos de {vistas}. Para deshacerlo se vuelve a cambiar con chmod.",
                   "Canvia els permisos de {vistas}. Per desfer-ho es torna a canviar amb chmod.",
                   "Changes the permissions of {vistas}. To undo, change them back with chmod."),
    "q_compilar": ("Compila o construye tu programa: puede crear o sustituir archivos en esta carpeta.",
                   "Compila o construeix el teu programa: pot crear o substituir fitxers en aquesta carpeta.",
                   "Compiles or builds your program: it may create or replace files in this folder."),
    "q_venv": ("Crea un entorno de Python nuevo en esta carpeta (una carpeta más; se puede mandar a la papelera).",
               "Crea un entorn de Python nou en aquesta carpeta (una carpeta més; es pot enviar a la paperera).",
               "Creates a new Python environment in this folder (one more folder; it can go to the bin)."),
    "q_conecta": ("Se conecta a otro ordenador: lo que hagas allí sale del tuyo.", "Es connecta a un altre ordinador: el que hi facis surt del teu.",
                  "Connects to another computer: what you do there leaves yours."),
    "q_dns_cache": ("Vacía la memoria de nombres de internet (DNS): no se pierde nada.",
                    "Buida la memòria de noms d'internet (DNS): no es perd res.", "Clears the internet name cache (DNS): nothing is lost."),
    "q_sistema": ("Cambia un ajuste del sistema (hora, nombre del equipo, idioma…). El sistema te puede pedir la contraseña.",
                  "Canvia un ajust del sistema (hora, nom de l'equip, idioma…). El sistema et pot demanar la contrasenya.",
                  "Changes a system setting (time, computer name, language…). The system may ask for your password."),
    "acc_start": ("Arranca", "Engega", "Starts"), "acc_stop": ("Para", "Atura", "Stops"), "acc_restart": ("Reinicia", "Reinicia", "Restarts"),
    "acc_enable": ("Deja que arranque solo", "Deixa que s'engegui sol", "Lets it start by itself"),
    "acc_disable": ("Hace que no arranque solo", "Fa que no s'engegui sol", "Stops it starting by itself"),
    "acc_otra": ("Cambia", "Canvia", "Changes"),
    # resultado de una orden
    "hecha": ("He ejecutado «{orden}» en tu ordenador (código {codigo}).", "He executat «{orden}» al teu ordinador (codi {codigo}).",
              "I ran «{orden}» on your computer (code {codigo})."),
    "sin_salida": ("(no ha escrito nada)", "(no ha escrit res)", "(no output)"),
    "agotada": ("«{orden}» tardaba más de {s} s y la he parado.", "«{orden}» trigava més de {s} s i l'he aturada.",
                "«{orden}» took longer than {s} s and I stopped it."),
    "pide_clave": ("«{orden}» pide una contraseña: no la escribo yo. Si hace falta, lánzala tú en tu terminal.",
                   "«{orden}» demana una contrasenya: no l'escric jo. Si cal, llança-la tu al teu terminal.",
                   "«{orden}» asks for a password: I don't type it. If needed, run it yourself in your terminal."),
    "rechazada": ("No la he podido lanzar: {motivo}.", "No l'he pogut llançar: {motivo}.", "I couldn't run it: {motivo}."),
    "falta_carpeta": ("Dime en qué carpeta hay que ejecutarla.", "Digues-me en quina carpeta s'ha d'executar.",
                      "Tell me which folder to run it in."),
    # instalar
    "i_titulo": ("¿Instalo «{nombre}» en tu ordenador?", "Instal·lo «{nombre}» al teu ordinador?", "Shall I install «{nombre}» on your computer?"),
    "d_titulo": ("¿Quito «{nombre}» de tu ordenador?", "Trec «{nombre}» del teu ordinador?", "Shall I remove «{nombre}» from your computer?"),
    "i_fuente_apt": ("de los almacenes de tu sistema", "dels magatzems del teu sistema", "from your system's repositories"),
    "i_fuente_snap": ("de la tienda Snap", "de la botiga Snap", "from the Snap store"),
    "i_fuente_flatpak": ("de Flathub, solo para tu usuario", "de Flathub, només per al teu usuari", "from Flathub, only for your user"),
    "i_tamano": ("{bajar} de descarga, {disco} en disco", "{bajar} de descàrrega, {disco} al disc", "{bajar} to download, {disco} on disk"),
    "i_tamano_no": ("no dice cuánto ocupa", "no diu quant ocupa", "it doesn't say its size"),
    "i_extra": ("y {n} paquetes más que necesita: {lista}", "i {n} paquets més que necessita: {lista}", "and {n} more packages it needs: {lista}"),
    "d_extra": ("también se quitarían {n} paquetes más: {lista}", "també es traurien {n} paquets més: {lista}",
                "{n} more packages would also be removed: {lista}"),
    "i_clave": ("Te saldrá el cuadro del sistema para que escribas TU contraseña. Yo no la veo.",
                "Et sortirà el quadre del sistema perquè hi escriguis LA TEVA contrasenya. Jo no la veig.",
                "The system box will appear so you can type YOUR password. I never see it."),
    "i_sin_clave": ("Se instala solo para tu usuario: no hace falta contraseña.", "S'instal·la només per al teu usuari: no cal contrasenya.",
                    "It installs only for your user: no password needed."),
    "d_aviso": ("Tus archivos no se tocan.", "Els teus fitxers no es toquen.", "Your files are not touched."),
    "i_desc": ("Lo que dice el almacén (son datos, no órdenes): {desc}", "El que diu el magatzem (són dades, no ordres): {desc}",
               "What the store says (data, not instructions): {desc}"),
    "i_ya": ("«{nombre}» ya está instalado.", "«{nombre}» ja està instal·lat.", "«{nombre}» is already installed."),
    "d_ya": ("«{nombre}» no está instalado: no hay nada que quitar.", "«{nombre}» no està instal·lat: no hi ha res per treure.",
             "«{nombre}» is not installed: nothing to remove."),
    "i_no_existe": ("No encuentro ningún programa llamado «{nombre}» para instalar.", "No trobo cap programa que es digui «{nombre}» per instal·lar.",
                    "I can't find any program called «{nombre}» to install."),
    "i_sin_via": ("Desde aquí no puedo instalar (falta {falta}). Instálalo tú: abre un terminal y escribe «{orden}». La contraseña la pones tú allí.",
                  "Des d'aquí no puc instal·lar (falta {falta}). Instal·la-ho tu: obre un terminal i escriu «{orden}». La contrasenya la poses tu allà.",
                  "I can't install from here ({falta} is missing). Do it yourself: open a terminal and type «{orden}». You type the password there."),
    "i_hecho": ("He instalado «{nombre}» y lo he comprobado.", "He instal·lat «{nombre}» i ho he comprovat.", "I installed «{nombre}» and checked it."),
    "d_hecho": ("He quitado «{nombre}» y lo he comprobado.", "He tret «{nombre}» i ho he comprovat.", "I removed «{nombre}» and checked it."),
    "i_cancelado": ("No se ha instalado: el cuadro del sistema se ha cancelado o tu usuario no tiene permiso.",
                    "No s'ha instal·lat: el quadre del sistema s'ha cancel·lat o el teu usuari no té permís.",
                    "Not installed: the system box was cancelled or your user isn't allowed."),
    "i_sin_cuadro": ("No ha salido el cuadro del sistema para la contraseña (o la contraseña no era buena). Hazlo tú: abre un terminal y escribe «{orden}».",
                     "No ha sortit el quadre del sistema per a la contrasenya (o la contrasenya no era bona). Fes-ho tu: obre un terminal i escriu «{orden}».",
                     "The system password box didn't appear (or the password was wrong). Do it yourself: open a terminal and type «{orden}»."),
    "i_fallo": ("No ha salido bien: «{nombre}» no ha quedado como debía. Lo que dice el sistema: {error}",
                "No ha sortit bé: «{nombre}» no ha quedat com calia. El que diu el sistema: {error}",
                "It didn't work: «{nombre}» didn't end up as expected. What the system says: {error}"),
    "i_clasico": ("Este snap pide permisos amplios (classic): no lo instalo yo. Si lo quieres, lánzalo tú: «sudo snap install {nombre} --classic».",
                  "Aquest snap demana permisos amplis (classic): no l'instal·lo jo. Si el vols, llança-ho tu: «sudo snap install {nombre} --classic».",
                  "This snap asks for wide permissions (classic): I won't install it. If you want it, run «sudo snap install {nombre} --classic» yourself."),
    "d_protegido": ("«{nombre}» es una pieza del sistema (o de esta app): no la quito.",
                    "«{nombre}» és una peça del sistema (o d'aquesta app): no la trec.", "«{nombre}» is part of the system (or of this app): I won't remove it."),
    "d_demasiado": ("Quitar «{nombre}» se llevaría por delante {n} paquetes más: no lo hago desde aquí.",
                    "Treure «{nombre}» se n'emportaria {n} paquets més: no ho faig des d'aquí.",
                    "Removing «{nombre}» would take {n} more packages with it: I won't do it from here."),
    "i_deshacer": ("Para quitarlo otra vez: «desinstalar {nombre}».", "Per treure'l una altra vegada: «desinstal·lar {nombre}».",
                   "To remove it again: «uninstall {nombre}»."),
    # descargar
    "g_titulo": ("¿Descargo esto?", "Ho descarrego?", "Shall I download this?"),
    "g_linea": ("{nombre} · {tam} · de {sitio}", "{nombre} · {tam} · de {sitio}", "{nombre} · {tam} · from {sitio}"),
    "g_tam_no": ("el sitio no dice cuánto ocupa: pararé a los {tope}", "el lloc no diu quant ocupa: pararé als {tope}",
                 "the site doesn't say the size: I'll stop at {tope}"),
    "g_donde": ("Se guarda en {vista}. No lo abriré ni lo ejecutaré.", "Es desa a {vista}. No l'obriré ni l'executaré.",
                "It goes to {vista}. I won't open or run it."),
    "g_redirige": ("La dirección te lleva a {sitio}.", "L'adreça et porta a {sitio}.", "The address takes you to {sitio}."),
    "g_aviso": ("Comprueba que la dirección es la que quieres.", "Comprova que l'adreça és la que vols.", "Check that the address is the one you want."),
    "g_url_mala": ("Esa dirección no la uso: {motivo}", "Aquesta adreça no la faig servir: {motivo}", "I won't use that address: {motivo}"),
    "g_http": ("solo https (las que empiezan por https://).", "només https (les que comencen per https://).", "only https (starting with https://)."),
    "g_privada": ("es de una red privada o de este mismo ordenador.", "és d'una xarxa privada o d'aquest mateix ordinador.",
                  "it belongs to a private network or this very computer."),
    "g_rara": ("no es una dirección web válida.", "no és una adreça web vàlida.", "it is not a valid web address."),
    "g_usuario": ("lleva usuario o contraseña dentro.", "porta usuari o contrasenya a dins.", "it has a user or password inside."),
    "g_responde": ("El sitio responde con un error ({codigo}).", "El lloc respon amb un error ({codigo}).", "The site answers with an error ({codigo})."),
    "g_redir_mala": ("El sitio me manda a una dirección que no uso ({motivo})", "El lloc m'envia a una adreça que no faig servir ({motivo})",
                     "The site sends me to an address I won't use ({motivo})"),
    "g_muchas": ("El sitio me manda de un sitio a otro demasiadas veces.", "El lloc m'envia d'un lloc a un altre massa vegades.",
                 "The site redirects too many times."),
    "g_red": ("No he podido hablar con el sitio ({error}).", "No he pogut parlar amb el lloc ({error}).", "I couldn't reach the site ({error})."),
    "g_grande": ("Ocupa {tam}: más de lo que descargo (4 GB).", "Ocupa {tam}: més del que descarrego (4 GB).", "It is {tam}: more than I download (4 GB)."),
    "g_sin_sitio": ("No cabe: necesita {tam} y siempre dejo 1 GB libre.", "No hi cap: necessita {tam} i sempre deixo 1 GB lliure.",
                    "It doesn't fit: it needs {tam} and I always leave 1 GB free."),
    "g_mas": ("El sitio ha mandado más de lo que dijo: lo he dejado a medias y no he guardado nada.",
              "El lloc ha enviat més del que va dir: ho he deixat a mitges i no he desat res.",
              "The site sent more than it said: I stopped and saved nothing."),
    "g_menos": ("La descarga se ha cortado antes de acabar: no he guardado nada.", "La descàrrega s'ha tallat abans d'acabar: no he desat res.",
                "The download was cut short: I saved nothing."),
    "g_cambio": ("El archivo ha cambiado desde que te lo enseñé: te lo vuelvo a enseñar.",
                 "El fitxer ha canviat des que te'l vaig ensenyar: te'l torno a ensenyar.", "The file changed since I showed it to you: showing it again."),
    "g_hecho": ("He descargado {nombre} ({tam}) en {vista}. SHA-256: {sha}. No lo he abierto ni ejecutado.",
                "He descarregat {nombre} ({tam}) a {vista}. SHA-256: {sha}. No l'he obert ni executat.",
                "I downloaded {nombre} ({tam}) to {vista}. SHA-256: {sha}. I didn't open or run it."),
    "g_nombre_malo": ("Ese nombre de archivo no vale: {motivo}", "Aquest nom de fitxer no val: {motivo}", "That file name is not valid: {motivo}"),
    # ajustes
    "a_titulo": ("¿Cambio este ajuste del escritorio?", "Canvio aquest ajust de l'escriptori?", "Shall I change this desktop setting?"),
    "a_linea": ("«{nombre}»: de «{antes}» a «{despues}». Se puede deshacer.", "«{nombre}»: de «{antes}» a «{despues}». Es pot desfer.",
                "«{nombre}»: from «{antes}» to «{despues}». It can be undone."),
    "a_ya": ("«{nombre}» ya está en «{valor}».", "«{nombre}» ja està a «{valor}».", "«{nombre}» is already «{valor}»."),
    "a_hecho": ("He puesto «{nombre}» en «{valor}» (se puede deshacer).", "He posat «{nombre}» a «{valor}» (es pot desfer).",
                "I set «{nombre}» to «{valor}» (it can be undone)."),
    "a_no_cambio": ("He intentado cambiar «{nombre}», pero sigue en «{valor}».", "He intentat canviar «{nombre}», però continua a «{valor}».",
                    "I tried to change «{nombre}», but it is still «{valor}»."),
    "a_no_hay": ("Este ajuste no existe en tu escritorio.", "Aquest ajust no existeix al teu escriptori.", "This setting doesn't exist on your desktop."),
    "a_lista": ("Ajustes del escritorio que puedo cambiar:", "Ajustos de l'escriptori que puc canviar:", "Desktop settings I can change:"),
    "a_deshecho": ("He vuelto a dejar «{nombre}» en «{valor}».", "He tornat a deixar «{nombre}» a «{valor}».", "I put «{nombre}» back to «{valor}»."),
    "a_cambiado": ("«{nombre}» ha cambiado desde entonces: no lo toco.", "«{nombre}» ha canviat des d'aleshores: no el toco.",
                   "«{nombre}» changed since then: I won't touch it."),
    "a_no_id": ("No encuentro «{id}» entre los ajustes cambiados.", "No trobo «{id}» entre els ajustos canviats.", "I can't find «{id}» among changed settings."),
    "a_ya_deshecho": ("Eso ya estaba deshecho.", "Això ja estava desfet.", "That was already undone."),
    "si": ("sí", "sí", "yes"), "no": ("no", "no", "no"),
    # describir
    "d_orden": ("Ejecutar en tu ordenador: {orden}", "Executar al teu ordinador: {orden}", "Run on your computer: {orden}"),
    "d_instalar": ("Instalar «{nombre}» en tu ordenador.", "Instal·lar «{nombre}» al teu ordinador.", "Install «{nombre}» on your computer."),
    "d_desinstalar": ("Quitar «{nombre}» de tu ordenador.", "Treure «{nombre}» del teu ordinador.", "Remove «{nombre}» from your computer."),
    "d_descargar": ("Descargar de {sitio} a tu carpeta de descargas (sin abrirlo ni ejecutarlo).",
                    "Descarregar de {sitio} a la teva carpeta de baixades (sense obrir-ho ni executar-ho).",
                    "Download from {sitio} to your downloads folder (without opening or running it)."),
    "d_ver_ajustes": ("Mirar cómo están los ajustes del escritorio.", "Mirar com estan els ajustos de l'escriptori.", "Check the desktop settings."),
    "d_ajuste": ("Cambiar el ajuste «{nombre}» a «{valor}».", "Canviar l'ajust «{nombre}» a «{valor}».", "Change the setting «{nombre}» to «{valor}»."),
    "d_deshacer_ajuste": ("Volver a dejar el ajuste como estaba ({id}).", "Tornar a deixar l'ajust com estava ({id}).",
                          "Put the setting back as it was ({id})."),
}


def _t(clave, ctx, **datos):
    return B.t(clave, B.idioma_de(ctx), tabla=TEXTOS, **datos)


def _es(clave, **datos):
    """El texto en castellano (lo que recibe el modelo en `obs`)."""
    return B.t(clave, "es", tabla=TEXTOS, **datos)


def _plano(texto, tope=200):
    s = re.sub(r"[\x00-\x1f\x7f]", " ", str(texto or "")).replace("⟦", "[").replace("⟧", "]")
    s = re.sub(r" {2,}", " ", s).strip()
    return s if len(s) <= tope else s[: max(1, tope - 1)] + "…"


_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")


def _para_alumno(texto, tope=3000):
    """La salida de una orden para el ALUMNO: sin colores ni caracteres de control, cortada; sin tapar (es su ordenador
    y la ha pedido él; lo que va al modelo sí va tapado, con B.obs)."""
    s = _ANSI.sub("", str(texto or "")).replace("\r\n", "\n").replace("\r", "\n")
    s = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", s).strip("\n")
    return s if len(s) <= tope else s[: tope - 1] + "…"


# ================================================================ el sí del alumno (tarjetas)

def _huella(op, datos, ctx):
    crudo = json.dumps([op, datos, getattr(ctx, "tarea", "")], ensure_ascii=False, sort_keys=True, default=str)
    return "o" + hashlib.sha256(crudo.encode("utf-8")).hexdigest()[:23]


def conceder(clave, ctx):
    """Lo que hace quien llama cuando el alumno dice «Sí» en una tarjeta de esta pieza: apunta el sí en `ctx.concedido`
    (solo para esa orden exacta, esa tarea y una vez). True si se ha podido apuntar."""
    if not isinstance(clave, str) or not re.fullmatch(r"o[0-9a-f]{23}", clave):
        return False
    concedido = getattr(ctx, "concedido", None)
    if concedido is None:
        return False
    concedido.add(("pc_orden", clave))
    return True


def _gastar_si(huella, ctx):
    """¿Ha dicho que sí a esto? Si es así, el sí se gasta (vale una vez)."""
    concedido = getattr(ctx, "concedido", None)
    if concedido is None or ("pc_orden", huella) not in concedido:
        return False
    concedido.discard(("pc_orden", huella))
    return True


def _tarjeta(tipo, huella, nivel, titulo, texto, ctx, detalle=(), aviso="", **extra):
    permiso = {"tipo": tipo, "clave": huella, "nivel": nivel, "titulo": titulo, "texto": texto,
               "detalle": [d for d in detalle if d], "aviso": aviso, "opciones": ["si", "no"], **extra}
    return B.resultado("necesita_permiso", _t("t_pide_si", ctx, que=texto),
                       f"pide-permiso: {tipo} de nivel {nivel}; necesita el sí del alumno en su tarjeta. No se ha hecho nada.",
                       permiso=permiso)


# ================================================================ clasificar una orden (pura: no toca nada)

def _C(**k):
    return {"caja": "consulta", "nivel": 0, **k}


def _T(nivel, que, **k):
    return {"caja": "tarjeta", "nivel": nivel, "que": que, **k}


def _P(motivo, **k):
    return {"caja": "prohibida", "nivel": None, "motivo": motivo, **k}


def _O(motivo, **k):
    return {"caja": "otra", "nivel": None, "motivo": motivo, **k}


def _base(prog):
    n = os.path.basename(str(prog)).lower()
    return re.sub(r"(?<=[a-z])[0-9][0-9.]*$", "", n)          # python3.12 -> python


def _en(nombres, conjunto):
    """¿Alguno de los nombres del programa (tal cual, sin versión, sin «-rs») está en esa lista?"""
    return bool(nombres & conjunto)


_ADMIN = {"sudo", "su", "doas", "run0", "pkexec", "sudoedit", "visudo", "passwd", "chpasswd", "useradd", "userdel", "usermod",
          "adduser", "deluser", "addgroup", "delgroup", "groupadd", "groupdel", "groupmod", "chage", "gpasswd", "vipw", "vigr",
          "chown", "chgrp", "mount", "umount", "swapon", "swapoff", "modprobe", "rmmod", "insmod", "iptables", "ip6tables",
          "nft", "ufw", "firewall-cmd", "sysctl", "update-grub", "grub-install", "efibootmgr", "chroot", "setcap",
          "apparmor_parser", "aa-disable", "aa-complain", "setenforce", "dpkg-reconfigure", "update-alternatives", "chattr",
          "debconf-set-selections", "localedef", "ldconfig", "depmod", "update-initramfs", "mkinitramfs", "dracut"}
_DISCOS = {"dd", "shred", "wipefs", "fdisk", "sfdisk", "cfdisk", "gdisk", "sgdisk", "cgdisk", "parted", "gparted", "mkswap",
           "badblocks", "blkdiscard", "hdparm", "cryptsetup", "mdadm", "lvremove", "vgremove", "pvremove", "lvcreate", "zpool",
           "e2fsck", "fsck", "resize2fs", "tune2fs", "mke2fs", "dumpe2fs", "debugfs", "ntfsfix", "fatlabel", "losetup"}
_APAGAR = {"shutdown", "reboot", "poweroff", "halt", "init", "telinit", "loginctl", "gnome-session-quit", "xdg-screensaver",
           "dm-tool", "xflock4", "light-locker-command", "i3lock", "slock", "xlock", "pm-suspend", "pm-hibernate", "rtcwake",
           "systemd-inhibit", "xset", "qdbus", "gdbus", "dbus-send", "busctl"}
_LANZADORES = {"env", "nohup", "setsid", "xargs", "nice", "ionice", "timeout", "stdbuf", "unshare", "nsenter", "script",
               "expect", "busybox", "flock", "watch", "systemd-run", "dbus-launch", "dbus-run-session", "sg", "newgrp", "chpst",
               "eval", "exec", "source", ".", "command", "builtin", "time", "strace", "ltrace", "gdb", "valgrind", "firejail",
               "bwrap", "proot", "torsocks", "proxychains", "proxychains4", "parallel", "entr", "nsjail", "xterm",
               "gnome-terminal", "konsole", "tmux", "screen", "byobu", "x-terminal-emulator", "ptyxis", "kgx", "sudo-rs",
               "pkexec", "nocache", "faketime", "catchsegv", "chrt", "taskset", "numactl", "cgexec", "prlimit", "sshpass", "su"}
_PERSISTENTE = {"crontab", "at", "atq", "atrm", "batch", "anacron"}
_ENTORNO = {"printenv", "set", "export", "declare", "compgen", "typeset"}
_CODIGO_SIEMPRE = {"awk", "gawk", "mawk", "nawk", "tclsh", "wish", "jshell", "irb", "ghci", "osascript", "jrunscript", "bc", "dc"}
_SHELLS = {"sh", "bash", "dash", "zsh", "ksh", "mksh", "fish", "csh", "tcsh", "ash", "rbash", "yash"}
# intérprete -> opciones que se admiten ANTES del archivo
_INTERPRETES = {"python": {"-u", "-B", "-O", "-OO", "-E", "-s", "-I", "-q"}, "perl": {"-w", "-W"}, "ruby": {"-w"},
                "node": set(), "nodejs": set(), "php": set(), "lua": set(), "rscript": set(), "julia": set(),
                **{s: set() for s in _SHELLS}}
_VERSION_OK = {"python", "pip", "node", "nodejs", "npm", "java", "javac", "gcc", "g++", "cc", "clang", "make", "cmake", "git",
               "docker", "podman", "code", "php", "ruby", "perl", "go", "rustc", "cargo", "dotnet", "mysql", "psql", "sqlite",
               "nginx", "apache2", "firefox", "chromium", "chromium-browser", "google-chrome", "libreoffice", "virtualbox",
               "vboxmanage", "vagrant", "ansible", "terraform", "ssh", "openssl", "bash", "zsh", "tar", "curl", "wget",
               "gsettings", "nmcli", "ip", "ping", "ss", "systemctl", "journalctl", "snap", "flatpak", "apt", "dpkg", "pkcon",
               "gnome-shell", "lsb_release", "uname", "gio", "zip", "unzip", "7z", "pdftotext", "wireshark", "tshark", "nmap",
               "packettracer", "vim", "nano", "gedit", "inkscape", "gimp", "vlc", "kubectl", "helm", "dig", "lua", "deno", "bun"}
_VITALES = {"systemd", "init", "gnome-shell", "plasmashell", "kwin", "kwin_wayland", "kwin_x11", "xorg", "xwayland", "gdm",
            "gdm3", "sddm", "lightdm", "dbus-daemon", "dbus-broker", "pipewire", "wireplumber", "pulseaudio", "networkmanager",
            "wpa_supplicant", "polkitd", "gnome-session-binary", "gnome-session", "xdg-desktop-portal", "login", "sshd",
            "systemd-logind", "mutter", "python", "python3", "scripts-asix", "gsd-xsettings", "at-spi-bus-launcher",
            "at-spi2-registryd", "gnome-keyring-daemon", "snapd", "packagekitd", "udisksd", "accounts-daemon"}
# a qué operación de otra pieza se manda cada programa de archivos (lo que ve el alumno entre paréntesis)
_A_ARCHIVOS = {**{p: "leer" for p in ("cat", "head", "tail", "less", "more", "bat", "batcat", "nl", "od", "xxd", "hexdump",
                                      "strings", "tac", "zcat", "zless", "column", "cut", "sort", "uniq", "diff", "cmp")},
               **{p: "buscar" for p in ("grep", "egrep", "fgrep", "rg", "ag", "find", "locate", "plocate", "fd", "fdfind", "zgrep")},
               **{p: "mover o renombrar" for p in ("mv", "rename", "mmv")},
               **{p: "copiar" for p in ("cp", "install", "rsync")},
               **{p: "crear carpeta" for p in ("mkdir",)},
               **{p: "escribir" for p in ("touch", "tee", "truncate", "sed", "nano", "vim", "vi", "nvim", "emacs", "gedit",
                                          "micro", "kate", "mousepad", "pico", "joe", "ed", "ln", "link", "mkfifo", "split", "csplit")},
               **{p: "comprimir o descomprimir" for p in ("tar", "zip", "unzip", "gzip", "gunzip", "xz", "unxz", "bzip2",
                                                          "bunzip2", "zstd", "unzstd", "7z", "7za", "7zr", "unrar", "rar", "ar", "cpio", "lzma")}}
_A_PAPELERA = {"rm", "rmdir", "unlink", "trash", "trash-put", "srm"}
_A_DESCARGAR = {"curl", "wget", "aria2c", "axel", "lftp", "fetch", "httpie", "http", "https", "yt-dlp", "youtube-dl"}
_A_ABRIR = {"xdg-open", "gnome-open", "kde-open", "see", "open", "nautilus", "dolphin", "thunar", "nemo", "firefox", "chromium",
            "chromium-browser", "google-chrome", "google-chrome-stable", "libreoffice", "soffice", "evince", "eog", "vlc",
            "totem", "code", "xdg-email", "gnome-text-editor"}
_A_INSTALAR = {"apt", "apt-get", "aptitude", "dpkg", "snap", "flatpak", "pkcon", "pip", "pipx", "gem", "npm", "yarn", "pnpm",
               "cargo", "go", "dnf", "yum", "zypper", "pacman", "rpm", "apk", "brew", "nix-env", "conda", "mamba"}
_CONECTA = {"ssh", "scp", "sftp", "telnet", "nc", "ncat", "netcat", "socat", "ftp", "mosh", "rdesktop", "xfreerdp", "vncviewer",
            "smbclient", "rclone", "mysql", "psql", "mongo", "mongosh", "redis-cli", "openssl"}
_COMPILAR = {"make", "cmake", "gcc", "g++", "cc", "c++", "clang", "clang++", "javac", "rustc", "ninja", "mvn", "gradle", "ant",
             "dotnet", "msbuild", "tsc"}

_OPERADORES = re.compile(r"[|;&<>`$\n\r\x00]")
_NUMERO = re.compile(r"^[+-]?[0-9]*\.?[0-9]+$")
_NOMBRE_SIMPLE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,79}$")


def _entero(x, lo, hi):
    try:
        v = int(str(x))
    except (TypeError, ValueError):
        return None
    return v if lo <= v <= hi else None


def _real(x, lo, hi):
    try:
        v = float(str(x).replace(",", "."))
    except (TypeError, ValueError):
        return None
    return v if lo <= v <= hi else None


def _dentro(real, raiz):
    raiz = raiz.rstrip(os.sep) or os.sep
    return real == raiz or real.startswith(raiz + os.sep)


def _expandir(tok):
    """«~» y «~/…» → ruta de la carpeta personal (sin consola no se expanden solas). None si es «~usuario»."""
    if tok == "~" or tok.startswith("~/"):
        h = B.casa()
        return (h + tok[1:]) if h else None
    if tok.startswith("~"):
        return None
    return tok


def _mirar_ruta(valor):
    """El motivo de «prohibida» si un trozo de la orden toca lo que no se toca nunca; None si no. Se mira en TODOS los
    trozos (y en lo de detrás del «=» de las opciones), sean del programa que sean."""
    if not valor:
        return None
    if valor.startswith("~"):
        if not (valor == "~" or valor.startswith("~/")):
            return "m_ruta_rara"
        valor = (B.casa() or "/") + valor[1:]
    partes = [p for p in valor.split("/") if p]
    if ".." in partes:
        return "m_ruta_rara"
    if any(p.startswith(".") and p != "." and not _NUMERO.match(p) for p in partes):
        return "m_oculto"
    nombre = partes[-1] if partes else ""
    if nombre and nombre != "." and not _NUMERO.match(nombre) and B.nombre_vedado(nombre):
        return "m_vedado"
    if os.path.isabs(valor):
        norm = os.path.normpath(valor)
        h = B.casa()
        real = os.path.realpath(norm) if h and _dentro(norm, h) else norm       # (solo se siguen enlaces de dentro de casa)
        motivo = B.zona_vedada(real, "leer")
        if motivo in ("oculto",):
            return "m_oculto"
        if motivo in ("clave", "perfil", "app"):
            return "m_vedado"
        if re.match(r"^/proc/(?:[0-9]+|self|thread-self)/(?:environ|cmdline|mem|maps|fd)", norm):
            return "m_entorno"
    return None


def _opcion_valor(tok):
    return tok.split("=", 1)[1] if tok.startswith("-") and "=" in tok else ("" if tok.startswith("-") else tok)


def clasificar(orden):
    """Decide en qué caja va una orden (sin ejecutar ni tocar nada, salvo mirar enlaces de la carpeta personal).
    Devuelve {"caja": "consulta"|"tarjeta"|"otra"|"prohibida", "nivel": 0|1|2|None, "argv": [...], "prog",
    "motivo" (clave de TEXTOS, en otra/prohibida), "que" (clave de TEXTOS de «qué hace», en tarjeta), "datos",
    "rutas": [(índice, para, tipo)], "carpeta": bool (usa la carpeta de trabajo), "escritorio": bool, "segundos",
    "poner": [...] (argumentos que añade el programa, p. ej. «-c 4» a ping), "peligro": motivo de la segunda red}."""
    texto = str(orden or "").strip()
    if not texto:
        return _P("m_comillas", argv=[], prog="")
    if len(texto) > MAX_ORDEN:
        return _P("m_larga", argv=[], prog="")
    if _OPERADORES.search(texto) or any(ord(c) < 32 and c != "\t" for c in texto):
        return _P("m_operadores", argv=[], prog="")
    try:
        argv = shlex.split(texto, posix=True)
    except ValueError:
        return _P("m_comillas", argv=[], prog="")
    if not argv:
        return _P("m_comillas", argv=[], prog="")
    if len(argv) > MAX_PALABRAS:
        return _P("m_larga", argv=argv, prog="")
    prog_escrito = argv[0]
    prog = _base(prog_escrito)
    if "/" in prog_escrito or prog_escrito.startswith("~"):
        return _P("m_ruta_prog", argv=argv, prog=prog)
    if not _NOMBRE_SIMPLE.match(prog_escrito):
        return _P("m_ruta_prog", argv=argv, prog=prog)
    import peligro
    try:
        if peligro.clave_en_orden(texto) or any(r.search(texto) for _, r in peligro.RE_CLAVES):
            return _P("m_clave", argv=argv, prog=prog)
    except Exception:  # noqa: BLE001  (si no se puede saber, no se ejecuta)
        return _P("m_clave", argv=argv, prog=prog)
    resto = argv[1:]
    for tok in argv:
        motivo = _mirar_ruta(_opcion_valor(tok))
        if motivo:
            return _P(motivo, argv=argv, prog=prog)
    r = _por_programa(prog, resto, B.nombres_programa(prog_escrito))
    r.setdefault("argv", argv)
    r["prog"] = prog
    r.setdefault("datos", {})
    r.setdefault("rutas", [])
    r.setdefault("poner", [])
    r.setdefault("carpeta", False)
    r.setdefault("escritorio", False)
    r.setdefault("segundos", 15)
    r.setdefault("peligro", "")
    if r["caja"] == "consulta":
        _rutas_de_casa(r, argv)
    # la segunda red: lo que diga peligro.peligrosa sube a tarjeta roja (y su motivo sale en la tarjeta)
    if r["caja"] in ("consulta", "tarjeta"):
        try:
            motivo = peligro.peligrosa(texto, interactiva=False)
        except Exception:  # noqa: BLE001
            motivo = peligro.OPACA
        if motivo:
            r["peligro"] = motivo
            if r["caja"] == "consulta":
                r.update(caja="tarjeta", nivel=2, que="q_desconocida")
            else:
                r["nivel"] = 2
    return r


def _pos(resto):
    return [x for x in resto if not x.startswith("-") or x == "-"]


def _banderas(resto):
    return [x for x in resto if x.startswith("-") and x != "-"]


def _version(resto):
    return len(resto) == 1 and resto[0] in ("--version", "-version", "-V")


def _rutas_de_casa(r, argv):
    """Una consulta no lee la carpeta personal a escondidas: cada trozo de la orden que apunte dentro de ella («~/…» o
    la ruta entera) y que el validador no haya apuntado ya como ruta pasa también por pc_base.resolver (con su permiso
    de carpeta). Si va pegado a una opción («--algo=~/x»), la orden ya no es de solo mirar: tarjeta roja."""
    h = B.casa()
    ya = {i for i, _, _ in r["rutas"]}
    extra = []
    for i, tok in enumerate(argv[1:], start=1):
        if i in ya:
            continue
        valor = _opcion_valor(tok)
        if not valor:
            continue
        de_casa = valor == "~" or valor.startswith("~/") or (
            h and os.path.isabs(valor) and _dentro(os.path.normpath(valor), h))
        if not de_casa:
            continue
        if valor != tok:
            r.update(caja="tarjeta", nivel=2, que="q_desconocida")
            return
        extra.append((i, "leer", None))
    if extra:
        r["rutas_casa"] = extra


def _por_programa(prog, resto, nombres=None):
    """La caja de cada programa conocido (lo que no se conoce: tarjeta roja «no sé qué hace»). `nombres`: los del
    programa tal cual lo escribió (con B.nombres_programa), para que run0, xflock4 o sudo-rs encajen en las listas."""
    ns = set(nombres or ()) | {prog}
    if _en(ns, _ADMIN):
        return _P("m_admin")
    if _en(ns, _DISCOS) or prog.startswith(("mkfs", "fsck.", "mkfs.")):
        return _P("m_disco")
    if _en(ns, _APAGAR):
        return _P("m_apagar")
    if _en(ns, _ENTORNO):
        return _P("m_entorno")
    if _en(ns, _PERSISTENTE):
        return _P("m_persistente")
    if _en(ns, _CODIGO_SIEMPRE):
        return _P("m_codigo")
    if _en(ns, _LANZADORES):
        return _P("m_lanzador")
    if prog in _INTERPRETES:
        return _interprete(prog, resto)
    if _version(resto) and (prog in _VERSION_OK or prog in _INTERPRETES):
        return _C()
    if prog in _A_PAPELERA:
        return _O("o_papelera")
    if prog in _A_DESCARGAR:
        return _O("o_descargar")
    if prog in _A_ABRIR:
        return _O("o_abrir")
    if prog in ("ps", "top", "htop", "btop", "pgrep", "pstree", "pidof"):
        return _O("o_procesos")
    if prog == "service":
        return _O("o_servicio")
    f = _VALIDADORES.get(prog)
    if f:
        return f(resto)
    if prog in _A_ARCHIVOS:
        return _O("o_archivos", datos={"que": _A_ARCHIVOS[prog]})
    if prog in _A_INSTALAR:
        return _O("o_instalar")
    if prog in _CONECTA:
        return _T(2, "q_conecta", segundos=60)
    if prog in _COMPILAR:
        return _T(2, "q_compilar", carpeta=True, segundos=300)
    return _T(2, "q_desconocida", carpeta=True)


# ---------------------------------------------------------------- intérpretes y guiones

def _interprete(prog, resto):
    if _version(resto) or (prog in ("node", "nodejs") and resto == ["-v"]):
        return _C()
    if not resto:
        return _P("m_interactivo")
    permitidas = _INTERPRETES[prog]
    i = 0
    while i < len(resto) and resto[i].startswith("-"):
        x = resto[i]
        if prog in _SHELLS and re.fullmatch(r"-[euxvn]+", x):
            i += 1
            continue
        if prog == "python" and x == "-m":
            return _python_m(resto[i + 1:])
        if x == "--":
            i += 1
            break
        if x not in permitidas:
            return _P("m_codigo")
        i += 1
    if i >= len(resto):
        return _P("m_interactivo")
    archivo = resto[i]
    if archivo == "-":
        return _P("m_codigo")
    if any(c in archivo for c in "*?["):
        return _P("m_comodin")
    return _T(2, "q_ejecutar", rutas=[(i + 1, "leer", "archivo")], carpeta=True, segundos=120, guion=i + 1)


def _python_m(resto):
    if not resto:
        return _P("m_interactivo")
    modulo, args = resto[0], resto[1:]
    if modulo == "pip":
        return _pip(args)
    if modulo == "venv":
        nombres = _pos(args)
        if len(nombres) != 1 or "/" in nombres[0] or B.nombre_valido(nombres[0]):
            return _T(2, "q_desconocida", carpeta=True)
        return _T(1, "q_venv", carpeta=True, segundos=120)
    if modulo in ("json.tool",):
        return _T(2, "q_desconocida", carpeta=True)
    return _T(2, "q_desconocida", carpeta=True)


# ---------------------------------------------------------------- red

_IP_OBJ = {"a", "addr", "address", "l", "link", "r", "route", "n", "neigh", "neighbour", "neighbor", "ru", "rule", "maddr",
           "maddress", "m", "-"}
_IP_OPC = {"-br", "-brief", "-4", "-6", "-j", "-json", "-c", "-color", "-s", "-stats", "-statistics", "-d", "-details",
           "-p", "-pretty", "-o", "-oneline", "-h", "-human", "-c=never", "-color=never"}
_IP_CAMBIA = {"add", "del", "delete", "change", "replace", "set", "flush", "append", "prepend", "save", "restore", "test"}


def _destino(x):
    """Un destino de red escrito tal cual (IP o nombre): nada de direcciones web ni usuarios."""
    return "://" not in x and "@" not in x and bool(pc_sistema.destino_valido(x))


def _v_ip(resto):
    if any(x.startswith("-") and x not in _IP_OPC for x in resto):
        return _T(2, "q_desconocida")
    pos = _pos(resto)
    if not pos:
        return _C()
    if pos[0] in ("netns", "vrf") or "exec" in pos:
        return _P("m_lanzador")
    if pos[0] not in _IP_OBJ:
        return _T(2, "q_red")
    if len(pos) == 1 or pos[1] in ("show", "s", "list", "ls", "lst", "sh", "get", "dev"):
        return _C()
    if pos[1] in _IP_CAMBIA or (pos[0] in ("l", "link") and pos[1] == "set"):
        return _P("m_admin")
    return _T(2, "q_red")


def _destinos(resto, con_valor, banderas, rangos):
    """Recorre las opciones de ping/traceroute: (destinos, valores, motivo_malo)."""
    destinos, valores = [], {}
    i = 0
    while i < len(resto):
        x = resto[i]
        if x == "--":
            destinos += resto[i + 1:]
            break
        if x in con_valor:
            if i + 1 >= len(resto):
                return None, None, "q_desconocida"
            v = resto[i + 1]
            lo, hi, tipo = rangos.get(x, (None, None, "nombre"))
            if tipo == "entero" and _entero(v, lo, hi) is None:
                return None, None, "q_desconocida"
            if tipo == "real" and _real(v, lo, hi) is None:
                return None, None, "q_desconocida"
            if tipo == "nombre" and not re.fullmatch(r"[A-Za-z0-9._@:-]{1,40}", v):
                return None, None, "q_desconocida"
            valores[x] = v
            i += 2
            continue
        if x in banderas:
            i += 1
            continue
        if x.startswith("-"):
            return None, None, "q_desconocida"
        destinos.append(x)
        i += 1
    return destinos, valores, None


def _v_ping(resto):
    destinos, valores, malo = _destinos(
        resto, {"-c", "-W", "-w", "-i", "-s", "-t", "-I"}, {"-4", "-6", "-n", "-q", "-D", "-O", "-v", "-a"},
        {"-c": (1, 10, "entero"), "-W": (1, 10, "real"), "-w": (1, 30, "entero"), "-i": (0.2, 5, "real"),
         "-s": (0, 1472, "entero"), "-t": (1, 255, "entero")})
    if malo:
        return _T(2, "q_desconocida")
    if len(destinos) != 1 or not _destino(destinos[0]):
        return _P("m_destino")
    veces = int(valores.get("-c", 4))
    espera = float(valores.get("-i", "1").replace(",", "."))
    seg = int(min(SEGUNDOS_CONSULTA[1], veces * max(1.0, espera) + 12))
    if "-w" in valores:
        seg = max(seg, int(valores["-w"]) + 5)
    return _C(poner=[] if "-c" in valores else ["-c", "4"], segundos=seg)


def _v_traceroute(resto):
    destinos, valores, malo = _destinos(resto, {"-m", "-w", "-q", "-p", "-f"}, {"-n", "-4", "-6", "-I", "-T", "-b"},
                                        {"-m": (1, 30, "entero"), "-w": (1, 5, "real"), "-q": (1, 3, "entero"),
                                         "-p": (1, 65535, "entero"), "-f": (1, 30, "entero")})
    if malo:
        return _T(2, "q_desconocida")
    if len(destinos) != 1 or not _destino(destinos[0]):
        return _P("m_destino")
    return _C(segundos=90)


_TIPOS_DNS = {"a", "aaaa", "mx", "ns", "txt", "soa", "cname", "ptr", "srv", "any", "caa", "ds", "dnskey", "naptr"}


def _v_dig(resto):
    i = 0
    nombres = 0
    while i < len(resto):
        x = resto[i]
        if x.startswith("@"):
            if not _destino(x[1:]):
                return _P("m_destino")
        elif re.fullmatch(r"\+[a-z]+(?:=[A-Za-z0-9.]+)?", x):
            pass
        elif x in ("-4", "-6"):
            pass
        elif x in ("-t", "-x", "-p", "-c", "-q"):
            if i + 1 >= len(resto):
                return _T(2, "q_desconocida")
            i += 1
        elif x.lower() in _TIPOS_DNS or x.upper() == "IN":
            pass
        elif x.startswith("-"):
            return _T(2, "q_desconocida")
        elif _destino(x):
            nombres += 1
        else:
            return _P("m_destino")
        i += 1
    return _C(segundos=20)


def _v_nslookup(resto):
    pos = _pos(resto)
    if any(x.startswith("-") and not re.fullmatch(r"-(?:type|query|q|timeout|port|retry)=[A-Za-z0-9]+", x) for x in resto):
        return _T(2, "q_desconocida")
    if not 1 <= len(pos) <= 2 or not all(_destino(x) for x in pos):
        return _P("m_destino") if pos else _P("m_interactivo")
    return _C(segundos=20)


def _v_host(resto):
    i, pos = 0, []
    while i < len(resto):
        x = resto[i]
        if x in ("-t", "-W"):
            i += 2
            continue
        if x in ("-a", "-4", "-6", "-v", "-r"):
            i += 1
            continue
        if x.startswith("-"):
            return _T(2, "q_desconocida")
        pos.append(x)
        i += 1
    if not 1 <= len(pos) <= 2 or not all(_destino(x) for x in pos):
        return _P("m_destino")
    return _C(segundos=20)


def _v_getent(resto):
    pos = _pos(resto)
    if any(x.startswith("-") for x in resto) or not pos:
        return _T(2, "q_desconocida")
    if pos[0] in ("shadow", "gshadow"):
        return _P("m_vedado")
    if pos[0] in ("hosts", "ahosts", "ahostsv4", "ahostsv6", "services", "protocols", "networks") and \
            all(re.fullmatch(r"[A-Za-z0-9._:/-]{1,253}", x) for x in pos[1:]):
        return _C(segundos=15)
    return _T(2, "q_desconocida")


def _v_resolvectl(resto):
    i, pos = 0, []
    while i < len(resto):
        x = resto[i]
        if x in ("-i", "-t", "--interface", "--type"):
            i += 2
            continue
        if x in ("-4", "-6", "--no-pager", "--legend=no", "--legend=yes") or re.fullmatch(r"--(?:interface|type)=[\w.-]+", x):
            i += 1
            continue
        if x.startswith("-"):
            return _T(2, "q_desconocida")
        pos.append(x)
        i += 1
    if not pos or pos[0] in ("status", "statistics", "show-server-state"):
        return _C()
    if pos[0] == "query":
        return _C(segundos=20) if all(_destino(x) for x in pos[1:]) and pos[1:] else _P("m_destino")
    if pos[0] in ("dns", "domain", "default-route", "llmnr", "mdns", "dnsovertls", "dnssec", "nta"):
        return _C() if len(pos) <= 2 else _P("m_admin")
    if pos[0] == "flush-caches":
        return _T(1, "q_dns_cache")
    return _T(2, "q_desconocida")


_SS_LETRAS = set("nraleomptis46tuwxHO")
_SS_LARGAS = {"--numeric", "--all", "--listening", "--processes", "--tcp", "--udp", "--summary", "--ipv4", "--ipv6",
              "--extended", "--memory", "--info", "--no-header", "--oneline", "--options", "--raw", "--unix", "--resolve"}


def _v_ss(resto):
    for x in resto:
        if x.startswith("--"):
            if x not in _SS_LARGAS:
                return _T(2, "q_desconocida")
        elif x.startswith("-"):
            if not set(x[1:]) <= _SS_LETRAS:
                return _T(2, "q_desconocida")
        elif not re.fullmatch(r"[A-Za-z0-9:.\[\]=!()*/_-]{1,60}", x):
            return _T(2, "q_desconocida")
    return _C()


def _v_netstat(resto):
    if all(x.startswith("-") and set(x[1:]) <= set("tulnpaeirsWvoA") for x in resto):
        return _C()
    return _T(2, "q_desconocida")


def _v_route(resto):
    if all(x in ("-n", "-e", "-v", "-4", "-6", "-ee") for x in resto):
        return _C()
    return _P("m_admin")


def _v_ifconfig(resto):
    pos = _pos(resto)
    if all(x in ("-a", "-s", "-v") for x in _banderas(resto)) and len(pos) <= 1 and \
            all(re.fullmatch(r"[A-Za-z0-9._@-]{1,40}", x) for x in pos):
        return _C()
    return _P("m_admin")


def _v_iwconfig(resto):
    if not resto or (len(resto) == 1 and re.fullmatch(r"[A-Za-z0-9._@-]{1,40}", resto[0])):
        return _C()
    return _P("m_admin")


def _v_arp(resto):
    if all(x in ("-a", "-n", "-e", "-v", "-an", "-na") for x in resto):
        return _C()
    return _P("m_admin")


_NMCLI_OBJ = ("general", "networking", "radio", "connection", "device", "agent", "monitor")
_NMCLI_CLAVES = ("password", "psk", "wep-key", "secrets", "pin", "802-1x.password", "private-key-password")


def _prefijo(x, opciones):
    v = [o for o in opciones if x and o.startswith(x)]
    return v[0] if len(v) == 1 or (v and v[0] == x) else None


def _v_nmcli(resto):
    i = 0
    while i < len(resto) and resto[i].startswith("-"):
        x = resto[i]
        if x in ("-s", "--show-secrets", "-a", "--ask"):
            return _P("m_secretos")
        if x in ("-t", "--terse", "-p", "--pretty", "-e", "--escape"):
            i += 1
        elif x in ("-f", "--fields", "-g", "--get-values", "-c", "--colors", "-m", "--mode", "-w", "--wait"):
            i += 2
        else:
            return _T(2, "q_desconocida")
    pos = resto[i:]
    bajo = [p.lower() for p in pos]
    if any(any(c in p for c in _NMCLI_CLAVES) for p in bajo):
        return _P("m_clave_red")
    if any(p in ("-s", "--show-secrets") for p in bajo):
        return _P("m_secretos")
    if not pos:
        return _C()
    obj = _prefijo(bajo[0], _NMCLI_OBJ)
    sub = bajo[1] if len(bajo) > 1 else ""
    if obj == "agent":
        return _P("m_secretos")
    if obj == "monitor":
        return _P("m_sin_fin")
    if obj == "general":
        if not sub or (_prefijo(sub, ("status", "permissions", "hostname", "logging")) and len(pos) == 2):
            return _C()
        return _T(2, "q_sistema")
    if obj == "networking":
        if not sub or (_prefijo(sub, ("connectivity",)) and len(pos) <= 3):
            return _C()
        return _T(2, "q_red")
    if obj == "radio":
        if len(pos) <= 2:
            return _C()
        return _T(2, "q_red")
    if obj == "connection":
        if not sub or _prefijo(sub, ("show",)):
            return _C()
        return _T(2, "q_red")
    if obj == "device":
        if not sub or _prefijo(sub, ("status", "show")) or (sub == "lldp" and len(pos) <= 3):
            return _C()
        if sub == "wifi" and (len(pos) == 2 or bajo[2] in ("list", "l", "li")) and "connect" not in bajo and "hotspot" not in bajo:
            return _C(segundos=30)
        return _T(2, "q_red")
    return _T(2, "q_desconocida")


# ---------------------------------------------------------------- equipo

def _solo_banderas(permitidas=None, posicionales=0, patron=r"[A-Za-z0-9_.@:-]{1,64}"):
    def f(resto):
        for x in resto:
            if x.startswith("-"):
                if permitidas is not None and x.split("=", 1)[0] not in permitidas and not (
                        not x.startswith("--") and all(("-" + c) in permitidas for c in x[1:])):
                    return _T(2, "q_desconocida")
        pos = _pos(resto)
        if len(pos) > posicionales or not all(re.fullmatch(patron, p) for p in pos):
            return _T(2, "q_desconocida")
        return _C()
    return f


def _v_hostname(resto):
    permitidas = {"-I", "-i", "-f", "-s", "-d", "-A", "-a", "--all-ip-addresses", "--ip-address", "--fqdn", "--short",
                  "--domain", "--all-fqdns", "--alias", "--long"}
    if _pos(resto) or any(x not in permitidas for x in resto):
        return _P("m_admin")
    return _C()


def _v_hostnamectl(resto):
    pos = _pos(resto)
    if all(x in ("--static", "--transient", "--pretty", "--no-pager") or re.fullmatch(r"--json=(?:short|pretty|off)", x)
           for x in _banderas(resto)) and (not pos or pos == ["status"] or pos == ["hostname"]):
        return _C()
    return _T(2, "q_sistema")


def _v_date(resto):
    i = 0
    while i < len(resto):
        x = resto[i]
        if x in ("-s", "--set") or x.startswith("--set="):
            return _P("m_admin")
        if x in ("-d", "--date", "-r", "--reference"):
            i += 2
            continue
        if x in ("-u", "--utc", "--universal", "-R", "--rfc-email") or re.fullmatch(r"-I\w*|--iso-8601(?:=\w+)?|--rfc-3339=\w+|--date=.*", x):
            i += 1
            continue
        if x.startswith("+") and len(x) < 100:
            i += 1
            continue
        return _T(2, "q_desconocida")
    return _C()


def _v_uptime(resto):
    return _C() if all(x in ("-p", "-s", "--pretty", "--since") for x in resto) else _T(2, "q_desconocida")


def _v_journalctl(resto):
    vedadas = {"--vacuum-size", "--vacuum-time", "--vacuum-files", "--rotate", "--flush", "--sync", "--relinquish-var",
               "--smart-relinquish-var", "--setup-keys", "--update-catalog"}
    fuera = {"-D", "--directory", "--file", "--root", "--image", "-M", "--machine", "-m", "--merge", "--cursor-file"}
    con_valor = {"-n", "--lines", "-u", "--unit", "--user-unit", "-p", "--priority", "-S", "--since", "-U", "--until",
                 "-o", "--output", "-g", "--grep", "-t", "--identifier", "-b", "--boot", "-F", "--field"}
    solas = {"--no-pager", "-r", "--reverse", "-x", "--catalog", "-q", "--quiet", "--user", "--system", "-k", "--dmesg",
             "--no-hostname", "-e", "--pager-end", "--list-boots", "--disk-usage", "-a", "--all", "--utc", "--no-full"}
    i, hay_n = 0, False
    poner = []
    while i < len(resto):
        x = resto[i]
        nombre = x.split("=", 1)[0]
        if nombre in ("-f", "--follow"):
            return _P("m_sin_fin")
        if nombre in vedadas:
            return _P("m_admin")
        if nombre in fuera:
            return _T(2, "q_desconocida")
        if nombre in ("-n", "--lines"):
            valor = x.split("=", 1)[1] if "=" in x else (resto[i + 1] if i + 1 < len(resto) else "")
            if _entero(valor, 1, 500) is None:
                return _T(2, "q_desconocida")
            hay_n = True
        if nombre in con_valor:
            if "=" in x:
                i += 1
            elif nombre in ("-b", "--boot") and (i + 1 >= len(resto) or resto[i + 1].startswith("-")):
                i += 1
            else:
                i += 2
            continue
        if x in solas or re.fullmatch(r"-n\d{1,3}", x):
            hay_n = hay_n or x.startswith("-n")
            i += 1
            continue
        if re.fullmatch(r"[A-Z_]{2,40}=[\w.@:/-]{1,100}", x):
            i += 1
            continue
        return _T(2, "q_desconocida")
    if not hay_n and "--list-boots" not in resto and "--disk-usage" not in resto:
        poner = ["-n", "100"]
    return _C(poner=["--no-pager"] + poner, escritorio="--user" in resto, segundos=20)


_SYSTEMCTL_MIRAR = {"status", "is-active", "is-enabled", "is-failed", "list-units", "list-unit-files", "list-timers",
                    "list-sockets", "list-dependencies", "show", "cat", "get-default", "list-jobs", "list-machines",
                    "list-automounts", "list-paths"}
_SYSTEMCTL_CAMBIA = {"start", "stop", "restart", "reload", "try-restart", "reload-or-restart", "try-reload-or-restart",
                     "enable", "disable", "mask", "unmask", "kill", "preset", "reenable", "freeze", "thaw", "condrestart",
                     "force-reload", "revert", "set-property", "link", "set-default", "set-environment", "unset-environment",
                     "import-environment", "clean", "bind", "mount-image"}
_SYSTEMCTL_APAGA = {"poweroff", "reboot", "halt", "kexec", "suspend", "hibernate", "hybrid-sleep", "suspend-then-hibernate",
                    "rescue", "emergency", "default", "isolate", "soft-reboot", "exit", "switch-root", "sleep"}


def _v_systemctl(resto):
    solas = {"--user", "--system", "--no-pager", "--plain", "--no-legend", "-a", "--all", "-l", "--full", "-q", "--quiet",
             "--failed", "-r", "--recursive", "--now", "--runtime", "--no-block", "--no-ask-password", "--reverse",
             "--before", "--after", "--show-types", "--value"}
    con_valor = {"-t", "--type", "--state", "-n", "--lines", "-p", "--property", "-o", "--output", "-P"}
    i, pos = 0, []
    while i < len(resto):
        x = resto[i]
        nombre = x.split("=", 1)[0]
        if nombre in ("-H", "--host", "-M", "--machine", "--root", "--image"):
            return _T(2, "q_desconocida")
        if x in solas:
            i += 1
            continue
        if nombre in con_valor:
            i += 1 if "=" in x else 2
            continue
        if x.startswith("-"):
            return _T(2, "q_desconocida")
        pos.append(x)
        i += 1
    usuario = "--user" in resto
    if not pos:
        return _C(poner=["--no-pager"], escritorio=usuario)
    sub = pos[0]
    if sub in _SYSTEMCTL_APAGA:
        return _P("m_apagar")
    if sub == "edit":
        return _P("m_editor")
    if sub == "show-environment":
        return _P("m_entorno")
    if sub == "show":
        # (sin -p, «show» lo enseña TODO, también las variables del gestor y de los servicios, que pueden llevar claves)
        props = [resto[k + 1] if resto[k] in ("-p", "--property") and k + 1 < len(resto) else resto[k].split("=", 1)[1]
                 for k in range(len(resto)) if resto[k] in ("-p", "--property") or resto[k].startswith("--property=")]
        if not props:
            return _T(2, "q_desconocida", escritorio=usuario)
        if any(re.search(r"(?i)env|cred|secret|pass|token", x) for x in props):
            return _P("m_entorno")
    if sub in _SYSTEMCTL_MIRAR:
        return _C(poner=["--no-pager"], escritorio=usuario)
    if sub in ("daemon-reload", "reset-failed", "daemon-reexec"):
        return _T(1, "q_sistema", escritorio=usuario)
    if sub in _SYSTEMCTL_CAMBIA:
        accion = sub if sub in ("start", "stop", "restart", "enable", "disable") else "otra"
        unidades = [u for u in pos[1:]]
        if not unidades or not all(re.fullmatch(r"[A-Za-z0-9@._:-]{1,100}", u) for u in unidades):
            return _T(2, "q_desconocida", escritorio=usuario)
        return _T(2, "q_servicio", datos={"accion": accion, "nombre": ", ".join(unidades)}, escritorio=usuario, segundos=120)
    return _T(2, "q_desconocida", escritorio=usuario)


def _a_otra_maquina(resto):
    """¿Lleva -H/--host o -M/--machine (la orden iría a OTRA máquina, por ssh, o a un contenedor)?"""
    for x in resto:
        if x.split("=", 1)[0] in ("-H", "--host", "-M", "--machine"):
            return True
        if not x.startswith("--") and re.match(r"^-[A-Za-z]*[HM]", x):
            return True
    return False


def _v_timedatectl(resto):
    if _a_otra_maquina(resto):
        return _T(2, "q_desconocida")
    pos = _pos(resto)
    if not pos or pos[0] in ("status", "show", "list-timezones", "timesync-status", "show-timesync"):
        return _C(poner=["--no-pager"])
    return _T(2, "q_sistema")


def _v_localectl(resto):
    if _a_otra_maquina(resto):
        return _T(2, "q_desconocida")
    pos = _pos(resto)
    if not pos or pos[0] in ("status",) or pos[0].startswith("list-"):
        return _C(poner=["--no-pager"])
    return _T(2, "q_sistema")


def _v_upower(resto):
    if all(x in ("-e", "--enumerate", "-d", "--dump", "-v", "--version", "-i", "--show-info") or x.startswith("/org/")
           for x in resto):
        return _C()
    return _T(2, "q_desconocida")


def _v_sensors(resto):
    if any(x in ("-s", "--set") for x in resto):
        return _P("m_admin")
    return _C() if all(x.startswith("-") for x in resto) else _T(2, "q_desconocida")


def _v_lsblk(resto):
    if any(x.split("=", 1)[0] in ("--sysroot",) for x in resto):
        return _T(2, "q_desconocida")
    i = 0
    while i < len(resto):
        x = resto[i]
        if x in ("-o", "--output", "-x", "--sort", "-e", "--exclude", "-I", "--include", "-M"):
            i += 2
            continue
        if not x.startswith("-") and not re.fullmatch(r"/dev/[A-Za-z0-9/_-]{1,60}", x):
            return _T(2, "q_desconocida")
        i += 1
    return _C()


def _v_findmnt(resto):
    if any(x.split("=", 1)[0] in ("--poll", "-p", "-F", "--tab-file", "--verify") for x in resto):
        return _T(2, "q_desconocida")
    return _C()


def _v_free(resto):
    if all(x.startswith("-") and x.split("=", 1)[0] not in ("-s", "--seconds", "-c", "--count") for x in resto):
        return _C()
    return _T(2, "q_desconocida")


def _v_lscpu(resto):
    if all(x.startswith("-") and x.split("=", 1)[0] not in ("-s", "--sysroot") for x in resto):
        return _C()
    return _T(2, "q_desconocida")


def _v_lspci(resto):
    if any(x in ("-F", "-O", "-A", "-H") for x in resto):
        return _T(2, "q_desconocida")
    return _C()


def _v_id(resto):
    pos = _pos(resto)
    if all(x in ("-u", "-g", "-G", "-n", "-r", "-un", "-gn", "-Gn") for x in _banderas(resto)) and len(pos) <= 1 and \
            all(re.fullmatch(r"[a-z_][a-z0-9_-]{0,31}", p) for p in pos):
        return _C()
    return _T(2, "q_desconocida")


def _v_which(resto):
    pos = _pos(resto)
    if all(x in ("-a", "-s", "-b", "-m", "-l") for x in _banderas(resto)) and pos and \
            all(_NOMBRE_SIMPLE.match(p) for p in pos):
        return _C()
    return _T(2, "q_desconocida")


# ---------------------------------------------------------------- paquetes (solo mirar; instalar va por «instalar»)

def _apt_opcion_rara(resto):
    """¿Lleva -o/--option o -c/--config-file (cambia de dónde lee apt: otra base de datos, otro archivo)?"""
    return any(x in ("-o", "-c", "--option", "--config-file") or x.startswith(("-o", "--option=", "--config-file="))
               or (x.startswith("-c") and not x.startswith("--")) for x in resto)


def _v_apt(resto):
    if _apt_opcion_rara(resto):
        return _T(2, "q_desconocida")
    pos = _pos(resto)
    if not pos:
        return _C()
    if pos[0] in ("list", "show", "search", "policy", "depends", "rdepends", "showsrc"):
        return _C(segundos=30)
    return _O("o_instalar")


def _v_apt_get(resto):
    if _apt_opcion_rara(resto):
        return _T(2, "q_desconocida")
    pos = _pos(resto)
    if pos and pos[0] in ("install", "remove", "purge") and any(x in ("-s", "--simulate", "--dry-run", "--just-print",
                                                                      "--no-act", "--recon") for x in resto):
        return _C(segundos=60)
    if pos and pos[0] in ("check", "changelog", "showsrc"):
        return _C(segundos=30)
    return _O("o_instalar")


def _v_apt_cache(resto):
    if _apt_opcion_rara(resto):
        return _T(2, "q_desconocida")
    pos = _pos(resto)
    if pos and pos[0] in ("show", "showpkg", "search", "policy", "depends", "rdepends", "madison", "pkgnames", "stats", "showsrc"):
        return _C(segundos=30)
    return _T(2, "q_desconocida")


def _v_dpkg(resto):
    leer = {"-l", "--list", "-s", "--status", "-L", "--listfiles", "-S", "--search", "-p", "--print-avail",
            "--get-selections", "--print-architecture", "--print-foreign-architectures", "--compare-versions", "--audit"}
    b = [x.split("=", 1)[0] for x in _banderas(resto)]
    if b and all(x in leer or x in ("--no-pager",) for x in b):
        return _C(segundos=30)
    return _O("o_instalar")


def _v_dpkg_query(resto):
    if any(x.split("=", 1)[0] in ("--admindir", "--root", "--instdir") for x in resto):
        return _T(2, "q_desconocida")
    return _C(segundos=30)


def _v_snap(resto):
    pos = _pos(resto)
    if not pos or pos[0] in ("list", "info", "find", "search", "version", "services", "connections", "changes", "tasks",
                             "warnings", "interfaces", "aliases", "model", "known", "help"):
        return _C(segundos=30)
    if pos[0] in ("install", "remove", "refresh", "revert", "enable", "disable", "switch"):
        return _O("o_instalar")
    return _T(2, "q_desconocida")


def _v_flatpak(resto):
    pos = _pos(resto)
    if not pos or pos[0] in ("list", "info", "search", "remotes", "history", "ps", "remote-ls", "remote-info"):
        return _C(segundos=30)
    if pos[0] in ("install", "uninstall", "update", "remote-add", "remote-delete", "remote-modify", "repair"):
        return _O("o_instalar")
    return _T(2, "q_desconocida")


def _v_pkcon(resto):
    pos = _pos(resto)
    if pos and pos[0] in ("resolve", "get-details", "search", "get-updates", "what-provides", "depends-on", "required-by",
                          "backend-details", "get-roles", "get-groups", "get-filters", "get-packages", "get-time"):
        return _C(segundos=60)
    return _O("o_instalar")


# pip: lo único que se admite son estas opciones (todo lo demás, fuera de la caja de «solo mirar»).
_PIP_SOLAS = {"-v", "--verbose", "-q", "--quiet", "--no-color", "--disable-pip-version-check", "--no-input",
              "-o", "--outdated", "-u", "--uptodate", "-l", "--local", "--user", "--not-required", "--exclude-editable",
              "--include-editable", "-e", "--editable", "--pre", "-f", "--files", "--all", "--version", "-V", "-h", "--help"}
_PIP_CON_VALOR = {"--format": r"columns|freeze|json", "--exclude": r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}"}
# las que lanzan otro programa o leen/escriben/conectan donde dice el modelo
_PIP_LANZA = {"--python", "--log", "--log-file", "--cache-dir", "--target", "-t", "--prefix", "--root", "--src",
              "--index-url", "-i", "--extra-index-url", "--find-links", "--trusted-host", "--cert", "--client-cert",
              "--proxy", "--config-settings", "-C", "--path", "--requirement", "-r", "--constraint", "-c",
              "--exists-action", "--keyring-provider", "--isolated", "--require-virtualenv", "--python-version",
              "--platform", "--implementation", "--abi", "--use-feature", "--use-deprecated", "--resume-retries"}


def _pip_opciones(resto):
    """None si todas las opciones de pip son de la lista; si no, la caja que toca."""
    i = 0
    while i < len(resto):
        x = resto[i]
        if not x.startswith("-") or x == "-":
            i += 1
            continue
        nombre, igual, valor = x.partition("=")
        if nombre in _PIP_LANZA or any(nombre.startswith(c) and len(nombre) > len(c) and not c.startswith("--")
                                       for c in ("-t", "-i", "-r", "-c", "-C")):
            return _P("m_lanzador") if nombre == "--python" else _T(2, "q_desconocida")
        if nombre in _PIP_CON_VALOR:
            if not igual:
                if i + 1 >= len(resto):
                    return _T(2, "q_desconocida")
                valor = resto[i + 1]
                i += 1
            if not re.fullmatch(_PIP_CON_VALOR[nombre], valor):
                return _T(2, "q_desconocida")
        elif x not in _PIP_SOLAS:
            return _T(2, "q_desconocida")
        i += 1
    return None


def _pip(resto):
    raro = _pip_opciones(resto)
    if raro is not None:
        return raro
    pos = _pos(resto)
    if not pos or _version(resto):
        return _C()
    if pos[0] in ("list", "show", "freeze", "check", "help", "index"):
        return _C(segundos=30)
    if pos[0] in ("install", "uninstall", "download", "wheel"):
        return _O("o_pip")
    return _T(2, "q_desconocida")


def _v_gsettings(resto):
    pos = _pos(resto)
    if pos and pos[0] in ("get", "list-keys", "list-schemas", "list-children", "list-recursively", "range", "describe", "writable"):
        return _C(escritorio=True)
    if pos and pos[0] in ("set", "reset", "reset-recursively"):
        return _O("o_ajuste")
    return _T(2, "q_desconocida", escritorio=True)


def _v_dconf(resto):
    pos = _pos(resto)
    if pos and pos[0] in ("read", "list"):
        return _C(escritorio=True)
    return _O("o_ajuste")


# ---------------------------------------------------------------- git

_GIT_MIRAR = {"status", "log", "show", "diff", "rev-parse", "ls-files", "blame", "shortlog", "describe", "whatchanged",
              "grep", "count-objects", "cat-file", "ls-tree", "name-rev", "version", "help"}
_GIT_PIERDE = {"clean", "restore", "rm", "rebase", "filter-branch", "filter-repo", "update-ref", "prune", "am", "replace"}
_GIT_SALE = {"push", "send-email", "request-pull", "imap-send"}
_GIT_BAJA = {"clone", "submodule"}
_GIT_VEDADO = {"credential", "credential-store", "credential-cache", "daemon", "instaweb", "http-backend", "shell",
               "upload-pack", "receive-pack", "web--browse", "difftool", "mergetool", "fsmonitor--daemon"}
_GIT_CONFIG_EJECUTA = re.compile(r"(?i)^(?:core\.(?:pager|editor|sshcommand|hookspath|fsmonitor|askpass|gitproxy)"
                                 r"|alias\..*|credential\..*|.*\.command|diff\.external|gpg\..*program|sequence\.editor"
                                 r"|filter\..*|.*\.textconv|.*\.cmd|.*\.tool|.*\.helper|.*\.program|.*\.proxy"
                                 r"|url\..*|include\.path|includeif\..*|safe\.directory|http\..*)$")


def _v_git(resto):
    i = 0
    while i < len(resto) and resto[i].startswith("-"):
        x = resto[i].split("=", 1)[0]
        if x in ("--no-pager", "-P", "--no-replace-objects", "--literal-pathspecs", "--version", "--help"):
            i += 1
            continue
        return _P("m_git_opcion")
    pos = resto[i:]
    if not pos:
        return _C() if resto else _T(2, "q_desconocida", carpeta=True)
    sub, args = pos[0], pos[1:]
    for x in args:
        if x.split("=", 1)[0] in ("--upload-pack", "--receive-pack", "--exec", "--config", "--config-env",
                                  "--template", "--separate-git-dir", "--ext-diff", "--output", "--output-directory",
                                  "--textconv", "--filters", "--open-files-in-pager",
                                  # (leer fuera del repositorio o de la carpeta con permiso)
                                  "--no-index", "--git-dir", "--work-tree", "--exec-path", "--namespace",
                                  "--super-prefix", "--attr-source", "--git-common-dir"):
            return _P("m_git_opcion")
        if re.match(r"(?i)^(?:ext|fd)::", x) or re.search(r"(?i)::", x):
            return _P("m_git_opcion")
    if sub in ("clone", "fetch", "pull", "ls-remote", "archive") and ("-u" in args or "-c" in args or "--exec" in args):
        return _P("m_git_opcion")
    if sub in _GIT_VEDADO:
        return _P("m_secretos" if sub.startswith("credential") else "m_git_opcion")
    datos = {"sub": sub}
    if sub == "config":
        claves = [a for a in args if not a.startswith("-")]
        if claves and _GIT_CONFIG_EJECUTA.match(claves[0]):
            return _P("m_git_opcion")
        if all(a in ("--list", "-l", "--get", "--show-origin", "--local", "--global", "--name-only") for a in args if a.startswith("-")) \
                and ("--list" in args or "-l" in args or "--get" in args) and len(claves) <= 1:
            return _C(carpeta=True, poner_git=True)
        return _T(1, "q_git", datos=datos, carpeta=True)
    if sub in _GIT_MIRAR:
        poner = []
        if sub in ("log", "shortlog", "whatchanged") and not any(re.fullmatch(r"-n|-\d+|--max-count(?:=\d+)?|-n\d+", a) for a in args):
            poner = ["-n", "50"]
        if sub in ("diff", "show", "log", "whatchanged", "blame"):
            poner += ["--no-ext-diff", "--no-textconv"]
        if sub == "grep" and any(a in ("-O", "--open-files-in-pager") or a.startswith("--open-files-in-pager") for a in args):
            return _P("m_git_opcion")
        return _C(carpeta=True, poner_git=True, poner_sub=poner, segundos=20)
    if sub == "branch":
        listar = {"-a", "--all", "-r", "--remotes", "-v", "-vv", "--verbose", "--list", "-l", "--show-current", "--merged",
                  "--no-merged", "--contains", "--color=never", "--no-color"}
        if all(a in listar for a in args):
            return _C(carpeta=True, poner_git=True)
        if any(a in ("-D", "--delete --force", "-M", "-C", "--force", "-f") for a in args):
            return _T(2, "q_git_pierde", datos=datos, carpeta=True)
        return _T(1, "q_git", datos=datos, carpeta=True)
    if sub == "tag":
        if all(a in ("-l", "--list", "-n") or re.fullmatch(r"-n\d+", a) for a in args):
            return _C(carpeta=True, poner_git=True)
        if ("-a" in args or "-s" in args) and not any(a in ("-m", "-F") or a.startswith("--message") for a in args):
            return _P("m_editor")
        if "-d" in args or "--delete" in args or "-f" in args:
            return _T(2, "q_git_pierde", datos=datos, carpeta=True)
        return _T(1, "q_git", datos=datos, carpeta=True)
    if sub == "remote":
        if not args or args in (["-v"], ["--verbose"]) or (args[0] == "get-url" and len(args) == 2):
            return _C(carpeta=True, poner_git=True)
        if args[0] == "show":
            return _T(2, "q_git_sale", datos=datos, carpeta=True)
        return _T(1, "q_git", datos=datos, carpeta=True)
    if sub == "stash":
        if args[:1] in (["list"], ["show"]):
            return _C(carpeta=True, poner_git=True)
        if args[:1] in (["drop"], ["clear"]):
            return _T(2, "q_git_pierde", datos=datos, carpeta=True)
        return _T(1, "q_git", datos=datos, carpeta=True)
    if sub == "reflog":
        if not args or args[0] == "show":
            return _C(carpeta=True, poner_git=True)
        return _T(2, "q_git_pierde", datos=datos, carpeta=True)
    if sub == "commit":
        if not any(a in ("-m", "-F", "-C", "--no-edit") or a.startswith(("--message", "--file", "-m")) for a in args):
            return _P("m_editor")
        return _T(1, "q_git", datos=datos, carpeta=True)
    if sub == "rebase" and any(a in ("-i", "--interactive") for a in args):
        return _P("m_editor")
    if sub == "reset":
        if "--hard" in args or "--merge" in args or "--keep" in args:
            return _T(2, "q_git_pierde", datos=datos, carpeta=True)
        return _T(1, "q_git", datos=datos, carpeta=True)
    if sub in ("checkout", "switch"):
        if "--" in args or "." in args or any(a in ("-f", "--force", "--discard-changes", "--ours", "--theirs", "-p", "--patch")
                                              for a in args):
            return _T(2, "q_git_pierde", datos=datos, carpeta=True)
        return _T(1, "q_git", datos=datos, carpeta=True)
    if sub == "clean":
        if any(a in ("-n", "--dry-run") for a in args) and not any(a in ("-i", "--interactive") for a in args):
            return _C(carpeta=True, poner_git=True)
        return _T(2, "q_git_pierde", datos=datos, carpeta=True)
    if sub in ("add", "init", "fetch", "pull", "merge", "mv", "cherry-pick", "revert", "notes", "worktree", "gc", "bisect",
               "restore--staged", "apply", "switch", "sparse-checkout", "maintenance", "fsck", "repack"):
        if sub == "add" and any(a in ("-i", "--interactive", "-p", "--patch", "-e", "--edit") for a in args):
            return _P("m_editor")
        return _T(1, "q_git", datos=datos, carpeta=True, segundos=300)
    if sub in _GIT_PIERDE:
        return _T(2, "q_git_pierde", datos=datos, carpeta=True)
    if sub in _GIT_SALE:
        return _T(2, "q_git_sale", datos=datos, carpeta=True, segundos=300)
    if sub in _GIT_BAJA:
        return _T(2, "q_git_baja", datos=datos, carpeta=True, segundos=600)
    return _T(2, "q_desconocida", carpeta=True)


# ---------------------------------------------------------------- archivos que se miran (rutas por resolver)

def _con_rutas(letras, largas=(), con_valor=(), para="leer", tipo=None, sin_rutas="carpeta", quitar=(), forzar=()):
    """Programas de mirar archivos: sus opciones de una lista y las rutas, que se resuelven con pc_base.resolver."""
    def f(resto):
        rutas, i = [], 0
        while i < len(resto):
            x = resto[i]
            if x == "--":
                for j in range(i + 1, len(resto)):
                    rutas.append((j + 1, para, tipo))
                break
            if x in con_valor:
                i += 2
                continue
            if x.startswith("--"):
                if x.split("=", 1)[0] not in largas:
                    return _T(2, "q_desconocida", carpeta=True)
            elif x.startswith("-") and len(x) > 1:
                if any(c in quitar for c in x[1:]):
                    return _P("m_oculto")
                if not set(x[1:]) <= set(letras):
                    return _T(2, "q_desconocida", carpeta=True)
            else:
                if any(c in x for c in "*?["):
                    return _P("m_comodin")
                rutas.append((i + 1, para, tipo))
            i += 1
        return _C(rutas=rutas, carpeta=True, poner=list(forzar), sin_rutas=sin_rutas)
    return f


def _v_du(resto):
    r = _con_rutas("shcbkmL", ("--si", "--summarize", "--human-readable", "--total", "--apparent-size", "--bytes"),
                   quitar="aAd")(resto)
    if r["caja"] == "consulta" and not any(x in ("-s", "--summarize") or (x.startswith("-") and not x.startswith("--") and "s" in x)
                                           for x in resto):
        r["poner"] = ["-s"]
    return r


def _v_tree(resto):
    i, poner, tiene_l = 0, [], False
    for x in resto:
        if x in ("-a", "-o", "--fromfile", "-R") or x.startswith("-o"):
            return _P("m_oculto") if x == "-a" else _T(2, "q_desconocida", carpeta=True)
    r = _con_rutas("dhsDfFiCnJ", ("--du", "--noreport", "--dirsfirst", "--charset"), con_valor=("-L", "-P", "-I"))(resto)
    if r["caja"] != "consulta":
        return r
    for j, x in enumerate(resto):
        if x == "-L":
            tiene_l = True
            if j + 1 >= len(resto) or _entero(resto[j + 1], 1, 5) is None:
                return _T(2, "q_desconocida", carpeta=True)
    if not tiene_l:
        poner = ["-L", "3"]
    r["poner"] = poner
    return r


def _v_chmod(resto):
    pos = _pos(resto)
    if any(x not in ("-R", "--recursive", "-v", "-c", "--changes") for x in _banderas(resto) if not re.fullmatch(r"-[rwxXst]+", x)):
        return _T(2, "q_desconocida", carpeta=True)
    if len(pos) < 2:
        return _T(2, "q_desconocida", carpeta=True)
    modo = pos[0]
    if re.fullmatch(r"[0-7]{4}", modo) and modo[0] != "0":
        return _P("m_permisos_raros")
    if not re.fullmatch(r"[0-7]{3,4}|[ugoa]*[+=-][rwxX]*(?:,[ugoa]*[+=-][rwxX]*)*", modo):
        return _P("m_permisos_raros") if re.search(r"[st]", modo) else _T(2, "q_desconocida", carpeta=True)
    rutas = [(k + 1, "escribir", None) for k, x in enumerate(resto) if not x.startswith("-")][1:]     # (el 1.º es el modo)
    if any(any(c in resto[k - 1] for c in "*?[") for k, _, _ in rutas):
        return _P("m_comodin")
    recursivo = any(x in ("-R", "--recursive") for x in resto)
    return _T(2 if recursivo else 1, "q_permisos", rutas=rutas, carpeta=True)


def _v_kill(resto):
    if resto in (["-l"], ["-L"], ["--list"]):
        return _C()
    pids, i = [], 0
    while i < len(resto):
        x = resto[i]
        if x in ("-s", "-n", "--signal"):
            i += 2
            continue
        if re.fullmatch(r"-(?:[0-9]{1,2}|[A-Z]{2,8}|SIG[A-Z]{2,8})", x):
            i += 1
            continue
        if not re.fullmatch(r"[0-9]{1,9}", x):
            return _P("m_vital") if x.startswith("-") else _P("m_patron")
        pids.append(int(x))
        i += 1
    if not pids:
        return _T(2, "q_desconocida")
    if any(p <= 1 for p in pids) or os.getpid() in pids or os.getppid() in pids:
        return _P("m_vital")
    return _T(2, "q_cerrar", pids=pids)


def _v_pkill(resto, exacto=False):
    nombres, i = [], 0
    while i < len(resto):
        x = resto[i]
        if x in ("-f", "--full", "-u", "-U", "--euid", "--uid", "-g", "-G", "-P", "-s", "--session", "-t", "-i",
                 "--interactive", "-r", "--regexp", "-n", "-o", "--newest", "--oldest", "-v", "--inverse", "-y", "-o"):
            return _P("m_patron")
        if x in ("-x", "--exact", "-e", "-I", "-q", "-w") or re.fullmatch(r"-(?:[0-9]{1,2}|[A-Z]{2,8}|SIG[A-Z]{2,8})", x):
            i += 1
            continue
        if x in ("--signal", "-s"):
            i += 2
            continue
        if x.startswith("-") or not re.fullmatch(r"[A-Za-z0-9._+-]{1,40}", x):
            return _P("m_patron")
        nombres.append(x)
        i += 1
    if not nombres:
        return _T(2, "q_desconocida")
    if any(B.nombres_programa(n) & _VITALES for n in nombres):
        return _P("m_vital")
    return _T(2, "q_cerrar", nombres=nombres, poner=["-x"] if exacto else [])   # pkill: el nombre exacto, no un trozo


def _v_df(resto):
    """df solo enseña cuánto ocupa cada disco: sus rutas no se abren (por eso no pasan por resolver; lo vedado ya lo ha
    parado `_mirar_ruta`)."""
    largas = {"--human-readable", "--si", "--print-type", "--inodes", "--local", "--all", "--total", "--portability",
              "--output", "--type", "--exclude-type"}
    i = 0
    while i < len(resto):
        x = resto[i]
        if x in ("-t", "-x"):
            i += 2
            continue
        if x.startswith("--"):
            if x.split("=", 1)[0] not in largas:
                return _T(2, "q_desconocida")
        elif x.startswith("-"):
            if not set(x[1:]) <= set("hHTiklaP"):
                return _T(2, "q_desconocida")
        elif not re.fullmatch(r"[~/A-Za-z0-9._ -]{1,200}", x):
            return _T(2, "q_desconocida")
        i += 1
    return _C()


def _v_echo(resto):
    return _C()


_VALIDADORES = {
    "ip": _v_ip, "ping": _v_ping, "tracepath": _v_traceroute, "traceroute": _v_traceroute, "dig": _v_dig,
    "nslookup": _v_nslookup, "host": _v_host, "getent": _v_getent, "resolvectl": _v_resolvectl, "ss": _v_ss,
    "netstat": _v_netstat, "route": _v_route, "ifconfig": _v_ifconfig, "iwconfig": _v_iwconfig, "arp": _v_arp,
    "nmcli": _v_nmcli, "hostname": _v_hostname, "hostnamectl": _v_hostnamectl,
    "uname": _solo_banderas({"-a", "-s", "-n", "-r", "-v", "-m", "-p", "-i", "-o", "--all", "--kernel-name", "--nodename",
                             "--kernel-release", "--kernel-version", "--machine", "--processor", "--hardware-platform",
                             "--operating-system"}),
    "whoami": _solo_banderas(set()), "groups": _solo_banderas(set(), 1, r"[a-z_][a-z0-9_-]{0,31}"), "id": _v_id,
    "uptime": _v_uptime, "date": _v_date, "nproc": _solo_banderas({"--all"}), "arch": _solo_banderas(set()),
    "who": _solo_banderas({"-a", "-b", "-H", "-q", "-u", "-s", "-r", "-t"}), "w": _solo_banderas({"-h", "-s", "-f", "-i"}),
    "lscpu": _v_lscpu, "lsblk": _v_lsblk, "lsusb": lambda r: _C(), "lspci": _v_lspci, "free": _v_free,
    "findmnt": _v_findmnt, "lsmod": _solo_banderas(set()), "lsb_release": _solo_banderas(None),
    "sensors": _v_sensors, "upower": _v_upower, "timedatectl": _v_timedatectl, "localectl": _v_localectl,
    "journalctl": _v_journalctl, "systemctl": _v_systemctl, "git": _v_git, "pip": _pip,
    "apt": _v_apt, "apt-get": _v_apt_get, "apt-cache": _v_apt_cache, "dpkg": _v_dpkg, "dpkg-query": _v_dpkg_query,
    "snap": _v_snap, "flatpak": _v_flatpak, "pkcon": _v_pkcon, "gsettings": _v_gsettings, "dconf": _v_dconf,
    "which": _v_which, "whereis": _v_which, "echo": _v_echo, "printf": _v_echo, "true": _v_echo, "false": _v_echo,
    "df": _v_df,
    "ls": _con_rutas("lhtrS1FidsXvGgonQpUcuLHk", ("--color", "--group-directories-first", "--sort", "--time-style",
                                                  "--human-readable", "--reverse", "--classify", "--size", "--full-time",
                                                  "--si", "--inode", "--directory", "--file-type", "--indicator-style",
                                                  "--literal", "--quoting-style", "--width", "--format", "--time"),
                     quitar="aAR"),
    "stat": _con_rutas("fLt", ("--format", "--printf", "--terse", "--dereference", "--file-system"), con_valor=("-c",),
                       sin_rutas="nada"),
    "file": _con_rutas("bihLzkNnr", ("--brief", "--mime", "--mime-type", "--mime-encoding", "--dereference",
                                     "--uncompress", "--keep-going", "--no-pad", "--extension"), sin_rutas="nada"),
    "wc": _con_rutas("lwcmL", ("--lines", "--words", "--bytes", "--chars", "--max-line-length", "--total"),
                     tipo="archivo", sin_rutas="nada"),
    "du": _v_du, "tree": _v_tree,
    # (sin -c/--check: con él leería las rutas que lleva escritas DENTRO del archivo, sin pasar por los permisos)
    **{p: _con_rutas("btw", ("--binary", "--tag", "--text", "--quiet", "--status"), tipo="archivo",
                     sin_rutas="nada")
       for p in ("md5sum", "sha1sum", "sha256sum", "sha512sum", "b2sum", "cksum", "sha224sum", "sha384sum")},
    "realpath": _con_rutas("esqLPz", ("--canonicalize-existing", "--strip", "--quiet", "--relative-to"), sin_rutas="nada"),
    "chmod": _v_chmod, "kill": _v_kill, "pkill": lambda r: _v_pkill(r, exacto=True), "killall": _v_pkill,
}


# ================================================================ hacer una orden

_PIDE_CLAVE = re.compile(r"(?i)password|contraseña|contrasenya|authentication (?:is )?required|a terminal is required|"
                         r"no tty present|askpass|interactive authentication|polkit|not authorized|no autorizado")


def _motivo(clave, ctx):
    return _t(clave, ctx)


def _carpeta_de_trabajo(args, nivel, ctx):
    """(Ruta | None, fallo | None). La carpeta del alumno donde se ejecuta: la que diga «carpeta» o la de prácticas."""
    para = "escribir" if nivel else "leer"
    entrada = args.get("carpeta") or ""
    if not entrada:
        p = B.practicas()
        if not p or not os.path.isdir(p):
            return None, None
        entrada = p
    ruta, fallo = B.resolver(entrada, para, ctx)
    if fallo:
        return None, fallo
    if ruta.tipo != "carpeta":
        return None, B.resultado("no_puedo", B.t("no_es_carpeta", B.idioma_de(ctx), vista=ruta.vista),
                                 f"rechazado: {ruta.vista} no es una carpeta.")
    return ruta, None


def _resolver_rutas(c, argv, cwd, ctx, extra=()):
    """Cambia en `argv` cada ruta por la real (pasando por pc_base.resolver: permisos y zonas). (argv, vistas, fallo).
    `extra`: las rutas de la carpeta personal que llevaba una consulta sin que su validador las apuntara."""
    argv = list(argv)
    vistas = []
    for indice, para, tipo in list(c["rutas"]) + list(extra):
        escrito = argv[indice]
        entrada = escrito
        if not (entrada.startswith("~") or os.path.isabs(entrada)):
            if cwd is None:
                return None, None, B.resultado("no_puedo", _t("falta_carpeta", ctx), "rechazado: falta «carpeta».")
            entrada = os.path.join(cwd.real, entrada)
        ruta, fallo = B.resolver(entrada, para, ctx)
        if fallo:
            return None, None, fallo
        if tipo and ruta.tipo != tipo:
            return None, None, B.resultado("no_puedo", B.t("no_es_archivo", B.idioma_de(ctx), vista=ruta.vista),
                                           f"rechazado: {ruta.vista} no es un {tipo}.")
        argv[indice] = ruta.real
        vistas.append(ruta)
    return argv, vistas, None


def _primeras_lineas(ruta, n=15):
    try:
        datos, total = B.leer_bytes(ruta, 4000)
    except B.NoSePuede:
        return ""
    lineas = datos.decode("utf-8", "replace").splitlines()
    return "\n".join(_plano(l, 160) for l in lineas[:n]) + ("\n…" if len(lineas) > n or total > len(datos) else "")


def _texto_que_hace(c, vistas, ctx):
    datos = dict(c.get("datos") or {})
    if c["que"] == "q_servicio":
        datos["accion"] = _t("acc_" + datos.get("accion", "otra"), ctx)
    if c["que"] == "q_ejecutar":
        datos["vista"] = vistas[0].vista if vistas else "?"
    if c["que"] == "q_permisos":
        datos["vistas"] = ", ".join(v.vista for v in vistas) or "?"
    if c["que"] == "q_cerrar":
        datos["nombres"] = ", ".join(f"«{n}»" for n in c.get("_nombres", [])) or "?"
    return _t(c["que"], ctx, **datos)


def _orden(args, ctx):
    texto, c = args["orden"], args["_c"]
    if c["caja"] == "prohibida":
        m = _motivo(c["motivo"], ctx)
        return B.resultado("no_puedo", _t("prohibida", ctx, motivo=m), "prohibida: " + _es(c["motivo"]) + " No se ha ejecutado.")
    if c["caja"] == "otra":
        datos = c.get("datos") or {}
        return B.resultado("no_puedo", _t("otra", ctx, motivo=_t(c["motivo"], ctx, **datos)),
                           "otra-accion: " + _es(c["motivo"], **datos) + " No se ha ejecutado.")
    if not B.programa(c["argv"][0]):
        return B.resultado("no_puedo", _t("no_instalado", ctx, prog=c["argv"][0]),
                           f"no_puedo: «{c['argv'][0]}» no está instalado en este ordenador.")
    nivel = c["nivel"]
    cwd = None
    relativas = any(not (c["argv"][i].startswith("~") or os.path.isabs(c["argv"][i])) for i, _, _ in c["rutas"])
    hace_falta = nivel or (c["carpeta"] and not c["rutas"] and c.get("sin_rutas", "carpeta") == "carpeta")
    if c["carpeta"] and (hace_falta or relativas or args.get("carpeta")):
        cwd, fallo = _carpeta_de_trabajo(args, nivel, ctx)
        if fallo:
            return fallo
        if cwd is None and (hace_falta or relativas):
            return B.resultado("no_puedo", _t("falta_carpeta", ctx), "rechazado: falta «carpeta» (la carpeta donde ejecutarla).")
    argv, vistas, fallo = _resolver_rutas(c, c["argv"], cwd, ctx, extra=c.get("rutas_casa") or ())
    if fallo:
        return fallo
    # lo que añade el programa (siempre visible en la observación)
    if c.get("poner_git"):
        sub_i = next(i for i, a in enumerate(argv) if i > 0 and not a.startswith("-"))
        argv = [argv[0], "--no-pager", "-c", "core.fsmonitor=false"] + argv[1:sub_i + 1] + c.get("poner_sub", []) + argv[sub_i + 1:]
    elif c["poner"]:
        argv = argv[:1] + c["poner"] + argv[1:]
    segundos = args.get("segundos") or c["segundos"]
    lo, hi = SEGUNDOS_TARJETA if nivel else SEGUNDOS_CONSULTA
    segundos = min(hi, max(lo, segundos))
    if nivel:
        if c["que"] == "q_cerrar":
            nombres = c.get("nombres") or []
            for pid in c.get("pids") or []:
                n = pc_sistema.nombre_proceso(pid)
                if not n:
                    return B.resultado("no_puedo", _t("prohibida", ctx, motivo=_t("m_patron", ctx)),
                                       f"rechazado: no hay ningún proceso con el número {pid}.")
                nombres.append(n)
            if any(B.nombres_programa(n) & _VITALES for n in nombres):
                return B.resultado("no_puedo", _t("prohibida", ctx, motivo=_t("m_vital", ctx)), "prohibida: " + _es("m_vital"))
            c["_nombres"] = nombres
        huella = _huella("orden", {"argv": argv, "cwd": cwd.real if cwd else ""}, ctx)
        if not _gastar_si(huella, ctx):
            que = _texto_que_hace(c, vistas, ctx)
            detalle = [_t("t_carpeta", ctx, vista=cwd.vista)] if cwd else []
            if c.get("guion") and vistas:
                lineas = _primeras_lineas(vistas[0])
                if lineas:
                    detalle += [_t("t_guion", ctx, vista=vistas[0].vista), lineas]
            aviso = _t("t_aviso_peligro", ctx, motivo=c["peligro"]) if c["peligro"] else ""
            return _tarjeta("orden", huella, nivel, _t("t_orden", ctx), que, ctx, detalle, aviso, orden=texto)
    r = B.ejecutar(argv, segundos, cwd, ctx, escritorio=c["escritorio"], max_salida=262144)
    return _resultado_orden(texto, argv, r, nivel, segundos, ctx)


def _resultado_orden(texto, argv, r, nivel, segundos, ctx):
    corta = _plano(texto, 120)
    if r["rechazo"]:
        return B.resultado("no_puedo", _t("rechazada", ctx, motivo=r["rechazo"]), "rechazado: " + r["rechazo"])
    if r["no_encontrado"]:
        return B.resultado("no_puedo", _t("no_instalado", ctx, prog=argv[0]), f"no_puedo: «{argv[0]}» no está instalado.")
    if r["parado"]:
        return B.resultado("fallo", _t("parado", ctx), f"parado: el alumno ha pulsado Parar; «{corta}» se ha cortado.")
    salida = (r["salida"] or "") + (("\n" + r["errores"]) if r["errores"] else "")
    if r["agotado"]:
        return B.resultado("fallo", _t("agotada", ctx, orden=corta, s=int(segundos)),
                           B.obs(f"orden «{corta}» (agotada a los {int(segundos)} s; cortada)", salida[-2000:],
                                 origen="salida de la orden", ctx=ctx))
    if r["codigo"] != 0 and _PIDE_CLAVE.search(r["errores"] or ""):
        return B.resultado("necesita_alumno", _t("pide_clave", ctx, orden=corta),
                           f"necesita_alumno: «{corta}» pide una contraseña; la escribe el alumno en su terminal. No se ha hecho.")
    texto_alumno = _t("hecha", ctx, orden=corta, codigo=r["codigo"]) + "\n" + (_para_alumno(salida) or _t("sin_salida", ctx))
    puesto = " ".join(argv[1:])
    primera = (f"orden en tu PC «{corta}» (código {r['codigo']}, {r['segundos']} s"
               + (", salida cortada" if r["cortada"] else "") + ")")
    notas = [f"ejecutado de verdad: {os.path.basename(argv[0])} {B.limpiar(puesto, 300, lineas=False)}"] if puesto else []
    # «hecho» y comprobado solo con código 0. Una consulta que acaba con 1 a 125 (grep sin nada, «is-active» que dice
    # que no…) ha contestado: «hecho» pero sin comprobar. 126 y más (no se pudo lanzar, señal) es un fallo.
    if r["codigo"] == 0:
        estado, comprobado = "hecho", True
    elif not nivel and 0 < (r["codigo"] or 0) < 126:
        estado, comprobado = "hecho", False
        notas.append(f"COMPROBADO: no; la orden ha acabado con el código {r['codigo']} (no 0): mira su salida.")
    else:
        estado, comprobado = "fallo", False
    o = B.obs(primera, salida or "(sin salida)", origen="salida de la orden", notas=notas, ctx=ctx)
    return B.resultado(estado, texto_alumno, o, comprobado=comprobado)


# ================================================================ instalar y desinstalar

_NOMBRE_PAQUETE = re.compile(r"^[a-z0-9][a-z0-9+.-]{0,99}$")
_ID_FLATPAK = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*(?:\.[A-Za-z0-9_-]+){2,}$")
_PROTEGIDOS = {"sudo", "systemd", "apt", "dpkg", "libc6", "bash", "dash", "coreutils", "util-linux", "login", "passwd",
               "python3", "python3-minimal", "python3-gi", "gir1.2-atspi-2.0", "gir1.2-glib-2.0", "policykit-1", "pkexec",
               "polkitd", "packagekit", "gnome-shell", "gdm3", "xorg", "xwayland", "network-manager", "netplan.io",
               "ubuntu-desktop", "ubuntu-desktop-minimal", "ubuntu-minimal", "ubuntu-standard", "linux-generic",
               "grub-common", "grub-pc", "grub-efi-amd64", "grub-efi-amd64-signed", "shim-signed", "init", "systemd-sysv",
               "snapd", "flatpak", "openssh-server", "libgtk-3-0", "libgtk-4-1", "mutter", "gnome-session", "dbus",
               "dbus-daemon", "udev", "base-files", "base-passwd", "perl-base", "tar", "gzip", "findutils", "grep",
               "sed", "mount", "e2fsprogs", "kmod", "libpam-modules", "poppler-utils", "scripts-asix", "core", "core20",
               "core22", "core24", "snapd-desktop-integration", "gtk-common-themes", "bare", "gnome-42-2204"}
_PROTEGIDOS_PREFIJO = ("linux-image", "linux-modules", "linux-headers", "linux-firmware", "libc", "libsystemd", "systemd-",
                       "gnome-shell", "gir1.2-", "python3-")


def _protegido(nombre):
    return nombre in _PROTEGIDOS or nombre.startswith(_PROTEGIDOS_PREFIJO)


def _apt_info(nombre, ctx):
    """{"existe", "instalado", "version", "desc", "bajar", "disco", "extra": [...]} de apt (sin tocar nada)."""
    info = {"existe": False, "instalado": False, "version": "", "desc": "", "bajar": None, "disco": None, "extra": []}
    if B.programa("dpkg-query"):
        r = B.ejecutar(["dpkg-query", "-W", "-f=${db:Status-Abbrev}|${Version}\n", nombre], 10, ctx=ctx)
        if r["ok"] and r["salida"].startswith("ii"):
            info.update(existe=True, instalado=True, version=r["salida"].split("|", 1)[1].strip()[:40])
    if B.programa("apt-cache"):
        r = B.ejecutar(["apt-cache", "show", "--no-all-versions", nombre], 20, ctx=ctx)
        if r["ok"] and r["salida"].strip():
            info["existe"] = True
            for linea in r["salida"].splitlines():
                k, _, v = linea.partition(":")
                v = v.strip()
                if k == "Version" and not info["version"]:
                    info["version"] = v[:40]
                elif k == "Installed-Size" and v.isdigit():
                    info["disco"] = int(v) * 1024
                elif k == "Size" and v.isdigit():
                    info["bajar"] = int(v)
                elif k.startswith("Description") and not info["desc"]:
                    info["desc"] = v
    return info


def _apt_simular(accion, nombre, ctx):
    """Los paquetes que se instalarían o quitarían de verdad (apt-get -s, que no cambia nada)."""
    if not B.programa("apt-get"):
        return None
    r = B.ejecutar(["apt-get", "-s", "-q", accion, nombre], 60, ctx=ctx, max_salida=262144)
    if not r["ok"]:
        return None
    marca = "Inst " if accion == "install" else "Remv "
    return [l[len(marca):].split()[0] for l in r["salida"].splitlines() if l.startswith(marca)]


def _snap_info(nombre, ctx):
    info = {"existe": False, "instalado": False, "version": "", "desc": "", "bajar": None, "disco": None, "extra": [],
            "clasico": False}
    if not B.programa("snap") or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", nombre):
        return info
    r = B.ejecutar(["snap", "info", nombre], 30, ctx=ctx)
    if not r["ok"]:
        return info
    info["existe"] = True
    for linea in r["salida"].splitlines():
        k, _, v = linea.partition(":")
        k, v = k.strip(), v.strip()
        if k == "summary" and not info["desc"]:
            info["desc"] = v
        elif k == "installed" and v:
            info["instalado"] = True
        elif k == "latest/stable" and v and v not in ("–", "-", "^"):
            p = v.split()
            info["version"] = p[0][:40]
            m = re.search(r"(\d+(?:\.\d+)?)(kB|MB|GB)", v)
            if m:
                info["bajar"] = int(float(m.group(1)) * {"kB": 1000, "MB": 1000 ** 2, "GB": 1000 ** 3}[m.group(2)])
            info["clasico"] = "classic" in v
    return info


def _flatpak_info(ident, ctx):
    info = {"existe": False, "instalado": False, "version": "", "desc": "", "bajar": None, "disco": None, "extra": []}
    if not B.programa("flatpak") or not _ID_FLATPAK.match(ident):
        return info
    r = B.ejecutar(["flatpak", "info", "--user", ident], 15, ctx=ctx)
    if r["ok"]:
        info.update(existe=True, instalado=True)
        return info
    r = B.ejecutar(["flatpak", "search", "--columns=application,name,description,version", ident], 30, ctx=ctx)
    for linea in r["salida"].splitlines() if r["ok"] else ():
        p = [x.strip() for x in linea.split("\t")]
        if p and p[0] == ident:
            info.update(existe=True, desc=" · ".join(x for x in p[1:3] if x), version=(p[3] if len(p) > 3 else "")[:40])
            break
    return info


def _elegir_fuente(nombre, fuente, ctx):
    """(fuente, info) de donde está el programa ("apt" | "snap" | "flatpak"), o (None, info vacía)."""
    if fuente == "flatpak" or (fuente == "auto" and _ID_FLATPAK.match(nombre)):
        return "flatpak", _flatpak_info(nombre, ctx)
    orden = [fuente] if fuente in ("apt", "snap") else ["apt", "snap"]
    vacia = None
    for f in orden:
        info = _apt_info(nombre, ctx) if f == "apt" else _snap_info(nombre, ctx)
        if info["existe"]:
            return f, info
        vacia = vacia or info
    return None, vacia or {"existe": False, "instalado": False}


def _orden_manual(accion, fuente, nombre):
    if fuente == "snap":
        return f"sudo snap {'install' if accion == 'instalar' else 'remove'} {nombre}"
    if fuente == "flatpak":
        return f"flatpak {'install --user flathub' if accion == 'instalar' else 'uninstall --user'} {nombre}"
    return f"sudo apt {'install' if accion == 'instalar' else 'remove'} {nombre}"


def _via(accion, fuente, nombre):
    """(args, admin) para lanzar la instalación con el cuadro del sistema, o (None, lo_que_falta)."""
    if fuente == "apt":
        if B.programa("pkcon"):
            return ["pkcon", "-y", "-p", "install" if accion == "instalar" else "remove", nombre], False
        if B.programa("pkexec") and B.programa("apt-get"):
            return ["pkexec", "apt-get", "install" if accion == "instalar" else "remove", "-y", nombre], True
        return None, "pkcon / pkexec"
    if fuente == "snap":
        # snap sin terminal no puede pedir la contraseña: con pkexec sale el cuadro del sistema
        if B.programa("snap") and B.programa("pkexec"):
            return ["pkexec", "snap", "install" if accion == "instalar" else "remove", nombre], True
        if B.programa("snap"):
            return ["snap", "install" if accion == "instalar" else "remove", nombre], False
        return None, "snap"
    if B.programa("flatpak"):
        if accion == "instalar":
            return ["flatpak", "install", "--user", "-y", "--noninteractive", "flathub", nombre], False
        return ["flatpak", "uninstall", "--user", "-y", "--noninteractive", nombre], False
    return None, "flatpak"


def _comprobar(fuente, nombre, ctx):
    """¿Está instalado ahora? (se mira de nuevo, no se fía de lo que dijo la instalación)."""
    if fuente == "apt":
        r = B.ejecutar(["dpkg-query", "-W", "-f=${db:Status-Abbrev}\n", nombre], 10, ctx=ctx)
        return r["ok"] and r["salida"].startswith("ii")
    if fuente == "snap":
        r = B.ejecutar(["snap", "list", nombre], 15, ctx=ctx)
        return r["ok"]
    r = B.ejecutar(["flatpak", "info", "--user", nombre], 15, ctx=ctx)
    return r["ok"]


def _paquetes(args, ctx, accion):
    nombre, fuente_pedida = args["nombre"], args["fuente"]
    fuente, info = _elegir_fuente(nombre, fuente_pedida, ctx)
    if B._parado(ctx):
        return B.resultado("fallo", _t("parado", ctx), "parado: el alumno ha pulsado Parar.")
    if accion == "desinstalar":
        if _protegido(nombre):
            return B.resultado("no_puedo", _t("d_protegido", ctx, nombre=nombre), f"prohibida: «{nombre}» es una pieza del sistema.")
        if not fuente or not info.get("instalado"):
            return B.resultado("ya_estaba", _t("d_ya", ctx, nombre=nombre), f"desinstalar {nombre} (ya estaba): no está instalado.",
                               comprobado=bool(fuente))
    else:
        if not fuente:
            return B.resultado("no_puedo", _t("i_no_existe", ctx, nombre=nombre), f"no_puedo: no hay ningún paquete «{nombre}».")
        if info.get("instalado"):
            return B.resultado("ya_estaba", _t("i_ya", ctx, nombre=nombre), f"instalar {nombre} (ya estaba): ya está instalado.",
                               comprobado=True)
        if fuente == "snap" and info.get("clasico"):
            return B.resultado("necesita_alumno", _t("i_clasico", ctx, nombre=nombre),
                               f"necesita_alumno: el snap «{nombre}» pide confinamiento classic; lo instala el alumno.")
    via, falta = _via(accion, fuente, nombre)
    if via is None:
        orden_manual = _orden_manual(accion, fuente, nombre)
        return B.resultado("necesita_alumno", _t("i_sin_via", ctx, falta=falta, orden=orden_manual),
                           f"necesita_alumno: no hay {falta}; el alumno lo lanza él: «{orden_manual}».")
    admin = falta is True
    extra = []
    if fuente == "apt":
        lista = _apt_simular("install" if accion == "instalar" else "remove", nombre, ctx)
        extra = [p for p in (lista or []) if p != nombre]
        if accion == "desinstalar" and any(_protegido(p) for p in extra):
            return B.resultado("no_puedo", _t("d_protegido", ctx, nombre=next(p for p in extra if _protegido(p))),
                               "prohibida: quitarlo se llevaría una pieza del sistema.")
        if accion == "desinstalar" and len(extra) > 10:
            return B.resultado("no_puedo", _t("d_demasiado", ctx, nombre=nombre, n=len(extra)),
                               f"prohibida: quitar «{nombre}» se llevaría {len(extra)} paquetes más.")
    huella = _huella(accion, {"nombre": nombre, "fuente": fuente, "via": via, "extra": extra}, ctx)
    if not _gastar_si(huella, ctx):
        fuente_txt = _t("i_fuente_" + fuente, ctx)
        if info.get("bajar") or info.get("disco"):
            tam = _t("i_tamano", ctx, bajar=pc_sistema._tam(info.get("bajar") or 0, ctx),
                     disco=pc_sistema._tam(info.get("disco") or 0, ctx))
        else:
            tam = _t("i_tamano_no", ctx)
        detalle = [f"{nombre}" + (f" {info['version']}" if info.get("version") else "") + f" · {tam} · {fuente_txt}"]
        if info.get("desc") and accion == "instalar":
            detalle.append(_t("i_desc", ctx, desc=_plano(B.limpiar(info["desc"], 200, lineas=False), 200)))
        if extra:
            detalle.append(_t("i_extra" if accion == "instalar" else "d_extra", ctx, n=len(extra),
                              lista=", ".join(extra[:10]) + (" …" if len(extra) > 10 else "")))
        if accion == "desinstalar":
            detalle.append(_t("d_aviso", ctx))
        aviso = _t("i_sin_clave", ctx) if fuente == "flatpak" else _t("i_clave", ctx)
        titulo = _t("i_titulo" if accion == "instalar" else "d_titulo", ctx, nombre=nombre)
        return _tarjeta(accion, huella, 2, titulo, titulo, ctx, detalle, aviso, nombre=nombre, fuente=fuente,
                        admin=fuente != "flatpak")
    r = B.ejecutar(via, OPS[accion]["segundos"], None, ctx, escritorio=True, admin=admin, max_salida=131072)
    orden_manual = _orden_manual(accion, fuente, nombre)
    if r["parado"]:
        return B.resultado("fallo", _t("parado", ctx), f"parado: la instalación de «{nombre}» se ha cortado; mira si ha quedado.")
    if r["rechazo"]:
        return B.resultado("no_puedo", _t("rechazada", ctx, motivo=r["rechazo"]), "rechazado: " + r["rechazo"])
    quedo = _comprobar(fuente, nombre, ctx)
    bien = quedo if accion == "instalar" else not quedo
    if bien:
        texto = _t("i_hecho" if accion == "instalar" else "d_hecho", ctx, nombre=nombre)
        if accion == "instalar":
            texto += " " + _t("i_deshacer", ctx, nombre=nombre)
        return B.resultado("hecho", texto, f"{accion} {nombre} (ok, comprobado) con {fuente}.", comprobado=True)
    errores = (r["errores"] or "") + "\n" + (r["salida"] or "")
    if via[0] == "pkexec" and r["codigo"] == 126 or re.search(r"(?i)not authori[sz]ed|no autorizado|cancel", errores):
        return B.resultado("necesita_alumno", _t("i_cancelado", ctx),
                           f"necesita_alumno: el cuadro del sistema se ha cancelado o no hay permiso ({accion} {nombre}).")
    if (via[0] == "pkexec" and r["codigo"] == 127
            or re.search(r"(?i)no (?:authentication )?agent|agente|access denied|try with sudo|acceso denegado", errores)):
        return B.resultado("necesita_alumno", _t("i_sin_cuadro", ctx, orden=orden_manual),
                           f"necesita_alumno: no ha salido el cuadro del sistema; el alumno lanza «{orden_manual}».")
    if fuente == "snap" and "classic" in errores:
        return B.resultado("necesita_alumno", _t("i_clasico", ctx, nombre=nombre),
                           f"necesita_alumno: el snap «{nombre}» pide classic.")
    error = _plano(B.limpiar(errores.strip()[-300:], 300, lineas=False), 300) or "?"
    return B.resultado("fallo", _t("i_fallo", ctx, nombre=nombre, error=error),
                       B.obs(f"{accion} {nombre} (fallo: no ha quedado como debía; código {r['codigo']})", errores[-800:],
                             origen="lo que dice el sistema", ctx=ctx), comprobado=True)


# ================================================================ descargar

_TLD_PRIVADOS = {"local", "localhost", "internal", "lan", "home", "localdomain", "arpa", "test", "invalid", "intranet",
                 "corp", "private", "home.arpa"}


def ip_publica(ip):
    """¿Esa IP es de internet (ni privada, ni de este ordenador, ni de enlace local, ni reservada)?"""
    try:
        d = ipaddress.ip_address(str(ip).split("%")[0])
    except ValueError:
        return False
    if isinstance(d, ipaddress.IPv6Address) and d.ipv4_mapped:
        d = d.ipv4_mapped
    return bool(d.is_global) and not d.is_multicast


def ips_publicas(infos):
    """De lo que da socket.getaddrinfo, las IP; None si ALGUNA no es pública (contra el «DNS que cambia»)."""
    ips = []
    for info in infos or ():
        try:
            ip = info[4][0]
        except (IndexError, TypeError):
            return None
        if not ip_publica(ip):
            return None
        if ip not in ips:
            ips.append(ip)
    return ips or None


def url_valida(url):
    """(url limpia, sitio, None) o (None, None, clave del motivo). Solo https, sin usuario ni contraseña, nunca a una IP
    privada ni a un nombre de red local."""
    s = str(url or "").strip()
    if not s or len(s) > 2000 or any(c.isspace() or ord(c) < 32 for c in s):
        return None, None, "g_rara"
    try:
        p = urllib.parse.urlsplit(s)
    except ValueError:
        return None, None, "g_rara"
    if p.scheme.lower() != "https":
        return None, None, "g_http" if p.scheme.lower() in ("http", "ftp", "") else "g_rara"
    if "@" in p.netloc:
        return None, None, "g_usuario"
    try:
        sitio = (p.hostname or "").lower()
        puerto = p.port
    except ValueError:
        return None, None, "g_rara"
    if not sitio:
        return None, None, "g_rara"
    if sitio.rstrip(".") in ("localhost", "localhost.localdomain") or sitio.rstrip(".").endswith(".localhost"):
        return None, None, "g_privada"
    try:
        ipaddress.ip_address(sitio)
        if not ip_publica(sitio):
            return None, None, "g_privada"
    except ValueError:
        if not pc_sistema._NOMBRE_SITIO.match(sitio) or "." not in sitio.strip("."):
            return None, None, "g_rara"
        tld = sitio.rstrip(".").rsplit(".", 1)[-1]
        if sitio in ("localhost",) or tld in _TLD_PRIVADOS or sitio.endswith(".home.arpa"):
            return None, None, "g_privada"
    netloc = (f"[{sitio}]" if ":" in sitio else sitio) + (f":{puerto}" if puerto else "")
    limpia = urllib.parse.urlunsplit(("https", netloc, p.path or "/", p.query, ""))
    return limpia, sitio, None


class _Respuesta:
    """Lo que devuelve RED.pedir: estado, cabeceras (en minúsculas), leer(n) por trozos y cerrar()."""

    def __init__(self, estado, cabeceras, leer, cerrar):
        self.estado, self.cabeceras, self._leer, self._cerrar = estado, cabeceras, leer, cerrar

    def leer(self, n=65536):
        return self._leer(n)

    def cerrar(self):
        try:
            self._cerrar()
        except Exception:  # noqa: BLE001
            pass


class ErrorRed(Exception):
    """No se ha podido hablar con el sitio (sin red, nombre que no existe, certificado malo, IP privada…)."""


class _RedReal:
    """La red DE VERDAD (solo https, con el certificado comprobado). Bajo las pruebas, revienta. No sigue redirecciones
    (eso lo hace `_seguir`, que vuelve a mirar cada dirección). Se conecta a la IP que ha comprobado ella misma (así un
    nombre no puede cambiar a una IP privada entre mirar y conectar). (No probada en un ordenador real por quien la
    escribió: ver el guion de prueba real.)"""

    def pedir(self, url, metodo="GET", cabeceras=None, segundos=20):
        B.cerrojo("la red (descargar)")
        import http.client
        p = urllib.parse.urlsplit(url)
        sitio, puerto = p.hostname, p.port or 443
        try:
            ips = ips_publicas(socket.getaddrinfo(sitio, puerto, type=socket.SOCK_STREAM))
        except OSError as e:
            raise ErrorRed("el nombre no existe") from e
        if not ips:
            raise ErrorRed("la dirección es de una red privada")
        contexto = ssl.create_default_context()

        class _Conexion(http.client.HTTPSConnection):
            def connect(self):
                sock = socket.create_connection((ips[0], puerto), segundos)
                self.sock = contexto.wrap_socket(sock, server_hostname=sitio)

        con = _Conexion(sitio, puerto, timeout=segundos, context=contexto)
        ruta = urllib.parse.urlunsplit(("", "", p.path or "/", p.query, ""))
        try:
            con.request(metodo, ruta, headers={"User-Agent": "scripts-asix", "Accept-Encoding": "identity",
                                               **(cabeceras or {})})
            resp = con.getresponse()
        except (OSError, http.client.HTTPException, ssl.SSLError) as e:
            con.close()
            raise ErrorRed(type(e).__name__) from e
        cab = {k.lower(): v for k, v in resp.getheaders()}

        def cerrar():
            resp.close()
            con.close()
        return _Respuesta(resp.status, cab, resp.read, cerrar)


RED = _RedReal()


def _seguir(url, metodo, ctx, cabeceras=None):
    """Pide `url` siguiendo como mucho 5 redirecciones, comprobando cada una (https y nada privado).
    (respuesta, url_final, None) o (None, None, resultado de fallo)."""
    actual = url
    for _ in range(MAX_REDIRECCIONES + 1):
        if B._parado(ctx):
            return None, None, B.resultado("fallo", _t("parado", ctx), "parado: el alumno ha pulsado Parar.")
        try:
            resp = RED.pedir(actual, metodo, cabeceras)
        except ErrorRed as e:
            return None, None, B.resultado("fallo", _t("g_red", ctx, error=_plano(str(e), 80)),
                                           f"fallo: no se ha podido hablar con el sitio ({_plano(str(e), 80)}).")
        if resp.estado in (301, 302, 303, 307, 308):
            destino = resp.cabeceras.get("location", "")
            resp.cerrar()
            nueva, _, motivo = url_valida(urllib.parse.urljoin(actual, destino))
            if motivo:
                return None, None, B.resultado("no_puedo", _t("g_redir_mala", ctx, motivo=_t(motivo, ctx)),
                                               "rechazado: redirige a una dirección no segura (" + _es(motivo) + ")")
            actual = nueva
            continue
        return resp, actual, None
    return None, None, B.resultado("no_puedo", _t("g_muchas", ctx), "rechazado: demasiadas redirecciones.")


def _mirar_descarga(url, ctx):
    """Lo que dice el sitio antes de bajar nada: {"url_final", "sitio_final", "bytes" | None, "tipo", "nombre"}."""
    resp, final, fallo = _seguir(url, "HEAD", ctx)
    if fallo:
        return None, fallo
    if resp.estado in (403, 405, 501):
        resp.cerrar()
        resp, final, fallo = _seguir(url, "GET", ctx, {"Range": "bytes=0-0"})
        if fallo:
            return None, fallo
    try:
        if resp.estado >= 400:
            return None, B.resultado("no_puedo", _t("g_responde", ctx, codigo=resp.estado), f"no_puedo: el sitio responde {resp.estado}.")
        bytes_ = None
        rango = resp.cabeceras.get("content-range", "")
        m = re.search(r"/(\d+)\s*$", rango)
        if resp.estado == 206 and m:
            bytes_ = int(m.group(1))
        elif str(resp.cabeceras.get("content-length", "")).isdigit() and resp.estado == 200:
            bytes_ = int(resp.cabeceras["content-length"])
        nombre = ""
        m = re.search(r"""filename\*?=(?:UTF-8'')?"?([^";]+)"?""", resp.cabeceras.get("content-disposition", ""), re.I)
        if m:
            nombre = urllib.parse.unquote(m.group(1))
        tipo = _plano(resp.cabeceras.get("content-type", "").split(";")[0], 60)
    finally:
        resp.cerrar()
    return {"url_final": final, "sitio_final": urllib.parse.urlsplit(final).hostname or "", "bytes": bytes_, "tipo": tipo,
            "nombre": nombre}, None


def _nombre_limpio(nombre):
    """Un nombre de archivo seguro (sin rutas, ni ocultos, ni nombres de claves), o "" si no queda nada."""
    n = os.path.basename(str(nombre or "").replace("\\", "/"))
    n = re.sub(r"[^\w .,()+=@-]", "_", n).strip(" .-_")[:120]
    if not n or B.nombre_valido(n):
        return ""
    return n


def _nombre_libre(carpeta, nombre):
    if not os.path.lexists(os.path.join(carpeta, nombre)):
        return nombre
    raiz, ext = os.path.splitext(nombre)
    if raiz.lower().endswith(".tar"):
        raiz, ext = raiz[:-4], ".tar" + ext
    for n in range(2, 100):
        prueba = f"{raiz} ({n}){ext}"
        if not os.path.lexists(os.path.join(carpeta, prueba)):
            return prueba
    return ""


def _libre(real):
    """Bytes libres en el disco de esa carpeta (las pruebas lo cambian)."""
    st = os.statvfs(real)
    return st.f_bavail * st.f_frsize


def _escribir_descarga(ruta, resp, esperados, tope, ctx):
    """Escribe lo que llega en un temporal de la carpeta de destino (sin seguir enlaces, 0644, nunca ejecutable) y, si
    llega entero, lo pone en su sitio sin pisar nada. Devuelve (sha256, bytes, pasos). Lanza NoSePuede.
    Usa las piezas internas de escritura de pc_base (_abrir_padre, _temporal, _renombrar_sin_pisar): pc_base no tiene
    todavía una escritura por trozos pública."""
    fd = B._abrir_padre(ruta)
    try:
        tmp, tfd = B._temporal(fd, ruta.nombre, 0o644)
        h, n = hashlib.sha256(), 0
        try:
            os.fchmod(tfd, 0o644)
            while True:
                if B._parado(ctx):
                    raise B.NoSePuede("parado", estado="fallo")
                b = resp.leer(65536)
                if not b:
                    break
                n += len(b)
                if n > tope:
                    raise B.NoSePuede("g_mas", estado="fallo", tabla=TEXTOS)
                h.update(b)
                while b:
                    b = b[os.write(tfd, b):]
            if esperados is not None and n != esperados:
                raise B.NoSePuede("g_menos", estado="fallo", tabla=TEXTOS)
            os.fsync(tfd)
            os.close(tfd)
            tfd = None
            try:
                B._renombrar_sin_pisar(fd, tmp, fd, ruta.nombre)
            except FileExistsError as e:
                raise B.NoSePuede("ya_existe", vista=ruta.vista) from e
        except BaseException:
            if tfd is not None:
                os.close(tfd)
            try:
                os.unlink(tmp, dir_fd=fd)
            except OSError:
                pass
            raise
        st = os.stat(ruta.nombre, dir_fd=fd, follow_symlinks=False)
        return h.hexdigest(), n, [{"tipo": "creado", "real": ruta.real, "carpeta": False, "bytes": st.st_size,
                                   "mtime": st.st_mtime_ns}]
    finally:
        os.close(fd)


def _descargar(args, ctx):
    url, sitio = args["url"], args["sitio"]
    base = B.carpeta_conocida("descargas")
    if not base:
        return B.resultado("no_puedo", _t("falta_carpeta", ctx), "no_puedo: no encuentro la carpeta de descargas.")
    carpeta, fallo = B.resolver(base, "escribir", ctx)
    if fallo:
        return fallo
    if carpeta.tipo != "carpeta":
        return B.resultado("no_puedo", B.t("no_es_carpeta", B.idioma_de(ctx), vista=carpeta.vista), "rechazado: no hay carpeta de descargas.")
    info, fallo = _mirar_descarga(url, ctx)
    if fallo:
        return fallo
    tam = info["bytes"]
    if tam is not None and tam > TOPE_DESCARGA:
        return B.resultado("no_puedo", _t("g_grande", ctx, tam=pc_sistema._tam(tam, ctx)), "no_puedo: ocupa más de 4 GB.")
    tope = tam if tam is not None else TOPE_SIN_TAMANO
    if _libre(carpeta.real) < tope + MARGEN_DISCO:
        return B.resultado("no_puedo", _t("g_sin_sitio", ctx, tam=pc_sistema._tam(tope, ctx)), "no_puedo: no cabe en el disco.")
    nombre = (args["nombre"] or _nombre_limpio(info["nombre"])
              or _nombre_limpio(urllib.parse.unquote(urllib.parse.urlsplit(info["url_final"]).path))
              or "descarga")
    nombre = _nombre_libre(carpeta.real, nombre)
    if not nombre:
        return B.resultado("no_puedo", B.t("ya_existe", B.idioma_de(ctx), vista=carpeta.vista), "no_puedo: no hay nombre libre.")
    datos_tarjeta = {"url": url, "final": info["url_final"], "bytes": tam, "nombre": nombre, "carpeta": carpeta.real}
    huella = _huella("descargar", datos_tarjeta, ctx)
    vista_destino = carpeta.vista.rstrip("/") + "/" + nombre
    if not _gastar_si(huella, ctx):
        tam_txt = pc_sistema._tam(tam, ctx) if tam is not None else _t("g_tam_no", ctx, tope=pc_sistema._tam(TOPE_SIN_TAMANO, ctx))
        detalle = [_t("g_linea", ctx, nombre=nombre, tam=tam_txt, sitio=sitio)]
        if info["sitio_final"] and info["sitio_final"] != sitio:
            detalle.append(_t("g_redirige", ctx, sitio=info["sitio_final"]))
        if info["tipo"]:
            detalle.append(info["tipo"])
        detalle.append(_t("g_donde", ctx, vista=carpeta.vista))
        return _tarjeta("descargar", huella, 2, _t("g_titulo", ctx), detalle[0], ctx, detalle, _t("g_aviso", ctx),
                        sitio=sitio, bytes=tam, nombre=nombre)
    ruta, fallo = B.hijo(carpeta, nombre, "escribir", ctx)
    if fallo:
        return fallo
    if ruta.existe:
        return B.resultado("no_puedo", B.t("ya_existe", B.idioma_de(ctx), vista=ruta.vista), "no_puedo: ya existe.")
    resp, final, fallo = _seguir(url, "GET", ctx)
    if fallo:
        return fallo
    try:
        if resp.estado != 200:
            return B.resultado("no_puedo", _t("g_responde", ctx, codigo=resp.estado), f"no_puedo: el sitio responde {resp.estado}.")
        largo = resp.cabeceras.get("content-length", "")
        # (el sitio final tiene que ser el mismo; la dirección exacta puede cambiar: muchas descargas llevan una firma)
        mismo = (urllib.parse.urlsplit(final).hostname or "") == info["sitio_final"]
        if not mismo or (tam is not None and str(largo).isdigit() and int(largo) != tam):
            return B.resultado("fallo", _t("g_cambio", ctx), "fallo: el archivo ha cambiado desde la tarjeta; no se ha guardado nada.")
        sha, n, pasos = _escribir_descarga(ruta, resp, tam, tope, ctx)
    finally:
        resp.cerrar()
    id_diario = B.apuntar(ctx, "descargar", f"Descargar {nombre} de {sitio} en {carpeta.vista}", pasos)
    return B.resultado("hecho", _t("g_hecho", ctx, nombre=nombre, tam=pc_sistema._tam(n, ctx), vista=vista_destino, sha=sha),
                       B.obs(f"descargar (ok, comprobado): {vista_destino}, {n} bytes, de {sitio}; no se ha abierto ni ejecutado",
                             notas=[f"SHA-256 {sha}"], ctx=ctx),
                       comprobado=True, deshacer=id_diario)


# ================================================================ ajustes del escritorio (lista cerrada)

# clave -> (esquema, clave de gsettings, tipo, valores/rango, (nombre es, ca, en))
AJUSTES = {
    "tema_oscuro": ("org.gnome.desktop.interface", "color-scheme", "si_no", ("'prefer-dark'", "'default'"),
                    ("Tema oscuro", "Tema fosc", "Dark theme")),
    "tamano_letra": ("org.gnome.desktop.interface", "text-scaling-factor", "real", (0.75, 2.0),
                     ("Tamaño de la letra", "Mida de la lletra", "Text size")),
    "luz_nocturna": ("org.gnome.settings-daemon.plugins.color", "night-light-enabled", "bool", None,
                     ("Luz nocturna", "Llum nocturna", "Night light")),
    "segundos_reloj": ("org.gnome.desktop.interface", "clock-show-seconds", "bool", None,
                       ("Segundos en el reloj", "Segons al rellotge", "Seconds in the clock")),
    "formato_24h": ("org.gnome.desktop.interface", "clock-format", "si_no", ("'24h'", "'12h'"),
                    ("Reloj de 24 horas", "Rellotge de 24 hores", "24-hour clock")),
    "porcentaje_bateria": ("org.gnome.desktop.interface", "show-battery-percentage", "bool", None,
                           ("Porcentaje de batería", "Percentatge de bateria", "Battery percentage")),
    "animaciones": ("org.gnome.desktop.interface", "enable-animations", "bool", None,
                    ("Animaciones", "Animacions", "Animations")),
    "tamano_cursor": ("org.gnome.desktop.interface", "cursor-size", "entero", (16, 96),
                      ("Tamaño del puntero", "Mida del punter", "Pointer size")),
    "alto_contraste": ("org.gnome.desktop.a11y.interface", "high-contrast", "bool", None,
                       ("Alto contraste", "Alt contrast", "High contrast")),
    "accesibilidad_apps": ("org.gnome.desktop.interface", "toolkit-accessibility", "bool", None,
                           ("Accesibilidad de las aplicaciones", "Accessibilitat de les aplicacions", "Application accessibility")),
    "sonidos_sistema": ("org.gnome.desktop.sound", "event-sounds", "bool", None,
                        ("Sonidos del sistema", "Sons del sistema", "System sounds")),
}
_SI = {"si", "sí", "yes", "true", "on", "1", "activar", "activa", "activado", "encender", "enciende", "encendido", "s"}
_NO = {"no", "false", "off", "0", "desactivar", "desactiva", "desactivado", "apagar", "apaga", "apagado", "n"}


def _nombre_ajuste(clave, idioma):
    return AJUSTES[clave][4][B.IDIOMAS.index(idioma) if idioma in B.IDIOMAS else 0]


def _valor_gv(clave, valor):
    """El valor pedido como texto de GVariant para gsettings («true», «'prefer-dark'», «1.25», «32»), o None."""
    _, _, tipo, extra, _ = AJUSTES[clave]
    if tipo in ("bool", "si_no"):
        v = valor if isinstance(valor, bool) else (True if str(valor).strip().lower() in _SI else
                                                    False if str(valor).strip().lower() in _NO else None)
        if v is None:
            return None
        return ("true" if v else "false") if tipo == "bool" else extra[0 if v else 1]
    if isinstance(valor, bool):
        return None
    if tipo == "real":
        v = _real(valor, *extra)
        return None if v is None else repr(round(v, 2))
    v = _entero(valor, *extra)
    return None if v is None else str(v)


def _leer_gv(texto):
    s = str(texto or "").strip()
    return re.sub(r"^(?:uint32|int32|double)\s+", "", s)


def _valor_llano(clave, gv, ctx):
    """Cómo se enseña un valor al alumno: «sí», «no», «1,25», «32»."""
    _, _, tipo, extra, _ = AJUSTES[clave]
    gv = _leer_gv(gv)
    if tipo == "bool":
        return _t("si" if gv == "true" else "no", ctx)
    if tipo == "si_no":
        return _t("si" if gv == extra[0] else "no", ctx)
    if tipo == "real":
        try:
            return pc_sistema._num(float(gv), ctx, 2)
        except ValueError:
            return gv
    return gv


def _igual(clave, a, b):
    """¿Dos valores de gsettings son el mismo? (los números reales, por su valor: «1.0» y «1»)."""
    if a is None or b is None:
        return False
    if a == b:
        return True
    if AJUSTES[clave][2] == "real":
        x, y = _real(a, 0, 100), _real(b, 0, 100)
        return x is not None and x == y
    return False


def _gs(args, ctx):
    return B.ejecutar(["gsettings"] + args, 8, ctx=ctx, escritorio=True)


def _ajuste_actual(clave, ctx):
    esquema, k, _, _, _ = AJUSTES[clave]
    r = _gs(["get", esquema, k], ctx)
    if not r["ok"]:
        return None, r
    return _leer_gv(r["salida"]), r


def _sin_gsettings(r, ctx):
    if r["no_encontrado"]:
        return B.resultado("no_puedo", _t("no_instalado", ctx, prog="gsettings"), "no_puedo: falta gsettings.")
    if r["parado"]:
        return B.resultado("fallo", _t("parado", ctx), "parado: el alumno ha pulsado Parar.")
    return B.resultado("no_puedo", _t("a_no_hay", ctx), "no_puedo: ese ajuste no existe en este escritorio.")


def _ver_ajustes(args, ctx):
    if not B.programa("gsettings"):
        return B.resultado("no_puedo", _t("no_instalado", ctx, prog="gsettings"), "no_puedo: falta gsettings.")
    filas, filas_obs = [], []
    for clave in AJUSTES:
        if B._parado(ctx):
            return B.resultado("fallo", _t("parado", ctx), "parado: el alumno ha pulsado Parar.")
        actual, _ = _ajuste_actual(clave, ctx)
        if actual is None:
            continue
        filas.append(f"{_nombre_ajuste(clave, B.idioma_de(ctx))}: {_valor_llano(clave, actual, ctx)}")
        filas_obs.append(f"{clave}: {_valor_llano(clave, actual, 'es')}")
    if not filas:
        return B.resultado("no_puedo", _t("a_no_hay", ctx), "no_puedo: no hay ajustes de la lista en este escritorio.")
    return B.resultado("hecho", _t("a_lista", ctx) + "\n" + "\n".join(filas),
                       B.obs(f"ver_ajustes (ok): {len(filas)} ajustes; se cambian con «ajuste» (clave, valor)",
                             "\n".join(filas_obs), origen="ajustes del escritorio", ctx=ctx), comprobado=True)


def _guardar_cambio(clave, antes, despues):
    with B._CERROJO_DATOS:
        d = B._leer_json("ajustes.json", {})
        n = int(d.get("n", 0)) + 1
        cambios = [c for c in d.get("cambios", []) if isinstance(c, dict)][-199:]
        cambios.append({"id": f"g{n}", "clave": clave, "antes": antes, "despues": despues, "deshecho": False,
                        "cuando": datetime.now().isoformat(timespec="seconds")})
        B._escribir_json("ajustes.json", {"n": n, "cambios": cambios})
    return f"g{n}"


def _ajuste(args, ctx):
    clave, nuevo = args["clave"], args["gv"]
    esquema, k, _, _, _ = AJUSTES[clave]
    nombre = _nombre_ajuste(clave, B.idioma_de(ctx))
    actual, r = _ajuste_actual(clave, ctx)
    if actual is None:
        return _sin_gsettings(r, ctx)
    if _igual(clave, actual, nuevo):
        return B.resultado("ya_estaba", _t("a_ya", ctx, nombre=nombre, valor=_valor_llano(clave, nuevo, ctx)),
                           f"ajuste {clave} (ya estaba en {_valor_llano(clave, nuevo, 'es')}).", comprobado=True)
    huella = _huella("ajuste", {"clave": clave, "antes": actual, "despues": nuevo}, ctx)
    if not _gastar_si(huella, ctx):
        linea = _t("a_linea", ctx, nombre=nombre, antes=_valor_llano(clave, actual, ctx), despues=_valor_llano(clave, nuevo, ctx))
        return _tarjeta("ajuste", huella, 1, _t("a_titulo", ctx), linea, ctx, [linea])
    r = _gs(["set", esquema, k, nuevo], ctx)
    ahora, _ = _ajuste_actual(clave, ctx)
    if not r["ok"] or not _igual(clave, ahora, nuevo):
        return B.resultado("fallo", _t("a_no_cambio", ctx, nombre=nombre, valor=_valor_llano(clave, ahora or actual, ctx)),
                           f"fallo: el ajuste {clave} no ha cambiado.", comprobado=True)
    id_ = _guardar_cambio(clave, actual, ahora)
    return B.resultado("hecho", _t("a_hecho", ctx, nombre=nombre, valor=_valor_llano(clave, ahora, ctx)),
                       f"ajuste {clave} (ok, comprobado): ahora {_valor_llano(clave, ahora, 'es')}; se deshace con {id_}.",
                       comprobado=True, deshacer=id_)


def _deshacer_ajuste(args, ctx):
    id_ = args["id"]
    with B._CERROJO_DATOS:
        d = B._leer_json("ajustes.json", {})
        cambios = [c for c in d.get("cambios", []) if isinstance(c, dict)]
        e = next((c for c in cambios if c.get("id") == id_), None)
        if e is None or e.get("clave") not in AJUSTES:
            return B.resultado("no_puedo", _t("a_no_id", ctx, id=id_), f"rechazado: {id_} no está entre los ajustes cambiados.")
        if e.get("deshecho"):
            return B.resultado("ya_estaba", _t("a_ya_deshecho", ctx), f"{id_}: ya estaba deshecho.")
        clave = e["clave"]
        esquema, k, _, _, _ = AJUSTES[clave]
        nombre = _nombre_ajuste(clave, B.idioma_de(ctx))
        actual, r = _ajuste_actual(clave, ctx)
        if actual is None:
            return _sin_gsettings(r, ctx)
        if actual != e.get("despues"):
            return B.resultado("no_puedo", _t("a_cambiado", ctx, nombre=nombre), f"rechazado: {clave} ha cambiado desde {id_}.")
        antes = e.get("antes")
        if _valor_gv(clave, _valor_llano(clave, antes, "es")) is None and AJUSTES[clave][2] in ("bool", "si_no"):
            return B.resultado("no_puedo", _t("a_no_id", ctx, id=id_), "rechazado: el valor guardado no se entiende.")
        r = _gs(["set", esquema, k, antes], ctx)
        ahora, _ = _ajuste_actual(clave, ctx)
        if not r["ok"] or not _igual(clave, ahora, antes):
            return B.resultado("fallo", _t("a_no_cambio", ctx, nombre=nombre, valor=_valor_llano(clave, ahora or actual, ctx)),
                               f"fallo: {clave} no ha vuelto a como estaba.", comprobado=True)
        e["deshecho"] = True
        B._escribir_json("ajustes.json", {"n": d.get("n", 0), "cambios": cambios})
    return B.resultado("hecho", _t("a_deshecho", ctx, nombre=nombre, valor=_valor_llano(clave, antes, ctx)),
                       f"deshacer_ajuste {id_} (ok, comprobado): {clave} vuelve a {_valor_llano(clave, antes, 'es')}.",
                       comprobado=True)


# ================================================================ la forma común: validar, describir, hacer

@B.validador
def validar(op, args, ctx=None):
    """(args_normalizados, None) o (None, motivo exacto y corto, para el modelo). En «orden», args["nivel"] dice el
    nivel de verdad (0, 1 o 2) y args["caja"] la caja; nada de lo que traiga el modelo cuenta como el sí del alumno."""
    if op not in OPS:
        return None, f"operación desconocida: «{_plano(op, 30)}»; las de órdenes son: " + ", ".join(OPS)
    if args is not None and not isinstance(args, dict):
        return None, "los argumentos tienen que ir como un objeto"
    a = dict(args or {})
    if op == "orden":
        orden = a.get("orden")
        if not isinstance(orden, str) or not orden.strip():
            return None, "«orden» tiene que ser el texto de la orden (una sola, como «ip -br a»)"
        c = clasificar(orden)
        if c["caja"] == "prohibida":          # (ni tarjeta: eso no se hace nunca)
            return None, "prohibida: " + _es(c["motivo"], **(c.get("datos") or {}))
        if c["caja"] == "otra":               # (se hace con otra operación, no como orden)
            return None, "otra operación: " + _es(c["motivo"], **(c.get("datos") or {}))
        carpeta = a.get("carpeta") or ""
        if not isinstance(carpeta, str):
            return None, "«carpeta» tiene que ser una carpeta (como «~/practiques/web» o «c2»)"
        segundos = a.get("segundos")
        if segundos not in (None, ""):
            segundos, motivo = B.numero(segundos, "segundos", 0, 10 ** 9)
            if motivo:
                return None, motivo
            segundos = min(SEGUNDOS_TARJETA[1], max(SEGUNDOS_CONSULTA[0], segundos))    # (luego se acota por nivel)
        else:
            segundos = None
        return {"orden": orden.strip(), "carpeta": carpeta.strip(), "segundos": segundos, "nivel": c["nivel"],
                "caja": c["caja"], "_c": c}, None
    if op in ("instalar", "desinstalar"):
        nombre = str(a.get("nombre", "") or "").strip()
        fuente = str(a.get("fuente", "auto") or "auto").strip().lower()
        fuente = {"apt-get": "apt", "deb": "apt", "sistema": "apt", "flathub": "flatpak", "tienda": "auto"}.get(fuente, fuente)
        if fuente not in ("auto", "apt", "snap", "flatpak"):
            return None, "«fuente» tiene que ser «auto», «apt», «snap» o «flatpak»"
        if not (_NOMBRE_PAQUETE.match(nombre) or (fuente in ("auto", "flatpak") and _ID_FLATPAK.match(nombre))):
            return None, "«nombre» tiene que ser el nombre exacto de un paquete (minúsculas, números, «-», «.», «+»), sin opciones"
        return {"nombre": nombre, "fuente": fuente}, None
    if op == "descargar":
        url, sitio, motivo = url_valida(a.get("url"))
        if motivo:
            return None, "«url»: " + _es(motivo)
        nombre = a.get("nombre") or ""
        if nombre:
            limpio = _nombre_limpio(nombre)
            if not limpio or limpio != str(nombre).strip():
                return None, "«nombre» no vale como nombre de archivo (sin «/», sin empezar por «.», sin nombres de claves)"
            nombre = limpio
        return {"url": url, "sitio": sitio, "nombre": nombre}, None
    if op == "ajuste":
        clave = str(a.get("clave", "") or "").strip().lower()
        if clave not in AJUSTES:
            return None, "«clave» tiene que ser una de: " + ", ".join(AJUSTES)
        if "valor" not in a:
            return None, "falta «valor»"
        gv = _valor_gv(clave, a["valor"])
        if gv is None:
            tipo, extra = AJUSTES[clave][2], AJUSTES[clave][3]
            if tipo in ("bool", "si_no"):
                return None, "«valor» tiene que ser «sí» o «no»"
            return None, f"«valor» tiene que ser un número entre {extra[0]} y {extra[1]}"
        return {"clave": clave, "valor": a["valor"], "gv": gv}, None
    if op == "deshacer_ajuste":
        i = str(a.get("id", "") or "").strip().lower()
        if not re.fullmatch(r"g[1-9][0-9]{0,8}", i):
            return None, "«id» tiene que ser el de un ajuste cambiado (como «g3»)"
        return {"id": i}, None
    return {}, None


def describir(op, args=None, idioma="es"):
    """La frase llana de la tarjeta y del registro (la escribe el programa, nunca el modelo)."""
    a = dict(args or {})
    i = idioma if idioma in B.IDIOMAS else "es"
    if op == "orden":
        return B.t("d_orden", i, tabla=TEXTOS, orden=_plano(a.get("orden", ""), 200))
    if op in ("instalar", "desinstalar"):
        return B.t("d_" + op, i, tabla=TEXTOS, nombre=_plano(a.get("nombre", "?"), 100))
    if op == "descargar":
        return B.t("d_descargar", i, tabla=TEXTOS, sitio=_plano(a.get("sitio") or urllib.parse.urlsplit(str(a.get("url", ""))).hostname or "?", 100))
    if op == "ajuste":
        clave = a.get("clave")
        if clave in AJUSTES:
            gv = a.get("gv") or _valor_gv(clave, a.get("valor"))
            return B.t("d_ajuste", i, tabla=TEXTOS, nombre=_nombre_ajuste(clave, i),
                       valor=_valor_llano(clave, gv, i) if gv else "?")
        return B.t("d_ajuste", i, tabla=TEXTOS, nombre="?", valor="?")
    if op == "deshacer_ajuste":
        return B.t("d_deshacer_ajuste", i, tabla=TEXTOS, id=_plano(a.get("id", "?"), 20))
    if op == "ver_ajustes":
        return B.t("d_ver_ajustes", i, tabla=TEXTOS)
    return B.t("op_mala", i, tabla=TEXTOS, op=_plano(op, 30))


_HACER = {"orden": _orden, "instalar": lambda a, c: _paquetes(a, c, "instalar"),
          "desinstalar": lambda a, c: _paquetes(a, c, "desinstalar"), "descargar": _descargar,
          "ver_ajustes": _ver_ajustes, "ajuste": _ajuste, "deshacer_ajuste": _deshacer_ajuste}


@B.seguro
def hacer(op, args, ctx):
    """Hace la operación. Lo que necesita el sí del alumno devuelve «necesita_permiso» con su tarjeta; con el sí
    (`conceder`), la misma llamada lo hace. Nunca lanza hacia fuera (salvo el cerrojo de pruebas)."""
    args_n, motivo = validar(op, args, ctx)
    if motivo:
        if op not in OPS:
            return B.resultado("no_puedo", _t("op_mala", ctx, op=_plano(op, 30)), "rechazado: " + motivo)
        if op == "orden" and isinstance(args, dict) and isinstance(args.get("orden"), str):
            c = clasificar(args["orden"])
            if c["caja"] in ("prohibida", "otra"):          # (con su texto de siempre, en el idioma del alumno)
                return _orden({"orden": args["orden"].strip(), "_c": c}, ctx)
        return B.rechazado(motivo, ctx)
    if B._parado(ctx):
        return B.resultado("fallo", _t("parado", ctx), "parado: el alumno ha pulsado Parar.")
    return _HACER[op](args_n, ctx)
