#!/usr/bin/env python3
"""El lenguaje de pasos de Scripts ASIX: la tabla de pasos, el validador y la conversión entre el editor y el código.
Solo usa la biblioteca estándar: se copia tal cual dentro de la skill, como validador.

    python dsl.py guion.txt     valida un guion (errores y avisos con su línea; acaba con código 1 si hay errores)
    python dsl.py --passos      imprime la tabla del lenguaje en Markdown
"""
import difflib
import re
import sys

# ---------------------------------------------------------------- la tabla única del lenguaje


def arg(nom, etiqueta, tipus="text", opcions=(), opcional=False, **extra):
    """Un argumento. `etiqueta` es el nombre que ve quien edita; `tipus`: text, num, id, var o tria."""
    return {"nom": nom, "etiqueta": etiqueta, "tipus": tipus, "opcions": list(opcions), "opcional": opcional, **extra}


def step(grup, ajuda, args=(), nou=False):
    return {"args": list(args), "grup": grup, "ajuda": ajuda, "nou": nou}


def txt(nom, etiqueta, opt=False, **extra):
    return arg(nom, etiqueta, opcional=opt, **extra)


def num(nom, etiqueta, opt=False, enter=False):
    return arg(nom, etiqueta, "num", opcional=opt, **({"enter": True} if enter else {}))


def tria(nom, etiqueta, opcions, opt=False, **extra):
    return arg(nom, etiqueta, "tria", opcions, opt, **extra)


SYSTEMS = ("windows", "windows-server", "ubuntu", "ubuntu-server", "kali", "debian", "metasploitable", "linux")
SECS = num("segons", "los segundos", True)
CMD = txt("ordre", "la comanda")
DIRS = ("avall", "amunt")
DIRS_ALIES = ("abajo", "arriba", "down", "up")        # los de la versión 1 que el motor también entiende
LABEL = txt("etiqueta", "la etiqueta")
NTH = num("n", "cuál", True, True)
NEW_NTH = {**NTH, "nou": True}                    # en `marca` y `omple` el número es nuevo en la versión 2

SPEC = {
    # --- el documento
    "titol": step("document", "Abre un apartado de la práctica, con su número y su título.",
                  [txt("id", "el número"), txt("titol", "el título")]),
    "text": step("document", "Un párrafo que sale en el documento, sin captura.", [txt("text", "el texto")]),
    "context": step("document", "Una nota para la IA que no sale en el documento (el primero, antes de cualquier título, es el objetivo). No sustituye $VAR: escribe en ella la cifra o el nombre tal cual.",
                    [txt("text", "el texto")], True),
    # --- las máquinas
    "vm": step("maquines", "Elige la máquina en la que van las órdenes y capturas a partir de aquí (con el mismo id y nombre cada vez) y, opcionalmente, su sistema.",
               [arg("id", "el id", "id"), txt("nom", "el nombre", True), tria("sistema", "el sistema", SYSTEMS, True, nou=True)]),
    "terminal": step("maquines", "Deja una terminal abierta y delante en la máquina actual; si ya la hay, no hace nada.",
                     [tria("mode", "el modo", ("admin", "powershell", "powershell admin"), True)], True),
    "xarxa_nat": step("maquines", "Deja creada en VirtualBox una Red NAT con ese nombre y esa dirección.",
                      [txt("nom", "el nombre de la red"), txt("adreça", "la dirección de red")]),
    "connecta_xarxa": step("maquines", "Conecta la máquina actual a una Red NAT.", [txt("nom", "el nombre de la red")]),
    "connecta_pont": step("maquines", "Pasa el adaptador de la máquina actual a «Adaptador puente».",
                          [num("targeta", "el número de adaptador (1 a 8; vacío = 1)", True, True)], True),
    "sessio": step("maquines", "Inicia sesión gráfica con un usuario creado por la práctica (experimental). Se pueden poner varios seguidos (cada uno deja la sesión anterior desconectada; sin probar) y cerrar con un solo sessio_alumne.",
                   [txt("usuari", "el usuario"), txt("contrasenya", "la contraseña")], True),
    "sessio_alumne": step("maquines", "Vuelve a la sesión del alumno y espera a que escriba su contraseña (experimental). Va una sola vez, al final de todas las sesiones de usuarios de la práctica.", (), True),
    # --- las órdenes
    "executa": step("ordres", "Escribe una orden en la terminal, comprueba que ha quedado bien escrita, la ejecuta y espera a que vuelva el indicador. Los segundos son el MÁXIMO que puede tardar (por defecto 12), no una espera fija.",
                    [CMD, SECS]),
    "executa_tot": step("ordres", "Una orden que sale por páginas: captura cada página con ese pie y sale al final.",
                        [CMD, txt("peu", "el pie de página"), num("pàgines", "las páginas", True, True)], True),
    "repeteix_fins": step("ordres", "Repite la orden cada pocos segundos hasta que el texto (A|B, un trozo de texto, no una expresión regular) salga en su salida.",
                          [CMD, txt("text", "el texto que tiene que salir"), SECS], True),
    "executa_error": step("ordres", "Una orden que TIENE que fallar: tiene que salir alguno de esos textos (A|B, un trozo de texto sin mayúsculas ni acentos, no una expresión regular).",
                          [CMD, txt("text", "los errores esperados (A|B)"), SECS], True),
    "neteja": step("ordres", "Orden de limpieza para poder repetir la práctica: sus errores no cuentan.", [CMD, SECS], True),
    "fitxer": step("ordres", "Empieza un archivo de texto (solo Linux; ruta absoluta o que empiece por ~/, puede llevar una variable ya rellenada): lo que sigue son pasos «linia» hasta «fi_fitxer».",
                   [txt("ruta", "la ruta"), tria("mode", "el modo", ("afegeix",), True)], True),
    "linia": step("ordres", "Un renglón del archivo (solo entre «fitxer» y «fi_fitxer»); vacío = renglón vacío.",
                  [txt("text", "el renglón", True)], True),
    "fi_fitxer": step("ordres", "Cierra el archivo y comprueba que dice exactamente lo escrito.", (), True),
    "escriu": step("ordres", "Responde a lo que pregunta una orden (confirmaciones y contraseñas de la práctica; nunca la contraseña de sudo ni la del alumno).", [txt("text", "el texto")]),
    "tecleja": step("ordres", "Escribe un texto sin pulsar Intro.", [txt("text", "el texto")]),
    "tecla": step("ordres", "Pulsa una tecla o combinación (ctrl+c, alt+F4, Return…).", [txt("tecla", "la tecla")]),
    "llegeix": step("ordres", "Guarda en una variable (después se usa como $VAR) un dato leído de la salida de la última orden o de la pantalla. «re:» lleva una expresión con un solo grupo (p. ej. re:UID=(\\d+)); el texto ancla sirve cuando hay varios valores.",
                    [arg("var", "la variable", "var"), tria("tipus", "el tipo de dato", ("ip", "mac", "numero", "paraula", "linia", "re:…")),
                     txt("a prop de", "el texto ancla", True)], True),
    # --- las ventanas
    "obre": step("finestres", "Abre un programa por su nombre (en Windows, una orden de Win+R como lusrmgr.msc); si se indica un texto, espera a verlo. Solo no lo abre otra vez si su ventana ya está delante (con su nombre o ese texto en el título y el texto dentro).",
                 [txt("programa", "el programa"), txt("text", "el texto que debe verse", True, nou=True)]),
    "obre_admin": step("finestres", "Abre un programa con permisos de administrador (solo Windows).",
                       [txt("programa", "el programa"), txt("text", "el texto que debe verse", True)], True),
    "clic_text": step("finestres", "Clic en un texto de la pantalla (el número dice cuál si sale varias veces).",
                      [txt("text", "el texto que hay que buscar"), NTH]),
    "doble_clic_text": step("finestres", "Doble clic en un texto de la pantalla.", [txt("text", "el texto que hay que buscar"), NTH]),
    "clic_dret_text": step("finestres", "Clic derecho en un texto de la pantalla.", [txt("text", "el texto que hay que buscar"), NTH]),
    "clic_prop": step("finestres", "Clic junto a un texto: encima, debajo, a la izquierda o a la derecha.",
                      [txt("text", "el texto de referencia"), tria("on", "dónde", ("sobre", "sota", "esquerra", "dreta")),
                       num("píxels", "los píxeles", True, True)], True),
    "omple": step("finestres", "Escribe en el campo que hay junto a una etiqueta y comprueba que ha quedado escrito.",
                  [LABEL, txt("text", "el texto"), tria("on", "dónde está el campo", ("dreta", "sota", "dins"), True, nou=True), NEW_NTH]),
    "marca": step("finestres", "Deja marcada una casilla, opción o interruptor.", [LABEL, NEW_NTH]),
    "desmarca": step("finestres", "Deja desmarcada una casilla, opción o interruptor.", [LABEL, NEW_NTH]),
    "tria": step("finestres", "Elige una opción en un desplegable.", [LABEL, txt("opció", "la opción")], True),
    "marca_cella": step("finestres", "Marca la casilla de una rejilla (fila y columna). Si la fila es parte de otra («Lectura» dentro de «Lectura y ejecución»), escribe la fila entera que quieres.", [txt("fila", "la fila"), txt("columna", "la columna")], True),
    "desmarca_cella": step("finestres", "Desmarca la casilla de una rejilla (fila y columna).",
                           [txt("fila", "la fila"), txt("columna", "la columna")], True),
    "roda": step("finestres", "Gira la rueda del ratón hacia abajo o arriba.",
                 [tria("direcció", "la dirección", DIRS, alies=list(DIRS_ALIES)), num("n", "cuántos pasos", True, True)]),
    "roda_fins": step("finestres", "Gira la rueda hasta que el texto se vea.",
                      [txt("text", "el texto"), tria("direcció", "la dirección", DIRS, True, alies=list(DIRS_ALIES))], True),
    "clic_icona": step("finestres", "Clic en un botón sin texto, por el nombre que le da el sistema (no su forma); la zona es dalt, baix, esquerra, dreta, centre o dos juntas.",
                       [txt("nom", "el nombre del icono"), txt("zona", "la zona", True)]),
    "doble_clic_icona": step("finestres", "Doble clic en un icono.", [txt("nom", "el nombre del icono"), txt("zona", "la zona", True)]),
    "clic_dret_icona": step("finestres", "Clic derecho en un icono.", [txt("nom", "el nombre del icono"), txt("zona", "la zona", True)]),
    "clic": step("finestres", "Clic en unas coordenadas (0 a 100, en % de la ventana).",
                 [num("x", "la X"), num("y", "la Y"), SECS]),
    "doble_clic": step("finestres", "Doble clic en unas coordenadas (0 a 100).", [num("x", "la X"), num("y", "la Y"), SECS]),
    "clic_dret": step("finestres", "Clic derecho en unas coordenadas (0 a 100).", [num("x", "la X"), num("y", "la Y"), SECS]),
    "mou": step("finestres", "Mueve el ratón a unas coordenadas (0 a 100).", [num("x", "la X"), num("y", "la Y")]),
    # --- las comprobaciones y capturas
    "espera_text": step("comprovacions", "Espera a que un texto se vea en la pantalla.", [txt("text", "el texto que hay que esperar"), SECS]),
    "espera_no_text": step("comprovacions", "Espera a que un texto DEJE de verse.", [txt("text", "el texto"), SECS], True),
    "espera_calma": step("comprovacions", "Espera a que la pantalla lleve un rato quieta.", [num("segons", "los segundos", True)], True),
    "ha_de_sortir": step("comprovacions", "Justo después de una orden o acción: tiene que verse alguno de esos textos (A|B) en la salida o en la ventana de delante, o el paso falla. Es un trozo de texto, sin mayúsculas ni acentos y no una expresión regular; las cifras y las IP tienen que coincidir exactas. Segundos: 8 por defecto.",
                         [txt("text", "los textos (A|B)"), SECS], True),
    "ressalta": step("comprovacions", "Recuadro rojo alrededor de ese texto en la siguiente captura.", [txt("text", "el texto (A|B)")], True),
    "captura_vm": step("comprovacions", "Captura automática de la pantalla; el primer argumento es lo que debe verse (se comprueba) y el segundo es el texto que va al documento.",
                       [txt("què es veu", "qué se ve", True), txt("text", "el texto explicativo"),
                        tria("retall", "el recorte", ("finestra", "terminal", "tot"), True, nou=True)]),
    "captura": step("comprovacions", "Captura que prepara la persona (hay que evitarla).",
                    [txt("què", "qué tiene que salir"), txt("text", "el texto explicativo")]),
    # --- Packet Tracer
    "pc": step("pc", "Las órdenes, clics y capturas siguientes van a una ventana de Packet Tracer.", [txt("finestra", "el título de la ventana")]),
    "pc_obre": step("pc", "Abre la ventana de un aparato, su pestaña y, en Desktop, la utilidad.",
                    [txt("aparell", "el aparato"), txt("pestanya", "la pestaña"), txt("utilitat", "la utilidad", True)], True),
    "pc_ip": step("pc", "Pone la IP de un PC por su Command Prompt y lo comprueba.",
                  [txt("pc", "el PC"), txt("ip", "la IP"), txt("màscara", "la máscara"), txt("porta", "la puerta de enlace", True)], True),
    # --- otros
    "manual": step("altres", "Una acción que hace la persona (hay que evitarla).", [txt("text", "la acción")]),
    "pregunta": step("altres", "Pide un dato a la persona (solo si no se puede leer).", [arg("var", "la variable", "var"), txt("text", "qué se pregunta")]),
    "ip_de": step("altres", "Guarda la IP de una máquina en una variable.", [arg("var", "la variable", "var"), arg("id", "el id de la máquina", "id"),
                                                                          txt("nom", "el nombre", True)]),
    "espera": step("altres", "Espera esos segundos sin hacer nada.", [num("segons", "los segundos")]),
    "final": step("altres", "Última línea del código, siempre.", ()),
}

FUNCS = tuple(SPEC)
ARITY = {fn: len(s["args"]) for fn, s in SPEC.items() if fn != "final"}          # `final` lo pone la aplicación sola
OPTIONAL = {(fn, k) for fn, s in SPEC.items() for k, a in enumerate(s["args"]) if a["opcional"]}
NAMES = {fn: tuple(a["etiqueta"] for a in s["args"]) for fn, s in SPEC.items()}
VAR_FIRST = {fn for fn, s in SPEC.items() if s["args"] and s["args"][0]["tipus"] == "var"}     # pasos que definen una variable
PAD = {fn: len(s["args"]) if s["nou"] else len([a for a in s["args"] if not a.get("nou")]) for fn, s in SPEC.items()}   # cuántos guarda `a` aunque estén vacíos: los de la versión 1
MINARGS = {fn: max([k + 1 for k, a in enumerate(s["args"]) if not a["opcional"]], default=0) for fn, s in SPEC.items()}

STUDENT_VARS = {"ALUMNE", "COGNOM", "INICIALS", "USUARI"}
AUTO_VARS = {"NOM", "USUARI_VM", "HOST_VM"}          # las pone la aplicación (el último puede estar vacío)
COND_RE = re.compile(r'^(si_falla|(?:si_veu|si_no_veu|si_surt)\s+"(?:[^"\\]|\\.)*")\s+')   # condición delante de un paso
DINS_RE = re.compile(r'^dins\s+"(?:[^"\\]|\\.)*"\s+')                                      # y «dins "ventana"»
COND_CODE = {"falla": "si_falla", "veu": "si_veu", "noveu": "si_no_veu", "surt": "si_surt"}
COND_NAME = {"falla": "si falla el anterior", "veu": "si se ve", "noveu": "si NO se ve", "surt": "si sale en la salida"}
MOUSE = ("clic", "doble_clic", "clic_dret", "mou")
TEXTCLICK = ("clic_text", "doble_clic_text", "clic_dret_text")
RESERVED = STUDENT_VARS | AUTO_VARS | {
    "PRACTICA", "TITOL", "MODUL", "RA", "PROFESSOR", "CURS", "DIR", "DOC", "CONF", "N", "TERM_WID", "VMS", "VM_NOMS", "VM_ACTUAL",
    "PATH", "HOME", "USER", "IFS", "PWD", "SHELL", "LANG", "TERM", "DISPLAY", "HOSTNAME", "RANDOM", "UID", "PS1",
}
HEADERS = ("PRACTICA", "TITOL", "MODUL", "RA", "PROFESSOR", "CURS")
MARK = "# ===================== COS DE LA PRÀCTICA ====================="

# teclas que sabe pulsar la máquina (las mismas que `vm.KEYS`; una prueba lo comprueba)
KEYS = ("return", "enter", "tab", "escape", "esc", "space", "backspace", "delete", "insert", "up", "down", "left", "right", "home", "end",
        "prior", "page_up", "next", "page_down", "pageup", "pagedown", "repag", "avpag", "supr", "menu", "print", "ctrl", "control",
        "shift", "alt", "altgr", "super", "win", "windows", "meta", "f11", "f12", "capslock", "bloqmayus", "printscreen", "inicio", "fin",
        "numlock"
        ) + tuple(f"f{i}" for i in range(1, 11)) + tuple("abcdefghijklmnopqrstuvwxyz0123456789")

NUM_RE = re.compile(r"\d+(\.\d+)?")
VAR_NAME = re.compile(r"[A-Z][A-Z0-9_]*")
ID_RE = re.compile(r"[A-Za-z0-9_]+")
# en el JSON (lo que guarda el editor y lee el motor) un $ que va tal cual se escribe \$, y las barras que van justo
# delante de un $ se doblan: así «echo \$NOM» llega a la máquina sin cambiar y «C:\dades\\$COGNOM» sigue siendo variable
DOLLAR_RE = re.compile(r"(\\*)\$(\{)?([A-Za-z_][A-Za-z0-9_]*)?(\})?")
LIT = "\x00"          # marca de un $ escapado mientras se lee una línea (ver scan_line)
NO_COND = ("titol", "text", "context", "final", "fitxer", "linia", "fi_fitxer")      # pasos que no admiten condición
DINS_OK = TEXTCLICK + ("clic_prop", "omple", "marca", "desmarca", "tria", "marca_cella", "desmarca_cella", "roda_fins", "clic_icona",
                       "doble_clic_icona", "clic_dret_icona", "espera_text", "espera_no_text", "ha_de_sortir", "ressalta")
NO_ACTION = ("titol", "text", "context", "vm", "pregunta", "ip_de", "xarxa_nat", "connecta_xarxa", "connecta_pont", "pc", "final")
SHELL = ("executa", "executa_tot", "repeteix_fins", "executa_error", "neteja")        # pasos cuyo primer argumento es una orden


def usage(fn):
    """La firma del paso, como en la tabla: executa "ordre" [segons]."""
    args = SPEC[fn]["args"]

    def one(k, a):
        s = f'"{a["nom"]}"' if a["tipus"] in ("text", "tria") else a["nom"]
        # entre corchetes solo lo que se puede quitar: si detrás va uno obligatorio, este también hay que escribirlo (aunque sea vacío)
        return f"[{s}]" if a["opcional"] and all(b["opcional"] for b in args[k:]) else s
    return " ".join([fn] + [one(k, a) for k, a in enumerate(args)])


def in_options(a, v):
    """¿Está `v` entre las opciones del argumento? Una opción que acaba en «…» vale como principio («re:…»)."""
    v = v.lower()
    return any(v == o or (o.endswith("…") and v.startswith(o[:-1])) for o in a["opcions"] + a.get("alies", []))


def bad_value(a, v):
    """Por qué un valor no sirve para ese argumento (en catalán), o None si sirve."""
    if v == "":
        return None if a["opcional"] else "no pot ser buit"
    t = a["tipus"]
    if t == "num":
        return None if re.fullmatch(r"\d+" if a.get("enter") else NUM_RE, v) else "ha de ser un número" + (" enter" if a.get("enter") else "")
    if t == "id":
        return None if ID_RE.fullmatch(v) else "ha de ser una paraula curta sense espais (lletres, xifres i _)"
    if t == "var":
        if not VAR_NAME.fullmatch(v) or v in RESERVED:
            return "ha de ser un nom en majúscules sense espais (p. ex. IP_KALI) que no sigui un de reservat"
    if t == "tria" and not in_options(a, v):
        return "ha de ser un d'aquests: " + ", ".join(a["opcions"])
    return None


# ---------------------------------------------------------------- el $ en el JSON

def _seal(word):
    """Una palabra ya leída, tal como se guarda en el JSON: el $ escapado pasa a \\$ y las barras de delante de un $ se doblan."""
    return re.sub(r"(\\*)([$\x00])", lambda m: m.group(1) * 2 + ("\\$" if m.group(2) == LIT else "$"), word)


def used_vars(text):
    """Las variables que usa un texto del JSON (las de un $ con un número impar de barras delante van tal cual)."""
    return [m.group(3) for m in DOLLAR_RE.finditer(text or "") if m.group(3) and not len(m.group(1)) % 2]


def expand(text, value):
    """Pone las variables en un texto del JSON. `value(nombre)` da el valor, o None si se deja tal cual. Las barras de
    delante de un $ cuentan la mitad y, si sobra una, el $ va tal cual."""
    def rep(m):
        bars, lit = m.group(1)[:len(m.group(1)) // 2], len(m.group(1)) % 2
        if not lit and m.group(3) and bool(m.group(2)) == bool(m.group(4)):
            v = value(m.group(3))
            if v is not None:
                return bars + v
        return bars + m.group(0)[len(m.group(1)):]
    return DOLLAR_RE.sub(rep, text or "")


# ---------------------------------------------------------------- lectura de una línea

def scan_line(line):
    """Recorre una línea como lo haría bash. Devuelve (error, variables usadas, palabras); las palabras van como en el
    JSON (ver _seal)."""
    used, words, cur, in_word = [], [], [], False
    state, i, n = None, 0, len(line)

    def var_at(j):
        m = re.match(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)(\}?)", line[j:])
        if not m:
            return None, "un $ que no és una variable s'ha d'escapar com \\$"
        if line[j + 1] == "{" and m.group(2) != "}":
            return None, "només es permet ${VAR} sense operadors"
        return m, None

    while i < n:
        c = line[i]
        if state is None:
            if c in " \t":
                if in_word:
                    words.append(_seal("".join(cur))); cur, in_word = [], False
            elif c in "'\"":
                state, in_word = c, True
            elif c == "#" and not in_word:
                break
            elif re.match(r"[A-Za-z0-9_.+-]", c):
                cur.append(c); in_word = True
            else:
                return f"caràcter {c!r} fora de cometes (els arguments van entre cometes)", used, words
        elif state == "'":
            if c == "'":
                state = None
            else:
                cur.append(c)      # entre simples no hay escapadas, pero las variables de la aplicación se cambian igual
        else:  # dins de cometes dobles
            if c == "\\":
                if i + 1 >= n:
                    return "barra invertida al final de la línia", used, words
                # como en bash: dentro de comillas dobles la barra solo «escapa» a \ " $ y `; delante de cualquier
                # otra letra se queda tal cual. Así una ruta de Windows escrita normal ("C:\Windows") no pierde las barras
                nxt = line[i + 1]
                cur.append(LIT if nxt == "$" else nxt if nxt in '\\"`' else c + nxt); i += 2
                continue
            if c == '"':
                state = None
            elif c == "`":
                return "accent greu sense escapar (\\`)", used, words
            elif c == "$":
                m, err = var_at(i)
                if err:
                    return err, used, words
                used.append(m.group(1)); cur.append(m.group(0)); i += m.end()
                continue
            else:
                cur.append(c)
        i += 1
    if state is not None:
        return "cometes sense tancar (cada crida ha d'anar en una sola línia)", used, words
    if in_word:
        words.append(_seal("".join(cur)))
    return None, used, words


def split_line(line):
    """Separa la condición y el «dins» del paso. Devuelve {"c", "ct", "w", "rest", "used", "err"}: `c` es el
    nombre de la condición en el JSON ('' si no hay), `w` el título de la ventana (None si no hay «dins»)."""
    out = {"c": "", "ct": "", "w": None, "rest": line, "used": [], "err": None}
    for rx, key in ((COND_RE, "c"), (DINS_RE, "w")):
        m = rx.match(out["rest"])
        if m:
            err, used, words = scan_line(m.group(0))
            if err:
                out["err"] = err
                return out
            out["used"] += used
            if key == "c":
                out["c"] = next(k for k, v in COND_CODE.items() if v == words[0])
                out["ct"] = words[1] if len(words) > 1 else ""
            else:
                out["w"] = words[1]
            out["rest"] = out["rest"][m.end():]
    if COND_RE.match(out["rest"]):
        out["err"] = "la condició (si_falla, si_veu, si_no_veu, si_surt) va abans de «dins», i només se'n pot posar una"
    elif DINS_RE.match(out["rest"]):
        out["err"] = "només es pot posar un «dins»"
    elif re.fullmatch(r"(si_falla|si_veu|si_no_veu|si_surt|dins)(\s.*)?", out["rest"]):
        out["err"] = "la condició no té darrere cap pas o li falta el text entre cometes (si_veu \"text\" pas)"
    return out


def unknown_step(fn):
    near = difflib.get_close_matches(fn, FUNCS, n=1, cutoff=0.7)
    return f"Pas desconegut «{fn}». " + (f"Volies dir «{near[0]}»?" if near else "Passos permesos: " + ", ".join(FUNCS) + ".")


# ---------------------------------------------------------------- validación del código

AVOID = (  # (qué hace sola la aplicación, patrón del texto de un `manual`)
    ("engegar o encendre la màquina", r"\b(engega|engegar|encén|encendre|enciende|encender|arrenca|arrencar|arranca|arrancar|inicia la (m[aà]quina|vm))\b"),
    ("iniciar sessió", r"inici(a|ar|eu) (la )?ses{1,2}i[oó]|inicia(r)? sesi[oó]n|\blog ?in\b"),
    ("obrir una terminal", r"\b(obre|obrir|abre|abrir)\b.{0,25}\b(terminal|consola|cmd|símbol del sistema|s[ií]mbolo del sistema)\b"),
    ("escriure la contrasenya", r"\b(escriu|escriure|escribe|escribir|introdueix|introduce|teclea|posa|pon)\b.{0,30}\b(contrasenya|contraseña|password)\b"),
    ("acceptar l'avís d'administrador", r"\b(uac|control de cuentas|control de comptes|permís d'administrador|permiso de administrador)\b"),
)
ASK_READABLE = r"\b(ip|adreça|dirección|direccion)\b|\b(nom|nombre) de(l| la| l')?\s*(equip|m[aà]quina|host|servidor)\b|\bhostname\b"
CLEANUP = (r"\b(userdel|deluser|groupdel|delgroup|rmdir|Remove-Local\w+|Remove-Item)\b|\brm\s+-\w*r|\bdel\s+/|"
           r"\bnet\s+(user|localgroup)\b.*/delete|\bapt(-get)?\s+(remove|purge)\b|\bdrop\s+(database|table|user)\b")
EDITORS = r"\b(nano|vi|vim)\b"
SUDO_NEWPW = re.compile(r"\bsudo\s+(?:-\S+\s+)*(passwd|adduser)\b")      # contraseñas NUEVAS: las pregunta passwd/adduser y las escribe el guion
YES_NO = {"s", "n", "y", "si", "sí", "sì", "no", "yes", "oui"}
GENERIC_OPEN = {  # textos que pueden verse ANTES de abrir nada (escritorio, barra lateral, otra ventana): `obre` no abriría
    "home", "carpeta personal", "inicio", "inici", "start", "archivos", "files", "file system", "sistema de archivos",
    "escritorio", "desktop", "papelera", "trash", "documentos", "documents", "descargas", "downloads", "red", "network",
    "usuarios", "users", "equipo", "este equipo", "computer", "this pc", "configuración", "settings", "terminal",
    "aplicaciones", "applications", "actividades", "activities", "buscar", "search", "aceptar", "cancelar", "ok", "cancel",
}


def _check(body):
    """Recorre el cuerpo del código. Devuelve (errores, avisos, estadísticas); errores y avisos son listas de (línea, mensaje)."""
    errors, warns, defined = [], [], set()
    stats = {"auto": 0, "manual": 0, "preguntes": []}
    real = [(i + 1, l.strip()) for i, l in enumerate(body.splitlines()) if l.strip() and not l.strip().startswith("#")]
    if not real:
        return [(0, "El cos és buit.")], warns, stats
    if real[-1][1] != "final":
        errors.append((0, "L'última línia ha de ser exactament: final"))
    new_pw = None       # tras «sudo passwd/adduser»: [línea, cuántos `escriu` seguidos son contraseñas nuevas]
    block = pc_on = ed = prev_sudo = pending = None   # línea del `fitxer` abierto; hay `pc`; editor visto; `sudo` en el paso anterior; `ressalta`
    action = ctx = started = False                    # ya hubo una orden o acción; ya hay `context`; ya hubo una orden que no es limpieza
    steps = 0
    for n, line in real:
        def bad(msg):
            errors.append((n, msg))
        sp = split_line(line)
        if sp["err"]:
            bad(f"{sp['err']} → {line[:80]}")
            continue
        m = re.match(r"[^\s\"'$]+", sp["rest"])
        fn = m.group(0) if m else ""
        if fn not in SPEC:
            bad(f"{unknown_step(fn)} Trobat: {sp['rest'][:60]}")
            continue
        err, used, words = scan_line(sp["rest"])
        if err:
            bad(f"{err} → {line[:80]}")
            continue
        a, spec = words[1:], SPEC[fn]["args"]
        if any(re.search(r"\w\\\$\{?[A-Za-z_]", w) for w in a):
            warns.append((n, "una barra just davant de $ es perd (\\$ és un $ que va tal qual): en una ruta amb variable "
                             "escriu dues barres, C:\\Users\\\\$USUARI_VM; si el $ no és variable, tres (\\\\\\$)"))
        for v in sp["used"] + used:
            if v not in STUDENT_VARS | AUTO_VARS and v not in defined:
                bad(f"la variable ${v} no s'ha omplert abans amb pregunta, llegeix o ip_de (si és de la màquina, escapa-la: \\${v}).")
        # bloque `fitxer … fi_fitxer`
        if block and fn not in ("linia", "fi_fitxer", "final"):
            bad(f"dins del bloc «fitxer» (obert a la línia {block}) només hi pot haver «linia»; falta «fi_fitxer» abans de «{fn}»")
            block = None
        elif not block and fn in ("linia", "fi_fitxer"):
            bad(f"«{fn}» només va entre «fitxer» i «fi_fitxer»")
        if fn == "final" and n != real[-1][0]:
            bad("«final» només pot ser l'última línia")
        # condiciones y «dins»
        c, ct, w = sp["c"], sp["ct"], sp["w"]
        if (c or w is not None) and fn in NO_COND:
            bad(f"«{fn}» no admet condicions ni «dins»")
        if w is not None and fn not in DINS_OK and fn not in NO_COND:
            bad(f"«dins» només serveix en passos que busquen a la pantalla (clic_text, omple, marca, espera_text…), no en «{fn}»")
        if w == "" or (c in ("veu", "noveu", "surt") and not ct):
            bad("el text de la condició o del «dins» no pot ser buit")
        if c == "falla" and steps == 0:
            bad("si_falla no pot ser al primer pas: no hi ha cap pas anterior que pugui fallar")
        if c == "surt" and not action:
            bad("si_surt necessita una ordre abans (mira la sortida de l'última ordre executada)")
        # argumentos
        lo, hi = MINARGS[fn], len(spec)
        if not lo <= len(a) <= hi:
            bad(f"{fn} porta {lo if lo == hi else f'{lo} a {hi}'} arguments: {usage(fn)}")
            continue
        steps += fn not in ("titol", "text", "context")
        ok = True
        for sp_, v in zip(spec, a):
            msg = bad_value(sp_, v)
            if msg:
                bad(f"{fn}: l'argument «{sp_['nom']}» {msg} → {usage(fn)}")
                ok = False
        if not ok:
            continue
        # reglas de cada paso
        if fn in MOUSE and any(float(v) > 100 for v in a[:2]):
            bad(f"{fn}: X i Y van de 0 a 100 (% de la finestra)")
        elif fn == "tecla":
            for p in a[0].lower().split("+"):
                if p.strip() not in KEYS:
                    named = [k for k in KEYS if len(k) > 1 and not re.fullmatch(r"f\d+", k)]
                    bad(f"la tecla {p!r} no existeix. Noms vàlids: {', '.join(named)}, f1 … f12, o una lletra o xifra; es combinen amb + (p. ex. ctrl+alt+t)")
                    break
        elif fn == "llegeix" and a[1].lower().startswith("re:"):
            try:
                if re.compile(a[1][3:]).groups != 1:
                    bad("llegeix amb «re:» necessita exactament un grup entre parèntesis, p. ex. re:IP (\\S+)")
            except re.error as e:
                bad(f"llegeix: l'expressió regular no es pot compilar ({e})")
        elif fn == "fitxer":
            if a[0][:1] not in "/~":
                bad("fitxer: la ruta ha de ser absoluta (/etc/…) o començar per ~/")
            block = n
        elif fn == "fi_fitxer":
            block = None
        elif fn in ("pc_obre", "pc_ip") and not pc_on:
            bad(f"{fn} necessita un «pc» abans (p. ex. pc \"Cisco Packet Tracer\")")
        elif fn in ("ha_de_sortir", "llegeix") and not action:
            bad(f"{fn} va després d'una ordre o d'una acció (no hi ha res a mirar)")
        if fn in ("pc", "vm"):
            pc_on = fn == "pc"
        if fn in VAR_FIRST:
            defined.add(a[0])
            stats["preguntes"] += [a[0]] if fn == "pregunta" else []
        # estadísticas y avisos
        stats["auto"] += fn == "captura_vm"
        stats["manual"] += fn == "captura"
        if fn in ("manual", "pregunta"):
            text = a[-1].lower()
            hits = [what for what, rx in AVOID if fn == "manual" and re.search(rx, text, re.I)]
            if fn == "pregunta" and re.search(ASK_READABLE, text, re.I):
                hits = ["llegir la IP o el nom de la màquina: fes servir llegeix o ip_de"]
            if hits:
                warns.append((n, f"Ja no cal: l'aplicació ho fa sola ({hits[0]}). Treu el pas «{fn}»."))
        if fn == "captura_vm" and (not a[0] or a[0] == a[1]):
            warns.append((n, "captura_vm: el primer argument ha de dir què es veu a la pantalla (és el que es comprova), diferent del text explicatiu"))
        if fn in ("obre", "obre_admin") and len(a) > 1:
            generic = [t.strip() for t in a[1].split("|") if t.strip().lower().rstrip(".:…") in GENERIC_OPEN]
            if generic:
                warns.append((n, f"{fn}: «{generic[0]}» ja pot ser a la pantalla abans d'obrir res (escriptori, barra lateral, una altra finestra) "
                                 "i llavors no s'obre el programa. Espera un text que només surti amb la finestra NOVA: el seu títol "
                                 "(«Thunar», «Mousepad») o un text del seu panell («Cableado|VPN»)"))
        if fn == "titol" and pending:      # el recuadro es para la captura siguiente: no pasa a otro apartado
            warns.append((pending, "ressalta sense cap captura_vm després (abans del següent apartat): el recuadre no s'usarà a la captura que toca"))
            pending = None
        if fn == "ressalta":
            pending = pending or n
        elif fn == "captura_vm":
            pending = None
        if fn == "escriu" and prev_sudo and a[0].strip().lower() not in YES_NO:
            if new_pw and new_pw[1]:
                new_pw[1] -= 1
            else:
                warns.append((n, f"escriu després de «sudo» (línia {prev_sudo}): la contrasenya de sudo l'escriu l'alumne, no el guió"))
                new_pw = None
        if not (fn == "escriu" and prev_sudo and new_pw):       # (los `escriu` de las contraseñas nuevas no cortan la cadena)
            prev_sudo = n if fn in SHELL and re.search(r"\bsudo\b", a[0]) else None
            m_pw = SUDO_NEWPW.search(a[0]) if prev_sudo else None
            new_pw = [n, 2 if m_pw.group(1) == "passwd" else 9] if m_pw else None
        if ed:
            ed[1] += fn == "tecleja"
            if ed[1] == 3:
                warns.append((ed[0], "Un editor (nano/vi) i tres o més «tecleja» seguits: és més fiable escriure l'arxiu amb fitxer … linia … fi_fitxer"))
            if ed[1] >= 3 or fn not in ("tecleja", "tecla", "espera", "espera_text", "espera_calma"):
                ed = None
        if fn == "executa" and re.search(EDITORS, a[0]):
            ed = [n, 0]
        if fn == "executa":
            if not started and re.search(CLEANUP, a[0], re.I):
                warns.append((n, "Sembla una ordre de neteja al principi: si és per poder repetir la pràctica, fes-la amb «neteja» (els seus errors no compten)"))
            else:
                started = True
        ctx = ctx or fn == "context"
        action = action or fn not in NO_ACTION
    if block:
        errors.append((block, "bloc «fitxer» sense tancar: falta «fi_fitxer»"))
    if pending:
        warns.append((pending, "ressalta sense cap captura_vm després: el recuadre no s'usarà"))
    if not ctx:
        warns.append((0, "El guió no té cap «context»: afegeix-ne un amb l'objectiu de la pràctica perquè la IA sàpiga què es vol aconseguir"))
    return sorted(errors, key=lambda e: e[0]), sorted(warns, key=lambda e: e[0]), stats


def fmt(n, msg):
    return f"Línia {n}: {msg}" if n else msg


def check_body(body):
    """Devuelve (errores, estadísticas). Solo acepta llamadas a los pasos permitidos."""
    errors, _, stats = _check(body)
    return [fmt(n, m) for n, m in errors][:25], stats


def _header_value(raw):
    """El texto de una cabecera entre comillas, sin las barras de escapar; None si tiene comillas, $ o ` sin escapar."""
    return re.sub(r'\\([\\"$`])', r"\1", raw) if re.fullmatch(r'(?:[^\\"$`]|\\.)*', raw) else None


def check_code(text):
    """Valida un guion entero (cabecera y cuerpo). Devuelve (errores, avisos): textos con su número de línea."""
    lines = text.splitlines()
    mark = next((i + 1 for i, l in enumerate(lines) if l.strip() == MARK), 0)       # los .sh antiguos llevan una cabecera de bash
    errors, head, body = [], {}, []
    for n, raw in enumerate(lines, 1):
        m = re.match(r'\s*([A-Z][A-Z_]*)="(.*)"\s*$', raw)
        is_head = bool(m) and (m.group(1) in HEADERS or n > mark)
        if is_head:
            key, val = m.group(1), _header_value(m.group(2))
            if key not in HEADERS:
                errors.append((n, f"capçalera desconeguda {key}: només hi ha {', '.join(HEADERS)}"))
            elif key in head:
                errors.append((n, f"capçalera {key} repetida"))
            elif val is None:
                errors.append((n, f"{key}: dins de les cometes cal escapar \\ \" $ i ` (com \\\\ \\\" \\$ \\`)"))
            else:
                head[key] = val
        body.append("" if n <= mark or is_head or raw.strip().startswith("```") else raw)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,39}", head.get("PRACTICA", "")):
        errors.append((0, 'Falta la capçalera PRACTICA="…": un codi curt sense espais ni accents (p. ex. ISO-A2.3)'))
    if not head.get("TITOL", "").strip():
        errors.append((0, 'Falta la capçalera TITOL="…" amb el títol de l\'activitat'))
    for key in HEADERS[2:]:
        if len(head.get(key, "")) > 200:
            errors.append((0, f"{key} és massa llarg (màxim 200 caràcters)"))
    berr, warns, _ = _check("\n".join(body))
    errors = sorted(errors + berr, key=lambda e: e[0])
    return [fmt(n, m) for n, m in errors], [fmt(n, m) for n, m in warns]


# ---------------------------------------------------------------- del editor al script

def clean(v):
    return re.sub(r"[\r\n\t]+", " ", str(v or "")).strip()


def quote(s, known):
    """Entre comillas dobles. $VAR solo se deja como variable si existe; el resto de $ va literal. Lee el $ del JSON
    como `expand`: las barras de delante de un $ cuentan la mitad y, si sobra una, el $ va tal cual."""
    out, i = [], 0
    while i < len(s):
        c = s[i]
        bars = re.match(r"\\+(?=\$)", s[i:])
        if bars:
            k = bars.end()
            out.append("\\\\" * (k // 2) + ("\\$" if k % 2 else ""))
            i += k + k % 2
            continue
        if c == "$":
            m = re.match(r"\$(\{)?([A-Za-z_][A-Za-z0-9_]*)(\})?", s[i:])
            if m and m.group(2) in known and bool(m.group(1)) == bool(m.group(3)):
                out.append(m.group(0)); i += m.end()
                continue
            out.append("\\$")
        elif c in '\\"`':
            out.append("\\" + c)
        else:
            out.append(c)
        i += 1
    return '"' + "".join(out) + '"'


def esc(s):
    return re.sub(r'([\\"$`])', r"\\\1", s)


def build_doc(doc):
    """Devuelve errores, avisos, script, estadísticas y nombre del archivo."""
    errors, warnings, lines, owner = [], [], [], []      # `owner[k]`: de qué paso viene la línea k del cuerpo
    known = set(STUDENT_VARS | AUTO_VARS)
    steps = doc.get("steps") or []
    defs = {clean((st.get("a") or [""])[0]) for st in steps if st.get("fn") in VAR_FIRST}      # variables que algún paso rellena

    def err(i, msg):
        errors.append({"step": i, "msg": msg})

    def forward(i, text):
        for v in used_vars(text):
            if v in defs and v not in known:
                err(i, f"La variable ${v} se usa antes de definirla: tiene que estar antes la línea que la rellena (pregunta, ip_de o llegeix).")

    for i, st in enumerate(steps):
        fn = st.get("fn")
        if fn not in ARITY:
            err(i, "Tipo de paso desconocido.")
            lines.append("# ?"); owner.append(i)
            continue
        spec = SPEC[fn]["args"]
        raw = list(st.get("a") or []) + ["", "", "", ""]
        a = [re.sub(r"[\r\n]+", " ", str(x or "")) if fn == "linia" else clean(x) for x in raw[:ARITY[fn]]]
        for k, v in enumerate(a):
            if not v and (fn, k) not in OPTIONAL:
                err(i, f"Falta rellenar {NAMES[fn][k]}.")
        out = []
        for k, (sp, v) in enumerate(zip(spec, a)):
            t = sp["tipus"]
            if t == "num" and v:
                v = v.replace(",", ".")
                if fn in MOUSE:
                    v = v.rstrip("%").strip()
                if not re.fullmatch(r"\d+" if sp.get("enter") else NUM_RE, v) or (fn in MOUSE and k < 2 and float(v) > 100):
                    err(i, "X e Y van de 0 a 100 (% de la ventana de la VM) y los segundos son un número." if fn in MOUSE
                        else f"«{sp['etiqueta']}» tiene que ser un número" + (" entero" if sp.get("enter") else "") + " (o dejarse vacío).")
                    v = "0"
            elif t == "var" and v and (not VAR_NAME.fullmatch(v) or v in RESERVED):
                err(i, "La variable va en mayúsculas, sin espacios (p. ej. IP_KALI), y no puede ser una de las reservadas.")
                v = "X"
            elif t == "id" and v and not ID_RE.fullmatch(v):
                err(i, "El id de la máquina es una palabra corta sin espacios (p. ej. kali).")
                v = "vm"
            elif t == "tria" and v and not in_options(sp, v):
                err(i, f"«{sp['etiqueta']}» tiene que ser uno de: {', '.join(sp['opcions'])}.")
            elif t == "text":
                forward(i, v)
            if not v and not sp["opcional"] and t in ("var", "id", "num"):
                v = {"var": "X", "id": "vm", "num": "0"}[t]
            out.append(v if v and t in ("var", "id", "num") else quote(v, known))
        while out and out[-1] == '""' and spec[len(out) - 1]["opcional"] and fn != "linia":
            out.pop()
        if fn in VAR_FIRST:
            known.add(a[0] if VAR_NAME.fullmatch(a[0]) and a[0] not in RESERVED else "X")
        line = " ".join([fn] + out)
        cond, ct, win, pre = st.get("c") or "", clean(st.get("ct")), clean(st.get("w")), ""
        if cond and cond not in COND_CODE:
            err(i, f"Condición desconocida: {cond!r} (valen {', '.join(COND_CODE)}).")
        elif cond == "falla":
            pre = "si_falla "
            if i == 0 or fn in ("titol", "text"):
                err(i, "«Si falla el anterior» solo sirve en pasos de acción y no en el primero.")
        elif cond:
            if not ct:
                err(i, f"Falta el texto de la condición «{COND_NAME[cond]}».")
            forward(i, ct)
            pre = f"{COND_CODE[cond]} {quote(ct, known)} "
        if win:
            forward(i, win)
            pre += f"dins {quote(win, known)} "
        line = pre + line
        if fn == "titol" and "." not in a[0] and lines:
            lines.append(""); owner.append(-1)
        if fn == "titol":
            nxt = steps[i + 1] if i + 1 < len(steps) else None
            lvl = lambda t: clean(t).count(".")
            if nxt is None or (nxt.get("fn") == "titol" and lvl((nxt.get("a") or [""])[0]) <= lvl(a[0])):
                warnings.append({"step": i, "msg": "Este título se queda sin contenido debajo."})
        lines.append(line); owner.append(i)
    body = "\n".join(lines + ["final"])
    owner.append(-1)
    practica = clean(doc.get("practica"))
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,39}", practica):
        err(-1, "El código de la práctica es corto y sin espacios ni acentos (p. ej. ISO-A2.3).")
    titol = clean(doc.get("titol"))[:200]
    if not titol:
        err(-1, "Falta el título de la actividad.")
    head = f'PRACTICA="{practica}"\nTITOL="{esc(titol)}"\n'
    for key in HEADERS[2:]:
        val = clean(doc.get(key.lower()))[:200]
        head += f'{key}="{esc(val)}"\n' if val else ""
    code = head + "\n" + body + "\n"
    back_err, back_warn, stats = _check(body)
    flagged = {e["step"] for e in errors}
    owner_of = lambda n: owner[n - 1] if 0 < n <= len(owner) else -1
    errors += [{"step": owner_of(n), "msg": m} for n, m in back_err if owner_of(n) < 0 or owner_of(n) not in flagged][:25]
    warnings += [{"step": owner_of(n), "msg": m} for n, m in back_warn]
    return errors, warnings, code, stats


def import_script(text):
    """Convierte un .sh ya hecho en pasos del editor."""
    doc = {"practica": "", "titol": "", "modul": "", "ra": "", "professor": "", "curs": "", "fitxer": "", "steps": []}
    problems, ended = [], False      # `ended`: lo último que hay es la línea `final` (si no, el código llegó cortado)
    for key in HEADERS:
        m = re.search(rf'^\s*{key}="(.*)"\s*$', text, re.M)
        if m:
            doc[key.lower()] = m.group(1) if key == "PRACTICA" else re.sub(r'\\([\\"$`])', r"\1", m.group(1))
    body = text.split(MARK, 1)[1] if MARK in text else text  # también abre los .sh antiguos
    for n, raw in enumerate(body.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith(("#", "```")) or line == "final" or re.match(rf"({'|'.join(HEADERS)})=", line):
            ended = ended or line == "final"
            continue
        ended = False
        sp = split_line(line)
        err, _, words = scan_line(sp["rest"]) if not sp["err"] else (sp["err"], None, [])
        if not err and not words:
            err = "no hi ha cap pas"
        elif not err and words[0] not in ARITY:
            err = unknown_step(words[0])
        elif not err and len(words) - 1 > ARITY[words[0]]:
            err = f"massa arguments: {usage(words[0])}"
        if err:
            problems.append(f"Línea {n} no reconocida ({err}): {line[:70]}")
            continue
        if words[0] == "pregunta" and len(words) > 1 and words[1] in STUDENT_VARS:
            continue   # los scripts antiguos preguntaban los datos del alumno; ahora los pone la aplicación
        cond = {k: v for k, v in (("c", sp["c"]), ("ct", sp["ct"]), ("w", sp["w"])) if v}
        doc["steps"].append({"fn": words[0], "a": (words[1:] + ["", "", "", ""])[:max(PAD[words[0]], len(words) - 1)], **cond})
    if doc["steps"] and not ended:
        problems.append("Al final: falta la última línea, «final», así que el código parece cortado (el código se cortó o "
                        "no se copió entero). Pide el código entero otra vez (al Asistente o a quien lo haya escrito) y "
                        "vuelve a pegarlo.")
    doc["titol"] = doc["titol"] or doc["practica"]
    return doc, problems


# ---------------------------------------------------------------- línea de órdenes

def table():
    """La tabla del lenguaje en Markdown (la usa la skill): cada paso con su firma, su ayuda y los valores permitidos."""
    names = {"document": "El documento", "maquines": "Las máquinas", "ordres": "Las órdenes", "finestres": "Las ventanas",
             "comprovacions": "Comprobaciones y capturas", "pc": "Packet Tracer", "altres": "Otros"}
    out = ["Firma: `\"texto\"` es un argumento entre comillas dobles; `[...]` es opcional; `segons` y `n` son números sin comillas.", ""]
    for g, title in names.items():
        out += [f"### {title}", "", "| paso | qué hace |", "|---|---|"]
        for fn, s in SPEC.items():
            if s["grup"] != g:
                continue
            vals = "".join(f" Valores de «{a['nom']}»: {' | '.join(a['opcions'])}." for a in s["args"] if a["opcions"])
            out.append(f"| `{usage(fn)}` | {s['ajuda']}{vals} |")
        out.append("")
    out += ["### Condiciones y cabecera", "",
            "Delante de cualquier paso que actúe (no `titol`, `text`, `context`, `fitxer`, `linia`, `final`), en este orden: `[condición] [dins] paso`.", "",
            "| prefijo | qué hace |", "|---|---|",
            "| `si_falla` | El paso solo se hace si el anterior ha fallado (plan B; no en el primer paso). |",
            '| `si_veu "texto"` | Solo si ese texto se ve ahora en pantalla (ventanas que a veces salen). |',
            '| `si_no_veu "texto"` | Solo si ese texto NO se ve. |',
            '| `si_surt "texto"` | Solo si ese texto sale en la salida de la última orden. |',
            '| `dins "Título"` | El paso busca solo dentro de la ventana con ese título (solo en pasos que buscan en pantalla). |', "",
            'Cabecera, antes de los pasos: `PRACTICA="ISO-A2.3"` y `TITOL="..."` (obligatorias); `MODUL`, `RA`, `PROFESSOR`, `CURS` (opcionales). '
            "Variables de la app: `$ALUMNE`, `$COGNOM`, `$NOM`, `$INICIALS`, `$USUARI`, `$USUARI_VM`, `$HOST_VM`. "
            "Las que crean `llegeix`, `pregunta` e `ip_de` se usan como `$VAR`. Un `$` que no es variable se escribe `\\$`.", ""]
    return "\n".join(out)


def main(argv):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if argv[1:] == ["--passos"]:
        print(table())
        return 0
    if len(argv) != 2:
        print("Ús: python dsl.py guion.txt  |  python dsl.py --passos", file=sys.stderr)
        return 2
    try:
        with open(argv[1], encoding="utf-8") as f:
            errors, warnings = check_code(f.read())
    except OSError as e:
        print(f"No puc llegir {argv[1]}: {e}", file=sys.stderr)
        return 2
    for m in errors:
        print("ERROR  " + m)
    for m in warnings:
        print("AVÍS   " + m)
    print(f"{len(errors)} errors, {len(warnings)} avisos")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
