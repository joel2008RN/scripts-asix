"""VirtualBox desde fuera: crear y cambiar máquinas con VBoxManage, con una lista CERRADA de operaciones (OPS).

El modelo nunca escribe una orden de VBoxManage: pide una operación («memoria», «red», «instantanea»…) con sus datos y
este módulo monta la orden con sus propias reglas. Solo biblioteca estándar. Las reglas, en corto:
  · Todo pasa por UNA sola función, `_vbox`, la única que llama a VBoxManage. Bajo las pruebas revienta si alguien
    llega a la de verdad (como host.py). A VBoxManage no le llegan las variables de Qt que deja opencv.
  · La máquina se nombra por su UUID; cada opción va con «=»; ningún nombre nuevo puede empezar por «-». Salvo en
    `storagectl` y `natnetwork remove/start/stop`: esas cuentan los argumentos y con «=» no llegan al mínimo (lo vio la
    prueba real con VirtualBox 7.2), así que van como «--opción valor» y el valor nunca puede ir vacío ni empezar por «-».
  · Una red NAT reparte de la .100 a la .200 con su propio servidor DHCP: «natnetwork add» no lo crea (lo vio la
    segunda prueba real), así que se mira «list dhcpservers» y se crea o se cambia. Si ya tenía uno con el reparto de
    fábrica de VirtualBox, se le pone el nuestro con UNA orden «dhcpserver modify» (también la dirección y la máscara
    si hace falta: nunca se quita y se crea el servidor de una red que ya lo tiene) y se reinicia SOLO su servidor
    («dhcpserver restart»: la red no se para nunca para esto; y nunca «dhcpserver start», que deja un servidor suelto
    con el que la red ya no arranca). Si el cambio no entra ahora (su servidor no está funcionando), se mira si la red
    está en marcha (su proceso VBoxNetNAT, en /proc) solo para decirlo en llano. Un reparto puesto a mano no se toca
    (se dice cuál es). Al quitar una red se para antes
    («natnetwork stop» y «dhcpserver stop») y se quita también su servidor: quitada en marcha, sus procesos se quedan
    vivos (lo vio la tercera prueba real). Ninguna red NAT puede llamarse como el servidor DHCP de una solo anfitrión
    («HostInterfaceNetworking-…»).
  · Si una operación de varias órdenes falla a medias, se deshace lo que ya había hecho; si algo no se puede deshacer,
    el resultado dice exactamente qué ha quedado.
  · Tras cada cambio se vuelve a leer la configuración: solo es «hecho» si se ve el valor nuevo («no_comprobado» si
    VirtualBox dice que sí pero no se ve).
  · Una máquina encendida no se toca en lo que necesita apagarla: se devuelve «necesita_apagada» y quien llama puede
    pedir «apagar» (ordenado). Este módulo no pregunta nada: las tarjetas de permiso las saca quien lo llama, mirando
    el nivel (0 mirar · 1 cambio que se puede deshacer · 2 pierde datos, con la frase de lo que se pierde).
  · Nada fuera de la carpeta de máquinas de VirtualBox, salvo lo que nombra el alumno (una ISO, una carpeta para
    compartir, un .ova para importar, la carpeta de una exportación). Antes de crear discos, clonar, importar o
    exportar se mira el espacio libre. Nada se descarga.
  · Al borrar una máquina, nunca la opción de VBoxManage que borra también sus DVD (podría llevarse una ISO del
    alumno). Nunca se instala el sistema solo: esa orden pide la contraseña, y las contraseñas las escribe el alumno.
  · Los textos, en castellano, catalán e inglés; las rutas, cortas («~/VirtualBox VMs/UbuntuSrv»).

Tres entradas: `validar(op, datos)` (el motivo exacto si algo no vale, "" si vale), `previsto(op, datos)` (qué
cambiaría y con qué orden, sin cambiar nada: para la tarjeta) y `hacer(op, datos)`. Y atajos que el motor de prácticas
puede llamar solos para desatascar una máquina: `estado`, `reiniciar`, `reanudar`, `raton_tableta`, `guardar_estado`,
`apagar_forzado`. Nada de esto lanza excepciones hacia fuera: devuelven siempre un dict con las claves de CLAVES.
"""
import ipaddress
import os
import re
import shlex
import shutil
import socket
import subprocess
import threading
import time
import unicodedata
from collections import namedtuple

import pc

# ---------------------------------------------------------------- constantes

IDIOMAS = ("es", "ca", "en")
ADAPTADORES = (1, 2, 3, 4)          # como la ventana de VirtualBox
RESERVA_MB = 2048                   # memoria que se le deja al ordenador (como fleet.RESERVE)
MIN_LIBRE_GB = 5                    # disco que se le deja libre al ordenador
MIN_MEMORIA, MAX_MEMORIA = 4, 2097152      # lo que admite VirtualBox 7.2 (list systemproperties)
MAX_VRAM, MAX_CPUS, MAX_DISCO_GB = 256, 64, 2048
MEMINFO = "/proc/meminfo"
PROC = "/proc"                      # de aquí se leen los procesos (solo para saber si una red NAT está en marcha)
NETWORKS_CONF = "/etc/vbox/networks.conf"      # si existe, manda él en las direcciones de solo anfitrión
PASO = 2                            # segundos entre miradas al esperar un apagado
ESPERA_APAGADO, ESPERA_APAGADO_WINDOWS, ESPERA_SHUTDOWN = 120, 180, 60
MAX_DESCRIPCION = 200

CLAVES = ("ok", "estado", "op", "maquina", "nivel", "texto", "antes", "ahora", "orden", "necesita", "datos")
ESTADOS = ("hecho", "ya_estaba", "previsto", "necesita_apagada", "no_permitido", "no_encontrado", "no_cabe", "ocupado",
           "no_comprobado", "error")
_BIEN = ("hecho", "ya_estaba", "previsto")

ERR_TIEMPO = "VirtualBox no ha contestado a tiempo"
ERR_FALTA = "no encuentro VirtualBox en este ordenador"
_PRUEBAS = "una prueba ha intentado usar el VirtualBox de verdad"

_NOMBRE_MAQUINA = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _.()+-]{0,62}")      # máquinas e instantáneas
_NOMBRE_RED = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,40}")             # redes, reglas, carpetas compartidas
_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_IDE = ("PIIX3", "PIIX4", "ICH6")

# Las operaciones: nivel (0 mirar, 1 cambio que se puede deshacer, 2 pierde datos), estado de la máquina que necesita
# y tope de tiempo de cada orden en segundos. Lo que no está aquí no se hace.
Op = namedtuple("Op", "nivel necesita tope")
OPS = {
    # mirar
    "consultar": Op(0, "cualquiera", 20), "estado": Op(0, "cualquiera", 15), "instantaneas": Op(0, "cualquiera", 20),
    "sistemas": Op(0, "ninguna", 20), "redes": Op(0, "ninguna", 60), "espacio": Op(0, "ninguna", 15),
    # crear y cambiar
    "crear": Op(1, "nueva", 120), "memoria": Op(1, "apagada", 30), "cpus": Op(1, "apagada", 30),
    "video": Op(1, "apagada", 30), "arranque": Op(1, "apagada", 30), "portapapeles": Op(1, "cualquiera", 30),
    "raton": Op(1, "apagada", 30),
    "red": Op(1, "cualquiera", 30), "cable": Op(1, "cualquiera", 30), "mac": Op(1, "apagada", 30),
    "promiscuo": Op(1, "cualquiera", 30), "puerto": Op(1, "cualquiera", 30), "quitar_puerto": Op(1, "cualquiera", 30),
    "disco_nuevo": Op(1, "apagada", 120), "iso": Op(1, "cualquiera", 60), "sacar_iso": Op(1, "cualquiera", 60),
    "guest_additions": Op(1, "cualquiera", 60), "carpeta": Op(1, "cualquiera", 30),
    "quitar_carpeta": Op(1, "cualquiera", 30), "instantanea": Op(1, "cualquiera", 600),
    "clonar": Op(1, "apagada", 1800), "exportar": Op(1, "apagada", 1800), "importar": Op(1, "nueva", 1800),
    "red_nat": Op(1, "ninguna", 60), "red_solo_anfitrion": Op(1, "ninguna", 60),
    "encender": Op(1, "apagada", 90), "apagar": Op(1, "encendida", 30), "guardar_estado": Op(1, "encendida", 120),
    "reanudar": Op(1, "pausada", 30),
    # pierden datos (las de quitar red bajan a 1 si ninguna máquina la usa; «borrar» a 1 si solo se quita de la lista)
    "restaurar": Op(2, "apagada", 600), "borrar_instantanea": Op(2, "apagada", 1800),
    "apagar_forzado": Op(2, "encendida", 60), "reiniciar": Op(2, "encendida", 30),
    "descartar_estado": Op(2, "guardada", 60), "quitar_disco": Op(2, "apagada", 60), "borrar_disco": Op(2, "ninguna", 120),
    "borrar": Op(2, "apagada", 600), "quitar_red_nat": Op(2, "ninguna", 60),
    "quitar_red_solo_anfitrion": Op(2, "ninguna", 60),
}

# ---------------------------------------------------------------- textos (castellano, catalán, inglés)

T = {
    # resultado
    "hecho": ("{cambio}. Hecho y comprobado.", "{cambio}. Fet i comprovat.", "{cambio}. Done and checked."),
    "en_marcha": (" Está encendida: el cambio se nota ya.", " Està encesa: el canvi ja es nota.",
                  " It is running: the change applies right away."),
    "ya_estaba": ("{que} ya estaba así ({ahora}): no he cambiado nada.", "{que} ja estava així ({ahora}): no he canviat res.",
                  "{que} was already like that ({ahora}): I changed nothing."),
    "no_comprobado": ("VirtualBox dice que lo ha hecho, pero al volver a mirar no veo el cambio ({cambio}).",
                      "VirtualBox diu que ho ha fet, però en tornar a mirar no veig el canvi ({cambio}).",
                      "VirtualBox says it is done, but when I look again I don't see the change ({cambio})."),
    "necesita_apagada": ("Para esto hay que apagar «{m}» antes, y está {estado}. Puedo apagarla de forma ordenada (se "
                         "cierran los programas que tenga abiertos).",
                         "Per a això cal apagar «{m}» abans, i està {estado}. La puc apagar de manera ordenada (es tanquen "
                         "els programes que tingui oberts).",
                         "For this «{m}» has to be shut down first, and it is {estado}. I can shut it down properly (the "
                         "programs open inside will close)."),
    "guardada": ("«{m}» tiene el estado guardado: para esto hay que encenderla y apagarla bien, o descartar el estado "
                 "guardado (se pierde lo que tenía abierto).",
                 "«{m}» té l'estat desat: per a això cal encendre-la i apagar-la bé, o descartar l'estat desat (es perd "
                 "el que tenia obert).",
                 "«{m}» has a saved state: for this it has to be started and shut down properly, or the saved state "
                 "discarded (what was open is lost)."),
    "colgada": ("«{m}» se ha quedado colgada: solo se puede apagar a la fuerza.",
                "«{m}» s'ha quedat penjada: només es pot apagar a la força.",
                "«{m}» has hung: it can only be powered off by force."),
    "cambiando": ("«{m}» está cambiando de estado ({estado}): espera un momento y vuelve a probar.",
                  "«{m}» està canviant d'estat ({estado}): espera un moment i torna-ho a provar.",
                  "«{m}» is changing state ({estado}): wait a moment and try again."),
    "pausada_antes": ("«{m}» está en pausa: reanúdala antes.", "«{m}» està en pausa: reprèn-la abans.",
                      "«{m}» is paused: resume it first."),
    "apagada_antes": ("«{m}» está {estado}: enciéndela antes.", "«{m}» està {estado}: encén-la abans.",
                      "«{m}» is {estado}: start it first."),
    "no_pausa": ("«{m}» no está en pausa (está {estado}).", "«{m}» no està en pausa (està {estado}).",
                 "«{m}» is not paused (it is {estado})."),
    "estado_es": ("«{m}» está {estado}.", "«{m}» està {estado}.", "«{m}» is {estado}."),
    # errores de VirtualBox
    "no_existe": ("En VirtualBox no hay ninguna máquina «{m}».", "A VirtualBox no hi ha cap màquina «{m}».",
                  "There is no machine «{m}» in VirtualBox."),
    "falta_maquina": ("Falta decir qué máquina.", "Falta dir quina màquina.", "The machine is missing."),
    "op_desconocida": ("«{op}» no es una operación de VirtualBox que sepa hacer. Las que hay: {lista}.",
                       "«{op}» no és una operació de VirtualBox que sàpiga fer. Les que hi ha: {lista}.",
                       "«{op}» is not a VirtualBox operation I can do. These exist: {lista}."),
    "bloqueada": ("«{m}» está abierta en otra ventana de VirtualBox (¿tienes abierta su Configuración?): ciérrala y "
                  "vuelve a probar.",
                  "«{m}» està oberta en una altra finestra de VirtualBox (tens oberta la seva Configuració?): tanca-la i "
                  "torna-ho a provar.",
                  "«{m}» is open in another VirtualBox window (is its Settings window open?): close it and try again."),
    "ya_existe_vb": ("VirtualBox dice que ese nombre ya está usado.", "VirtualBox diu que aquest nom ja està fet servir.",
                     "VirtualBox says that name is already in use."),
    "sin_espacio": ("No queda espacio en el disco del ordenador.", "No queda espai al disc de l'ordinador.",
                    "There is no space left on the computer's disk."),
    "no_contesta": ("VirtualBox no ha contestado a tiempo.", "VirtualBox no ha contestat a temps.",
                    "VirtualBox did not answer in time."),
    "sin_virtualbox": ("No encuentro VirtualBox en este ordenador.", "No trobo VirtualBox en aquest ordinador.",
                       "I can't find VirtualBox on this computer."),
    "dice_que_no": ("VirtualBox no lo ha dejado hacer: {dice}", "VirtualBox no ho ha deixat fer: {dice}",
                    "VirtualBox did not allow it: {dice}"),
    "orden_mal": ("VirtualBox no ha entendido la orden que le he mandado ({dice}): es un fallo de esta app, no tuyo.",
                  "VirtualBox no ha entès l'ordre que li he enviat ({dice}): és un error d'aquesta app, no teu.",
                  "VirtualBox did not understand the command I sent ({dice}): it is a bug in this app, not your fault."),
    "inesperado": ("Ha habido un fallo inesperado y no puedo asegurar qué ha cambiado en VirtualBox.",
                   "Hi ha hagut un error inesperat i no puc assegurar què ha canviat a VirtualBox.",
                   "Something unexpected failed and I can't be sure what changed in VirtualBox."),
    "sin_carpeta": ("VirtualBox no me dice cuál es su carpeta de máquinas.",
                    "VirtualBox no em diu quina és la seva carpeta de màquines.",
                    "VirtualBox does not tell me its machine folder."),
    # datos que no valen
    "dato_falta": ("Falta {que}.", "Falta {que}.", "{que} is missing."),
    "dato_raro": ("«{v}» no vale para {que}: tiene letras de control o es demasiado largo.",
                  "«{v}» no val per a {que}: té lletres de control o és massa llarg.",
                  "«{v}» is not valid for {que}: it has control characters or is too long."),
    "valor_guion": ("«{v}» no vale aquí: no puede estar vacío ni empezar por «-» (VirtualBox lo tomaría por otra opción).",
                    "«{v}» no val aquí: no pot ser buit ni començar per «-» (VirtualBox ho prendria per una altra opció).",
                    "«{v}» is not valid here: it can't be empty or start with «-» (VirtualBox would take it for an option)."),
    "nombre_mal": ("«{n}» no vale como nombre: empieza por una letra o un número y usa solo letras sin acentos, números, "
                   "espacios, guiones, puntos y paréntesis (hasta 63).",
                   "«{n}» no val com a nom: comença per una lletra o un número i fes servir només lletres sense accents, "
                   "números, espais, guions, punts i parèntesis (fins a 63).",
                   "«{n}» is not a valid name: start with a letter or a digit and use only plain letters, digits, spaces, "
                   "hyphens, dots and brackets (up to 63)."),
    "nombre_red_mal": ("«{n}» no vale como nombre: empieza por una letra o un número y usa solo letras sin acentos, "
                       "números, guiones, guiones bajos y puntos (hasta 41), sin espacios.",
                       "«{n}» no val com a nom: comença per una lletra o un número i fes servir només lletres sense "
                       "accents, números, guions, guions baixos i punts (fins a 41), sense espais.",
                       "«{n}» is not a valid name: start with a letter or a digit and use only plain letters, digits, "
                       "hyphens, underscores and dots (up to 41), no spaces."),
    "nombre_usado": ("Ya hay una máquina que se llama «{n}» en VirtualBox.", "Ja hi ha una màquina que es diu «{n}» a VirtualBox.",
                     "There is already a machine called «{n}» in VirtualBox."),
    "numero_mal": ("«{v}» no es un número válido para {que}.", "«{v}» no és un número vàlid per a {que}.",
                   "«{v}» is not a valid number for {que}."),
    "rango": ("{que}: {v} no vale; tiene que estar entre {min} y {max}{u}.", "{que}: {v} no val; ha d'estar entre {min} i {max}{u}.",
              "{que}: {v} is not valid; it must be between {min} and {max}{u}."),
    "rango_memoria": (" (el ordenador tiene {total} MB y hay que dejarle {reserva} MB)",
                      " (l'ordinador té {total} MB i cal deixar-li'n {reserva} MB)",
                      " (the computer has {total} MB and {reserva} MB must be left for it)"),
    "adaptador_mal": ("El adaptador tiene que ser un número del 1 al 4, como en la ventana de VirtualBox.",
                      "L'adaptador ha de ser un número de l'1 al 4, com a la finestra de VirtualBox.",
                      "The adapter must be a number from 1 to 4, as in the VirtualBox window."),
    "adaptador_apagado": ("El adaptador {n} de «{m}» está desactivado: ponle antes un tipo de red.",
                          "L'adaptador {n} de «{m}» està desactivat: posa-li abans un tipus de xarxa.",
                          "Adapter {n} of «{m}» is disabled: give it a network type first."),
    "modo_mal": ("«{v}» no vale para {que}. Puede ser: {lista}.", "«{v}» no val per a {que}. Pot ser: {lista}.",
                 "«{v}» is not valid for {que}. It can be: {lista}."),
    "arranque_mal": ("«{v}» no es un orden de arranque: usa disco, dvd, red o disquete, sin repetir (hasta 4).",
                     "«{v}» no és un ordre d'arrencada: fes servir disc, dvd, xarxa o disquet, sense repetir (fins a 4).",
                     "«{v}» is not a boot order: use disk, dvd, network or floppy, without repeating (up to 4)."),
    "mac_mal": ("«{v}» no es una MAC válida: son 12 cifras hexadecimales y la primera pareja tiene que ser par.",
                "«{v}» no és una MAC vàlida: són 12 xifres hexadecimals i el primer parell ha de ser parell.",
                "«{v}» is not a valid MAC: 12 hex digits, and the first pair must be even (unicast)."),
    "tipo_red_mal": ("«{v}» no es un tipo de red: puede ser NAT, puente, red interna, solo anfitrión, red NAT o ninguno.",
                     "«{v}» no és un tipus de xarxa: pot ser NAT, pont, xarxa interna, només amfitrió, xarxa NAT o cap.",
                     "«{v}» is not a network type: it can be NAT, bridged, internal network, host-only, NAT network or none."),
    "red_falta": ("Para {tipo} hay que decir el nombre de la red.", "Per a {tipo} cal dir el nom de la xarxa.",
                  "For {tipo} the network name is needed."),
    "natnet_no_existe": ("En VirtualBox no hay ninguna red NAT «{red}»: hay que crearla antes.",
                         "A VirtualBox no hi ha cap xarxa NAT «{red}»: cal crear-la abans.",
                         "There is no NAT network «{red}» in VirtualBox: it has to be created first."),
    "hostonly_no_existe": ("En este ordenador no hay ninguna red solo anfitrión «{red}». Las que hay: {lista}.",
                           "En aquest ordinador no hi ha cap xarxa només amfitrió «{red}». Les que hi ha: {lista}.",
                           "There is no host-only network «{red}» on this computer. These exist: {lista}."),
    "puente_no_existe": ("Este ordenador no tiene ninguna tarjeta de red «{red}». Las que hay: {lista}.",
                         "Aquest ordinador no té cap targeta de xarxa «{red}». Les que hi ha: {lista}.",
                         "This computer has no network card «{red}». These exist: {lista}."),
    "sin_puente": ("No encuentro ninguna tarjeta de red de este ordenador con la que hacer el puente. ¿Está conectado a "
                   "la red (cable o wifi)?",
                   "No trobo cap targeta de xarxa d'aquest ordinador amb què fer el pont. Està connectat a la xarxa "
                   "(cable o wifi)?",
                   "I can't find a network card on this computer to bridge with. Is it connected (cable or wifi)?"),
    "wifi": (" Este ordenador va por wifi: algunos routers no dan dirección a una máquina virtual por ahí.",
             " Aquest ordinador va per wifi: alguns routers no donen adreça a una màquina virtual per aquí.",
             " This computer is on wifi: some routers don't give an address to a virtual machine that way."),
    "protocolo_mal": ("El protocolo tiene que ser tcp o udp.", "El protocol ha de ser tcp o udp.",
                      "The protocol must be tcp or udp."),
    "puerto_ocupado": ("El puerto {p} de tu ordenador ya lo está usando otro programa: elige otro.",
                       "El port {p} del teu ordinador ja el fa servir un altre programa: tria'n un altre.",
                       "Port {p} on your computer is already used by another program: choose another one."),
    "puerto_de_otra": ("El puerto {p} ya lo usa la regla «{r}» de «{m2}»: elige otro.",
                       "El port {p} ja el fa servir la regla «{r}» de «{m2}»: tria'n un altre.",
                       "Port {p} is already used by rule «{r}» of «{m2}»: choose another one."),
    "no_nat": ("Las reglas de puertos solo valen en un adaptador en NAT, y el adaptador {n} de «{m}» está en {tipo}.",
               "Les regles de ports només valen en un adaptador en NAT, i l'adaptador {n} de «{m}» està en {tipo}.",
               "Port forwarding only works on a NAT adapter, and adapter {n} of «{m}» is on {tipo}."),
    "sin_nat": ("«{m}» no tiene ningún adaptador en NAT: hay que poner uno antes.",
                "«{m}» no té cap adaptador en NAT: cal posar-n'hi un abans.",
                "«{m}» has no NAT adapter: one has to be set first."),
    "varios_nat": ("«{m}» tiene varios adaptadores en NAT: dime cuál.", "«{m}» té diversos adaptadors en NAT: digues quin.",
                   "«{m}» has several NAT adapters: tell me which one."),
    "regla_otra": ("Ya hay una regla «{r}» en «{m}» con otros datos: usa otro nombre o quítala antes.",
                   "Ja hi ha una regla «{r}» a «{m}» amb altres dades: fes servir un altre nom o treu-la abans.",
                   "There is already a rule «{r}» in «{m}» with other data: use another name or remove it first."),
    "regla_no": ("«{m}» no tiene ninguna regla de puertos «{r}».", "«{m}» no té cap regla de ports «{r}».",
                 "«{m}» has no port forwarding rule «{r}»."),
    "como_entrar": (" Desde tu PC: {como}.", " Des del teu PC: {como}.", " From your PC: {como}."),
    "ruta_web": ("No descargo nada: dame la ruta de un archivo que ya esté en tu ordenador.",
                 "No descarrego res: dona'm la ruta d'un fitxer que ja sigui al teu ordinador.",
                 "I don't download anything: give me the path of a file already on your computer."),
    "ruta_no_escrita": ("Esa ruta no la has escrito tú en la conversación: escríbela tal cual para que la use.",
                        "Aquesta ruta no l'has escrita tu a la conversa: escriu-la tal qual perquè la faci servir.",
                        "You haven't written that path in the conversation: type it exactly so I can use it."),
    "ruta_enlace": ("«{r}» es un enlace a otro sitio: dame la ruta del archivo de verdad.",
                    "«{r}» és un enllaç a un altre lloc: dona'm la ruta del fitxer de debò.",
                    "«{r}» is a link to somewhere else: give me the path of the real file."),
    "ruta_no_existe": ("No encuentro «{r}» en tu ordenador.", "No trobo «{r}» al teu ordinador.",
                       "I can't find «{r}» on your computer."),
    "no_es_iso": ("«{r}» no es una imagen ISO (tiene que acabar en .iso).", "«{r}» no és una imatge ISO (ha d'acabar en .iso).",
                  "«{r}» is not an ISO image (it must end in .iso)."),
    "no_es_ova": ("«{r}» no es una máquina exportada (tiene que acabar en .ova o .ovf).",
                  "«{r}» no és una màquina exportada (ha d'acabar en .ova o .ovf).",
                  "«{r}» is not an exported machine (it must end in .ova or .ovf)."),
    "carpeta_mal": ("Solo uso una carpeta que exista dentro de tu carpeta personal; nunca la carpeta personal entera ni "
                    "carpetas ocultas.",
                    "Només faig servir una carpeta que existeixi dins la teva carpeta personal; mai la carpeta personal "
                    "sencera ni carpetes ocultes.",
                    "I only use a folder that exists inside your home folder; never the whole home folder nor hidden folders."),
    "escritura_no_pedida": ("Con escritura solo si me lo pides tú, en el mismo mensaje en el que dices la carpeta (por "
                            "ejemplo «con escritura»); si no, la comparto de solo lectura.",
                            "Amb escriptura només si m'ho demanes tu, al mateix missatge on dius la carpeta (per exemple "
                            "«amb escriptura»); si no, la comparteixo només de lectura.",
                            "Write access only if you ask for it yourself, in the same message where you name the folder "
                            "(for example «with write access»); otherwise I share it read-only."),
    "carpeta_maquinas": ("No comparto la carpeta de máquinas de VirtualBox («{carpeta}»), ni una que la tenga dentro ni "
                         "una de dentro: ahí están los discos de las máquinas.",
                         "No comparteixo la carpeta de màquines de VirtualBox («{carpeta}»), ni una que la tingui a dins "
                         "ni una de dins: allà hi ha els discos de les màquines.",
                         "I don't share the VirtualBox machine folder («{carpeta}»), nor a folder that contains it or is "
                         "inside it: the machines' disks are there."),
    "carpeta_otra": ("«{m}» ya tiene una carpeta compartida «{n}» que apunta a otro sitio: usa otro nombre o quítala antes.",
                     "«{m}» ja té una carpeta compartida «{n}» que apunta a un altre lloc: fes servir un altre nom o "
                     "treu-la abans.",
                     "«{m}» already has a shared folder «{n}» pointing elsewhere: use another name or remove it first."),
    "carpeta_no": ("«{m}» no tiene ninguna carpeta compartida «{n}».", "«{m}» no té cap carpeta compartida «{n}».",
                   "«{m}» has no shared folder «{n}»."),
    "fuera_carpeta": ("No toco nada fuera de la carpeta de máquinas de VirtualBox («{carpeta}»).",
                      "No toco res fora de la carpeta de màquines de VirtualBox («{carpeta}»).",
                      "I don't touch anything outside the VirtualBox machine folder («{carpeta}»)."),
    "no_cabe": ("No cabe: hacen falta unos {falta} GB y quedan {libre} GB libres (hay que dejar al menos {min} GB al "
                "ordenador).",
                "No hi cap: calen uns {falta} GB i en queden {libre} GB lliures (cal deixar almenys {min} GB a "
                "l'ordinador).",
                "It doesn't fit: about {falta} GB are needed and {libre} GB are free (at least {min} GB must be left "
                "for the computer)."),
    "aviso_disco": (" Ojo: el disco puede crecer hasta {gb} GB y ahora quedan {libre} GB libres.",
                    " Compte: el disc pot créixer fins a {gb} GB i ara en queden {libre} GB lliures.",
                    " Careful: the disk can grow up to {gb} GB and now {libre} GB are free."),
    "memoria_poca": (" Ojo: para {sistema} se recomiendan al menos {mb} MB.", " Compte: per a {sistema} es recomanen almenys {mb} MB.",
                     " Careful: {sistema} needs at least {mb} MB."),
    "sistema_mal": ("No sé qué sistema es «{v}». Prueba con el nombre que usa VirtualBox (por ejemplo Ubuntu_64 o "
                    "Windows11_64).{parecidos}",
                    "No sé quin sistema és «{v}». Prova amb el nom que fa servir VirtualBox (per exemple Ubuntu_64 o "
                    "Windows11_64).{parecidos}",
                    "I don't know which system «{v}» is. Try the name VirtualBox uses (for example Ubuntu_64 or "
                    "Windows11_64).{parecidos}"),
    "parecidos": (" Parecidos: {lista}.", " Semblants: {lista}.", " Similar: {lista}."),
    "sin_additions": (" Ojo: «{m}» no tiene las Guest Additions; sin ellas no funciona dentro.",
                      " Compte: «{m}» no té les Guest Additions; sense elles no funciona a dins.",
                      " Careful: «{m}» has no Guest Additions; without them it doesn't work inside."),
    "sin_dvd_encendida": ("«{m}» no tiene lector de DVD; para añadirle uno hay que apagarla.",
                          "«{m}» no té lector de DVD; per afegir-n'hi un cal apagar-la.",
                          "«{m}» has no DVD drive; to add one it has to be shut down."),
    "sin_hueco": ("«{m}» no tiene sitio libre en sus controladoras para otro {cosa}.",
                  "«{m}» no té lloc lliure a les seves controladores per a un altre {cosa}.",
                  "«{m}» has no free slot in its controllers for another {cosa}."),
    "instantanea_usada": ("«{m}» ya tiene una instantánea «{n}»: usa otro nombre.",
                          "«{m}» ja té una instantània «{n}»: fes servir un altre nom.",
                          "«{m}» already has a snapshot «{n}»: use another name."),
    "instantanea_no": ("«{m}» no tiene ninguna instantánea «{n}».{lista}", "«{m}» no té cap instantània «{n}».{lista}",
                       "«{m}» has no snapshot «{n}».{lista}"),
    "hay": (" Las que tiene: {lista}.", " Les que té: {lista}.", " It has: {lista}."),
    "sin_instantanea_enlazada": ("Para un clon enlazado hace falta una instantánea de «{m}»: hay que hacer una antes.",
                                 "Per a un clon enllaçat cal una instantània de «{m}»: cal fer-ne una abans.",
                                 "A linked clone needs a snapshot of «{m}»: one has to be taken first."),
    "archivo_existe": ("Ya hay un archivo «{r}»: no lo sobrescribo. Bórralo o elige otro nombre.",
                       "Ja hi ha un fitxer «{r}»: no el sobreescric. Esborra'l o tria un altre nom.",
                       "There is already a file «{r}»: I won't overwrite it. Delete it or choose another name."),
    "disco_compartido": ("El disco «{d}» lo usa también «{m2}»: no lo borro.", "El disc «{d}» també el fa servir «{m2}»: no l'esborro.",
                         "Disk «{d}» is also used by «{m2}»: I won't delete it."),
    "disco_fuera": ("El disco «{d}» está fuera de la carpeta de máquinas: no lo borro. Puedo quitar «{m}» de la lista de "
                    "VirtualBox sin borrar ningún archivo.",
                    "El disc «{d}» és fora de la carpeta de màquines: no l'esborro. Puc treure «{m}» de la llista de "
                    "VirtualBox sense esborrar cap fitxer.",
                    "Disk «{d}» is outside the machine folder: I won't delete it. I can remove «{m}» from the VirtualBox "
                    "list without deleting any file."),
    "disco_no": ("«{m}» no tiene ningún disco «{d}».{lista}", "«{m}» no té cap disc «{d}».{lista}", "«{m}» has no disk «{d}».{lista}"),
    "disco_en_uso": ("El disco «{d}» lo usa «{m2}»: quítaselo antes.", "El disc «{d}» el fa servir «{m2}»: treu-l'hi abans.",
                     "Disk «{d}» is used by «{m2}»: remove it from there first."),
    "disco_no_registrado": ("VirtualBox no tiene ningún disco «{d}» en su carpeta de máquinas.",
                            "VirtualBox no té cap disc «{d}» a la seva carpeta de màquines.",
                            "VirtualBox has no disk «{d}» in its machine folder."),
    "disco_arranque": ("«{d}» es el disco de arranque de «{m}»: no lo quito.", "«{d}» és el disc d'arrencada de «{m}»: no el trec.",
                       "«{d}» is the boot disk of «{m}»: I won't remove it."),
    "red_existe_otra": ("En VirtualBox ya hay una red NAT «{n}» pero con la dirección {tiene}, no {pide}. No la cambio.",
                        "A VirtualBox ja hi ha una xarxa NAT «{n}» però amb l'adreça {tiene}, no {pide}. No la canvio.",
                        "VirtualBox already has a NAT network «{n}» but with address {tiene}, not {pide}. I won't change it."),
    "red_no_existe": ("En VirtualBox no hay ninguna red «{n}».", "A VirtualBox no hi ha cap xarxa «{n}».",
                      "There is no network «{n}» in VirtualBox."),
    "cidr_mal": ("«{v}» no es una dirección de red válida (por ejemplo 10.0.10.0/24).",
                 "«{v}» no és una adreça de xarxa vàlida (per exemple 10.0.10.0/24).",
                 "«{v}» is not a valid network address (for example 10.0.10.0/24)."),
    "hostonly_rango": ("En Linux, VirtualBox solo deja redes solo anfitrión /24 dentro de 192.168.56.0/21 (de la "
                       "192.168.56.x a la 192.168.63.x).",
                       "A Linux, VirtualBox només deixa xarxes només amfitrió /24 dins de 192.168.56.0/21 (de la "
                       "192.168.56.x a la 192.168.63.x).",
                       "On Linux, VirtualBox only allows /24 host-only networks inside 192.168.56.0/21 (192.168.56.x to "
                       "192.168.63.x)."),
    "hostonly_usada": ("La dirección {ip} ya la tiene la red «{n}».", "L'adreça {ip} ja la té la xarxa «{n}».",
                       "Address {ip} is already used by network «{n}»."),
    "hostonly_mal": ("«{v}» no es una red solo anfitrión (se llaman vboxnet0, vboxnet1…).",
                     "«{v}» no és una xarxa només amfitrió (es diuen vboxnet0, vboxnet1…).",
                     "«{v}» is not a host-only network (they are called vboxnet0, vboxnet1…)."),
    "red_en_marcha": ("La red «{n}» la usa «{m2}», que está encendida: apágala antes.",
                      "La xarxa «{n}» la fa servir «{m2}», que està encesa: apaga-la abans.",
                      "Network «{n}» is used by «{m2}», which is running: shut it down first."),
    "nombre_red_ho": ("«{n}» no vale como nombre de red NAT: así llama VirtualBox al reparto de direcciones de una red "
                      "solo anfitrión.",
                      "«{n}» no val com a nom de xarxa NAT: així anomena VirtualBox el repartiment d'adreces d'una xarxa "
                      "només amfitrió.",
                      "«{n}» is not a valid NAT network name: VirtualBox uses it for the DHCP of a host-only network."),
    "no_se_apaga": ("He pedido a «{m}» que se apague, pero sigue {estado} después de {seg} s (una pantalla bloqueada de "
                    "Windows a veces no hace caso). Puedo apagarla a la fuerza, pero se pierde lo no guardado.",
                    "He demanat a «{m}» que s'apagui, però continua {estado} després de {seg} s (una pantalla bloquejada "
                    "de Windows de vegades no en fa cas). La puc apagar a la força, però es perd el que no s'hagi desat.",
                    "I asked «{m}» to shut down, but it is still {estado} after {seg} s (a locked Windows screen sometimes "
                    "ignores it). I can power it off by force, but unsaved work is lost."),
    "sin_memoria": ("No hay memoria para encender «{m}»: pide {pide} MB y el ordenador tiene {libre} MB libres (hay que "
                    "dejarle {reserva} MB). Apaga alguna máquina o cierra algún programa.",
                    "No hi ha memòria per encendre «{m}»: demana {pide} MB i l'ordinador té {libre} MB lliures (cal "
                    "deixar-li'n {reserva} MB). Apaga alguna màquina o tanca algun programa.",
                    "There is not enough memory to start «{m}»: it needs {pide} MB and the computer has {libre} MB free "
                    "({reserva} MB must be left). Shut down a machine or close a program."),
    "deshecho": (" He deshecho lo que había creado: no ha quedado nada a medias.",
                 " He desfet el que havia creat: no ha quedat res a mitges.",
                 " I undid what I had created: nothing was left half-done."),
    "no_deshecho": (" No he podido deshacerlo todo: revisa «{r}».", " No ho he pogut desfer tot: revisa «{r}».",
                    " I couldn't undo everything: check «{r}»."),
    "quedado": (" No he podido deshacerlo todo; ha quedado: {lista}.", " No ho he pogut desfer tot; ha quedat: {lista}.",
                " I couldn't undo everything; this is left: {lista}."),
    "queda_disco": ("el disco «{r}», sin conectar a ninguna máquina", "el disc «{r}», sense connectar a cap màquina",
                    "the disk «{r}», not attached to any machine"),
    "queda_puertos": ("la controladora «{ctl}» de «{m}» con {n} puertos (antes {antes}; no molesta)",
                      "la controladora «{ctl}» de «{m}» amb {n} ports (abans {antes}; no molesta)",
                      "controller «{ctl}» of «{m}» with {n} ports (it had {antes}; it does no harm)"),
    "queda_red_ho": ("la red solo anfitrión «{n}»", "la xarxa només amfitrió «{n}»", "the host-only network «{n}»"),
    "queda_red_nat": ("la red NAT «{n}» ({como})", "la xarxa NAT «{n}» ({como})", "the NAT network «{n}» ({como})"),
    "queda_srv_dhcp": ("el servidor DHCP de la red «{n}»", "el servidor DHCP de la xarxa «{n}»",
                       "the DHCP server of network «{n}»"),
    "queda_srv_sin_red": ("el servidor DHCP de la red «{n}» (la red sí está quitada)",
                          "el servidor DHCP de la xarxa «{n}» (la xarxa sí que està treta)",
                          "the DHCP server of network «{n}» (the network itself is removed)"),
    "queda_adaptador": ("el adaptador {n} de «{m}» en {red}", "l'adaptador {n} de «{m}» en {red}",
                        "adapter {n} of «{m}» on {red}"),
    "queda_cable": ("el cable del adaptador {n} de «{m}» desconectado", "el cable de l'adaptador {n} de «{m}» desconnectat",
                    "the cable of adapter {n} of «{m}» unplugged"),
    "queda_portapapeles": ("el portapapeles de «{m}» en «{modo}»", "el porta-retalls de «{m}» en «{modo}»",
                           "the clipboard of «{m}» set to «{modo}»"),
    "queda_archivo": ("el archivo «{r}», a medio escribir", "el fitxer «{r}», a mig escriure", "the half-written file «{r}»"),
    "sin_iso_additions": ("En este ordenador no está la ISO de las Guest Additions: hay que instalar el paquete de VirtualBox "
                          "que la trae (en Ubuntu, «virtualbox-guest-additions-iso»).",
                          "En aquest ordinador no hi ha la ISO de les Guest Additions: cal instal·lar el paquet de VirtualBox "
                          "que la porta (a Ubuntu, «virtualbox-guest-additions-iso»).",
                          "The Guest Additions ISO is not on this computer: install the VirtualBox package that brings it "
                          "(on Ubuntu, «virtualbox-guest-additions-iso»)."),
    "importar_no_leo": ("VirtualBox no ha sabido leer «{r}»: {dice}", "VirtualBox no ha sabut llegir «{r}»: {dice}",
                        "VirtualBox could not read «{r}»: {dice}"),
    "macs_iguales": (" Ojo: el clon tiene la misma dirección MAC que «{m}»; hay que cambiársela si van a estar en la "
                     "misma red.",
                     " Compte: el clon té la mateixa adreça MAC que «{m}»; cal canviar-la si han d'estar a la mateixa "
                     "xarxa.",
                     " Careful: the clone has the same MAC address as «{m}»; change it if they share a network."),
    "largo": (" Una vez empezado no se puede parar a medias.", " Un cop començat no es pot aturar a mitges.",
              " Once started it can't be stopped halfway."),
    # nombres de lo que se cambia (para «X de «M»: antes → ahora» y para «X ya estaba así»)
    "l_memoria": ("Memoria de «{m}»", "Memòria de «{m}»", "Memory of «{m}»"),
    "l_cpus": ("Procesadores de «{m}»", "Processadors de «{m}»", "Processors of «{m}»"),
    "l_video": ("Memoria de vídeo de «{m}»", "Memòria de vídeo de «{m}»", "Video memory of «{m}»"),
    "l_arranque": ("Orden de arranque de «{m}»", "Ordre d'arrencada de «{m}»", "Boot order of «{m}»"),
    "l_portapapeles": ("Portapapeles y arrastrar de «{m}»", "Porta-retalls i arrossegar de «{m}»",
                       "Clipboard and drag and drop of «{m}»"),
    "l_raton": ("Ratón de «{m}»", "Ratolí de «{m}»", "Mouse of «{m}»"),
    "l_red": ("Adaptador {n} de «{m}»", "Adaptador {n} de «{m}»", "Adapter {n} of «{m}»"),
    "l_cable": ("Cable del adaptador {n} de «{m}»", "Cable de l'adaptador {n} de «{m}»", "Cable of adapter {n} of «{m}»"),
    "l_mac": ("MAC del adaptador {n} de «{m}»", "MAC de l'adaptador {n} de «{m}»", "MAC of adapter {n} of «{m}»"),
    "l_promiscuo": ("Modo promiscuo del adaptador {n} de «{m}»", "Mode promiscu de l'adaptador {n} de «{m}»",
                    "Promiscuous mode of adapter {n} of «{m}»"),
    "l_puerto": ("Regla de puertos «{r}» de «{m}»", "Regla de ports «{r}» de «{m}»", "Port forwarding rule «{r}» of «{m}»"),
    "l_dvd": ("Lector de DVD de «{m}»", "Lector de DVD de «{m}»", "DVD drive of «{m}»"),
    "l_carpeta": ("Carpeta compartida «{n}» de «{m}»", "Carpeta compartida «{n}» de «{m}»", "Shared folder «{n}» of «{m}»"),
    "l_maquina": ("«{m}»", "«{m}»", "«{m}»"),
    "l_red_nat": ("La red NAT «{n}»", "La xarxa NAT «{n}»", "The NAT network «{n}»"),
    "l_instantanea": ("La instantánea «{n}» de «{m}»", "La instantània «{n}» de «{m}»", "Snapshot «{n}» of «{m}»"),
    "q_memoria": ("la memoria", "la memòria", "the memory"),
    "q_cpus": ("los procesadores", "els processadors", "the processors"),
    "q_video": ("la memoria de vídeo", "la memòria de vídeo", "the video memory"),
    "q_disco": ("el tamaño del disco (GB)", "la mida del disc (GB)", "the disk size (GB)"),
    "q_puerto_pc": ("el puerto de tu PC", "el port del teu PC", "the port on your PC"),
    "q_puerto_maquina": ("el puerto de la máquina", "el port de la màquina", "the machine port"),
    "q_nombre": ("el nombre", "el nom", "the name"),
    "q_sistema": ("el sistema", "el sistema", "the system"),
    "q_ruta": ("la ruta", "la ruta", "the path"),
    "q_modo": ("el modo", "el mode", "the mode"),
    "q_cable": ("el cable", "el cable", "the cable"),
    "q_portapapeles": ("el portapapeles", "el porta-retalls", "the clipboard"),
    "q_promiscuo": ("el modo promiscuo", "el mode promiscu", "promiscuous mode"),
    "q_descripcion": ("la descripción", "la descripció", "the description"),
    "q_red": ("la red", "la xarxa", "the network"),
    "q_disco_cual": ("qué disco (el nombre de su archivo)", "quin disc (el nom del seu fitxer)", "which disk (its file name)"),
    # valores en llano
    "v_mb": ("{v} MB", "{v} MB", "{v} MB"),
    "v_conectado": ("conectado", "connectat", "connected"), "v_desconectado": ("desconectado", "desconnectat", "disconnected"),
    "v_vacio": ("vacío", "buit", "empty"), "v_mac_nueva": ("una nueva", "una de nova", "a new one"),
    "v_no_habia": ("no había", "no n'hi havia", "none"), "v_se_quita": ("se quita", "es treu", "removed"),
    "v_tableta": ("Tableta USB", "Tauleta USB", "USB tablet"), "v_ps2": ("ratón PS/2", "ratolí PS/2", "PS/2 mouse"),
    "v_usb": ("ratón USB", "ratolí USB", "USB mouse"), "v_nada": ("nada", "res", "nothing"),
    "v_additions": ("la ISO de las Guest Additions", "la ISO de les Guest Additions", "the Guest Additions ISO"),
    "v_regla": ("{ip}:{pp} del PC → puerto {pm} de la máquina ({proto})", "{ip}:{pp} del PC → port {pm} de la màquina ({proto})",
                "{ip}:{pp} on the PC → port {pm} of the machine ({proto})"),
    "v_toda_la_red": ("todas las tarjetas del PC (abierta a la red del aula)", "totes les targetes del PC (oberta a la xarxa de l'aula)",
                      "all the PC's network cards (open to the classroom network)"),
    "v_un_cpu": ("1 procesador", "1 processador", "1 processor"),
    "v_cpus": ("{n} procesadores", "{n} processadors", "{n} processors"),
    "v_por_defecto": ("lo que recomienda VirtualBox", "el que recomana VirtualBox", "what VirtualBox recommends"),
    "s_running": ("encendida", "encesa", "running"), "s_poweroff": ("apagada", "apagada", "powered off"),
    "s_aborted": ("apagada (de golpe)", "apagada (de cop)", "powered off (aborted)"),
    "s_paused": ("en pausa", "en pausa", "paused"), "s_saved": ("con el estado guardado", "amb l'estat desat", "saved"),
    "s_gurumeditation": ("colgada", "penjada", "hung"),
    "r_nat": ("NAT", "NAT", "NAT"), "r_natnetwork": ("la red NAT «{red}»", "la xarxa NAT «{red}»", "the NAT network «{red}»"),
    "r_intnet": ("red interna «{red}»", "xarxa interna «{red}»", "internal network «{red}»"),
    "r_bridged": ("adaptador puente con «{red}»", "adaptador pont amb «{red}»", "bridged adapter on «{red}»"),
    "r_hostonly": ("solo anfitrión «{red}»", "només amfitrió «{red}»", "host-only «{red}»"),
    "r_none": ("sin red", "sense xarxa", "no network"), "r_null": ("sin conectar", "sense connectar", "not attached"),
    "b_disk": ("disco", "disc", "disk"), "b_dvd": ("DVD", "DVD", "DVD"), "b_net": ("red", "xarxa", "network"),
    "b_floppy": ("disquete", "disquet", "floppy"), "b_none": ("nada", "res", "nothing"),
    "c_disabled": ("desactivado", "desactivat", "off"), "c_hosttoguest": ("del PC a la máquina", "del PC a la màquina", "host to guest"),
    "c_guesttohost": ("de la máquina al PC", "de la màquina al PC", "guest to host"),
    "c_bidirectional": ("en los dos sentidos", "en els dos sentits", "both ways"),
    "p_deny": ("no", "no", "deny"), "p_allow-vms": ("solo las máquinas", "només les màquines", "VMs only"),
    "p_allow-all": ("todo", "tot", "allow all"),
    # cambios (la línea de la tarjeta)
    "cambio": ("{que}: {antes} → {ahora}", "{que}: {antes} → {ahora}", "{que}: {antes} → {ahora}"),
    "c_crear": ("Máquina nueva «{n}»: {sistema}; memoria: {mem}; {cpus}; {disco}{iso}",
                "Màquina nova «{n}»: {sistema}; memòria: {mem}; {cpus}; {disco}{iso}",
                "New machine «{n}»: {sistema}; memory: {mem}; {cpus}; {disco}{iso}"),
    "c_crear_disco": ("disco de {gb} GB (crece según se usa)", "disc de {gb} GB (creix a mesura que s'usa)",
                      "{gb} GB disk (grows as it is used)"),
    "c_crear_iso": ("; con la ISO «{iso}»", "; amb la ISO «{iso}»", "; with the ISO «{iso}»"),
    "c_disco_nuevo": ("Disco nuevo de {gb} GB en «{m}» (crece según se usa): «{r}»",
                      "Disc nou de {gb} GB a «{m}» (creix a mesura que s'usa): «{r}»",
                      "New {gb} GB disk in «{m}» (grows as it is used): «{r}»"),
    "c_carpeta_l": ("Carpeta compartida «{n}» en «{m}»: la máquina podrá leer lo que hay en «{r}»",
                    "Carpeta compartida «{n}» a «{m}»: la màquina podrà llegir el que hi ha a «{r}»",
                    "Shared folder «{n}» in «{m}»: the machine will be able to read what is in «{r}»"),
    "c_carpeta_e": ("Carpeta compartida «{n}» en «{m}»: la máquina podrá leer y cambiar lo que hay en «{r}»",
                    "Carpeta compartida «{n}» a «{m}»: la màquina podrà llegir i canviar el que hi ha a «{r}»",
                    "Shared folder «{n}» in «{m}»: the machine will be able to read and change what is in «{r}»"),
    "c_quitar_carpeta": ("Carpeta compartida «{n}» de «{m}»: se quita (la carpeta de tu PC no se toca)",
                         "Carpeta compartida «{n}» de «{m}»: es treu (la carpeta del teu PC no es toca)",
                         "Shared folder «{n}» of «{m}»: removed (the folder on your PC is not touched)"),
    "c_instantanea": ("Instantánea «{n}» de «{m}»", "Instantània «{n}» de «{m}»", "Snapshot «{n}» of «{m}»"),
    "c_clonar": ("Copia completa de «{m}» llamada «{n}» (unos {gb} GB)", "Còpia completa de «{m}» anomenada «{n}» (uns {gb} GB)",
                 "Full copy of «{m}» called «{n}» (about {gb} GB)"),
    "c_clonar_enlazado": ("Clon enlazado de «{m}» llamado «{n}», desde la instantánea «{s}» (ocupa poco)",
                          "Clon enllaçat de «{m}» anomenat «{n}», des de la instantània «{s}» (ocupa poc)",
                          "Linked clone of «{m}» called «{n}», from snapshot «{s}» (takes little space)"),
    "c_exportar": ("Exportar «{m}» a «{r}» (unos {gb} GB como mucho)", "Exportar «{m}» a «{r}» (uns {gb} GB com a molt)",
                   "Export «{m}» to «{r}» (about {gb} GB at most)"),
    "c_importar": ("Importar «{r}» como la máquina «{n}» (memoria: {mem}; {cpus}; discos: {discos})",
                   "Importar «{r}» com la màquina «{n}» (memòria: {mem}; {cpus}; discos: {discos})",
                   "Import «{r}» as the machine «{n}» (memory: {mem}; {cpus}; disks: {discos})"),
    # (una red NAT de menos de 16 direcciones se queda con el reparto de VirtualBox: no se promete ningún rango)
    "c_red_nat": ("Red NAT nueva «{n}» ({red}) con DHCP: las direcciones las reparte VirtualBox",
                  "Xarxa NAT nova «{n}» ({red}) amb DHCP: les adreces les reparteix VirtualBox",
                  "New NAT network «{n}» ({red}) with DHCP: VirtualBox hands out the addresses"),
    "c_red_nat_sin": ("Red NAT nueva «{n}» ({red}) sin DHCP: cada máquina lleva su dirección puesta a mano",
                      "Xarxa NAT nova «{n}» ({red}) sense DHCP: cada màquina porta la seva adreça posada a mà",
                      "New NAT network «{n}» ({red}) without DHCP: each machine gets its address set by hand"),
    "c_red_nat_dhcp": ("La red NAT «{n}» ({red}) ya existe: le activo el DHCP", "La xarxa NAT «{n}» ({red}) ja existeix: li activo el DHCP",
                       "The NAT network «{n}» ({red}) exists: I turn its DHCP on"),
    "c_red_nat_sin_dhcp": ("La red NAT «{n}» ({red}) ya existe: le apago el DHCP",
                           "La xarxa NAT «{n}» ({red}) ja existeix: li apago el DHCP",
                           "The NAT network «{n}» ({red}) exists: I turn its DHCP off"),
    "c_red_nat_rango": ("Red NAT nueva «{n}» ({red}) con DHCP de la {de} a la {a}",
                        "Xarxa NAT nova «{n}» ({red}) amb DHCP de la {de} a la {a}",
                        "New NAT network «{n}» ({red}) with DHCP from {de} to {a}"),
    "c_red_nat_dhcp_rango": ("La red NAT «{n}» ({red}) ya existe: le activo el DHCP, de la {de} a la {a}",
                             "La xarxa NAT «{n}» ({red}) ja existeix: li activo el DHCP, de la {de} a la {a}",
                             "The NAT network «{n}» ({red}) exists: I turn its DHCP on, from {de} to {a}"),
    "c_red_nat_pongo_rango": ("La red NAT «{n}» ({red}) ya existe con DHCP: le pongo el reparto de la {de} a la {a}",
                              "La xarxa NAT «{n}» ({red}) ja existeix amb DHCP: li poso el repartiment de la {de} a la {a}",
                              "The NAT network «{n}» ({red}) exists with DHCP: I set it to hand out from {de} to {a}"),
    "c_red_nat_quito_srv": ("La red NAT «{n}» ({red}) ya existe sin DHCP: le quito el servidor DHCP que le quedaba",
                            "La xarxa NAT «{n}» ({red}) ja existeix sense DHCP: li trec el servidor DHCP que li quedava",
                            "The NAT network «{n}» ({red}) exists without DHCP: I remove the DHCP server it still had"),
    "y_quito_srv": (", y le quito el servidor DHCP que quedaba de antes", ", i li trec el servidor DHCP que quedava d'abans",
                    ", and I remove the DHCP server left over from before"),
    "y_su_srv": (" (y su servidor DHCP)", " (i el seu servidor DHCP)", " (and its DHCP server)"),
    "sin_rango": ("La red NAT «{n}» ({red}) está creada y con DHCP, pero no he podido ponerle el reparto de la {de} a la "
                  "{a}: {dice}. {queda}",
                  "La xarxa NAT «{n}» ({red}) està creada i amb DHCP, però no li he pogut posar el repartiment de la {de} "
                  "a la {a}: {dice}. {queda}",
                  "The NAT network «{n}» ({red}) is created and has DHCP, but I could not set it to hand out from {de} "
                  "to {a}: {dice}. {queda}"),
    "no_veo_rango": ("VirtualBox dice que sí, pero al volver a mirar no lo veo",
                     "VirtualBox diu que sí, però en tornar a mirar no ho veig",
                     "VirtualBox says yes, but when I look again I don't see it"),
    "no_leo_dhcp": ("no puedo leer los servidores DHCP de VirtualBox", "no puc llegir els servidors DHCP de VirtualBox",
                    "I can't read VirtualBox's DHCP servers"),
    "queda_defecto": ("Las direcciones las reparte VirtualBox con su rango por defecto.",
                      "Les adreces les reparteix VirtualBox amb el seu rang per defecte.",
                      "VirtualBox hands out the addresses with its default range."),
    "queda_rango": ("Ahora reparte de la {de} a la {a}.", "Ara reparteix de la {de} a la {a}.",
                    "It now hands out from {de} to {a}."),
    "queda_no_se": ("No sé qué rango reparte ahora.", "No sé quin rang reparteix ara.",
                    "I don't know which range it hands out now."),
    "queda_otro": ("Le ha quedado el servidor DHCP de otra red con el mismo nombre ({ip}): no sé qué reparte.",
                   "Li ha quedat el servidor DHCP d'una altra xarxa amb el mateix nom ({ip}): no sé què reparteix.",
                   "It still has the DHCP server of another network with the same name ({ip}): I don't know what it "
                   "hands out."),
    "queda_apagado": ("Su servidor DHCP está apagado: puede que no reparta direcciones.",
                      "El seu servidor DHCP està apagat: potser no reparteix adreces.",
                      "Its DHCP server is off: it may not hand out any address."),
    # (para que el servidor DHCP en marcha coja el reparto nuevo: «dhcpserver restart», que no para la red; medido)
    "y_reinicio": (", y reinicio su servidor DHCP para que se note sin parar la red",
                   ", i reinicio el seu servidor DHCP perquè es noti sense aturar la xarxa",
                   ", and I restart its DHCP server so it takes effect without stopping the network"),
    "y_al_arrancar": (" (la red no está en marcha: lo cogerá cuando arranque)",
                      " (la xarxa no està en marxa: l'agafarà quan arrenqui)",
                      " (the network is not running: it will use it when it starts)"),
    # (la red en marcha y su servidor DHCP sin funcionar: el reparto no empieza hasta que la red vuelva a arrancar; medido)
    "aviso_en_marcha": (" Ojo: la red está en marcha y su servidor DHCP no: el reparto empezará cuando la red vuelva a "
                        "arrancar (al apagar y encender las máquinas que la usan).",
                        " Compte: la xarxa està en marxa i el seu servidor DHCP no: el repartiment començarà quan la "
                        "xarxa torni a arrencar (en apagar i engegar les màquines que la fan servir).",
                        " Careful: the network is running and its DHCP server is not: it will start handing out "
                        "addresses when the network starts again (when the machines that use it are shut down and "
                        "started again)."),
    "aviso_no_se_si_en_marcha": (" Si la red está en marcha, el reparto empezará cuando vuelva a arrancar.",
                                 " Si la xarxa està en marxa, el repartiment començarà quan torni a arrencar.",
                                 " If the network is running, it will start handing out addresses when it starts "
                                 "again."),
    "sin_reinicio": (" No he podido reiniciar su servidor DHCP ({dice}): el cambio se notará cuando la red vuelva a "
                     "arrancar.",
                     " No he pogut reiniciar el seu servidor DHCP ({dice}): el canvi es notarà quan la xarxa torni a "
                     "arrencar.",
                     " I couldn't restart its DHCP server ({dice}): the change applies when the network starts again."),
    # (un reparto que no es el nuestro ni el de fábrica de VirtualBox lo ha puesto alguien a mano: no se toca)
    "a_mano_ya": ("La red NAT «{n}» ({red}) ya tiene DHCP, de la {de} a la {a}: no lo cambio porque lo ha puesto alguien "
                  "a mano.",
                  "La xarxa NAT «{n}» ({red}) ja té DHCP, de la {de} a la {a}: no el canvio perquè l'ha posat algú a mà.",
                  "The NAT network «{n}» ({red}) already has DHCP, from {de} to {a}: I don't change it because someone "
                  "set it by hand."),
    "y_a_mano": (". Su servidor DHCP reparte de la {de} a la {a}: no lo cambio porque lo ha puesto alguien a mano",
                 ". El seu servidor DHCP reparteix de la {de} a la {a}: no el canvio perquè l'ha posat algú a mà",
                 ". Its DHCP server hands out from {de} to {a}: I don't change it because someone set it by hand"),
    "c_red_nat_con": ("Red NAT nueva «{n}» ({red}) con DHCP", "Xarxa NAT nova «{n}» ({red}) amb DHCP",
                      "New NAT network «{n}» ({red}) with DHCP"),
    "c_red_nat_enciendo": ("La red NAT «{n}» ({red}) ya existe con DHCP: le enciendo su servidor DHCP, que estaba apagado",
                           "La xarxa NAT «{n}» ({red}) ja existeix amb DHCP: li engego el servidor DHCP, que estava apagat",
                           "The NAT network «{n}» ({red}) exists with DHCP: I turn on its DHCP server, which was off"),
    "y_enciendo": (", y le enciendo su servidor DHCP, que estaba apagado", ", i li engego el servidor DHCP, que estava apagat",
                   ", and I turn on its DHCP server, which was off"),
    "no_enciendo": ("La red NAT «{n}» ({red}) tiene DHCP, pero no he podido encender su servidor DHCP: {dice}. {queda}",
                    "La xarxa NAT «{n}» ({red}) té DHCP, però no he pogut engegar el seu servidor DHCP: {dice}. {queda}",
                    "The NAT network «{n}» ({red}) has DHCP, but I couldn't turn on its DHCP server: {dice}. {queda}"),
    "queda_red_parada": ("la red NAT «{n}», parada (no la he quitado)", "la xarxa NAT «{n}», aturada (no l'he treta)",
                         "the NAT network «{n}», stopped (not removed)"),
    "queda_red_parada_srv": ("la red NAT «{n}» y su servidor DHCP, parados (no los he quitado)",
                             "la xarxa NAT «{n}» i el seu servidor DHCP, aturats (no els he tret)",
                             "the NAT network «{n}» and its DHCP server, stopped (not removed)"),
    "queda_srv_parado": ("el servidor DHCP de la red «{n}», parado (volverá a repartir cuando la red vuelva a arrancar)",
                         "el servidor DHCP de la xarxa «{n}», aturat (tornarà a repartir quan la xarxa torni a arrencar)",
                         "the DHCP server of network «{n}», stopped (it will hand out addresses again when the network "
                         "starts again)"),
    "queda_srv_parado_si": ("el servidor DHCP de la red «{n}», parado si la red estaba en marcha (volverá a repartir "
                            "cuando la red vuelva a arrancar)",
                            "el servidor DHCP de la xarxa «{n}», aturat si la xarxa estava en marxa (tornarà a "
                            "repartir quan la xarxa torni a arrencar)",
                            "the DHCP server of network «{n}», stopped if the network was running (it will hand out "
                            "addresses again when the network starts again)"),
    "v_con_rango": ("{red}, con DHCP de la {de} a la {a}", "{red}, amb DHCP de la {de} a la {a}",
                    "{red}, with DHCP from {de} to {a}"),
    "v_con_dhcp": ("{red}, con DHCP", "{red}, amb DHCP", "{red}, with DHCP"),
    "v_sin_dhcp": ("{red}, sin DHCP", "{red}, sense DHCP", "{red}, without DHCP"),
    "q_dhcp": ("el DHCP", "el DHCP", "the DHCP"),
    "c_quitar_red": ("Quitar la red «{n}» de VirtualBox", "Treure la xarxa «{n}» de VirtualBox", "Remove network «{n}» from VirtualBox"),
    "c_hostonly": ("Red solo anfitrión nueva ({ip}/24) con DHCP de la {de} a la {a}",
                   "Xarxa només amfitrió nova ({ip}/24) amb DHCP de la {de} a la {a}",
                   "New host-only network ({ip}/24) with DHCP from {de} to {a}"),
    "c_encender": ("Encender «{m}»", "Encendre «{m}»", "Start «{m}»"),
    "c_apagar": ("Apagar «{m}» de forma ordenada", "Apagar «{m}» de manera ordenada", "Shut down «{m}» properly"),
    "a_apagar": (" (se cerrarán los programas abiertos dentro: si hay algo sin guardar, guárdalo antes)",
                 " (es tancaran els programes oberts a dins: si hi ha res sense desar, desa-ho abans)",
                 " (the programs open inside will close: save any unsaved work first)"),
    "c_guardar_estado": ("Guardar el estado de «{m}» y pararla (luego sigue donde estaba)",
                         "Desar l'estat de «{m}» i aturar-la (després continua on era)",
                         "Save the state of «{m}» and stop it (later it carries on where it was)"),
    "c_reanudar": ("Reanudar «{m}», que estaba en pausa", "Reprendre «{m}», que estava en pausa", "Resume «{m}», which was paused"),
    "c_quitar_lista": ("Quitar «{m}» de la lista de VirtualBox (sus archivos se quedan en «{r}» y se puede volver a añadir)",
                       "Treure «{m}» de la llista de VirtualBox (els seus fitxers es queden a «{r}» i es pot tornar a afegir)",
                       "Remove «{m}» from the VirtualBox list (its files stay in «{r}» and it can be added back)"),
    "c_raton": ("{que}: {antes} → {ahora} (va mejor con el puntero)", "{que}: {antes} → {ahora} (va millor amb el punter)",
                "{que}: {antes} → {ahora} (works better with the pointer)"),
    # los de nivel 2: qué se hace y, aparte, qué se pierde
    "c_restaurar": ("Volver «{m}» a la instantánea «{n}»", "Tornar «{m}» a la instantània «{n}»", "Restore «{m}» to snapshot «{n}»"),
    "p_restaurar": ("Se pierde todo lo hecho en la máquina desde esa instantánea. No se puede deshacer.",
                    "Es perd tot el que s'ha fet a la màquina des d'aquella instantània. No es pot desfer.",
                    "Everything done in the machine since that snapshot is lost. It can't be undone."),
    "c_borrar_instantanea": ("Borrar la instantánea «{n}» de «{m}»", "Esborrar la instantània «{n}» de «{m}»",
                             "Delete snapshot «{n}» of «{m}»"),
    "p_borrar_instantanea": ("Ya no se podrá volver a ese punto.", "Ja no es podrà tornar a aquell punt.",
                             "It won't be possible to go back to that point."),
    "c_apagar_forzado": ("Apagar «{m}» a la fuerza", "Apagar «{m}» a la força", "Power off «{m}» by force"),
    "p_apagar_forzado": ("Es como quitarle el enchufe: se pierde lo no guardado y el disco puede quedar mal.",
                         "És com treure-li l'endoll: es perd el que no s'hagi desat i el disc pot quedar malament.",
                         "It is like pulling the plug: unsaved work is lost and the disk may be left damaged."),
    "c_reiniciar": ("Reiniciar «{m}» de golpe", "Reiniciar «{m}» de cop", "Reset «{m}» at once"),
    "p_reiniciar": ("Es como pulsar el botón de reinicio: se pierde lo no guardado.",
                    "És com prémer el botó de reinici: es perd el que no s'hagi desat.",
                    "It is like pressing the reset button: unsaved work is lost."),
    "c_descartar_estado": ("Descartar el estado guardado de «{m}»", "Descartar l'estat desat de «{m}»",
                           "Discard the saved state of «{m}»"),
    "p_descartar_estado": ("Se pierde lo que tenía abierto.", "Es perd el que tenia obert.", "What was open is lost."),
    "c_quitar_disco": ("Quitar el disco «{d}» de «{m}»", "Treure el disc «{d}» de «{m}»", "Remove disk «{d}» from «{m}»"),
    "p_quitar_disco": ("La máquina deja de ver ese disco y lo que tiene (el archivo se queda y se puede volver a conectar).",
                       "La màquina deixa de veure aquest disc i el que té (el fitxer es queda i es pot tornar a connectar).",
                       "The machine stops seeing that disk and what is on it (the file stays and can be attached again)."),
    "c_borrar_disco": ("Borrar el archivo de disco «{d}» ({gb} GB)", "Esborrar el fitxer de disc «{d}» ({gb} GB)",
                       "Delete the disk file «{d}» ({gb} GB)"),
    "p_borrar_disco": ("Se pierde lo que tiene. No se puede deshacer.", "Es perd el que té. No es pot desfer.",
                       "What is on it is lost. It can't be undone."),
    "c_borrar": ("Borrar del disco «{m}» (su carpeta, «{r}»)", "Esborrar del disc «{m}» (la seva carpeta, «{r}»)",
                 "Delete «{m}» from the disk (its folder, «{r}»)"),
    "p_borrar": ("Se borran sus discos ({k}, {gb} GB), sus instantáneas ({s}) y su configuración. No se puede deshacer.",
                 "S'esborren els seus discos ({k}, {gb} GB), les seves instantànies ({s}) i la seva configuració. No es "
                 "pot desfer.",
                 "Its disks ({k}, {gb} GB), its snapshots ({s}) and its settings are deleted. It can't be undone."),
    "p_quitar_red": ("La usan {maquinas}, que se quedarán sin esa red.", "La fan servir {maquinas}, que es quedaran sense "
                     "aquesta xarxa.", "It is used by {maquinas}, which will be left without that network."),
    # mirar
    "m_ficha": ("«{m}» ({sistema}): {estado}. Memoria {mem} MB, {cpus}, vídeo {vram} MB, firmware {fw}, ratón: {raton}.",
                "«{m}» ({sistema}): {estado}. Memòria {mem} MB, {cpus}, vídeo {vram} MB, firmware {fw}, ratolí: {raton}.",
                "«{m}» ({sistema}): {estado}. Memory {mem} MB, {cpus}, video {vram} MB, firmware {fw}, mouse: {raton}."),
    "m_arranque": ("Arranque: {lista}. Portapapeles: {clip}. Arrastrar: {dnd}.",
                   "Arrencada: {lista}. Porta-retalls: {clip}. Arrossegar: {dnd}.",
                   "Boot: {lista}. Clipboard: {clip}. Drag and drop: {dnd}."),
    "m_adaptador": ("Adaptador {n}: {red}, cable {cable}, MAC {mac}.", "Adaptador {n}: {red}, cable {cable}, MAC {mac}.",
                    "Adapter {n}: {red}, cable {cable}, MAC {mac}."),
    "m_sin_red": ("Sin adaptadores de red.", "Sense adaptadors de xarxa.", "No network adapters."),
    "m_discos": ("Discos y DVD: {lista}.", "Discs i DVD: {lista}.", "Disks and DVD: {lista}."),
    "m_reglas": ("Reglas de puertos: {lista}.", "Regles de ports: {lista}.", "Port forwarding: {lista}."),
    "m_carpetas": ("Carpetas compartidas: {lista}.", "Carpetes compartides: {lista}.", "Shared folders: {lista}."),
    "m_instantaneas": ("Instantáneas: {lista}.", "Instantànies: {lista}.", "Snapshots: {lista}."),
    "m_sin_instantaneas": ("«{m}» no tiene instantáneas.", "«{m}» no té instantànies.", "«{m}» has no snapshots."),
    "m_actual": (" (la actual)", " (l'actual)", " (current)"),
    "m_sistemas": ("Sistemas que conoce VirtualBox: {lista}.", "Sistemes que coneix VirtualBox: {lista}.",
                   "Systems VirtualBox knows: {lista}."),
    "m_espacio": ("En «{r}» quedan {libre} GB libres.", "A «{r}» queden {libre} GB lliures.", "«{r}» has {libre} GB free."),
    "m_redes_nat": ("Redes NAT: {lista}.", "Xarxes NAT: {lista}.", "NAT networks: {lista}."),
    "m_redes_ho": ("Redes solo anfitrión: {lista}.", "Xarxes només amfitrió: {lista}.", "Host-only networks: {lista}."),
    "m_redes_int": ("Redes internas en uso: {lista}.", "Xarxes internes en ús: {lista}.", "Internal networks in use: {lista}."),
    "m_redes_puente": ("Tarjetas para el puente: {lista}.", "Targetes per al pont: {lista}.", "Cards for bridging: {lista}."),
    "m_ninguna": ("ninguna", "cap", "none"),
    "m_usan": (" (la usan: {lista})", " (la fan servir: {lista})", " (used by: {lista})"),
    "m_additions": ("Guest Additions: {si}.", "Guest Additions: {si}.", "Guest Additions: {si}."),
    "si": ("sí", "sí", "yes"), "no": ("no", "no", "no"),
}


def _t(clave, idioma="es", **kw):
    """El texto `clave` en el idioma del alumno (castellano si no se sabe), con sus huecos rellenados."""
    es, ca, en = T[clave]
    return {"es": es, "ca": ca, "en": en}.get(idioma, es).format(**kw)


# ---------------------------------------------------------------- lo único que llama a VBoxManage


def _vbox(args, timeout=30, avance=None):
    """ÚNICA función del módulo que llama a VBoxManage (y a subprocess). `args` es una lista de argumentos, nunca un
    texto para la consola. Con `avance` (una función que recibe 0-100) se lee el «10%…20%…» de las órdenes largas.
    Devuelve (ha ido bien, lo que ha escrito, el error). Bajo las pruebas solo se llega a VBoxManage si `subprocess.run`
    (o `Popen`, con avance) es un doble: la de verdad, nunca (como host.py)."""
    orden = ["VBoxManage", *[str(a) for a in args]]
    real = subprocess.run if avance is None else subprocess.Popen
    if os.environ.get("SCRIPTS_ASIX_PRUEBAS") and getattr(real, "__module__", "") == "subprocess":
        raise AssertionError(_PRUEBAS)
    env = pc.entorno_limpio()
    try:
        if avance is None:
            r = subprocess.run(orden, capture_output=True, text=True, errors="replace", timeout=timeout,
                               stdin=subprocess.DEVNULL, env=env)
            return r.returncode == 0, r.stdout, r.stderr.strip()
        p = subprocess.Popen(orden, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        trozos = {"out": [], "err": []}

        def leer(flujo, donde):
            while True:
                b = flujo.read1(4096) if hasattr(flujo, "read1") else flujo.read(4096)
                if not b:
                    return
                trozos[donde].append(b)
                for cifra in re.findall(rb"(\d{1,3})%", b):
                    try:
                        avance(min(100, int(cifra)))
                    except Exception:  # noqa: BLE001  (el avance es solo para enseñar)
                        pass

        hilos = [threading.Thread(target=leer, args=(p.stdout, "out"), daemon=True),
                 threading.Thread(target=leer, args=(p.stderr, "err"), daemon=True)]
        for h in hilos:
            h.start()
        try:
            p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
            raise
        for h in hilos:
            h.join(5)
        texto = lambda k: b"".join(trozos[k]).decode("utf-8", "replace")  # noqa: E731
        return p.returncode == 0, texto("out"), texto("err").strip()
    except subprocess.TimeoutExpired:
        return False, "", ERR_TIEMPO
    except FileNotFoundError:
        return False, "", ERR_FALTA
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        return False, "", str(e)


# ---------------------------------------------------------------- leer lo que dice VirtualBox


def _comillas(s):
    """Dónde hay comillas de verdad en el trozo (VirtualBox escribe «\\"» las comillas de dentro de un valor)."""
    sitios, k = [], 0
    while k < len(s):
        if s[k] == "\\":
            k += 2
            continue
        if s[k] == '"':
            sitios.append(k)
        k += 1
    return sitios


def _cierra_comillas(s):
    """¿Acaba el trozo en unas comillas de cierre?"""
    s = s.rstrip()
    return bool(s) and _comillas(s)[-1:] == [len(s) - 1]


def _info(m):
    """Lo que VirtualBox tiene apuntado de una máquina (showvminfo): {clave: valor}. Vacío si no existe o no contesta.
    Las reglas de puertos («Forwarding(N)», que se repiten de un adaptador a otro) van todas en la lista "_reglas"."""
    ok, out, _err = _vbox(["showvminfo", m, "--machinereadable"], 20)
    info = {}
    if not ok:
        return info
    largo = False      # (dentro de un valor de varias líneas, como la descripción: texto libre, sus líneas no son claves)
    for linea in out.splitlines():
        if largo:
            largo = not _cierra_comillas(linea)
            continue
        k, sep, v = linea.partition("=")
        if not sep or not k:
            continue
        k, v = k.strip(), v.strip()
        if len(k) >= 2 and k[0] == k[-1] == '"':
            k = k[1:-1]
        if v.startswith('"') and not _comillas(v[1:]):      # (abre comillas y no las cierra en esta línea)
            largo = True
            info.setdefault(k, v[1:])
            continue
        if len(v) >= 2 and v[0] == v[-1] == '"':
            v = v[1:-1]
        if k.startswith("Forwarding("):
            info.setdefault("_reglas", []).append(v)
        else:
            info.setdefault(k, v)      # la primera vez es la buena: la descripción es texto libre y va detrás
    return info


def _promiscuo(m):
    """{adaptador: modo} del modo promiscuo, que solo sale en la ficha para personas (`showvminfo` sin más)."""
    ok, out, _err = _vbox(["showvminfo", m], 20)
    return {int(n): modo for n, modo in re.findall(r"^NIC (\d+):.*?Promisc Policy: ([\w-]+)", out if ok else "", re.M)}


def _maquinas():
    """[(nombre, uuid)] de todas las máquinas registradas."""
    ok, out, _err = _vbox(["list", "vms"], 20)
    return re.findall(r'^"(.*)" \{([0-9a-fA-F-]{36})\}\s*$', out if ok else "", re.M)


def _resolver(nombre):
    """(nombre, uuid) de la máquina con ese nombre (igual, o igual sin mirar mayúsculas si solo hay una) o ese UUID."""
    lista = _maquinas()
    for n, u in lista:
        if n == nombre or u.lower() == nombre.lower():
            return n, u
    casi = [x for x in lista if x[0].casefold() == nombre.casefold()]
    return casi[0] if len(casi) == 1 else None


def _clase(vmstate):
    """El estado de VirtualBox en cinco clases: apagada, encendida, pausada, guardada, colgada (o cambiando)."""
    if vmstate in ("poweroff", "aborted"):
        return "apagada"
    if vmstate == "running":
        return "encendida"
    if vmstate == "paused":
        return "pausada"
    if vmstate in ("saved", "aborted-saved"):
        return "guardada"
    if vmstate == "gurumeditation":
        return "colgada"
    return "cambiando" if vmstate else ""


def _estado_llano(vmstate, idioma):
    clave = "s_" + ("saved" if vmstate == "aborted-saved" else vmstate)
    return _t(clave, idioma) if clave in T else vmstate or "?"


def _lista(texto):
    """Pares «Clave: valor» de una salida de `list …` en bloques separados por una línea en blanco."""
    bloques, cur = [], {}
    for linea in texto.splitlines():
        if not linea.strip():
            if cur:
                bloques.append(cur)
            cur = {}
            continue
        k, sep, v = linea.partition(":")
        if sep:
            cur.setdefault(k.strip(), v.strip())
    if cur:
        bloques.append(cur)
    return bloques


def _natnets():
    """{nombre: {"red": "10.0.10.0/24", "dhcp": bool}} de las redes NAT de VirtualBox."""
    ok, out, _err = _vbox(["list", "natnets"], 20)
    return {b["Name"]: {"red": b.get("Network", ""), "dhcp": b.get("DHCP Server", b.get("DHCP Enabled", "")).lower()
                        in ("yes", "true")} for b in _lista(out if ok else "") if b.get("Name")}


def _dhcps():
    """{red: {"ip", "mascara", "de", "a", "activo"}} de los servidores DHCP de VirtualBox («list dhcpservers»), o None
    si VirtualBox no contesta. Cada servidor empieza en su renglón «NetworkName:» (el de una red NAT se llama como
    ella; el de una solo anfitrión, «HostInterfaceNetworking-vboxnetN»); detrás van sus opciones, que no se miran."""
    ok, out, _err = _vbox(["list", "dhcpservers"], 20)
    if not ok:
        return None
    claves = {"Dhcpd IP": "ip", "NetworkMask": "mascara", "LowerIPAddress": "de", "UpperIPAddress": "a", "Enabled": "activo"}
    servidores, cur = {}, None
    for linea in out.splitlines():
        k, sep, v = linea.partition(":")
        k, v = k.strip(), v.strip()
        if not sep:
            continue
        if k == "NetworkName":
            cur = servidores.setdefault(v, {"ip": "", "mascara": "", "de": "", "a": "", "activo": False})
        elif cur is not None and k in claves:
            cur[claves[k]] = v.lower() in ("yes", "true") if k == "Enabled" else v
    return servidores


def _procesos(nombre):
    """[argumentos] de cada proceso que se llama exactamente `nombre`, o None si no se puede saber (sin /proc). Se mira
    primero el NOMBRE del proceso (/proc/<pid>/comm) y solo de esos su línea de órdenes (/proc/<pid>/cmdline): un
    patrón sobre la línea entera casaría con cualquier programa que nombre la red. Solo lee: nunca para nada. También
    None si en ese /proc no sale este mismo programa (está vacío o es el de otro espacio de procesos: no se ve nada) o
    si uno con ese nombre sigue ahí y no deja leer su línea. Bajo las pruebas, nunca el /proc de verdad (revienta, como
    `_vbox`)."""
    if os.environ.get("SCRIPTS_ASIX_PRUEBAS") and os.path.realpath(PROC) == "/proc":
        raise AssertionError("una prueba ha intentado mirar los procesos de verdad")
    try:
        pids = [d for d in os.listdir(PROC) if d.isdigit()]
    except OSError:
        return None
    if str(os.getpid()) not in pids:
        return None
    out = []
    for pid in pids:
        try:
            with open(os.path.join(PROC, pid, "comm"), encoding="utf-8", errors="replace") as f:
                if f.read().rstrip("\n") != nombre:
                    continue
        except OSError:      # (se ha ido mientras se miraba)
            continue
        try:
            with open(os.path.join(PROC, pid, "cmdline"), "rb") as f:
                out.append([x.decode("utf-8", "replace") for x in f.read().split(b"\0") if x])
        except OSError:
            if os.path.isdir(os.path.join(PROC, pid)):      # (sigue ahí y no deja: no se sabe)
                return None
    return out


def _red_en_marcha(nombre):
    """¿Está en marcha la red NAT `nombre`? True si hay un proceso VBoxNetNAT con «--network» y ese nombre exacto (así
    lo lanza VirtualBox: «…/VBoxNetNAT --network <nombre>», medido), False si no, None si no se puede saber. Solo sirve
    para escoger la frase: nunca decide qué órdenes se mandan."""
    lineas = _procesos("VBoxNetNAT")
    if lineas is None:
        return None
    return any(a[i:i + 2] == ["--network", nombre] or a[i] == f"--network={nombre}" for a in lineas for i in range(len(a)))


def _rango_nat(red):
    """(servidor, primera, última) del reparto de una red NAT: el servidor en la .2 (la que usa VirtualBox: la .1 es la
    puerta de enlace y la .3 su servidor de nombres) y de la .100 a la .200 en una /24 o mayor; en una más pequeña, de
    la .4 a la penúltima (como vm.nat_network). None si tiene menos de 16 direcciones: se deja el reparto de VirtualBox."""
    base, tam = int(red.network_address), red.num_addresses
    if tam < 16:
        return None
    de, a = (base + 100, base + 200) if tam >= 256 else (base + 4, base + tam - 2)
    return tuple(str(ipaddress.ip_address(x)) for x in (base + 2, de, a))


def _srv_de_la_red(srv, red):
    """¿El servidor DHCP es de esta red (su dirección cae dentro)? Uno que quedó de otra red con el mismo nombre no lo
    es. La máscara no cuenta aquí: un reparto puesto a mano con otra máscara sigue siendo de esta red (y no se toca)."""
    try:
        return ipaddress.ip_address(srv["ip"]) in red
    except ValueError:
        return False


def _sin_servidor(nombre):
    """¿Se ve que la red `nombre` no tiene servidor DHCP? (si VirtualBox no deja leerlos, no se ve)"""
    servidores = _dhcps()
    return servidores is not None and nombre not in servidores


def _srv_bien(srv, red, rango):
    """¿El servidor es de esta red, está en la .2 (la de VirtualBox), con su máscara, reparte justo `rango` y está
    encendido?"""
    return bool(srv) and _srv_de_la_red(srv, red) and srv["ip"] == rango[0] and srv["mascara"] == str(red.netmask) \
        and (srv["de"], srv["a"]) == rango[1:] and srv["activo"]


def _de_solo_anfitrion(nombre):
    """¿Ese nombre es el del servidor DHCP de una red solo anfitrión («HostInterfaceNetworking-vboxnetN»)? Una red NAT
    que se llamara así tocaría ese servidor al ponerle o quitarle el suyo."""
    return nombre.casefold().startswith("hostinterfacenetworking-")


_EN_MARCHA = ("encendida", "pausada", "colgada", "cambiando")


def _rango_fabrica(red):
    """(primera, última) del reparto que pone VirtualBox solo al arrancar una red NAT con DHCP y sin servidor: su
    servidor en la .2, de red+3 a la penúltima (lo midió la tercera prueba real en una /24: de la .3 a la .254)."""
    base, ultima = int(red.network_address), int(red.broadcast_address)
    return str(ipaddress.ip_address(base + 3)), str(ipaddress.ip_address(ultima - 1))


def _plan_dhcp(nombre, red, rango, srv):
    """Las órdenes que dejan el servidor DHCP de la red NAT `nombre` como toca, y qué es: (órdenes, clase).
      · "nuevo": no hay servidor → «dhcpserver add» (servidor en la .2, `rango`, encendido).
      · "bien": es de esta red, en la .2, reparte `rango` y está encendido → nada.
      · "cambio": se pone el nuestro, siempre con UNA orden «dhcpserver modify» (el servidor no se quita ni se crea:
        quitado y creado con la red en marcha, la red ya no lo lleva de la mano y su proceso puede quedarse suelto e
        impedir que la red vuelva a arrancar; medido). Si es de esta red, en la .2, con su máscara, y reparte el nuestro
        (apagado) o el de fábrica, solo el rango («--enable» si estaba apagado; así salió bien en la prueba real). Si
        quedó de otra red con el mismo nombre (su dirección no cae en la red), o está fuera de la .2 o con otra máscara
        con el nuestro o el de fábrica, también la dirección y la máscara («--server-ip», «--netmask»: medido, cambian
        aunque venga de otra subred) y «--enable».
      · "a_mano": es de esta red con cualquier otro reparto: lo ha puesto alguien a mano y no se toca; si está apagado,
        solo se enciende («dhcpserver modify … --enable», medido).
    «dhcpserver add» solo cuando la red no tiene NINGÚN servidor; «stop» y «remove», nunca aquí (solo al quitar la red
    y en «sin DHCP»)."""
    servidor, de, a = rango
    nuevo = ["dhcpserver", "add", f"--network={nombre}", f"--server-ip={servidor}", f"--netmask={red.netmask}",
             f"--lower-ip={de}", f"--upper-ip={a}", "--enable"]
    rehacer = [["dhcpserver", "modify", f"--network={nombre}", f"--server-ip={servidor}", f"--netmask={red.netmask}",
                f"--lower-ip={de}", f"--upper-ip={a}", "--enable"]]
    if not srv:
        return [nuevo], "nuevo"
    if not _srv_de_la_red(srv, red):
        return rehacer, "cambio"
    reparto = (srv["de"], srv["a"])
    if reparto not in (rango[1:], _rango_fabrica(red)):
        return ([] if srv["activo"] else [["dhcpserver", "modify", f"--network={nombre}", "--enable"]]), "a_mano"
    if srv["ip"] != servidor or srv["mascara"] != str(red.netmask):
        return rehacer, "cambio"
    if reparto == rango[1:] and srv["activo"]:
        return [], "bien"
    return [["dhcpserver", "modify", f"--network={nombre}", f"--lower-ip={de}", f"--upper-ip={a}"]
            + ([] if srv["activo"] else ["--enable"])], "cambio"


def _sigue_a_mano(srv, antes, red):
    """¿El servidor sigue siendo el de esta red con el reparto puesto a mano que tenía (`antes`), y encendido?"""
    return bool(srv) and _srv_de_la_red(srv, red) and (srv["ip"], srv["mascara"], srv["de"], srv["a"]) == \
        (antes["ip"], antes["mascara"], antes["de"], antes["a"]) and srv["activo"]


def _reiniciar_srv(c, nombre):
    """«dhcpserver restart» de la red NAT `nombre`, para que su servidor coja lo nuevo sin parar la red (medido:
    «dhcpserver modify» solo cambia lo guardado). Nunca «natnetwork stop/start» (cortaría la red a las máquinas que la
    usan) ni «dhcpserver start» (arranca un servidor suelto que la red no lleva de la mano y con el que ya no vuelve a
    arrancar; medido). Devuelve "bien"; "no_va" si falla con «Failed to restart the server» (medido: su servidor no
    está funcionando ahora, esté o no la red en marcha; la frase la escoge `_cuando_entra`); o, si falla por otra
    cosa, el motivo (el cambio está puesto y comprobado, y se notará cuando la red vuelva a arrancar: la operación no
    falla por eso)."""
    args = ["dhcpserver", "restart", f"--network={nombre}"]
    c.vistas.append(c.ver(args))
    ok, out, err = _vbox(args, OPS[c.op].tope)
    if ok:
        return "bien"
    if "failed to restart the server" in f"{err}\n{out}".lower():
        return "no_va"
    return _traducir(err or out, c.idioma)[1].rstrip(".")


def _cuando_entra(c, nombre):
    """El cambio está puesto pero su servidor DHCP no está funcionando (el «restart» ha dicho «Failed to restart the
    server», o se acaba de crear el servidor en una red que ya existía: «dhcpserver add» no arranca nada, medido).
    Si la red está parada, lo cogerá al arrancar; si está en marcha, el reparto no empieza hasta que vuelva a arrancar.
    Devuelve (lo que va detrás del cambio, el aviso que va detrás de «Hecho y comprobado»)."""
    en_marcha = _red_en_marcha(nombre)
    if en_marcha is False:
        return c.t("y_al_arrancar"), ""
    return "", c.t("aviso_en_marcha" if en_marcha else "aviso_no_se_si_en_marcha")


def _volver_a_arrancar_srv(c, nombre):
    """Para deshacer un «dhcpserver stop» («sin DHCP» de una red que ya existía): no hay manera de volver a arrancar
    solo su servidor («dhcpserver restart» falla si no está funcionando, medido; y «dhcpserver start» no se manda
    nunca: lo dejaría suelto). "" si la red está parada (no se ha perdido nada: lo cogerá al arrancar); si no, lo que
    queda dicho en llano."""
    en_marcha = _red_en_marcha(nombre)
    if en_marcha is False:
        return ""
    return c.t("queda_srv_parado" if en_marcha else "queda_srv_parado_si", n=nombre)


def _quitar_srv_si_sigue(c, nombre):
    """Tras «natnetwork remove»: «dhcpserver remove» de su servidor si sigue en la lista (la prueba real vio que se
    queda). Si no se pueden leer los servidores, no se manda a ciegas: lo dice la comprobación de detrás."""
    servidores = _dhcps()
    if servidores is not None and nombre in servidores:
        c.mandar(["dhcpserver", "remove", f"--network={nombre}"])


def _hostonlys():
    """{vboxnetN: {"ip", "mascara", "dhcp"}} de las redes solo anfitrión."""
    ok, out, _err = _vbox(["list", "hostonlyifs"], 20)
    return {b["Name"]: {"ip": b.get("IPAddress", ""), "mascara": b.get("NetworkMask", ""),
                        "dhcp": b.get("DHCP", "").lower() in ("enabled", "yes")} for b in _lista(out if ok else "")
            if b.get("Name")}


def _puentes():
    """[{"nombre", "activa", "wifi"}] de las tarjetas de este ordenador a las que se puede pegar un puente."""
    ok, out, _err = _vbox(["list", "bridgedifs"], 20)
    return [{"nombre": b["Name"], "activa": b.get("Status", "").lower() == "up", "wifi": b.get("Wireless", "").lower() == "yes"}
            for b in _lista(out if ok else "") if b.get("Name")]


def _discos_registrados():
    """[{"uuid", "ruta", "mb"}] de los discos que VirtualBox tiene apuntados (list hdds)."""
    ok, out, _err = _vbox(["list", "hdds"], 30)
    out_ = []
    for b in _lista(out if ok else ""):
        if b.get("UUID") and b.get("Location"):
            mb = re.match(r"(\d+)", b.get("Capacity", ""))
            out_.append({"uuid": b["UUID"], "ruta": b["Location"], "mb": int(mb.group(1)) if mb else 0})
    return out_


def _sistemas():
    """[(identificador, descripción)] de los sistemas x86 que conoce VirtualBox."""
    ok, out, _err = _vbox(["list", "ostypes"], 20)
    hay = re.findall(r"^ID / Description:\s*(\S+) -- (.+?)\s*\n(?:.*\n)*?Architecture:\s*(.+)$", out if ok else "", re.M)
    return [(i, d) for i, d, arq in hay if arq.strip().lower().startswith("x86")]


def _carpeta_maquinas():
    """La carpeta de máquinas de VirtualBox (real), o "" si no la dice."""
    ok, out, _err = _vbox(["list", "systemproperties"], 20)
    m = re.search(r"^Default machine folder:\s*(.+?)\s*$", out if ok else "", re.M)
    return os.path.realpath(m.group(1)) if m and os.path.isabs(m.group(1)) else ""


def _iso_additions():
    """La ISO de las Guest Additions que dice VirtualBox («Default Guest Additions ISO» de list systemproperties), o ""
    si no la dice o no está en el ordenador. Se monta por su ruta entera: la palabra «additions» de storageattach solo
    vale si en ese puerto ya hay un lector (lo vio la prueba real)."""
    ok, out, _err = _vbox(["list", "systemproperties"], 20)
    m = re.search(r"^Default Guest Additions ISO:[ \t]*(.*?)\s*$", out if ok else "", re.M)
    ruta = m.group(1) if m else ""
    return ruta if ruta and os.path.isabs(ruta) and os.path.isfile(ruta) else ""


def _memoria_pc():
    """(total, disponible) en MB según /proc/meminfo; None donde no se sepa."""
    try:
        with open(MEMINFO, encoding="utf-8") as f:
            texto = f.read()
    except OSError:
        return None, None
    leer = lambda k: (int(m.group(1)) // 1024) if (m := re.search(rf"^{k}:\s+(\d+) kB", texto, re.M)) else None  # noqa: E731
    return leer("MemTotal"), leer("MemAvailable")


def _libre_gb(carpeta):
    try:
        return shutil.disk_usage(carpeta).free / 1024 ** 3
    except OSError:
        return None


def _gb(n, idioma):
    """Un número de GB para enseñar: «14,2» (con coma en castellano y catalán)."""
    s = f"{n:.1f}"
    return s if idioma == "en" else s.replace(".", ",")


def _dentro(ruta, raiz):
    """¿La ruta real `ruta` está dentro de la carpeta real `raiz` (o es ella)?"""
    return bool(raiz) and pc._dentro_de(ruta, raiz) is not None


def _plano(s):
    return unicodedata.normalize("NFD", str(s)).encode("ascii", "ignore").decode().lower().strip()


# ---------------------------------------------------------------- piezas de una máquina


def _controladoras(i):
    out, k = [], 0
    while f"storagecontrollername{k}" in i:
        num = lambda c: int(c) if str(c).isdigit() else 0  # noqa: E731
        out.append({"nombre": i[f"storagecontrollername{k}"], "tipo": i.get(f"storagecontrollertype{k}", ""),
                    "puertos": num(i.get(f"storagecontrollerportcount{k}", "")),
                    "max": num(i.get(f"storagecontrollermaxportcount{k}", ""))})
        k += 1
    return out


def _ranuras(i):
    """[{"ctl", "puerto", "disp", "clase": "hdd"|"dvd"|"fdd"|"vacia", "medio", "uuid"}] de las controladoras."""
    ctls = {c["nombre"]: c for c in _controladoras(i)}
    out = []
    for k, v in i.items():
        m = re.fullmatch(r"(.+)-(\d+)-(\d+)", k)
        if not m or m.group(1) not in ctls:
            continue
        ctl, p, d = m.group(1), int(m.group(2)), int(m.group(3))
        if v == "none":
            clase = "vacia"
        elif ctls[ctl]["tipo"] == "I82078":
            clase = "fdd"
        elif f"{ctl}-IsEjected-{p}-{d}" in i or v == "emptydrive":
            clase = "dvd"
        else:
            clase = "hdd"
        out.append({"ctl": ctl, "puerto": p, "disp": d, "clase": clase, "medio": v,
                    "uuid": i.get(f"{ctl}-ImageUUID-{p}-{d}", "")})
    return sorted(out, key=lambda r: (r["ctl"], r["puerto"], r["disp"]))


def _adaptador(i, n):
    tipo = i.get(f"nic{n}", "none") or "none"
    red = {"natnetwork": f"nat-network{n}", "intnet": f"intnet{n}", "bridged": f"bridgeadapter{n}",
           "hostonly": f"hostonlyadapter{n}"}.get(tipo)
    return {"n": n, "tipo": tipo, "red": i.get(red, "") if red else "", "cable": i.get(f"cableconnected{n}") == "on",
            "mac": i.get(f"macaddress{n}", "")}


def _reglas(i):
    """[{"nombre", "proto", "ip", "pp", "pm", "texto"}] de las reglas de puertos de la máquina."""
    out = []
    for r in i.get("_reglas", []):
        c = r.split(",")
        if len(c) == 6:
            out.append({"nombre": c[0], "proto": c[1], "ip": c[2], "pp": c[3], "pm": c[5], "texto": r})
    return out


def _carpetas(i):
    """{nombre: {"ruta", "transitoria"}} de las carpetas compartidas."""
    out = {}
    for k, v in i.items():
        m = re.fullmatch(r"SharedFolderName(Machine|Transient)Mapping(\d+)", k)
        if m:
            out[v] = {"ruta": i.get(f"SharedFolderPath{m.group(1)}Mapping{m.group(2)}", ""),
                      "transitoria": m.group(1) == "Transient"}
    return out


def _instantaneas(i):
    """[{"nombre", "uuid", "actual"}] de las instantáneas, en el orden del árbol."""
    actual = i.get("CurrentSnapshotUUID", "")
    out = []
    for k, v in i.items():
        m = re.fullmatch(r"SnapshotName((?:-\d+)*)", k)
        if m:
            u = i.get("SnapshotUUID" + m.group(1), "")
            out.append({"nombre": v, "uuid": u, "actual": bool(u) and u == actual})
    return out


def _additions(i):
    return bool(i.get("GuestAdditionsVersion")) or i.get("GuestAdditionsRunLevel", "0") not in ("", "0")


def _tamano(ruta):
    try:
        return os.path.getsize(ruta)
    except OSError:
        return 0


# ---------------------------------------------------------------- lo que no vale


class _NoVale(Exception):
    """Un dato no vale o una regla no deja: el resultado es `estado` con este texto."""

    def __init__(self, texto, estado="no_permitido", necesita=""):
        super().__init__(texto)
        self.texto, self.estado, self.necesita = texto, estado, necesita


class _Parar(Exception):
    """En `validar`, hasta aquí: los datos valen."""


_SINONIMOS_RED = {"nat": "nat", "puente": "bridged", "pont": "bridged", "bridged": "bridged", "bridge": "bridged",
                  "adaptadorpuente": "bridged", "adaptadorpont": "bridged", "intnet": "intnet", "redinterna": "intnet",
                  "xarxainterna": "intnet", "interna": "intnet", "internal": "intnet", "internalnetwork": "intnet",
                  "hostonly": "hostonly", "soloanfitrion": "hostonly", "nomesamfitrio": "hostonly", "anfitrion": "hostonly",
                  "natnetwork": "natnetwork", "rednat": "natnetwork", "xarxanat": "natnetwork", "natnet": "natnetwork",
                  "ninguno": "none", "ninguna": "none", "none": "none", "sinred": "none", "cap": "none",
                  "sensexarxa": "none", "nonetwork": "none", "desactivado": "none"}
_BOOT = {"disco": "disk", "disc": "disk", "disk": "disk", "hdd": "disk", "discoduro": "disk", "dvd": "dvd", "cd": "dvd",
         "cdrom": "dvd", "iso": "dvd", "red": "net", "xarxa": "net", "net": "net", "network": "net", "pxe": "net",
         "disquete": "floppy", "disquet": "floppy", "floppy": "floppy"}
_CLIP = {"desactivado": "disabled", "desactivat": "disabled", "disabled": "disabled", "off": "disabled", "no": "disabled",
         "ninguno": "disabled", "hosttoguest": "hosttoguest", "pcamaquina": "hosttoguest", "delpcalamaquina": "hosttoguest",
         "delpcalamaquina.": "hosttoguest", "guesttohost": "guesttohost", "maquinaapc": "guesttohost",
         "delamaquinaalpc": "guesttohost", "bidirectional": "bidirectional", "bidireccional": "bidirectional",
         "bidireccionals": "bidirectional", "losdos": "bidirectional", "ambos": "bidirectional", "both": "bidirectional",
         "enlosdossentidos": "bidirectional", "enelsdossentits": "bidirectional", "si": "bidirectional", "on": "bidirectional"}
_PROMISC = {"deny": "deny", "denegar": "deny", "no": "deny", "off": "deny", "allowvms": "allow-vms",
            "maquinas": "allow-vms", "solomaquinas": "allow-vms", "permitirmaquinas": "allow-vms", "vms": "allow-vms",
            "nomesmaquines": "allow-vms", "allowall": "allow-all", "todo": "allow-all", "todos": "allow-all",
            "tot": "allow-all", "all": "allow-all", "permitirtodo": "allow-all", "si": "allow-all"}
_CABLE = {"on": True, "si": True, "sí": True, "conectado": True, "connectat": True, "connected": True, "true": True,
          "1": True, "off": False, "no": False, "desconectado": False, "desconnectat": False, "disconnected": False,
          "false": False, "0": False}
_DHCP = {"on": True, "si": True, "dhcp": True, "condhcp": True, "ambdhcp": True, "withdhcp": True, "encendido": True,
         "activado": True, "activat": True, "true": True, "1": True,
         "off": False, "no": False, "sindhcp": False, "sensedhcp": False, "withoutdhcp": False, "nodhcp": False,
         "apagado": False, "desactivado": False, "desactivat": False, "false": False, "0": False}
# Palabras con las que el alumno pide escritura en una carpeta compartida (solo las claras: «cambiar» o «guardar»
# sueltos pueden hablar de otra cosa) y las que dicen lo contrario («sin escritura», «solo lectura»)
_ESCRITURA = re.compile(r"(?i)\b(escritura|escribir|escriba|escriure|escrigui|escriptura|write|writable|writing)\b")
_SIN_ESCRITURA = re.compile(r"(?i)\b(sin|sense|without|no|ni|not)\s+(?:[\w']+\s+){0,3}?(escritura|escribir|escriba|"
                            r"escriure|escrigui|escriptura|write|writable|writing)\b|"
                            r"\b(solo|sólo|només|nomes|only)\s+(de\s+)?(lectura|leer|llegir|read)\b|\bread[- ]?only\b")
# Lo mínimo que piden algunos sistemas (para avisar, no para impedir)
_MEMORIA_RECOMENDADA = (("Windows11", 4096), ("Windows2022", 2048), ("Windows2019", 2048), ("Windows10", 2048))
_DISCO_POR_DEFECTO = (("Windows11", 64), ("Windows", 50))
_SISTEMA_ALIAS = {"kali": "Debian_64", "kali linux": "Debian_64"}


def _clave(s):
    return re.sub(r"[\s_\-./]", "", _plano(s))


# ---------------------------------------------------------------- una operación en marcha


class _Op:
    """Lo que dura una operación: los datos, la máquina, las órdenes que se mandan y el idioma de los textos."""

    def __init__(self, op, datos, idioma, textos, modo, avance):
        self.op, self.modo, self.avance = op, modo, avance
        self.d = dict(datos) if isinstance(datos, dict) else {}
        self.idioma = idioma if idioma in IDIOMAS else "es"
        self.textos = None if textos is None else [str(t or "") for t in textos]
        self.nombre = self.uuid = ""
        self.i = {}
        self.vistas = []       # las órdenes de cambio mandadas (o previstas), como se enseñan
        self.nombres = {}      # uuid → nombre, para enseñar la orden con el nombre
        self.nivel = OPS[op].nivel
        self._carpeta = None
        self.deshacer = []     # lo que deshace cada orden ya hecha de esta operación (si una posterior falla)

    # ---- textos y resultado
    def t(self, clave, **kw):
        return _t(clave, self.idioma, **kw)

    def res(self, estado, texto, antes="", ahora="", necesita="", datos=None):
        return {"ok": estado in _BIEN, "estado": estado, "op": self.op, "maquina": self.nombre, "nivel": self.nivel,
                "texto": pc._ocultar(texto), "antes": antes, "ahora": ahora, "orden": "\n".join(self.vistas),
                "necesita": necesita, "datos": datos or {}}

    def corta(self, ruta):
        """Cómo se enseña una ruta: «~/VirtualBox VMs/UbuntuSrv/UbuntuSrv.vdi» (nunca la absoluta ni el usuario)."""
        return pc._mostrar_ruta(os.path.realpath(ruta))

    def ver(self, args):
        """La orden tal como se enseña: con el nombre de la máquina en vez del UUID y las rutas cortas."""
        partes = []
        for a in args:
            a = str(a)
            if a in self.nombres:
                a = self.nombres[a]
            else:
                k, sep, v = a.partition("=")
                if sep and os.path.isabs(v):
                    a = f"{k}={self.corta(v)}"
                elif os.path.isabs(a):
                    a = self.corta(a)
            partes.append(shlex.quote(a))
        return "VBoxManage " + " ".join(partes)

    # ---- datos
    def texto(self, clave, que, obligatorio=True, tope=200):
        v = self.d.get(clave)
        if v is None or (isinstance(v, str) and not v.strip()):
            if obligatorio:
                raise _NoVale(self.t("dato_falta", que=self.t(que)))
            return ""
        v = str(v).strip()
        if len(v) > tope or any(ord(c) < 32 or ord(c) == 127 for c in v):
            raise _NoVale(self.t("dato_raro", v=v[:40], que=self.t(que)))
        return v

    def nombre_nuevo(self, claves=("nombre",), patron=_NOMBRE_MAQUINA, mensaje="nombre_mal"):
        v = next((self.d.get(k) for k in claves if self.d.get(k) not in (None, "")), None)
        if v is None:
            raise _NoVale(self.t("dato_falta", que=self.t("q_nombre")))
        v = str(v).strip()
        if not patron.fullmatch(v) or ".." in v or v.endswith((" ", ".")):
            raise _NoVale(self.t(mensaje, n=v[:70]))
        return v

    def nombre_libre(self, claves=("nombre",)):
        v = self.nombre_nuevo(claves)
        if any(n.casefold() == v.casefold() for n, _u in _maquinas()):
            raise _NoVale(self.t("nombre_usado", n=v))
        return v

    def numero(self, claves, que, minimo, maximo, unidad="", gb_si_pequeno=False, obligatorio=True, extra=""):
        v = next((self.d.get(k) for k in claves if self.d.get(k) not in (None, "")), None)
        if v is None:
            if obligatorio:
                raise _NoVale(self.t("dato_falta", que=self.t(que)))
            return None
        s = _plano(v).replace(",", ".")
        m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(gb|g|gib|mb|m|mib)?", s)
        if not m or isinstance(v, bool):
            raise _NoVale(self.t("numero_mal", v=str(v)[:30], que=self.t(que)))
        n, u = float(m.group(1)), m.group(2) or ""
        if gb_si_pequeno and (u.startswith("g") or (not u and n <= 64)):      # «4» o «4 GB» de memoria son 4096 MB
            n *= 1024
        if n != int(n):
            raise _NoVale(self.t("numero_mal", v=str(v)[:30], que=self.t(que)))
        n = int(n)
        if not minimo <= n <= maximo:
            raise _NoVale(self.t("rango", que=self.t(que).capitalize(), v=n, min=minimo, max=maximo, u=unidad) + extra)
        return n

    def memoria(self, claves=("memoria", "valor"), obligatorio=True):
        total, _libre = _memoria_pc()
        tope = max(MIN_MEMORIA, min(MAX_MEMORIA, total - RESERVA_MB)) if total else MAX_MEMORIA
        extra = self.t("rango_memoria", total=total, reserva=RESERVA_MB) if total else ""
        return self.numero(claves, "q_memoria", MIN_MEMORIA, tope, " MB", gb_si_pequeno=True, obligatorio=obligatorio,
                           extra=extra)

    def cpus(self, claves=("cpus", "valor"), obligatorio=True):
        return self.numero(claves, "q_cpus", 1, min(MAX_CPUS, os.cpu_count() or 1), obligatorio=obligatorio)

    def adaptador(self, por_defecto=None):
        v = self.d.get("adaptador", por_defecto)
        try:
            n = int(str(v).strip())
        except (TypeError, ValueError):
            raise _NoVale(self.t("adaptador_mal")) from None
        if n not in ADAPTADORES:
            raise _NoVale(self.t("adaptador_mal"))
        return n

    def elegir(self, claves, tabla, que, lista):
        v = next((self.d.get(k) for k in claves if self.d.get(k) not in (None, "")), None)
        if v is None:
            raise _NoVale(self.t("dato_falta", que=self.t(que)))
        if isinstance(v, bool):
            v = "on" if v else "off"
        hallado = tabla.get(_clave(v))
        if hallado is None:
            raise _NoVale(self.t("modo_mal", v=str(v)[:40], que=self.t(que), lista=lista))
        return hallado

    def ruta_del_alumno(self, clave="ruta", obligatoria=True):
        """La ruta que ha escrito el alumno, tal cual y ya resuelta: (lo escrito, la ruta absoluta sin seguir enlaces)."""
        v = self.texto(clave, "q_ruta", obligatoria, tope=1000)
        if not v:
            return "", ""
        if "://" in v or re.match(r"(?i)(https?|ftp)[:.]", v):
            raise _NoVale(self.t("ruta_web"))
        if self.textos is None or not _escrita(v, self.textos):
            raise _NoVale(self.t("ruta_no_escrita"))
        return v, os.path.abspath(os.path.expanduser(v))

    def archivo_del_alumno(self, extensiones, mensaje):
        escrita, ruta = self.ruta_del_alumno()
        corta = pc._ocultar(escrita)
        if not ruta.lower().endswith(extensiones):
            raise _NoVale(self.t(mensaje, r=corta))
        if os.path.islink(ruta) or os.path.realpath(ruta) != ruta:
            raise _NoVale(self.t("ruta_enlace", r=corta))
        if not os.path.isfile(ruta):
            raise _NoVale(self.t("ruta_no_existe", r=corta), "no_encontrado")
        return ruta

    def carpeta_del_alumno(self, clave="ruta"):
        """Una carpeta que ha nombrado el alumno, dentro de su carpeta personal (no ella entera, nada oculto)."""
        escrita, _abs = self.ruta_del_alumno(clave)
        self.ruta_escrita = escrita
        estado, real, texto = pc._resolver_ruta(escrita)
        if estado == "no_encontrado":
            raise _NoVale(texto, "no_encontrado")
        if estado != "ok":
            raise _NoVale(self.t("carpeta_mal"))
        casa = os.path.realpath(pc._casa())
        rel = pc._dentro_de(real, casa)
        if not os.path.isdir(real) or rel in (None, os.curdir) or any(p.startswith(".") for p in rel.split(os.sep)):
            raise _NoVale(self.t("carpeta_mal"))
        return real

    def listo(self):
        """Hasta aquí se mira en `validar`: los datos valen."""
        if self.modo == "validar":
            raise _Parar

    # ---- la máquina
    def maquina(self):
        v = self.d.get("maquina")
        if v is None or not str(v).strip():
            raise _NoVale(self.t("falta_maquina"))
        v = str(v).strip()
        if len(v) > 200 or any(ord(c) < 32 for c in v):
            raise _NoVale(self.t("no_existe", m=v[:60]), "no_encontrado")
        hallada = _resolver(v)
        if not hallada:
            raise _NoVale(self.t("no_existe", m=v), "no_encontrado")
        self.nombre, self.uuid = hallada
        self.nombres[self.uuid] = self.nombre
        self.leer()

    def leer(self):
        self.i = _info(self.uuid)
        if not self.i:
            raise _NoVale(self.t("no_existe", m=self.nombre), "no_encontrado")

    @property
    def clase(self):
        return _clase(self.i.get("VMState", ""))

    @property
    def llano(self):
        return _estado_llano(self.i.get("VMState", ""), self.idioma)

    def exige_apagada(self):
        """Si la máquina no está apagada, el resultado que toca (sin cambiar nada); None si está apagada."""
        c = self.clase
        if c == "apagada":
            return None
        if c in ("encendida", "pausada"):
            return self.res("necesita_apagada", self.t("necesita_apagada", m=self.nombre, estado=self.llano),
                            necesita="apagar")
        if c == "guardada":
            return self.res("necesita_apagada", self.t("guardada", m=self.nombre), necesita="descartar_estado")
        if c == "colgada":
            return self.res("necesita_apagada", self.t("colgada", m=self.nombre), necesita="apagar_forzado")
        return self.res("ocupado", self.t("cambiando", m=self.nombre, estado=self.i.get("VMState", "?")))

    def carpeta_maquinas(self):
        if self._carpeta is None:
            self._carpeta = _carpeta_maquinas()
        if not self._carpeta:
            raise _NoVale(self.t("sin_carpeta"), "error")
        return self._carpeta

    def carpeta_de_la_maquina(self):
        """La carpeta de la máquina (la de su archivo .vbox), que tiene que estar dentro de la de máquinas."""
        cfg = self.i.get("CfgFile", "")
        carpeta = os.path.realpath(os.path.dirname(cfg)) if os.path.isabs(cfg) else ""
        raiz = self.carpeta_maquinas()
        if not carpeta or not _dentro(carpeta, raiz):
            raise _NoVale(self.t("fuera_carpeta", carpeta=self.corta(raiz)))
        return carpeta

    def cabe(self, gb, carpeta):
        """Sale con «no_cabe» si en esa carpeta no caben `gb` dejando MIN_LIBRE_GB al ordenador. Devuelve lo libre."""
        libre = _libre_gb(carpeta)
        if libre is not None and libre - gb < MIN_LIBRE_GB:
            raise _NoVale(self.t("no_cabe", falta=_gb(gb, self.idioma), libre=_gb(libre, self.idioma), min=MIN_LIBRE_GB),
                          "no_cabe")
        return libre

    def par(self, opcion, valor):
        """«--opción valor» en dos argumentos (lo que piden storagectl y natnetwork remove). El valor no puede estar vacío
        ni empezar por «-»: VirtualBox lo leería como otra opción. Si no vale, sale con «no_permitido» sin mandar nada."""
        v = str(valor if valor is not None else "")
        if not v.strip() or v.startswith("-") or any(ord(ch) < 32 or ord(ch) == 127 for ch in v):
            raise _NoVale(self.t("valor_guion", v=v[:40]))
        return [opcion, v]

    # ---- mandar y comprobar
    def mandar(self, args, tope=None, largo=False, deshacer=None):
        """Una orden de cambio: se apunta para enseñarla y se manda. Si VirtualBox dice que no, sale con su motivo.
        `deshacer`: la función que la deshace si luego falla otra orden de la misma operación (ver `a_medias`)."""
        self.vistas.append(self.ver(args))
        ok, out, err = _vbox(args, tope or OPS[self.op].tope, self.avance if largo else None)
        if not ok:
            estado, texto = _traducir(err or out, self.idioma, self.nombre)
            raise _NoVale(texto, estado)
        if deshacer:
            self.deshacer.append(deshacer)
        return out

    def a_medias(self, e):
        """Ha fallado una orden (`e`, un _NoVale) después de otras que sí se hicieron: se deshace lo apuntado en
        `self.deshacer`, de la última a la primera. Cada función devuelve None (no había nada que deshacer), "" (deshecho)
        o la frase de lo que ha quedado. Devuelve el _NoVale con el texto que dice cómo ha quedado todo."""
        quedan, deshecho = [], False
        for f in reversed(self.deshacer):
            try:
                q = f()
            except Exception:  # noqa: BLE001  (si deshacer revienta, se dice que no se sabe)
                q = self.t("inesperado")
            if q:
                quedan.append(q.rstrip("."))
            deshecho = deshecho or q == ""
        self.deshacer = []
        texto = e.texto + (self.t("quedado", lista="; ".join(quedan)) if quedan else self.t("deshecho") if deshecho else "")
        return _NoVale(texto, e.estado, e.necesita)

    def prever(self, ordenes):
        self.vistas.extend(self.ver(o[0] if isinstance(o, tuple) else o) for o in ordenes if not callable(o))

    def cambiar(self, ordenes, comprobar, cambio, antes="", ahora="", aviso="", aviso_previo="", en_marcha=False,
                largo=False, datos=None):
        """Lo de casi todas: enseñar lo previsto, o mandar las órdenes, volver a leer y comprobar que se ve el cambio.
        `comprobar` es {clave de showvminfo: valor esperado} o una función que recibe la ficha nueva. Cada orden es una
        lista de argumentos, una función, o (lista, función que la deshace): si una falla, se deshacen las de antes."""
        if self.modo != "hacer":
            self.prever(ordenes)
            return self.res("previsto", cambio + aviso_previo + aviso, antes, ahora, datos=datos)
        try:
            for o in ordenes:
                if callable(o):
                    o()
                elif isinstance(o, tuple):
                    self.mandar(o[0], largo=largo, deshacer=o[1])
                else:
                    self.mandar(o, largo=largo)
        except _NoVale as e:
            raise self.a_medias(e) from None
        self.deshacer = []
        if self.uuid:      # (al borrarla ya no está: la ficha vacía, y lo dice la comprobación)
            self.i = _info(self.uuid) or {}
        bien = comprobar(self.i) if callable(comprobar) else all(
            str(self.i.get(k, "")).strip().lower() == str(v).strip().lower() for k, v in comprobar.items())
        if not bien:
            return self.res("no_comprobado", self.t("no_comprobado", cambio=cambio), antes, ahora, datos=datos)
        texto = self.t("hecho", cambio=cambio) + (self.t("en_marcha") if en_marcha else "") + aviso
        return self.res("hecho", texto, antes, ahora, datos=datos)

    def ya_estaba(self, etiqueta, ahora, datos=None):
        return self.res("ya_estaba", self.t("ya_estaba", que=etiqueta, ahora=ahora), ahora, ahora, datos=datos)


def _escrita(ruta, textos):
    """¿El alumno escribió esa ruta, entera, en alguno de sus mensajes? (no vale un trozo de otra más larga)."""
    patron = re.compile(r"(?<![\w/.~-])" + re.escape(ruta.strip()) + r"(?![\w/-]|\.\w)")
    return any(patron.search(t) for t in textos)


def _traducir(err, idioma, nombre=""):
    """De lo que dice VBoxManage a (estado, frase llana)."""
    e = str(err or "")
    if e == ERR_TIEMPO:
        return "error", _t("no_contesta", idioma)
    if e == ERR_FALTA:
        return "error", _t("sin_virtualbox", idioma)
    if re.search(r"(?i)already locked|is locked for a session|session.*locked", e):
        return "ocupado", _t("bloqueada", idioma, m=nombre or "?")
    if re.search(r"(?i)VERR_DISK_FULL|not enough (free )?space|no space left", e):
        return "no_cabe", _t("sin_espacio", idioma)
    if re.search(r"(?i)already exists", e):
        return "error", _t("ya_existe_vb", idioma)
    if re.search(r"(?i)could not find a registered machine|VBOX_E_OBJECT_NOT_FOUND", e):
        return "no_encontrado", _t("no_existe", idioma, m=nombre or "?")
    dice = _renglon_error(e)
    if re.search(r"(?i)too few parameters|not enough parameters|syntax error|unknown option|invalid (parameter|option)|"
                 r"missing (the )?(argument|value)", dice):
        return "error", _t("orden_mal", idioma, dice=pc._ocultar(dice)[:200])
    return "error", _t("dice_que_no", idioma, dice=pc._ocultar(dice)[:200] or "?")


_CABECERA = re.compile(r"(?i)^(Oracle (VM )?VirtualBox Command Line Management Interface|Copyright \(C\)|\(C\) \d|Usage:)")


def _renglon_error(e):
    """El renglón que cuenta de lo que dice VBoxManage: el primero que lleva «error:» (sin «VBoxManage: error:» delante
    ni los de «Details:»), nunca la cabecera «Oracle VirtualBox Command Line Management Interface…». Si no hay ninguno
    con «error:», el primero que no sea cabecera."""
    lineas = [ln.strip() for ln in str(e or "").splitlines() if ln.strip()]
    con_error = [ln for ln in lineas if re.search(r"(?i)\berror:", ln) and not re.search(r"(?i)\berror:\s*Details:", ln)]
    elegida = con_error[0] if con_error else next((ln for ln in lineas if not _CABECERA.match(ln)), "")
    return re.sub(r"(?i)^(VBoxManage(\.exe)?:\s*)?error:\s*", "", elegida).strip()


# ---------------------------------------------------------------- mirar (nivel 0)


def _ficha(c, i):
    """La ficha de una máquina, ordenada para la IA y el alumno."""
    disco = []
    for r in _ranuras(i):
        if r["clase"] in ("hdd", "dvd"):
            medio = r["medio"]
            archivo = "" if medio in ("emptydrive", "") else (c.corta(medio) if os.path.isabs(medio) else medio)
            disco.append({"ranura": f"{r['ctl']}-{r['puerto']}-{r['disp']}", "tipo": r["clase"], "archivo": archivo,
                          "gb": round(_tamano(medio) / 1024 ** 3, 1) if r["clase"] == "hdd" and os.path.isabs(medio) else 0})
    num = lambda k: int(i.get(k, "0")) if str(i.get(k, "0")).isdigit() else 0  # noqa: E731
    promisc = _promiscuo(c.uuid)
    return {
        "nombre": c.nombre, "sistema": i.get("ostype", ""), "estado": i.get("VMState", ""), "estado_llano": c.llano,
        "memoria": num("memory"), "cpus": num("cpus"), "video": num("vram"), "firmware": i.get("firmware", "").lower(),
        "arranque": [i.get(f"boot{k}", "none") for k in range(1, 5) if i.get(f"boot{k}", "none") != "none"],
        "portapapeles": i.get("clipboard", ""), "arrastrar": i.get("draganddrop", ""), "raton": i.get("hidpointing", ""),
        "additions": _additions(i),
        "adaptadores": [dict(_adaptador(i, n), promiscuo=promisc.get(n, "")) for n in ADAPTADORES],
        "reglas": [{k: r[k] for k in ("nombre", "proto", "ip", "pp", "pm")} for r in _reglas(i)],
        "discos": disco,
        "carpetas": [{"nombre": n, "ruta": c.corta(v["ruta"]) if os.path.isabs(v["ruta"]) else v["ruta"],
                      "transitoria": v["transitoria"]} for n, v in _carpetas(i).items()],
        "instantaneas": [{"nombre": s["nombre"], "actual": s["actual"]} for s in _instantaneas(i)],
    }


def _red_llana(tipo, red, idioma):
    clave = "r_" + tipo
    return _t(clave, idioma, red=red or "?") if clave in T else tipo


def _cpus_llano(n, idioma):
    return _t("v_un_cpu", idioma) if n == 1 else _t("v_cpus", idioma, n=n)


def _consultar(c):
    c.maquina()
    c.listo()
    f = _ficha(c, c.i)
    t, idioma = c.t, c.idioma
    lineas = [t("m_ficha", m=c.nombre, sistema=f["sistema"], estado=f["estado_llano"], mem=f["memoria"],
                cpus=_cpus_llano(f["cpus"], idioma), vram=f["video"], fw=f["firmware"].upper() or "?",
                raton=_t({"usbtablet": "v_tableta", "ps2mouse": "v_ps2", "usbmouse": "v_usb"}.get(f["raton"], "v_nada"), idioma)
                if f["raton"] in ("usbtablet", "ps2mouse", "usbmouse") else f["raton"] or "?"),
              t("m_arranque", lista=", ".join(_t("b_" + b, idioma) if "b_" + b in T else b for b in f["arranque"])
                or t("b_none"), clip=t("c_" + f["portapapeles"]) if "c_" + f["portapapeles"] in T else f["portapapeles"],
                dnd=t("c_" + f["arrastrar"]) if "c_" + f["arrastrar"] in T else f["arrastrar"])]
    activos = [a for a in f["adaptadores"] if a["tipo"] != "none"]
    for a in activos:
        lineas.append(t("m_adaptador", n=a["n"], red=_red_llana(a["tipo"], a["red"], idioma),
                        cable=t("v_conectado") if a["cable"] else t("v_desconectado"), mac=a["mac"] or "?"))
    if not activos:
        lineas.append(t("m_sin_red"))
    if f["discos"]:
        lineas.append(t("m_discos", lista="; ".join(
            f"{d['ranura']} {'DVD' if d['tipo'] == 'dvd' else ''}«{d['archivo'] or t('v_vacio')}»"
            + (f" ({_gb(d['gb'], idioma)} GB)" if d["gb"] else "") for d in f["discos"])))
    if f["reglas"]:
        lineas.append(t("m_reglas", lista="; ".join(f"{r['nombre']} {r['ip'] or '*'}:{r['pp']} → {r['pm']} ({r['proto']})"
                                                     for r in f["reglas"])))
    if f["carpetas"]:
        lineas.append(t("m_carpetas", lista="; ".join(f"{k['nombre']} → «{k['ruta']}»" for k in f["carpetas"])))
    if f["instantaneas"]:
        lineas.append(t("m_instantaneas", lista=", ".join(s["nombre"] + (t("m_actual") if s["actual"] else "")
                                                          for s in f["instantaneas"])))
    lineas.append(t("m_additions", si=t("si") if f["additions"] else t("no")))
    return c.res("hecho", "\n".join(lineas), datos=f)


def _estado(c):
    c.maquina()
    c.listo()
    return c.res("hecho", c.t("estado_es", m=c.nombre, estado=c.llano),
                 datos={"estado": c.i.get("VMState", ""), "clase": c.clase, "llano": c.llano})


def _ver_instantaneas(c):
    c.maquina()
    c.listo()
    hay = _instantaneas(c.i)
    if not hay:
        return c.res("hecho", c.t("m_sin_instantaneas", m=c.nombre), datos={"instantaneas": []})
    texto = c.t("m_instantaneas", lista=", ".join(s["nombre"] + (c.t("m_actual") if s["actual"] else "") for s in hay))
    return c.res("hecho", texto, datos={"instantaneas": [{"nombre": s["nombre"], "actual": s["actual"]} for s in hay]})


def _elegir_sistema(c, v):
    """(identificador, descripción) del sistema que pide el alumno: el identificador de VirtualBox, su descripción o
    unas palabras («Windows 11», «Ubuntu 24.04»). _NoVale con parecidos si no se sabe."""
    hay = _sistemas()
    v = _SISTEMA_ALIAS.get(_plano(v), v)
    for ident, desc in hay:
        if _plano(v) in (_plano(ident), _plano(desc)):
            return ident, desc
    palabras = re.findall(r"[a-z]+|\d+", _plano(v).replace("_64", " "))
    candidatos = [(i, d) for i, d in hay if palabras and all(p in re.findall(r"[a-z]+|\d+", _plano(d + " " + i))
                                                             for p in palabras)]
    if candidatos:
        con64 = [x for x in candidatos if x[0].endswith("_64")] or candidatos
        return min(con64, key=lambda x: (len(x[1]), x[0]))
    parecidos = [i for i, d in hay if any(p in _plano(i + " " + d) for p in palabras if len(p) > 2)][:6]
    raise _NoVale(c.t("sistema_mal", v=v[:40], parecidos=c.t("parecidos", lista=", ".join(parecidos)) if parecidos else ""))


def _ver_sistemas(c):
    filtro = c.texto("sistema", "q_sistema", obligatorio=False) or c.texto("valor", "q_sistema", obligatorio=False)
    c.listo()
    hay = _sistemas()
    if filtro:
        palabras = re.findall(r"[a-z]+|\d+", _plano(filtro))
        hay = [(i, d) for i, d in hay if all(p in _plano(i + " " + d) for p in palabras)]
    lista = [{"id": i, "descripcion": d} for i, d in hay]
    return c.res("hecho", c.t("m_sistemas", lista=", ".join(f"{i} ({d})" for i, d in hay[:30]) or c.t("m_ninguna")),
                 datos={"sistemas": lista})


def _uso_redes():
    """{(tipo, red): [nombres de máquinas]} y {nombre: clase} de todas las máquinas (adaptadores 1 a 8)."""
    uso, clases = {}, {}
    for nombre, uuid in _maquinas():
        i = _info(uuid)
        clases[nombre] = _clase(i.get("VMState", ""))
        for n in range(1, 9):
            a = _adaptador(i, n)
            if a["tipo"] != "none":
                uso.setdefault((a["tipo"], a["red"]), []).append(nombre)
    return uso, clases


def _ver_redes(c):
    c.listo()
    uso, _clases = _uso_redes()
    nat, ho, puentes = _natnets(), _hostonlys(), _puentes()
    internas = sorted({red for (tipo, red) in uso if tipo == "intnet" and red})
    usan = lambda tipo, red: (c.t("m_usan", lista=", ".join(f"«{m}»" for m in uso[(tipo, red)]))  # noqa: E731
                              if uso.get((tipo, red)) else "")
    ninguna = c.t("m_ninguna")
    lineas = [c.t("m_redes_nat", lista="; ".join(f"«{n}» {v['red']}{usan('natnetwork', n)}" for n, v in nat.items()) or ninguna),
              c.t("m_redes_ho", lista="; ".join(f"«{n}» {v['ip']}/{v['mascara']}{usan('hostonly', n)}" for n, v in ho.items())
                  or ninguna),
              c.t("m_redes_int", lista="; ".join(f"«{r}»{usan('intnet', r)}" for r in internas) or ninguna),
              c.t("m_redes_puente", lista=", ".join(f"«{p['nombre']}»" for p in puentes) or ninguna)]
    datos = {"nat": [{"nombre": n, "red": v["red"], "dhcp": v["dhcp"], "maquinas": uso.get(("natnetwork", n), [])}
                     for n, v in nat.items()],
             "solo_anfitrion": [{"nombre": n, "ip": v["ip"], "mascara": v["mascara"], "dhcp": v["dhcp"],
                                 "maquinas": uso.get(("hostonly", n), [])} for n, v in ho.items()],
             "internas": [{"nombre": r, "maquinas": uso.get(("intnet", r), [])} for r in internas],
             "puente": [p["nombre"] for p in puentes]}
    return c.res("hecho", "\n".join(lineas), datos=datos)


def _ver_espacio(c):
    c.listo()
    d = c.carpeta_maquinas()
    libre = _libre_gb(d)
    return c.res("hecho", c.t("m_espacio", r=c.corta(d), libre=_gb(libre or 0, c.idioma)),
                 datos={"libre_gb": round(libre or 0, 1), "carpeta": c.corta(d)})


# ---------------------------------------------------------------- crear una máquina


def _recomendada(ident, tabla):
    return next((v for prefijo, v in tabla if ident.startswith(prefijo)), None)


def _ident(sistema):
    """El identificador de VirtualBox («Windows11_64») de lo que dice showvminfo, que es la descripción («Windows 11
    (64-bit)»). Si VirtualBox no da su lista, se queda lo que había."""
    for ident, desc in _sistemas():
        if sistema in (ident, desc):
            return ident
    return sistema


def _elige_ctl(i, para):
    """La controladora donde poner un disco ("hdd") o un lector ("dvd"): SATA para discos, IDE para lectores."""
    ctls = [x for x in _controladoras(i) if x["tipo"] not in ("I82078", "USB")]
    orden = (lambda x: (x["tipo"] != "IntelAhci", x["tipo"] in _IDE)) if para == "hdd" else \
        (lambda x: (x["tipo"] not in _IDE, x["tipo"] != "IntelAhci"))
    return sorted(ctls, key=orden)[0] if ctls else None


def _puertos(c, nombre, cuantos):
    """La orden que deja la controladora `nombre` con `cuantos` puertos. storagectl cuenta los argumentos: con
    «--name=SATA --portcount=3» no llega al mínimo («Too few parameters»), así que va como «--opción valor»."""
    return ["storagectl", c.uuid, *c.par("--name", nombre), *c.par("--portcount", cuantos)]


def _volver_puertos(c, nombre, antes):
    """Para deshacer: deja la controladora como estaba (`antes` puertos). "" si ha quedado así; si no, lo que queda."""
    _vbox(_puertos(c, nombre, antes), 60)
    ahora = next((x["puertos"] for x in _controladoras(_info(c.uuid)) if x["nombre"] == nombre), None)
    return "" if ahora == antes else c.t("queda_puertos", ctl=nombre, m=c.nombre, n=ahora if ahora is not None else "?",
                                         antes=antes)


def _hueco(c, i, ctl):
    """(puerto, dispositivo, (orden para ampliar la controladora, lo que la deshace) o None) del primer sitio libre;
    None si no hay."""
    ocupados = {(r["puerto"], r["disp"]) for r in _ranuras(i) if r["ctl"] == ctl["nombre"] and r["clase"] != "vacia"}
    sitios = [(p, d) for p in range(2) for d in range(2)] if ctl["tipo"] in _IDE else [(p, 0) for p in range(ctl["puertos"])]
    for p, d in sitios:
        if (p, d) not in ocupados:
            return p, d, None
    if ctl["tipo"] not in _IDE and ctl["puertos"] < (ctl["max"] or 30):
        antes = ctl["puertos"]
        return antes, 0, (_puertos(c, ctl["nombre"], antes + 1), lambda: _volver_puertos(c, ctl["nombre"], antes))
    return None


def _crear(c):
    nombre = c.nombre_libre(("nombre", "maquina"))
    ident, desc = _elegir_sistema(c, c.texto("sistema", "q_sistema"))
    mem = c.memoria(("memoria",), obligatorio=False)
    cpus = c.cpus(("cpus",), obligatorio=False)
    gb = c.numero(("gb",), "q_disco", 1, MAX_DISCO_GB, " GB", obligatorio=False)
    gb = gb or _recomendada(ident, _DISCO_POR_DEFECTO) or 25
    iso = c.archivo_del_alumno((".iso",), "no_es_iso") if c.d.get("ruta") else ""
    c.listo()
    raiz = c.carpeta_maquinas()
    libre = c.cabe(0, raiz)
    w11 = ident.startswith("Windows11")
    aviso = c.t("aviso_disco", gb=gb, libre=_gb(libre, c.idioma)) if libre is not None and libre < gb else ""
    minimo = _recomendada(ident, _MEMORIA_RECOMENDADA)
    if minimo and mem and mem < minimo:
        aviso += c.t("memoria_poca", sistema=desc, mb=minimo)
    cambio = c.t("c_crear", n=nombre, sistema=desc, mem=c.t("v_mb", v=mem) if mem else c.t("v_por_defecto"),
                 cpus=_cpus_llano(cpus, c.idioma) if cpus else c.t("q_cpus") + ": " + c.t("v_por_defecto"),
                 disco=c.t("c_crear_disco", gb=gb), iso=c.t("c_crear_iso", iso=c.corta(iso)) if iso else "")
    c.nombre = nombre
    archivo_previsto = os.path.join(raiz, nombre, nombre + ".vdi")
    previstas = [["createvm", f"--name={nombre}", f"--ostype={ident}", "--platform-architecture=x86", "--register",
                  "--default"]]
    if mem or cpus:
        previstas.append(["modifyvm", nombre] + ([f"--memory={mem}"] if mem else []) + ([f"--cpus={cpus}"] if cpus else []))
    previstas.append(["createmedium", "disk", f"--filename={archivo_previsto}", f"--size={gb * 1024}", "--format=VDI",
                      "--variant=Standard"])
    previstas.append(["storageattach", nombre, "--storagectl=SATA", "--port=0", "--device=0", "--type=hdd",
                      f"--medium={archivo_previsto}"])
    if iso:
        previstas.append(["storageattach", nombre, "--storagectl=…", "--type=dvddrive", f"--medium={iso}"])
    if c.modo != "hacer":
        c.prever(previstas)
        return c.res("previsto", cambio + aviso, "", nombre)
    # 1. la máquina, con el hardware que VirtualBox recomienda para ese sistema
    out = c.mandar(["createvm", f"--name={nombre}", f"--ostype={ident}", "--platform-architecture=x86", "--register",
                    "--default"])
    m = re.search(r"UUID:\s*(" + _UUID.pattern + ")", out)
    hallada = (nombre, m.group(1)) if m else _resolver(nombre)
    if not hallada:
        return c.res("no_comprobado", c.t("no_comprobado", cambio=cambio), "", nombre)
    c.uuid = hallada[1]
    c.nombres[c.uuid] = nombre
    archivo = ""
    try:
        c.leer()
        carpeta = c.carpeta_de_la_maquina()
        ajustes = ([f"--memory={mem}"] if mem else []) + ([f"--cpus={cpus}"] if cpus else [])
        if ajustes:
            c.mandar(["modifyvm", c.uuid, *ajustes])
        if w11 and c.i.get("firmware", "").lower() != "efi":      # Windows 11 pide EFI, TPM 2.0 y arranque seguro
            c.mandar(["modifyvm", c.uuid, "--firmware=efi", "--tpm-type=2.0"])
            for paso in (["inituefivarstore"], ["enrollmssignatures"], ["enrollorclpk"], ["secureboot", "--enable"]):
                c.mandar(["modifynvram", c.uuid, *paso])
        c.leer()
        ctl = _elige_ctl(c.i, "hdd")
        if not ctl:      # (storagectl va como «--opción valor»: con «=» cuenta mal los argumentos)
            c.mandar(["storagectl", c.uuid, *c.par("--name", "SATA"), "--add", "sata", "--controller", "IntelAhci",
                      "--portcount", "2", "--bootable", "on"])
            c.leer()
            ctl = _elige_ctl(c.i, "hdd")
        # 2. el disco, dentro de la carpeta de la máquina
        archivo = os.path.join(carpeta, re.sub(r"[^A-Za-z0-9 _.()+-]", "_", nombre) + ".vdi")
        if not _dentro(os.path.realpath(archivo), carpeta) or os.path.exists(archivo):
            raise _NoVale(c.t("archivo_existe", r=c.corta(archivo)))
        c.mandar(["createmedium", "disk", f"--filename={archivo}", f"--size={gb * 1024}", "--format=VDI", "--variant=Standard"])
        sitio = _hueco(c, c.i, ctl)
        if not sitio:
            raise _NoVale(c.t("sin_hueco", m=nombre, cosa="disco"))
        if sitio[2]:
            c.mandar(sitio[2][0])      # (si luego falla algo, se borra la máquina entera: no hace falta deshacerlo)
        c.mandar(["storageattach", c.uuid, f"--storagectl={ctl['nombre']}", f"--port={sitio[0]}", f"--device={sitio[1]}",
                  "--type=hdd", f"--medium={archivo}"])
        # 3. la ISO, en el lector que haya puesto VirtualBox (o en uno nuevo) y arrancando desde el DVD
        if iso:
            c.leer()
            _poner_dvd(c, iso)
            c.mandar(["modifyvm", c.uuid, "--boot1=dvd", "--boot2=disk", "--boot3=none", "--boot4=none"])
        c.leer()
    except Exception as e:  # noqa: BLE001  (a medias: se deshace lo creado y se dice qué falló)
        c.deshacer = []      # (aquí se deshace todo de golpe: se borra la máquina recién nacida)
        resto = _deshacer_creada(c, archivo)
        if isinstance(e, AssertionError):
            raise
        texto = e.texto if isinstance(e, _NoVale) else c.t("inesperado")
        estado = e.estado if isinstance(e, _NoVale) else "error"
        c.nombre = nombre
        return c.res(estado, texto + (c.t("no_deshecho", r=resto) if resto else c.t("deshecho")), "", "")
    i = c.i
    discos = [r for r in _ranuras(i) if r["clase"] == "hdd" and os.path.realpath(r["medio"]) == os.path.realpath(archivo)]
    bien = (bool(discos) and (not mem or i.get("memory") == str(mem)) and (not cpus or i.get("cpus") == str(cpus))
            and (not iso or any(r["clase"] == "dvd" and r["medio"] == iso for r in _ranuras(i)))
            and (not w11 or i.get("firmware", "").lower() == "efi"))
    if not bien:
        return c.res("no_comprobado", c.t("no_comprobado", cambio=cambio), "", nombre)
    return c.res("hecho", c.t("hecho", cambio=cambio) + aviso, "", nombre,
                 datos={"uuid": c.uuid, "carpeta": c.corta(carpeta), "firmware": i.get("firmware", "").lower()})


def _deshacer_creada(c, archivo):
    """Borra la máquina que acaba de nacer (con su disco) y lo que haya quedado suelto. "" si no queda nada; si no, la
    carpeta que hay que revisar (en corto)."""
    cfg = c.i.get("CfgFile", "")
    _vbox(["unregistervm", c.uuid, "--delete"], 120)
    if archivo and os.path.exists(archivo):
        _vbox(["closemedium", "disk", archivo, "--delete"], 60)
    carpeta = os.path.dirname(cfg) if os.path.isabs(cfg) else ""
    try:
        if carpeta and os.path.isdir(carpeta) and not os.listdir(carpeta):
            os.rmdir(carpeta)
    except OSError:
        pass
    queda = (c.uuid and any(u == c.uuid for _n, u in _maquinas())) or (archivo and os.path.exists(archivo)) \
        or (carpeta and os.path.isdir(carpeta))
    return c.corta(carpeta or c.carpeta_maquinas()) if queda else ""


# ---------------------------------------------------------------- ajustes de la máquina


def _cambio(c, etiqueta, antes, ahora):
    return c.t("cambio", que=etiqueta, antes=antes, ahora=ahora)


def _ajuste_simple(c, clave_info, opcion, valor, etiqueta, mostrar):
    antes = c.i.get(clave_info, "")
    if str(antes) == str(valor):
        return c.ya_estaba(etiqueta, mostrar(valor))
    falta = c.exige_apagada()
    if falta:
        return falta
    return c.cambiar([["modifyvm", c.uuid, f"--{opcion}={valor}"]], {clave_info: valor},
                     _cambio(c, etiqueta, mostrar(antes), mostrar(valor)), mostrar(antes), mostrar(valor))


def _memoria(c):
    c.maquina()
    mb = c.memoria()
    c.listo()
    aviso = ""
    minimo = _recomendada(_ident(c.i.get("ostype", "")), _MEMORIA_RECOMENDADA)
    if minimo and mb < minimo:
        aviso = c.t("memoria_poca", sistema=c.i.get("ostype", ""), mb=minimo)
    r = _ajuste_simple(c, "memory", "memory", mb, c.t("l_memoria", m=c.nombre), lambda v: c.t("v_mb", v=v))
    if aviso and r["estado"] in ("previsto", "hecho"):
        r["texto"] += aviso
    return r


def _cpus(c):
    c.maquina()
    n = c.cpus()
    c.listo()
    return _ajuste_simple(c, "cpus", "cpus", n, c.t("l_cpus", m=c.nombre), lambda v: str(v))


def _video(c):
    c.maquina()
    mb = c.numero(("video", "valor", "memoria"), "q_video", 0, MAX_VRAM, " MB")
    c.listo()
    return _ajuste_simple(c, "vram", "vram", mb, c.t("l_video", m=c.nombre), lambda v: c.t("v_mb", v=v))


def _arranque(c):
    c.maquina()
    v = c.d.get("valor", c.d.get("modo"))
    trozos = v if isinstance(v, (list, tuple)) else re.split(r"[,;\s>]+|→", str(v or ""))
    orden = []
    for p in trozos:
        if not str(p).strip():
            continue
        dev = _BOOT.get(_clave(p))
        if not dev or dev in orden:
            raise _NoVale(c.t("arranque_mal", v=str(v)[:60]))
        orden.append(dev)
    if not orden or len(orden) > 4:
        raise _NoVale(c.t("arranque_mal", v=str(v)[:60]))
    c.listo()
    orden += ["none"] * (4 - len(orden))
    antes = [c.i.get(f"boot{k}", "none") for k in range(1, 5)]
    llano = lambda l: ", ".join(c.t("b_" + b) for b in l if b != "none") or c.t("b_none")  # noqa: E731
    etiqueta = c.t("l_arranque", m=c.nombre)
    if antes == orden:
        return c.ya_estaba(etiqueta, llano(orden))
    falta = c.exige_apagada()
    if falta:
        return falta
    return c.cambiar([["modifyvm", c.uuid] + [f"--boot{k}={orden[k - 1]}" for k in range(1, 5)]],
                     {f"boot{k}": orden[k - 1] for k in range(1, 5)}, _cambio(c, etiqueta, llano(antes), llano(orden)),
                     llano(antes), llano(orden))


def _portapapeles(c):
    c.maquina()
    modo = c.elegir(("modo", "valor"), _CLIP, "q_portapapeles", "disabled, hosttoguest, guesttohost, bidirectional")
    c.listo()
    antes = (c.i.get("clipboard", ""), c.i.get("draganddrop", ""))
    llano = lambda m: c.t("c_" + m) if "c_" + m in T else m  # noqa: E731
    etiqueta = c.t("l_portapapeles", m=c.nombre)
    if antes == (modo, modo):
        return c.ya_estaba(etiqueta, llano(modo))
    aviso = "" if _additions(c.i) else c.t("sin_additions", m=c.nombre)
    encendida = c.clase in ("encendida", "pausada")
    if encendida:      # (dos órdenes: si falla la segunda, el portapapeles vuelve a como estaba)
        ordenes = [(["controlvm", c.uuid, "clipboard", "mode", modo], lambda: _volver_portapapeles(c, antes[0])),
                   ["controlvm", c.uuid, "draganddrop", modo]]
    else:
        falta = c.exige_apagada()
        if falta:
            return falta
        ordenes = [["modifyvm", c.uuid, f"--clipboard-mode={modo}", f"--drag-and-drop={modo}"]]
    antes_ll = llano(antes[0]) if antes[0] == antes[1] else f"{llano(antes[0])} / {llano(antes[1])}"
    return c.cambiar(ordenes, {"clipboard": modo, "draganddrop": modo}, _cambio(c, etiqueta, antes_ll, llano(modo)),
                     antes_ll, llano(modo), aviso=aviso, en_marcha=encendida)


def _volver_portapapeles(c, antes):
    """Para deshacer: el portapapeles de la máquina encendida, otra vez en `antes`."""
    _vbox(["controlvm", c.uuid, "clipboard", "mode", antes], 30)
    ahora = _info(c.uuid).get("clipboard", "")
    llano = c.t("c_" + ahora) if "c_" + ahora in T else "?"
    return "" if ahora == antes else c.t("queda_portapapeles", m=c.nombre, modo=llano)


def _raton(c):
    c.maquina()
    c.listo()
    antes = c.i.get("hidpointing", "")
    llano = lambda v: c.t({"usbtablet": "v_tableta", "ps2mouse": "v_ps2", "usbmouse": "v_usb"}.get(v, "v_nada")) \
        if v in ("usbtablet", "ps2mouse", "usbmouse") else v or "?"  # noqa: E731
    etiqueta = c.t("l_raton", m=c.nombre)
    if antes == "usbtablet":
        return c.ya_estaba(etiqueta, llano(antes))
    falta = c.exige_apagada()
    if falta:
        return falta
    orden = ["modifyvm", c.uuid, "--mouse=usbtablet"]
    if all(c.i.get(k, "off") == "off" for k in ("usb", "ehci", "xhci")):      # la tableta va por USB
        orden.append("--usb-ohci=on")
    return c.cambiar([orden], {"hidpointing": "usbtablet"},
                     c.t("c_raton", que=etiqueta, antes=llano(antes), ahora=llano("usbtablet")), llano(antes),
                     llano("usbtablet"))


# ---------------------------------------------------------------- red


def _interfaz_puente(c, pedida):
    """La tarjeta de este ordenador para el puente: la que nombra el alumno, o la de la ruta por defecto, o la primera
    física conectada (como vm.bridge_interface)."""
    hay = _puentes()
    if pedida:
        for p in hay:
            if p["nombre"] == pedida:
                return p
        raise _NoVale(c.t("puente_no_existe", red=pedida, lista=", ".join(p["nombre"] for p in hay) or c.t("m_ninguna")))
    import vm      # (solo para leer la tabla de rutas del ordenador: vm.default_interface no llama a VirtualBox)
    quiero = vm.default_interface()
    for p in [p for p in hay if p["nombre"] == quiero] + [p for p in hay if p["activa"] and not vm.VIRTUAL_IFACES.match(p["nombre"])]:
        return p
    raise _NoVale(c.t("sin_puente"))


def _red(c):
    c.maquina()
    n = c.adaptador()
    v = c.d.get("tipo")
    if v is None or not str(v).strip():
        raise _NoVale(c.t("dato_falta", que=c.t("q_red")))
    tipo = _SINONIMOS_RED.get(_clave(v))
    if not tipo:
        raise _NoVale(c.t("tipo_red_mal", v=str(v)[:40]))
    red, aviso = "", ""
    if tipo in ("intnet", "natnetwork", "hostonly"):
        red = c.texto("red", "q_red", obligatorio=False) or c.texto("nombre", "q_red", obligatorio=False)
        if not red:
            raise _NoVale(c.t("red_falta", tipo=_red_llana(tipo, "…", c.idioma)))
        if not _NOMBRE_RED.fullmatch(red) or ".." in red:
            raise _NoVale(c.t("nombre_red_mal", n=red[:60]))
        if tipo == "natnetwork" and red not in _natnets():
            raise _NoVale(c.t("natnet_no_existe", red=red), "no_encontrado")
        if tipo == "hostonly":
            ho = _hostonlys()
            if red not in ho:
                raise _NoVale(c.t("hostonly_no_existe", red=red, lista=", ".join(ho) or c.t("m_ninguna")), "no_encontrado")
    elif tipo == "bridged":
        pedida = c.texto("red", "q_red", obligatorio=False)
        p = _interfaz_puente(c, pedida)
        red = p["nombre"]
        aviso = c.t("wifi") if p["wifi"] else ""
    c.listo()
    a = _adaptador(c.i, n)
    etiqueta = c.t("l_red", n=n, m=c.nombre)
    antes, ahora = _red_llana(a["tipo"], a["red"], c.idioma), _red_llana(tipo, red, c.idioma)
    if a["tipo"] == tipo and (a["red"] == red or tipo in ("nat", "none")):
        return c.ya_estaba(etiqueta, ahora)
    vb = tipo
    clave_red = {"natnetwork": f"nat-network{n}", "intnet": f"intnet{n}", "bridged": f"bridgeadapter{n}",
                 "hostonly": f"hostonlyadapter{n}"}.get(tipo)
    comprobar = {f"nic{n}": vb, **({clave_red: red} if clave_red else {})}
    encendida = c.clase in ("encendida", "pausada")
    if encendida and "none" not in (tipo, a["tipo"]):
        # si falla una orden de después, el adaptador vuelve a su red y el cable a como estaba
        ordenes = [(["controlvm", c.uuid, f"nic{n}", vb] + ([red] if red else []),
                    lambda: _volver_red(c, n, a["tipo"], a["red"]))]
        if c.clase == "encendida" and a["cable"]:      # desenchufar y enchufar el cable: la máquina pide dirección ya
            ordenes += [(["controlvm", c.uuid, f"setlinkstate{n}", "off"], lambda: _volver_cable(c, n)),
                        lambda: time.sleep(PASO), ["controlvm", c.uuid, f"setlinkstate{n}", "on"]]
    else:
        falta = c.exige_apagada()
        if falta:
            return falta
        opcion = {"natnetwork": f"--nat-network{n}", "intnet": f"--intnet{n}", "bridged": f"--bridge-adapter{n}",
                  "hostonly": f"--host-only-adapter{n}"}.get(tipo)
        ordenes = [["modifyvm", c.uuid, f"--nic{n}={vb}"] + ([f"{opcion}={red}"] if opcion else [])]
    return c.cambiar(ordenes, comprobar, _cambio(c, etiqueta, antes, ahora), antes, ahora, aviso=aviso,
                     en_marcha=encendida)


def _volver_red(c, n, tipo, red):
    """Para deshacer: el adaptador `n` de la máquina encendida, otra vez en su red de antes."""
    _vbox(["controlvm", c.uuid, f"nic{n}", tipo] + ([red] if red and tipo not in ("nat", "none", "null") else []), 30)
    a = _adaptador(_info(c.uuid), n)
    if a["tipo"] == tipo and (a["red"] == red or tipo in ("nat", "none", "null")):
        return ""
    return c.t("queda_adaptador", n=n, m=c.nombre, red=_red_llana(a["tipo"], a["red"], c.idioma))


def _volver_cable(c, n):
    """Para deshacer: el cable del adaptador `n`, otra vez conectado (solo se desenchufa si lo estaba)."""
    _vbox(["controlvm", c.uuid, f"setlinkstate{n}", "on"], 30)
    return "" if _adaptador(_info(c.uuid), n)["cable"] else c.t("queda_cable", n=n, m=c.nombre)


def _adaptador_activo(c, n):
    a = _adaptador(c.i, n)
    if a["tipo"] == "none":
        raise _NoVale(c.t("adaptador_apagado", n=n, m=c.nombre))
    return a


def _cable(c):
    c.maquina()
    n = c.adaptador()
    quiero = c.elegir(("valor", "modo"), _CABLE, "q_cable", "on, off")
    c.listo()
    a = _adaptador_activo(c, n)
    llano = lambda v: c.t("v_conectado") if v else c.t("v_desconectado")  # noqa: E731
    etiqueta = c.t("l_cable", n=n, m=c.nombre)
    if a["cable"] == quiero:
        return c.ya_estaba(etiqueta, llano(quiero))
    onoff = "on" if quiero else "off"
    encendida = c.clase in ("encendida", "pausada")
    if encendida:
        ordenes = [["controlvm", c.uuid, f"setlinkstate{n}", onoff]]
    else:
        falta = c.exige_apagada()
        if falta:
            return falta
        ordenes = [["modifyvm", c.uuid, f"--cable-connected{n}={onoff}"]]
    return c.cambiar(ordenes, {f"cableconnected{n}": onoff}, _cambio(c, etiqueta, llano(a["cable"]), llano(quiero)),
                     llano(a["cable"]), llano(quiero), en_marcha=encendida)


def _mac(c):
    c.maquina()
    n = c.adaptador()
    v = str(c.d.get("valor") or "auto").strip()
    if _plano(v) in ("auto", "nueva", "nova", "new", "aleatoria", "random", ""):
        mac = "auto"
    else:
        mac = re.sub(r"[:\-.\s]", "", v).upper()
        if not re.fullmatch(r"[0-9A-F]{12}", mac) or int(mac[:2], 16) & 1 or mac == "0" * 12:
            raise _NoVale(c.t("mac_mal", v=v[:30]))
    c.listo()
    a = _adaptador_activo(c, n)
    etiqueta = c.t("l_mac", n=n, m=c.nombre)
    if mac != "auto" and a["mac"].upper() == mac:
        return c.ya_estaba(etiqueta, mac)
    falta = c.exige_apagada()
    if falta:
        return falta
    ahora = c.t("v_mac_nueva") if mac == "auto" else mac
    comprobar = (lambda i: bool(i.get(f"macaddress{n}")) and i.get(f"macaddress{n}", "").upper() != a["mac"].upper()) \
        if mac == "auto" else {f"macaddress{n}": mac}
    r = c.cambiar([["modifyvm", c.uuid, f"--mac-address{n}={mac}"]], comprobar, _cambio(c, etiqueta, a["mac"], ahora),
                  a["mac"], ahora)
    if r["estado"] == "hecho":
        r["ahora"] = c.i.get(f"macaddress{n}", ahora)
    return r


def _promiscuo_op(c):
    c.maquina()
    n = c.adaptador()
    modo = c.elegir(("modo", "valor"), _PROMISC, "q_promiscuo", "deny, allow-vms, allow-all")
    c.listo()
    _adaptador_activo(c, n)
    antes = _promiscuo(c.uuid).get(n, "")
    llano = lambda m: c.t("p_" + m) if "p_" + m in T else m or "?"  # noqa: E731
    etiqueta = c.t("l_promiscuo", n=n, m=c.nombre)
    if antes == modo:
        return c.ya_estaba(etiqueta, llano(modo))
    encendida = c.clase in ("encendida", "pausada")
    if encendida:
        ordenes = [["controlvm", c.uuid, f"nicpromisc{n}", modo]]
    else:
        falta = c.exige_apagada()
        if falta:
            return falta
        ordenes = [["modifyvm", c.uuid, f"--nic-promisc{n}={modo}"]]
    return c.cambiar(ordenes, lambda i: _promiscuo(c.uuid).get(n) == modo, _cambio(c, etiqueta, llano(antes), llano(modo)),
                     llano(antes), llano(modo), en_marcha=encendida)


def _puerto_libre(puerto, ip, proto):
    """¿Ese puerto del ordenador está libre? Se mira abriendo y cerrando un socket (no se envía nada)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM if proto == "udp" else socket.SOCK_STREAM)
    try:
        s.bind((ip or "0.0.0.0", puerto))
        return True
    except OSError:
        return False
    finally:
        s.close()


def _adaptador_nat(c, quitar=False):
    """El adaptador NAT de la regla: el que diga el alumno (que tiene que estar en NAT) o el único que hay."""
    if c.d.get("adaptador") not in (None, ""):
        n = c.adaptador()
        a = _adaptador(c.i, n)
        if a["tipo"] != "nat":
            raise _NoVale(c.t("no_nat", n=n, m=c.nombre, tipo=_red_llana(a["tipo"], a["red"], c.idioma)))
        return n
    nats = [n for n in ADAPTADORES if _adaptador(c.i, n)["tipo"] == "nat"]
    if not nats:
        raise _NoVale(c.t("sin_nat", m=c.nombre))
    if len(nats) > 1:
        raise _NoVale(c.t("varios_nat", m=c.nombre))
    return nats[0]


def _como_entrar(pp, pm, idioma="es"):
    k = IDIOMAS.index(idioma) if idioma in IDIOMAS else 0
    if str(pm) == "22":
        return f"ssh -p {pp} {('usuario', 'usuari', 'user')[k]}@127.0.0.1"
    if str(pm) in ("80", "8080"):
        return f"http://127.0.0.1:{pp}"
    if str(pm) == "443":
        return f"https://127.0.0.1:{pp}"
    if str(pm) == "3389":
        return f"127.0.0.1:{pp} ({('Escritorio remoto', 'Escriptori remot', 'Remote Desktop')[k]})"
    return f"127.0.0.1:{pp}"


def _puerto(c):
    c.maquina()
    pp = c.numero(("puerto_pc",), "q_puerto_pc", 1024, 65535)
    pm = c.numero(("puerto_maquina",), "q_puerto_maquina", 1, 65535)
    proto = _plano(c.d.get("protocolo") or "tcp")
    if proto not in ("tcp", "udp"):
        raise _NoVale(c.t("protocolo_mal"))
    nombre = c.nombre_nuevo(("nombre",), _NOMBRE_RED, "nombre_red_mal") if c.d.get("nombre") else f"{proto}{pp}"
    abierta = _clave(c.d.get("modo") or "") in ("todalared", "totalaxarxa", "wholenetwork", "abierta", "oberta", "open",
                                                 "todas", "all")
    ip = "" if abierta else "127.0.0.1"
    n = _adaptador_nat(c)
    c.listo()
    regla = f"{nombre},{proto},{ip},{pp},,{pm}"
    etiqueta = c.t("l_puerto", r=nombre, m=c.nombre)
    ahora = c.t("v_regla", ip=ip or "*", pp=pp, pm=pm, proto=proto)
    for r in _reglas(c.i):
        if r["nombre"] == nombre:
            if r["texto"] == regla:
                return c.ya_estaba(etiqueta, ahora)
            raise _NoVale(c.t("regla_otra", r=nombre, m=c.nombre))
    for otro, uuid in _maquinas():      # que no choque con la regla de otra máquina (o de esta)
        for r in _reglas(c.i if uuid == c.uuid else _info(uuid)):
            if r["pp"] == str(pp) and r["proto"] == proto:
                raise _NoVale(c.t("puerto_de_otra", p=pp, r=r["nombre"], m2=otro))
    if not _puerto_libre(pp, ip, proto):
        raise _NoVale(c.t("puerto_ocupado", p=pp))
    encendida = c.clase in ("encendida", "pausada")
    if encendida:
        ordenes = [["controlvm", c.uuid, f"natpf{n}", regla]]
    else:
        falta = c.exige_apagada()
        if falta:
            return falta
        ordenes = [["modifyvm", c.uuid, f"--nat-pf{n}={regla}"]]
    aviso = c.t("como_entrar", como=_como_entrar(pp, pm, c.idioma))
    previo = (" · " + c.t("v_toda_la_red")) if abierta else ""
    return c.cambiar(ordenes, lambda i: any(r["texto"] == regla for r in _reglas(i)),
                     _cambio(c, etiqueta, c.t("v_no_habia"), ahora), c.t("v_no_habia"), ahora, aviso=aviso,
                     aviso_previo=previo, en_marcha=encendida)


def _quitar_puerto(c):
    c.maquina()
    nombre = c.nombre_nuevo(("nombre",), _NOMBRE_RED, "nombre_red_mal")
    c.listo()
    if not any(r["nombre"] == nombre for r in _reglas(c.i)):
        raise _NoVale(c.t("regla_no", r=nombre, m=c.nombre), "no_encontrado")
    n = _adaptador_nat(c)
    etiqueta = c.t("l_puerto", r=nombre, m=c.nombre)
    encendida = c.clase in ("encendida", "pausada")
    if encendida:
        ordenes = [["controlvm", c.uuid, f"natpf{n}delete", nombre]]
    else:
        falta = c.exige_apagada()
        if falta:
            return falta
        ordenes = [["modifyvm", c.uuid, f"--nat-pf{n}=delete", nombre]]
    return c.cambiar(ordenes, lambda i: not any(r["nombre"] == nombre for r in _reglas(i)),
                     _cambio(c, etiqueta, nombre, c.t("v_se_quita")), nombre, c.t("v_se_quita"), en_marcha=encendida)


# ---------------------------------------------------------------- discos y DVD


def _disco_nuevo(c):
    c.maquina()
    gb = c.numero(("gb", "valor"), "q_disco", 1, MAX_DISCO_GB, " GB")
    c.listo()
    falta = c.exige_apagada()
    if falta:
        return falta
    carpeta = c.carpeta_de_la_maquina()
    libre = c.cabe(0, carpeta)
    base = re.sub(r"[^A-Za-z0-9 _.()+-]", "_", c.nombre)
    k = 2
    while os.path.exists(os.path.join(carpeta, f"{base}-disco{k}.vdi")):
        k += 1
    archivo = os.path.join(carpeta, f"{base}-disco{k}.vdi")
    ctl = _elige_ctl(c.i, "hdd")
    sitio = _hueco(c, c.i, ctl) if ctl else None
    if not sitio:
        raise _NoVale(c.t("sin_hueco", m=c.nombre, cosa="disco"))
    aviso = c.t("aviso_disco", gb=gb, libre=_gb(libre, c.idioma)) if libre is not None and libre < gb else ""
    cambio = c.t("c_disco_nuevo", gb=gb, m=c.nombre, r=c.corta(archivo))
    # si falla a medias: el disco recién creado no queda suelto y la controladora vuelve a los puertos que tenía
    ordenes = ([sitio[2]] if sitio[2] else []) + [
        (["createmedium", "disk", f"--filename={archivo}", f"--size={gb * 1024}", "--format=VDI", "--variant=Standard"],
         lambda: _quitar_disco_suelto(c, archivo)),
        ["storageattach", c.uuid, f"--storagectl={ctl['nombre']}", f"--port={sitio[0]}", f"--device={sitio[1]}",
         "--type=hdd", f"--medium={archivo}"]]
    return c.cambiar(ordenes, lambda i: any(r["clase"] == "hdd" and os.path.realpath(r["medio"]) == archivo
                                            for r in _ranuras(i)), cambio, "", c.corta(archivo), aviso=aviso)


def _quitar_disco_suelto(c, archivo):
    """Para deshacer: el disco recién creado, si no lo tiene puesto la máquina, se cierra y se borra."""
    if not os.path.exists(archivo):
        return None
    if not any(os.path.realpath(r["medio"]) == archivo for r in _ranuras(_info(c.uuid))):
        _vbox(["closemedium", "disk", archivo, "--delete"], 60)
    return "" if not os.path.exists(archivo) else c.t("queda_disco", r=c.corta(archivo))


def _dvds(i):
    return [r for r in _ranuras(i) if r["clase"] == "dvd"]


def _ordenes_dvd(c, medio):
    """Las órdenes para poner `medio` (la ruta entera de una ISO, o "emptydrive") en el primer lector; si no hay lector,
    en un sitio libre (ampliando la controladora si hace falta, con lo que lo deshace). Nunca «additions»: esa palabra
    solo la entiende VirtualBox si en el puerto ya hay un lector."""
    lectores = _dvds(c.i)
    if lectores:
        r = lectores[0]
        return [["storageattach", c.uuid, f"--storagectl={r['ctl']}", f"--port={r['puerto']}", f"--device={r['disp']}",
                 "--type=dvddrive", f"--medium={medio}"]]
    ctl = _elige_ctl(c.i, "dvd")
    sitio = _hueco(c, c.i, ctl) if ctl else None
    if not sitio:
        raise _NoVale(c.t("sin_hueco", m=c.nombre, cosa="DVD"))
    return ([sitio[2]] if sitio[2] else []) + [
        ["storageattach", c.uuid, f"--storagectl={ctl['nombre']}", f"--port={sitio[0]}", f"--device={sitio[1]}",
         "--type=dvddrive", f"--medium={medio}"]]


def _poner_dvd(c, medio):
    """Pone `medio` en el primer lector, o añade uno (apagada). Lo que deshace cada orden queda en `c.deshacer`."""
    for o in _ordenes_dvd(c, medio):
        if isinstance(o, tuple):
            c.mandar(o[0], deshacer=o[1])
        else:
            c.mandar(o)


def _dvd(c, medio, ahora, comprobar):
    lectores = _dvds(c.i)
    etiqueta = c.t("l_dvd", m=c.nombre)
    antes_medio = lectores[0]["medio"] if lectores else ""
    llano = lambda m: c.t("v_vacio") if m in ("", "emptydrive") else (  # noqa: E731
        c.t("v_additions") if m.endswith("VBoxGuestAdditions.iso") else f"«{c.corta(m)}»" if os.path.isabs(m) else m)
    antes = llano(antes_medio)
    if lectores and comprobar(antes_medio):
        return c.ya_estaba(etiqueta, antes)
    encendida = c.clase in ("encendida", "pausada")
    if not lectores and encendida:
        return c.res("necesita_apagada", c.t("sin_dvd_encendida", m=c.nombre), necesita="apagar")
    if not encendida:
        falta = c.exige_apagada()
        if falta:
            return falta
    return c.cambiar(_ordenes_dvd(c, medio), lambda i: any(comprobar(r["medio"]) for r in _dvds(i)[:1]),
                     _cambio(c, etiqueta, antes, ahora), antes, ahora, en_marcha=encendida)


def _iso(c):
    c.maquina()
    iso = c.archivo_del_alumno((".iso",), "no_es_iso")
    c.listo()
    return _dvd(c, iso, f"«{c.corta(iso)}»", lambda m: m == iso)


def _sacar_iso(c):
    c.maquina()
    c.listo()
    return _dvd(c, "emptydrive", c.t("v_vacio"), lambda m: m in ("", "emptydrive"))


def _mismo_archivo(a, b):
    return bool(a) and bool(b) and os.path.isabs(a) and os.path.realpath(a) == os.path.realpath(b)


def _guest_additions(c):
    c.maquina()
    iso = _iso_additions()      # (por su ruta entera: «additions» falla si en el puerto no hay ya un lector)
    if not iso:
        raise _NoVale(c.t("sin_iso_additions"), "no_encontrado")
    c.listo()
    return _dvd(c, iso, c.t("v_additions"), lambda m: _mismo_archivo(m, iso))


def _disco_de(c, nombre):
    """La ranura del disco de la máquina con ese nombre de archivo (sin mirar mayúsculas)."""
    discos = [r for r in _ranuras(c.i) if r["clase"] == "hdd"]
    hallados = [r for r in discos if os.path.basename(r["medio"]).casefold() == nombre.casefold()
                or os.path.splitext(os.path.basename(r["medio"]))[0].casefold() == nombre.casefold()]
    if len(hallados) != 1:
        lista = c.t("hay", lista=", ".join(os.path.basename(r["medio"]) for r in discos)) if discos else ""
        raise _NoVale(c.t("disco_no", m=c.nombre, d=nombre, lista=lista), "no_encontrado")
    return hallados[0]


def _quitar_disco(c):
    c.maquina()
    nombre = c.texto("nombre", "q_disco_cual")
    c.listo()
    r = _disco_de(c, nombre)
    d = os.path.basename(r["medio"])
    primero = min((x for x in _ranuras(c.i) if x["clase"] == "hdd"), key=lambda x: (x["ctl"], x["puerto"], x["disp"]))
    if r is primero or (r["ctl"], r["puerto"], r["disp"]) == (primero["ctl"], primero["puerto"], primero["disp"]):
        raise _NoVale(c.t("disco_arranque", d=d, m=c.nombre))
    falta = c.exige_apagada()
    if falta:
        return falta
    cambio = c.t("c_quitar_disco", d=d, m=c.nombre)
    pierde = c.t("p_quitar_disco")
    ordenes = [["storageattach", c.uuid, f"--storagectl={r['ctl']}", f"--port={r['puerto']}", f"--device={r['disp']}",
                "--medium=none"]]
    return _nivel2(c, ordenes, lambda i: not any(x["medio"] == r["medio"] for x in _ranuras(i)), cambio, pierde)


def _uso_discos():
    """{uuid de disco: [nombres de máquinas que lo tienen puesto]}."""
    uso = {}
    for nombre, uuid in _maquinas():
        for r in _ranuras(_info(uuid)):
            if r["clase"] == "hdd" and r["uuid"]:
                uso.setdefault(r["uuid"].lower(), []).append(nombre)
    return uso


def _borrar_disco(c):
    nombre = c.texto("nombre", "q_disco_cual")
    c.listo()
    raiz = c.carpeta_maquinas()
    hallados = [d for d in _discos_registrados() if _dentro(os.path.realpath(d["ruta"]), raiz)
                and os.path.basename(d["ruta"]).casefold() in (nombre.casefold(), (nombre + ".vdi").casefold())]
    if len(hallados) != 1:
        raise _NoVale(c.t("disco_no_registrado", d=nombre), "no_encontrado")
    disco = hallados[0]
    usan = _uso_discos().get(disco["uuid"].lower())
    if usan:
        raise _NoVale(c.t("disco_en_uso", d=os.path.basename(disco["ruta"]), m2=usan[0]))
    gb = _tamano(disco["ruta"]) / 1024 ** 3
    cambio = c.t("c_borrar_disco", d=os.path.basename(disco["ruta"]), gb=_gb(gb, c.idioma))
    return _nivel2(c, [["closemedium", "disk", disco["uuid"], "--delete"]],
                   lambda i: not os.path.exists(disco["ruta"]), cambio, c.t("p_borrar_disco"))


def _nivel2(c, ordenes, comprobar, cambio, pierde, largo=False, datos=None):
    """Lo de nivel 2: el resultado lleva aparte («datos.pierde») la frase de lo que se pierde, para la tarjeta roja."""
    datos = dict(datos or {}, pierde=pierde)
    return c.cambiar(ordenes, comprobar, cambio, aviso_previo=": " + pierde, largo=largo, datos=datos)


# ---------------------------------------------------------------- carpetas compartidas


def _carpeta(c):
    c.maquina()
    real = c.carpeta_del_alumno()
    raiz = os.path.realpath(c.carpeta_maquinas())
    if _dentro(real, raiz) or _dentro(raiz, real):      # (ahí están los discos de todas las máquinas)
        raise _NoVale(c.t("carpeta_maquinas", carpeta=c.corta(raiz)))
    solo_lectura = c.d.get("solo_lectura", True)
    solo_lectura = not (solo_lectura is False or _plano(solo_lectura) in ("false", "no", "0"))
    # (con escritura, solo si lo pide claro en el mismo mensaje en el que escribe la carpeta)
    suyos = [t for t in c.textos or [] if _escrita(c.ruta_escrita, [t])]
    if not solo_lectura and not any(_ESCRITURA.search(t) and not _SIN_ESCRITURA.search(t) for t in suyos):
        raise _NoVale(c.t("escritura_no_pedida"))
    nombre = c.nombre_nuevo(("nombre",), _NOMBRE_RED, "nombre_red_mal") if c.d.get("nombre") else \
        (re.sub(r"[^A-Za-z0-9_.-]", "_", os.path.basename(real)).strip("._-")[:41] or "compartida")
    if not _NOMBRE_RED.fullmatch(nombre):
        nombre = "compartida"
    c.listo()
    hay = _carpetas(c.i)
    etiqueta = c.t("l_carpeta", n=nombre, m=c.nombre)
    if nombre in hay:
        if os.path.realpath(hay[nombre]["ruta"]) == real:
            return c.ya_estaba(etiqueta, f"«{c.corta(real)}»")
        raise _NoVale(c.t("carpeta_otra", m=c.nombre, n=nombre))
    encendida = c.clase in ("encendida", "pausada")
    if not encendida:
        falta = c.exige_apagada()
        if falta:
            return falta
    orden = ["sharedfolder", "add", c.uuid, f"--name={nombre}", f"--hostpath={real}"] + \
        (["--readonly"] if solo_lectura else []) + ["--automount"] + (["--transient"] if encendida else [])
    cambio = c.t("c_carpeta_l" if solo_lectura else "c_carpeta_e", n=nombre, m=c.nombre, r=c.corta(real))
    aviso = "" if _additions(c.i) else c.t("sin_additions", m=c.nombre)
    return c.cambiar([orden], lambda i: os.path.realpath(_carpetas(i).get(nombre, {}).get("ruta") or "/-") == real,
                     cambio, c.t("v_no_habia"), f"«{c.corta(real)}»", aviso=aviso, en_marcha=encendida,
                     datos={"solo_lectura": solo_lectura})


def _quitar_carpeta(c):
    c.maquina()
    nombre = c.nombre_nuevo(("nombre",), _NOMBRE_RED, "nombre_red_mal")
    c.listo()
    hay = _carpetas(c.i)
    if nombre not in hay:
        raise _NoVale(c.t("carpeta_no", m=c.nombre, n=nombre), "no_encontrado")
    encendida = c.clase in ("encendida", "pausada")
    if not encendida:
        falta = c.exige_apagada()
        if falta:
            return falta
    elif not hay[nombre]["transitoria"]:      # la de siempre de una máquina encendida: hay que apagarla
        return c.exige_apagada()
    orden = ["sharedfolder", "remove", c.uuid, f"--name={nombre}"] + (["--transient"] if hay[nombre]["transitoria"] else [])
    return c.cambiar([orden], lambda i: nombre not in _carpetas(i), c.t("c_quitar_carpeta", n=nombre, m=c.nombre),
                     nombre, c.t("v_se_quita"), en_marcha=encendida)


# ---------------------------------------------------------------- instantáneas


def _instantanea(c):
    c.maquina()
    nombre = c.nombre_nuevo(("nombre", "valor"))
    descripcion = c.texto("descripcion", "q_descripcion", obligatorio=False, tope=MAX_DESCRIPCION)
    c.listo()
    if any(s["nombre"].casefold() == nombre.casefold() for s in _instantaneas(c.i)):
        raise _NoVale(c.t("instantanea_usada", m=c.nombre, n=nombre))
    clase = c.clase
    if clase not in ("apagada", "encendida", "pausada", "guardada"):
        return c.exige_apagada()
    orden = ["snapshot", c.uuid, "take", nombre] + ([f"--description={descripcion}"] if descripcion else []) + \
        (["--live"] if clase in ("encendida", "pausada") else [])
    return c.cambiar([orden], lambda i: any(s["nombre"] == nombre for s in _instantaneas(i)),
                     c.t("c_instantanea", n=nombre, m=c.nombre), "", nombre, largo=True)


def _instantanea_de(c, nombre):
    hay = _instantaneas(c.i)
    for s in hay:
        if s["nombre"] == nombre:
            return s
    casi = [s for s in hay if s["nombre"].casefold() == nombre.casefold()]
    if len(casi) == 1:
        return casi[0]
    lista = c.t("hay", lista=", ".join(s["nombre"] for s in hay)) if hay else ""
    raise _NoVale(c.t("instantanea_no", m=c.nombre, n=nombre, lista=lista), "no_encontrado")


def _restaurar(c):
    c.maquina()
    nombre = c.texto("nombre", "q_nombre") if c.d.get("nombre") else c.texto("valor", "q_nombre")
    c.listo()
    s = _instantanea_de(c, nombre)
    falta = c.exige_apagada()
    if falta:
        return falta
    return _nivel2(c, [["snapshot", c.uuid, "restore", s["uuid"]]], {"CurrentSnapshotUUID": s["uuid"]},
                   c.t("c_restaurar", m=c.nombre, n=s["nombre"]), c.t("p_restaurar"), largo=True)


def _borrar_instantanea(c):
    c.maquina()
    nombre = c.texto("nombre", "q_nombre") if c.d.get("nombre") else c.texto("valor", "q_nombre")
    c.listo()
    s = _instantanea_de(c, nombre)
    falta = c.exige_apagada()
    if falta:
        return falta
    return _nivel2(c, [["snapshot", c.uuid, "delete", s["uuid"]]],
                   lambda i: not any(x["uuid"] == s["uuid"] for x in _instantaneas(i)),
                   c.t("c_borrar_instantanea", n=s["nombre"], m=c.nombre), c.t("p_borrar_instantanea"), largo=True)


# ---------------------------------------------------------------- clonar, exportar, importar, borrar


def _tam_maquina(c):
    """Lo que ocupan de verdad los discos de la máquina (los de su carpeta, instantáneas incluidas, y los de fuera que
    tenga puestos), en GB."""
    carpeta = os.path.dirname(c.i.get("CfgFile", "")) if os.path.isabs(c.i.get("CfgFile", "")) else ""
    rutas = set()
    if carpeta and os.path.isdir(carpeta):
        for raiz, _dirs, archivos in os.walk(carpeta):
            rutas.update(os.path.join(raiz, a) for a in archivos if a.lower().endswith((".vdi", ".vmdk", ".vhd", ".vhdx")))
    rutas.update(r["medio"] for r in _ranuras(c.i) if r["clase"] == "hdd" and os.path.isabs(r["medio"]))
    return sum(_tamano(os.path.realpath(r)) for r in {os.path.realpath(x) for x in rutas}) / 1024 ** 3


def _clonar(c):
    c.maquina()
    nombre = c.nombre_libre(("nombre",))
    enlazado = _clave(c.d.get("modo") or "") in ("enlazado", "enllacat", "linked", "link")
    c.listo()
    falta = c.exige_apagada()
    if falta:
        return falta
    raiz = c.carpeta_maquinas()
    orden = ["clonevm", c.uuid, f"--name={nombre}", "--register", "--mode=machine"]
    if enlazado:
        actual = next((s for s in _instantaneas(c.i) if s["actual"]), None)
        if not actual:
            raise _NoVale(c.t("sin_instantanea_enlazada", m=c.nombre))
        orden += ["--options=Link", f"--snapshot={actual['uuid']}"]
        c.cabe(1, raiz)
        cambio = c.t("c_clonar_enlazado", m=c.nombre, n=nombre, s=actual["nombre"])
    else:
        gb = _tam_maquina(c) * 1.1
        c.cabe(gb, raiz)
        cambio = c.t("c_clonar", m=c.nombre, n=nombre, gb=_gb(gb, c.idioma))
    macs = {_adaptador(c.i, n)["mac"].upper() for n in ADAPTADORES if _adaptador(c.i, n)["tipo"] != "none"} - {""}
    origen = c.nombre

    def comprobar(_i):
        hallada = _resolver(nombre)
        if not hallada:
            return False
        nueva = _info(hallada[1])
        c.datos_clon = {"uuid": hallada[1]}
        c.macs_iguales = bool(macs & {_adaptador(nueva, n)["mac"].upper() for n in ADAPTADORES} - {""})
        return bool(nueva)

    r = c.cambiar([orden], comprobar, cambio, origen, nombre, aviso_previo=c.t("largo"), largo=True)
    if r["estado"] == "hecho":
        r["datos"] = getattr(c, "datos_clon", {})
        if getattr(c, "macs_iguales", False):
            r["texto"] += c.t("macs_iguales", m=origen)
    return r


def _exportar(c):
    c.maquina()
    destino = c.carpeta_del_alumno() if c.d.get("ruta") else ""
    c.listo()
    falta = c.exige_apagada()
    if falta:
        return falta
    raiz = c.carpeta_maquinas()
    carpeta = destino or os.path.join(raiz, "Exportadas")
    archivo = os.path.join(carpeta, re.sub(r"[^A-Za-z0-9 _.()+-]", "_", c.nombre) + ".ova")
    if not destino and not _dentro(os.path.realpath(carpeta) if os.path.exists(carpeta) else carpeta, raiz):
        raise _NoVale(c.t("fuera_carpeta", carpeta=c.corta(raiz)))
    if os.path.lexists(archivo):      # (también un enlace roto: se escribiría a través de él)
        raise _NoVale(c.t("archivo_existe", r=c.corta(archivo)))
    gb = _tam_maquina(c) * 1.1
    c.cabe(gb, carpeta if os.path.isdir(carpeta) else raiz)
    cambio = c.t("c_exportar", m=c.nombre, r=c.corta(archivo), gb=_gb(gb, c.idioma))
    ordenes = [["export", c.uuid, f"--output={archivo}", "--ovf20", "--manifest"]]
    if c.modo == "hacer":      # si la exportación falla: fuera el archivo a medio escribir y la carpeta si la he creado yo
        if not os.path.isdir(carpeta):
            os.makedirs(carpeta)
            c.deshacer.append(lambda: _quitar_carpeta_vacia(carpeta))
        c.deshacer.append(lambda: _quitar_a_medias(c, archivo))
    return c.cambiar(ordenes, lambda i: os.path.isfile(archivo) and _tamano(archivo) > 0, cambio, "", c.corta(archivo),
                     aviso_previo=c.t("largo"), largo=True, datos={"archivo": c.corta(archivo)})


def _quitar_a_medias(c, archivo):
    """Para deshacer una exportación que ha fallado: el archivo que no existía antes y ha quedado a medio escribir."""
    if not os.path.lexists(archivo):
        return None
    try:
        os.remove(archivo)
        return ""
    except OSError:
        return c.t("queda_archivo", r=c.corta(archivo))


def _quitar_carpeta_vacia(carpeta):
    """Para deshacer: la carpeta que se acaba de crear, si sigue vacía (si no lo está, se deja: no se toca nada suyo)."""
    try:
        if os.path.isdir(carpeta) and not os.listdir(carpeta):
            os.rmdir(carpeta)
            return ""
    except OSError:
        pass
    return None


def _leer_importacion(c, archivo):
    """Lo que saldría al importar (`import --dry-run`, que no crea nada): nombre, memoria, procesadores y discos."""
    ok, out, err = _vbox(["import", archivo, "--dry-run"], 120)
    if not ok:
        raise _NoVale(c.t("importar_no_leo", r=c.corta(archivo), dice=_traducir(err or out, c.idioma)[1]))
    nombre = re.search(r'Suggested VM name "(.+?)"', out)
    mem = re.search(r"Guest memory:\s*(\d+)", out)
    cpus = re.search(r"Number of CPUs:\s*(\d+)", out)
    return {"nombre": nombre.group(1) if nombre else "", "memoria": int(mem.group(1)) if mem else 0,
            "cpus": int(cpus.group(1)) if cpus else 0, "discos": len(re.findall(r"Hard disk image:", out))}


def _importar(c):
    archivo = c.archivo_del_alumno((".ova", ".ovf"), "no_es_ova")
    pedido = c.d.get("nombre")
    if pedido not in (None, ""):
        c.nombre_libre(("nombre",))
    c.listo()
    raiz = c.carpeta_maquinas()
    vista = _leer_importacion(c, archivo)
    nombre = c.nombre_libre(("nombre",)) if pedido not in (None, "") else None
    if nombre is None:
        c.d["nombre"] = vista["nombre"]
        nombre = c.nombre_libre(("nombre",))
    if archivo.lower().endswith(".ova"):
        gb = _tamano(archivo) * 2.2 / 1024 ** 3      # dentro van comprimidos: al sacarlos ocupan más
    else:
        carpeta = os.path.dirname(archivo)
        gb = sum(_tamano(os.path.join(carpeta, a)) for a in os.listdir(carpeta)
                 if a.lower().endswith((".vmdk", ".vdi", ".vhd"))) * 1.1 / 1024 ** 3
    c.cabe(gb, raiz)
    c.nombre = nombre
    cambio = c.t("c_importar", r=c.corta(archivo), n=nombre, mem=c.t("v_mb", v=vista["memoria"]),
                 cpus=_cpus_llano(vista["cpus"] or 1, c.idioma), discos=vista["discos"])
    orden = ["import", archivo, "--vsys=0", f"--vmname={nombre}", f"--basefolder={raiz}"]

    def comprobar(_i):
        hallada = _resolver(nombre)
        if hallada:
            c.uuid = hallada[1]
        return bool(hallada)

    return c.cambiar([orden], comprobar, cambio, "", nombre, aviso_previo=c.t("largo"), largo=True)


def _borrar(c):
    c.maquina()
    lista = _clave(c.d.get("modo") or "") in ("lista", "quitarlista", "quitardelalista", "treuredelallista", "unregister",
                                               "registro")
    c.listo()
    if c.clase not in ("apagada", "guardada"):
        return c.exige_apagada()
    carpeta = os.path.dirname(c.i.get("CfgFile", ""))
    if lista:
        c.nivel = 1
        return c.cambiar([["unregistervm", c.uuid]], lambda i: not _resolver(c.uuid),
                         c.t("c_quitar_lista", m=c.nombre, r=c.corta(carpeta)), c.nombre, c.t("v_se_quita"))
    carpeta = c.carpeta_de_la_maquina()      # (con --delete se va su carpeta: solo si está en la de máquinas)
    raiz = c.carpeta_maquinas()
    discos = [r for r in _ranuras(c.i) if r["clase"] == "hdd"]
    otros = _uso_discos()
    for r in discos:
        real = os.path.realpath(r["medio"])
        if not os.path.isabs(r["medio"]) or not _dentro(real, raiz):
            raise _NoVale(c.t("disco_fuera", d=os.path.basename(r["medio"]), m=c.nombre))
        compartido = [m for m in otros.get(r["uuid"].lower(), []) if m != c.nombre]
        if compartido:
            raise _NoVale(c.t("disco_compartido", d=os.path.basename(r["medio"]), m2=compartido[0]))
    gb = _tam_maquina(c)
    pierde = c.t("p_borrar", k=len(discos), gb=_gb(gb, c.idioma), s=len(_instantaneas(c.i)))
    cfg = c.i.get("CfgFile", "")
    return _nivel2(c, [["unregistervm", c.uuid, "--delete"]], lambda i: not _resolver(c.uuid) and not os.path.exists(cfg),
                   c.t("c_borrar", m=c.nombre, r=c.corta(carpeta)), pierde)


# ---------------------------------------------------------------- redes del anfitrión


def _red_nat(c):
    con_barra = lambda k: "/" in str(c.d.get(k) or "")  # noqa: E731  (la dirección puede venir en «red» o en «valor»)
    nombre = c.nombre_nuevo(("nombre",) if con_barra("red") else ("nombre", "red"), _NOMBRE_RED, "nombre_red_mal")
    if _de_solo_anfitrion(nombre):
        raise _NoVale(c.t("nombre_red_ho", n=nombre))
    v = c.texto("valor", "q_red") if c.d.get("valor") or not con_barra("red") else c.texto("red", "q_red")
    try:
        red = ipaddress.ip_network(v.strip(), strict=True)
        if red.version != 4 or not 8 <= red.prefixlen <= 30:
            raise ValueError
    except ValueError:
        raise _NoVale(c.t("cidr_mal", v=v[:40])) from None
    dhcp = c.elegir(("dhcp", "modo"), _DHCP, "q_dhcp", "on, off") if any(
        c.d.get(k) not in (None, "") for k in ("dhcp", "modo")) else True
    netname = c.par("--netname", nombre)      # (para deshacerla: «natnetwork stop/remove» cuentan los argumentos)
    c.listo()
    c.nivel = 1
    hay = _natnets().get(nombre)
    if hay and hay["red"] != str(red):
        raise _NoVale(c.t("red_existe_otra", n=nombre, tiene=hay["red"], pide=red))
    srv = (_dhcps() or {}).get(nombre)
    etiqueta = c.t("l_red_nat", n=nombre)
    llano = lambda d: c.t("v_con_dhcp" if d else "v_sin_dhcp", red=red)  # noqa: E731
    antes = llano(hay["dhcp"]) if hay else c.t("v_no_habia")
    onoff = "on" if dhcp else "off"
    paso_red = None      # (la orden de la red, con la que la deshace si falla una de detrás)
    if not hay:
        paso_red = (["natnetwork", "add", f"--netname={nombre}", f"--network={red}", "--enable", f"--dhcp={onoff}"],
                    lambda: _quitar_red_nat_creada(c, nombre, netname))
    elif hay["dhcp"] != dhcp:
        paso_red = (["natnetwork", "modify", f"--netname={nombre}", f"--dhcp={onoff}"],
                    lambda: _volver_dhcp_nat(c, nombre, red, hay["dhcp"]))

    def red_bien(_i=None):
        n = _natnets().get(nombre, {})
        return n.get("red") == str(red) and n.get("dhcp") == dhcp

    rango = _rango_nat(red) if dhcp else None
    if not dhcp:      # sin DHCP: y sin servidor. «natnetwork modify --dhcp off» no lo quita ni para su proceso
        if not paso_red and not srv:      # (medido): se para («dhcpserver stop») y se quita
            return c.ya_estaba(etiqueta, llano(False))
        cambio = c.t("c_red_nat_sin" if not hay else "c_red_nat_sin_dhcp" if paso_red else "c_red_nat_quito_srv",
                     n=nombre, red=red) + (c.t("y_quito_srv") if srv and paso_red else "")
        ordenes = [paso_red] if paso_red else []
        if srv:      # (si falla detrás, en una red que ya existía se dice cómo queda su servidor; una nueva se quita)
            ordenes += [(["dhcpserver", "stop", f"--network={nombre}"],
                         (lambda: _volver_a_arrancar_srv(c, nombre)) if hay else None),
                        ["dhcpserver", "remove", f"--network={nombre}"]]
        return c.cambiar(ordenes, lambda i: red_bien() and _sin_servidor(nombre), cambio, antes, llano(False))
    if not rango:      # una red tan pequeña se queda con el reparto de VirtualBox (como en vm.nat_network)
        if not paso_red:
            return c.ya_estaba(etiqueta, llano(True))
        return c.cambiar([paso_red[0]], red_bien, c.t("c_red_nat" if not hay else "c_red_nat_dhcp", n=nombre, red=red),
                         antes, llano(True))

    def plan(srv):
        """(órdenes, clase, cambio, ahora, reinicia) con el servidor `srv` leído."""
        ordenes, clase = _plan_dhcp(nombre, red, rango, srv)
        de, a = (srv["de"], srv["a"]) if clase == "a_mano" else rango[1:]
        if clase != "a_mano":
            cambio = c.t("c_red_nat_rango" if not hay else "c_red_nat_dhcp_rango" if paso_red else "c_red_nat_pongo_rango",
                         n=nombre, red=red, de=de, a=a)
        else:      # (el reparto se dice tal como se ha leído en «list dhcpservers»)
            enciende = bool(ordenes)
            cambio = (c.t("c_red_nat_con" if not hay else "c_red_nat_dhcp", n=nombre, red=red)
                      + (c.t("y_enciendo") if enciende else "") if not hay or paso_red
                      else c.t("c_red_nat_enciendo", n=nombre, red=red))
        # el servidor ya estaba y la red también: podía estar en marcha con el reparto de antes (una red nueva, no). Al
        # encenderle el DHCP a una red que ya tenía servidor, también: «natnetwork modify --dhcp on» no arranca nada
        # (medido sin servidor; con él, sin medir) y el «restart» dice si su servidor está funcionando
        return ordenes, clase, cambio, c.t("v_con_rango", red=red, de=de, a=a), bool(hay and srv and (ordenes or paso_red))

    ordenes, clase, cambio, ahora, reinicia = plan(srv)
    a_mano = (lambda: c.t("y_a_mano", de=srv["de"], a=srv["a"])) if clase == "a_mano" else (lambda: "")  # noqa: E731
    if not paso_red and not ordenes:
        if clase == "a_mano":
            return c.res("ya_estaba", c.t("a_mano_ya", n=nombre, red=red, de=srv["de"], a=srv["a"]), ahora, ahora)
        return c.ya_estaba(etiqueta, ahora)
    if c.modo != "hacer":
        c.prever(([paso_red[0]] if paso_red else []) + ordenes
                 + ([["dhcpserver", "restart", f"--network={nombre}"]] if reinicia else []))
        return c.res("previsto", cambio + (c.t("y_reinicio") if reinicia else "") + a_mano(), antes, ahora)
    if paso_red:      # 1) la red (si falla, sale con el motivo de VirtualBox: no queda nada a medias)
        c.mandar(paso_red[0])
        if not red_bien():
            return c.res("no_comprobado", c.t("no_comprobado", cambio=cambio), antes, ahora)
    # 2) tras crear la red se mira su servidor DHCP: «natnetwork add» no lo crea; si ya lo hay (uno que quedó de antes,
    # o el de una red que ya existía), se mira qué reparte (puede haber cambiado desde la primera lectura)
    servidores = _dhcps()
    sin_rango = lambda dice, *leidos: _sin_rango(c, nombre, red, rango, dice, antes, *leidos)  # noqa: E731
    if servidores is None:
        return sin_rango(c.t("no_leo_dhcp"), None)
    srv = servidores.get(nombre)
    ordenes, clase, cambio, ahora, reinicia = plan(srv)
    a_mano = (lambda: c.t("y_a_mano", de=srv["de"], a=srv["a"])) if clase == "a_mano" else (lambda: "")  # noqa: E731
    try:
        for o in ordenes:
            c.mandar(o)
    except _NoVale as e:
        return sin_rango(e.texto, False, "no_enciendo" if clase == "a_mano" else "sin_rango")
    # 3) el servidor ya existía (la red podía estar en marcha con el reparto de antes): «dhcpserver restart». Si su
    # servidor no está funcionando, o se acaba de crear en una red que ya existía, se dice la verdad según la red esté
    # en marcha o no (nunca «dhcpserver start»: dejaría un servidor suelto)
    aviso = ""
    if reinicia:
        como = _reiniciar_srv(c, nombre)
        if como == "bien":
            cambio += c.t("y_reinicio")
        elif como == "no_va":
            extra, aviso = _cuando_entra(c, nombre)
            cambio += extra
        else:
            aviso = c.t("sin_reinicio", dice=como)
    elif hay and clase == "nuevo":
        extra, aviso = _cuando_entra(c, nombre)
        cambio += extra
    # 4) se comprueba leyendo «list dhcpservers»: el rango solo se dice si se ve
    servidores = _dhcps()
    if servidores is None:
        return sin_rango(c.t("no_leo_dhcp"), None)
    bien = _sigue_a_mano(servidores.get(nombre), srv, red) if clase == "a_mano" else \
        _srv_bien(servidores.get(nombre), red, rango)
    if not red_bien() or not bien:
        return sin_rango(c.t("no_veo_rango"), False, "no_enciendo" if clase == "a_mano" else "sin_rango")
    return c.res("hecho", c.t("hecho", cambio=cambio + a_mano()) + aviso, antes, ahora)


def _sin_rango(c, nombre, red, rango, dice, antes, servidores=False, clave="sin_rango"):
    """La red está (con DHCP) pero el rango no se ha podido poner o comprobar (o, con `clave` «no_enciendo», no se ha
    podido encender su servidor): se dice en llano y qué reparte ahora, solo lo que se ve en «list dhcpservers» (si no
    se puede leer, no se sabe). `servidores`: los ya leídos (None si no se han podido leer); si no se dan, se leen."""
    servidores = _dhcps() if servidores is False else servidores
    srv = (servidores or {}).get(nombre)
    if servidores is None:
        queda = c.t("queda_no_se")
    elif not srv:      # (sin servidor, VirtualBox crea el suyo al arrancar la red, con su rango: lo midió la prueba real)
        queda = c.t("queda_defecto")
    elif not _srv_de_la_red(srv, red):
        queda = c.t("queda_otro", ip=srv["ip"] or "?")
    elif not srv["activo"]:
        queda = c.t("queda_apagado")
    else:
        queda = c.t("queda_rango", de=srv["de"], a=srv["a"]) if srv["de"] and srv["a"] else c.t("queda_no_se")
    texto = c.t(clave, n=nombre, red=red, de=rango[1], a=rango[2], dice=str(dice).rstrip("."), queda=queda)
    return c.res("no_comprobado", texto, antes, c.t("v_con_dhcp", red=red))


def _quitar_nat_directo(nombre, netname):
    """Quitar la red NAT `nombre` sin dejar nada en marcha (para deshacer; lo mismo que `_quitar_red`, medido en la
    tercera prueba real): «natnetwork stop» (va bien aunque esté parada), «dhcpserver stop», «natnetwork remove» y
    «dhcpserver remove» si su servidor sigue en la lista. Quitarla en marcha sin pararla deja vivos sus procesos."""
    _vbox(["natnetwork", "stop", *netname], 60)
    if nombre in (_dhcps() or {}):
        _vbox(["dhcpserver", "stop", f"--network={nombre}"], 60)
    _vbox(["natnetwork", "remove", *netname], 60)
    if nombre in (_dhcps() or {}):
        _vbox(["dhcpserver", "remove", f"--network={nombre}"], 60)


def _quitar_red_nat_creada(c, nombre, netname):
    """Para deshacer: la red NAT recién creada y su servidor DHCP si lo tiene. "" si no queda nada; si no, lo que queda."""
    _quitar_nat_directo(nombre, netname)
    quedan, sigue = [], _natnets().get(nombre)
    if sigue:
        quedan.append(c.t("queda_red_nat", n=nombre, como=sigue["red"]))
    if nombre in (_dhcps() or {}):
        quedan.append(c.t("queda_srv_dhcp", n=nombre))
    return "; ".join(quedan)


def _volver_dhcp_nat(c, nombre, red, dhcp):
    """Para deshacer: el DHCP de la red NAT como estaba. "" si ha vuelto; si no, cómo ha quedado."""
    _vbox(["natnetwork", "modify", f"--netname={nombre}", f"--dhcp={'on' if dhcp else 'off'}"], 60)
    if _natnets().get(nombre, {}).get("dhcp") == dhcp:
        return ""
    return c.t("queda_red_nat", n=nombre, como=c.t("v_sin_dhcp" if dhcp else "v_con_dhcp", red=red))


def _quitar_red(c, tipo):
    nombre = c.texto("nombre", "q_red") if c.d.get("nombre") else c.texto("red", "q_red")
    if tipo == "hostonly" and not re.fullmatch(r"vboxnet\d{1,3}", nombre):
        raise _NoVale(c.t("hostonly_mal", v=nombre[:40]))
    # «natnetwork stop/remove» cuentan los argumentos: con «--netname=N» no llegan («Not enough parameters»); van en dos
    netname = c.par("--netname", nombre) if tipo == "natnetwork" else []
    c.listo()
    if nombre not in (_natnets() if tipo == "natnetwork" else _hostonlys()):
        raise _NoVale(c.t("red_no_existe", n=nombre), "no_encontrado")
    uso, clases = _uso_redes()
    usan = uso.get((tipo, nombre), [])
    for m in usan:
        if clases.get(m) in _EN_MARCHA:
            raise _NoVale(c.t("red_en_marcha", n=nombre, m2=m), "ocupado")
    cambio = c.t("c_quitar_red", n=nombre)
    if tipo == "natnetwork":
        # se para antes de quitarla: quitada en marcha, sus procesos (VBoxNetNAT y VBoxNetDHCP) se quedan vivos y
        # huérfanos (lo midió la tercera prueba real); «natnetwork stop» va bien aunque esté parada. Su servidor DHCP
        # no se va con ella: se para, y tras quitar la red se quita si sigue en la lista; si eso falla, la red ya no
        # está y se dice que queda el servidor
        # (si la red se llama como el servidor de una solo anfitrión, ese servidor no es suyo: no se toca)
        suyo = not _de_solo_anfitrion(nombre)
        srv = suyo and nombre in (_dhcps() or {})
        # (si falla algo de detrás, la red y su servidor ya están parados: se dice, si la red sigue)
        parada = lambda: c.t("queda_red_parada" + ("_srv" if srv else ""), n=nombre) \
            if nombre in _natnets() else None  # noqa: E731
        ordenes = [(["natnetwork", "stop", *netname], parada)] \
            + ([["dhcpserver", "stop", f"--network={nombre}"]] if srv else []) \
            + [(["natnetwork", "remove", *netname], lambda: c.t("queda_srv_sin_red", n=nombre))]
        if c.modo == "hacer" and suyo:
            ordenes.append(lambda: _quitar_srv_si_sigue(c, nombre))
        elif srv:
            ordenes.append(["dhcpserver", "remove", f"--network={nombre}"])
        if srv:
            cambio += c.t("y_su_srv")
        comprobar = lambda i: nombre not in _natnets() and (not suyo or _sin_servidor(nombre))  # noqa: E731
    else:
        ordenes = [["hostonlyif", "remove", nombre]]
        comprobar = lambda i: nombre not in _hostonlys()  # noqa: E731
    if usan:
        c.nivel = 2
        return _nivel2(c, ordenes, comprobar, cambio, c.t("p_quitar_red", maquinas=", ".join(f"«{m}»" for m in usan)))
    c.nivel = 1
    return c.cambiar(ordenes, comprobar, cambio, nombre, c.t("v_se_quita"))


def _red_solo_anfitrion(c):
    v = c.texto("valor", "q_red", obligatorio=False)
    c.listo()
    hay = _hostonlys()
    usadas = {d["ip"]: n for n, d in hay.items()}
    rango = ipaddress.ip_network("192.168.56.0/21")
    if v:
        try:
            red = ipaddress.ip_interface(v if "/" in v else v + "/24")
            if red.version != 4 or red.network.prefixlen != 24 or red.ip == red.network.network_address:
                raise ValueError
        except ValueError:
            raise _NoVale(c.t("cidr_mal", v=v[:40])) from None
        if not os.path.exists(NETWORKS_CONF) and not red.network.subnet_of(rango):
            raise _NoVale(c.t("hostonly_rango"))
        ip = str(red.ip) if red.ip != red.network.network_address else str(red.network.network_address + 1)
    else:
        libres = [f"192.168.{k}.1" for k in range(56, 64) if f"192.168.{k}.1" not in usadas]
        if not libres:
            raise _NoVale(c.t("hostonly_rango"))
        ip = libres[0]
    if ip in usadas:
        raise _NoVale(c.t("hostonly_usada", ip=ip, n=usadas[ip]))
    prefijo = ip.rsplit(".", 1)[0]
    servidor, de, a = f"{prefijo}.100", f"{prefijo}.101", f"{prefijo}.254"
    cambio = c.t("c_hostonly", ip=ip, de=de, a=a)
    if c.modo != "hacer":
        c.prever([["hostonlyif", "create"], ["hostonlyif", "ipconfig", "vboxnetN", f"--ip={ip}", "--netmask=255.255.255.0"],
                  ["dhcpserver", "add", "--interface=vboxnetN", f"--server-ip={servidor}", "--netmask=255.255.255.0",
                   f"--lower-ip={de}", f"--upper-ip={a}", "--enable"]])
        return c.res("previsto", cambio, c.t("v_no_habia"), ip)
    out = c.mandar(["hostonlyif", "create"])
    m = re.search(r"Interface '(vboxnet\d+)'", out)
    nueva = m.group(1) if m else next(iter(set(_hostonlys()) - set(hay)), "")
    if not nueva:
        return c.res("no_comprobado", c.t("no_comprobado", cambio=cambio), "", ip)
    c.deshacer.append(lambda: _quitar_red_ho(c, nueva))      # que no quede una red a medias
    try:
        c.mandar(["hostonlyif", "ipconfig", nueva, f"--ip={ip}", "--netmask=255.255.255.0"])
        c.mandar(["dhcpserver", "add", f"--interface={nueva}", f"--server-ip={servidor}", "--netmask=255.255.255.0",
                  f"--lower-ip={de}", f"--upper-ip={a}", "--enable"])
    except _NoVale as e:
        e = c.a_medias(e)
        return c.res(e.estado, e.texto, "", "")
    c.deshacer = []
    return c.cambiar([], lambda i: _hostonlys().get(nueva, {}).get("ip") == ip, cambio + f" («{nueva}»)", c.t("v_no_habia"),
                     f"{nueva} {ip}", datos={"nombre": nueva})


def _quitar_red_ho(c, nombre):
    """Para deshacer: la red solo anfitrión recién creada. "" si ya no está; si sigue, lo que ha quedado."""
    _vbox(["hostonlyif", "remove", nombre], 60)
    return "" if nombre not in _hostonlys() else c.t("queda_red_ho", n=nombre)


# ---------------------------------------------------------------- encender y apagar


def _esperar_estado(c, quiero, segundos):
    """Mira el estado cada PASO segundos hasta que sea una de `quiero` (clases) o se acabe el tiempo."""
    for _ in range(max(1, int(segundos // PASO))):
        c.leer()
        if c.clase in quiero:
            return True
        time.sleep(PASO)
    c.leer()
    return c.clase in quiero


def _encender(c):
    c.maquina()
    c.listo()
    etiqueta = c.t("l_maquina", m=c.nombre)
    clase = c.clase
    if clase == "encendida":
        return c.ya_estaba(etiqueta, c.llano)
    if clase == "pausada":
        return c.res("necesita_apagada", c.t("pausada_antes", m=c.nombre), necesita="reanudar")
    if clase not in ("apagada", "guardada"):
        return c.exige_apagada()
    _total, libre = _memoria_pc()
    pide = int(c.i.get("memory", "0") or 0) if str(c.i.get("memory", "0")).isdigit() else 0
    if libre is not None and libre - pide < RESERVA_MB:
        return c.res("no_cabe", c.t("sin_memoria", m=c.nombre, pide=pide, libre=libre, reserva=RESERVA_MB))
    return c.cambiar([["startvm", c.uuid, "--type=gui"]], lambda i: _esperar_estado(c, ("encendida",), 10),
                     c.t("c_encender", m=c.nombre), c.llano, _estado_llano("running", c.idioma))


def _apagar(c):
    c.maquina()
    c.listo()
    etiqueta = c.t("l_maquina", m=c.nombre)
    clase = c.clase
    if clase in ("apagada", "guardada"):
        return c.ya_estaba(etiqueta, c.llano)
    if clase == "pausada":
        return c.res("necesita_apagada", c.t("pausada_antes", m=c.nombre), necesita="reanudar")
    if clase == "colgada":
        return c.res("necesita_apagada", c.t("colgada", m=c.nombre), necesita="apagar_forzado")
    if clase != "encendida":
        return c.exige_apagada()
    cambio = c.t("c_apagar", m=c.nombre)
    if c.modo != "hacer":
        c.prever([["controlvm", c.uuid, "acpipowerbutton"]])
        return c.res("previsto", cambio + c.t("a_apagar"), c.llano, _estado_llano("poweroff", c.idioma))
    espera = ESPERA_APAGADO_WINDOWS if "windows" in c.i.get("ostype", "").lower() else ESPERA_APAGADO
    c.mandar(["controlvm", c.uuid, "acpipowerbutton"])
    apagada = _esperar_estado(c, ("apagada",), espera)
    if not apagada and c.clase == "encendida" and _additions(c.i):      # con Guest Additions, se le pide desde dentro
        try:
            c.mandar(["controlvm", c.uuid, "shutdown"])
            apagada = _esperar_estado(c, ("apagada",), ESPERA_SHUTDOWN)
        except _NoVale:
            apagada = False
    if not apagada:
        return c.res("no_comprobado", c.t("no_se_apaga", m=c.nombre, estado=c.llano, seg=espera), necesita="apagar_forzado")
    return c.res("hecho", c.t("hecho", cambio=cambio), _estado_llano("running", c.idioma), c.llano)


def _guardar_estado(c):
    c.maquina()
    c.listo()
    etiqueta = c.t("l_maquina", m=c.nombre)
    if c.clase in ("apagada", "guardada"):
        return c.ya_estaba(etiqueta, c.llano)
    if c.clase not in ("encendida", "pausada"):
        return c.exige_apagada()
    return c.cambiar([["controlvm", c.uuid, "savestate"]], lambda i: _clase(i.get("VMState", "")) == "guardada",
                     c.t("c_guardar_estado", m=c.nombre), c.llano, _estado_llano("saved", c.idioma))


def _reanudar(c):
    c.maquina()
    c.listo()
    if c.clase == "encendida":
        return c.ya_estaba(c.t("l_maquina", m=c.nombre), c.llano)
    if c.clase != "pausada":
        raise _NoVale(c.t("no_pausa", m=c.nombre, estado=c.llano))
    return c.cambiar([["controlvm", c.uuid, "resume"]], lambda i: _clase(i.get("VMState", "")) == "encendida",
                     c.t("c_reanudar", m=c.nombre), c.llano, _estado_llano("running", c.idioma))


def _apagar_forzado(c):
    c.maquina()
    c.listo()
    if c.clase == "apagada":
        return c.ya_estaba(c.t("l_maquina", m=c.nombre), c.llano)
    if c.clase == "guardada":
        return c.res("no_permitido", c.t("guardada", m=c.nombre), necesita="descartar_estado")
    return _nivel2(c, [["controlvm", c.uuid, "poweroff"]], lambda i: _esperar_estado(c, ("apagada",), 10),
                   c.t("c_apagar_forzado", m=c.nombre), c.t("p_apagar_forzado"))


def _reiniciar(c):
    c.maquina()
    c.listo()
    if c.clase == "colgada":
        return c.res("necesita_apagada", c.t("colgada", m=c.nombre), necesita="apagar_forzado")
    if c.clase not in ("encendida", "pausada"):
        raise _NoVale(c.t("apagada_antes", m=c.nombre, estado=c.llano), necesita="encender")
    return _nivel2(c, [["controlvm", c.uuid, "reset"]], lambda i: _clase(i.get("VMState", "")) in ("encendida", "pausada"),
                   c.t("c_reiniciar", m=c.nombre), c.t("p_reiniciar"))


def _descartar_estado(c):
    c.maquina()
    c.listo()
    if c.clase == "apagada":
        return c.ya_estaba(c.t("l_maquina", m=c.nombre), c.llano)
    if c.clase != "guardada":
        return c.res("no_permitido", c.t("necesita_apagada", m=c.nombre, estado=c.llano), necesita="apagar")
    return _nivel2(c, [["discardstate", c.uuid]], lambda i: _clase(i.get("VMState", "")) == "apagada",
                   c.t("c_descartar_estado", m=c.nombre), c.t("p_descartar_estado"))


# ---------------------------------------------------------------- la tabla y las entradas

_HACER = {
    "consultar": _consultar, "estado": _estado, "instantaneas": _ver_instantaneas, "sistemas": _ver_sistemas,
    "redes": _ver_redes, "espacio": _ver_espacio, "crear": _crear, "memoria": _memoria, "cpus": _cpus, "video": _video,
    "arranque": _arranque, "portapapeles": _portapapeles, "raton": _raton, "red": _red, "cable": _cable, "mac": _mac,
    "promiscuo": _promiscuo_op, "puerto": _puerto, "quitar_puerto": _quitar_puerto, "disco_nuevo": _disco_nuevo,
    "iso": _iso, "sacar_iso": _sacar_iso, "guest_additions": _guest_additions, "carpeta": _carpeta,
    "quitar_carpeta": _quitar_carpeta, "instantanea": _instantanea, "clonar": _clonar, "exportar": _exportar,
    "importar": _importar, "red_nat": _red_nat, "red_solo_anfitrion": _red_solo_anfitrion, "encender": _encender,
    "apagar": _apagar, "guardar_estado": _guardar_estado, "reanudar": _reanudar, "restaurar": _restaurar,
    "borrar_instantanea": _borrar_instantanea, "apagar_forzado": _apagar_forzado, "reiniciar": _reiniciar,
    "descartar_estado": _descartar_estado, "quitar_disco": _quitar_disco, "borrar_disco": _borrar_disco, "borrar": _borrar,
    "quitar_red_nat": lambda c: _quitar_red(c, "natnetwork"),
    "quitar_red_solo_anfitrion": lambda c: _quitar_red(c, "hostonly"),
}


def _correr(op, datos, idioma, textos_alumno, modo, avance=None):
    """Lo común de las tres entradas: la operación tiene que estar en la lista; nada lanza hacia fuera (salvo los
    AssertionError, que solo lanzan las pruebas: el cerrojo y la VirtualBox de mentira)."""
    idioma = idioma if idioma in IDIOMAS else "es"
    op = str(op or "").strip()
    if op not in OPS:
        r = {k: "" for k in CLAVES}
        r.update(ok=False, estado="no_permitido", op=op, nivel=0, datos={},
                 texto=_t("op_desconocida", idioma, op=op[:40], lista=", ".join(OPS)))
        return r
    c = _Op(op, datos, idioma, textos_alumno, modo, avance)
    try:
        return _HACER[op](c)
    except _Parar:
        return c.res("previsto", "")
    except _NoVale as e:
        return c.res(e.estado, e.texto, necesita=e.necesita)
    except AssertionError:
        raise
    except Exception:  # noqa: BLE001  (nada sale hacia fuera)
        return c.res("error", c.t("inesperado"))


def validar(op, datos=None, idioma="es", textos_alumno=None):
    """"" si la operación y sus datos valen; si no, el motivo exacto (para el modelo y para el alumno). Solo mira."""
    r = _correr(op, datos, idioma, textos_alumno, "validar")
    return "" if r["estado"] == "previsto" else r["texto"]


def previsto(op, datos=None, idioma="es", textos_alumno=None):
    """Qué haría `hacer` sin cambiar nada: estado "previsto" con la frase de la tarjeta («Memoria de «UbuntuSrv»:
    2048 MB → 4096 MB»), la orden de VBoxManage que se mandaría y el nivel; o el estado final si no hay nada que hacer
    («ya_estaba», «necesita_apagada», «no_permitido»…). En las de nivel 2, `datos["pierde"]` dice qué se pierde."""
    return _correr(op, datos, idioma, textos_alumno, "previsto")


def hacer(op, datos=None, idioma="es", textos_alumno=None, avance=None):
    """Hace la operación SIN preguntar (la tarjeta la saca quien llama) y la comprueba releyendo VirtualBox.
    `textos_alumno`: lo que ha escrito el alumno (las rutas tienen que salir de ahí). `avance(0-100)` recibe el avance
    de las órdenes largas (clonar, exportar, importar, instantáneas)."""
    return _correr(op, datos, idioma, textos_alumno, "hacer", avance)


def nivel(op, datos=None):
    """El nivel de riesgo de una operación (0, 1 o 2) antes de mirar nada. «borrar» solo de la lista es 1; quitar una
    red es 2 de entrada (baja a 1 en el resultado si ninguna máquina la usa)."""
    if op == "borrar" and _clave((datos or {}).get("modo") or "") in ("lista", "quitarlista", "quitardelalista",
                                                                      "treuredelallista", "unregister", "registro"):
        return 1
    return OPS[op].nivel if op in OPS else 0


# ---- atajos para el motor de prácticas (desatascar una máquina sin el Asistente)

def estado(maquina, idioma="es"):
    return hacer("estado", {"maquina": maquina}, idioma)


def consultar(maquina, idioma="es"):
    return hacer("consultar", {"maquina": maquina}, idioma)


def reiniciar(maquina, idioma="es"):
    return hacer("reiniciar", {"maquina": maquina}, idioma)


def reanudar(maquina, idioma="es"):
    return hacer("reanudar", {"maquina": maquina}, idioma)


def raton_tableta(maquina, idioma="es"):
    return hacer("raton", {"maquina": maquina}, idioma)


def guardar_estado(maquina, idioma="es"):
    return hacer("guardar_estado", {"maquina": maquina}, idioma)


def captura(maquina, ruta, timeout=15):
    """La pantalla de una máquina encendida, guardada en `ruta` (PNG), para verla en la página antes de ejecutar. Solo
    mira: no cambia nada de la máquina. True si VirtualBox la ha dado."""
    ok, _, _ = _vbox(["controlvm", str(maquina), "screenshotpng", str(ruta)], timeout=timeout)
    return bool(ok)
