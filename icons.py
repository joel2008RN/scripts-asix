"""Encontrar un icono que no tiene texto.

La idea central: el propio sistema operativo sabe cómo se llama cada icono y lo dice
en el rótulo que aparece al dejar el ratón encima. Aquí está todo lo que no toca la VM:
entender la descripción, puntuar un rótulo, elegir candidatos y ordenarlos.
"""
import difflib
import re

import vm as vmlib

# Maneras de llamar a lo mismo en catalán, castellano e inglés (como salen en los rótulos de Windows y Ubuntu).
CONCEPTS = [
    ("paperera", "papelera", "papelera de reciclaje", "trash", "recycle bin", "rubbish bin"),
    ("configuracio", "configuracion", "ajustes", "ajustos", "parametres", "settings", "preferencias", "preferencies", "engranatge", "engranaje"),
    ("fitxers", "archivos", "files", "explorador de archivos", "explorador de fitxers", "file explorer", "carpetes", "carpetas", "nautilus"),
    ("terminal", "consola", "simbolo del sistema", "cmd", "command prompt"),
    ("tancar", "tanca", "cerrar", "close"),
    ("minimitzar", "minimitza", "minimizar", "minimize"),
    ("maximitzar", "maximitza", "maximizar", "maximize", "restaurar", "restaura", "restore"),
    ("cerca", "cercar", "buscar", "busqueda", "search", "lupa"),
    ("inici", "inicio", "start", "menu inicio", "menu d'inici"),
    ("aplicacions", "aplicaciones", "mostrar aplicaciones", "mostra les aplicacions", "show applications", "apps"),
    ("xarxa", "red", "network", "internet", "acceso a internet", "conexion"),
    ("so", "sonido", "volum", "volumen", "sound", "volume", "altavoces", "altaveus", "speakers"),
    ("ajuda", "ayuda", "help"),
    ("actualitzar", "actualitza", "actualizar", "refresh", "reload", "recargar", "torna a carregar"),
    ("enrere", "atras", "back", "anterior"),
    ("endavant", "adelante", "forward", "siguiente"),
    ("desar", "desa", "guardar", "save"),
    ("eliminar", "elimina", "suprimir", "suprimeix", "borrar", "delete", "remove"),
    ("propietats", "propiedades", "properties"),
    ("nou", "nova", "nuevo", "nueva", "new", "afegir", "afegeix", "anadir", "agregar", "add"),
    ("imprimir", "imprimeix", "print"),
    ("copiar", "copia", "copy"),
    ("enganxar", "enganxa", "pegar", "paste"),
    ("retallar", "retalla", "cortar", "cut"),
    ("desfer", "desfes", "deshacer", "undo"),
    ("menu", "menu principal", "mes opcions", "mas opciones", "more options", "hamburguesa"),
    ("pestanya", "pestana", "tab"),
    ("navegador", "firefox", "microsoft edge", "edge", "chrome", "browser"),
    ("botiga", "tienda", "centro de aplicaciones", "centre d'aplicacions", "app center", "microsoft store", "software"),
    ("notificacions", "notificaciones", "notifications", "centro de actividades", "action center"),
    ("vista de tasques", "vista de tareas", "task view"),
    ("exportar", "exporta", "exportar lista", "export"),
    ("apagar", "apaga", "atura", "power", "shut down", "energia", "inicio/apagado"),
    ("usuari", "usuario", "user", "compte", "cuenta", "account"),
    ("amunt", "arriba", "subir", "up", "puja un nivell", "subir un nivel"),
]
STOP = {"de", "del", "la", "el", "les", "los", "las", "els", "icona", "icono", "icon", "boto", "boton", "button", "d", "l",
        "a", "al", "en", "per", "para", "the", "of", "que", "amb", "con", "un", "una", "simbol", "simbolo",
        "finestra", "ventana", "window", "creu", "cruz", "petit", "petita", "pequeno", "pequena", "barra"}
ZONES = {"top": ("amunt", "dalt", "arriba", "superior", "top", "up"), "bottom": ("avall", "baix", "abajo", "inferior", "bottom", "down"),
         "left": ("esquerra", "izquierda", "left"), "right": ("dreta", "derecha", "right"),
         "centre": ("centre", "centro", "center", "mig", "medio", "middle")}


def words(s):
    # «símbolo del sistema» es un nombre propio: sin esto se quedaba en «sistema» y cualquier «Sistema» era la terminal
    text = re.sub(r"\bsimbol[o]? del sistema\b", "cmd", vmlib.norm(s))
    return [w for w in re.findall(r"[a-z0-9]+", text) if w not in STOP and (len(w) > 1 or w.isdigit())]


def _groups():
    """Cada nombre conocido (ya sin artículos ni acentos) → todos los de su grupo, él primero."""
    table = {}
    for group in CONCEPTS:
        terms = list(dict.fromkeys(" ".join(words(t)) for t in group if words(t)))
        for t in terms:
            table.setdefault(t, tuple([t] + [o for o in terms if o != t]))
    return table


_GROUP = _groups()


def pieces(text):
    """Trocea un nombre en conceptos conocidos (el más largo primero: «centro de aplicaciones» antes que
    «aplicaciones») y palabras sueltas. Devuelve [(trozo, conocido)]."""
    toks, out, i = words(text), [], 0
    while i < len(toks):
        for n in (4, 3, 2, 1):
            term = " ".join(toks[i:i + n])
            if i + n <= len(toks) and term in _GROUP:
                out.append((term, True))
                i += n
                break
        else:
            out.append((toks[i], False))
            i += 1
    return out


def expand(desc):
    """Todas las maneras de decir lo que se busca: las alternativas con «|» y las mismas con cada sinónimo conocido.

    El sinónimo sustituye a su trozo dentro de la frase («usuari nou» → «usuario nuevo»), nunca la frase entera:
    así «usuario nuevo» no se confunde con «nueva terminal»."""
    out = []
    for alt in str(desc).split("|"):
        variants = [""]
        for term, known in pieces(alt):
            options = _GROUP[term] if known else (term,)
            variants = [(v + " " + o).strip() for v in variants for o in options][:400]
        out += [v for v in variants if v and v not in out]
    return out


def _close(a, b):
    if a == b:
        return 1.0
    if min(len(a), len(b)) < 4:
        return 0.0
    r = difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()
    return r if r >= 0.8 else 0.0


def score(desc, label):
    """De 0 a 1: cuánto se parece un rótulo leído en pantalla a lo que se busca."""
    lab = words(re.sub(r"\([^)]*\)?", " ", str(label)))      # sin el atajo entre paréntesis: «Actualizar (Ctrl+R)»
    if not lab:
        return 0.0
    best = 0.0
    for alt in expand(desc):
        want = alt.split()
        hits = [max(_close(w, t) for t in lab) for w in want]
        recall = sum(hits) / len(want)
        if recall < 0.99 and not (len(want) >= 3 and recall >= 0.66):
            continue
        precision = min(1.0, sum(1 for h in hits if h) / len(lab))     # un rótulo con mucho texto de más vale menos
        best = max(best, recall * (0.72 + 0.28 * precision))
    return round(best, 3)


def parse_zone(text):
    """«dalt dreta», «abajo», «left»… → conjunto de zonas."""
    got = set()
    for w in re.findall(r"[a-z]+", vmlib.norm(text or "")):
        for zone, names in ZONES.items():
            if w in names:
                got.add(zone)
    return got


def in_zone(box, zone, size):
    w, h = size
    cx, cy = (box["x"] + box["w"] / 2) / w, (box["y"] + box["h"] / 2) / h
    return not (("top" in zone and cy > 0.4) or ("bottom" in zone and cy < 0.6) or ("left" in zone and cx > 0.4)
                or ("right" in zone and cx < 0.6) or ("centre" in zone and not (0.2 <= cx <= 0.8 and 0.2 <= cy <= 0.8)))


def complete(boxes):
    """Añade los iconos que faltan en una fila o columna regular (el seleccionado suele escaparse al detector)."""
    out = [dict(b) for b in boxes]
    for axis, other, size in (("y", "x", "h"), ("x", "y", "w")):
        osize = "w" if size == "h" else "h"
        groups = []
        for b in sorted(boxes, key=lambda b: b[other] + b[osize] / 2):
            c = b[other] + b[osize] / 2
            if groups and abs(groups[-1][0] - c) <= 7:
                groups[-1][1].append(b)
            else:
                groups.append([c, [b]])
        for c, g in groups:
            if len(g) < 3:
                continue
            g.sort(key=lambda b: b[axis])
            centres = [b[axis] + b[size] / 2 for b in g]
            gaps = sorted(q - p for p, q in zip(centres, centres[1:]))
            pitch = gaps[len(gaps) // 2] if len(gaps) % 2 else gaps[max(0, len(gaps) // 2 - 1)]
            if not 14 <= pitch <= 120:
                continue
            side = sorted(b[size] for b in g)[len(g) // 2]
            oside = sorted(b[osize] for b in g)[len(g) // 2]
            for p, q in zip(centres, centres[1:]):
                k = round((q - p) / pitch)
                if k in (2, 3) and abs((q - p) - k * pitch) <= pitch * 0.18:
                    for j in range(1, k):
                        nb = {axis: p + j * (q - p) / k - side / 2, other: c - oside / 2, size: side, osize: oside, "guess": True}
                        if not any(abs(nb["x"] - o["x"]) < 10 and abs(nb["y"] - o["y"]) < 10 for o in out):
                            out.append(nb)
    out.sort(key=lambda b: (round(b["y"] / 24), b["x"]))
    for n, b in enumerate(out, 1):
        b["n"] = n
    return out


def lined_up(boxes):
    """Números de los candidatos que forman fila o columna con otros dos: barras de herramientas, de tareas y docks."""
    got = set()
    for b in boxes:
        cx, cy = b["x"] + b["w"] / 2, b["y"] + b["h"] / 2
        row = [o for o in boxes if abs(o["y"] + o["h"] / 2 - cy) <= 7]
        col = [o for o in boxes if abs(o["x"] + o["w"] / 2 - cx) <= 7]
        if len(row) >= 3 or len(col) >= 3:
            got.add(b["n"])
    return got


def order(boxes, size, zone=(), near=None):
    """En qué orden conviene mirar los candidatos: primero cerca de donde estaba la otra vez, luego las barras."""
    pool = [b for b in boxes if in_zone(b, set(zone), size)] if zone else list(boxes)
    # la esquina de arriba a la izquierda abre «Actividades» en Ubuntu con solo acercar el ratón
    pool = [b for b in pool if not (b["x"] + b["w"] / 2 < 8 and b["y"] + b["h"] / 2 < 8)]
    bars = lined_up(boxes)

    def key(b):
        cx, cy = b["x"] + b["w"] / 2, b["y"] + b["h"] / 2
        dist = ((cx - near[0]) ** 2 + (cy - near[1]) ** 2) ** 0.5 if near else 0
        return (0 if near and dist < 90 else 1, 0 if b["n"] in bars else 1, dist if near else 0, b["n"])
    return sorted(pool, key=key)


def box_at(boxes, x, y, side=36):
    """El candidato que hay bajo un punto (donde ha hecho clic el alumno), o un cuadrado alrededor si no hay ninguno."""
    inside = [b for b in boxes if b["x"] - 4 <= x <= b["x"] + b["w"] + 4 and b["y"] - 4 <= y <= b["y"] + b["h"] + 4]
    if inside:
        return min(inside, key=lambda b: b["w"] * b["h"])
    return {"x": int(x - side / 2), "y": int(y - side / 2), "w": side, "h": side, "n": 0}


# ---------------------------------------------------------------- en inglés, para el ojo local

# El modelo que mira la pantalla entiende mucho mejor los nombres en inglés (medido: del 63 % al 90 % de aciertos).
# Por cada grupo de CONCEPTS (su primer término) el nombre inglés habitual, y algunos términos con nombre propio.
ENGLISH = {
    "paperera": "Trash", "papelera de reciclaje": "Recycle Bin", "recycle bin": "Recycle Bin", "configuracio": "Settings",
    "fitxers": "Files", "explorador de archivos": "File Explorer", "explorador de fitxers": "File Explorer",
    "file explorer": "File Explorer", "terminal": "Terminal", "simbolo del sistema": "Command Prompt",
    "command prompt": "Command Prompt", "tancar": "Close", "minimitzar": "Minimize", "maximitzar": "Maximize",
    "restaurar": "Restore", "restaura": "Restore", "restore": "Restore", "cerca": "Search", "inici": "Start",
    "aplicacions": "Show Applications", "xarxa": "Network", "so": "Volume", "ajuda": "Help", "actualitzar": "Refresh",
    "enrere": "Back", "endavant": "Forward", "desar": "Save", "eliminar": "Delete", "propietats": "Properties",
    "nou": "New", "afegir": "Add", "afegeix": "Add", "anadir": "Add", "agregar": "Add", "add": "Add",
    "imprimir": "Print", "copiar": "Copy", "enganxar": "Paste", "retallar": "Cut", "desfer": "Undo", "menu": "Menu",
    "pestanya": "Tab", "navegador": "Web browser", "firefox": "Firefox", "microsoft edge": "Microsoft Edge",
    "edge": "Microsoft Edge", "chrome": "Chrome", "botiga": "App Center", "microsoft store": "Microsoft Store",
    "notificacions": "Notifications", "vista de tasques": "Task View", "exportar": "Export",
    "exportar lista": "Export List", "apagar": "Power", "usuari": "User", "amunt": "Up",
    "subir un nivel": "Up One Level", "puja un nivell": "Up One Level",
}
_EN = {}
for _group in CONCEPTS:
    for _term in _group:
        _EN[" ".join(words(_term))] = ENGLISH.get(_term) or ENGLISH[_group[0]]


def english(desc):
    """El nombre en inglés de lo que se busca, con la tabla. Devuelve (texto, calidad): 2 si la tabla tiene el nombre
    entero, 1 si lo ha traducido trozo a trozo (el orden puede quedar raro: mejor que lo traduzca el modelo) y
    0 si algún trozo no se ha sabido traducir."""
    best = ("", 0)
    for alt in str(desc).split("|"):
        parts = pieces(alt)
        if not parts:
            continue
        text = " ".join(_EN[t] if known else t for t, known in parts)
        quality = 0 if not all(known for _, known in parts) else 2 if len(parts) == 1 else 1
        if quality > best[1] or not best[0]:
            best = (text, quality)
        if quality == 2:
            break
    return best


def zone_english(zone):
    """«dalt dreta» → « at the top right of the screen», para decírselo al modelo."""
    v = "top" if "top" in zone else "bottom" if "bottom" in zone else ""
    h = "left" if "left" in zone else "right" if "right" in zone else ""
    where = " ".join(x for x in (v, h) if x) or ("center" if "centre" in zone else "")
    return f" at the {where} of the screen" if where else ""


def spot_at(spots, x, y):
    """El sitio ya propuesto por el ojo que contiene este punto (cada mirada que cae en él es un voto), o None."""
    for s in spots:
        b = s["box"]
        if b["x"] - 6 <= x <= b["x"] + b["w"] + 6 and b["y"] - 6 <= y <= b["y"] + b["h"] + 6:
            return s
    return None


def blind_pick(spots, looks):
    """Qué hacer con lo que señala el ojo cuando ningún rótulo lo confirma. Devuelve (seguro, quizá):

    «seguro» es la caja a la que se puede ir sin preguntar: ahí el sistema no da nombre (si diera otro, es otra cosa),
    han caído las dos miradas de la pregunta principal y alguna más. Medido con 114 iconos: acierta 8 de cada 10.
    «quizá» es la que vale la pena enseñarle al alumno para que diga si es esa."""
    if not spots:
        return None, None
    top = max(spots, key=lambda s: (s["main"], s["votes"]))
    if top["label"]:
        return None, None
    sure = top["main"] >= 2 and top["votes"] >= min(3, looks)
    return (top["box"] if sure else None), (top["box"] if top["votes"] >= 2 else None)


# ---------------------------------------------------------------- botones de ventana

# Los botones de cerrar, minimizar y maximizar no se buscan con el ratón: si hay varias ventanas a la vista no hay forma
# segura de saber cuál es la de delante (se probó reconocerlos por su dibujo y elegía la ventana de detrás).
# El teclado sí actúa siempre sobre la ventana activa.
WINDOW = {"close": ("cerrar", "tancar", "close"), "minimize": ("minimizar", "minimitzar", "minimize"),
          "maximize": ("maximizar", "maximitzar", "maximize")}
WINDOW_KEYS = {"close": {"linux": "alt+F4", "windows": "alt+F4"}, "maximize": {"linux": "super+up", "windows": "super+up"},
               "minimize": {"linux": "super+h", "windows": "super+down"}}


def window_key(desc, os_kind):
    """La tecla que hace lo mismo que el botón de ventana pedido («Tancar» → alt+F4), o None si no es un botón de ventana."""
    alts = expand(desc)
    for kind, names in WINDOW.items():
        if any(a in names for a in alts):
            return WINDOW_KEYS[kind]["windows" if os_kind == "windows" else "linux"]
    return None
