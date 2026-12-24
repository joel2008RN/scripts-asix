"""Volver atrás sin romper nada: las piezas puras de la rectificación (sin motor y sin máquina; solo capturas y textos leídos).

Cuando una acción de ventana abre algo que no tocaba, el motor (rectify.py) mira aquí tres cosas: QUÉ ha pasado (`kind`, a
partir de la captura de antes y la de ahora), CON QUÉ se puede deshacer sin riesgo (la lista cerrada `MOVES`, el botón de
cancelar `cancel_button` y el cerrojo de Alt+F4 `may_close`) y si la pantalla YA ha vuelto a estar como antes (`is_back`).
Además, las frases que se enseñan al alumno (`what`) y una comparación de palabras (`shared_word`).

Reglas de todo el archivo:
- La caja de `gui.front` sirve para decidir; su título NUNCA (medido: en el caso real decía «Region e idioma» sobre el
  diálogo «Shell segura»). El título bueno sale de los textos que no estaban antes.
- Ante la duda, la clase que menos toca: es peor deshacer a ciegas que no hacer nada.
Con las máquinas de mentira (capturas que no son imágenes) `_effect` y `_changed` de steps_gui comparan los bytes.
"""
import difflib
import re

import ai
import gui
import ocr
import screen
import steps_gui

# los botones que se pueden pulsar para volver atrás (comparados enteros, tras `ocr.fold`): ninguno acepta, guarda ni borra
CANCEL = ("cancelar", "cancel", "cancel·la", "cancel·lar", "cerrar", "close", "tancar", "tanca", "ahora no", "más tarde",
          "not now", "later", "ara no", "més tard")
# los botones de aceptar de una hoja de Propiedades (solo para reconocerla: nunca se pulsan)
OK_WORDS = ("aceptar", "acceptar", "accept", "ok", "d'acord", "aplicar", "aplica", "apply")
CLOSE_MARKS = ("×", "x", "✕", "✖")      # el botón de cerrar de una barra de título, leído como texto
# palabras del título de una terminal: una ventana así no se cierra nunca con Alt+F4 (puede ser la de la app o la del alumno)
TERM_WORDS = ("terminal", "cmd", "powershell", "simbolo del sistema", "konsole", "xterm")
# teclas que cierran o confirman: lo que hacen no se deshace, así que de ellas no se guarda foto
CLOSE_KEYS = ("alt+f4", "ctrl+w", "ctrl+q", "escape", "esc", "return", "enter")
SURFACE = ("menu", "dialog", "window", "focus")             # se ha abierto (o puesto delante) algo encima
KINDS = ("student", "nothing", "menu", "dialog", "window", "focus", "toggle", "value", "text", "closed", "navigate", "minor",
         "unknown")
# LA LISTA CERRADA: lo único que se hace para volver atrás de cada clase, en este orden (§6). «cancel» = el botón de
# `cancel_button`; «alt+f4» solo si `may_close`; «click_same» = un clic en el mismo control (`toggle0`); «wheel_back» = la
# rueda al revés en el mismo sitio; «clear_field» = clic en el campo VACÍO de antes, ctrl+a y BackSpace; «reopen» = repetir
# UNA vez el último `obre`. Lo que no está aquí no se pulsa: navigate, unknown y student no tienen movimientos.
# (segundo añadido, I: el diálogo con barra propia que Escape no cierra y sin «Cancelar» admite UN Alt+F4 con `may_close`)
MOVES = {"menu": ("escape", "escape"), "dialog": ("escape", "cancel", "alt+f4", "escape"),
         "window": ("escape", "cancel", "alt+f4"),
         "focus": ("alt+tab",), "toggle": ("click_same",), "value": ("wheel_back",), "text": ("clear_field",),
         "closed": ("reopen",), "navigate": (), "unknown": (), "student": (), "minor": (), "nothing": ()}
KEYS = ("escape", "alt+tab", "alt+f4", "ctrl+a", "backspace")      # las únicas teclas que se pulsan al volver atrás

NEAR = 12            # un texto a esta distancia (o menos) de uno igual de antes es el mismo texto
MARGIN = 8           # margen alrededor de la caja de los textos nuevos
TEXTS_MAX = 0.60     # una «superficie» de textos más grande que esto es la pantalla entera cambiando, no algo abierto
MENU_MAX, MENU_DIST = 0.15, 300          # menú: pequeño y cerca del punto pulsado
PANEL_MAX, PANEL_DIST = 0.60, 40         # panel que sale del sitio pulsado (añadido A): lo toca y no llega al 60 %
_TIME = re.compile(r"\d{1,2}[:.]\d{2}")  # el reloj de la barra («23 de dic 18:27») cambia solo: no es un texto nuevo


# ---------------------------------------------------------------- cajas


def _centre(it):
    return it["x"] + it["w"] / 2, it["y"] + it["h"] / 2


def _area(box):
    return max(0, box[2] - box[0]) * max(0, box[3] - box[1])


def _inside(a, b, slack=3):
    """True si la caja `a` cae dentro de la caja `b` (con `slack` px de holgura)."""
    return b is not None and a[0] >= b[0] - slack and a[1] >= b[1] - slack and a[2] <= b[2] + slack and a[3] <= b[3] + slack


def _touch(a, b):
    """True si las dos cajas se tocan o se pisan."""
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def _dist(point, box):
    """Distancia del punto a la caja (0 si está dentro)."""
    dx = max(box[0] - point[0], 0, point[0] - box[2])
    dy = max(box[1] - point[1], 0, point[1] - box[3])
    return (dx * dx + dy * dy) ** 0.5


def _box(front):
    return tuple(front["box"]) if front else None


def _same(fa, fb):
    """¿La misma ventana delante? Las dos cajas coinciden (±12 px); dos None no son «la misma ventana»."""
    return steps_gui._same_box(_box(fa), _box(fb))


def _key(text):
    """El texto tal como lo confunde el lector y sin signos: «Cancel·la», «Cancel-la» y «Cancella» son lo mismo."""
    return re.sub(r"[^a-z0-9]", "", ocr.fold(text or ""))


def _letters(text):
    return sum(c.isalpha() for c in text or "")


def _was(text, items):
    """¿Ese texto ya estaba antes en la pantalla (igual, o dentro de un renglón)? Solo con textos de 3 letras o más."""
    k = _key(text)
    return len(k) >= 3 and any(k == _key(it["text"]) or k in _key(it["text"]) for it in items or ())


def _was_near(it, items):
    """¿Ese texto ya estaba ANTES en el mismo sitio? (igual, o dentro de un renglón que pasaba por ahí, a 12 px o menos en
    vertical y pisándolo en horizontal). Lo que estaba en otro sitio no cuenta: la fila «Shell segura» que abre el diálogo
    «Shell segura» no hace viejo al diálogo (segundo añadido, N)."""
    k, cy = _key(it["text"]), it["y"] + it["h"] / 2
    if not k:
        return False
    for old in items or ():
        ko = _key(old["text"])
        if ((k == ko or (len(k) >= 3 and k in ko)) and abs(old["y"] + old["h"] / 2 - cy) <= NEAR
                and old["x"] - NEAR <= it["x"] + it["w"] and it["x"] <= old["x"] + old["w"] + NEAR):
            return True
    return False


# ---------------------------------------------------------------- qué ha salido nuevo


def new_texts(items0, items1):
    """Los textos de ahora que no estaban antes: sin un texto igual (tras `ocr.fold`) a 12 px o menos, y con 3 letras o más.
    Un texto que se ha movido cuenta como nuevo. El reloj (un renglón corto con la hora) no cuenta: cambia solo y estiraría
    la caja de lo nuevo hasta la barra de arriba."""
    old = [(ocr.fold(it["text"]), _centre(it)) for it in items0 or ()]
    out = []
    for it in items1 or ():
        text = it["text"]
        if _letters(text) < 3 or (len(text) <= 25 and _TIME.search(text)):
            continue
        f, (x, y) = ocr.fold(text), _centre(it)
        if not any(f == g and abs(x - p[0]) <= NEAR and abs(y - p[1]) <= NEAR for g, p in old):
            out.append(it)
    return out


def _reread(it, items0):
    """¿Es un texto de antes, en el mismo sitio, que el lector ha leído un poco distinto («|etc» → «=|etc» o «etc», «Escribe
    aquí para buscar» → «O Escribe aquf para buscar»)? No es nada nuevo: estiraría la caja de lo nuevo hasta el título de la
    ventana o la barra de tareas (V4 de verdad: el menú de un clic derecho salía como «nada»; M88: el título «etc» de detrás
    pasaba por el de «File Association Helper»). Un signo de más o de menos en un extremo cuenta como leído distinto."""
    k, cy = _key(it["text"]), it["y"] + it["h"] / 2
    for old in items0 or ():
        ko = _key(old["text"])
        if (ko and abs(old["y"] + old["h"] / 2 - cy) <= NEAR and old["x"] <= it["x"] + it["w"] and it["x"] <= old["x"] + old["w"]
                and (k == ko or (min(len(k), len(ko)) >= 6 and difflib.SequenceMatcher(None, k, ko).ratio() >= 0.85)
                     or (min(len(k), len(ko)) >= 3 and abs(len(k) - len(ko)) == 1 and (k in ko or ko in k)))):
            return True
    return False


def _gone(items0, items1, box):
    """Los textos de antes (3 letras o más) con el centro dentro de `box` que ya no están ahora (ni a 12 px). Uno que el
    lector lee ahora un poco distinto en su sitio («|etc» → «etc»: `_reread`) no se ha ido (M88)."""
    return [it for it in new_texts(items1, items0) if _inside(_centre(it) * 2, box, 0) and not _reread(it, items1)]


def _gone_outside(items0, items1, surf, win):
    """¿Ha desaparecido algún texto de la ventana `win` FUERA de la superficie `surf`? Algo abierto encima solo tapa lo que
    queda debajo de él; si se va lo de alrededor, es la ventana la que ha cambiado."""
    return any(not _inside(_centre(it) * 2, surf, 0) for it in _gone(items0, items1, win))


def _changed_outside(png0, png1, outer, inner):
    """Qué parte de `outer` FUERA de `inner` ha cambiado: si la ventana de detrás vuelve a quedar delante al cerrarse la de
    encima, solo ha cambiado el sitio de la que se fue; si se abre una ventana grande nueva, cambia también lo de alrededor."""
    rest = _area(outer) - _area(inner)
    if rest <= 0:
        return 0.0
    moved = steps_gui._changed(png0, png1, outer) * _area(outer) - steps_gui._changed(png0, png1, inner) * _area(inner)
    return max(0.0, moved) / rest


def surface(fb, fa, png0, png1, new, size):
    """La superficie nueva: (caja, "front") si la ventana de delante de ahora no es la de antes y su sitio ha cambiado (al
    menos un 25 %); si no, (caja, "texts"), la caja de los textos nuevos con 8 px de margen, si hay 2 o más y no llegan al 60 %
    de la pantalla; si no, (None, None). Una caja de `gui.front` que no cambia no prueba que no haya pasado nada: si han
    salido textos nuevos, manda su caja (añadido C)."""
    w, h = size
    fab, fbb = _box(fa), _box(fb)
    if fab and not steps_gui._same_box(fab, fbb) and steps_gui._changed(png0, png1, fab) >= 0.25:
        # una «ventana nueva» que envuelve a la de antes y solo ha cambiado donde estaba aquella es la de detrás, que ha
        # vuelto a quedar delante: eso no es algo abierto
        if not (fbb and _inside(fbb, fab, 0)) or _changed_outside(png0, png1, fab, fbb) >= 0.25:
            return fab, "front"
    if len(new) >= 2:
        x0, y0 = min(it["x"] for it in new) - MARGIN, min(it["y"] for it in new) - MARGIN
        x1, y1 = max(it["x"] + it["w"] for it in new) + MARGIN, max(it["y"] + it["h"] for it in new) + MARGIN
        box = (int(max(0, x0)), int(max(0, y0)), int(min(w, x1)), int(min(h, y1)))
        if _area(box) < TEXTS_MAX * w * h:
            return box, "texts"
    return None, None


def _title_item(new, box):
    """El texto del título de lo abierto (ver `title_in`), o None."""
    if not box:
        return None
    # (un trozo de un texto de detrás cortado por el borde de lo nuevo, como «to SAM», toca su borde derecho o el de abajo)
    inner = [it for it in new if _letters(it["text"]) and box[0] <= _centre(it)[0] <= box[2]
             and box[1] <= _centre(it)[1] <= box[3] and it["x"] + it["w"] < box[2] - MARGIN - 2
             and it["y"] + it["h"] < box[3] - MARGIN - 2]
    return min(inner, key=lambda it: (it["y"], it["x"])) if inner else None


def title_in(new, box):
    """El título de lo abierto: el texto nuevo (con letras) más alto cuyo centro cae dentro de la caja sin tocar su borde
    derecho ni el de abajo (a igual altura, el de más a la izquierda); "" si no hay."""
    it = _title_item(new, box)
    return it["text"].strip() if it else ""


def _strip(items, box):
    """Los textos de ahora (3 letras o más) en la franja del título de la caja: sus primeros 40 px."""
    return [it for it in items or () if _letters(it["text"]) >= 3 and _in_strip(it, box)]


def _in_strip(it, box):
    return box[0] <= _centre(it)[0] <= box[2] and box[1] - 2 <= _centre(it)[1] <= box[1] + 40


def _top(items, box):
    """Los textos de ahora en la franja del título de la caja (sus primeros 40 px): si alguno ya estaba antes, la ventana
    también estaba (se ha puesto delante) aunque el título calculado salga de un trozo que antes quedaba tapado."""
    return [it["text"].strip() for it in _strip(items, box)]


def _shaded(png0, png1, box, fbb):
    """¿La franja de arriba de la caja y la ventana de antes FUERA de la caja han cambiado casi enteras? Es la ventana de antes
    oscurecida detrás de algo nuevo: sus textos se siguen leyendo, pero ya no es la de delante. (Una hoja que solo cambia por
    dentro deja igual su franja de arriba y lo de alrededor.)"""
    if not fbb or not png0 or not png1:
        return False
    band = (box[0], max(0, box[1] - 2), box[2], box[1] + 40)
    return steps_gui._changed(png0, png1, band) >= 0.5 and _changed_outside(png0, png1, fbb, box) >= 0.5


def _titled(new, box, items1=None, png1=None):
    """(M86) ¿Los textos nuevos son los de un diálogo con barra en `box`? Dentro cae la mayoría de los que tienen letras (y
    hay otro además del título) y el título, el más alto de dentro, está en su franja de arriba, estrecho y centrado, como en
    la barra de un diálogo de GNOME; o (M88) a la izquierda con su × a la derecha de la misma franja (`own_bar` con
    `items1`, los textos de ahora, y `png1`), como en Windows. Un menú empieza por su primera entrada, a la izquierda, sin ×."""
    mine = [it for it in new if _letters(it["text"]) >= 3 and _inside(_centre(it) * 2, box, 0)]
    if len(mine) < 2 or 2 * len(mine) < len([it for it in new if _letters(it["text"]) >= 3]):
        return False
    t, width = _title_item(new, box), box[2] - box[0]
    if not t or not _in_strip(t, box) or t["w"] > 0.6 * width:
        return False
    if abs(_centre(t)[0] - (box[0] + box[2]) / 2) <= 0.08 * width:
        return True
    return t["x"] - box[0] <= 0.15 * width and own_bar(items1, png1, box)


def own_bar(items1, png1, box):
    """¿La superficie tiene barra de título propia (segundo añadido, I)? En su franja de arriba (40 px) hay un título (un
    texto con letras) y, en sus 150 px de la derecha, un botón de cerrar leído como texto («×», «X», «✕») o dos o más marcas
    pequeñas iguales de alto y en fila (— □ ×); o la barra de botones redondos que mide `gui._bar_window` empieza ahí.
    Función pura: solo los textos de ahora y la captura (None con las máquinas de mentira)."""
    if not box:
        return False
    zone = (box[2] - 150, box[1] - 2, box[2] + 3, box[1] + 40)
    marks = [it for it in items1 or () if len(it["text"].strip()) <= 2 and it["w"] <= 30 and it["h"] <= 30
             and _inside(_centre(it) * 2, zone, 0)]
    left = [it for it in _strip(items1, box) if it["x"] + it["w"] <= box[2] - 30]
    if not left:
        return False
    if any(it["text"].strip().lower() in CLOSE_MARKS for it in marks):
        return True
    signs = [it for it in marks if _letters(it["text"]) <= 1]      # («OK» o «Sí» no son marcas)
    if any(abs(p["h"] - q["h"]) <= 2 and abs(_centre(p)[1] - _centre(q)[1]) <= 3 and p is not q for p in signs for q in signs):
        return True
    try:
        bar = gui._bar_window(png1) if png1 else None
    except Exception:  # noqa: BLE001  (sin imagen de verdad: no se mide)
        bar = None
    return bool(bar) and abs(bar[1] - box[1]) <= 20 and bar[0] < box[2] and box[0] < bar[2]


_SHEET_KEYS = {re.sub(r"[^a-z0-9]", "", ocr.fold(c)) for c in CANCEL + OK_WORDS}


def _sheet_buttons(items0, items1, win, surf):
    """¿La ventana que ya estaba (`win`, o la pantalla si no se distingue) tiene a la vista sus botones de aceptar o cancelar,
    fuera de lo nuevo y en el mismo sitio que antes? Entonces es una hoja de Propiedades o un diálogo: un Escape la cancela."""
    return any(_key(it["text"]) in _SHEET_KEYS and (win is None or _inside(_centre(it) * 2, win, 0))
               and not _inside(_centre(it) * 2, surf, 0) and _was_near(it, items0) for it in items1 or ())


def kind(fn, point, b, a, size, wanted=False):
    """Qué ha hecho la última acción: {"kind", "box", "title", "src", "top", "wanted"}. `b` y `a` = {"png", "items", "front",
    "toggle"} de antes y de ahora (`a` lleva además `state`; `b` puede llevar `field`, el campo de `omple`). `point` = dónde se
    pulsó (o el sitio de la rueda), o None. `wanted`: el paso quería cambiar un control (familia marca, tria); no cambia la
    clase, la lee quien culpa. Gana la primera de `KINDS`, en ese orden (§4 y añadido A)."""
    w, h = size
    full = w * h
    png0, png1 = b["png"], a["png"]
    items0, items1 = b.get("items") or [], a.get("items") or []
    fb, fa = b.get("front"), a.get("front")
    fbb = _box(fb)
    new = [it for it in new_texts(items0, items1) if not _reread(it, items0)]
    box, src = surface(fb, fa, png0, png1, new, size)
    # (M86) un diálogo de GNOME blanco sobre su ventana blanca cambia poco de sus píxeles (V1 de verdad: un 11 %) y salía como
    # unos textos sueltos junto al clic (un menú). Si `gui.front` da delante una caja nueva DENTRO de la ventana de antes con
    # la barra de un diálogo (`_titled`: la de GNOME o, M88, la de Windows), es esa caja, cambie lo que cambie. Un clic
    # derecho abre un menú: ahí, lo de siempre
    titled = bool(src != "front" and _box(fa) and fbb and not steps_gui._same_box(_box(fa), fbb) and _inside(_box(fa), fbb)
                  and not fn.startswith("clic_dret") and _titled(new, _box(fa), items1, png1))
    if titled:
        box, src = _box(fa), "front"
    t_item = _title_item(new, box)
    title = t_item["text"].strip() if t_item else ""
    top = _top(items1, box) if box else []
    # segundo añadido, I: barra propia (su título nuevo arriba y su × a la derecha): una ventana de verdad, nunca un menú
    bar = bool(box and t_item and _in_strip(t_item, box) and own_bar(items1, png1, box))
    kept = False      # la ventana de delante ya estaba (solo ha cambiado por dentro): no se ha cerrado nada

    def out(k, bx=None):
        surf = k in SURFACE or k == "unknown"
        # (segundo añadido, F) un menú no tiene título: su primera entrada no lo es
        return {"kind": k, "box": box if surf else bx, "title": title if surf and k != "menu" else "",
                "src": src if surf else None,
                "top": top if surf else [], "bar": bool(bar and box) if surf else False, "wanted": wanted}

    state = a.get("state")
    texts = [it["text"] for it in sorted(items1, key=lambda it: (it["y"], it["x"]))]
    if (state and screen.needs_student(state)) or ai.needs_student(texts):
        return out("student")
    eff = steps_gui._effect(png0, png1, point)
    if not eff["changed"]:
        return out("nothing")
    same_front = _same(fa, fb)
    # unos textos nuevos DENTRO de la misma ventana de delante (que no ha cambiado) solo son algo abierto encima si salen
    # pegados al sitio pulsado (un menú desplegado ahí) y no ha desaparecido nada de la ventana fuera de ellos: si se ha
    # ido lo de alrededor, ha cambiado el contenido de la ventana (otro apartado); y unos textos lejos del clic (una
    # notificación) no los ha abierto el clic. Ante la duda, la clase que no toca nada. También con `gui.front` sin ver nada
    # después, o dando una ventana más grande que envuelve a la de antes (añadido C): la de antes sigue siendo la de `fb`
    if box and src == "texts" and (same_front or fa is None or _inside(fbb or (0, 0, 0, 0), _box(fa))) and _inside(box, fbb) \
            and not fn.startswith("clic_dret") and (
            point is None or _dist(point, box) > PANEL_DIST or _gone_outside(items0, items1, box, fbb)):
        box = None
    # segundo añadido, N: solo es algo abierto si es NUEVO de verdad. Si su título (o, en una ventana de `gui.front`, algo de
    # su franja de arriba) ya estaba en el mismo sitio, es una hoja que ya estaba y ha cambiado por dentro (otra pestaña, otro
    # apartado): no se cierra. (Una ventana de fuera de la de antes que ya se veía es la de detrás: `focus`, más abajo.)
    if box and (src == "texts" or fbb is None or _inside(box, fbb)):
        strip = _strip(items1, box) if src == "front" or not t_item else []
        # (con un título nuevo, lo de arriba de la caja no cuenta si es la ventana de antes oscurecida entera, también fuera
        # de la caja: GNOME la sombrea detrás del diálogo y `gui.front` da una caja más alta que él. V1 de verdad)
        if strip and t_item and _shaded(png0, png1, box, fbb):
            strip = []
        if (t_item and _was_near(t_item, items0)) or any(_was_near(it, items0) for it in strip):
            box, kept = None, src == "front"
    # unos textos nuevos DENTRO de una ventana que ya estaba (o con `gui.front` sin ver nada) que tiene sus botones de
    # aceptar o cancelar a la vista: otra pestaña de una hoja de Propiedades. Un Escape la cancelaría: no se toca
    if box and src == "texts" and not bar and (_inside(box, fbb) or fa is None) and _sheet_buttons(items0, items1, fbb, box):
        return out("unknown")
    if box:
        area = _area(box)
        near = point is not None and _dist(point, box) <= MENU_DIST
        if not bar and not titled and ((area < MENU_MAX * full and near) or fn.startswith("clic_dret")):
            return out("menu")
        centred = abs((box[0] + box[2]) / 2 - w / 2) <= 0.2 * w and abs((box[1] + box[3]) / 2 - h / 2) <= 0.2 * h
        # unos textos nuevos dentro de la MISMA ventana de delante y tan grandes como media ventana son su contenido nuevo
        # (otro apartado), no un diálogo: un diálogo de verdad tapa a su ventana y `gui.front` lo da a él
        own = src == "texts" and same_front and area > 0.5 * _area(fbb)
        if (fbb and _inside(box, fbb) and not own) or (fbb is None and centred and area < 0.35 * full):
            return out("dialog")
        if src == "front" and not _inside(box, fbb):
            # (el renglón pulsado no cuenta: la fila «Shell segura» abre el diálogo «Shell segura», que no estaba detrás.
            # Y si el título nuevo ES ese renglón, lo ha abierto el clic aunque arriba de la caja se vea, oscurecida, la
            # ventana de detrás: V1 de verdad, con la caja de `gui.front` más alta que el diálogo)
            others = [it for it in items0 if point is None
                      or _dist(point, (it["x"], it["y"], it["x"] + it["w"], it["y"] + it["h"])) > NEAR]
            named = bool(t_item) and len(_key(title)) >= 3 and any(_key(it["text"]) == _key(title) for it in items0
                                                                   if it not in others)
            seen = _was(title, others) or (not named and any(_was(t, others) for t in top))
            if seen:
                return out("focus")
            if area > 0.08 * full:
                return out("window")
        # añadido A: un panel que sale del sitio pulsado (menú Inicio, buscador, calendario, desplegable grande) aunque no
        # sea pequeño ni esté centrado. No dentro de la misma ventana de delante (eso es la ventana cambiando)
        if (not bar and point is not None and _dist(point, box) <= PANEL_DIST and area < PANEL_MAX * full
                and not (same_front and _inside(box, fbb)) and steps_gui._changed(png0, png1, box) >= 0.25):
            return out("menu")
        if bar:      # una ventana nueva con barra propia que `gui.front` no ve (I): se trata como un diálogo
            return out("dialog")
    t0, t1 = b.get("toggle"), a.get("toggle")
    if (t0 and t1 and abs(t0["x"] - t1["x"]) <= 6 and abs(t0["y"] - t1["y"]) <= 6 and t0.get("state") is not None
            and t1.get("state") is not None and t0["state"] != t1["state"]):
        return out("toggle", tuple(t1["box"]) if t1.get("box") else None)
    if fn in ("roda", "roda_fins") and point is not None and eff["share"] < 0.005 and eff["near"]:
        return out("value", (point[0] - 80, point[1] - 80, point[0] + 80, point[1] + 80))
    if fn == "omple":
        field = b.get("field") or {}
        fx, fy = field.get("point") or point or (None, None)
        fh = field.get("h") or 24
        if fx is not None:
            crop = (int(max(0, fx - 160)), int(max(0, fy - fh)), int(min(w, fx + 160)), int(min(h, fy + fh)))
            if steps_gui._changed(png0, png1, crop) > 0.03:
                return out("text", crop)
    # cerrada: hay otra ventana delante o se han ido la mayoría de sus textos. Con `gui.front` sin ver nada después
    # (añadido C: falla), un cambio de contenido no es «se ha cerrado» (se volvería a lanzar el programa)
    own0 = [it for it in items0 if _letters(it["text"]) >= 3 and _inside(_centre(it) * 2, fbb, 0)] if fbb else []
    # (si la franja de arriba de la ventana de antes sigue en su sitio, no se ha cerrado: ha cambiado por dentro)
    if fbb and not box and not kept and not _same(fa, fb) and steps_gui._changed(png0, png1, fbb) > 0.5 and (
            fa is not None or (own0 and 2 * len(_gone(items0, items1, fbb)) > len(own0))) and not any(
            _was_near(it, items0) for it in _strip(items1, fbb)):
        return out("closed", fbb)
    if fbb and _same(fa, fb) and steps_gui._changed(png0, png1, fbb) > 0.30:
        return out("navigate", fbb)
    if (_same(fa, fb) or (fa is None and fb is None)) and not eff["big"]:
        return out("minor", fbb)
    return out("unknown")


# ---------------------------------------------------------------- con qué se puede volver atrás


def _hit(it):
    """Un texto leído con la forma de un acierto de `ocr.find_all` (centro, bordes), listo para `_press`."""
    return {"x": it["x"] + it["w"] / 2, "y": it["y"] + it["h"] / 2, "left": it["x"], "right": it["x"] + it["w"], "top": it["y"],
            "bottom": it["y"] + it["h"], "h": it["h"], "text": it["text"], "score": 1.0, "rank": 0, "loose": False}


_CANCEL_KEYS = {_key(c) for c in CANCEL}


def cancel_button(items, box, items0=None):
    """El botón de cancelar de la superficie, o None. Solo un texto IGUAL (entero, tras `ocr.fold`) a uno de `CANCEL`, con su
    centro dentro de la caja y que `ai.risky` no tome por peligroso; y uno solo: con dos (distintos o en dos sitios) no se
    sabe cuál es el bueno y no se pulsa ninguno. Al ser iguales enteros, nunca son aciertos flojos («loose»): «Cancelar
    suscripción» o «Cerrar sesión» no valen. Con `items0` (lo leído antes de la acción), uno que ya estaba en el mismo sitio
    (±12 px) es el de la ventana de antes, no el de lo nuevo: no vale (segundo añadido, N)."""
    if not box:
        return None
    found = [it for it in items or () if _key(it["text"]) in _CANCEL_KEYS and not ai.risky(it["text"])
             and box[0] <= _centre(it)[0] <= box[2] and box[1] <= _centre(it)[1] <= box[3]]
    if len(found) != 1 or (items0 is not None and _was_near(found[0], items0)):
        return None
    return _hit(found[0])


def _terminal_title(text):
    t = ocr.norm(text or "")
    return any(c in t for c in "@$#") or any(word in t for word in TERM_WORDS)


def _bar_close(eff, fb, items0, term_boxes, png1, now, again, escaped):
    """El cerrojo de Alt+F4 de una superficie con barra propia (segundo añadido, I), que puede caer dentro de la ventana de
    antes y que `gui.front` puede no ver: el Escape ya se probó (y sigue abierta: lo mira quien llama antes de cada
    movimiento); había una ventana delante antes y no es ella; tiene título y no estaba antes en su sitio; no tiene ningún
    botón de cancelar; en las dos miradas (`now` y `again`, los textos leídos a 0,5 s) su título sigue en su sitio con su
    barra; no es una terminal ni la pisa la de la app; y no pide nada al alumno."""
    box, title = tuple(eff["box"]), (eff.get("title") or "").strip()
    if not escaped or not title or _box(fb) is None or steps_gui._same_box(box, _box(fb)):
        return False
    if any(_key(it["text"]) in _CANCEL_KEYS and _inside(_centre(it) * 2, box, 0) for it in now or ()):
        return False
    seen = []
    for items, png in ((now, png1), (again, None)):
        got = [it for it in items or () if it["text"].strip() == title and _in_strip(it, box)]
        texts = [it["text"] for it in sorted(items or (), key=lambda it: (it["y"], it["x"]))]
        if len(got) != 1 or not own_bar(items, png, box) or ai.needs_student(texts):
            return False
        seen.append(got[0])
    if abs(seen[0]["x"] - seen[1]["x"]) > NEAR or abs(seen[0]["y"] - seen[1]["y"]) > NEAR or _was_near(seen[0], items0):
        return False
    if any(tb and _touch(box, tuple(tb)) for tb in term_boxes or ()):
        return False
    return not any(_terminal_title(t) for t in [title] + list(eff.get("top") or []))


def may_close(eff, fa_now, fa_again, fb, items0, term_boxes, png0, png1, now=None, again=None, escaped=False):
    """El cerrojo de Alt+F4. Con barra propia (`eff["bar"]`), el de `_bar_close` (con `now`, `again` y `escaped`). Si no,
    True solo si se cumple TODO (§6 y añadido C):
    1. es una ventana nueva (`kind` window) vista por `gui.front` (`src` front);
    2. la ventana de delante de ahora existe y es esa superficie (±12 px);
    3. había ventana delante antes, y la de ahora no es la misma ni cae dentro de ella;
    4. tiene título y ni él ni nada de su franja de título estaba antes en la pantalla;
    5. su sitio ha cambiado más de la mitad (antes no se veía);
    6. no contiene ni pisa la caja de ninguna terminal de la app;
    7. su título no es el de una terminal (@, $, #, «terminal», «cmd», «powershell»…);
    8. otra mirada medio segundo después da la misma caja.
    Nunca en el escritorio (`fa_now` None) ni si antes no se distinguía ninguna ventana (`fb` None)."""
    box = eff.get("box")
    if box and eff.get("bar") and eff.get("kind") in ("dialog", "window") and _bar_close(
            eff, fb, items0, term_boxes, png1, now, again, escaped):
        return True
    if eff.get("kind") != "window" or eff.get("src") != "front" or not box:
        return False
    if not fa_now or not steps_gui._same_box(_box(fa_now), box):
        return False
    fbb = _box(fb)
    if fbb is None or steps_gui._same_box(_box(fa_now), fbb) or _inside(_box(fa_now), fbb):
        return False
    title, top = eff.get("title") or "", eff.get("top") or []
    if not title or any(_was(t, items0) for t in [title] + list(top)):
        return False
    if steps_gui._changed(png0, png1, box) <= 0.5:
        return False
    if any(tb and _touch(box, tuple(tb)) for tb in term_boxes or ()):
        return False
    if any(_terminal_title(t) for t in [title] + list(top)):
        return False
    return bool(fa_again) and steps_gui._same_box(_box(fa_again), _box(fa_now))


def is_back(png0, png1, fb, fa_now, state, tog0, tog1, crop=None, surf=None):
    """¿La pantalla vuelve a estar como antes? (quien llama lo mira dos veces seguidas). No es del alumno; la ventana de
    delante es la de antes (±12 px), o no había ninguna ni la hay; lo de dentro de esa ventana (o la pantalla entera, si no
    había ventana: añadido C) ha cambiado menos de un 4 %; el interruptor, si tenía estado, tiene el mismo; y en texto o
    rueda, `crop` (el campo o el sitio de la rueda) cambia menos de un 3 %. `surf` = la caja de lo que se abrió: si cae fuera
    de la ventana (un panel, un menú de la barra), también tiene que haber vuelto. El título no se compara nunca."""
    if state and screen.needs_student(state):
        return False
    fbb, fab = _box(fb), _box(fa_now)
    if (fbb is None) != (fab is None) or (fbb is not None and not steps_gui._same_box(fbb, fab)):
        return False
    if steps_gui._changed(png0, png1, fbb) >= 0.04:
        return False
    if surf and not _inside(tuple(surf), fbb) and steps_gui._changed(png0, png1, tuple(surf)) >= 0.04:
        return False
    if tog0 and tog0.get("state") is not None and (not tog1 or tog1.get("state") != tog0["state"]):
        return False
    return not (crop and steps_gui._changed(png0, png1, tuple(crop)) >= 0.03)


def gone_back(png0, png1, fb, fa_now, items0, items1, now, surf, state=None):
    """Para lo abierto ENCIMA (menú, diálogo, ventana): ¿ya no está y delante vuelve a estar la ventana de antes? Vale aunque
    dentro de ella haya cambiado un resaltado, la fila seleccionada o la barra de estado, que `is_back` no perdona (V4 de
    verdad: la práctica se quedaba parada en una tarjeta). Hace falta: no es del alumno; lo de delante no es lo abierto y es
    la ventana de antes o una caja de la misma (una que cae dentro de ella o que la contiene: V1 de verdad, con el diálogo
    ya cerrado `gui.front` daba una tarjeta de dentro de Configuración, y la práctica se quedaba parada en la tarjeta C2);
    de los textos nuevos de lo abierto (`items1`, los de la foto) sigue a la vista como mucho una cuarta parte; de los
    textos de la ventana de antes falta como mucho una quinta parte; y lo de dentro de esa ventana (y el sitio de lo
    abierto) ha cambiado menos de un 25 %. `now` = los textos de ahora."""
    if (state and screen.needs_student(state)) or not surf:
        return False
    fbb, fab, sb = _box(fb), _box(fa_now), tuple(surf)
    if fbb is None or fab is None or steps_gui._same_box(sb, fab):
        return False
    if not (steps_gui._same_box(fbb, fab) or _inside(fab, fbb, NEAR) or _inside(fbb, fab, NEAR)):
        return False      # delante hay otra ventana: no es la de antes
    mine = [it for it in new_texts(items0, items1) if _inside(_centre(it) * 2, sb, 0)]
    if mine and 4 * (len(mine) - len(new_texts(now, mine))) > len(mine):
        return False
    own = [it for it in items0 if _letters(it["text"]) >= 3 and _inside(_centre(it) * 2, fbb, 0)]
    missing = [it for it in new_texts(now, own) if not _reread(it, now)]
    if own and 5 * len(missing) > len(own):
        return False
    return steps_gui._changed(png0, png1, fbb) < 0.25 and steps_gui._changed(png0, png1, sb) < 0.25


def focus_lost(point, fb):
    """Añadido B: ¿el clic deshecho cayó FUERA de la ventana que estaba delante (o no se distinguía ninguna)? Entonces el
    teclado puede haberse quedado fuera de ella aunque la pantalla vuelva a estar como antes: se apunta, no se arregla."""
    return point is not None and (fb is None or not gui._inside((point[0], point[1], point[0], point[1]), _box(fb), 0))


# ---------------------------------------------------------------- frases


def what(eff):
    """Lo que se abrió o cambió, para los mensajes al alumno (§10)."""
    k, title = eff.get("kind"), (eff.get("title") or "").strip()
    if k == "menu":
        return "un menú"
    if k == "dialog":
        return f"el diálogo «{title}»" if title else "un diálogo"
    if k == "window":
        return f"la ventana «{title}»" if title else "otra ventana"
    return {"focus": "otra ventana que estaba detrás", "toggle": "el interruptor de esa fila",
            "value": "el valor de un desplegable", "navigate": "otro apartado de la ventana"}.get(k, "algo que no esperaba")


def _words(x):
    texts = [x] if isinstance(x, str) else list(x or ())
    return {ocr.fold(word) for t in texts for word in re.findall(r"[^\W_]+", ocr.norm(str(t))) if len(word) >= 3}


def shared_word(a, b):
    """¿Comparten alguna palabra de 3 letras o más (sin mayúsculas ni acentos)? `a` y `b`: un texto o una lista de textos
    (las alternativas «Cableado|VPN» cuentan como palabras sueltas)."""
    return bool(_words(a) & _words(b))
