"""Los pasos de órdenes: dejar una terminal lista, escribir una orden comprobando que sale bien escrita, esperar a que
termine, leer su salida y escribir archivos enteros sin editor.

Todo se lee SOLO dentro del rectángulo de la terminal (`term`, `glyphs`, `ocr`): leer a todo lo ancho pegaba al renglón
de la orden los rótulos de los iconos o de otras ventanas («WinZip WinZip C:\\Users\\Anna>ipconfig»).
Tres reglas que salen de fallos reales:
- JAMÁS se teclea una orden si la terminal no espera una orden (contraseña, paginador, pregunta, bloqueo).
- Nunca hay Intro sin ver la orden bien escrita detrás del indicador: una orden entera puede no llegar a la máquina y
  la pantalla va con retraso (1,2 s después de teclear aún faltaba la última letra).
- La contraseña de sudo la escribe SIEMPRE el alumno: la app espera mirando y sigue sola.
"""
import difflib
import functools
import hashlib
import re
import time
import unicodedata

import numpy as np

import ai
import core
import dsl
import fleet
import glyphs
import gui
import ocr
import peligro
import screen
import steps_pc
import term
import vm as vmlib

ANSWERS = ("escriu", "tecla", "tecleja")       # pasos con los que el guion contesta a lo que pregunta una orden
# (encargo «preguntas») los que pueden ir entre la pregunta de una orden y la respuesta del guion sin tocar la terminal
# (los que la miran: una captura de la pregunta, comprobar que ha salido)
MIRAN_ANTES = ("text", "context", "captura_vm", "captura", "espera", "ha_de_sortir", "espera_text")
FIX_TRIES = 2                                  # cada tecla de arreglo (q, Ctrl+U, Ctrl+C, Intro) se prueba como mucho 2 veces
WAIT_CAP = 90                                  # segundos como mucho esperando una terminal mientras su pantalla cambia
BG_ROWS = 40                                   # renglones de terminal donde se busca el indicador tapado por un `prog &`
REWRITES = 2                                   # una orden que no sale bien escrita se borra y se reescribe como mucho 2 veces
ASK_QUIET = 2.0                                # segundos quieta con una pregunta clara antes de contestarla sola o cancelarla
ASK_MAX = 8                                    # respuestas solas a una misma orden, como mucho
# (encargo «preguntas», A) una pregunta que solo puede decidir la persona: su tarjeta, con estos botones (el «sí» y el
# «no» llevan detrás la tecla que enseña la propia pregunta); como mucho DECIDE_MAX tarjetas por orden y paso
DECIDE_MAX = 4
CANCELAR, YA_CONTESTADA = "Cancelar la orden", "Ya la he contestado yo"
# (integridad, tarea 2) una orden que al pasar su tiempo aún no ha escrito NADA: se espera la mitad de su tiempo más,
# entre 5 y 20 s, mientras siga sin salir nada
GRACE_SHARE, GRACE_MIN, GRACE_MAX = 0.5, 5.0, 20.0
REVIEW_WAIT = 12                               # (tarea 3) lo más que se espera a la revisora para una orden con error
RUN_BOX = "Ejecutar|Run|Executa"               # el título del cuadro «Ejecutar» de Windows (Win+R)
CALM_CISCO = re.compile(r"^(no\s+sh|end$|exit$|clock\s+rate|copy\s+run|wr(ite)?$)", re.I)    # después llegan avisos
# el «abecedario»: se teclea SIN Intro (y se borra) para aprender el dibujo de todas las letras de una terminal
ABC = ("abcdefghijklmnopqrstuvwxyz0123456789", "ABCDEFGHIJKLMNOPQRSTUVWXYZ.,:;_-+*/=", "<>()[]{}@#%&|\\\"'~$?!",
       "áéíóúàèòïüçñÁÉÍÓÚÀÈÒÏÜÇÑ·¿¡")
TWINS = re.compile(r"[0Oo1lI|5S8B2Z]|rn|m")     # letras que el lector de pantalla confunde entre sí
# la palabra que cierra el `tee … <<'PRACTEXT'` de `fitxer`: solo letras, sin «_» (zsh subraya la primera palabra de
# cada renglón del bloque y el «_» se funde con la raya) ni letras gemelas (`TWINS`): se comprueba con cualquier lector
END = "PRACTEXT"
_TWIN_OF = {"0": "O", "O": "0", "o": "0", "1": "lI", "l": "1I", "I": "1l", "|": "lI", "5": "S", "S": "5", "8": "B",
            "B": "8", "2": "Z", "Z": "2"}


def _limit(cmd, kind):
    """Lo que puede tardar una orden cuando el guion no lo dice (se sigue en cuanto vuelve el indicador)."""
    c = cmd.strip().lower()
    if re.search(r"\b(apt|apt-get|dnf|yum|snap)\b.*\b(install|update|upgrade|remove|purge|autoremove|dist-upgrade)\b", c):
        return 300.0
    n = re.search(r"\bping\b.*\s-c\s*(\d+)", c)
    if n and kind != "windows":
        return int(n.group(1)) + 6.0
    if re.search(r"\bping\b", c) and kind in ("windows", "cisco"):
        return 25.0      # cuatro intentos y, si no contesta nadie, cada uno espera su tiempo
    if re.search(r"\b(nmap|wget|curl)\b|\bgit\s+clone\b|\bsystemctl\s+restart\b", c):
        return 60.0
    return 12.0


# (REV-1a) pasos que explican o comprueban lo que sale de una orden, y lo que dicen cuando se espera una denegación
_SAYS = ("ha_de_sortir", "espera_text", "ressalta", "captura_vm", "text", "context")
_DENIAL = re.compile(r"\b(denegat|denegada|denegado|denied|not permitted|no permes|no permitid[oa]|no pot|no poden|"
                     r"no puc|no puede|no pueden|no puedo|no podra|no te permis|no tenen permis|no tiene permiso|"
                     r"no tienen permiso|sense permis|sin permiso|ha de fallar|han de fallar|tiene que fallar|"
                     r"debe fallar|should fail|must fail|not allowed|cannot|can't)\b")


def _who(rows, cisco=False):
    """(usuario, equipo) leídos del indicador: «anna@servidor:~$» → anna, servidor; «C:\\Users\\Anna>» → Anna, "";
    la cabecera de Kali «(kali㉿kali)-[~]»; un aparato Cisco «R1(config)#» → "", R1."""
    for r in reversed(rows[-2:]):
        t = r["text"].strip()
        m = (re.match(r"^(?:\([\w.-]+\)\s?)?([\w.-]+)@([\w.-]+):", t) or re.match(r"^\[([\w.-]+)@([\w.-]+) ", t)
             or re.search(r"\(([\w.-]+)[^\w.()-]+([\w.-]+)\)-\[", t))
        if m:
            return m.group(1), m.group(2)
        m = re.match(r"^(?:[Pp][Ss5]\s*)?[A-Za-z]: ?\\[Uu]sers\\([^\\>]+)", t)      # («PSC:\…» pegado, nota 4 de RP)
        if m:
            return m.group(1).strip(), ""
        m = cisco and re.match(r"^([A-Za-z][\w.-]{0,30})(?:\([\w-]+\))?[>#]$", t)
        if m:
            return "", m.group(1)
    return "", ""


def _prompt_text(row):
    """El indicador de un renglón, sin el cursor (o su resto mal leído) de detrás."""
    return re.sub(r"\s*[_~.\-|□■▮▌█▁]+$", "", row["text"].strip()) if row else ""


def _hexes(text):
    """Las huellas md5 que se leen en un texto, con las letras gemelas del lector arregladas (o→0, l→1, s→5)."""
    fix = str.maketrans("oOlIisSB", "00111558")
    return [w.translate(fix).lower() for w in re.findall(r"\b[0-9a-zA-Z]{31,33}\b", text)]


def _asks(text):
    """¿Ese renglón pide algo (una contraseña, un sí o un no) o es un paginador? Entonces nunca un Intro «por si acaso»."""
    t = ocr.norm(term._bare(text))
    return bool(term._SUDO.search(t) or term._PASS.search(t) or term._YESNO.search(t) or term._PAGER.search(t)
                or term._MORE.search(t))


# (R13) lo que el lector de pantalla confunde al leer una orden tecleada: las gemelas, las comillas de otra forma, la
# tilde que no ve y las mayúsculas que se dibujan igual que su minúscula. NUNCA una comilla o una letra que falta o que
# sobra, un espacio de más, un signo por otro ni una mayúscula de otra forma («Documentos» / «documentos»): eso es lo que
# deja el teclado cuando se pierde una tecla o la Mayús, y la orden ya es otra.
# Y de lo que confunde, lo que TAMBIÉN deja el teclado (una Mayús o una tecla muerta que se pierde o que sobra:
# «Scripts»/«scripts», «Vídeos»/«Videos», y lo que el lector lee de eso, «S»/«5») no se perdona a ciegas (`_slip`)
_READER_TWINS = ("0oO", "1lIi|", "5sS", "8B", "2zZ", "'`´‘’′", "\"“”″")
_SAME_SHAPE = "cosuvwxz"


def _plain(c):
    """La letra sin tilde («á» → «a»)."""
    return unicodedata.normalize("NFKD", c)[:1] or c


def _twins(t, s):
    return any(t in g and s in g for g in _READER_TWINS)


def _misread(t, s):
    """(R13) ¿El lector de pantalla puede leer `s` donde está escrito `t`?"""
    if _twins(t, s):
        return True
    a, b = _plain(t), _plain(s)
    return a == b or (a.lower() == b.lower() and a.lower() in _SAME_SHAPE)


def _slip(t, s):
    """(R13) ¿Leer `s` donde va `t` puede ser, además de cosa del lector, lo que deja el TECLADO? La Mayús que se pierde
    o que sobra («S»/«s», «v»/«V»), la tecla muerta que se pierde («í»/«i», «Í»/«i») y lo que el lector de pantalla lee
    de esa letra («S» → «s», leída «5»; «Í» → «i», leída «l»; «o» → «O», leída «0»). Entonces el lector de pantalla no
    puede decir cuál de las dos está escrita: solo vale si el lector exacto ve la buena en ese sitio. (Una cifra o un
    signo leídos como su gemela, «0»/«O», «|»/«l», o las comillas de otra forma no los deja el teclado: siguen siendo
    cosa del lector. La «|» sin el AltGr sale «1», que es su gemela: se deja como cosa del lector porque este lector lee
    así muchas «|» bien tecleadas, y una tubería rota da un error a la vista, no otra carpeta.)"""
    if t == s:
        return False
    if t.lower() == s.lower():
        return True
    keys = {t.lower(), t.upper()} - {t}
    if _plain(t) != t:
        keys |= {_plain(t), _plain(t).lower()}
    return any(k == s or _twins(k, s) for k in keys)


def _budget(text):
    """(R13) Cuántas letras puede leer cambiadas un lector en `text` («daemen» por «daemon») sin que sea otra orden:
    ninguna hasta 15 letras (sin contar los espacios), 1 hasta 31 y 2 desde 32."""
    n = sum(c != " " for c in text)
    return 0 if n < 16 else 1 if n < 32 else 2


def _align(seen, text, how, at=0, spaced=False, trace=None):
    """(R13) Encaja lo leído (`seen`) con `text[at:]`, letra a letra, hasta el final. Devuelve (posiciones de los espacios
    de `text` que no salen en lo leído, {posición: lo leído} de las letras leídas como otra letra, {posición: lo leído}
    de las que pueden ser cosa del teclado (`_slip`: «Vídeos» leído «videos»), posiciones que el exacto no sabe leer
    («�»)) o None si no encaja.
    `how`: "lector", el de pantalla (se come espacios, confunde lo de `_misread` y puede leer «rn» por «m»; un «\\n» es
    un corte de renglón, que vale por los espacios que caigan en ese punto, ninguno o varios); "celdas", el exacto, que
    lee celda a celda («�»: una celda con tinta que no conoce). Nunca encaja un signo o una cifra por otra, una letra de
    más o de menos, una mayúscula por su minúscula ni un espacio de más (salvo con `spaced`: los espacios del lector de
    pantalla no cuentan porque los ha comprobado el exacto, que ve las celdas).
    `trace` (para el aviso, `_show`): un dict donde apunta si en cada corte de renglón (posición en lo leído) la orden
    lleva un espacio, dónde se lee cada letra de `_slip` y dónde deja de encajar («stop»: posición en `text` y en lo leído)."""
    i, j, n, m = at, 0, len(text), len(seen)
    gone, swaps, slips, blind = set(), {}, {}, set()
    tr = trace if trace is not None else {}
    tr.setdefault("cuts", {})
    tr.setdefault("slip_at", {})
    while i < n and j < m:
        t, s = text[i], seen[j]
        if s == "\n":
            tr["cuts"][j] = text[i] == " "
            j += 1
            while i < n and text[i] == " ":
                i += 1
            continue
        if t == s or (t != " " and s != " " and ((how == "lector" and _misread(t, s))
                                                 or (how == "celdas" and s == glyphs.UNKNOWN))):
            if how == "lector" and _slip(t, s):
                slips[i], tr["slip_at"][i] = s, j
            elif how == "celdas" and t != s:
                blind.add(i)
            i, j = i + 1, j + 1
        elif spaced and s == " ":
            j += 1
        elif t == " ":
            gone.add(i)
            i += 1
        elif how == "lector" and t != " " and s not in " \n" and _slip(t, s):
            # (T1) La tilde o la Mayús perdidas Y el lector lee esa letra como su gemela: «Í» tecleada «I», leída «l».
            # `_misread` no las junta (ni «Í»/«l» ni «í»/«1» son gemelas), y sin esto acabarían en `swaps`, que se
            # perdonan con `_budget`: se ejecutaría la orden mal tecleada. Es lo mismo que una tilde perdida: un slip.
            slips[i], tr["slip_at"][i] = s, j
            i, j = i + 1, j + 1
        elif how == "lector" and t == "m" and seen.startswith("rn", j):
            swaps[i] = "rn"
            i, j = i + 1, j + 2
        elif how == "lector" and t == '"' and seen.startswith("''", j):      # (las comillas dobles, leídas como dos simples)
            i, j = i + 1, j + 2
        elif s != " " and t.isalpha() and s.isalpha() and _plain(t).lower() != _plain(s).lower():
            swaps[i] = s
            i, j = i + 1, j + 1
        else:
            tr["stop"] = (i, j)
            return None
    while i < n and text[i] == " ":
        gone.add(i)
        i += 1
    while j < m and seen[j] in " \n":
        j += 1
    if i == n and j == m:
        return gone, swaps, slips, blind
    tr["stop"] = (i, j)
    return None


def _show(seen, text, spaced=False):
    """(R13) Para el aviso de una orden larga: lo que lee el lector de pantalla puesto en un renglón (en cada corte, un
    espacio solo si la orden lo lleva ahí: así no parece que sobre uno) y el sitio (en la orden, en lo leído) de lo
    primero que no cuadra: una letra que nadie ha podido ver bien (`_slip`) o donde deja de encajar; None si encaja."""
    seen, t = seen.strip(), text.strip()
    tr = {}
    rows = _align(seen, t, "lector", spaced=spaced, trace=tr)
    if rows is not None and rows[2]:
        i = min(rows[2])
        spot = (i, tr["slip_at"][i])
    else:
        spot = tr.get("stop") if rows is None else None
    out, moved = "", {}
    for j, c in enumerate(seen):
        moved[j] = len(out)
        out += c if c != "\n" else " " if tr["cuts"].get(j, True) else ""
    moved[len(seen)] = len(out)
    return out, ((spot[0], moved[spot[1]]) if spot else None)


def _where(text, seen, room=56, spot=None):
    """(R13) Para el aviso de una orden mal escrita: el trozo de la orden y el de lo que se ve donde empiezan a ser
    distintos, cortados por espacios y con «…» si falta algo (en una orden larga, el principio de la orden y el final de
    lo que se ve no enseñan dónde está la tecla perdida). `spot`: ese sitio, si ya se sabe (posición en la orden y en lo
    que se ve, de `_show`)."""
    text, seen = text.strip(), seen.strip()
    if len(text) <= room and len(seen) <= room:
        return text, seen

    def cut(s, at):
        a = max(0, min(at - room // 2, len(s) - room))
        a = a if a == 0 or s[a - 1] == " " else s.find(" ", a) + 1 or a
        b = a + room
        b = b if b >= len(s) or s[b] == " " else s.rfind(" ", a, b) if s.rfind(" ", a, b) > at else b
        return ("…" if a else "") + s[a:b].strip() + ("…" if b < len(s) else "")
    if spot:
        return cut(text, spot[0]), cut(seen, spot[1])
    # lo que se ve puede ser solo el final (el renglón del cursor): se encaja donde empieza a coincidir con la orden
    first = next((m for m in difflib.SequenceMatcher(None, text, seen, autojunk=False).get_matching_blocks() if m.size >= 6), None)
    off = max(0, first.a - first.b) if first else 0
    at = next((k for k, (a, b) in enumerate(zip(text[off:], seen)) if a != b), min(len(text) - off, len(seen)))
    return cut(text, at + off), cut(seen, at)


def _alike(seen, text, exact=None, cells=False, blind_ok=False):
    """(R13) ¿Lo que se ve tecleado es `text` (una orden que no cabe en un renglón, o una de un renglón con una letra
    dudosa, `TermSteps._unseen`)? Dos lectores:
    - `seen`: los renglones de la orden leídos juntos («\\n» en cada corte si no se sabe cuántos espacios caen ahí). Con
      `cells` salen de la consola de texto, que se lee exacta y a paso fijo: tienen que ser `text` tal cual. Si no, salen
      del lector de pantalla: se le perdonan los espacios que se come («cut-c8-150»), lo que confunde (`_misread`) y, en
      órdenes largas, alguna letra leída como otra (`_budget`).
    - `exact`: lo que lee el lector exacto, celda a celda, de lo tecleado (entero o solo el renglón del cursor), con «�»
      en las celdas que no sabe leer: tiene que ser el FINAL de `text`, sin perdonarle nada más que alguna letra leída
      como otra; True si ha visto las celdas en su sitio (ni teclas de más ni de menos, los espacios donde van) sin
      poder confirmar las letras; None si no ha podido mirar. Con el exacto, los espacios de más que lea el de pantalla
      no cuentan (los espacios los ven las celdas); sin él, un espacio de más es una tecla de más («tail - 16») y la
      orden no vale.
    Y los dos juntos: cada espacio lo ha visto al menos uno de los dos (uno que no ve ninguno es una tecla perdida); una
    letra leída como otra solo se perdona si el otro lector no ve ahí otra; y la que también puede dejar el teclado
    (`_slip`: la Mayús o la tilde perdidas, «Vídeos» leído «videos») solo si el exacto ve en ese sitio la letra buena:
    sin él, o donde no llega o no sabe leer, nadie la ha visto y la orden no vale (esas no gastan `_budget`, que es
    para las letras que solo ha visto uno de los dos: de estas, la letra buena la ha visto el exacto).
    `blind_ok`: sin pedir eso último (para saber si lo único que falla es que nadie ha podido ver esas letras)."""
    t = text.strip()
    if not t or not seen.strip():
        return False
    if cells:
        rows = (set(), {}, {}, set()) if seen.strip() == t else None
    else:
        rows = _align(seen.strip(), t, "lector", spaced=exact is not None)
    if rows is None or len(rows[1]) > _budget(t):
        return False
    if exact is True:      # las celdas en su sitio, sin ninguna letra comprobada
        exact = "".join(c if c == " " else glyphs.UNKNOWN for c in t)
    if exact is None:
        return blind_ok or not rows[2]
    ex = exact.rstrip()
    if not ex.strip():
        return False      # dice que está mal escrita y no deja ver nada que lo desmienta
    best = None
    for at in range(len(t)):
        got = _align(ex, t, "celdas", at)
        if got is not None and len(got[1]) <= _budget(t[at:]):
            cost = len(got[0]) + len(got[1])
            if best is None or cost < best[0]:
                best = (cost, at, got)
    if best is None:
        return False
    _cost, at, (gone, swaps, _slips, blind) = best
    seen_ok = {p for p in rows[2] if p >= at and p not in swaps and p not in blind}
    return not (gone & rows[0]) and not (set(swaps) & set(rows[1])) and (blind_ok or seen_ok == set(rows[2]))


def _logical_lines(out):
    """(REV2-M1) Los renglones de una salida tal como los escribió la orden: cada renglón junto con los de debajo que lo
    continúan (el de arriba llega al borde, `full`). De cada mensaje partido salen dos versiones, unido sin nada y con un
    espacio (la lectura puede haber perdido el del borde); también cada renglón suelto."""
    rows = out.get("rows") or []
    if not rows:
        return (out.get("text") or "").splitlines()
    lines, cur = [], []
    for r in rows:
        t = r.get("text") or ""
        lines.append(t)
        cur.append(t)
        if not r.get("full"):
            if len(cur) > 1:
                lines += ["".join(cur), " ".join(cur)]
            cur = []
    if len(cur) > 1:
        lines += ["".join(cur), " ".join(cur)]
    return lines


def _above(out):
    """Los últimos renglones (como mucho 3) que la orden ha escrito encima de su pregunta: lo que se enseña en la tarjeta
    de decidir (lo que dicen que se va a perder, si lo dicen)."""
    rows = list((out or {}).get("rows") or ())
    rows = rows[:term._ask_start(rows)] if rows else []
    texts = [str(r.get("text") if isinstance(r, dict) else r or "").strip() for r in rows]
    return [t for t in texts if t][-3:]


# (encargo «preguntas») por qué no se corta sola una pregunta sin riesgo que el guion no contesta
YA_HIZO = "ya ha escrito cosas y no se puede repetir: si la corto, puede quedar a medias"
# (encargo «preguntas») una pregunta que enseña lo que vale Intro («Delete filename [vlan.dat]?», «Archivo [a.txt]:»)
_PROPONE = re.compile(r"\[([^\[\]/]{0,40})\]\s*[?:]$")


def _ask_bare(ask):
    return term._bare(str(ask or "")).strip()


def _orden_repetible(cmd):
    """¿Se puede repetir esa orden sin miedo? La regla del Asistente (`herramientas.orden_repetible`); sin poder saberlo,
    como si no se pudiera."""
    try:
        from herramientas import orden_repetible      # (dentro: herramientas importa el motor)
        return bool(orden_repetible(cmd))
    except Exception:  # noqa: BLE001
        return False


def _una_vez(do):
    """Los pasos que mandan órdenes con Intro (executa, executa_tot, executa_error, repeteix_fins, fitxer): si fallan
    DESPUÉS de que este paso haya mandado una orden (`sent_i`) y repetirlo podría hacer daño (`_repetible`), el fallo sale
    como «ya tecleado» (`_tecleado`): ni la escalera ni la segunda vuelta vuelven a teclear esa orden."""
    @functools.wraps(do)
    def run(self, a, st):
        try:
            return do(self, a, st)
        except vmlib.VMError as e:
            # (integridad) una orden cuyo programa no existe y que no ha hecho nada (`nada`: no se quedó a medias), o
            # cuya corregida no repite nada que ya se hizo (`corregible`): volver a teclearla corregida no es repetirla
            det = core.detalle_de(e)
            if isinstance(e, (vmlib.NoAPI, core.Misstep, core.Vetoed)) or self.ts().get("sent_i") != self.i \
                    or self._repetible(st["fn"], a) or det.get("nada") or det.get("corregible"):
                raise
            raise self._tecleado(e) from None
    return run


class TermSteps:
    """La parte del ejecutor que trabaja en una terminal. Se mezcla en `engine.Run`."""

    # ---------------------------------------------------------------- dónde está la terminal y qué espera

    def _label(self):
        return self.vm_names.get(self.cur, self.cur)

    def _reader(self):
        """El lector exacto de letras de esta máquina (aprende de lo que se teclea); None en la consola de texto."""
        ts = self.ts()
        if ts["tty"]:
            return None
        if ts["reader"] is None:
            name = re.sub(r"[^\w.-]+", "_", str(getattr(self.machine(), "name", self.cur)))
            ts["reader"] = glyphs.Reader(core.MEM / "letras" / f"{name}.npz")
        return ts["reader"]

    def _scan(self, png):
        """(rectángulo, últimos renglones, qué espera) de la terminal de esta captura; rectángulo None si no se ve.
        Primero donde se vio el indicador la última vez; si ahí no hay una terminal que se entienda, se busca entera."""
        ts = self.ts()
        ts["tty"] = glyphs.console_text(png) is not None
        if self.on_pc() and not ts["tty"]:      # Packet Tracer: la zona de texto de su consola (term.area da la barra de título)
            box = self.pc_box(png)
            rows = self.pc_rows(png, 3) if box else []
            return box, rows, term.waiting(rows) if rows else None
        tries = [ts.get("at"), None] if ts["box"] and ts.get("at") and not ts["tty"] else [None]
        box = rows = w = None
        for hint in tries:
            box = term.area(png, hint, self.os_kind())
            if box is None:
                continue
            rows = term.tail(png, box, 3)
            w = term.waiting(rows)
            if w == "prompt" and self.os_kind() != "cisco" and term.cisco_only(term._text(term.prompt_row(rows) or rows[-1])):
                w = None      # «nombre>» fuera de Cisco: puede ser una fila de una ventana («Proxy  Apagado >»)
            if w is not None:
                break
        return box, rows or [], w

    def _same_term(self, box):
        """¿Es el mismo rectángulo de la terminal que ya se conocía (más o menos)?"""
        old = self.ts()["box"]
        if not old or not box:
            return False
        ix = max(0, min(old[2], box[2]) - max(old[0], box[0])) * max(0, min(old[3], box[3]) - max(old[1], box[1]))
        return ix >= 0.6 * min((old[2] - old[0]) * (old[3] - old[1]), (box[2] - box[0]) * (box[3] - box[1]))

    def _asked_gone(self, box, rows):
        """Para `wait_student`: ¿ya no está la petición que enseñaba la terminal? Ha cambiado lo que espera, o es otra
        petición en otro renglón (tras la contraseña de sudo, el programa puede pedir la suya: esa es otra)."""
        m, w, y = self.machine(), term.waiting(rows), rows[-1]["y"] if rows else None

        def gone():
            now = term.tail(m.screenshot(), box, 3)
            return term.waiting(now) != w or not now or y is None or abs(now[-1]["y"] - y) > 4
        return gone

    def _win_shell(self):
        """¿Lo que hay ahora en la terminal es un intérprete de Windows (cmd, PowerShell)? Se decide por la sesión, no
        por la máquina: en Windows, dentro de un ssh a un Linux (su indicador «usuario@equipo:~$», o sin leer aún pero con
        una sesión abierta encima) es bash, y allí Escape no borra el renglón."""
        if self.os_kind() != "windows":
            return False
        prompt = self.ts()["prompt"]
        return term.windows_prompt(prompt) if prompt else not self.ts().get("hops")

    def _kill_line(self):
        """Vacía el renglón de la terminal (lo tecleado sin ejecutar): Escape en cmd y PowerShell, Ctrl+U en los demás
        (también en un ssh abierto desde Windows: `_win_shell`)."""
        self.machine().key("escape" if self._win_shell() else "ctrl+u")

    def _wrong_kind(self, png, box, mode):
        """¿La terminal de delante no es la que pide `terminal "mode"`? (powershell: su indicador empieza por «PS»;
        admin sin powershell, una cmd: al revés; admin: su título dice «Administrador»). Si no lo es, se olvida su
        foto: ningún paso la puede dar por buena sin volver a mirarla.
        Dentro de una sesión abierta desde esa terminal (ssh a otra máquina, visto en Windows 11: el indicador es el de
        la otra máquina, «usuario@equipo:~$») la ventana sigue siendo la misma y no se juzga: darla por «equivocada»
        abría OTRA terminal encima y las órdenes siguientes se tecleaban fuera de la sesión."""
        ts = self.ts()
        if ts.get("hops") or not term.windows_prompt(ts["prompt"]):
            return False
        ps = term.powershell(ts["prompt"])      # (nota 4 de RP: la única regla, también «PSC:\…>» pegado)
        wrong = not ps if "powershell" in mode else (ps and "admin" in mode and self.os_kind() == "windows")
        if not wrong and "admin" in mode and self.os_kind() == "windows":
            def says(y0, y1):
                title = ocr.read(png, zone=(max(0, box[0] - 12), max(0, y0), box[2] + 12, y1))
                # (sin las rutas ni lo que acaba como un indicador: «PS C:\Users\Administrador>» es el indicador de un
                # usuario que se llama así, no el rótulo «Administrador:» de una ventana con permisos)
                text = re.sub(r"[A-Za-z]:[\\/|]\S*", " ", " ".join(it["text"] for it in title))
                words = [w for w in text.split() if not re.search(r"[>$#]$", w)]
                return bool(re.search(r"administra", ocr.norm(" ".join(words))))
            # el título va encima del rectángulo; con el tema claro, la barra de las pestañas es del color del fondo y el
            # rectángulo la incluye: entonces el título está dentro, arriba del todo (solo se mira si fuera no está)
            wrong = not says(box[1] - 44, box[1]) and not says(box[1], box[1] + 44)
        if wrong:
            ts["photo"] = None
        return wrong

    def _cisco_like(self, text):
        """¿Es el indicador que se espera en la consola Cisco, aunque el lector se coma o cambie el último signo
        («Routert», «R1(config-if)» por «R1(config-if)#», «Router(confia)4»)? Con lecturas reales: `steps_pc.cisco_back`.
        El signo bien leído con algo detrás («R2#q») no lo es: ahí quedaba algo escrito."""
        want, got = self.ts()["cisco"] or "", _prompt_text({"text": text})
        if len(want) < 2 or (want[-1] in "#>" and want[-1] in got and not got.endswith(want[-1])):
            return False
        return steps_pc.cisco_back(got, want)

    def _learn(self, png, box, rows):
        """Con el indicador delante: guarda el rectángulo, la foto del indicador y lo que dice (usuario, equipo)."""
        ts, cisco = self.ts(), self.os_kind() == "cisco"
        row = term.prompt_row(rows)
        guess = row is None and cisco and rows and self._cisco_like(rows[-1]["text"])
        row = rows[-1] if guess else row
        ts.update(box=box, open=True, png=png)
        if row is None:
            return
        reader = None if guess or cisco else self._reader()
        if reader is not None and reader.knows(png, box):      # leído celda a celda, si ya conoce la letra
            text, unknown = reader.read_row(png, box, row["y"] + row["h"] / 2)
            row = dict(row, text=text.strip()) if text.strip() and not unknown and term.is_prompt(text) else row
        ts["prompt"] = ts["cisco"] if guess else _prompt_text(row)      # (mal leído: vale el esperado)
        ts["at"] = (int(row["x"]) + 4, int(row["y"] + row["h"] / 2))
        photo = term.Photo()
        ts["photo"] = photo if photo.take(png, row, box) else None
        user, host = _who([{"text": ts["prompt"]}] if guess else rows, cisco)
        ts["user"], ts["host"] = user or ts["user"], host or ts["host"]
        ts["user0"] = ts.get("user0") or ts["user"] or None      # el primero que se ve en la máquina: el del alumno
        if not ts.get("who0") and (user or host):      # (REV-1b) quién era el indicador al abrirse ESTA terminal
            ts["who0"] = (ts["user"], ts["host"])
        if cisco:
            ts["cisco"] = ts["prompt"]

    def _own_password(self, text):
        """¿La terminal pide la contraseña ACTUAL de su usuario y ese usuario es el del alumno (`passwd` de su propia
        cuenta)? Solo es del guion si se sabe que la terminal es de otro usuario (dentro de `su - alumne1`, `ssh`)."""
        if not re.search(r"\b(actual|current|antigua|anterior|old)\b", ocr.norm(text)):
            return False
        ts = self.ts()
        return not ts["user"] or ts["user"] in (ts.get("user0"), (self.cards.get(self.cur) or {}).get("user"))

    def _abc(self, png, box):
        """«Abecedario»: al adoptar una terminal CON VENTANA (no la consola de texto, que ya se lee exacta; no Cisco ni
        Packet Tracer) con el indicador de su intérprete libre, aprende el dibujo de todas sus letras tecleando las líneas
        de `ABC` SIN Intro y borrándolas; desde entonces lo que se lee de ella (lo tecleado, la salida, `llegeix`, el
        indicador) se lee celda a celda, sin confundir 0 y O, 1 y l o 5 y S. Una vez por tamaño de letra y práctica; lo
        aprendido se guarda y, si ya lo sabía, basta la primera línea para comprobarlo. Nunca Intro ni Tab: si algo no sale
        como se espera, deja de aprender y se sigue como siempre. True si ha tecleado algo (la pantalla puede haber
        cambiado: hay que volver a mirar)."""
        ts, m = self.ts(), self.machine()
        if ts.get("abc_at") == box or ts.get("abc_try") == (box, self.i):
            return False
        reader = self._reader()
        if reader is None or self.on_pc() or self.os_kind() == "cisco" or ts["photo"] is None or not term.shell(ts["prompt"]):
            ts["abc_at"] = box
            return False
        g = reader.grid(png, box)
        if g and g.get("guess"):
            # Con el alto de la celda supuesto (pocos renglones a la vista: el Terminal de Windows 11 recién abierto, con
            # renglones en blanco en su cabecera, o tras un «cls») no se aprende nada: con la rejilla mal puesta, lo
            # aprendido no valdría. Se vuelve a probar en el paso siguiente, cuando haya más renglones a la vista.
            ts["abc_try"] = (box, self.i)
            return False
        ts["abc_at"] = box
        if not g or (g["cw"], g["ch"]) in ts.setdefault("abc", set()):
            return False
        ts["abc"].add((g["cw"], g["ch"]))
        end = ts["photo"].x + ts["photo"].pic.shape[1]                    # donde acaba el indicador
        free = g["cols"] - -(-(end - g["x0"]) // g["cw"]) - 2            # lo que cabe detrás sin llegar al borde
        lost = set(m.can_type("".join(ABC))) if hasattr(m, "can_type") else set()
        lines = ["".join(c for c in line if c not in lost) for line in ABC]
        chunks = [line[k:k + free] for line in lines for k in range(0, len(line), max(1, free))]
        if free < 8 or not chunks:
            return False
        quick = reader.knows(png, box) and all(c in reader.chars for c in chunks[0])
        snap = reader.snapshot()
        self.say("Compruebo la letra de esta terminal (no ejecuto nada)…" if quick else
                 "Aprendo la letra de esta terminal (unos segundos, no ejecuto nada)…")
        ref = png      # cómo está la terminal libre: antes de cada línea tiene que seguir así
        for n, chunk in enumerate(chunks):
            got, ref = self._abc_line(reader, box, g, chunk, ref, slow=n == 0 and ts["first"])
            if got == "teclado":      # no sale lo que se teclea: el teclado no es el que se cree y no se aprende nada
                reader.restore(snap)
                ts["abc"].discard((g["cw"], g["ch"]))      # (se repetirá cuando se corrija el teclado)
            if ref is None or got in ("teclado", "parar") or (quick and got == "exacta"):
                break
        return True

    def _abc_line(self, reader, box, g, chunk, ref, slow=False):
        """Una línea del abecedario: mirar (la terminal tiene que estar como `ref`, libre), teclearla sin Intro, mirar,
        aprender y borrarla. Devuelve (qué ha pasado, la terminal libre de después o None si no ha quedado limpia):
        "exacta" (ya la sabía), "aprendida", "no" (no sale entera: no se aprende), "teclado" (el lector lee otra cosa) o
        "parar" (la terminal no está como estaba, o lo tecleado no se ve donde toca: no se manda nada más)."""
        m = self.machine()
        before = self.guard()["png"]
        if not self._abc_same(ref, before, box, g):
            return "parar", ref      # la pantalla ya no es la terminal libre de antes: no se teclea nada
        m.release_keys()
        m.type(chunk, slow=slow)
        after = self.after_input(box)
        for k in range(3):      # la pantalla va con retraso
            chk = reader.check_typed(before, after, box, chunk)
            if chk["ok"] is not False or k == 2:
                break
            self.sleep(0.6)
            after = m.screenshot()
        span = chk["y"] is not None and term.changed_box(before, after, box)
        if not span or span[1] < chk["y"] - g["ch"] or span[3] > chk["y"] + g["ch"]:
            return "parar", ref      # no se ve en el renglón del indicador (o ha cambiado algo más): nada a ciegas
        got = "exacta" if chk["ok"] else "no" if chk["ok"] is False else "aprendida"
        if got == "aprendida":
            if self._abc_seen(after, chk, chunk, g):
                reader.learn(after, box, chk["y"], chunk, x=chk["left"])
            else:
                got = "teclado"
        return got, self._abc_clear(before, box, g)

    def _abc_seen(self, after, chk, chunk, g):
        """¿El lector de pantalla lee lo tecleado como lo que se quería teclear? Las letras y cifras (sin tilde), al menos
        el 90 %; y no se parece más a cómo saldría con el otro teclado (en las líneas con letras: los signos solos no se
        leen bien)."""
        x, y = chk["left"], chk["y"]
        seen = ocr.fold(term._read_band(after, (int(y - g["ch"] // 2), int(y + g["ch"] // 2), int(x),
                                                int(x + len(chunk) * g["cw"]) - 1)))
        want = ocr.fold(chunk)
        plain = ocr.fold("".join(c for c in chunk if c.isascii() and c.isalnum()))     # (las de tilde no las conoce)
        if len(plain) < 4:
            return True

        def like(a, b):
            return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()
        if like(plain, [c for c in seen if c.isascii() and c.isalnum()]) < 0.9:
            return False
        other = ocr.fold(term._other(chunk, self.machine().layout))
        return other == want or like(other, seen) <= like(want, seen)

    def _abc_same(self, a, b, box, g):
        """¿La terminal está igual en las dos capturas? (salvo el cursor, que parpadea, y la barra de desplazamiento)"""
        ch = term.changed_box(a, b, box)
        return ch is None or (ch[2] - ch[0] < g["cw"] + 2 and ch[3] - ch[1] < g["ch"] + 2)

    def _abc_clear(self, before, box, g):
        """Borra la línea tecleada (Escape en cmd y PowerShell; Ctrl+U en bash, zsh y fish) y comprueba que la terminal ha vuelto
        a como estaba. Si no: otro Escape en Windows, Ctrl+C en los demás (sale otro indicador libre). Devuelve la captura
        de la terminal limpia, o None si sigue sin estarlo."""
        ts, m = self.ts(), self.machine()
        self._kill_line()
        now = self.after_input(box)
        if self._abc_same(before, now, box, g):
            return now
        m.key("escape" if self._win_shell() else "ctrl+c")
        now = self.after_input(box)
        return now if self._abc_same(before, now, box, g) or ts["photo"].seen(now, box) else None

    def term_ready(self, mode=""):
        """Deja una terminal delante esperando una orden y devuelve `self.ts()`. Si no hay, la abre. Arregla lo que
        encuentra con UNA tecla cada vez, mirando su efecto antes de decidir otra cosa: avisos pegados al indicador →
        Intro; algo tecleado sin ejecutar → borrar el renglón; un paginador → q; el intérprete pidiendo más renglones
        o una pregunta que nadie contesta → Ctrl+C; un programa en segundo plano que ha escrito detrás del indicador →
        UN Intro. Con una petición de contraseña espera al alumno sin tocar nada. Sin `mode`, vale el del último paso
        `terminal` de esta máquina: tras `terminal "powershell"`, las órdenes van a una PowerShell y nunca a una cmd."""
        ts, m = self.ts(), self.machine()
        opened, fixes, busy, calm = False, {}, None, None
        want = mode or ts.get("want", "")
        got = self.__dict__.pop("_ai_prompt", None)      # el indicador que la IA ve libre (recover.ai_do): solo vale en
        if got and got[0] == self.i:                     # ESTE paso (lo tecleado mal se reescribe con otro term_ready)
            self._ai_prompt = got
        claim, seen = (got[1] if got and got[0] == self.i else ""), len(got or ()) > 2
        for _ in range(30):
            png = self.guard()["png"]
            if ts["photo"] and ts["box"] and not mode and ts["photo"].seen(png, ts["box"]):
                if self._grow(png, ts["box"]) or self._abc(png, ts["box"]):
                    continue      # (después de aprender, se vuelve a mirar)
                if self._tarde(ts, png):
                    continue      # (la orden de un paso anterior acabó tarde con su programa sin existir: ya arreglada)
                ts["png"] = png      # el indicador de siempre, en el último renglón y sin nada detrás: lista
                ts.pop("dejada", None)
                return ts
            box, rows, w = self._scan(png)
            mine = w is None and claim and box is not None and self._ai_sees(claim, rows)
            if mine:
                if not seen:
                    self.say(f"La IA ve el indicador «{claim[:60]}» libre: sigo con la orden.", "info")
                    self._ai_prompt = (self.i, claim, True)      # (se dice una vez)
                rows, w, seen = mine, "prompt", True
            if box is None or (w is None and not self._same_term(box) and not ts["tty"]):
                if opened:
                    seen, det = self._seen(want)
                    self.fail_step(f"No encuentro ninguna terminal en «{self._label()}»: {seen}.", motivo="sin_terminal", **det)
                self.open_terminal(want)
                opened = True
                continue
            last = rows[-1]["text"] if rows else ""
            if w is None and self.os_kind() == "cisco" and self._cisco_like(last):
                w = "prompt"
            if w == "question" and term.asks_secret(last):
                w = "password"      # (pide un secreto: la tarjeta de la contraseña de siempre, nunca la de decidir)
            fix = None
            if w == "prompt":
                if term.dirty(rows):
                    fix = "enter"      # un aviso del sistema pegado al indicador: un Intro deja uno limpio
                else:
                    self._learn(png, box, rows)
                    if want and self._wrong_kind(png, box, want):
                        if opened:
                            self.fail_step(f"He abierto la terminal ({want}) en «{self._label()}», pero no es la que pide el "
                                           f"guion: su indicador es «{last[:60]}». Ábrela tú.", motivo="sin_terminal",
                                           visto=last[:80])
                        self.open_terminal(want, other=True)
                        opened = True
                        continue
                    ts["launch"] = None      # la terminal abierta ya está confirmada
                    if self._grow(png, box) or self._abc(png, box):
                        continue
                    if self._tarde(ts, png):
                        continue
                    ts.pop("dejada", None)
                    return ts
            elif w == "leftover":
                fix = "line"
            elif w in ("pager", "more"):
                fix = "q"
            elif w == "input":
                if not fixes.get("ctrl+c"):
                    self.note(f"La terminal de «{self._label()}» seguía esperando el resto de una orden anterior («{last[:60]}»): "
                              "la he cancelado con Ctrl+C antes de escribir.")
                fix = "ctrl+c"
            elif w in ("sudo", "password", "login"):
                self.wait_student(f"«{self._label()}» pide una contraseña en la terminal. Escríbela allí; sigo sola." if w != "login" else
                                  f"Inicia sesión en la terminal de «{self._label()}»: escribe usuario y contraseña allí; sigo sola.",
                                  check=self._asked_gone(box, rows))
                continue
            elif w in ("yesno", "question"):
                left = ts.get("dejada")
                if left and left.get("contestada") and ocr.same(last.strip(), left["q"]):
                    raise core.con_motivo(core.NoRetry(
                        f"La terminal de «{self._label()}» sigue con «{left['cmd'][:50]}» (del paso {left['i'] + 1}): ya tiene "
                        f"su respuesta y aún no ha terminado. No la corto: ya ha hecho cosas y no se puede repetir."),
                        "terminal_ocupada", visto=last[:80])
                if self.os_kind() == "cisco" and "initial configuration dialog" in ocr.norm(last):
                    fix = "no"      # el diálogo inicial de un router nuevo: se contesta «no» (configurar a mano)
                elif self._pending_card(png, box, last, left):
                    continue      # (encargo «preguntas», B) la ha decidido la persona en su tarjeta: se vuelve a mirar
                else:
                    self.note(f"La orden anterior preguntaba «{last[:80]}» y el guion no contestaba: la he cancelado.")
                    fix = "ctrl+c"
            elif self.os_kind() == "cisco" and "press return" in ocr.norm(last):
                fix = "enter"      # «Press RETURN to get started!»
            elif rows and not term._body(rows) and (ts["tty"] or self.os_kind() == "cisco"):
                fix = "enter"      # la consola entera tapada de avisos del sistema: un Intro hace salir el indicador
            elif not fixes.get("bg") and calm == [r["text"] for r in rows] and self._bg_back(png, box, last):
                fix = "bg"      # lo de detrás del indicador lo ha escrito un programa lanzado con `&`: un Intro saca otro
            elif self._fit(box):
                continue      # (Windows) no se ve el indicador porque la ventana no cabe: maximizada, se vuelve a mirar
            else:      # sigue trabajando: se le da un poco de tiempo a que vuelva el indicador
                calm = [r["text"] for r in rows]
                busy = busy or time.time()
                if time.time() - busy > 8:
                    self.fail_step(f"La terminal de «{self._label()}» sigue ocupada: «{last[:80]}»." + (
                        f" (La IA dijo que veía libre el indicador «{claim[:60]}», pero en los últimos renglones de la "
                        "terminal no está, o no está libre.)" if claim else ""), motivo="terminal_ocupada", visto=last[:80])
                self.sleep(1)
                continue
            fixes[fix] = fixes.get(fix, 0) + 1
            if fixes[fix] > FIX_TRIES:
                self.fail_step(f"La terminal de «{self._label()}» no queda lista para escribir: su último renglón es «{last[:80]}».",
                               motivo="terminal_ocupada", visto=last[:80])
            if fix == "line":
                self._kill_line()
            elif fix == "no":
                m.type("no")
                m.enter()
            elif fix in ("enter", "bg"):
                m.enter()
            else:
                m.key(fix)
            self.after_input(box)
        self.fail_step(f"La terminal de «{self._label()}» no queda lista para escribir.", motivo="terminal_ocupada")

    def _pending_card(self, png, box, last, left):
        """(encargo «preguntas», B) Antes de teclear, la terminal espera la respuesta a una pregunta que no ha lanzado este
        paso: una que se dejó (`dejada`) o una de otra vez que se usó la app. Se decide igual que a mitad de una orden: si
        es de riesgo, o si su orden ya ha escrito cosas y no se puede repetir, la tarjeta de decidir (True: se vuelve a
        mirar la terminal; con «Cancelar la orden», antes Ctrl+C). Si no (no ha escrito nada, o se puede repetir), False:
        se cancela sola con Ctrl+C, como siempre (también la confirmación de antes de empezar, `term.asks_first`). Sin
        saber si ha escrito algo (su renglón ya no se ve), no se corta sola: como en `_unanswered`, lo que no se sabe no
        se da por hecho."""
        ask = last.strip()
        mine = left if left and ocr.same(ask, left.get("q", "")) else None
        ctx = term.ask_context(term.tail(png, box, 14))
        cmd = (mine or {}).get("cmd") or ctx["cmd"]
        nada = mine["nada"] if mine and "nada" in mine else ctx["nada"]
        risk = self._risk(cmd, ask, ctx["encima"])
        if not risk and (nada is True or term.asks_first(ask) or _orden_repetible(cmd)):
            return False      # (no había hecho nada: la confirmación de antes de empezar tampoco, como en `_unanswered`)
        k = mine["i"] if mine else None
        got = self._decide(cmd, ask, ctx["encima"], risk or YA_HIZO, box, owner=k, pending=True)
        if got == "cancel":
            self.machine().key("ctrl+c")
            self.after_input(box)
            self.note(f"Has cancelado «{(cmd or ask)[:50]}» con Ctrl+C" + (f" (del paso {k + 1})" if k is not None else "") +
                      ": sigo.")
        if got != "yo":
            self.ts().pop("dejada", None)
        return True

    def _tarde(self, ts, png):
        """(integridad, tarea 2) Antes de teclear la orden de este paso: si la de un paso anterior no había terminado a su
        tiempo («He seguido») y ahora la terminal está libre, se mira cómo acabó. Si su programa no existía
        (`term.command_missing`), se arregla AHORA, antes de teclear lo nuevo, con la misma receta del desatasco (la misma
        orden con el programa corregido, por su cerrojo); si no se puede, ese paso pasa de «hecho» a «no hecho» con su
        porqué. True si ha tecleado algo (hay que volver a mirar la terminal)."""
        late = ts.pop("sin_acabar", None)
        if not late or late["i"] == self.i or self.on_pc() or not ts.get("box"):
            return False
        k, cmd = late["i"], late["cmd"]
        out = self._read(late.get("sent"), png, cmd)
        miss = term.command_missing(cmd, out["text"]) if out.get("found") else None
        if not miss:
            return False
        import desatasco      # (dentro: el desatasco es del motor, que importa este archivo)
        det = {"no_existe": miss["prog"], "propone": miss.get("propone") or "", "instalar": miss.get("instalar") or ""}
        self.__dict__.setdefault("_sin_programa", {})[k] = dict(det, cmd=cmd)
        self.note(f"«{cmd[:50]}» (paso {k + 1}) ha acabado después de que siguiera: el programa «{miss['prog']}» no existe "
                  f"en la máquina («{miss['line'][:80]}»).", k)
        nada = term.ran_nothing(cmd, miss["prog"])
        hizo = "no hizo nada" if nada else "se quedó a medias"
        if det["instalar"]:
            return self._deshecho(k, f"Falta el programa «{miss['prog']}» en la máquina: se instala con "
                                     f"«{det['instalar'][:60]}». No lo instalo yo; «{cmd[:50]}» {hizo}.")
        new, why = self.orden_corregida(cmd, det) if k not in self.__dict__.setdefault("_tarde_hechos", set()) \
            else ("", "ya la corregí una vez")
        if not new:
            return self._deshecho(k, f"«{cmd[:50]}» {hizo}: el programa «{miss['prog']}» no existe en la máquina"
                                     + (f" (no la corrijo sola: {why})." if why else "."))
        self._tarde_hechos.add(k)
        self.say(f"La orden del paso {k + 1} estaba mal escrita («{miss['prog']}» no existe en la máquina): antes de seguir, "
                 f"la tecleo corregida, «{new[:80]}».", "warn")
        here = self.i
        try:
            self.i = k      # (la orden corregida es la del paso k: su salida, su revisión y sus avisos van a él)
            self._exec(new)
        except vmlib.VMError as e:
            self.i = here
            return self._deshecho(k, f"«{new[:50]}», la orden corregida del paso {k + 1}, tampoco ha salido: {e}")
        finally:
            self.i = here
        self.swap[k] = new
        self.__dict__.setdefault("_corregidas", {})[k] = new
        self.note(f"La orden estaba mal escrita: he tecleado «{new[:80]}» en vez de «{cmd[:50]}».", k)
        return True

    def _deshecho(self, k, msg):
        """El paso `k` contaba como hecho y no lo está: pasa a «no hecho» con su porqué (en el resumen, en la página, en el
        Word y en el registro). True: la terminal se vuelve a mirar."""
        if k in self.done_steps:
            self.done_steps.remove(k)
        if not any(f.get("i") == k for f in self.failed):
            self.failed.append(self.no_hecho(k, msg, "orden_fallida"))
        self.say(f"Paso {k + 1}: {msg} Lo cuento como no hecho.", "error", k)
        return True

    def _ai_sees(self, said, rows):
        """Los renglones hasta el indicador que la IA dice ver libre (`reintenta "indicador"`), si es verdad: es uno de
        los 3 últimos renglones (comparado como lo confunde el lector), acaba como un indicador y sin nada tecleado
        detrás, no pide nada (contraseña, sí/no) y lo de debajo no es texto de la consola alineado a su margen
        izquierdo (es algo pintado encima). Si no, None: no se fía a ciegas."""
        said = _prompt_text({"text": said})
        sp = term._split(said)
        if not re.search(r"[$#>%\]❯»λ]$", said) or (sp and term._clean_rest(sp[1])) or term._ask(said):
            return None
        for k in range(len(rows) - 1, max(-1, len(rows) - 4), -1):
            text = _prompt_text(rows[k])
            if not ocr.same(text, said) or term._ask(text) or term.waiting([rows[k]]) not in ("prompt", None):
                continue
            margin = min(r["x"] for r in rows[:k + 1])
            if any(r["x"] - margin <= max(24, 3 * r["h"]) for r in rows[k + 1:]):
                return None      # debajo sigue la consola: la orden no ha terminado
            return rows[:k + 1]
        return None

    def _win(self, png, box):
        """(x0, ancho) de la ventana de la terminal: la de delante si la contiene, si no el propio rectángulo."""
        f = gui.front(png)
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        b = f["box"] if f and f["box"][0] <= cx <= f["box"][2] and f["box"][1] <= cy <= f["box"][3] else box
        return b[0], b[2] - b[0]

    def _grow(self, png, box):
        """Una terminal con ventana en un escritorio Linux que no está a toda la pantalla se agranda antes de teclear
        nada: si no, la salida larga empuja el indicador por debajo del borde (QTerminal de Kali se abre saliéndose de la
        pantalla) y ya no se sabe si la orden ha terminado. UNA vez Super+Flecha arriba y se vuelve a medir; si ha encogido
        (la tecla es de ida y vuelta: ya estaba agrandada), otra vez. Nunca Alt+F10 (deja «3~» tecleado) ni doble clic.
        True si ha pulsado algo: la caja, la foto del indicador y el abecedario se vuelven a tomar."""
        ts, m = self.ts(), self.machine()
        tried = ts.setdefault("grown", [])
        if ts["tty"] or self.on_pc() or self.os_kind() in ("windows", "cisco") or box in tried or len(tried) >= 2:
            return False
        tried.append(box)
        width = term._img(png)[1].shape[1]
        x, w = self._win(png, box)
        if x <= 0.15 * width and w >= 0.8 * width:
            return False      # ya está a (casi) toda la pantalla

        def press():
            m.key("super+Up")
            self.after_input()
            now = self.guard()["png"]
            new = term.area(now, None, self.os_kind())
            return self._win(now, new) if new else (x, w)
        x2, w2 = press()
        if w2 < w - 20:      # ha encogido: estaba agrandada y la tecla la ha restaurado
            x2, w2 = press()
        if not (w2 >= w + 20 and x2 <= x + 5):
            self.note("No he podido agrandar la ventana de la terminal: si la salida es larga puede quedar escondida.")
        ts.update(box=None, photo=None, prompt="", at=None, abc_at=None)      # ha cambiado de sitio y de tamaño
        return True

    def _bg_back(self, png, box, last):
        """¿La terminal está libre y lo que hay detrás del indicador lo ha escrito un programa en segundo plano? Hace
        falta saber que hay uno (la app lanzó aquí una orden con `&`, o se ve su aviso «[1] 4777») y ver, ya en
        calma, un indicador con texto detrás o debajo que no es la última orden de la app (esa aún podría estar
        trabajando). El indicador se busca en toda la terminal (`BG_ROWS` renglones), no solo abajo: un programa de
        ventana suelta muchos avisos y lo deja muy arriba (X6, «gnome-calculator &»); si ni se ve (los avisos lo han
        sacado de la pantalla), basta con que la última orden de la app acabara en «&»: esa volvió enseguida. Nunca si
        lo último parece una pregunta o una petición, ni si detrás del indicador algo pide una contraseña, un sí o un
        no, o es un paginador."""
        if re.search(r"[:?>\]#$]\s*$", last):
            return False
        ts = self.ts()
        sent = str(ts.get("sent") or "")
        amp = bool(re.search(r"(?<!&)&\s*$", sent))      # la última orden de la app iba a segundo plano
        texts = [r["text"] for r in term.tail(png, box, BG_ROWS)]
        if not ts.get("bg") and not amp and not any(re.fullmatch(r"\[\d+\]\+?\s+\d+", t.strip()) for t in texts):
            return False
        at = [i for i, t in enumerate(texts) if term._split(t)]
        after = texts[at[-1] + 1:] if at else texts
        if any(_asks(t) for t in after):
            return False      # algo espera una respuesta: un Intro la contestaría
        if not at:
            return amp
        if at[-1] == len(texts) - 1:
            return False
        if amp:
            return True      # (lo de detrás es del programa: la orden con «&» ya devolvió el indicador)
        rest, cmd = ocr.fold(term._split(texts[at[-1]])[1]), ocr.fold(sent)
        return not (rest and cmd and (cmd.startswith(rest) or rest.startswith(cmd)))

    def open_terminal(self, mode="", other=False):
        """Abre una terminal (paso `terminal`). Consola de texto: no hay nada que abrir. Windows: si ya hay una a la vista,
        se usa (`_use_visible`; no con `other`: la de delante no es la que pide el guion); si no, Win+R, «cmd» o
        «powershell», Intro (Ctrl+Mayús+Intro con `admin`: el aviso de administrador lo atiende `guard`) y, solo si así no
        se ha podido lanzar, el buscador de Inicio y el menú de Win+X (`_open_plan_b`). GNOME y XFCE: Ctrl+Alt+T y, si a los 15 s
        no hay indicador, la tecla Super, «terminal», Intro. Nunca otra encima de una que ya se ha abierto y aún no enseña
        su indicador (`launch`, `_appeared`). Si no lo consigue, el fallo dice lo que se ve (`_seen`)."""
        m, kind, ts = self.machine(), self.os_kind(), self.ts()
        if kind == "cisco":
            self.fail_step("En Packet Tracer la consola de un aparato se abre con pc_obre.", motivo="sin_terminal")
        png = self.guard()["png"]
        if glyphs.console_text(png) is not None:
            return
        ts.update(box=None, photo=None, open=False, prompt="", at=None, grown=[], who0=None, hops=0)      # la que se abra será otra
        self.__dict__.pop("_waited", None)
        launch = ts.get("launch")
        if launch and launch["mode"] == mode and self._appeared(launch["png"], png):
            # la que se lanzó antes SÍ se abrió, aunque aún no se haya visto su indicador: nunca otra encima
            if self._wait_prompt(10, mode):
                return
            seen, det = self._seen(mode)
            self.fail_step(f"Ya he abierto una terminal{f' ({mode})' if mode else ''} en «{self._label()}», pero no consigo "
                           "ver que esté lista para escribir" + (" ni que sea la que pide el guion" if mode else "") +
                           f". No abro otra encima: mírala tú. Lo que veo: {seen}.", motivo="sin_terminal", **det)
        if kind == "windows" and not other and self._use_visible(png, mode):
            return
        ts["launch"] = {"mode": mode, "png": png}
        self.say(f"Abro una terminal en «{self._label()}».")
        if kind == "windows":
            if self._open_windows(mode, png):
                return
        else:
            m.key("ctrl+alt+t")
            if self._wait_prompt(15, mode):
                return
            base = m.screenshot()
            m.key("super")
            if vmlib.changed_share(base, self.after_input()) < 0.05:      # no se ha abierto el buscador
                self.fail_step(f"No se abre ninguna terminal en «{self._label()}» (ni con Ctrl+Alt+T ni con el buscador de "
                               "la tecla Super). No escribo nada para no teclear donde no toca: ábrela tú.",
                               motivo="sin_terminal")
            m.type("terminal")
            self.sleep(2.5)      # el buscador tarda en enseñar los resultados
            if not self._term_listed(self.look(fresh=True)["items"], m.size()[1]):
                m.key("escape")
                m.key("escape")
                self.fail_step(f"En el buscador de «{self._label()}» no sale ninguna terminal: no pulso Intro para no "
                               "teclear donde no toca. Ábrela tú.", motivo="sin_terminal")
            m.enter()
            if self._wait_prompt(15, mode):
                return
        seen, det = self._seen(mode)
        self.fail_step(f"No he conseguido abrir una terminal en «{self._label()}»: {seen}.", motivo="sin_terminal", **det)

    def _open_windows(self, mode, before):
        """Windows: Win+R, el nombre e Intro. Las otras vías (`_open_plan_b`) solo si así no se ha podido LANZAR nada: el
        cuadro «Ejecutar» no sale, o sigue ahí después del Intro. Si se cierra con el Intro, la terminal se ha lanzado
        aunque aún no se vea (una máquina lenta, o una ventana que no se reconoce): otra por otra vía quedaría encima. True
        si queda una terminal lista."""
        m = self.machine()
        what = "powershell" if "powershell" in mode else "cmd"
        m.key("win+r")
        self.after_input()
        if self._wait_text(RUN_BOX, 8):
            m.type(what)
            self.after_input()
            if "admin" in mode:
                m.key("ctrl+shift+return")
            else:
                m.enter()
            if self._wait_prompt(25, mode):
                return True
            if self._appeared(before, self.guard()["png"]) or not self._run_box_open():
                return False      # se ha lanzado (o algo se ha abierto, aún sin su indicador): nada más encima
        m.key("escape")
        self.after_input()
        return self._open_plan_b(mode, what)

    def _run_box_open(self):
        """¿Se ve el cuadro «Ejecutar» (su título y su «Abrir:»)? Lee la pantalla: solo cuando algo ya ha fallado."""
        items = self.look(fresh=True)["items"]
        return bool(ocr.find(items, RUN_BOX) and ocr.find(items, r"Abrir|Open|Obr"))

    def _open_plan_b(self, mode, what):
        """Otras vías para abrir una terminal en Windows, SOLO cuando con Win+R no se ha podido lanzar nada: el buscador de
        Inicio (la tecla Windows, el nombre e Intro, o Ctrl+Mayús+Intro con `admin`) y el menú de Win+X (su «Terminal»,
        que abre una PowerShell: no vale si no se pide una PowerShell). Nadie las ha visto aún en un Windows 11 de verdad:
        cada tecla se comprueba leyendo la pantalla antes de la siguiente y, si no sale lo esperado, Escape y fuera. Solo
        cuenta lo que ha salido con la tecla (`_new_items`: no un «Windows PowerShell» que ya estaba en otra ventana). Una
        vez lanzada por una vía, no se prueba la siguiente: quedarían dos ventanas. True si queda una terminal lista."""
        m, admin = self.machine(), "admin" in mode
        base = self.guard()["png"]
        m.key("win")
        if vmlib.changed_share(base, self.after_input()) >= 0.05:      # se ha abierto Inicio
            m.type(what)
            self.sleep(2)      # el buscador tarda en enseñar los resultados
            app = self._app_listed(self._new_items(base, self.look(fresh=True)["items"]), what)
            if app:
                self.say(f"Con Win+R no se ha abierto ninguna terminal: la abro desde el buscador de Inicio («{app}»).", "warn")
                if admin:
                    m.key("ctrl+shift+return")
                else:
                    m.enter()
                return self._wait_prompt(25, mode)
            self._escape_from(base)
        if "powershell" not in mode:
            return False      # «Terminal» abre una PowerShell, y el guion pide una cmd (o no dice cuál: Win+R abre una cmd)
        base = self.guard()["png"]
        m.key("win+x")
        self.after_input()
        hit = self._winx_entry(self._new_items(base, self.look(fresh=True)["items"]), admin)
        if not hit:
            self._escape_from(base)
            return False
        self.say(f"Con Win+R no se ha abierto ninguna terminal: la abro desde el menú de Win+X («{hit['text'].strip()}»).",
                 "warn")
        m.click(int(hit["x"] + hit["w"] / 2), int(hit["y"] + hit["h"] / 2))
        return self._wait_prompt(25, mode)

    def _escape_from(self, base):
        """Cierra lo que haya abierto una tecla de las otras vías (Inicio, Win+X): Escape y, si la pantalla aún no ha
        vuelto a como estaba (`base`), otro."""
        m = self.machine()
        m.key("escape")
        if vmlib.changed_share(base, self.after_input()) >= 0.05:
            m.key("escape")
            self.after_input()

    @staticmethod
    def _new_items(base, items):
        """De los textos que se ven ahora (`items`), los que NO estaban, en el mismo sitio, en la captura `base` (la de
        antes de pulsar la tecla): lo que ha sacado la tecla. Lee `base`: solo en las otras vías, cuando algo ya ha fallado."""
        old = [(ocr.fold(it["text"]), it["x"], it["y"]) for it in ocr.read(base)]
        return [it for it in items if not any(t == ocr.fold(it["text"]) and abs(x - it["x"]) <= 20 and abs(y - it["y"]) <= 20
                                              for t, x, y in old)]

    @staticmethod
    def _app_listed(items, what):
        """El resultado del buscador de Inicio que abre `what` («Windows PowerShell»; para cmd, «Símbolo del sistema»), o
        None. Lo tecleado en el campo de búsqueda («powershell», «cmd») no cuenta."""
        names = ("windows powershell",) if what == "powershell" else ("simbolo del sistema", "command prompt",
                                                                       "simbol del sistema")
        for it in items:
            t = ocr.fold(it["text"])
            if any(ocr.fold(n) in t for n in names):
                return it["text"].strip()
        return None

    @staticmethod
    def _winx_entry(items, admin):
        """La entrada del menú de Win+X que abre una terminal: «Terminal» o «Windows PowerShell», con «(Administrador)»
        detrás si `admin` y sin él si no. None si no se ve."""
        for it in items:
            t = ocr.norm(it["text"]).strip()
            m = re.fullmatch(r"(terminal|windows powershell)( \((administrador|admin|administrator)\))?", t)
            if m and bool(m.group(2)) == admin:
                return it
        return None

    def _use_visible(self, png, mode):
        """(Windows) Antes de abrir otra: si a la vista hay una ventana con aspecto de terminal (un fondo liso con renglones
        de texto alineados a la izquierda, aunque no se haya podido leer su indicador), un clic en su barra de arriba, en
        un sitio que no cambia nada (`_safe_spot`), y unos segundos a ver si sale su indicador. True si queda lista."""
        box = term.area(png, None, "windows")
        if box is None or box[1] < 20:
            return False      # (sin nada encima de la caja no hay barra donde hacer clic)
        self.say("Hay una ventana que parece una terminal: la pongo delante antes de abrir otra.")
        self.machine().click(*self._safe_spot(box))
        self.after_input()
        if self._wait_prompt(4, mode):
            return True
        return self._fit(box) and self._wait_prompt(4, mode)

    def _fit(self, box):
        """(Windows) Una terminal que llega hasta abajo de la pantalla sin estar maximizada puede tener su indicador
        escondido por debajo del borde o de la barra de tareas: UNA vez por ventana, Windows+Flecha arriba (la maximiza;
        en Windows no es de ida y vuelta). True si la ha pulsado: la caja y la foto del indicador se vuelven a tomar."""
        ts = self.ts()
        if self.os_kind() != "windows" or self.on_pc():
            return False
        w, h = self.machine().size()
        done = ts.setdefault("fit", [])
        # (ya maximizada: arriba a la izquierda, o de todo el ancho, aunque con la letra al 150 % empiece más abajo)
        if box[3] < h - 60 or (box[0] <= 10 and (box[1] <= 60 or box[2] >= w - 10)) or (box[0], box[1]) in done:
            return False
        done.append((box[0], box[1]))
        self.say("La ventana de la terminal no cabe en la pantalla: la maximizo (Windows+Flecha arriba) para ver su "
                 "indicador.")
        self.machine().key("win+up")
        self.after_input()
        ts.update(box=None, photo=None, prompt="", at=None, abc_at=None)
        return True

    @staticmethod
    def _safe_spot(box):
        """Dónde hacer clic para dar el teclado a una ventana de Windows sin cambiar nada: en su barra de arriba, cerca de
        la izquierda (sobre el título de la pestaña del Terminal de Windows, o el título de la consola clásica). Ni en el
        centro (en una ventana estrecha caen ahí el «+» y la «v» de las pestañas nuevas) ni más a la derecha (la «x» que
        cierra la pestaña), ni en el icono del todo a la izquierda (abre el menú de la ventana)."""
        return box[0] + min(60, (box[2] - box[0]) // 4), max(2, box[1] - 14)

    def _appeared(self, before, now):
        """¿Desde la captura `before` (la de antes de lanzarla) ha aparecido una ventana? Vale que se vea una terminal cuyo
        rectángulo ha cambiado mucho, y también, sin reconocerla (el incidente de Windows 11: no se reconocía y se abría
        otra encima, una por intento), que haya cambiado una zona grande de la pantalla, del tamaño de una ventana (el
        cuadro «Ejecutar», más pequeño, no basta). Para esa zona vale cualquier cambio de gris, por poco que sea: una
        terminal negra sobre un escritorio oscuro apenas cambia de color (las capturas de la máquina no tienen ruido)."""
        a, b = term._img(before)[1], term._img(now)[1]
        if a.shape != b.shape:
            return True
        step = np.abs(a.astype(np.int16) - b)
        big = step > 3
        if big.mean() >= 0.12 and (big.mean(axis=1) >= 0.15).sum() >= 120 and (big.mean(axis=0) >= 0.15).sum() >= 200:
            return True
        diff = step > 30
        box = term.area(now, None, self.os_kind())
        if box is None:
            return False
        x0, y0, x1, y1 = box
        return float(diff[y0:y1, x0:x1].mean()) >= 0.3

    @staticmethod
    def _term_listed(items, height):
        """¿Entre los resultados del buscador de GNOME sale una terminal («Terminal», «Consola», «Konsole», «XTerm»)? El
        renglón de arriba del todo es el propio campo de búsqueda (con «terminal» tecleado) y no cuenta."""
        keys = tuple(ocr.fold(w) for w in ("termin", "consol", "konsol", "xterm"))
        return any(ocr.fold(it["text"]).startswith(keys) and it["y"] >= 0.15 * height for it in items)

    def _wait_text(self, text, secs):
        """¿Sale `text` en la pantalla antes de `secs` segundos?"""
        end = time.time() + secs
        while True:
            if ocr.find(self.look(fresh=True)["items"], text):
                return True
            if time.time() > end:
                return False
            self.sleep(1)

    def _wait_prompt(self, secs, mode=""):
        """Espera a que haya una terminal con su indicador (y, con `mode`, que sea la pedida). Mientras la pantalla siga
        cambiando (la terminal arranca, escribe su cabecera), o se vea una ventana aún vacía, el plazo no corre, hasta un tope de `WAIT_CAP` s: un arranque
        lento no es una terminal que no ha salido. Lo esperado queda en `_waited` (para el aviso, `_seen`)."""
        start = last = time.time()
        end, prev, moving = start + secs, None, False
        while time.time() < end:
            png = self.guard()["png"]      # (el aviso de administrador de Windows lo atiende guard)
            box, rows, w = self._scan(png)
            if box and w == "prompt":
                self._learn(png, box, rows)
                if not mode or not self._wrong_kind(png, box, mode):
                    self.ts()["launch"] = None      # la terminal abierta ya está confirmada
                    return True
            now = time.time()
            # (el cursor solo no es un cambio; una ventana aún vacía, sin un solo renglón, es una terminal que arranca)
            moving = (box is not None and not rows) or (prev is not None and vmlib.changed_share(prev, png) >= 0.002)
            if moving:
                end = min(start + WAIT_CAP, end + now - last)
            prev, last = png, now
            self.sleep(1)
        self._waited = (int(time.time() - start), moving)
        return False

    def _seen(self, mode=""):
        """Para el aviso de un fallo al abrir la terminal: lo que se ve AHORA, en llano, y su detalle para
        `core.con_motivo` (rectángulo, último renglón leído, qué espera, segundos esperados y si la pantalla seguía
        cambiando). Lee la pantalla: solo se llama cuando algo ya ha fallado."""
        try:
            png = self.machine().screenshot()
            box, rows, w = self._scan(png)
        except vmlib.VMError:
            return "no puedo mirar la pantalla", {}
        det = {}
        launch = self.ts().get("launch")
        if box is None and launch and self._appeared(launch["png"], png):
            said = "ha aparecido una ventana nueva, pero no la reconozco como una terminal"
            det = {"ventana_nueva": True}
        elif box is None:
            said = "no veo ninguna ventana que parezca una terminal"
        else:
            last = term._text(rows[-1]).strip() if rows else ""
            size = f"{box[2] - box[0]}×{box[3] - box[1]}"
            det = {"caja": size, "visto": last[:80], "espera": w or ""}
            said = "veo una ventana" + (f" cuyo último renglón es «{last[:60]}»" if last else " sin texto")      # (el
            # tamaño, en píxeles, solo en el detalle: al alumno no le dice nada)
            if w == "prompt" and mode:
                said += f", pero no es la terminal que pide el guion ({mode})"
            elif last and w != "prompt":
                said += ", que no es el indicador de una terminal lista para escribir"
        waited = self.__dict__.get("_waited")
        if waited and waited[0]:
            said += f"; he esperado {waited[0]} s" + (" y aún parecía estar abriéndose" if waited[1] else "")
            det.update(segundos=waited[0], cambiando=waited[1])
        return said, det

    # ---------------------------------------------------------------- escribir

    def _typed(self, before, text, box):
        """Lo que dice `term.typed` de lo recién tecleado. La pantalla va con retraso: un veredicto malo se vuelve a
        mirar hasta 3 veces (cada 0,6 s) antes de darlo por bueno. Devuelve (veredicto, captura)."""
        m = self.machine()
        png = self.after_input(box)
        for k in range(3):
            res = term.typed(before, png, text, m.layout, box, self._reader())
            if res["verdict"] in ("duda", "no") and getattr(m, "host", False):
                res = self._typed_zone(res, png, text)
            if res["verdict"] in ("ok", "otro", "mayus") or k == 2:
                return res, png
            self.sleep(0.6)
            png = m.screenshot()

    def _typed_zone(self, res, png, text):
        """(HR-20, visto de verdad en Packet Tracer 9) La letra de sus consolas es fina y lleva pegado el cursor, una
        barra: leído el renglón suelto, el lector lo toma por una letra más («enable» → «enablem») y la orden no se
        ejecutaba nunca. Leída la zona entera al doble de tamaño sale bien (`pc_rows`): si ahí el último renglón es el
        indicador y detrás justo `text` (como mucho con la barra del cursor leída como una raya), está bien escrito.
        Solo en ventanas de este ordenador: en las máquinas manda el lector exacto."""
        try:
            rows = self.pc_rows(png, 2)
        except Exception:  # noqa: BLE001  (sin esa segunda lectura, vale la primera)
            return res
        if not rows or not text.strip():
            return res
        last = term._bare(rows[-1]["text"])
        sp = term._split(last)
        if not sp:
            return res
        seen, want = ocr.fold(sp[1]), ocr.fold(text)
        if want and (seen == want or seen == want + ocr.fold("|")):
            return dict(res, verdict="ok", score=1.0, seen=text.strip(), exact=False, short=False)
        return res

    def _put(self, text, slow=False, retype=None):
        """Teclea `text` donde está el cursor de la terminal y comprueba que ha salido tal cual, SIN Intro. Si sale como
        con el otro teclado o con las mayúsculas cambiadas lo corrige y lo recuerda; si sale mal, borra el renglón y lo
        repite (despacio a partir del tercer intento); si no sale nada, un clic para dar el teclado a la terminal.
        `retype()` se llama antes de cada intento (deja la terminal lista; devuelve la captura de antes).
        (R13) Una orden larga que sigue en el renglón de debajo se comprueba entera, juntando sus renglones
        (`_wrapped_seen`) y con los dos lectores a la vez (`_exact_seen`, `_alike`): se perdona lo que confunde un lector
        (un espacio que se come, una letra parecida), nunca lo que deja una tecla perdida o de más (una comilla, una
        Mayús, un espacio, una tilde). También cuando `term.typed` dice «ok» sin que el lector exacto lo haya comprobado
        letra a letra (ese «ok» compara sin mayúsculas, tildes, comillas ni espacios). Lo mal escrito se reescribe como
        mucho `REWRITES` veces: luego, fallo llano y sin repetir el paso (borrar y reescribir sin fin no lo arregla). Si lo
        único que no cuadra son mayúsculas o tildes que nadie ha podido ver bien, el fallo dice eso, no que sale mal (P4).
        Devuelve la captura con el texto escrito; si no lo consigue, el paso falla (nunca se pulsa Intro)."""
        m, ts = self.machine(), self.ts()
        flipped = clicked = False
        rewrites = 0
        res = {"verdict": "nada", "seen": ""}
        for attempt in range(5):
            before = retype() if retype else m.screenshot()
            box = ts["box"]
            m.release_keys()
            m.type(text, slow=slow or attempt >= 2)
            res, after = self._typed(before, text, box)
            v = res["verdict"]
            if v == "ok" and (res.get("exact") or ts.get("tty")):
                return after
            if v in ("ok", "duda", "no"):      # (R13) ¿es una orden larga partida en dos renglones, y entera está bien?
                # (un «ok» que no ha comprobado el lector exacto letra a letra compara sin mayúsculas, tildes, comillas
                # ni espacios: en una orden larga también se mira entera con los dos lectores)
                seen = self._wrapped_seen(after, box, text, one=v == "ok")
                if v == "ok" and "\n" not in seen:      # (cabe en un renglón: lo de detrás del indicador, o nada)
                    blind = self._unseen(before, after, box, text, seen)
                    if not blind:
                        return after
                    v = "duda"      # (P4) una orden de un renglón con una tilde o una Mayús que nadie ha visto
                    res, seen = dict(res, verdict=v, seen=blind[0], spot=blind[1], blind=True), ""
                if seen:
                    exact = self._exact_seen(before, after, box, text)
                    if _alike(seen, text, exact, cells=bool(ts.get("tty"))):
                        if v != "ok":
                            self.say(f"«{text[:50]}» ocupa más de un renglón de la terminal: juntando los renglones, está "
                                     "bien escrita.", "info")
                        return after
                    # para el aviso, la lectura que enseña la orden entera: en la consola, la suya (exacta); en una
                    # ventana, la del exacto si la cubre entera y la ve sin dudas; si no, la del lector de pantalla
                    whole = (isinstance(exact, str) and len(exact.strip()) >= len(text.strip()) - 2
                             and glyphs.UNKNOWN not in exact and exact.strip() != text.strip())
                    v = "duda" if v == "ok" else v
                    shown, spot = (exact.strip(), None) if whole and not ts.get("tty") else \
                        (seen.strip(), None) if ts.get("tty") else _show(seen, text, spaced=exact is not None)
                    res = dict(res, verdict=v, seen=shown, spot=spot,
                               blind=_alike(seen, text, exact, cells=bool(ts.get("tty")), blind_ok=True))
            if v == "nada":      # lo tecleado no ha llegado a la terminal: sin borrar a ciegas, se le da el teclado
                if clicked:
                    break
                clicked = True
                self._focus(box)
                continue
            self._kill_line()      # mal escrito: se borra (nunca se ejecuta) y se vuelve a escribir
            self.after_input(box)
            if v == "otro" and not flipped and not getattr(m, "host", False):
                flipped = True
                m.layout = "us" if m.layout == "es" else "es"
                core.kb_save(m.name, m.layout)
                ts.pop("abc_at", None)      # con el teclado bueno, el abecedario de esta terminal se puede hacer ya
                self.note(f"«{m.name}» tiene el teclado en {'inglés' if m.layout == 'us' else 'español'}, no el elegido en «Tus "
                          "datos y teclado»: lo he cambiado solo para esa máquina y lo recordaré.")
            elif v == "mayus":
                m.key("capslock")
                self.after_input(box)
                self.say("La máquina tenía las mayúsculas bloqueadas: las he quitado.", "warn")
            elif v in ("duda", "no"):
                rewrites += 1
                if rewrites > REWRITES:
                    break
            elif attempt >= 3:
                break
        if res["verdict"] == "nada":
            self.fail_step(f"He tecleado «{text[:50]}» y no ha salido en la terminal de «{self._label()}»: el teclado no llega "
                           "a la terminal.", motivo="sin_foco")
        want, got = _where(text, res["seen"], spot=res.get("spot"))
        msg = f"No consigo escribir bien «{want}» en «{self._label()}»: en la terminal se ve «{got}»."
        if res["verdict"] in ("duda", "no") and res.get("blind"):
            # (R13, P4) lo único que no cuadra son mayúsculas o tildes que el lector de pantalla no distingue y el exacto
            # no ha podido ver: puede estar bien, pero nadie lo ha comprobado, y eso se dice así
            raise core.con_motivo(core.NoRetry(
                f"No puedo comprobar que «{want}» esté bien escrita en «{self._label()}»: en la terminal se lee «{got}» y no "
                f"puedo distinguir si lleva bien las mayúsculas y las tildes. La he escrito {REWRITES + 1} veces sin poder "
                "comprobarla: no la ejecuto."), "sin_foco", visto=got[:80])
        if res["verdict"] in ("duda", "no"):      # (R13) ya se ha reescrito `REWRITES` veces: repetir el paso no lo arregla
            raise core.con_motivo(core.NoRetry(f"{msg} La he escrito {REWRITES + 1} veces y no sale igual: no la ejecuto."),
                                  "sin_foco", visto=got[:80])
        self.fail_step(msg, motivo="sin_foco", visto=got[:80])

    def _wrapped_seen(self, png, box, text, one=False):
        """(R13) Lo que se ve tecleado cuando la orden no cabe en un renglón y sigue en los de debajo: lo de detrás del
        último indicador y sus renglones de continuación, juntos. En la consola de texto (que se lee exacta y a paso fijo
        de 8 px) cada corte lleva los espacios que caen en él, contados por dónde acaba un renglón y empieza el siguiente;
        en una ventana, un «\\n» (el lector de pantalla no ve los espacios de los bordes). "" si la orden cabe en un renglón
        (entonces vale lo de siempre, `term.typed`; con `one`, lo de detrás del indicador de ese renglón) o no se ve dónde
        empieza (el indicador con el principio detrás)."""
        if box is None:
            return ""
        rows = term.tail(png, box, 8)
        bare = [term._bare(r["text"]) for r in rows]
        start = ocr.fold(text)[:6]
        for k in range(len(rows) - 1, -1, -1):
            sp = term._split(bare[k])
            if not sp:
                continue
            if not start or not ocr.fold(sp[1]).startswith(start) or (k == len(rows) - 1 and not one):
                return ""
            if k == len(rows) - 1:
                return sp[1] if self.ts().get("tty") else term._strip_cursor(sp[1], text)
            if not self.ts().get("tty"):      # (el cursor de detrás, leído como «I», «|» o «█»; la consola se lee exacta)
                return "\n".join([sp[1]] + bare[k + 1:-1] + [term._strip_cursor(bare[-1], text)])
            c0 = -(-int(box[0]) // 8)
            cols, out = int(box[2]) // 8 - c0, sp[1]
            for up, down, part in zip(rows[k:], rows[k + 1:], bare[k + 1:]):
                end = int(up["x"]) // 8 - c0 + len(up["text"].strip())      # (donde acaba la tinta del de arriba)
                out += " " * (max(0, cols - end) + max(0, int(down["x"]) // 8 - c0)) + part
            return out
        return ""

    def _unseen(self, before, after, box, text, one):
        """(R13, P4) Una orden de UN renglón (`one`: lo que lee el lector de pantalla detrás del indicador) a la que
        `term.typed` da «ok» sin el lector exacto (ese «ok» compara sin mayúsculas ni tildes): ¿lo único que la distingue
        de lo leído son letras que también deja el teclado (`_slip`: «Videos» por «Vídeos», «salida» por «Salida») y que
        el exacto no ha visto bien? Entonces (lo leído, sitio) para el aviso. None si no (el «ok» vale: lo demás lo
        decide `term.typed`, como siempre)."""
        rows = _align(one.strip(), text.strip(), "lector") if one.strip() else None
        if not rows or not rows[2]:
            return None
        exact = self._exact_seen(before, after, box, text)
        if _alike(one, text, exact) or not _alike(one, text, exact, blind_ok=True):
            return None
        return _show(one, text, spaced=exact is not None)

    def _exact_seen(self, before, after, box, text):
        """(R13) Para `_alike`: lo que el lector exacto (celda a celda) ve tecleado. Si dice que NO es `text`, su lectura
        (con «�» al final si ve una tecla de más, que en su lectura no sale). Si ve las celdas en su sitio, `text` con
        «�» en las letras que no ha podido confirmar (todas, si alguna se parece a otra letra que ya conoce): así solo
        vale como vista una letra que ha comprobado de verdad. None si no hay lector exacto (la consola de texto ya se
        lee exacta) o no ha podido mirar (no ve la rejilla, aún no conoce la letra de esta terminal)."""
        reader = self._reader()
        if reader is None or box is None:
            return None
        try:
            chk = reader.check_typed(before, after, box, text)
        except Exception:  # noqa: BLE001  (una captura rara: sin esa opinión, decide el lector de pantalla)
            return None
        if chk.get("ok") is False:
            seen = (chk.get("seen") or "").rstrip()
            return seen + glyphs.UNKNOWN if "sobra" in (chk.get("why") or "") else seen
        if chk.get("ok") is True:
            return text.strip()
        if "unsure" in chk:
            blind = chk.get("unsure")
            return "".join(c if c == " " or (blind is not None and i not in blind) else glyphs.UNKNOWN
                           for i, c in enumerate(text)).strip()
        return None

    def _focus(self, box):
        """Da el teclado a la terminal con un clic en un sitio que no cambia nada: en Windows, la barra de título (un clic
        dentro de cmd empezaría a seleccionar); en los demás, abajo a la derecha de la terminal, donde no hay texto."""
        m = self.machine()
        if self.os_kind() == "windows":
            m.click((box[0] + box[2]) // 2, max(2, box[1] - 14))
        else:
            m.click(box[2] - 30, box[3] - 8)
        self.after_input()

    def type_command(self, cmd):
        """Deja la terminal lista (`term_ready`) y escribe la orden comprobando que ha salido bien escrita, SIN pulsar
        Intro. La primera orden tras conectar va despacio (la primera tecla se pierde a menudo). Devuelve (captura de
        antes, captura con la orden escrita, el estado de la terminal)."""
        m = self.machine()
        missing = m.can_type(cmd) if hasattr(m, "can_type") else []
        if missing:
            raise core.con_motivo(core.NoRetry("No sé escribir estos caracteres con el teclado de esa máquina: " +
                                               " ".join(sorted(set(missing)))), "vbox", letras="".join(sorted(set(missing))))
        ts, start = self.ts(), []

        def ready():
            self.term_ready()
            start.append(ts["png"])
            return ts["png"]
        after = self._put(cmd, slow=ts["first"], retype=ready)
        ts["first"] = False
        return start[-1], after, ts

    def type(self, text, enter=False):
        """Teclea sin comprobar (dentro de un programa abierto, o en un campo de una ventana)."""
        self.guard()
        m = self.machine()
        m.release_keys()
        missing = m.type(text, slow=len(text) > 60)
        if missing:
            self.say("No he podido escribir estos caracteres: " + " ".join(sorted(set(missing))), "warn")
        if enter:
            m.enter()

    # ---------------------------------------------------------------- esperar a que termine

    def _read(self, sent, png, cmd):
        ts = self.ts()
        return term.output(sent or png, png, ts["box"], cmd, ts["prompt"], self._reader())

    def _still(self, a, b, box):
        """¿No ha cambiado nada (más que el cursor) dentro de la terminal?"""
        if a == b:
            return True
        area = max(1, (box[2] - box[0]) * (box[3] - box[1]))
        return gui.changed(a, b, box) * area < 400

    def _calm(self, box, secs=1.5, limit=8.0):
        """Espera a que la terminal lleve `secs` segundos quieta (como mucho `limit`): los routers sueltan avisos."""
        m = self.machine()
        prev, since, end = m.screenshot(), time.time(), time.time() + limit
        while time.time() - since < secs and time.time() < end:
            self.sleep(0.3)
            png = m.screenshot()
            if not self._still(prev, png, box):
                prev, since = png, time.time()

    def after_command(self, cmd, next_fn="", limit=None, sent=None, block=False, quiet=False, resumed=False):
        """Después del Intro: espera a que la orden termine, como mucho `limit` segundos (si no se da, lo que suele
        tardar esa orden). Mirar si ha vuelto el indicador es barato (`Photo.seen`, cada 0,3 s); leer, no: se lee
        cuando la terminal lleva 0,8 s quieta o cada 1,5 s. `sent` es la captura con la orden escrita (antes del Intro);
        `block`: la orden abre un bloque a propósito (fitxer) y el «>» de «quiero más renglones» es lo esperado;
        `quiet`: sin avisos de errores ni revisor (neteja, executa_error, comprobaciones de la app); `resumed`: el guion
        ya ha contestado algo a esta orden (un escriu).
        Si pregunta algo que el guion no contesta, con «auto» o «ia» se contesta sola cuando es seguro (`_answer_alone`)
        y, si no, se cancela o se deja dicho (`_unanswered`); con «ask», el paso falla como siempre.
        Guarda y devuelve `self.last_out`."""
        m, ts = self.machine(), self.ts()
        box, cisco = ts["box"], self.os_kind() == "cisco"
        kind = term.restarts(cmd)
        if kind and not cisco:
            return self._restart(kind, sent)
        limit = limit or _limit(cmd, self.os_kind())
        if cisco:
            ts["cisco"] = term.cisco_next(ts["prompt"], cmd) or ts["prompt"]      # el indicador que debe volver
        stays = term.stays_open(cmd)
        if cmd.strip().lower() in ("exit", "logout") and not cisco:
            return self._exit(cmd, sent)
        end = time.time() + limit
        png = self.after_input(box)
        prev, still, read_at, full_at = png, time.time(), 0.0, time.time()
        out, said, win, answered, told = None, set(), None, [], []
        # (la pregunta que ha contestado el guion con su escriu sigue a la vista, con la respuesta detrás, hasta que la
        # orden escribe algo más: esa no se vuelve a contestar sola)
        asked_before = self.__dict__.pop("_pending_ask", None)
        if resumed and asked_before:
            answered.append(asked_before)
        bg = not cisco and bool(re.search(r"(?<!&)&\s*$", cmd))
        self._pending = None
        grace = None      # (integridad, tarea 2) la espera de más que se da a una orden que aún no ha escrito nada
        while True:
            now = time.time()
            back = ts["photo"] is not None and ts["photo"].seen(png, box)
            if back or now - still >= 0.8 or now - read_at >= 1.5:
                out, read_at = self._read(sent, png, cmd), now
                w = out["waiting"]
                if cisco and w is None and self._cisco_like(out["last"]):
                    w = out["waiting"] = "prompt"
                    out["back"] = True
                if back or w in ("prompt", "leftover"):
                    break
                win = bg and w is None and self._new_window(sent, png, box)
                if win:
                    break      # lanzada con «&», ha abierto una ventana encima: lo de debajo ya no es la terminal
                if w == "question" and term.asks_secret(out["last"]):
                    w = "password"      # (una pregunta que pide un secreto: la tarjeta de la contraseña, nunca la de decidir)
                mine = w == "password" and self._own_password(out["last"])      # passwd de su propia cuenta
                if w == "sudo" or mine or (w in ("password", "login") and next_fn != "escriu"):
                    what = "la contraseña de sudo" if w == "sudo" else "una contraseña" if w == "password" else "iniciar sesión"
                    self.wait_student(f"«{self._label()}» pide {what} en la terminal. Escríbela allí; sigo sola."
                                      if w != "login" else f"Inicia sesión en la terminal de «{self._label()}»: escribe usuario y "
                                                           "contraseña allí; sigo sola.",
                                      check=self._asked_gone(box, out["rows"] or term.tail(png, box, 3)))
                    end = time.time() + limit      # la orden empieza de verdad ahora
                    png = prev = m.screenshot()
                    still = time.time()
                    continue
                if w in ("password", "login"):
                    self._pending = (cmd, limit, sent)      # la contesta el escriu siguiente
                    break
                if w in ("yesno", "question"):
                    if next_fn in ANSWERS:
                        self._pending, self._pending_ask = (cmd, limit, sent), out["last"].strip()
                        break
                    cisco_ask = cisco and re.search(r"\[[\w.-]*\]\?$|\[confirm\]$", out["last"].strip())
                    if cisco_ask and out["last"] not in said and not self._risk(cmd, out["last"].strip(), out.get("rows") or ()):
                        said.add(out["last"])      # «Destination filename [startup-config]?»: vale lo que propone
                        m.enter()
                        png = prev = self.after_input(box)
                        still = time.time()
                        continue
                    ask = out["last"].strip()
                    # (la ya contestada sigue en su renglón, con lo tecleado detrás, hasta que la orden escribe algo más:
                    # esa no se vuelve a contestar, y para darla por no contestada se espera el tiempo entero de la orden;
                    # la que la persona dice que ha contestado ella, solo si se ve algo tecleado detrás)
                    fa = ocr.fold(ask)
                    again = any(fa.startswith(ocr.fold(a)) for a in answered) or \
                        any(fa.startswith(ocr.fold(a)) and len(fa) > len(ocr.fold(a)) for a in told)
                    clear = (w == "yesno" or term.default_enter(ask)) and not again      # (no puede ser otra cosa)
                    if again and now >= end:
                        self._answered_silent(cmd, ask, limit)      # (ya tiene su respuesta: no es «falta un escriu»)
                    # (encargo «preguntas», A) la de riesgo es de la persona, en los tres modos: su tarjeta, sin teclear nada
                    risk = "" if again else self._risk(cmd, ask, out.get("rows") or ())
                    sure = clear or (bool(risk) and (any(term.answer_keys(ask)) or bool(cisco_ask)))
                    if not again and (risk or self._alone()) and (now >= end or (sure and now - still >= ASK_QUIET)):
                        key = "" if risk or len(answered) >= ASK_MAX else self._answer_alone(cmd, ask, out)
                        if key:
                            answered.append(ask)
                            m.release_keys()
                            if key != "enter":
                                m.type(key)
                            m.enter()
                            png = prev = self.after_input(box)
                            end, still = time.time() + limit, time.time()      # (la orden sigue: su tiempo, de nuevo)
                            continue
                        if not risk:      # (B) se cancela si se puede repetir o si aún no ha escrito nada
                            self._unanswered(cmd, ask, out, first=not answered and not resumed)
                        got = self._decide(cmd, ask, _above(out), risk or YA_HIZO, box)
                        if got == "cancel":
                            self._cancelled(cmd, ask)
                        if got == "typed":      # (lo ha decidido la persona: si la orden sale mal, ni IA ni otro camino)
                            self.__dict__.setdefault("_decididos", set()).add(self.i)
                        (answered if got == "typed" else told).append(ask)
                        png = prev = self.after_input(box)
                        end, still = time.time() + limit, time.time()      # (la orden sigue: su tiempo, de nuevo)
                        continue
                    if now >= end:
                        self.fail_step(f"«{cmd[:50]}» pregunta «{out['last'][:80]}» y el guion no contesta (falta un escriu).",
                                       motivo="terminal_ocupada", visto=out["last"][:80])
                if w in ("more", "pager"):
                    break      # (la página la pasa el guion con tecla; si no, la orden siguiente sale con q)
                if w == "input":
                    if block:
                        break
                    m.key("ctrl+c")
                    self.after_input(box)
                    self.fail_step(f"«{cmd[:50]}» se ha quedado a medias (¿comillas sin cerrar?): la he cancelado.",
                                   motivo="orden_fallida")
                if w is None and stays and now - still >= 0.8:
                    break      # un editor, otra sesión, un programa que no acaba: no vuelve a su indicador
            if now - full_at >= 3:      # por si ha salido un aviso de administrador, una autenticación o un bloqueo
                full_at = now
                self.guard(allow=("password", "tty_password", "tty_login"))
            if grace is not None and out is not None and (out["rows"] or out["waiting"] is not None):
                end = min(end, now + 1.5)      # (en la espera de más ha salido algo: se trata como siempre, enseguida)
            if now >= end:
                if grace is None and self._grace_ok(cmd, next_fn, out, stays, cisco):
                    grace = min(GRACE_MAX, max(GRACE_MIN, limit * GRACE_SHARE))
                    end = now + grace
                    self.note(f"«{cmd[:50]}» aún no ha escrito nada en {int(limit)} s: espero hasta {int(grace)} s más.",
                              interno=True)
                else:
                    break
            self.sleep(0.3)
            png = m.screenshot()
            if not self._still(prev, png, box):
                prev, still = png, time.time()
        if out is None:
            out = self._read(sent, png, cmd)
        if win:
            self.say(f"La orden ha abierto una ventana{f' («{win[:60]}»)' if win.strip() else ''}: sigo.")
            out = dict(out, waiting="window", rows=[], text="", errors=[])
        return self._done(cmd, sent, png, out, next_fn, limit + (grace or 0), quiet)      # (con la espera de más)

    @staticmethod
    def _grace_ok(cmd, next_fn, out, stays, cisco):
        """(integridad, tarea 2) ¿Se le da a la orden un poco más de tiempo? Solo si debajo de ella no ha salido NADA (el
        último renglón de la terminal es la propia orden tecleada): el aviso «orden no encontrada» de Ubuntu tarda con el
        equipo cargado. No a las que se quedan abiertas (`term.stays_open`), ni si el paso siguiente contesta una
        pregunta, ni en Packet Tracer."""
        return (not stays and not cisco and next_fn not in ANSWERS and out is not None and out.get("found")
                and not out["rows"] and out["waiting"] is None)

    def _answered_silent(self, cmd, ask, limit):
        """(fleco d) El guion YA ha contestado la pregunta `ask` y la orden se ha quedado callada hasta agotar su tiempo:
        no es que falte un escriu. El paso falla con eso dicho, y la orden se deja trabajar (`dejada`, «contestada»): el
        paso siguiente no la corta a ciegas con Ctrl+C."""
        ts = self.ts()
        ts["dejada"] = {"q": ask, "cmd": cmd, "i": self.i, "contestada": True}
        self.fail_step(f"«{cmd[:50]}» ya tiene su respuesta a «{ask[:80]}», pero en {int(limit)} s no ha terminado ni ha "
                       "escrito nada más.", motivo="terminal_ocupada", visto=ask[:80])

    def _new_window(self, sent, png, box):
        """¿Ha salido delante una ventana nueva que tapa parte de la terminal (la orden era un programa con ventana
        lanzado con «&»)? Su título (o " " si no se lee), o None. La propia terminal no cuenta, ni la ventana que ya
        estaba delante al teclear la orden."""
        f = gui.front(png)
        if not f or box is None:
            return None
        fb = f["box"]
        if fb[0] <= box[0] + 5 and fb[1] <= box[1] + 5 and fb[2] >= box[2] - 5 and fb[3] >= box[3] - 5:
            return None      # es la ventana de la terminal
        if min(fb[2], box[2]) <= max(fb[0], box[0]) or min(fb[3], box[3]) <= max(fb[1], box[1]):
            return None      # no la tapa
        old = gui.front(sent) if sent else None
        if old and all(abs(p - q) <= 8 for p, q in zip(old["box"], fb)):
            return None      # ya estaba
        return (f.get("title") or "").strip() or " "

    # ---------------------------------------------------------------- una pregunta que el guion no contesta

    def _alone(self):
        """¿Se resuelve sola una pregunta que el guion no contesta? Con «auto» o «ia» (también en el Asistente); con «ask»
        (preguntar siempre), no: el paso falla como siempre y decide el alumno."""
        return getattr(self, "onfail", "ask") in ("auto", "ia")

    def _answer_alone(self, cmd, ask, out):
        """La orden `cmd` pregunta `ask` y el guion no trae la respuesta. Lo que se teclea para contestarla sola ("enter",
        o el «sí» / «no» que enseña la propia pregunta), o "" si no es seguro:
        - nunca si pide un secreto, habla de borrar, sobrescribir o perder algo, la orden borra o pide permiso, o lo de
          encima avisa de que algo se va a perder (`term.ask_risk`, `peligro.peligrosa`), ni si Intro contestaría un aviso
          que hay delante (`ai.answers_dialog`);
        - sin IA, Intro solo si la pregunta enseña lo que vale Intro y es lo que la práctica quería («[S/n]», «[]:»);
        - con «ia», la IA elige de una lista cerrada (Intro, sí, no o dejarla: `ai.answer_question`), una consulta dentro
          de los topes de siempre. Lo que se contesta se dice en el registro y en los avisos del final."""
        why = self._risk(cmd, ask, out.get("rows") or ())
        if why:
            self.note(f"«{cmd[:50]}» pregunta «{ask[:80]}»: no la contesto sola ({why}).", interno=True)
            return ""
        key, who = "", ""
        if term.default_enter(ask):
            key = "enter"
        elif getattr(self, "onfail", "") == "ia" and not self.on_pc() and ai.ready() and self._ai_turn():
            yes, no = term.answer_keys(ask)
            got, who = ai.answer_question(ask, cmd, ("intro", "si", "no") if yes else ("intro",),
                                          text=str(out.get("text") or ""), hide=self.hidden(), brief=self.review_brief())
            key = {"intro": "enter", "si": yes, "no": no}.get(got or "", "")
        if key == "enter":
            try:
                if ai.answers_dialog("Return", self.look(fresh=True)["items"]):
                    return ""      # (delante hay un aviso: Intro lo contestaría por el alumno)
            except vmlib.VMError:
                return ""
        if key:
            said = "he pulsado Intro, que acepta lo que propone" if key == "enter" else f"he contestado «{key}»"
            self.note(f"«{cmd[:50]}» preguntaba «{ask[:80]}» y el guion no lo contestaba: {said}" +
                      (f" (lo ha elegido la IA, {who})." if key and who else "."))
        return key

    def _ai_turn(self):
        """¿Queda una consulta de IA para este paso? Las mismas cuentas y topes que la escalera (`recover.topes`); si
        queda, se gasta."""
        import recover      # (solo sus topes)
        calls = self.__dict__.setdefault("_ai_calls", {})
        per_step, per_run, _secs = recover.topes()
        if self.i in (self.__dict__.get(recover.CLOSED) or ()) or calls.get(self.i, 0) >= per_step \
                or sum(calls.values()) >= per_run:
            return False
        calls[self.i] = calls.get(self.i, 0) + 1
        return True

    @staticmethod
    def _risk(cmd, ask, rows=()):
        """Por qué la pregunta `ask` de `cmd` no se contesta sin la persona (en llano), o "": habla de borrar, sobrescribir
        o perder algo, pide un secreto, la orden borra, lo de encima avisa de que algo se va a perder (`term.ask_risk`) o la
        orden pide permiso (`peligro.peligrosa`)."""
        return term.ask_risk(ask, cmd, rows) or ("la orden pide permiso" if cmd and peligro.peligrosa(cmd) else "")

    def _unanswered(self, cmd, ask, out, first=False):
        """(encargo «preguntas», B) La pregunta sin riesgo `ask` de `cmd` no se puede contestar sola. Se cancela con Ctrl+C
        (y el paso falla sin repetirse: el guion seguiría sin traer la respuesta) si la orden se puede repetir o si aún no
        había hecho nada: `first` (no se le ha contestado nada) y, o bien entre el renglón de la orden y la pregunta no ha
        salido nada (`term.nothing_before`, con la orden larga en dos renglones contada como orden), o bien es la
        confirmación de antes de empezar (`term.asks_first`). Si no, vuelve sin hacer nada: lo decide la persona en su
        tarjeta (`_decide`), nunca se deja la terminal esperando en silencio."""
        ts, m = self.ts(), self.machine()
        rep = _orden_repetible(cmd)
        if rep or (first and (term.nothing_before(out) or term.asks_first(ask))):
            m.key("ctrl+c")
            self.after_input(ts["box"])
            why = "se puede repetir" if rep else "aún no había hecho nada"
            raise core.con_motivo(core.NoRetry(f"«{cmd[:50]}» pregunta «{ask[:80]}» y el guion no contesta (falta un escriu): "
                                               f"la he cancelado con Ctrl+C ({why})."), "orden_fallida", visto=ask[:80])

    def _decide(self, cmd, ask, above, why, box, owner=None, pending=False):
        """(encargo «preguntas», A) Una pregunta de la terminal que solo puede decidir la persona: su tarjeta (de la clase
        «decidir», en los tres modos y en el Asistente), con la orden, la pregunta y lo que pone encima. Mientras espera no
        se teclea nada. Botones: el «sí» y el «no» que enseña la propia pregunta (`term.answer_keys`), o el Intro si lo que
        enseña es lo que propone («[vlan.dat]?»); si no enseña nada de eso, no salen; y siempre «Cancelar la orden» y «Ya
        la he contestado yo». Devuelve "typed" (se ha tecleado lo elegido y su Intro), "cancel" (lo corta quien llama: el
        paso queda sin hacer) o "yo" (se vuelve a mirar la pantalla). Lo elegido (también el Ctrl+C) solo se manda si la
        terminal `box` sigue igual que cuando salió la tarjeta: si ha cambiado, la ha contestado la persona. `pending`: la
        pregunta no es de este paso (de `owner`, o de otra vez que se usó la app, None). Como mucho `DECIDE_MAX` tarjetas
        seguidas con la MISMA pregunta sin que cambie nada (la persona dice que la ha contestado y no es verdad): después,
        la pregunta se deja dicha y el paso falla; el paso siguiente que necesite la terminal vuelve a sacar la tarjeta."""
        ts, m = self.ts(), self.machine()
        k = owner if pending else self.i
        seen = ts.setdefault("decididas", {})
        key, q = (self.i, k, cmd), ocr.fold(ask)
        n = seen[key]["n"] + 1 if key in seen and seen[key]["q"] == q else 1
        seen[key] = {"q": q, "n": n}
        if n > DECIDE_MAX:
            ts["dejada"] = {"q": ask, "cmd": cmd, "i": k}
            raise core.con_motivo(core.NoRetry(
                f"La terminal de «{self._label()}» sigue esperando la respuesta a «{ask[:80]}» después de {DECIDE_MAX} "
                "tarjetas: la dejo sin contestar."), "terminal_ocupada", visto=ask[:80], decidido="sin_respuesta")
        yes, no = term.answer_keys(ask)
        keys = {f"Sí ({yes})": yes, f"No ({no})": no} if yes and no else {}
        prop = None if keys else _PROPONE.search(_ask_bare(ask))
        if prop:
            said = prop.group(1).strip()
            keys = {(f"Aceptar «{said[:30]}» (Intro)" if said and said.lower() != "confirm" else "Aceptar (Intro)"): ""}
        options = list(keys) + [CANCELAR, YA_CONTESTADA]
        whose = f"«{cmd[:60]}» pregunta" if cmd else f"La terminal de «{self._label()}» espera la respuesta a"
        shown = " / ".join(a[:70] for a in above)
        self.say(f"{whose} «{ask[:80]}» y el guion no trae la respuesta. No la contesto yo ({why}): te toca decidir.", "warn")
        before = m.screenshot()
        heart = getattr(self, "heart", None)
        if heart and not self.on_pc():
            heart.unwatch(m)      # (mientras decide, a esa máquina no se le toca nada)
        try:
            ans = self.ask("vm", f"{whose} «{ask[:100]}» y el guion no trae la respuesta. No la contesto yo: {why}." +
                           (f" Encima pone: «{shown}»." if shown else "") + " ¿Qué hago?", options=options, decidir=True,
                           cmd=cmd, pregunta=ask, encima=list(above))
        finally:
            if heart and not self.on_pc():
                heart.watch(m)
        if ans == CANCELAR or ans in keys:
            now = m.screenshot()
            if box is None or not (self._still(before, now, box) and self._tail_text(before, box) == self._tail_text(now, box)):
                what = "Ctrl+C" if ans == CANCELAR else f"«{keys[ans] or 'Intro'}»"
                self.note(f"La terminal ha cambiado mientras decidías: no mando {what}; vuelvo a mirarla.", interno=False)
                return "yo"
            if ans == CANCELAR:
                seen.pop(key, None)
                return "cancel"
            m.release_keys()
            if keys[ans]:
                m.type(keys[ans])
            m.enter()
            seen.pop(key, None)      # (contestada: si vuelve a preguntar, es otra vez desde el principio)
            self.note(f"{whose} «{ask[:80]}»: has elegido «{ans}» y lo he tecleado.", interno=False)
            return "typed"
        self.note(f"{whose} «{ask[:80]}»: dices que la has contestado tú. Vuelvo a mirar la terminal.", interno=False)
        return "yo"

    @staticmethod
    def _tail_text(png, box):
        return [r.get("text", "").strip() for r in term.tail(png, box, 2)]

    def _cancelled(self, cmd, ask):
        """La persona ha elegido «Cancelar la orden»: Ctrl+C, y el paso queda sin hacer con su motivo (no se repite, ni se
        busca otro camino: lo ha decidido ella)."""
        m, ts = self.machine(), self.ts()
        m.key("ctrl+c")
        self.after_input(ts.get("box"))
        raise core.con_motivo(core.NoRetry(
            f"«{cmd[:50]}» preguntaba «{ask[:80]}» y el guion no contesta: has elegido cancelarla (Ctrl+C). El paso queda "
            "sin hacer."), "orden_fallida", visto=ask[:80], decidido="cancelar")

    def _done(self, cmd, sent, png, out, next_fn, limit, quiet):
        """Lo que se hace con la salida de una orden: guardarla, aprender el indicador nuevo y avisar de errores."""
        ts, w = self.ts(), out["waiting"]
        back = w in ("prompt", "leftover")
        self.last_out = dict(out, cmd=cmd, png=png, sent=sent, i=self.i)
        ts.pop("sin_acabar", None)
        if back:
            if not (ts["photo"] and ts["photo"].seen(png, ts["box"])):      # cd, su, enable…: el indicador ha cambiado
                self._learn(png, ts["box"], term.tail(png, ts["box"], 3))
            if self.os_kind() == "cisco" and CALM_CISCO.match(cmd.strip()):
                self._calm(ts["box"])
        # (solo con el renglón de la orden encontrado: si no, `out` son todos los renglones, con restos de antes)
        miss = None if quiet or self.os_kind() == "cisco" or not out.get("found") \
            else term.command_missing(cmd, out["text"])
        if miss and self._wanted_error(out):
            miss = None      # (el paso siguiente comprueba justo ese error: es lo que buscaba el guion)
        if term.stays_open(cmd):      # un editor, un paginador u otra sesión
            if miss:
                self._no_existe(cmd, miss)
            if back and out["errors"] and not quiet:
                w0 = cmd.split()
                self._dead = w0[1] if w0[0] == "sudo" and len(w0) > 1 else w0[0]
                raise core.con_motivo(core.NoRetry(f"«{cmd[:50]}» no se ha abierto: en la terminal sale «{out['errors'][0]}»."),
                                      "orden_fallida", visto=out["errors"][0][:80])
            if back and term.is_pager(cmd):
                self._ended = "pager"      # cabía en una pantalla y ya ha terminado: no hay que pulsar q
            return self.last_out
        if back:
            self._ended = "cmd"      # ha terminado sin preguntar nada: un escriu detrás sobra
            if not quiet and self.__dict__.get("_sudo_for") == cmd:
                again = self._with_sudo(cmd, out)
                if again:      # (M1) ni revisor ni aviso de esta: la que cuenta es la repetida con sudo (`do_executa`)
                    self._sudo_again = again
                    return self.last_out
        if miss:
            self._no_existe(cmd, miss)
        if w is None and not back:
            self.note(f"Pasados {int(limit)} s, «{cmd[:50]}» no había terminado: el último renglón de la terminal era "
                      f"«{out['last'][:80]}». He seguido.")
            if not quiet:      # (tarea 2) el paso siguiente mira antes de teclear si acabó con «orden no encontrada»
                ts["sin_acabar"] = {"cmd": cmd, "i": self.i, "sent": sent}
        if not quiet:
            item = None
            if back or next_fn not in ANSWERS:
                rows = [dict(r, w=r.get("w") or 0.0) for r in out["rows"]]
                item = self.review_command(cmd, sent, png, ts["prompt"], out["errors"], rows)
            if out["errors"]:
                self.note(f"Después de «{cmd[:50]}» sale en la terminal: {', '.join(out['errors'])}.")
                self._ask_reviewer(cmd, out, item)
        return self.last_out

    def _wanted_error(self, out):
        """¿El paso siguiente (`ha_de_sortir`, `espera_text`) comprueba justo lo que ha salido? Entonces el error es lo que
        buscaba el guion."""
        want = self.expect()
        return bool(want["expect"]) and term.expected(out, want["expect"])

    def _no_existe(self, cmd, miss):
        """(integridad, tarea 1) El programa de la orden no existe: la orden no ha hecho nada y el paso falla (en los tres
        modos de «si falla»), con lo que se ha visto. El de una orden mal escrita NO es de los que no se repiten
        (`_una_vez` lo deja pasar): no llegó a hacer nada, y la receta del desatasco (o la IA, con su cerrojo) la teclea
        corregida. Si el aviso dice cómo se instala el programa, no se instala nada: se dice, repetirla no lo arregla
        (`NoRetry`) y el paso se deja para el final, por si un paso de después lo instala."""
        prog, line = miss["prog"], miss["line"]
        self._dead = prog      # (lo que iba dentro de ese programa no se teclea en la terminal: no se ha abierto)
        det = {"no_existe": prog, "propone": miss.get("propone") or "", "instalar": miss.get("instalar") or ""}
        self.__dict__.setdefault("_sin_programa", {})[self.i] = dict(det, cmd=cmd)
        # (revisión del 31-12) solo «no ha hecho nada» si de verdad no corrió nada: con «echo … >> f && frobx» o
        # «useradd bob; chmdo …», lo de antes del programa que falta sí se ejecutó
        nada = term.ran_nothing(cmd, prog)
        hizo = "no ha hecho nada" if nada else "se ha quedado a medias (lo de antes sí se ha ejecutado)"
        det["corregible"] = not det["instalar"] and bool(self.orden_corregida(cmd, det)[0])
        if det["instalar"]:      # (repetirla no lo arregla, ni la IA: no se instala nada solo; se deja para el final)
            raise core.con_motivo(core.NoRetry(
                f"Falta el programa «{prog}» en la máquina: se instala con «{det['instalar'][:60]}». No lo instalo yo; "
                f"«{cmd[:50]}» {hizo}."), "orden_fallida", visto=line[:80], nada=nada, **det)
        self.fail_step(f"«{cmd[:50]}» {hizo}: el programa «{prog}» no existe en la máquina («{line[:80]}»).",
                       motivo="orden_fallida", visto=line[:80], nada=nada, **det)

    def _ask_reviewer(self, cmd, out, item):
        """(integridad, tarea 3) Solo con «si falla: IA» y la revisión activada: la orden ha dado un error que ve el programa
        (`out["errors"]`). Antes de pasar al paso siguiente se espera el veredicto de la revisora para ESTA orden (como
        mucho `REVIEW_WAIT` s; si no llega, se sigue como siempre). Si dice FALLO, el paso falla («orden_fallida») y entra en
        la escalera de siempre. No cuenta lo que buscaba el guion (`must_ok`, el texto que espera el paso siguiente)."""
        v = getattr(self, "verifier", None)
        if item is None or not v or getattr(v, "off", False) or getattr(self, "onfail", "") != "ia" or self.on_pc():
            return
        if item.get("must_ok") or self._wanted_error(out):
            return
        seen = self.__dict__.setdefault("_revisora", {})
        key = (self.i, " ".join(cmd.split()), tuple(out["errors"]))
        if key not in seen:      # (la misma orden con el mismo error en el mismo paso: no se espera otra vez)
            seen[key] = v.wait_for(item, REVIEW_WAIT) if hasattr(v, "wait_for") else None
        got = seen[key]
        if not got or got[0] != "FALLO":
            return
        why = got[1] or "no dice por qué"
        self.fail_step(f"«{cmd[:50]}» no ha salido bien: sale «{out['errors'][0]}» y la IA revisora lo confirma ({why[:100]}).",
                       motivo="orden_fallida", visto=out["errors"][0][:80], revisora=why[:120])

    def _exit(self, cmd, sent):
        """`exit` / `logout`: o se vuelve a la sesión de antes (su, ssh) o se cierra la terminal. Sin ninguna sesión
        abierta encima, un indicador en otro sitio es el de otra ventana que estaba detrás (varias en cascada): la de la
        orden se ha cerrado (la misma ventana no se mueve; en cascada, la de detrás está unos 30 px más arriba)."""
        ts = self.ts()
        png = self.after_input(ts["box"])
        box, rows, w = self._scan(png)
        out = {"rows": [], "text": "", "errors": [], "back": w == "prompt", "last": rows[-1]["text"] if rows else "",
               "waiting": w if box else None}
        old = ts["box"]
        other = not ts.get("hops") and old and box and (abs(box[0] - old[0]) > 12 or abs(box[1] - old[1]) > 12)
        if box and w == "prompt" and not other:
            ts["hops"] = max(0, ts.get("hops", 0) - 1)      # (REV-1b) se ha vuelto a la sesión de antes del su / ssh
            self._learn(png, box, rows)
            self._ended = "cmd"
        else:      # la ventana se ha cerrado (si detrás asoma OTRA, en otro sitio, el paso siguiente mira de qué tipo es)
            ts.update(box=None, photo=None, open=False, prompt="", at=None, who0=None, hops=0)
        self.last_out = dict(out, cmd=cmd, png=png, sent=sent, i=self.i)
        return self.last_out

    def _restart(self, kind, sent):
        """Órdenes que reinician o apagan: no hay indicador que esperar. `reboot`: se espera a que la pantalla deje de
        ser la de antes, a que arranque y, si pide iniciar sesión, al alumno. `poweroff`: a que VirtualBox la dé por
        apagada. Después la máquina queda «sin terminal»: la abrirá el paso siguiente que la necesite."""
        m, ts = self.machine(), self.ts()
        self.say("La máquina se reinicia: espero a que vuelva." if kind == "reboot" else "La máquina se apaga: espero.")
        end = time.time() + (90 if kind == "reboot" else 120)
        while time.time() < end:
            self.sleep(2)
            if kind == "poweroff":
                states = {v["name"]: v["state"] for v in fleet.inventory()}
                if states.get(m.name, "poweroff") not in ("running", "stopping"):
                    break
                continue
            try:
                png = m.screenshot()
            except vmlib.VMError:
                break      # durante el reinicio la captura puede fallar: es que ya se ha ido
            if gui.changed(sent, png) > 0.3 or screen.state(png, None, self.os_kind())["kind"] != "desktop":
                break
        ts.update(box=None, photo=None, prompt="", open=False, tty=None, first=True, at=None, who0=None, hops=0)
        self.last_out = None
        if kind == "reboot":
            self.sleep(5)
            self.guard()      # espera el arranque, despierta la pantalla y, si pide iniciar sesión, al alumno
        else:
            self.vms.pop(self.cur, None)      # si un paso la vuelve a necesitar, se prepara (se enciende) otra vez
            m.close()
        return None

    # ---------------------------------------------------------------- pasos

    def _next_fn(self):
        """El paso siguiente. Si detrás vienen pasos que solo miran o documentan (una captura de la pregunta, un texto, una
        espera) y luego la respuesta del guion (escriu, tecla), esa respuesta: la pregunta la contesta el guion."""
        j = self.i + 1
        k = j
        while k < len(self.steps) and self.steps[k]["fn"] in MIRAN_ANTES and not self.steps[k].get("c"):
            k += 1
        if k > j and k < len(self.steps) and self.steps[k]["fn"] in ANSWERS and not self.steps[k].get("c"):
            return self.steps[k]["fn"]
        return self.steps[j]["fn"] if j < len(self.steps) else ""

    def _exec(self, cmd, secs="", quiet=False):
        """Escribe la orden comprobada, Intro y espera a que termine. Devuelve su salida (`self.last_out`)."""
        _, sent, _ = self.type_command(cmd)
        self._intro(cmd)
        limit = max(core.num(secs, 0), _limit(cmd, self.os_kind()))      # el guion da el máximo; nunca menos de lo normal
        return self.after_command(cmd, self._next_fn(), limit, sent, quiet=quiet)

    def _intro(self, cmd):
        """El Intro de una orden ya escrita y comprobada, y lo que se apunta de ella en la terminal: cuál es (`sent`, la
        última orden de la app), qué paso la ha mandado (`sent_i`: el desatasco solo corta con Ctrl+C la de su propio
        paso, y un fallo de después ya no es «no se llegó a teclear», `_una_vez`) y si alguna se quedó en segundo plano."""
        self.machine().enter()
        ts = self.ts()
        ts["sent"], ts["sent_i"] = cmd, self.i
        ts["bg"] = ts.get("bg") or bool(re.search(r"(?<!&)&\s*$", cmd))
        if term.changes_session(cmd):      # (REV-1b) su, ssh, sudo -i…: desde aquí la terminal es de otro usuario o equipo
            ts["hops"] = ts.get("hops", 0) + 1

    def _repetible(self, fn, a):
        """¿Volver a hacer este paso no hace daño, aunque ya haya mandado su orden? Las órdenes, si se pueden repetir sin
        miedo (`_orden_repetible`); `fitxer`, si escribe el archivo entero (lo deja igual) o si lo último que hizo fue
        cancelar su escritura (`not_done`: el archivo no se tocó)."""
        if fn == "fitxer":
            return (a[1:2] or [""])[0].strip().lower() != "afegeix" or self.i in (self.__dict__.get("not_done") or ())
        return fn in ("executa", "executa_tot", "executa_error", "repeteix_fins") and _orden_repetible(a[0] if a else "")

    def _tecleado(self, e):
        """El fallo `e` de un paso que YA ha tecleado lo suyo (una orden con su Intro, una respuesta, una tecla): sale como
        `NoRetry` (repetir el paso volvería a teclearlo), con lo tecleado apuntado (`tecleado`) y con un motivo que no dice
        que no se llegó a teclear (`desatasco.NADA_ENVIADO`: con esos, el desatasco lo repetiría al final). Lo que se veía
        (la pantalla en negro, la ventana de detrás) se queda en el detalle (`antes`) y en la frase."""
        import desatasco      # (dentro: el desatasco es del motor, que importa este archivo)
        mot, det = desatasco.motivo(self, e), core.detalle_de(e)
        if mot in desatasco.NADA_ENVIADO:
            det["antes"], mot = mot, "terminal_ocupada"      # (la terminal sigue con lo que se le mandó)
        det["tecleado"] = True
        return core.con_motivo(e if isinstance(e, core.NoRetry) else core.NoRetry(str(e)), mot, **det)

    def do_terminal(self, a, st):
        mode = (a[0] if a else "").strip().lower()
        self.ts()["want"] = mode      # la terminal que pide el guion: también para los pasos siguientes
        self.term_ready(mode)

    @_una_vez
    def do_executa(self, a, st):
        """Escribe la orden y espera a que acabe. (M1) Si le faltaban permisos de administrador y poner sudo delante es
        correcto (`_with_sudo`), se repite UNA vez con sudo: lo que mira el paso siguiente es la salida nueva. Si sudo pide
        la contraseña, la escribe el alumno (`after_command`), como siempre."""
        secs = (a[1:2] or [""])[0]
        if a[0].strip().lower() in ("exit", "logout") and self._nothing_to_exit():
            self.note(f"No hay ninguna terminal abierta en «{self._label()}»: «{a[0].strip()}» ya está hecho.")
            self.last_out = None
            return
        self._sudo_for, self._sudo_again = a[0], None
        try:
            self._exec(a[0], secs)
        finally:
            self._sudo_for, again, self._sudo_again = None, self._sudo_again, None
        if again:
            self.note(f"Para «{a[0][:50]}» hacían falta permisos de administrador: la repito con sudo.")
            self._exec(again, secs)

    def _nothing_to_exit(self):
        """¿Un `exit` no tiene nada que cerrar? Solo si la app ya no tiene terminal en esta máquina (la cerró un `exit`
        anterior, o nunca la abrió) y en la pantalla no se ve ninguna con su indicador (ni ventana ni consola de texto):
        abrir una para cerrarla al momento no es lo que pide el guion. Nunca en Packet Tracer ni en este ordenador."""
        ts = self.ts()
        if ts["box"] or ts.get("tty") or self.on_pc() or self.os_kind() == "cisco":
            return False
        png = self.guard()["png"]
        if glyphs.console_text(png) is not None:
            return False
        box, _rows, w = self._scan(png)
        return box is None or w != "prompt"      # (un indicador a la vista es de una terminal: el exit va a ella)

    def _with_sudo(self, cmd, out):
        """(M1) La orden con sudo delante si hay que repetirla así, o "": solo en el Asistente (`hazlo_tu` False; en la
        pestaña «Código» todo sigue como siempre), en una máquina Linux (ni Windows, ni Cisco, ni este ordenador), si su
        salida dice que faltaban permisos (`term.needs_root`), si poner sudo delante es correcto (`term.with_sudo`) y si
        con sudo no es peligrosa (`peligro.peligrosa`: lo que pide permiso al alumno no se hace solo).
        No se apunta en ningún sitio para la próxima vez: la regla vuelve a saltar sola cada vez (una orden de más) y el
        código de la práctica lo cambia quien lo escribe, que ve esta nota en el registro."""
        if getattr(self, "hazlo_tu", True) or self.on_pc() or self.os_kind() != "linux":
            return ""
        if not self._own_denial(cmd, out) or self._denial_wanted() or self._other_session():
            return ""
        again = term.with_sudo(cmd)
        return again if again and not peligro.peligrosa(again) else ""

    def _own_denial(self, cmd, out):
        """(REV-1c, REV-12) ¿La denegación es de ESTA orden? Solo si se ha encontrado su renglón en la lectura (si no,
        `out` son todos los renglones de la pantalla, con restos de órdenes de antes) y si el renglón que la dice es un
        mensaje de error de la orden: empieza por su nombre («cat: …: Permission denied»), por «E:» (apt) o por «ERROR».
        Una orden que va bien y cuya salida contiene la frase (`grep "Permission denied" auth.log`) no cuenta. (REV2-M1) Un
        mensaje partido en varios renglones (el de arriba llega al borde, `full`) se mira unido (`_logical_lines`)."""
        if not out.get("found"):
            return False
        prog = re.escape((cmd.split() or [""])[0].rsplit("/", 1)[-1].lower())
        head = re.compile(rf"^\W{{0,2}}({prog}|e|w|err|error)\b")
        return any(term.needs_root(t) and head.match(t.strip().lower()) for t in _logical_lines(out))

    def _denial_wanted(self):
        """(REV-1a) ¿La denegación es justo lo que enseña la práctica? Sí si el paso es `executa_error` o si alguno de los
        pasos que la explican o la comprueban (`_SAYS`) del mismo apartado —los de antes desde la orden anterior o el
        título, y los de después hasta la orden siguiente— nombra una denegación («Permission denied», «no pot», «ha de
        fallar»…). Entonces no se repite con sudo: haría lo que se quería demostrar que no se puede."""
        steps, i = self.steps, self.i
        if not 0 <= i < len(steps) or steps[i]["fn"] == "executa_error":
            return 0 <= i < len(steps)
        said, j = [], i - 1
        while j >= 0 and steps[j]["fn"] not in dsl.SHELL:
            if steps[j]["fn"] in _SAYS + ("titol",):
                said += steps[j].get("a") or []
            if steps[j]["fn"] == "titol":
                break
            j -= 1
        j = i + 1
        while j < len(steps) and steps[j]["fn"] not in dsl.SHELL + ("titol",):
            if steps[j]["fn"] in _SAYS:
                said += steps[j].get("a") or []
            j += 1
        flat = ocr.norm(" ".join(str(x) for x in said))
        return term.needs_root(flat) or bool(_DENIAL.search(flat))

    def _other_session(self):
        """(REV-1b) ¿La terminal ya no es la de la sesión? Desde que se abrió se ha hecho `su`, `ssh`, `sudo -i`… sin
        volver (`hops`), o el indicador (usuario o equipo) no es el que tenía al abrirse (`who0`). Ahí sudo pediría la
        contraseña de otro usuario, o haría como root lo que la práctica quería enseñar con él."""
        ts = self.ts()
        who0 = ts.get("who0")
        return bool(ts.get("hops")) or bool(who0 and tuple(who0) != (ts.get("user"), ts.get("host")))

    @_una_vez
    def do_executa_error(self, a, st):
        out = self._exec(a[0], (a[2:3] or [""])[0], quiet=True)
        if not term.expected(out or {"text": ""}, a[1]):
            self.fail_step(f"Se esperaba el error «{a[1]}» después de «{a[0][:50]}» y no ha salido.", motivo="no_encuentro")
        self.review_command(a[0], out.get("sent"), out["png"], self.ts()["prompt"], [], out["rows"])

    def do_neteja(self, a, st):
        try:
            self._exec(a[0], (a[1:2] or [""])[0], quiet=True)
        except vmlib.VMError as e:      # limpiar es para poder repetir la práctica: si no se puede, se sigue igual
            self.say(f"La limpieza «{a[0][:50]}» no ha ido bien ({e}). Sigo.", "warn")

    @_una_vez
    def do_repeteix_fins(self, a, st):
        """Repite la orden hasta que su salida tenga lo esperado. El tiempo del guion cuenta solo la espera ENTRE
        intentos (teclear, comprobar y leer ya se lleva unos 8 s por intento), y siempre hay al menos 3 intentos. Si no
        sale, el aviso dice cuántas veces lo ha probado y qué ha ido saliendo."""
        secs, waited, tries, start, seen = core.num((a[2:3] or [""])[0], 60), 0, 0, time.time(), []
        while True:
            out = self._exec(a[0], quiet=True)
            tries += 1
            if out and term.expected(out, a[1]):
                return
            got = next((t.strip() for t in (out or {}).get("text", "").splitlines() if t.strip()), "")
            if got:
                seen.append(got[:30])
            if tries >= 3 and waited + 6 > secs:
                break
            self.sleep(6)
            waited += 6
        self.fail_step(f"He repetido «{a[0][:50]}» {tries} veces en {int(time.time() - start)} s y no ha salido «{a[1]}»" +
                       (f"; ha ido saliendo: {', '.join(seen[-6:])}{'…' if len(seen) > 6 else ''}." if seen else "."),
                       motivo="no_encuentro")

    @_una_vez
    def do_executa_tot(self, a, st):
        """Una orden que sale por páginas: una captura de cada página (como mucho `pàgines`), pasando de página sola y
        saliendo al final."""
        m, ts = self.machine(), self.ts()
        pages = max(1, int(core.num((a[2:3] or [""])[0], 6)))
        _, sent, _ = self.type_command(a[0])
        self._intro(a[0])
        out = self.after_command(a[0], "", None, sent, quiet=True)
        texts = [out["text"]]
        for p in range(pages):
            png = m.screenshot()
            self.shot(png, a[1] if p == 0 else f"{a[1]} ({p + 1})")
            if out["waiting"] not in ("more", "pager"):
                break
            if p == pages - 1 or re.search(r"\(end\)$", ocr.norm(out["last"])):
                m.key("q")      # última página (o la que se ha pedido): se sale del paginador
                self.after_input(ts["box"])
                break
            m.key("space")
            png = self.after_input(ts["box"])
            rows = term.tail(png, ts["box"], 60)
            out = {"waiting": term.waiting(rows), "last": rows[-1]["text"] if rows else ""}
            texts.append("\n".join(r["text"] for r in rows[:-1]))
        self.last_out = dict(self.last_out or {}, text="\n".join(t for t in texts if t))
        self._ended = "pager"

    @_una_vez
    def do_fitxer(self, a, st):
        """Escribe un archivo entero sin editor: `tee RUTA <<'PRACTEXT'`, cada renglón (los `linia` de detrás) tecleado
        y comprobado antes de su Intro, y al final la huella md5 del archivo comparada con la que calcula la app."""
        self.__dict__.setdefault("not_done", set()).discard(self.i)      # (lo de un intento anterior ya no vale)
        if self.os_kind() != "linux":
            self.fail_step("fitxer solo sirve en las máquinas Linux.", motivo="sin_terminal")
        path, append = a[0].strip(), (a[1:2] or [""])[0].strip().lower() == "afegeix"
        lines, j = [], self.i + 1
        while j < len(self.steps) and self.steps[j]["fn"] == "linia":
            raw = (self.steps[j]["a"] or [""])[0]
            body = raw.strip()      # (subst quita los espacios de los lados, que aquí cuentan)
            lines.append(raw[:len(raw) - len(raw.lstrip())] + self.subst(body) + raw[len(raw.rstrip()):] if body else raw)
            j += 1
        sudo = self._needs_sudo(path)
        target = f'"{path}"' if " " in path else path
        for attempt in (0, 1):
            self._write_file(target, lines, append, sudo, slow=attempt > 0)
            bad = self._check_file(target, lines, append, sudo)
            if not bad:
                return
            if attempt == 0:
                self.say(f"El archivo {path} no ha quedado igual que en el guion: lo vuelvo a escribir despacio.", "warn")
                if append and lines:      # se quitan los renglones añadidos antes de volver a añadirlos
                    cut = "'$d'" if len(lines) == 1 else f"-e ':a' -e '$d;N;2,{len(lines)}ba' -e 'P;D'"
                    self._exec(f"{'sudo ' if sudo else ''}sed -i {cut} {target}", quiet=True)
        self.fail_step(bad, motivo="orden_fallida")

    def _needs_sudo(self, path):
        """¿Hace falta sudo para escribir ahí? No en la carpeta del usuario, en /tmp, con rutas relativas ni siendo root."""
        ts = self.ts()
        if ts["prompt"].endswith("#") or not path.startswith("/"):
            return False
        user = ts["user"] or self.card().get("user") or ""
        home = "/root/" if user == "root" else f"/home/{user}/" if user else "/home/"
        return not path.startswith(("/tmp/", "/var/tmp/", home))

    def _write_file(self, target, lines, append, sudo, slow):
        m, ts = self.machine(), self.ts()
        end = END
        while any(line.strip() == end for line in lines):      # un renglón del archivo no puede cerrar el bloque
            end += "X"
        head = f"{'sudo ' if sudo else ''}tee {'-a ' if append else ''}{target} >/dev/null <<'{end}'"
        _, sent, _ = self.type_command(head)
        self._intro(head)
        try:
            out = self.after_command(head, "", 15, sent, block=True, quiet=True)
            if out["waiting"] != "input":
                self.fail_step(f"Después de «{head}» la terminal no pide los renglones del archivo: «{out['last'][:80]}».",
                               motivo="terminal_ocupada", visto=out["last"][:80])
            for n, line in enumerate(lines + [end]):
                if line.strip():
                    self._put(line, slow=slow)
                m.enter()
                if n == len(lines):
                    break
                png = self.after_input(ts["box"])
                for k in range(3):      # el «> » (zsh: «heredoc> ») del renglón siguiente (la pantalla va con retraso)
                    if term.waiting(term.tail(png, ts["box"], 2)) == "input":
                        break
                    if k == 2:
                        self.fail_step(f"Escribiendo el archivo, después del renglón {n + 1} la terminal no pide el siguiente.",
                                       motivo="terminal_ocupada")
                    self.sleep(0.6)
                    png = m.screenshot()
        except vmlib.VMError as e:
            if self._leave_block():      # el bloque lo ha abierto la app: se cierra antes de fallar (el reintento, limpio)
                # cancelado, el archivo NO se ha escrito: se dice (lo lee la IA) y la IA no lo puede dar por hecho
                self.__dict__.setdefault("not_done", set()).add(self.i)
                e.args = (f"{e} El archivo no se ha escrito: he cancelado su escritura con Ctrl+C.",) + e.args[1:]
            raise
        out = self.after_command(head, "", 30, sent, quiet=True)      # (si sudo pide su contraseña, la escribe el alumno)
        if not out["back"]:
            self.fail_step(f"Después de escribir el archivo la terminal no ha vuelto a su indicador: «{out['last'][:80]}».",
                           motivo="terminal_ocupada", visto=out["last"][:80])

    def _leave_block(self):
        """Sale del `tee … <<'PRACTEXT'` que la propia app ha abierto y no ha podido acabar: Ctrl+C (es su orden, no hay
        nada que perder) y mira que vuelve el indicador. Así el reintento no teclea dentro del archivo a medias. No toca
        nada si ya está el indicador o si la terminal pide una contraseña (esa la espera `term_ready`). True si ha
        cancelado con Ctrl+C (entonces el archivo no se ha escrito)."""
        m, ts = self.machine(), self.ts()
        png = m.screenshot()
        rows = term.tail(png, ts["box"], 3)
        if term.waiting(rows) in ("prompt", "sudo", "password", "login") or (ts["photo"] and ts["photo"].seen(png, ts["box"])):
            return False
        m.key("ctrl+c")
        png = self.after_input(ts["box"])
        for k in range(3):      # (la pantalla va con retraso)
            if term.waiting(term.tail(png, ts["box"], 3)) == "prompt" or (ts["photo"] and ts["photo"].seen(png, ts["box"])):
                return True
            if k < 2:
                self.sleep(0.6)
                png = m.screenshot()
        self.note(f"He cancelado con Ctrl+C la escritura del archivo a medias, pero la terminal de «{self._label()}» no ha "
                  "vuelto a su indicador.")
        return True

    def _check_file(self, target, lines, append, sudo):
        """Compara la huella md5 del archivo con la del texto del guion (tolera 3 letras mal leídas de 32: un archivo
        distinto cambia la huella entera). None si coincide; si no, qué renglón no cuadra."""
        want = hashlib.md5("".join(line + "\n" for line in lines).encode()).hexdigest()
        s = "sudo " if sudo else ""
        cmd = f"{s}tail -n {len(lines)} {target} | md5sum" if append else f"{s}md5sum {target}"
        got = _hexes(self._exec(cmd, quiet=True)["text"])
        if any(len(h) == 32 and sum(x != y for x, y in zip(h, want)) <= 3 for h in got):
            return None
        shown = self._exec(f"{s}tail -n {len(lines)} {target} | cat -A" if append else f"{s}cat -A {target}", quiet=True)
        ts = self.ts()
        # los renglones se leen sin los espacios del principio: en la consola se recuperan por la columna donde empiezan
        seen = [" " * int((r["x"] - ts["box"][0]) // 8) * bool(ts["tty"]) + r["text"] for r in shown["rows"]]
        for n, line in enumerate(lines):
            have = seen[n] if n < len(seen) else ""
            exact = have.rstrip("$") == line if ts["tty"] else ocr.same(have.rstrip("$"), line)
            if not exact:
                return f"El renglón {n + 1} de {target} no ha quedado bien: se lee «{have.rstrip('$')[:80]}» y tenía que ser «{line[:80]}»."
        return f"El archivo {target} no ha quedado como dice el guion (su huella md5 no coincide)."

    def do_linia(self, a, st):
        """Los renglones los escribe `fitxer`: solos no hacen nada."""

    def do_fi_fitxer(self, a, st):
        """El final del bloque lo cierra `fitxer`."""

    def _sin_su_orden(self, what):
        """(encargo «preguntas», C) Una comprobación que mira la salida de la orden de antes no vale sin esa orden: si no
        se llegó a teclear o no terminó (falló, se aparcó, se quedó preguntando, se canceló), falla diciendo de qué paso
        depende (no se mira la pantalla: lo que se viera sería de antes, o el texto de la propia orden o de su pregunta), y
        espera o se repite junto con él."""
        p = getattr(self, "orden_sin_hacer", lambda: None)()
        if not p:
            return
        k = p["i"]
        why = "se ha dado por hecho sin teclear su orden" if p.get("saltada") else \
            f"no ha terminado (no ha salido la respuesta a su pregunta del paso {p['tras'] + 1})" if p.get("tras") is not None \
            else "no se ha hecho"
        raise core.con_motivo(core.NoRetry(f"No compruebo {what}: depende del paso {k + 1} («{p['cmd'][:50]}»), que {why}."),
                              "sin_orden", depende=k)

    def do_ha_de_sortir(self, a, st):
        secs = core.num((a[1:2] or [""])[0], 8)
        self._sin_su_orden(f"que salga «{a[0][:60]}»")      # (también tras la respuesta fallida a su pregunta)
        if self.last_kind != "orden":      # tras una acción: en la ventana de delante
            if not self.find(a[0], 1, secs):
                self.fail_step(f"No veo «{a[0]}» en la pantalla.", motivo="no_encuentro")
            self._evidence(a[0])
            return
        out, end = self.last_out, time.time() + secs
        while not (out and term.expected(out, a[0])):
            if not out or time.time() > end:
                self.fail_step(f"No ha salido «{a[0]}» en la salida de «{(out or {}).get('cmd', 'la orden')[:50]}»"
                               f"{self._got(out)}.", motivo="no_encuentro")
            self.sleep(1)      # la salida puede seguir llegando: se vuelve a leer la terminal
            png = self.machine().screenshot()
            out = self.last_out = dict(out, **self._read(out.get("sent"), png, out["cmd"]), png=png)
        self._evidence(a[0])

    def _evidence(self, text):
        """Lo que acaba de comprobar un `ha_de_sortir` es lo que demuestra el apartado: se apunta, y la captura
        siguiente lo recuadra en rojo si nadie ha pedido otro recuadro con `ressalta` (`steps_gui._evidence_boxes`)."""
        proofs = self.__dict__.setdefault("evidence", [])
        if text and text not in proofs:
            proofs.append(text)
        del proofs[:-6]

    def _got(self, out):
        """(HR-15, punto 3) Lo que salió de verdad, para el motivo de un `ha_de_sortir` que no se cumple: «; ha salido:
        «Unit ssh.service could not be found.»». Recortado y con los datos del alumno tachados, como lo que va a la IA."""
        text = " ".join(str((out or {}).get("text") or "").split())
        if not text:
            return "; no ha salido nada" if out else ""
        text = ai.mask(text, self.hidden())
        return f"; ha salido: «{text[:157] + '…' if len(text) > 160 else text}»"

    def do_llegeix(self, a, st):
        """Guarda en una variable un dato leído de la salida de la última orden (o de la pantalla). Nunca inventa: si no
        lo encuentra, el paso falla. Con varios candidatos y sin ancla, la IA (si la hay) elige ENTRE ellos."""
        var, kind, near = a[0].strip(), a[1].strip(), (a[2:3] or [""])[0]
        self._sin_su_orden(f"el dato {var}")
        if self.last_kind == "orden" and self.last_out:
            rows, where, png = self.last_out["rows"], f"la salida de «{self.last_out['cmd'][:50]}»", self.last_out.get("png")
        else:
            lk = self.look(fresh=True)
            rows, where, png = ocr.rows(lk["items"]), "la pantalla", lk.get("png")
        value = term.pick(rows, kind, near)
        if value is not None and not near:
            cands = list(dict.fromkeys(v for v in (term.pick([r], kind) for r in rows) if v))
            if len(cands) > 1 and ai.ready():
                k, _why = ai.read_value(f"{var} ({kind}) · {self.ctx_part}"[:200], cands,
                                        text="\n".join(r["text"] for r in rows), hide=self.hidden(), brief=self.review_brief())
                value = cands[k] if isinstance(k, int) and 0 <= k < len(cands) else value
        if value is None:
            value = self._ai_read(var, kind, near, rows, png)
            if value is not None:
                self.vars[var] = value
                self.note(f"He leído {var} = {value} (lo ha leído la IA: compruébalo).")
                return
            self.fail_step(f"No encuentro ningún dato de tipo «{kind}»{f' cerca de «{near}»' if near else ''} en {where}.",
                           motivo="no_encuentro")
        value, doubt = self._recheck(var, value, rows, kind, near, png)
        self.vars[var] = value
        self.say(f"He leído {var} = {value}.")
        if doubt:
            self.note(doubt)

    def _ai_read(self, var, kind, near, rows, png):
        """`llegeix` no encuentra el dato (el ancla o el dato mal leídos, pegados…), pero puede estar en la salida: se
        sacan de sus renglones todos los datos de ese tipo (también juntando lo que el lector separa) y la IA, viendo el
        recorte, elige cuál es el pedido. La IA nunca escribe el valor: solo elige, y lo elegido tiene que cumplir el tipo
        y estar escrito en un renglón (sin contar espacios). Una consulta por paso, dentro de los topes de la IA (los
        mismos que la escalera). Devuelve el valor o None (sin IA, sin candidatos o sin respuesta)."""
        import recover      # (solo sus topes)
        calls, asked = self.__dict__.setdefault("_ai_calls", {}), self.__dict__.setdefault("_ai_read_at", set())
        if self.on_pc() or not ai.ready() or self.i in asked:
            return None
        per_step, per_run, _secs = recover.topes()      # (P1: según el motor que contestaría ahora)
        if self.i in (self.__dict__.get(recover.CLOSED) or ()) or calls.get(self.i, 0) >= per_step \
                or sum(calls.values()) >= per_run:      # (un paso por el que ya no se pregunta, NUEVO-E1-2: tampoco para leer)
            return None
        texts = [term._text(r) for r in rows][-40:]
        fix = ocr._SHAPES[kind][1] if kind in ocr._SHAPES else {}

        def flat(s):
            return re.sub(r"\s", "", s).translate(fix)

        def found(t):
            if kind in ("ip", "mac", "numero", "paraula"):
                return ocr.values(t, kind)
            return [v for v in [term._value(t, kind)] if v]
        cands = []
        for t in texts:
            for v in (t, re.sub(r"\s+", "", t)) if kind in ocr._SHAPES or kind.startswith("re:") else (t,):
                cands += found(v)
        ok = [c for c in dict.fromkeys(cands) if found(c) and any(flat(c) in flat(t) for t in texts)][:12]
        if not ok:
            return None
        asked.add(self.i)
        calls[self.i] = calls.get(self.i, 0) + 1
        image, box = None, self.ts()["box"]
        ys = [r for r in rows if "y" in r and "h" in r]
        if png is not None and ys:
            x1 = box[2] if box else term._img(png)[1].shape[1]
            image = gui.crop(png, (box[0] if box else 0, int(min(r["y"] for r in ys)), x1,
                                   int(max(r["y"] + r["h"] for r in ys))))
        k, _who = ai.read_value(f"{var} ({kind}){f' de «{near}»' if near else ''}: el dato tal como se ve en la salida · "
                                f"{self.ctx_part}"[:200], ok, image=image, text="\n".join(texts), hide=self.hidden(),
                                brief=self.review_brief())
        return ok[k] if isinstance(k, int) and 0 <= k < len(ok) else None

    def _recheck(self, var, value, rows, kind, near, png):
        """`llegeix`: un dato que solo ha leído el lector de pantalla (no el exacto) y lleva letras que se confunden (0 y
        O, 1 y l, 5 y S, 8 y B, 2 y Z, rn y m) es dudoso: se relee su renglón a otra escala y, si no sale igual y hay IA,
        se le pide que elija viendo el recorte. Si dos lecturas coinciden, vale esa; si no, se queda la primera y se dice.
        Devuelve (valor, aviso o None)."""
        src = next((r for r in rows if value in r.get("text", "")), None)
        if src is None or src.get("exact") or not TWINS.search(value) or png is None or "y" not in src:
            return value, None
        x1 = src["x"] + src["w"] - 1 if src.get("w") else ((self.ts()["box"] or [0] * 3)[2] or term._img(png)[1].shape[1]) - 1
        band = (int(src["y"]), int(src["y"] + src["h"] - 1), int(src["x"]), int(x1))
        again = term._read_band(png, band, 1 if src["h"] < 24 else 2)
        other = term.pick([dict(r, text=again) if r is src else r for r in rows], kind, near)
        if other == value:
            return value, None
        warn = f"He leído {var} = {value}, pero hay letras que se confunden (0 y O, 1 y l…): compruébalo."
        if not ai.ready():
            return value, warn
        cands = list(dict.fromkeys([value] + ([other] if other else []) + [
            value[:i] + t + value[i + 1:] for i, c in enumerate(value) for t in _TWIN_OF.get(c, "")]))[:12]
        k, _who = ai.read_value(f"{var} ({kind}): el dato tal como se ve en el recorte, letra a letra", cands,
                                image=gui.crop(png, (band[2], band[0], band[3], band[1])), hide=self.hidden(),
                                brief=self.review_brief())
        if isinstance(k, int) and 0 <= k < len(cands) and cands[k] in (value, other):
            return cands[k], None      # la IA lee lo mismo que una de las dos lecturas
        if isinstance(k, int) and 0 <= k < len(cands):
            warn = warn[:-1] + f" (la IA lee «{cands[k]}»)."
        return value, warn

    def do_escriu(self, a, st):
        self._answered = {*getattr(self, "_answered", ()), a[0]}
        # si contesta a una orden que pide una contraseña que NO es de sudo, la petición es para el guion, no para el alumno
        self.guard(("password", "tty_password", "tty_login") if getattr(self, "_pending", None) else ())
        m = self.machine()
        m.release_keys()
        self._once(lambda: (m.type(a[0], slow=len(a[0]) > 60), m.enter()), self._resume)

    def do_tecleja(self, a, st):
        self.guard()      # (lo de la pantalla, ANTES de teclear: si falla, no se ha tecleado nada)
        self._once(lambda: self.type(a[0]), self.after_input)

    def do_tecla(self, a, st):
        self.guard()
        self._once(lambda: self.machine().key(a[0]), self._resume)

    def _once(self, send, then):
        """Manda una respuesta (escriu, tecleja, tecla) y sigue. Lo mandado NO se manda dos veces: si algo falla a partir
        de aquí, el paso no se reintenta (la respuesta acabaría en la pregunta siguiente, a la vista de todos), y su fallo
        tampoco dice que no se llegó a teclear (`_tecleado`): una pantalla en negro o una ventana delante DESPUÉS de
        teclear no hacen que el desatasco lo repita."""
        try:
            send()
            then()
        except vmlib.VMError as e:
            if isinstance(e, vmlib.NoAPI):
                raise      # (la falta de VirtualBox: lo trata el bucle tal cual)
            raise self._tecleado(e) from None

    def _resume(self):
        """Tras contestar a una orden que preguntaba, se sigue esperando a que termine (o a su pregunta siguiente)."""
        pending, self._pending = getattr(self, "_pending", None), None
        if pending:
            cmd, limit, sent = pending
            self.after_command(cmd, self._next_fn(), limit, sent, resumed=True)
        else:
            self.after_input()
