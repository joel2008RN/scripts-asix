"""Lo que el Asistente puede hacer en EL ORDENADOR del alumno (no en sus máquinas virtuales): abrir una página o una
búsqueda en su navegador, abrir un programa instalado y abrir una carpeta o un documento suyo. Solo biblioteca estándar.

La lista de acciones está CERRADA. El modelo nunca escribe una orden para el ordenador: solo puede pedir una de estas
cuatro cosas y las hace el programa con sus propias reglas.
  - `abrir_web` / `buscar_web`: direcciones http o https, con el navegador de siempre o uno concreto que esté instalado.
  - `abrir_programa`: se busca en las entradas .desktop del sistema y se lanza ESA entrada, sin argumentos.
  - `abrir_ruta`: carpetas y documentos dentro de la carpeta personal o de la de prácticas; nada oculto, nada ejecutable.
  - `entender`: reconoce a mano (sin modelo) las frases más corrientes en castellano, catalán e inglés.
  - `hacer`: ejecuta un pedido con la forma que devuelve `entender`.

Todo lo que arranca algo pasa por UNA sola función, `_lanzar`, que las pruebas sustituyen siempre. Las acciones nunca
lanzan excepciones hacia fuera: devuelven un dict {"ok", "estado", "que", "valor", "navegador", "texto", "parecidos"}.
El programa no puede ver la pantalla del ordenador: los textos dicen «He pedido a tu ordenador que abra…», nunca «ya
está abierto». Contrato con el resto de la app: ENC-PC.md (fuera del repositorio).
"""
import difflib
import functools
import gettext
import ipaddress
import os
import re
import shutil
import subprocess
import sys
import threading
import unicodedata
import urllib.parse
import webbrowser

# ---------------------------------------------------------------- constantes

MAX_URL = 2000                  # tope de una dirección
MAX_BUSQUEDA = 150              # tope de lo que se busca
MAX_TEXTO_PEDIDO = 200          # tope de una frase para `entender`
_WEBBROWSER = "<webbrowser>"    # marca para `_lanzar`: abrir con el módulo webbrowser (no hay xdg-open o no es Linux)
_NO_VEO = " (no puedo ver tu pantalla para comprobarlo)"

NAVEGADORES = ("chrome", "chromium", "firefox", "edge", "brave")
_NOMBRES = {"chrome": "Chrome", "chromium": "Chromium", "firefox": "Firefox", "edge": "Edge", "brave": "Brave"}
_EXE = {"chrome": ("google-chrome", "google-chrome-stable"), "chromium": ("chromium", "chromium-browser"),
        "firefox": ("firefox",), "edge": ("microsoft-edge", "microsoft-edge-stable"),
        "brave": ("brave-browser", "brave")}
# Si no hay ejecutable en el PATH (snap, flatpak): la entrada .desktop.
_IDS = {"chrome": ("google-chrome", "com.google.Chrome"),
        "chromium": ("chromium", "chromium-browser", "chromium_chromium", "org.chromium.Chromium"),
        "firefox": ("firefox", "firefox_firefox", "org.mozilla.firefox"),
        "edge": ("microsoft-edge", "com.microsoft.Edge"),
        "brave": ("brave-browser", "com.brave.Browser")}
_NAV_ALIAS = {"chrome": "chrome", "google chrome": "chrome", "googlechrome": "chrome", "crome": "chrome",
              "chromium": "chromium", "firefox": "firefox", "mozilla firefox": "firefox", "mozilla": "firefox",
              "edge": "edge", "microsoft edge": "edge", "msedge": "edge", "brave": "brave", "brave browser": "brave"}
_NAV_DEFECTO = {"", "navegador", "el navegador", "browser", "navegador web", "web browser", "defecto", "por defecto",
                "predeterminado", "default", "el de siempre", "de siempre"}

# Sitios cuya dirección se considera «conocida» (los buscadores a los que enviamos las búsquedas).
SITIOS_CONOCIDOS = frozenset((
    "www.google.com", "google.com", "news.google.com", "maps.google.com", "www.youtube.com", "youtube.com",
    "m.youtube.com", "www.wikipedia.org", "wikipedia.org", "es.wikipedia.org", "ca.wikipedia.org", "en.wikipedia.org"))

IDIOMAS = ("es", "ca", "en")

# Extensiones que se pueden abrir (lista cerrada): documentos, imágenes, audio y vídeo. Ni guiones ni programas ni web
# local (html, svg) que podrían ejecutar algo.
EXT_DOCUMENTOS = frozenset("pdf doc docx odt rtf txt md csv xls xlsx ods ppt pptx odp epub".split())
EXT_IMAGENES = frozenset("png jpg jpeg gif bmp webp tif tiff".split())
EXT_AUDIO = frozenset("mp3 wav ogg flac m4a aac opus".split())
EXT_VIDEO = frozenset("mp4 mkv avi mov webm mpeg mpg".split())
EXT_ABRIBLES = EXT_DOCUMENTOS | EXT_IMAGENES | EXT_AUDIO | EXT_VIDEO

# Carpetas con las traducciones de los programas (gettext). Las pruebas las cambian por carpetas temporales.
_LOCALEDIRS = ("/usr/share/locale-langpack", "/usr/share/locale")

# Carpetas de apps que se suman a XDG_DATA_DIRS (las pruebas la vacían para no leer el sistema de verdad).
_APPS_EXTRA = ("/var/lib/snapd/desktop/applications", "/var/lib/flatpak/exports/share/applications")

# ---------------------------------------------------------------- utilidades pequeñas


def _sistema():
    """El sistema operativo (las pruebas lo cambian)."""
    return sys.platform


def _linux():
    return _sistema().startswith("linux")


def _which(nombre):
    return shutil.which(nombre)


def _plegar(s):
    """Minúsculas y sin acentos, letra a letra: el resultado mide LO MISMO que el original (así se puede buscar en
    uno y recortar el otro)."""
    fuera = []
    for c in s:
        if c in "’‘`´":
            fuera.append("'")
            continue
        d = unicodedata.normalize("NFD", c)
        b = d[0] if d else c
        m = b.lower()
        fuera.append(m if len(m) == 1 else b)
    return "".join(fuera)


def _norm(s):
    """Para comparar nombres: sin acentos ni mayúsculas, solo letras y cifras separadas por un espacio."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", _plegar(str(s))).split())


def _limpio(s, tope=80):
    """Un texto de fuera, apto para ir dentro de una frase: sin letras de control, en un renglón y corto."""
    s = "".join(" " if (ord(c) < 32 or ord(c) == 127 or unicodedata.category(c).startswith("C")) else c
                for c in str(s if s is not None else ""))
    s = " ".join(s.split())
    return s if len(s) <= tope else s[:tope - 1] + "…"


def _r(estado, que, valor="", navegador="", texto="", parecidos=None):
    return {"ok": estado == "pedido", "estado": estado, "que": que, "valor": valor, "navegador": navegador,
            "texto": texto, "parecidos": list(parecidos or [])}


def _seguro(que):
    """Las acciones nunca lanzan: si algo imprevisto falla, devuelven un «error» honrado."""
    def deco(f):
        @functools.wraps(f)
        def g(*a, **k):
            try:
                return f(*a, **k)
            except Exception:  # noqa: BLE001  (nada sale hacia fuera)
                return _r("error", que, "", "", "Ha habido un fallo inesperado y no puedo asegurar que se haya abierto nada.")
        return g
    return deco


# ---------------------------------------------------------------- lo único que lanza algo


def _esperar(p):
    try:
        p.wait()
    except Exception:  # noqa: BLE001
        pass


# Lo que pone opencv en el entorno de la app al importarse: sus carpetas de Qt (plugins y letras) y sus bibliotecas
# delante en LD_LIBRARY_PATH. Un programa del alumno (o VirtualBox) que las herede puede arrancar con piezas de Qt
# equivocadas, así que no se le pasan.
_VARIABLES_QT = ("QT_QPA_PLATFORM_PLUGIN_PATH", "QT_QPA_FONTDIR")


def _de_la_app(ruta):
    """¿Esa carpeta es de las piezas de Python de la app? (dentro de opencv, o dentro del entorno virtual de la app)."""
    if not ruta:
        return False
    if any(p in ("cv2", "opencv", "opencv_python.libs") for p in ruta.replace("\\", "/").split("/")):
        return True
    if sys.prefix != sys.base_prefix:      # solo con entorno virtual: sin él, sys.prefix es /usr y no se quita nada
        real, base = os.path.realpath(ruta), os.path.realpath(sys.prefix)
        return real == base or real.startswith(base.rstrip(os.sep) + os.sep)
    return False


def entorno_limpio(base=None):
    """El entorno para lo que arranca la app (programas del alumno y VBoxManage): el de siempre, sin las variables de Qt
    que dejó opencv ni sus carpetas en LD_LIBRARY_PATH. Lo que haya puesto el alumno por su cuenta se queda."""
    env = dict(os.environ if base is None else base)
    for clave in _VARIABLES_QT:
        if _de_la_app(env.get(clave, "")):
            env.pop(clave)
    if "LD_LIBRARY_PATH" in env:
        quedan = [p for p in env["LD_LIBRARY_PATH"].split(os.pathsep) if p and not _de_la_app(p)]
        if quedan:
            env["LD_LIBRARY_PATH"] = os.pathsep.join(quedan)
        else:
            env.pop("LD_LIBRARY_PATH")
    return env


def _lanzar(args):
    """ÚNICA función del módulo que arranca algo: una lista de argumentos (nunca un texto para la consola), sin entrada
    ni salida, en su propia sesión y sin esperar a que el programa acabe. True si arrancó. Con la marca `_WEBBROWSER`
    como primer elemento abre la dirección con el módulo webbrowser."""
    try:
        args = [str(a) for a in args]
        if not args:
            return False
        if args[0] == _WEBBROWSER:
            return len(args) == 2 and bool(webbrowser.open(args[1]))
        p = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True, close_fds=True, env=entorno_limpio())
    except (OSError, ValueError, TypeError, subprocess.SubprocessError, webbrowser.Error):
        return False
    threading.Thread(target=_esperar, args=(p,), daemon=True).start()      # recoge al hijo cuando acabe (sin zombis)
    return True


# ---------------------------------------------------------------- direcciones

_CON_ESQUEMA = re.compile(r"^([A-Za-z][A-Za-z0-9+.\-]*):(.*)$", re.S)
_ETIQUETA = re.compile(r"^[a-z0-9]([a-z0-9\-]{0,61}[a-z0-9])?$")


def _sitio_ok(host):
    if not host or len(host) > 253:
        return False
    if host == "localhost":
        return True
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    try:
        h = host.rstrip(".").encode("idna").decode("ascii").lower()
    except UnicodeError:
        return False
    etiquetas = h.split(".")
    if len(etiquetas) < 2 or not all(_ETIQUETA.match(e) for e in etiquetas):
        return False
    return bool(re.fullmatch(r"[a-z]{2,}|xn--[a-z0-9\-]+", etiquetas[-1]))


def url_valida(url):
    """La dirección normalizada (añade https:// si falta) o "" si no se admite: solo http y https, nombre de sitio
    válido, sin usuario ni contraseña, sin espacios ni letras de control, como mucho 2000 letras."""
    try:
        if not isinstance(url, str):
            return ""
        u = url.strip(" ")
        if not u or len(u) > MAX_URL:
            return ""
        if any(c.isspace() or unicodedata.category(c).startswith("C") for c in u) or any(c in u for c in '\\<>"'):
            return ""
        m = _CON_ESQUEMA.match(u)
        if m:
            esquema, resto = m.group(1).lower(), m.group(2)
            if resto.startswith("//"):
                if esquema not in ("http", "https"):
                    return ""
                u = esquema + ":" + resto
            elif re.match(r"^\d{1,5}(?:[/?#]|$)", resto):      # «sitio.com:8080»: lo de antes del «:» es el sitio
                u = "https://" + u
            else:
                return ""                                       # javascript:, data:, mailto:, about: …
        elif u.startswith("//"):
            return ""
        else:
            u = "https://" + u
        partes = urllib.parse.urlsplit(u)
        if partes.scheme not in ("http", "https"):
            return ""
        autoridad = u.split("//", 1)[1]
        for corte in "/?#":
            autoridad = autoridad.split(corte, 1)[0]
        if "@" in autoridad or not autoridad:
            return ""
        try:
            _ = partes.port
        except ValueError:
            return ""
        if not _sitio_ok(partes.hostname):
            return ""
        return u
    except Exception:  # noqa: BLE001
        return ""


_CLAVES_NEWS = frozenset(("hl", "gl", "ceid"))


def _ruta_fija(host, ruta, claves):
    """¿Es la ruta (con esas claves de consulta) de una de las que montan nuestras plantillas de búsqueda?"""
    ruta = ruta or "/"
    if host in ("www.google.com", "google.com"):
        if ruta in ("/", "/maps"):
            return not claves
        if ruta == "/search":
            return claves <= {"q", "tbm"}
        if ruta.startswith("/maps/search/"):
            resto = ruta[len("/maps/search/"):]
            return (not claves and bool(resto) and "/" not in resto
                    and urllib.parse.unquote(resto) not in (".", ".."))
        return False
    if host == "news.google.com":
        if ruta == "/":
            return claves <= _CLAVES_NEWS
        return ruta == "/search" and claves <= (_CLAVES_NEWS | {"q"})
    if host == "maps.google.com":
        return ruta == "/" and not claves
    if host in ("www.youtube.com", "youtube.com", "m.youtube.com"):
        if ruta == "/":
            return not claves
        return ruta == "/results" and claves <= {"search_query"}
    if host.endswith("wikipedia.org"):
        if ruta == "/":
            return not claves
        return ruta == "/w/index.php" and claves <= {"search"} and host not in ("www.wikipedia.org", "wikipedia.org")
    return False


def sitio_conocido(url):
    """¿Es una dirección de la lista cerrada de buscadores y sitios conocidos? Cuentan el sitio Y la ruta: solo las rutas
    fijas que montan nuestras plantillas (portada, /search, /maps/search/…, /results, /w/index.php, la portada y /search
    de Google News). Cualquier otra ruta (/url, /amp/…, /redirect…), o una dirección con «#…», no."""
    try:
        u = url_valida(url)
        if not u or "#" in u:
            return False
        p = urllib.parse.urlsplit(u)
        host = (p.hostname or "").lower()
        if host not in SITIOS_CONOCIDOS or p.port not in (None, 80, 443):
            return False
        claves = {k for k, _ in urllib.parse.parse_qsl(p.query, keep_blank_values=True)}
        return _ruta_fija(host, p.path, claves)
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------- navegadores


def _nav_corto(navegador):
    """"" = el de siempre; "chrome"…; None = nombre que no conozco."""
    if navegador is None:
        return ""
    n = _norm(navegador)
    if n in _NAV_DEFECTO:
        return ""
    return _NAV_ALIAS.get(n)


def _hallar_navegador(corto):
    """Los argumentos que abren ese navegador (sin la dirección), o None si no está instalado."""
    for exe in _EXE[corto]:
        if _which(exe):
            return [exe]
    for carpeta in _dirs_aplicaciones():
        for ident in _IDS[corto]:
            ruta = os.path.join(carpeta, ident + ".desktop")
            if os.path.isfile(ruta):
                if _which("gio"):
                    return ["gio", "launch", ruta]
                if _which("gtk-launch"):
                    return ["gtk-launch", ident]
    return None


def navegadores():
    """Los navegadores instalados, por nombre corto: "chrome", "chromium", "firefox", "edge", "brave"."""
    try:
        if not _linux():
            return []
        return [n for n in NAVEGADORES if _hallar_navegador(n)]
    except Exception:  # noqa: BLE001
        return []


def _abrir_url(que, url, navegador, descr):
    """Abre `url` y arma el resultado. `descr` es lo que se pide, para la frase («la búsqueda … en Google»)."""
    corto = _nav_corto(navegador)
    nav_txt = "tu navegador de siempre"
    if corto is None:
        return _r("no_encontrado", que, url, _limpio(navegador, 40),
                  f"No conozco el navegador «{_limpio(navegador, 40)}». Puedo usar Chrome, Chromium, Firefox, Edge o Brave, "
                  "o el que tengas por defecto. No he abierto nada.", [_NOMBRES[n] for n in navegadores()])
    if corto:
        nav_txt = _NOMBRES[corto]
        if not _linux():
            return _r("no_disponible", que, url, corto,
                      f"En este sistema todavía no sé abrir {nav_txt} en concreto; solo puedo usar tu navegador de "
                      "siempre. No he abierto nada.")
        prefijo = _hallar_navegador(corto)
        if not prefijo:
            instalados = [_NOMBRES[n] for n in navegadores()]
            resto = (" Tienes instalados: " + ", ".join(instalados) + ".") if instalados else ""
            return _r("no_encontrado", que, url, corto,
                      f"No encuentro {nav_txt} instalado en tu ordenador, así que no he abierto nada. No uso otro "
                      f"navegador por mi cuenta: dime si quieres que use el de siempre.{resto}", instalados)
        ok = _lanzar(prefijo + [url])
    else:
        ok = False
        if _linux() and _which("xdg-open"):
            ok = _lanzar(["xdg-open", url])
        if not ok:
            ok = _lanzar([_WEBBROWSER, url])
    if not ok:
        return _r("error", que, url, corto, f"No he podido pedir a tu ordenador que abra {nav_txt}: el sistema no ha "
                  "arrancado el navegador.")
    return _r("pedido", que, url, corto, f"He pedido a tu ordenador que abra {descr(nav_txt)}{_NO_VEO}.")


@_seguro("web")
def abrir_web(url, navegador=""):
    """Abre una página (http/https) en el navegador de siempre o en uno concreto que esté instalado."""
    if not isinstance(url, str) or not url.strip():
        return _r("error", "web", "", _limpio(navegador, 40), "No me has dicho qué dirección abrir.")
    u = url_valida(url)
    if not u:
        return _r("no_permitido", "web", _limpio(url, 120), _limpio(navegador, 40),
                  "No abro esa dirección: solo admito direcciones http o https, con un nombre de sitio válido y sin "
                  "usuario ni contraseña dentro.")
    return _abrir_url("web", u, navegador, lambda nav: f"{u} en {nav}")


# ---------------------------------------------------------------- búsquedas

_DONDE = {"google": "google", "web": "google", "internet": "google", "buscador": "google", "": "google",
          "noticias": "noticias", "noticies": "noticias", "news": "noticias", "google news": "noticias",
          "google noticias": "noticias", "youtube": "youtube", "you tube": "youtube", "yt": "youtube",
          "imagenes": "imagenes", "imatges": "imagenes", "images": "imagenes", "image": "imagenes",
          "google imagenes": "imagenes", "google images": "imagenes", "mapas": "mapas", "mapes": "mapas",
          "maps": "mapas", "map": "mapas", "google maps": "mapas", "google mapas": "mapas",
          "wikipedia": "wikipedia", "viquipedia": "wikipedia"}
_NEWS = {"es": ("es", "ES", "ES:es"), "ca": ("ca", "ES", "ES:ca"), "en": ("en", "US", "US:en")}


def _plantilla(donde, q, idioma):
    """La dirección de la búsqueda, montada sobre plantillas fijas."""
    c = urllib.parse.quote_plus(q)
    if donde == "noticias":
        hl, gl, ceid = _NEWS[idioma]
        if not q:
            return f"https://news.google.com/?hl={hl}&gl={gl}&ceid={ceid}"
        return f"https://news.google.com/search?q={c}&hl={hl}&gl={gl}&ceid={ceid}"
    if donde == "youtube":
        return f"https://www.youtube.com/results?search_query={c}"
    if donde == "imagenes":
        return f"https://www.google.com/search?tbm=isch&q={c}"
    if donde == "mapas":
        return f"https://www.google.com/maps/search/{c}"
    if donde == "wikipedia":
        return f"https://{idioma}.wikipedia.org/w/index.php?search={c}"
    return f"https://www.google.com/search?q={c}"


def _describir(donde, q):
    if donde == "noticias":
        return "las noticias de hoy" if not q else f"las noticias sobre «{q}» en Google News"
    return {"google": f"la búsqueda «{q}» en Google", "youtube": f"la búsqueda «{q}» en YouTube",
            "imagenes": f"la búsqueda de imágenes «{q}» en Google", "mapas": f"«{q}» en Google Maps",
            "wikipedia": f"la búsqueda «{q}» en Wikipedia"}[donde]


@_seguro("buscar")
def buscar_web(texto, donde="google", navegador="", idioma="es"):
    """Busca algo desde el navegador: google, noticias, youtube, imagenes, mapas o wikipedia. «noticias» sin texto =
    la portada de hoy de Google News."""
    d = _DONDE.get(_norm(donde) if isinstance(donde, str) else "x")
    if d is None:
        return _r("error", "buscar", "", "", "Solo sé buscar en Google, Google News, YouTube, imágenes, mapas o "
                  "Wikipedia. No he abierto nada.")
    if not isinstance(texto, str):
        return _r("error", "buscar", "", "", "No me has dicho qué buscar.")
    idioma = idioma if idioma in IDIOMAS else "es"
    q = _limpio(texto, MAX_BUSQUEDA + 1)
    if len(q) > MAX_BUSQUEDA:
        return _r("error", "buscar", "", "", f"Lo que quieres buscar es demasiado largo (más de {MAX_BUSQUEDA} letras). "
                  "No he abierto nada.")
    if not q and d != "noticias":
        return _r("error", "buscar", "", "", "Dime qué quieres buscar. No he abierto nada.")
    url = _plantilla(d, q, idioma)
    if not url_valida(url):
        return _r("error", "buscar", "", "", "No he podido montar esa búsqueda. No he abierto nada.")
    return _abrir_url("buscar", url, navegador, lambda nav: f"{nav} con {_describir(d, q)}")


# ---------------------------------------------------------------- programas instalados


def _dirs_aplicaciones():
    """Las carpetas con entradas .desktop, la del usuario primero (si repite una entrada, manda la suya)."""
    casa = os.path.expanduser("~")
    xdg = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    dirs = [os.path.join(casa, ".local", "share", "applications")]
    dirs += [os.path.join(d, "applications") for d in xdg.split(":") if d]
    dirs += list(_APPS_EXTRA)
    dirs.append(os.path.join(casa, ".local", "share", "flatpak", "exports", "share", "applications"))
    vistos, fuera = set(), []
    for d in dirs:
        if d not in vistos:
            vistos.add(d)
            fuera.append(d)
    return fuera


def _leer_desktop(ruta):
    """{campo: valor} de la sección [Desktop Entry] (con los campos traducidos tal cual), o None si no se puede leer."""
    try:
        with open(ruta, encoding="utf-8", errors="replace") as f:
            datos = f.read(65536)
    except OSError:
        return None
    dentro, campos = False, {}
    for linea in datos.splitlines():
        s = linea.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("["):
            if s == "[Desktop Entry]":
                dentro = True
                continue
            if dentro:
                break
            continue
        if dentro and "=" in s:
            k, v = s.split("=", 1)
            campos[k.strip()] = v.strip()
    return campos


def _campo(campos, base, idiomas=("es", "ca", "en")):
    """El valor de `base` y de `base[es]`, `base[ca_ES]`… para los idiomas que nos interesan."""
    fuera = []
    for k, v in campos.items():
        if k == base:
            fuera.append(v)
        elif k.startswith(base + "[") and k.endswith("]") and re.split(r"[_@.]", k[len(base) + 1:-1])[0] in idiomas:
            fuera.append(v)
    return fuera


def _campo_idioma(campos, base, idioma):
    """El valor de `base[idioma]` (o `base[idioma_PAÍS]`…), o "" si la entrada no lo trae."""
    exacto = campos.get(f"{base}[{idioma}]")
    if exacto:
        return exacto
    for k, v in campos.items():
        if k.startswith(base + "[") and k.endswith("]") and v and re.split(r"[_@.]", k[len(base) + 1:-1])[0] == idioma:
            return v
    return ""


@functools.lru_cache(maxsize=256)
def _catalogo(ruta, _firma):
    """El catálogo gettext de un .mo (`_firma` = fecha y tamaño: si el archivo cambia, se vuelve a leer), o None."""
    try:
        with open(ruta, "rb") as f:
            return gettext.GNUTranslations(f)
    except Exception:  # noqa: BLE001  (archivo roto)
        return None


def _traducir(dominio, texto, idioma):
    """La traducción de gettext de `texto` en ese idioma ("" si no hay): lee `dominio.mo` de las carpetas de
    traducciones del sistema (`_LOCALEDIRS`) con el módulo `gettext`, SOLO de esas carpetas. Nunca lanza."""
    if not dominio or idioma == "en" or not re.fullmatch(r"[A-Za-z0-9_.+\-]{1,80}", dominio) or dominio.startswith("."):
        return ""
    for carpeta in _LOCALEDIRS:
        for lengua in (idioma + "_ES", idioma):
            ruta = os.path.join(carpeta, lengua, "LC_MESSAGES", dominio + ".mo")
            try:
                st = os.stat(ruta)
                if not os.path.isfile(ruta) or st.st_size > 8_000_000:
                    continue
                cat = _catalogo(ruta, (st.st_mtime_ns, st.st_size))
                fuera = cat.gettext(texto) if cat is not None else ""
            except Exception:  # noqa: BLE001  (sin fichero, fichero roto…)
                continue
            if isinstance(fuera, str) and fuera and fuera != texto:
                return fuera
    return ""


def _entradas():
    """Las entradas instaladas y visibles: [{"id", "ruta", "nombre", "noms" (nombre que se enseña en es, ca y en),
    "nt" (nombres troceados, en todos los idiomas), "it", "kw"}]."""
    vistos, fuera = set(), []
    for carpeta in _dirs_aplicaciones():
        try:
            nombres = sorted(n for n in os.listdir(carpeta) if n.endswith(".desktop"))
        except OSError:
            continue
        for fichero in nombres:
            ident = fichero[:-len(".desktop")]
            if ident in vistos:
                continue
            vistos.add(ident)                  # aunque se descarte: una entrada oculta del usuario tapa a la del sistema
            ruta = os.path.join(carpeta, fichero)
            campos = _leer_desktop(ruta)
            if not campos or campos.get("Type") != "Application" or not campos.get("Exec") or not campos.get("Name"):
                continue
            if campos.get("NoDisplay", "").lower() == "true" or campos.get("Hidden", "").lower() == "true":
                continue
            dominio = campos.get("X-Ubuntu-Gettext-Domain") or campos.get("X-GNOME-Gettext-Domain") or ""
            nombres_vis = _campo(campos, "Name") + _campo(campos, "GenericName")
            noms = {}
            for idioma in IDIOMAS:
                # Name[es] / Name[ca] de la entrada; si no hay, la traducción de gettext; si no, el nombre sin traducir.
                n = _campo_idioma(campos, "Name", idioma) or _traducir(dominio, campos["Name"], idioma) or campos["Name"]
                noms[idioma] = _limpio(n, 60)
                if idioma != "en":
                    nombres_vis += [_traducir(dominio, campos[b], idioma) for b in ("Name", "GenericName") if campos.get(b)]
            kw = []
            for v in _campo(campos, "Keywords"):
                kw += [_norm(x) for x in v.split(";") if _norm(x)]
            fuera.append({"id": ident, "ruta": ruta, "nombre": _limpio(campos["Name"], 60), "noms": noms,
                          "nt": [t for t in (_norm(n).split() for n in nombres_vis if n) if t],
                          "it": _norm(ident).split(), "kw": kw})
    return fuera


def _nombre_en(e, idioma):
    """El nombre del programa que se ENSEÑA al alumno, en su idioma."""
    return e["noms"].get(idioma if idioma in IDIOMAS else "es") or e["nombre"]


# Sinónimos corrientes: nombres que dice el alumno -> palabras que se buscan en los nombres de las entradas.
_SIN_TABLA = (
    (("calculadora", "calculator", "calculatrice", "calculadora cientifica"),
     ("calculator", "calculadora", "kcalc", "qalculate")),
    (("archivos", "archivo", "explorador", "explorador de archivos", "gestor de archivos", "administrador de archivos",
      "fitxers", "explorador de fitxers", "gestor de fitxers", "files", "file manager", "file explorer", "file browser"),
     ("files", "archivos", "fitxers", "nautilus", "nemo", "dolphin", "thunar", "caja", "pcmanfm", "file manager")),
    (("terminal", "terminal de comandos", "consola", "consola de comandos", "linea de comandos", "linia d ordres",
      "linia de comandes", "command line", "console"),
     ("terminal", "konsole", "xterm", "kitty", "alacritty", "tilix", "terminator", "xfce4 terminal", "ptyxis",
      "console", "consola")),
    (("ajustes", "configuracion", "ajustes del sistema", "configuracion del sistema", "preferencias",
      "preferencias del sistema", "settings", "system settings", "configuracio", "configuracio del sistema",
      "parametres"),
     ("settings", "control center", "systemsettings", "ajustes", "configuracion", "configuracio", "preferencias")),
    (("editor de texto", "editor de text", "text editor", "editor", "bloc de notas", "bloc de notes", "notepad"),
     ("text editor", "editor de texto", "editor de text", "gedit", "kate", "kwrite", "mousepad", "pluma", "xed",
      "notepad")),
    (("virtualbox", "virtual box", "vbox"), ("virtualbox", "virtual box", "vbox")),
    (("packet tracer", "cisco packet tracer", "packettracer"), ("packet tracer", "packettracer")),
    (("writer", "word", "microsoft word", "libreoffice writer", "procesador de textos", "procesador de texto",
      "processador de textos", "processador de text", "documento de texto"),
     ("writer", "libreoffice writer", "word")),
    (("calc", "excel", "microsoft excel", "libreoffice calc", "hoja de calculo", "hojas de calculo", "full de calcul",
      "fulls de calcul", "spreadsheet"), ("calc", "libreoffice calc")),
    (("impress", "powerpoint", "power point", "microsoft powerpoint", "libreoffice impress", "presentaciones",
      "presentacion", "presentacions", "presentation", "slides"), ("impress", "libreoffice impress")),
    (("capturas", "captura", "captura de pantalla", "capturas de pantalla", "captures", "captura de pantalles",
      "screenshot", "screenshots", "herramienta de capturas"),
     ("screenshot", "captura de pantalla", "capturas", "captura", "spectacle", "flameshot", "shutter", "ksnip")),
    (("monitor del sistema", "monitor de sistema", "monitor de recursos", "administrador de tareas",
      "gestor de tareas", "gestor de tasques", "task manager", "system monitor"),
     ("system monitor", "monitor del sistema", "ksysguard", "systemmonitor", "task manager", "htop", "btop")),
    (("vs code", "vscode", "visual studio code", "code"), ("visual studio code", "vscode", "code", "code oss")),
)
_SIN = {n: claves for nombres, claves in _SIN_TABLA for n in nombres}
# Programas corrientes que se reconocen por su nombre aunque no estén en la tabla.
_CONOCIDOS = frozenset("vlc gimp inkscape wireshark thunderbird libreoffice spotify discord telegram steam obs audacity "
                       "blender krita postman docker filezilla putty zoom slack evince gedit nautilus kate dolphin".split())
_ARTICULOS = {"el", "la", "los", "las", "els", "les", "un", "una", "unos", "unas", "l", "the", "a", "an", "mi", "mis",
              "my", "meu", "meus", "programa", "aplicacion", "aplicacio", "app", "application", "program"}


def _contiene(tokens, clave):
    n = len(clave)
    return n > 0 and any(tokens[i:i + n] == clave for i in range(len(tokens) - n + 1))


def _puntos(e, q, claves):
    qt = q.split()
    mejor = 0
    for nt in e["nt"]:
        if nt == qt:
            mejor = max(mejor, 100)
        elif _contiene(nt, qt):
            mejor = max(mejor, 80)
        for c in claves:
            ct = c.split()
            if nt == ct:
                mejor = max(mejor, 90)
            elif _contiene(nt, ct):
                mejor = max(mejor, 70)
    for c in [qt] + [x.split() for x in claves]:
        if _contiene(e["it"], c):
            mejor = max(mejor, 65 if c != qt else 60)
    if q in e["kw"]:
        mejor = max(mejor, 55)
    return mejor


def _sin_articulos(texto):
    t = _norm(texto).split()
    while t and t[0] in _ARTICULOS:
        t = t[1:]
    return " ".join(t)


def _buscar_programa(nombre, idioma="es"):
    """(entrada | None, puntos, parecidos). Nunca devuelve la lista entera: como mucho 5 nombres parecidos."""
    q = _sin_articulos(nombre)
    if not q:
        return None, 0, []
    claves = _SIN.get(q, ())
    entradas = _entradas()
    mejor, mejor_p = None, 0
    for e in entradas:
        p = _puntos(e, q, claves)
        if p > mejor_p or (p == mejor_p and p > 0 and (len(e["nombre"]), e["id"]) < (len(mejor["nombre"]), mejor["id"])):
            mejor, mejor_p = e, p
    if mejor is not None and mejor_p >= 55:
        return mejor, mejor_p, []
    ptos = []
    for e in entradas:
        mx = 0.0
        for nt in e["nt"]:
            mx = max(mx, difflib.SequenceMatcher(None, q, " ".join(nt)).ratio())
            if len(nt) > 1:
                mx = max(mx, max(difflib.SequenceMatcher(None, q, t).ratio() for t in nt) * 0.9)
        if mx >= 0.6:
            ptos.append((-mx, _nombre_en(e, idioma)))
    parecidos = []
    for _, n in sorted(ptos):
        if n not in parecidos:
            parecidos.append(n)
    return None, 0, parecidos[:5]


def _args_entrada(e):
    """Los argumentos que lanzan ESA entrada .desktop (sin argumentos del modelo), o None si no hay con qué."""
    if _which("gio"):
        return ["gio", "launch", e["ruta"]]
    if _which("gtk-launch"):
        return ["gtk-launch", e["id"]]
    return None


@_seguro("programa")
def abrir_programa(nombre, idioma="es"):
    """Abre un programa INSTALADO por su nombre: se busca su entrada .desktop y se lanza esa entrada, sin argumentos.
    El nombre que se enseña sale en el idioma del alumno (es, ca o en)."""
    n = _limpio(nombre, 60)
    if not isinstance(nombre, str) or not n:
        return _r("error", "programa", "", "", "No me has dicho qué programa abrir.")
    if not _linux():
        return _r("no_disponible", "programa", n, "", "En este sistema todavía no sé abrir programas desde el Asistente "
                  "(solo páginas web). No he abierto nada.")
    idioma = idioma if idioma in IDIOMAS else "es"
    e, _, parecidos = _buscar_programa(nombre, idioma)
    if e is None:
        sug = (" ¿Quizá quieres decir: " + ", ".join(parecidos) + "?") if parecidos else ""
        return _r("no_encontrado", "programa", n, "", f"No encuentro ningún programa llamado «{n}» en tu ordenador.{sug}",
                  parecidos)
    visible = _nombre_en(e, idioma)
    args = _args_entrada(e)
    if args is None:
        return _r("no_disponible", "programa", visible, "", "No tengo con qué abrir programas en este ordenador "
                  "(faltan gio y gtk-launch). No he abierto nada.")
    if not _lanzar(args):
        return _r("error", "programa", visible, "", f"No he podido pedir a tu ordenador que abra {visible}: el "
                  "sistema no ha arrancado el programa.")
    return _r("pedido", "programa", visible, "", f"He pedido a tu ordenador que abra {visible}{_NO_VEO}.")


# ---------------------------------------------------------------- carpetas y documentos

_ALIAS = {}
for _clave, _nombres in {"descargas": "descargas descarregues baixades downloads download",
                         "documentos": "documentos documents", "escritorio": "escritorio escriptori desktop",
                         "imagenes": "imagenes imatges pictures images fotos", "musica": "musica music",
                         "videos": "videos video", "practicas": "practicas practiques practices",
                         "personal": "personal home"}.items():
    for _n in _nombres.split():
        _ALIAS[_n] = _clave
_ALIAS_MOSTRAR = {"descargas": "descargas", "documentos": "documentos", "escritorio": "escritorio",
                  "imagenes": "imágenes", "musica": "música", "videos": "vídeos", "practicas": "prácticas",
                  "personal": "carpeta personal"}
_XDG = {"descargas": ("DOWNLOAD", ("Descargas", "Downloads", "Descàrregues", "Baixades")),
        "documentos": ("DOCUMENTS", ("Documentos", "Documents")),
        "escritorio": ("DESKTOP", ("Escritorio", "Desktop", "Escriptori")),
        "imagenes": ("PICTURES", ("Imágenes", "Imagenes", "Pictures", "Imatges")),
        "musica": ("MUSIC", ("Música", "Musica", "Music")),
        "videos": ("VIDEOS", ("Vídeos", "Videos"))}
_SOBRAN_ALIAS = {"la", "el", "els", "les", "los", "las", "the", "mi", "mis", "my", "meus", "meves", "carpeta", "directorio",
                 "directori", "folder", "directory", "de", "del", "d", "of", "l"}


def _clave_alias(texto):
    """«descargas», «la carpeta de Descàrregues», «my downloads»… -> "descargas"; None si no es un alias."""
    t = _norm(texto).split()
    while t and t[0] in _SOBRAN_ALIAS:
        t = t[1:]
    while len(t) > 1 and t[-1] in ("carpeta", "folder", "directorio", "directori", "directory"):
        t = t[:-1]
    return _ALIAS.get(" ".join(t))


def _casa():
    return os.path.expanduser("~")


def _out():
    """La carpeta de prácticas, con el MISMO valor por defecto que server.py (~/practiques) cuando la variable
    SCRIPTS_ASIX_OUT no está puesta en el entorno."""
    return os.environ.get("SCRIPTS_ASIX_OUT", os.path.join(_casa(), "practiques"))


def _carpeta_alias(clave):
    """La ruta de la carpeta del alias, o None si no hay forma de saberla."""
    casa = _casa()
    if clave == "personal":
        return casa
    if clave == "practicas":
        return _out() or None
    xdg, nombres = _XDG[clave]
    try:
        with open(os.path.join(casa, ".config", "user-dirs.dirs"), encoding="utf-8", errors="replace") as f:
            for linea in f:
                m = re.match(r'\s*XDG_(\w+)_DIR\s*=\s*"?(.*?)"?\s*$', linea)
                if m and m.group(1) == xdg:
                    ruta = m.group(2).replace("$HOME", casa)
                    if os.path.isabs(ruta):
                        return ruta
    except OSError:
        pass
    for n in nombres:
        if os.path.isdir(os.path.join(casa, n)):
            return os.path.join(casa, n)
    return os.path.join(casa, nombres[0])


def _raices():
    """Las carpetas dentro de las que se puede abrir algo (reales): la personal y la de prácticas."""
    raices = []
    for r in (_casa(), _out()):
        if r and os.path.isabs(r):
            real = os.path.realpath(r)
            if real != os.sep and os.path.isdir(real) and real not in raices:
                raices.append(real)
    return raices


def _ocultar(texto):
    """Un texto con una ruta: la carpeta personal sale como «~» y la de prácticas como «prácticas» (nunca el nombre de
    usuario del sistema)."""
    if not isinstance(texto, str):
        return texto
    t = texto
    cambios = []
    for r, pre in ((_casa(), "~"), (_out(), "prácticas")):
        if r and os.path.isabs(r) and len(r.rstrip("/")) > 1:
            for v in {r.rstrip("/"), os.path.realpath(r).rstrip("/")}:
                if len(v) > 1:
                    cambios.append((v, pre))
    for v, pre in sorted(cambios, key=lambda c: -len(c[0])):
        t = re.sub(re.escape(v) + r"(?=/|$|\W)", pre, t)
    return t


def _dentro_de(real, raiz):
    rel = os.path.relpath(real, raiz)
    return rel if rel == os.curdir or not (rel == os.pardir or rel.startswith(os.pardir + os.sep)) else None


def _mostrar_ruta(real):
    """Cómo se ENSEÑA una ruta real: «~/Descargas/informe.pdf» (nunca la absoluta ni el usuario del sistema). Lo de la
    carpeta de prácticas que esté fuera de la personal sale como «prácticas/…»."""
    for raiz, pre in ((os.path.realpath(_casa()), "~"), (os.path.realpath(_out() or os.sep), "prácticas")):
        if len(raiz) <= 1:
            continue
        rel = _dentro_de(real, raiz)
        if rel is not None:
            return pre if rel == os.curdir else pre + "/" + rel.replace(os.sep, "/")
    return _limpio(os.path.basename(real) or "…", 60)


def _carpeta_conocida(real):
    """«tu carpeta Descargas», «tu carpeta personal»… si `real` es una de las carpetas de siempre; si no, None."""
    if os.path.realpath(_casa()) == real:
        return "tu carpeta personal"
    salida = _out()
    if salida and os.path.isabs(salida) and os.path.realpath(salida) == real:
        return "tu carpeta de prácticas"
    for clave in _XDG:
        base = _carpeta_alias(clave)
        if base and os.path.realpath(base) == real:
            return "tu carpeta " + _limpio(os.path.basename(real), 40)
    return None


_MSG_RUTA = ("Esa ruta no la abro: solo abro carpetas y documentos (pdf, texto, imágenes, audio o vídeo) dentro de tu "
             "carpeta personal o de la carpeta de prácticas, y nunca archivos ni carpetas ocultos, guiones o programas.")


def _resolver_ruta(ruta):
    """(estado, real, texto): "ok" con la ruta real, o "no_permitido" / "no_encontrado" / "error" con su frase."""
    if not isinstance(ruta, str) or not ruta.strip():
        return "error", None, "No me has dicho qué carpeta o documento abrir."
    ruta = ruta.strip()
    if len(ruta) > 1000 or any(ord(c) < 32 or ord(c) == 127 for c in ruta):
        return "no_permitido", None, _MSG_RUTA
    escrito = [p for p in ruta.replace("\\", "/").split("/") if p]
    # «..» nunca; y lo oculto que escribe el alumno («.ssh», «~/.config»). En una ruta completa lo oculto se mira
    # después, desde la carpeta permitida (la de prácticas puede estar dentro de una oculta).
    if ".." in escrito or (not os.path.isabs(ruta) and any(p.startswith(".") for p in escrito)):
        return "no_permitido", None, _MSG_RUTA
    raices = _raices()
    if not raices:
        return "no_permitido", None, "No sé cuál es tu carpeta personal, así que no abro nada."
    casa = _casa()
    primero, _, resto = ruta.partition("/")
    clave = None if ruta.startswith(("/", "~")) else _clave_alias(primero)
    if clave:
        base = _carpeta_alias(clave)
        if not base:
            return "no_encontrado", None, f"No tengo configurada la carpeta de {_ALIAS_MOSTRAR[clave]}."
        candidata = os.path.join(base, resto) if resto else base
    elif ruta == "~" or ruta.startswith("~/"):
        candidata = os.path.join(casa, ruta[2:])
    elif ruta.startswith("~"):
        return "no_permitido", None, _MSG_RUTA
    elif os.path.isabs(ruta):
        candidata = ruta
    else:
        candidata = os.path.join(casa, ruta)
    real = os.path.realpath(candidata)
    dentro = False
    for raiz in raices:
        rel = os.path.relpath(real, raiz)
        if rel == os.curdir:
            dentro = True
            break
        if rel == os.pardir or rel.startswith(os.pardir + os.sep):
            continue
        if not any(p.startswith(".") for p in rel.split(os.sep)):
            dentro = True
            break
    if not dentro:
        return "no_permitido", None, _MSG_RUTA
    if not os.path.exists(real):
        return "no_encontrado", None, f"No encuentro «{_limpio(_ocultar(ruta), 80)}» en tu ordenador."
    return "ok", real, ""


@_seguro("ruta")
def abrir_ruta(ruta):
    """Abre una carpeta o un documento del alumno con su programa de siempre (solo dentro de su carpeta personal o de la
    de prácticas; nada oculto; de archivos, solo documentos, imágenes, audio y vídeo). Lo que se devuelve y se cuenta
    lleva la ruta como «~/…», nunca la absoluta: esa solo se usa por dentro, para lanzar."""
    if not _linux():
        return _r("no_disponible", "ruta", _limpio(_ocultar(ruta), 120), "", "En este sistema todavía no sé abrir carpetas ni "
                  "documentos desde el Asistente (solo páginas web). No he abierto nada.")
    estado, real, texto = _resolver_ruta(ruta)
    if estado != "ok":
        return _r(estado, "ruta", _limpio(_ocultar(ruta), 120), "", texto)
    vista = _mostrar_ruta(real)
    if os.path.isdir(real):
        que_es = _carpeta_conocida(real) or f"la carpeta {vista}"
    elif os.path.isfile(real):
        ext = os.path.splitext(real)[1].lstrip(".").lower()
        if ext not in EXT_ABRIBLES:
            return _r("no_permitido", "ruta", vista, "", "Ese archivo no lo abro: solo abro documentos, imágenes, audio y "
                      "vídeo (pdf, texto, png, jpg, mp3, mp4…), nunca programas ni guiones.")
        que_es = f"el documento {vista}"
    else:
        return _r("no_permitido", "ruta", vista, "", _MSG_RUTA)
    if _which("xdg-open"):
        args = ["xdg-open", real]
    elif _which("gio"):
        args = ["gio", "open", real]
    else:
        return _r("no_disponible", "ruta", vista, "", "No tengo con qué abrir carpetas en este ordenador (faltan xdg-open y "
                  "gio). No he abierto nada.")
    if not _lanzar(args):
        return _r("error", "ruta", vista, "", f"No he podido pedir a tu ordenador que abra {que_es}: el sistema no "
                  "ha arrancado el programa.")
    return _r("pedido", "ruta", vista, "", f"He pedido a tu ordenador que abra {que_es} con tu programa de siempre{_NO_VEO}.")


# ---------------------------------------------------------------- entender una frase

_NAV = (r"(?:google\s+chrome|chrome|chromium|mozilla\s+firefox|firefox|mozilla|microsoft\s+edge|edge|"
        r"brave(?:\s+browser)?|navegador(?:\s+web)?|web\s+browser|browser)")
_SITIO = (r"(?:google\s+(?:news|noticias|maps|mapas|images|imagenes|imatges)|you\s*tube|wikipedia|viquipedia|google|"
          r"noticias|noticies|news|mapas|mapes|maps|imagenes|imatges|images)")
_ART = r"(?:(?:el|la|los|las|els|les|the|mi|my)\s+|l')"
_V_ABRIR = r"(?:abre(?:me|nos)?|abrir(?:me)?|abra(?:s|me)?|abrime|obre(?:'m)?|obrir|obra|obras|obriu|open|launch|lanza(?:me)?|lanzar)"
_V_BUSCAR = (r"(?:busca(?:me|nos)?|buscar(?:me)?|busques|cerca(?:'m)?|cercar|cerques|search(?:\s+for)?|look\s+up|find)")
_SEP = r"(?:\s*[,;]\s*(?:y\s+|i\s+|and\s+)?|\s+(?:y\s+luego\s+|y\s+despues\s+|i\s+despres\s+|and\s+then\s+|y\s+|i\s+|and\s+|then\s+))"
_PREP = r"(?:en|a|in|on|desde|from|con|amb|with|using|usando|via)"

_RE_RELLENO = re.compile(r"^(?:hola|hey|hi|oye|ey|vale|bueno|ok|venga|porfa|por\s+favor|please|si\s+us\s+plau|siusplau|ara|"
                         r"ahora(?:\s+mismo)?|ya|now|pues|doncs|mira|escolta)\b[\s,.;:!-]*")
_RE_CORTESIA = re.compile(r"[\s,]*(?:por\s+favor|porfa|please|si\s+us\s+plau|siusplau|ahora\s+mismo|ahora|ara|now|"
                          r"gracias|gracies|thanks|thank\s+you)\s*$")
_RE_QUIERO = re.compile(r"^(?:te\s+pido|et\s+demano|quiero|necesito|me\s+gustaria|quisiera|vull|voldria|necessito|"
                        r"m'agradaria|i\s+want|i\s+need|i'd\s+like|i\s+would\s+like|i\s+wanna)\s+(?:que\s+)?"
                        r"(?:(?:you\s+)?to\s+|you\s+to\s+)?(?:(?:me|em)\s+)?")
_RE_CORTES = re.compile(r"^(?:(?:me|em)\s+)?(?:puedes|podrias|podeis|pots|podries|podeu|can\s+you|could\s+you|"
                        r"would\s+you|will\s+you|can\s+u)\s+(?:por\s+favor\s+)?(?:(?:me|em)\s+)?")
_RE_PREGUNTA = re.compile(r"^(?:que|quien|quienes|como|cual|cuales|donde|cuando|cuanto|cuantos|por\s+que|per\s+que|qui|"
                          r"com|quin|quina|quan|on|what|who|whom|how|why|which|where|when|is|are|does|do|did|should|"
                          r"whats|what's)\b")
_RE_VM = re.compile(r"\b(?:maquina|maquinas|maquines|vm|vms|mv|servidor|servidores|servidora|server|servers|cliente|"
                    r"clientes|client|clients|windows|win\d+|kali|ubuntu|debian|virtual\s+machine|guest|invitado|"
                    r"invitada|invitat|router|enrutador|switch)\b")
_RE_NEGACION = re.compile(r"\b(?:no|nunca|never|don't|dont|do\s+not|mai)\s+(?:me\s+|em\s+|lo\s+|la\s+)?"
                          r"(?:abras|abre|abrir|obris|obre|obrir|open|busques|busca|cerquis|cerca|search|lances|lanza|launch)\b")
_RE_A = re.compile(rf"^{_V_ABRIR}\s+(?:{_ART})?(?P<nav>{_NAV})\b{_SEP}{_V_BUSCAR}\s+(?P<q>.+)$")
_RE_B = re.compile(rf"^{_PREP}\s+(?:{_ART})?(?P<nav>{_NAV})\b[\s,;]*(?:y\s+|i\s+|and\s+)?{_V_BUSCAR}\s+(?P<q>.+)$")
_RE_C = re.compile(rf"^{_V_BUSCAR}\s+(?P<q>.+)$")
_RE_D = re.compile(rf"^{_V_ABRIR}\s+(?P<obj>.+)$")
_RE_PREFIJO = re.compile(rf"^{_PREP}\s+(?:{_ART})?(?:(?P<nav>{_NAV})|(?P<site>{_SITIO}))\b[\s,:]*"
                         r"(?:(?:sobre|acerca\s+de|about|for|de|per\s+a)\s+)?(?P<q>.*)$")
_RE_COLA = re.compile(rf"\s+{_PREP}\s+(?:{_ART})?(?:(?P<nav>{_NAV})|(?P<site>{_SITIO}))\s*$")
_RE_COLA_NAV = re.compile(rf"\s+{_PREP}\s+(?:{_ART})?(?P<nav>{_NAV})$")
_RE_CONJ = re.compile(r"(?:\s(?:y|i|e|and|then|luego|despues|despres|tambien|ademas|para|per\s+a)\s|[,;&]|[.!?]\s+\S)")
_RE_NOT1 = re.compile(r"^(?:(?:las|les|the|todas\s+las)\s+)?(?:(?:ultimas|ultimes|latest)\s+)?(?:noticias|noticies|news)"
                      r"(?:\s+(?:de\s+hoy|d'avui|de\s+avui|today|de\s+ultima\s+hora|del\s+dia|de\s+hui))?$")
_RE_NOT2 = re.compile(r"^(?:(?:las|les|the)\s+)?(?:(?:ultimas|ultimes|latest)\s+)?(?:noticias|noticies|news)\s+"
                      r"(?:(?:sobre|de|del|about|on|acerca\s+de)\s+|d')(?P<t>.+)$")
_RE_IMG = re.compile(r"^(?:imagenes|imatges|fotos|images|pictures)\s+(?:(?:de|del|of|about)\s+|d')(?P<t>.+)$")
_RE_RUTA = re.compile(r"^(?:carpeta|directorio|directori|folder|directory|documento|archivo|fichero|fitxer|document|"
                      r"arxiu|file)\s+(?:(?:de|del|of|the)\s+|d')?(?P<r>.+)$")
_RE_POSESIVO = re.compile(r"^(?:mis|mi|my|els\s+meus|les\s+meves|meus)\s+(?P<r>.+)$")
_RE_PAGINA = re.compile(r"^(?:pagina\s+web|pagina|web|sitio\s+web|sitio|website|site|web\s+page|page)\s+(?:de\s+|d'|of\s+)?")
_RE_DOMINIO = re.compile(r"^(?:https?://)?(?:[a-z0-9\-]+\.)+(?P<tld>[a-z]{2,})(?::\d+)?(?:[/?#].*)?$")
# Terminaciones de archivos y consolas que se oyen en una máquina virtual («abre services.msc», «abre nginx.conf»): un
# «nombre.ext» así no es una página web.
_EXT_ARCHIVO = frozenset("msc cpl conf cfg cnf ini html htm php yaml yml xml json toml log sql key pem crt ps1 sh bat "
                         "service py pkt".split())
_NO_TLD = EXT_ABRIBLES | _EXT_ARCHIVO | {"exe", "deb", "run", "jar", "desktop", "appimage", "js", "zip", "tar", "gz"}
# Un segundo pedido detrás de lo que se abre o se busca («… y explícamelo», «i explica…», «and tell me…»): lo decide el modelo.
_RE_SEGUNDO = re.compile(
    r"(?:(?:^|\s)(?:y|i|e|and|then|luego|despues|despres|ademas|tambien|tambe)\s+|[,;:]\s*|[.!?]\s+)"
    r"(?:(?:luego|despues|despres|then|tambien|tambe|ademas|please|por\s+favor|si\s+us\s+plau)\s+)*"
    r"(?:(?:me|em|nos|te)\s+)?"
    r"(?:explic(?:a|ar)(?:me|nos|lo|la|los|las|melo|mela)?|explique|expliques|explain|dime(?:lo)?|dinos|di|digues|digueu|"
    r"digam|cuent(?:ame|anos|alo)|conta'?m|resum(?:e|ir|eix)(?:me|lo|la|nos)?|haz(?:lo|me)?|fes|tell|summari[sz]e)"
    r"(?:'m|'ns|-m|-ns|-ho|-lo)?(?![a-z0-9])")
_SITIOS_WEB = {"google": "https://www.google.com", "youtube": "https://www.youtube.com", "you tube": "https://www.youtube.com",
               "wikipedia": "https://es.wikipedia.org", "viquipedia": "https://ca.wikipedia.org",
               "google maps": "https://www.google.com/maps", "google mapas": "https://www.google.com/maps",
               "google news": "https://news.google.com", "google noticias": "https://news.google.com"}
_INICIO = "https://www.google.com"


def _nav_de_texto(t):
    t = _plegar(t)
    for clave, corto in (("chromium", "chromium"), ("chrome", "chrome"), ("crome", "chrome"), ("firefox", "firefox"),
                         ("mozilla", "firefox"), ("edge", "edge"), ("brave", "brave")):
        if clave in t:
            return corto
    return ""


def _donde_de_texto(t):
    t = " ".join(_plegar(t).split())
    if "news" in t or "noticias" in t or "noticies" in t:
        return "noticias"
    if "tube" in t:
        return "youtube"
    if "wikipedia" in t:
        return "wikipedia"
    if "maps" in t or "mapas" in t or "mapes" in t:
        return "mapas"
    if "imagenes" in t or "imatges" in t or "images" in t:
        return "imagenes"
    return "google"


def _pedido(que, valor, donde="", navegador=""):
    return {"que": que, "valor": valor, "donde": donde, "navegador": navegador}


def _consulta(o, f, nav="", nombra=False):
    """Lo que viene después de «busca»: saca el sitio y el navegador (al principio o al final) y el texto buscado."""
    site = ""
    m = _RE_PREFIJO.match(f)
    if m:
        if m.group("nav") is not None:
            n = _nav_de_texto(m.group("nav"))
            if nav and n and n != nav:
                return None
            nav, nombra = nav or n, True
        else:
            site, nombra = _donde_de_texto(m.group("site")), True
        o, f = o[m.start("q"):], f[m.start("q"):]
    for _ in range(3):
        m = _RE_COLA.search(f)
        if not m:
            break
        if m.group("nav") is not None:
            n = _nav_de_texto(m.group("nav"))
            if nav and n and n != nav:
                return None
            nav, nombra = nav or n, True
        else:
            d = _donde_de_texto(m.group("site"))
            if site and d != site:
                return None
            site, nombra = d, True
        o, f = o[:m.start()], f[:m.start()]
    if not nombra:
        return None
    q_o = o.strip(" ,.;:!\"'«»")
    q_f = f.strip(" ,.;:!\"'«»")
    donde = site or "google"
    if donde in ("google", "noticias"):
        if _RE_NOT1.match(q_f):
            return _pedido("buscar", "", "noticias", nav)
        m = _RE_NOT2.match(q_f)
        if m:
            tema = q_o[m.start("t"):].strip(" ,.;:!\"'«»")
            return _pedido("buscar", tema, "noticias", nav) if tema else None
    if donde == "google":
        m = _RE_IMG.match(q_f)
        if m:
            tema = q_o[m.start("t"):].strip(" ,.;:!\"'«»")
            return _pedido("buscar", tema, "imagenes", nav) if tema else None
    if not q_o or len(q_o) > MAX_BUSQUEDA:
        return None
    return _pedido("buscar", q_o, donde, nav)


def _objeto(o, f):
    """Lo que viene después de «abre»: una página, un navegador, una carpeta o documento, o un programa."""
    f = f.strip(" ,.;:!\"'«»")
    o = o.strip(" ,.;:!\"'«»")
    if not f or _RE_CONJ.search(f):
        return None
    nav = ""
    m = _RE_COLA_NAV.search(f)
    if m:
        nav = _nav_de_texto(m.group("nav"))
        o, f = o[:m.start()], f[:m.start()]
    for _ in range(2):                                            # artículos
        m = re.match(rf"^(?:{_ART})", f)
        if not m:
            m = re.match(r"^(?:un|una|a|an)\s+", f)
        if not m:
            break
        o, f = o[m.end():], f[m.end():]
    if re.fullmatch(_NAV, f):                                     # «abre Chrome», «ábreme el navegador»
        return None if nav else _pedido("web", _INICIO, "", _nav_de_texto(f))
    m = _RE_PAGINA.match(f)
    if m:
        o, f = o[m.end():], f[m.end():]
    if " " not in f:                                              # una dirección: youtube.com, https://sitio.es/x
        m = _RE_DOMINIO.match(f)
        if m and m.group("tld") in _EXT_ARCHIVO and "/" not in f and not f.startswith(("http://", "https://", "www.")):
            return None                                           # «services.msc», «nginx.conf»: no es una página web
        if m and m.group("tld") not in _NO_TLD:
            u = url_valida(o)
            return _pedido("web", u, "", nav) if u else None
    if f in _SITIOS_WEB:
        return _pedido("web", _SITIOS_WEB[f], "", nav)
    if f == "navegador" or nav:
        return None
    m = _RE_RUTA.match(f)
    if m:
        r_o = o[m.start("r"):].strip(" \"'«»")
        clave = _clave_alias(r_o)
        return _pedido("ruta", _ALIAS_MOSTRAR[clave] if clave else r_o) if r_o else None
    m = _RE_POSESIVO.match(f)
    if m:
        clave = _clave_alias(m.group("r"))
        if clave:
            return _pedido("ruta", _ALIAS_MOSTRAR[clave])
    clave = _clave_alias(f)
    if clave:
        return _pedido("ruta", _ALIAS_MOSTRAR[clave])
    if " " not in f and ":" not in f and (f.startswith(("~", "/")) or "/" in f or os.path.splitext(f)[1].lstrip(".") in EXT_ABRIBLES):
        return _pedido("ruta", o)
    nombre_o, nombre_f = o, f                                     # un programa
    while True:
        m = re.match(r"^(?:programa|aplicacion|aplicacio|app|application|program)\s+(?:de\s+)?", nombre_f)
        if not m:
            break
        nombre_o, nombre_f = nombre_o[m.end():], nombre_f[m.end():]
    if not nombre_f or len(nombre_f) > 40 or len(nombre_f.split()) > 4 or not re.fullmatch(r"[\w .+'&\-]+", nombre_f):
        return None
    q = _sin_articulos(nombre_f)
    if q in _SIN or q in _CONOCIDOS:
        return _pedido("programa", nombre_o)
    e, p, _ = _buscar_programa(nombre_o)
    return _pedido("programa", nombre_o) if e is not None and p >= 60 else None


def _entender(texto):
    if not isinstance(texto, str) or not texto.strip() or len(texto) > MAX_TEXTO_PEDIDO:
        return None
    if any(ord(c) < 32 or ord(c) == 127 for c in texto):
        return None
    o = " ".join(texto.split()).replace("¿", "").replace("¡", "")
    pregunta = o.endswith("?") or "¿" in texto
    o = o.rstrip(" .!;?")
    f = _plegar(o)
    if _RE_VM.search(f):
        return None
    while True:                                                   # saludos y cortesías de delante y de detrás
        m = _RE_RELLENO.match(f) or _RE_CORTESIA.search(f)
        if not m:
            break
        if m.start() == 0:
            o, f = o[m.end():], f[m.end():]
        else:
            o, f = o[:m.start()], f[:m.start()]
    cortes = False
    for patron in (_RE_QUIERO, _RE_CORTES):
        m = patron.match(f)
        if m:
            cortes = cortes or patron is _RE_CORTES
            o, f = o[m.end():], f[m.end():]
    if (pregunta and not cortes) or _RE_PREGUNTA.match(f) or _RE_NEGACION.search(f) or f.startswith("no "):
        return None
    if _RE_SEGUNDO.search(f):
        return None
    m = _RE_A.match(f)
    if m:
        return _consulta(o[m.start("q"):], f[m.start("q"):], _nav_de_texto(m.group("nav")), True)
    m = _RE_B.match(f)
    if m:
        return _consulta(o[m.start("q"):], f[m.start("q"):], _nav_de_texto(m.group("nav")), True)
    m = _RE_C.match(f)
    if m:
        return _consulta(o[m.start("q"):], f[m.start("q"):])
    m = _RE_D.match(f)
    if m:
        return _objeto(o[m.start("obj"):], f[m.start("obj"):])
    return None


def entender(texto):
    """Reconocedor directo (sin modelo) de una frase del alumno en castellano, catalán o inglés:
    {"que": "web"|"buscar"|"programa"|"ruta", "valor", "donde", "navegador"}. None si no está claro, si es una
    pregunta, si habla de una máquina virtual o si es una búsqueda que no nombra ni el navegador ni un sitio."""
    try:
        return _entender(texto)
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------- ejecutar un pedido


def hacer(pedido, idioma="es"):
    """Ejecuta un pedido con la forma que devuelve `entender`. Con un pedido mal formado, «error»."""
    try:
        if not isinstance(pedido, dict):
            return _r("error", "", "", "", "El pedido no está bien formado. No he abierto nada.")
        que = pedido.get("que")
        valor, donde, nav = pedido.get("valor", ""), pedido.get("donde", ""), pedido.get("navegador", "")
        if not all(isinstance(x, str) for x in (valor, donde, nav)) or not isinstance(que, str):
            return _r("error", que if isinstance(que, str) else "", "", "", "El pedido no está bien formado. No he abierto nada.")
        if que == "web":
            return abrir_web(valor, nav)
        if que == "buscar":
            return buscar_web(valor, donde or "google", nav, idioma if idioma in IDIOMAS else "es")
        if que == "programa":
            return abrir_programa(valor, idioma if idioma in IDIOMAS else "es")
        if que == "ruta":
            return abrir_ruta(valor)
        return _r("error", _limpio(que, 20), "", "", "No sé hacer eso: solo puedo abrir páginas, búsquedas, programas, "
                  "carpetas o documentos. No he abierto nada.")
    except Exception:  # noqa: BLE001
        return _r("error", "", "", "", "Ha habido un fallo inesperado y no puedo asegurar que se haya abierto nada.")
