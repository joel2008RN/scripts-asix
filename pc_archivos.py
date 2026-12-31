"""pc_archivos: archivos y carpetas en EL ORDENADOR del alumno (capacidad A del encargo PC-TODO).

Catálogo CERRADO (OPS): mirar (listar, buscar, info, leer), cambiar lo que se puede deshacer (crear_carpeta, escribir,
añadir, cambiar_texto, renombrar, mover, copiar, ordenar, comprimir, descomprimir, papelera) y deshacer. Todo se apoya
en pc_base: las rutas salen SIEMPRE de `pc_base.resolver` (zonas vedadas, permisos del alumno, ruta real), y escribir,
copiar, mover, la papelera y el diario son los de la base.

Reglas que se cumplen aquí, además de las de pc_base:
  - El modelo nunca escribe una ruta: los sitios llegan como referencia («c1» carpeta, «a3» archivo) o como carpeta de
    siempre («descargas», «documentos», «escritorio», «practicas», «personal»…). Los nombres nuevos, sueltos (sin «/»).
    Para la ruta que escribe EL ALUMNO, quien llama usa `ref_para(texto, ctx)` y le pasa al modelo la referencia.
  - Nunca se pisa nada: si ya hay algo con ese nombre, lo nuevo se llama «x (2).pdf». Cambiar un archivo que existe
    (escribir con `pisar`, añadir, cambiar_texto) guarda antes una copia para deshacer; si no cabe la copia, no se hace.
  - Borrar es mandar a la papelera. En una unidad SIN papelera (un USB, por ejemplo) se perdería: eso es nivel 2 y solo
    se hace con el sí del alumno a una tarjeta roja (estado «necesita_permiso» + `confirmar`).
  - Las carpetas de siempre (la personal, Descargas, Documentos, Escritorio, prácticas…) no se mueven, ni se renombran,
    ni van a la papelera. Mover, renombrar o tirar algo pide permiso para cambiar la carpeta donde está.
  - «ordenar» devuelve primero el plan ENTERO para la tarjeta (necesita_permiso, sin tocar nada) y solo lo hace cuando
    quien llama lo confirma; si la carpeta ha cambiado desde entonces, enseña el plan nuevo en vez de hacerlo.
  - Descomprimir: siempre a una carpeta NUEVA; fuera «..», rutas absolutas, enlaces, ocultos, nombres de claves y
    permisos de ejecución; topes contra bombas (tamaño, número de archivos y relación de compresión), contados también
    mientras se escribe.
  - Lo leído va al modelo como DATO (`pc_base.obs`), con 1.200 letras como mucho (700 con la IA integrada) y por trozos
    («desde»). Un archivo que lleva dentro una clave privada no se lee.
  - Todo lo que cambia algo queda en el diario de pc_base con su «Deshacer», también si se para a medias.
  - Parar y el tope de tiempo de cada operación se miran entre archivo y archivo y entre trozos de 64 KB.

Cómo lo usa quien llama (oleada 2):

    import pc_archivos as A
    args, motivo = A.validar(op, args_del_modelo, ctx)          # motivo -> al modelo; no se ha hecho nada
    frase = A.describir(op, args, ctx.idioma)                    # la tarjeta de nivel 1 (la escribe el programa)
    r = A.hacer(op, args, ctx)                                   # el dict de siempre (pc_base.resultado)
    #  r["estado"] == "necesita_permiso": tarjeta de carpeta -> pc_base.dar_carpeta(r["permiso"]["clave"], …) y otra vez
    #  r["estado"] == "necesita_permiso" con r["permiso"] (un plan o una tarjeta roja): si el alumno dice que sí,
    #      A.confirmar(r["permiso"], ctx) y otra vez A.hacer(op, args, ctx). Si dice que no, no se hace nada más.

Lo que NO hace (dicho en llano cuando se pide): leer por dentro documentos (docx, pdf, xlsx…: eso es de pc_docs),
buscar texto dentro de documentos, abrir .7z o .rar, ordenar lo que hay dentro de las subcarpetas.
"""
import errno
import fnmatch
import gzip
import hashlib
import json
import lzma
import os
import re
import secrets
import stat
import tarfile
import time
import unicodedata
import zipfile
import zlib
from datetime import datetime

import pc_base as B

_m = B.marcado          # (los nombres de archivo y carpeta van entre marcas de dato también en la primera línea)

# ================================================================ 1. TOPES

TOPE_REFS = 50                    # elementos que el modelo puede nombrar en una operación
TOPE_TANDA = 500                  # elementos que cambia una operación (ordenar: el resto, en otra tanda)
TOPE_ARBOL = 5000                 # archivos y carpetas dentro de lo que se copia, se mueve a otro disco o se comprime
PROFUNDIDAD = 20
TOPE_BYTES = 2 * 1024 ** 3        # lo que se copia, se comprime o se saca de una vez
MARGEN_LIBRE = 1024 ** 3          # siempre queda 1 GB libre en el disco
TOPE_LEER = 5 * 1024 ** 2         # lo que se mira de un archivo de texto para leerlo
TOPE_EDITAR = 5 * 1024 ** 2       # archivos de texto que se cambian (añadir, cambiar_texto)
TOPE_ESCRIBIR = 1024 ** 2         # texto nuevo que llega del modelo
BUSCAR_ARCHIVOS = 2000            # elementos mirados en una búsqueda
BUSCAR_SEGUNDOS = 10.0
BUSCAR_TEXTO = 2 * 1024 ** 2      # cada archivo en que se busca texto
BUSCAR_LEIDO = 50 * 1024 ** 2     # todo lo leído en una búsqueda
BUSCAR_RESULTADOS = 100
BUSCAR_PROFUNDIDAD = 12
SACAR_ENTRADAS = 10000            # archivos dentro de un comprimido
SACAR_RELACION = 100              # un archivo que se infla más de 100 veces…
SACAR_RELACION_DESDE = 1024 ** 2  # …y pasa de 1 MB, es una bomba
TOPE_REGLAS = 20
FILAS = 25                        # filas de un listado (12 con la IA integrada)
FILAS_LOCAL = 12
_TROZO = 64 * 1024

# ================================================================ 2. EL CATÁLOGO

OPS = {
    "listar": {"nivel": 0, "args": ("ref", "desde", "orden", "tipo"), "pide": ("ref",), "segundos": 5},
    "buscar": {"nivel": 0, "args": ("en", "nombre", "contiene", "tipo", "dias", "mayor_mb", "menor_mb"), "pide": (),
               "segundos": 15},
    "info": {"nivel": 0, "args": ("ref",), "pide": ("ref",), "segundos": 5},
    "leer": {"nivel": 0, "args": ("ref", "desde"), "pide": ("ref",), "segundos": 5},
    "crear_carpeta": {"nivel": 1, "args": ("nombre", "en"), "pide": ("nombre",), "segundos": 5},
    "escribir": {"nivel": 1, "args": ("nombre", "en", "texto", "pisar"), "pide": ("nombre", "texto"), "segundos": 10},
    "añadir": {"nivel": 1, "args": ("ref", "texto"), "pide": ("ref", "texto"), "segundos": 10},
    "cambiar_texto": {"nivel": 1, "args": ("ref", "buscar", "poner", "todas"), "pide": ("ref", "buscar", "poner"),
                      "segundos": 10},
    "renombrar": {"nivel": 1, "args": ("ref", "nombre"), "pide": ("ref", "nombre"), "segundos": 5},
    # (I.3, H25) «nombre»: con una sola cosa, el nombre que tendrá en «a» (copiar con otro nombre es UNA operación)
    "mover": {"nivel": 1, "nivel_max": 2, "args": ("refs", "a", "nombre"), "pide": ("refs", "a"), "segundos": 120},
    "copiar": {"nivel": 1, "args": ("refs", "a", "nombre"), "pide": ("refs", "a"), "segundos": 180},
    "ordenar": {"nivel": 1, "args": ("ref", "por", "reglas"), "pide": ("ref",), "segundos": 120},
    "comprimir": {"nivel": 1, "args": ("refs", "nombre", "en", "formato"), "pide": ("refs",), "segundos": 180},
    "descomprimir": {"nivel": 1, "args": ("ref", "en"), "pide": ("ref",), "segundos": 180},
    "papelera": {"nivel": 1, "nivel_max": 2, "args": ("refs",), "pide": ("refs",), "segundos": 60},
    "deshacer": {"nivel": 1, "args": ("id",), "pide": ("id",), "segundos": 30},
}

ALIAS_OPS = {"anadir": "añadir", "agregar": "añadir", "anyadir": "añadir", "borrar": "papelera", "eliminar": "papelera",
             "quitar": "papelera", "tirar": "papelera", "a_papelera": "papelera", "editar": "cambiar_texto",
             "reemplazar": "cambiar_texto", "sustituir": "cambiar_texto", "crear": "escribir", "crear_archivo": "escribir",
             "nueva_carpeta": "crear_carpeta", "mkdir": "crear_carpeta", "ver": "listar", "ls": "listar",
             "mirar": "listar", "zip": "comprimir", "unzip": "descomprimir", "extraer": "descomprimir",
             "cambiar_nombre": "renombrar", "leer_archivo": "leer", "deshaz": "deshacer", "rm": "papelera"}

# argumentos con otro nombre (los modelos pequeños los cambian): comunes y, para «carpeta», según la operación
_ALIAS_ARGS = {"ruta": "ref", "archivo": "ref", "fichero": "ref", "de": "refs", "origen": "refs", "origenes": "refs",
               "archivos": "refs", "elementos": "refs", "destino": "a", "hacia": "a", "contenido": "texto",
               "donde": "en", "dentro": "en", "patron": "nombre", "nuevo_nombre": "nombre", "nuevo": "poner",
               "viejo": "buscar", "criterio": "por", "tamano_mayor": "mayor_mb", "tamano_menor": "menor_mb",
               "sobrescribir": "pisar", "reemplazar_todas": "todas"}
_CARPETA_ES = {"listar": "ref", "info": "ref", "ordenar": "ref", "buscar": "en", "crear_carpeta": "en", "escribir": "en",
               "comprimir": "en", "descomprimir": "en", "mover": "a", "copiar": "a"}

# las carpetas de siempre que el modelo puede nombrar con una palabra (lo que pasa a pc_base.resolver)
_CARPETAS = {"personal": "~", "casa": "~", "home": "~", "carpeta personal": "~", "~": "~",
             "practicas": "practicas", "practiques": "practicas", "practices": "practicas", "practicals": "practicas",
             "descargas": "descargas", "baixades": "descargas", "downloads": "descargas", "descarregues": "descargas",
             "documentos": "documentos", "documents": "documentos", "escritorio": "escritorio",
             "escriptori": "escritorio", "desktop": "escritorio", "imagenes": "imagenes", "imatges": "imagenes",
             "pictures": "imagenes", "fotos": "imagenes", "musica": "musica", "music": "musica", "videos": "videos",
             "plantillas": "plantillas", "plantilles": "plantillas", "templates": "plantillas",
             "publico": "publico", "public": "publico"}
_CLAVES_SIEMPRE = ("personal", "practicas", "descargas", "documentos", "escritorio", "imagenes", "musica", "videos",
                   "plantillas", "publico")

# ================================================================ 3. TIPOS DE ARCHIVO

CATEGORIAS = (
    ("imagenes", ("Imágenes", "Imatges", "Images"), "jpg jpeg png gif webp bmp svg heic heif tif tiff ico"),
    ("pdf", ("PDF", "PDF", "PDF"), "pdf"),
    ("documentos", ("Documentos", "Documents", "Documents"), "doc docx odt rtf txt md tex epub"),
    ("hojas", ("Hojas de cálculo", "Fulls de càlcul", "Spreadsheets"), "xls xlsx ods csv tsv"),
    ("presentaciones", ("Presentaciones", "Presentacions", "Presentations"), "ppt pptx odp"),
    ("comprimidos", ("Comprimidos", "Comprimits", "Archives"), "zip rar 7z tar gz tgz xz txz bz2 tbz2 zst"),
    ("musica", ("Música", "Música", "Music"), "mp3 ogg oga flac wav m4a opus aac wma"),
    ("videos", ("Vídeos", "Vídeos", "Videos"), "mp4 mkv avi mov webm wmv flv m4v mpg mpeg"),
    ("discos", ("Discos y máquinas", "Discs i màquines", "Disks and machines"), "iso img ova ovf vdi vmdk qcow2 vhd vhdx"),
    ("instaladores", ("Instaladores", "Instal·ladors", "Installers"), "deb rpm appimage flatpakref exe msi run"),
    ("codigo", ("Código", "Codi", "Code"),
     "py sh bash c h cpp hpp java js ts html htm css php sql json xml yml yaml ini conf cfg toml ps1 bat rb go rs"),
)
OTROS = ("Otros", "Altres", "Other")
_EXT_CAT = {ext: clave for clave, _, exts in CATEGORIAS for ext in exts.split()}
_ALIAS_CAT = {"imagen": "imagenes", "fotos": "imagenes", "documento": "documentos", "docs": "documentos",
              "hoja": "hojas", "hojas_de_calculo": "hojas", "presentacion": "presentaciones", "comprimido": "comprimidos",
              "audio": "musica", "video": "videos", "disco": "discos", "maquinas": "discos", "instalador": "instaladores",
              "code": "codigo"}

# lo que se lee, se escribe y en lo que se busca texto (y sin extensión: Makefile, LEEME…)
TEXTO_EXT = set(("txt md markdown csv tsv json xml html htm css js mjs ts py sh bash zsh c h cpp hpp java kt go rs rb "
                 "php sql yml yaml ini conf cfg toml log ps1 bat cmd tex rst srt vtt properties service").split())
DOC_EXT = set("pdf docx doc odt rtf xlsx xls ods pptx ppt odp epub".split())
_COMPRIMIDOS = ((".tar.gz", "tar"), (".tgz", "tar"), (".tar.xz", "tar"), (".txz", "tar"), (".tar.bz2", "tar"),
                (".tbz2", "tar"), (".tbz", "tar"), (".tar", "tar"), (".zip", "zip"))
FORMATOS = {"zip": ".zip", "tar.gz": ".tar.gz", "tar.xz": ".tar.xz"}
_ALIAS_FORMATO = {"tgz": "tar.gz", "targz": "tar.gz", "gz": "tar.gz", "tar": "tar.gz", "txz": "tar.xz", "xz": "tar.xz"}

# ================================================================ 4. TEXTOS (castellano, catalán, inglés)

PROPIOS = {
    # describir (la tarjeta: la escribe el programa)
    "d_listar": ("Mirar qué hay en {vista}.", "Mirar què hi ha a {vista}.", "Look at what is in {vista}."),
    "d_buscar": ("Buscar {que} en {vista}.", "Cercar {que} a {vista}.", "Search for {que} in {vista}."),
    "d_info": ("Mirar los datos de {vista}.", "Mirar les dades de {vista}.", "Look at the details of {vista}."),
    "d_leer": ("Leer {vista}.", "Llegir {vista}.", "Read {vista}."),
    "d_crear_carpeta": ("Crear la carpeta «{nombre}» en {vista}. Se puede deshacer.",
                        "Crear la carpeta «{nombre}» a {vista}. Es pot desfer.",
                        "Create the folder «{nombre}» in {vista}. It can be undone."),
    "d_escribir": ("Crear el archivo «{nombre}» en {vista}. Se puede deshacer.",
                   "Crear el fitxer «{nombre}» a {vista}. Es pot desfer.",
                   "Create the file «{nombre}» in {vista}. It can be undone."),
    "d_escribir_pisar": ("Escribir el archivo «{nombre}» en {vista}; si ya existe, se cambia entero y antes se guarda "
                         "una copia. Se puede deshacer.",
                         "Escriure el fitxer «{nombre}» a {vista}; si ja existeix, es canvia sencer i abans se'n desa "
                         "una còpia. Es pot desfer.",
                         "Write the file «{nombre}» in {vista}; if it exists, it is replaced and a copy is kept first. "
                         "It can be undone."),
    "d_anadir": ("Añadir texto al final de {vista} (antes se guarda una copia). Se puede deshacer.",
                 "Afegir text al final de {vista} (abans se'n desa una còpia). Es pot desfer.",
                 "Add text at the end of {vista} (a copy is kept first). It can be undone."),
    "d_cambiar": ("Cambiar en {vista} un trozo de texto por otro (antes se guarda una copia). Se puede deshacer.",
                  "Canviar a {vista} un tros de text per un altre (abans se'n desa una còpia). Es pot desfer.",
                  "Replace a piece of text in {vista} (a copy is kept first). It can be undone."),
    "d_renombrar": ("Cambiar el nombre de {vista} a «{nombre}». Se puede deshacer.",
                    "Canviar el nom de {vista} a «{nombre}». Es pot desfer.",
                    "Rename {vista} to «{nombre}». It can be undone."),
    "d_mover": ("Mover {lista} a {destino}. No se pisa nada; se puede deshacer.",
                "Moure {lista} a {destino}. No es trepitja res; es pot desfer.",
                "Move {lista} to {destino}. Nothing is overwritten; it can be undone."),
    "d_copiar": ("Copiar {lista} a {destino}. No se pisa nada; se puede deshacer.",
                 "Copiar {lista} a {destino}. No es trepitja res; es pot desfer.",
                 "Copy {lista} to {destino}. Nothing is overwritten; it can be undone."),
    # (I.3) con otro nombre
    "d_mover_nombre": ("Mover {lista} a {destino} con el nombre «{nombre}». No se pisa nada; se puede deshacer.",
                       "Moure {lista} a {destino} amb el nom «{nombre}». No es trepitja res; es pot desfer.",
                       "Move {lista} to {destino} with the name «{nombre}». Nothing is overwritten; it can be undone."),
    "d_copiar_nombre": ("Copiar {lista} a {destino} con el nombre «{nombre}». No se pisa nada; se puede deshacer.",
                        "Copiar {lista} a {destino} amb el nom «{nombre}». No es trepitja res; es pot desfer.",
                        "Copy {lista} to {destino} with the name «{nombre}». Nothing is overwritten; it can be undone."),
    "d_ordenar": ("Ordenar {vista} {como}. Antes te enseño la lista de lo que se moverá.",
                  "Ordenar {vista} {como}. Abans t'ensenyo la llista del que es mourà.",
                  "Tidy up {vista} {como}. First I show you the list of what will move."),
    "por_tipo": ("por tipo de archivo", "per tipus de fitxer", "by file type"),
    "por_fecha": ("por mes", "per mes", "by month"),
    "por_reglas": ("con tus reglas", "amb les teves regles", "with your rules"),
    "d_comprimir": ("Comprimir {lista} en «{nombre}», en {destino}. Se puede deshacer.",
                    "Comprimir {lista} a «{nombre}», a {destino}. Es pot desfer.",
                    "Compress {lista} into «{nombre}», in {destino}. It can be undone."),
    "d_descomprimir": ("Sacar lo que hay en {vista} a una carpeta nueva en {destino}. Se puede deshacer.",
                       "Treure el que hi ha a {vista} a una carpeta nova a {destino}. Es pot desfer.",
                       "Extract {vista} into a new folder in {destino}. It can be undone."),
    "d_papelera": ("Mandar a la papelera: {lista}. Se puede sacar de ahí.",
                   "Enviar a la paperera: {lista}. Es pot treure d'allà.",
                   "Send to the bin: {lista}. It can be taken back out."),
    "d_otra": ("Hacer «{op}» en tu ordenador.", "Fer «{op}» al teu ordinador.", "Do «{op}» on your computer."),
    "aviso_lectura": ("Ojo: esto sale de algo que he leído, no de lo que has pedido tú.",
                      "Compte: això surt d'una cosa que he llegit, no del que has demanat tu.",
                      "Careful: this comes from something I read, not from what you asked."),
    "y_mas": ("{lista} y {n} más", "{lista} i {n} més", "{lista} and {n} more"),
    "algo": ("lo que diga el nombre «{nombre}»", "el que digui el nom «{nombre}»", "names like «{nombre}»"),
    "texto_dentro": ("el texto «{texto}»", "el text «{texto}»", "the text «{texto}»"),
    "archivos_n": ("archivos de esas condiciones", "fitxers d'aquestes condicions", "files matching that"),
    # resultados (para el alumno)
    "r_listar": ("En {vista} hay {n} elementos.", "A {vista} hi ha {n} elements.", "{vista} has {n} items."),
    "r_vacia": ("{vista} está vacía.", "{vista} és buida.", "{vista} is empty."),
    "r_no_hay_mas": ("No hay más en {vista}: ya lo has visto todo ({n}).", "No n'hi ha més a {vista}: ja ho has vist tot ({n}).",
                     "There is nothing more in {vista}: you have seen it all ({n})."),
    "r_buscar": ("He encontrado {n} en {vista}.", "He trobat {n} a {vista}.", "I found {n} in {vista}."),
    "r_buscar_nada": ("No he encontrado nada así en {vista}.", "No he trobat res així a {vista}.",
                      "I found nothing like that in {vista}."),
    "r_buscar_corte": ("He parado de buscar antes de acabar ({motivo}).", "He parat de cercar abans d'acabar ({motivo}).",
                       "I stopped searching before the end ({motivo})."),
    "r_info": ("Datos de {vista}.", "Dades de {vista}.", "Details of {vista}."),
    "r_leido": ("He leído {vista} (líneas {desde} a {hasta} de {total}).",
                "He llegit {vista} (línies {desde} a {hasta} de {total}).",
                "I read {vista} (lines {desde} to {hasta} of {total})."),
    "r_leido_vacio": ("{vista} está vacío.", "{vista} és buit.", "{vista} is empty."),
    "r_carpeta": ("He creado la carpeta {vista}.", "He creat la carpeta {vista}.", "I created the folder {vista}."),
    "r_carpeta_ya": ("La carpeta {vista} ya existía.", "La carpeta {vista} ja existia.", "The folder {vista} already existed."),
    "r_escrito": ("He guardado {vista}.", "He desat {vista}.", "I saved {vista}."),
    "r_pisado": ("He cambiado {vista}; la versión de antes está guardada para deshacer.",
                 "He canviat {vista}; la versió d'abans està desada per desfer.",
                 "I changed {vista}; the earlier version is kept for undo."),
    "r_anadido": ("He añadido el texto al final de {vista}.", "He afegit el text al final de {vista}.",
                  "I added the text at the end of {vista}."),
    "r_cambiado": ("He cambiado el texto en {vista} (veces: {n}).", "He canviat el text a {vista} (vegades: {n}).",
                   "I replaced the text in {vista} (times: {n})."),
    "r_renombrado": ("Ahora se llama {vista}.", "Ara es diu {vista}.", "It is now called {vista}."),
    "r_igual": ("Ya estaba así: no he cambiado nada.", "Ja estava així: no he canviat res.",
                "It was already like that: nothing changed."),
    "r_movidos": ("He movido {n} a {destino}.", "He mogut {n} a {destino}.", "I moved {n} to {destino}."),
    "r_copiados": ("He copiado {n} a {destino}.", "He copiat {n} a {destino}.", "I copied {n} to {destino}."),
    # (I.3) con el nombre que se ha pedido
    "r_movido_como": ("He movido {n} a {destino} con el nombre «{nombre}».", "He mogut {n} a {destino} amb el nom «{nombre}».",
                      "I moved {n} to {destino} with the name «{nombre}»."),
    "r_copiado_como": ("He copiado {n} a {destino} con el nombre «{nombre}».",
                       "He copiat {n} a {destino} amb el nom «{nombre}».", "I copied {n} to {destino} with the name «{nombre}»."),
    # (I.4, H26) qué se ha copiado o movido: «1 archivo», «2 archivos y 1 carpeta»
    "n_archivo": ("1 archivo", "1 fitxer", "1 file"),
    "n_archivos": ("{n} archivos", "{n} fitxers", "{n} files"),
    "n_carpeta": ("1 carpeta", "1 carpeta", "1 folder"),
    "n_carpetas": ("{n} carpetas", "{n} carpetes", "{n} folders"),
    "n_y": ("{a} y {b}", "{a} i {b}", "{a} and {b}"),
    "r_otro_nombre": ("{n} de ellos con otro nombre para no pisar nada.", "{n} d'ells amb un altre nom per no trepitjar res.",
                      "{n} of them with another name so nothing is overwritten."),
    "r_otro_nombre_1": ("Con otro nombre, «{nombre}», para no pisar nada.", "Amb un altre nom, «{nombre}», per no trepitjar res.",
                        "With another name, «{nombre}», so nothing is overwritten."),
    "r_saltados": ("No he tocado {n} (ocultos, accesos directos, claves u otro disco).",
                   "No he tocat {n} (amagats, accessos directes, claus o un altre disc).",
                   "I left {n} untouched (hidden, shortcuts, keys or another disk)."),
    "r_plan": ("Para ordenar {vista} moveré {n} archivos a {m} carpetas. No se pisa nada y se puede deshacer. ¿Lo hago?",
               "Per ordenar {vista} mouré {n} fitxers a {m} carpetes. No es trepitja res i es pot desfer. Ho faig?",
               "To tidy up {vista} I will move {n} files into {m} folders. Nothing is overwritten and it can be undone. "
               "Shall I?"),
    "r_plan_mas": ("Quedan {n} para otra vez (como mucho {tope} de una vez).",
                   "En queden {n} per a una altra vegada (com a molt {tope} de cop).",
                   "{n} are left for another time (at most {tope} at once)."),
    "r_plan_nada": ("En {vista} no hay archivos sueltos que ordenar así.", "A {vista} no hi ha fitxers solts per ordenar així.",
                    "There are no loose files to tidy up like that in {vista}."),
    "r_plan_cambiado": ("La carpeta ha cambiado desde que te enseñé la lista: mira la nueva.",
                        "La carpeta ha canviat des que et vaig ensenyar la llista: mira la nova.",
                        "The folder changed since I showed you the list: look at the new one."),
    "r_ordenado": ("He ordenado {vista}: {n} archivos en {m} carpetas.", "He ordenat {vista}: {n} fitxers a {m} carpetes.",
                   "I tidied up {vista}: {n} files into {m} folders."),
    "r_comprimido": ("He creado {vista} con {n} archivos.", "He creat {vista} amb {n} fitxers.",
                     "I created {vista} with {n} files."),
    "r_descomprimido": ("He sacado {n} archivos a {vista}.", "He tret {n} fitxers a {vista}.",
                        "I extracted {n} files to {vista}."),
    "r_no_sacados": ("No he sacado {n}: {que}.", "No n'he tret {n}: {que}.", "I didn't extract {n}: {que}."),
    "r_papelera": ("He mandado a la papelera {n}.", "He enviat a la paperera {n}.", "I sent {n} to the bin."),
    "r_borrados": ("He borrado para siempre {n} (no había papelera).", "He esborrat per sempre {n} (no hi havia paperera).",
                   "I deleted {n} forever (there was no bin)."),
    "r_deshacer": ("Se puede deshacer.", "Es pot desfer.", "It can be undone."),
    "a_medias": ("He hecho {hechos} de {total}; luego no he podido seguir: {motivo}",
                 "N'he fet {hechos} de {total}; després no he pogut continuar: {motivo}",
                 "I did {hechos} of {total}; then I couldn't go on: {motivo}"),
    "nada_hecho_aqui": ("No ha quedado nada cambiado.", "No ha quedat res canviat.", "Nothing was changed."),
    "tiempo": ("Se ha acabado el tiempo de esta operación.", "S'ha acabat el temps d'aquesta operació.",
               "This operation ran out of time."),
    "rojo_papelera": ("{lista}: esa unidad no tiene papelera. Si lo quito, se pierde para siempre. ¿Lo borro de verdad?",
                      "{lista}: aquesta unitat no té paperera. Si ho trec, es perd per sempre. Ho esborro de debò?",
                      "{lista}: that drive has no bin. If I remove it, it is lost forever. Delete it for real?"),
    "rojo_mover": ("{lista}: esa unidad no tiene papelera. Después de copiarlo, el original se borrará para siempre. ¿Sigo?",
                   "{lista}: aquesta unitat no té paperera. Després de copiar-ho, l'original s'esborrarà per sempre. Continuo?",
                   "{lista}: that drive has no bin. After copying, the original will be deleted forever. Go on?"),
    "pierde_siempre": ("Se pierde para siempre: no se puede deshacer.", "Es perd per sempre: no es pot desfer.",
                       "Lost forever: it can't be undone."),
    # motivos (para el alumno; al modelo va lo mismo en castellano)
    "args_malos": ("Así no se podía ({motivo}): no he tocado nada.",
                   "Així no es podia ({motivo}): no he tocat res.",
                   "That couldn't be done that way ({motivo}): nothing was touched."),
    "de_siempre": ("«{vista}» es una carpeta de siempre de tu ordenador: no la muevo, ni la renombro, ni la tiro.",
                   "«{vista}» és una carpeta de sempre del teu ordinador: no la moc, ni la reanomeno, ni la llenço.",
                   "«{vista}» is one of your computer's standard folders: I won't move, rename or bin it."),
    "no_texto": ("«{vista}» no es un archivo de texto: así no lo leo.", "«{vista}» no és un fitxer de text: així no el llegeixo.",
                 "«{vista}» is not a text file: I can't read it this way."),
    "es_documento": ("«{vista}» es un documento ({ext}): se lee con la parte de documentos, no con esta.",
                     "«{vista}» és un document ({ext}): es llegeix amb la part de documents, no amb aquesta.",
                     "«{vista}» is a document ({ext}): it is read with the documents part, not this one."),
    "contenido_clave": ("«{vista}» lleva dentro una clave privada: no lo leo ni lo enseño.",
                        "«{vista}» porta a dins una clau privada: no el llegeixo ni l'ensenyo.",
                        "«{vista}» contains a private key: I won't read or show it."),
    "no_utf8": ("«{vista}» no está guardado como texto normal (UTF-8): no lo cambio para no estropearlo.",
                "«{vista}» no està desat com a text normal (UTF-8): no el canvio per no espatllar-lo.",
                "«{vista}» is not saved as plain text (UTF-8): I won't change it so I don't break it."),
    "muy_grande": ("«{vista}» es demasiado grande para esto ({mb} MB; como mucho {tope} MB).",
                   "«{vista}» és massa gran per a això ({mb} MB; com a molt {tope} MB).",
                   "«{vista}» is too big for this ({mb} MB; at most {tope} MB)."),
    "ext_no": ("No escribo archivos «{ext}» así: solo texto (txt, md, csv, código…). Para documentos está la otra parte.",
               "No escric fitxers «{ext}» així: només text (txt, md, csv, codi…). Per a documents hi ha l'altra part.",
               "I don't write «{ext}» files this way: only text (txt, md, csv, code…). Documents go another way."),
    "texto_largo": ("Ese texto es demasiado largo (como mucho 1 MB).", "Aquest text és massa llarg (com a molt 1 MB).",
                    "That text is too long (at most 1 MB)."),
    "sin_texto": ("No encuentro ese texto en «{vista}».", "No trobo aquest text a «{vista}».",
                  "I can't find that text in «{vista}»."),
    "varias_veces": ("Ese texto sale {n} veces en «{vista}»: hace falta más texto alrededor para saber cuál.",
                     "Aquest text surt {n} vegades a «{vista}»: cal més text al voltant per saber quin.",
                     "That text appears {n} times in «{vista}»: more surrounding text is needed to know which."),
    "dentro_de_si": ("No puedo meter «{vista}» dentro de sí misma.", "No puc posar «{vista}» dins d'ella mateixa.",
                     "I can't put «{vista}» inside itself."),
    "demasiados": ("Son demasiados ({n}; como mucho {tope} de una vez).", "Són massa ({n}; com a molt {tope} de cop).",
                   "Too many ({n}; at most {tope} at once)."),
    "sin_sitio": ("No hay sitio: hacen falta {mb} MB y quedan {libre} MB libres (siempre dejo 1 GB libre).",
                  "No hi ha lloc: calen {mb} MB i en queden {libre} MB lliures (sempre deixo 1 GB lliure).",
                  "Not enough space: {mb} MB are needed and {libre} MB are free (I always leave 1 GB free)."),
    "demasiado_junto": ("Es demasiado de una vez ({mb} MB; como mucho 2 GB).", "És massa de cop ({mb} MB; com a molt 2 GB).",
                        "That is too much at once ({mb} MB; at most 2 GB)."),
    "con_saltados": ("«{vista}» tiene cosas ocultas, accesos directos o claves que no copio: no lo muevo a otro disco. "
                     "Cópialo y decide tú.",
                     "«{vista}» té coses amagades, accessos directes o claus que no copio: no el moc a un altre disc. "
                     "Copia'l i decideix tu.",
                     "«{vista}» has hidden things, shortcuts or keys that I don't copy: I won't move it to another disk. "
                     "Copy it and decide yourself."),
    "formato_no": ("No sé abrir «{vista}»: sirven .zip, .tar, .tar.gz, .tar.xz y .tar.bz2.",
                   "No sé obrir «{vista}»: serveixen .zip, .tar, .tar.gz, .tar.xz i .tar.bz2.",
                   "I can't open «{vista}»: .zip, .tar, .tar.gz, .tar.xz and .tar.bz2 work."),
    "bomba": ("«{vista}» no lo abro: parece una trampa (descomprimido ocuparía muchísimo o lleva demasiados archivos).",
              "«{vista}» no l'obro: sembla una trampa (descomprimit ocuparia moltíssim o porta massa fitxers).",
              "I won't open «{vista}»: it looks like a trap (it would grow huge or has too many files)."),
    "roto": ("«{vista}» está estropeado o no es lo que dice ser.", "«{vista}» està espatllat o no és el que diu ser.",
             "«{vista}» is damaged or is not what it claims to be."),
    "nada_que_comprimir": ("No queda nada que comprimir (lo oculto, los accesos directos y las claves no van).",
                           "No queda res per comprimir (el que està amagat, els accessos directes i les claus no hi van).",
                           "There is nothing left to compress (hidden things, shortcuts and keys are left out)."),
    "sin_nombre": ("No encuentro un nombre libre para «{vista}».", "No trobo un nom lliure per a «{vista}».",
                   "I can't find a free name for «{vista}»."),
    "carpeta_ocupada": ("Ya hay un archivo o un acceso directo que se llama «{nombre}»: no puedo hacer ahí esa carpeta.",
                        "Ja hi ha un fitxer o un accés directe que es diu «{nombre}»: no hi puc fer aquesta carpeta.",
                        "There is already a file or shortcut called «{nombre}»: I can't make that folder there."),
    # para los motivos de lo no sacado o no tocado
    "m_ocultos": ("ocultos", "amagats", "hidden"),
    "m_enlaces": ("accesos directos", "accessos directes", "shortcuts"),
    "m_claves": ("con nombre de clave o contraseña", "amb nom de clau o contrasenya", "named like keys or passwords"),
    "m_raros": ("con rutas peligrosas («..», absolutas)", "amb rutes perilloses («..», absolutes)",
                "with dangerous paths («..», absolute)"),
    "m_cifrados": ("con contraseña", "amb contrasenya", "password-protected"),
    "m_repetidos": ("repetidos", "repetits", "repeated"),
    "m_otros": ("otros", "altres", "others"),
    "no_dentro": ("No he podido seguir: {motivo}", "No he pogut continuar: {motivo}", "I couldn't go on: {motivo}"),
    "misma": ("su misma carpeta", "la mateixa carpeta", "the same folder"),
    # lo que queda apuntado en el diario («Lo hecho», con su Deshacer)
    "ap_crear_carpeta": ("Crear la carpeta {vista}", "Crear la carpeta {vista}", "Create the folder {vista}"),
    "ap_crear": ("Crear {vista}", "Crear {vista}", "Create {vista}"),
    "ap_cambiar": ("Cambiar {vista}", "Canviar {vista}", "Change {vista}"),
    "ap_anadir": ("Añadir al final de {vista}", "Afegir al final de {vista}", "Add to the end of {vista}"),
    "ap_renombrar": ("Renombrar {vista} a {nombre}", "Reanomenar {vista} a {nombre}", "Rename {vista} to {nombre}"),
    "ap_mover": ("Mover {lista} a {destino}", "Moure {lista} a {destino}", "Move {lista} to {destino}"),
    "ap_copiar": ("Copiar {lista} a {destino}", "Copiar {lista} a {destino}", "Copy {lista} to {destino}"),
    "ap_mover_nombre": ("Mover {lista} a {destino} con el nombre «{nombre}»", "Moure {lista} a {destino} amb el nom «{nombre}»",
                        "Move {lista} to {destino} with the name «{nombre}»"),
    "ap_copiar_nombre": ("Copiar {lista} a {destino} con el nombre «{nombre}»",
                         "Copiar {lista} a {destino} amb el nom «{nombre}»", "Copy {lista} to {destino} with the name «{nombre}»"),
    "ap_ordenar": ("Ordenar {vista} {como}", "Ordenar {vista} {como}", "Tidy up {vista} {como}"),
    "ap_comprimir": ("Comprimir en {vista}", "Comprimir a {vista}", "Compress into {vista}"),
    "ap_descomprimir": ("Descomprimir {vista} en {destino}", "Descomprimir {vista} a {destino}",
                        "Extract {vista} into {destino}"),
    "ap_papelera": ("A la papelera: {lista}", "A la paperera: {lista}", "To the bin: {lista}"),
}
TEXTOS = dict(B.TEXTOS)
TEXTOS.update(PROPIOS)


def _t(clave, idioma="es", **datos):
    return B.t(clave, idioma, tabla=TEXTOS, **datos)


def _no(clave, estado="no_puedo", **datos):
    """El error de siempre (pc_base.NoSePuede) con los textos de esta pieza."""
    return B.NoSePuede(clave, estado=estado, tabla=TEXTOS, **datos)


class _Corta(Exception):
    """Lleva hacia fuera un resultado ya hecho (por ejemplo, la tarjeta de permiso que devuelve resolver)."""

    def __init__(self, r):
        super().__init__(str(r.get("estado")))
        self.r = r


# ================================================================ 5. AYUDANTES PEQUEÑOS

_plegar = B._plegar


def _corto(texto, tope=80):
    s = re.sub(r"[\x00-\x1f\x7f]", " ", str(texto or "")).replace("⟦", "[").replace("⟧", "]").strip()
    return s if len(s) <= tope else s[:max(1, tope - 1)] + "…"


def _tam(n):
    n = int(n or 0)
    if n < 1024:
        return f"{n} B"
    for unidad, d in (("KB", 1024), ("MB", 1024 ** 2), ("GB", 1024 ** 3)):
        if n < d * 1024 or unidad == "GB":
            v = n / d
            return (f"{v:.1f}".replace(".", ",") if v < 10 else f"{v:.0f}") + " " + unidad
    return f"{n} B"


def _mb(n):
    return max(1, int(round(n / (1024 ** 2))))


def _fecha(mtime):
    try:
        return datetime.fromtimestamp(float(mtime)).strftime("%d-%m-%Y")
    except (OverflowError, OSError, ValueError):
        return "?"


def _ext(nombre):
    n = nombre.lower()
    for suf in (".tar.gz", ".tar.xz", ".tar.bz2", ".tar.zst"):
        if n.endswith(suf):
            return suf[1:]
    _, e = os.path.splitext(n)
    return e[1:] if e else ""


def _categoria(nombre):
    e = _ext(nombre)
    return _EXT_CAT.get(e.rsplit(".", 1)[-1]) if e else None


def _nombre_cat(clave, idioma):
    i = B.IDIOMAS.index(idioma) if idioma in B.IDIOMAS else 0
    for c, nombres, _ in CATEGORIAS:
        if c == clave:
            return nombres[i]
    return OTROS[i]


def _partir(nombre, carpeta=False):
    """(base, extensión) para poner «(2)» en medio: «informe (2).pdf», «copia (2).tar.gz», «Fotos (2)»."""
    if carpeta:
        return nombre, ""
    n = nombre.lower()
    for suf in (".tar.gz", ".tar.xz", ".tar.bz2", ".tar.zst"):
        if n.endswith(suf) and len(nombre) > len(suf):
            return nombre[:-len(suf)], nombre[-len(suf):]
    base, ext = os.path.splitext(nombre)
    return (base, ext) if base else (nombre, "")


def _dentro(real, raiz):
    raiz = raiz.rstrip(os.sep) or os.sep
    return real == raiz or real.startswith(raiz + os.sep)


def _libre(real):
    """Bytes libres en el disco de esa carpeta (las pruebas lo cambian)."""
    st = os.statvfs(real)
    return st.f_bavail * st.f_frsize


def _res(entrada, para, ctx):
    r, fallo = B.resolver(entrada, para, ctx)
    if fallo:
        raise _Corta(fallo)
    return r


def _hijo(carpeta, nombre, para, ctx):
    r, fallo = B.hijo(carpeta, nombre, para, ctx)
    if fallo:
        raise _Corta(fallo)
    return r


def _res_dentro(entrada, para, ctx):
    """Como _res, para cuando YA se ha cambiado algo: un fallo es un NoSePuede normal (y lo hecho queda en el diario)."""
    r, fallo = B.resolver(entrada, para, ctx)
    if fallo:
        raise _no("no_dentro", estado="fallo", motivo=fallo["texto"])
    return r


def _hijo_dentro(carpeta, nombre, para, ctx):
    r, fallo = B.hijo(carpeta, nombre, para, ctx)
    if fallo:
        raise _no("no_dentro", estado="fallo", motivo=fallo["texto"])
    return r


def _mismo_disco(a, b):
    """¿Están en el mismo disco? (si no, mover es copiar y luego quitar el original; las pruebas lo cambian)."""
    return a.dev == b.dev


def _entrada(valor):
    """Lo que se le pasa a pc_base.resolver: la referencia tal cual o la carpeta de siempre por su palabra."""
    if B.es_ref(valor):
        return str(valor).strip().lower()
    return _CARPETAS.get(_plegar(valor), str(valor))


def _carpeta(valor, para, ctx):
    r = _res(_entrada(valor), para, ctx)
    if r.tipo != "carpeta":
        raise _no("no_es_carpeta", vista=r.vista)
    return r


def _de_siempre(real):
    """¿Es la carpeta personal o una de las de siempre (Descargas, Documentos, prácticas…)?"""
    siempre = {B.casa(), B.practicas()} | {B.carpeta_conocida(k) for k in _CLAVES_SIEMPRE}
    return real in {os.path.realpath(s) for s in siempre if s}


def _padre_para_cambiar(r, ctx):
    """Mover, renombrar o tirar algo cambia la carpeta donde está: hace falta permiso para cambiarla."""
    if _de_siempre(r.real):
        raise _no("de_siempre", vista=r.vista)
    return _res(r.padre, "escribir", ctx)


def _nombre_libre(carpeta, nombre, es_carpeta, ctx, reservados):
    """Un sitio NUEVO dentro de `carpeta` para `nombre` (o «nombre (2)», «(3)»… si ya hay algo). Nunca pisa."""
    motivo = B.nombre_valido(nombre)
    if motivo:
        raise B.NoSePuede("nombre_malo", nombre=_corto(nombre, 60))
    base, ext = _partir(nombre, es_carpeta)
    clave_carpeta = carpeta.real
    for i in range(1, 100):
        cand = nombre if i == 1 else f"{base} ({i}){ext}"
        if (clave_carpeta, cand) in reservados or B.nombre_valido(cand):
            continue
        r, fallo = B.hijo(carpeta, cand, "escribir", ctx)
        if fallo:
            if fallo["estado"] == "necesita_permiso":
                raise _Corta(fallo)
            continue
        if r.existe or os.path.lexists(r.real):
            continue
        reservados.add((clave_carpeta, cand))
        return r, cand
    raise _no("sin_nombre", vista=B.vista(os.path.join(carpeta.real, nombre)))


class _Reloj:
    """El ctx de quien llama, con el tope de tiempo de la operación: `parar()` también es verdad cuando se acaba."""

    def __init__(self, ctx, segundos):
        self._ctx = ctx
        self._fin = time.monotonic() + float(segundos)
        self.agotado = False

    def __getattr__(self, nombre):
        return getattr(self._ctx, nombre)

    def parar(self):
        if self._ctx is not None and self._ctx.parar():
            return True
        if time.monotonic() > self._fin:
            self.agotado = True
            return True
        return False


def _clave(op, cosas):
    return "pa-" + hashlib.sha256(json.dumps([op, cosas], sort_keys=True, default=str,
                                             ensure_ascii=False).encode()).hexdigest()[:24]


def _confirmado(ctx, clave):
    """¿Ha dicho el alumno que sí a ESTA tarjeta? (de un solo uso: se gasta al mirarlo)."""
    s = getattr(ctx, "concedido", None)
    if s is not None and ("confirmado", clave) in s:
        s.discard(("confirmado", clave))
        return True
    return False


def confirmar(permiso, ctx):
    """Lo que hace quien llama cuando el alumno dice que SÍ a una tarjeta de esta pieza (un plan o una tarjeta roja):
    lo apunta en `ctx.concedido` para la siguiente llamada a `hacer` con los mismos argumentos. True si valía."""
    if not isinstance(permiso, dict) or permiso.get("tipo") not in ("plan", "rojo"):
        return False
    clave = str(permiso.get("clave", ""))
    if not re.fullmatch(r"pa-[0-9a-f]{24}", clave) or getattr(ctx, "concedido", None) is None:
        return False
    ctx.concedido.add(("confirmado", clave))
    return True


def ref_para(texto, ctx, para="leer"):
    """Para quien llama: la ruta que ha escrito EL ALUMNO («~/Documentos/ASIX») convertida en una referencia que se le
    puede dar al modelo. (ref, None) o (None, resultado) con el motivo o la tarjeta de permiso."""
    r, fallo = B.resolver(texto, para, ctx)
    if fallo:
        return None, fallo
    if r.tipo == "nuevo":
        return None, B.resultado("no_puedo", B.t("no_existe", B.idioma_de(ctx), vista=r.vista),
                                 f"rechazado: {_m(r.vista)} no existe.")
    return ctx.refs.poner("c" if r.tipo == "carpeta" else "a", r.real, r.vista, origen="alumno"), None


# ================================================================ 6. LEER Y ESCRIBIR POR TROZOS (sin enlaces)
# Para lo que pc_base no da hecho: leer un archivo como flujo (comprimir, descomprimir) y crear uno NUEVO a trozos (el
# comprimido, lo que sale de él). Mismas defensas que la base: la carpeta se abre parte por parte sin seguir enlaces y se
# comprueba que es LA MISMA que vio `resolver`; lo nuevo se escribe en un temporal y se pone en su sitio sin pisar.

_guardia = B._guardia                   # (la misma guardia y la misma forma de abrir carpetas que la base: una sola copia)
_fd_carpeta = B._abrir_carpeta


def _fd_padre(ruta):
    try:
        fd = _fd_carpeta(ruta.padre)
    except OSError as e:
        raise B.NoSePuede("cambiado", estado="fallo", vista=ruta.vista) from e
    st = os.fstat(fd)
    if (st.st_dev, st.st_ino) != (ruta.padre_dev, ruta.padre_ino):
        os.close(fd)
        raise B.NoSePuede("cambiado", estado="fallo", vista=ruta.vista)
    return fd


def _abrir_leer(ruta):
    """El archivo de una Ruta (de resolver) abierto para leer, sin seguir enlaces y comprobando que es EL MISMO."""
    if not isinstance(ruta, B.Ruta) or ruta.tipo != "archivo":
        raise B.NoSePuede("no_es_archivo", vista=getattr(ruta, "vista", "…"))
    _guardia(ruta.real)
    dfd = _fd_padre(ruta)
    try:
        f = os.open(ruta.nombre, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=dfd)
    except OSError as e:
        raise B.NoSePuede("cambiado", estado="fallo", vista=ruta.vista) from e
    finally:
        os.close(dfd)
    st = os.fstat(f)
    if not stat.S_ISREG(st.st_mode) or (st.st_dev, st.st_ino) != (ruta.dev, ruta.ino):
        os.close(f)
        raise B.NoSePuede("cambiado", estado="fallo", vista=ruta.vista)
    return os.fdopen(f, "rb"), st


def _poner_sin_pisar(dfd, tmp, nombre):
    """El temporal pasa a llamarse `nombre` sin pisar nunca lo que haya (con un enlace duro, que falla si existe; en
    discos que no los tienen, mirando antes)."""
    try:
        os.link(tmp, nombre, src_dir_fd=dfd, dst_dir_fd=dfd, follow_symlinks=False)
    except FileExistsError:
        raise
    except OSError as e:
        if e.errno not in (errno.EPERM, errno.EOPNOTSUPP, errno.EMLINK, errno.ENOSYS, errno.EXDEV, errno.EACCES):
            raise
        if _lstat_en(dfd, nombre) is not None:
            raise FileExistsError(errno.EEXIST, "existe") from e
        os.rename(tmp, nombre, src_dir_fd=dfd, dst_dir_fd=dfd)
        return
    os.unlink(tmp, dir_fd=dfd)


def _lstat_en(fd, nombre):
    try:
        return os.stat(nombre, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return None


def _crear_con(ruta, rellenar):
    """Crea el archivo NUEVO `ruta` (de resolver, para escribir, que aún no existe) con lo que escriba `rellenar(f)`.
    Permisos 0644 (nunca de ejecución). Si algo falla o se para, no queda nada. Devuelve el paso para deshacer."""
    if not isinstance(ruta, B.Ruta) or ruta.para != "escribir" or ruta.existe or ruta.tipo != "nuevo":
        raise TypeError("solo rutas nuevas salidas de resolver para escribir")
    _guardia(ruta.real)
    dfd = _fd_padre(ruta)
    try:
        tmp = f".{ruta.nombre[:100]}.asix-{secrets.token_hex(4)}.tmp"
        tfd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=dfd)
        puesto = False
        try:
            with os.fdopen(tfd, "wb") as f:
                os.fchmod(f.fileno(), 0o644)
                rellenar(f)
                f.flush()
                os.fsync(f.fileno())
            try:
                _poner_sin_pisar(dfd, tmp, ruta.nombre)
            except FileExistsError as e:
                raise B.NoSePuede("ya_existe", vista=ruta.vista) from e
            puesto = True
        finally:
            if not puesto:
                try:
                    os.unlink(tmp, dir_fd=dfd)
                except OSError:
                    pass
        st = os.stat(ruta.nombre, dir_fd=dfd, follow_symlinks=False)
        # (I.1) tamaño y fecha: al deshacer, solo se quita si sigue siendo ESTE archivo
        return {"tipo": "creado", "real": ruta.real, "carpeta": False, "bytes": st.st_size, "mtime": st.st_mtime_ns}
    finally:
        os.close(dfd)


def _copiar_flujo(src, dst, ctx, tope=None, cuenta=None, vista="…"):
    """Copia de un flujo a otro por trozos de 64 KB, mirando Parar. `tope`: bytes que puede dar (si da más: bomba).
    `cuenta`: [total] compartido entre archivos, con su tope en cuenta[1]."""
    n = 0
    while True:
        if ctx.parar():
            raise B.NoSePuede("parado", estado="fallo")
        b = src.read(_TROZO)
        if not b:
            return n
        n += len(b)
        if tope is not None and n > tope:
            raise _no("bomba", vista=vista)
        if cuenta is not None:
            cuenta[0] += len(b)
            if cuenta[0] > cuenta[1]:
                raise _no("bomba", vista=vista)
        dst.write(b)


class _ConParar:
    """Un archivo de lectura que mira Parar en cada trozo (para tarfile, que copia él solo)."""

    def __init__(self, f, ctx, tope):
        self.f, self.ctx, self.falta = f, ctx, tope

    def read(self, n=-1):
        if self.ctx.parar():
            raise B.NoSePuede("parado", estado="fallo")
        n = self.falta if n is None or n < 0 else min(n, self.falta)
        b = self.f.read(min(n, _TROZO * 4))
        self.falta -= len(b)
        return b


# ================================================================ 7. RECORRER UNA CARPETA (sin seguir enlaces)

def _arbol(raiz, ctx):
    """Lo que hay dentro de una carpeta, en orden (cada carpeta antes que lo suyo): [(tipo, rel, Ruta)] y lo que se ha
    dejado fuera {motivo: n}. Sin ocultos ni claves, sin enlaces, sin cambiar de disco, con tope de archivos y de hondo."""
    salida, saltados = [], {}
    pila = [(raiz, "", 0)]
    while pila:
        if ctx.parar():
            raise B.NoSePuede("parado", estado="fallo")
        carpeta, rel, hondo = pila.pop()
        lista, _ = B.entradas(carpeta, tope=TOPE_ARBOL + 1)
        for e in lista:
            motivo = ("m_ocultos" if e["nombre"].startswith(".") else "m_claves" if e["vedado"]
                      else "m_enlaces" if e["tipo"] == "enlace" else "m_otros" if e["tipo"] == "otro"
                      else "m_raros" if B.nombre_valido(e["nombre"]) else None)
            if motivo:
                saltados[motivo] = saltados.get(motivo, 0) + 1
                continue
            r, fallo = B.hijo(carpeta, e["nombre"], "leer", ctx)
            if fallo or r.dev != raiz.dev:
                saltados["m_otros"] = saltados.get("m_otros", 0) + 1
                continue
            sub = os.path.join(rel, e["nombre"]) if rel else e["nombre"]
            salida.append((r.tipo, sub, r))
            if len(salida) > TOPE_ARBOL:
                raise _no("demasiados", n=f"+{TOPE_ARBOL}", tope=TOPE_ARBOL)
            if r.tipo == "carpeta":
                if hondo + 1 > PROFUNDIDAD:
                    saltados["m_otros"] = saltados.get("m_otros", 0) + 1
                    continue
                pila.append((r, sub, hondo + 1))
    return salida, saltados


def _saltados_texto(saltados, idioma):
    if not saltados:
        return ""
    n = sum(saltados.values())
    return _t("r_saltados", idioma, n=n)


def _espacio(carpeta, necesita, vista="…"):
    """Que quepa lo que se va a escribir (con 1 GB de margen) y que no pase de 2 GB de una vez."""
    if necesita > TOPE_BYTES:
        raise _no("demasiado_junto", mb=_mb(necesita))
    libre = _libre(carpeta.real)
    if necesita + MARGEN_LIBRE > libre:
        raise _no("sin_sitio", mb=_mb(necesita), libre=max(0, int(libre // (1024 ** 2))))


# ================================================================ 8. LO QUE VA AL MODELO

def _filas_que_caben(cabeza_de, filas, origen, notas_de, ctx):
    """La observación con TODAS las filas que quepan enteras (de 1.200 o 700 letras). `cabeza_de(k)` y `notas_de(k)`
    dan la primera línea y las notas cuando se enseñan k filas. Devuelve (obs, k)."""
    k = len(filas)
    while True:
        datos = "\n".join(filas[:k])
        o = B.obs(cabeza_de(k), datos if k else None, origen=origen, notas=notas_de(k), ctx=ctx)
        if k == 0 or (B.MARCA + B.limpiar(datos) + B.MARCA) in o:
            return o, k
        k -= 1


def _fila_elemento(ref, nombre, tipo, bytes_, mtime):
    clase = "carpeta" if tipo == "carpeta" else "acceso" if tipo == "enlace" else (_ext(nombre) or "archivo")
    partes = [f"{ref} {clase} {_corto(nombre, 80)}"]
    if tipo == "archivo":
        partes.append(_tam(bytes_))
    partes.append(_fecha(mtime))
    return " · ".join(partes)[:110]


def _ref_de(ctx, real, tipo, vista_=None):
    return ctx.refs.poner("c" if tipo == "carpeta" else "a", real, vista_ or B.vista(real))


def _cuantas_cosas(tipos, idioma):
    """(I.4, H26) «1 archivo», «3 archivos», «1 carpeta», «2 archivos y 1 carpeta»: qué se ha copiado o movido."""
    na = sum(1 for x in tipos if x != "carpeta")
    nc = sum(1 for x in tipos if x == "carpeta")
    partes = []
    if na:
        partes.append(_t("n_archivo", idioma) if na == 1 else _t("n_archivos", idioma, n=na))
    if nc:
        partes.append(_t("n_carpeta", idioma) if nc == 1 else _t("n_carpetas", idioma, n=nc))
    if len(partes) == 2:
        return _t("n_y", idioma, a=partes[0], b=partes[1])
    return partes[0] if partes else _t("n_archivos", idioma, n=0)


def _lista_vistas(vistas, idioma, n=4):
    vistas = [v for v in vistas if v]
    if len(vistas) <= n:
        return ", ".join(vistas) or "…"
    return _t("y_mas", idioma, lista=", ".join(vistas[:n]), n=len(vistas) - n)


# ================================================================ 9. VALIDAR (lo que manda el modelo)

def _op(op):
    o = _plegar(op).replace(" ", "_").replace("-", "_")
    if op in OPS:
        return op
    if o in OPS:
        return o
    return ALIAS_OPS.get(o, o)


def _si_no(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    return _plegar(v) in ("si", "yes", "true", "1", "verdad", "vale")


def _valor_lugar(v, ctx, carpeta, motivos):
    """Una referencia (c/a) o una carpeta de siempre. Devuelve (texto normalizado, vista, de_lectura) o motivo."""
    if not isinstance(v, str) or not v.strip():
        return None, "falta el sitio: usa un número de la última lista (c1, a3) o una carpeta como «descargas»"
    s = v.strip()
    if B.es_ref(s):
        s = s.lower()
        e = ctx.refs.ver(s) if getattr(ctx, "refs", None) is not None else None
        if e is None:
            return None, f"no sé qué es «{_corto(s, 12)}»: usa un número de la última lista"
        if s[0] not in "ca":
            return None, f"«{s}» no es una carpeta ni un archivo"
        if carpeta and s[0] != "c":
            return None, f"«{s}» es un archivo y aquí hace falta una carpeta"
        if e.get("origen") == "lectura":
            motivos.append(s)
        return (s, e.get("vista") or s), None
    p = _plegar(s)
    if p in _CARPETAS:
        clave = {"~": "personal"}.get(_CARPETAS[p], _CARPETAS[p])
        real = B.carpeta_conocida(clave)
        return (p if _CARPETAS[p] != "~" else "personal", B.vista(real) if real else p), None
    return None, ("no escribas rutas: usa un número de la última lista (c1, a3) o una carpeta de siempre "
                  "(descargas, documentos, escritorio, imagenes, practicas, personal); si no lo tienes, mira antes con "
                  "listar o buscar")


def _texto_arg(v, nombre, tope, vacio=True):
    if not isinstance(v, str):
        return None, f"«{nombre}» tiene que ser un texto"
    if not vacio and not v.strip():
        return None, f"«{nombre}» no puede ir vacío"
    if len(v.encode("utf-8", "surrogatepass")) > tope:
        return None, f"«{nombre}» es demasiado largo"
    if "\x00" in v:
        return None, f"«{nombre}» lleva caracteres que no valen"
    return v, None


def _numero(v, nombre, minimo, maximo, entero=True):
    return B.numero(v, nombre, minimo, maximo, entero=entero)     # (el mismo en todas las piezas: sin nan ni inf)


# (A.4, H10) «tipo» que quiere decir «todo»: sin filtro (nunca «vacía con ese tipo» por un filtro mal escrito)
_TIPO_TODO = frozenset(("", "todos", "todo", "tots", "tot", "all", "any", "everything", "cualquiera", "qualsevol", "*"))
MOTIVO_TIPO = ("«tipo» no vale «{v}»: carpeta, archivo, un tipo (imagenes, pdf, documentos, hojas, presentaciones, "
               "comprimidos, musica, videos, discos, instaladores, codigo) o una extensión con punto («.iso»); para "
               "verlo todo, no pongas «tipo»")


def _tipo_filtro(v):
    """El filtro de «tipo»: "" (sin filtro: «todos», «all», vacío…), "carpeta", "archivo", "cat:<tipo>" o
    "ext:<extensión>"; None si no vale. (A.4) Una extensión vale con punto («.iso»), con «ext:» o si es conocida («pdf»,
    «iso», «txt»…): una palabra cualquiera («cosas») no es una extensión."""
    p = _plegar(v).replace(" ", "_")
    if p in _TIPO_TODO:
        return ""
    con_punto = p.startswith(".")
    p = p.lstrip(".")
    # (lo que ya sale de aquí vuelve a valer: `validar` tiene que poder pasar dos veces)
    previo = re.fullmatch(r"(cat|ext):(.+)", p)
    if previo:
        p = previo.group(2)
        if previo.group(1) == "ext":
            return "ext:" + p if re.fullmatch(r"[a-z0-9]{1,10}", p) else None
    if p in ("carpeta", "carpetas", "folder"):
        return "carpeta"
    if p in ("archivo", "archivos", "file", "fichero"):
        return "archivo"
    p = _ALIAS_CAT.get(p, p)
    if any(p == c for c, _, _ in CATEGORIAS):
        return "cat:" + p
    if re.fullmatch(r"[a-z0-9]{1,10}", p) and (con_punto or p in _EXT_CAT or p in TEXTO_EXT):
        return "ext:" + p
    return None


def _encaja_tipo(filtro, nombre, tipo):
    if not filtro:
        return True
    if filtro == "carpeta":
        return tipo == "carpeta"
    if filtro == "archivo":
        return tipo == "archivo"
    if tipo == "carpeta":
        return False
    if filtro.startswith("cat:"):
        return _categoria(nombre) == filtro[4:]
    e = _ext(nombre)
    return e == filtro[4:] or e.rsplit(".", 1)[-1] == filtro[4:]


def _reglas(valor):
    """Las reglas del alumno para ordenar: {"pdf": "Apuntes"}, [{"patron": "*.iso", "carpeta": "ISO"}] o
    "pdf=Apuntes; jpg png=Fotos". -> ([[patrones], carpeta], …) o motivo. Patrón: extensión, tipo o comodín."""
    pares = []
    if isinstance(valor, dict):
        pares = list(valor.items())
    elif isinstance(valor, list):
        for x in valor:
            if isinstance(x, dict):
                pares.append((x.get("patron") or x.get("tipo") or x.get("ext") or x.get("archivos") or x.get("si"),
                              x.get("carpeta") or x.get("a") or x.get("destino")))
            elif isinstance(x, (list, tuple)) and len(x) == 2:
                pares.append((x[0], x[1]))
            else:
                return None, "cada regla: {\"patron\": \"pdf\", \"carpeta\": \"Apuntes\"}"
    elif isinstance(valor, str):
        for trozo in re.split(r"[;\n]", valor):
            if not trozo.strip():
                continue
            m = re.match(r"\s*(.+?)\s*(?:=>|->|=|:)\s*(.+?)\s*$", trozo)
            if not m:
                return None, "las reglas, así: «pdf=Apuntes; jpg png=Fotos»"
            pares.append((m.group(1), m.group(2)))
    else:
        return None, "las reglas, así: «pdf=Apuntes; jpg png=Fotos»"
    if not pares:
        return None, "faltan las reglas (qué archivos van a qué carpeta)"
    if len(pares) > TOPE_REGLAS:
        return None, f"como mucho {TOPE_REGLAS} reglas"
    out = []
    for pat, car in pares:
        if not isinstance(car, str) or B.nombre_valido(car.strip()):
            return None, f"la carpeta «{_corto(car, 30)}» de una regla no vale: un nombre suelto, sin «/»"
        crudos = pat if isinstance(pat, list) else re.split(r"[,\s]+", str(pat or ""))
        pats = []
        for p in crudos:
            p = _plegar(p)
            if not p:
                continue
            # (la forma que sale de aquí, «glob:» «cat:» «ext:», vuelve a valer: `validar` puede pasar dos veces)
            previo = re.fullmatch(r"(glob|cat|ext):(.+)", p)
            if previo:
                p = previo.group(2)
                if previo.group(1) == "ext" and not re.fullmatch(r"[a-z0-9]{1,10}", p):
                    return None, f"el patrón «{_corto(p, 30)}» no vale (una extensión como «pdf», un tipo o «*.iso»)"
                if previo.group(1) == "cat" and not any(p == c for c, _, _ in CATEGORIAS):
                    return None, f"el patrón «{_corto(p, 30)}» no vale (una extensión como «pdf», un tipo o «*.iso»)"
            if "/" in p or len(p) > 60:
                return None, f"el patrón «{_corto(p, 30)}» no vale"
            if any(c in p for c in "*?["):
                pats.append("glob:" + p)
                continue
            p = p.lstrip(".")
            p = _ALIAS_CAT.get(p, p)
            if any(p == c for c, _, _ in CATEGORIAS):
                pats.append("cat:" + p)
            elif re.fullmatch(r"[a-z0-9]{1,10}", p):
                pats.append("ext:" + p)
            else:
                return None, f"el patrón «{_corto(p, 30)}» no vale (una extensión como «pdf», un tipo o «*.iso»)"
        if not pats:
            return None, "a una regla le falta qué archivos"
        out.append([pats, car.strip()])
    return out, None


def _regla_de(nombre, reglas):
    p = _plegar(nombre)
    e = _ext(nombre)
    for pats, carpeta in reglas:
        for x in pats:
            tipo, v = x.split(":", 1)
            if (tipo == "glob" and fnmatch.fnmatchcase(p, v)) or (tipo == "cat" and _categoria(nombre) == v) or \
                    (tipo == "ext" and (e == v or e.rsplit(".", 1)[-1] == v)):
                return carpeta
    return None


@B.validador
def validar(op, args, ctx):
    """(args normalizados, None) o (None, motivo exacto y corto, para el modelo). No toca nada del ordenador (solo mira
    las referencias de la tarea). Los argumentos normalizados llevan «_vistas» (lo que enseña la tarjeta) y «_lectura»
    (las referencias que salieron de algo leído)."""
    op = _op(op)
    if op not in OPS:
        return None, f"«{_corto(op, 30)}» no es una operación de archivos; valen: {', '.join(OPS)}"
    if not isinstance(args, dict):
        return None, "los argumentos van en un objeto"
    crudos = {}
    for k, v in args.items():
        if not isinstance(k, str) or k.startswith("_"):
            continue
        k2 = _plegar(k).replace(" ", "_")
        k2 = _CARPETA_ES.get(op, "en") if k2 == "carpeta" else _ALIAS_ARGS.get(k2, k2)
        if op == "listar" and k2 == "pagina":
            n, m = _numero(v, "pagina", 1, 10000)
            if m:
                return None, m
            k2, v = "desde", (n - 1) * FILAS + 1
        if k2 == "ref" and "ref" not in OPS[op]["args"] and "refs" in OPS[op]["args"]:
            k2 = "refs"
        if k2 == "refs" and "refs" not in OPS[op]["args"] and "ref" in OPS[op]["args"]:
            k2, v = "ref", (v[0] if isinstance(v, list) and len(v) == 1 else v)
        if k2 in OPS[op]["args"] and k2 not in crudos:
            crudos[k2] = v
    for k in OPS[op]["pide"]:
        if k not in crudos or crudos[k] is None:
            return None, f"a «{op}» le falta «{k}»"
    out, vistas, lectura = {}, {}, []
    for k, v in crudos.items():
        if k in ("ref", "a", "en"):
            carpeta = k in ("a", "en") or op in ("listar", "ordenar")
            if op == "buscar" and k == "en" and v in (None, ""):
                continue
            r, m = _valor_lugar(v, ctx, carpeta, lectura)
            if m:
                return None, m
            out[k], vistas[k] = r
        elif k == "refs":
            lista = [x.strip() for x in re.split(r"[,\s]+", v) if x.strip()] if isinstance(v, str) else v
            if not isinstance(lista, list) or not lista:
                return None, "«refs» es una lista de números de la última lista, como [\"a1\", \"a2\"]"
            if len(lista) > TOPE_REFS:
                return None, f"como mucho {TOPE_REFS} de una vez"
            hechos, vs = [], []
            for x in lista:
                if not isinstance(x, str) or not B.es_ref(x.strip()):
                    return None, f"en «refs» van números de la última lista (c1, a3), no «{_corto(x, 20)}»"
                r, m = _valor_lugar(x, ctx, False, lectura)
                if m:
                    return None, m
                if r[0] not in hechos:
                    hechos.append(r[0])
                    vs.append(r[1])
            out[k], vistas[k] = hechos, vs
        elif k == "nombre":
            if op == "buscar":
                s, m = _texto_arg(v, "nombre", 200, vacio=False)
                if m:
                    return None, m
                if "/" in s:
                    return None, "en «nombre» va un nombre o un trozo, sin «/»"
                out[k] = s.strip()
            else:
                if not isinstance(v, str):
                    return None, "«nombre» tiene que ser un texto"
                s = unicodedata.normalize("NFC", v.strip())
                m = B.nombre_valido(s)
                if m:
                    return None, f"el nombre «{_corto(s, 40)}» no vale: {m}"
                out[k] = s
        elif k == "texto":
            s, m = _texto_arg(v, "texto", TOPE_ESCRIBIR, vacio=op != "añadir")
            if m:
                return None, m
            out[k] = s
        elif k in ("buscar", "poner"):
            s, m = _texto_arg(v, k, TOPE_ESCRIBIR, vacio=k == "poner")
            if m:
                return None, m
            out[k] = s
        elif k == "contiene":
            s, m = _texto_arg(v, k, 200, vacio=False)
            if m:
                return None, m
            if len(s.strip()) < 2:
                return None, "«contiene» necesita al menos 2 letras"
            out[k] = s.strip()
        elif k in ("pisar", "todas"):
            out[k] = _si_no(v)
        elif k == "desde":
            n, m = _numero(v, "desde", 1, 10 ** 7)
            if m:
                return None, m
            out[k] = n
        elif k == "dias":
            n, m = _numero(v, "dias", 1, 36500)
            if m:
                return None, m
            out[k] = n
        elif k in ("mayor_mb", "menor_mb"):
            n, m = _numero(v, k, 0, 10 ** 7, entero=False)
            if m:
                return None, m
            out[k] = n
        elif k == "orden":
            p = _plegar(v)
            p = {"name": "nombre", "date": "fecha", "size": "tamaño", "tamano": "tamaño", "peso": "tamaño"}.get(p, p)
            if p not in ("nombre", "fecha", "tamaño"):
                return None, "«orden»: nombre, fecha o tamaño"
            out[k] = p
        elif k == "tipo":
            f = _tipo_filtro(v)
            if f is None:
                return None, MOTIVO_TIPO.format(v=_corto(str(v), 30))
            if f:                                    # ("" = «todos»: sin filtro)
                out[k] = f
        elif k == "por":
            p = _plegar(v)
            p = {"extension": "tipo", "tipos": "tipo", "type": "tipo", "mes": "fecha", "date": "fecha",
                 "regla": "reglas", "rules": "reglas"}.get(p, p)
            if p not in ("tipo", "fecha", "reglas"):
                return None, "«por»: tipo, fecha o reglas"
            out[k] = p
        elif k == "reglas":
            r, m = _reglas(v)
            if m:
                return None, m
            out[k] = r
        elif k == "formato":
            p = _plegar(v).lstrip(".")
            p = _ALIAS_FORMATO.get(p, p)
            if p not in FORMATOS:
                return None, "«formato»: zip, tar.gz o tar.xz"
            out[k] = p
        elif k == "id":
            i = str(v).strip().lower()
            if not re.fullmatch(r"d[1-9][0-9]{0,8}", i):
                return None, "deshacer necesita el id de lo hecho (como «d12»)"
            if not any(e["id"] == i for e in B.lo_hecho(B.TOPE_DIARIO)):
                return None, f"{i} no está en lo hecho"
            out[k] = i
    # valores de serie y comprobaciones entre argumentos
    if op in ("crear_carpeta", "escribir") and "en" not in out:
        out["en"], vistas["en"] = _valor_lugar("practicas", ctx, True, [])[0]
    if op == "buscar":
        if "en" not in out:
            # (A.3, H11) sin «en» ya no es «toda la carpeta personal»: eso solo si se pide a propósito
            return None, MOTIVO_SIN_EN
        if not any(k in out for k in ("nombre", "contiene", "tipo", "dias", "mayor_mb", "menor_mb")):
            return None, "di qué buscar: «nombre», «contiene», «tipo», «dias» o «mayor_mb»"
    if op == "ordenar":
        out.setdefault("por", "reglas" if "reglas" in out else "tipo")
        if out["por"] == "reglas" and "reglas" not in out:
            return None, "para ordenar por reglas hacen falta «reglas» (como «pdf=Apuntes; jpg=Fotos»)"
        if out["por"] != "reglas":
            out.pop("reglas", None)
    if op in ("mover", "copiar") and "nombre" in out and len(out.get("refs") or []) != 1:
        return None, "«nombre» solo vale con una sola cosa en «refs» (el nombre que tendrá en «a»)"
    if op == "comprimir":
        out.setdefault("formato", "zip")
    if op == "escribir":
        e = _ext(out["nombre"])
        if e and e not in TEXTO_EXT:
            return None, f"«escribir» solo hace archivos de texto; «.{e}» no (para documentos está la otra parte)"
        out.setdefault("pisar", False)
    if op == "cambiar_texto":
        out.setdefault("todas", False)
        if out["buscar"] == out["poner"]:
            return None, "«buscar» y «poner» son iguales: no cambiaría nada"
    if op == "listar":
        out.setdefault("desde", 1)
        out.setdefault("orden", "nombre")
    if op == "leer":
        out.setdefault("desde", 1)
    out["_vistas"] = vistas
    out["_lectura"] = sorted(set(lectura))
    return out, None


# (A.3) buscar sin «en»
MOTIVO_SIN_EN = ("di dónde buscar con «en»: la carpeta que ha dicho la persona, una carpeta de siempre (descargas, "
                 "documentos, escritorio, imagenes, musica, videos, practicas) o una referencia (c3); toda la carpeta "
                 'personal, solo con "en": "personal"')


# ================================================================ 10. DESCRIBIR (la tarjeta y el registro)

def describir(op, args, idioma="es"):
    """La frase llana de la tarjeta (y del registro). La escribe el programa con los datos ya comprobados; nunca el
    modelo. `args`: los que devolvió `validar`."""
    op = _op(op)
    args = args if isinstance(args, dict) else {}
    v = args.get("_vistas") or {}
    lista = _lista_vistas(v.get("refs") or args.get("refs") or [], idioma)
    vista_ = v.get("ref") or args.get("ref") or "…"
    en = v.get("en") or args.get("en") or "…"
    destino = v.get("a") or args.get("a") or en
    nombre = _corto(args.get("nombre", ""), 60)
    if op == "listar":
        frase = _t("d_listar", idioma, vista=vista_)
    elif op == "buscar":
        if args.get("contiene"):
            que = _t("texto_dentro", idioma, texto=_corto(args["contiene"], 40))
        elif args.get("nombre"):
            que = _t("algo", idioma, nombre=_corto(args["nombre"], 40))
        else:
            que = _t("archivos_n", idioma)
        frase = _t("d_buscar", idioma, que=que, vista=en)
    elif op == "info":
        frase = _t("d_info", idioma, vista=vista_)
    elif op == "leer":
        frase = _t("d_leer", idioma, vista=vista_)
    elif op == "crear_carpeta":
        frase = _t("d_crear_carpeta", idioma, nombre=nombre, vista=en)
    elif op == "escribir":
        frase = _t("d_escribir_pisar" if args.get("pisar") else "d_escribir", idioma, nombre=nombre, vista=en)
    elif op == "añadir":
        frase = _t("d_anadir", idioma, vista=vista_)
    elif op == "cambiar_texto":
        frase = _t("d_cambiar", idioma, vista=vista_)
    elif op == "renombrar":
        frase = _t("d_renombrar", idioma, vista=vista_, nombre=nombre)
    elif op in ("mover", "copiar"):
        if nombre:
            frase = _t(f"d_{op}_nombre", idioma, lista=lista, destino=destino, nombre=nombre)
        else:
            frase = _t("d_" + op, idioma, lista=lista, destino=destino)
    elif op == "ordenar":
        frase = _t("d_ordenar", idioma, vista=vista_, como=_t("por_" + args.get("por", "tipo"), idioma))
    elif op == "comprimir":
        n = nombre or "…"
        if n != "…" and not any(n.lower().endswith(x) for x in FORMATOS.values()):
            n += FORMATOS.get(args.get("formato", "zip"), ".zip")
        frase = _t("d_comprimir", idioma, lista=lista, nombre=n, destino=v.get("en") or _t("misma", idioma))
    elif op == "descomprimir":
        frase = _t("d_descomprimir", idioma, vista=vista_, destino=v.get("en") or _t("misma", idioma))
    elif op == "papelera":
        frase = _t("d_papelera", idioma, lista=lista)
    elif op == "deshacer":
        frase = B.describir("deshacer", {"id": args.get("id", "")}, idioma)
    else:
        frase = _t("d_otra", idioma, op=_corto(op, 30))
    if args.get("_lectura"):
        frase += " " + _t("aviso_lectura", idioma)
    return frase


# ================================================================ 11. HACER

@B.seguro
def hacer(op, args, ctx):
    """Hace la operación. Devuelve SIEMPRE el dict de pc_base.resultado; nunca lanza (salvo el cerrojo de pruebas)."""
    op = _op(op)
    idioma = B.idioma_de(ctx)
    a, motivo = validar(op, args, ctx)
    if motivo:
        return B.rechazado(motivo, ctx, op)
    reloj = _Reloj(ctx, OPS[op]["segundos"])
    try:
        return _HACER[op](a, reloj, idioma)
    except _Corta as c:
        return c.r
    except B.NoSePuede as e:
        if e.clave == "parado" and reloj.agotado:
            return B.resultado("fallo", _t("tiempo", idioma), f"{op} (fallo) · se acabó el tiempo; no ha quedado nada a medias.")
        return e.como_resultado(idioma)
    except OSError as e:
        x = B.NoSePuede("error_sistema", estado="fallo", error=errno.errorcode.get(e.errno or 0, "error"))
        return x.como_resultado(idioma)


def _final_a_medias(op, ctx, idioma, pasos, apunte, hechos, total, error):
    """Lo que se devuelve cuando una tanda se corta: lo hecho queda en el diario (con su Deshacer) y se dice."""
    id_ = B.apuntar(ctx, op, apunte, pasos) if pasos else None
    if getattr(ctx, "agotado", False):
        motivo, motivo_es = _t("tiempo", idioma), _t("tiempo", "es")
    elif isinstance(error, B.NoSePuede):
        motivo, motivo_es = error.texto(idioma), error.texto("es")
    else:
        motivo = motivo_es = str(error or "")
    if not hechos and not id_:
        if isinstance(error, B.NoSePuede) and not getattr(ctx, "agotado", False):
            return error.como_resultado(idioma)
        return B.resultado("fallo", motivo + " " + _t("nada_hecho_aqui", idioma), f"{op} (fallo) · {motivo_es} Nada cambiado.")
    texto = _t("a_medias", idioma, hechos=hechos, total=total, motivo=motivo)
    if id_:
        texto += " " + _t("r_deshacer", idioma)
    return B.resultado("fallo", texto, f"{op} (a medias) · {hechos} de {total} hechos; luego: {motivo_es}"
                       + (f" Se deshace con {id_}." if id_ else ""), deshacer=id_)


# ---------------------------------------------------------------- mirar

def _listar(a, ctx, idioma):
    carpeta = _carpeta(a["ref"], "leer", ctx)
    lista, total = B.entradas(carpeta, tope=20000)
    visibles = [e for e in lista if not e["vedado"] and e["tipo"] != "otro"]
    sin_ensenar = total - len(visibles)
    filtro = a.get("tipo")
    if filtro:
        visibles = [e for e in visibles if _encaja_tipo(filtro, e["nombre"],
                                                         "carpeta" if e["tipo"] == "carpeta" else "archivo")]
    if a["orden"] == "fecha":
        visibles.sort(key=lambda e: -e["mtime"])
    elif a["orden"] == "tamaño":
        visibles.sort(key=lambda e: -e["bytes"])
    else:
        visibles.sort(key=lambda e: (e["tipo"] != "carpeta", e["nombre"].casefold()))
    n = len(visibles)
    ref_c = _ref_de(ctx, carpeta.real, "carpeta", carpeta.vista)
    if not n:
        texto = _t("r_vacia", idioma, vista=carpeta.vista)
        notas = (f"(sin enseñar: {sin_ensenar} ocultos o con nombre de clave)",) if sin_ensenar else ()
        return B.resultado("hecho", texto, B.obs(f"listar {ref_c} {_m(carpeta.vista)} (ok) · vacía" +
                                                  (" con ese tipo" if filtro else ""), notas=notas, ctx=ctx),
                           refs={ref_c: carpeta.vista}, comprobado=True)
    if a["desde"] > n:                   # (pedir «la siguiente» pasado el final da una señal de fin, no lo último otra vez)
        return B.resultado("hecho", _t("r_no_hay_mas", idioma, vista=carpeta.vista, n=n),
                           f"listar {ref_c} {_m(carpeta.vista)} (ok) · FIN: no hay más; son {n} elementos y pediste "
                           f"desde={a['desde']}.", refs={ref_c: carpeta.vista}, comprobado=True)
    desde = a["desde"]
    porpag = FILAS_LOCAL if getattr(ctx, "local", False) else FILAS
    pagina = visibles[desde - 1:desde - 1 + porpag]
    refs, filas = {ref_c: carpeta.vista}, []
    for e in pagina:
        real = os.path.join(carpeta.real, e["nombre"])
        tipo = e["tipo"]
        if tipo == "enlace":
            tipo_ref = "carpeta" if os.path.isdir(real) else "archivo"
        else:
            tipo_ref = tipo
        ref = _ref_de(ctx, real, tipo_ref)
        refs[ref] = B.vista(real)
        filas.append(_fila_elemento(ref, e["nombre"], tipo, e["bytes"], e["mtime"]))
    claves = list(refs)[1:]

    def cabeza(k):
        if not k:
            return f"listar {ref_c} {_m(carpeta.vista)} (ok) · {n} elementos"
        return f"listar {ref_c} {_m(carpeta.vista)} (ok) · {n} elementos; ves {claves[0]} a {claves[k - 1]} ({desde} a {desde + k - 1})"

    def notas(k):
        out = []
        if desde - 1 + k < n:
            out.append(f"(+{n - (desde - 1 + k)} más: listar {ref_c} desde={desde + k})")
        if sin_ensenar:
            out.append(f"(sin enseñar: {sin_ensenar} ocultos o con nombre de clave)")
        out.append("SIGUE: leer, mover, renombrar… por número.")
        return out

    o, k = _filas_que_caben(cabeza, filas, f"carpeta {_m(carpeta.vista)}", notas, ctx)
    return B.resultado("hecho", _t("r_listar", idioma, vista=carpeta.vista, n=n), o,
                       refs={r: refs[r] for r in [ref_c] + claves[:k]}, comprobado=True)


def _criterios(a):
    patron = a.get("nombre")
    if patron:
        p = _plegar(patron)
        patron = ("glob", p) if any(c in p for c in "*?[") else ("trozo", p)
    return {"patron": patron, "contiene": (a.get("contiene") or "").casefold() or None, "tipo": a.get("tipo"),
            "desde": time.time() - a["dias"] * 86400 if a.get("dias") else None,
            "mayor": a["mayor_mb"] * 1024 ** 2 if a.get("mayor_mb") is not None else None,
            "menor": a["menor_mb"] * 1024 ** 2 if a.get("menor_mb") is not None else None}


def _encaja(c, e, tipo):
    if c["patron"]:
        n = _plegar(e["nombre"])
        modo, p = c["patron"]
        if (modo == "glob" and not fnmatch.fnmatchcase(n, p)) or (modo == "trozo" and p not in n):
            return False
    if not _encaja_tipo(c["tipo"], e["nombre"], tipo):
        return False
    if c["desde"] is not None and e["mtime"] < c["desde"]:
        return False
    if tipo == "carpeta" and (c["mayor"] is not None or c["menor"] is not None or c["contiene"]):
        return False
    if c["mayor"] is not None and e["bytes"] < c["mayor"]:
        return False
    if c["menor"] is not None and e["bytes"] > c["menor"]:
        return False
    return True


def _decodificar(b, cortado=False):
    """(texto, None) o (None, "binario"). UTF-8 (con o sin BOM), UTF-16 con BOM o, si no, latin-1."""
    if b.startswith(b"\xef\xbb\xbf"):
        b = b[3:]
    elif b.startswith((b"\xff\xfe", b"\xfe\xff")):
        return b.decode("utf-16", "replace"), None
    if b"\x00" in b[:8192]:
        return None, "binario"
    try:
        return b.decode("utf-8"), None
    except UnicodeDecodeError as e:
        if cortado and e.start >= len(b) - 4:
            return b[:e.start].decode("utf-8", "replace"), None
        return b.decode("latin-1"), None


def _buscar(a, ctx, idioma):
    raiz = _carpeta(a["en"], "leer", ctx)
    c = _criterios(a)
    hallados, vistos, leido, corte = [], 0, 0, None
    t0 = time.monotonic()
    cola = [(raiz, 0)]
    while cola and corte is None:
        if ctx.parar():
            corte = "tiempo" if getattr(ctx, "agotado", False) else "parado"
            break
        carpeta, hondo = cola.pop(0)
        lista, _ = B.entradas(carpeta, tope=BUSCAR_ARCHIVOS + 1)
        for e in lista:
            if e["vedado"] or e["tipo"] in ("enlace", "otro"):
                continue
            vistos += 1
            if vistos > BUSCAR_ARCHIVOS:
                corte = "tope"
                break
            if time.monotonic() - t0 > BUSCAR_SEGUNDOS:
                corte = "tiempo"
                break
            real = os.path.join(carpeta.real, e["nombre"])
            if e["tipo"] == "carpeta":
                if hondo < BUSCAR_PROFUNDIDAD:
                    sub, fallo = B.hijo(carpeta, e["nombre"], "leer", ctx)
                    if sub is not None and sub.tipo == "carpeta" and sub.dev == raiz.dev:
                        cola.append((sub, hondo + 1))
                if _encaja(c, e, "carpeta"):
                    hallados.append((real, "carpeta", e, ""))
            elif _encaja(c, e, "archivo"):
                trozo = ""
                if c["contiene"]:
                    ext = _ext(e["nombre"])
                    if (ext and ext.rsplit(".", 1)[-1] not in TEXTO_EXT) or e["bytes"] > BUSCAR_TEXTO \
                            or leido + e["bytes"] > BUSCAR_LEIDO:
                        continue
                    r, fallo = B.hijo(carpeta, e["nombre"], "leer", ctx)
                    if fallo or r.tipo != "archivo":
                        continue
                    try:
                        datos, _ = B.leer_bytes(r, BUSCAR_TEXTO)
                    except B.NoSePuede:
                        continue
                    leido += len(datos)
                    if b"PRIVATE KEY-----" in datos:
                        continue
                    texto, _ = _decodificar(datos)
                    if texto is None:
                        continue
                    i = texto.casefold().find(c["contiene"])
                    if i < 0:
                        continue
                    trozo = texto[max(0, i - 25):i + len(c["contiene"]) + 35]
                hallados.append((real, "archivo", e, trozo))
            if len(hallados) >= BUSCAR_RESULTADOS:
                corte = "resultados"
                break
    n = len(hallados)
    ref_raiz = _ref_de(ctx, raiz.real, "carpeta", raiz.vista)
    motivo_corte = {"tope": f"miré {BUSCAR_ARCHIVOS} elementos, el tope", "tiempo": "se acabó el tiempo",
                    "parado": "pulsaste Parar", "resultados": f"ya tengo {BUSCAR_RESULTADOS}"}.get(corte, "")
    if not n:
        texto = _t("r_buscar_nada", idioma, vista=raiz.vista)
        if corte:
            texto += " " + _t("r_buscar_corte", idioma, motivo=motivo_corte)
        return B.resultado("hecho", texto, B.obs(f"buscar en {ref_raiz} {_m(raiz.vista)} (ok) · nada encontrado; miré {vistos} "
                                                  f"elementos" + (f" (corte: {motivo_corte})" if corte else ""),
                                                  notas=("(lo oculto, las claves y los documentos por dentro no se miran)",),
                                                  ctx=ctx), refs={ref_raiz: raiz.vista}, comprobado=corte is None)
    porpag = FILAS_LOCAL if getattr(ctx, "local", False) else FILAS
    refs, filas = {ref_raiz: raiz.vista}, []
    for real, tipo, e, trozo in hallados[:porpag]:
        ref = _ref_de(ctx, real, tipo)
        refs[ref] = B.vista(real)
        donde = B.vista(os.path.dirname(real))
        fila = f"{ref} {_corto(e['nombre'], 60)} · en {_corto(donde, 40)}"
        if tipo == "archivo":
            fila += " · " + _tam(e["bytes"])
        if trozo:
            fila += " · «" + _corto(trozo, 70) + "»"
        filas.append(fila[:200])
    claves = list(refs)[1:]

    def cabeza(k):
        return (f"buscar en {ref_raiz} {_m(raiz.vista)} (ok) · {n} encontrados; miré {vistos} elementos"
                + (f" (corte: {motivo_corte})" if corte else "") + (f"; ves {claves[0]} a {claves[k - 1]}" if k else ""))

    def notas(k):
        out = []
        if n > k:
            out.append(f"(+{n - k} más: busca con más detalle, por ejemplo con «tipo» o «nombre»)")
        out.append("(lo oculto, las claves y los documentos por dentro no se miran)")
        return out

    o, k = _filas_que_caben(cabeza, filas, f"búsqueda en {_m(raiz.vista)}", notas, ctx)
    texto = _t("r_buscar", idioma, n=n, vista=raiz.vista)
    if corte:
        texto += " " + _t("r_buscar_corte", idioma, motivo=motivo_corte)
    return B.resultado("hecho", texto, o, refs={r: refs[r] for r in [ref_raiz] + claves[:k]}, comprobado=corte is None)


def un_resultado(real: str, ctx, idioma: str) -> dict:
    """(A.1) El resultado de archivos.buscar con UNA sola coincidencia, con la misma forma que `_buscar` (obs
    «buscar en … (ok) · 1 encontrados …», fila con su referencia, `refs`), sin recorrer nada. `real` es la ruta real de
    algo que ya se sabe que existe (lo ha comprobado quien llama); solo se mira si es carpeta o archivo. (Ronda 2) Ni
    tamaño ni fecha: es una carpeta para la que aún no hay permiso de mirar, y de dentro solo sale el nombre que
    escribió la persona y dónde está (la tarjeta saldrá al usarlo)."""
    idioma = idioma if idioma in B.IDIOMAS else "es"
    B._guardia(real)
    st = os.lstat(real)
    tipo = "carpeta" if stat.S_ISDIR(st.st_mode) else "archivo"
    padre = B.vista(os.path.dirname(real))
    ref = _ref_de(ctx, real, tipo)
    vista_ = B.vista(real)
    fila = f"{ref} {_corto(os.path.basename(real), 60)} · en {_corto(padre, 40)}"
    o = B.obs(f"buscar en {_m(padre)} (ok) · 1 encontrados", fila[:200], origen=f"búsqueda en {_m(padre)}", ctx=ctx)
    return B.resultado("hecho", _t("r_buscar", idioma, n=1, vista=padre), o, refs={ref: vista_}, comprobado=True)


def carpetas_a_cambiar(op: str, args: dict, ctx) -> list:
    """(B) Las carpetas REALES para las que `hacer(op, args)` sacaría hoy la tarjeta de carpeta («¿Dejas que el
    Asistente cambie…?» o la de mirar de esa misma carpeta). Sin pedir ni tocar nada: usa `B.resolver(…)` y, si da
    «necesita_permiso», toma `permiso["clave"]`. [] si no hace falta ninguna o no se puede saber. Nunca lanza.
    crear_carpeta, escribir → en · comprimir, descomprimir → donde va lo nuevo · renombrar, papelera → la carpeta de
    ref · mover → la carpeta de cada ref y `a` · copiar → `a` · ordenar y lo demás → []."""
    try:
        return _carpetas_a_cambiar(_op(op), args if isinstance(args, dict) else {}, ctx)
    except B.PruebaTocaOrdenador:
        raise
    except Exception:  # noqa: BLE001  (si no se puede saber: ninguna, y las tarjetas saldrán como hoy)
        return []


def _carpetas_a_cambiar(op, a, ctx):
    out = []

    def lista(v):
        return [x for x in v if isinstance(x, str) and x] if isinstance(v, list) else []

    def pide(entrada, para="escribir"):
        # (solo referencias, carpetas de siempre o rutas enteras: un texto suelto no es ningún sitio)
        if not isinstance(entrada, str) or not entrada or not (B.es_ref(entrada) or entrada in _CARPETAS.values()
                                                         or entrada.startswith(("/", "~"))):
            return
        r, fallo = B.resolver(entrada, para, ctx)
        if fallo is not None:
            perm = fallo.get("permiso")
            if fallo.get("estado") == "necesita_permiso" and isinstance(perm, dict) and perm.get("tipo") == "carpeta" \
                    and isinstance(perm.get("clave"), str) and perm["clave"] not in out:
                out.append(perm["clave"])
            return

    def real_de(ref):
        e = ctx.refs.ver(ref, ("c", "a")) if B.es_ref(ref) else None
        return e["valor"] if e and isinstance(e.get("valor"), str) else None

    def con_su_carpeta(ref):
        pide(_entrada(ref))                      # (si es una carpeta, la suya; si es un archivo, la de arriba)
        real = real_de(_entrada(ref))
        if real:
            pide(os.path.dirname(os.path.realpath(real)))     # (cambiar algo cambia la carpeta donde está)
    if op in ("crear_carpeta", "escribir"):
        pide(_entrada(a.get("en") or "practicas"))
    elif op == "comprimir":
        if a.get("en"):
            pide(_entrada(a["en"]))
        else:
            refs = lista(a.get("refs"))
            real = real_de(_entrada(refs[0])) if refs else None
            if real:
                pide(os.path.dirname(os.path.realpath(real)))
    elif op == "descomprimir":
        if a.get("en"):
            pide(_entrada(a["en"]))
        else:
            real = real_de(_entrada(a.get("ref") or ""))
            if real:
                pide(os.path.dirname(os.path.realpath(real)))
    elif op == "renombrar":
        con_su_carpeta(a.get("ref") or "")
    elif op == "papelera":
        for ref in lista(a.get("refs")):
            con_su_carpeta(ref)
    elif op == "mover":
        pide(_entrada(a.get("a") or ""))
        for ref in lista(a.get("refs")):
            con_su_carpeta(ref)
    elif op == "copiar":
        pide(_entrada(a.get("a") or ""))
    return out


def _firma(b):
    for firma, que in ((b"%PDF", "PDF"), (b"\x89PNG", "imagen PNG"), (b"\xff\xd8\xff", "imagen JPEG"),
                       (b"PK\x03\x04", "zip (o documento de oficina)"), (b"\x1f\x8b", "comprimido gzip"),
                       (b"\x7fELF", "programa"), (b"#!", "guion"), (b"MZ", "programa de Windows"),
                       (b"ID3", "audio MP3"), (b"\xfd7zXZ", "comprimido xz"), (b"7z\xbc\xaf", "comprimido 7z"),
                       (b"Rar!", "comprimido rar")):
        if b.startswith(firma):
            return que
    return ""


def _info(a, ctx, idioma):
    r = _res(_entrada(a["ref"]), "leer", ctx)
    ref = _ref_de(ctx, r.real, r.tipo, r.vista)
    filas = [f"{ref} {r.tipo} {_corto(r.nombre, 80)}", f"cambiado: {_fecha(r.mtime)}"]
    if r.tipo == "carpeta":
        lista, total = B.entradas(r, tope=20000)
        visibles = [e for e in lista if not e["vedado"] and e["tipo"] != "otro"]
        filas.append(f"dentro: {len(visibles)} elementos ({sum(e['tipo'] == 'carpeta' for e in visibles)} carpetas)"
                     + (f" y {total - len(visibles)} ocultos o claves sin enseñar" if total > len(visibles) else ""))
        try:
            filas.append(f"libre en ese disco: {_tam(_libre(r.real))}")
        except OSError:
            pass
    else:
        filas.append(f"tamaño: {_tam(r.bytes)}")
        cat = _categoria(r.nombre)
        filas.append(f"tipo por el nombre: {_nombre_cat(cat, 'es') if cat else 'sin tipo conocido'}")
        cabeza_b, _ = B.leer_bytes(r, 16)
        por_dentro = _firma(cabeza_b)
        if por_dentro:
            filas.append(f"por dentro: {por_dentro}")
            if por_dentro in ("programa", "programa de Windows") and cat not in ("instaladores", None):
                filas.append("ojo: el nombre dice otra cosa que lo de dentro")
    o = B.obs(f"info {ref} {_m(r.vista)} (ok) · {r.tipo}" + (f", {_tam(r.bytes)}" if r.tipo == "archivo" else ""),
              "\n".join(filas), origen=f"datos de {_m(r.vista)}", ctx=ctx)
    return B.resultado("hecho", _t("r_info", idioma, vista=r.vista), o, refs={ref: r.vista}, comprobado=True)


def _leer(a, ctx, idioma):
    r = _res(_entrada(a["ref"]), "leer", ctx)
    if r.tipo != "archivo":
        raise B.NoSePuede("no_es_archivo", vista=r.vista)
    ext = _ext(r.nombre)
    if ext in DOC_EXT:
        raise _no("es_documento", vista=r.vista, ext=ext)
    datos, total_b = B.leer_bytes(r, TOPE_LEER)
    if b"PRIVATE KEY-----" in datos or b"PRIVATE KEY BLOCK-----" in datos:
        raise _no("contenido_clave", vista=r.vista)
    texto, malo = _decodificar(datos, cortado=total_b > len(datos))
    if malo:
        raise _no("no_texto", vista=r.vista)
    ref = _ref_de(ctx, r.real, "archivo", r.vista)
    if not texto:
        return B.resultado("hecho", _t("r_leido_vacio", idioma, vista=r.vista),
                           B.obs(f"leer {ref} {_m(r.vista)} (ok) · vacío (0 letras)", ctx=ctx), refs={ref: r.vista},
                           comprobado=True)
    lineas = texto.split("\n")
    if lineas and lineas[-1] == "" and texto.endswith("\n"):
        lineas.pop()
    total = len(lineas)
    if a["desde"] > total:
        return B.resultado("hecho", _t("r_no_hay_mas", idioma, vista=r.vista, n=total),
                           f"leer {ref} {_m(r.vista)} (ok) · FIN: no hay más; tiene {total} líneas y pediste "
                           f"desde={a['desde']}.", refs={ref: r.vista}, comprobado=True)
    desde = a["desde"]
    resto = [x[:2000] for x in lineas[desde - 1:desde - 1 + 400]]
    cortado = total_b > len(datos)
    aviso = f" (solo miro los primeros {TOPE_LEER // 1024 ** 2} MB)" if cortado else ""

    def cabeza(k):
        return f"leer {ref} {_m(r.vista)} (ok) · líneas {desde} a {desde + max(k, 1) - 1} de {total}{aviso}"

    def notas(k):
        siguiente = desde + max(k, 1)
        return [f"SIGUE: leer {ref} desde={siguiente} (quedan {total - siguiente + 1} líneas)"] if siguiente <= total else []

    # cuántas líneas caben enteras (búsqueda por mitades: caben k → caben menos)
    bajo, alto = 0, len(resto)
    while bajo < alto:
        medio = (bajo + alto + 1) // 2
        datos_m = "\n".join(resto[:medio])
        o = B.obs(cabeza(medio), datos_m, origen=f"archivo {_m(r.vista)}", notas=notas(medio), ctx=ctx)
        if (B.MARCA + B.limpiar(datos_m) + B.MARCA) in o:
            bajo = medio
        else:
            alto = medio - 1
    k = bajo
    if k == 0:                         # una línea larguísima: se enseña su principio
        o = B.obs(cabeza(1) + " (la línea es muy larga: va cortada)", resto[0], origen=f"archivo {_m(r.vista)}",
                  notas=notas(1), ctx=ctx)
    else:
        o = B.obs(cabeza(k), "\n".join(resto[:k]), origen=f"archivo {_m(r.vista)}", notas=notas(k), ctx=ctx)
    hasta = desde + max(k, 1) - 1
    return B.resultado("hecho", _t("r_leido", idioma, vista=r.vista, desde=desde, hasta=hasta, total=total), o,
                       refs={ref: r.vista}, comprobado=True)


# ---------------------------------------------------------------- crear y cambiar texto

def _crear_carpeta(a, ctx, idioma):
    en = _carpeta(a["en"], "escribir", ctx)
    r = _hijo(en, a["nombre"], "escribir", ctx)
    if r.existe:
        if r.tipo == "carpeta":
            ref = _ref_de(ctx, r.real, "carpeta", r.vista)
            return B.resultado("ya_estaba", _t("r_carpeta_ya", idioma, vista=r.vista),
                               f"crear_carpeta (ya estaba) · {ref} {_m(r.vista)} ya existía", refs={ref: r.vista},
                               comprobado=True)
        raise _no("carpeta_ocupada", nombre=_corto(a["nombre"], 60))
    pasos = B.crear_carpeta(r, ctx)
    id_ = B.apuntar(ctx, "crear_carpeta", _t("ap_crear_carpeta", idioma, vista=r.vista), pasos)
    ok = os.path.isdir(r.real) and not os.path.islink(r.real)
    ref = _ref_de(ctx, r.real, "carpeta", r.vista)
    return B.resultado("hecho", _t("r_carpeta", idioma, vista=r.vista),
                       B.obs(f"crear_carpeta (ok) · {ref} {_m(r.vista)}",
                             notas=(f"COMPROBADO: la carpeta está. Se deshace con {id_}.",), ctx=ctx),
                       refs={ref: r.vista}, comprobado=ok, deshacer=id_)


def _releer_igual(r_vista_real, contenido, ctx):
    """¿Lo que hay ahora en el archivo es exactamente `contenido`? (se vuelve a leer por resolver)."""
    r, fallo = B.resolver(r_vista_real, "leer", ctx)
    if fallo:
        return False
    try:
        datos, total = B.leer_bytes(r, len(contenido) + 1)
    except B.NoSePuede:
        return False
    return total == len(contenido) and hashlib.sha256(datos).digest() == hashlib.sha256(contenido).digest()


def _escribir(a, ctx, idioma):
    en = _carpeta(a["en"], "escribir", ctx)
    r = _hijo(en, a["nombre"], "escribir", ctx)
    datos = a["texto"].encode("utf-8")
    if r.existe:
        if r.tipo != "archivo":
            raise B.NoSePuede("no_es_archivo", vista=r.vista)
        if not a["pisar"]:
            return B.resultado("no_puedo", B.t("ya_existe", idioma, vista=r.vista),
                               f"escribir (rechazado) · {_m(r.vista)} ya existe; no se ha hecho nada. SIGUE: otro nombre, "
                               "o «pisar»: true si el alumno quiere cambiarlo entero (se guarda copia).")
        if r.bytes == len(datos) and _releer_igual(r.real, datos, ctx):
            ref = _ref_de(ctx, r.real, "archivo", r.vista)      # (lo mismo otra vez: ni se pisa ni se guarda otra copia)
            return B.resultado("ya_estaba", _t("r_igual", idioma),
                               f"escribir (ya estaba) · {ref} {_m(r.vista)} ya tiene exactamente ese texto; no se ha "
                               "cambiado nada.", refs={ref: r.vista}, comprobado=True)
        try:
            pasos = B.escribir_archivo(r, datos, ctx, pisar=True)
        except B.NoSePuede as e:
            if e.clave == "copia_grande":             # sin copia no se pisa nunca: no es cosa de una tarjeta
                raise B.NoSePuede("copia_grande", estado="no_puedo", **e.datos) from e
            raise
        texto_r = _t("r_pisado", idioma, vista=r.vista)
    else:
        pasos = B.escribir_archivo(r, datos, ctx)
        texto_r = _t("r_escrito", idioma, vista=r.vista)
    id_ = B.apuntar(ctx, "escribir", _t("ap_cambiar" if r.existe else "ap_crear", idioma, vista=r.vista), pasos)
    ok = _releer_igual(r.real, datos, ctx)
    ref = _ref_de(ctx, r.real, "archivo", r.vista)
    return B.resultado("hecho", texto_r, B.obs(f"escribir (ok) · {ref} {_m(r.vista)}, {_tam(len(datos))}",
                                               notas=(f"COMPROBADO: releído, es lo escrito. Se deshace con {id_}." if ok
                                                      else "SIN COMPROBAR: al releerlo no coincide.",), ctx=ctx),
                       refs={ref: r.vista}, comprobado=ok, deshacer=id_)


def _texto_para_cambiar(a, ctx):
    r = _res(_entrada(a["ref"]), "escribir", ctx)
    if r.tipo != "archivo":
        raise B.NoSePuede("no_es_archivo", vista=r.vista)
    e = _ext(r.nombre)
    if e and e.rsplit(".", 1)[-1] not in TEXTO_EXT:
        raise _no("ext_no", ext="." + e)
    if r.bytes > TOPE_EDITAR:
        raise _no("muy_grande", vista=r.vista, mb=_mb(r.bytes), tope=TOPE_EDITAR // 1024 ** 2)
    datos, total = B.leer_bytes(r, TOPE_EDITAR + 1)
    if total > TOPE_EDITAR:
        raise _no("muy_grande", vista=r.vista, mb=_mb(total), tope=TOPE_EDITAR // 1024 ** 2)
    if b"PRIVATE KEY-----" in datos:
        raise _no("contenido_clave", vista=r.vista)
    bom = datos.startswith(b"\xef\xbb\xbf")
    try:
        texto = (datos[3:] if bom else datos).decode("utf-8")
    except UnicodeDecodeError as x:
        raise _no("no_utf8", vista=r.vista) from x
    if "\x00" in texto:
        raise _no("no_utf8", vista=r.vista)
    return r, texto, bom


def _guardar_cambio(op, r, nuevo, bom, ctx, idioma, texto_ok, apunte):
    datos = (b"\xef\xbb\xbf" if bom else b"") + nuevo.encode("utf-8")
    pasos = B.escribir_archivo(r, datos, ctx, pisar=True)
    id_ = B.apuntar(ctx, op, apunte, pasos)
    ok = _releer_igual(r.real, datos, ctx)
    ref = _ref_de(ctx, r.real, "archivo", r.vista)
    return B.resultado("hecho", texto_ok, B.obs(f"{op} (ok) · {ref} {_m(r.vista)}, ahora {_tam(len(datos))}",
                                                notas=(f"COMPROBADO: releído. Hay copia de antes; se deshace con {id_}." if ok
                                                       else "SIN COMPROBAR: al releerlo no coincide.",), ctx=ctx),
                       refs={ref: r.vista}, comprobado=ok, deshacer=id_)


def _anadir(a, ctx, idioma):
    r, texto, bom = _texto_para_cambiar(a, ctx)
    nuevo_trozo = a["texto"]
    if not nuevo_trozo:
        return B.resultado("ya_estaba", _t("r_igual", idioma), "añadir (ya estaba) · texto vacío: nada que añadir")
    sep = "\n" if texto and not texto.endswith("\n") else ""
    if len((texto + sep + nuevo_trozo).encode("utf-8")) > TOPE_EDITAR:
        raise _no("muy_grande", vista=r.vista, mb=_mb(len(texto) + len(nuevo_trozo)), tope=TOPE_EDITAR // 1024 ** 2)
    return _guardar_cambio("añadir", r, texto + sep + nuevo_trozo, bom, ctx, idioma,
                           _t("r_anadido", idioma, vista=r.vista), _t("ap_anadir", idioma, vista=r.vista))


def _cambiar_texto(a, ctx, idioma):
    r, texto, bom = _texto_para_cambiar(a, ctx)
    veces = texto.count(a["buscar"])
    if veces == 0:
        return B.resultado("no_puedo", _t("sin_texto", idioma, vista=r.vista),
                           f"cambiar_texto (rechazado) · ese texto no sale en {_m(r.vista)}; no se ha cambiado nada. "
                           "SIGUE: léelo antes y copia el trozo exacto.")
    if veces > 1 and not a["todas"]:
        return B.resultado("no_puedo", _t("varias_veces", idioma, n=veces, vista=r.vista),
                           f"cambiar_texto (rechazado) · ese texto sale {veces} veces en {_m(r.vista)}; no se ha cambiado "
                           "nada. SIGUE: pon más texto alrededor, o «todas»: true si son todas.")
    nuevo = texto.replace(a["buscar"], a["poner"]) if a["todas"] else texto.replace(a["buscar"], a["poner"], 1)
    if len(nuevo.encode("utf-8")) > TOPE_EDITAR:
        raise _no("muy_grande", vista=r.vista, mb=_mb(len(nuevo.encode("utf-8"))), tope=TOPE_EDITAR // 1024 ** 2)
    return _guardar_cambio("cambiar_texto", r, nuevo, bom, ctx, idioma, _t("r_cambiado", idioma, vista=r.vista, n=veces),
                           _t("ap_cambiar", idioma, vista=r.vista))


# ---------------------------------------------------------------- renombrar, mover, copiar

def _renombrar(a, ctx, idioma):
    r = _res(_entrada(a["ref"]), "escribir", ctx)
    if not r.existe:
        raise B.NoSePuede("no_existe", vista=r.vista)
    padre = _padre_para_cambiar(r, ctx)
    nombre = a["nombre"]
    if r.tipo == "archivo":
        _, ext_v = _partir(r.nombre)
        _, ext_n = _partir(nombre)
        if ext_v and not ext_n:
            nombre += ext_v                            # «renombra a práctica3» no le quita el «.pdf»
    if nombre == r.nombre:
        return B.resultado("ya_estaba", _t("r_igual", idioma), f"renombrar (ya estaba) · ya se llamaba {nombre}")
    nuevo = _hijo(padre, nombre, "escribir", ctx)
    if nuevo.existe or os.path.lexists(nuevo.real):
        if nombre.casefold() != r.nombre.casefold() or nuevo.real != r.real:
            raise B.NoSePuede("ya_existe", vista=nuevo.vista)
    pasos = B.mover(r, nuevo, ctx)
    id_ = B.apuntar(ctx, "renombrar", _t("ap_renombrar", idioma, vista=r.vista, nombre=nombre), pasos)
    ok = os.path.lexists(nuevo.real) and not os.path.lexists(r.real)
    ref = _ref_de(ctx, nuevo.real, r.tipo, nuevo.vista)
    return B.resultado("hecho", _t("r_renombrado", idioma, vista=nuevo.vista),
                       B.obs(f"renombrar (ok) · {ref} {_m(nuevo.vista)}",
                             notas=(f"COMPROBADO: ya se llama así. Se deshace con {id_}." if ok else "SIN COMPROBAR",),
                             ctx=ctx), refs={ref: nuevo.vista}, comprobado=ok, deshacer=id_)


def _fuentes(a, para, ctx, cambiar):
    """Las Rutas de «refs» (todas comprobadas ANTES de cambiar nada). `cambiar`: también hace falta permiso en su carpeta."""
    out = []
    for ref in a["refs"]:
        r = _res(_entrada(ref), para, ctx)
        if not r.existe:
            raise B.NoSePuede("no_existe", vista=r.vista)
        if cambiar:
            _padre_para_cambiar(r, ctx)
        out.append(r)
    return out


def _quitar(r, ctx, sin_papelera_vale):
    """Quita algo: a la papelera; si su unidad no tiene, para siempre SOLO si el alumno lo ha confirmado."""
    if B.hay_papelera(r):
        return B.a_papelera(r, ctx), "papelera"
    if not sin_papelera_vale:
        raise B.NoSePuede("sin_papelera", estado="necesita_alumno", vista=r.vista)
    return B.borrar_sin_papelera(r, ctx), "borrado"


def _tarjeta_roja(op, clave_txt, rutas, idioma, extra):
    cosas = [[x.real, x.dev, x.ino, x.mtime, x.bytes] for x in rutas] + [extra]
    clave = _clave(op, cosas)
    vistas = [x.vista for x in rutas]
    texto = _t(clave_txt, idioma, lista=_lista_vistas(vistas, idioma))
    return clave, {"tipo": "rojo", "nivel": 2, "clave": clave, "texto": texto, "lista": vistas,
                   "pierde": _t("pierde_siempre", idioma), "opciones": ["si", "no"]}


def _mover_copiar(op, a, ctx, idioma):
    mover = op == "mover"
    destino = _carpeta(a["a"], "escribir", ctx)
    fuentes = _fuentes(a, "escribir" if mover else "leer", ctx, cambiar=mover)
    plan, reservados, ya, otro_nombre, ultimo_otro = [], set(), 0, 0, ""
    for f in fuentes:
        if f.tipo == "carpeta" and _dentro(destino.real, f.real):
            raise _no("dentro_de_si", vista=f.vista)
        pedido = a.get("nombre")                     # (I.3) el nombre que tendrá (solo con una sola cosa)
        if mover and f.padre == destino.real and (not pedido or pedido == f.nombre):
            ya += 1
            continue
        if pedido:
            nuevo, fallo = B.hijo(destino, pedido, "escribir", ctx)
            if fallo:
                raise _Corta(fallo)
            if nuevo.existe or os.path.lexists(nuevo.real):
                raise B.NoSePuede("ya_existe", vista=nuevo.vista)   # (lo ha pedido con ese nombre: no se cambia solo)
            nombre = pedido
        else:
            nuevo, nombre = _nombre_libre(destino, f.nombre, f.tipo == "carpeta", ctx, reservados)
            otro_nombre += nombre != f.nombre
            if nombre != f.nombre:
                ultimo_otro = nombre
        otro_disco = mover and not _mismo_disco(f, destino)
        arbol, saltados, bytes_ = [], {}, f.bytes
        if f.tipo == "carpeta" and (not mover or otro_disco):
            arbol, saltados = _arbol(f, ctx)
            if mover and saltados:
                raise _no("con_saltados", vista=f.vista)
            bytes_ = sum(x[2].bytes for x in arbol if x[0] == "archivo")
        plan.append({"de": f, "a": nuevo, "arbol": arbol, "saltados": saltados, "otro_disco": otro_disco, "bytes": bytes_})
    if not plan:
        return B.resultado("ya_estaba", _t("r_igual", idioma), f"{op} (ya estaba) · ya estaban en {_m(destino.vista)}")
    if sum(len(p["arbol"]) or 1 for p in plan) > TOPE_ARBOL:
        raise _no("demasiados", n=sum(len(p["arbol"]) or 1 for p in plan), tope=TOPE_ARBOL)
    copia = sum(p["bytes"] for p in plan if not mover or p["otro_disco"])
    if copia:
        _espacio(destino, copia)
    # mover a otro disco desde una unidad sin papelera: el original se perdería -> tarjeta roja
    sin_pap = [p["de"] for p in plan if p["otro_disco"] and not B.hay_papelera(p["de"])]
    if sin_pap:
        clave, tarjeta = _tarjeta_roja(op, "rojo_mover", sin_pap, idioma, [destino.real])
        if not _confirmado(ctx, clave):
            return B.resultado("necesita_permiso", tarjeta["texto"],
                               f"{op} (pide-permiso) · {len(sin_pap)} están en una unidad sin papelera: el original se "
                               "perdería. Tarjeta roja para el alumno; no se ha hecho nada.", permiso=tarjeta)
    pasos, hechos, refs, error = [], 0, {}, None
    try:
        for p in plan:
            if ctx.parar():
                raise B.NoSePuede("parado", estado="fallo")
            f, nuevo = p["de"], p["a"]
            if mover and not p["otro_disco"]:
                pasos += B.mover(f, nuevo, ctx)
            elif f.tipo == "archivo":
                pasos += B.copiar_archivo(f, nuevo, ctx)
                if mover:
                    pasos += _quitar(f, ctx, True)[0]
            else:
                _copiar_arbol(nuevo, p["arbol"], ctx, pasos)
                if mover:
                    pasos += _quitar(f, ctx, True)[0]
            hechos += 1
            refs[_ref_de(ctx, nuevo.real, f.tipo, nuevo.vista)] = nuevo.vista
    except B.NoSePuede as e:
        error = e
    if error is not None:
        return _final_a_medias(op, ctx, idioma, pasos, _t("ap_" + op, idioma, lista=_lista_vistas(
            [p["de"].vista for p in plan[:hechos + 1]], idioma), destino=destino.vista),
                               hechos, len(plan), error)
    pedido = a.get("nombre")
    lista_ap = _lista_vistas([p["de"].vista for p in plan], idioma)
    apunte = (_t(f"ap_{op}_nombre", idioma, lista=lista_ap, destino=destino.vista, nombre=pedido) if pedido
              else _t("ap_" + op, idioma, lista=lista_ap, destino=destino.vista))
    id_ = B.apuntar(ctx, op, apunte, pasos)
    bien = all(os.path.lexists(p["a"].real) and (not mover or not os.path.lexists(p["de"].real)) for p in plan)
    n = len(plan)
    cosas = _cuantas_cosas([p["de"].tipo for p in plan], idioma)
    if pedido:
        texto = _t("r_movido_como" if mover else "r_copiado_como", idioma, n=cosas, destino=destino.vista, nombre=pedido)
    else:
        texto = _t("r_movidos" if mover else "r_copiados", idioma, n=cosas, destino=destino.vista)
    if otro_nombre == 1 and n == 1:
        texto += " " + _t("r_otro_nombre_1", idioma, nombre=ultimo_otro)
    elif otro_nombre:
        texto += " " + _t("r_otro_nombre", idioma, n=otro_nombre)
    saltados = {}
    for p in plan:
        for k, v in p["saltados"].items():
            saltados[k] = saltados.get(k, 0) + v
    if saltados:
        texto += " " + _saltados_texto(saltados, idioma)
    texto += " " + _t("r_deshacer", idioma)
    filas = [f"{r} {_corto(os.path.basename(v), 70)}" for r, v in refs.items()]
    notas = [f"COMPROBADO: {'están en su sitio' if bien else 'algo no está donde debe'}"
             + (f"; {otro_nombre} con otro nombre para no pisar" if otro_nombre else "") + f". Se deshace con {id_}."]
    if ya:
        notas.append(f"({ya} ya estaban ahí)")
    if saltados:
        notas.append(f"({sum(saltados.values())} sin copiar: ocultos, accesos directos o claves)")
    o, _ = _filas_que_caben(lambda k: f"{op} (ok) · {n} a {_m(destino.vista)}", filas, f"lo que hay ahora en {_m(destino.vista)}",
                            lambda k: notas, ctx)
    return B.resultado("hecho", texto, o, refs=refs, comprobado=bien, deshacer=id_)


def _copiar_arbol(nuevo, arbol, ctx, pasos):
    """Copia una carpeta (ya recorrida con _arbol) a `nuevo`. Para deshacer se apunta su carpeta de arriba, lo primero
    (si se corta a medias, lo copiado se puede deshacer igual), y (I.1) al acabar, aunque sea a medias, la huella de lo
    que ha quedado dentro: al deshacer, esa carpeta solo se quita si dentro sigue EXACTAMENTE eso."""
    arriba = B.crear_carpeta(nuevo, ctx)
    pasos += arriba
    try:
        raiz = _res_dentro(nuevo.real, "escribir", ctx)
        mapa = {"": raiz}
        for tipo, rel, r in arbol:
            if ctx.parar():
                raise B.NoSePuede("parado", estado="fallo")
            padre = mapa.get(os.path.dirname(rel))
            if padre is None:
                continue
            destino = _hijo_dentro(padre, os.path.basename(rel), "escribir", ctx)
            if tipo == "carpeta":
                B.crear_carpeta(destino, ctx)
                mapa[rel] = _res_dentro(destino.real, "escribir", ctx)
            else:
                B.copiar_archivo(r, destino, ctx)
    finally:
        h = B.huella_arbol(nuevo.real)
        if h:
            arriba[0]["arbol"] = h


def _mover(a, ctx, idioma):
    return _mover_copiar("mover", a, ctx, idioma)


def _copiar(a, ctx, idioma):
    return _mover_copiar("copiar", a, ctx, idioma)


# ---------------------------------------------------------------- papelera

def _papelera(a, ctx, idioma):
    fuentes = _fuentes(a, "escribir", ctx, cambiar=True)
    for f in fuentes:
        if f.tipo == "carpeta" and B.contiene_app(f.real):
            raise B.NoSePuede("app")
    sin_pap = [f for f in fuentes if not B.hay_papelera(f)]
    vale_sin = False
    if sin_pap:
        clave, tarjeta = _tarjeta_roja("papelera", "rojo_papelera", sin_pap, idioma, [])
        if not _confirmado(ctx, clave):
            return B.resultado("necesita_permiso", tarjeta["texto"],
                               f"papelera (pide-permiso) · {len(sin_pap)} están en una unidad sin papelera: se perderían "
                               "para siempre. Tarjeta roja para el alumno; no se ha hecho nada.", permiso=tarjeta)
        vale_sin = True
    pasos, hechos, borrados, error = [], 0, 0, None
    try:
        for f in fuentes:
            if ctx.parar():
                raise B.NoSePuede("parado", estado="fallo")
            p, como = _quitar(f, ctx, vale_sin)
            pasos += p
            hechos += 1
            borrados += como == "borrado"
    except B.NoSePuede as e:
        error = e
    if error is not None:
        return _final_a_medias("papelera", ctx, idioma, pasos, _t("ap_papelera", idioma, lista=_lista_vistas(
            [f.vista for f in fuentes[:hechos]], idioma)), hechos, len(fuentes), error)
    id_ = B.apuntar(ctx, "papelera", _t("ap_papelera", idioma, lista=_lista_vistas([f.vista for f in fuentes], idioma)),
                    pasos)
    bien = not any(os.path.lexists(f.real) for f in fuentes)
    texto = _t("r_papelera", idioma, n=hechos - borrados) if hechos - borrados else ""
    if borrados:
        texto = (texto + " " if texto else "") + _t("r_borrados", idioma, n=borrados)
    if id_:
        texto += " " + _t("r_deshacer", idioma)
    obs = B.obs(f"papelera (ok) · {hechos - borrados} a la papelera" + (f", {borrados} borrados para siempre" if borrados else ""),
                "\n".join(f.vista for f in fuentes), origen="lo quitado",
                notas=(f"COMPROBADO: ya no están en su sitio." + (f" Se deshace con {id_}." if id_ else ""),), ctx=ctx)
    return B.resultado("hecho", texto, obs, comprobado=bien, deshacer=id_)


# ---------------------------------------------------------------- ordenar

def _plan_ordenar(carpeta, a, ctx, idioma):
    lista, _ = B.entradas(carpeta, tope=20000)
    por_nombre = {e["nombre"]: e for e in lista}
    sueltos = sorted((e for e in lista if e["tipo"] == "archivo" and not e["vedado"]), key=lambda e: e["nombre"].casefold())
    plan, ocupados, sin_sitio = [], {}, 0
    for e in sueltos:
        if a["por"] == "tipo":
            dest = _nombre_cat(_categoria(e["nombre"]), idioma)
        elif a["por"] == "fecha":
            dest = datetime.fromtimestamp(e["mtime"]).strftime("%Y-%m")
        else:
            dest = _regla_de(e["nombre"], a["reglas"])
            if dest is None:
                continue
        if dest == e["nombre"]:
            continue
        hay = por_nombre.get(dest)
        if hay is not None and (hay["tipo"] != "carpeta" or hay["vedado"]):
            sin_sitio += 1
            continue
        if dest not in ocupados:
            ocupados[dest] = set()
            if hay is not None:
                sub, fallo = B.hijo(carpeta, dest, "escribir", ctx)
                if fallo:
                    if fallo["estado"] == "necesita_permiso":
                        raise _Corta(fallo)
                    sin_sitio += 1
                    continue
                dentro, _ = B.entradas(sub, tope=20000)
                ocupados[dest] = {x["nombre"] for x in dentro}
        base, ext = _partir(e["nombre"])
        final = e["nombre"]
        i = 1
        while final in ocupados[dest]:
            i += 1
            if i > 99:
                break
            final = f"{base} ({i}){ext}"
        if final in ocupados[dest] or B.nombre_valido(final):
            sin_sitio += 1
            continue
        ocupados[dest].add(final)
        plan.append({"nombre": e["nombre"], "bytes": e["bytes"], "mtime": e["mtime"], "carpeta": dest, "final": final,
                     "nueva": hay is None})
    quedan = max(0, len(plan) - TOPE_TANDA)
    return plan[:TOPE_TANDA], quedan, sin_sitio


def _ordenar(a, ctx, idioma):
    carpeta = _carpeta(a["ref"], "escribir", ctx)
    plan, quedan, sin_sitio = _plan_ordenar(carpeta, a, ctx, idioma)
    ref_c = _ref_de(ctx, carpeta.real, "carpeta", carpeta.vista)
    if not plan:
        return B.resultado("ya_estaba", _t("r_plan_nada", idioma, vista=carpeta.vista),
                           f"ordenar {ref_c} {_m(carpeta.vista)} (ya estaba) · no hay archivos sueltos que ordenar así",
                           refs={ref_c: carpeta.vista}, comprobado=True)
    carpetas = sorted({p["carpeta"] for p in plan})
    clave = _clave("ordenar", [carpeta.real, carpeta.dev, carpeta.ino, a.get("por"), a.get("reglas"),
                               [[p["nombre"], p["bytes"], p["mtime"], p["carpeta"], p["final"]] for p in plan]])
    if not _confirmado(ctx, clave):
        lista = [{"de": B.vista(os.path.join(carpeta.real, p["nombre"])),
                  "a": B.vista(os.path.join(carpeta.real, p["carpeta"], p["final"]))} for p in plan]
        texto = _t("r_plan", idioma, vista=carpeta.vista, n=len(plan), m=len(carpetas))
        if quedan:
            texto += " " + _t("r_plan_mas", idioma, n=quedan, tope=TOPE_TANDA)
        cuenta = {}
        for p in plan:
            cuenta[p["carpeta"]] = cuenta.get(p["carpeta"], 0) + 1
        tarjeta = {"tipo": "plan", "nivel": 1, "clave": clave, "texto": texto, "lista": lista,
                   "carpetas_nuevas": [c for c in carpetas if any(p["nueva"] for p in plan if p["carpeta"] == c)],
                   "cuantos": cuenta, "pierde": "", "opciones": ["si", "no"]}
        resumen = ", ".join(f"{k} {v}" for k, v in sorted(cuenta.items(), key=lambda x: -x[1])[:6])
        return B.resultado("necesita_permiso", texto,
                           B.obs(f"ordenar {ref_c} {_m(carpeta.vista)} (pide-permiso) · plan: {len(plan)} archivos a "
                                 f"{len(carpetas)} carpetas", resumen, origen="carpetas del plan",
                                 notas=("El programa enseña el plan al alumno; no se ha movido nada.",), ctx=ctx),
                           refs={ref_c: carpeta.vista}, permiso=tarjeta)
    # confirmado: se hace ESE plan (si la carpeta hubiera cambiado, la clave no coincidiría y se habría vuelto a pedir)
    pasos, hechos, error, rutas_c = [], 0, None, {}
    try:
        for nombre_c in carpetas:
            sub = _hijo_dentro(carpeta, nombre_c, "escribir", ctx)
            if not sub.existe:
                pasos += B.crear_carpeta(sub, ctx)
                sub = _hijo_dentro(carpeta, nombre_c, "escribir", ctx)
            if sub.tipo != "carpeta":
                raise _no("carpeta_ocupada", nombre=nombre_c)
            rutas_c[nombre_c] = sub
        for p in plan:
            if ctx.parar():
                raise B.NoSePuede("parado", estado="fallo")
            src = _hijo_dentro(carpeta, p["nombre"], "escribir", ctx)
            dst = _hijo_dentro(rutas_c[p["carpeta"]], p["final"], "escribir", ctx)
            if dst.existe:
                raise B.NoSePuede("ya_existe", vista=dst.vista)
            pasos += B.mover(src, dst, ctx)
            hechos += 1
    except B.NoSePuede as e:
        error = e
    apunte = _t("ap_ordenar", idioma, vista=carpeta.vista, como=_t("por_" + a["por"], idioma))
    if error is not None:
        return _final_a_medias("ordenar", ctx, idioma, pasos, apunte, hechos, len(plan), error)
    id_ = B.apuntar(ctx, "ordenar", apunte, pasos)
    bien = all(os.path.lexists(os.path.join(carpeta.real, p["carpeta"], p["final"]))
               and not os.path.lexists(os.path.join(carpeta.real, p["nombre"])) for p in plan)
    refs = {ref_c: carpeta.vista}
    filas = []
    for c in carpetas:
        r = _ref_de(ctx, rutas_c[c].real, "carpeta", rutas_c[c].vista)
        refs[r] = rutas_c[c].vista
        filas.append(f"{r} carpeta {c} · {sum(1 for p in plan if p['carpeta'] == c)} movidos")
    notas = [f"COMPROBADO: {hechos} de {len(plan)} en su carpeta" + ("" if bien else "; algo no cuadra")
             + f". Se deshace con {id_}."]
    if quedan:
        notas.append(f"(quedan {quedan}: vuelve a ordenar)")
    o, k = _filas_que_caben(lambda k: f"ordenar {ref_c} {_m(carpeta.vista)} (ok) · {hechos} archivos en {len(carpetas)} carpetas",
                            filas, f"carpetas de {_m(carpeta.vista)}", lambda k: notas, ctx)
    texto = _t("r_ordenado", idioma, vista=carpeta.vista, n=hechos, m=len(carpetas)) + " " + _t("r_deshacer", idioma)
    if quedan:
        texto += " " + _t("r_plan_mas", idioma, n=quedan, tope=TOPE_TANDA)
    return B.resultado("hecho", texto, o, refs=refs, comprobado=bien, deshacer=id_)


# ---------------------------------------------------------------- comprimir

def _comprimir(a, ctx, idioma):
    fuentes = _fuentes(a, "leer", ctx, cambiar=False)
    en = _carpeta(a["en"], "escribir", ctx) if a.get("en") else _res(fuentes[0].padre, "escribir", ctx)
    ext = FORMATOS[a["formato"]]
    nombre = a.get("nombre") or (fuentes[0].nombre if len(fuentes) == 1 else "comprimido")
    if not nombre.lower().endswith(ext):
        base, e = _partir(nombre)
        nombre = (base if e.lower() in (".zip", ".tar.gz", ".tar.xz", ".tgz") else nombre) + ext
    nuevo, nombre_final = _nombre_libre(en, nombre, False, ctx, set())
    # lo que entra: archivos sueltos y carpetas enteras (sin ocultos, claves ni enlaces)
    entradas, saltados, usados = [], {}, set()
    for f in fuentes:
        base, e2 = _partir(f.nombre, f.tipo == "carpeta")
        top, i = f.nombre, 1
        while top in usados:
            i += 1
            top = f"{base} ({i}){e2}"
        usados.add(top)
        if f.tipo == "carpeta":
            entradas.append(("carpeta", top, f))
            arbol, salt = _arbol(f, ctx)
            for k, v in salt.items():
                saltados[k] = saltados.get(k, 0) + v
            entradas += [(t_, top + "/" + rel, r) for t_, rel, r in arbol]
        else:
            entradas.append(("archivo", top, f))
    archivos = [x for x in entradas if x[0] == "archivo"]
    if not archivos and not any(x[0] == "carpeta" for x in entradas):
        raise _no("nada_que_comprimir")
    if len(entradas) > TOPE_ARBOL:
        raise _no("demasiados", n=len(entradas), tope=TOPE_ARBOL)
    _espacio(en, sum(x[2].bytes for x in archivos))

    def rellenar(f):
        if a["formato"] == "zip":
            with zipfile.ZipFile(f, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
                for tipo, nombre_a, r in entradas:
                    fecha = time.localtime(max(r.mtime, 315532800))[:6]
                    if tipo == "carpeta":
                        zi = zipfile.ZipInfo(nombre_a + "/", fecha)
                        zi.external_attr = (0o40755 << 16) | 0x10
                        z.writestr(zi, b"")
                        continue
                    zi = zipfile.ZipInfo(nombre_a, fecha)
                    zi.compress_type = zipfile.ZIP_DEFLATED
                    zi.external_attr = 0o100644 << 16
                    src, st = _abrir_leer(r)
                    with src, z.open(zi, "w", force_zip64=st.st_size > 2 ** 31 - 2 ** 20) as w:
                        _copiar_flujo(src, w, ctx)
        else:
            modo = "w:gz" if a["formato"] == "tar.gz" else "w:xz"
            with tarfile.open(fileobj=f, mode=modo) as tar:
                for tipo, nombre_a, r in entradas:
                    ti = tarfile.TarInfo(nombre_a)
                    ti.mtime = int(r.mtime)
                    ti.uid = ti.gid = 0
                    ti.uname = ti.gname = ""           # (sin el nombre de usuario del alumno dentro)
                    if tipo == "carpeta":
                        ti.type, ti.mode = tarfile.DIRTYPE, 0o755
                        tar.addfile(ti)
                        continue
                    src, st = _abrir_leer(r)
                    with src:
                        ti.size, ti.mode = st.st_size, 0o644
                        tar.addfile(ti, _ConParar(src, ctx, st.st_size))

    paso = _crear_con(nuevo, rellenar)
    id_ = B.apuntar(ctx, "comprimir", _t("ap_comprimir", idioma, vista=nuevo.vista), [paso])
    # comprobar: se vuelve a abrir y se cuentan los archivos de dentro
    n_dentro = _contar_comprimido(nuevo.real, a["formato"], ctx)
    bien = n_dentro == len(archivos)
    ref = _ref_de(ctx, nuevo.real, "archivo", nuevo.vista)
    texto = _t("r_comprimido", idioma, vista=nuevo.vista, n=len(archivos))
    if saltados:
        texto += " " + _saltados_texto(saltados, idioma)
    texto += " " + _t("r_deshacer", idioma)
    notas = [f"COMPROBADO: reabierto, lleva {n_dentro} archivos de {len(archivos)}. Se deshace con {id_}."]
    if saltados:
        notas.append(f"({sum(saltados.values())} sin meter: ocultos, accesos directos o claves)")
    return B.resultado("hecho", texto, B.obs(f"comprimir (ok) · {ref} {_m(nuevo.vista)}, {_tam(paso['bytes'])}",
                                             notas=notas, ctx=ctx), refs={ref: nuevo.vista}, comprobado=bien,
                       deshacer=id_)


def _contar_comprimido(real, formato, ctx):
    """Cuántos archivos lleva el comprimido recién hecho (vuelto a abrir), o -1 si no se puede mirar."""
    r, fallo = B.resolver(real, "leer", ctx)
    if fallo:
        return -1
    try:
        f, _ = _abrir_leer(r)
        with f:
            if formato == "zip":
                with zipfile.ZipFile(f) as z:
                    return sum(1 for zi in z.infolist() if not zi.is_dir())
            with tarfile.open(fileobj=f, mode="r:*") as tar:
                return sum(1 for m in tar if m.isreg())
    except B.NoSePuede:
        return -1
    except Exception as x:  # noqa: BLE001
        if _es_roto(x):
            return -1
        raise


# ---------------------------------------------------------------- descomprimir

def _partes_seguras(nombre):
    """Las partes de un nombre de dentro de un comprimido, o (None, motivo) si no se saca: rutas absolutas, «..»,
    «\\», ocultos y nombres que no valen (claves, «-algo»…)."""
    if not isinstance(nombre, str) or not nombre or "\x00" in nombre or "\\" in nombre:
        return None, "m_raros"
    if nombre.startswith("/") or re.match(r"^[A-Za-z]:", nombre):
        return None, "m_raros"
    partes = [p for p in nombre.split("/") if p not in ("", ".")]
    if not partes or ".." in partes:
        return None, "m_raros"
    partes = [unicodedata.normalize("NFC", p) for p in partes]
    if any(p.startswith(".") for p in partes):
        return None, "m_ocultos"
    if any(B.nombre_valido(p) for p in partes):
        return None, "m_claves" if any(B.nombre_vedado(p) for p in partes) else "m_raros"
    return partes, None


# errores de un comprimido estropeado (o que miente): se dicen «está estropeado», nunca un fallo raro
_ROTO = (zipfile.BadZipFile, zipfile.LargeZipFile, tarfile.TarError, EOFError, ValueError, NotImplementedError,
         zlib.error, lzma.LZMAError, gzip.BadGzipFile, UnicodeDecodeError)


def _es_roto(x):
    return isinstance(x, _ROTO) or (isinstance(x, OSError) and x.errno is None)


def _indice(f, formato, ctx, vista):
    """(objeto abierto, entradas) de un comprimido, sin sacar nada. Cada entrada: nombre, carpeta, bytes, comprimido
    (None en tar), enlace, otro (dispositivos y demás), cifrado e info (lo que necesita el lector)."""
    entradas = []
    if formato == "zip":
        z = zipfile.ZipFile(f)
        infos = z.infolist()
        if len(infos) > SACAR_ENTRADAS:
            z.close()
            raise _no("bomba", vista=vista)
        for zi in infos:
            modo = (zi.external_attr >> 16) & 0o170000
            entradas.append({"nombre": zi.filename, "carpeta": zi.is_dir(), "bytes": zi.file_size,
                             "comprimido": zi.compress_size, "enlace": modo == stat.S_IFLNK,
                             "otro": modo not in (0, stat.S_IFREG, stat.S_IFDIR, stat.S_IFLNK),
                             "cifrado": bool(zi.flag_bits & 0x1), "info": zi})
        return z, entradas
    z = tarfile.open(fileobj=f, mode="r:*")
    total = 0
    try:
        while True:
            if ctx.parar():
                raise B.NoSePuede("parado", estado="fallo")
            m = z.next()
            if m is None:
                return z, entradas
            if len(entradas) >= SACAR_ENTRADAS:
                raise _no("bomba", vista=vista)
            bytes_ = m.size if m.isreg() else 0
            total += bytes_
            if total > TOPE_BYTES:
                raise _no("bomba", vista=vista)
            entradas.append({"nombre": m.name, "carpeta": m.isdir(), "bytes": bytes_, "comprimido": None,
                             "enlace": m.issym() or m.islnk(), "otro": not (m.isreg() or m.isdir() or m.issym() or m.islnk()),
                             "cifrado": False, "info": m})
    except BaseException:
        z.close()
        raise


def _lector(z, formato, e):
    """El flujo de lectura de una entrada del comprimido (o None si no tiene datos)."""
    if formato == "zip":
        return z.open(e["info"])
    return z.extractfile(e["info"])


def _descomprimir(a, ctx, idioma):
    r = _res(_entrada(a["ref"]), "leer", ctx)
    if r.tipo != "archivo":
        raise B.NoSePuede("no_es_archivo", vista=r.vista)
    formato, base = None, r.nombre
    for suf, fmt in _COMPRIMIDOS:
        if r.nombre.lower().endswith(suf) and len(r.nombre) > len(suf):
            formato, base = fmt, r.nombre[:-len(suf)]
            break
    if formato is None:
        raise _no("formato_no", vista=r.vista)
    en = _carpeta(a["en"], "escribir", ctx) if a.get("en") else _res(r.padre, "escribir", ctx)
    if B.nombre_valido(base):
        base = "descomprimido"
    f, _ = _abrir_leer(r)
    with f:
        try:
            z, entradas = _indice(f, formato, ctx, r.vista)
        except B.NoSePuede:
            raise
        except Exception as x:  # noqa: BLE001  (lo que no sea de un comprimido roto, sale tal cual)
            if _es_roto(x):
                raise _no("roto", vista=r.vista) from x
            raise
        try:
            return _sacar(z, formato, entradas, r, en, base, ctx, idioma)
        finally:
            z.close()


def _sacar(z, formato, entradas, r, en, base, ctx, idioma):
    # 1. topes contra bombas, ANTES de sacar nada (y luego se vuelven a contar mientras se escribe)
    total = sum(e["bytes"] for e in entradas if not e["carpeta"])
    for e in entradas:
        if e["comprimido"] is not None and e["bytes"] > SACAR_RELACION_DESDE \
                and e["bytes"] > SACAR_RELACION * max(1, e["comprimido"]):
            raise _no("bomba", vista=r.vista)
    if total > TOPE_BYTES or (total > SACAR_RELACION_DESDE and total > SACAR_RELACION * max(1, r.bytes)):
        raise _no("bomba", vista=r.vista)
    _espacio(en, total)
    # 2. qué se saca y qué no (nada de «..», absolutas, enlaces, dispositivos, cifrados, ocultos ni claves)
    saltados, sacar = {}, []
    for e in entradas:
        motivo = ("m_enlaces" if e["enlace"] else "m_otros" if e["otro"] else "m_cifrados" if e["cifrado"] else None)
        partes = None
        if motivo is None:
            partes, motivo = _partes_seguras(e["nombre"])
        if motivo:
            saltados[motivo] = saltados.get(motivo, 0) + 1
            continue
        sacar.append((partes, e))
    n_sacar = sum(1 for _, e in sacar if not e["carpeta"])
    # 3. siempre a una carpeta NUEVA (apuntada en el diario lo primero: si se corta, se deshace igual)
    raiz_nueva, _ = _nombre_libre(en, base, True, ctx, set())
    id_ = B.apuntar(ctx, "descomprimir", _t("ap_descomprimir", idioma, vista=r.vista, destino=raiz_nueva.vista),
                    B.crear_carpeta(raiz_nueva, ctx))
    carpetas = {(): _res_dentro(raiz_nueva.real, "escribir", ctx)}
    cuenta = [0, total]
    hechos, error = 0, None
    try:
        for partes, e in sacar:
            if ctx.parar():
                raise B.NoSePuede("parado", estado="fallo")
            padre, camino = carpetas[()], ()
            for p in (partes if e["carpeta"] else partes[:-1]):
                camino += (p,)
                if camino not in carpetas:
                    sub = _hijo_dentro(padre, p, "escribir", ctx)
                    if not sub.existe:
                        B.crear_carpeta(sub, ctx)
                        sub = _hijo_dentro(padre, p, "escribir", ctx)
                    if sub.tipo != "carpeta":
                        padre = None
                        break
                    carpetas[camino] = sub
                padre = carpetas[camino]
            if padre is None:
                saltados["m_repetidos"] = saltados.get("m_repetidos", 0) + 1
                continue
            if e["carpeta"]:
                continue
            destino = _hijo_dentro(padre, partes[-1], "escribir", ctx)
            if destino.existe or os.path.lexists(destino.real):
                saltados["m_repetidos"] = saltados.get("m_repetidos", 0) + 1
                continue

            def rellenar(w, e=e):
                try:
                    src = _lector(z, formato, e)
                    if src is None:
                        return
                    with src:
                        _copiar_flujo(src, w, ctx, tope=e["bytes"], cuenta=cuenta, vista=r.vista)
                except B.NoSePuede:
                    raise
                except Exception as x:  # noqa: BLE001
                    if _es_roto(x):
                        raise _no("roto", vista=r.vista) from x
                    raise

            _crear_con(destino, rellenar)
            hechos += 1
    except B.NoSePuede as x:
        error = x
    B.anotar_arbol(id_, raiz_nueva.real)          # (I.1) lo que ha quedado dentro, para deshacerlo solo si sigue igual
    if error is not None:
        agotado = getattr(ctx, "agotado", False)
        motivo = _t("tiempo", idioma) if agotado else error.texto(idioma)
        motivo_es = _t("tiempo", "es") if agotado else error.texto("es")
        return B.resultado("fallo", _t("a_medias", idioma, hechos=hechos, total=n_sacar, motivo=motivo) + " "
                           + _t("r_deshacer", idioma),
                           f"descomprimir (a medias) · {hechos} de {n_sacar} sacados a {_m(raiz_nueva.vista)}; luego: "
                           f"{motivo_es} Se deshace con {id_}.", deshacer=id_)
    ref = _ref_de(ctx, raiz_nueva.real, "carpeta", raiz_nueva.vista)
    texto = _t("r_descomprimido", idioma, n=hechos, vista=raiz_nueva.vista)
    if saltados:
        que = ", ".join(f"{_t(k, idioma)} {v}" for k, v in sorted(saltados.items()))
        texto += " " + _t("r_no_sacados", idioma, n=sum(saltados.values()), que=que)
    texto += " " + _t("r_deshacer", idioma)
    notas = [f"COMPROBADO: {hechos} archivos escritos de {n_sacar}. Se deshace con {id_}."]
    if saltados:
        notas.append("(no sacados: " + ", ".join(f"{_t(k, 'es')} {v}" for k, v in sorted(saltados.items())) + ")")
    return B.resultado("hecho", texto, B.obs(f"descomprimir (ok) · {ref} {_m(raiz_nueva.vista)}: {hechos} archivos",
                                             notas=notas, ctx=ctx), refs={ref: raiz_nueva.vista},
                       comprobado=hechos == n_sacar - saltados.get("m_repetidos", 0), deshacer=id_)


# ---------------------------------------------------------------- deshacer

def _deshacer(a, ctx, idioma):
    return B.deshacer(a["id"], ctx)


_HACER = {"listar": _listar, "buscar": _buscar, "info": _info, "leer": _leer, "crear_carpeta": _crear_carpeta,
          "escribir": _escribir, "añadir": _anadir, "cambiar_texto": _cambiar_texto, "renombrar": _renombrar,
          "mover": _mover, "copiar": _copiar, "ordenar": _ordenar, "comprimir": _comprimir,
          "descomprimir": _descomprimir, "papelera": _papelera, "deshacer": _deshacer}
