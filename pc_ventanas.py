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
  pulsar     (1) un elemento por su número; la acción de accesibilidad sale de una LISTA BLANCA por nombre (nunca
                 «la primera acción»); si no tiene ninguna pero se puede enfocar (las casillas de GTK 4), con el
                 teclado: Tab hasta él COMPROBANDO el foco y Espacio, y en una casilla se comprueba que ha cambiado
  escribir   (1) en un campo de texto (nunca en uno de contraseña; nunca contraseñas, datos de pago ni de identidad)
  elegir     (1) una opción de una lista o un desplegable (GTK 3: abrirlo y la opción; GTK 4: abrirlo, elegir en su
                 lista y confirmar); al final se comprueba que ha cambiado y, si se ha quedado abierto, se cierra
  tecla      (1) una combinación de teclas en la ventana de delante (solo GNOME, por `host.py`)
  cerrar     (1) solo una ventana que haya abierto el Asistente en esta tarea, de forma educada (nunca matando):
                 «window.close» o el «Cerrar» de la BARRA DE TÍTULO (nunca uno cualquiera del contenido)
  secuencia  (1) hasta 12 pasos seguidos (pulsar, escribir, elegir, tecla) sobre la misma lectura
  mirar      (0) (vista) una FOTO de esa ventana, con marcas numeradas, para la IA que ve imágenes. NO va por `hacer`
                 (allí siempre dice que no): solo por `mirar(args, ctx) -> (resultado, FotoVentana | None)`, que hace
                 todas las comprobaciones (ver «mirar una ventana», más abajo). Las marcas se pulsan con «pulsar».
                 En Wayland la foto la da el cuadro del sistema «compartir ventana» (`pc_captura`): la persona elige
                 la ventana, se comprueba que es la pedida y solo se pulsan las marcas que casan por nombre con un
                 elemento de accesibilidad (por su nodo; nunca por sitio).

Reglas que pone EL PROGRAMA (nunca el modelo):
  · Solo se actúa sobre elementos de la ÚLTIMA lectura de esa ventana en esta tarea. Antes de actuar se vuelve a
    recorrer la ventana: si su «huella» (los controles que tiene) ha cambiado, no se hace nada, se relee y se dice.
  · Botones que pierden algo (Eliminar, Formatear, Enviar, Instalar, «Aceptar» en un diálogo que habla de borrar…):
    nivel 2, tarjeta roja por operación (`riesgo`). Pagar o comprar y cerrar la sesión: nunca.
  · No se tocan nunca: el propio escritorio (GNOME Shell y compañía), los cuadros de contraseña y de permiso, los
    llaveros y gestores de contraseñas, esta misma app (por su árbol de procesos), y cualquier ventana que tenga un
    campo de contraseña (se dice «escríbela tú»). Terminales: solo leer, con permiso «Solo esta vez». Un campo es
    de contraseña por su papel, por su nombre o por lo que dicen su título y sus etiquetas (ver «contraseñas y
    secretos», más abajo); un valor que parece un secreto sale TAPADO y no se escribe ni se toca.
  · Lo leído es DATO (va con `pc_base.obs`, tapado y entre marcas) y del ordenador a la IA solo sale TEXTO: ninguna
    imagen. El lector de respaldo (captura + lector local) recorta, lee y tira la imagen sin guardarla. La ÚNICA
    excepción es `mirar` (CONTRATO-VISTA): la foto de UNA ventana de delante, con su permiso de foto, reducida, sin
    guardar, y solo dentro de una `pc_base.FotoVentana` (que da sus bytes una vez y caduca).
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
import difflib
import hashlib
import io
import math
import os
import queue
import re
import sys
import threading
import time

import pc_base as B

# ================================================================ 1. TOPES

MAX_NODOS = 800               # nodos visitados por lectura: un árbol enorme no cuelga
MAX_PROFUNDIDAD = 30
MAX_HIJOS = 400               # hijos de un nodo que se miran
MAX_NODOS_BARRIDO = 6000      # si la lectura se corta: pasada solo en busca de campos de contraseña…
MAX_PROF_BARRIDO = 80
MAX_HIJOS_BARRIDO = 3000
TIEMPO_BARRIDO = 2.0          # …y con su tiempo (si tampoco llega, en esa ventana no se usa el teclado)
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
    "no_pulsable": ("No puedo pulsar «{nombre}»: este programa no me deja hacerlo desde aquí. Hazlo tú.",
                    "No puc prémer «{nombre}»: aquest programa no m'ho deixa fer des d'aquí. Fes-ho tu.",
                    "I can't press «{nombre}»: this program doesn't let me do it from here. Please do it yourself."),
    "pulsado_teclado": ("He pulsado «{nombre}» en «{app}» con el teclado.", "He premut «{nombre}» a «{app}» amb el teclat.",
                        "I pressed «{nombre}» in «{app}» with the keyboard."),
    "sin_teclado_marcar": ("No puedo marcar «{nombre}»: este programa solo deja hacerlo con el teclado, y en tu escritorio no puedo usarlo. Márcala tú.",
                           "No puc marcar «{nombre}»: aquest programa només ho deixa fer amb el teclat, i al teu escriptori no el puc fer servir. Marca-la tu.",
                           "I can't tick «{nombre}»: this program only allows it with the keyboard, and I can't use it on your desktop. Please tick it yourself."),
    "sin_teclado_pulsar": ("No puedo pulsar «{nombre}»: este programa solo deja hacerlo con el teclado, y en tu escritorio no puedo usarlo. Púlsalo tú.",
                           "No puc prémer «{nombre}»: aquest programa només ho deixa fer amb el teclat, i al teu escriptori no el puc fer servir. Prem-lo tu.",
                           "I can't press «{nombre}»: this program only allows it with the keyboard, and I can't use it on your desktop. Please press it yourself."),
    "delante_marcar": ("Para marcar «{nombre}» necesito el teclado: pon delante la ventana «{app}» (haz clic en ella) y vuelve a pedírmelo, o márcala tú.",
                       "Per marcar «{nombre}» necessito el teclat: posa al davant la finestra «{app}» (fes-hi clic) i torna-m'ho a demanar, o marca-la tu.",
                       "To tick «{nombre}» I need the keyboard: bring the «{app}» window to the front (click on it) and ask me again, or tick it yourself."),
    "delante_pulsar": ("Para pulsar «{nombre}» necesito el teclado: pon delante la ventana «{app}» (haz clic en ella) y vuelve a pedírmelo, o púlsalo tú.",
                       "Per prémer «{nombre}» necessito el teclat: posa al davant la finestra «{app}» (fes-hi clic) i torna-m'ho a demanar, o prem-lo tu.",
                       "To press «{nombre}» I need the keyboard: bring the «{app}» window to the front (click on it) and ask me again, or press it yourself."),
    "foco_no_llega": ("No he conseguido llegar a «{nombre}» con el teclado, así que no he pulsado nada. Hazlo tú.",
                      "No he aconseguit arribar a «{nombre}» amb el teclat, així que no he premut res. Fes-ho tu.",
                      "I couldn't reach «{nombre}» with the keyboard, so I pressed nothing. Please do it yourself."),
    "no_cambia": ("He pulsado «{nombre}», pero no ha cambiado. No insisto: hazlo tú.",
                  "He premut «{nombre}», però no ha canviat. No hi insisteixo: fes-ho tu.",
                  "I pressed «{nombre}», but it didn't change. I won't insist: please do it yourself."),
    "campo_secreto": ("El campo «{nombre}» tiene algo que parece una contraseña: no lo toco. Cámbialo tú.",
                      "El camp «{nombre}» té una cosa que sembla una contrasenya: no el toco. Canvia'l tu.",
                      "The «{nombre}» field holds something that looks like a password: I won't touch it. Please change it yourself."),
    "foco_secreto": ("El cursor está en un campo con algo que parece una contraseña: ahí no pulso teclas. Hazlo tú.",
                     "El cursor és en un camp amb una cosa que sembla una contrasenya: allà no premo tecles. Fes-ho tu.",
                     "The cursor is in a field with something that looks like a password: I won't press keys there. Please do it yourself."),
    "ventana_grande": ("«{app}» tiene demasiadas cosas para mirarla entera: ahí no uso el teclado, por si hay un campo de contraseña. Hazlo tú.",
                       "«{app}» té massa coses per mirar-la sencera: aquí no faig servir el teclat, per si hi ha un camp de contrasenya. Fes-ho tu.",
                       "«{app}» has too many things to check it all: I won't use the keyboard there, in case there is a password field. Please do it yourself."),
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
    "elegido_sin_ver": ("He elegido «{opcion}» en «{nombre}», pero el programa no me deja comprobarlo: míralo tú.",
                        "He triat «{opcion}» a «{nombre}», però el programa no em deixa comprovar-ho: mira-ho tu.",
                        "I chose «{opcion}» in «{nombre}», but the program doesn't let me check it: please have a look."),
    "eleccion_no_cambia": ("He intentado elegir «{opcion}» en «{nombre}», pero no ha cambiado. No insisto: elígelo tú.",
                           "He intentat triar «{opcion}» a «{nombre}», però no ha canviat. No hi insisteixo: tria-ho tu.",
                           "I tried to choose «{opcion}» in «{nombre}», but it didn't change. I won't insist: please choose it yourself."),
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
    # (vista) mirar una ventana: una foto de ESA ventana para la IA que ve imágenes
    "foto_sin_vista": ("Tu servicio de IA no ve imágenes: no puedo mirar ventanas.",
                       "El teu servei d'IA no veu imatges: no puc mirar finestres.",
                       "Your AI service can't see images: I can't look at windows."),
    "foto_no": ("A esa ventana no le hago fotos.", "A aquesta finestra no li faig fotos.", "I don't take photos of that window."),
    "foto_terminal": ("De una terminal no hago fotos: puede haber claves a la vista.",
                      "D'un terminal no en faig fotos: hi pot haver claus a la vista.",
                      "I don't take photos of a terminal: there may be keys in view."),
    "foto_delante": ("Pon delante la ventana de {nombre} y vuelve a pedírmelo.",
                     "Posa al davant la finestra de {nombre} i torna-m'ho a demanar.",
                     "Bring the {nombre} window to the front and ask me again."),
    "foto_donde": ("No sé dónde está esa ventana en tu pantalla: no puedo mirarla.",
                   "No sé on és aquesta finestra a la teva pantalla: no la puc mirar.",
                   "I don't know where that window is on your screen: I can't look at it."),
    "foto_pantalla": ("Ahora tu pantalla se usa para otra cosa: no hago fotos.",
                      "Ara la teva pantalla es fa servir per a una altra cosa: no faig fotos.",
                      "Your screen is being used for something else right now: I won't take photos."),
    "foto_privada": ("Esa ventana tiene una contraseña o algo privado: no le hago fotos.",
                     "Aquesta finestra té una contrasenya o alguna cosa privada: no li faig fotos.",
                     "That window has a password or something private: I won't take a photo of it."),
    "foto_grande": ("Esa ventana tiene demasiadas cosas para comprobarla entera: no le hago fotos.",
                    "Aquesta finestra té massa coses per comprovar-la sencera: no li faig fotos.",
                    "That window has too many things to check it all: I won't take a photo of it."),
    "foto_encima": ("Hay otra ventana encima: no hago la foto.", "Hi ha una altra finestra a sobre: no faig la foto.",
                    "Another window is on top of it: I won't take the photo."),
    "foto_fallo": ("No he podido hacer la foto.", "No he pogut fer la foto.", "I couldn't take the photo."),
    "foto_se_ve": ("En esa ventana se ve algo privado: no le hago fotos.",
                   "En aquesta finestra es veu alguna cosa privada: no li faig fotos.",
                   "Something private shows in that window: I won't take a photo of it."),
    "foto_pesada": ("La foto sale demasiado grande: no la mando.", "La foto surt massa gran: no l'envio.",
                    "The photo is too big: I won't send it."),
    "foto_hecha": ("He hecho una foto de la ventana de {nombre}.", "He fet una foto de la finestra de {nombre}.",
                   "I took a photo of the {nombre} window."),
    "d_mirar": ("Mirar la ventana de {nombre}", "Mirar la finestra de {nombre}", "Look at the {nombre} window"),
    "marcas_cambiadas": ("La ventana ha cambiado: no he pulsado nada.", "La finestra ha canviat: no he premut res.",
                         "The window has changed: I pressed nothing."),
    # (vista en Wayland) la foto de UNA ventana la da el cuadro del sistema «compartir ventana» (CONTRATO-VISTA-WAYLAND)
    "w_antes_cuadro": ("Ahora el sistema te preguntará qué ventana compartir: elige «{nombre}».",
                       "Ara el sistema et preguntarà quina finestra vols compartir: tria «{nombre}».",
                       "The system will now ask you which window to share: choose «{nombre}»."),
    "w_aviso_cuadro": ("Después, el sistema te preguntará qué ventana compartir: elige «{nombre}».",
                       "Després, el sistema et preguntarà quina finestra vols compartir: tria «{nombre}».",
                       "Then the system will ask you which window to share: choose «{nombre}»."),
    "w_minimizada": ("La ventana de {nombre} está minimizada: ábrela y vuelve a pedírmelo.",
                     "La finestra de {nombre} està minimitzada: obre-la i torna-m'ho a demanar.",
                     "The {nombre} window is minimised: open it and ask me again."),
    "w_dijo_no": ("No has compartido ninguna ventana: no hay foto.", "No has compartit cap finestra: no hi ha foto.",
                  "You didn't share any window: there's no photo."),
    "w_dijo_no_antes": ("Antes has dicho que no a compartir esa ventana: en esta tarea no te lo vuelvo a preguntar.",
                        "Abans has dit que no a compartir aquesta finestra: en aquesta tasca no t'ho tornaré a preguntar.",
                        "You said no to sharing that window earlier: I won't ask again in this task."),
    "w_tope_cuadro": ("No has elegido ninguna ventana a tiempo: no hay foto.", "No has triat cap finestra a temps: no hi ha foto.",
                      "You didn't choose a window in time: there's no photo."),
    "w_otra_ventana": ("Has elegido otra ventana, no la de {nombre}: no le hago la foto. Si quieres, vuelve a pedírmelo y "
                       "elige «{nombre}».",
                       "Has triat una altra finestra, no la de {nombre}: no li faig la foto. Si vols, torna-m'ho a demanar i "
                       "tria «{nombre}».",
                       "You chose a different window, not the {nombre} one: I won't take the photo. If you like, ask me "
                       "again and choose «{nombre}»."),
    "w_tope_dos": ("No has elegido ninguna ventana dos veces: en esta tarea no te lo vuelvo a preguntar.",
                   "No has triat cap finestra dues vegades: en aquesta tasca no t'ho tornaré a preguntar.",
                   "You didn't choose a window twice: I won't ask again in this task."),
    "w_otra_dos": ("Ya has elegido otra ventana dos veces: en esta tarea no lo intento más.",
                   "Ja has triat una altra finestra dues vegades: en aquesta tasca no ho intento més.",
                   "You've chosen a different window twice: I won't try again in this task."),
    "w_sin_comprobar": ("No puedo comprobar que la ventana que has elegido es la de {nombre}: no le hago la foto.",
                        "No puc comprovar que la finestra que has triat és la de {nombre}: no li faig la foto.",
                        "I can't check that the window you chose is the {nombre} one: I won't take the photo."),
    "w_cerrada": ("Se ha dejado de compartir la ventana: no hay foto.", "S'ha deixat de compartir la finestra: no hi ha foto.",
                  "The window stopped being shared: there's no photo."),
    "w_no_es_ventana": ("El sistema no me ha dado una ventana sola: no hago la foto.",
                        "El sistema no m'ha donat una finestra sola: no faig la foto.",
                        "The system didn't give me a single window: I won't take the photo."),
    "w_ocupado": ("Ya estoy mirando otra ventana: espera un momento y vuelve a pedírmelo.",
                  "Ja estic mirant una altra finestra: espera un moment i torna-m'ho a demanar.",
                  "I'm already looking at another window: wait a moment and ask me again."),
    "w_sin_lector": ("No he podido leer la imagen para comprobarla: no la mando.",
                     "No he pogut llegir la imatge per comprovar-la: no l'envio.",
                     "I couldn't read the image to check it: I won't send it."),
    "w_sin_clic": ("Esa marca se ve en la foto, pero en tu escritorio no puedo pulsarla: hazlo tú.",
                   "Aquesta marca es veu a la foto, però al teu escriptori no la puc prémer: fes-ho tu.",
                   "That mark shows in the photo, but on your desktop I can't press it: please do it yourself."),
    "pulsar_icono": ("Pulsar el icono {n} de la ventana de {app}. No tiene nombre: no sé seguro qué hace.",
                     "Prémer la icona {n} de la finestra de {app}. No té nom: no sé segur què fa.",
                     "Press icon {n} in the {app} window. It has no name: I'm not sure what it does."),
    "r_icono": ("no tiene nombre: no sé seguro qué hace.", "no té nom: no sé segur què fa.",
                "it has no name: I'm not sure what it does."),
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

# ---------------------------------------------------------------- contraseñas y secretos (ver `reglas` en el README de
# la pieza: aquí, en una línea cada una). En GTK 4 un campo oculto («Gtk.Entry» con `set_visibility(False)`) sale con el
# papel «text», igual que uno normal, y su texto llega EN CLARO (medido): el árbol no lo distingue. Por eso hay capas:
#   1. papel «password text» (GTK 3, Qt…);
#   2. NOMBRE del campo (o su descripción) con una palabra de contraseña o secreto (palabras enteras, es/ca/en);
#   3. CONTEXTO: un campo editable de UNA línea cuyas etiquetas de al lado (las dos de antes y la de después, las de su
#      relación «labelled-by», también un nivel más arriba) dicen una palabra de contraseña (las de la capa 2), o que
#      está en un CUADRO (o, si el campo no tiene nombre, en una ventana) cuyo título habla además de desbloquear,
#      autenticar, iniciar sesión, credenciales… (los NOMBRES DE BOTONES no cuentan: «Abrir ventana con clave» no
#      convierte en secreto el campo «Nombre» de al lado; «clave primaria», «clave foránea»… de bases de datos, tampoco);
#   4. el VALOR (`valor_secreto`): lo que parece un secreto sale tapado, en campos, textos, títulos y opciones. En un
#      campo SIN NOMBRE (lo peor de GTK 4) se tapa además lo dudoso (`_valor_dudoso`), y un texto justo después de una
#      etiqueta «Contraseña» también.
# Con 1-3 la ventana entera ni se lee ni se toca (lo escribe el alumno). Con 4 el valor sale tapado.
# LÍMITE (de diseño, no se puede saber del árbol): un campo oculto de GTK 4 con un nombre neutro («Valor»), sin etiquetas
# ni título que hablen de contraseñas y con una contraseña corriente sin símbolos («Barcelona2024») NO se reconoce.
# Si la lectura se corta por un tope, se hace otra pasada solo en busca de campos de contraseña (`_barrido_claves`); si
# tampoco se puede mirar entera, en esa ventana no se usa el teclado.
_NOMBRE_CONTRASENA = _R(
    r"contrasen(?:a|as|ya|yes)", r"passwords?", "passwd", "pwd", r"pass ?phrases?", r"pass ?codes?",
    "pass", "pw", "psw", "passwort", "kennwort", "mot de passe", "senha", "psk", r"pre[- ]?shared keys?",
    r"(?:clave|clau) (?:pre)?compartida", r"frases? de (?:seguridad|seguretat)",
    r"frases? (?:de paso|de contrasena|de pas|secreta|semilla|de recuperacion|de recuperacio)", r"(?:seed|recovery) phrase",
    "pin", "pins", "pin code", r"codigo pin", r"codi pin", "nip",
    "clave", "claves", "clau", "claus", "llave privada", "llave secreta", r"llave (?:de |d')?(?:api|acceso|acces)",
    r"codigos? (?:de )?(?:verificacion|seguridad|acceso|autenticacion|confirmacion|un solo uso|2fa)",
    r"codis? (?:de )?(?:verificacio|seguretat|acces|autenticacio|confirmacio|un sol us)", r"codi d'?acces",
    r"(?:verification|security|access|authentication|confirmation|one[- ]time|2fa|otp) codes?",
    "otp", "2fa", "totp", "mfa", "cvv", "cvv2", "cvc", "cvc2", "csc",
    "secreto", "secreta", "secretos", "secret", "secrets", "token", "tokens",
    r"api ?keys?", r"(?:secret|private|access|encryption|license|licence|product|wifi|wi-fi|wpa|wpa2|network|security) keys?")
_SOLO_LLAVE = re.compile(r"^(?:key|keys|llave|keyphrase|passkey)\W*$")       # un campo que se llama solo «Key» o «Llave»
_CONTEXTO_CONTRASENA = _R(
    r"contrasen(?:a|as|ya|yes)", r"passwords?", "passwd", r"pass ?phrases?", "passcode", "pin", "clave", "claves", "clau",
    "claus", r"desbloque\w*", r"unlock\w*", r"autentic\w*", r"authenticat\w*",
    r"inici(?:ar|a|e|eu) (?:la |una )?(?:sesion|sessio)", r"entr(?:ar|a) (?:a|en) (?:la |tu )?cuenta", "sign ?in", "log ?in",
    "login", "logon", r"credencial\w*", r"credentials?", "sudo", "token", "secreto", "secret", "otp", "2fa", "mfa",
    r"two[- ]factor", "dos pasos", "doble factor", "dos factors", r"codigo de (?:verificacion|seguridad|acceso)",
    r"codi de (?:verificacio|seguretat|acces)", r"(?:verification|security) code", "llavero", "keyring", "clauer")
# «clave» de bases de datos (MER, SQL): se quita antes de buscar palabras de contraseña
_CLAVE_BD = _R(r"(?:clave|claves|clau|claus|llave|llaves) (?:primari[ao]s?|forane[ao]s?|foran[ae]s?|ajen[ao]s?|"
               r"alien[ae]s?|extern[ao]s?|candidat[ao]s?|alternativ[ao]s?|compuest[ao]s?|unic[ao]s?|principal(?:es|s)?|"
               r"secundari[ao]s?)",
               r"(?:primary|foreign|unique|composite|candidate|alternate|surrogate|partition|sort) keys?")
_MASCARA = frozenset("●•*·∙◦⁎∗✱⚫⬤○")      # lo que enseña un campo oculto en vez de las letras
_SEPARADORES = re.compile(r"[._\-/\\:@+,()\[\]{}]+")
_SIMBOLOS = frozenset("!#$%&*=?^~|<>;'\"`¡¿€£§")
_SIMBOLO_DENTRO = re.compile(r"[^\W_][" + re.escape("".join(sorted(_SIMBOLOS))) + r"]+[^\W_]")
_EXTENSIONES = ("pdf|odt|ods|odp|odg|doc|docx|xls|xlsx|ppt|pptx|txt|md|csv|rtf|epub|jpg|jpeg|png|gif|svg|webp|bmp|zip|tar|"
                "gz|tgz|bz2|xz|7z|rar|iso|img|vdi|vmdk|vhd|vhdx|qcow2|ova|ovf|sh|py|c|h|cpp|java|js|ts|html|htm|css|json|"
                "xml|yml|yaml|conf|cfg|ini|log|sql|pkt|deb|rpm|exe|msi|mp3|mp4|mkv|avi|wav|ogg")
# contraseñas de las más usadas (en minúsculas y sin acentos), solas o con cifras y símbolos detrás
_COMUNES = re.compile(r"^(?:p[a@4]ss(?:w[o0]rd|wd|word|wort)?|contrasen(?:a|ya)|qwerty(?:uiop)?|asdf(?:gh|ghjkl)?|letmein|"
                      r"welcome|iloveyou|changeme|trustno1|secret[o]?|abc123|abcd1234|1q2w3e(?:4r)?|zaq12wsx)[\W_\d]{0,6}$")
_ORDINARIOS = tuple(re.compile(p, re.I) for p in (
    rf"^[^\s/\\!#$%&*=?^~|<>;'\"`]+\.(?:{_EXTENSIONES})$",                  # un nombre de archivo («Practica1b.pdf»)
    r"^(?:[a-z0-9-]+\.)+[a-z]{2,}(?::\d{1,5})?(?:/\S*)?$",                  # un dominio («www.ejemplo.com/ruta?x=1»)
    r"^\d{1,3}(?:\.\d{1,3}){3}(?:/\d{1,2}|:\d{1,5})?$",                     # una IP (con máscara o puerto)
    r"^[0-9a-f]{0,4}(?::[0-9a-f]{0,4}){2,7}(?:/\d{1,3})?$",                 # una IPv6 o una MAC
    r"^[a-z][a-z0-9+.-]{1,15}://\S+$",                                     # una dirección web
    r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$",                                      # un correo
    r"^(?:/|~/|\./|\.\./|[a-z]:\\)",                                       # una ruta
    r"^[+-]?[\d.,']+$",                                                    # un número
    r"^\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}(?:[ t]\d{1,2}:\d{2}(?::\d{2})?)?$",   # una fecha
    r"^\d{1,2}:\d{2}(?::\d{2})?$",                                         # una hora
    r"^v?\d+(?:\.\d+)+[a-z0-9.-]*$",                                       # una versión
    r"^\$\{?[A-Z_][A-Z0-9_]*\}?(?:/\S*)?$"))                                # una variable ($HOME/…)


def _ordinario(s):
    return any(rx.match(s) for rx in _ORDINARIOS)


def _ristra_secreta(s):
    """¿Una ristra sin espacios que parece una contraseña o una clave? Criterio ESTRICTO (para no tapar lo corriente):
    de 8 letras o más, sin espacios, que no sea una IP, MAC, ruta, web, dominio, correo, número, fecha, hora, versión ni
    nombre de archivo; y que algún trozo (separando por . _ - / : @ + , y paréntesis) lleve un símbolo ($ ! # % & * = ?…)
    junto a letras Y cifras («S3creto!2026», «verano!2023»), o un símbolo metido entre letras o cifras («pa$$word»).
    Así NO se tapa «Windows11Pro», «Servidor2019R2», «enp0s8.100», «DESKTOP-AB12CD3», «Practica1b.pdf», «Gracias!!»,
    «ubuntu2204», «pc-aula-03» ni un UUID (sin símbolos no se distingue un nombre de una contraseña)."""
    if len(s) < 8 or len(s) > 300 or re.search(r"\s", s) or _ordinario(s):
        return False
    for p in _SEPARADORES.split(s):
        if len(p) < 3:
            continue
        if not any(c in _SIMBOLOS for c in p):
            continue
        if (any(c.isalpha() for c in p) and any(c.isdigit() for c in p)) or _SIMBOLO_DENTRO.search(p):
            return True
    return False


def _palabra_secreta(t):
    """¿Un trozo (una palabra de un texto o un título, o un valor entero) parece un secreto? Bolitas o asteriscos, una
    contraseña dicha, una tarjeta, un IBAN o un documento de identidad (`texto_privado`), una clave de API o una ristra
    secreta (`_ristra_secreta`)."""
    import peligro
    t = str(t or "").strip()
    if not t:
        return False
    if all(c in _MASCARA or c.isspace() for c in t):
        return True
    return texto_privado(t) or bool(peligro.clave_api(t)) or _ristra_secreta(t)


def valor_secreto(valor):
    """¿El VALOR ENTERO de un campo parece un secreto? Entonces no se enseña nunca (sale tapado) y no se escribe. Lo de
    `_palabra_secreta` y además una de las contraseñas más usadas, sola («Password1», «qwerty», «letmein123»…; en un
    texto, la palabra «contraseña» no se tapa)."""
    t = str(valor or "").strip()
    if _palabra_secreta(t):
        return True
    return bool(t) and not re.search(r"\s", t) and 6 <= len(t) <= 64 and bool(_COMUNES.match(_plegar(t)))


def _valor_dudoso(valor):
    """Lo que se tapa además en un campo SIN NOMBRE (ni descripción ni etiqueta propia): como no se sabe para qué es, una
    sola palabra de 6 letras o más con alguna letra y con cifras o símbolos, o de 8 o más, que no sea algo corriente (IP,
    ruta, web, correo, número, fecha, versión, nombre de archivo…): «Madrid2024», «Hola1234», «qwertyuiop»."""
    t = str(valor or "").strip()
    if valor_secreto(t):
        return True
    if not t or re.search(r"\s", t) or not 6 <= len(t) <= 128 or _ordinario(t):
        return False
    return any(c.isalpha() for c in t) and (len(t) >= 8 or any(c.isdigit() or c in _SIMBOLOS for c in t))


def _quitar_privados(s):
    """El texto con cada IBAN, DNI/NIE o tarjeta (con su dígito de control) cambiado por «[tapado]»."""
    def tarjeta(m):
        d = re.sub(r"\D", "", m.group(0))
        return "[tapado]" if 13 <= len(d) <= 19 and _luhn(d) else m.group(0)
    s = re.sub(_TEXTO_IBAN.pattern, "[tapado]", s, flags=re.I)
    s = _TEXTO_DNI.sub("[tapado]", s)
    return _TEXTO_TARJETA.sub(tarjeta, s)


def _tapar(texto):
    """Un nombre, texto, título u opción para enseñar: sin contraseñas dichas ni claves de API, sin IBAN, DNI ni
    tarjetas, y con cada palabra que parece un secreto (`_palabra_secreta`, sin la lista de las más usadas: «Escribe
    la contraseña» se enseña tal cual) cambiada por «[tapado]» (un documento puede llamarse como su contraseña; una
    etiqueta puede enseñar la que se acaba de generar)."""
    s = _sin_secretos(texto)
    if not s.strip():
        return s
    s = _quitar_privados(s)
    return "".join("[tapado]" if p.strip() and _palabra_secreta(p) else p for p in re.split(r"(\s+)", s))


_titulo_visible = _tapar


def _sin_secretos(texto):
    """Un nombre o texto leído sin contraseñas dichas («la clave es X») ni claves de API (lo de `pc_base.obs`, pero
    ANTES de buscar o comparar: así ni «buscar» ni «esperar» sirven para adivinar un secreto letra a letra)."""
    import peligro
    s = str(texto or "")
    return peligro.quitar_contrasenas(peligro.quitar_claves(s)) if s.strip() else s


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


def nombre_de_contrasena(nombre):
    """¿Ese nombre (de un campo) es de contraseña o de secreto? (palabras enteras: «Clave» sí, «Clavel» no)."""
    n = _CLAVE_BD.sub(" ", _plegar(nombre)).strip()
    return bool(n) and bool(_NOMBRE_CONTRASENA.search(n) or _SOLO_LLAVE.match(n))


def campo_contrasena(papel, nombre, editable, descripcion=""):
    """¿Ese elemento es (o parece) un campo de contraseña? Por su papel o por su nombre o descripción (capas 1 y 2; la
    3, el contexto, la mira `recorrer`, que ve las etiquetas de al lado)."""
    return papel == "password text" or (bool(editable) and (nombre_de_contrasena(nombre) or nombre_de_contrasena(descripcion)))


_PAPELES_ETIQUETA = frozenset(("label", "static", "static text", "heading", "caption", "paragraph", "description term",
                               "title bar"))


def _texto_corto(nodo):
    n = nodo.nombre()
    if not n.strip() and "Text" in nodo.interfaces():
        n = nodo.texto(0, 120)
    return n


def _etiquetas_vecinas(nodo, linaje, solo_antes=False):
    """Los textos de las etiquetas de al lado de un elemento: las de su relación «labelled-by» y las hermanas (las dos de
    antes y la de después; con `solo_antes`, solo las dos de antes), también un nivel más arriba si va en una cajita
    propia. `linaje`: [(padre, índice del hijo), (abuelo, índice del padre)]."""
    textos = [] if solo_antes else [_texto_corto(t) for t in (nodo.etiquetas() or [])[:3]]
    for k, (padre, idx) in enumerate(linaje[:2]):
        if padre is None or (k == 1 and linaje[0][0].n_hijos() > 2):     # (un nivel más arriba, solo si el elemento
            break                                                        # va metido en una cajita propia)
        n = padre.n_hijos()
        for j in range(max(0, idx - 2), min(n, idx if solo_antes else idx + 2)):
            if j == idx:
                continue
            c = padre.hijo(j)
            if c is not None and c.papel() in _PAPELES_ETIQUETA:
                textos.append(_texto_corto(c))
    return textos


def _habla_de_clave(textos, amplio):
    """¿Esos textos dicen una palabra de contraseña (las de la capa 2)? Con `amplio` (títulos de cuadros), también
    desbloquear, autenticar, iniciar sesión, credenciales, llavero… Sin las «claves» de bases de datos."""
    n = _CLAVE_BD.sub(" ", _plegar(" · ".join(t for t in textos if t)))
    return bool(_NOMBRE_CONTRASENA.search(n) or (amplio and _CONTEXTO_CONTRASENA.search(n)))


def _contexto_de_clave(nodo, linaje, titulos, sin_nombre=True, raiz_dialogo=True):
    """Capa 3: ¿las etiquetas de al lado de este campo dicen una palabra de contraseña, o el título del cuadro en el que
    está habla de contraseñas, desbloquear, iniciar sesión…? `titulos`: el de la ventana y los de sus cuadros. El título
    de una ventana NORMAL (no un cuadro) solo cuenta si el campo no tiene nombre: suele ser el del documento o la página
    («Cómo cambiar la contraseña - Navegador») y si no, la barra de direcciones o de buscar se tomaría por una clave."""
    tits = list(titulos[1:]) + ([titulos[0]] if titulos and (raiz_dialogo or sin_nombre) else [])
    return _habla_de_clave(tits, True) or _habla_de_clave(_etiquetas_vecinas(nodo, linaje), False)


def _sin_nombre(nodo, nombre, desc):
    """¿Un campo sin nombre, sin descripción y sin etiqueta propia («labelled-by»)? (no se sabe para qué es)"""
    return not str(nombre or "").strip() and not str(desc or "").strip() and \
        not any(_texto_corto(t).strip() for t in (nodo.etiquetas() or [])[:3])


def _clave_por_campo(nodo, papel, nombre, desc, una_linea, sin_nombre, linaje, titulos, raiz_dialogo):
    """Capas 1-3 para un elemento editable: ¿es (o parece) un campo de contraseña?"""
    return campo_contrasena(papel, nombre, True, desc) or \
        (una_linea and _contexto_de_clave(nodo, linaje, titulos, sin_nombre, raiz_dialogo))


def _editable(papel, est, interfaces):
    return "EditableText" in interfaces and ("editable" in est or papel in ("entry", "password text"))


def _es_clave(nodo, papel, est, linaje, titulos, raiz_dialogo):
    """Capas 1-3 para cualquier nodo (lo usan el barrido y el teclado)."""
    if papel == "password text":
        return True
    interfaces = nodo.interfaces()
    if not (_editable(papel, est, interfaces) or papel == "entry"):
        return False
    nombre = _nombre_de(nodo, papel, interfaces)
    desc = nodo.descripcion()
    return _clave_por_campo(nodo, papel, nombre, desc, "multi-line" not in est, _sin_nombre(nodo, nombre, desc), linaje,
                            titulos, raiz_dialogo)


def _tras_etiqueta_de_clave(texto, nodo, linaje, estricto=False):
    """¿Un texto (o botón) que va justo DESPUÉS de una etiqueta «Contraseña», «Clave generada:»… y parece su valor? (una
    palabra suelta, o algo dudoso; no otra etiqueta como «Usuario:»). Con `estricto` (botones, desplegables), solo si es
    dudoso: «Mostrar» o «Copiar» al lado de «Contraseña» no se tapan."""
    t = str(texto or "").strip()
    if not t or t.endswith(":") or nombre_de_contrasena(t) or not linaje:
        return False
    if (estricto or re.search(r"\s", t)) and not _valor_dudoso(t):
        return False
    return _habla_de_clave(_etiquetas_vecinas(nodo, linaje, solo_antes=True), False)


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

    def descripcion(self):
        return self._q(lambda: self.a.get_description() or "", "")

    def etiquetas(self):
        """Los elementos de su relación «labelled-by» (su etiqueta; en GTK 4 a veces un panel sin nombre)."""
        def f():
            out = []
            for r in list(self.a.get_relation_set() or [])[:8]:
                if r.get_relation_type() == self.A.RelationType.LABELLED_BY:
                    for i in range(min(int(r.get_n_targets()), 3)):
                        t = r.get_target(i)
                        if t is not None:
                            out.append(_NodoReal(t, self.A))
            return out
        return self._q(f, [])

    def seleccionados(self):
        """Los hijos elegidos de un elemento con la interfaz Selection (en un desplegable de GTK 3: la opción puesta)."""
        def f():
            n = min(int(self.A.Selection.get_n_selected_children(self.a)), 3)
            hijos = (self.A.Selection.get_selected_child(self.a, i) for i in range(n))
            return [_NodoReal(c, self.A) for c in hijos if c is not None]
        return self._q(f, [])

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

    # -- (vista) las tres puertas de «mirar». La foto entera de la pantalla no sale de aquí: se recorta al momento
    # (`_recortar`, sin margen) y se tira; fuera solo va el recorte de ESA ventana.
    def _recorte(self, caja):
        B.cerrojo("la pantalla")
        import host
        ESCRITORIO.apuntar_sesion(host)
        s = host.session()                      # (enciende ai.NO_IMAGES mientras dure)
        img = s.frame()
        try:
            return _recortar(img, s.monitor, caja)
        finally:
            img.close()
            del img

    def foto(self, caja):
        """{"png", "caja", "textos": [{text,x,y,w,h}], "iconos": [(x,y,w,h)]} de la ventana que ocupa `caja` (en
        coordenadas de la pantalla), o None si no cabe entera en el monitor o la escala no es 1. (No probado aquí.)"""
        B.cerrojo("la pantalla")
        import ocr
        rec = self._recorte(caja)
        if rec is None:
            return None
        x, y = int(caja[0]), int(caja[1])
        try:
            buf = io.BytesIO()
            rec.save(buf, "PNG", compress_level=1)
            png = buf.getvalue()
            buf.close()
            leidos = ocr.read(png)
            textos = [{"text": str(c["text"]), "x": int(c["x"]) + x, "y": int(c["y"]) + y, "w": int(c["w"]),
                       "h": int(c["h"])} for c in leidos]
            iconos = [(ix + x, iy + y, iw, ih) for ix, iy, iw, ih in _iconos(rec, leidos)]
        finally:
            rec.close()
        return {"png": png, "caja": tuple(int(c) for c in caja), "textos": textos, "iconos": iconos}

    def encima(self, v):
        """Los ids de las ventanas que tapan algo de `v`, [] si ninguna, None si no se sabe (Wayland o sin las
        herramientas de X11). En X11: el orden de apilado de `xprop` y el sitio de cada ventana de `wmctrl -lpG`."""
        B.cerrojo("el escritorio")
        caja = v["nodo"].caja()
        if not caja or B.capacidades("es")["sesion"] != "x11" or not B.programa("xprop") or not B.programa("wmctrl"):
            return None
        pila = B.ejecutar(["xprop", "-root", "_NET_CLIENT_LIST_STACKING"], 5, escritorio=True)
        lista = B.ejecutar(["wmctrl", "-lpG"], 5, escritorio=True)
        if not pila["ok"] or not lista["ok"]:
            return None
        return _encima_de(pila["salida"], lista["salida"], v["pid"], caja)

    def huella_vista(self, caja):
        """La huella (`_ahash`, 256 bits) de lo que se ve AHORA en `caja`, o None. Nunca devuelve la imagen."""
        rec = self._recorte(caja)
        if rec is None:
            return None
        try:
            return _ahash(rec)
        finally:
            rec.close()


def _recortar(img, monitor, caja):
    """El trozo EXACTO de `img` (un fotograma del monitor `monitor` = {"x","y","scale"}) que ocupa `caja` (x, y, w, h en
    coordenadas de la pantalla): sin margen, ni un píxel de alrededor. None si la caja no cabe ENTERA en el monitor,
    mide menos de 20 px de lado o la escala del monitor no es 1 (entonces no se sabe qué píxel es cuál)."""
    try:
        if abs(float(monitor.get("scale") or 1) - 1) > 0.01:
            return None
        x, y, w, h = (int(c) for c in caja)
        x0, y0 = x - int(monitor.get("x") or 0), y - int(monitor.get("y") or 0)
    except (TypeError, ValueError, AttributeError):
        return None
    if w < 20 or h < 20 or x0 < 0 or y0 < 0 or x0 + w > img.size[0] or y0 + h > img.size[1]:
        return None
    return img.crop((x0, y0, x0 + w, y0 + h))


def _ahash(img):
    """La huella de una imagen: en grises a 16×16, un bit 1 por cada píxel que pasa de la media (256 bits). Dos fotos
    de la misma ventana sin cambios difieren en muy pocos bits."""
    from PIL import Image
    g = img.convert("L").resize((16, 16), Image.BILINEAR)
    px = list(g.getdata())
    g.close()
    media = sum(px) / len(px)
    n = 0
    for p in px:
        n = (n << 1) | (1 if p > media else 0)
    return n


def _bits_distintos(a, b):
    return bin(int(a) ^ int(b)).count("1")


def _iconos(img, textos=()):
    """Cajas que parecen iconos (de 10 a 72 px, casi cuadradas) en `img`, en sus coordenadas, sin las que caen sobre
    un texto leído. Con OpenCV si está; si no, ninguna."""
    try:
        import cv2
        import numpy as np
    except Exception:  # noqa: BLE001  (sin OpenCV no hay iconos: solo accesibilidad y textos)
        return []
    gris = np.asarray(img.convert("L"))
    bordes = cv2.Canny(gris, 60, 160)
    bordes = cv2.dilate(bordes, np.ones((3, 3), np.uint8))
    contornos, _ = cv2.findContours(bordes, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for c in contornos:
        x, y, w, h = (int(v) for v in cv2.boundingRect(c))
        if not (10 <= w <= 72 and 10 <= h <= 72) or max(w, h) > 2 * min(w, h):
            continue
        caja = (x, y, w, h)
        if any(_solape(caja, (t["x"], t["y"], t["w"], t["h"])) >= 0.3 for t in textos):
            continue
        out.append(caja)
    return sorted(out, key=lambda c: (c[1], c[0]))[:60]


def _solape(a, b):
    """Qué parte de la caja `a` (0 a 1) queda dentro de la caja `b`."""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0, min(ay + ah, by + bh) - max(ay, by))
    return (ix * iy) / float(aw * ah) if aw > 0 and ah > 0 else 0.0


_MARGEN_X11 = 4                  # px que la caja de accesibilidad puede salirse de la ventana de X11 (bordes)


def _encima_de(pila, lista, pid, caja):
    """(pura) Con la salida de `xprop -root _NET_CLIENT_LIST_STACKING` (de abajo arriba) y la de `wmctrl -lpG`
    («id escritorio pid x y w h equipo título»): los ids de las ventanas que están más arriba que la de `pid` que
    ocupa `caja` y se cruzan con ella. None si no se encuentra esa ventana."""
    orden = [int(t, 16) for t in re.findall(r"0x[0-9a-fA-F]+", pila.split("#", 1)[-1])]
    sitio = {}
    for ln in lista.splitlines():
        p = ln.split(None, 8)
        if len(p) < 7:
            continue
        try:
            sitio[int(p[0], 16)] = (int(p[2]), (int(p[3]), int(p[4]), int(p[5]), int(p[6])))
        except ValueError:
            continue
    # La ventana de X11 tiene que CONTENER la caja de accesibilidad (que es la que se recorta), con un margen de
    # _MARGEN_X11 px: si la caja de accesibilidad es más grande que la ventana de verdad, el recorte cogería lo que
    # hay detrás, así que entonces no se sabe (None).
    m = _MARGEN_X11
    x, y, w_, h_ = (int(c) for c in caja)
    suyas = [(_solape(g, (x, y, w_, h_)), w) for w, (q, g) in sitio.items() if q == int(pid) and w in orden
             and g[0] - m <= x and g[1] - m <= y and x + w_ <= g[0] + g[2] + m and y + h_ <= g[1] + g[3] + m]
    if not suyas:
        return None
    propia = max(suyas)[1]
    arriba = orden[orden.index(propia) + 1:]
    return [hex(w) for w in arriba if w in sitio and w != propia
            and _solape(sitio[w][1], tuple(caja)) > 0 and sitio[w][1][2] > 0 and sitio[w][1][3] > 0]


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


def pantalla_ajena():
    """(vista) ¿Otra parte de la app está compartiendo la pantalla de este ordenador (una práctica con `host.py`)?
    Entonces no hay fotos. Solo mira `sys.modules` (nunca importa `host` ni toca nada)."""
    h = sys.modules.get("host")
    return bool(h is not None and getattr(h, "_session", None) is not None
                and not getattr(ESCRITORIO, "_sesion_nuestra", False))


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
            # (vista en Wayland) "w_no": ventanas con un «No» en el cuadro del sistema; "w_otra": veces «otra ventana»;
            # "w_tope": veces que el cuadro se quedó sin respuesta
            e = _TAREAS[clave] = {"refs": ctx.refs, "n": 0, "propias": set(), "w_no": set(), "w_otra": {},
                                  "w_tope": {}}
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


_CERRAR_N = frozenset(("cerrar", "close", "tancar", "tanca", "cerrar ventana", "close window", "tanca la finestra",
                       "tancar la finestra", "cerrar la ventana"))
# (el nombre ENTERO: «Restaurar» o «Minimizar la ventana» son de la barra; «Restaurar…» o «Restaurar copia», no)
_BARRA_VECINOS = re.compile(r"(?:minimi[zs]\w*|maximi[zs]\w*|minimitz\w*|maximitz\w*|desmaximi\w*|unmaximi[zs]\w*|"
                            r"restaur(?:ar|a|e)|restore(?: down)?)(?: (?:la )?(?:ventana|window|finestra))?")
_BARRA_DESC = _R(r"(?:cerrar|close|tancar|tanca) (?:la )?(?:ventana|window|finestra)")
_CHECKABLES = frozenset(("check box", "check menu item", "toggle button", "switch", "toggle", "radio button",
                         "radio menu item"))


def _botones_de_barra(nodo):
    """¿Los hijos de `nodo` son los botones de una barra de título (Cerrar junto a Minimizar o Maximizar)? Solo se mira
    en cajas pequeñas (2 a 6 hijos)."""
    n = nodo.n_hijos()
    if not 2 <= n <= 6:
        return False
    nombres = []
    for i in range(n):
        c = nodo.hijo(i)
        if c is not None and c.papel() == "push button":
            nombres.append(_plegar(c.nombre()))
    return any(x in _CERRAR_N for x in nombres) and any(_BARRA_VECINOS.fullmatch(x) for x in nombres)


def _nombre_es_valor(nodo, nombre):
    """GTK 4 (DropDown): el NOMBRE del desplegable es su VALOR (lo dice el botón o la etiqueta de dentro)."""
    n = _plegar(nombre)
    if not n:
        return False
    pila, vistos = [(nodo, 0)], 0
    while pila and vistos < 30:
        x, d = pila.pop(0)
        vistos += 1
        for i in range(min(x.n_hijos(), 6)):
            c = x.hijo(i)
            if c is None:
                continue
            p = c.papel()
            if p in ("menu", "list box", "list", "window", "scroll pane"):       # (las opciones no cuentan)
                continue
            if p in ("toggle button", "push button", "label") and _plegar(_texto_corto(c)) == n:
                return True
            if d < 5:
                pila.append((c, d + 1))
    return False


_CONTENEDORES = frozenset(("menu", "list", "list box", "window", "panel", "filler", "scroll pane", "tree", "table"))


def _opcion_elegida(nodo):
    """La opción que da la interfaz Selection de un desplegable, o None. Si da el menú o la lista de dentro (no se ha
    podido ver en GTK 3 qué da), la elegida de ahí."""
    if "Selection" not in nodo.interfaces():
        return None
    for s in (nodo.seleccionados() or [])[:1]:
        if s.papel() in _CONTENEDORES:
            return next(iter((s.seleccionados() or [])[:1]), None) if "Selection" in s.interfaces() else None
        return s
    return None


def _valor_desplegable(nodo, nombre, interfaces):
    """(etiqueta, valor) de un desplegable: en GTK 4 su nombre es el valor (y la etiqueta, si la hay de verdad, viene
    por «labelled-by»); en GTK 3 el nombre es la etiqueta y el valor es la opción elegida (interfaz Selection)."""
    if _nombre_es_valor(nodo, nombre):
        etiqueta = ""
        for t in (nodo.etiquetas() or [])[:3]:
            tn = _texto_corto(t).strip()
            if tn and _plegar(tn) != _plegar(nombre):
                etiqueta = tn
                break
        return etiqueta, nombre
    valor = None
    s = _opcion_elegida(nodo)
    if s is not None:
        valor = _nombre_de(s, s.papel(), s.interfaces()) or None
    if valor is not None and _plegar(valor) == _plegar(nombre):
        return "", valor
    return nombre, valor


def _hay_contrasena(raiz, raiz_papel=""):
    """¿Hay en la ventana un campo de contraseña (capas 1-3)? Una pasada entera por la ventana, para los caminos que
    no la recorren toda (la lectura con `zona`, el texto largo, el lector de pantalla, las ventanas nuevas)."""
    return recorrer(raiz, None, raiz_papel=raiz_papel)["contrasena"]


def _barrido_claves(raiz, raiz_papel=""):
    """Cuando la lectura se corta por un tope, otra pasada por la ventana ENTERA solo en busca de campos de contraseña
    (capas 1-3), sin leer textos y con topes más altos. "si" (hay uno), "no" (no hay ninguno) o "incierto" (tampoco se
    ha podido mirar entera: entonces en esa ventana no se usa el teclado)."""
    inicio = ESCRITORIO.reloj()
    raiz_dialogo = (raiz_papel or raiz.papel()) in _DIALOGOS
    pila = [(raiz, 0, (), (raiz.nombre(),))]
    vistos, entero = 0, True
    while pila:
        nodo, prof, linaje, titulos = pila.pop()
        vistos += 1
        if vistos > MAX_NODOS_BARRIDO or ESCRITORIO.reloj() - inicio > TIEMPO_BARRIDO or _cancelado():
            return "incierto"
        papel, est = nodo.papel(), nodo.estados()
        if prof and "showing" not in est:
            continue
        if prof and _es_clave(nodo, papel, est, linaje, titulos, raiz_dialogo):
            return "si"
        if prof and papel in _SIN_BAJAR:
            continue
        n = nodo.n_hijos()
        if prof >= MAX_PROF_BARRIDO or n > MAX_HIJOS_BARRIDO:
            entero = False
            if prof >= MAX_PROF_BARRIDO:
                continue
        tits = titulos + (nodo.nombre(),) if prof and papel in _DIALOGOS else titulos
        for i in range(min(n, MAX_HIJOS_BARRIDO) - 1, -1, -1):
            c = nodo.hijo(i)
            if c is not None:
                pila.append((c, prof + 1, ((nodo, i),) + linaje[:1], tits))
    return "no" if entero else "incierto"


def recorrer(raiz, ctx=None, *, zona=None, buscar="", raiz_papel=""):
    """Recorre UNA ventana (o solo lo de dentro de `zona`, un camino de índices) con topes de nodos, profundidad y
    tiempo, mirando Parar. Devuelve {"items", "contrasena", "terminal", "nodos", "cortado", "parado", "sin_nombre",
    "dialogo", "huella"}. Cada item: {"camino", "papel", "tipo" ("accion"|"campo"|"texto"), "nombre", "valor",
    "marcas", "zona", "grupo", "acciones" [(índice, nombre)], "editable", "seleccion", "largo", "oculto", "activo",
    "enfocable", "marcable", "tapado", "barra"}.
    Si encuentra un campo de contraseña (por papel, por nombre o por contexto), para en seco (`contrasena` = True) y no
    devuelve nada más. Con `zona`, antes mira la ventana ENTERA (un campo de contraseña fuera de la zona también cuenta).
    Los nombres y valores salen ya sin secretos (`_sin_secretos`, `valor_secreto`)."""
    if zona:
        previa = recorrer(raiz, ctx, raiz_papel=raiz_papel)
        if previa["contrasena"] or previa["parado"]:
            return previa
    inicio = ESCRITORIO.reloj()
    base = raiz
    camino0 = ()
    if zona:
        for i in zona:
            base = base.hijo(i) if base is not None else None
        camino0 = tuple(zona)
    res = {"items": [], "contrasena": False, "terminal": False, "nodos": 0, "cortado": False, "parado": False,
           "sin_nombre": 0, "dialogo": "", "huella": "", "incierto": False, "barrido": None, "mudos": []}
    if base is None:
        res["cortado"] = True
        return res
    raiz_dialogo = (raiz_papel or raiz.papel()) in _DIALOGOS
    titulos0 = (raiz.nombre(),)
    # (nodo, camino, profundidad, zona, en diálogo, en menús, linaje [(padre, índice)…], títulos de ventana y cuadros)
    pila = [(base, camino0, 0, "", raiz_dialogo, False, (), titulos0)]
    dfs = 0
    textos_dialogo = []
    ultimo_nombre = None
    while pila:
        nodo, camino, prof, zona_txt, en_dialogo, en_menus, linaje, titulos = pila.pop()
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
        editable = _editable(papel, est, interfaces)
        una_linea = "multi-line" not in est
        nombre = _nombre_de(nodo, papel, interfaces) if not es_raiz or zona else ""
        sin_nombre = False
        if editable or papel in ("entry", "password text"):
            desc = nodo.descripcion()
            sin_nombre = _sin_nombre(nodo, nombre, desc)
            if _clave_por_campo(nodo, papel, nombre, desc, una_linea, sin_nombre, linaje, titulos, raiz_dialogo):
                res.update(contrasena=True, items=[], dialogo="", mudos=[])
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
        tapado = False
        crudo_nombre = nombre
        nombre = _tapar(nombre)
        if not es_raiz:
            if editable or papel == "entry":
                tipo = "campo"
                n_let = nodo.n_letras() if "Text" in interfaces else 0
                crudo = nodo.texto(0, min(n_let, 300)) if n_let else ""
                if crudo and ((valor_secreto(crudo) or (sin_nombre and _valor_dudoso(crudo))) if una_linea
                              else (all(c in _MASCARA or c.isspace() for c in crudo)
                                    or (not re.search(r"\s", crudo.strip()) and valor_secreto(crudo)))):
                    # (varias líneas: tapado entero si solo son bolitas o si todo él es una sola ristra secreta)
                    tapado, valor = True, None
                else:
                    valor = _tapar(crudo[:MAX_VALOR + 1])       # (varias líneas: cada palabra que lo parezca, tapada)
                if n_let > MAX_VALOR and not tapado:
                    largo = n_let
            elif papel in _ACCIONABLES or acciones:
                if papel == "combo box":
                    nombre, valor = _valor_desplegable(nodo, crudo_nombre, interfaces)
                    if valor is not None and _tras_etiqueta_de_clave(valor, nodo, linaje, estricto=True):
                        valor, tapado = "[tapado]", True
                    nombre, valor = _tapar(nombre), (_tapar(valor) if valor is not None else None)
                elif _tras_etiqueta_de_clave(crudo_nombre, nodo, linaje, estricto=True):
                    nombre, tapado = "[tapado]", True
                if nombre.strip() or papel in ("combo box", "slider", "spin button"):
                    tipo = "accion"
                else:
                    res["sin_nombre"] += 1
                    # (vista: un botón sin nombre no sale en la lista, pero en una foto puede ser una marca)
                    res["mudos"].append({"camino": camino, "papel": papel, "acciones": acciones, "grupo": 0 if dentro_dialogo else 1,
                                         "activo": bool(est & {"enabled", "sensitive"}), "enfocable": "focusable" in est,
                                         "barra": zona_txt == "barra de título", "oculto": not visible})
                if papel in ("slider", "spin button") and "Value" in interfaces:
                    v = nodo.valor()
                    if v:
                        valor = f"{v[0]:g}"
            elif papel not in _NUNCA_LISTAR and (papel in _TEXTOS_ROL or "Text" in interfaces):
                texto, crudo_t = nombre, crudo_nombre
                n_let = 0
                if "Text" in interfaces and (not texto.strip() or papel in ("terminal", "document text")):
                    n_let = nodo.n_letras()
                    if n_let:
                        crudo_t = nodo.texto(0, min(n_let, 200))
                        texto = _tapar(crudo_t)
                if texto.strip() and texto.strip() != (ultimo_nombre or "").strip():
                    tipo = "texto"
                    nombre = texto
                    if _tras_etiqueta_de_clave(crudo_t, nodo, linaje):
                        nombre, tapado = "[tapado]", True       # (la contraseña que enseña un generador o unos ajustes)
                    if n_let > LARGO:
                        largo = n_let
        if tipo:
            marcas = []
            marcable = papel in _CHECKABLES or "checkable" in est
            if marcable:
                if "indeterminate" in est:
                    marcas.append("a medias")
                else:
                    marcas.append("marcada" if ("checked" in est or "pressed" in est) else "sin marcar")
            if tipo in ("accion", "campo") and not est & {"enabled", "sensitive"}:
                marcas.append("desactivado")
            if "selected" in est and papel in ("list item", "tree item", "page tab", "table cell"):
                marcas.append("seleccionado")
            if "expanded" in est:
                marcas.append("abierto")
            if tapado:
                marcas.append("tapado: parece un secreto")
            oculto = not visible
            res["items"].append({"camino": camino, "papel": papel, "tipo": tipo, "nombre": nombre, "valor": valor,
                                 "marcas": marcas, "zona": zona_txt, "grupo": 0 if dentro_dialogo else (1 if tipo != "texto" else 2),
                                 "acciones": acciones, "editable": editable or papel == "entry",
                                 "seleccion": "Selection" in interfaces, "largo": largo, "oculto": oculto,
                                 "activo": bool(est & {"enabled", "sensitive"}), "dfs": dfs,
                                 "enfocable": "focusable" in est, "marcable": marcable, "tapado": tapado,
                                 "una_linea": una_linea, "barra": zona_txt == "barra de título"})
            dfs += 1
            ultimo_nombre = nombre
            if dentro_dialogo and tipo == "texto":
                textos_dialogo.append(B._plano(nombre, 200))
        if papel in _SIN_BAJAR and not es_raiz:
            continue
        hijos = nodo.n_hijos()
        if prof >= MAX_PROFUNDIDAD or hijos > MAX_HIJOS:
            res["cortado"] = True               # (lo de más abajo o más allá no se ha mirado: ver el barrido)
            if prof >= MAX_PROFUNDIDAD:
                continue
        zona_h = _zona_hija(papel, nombre or nodo.nombre(), zona_txt) if not es_raiz or zona else zona_txt
        if papel == "title bar" or _botones_de_barra(nodo):
            zona_h = "barra de título"
        menus_h = en_menus or papel == "menu bar"
        titulos_h = titulos + (nodo.nombre(),) if papel in _DIALOGOS and not es_raiz else titulos
        for i in range(min(hijos, MAX_HIJOS) - 1, -1, -1):
            c = nodo.hijo(i)
            if c is not None:
                pila.append((c, camino + (i,), prof + 1, zona_h, dentro_dialogo, menus_h, ((nodo, i),) + linaje[:1],
                             titulos_h))
    if zona:                                    # (la ventana entera ya se ha mirado antes, en `previa`)
        res["barrido"], res["incierto"] = previa.get("barrido"), previa.get("incierto", False)
    elif res["cortado"] and not res["parado"]:
        # (un campo de contraseña puede estar más allá del tope: otra pasada, solo para eso y con topes más altos)
        b = _barrido_claves(raiz, raiz_papel)
        if b == "si":
            res.update(contrasena=True, items=[], dialogo="", mudos=[])
            return res
        res["barrido"], res["incierto"] = b, b == "incierto"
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
                 erefs=[e for e, _ in mostrados], marcas_vista=None)
    return lineas, mostrados, total, siguiente, L, params


def _obs_lectura(ctx, vref, v, lineas, mostrados, total, siguiente, L, cabeza, params, pista=""):
    titulo = f" · {B.marcado(_titulo_visible(v['titulo']), 60)}" if v.get("titulo") else ""   # (lo pone la página o el documento)
    primera = f"{cabeza}VENTANA {vref} · {B.marcado(v['app'], 60)}{titulo} · lectura L{L} · {len(mostrados)} de {total} elementos"
    notas = []
    if siguiente:
        zona = f" zona={params['zona_ref']}" if params.get("zona_ref") else ""
        busc = f" buscar=«{B._plano(params['buscar'], 30)}»" if params.get("buscar") else ""
        notas.append(f"SIGUE: leer ventana={vref}{zona}{busc} desde={siguiente}")
    notas.append("Actúa solo con los números (eN) de ESTA lectura.")
    if pista:
        notas.append(pista)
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
              "nombre": _tapar(str(c["text"])), "valor": None, "marcas": [], "zona": "", "grupo": 1, "acciones": [],
              "editable": False, "seleccion": False, "largo": 0, "oculto": False, "activo": True, "dfs": i,
              "caja": (int(c["x"]), int(c["y"]), int(c["w"]), int(c["h"]))}
             for i, c in enumerate(cajas) if str(c["text"]).strip()]
    return {"items": items, "contrasena": False, "terminal": False, "nodos": len(items), "cortado": False,
            "parado": False, "sin_nombre": 0, "dialogo": "", "huella": huella(items)}


def _volver_a_recorrer(ctx, ventrada, v):
    """La lectura con los mismos parámetros que la última (para comparar la huella antes de actuar)."""
    params = ventrada.get("params") or {}
    if params.get("via") in ("vista", "vista_w"):         # (las marcas de una foto: la accesibilidad, entera)
        return recorrer(v["nodo"], ctx, raiz_papel=v["papel"])
    if params.get("via") == "lector":
        if _hay_contrasena(v["nodo"], v["papel"]):        # (el lector no ve los campos: la accesibilidad, sí)
            return {"items": [], "contrasena": True, "terminal": False, "huella": "", "dialogo": "", "cortado": False,
                    "parado": False, "nodos": 0, "sin_nombre": 0}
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
            if _hay_contrasena(v["nodo"], v["papel"]):
                ctx.refs.olvidar("e", padre=vref)
                return _no_leo_contrasena(ctx, vref, v)
            return _leer_texto_largo(ctx, vref, v, ze, args.get("desde") or 1)
    rec = recorrer(v["nodo"], ctx, zona=zona_camino, buscar=args.get("buscar", ""), raiz_papel=v["papel"])
    if rec["contrasena"]:
        ctx.refs.olvidar("e", padre=vref)
        return _no_leo_contrasena(ctx, vref, v)
    params = {"zona": zona_camino, "buscar": args.get("buscar", ""), "zona_ref": None, "via": "accesibilidad"}
    via_lector = False
    if len([it for it in rec["items"] if it["nombre"].strip()]) < 3 and not zona_camino and not args.get("buscar") \
            and not any(it.get("tapado") for it in rec["items"]):     # (lo tapado no se lee con el lector de pantalla)
        lect = _lector(ctx, v)
        if lect and lect["items"]:
            rec, via_lector = lect, True
            params["via"] = "lector"
    lineas, mostrados, total, siguiente, L, params = _registrar(ctx, vref, ventrada, v, rec, params,
                                                                  desde=args.get("desde") or 1, zona_item=zona_item)
    cabeza = "PARADO a medias · " if rec["parado"] else ("CORTADO por tope · " if rec["cortado"] else "")
    if rec.get("incierto"):
        cabeza += "demasiado grande para mirarla entera: en ella no se usa el teclado · "
    if via_lector:
        cabeza += "con el LECTOR de pantalla (puede tener errores) · "
    o = _obs_lectura(ctx, vref, v, lineas, mostrados, total, siguiente, L, cabeza, params,
                     pista=_pista_mirar(ctx, vref, v, rec) if not zona_camino and not args.get("buscar") else "")
    if rec["parado"]:
        texto = _t("parada_lectura", idioma, app=v["app"])
    elif via_lector:
        texto = _t("leida_lector", idioma, app=v["app"], n=total)
    elif not total:
        texto = _t("leida_vacia", idioma, app=v["app"])
    else:
        texto = _t("leida", idioma, app=v["app"], n=total)
    estado = "fallo" if rec["parado"] else "hecho"
    return B.resultado(estado, texto, o, refs={vref: v["app"], **{e: _vista_ref(it) for e, it in mostrados}},
                       comprobado=not rec["parado"])


def _vista_ref(it):
    """Lo que se enseña de un elemento en `refs`: su nombre (ya sin secretos) o, si no tiene, su papel."""
    return B._plano(it["nombre"], 40) or PAPEL_LLANO.get(it["papel"], "elemento")


def _no_leo_contrasena(ctx, vref, v, hecho="No se ha leído nada más."):
    return B.resultado("necesita_alumno", _t("contrasena", ctx.idioma, app=v["app"]),
                       f"necesita-alumno: la ventana {vref} ({B.marcado(v['app'], 60)}) pide una contraseña; la escribe el "
                       f"alumno. {hecho} No la leas ni la toques mientras tenga ese campo.")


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
    crudo = nodo.texto(k, min(total, k + sitio))
    trozo = _tapar(crudo)
    hasta = k + len(crudo)                  # (las letras del programa, no las del texto ya tapado)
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
            s += f" · «{_limpio(_titulo_visible(v['titulo']), 60)}»"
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
        raise _Rechazo(_no_leo_contrasena(ctx, vref, v, "No se ha hecho nada."))
    if rec["parado"]:
        raise _Rechazo(B.resultado("fallo", B.t("parado", idioma), "parado: el alumno ha pulsado Parar; no se ha hecho nada."))
    if (ventrada.get("params") or {}).get("via") == "vista":
        # (vista) las marcas de una foto: valen si la ventana no ha cambiado NADA desde la foto (§4.3)
        marcas = _marcas_siguen(ctx, vref, ventrada, v, rec)
        return {"vref": vref, "ventrada": ventrada, "v": v, "rec": marcas, "rec_a11y": rec, "delante": delante,
                "lista": lista, "vista": True}
    if (ventrada.get("params") or {}).get("via") == "vista_w":
        # (vista en Wayland) las marcas con pareja de una foto del cuadro del sistema: valen si la accesibilidad no ha
        # cambiado y no han caducado; nada de la pantalla (no hay captura local, ni se pulsa por sitio)
        marcas = _marcas_siguen_w(ctx, vref, ventrada, v, rec)
        return {"vref": vref, "ventrada": ventrada, "v": v, "rec": marcas, "rec_a11y": rec, "delante": delante,
                "lista": lista, "vista": True}
    if rec["huella"] != ventrada.get("huella") or ventrada.get("lectura") is None:
        raise _Rechazo(_releer(ctx, vref, ventrada, v, rec, _t("cambiada", idioma, app=v["app"]),
                               "CAMBIADA: la ventana no es como en la última lectura; no se ha hecho nada. "))
    return {"vref": vref, "ventrada": ventrada, "v": v, "rec": rec, "delante": delante, "lista": lista}


def _releer(ctx, vref, ventrada, v, rec, texto, cabeza):
    params = dict(ventrada.get("params") or {"zona": None, "buscar": "", "via": "accesibilidad"})
    lineas, mostrados, total, siguiente, L, params = _registrar(ctx, vref, ventrada, v, rec, params)
    o = _obs_lectura(ctx, vref, v, lineas, mostrados, total, siguiente, L, cabeza, params)
    return B.resultado("no_puedo", texto, o, refs={vref: v["app"], **{e: _vista_ref(it) for e, it in mostrados}})


def _elemento(ctx, prep, eref):
    """El item de AHORA que corresponde a `eref` (mismo sitio, mismo papel y nombre). Lanza _Rechazo si no."""
    e = ctx.refs.ver(eref, "e")
    v = prep["v"]
    if e.get("via") in ("vista", "vista_w"):      # (una marca de una foto: por su número)
        it = next((x for x in prep["rec"]["items"] if x.get("n") == e.get("n")), None)
    else:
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
    idioma = ctx.idioma
    marca = (ctx.refs.ver(eref, "e") or {}) if prep.get("vista") and op == "pulsar" and eref else {}
    if not motivo and marca.get("via") == "vista" and not str(nombre or "").strip():
        # (vista) una marca de foto SIN nombre: no se sabe qué hace. Lo que diga la IA que ve no le da nombre
        motivo, prohibido = "icono", False
    if not motivo:
        return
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
    texto = (_t("pulsar_icono", idioma, n=marca.get("n"), app=v["app"]) if motivo == "icono"
             else _t("tarjeta_riesgo", idioma, que=descripcion, consecuencia=consecuencia))
    tarjeta = {"tipo": "riesgo", "clave": clave, "nivel": 2, "motivo": motivo, "vista": v["app"], "texto": texto,
               "aviso": consecuencia, "contexto": contexto, "opciones": ["si", "no"]}
    if motivo == "icono":
        raise _Rechazo(B.resultado("necesita_permiso", tarjeta["texto"],
                                   f"pide-permiso: la marca {marca.get('n')} ({eref}) no tiene nombre: no se sabe qué hace; "
                                   "hace falta el sí del alumno en una tarjeta roja. No se ha hecho nada.", permiso=tarjeta))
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
            marcas = f" [{', '.join(x['marcas'])}]" if x["marcas"] != y["marcas"] else ""
            quien = PAPEL_LLANO.get(x["papel"], x["papel"]) + (f" «{_limpio(x['nombre'], 30)}»" if x["nombre"].strip() else "")
            if x.get("tapado") or y.get("tapado"):
                out.append(f"cambió {quien} (su valor está tapado){marcas}")
                continue
            antes_t = _limpio(f"{y['valor'] if y['valor'] is not None else y['nombre']}", 40)
            ahora_t = _limpio(f"{x['valor'] if x['valor'] is not None else x['nombre']}", 40)
            out.append(f"cambió {quien}: «{antes_t}» → «{ahora_t}»{marcas}")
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
        pide = _hay_contrasena(nv["nodo"], nv["papel"])
        lineas_n.append(f"ventana nueva {r}: {B.marcado(nv['app'], 60)}" + (f" · {B.marcado(_titulo_visible(nv['titulo']), 50)}" if nv["titulo"] else "")
                        + (" · cuadro de diálogo" if nv["papel"] in _DIALOGOS else "")
                        + (" · PIDE UNA CONTRASEÑA: la escribe el alumno; no la leas ni la toques" if pide else ""))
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
    if params.get("via") in ("vista", "vista_w"):     # (tras pulsar una marca de foto, la lectura nueva es la de siempre)
        params = {"zona": None, "buscar": "", "zona_ref": None, "via": "accesibilidad"}
    vv = dict(v)
    lineas, mostrados, total, siguiente, L, _ = _registrar(ctx, vref, prep["ventrada"], vv, rec, params,
                                                          primera_extra="\n".join(cuerpo))
    refs.update({e: _vista_ref(it) for e, it in mostrados})
    datos_ = ("\n".join(cuerpo) + "\n" if cuerpo else "") + f"--- lectura nueva L{L} ({len(mostrados)} de {total}):\n" + "\n".join(lineas)
    notas = [f"SIGUE: leer ventana={vref} desde={siguiente}"] if siguiente else []
    o = B.obs(cab + extra_obs, datos_, origen=f"ventana {vref} ({B.marcado(v['app'], 60)})", notas=notas, ctx=ctx)
    return B.resultado("hecho", texto, o, refs=refs, comprobado=visto)


# ================================================================ 13. MANOS: pulsar, escribir, elegir, tecla

def _foco(ventana):
    """(camino, nodo) del elemento que tiene el foco del teclado en esa ventana (estado «focused»), o (None, None)."""
    pila, vistos = [(ventana, ())], 0
    hallado = (None, None)
    while pila and vistos < MAX_NODOS:
        x, camino = pila.pop()
        vistos += 1
        est = x.estados()
        if camino and "showing" not in est:
            continue
        if camino and "focused" in est:
            hallado = (camino, x)          # (el más hondo: un panel puede decir «focused» y su campo también)
        if len(camino) < MAX_PROFUNDIDAD:
            for i in range(min(x.n_hijos(), MAX_HIJOS) - 1, -1, -1):
                c = x.hijo(i)
                if c is not None:
                    pila.append((c, camino + (i,)))
    return hallado


def _linaje(v, camino):
    """(linaje, títulos) de un elemento por su camino: [(padre, índice), (abuelo, índice del padre)] y los títulos de la
    ventana y de los cuadros por los que pasa (lo que necesitan las capas 1-3 fuera de `recorrer`)."""
    nodos = [v["nodo"]]
    for i in camino:
        nodos.append(nodos[-1].hijo(i) if nodos[-1] is not None else None)
    linaje = tuple((nodos[-2 - k], camino[-1 - k]) for k in range(min(2, len(camino))))
    titulos = (v["nodo"].nombre(),) + tuple(n.nombre() for n in nodos[1:-1] if n is not None and n.papel() in _DIALOGOS)
    return linaje, titulos


def _foco_secreto(v, camino, foco):
    """¿El foco del teclado está en un campo de contraseña (capas 1-3) o con un valor que parece un secreto (capa 4)?
    Un campo de varias líneas (un documento) solo cuenta si es de contraseña."""
    papel, est, ifs = foco.papel(), foco.estados(), foco.interfaces()
    if papel != "password text" and not _editable(papel, est, ifs) and papel != "entry":
        return False
    linaje, titulos = _linaje(v, camino)
    if _es_clave(foco, papel, est, linaje, titulos, v["papel"] in _DIALOGOS):
        return True
    if "multi-line" in est:
        return False
    crudo = foco.texto(0, min(foco.n_letras(), 300)) if "Text" in ifs else ""
    nombre = _nombre_de(foco, papel, ifs)
    return valor_secreto(crudo) or (_sin_nombre(foco, nombre, foco.descripcion()) and _valor_dudoso(crudo))


def _sin_teclado_aqui(ctx, prep):
    """Si la ventana no se ha podido mirar entera (ni con el barrido), en ella no se usa el teclado: podría tener un campo
    de contraseña más allá del tope (con el foco puesto)."""
    if prep["rec"].get("incierto"):
        raise _Rechazo(B.resultado("no_puedo", _t("ventana_grande", ctx.idioma, app=prep["v"]["app"]),
                                   f"no-puedo: la ventana {prep['vref']} es demasiado grande para comprobar entera que no "
                                   "tiene un campo de contraseña: en ella no se usa el teclado. Prueba «pulsar» en un botón "
                                   "con acción o «escribir» en un campo que lo acepte sin teclado; si no, que lo haga el alumno."))


def _contar_enfocables(ventana):
    pila, vistos, n = [ventana], 0, 0
    while pila and vistos < MAX_NODOS:
        x = pila.pop()
        vistos += 1
        est = x.estados()
        if x is not ventana and "showing" not in est:
            continue
        if "focusable" in est:
            n += 1
        for i in range(min(x.n_hijos(), 200)):
            c = x.hijo(i)
            if c is not None:
                pila.append(c)
    return n


def _llevar_foco(ctx, prep, nodo, manos):
    """Pone el foco del teclado en `nodo` y lo COMPRUEBA: primero se lo pide la accesibilidad (GTK 3 lo deja; GTK 4,
    no); si no, Tab y, tras cada pulsación, se mira quién tiene el foco. Tope: los elementos enfocables de la ventana
    más 3. En un campo de varias líneas se usa Ctrl+Tab (Tab escribiría un tabulador). Si el foco se queda quieto, se
    para. Devuelve las pulsaciones de Tab, o None si no ha llegado."""
    import host
    ventana = prep["v"]["nodo"]

    def llegado():
        return "focused" in nodo.estados()
    if llegado():
        return 0
    nodo.enfocar()
    ESCRITORIO.dormir(0.05)
    if llegado():
        return 0
    tope = _contar_enfocables(ventana) + 3
    pulsaciones = 0
    antes, foco = _foco(ventana)
    while pulsaciones < tope:
        _comprobar_parar(ctx)
        if "active" not in ventana.estados():
            raise _Rechazo(B.resultado("fallo", _t("cambio_delante", ctx.idioma),
                                       f"parado: la ventana ha dejado de estar delante tras {pulsaciones} pulsaciones de Tab."))
        multi = foco is not None and "EditableText" in foco.interfaces() and "multi-line" in foco.estados()
        mods, tecla = host.parse_combo("ctrl+tab" if multi else "tab")
        manos.combinacion(mods, tecla)
        pulsaciones += 1
        ESCRITORIO.dormir(0.05)
        if llegado():
            return pulsaciones
        ahora, foco = _foco(ventana)
        if ahora is not None and ahora == antes:          # (el foco no se mueve: no se insiste)
            return None
        antes = ahora
    return None


def _pulsar_con_teclado(ctx, prep, eref, it, nombre):
    """Un elemento enfocable sin ninguna acción (las casillas de GTK 4): el foco hasta él (comprobado) y Espacio; en una
    casilla se comprueba después que «checked» ha cambiado. Sin teclado o sin la ventana delante, lo dice en llano."""
    import host
    idioma, v = ctx.idioma, prep["v"]
    marcar = bool(it.get("marcable"))
    manos = ESCRITORIO.manos()
    if manos is None:
        raise _Rechazo(B.resultado("no_puedo", _t("sin_teclado_marcar" if marcar else "sin_teclado_pulsar", idioma, nombre=nombre),
                                   f"no-puedo: {eref} «{nombre}» no tiene acción: solo se puede con el teclado, y en este "
                                   "escritorio no hay teclado. Que lo haga el alumno; no lo repitas."))
    _sin_teclado_aqui(ctx, prep)
    vv = _buscar_ventana(v["clave"])
    if vv is None or not vv["activa"]:
        raise _Rechazo(B.resultado("necesita_alumno", _t("delante_marcar" if marcar else "delante_pulsar", idioma,
                                                         nombre=nombre, app=v["app"]),
                                   f"necesita-alumno: {eref} «{nombre}» no tiene acción; se hace con el teclado, y la ventana "
                                   f"{prep['vref']} no está delante. Pide al alumno que la ponga delante y repite «pulsar»."))
    nodo = _nodo(v, it["camino"])
    if nodo is None:
        raise _Rechazo(B.resultado("no_puedo", _t("elemento_ido", idioma, nombre=nombre, app=v["app"]), "rechazado: ya no está."))
    n = _llevar_foco(ctx, prep, nodo, manos)
    if n is None:
        raise _Rechazo(B.resultado("no_puedo", _t("foco_no_llega", idioma, nombre=nombre),
                                   f"no-puedo: con Tab el foco no llega a {eref}; no se ha pulsado nada. No lo repitas: "
                                   "que lo haga el alumno."))
    antes = "checked" in nodo.estados()
    _comprobar_parar(ctx)
    if "focused" not in nodo.estados() or "active" not in v["nodo"].estados():      # (justo antes del Espacio)
        raise _Rechazo(B.resultado("fallo", _t("cambio_delante", idioma), "parado: el foco o la ventana han cambiado; no se pulsa."))
    mods, tecla = host.parse_combo("space")
    manos.combinacion(mods, tecla)
    if marcar:
        for _ in range(5):
            ESCRITORIO.dormir(0.1)
            if ("checked" in nodo.estados()) != antes:
                return n
        raise _Rechazo(B.resultado("fallo", _t("no_cambia", idioma, nombre=nombre),
                                   f"fallo: Espacio en {eref} con el foco puesto, pero no ha cambiado; no se insiste."))
    return n


# lo que se «pulsa» con Espacio cuando no tiene ninguna acción (un texto o una etiqueta, no: Espacio no hace nada ahí)
_PULSABLES_TECLADO = frozenset(("check box", "radio button", "toggle button", "push button", "button", "switch", "toggle",
                                "check menu item", "radio menu item", "menu item", "link", "page tab"))


def _es_cerrar_de_barra(it):
    return bool(it.get("barra")) and _plegar(it["nombre"]) in _CERRAR_N


def _hacer_pulsar(ctx, prep, eref, e, it):
    idioma, v = ctx.idioma, prep["v"]
    nombre = _limpio(it["nombre"], 40)
    if _es_cerrar_de_barra(it) and not prep["ventrada"].get("propia"):
        raise _Rechazo(B.resultado("no_puedo", _t("cerrar_ajena", idioma, app=v["app"]),
                                   f"rechazado: {eref} es el botón de cerrar de la barra de título, y {prep['vref']} no la "
                                   "abrió el Asistente: no se cierra."))
    if it["tipo"] == "campo":
        raise _Rechazo(B.resultado("no_puedo", _t("no_pulsable", idioma, nombre=nombre),
                                   f"rechazado: {eref} es un campo de texto; para escribir usa «escribir»."))
    if not it["activo"]:
        raise _Rechazo(B.resultado("no_puedo", _t("desactivado", idioma, nombre=nombre), f"rechazado: {eref} está desactivado."))
    sin_nodo = it["tipo"] in ("lector", "vista")       # (lo leído en una captura o una marca de foto sin accesibilidad)
    padre = _nodo(v, it["camino"][:-1]) if not sin_nodo and it["camino"] else None
    por_lista = not it["acciones"] and it["papel"] in ("list item", "tree item", "table cell", "page tab") \
        and padre is not None and "Selection" in padre.interfaces()
    por_teclado = not sin_nodo and not it["acciones"] and it.get("enfocable") and it["papel"] in _PULSABLES_TECLADO
    if e.get("via") == "vista_w" and (sin_nodo or not it["acciones"]) and not por_lista and not por_teclado:
        # (vista en Wayland, W8) solo valdría un clic por coordenadas, y en Wayland nada se pulsa por sitio: la caja de
        # la marca es de la imagen, no de la pantalla. Se dice ANTES de cualquier tarjeta.
        raise _Rechazo(B.resultado("no_puedo", _t("w_sin_clic", idioma),
                                   f"no-puedo: {eref} «{nombre}» no tiene acción y en este escritorio no se pulsa por "
                                   "coordenadas. Que lo haga la persona; no lo repitas."))
    _mirar_riesgo(ctx, prep, "pulsar", eref, it["nombre"], "", describir("pulsar", {"_app": v["app"], "_elemento": nombre}, idioma),
                  en_dialogo=it.get("grupo") == 0)
    _comprobar_parar(ctx)
    _sigue_delante(ctx, prep)
    if _cancelado():
        raise NoContesta()
    hecho = False
    if por_lista:
        # (GTK 4 y Qt: un elemento de lista sin acción se elige desde su lista: es solo seleccionarlo)
        hecho = padre.elegir_hijo(it["camino"][-1])
    elif por_teclado:
        # (GTK 4: casillas y opciones SIN ninguna acción; solo se pueden con el teclado: Tab hasta ellas y Espacio)
        n = _pulsar_con_teclado(ctx, prep, eref, it, nombre)
        prep["via_pulsar"] = f"con el teclado (Tab ×{n} y Espacio)"
        return _t("pulsado_teclado", idioma, nombre=nombre, app=v["app"])
    elif sin_nodo or not it["acciones"]:
        if e.get("via") == "vista_w":           # (nunca un clic por sitio con una marca de la foto de Wayland)
            raise _Rechazo(B.resultado("no_puedo", _t("w_sin_clic", idioma),
                                       f"no-puedo: {eref} «{nombre}» no tiene acción y en este escritorio no se pulsa "
                                       "por coordenadas. Que lo haga la persona; no lo repitas."))
        manos = ESCRITORIO.manos()
        nodo_c = _nodo(v, it["camino"]) if not sin_nodo else None
        caja = it.get("caja") or (nodo_c.caja() if nodo_c is not None else None)
        if manos is None or not getattr(manos, "raton", False) or not caja or not v["activa"] \
                or not _coordenadas_fiables(ctx, v):
            raise _Rechazo(B.resultado("no_puedo", _t("no_pulsable", idioma, nombre=nombre),
                                       f"no-puedo: {eref} «{nombre}» no tiene acción, no se puede enfocar con el teclado y "
                                       "el ratón no sirve en esta ventana. Que lo haga el alumno; no lo repitas."))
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
    _sin_teclado_aqui(ctx, prep)
    lista = _escanear()
    vv = _buscar_ventana(prep["v"]["clave"], lista)
    if vv is None or not vv["activa"]:                     # (ni Ctrl+A ni una letra con la ventana detrás)
        raise _Rechazo(B.resultado("necesita_alumno", _t("poner_delante", ctx.idioma, app=prep["v"]["app"]),
                                   f"necesita-alumno: el programa no acepta el texto por accesibilidad y hay que escribirlo "
                                   f"con el teclado, pero la ventana {prep['vref']} no está delante. Pide al alumno que la "
                                   "ponga delante y repite «escribir». No se ha escrito nada."))
    if _llevar_foco(ctx, prep, nodo, manos) is None:       # (el foco, COMPROBADO en ese campo: si no, ni una letra)
        return None
    if sustituir:
        mods, tecla = host.parse_combo("ctrl+a")
        manos.combinacion(mods, tecla)
    mandadas = 0
    ventana = prep["v"]["nodo"]
    for ch in texto:
        _comprobar_parar(ctx)
        if "active" not in ventana.estados() or "focused" not in nodo.estados():    # (se mira en cada letra)
            raise _Rechazo(B.resultado("fallo", _t("cambio_delante", ctx.idioma),
                                       f"parado: la ventana o el foco han cambiado tras {mandadas} letras; no se sigue."))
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
    nodo = _nodo(v, it["camino"])
    if campo_contrasena(it["papel"], it["nombre"], True, nodo.descripcion() if nodo is not None else ""):
        raise _Rechazo(B.resultado("necesita_alumno", _t("contrasena", idioma, app=v["app"]),
                                   f"necesita-alumno: {eref} es un campo de contraseña; lo escribe el alumno. No se ha escrito nada."))
    if it.get("tapado") or (nodo is not None and it.get("una_linea", True) and valor_secreto(_valor_campo(v, it["camino"]))):
        raise _Rechazo(B.resultado("necesita_alumno", _t("campo_secreto", idioma, nombre=nombre),
                                   f"necesita-alumno: {eref} tiene un valor que parece un secreto (tapado); no se toca. "
                                   "No se ha escrito nada."))
    junto = texto if sustituir or not it.get("una_linea", True) else (_valor_campo(v, it["camino"]) or "") + texto
    if texto_privado(texto) or valor_secreto(texto) or texto_privado(junto) or valor_secreto(junto):
        # (también lo que queda al AÑADIR: «S3cr» y luego «eto!2026» no pasan por trozos)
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


ACCION_ELEGIR_LISTA = "default.activate"   # GTK 4: SOLO la del «list box» emergente de un desplegable, al elegir
_PAPELES_OPCION = frozenset(("menu item", "list item", "tree item", "radio menu item", "check menu item", "table cell",
                             "option", "radio button"))


def _accion_blanca(nodo):
    """(índice, nombre) de la acción de la LISTA BLANCA de ese nodo con más prioridad, o None. Nunca «la primera
    acción» a ciegas: en GTK 4 la primera de una etiqueta es «copiar al portapapeles»."""
    if "Action" not in nodo.interfaces():
        return None
    orden = {a: k for k, a in enumerate(ACCIONES_OK)}
    ac = [(i, _accion_norm(a)) for i, a in enumerate(nodo.acciones()[:20]) if _accion_norm(a) in ACCIONES_OK]
    return sorted(ac, key=lambda a: orden.get(a[1], 99))[0] if ac else None


def _accion_nombrada(nodo, nombre):
    if "Action" not in nodo.interfaces():
        return None
    return next((i for i, a in enumerate(nodo.acciones()[:20]) if _accion_norm(a) == nombre), None)


def _opciones(nodo):
    """[(padre, índice en el padre, nodo, nombre, cadena)] de las opciones de dentro de una lista o desplegable. El
    nombre de una opción sin nombre es el de su etiqueta de dentro (GTK 4). `cadena`: los nodos que hay entre el
    desplegable y la lista (para encontrar el «list box» emergente de GTK 4). El botón que abre no es una opción."""
    out = []
    pila, vistos = [(nodo, 0, ())], 0
    while pila and vistos < 400:
        x, d, cadena = pila.pop(0)
        vistos += 1
        for i in range(min(x.n_hijos(), 200)):
            c = x.hijo(i)
            if c is None:
                continue
            p = c.papel()
            if p in ("toggle button", "push button"):
                continue
            if p in _PAPELES_OPCION:
                cn = _tapar(_nombre_de(c, p, c.interfaces()))          # (una opción que parece un secreto, tapada)
                if cn.strip():
                    out.append((x, i, c, cn, cadena))
                continue
            if d < 7:
                pila.append((c, d + 1, cadena + (c,)))
    return out


def _abridor(nodo):
    """(nodo, índice de acción) de lo que abre el desplegable: su propia acción de la lista blanca (GTK 3: «press») o la
    del botón de dentro (GTK 4: el «toggle button»). (None, None) si no hay."""
    a = _accion_blanca(nodo)
    if a is not None:
        return nodo, a[0]
    for i in range(min(nodo.n_hijos(), 6)):
        c = nodo.hijo(i)
        if c is not None and c.papel() in ("toggle button", "push button"):
            a = _accion_blanca(c)
            if a is not None:
                return c, a[0]
    return None, None


def _abierto(nodo):
    """¿El desplegable está abierto? (GTK 4: estado «expanded»; GTK 3: su menú de dentro se ve)."""
    if "expanded" in nodo.estados():
        return True
    for i in range(min(nodo.n_hijos(), 6)):
        c = nodo.hijo(i)
        if c is not None and c.papel() in ("menu", "list box", "window") and "showing" in c.estados():
            return True
    return False


def _eleccion_vale(nodo, hijo_n, hn, es_combo, nombre_es_valor=False):
    """¿Se ve elegida la opción? True (sí), False (se ve que NO: sigue otra) o None (el programa no lo dice). En un
    desplegable cuyo nombre es su valor (GTK 4): por el nombre. En otro (GTK 3, Qt): la opción que da su Selection (si
    da el menú o la lista de dentro, la elegida de ahí); si no da ninguna, el estado «selected» de la opción con el
    desplegable ya cerrado. En una lista: la opción está seleccionada (si la lista no lo dice, se da por buena)."""
    q = _plegar(hn)
    if es_combo:
        if _plegar(_tapar(nodo.nombre())) == q:
            return True
        if nombre_es_valor:
            return False
        s = _opcion_elegida(nodo)
        sn = _plegar(_tapar(_nombre_de(s, s.papel(), s.interfaces()))) if s is not None else ""
        if sn:
            return sn == q
        if not _abierto(nodo) and hijo_n.estados() & {"selected", "checked"}:
            return True
        return None
    est = hijo_n.estados()
    return bool(est & {"selected", "checked"}) or "selectable" not in est


def _hacer_elegir(ctx, prep, eref, e, it, opcion):
    """Elegir una opción. GTK 3 (ComboBoxText): «press» del desplegable y la acción de la opción. GTK 4 (DropDown): el
    botón de dentro lo abre, se busca el «list item» cuya etiqueta es la opción, se elige en su lista (Selection) y se
    confirma con «default.activate» del «list box» emergente. Una lista suelta: se elige en la lista. Al final se
    COMPRUEBA que ha cambiado y, si el desplegable se ha quedado abierto, se cierra."""
    idioma, v = ctx.idioma, prep["v"]
    nombre = _limpio(it["nombre"], 40) or PAPEL_LLANO.get(it["papel"], "lista")
    if it.get("camino") is None:          # (vista: una marca de texto o de icono de una foto no es una lista)
        raise _Rechazo(B.resultado("no_puedo", _t("opcion_no", idioma, nombre=nombre, opcion=_limpio(opcion, 40)),
                                   f"rechazado: {eref} es una marca de la foto (texto o icono), no una lista: solo se "
                                   "puede pulsar."))
    nodo = _nodo(v, it["camino"])
    if nodo is None:
        raise _Rechazo(B.resultado("no_puedo", _t("elemento_ido", idioma, nombre=nombre, app=v["app"]), "rechazado: ya no está."))
    es_combo = it["papel"] == "combo box"
    nombre_es_valor = es_combo and _nombre_es_valor(nodo, nodo.nombre())
    abridor, i_abrir = _abridor(nodo) if es_combo else (None, None)
    candidatos = _opciones(nodo)
    try:
        if es_combo and not candidatos and abridor is not None:
            # (GTK 4: las opciones solo existen con el desplegable abierto; abrirlo no cambia nada)
            _comprobar_parar(ctx)
            _sigue_delante(ctx, prep)
            if not abridor.accion(i_abrir):
                raise _Rechazo(B.resultado("fallo", _t("accion_fallo", idioma, nombre=nombre), f"fallo: {eref} no se abre."))
            for _ in range(8):
                ESCRITORIO.dormir(0.1)
                candidatos = _opciones(nodo)
                if candidatos:
                    break
        q = _plegar(opcion)
        elegibles = [c for c in candidatos if "[tapado]" not in c[3]]      # (una opción tapada la elige el alumno)
        exactos = [c for c in elegibles if _plegar(c[3]) == q]
        elegido = exactos[0] if exactos else None
        if elegido is None:
            empiezan = [c for c in elegibles if _plegar(c[3]).startswith(q)]
            if len(empiezan) > 1:
                raise _Rechazo(B.resultado("no_puedo", _t("opcion_varias", idioma, nombre=nombre, opcion=_limpio(opcion, 40)),
                                           f"rechazado: varias opciones empiezan por «{_limpio(opcion, 40)}»: "
                                           + ", ".join(_limpio(c[3], 30) for c in empiezan[:6])))
            elegido = empiezan[0] if empiezan else None
        if elegido is None:
            parecidas = ", ".join(_limpio(c[3], 30) for c in candidatos[:8])     # (ya tapadas en `_opciones`)
            raise _Rechazo(B.resultado("no_puedo", _t("opcion_no", idioma, nombre=nombre, opcion=_limpio(opcion, 40)),
                                       f"rechazado: no hay opción «{_limpio(opcion, 40)}»" + (f"; hay: {parecidas}" if parecidas else "")))
        padre, i, hijo_n, hn, cadena = elegido
        _mirar_riesgo(ctx, prep, "elegir", eref, hn, _plegar(opcion), describir("elegir", {"_app": v["app"], "_elemento": nombre,
                                                                                          "opcion": _limpio(hn, 40)}, idioma))
        _comprobar_parar(ctx)
        _sigue_delante(ctx, prep)
        if _cancelado():
            raise NoContesta()
        hecho = False
        accion_op = _accion_blanca(hijo_n)
        if es_combo and accion_op is not None:
            # GTK 3: abrir (si no lo está) y la acción de la opción
            if abridor is not None and not _abierto(nodo):
                if not abridor.accion(i_abrir):
                    raise _Rechazo(B.resultado("fallo", _t("accion_fallo", idioma, nombre=nombre), f"fallo: {eref} no se abre."))
                ESCRITORIO.dormir(0.2)
                _comprobar_parar(ctx)
                _sigue_delante(ctx, prep)
            hecho = hijo_n.accion(accion_op[0])
        elif es_combo and "Selection" in padre.interfaces():
            # GTK 4: elegir en la lista y confirmar en el «list box» emergente (sin esto, el desplegable no cambia)
            lb = next((x for x in cadena if x.papel() == "list box" and _accion_nombrada(x, ACCION_ELEGIR_LISTA) is not None), None)
            if lb is not None and padre.elegir_hijo(i):
                _comprobar_parar(ctx)
                hecho = lb.accion(_accion_nombrada(lb, ACCION_ELEGIR_LISTA))
            elif lb is None:
                # (Qt y otros: opciones sin acción en una lista con Selection; elegir en ella, como siempre)
                hecho = padre.elegir_hijo(i)
        elif not es_combo:
            if "Selection" in padre.interfaces():
                hecho = padre.elegir_hijo(i)
            if not hecho and accion_op is not None:
                hecho = hijo_n.accion(accion_op[0])
        if not hecho:
            raise _Rechazo(B.resultado("fallo", _t("accion_fallo", idioma, nombre=nombre), f"fallo: no se ha podido elegir en {eref}."))
        visto = None
        for _ in range(8):
            ESCRITORIO.dormir(0.15)
            visto = _eleccion_vale(nodo, hijo_n, hn, es_combo, nombre_es_valor)
            if visto:
                return _t("elegido", idioma, opcion=_limpio(hn, 40), nombre=nombre), hn
        if visto is None:            # (el programa no dice qué opción tiene: hecho, pero SIN comprobar)
            prep["sin_comprobar"] = True
            return _t("elegido_sin_ver", idioma, opcion=_limpio(hn, 40), nombre=nombre), hn
        raise _Rechazo(B.resultado("fallo", _t("eleccion_no_cambia", idioma, opcion=_limpio(hn, 40), nombre=nombre),
                                   f"fallo: tras elegir «{_limpio(hn, 40)}» en {eref}, no se ve elegida; no se insiste."))
    finally:
        if es_combo and abridor is not None:
            try:
                if _abierto(nodo):           # (si se queda abierto, se cierra con lo mismo que lo abre)
                    abridor.accion(i_abrir)
            except (B.PruebaTocaOrdenador, NoContesta):
                raise
            except Exception:  # noqa: BLE001
                pass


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
    _sin_teclado_aqui(ctx, prep)
    _traer_o_pedir(ctx, prep)
    camino, foco = _foco(v["nodo"])
    if foco is not None and _foco_secreto(v, camino, foco):
        raise _Rechazo(B.resultado("necesita_alumno", _t("foco_secreto", idioma),
                                   "necesita-alumno: el foco está en un campo con algo que parece un secreto; ahí no se pulsan "
                                   "teclas. No se ha pulsado nada."))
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
        # vía 1: la acción «window.close» de la propia ventana (GTK 4)
        pila, vistos = [(v["nodo"], 0)], 0
        while pila and vistos < 80:
            x, d = pila.pop(0)
            vistos += 1
            for k, a in enumerate(x.acciones() if "Action" in x.interfaces() else []):
                if _accion_norm(a) == ACCION_CERRAR:
                    return ("hecho" if x.accion(k) else "fallo"), "accion"
            if d < 4:
                for i in range(min(x.n_hijos(), 60)):
                    c = x.hijo(i)
                    if c is not None:
                        pila.append((c, d + 1))
        # vía 3: el botón «Cerrar» de la BARRA DE TÍTULO (GTK 3: el marco no tiene acciones), nunca uno cualquiera del
        # contenido (en un cuadro de diálogo, sí su único «Cerrar»)
        boton = _boton_cerrar(v["nodo"], v["papel"] in _DIALOGOS)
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


def _boton_cerrar(ventana, es_dialogo):
    """(botón, índice de acción) del «Cerrar» de la barra de título: un botón que se llama Cerrar y tiene al lado
    Minimizar o Maximizar, o cuya descripción es «Cerrar la ventana», o que está en una «title bar». En un cuadro de
    diálogo sin barra, su único botón «Cerrar». None si no hay."""
    pila, vistos = [(ventana, 0, False)], 0
    de_barra, sueltos = [], []
    while pila and vistos < 400:
        x, d, en_barra = pila.pop(0)
        vistos += 1
        barra_h = en_barra or x.papel() == "title bar" or _botones_de_barra(x)
        for i in range(min(x.n_hijos(), 60)):
            c = x.hijo(i)
            if c is None:
                continue
            if c.papel() == "push button" and _plegar(c.nombre()) in _CERRAR_N:
                ac = _accion_blanca(c)
                if ac is not None and ac[1] in ("press", "click", "activate"):
                    (de_barra if barra_h or _BARRA_DESC.search(_plegar(c.descripcion())) else sueltos).append((c, ac[0]))
                continue
            if d < 9:
                pila.append((c, d + 1, barra_h))
    if de_barra:
        return de_barra[0]
    if es_dialogo and len(sueltos) == 1:
        return sueltos[0]
    return None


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
            donde = x["app"] + " " + (_titulo_visible(x["titulo"]) if ver else "")    # (el título tapado: no sirve para adivinar)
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
            return _no_leo_contrasena(ctx, vref, v, "No se ha mirado nada más.")
        if que in ("texto", "cambio"):
            params = dict(ventrada.get("params") or {"zona": None, "buscar": "", "via": "accesibilidad"})
            params.update(zona=None, buscar="", via="accesibilidad", zona_ref=None)
            lineas, mostrados, total, siguiente, L, params = _registrar(ctx, vref, ventrada, v, rec, params)
            cab = f"esperar (ok): {'ya sale «' + _limpio(texto, 30) + '»' if que == 'texto' else 'la ventana ha cambiado'} · "
            o = _obs_lectura(ctx, vref, v, lineas, mostrados, total, siguiente, L, cab, params)
            dicho = f"«{_limpio(texto, 30)}» en «{B.marcado(v['app'], 60)}»" if que == "texto" else f"«{B.marcado(v['app'], 60)}» ha cambiado"
            return B.resultado("hecho", _t("esperado", idioma, que=dicho), o,
                               refs={vref: v["app"], **{e: _vista_ref(it) for e, it in mostrados}}, comprobado=True)
        if que == "nueva":
            r = _ref_ventana(ctx, v)
            return B.resultado("hecho", _t("esperado", idioma, que=v["app"]), f"esperar (ok): ventana nueva {r} ({B.marcado(v['app'], 60)}).",
                               refs={r: v["app"]}, comprobado=True)
        if ESCRITORIO.reloj() >= fin:
            return B.resultado("no_puedo", _t("no_paso", idioma, s=segundos), f"esperar: en {segundos} s no ha pasado; no se ha hecho nada.")
        ESCRITORIO.dormir(PAUSA_SONDEO)


# ================================================================ 15. EL CATÁLOGO: validar, describir, nivel, hacer

# ================================================================ 15. (vista) MIRAR UNA VENTANA: su foto para la IA que ve
# CONTRATO-VISTA. La ÚNICA imagen que sale del ordenador: la de UNA ventana, la de delante, de una aplicación con permiso
# de leer Y con su permiso de FOTO para ese motor; recortada sin margen, reducida, con marcas numeradas encima, en
# memoria (nunca en disco) y dentro de una `pc_base.FotoVentana`. La IA que ve contesta un NÚMERO de marca; cada marca
# es un elemento (eN) de una lectura nueva que se pulsa con «pulsar» de siempre (§4.2) mientras la ventana no cambie.

MAX_MARCAS = 40                  # marcas por foto, como mucho
VIDA_MARCAS = 120                # segundos que valen las marcas de una foto para pulsarlas
FILA_MARCAS = 12                 # alto de una «fila» al numerar en orden de lectura
COLOR_MARCA = "#FFD400"          # el amarillo de las marcas (el número va en negro)
_SITIO_PUENTE = 600              # lo libre de la observación para lo que añade el puente (lo que ve la IA, marca, cómo pulsar)
# lo que es el propio escritorio, sus paneles y sus iconos: nunca se fotografía
_ESCRITORIOS = re.compile(r"(?<![a-z0-9])(?:gnome-shell|plasmashell|xfdesktop|xfce4-panel|mate-panel|lxpanel|lxqt-panel|"
                          r"nemo-desktop|nautilus-desktop|ding|desktop-icons|budgie-panel|budgie-desktop|waybar|polybar|"
                          r"tint2|plank|cairo-dock|gnome-panel|cinnamon|xfce4-notifyd|notify-osd|dunst)(?![a-z0-9])")
_ESCRITORIO_PAPEL = frozenset(("desktop frame", "desktop icon"))
_CAMBIADA_FOTO = "La ventana ha cambiado desde la foto: vuelve a mirarla (ventanas.mirar) o léela."


def _motor_vista(ctx):
    """El motor que ve imágenes de esta tarea ({"servicio", "nombre", …}) o None (sin visión, o con la IA integrada)."""
    vis = getattr(ctx, "vision", None)
    if getattr(ctx, "local", False) or not isinstance(vis, dict) or vis.get("servicio") not in B.MOTORES_FOTO:
        return None
    return vis


def _no(ctx, clave, obs, estado="no_puedo", **datos):
    return B.resultado(estado, _t(clave, ctx.idioma, **datos), obs), None


def _caja_ok(c):
    """La caja (x, y, w, h) en enteros si sirve para una foto (dentro de la pantalla y de 20 px o más), o None."""
    try:
        x, y, w, h = (int(round(float(z))) for z in c)
    except (TypeError, ValueError):
        return None
    if x < 0 or y < 0 or w < 20 or h < 20:
        return None
    return (x, y, w, h)


def _cerca(a, b, px=2):
    return a is not None and b is not None and all(abs(p - q) <= px for p, q in zip(a, b))


def _huele_a_tapado(s):
    s = str(s or "")
    return "[tapado]" in s or "quitada)" in s


# (vista) Lo que, además de _NOMBRE_PRIVADO, deja una ventana sin foto: el catalán de «tarjeta», números de cuenta,
# códigos de recuperación, frases semilla y claves privadas. Y lo que NO es privado aunque diga «tarjeta» o «card»: el
# hardware (una tarjeta de red de VirtualBox se tiene que poder mirar).
_NOMBRE_PRIVADO_FOTO = _R("targetas?", r"n(?:umero|um|o|º)?\.? de (?:cuenta|compte)", "account number",
                          r"codig(?:o|os) de (?:recuperacion|respaldo|seguridad)", r"codis? de (?:recuperacio|seguretat)",
                          "recovery codes?", "backup codes?", "frase semilla", "semilla", "llavor", "seed", "seed phrase",
                          "mnemonic", r"frases? de (?:recuperacion|recuperacio)", "recovery phrase",
                          "clave privada", "clau privada", "private key", "wallet", "cartera")
_HARDWARE = re.compile(r"(?<![a-z0-9])(?:(?:tarjeta|targeta)s? (?:de (?:red|xarxa|video|so|sonido|memoria|captura)|grafica|"
                       r"sd|madre|wifi|inalambrica|sense fils)|(?:network|network interface|interface|graphics|video|sound|"
                       r"sd|memory|wifi|wireless|capture) cards?)(?![a-z0-9])")
_TEXTO_CCC = re.compile(r"(?<!\d)\d{4}[ -]?\d{4}[ -]?\d{2}[ -]?\d{10}(?!\d)")


def _nombre_privado_foto(s):
    """¿Ese nombre o texto nombra algo privado (para la foto)? _NOMBRE_PRIVADO y _NOMBRE_PRIVADO_FOTO, sin contar el
    hardware («Tarjeta de red», «Network card»)."""
    p = _HARDWARE.sub(" ", _plegar(s))
    return bool(_NOMBRE_PRIVADO.search(p) or _NOMBRE_PRIVADO_FOTO.search(p) or _TEXTO_CCC.search(str(s or "")))


def _texto_secreto(s):
    """¿Ese texto (leído en la foto o en la ventana) es o nombra algo privado? Contraseñas, claves de API, IBAN, DNI,
    tarjetas, o el nombre de uno de esos campos («Contraseña», «IBAN», «CVV»…)."""
    import peligro
    s = str(s or "").strip()
    if not s:
        return False
    if valor_secreto(s) or texto_privado(s) or nombre_de_contrasena(s) or _nombre_privado_foto(s):
        return True
    if peligro.clave_api(s) or _huele_a_tapado(_tapar(s)):
        return True
    return any(valor_secreto(p) for p in re.split(r"[\s:=]+", s) if p)


def _privada(v, rec):
    """¿La ventana tiene (o puede tener) algo privado a la vista? Entonces no hay foto (paso 8)."""
    if rec["contrasena"] or rec["terminal"] or rec.get("incierto"):
        return True
    if _texto_secreto(v.get("titulo") or ""):
        return True
    for it in rec["items"]:
        if it.get("tapado") or any(str(m).startswith("tapado") for m in it.get("marcas") or ()):
            return True
        for s in (it["nombre"], it["valor"] or ""):
            if _huele_a_tapado(s) or _nombre_privado_foto(s) or nombre_de_contrasena(s) or texto_privado(s):
                return True
    return False


def _se_ve_privado(textos):
    """¿Algo de lo que el lector local ve en la foto es privado? Cada texto y cada fila entera (un «Contraseña:» y lo
    que sigue pueden salir en cajas distintas)."""
    filas = {}
    for t in textos:
        s = str(t.get("text") or "")
        if _texto_secreto(s):
            return True
        filas.setdefault(int(t.get("y") or 0) // FILA_MARCAS, []).append((int(t.get("x") or 0), s))
    return any(_texto_secreto(" ".join(s for _, s in sorted(f))) for f in filas.values())


def _dentro(c, caja):
    """La parte de la caja `c` que cae dentro de la ventana `caja`, o None si es menos de 4×4 px."""
    try:
        x, y, w, h = (int(round(float(z))) for z in c)
    except (TypeError, ValueError):
        return None
    X, Y, W_, H_ = caja
    x0, y0, x1, y1 = max(x, X), max(y, Y), min(x + w, X + W_), min(y + h, Y + H_)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    return (x0, y0, x1 - x0, y1 - y0)


def _item_vista(fuente, caja, nombre):
    return {"camino": None, "papel": "vista", "tipo": "vista", "nombre": nombre, "valor": None, "marcas": [], "zona": "",
            "grupo": 1, "acciones": [], "editable": False, "seleccion": False, "largo": 0, "oculto": False, "activo": True,
            "dfs": 0, "enfocable": False, "marcable": False, "tapado": False, "una_linea": True, "barra": False,
            "caja": caja, "fuente": fuente}


def _juntar_marcas(v, rec, caja, textos, iconos):
    """Las marcas de la foto (§4.1): los elementos de accesibilidad con caja (con o sin nombre), los textos del lector y
    las cajas de iconos, todo en coordenadas de la pantalla y dentro de la ventana. Un texto o icono que se solapa un
    60 % o más con uno de accesibilidad no cuenta (gana el de accesibilidad). Como mucho MAX_MARCAS: primero los de
    accesibilidad que se manejan, luego los iconos, luego los textos y al final los demás de accesibilidad. Numeradas
    en orden de lectura (filas de 12 px)."""
    acc = []
    mudos = [{"camino": m["camino"], "papel": m["papel"], "tipo": "accion", "nombre": "", "valor": None, "marcas": [],
              "zona": "", "grupo": m["grupo"], "acciones": list(m["acciones"]), "editable": False, "seleccion": False,
              "largo": 0, "oculto": m.get("oculto", False), "activo": m["activo"], "dfs": 0,
              "enfocable": m.get("enfocable", False), "marcable": False, "tapado": False, "una_linea": True,
              "barra": m.get("barra", False)} for m in rec.get("mudos") or ()]
    for it in list(rec["items"]) + mudos:
        if it.get("oculto"):
            continue
        n = _nodo(v, it["camino"])
        c = _dentro(n.caja(), caja) if n is not None and n.caja() else None
        if c is not None:
            acc.append(dict(it, caja=c, fuente="accesible"))
    otros = []
    for t in textos:
        nombre = B._plano(_tapar(str(t.get("text") or "")), MAX_NOMBRE)
        c = _dentro((t.get("x"), t.get("y"), t.get("w"), t.get("h")), caja)
        if nombre.strip() and c is not None and not any(_solape(c, a["caja"]) >= 0.6 for a in acc):
            otros.append(_item_vista("texto", c, nombre))
    for ic in iconos:
        c = _dentro(ic, caja)
        if c is not None and not any(_solape(c, a["caja"]) >= 0.6 for a in acc):
            otros.append(_item_vista("icono", c, ""))

    def orden(it):
        return (int(it["caja"][1]) // FILA_MARCAS, int(it["caja"][0]))

    def prioridad(it):
        if it["fuente"] == "accesible":
            return 0 if it["tipo"] in ("accion", "campo") else 3
        return 1 if it["fuente"] == "icono" else 2
    todas = sorted(acc + otros, key=lambda it: (prioridad(it),) + orden(it))[:MAX_MARCAS]
    todas.sort(key=orden)
    for k, it in enumerate(todas, 1):
        it["n"] = k
    return todas


def _papel_marca(it):
    if it["fuente"] == "icono":
        return "icono"
    if it["fuente"] == "texto":
        return "texto"
    if it["tipo"] == "campo" and it["papel"] != "entry":
        return "campo de texto"
    return PAPEL_LLANO.get(it["papel"], it["papel"] or "elemento")


def _texto_marca(it, marcado=False):
    """«botón «Guardar»», «icono sin nombre», «texto «Zoom»» (para la obs, con las marcas de dato; para la foto, sin)."""
    nombre = _limpio(it["nombre"], 40) if it["nombre"].strip() else ""
    papel = _papel_marca(it)
    if not nombre:
        return f"{papel} sin nombre"
    return f"{papel} {B.marcado(nombre, 40)}" if marcado else f"{papel} «{nombre}»"


def _dibujar(lienzo, marcas, caja, esc):
    """Las marcas sobre la foto YA reducida: un recuadro amarillo de 2 px POR FUERA de la caja y una etiqueta amarilla
    con el número en negro, también por fuera (encima; si no cabe, debajo o a la izquierda). Así no tapan lo que hay
    dentro: un icono de 13 px, que es justo lo que la IA tiene que reconocer, quedaría oculto bajo la etiqueta."""
    from PIL import ImageDraw, ImageFont
    d = ImageDraw.Draw(lienzo)
    fuente = ImageFont.load_default()
    W_, H_ = lienzo.size
    X, Y = caja[0], caja[1]
    for it in marcas:
        x, y, w, h = it["caja"]
        x0, y0 = int((x - X) * esc), int((y - Y) * esc)
        x1, y1 = max(x0 + 1, int(round((x - X + w) * esc)) - 1), max(y0 + 1, int(round((y - Y + h) * esc)) - 1)
        bx0, by0, bx1, by1 = max(0, x0 - 2), max(0, y0 - 2), min(W_ - 1, x1 + 2), min(H_ - 1, y1 + 2)
        # (cada lado del recuadro, solo si cabe por fuera: en el borde de la foto ese lado no se dibuja)
        if y0 - 2 >= 0:
            d.rectangle((bx0, y0 - 2, bx1, y0 - 1), fill=COLOR_MARCA)
        if y1 + 2 <= H_ - 1:
            d.rectangle((bx0, y1 + 1, bx1, y1 + 2), fill=COLOR_MARCA)
        if x0 - 2 >= 0:
            d.rectangle((x0 - 2, by0, x0 - 1, by1), fill=COLOR_MARCA)
        if x1 + 2 <= W_ - 1:
            d.rectangle((x1 + 1, by0, x1 + 2, by1), fill=COLOR_MARCA)
        t = str(it["n"])
        l_, a_, r_, b_ = d.textbbox((0, 0), t, font=fuente)
        ew, eh = (r_ - l_) + 4, (b_ - a_) + 4
        if by0 - eh >= 0:
            ex, ey = bx0, by0 - eh
        elif by1 + 1 + eh <= H_:
            ex, ey = bx0, by1 + 1
        elif bx0 - ew >= 0:
            ex, ey = bx0 - ew, by0
        else:                                   # (no cabe por fuera: dentro, arriba a la izquierda)
            ex, ey = x0, y0
        ex, ey = min(max(0, ex), max(0, W_ - ew)), min(max(0, ey), max(0, H_ - eh))
        d.rectangle((ex, ey, ex + ew - 1, ey + eh - 1), fill=COLOR_MARCA)
        d.text((ex + 2 - l_, ey + 2 - a_), t, fill="#000000", font=fuente)


def _foto_reducida(img, marcas, caja):
    """Los bytes JPEG de la foto: lado largo como mucho FOTO_LADO (nunca se agranda), marcas dibujadas DESPUÉS de
    reducir, sobre una imagen RGB nueva (sin EXIF ni nada del original), calidad 80 y si no cabe 60; si aún no cabe en
    FOTO_MAX, lado 768 y 60; si tampoco, None (no hay foto)."""
    from PIL import Image
    W0, H0 = img.size
    for lado, calidad in ((B.FOTO_LADO, B.FOTO_CALIDAD[0]), (B.FOTO_LADO, B.FOTO_CALIDAD[1]), (768, B.FOTO_CALIDAD[1])):
        esc = min(1.0, lado / float(max(W0, H0)))
        tam = (max(1, round(W0 * esc)), max(1, round(H0 * esc)))
        chica = img.resize(tam, Image.LANCZOS) if esc < 1 else img.copy()
        lienzo = Image.new("RGB", tam)
        lienzo.paste(chica)
        chica.close()
        _dibujar(lienzo, marcas, caja, esc)
        buf = io.BytesIO()
        lienzo.save(buf, "JPEG", quality=calidad, optimize=True)
        lienzo.close()
        datos = buf.getvalue()
        buf.close()
        if len(datos) <= B.FOTO_MAX:
            return datos
        del datos
    return None


def _registrar_vista(ctx, vref, v, rec, marcas, caja, ahash):
    """Cada marca, un elemento (eN) de una lectura NUEVA de esa ventana (las de antes se olvidan), y en la ventana lo
    que hace falta para saber después si sigue igual que en la foto (§4.3). Devuelve las e-refs, en orden."""
    ctx.refs.olvidar("e", padre=vref)
    L = _nueva_lectura(ctx)
    erefs = []
    for k, it in enumerate(marcas):
        accesible = it["fuente"] == "accesible"
        eref = ctx.refs.poner("e", (v["clave"], L, "M", it["n"]), _limpio(it["nombre"], 40), "lectura", padre=vref,
                              camino=tuple(it["camino"]) if accesible else None, papel=it["papel"],
                              nombre=it["nombre"] if it["fuente"] != "icono" else "",
                              tipo=it["tipo"] if accesible else "vista", lectura=L, editable=it["editable"],
                              acciones=list(it["acciones"]), seleccion=it["seleccion"], largo=0, indice=k,
                              caja=tuple(it["caja"]), grupo=it.get("grupo"), activo=it["activo"], leido=it["valor"],
                              n=it["n"], fuente=it["fuente"], via="vista")
        erefs.append(eref)
    _ref_ventana(ctx, v, lectura=L, huella=rec["huella"], dialogo=rec["dialogo"], titulo=v["titulo"], via="vista",
                 params={"zona": None, "buscar": "", "zona_ref": None, "via": "vista"}, erefs=list(erefs),
                 marcas_vista={"huella_a11y": rec["huella"], "caja": tuple(caja), "ahash": ahash, "creada": B._reloj(),
                               "items": tuple(dict(it) for it in marcas)})
    return erefs


def _marcas_siguen(ctx, vref, ventrada, v, rec):
    """(§4.3) Antes de pulsar una marca: la accesibilidad de la ventana es la misma que en la foto, la ventana no se ha
    movido más de 2 px, lo que se ve ahora (`huella_vista`) difiere 8 bits o menos y la foto es de hace 120 s como
    mucho. Si algo falla, _Rechazo y las marcas se olvidan. Si no, la «lectura» de las marcas para `_elemento`."""
    mv = ventrada.get("marcas_vista") or {}
    caja = _caja_ok(v["nodo"].caja())
    edad = B._reloj() - mv.get("creada", float("-inf"))
    bien = bool(mv.get("items")) and rec["huella"] == mv.get("huella_a11y") and 0 <= edad <= VIDA_MARCAS \
        and _cerca(caja, mv.get("caja"), 2)
    if bien:
        cap = ESCRITORIO.captura()
        hv = cap.huella_vista(caja) if cap is not None else None
        bien = type(hv) is int and _bits_distintos(hv, mv["ahash"]) <= 8
        if bien:
            # (la huella de 16×16 no ve un aviso claro sobre una ventana clara: antes de un clic por coordenadas, que no
            # haya ninguna ventana encima, igual que antes de la foto)
            encima = cap.encima(v)
            bien = encima is not None and not list(encima)
    if not bien:
        ctx.refs.olvidar("e", padre=vref)
        raise _Rechazo(B.resultado("no_puedo", _t("marcas_cambiadas", ctx.idioma),
                                   f"rechazado: {_CAMBIADA_FOTO} No se ha pulsado nada."))
    return {"items": [dict(it) for it in mv["items"]], "contrasena": False, "terminal": False, "huella": rec["huella"],
            "dialogo": rec["dialogo"], "cortado": False, "parado": False, "nodos": len(mv["items"]), "sin_nombre": 0}


def _tras_la_foto(ctx, v, caja, cap):
    """(paso 11b) Lo mismo que justo antes, pero DESPUÉS de hacer la foto: la ventana sigue delante, en la misma caja,
    sin nada encima y sin nada privado a la vista (otro recorrido entero). None si todo sigue igual; si no, (clave del
    texto para la persona, qué ha cambiado)."""
    ahora = _buscar_ventana(v["clave"])
    if ahora is None or not ahora["activa"] or not _cerca(_caja_ok(ahora["nodo"].caja()), caja, 2):
        return "foto_encima", "la ventana se ha movido o ha dejado de estar delante"
    encima = cap.encima(ahora)
    if encima is None or list(encima):
        return "foto_encima", "ha salido (o puede haber salido) otra ventana encima"
    rec = recorrer(ahora["nodo"], ctx, raiz_papel=ahora["papel"])
    if rec["parado"] or rec["cortado"] or _privada(ahora, rec):
        return "foto_privada", "ha salido un campo de contraseña o algo privado (o no se ha podido comprobar)"
    return None


def _olvidar_lector():
    """El lector local (`ocr.py`) se guarda en memoria las últimas imágenes que ha leído (y lo que ha leído). Tras
    una foto para la IA, se vacía: la imagen de la ventana no se queda en ningún sitio."""
    o = sys.modules.get("ocr")
    if o is None:
        return
    for nombre in ("_open", "_cached"):
        borrar = getattr(getattr(o, nombre, None), "cache_clear", None)
        if callable(borrar):
            try:
                borrar()
            except Exception:  # noqa: BLE001
                pass
    c = getattr(o, "_cache", None)
    if hasattr(c, "clear"):
        try:
            c.clear()
        except Exception:  # noqa: BLE001
            pass


def mirar(args, ctx):
    """(vista) La foto de UNA ventana para la IA que ve: (resultado, FotoVentana | None). Nunca lanza (salvo el cerrojo
    de pruebas). La primera comprobación que falla corta y no hay foto (CONTRATO-VISTA §2.3, pasos 1 a 15)."""
    idioma = B.idioma_de(ctx)
    if not B.vista_encendida():
        # «mirar una ventana» sale apagado de fábrica: el catálogo ya no lo ofrece, y aquí tampoco hay foto por si
        # alguien llega por otro camino
        return (B.resultado("no_puedo", _t("foto_fallo", idioma),
                            "no-puedo: «mirar una ventana» está apagado en esta versión; no se ha hecho ninguna foto. "
                            "Lee la ventana (ventanas.leer), prueba con teclas o pregunta a la persona."), None)
    try:
        if _sesion_wayland(ctx):
            # (CONTRATO-VISTA-WAYLAND) en Wayland TODAS las ventanas van por el cuadro del sistema; nada de recortes
            return _mirar_w(args, ctx)
        return _HILO.hacer(lambda: _mirar(args, ctx), OPS["mirar"]["segundos"])
    except B.PruebaTocaOrdenador:
        raise
    except NoContesta:
        return (B.resultado("no_puedo", _t("foto_fallo", idioma),
                            "no-puedo: la ventana (o la accesibilidad) no contesta a tiempo; no se ha hecho ninguna foto."),
                None)
    except SinAccesibilidad as e:
        return B.resultado("no_puedo", _t(e.clave, idioma), f"no-puedo: {e.clave}."), None
    except _Rechazo as rz:
        return rz.r, None
    except Exception:  # noqa: BLE001  (pase lo que pase: sin foto)
        return B.resultado("fallo", B.t("fallo", idioma), "fallo: error inesperado al mirar la ventana; no hay foto."), None


def _mirar(args, ctx):
    idioma = ctx.idioma
    # 1. solo con un motor que ve imágenes (nunca con la IA integrada)
    vis = _motor_vista(ctx)
    if vis is None:
        return _no(ctx, "foto_sin_vista", "rechazado: " + ("la IA integrada" if getattr(ctx, "local", False) else
                                                           "este servicio de IA") +
                   " no ve imágenes: no hay fotos de ventanas. Lee la ventana, prueba con teclas o pregunta a la persona.")
    servicio = vis["servicio"]
    a, motivo = validar("mirar", args, ctx)
    if motivo:
        return B.rechazado(motivo, ctx), None
    falta = _disponible(ctx)
    if falta:
        return falta, None
    if ctx.parar():
        return B.resultado("fallo", B.t("parado", idioma), "parado: el alumno ha pulsado Parar; no hay foto."), None
    # 2. la ventana de la referencia, y que siga abierta
    vref = a["ventana"]
    ventrada, motivo = _ventana_de(ctx, vref)
    if motivo:
        return B.resultado("no_puedo", _t("ventana_desconocida", idioma, ref=vref), "rechazado: " + motivo), None
    v = _buscar_ventana(ventrada["valor"], _escanear())
    if v is None or v["app_id"] != ventrada.get("app_id"):
        ctx.refs.olvidar("e", padre=vref)
        return (B.resultado("no_puedo", _t("ventana_cerrada", idioma, app=ventrada["vista"]),
                            f"rechazado: la ventana {vref} ({B.marcado(ventrada['vista'], 60)}) ya no está abierta."), None)
    app = B.marcado(v["app"], 60)
    # 3. nunca: terminales, cuadros del sistema, programas vedados, el escritorio y sus paneles, ajustes, esta app
    if _es_terminal(v["app_id"]) or B.app_vedada(v["app_id"], "manejar") == "app_terminal":
        return _no(ctx, "foto_terminal", f"rechazado: «{app}» es una terminal: de una terminal no hay fotos (puede haber "
                                         "claves a la vista). Léela con «leer».")
    if v["sistema"] or B.app_vedada(v["app_id"], "ver") or v.get("ajustes") or v["papel"] in _ESCRITORIO_PAPEL \
            or _ESCRITORIOS.search(_plegar(f"{v['app_id']} {v['app']}")) \
            or _MARCA_PROPIA.search(f"{v['app']} {v['app_id']} {v['titulo'] or ''}") \
            or _es_propia(v["pid"], _raices_propias()):
        return _no(ctx, "foto_no", f"rechazado: a «{app}» no se le hacen fotos (es del sistema, del escritorio, unos "
                                   "ajustes o esta misma app).")
    # 4. el permiso de LEER esa aplicación (el de manejar no hace falta; el de foto, aparte, más abajo)
    falta = _permiso_app(ctx, v, "ver")
    if falta:
        return falta, None
    # 5. solo la ventana de delante
    if not v["activa"]:
        return _no(ctx, "foto_delante", f"necesita-alumno: la ventana {vref} («{app}») no está delante; solo se hace "
                                        "foto de la de delante. Pide a la persona que la ponga delante y vuelve a "
                                        "pedirlo.", "necesita_alumno", nombre=v["app"])
    # 6. dónde está, de verdad, en la pantalla
    caja = _caja_ok(v["nodo"].caja())
    if caja is None or not _coordenadas_fiables(ctx, v):
        return _no(ctx, "foto_donde", "no-puedo: no se sabe dónde está esa ventana en la pantalla (en Wayland solo se "
                                      "sabe de los programas X11): no hay foto. Léela con «leer».")
    # 7. la pantalla no la está usando otra parte de la app
    if pantalla_ajena():
        return _no(ctx, "foto_pantalla", "no-puedo: la pantalla la está compartiendo otra parte de la app (una "
                                         "práctica): mientras tanto no hay fotos.")
    # 8. la ventana ENTERA, sin nada privado
    rec = recorrer(v["nodo"], ctx, raiz_papel=v["papel"])
    if rec["parado"]:
        return B.resultado("fallo", B.t("parado", idioma), "parado: el alumno ha pulsado Parar; no hay foto."), None
    if _privada(v, rec):
        ctx.refs.olvidar("e", padre=vref)
        return _no(ctx, "foto_privada", f"rechazado: «{app}» tiene un campo de contraseña o algo privado (o tapado) a "
                                        "la vista: no hay foto. Si hace falta, que lo haga la persona.")
    if rec["cortado"]:
        return _no(ctx, "foto_grande", f"rechazado: «{app}» es demasiado grande para comprobarla entera antes de la "
                                       "foto: no hay foto. Léela por zonas con «leer».")
    # 9. el permiso de FOTO de esa aplicación hacia ESE motor
    p = B.permiso_foto(v["app_id"], servicio, ctx)
    if p == "nunca":
        return _no(ctx, "foto_no", f"rechazado: a «{app}» no se le hacen fotos.")
    if p != "si":
        tarjeta = B.tarjeta_foto(v["app_id"], v["app"], servicio, B.nombre_de_motor(servicio), idioma)
        return (B.resultado("necesita_permiso", tarjeta["texto"],
                            f"pide-permiso: falta el permiso de FOTO de «{app}» hacia {B.nombre_de_motor(servicio)}. No "
                            "se ha hecho ninguna foto.", permiso=tarjeta), None)
    # 10. justo antes: sigue delante, en el mismo sitio, y nada encima
    _comprobar_parar(ctx)
    if _cancelado():
        raise NoContesta()
    ahora = _buscar_ventana(v["clave"])
    if ahora is None or not ahora["activa"]:
        return _no(ctx, "foto_delante", f"necesita-alumno: la ventana {vref} ya no está delante; no hay foto.",
                   "necesita_alumno", nombre=v["app"])
    if not _cerca(_caja_ok(ahora["nodo"].caja()), caja, 2):
        return _no(ctx, "foto_encima", "no-puedo: la ventana se ha movido justo antes de la foto; no hay foto.")
    cap = ESCRITORIO.captura()
    if cap is None:
        return _no(ctx, "foto_fallo", "no-puedo: en este escritorio no se puede hacer la foto (falta la vía de GNOME).")
    encima = cap.encima(ahora)
    if encima is None or list(encima):
        return _no(ctx, "foto_encima", "no-puedo: hay (o puede haber) otra ventana encima: no hay foto.")
    # 11. la foto de ESA caja (y nada más)
    if _cancelado():
        raise NoContesta()
    f = png = img = None
    try:
        f = cap.foto(caja)
        png = f.get("png") if isinstance(f, dict) else None
        if type(png) is not bytes or not png or tuple(f.get("caja") or ()) != caja:
            return _no(ctx, "foto_fallo", "fallo: la foto no ha salido; no hay foto.", "fallo")
        # 11b. DESPUÉS de la foto, todo otra vez: abrir la sesión de pantalla puede tardar segundos, y en ese rato la
        # persona puede cambiar de ventana o salir otra encima (o un campo de contraseña). Si algo ha cambiado, se tira.
        cambio = _tras_la_foto(ctx, v, caja, cap)
        if cambio:
            return _no(ctx, cambio[0], f"no-puedo: {cambio[1]} mientras se hacía la foto: se ha tirado sin mandarla.")
        from PIL import Image
        with Image.open(io.BytesIO(png)) as abierta:
            img = abierta.convert("RGB")
        if img.size != (caja[2], caja[3]):
            return _no(ctx, "foto_fallo", "fallo: la foto no es del tamaño de la ventana; no hay foto.", "fallo")
        textos = [t for t in (f.get("textos") or []) if isinstance(t, dict)]
        # 12. lo que se VE: si el lector local ve algo privado, la foto se tira
        if _se_ve_privado(textos):
            return _no(ctx, "foto_se_ve", f"rechazado: en la foto de «{app}» se ve algo privado: se ha tirado sin "
                                          "mandarla. Si hace falta, que lo haga la persona.")
        ahash = _ahash(img)                  # (de la foto tal cual, ANTES de dibujar nada)
        # 13. las marcas
        marcas = _juntar_marcas(v, rec, caja, textos, [i for i in (f.get("iconos") or []) if len(tuple(i)) == 4])
        # 14. reducir y dibujar
        datos = _foto_reducida(img, marcas, caja)
        if datos is None:
            return _no(ctx, "foto_pesada", "no-puedo: la foto sale demasiado grande incluso reducida: no se manda.")
        erefs = _registrar_vista(ctx, vref, v, rec, marcas, caja, ahash)
        # 15. la FotoVentana (lo único que lleva los bytes)
        foto = B.FotoVentana(datos, app_id=v["app_id"], app=v["app"], motor=servicio, ventana=vref,
                             marcas=tuple({"n": it["n"], "ref": e, "texto": _texto_marca(it)}
                                          for it, e in zip(marcas, erefs)))
        del datos
    finally:
        if img is not None:
            img.close()
        if isinstance(f, dict):
            f["png"] = None
        del png
        _olvidar_lector()
    partes =[f"{it['n']} = {e} {_texto_marca(it, marcado=True)}" for it, e in zip(marcas, erefs)]
    cab = f"Foto de la ventana {app} con {len(marcas)} marcas (número = elemento):"
    sitio = max(200, _tope_obs(ctx) - _SITIO_PUENTE - len(cab))
    linea_m = ""
    for k, s in enumerate(partes):
        resto = f" · … (y {len(partes) - k} más)"
        if len(linea_m) + len(s) + 3 + len(resto) > sitio:
            linea_m += resto
            break
        linea_m += (" · " if linea_m else "") + s
    obs = cab + "\n" + (linea_m or "(ninguna marca: no hay nada que se pueda pulsar por número)")
    return (B.resultado("hecho", _t("foto_hecha", idioma, nombre=v["app"]), obs,
                        refs={e: _limpio(it["nombre"], 40) or _papel_marca(it) for it, e in zip(marcas, erefs)}),
            foto)


def _pista_mirar(ctx, vref, v, rec):
    """(§7) La pista del final de una lectura con menos de 3 elementos con nombre (nunca en una ventana del sistema,
    de una terminal o con contraseña)."""
    if v["sistema"] or _es_terminal(v["app_id"]) or rec.get("contrasena") or rec.get("terminal"):
        return ""
    if len([it for it in rec["items"] if it["nombre"].strip()]) >= 3:
        return ""
    if not B.vista_encendida():      # (apagado de fábrica: no se ofrece lo que no existe)
        return "Hay poco que leer aquí: prueba con teclas (ventanas.tecla) o pregunta a la persona."
    if getattr(ctx, "local", False):
        return ("Hay poco que leer aquí y la IA integrada no ve imágenes: prueba con teclas (ventanas.tecla) o pregunta "
                "a la persona.")
    vis = _motor_vista(ctx)
    if vis is None:
        return ("Hay poco que leer aquí y tu servicio de IA no ve imágenes: prueba con teclas (ventanas.tecla) o "
                "pregunta a la persona.")
    return ('Hay poco que leer aquí. Puedes mirarla: {"op":"ventanas.mirar","ventana":"' + vref +
            '","pregunta":"<qué buscas>"} (pide permiso; la foto va a ' + B.nombre_de_motor(vis["servicio"]) + ").")


# ================================================================ 16. (vista en Wayland) MIRAR POR EL CUADRO DEL SISTEMA
# CONTRATO-VISTA-WAYLAND. En Wayland un programa no sabe dónde está una ventana ni puede fotografiar la pantalla por su
# cuenta: la imagen la da el portal del escritorio (`pc_captura`). El sistema enseña SU cuadro, la persona elige UNA
# ventana y llega la imagen de esa ventana sola (aunque tenga otra encima). Se hacen todas las comprobaciones de
# siempre ANTES del cuadro (permisos, privacidad) y DESPUÉS de la foto (privacidad otra vez, lo que se ve), y además se
# comprueba con el lector local que la imagen es de la ventana pedida. Las marcas salen de la propia imagen; solo se
# pulsan las que casan POR NOMBRE con un elemento de accesibilidad, y siempre por su nodo (nunca por sitio).

TIEMPO_W_DESPUES = 20            # s de la fase de después de la foto (por el hilo de la accesibilidad)
MAX_CANDIDATOS_W = 30            # nombres de la ventana que se buscan en la imagen, como mucho
CASAR_MIN = 2                    # nombres que tienen que leerse en la imagen, como poco (con 3 nombres o más)…
CASAR_PARTE = 0.25               # …y esta parte de ellos
PARECIDO_W = 0.8                 # lo que se tienen que parecer un nombre y un texto leído para casar
PARECIDO_PAREJA = 0.9            # lo que se tienen que parecer un texto leído y un elemento para ser pareja
MAX_OTRA_W = 2                   # veces «has elegido otra ventana» por ventana y tarea; luego no se vuelve a pedir
# nombres que tiene casi cualquier ventana: no sirven para saber cuál es (ya normalizados con _norma_w; el «·» del
# catalán lo quita B._plegar, así que «Cancel·lar» queda «cancellar», y «Cancel-lar», «cancel lar»)
_GENERICOS_W = frozenset(("cerrar", "close", "tancar", "minimizar", "minimize", "minimise", "minimitzar", "maximizar",
                          "maximize", "maximise", "maximitzar", "restaurar", "restore", "menu", "aceptar", "ok",
                          "cancelar", "cancel", "cancel lar", "cancellar", "si", "no", "yes", "ayuda", "help", "ajuda",
                          "archivo",
                          "file", "fitxer", "editar", "edit", "ver", "view", "veure"))
_PARTIR_TITULO = re.compile(r" - | — | – | \| |: ")
# (remate, revisión de privacidad) Sin leer el título, unos pocos nombres que casan no bastan: otra ventana de OTRO
# programa puede tener «Nuevo», «Guardar», «Buscar»… Sin el título hace falta más de la mitad de los nombres, y al
# menos uno que no sea una palabra corriente de botones y menús (o de títulos: «editor», «notas», «sin título»…).
CASAR_MIN_SIN_TITULO = 3
CASAR_PARTE_SIN_TITULO = 0.5
LARGO_PARTE_TITULO = 6           # un trozo del título solo cuenta si tiene estas letras o más y no es corriente
_COMUNES_W = frozenset((
    "nuevo", "nueva", "abrir", "guardar", "guardar como", "buscar", "opciones", "ajustes", "preferencias", "imprimir",
    "copiar", "pegar", "cortar", "deshacer", "rehacer", "salir", "inicio", "atras", "siguiente", "anterior", "enviar",
    "herramientas", "insertar", "formato", "vista", "exportar", "importar", "compartir", "eliminar", "borrar",
    "actualizar", "descargar", "subir", "favoritos", "historial", "propiedades", "seleccionar todo", "mensaje",
    "new", "open", "save", "save as", "search", "find", "options", "settings", "preferences", "print", "copy", "paste",
    "cut", "undo", "redo", "quit", "exit", "home", "back", "next", "previous", "send", "tools", "insert", "format",
    "export", "import", "share", "delete", "remove", "refresh", "download", "upload", "favorites", "history",
    "properties", "select all", "message",
    "nou", "nova", "obrir", "desar", "desa", "cercar", "opcions", "configuracio", "imprimir", "enganxar", "copiar",
    "retallar", "desfer", "refer", "sortir", "enrere", "seguent", "eines", "inserir", "exportar", "importar",
    "esborrar", "actualitzar", "baixar", "pujar", "missatge",
    "editor", "documento", "document", "notas", "notes", "texto", "text", "ventana", "finestra", "window",
    "sin titulo", "sense titol", "untitled", "principal", "main"))


def _sesion_wayland(ctx):
    """¿Es una sesión Wayland? (si no se puede saber: no, y entonces la vía de siempre)."""
    try:
        return B.capacidades(B.idioma_de(ctx))["sesion"] == "wayland"
    except B.PruebaTocaOrdenador:
        raise
    except Exception:  # noqa: BLE001
        return False


def _clave_w(ctx, v):
    """La clave de la sesión del cuadro del sistema: una por tarea y ventana."""
    return ("w", id(ctx.refs), v["clave"])


def _parar_w(ctx):
    """La función `parar` para `pc_captura.tomar`: True con Parar, o con el interruptor apagado (`ctx.encendido`, si lo
    pone quien llama). Si algo lanza, para (es lo seguro)."""
    def parar():
        try:
            if ctx.parar():
                return True
            f = getattr(ctx, "encendido", None)
            return bool(callable(f) and not f())
        except B.PruebaTocaOrdenador:
            raise
        except Exception:  # noqa: BLE001
            return True
    return parar


def _aviso_w(ctx, nombre_w):
    """La función `avisar` para `pc_captura.tomar`: justo antes del cuadro, la frase «elige X» por `ctx.avisar` (si
    quien llama lo pone). Nunca lanza."""
    def avisar():
        try:
            f = getattr(ctx, "avisar", None)
            if callable(f):
                f(_t("w_antes_cuadro", B.idioma_de(ctx), nombre=nombre_w))
        except B.PruebaTocaOrdenador:
            raise
        except Exception:  # noqa: BLE001
            pass
    return avisar


def _cerrar_w(clave):
    """Cierra la sesión del cuadro del sistema de esa clave (si no hay, no pasa nada)."""
    import pc_captura
    try:
        pc_captura.cerrar(clave)
    except B.PruebaTocaOrdenador:
        raise
    except Exception:  # noqa: BLE001
        pass


def _memoria_w(ctx):
    """Lo que recuerda la tarea de los cuadros del sistema (§3.5): "w_no" y "w_otra"."""
    e = _tarea(ctx)
    with _CERROJO_TAREAS:
        e.setdefault("w_no", set())
        e.setdefault("w_otra", {})
        e.setdefault("w_tope", {})
    return e


# --- ¿es la ventana pedida? (puro, §3.3)

def _norma_w(s):
    """Para comparar: sin acentos, en minúsculas, y todo lo que no sea letra o cifra, un espacio."""
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", B._plegar(s))).strip()


def _candidatos_w(rec):
    """Los nombres de la ventana que se buscan en la imagen: visibles, sin tapar, de 3 a 40 letras (3 de ellas de la a a
    la z), sin los de cualquier ventana, sin repetir y como mucho MAX_CANDIDATOS_W."""
    out = []
    for it in rec.get("items") or ():
        if it.get("oculto") or it.get("tapado"):
            continue
        n = _norma_w(it.get("nombre"))
        if not 3 <= len(n) <= 40 or len(re.findall(r"[a-z]", n)) < 3 or n in _GENERICOS_W or n in out:
            continue
        out.append(n)
        if len(out) >= MAX_CANDIDATOS_W:
            break
    return out


def _partes_titulo(T):
    """El título entero y cada trozo («Notas - Editor X» → «notas editor x», «notas», «editor x»), de 4 letras o más."""
    T = str(T or "")
    entero = _norma_w(T)
    out = [entero] if entero else []
    for trozo in _PARTIR_TITULO.split(T):
        n = _norma_w(trozo)
        if len(n) >= 4 and n not in out:
            out.append(n)
    return out


def _piezas_w(textos):
    """Lo que el lector ha leído en la imagen: cada texto y, por cada fila, los de esa fila juntos (de izquierda a
    derecha), todo normalizado."""
    piezas, filas = [], {}
    for t in textos or ():
        if not isinstance(t, dict):
            continue
        s = str(t.get("text") or "")
        n = _norma_w(s)
        if not n:
            continue
        piezas.append(n)
        try:
            x, y = int(t.get("x") or 0), int(t.get("y") or 0)
        except (TypeError, ValueError):
            x = y = 0
        filas.setdefault(y // FILA_MARCAS, []).append((x, s))
    for fila in filas.values():
        n = _norma_w(" ".join(s for _, s in sorted(fila, key=lambda p: p[0])))
        if n and n not in piezas:
            piezas.append(n)
    return piezas


def _parecido_w(a, b):
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def _casa_w(n, piezas):
    """¿El nombre `n` se lee en alguna pieza? Igual; o dentro como palabras enteras (con 4 letras o más); o muy
    parecido (PARECIDO_W)."""
    if not n:
        return False
    for p in piezas:
        if n == p:
            return True
        if len(n) >= 4 and f" {n} " in f" {p} ":
            return True
        if len(n) >= 4 and len(p) >= 3 and _parecido_w(n, p) >= PARECIDO_W:
            return True
    return False


def _titulo_casa(titulo, piezas):
    """¿Se lee el título de la ventana en la imagen? El título entero (dentro de un texto solo si es largo y no es una
    palabra corriente), o un trozo suyo («Lienzo» de «Lienzo - Dibujo») que se lea TAL CUAL como un texto suelto, con
    LARGO_PARTE_TITULO letras o más y que no sea corriente. Así «Notas» de «Sin título - Notas» no casa con un texto
    «Notas de la reunión» de otra ventana."""
    T = _norma_w(titulo)
    if not T:
        return False
    for p in _partes_titulo(titulo):
        if p != T and (len(p) < LARGO_PARTE_TITULO or p in _COMUNES_W):
            continue
        if p == T and len(p) >= 8 and p not in _COMUNES_W and _casa_w(p, piezas):
            return True
        if any(p == q or (len(p) >= 4 and len(q) >= 3 and _parecido_w(p, q) >= PARECIDO_W) for q in piezas):
            return True
    return False


def _es_la_pedida(v, rec, textos, otras):
    """(veredicto, m, k, falta): "si", "otra" o "sin_comprobar". `k` nombres de la ventana (y su título), `m` los que
    se leen en la imagen, `falta` los que hacían falta. Si se lee «Scripts ASIX» (la ventana de esta app) o el título de
    OTRA ventana y no el de la pedida, «otra» sin más (0, 0, 0). Sin leer el título hace falta más (más de la mitad de
    los nombres y uno que no sea corriente); si no, «sin_comprobar». Una ventana casi sin nombres solo vale si se lee su
    título."""
    titulo = v.get("titulo") or ""
    piezas = _piezas_w(textos)
    if _MARCA_PROPIA.search(" ".join(piezas)) and not _MARCA_PROPIA.search(titulo):
        return "otra", 0, 0, 0                     # (es la ventana de esta misma app: nunca es la pedida)
    C = _candidatos_w(rec)
    T = _norma_w(titulo)
    titulo_casa = _titulo_casa(titulo, piezas)
    if not titulo_casa:
        for u in otras or ():
            U = _norma_w(u.get("titulo") or "")
            if len(U) >= 6 and (not T or (U not in T and T not in U)) and any(U in p for p in piezas):
                return "otra", 0, 0, 0
    con_titulo = len(T) >= 3 and T not in C
    k = len(C) + (1 if con_titulo else 0)
    casan = [n for n in C if _casa_w(n, piezas)]
    m = len(casan) + (1 if con_titulo and titulo_casa else 0)
    propios = sum(1 for n in casan if n not in _COMUNES_W)
    if k >= 3:
        falta = max(CASAR_MIN, math.ceil(CASAR_PARTE * k))
        if m < falta:
            return "otra", m, k, falta
        if not titulo_casa:
            falta = max(CASAR_MIN_SIN_TITULO, math.ceil(CASAR_PARTE_SIN_TITULO * k))
            if m < falta or not propios:
                return "sin_comprobar", m, k, falta
        return "si", m, k, falta
    if k in (1, 2):
        return ("si" if titulo_casa or (k == 2 and m == 2 and propios) else "sin_comprobar"), m, k, 2
    return "sin_comprobar", 0, 0, 2


# --- las marcas de la imagen (§4)

def _marcas_w(rec, textos, img):
    """Las marcas, sacadas SOLO de la imagen: los textos del lector y las cajas de iconos que no caen sobre un texto,
    en píxeles de la imagen. Un texto que casa por nombre con UN solo elemento de accesibilidad «accion» (y ese
    elemento con ese texto solo) es su pareja: toma todo del elemento y se podrá pulsar (por su nodo). Como mucho
    MAX_MARCAS (primero las de pareja, luego los iconos, luego los textos), numeradas en orden de lectura."""
    ancho, alto = img.size
    zona = (0, 0, ancho, alto)
    txt = []
    for t in textos or ():
        if not isinstance(t, dict):
            continue
        nombre = B._plano(_tapar(str(t.get("text") or "")), MAX_NOMBRE)
        c = _dentro((t.get("x"), t.get("y"), t.get("w"), t.get("h")), zona)
        if nombre.strip() and c is not None:
            txt.append((c, nombre))
    cajas_t = []
    for t in textos or ():
        try:
            cajas_t.append({"x": int(t["x"]), "y": int(t["y"]), "w": int(t["w"]), "h": int(t["h"])})
        except (TypeError, ValueError, KeyError):
            continue
    iconos = []
    for ic in _iconos(img, cajas_t):
        c = _dentro(ic, zona)
        if c is not None and not any(_solape(c, tc) >= 0.6 for tc, _ in txt):
            iconos.append(c)
    acc = [it for it in rec.get("items") or () if it.get("tipo") == "accion" and not it.get("oculto")
           and _norma_w(it.get("nombre"))]

    def casan(a, b):
        na, nb = _norma_w(a), _norma_w(b)
        if not na or not nb:
            return False
        return na == nb or (len(na) >= 4 and len(nb) >= 4
                            and difflib.SequenceMatcher(None, na, nb, autojunk=False).ratio() >= PARECIDO_PAREJA)
    de_texto = [[j for j, it in enumerate(acc) if casan(nombre, it["nombre"])] for _, nombre in txt]
    de_item = {}
    for i, js in enumerate(de_texto):
        for j in js:
            de_item.setdefault(j, []).append(i)
    marcas = []
    for i, (c, nombre) in enumerate(txt):
        js = de_texto[i]
        if len(js) == 1 and len(de_item[js[0]]) == 1:          # (solo UNO a UNO: dos «Cerrar» → ninguno)
            marcas.append(dict(acc[js[0]], caja=c, fuente="accesible"))
        else:
            marcas.append(_item_vista("texto", c, nombre))
    marcas += [_item_vista("icono", c, "") for c in iconos]

    def orden(it):
        return (int(it["caja"][1]) // FILA_MARCAS, int(it["caja"][0]))

    def grupo(it):
        return {"accesible": 0, "icono": 1}.get(it["fuente"], 2)
    todas = sorted(marcas, key=lambda it: (grupo(it),) + orden(it))[:MAX_MARCAS]
    todas.sort(key=orden)
    for k, it in enumerate(todas, 1):
        it["n"] = k
    return todas


def _registrar_vista_w(ctx, vref, v, rec, marcas):
    """Una lectura NUEVA de la ventana (las de antes se olvidan) en la que SOLO las marcas con pareja tienen e-ref
    (`via="vista_w"`): las demás no tienen nada que pulsar. Devuelve las e-refs en el orden de las marcas ("" las sin
    pareja)."""
    ctx.refs.olvidar("e", padre=vref)
    L = _nueva_lectura(ctx)
    erefs, con_pareja = [], []
    for k, it in enumerate(marcas):
        if it["fuente"] != "accesible":
            erefs.append("")
            continue
        eref = ctx.refs.poner("e", (v["clave"], L, "M", it["n"]), _limpio(it["nombre"], 40), "lectura", padre=vref,
                              camino=tuple(it["camino"]), papel=it["papel"], nombre=it["nombre"], tipo=it["tipo"],
                              lectura=L, editable=it["editable"], acciones=list(it["acciones"]),
                              seleccion=it["seleccion"], largo=0, indice=k, caja=tuple(it["caja"]), grupo=it.get("grupo"),
                              activo=it["activo"], leido=it["valor"], n=it["n"], fuente="accesible", via="vista_w")
        erefs.append(eref)
        con_pareja.append(it)
    _ref_ventana(ctx, v, lectura=L, huella=rec["huella"], dialogo=rec["dialogo"], titulo=v["titulo"], via="vista_w",
                 params={"zona": None, "buscar": "", "zona_ref": None, "via": "vista_w"}, erefs=list(erefs),
                 marcas_vista={"huella_a11y": rec["huella"], "creada": B._reloj(),
                               "items": tuple(dict(it) for it in con_pareja)})
    return erefs


def _marcas_siguen_w(ctx, vref, ventrada, v, rec):
    """(§4.3) Antes de pulsar una marca de una foto de Wayland: la accesibilidad es la misma que en la foto y la foto es
    de hace VIDA_MARCAS s como mucho. Nada de la pantalla (no hay captura local: se pulsa por el nodo, no por sitio).
    Si algo falla, _Rechazo y las marcas se olvidan; si no, la «lectura» de las marcas para `_elemento`."""
    mv = ventrada.get("marcas_vista") or {}
    edad = B._reloj() - mv.get("creada", float("-inf"))
    if not (mv.get("items") and rec["huella"] == mv.get("huella_a11y") and 0 <= edad <= VIDA_MARCAS):
        ctx.refs.olvidar("e", padre=vref)
        raise _Rechazo(B.resultado("no_puedo", _t("marcas_cambiadas", ctx.idioma),
                                   f"rechazado: {_CAMBIADA_FOTO} No se ha pulsado nada."))
    return {"items": [dict(it) for it in mv["items"]], "contrasena": False, "terminal": False, "huella": rec["huella"],
            "dialogo": rec["dialogo"], "cortado": False, "parado": False, "nodos": len(mv["items"]), "sin_nombre": 0,
            "incierto": bool(rec.get("incierto")), "vista": True}


# --- lo que se dice cuando el cuadro del sistema no da la foto (§3.4)

_NO_W = {
    "dijo_no": ("no_puedo", "w_dijo_no", "no-puedo: la persona no ha compartido ninguna ventana en el cuadro del sistema "
                                         "(o lo ha cerrado). No insistas: pregúntale o sigue sin mirar."),
    "tope_cuadro": ("no_puedo", "w_tope_cuadro", "no-puedo: la persona no ha elegido ninguna ventana en {tope} s; no hay "
                                                 "foto."),
    "parado": ("fallo", "parado", "parado: el alumno ha pulsado Parar (o ha apagado el interruptor); no hay foto."),
    "cerrada": ("no_puedo", "w_cerrada", "no-puedo: el sistema ha dejado de compartir la ventana (la persona ha pulsado "
                                         "parar o la ventana se ha cerrado); no hay foto."),
    "no_es_ventana": ("no_puedo", "w_no_es_ventana", "no-puedo: el sistema no ha dado UNA ventana sola; no hay foto."),
    "ocupado": ("no_puedo", "w_ocupado", "no-puedo: ya hay otra mirada en marcha; no hay foto."),
    "sin_lector": ("no_puedo", "w_sin_lector", "no-puedo: no se ha podido leer la imagen con el lector local para "
                                               "comprobarla; se ha tirado sin mandarla."),
}
_NO_W_FALLO = ("fallo", "foto_fallo", "fallo: no ha llegado una imagen buena de la ventana; no hay foto.")
_SIGUE_W = frozenset(("sin_imagen", "imagen_mala", "ocupado"))   # (con estos motivos la sesión sigue viva)


def _no_w(ctx, plan, motivo):
    """El resultado cuando `pc_captura.tomar` no da imagen, y lo que pasa con la memoria y la sesión."""
    import pc_captura
    estado, clave, obs = _NO_W.get(motivo, _NO_W_FALLO)
    if motivo == "dijo_no":
        mem = _memoria_w(ctx)
        with _CERROJO_TAREAS:
            mem["w_no"].add(plan["v"]["clave"])
    elif motivo == "tope_cuadro":                  # (dejar pasar el cuadro también cuenta: no se pide sin límite)
        mem = _memoria_w(ctx)
        with _CERROJO_TAREAS:
            mem["w_tope"][plan["v"]["clave"]] = mem["w_tope"].get(plan["v"]["clave"], 0) + 1
    if motivo not in _SIGUE_W:
        _cerrar_w(plan["clave"])
    texto = B.t("parado", ctx.idioma) if clave == "parado" else _t(clave, ctx.idioma)
    return B.resultado(estado, texto, obs.format(tope=f"{pc_captura.TOPE_CUADRO:g}")), None


# --- las tres fases (§3.2)

def _parado_w(ctx):
    return B.resultado("fallo", B.t("parado", ctx.idioma), "parado: el alumno ha pulsado Parar; no hay foto."), None


def _mirar_w_antes(args, ctx):
    """Fase A (por el hilo de la accesibilidad): todo lo de ANTES del cuadro del sistema. (resultado, None) si algo
    falla; si no, el plan {"v", "vref", "rec", "app", "servicio", "clave", "nombre_w"}."""
    import pc_captura
    idioma = ctx.idioma
    # A1. solo con un motor que ve imágenes (nunca con la IA integrada)
    vis = _motor_vista(ctx)
    if vis is None:
        return _no(ctx, "foto_sin_vista", "rechazado: " + ("la IA integrada" if getattr(ctx, "local", False) else
                                                           "este servicio de IA") +
                   " no ve imágenes: no hay fotos de ventanas. Lee la ventana, prueba con teclas o pregunta a la persona.")
    servicio = vis["servicio"]
    a, motivo = validar("mirar", args, ctx)
    if motivo:
        return B.rechazado(motivo, ctx), None
    falta = _disponible(ctx)
    if falta:
        return falta, None
    if ctx.parar():
        return _parado_w(ctx)
    # A2. el cuadro del sistema existe en este escritorio
    d = pc_captura.disponible(idioma)
    d = d if isinstance(d, dict) else {}
    if not d.get("hay"):
        return (B.resultado("no_puedo", d.get("texto") or _t("foto_fallo", idioma),
                            f"no-puedo: en este escritorio no se pueden mirar ventanas ({d.get('motivo') or 'sin_portal'}): "
                            "no hay foto. Léela con «leer»."), None)
    # A3. la ventana de la referencia, y que siga abierta (del mismo programa)
    vref = a["ventana"]
    ventrada, motivo = _ventana_de(ctx, vref)
    if motivo:
        return B.resultado("no_puedo", _t("ventana_desconocida", idioma, ref=vref), "rechazado: " + motivo), None
    v = _buscar_ventana(ventrada["valor"], _escanear())
    if v is None or v["app_id"] != ventrada.get("app_id"):
        ctx.refs.olvidar("e", padre=vref)
        vieja = ("w", id(ctx.refs), ventrada["valor"])      # (si se compartía, ya no hay nada que compartir)
        if pc_captura.abierta(vieja):
            _cerrar_w(vieja)
        return (B.resultado("no_puedo", _t("ventana_cerrada", idioma, app=ventrada["vista"]),
                            f"rechazado: la ventana {vref} ({B.marcado(ventrada['vista'], 60)}) ya no está abierta."), None)
    app = B.marcado(v["app"], 60)
    # A4. nunca: terminales, cuadros del sistema, programas vedados, el escritorio y sus paneles, ajustes, esta app
    if _es_terminal(v["app_id"]) or B.app_vedada(v["app_id"], "manejar") == "app_terminal":
        return _no(ctx, "foto_terminal", f"rechazado: «{app}» es una terminal: de una terminal no hay fotos (puede haber "
                                         "claves a la vista). Léela con «leer».")
    if v["sistema"] or B.app_vedada(v["app_id"], "ver") or v.get("ajustes") or v["papel"] in _ESCRITORIO_PAPEL \
            or _ESCRITORIOS.search(_plegar(f"{v['app_id']} {v['app']}")) \
            or _MARCA_PROPIA.search(f"{v['app']} {v['app_id']} {v['titulo'] or ''}") \
            or _es_propia(v["pid"], _raices_propias()):
        return _no(ctx, "foto_no", f"rechazado: a «{app}» no se le hacen fotos (es del sistema, del escritorio, unos "
                                   "ajustes o esta misma app).")
    # A5. el permiso de LEER esa aplicación
    falta = _permiso_app(ctx, v, "ver")
    if falta:
        return falta, None
    # A6. no minimizada (NO hace falta que esté delante: la imagen es la ventana aunque tenga otra encima)
    if "iconified" in v["nodo"].estados():
        return _no(ctx, "w_minimizada", f"necesita-alumno: la ventana {vref} está minimizada; de una ventana minimizada no "
                                        "se hace foto.", "necesita_alumno", nombre=v["app"])
    # A7. lo que ya pasó en esta tarea con esta ventana
    mem = _memoria_w(ctx)
    with _CERROJO_TAREAS:
        dijo_no, otras_veces = v["clave"] in mem["w_no"], mem["w_otra"].get(v["clave"], 0)
    if dijo_no:
        return _no(ctx, "w_dijo_no_antes", f"rechazado: en esta tarea la persona ya dijo que no a compartir la ventana "
                                           f"{vref}: no se vuelve a preguntar.")
    if otras_veces >= MAX_OTRA_W:
        return _no(ctx, "w_otra_dos", f"rechazado: en esta tarea la persona ya ha elegido otra ventana {MAX_OTRA_W} veces "
                                      f"para {vref}: no se vuelve a pedir.")
    with _CERROJO_TAREAS:
        sin_elegir = mem["w_tope"].get(v["clave"], 0)
    if sin_elegir >= MAX_OTRA_W:
        return _no(ctx, "w_tope_dos", f"rechazado: en esta tarea la persona ya ha dejado pasar {MAX_OTRA_W} veces el "
                                      f"cuadro del sistema sin elegir ninguna ventana para {vref}: no se vuelve a pedir.")
    # A8. la pantalla no la está usando otra parte de la app
    if pantalla_ajena():
        return _no(ctx, "foto_pantalla", "no-puedo: la pantalla la está compartiendo otra parte de la app (una "
                                         "práctica): mientras tanto no hay fotos.")
    clave = _clave_w(ctx, v)
    # A9. la ventana ENTERA, sin nada privado
    rec = recorrer(v["nodo"], ctx, raiz_papel=v["papel"])
    if rec["parado"]:
        return _parado_w(ctx)
    if _privada(v, rec):
        ctx.refs.olvidar("e", padre=vref)
        if pc_captura.abierta(clave):
            _cerrar_w(clave)
        return _no(ctx, "foto_privada", f"rechazado: «{app}» tiene un campo de contraseña o algo privado (o tapado) a "
                                        "la vista: no hay foto. Si hace falta, que lo haga la persona.")
    if rec["cortado"]:
        return _no(ctx, "foto_grande", f"rechazado: «{app}» es demasiado grande para comprobarla entera antes de la "
                                       "foto: no hay foto. Léela por zonas con «leer».")
    # A10. el permiso de FOTO de esa aplicación hacia ESE motor (antes del cuadro del sistema)
    nombre_w = B._plano(_tapar(v["titulo"] or ""), 60) or v["app"]
    p = B.permiso_foto(v["app_id"], servicio, ctx)
    if p != "si" and pc_captura.abierta(clave):
        # (el permiso de foto se ha quitado mientras la ventana se compartía: se deja de compartir; si lo vuelve a
        # dar, el sistema volverá a preguntar, y la tarjeta ya lo dice)
        _cerrar_w(clave)
    if p == "nunca":
        return _no(ctx, "foto_no", f"rechazado: a «{app}» no se le hacen fotos.")
    if p != "si":
        tarjeta = B.tarjeta_foto(v["app_id"], v["app"], servicio, B.nombre_de_motor(servicio), idioma)
        if not pc_captura.abierta(clave):
            tarjeta["aviso"] = tarjeta["aviso"] + " " + _t("w_aviso_cuadro", idioma, nombre=nombre_w)
        return (B.resultado("necesita_permiso", tarjeta["texto"],
                            f"pide-permiso: falta el permiso de FOTO de «{app}» hacia {B.nombre_de_motor(servicio)}. No "
                            "se ha hecho ninguna foto.", permiso=tarjeta), None)
    return {"v": v, "vref": vref, "rec": rec, "app": app, "servicio": servicio, "clave": clave, "nombre_w": nombre_w}


def _mirar_w_despues(ctx, plan, toma):
    """Fase C (por el hilo de la accesibilidad): todo lo de DESPUÉS de la foto. (resultado, FotoVentana | None, sigue):
    `sigue` dice si la sesión del cuadro del sistema puede seguir viva (§3.4). La imagen se suelta pase lo que pase."""
    from PIL import Image
    idioma = ctx.idioma
    if _cancelado():
        raise NoContesta()
    v, vref, app, servicio = plan["v"], plan["vref"], plan["app"], plan["servicio"]
    img = None
    parar = _parar_w(ctx)
    try:
        # (Parar o el interruptor apagado justo cuando llega la imagen: se tira, y la sesión se cierra)
        if parar():
            return _parado_w(ctx) + (False,)
        # C2. la ventana sigue abierta (la misma, del mismo programa) y sin minimizar
        lista = _escanear()
        v2 = _buscar_ventana(v["clave"], lista)
        if v2 is None or v2["app_id"] != v["app_id"]:
            ctx.refs.olvidar("e", padre=vref)
            return (B.resultado("no_puedo", _t("ventana_cerrada", idioma, app=v["app"]),
                                f"rechazado: la ventana {vref} ({app}) se ha cerrado mientras se elegía en el cuadro del "
                                "sistema; no hay foto."), None, False)
        if "iconified" in v2["nodo"].estados():
            return _no(ctx, "w_minimizada", f"necesita-alumno: la ventana {vref} está minimizada; de una ventana "
                                            "minimizada no se hace foto.", "necesita_alumno", nombre=v["app"]) + (False,)
        # C3. la ventana ENTERA otra vez: la persona pudo abrir algo privado mientras elegía
        rec2 = recorrer(v2["nodo"], ctx, raiz_papel=v2["papel"])
        if rec2["parado"]:
            return _parado_w(ctx) + (False,)
        if rec2["cortado"] or _privada(v2, rec2):
            ctx.refs.olvidar("e", padre=vref)
            return _no(ctx, "foto_privada", f"rechazado: «{app}» tiene ahora un campo de contraseña o algo privado (o no "
                                            "se ha podido comprobar entera): se ha tirado la foto sin mandarla.") + (False,)
        # C4. la imagen se abre y mide lo que dice
        try:
            with Image.open(io.BytesIO(toma.get("png"))) as abierta:
                img = abierta.convert("RGB")
        except Exception:  # noqa: BLE001
            img = None
        if img is None or img.size != (toma.get("ancho"), toma.get("alto")) or min(img.size) < 20:
            return _no(ctx, "foto_fallo", "fallo: la imagen de la ventana no se abre o no mide lo que dice; no hay foto.",
                       "fallo") + (True,)
        textos = [dict(t) for t in (toma.get("textos") or ()) if isinstance(t, dict)]
        # C5. lo que se VE: si el lector local ve algo privado, la foto se tira
        if _se_ve_privado(textos):
            return _no(ctx, "foto_se_ve", f"rechazado: en la foto de «{app}» se ve algo privado: se ha tirado sin "
                                          "mandarla. Si hace falta, que lo haga la persona.") + (False,)
        # C6. ¿es la ventana pedida? (la persona puede haber elegido otra en el cuadro del sistema)
        otras = [u for u in lista if u["clave"] != v2["clave"]]
        veredicto, m, k, falta = _es_la_pedida(v2, rec2, textos, otras)
        if veredicto == "otra":
            mem = _memoria_w(ctx)
            with _CERROJO_TAREAS:
                mem["w_otra"][v["clave"]] = mem["w_otra"].get(v["clave"], 0) + 1
            por = "se lee el título de otra ventana" if k == 0 else \
                f"casan {m} de {k} nombres; hacían falta {falta}"
            return _no(ctx, "w_otra_ventana", f"no-puedo: la imagen compartida no es la de la ventana {vref} ({por}): se "
                                              "ha tirado sin mandarla. Si la persona quiere, vuelve a pedirlo una vez.",
                       nombre=v["app"]) + (False,)
        if veredicto != "si":
            por = "casi no tiene nombres y su título no se lee en la imagen" if k < 3 else \
                f"no se lee su título en la imagen y casan pocos nombres propios suyos ({m} de {k}; sin el título " \
                f"hacían falta {falta}, y uno que no sea una palabra corriente)"
            return _no(ctx, "w_sin_comprobar", f"no-puedo: la ventana {vref} {por}: no se puede comprobar que es suya y "
                                               "se ha tirado sin mandarla. Léela, prueba con teclas o pregunta a la "
                                               "persona.", nombre=v["app"]) + (False,)
        # C7. las marcas, de la propia imagen
        marcas = _marcas_w(rec2, textos, img)
        # C8. reducir y dibujar (lo de siempre)
        ancho, alto = img.size
        datos = _foto_reducida(img, marcas, (0, 0, ancho, alto))
        if datos is None:
            return _no(ctx, "foto_pesada", "no-puedo: la foto sale demasiado grande incluso reducida: no se manda.") \
                + (True,)
        if parar():
            del datos
            return _parado_w(ctx) + (False,)
        # C9. la lectura nueva y la FotoVentana (lo único que lleva los bytes)
        erefs = _registrar_vista_w(ctx, vref, v2, rec2, marcas)
        foto = B.FotoVentana(datos, app_id=v2["app_id"], app=v2["app"], motor=servicio, ventana=vref,
                             marcas=tuple({"n": it["n"], "ref": e,
                                           "texto": _texto_marca(it) + ("" if e else " (solo se ve)")}
                                          for it, e in zip(marcas, erefs)))
        del datos
    finally:
        if img is not None:
            img.close()
        toma["png"] = None
        _olvidar_lector()
    # (§4.4) la obs: número = elemento; las que no tienen pareja «solo se ve»
    partes = [f"{it['n']} = {e} {_texto_marca(it, marcado=True)}" if e else
              f"{it['n']} = solo se ve: {_texto_marca(it, marcado=True)}" for it, e in zip(marcas, erefs)]
    ninguna = " · (en este escritorio ninguna se puede pulsar: si hay que pulsar, díselo a la persona)" \
        if marcas and not any(erefs) else ""
    cab = f"Foto de la ventana {app} con {len(marcas)} marcas (número = elemento; «solo se ve» = no se puede pulsar):"
    sitio = max(200, _tope_obs(ctx) - _SITIO_PUENTE - len(cab)) - len(ninguna)
    linea_m = ""
    for k, s in enumerate(partes):
        resto = f" · … (y {len(partes) - k} más)"
        if len(linea_m) + len(s) + 3 + len(resto) > sitio:
            linea_m += resto
            break
        linea_m += (" · " if linea_m else "") + s
    obs = cab + "\n" + ((linea_m + ninguna) if linea_m else "(ninguna marca: no hay nada que se pueda pulsar por número)")
    return (B.resultado("hecho", _t("foto_hecha", idioma, nombre=v2["app"]), obs,
                        refs={e: _limpio(it["nombre"], 40) or _papel_marca(it) for it, e in zip(marcas, erefs) if e}),
            foto, True)


def _mirar_w(args, ctx):
    """(vista en Wayland) Fase A (antes del cuadro, por el hilo de la accesibilidad), fase B (el cuadro del sistema,
    FUERA de ese hilo: mientras la persona elige, la accesibilidad queda libre) y fase C (después de la foto, por el
    hilo). Pase lo que pase, la imagen de la toma se suelta y el lector local se vacía."""
    import pc_captura
    toma = None
    try:
        plan = _HILO.hacer(lambda: _mirar_w_antes(args, ctx), OPS["mirar"]["segundos"])
        if not isinstance(plan, dict):
            return plan
        clave = plan["clave"]
        # B1. justo antes del cuadro, otra vez (Parar, o el interruptor apagado si quien llama pone ctx.encendido)
        if _parar_w(ctx)():
            return _parado_w(ctx)
        if pantalla_ajena():
            return _no(ctx, "foto_pantalla", "no-puedo: la pantalla la está compartiendo otra parte de la app (una "
                                             "práctica): mientras tanto no hay fotos.")
        # B2. el cuadro del sistema (o, con la sesión de esta tarea y ventana viva, un fotograma nuevo sin cuadro)
        try:
            toma = pc_captura.tomar(clave, parar=_parar_w(ctx), avisar=_aviso_w(ctx, plan["nombre_w"]))
        except B.PruebaTocaOrdenador:
            raise
        except Exception:  # noqa: BLE001  (no debería: pc_captura no lanza)
            toma = None
        if not isinstance(toma, dict) or not toma.get("ok"):
            return _no_w(ctx, plan, toma.get("motivo") if isinstance(toma, dict) else "fallo")
        try:
            r, foto, sigue = _HILO.hacer(lambda: _mirar_w_despues(ctx, plan, toma), TIEMPO_W_DESPUES)
        except B.PruebaTocaOrdenador:
            raise
        except BaseException:
            _cerrar_w(clave)                    # (no contesta, o un error: sin foto y sin sesión)
            raise
        if not sigue:
            _cerrar_w(clave)
        return r, foto
    finally:
        if isinstance(toma, dict):
            toma["png"] = None
        _olvidar_lector()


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
    # (vista) la foto de una ventana para la IA que ve: NO va por `hacer`, solo por `mirar(args, ctx)`
    "mirar": {"nivel": 0, "args": ("ventana", "pregunta"), "segundos": 40},
}
# (vista) otros nombres con los que el modelo pide «mirar»
ALIAS_OPS = {"ver": "mirar", "foto": "mirar", "captura": "mirar", "mira": "mirar"}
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
        if not erefs[n - 1]:
            # (vista en Wayland: una marca sin pareja de accesibilidad se ve en la foto, pero no tiene nada que pulsar)
            return None, f"elemento: la marca {n} de {vref} solo se ve en la foto; no se puede pulsar"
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
    # Una letra, cifra o símbolo suelto (o con Mayúsculas o AltGr) ESCRIBE: eso va por «escribir», que no deja escribir
    # contraseñas, tarjetas ni documentos. Con «tecla», solo atajos (Ctrl+…, Alt+letra) y teclas que no escriben.
    mods = set(partes[:-1])
    if len(partes[-1]) == 1 and partes[-1] != " " and ("altgr" in mods or not mods & {"ctrl", "control", "alt"}):
        return None, ("teclas: una letra, cifra o símbolo suelto escribe; para escribir texto usa «escribir». Con "
                      "«tecla», atajos (ctrl+s, alt+a) o teclas como Return, Tab, Escape, flechas o F5")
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
    if op == "mirar":
        pr, motivo = _texto_ok(args.get("pregunta"), 160, "pregunta")
        if motivo:
            return None, motivo
        out["pregunta"] = pr.strip()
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
    if op == "mirar":
        return _t("d_mirar", idioma, nombre=app)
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
        if e.get("via") == "vista" and not str(e.get("nombre") or "").strip():
            return 2                  # (vista: una marca de foto sin nombre; no se sabe qué hace)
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
    antes_items = (prep.get("rec_a11y") or prep["rec"])["items"]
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
                prep.pop("via_pulsar", None)
                textos.append(_hacer_pulsar(ctx, prep, p["elemento"], e, it))
                primeras.append(f"pulsar {p['elemento']} «{_limpio(it['nombre'], 30)}»"
                                + (f" {prep['via_pulsar']}" if prep.get("via_pulsar") else ""))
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
                antes_sin = prep.get("sin_comprobar")
                prep["sin_comprobar"] = False
                tx, hn = _hacer_elegir(ctx, prep, p["elemento"], e, it, p["opcion"])
                textos.append(tx)
                primeras.append(f"elegir «{_limpio(hn, 30)}» en {p['elemento']} "
                                + ("SIN COMPROBAR (el programa no dice qué opción tiene; mira la lectura nueva o pregunta "
                                   "al alumno)" if prep["sin_comprobar"] else "COMPROBADO"))
                prep["sin_comprobar"] = prep["sin_comprobar"] or bool(antes_sin)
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
    comprobado = all(p["que"] in ("escribir", "elegir") for p in pasos) and not prep.get("sin_comprobar")
    # (los dos se comprueban al hacerlos; una elección que el programa no deja ver, no)
    return _resultado_accion(ctx, prep, texto_ok, "; ".join(primeras), rec, cambios, nuevas,
                             comprobado=True if comprobado else None)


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
    if op == "mirar":
        # (vista) la foto sale solo por su puerta, `mirar(args, ctx)`, que devuelve la FotoVentana aparte: nunca de aquí
        return B.resultado("no_puedo", _t("foto_fallo", idioma), "rechazado: mirar solo va por su puerta.")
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
    # (vista en Wayland) y la sesión del cuadro del sistema «compartir ventana», si hay una (y con ella el aviso de
    # «compartiendo»). Si `pc_captura` no se ha cargado, no se carga.
    try:
        m = sys.modules.get("pc_captura")
        if m is not None:
            m.cerrar_todas()
    except B.PruebaTocaOrdenador:
        raise
    except Exception:  # noqa: BLE001
        pass
