"""Qué hace el ejecutor cuando un paso no sale: lo recordado de otra vez, el rescate por su cuenta y la ayuda de la IA."""
import unicodedata
import difflib
import json
import os
import re
import shlex
import threading
import time

import ai
import buscar
import core
import dsl
import eyes
import gui
import ocr
import peligro
import rescue
import screen
import term
import undo
import vm as vmlib

# (P1, «que se busquen la vida») cuánto insiste la IA en un paso que no sale: (consultas por paso, consultas por práctica,
# segundos de rescate con la IA por paso). Con NVIDIA o un modelo de este ordenador no hay tope diario conocido (solo por
# minuto): «amplio». Con Gemini gratis cada consulta gasta de un cupo diario pequeño: «justo». El contador diario de `ai.py`
# sigue mandando por encima de esto. Lo elige `topes()` según el servicio que contestaría ahora (`ai.holgura`).
TOPES = {"amplio": (6, 60, 240), "justo": (4, 30, 240)}
# (MPR-5, NUEVO-E1-2) «no se le pregunta más por este paso» (R9, o un bucle que ya repite solo): el paso se apunta como
# cerrado en el ejecutor (`CLOSED`, un conjunto de índices) y no se vuelve a abrir aunque a mitad de práctica se pase de los
# topes justos a los amplios. Su cuenta de consultas (`_ai_calls`) se queda con las que se han hecho de verdad: antes subía
# al tope más alto (6) y esas consultas fantasma gastaban el tope por práctica y el R2 de rectify.py
CLOSED = "_ai_closed"
UNSAVED_KEYS = {"alt+tab", "return", "enter", "space"}      # teclas que se prueban pero no se recuerdan (cambian de ventana o confirman)
RUNGS = {"mismo": "otro nombre del botón", "ventana": "la ventana de detrás (Alt+Tab)", "espera": "esperar un rato más",
         "lista": "subir y bajar por la lista", "menu": "abrir los menús", "escape": "Escape"}
CMD_STEPS = ("executa", "executa_error", "repeteix_fins")      # pasos cuyo primer dato es una orden de la terminal
CLICKS = {"clic_n": 1, "doble_clic_n": 1, "clic_dret_n": 2, "clic_text": 1, "doble_clic_text": 1, "clic_dret_text": 2}
TEXT_CLICKS = ("clic_text", "doble_clic_text", "clic_dret_text")      # los clics de la IA que buscan su texto en la pantalla
# (MPR-2) los nombres de una misma tecla: pedir «enter» después de «Return» es repetir la misma acción
KEY_ALIAS = {"enter": "return", "intro": "return", "kp_enter": "return", "esc": "escape", "pageup": "page_up",
             "pagedown": "page_down"}
# (MPR-3) dos clics de la IA caen en el mismo elemento si sus centros están a menos de esto (px; lo que baila el lector
# entre dos miradas). Menos que la altura de una fila: el «Editar» de la fila de abajo es otro elemento
NEAR = 12
AI_TURNS = 8        # (R8) vueltas de rueda como mucho en cada sentido y en cada lista al buscar el texto de un clic de la IA
# (A1) un «ya_esta» de la IA: los pasos que solo MIRAN (la pantalla o la salida de la terminal) los vuelve a comprobar el
# programa; todos los demás hacen algo en la máquina y hay que hacerlos de verdad
SEE_STEPS = ("espera_text", "ha_de_sortir")               # tiene que verse un texto
UNSEEN_STEPS = ("espera_no_text", "no_ha_de_sortir")      # tiene que dejar de verse
# (HR-15) los pasos que solo MIRAN (comprueban un texto, capturan, leen un dato): pedirle al alumno que los «haga» no tiene
# sentido. Si la IA contesta `pide_alumno` en uno y no hay nada del alumno en la pantalla, no hay tarjeta: el paso falla
# un nombre de paso del guion o de acción de la IA con guion bajo («ha_de_sortir», «clic_n»): eso es código, no una frase
_CODE = re.compile(r"(?<![\w-])(?:%s)(?![\w-])" % "|".join(sorted(
    (re.escape(n) for n in {*dsl.SPEC, *ai.ACTIONS} if "_" in n), key=len, reverse=True)))
LOOK_STEPS = SEE_STEPS + UNSEEN_STEPS + ("captura_vm", "llegeix")
# (HR-15) en un paso que HACE algo, el primer `pide_alumno` sin nada del alumno en pantalla no se acepta: se le dice a la IA
# en la consulta siguiente (va en su historia) y queda apuntado en `tried`; `_ASKED_END`: ya se ha decidido qué hacer con él
_ASKED, _ASKED_END = "(ia pide al alumno)", "(ia pide al alumno: decidido)"
NOT_YET = ("todavía no vale: en la pantalla no hay nada que tenga que hacer el alumno (ni contraseña, ni inicio de sesión, "
           "ni permiso); prueba OTRO camino distinto con las acciones que tienes")
# (NUEVO-E1-3) el texto de A1 decía «(Intro o Ctrl+C)», pero Ctrl+C no está entre las teclas que puede pedir la IA
# (`ai.SAFE_KEYS`: cortaría la orden que corre): si lo obedecía, perdía la consulta y la terminal seguía ocupada. Solo Intro,
# que el cerrojo acepta también con ese nombre (`ai.KEY_SAME`)
# (M2) lo que se le dice a la IA cuando pide al alumno algo que se arregla tecleando la orden corregida (Asistente)
RETYPE_HINT = ("si el error de la orden se ve en la pantalla y se arregla tecleándola de otra manera (con sudo delante, "
               "con otra opción, con la ruta bien), contesta orden con la orden corregida")
MUST_DO = "ese paso hay que hacerlo de verdad: no vale darlo por hecho; si la terminal está ocupada, libérala (Intro) y vuelve a intentarlo"
STILL_SEEN = "no lo doy por hecho: «{0}» sigue a la vista en la pantalla"
UNCHECKED = "No he podido comprobar «{0}»: la IA dice que ya está."
NOT_THERE = "no lo doy por hecho: he leído la salida de la orden y «{0}» no está (sale: «{1}»)"
# (auditoría a la contra, 31-12) `ya_esta` en un paso que mira la PANTALLA (`espera_text`, o `ha_de_sortir` sin orden
# delante): antes se aceptaba siempre como «sin comprobar». Ahora, si el lector ha leído la pantalla (al menos
# `READ_ITEMS` textos) y nada se le parece (`_alike`, también con los textos de un mismo renglón juntos), no vale. Un texto
# corto (menos de `SMALL_TEXT` letras: «OK», «Hola», un símbolo) puede ser pequeño y el lector no verlo: ese sigue como antes
NOT_SEEN = "no lo doy por hecho: he leído la pantalla y «{0}» no está ni se le parece nada"
SMALL_TEXT = 6
READ_ITEMS = 3
# (auditoría a la contra) esconder los errores de una orden (`2>/dev/null`, `&>/dev/null`, `-ErrorAction SilentlyContinue`,
# `| Out-Null`): si la orden falló por un error que se vio en la pantalla y nada detrás comprueba lo que tiene que salir,
# la orden «corregida» saldría bien sin haber hecho nada
_HIDES = re.compile(r"(?:^|[\s;|&])(?:2|&)>>?\s*(?:/dev/null|nul|\$null)(?![\w/])|2>&-|>&\s*/dev/null|"
                    r"(?:^|[\s;|&])2>>?\s*(?!&|\s*&)[^\s;|&<>]+|"      # (revisión del 31-12: o a un archivo, «2>/tmp/e»)
                    r">>?\s*(?:/dev/null|nul|\$null)\s+2>&1|-ErrorAction\s+:?\s*(?:SilentlyContinue|Ignore)|"
                    r"-ea\s+(?:0|SilentlyContinue|Ignore)\b|\|\s*Out-Null\b|\bexec\s+2>", re.I)
ESCONDE = "esa orden esconde los errores (2>/dev/null, -ErrorAction SilentlyContinue…): así no se ve si ha salido"


# (revisión del 31-12) opciones que solo simulan o no hacen nada: la orden «corregida» parecería salir sin hacer lo suyo
_NOOP_LONG = ("--dry-run", "--simulate", "--just-print", "--no-act", "--recon", "--download-only", "--print-uris",
              "--assume-no", "--what-if", "-whatif", "--lines=0", "--bytes=0", "--max-count=0")
_APT_LIKE = {"apt", "apt-get", "aptitude", "dnf", "yum", "zypper"}


def noop_marks(words):
    """Las opciones de una orden (sus palabras, el programa delante) que la dejan en simulacro o sin hacer nada:
    `--dry-run`, `--simulate`, `-s`/`-d` de apt, `-n` de rsync y make, `-n 0`/`-c 0` de head y tail, `-WhatIf`…"""
    words = [str(w) for w in words or ()]
    prog = words[0].rsplit("/", 1)[-1].lower() if words else ""
    marks = set()
    for k, w in enumerate(words[1:], 1):
        lw = w.lower()
        nxt = words[k + 1] if k + 1 < len(words) else ""
        if any(lw == x or lw.startswith(x + "=") for x in _NOOP_LONG):
            marks.add(lw.split("=")[0] if not lw.endswith("=0") else lw)
        elif re.fullmatch(r"-[a-z]+", lw) and prog in _APT_LIKE and set(lw[1:]) & set("sd"):
            marks.add("simula")
        elif re.fullmatch(r"-[a-z]+", lw) and prog in ("rsync", "make") and "n" in lw[1:]:
            marks.add("simula")
        elif prog in ("head", "tail", "grep") and (re.fullmatch(r"-[ncm]0+", lw) or (lw in ("-n", "-c", "-m") and
                                                                                    re.fullmatch(r"0+", nxt))):
            marks.add("cero")
    return marks


def hides_errors(cmd):
    """¿La orden manda sus errores a ninguna parte (`_HIDES`)?"""
    return bool(_HIDES.search(str(cmd or "")))
ROLL_HINT = ('si está más arriba o más abajo en una lista, prueba roda_n "N amunt" o roda_n "N avall" (N, un elemento de '
             'esa lista)')
LIST_TIME = 15      # segundos como mucho girando una lista en un sentido (el rescate entero, 75): que las demás se prueben
# (M75) lo que cerraría el Escape del rescate, si se pulsara: (lo que se le dice al alumno, el pronombre). A la IA, lo mismo
# salvo el título del `dins` (`SHUT_AI`)
SHUT = {"dins": ("delante está la ventana «{win}» del paso", "la"),
        "bar": ("delante hay una ventana con su barra de título", "la"),
        "buttons": ("delante hay un diálogo con botones de aceptar o cancelar", "lo"),
        "opened": ("delante hay una ventana que abrió la práctica", "la")}
SHUT_AI = {"dins": "delante está la ventana del paso, la de su «dins»"}
# los botones de un diálogo (aceptar, cancelar, una pregunta): con uno a la vista, Escape lo cancelaría o contestaría
_ANSWERS = {re.sub(r"[^a-z0-9]", "", ocr.fold(c)) for c in undo.CANCEL + undo.OK_WORDS + ("sí", "yes", "no")}


def topes():
    """(consultas por paso, consultas por práctica, segundos de rescate con la IA por paso) para el servicio que contestaría
    ahora: amplio (6, 60, 240) con NVIDIA o uno de este ordenador; justo (4, 30, 240) con Gemini o sin ninguno. Se mira cada
    vez: si a mitad de práctica NVIDIA se queda sin cupo y contesta Gemini, se pasa a los topes justos."""
    return TOPES["amplio" if ai.holgura() == "amplio" else "justo"]


# lo que la IA hizo en un paso, para contárselo en la consulta siguiente (P1): «hice clic en «X» → la pantalla cambió → el
# programa lo cerró → el paso siguió fallando». Se guarda en la propia lista `tried` del paso (así empieza de cero con cada
# paso, y la de una rectificación sigue entre sus vueltas), como «(hist {json})»: empieza por «(», así que ni la memoria ni
# `tried_text` lo toman por una solución o por algo ya probado.
_HIST = "(hist "
# cuándo empezó la IA con este paso (el tope de tiempo) y cuánto se había esperado ya al alumno en la práctica
# («(ia desde <hora> <segundos de espera>)»): lo que se espere al alumno desde entonces no cuenta (MPR-9)
_SINCE = "(ia desde "
PAUSED = "_ai_paused"      # (en el ejecutor) segundos que la práctica ha esperado al alumno desde recover.py y rectify.py
_VERBS = {"clic": "clic", "doble_clic": "doble clic", "clic_dret": "clic derecho"}


def _hists(tried):
    """[(posición en `tried`, entrada)] de lo que hizo la IA en este paso, por orden."""
    out = []
    for n, t in enumerate(tried):
        if isinstance(t, str) and t.startswith(_HIST):
            try:
                out.append((n, json.loads(t[len(_HIST):-1])))
            except ValueError:
                continue
    return out


def _hist_put(tried, entry, at=None):
    """Apunta (o, con `at`, cambia) una entrada de lo que hizo la IA en este paso."""
    text = _HIST + json.dumps(entry, ensure_ascii=False) + ")"
    if at is None:
        tried.append(text)
    else:
        tried[at] = text


def _near(a, b):
    """(MPR-3) ¿Dos sitios [x, y] son el mismo elemento? Si de alguno no se sabe el sitio, sí (manda el texto)."""
    if not a or not b:
        return True
    return abs(a[0] - b[0]) <= NEAR and abs(a[1] - b[1]) <= NEAR


def _banned(text):
    """Lo que la IA no pulsa nunca: un botón de riesgo (`ai.risky`) o el que fuerza la salida de un programa que no
    responde (`ai.force_quit`, M82c)."""
    return ai.risky(text) or ai.force_quit(text)


def _plain(text):
    """En minúsculas, sin acentos, signos ni espacios: para comparar dos textos se lean como se lean."""
    t = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "", t)


def _alike(wanted, lines, least=0.65):
    """¿Sale en algún renglón algo PARECIDO a `wanted` (un trozo con casi las mismas letras seguidas)? Un «.*» en medio
    es «lo que sea»: tienen que parecerse todos sus trozos. Sirve para separar «el lector lo ha leído regular» de «eso
    no está»; no para dar nada por bueno."""
    plain = [p for p in (_plain(x) for x in lines) if p]
    for part in re.split(r"\.\*", str(wanted)):
        want = _plain(part)
        if want and not any(_alike_piece(want, have, least) for have in plain):
            return False
    return True


def _alike_piece(want, have, least):
    """¿Hay en `have` un trozo del tamaño de `want` que se le parezca? Las letras, más o menos; las cifras, exactas, en
    su sitio y enteras, como las pide el programa: «0% packet loss» no se parece a «100% packet loss»."""
    n, numbers = len(want), [(m.start(), m.end()) for m in re.finditer(r"\d+", want)]
    for size in (n, n + 2):
        for at in range(0, max(1, len(have) - size + 1)):
            sm = difflib.SequenceMatcher(None, want, have[at:at + size], autojunk=False)
            if not (sm.real_quick_ratio() >= least and sm.quick_ratio() >= least and sm.ratio() >= least):
                continue
            blocks = sm.get_matching_blocks()
            if all(_same_number(have, at, blocks, a, b) for a, b in numbers):
                return True
    return False


def _screen_rows(items):
    """Los textos leídos de la pantalla, juntados por renglones (de arriba abajo y de izquierda a derecha): el lector
    puede partir en varios trozos lo que es una sola frase."""
    rows, cur, top = [], [], None
    for it in sorted(items, key=lambda t: (float(t.get("y") or 0), float(t.get("x") or 0))):
        y, h = float(it.get("y") or 0), float(it.get("h") or 16) or 16
        if cur and abs(y - top) > h / 2:
            rows.append(" ".join(cur))
            cur = []
        if not cur:
            top = y
        cur.append(str(it.get("text") or ""))
    if cur:
        rows.append(" ".join(cur))
    return rows


def _same_number(have, at, blocks, a, b):
    """¿El número de `want[a:b]` cae entero en un trozo igual de `have`, y allí también es un número entero?"""
    for i, j, size in blocks:
        if i <= a and b <= i + size:
            start = at + j + (a - i)
            return not (start and have[start - 1].isdigit()) and not have[start + b - a:start + b - a + 1].isdigit()
    return False


class _Blocked(Exception):
    """En mitad del rescate ha salido una pantalla que es del alumno (una contraseña, un permiso): se deja de tocar."""


def _shift(a, b, box=None):
    """Cuánto ha cambiado la pantalla (o el rectángulo `box`) entre dos capturas, de 0 a 1 (1 si no se pueden comparar)."""
    if a == b:
        return 0.0
    try:
        return gui.changed(a, b, box)
    except Exception:  # noqa: BLE001
        return 1.0


def _moved(a, b):
    """True si algo ha cambiado de verdad entre dos capturas (no cuentan el cursor que parpadea ni el reloj)."""
    if a == b:
        return False
    try:
        return bool(gui.effect(a, b)["changed"])
    except Exception:  # noqa: BLE001
        return True


def _win_box(png, items, title):
    """La caja de la ventana del `dins` (la de `gui.window`), o None si no se ve."""
    try:
        return gui.window(png, items, title)
    except Exception:  # noqa: BLE001
        return None


def _in_box(it, b):
    x, y = it["x"] + it.get("w", 0) / 2, it["y"] + it.get("h", 0) / 2
    return b[0] <= x <= b[2] and b[1] <= y <= b[3]


def _work_box(png, items, win):
    """La caja de la ventana con la que se trabaja, para girar la rueda solo dentro de ella: la del `dins` (False si no
    se ve: lo de otra ventana no vale para el paso) o, sin `dins`, la de delante (`gui.front`); None si no se distingue
    ninguna (entonces, en toda la pantalla)."""
    if win:
        return _win_box(png, items, win) or False
    try:
        fr = gui.front(png, items)
    except Exception:  # noqa: BLE001
        fr = None
    return tuple(fr["box"]) if fr and fr.get("box") else None


def _win_front(png, items, title):
    """¿La ventana del `dins` es la de delante? True; False si no se ve o delante hay otra; None si no se sabe cuál está
    delante (`gui.front` no la distingue)."""
    b = _win_box(png, items, title)
    if not b:
        return False
    try:
        fr = gui.front(png, items)
    except Exception:  # noqa: BLE001
        fr = None
    if not fr or not fr.get("box"):
        return None
    if fr.get("title") and vmlib.norm(title) in vmlib.norm(fr["title"]):
        return True
    f = fr["box"]
    common = max(0, min(b[2], f[2]) - max(b[0], f[0])) * max(0, min(b[3], f[3]) - max(b[1], f[1]))
    both = (b[2] - b[0]) * (b[3] - b[1]) + (f[2] - f[0]) * (f[3] - f[1]) - common
    return common >= 0.7 * both      # las dos cajas son la misma ventana


_OPS = set("();<>|&")

_HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_]\w*)\1")
# (REV2-G1) Opciones que escriben, mueven la salida o ejecutan otra cosa: solo si la orden vieja ya las llevaba.
_WRITE_SHORT = set("ioOCt")
_WRITE_LONG = ("--output", "--in-place", "--target-directory", "--directory", "--file=", "of=")
_FIND_WRITE = {"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprint0", "-fprintf", "-fls"}
# (REV2b) órdenes que borran, mueven o escriben: su ruta corregida tiene que ser casi el mismo archivo, no otro de la carpeta
_DESTROY = {"rm", "rmdir", "unlink", "shred", "mv", "cp", "install", "ln", "tee", "truncate", "dd", "chmod", "chown", "chgrp",
            "setfacl", "touch"}
# (REV2b) opciones que PROTEGEN (añadir en vez de machacar, no pisar, preguntar antes): la corregida no las puede perder
_GUARD_SHORT = {"tee": set("a"), "cp": set("ni"), "mv": set("ni"), "rm": set("iI"), "ln": set("i")}
_GUARD_LONG = {"--append", "--no-clobber", "--interactive", "--preserve-root", "--one-file-system"}
_APPEND = re.compile(r""">>\s*("[^"]*"|'[^']*'|[^\s;|&<>]+)""")


def _words(cmd):
    """(REV-2) Las palabras de una orden según la shell (`shlex`), sin el sudo de delante ni sus opciones; None si no se
    entiende (comillas mal cerradas)."""
    try:
        words = shlex.split(str(cmd or ""))
    except ValueError:
        return None
    return _strip_sudo(words)


def _strip_sudo(words):
    words = list(words)
    while words and (words[0] == "sudo" or (words[0].startswith("-") and words[0] != "-")):
        words = words[1:]
    return words


def _is_path_or_option(word):
    """(REV-2) Lo que la IA puede cambiar en la orden corregida: una opción («-m», «--recursive») o una ruta
    («/srv/x», «~/notas», «./a»)."""
    return word.startswith(("-", "/", "~", "./", "../")) or "/" in word


def _parse(cmd):
    """(REV2) Una orden partida como la shell: (trozos, operadores de control, salidas, entradas) o None si no se entiende.
    Cada trozo es la lista de palabras de un programa (sin sudo); las salidas, los destinos de `>`/`>>`/`&>`; las entradas,
    (operador, lo que entra) de `<`, `<<`, `<<<`. Del heredoc de la orden vieja solo cuenta la marca (el texto de dentro
    no son palabras de la orden)."""
    s = str(cmd or "")
    m = _HEREDOC.search(s)
    if m:
        rest = re.split(r"\n|\\n", s[m.end():], maxsplit=1)[0]
        s = s[:m.start()] + "<< EOF " + rest
    try:
        lex = shlex.shlex(s, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        toks = list(lex)
    except ValueError:
        return None
    segs, ops, outs, ins, cur, k = [], [], [], [], [], 0
    while k < len(toks):
        t = toks[k]
        if t and set(t) <= _OPS and (">" in t or "<" in t):
            if k + 1 >= len(toks):
                return None
            target = toks[k + 1]
            if cur and cur[-1].isdigit():
                cur.pop()      # «2>»: el número es el canal, no una palabra
            if t.endswith("&") and target.isdigit():
                pass      # «2>&1»: a otro canal, no a un archivo
            elif ">" in t:
                outs.append(target)
            else:
                ins.append((t, target))
            k += 2
            continue
        if t and set(t) <= _OPS:
            ops.append(t)
            segs.append(_strip_sudo(cur))
            cur = []
        else:
            cur.append(t)
        k += 1
    segs.append(_strip_sudo(cur))
    return segs, ops, outs, ins


def _near_path(p, olds, strict=False):
    """(REV2-G1) ¿La ruta nueva `p` se parece a alguna de la orden vieja? La misma, /dev/null, en la misma carpeta (que no
    sea «/») o con pocas letras distintas (`difflib` ≥ 0,8). Con `strict` (REV2b: la orden borra, mueve o escribe) no
    basta la misma carpeta: tiene que ser casi la misma ruta Y casi el mismo nombre de archivo (más de 0,8): «a.txt» no
    pasa a ser «notes.txt» ni «hosts.bak», «hosts»."""
    if p == "/dev/null" or p in olds:
        return True
    folder = os.path.dirname(p.rstrip("/"))
    for o in olds:
        near = difflib.SequenceMatcher(None, p, o).ratio() >= 0.8
        if strict:
            a, b = os.path.basename(p.rstrip("/")), os.path.basename(o.rstrip("/"))
            if near and a and b and difflib.SequenceMatcher(None, a, b).ratio() > 0.8:
                return True
            continue
        if (folder not in ("", "/") and folder == os.path.dirname(o.rstrip("/"))) or near:
            return True
    return False


def _guards(words):
    """(REV2b) Las opciones de `words` que protegen: «-a» de tee, «-n» e «-i» de cp y mv, «-i» de rm, «--no-clobber»…"""
    short, out = _GUARD_SHORT.get(words[0].lower() if words else "", set()), set()
    for w in words[1:]:
        if w.lower().split("=", 1)[0] in _GUARD_LONG:
            out.add(w.lower().split("=", 1)[0])
        elif re.match(r"^-[A-Za-z]+$", w):
            out |= set(w[1:]) & short
    return out


def _append_targets(cmd):
    """(REV2b) Los destinos a los que la orden AÑADE (`>>`), sin sus comillas (del heredoc solo cuenta lo de antes)."""
    s = str(cmd or "")
    m = _HEREDOC.search(s)
    return {x.strip("\"'") for x in _APPEND.findall(s[:m.start()] if m else s)}


def _write_marks(words):
    """(REV2-G1) Las opciones de `words` que escriben, mueven la salida o ejecutan otra cosa («-i», «-o», «-O», «-C», «-t»,
    «--output…», «of=», «-delete»…), como un conjunto de marcas para compararlas con las de la orden vieja."""
    marks, find = set(), bool(words) and words[0].lower() == "find"
    for w in words[1:]:
        lw = w.lower()
        for long in _WRITE_LONG:
            if lw.startswith(long):
                marks.add(long)
        if find:
            if w in _FIND_WRITE:
                marks.add(w)
        elif re.match(r"^-[A-Za-z]", w) and not w.startswith("--"):
            marks |= set(re.match(r"^-([A-Za-z]+)", w).group(1)) & _WRITE_SHORT
    return marks


def _paths(words):
    """Las rutas de unas palabras, también la de «--opcion=/ruta»."""
    out = []
    for w in words:
        if w.startswith("-"):
            if "=" in w and "/" in w.split("=", 1)[1]:
                out.append(w.split("=", 1)[1])
        elif _is_path_or_option(w):
            out.append(w)
    return out


def retype_problem(old, new):
    """(REV-2, REV2) Por qué `new` NO es «la misma orden» que `old`, solo corregida; "" si lo es. Ante la duda, no.
    - Operadores de control (; && || | & y paréntesis): solo la misma tubería que ya tenía, con los mismos programas.
    - Sustituciones ($( ) y comillas invertidas): solo las que ya llevaba, igual escritas.
    - Salidas (>, >>, &>): solo a los mismos destinos que la vieja o a /dev/null. Entradas (<, <<, <<<): solo si la
      vieja ya tenía alguna (y un archivo de `<`, parecido a una ruta de la vieja).
    - En cada programa: el mismo (sin contar sudo), las mismas palabras sueltas en el mismo orden; solo cambian opciones o
      rutas. Una ruta nueva tiene que parecerse a una de la vieja (`_near_path`; si la orden borra, mueve o escribe, casi
      el mismo archivo) y no se añaden opciones que escriben o mueven la salida (`_write_marks`) si la vieja no las llevaba.
    - (REV2b) No pierde las opciones que protegen (`_guards`) ni pasa de añadir (>>) a machacar (>)."""
    new = str(new or "")
    if "\n" in new or "\r" in new:
        return "tiene que ser una sola orden, en un renglón"
    if any(x not in str(old or "") for x in re.findall(r"\$\([^)]*\)?|`[^`]*`?", new)):
        return "no puede llevar $( ) ni comillas invertidas"
    a, b = _parse(old), _parse(new)
    if not a or not b:
        return "no se entiende la orden (¿comillas mal cerradas?)"
    (sa, oa, outa, ina), (sb, ob, outb, inb) = a, b
    if ob != oa or len(sa) != len(sb):
        return "tiene que ser una sola orden sencilla: sin ; && || | & ni ( ) (salvo la misma tubería que ya tenía)"
    if any(t != "/dev/null" and t not in outa for t in outb):
        return "solo puede mandar la salida (> >>) a donde ya la mandaba la orden o a /dev/null"
    if any(t in outb and t not in _append_targets(new) for t in _append_targets(old)):
        return "no puede pasar de añadir (>>) a machacar (>) el mismo archivo"
    if any(t != "/dev/null" and t not in outb for t in outa):      # (revisión del 31-12: «echo hola > f» → «echo hola»)
        return "no puede dejar de escribir en el archivo donde escribía la orden"
    if inb and not ina:
        return "no puede añadir entradas (< << <<<) que la orden no tenía"
    old_words = {w for seg in sa for w in seg} | set(outa) | {t for _, t in ina}
    old_paths = [p for seg in sa for p in _paths(seg)] + outa + [t for op, t in ina if op == "<"]
    if any(op == "<" and not _near_path(t, old_paths) for op, t in inb):
        return "solo puede leer de archivos parecidos a los de la orden"
    for x, y in zip(sa, sb):
        if not x or not y or x[0].lower() != y[0].lower():
            return "tiene que ser la misma orden corregida, no otra distinta"
        if [w for w in x[1:] if not _is_path_or_option(w)] != [w for w in y[1:] if not _is_path_or_option(w)]:
            return "solo puede cambiar opciones o rutas de la orden, o llevar sudo delante"
        if any(w not in old_words and (set(w) & _OPS) for w in y):
            return "no puede llevar ; | & < > dentro de una palabra"
        strict = y[0].lower() in _DESTROY or bool(_write_marks(y))      # (REV2b: lo que borra, mueve o escribe)
        if any(not _near_path(p, old_paths, strict) for p in _paths(y[1:])):
            return "solo puede corregir rutas parecidas a las de la orden (la misma carpeta o pocas letras distintas)"
        if _guards(x) - _guards(y):
            return "no puede quitar una opción que protege (-a de tee; -n o -i de cp, mv y rm)"
        if _write_marks(y) - _write_marks(x):
            return "no puede añadir opciones que escriben o mueven la salida (-i, -o, -O, -C, -t, --output…)"
        if noop_marks(y) - noop_marks(x):      # (revisión del 31-12)
            return "no puede añadir opciones que solo simulan o no hacen nada (--dry-run, -s de apt, -n 0…)"
        px, py = _paths(x[1:]), _paths(y[1:])
        if len(px) >= 2 and px != py and sorted(px) == sorted(py):      # («cp a b» → «cp b a»: al revés)
            return "no puede cambiar el orden de las rutas: cambiaría de dónde a dónde va"
    return ""


def same_command(old, new):
    """(REV-2) ¿`new` es «la misma orden» que `old`, solo corregida? Las reglas, en `retype_problem`."""
    return not retype_problem(old, new)


def _program(cmd):
    """(M2) El programa de una orden, sin el sudo de delante (ni sus opciones): «sudo -E cat x» → «cat»."""
    words = str(cmd or "").split()
    while words and (words[0] == "sudo" or (words[0].startswith("-") and words[0] != "-")):
        words = words[1:]
    return words[0].lower() if words else ""


# (PENSAR-M) Antes de preguntar a la IA de rescate por una orden de terminal que ha fallado, se busca el renglón del error
# en los foros (`buscar.error`) y lo encontrado va en la consulta como datos. Una búsqueda por paso y 4 por ejecución (las
# de la caché no cuentan). En las pruebas (SCRIPTS_ASIX_PRUEBAS) solo se busca si `buscar.error` es uno de mentira: así
# ninguna prueba sale nunca a internet (como `host.launch_pt` con el Packet Tracer).
SEARCHES_PER_RUN = 4
PLAZO_FOROS = 12          # segundos como mucho que el paso espera a los foros (como la charla del Asistente)
_REAL_ERROR = buscar.error
_REAL_COMO = buscar.como
# (desatasco, parte 2) un fallo SIN renglón de error (no se abre la terminal, algo tapa, la ventana está detrás) también se
# busca en los foros, con una frase corta y fija por motivo y sistema: nunca nada de la pantalla, del alumno ni de sus
# máquinas. Los motivos que no están aquí no se buscan (la máquina colgada o en negro, lo de VirtualBox, lo de la persona…)
COMO_POR_MOTIVO = {
    "sin_terminal": {"windows": "open powershell window keyboard shortcut", "linux": "open terminal emulator keyboard shortcut"},
    "terminal_ocupada": {"windows": "command hangs does not return prompt", "linux": "command hangs does not return prompt"},
    "tapado": {"windows": "close popup dialog covering window", "linux": "close popup dialog covering window"},
    "sin_foco": {"windows": "bring window to front keyboard", "linux": "bring window to front keyboard"},
}


def _error_row(text):
    """El primer renglón de la salida con un error conocido (los de `term.ERRORS` o los de permisos, `term.ROOT_ERRORS`):
    es lo único de la pantalla que puede buscarse en internet. "" si no hay ninguno."""
    for line in str(text or "").split("\n"):
        flat = ocr.norm(line).replace(" ", "")
        if line.strip() and (term.errors_in(line) or any(rx.search(flat) for rx in term._ROOT_RX)):
            return line.strip()
    return ""


class Recovery:
    """La parte del ejecutor que desatasca un paso. Se mezcla en `engine.Run`."""

    def run_action(self, action, marks=None):
        """Ejecuta una acción corta de las que puede proponer la IA (o de las recordadas)."""
        if self._stop:
            raise core.Stopped()      # tras «Parar» no se aplica ninguna, ni de la IA ni de la memoria
        m = re.match(r'^([a-z_]+)(?: "(.*)")?$', action)
        fn, arg = m.group(1), (m.group(2) or "").replace("$", "")
        if fn == "clic_marca":
            b = next((x for x in (marks or []) if str(x["n"]) == arg), None)
            if b:
                self.click(b["x"] + b["w"] / 2, b["y"] + b["h"] / 2)
        elif fn in ("clic_n", "doble_clic_n", "clic_dret_n"):      # el elemento número N de la lista que vio la IA
            el = (getattr(self, "_els", None) or {}).get(int(arg)) if arg.isdigit() else None
            if el:
                self.click(el["x"] + el["w"] / 2, el["y"] + el["h"] / 2, CLICKS[fn], fn == "doble_clic_n")
        elif fn in ("clic_text", "doble_clic_text", "clic_dret_text", "tecla", "espera"):
            self.step({"fn": fn, "a": [arg, "", ""]})
        elif fn == "igual":       # el texto del paso, aquí, se llama de otra manera
            self.swap[self.i] = arg
        elif fn == "roda":
            way, _, n = arg.partition(" ")
            self.step({"fn": "roda", "a": [way, n or "5", ""]})
        elif fn == "roda_n":      # la rueda sobre la lista del elemento N que vio la IA (ella elige la lista y el sentido)
            n, _, way = arg.partition(" ")
            el = (getattr(self, "_els", None) or {}).get(int(n)) if n.isdigit() else None
            if el:
                self.roll(el, -1 if way == "amunt" else 1)
        elif fn == "atras":       # lo deshace el programa con su lista cerrada (rectify.py), nunca la IA
            self.back_last()

    def roll(self, el, way):
        """El `roda_n` de la IA: la IA decide sobre qué lista (la del elemento `el`) y en qué sentido; cuánto, el programa.
        Si el paso busca un texto, se gira hasta que sale o la lista se acaba (`_wheel_find`); si no, 5 muescas. Nunca
        fuera de la ventana con la que se trabaja (la del `dins` o, si no se ve, la de delante): si `el` cae fuera (la tira
        de una terminal de detrás), se gira sobre las listas de dentro de esa ventana."""
        st = self.steps[self.i] if 0 <= self.i < len(self.steps) else {}
        win = self.subst(st.get("w") or "").strip() or None
        lk = self.look(fresh=True)
        box = _work_box(lk["png"], lk["items"], win)
        seen = bool(box)      # la ventana del `dins` (o, sin `dins`, la de delante) se ve
        box = box if box is not False else _work_box(lk["png"], lk["items"], None)
        spots = [(int(el["x"] + el["w"] / 2), int(el["y"] + el["h"] / 2))]
        if box and not _in_box(el, box):
            self.say("La IA ha elegido algo de otra ventana: giro la rueda sobre las listas de la ventana con la que trabajo.")
            spots = [(int(x), int(y)) for x, y, _ in rescue.scroll_points(lk["items"], self.machine().size(), None, box)]
        wanted = (self.swap.get(self.i) or self.subst(st["a"][0])).strip() if st.get("fn") in rescue.TEXT_STEPS else ""
        if not wanted:
            self._wheel(way, 5, spots[0])
            return
        old, end = self.win, time.time() + 2 * LIST_TIME
        self.win = win if seen else None      # `find` mira solo dentro de la ventana del `dins`
        try:
            for spot in spots:
                if time.time() > end or self._wheel_find(wanted, (way,), [spot], turns=8):
                    return
        finally:
            self.win = old

    def stable(self, action, els=None):
        """Lo que se recuerda de una acción que ha funcionado, o None si no se recuerda: un clic en un número se guarda con
        el texto de ese elemento (el número no vale otro día); ni Alt+Tab, ni teclas que confirman, ni clics en el
        indicador de una terminal (dependen del usuario y del equipo), ni textos de riesgo, ni esperas."""
        fn, _, arg = action.partition(" ")
        arg = arg.strip('"')
        if fn in ("clic_n", "doble_clic_n", "clic_dret_n"):
            el = (els or {}).get(int(arg)) if arg.isdigit() else None
            if not el or el["kind"] != "text":
                return None
            fn, arg = fn.replace("_n", "_text"), el["text"]
        if fn in ("clic_text", "doble_clic_text", "clic_dret_text"):
            bad = not arg or _banned(arg) or term.is_prompt(arg) or re.search(r"[>$#]\s*$", arg)
            return None if bad else f'{fn} "{arg}"'
        if fn == "tecla":
            return None if arg.strip().lower().replace(" ", "") in UNSAVED_KEYS else action
        return None if fn in ("espera", "reintenta", "clic_marca", "roda_n", "atras") else action      # (roda_n: el número)

    def mem_ok(self, action):
        """Una solución recordada solo se repite si pasa el mismo cerrojo que lo que propone la IA."""
        fn, _, arg = action.partition(" ")
        arg = arg.strip('"')
        if fn == "tecla":
            return ai.safe_key(arg)
        return not (fn in ("clic_text", "doble_clic_text", "clic_dret_text") and _banned(arg))

    def _same_goal(self, i, action):
        """(auditoría a la contra) Lo recordado no cambia lo que busca el paso: un `igual "X"` (en esta máquina el texto
        se llama X) nunca es un texto de riesgo y, si el paso solo mira (`LOOK_STEPS`), X tiene que ser el mismo texto
        leído de otra manera (`_alike`, en los dos sentidos) o el mismo en otro idioma (`rescue.same`): si no, un archivo
        de memoria tocado a mano haría «salir» una comprobación con cualquier texto de la pantalla."""
        fn, _, arg = str(action).partition(" ")
        if fn != "igual":
            return True
        new = arg.strip().strip('"').strip()
        if not new or _banned(new):
            return False
        st = self.steps[i] if 0 <= i < len(self.steps) else {}
        if st.get("fn") not in LOOK_STEPS:
            return True
        try:
            wanted = str(self.subst((st.get("a") or [""])[0])).strip()
        except Exception:  # noqa: BLE001
            wanted = str((st.get("a") or [""])[0]).strip()
        for alt in (x.strip() for x in wanted.split("|") if x.strip()):
            if _alike(alt, [new]) and _alike(new, [alt]):
                return True
        return bool(rescue.same(wanted, [{"text": new, "x": 0, "y": 0}]))

    def remembered(self, i, tried):
        """Aplica la solución que funcionó otra vez para este mismo paso (con su número: el mismo texto en otro paso no vale).
        True si ha hecho algo. Una que ya se aplicó y el paso sigue fallando se apunta, y a la segunda vez se olvida."""
        key = self.key(i)
        actions = core.mem_load().get(key)
        # (un archivo tocado a mano puede traer otra forma: solo vale una lista de textos)
        actions = [a for a in actions if isinstance(a, str) and a] if isinstance(actions, list) else []
        if not actions or self.on_pc():      # (en este ordenador no se repiten atajos de memoria)
            return False
        if "(memoria)" in tried:
            self.mem_failed(key, actions, tried)
            return False
        if screen.needs_student(self.look(fresh=True)["state"]):      # nunca se toca una pantalla del alumno con lo recordado
            return False
        actions = [a for a in actions if self.mem_ok(a) and self._same_goal(i, a)]
        if not actions:
            return False
        tried.append("(memoria)")
        self.note("Aplico la solución que funcionó la otra vez: " + ", ".join(actions), interno=True)
        for a in actions:
            try:
                self.run_action(a)
            except core.Stopped:
                raise
            except Exception:  # noqa: BLE001
                pass
        self.sleep(1)
        return True

    def mem_failed(self, key, actions, tried):
        """La solución recordada se aplicó y el paso falló igual: se apunta (una vez por intento) y a la segunda se olvida."""
        if "(memoria falló)" in tried:
            return
        tried.append("(memoria falló)")
        path = core.MEM / "soluciones-fallos.json"
        try:
            fails = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            fails = {}
        fails = fails if isinstance(fails, dict) else {}
        old = fails.get(key) if isinstance(fails.get(key), dict) else {}
        n = (old.get("n") or 0) + 1 if old.get("actions") == actions else 1      # si la solución es otra, se empieza de cero
        if n >= 2:
            fails.pop(key, None)
            data = core.mem_load()
            data.pop(key, None)
            self.write_mem("soluciones.json", data)
            # y la trampa de ese paso (rectify.py): las dos salieron de la misma vez. En esta pasada se sigue esquivando
            # el sitio malo: quitarlo ahora de `self.avoid` haría el mal clic enseguida
            traps = self._traps_file()
            if traps.pop(key, None) is not None:
                self.write_mem("evitar.json", traps)
            self.note("La solución que recordaba para este paso ha fallado dos veces: la olvido.", interno=True)
        else:
            fails[key] = {"actions": actions, "n": n}
        self.write_mem("soluciones-fallos.json", fails)

    def write_mem(self, name, data):
        try:
            core.MEM.mkdir(parents=True, exist_ok=True)
            (core.MEM / name).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass

    # ---------------------------------------------------------------- rescate de un paso que no encuentra su texto

    def unstick(self, i, tried):
        """Un paso no encuentra su texto: prueba, de lo más inocente a lo más atrevido, a dejarlo a la vista.

        True si lo ha conseguido y hay que repetir el paso. Cada prueba se comprueba sola (¿se ve ahora el texto?) y,
        si no sirve, se deshace. Lo que ha funcionado queda en `tried` (para recordarlo) y en los avisos del informe."""
        st = self.steps[i]
        rungs = rescue.ladder(st["fn"])
        wanted = (self.swap.get(i) or self.subst(st["a"][0])).strip()
        if not rungs or not wanted or "(rescate)" in tried:
            return False
        tried.append("(rescate)")
        m, extra, skip, nice = self.machine(), [], None, {}
        win = self.subst(st.get("w") or "").strip() or None      # con `dins`, solo vale lo que salga dentro de esa ventana
        picky = st["fn"] != "espera_text"      # los pasos que pulsan: un acierto flojo o un sitio malo no está «a la vista»
        if st["fn"] == "espera_text" and i > 0 and self.steps[i - 1]["fn"] == "executa":
            cmd = (self.last_out or {}).get("cmd")      # la orden recién escrita no cuenta como «ya ha salido el texto»
            skip = cmd if cmd and len(cmd) > 8 else None

        def look(wait=0.0, first=False):
            """Lee la pantalla: (el texto con el que seguir —el buscado u otro que dice lo mismo— o None, lo leído).
            La primera lectura es la doble (a tamaño real y ampliada): lo que una no ve, a veces lo lee la otra."""
            if wait:
                self.sleep(wait)
            self.screen = self.awake()
            items = (ocr.read_union if first else ocr.read)(self.screen)
            if skip:
                items = [it for it in items if not vmlib.shows_command([it], skip)]
            if not first and secret(items):      # en mitad del rescate ha salido algo del alumno: no se toca nada más
                raise _Blocked()
            mine = inside(items)
            if any(not (picky and (h.get("loose") or self.avoided(i, h))) for h in ocr.find_all(mine, wanted) if h["rank"] < 5):
                return wanted, items
            hit = rescue.same(wanted, mine, extra)
            if hit:
                nice[hit[0]] = hit[1]      # el lector puede haber pegado las palabras: para contarlo se usa el nombre limpio
            return (hit[0] if hit else None), items

        def inside(items):
            """Lo leído que cuenta: con `dins`, solo lo que está dentro de esa ventana (en otra no es lo que pide el paso)."""
            if not win:
                return items
            b = _win_box(self.screen, items, win)
            return [it for it in items if _in_box(it, b)] if b else []

        def found(text, how, action=None):
            if text != wanted:
                self.swap[i] = text
                tried.append(f'igual "{text}"')
                how = how.replace(f"«{text}»", f"«{nice.get(text, text)}»")
                how += f" (En el código pone «{wanted}»; en esta máquina se llama «{nice.get(text, text)}».)"
            if action:
                tried.append(action)
            self.note(how)
            return True

        def secret(items):
            """La pantalla pide una contraseña o un permiso: eso lo contesta el alumno, nunca el rescate."""
            return self.students_screen(items, lambda: screen.state(self.screen, items, self.os_kind(), m.size()))

        text, items = look(first=True)
        if secret(items):
            if getattr(self, "_secret_asked", None) == i:      # ya se le pidió en este paso y sigue ahí: el paso falla sin tocar nada
                return False
            self._secret_asked = i
            if vmlib.is_locked(items) or vmlib.asks_admin(items):
                self._student_wait(self.guard)
            else:      # la escribe el alumno: se le espera mirando, sin que tenga que pulsar nada

                def gone():
                    self.screen = self.awake()
                    return not secret(ocr.read(self.screen))
                self._student_wait(self.wait_student, "La máquina está pidiendo una contraseña: escríbela tú en ella (o "
                                   "cancela). Sigo sola.", gone)
            tried.remove("(rescate)")      # resuelto eso, el paso se repite y, si hace falta, se puede rescatar de verdad
            return True
        if text == wanted:      # ya está a la vista (la pantalla tardó): basta con repetir el paso
            return True
        self.say(f"No veo «{wanted}». Pruebo a encontrarlo de otra manera…", "warn")

        # 1. el mismo botón con otro nombre o en otro idioma
        if not text and st["fn"] != "espera_text" and len(wanted) <= 60:
            asked = [q.strip() for q in wanted.split("|") if q.strip()]
            extra = [n for q in asked for n in eyes.translate(q) if vmlib.norm(n) not in map(vmlib.norm, asked)]
            hit = rescue.same(wanted, inside(items), extra) if extra else None
            if hit:
                text, nice[hit[0]] = hit
        if text:
            return found(text, "El botón está en pantalla con otro nombre: uso ese. Si no era lo mismo, corrige el paso.")

        # 2. está en la ventana de detrás. Con `dins`: si esa ventana ya está delante, lo que falta no está en otra (estará
        # más arriba o más abajo); y tras Alt+Tab solo vale si delante ha quedado ESA ventana
        if "ventana" in rungs and not (win and _win_front(self.screen, items, win)):
            self.say("Miro en la ventana de detrás (Alt+Tab)…")
            before, sent = self.screen, getattr(m, "last_input", None)
            m.key("alt+Tab")
            text, now = look(1.3)
            if text and win and _win_front(self.screen, now, win) is False:
                self.say(f"Delante ha quedado otra ventana, no «{win}»: vuelvo a la de antes.")
                text = None
            if text:
                return found(text, f"«{text}» no estaba a la vista y ha aparecido al cambiar de ventana con Alt+Tab (estaba en la "
                                   "ventana de detrás, o algo la tapaba). Conviene que el paso anterior deje delante la ventana correcta.",
                             '(tecla "alt+Tab")')
            m.key("alt+Tab")
            self.sleep(1.2)
            back = vmlib.changed_share(before, m.screenshot()) <= 0.03
            if back:      # (M85) de ida y vuelta y delante lo mismo de antes: no ha abierto nada (rectify.snap_keep)
                self.snap_keep(sent)
            if win and not back:      # no ha vuelto la de antes: no se toca nada más
                self.note(f"Después de mirar con Alt+Tab no ha vuelto delante la ventana de antes; no sigo probando. "
                          f"Deja delante «{win}» y repite el paso.")
                return False

        # 3. puede que la orden aún no haya acabado: se espera otra vez lo mismo (entre 10 y 90 segundos)
        if "espera" in rungs:
            try:
                more = min(max(float(str(st["a"][1]).replace(",", ".") or 60), 10), 90)
            except ValueError:
                more = 60
            self.say(f"Espero {int(more)} s más, por si aún no ha terminado…")
            if self.locate(wanted, 1, more, skip_cmd=skip):
                return found(wanted, f"«{wanted}» ha tardado en salir más de lo que decía el paso: he esperado otra vez. "
                                     "Sube el tiempo de ese espera_text.")

        # 4. está más abajo o más arriba en la lista
        if "lista" in rungs:
            # cuánto girar de cada vez: que lo de antes y lo de después se solapen, para no saltarse nada
            linux = m.os_kind() != "windows"
            notch, looks = (3, 12) if linux else (max(5, round(m.size()[1] / 150)), 8)
            end = time.time() + 75
            text, items = look()
            if text:
                return found(text, f"«{text}» ha aparecido al volver a mirar la pantalla.")
            # solo sobre las listas de la ventana con la que se trabaja (nunca sobre otra, y menos sobre una terminal de detrás)
            box = _work_box(self.screen, items, win)
            for x, y, left in (rescue.scroll_points(items, m.size(), self.last_point, box) if box is not False else ()):
                m.move(x, y)
                self.sleep(1.2)      # que salga ya el cartelito del ratón, si lo hay, y no se confunda con un movimiento
                for way, name, word in ((1, "bajando", "avall"), (-1, "subiendo", "amunt")):
                    moved, stop = 0, min(end, time.time() + LIST_TIME)
                    for _ in range(looks):
                        if time.time() > stop:      # una lista larguísima: ni toda la tarde aquí ni sin probar las demás
                            break
                        before = m.screenshot()
                        m.scroll(x, y, way * notch)
                        self.sleep(0.7)
                        if vmlib.changed_share(before, m.screenshot()) < 0.003:      # no se mueve: no hay lista o se ha acabado
                            break
                        text, now = look()
                        if not text and rescue.same_rows(items, now, left, m.size()[0]):      # los textos siguen en su sitio
                            break
                        items = now
                        if not moved:
                            self.say(f"Lo busco {name} en la lista…")
                        moved += notch
                        if text:
                            self.last_point = (x, y)      # para que un «roda» recordado gire sobre la misma lista
                            return found(text, f"«{text}» no estaba a la vista: lo he encontrado {name} en la lista. "
                                               "Añade antes un paso «roda» para que no haga falta buscarlo.", f'roda "{word} {moved}"')
                    if moved:
                        m.scroll(x, y, -way * moved)      # se deja la lista donde estaba
                        self.sleep(0.7)

        # 5. es una entrada de un menú que está cerrado
        if "menu" in rungs:
            text, items = look()
            if text:
                return found(text, f"«{text}» ha aparecido al volver a mirar la pantalla.")
            bar = rescue.menu_bar(items)
            if bar:
                self.say("Lo busco dentro de los menús de la ventana…")
                before = self.screen
                for name, x, y in bar[:8]:
                    m.click(x, y)
                    text, _ = look(0.8)
                    if text:
                        return found(text, f"«{text}» está dentro del menú «{name.capitalize()}»: lo he abierto antes. "
                                           "Añade al código un clic_text con ese menú.", f'clic_text "{name}"')
                    m.click(x, y)      # volver a pulsar el nombre cierra el menú
                    self.sleep(0.5)
                if vmlib.changed_share(before, m.screenshot()) > 0.03:      # al pulsar se ha puesto delante otra ventana
                    m.key("alt+Tab")
                    self.sleep(1.2)

        # 6. algo lo tapa. Escape no se puede deshacer y cierra lo que esté delante: solo se pulsa si eso puede ser algo que
        # tapa (un menú, un aviso sin barra ni botones) o no se reconoce nada; si es una ventana o un diálogo de la práctica,
        # lo decide la IA, que tiene `atras` (M75; segundo añadido, M). Con el alumno delante se le ofrece, avisándole
        if "escape" in rungs:
            text, items = look()
            if text:
                return found(text, f"«{text}» ha aparecido al volver a mirar la pantalla.")
            if secret(items):      # no se cierra con Escape una ventana que pide contraseña: el paso falla y ya está
                return False
            risk = self.escape_risk(items, win)
            what, it = SHUT[risk] if risk else ("", "")
            what = what.format(win=win)
            if self.onfail == "ask":
                self._offer_escape = i
                if risk:      # (detrás de lo que ya haya apuntado rectificar para esa tarjeta, que se queda)
                    old = self.__dict__.get("_why_extra")
                    self._why_extra = (i, (old[1] if old and old[0] == i else "") + f" (Ojo: {what}: si pulsas «Pulsar "
                                       "Escape y reintentar», puede cerrarse y perderse lo que tenga.)")
                return False
            if risk:
                tried.append(f"(sin escape: {SHUT_AI.get(risk, what)})")      # (la IA lo sabrá: `tried_text`)
                self.say(f"No pulso Escape: {what} y podría cerrar{it}.")
                return False
            self.say("Pulso Escape por si algo lo tapa…")
            before, sent = self.screen, getattr(m, "last_input", None)
            m.key("Escape")
            text, _ = look(1.2)
            if vmlib.changed_share(before, self.screen) <= 0.03:      # (M85) no ha cambiado nada: no ha cerrado ni abierto nada
                self.snap_keep(sent)
            if text:
                return found(text, f"Algo tapaba «{text}» (un aviso o un menú abierto): lo he cerrado con Escape. Repasa las capturas de ese punto.",
                             'tecla "Escape"')
        return False

    def escape_risk(self, items, win):
        """Qué cerraría el Escape del rescate en la pantalla de ahora (`self.screen`, leída en `items`), o "" si lo de delante
        puede ser algo que tapa (un menú, un desplegable, un aviso sin barra ni botones) o no se reconoce ninguna ventana:
        "dins" (delante está la ventana del `dins` del paso), "buttons" (a la vista hay botones de aceptar, cancelar o de una
        pregunta: un diálogo o una hoja de Propiedades, que Escape cancelaría; se miran en toda la pantalla, por si
        `gui.front` se equivoca), "bar" (lo de delante tiene barra de título propia: es una ventana, `undo.own_bar`) u
        "opened" (lo de delante ya estaba delante después de la última acción del guion, la foto de rectify.py: lo abrió la
        práctica). M75; segundo añadido, M y N.
        Revisión 3: un menú no cambia la ventana de delante. Si lo de delante es el MENÚ que abrió la última acción del
        guion (lo natural de un clic derecho, F) y sigue abierto, Escape lo cierra a él solo: ni el `dins`, ni la barra ni
        los botones de la ventana de detrás cuentan. Con una caja pequeña sin barra delante, solo cuentan sus botones. Y
        "opened" solo si esa ventana no estaba ya delante ANTES de la última acción."""
        png = self.screen
        snap = self._snaps().get(self.cur)
        if self._menu_open(snap, png, items):
            return ""
        if win and _win_front(png, items, win):
            return "dins"
        try:
            fr = gui.front(png, items)
        except Exception:  # noqa: BLE001  (sin imagen de verdad o sin ventana clara: no se reconoce nada delante)
            fr = None
        box = tuple(fr["box"]) if fr and fr.get("box") else None
        bar = bool(box) and undo.own_bar(items, png, box)
        w, h = self.machine().size()
        small = bool(box) and not bar and undo._area(box) < undo.MENU_MAX * w * h      # un menú o un desplegable delante
        if any(re.sub(r"[^a-z0-9]", "", ocr.fold(it["text"])) in _ANSWERS and (not small or _in_box(it, box)) for it in items):
            return "buttons"
        if not box:
            return ""
        if bar:
            return "bar"
        after = snap.get("after") if snap else None
        if after is not None:
            fa = self._front_of(after, items if after == png else None)
            fb = self._front_of(snap["png"]) if snap.get("png") is not None else None
            if undo._same(fa, {"box": box}) and not undo._same(fb, {"box": box}):
                return "opened"
        return ""

    def _menu_open(self, snap, png, items):
        """¿Lo de delante es el menú que abrió la acción de la última foto (de este paso o de los 4 de antes) y sigue
        abierto? Se mide como `atras` (`rectify.back_last`): el efecto con las dos capturas de la foto y si sigue ahí con
        la pantalla de ahora. Un menú dentro de una hoja que ya estaba con sus botones a la vista no es "menu" (`undo.kind`)."""
        if not snap or not self._snap_near(snap, self.i):
            return False
        own = self._own_effect(snap)
        if not own or own["kind"] != "menu" or own.get("bar"):
            return False
        # (revisión 4) solo lo natural de un clic derecho (F) o lo que abrió un acierto flojo; nunca una caja con barra propia
        # (un diálogo con su título y su ✕, aunque `undo.kind` lo lea como menú) ni, salvo tras un clic derecho, lo que
        # `gui.front` ve como una ventana nueva delante: con acierto firme no se cierra nada por su cuenta (regla M)
        fn = str(snap.get("action") or "").split(" ", 1)[0] if snap.get("fn") == "ia" else str(snap.get("fn") or "")
        right = fn.startswith("clic_dret")
        if not right and not self._weak(snap, own):
            return False
        fr = self._front_of(png, items)
        frbox = tuple(fr["box"]) if fr and fr.get("box") else None
        if frbox and not undo._same(fr, own.get("fb")) and (not right or undo.own_bar(items, png, frbox)):
            return False
        if own.get("box") and undo.own_bar(items, png, tuple(own["box"])):
            return False
        return self._still_open(own, {"png": png, "items": items})

    def try_unstick(self, i, tried):
        if self.on_pc():
            return False      # en este ordenador no se prueban atajos ni se cambia de ventana: se pregunta al alumno
        try:
            return self.unstick(i, tried)
        except core.Stopped:
            raise
        except _Blocked:
            self._student_wait(self.guard)      # ha salido algo del alumno en mitad del rescate: se le espera y se repite el paso
            return True
        except Exception as e:  # noqa: BLE001
            self.say(f"No he podido probar otras maneras: {e}", "warn")
            return False

    # ---------------------------------------------------------------- la IA

    def elements(self, lk):
        """Lo que se ve, numerado, para la IA: los textos (lectura doble) y los iconos sin texto, cada uno con dónde está
        («ventana X», «barra de tareas», «escritorio…»). Devuelve (lista, imagen con esos números dibujados o None)."""
        png, m = lk["png"], self.machine()
        items = ocr.read_union(png)
        try:
            front = gui.front(png, items)
        except Exception:  # noqa: BLE001
            front = None
        w, h = m.size()

        def where(x, y):
            if front and front["box"][0] <= x <= front["box"][2] and front["box"][1] <= y <= front["box"][3]:
                return f"ventana «{front['title'][:30]}»" if front.get("title") else "ventana de delante"
            if self.os_kind() == "windows" and y > self.floor():
                return "barra de tareas"
            return "barra superior" if self.os_kind() != "windows" and y < 0.035 * h else "escritorio o ventana de detrás"

        texts = [it for it in items if it["text"].strip() and (len(it["text"].strip()) > 1 or it["text"].strip().isalnum())]
        inside = lambda it: bool(front) and front["box"][0] <= it["x"] <= front["box"][2] and front["box"][1] <= it["y"] <= front["box"][3]  # noqa: E731
        texts = sorted(texts, key=lambda it: not inside(it))[:100]      # lo de la ventana de delante, primero
        try:
            icons = vmlib.icon_boxes(png, items)[:25]
        except Exception:  # noqa: BLE001  (sin imagen de verdad no hay iconos)
            icons = []
        rows = [("text", it["text"].strip(), it["x"], it["y"], it["w"], it["h"]) for it in texts]
        rows += [("icon", "", b["x"], b["y"], b["w"], b["h"]) for b in icons]
        rows.sort(key=lambda r: (round(r[3] / 12), r[2]))      # de arriba abajo y de izquierda a derecha
        els = [{"n": n, "kind": k, "text": t, "where": where(x + bw / 2, y + bh / 2), "x": x, "y": y, "w": bw, "h": bh}
               for n, (k, t, x, y, bw, bh) in enumerate(rows, 1)]
        try:
            image = None if self.on_pc() else vmlib.draw_marks(png, els)
        except Exception:  # noqa: BLE001
            image = None
        return els, image, front

    def tried_text(self, i, tried):
        """Lo ya probado, para que la IA no lo repita: lo que dice `tried` y lo que probó solo el rescate."""
        out = [t for t in tried if not t.startswith("(")]
        out += ["la IA ya propuso " + t[5:-1] for t in tried if t.startswith("(ia: ")]
        for t in tried:      # lo que apunta rectificar (rectify.py) y el motivo de una respuesta que no valía
            if t.startswith("(ia rechazada: "):
                out.append("tu respuesta anterior no se podía hacer: " + t[15:-1])
            elif t.startswith("(ia deshecha: "):      # (solo la clase, «un diálogo»: lo leído en la pantalla va en lo visto)
                act, _, que = t[14:-1].partition(" | ")
                out.append(f"tu acción anterior ({act}) abrió {que or 'algo'}, que no tocaba; el programa lo ha cerrado")
            elif t.startswith("(memoria deshecha: "):      # (S5c-10: rectify, lo recordado de otro día, ya olvidado)
                act, _, que = t[19:-1].partition(" | ")
                out.append(f"la solución recordada de otra vez ({act}) abrió {que or 'algo'}, que no tocaba; el programa "
                           "lo ha cerrado y la ha olvidado")
            elif t.startswith("(ia atras: "):      # (rectify.back_last: solo la clase; el título va en lo visto)
                out.append(f"pediste atras y el programa ya ha cerrado {t[11:-1]}, sin aceptar nada")
            elif t.startswith("(el paso "):
                out.append(t[1:-1])
            elif t.startswith("(sin escape: "):      # (M75: lo de delante es de la práctica; el título va en lo visto)
                out.append(f"el rescate NO ha pulsado Escape: {t[13:-1]}, que Escape podría cerrar (si sobra, pide atras)")
        if "(ia repetida)" in tried:      # (P1: cuál era va en lo intentado, dentro de la valla, con todo lo ya probado)
            out.append("propusiste una acción que ya había fallado en este paso y el programa no la ha hecho: elige otra "
                       "distinta de las que hay en lo intentado en este paso; si vuelves a proponer la misma, el programa "
                       "deja de preguntarte por este paso")
        if "(rescate)" in tried:
            no_esc = any(t.startswith("(sin escape: ") for t in tried)
            rungs = [RUNGS[r] for r in rescue.ladder(self.steps[i]["fn"]) if r in RUNGS and not (no_esc and r == "escape")]
            out.append("el rescate automático ya probó: " + ", ".join(rungs))
        if "(memoria)" in tried:
            out.append("la solución que se recordaba de otra vez")
        return out

    def ai_context(self, i):
        """Lo que se le cuenta a la IA además de la pantalla, la parte de confianza: la ficha de la práctica, dónde está el
        paso, qué se esperaba y lo que el programa ya ha comprobado. La ficha va siempre la primera. (Nada leído de la
        pantalla ni escrito por la IA: eso va en `ai_seen`, dentro de la valla.)"""
        want = self.expect(i)
        known = []
        out = self.last_out if isinstance(self.last_out, dict) else None
        if out and self.last_kind == "orden":
            known.append(f"la última orden fue «{str(out.get('cmd', ''))[:80]}» y " + (
                "el indicador de la terminal ha vuelto" if out.get("back") else "el indicador de la terminal NO ha vuelto"))
        rows = [self.review_brief(), self.story(i, "head")]
        rows += [f"Lo que se esperaba ver: {want['expect']}"] if want["expect"] else []
        rows += [f"El error «{want['must_fail']}» se busca a propósito: que salga es lo correcto"] if want["must_fail"] else []
        rows += ["Lo que el programa ya ha comprobado: " + "; ".join(known)] if known else []
        if self.steps[i]["fn"] == "repeteix_fins":
            rows.append("Este paso ya es un bucle: el programa YA ha repetido la orden varias veces, esperando entre intentos "
                        "(el error dice cuántas veces, en cuántos segundos y qué ha ido saliendo). No contestes «reintenta» "
                        "ni «espera»: repetirla otra vez no arregla nada.")
        return "\n\n".join(r for r in rows if r)

    def ai_seen(self, i, front):
        """Lo que se le cuenta a la IA y sale de la pantalla o de la propia IA (el título de la ventana de delante lo lee
        el OCR; los avisos de los pasos anteriores pueden traer lo que dijo la IA): va dentro de la valla, como datos."""
        rows = [self.story(i, "past")]
        if front and front.get("title"):
            rows.append(f"Título de la ventana de delante (leído por el programa, puede estar mal): «{front['title'][:60]}»")
        return "\n".join(r for r in rows if r)

    # ---------------------------------------------------------------- insistir (P1): objetivo, historia y lo repetido

    PLAIN = {"executa": "Escribir en la terminal la orden «{0}» y esperar a que acabe",
             "executa_error": "Escribir en la terminal la orden «{0}» (tiene que dar un error a propósito)",
             "executa_tot": "Escribir en la terminal varias órdenes seguidas", "neteja": "Limpiar la terminal",
             "repeteix_fins": "Repetir la orden «{0}» hasta que salga lo esperado",
             "espera_text": "Esperar a que salga «{0}» en la pantalla", "ha_de_sortir": "Comprobar que sale «{0}»",
             "captura_vm": "Capturar la pantalla de la máquina (tiene que verse «{0}»)", "tecla": "Pulsar la tecla {0}",
             "roda": "Girar la rueda del ratón", "roda_fins": "Girar la rueda del ratón hasta ver «{0}»",
             "escriu": "Contestar lo que pregunta el programa de la terminal", "llegeix": "Leer un dato de la pantalla",
             "tecleja": "Escribir dentro del programa abierto", "omple": "Rellenar el campo «{0}»",
             "terminal": "Abrir una terminal", "clic": "Hacer clic en un punto de la pantalla"}

    def plain_step(self, st):
        """El paso dicho en llano para la IA («Hacer clic en «Red»»), sin lo que se teclea (puede ser una contraseña)."""
        fn, a = st["fn"], st.get("a") or []
        arg = str(a[0] if a and a[0] is not None else "")[:150]
        what = self.PLAIN.get(fn) or (self.ACTIONS.get(fn) if fn not in ("tecleja", "omple") else None)
        return what.format(arg).strip() if what else self.safe_line(st)[:150]

    def ai_goal(self, i):
        """El OBJETIVO del paso para la IA (P1): para qué sirve en llano, qué tiene que verse para darlo por bueno y los 3
        pasos siguientes. Sale del guion, no de la pantalla: va fuera de la valla, como la ficha (que ya lleva el contexto)."""
        st, want = self.steps[i], self.expect(i)
        rows = [f"Paso {i + 1} de {len(self.steps)}: {self.plain_step(st)}."]
        if want["goal"]:
            rows.append(f"Para qué sirve: {want['goal'][:300]}")
        seen = want["expect"]
        if not seen and st["fn"] in rescue.TEXT_STEPS and st.get("a"):
            seen = str(st["a"][0])      # lo que busca el propio paso, tal como está en el guion (no lo leído en la pantalla)
        if seen:
            rows.append(f"Para darlo por bueno tiene que verse: «{str(seen)[:150]}»")
        if want["must_fail"]:
            rows.append(f"El error «{want['must_fail'][:100]}» se busca a propósito: que salga es lo correcto")
        nxt = [(k, s) for k, s in enumerate(self.steps[i + 1:], i + 1) if s["fn"] not in ("titol", "text", "context")][:3]
        if nxt:
            rows.append("Después vienen: " + " · ".join(f"{k + 1}. {self.plain_step(s)}" for k, s in nxt))
        return "\n".join(rows)

    def _ai_element(self, fn, arg, by_n):
        """(MPR-2, MPR-3) El elemento de lo que vio la IA que de verdad pulsaría (o sobre cuya lista giraría) esa acción, o
        None: por número, el suyo; por texto, el del mejor acierto firme de ese texto (el que buscaría el clic: un trozo
        como «Cuatr» es el elemento «Cuatro»; si hay varios igual de buenos, primero los de la ventana de delante)."""
        n = arg.split(" ")[0] if fn == "roda_n" else arg
        if fn.endswith("_n"):
            return by_n.get(int(n)) if n.isdigit() else None
        if fn not in TEXT_CLICKS or not arg.strip():
            return None
        texts = [e for e in by_n.values() if e.get("kind") == "text" and str(e.get("text") or "").strip()]
        try:
            hits = [h for h in ocr.find_all(texts, arg) if h["rank"] < 5 and not h.get("loose")]
        except Exception:  # noqa: BLE001  (sin lo leído no hay elemento: se compara por el texto)
            return None
        owners = [(h, e) for h, e in ((h, self._ai_owner(h, texts)) for h in hits) if e]
        front = [e for h, e in owners if h["rank"] <= 2 and str(e.get("where", "")).startswith("ventana")]
        return (front or [e for _, e in owners] or [None])[0]

    @staticmethod
    def _ai_owner(hit, els):
        """El elemento donde cae un acierto de `ocr.find_all` ({} si ninguno)."""
        return next((e for e in els if e["x"] <= hit["x"] <= e["x"] + e["w"] and e["y"] <= hit["y"] <= e["y"] + e["h"]), {})

    def _ai_target(self, fn, arg, by_n):
        """(el destino de la acción para compararla, lo que se le cuenta) de un clic o una rueda de la IA: el elemento que
        de verdad se pulsaría (`_ai_element`), no lo que escribió la IA."""
        n = arg.split(" ")[0] if fn == "roda_n" else arg
        el = self._ai_element(fn, arg, by_n)
        if el:
            text = str(el.get("text") or "").strip()
            spot = f"icono {round(el['x'] / 20)},{round(el['y'] / 20)}"      # un icono sin texto: por su sitio
            return (ocr.fold(text) if text else spot), (f"«{text}»" if text else "un icono")
        return ocr.fold(n), f"«{n}»"

    def _ai_spot(self, fn, arg, by_n):
        """(MPR-3) Dónde cae un clic o una rueda de la IA (el centro del elemento que se pulsaría), o None si no se sabe:
        dos «Red» distintos (el de la lista de la izquierda y el del panel) no son el mismo destino."""
        if fn not in CLICKS and fn != "roda_n":
            return None
        el = self._ai_element(fn, arg, by_n)
        return [round(el["x"] + el.get("w", 0) / 2), round(el["y"] + el.get("h", 0) / 2)] if el else None

    def _ai_key(self, fn, arg, by_n, tried):
        """Lo que identifica una acción de la IA para no repetirla en el paso (misma acción y mismo destino): un clic en el
        número 2 y un clic en el texto de ese 2 son lo mismo, y el sitio va aparte (`_ai_spot`). `atras` solo se repite si
        desde el último no se ha hecho nada más (lo que haya abierto otra acción después sí se puede cerrar). Las teclas,
        por su nombre de siempre (`KEY_ALIAS`). None: acciones que no se comparan."""
        if fn == "atras":
            done = sum(1 for _, h in _hists(tried) if h.get("hecho") and not str(h.get("k", "")).startswith("atras"))
            return f"atras#{done}"
        if fn in ("clic_n", "doble_clic_n", "clic_dret_n", "clic_text", "doble_clic_text", "clic_dret_text", "roda_n"):
            base = "roda" if fn == "roda_n" else fn.replace("_text", "").replace("_n", "")
            return f"{base} {self._ai_target(fn, arg, by_n)[0]}" + (f" {arg.split(' ')[-1]}" if fn == "roda_n" else "")
        if fn == "tecla":
            key = arg.strip().lower().replace(" ", "")
            return "tecla " + KEY_ALIAS.get(key, key)
        if fn in ("espera", "reintenta", "clic_marca", "ya_esta"):
            return f"{fn} {arg}".strip()
        if fn == ai.RETYPE:
            return f"orden {' '.join(arg.split())}"
        return None

    def _ai_desc(self, fn, arg, by_n):
        """La acción de la IA dicha en llano, para la historia del paso («clic en «Más tarde»»)."""
        if fn in ("clic_n", "doble_clic_n", "clic_dret_n", "clic_text", "doble_clic_text", "clic_dret_text"):
            return f"{_VERBS[fn.replace('_text', '').replace('_n', '')]} en {self._ai_target(fn, arg, by_n)[1]}"
        if fn == "roda_n":
            way = "abajo" if arg.endswith("avall") else "arriba"
            return f"girar la rueda hacia {way} sobre la lista de {self._ai_target(fn, arg, by_n)[1]}"
        return {"tecla": f"la tecla {arg}", "espera": f"esperar {arg} s", "reintenta": "repetir el paso tal cual",
                "atras": "atras (cerrar lo último que abrió el programa)", "ya_esta": "decir que ya estaba hecho",
                "clic_marca": f"clic en el icono {arg}", ai.RETYPE: f"teclear la orden corregida «{arg}»"}.get(fn, f"{fn} {arg}".strip())

    def _ai_repeated(self, key, tried, spot=None):
        """¿Esa acción ya se hizo en este paso? Si se está consultando otra vez es que no lo arregló. Un clic (o una rueda)
        solo es el mismo si además cae en el mismo sitio (`spot`, MPR-3); si de alguno de los dos no se sabe el sitio, basta
        con el texto."""
        return bool(key) and any(h.get("hecho") and h.get("k") == key and _near(h.get("p"), spot) for _, h in _hists(tried))

    def _ai_again(self, key, tried, spot):
        """(R9) ¿La última cosa que propuso la IA en este paso ya fue repetir ESTA misma acción (y no se hizo)? Entonces
        esta es la segunda vez seguida."""
        hs = _hists(tried)
        last = hs[-1][1] if hs else {}
        return bool(last.get("rep")) and last.get("k") == key and _near(last.get("p"), spot)

    def students_screen(self, items, state):
        """¿Hay en la pantalla algo que solo puede hacer el alumno: un bloqueo, un permiso de administrador, un inicio de
        sesión, un campo o una terminal pidiendo una contraseña? Lo usan el rescate y la IA (HR-15: un `pide_alumno` solo se
        acepta al momento con esto a la vista). `state`: el estado de `screen.state` o una función que lo calcula (solo si
        hace falta: es lo más caro)."""
        if (vmlib.is_locked(items) or vmlib.asks_admin(items) or rescue.asks_auth(items)
                or vmlib.asks_password(items, self.floor())):
            return True
        return screen.needs_student(state() if callable(state) else state)

    def _student_wait(self, fn, *args):
        """(MPR-9) Espera al alumno (`wait_student`, `guard`) y suma lo esperado en `PAUSED`: el tope de tiempo de la IA
        (`_ai_late`) no lo cuenta. Es para que la IA no eternice la práctica, no para cortar por lo que tarda el alumno."""
        t0 = time.time()
        try:
            return fn(*args)
        finally:
            self.__dict__[PAUSED] = self.__dict__.get(PAUSED, 0.0) + max(0.0, time.time() - t0)

    def _ai_late(self, i, tried, secs):
        """¿Ya se ha pasado el tope de tiempo de rescate con la IA en este intento del paso? Empieza a contar en la primera
        consulta (lo de antes, la escalera sin IA, tiene sus propios límites) y no cuenta lo que se ha esperado al alumno
        desde entonces (MPR-9: `_student_wait`). Lo dice una vez, en el registro."""
        t0 = next((t for t in tried if isinstance(t, str) and t.startswith(_SINCE)), None)
        paused = self.__dict__.get(PAUSED, 0.0)
        if t0 is None:
            tried.append(f"{_SINCE}{time.time():.3f} {paused:.3f})")
            return False
        try:
            start, _, before = t0[len(_SINCE):-1].partition(" ")
            late = time.time() - float(start) - max(0.0, paused - float(before or paused)) >= secs
        except ValueError:
            return False
        if late and "(ia sin tiempo)" not in tried:
            tried.append("(ia sin tiempo)")
            self.note(f"Llevo {int(secs // 60)} minutos buscando con la IA cómo hacer el paso {i + 1}: lo dejo aquí.", i,
                      interno=True)
        return late

    def _hist_close(self, tried, error, front, png=None):
        """Al consultar otra vez: lo que hizo la IA antes y no lo arregló se completa con lo que pasó después (si la
        pantalla cambió, lo que rectificar cerró, qué quedó delante y el error del nuevo intento).

        (MPR-10) Si rectificar cerró lo que abrió la acción, no se compara la pantalla: la de ahora ya está como antes y
        diría «siguió igual», que no es lo que pasó (la historia ya cuenta que se abrió algo y el programa lo cerró).
        (MPR-8) Un clic, una tecla o una rueda que no cambió la pantalla (o que no se sabe si la cambió, o que se deshizo)
        y tras el cual el paso siguió fallando no es parte de la solución: su `keep` sale de `tried` (el motor guarda en
        la memoria lo que queda en `tried` cuando el paso sale). Uno que cambió la pantalla se queda: puede ser el paso de
        en medio (abrir el menú donde está lo bueno)."""
        title = str((front or {}).get("title") or "")[:60]
        shots = self.__dict__.get("_ai_before") or {}
        hists, drop = _hists(tried), []
        for k, (n, h) in enumerate(hists):
            if not h.get("hecho") or h.get("cerrada"):
                continue
            before = shots.pop(h.get("id"), None)
            mark = f"(ia deshecha: {h.get('a')} | "
            undone = next((t[len(mark):-1] for t in tried if isinstance(t, str) and t.startswith(mark)), None)
            screen_act = bool(h.get("k")) and not str(h["k"]).startswith(("espera", "reintenta", "ya_esta"))
            moved = None
            if undone is not None:
                h["deshecho"] = undone or "algo"
            elif before and png and screen_act:
                try:
                    moved = _moved(before, png)
                    h["luego"] = [*(h.get("luego") or []), "la pantalla cambió" if moved else "la pantalla siguió igual"]
                except Exception:  # noqa: BLE001  (contarlo es un extra)
                    moved = None
            if screen_act and moved is not True and h.get("keep"):      # (su `keep` va detrás de él y antes del siguiente)
                end = hists[k + 1][0] if k + 1 < len(hists) else len(tried)
                drop += [j for j in range(n + 1, end) if tried[j] == h["keep"]][:1]
            if title and title != h.get("antes"):
                h["delante"] = title
            h["fallo"], h["cerrada"] = ai._flat(error, 160), True
            _hist_put(tried, h, n)
        for j in sorted(drop, reverse=True):      # (al final y de atrás adelante: quitar uno mueve los de detrás)
            del tried[j]

    def ai_story(self, tried):
        """La HISTORIA del paso para la IA (P1): una línea por cosa intentada, con lo que pasó. Lleva textos de la pantalla
        y de la propia IA: `advise` la pone dentro de la valla."""
        out = []
        for _, h in _hists(tried):
            parts = [h.get("que") or "?"]
            parts += h.get("luego") or []
            if h.get("deshecho"):
                parts.append(f"se abrió {h['deshecho']}, que no tocaba, y el programa lo cerró sin aceptar nada")
            if h.get("delante"):
                parts.append(f"delante quedó «{h['delante']}»")
            if h.get("fallo"):
                parts.append(f"el paso siguió fallando: {h['fallo']}")
            out.append(" → ".join(parts))
        return out

    def ai_help(self, i, error, tried):
        """Pide a la IA una acción para desatascar el paso (`_ai_help`). True si hay que reintentar el paso. Un False es el
        final de la IA en este intento del paso: si se le dijo «todavía no» a un `pide_alumno` suyo, ahora se decide
        (`ai_last`)."""
        return self._ai_help(i, error, tried) or self.ai_last(i, tried)

    def _ai_help(self, i, error, tried):
        """Pide a la IA una acción para desatascar el paso. True si ha hecho algo y hay que reintentar el paso.

        Topes de `topes()` (P1): consultas por paso, por práctica y minutos de rescate por paso, según el motor que contesta.
        Cada consulta lleva el OBJETIVO del paso (`ai_goal`) y la HISTORIA de lo intentado en él con lo que pasó
        (`ai_story`). Una acción que ya se hizo en este paso y no lo arregló (misma acción y mismo destino) no se repite: se
        le dice en la consulta siguiente, que cuenta como otra. Con todos los cerrojos: se mira de nuevo la pantalla antes de
        ejecutar nada (si es del alumno, se le espera); solo teclas seguras; ningún clic en un texto de riesgo; ante una
        contraseña o un permiso, `pide_alumno`. Mientras se ejecuta lo que propone, `by_ai` es True (así no se acepta ningún
        aviso de administrador). Lo que abra pasa por rectificar como siempre. En este ordenador no decide nada la IA."""
        if self.on_pc() or not ai.ready():
            return False      # una IA no decide teclas ni clics en este ordenador, ni recibe su pantalla: solo en las máquinas
        per_step, per_run, secs = topes()
        calls = self.__dict__.setdefault("_ai_calls", {})
        closed = self.__dict__.setdefault(CLOSED, set())
        if i in closed or calls.get(i, 0) >= per_step:
            return False
        if sum(calls.values()) >= per_run:
            if not self.__dict__.get("_ai_full"):
                self._ai_full = True
                self.note(f"Ya he consultado a la IA {per_run} veces en esta práctica: no la llamo más (si no, se acaba el cupo "
                          "del día).", interno=True)
            return False
        if self._ai_late(i, tried, secs):
            return False
        rest = ai.resting()      # sin cupo: ni se mira la pantalla ni se pregunta, y se dice una sola vez
        if rest:
            return self.ai_rest(rest)
        try:
            lk = self.look(fresh=True)
            if screen.needs_student(lk["state"]):      # no se le pregunta a la IA por lo que tiene que hacer el alumno
                self._student_wait(self.wait_student, lk["state"].get("why") or "La máquina necesita que hagas algo en ella.")
                return True
            els, image, front = self.elements(lk)
        except core.Stopped:
            raise
        except Exception:  # noqa: BLE001
            return False
        if not els:
            return False      # pantalla negra o sin nada que leer: no hay nada que enseñarle a la IA (y cada consulta gasta cupo)
        by_n = self._els = {e["n"]: e for e in els}      # (run_action busca ahí el elemento que elija la IA)
        nxt = [self.safe_line(s) for s in self.steps[i + 1:i + 6]]
        context, seen, extra = self.ai_context(i), self.ai_seen(i, front), []
        r = self.__dict__.get("_rect")
        if r and r["k"] == i:      # rectificando ese paso (rectify.py): lo que ha pasado, lo leído siempre dentro de la valla
            error, more, before = self.rect_query(i, error, tried)
            context, seen = f"{context}\n\n{more}", f"{before}\n{seen}"
            extra = ["el clic de la primera vez (está en «Lo que ha pasado»): no lo repitas"]
        undone = self.__dict__.pop("_undone_seen", "")
        if undone and any(t.startswith(("(ia deshecha: ", "(ia atras: ", "(memoria deshecha: ")) for t in tried):      # el título de lo que abrió, DENTRO de la valla
            seen = f"{ai.mask(undone, self.hidden())}\n{seen}".strip()
        target = self.retype_target(i)      # (M2) la orden que puede proponer corregida (en los dos sitios)
        if target:      # (M3) con su salida entera (el error solo lleva un trozo), DENTRO de la valla: viene de la pantalla
            said = " / ".join(str((self.last_out or {}).get("text") or "").split("\n"))[:1200] \
                if (self.last_out or {}).get("cmd") == target[1] else ""
            if said.strip():
                seen = f"Salida de la orden «{ai.mask(target[1], self.hidden())}»: {ai.mask(said, self.hidden())}\n{seen}"
        self._hist_close(tried, error, front, lk.get("png"))
        goal, title = self.ai_goal(i), str((front or {}).get("title") or "")[:60]
        self._ai_title = title      # (lo que había delante antes de la acción, para la historia: `ai_do`)
        hints = self.forum_hints(i)      # (PENSAR-M) lo de los foros sobre el error, si lo hay: la IA solo recibe más datos
        first = True
        while True:      # una respuesta que no se puede hacer se le cuenta (con su motivo) en la consulta siguiente del paso
            if not first:      # (MPR-5) los topes, otra vez: quien contesta puede haber cambiado (NVIDIA → Gemini)
                per_step, per_run, secs = topes()
                if i in closed or calls[i] >= per_step or sum(calls.values()) >= per_run or self._ai_late(i, tried, secs):
                    return False
            first = False
            calls[i] = calls.get(i, 0) + 1
            self.say("Pregunto a la IA qué hacer…")
            ai.locked = False      # (lo pone `advise` si el cerrojo cambia la acción por `pide_alumno`)
            fn, arg, who = self.cancellable(ai.advise, self.safe_line(self.steps[i]), error, nxt,
                                            [e["text"] for e in els if e["text"]], self.tried_text(i, tried) + extra, image, 0,
                                            self.hidden(), context=context, elements=els, seen=seen, objetivo=goal,
                                            historia=self.ai_story(tried), **({"ordenes": True} if target else {}),
                                            **({"pistas": hints} if hints else {}))
            if ai.small and not self.__dict__.get("_ai_small_said"):      # los listos sin cupo hoy: una vez por práctica
                self._ai_small_said = True
                self.say("Hoy ya se ha gastado el cupo gratis de los modelos más listos de Gemini; sigo con el pequeño "
                         "(acierta menos). Se renueva a las 09:00.", "info")
            if ai.thought:
                self.say(f"La IA piensa: {ai.thought}", "ia")
            key = self._ai_key(fn, arg or "", by_n, tried) if fn else None
            spot = self._ai_spot(fn, arg or "", by_n) if fn else None
            if key and self._ai_repeated(key, tried, spot):      # (P1) lo mismo que ya falló en este paso: no se hace
                desc = self._ai_desc(fn, arg or "", by_n)
                if self._ai_again(key, tried, spot):      # (R9) la segunda vez seguida: preguntarle más no sirve
                    self.note(f"IA ({who}): vuelve a repetir «{desc}», que ya falló en este paso: dejo de preguntarle por "
                              "este paso.", interno=True)
                    closed.add(i)      # (NUEVO-E1-2: sin inflar su cuenta; solo cuentan las consultas hechas)
                    return False
                self.note(f"IA ({who}): repite «{desc}», que ya falló en este paso: no lo hago y le pido otro camino.",
                          interno=True)
                _hist_put(tried, {"a": fn + (f' "{arg}"' if arg else ""), "k": key, "p": spot, "hecho": False, "rep": True,
                                  "antes": title, "que": "propuesto otra vez: " + desc,
                                  "luego": ["no lo he hecho: ya había fallado en este paso"]})
                if "(ia repetida)" not in tried:
                    tried.append("(ia repetida)")
                continue
            if fn in ("atras", "ya_esta"):      # si no se ha podido (nada que cerrar sin riesgo, o el paso no está hecho), se
                action = fn + (f' "{arg}"' if arg else "")      # le cuenta en otra consulta del paso (revisión 3; A1)
                self.note(f"IA ({who}): {action}", interno=True)
                n = len(tried)
                if self.ai_do(i, fn, arg, action, tried, lk, by_n, who):
                    return True
                if fn == "atras" and not any(t.startswith("(ia rechazada: atras") for t in tried[n:]):
                    return False      # (lo que no se ha podido cerrar ya lo ha dicho su tarjeta)
                continue
            if fn == ai.RETYPE:      # (M2) la orden corregida: si no es la del paso, o no se puede teclear sola, se le dice
                got, why = self._ai_retype(i, arg or "")
                if got:
                    break
                self.note(f"IA ({who}): orden «{ai.mask(arg or '', self.hidden())[:80]}»: no la tecleo ({why}).", interno=True)
                tried.append(f"(ia rechazada: orden: {why})")
                continue
            if fn == "pide_alumno" and not ai.locked:      # (HR-15) lo pide la IA, no el cerrojo: ¿es del alumno de verdad?
                got = self._ai_asks(i, arg or "", tried, lk, who)
                if got is None:      # «todavía no: prueba otro camino» (cuenta como otra consulta)
                    continue
                return got
            if fn:
                break
            rest = ai.resting()
            if rest:
                return self.ai_rest(rest)
            self.say(f"La IA no ha ayudado: {who}.", "warn")
            why = ai.refused
            if not why:
                return False
            tried.append(f"(ia rechazada: {why})")
        if fn in ("reintenta", "espera") and self.steps[i]["fn"] == "repeteix_fins":
            closed.add(i)      # el paso ya lo ha repetido solo: como un «no sé», y no se vuelve a preguntar (NUEVO-E1-2)
            self.say("La IA solo propone repetirlo, y el paso ya lo ha repetido varias veces: sigo sin ella.", "info")
            return False
        el = by_n.get(int(arg)) if fn.endswith("_n") and arg.isdigit() else None
        action = fn + (f' "{arg}"' if arg else "")
        self.note(f"IA ({who}): " + (f"{fn.replace('_n', '').replace('_', ' ')} en «{el['text'] or 'un icono'}»" if el else action),
                  interno=True)
        return self.ai_do(i, fn, arg, action, tried, lk, by_n, who)

    def _failed_out(self, i):
        """(PENSAR-M) La salida de la orden de terminal de la que depende el paso `i`: la del propio `executa`, o la del
        `executa` anterior si el paso mira su salida (`ha_de_sortir`, la captura…). None si el paso no va de una orden."""
        out = self.last_out if isinstance(self.last_out, dict) else None
        if not out or not out.get("cmd") or not 0 <= i < len(self.steps):
            return None
        st, k = self.steps[i], out.get("i")
        if st["fn"] == "executa" and k == i:
            return out
        if (st["fn"] in LOOK_STEPS and getattr(self, "last_kind", "") == "orden" and isinstance(k, int) and 0 <= k < i
                and self.steps[k]["fn"] == "executa"):
            return out
        return None

    def _private_words(self):
        """(PENSAR-M) Lo que nunca sale a internet aunque esté en el renglón del error: el usuario y el equipo del indicador
        (el de ahora y el del principio, de cada terminal), los nombres y usuarios de las máquinas del inventario y todo lo
        que se tacha para la IA (`hidden`: contraseñas, nombre del alumno)."""
        words = []
        for ts in (getattr(self, "terms", None) or {}).values():
            if isinstance(ts, dict):
                words += [ts.get("user"), ts.get("host"), ts.get("user0"), *(ts.get("who0") or ())]
        words += [v for v in (getattr(self, "vms", None) or {}) if not str(v).startswith("pc:")]
        words += list((getattr(self, "vm_names", None) or {}).values())
        for c in (getattr(self, "cards", None) or {}).values():
            if isinstance(c, dict):
                words += [c.get(k) for k in ("name", "label", "user", "host")]
        words += list(self.hidden())
        return [str(w) for w in words if isinstance(w, str) and w.strip() and w != "vm"]

    def _system_name(self):
        """(PENSAR-M) El sistema de la máquina actual, para elegir el foro (Ask Ubuntu, Server Fault…)."""
        try:
            return str(self.card().get("system") or self.vm_os.get(self.cur) or self.os_kind() or "ubuntu")
        except Exception:  # noqa: BLE001
            return "ubuntu"

    def _con_plazo(self, plazo, fn, *args):
        """Como `cancellable` (mira «Parar»), pero con un plazo total: la búsqueda en los foros no puede dejar el paso
        esperando. Pasado el plazo se sigue sin ella (None) y el hilo, que acabará solo, se abandona."""
        box, fin = {}, time.monotonic() + plazo

        def work():
            try:
                box["r"] = fn(*args)
            except Exception as e:  # noqa: BLE001
                box["e"] = e
        t = threading.Thread(target=work, daemon=True)
        t.start()
        while t.is_alive() and time.monotonic() < fin:
            if getattr(self, "_stop", False):
                raise core.Stopped()
            t.join(min(0.2, max(0.0, fin - time.monotonic())))
        if getattr(self, "_stop", False):
            raise core.Stopped()
        if "e" in box:
            raise box["e"]
        return box.get("r")

    def forum_hints(self, i):
        """(PENSAR-M) Para que la IA de rescate sepa cómo arreglarlo: si el paso `i` va de una orden de terminal que ha
        dejado un renglón de error conocido, se busca ESE renglón en los foros y se devuelve el bloque de pistas
        (`buscar.apuntes`) para la consulta. "" si no hay nada que buscar o no se ha encontrado nada. (Desatasco, parte 2)
        Si no hay renglón de error, se busca «cómo se hace» (`buscar.como`) con la frase fija del motivo del fallo
        (`COMO_POR_MOTIVO`); lo encontrado sirve también para reescribir el paso (`consulta.py`).

        Lo que sale a internet es solo el renglón del error (o esa frase fija) pasado por `buscar.limpiar` sin el usuario,
        el equipo, las máquinas ni lo tachado (`_private_words`): nunca la orden entera ni la pantalla. Nunca en este
        ordenador (solo en las máquinas). Una búsqueda por paso (la segunda consulta del mismo paso reutiliza lo encontrado) y
        `SEARCHES_PER_RUN` por ejecución, contando solo las de verdad (`consultas_web` de `buscar`: las de la caché no
        cuentan). Un fallo o un retraso de la red no hace fallar el paso: se pregunta sin pistas."""
        done = self.__dict__.setdefault("_hints_done", {})
        if i in done:
            return done[i]
        if self.on_pc():
            return ""
        out = self._failed_out(i)
        row = _error_row(out.get("text")) if out else ""
        how = "" if row else self._como_buscar(i)      # (desatasco, parte 2) sin renglón de error: la frase de su motivo
        if not row and not how:
            return ""
        search, real = (buscar.error, _REAL_ERROR) if row else (buscar.como, _REAL_COMO)
        try:
            if buscar.apagado() or (os.environ.get("SCRIPTS_ASIX_PRUEBAS") and search is real):
                return ""
            cuenta = self.__dict__.setdefault("busquedas", {})
            if len(cuenta.get("consultas_web") or []) >= SEARCHES_PER_RUN:
                return ""
            line = buscar.limpiar(row or how, quitar=self._private_words())
            if not line:
                return ""
            done[i] = ""      # una sola búsqueda por paso, salga lo que salga
            found = [f for f in (self._con_plazo(PLAZO_FOROS, search, line, self._system_name(), cuenta) or [])
                     if isinstance(f, dict)]
            hints = buscar.apuntes(found).strip() if found else ""
        except core.Stopped:
            raise
        except Exception:  # noqa: BLE001  (la red o una respuesta rara: se pregunta a la IA sin pistas)
            return ""
        if hints:
            site = str(found[0].get("sitio") or "los foros").replace(" (Stack Exchange)", "")
            name = ai.mask(str(found[0].get("titulo") or ""), self.hidden())[:100]
            what = "el error" if row else "cómo hacerlo"
            self.say(f"He buscado {what} en los foros ({site}: «{name}»).", "info")
        done[i] = hints
        return hints

    def _err_de(self, i):
        """El fallo de ahora, si es del paso `i` (None si no: el de otro paso no vale para este)."""
        d = self.__dict__
        return d.get("_err_now") if d.get("_err_now_i", i) == i else None

    def _como_buscar(self, i):
        """(desatasco, parte 2) La frase fija que se busca en los foros para el fallo de ahora del paso `i`, que no ha dejado
        ningún renglón de error: la de su motivo y el sistema de la máquina (`COMO_POR_MOTIVO`), o "" si no hay ninguna."""
        err = self._err_de(i)
        if err is None:
            return ""
        try:
            import desatasco      # (dentro: desatasco importa este archivo)
            mot = desatasco.motivo(self, err)
            kind = self.os_kind()
        except Exception:  # noqa: BLE001
            return ""
        return (COMO_POR_MOTIVO.get(mot) or {}).get(kind, "")

    def ai_rest(self, why):
        """La IA no tiene cupo: se dice una sola vez en la práctica (no en cada paso que falla). Devuelve False."""
        if not self.__dict__.get("_ai_rest_said"):
            self._ai_rest_said = True
            self.say(f"La IA no tiene cupo ahora mismo ({why}): no le pregunto mientras dure.", "warn")
        return False

    def ai_do(self, i, fn, arg, action, tried, lk, by_n, who):
        """Lo que propone la IA, pasado por el cerrojo y ejecutado. True si hay que repetir el paso. Mientras se hace (también
        `atras` y la rueda de un clic que no veía su texto), `by_ai` es True, y se quita siempre al acabar (A9)."""
        if fn in ("no_se", "salta"):
            return False
        if fn == "pide_alumno":
            return self._ai_student(i, arg, lk)
        same = ai.KEY_SAME.get(str(arg or "").strip().lower().replace(" ", "")) if fn == "tecla" else None
        if same:      # («Intro» se pulsa como Return: el resto del programa solo conoce ese nombre)
            arg, action = same, f'tecla "{same}"'
        key, spot = self._ai_key(fn, arg or "", by_n, tried), self._ai_spot(fn, arg or "", by_n)
        if self._ai_repeated(key, tried, spot) if key else f"(ia: {action})" in tried:
            return False      # ya se hizo en este paso y no lo arregló: otra vez lo mismo no arregla nada
        if f"(ia: {action})" not in tried:
            tried.append(f"(ia: {action})")
        # (P1) la historia del paso: qué hizo la IA; lo que pasó se completa en la consulta siguiente (`_hist_close`)
        seq = self.__dict__["_ai_seq"] = self.__dict__.get("_ai_seq", 0) + 1
        entry = {"a": action, "k": key, "p": spot, "que": "hecho: " + self._ai_desc(fn, arg or "", by_n), "hecho": False,
                 "id": seq, "luego": [], "antes": self.__dict__.get("_ai_title", "")}
        _hist_put(tried, entry)

        def put():      # (por su número: rectificar puede haber quitado algo de `tried` entre medias)
            for n, h in _hists(tried):
                if h.get("id") == seq:
                    _hist_put(tried, entry, n)

        def did(*luego):      # se ha hecho de verdad (si no, la misma acción podrá proponerse otra vez)
            entry.update(hecho=True, luego=[*entry["luego"], *luego])
            put()
            if isinstance(lk, dict) and lk.get("png"):
                self.__dict__.setdefault("_ai_before", {})[seq] = lk["png"]

        if fn == ai.RETYPE:      # (M2) la orden corregida la teclea el programa (`_ai_retyped`), como un paso más
            self.by_ai = True
            try:
                done = self._ai_retyped(i, arg)
                did()
            except core.Stopped:
                raise
            except Exception as e:  # noqa: BLE001
                self.say(f"La acción de la IA no ha salido: {e}", "warn")
                did(f"no ha salido: {ai._flat(str(e), 120)}")
                done = True      # (el paso se mira otra vez: lo que siga fallando se le cuenta en la consulta siguiente)
            finally:
                self.by_ai = False
            return done
        if fn == "ya_esta":      # (A1) solo vale para lo que el programa puede comprobar; si no, es una acción fallida
            ok, why = self.ai_done(i)
            entry["que"] = "dijiste que ya estaba hecho"
            if ok:
                did()
                return True
            did(why)      # (contado en la historia: «dijiste que ya estaba hecho → ese paso hay que hacerlo de verdad…»)
            self.note(f"La IA dice que el paso {i + 1} ya estaba hecho, pero no lo doy por bueno: {why}.", i, interno=True)
            return False
        if fn == "atras":      # lo deshace el programa con su lista cerrada (rectify.py); si no hay nada, lo dice
            self.by_ai = True
            try:
                done = self.back_last(tried)      # (si no ha podido cerrar nada, pedirlo otra vez tampoco: cuenta como fallado)
            finally:
                self.by_ai = False
            did("el programa cerró lo último que se abrió, sin aceptar nada" if done else
                "no se ha podido cerrar nada sin riesgo")
            return done
        if fn == "reintenta":
            if arg:      # el indicador que la IA ve libre: lo comprueba `term_ready` (steps_term) en el reintento de ESTE paso
                self._ai_prompt = (i, arg)
            did()
            self.sleep(1.5)
            return True
        if fn == "tecla" and not ai.safe_key(arg):
            return False
        try:
            now = self.look(fresh=True)      # la mirada nueva: la pantalla pudo cambiar mientras la IA pensaba
        except core.Stopped:
            raise
        except Exception:  # noqa: BLE001
            return False
        if screen.needs_student(now["state"]):
            self._student_wait(self.wait_student, now["state"].get("why") or "La máquina necesita que hagas algo en ella.")
            return True
        # (MPR-1, NUEVO-E1-1) el aviso se busca en la ventana de delante de la mirada nueva (con el sitio de cada texto),
        # no en toda la pantalla: un renglón «OK» de la terminal o un «Desinstalar» de la ventana de detrás no son un aviso
        items = now.get("items") or []
        try:
            fr = gui.front(now["png"], items)
        except Exception:  # noqa: BLE001  (sin ventana clara delante: toda la pantalla)
            fr = None
        fbox = tuple(fr["box"]) if fr and fr.get("box") else None
        if fn == "tecla" and ai.answers_dialog(arg, items, fbox):      # (MPR-1) Intro contestaría el aviso que hay ahora delante
            return self._ai_student(i, ai.key_refusal(arg), lk)
        if fn in CLICKS or fn == "roda_n":
            n = arg.split(" ")[0] if fn == "roda_n" else arg
            el = by_n.get(int(n)) if fn.endswith("_n") and n.isdigit() else None
            if (fn.endswith("_n") and not el) or (fn != "roda_n" and _banned((el or {}).get("text") if el else arg)):
                return False      # (girar la rueda no pulsa nada: no pasa por `risky`)
            hits = [h for h in ocr.find_all(now["items"], arg) if h["rank"] < 5] if not el else []
            if fn != "roda_n" and not el and ai.risky_accept(arg, items, fbox):      # (M2) el «Aceptar» que pide la IA, de un
                # aviso de riesgo: tarjeta al alumno, aunque el lector lo encuentre también dentro de una frase del aviso
                # («Para formatear el disco, haga clic en Aceptar…», que por sí sola solo se negaría, sin decir nada)
                return self._ai_student(i, f"no pulso «{arg}»: tienes que decidirlo tú", lk)
            if any(_banned(h["text"]) for h in hits):
                return False      # el texto que se pulsaría de verdad, en la pantalla de ahora, es de riesgo
            label = (el or {}).get("text") or (hits[0]["text"] if hits else arg)
            if fn != "roda_n" and ai.risky_accept(label, items, fbox):      # (MPR-1) «Aceptar» de un aviso de riesgo
                return self._ai_student(i, f"no pulso «{label}»: tienes que decidirlo tú", lk)
            # un aviso pequeño que sale encima del elemento cambia poco la pantalla entera: se mira también su sitio
            spot = el and (max(0, int(el["x"]) - 10), max(0, int(el["y"]) - 10),
                           int(el["x"] + el["w"]) + 10, int(el["y"] + el["h"]) + 10)
            if _shift(lk["png"], now["png"]) > 0.10 or (spot and _shift(lk["png"], now["png"], spot) > 0.02):
                self.note("La pantalla ha cambiado mientras la IA pensaba: no hago " + ("girar la rueda" if fn == "roda_n" else
                          "clic") + " a ciegas, vuelvo a mirar.", interno=True)
                return True
        elif fn == "tecla" and _moved(lk["png"], now["png"]):      # una tecla (Intro) confirmaría un aviso nuevo
            self.note("La pantalla ha cambiado mientras la IA pensaba: no pulso ninguna tecla a ciegas, vuelvo a mirar.",
                      interno=True)
            return True
        keep = self.stable(action, by_n)
        # la foto de antes (rectify.py): si abre algo que no tocaba y el paso sigue fallando, se deshace (añadido D)
        photo = (fn in CLICKS or fn in ("roda_n", "tecla")) and self.snap_begin("ia", [action], by_ai=True)
        self.by_ai, hint = True, None
        try:
            try:
                self.run_action(action)
                did()
            except vmlib.VMError as e:      # (R8) un clic en un texto que no se ve suelto: antes, girar las listas
                if fn not in TEXT_CLICKS or isinstance(e, (core.Vetoed, core.NoRetry, core.Misstep)) or self._ai_firm(arg):
                    raise
                rolled = self._ai_roll_find(arg)
                if not rolled:      # (a la IA, la acción exacta que puede pedir; delante, que la historia se corta)
                    hint = ("no lo veía suelto; he girado las listas de la ventana y tampoco sale: " if rolled is False
                            else "no lo veía suelto; ") + ROLL_HINT
                    raise
                keep = None      # (lo que ha funcionado es girar y pulsar: no es una sola acción que se pueda recordar)
                self.run_action(action)
                did("no se veía suelto: lo he encontrado girando la lista de la ventana y lo he pulsado")
        except core.Stopped:
            raise
        except Exception as e:  # noqa: BLE001
            self.say(f"La acción de la IA no ha salido: {e}", "warn")
            did(*([hint] if hint else []), f"no ha salido: {ai._flat(str(e), 120)}")
        finally:
            self.by_ai = False
            if photo:
                self.snap_end()
        if keep:
            tried.append(keep)      # (si el paso sale, el motor lo recuerda para la próxima vez)
            entry["keep"] = keep      # (MPR-8: si el paso sigue fallando y no cambió la pantalla, `_hist_close` lo quita)
            put()
            snap = self.__dict__.get("_snap", {}).get(self.cur) if photo else None
            if snap and snap.get("by_ai") and snap.get("i") == self.i:
                snap["keep"] = keep      # (si hay que deshacerla, se quita de ahí: rectify._forget_keep)
        self.sleep(1.5)
        return True

    def _ai_student(self, i, said, lk):
        """La IA contesta (o el cerrojo cambia su acción por) `pide_alumno`: la tarjeta de «esto hazlo tú». El programa no ve
        nada del alumno en esta pantalla (si no, no habría preguntado): se sigue cuando el alumno la cambie de verdad
        respecto a la que vio la IA, no porque «ya no necesita al alumno» (eso ya era así). True: repetir el paso."""
        def done():
            now = self.look(fresh=True)
            return _shift(lk["png"], now["png"]) > 0.05 and not screen.needs_student(now["state"])
        msg, extra = self.yours(i, said)
        self._student_wait(self.wait_student, msg, done, extra)
        return True

    def _ai_asks(self, i, said, tried, lk, who):
        """(HR-15, regla 1) La IA contesta `pide_alumno` por su cuenta. Solo se acepta al momento si en la pantalla hay algo
        que solo puede hacer el alumno (`students_screen`, o lo que ya ve el cerrojo de `ai`): eso es suyo en los dos flujos.
        Si no: un paso que solo mira (`LOOK_STEPS`) falla sin tarjeta (False); uno que hace algo, la primera vez, se le
        devuelve a la IA con «todavía no, prueba otro camino» (None: se le pregunta otra vez); si insiste, `ai_last`.
        Lo que dijo la IA se guarda para el motivo del fallo (`fail_msg`)."""
        self.note(f'IA ({who}): pide_alumno "{said}"', interno=True)
        try:
            now = self.look(fresh=True)      # la pantalla de ahora: pudo cambiar mientras la IA pensaba
        except core.Stopped:
            raise
        except Exception:  # noqa: BLE001
            now = lk
        items = now.get("items") or []
        if self.students_screen(items, now.get("state") or {"who": ""}) or ai.needs_student([it["text"] for it in items]):
            return self._ai_student(i, said, lk)
        self.__dict__.setdefault("_ai_said", {})[i] = said
        retype = self.retype_target(i)      # (M2) lo que se arregla tecleando no es del alumno
        if self.steps[i]["fn"] in LOOK_STEPS and not retype:
            self.note(f"La IA pide que el alumno haga el paso {i + 1}, pero ese paso solo comprueba y en la pantalla no hay "
                      "nada suyo: no hay tarjeta, el paso queda fallado.", i, interno=True)
            return False
        if _ASKED not in tried:
            tried.append(_ASKED)
            _hist_put(tried, {"a": "pide_alumno", "hecho": False, "cerrada": True, "que": "pediste que lo hiciera el alumno",
                              "luego": [NOT_YET] + ([RETYPE_HINT] if retype else [])})
            self.note(f"La IA pide que el alumno haga el paso {i + 1}, pero en la pantalla no hay nada suyo: le pido otro "
                      "camino.", i, interno=True)
            return None
        return self.ai_last(i, tried)

    def retype_target(self, i):
        """(M2) La orden que la IA puede proponer corregida para el paso `i`: (paso de la orden, orden tal como se tecleó)
        si el paso es un `executa` o mira la salida de uno (`ha_de_sortir`, la captura…); None si no la hay. En los dos
        sitios (el Asistente y la pestaña «Código», con los mismos cerrojos de `_ai_retype`), solo en las máquinas: nunca en
        este ordenador."""
        if self.on_pc() or not 0 <= i < len(self.steps):
            return None
        st = self.steps[i]
        if st["fn"] == "executa" and st.get("a"):
            return i, (self.swap.get(i) or self.subst(st["a"][0])).strip()
        out = self.last_out if isinstance(self.last_out, dict) else None
        k = (out or {}).get("i")
        if (st["fn"] in LOOK_STEPS and getattr(self, "last_kind", "") == "orden" and out and out.get("cmd")
                and isinstance(k, int) and 0 <= k < i and self.steps[k]["fn"] == "executa"):
            return k, str(out["cmd"]).strip()
        return None

    def _ai_retype(self, i, new):
        """(M2) El cerrojo de `orden`: ((paso de la orden, orden nueva), "") si se puede teclear sola, o (None, motivo, que
        se le cuenta a la IA). Tiene que ser la orden del paso corregida (el mismo programa, sin contar sudo), distinta de
        la que falló, sin «•••» (lo tachado que ve la IA), sin contraseñas y nada que pida permiso al alumno
        (`peligro.peligrosa`): ni destructiva ni fuera de lo que hace la práctica."""
        target = self.retype_target(i)
        if not target:
            return None, "en este paso no hay ninguna orden que corregir"
        k, old = target
        new = str(new or "").strip()
        if not new or "\n" in new or len(new) > 200:
            return None, "tiene que ser una sola orden, en un renglón"
        last = str((self.last_out or {}).get("cmd") or "") if isinstance(self.last_out, dict) else ""
        if " ".join(new.split()) in {" ".join(old.split()), " ".join(last.split())}:      # (REV-13) también la de sudo
            return None, "es la misma orden que ya ha fallado"
        if "•••" in new:
            return None, "lleva un dato tachado: copia la orden tal cual sale en el paso"
        # (integridad, tarea 1.4) si el paso falló porque el programa de su orden no existe, vale ese programa corregido
        # (el que propone el aviso o una errata clara, `desatasco.programa_cambiado`, con su cerrojo): lo demás se compara
        # con la orden vieja ya con el programa cambiado. Cualquier otro programa sigue yendo por «otro camino».
        same = old
        if hasattr(self, "programa_cambiado"):
            same = self.programa_cambiado(k, old, new) or old
        if _program(new) != _program(same):
            return None, f"tiene que ser la misma orden corregida (con «{_program(old)}»), no otra distinta"
        why = retype_problem(same, new)      # (REV2) tuberías, salidas, entradas, rutas y opciones que escriben
        if why:
            return None, why
        if peligro.clave_en_orden(new) or peligro.peligrosa(new):
            return None, "esa orden no la tecleo sola: lleva una contraseña o puede estropear algo"
        # (auditoría a la contra) la orden «corregida» no lleva el texto que se comprueba (`cat /srv/hola.txt` para un
        # `ha_de_sortir "hola"`: el error «cat: /srv/hola.txt: No such file» lo traería a la pantalla), ni esconde el
        # error por el que falló si nada detrás comprueba lo que tiene que salir
        if hasattr(self, "detector_trampa"):      # (en el motor: consulta.py, con los pasos de justo detrás)
            import consulta
            if self.detector_trampa(i, old)(new):
                return None, consulta.TRAMPA
        if hides_errors(new) and not hides_errors(old) and self._error_seen(i) and not self._checked_after(i):
            return None, ESCONDE
        return (k, new), ""

    def _error_seen(self, i):
        """¿El paso `i` falló por un error que salió en la pantalla (en la salida de su orden)?"""
        out = self._failed_out(i) or {}
        return bool(out.get("errors")) or bool(_error_row(out.get("text") or ""))

    def _checked_after(self, i):
        """¿El paso `i` comprueba un texto, o lo comprueba algo de justo detrás (`consulta._esperados`)?"""
        try:
            return bool(self._esperados(i)) if hasattr(self, "_esperados") else self.steps[i]["fn"] in SEE_STEPS
        except Exception:  # noqa: BLE001  (sin poder saberlo, como si no)
            return False

    def _ai_retyped(self, i, new):
        """(M2) Teclea la orden corregida. Si el paso que falla es el de la orden, se repite ya con ella (`swap`); si mira su
        salida (`ha_de_sortir`…), se teclea ahora y el paso vuelve a mirar la salida nueva. True: repetir el paso."""
        got, why = self._ai_retype(i, new)
        if not got:
            return False
        k, new = got
        self.say(f"La IA propone la orden corregida «{ai.mask(new, self.hidden())[:80]}»: la tecleo.")
        self.swap[k] = new      # (si el paso de la orden se repite, ya con la buena; solo en esta práctica)
        if k != i:
            self._exec(new)
        self.sleep(1)
        return True

    def ai_last(self, i, tried):
        """(HR-15, reglas 1 y 2) Se acaba la IA en este paso (insiste en `pide_alumno`, o no quedan consultas o tiempo) y
        antes pidió al alumno algo que no estaba en la pantalla: eso no es de la persona (lo suyo, contraseñas y demás, ya
        lo acepta al momento `_ai_asks`). Una sola vez por paso: en «Código», antes de darlo por fallado, la receta del
        motivo del fallo (desatasco, sin IA) y otro camino escrito por la IA (consulta.py); si no sale, ni en «Código» ni
        en el Asistente hay tarjeta de «esto hazlo tú»: el paso queda fallado (y se deja para el final) con su motivo, y
        la práctica sigue. True: repetir el paso."""
        if _ASKED not in tried or _ASKED_END in tried:
            return False
        tried.append(_ASKED_END)
        # (un paso que solo mira no se le pide a nadie: con la orden corregida que se le pudo proponer a la IA, tampoco)
        if getattr(self, "hazlo_tu", True) and self.steps[i]["fn"] not in LOOK_STEPS:
            # (desatasco) la receta del motivo del fallo (si en este paso ya se aplicó, no se repite) y, si no, otro camino.
            # Lo que deja el paso hecho se apunta para que la escalera no lo repita (`engine.after_ai`). Solo con el fallo
            # de ESTE paso; tras una duda del revisor sobre una acción ya hecha, nada: no se repite
            err = None if "(acción ya hecha: no se repite)" in tried else self._err_de(i)
            if err is not None and hasattr(self, "desatascar"):
                got = self.desatascar(i, err, tried)
                if got in ("retry", "hecho"):
                    if got == "hecho":
                        self.__dict__["_hecho_ya"] = i
                    return True
                if hasattr(self, "reescribir") and self.reescribir(i, err, tried):
                    self.__dict__["_hecho_ya"] = i
                    return True
        self.note(f"La IA no ha encontrado otro camino para el paso {i + 1}: lo dejo fallado para replantearlo.", i,
                  interno=True)
        return False

    def fail_msg(self, i, e):
        """(HR-15, punto 3) El motivo de un paso fallado (`failed[].msg`, lo que lee el Asistente para replantearlo): el error
        del paso (lo esperado y lo que salió) y, si la IA pidió algo al alumno que no se aceptó, lo que dijo, en llano y sin
        datos del alumno ni código del guion."""
        msg = str(e).strip()
        said = ai._flat(str(self.__dict__.get("_ai_said", {}).get(i) or ""), 200).strip(" .")
        if not said or "•••" in said or '"' in said or _CODE.search(said):      # (con «•••»: la IA rellena lo que no ve)
            return msg
        return f"{msg} La IA dice: {ai.mask(said, self.hidden())}."

    def _ai_firm(self, text):
        """¿Se ve ahora `text` suelto (un acierto firme, como lo buscaría un clic)?"""
        try:
            return bool(self._pick(text, 1, 0.5, firm=True))
        except vmlib.VMError:
            return False

    def _ai_roll_find(self, text):
        """(R8) Un clic de la IA en «text» no lo ve suelto (no está, o solo dentro de otra frase): antes de darlo por fallado,
        se gira la rueda sobre las listas de la ventana con la que se trabaja (la del `dins` o, si no, la de delante; como
        `_look_inside`, con `_wheel` y `_list_spots`), hacia arriba y hacia abajo, hasta verlo suelto. True si sale;
        False si se ha girado y no sale; None si no se ha girado (no se sabe cuál es la ventana de delante: girar a ciegas
        podría mover la terminal de detrás)."""
        try:
            st = self.steps[self.i] if 0 <= self.i < len(self.steps) else {}
            win = self.subst(st.get("w") or "").strip() or None
            lk = self.look(fresh=True)
            box = _work_box(lk["png"], lk["items"], win)
            box = box if box is not False else _work_box(lk["png"], lk["items"], None)
            if not box:
                return None
            self.say(f"No veo «{text}» suelto: lo busco girando las listas de la ventana…")
            end = time.time() + 2 * LIST_TIME
            for spot in self._list_spots(box):
                for way in (-1, 1):
                    for _ in range(AI_TURNS):
                        if time.time() > end:
                            return False
                        moved = self._wheel(way, 5, spot)
                        if self._pick(text, 1, 0.5 if moved else 1.0, firm=True):
                            return True
                        if not moved:      # al final de la lista (o no hay lista ahí)
                            break
        except (core.Stopped, _Blocked):
            raise
        except vmlib.VMError:      # (la ventana del `dins` ha dejado de verse: no se sigue girando)
            return False
        return False

    def yours(self, i, said):
        """La tarjeta de «esto hazlo tú» (la IA contestó `pide_alumno`): la escribe el programa con el paso REAL (la orden
        exacta del guion, que se puede copiar) y lo que dice la IA va debajo, como comentario. La IA ve tachados los
        datos del alumno y puede inventarse lo que falta: un texto suyo con «•••» o con otra orden no se enseña."""
        st = self.steps[i]
        where = self.vm_names.get(self.cur) or "la máquina"
        extra, said = {}, str(said or "").strip()
        if st["fn"] in CMD_STEPS and st["a"] and str(st["a"][0]).strip():
            cmd = self.subst(st["a"][0]).strip()
            extra["cmd"] = cmd
            what = "escribe en la terminal esta orden y pulsa Intro"
            word = cmd.split()[0]
            if cmd not in said and re.search(rf"(?<![\w-]){re.escape(word)}(?![\w-])", said):
                said = ""      # la IA la ha copiado cambiada: la buena es la del recuadro
        else:      # (HR-15, regla 3) en llano, nunca la línea del código («ha_de_sortir "…"»)
            what = self.plain(st)
        if "•••" in said:
            said = ""
        msg = f"Esto tienes que hacerlo tú en «{where}»: {what}."
        return (f"{msg} La IA dice: {said}" if said else msg), extra

    def done_by_ai(self, i):
        """La IA dice que lo que pedía el paso ya estaba hecho: True si se acepta (ver `ai_done`)."""
        return self.ai_done(i)[0]

    def ai_done(self, i):
        """(A1, R12) La IA contesta `ya_esta`: (se acepta, por qué no, para la historia de la IA).
        - Un paso que HACE algo (teclear, pulsar, abrir, escribir un archivo…: todo lo que no sea solo mirar) no se da nunca
          por hecho: hay que hacerlo de verdad (`MUST_DO`). Tampoco uno que el programa sabe que no se hizo (lo canceló él).
        - Un paso que solo COMPRUEBA lo vuelve a comprobar el programa. Que deje de verse un texto que sigue a la vista: no
          (`STILL_SEEN`). Si ahora se cumple (sale lo que tenía que salir, o ya no se ve lo que tenía que irse), se repite
          el paso, que lo comprueba él con sus propias reglas. Si el texto que tiene que salir no se lee, puede ser el
          lector: se acepta, pero como «sin comprobar» (`doubt` del ejecutor), nunca como hecho ni como ayudado."""
        st = self.steps[i]
        fn = st["fn"]
        if fn not in SEE_STEPS + UNSEEN_STEPS or i in self.__dict__.get("not_done", ()):
            return False, MUST_DO
        text = self._filled(str(st["a"][0] if st.get("a") else "")).strip()
        seen = self._done_seen(st, text)
        if fn in UNSEEN_STEPS:
            return (False, STILL_SEEN.format(text[:80])) if seen else (True, "")
        if seen:
            return True, ""
        read = self._read_without(st, text)
        if read:      # (prueba real del 30-12) la salida se leyó y ese texto no está ni se le parece: no es el lector
            return False, NOT_THERE.format(text[:80], read[:100])
        if self._screen_without(st, text):      # (auditoría a la contra) lo mismo con la pantalla
            return False, NOT_SEEN.format(text[:80])
        self.__dict__.setdefault("skip", set()).add(i)
        getattr(self, "doubt", self.note)(UNCHECKED.format(text[:80]), i=i)
        return True, ""

    def _read_without(self, st, text):
        """Para un `ha_de_sortir` justo después de una orden: lo que el programa leyó de su salida, si leyó algo y NADA de
        eso se parece al texto esperado (ni contando lo que confunde el lector). "" si no leyó nada, si algo se le parece
        (ahí sí puede ser el lector) o si el paso mira la pantalla y no la salida de una orden. Con eso un `ya_esta` de la
        IA no vale: la IA no puede dar por visto lo que el programa ha leído que no está."""
        if st["fn"] != "ha_de_sortir" or self.last_kind != "orden" or not self.last_out:
            return ""
        try:
            lines = [x for x in term._out_lines(self.last_out) if str(x).strip()][-60:]
        except Exception:  # noqa: BLE001  (sin poder leerla, como si no se hubiera leído)
            return ""
        if not lines or any(_alike(alt, lines) for alt in text.split("|") if alt.strip()):
            return ""
        return " / ".join(" ".join(str(x).split()) for x in lines[-3:])

    def _screen_without(self, st, text):
        """Para un paso que mira la PANTALLA (`espera_text`, o `ha_de_sortir` sin una orden delante): True si el lector ha
        leído la pantalla (al menos `READ_ITEMS` textos) y nada de eso se parece al texto esperado, ni suelto ni con los
        textos de cada renglón juntos. False si el texto es corto (`SMALL_TEXT`: el lector puede no ver algo pequeño), si
        no se ha leído casi nada o si algo se le parece (ahí sí puede ser el lector)."""
        if st["fn"] not in SEE_STEPS or (st["fn"] == "ha_de_sortir" and self.last_kind == "orden" and self.last_out):
            return False
        alts = [a for a in str(text or "").split("|") if a.strip()]
        if not alts or any(len(_plain(a)) < SMALL_TEXT for a in alts):
            return False
        try:
            items = [it for it in (self.look(fresh=True) or {}).get("items") or ()
                     if isinstance(it, dict) and str(it.get("text") or "").strip()]
        except core.Stopped:
            raise
        except Exception:  # noqa: BLE001  (sin poder leerla, como si no se hubiera leído)
            return False
        if len(items) < READ_ITEMS:
            return False
        lines = [str(it["text"]) for it in items] + _screen_rows(items)
        return not any(_alike(a, lines) for a in alts)

    def _done_seen(self, st, text):
        """¿Se ve ahora el texto de un paso que comprueba? En la salida de la última orden (`ha_de_sortir` tras un
        `executa`) o en la pantalla; para «que deje de verse», sin contar las órdenes que ha tecleado la app (como el paso)."""
        if not text:
            return False
        if st["fn"] in ("ha_de_sortir", "no_ha_de_sortir") and self.last_kind == "orden" and self.last_out:
            return bool(term.expected(self.last_out, text))
        try:
            if st["fn"] in UNSEEN_STEPS and hasattr(self, "_typed_cmds"):
                return bool(self._seek(text, 1.0, typed=self._typed_cmds(), exact=True)[0])
            return bool(self.locate(text, 1, 2))
        except core.Stopped:
            raise
        except vmlib.VMError:
            return False
