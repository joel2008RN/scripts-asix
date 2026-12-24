"""Rescate: qué probar cuando un paso no encuentra en la pantalla el texto que busca.

Aquí solo hay lógica que no toca la VM (se puede probar sin ella). El motor (`recover.Recovery.unstick`) sube la escalera:

    mismo     el mismo botón escrito con otras palabras o en otro idioma («Desa» = «Guardar»)
    ventana   lo que se busca está en la ventana de detrás (Alt+Tab)
    espera    la orden aún no ha acabado: se espera otra vez lo mismo (solo en espera_text)
    lista     está más abajo o más arriba en la lista (rueda del ratón)
    menu      es una entrada de un menú que está cerrado (se abren uno a uno)
    escape    algo lo tapa: un aviso, el menú Inicio, la vista de tareas (Escape)

Cada peldaño se comprueba solo: si después se ve el texto buscado, vale; si no, se deshace y se pasa al siguiente.
Escape es el único que no se puede deshacer: va el último y, con el alumno delante, se le ofrece en vez de hacerlo. Y
solo se pulsa si lo de delante puede ser algo que tapa: si es una ventana o un diálogo de la práctica, no (lo decide la
IA; ver `recover.Recovery.escape_risk`).
En los pasos de formulario (omple, marca) no se usa: cerraría el formulario con lo ya escrito.

Se probó dejar que el modelo local decidiera qué hacer mirando la pantalla (16 fallos reales en Windows): acertó
3 de los 9 que no había visto y cambiaba de respuesta según cómo se le preguntara. Por eso aquí solo traduce nombres.
"""
import re

import ai
import vm as vmlib

CLICK_STEPS = ("clic_text", "doble_clic_text", "clic_dret_text")
FORM_STEPS = ("omple", "marca", "desmarca")
TEXT_STEPS = CLICK_STEPS + FORM_STEPS + ("espera_text",)      # pasos que buscan un texto (su primer argumento)

LADDER = {"clic": ("mismo", "ventana", "lista", "menu", "escape"), "form": ("mismo", "ventana", "lista"),
          "espera": ("mismo", "ventana", "espera")}

# nombres habituales de los menús de arriba de una ventana, en castellano, catalán e inglés (ya sin acentos)
MENUS = {"archivo", "edicion", "editar", "ver", "formato", "ayuda", "accion", "herramientas", "insertar", "ventana",
         "opciones", "maquina", "dispositivos", "marcadores", "historial", "favoritos", "terminal", "pestanas", "buscar",
         "fitxer", "edita", "visualitza", "format", "ajuda", "accio", "eines", "insereix", "finestra", "cerca",
         "file", "edit", "view", "help", "action", "tools", "insert", "window", "tabs", "bookmarks", "history", "search"}
_BY_LENGTH = sorted(MENUS, key=len, reverse=True)


def ladder(fn):
    """Los peldaños que tienen sentido para ese tipo de paso (ninguno si no busca un texto)."""
    if fn not in TEXT_STEPS:
        return ()
    return LADDER["clic" if fn in CLICK_STEPS else "form" if fn in FORM_STEPS else "espera"]


# El mismo botón o apartado en catalán, castellano e inglés, tal como lo escriben Windows y GNOME. Solo equivalencias
# exactas: esta tabla decide dónde se hace clic, así que nada de parecidos («Energía» no es «Apagar»).
SAME = [
    ("desa", "guardar", "save"), ("anomena i desa", "guardar como", "save as"), ("cancel·la", "cancelar", "cancel"),
    ("d'acord", "accepta", "aceptar", "ok", "accept"), ("tanca", "cerrar", "close"), ("següent", "siguiente", "next"),
    ("enrere", "atrás", "back"), ("finalitza", "finalizar", "finish"), ("aplica", "aplicar", "apply"),
    ("continua", "continuar", "continue"), ("surt", "salir", "exit", "quit"), ("obre", "abrir", "open"),
    ("fitxer", "archivo", "file"), ("edita", "editar", "edición", "edit"), ("visualitza", "ver", "view"),
    ("ajuda", "ayuda", "help"), ("eines", "herramientas", "tools"), ("propietats", "propiedades", "properties"),
    ("imprimeix", "imprimir", "print"), ("copia", "copiar", "copy"), ("enganxa", "pegar", "paste"), ("retalla", "cortar", "cut"),
    ("cerca", "buscar", "search"), ("selecciona", "seleccionar", "select"), ("examina", "examinar", "browse"),
    ("afegeix", "agregar", "añadir", "add"), ("suprimeix", "elimina", "eliminar", "suprimir", "delete"),
    ("canvia el nom", "cambiar nombre", "cambiar el nombre", "rename"), ("carpeta nova", "nueva carpeta", "new folder"),
    ("instal·la", "instalar", "install"), ("desinstal·la", "desinstalar", "uninstall"), ("actualitza", "actualizar", "update"),
    ("configuració", "configuración", "settings"), ("sistema", "system"), ("usuaris", "usuarios", "users"),
    ("comptes", "cuentas", "accounts"), ("grups", "grupos", "groups"), ("xarxa", "red", "network"),
    ("xarxa i internet", "red e internet", "network and internet", "network & internet"),
    ("aplicacions", "aplicaciones", "applications", "apps"), ("privadesa", "privacidad", "privacy"), ("so", "sonido", "sound"),
    ("pantalles", "pantallas", "displays"), ("energia", "energía", "power"), ("teclat", "teclado", "keyboard"),
    ("ratolí", "ratón", "mouse"), ("impressores", "impresoras", "printers"), ("data i hora", "fecha y hora", "date and time", "date & time"),
    ("quant a", "acerca de", "about"), ("tallafoc", "firewall", "cortafuegos"), ("tauler de control", "panel de control", "control panel"),
    ("aquest equip", "este equipo", "this pc"), ("paperera", "papelera", "papelera de reciclaje", "trash", "recycle bin"),
    ("baixades", "descargas", "downloads"), ("escriptori", "escritorio", "desktop"), ("documents", "documentos"),
    ("imatges", "imágenes", "pictures"), ("contrasenya", "contraseña", "password"), ("nom", "nombre", "name"),
    ("nom d'usuari", "nombre de usuario", "username", "user name"), ("opcions avançades", "opciones avanzadas", "advanced options"),
]
_SMALL = {"de", "del", "d", "la", "el", "l", "les", "los", "las", "els", "i", "y", "e", "a", "en", "and", "the", "of"}
# Los textos de riesgo (borrar, formatear, apagar, un «Sí» a secas…) son UNA sola lista, la de `ai.risky`: la IA y el
# rescate dicen lo mismo. Un nombre que venga del modelo nunca vale si es de riesgo: un error suyo aquí haría daño.
RISKY = ai._RISK_WORDS


AUTH = re.compile(r"autenticacion (necesaria|requerida)|(necesita|requiere) autenticacion|authentication (is )?(required|needed)|"
                  r"cal autenticacio|autenticacio necessaria|necessita autenticacio")


def asks_auth(items):
    """True si la pantalla muestra la ventana que pide la contraseña para dar permiso (la de Ubuntu). Eso es del alumno."""
    return any(AUTH.search(vmlib.norm(it["text"])) for it in items)


def key(text):
    """Un rótulo reducido a sus palabras, sin acentos, artículos ni orden: «Usuari nou...» y «nou usuari» dan lo mismo."""
    return tuple(sorted(w for w in re.findall(r"[a-z0-9]+", vmlib.norm(str(text))) if w not in _SMALL))


def squash(text):
    """El rótulo con todas las letras seguidas: el lector a veces pega las palabras («Privacidadyseguridad», «Acercade»)."""
    return "".join(re.findall(r"[a-z0-9]+", vmlib.norm(str(text))))


def _table():
    table = {}
    for group in SAME:
        keys = {key(t) for t in group}
        for k in keys:
            table[k] = table.get(k, set()) | keys
    return table


_SAME = _table()


def same(wanted, items, extra=()):
    """El texto de la pantalla que dice lo mismo que «wanted» en otro idioma: (tal como se ha leído, nombre limpio) o None.

    Usa la tabla de equivalencias y, en «extra», la traducción que haya dado el modelo. Tiene que ser un rótulo con
    esas mismas palabras y ninguna más: «File» no vale para «File Finder», ni «Configuración» para «Sistema»."""
    asked = {key(q) for q in str(wanted).split("|")} - {()}
    group = set().union(*(_SAME.get(k, set()) for k in asked)) - asked if asked else set()
    names = [t[:1].upper() + t[1:] for g in SAME for t in g if key(t) in group]      # lo que ya se buscó y no estaba, fuera
    names += [n for n in extra if key(n) and key(n) not in asked and not ai.risky(n)]
    by_key, glued = {key(n): n for n in reversed(names)}, {squash(n): n for n in reversed(names)}
    for it in sorted(items, key=lambda t: (t["y"], t["x"])):
        text = it["text"].strip()
        if 2 <= len(text) <= 60:
            name = by_key.get(key(text)) or glued.get(squash(text))
            if name:
                return text, name
    return None


def _split(word):
    """Trocea una palabra pegada por el lector («archivoedicion») en nombres de menú: [(inicio, fin)] o []."""
    out, pos = [], 0
    while pos < len(word):
        name = next((m for m in _BY_LENGTH if word.startswith(m, pos)), None)
        if not name:
            return []
        out.append((pos, pos + len(name)))
        pos += len(name)
    return out


def menu_bar(items):
    """Los menús de arriba de la ventana de delante: [(nombre, x, y)] de izquierda a derecha, o [] si no hay barra.

    Una barra de menús es un renglón corto con tres o más nombres de menú («Archivo Edición Formato Ver Ayuda»).
    El lector a veces los pega («ArchivoEdicion Formato»): se separan."""
    rows = []
    for it in sorted(items, key=lambda t: (t["y"], t["x"])):
        row = next((r for r in rows if abs(r[0]["y"] - it["y"]) <= max(6, it["h"] * 0.5)), None)
        if row is None:
            rows.append([it])
        else:
            row.append(it)
    best, best_known = [], 0
    for row in rows:
        row = _bar_part(row)
        found, known, letters = [], 0, 0
        for it in row:
            text = vmlib.norm(it["text"])
            for m in re.finditer(r"[a-z]{2,}", text):
                word, parts = m.group(0), None
                letters += len(word)
                if word in MENUS:
                    parts = [(0, len(word))]
                elif len(word) >= 6:
                    parts = _split(word)
                if parts:
                    known += len(word)
                for a, b in parts or [(0, len(word))]:
                    centre = (m.start() + (a + b) / 2) / max(len(text), 1)
                    found.append((word[a:b], it["x"] + it["w"] * centre, it["y"] + it["h"] / 2, bool(parts)))
        names = sum(1 for f in found if f[3])
        if names >= 3 and known >= 0.6 * letters and names > best_known:
            best, best_known = found, names
    return [(name, x, y) for name, x, y, _ in sorted(best, key=lambda f: f[1]) if len(name) >= 3][:12]


def _bar_part(row):
    """De un renglón de la pantalla, el tramo seguido que empieza por un nombre de menú (lo de más lejos es otra cosa)."""
    row = sorted(row, key=lambda t: t["x"])
    for n, it in enumerate(row):
        first = re.match(r"[a-z]+", vmlib.norm(it["text"]))
        if not first or not (first.group(0) in MENUS or _split(first.group(0))):
            continue
        part = [it]
        for nxt in row[n + 1:]:
            if nxt["x"] - (part[-1]["x"] + part[-1]["w"]) > 6 * max(part[-1]["h"], 10):      # un hueco grande: ya no es la barra
                break
            part.append(nxt)
        return part
    return []


def lists(items, size):
    """Las listas que se ven en pantalla: columnas de cuatro o más textos que empiezan a la misma altura de izquierda.
    Devuelve [(x, y, borde izquierdo)], un punto dentro de cada una, la más larga primero. Las columnas de una misma
    tabla (nombre, fecha, tipo…) cuentan como una sola lista: sus renglones están a la misma altura."""
    w, _ = size
    tol, cols = max(8, w * 0.006), []
    for it in sorted(items, key=lambda t: t["x"]):
        if len(it["text"].strip()) < 2:
            continue
        col = next((c for c in cols if abs(c[0]["x"] - it["x"]) <= tol), None)
        if col is None:
            cols.append([it])
        else:
            col.append(it)
    cols = sorted((c for c in cols if len(c) >= 4), key=len, reverse=True)

    def rows(col):
        return [it["y"] + it["h"] / 2 for it in col]

    picked = []
    for col in cols:
        ys = rows(col)
        same = any(sum(1 for y in ys if any(abs(y - o) <= 4 for o in rows(p))) >= 0.6 * len(ys) for p in picked)
        if not same:
            picked.append(col)
    out = []
    for col in picked[:3]:
        mid = sorted(col, key=lambda t: t["y"])[len(col) // 2]
        out.append((mid["x"] + min(mid["w"] / 2, 40), mid["y"] + mid["h"] / 2, mid["x"]))
    return out


def same_rows(a, b, left=None, width=1280):
    """Dos lecturas de la pantalla en las que los textos de antes siguen a la misma altura: la lista no se ha movido
    (lo que ha cambiado será un cartelito del ratón o un resaltado). Con «left» se miran solo los textos de esa
    columna, que son los que se moverían."""
    column = [t for t in a if left is not None and abs(t["x"] - left) <= max(8, width * 0.006)]
    a = column if len(column) >= 3 else a
    if not a:
        return not b
    spots = {}
    for t in b:
        spots.setdefault(vmlib.norm(t["text"]), []).append(t["y"])
    still = sum(1 for t in a if any(abs(t["y"] - y) <= 4 for y in spots.get(vmlib.norm(t["text"]), ())))
    return still >= 0.8 * len(a)


def scroll_points(items, size, last=None, box=None):
    """Dónde poner el ratón para girar la rueda: [(x, y, borde izquierdo de la lista o None)]. Encima de cada lista
    que se ve; si no se ve ninguna, donde fue el último clic y el centro de la pantalla. Con `box` (la ventana con la que
    se trabaja: x0, y0, x1, y1), todo dentro de ella: solo cuentan sus textos, y nunca se gira sobre otra ventana (la
    tira de una terminal de detrás que asoma al lado también es una «lista», y girar ahí mueve su historial)."""
    if box:
        items = [it for it in items if box[0] <= it["x"] + it["w"] / 2 <= box[2] and box[1] <= it["y"] + it["h"] / 2 <= box[3]]
    found = lists(items, size)
    if found:
        return found
    w, h = size
    x0, y0, x1, y1 = box or (0, 0, w, h)
    out = [(*last, None)] if last and 0.05 * w <= last[0] <= 0.95 * w and 0.15 * h <= last[1] <= 0.9 * h else []
    out = [p for p in out if x0 <= p[0] <= x1 and y0 <= p[1] <= y1]
    return out + [(x0 + (x1 - x0) * 0.5, y0 + (y1 - y0) * 0.55, None)]
