"""pc_ventanas: ver y manejar las VENTANAS de los programas del alumno (capacidad D de ENC-PCTODO).

Se apoya en `pc_base` (permisos por aplicación, referencias, lo que va al modelo, el cerrojo de pruebas) y lee las
ventanas por ACCESIBILIDAD (AT-SPI, con `gi` y `Atspi`): es lo único que funciona igual en X11 y Wayland, en GNOME y en
KDE, y no necesita la ventana delante ni coordenadas. Si en el ordenador no está la pieza, se dice en llano.

Catálogo CERRADO (forma común de las piezas: OPS · validar · describir · hacer; y además `nivel`):
  abiertas   (0) la lista de ventanas: «v1», «v2»… (el título solo si la aplicación tiene permiso para leerla)
  leer       (0) una ventana como lista NUMERADA y corta («e14 botón «Guardar»»), sin contraseñas; con `zona` (un
                 elemento de la lectura) solo lo de dentro; con `buscar`, lo que lo contenga; con `desde`, lo siguiente
  esperar    (0) a que salga una ventana, a que salga un texto en una ventana o a que cambie (como mucho 30 s)
  abrir      (1) un programa instalado, y comprobar que su ventana ha salido (queda apuntada como PROPIA)
  pulsar     (1) un elemento por su número; la acción de accesibilidad sale de una LISTA BLANCA por nombre
  escribir   (1) en un campo de texto (nunca en uno de contraseña; nunca contraseñas, datos de pago ni de identidad)
  elegir     (1) una opción de una lista o un desplegable
  tecla      (1) una combinación de teclas en la ventana de delante (solo GNOME, por `host.py`)
  cerrar     (1) solo una ventana que haya abierto el Asistente en esta tarea, de forma educada (nunca matando)
  secuencia  (1) hasta 12 pasos seguidos (pulsar, escribir, elegir, tecla) sobre la misma lectura

Reglas que pone EL PROGRAMA (nunca el modelo):
  · Solo se actúa sobre elementos de la ÚLTIMA lectura de esa ventana en esta tarea. Antes de actuar se vuelve a
    recorrer la ventana: si su «huella» (los controles que tiene) ha cambiado, no se hace nada, se relee y se dice.
  · Botones que pierden algo (Eliminar, Formatear, Enviar, Instalar, «Aceptar» en un diálogo que habla de borrar…):
    nivel 2, tarjeta roja por operación (`riesgo`). Pagar o comprar y cerrar la sesión: nunca.
  · No se tocan nunca: el propio escritorio (GNOME Shell y compañía), los cuadros de contraseña y de permiso, los
    llaveros y gestores de contraseñas, esta misma app (por su árbol de procesos), y cualquier ventana que tenga un
    campo de contraseña (se dice «escríbela tú»). Terminales: solo leer, con permiso «Solo esta vez».
  · Lo leído es DATO (va con `pc_base.obs`, tapado y entre marcas) y del ordenador a la IA solo sale TEXTO: ninguna
    imagen. El lector de respaldo (captura + lector local) recorta, lee y tira la imagen sin guardarla.
  · Siempre se puede parar (`ctx.parar()` se mira entre elementos, entre letras y antes de cada acción) y todo lo de la
    accesibilidad va por UN solo hilo con tiempo máximo: una aplicación colgada no cuelga al Asistente.
  · Si la ventana de delante cambia a mitad de una acción, se para.

Puertas que las pruebas cambian por dobles: `ESCRITORIO` (la accesibilidad, los procesos, los programas instalados,
el teclado y el ratón, la captura, el reloj). La de verdad revienta bajo el cerrojo de pruebas.

Para quien conecta esto con el Asistente (oleada 2):
    args, motivo = pc_ventanas.validar(op, args_del_modelo, ctx)   # normaliza y pone los nombres para la tarjeta
    n = pc_ventanas.nivel(op, args, ctx)                            # 0, 1 o 2 (lo decide el programa)
    frase = pc_ventanas.describir(op, args, ctx.idioma)
    r = pc_ventanas.hacer(op, args, ctx)
    r["estado"] == "necesita_permiso":
        r["permiso"]["tipo"] == "app"    -> pc_base.dar_app(r["permiso"]["clave"], r["permiso"]["para"], como, ctx)
        r["permiso"]["tipo"] == "riesgo" -> pc_ventanas.dar_riesgo(r["permiso"]["clave"], ctx)   (vale UNA vez)
      y se vuelve a llamar a `hacer` con los mismos args.
    Al acabar la tarea o al pulsar Parar: pc_ventanas.soltar().
"""
import hashlib
import os
import queue
import re
import threading
import time

import pc_base as B

# ================================================================ 1. TOPES

MAX_NODOS = 800               # nodos visitados por lectura: un árbol enorme no cuelga
MAX_PROFUNDIDAD = 30
MAX_ELEMENTOS = 60            # elementos enseñados por lectura…
MAX_ELEMENTOS_LOCAL = 30      # …y con la IA integrada
MAX_NOMBRE = 60               # letras del nombre de un elemento en la lista
MAX_VALOR = 60                # letras del valor de un campo en la lista
MAX_TEXTO_LARGO = 1500        # letras de un texto largo leído con `zona`
LARGO = 300                   # a partir de aquí, un texto es «largo» (se enseña el principio)
TIEMPO_LECTURA = 3.0          # segundos para recorrer una ventana
TIEMPO_TRABAJO = 4.0          # segundos de un trabajo corto de accesibilidad
MAX_VENTANAS_LISTA = 25
MAX_APPS = 200
MAX_TEXTO_ESCRIBIR = 300
MAX_PASOS = 12
ESPERA_MAX = 30
ESPERA_ABRIR = 10
ESPERA_CERRAR = 5
PAUSA_SONDEO = 0.5

# ================================================================ 2. TEXTOS (castellano, catalán, inglés)

TEXTOS = {
    "sin_a11y": ("En este ordenador falta la pieza de accesibilidad (gir1.2-atspi-2.0): sin ella no puedo ver las ventanas.",
                 "En aquest ordinador falta la peça d'accessibilitat (gir1.2-atspi-2.0): sense ella no puc veure les finestres.",
                 "This computer lacks the accessibility part (gir1.2-atspi-2.0): without it I can't see windows."),
    "sin_escritorio": ("No hay escritorio gráfico: no puedo ver ventanas.", "No hi ha escriptori gràfic: no puc veure finestres.",
                       "There is no graphical desktop: I can't see windows."),
    "a11y_no_responde": ("La accesibilidad del escritorio no contesta: ahora no puedo ver las ventanas.",
                         "L'accessibilitat de l'escriptori no respon: ara no puc veure les finestres.",
                         "The desktop accessibility doesn't answer: I can't see windows right now."),
    "no_contesta": ("«{app}» no contesta; no la toco.", "«{app}» no respon; no la toco.", "«{app}» doesn't answer; I won't touch it."),
    "hay_ventanas": ("Tienes {n} ventanas abiertas: {apps}.", "Tens {n} finestres obertes: {apps}.", "You have {n} open windows: {apps}."),
    "ninguna": ("No veo ninguna ventana abierta aparte de esta app.", "No veig cap finestra oberta a part d'aquesta app.",
                "I see no open windows apart from this app."),
    "hay_sistema": (" Hay un cuadro del sistema abierto (contraseña o permiso): eso es cosa tuya.",
                    " Hi ha un quadre del sistema obert (contrasenya o permís): això és cosa teva.",
                    " There is a system box open (password or permission): that's up to you."),
    "ventana_desconocida": ("No sé qué ventana es «{ref}»: mira primero la lista de ventanas.",
                            "No sé quina finestra és «{ref}»: mira primer la llista de finestres.",
                            "I don't know which window «{ref}» is: look at the window list first."),
    "ventana_cerrada": ("La ventana «{app}» ya no está abierta.", "La finestra «{app}» ja no és oberta.",
                        "The «{app}» window is no longer open."),
    "cambiada": ("La ventana «{app}» ha cambiado desde que la leí: no he hecho nada y la he vuelto a leer.",
                 "La finestra «{app}» ha canviat des que la vaig llegir: no he fet res i l'he tornat a llegir.",
                 "The «{app}» window changed since I read it: I did nothing and read it again."),
    "elemento_ido": ("«{nombre}» ya no está en la ventana «{app}»: no he hecho nada.",
                     "«{nombre}» ja no és a la finestra «{app}»: no he fet res.",
                     "«{nombre}» is no longer in the «{app}» window: I did nothing."),
    "contrasena": ("La ventana «{app}» pide una contraseña: escríbela tú. Mientras tenga ese campo, no la leo ni la toco.",
                   "La finestra «{app}» demana una contrasenya: escriu-la tu. Mentre tingui aquest camp, no la llegeixo ni la toco.",
                   "The «{app}» window asks for a password: type it yourself. While it has that field, I won't read or touch it."),
    "leida": ("He leído «{app}»: {n} elementos.", "He llegit «{app}»: {n} elements.", "I read «{app}»: {n} items."),
    "leida_vacia": ("He leído «{app}», pero no enseña nada que pueda leer (pasa con navegadores y algunos programas).",
                    "He llegit «{app}», però no ensenya res que pugui llegir (passa amb navegadors i alguns programes).",
                    "I read «{app}», but it shows nothing I can read (it happens with browsers and some programs)."),
    "leida_lector": ("He leído «{app}» con el lector de la pantalla: {n} textos (puede tener errores).",
                     "He llegit «{app}» amb el lector de la pantalla: {n} textos (pot tenir errors).",
                     "I read «{app}» with the screen reader: {n} texts (it may have mistakes)."),
    "leida_texto": ("He leído el texto de «{nombre}» ({n} letras).", "He llegit el text de «{nombre}» ({n} lletres).",
                    "I read the text of «{nombre}» ({n} letters)."),
    "parada_lectura": ("He parado de leer «{app}» a medias.", "He parat de llegir «{app}» a mitges.", "I stopped reading «{app}» halfway."),
    "pulsado": ("He pulsado «{nombre}» en «{app}».", "He premut «{nombre}» a «{app}».", "I pressed «{nombre}» in «{app}»."),
    "sin_cambio": (" No veo ningún cambio en la ventana.", " No veig cap canvi a la finestra.", " I see no change in the window."),
    "con_cambio": (" Se ve el cambio.", " Es veu el canvi.", " The change is visible."),
    "no_pulsable": ("«{nombre}» no se puede pulsar desde aquí (no tiene una acción segura).",
                    "«{nombre}» no es pot prémer des d'aquí (no té una acció segura).",
                    "«{nombre}» can't be pressed from here (it has no safe action)."),
    "desactivado": ("«{nombre}» está desactivado ahora mismo.", "«{nombre}» està desactivat ara mateix.",
                    "«{nombre}» is disabled right now."),
    "accion_fallo": ("El programa no ha aceptado la acción sobre «{nombre}».", "El programa no ha acceptat l'acció sobre «{nombre}».",
                     "The program didn't accept the action on «{nombre}»."),
    "no_campo": ("«{nombre}» no es un campo donde se pueda escribir.", "«{nombre}» no és un camp on es pugui escriure.",
                 "«{nombre}» is not a field you can type in."),
    "escrito": ("He escrito {n} letras en «{nombre}».", "He escrit {n} lletres a «{nombre}».", "I typed {n} letters in «{nombre}»."),
    "escrito_mal": ("He intentado escribir en «{nombre}», pero el campo no enseña lo que pedí.",
                    "He intentat escriure a «{nombre}», però el camp no ensenya el que vaig demanar.",
                    "I tried to type in «{nombre}», but the field doesn't show what I asked."),
    "dato_privado": ("Eso parece una contraseña, un dato de pago o un documento de identidad: escríbelo tú.",
                     "Això sembla una contrasenya, una dada de pagament o un document d'identitat: escriu-ho tu.",
                     "That looks like a password, payment data or an ID document: type it yourself."),
    "campo_privado": ("El campo «{nombre}» es para datos de pago o de identidad: rellénalo tú.",
                      "El camp «{nombre}» és per a dades de pagament o d'identitat: omple'l tu.",
                      "The «{nombre}» field is for payment or ID data: fill it in yourself."),
    "terminal_no": ("En un terminal no escribo ni pulso teclas: las órdenes van por otro camino, con su tarjeta.",
                    "En un terminal no hi escric ni premo tecles: les ordres van per un altre camí, amb la seva targeta.",
                    "I don't type into terminals: commands go another way, with their own card."),
    "elegido": ("He elegido «{opcion}» en «{nombre}».", "He triat «{opcion}» a «{nombre}».", "I chose «{opcion}» in «{nombre}»."),
    "opcion_no": ("En «{nombre}» no encuentro la opción «{opcion}».", "A «{nombre}» no trobo l'opció «{opcion}».",
                  "I can't find the option «{opcion}» in «{nombre}»."),
    "opcion_varias": ("En «{nombre}» hay varias opciones que se parecen a «{opcion}»: dime el nombre entero.",
                      "A «{nombre}» hi ha diverses opcions que s'assemblen a «{opcion}»: digues-me el nom sencer.",
                      "In «{nombre}» several options look like «{opcion}»: tell me the full name."),
    "teclas_hechas": ("He pulsado {teclas} en «{app}».", "He premut {teclas} a «{app}».", "I pressed {teclas} in «{app}»."),
    "sin_teclado": ("En tu escritorio no puedo usar el teclado ni el ratón; solo leer y pulsar botones.",
                    "Al teu escriptori no puc fer servir el teclat ni el ratolí; només llegir i prémer botons.",
                    "On your desktop I can't use the keyboard or mouse; only read and press buttons."),
    "poner_delante": ("Pon delante la ventana «{app}» (haz clic en ella) y vuelve a pedírmelo: el teclado escribe en la ventana de delante.",
                      "Posa al davant la finestra «{app}» (fes-hi clic) i torna-m'ho a demanar: el teclat escriu a la finestra del davant.",
                      "Bring the «{app}» window to the front (click on it) and ask me again: the keyboard types into the front window."),
    "cambio_delante": ("Has cambiado de ventana mientras trabajaba: he parado para no escribir donde no toca.",
                       "Has canviat de finestra mentre treballava: he parat per no escriure on no toca.",
                       "You switched windows while I was working: I stopped so as not to type in the wrong place."),
    "prohibido": ("Eso no lo hago nunca: {consecuencia}", "Això no ho faig mai: {consecuencia}", "I never do that: {consecuencia}"),
    "abierto": ("He abierto {nombre} y ya veo su ventana.", "He obert {nombre} i ja en veig la finestra.",
                "I opened {nombre} and I can see its window."),
    "abierto_sin_ver": ("He pedido abrir {nombre}, pero todavía no veo su ventana.", "He demanat obrir {nombre}, però encara no en veig la finestra.",
                        "I asked to open {nombre}, but I can't see its window yet."),
    "ya_abierto": ("{nombre} ya estaba abierto.", "{nombre} ja era obert.", "{nombre} was already open."),
    "programa_no": ("No encuentro ningún programa llamado «{nombre}».{sug}", "No trobo cap programa que es digui «{nombre}».{sug}",
                    "I can't find any program called «{nombre}».{sug}"),
    "quiza": (" ¿Quizá: {lista}?", " Potser: {lista}?", " Maybe: {lista}?"),
    "sin_lanzador": ("No tengo con qué abrir programas en este ordenador (faltan gio y gtk-launch).",
                     "No tinc amb què obrir programes en aquest ordinador (falten gio i gtk-launch).",
                     "I have nothing to open programs with on this computer (gio and gtk-launch are missing)."),
    "no_arranca": ("El sistema no ha arrancado {nombre}.", "El sistema no ha engegat {nombre}.", "The system didn't start {nombre}."),
    "cerrar_ajena": ("Solo cierro ventanas que he abierto yo en esta tarea; «{app}» ciérrala tú si quieres.",
                     "Només tanco finestres que he obert jo en aquesta tasca; «{app}» tanca-la tu si vols.",
                     "I only close windows I opened in this task; close «{app}» yourself if you want."),
    "cerrada": ("He cerrado «{app}».", "He tancat «{app}».", "I closed «{app}»."),
    "no_cierra": ("He pedido cerrar «{app}», pero sigue abierta.", "He demanat tancar «{app}», però continua oberta.",
                  "I asked «{app}» to close, but it is still open."),
    "pregunta_guardar": ("«{app}» pregunta qué hacer con los cambios antes de cerrar: eso lo decides tú.",
                         "«{app}» pregunta què fer amb els canvis abans de tancar: això ho decideixes tu.",
                         "«{app}» asks what to do with the changes before closing: that's your decision."),
    "sin_cerrar": ("No encuentro cómo cerrar «{app}» de forma educada; ciérrala tú.",
                   "No trobo com tancar «{app}» de manera educada; tanca-la tu.",
                   "I can't find a polite way to close «{app}»; close it yourself."),
    "esperado": ("Ya ha pasado: {que}.", "Ja ha passat: {que}.", "It happened: {que}."),
    "no_paso": ("He esperado {s} s y no ha pasado.", "He esperat {s} s i no ha passat.", "I waited {s} s and it didn't happen."),
    "secuencia_hecha": ("He hecho los {n} pasos en «{app}».", "He fet els {n} passos a «{app}».", "I did the {n} steps in «{app}»."),
    "secuencia_parada": ("He hecho {k} de {n} pasos en «{app}»; en el paso {p} he parado: {motivo}",
                         "He fet {k} de {n} passos a «{app}»; al pas {p} he parat: {motivo}",
                         "I did {k} of {n} steps in «{app}»; I stopped at step {p}: {motivo}"),
    "sin_lector": ("«{app}» no deja leerse por accesibilidad y no tengo cómo mirarla de otra forma.",
                   "«{app}» no es deixa llegir per accessibilitat i no tinc com mirar-la d'una altra manera.",
                   "«{app}» can't be read through accessibility and I have no other way to look at it."),
    # tarjetas de riesgo
    "tarjeta_riesgo": ("{que} Ojo: {consecuencia}", "{que} Compte: {consecuencia}", "{que} Careful: {consecuencia}"),
    "r_pago": ("pagar o comprar lo haces tú, nunca el Asistente.", "pagar o comprar ho fas tu, mai l'Assistent.",
               "paying or buying is up to you, never the Assistant."),
    "r_sesion": ("cerrar la sesión o bloquear el ordenador lo haces tú.", "tancar la sessió o bloquejar l'ordinador ho fas tu.",
                 "logging out or locking the computer is up to you."),
    "r_sistema": ("puede apagar, reiniciar, formatear o devolver algo a como venía de fábrica.",
                  "pot apagar, reiniciar, formatar o tornar alguna cosa a com venia de fàbrica.",
                  "it may shut down, restart, format or reset something to factory settings."),
    "r_borra": ("se borra lo que tengas seleccionado (puede que vaya a la papelera, según el programa).",
                "s'esborra el que tinguis seleccionat (potser va a la paperera, segons el programa).",
                "whatever is selected gets deleted (it may go to the bin, depending on the program)."),
    "r_descarta": ("se pierde lo que no hayas guardado.", "es perd el que no hagis desat.", "anything not saved is lost."),
    "r_sobrescribe": ("se cambia lo que ya había por lo nuevo.", "es canvia el que ja hi havia pel que és nou.",
                      "what was there is replaced by the new one."),
    "r_instala": ("se instala o se quita un programa.", "s'instal·la o es treu un programa.", "a program gets installed or removed."),
    "r_envia": ("se manda o se publica, y no se puede deshacer.", "s'envia o es publica, i no es pot desfer.",
                "it gets sent or published, and it can't be undone."),
    "r_acepta": ("aceptas unas condiciones en tu nombre.", "acceptes unes condicions en nom teu.", "you accept some terms in your name."),
    "r_ajustes": ("cambia un ajuste de tu ordenador.", "canvia un ajust del teu ordinador.", "it changes a setting of your computer."),
    "r_permiso": ("da un permiso o un acceso (a una cuenta, a la cámara, a tus archivos…).",
                  "dona un permís o un accés (a un compte, a la càmera, als teus fitxers…).",
                  "it grants a permission or access (to an account, the camera, your files…)."),
    "r_cierra": ("cierra un programa: lo que no esté guardado se puede perder.",
                 "tanca un programa: el que no estigui desat es pot perdre.",
                 "it closes a program: anything not saved may be lost."),
    "r_seguridad": ("quita una protección o un acceso (cortafuegos, contraseña, cuenta…).",
                    "treu una protecció o un accés (tallafoc, contrasenya, compte…).",
                    "it removes a protection or an access (firewall, password, account…)."),
    "r_desmonta": ("desconecta un disco o un USB: si se está copiando algo, se puede perder.",
                   "desconnecta un disc o un USB: si s'hi està copiant alguna cosa, es pot perdre.",
                   "it disconnects a disk or USB drive: anything being copied may be lost."),
    "r_pierde": ("el aviso dice que se pierde algo y no se puede deshacer.",
                 "l'avís diu que es perd alguna cosa i no es pot desfer.",
                 "the message says something is lost and cannot be undone."),
    "r_dialogo": ("contesta a un aviso del programa: lo que pase lo dice el aviso, léelo antes.",
                  "respon a un avís del programa: el que passi ho diu l'avís, llegeix-lo abans.",
                  "it answers a message from the program: what happens is in the message, read it first."),
    # lo que dice la tarjeta (lo escribe el programa)
    "d_abiertas": ("Ver qué ventanas tienes abiertas.", "Veure quines finestres tens obertes.", "See which windows you have open."),
    "d_leer": ("Leer la ventana «{app}».", "Llegir la finestra «{app}».", "Read the «{app}» window."),
    "d_esperar": ("Esperar a que pase algo en tus ventanas (como mucho {s} s).", "Esperar que passi alguna cosa a les teves finestres (com a molt {s} s).",
                  "Wait for something to happen in your windows (at most {s} s)."),
    "d_abrir": ("Abrir el programa «{programa}».", "Obrir el programa «{programa}».", "Open the program «{programa}»."),
    "d_pulsar": ("Pulsar «{elemento}» en «{app}».", "Prémer «{elemento}» a «{app}».", "Press «{elemento}» in «{app}»."),
    "d_escribir": ("Escribir «{texto}» en «{elemento}» de «{app}».", "Escriure «{texto}» a «{elemento}» de «{app}».",
                   "Type «{texto}» in «{elemento}» of «{app}»."),
    "d_elegir": ("Elegir «{opcion}» en «{elemento}» de «{app}».", "Triar «{opcion}» a «{elemento}» de «{app}».",
                 "Choose «{opcion}» in «{elemento}» of «{app}»."),
    "d_tecla": ("Pulsar las teclas {teclas} en «{app}».", "Prémer les tecles {teclas} a «{app}».", "Press the keys {teclas} in «{app}»."),
    "d_cerrar": ("Cerrar la ventana «{app}» (la abrió el Asistente).", "Tancar la finestra «{app}» (la va obrir l'Assistent).",
                 "Close the «{app}» window (the Assistant opened it)."),
    "d_secuencia": ("En «{app}»: {pasos}.", "A «{app}»: {pasos}.", "In «{app}»: {pasos}."),
    # capacidades
    "c_gnome_wayland": ("Puedo leer y pulsar botones de casi todos tus programas. El teclado, solo con la ventana delante; el ratón, solo en programas como VirtualBox o Packet Tracer.",
                        "Puc llegir i prémer botons de gairebé tots els teus programes. El teclat, només amb la finestra al davant; el ratolí, només en programes com VirtualBox o Packet Tracer.",
                        "I can read and press buttons in almost all your programs. The keyboard only with the window in front; the mouse only in programs like VirtualBox or Packet Tracer."),
    "c_gnome_x11": ("Puedo leer y pulsar botones de tus programas; el teclado y el ratón, con la ventana delante.",
                    "Puc llegir i prémer botons dels teus programes; el teclat i el ratolí, amb la finestra al davant.",
                    "I can read and press buttons in your programs; keyboard and mouse with the window in front."),
    "c_solo_a11y": ("Puedo leer y pulsar botones de tus programas; en tu escritorio no puedo usar el teclado ni el ratón.",
                    "Puc llegir i prémer botons dels teus programes; al teu escriptori no puc fer servir el teclat ni el ratolí.",
                    "I can read and press buttons in your programs; on your desktop I can't use the keyboard or mouse."),
}


def _t(clave, idioma="es", **datos):
    return B.t(clave, idioma, tabla=TEXTOS, **datos) if clave in TEXTOS else B.t(clave, idioma, **datos)


# ================================================================ 3. PAPELES, ACCIONES Y PALABRAS

# La ÚNICA lista de acciones de accesibilidad que se pulsan (por nombre, sin mayúsculas, espacios, «-» ni «_»).
# GTK 4 mete en las acciones las del programa (window.close, clipboard.paste, selection.delete, link.open…): esas no.
ACCIONES_OK = ("press", "click", "activate", "dodefault", "toggle", "jump", "expandorcollapse", "showmenu")
ACCION_CERRAR = "window.close"          # solo en `cerrar` de una ventana propia

_VENTANAS = frozenset(("frame", "window", "dialog", "alert", "file chooser", "color chooser", "font chooser"))
_DIALOGOS = frozenset(("dialog", "alert", "file chooser", "color chooser", "font chooser"))
_MENUS = frozenset(("menu item", "check menu item", "radio menu item", "menu", "tearoff menu item"))
_ACCIONABLES = frozenset(("push button", "toggle button", "check box", "radio button", "menu item", "check menu item",
                          "radio menu item", "menu", "combo box", "link", "page tab", "list item", "tree item",
                          "spin button", "slider", "button", "switch", "toggle", "tab", "table cell", "icon",
                          "push button menu", "tearoff menu item"))
_SIN_BAJAR = frozenset(("push button", "toggle button", "check box", "radio button", "menu item", "check menu item",
                        "radio menu item", "link", "combo box", "spin button", "slider", "entry", "password text",
                        "terminal", "switch", "toggle"))
_TEXTOS_ROL = frozenset(("label", "static", "text", "heading", "paragraph", "caption", "status bar", "notification",
                         "tool tip", "document text", "terminal", "description term", "description value", "info bar",
                         "static text", "alert", "title bar"))
_NUNCA_LISTAR = frozenset(("separator", "filler", "redundant object", "scroll bar", "invalid", "glass pane",
                           "layered pane", "viewport", "split pane", "root pane", "image", "canvas", "panel",
                           "scroll pane", "section", "grouping", "form", "unknown", "application", "window",
                           "frame", "internal frame", "desktop frame", "menu bar", "tool bar", "page tab list",
                           "list", "tree", "table", "tree table", "embedded", "header", "footer", "landmark"))

PAPEL_LLANO = {
    "push button": "botón", "button": "botón", "toggle button": "botón de activar", "check box": "casilla",
    "radio button": "opción", "menu item": "opción de menú", "check menu item": "opción de menú con casilla",
    "radio menu item": "opción de menú", "menu": "menú", "combo box": "desplegable", "link": "enlace",
    "page tab": "pestaña", "tab": "pestaña", "list item": "elemento de lista", "tree item": "elemento de lista",
    "table cell": "celda", "spin button": "número", "slider": "deslizador", "switch": "interruptor",
    "toggle": "interruptor", "entry": "campo de texto", "text": "texto", "label": "texto", "static": "texto",
    "heading": "título", "paragraph": "texto", "caption": "texto", "status bar": "barra de estado",
    "notification": "aviso", "alert": "aviso", "tool tip": "ayuda", "document text": "documento",
    "terminal": "terminal", "icon": "icono", "info bar": "aviso", "title bar": "título",
}


_plegar = B._plegar         # (sin acentos, en minúsculas, con espacios simples: el mismo de la base)


def _accion_norm(nombre):
    return re.sub(r"[\s_-]+", "", str(nombre or "").lower())


def _R(*palabras):
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(palabras) + r")(?![a-z0-9])")


# (motivo, prohibido, palabras): lo más grave primero. Se buscan en el nombre del botón (plegado) y, si el botón es
# genérico («Aceptar», «Sí», «OK»…), en el texto del diálogo.
RIESGOS = (
    ("pago", True, _R(r"pag(?:ar|a|ue|o|os|ament)", r"compr(?:ar|a|e|ara)", "pay", "pay now", "buy", "purchase",
                      "checkout", "check out", r"(?:realizar|tramitar|confirmar|finalizar) (?:el )?pedido",
                      "place order", "order now", r"don(?:ar|a)", "donate")),
    ("sesion", True, _R(r"cerrar (?:la )?sesion", "log ?out", "log ?off", "sign ?out", r"tancar (?:la )?sessio",
                        r"bloque(?:ar|ja|jar) (?:la )?pantalla", "lock screen", r"surt(?:ir)? de la sessio")),
    ("sistema", False, _R(r"formate\w*", r"formata(?:r|ra|ran|ra)?", "format (?:disk|drive|volume|partition)",
                          r"particion\w*", r"partitions?", r"restablec\w*", "reset", "factory", "wipe",
                          r"reinici\w*", "restart", "reboot", r"apag\w*", "shut ?down", "power ?off",
                          r"suspend\w*", r"hibern\w*", r"restaur(?:ar|a) (?:el|de) (?:sistema|fabrica)")),
    ("borra", False, _R(r"borr(?!ador)\w*", r"elimin\w*", r"suprim\w*", r"delet\w*", r"remov\w*", r"eras\w*",
                        r"esborr\w*", r"vaci(?:ar|a|e|ara|aran)", r"buid(?:ar|a|ara)", r"destru\w*", "destroy",
                        "trash", "papelera", "paperera")),
    ("descarta", False, _R(r"descart\w*", "no guardar", "sin guardar", "discard", "don'?t save", "without saving",
                           "no desar", "sense desar", r"perd(?:er|eran|era) (?:los|el|tus|els) canvi\w*",
                           "perder los cambios", "lose changes", r"revert\w*")),
    ("sobrescribe", False, _R(r"sobre?scri\w*", r"reemplaz\w*", "replace", r"overwrit\w*", r"substitu\w*",
                              r"sustitu\w*")),
    ("instala", False, _R(r"instal\w*", r"desinstal\w*", r"install\w*", r"uninstall\w*", "upgrade")),
    ("envia", False, _R(r"envi(?:a|e|o|ar)\w*", "send", r"public(?:ar|a|ara)", "publish", "post", "submit",
                        r"compart(?:ir|e|eix|ira)", "share")),
    ("acepta", False, _R("acepto", "accepto", "i agree", "agree", r"consent\w*")),
    ("permiso", False, _R(r"permit\w*", "allow", r"grant\w*", r"autori[tz]\w*", r"authori[sz]\w*",
                          r"inici(?:ar|a) (?:la )?sesion", r"inici(?:ar|a) (?:la )?sessio", "sign ?in", "log ?in",
                          r"acced\w*", r"desbloque\w*", "unlock", r"autentic\w*", r"authenticat\w*",
                          r"(?:anadir|afegir|agregar) (?:una )?(?:cuenta|compte)", "add account",
                          r"conect(?:ar|a)", "connect", r"conecta\w* (?:la )?(?:camara|microfono)",
                          r"vincul(?:ar|a)", "link account", r"empareja\w*", "pair")),
    ("cierra", False, _R(r"quit(?:ar|a)?", "force quit", r"forz(?:ar|a) (?:la )?(?:salida|cierre)",
                         r"termin(?:ar|a) (?:el )?(?:proceso|programa|tarea)", "end (?:process|task)", "kill",
                         r"mat(?:ar|a) (?:el )?(?:proceso|programa)", r"terminat\w*", r"sal(?:ir|ga) del programa",
                         r"for(?:car|ca) la sortida", "salir", "exit")),
    ("seguridad", False, _R(r"desactiv\w*", "disable", r"deshabilit\w*", "turn off", r"revoc\w*", r"revok\w*",
                            r"desvincul\w*", "unlink", r"cambi(?:ar|a) (?:la )?contrasena",
                            r"canvi(?:ar|a) (?:la )?contrasenya", "change password",
                            r"cancel(?:ar|a|·lar) (?:la )?(?:suscripcion|subscripcio)", "unsubscribe",
                            "cancel subscription")),
    ("desmonta", False, _R(r"desmont\w*", "unmount", r"expuls\w*", "eject", r"extra(?:er|eu) con seguridad",
                           "safely remove")),
    ("pierde", False, _R(r"perd(?:er|era|eran|eras|ido|ida|uts?|re|ran)\w*", "se pierde", "lose", "lost",
                         "para siempre", "per sempre", r"permanent\w*", "forever", "no se puede deshacer",
                         "no es pot desfer", "cannot be undone", "can't be undone", r"irreversibl\w*")),
)
# En un diálogo («¿Seguro que…?», «Permitir a esta app…»), cualquier botón que no sea de esta lista de seguros lleva
# tarjeta roja aunque se llame «Aceptar»: lo que pasa al pulsarlo lo dice el diálogo, no el botón.
SEGUROS_DIALOGO = frozenset(("cancelar", "cancel", "cancel·lar", "cancel-lar", "atras", "back", "enrere", "ayuda",
                             "help", "ajuda", "detalles", "details", "detalls", "mostrar detalles", "show details",
                             "mas informacion", "more info", "mes informacio", "copiar", "copy", "cerrar", "close",
                             "tancar", "ahora no", "not now", "ara no", "mas tarde", "later", "mes tard"))
_ACEPTA_CTX = _R("licencia", "condiciones", "terminos", "license", "licence", "terms", "llicencia", "condicions", "eula")
GENERICOS = frozenset(("aceptar", "acepto", "si", "ok", "vale", "continuar", "seguir", "siguiente", "yes", "accept",
                       "continue", "confirm", "confirmar", "d'acord", "dacord", "d acord", "endavant", "continua",
                       "aplicar", "apply", "de acuerdo", "hecho", "listo", "done", "next", "seguent", "confirma",
                       "proceed", "sí", "yes, continue"))
_AJUSTES = ("gnome-control-center", "systemsettings", "control-center", "kcmshell", "xfce4-settings", "cinnamon-settings")

# Campos y textos que no escribe nunca el Asistente.
_NOMBRE_CONTRASENA = _R(r"contrasen(?:a|ya)s?", "password", "passwd", "passphrase", "pin", "pin code", "clave de acceso",
                        "clave secreta", "secret", "otp", "2fa", r"codigo de (?:verificacion|seguridad|acceso)",
                        "verification code", "security code", r"codi de (?:verificacio|seguretat)", "clau de pas")
_NOMBRE_PRIVADO = _R("tarjeta", "card", "card number", "cvv", "cvc", "caducidad", "expiry", "expiration", "iban",
                     "cuenta bancaria", "bank account", "compte bancari", "dni", "nie", "nif", "pasaporte", "passport",
                     "passaport", "seguridad social", "social security", "seguretat social", "swift", "bic")
_TEXTO_IBAN = re.compile(r"(?<![A-Z0-9])[A-Z]{2}\d{2}(?: ?[A-Z0-9]){11,30}(?![A-Z0-9])")
_TEXTO_DNI = re.compile(r"(?<![A-Z0-9])(?:\d{8}|[XYZ]\d{7})-?[A-Z](?![A-Z0-9])", re.I)
_TEXTO_TARJETA = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_MARCA_PROPIA = re.compile(r"scripts[ -]?asix", re.I)


def riesgo(nombre, contexto="", ajustes=False, en_dialogo=False):
    """(motivo, prohibido) si pulsar algo que se llama `nombre` puede perder algo o sacarlo del ordenador; (None, False)
    si no. `contexto`: el texto del diálogo (se mira si el botón es genérico: «Aceptar», «Sí», «OK»…). `ajustes`: la
    ventana es de los ajustes del sistema (entonces todo cambio lleva tarjeta). `en_dialogo`: el botón está dentro del
    diálogo (entonces lleva tarjeta salvo los botones seguros: «Cancelar», «Cerrar», «Ayuda»…)."""
    n = _plegar(nombre)
    for motivo, prohibido, rx in RIESGOS:
        if rx.search(n):
            return motivo, prohibido
    c = _plegar(contexto)
    if n in GENERICOS or n.rstrip(".!") in GENERICOS:
        for motivo, prohibido, rx in RIESGOS:
            if rx.search(c):
                return motivo, prohibido
        if _ACEPTA_CTX.search(c):
            return "acepta", False
    if en_dialogo and c and n.rstrip(".!") not in SEGUROS_DIALOGO:
        return "dialogo", False           # (en un diálogo, nivel 2 salvo los botones seguros)
    if ajustes:
        return "ajustes", False
    return None, False


def _luhn(digitos):
    total, doble = 0, False
    for c in reversed(digitos):
        d = int(c)
        if doble:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
        doble = not doble
    return total % 10 == 0


def texto_privado(texto):
    """¿El texto parece una contraseña, un número de tarjeta, un IBAN o un DNI/NIE? (entonces lo escribe el alumno)."""
    import peligro
    s = str(texto or "")
    if peligro.contrasena_en_texto(s):
        return True
    if _TEXTO_IBAN.search(s.upper()) or _TEXTO_DNI.search(s):
        return True
    for m in _TEXTO_TARJETA.finditer(s):
        d = re.sub(r"\D", "", m.group(0))
        if 13 <= len(d) <= 19 and _luhn(d):
            return True
    return False


def campo_contrasena(papel, nombre, editable):
    """¿Ese elemento es (o parece) un campo de contraseña?"""
    return papel == "password text" or (editable and bool(_NOMBRE_CONTRASENA.search(_plegar(nombre))))


# ================================================================ 4. EL HILO ÚNICO DE LA ACCESIBILIDAD

class NoContesta(Exception):
    """Un trabajo de accesibilidad se ha pasado de tiempo (una aplicación colgada)."""


class SinAccesibilidad(Exception):
    """No hay accesibilidad que usar (falta la pieza o el bus no contesta). `clave` es la de TEXTOS."""

    def __init__(self, clave="sin_a11y"):
        super().__init__(clave)
        self.clave = clave


class _Trabajo:
    __slots__ = ("f", "hecho", "valor", "error", "cancelado")

    def __init__(self, f):
        self.f, self.hecho, self.valor, self.error, self.cancelado = f, threading.Event(), None, None, False


_LOCAL = threading.local()


class _Hilo:
    """Todo lo de la accesibilidad va por UN solo hilo (libatspi no es de fiar entre hilos), de uno en uno y con tiempo
    máximo: si un trabajo no acaba a tiempo, quien lo pidió sigue («no contesta») y el trabajo queda CANCELADO: antes de
    cualquier acción mira `_cancelado()` y no hace nada."""

    def __init__(self):
        self._cola = queue.Queue()
        self._hilo = None
        self._cerrojo = threading.Lock()

    def _bucle(self):
        while True:
            tr = self._cola.get()
            _LOCAL.trabajo = tr
            try:
                if not tr.cancelado:
                    tr.valor = tr.f()
            except BaseException as e:  # noqa: BLE001  (se devuelve a quien lo pidió)
                tr.error = e
            finally:
                _LOCAL.trabajo = None
                tr.hecho.set()

    def hacer(self, f, segundos):
        if getattr(_LOCAL, "trabajo", None) is not None:      # (ya estamos en el hilo: se hace aquí mismo)
            return f()
        with self._cerrojo:
            if self._hilo is None or not self._hilo.is_alive():
                self._hilo = threading.Thread(target=self._bucle, name="pc-ventanas", daemon=True)
                self._hilo.start()
        tr = _Trabajo(f)
        self._cola.put(tr)
        if not tr.hecho.wait(max(0.1, float(segundos))):
            tr.cancelado = True
            raise NoContesta()
        if tr.error is not None:
            raise tr.error
        return tr.valor


_HILO = _Hilo()


def _cancelado():
    tr = getattr(_LOCAL, "trabajo", None)
    return tr is not None and tr.cancelado


# ================================================================ 5. LA PUERTA AL ESCRITORIO DE VERDAD

class _NodoReal:
    """Un elemento de AT-SPI con la cara mínima que usa este módulo (la misma que el doble de las pruebas). Cada
    llamada que falla devuelve lo de por defecto: una aplicación que se cierra a medias no rompe la lectura."""

    __slots__ = ("a", "A")

    def __init__(self, acc, Atspi):
        self.a, self.A = acc, Atspi

    def _q(self, f, defecto):
        try:
            v = f()
            return defecto if v is None else v
        except Exception:  # noqa: BLE001
            return defecto

    def papel(self):
        return self._q(lambda: (self.a.get_role_name() or "").lower(), "")

    def nombre(self):
        return self._q(lambda: self.a.get_name() or "", "")

    def estados(self):
        return self._q(lambda: frozenset(s.value_nick for s in self.a.get_state_set().get_states()), frozenset())

    def interfaces(self):
        return self._q(lambda: frozenset(self.a.get_interfaces() or ()), frozenset())

    def n_hijos(self):
        return self._q(lambda: int(self.a.get_child_count()), 0)

    def hijo(self, i):
        c = self._q(lambda: self.a.get_child_at_index(i), None)
        return _NodoReal(c, self.A) if c is not None else None

    def acciones(self):
        def f():
            n = min(int(self.A.Action.get_n_actions(self.a)), 20)
            return [self.A.Action.get_action_name(self.a, i) or "" for i in range(n)]
        return self._q(f, [])

    def accion(self, i):
        return bool(self._q(lambda: self.A.Action.do_action(self.a, i), False))

    def n_letras(self):
        return self._q(lambda: int(self.A.Text.get_character_count(self.a)), 0)

    def texto(self, desde, hasta):
        return self._q(lambda: self.A.Text.get_text(self.a, int(desde), int(hasta)) or "", "")

    def valor(self):
        def f():
            v = self.A.Value
            return (v.get_current_value(self.a), v.get_minimum_value(self.a), v.get_maximum_value(self.a))
        return self._q(f, None)

    def poner_texto(self, s):
        return bool(self._q(lambda: self.A.EditableText.set_text_contents(self.a, s), False))

    def insertar(self, pos, s):
        return bool(self._q(lambda: self.A.EditableText.insert_text(self.a, int(pos), s, len(s.encode("utf-8"))), False))

    def elegir_hijo(self, i):
        return bool(self._q(lambda: self.A.Selection.select_child(self.a, int(i)), False))

    def enfocar(self):
        return bool(self._q(lambda: self.A.Component.grab_focus(self.a), False))

    def caja(self):
        def f():
            r = self.A.Component.get_extents(self.a, self.A.CoordType.SCREEN)
            return (r.x, r.y, r.width, r.height) if r.width > 0 and r.height > 0 else None
        return self._q(f, None)

    def pid(self):
        return self._q(lambda: int(self.a.get_process_id()), 0)

    def toolkit(self):
        return self._q(lambda: (self.a.get_toolkit_name() or "").lower(), "")

    def clave(self):
        """Lo que identifica a esta ventana mientras exista (el camino de D-Bus del objeto), o el propio objeto."""
        ruta = self._q(lambda: getattr(self.a, "path", None), None)
        if not isinstance(ruta, str) or not ruta:
            ruta = self._q(lambda: getattr(self.a.parent, "path", None), None)
        return ruta if isinstance(ruta, str) and ruta else ("obj", id(self.a))


class _A11yReal:
    """La accesibilidad de verdad. Se crea DENTRO del hilo único. Antes de cargar libatspi se mira que el bus de
    accesibilidad de ESTA sesión exista y se le da su dirección. Medido en un GNOME Wayland: aun así puede salir UNA
    vez el aviso «dbind-WARNING … Unable to open bus connection» al recorrer las aplicaciones; viene del enchufe
    propio de alguna aplicación (libatspi prueba a hablarle directo, falla y sigue por el bus): no rompe nada.
    (No probado en otros escritorios.)"""

    def __init__(self):
        B.cerrojo("la accesibilidad")
        try:
            import gi
            gi.require_version("Atspi", "2.0")
            from gi.repository import Gio
        except (ImportError, ValueError) as e:
            raise SinAccesibilidad("sin_a11y") from e
        # (la dirección se pone ANTES de cargar Atspi, para que no busque el bus por su cuenta)
        actual = os.environ.get("AT_SPI_BUS_ADDRESS", "")
        m = re.search(r"unix:path=([^,]+)", actual)
        if not actual or (m and not os.path.exists(m.group(1))):
            direccion = ""
            try:
                bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
                r = bus.call_sync("org.a11y.Bus", "/org/a11y/bus", "org.a11y.Bus", "GetAddress", None, None,
                                  Gio.DBusCallFlags.NONE, 2000, None)
                direccion = r.unpack()[0]
            except Exception as e:  # noqa: BLE001
                raise SinAccesibilidad("a11y_no_responde") from e
            m = re.search(r"unix:path=([^,]+)", direccion or "")
            if not direccion or (m and not os.path.exists(m.group(1))):
                raise SinAccesibilidad("a11y_no_responde")
            os.environ["AT_SPI_BUS_ADDRESS"] = direccion
        try:
            from gi.repository import Atspi
        except (ImportError, ValueError) as e:
            raise SinAccesibilidad("sin_a11y") from e
        self.A = Atspi
        try:
            Atspi.set_timeout(1500, 5000)
            self._escritorio = Atspi.get_desktop(0)
        except Exception as e:  # noqa: BLE001
            raise SinAccesibilidad("a11y_no_responde") from e
        if self._escritorio is None:
            raise SinAccesibilidad("a11y_no_responde")

    def apps(self):
        d = self._escritorio
        try:
            n = min(int(d.get_child_count()), MAX_APPS)
        except Exception:  # noqa: BLE001
            return []
        out = []
        for i in range(n):
            try:
                c = d.get_child_at_index(i)
            except Exception:  # noqa: BLE001
                c = None
            if c is not None:
                out.append(_NodoReal(c, self.A))
        return out


class _ManosGnome:
    """Teclado y ratón por la vía de GNOME que ya usa `host.py` (Mutter RemoteDesktop). Mientras está abierta, GNOME
    enseña su indicador y `ai.NO_IMAGES` está encendido. (No probado con este módulo: ver el guion de prueba real.)"""

    raton = True

    def _s(self):
        B.cerrojo("el teclado y el ratón")
        import host
        ESCRITORIO.apuntar_sesion(host)
        return host.session()

    def combinacion(self, mods, tecla):
        s = self._s()
        for m in mods:
            s.call("NotifyKeyboardKeysym", "(ub)", m, True)
            time.sleep(0.03)
        s.call("NotifyKeyboardKeysym", "(ub)", tecla, True)
        time.sleep(0.04)
        s.call("NotifyKeyboardKeysym", "(ub)", tecla, False)
        for m in reversed(mods):
            time.sleep(0.03)
            s.call("NotifyKeyboardKeysym", "(ub)", m, False)

    def letra(self, ch):
        import host
        s = self._s()
        sym = host.keysym(ch)
        s.call("NotifyKeyboardKeysym", "(ub)", sym, True)
        time.sleep(0.012)
        s.call("NotifyKeyboardKeysym", "(ub)", sym, False)
        time.sleep(0.012)

    def clic(self, x, y):
        s = self._s()
        mon = s.monitor
        if abs(float(mon.get("scale") or 1) - 1) > 0.01:
            raise B.NoSePuede("pantalla_escalada", tabla={"pantalla_escalada": (
                "Tu pantalla está ampliada y así no sé dónde cae el ratón: no hago clic.",
                "La teva pantalla està ampliada i així no sé on cau el ratolí: no faig clic.",
                "Your screen is scaled and I can't tell where the mouse lands: I won't click.")})
        s.call("NotifyPointerMotionAbsolute", "(sdd)", s.stream, float(x - mon["x"]), float(y - mon["y"]))
        time.sleep(0.25)
        s.call("NotifyPointerButton", "(ib)", 0x110, True)
        time.sleep(0.06)
        s.call("NotifyPointerButton", "(ib)", 0x110, False)


class _CapturaGnome:
    """El lector de respaldo: un recorte de la pantalla leído con el lector local (`ocr.py`). La imagen NUNCA sale de
    aquí: ni a la IA, ni a la conversación, ni a disco (se tira al acabar). (No probado con este módulo.)"""

    def leer(self, caja):
        B.cerrojo("la pantalla")
        import io
        import host
        import ocr
        ESCRITORIO.apuntar_sesion(host)
        s = host.session()                      # (enciende ai.NO_IMAGES mientras dure)
        mon = s.monitor
        if abs(float(mon.get("scale") or 1) - 1) > 0.01:
            return None
        img = s.frame()
        x, y, w, h = caja
        x0, y0 = max(0, x - mon["x"]), max(0, y - mon["y"])
        x1, y1 = min(img.size[0], x - mon["x"] + w), min(img.size[1], y - mon["y"] + h)
        if x1 - x0 < 20 or y1 - y0 < 20:
            return None
        buf = io.BytesIO()
        img.crop((x0, y0, x1, y1)).save(buf, "PNG", compress_level=1)
        del img
        png = buf.getvalue()
        buf.close()
        try:
            cajas = ocr.read(png)
        finally:
            del png
        return [{"text": c["text"], "x": c["x"] + x0 + mon["x"], "y": c["y"] + y0 + mon["y"], "w": c["w"], "h": c["h"]}
                for c in cajas]


class _EscritorioReal:
    """Todo lo que este módulo mira o toca del escritorio de verdad. Bajo las pruebas, cada puerta revienta."""

    def __init__(self):
        self._a11y = None
        self._mutter = None
        self._sesion_nuestra = False

    def reloj(self):
        return time.monotonic()

    def dormir(self, s):
        time.sleep(max(0.0, s))

    def a11y(self):
        B.cerrojo("la accesibilidad")
        if self._a11y is None:
            self._a11y = _A11yReal()
        return self._a11y

    def _proc(self, pid, que):
        B.cerrojo("los procesos")
        return f"/proc/{int(pid)}/{que}"

    def exe(self, pid):
        try:
            return os.readlink(self._proc(pid, "exe"))
        except (OSError, ValueError):
            return ""

    def linea(self, pid):
        try:
            with open(self._proc(pid, "cmdline"), "rb") as f:
                crudo = f.read(4096)
        except (OSError, ValueError):
            return []
        return [a.decode("utf-8", "replace")[:300] for a in crudo.split(b"\0")[:8] if a]

    def padre(self, pid):
        try:
            with open(self._proc(pid, "stat"), "rb") as f:
                s = f.read(1024).decode("ascii", "replace")
            return int(s[s.rindex(")") + 2:].split()[1])
        except (OSError, ValueError, IndexError):
            return 0

    def yo(self):
        return os.getpid()

    def buscar_programa(self, nombre, idioma):
        """({"id", "nombre", "ruta"} | None, [parecidos]): la entrada .desktop del programa (la búsqueda de `pc.py`)."""
        B.cerrojo("los programas instalados")
        import pc
        e, _, parecidos = pc._buscar_programa(nombre, idioma)
        if e is None:
            return None, list(parecidos or [])[:5]
        return {"id": e["id"], "nombre": pc._nombre_en(e, idioma), "ruta": e["ruta"]}, []

    def mutter(self):
        """¿Está la vía de GNOME para teclado, ratón y captura? (solo mira si el nombre tiene dueño en D-Bus)."""
        B.cerrojo("el escritorio")
        if self._mutter is None:
            try:
                from gi.repository import Gio
                bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
                r = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                  "NameHasOwner", __import__("gi.repository.GLib", fromlist=["GLib"]).Variant(
                                      "(s)", ("org.gnome.Mutter.RemoteDesktop",)), None, Gio.DBusCallFlags.NONE, 2000, None)
                self._mutter = bool(r.unpack()[0])
            except Exception:  # noqa: BLE001
                self._mutter = False
        return self._mutter

    def manos(self):
        return _ManosGnome() if self.mutter() else None

    def captura(self):
        return _CapturaGnome() if self.mutter() else None

    def apuntar_sesion(self, host):
        if getattr(host, "_session", None) is None:
            self._sesion_nuestra = True

    def soltar(self):
        if self._sesion_nuestra:
            self._sesion_nuestra = False
            try:
                import host
                host.stop()
            except Exception:  # noqa: BLE001
                pass


ESCRITORIO = _EscritorioReal()


# ================================================================ 6. QUÉ SE PUEDE EN ESTE ESCRITORIO

def capacidades(idioma="es", refrescar=False):
    """Qué se puede hacer con ventanas en ESTE escritorio (solo mirando). {"leer": bool, "teclado": bool,
    "raton": bool, "lector": bool, "escritorio", "sesion", "texto": frase llana}."""
    c = B.capacidades(idioma, refrescar)
    sesion, escritorio = c["sesion"], c["escritorio"]
    leer = bool(c["accesibilidad"]["hay"]) and sesion != "ninguna"
    gnome = escritorio == "gnome" and sesion in ("wayland", "x11") and bool(ESCRITORIO.mutter())
    out = {"leer": leer, "teclado": gnome, "raton": gnome, "lector": gnome, "escritorio": escritorio, "sesion": sesion}
    if sesion == "ninguna":
        out["texto"] = _t("sin_escritorio", idioma)
    elif not leer:
        out["texto"] = _t("sin_a11y", idioma)
    elif gnome:
        out["texto"] = _t("c_gnome_wayland" if sesion == "wayland" else "c_gnome_x11", idioma)
    else:
        out["texto"] = _t("c_solo_a11y", idioma)
    return out


# ================================================================ 7. VENTANAS: quién es quién

_INTERPRETES = re.compile(r"^(python[0-9.]*|gjs|node|nodejs|java|mono|dotnet|perl[0-9.]*|ruby[0-9.]*|electron[0-9]*|"
                          r"bash|sh|wine.*|qemu.*)$")


def app_id(pid):
    """El id de la aplicación de ese proceso para los permisos: el nombre del ejecutable REAL (de /proc) y una huella
    de su ruta. Así un programa que se llame como otro no hereda su permiso. Para los intérpretes (python, gjs, java…)
    cuenta también el guion que ejecutan."""
    exe = ESCRITORIO.exe(pid) or ""
    base = os.path.basename(exe) or "desconocido"
    extra = ""
    if _INTERPRETES.match(base.lower()):
        for a in (ESCRITORIO.linea(pid) or [])[1:6]:
            if a and not a.startswith("-"):
                extra = os.path.basename(a)
                break
    ruta = re.sub(r"^/snap/([^/]+)/[^/]+/", r"/snap/\1/x/", exe)
    h = hashlib.sha256((ruta + "\0" + extra).encode("utf-8", "replace")).hexdigest()[:6]
    nombre = (base + ("." + extra if extra else "")).lower()
    nombre = re.sub(r"[^a-z0-9._+-]+", "-", nombre).strip("-._+")[:60] or "programa"
    return f"{nombre}-{h}"


def _es_de_la_app(pid):
    linea = " ".join(os.path.basename(a) for a in (ESCRITORIO.linea(pid) or []))
    return bool(re.search(r"(?<![\w-])(ventana|server)\.py(?![\w-])", linea) or _MARCA_PROPIA.search(linea))


def _raices_propias():
    yo = ESCRITORIO.yo()
    raices = {yo}
    p = ESCRITORIO.padre(yo)
    if p and p > 1 and _es_de_la_app(p):
        raices.add(p)
    return raices


def _es_propia(pid, raices):
    """¿Ese proceso es esta misma app (o algo que ha lanzado ella, como su ventana de navegador)?"""
    p, vistos = pid, 0
    while p and p > 1 and vistos < 40:
        if p in raices:
            return True
        p = ESCRITORIO.padre(p)
        vistos += 1
    return False


def _es_sistema(texto):
    """¿Es un cuadro de contraseña o de permiso del sistema? (se enseña como «ventana del sistema», sin título)."""
    t_ = _plegar(texto)
    return any(x in t_ for x in ("polkit", "keyring", "gcr-prompter", "pinentry", "askpass", "kdesu", "xdg-desktop-portal",
                                 "seahorse", "keepass", "bitwarden", "1password", "kwallet", "lxpolkit", "authenticat"))


def _escanear():
    """Todas las ventanas de primer nivel (dentro del hilo). [{"nodo", "clave", "pid", "app", "app_id", "toolkit",
    "titulo", "papel", "activa", "sistema", "ajustes"}]; las del propio escritorio y de esta app ni salen."""
    a11y = ESCRITORIO.a11y()
    raices = _raices_propias()
    out, vistos_pid = [], {}
    for app in a11y.apps()[:MAX_APPS]:
        if _cancelado():
            break
        n = app.n_hijos()
        if n <= 0:
            continue
        tk = app.toolkit()
        nombre_app = app.nombre()
        if tk in ("clutter", "st") or _plegar(nombre_app) in ("gnome-shell", "gnome shell", "mutter-x11-frames"):
            continue
        pid = app.pid()
        if not pid or _es_propia(pid, raices):
            continue
        if pid not in vistos_pid:
            vistos_pid[pid] = app_id(pid)
        aid = vistos_pid[pid]
        if "gnome-shell" in aid or "plasmashell" in aid or aid.startswith(("kwin", "mutter")):
            continue
        sistema = bool(B.app_vedada(aid, "ver")) or _es_sistema(nombre_app)
        ajustes = any(x in aid for x in _AJUSTES)
        for i in range(min(n, 40)):
            w = app.hijo(i)
            if w is None:
                continue
            papel = w.papel()
            if papel not in _VENTANAS:
                continue
            est = w.estados()
            if not est & {"visible", "showing", "iconified"}:
                continue
            titulo = w.nombre()
            if _MARCA_PROPIA.search(titulo or ""):
                continue
            out.append({"nodo": w, "clave": ("v", pid, w.clave()), "pid": pid, "app": B._plano(nombre_app or aid, 60),
                        "app_id": aid, "toolkit": tk, "titulo": titulo, "papel": papel, "activa": "active" in est,
                        "sistema": sistema, "ajustes": ajustes})
    return out


def _activa(lista=None):
    lista = _escanear() if lista is None else lista
    return next((v["clave"] for v in lista if v["activa"]), None)


def _buscar_ventana(clave, lista=None):
    for v in (_escanear() if lista is None else lista):
        if v["clave"] == clave:
            return v
    return None


# ================================================================ 8. LA TAREA: referencias y lecturas

_TAREAS = {}
_CERROJO_TAREAS = threading.Lock()


def _tarea(ctx):
    """Lo que esta pieza guarda de una tarea (el contador de lecturas), atado a su tabla de referencias."""
    with _CERROJO_TAREAS:
        clave = id(ctx.refs)
        e = _TAREAS.get(clave)
        if e is None or e["refs"] is not ctx.refs:
            if len(_TAREAS) > 200:
                _TAREAS.clear()
            e = _TAREAS[clave] = {"refs": ctx.refs, "n": 0, "propias": set()}
        return e


def _nueva_lectura(ctx):
    e = _tarea(ctx)
    with _CERROJO_TAREAS:
        e["n"] += 1
        return e["n"]


def _ref_ventana(ctx, v, **extra):
    vista = v["app"]
    return ctx.refs.poner("v", v["clave"], vista, "programa", app=v["app"], app_id=v["app_id"], pid=v["pid"],
                          ajustes=v.get("ajustes", False), **extra)


def _ventana_de(ctx, vref):
    """(entrada de la referencia, None) o (None, motivo para el modelo)."""
    e = ctx.refs.ver(vref, "v")
    if e is None:
        return None, f"ventana: «{B._plano(vref, 12)}» no es una ventana de la lista (usa «abiertas» primero)"
    return e, None


# ================================================================ 9. LEER UNA VENTANA

def _nombre_de(nodo, papel, interfaces, n_letras_fn=None):
    """El nombre de un elemento; si no tiene, el de su primera etiqueta de dentro (botones e iconos de GTK 4)."""
    n = nodo.nombre()
    if n.strip():
        return n
    if papel in ("push button", "toggle button", "list item", "tree item", "table cell", "page tab", "link",
                 "menu item", "check box", "radio button"):
        pila, vistos = [(nodo, 0)], 0
        while pila and vistos < 12:
            x, d = pila.pop(0)
            vistos += 1
            for i in range(min(x.n_hijos(), 4)):
                c = x.hijo(i)
                if c is None:
                    continue
                cn = c.nombre()
                if cn.strip():
                    return cn
                if "Text" in c.interfaces():
                    t_ = c.texto(0, 80)
                    if t_.strip():
                        return t_
                if d < 3:
                    pila.append((c, d + 1))
    return ""


def _zona_hija(papel, nombre, zona):
    n = B._plano(nombre, 40)
    if papel in _DIALOGOS:
        return f"diálogo «{n}»" if n else "diálogo"
    if papel == "menu bar":
        return "barra de menús"
    if papel == "menu" and n:
        return f"menú «{n}»"
    if papel == "tool bar":
        return "barra de herramientas"
    if papel == "page tab" and n:
        return f"pestaña «{n}»"
    if papel == "status bar":
        return "barra de estado"
    if papel in ("list", "tree", "table", "tree table") and n:
        return f"lista «{n}»"
    return zona


def recorrer(raiz, ctx=None, *, zona=None, buscar="", raiz_papel=""):
    """Recorre UNA ventana (o solo lo de dentro de `zona`, un camino de índices) con topes de nodos, profundidad y
    tiempo, mirando Parar. Devuelve {"items", "contrasena", "terminal", "nodos", "cortado", "parado", "sin_nombre",
    "dialogo", "huella"}. Cada item: {"camino", "papel", "tipo" ("accion"|"campo"|"texto"), "nombre", "valor",
    "marcas", "zona", "grupo", "acciones" [(índice, nombre)], "editable", "seleccion", "largo", "oculto", "activo"}.
    Si encuentra un campo de contraseña, para en seco (`contrasena` = True) y no devuelve nada más."""
    inicio = ESCRITORIO.reloj()
    base = raiz
    camino0 = ()
    if zona:
        for i in zona:
            base = base.hijo(i) if base is not None else None
        camino0 = tuple(zona)
    res = {"items": [], "contrasena": False, "terminal": False, "nodos": 0, "cortado": False, "parado": False,
           "sin_nombre": 0, "dialogo": "", "huella": ""}
    if base is None:
        res["cortado"] = True
        return res
    raiz_dialogo = (raiz_papel or raiz.papel()) in _DIALOGOS
    pila = [(base, camino0, 0, "", raiz_dialogo, False)]
    dfs = 0
    textos_dialogo = []
    ultimo_nombre = None
    while pila:
        nodo, camino, prof, zona_txt, en_dialogo, en_menus = pila.pop()
        res["nodos"] += 1
        if res["nodos"] > MAX_NODOS or ESCRITORIO.reloj() - inicio > TIEMPO_LECTURA:
            res["cortado"] = True
            break
        if res["nodos"] % 20 == 0 and ctx is not None and ctx.parar():
            res["parado"] = True
            break
        if _cancelado():
            res["parado"] = True
            break
        papel = nodo.papel()
        est = nodo.estados()
        visible = "showing" in est
        if not visible and camino != camino0 and not (en_menus and papel in _MENUS):  # (Qt: menús cerrados)
            continue
        es_raiz = camino == camino0
        interfaces = nodo.interfaces()
        editable = "EditableText" in interfaces and ("editable" in est or papel in ("entry", "password text"))
        nombre = _nombre_de(nodo, papel, interfaces) if not es_raiz or zona else ""
        if campo_contrasena(papel, nombre, editable or papel == "entry"):
            res.update(contrasena=True, items=[], dialogo="")
            return res
        if papel == "terminal":
            res["terminal"] = True
        acciones = []
        if "Action" in interfaces:
            for i, a in enumerate(nodo.acciones()[:20]):
                an = _accion_norm(a)
                if an in ACCIONES_OK and (an != "showmenu" or papel in _MENUS or papel == "push button menu"):
                    acciones.append((i, an))
        dentro_dialogo = en_dialogo or (papel in _DIALOGOS and not es_raiz)
        tipo = None
        valor = None
        largo = 0
        if not es_raiz:
            if editable or papel == "entry":
                tipo = "campo"
                n_let = nodo.n_letras() if "Text" in interfaces else 0
                valor = nodo.texto(0, min(n_let, MAX_VALOR + 1)) if n_let else ""
                if n_let > MAX_VALOR:
                    largo = n_let
            elif papel in _ACCIONABLES or acciones:
                if nombre.strip() or papel in ("combo box", "slider", "spin button"):
                    tipo = "accion"
                else:
                    res["sin_nombre"] += 1
                if papel in ("slider", "spin button") and "Value" in interfaces:
                    v = nodo.valor()
                    if v:
                        valor = f"{v[0]:g}"
            elif papel not in _NUNCA_LISTAR and (papel in _TEXTOS_ROL or "Text" in interfaces):
                texto = nombre
                n_let = 0
                if "Text" in interfaces and (not texto.strip() or papel in ("terminal", "document text")):
                    n_let = nodo.n_letras()
                    texto = nodo.texto(0, min(n_let, 200)) if n_let else texto
                if texto.strip() and texto.strip() != (ultimo_nombre or "").strip():
                    tipo = "texto"
                    nombre = texto
                    if n_let > LARGO:
                        largo = n_let
        if tipo:
            marcas = []
            if papel in ("check box", "check menu item", "toggle button", "switch", "toggle", "radio button",
                         "radio menu item"):
                marcas.append("marcada" if ("checked" in est or "pressed" in est) else "sin marcar")
            if tipo in ("accion", "campo") and not est & {"enabled", "sensitive"}:
                marcas.append("desactivado")
            if "selected" in est and papel in ("list item", "tree item", "page tab", "table cell"):
                marcas.append("seleccionado")
            if "expanded" in est:
                marcas.append("abierto")
            oculto = not visible
            res["items"].append({"camino": camino, "papel": papel, "tipo": tipo, "nombre": nombre, "valor": valor,
                                 "marcas": marcas, "zona": zona_txt, "grupo": 0 if dentro_dialogo else (1 if tipo != "texto" else 2),
                                 "acciones": acciones, "editable": editable or papel == "entry",
                                 "seleccion": "Selection" in interfaces, "largo": largo, "oculto": oculto,
                                 "activo": bool(est & {"enabled", "sensitive"}), "dfs": dfs})
            dfs += 1
            ultimo_nombre = nombre
            if dentro_dialogo and tipo == "texto":
                textos_dialogo.append(B._plano(nombre, 200))
        if prof >= MAX_PROFUNDIDAD or (papel in _SIN_BAJAR and not es_raiz):
            continue
        hijos = nodo.n_hijos()
        zona_h = _zona_hija(papel, nombre or nodo.nombre(), zona_txt) if not es_raiz or zona else zona_txt
        menus_h = en_menus or papel == "menu bar"
        for i in range(min(hijos, 400) - 1, -1, -1):
            c = nodo.hijo(i)
            if c is not None:
                pila.append((c, camino + (i,), prof + 1, zona_h, dentro_dialogo, menus_h))
    res["items"].sort(key=lambda it: (it["grupo"], it["dfs"]))
    if not textos_dialogo and raiz_dialogo:
        textos_dialogo = [B._plano(it["nombre"], 200) for it in res["items"] if it["tipo"] == "texto"]
    res["dialogo"] = " · ".join(textos_dialogo)[:400]
    if buscar:
        b = _plegar(buscar)
        res["items"] = [it for it in res["items"] if b in _plegar(f"{it['nombre']} {it['valor'] or ''}")]
    res["huella"] = huella(res["items"])
    return res


def huella(items):
    """Lo que identifica la ESTRUCTURA de una lectura: los controles (papel, nombre y sitio), no los valores ni las
    etiquetas que cambian solas. Si cambia entre leer y actuar, no se actúa."""
    h = hashlib.sha256()
    for it in items:
        if it["tipo"] in ("accion", "campo", "lector"):
            h.update(f"{it['camino']}|{it['papel']}|{_plegar(it['nombre'])}\n".encode("utf-8", "replace"))
    return h.hexdigest()[:16]


def _limpio(texto, tope):
    """Un nombre o valor leído, en una línea, sin las comillas de la lista (para que un nombre no finja otro
    elemento) y cortado."""
    s = B._plano(texto, tope * 2).replace("«", "\"").replace("»", "\"")
    return B._plano(s, tope)


def linea(eref, it):
    """Una línea de la lista que ve el modelo: «e14 botón «Guardar» [desactivado] (barra de herramientas)»."""
    papel = "texto (lector)" if it["tipo"] == "lector" else PAPEL_LLANO.get(it["papel"], it["papel"] or "elemento")
    if it["tipo"] == "campo" and it["papel"] not in ("entry",):
        papel = "campo de texto"
    if it["tipo"] == "texto" and it["largo"]:
        papel = f"texto largo ({it['largo']} letras)"
    s = f"{eref} {papel}"
    if it["nombre"].strip() and it["tipo"] != "texto":
        s += f" «{_limpio(it['nombre'], MAX_NOMBRE)}»"
    elif it["tipo"] == "texto":
        s += f" «{_limpio(it['nombre'], 120 if it['largo'] else MAX_NOMBRE)}{'…' if it['largo'] else ''}»"
    if it["valor"] is not None:
        s += f" = «{_limpio(it['valor'], MAX_VALOR)}{'…' if it['largo'] and it['tipo'] == 'campo' else ''}»"
    if it["marcas"]:
        s += " [" + ", ".join(it["marcas"]) + "]"
    if it["zona"]:
        s += f" ({it['zona']})"
    if it.get("oculto") and it["papel"] in _MENUS:
        s += " (menú cerrado)"
    return s


def _tope_obs(ctx):
    return B.TOPE_OBS_LOCAL if getattr(ctx, "local", False) else B.TOPE_OBS


def _registrar(ctx, vref, ventrada, v, rec, params, primera_extra="", desde=1, zona_item=None):
    """Da números a lo que cabe de una lectura y la apunta como la ÚLTIMA de esa ventana (olvida las de antes).
    Devuelve (lineas, mostrados, total, siguiente, L, params) para la observación; con `zona_item`, el elemento de la
    zona vuelve a tener número (params["zona_ref"]) para poder seguir leyendo dentro."""
    ctx.refs.olvidar("e", padre=vref)
    L = _nueva_lectura(ctx)
    items = rec["items"]
    total = len(items)
    tope_el = MAX_ELEMENTOS_LOCAL if getattr(ctx, "local", False) else MAX_ELEMENTOS
    sitio = _tope_obs(ctx) - 260 - len(primera_extra)
    lineas, mostrados = [], []
    usado = 0
    params = dict(params)
    params["zona_ref"] = None
    if zona_item is not None:
        zref = ctx.refs.poner("e", (v["clave"], L, tuple(zona_item["camino"])), _limpio(zona_item["nombre"], 40),
                              "lectura", padre=vref, camino=tuple(zona_item["camino"]), papel=zona_item["papel"],
                              nombre=zona_item["nombre"], tipo="zona", lectura=L, editable=False, acciones=[],
                              seleccion=zona_item.get("seleccion", False), largo=zona_item.get("largo", 0), indice=-1)
        params["zona_ref"] = zref
        lineas.append(f"(zona {zref}: {PAPEL_LLANO.get(zona_item['papel'], zona_item['papel'])} «{_limpio(zona_item['nombre'], 40)}»)")
        usado += len(lineas[0]) + 1
    k = max(0, desde - 1)
    for idx in range(k, total):
        it = items[idx]
        if len(mostrados) >= tope_el:
            break
        prueba = linea("e00000", it)
        if usado + len(prueba) + 1 > sitio and mostrados:
            break
        eref = ctx.refs.poner("e", (v["clave"], L, tuple(it["camino"])), _limpio(it["nombre"], 40), "lectura",
                              padre=vref, camino=tuple(it["camino"]), papel=it["papel"], nombre=it["nombre"],
                              tipo=it["tipo"], lectura=L, editable=it["editable"], acciones=list(it["acciones"]),
                              seleccion=it["seleccion"], largo=it["largo"], indice=idx, caja=it.get("caja"),
                              grupo=it.get("grupo"),
                              activo=it["activo"], leido=it["valor"])
        texto = linea(eref, it)
        lineas.append(texto)
        usado += len(texto) + 1
        mostrados.append((eref, it))
    siguiente = (k + len(mostrados) + 1) if k + len(mostrados) < total else None
    _ref_ventana(ctx, v, lectura=L, huella=rec["huella"], params=params, dialogo=rec["dialogo"],
                 titulo=v["titulo"], via=params.get("via", "accesibilidad"),
                 erefs=[e for e, _ in mostrados])
    return lineas, mostrados, total, siguiente, L, params


def _obs_lectura(ctx, vref, v, lineas, mostrados, total, siguiente, L, cabeza, params):
    titulo = f" · {B.marcado(v['titulo'], 60)}" if v.get("titulo") else ""     # (el título lo pone la página o el documento)
    primera = f"{cabeza}VENTANA {vref} · {B.marcado(v['app'], 60)}{titulo} · lectura L{L} · {len(mostrados)} de {total} elementos"
    notas = []
    if siguiente:
        zona = f" zona={params['zona_ref']}" if params.get("zona_ref") else ""
        busc = f" buscar=«{B._plano(params['buscar'], 30)}»" if params.get("buscar") else ""
        notas.append(f"SIGUE: leer ventana={vref}{zona}{busc} desde={siguiente}")
    notas.append("Actúa solo con los números (eN) de ESTA lectura.")
    datos_ = "\n".join(lineas) if lineas else "(nada que se pueda leer)"
    return B.obs(primera, datos_, origen=f"ventana {vref} ({B.marcado(v['app'], 60)})", notas=notas, ctx=ctx)


def _permiso_app(ctx, v, para):
    """None si se puede; si no, el resultado (vedada, terminal, o la tarjeta de permiso)."""
    idioma = ctx.idioma
    if v["sistema"]:
        return B.resultado("necesita_alumno", B.t("app_vedada", idioma, nombre=v["app"]),
                           f"necesita-alumno: «{B.marcado(v['app'], 60)}» es un cuadro del sistema o de contraseñas; no se toca.")
    veto = B.app_vedada(v["app_id"], "manejar" if para == "manejar" else "ver")
    if veto:
        clave = "terminal_no" if veto == "app_terminal" else veto
        return B.resultado("no_puedo", _t(clave, idioma, nombre=v["app"]),
                           f"rechazado: «{B.marcado(v['app'], 60)}» no se puede {'manejar' if para == 'manejar' else 'leer'} (es un "
                           f"{'terminal' if veto == 'app_terminal' else 'programa vedado'}).")
    p = B.permiso_app(v["app_id"], para, ctx)
    if p == "nunca":
        return B.resultado("no_puedo", B.t("app_vedada", idioma, nombre=v["app"]), f"rechazado: «{B.marcado(v['app'], 60)}» vedada.")
    if p == "preguntar":
        tarjeta = B.tarjeta_app(v["app_id"], v["app"], para, idioma)
        return B.resultado("necesita_permiso", tarjeta["texto"],
                           f"pide-permiso: falta el permiso del alumno para {'manejar' if para == 'manejar' else 'leer'} "
                           f"«{B.marcado(v['app'], 60)}». No se ha hecho nada.", permiso=tarjeta)
    return None


def _coordenadas_fiables(ctx, v):
    """¿El rectángulo que da la accesibilidad está en coordenadas de la PANTALLA? En X11, sí. En Wayland, GTK y Qt dan
    el sitio dentro de su ventana (no se sabe dónde está la ventana): solo valen los programas X11 que corren por
    XWayland (VirtualBox, Packet Tracer…), y esos se reconocen porque `wmctrl -lp` ve una ventana de su proceso.
    Sin esto, un clic caería en otro sitio: entonces no hay ratón ni lector."""
    c = B.capacidades(ctx.idioma)
    if c["sesion"] == "x11":
        return True
    if c["sesion"] != "wayland" or not B.programa("wmctrl"):
        return False
    r = B.ejecutar(["wmctrl", "-lp"], 5, ctx=ctx, escritorio=True)
    if not r["ok"]:
        return False
    return any(len(p) >= 3 and p[2] == str(v["pid"]) for p in (ln.split(None, 4) for ln in r["salida"].splitlines()))


def _lector(ctx, v):
    """El lector de respaldo: solo si la ventana está DELANTE y se sabe de verdad su rectángulo en la pantalla.
    Items de tipo «lector» o None."""
    cap = ESCRITORIO.captura()
    if cap is None or not v["activa"] or not _coordenadas_fiables(ctx, v):
        return None
    caja = v["nodo"].caja()
    if not caja:
        return None
    cajas = cap.leer(caja)
    if not cajas:
        return None
    cajas = sorted(cajas, key=lambda c: (int(c["y"]) // 12, int(c["x"])))[:MAX_ELEMENTOS]
    items = [{"camino": ("L", i, int(c["x"]) // 8, int(c["y"]) // 8), "papel": "lector", "tipo": "lector",
              "nombre": str(c["text"]), "valor": None, "marcas": [], "zona": "", "grupo": 1, "acciones": [],
              "editable": False, "seleccion": False, "largo": 0, "oculto": False, "activo": True, "dfs": i,
              "caja": (int(c["x"]), int(c["y"]), int(c["w"]), int(c["h"]))}
             for i, c in enumerate(cajas) if str(c["text"]).strip()]
    return {"items": items, "contrasena": False, "terminal": False, "nodos": len(items), "cortado": False,
            "parado": False, "sin_nombre": 0, "dialogo": "", "huella": huella(items)}


def _volver_a_recorrer(ctx, ventrada, v):
    """La lectura con los mismos parámetros que la última (para comparar la huella antes de actuar)."""
    params = ventrada.get("params") or {}
    if params.get("via") == "lector":
        rec = _lector(ctx, v)
        return rec or {"items": [], "contrasena": False, "terminal": False, "huella": "", "dialogo": "",
                       "cortado": True, "parado": False, "nodos": 0, "sin_nombre": 0}
    return recorrer(v["nodo"], ctx, zona=params.get("zona"), buscar=params.get("buscar", ""), raiz_papel=v["papel"])


def _leer(ctx, args):
    idioma = ctx.idioma
    vref = args["ventana"]
    ventrada, motivo = _ventana_de(ctx, vref)
    if motivo:
        return B.resultado("no_puedo", _t("ventana_desconocida", idioma, ref=vref), "rechazado: " + motivo)
    v = _buscar_ventana(ventrada["valor"])
    if v is None:
        ctx.refs.olvidar("e", padre=vref)
        return B.resultado("no_puedo", _t("ventana_cerrada", idioma, app=ventrada["vista"]),
                           f"rechazado: la ventana {vref} ({ventrada['vista']}) ya no está abierta.")
    falta = _permiso_app(ctx, v, "ver")
    if falta:
        return falta
    zona_item, zona_camino = None, None
    if args.get("zona"):
        ze = ctx.refs.ver(args["zona"], "e")
        zona_camino = tuple(ze["camino"])
        zona_item = {"camino": zona_camino, "papel": ze["papel"], "nombre": ze["nombre"], "seleccion": ze.get("seleccion"),
                     "largo": ze.get("largo", 0)}
        if ze.get("largo") and ze.get("tipo") in ("texto", "campo"):
            return _leer_texto_largo(ctx, vref, v, ze, args.get("desde") or 1)
    rec = recorrer(v["nodo"], ctx, zona=zona_camino, buscar=args.get("buscar", ""), raiz_papel=v["papel"])
    if rec["contrasena"]:
        ctx.refs.olvidar("e", padre=vref)
        return B.resultado("necesita_alumno", _t("contrasena", idioma, app=v["app"]),
                           f"necesita-alumno: la ventana {vref} ({B.marcado(v['app'], 60)}) pide una contraseña; la escribe el alumno. "
                           "No se ha leído nada más.")
    params = {"zona": zona_camino, "buscar": args.get("buscar", ""), "zona_ref": None, "via": "accesibilidad"}
    via_lector = False
    if len([it for it in rec["items"] if it["nombre"].strip()]) < 3 and not zona_camino and not args.get("buscar"):
        lect = _lector(ctx, v)
        if lect and lect["items"]:
            rec, via_lector = lect, True
            params["via"] = "lector"
    lineas, mostrados, total, siguiente, L, params = _registrar(ctx, vref, ventrada, v, rec, params,
                                                                  desde=args.get("desde") or 1, zona_item=zona_item)
    cabeza = "PARADO a medias · " if rec["parado"] else ("CORTADO por tope · " if rec["cortado"] else "")
    if via_lector:
        cabeza += "con el LECTOR de pantalla (puede tener errores) · "
    o = _obs_lectura(ctx, vref, v, lineas, mostrados, total, siguiente, L, cabeza, params)
    if rec["parado"]:
        texto = _t("parada_lectura", idioma, app=v["app"])
    elif via_lector:
        texto = _t("leida_lector", idioma, app=v["app"], n=total)
    elif not total:
        texto = _t("leida_vacia", idioma, app=v["app"])
    else:
        texto = _t("leida", idioma, app=v["app"], n=total)
    estado = "fallo" if rec["parado"] else "hecho"
    return B.resultado(estado, texto, o, refs={vref: v["app"], **{e: B._plano(it["nombre"], 40) for e, it in mostrados}},
                       comprobado=not rec["parado"])


def _leer_texto_largo(ctx, vref, v, ze, desde):
    """El texto de un elemento largo (un documento, un registro, un terminal), por trozos."""
    nodo = v["nodo"]
    for i in ze["camino"]:
        nodo = nodo.hijo(i) if nodo is not None else None
    if nodo is None or _plegar(nodo.nombre()) != _plegar(ze["nombre"]) and ze.get("tipo") != "texto":
        return B.resultado("no_puedo", _t("elemento_ido", ctx.idioma, nombre=_limpio(ze["nombre"], 40), app=v["app"]),
                           "rechazado: ese elemento ya no está; vuelve a leer la ventana.")
    total = nodo.n_letras()
    sitio = min(MAX_TEXTO_LARGO, _tope_obs(ctx) - 260)
    k = max(0, int(desde) - 1)
    trozo = nodo.texto(k, min(total, k + sitio))
    hasta = k + len(trozo)
    notas = [f"SIGUE: leer ventana={vref} zona={ze['ref']} desde={hasta + 1}"] if hasta < total else []
    primera = f"TEXTO de {ze['ref']} en {vref} · {B.marcado(v['app'], 60)} · letras {k + 1}-{hasta} de {total}"
    o = B.obs(primera, trozo, origen=f"ventana {vref} ({B.marcado(v['app'], 60)})", notas=notas, ctx=ctx)
    return B.resultado("hecho", _t("leida_texto", ctx.idioma, nombre=_limpio(ze["nombre"], 40), n=total), o,
                       refs={vref: v["app"]}, comprobado=True)


# ================================================================ 10. LA LISTA DE VENTANAS

def _abiertas(ctx, args):
    idioma = ctx.idioma
    lista = _escanear()
    normales = [v for v in lista if not v["sistema"]]
    sistema = any(v["sistema"] for v in lista)
    propias = _tarea(ctx)["propias"]
    vistas = sorted(normales, key=lambda v: (not v["activa"], v["clave"] not in propias, v["app"].lower()))
    lineas, refs, nombres = [], {}, []
    for v in vistas[:MAX_VENTANAS_LISTA]:
        vref = _ref_ventana(ctx, v)
        e = ctx.refs.ver(vref, "v") or {}
        permiso_ver = (not B.app_vedada(v["app_id"], "ver")) and B.permiso_app(v["app_id"], "ver", ctx) == "si"
        s = f"{vref} {B.marcado(v['app'], 60)}"
        if permiso_ver and v["titulo"]:
            s += f" · «{_limpio(v['titulo'], 60)}»"
        elif not permiso_ver:
            s += " (título oculto hasta que des permiso)"
        if v["papel"] in _DIALOGOS:
            s += " · cuadro de diálogo"
        if v["activa"]:
            s += " · delante"
        if e.get("propia"):
            s += " · la abrió el Asistente"
        if _es_terminal(v["app_id"]):
            s += " · terminal (solo leer)"
        lineas.append(s)
        refs[vref] = v["app"]
        if v["app"] not in nombres:
            nombres.append(v["app"])
    if len(vistas) > MAX_VENTANAS_LISTA:
        lineas.append(f"(y {len(vistas) - MAX_VENTANAS_LISTA} ventanas más)")
    if sistema:
        lineas.append("– una ventana del sistema (contraseña o permiso): es cosa del alumno")
    if not normales:
        texto = _t("ninguna", idioma)
    else:
        texto = _t("hay_ventanas", idioma, n=len(normales), apps=", ".join(nombres[:6]) + ("…" if len(nombres) > 6 else ""))
    if sistema:
        texto += _t("hay_sistema", idioma)
    o = B.obs(f"abiertas (ok) · {len(normales)} ventanas; para leer una: leer ventana=vN", "\n".join(lineas) or "(ninguna)",
              origen="lista de ventanas del ordenador", ctx=ctx)
    return B.resultado("hecho", texto, o, refs=refs, comprobado=True)


def _es_terminal(aid):
    return any(x in aid.lower() for x in B.TERMINALES)


# ================================================================ 11. ANTES DE ACTUAR: todas las comprobaciones

class _Rechazo(Exception):
    def __init__(self, r):
        super().__init__("rechazo")
        self.r = r


def _preparar(ctx, args, para="manejar"):
    """La ventana viva, su lectura vuelta a hacer y comprobada, y (si hay `elemento`) el elemento de AHORA. Lanza
    _Rechazo con el resultado listo si algo no cuadra."""
    idioma = ctx.idioma
    vref = args["ventana"]
    ventrada, motivo = _ventana_de(ctx, vref)
    if motivo:
        raise _Rechazo(B.resultado("no_puedo", _t("ventana_desconocida", idioma, ref=vref), "rechazado: " + motivo))
    lista = _escanear()
    v = _buscar_ventana(ventrada["valor"], lista)
    if v is None:
        ctx.refs.olvidar("e", padre=vref)
        raise _Rechazo(B.resultado("no_puedo", _t("ventana_cerrada", idioma, app=ventrada["vista"]),
                                   f"rechazado: la ventana {vref} ({ventrada['vista']}) ya no está abierta."))
    if v["app_id"] != ventrada.get("app_id"):
        raise _Rechazo(B.resultado("no_puedo", _t("ventana_cerrada", idioma, app=ventrada["vista"]),
                                   f"rechazado: la ventana {vref} ya no es del mismo programa."))
    falta = _permiso_app(ctx, v, para)
    if falta:
        raise _Rechazo(falta)
    delante = _activa(lista)
    rec = _volver_a_recorrer(ctx, ventrada, v)
    if rec["contrasena"]:
        ctx.refs.olvidar("e", padre=vref)
        raise _Rechazo(B.resultado("necesita_alumno", _t("contrasena", idioma, app=v["app"]),
                                   f"necesita-alumno: la ventana {vref} ({B.marcado(v['app'], 60)}) pide una contraseña; la escribe el "
                                   "alumno. No se ha hecho nada."))
    if rec["parado"]:
        raise _Rechazo(B.resultado("fallo", B.t("parado", idioma), "parado: el alumno ha pulsado Parar; no se ha hecho nada."))
    if rec["huella"] != ventrada.get("huella") or ventrada.get("lectura") is None:
        raise _Rechazo(_releer(ctx, vref, ventrada, v, rec, _t("cambiada", idioma, app=v["app"]),
                               "CAMBIADA: la ventana no es como en la última lectura; no se ha hecho nada. "))
    return {"vref": vref, "ventrada": ventrada, "v": v, "rec": rec, "delante": delante, "lista": lista}


def _releer(ctx, vref, ventrada, v, rec, texto, cabeza):
    params = dict(ventrada.get("params") or {"zona": None, "buscar": "", "via": "accesibilidad"})
    lineas, mostrados, total, siguiente, L, params = _registrar(ctx, vref, ventrada, v, rec, params)
    o = _obs_lectura(ctx, vref, v, lineas, mostrados, total, siguiente, L, cabeza, params)
    return B.resultado("no_puedo", texto, o, refs={vref: v["app"], **{e: B._plano(it["nombre"], 40) for e, it in mostrados}})


def _elemento(ctx, prep, eref):
    """El item de AHORA que corresponde a `eref` (mismo sitio, mismo papel y nombre). Lanza _Rechazo si no."""
    e = ctx.refs.ver(eref, "e")
    v = prep["v"]
    it = next((x for x in prep["rec"]["items"] if tuple(x["camino"]) == tuple(e["camino"])), None)
    if it is None or it["papel"] != e["papel"] or _plegar(it["nombre"]) != _plegar(e["nombre"]):
        raise _Rechazo(_releer(ctx, prep["vref"], prep["ventrada"], v, prep["rec"],
                               _t("elemento_ido", ctx.idioma, nombre=_limpio(e["nombre"], 40), app=v["app"]),
                               "CAMBIADA: ese elemento ya no está igual; no se ha hecho nada. "))
    return e, it


def _nodo(v, camino):
    n = v["nodo"]
    for i in camino:
        n = n.hijo(i) if n is not None else None
    return n


def _sigue_delante(ctx, prep):
    """Antes de cada acción: la ventana de delante tiene que ser la misma que al empezar (si no, el alumno está
    haciendo otra cosa y se para). Una ventana nueva del MISMO programa (un cuadro que acaba de salir) vale."""
    ahora_lista = _escanear()
    ahora = _activa(ahora_lista)
    if ahora == prep["delante"]:
        return
    nueva = _buscar_ventana(ahora, ahora_lista) if ahora else None
    if nueva is not None and nueva["pid"] == prep["v"]["pid"]:
        return
    raise _Rechazo(B.resultado("fallo", _t("cambio_delante", ctx.idioma),
                               "parado: el alumno ha cambiado de ventana mientras se trabajaba; no se sigue."))


def _comprobar_parar(ctx):
    if ctx.parar() or _cancelado():
        raise _Rechazo(B.resultado("fallo", B.t("parado", ctx.idioma), "parado: el alumno ha pulsado Parar."))


def _clave_riesgo(vref, ventrada, op, eref, extra):
    base = f"{vref}|{ventrada.get('huella')}|{ventrada.get('lectura')}|{op}|{eref}|{extra}"
    return "r" + hashlib.sha256(base.encode("utf-8", "replace")).hexdigest()[:15]


def dar_riesgo(clave, ctx):
    """El alumno ha dicho «Sí» a la tarjeta roja de `clave` (la de `resultado["permiso"]["clave"]`). Vale UNA vez, para
    esa misma acción sobre esa misma lectura."""
    if isinstance(clave, str) and re.fullmatch(r"r[0-9a-f]{15}", clave) and getattr(ctx, "concedido", None) is not None:
        ctx.concedido.add(("riesgo", clave))
        return True
    return False


def _mirar_riesgo(ctx, prep, op, eref, nombre, extra, descripcion, consumir=True, en_dialogo=False):
    """None si se puede seguir; si no, _Rechazo con la tarjeta roja o con el «eso no lo hago nunca». El sí del alumno
    (`dar_riesgo`) vale UNA vez: se gasta al hacerlo (`consumir`); al repasar una secuencia antes de empezar, no."""
    v = prep["v"]
    motivo, prohibido = riesgo(nombre, prep["rec"].get("dialogo", ""), v.get("ajustes", False), en_dialogo)
    if op == "tecla":
        motivo, prohibido = _riesgo_tecla(extra, prep["rec"].get("dialogo", ""), v.get("ajustes", False))
    if not motivo:
        return
    idioma = ctx.idioma
    consecuencia = _t("r_" + motivo, idioma)
    if prohibido:
        raise _Rechazo(B.resultado("no_puedo", _t("prohibido", idioma, consecuencia=consecuencia),
                                   f"rechazado: eso no lo hace nunca el Asistente ({motivo}); lo hace el alumno si quiere."))
    clave = _clave_riesgo(prep["vref"], prep["ventrada"], op, eref, extra)
    if ("riesgo", clave) in ctx.concedido:
        if consumir:
            ctx.concedido.discard(("riesgo", clave))       # (vale una vez)
        return
    contexto = B.limpiar(prep["rec"].get("dialogo", ""), 200, lineas=False)
    tarjeta = {"tipo": "riesgo", "clave": clave, "nivel": 2, "motivo": motivo, "vista": v["app"],
               "texto": _t("tarjeta_riesgo", idioma, que=descripcion, consecuencia=consecuencia),
               "aviso": consecuencia, "contexto": contexto, "opciones": ["si", "no"]}
    raise _Rechazo(B.resultado("necesita_permiso", tarjeta["texto"],
                               f"pide-permiso: «{_limpio(nombre or extra, 40)}» puede perder algo ({motivo}); hace falta "
                               "el sí del alumno en una tarjeta roja. No se ha hecho nada.", permiso=tarjeta))


def _gastar_riesgos(ctx, prep, pasos):
    """Al acabar (bien o a medias), los «Sí» de las tarjetas de esta acción no sirven para otra."""
    for p in pasos:
        extra = p.get("teclas") or (_plegar(p["opcion"]) if p.get("opcion") else "")
        op = p["que"]
        clave = _clave_riesgo(prep["vref"], prep["ventrada"], op, "" if op == "tecla" else p.get("elemento", ""), extra)
        ctx.concedido.discard(("riesgo", clave))


def _riesgo_tecla(teclas, dialogo, ajustes):
    t_ = teclas.lower().replace(" ", "")
    partes = t_.split("+")
    tecla = partes[-1]
    if tecla in ("delete", "supr", "del") or (tecla == "backspace" and len(partes) > 1):
        return "borra", False
    if tecla in ("return", "enter", "kp_enter"):
        if "ctrl" in partes or "control" in partes:
            return "envia", False
        m, p = riesgo("ok", dialogo)
        if m:
            return m, p
    if ajustes:
        return "ajustes", False
    return None, False


# ================================================================ 12. DESPUÉS DE ACTUAR: qué se ve

def _despues(ctx, prep, antes_items, esperar=1.5, quiero=None):
    """Mira la ventana otra vez (con pausas cortas, hasta `esperar` s) y dice qué ha cambiado. `quiero(rec)` -> bool
    corta la espera en cuanto se ve lo que se buscaba. Devuelve (rec | None si la ventana ya no está, cambios[], nuevas[])."""
    v = prep["v"]
    fin = ESCRITORIO.reloj() + esperar
    pids_antes = {x["clave"] for x in prep["lista"]}
    rec, cambios, nuevas = None, [], []
    primera = True
    while True:
        ESCRITORIO.dormir(0.3 if primera else 0.4)
        primera = False
        lista = _escanear()
        nuevas = [x for x in lista if x["clave"] not in pids_antes and x["pid"] == v["pid"] and not x["sistema"]]
        vv = _buscar_ventana(v["clave"], lista)
        if vv is None:
            return None, ["la ventana se ha cerrado"], nuevas
        rec = _volver_a_recorrer(ctx, prep["ventrada"], vv)
        cambios = _diferencias(antes_items, rec["items"])
        if quiero is not None and quiero(rec):
            break
        if quiero is None and (cambios or nuevas or rec["contrasena"]):
            break
        if ESCRITORIO.reloj() >= fin or ctx.parar():
            break
    return rec, cambios, nuevas


def _diferencias(antes, ahora):
    a = {tuple(x["camino"]): x for x in antes}
    b = {tuple(x["camino"]): x for x in ahora}
    out = []
    for c, x in b.items():
        y = a.get(c)
        if y is None:
            continue
        if (y["nombre"], y["valor"], tuple(y["marcas"])) != (x["nombre"], x["valor"], tuple(x["marcas"])):
            antes_t = _limpio(f"{y['valor'] if y['valor'] is not None else y['nombre']}", 40)
            ahora_t = _limpio(f"{x['valor'] if x['valor'] is not None else x['nombre']}", 40)
            marcas = f" [{', '.join(x['marcas'])}]" if x["marcas"] != y["marcas"] else ""
            out.append(f"cambió {PAPEL_LLANO.get(x['papel'], x['papel'])} «{_limpio(x['nombre'], 30)}»: «{antes_t}» → «{ahora_t}»{marcas}")
    nuevos = [x for c, x in b.items() if c not in a]
    for x in nuevos[:5]:
        out.append(f"nuevo: {PAPEL_LLANO.get(x['papel'], x['papel'])} «{_limpio(x['nombre'], 40)}»" + (f" ({x['zona']})" if x["zona"] else ""))
    if len(nuevos) > 5:
        out.append(f"y {len(nuevos) - 5} elementos nuevos más")
    idos = [c for c in a if c not in b]
    if idos:
        out.append(f"{len(idos)} elementos ya no están")
    return out[:10]


def _resultado_accion(ctx, prep, texto_ok, primera, rec, cambios, nuevas, comprobado=None, extra_obs=""):
    """El resultado de una acción hecha: lo que se ve después y, si sigue la ventana, su lectura nueva."""
    idioma = ctx.idioma
    vref, v = prep["vref"], prep["v"]
    lineas_n = []
    refs = {vref: v["app"]}
    for nv in nuevas[:3]:
        r = _ref_ventana(ctx, nv)
        refs[r] = nv["app"]
        lineas_n.append(f"ventana nueva {r}: {B.marcado(nv['app'], 60)}" + (f" · {B.marcado(nv['titulo'], 50)}" if nv["titulo"] else "")
                        + (" · cuadro de diálogo" if nv["papel"] in _DIALOGOS else ""))
    visto = bool(cambios or nuevas) if comprobado is None else comprobado
    texto = texto_ok + _t("con_cambio" if visto else "sin_cambio", idioma)
    cab = f"{primera}: hecho · " + ("COMPROBADO: se ve el cambio" if visto else "NO SE VE CAMBIO en la ventana")
    cuerpo = list(cambios) + lineas_n
    if rec is None:
        ctx.refs.olvidar("e", padre=vref)
        o = B.obs(cab + extra_obs, "\n".join(cuerpo) or "la ventana se ha cerrado", origen=f"ventana {vref} ({B.marcado(v['app'], 60)})", ctx=ctx)
        return B.resultado("hecho", texto, o, refs=refs, comprobado=visto)
    if rec["contrasena"]:
        ctx.refs.olvidar("e", padre=vref)
        o = B.obs(cab + " · ahora la ventana pide una contraseña: la escribe el alumno", "\n".join(cuerpo) or "(nada)",
                  origen=f"ventana {vref} ({B.marcado(v['app'], 60)})", ctx=ctx)
        return B.resultado("hecho", texto + " " + _t("contrasena", idioma, app=v["app"]), o, refs=refs, comprobado=visto)
    params = dict(prep["ventrada"].get("params") or {"zona": None, "buscar": "", "via": "accesibilidad"})
    vv = dict(v)
    lineas, mostrados, total, siguiente, L, _ = _registrar(ctx, vref, prep["ventrada"], vv, rec, params,
                                                          primera_extra="\n".join(cuerpo))
    refs.update({e: B._plano(it["nombre"], 40) for e, it in mostrados})
    datos_ = ("\n".join(cuerpo) + "\n" if cuerpo else "") + f"--- lectura nueva L{L} ({len(mostrados)} de {total}):\n" + "\n".join(lineas)
    notas = [f"SIGUE: leer ventana={vref} desde={siguiente}"] if siguiente else []
    o = B.obs(cab + extra_obs, datos_, origen=f"ventana {vref} ({B.marcado(v['app'], 60)})", notas=notas, ctx=ctx)
    return B.resultado("hecho", texto, o, refs=refs, comprobado=visto)


# ================================================================ 13. MANOS: pulsar, escribir, elegir, tecla

def _hacer_pulsar(ctx, prep, eref, e, it):
    idioma, v = ctx.idioma, prep["v"]
    nombre = _limpio(it["nombre"], 40)
    if it["tipo"] == "campo":
        raise _Rechazo(B.resultado("no_puedo", _t("no_pulsable", idioma, nombre=nombre),
                                   f"rechazado: {eref} es un campo de texto; para escribir usa «escribir»."))
    if not it["activo"]:
        raise _Rechazo(B.resultado("no_puedo", _t("desactivado", idioma, nombre=nombre), f"rechazado: {eref} está desactivado."))
    _mirar_riesgo(ctx, prep, "pulsar", eref, it["nombre"], "", describir("pulsar", {"_app": v["app"], "_elemento": nombre}, idioma),
                  en_dialogo=it.get("grupo") == 0)
    _comprobar_parar(ctx)
    _sigue_delante(ctx, prep)
    if _cancelado():
        raise NoContesta()
    hecho = False
    padre = _nodo(v, it["camino"][:-1]) if it["tipo"] != "lector" and it["camino"] else None
    if not it["acciones"] and it["papel"] in ("list item", "tree item", "table cell", "page tab") and padre is not None \
            and "Selection" in padre.interfaces():
        # (GTK 4 y Qt: un elemento de lista sin acción se elige desde su lista: es solo seleccionarlo)
        hecho = padre.elegir_hijo(it["camino"][-1])
    elif it["tipo"] == "lector" or not it["acciones"]:
        manos = ESCRITORIO.manos()
        caja = it.get("caja") or (_nodo(v, it["camino"]).caja() if it["tipo"] != "lector" else None)
        if manos is None or not getattr(manos, "raton", False) or not caja or not v["activa"] \
                or not _coordenadas_fiables(ctx, v):
            raise _Rechazo(B.resultado("no_puedo", _t("no_pulsable", idioma, nombre=nombre),
                                       f"rechazado: {eref} no tiene una acción de la lista blanca y el ratón no vale aquí "
                                       "(sin teclado/ratón, sin sitio conocido o la ventana no está delante)."))
        x, y, w, h = caja
        manos.clic(x + w // 2, y + h // 2)
        hecho = True
    else:
        nodo = _nodo(v, it["camino"])
        orden = {a: k for k, a in enumerate(ACCIONES_OK)}
        i, _ = sorted(it["acciones"], key=lambda a: orden.get(a[1], 99))[0]
        hecho = bool(nodo is not None and nodo.accion(i))
    if not hecho:
        raise _Rechazo(B.resultado("fallo", _t("accion_fallo", idioma, nombre=nombre),
                                   f"fallo: el programa no ha aceptado la acción sobre {eref}."))
    return _t("pulsado", idioma, nombre=nombre, app=v["app"])


def _escribir_teclado(ctx, prep, nodo, texto, sustituir):
    """La segunda vía: el foco al campo y el texto tecla a tecla, mirando antes de cada letra que la ventana sigue
    delante y que no se ha pulsado Parar. Devuelve cuántas letras ha mandado."""
    import host
    manos = ESCRITORIO.manos()
    if manos is None:
        return None
    lista = _escanear()
    vv = _buscar_ventana(prep["v"]["clave"], lista)
    if vv is None or not vv["activa"]:
        return None
    nodo.enfocar()
    if sustituir:
        mods, tecla = host.parse_combo("ctrl+a")
        manos.combinacion(mods, tecla)
    mandadas = 0
    ventana = prep["v"]["nodo"]
    for ch in texto:
        _comprobar_parar(ctx)
        if "active" not in ventana.estados():          # (mirar solo esta ventana es barato: se hace en cada letra)
            raise _Rechazo(B.resultado("fallo", _t("cambio_delante", ctx.idioma),
                                       f"parado: la ventana ha dejado de estar delante tras {mandadas} letras; no se sigue."))
        manos.letra(ch)
        mandadas += 1
    return mandadas


def _valor_campo(v, camino):
    n = _nodo(v, camino)
    if n is None:
        return None
    k = n.n_letras()
    return n.texto(0, min(k, MAX_TEXTO_ESCRIBIR + 50)) if k else ""


def _hacer_escribir(ctx, prep, eref, e, it, texto, sustituir):
    idioma, v = ctx.idioma, prep["v"]
    nombre = _limpio(it["nombre"], 40) or "campo"
    if prep["rec"].get("terminal") and it["papel"] == "terminal":
        raise _Rechazo(B.resultado("no_puedo", _t("terminal_no", idioma), "rechazado: no se escribe en un terminal."))
    if it["tipo"] != "campo" or not it["editable"]:
        raise _Rechazo(B.resultado("no_puedo", _t("no_campo", idioma, nombre=nombre), f"rechazado: {eref} no es un campo de texto."))
    if not it["activo"]:
        raise _Rechazo(B.resultado("no_puedo", _t("desactivado", idioma, nombre=nombre), f"rechazado: {eref} está desactivado."))
    if _NOMBRE_PRIVADO.search(_plegar(it["nombre"])):
        raise _Rechazo(B.resultado("necesita_alumno", _t("campo_privado", idioma, nombre=nombre),
                                   f"necesita-alumno: {eref} es un campo de pago o identidad; lo rellena el alumno."))
    if texto_privado(texto):
        raise _Rechazo(B.resultado("necesita_alumno", _t("dato_privado", idioma),
                                   "necesita-alumno: lo que se iba a escribir parece una contraseña, un dato de pago o de "
                                   "identidad; lo escribe el alumno. No se ha escrito nada."))
    _comprobar_parar(ctx)
    _sigue_delante(ctx, prep)
    if _cancelado():
        raise NoContesta()
    nodo = _nodo(v, it["camino"])
    if nodo is None:
        raise _Rechazo(B.resultado("no_puedo", _t("elemento_ido", idioma, nombre=nombre, app=v["app"]), "rechazado: el campo ya no está."))
    previo = _valor_campo(v, it["camino"]) or ""
    esperado = texto if sustituir else previo + texto
    if sustituir:
        nodo.poner_texto(texto)
    else:
        nodo.insertar(nodo.n_letras(), texto)
    ahora = _valor_campo(v, it["camino"])
    via = "accesibilidad"
    if ahora != esperado:
        n = _escribir_teclado(ctx, prep, nodo, texto, sustituir)
        if n is not None:
            via = "teclado"
            ahora = _valor_campo(v, it["camino"])
    ok = ahora == esperado
    return ok, via, nombre


def _hacer_elegir(ctx, prep, eref, e, it, opcion):
    idioma, v = ctx.idioma, prep["v"]
    nombre = _limpio(it["nombre"], 40) or "lista"
    nodo = _nodo(v, it["camino"])
    if nodo is None:
        raise _Rechazo(B.resultado("no_puedo", _t("elemento_ido", idioma, nombre=nombre, app=v["app"]), "rechazado: ya no está."))
    candidatos = []          # (padre, índice dentro del padre, nodo, nombre)
    pila, vistos = [(nodo, 0)], 0
    while pila and vistos < 300:
        x, d = pila.pop(0)
        vistos += 1
        for i in range(min(x.n_hijos(), 200)):
            c = x.hijo(i)
            if c is None:
                continue
            cn = c.nombre()
            if cn.strip() and c.papel() in ("menu item", "list item", "tree item", "radio menu item", "check menu item",
                                            "table cell", "option", "radio button"):
                candidatos.append((x, i, c, cn))
            if d < 3:
                pila.append((c, d + 1))
    q = _plegar(opcion)
    exactos = [c for c in candidatos if _plegar(c[3]) == q]
    elegido = exactos[0] if len(exactos) == 1 else None
    if elegido is None and not exactos:
        empiezan = [c for c in candidatos if _plegar(c[3]).startswith(q)]
        if len(empiezan) == 1:
            elegido = empiezan[0]
        elif len(empiezan) > 1:
            raise _Rechazo(B.resultado("no_puedo", _t("opcion_varias", idioma, nombre=nombre, opcion=_limpio(opcion, 40)),
                                       f"rechazado: varias opciones empiezan por «{_limpio(opcion, 40)}»: "
                                       + ", ".join(_limpio(c[3], 30) for c in empiezan[:6])))
    if elegido is None and exactos:
        elegido = exactos[0]
    if elegido is None:
        parecidas = ", ".join(_limpio(c[3], 30) for c in candidatos[:8])
        raise _Rechazo(B.resultado("no_puedo", _t("opcion_no", idioma, nombre=nombre, opcion=_limpio(opcion, 40)),
                                   f"rechazado: no hay opción «{_limpio(opcion, 40)}»" + (f"; hay: {parecidas}" if parecidas else "")))
    padre, i, hijo_n, hn = elegido
    _mirar_riesgo(ctx, prep, "elegir", eref, hn, _plegar(opcion), describir("elegir", {"_app": v["app"], "_elemento": nombre,
                                                                                      "opcion": _limpio(hn, 40)}, idioma))
    _comprobar_parar(ctx)
    _sigue_delante(ctx, prep)
    if _cancelado():
        raise NoContesta()
    hecho = False
    if "Selection" in padre.interfaces():
        hecho = padre.elegir_hijo(i)
    if not hecho:
        acciones = [(k, _accion_norm(a)) for k, a in enumerate(hijo_n.acciones()) if _accion_norm(a) in ACCIONES_OK]
        if acciones:
            orden = {a: k for k, a in enumerate(ACCIONES_OK)}
            hecho = hijo_n.accion(sorted(acciones, key=lambda a: orden.get(a[1], 99))[0][0])
    if not hecho:
        raise _Rechazo(B.resultado("fallo", _t("accion_fallo", idioma, nombre=nombre), f"fallo: no se ha podido elegir en {eref}."))
    return _t("elegido", idioma, opcion=_limpio(hn, 40), nombre=nombre), hn


def _traer_o_pedir(ctx, prep):
    """Para el teclado, la ventana tiene que estar DELANTE. En Wayland no hay forma educada de traerla: se le pide al
    alumno (sin teclado ni nada más)."""
    v = prep["v"]
    if v["activa"]:
        return
    raise _Rechazo(B.resultado("necesita_alumno", _t("poner_delante", ctx.idioma, app=v["app"]),
                               f"necesita-alumno: la ventana {prep['vref']} ({B.marcado(v['app'], 60)}) no está delante; el alumno tiene que "
                               "ponerla delante y volver a pedirlo."))


def _hacer_tecla(ctx, prep, teclas):
    import host
    idioma, v = ctx.idioma, prep["v"]
    if prep["rec"].get("terminal"):
        raise _Rechazo(B.resultado("no_puedo", _t("terminal_no", idioma), "rechazado: no se pulsan teclas en un terminal."))
    manos = ESCRITORIO.manos()
    if manos is None:
        raise _Rechazo(B.resultado("no_puedo", _t("sin_teclado", idioma), "rechazado: en este escritorio no hay teclado."))
    _traer_o_pedir(ctx, prep)
    _mirar_riesgo(ctx, prep, "tecla", "", "", teclas, describir("tecla", {"_app": v["app"], "teclas": teclas}, idioma))
    _comprobar_parar(ctx)
    if _activa() != v["clave"]:
        raise _Rechazo(B.resultado("fallo", _t("cambio_delante", idioma), "parado: la ventana ya no está delante."))
    if _cancelado():
        raise NoContesta()
    mods, tecla = host.parse_combo(teclas)
    manos.combinacion(mods, tecla)
    return _t("teclas_hechas", idioma, teclas=teclas, app=v["app"])


# ================================================================ 14. ABRIR, CERRAR, ESPERAR

def _hacer_abrir(ctx, args):
    idioma = ctx.idioma
    nombre = args["programa"]
    entrada, parecidos = _HILO.hacer(lambda: ESCRITORIO.buscar_programa(nombre, idioma), TIEMPO_TRABAJO + 4)
    if entrada is None:
        sug = _t("quiza", idioma, lista=", ".join(B._plano(p, 40) for p in parecidos)) if parecidos else ""
        return B.resultado("no_puedo", _t("programa_no", idioma, nombre=_limpio(nombre, 40), sug=sug),
                           f"rechazado: no hay ningún programa instalado que se llame «{_limpio(nombre, 40)}»"
                           + (f"; parecidos: {', '.join(B._plano(p, 30) for p in parecidos)}" if parecidos else "."))
    visible = B._plano(entrada["nombre"], 60)
    if B.app_vedada(re.sub(r"[^A-Za-z0-9._+-]", "-", entrada["id"])[:99] or "x", "ver") == "app_vedada" or _es_sistema(entrada["id"]):
        return B.resultado("no_puedo", B.t("app_vedada", idioma, nombre=visible), f"rechazado: {visible} es un programa vedado.")
    antes = _HILO.hacer(lambda: {x["clave"] for x in _escanear()}, TIEMPO_TRABAJO)
    if B.programa("gio"):
        orden = ["gio", "launch", entrada["ruta"]]
    elif B.programa("gtk-launch"):
        orden = ["gtk-launch", os.path.basename(entrada["id"])]
    else:
        return B.resultado("no_puedo", _t("sin_lanzador", idioma), "rechazado: no hay gio ni gtk-launch.")
    r = B.arrancar(orden, ctx, escritorio=True)
    if not r["ok"]:
        return B.resultado("fallo", _t("no_arranca", idioma, nombre=visible), f"fallo: no se ha podido arrancar {visible}"
                           + (f" ({r['rechazo']})" if r.get("rechazo") else "."))
    claves = _palabras(entrada["id"] + " " + entrada["nombre"])
    fin = ESCRITORIO.reloj() + ESPERA_ABRIR
    while True:
        if ctx.parar():
            return B.resultado("fallo", B.t("parado", idioma), "parado: el alumno ha pulsado Parar mientras se abría.")
        ESCRITORIO.dormir(PAUSA_SONDEO)
        lista = _HILO.hacer(_escanear, TIEMPO_TRABAJO)
        nuevas = [x for x in lista if x["clave"] not in antes and not x["sistema"]]
        if nuevas:
            nv = sorted(nuevas, key=lambda x: -len(claves & _palabras(x["app"] + " " + x["app_id"])))[0]
            vref = _ref_ventana(ctx, nv, propia=True)
            _tarea(ctx)["propias"].add(nv["clave"])
            o = B.obs(f"abrir (ok) · {visible} · COMPROBADO: su ventana es {vref} (abierta por el Asistente)", None, ctx=ctx,
                      notas=[f"Para leerla: leer ventana={vref}"])
            return B.resultado("hecho", _t("abierto", idioma, nombre=visible), o, refs={vref: nv["app"]}, comprobado=True)
        if ESCRITORIO.reloj() >= fin:
            ya = [x for x in lista if x["activa"] and claves & _palabras(x["app"] + " " + x["app_id"])]
            if ya:
                vref = _ref_ventana(ctx, ya[0])
                o = B.obs(f"abrir (ya estaba) · {visible} · su ventana es {vref} (no la abrió el Asistente)", None, ctx=ctx)
                return B.resultado("ya_estaba", _t("ya_abierto", idioma, nombre=visible), o, refs={vref: ya[0]["app"]},
                                   comprobado=True)
            o = B.obs(f"abrir (pedido) · {visible} · NO COMPROBADO: no ha salido ninguna ventana nueva en {ESPERA_ABRIR} s",
                      None, ctx=ctx, notas=["Puede tardar: usa «esperar» o «abiertas» antes de seguir."])
            return B.resultado("hecho", _t("abierto_sin_ver", idioma, nombre=visible), o, comprobado=False)


def _palabras(s):
    return {p for p in re.split(r"[^a-z0-9]+", _plegar(s)) if len(p) >= 3 and p not in ("org", "com", "desktop", "app", "gnome", "kde")}


def _hacer_cerrar(ctx, args):
    idioma = ctx.idioma
    vref = args["ventana"]
    ventrada, motivo = _ventana_de(ctx, vref)
    if motivo:
        return B.resultado("no_puedo", _t("ventana_desconocida", idioma, ref=vref), "rechazado: " + motivo)
    if not ventrada.get("propia"):
        return B.resultado("no_puedo", _t("cerrar_ajena", idioma, app=ventrada["vista"]),
                           f"rechazado: {vref} no la abrió el Asistente en esta tarea; solo se cierran las propias.")

    def paso1():
        lista = _escanear()
        v = _buscar_ventana(ventrada["valor"], lista)
        if v is None:
            return None, None
        if v["app_id"] != ventrada.get("app_id"):
            return "ajena", None
        falta = _permiso_app(ctx, v, "manejar")
        if falta:
            return "permiso", falta
        if _cancelado() or ctx.parar():
            return "parado", None
        # vía 1: la acción «window.close» de la propia ventana (GTK 4); vía 3: su botón «Cerrar»
        pila, vistos = [(v["nodo"], 0)], 0
        boton = None
        while pila and vistos < 80:
            x, d = pila.pop(0)
            vistos += 1
            for k, a in enumerate(x.acciones() if "Action" in x.interfaces() else []):
                if _accion_norm(a) == ACCION_CERRAR:
                    return ("hecho" if x.accion(k) else "fallo"), "accion"
            if boton is None and x is not v["nodo"] and x.papel() == "push button" and \
                    _plegar(x.nombre()) in ("cerrar", "close", "tancar", "cerrar ventana", "close window", "tanca"):
                ac = [(k, _accion_norm(a)) for k, a in enumerate(x.acciones()) if _accion_norm(a) in ("press", "click", "activate")]
                if ac:
                    boton = (x, ac[0][0])
            if d < 4:
                for i in range(min(x.n_hijos(), 60)):
                    c = x.hijo(i)
                    if c is not None:
                        pila.append((c, d + 1))
        if boton is not None:
            return ("hecho" if boton[0].accion(boton[1]) else "fallo"), "boton"
        return "sin_via", v

    estado, extra = _HILO.hacer(paso1, TIEMPO_TRABAJO + 2)
    if estado is None:
        ctx.refs.olvidar("e", padre=vref)
        return B.resultado("ya_estaba", _t("cerrada", idioma, app=ventrada["vista"]), f"cerrar (ya estaba): {vref} ya no está abierta.",
                           comprobado=True)
    if estado == "permiso":
        return extra
    if estado == "ajena":
        return B.resultado("no_puedo", _t("cerrar_ajena", idioma, app=ventrada["vista"]), f"rechazado: {vref} ya no es la misma.")
    if estado == "parado":
        return B.resultado("fallo", B.t("parado", idioma), "parado: el alumno ha pulsado Parar.")
    if estado == "sin_via":
        r = _cerrar_wmctrl(ctx, extra)
        if not r:
            return B.resultado("no_puedo", _t("sin_cerrar", idioma, app=ventrada["vista"]),
                               f"rechazado: {vref} no tiene una forma educada de cerrarse desde aquí; nunca se mata un programa.")
    elif estado == "fallo":
        return B.resultado("fallo", _t("no_cierra", idioma, app=ventrada["vista"]), f"fallo: {vref} no ha aceptado cerrarse.")
    fin = ESCRITORIO.reloj() + ESPERA_CERRAR
    while True:
        ESCRITORIO.dormir(PAUSA_SONDEO)
        lista, dialogo = _HILO.hacer(lambda: _con_pregunta(ventrada), TIEMPO_TRABAJO + 2)
        v = _buscar_ventana(ventrada["valor"], lista)
        if dialogo is not None:
            nv, texto_d = dialogo
            r2 = _ref_ventana(ctx, nv)
            o = B.obs(f"cerrar: PARADO · {vref} pregunta qué hacer con los cambios (ventana {r2}); decide el alumno",
                      texto_d, origen=f"ventana {r2} ({B.marcado(nv['app'], 60)})", ctx=ctx)
            return B.resultado("necesita_alumno", _t("pregunta_guardar", idioma, app=ventrada["vista"]), o, refs={r2: nv["app"]})
        if v is None:
            ctx.refs.olvidar("e", padre=vref)
            return B.resultado("hecho", _t("cerrada", idioma, app=ventrada["vista"]), f"cerrar (ok) · COMPROBADO: {vref} ya no está.",
                               comprobado=True)
        if ESCRITORIO.reloj() >= fin or ctx.parar():
            return B.resultado("fallo", _t("no_cierra", idioma, app=ventrada["vista"]),
                               f"fallo: {vref} sigue abierta tras pedir que se cierre.")


_GUARDAR = _R(r"guard(?:ar|as)", "save", r"des(?:ar|es)", "cambios", "changes", "canvis", "sin guardar", "unsaved")


def _con_pregunta(ventrada):
    lista = _escanear()
    return lista, _pregunta_guardar(lista, ventrada)


def _pregunta_guardar(lista, ventrada):
    """Si el programa ha sacado «¿Guardar los cambios?», (ventana, su texto); si no, None."""
    pid = ventrada.get("pid")
    for x in lista:
        if x["pid"] == pid and x["papel"] in _DIALOGOS | {"window"} and x["clave"] != ventrada["valor"]:
            rec = recorrer(x["nodo"], None, raiz_papel=x["papel"])
            textos = " · ".join(B._plano(it["nombre"], 120) for it in rec["items"])[:400]
            if _GUARDAR.search(_plegar(textos + " " + (x["titulo"] or ""))):
                return x, textos
    return None


def _cerrar_wmctrl(ctx, v):
    """La vía 2 (XWayland y X11): el cierre educado de wmctrl para la ventana de ese proceso con ese mismo título.
    Solo si hay UNA que case. Nunca se mata nada."""
    if not B.programa("wmctrl"):
        return False
    r = B.ejecutar(["wmctrl", "-lp"], 5, ctx=ctx, escritorio=True)
    if not r["ok"]:
        return False
    casan = []
    for ln in r["salida"].splitlines():
        p = ln.split(None, 4)
        if len(p) >= 5 and p[2] == str(v["pid"]) and p[4].strip() == (v["titulo"] or "").strip():
            casan.append(p[0])
    if len(casan) != 1 or not re.fullmatch(r"0x[0-9a-fA-F]{1,10}", casan[0]):
        return False
    r2 = B.ejecutar(["wmctrl", "-i", "-c", casan[0]], 5, ctx=ctx, escritorio=True)
    return bool(r2["ok"])


def _hacer_esperar(ctx, args):
    idioma = ctx.idioma
    segundos = args["segundos"]
    vref = args.get("ventana")
    texto = args.get("texto", "")
    ventrada = ctx.refs.ver(vref, "v") if vref else None
    if vref and ventrada is None:
        return B.resultado("no_puedo", _t("ventana_desconocida", idioma, ref=vref), "rechazado: esa ventana no está en la lista.")
    antes = _HILO.hacer(lambda: {x["clave"] for x in _escanear()}, TIEMPO_TRABAJO)
    fin = ESCRITORIO.reloj() + segundos
    q = _plegar(texto)

    def mirar():
        lista = _escanear()
        if ventrada is not None:
            v = _buscar_ventana(ventrada["valor"], lista)
            if v is None:
                return ("cerrada", None, None)
            if _permiso_app(ctx, v, "ver"):
                return ("permiso", v, None)
            rec = recorrer(v["nodo"], ctx, raiz_papel=v["papel"])
            if rec["contrasena"]:
                return ("contrasena", v, rec)
            if q:
                if any(q in _plegar(f"{it['nombre']} {it['valor'] or ''}") for it in rec["items"]):
                    return ("texto", v, rec)
            elif rec["huella"] != ventrada.get("huella"):
                return ("cambio", v, rec)
            return (None, v, rec)
        for x in lista:
            if x["clave"] in antes or x["sistema"]:
                continue
            ver = not B.app_vedada(x["app_id"], "ver") and B.permiso_app(x["app_id"], "ver", ctx) == "si"
            donde = x["app"] + " " + (x["titulo"] if ver else "")
            if not q or q in _plegar(donde):
                return ("nueva", x, None)
        return (None, None, None)

    while True:
        if ctx.parar():
            return B.resultado("fallo", B.t("parado", idioma), "parado: el alumno ha pulsado Parar mientras se esperaba.")
        que, v, rec = _HILO.hacer(mirar, TIEMPO_LECTURA + 2)
        if que == "permiso":
            return _permiso_app(ctx, v, "ver")
        if que == "cerrada":
            ctx.refs.olvidar("e", padre=vref)
            return B.resultado("hecho", _t("esperado", idioma, que=_t("ventana_cerrada", idioma, app=ventrada["vista"]).rstrip(".")),
                               f"esperar (ok): la ventana {vref} se ha cerrado.", comprobado=True)
        if que == "contrasena":
            ctx.refs.olvidar("e", padre=vref)
            return B.resultado("necesita_alumno", _t("contrasena", idioma, app=v["app"]),
                               f"necesita-alumno: la ventana {vref} pide una contraseña.")
        if que in ("texto", "cambio"):
            params = dict(ventrada.get("params") or {"zona": None, "buscar": "", "via": "accesibilidad"})
            params.update(zona=None, buscar="", via="accesibilidad", zona_ref=None)
            lineas, mostrados, total, siguiente, L, params = _registrar(ctx, vref, ventrada, v, rec, params)
            cab = f"esperar (ok): {'ya sale «' + _limpio(texto, 30) + '»' if que == 'texto' else 'la ventana ha cambiado'} · "
            o = _obs_lectura(ctx, vref, v, lineas, mostrados, total, siguiente, L, cab, params)
            dicho = f"«{_limpio(texto, 30)}» en «{B.marcado(v['app'], 60)}»" if que == "texto" else f"«{B.marcado(v['app'], 60)}» ha cambiado"
            return B.resultado("hecho", _t("esperado", idioma, que=dicho), o,
                               refs={vref: v["app"], **{e: B._plano(it["nombre"], 40) for e, it in mostrados}}, comprobado=True)
        if que == "nueva":
            r = _ref_ventana(ctx, v)
            return B.resultado("hecho", _t("esperado", idioma, que=v["app"]), f"esperar (ok): ventana nueva {r} ({B.marcado(v['app'], 60)}).",
                               refs={r: v["app"]}, comprobado=True)
        if ESCRITORIO.reloj() >= fin:
            return B.resultado("no_puedo", _t("no_paso", idioma, s=segundos), f"esperar: en {segundos} s no ha pasado; no se ha hecho nada.")
        ESCRITORIO.dormir(PAUSA_SONDEO)


# ================================================================ 15. EL CATÁLOGO: validar, describir, nivel, hacer

OPS = {
    "abiertas": {"nivel": 0, "args": (), "segundos": 6},
    "leer": {"nivel": 0, "args": ("ventana", "zona", "buscar", "desde"), "segundos": 8},
    "esperar": {"nivel": 0, "args": ("ventana", "texto", "segundos"), "segundos": ESPERA_MAX + 8},
    "abrir": {"nivel": 1, "args": ("programa",), "segundos": ESPERA_ABRIR + 10},
    "pulsar": {"nivel": 1, "args": ("ventana", "elemento"), "segundos": 12},
    "escribir": {"nivel": 1, "args": ("ventana", "elemento", "texto", "sustituir"), "segundos": 30},
    "elegir": {"nivel": 1, "args": ("ventana", "elemento", "opcion"), "segundos": 12},
    "tecla": {"nivel": 1, "args": ("ventana", "teclas"), "segundos": 12},
    "cerrar": {"nivel": 1, "args": ("ventana",), "segundos": ESPERA_CERRAR + 10},
    "secuencia": {"nivel": 1, "args": ("ventana", "pasos"), "segundos": 90},
}
PASOS_OK = ("pulsar", "escribir", "elegir", "tecla")
_TECLAS_NUNCA = frozenset(("super", "win", "windows", "meta", "menu", "print", "impr", "sysrq", "capslock", "bloqmayus",
                           "hyper", "numlock"))


def _texto_ok(v, tope, nombre):
    if not isinstance(v, str) or not v.strip():
        return None, f"{nombre}: falta el texto"
    if len(v) > tope:
        return None, f"{nombre}: como mucho {tope} letras"
    if any(ord(c) < 32 or ord(c) == 127 for c in v):
        return None, f"{nombre}: sin saltos de línea ni caracteres raros"
    return v, None


def _elemento_ok(ctx, vref, valor):
    """«e14» o un número n (el n-ésimo de la última lectura de esa ventana) -> la referencia, o el motivo."""
    ventrada = ctx.refs.ver(vref, "v") or {}
    if isinstance(valor, bool):
        return None, "elemento: usa el número (eN) de la última lectura"
    if isinstance(valor, int) or (isinstance(valor, str) and valor.strip().isdigit()):
        n = int(valor)
        erefs = ventrada.get("erefs") or []
        if not 1 <= n <= len(erefs):
            return None, f"elemento: no hay un {n} en la última lectura de {vref} (lee la ventana primero)"
        return erefs[n - 1], None
    e = ctx.refs.ver(str(valor or ""), "e")
    if e is None:
        return None, f"elemento: «{B._plano(valor, 12)}» no está en la última lectura de {vref} (vuelve a leerla)"
    if e.get("padre") != vref:
        return None, f"elemento: {e['ref']} no es de la ventana {vref}"
    if e.get("lectura") != ventrada.get("lectura"):
        return None, f"elemento: {e['ref']} es de una lectura anterior de {vref}; vuelve a leerla"
    return e["ref"], None


def _teclas_ok(ctx, vref, teclas):
    import host
    t_, motivo = _texto_ok(teclas, 30, "teclas")
    if motivo:
        return None, motivo
    t_ = re.sub(r"\s*\+\s*", "+", t_.strip()).lower()
    partes = [p for p in t_.split("+") if p]
    if not partes or set(partes) & _TECLAS_NUNCA:
        return None, "teclas: esa tecla es del sistema y no se pulsa"
    if ("ctrl" in partes or "control" in partes) and ("alt" in partes or "altgr" in partes):
        return None, "teclas: nada de Ctrl+Alt (son del sistema)"
    if "alt" in partes and re.fullmatch(r"f[0-9]{1,2}", partes[-1]):
        return None, "teclas: nada de Alt+F (son del sistema)"
    ventrada = ctx.refs.ver(vref, "v") or {}
    if partes[-1] in ("q", "w") and ("ctrl" in partes or "control" in partes) and not ventrada.get("propia"):
        return None, "teclas: Ctrl+Q y Ctrl+W cierran el programa; solo en ventanas que abrió el Asistente (usa «cerrar»)"
    try:
        host.parse_combo(t_)
    except Exception as e:  # noqa: BLE001  (VMError con el motivo)
        return None, "teclas: " + B._plano(str(e), 120)
    return t_, None


@B.validador
def validar(op, args, ctx):
    """(args normalizados, None) o (None, motivo corto para el modelo). Los nombres que salen en la tarjeta
    («_app», «_elemento») los pone el programa a partir de la lectura, nunca el modelo."""
    if op not in OPS:
        return None, f"operación desconocida: {B._plano(op, 30)}"
    args = dict(args or {}) if isinstance(args, dict) else {}
    out = {}
    if op == "abiertas":
        return out, None
    if op == "abrir":
        p, motivo = _texto_ok(args.get("programa"), 60, "programa")
        if motivo:
            return None, motivo
        return {"programa": p.strip()}, None
    vref = args.get("ventana")
    if op != "esperar" or vref not in (None, ""):
        if not isinstance(vref, str) or not re.fullmatch(r"v[1-9][0-9]{0,5}", vref.strip().lower()):
            return None, "ventana: usa una referencia de la lista de ventanas (como v2)"
        vref = vref.strip().lower()
        ventrada = ctx.refs.ver(vref, "v")
        if ventrada is None:
            return None, f"ventana: {vref} no está en la lista de esta tarea (usa «abiertas»)"
        out["ventana"] = vref
        out["_app"] = ventrada["vista"]
    if op == "leer":
        if args.get("zona") not in (None, ""):
            z, motivo = _elemento_ok(ctx, vref, args["zona"])
            if motivo:
                return None, "zona: " + motivo.split(": ", 1)[-1]
            out["zona"] = z
        if args.get("buscar") not in (None, ""):
            b, motivo = _texto_ok(args["buscar"], 60, "buscar")
            if motivo:
                return None, motivo
            out["buscar"] = b.strip()
        if args.get("desde") not in (None, ""):
            d, motivo = B.numero(args["desde"], "desde", -10**9, 10**12)
            if motivo:
                return None, motivo
            if not 1 <= d <= 1_000_000:
                return None, "desde: un número desde 1"
            out["desde"] = d
        return out, None
    if op == "esperar":
        if args.get("texto") not in (None, ""):
            tx, motivo = _texto_ok(args["texto"], 80, "texto")
            if motivo:
                return None, motivo
            out["texto"] = tx.strip()
        s, motivo = B.numero(args.get("segundos"), "segundos", -10**9, 10**9, entero=False, defecto=10)
        if motivo:
            return None, motivo
        out["segundos"] = min(ESPERA_MAX, max(1, int(s)))
        return out, None
    if op == "cerrar":
        return out, None
    if op == "secuencia":
        pasos = args.get("pasos")
        if not isinstance(pasos, list) or not 1 <= len(pasos) <= MAX_PASOS:
            return None, f"pasos: una lista de 1 a {MAX_PASOS} pasos"
        normales = []
        for k, p in enumerate(pasos, 1):
            if not isinstance(p, dict) or p.get("que") not in PASOS_OK:
                return None, f"paso {k}: «que» tiene que ser uno de {', '.join(PASOS_OK)}"
            a, motivo = validar(p["que"], {**{x: y for x, y in p.items() if x != "que"}, "ventana": vref}, ctx)
            if motivo:
                return None, f"paso {k}: {motivo}"
            normales.append({"que": p["que"], **a})
        out["pasos"] = normales
        return out, None
    if op in ("pulsar", "escribir", "elegir"):
        el, motivo = _elemento_ok(ctx, vref, args.get("elemento"))
        if motivo:
            return None, motivo
        e = ctx.refs.ver(el, "e")
        out["elemento"] = el
        out["_elemento"] = _limpio(e["nombre"], 40) or PAPEL_LLANO.get(e["papel"], "elemento")
        if op == "escribir":
            tx, motivo = _texto_ok(args.get("texto"), MAX_TEXTO_ESCRIBIR, "texto")
            if motivo:
                return None, motivo
            out["texto"] = tx
            s = args.get("sustituir", True)
            out["sustituir"] = s if isinstance(s, bool) else str(s).strip().lower() not in ("no", "false", "0", "añadir")
        if op == "elegir":
            o, motivo = _texto_ok(args.get("opcion"), 80, "opcion")
            if motivo:
                return None, motivo
            out["opcion"] = o.strip()
        return out, None
    if op == "tecla":
        tk, motivo = _teclas_ok(ctx, vref, args.get("teclas"))
        if motivo:
            return None, motivo
        out["teclas"] = tk
        return out, None
    return None, "operación sin argumentos conocidos"


def describir(op, args, idioma="es"):
    """La frase llana de la tarjeta y del registro (la escribe el programa)."""
    a = dict(args or {})
    app = B._plano(a.get("_app") or "?", 40)
    el = B._plano(a.get("_elemento") or "?", 40)
    if op == "abiertas":
        return _t("d_abiertas", idioma)
    if op == "leer":
        return _t("d_leer", idioma, app=app)
    if op == "esperar":
        return _t("d_esperar", idioma, s=a.get("segundos", 10))
    if op == "abrir":
        return _t("d_abrir", idioma, programa=B._plano(a.get("programa"), 40))
    if op == "pulsar":
        return _t("d_pulsar", idioma, elemento=el, app=app)
    if op == "escribir":
        return _t("d_escribir", idioma, texto=B._plano(a.get("texto"), 60), elemento=el, app=app)
    if op == "elegir":
        return _t("d_elegir", idioma, opcion=B._plano(a.get("opcion"), 40), elemento=el, app=app)
    if op == "tecla":
        return _t("d_tecla", idioma, teclas=B._plano(a.get("teclas"), 30), app=app)
    if op == "cerrar":
        return _t("d_cerrar", idioma, app=app)
    if op == "secuencia":
        pasos = [describir(p.get("que"), {**p, "_app": app}, idioma).rstrip(".") for p in a.get("pasos") or []]
        cortos = [re.sub(r"\s+(en|a|in) «[^»]*»$", "", p) for p in pasos]
        return _t("d_secuencia", idioma, app=app, pasos="; ".join(cortos))
    return op


def nivel(op, args, ctx):
    """El nivel de ESTA llamada (lo decide el programa con la última lectura): 2 si lo que se va a pulsar, elegir o
    teclear puede perder algo o sacarlo del ordenador; si no, el del catálogo."""
    base = OPS.get(op, {}).get("nivel", 2)
    a = dict(args or {})
    if op == "secuencia":
        return max([base] + [nivel(p.get("que"), {**p, "ventana": a.get("ventana")}, ctx) for p in a.get("pasos") or []])
    if op not in ("pulsar", "elegir", "tecla"):
        return base
    ventrada = ctx.refs.ver(a.get("ventana") or "", "v") or {}
    dialogo, ajustes = ventrada.get("dialogo", ""), ventrada.get("ajustes", False)
    if op == "tecla":
        m, _ = _riesgo_tecla(a.get("teclas", ""), dialogo, ajustes)
    elif op == "elegir":
        m, _ = riesgo(a.get("opcion", ""), "", ajustes)
    else:
        e = ctx.refs.ver(a.get("elemento") or "", "e") or {}
        m, _ = riesgo(e.get("nombre", ""), dialogo, ajustes, e.get("grupo") == 0)
    return 2 if m else base


def _ejecutar_accion(ctx, op, args):
    """pulsar / escribir / elegir / tecla (y secuencia), todo dentro del hilo único."""
    idioma = ctx.idioma
    prep = _preparar(ctx, args, "manejar")
    v = prep["v"]
    pasos = args["pasos"] if op == "secuencia" else [{"que": op, **args}]
    # antes de hacer NADA: las tarjetas rojas de todos los pasos (la secuencia se aprueba entera)
    for p in pasos:
        if p["que"] == "tecla":
            _mirar_riesgo(ctx, prep, "tecla", "", "", p["teclas"], describir("tecla", {"_app": v["app"], "teclas": p["teclas"]}, idioma),
                          consumir=False)
            continue
        e, it = _elemento(ctx, prep, p["elemento"])
        if p["que"] == "pulsar":
            _mirar_riesgo(ctx, prep, "pulsar", p["elemento"], it["nombre"], "",
                          describir("pulsar", {"_app": v["app"], "_elemento": _limpio(it["nombre"], 40)}, idioma), consumir=False,
                          en_dialogo=it.get("grupo") == 0)
        elif p["que"] == "elegir":
            _mirar_riesgo(ctx, prep, "elegir", p["elemento"], p["opcion"], _plegar(p["opcion"]),
                          describir("elegir", {"_app": v["app"], "_elemento": _limpio(it["nombre"], 40),
                                               "opcion": _limpio(p["opcion"], 40)}, idioma), consumir=False)
    hechos, textos, primeras = 0, [], []
    antes_items = prep["rec"]["items"]
    huella0 = prep["ventrada"].get("huella")
    for k, p in enumerate(pasos, 1):
        try:
            if k > 1:
                rec = _volver_a_recorrer(ctx, prep["ventrada"], v)
                if rec["contrasena"] or rec["huella"] != huella0:
                    raise _Rechazo(B.resultado("no_puedo", _t("cambiada", idioma, app=v["app"]),
                                               "la ventana ha cambiado tras el paso anterior"))
                prep["rec"] = rec
            q = p["que"]
            if q == "pulsar":
                e, it = _elemento(ctx, prep, p["elemento"])
                textos.append(_hacer_pulsar(ctx, prep, p["elemento"], e, it))
                primeras.append(f"pulsar {p['elemento']} «{_limpio(it['nombre'], 30)}»")
            elif q == "escribir":
                e, it = _elemento(ctx, prep, p["elemento"])
                ok, via, nombre = _hacer_escribir(ctx, prep, p["elemento"], e, it, p["texto"], p.get("sustituir", True))
                if not ok:
                    raise _Rechazo(B.resultado("fallo", _t("escrito_mal", idioma, nombre=nombre),
                                               f"fallo: {p['elemento']} no enseña lo pedido tras escribir (por {via})."))
                textos.append(_t("escrito", idioma, n=len(p["texto"]), nombre=nombre))
                primeras.append(f"escribir {p['elemento']} ({len(p['texto'])} letras, por {via}) COMPROBADO el valor")
            elif q == "elegir":
                e, it = _elemento(ctx, prep, p["elemento"])
                tx, hn = _hacer_elegir(ctx, prep, p["elemento"], e, it, p["opcion"])
                textos.append(tx)
                primeras.append(f"elegir «{_limpio(hn, 30)}» en {p['elemento']}")
            elif q == "tecla":
                textos.append(_hacer_tecla(ctx, prep, p["teclas"]))
                primeras.append(f"tecla {p['teclas']}")
            hechos += 1
        except _Rechazo as rz:
            _gastar_riesgos(ctx, prep, pasos)
            if op != "secuencia" or k == 1 and not hechos:
                return rz.r
            motivo = rz.r["texto"]
            texto = _t("secuencia_parada", idioma, k=hechos, n=len(pasos), p=k, app=v["app"], motivo=motivo)
            rec, cambios, nuevas = _despues(ctx, prep, antes_items, esperar=0.5)
            r = _resultado_accion(ctx, prep, texto, f"secuencia {hechos}/{len(pasos)} pasos ({'; '.join(primeras)}); paso {k} PARADO: "
                                  + B._plano(rz.r["obs"].split("\n")[0], 120), rec, cambios, nuevas)
            r["ok"], r["estado"] = False, "fallo"
            return r
    _gastar_riesgos(ctx, prep, pasos)
    escrito = all(p["que"] == "escribir" for p in pasos)
    quiero = None
    if escrito:
        quiero = (lambda rec: True)
    rec, cambios, nuevas = _despues(ctx, prep, antes_items, esperar=0.3 if escrito else 1.5, quiero=quiero)
    if op == "secuencia":
        texto_ok = _t("secuencia_hecha", idioma, n=len(pasos), app=v["app"])
    else:
        texto_ok = textos[0]
    return _resultado_accion(ctx, prep, texto_ok, "; ".join(primeras), rec, cambios, nuevas,
                             comprobado=True if escrito else None)


def _disponible(ctx):
    """None si hay escritorio y accesibilidad; si no, el resultado con la frase llana."""
    c = B.capacidades(ctx.idioma)
    if c["sesion"] == "ninguna":
        return B.resultado("no_puedo", _t("sin_escritorio", ctx.idioma), "no-puedo: no hay escritorio gráfico.")
    if not c["accesibilidad"]["hay"]:
        return B.resultado("no_puedo", _t("sin_a11y", ctx.idioma), "no-puedo: falta la accesibilidad (gir1.2-atspi-2.0).")
    return None


@B.seguro
def hacer(op, args, ctx):
    """Hace una operación del catálogo. Nunca lanza hacia fuera (salvo el cerrojo de pruebas)."""
    idioma = ctx.idioma
    args_n, motivo = validar(op, args, ctx)
    if motivo:
        return B.rechazado(motivo, ctx)
    falta = _disponible(ctx)
    if falta:
        return falta
    if ctx.parar():
        return B.resultado("fallo", B.t("parado", idioma), "parado: el alumno ha pulsado Parar; no se ha hecho nada.")
    app = args_n.get("_app") or "?"
    try:
        if op == "abrir":
            return _hacer_abrir(ctx, args_n)
        if op == "cerrar":
            return _hacer_cerrar(ctx, args_n)
        if op == "esperar":
            return _hacer_esperar(ctx, args_n)
        if op == "abiertas":
            return _HILO.hacer(lambda: _abiertas(ctx, args_n), OPS[op]["segundos"])
        if op == "leer":
            return _HILO.hacer(lambda: _leer(ctx, args_n), OPS[op]["segundos"])

        def trabajo():
            try:
                return _ejecutar_accion(ctx, op, args_n)
            except _Rechazo as rz:
                return rz.r
        return _HILO.hacer(trabajo, OPS[op]["segundos"])
    except NoContesta:
        return B.resultado("no_puedo", _t("no_contesta", idioma, app=app),
                           f"no-puedo: «{app}» (o la accesibilidad) no contesta a tiempo; no se ha tocado nada más.")
    except SinAccesibilidad as e:
        return B.resultado("no_puedo", _t(e.clave, idioma), f"no-puedo: {e.clave}.")
    except _Rechazo as rz:
        return rz.r


def soltar():
    """Al acabar la tarea o al pulsar Parar: si este módulo abrió la sesión de teclado y pantalla de GNOME, se cierra
    (y GNOME quita su indicador)."""
    try:
        ESCRITORIO.soltar()
    except B.PruebaTocaOrdenador:
        raise
    except Exception:  # noqa: BLE001
        pass
