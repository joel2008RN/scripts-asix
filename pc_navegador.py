"""pc_navegador: el «navegador de trabajo» del Asistente en el ordenador del alumno (capacidad E de ENC-PCTODO.md).

QUÉ ES. El Chrome o Chromium instalado en el sistema (nunca uno de snap: ahí no se puede manejar así), lanzado APARTE,
con un perfil NUEVO y vacío dentro de los datos de la app, que se borra al cerrarlo. Nunca es el navegador del alumno:
ni sus pestañas, ni sus sesiones, ni sus contraseñas. Se maneja por `--remote-debugging-pipe` (el protocolo de
depuración de Chrome: mensajes JSON separados por un byte nulo, por dos tuberías que el navegador ve como sus números 3
y 4), solo con la biblioteca estándar: sin bibliotecas y sin abrir ningún puerto de red.
Si en el ordenador no hay un Chrome/Chromium que valga, se lee la página DESCARGÁNDOLA (solo texto y enlaces, sin
ejecutar su código ni rellenar nada) y se dice.

QUÉ PUEDE (catálogo cerrado, `OPS`):
  abrir     una dirección http/https o una página .html de una carpeta del alumno (con su permiso) · nivel 0
  leer      el texto de la página y la lista numerada de enlaces, botones y campos (referencias «e…») · nivel 0
  pulsar    un elemento de la última lectura: un enlace es nivel 0; una casilla o un botón, 1; un botón que envía un
            formulario o que tiene nombre de algo que no se deshace (Enviar, Pagar, Borrar, Guardar…), 2
  escribir  en un campo de texto (nunca en campos de contraseña, códigos o tarjetas: eso es del alumno) · nivel 1
  elegir    una opción de una lista · nivel 1
  enviar    el formulario de un elemento · nivel 2 (tarjeta roja siempre, con lo que se envía)
  esperar   a que salga un texto o a que acabe de cargar · nivel 0
  descargar un enlace https: primero se baja a un sitio aparte de la app y la tarjeta dice qué es, de dónde y cuánto
            ocupa; con el sí, va a la carpeta de descargas (o la que se diga), sin permiso de ejecución y con
            «Deshacer» · nivel 1 con tarjeta siempre
  volver    a la página anterior · nivel 0
  cerrar    el navegador de trabajo (y se borra su perfil) · nivel 0

LAS REGLAS QUE PONE EL PROGRAMA (no el modelo):
  - Cada petición del navegador (la página, sus imágenes, sus marcos) pasa por un filtro del programa: nada a
    direcciones de la red de casa o del aula (192.168…, «router», «.local»…) salvo las que el alumno haya dejado en
    esta tarea, y de archivos del ordenador solo los de la carpeta con permiso (nada oculto ni con nombre de clave).
  - El modelo nunca escribe JavaScript: el código que corre en la página es fijo (este archivo) y corre en un «mundo
    aparte» que la página no ve. Los números de elemento solo valen con la lectura de la que salieron: si la página ha
    cambiado, se rechaza y hay que volver a leer.
  - Abrir una dirección nueva escrita por el modelo pide tarjeta («¿Dejas que abra ejemplo.org?»), salvo que sea del
    mismo sitio que la página abierta, de la lista de sitios conocidos o que el alumno ya lo haya dejado. Los enlaces de
    la página se siguen sin tarjeta (navegar es mirar), pero nunca hacia su red ni hacia sus archivos sin permiso.
  - Las ventanas que la página intenta abrir se cierran y se dicen; los avisos de la página («¿Seguro?») se contestan
    que no; las descargas que lanza la página se niegan (solo baja el programa, con `descargar`).
  - Lo leído va marcado como DATO (pc_base.obs) y tapado (usuario, equipo, MAC, claves). Los valores de los campos
    secretos no salen nunca.
  - Lo de nivel 2 (y toda descarga) lo comprueba ESTE módulo: sin el sí del alumno devuelve «necesita_permiso» con la
    tarjeta (texto del programa) y quien llama, con el sí, llama a `confirmar(permiso, ctx)` y vuelve a llamar. El sí
    vale para esa acción exacta, una sola vez.

FORMA (la común de las piezas): OPS · validar(op, args, ctx) · describir(op, args, idioma) · hacer(op, args, ctx), más
nivel(op, args, ctx) (el nivel de verdad de una acción concreta), confirmar(permiso, ctx), dar_web(sitio, ctx),
estado(idioma) y cerrar_todo().

Puertas que las pruebas cambian por dobles: DETECTOR (qué navegador hay), RED (la red de verdad, para leer sin
navegador y para bajar archivos) y, a través de pc_base, ARRANCADOR (lanzar el navegador). Las de verdad revientan bajo
el cerrojo de pruebas.
"""
import collections
import fcntl
import hashlib
import html.parser
import ipaddress
import json
import os
import re
import secrets
import select
import shutil
import threading
import time
import unicodedata
import urllib.parse
import weakref
from dataclasses import dataclass, field

import pc_base as B

# ================================================================ topes y piezas fijas

NAVEGADORES = ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable")
INICIO = "about:blank"
# Lo que se le pasa siempre al navegador de trabajo (más el perfil nuevo y, sin escritorio, «--headless=new»).
BANDERAS = ("--remote-debugging-pipe", "--no-first-run", "--no-default-browser-check", "--disable-background-networking",
            "--disable-component-update", "--disable-sync", "--disable-extensions", "--disable-default-apps",
            "--password-store=basic", "--deny-permission-prompts", "--disable-features=Translate,MediaRouter",
            "--disable-crash-reporter", "--disable-breakpad")
# (Estas dos últimas son para que no escriba su configuración de informes de fallos en la carpeta personal; sin
#  comprobar en un ordenador real: ver la prueba real.)
TOPE_JS_ELEMENTOS = 300          # elementos que se recogen de una página
TOPE_JS_TEXTO = 200_000          # letras de texto que se recogen de una página
TOPE_ELEMENTOS = 80              # elementos por vista con motor de clave…
TOPE_ELEMENTOS_LOCAL = 40        # …y con la IA integrada
TOPE_MENSAJE = 32 * 1024 * 1024  # un mensaje del navegador (más, y se corta el canal)
TOPE_PAGINA = 3 * 1024 * 1024    # una página leída sin navegador
TOPE_DESCARGA = 100 * 1024 * 1024
MAX_URL = 2000
MAX_TEXTO = 500
MAX_OPCION = 100
MAX_BUSCAR = 60
MAX_ESPERA = 30
INACTIVO = 600                   # segundos sin usarlo y se cierra solo
ESPERA_ARRANQUE = 20             # segundos que se le dan al navegador para contestar la primera vez
EXT_LOCALES = (".html", ".htm", ".xhtml", ".txt")
CAMPOS_TEXTO = ("text", "search", "email", "url", "tel", "number", "", "textarea")
_AC_SECRETO = {"current-password", "new-password", "one-time-code", "cc-number", "cc-csc", "cc-exp", "cc-exp-month",
               "cc-exp-year"}
_RE_SECRETO = re.compile(r"contrase|contrasenya|passw|passwd|\bpwd\b|\bpin\b|\bclave\b|\bclau\b|\bcvv|\bcvc|tarjeta|"
                         r"targeta|card.?number|\biban\b|\botp\b|c[oò]di(go|) de (verificaci|seguri|acc)|verification|"
                         r"security code|\b2fa\b|\btoken\b|secret|passcode|one.time", re.I)
# Botones cuyo nombre dice que hacen algo que no se deshace o que sale del ordenador: nivel 2.
_RE_PELIGRO = re.compile(
    r"enviar|env[ií]a|send|submit|pagar|paga\b|pay|comprar|compra|buy|checkout|order|pedido|borra|elimina|esborra|"
    r"suprim|delete|remove|quitar|treure|confirm|acept|accept|accepta|publica|publish|\bpost\b|suscrib|subscri|"
    r"donar|donate|firmar|signa|\bsign\b|registr|sign.?up|crear cuenta|crear compte|guardar|desar|\bsave\b|aplicar|"
    r"apply|instal|actualiz|actualitz|update|upgrade|format|reinici|restart|reboot|apagar|shutdown|restablec|reset|"
    r"cerrar sesi|tancar sessi|log.?out|sign.?out|transfer|baja|unsubscri|cancelar|cancel·la|vaciar|buidar|empty",
    re.I)
_NOMBRES_LOCALES = B.NOMBRES_LOCALES

# ================================================================ textos (castellano, catalán, inglés)

TEXTOS = {
    "abierto": ("He abierto «{titulo}» ({sitio}) en el navegador de trabajo.",
                "He obert «{titulo}» ({sitio}) al navegador de treball.",
                "I opened «{titulo}» ({sitio}) in the work browser."),
    "leido": ("He leído la página «{titulo}» ({sitio}).", "He llegit la pàgina «{titulo}» ({sitio}).",
              "I read the page «{titulo}» ({sitio})."),
    "sin_navegador": ("No hay un Chrome o Chromium que pueda usar ({motivo}): leo las páginas solo como texto, sin "
                      "rellenar nada.",
                      "No hi ha cap Chrome o Chromium que pugui fer servir ({motivo}): llegeixo les pàgines només com a "
                      "text, sense omplir res.",
                      "There is no Chrome or Chromium I can use ({motivo}): I only read pages as text and fill nothing in."),
    "estatico_no": ("Sin el navegador de trabajo no puedo hacer eso: solo leo páginas como texto y sigo enlaces.",
                    "Sense el navegador de treball no puc fer això: només llegeixo pàgines com a text i segueixo enllaços.",
                    "Without the work browser I can't do that: I only read pages as text and follow links."),
    "url_mala": ("Esa dirección no la abro: solo http o https, o una página .html de tus carpetas.",
                 "Aquesta adreça no l'obro: només http o https, o una pàgina .html de les teves carpetes.",
                 "I won't open that address: only http or https, or an .html page from your folders."),
    "url_dato": ("Esa dirección lleva dentro una clave o una contraseña: no la abro.",
                 "Aquesta adreça porta a dins una clau o una contrasenya: no l'obro.",
                 "That address carries a key or a password: I won't open it."),
    "local_mala": ("Del ordenador solo abro páginas .html o .txt.", "De l'ordinador només obro pàgines .html o .txt.",
                   "From the computer I only open .html or .txt pages."),
    "pedir_web": ("¿Dejas que el navegador de trabajo abra «{sitio}»?", "Deixes que el navegador de treball obri «{sitio}»?",
                  "Do you let the work browser open «{sitio}»?"),
    "pedir_red": ("¿Dejas que el navegador de trabajo entre en «{sitio}»? Es una dirección de tu red (un router, una "
                  "máquina…).",
                  "Deixes que el navegador de treball entri a «{sitio}»? És una adreça de la teva xarxa (un router, una "
                  "màquina…).",
                  "Do you let the work browser go into «{sitio}»? It is an address on your network (a router, a machine…)."),
    "no_carga": ("La página no se ha podido abrir ({motivo}).", "La pàgina no s'ha pogut obrir ({motivo}).",
                 "The page couldn't be opened ({motivo})."),
    "nada_abierto": ("Todavía no hay ninguna página abierta en el navegador de trabajo.",
                     "Encara no hi ha cap pàgina oberta al navegador de treball.",
                     "There is no page open in the work browser yet."),
    "vista_vieja": ("La página ha cambiado desde que la leí: vuelvo a leerla antes de tocar nada.",
                    "La pàgina ha canviat des que la vaig llegir: la torno a llegir abans de tocar res.",
                    "The page changed since I read it: I'll read it again before touching anything."),
    "ref_mala": ("«{ref}» no es un elemento de la última página leída.", "«{ref}» no és un element de la darrera pàgina llegida.",
                 "«{ref}» is not an element of the last page read."),
    "secreto": ("«{nombre}» es un campo secreto (contraseña, código o tarjeta): lo escribes tú en la ventana del "
                "navegador de trabajo. Avísame cuando acabes.",
                "«{nombre}» és un camp secret (contrasenya, codi o targeta): l'escrius tu a la finestra del navegador de "
                "treball. Avisa'm quan acabis.",
                "«{nombre}» is a secret field (password, code or card): you type it in the work browser window. Tell me "
                "when you are done."),
    "secreto_sin_ventana": ("«{nombre}» es un campo secreto: eso no lo relleno yo, y aquí el navegador de trabajo no "
                            "tiene ventana para que lo hagas tú.",
                            "«{nombre}» és un camp secret: això no ho omplo jo, i aquí el navegador de treball no té "
                            "finestra perquè ho facis tu.",
                            "«{nombre}» is a secret field: I don't fill it in, and here the work browser has no window "
                            "for you to do it."),
    "texto_secreto": ("Lo que hay que escribir parece una contraseña o una clave: eso no lo escribo yo.",
                      "El que cal escriure sembla una contrasenya o una clau: això no ho escric jo.",
                      "What should be typed looks like a password or a key: I don't type that."),
    "no_campo": ("«{nombre}» no es un campo de texto donde pueda escribir.", "«{nombre}» no és un camp de text on pugui escriure.",
                 "«{nombre}» is not a text field I can type into."),
    "largo": ("En «{nombre}» caben como mucho {n} letras.", "A «{nombre}» hi caben com a molt {n} lletres.",
              "«{nombre}» takes at most {n} letters."),
    "no_lista": ("«{nombre}» no es una lista para elegir.", "«{nombre}» no és una llista per triar.",
                 "«{nombre}» is not a list to choose from."),
    "opcion_no": ("En «{nombre}» no hay ninguna opción «{opcion}».", "A «{nombre}» no hi ha cap opció «{opcion}».",
                  "«{nombre}» has no option «{opcion}»."),
    "desactivado": ("«{nombre}» está desactivado en la página.", "«{nombre}» està desactivat a la pàgina.",
                    "«{nombre}» is disabled on the page."),
    "subir": ("Subir archivos desde la página no lo hago yo: eso lo haces tú.",
              "Pujar fitxers des de la pàgina no ho faig jo: això ho fas tu.",
              "I don't upload files from the page: you do that."),
    "escrito": ("He escrito en «{nombre}» y lo he comprobado.", "He escrit a «{nombre}» i ho he comprovat.",
                "I typed into «{nombre}» and checked it."),
    "escrito_no": ("He escrito en «{nombre}», pero al releerlo no pone lo mismo.",
                   "He escrit a «{nombre}», però en rellegir-ho no hi diu el mateix.",
                   "I typed into «{nombre}», but reading it back it doesn't say the same."),
    "elegido": ("He elegido «{opcion}» en «{nombre}».", "He triat «{opcion}» a «{nombre}».", "I chose «{opcion}» in «{nombre}»."),
    "pulsado": ("He pulsado «{nombre}».", "He premut «{nombre}».", "I clicked «{nombre}»."),
    "enviado": ("He enviado el formulario de {sitio}.", "He enviat el formulari de {sitio}.", "I sent the form on {sitio}."),
    "sin_form": ("«{nombre}» no está en ningún formulario.", "«{nombre}» no és a cap formulari.", "«{nombre}» is not in any form."),
    "confirmar_pulsar": ("Voy a pulsar «{nombre}» en {sitio}. {efecto} No se puede deshacer.",
                         "Premeré «{nombre}» a {sitio}. {efecto} No es pot desfer.",
                         "I'm going to click «{nombre}» on {sitio}. {efecto} It can't be undone."),
    "confirmar_enviar": ("Voy a enviar el formulario de {sitio}. {efecto} No se puede deshacer.",
                         "Enviaré el formulari de {sitio}. {efecto} No es pot desfer.",
                         "I'm going to send the form on {sitio}. {efecto} It can't be undone."),
    "efecto_form": ("Se envía: {campos}.", "S'envia: {campos}.", "It sends: {campos}."),
    "efecto_vacio": ("El formulario no lleva campos con datos.", "El formulari no porta camps amb dades.",
                     "The form has no fields with data."),
    "efecto_boton": ("Puede cambiar o enviar algo en esa página.", "Pot canviar o enviar alguna cosa en aquesta pàgina.",
                     "It may change or send something on that page."),
    "esperado": ("Ya sale «{texto}» en la página.", "Ja surt «{texto}» a la pàgina.", "«{texto}» is now on the page."),
    "esperado_no": ("Después de {s} s no sale «{texto}».", "Després de {s} s no surt «{texto}».",
                    "After {s} s «{texto}» is not there."),
    "cargado": ("La página ha terminado de cargar.", "La pàgina ha acabat de carregar.", "The page finished loading."),
    "cargando": ("La página sigue cargando después de {s} s.", "La pàgina encara carrega després de {s} s.",
                 "The page is still loading after {s} s."),
    "atras": ("He vuelto a la página anterior: «{titulo}».", "He tornat a la pàgina anterior: «{titulo}».",
              "I went back to the previous page: «{titulo}»."),
    "sin_atras": ("No hay ninguna página anterior.", "No hi ha cap pàgina anterior.", "There is no previous page."),
    "cerrado": ("He cerrado el navegador de trabajo y he borrado su perfil.", "He tancat el navegador de treball i n'he "
                "esborrat el perfil.", "I closed the work browser and deleted its profile."),
    "ya_cerrado": ("El navegador de trabajo ya estaba cerrado.", "El navegador de treball ja estava tancat.",
                   "The work browser was already closed."),
    "ocupado": ("El navegador de trabajo está ocupado con otra cosa; prueba en un momento.",
                "El navegador de treball està ocupat amb una altra cosa; prova-ho d'aquí a un moment.",
                "The work browser is busy with something else; try again in a moment."),
    "caido": ("El navegador de trabajo se ha cerrado; si me lo pides, lo vuelvo a abrir.",
              "El navegador de treball s'ha tancat; si m'ho demanes, el torno a obrir.",
              "The work browser closed; if you ask, I'll open it again."),
    "agotado": ("El navegador de trabajo no ha contestado a tiempo.", "El navegador de treball no ha contestat a temps.",
                "The work browser didn't answer in time."),
    "no_va": ("El navegador de trabajo no ha podido hacerlo ({motivo}).", "El navegador de treball no ho ha pogut fer ({motivo}).",
              "The work browser couldn't do it ({motivo})."),
    # descargas
    "solo_https": ("Solo bajo archivos de direcciones https, y nunca de tu red.",
                   "Només baixo fitxers d'adreces https, i mai de la teva xarxa.",
                   "I only download from https addresses, never from your network."),
    "no_enlace": ("«{nombre}» no es un enlace a un archivo.", "«{nombre}» no és un enllaç a un fitxer.",
                  "«{nombre}» is not a link to a file."),
    "no_destino": ("«{vista}» no es una carpeta.", "«{vista}» no és una carpeta.", "«{vista}» is not a folder."),
    "grande": ("El archivo pasa de {mb} MB: no lo bajo.", "El fitxer passa de {mb} MB: no el baixo.",
               "The file is over {mb} MB: I won't download it."),
    "descarga_mal": ("No he podido bajar el archivo ({motivo}).", "No he pogut baixar el fitxer ({motivo}).",
                     "I couldn't download the file ({motivo})."),
    "descarga_perdida": ("Lo que había bajado ya no está: pídemelo otra vez.", "El que havia baixat ja no hi és: "
                         "demana-m'ho una altra vegada.", "What I had downloaded is gone: ask me again."),
    "confirmar_descarga": ("Voy a poner «{nombre}» ({tam}), bajado de {sitio}, en {destino}. No lo abriré ni lo ejecutaré.",
                           "Posaré «{nombre}» ({tam}), baixat de {sitio}, a {destino}. No l'obriré ni l'executaré.",
                           "I'm going to put «{nombre}» ({tam}), downloaded from {sitio}, in {destino}. I won't open or "
                           "run it."),
    "aviso_programa": ("Ojo: parece un programa.", "Compte: sembla un programa.", "Careful: it looks like a program."),
    "descargado": ("He puesto «{nombre}» ({tam}) en {destino}. No lo he abierto.",
                   "He posat «{nombre}» ({tam}) a {destino}. No l'he obert.",
                   "I put «{nombre}» ({tam}) in {destino}. I didn't open it."),
    # describir
    "d_abrir": ("Abrir {que} en el navegador de trabajo (aparte del tuyo).", "Obrir {que} al navegador de treball "
                "(a part del teu).", "Open {que} in the work browser (separate from yours)."),
    "d_leer": ("Leer la página abierta en el navegador de trabajo.", "Llegir la pàgina oberta al navegador de treball.",
               "Read the page open in the work browser."),
    "d_pulsar": ("Pulsar {elemento} en {sitio}.", "Prémer {elemento} a {sitio}.", "Click {elemento} on {sitio}."),
    "d_escribir": ("Escribir «{texto}» en {elemento} de {sitio}. La página puede ver lo que escribo.",
                   "Escriure «{texto}» a {elemento} de {sitio}. La pàgina pot veure el que escric.",
                   "Type «{texto}» into {elemento} on {sitio}. The page can see what I type."),
    "d_elegir": ("Elegir «{opcion}» en {elemento} de {sitio}.", "Triar «{opcion}» a {elemento} de {sitio}.",
                 "Choose «{opcion}» in {elemento} on {sitio}."),
    "d_enviar": ("Enviar el formulario de {elemento} en {sitio}. No se puede deshacer.",
                 "Enviar el formulari de {elemento} a {sitio}. No es pot desfer.",
                 "Send the form of {elemento} on {sitio}. It can't be undone."),
    "d_esperar": ("Esperar a que salga «{texto}» en la página (como mucho {s} s).",
                  "Esperar que surti «{texto}» a la pàgina (com a molt {s} s).",
                  "Wait for «{texto}» to appear on the page (at most {s} s)."),
    "d_esperar_carga": ("Esperar a que la página acabe de cargar (como mucho {s} s).",
                        "Esperar que la pàgina acabi de carregar (com a molt {s} s).",
                        "Wait for the page to finish loading (at most {s} s)."),
    "d_descargar": ("Bajar {elemento} de {sitio} a {destino}. No lo abriré ni lo ejecutaré.",
                    "Baixar {elemento} de {sitio} a {destino}. No l'obriré ni l'executaré.",
                    "Download {elemento} from {sitio} into {destino}. I won't open or run it."),
    "d_volver": ("Volver a la página anterior en el navegador de trabajo.", "Tornar a la pàgina anterior al navegador "
                 "de treball.", "Go back to the previous page in the work browser."),
    "d_cerrar": ("Cerrar el navegador de trabajo y borrar su perfil.", "Tancar el navegador de treball i esborrar-ne el "
                 "perfil.", "Close the work browser and delete its profile."),
    "estado_navegador": ("Navegador de trabajo abierto ({version}).", "Navegador de treball obert ({version}).",
                         "Work browser open ({version})."),
    "estado_texto": ("Leo las páginas solo como texto ({motivo}).", "Llegeixo les pàgines només com a text ({motivo}).",
                     "I read pages as text only ({motivo})."),
    "estado_nada": ("El navegador de trabajo está cerrado.", "El navegador de treball està tancat.",
                    "The work browser is closed."),
}

_CLASES = {"enlace": ("enlace", "enllaç", "link"), "boton": ("botón", "botó", "button"),
           "campo": ("campo", "camp", "field"), "lista": ("lista", "llista", "list"),
           "casilla": ("casilla", "casella", "checkbox"), "opcion": ("opción", "opció", "option"),
           "archivo": ("subir archivo", "pujar fitxer", "file upload")}


def _t(clave, idioma, **datos):
    return B.t(clave, idioma, tabla=TEXTOS, **datos)


def _no(clave, estado="no_puedo", **datos):
    return B.NoSePuede(clave, estado=estado, tabla=TEXTOS, **datos)


def _corto(texto, tope=60):
    s = re.sub(r"\s+", " ", str(texto or "")).strip().replace("⟦", "[").replace("⟧", "]")
    s = "".join(c for c in s if unicodedata.category(c)[0] != "C")
    return s if len(s) <= tope else s[:max(1, tope - 1)] + "…"


_plegar = B._plegar


def _dentro(real, raiz):
    raiz = raiz.rstrip(os.sep) or os.sep
    return real == raiz or real.startswith(raiz + os.sep)


def _tam(n):
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n / (1024 * 1024):.1f} MB".replace(".", ",")


# ================================================================ direcciones: qué se puede abrir

def _host_privado(host):
    """¿Esa dirección es de la red de casa o del aula (o del propio ordenador)? Sin preguntar a la red (lo de pc_base,
    igual para todas las piezas): IP no públicas EN CUALQUIER FORMA (127.1, 0x7f.1, 192.168.1, 2130706433… se leen como
    las lee el navegador), «localhost», nombres sin punto («router», «nas») y los de terminación local (.local…)."""
    return B.host_no_publico(host)


_CACHE_NOMBRES = {}                   # nombre -> (cuándo, ¿lleva a la red del alumno?)
_CACHE_SEGUNDOS = 60
_ESPERA_NOMBRE = 3.0                  # segundos, como mucho, para saber a qué IP lleva un nombre


def _nombre_a_privada(host):
    """¿Ese NOMBRE (ejemplo.org, 127.0.0.1.nip.io) lleva a una IP de la red del alumno, o no se sabe a cuál? Pregunta a
    la red (por RED._ips, que las pruebas cambian), con tope de tiempo y recordándolo un minuto. Lo que no se puede
    saber cuenta como privado: no se abre."""
    h = str(host or "").strip().lower().strip("[]").rstrip(".")
    if B.ip_de_host(h) is not None:
        return False                  # (una IP no es un nombre: eso lo mira _host_privado)
    ahora = time.monotonic()
    ya = _CACHE_NOMBRES.get(h)
    if ya and ahora - ya[0] < _CACHE_SEGUNDOS:
        return ya[1]
    caja = {}

    def mirar():
        try:
            caja["ips"] = set(RED._ips(h) or ())
        except B.PruebaTocaOrdenador as e:
            caja["error"] = e
        except Exception:  # noqa: BLE001
            caja["ips"] = set()
    hilo = threading.Thread(target=mirar, daemon=True)
    hilo.start()
    hilo.join(_ESPERA_NOMBRE)
    if "error" in caja:
        raise caja["error"]
    ips = caja.get("ips")
    privado = not ips or any(not B.ip_publica(ip) for ip in ips)
    if len(_CACHE_NOMBRES) > 500:
        _CACHE_NOMBRES.clear()
    _CACHE_NOMBRES[h] = (ahora, privado)
    return privado


def _hay_que_preguntar_nombre(url):
    """¿Decidir sobre esa dirección obliga a preguntar a la red por un nombre que no se ha mirado hace poco?"""
    try:
        p = urllib.parse.urlsplit(url)
        h = (p.hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    if p.scheme.lower() not in ("http", "https", "ws", "wss") or not h or _host_privado(h):
        return False
    ya = _CACHE_NOMBRES.get(h)
    return not (ya and time.monotonic() - ya[0] < _CACHE_SEGUNDOS)


def _destino_privado(host):
    """¿Abrir eso llevaría a la red del alumno? Por cómo está escrito (_host_privado) o por la IP a la que lleva el
    nombre. (Sin comprobar en un ordenador real: el navegador vuelve a preguntar el nombre él solo, y un sitio que
    cambie de IP justo entre las dos preguntas podría colarse; para cerrarlo del todo haría falta un intermediario
    propio por el que salga el navegador.)"""
    return _host_privado(host) or _nombre_a_privada(host)


def _sitio(url):
    """El sitio de una dirección, como se enseña: «ejemplo.org», «192.168.56.10:8080», «archivo del ordenador»."""
    try:
        p = urllib.parse.urlsplit(str(url or ""))
    except ValueError:
        return "?"
    if p.scheme == "file":
        return "archivo del ordenador"
    h = (p.hostname or "").lower()
    try:
        puerto = p.port
    except ValueError:
        puerto = None
    return (h[4:] if h.startswith("www.") else h) + (f":{puerto}" if puerto else "") if h else (p.scheme or "?")


def _mismo_sitio(a, b):
    a, b = str(a or "").lower().rstrip("."), str(b or "").lower().rstrip(".")
    a, b = a[4:] if a.startswith("www.") else a, b[4:] if b.startswith("www.") else b
    return bool(a) and (a == b or a.endswith("." + b) or b.endswith("." + a))


def _dato_sensible(url):
    """¿La dirección lleva en la consulta o tras «#» un dato con nombre de clave? («?password=…», «#token=…»)."""
    try:
        p = urllib.parse.urlsplit(str(url or ""))
    except ValueError:
        return True
    for trozo in (p.query, p.fragment):
        for par in re.split(r"[&;?#/]", urllib.parse.unquote(trozo)):
            nombre, igual, valor = par.partition("=")
            if igual and valor.strip() and re.search(r"pass|pwd|contrase|clave|clau|token|secret|apikey|api_key|"
                                                     r"access_key|auth|session|sesion|otp|\bpin\b", _plegar(nombre)):
                return True
    return False


def _normalizar_url(url):
    """La dirección http/https normalizada (añade https:// si falta) o "" si no vale."""
    try:
        import pc
        return pc.url_valida(url)
    except Exception:  # noqa: BLE001  (sin pc.py, una comprobación mínima)
        u = str(url or "").strip()
        if not re.match(r"^https?://[^\s/@\\<>\"]+", u, re.I):
            return ""
        return u


def _conocido(url):
    try:
        import pc
        return bool(pc.sitio_conocido(url))
    except Exception:  # noqa: BLE001
        return False


def _concedidos(ctx, tipo="web"):
    return {e[1] for e in list(getattr(ctx, "concedido", ()) or ()) if isinstance(e, tuple) and len(e) == 2
            and e[0] == tipo and isinstance(e[1], str)}


def _web_dada(host, ctx):
    return any(_mismo_sitio(host, g) if not _host_privado(host) else host == g for g in _concedidos(ctx))


def dar_web(sitio, ctx):
    """Lo que ha dicho el alumno en la tarjeta de un sitio («Solo esta vez»): vale para esta tarea. También la usa
    quien llama para dejar sin tarjeta un sitio que el alumno escribió él mismo. Devuelve el sitio o None."""
    h = str(sitio or "").strip().lower()
    if "://" in h:
        try:
            h = (urllib.parse.urlsplit(h).hostname or "").lower()
        except ValueError:
            return None
    h = h.strip("[]").rstrip(".")
    if not h or len(h) > 253 or not re.fullmatch(r"[a-z0-9.:\-]+", h) or getattr(ctx, "concedido", None) is None:
        return None
    ctx.concedido.add(("web", h))
    return h


def confirmar(permiso, ctx):
    """Con el «Sí» del alumno a una tarjeta de este módulo: la apunta en `ctx.concedido` para que la siguiente llamada
    igual la haga. Tarjeta de sitio (tipo "web") o de una acción concreta (tipo "confirmar", vale UNA vez). True si
    se ha apuntado."""
    if not isinstance(permiso, dict) or getattr(ctx, "concedido", None) is None:
        return False
    if permiso.get("tipo") == "web":
        return dar_web(permiso.get("clave"), ctx) is not None
    clave = permiso.get("clave")
    if permiso.get("tipo") == "confirmar" and isinstance(clave, str) and re.fullmatch(r"[0-9a-f]{24}", clave):
        ctx.concedido.add(("navegador", clave))
        return True
    return False


def _huella(*partes):
    return hashlib.sha256(json.dumps(partes, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()[:24]


def _tarjeta_web(host, url, idioma):
    privado = _destino_privado(host)
    return {"tipo": "web", "clave": host, "vista": _sitio(url), "nivel": 0, "para": "abrir",
            "texto": _t("pedir_red" if privado else "pedir_web", idioma, sitio=_sitio(url)),
            "aviso": "", "opciones": ["vez", "no"]}


def _pide_web(host, url, ctx):
    tarjeta = _tarjeta_web(host, url, B.idioma_de(ctx))
    return B.resultado("necesita_permiso", tarjeta["texto"],
                       f"pide-permiso: abrir {_sitio(url)} necesita el sí del alumno. No se ha abierto nada.",
                       permiso=tarjeta)


def _pide_si(ctx, clave, texto, detalle, nivel, que):
    tarjeta = {"tipo": "confirmar", "clave": clave, "nivel": nivel, "texto": texto, "detalle": list(detalle or [])[:20],
               "opciones": ["si", "no"], "para": que}
    return B.resultado("necesita_permiso", texto,
                       f"pide-permiso: {que} necesita el sí del alumno (tarjeta {'roja' if nivel == 2 else 'amarilla'}). "
                       f"No se ha hecho nada.", permiso=tarjeta)


def _gastar_si(ctx, clave):
    """¿Ha dicho el alumno que sí a esta acción exacta? Si es así, el sí se gasta (vale una vez)."""
    marca = ("navegador", clave)
    c = getattr(ctx, "concedido", None)
    if c is not None and marca in c:
        c.discard(marca)
        return True
    return False


# ================================================================ lo que corre en la página (fijo; en un mundo aparte)

# Se ejecuta con Runtime.callFunctionOn en un «mundo aislado»: la página no ve sus variables. Recoge el texto visible y
# los elementos que se pueden usar, y los guarda (en ese mundo) para las acciones de después.
JS_LEER = r"""/*asix:leer*/ function(o) {
  const limpio = (t) => String(t == null ? '' : t).replace(/\s+/g, ' ').trim();
  const corto = (t, n) => { t = limpio(t); return t.length > n ? t.slice(0, n - 1) + '…' : t; };
  const etiqueta = (el) => {
    let t = el.getAttribute('aria-label'); if (limpio(t)) return t;
    const lb = el.getAttribute('aria-labelledby');
    if (lb) { const x = lb.split(/\s+/).map(i => document.getElementById(i)).filter(Boolean)
                .map(e => e.innerText || e.textContent).join(' '); if (limpio(x)) return x; }
    if (el.labels && el.labels.length) {
      const x = [...el.labels].map(l => { const c = l.cloneNode(true);       // (sin el texto del propio control)
        c.querySelectorAll('select,textarea,input,button,datalist').forEach(y => y.remove()); return c.textContent; }).join(' ');
      if (limpio(x)) return x; }
    const tag = el.tagName;
    if (tag === 'INPUT' && ['submit', 'button', 'reset', 'image'].includes(el.type)) return el.value || el.alt || el.type;
    if (tag !== 'INPUT' && tag !== 'TEXTAREA' && tag !== 'SELECT') {
      let x = el.innerText || ''; if (!limpio(x)) { const im = el.querySelector('img[alt]'); if (im) x = im.alt; }
      if (limpio(x)) return x; }
    return el.getAttribute('placeholder') || el.getAttribute('title') || el.getAttribute('name') || '';
  };
  const firma = (el) => el.tagName + '|' + (el.type || '') + '|' + corto(etiqueta(el), 80) + '|' + (el.href || '');
  globalThis.__asixFirma = firma;
  const visible = (el) => { if (!el.getClientRects().length) return false; const s = getComputedStyle(el);
                            return s.visibility !== 'hidden' && s.display !== 'none' && parseFloat(s.opacity || '1') > 0.05; };
  const sel = 'a[href],button,input,select,textarea,summary,[role=button],[role=link],[role=checkbox],[role=radio],' +
              '[role=tab],[role=menuitem],[role=switch],[contenteditable=""],[contenteditable=true]';
  const todos = [], visto = new Set();
  const recorrer = (raiz, hondo) => {
    for (const el of raiz.querySelectorAll(sel)) { if (!visto.has(el)) { visto.add(el); todos.push(el); } }
    if (hondo < 3) for (const h of raiz.querySelectorAll('*')) { if (h.shadowRoot) recorrer(h.shadowRoot, hondo + 1); }
  };
  recorrer(document, 0);
  const els = [], refs = [];
  for (const el of todos) {
    if (els.length >= o.tope) break;
    if (el.tagName === 'INPUT' && el.type === 'hidden') continue;
    if (!visible(el)) continue;
    const tag = el.tagName.toLowerCase(), role = (el.getAttribute('role') || '').toLowerCase();
    let clase = 'boton';
    if (tag === 'a') clase = 'enlace';
    else if (tag === 'select') clase = 'lista';
    else if (tag === 'textarea') clase = 'campo';
    else if (tag === 'input') {
      const ty = el.type;
      clase = ['submit', 'button', 'reset', 'image'].includes(ty) ? 'boton' : ty === 'checkbox' ? 'casilla' :
              ty === 'radio' ? 'opcion' : ty === 'file' ? 'archivo' : 'campo';
    } else if (el.isContentEditable) clase = 'campo';
    else if (role === 'link') clase = 'enlace';
    else if (role === 'checkbox' || role === 'switch') clase = 'casilla';
    else if (role === 'radio') clase = 'opcion';
    const f = el.form || el.closest('form');
    const d = {clase: clase, tag: tag, tipo: tag === 'input' ? el.type : tag === 'button' ? (el.getAttribute('type') || 'submit').toLowerCase() : tag === 'textarea' ? 'textarea' : '',
               nombre: corto(etiqueta(el), 80), id: corto(el.id, 40), name: corto(el.getAttribute('name'), 40),
               ac: corto(el.getAttribute('autocomplete'), 40).toLowerCase(), ph: corto(el.getAttribute('placeholder'), 60),
               dis: !!el.disabled || el.getAttribute('aria-disabled') === 'true', form: f ? [...document.forms].indexOf(f) : -1,
               editable: el.isContentEditable && tag !== 'input' && tag !== 'textarea'};
    if (tag === 'a') d.href = String(el.href || '').slice(0, 2000);
    if (clase === 'campo') {
      if (!(tag === 'input' && el.type === 'password')) d.valor = corto(d.editable ? el.innerText : el.value, 120);
      d.max = el.maxLength > 0 ? el.maxLength : 0;
    }
    if (clase === 'casilla' || clase === 'opcion') d.marcada = role ? el.getAttribute('aria-checked') === 'true' : !!el.checked;
    if (clase === 'lista') { d.opciones = [...el.options].slice(0, 30).map(x => corto(x.text, 50));
                             d.n_opciones = el.options.length;
                             d.elegida = el.selectedIndex >= 0 ? corto(el.options[el.selectedIndex].text, 60) : ''; }
    d.firma = firma(el);
    els.push(d); refs.push(el);
  }
  globalThis.__asix = {token: o.token, els: refs, firmas: els.map(e => e.firma)};
  const texto = document.body ? String(document.body.innerText || '') : '';
  const forms = [...document.forms].slice(0, 30).map(f => ({metodo: (f.getAttribute('method') || 'get').toLowerCase(),
                                                           accion: String(f.action || '').slice(0, 500)}));
  return {url: location.href, titulo: corto(document.title, 120), texto: texto.slice(0, o.texto), total: texto.length,
          els: els, forms: forms, marcos: document.querySelectorAll('iframe,frame').length, cortado: els.length >= o.tope};
}"""

# Las acciones sobre un elemento de la última lectura. Comprueba que es LA MISMA lectura y que el elemento sigue igual.
JS_ACCION = r"""/*asix:accion*/ function(o) {
  const v = globalThis.__asix;
  if (!v || v.token !== o.token) return {ok: false, motivo: 'vista'};
  const el = v.els[o.n];
  if (!el || !el.isConnected) return {ok: false, motivo: 'cambiado'};
  if (globalThis.__asixFirma(el) !== v.firmas[o.n]) return {ok: false, motivo: 'cambiado'};
  const limpio = (t) => String(t == null ? '' : t).replace(/\s+/g, ' ').trim();
  const tag = el.tagName;
  const editable = el.isContentEditable && tag !== 'INPUT' && tag !== 'TEXTAREA';
  if (o.que === 'foco') {
    el.scrollIntoView({block: 'center'}); el.focus();
    if (o.vaciar) {
      if (editable) { const r = document.createRange(); r.selectNodeContents(el); const s = getSelection();
                      s.removeAllRanges(); s.addRange(r); }
      else if (el.select) el.select();
    }
    return {ok: document.activeElement === el || el.contains(document.activeElement)};
  }
  if (o.que === 'valor') {
    if (tag === 'INPUT' && el.type === 'password') return {ok: false, motivo: 'secreto'};
    return {ok: true, valor: editable ? el.innerText : el.value};
  }
  if (o.que === 'marcada') return {ok: true, marcada: el.getAttribute('role') ? el.getAttribute('aria-checked') === 'true' : !!el.checked};
  if (o.que === 'pulsar') { el.scrollIntoView({block: 'center'}); el.click(); return {ok: true}; }
  if (o.que === 'elegir') {
    if (tag !== 'SELECT') return {ok: false, motivo: 'no_lista'};
    const q = limpio(o.opcion).toLowerCase(), ops = [...el.options];
    let x = ops.find(p => limpio(p.text).toLowerCase() === q || String(p.value).toLowerCase() === q) ||
            ops.find(p => limpio(p.text).toLowerCase().includes(q));
    if (!x) return {ok: false, motivo: 'opcion', opciones: ops.slice(0, 15).map(p => limpio(p.text).slice(0, 40))};
    el.value = x.value;
    el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true}));
    return {ok: el.value === x.value, elegida: limpio(x.text).slice(0, 60)};
  }
  const f = el.form || el.closest('form');
  if (o.que === 'formulario') {
    if (!f) return {ok: false, motivo: 'sin_form'};
    const campos = [];
    for (const c of [...f.elements].slice(0, 40)) {
      if (!c.name && !c.id) continue;
      if (['submit', 'button', 'reset', 'image', 'fieldset'].includes(c.type) || c.tagName === 'BUTTON' || c.tagName === 'FIELDSET') continue;
      if ((c.type === 'checkbox' || c.type === 'radio') && !c.checked) continue;
      let nombre = c.getAttribute('aria-label') || '';
      if (!limpio(nombre) && c.labels && c.labels.length) { const l = c.labels[0].cloneNode(true);
        l.querySelectorAll('select,textarea,input,button,datalist').forEach(y => y.remove()); nombre = l.textContent; }
      if (!limpio(nombre)) nombre = c.placeholder || c.name || c.id;
      campos.push({nombre: limpio(nombre).slice(0, 40), name: limpio(c.name).slice(0, 40), tipo: c.type || c.tagName.toLowerCase(),
                   ac: limpio(c.getAttribute('autocomplete')).toLowerCase().slice(0, 40),
                   valor: c.type === 'password' ? '' : limpio(c.tagName === 'SELECT' && c.selectedIndex >= 0 ? c.options[c.selectedIndex].text : c.value).slice(0, 60),
                   oculto: c.type === 'hidden'});
    }
    return {ok: true, campos: campos, accion: String(f.action || '').slice(0, 500), metodo: (f.getAttribute('method') || 'get').toLowerCase()};
  }
  if (o.que === 'enviar') {
    if (!f) return {ok: false, motivo: 'sin_form'};
    const boton = (tag === 'BUTTON' || (tag === 'INPUT' && ['submit', 'image'].includes(el.type))) && el.form === f ? el : undefined;
    try { f.requestSubmit(boton); } catch (e) { return {ok: false, motivo: 'no_envia'}; }
    return {ok: true};
  }
  return {ok: false, motivo: 'que'};
}"""

# ¿Sale este texto en la página? (para «esperar»; en un mundo aparte nuevo cada vez)
JS_HAY = r"""/*asix:hay*/ function(o) {
  const t = document.body ? String(document.body.innerText || '') : '';
  const n = (s) => s.normalize('NFKD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/\s+/g, ' ');
  return {hay: n(t).includes(n(o.texto)), listo: document.readyState};
}"""

JS_ESTADO = "/*asix:estado*/ ({url: location.href, listo: document.readyState, titulo: document.title})"


# ================================================================ el canal: el protocolo por tubería

class _Caido(Exception):
    """El navegador de trabajo se ha cerrado (la tubería se ha roto)."""


class _Agotado(Exception):
    pass


class _Parado(Exception):
    pass


class _ErrorCdp(Exception):
    def __init__(self, mensaje="", codigo=0):
        super().__init__(mensaje)
        self.mensaje, self.codigo = str(mensaje)[:200], codigo


class _VistaVieja(Exception):
    pass


class _Canal:
    """Mensajes JSON terminados en un byte nulo, de ida por `fd_escribir` (el 3 del navegador) y de vuelta por `fd_leer`
    (su 4). Un hilo lee y reparte: respuestas a quien espera, avisos a `al_aviso` (en ese mismo hilo: lo que haga ahí,
    sin esperar). Nada espera sin tope: cada llamada tiene sus segundos y mira Parar."""

    def __init__(self, fd_escribir, fd_leer, al_aviso):
        self._w, self._r = fd_escribir, fd_leer
        os.set_blocking(self._w, False)
        self._al_aviso = al_aviso
        self._n = 0
        self._esperan = {}
        self._cerrojo_w = threading.Lock()
        self._cerrojo = threading.Lock()
        self.vivo = True
        threading.Thread(target=self._leer, daemon=True, name="asix-navegador").start()

    def _leer(self):
        buf = bytearray()
        try:
            while True:
                d = os.read(self._r, 65536)
                if not d:
                    break
                buf += d
                while True:
                    i = buf.find(b"\0")
                    if i < 0:
                        break
                    trozo = bytes(buf[:i])
                    del buf[:i + 1]
                    self._mensaje(trozo)
                if len(buf) > TOPE_MENSAJE:
                    break
        except OSError:
            pass
        finally:
            self.vivo = False
            try:
                os.close(self._r)
            except OSError:
                pass
            with self._cerrojo:
                cajas = list(self._esperan.values())
            for c in cajas:
                c[0].set()

    def _mensaje(self, trozo):
        try:
            m = json.loads(trozo)
        except ValueError:
            return
        if not isinstance(m, dict):
            return
        if "id" in m:
            with self._cerrojo:
                c = self._esperan.get(m.get("id"))
            if c is not None:
                c[1] = m
                c[0].set()
            return
        try:
            self._al_aviso(m)
        except Exception:  # noqa: BLE001  (un aviso raro no para el canal; el cerrojo de pruebas ya queda apuntado)
            pass

    def _escribir(self, i, metodo, params, sesion, segundos=10.0):
        m = {"id": i, "method": metodo, "params": params or {}}
        if sesion:
            m["sessionId"] = sesion
        datos = memoryview(json.dumps(m, ensure_ascii=False).encode("utf-8") + b"\0")
        fin = time.monotonic() + segundos
        with self._cerrojo_w:
            while datos:
                if self._w < 0 or not self.vivo:
                    raise _Caido()
                try:
                    n = os.write(self._w, datos)
                    datos = datos[n:]
                except BlockingIOError:
                    if time.monotonic() > fin:
                        raise _Agotado(metodo) from None
                    select.select([], [self._w], [], 0.2)
                except OSError as e:
                    raise _Caido() from e

    def mandar(self, metodo, params=None, sesion=None):
        """Sin esperar respuesta (lo usan los avisos). No lanza."""
        with self._cerrojo:
            self._n += 1
            i = self._n
        try:
            self._escribir(i, metodo, params, sesion, segundos=2.0)
        except (_Caido, _Agotado):
            pass

    def llamar(self, metodo, params=None, sesion=None, segundos=10.0, parar=None):
        if not self.vivo:
            raise _Caido()
        caja = [threading.Event(), None]
        with self._cerrojo:
            self._n += 1
            i = self._n
            self._esperan[i] = caja
        try:
            self._escribir(i, metodo, params, sesion)
            fin = time.monotonic() + segundos
            while not caja[0].wait(0.1):
                if parar is not None and parar():
                    raise _Parado()
                if time.monotonic() > fin:
                    raise _Agotado(metodo)
            m = caja[1]
            if m is None:
                raise _Caido()
            if "error" in m:
                e = m.get("error") or {}
                raise _ErrorCdp(e.get("message", ""), e.get("code", 0))
            r = m.get("result")
            return r if isinstance(r, dict) else {}
        finally:
            with self._cerrojo:
                self._esperan.pop(i, None)

    def cerrar(self):
        """Cierra la ida (el navegador ve el final). La vuelta la cierra el hilo lector cuando acaba."""
        with self._cerrojo_w:
            if self._w >= 0:
                try:
                    os.close(self._w)
                except OSError:
                    pass
                self._w = -1


# ================================================================ una lectura de página («vista»)

@dataclass
class _Vista:
    token: str
    url: str
    titulo: str
    texto: str
    total: int
    els: list
    mundo: int = 0
    marcos: int = 0
    cortado: bool = False
    estatico: bool = False
    notas: list = field(default_factory=list)


def _es_secreto(d):
    if d.get("clase") != "campo":
        return False
    if d.get("tipo") == "password" or d.get("ac") in _AC_SECRETO:
        return True
    return any(_RE_SECRETO.search(str(d.get(k) or "")) for k in ("nombre", "name", "id", "ph", "ac"))


def _limpiar_el(d):
    """Lo que llega de la página, comprobado: tipos, largos y nada de valores de campos secretos."""
    if not isinstance(d, dict):
        return None
    clase = d.get("clase") if d.get("clase") in _CLASES else "boton"
    e = {"clase": clase, "tag": _corto(d.get("tag"), 20).lower(), "tipo": _corto(d.get("tipo"), 20).lower(),
         "nombre": _corto(d.get("nombre"), 80), "id": _corto(d.get("id"), 40), "name": _corto(d.get("name"), 40),
         "ac": _corto(d.get("ac"), 40).lower(), "ph": _corto(d.get("ph"), 60), "dis": bool(d.get("dis")),
         "form": d.get("form") if isinstance(d.get("form"), int) else -1, "firma": str(d.get("firma") or "")[:400],
         "editable": bool(d.get("editable"))}
    if clase == "enlace":
        e["href"] = str(d.get("href") or "")[:MAX_URL]
    if clase == "campo":
        e["max"] = d.get("max") if isinstance(d.get("max"), int) and d.get("max") > 0 else 0
        e["secreto"] = _es_secreto(e)
        e["valor"] = "" if e["secreto"] else _corto(d.get("valor"), 120)
    if clase in ("casilla", "opcion"):
        e["marcada"] = bool(d.get("marcada"))
    if clase == "lista":
        ops = d.get("opciones") if isinstance(d.get("opciones"), list) else []
        e["opciones"] = [_corto(x, 50) for x in ops[:30]]
        e["n_opciones"] = d.get("n_opciones") if isinstance(d.get("n_opciones"), int) else len(e["opciones"])
        e["elegida"] = _corto(d.get("elegida"), 60)
    return e


def _href_navegable(href):
    try:
        esq = urllib.parse.urlsplit(href).scheme.lower()
    except ValueError:
        return False
    return esq in ("http", "https", "file")


def _nivel_el(d, op="pulsar"):
    """El nivel de pulsar este elemento (lo decide el programa): enlace 0; casilla, opción o botón normal 1; botón
    que envía un formulario o con nombre de algo que no se deshace, 2."""
    if op == "enviar":
        return 2
    c = d.get("clase")
    if c == "enlace" and _href_navegable(d.get("href", "")):
        return 0
    if c == "boton":
        if d.get("form", -1) >= 0 and d.get("tipo") in ("submit", "image", ""):
            return 2
        if _RE_PELIGRO.search(d.get("nombre", "")) or _RE_PELIGRO.search(d.get("id", "") + " " + d.get("name", "")):
            return 2
        return 1
    if c == "enlace" and _RE_PELIGRO.search(d.get("nombre", "")):
        return 2               # (un «enlace» sin dirección que hace algo con su código)
    return 1


def _clase_vista(d, idioma="es"):
    i = B.IDIOMAS.index(idioma) if idioma in B.IDIOMAS else 0
    return _CLASES.get(d.get("clase"), _CLASES["boton"])[i]


def _linea(ref, d, sitio_pagina):
    """Una línea de la lista para el modelo: «[e5] botón «Entrar»», «[e8] campo «Contraseña» (SECRETO…)»."""
    n = _corto(d.get("nombre"), 40) or "(sin nombre)"
    c = d["clase"]
    if c == "enlace":
        s = f"[{ref}] enlace «{n}»"
        destino = _sitio(d.get("href"))
        if d.get("href", "").startswith(("http:", "https:")) and not _mismo_sitio(destino, sitio_pagina):
            s += f" → {destino}"
        elif not _href_navegable(d.get("href", "")):
            s += " (hace algo en la página)"
    elif c == "boton":
        s = f"[{ref}] botón «{n}»"
        if _nivel_el(d) == 2:
            s += " (pide permiso antes)"
    elif c == "campo":
        if d.get("secreto"):
            s = f"[{ref}] campo «{n}» (SECRETO: lo escribe la persona)"
        else:
            tipo = {"": "texto", "text": "texto", "textarea": "texto largo", "search": "búsqueda", "email": "correo",
                    "tel": "teléfono", "number": "número", "url": "dirección"}.get(d.get("tipo"), d.get("tipo") or "texto")
            s = f"[{ref}] campo «{n}» ({tipo})" + (f" = «{_corto(d.get('valor'), 40)}»" if d.get("valor") else "")
    elif c == "lista":
        s = f"[{ref}] lista «{n}» = «{_corto(d.get('elegida'), 30)}» ({d.get('n_opciones', 0)} opciones)"
    elif c in ("casilla", "opcion"):
        s = f"[{ref}] {'casilla' if c == 'casilla' else 'opción'} «{n}» ({'marcada' if d.get('marcada') else 'sin marcar'})"
    else:
        s = f"[{ref}] subir archivo «{n}» (lo hace la persona)"
    if d.get("dis"):
        s += " (desactivado)"
    return s


_ULTIMA = weakref.WeakKeyDictionary()      # Refs de cada tarea -> la referencia «w» de su última lectura


def _presentar(vista, ctx, que="todo", pagina=1, buscar="", primera_extra="", notas_extra=()):
    """La observación de una lectura: la primera línea se entiende sola; luego, como DATO, el título, un trozo del texto
    y la lista numerada. Solo los elementos que se enseñan reciben referencia «e…» (la de esta lectura)."""
    idioma = B.idioma_de(ctx)
    local = bool(getattr(ctx, "local", False))
    tope = B.TOPE_OBS_LOCAL if local else B.TOPE_OBS
    max_els = TOPE_ELEMENTOS_LOCAL if local else TOPE_ELEMENTOS
    sitio = _sitio(vista.url)
    refs = ctx.refs
    previa = _ULTIMA.get(refs)
    wref = refs.poner("w", vista.token, vista=f"página de {sitio}", origen="lectura")
    if previa and previa != wref:
        refs.olvidar("e", padre=previa)
    _ULTIMA[refs] = wref
    q = _plegar(buscar)
    indices = [i for i, d in enumerate(vista.els)
               if not q or q in _plegar(d.get("nombre")) or q in _plegar(d.get("ph")) or q in _plegar(d.get("href"))]
    notas = list(vista.notas) + [n for n in notas_extra if n]
    # sitio para lo leído: lo que queda tras la primera línea, el origen, las marcas y las notas
    cab_ejemplo = f"navegador {wref} (ok) · {sitio} · {len(indices)} elementos; aquí del 9999 al 9999{primera_extra}"
    origen = f"página de {sitio}"
    fijo = len(cab_ejemplo) + len(origen) + 30 + 2 * len(B.MARCA) + sum(len(n[:200]) + 1 for n in notas) + 60
    sitio_datos = max(120, tope - fijo)
    cabeza = f"«{_corto(vista.titulo, 80)}»\n"
    sitio_datos -= len(cabeza)
    texto = re.sub(r"\n\s*\n+", "\n", vista.texto or "").strip()
    if q and que != "elementos":
        texto = "\n".join(ln for ln in texto.split("\n") if q in _plegar(ln))
    trozos = []
    if que == "texto":
        paso = max(80, sitio_datos)
        partes = [texto[i:i + paso] for i in range(0, len(texto), paso)] or [""]
        n = min(max(1, pagina), len(partes))
        cuerpo = partes[n - 1]
        primera = f"navegador {wref} (ok) · {sitio} · texto, parte {n} de {len(partes)}{primera_extra}"
        if n < len(partes):
            notas.append(f"SIGUE: navegador leer que=texto pagina={n + 1}")
        trozos.append(cuerpo)
    else:
        sitio_texto = 0 if que == "elementos" else (min(len(texto), sitio_datos // 3) if indices else sitio_datos)
        if sitio_texto:
            corte = texto[:sitio_texto]
            trozos.append(corte + ("…" if len(texto) > sitio_texto else ""))
        sitio_lista = sitio_datos - sum(len(x) + 1 for x in trozos)
        # páginas de la lista: por número y por letras (con una referencia de ejemplo de 5 letras)
        paginas, actual, usado = [], [], 0
        for i in indices:
            largo = len(_linea("e9999", vista.els[i], sitio)) + 1
            if actual and (len(actual) >= max_els or usado + largo > sitio_lista):
                paginas.append(actual)
                actual, usado = [], 0
            actual.append(i)
            usado += largo
        if actual:
            paginas.append(actual)
        n = min(max(1, pagina), max(1, len(paginas)))
        mostrar = paginas[n - 1] if paginas else []
        lineas = []
        for i in mostrar:
            d = vista.els[i]
            ref = refs.poner("e", (vista.token, i), vista=f"{_clase_vista(d, idioma)} «{_corto(d.get('nombre'), 40)}»",
                             origen="lectura", padre=wref, token=vista.token, n=i, nav=True)
            lineas.append(_linea(ref, d, sitio))
        trozos.append("\n".join(lineas) if lineas else "(ningún elemento para usar)")
        if mostrar:
            a, b = indices.index(mostrar[0]) + 1, indices.index(mostrar[-1]) + 1
            primera = f"navegador {wref} (ok) · {sitio} · {len(indices)} elementos; aquí del {a} al {b}{primera_extra}"
        else:
            primera = f"navegador {wref} (ok) · {sitio} · ningún elemento{' con «' + _corto(buscar, 30) + '»' if q else ''}{primera_extra}"
        if n < len(paginas):
            notas.append(f"SIGUE: navegador leer que={'elementos' if que == 'elementos' else 'todo'} pagina={n + 1}"
                         + (f" buscar={_corto(buscar, 30)}" if q else ""))
        if vista.cortado:
            notas.append(f"AVISO: la página tiene más elementos de los que leo ({len(vista.els)}); usa buscar=\"…\"")
    if vista.marcos:
        notas.append(f"AVISO: la página tiene {vista.marcos} marcos (iframes) que no leo.")
    obs = B.obs(primera, cabeza + "\n".join(trozos), origen=origen, notas=notas, ctx=ctx)
    return obs, wref


# ================================================================ el navegador de trabajo (Chrome/Chromium por tubería)

def _carpeta_nav():
    """La carpeta del navegador de trabajo dentro de los datos de la app (perfiles y descargas a la espera)."""
    d = os.path.join(B.datos(), "asistente", "pc", "navegador")
    if B.en_pruebas() and not (B.raiz_pruebas() and _dentro(os.path.realpath(d), B.raiz_pruebas())):
        B.cerrojo("una ruta fuera de la carpeta de las pruebas (datos del navegador de trabajo)")
    os.makedirs(d, mode=0o700, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    return d


def _quitar_carpeta_propia(ruta):
    """Borra una carpeta NUESTRA (un perfil del navegador de trabajo): solo si está dentro de la carpeta del navegador."""
    base = os.path.realpath(_carpeta_nav())
    real = os.path.realpath(ruta)
    if _dentro(real, base) and real != base and os.path.basename(real).startswith(("perfil-", "cuarentena")):
        shutil.rmtree(real, ignore_errors=True)


def _alto(fd):
    """Una copia del descriptor en un número ≥ 10 (así llevarla al 3 o al 4 del hijo no pisa la otra)."""
    nuevo = fcntl.fcntl(fd, fcntl.F_DUPFD_CLOEXEC, 10)
    os.close(fd)
    return nuevo


def _detectar_real():
    """El Chrome/Chromium instalado que vale: {"nombre", "ruta", "snap": bool}, o None. Los de snap no valen: su perfil
    vive dentro del snap y el canal por tubería no está probado ahí."""
    B.cerrojo("buscar el navegador de trabajo")
    snap = None
    for n in NAVEGADORES:
        ruta = B.programa(n)
        if not ruta:
            continue
        real = os.path.realpath(ruta)
        es_snap = "/snap/" in real
        if not es_snap:
            try:
                with open(real, "rb") as f:
                    cabeza = f.read(4096)
                es_snap = cabeza.startswith(b"#!") and (b"/snap/" in cabeza or b"snap run" in cabeza)
            except OSError:
                continue
        if es_snap:
            snap = snap or {"nombre": n, "ruta": ruta, "snap": True}
            continue
        return {"nombre": n, "ruta": ruta, "snap": False}
    return snap


DETECTOR = _detectar_real


class _Navegador:
    """El navegador de trabajo en marcha: el proceso, el canal, la pestaña que manejamos y la última lectura."""

    estatico = False

    def __init__(self, proceso, canal_w, canal_r, perfil, visible):
        self.proceso = proceso
        self.perfil = perfil
        self.visible = visible
        self.version = ""
        self.objetivo = ""
        self.sesion = ""
        self.pestana_viva = False
        self.vista = None
        self.carpeta_local = ""            # carpeta con permiso de la página local abierta (para sus imágenes…)
        self.privados = set()              # direcciones de la red del alumno que ha dejado en la tarea en curso
        self.bloqueos = collections.deque(maxlen=20)
        self.ventanas = collections.deque(maxlen=10)
        self.avisos = collections.deque(maxlen=10)
        self.usado = time.monotonic()
        self.canal = _Canal(canal_w, canal_r, self._aviso)

    # ---- lo que llega sin pedirlo (en el hilo lector: contestar sin esperar)
    def _aviso(self, m):
        metodo, p, ses = m.get("method"), m.get("params") or {}, m.get("sessionId")
        if metodo == "Fetch.requestPaused":
            url = str((p.get("request") or {}).get("url") or "")
            if _hay_que_preguntar_nombre(url):
                # (saber a qué IP lleva un nombre puede tardar: en otro hilo, para no parar el lector)
                threading.Thread(target=self._decidir, args=(url, p.get("requestId"), ses), daemon=True).start()
            else:
                self._decidir(url, p.get("requestId"), ses)
        elif metodo == "Target.attachedToTarget" and ses:     # (solo lo que cuelga de NUESTRA pestaña)
            sid = p.get("sessionId")
            info = p.get("targetInfo") or {}
            if info.get("type") == "page":
                self.ventanas.append(str(info.get("url") or "")[:MAX_URL])
                self.canal.mandar("Target.closeTarget", {"targetId": info.get("targetId")})
            else:      # marcos y trabajadores de nuestra pestaña: el mismo filtro
                self.canal.mandar("Fetch.enable", {"patterns": [{"urlPattern": "*"}]}, sid)
                self.canal.mandar("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True,
                                                           "flatten": True}, sid)
            self.canal.mandar("Runtime.runIfWaitingForDebugger", {}, sid)
        elif metodo == "Target.targetCreated":
            info = p.get("targetInfo") or {}
            if info.get("type") == "page" and self.objetivo and info.get("openerId") == self.objetivo:
                self.ventanas.append(str(info.get("url") or "")[:MAX_URL])
                self.canal.mandar("Target.closeTarget", {"targetId": info.get("targetId")})
        elif metodo == "Target.targetDestroyed" and p.get("targetId") == self.objetivo:
            self.pestana_viva = False
        elif metodo == "Target.detachedFromTarget" and p.get("sessionId") == self.sesion:
            self.pestana_viva = False
        elif metodo == "Page.javascriptDialogOpening" and ses == self.sesion:
            self.avisos.append(_corto(p.get("message"), 120))
            self.canal.mandar("Page.handleJavaScriptDialog", {"accept": False}, ses)

    def _decidir(self, url, peticion, ses):
        try:
            ok, motivo = self._filtro(url)
        except Exception:  # noqa: BLE001  (si no se puede saber, no se deja)
            ok, motivo = False, "red"
        if ok:
            self.canal.mandar("Fetch.continueRequest", {"requestId": peticion}, ses)
        else:
            self.bloqueos.append((motivo, _sitio(url)))
            self.canal.mandar("Fetch.failRequest", {"requestId": peticion, "errorReason": "BlockedByClient"}, ses)

    def _filtro(self, url):
        """¿Puede el navegador pedir esta dirección? (True, "") o (False, motivo)."""
        try:
            p = urllib.parse.urlsplit(url)
        except ValueError:
            return False, "dirección rara"
        esq = p.scheme.lower()
        if esq in ("http", "https", "ws", "wss"):
            try:
                host = (p.hostname or "").lower()
            except ValueError:
                return False, "dirección rara"
            if host not in self.privados and _destino_privado(host):
                return False, "red"
            return True, ""
        if esq == "file":
            return (True, "") if self._archivo_ok(urllib.parse.unquote(p.path)) else (False, "archivo")
        if esq in ("data", "blob", "about"):
            return True, ""
        return False, "otro"

    def _archivo_ok(self, ruta):
        if not self.carpeta_local or not ruta.startswith("/"):
            return False
        real = os.path.realpath(ruta)
        return _dentro(real, self.carpeta_local) and B.zona_vedada(real, "leer") is None

    # ---- llamadas
    def llamar(self, metodo, params=None, ctx=None, segundos=10.0, sesion=True):
        s = self.sesion if sesion is True else (sesion or None)
        return self.canal.llamar(metodo, params, s, segundos, parar=(ctx.parar if ctx is not None else None))

    def preparar(self, ctx):
        v = self.llamar("Browser.getVersion", ctx=ctx, segundos=ESPERA_ARRANQUE, sesion=None)
        self.version = _corto(v.get("product"), 40)
        self.llamar("Browser.setDownloadBehavior", {"behavior": "deny"}, ctx, sesion=None)
        self.llamar("Target.setDiscoverTargets", {"discover": True}, ctx, sesion=None)
        self._pestana(ctx)

    def _pestana(self, ctx):
        ts = self.llamar("Target.getTargets", ctx=ctx, sesion=None).get("targetInfos") or []
        pagina = next((x for x in ts if isinstance(x, dict) and x.get("type") == "page"), None)
        tid = pagina.get("targetId") if pagina else self.llamar("Target.createTarget", {"url": INICIO}, ctx,
                                                                 sesion=None).get("targetId")
        sid = self.llamar("Target.attachToTarget", {"targetId": tid, "flatten": True}, ctx, sesion=None).get("sessionId")
        if not tid or not sid:
            raise _Caido()
        self.objetivo, self.sesion = tid, sid
        self.llamar("Page.enable", ctx=ctx)
        self.llamar("Fetch.enable", {"patterns": [{"urlPattern": "*"}]}, ctx)
        self.llamar("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True}, ctx)
        self.pestana_viva = True
        self.vista = None

    def vivo(self):
        return self.canal.vivo and (self.proceso is None or self.proceso.vivo())

    def al_empezar(self, ctx):
        """Antes de cada operación: la tarea en curso manda en qué direcciones de su red se puede entrar."""
        self.usado = time.monotonic()
        self.privados = set(_concedidos(ctx))     # (los sitios que ha dejado en esta tarea, también los de su red)
        if not self.pestana_viva:
            self._pestana(ctx)

    def _js(self, mundo, codigo, args, ctx, segundos=10.0):
        try:
            r = self.llamar("Runtime.callFunctionOn", {"functionDeclaration": codigo, "arguments": [{"value": args}],
                                                       "executionContextId": mundo, "returnByValue": True}, ctx, segundos)
        except _ErrorCdp as e:
            if "context" in e.mensaje.lower():
                raise _VistaVieja() from e
            raise
        if r.get("exceptionDetails"):
            raise _ErrorCdp("la página no ha dejado leerla")
        v = (r.get("result") or {}).get("value")
        return v if isinstance(v, dict) else {}

    def _mundo(self, ctx):
        ft = self.llamar("Page.getFrameTree", ctx=ctx).get("frameTree") or {}
        fid = (ft.get("frame") or {}).get("id")
        if not fid:
            raise _ErrorCdp("sin marco")
        w = self.llamar("Page.createIsolatedWorld", {"frameId": fid, "worldName": "asix-" + secrets.token_hex(4),
                                                     "grantUniveralAccess": False}, ctx)
        if not isinstance(w.get("executionContextId"), int):
            raise _ErrorCdp("sin mundo")
        return w["executionContextId"]

    def estado_pagina(self, ctx):
        try:
            r = self.llamar("Runtime.evaluate", {"expression": JS_ESTADO, "returnByValue": True}, ctx, 5)
        except _ErrorCdp:
            return {"url": "", "listo": "loading", "titulo": ""}
        v = (r.get("result") or {}).get("value")
        return v if isinstance(v, dict) else {"url": "", "listo": "loading", "titulo": ""}

    def asentar(self, ctx, segundos=15.0, pausa=0.3):
        """Espera (con tope y mirando Parar) a que la página acabe de cargar. Devuelve su estado."""
        fin = time.monotonic() + segundos
        time.sleep(pausa)
        st = {}
        while True:
            if ctx.parar():
                raise _Parado()
            st = self.estado_pagina(ctx)
            if st.get("listo") == "complete" or time.monotonic() > fin:
                return st
            time.sleep(0.2)

    def foto(self, ctx):
        token = secrets.token_hex(6)
        mundo = self._mundo(ctx)
        d = self._js(mundo, JS_LEER, {"token": token, "tope": TOPE_JS_ELEMENTOS, "texto": TOPE_JS_TEXTO}, ctx, 15)
        els = [e for e in (_limpiar_el(x) for x in (d.get("els") or [])[:TOPE_JS_ELEMENTOS]) if e]
        v = _Vista(token=token, url=str(d.get("url") or "")[:MAX_URL], titulo=_corto(d.get("titulo"), 120),
                   texto=str(d.get("texto") or "")[:TOPE_JS_TEXTO], total=int(d.get("total") or 0), els=els, mundo=mundo,
                   marcos=int(d.get("marcos") or 0) if isinstance(d.get("marcos"), int) else 0,
                   cortado=d.get("cortado") is True)
        self.vista = v
        return v

    def notas(self):
        """Lo que ha pasado por detrás desde la última vez (bloqueos, ventanas, avisos), para el modelo; y se vacía."""
        out = []
        if self.bloqueos:
            red = sum(1 for m, _ in self.bloqueos if m == "red")
            arch = sum(1 for m, _ in self.bloqueos if m == "archivo")
            otro = len(self.bloqueos) - red - arch
            partes = ([f"{red} a direcciones de la red del alumno"] if red else []) + \
                     ([f"{arch} a archivos sin permiso"] if arch else []) + ([f"{otro} de otro tipo"] if otro else [])
            out.append("BLOQUEADO por el programa: " + ", ".join(partes) + ".")
            self.bloqueos.clear()
        for u in list(self.ventanas)[:3]:
            out.append(f"VENTANA: la página quiso abrir otra ventana ({_sitio(u) if u else 'sin dirección'}); no la he "
                       f"abierto.")
        self.ventanas.clear()
        for a in list(self.avisos)[:2]:
            out.append(f"AVISO DE LA PÁGINA (contestado «no»): «{_corto(a, 80)}»")
        self.avisos.clear()
        return out

    def ir(self, ctx, url, segundos=30.0):
        """Navega la pestaña (la dirección ya está comprobada) y espera a que cargue."""
        r = self.llamar("Page.navigate", {"url": url}, ctx, segundos)
        if r.get("errorText"):
            err = str(r["errorText"])
            motivo = ("bloqueada por el programa" if "BLOCKED_BY_CLIENT" in err else
                      "no se encuentra el sitio" if "NAME_NOT_RESOLVED" in err else
                      "no contesta" if "TIMED_OUT" in err or "CONNECTION" in err else
                      "no existe" if "FILE_NOT_FOUND" in err else _corto(err.replace("net::", ""), 40))
            raise B.NoSePuede("no_carga", tabla=TEXTOS, motivo=motivo)
        self.vista = None
        return self.asentar(ctx, segundos)

    def accion(self, ctx, n, que, **mas):
        if self.vista is None:
            raise _VistaVieja()
        r = self._js(self.vista.mundo, JS_ACCION, {"token": self.vista.token, "n": n, "que": que, **mas}, ctx)
        if r.get("motivo") in ("vista", "cambiado"):
            raise _VistaVieja()
        return r

    def hay(self, ctx, texto):
        mundo = self._mundo(ctx)
        return self._js(mundo, JS_HAY, {"texto": texto}, ctx, 5)

    def atras(self, ctx):
        h = self.llamar("Page.getNavigationHistory", ctx=ctx)
        i, entradas = h.get("currentIndex"), h.get("entries") or []
        if not isinstance(i, int) or not 0 < i < len(entradas) or not isinstance(entradas[i - 1], dict):
            return None
        return entradas[i - 1]

    def cerrar(self):
        try:
            if self.canal.vivo:
                self.canal.llamar("Browser.close", None, None, 3.0)
        except Exception:  # noqa: BLE001
            pass
        self.canal.cerrar()
        try:
            if self.proceso is not None and self.proceso.esperar(3.0) is None and self.proceso.vivo():
                self.proceso.parar(2.0)
        except B.PruebaTocaOrdenador:
            raise
        except Exception:  # noqa: BLE001
            pass
        _quitar_carpeta_propia(self.perfil)


def _lanzar(ctx, det):
    """Lanza el navegador de trabajo con un perfil nuevo. (_Navegador, "") o (None, motivo en llano)."""
    base = _carpeta_nav()
    for n in os.listdir(base):                   # perfiles que quedaron de una vez que la app se cerró de golpe
        if n.startswith("perfil-"):
            _quitar_carpeta_propia(os.path.join(base, n))
    perfil = os.path.join(base, "perfil-" + secrets.token_hex(6))
    os.mkdir(perfil, 0o700)
    visible = bool(B.SISTEMA.entorno("WAYLAND_DISPLAY") or B.SISTEMA.entorno("DISPLAY"))
    args = [det["nombre"], *BANDERAS, f"--user-data-dir={perfil}", "--window-size=1200,900"]
    if not visible:
        args.append("--headless=new")
    args.append(INICIO)
    r1, w1 = os.pipe()        # nosotros escribimos en w1; el navegador lee en su 3
    r2, w2 = os.pipe()        # el navegador escribe en su 4; nosotros leemos en r2
    hijo_lee, hijo_escribe = _alto(r1), _alto(w2)
    try:
        r = B.arrancar(args, ctx, escritorio=True, fds={3: hijo_lee, 4: hijo_escribe})
    finally:
        os.close(hijo_lee)
        os.close(hijo_escribe)
    if not r.get("ok"):
        os.close(w1)
        os.close(r2)
        _quitar_carpeta_propia(perfil)
        return None, ("no está instalado" if r.get("no_encontrado") else _corto(r.get("rechazo") or "no arranca", 60))
    nav = _Navegador(r["proceso"], w1, r2, perfil, visible)
    try:
        nav.preparar(ctx)
    except (_Caido, _Agotado, _ErrorCdp, _Parado):
        nav.cerrar()
        return None, "no contesta por su canal"
    return nav, ""


# ================================================================ sin navegador: leer descargando (solo texto)

class _LectorHtml(html.parser.HTMLParser):
    """Texto visible y enlaces de un HTML, sin ejecutar nada. Se salta script, style, lo oculto (hidden,
    aria-hidden, display:none en línea) y lo que no se ve."""

    SALTAR = {"script", "style", "noscript", "template", "svg", "iframe", "object"}
    VACIOS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr", "param"}
    BLOQUES = {"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "header", "footer",
               "table", "ul", "ol", "form", "br", "hr", "pre", "blockquote", "nav", "main", "aside", "dd", "dt"}

    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.texto, self.titulo, self.enlaces = [], "", []
        self._saltar = []         # pila de etiquetas que se están saltando
        self._en_titulo = False
        self._enlace = None
        self._letras = 0

    def _oculto(self, attrs):
        a = dict(attrs)
        estilo = re.sub(r"\s+", "", str(a.get("style") or "")).lower()
        return ("hidden" in a or str(a.get("aria-hidden") or "").lower() == "true" or "display:none" in estilo
                or "visibility:hidden" in estilo)

    def handle_starttag(self, tag, attrs):
        if tag == "title" and not self._saltar:
            self._en_titulo = True
            return
        if self._saltar:
            if tag not in self.VACIOS:
                self._saltar.append(tag)
            return
        if tag in self.SALTAR or (tag not in self.VACIOS and self._oculto(attrs)):
            if tag not in self.VACIOS:
                self._saltar.append(tag)
            return
        if tag in self.BLOQUES:
            self.texto.append("\n")
        a = dict(attrs)
        if tag == "a" and a.get("href") and len(self.enlaces) < TOPE_JS_ELEMENTOS:
            href = urllib.parse.urljoin(self.base, str(a.get("href")).strip())
            self._enlace = {"href": href[:MAX_URL], "texto": [], "titulo": a.get("aria-label") or a.get("title") or ""}
        if tag == "img" and self._enlace is not None and a.get("alt"):
            self._enlace["texto"].append(str(a.get("alt")))

    def handle_endtag(self, tag):
        if tag == "title":
            self._en_titulo = False
            return
        if self._saltar:
            if self._saltar[-1] == tag:
                self._saltar.pop()
            elif tag in self._saltar:
                while self._saltar and self._saltar.pop() != tag:
                    pass
            return
        if tag == "a" and self._enlace is not None:
            e = self._enlace
            self._enlace = None
            nombre = _corto(" ".join(e["texto"]) or e["titulo"], 80)
            if _href_navegable(e["href"]):
                self.enlaces.append({"clase": "enlace", "tag": "a", "tipo": "", "nombre": nombre, "href": e["href"],
                                     "firma": "A||" + nombre + "|" + e["href"]})
        if tag in self.BLOQUES:
            self.texto.append("\n")

    def handle_data(self, data):
        if self._en_titulo:
            self.titulo += data
            return
        if self._saltar or self._letras > TOPE_JS_TEXTO:
            return
        self.texto.append(data)
        self._letras += len(data)
        if self._enlace is not None:
            self._enlace["texto"].append(data)


def _desde_html(datos, url, tipo=""):
    """De los bytes de una página a (título, texto, enlaces). Con el juego de letras de la cabecera o del propio HTML."""
    m = re.search(r"charset=([\w\-]+)", tipo or "", re.I) or re.search(rb"<meta[^>]+charset=[\"']?([\w\-]+)", datos[:4096], re.I)
    cod = m.group(1) if m else "utf-8"
    if isinstance(cod, bytes):
        cod = cod.decode("ascii", "ignore")
    try:
        texto = datos.decode(cod or "utf-8", "replace")
    except LookupError:
        texto = datos.decode("utf-8", "replace")
    if "html" not in (tipo or "").lower() and not re.search(r"<(html|body|p|div|a)\b", texto[:4096], re.I):
        return "", texto[:TOPE_JS_TEXTO], []
    lector = _LectorHtml(url)
    try:
        lector.feed(texto)
        lector.close()
    except Exception:  # noqa: BLE001  (un HTML roto: lo que se haya podido leer)
        pass
    plano = re.sub(r"[ \t\r\f\v]+", " ", "".join(lector.texto))
    plano = re.sub(r" *\n[ \n]*", "\n", plano).strip()
    return _corto(lector.titulo, 120), plano[:TOPE_JS_TEXTO], lector.enlaces


class _Estatico:
    """Sin navegador de trabajo: se lee la página DESCARGÁNDOLA (o leyendo el archivo), solo texto y enlaces."""

    estatico = True
    version = ""
    visible = False

    def __init__(self, motivo):
        self.motivo = motivo
        self.vista = None
        self.historial = []
        self.usado = time.monotonic()

    def vivo(self):
        return True

    def al_empezar(self, ctx):
        self.usado = time.monotonic()

    def notas(self):
        return [f"SIN NAVEGADOR DE TRABAJO ({self.motivo}): leo la página sin ejecutar su código; puede faltar "
                f"contenido y no puedo rellenar ni pulsar botones."]

    def cargar(self, ctx, url, ruta=None, segundos=20.0):
        if ruta is not None:
            datos, _ = B.leer_bytes(ruta, TOPE_PAGINA)
            tipo = "text/html" if ruta.nombre.lower().endswith((".html", ".htm", ".xhtml")) else "text/plain"
            final = url
        else:
            privados = frozenset(_concedidos(ctx))
            r = RED.pedir(url, tope=TOPE_PAGINA, segundos=segundos, parar=ctx.parar, privados=privados)
            if not r.get("ok"):
                raise B.NoSePuede("no_carga", tabla=TEXTOS, motivo=_corto(r.get("motivo") or f"código {r.get('codigo')}", 60))
            datos, tipo, final = r.get("cuerpo") or b"", r.get("tipo") or "", r.get("url") or url
            if tipo and not re.search(r"text/|html|xml|json", tipo, re.I):
                raise B.NoSePuede("no_carga", tabla=TEXTOS, motivo="no es una página; para bajarlo usa «descargar»")
        titulo, texto, enlaces = _desde_html(datos, final, tipo)
        els = [e for e in (_limpiar_el(x) for x in enlaces) if e]
        v = _Vista(token=secrets.token_hex(6), url=final, titulo=titulo or _sitio(final), texto=texto, total=len(texto),
                   els=els, estatico=True, cortado=len(enlaces) >= TOPE_JS_ELEMENTOS)
        if self.vista is not None:
            self.historial.append(self.vista)
            del self.historial[:-20]
        self.vista = v
        return v

    def cerrar(self):
        self.vista, self.historial = None, []


# ================================================================ la red de verdad (sin navegador y para descargas)

def _url_prohibida(url, solo_https=False, privados=frozenset()):
    """El motivo (en castellano) si no se puede pedir esa dirección sin navegador; None si se puede."""
    try:
        p = urllib.parse.urlsplit(str(url or ""))
    except ValueError:
        return "dirección rara"
    if p.scheme not in (("https",) if solo_https else ("http", "https")):
        return "solo https" if solo_https else "solo http o https"
    if p.username or p.password or not p.hostname:
        return "dirección rara"
    if _host_privado(p.hostname) and (solo_https or p.hostname.lower() not in privados):
        return "dirección de tu red"
    return None


_IPS_HILO = threading.local()          # las IP ya comprobadas del salto en curso (de este hilo)


class _Red:
    """Pide una dirección por la red, salto a salto (cada redirección se vuelve a comprobar: nada hacia la red del
    alumno ni fuera de http/https), con tope de tiempo y de tamaño y mirando Parar. `salto` y `ips` son las piezas que
    tocan la red de verdad (las pruebas las cambian)."""

    AGENTE = "Mozilla/5.0 (X11; Linux x86_64) lector-de-paginas"

    def __init__(self, salto=None, ips=None):
        self._salto = salto or self._salto_real
        self._ips = ips or self._ips_reales

    @staticmethod
    def _ips_reales(host):
        B.cerrojo("la red (buscar un nombre)")
        import socket
        try:
            return {i[4][0] for i in socket.getaddrinfo(host, None)}
        except OSError:
            return set()

    @staticmethod
    def _salto_real(url, segundos):
        """Un salto por la red de verdad, conectando a la IP que ya ha comprobado `pedir` (así el nombre no puede
        cambiar a una IP de la red del alumno entre mirar y conectar). Sin seguir redirecciones. (No probado en un
        ordenador real por quien lo escribió: ver el guion de prueba real.)"""
        B.cerrojo("la red")
        import http.client
        import socket
        import ssl
        p = urllib.parse.urlsplit(url)
        host = (p.hostname or "").lower()
        https = p.scheme.lower() == "https"
        puerto = p.port or (443 if https else 80)
        fijas = getattr(_IPS_HILO, "v", None)
        ips = list(fijas[1]) if fijas and fijas[0] == host else []
        if not ips:
            return {"codigo": 0, "motivo": "no sé a qué dirección lleva"}
        espera = max(1.0, min(20.0, segundos))
        contexto = ssl.create_default_context() if https else None

        class _Conexion(http.client.HTTPSConnection if https else http.client.HTTPConnection):
            def connect(self):
                sock = socket.create_connection((ips[0], puerto), espera)
                self.sock = contexto.wrap_socket(sock, server_hostname=host) if https else sock

        con = _Conexion(host, puerto, timeout=espera, **({"context": contexto} if https else {}))
        ruta = urllib.parse.urlunsplit(("", "", p.path or "/", p.query, ""))
        try:
            con.request("GET", ruta, headers={"User-Agent": _Red.AGENTE, "Accept": "*/*", "Accept-Encoding": "identity"})
            r = con.getresponse()
        except (OSError, http.client.HTTPException, ssl.SSLError, ValueError) as e:
            con.close()
            return {"codigo": 0, "motivo": _corto(type(e).__name__, 60)}
        cab = r.headers
        try:
            nombre = cab.get_filename() or ""
        except Exception:  # noqa: BLE001
            nombre = ""

        def cerrar():
            r.close()
            con.close()
        return {"codigo": r.status or 0, "tipo": cab.get("Content-Type", ""), "ubicacion": cab.get("Location", ""),
                "largo": cab.get("Content-Length", ""), "nombre": nombre, "leer": r.read, "cerrar": cerrar}

    def pedir(self, url, *, tope, segundos=20.0, parar=None, solo_https=False, privados=frozenset(), archivo=None):
        """{"ok", "codigo", "tipo", "nombre", "url", "cuerpo" (si no se da `archivo`), "bytes", "cortado", "motivo"}.
        Con `archivo` (un descriptor abierto para escribir), lo bajado va ahí por trozos y pasar del tope es un fallo."""
        inicio = time.monotonic()
        for _ in range(6):
            motivo = _url_prohibida(url, solo_https, privados)
            if motivo:
                return {"ok": False, "motivo": motivo, "url": url}
            host = (urllib.parse.urlsplit(url).hostname or "").lower()
            ips = set(self._ips(host) or ())
            if host not in privados and any(_host_privado(ip) for ip in ips):
                return {"ok": False, "motivo": "dirección de tu red", "url": url}
            queda = segundos - (time.monotonic() - inicio)
            if queda <= 0:
                return {"ok": False, "motivo": "se ha acabado el tiempo", "url": url}
            _IPS_HILO.v = (host, sorted(ips))          # (el salto de verdad conecta a estas, ya comprobadas)
            try:
                r = self._salto(url, queda)
            finally:
                _IPS_HILO.v = None
            codigo = r.get("codigo") or 0
            if codigo in (301, 302, 303, 307, 308) and r.get("ubicacion"):
                if r.get("cerrar"):
                    r["cerrar"]()
                url = urllib.parse.urljoin(url, r["ubicacion"])
                continue
            if not codigo or not r.get("leer"):
                return {"ok": False, "motivo": r.get("motivo") or "no contesta", "url": url}
            try:
                largo = int(r.get("largo") or 0)
            except ValueError:
                largo = 0
            if archivo is not None and largo > tope:
                r["cerrar"]()
                return {"ok": False, "motivo": "grande", "url": url, "codigo": codigo}
            trozos, total, cortado = [], 0, False
            try:
                while True:
                    if parar is not None and parar():
                        return {"ok": False, "motivo": "parado", "url": url}
                    if time.monotonic() - inicio > segundos:
                        return {"ok": False, "motivo": "se ha acabado el tiempo", "url": url}
                    b = r["leer"](65536)
                    if not b:
                        break
                    if total + len(b) > tope:
                        if archivo is not None:
                            return {"ok": False, "motivo": "grande", "url": url, "codigo": codigo}
                        b = b[:tope - total]
                        cortado = True
                    total += len(b)
                    if archivo is not None:
                        vista = memoryview(b)
                        while vista:
                            vista = vista[os.write(archivo, vista):]
                    else:
                        trozos.append(b)
                    if cortado:
                        break
            finally:
                if r.get("cerrar"):
                    r["cerrar"]()
            return {"ok": 200 <= codigo < 300, "codigo": codigo, "tipo": _corto(r.get("tipo"), 100),
                    "nombre": str(r.get("nombre") or "")[:200], "url": url, "bytes": total, "cortado": cortado,
                    "cuerpo": b"".join(trozos) if archivo is None else None,
                    "motivo": "" if 200 <= codigo < 300 else f"código {codigo}"}
        return {"ok": False, "motivo": "demasiadas redirecciones", "url": url}


RED = _Red()


# ================================================================ el estado del módulo (un navegador por app)

_NAV = {"m": None}                  # el motor en marcha: _Navegador, _Estatico o None
_CERROJO = threading.Lock()         # una operación cada vez
_CUARENTENA = {}                    # huella -> {"ruta", "nombre", "bytes", "sitio", "t", "programa"}
_VIGIA = {"hilo": None}


def _vigilar():
    """Cierra el navegador de trabajo si nadie lo usa en INACTIVO segundos (nada se queda abierto sin tope)."""
    while True:
        time.sleep(15)
        m = _NAV["m"]
        if m is None:
            _VIGIA["hilo"] = None
            return
        if time.monotonic() - m.usado > INACTIVO and _CERROJO.acquire(timeout=0.5):
            try:
                if _NAV["m"] is m:
                    _cerrar_motor()
            finally:
                _CERROJO.release()


def _motor(ctx, crear=False):
    m = _NAV["m"]
    if m is not None and not m.vivo():
        _cerrar_motor()
        m = None
    if m is not None or not crear:
        return m
    det = DETECTOR()
    if det is None:
        m = _Estatico("no está instalado")
    elif det.get("snap"):
        m = _Estatico("el que hay es de snap")
    else:
        nav, motivo = _lanzar(ctx, det)
        m = nav or _Estatico(motivo)
    _NAV["m"] = m
    if not m.estatico and _VIGIA["hilo"] is None:
        _VIGIA["hilo"] = threading.Thread(target=_vigilar, daemon=True, name="asix-navegador-vigia")
        _VIGIA["hilo"].start()
    return m


def _cerrar_motor():
    m, _NAV["m"] = _NAV["m"], None
    if m is not None:
        m.cerrar()
    _limpiar_cuarentena(todo=True)
    return m is not None


def cerrar_todo():
    """Cierra el navegador de trabajo (al salir de la app). No lanza."""
    try:
        with _CERROJO:
            _cerrar_motor()
    except B.PruebaTocaOrdenador:
        raise
    except Exception:  # noqa: BLE001
        pass


def estado(idioma="es"):
    """Cómo está el navegador de trabajo, para la página: {"abierto", "modo": "navegador"|"texto"|"", "visible",
    "version", "texto"}."""
    m = _NAV["m"]
    if m is None:
        return {"abierto": False, "modo": "", "visible": False, "version": "", "texto": _t("estado_nada", idioma)}
    if m.estatico:
        return {"abierto": True, "modo": "texto", "visible": False, "version": "",
                "texto": _t("estado_texto", idioma, motivo=m.motivo)}
    return {"abierto": True, "modo": "navegador", "visible": m.visible, "version": m.version,
            "texto": _t("estado_navegador", idioma, version=m.version)}


# ================================================================ el catálogo

OPS = {
    "abrir": {"nivel": 0, "args": ("url",), "segundos": 40},
    "leer": {"nivel": 0, "args": ("que", "pagina", "buscar"), "segundos": 20},
    "pulsar": {"nivel": 1, "args": ("ref",), "segundos": 30, "nivel_segun_elemento": True},
    "escribir": {"nivel": 1, "args": ("ref", "texto"), "segundos": 15},
    "elegir": {"nivel": 1, "args": ("ref", "opcion"), "segundos": 15},
    "enviar": {"nivel": 2, "args": ("ref",), "segundos": 40},
    "esperar": {"nivel": 0, "args": ("texto", "segundos"), "segundos": MAX_ESPERA + 5},
    "descargar": {"nivel": 1, "args": ("ref", "destino"), "segundos": 150, "tarjeta_siempre": True},
    "volver": {"nivel": 0, "args": (), "segundos": 30},
    "cerrar": {"nivel": 0, "args": (), "segundos": 15},
}
_QUE_LEER = {"todo": "todo", "": "todo", "pagina": "todo", "page": "todo", "texto": "texto", "text": "texto",
             "elementos": "elementos", "elements": "elementos", "enlaces": "elementos", "links": "elementos",
             "botones": "elementos", "campos": "elementos", "formulario": "elementos", "form": "elementos"}


def _entero(v, defecto, menos, mas):
    n, motivo = B.numero(v, "n", -10 ** 9, 10 ** 9, defecto=defecto)
    return defecto if motivo else min(mas, max(menos, n))


def _ref_elemento(ref, ctx):
    """La entrada de una referencia «e…» de una página (no de una ventana), o None."""
    refs = getattr(ctx, "refs", None)
    e = refs.ver(ref, "e") if refs is not None and B.es_ref(ref) else None
    return e if e and e.get("nav") else None


@B.validador
def validar(op, args, ctx):
    """(args_normalizados, None) o (None, motivo corto para el modelo). No hace nada ni toca nada. Lo que devuelve
    vuelve a valer tal cual (validar dos veces da lo mismo)."""
    if op not in OPS:
        return None, f"operación desconocida: {_corto(op, 30)}; valen: {', '.join(OPS)}"
    a = {k: v for k, v in dict(args or {}).items() if not str(k).startswith("_")}
    out = {}
    if op == "abrir":
        url = a.get("url", a.get("valor", a.get("ref", a.get("archivo"))))
        if not isinstance(url, str) or not url.strip():
            return None, "abrir necesita la dirección (url) o una página .html de tus carpetas"
        url = url.strip()
        if len(url) > MAX_URL or any(unicodedata.category(c) == "Cc" for c in url):
            return None, "dirección demasiado larga o con caracteres raros"
        if B.es_ref(url) and url.lower().startswith("e"):
            e = _ref_elemento(url, ctx)
            if e is None:
                return None, f"{url} no es un elemento de la última página leída"
            return {"ref": url.lower(), "_elemento": e.get("vista", url)}, None
        if B.es_ref(url) or url.startswith(("~", "/", "file:")) or url.lower().endswith(EXT_LOCALES) and "://" not in url \
                and not re.match(r"^[\w.-]+\.[a-z]{2,}(/|$)", url, re.I):
            out["archivo"] = url
        else:
            u = _normalizar_url(url)
            if not u:
                return None, "solo direcciones http o https (o una página .html de tus carpetas)"
            if not urllib.parse.urlsplit(u).path:
                partes = urllib.parse.urlsplit(u)
                u = urllib.parse.urlunsplit((partes.scheme, partes.netloc, "/", partes.query, partes.fragment))
            if _dato_sensible(u):
                return None, "la dirección lleva una clave o contraseña dentro: no se abre"
            out["url"] = u
            out["_sitio"] = _sitio(u)
        return out, None
    if op == "leer":
        que = _plegar(a.get("que", a.get("tipo", "todo")))
        if que not in _QUE_LEER:
            return None, "que = todo, texto o elementos"
        buscar = a.get("buscar", "")
        if not isinstance(buscar, str) or len(buscar) > MAX_BUSCAR:
            return None, f"buscar: un texto de hasta {MAX_BUSCAR} letras"
        return {"que": _QUE_LEER[que], "pagina": _entero(a.get("pagina"), 1, 1, 50), "buscar": buscar.strip()}, None
    if op in ("volver", "cerrar"):
        return {}, None
    if op == "esperar":
        texto = a.get("texto", "")
        if not isinstance(texto, str) or len(texto) > 100 or any(unicodedata.category(c) == "Cc" for c in texto):
            return None, "esperar: un texto de hasta 100 letras (o nada, para esperar a que cargue)"
        return {"texto": texto.strip(), "segundos": _entero(a.get("segundos"), 10, 1, MAX_ESPERA)}, None
    # las de un elemento
    ref = str(a.get("ref", a.get("elemento", a.get("n", ""))) or "").strip().lower()
    if re.fullmatch(r"[1-9][0-9]{0,5}", ref):
        ref = "e" + ref
    if not re.fullmatch(r"e[1-9][0-9]{0,5}", ref):
        return None, f"{op} necesita la referencia de un elemento de la página (como «e5»): primero navegador leer"
    e = _ref_elemento(ref, ctx)
    if e is None:
        return None, f"{ref} no es un elemento de la última página leída: vuelve a leerla"
    out = {"ref": ref, "_elemento": e.get("vista", ref)}
    m = _NAV["m"]
    if m is not None and m.vista is not None and e.get("token") == m.vista.token and e.get("n", -1) < len(m.vista.els):
        d = m.vista.els[e["n"]]
        out["_sitio"] = _sitio(m.vista.url)
        out["_nivel"] = _nivel_el(d, op) if op in ("pulsar", "enviar") else OPS[op]["nivel"]
    if op == "escribir":
        texto = a.get("texto", a.get("valor"))
        if not isinstance(texto, str) or not texto:
            return None, "escribir necesita el texto"
        if len(texto) > MAX_TEXTO or any(unicodedata.category(c) == "Cc" and c not in "\n\t" for c in texto):
            return None, f"el texto: hasta {MAX_TEXTO} letras y sin caracteres raros"
        import peligro
        if peligro.contrasena_en_texto(texto) or peligro.clave_api(texto):
            return None, "eso parece una contraseña o una clave: no se escribe (lo escribe el alumno)"
        out["texto"] = texto
    if op == "elegir":
        opcion = a.get("opcion", a.get("valor", a.get("texto")))
        if not isinstance(opcion, str) or not opcion.strip() or len(opcion) > MAX_OPCION:
            return None, f"elegir necesita la opción (hasta {MAX_OPCION} letras)"
        out["opcion"] = opcion.strip()
    if op == "descargar":
        destino = a.get("destino", "descargas")
        if not isinstance(destino, str) or not destino.strip() or len(destino) > 1000:
            return None, "destino: una carpeta (como «descargas» o «~/Documentos»)"
        out["destino"] = destino.strip()
    return out, None


def nivel(op, args, ctx):
    """El nivel DE VERDAD de esta acción (lo decide el programa): pulsar depende del elemento; descargar y enviar
    llevan siempre su tarjeta."""
    a, motivo = validar(op, args, ctx)
    if motivo:
        return OPS.get(op, {}).get("nivel", 2)
    return a.get("_nivel", OPS[op]["nivel"])


def describir(op, args, idioma="es"):
    """La frase llana de la tarjeta y del registro (la escribe el programa, con lo que dejó `validar`)."""
    a = dict(args or {})
    sitio = a.get("_sitio") or "la página"
    elemento = a.get("_elemento") or a.get("ref") or "?"
    if op == "abrir":
        que = sitio if a.get("url") else B.vista(a.get("archivo", "")) if str(a.get("archivo", "")).startswith("/") \
            else _corto(a.get("archivo") or a.get("url"), 60)
        return _t("d_abrir", idioma, que=que)
    if op == "escribir":
        return _t("d_escribir", idioma, texto=_corto(B.tapar(a.get("texto", "")), 80), elemento=elemento, sitio=sitio)
    if op == "elegir":
        return _t("d_elegir", idioma, opcion=_corto(a.get("opcion"), 60), elemento=elemento, sitio=sitio)
    if op == "esperar":
        if a.get("texto"):
            return _t("d_esperar", idioma, texto=_corto(a["texto"], 60), s=a.get("segundos", 10))
        return _t("d_esperar_carga", idioma, s=a.get("segundos", 10))
    if op == "descargar":
        destino = a.get("destino", "descargas")
        return _t("d_descargar", idioma, elemento=elemento, sitio=sitio, destino=_corto(destino, 60))
    if op in ("pulsar", "enviar"):
        return _t("d_" + op, idioma, elemento=elemento, sitio=sitio)
    if op in ("leer", "volver", "cerrar"):
        return _t("d_" + op, idioma)
    return _corto(op, 30)


# ================================================================ hacer

@B.seguro
def hacer(op, args, ctx):
    a, motivo = validar(op, args, ctx)
    if motivo:
        return B.rechazado(motivo, ctx)
    idioma = B.idioma_de(ctx)
    if not _CERROJO.acquire(timeout=5):
        return B.resultado("no_puedo", _t("ocupado", idioma), "no_puedo: el navegador de trabajo está ocupado.")
    try:
        if op == "cerrar":
            hubo = _cerrar_motor()
            return B.resultado("hecho" if hubo else "ya_estaba", _t("cerrado" if hubo else "ya_cerrado", idioma),
                               "navegador cerrar (ok) · cerrado y su perfil borrado" if hubo else
                               "navegador cerrar · ya estaba cerrado", comprobado=True)
        if op == "abrir" and "ref" not in a:
            previo = _motor(ctx)
            fallo = _antes_de_abrir(previo, a, ctx)
            if fallo:
                return fallo
        m = _motor(ctx, crear=(op == "abrir"))
        if m is None:
            return B.resultado("no_puedo", _t("nada_abierto", idioma),
                               "no_puedo: no hay ninguna página abierta; primero navegador abrir.")
        m.al_empezar(ctx)
        try:
            return _OPS_HACER[op](m, a, ctx)
        except _VistaVieja:
            return B.resultado("no_puedo", _t("vista_vieja", idioma),
                               "rechazado: la página ha cambiado desde la lectura; no se ha hecho nada. SIGUE: navegador leer")
        except _Parado:
            return B.resultado("fallo", B.t("parado", idioma), "parado: el alumno ha pulsado Parar.")
        except _Agotado:
            return B.resultado("fallo", _t("agotado", idioma), "fallo: el navegador de trabajo no ha contestado a tiempo.")
        except _Caido:
            _cerrar_motor()
            return B.resultado("fallo", _t("caido", idioma), "fallo: el navegador de trabajo se ha cerrado.")
        except _ErrorCdp as e:
            return B.resultado("fallo", _t("no_va", idioma, motivo=_corto(e.mensaje, 60)),
                               f"fallo: el navegador de trabajo ha dicho «{_corto(e.mensaje, 80)}».")
    finally:
        _CERROJO.release()


def _resultado_vista(m, ctx, clave, texto_datos=None, comprobado=True, que="todo", pagina=1, buscar="", extra=""):
    v = m.vista
    obs, wref = _presentar(v, ctx, que, pagina, buscar, primera_extra=extra, notas_extra=m.notas())
    datos = {"titulo": _corto(v.titulo, 60), "sitio": _sitio(v.url)}
    datos.update(texto_datos or {})
    return B.resultado("hecho", _t(clave, B.idioma_de(ctx), **datos), obs, refs={wref: f"página de {_sitio(v.url)}"},
                       comprobado=comprobado)


def _comprobar_url(m, ctx, url, por_enlace=False):
    """¿Puede ESTA tarea abrir esa dirección? None si sí; si no, el resultado (tarjeta o rechazo). Las páginas locales,
    con el permiso de su carpeta. Devuelve también la ruta resuelta de una página local: (resultado, ruta)."""
    p = urllib.parse.urlsplit(url)
    if p.scheme == "file":
        ruta, fallo = B.resolver(urllib.parse.unquote(p.path), "leer", ctx)
        if fallo:
            return fallo, None
        if ruta.tipo != "archivo" or not ruta.nombre.lower().endswith(EXT_LOCALES):
            raise _no("local_mala")
        return None, ruta
    host = (p.hostname or "").lower()
    if _dato_sensible(url):
        raise _no("url_dato")
    if _destino_privado(host):
        return (None if host in _concedidos(ctx) else _pide_web(host, url, ctx)), None
    actual = _sitio(m.vista.url) if m is not None and m.vista is not None else ""
    if por_enlace or _conocido(url) or _web_dada(host, ctx) or (actual and _mismo_sitio(_sitio(url), actual)):
        return None, None
    return _pide_web(host, url, ctx), None


def _abrir_url(m, ctx, url, por_enlace=False, clave="abierto", nombre=""):
    fallo, ruta = _comprobar_url(m, ctx, url, por_enlace)
    if fallo:
        return fallo
    if ruta is not None:
        url = "file://" + urllib.parse.quote(ruta.real)
    if m.estatico:
        m.cargar(ctx, url, ruta)
    else:
        if ruta is not None:
            m.carpeta_local = ruta.padre
        m.privados = set(_concedidos(ctx))
        m.ir(ctx, url)
        m.foto(ctx)
    final = m.vista.url
    comprobado = bool(final) and not final.startswith("about:")
    return _resultado_vista(m, ctx, clave, {"nombre": nombre}, comprobado=comprobado)


def _antes_de_abrir(m, a, ctx):
    """Los permisos de «abrir» se miran ANTES de lanzar el navegador: sin el sí, no se arranca nada."""
    try:
        if "archivo" in a:
            entrada = a["archivo"]
            if entrada.startswith("file:"):
                entrada = urllib.parse.unquote(urllib.parse.urlsplit(entrada).path)
            ruta, fallo = B.resolver(entrada, "leer", ctx)
            if fallo:
                return fallo
            if ruta.tipo != "archivo" or not ruta.nombre.lower().endswith(EXT_LOCALES):
                raise _no("local_mala")
            return None
        return _comprobar_url(m, ctx, a["url"])[0]
    except ValueError:
        raise _no("url_mala") from None


def _h_abrir(m, a, ctx):
    if "ref" in a:                                     # «abrir e5»: un enlace de la página leída
        _, d = _elemento(m, ctx, a["ref"])
        if d["clase"] != "enlace" or not _href_navegable(d.get("href", "")):
            raise _no("no_enlace", nombre=_corto(d.get("nombre"), 40))
        return _abrir_url(m, ctx, d["href"], por_enlace=True, clave="pulsado", nombre=_corto(d.get("nombre"), 40))
    if "archivo" in a:
        entrada = a["archivo"]
        if entrada.startswith("file:"):
            try:
                entrada = urllib.parse.unquote(urllib.parse.urlsplit(entrada).path)
            except ValueError:
                raise _no("url_mala") from None
        ruta, fallo = B.resolver(entrada, "leer", ctx)
        if fallo:
            return fallo
        if ruta.tipo != "archivo" or not ruta.nombre.lower().endswith(EXT_LOCALES):
            raise _no("local_mala")
        return _abrir_url(m, ctx, "file://" + urllib.parse.quote(ruta.real))
    return _abrir_url(m, ctx, a["url"])


def _pagina_ok(m, ctx):
    """La página abierta, ¿la puede ver ESTA tarea? (una local, con permiso de su carpeta; una de la red del alumno,
    con su sí). None si sí; si no, el resultado."""
    if m.vista is None and m.estatico:
        return B.resultado("no_puedo", _t("nada_abierto", B.idioma_de(ctx)), "no_puedo: no hay ninguna página abierta.")
    url = m.vista.url if m.vista is not None else m.estado_pagina(ctx).get("url", "")
    if not url or url.startswith("about:"):
        return B.resultado("no_puedo", _t("nada_abierto", B.idioma_de(ctx)), "no_puedo: no hay ninguna página abierta.")
    fallo, ruta = _comprobar_url(m, ctx, url, por_enlace=True)
    if fallo:
        return fallo
    if ruta is not None and not m.estatico:
        m.carpeta_local = ruta.padre
    return None


def _h_leer(m, a, ctx):
    fallo = _pagina_ok(m, ctx)
    if fallo:
        return fallo
    if not m.estatico:
        reusar = a["pagina"] > 1 and m.vista is not None and m.estado_pagina(ctx).get("url") == m.vista.url
        if not reusar:
            m.foto(ctx)
        fallo = _pagina_ok(m, ctx)
        if fallo:
            return fallo
    return _resultado_vista(m, ctx, "leido", que=a["que"], pagina=a["pagina"], buscar=a["buscar"])


def _elemento(m, ctx, ref):
    e = _ref_elemento(ref, ctx)
    if e is None:
        raise _no("ref_mala", ref=ref)
    if m.vista is None or e.get("token") != m.vista.token or not 0 <= e.get("n", -1) < len(m.vista.els):
        raise _VistaVieja()
    return e, m.vista.els[e["n"]]


def _sin_navegador(m, ctx):
    return B.resultado("no_puedo", _t("estatico_no", B.idioma_de(ctx)),
                       f"no_puedo: sin navegador de trabajo ({m.motivo}) solo se lee y se siguen enlaces.")


def _secreto(m, ctx, d):
    clave = "secreto" if m.visible else "secreto_sin_ventana"
    return B.resultado("necesita_alumno", _t(clave, B.idioma_de(ctx), nombre=_corto(d.get("nombre"), 40)),
                       f"necesita_alumno: «{_corto(d.get('nombre'), 40)}» es un campo secreto; lo escribe la persona, "
                       f"no el Asistente. No se ha escrito nada.")


def _campos_tarjeta(m, ctx, n, idioma):
    """Lo que enviaría el formulario, para la tarjeta: «Nombre = Ana», con los secretos tapados."""
    r = m.accion(ctx, n, "formulario")
    if not r.get("ok"):
        raise _no("sin_form", nombre=_corto(m.vista.els[n].get("nombre"), 40))
    lineas, nombres = [], []
    for c in (r.get("campos") or [])[:20]:
        if not isinstance(c, dict):
            continue
        nombre = _corto(c.get("nombre") or c.get("name"), 40) or "?"
        secreto = c.get("tipo") == "password" or _es_secreto({"clase": "campo", "nombre": c.get("nombre"),
                                                              "name": c.get("name"), "ac": c.get("ac"), "tipo": c.get("tipo")})
        valor = "••••" if secreto else _corto(B.tapar(c.get("valor") or ""), 50)
        if c.get("oculto"):
            nombre += " (oculto)"
        lineas.append(f"{nombre} = «{valor}»")
        nombres.append(nombre)
    sitio = _sitio(r.get("accion") or m.vista.url)
    efecto = _t("efecto_form", idioma, campos=", ".join(nombres[:8]) + ("…" if len(nombres) > 8 else "")) if nombres \
        else _t("efecto_vacio", idioma)
    return efecto, lineas, sitio


def _despues(m, ctx, clave, nombre, comprobado=True):
    """Tras pulsar o enviar: espera a que la página se asiente, la vuelve a leer y lo cuenta (con referencias nuevas)."""
    antes = m.vista.url if m.vista is not None else ""
    st = m.asentar(ctx, 15.0, pausa=0.4)
    m.foto(ctx)
    fallo = _pagina_ok(m, ctx)
    if fallo:
        return fallo
    cambio = " · ha cambiado de página" if st.get("url") and st.get("url") != antes else ""
    return _resultado_vista(m, ctx, clave, {"nombre": nombre}, comprobado=comprobado,
                            extra=f" · tras pulsar «{_corto(nombre, 30)}»{cambio}")


def _h_pulsar(m, a, ctx):
    e, d = _elemento(m, ctx, a["ref"])
    idioma = B.idioma_de(ctx)
    nombre = _corto(d.get("nombre"), 40) or a["ref"]
    if d["clase"] == "enlace" and _href_navegable(d.get("href", "")):
        return _abrir_url(m, ctx, d["href"], por_enlace=True, clave="pulsado", nombre=nombre)
    if m.estatico:
        return _sin_navegador(m, ctx)
    if d["clase"] == "archivo":
        raise _no("subir", estado="necesita_alumno")
    if d.get("secreto"):
        return _secreto(m, ctx, d)
    if d.get("dis"):
        raise _no("desactivado", nombre=nombre)
    niv = _nivel_el(d)
    if niv == 2:
        clave = _huella("pulsar", m.vista.token, e["n"], d.get("firma"), m.vista.url)
        if not _gastar_si(ctx, clave):
            if d.get("form", -1) >= 0:
                efecto, lineas, sitio = _campos_tarjeta(m, ctx, e["n"], idioma)
            else:
                efecto, lineas, sitio = _t("efecto_boton", idioma), [], _sitio(m.vista.url)
            texto = _t("confirmar_pulsar", idioma, nombre=nombre, sitio=sitio, efecto=efecto)
            return _pide_si(ctx, clave, texto, lineas, 2, f"pulsar «{nombre}»")
    if d["clase"] in ("casilla", "opcion"):
        m.accion(ctx, e["n"], "pulsar")
        time.sleep(0.1)
        r = m.accion(ctx, e["n"], "marcada")
        d["marcada"] = bool(r.get("marcada"))
        estado_ = "marcada" if d["marcada"] else "sin marcar"
        return B.resultado("hecho", _t("pulsado", idioma, nombre=nombre),
                           f"navegador pulsar {a['ref']} (ok) · «{nombre}» ahora {estado_}; la lectura sigue valiendo.",
                           comprobado=True)
    m.accion(ctx, e["n"], "pulsar")
    return _despues(m, ctx, "pulsado", nombre, comprobado=True)


def _h_enviar(m, a, ctx):
    if m.estatico:
        return _sin_navegador(m, ctx)
    e, d = _elemento(m, ctx, a["ref"])
    idioma = B.idioma_de(ctx)
    nombre = _corto(d.get("nombre"), 40) or a["ref"]
    if d.get("form", -1) < 0:
        raise _no("sin_form", nombre=nombre)
    clave = _huella("enviar", m.vista.token, e["n"], d.get("firma"), m.vista.url)
    if not _gastar_si(ctx, clave):
        efecto, lineas, sitio = _campos_tarjeta(m, ctx, e["n"], idioma)
        return _pide_si(ctx, clave, _t("confirmar_enviar", idioma, sitio=sitio, efecto=efecto), lineas, 2,
                        f"enviar el formulario de {sitio}")
    r = m.accion(ctx, e["n"], "enviar")
    if not r.get("ok"):
        raise _no("sin_form", nombre=nombre)
    return _despues(m, ctx, "enviado", nombre)


def _h_escribir(m, a, ctx):
    if m.estatico:
        return _sin_navegador(m, ctx)
    e, d = _elemento(m, ctx, a["ref"])
    idioma = B.idioma_de(ctx)
    nombre = _corto(d.get("nombre"), 40) or a["ref"]
    if d.get("secreto"):
        return _secreto(m, ctx, d)
    if d["clase"] != "campo" or (d.get("tipo") not in CAMPOS_TEXTO and not d.get("editable")):
        raise _no("no_campo", nombre=nombre)
    if d.get("dis"):
        raise _no("desactivado", nombre=nombre)
    texto = a["texto"]
    if d.get("max") and len(texto) > d["max"]:
        raise _no("largo", nombre=nombre, n=d["max"])
    r = m.accion(ctx, e["n"], "foco", vaciar=True)
    if not r.get("ok"):
        raise _VistaVieja()
    m.llamar("Input.insertText", {"text": texto}, ctx)
    time.sleep(0.05)
    r = m.accion(ctx, e["n"], "valor")
    leido = str(r.get("valor") or "")
    ok = re.sub(r"\s+", " ", leido).strip() == re.sub(r"\s+", " ", texto).strip()
    d["valor"] = _corto(leido, 120)
    return B.resultado("hecho" if ok else "fallo", _t("escrito" if ok else "escrito_no", idioma, nombre=nombre),
                       f"navegador escribir {a['ref']} ({'ok' if ok else 'NO coincide'}) · «{nombre}» = "
                       f"«{_corto(B.tapar(leido), 60)}»; la lectura sigue valiendo.", comprobado=ok)


def _h_elegir(m, a, ctx):
    if m.estatico:
        return _sin_navegador(m, ctx)
    e, d = _elemento(m, ctx, a["ref"])
    idioma = B.idioma_de(ctx)
    nombre = _corto(d.get("nombre"), 40) or a["ref"]
    if d["clase"] != "lista":
        raise _no("no_lista", nombre=nombre)
    if d.get("dis"):
        raise _no("desactivado", nombre=nombre)
    r = m.accion(ctx, e["n"], "elegir", opcion=a["opcion"])
    if not r.get("ok"):
        if r.get("motivo") == "opcion":
            ops = ", ".join(_corto(x, 30) for x in (r.get("opciones") or [])[:10])
            return B.resultado("no_puedo", _t("opcion_no", idioma, nombre=nombre, opcion=_corto(a["opcion"], 40)),
                               B.obs(f"rechazado: en {a['ref']} no hay «{_corto(a['opcion'], 40)}»", ops,
                                     origen=f"opciones de «{nombre}»", ctx=ctx))
        raise _no("no_lista", nombre=nombre)
    elegida = _corto(r.get("elegida"), 60)
    d["elegida"] = elegida
    return B.resultado("hecho", _t("elegido", idioma, opcion=elegida, nombre=nombre),
                       f"navegador elegir {a['ref']} (ok) · «{nombre}» = «{elegida}»; la lectura sigue valiendo.",
                       comprobado=True)


def _h_esperar(m, a, ctx):
    idioma = B.idioma_de(ctx)
    if m.estatico:
        return _sin_navegador(m, ctx)
    fallo = _pagina_ok(m, ctx)
    if fallo:
        return fallo
    fin = time.monotonic() + a["segundos"]
    texto = a["texto"]
    inicio = time.monotonic()
    while True:
        if ctx.parar():
            raise _Parado()
        try:
            r = m.hay(ctx, texto) if texto else {"hay": False, "listo": m.estado_pagina(ctx).get("listo")}
        except (_VistaVieja, _ErrorCdp):
            r = {}
        listo = r.get("listo") == "complete"
        if (texto and r.get("hay")) or (not texto and listo):
            s = round(time.monotonic() - inicio, 1)
            if texto:
                return B.resultado("hecho", _t("esperado", idioma, texto=_corto(texto, 60)),
                                   f"navegador esperar (ok) · sale «{_corto(texto, 60)}» tras {s} s. SIGUE: navegador leer",
                                   comprobado=True)
            return B.resultado("hecho", _t("cargado", idioma), f"navegador esperar (ok) · cargada tras {s} s.",
                               comprobado=True)
        if time.monotonic() > fin:
            if texto:
                return B.resultado("fallo", _t("esperado_no", idioma, s=a["segundos"], texto=_corto(texto, 60)),
                                   f"navegador esperar: tras {a['segundos']} s no sale «{_corto(texto, 60)}».")
            return B.resultado("fallo", _t("cargando", idioma, s=a["segundos"]),
                               f"navegador esperar: sigue cargando tras {a['segundos']} s.")
        time.sleep(0.4)


def _h_volver(m, a, ctx):
    idioma = B.idioma_de(ctx)
    if m.estatico:
        if not m.historial:
            return B.resultado("no_puedo", _t("sin_atras", idioma), "no_puedo: no hay página anterior.")
        m.vista = m.historial.pop()
        fallo = _pagina_ok(m, ctx)
        if fallo:
            return fallo
        return _resultado_vista(m, ctx, "atras")
    anterior = m.atras(ctx)
    if anterior is None:
        return B.resultado("no_puedo", _t("sin_atras", idioma), "no_puedo: no hay página anterior.")
    fallo, ruta = _comprobar_url(m, ctx, str(anterior.get("url") or ""), por_enlace=True)
    if fallo:
        return fallo
    if ruta is not None:
        m.carpeta_local = ruta.padre
    m.llamar("Page.navigateToHistoryEntry", {"entryId": anterior.get("id")}, ctx)
    m.vista = None
    m.asentar(ctx, 15.0)
    m.foto(ctx)
    return _resultado_vista(m, ctx, "atras")


# ---------------------------------------------------------------- descargar

def _limpiar_cuarentena(todo=False):
    ahora = time.time()
    for h, q in list(_CUARENTENA.items()):
        if todo or ahora - q["t"] > 1800 or not os.path.exists(q["ruta"]):
            try:
                os.unlink(q["ruta"])
            except OSError:
                pass
            _CUARENTENA.pop(h, None)
    try:
        base = os.path.join(_carpeta_nav(), "cuarentena")
        if os.path.isdir(base):
            vivas = {q["ruta"] for q in _CUARENTENA.values()}
            for n in os.listdir(base):
                p = os.path.join(base, n)
                if p not in vivas and (todo or ahora - os.path.getmtime(p) > 1800):
                    os.unlink(p)
    except OSError:
        pass


_MAGIA_PROGRAMA = (b"\x7fELF", b"MZ", b"#!")
_EXT_PROGRAMA = (".sh", ".run", ".bin", ".appimage", ".exe", ".msi", ".deb", ".rpm", ".jar", ".py", ".bat", ".cmd",
                 ".ps1", ".desktop", ".snap", ".flatpak", ".flatpakref")


def _nombre_descarga(sugerido, url):
    """Un nombre que vale (sin rutas, sin empezar por «.» o «-», sin pinta de clave)."""
    n = sugerido or urllib.parse.unquote(os.path.basename(urllib.parse.urlsplit(url).path))
    n = unicodedata.normalize("NFC", n).replace("/", "_").replace("\\", "_")
    n = re.sub(r"[\x00-\x1f\x7f]", "", n).strip().lstrip(".-").strip()[:150]
    if B.nombre_valido(n) is None:
        return n
    ext = os.path.splitext(n)[1].lower()
    nuevo = "descarga" + (ext if re.fullmatch(r"\.[a-z0-9]{1,8}", ext) else "")
    return nuevo if B.nombre_valido(nuevo) is None else "descarga"


def _h_descargar(m, a, ctx):
    e, d = _elemento(m, ctx, a["ref"])
    idioma = B.idioma_de(ctx)
    nombre_el = _corto(d.get("nombre"), 40) or a["ref"]
    url = d.get("href", "") if d["clase"] == "enlace" else ""
    if not url.startswith(("http:", "https:")):
        raise _no("no_enlace", nombre=nombre_el)
    if _url_prohibida(url, solo_https=True) or _dato_sensible(url):
        raise _no("solo_https")
    destino, fallo = B.resolver(a["destino"], "escribir", ctx)
    if fallo:
        return fallo
    if destino.tipo != "carpeta":
        raise _no("no_destino", vista=destino.vista)
    clave = _huella("descargar", url, destino.real)
    _limpiar_cuarentena()
    q = _CUARENTENA.get(clave)
    if not _gastar_si(ctx, clave):
        if q is None:
            base = os.path.join(_carpeta_nav(), "cuarentena")
            os.makedirs(base, mode=0o700, exist_ok=True)
            ruta_q = os.path.join(base, clave)
            fd = os.open(ruta_q, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
            try:
                r = RED.pedir(url, tope=TOPE_DESCARGA, segundos=120, parar=ctx.parar, solo_https=True, archivo=fd)
            finally:
                os.close(fd)
            if not r.get("ok"):
                os.unlink(ruta_q)
                if r.get("motivo") == "grande":
                    raise _no("grande", mb=TOPE_DESCARGA // (1024 * 1024))
                if r.get("motivo") == "parado":
                    raise _Parado()
                raise _no("descarga_mal", estado="fallo", motivo=_corto(r.get("motivo"), 60))
            with open(ruta_q, "rb") as f:
                cabeza = f.read(4)
            nombre = _nombre_descarga(r.get("nombre"), r.get("url") or url)
            q = {"ruta": ruta_q, "nombre": nombre, "bytes": r.get("bytes", 0), "sitio": _sitio(r.get("url") or url),
                 "t": time.time(), "programa": cabeza.startswith(_MAGIA_PROGRAMA) or nombre.lower().endswith(_EXT_PROGRAMA)}
            _CUARENTENA[clave] = q
        texto = _t("confirmar_descarga", idioma, nombre=q["nombre"], tam=_tam(q["bytes"]), sitio=q["sitio"],
                   destino=destino.vista)
        if q["programa"]:
            texto += " " + _t("aviso_programa", idioma)
        return _pide_si(ctx, clave, texto, [f"{q['nombre']} · {_tam(q['bytes'])} · {q['sitio']}"], 1,
                        f"descargar «{q['nombre']}»")
    if q is None or not os.path.isfile(q["ruta"]):
        raise _no("descarga_perdida")
    base, ext = os.path.splitext(q["nombre"])
    ruta = None
    for i in range(1, 21):
        nombre = q["nombre"] if i == 1 else f"{base} ({i}){ext}"
        ruta, fallo = B.hijo(destino, nombre, "escribir", ctx)
        if fallo:
            return fallo
        if not ruta.existe:
            break
    else:
        raise B.NoSePuede("ya_existe", vista=ruta.vista)
    with open(q["ruta"], "rb") as f:
        contenido = f.read(TOPE_DESCARGA + 1)
    pasos = B.escribir_archivo(ruta, contenido, ctx)
    id_diario = B.apuntar(ctx, "descargar", f"Bajar {ruta.vista} de {q['sitio']}", pasos)
    try:
        os.unlink(q["ruta"])
    except OSError:
        pass
    _CUARENTENA.pop(clave, None)
    hecho, _ = B.resolver(ruta.real, "leer", ctx)
    ok = hecho is not None and hecho.bytes == len(contenido)
    return B.resultado("hecho" if ok else "fallo",
                       _t("descargado", idioma, nombre=ruta.nombre, tam=_tam(len(contenido)), destino=destino.vista),
                       f"navegador descargar {a['ref']} ({'ok' if ok else 'sin comprobar'}) · {ruta.vista}, "
                       f"{_tam(len(contenido))}, de {q['sitio']}. No se ha abierto ni ejecutado.",
                       comprobado=ok, deshacer=id_diario)


_OPS_HACER = {"abrir": _h_abrir, "leer": _h_leer, "pulsar": _h_pulsar, "escribir": _h_escribir, "elegir": _h_elegir,
              "enviar": _h_enviar, "esperar": _h_esperar, "descargar": _h_descargar, "volver": _h_volver}


import atexit  # noqa: E402

atexit.register(cerrar_todo)
