#!/usr/bin/env python3
"""Scripts ASIX: ejecutor de prácticas. Lee el código de la práctica (una lista
de pasos) y lo hace dentro de la máquina virtual de VirtualBox: escribe, hace
clic, espera, captura la pantalla y monta el documento. Sin IA.
"""
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import ai
import engine
import eyes
import vm as vmlib

APP = Path(__file__).resolve().parent
PORT = int(os.environ.get("SCRIPTS_ASIX_PORT", "8765"))
DATA = Path(os.environ.get("SCRIPTS_ASIX_DATA", Path.home() / ".local/share/scripts-asix"))
OUT = Path(os.environ.get("SCRIPTS_ASIX_OUT", Path.home() / "practiques"))
DOCS = DATA / "practiques"
TOKEN = secrets.token_urlsafe(24)

FUNCS = ("titol", "text", "pregunta", "ip_de", "xarxa_nat", "connecta_xarxa", "manual", "vm", "pc", "executa", "escriu", "tecleja", "tecla", "clic", "doble_clic",
         "clic_dret", "mou", "espera", "clic_text", "doble_clic_text", "clic_dret_text", "espera_text", "clic_icona",
         "doble_clic_icona", "clic_dret_icona",
         "obre", "omple", "marca", "desmarca", "roda",
         "captura_vm", "captura", "final")
STUDENT_VARS = {"ALUMNE", "COGNOM", "INICIALS", "USUARI"}
COND_RE = re.compile(r'^(si_falla|si_veu\s+"(?:[^"\\]|\\.)*")\s+')   # condición delante de un paso
MOUSE = ("clic", "doble_clic", "clic_dret", "mou")
TEXTCLICK = ("clic_text", "doble_clic_text", "clic_dret_text")
RESERVED = STUDENT_VARS | {
    "PRACTICA", "TITOL", "DIR", "DOC", "CONF", "N", "TERM_WID", "VMS", "VM_NOMS", "VM_ACTUAL",
    "PATH", "HOME", "USER", "IFS", "PWD", "SHELL", "LANG", "TERM", "DISPLAY", "HOSTNAME", "RANDOM", "UID", "PS1",
}

# ---------------------------------------------------------------- validación

def check_body(body):
    """Devuelve (errores, estadísticas). Solo acepta llamadas a las funciones permitidas."""
    errors, defined = [], set()
    stats = {"auto": 0, "manual": 0, "preguntes": []}
    lines = [l for l in body.splitlines()]
    real = [(i + 1, l.strip()) for i, l in enumerate(lines) if l.strip() and not l.strip().startswith("#")]
    if not real:
        return ["El cos és buit."], stats
    if real[-1][1] != "final":
        errors.append("L'última línia ha de ser exactament: final")
    for n, line in real:
        line = COND_RE.sub("", line, count=1)
        m = re.match(r"([A-Za-z_]+)(\s|$)", line)
        fn = m.group(1) if m else ""
        if fn not in FUNCS:
            errors.append(f"Línia {n}: només es permeten crides a {', '.join(FUNCS)}. Trobat: {line[:60]}")
            continue
        err, used, words = scan_line(line)
        if err:
            errors.append(f"Línia {n}: {err} → {line[:80]}")
            continue
        for v in used:
            if v not in STUDENT_VARS and v not in defined:
                errors.append(f"Línia {n}: la variable ${v} no s'ha omplert abans amb pregunta (i no es poden fer servir variables de l'entorn).")
        if fn == "pregunta":
            var = words[1] if len(words) > 1 else ""
            if not re.fullmatch(r"[A-Z][A-Z0-9_]*", var) or var in RESERVED:
                errors.append(f"Línia {n}: nom de variable no vàlid o reservat a pregunta: {var!r}")
            elif len(words) != 3:
                errors.append(f"Línia {n}: pregunta porta dos arguments: VAR \"text\"")
            else:
                defined.add(var)
                stats["preguntes"].append(var)
        elif fn == "ip_de":
            var = words[1] if len(words) > 1 else ""
            if not re.fullmatch(r"[A-Z][A-Z0-9_]*", var) or var in RESERVED:
                errors.append(f"Línia {n}: nom de variable no vàlid o reservat a ip_de: {var!r}")
            elif len(words) not in (3, 4) or not re.fullmatch(r"[A-Za-z0-9_]+", words[2]):
                errors.append(f"Línia {n}: ip_de porta la variable, l'id de la màquina i, opcionalment, el nom visible")
            else:
                defined.add(var)
        elif fn == "final" and len(words) != 1:
            errors.append(f"Línia {n}: final no porta arguments")
        elif fn == "captura_vm":
            stats["auto"] += 1
        elif fn == "captura":
            stats["manual"] += 1
        if fn in ("captura", "captura_vm") and len(words) != 3:
            errors.append(f"Línia {n}: {fn} porta exactament dos arguments entre cometes")
        if fn == "titol" and len(words) != 3:
            errors.append(f"Línia {n}: titol porta exactament dos arguments")
        if fn in ("clic", "doble_clic", "clic_dret", "mou", "espera") and not (
                2 <= len(words) <= 4 and all(re.fullmatch(r"\d+(\.\d+)?", w) for w in words[1:])):
            errors.append(f"Línia {n}: {fn} només porta números")
        if fn == "tecla" and len(words) == 2 and not re.fullmatch(r"[A-Za-z0-9_]+(\+[A-Za-z0-9_]+)*", words[1]):
            errors.append(f"Línia {n}: la tecla {words[1]!r} no té el format de xdotool (p. ex. Return, ctrl+c, alt+F4)")
        if fn in TEXTCLICK + ("espera_text",) and not (
                len(words) == 2 or (len(words) == 3 and re.fullmatch(r"\d+(\.\d+)?", words[2]))):
            errors.append(f"Línia {n}: {fn} porta el text entre cometes i, opcionalment, un número")
        if fn in ("text", "manual", "escriu", "tecla", "tecleja", "pc") and len(words) != 2:
            errors.append(f"Línia {n}: {fn} porta exactament un argument entre cometes")
        if fn == "executa" and not (len(words) == 2 or (len(words) == 3 and re.fullmatch(r"\d+(\.\d+)?", words[2]))):
            errors.append(f"Línia {n}: executa porta la comanda entre cometes i, opcionalment, els segons")
        if fn == "vm" and len(words) not in (2, 3):
            errors.append(f"Línia {n}: vm porta l'id i, opcionalment, el nom visible")
    return errors[:25], stats


def scan_line(line):
    """Recorre una línea como lo haría bash. Devuelve (error, variables usadas, palabras)."""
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
                    words.append("".join(cur)); cur, in_word = [], False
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
                cur.append(c)
        else:  # dins de cometes dobles
            if c == "\\":
                if i + 1 >= n:
                    return "barra invertida al final de la línia", used, words
                # como en bash: dentro de comillas dobles la barra solo «escapa» a \ " $ y `; delante de cualquier
                # otra letra se queda tal cual. Así una ruta de Windows escrita normal ("C:\Windows") no pierde las barras
                cur.append(line[i + 1] if line[i + 1] in '\\"$`' else c + line[i + 1]); i += 2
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
        words.append("".join(cur))
    return None, used, words


# ---------------------------------------------------------------- del editor al script

ARITY = {"titol": 2, "text": 1, "pregunta": 2, "ip_de": 3, "xarxa_nat": 2, "connecta_xarxa": 1, "pc": 1, "manual": 1, "vm": 2, "executa": 2, "escriu": 1,
         "tecla": 1, "captura_vm": 2, "captura": 2, "tecleja": 1, "clic": 3, "doble_clic": 3, "clic_dret": 3,
         "mou": 2, "espera": 1, "clic_text": 2, "doble_clic_text": 2, "clic_dret_text": 2, "espera_text": 2, "clic_icona": 2, "doble_clic_icona": 2, "clic_dret_icona": 2,
         "obre": 1, "omple": 2, "marca": 1, "desmarca": 1, "roda": 2}
OPTIONAL = {("vm", 1), ("ip_de", 2), ("executa", 1), ("clic", 2), ("doble_clic", 2), ("clic_dret", 2), ("clic_text", 1),
            ("doble_clic_text", 1), ("clic_dret_text", 1), ("espera_text", 1), ("roda", 1),
            ("clic_icona", 1), ("doble_clic_icona", 1), ("clic_dret_icona", 1)}
NAMES = {"titol": ("el número", "el título"), "text": ("el texto",), "pregunta": ("la variable", "qué se pregunta"),
         "ip_de": ("la variable", "el id de la máquina", "el nombre"), "pc": ("el título de la ventana",),
         "xarxa_nat": ("el nombre de la red", "la dirección de red"), "connecta_xarxa": ("el nombre de la red",),
         "manual": ("la acción",), "vm": ("el id", "el nombre"), "executa": ("la comanda", "los segundos"),
         "escriu": ("el texto",), "tecla": ("la tecla",), "captura_vm": ("qué se ve", "el texto explicativo"),
         "captura": ("qué tiene que salir", "el texto explicativo"), "tecleja": ("el texto",),
         "clic": ("la X", "la Y", "los segundos"), "doble_clic": ("la X", "la Y", "los segundos"),
         "clic_dret": ("la X", "la Y", "los segundos"), "mou": ("la X", "la Y"), "espera": ("los segundos",),
         "clic_text": ("el texto que hay que buscar", "cuál"), "doble_clic_text": ("el texto que hay que buscar", "cuál"),
         "clic_dret_text": ("el texto que hay que buscar", "cuál"), "espera_text": ("el texto que hay que esperar", "los segundos"),
         "clic_icona": ("el nombre del icono", "la zona"), "doble_clic_icona": ("el nombre del icono", "la zona"),
         "clic_dret_icona": ("el nombre del icono", "la zona"), "obre": ("el programa",),
         "omple": ("la etiqueta del campo", "el texto"), "marca": ("la etiqueta de la casilla",), "desmarca": ("la etiqueta de la casilla",), "roda": ("la dirección", "cuántos pasos")}


def clean(v):
    return re.sub(r"[\r\n\t]+", " ", str(v or "")).strip()


def quote(s, known):
    """Entre comillas dobles. $VAR solo se deja como variable si existe; el resto de $ va literal."""
    out, i = [], 0
    while i < len(s):
        c = s[i]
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


def build_doc(doc):
    """Devuelve errores, avisos, script, estadísticas y nombre del archivo."""
    errors, warnings, lines = [], [], []
    known = set(STUDENT_VARS)
    steps = doc.get("steps") or []
    seen_manual = warned_manual = False
    for i, st in enumerate(steps):
        fn = st.get("fn")
        if fn not in ARITY:
            errors.append({"step": i, "msg": "Tipo de paso desconocido."})
            lines.append("# ?")
            continue
        a = [clean(x) for x in (list(st.get("a") or []) + ["", "", ""])[:ARITY[fn]]]
        for k, v in enumerate(a):
            if not v and (fn, k) not in OPTIONAL:
                errors.append({"step": i, "msg": f"Falta rellenar {NAMES[fn][k]}."})
        if fn == "pregunta":
            if a[0] and (not re.fullmatch(r"[A-Z][A-Z0-9_]*", a[0]) or a[0] in RESERVED):
                errors.append({"step": i, "msg": "La variable va en mayúsculas, sin espacios (p. ej. IP_KALI), y no puede ser una de las reservadas."})
                a[0] = "X"
            line = f"pregunta {a[0] or 'X'} {quote(a[1], known)}"
            known.add(a[0])
        elif fn == "ip_de":
            if a[0] and (not re.fullmatch(r"[A-Z][A-Z0-9_]*", a[0]) or a[0] in RESERVED):
                errors.append({"step": i, "msg": "La variable va en mayúsculas, sin espacios (p. ej. IP_META), y no puede ser una de las reservadas."})
                a[0] = "X"
            if a[1] and not re.fullmatch(r"[A-Za-z0-9_]+", a[1]):
                errors.append({"step": i, "msg": "El id de la máquina es una palabra corta sin espacios (p. ej. meta)."})
                a[1] = "vm"
            line = f"ip_de {a[0] or 'X'} {a[1] or 'vm'}" + (f" {quote(a[2], known)}" if a[2] else "")
            known.add(a[0])
        elif fn == "vm":
            if a[0] and not re.fullmatch(r"[A-Za-z0-9_]+", a[0]):
                errors.append({"step": i, "msg": "El id de la máquina es una palabra corta sin espacios (p. ej. kali)."})
                a[0] = "vm"
            line = f"vm {a[0] or 'vm'}" + (f" {quote(a[1], known)}" if a[1] else "")
        elif fn == "executa":
            a[1] = a[1].replace(",", ".")
            if a[1] and not re.fullmatch(r"\d+(\.\d+)?", a[1]):
                errors.append({"step": i, "msg": "Los segundos de espera tienen que ser un número."})
                a[1] = ""
            line = f"executa {quote(a[0], known)}" + (f" {a[1]}" if a[1] else "")
        elif fn in MOUSE or fn == "espera":
            a = [x.replace(",", ".").rstrip("%").strip() for x in a]
            nums = []
            for k, v in enumerate(a):
                if not v:
                    continue
                ok = re.fullmatch(r"\d+(\.\d+)?", v) and (fn == "espera" or k == 2 or float(v) <= 100)
                if not ok:
                    errors.append({"step": i, "msg": "X e Y van de 0 a 100 (% de la ventana de la VM) y los segundos son un número."})
                    v = "0"
                nums.append(v)
            line = fn + " " + " ".join(nums or ["0"])
        elif fn in TEXTCLICK or fn == "espera_text":
            if a[1] and not re.fullmatch(r"\d+", a[1]):
                errors.append({"step": i, "msg": "El segundo campo es un número (o se deja vacío)."})
                a[1] = ""
            line = f"{fn} {quote(a[0], known)}" + (f" {a[1]}" if a[1] else "")
        else:
            line = fn + " " + " ".join(quote(x, known) for x in a)
        cond = st.get("c") or ""
        if cond == "falla":
            line = "si_falla " + line
            if i == 0 or fn in ("titol", "text"):
                errors.append({"step": i, "msg": "«Si falla el anterior» solo sirve en pasos de acción y no en el primero."})
        elif cond == "veu":
            if not clean(st.get("ct")):
                errors.append({"step": i, "msg": "Falta el texto de la condición «si se ve»."})
            line = f"si_veu {quote(clean(st.get('ct')), known)} " + line
        if fn == "titol" and "." not in a[0] and lines:
            lines.append("")
        if fn == "manual":
            seen_manual = True
        if fn in ("executa", "escriu", "tecla", "tecleja", "captura_vm") + MOUSE + TEXTCLICK and not seen_manual and not warned_manual:
            warned_manual = True
            warnings.append({"step": i, "msg": "Antes de la primera comanda conviene una acción manual para que el alumno encienda la VM y deje la terminal abierta."})
        if fn == "titol":
            nxt = steps[i + 1] if i + 1 < len(steps) else None
            lvl = lambda t: clean(t).count(".")
            if nxt is None or (nxt.get("fn") == "titol" and lvl((nxt.get("a") or [""])[0]) <= lvl(a[0])):
                warnings.append({"step": i, "msg": "Este título se queda sin contenido debajo."})
        lines.append(line)
    body = "\n".join(lines + ["final"])
    practica = clean(doc.get("practica"))
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,39}", practica):
        errors.append({"step": -1, "msg": "El código de la práctica es corto y sin espacios ni acentos (p. ej. ISO-A2.3)."})
    titol = clean(doc.get("titol"))[:200]
    if not titol:
        errors.append({"step": -1, "msg": "Falta el título de la actividad."})
    code = f'PRACTICA="{practica}"\nTITOL="' + re.sub(r'([\\"$`])', r"\\\1", titol) + '"\n\n' + body + "\n"
    backstop, stats = check_body(body)
    if not errors:
        errors += [{"step": -1, "msg": m} for m in backstop]
    return errors, warnings, code, stats


def import_script(text):
    """Convierte un .sh ya hecho en pasos del editor."""
    doc = {"practica": "", "titol": "", "fitxer": "", "steps": []}
    problems = []
    m = re.search(r'^\s*PRACTICA="(.*)"\s*$', text, re.M)
    if m:
        doc["practica"] = m.group(1)
    m = re.search(r'^\s*TITOL="(.*)"\s*$', text, re.M)
    if m:
        doc["titol"] = re.sub(r'\\([\\"$`])', r"\1", m.group(1))
    body = text.split(MARK, 1)[1] if MARK in text else text  # también abre los .sh antiguos
    for n, raw in enumerate(body.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith(("#", "```")) or line == "final" or re.match(r"(PRACTICA|TITOL)=", line):
            continue
        err, _, words = scan_line(line)
        cond = {}
        if not err and words and words[0] == "si_falla":
            cond, words = {"c": "falla"}, words[1:]
        elif not err and len(words) > 2 and words[0] == "si_veu":
            cond, words = {"c": "veu", "ct": words[1]}, words[2:]
        if err or not words or words[0] not in ARITY or len(words) - 1 > ARITY[words[0]]:
            problems.append(f"Línea {n} no reconocida: {line[:70]}")
            continue
        if words[0] == "pregunta" and len(words) > 1 and words[1] in STUDENT_VARS:
            continue   # los scripts antiguos preguntaban los datos del alumno; ahora los pone la aplicación
        doc["steps"].append({"fn": words[0], "a": (words[1:] + ["", "", ""])[:ARITY[words[0]]], **cond})
    doc["titol"] = doc["titol"] or doc["practica"]
    return doc, problems


# ---------------------------------------------------------------- prácticas guardadas

MARK = "# ===================== COS DE LA PRÀCTICA ====================="
LOCK = threading.Lock()
LAST_PING = time.time()


def doc_path(did):
    if not re.fullmatch(r"[a-f0-9]{12}", did or ""):
        raise ValueError("práctica no válida")
    return DOCS / f"{did}.json"


def load_doc(did):
    return json.loads(doc_path(did).read_text(encoding="utf-8"))


def list_docs():
    items = []
    for p in DOCS.glob("*.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            items.append({k: d.get(k) for k in ("id", "practica", "titol", "updated")})
        except Exception:
            pass
    return sorted(items, key=lambda d: -(d.get("updated") or 0))


def load_settings():
    try:
        return json.loads((DATA / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        # quien todavía no ha elegido nada y ya tiene una IA puesta con su clave: que la IA resuelva y revise, sin preguntar
        return {"onfail": "ia", "verify": True} if ai.ready() else {}


def save_doc(d):
    with LOCK:
        doc = {"id": d.get("id") or uuid.uuid4().hex[:12], "practica": clean(d.get("practica"))[:60],
               "titol": clean(d.get("titol"))[:200], "steps": [], "updated": time.time()}
        for st in (d.get("steps") or [])[:2000]:
            fn = st.get("fn")
            if fn in ARITY:
                new = {"fn": fn, "a": [str(x)[:4000] for x in (list(st.get("a") or []) + ["", "", ""])[:ARITY[fn]]]}
                if st.get("c") in ("falla", "veu"):
                    new["c"] = st["c"]
                    if st["c"] == "veu":
                        new["ct"] = str(st.get("ct") or "")[:300]
                doc["steps"].append(new)
        errors, warnings, code, stats = build_doc(doc)
        path = doc_path(doc["id"])
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)
    return {"id": doc["id"], "errors": errors, "warnings": warnings, "code": code, "stats": stats}


RUN = None   # la ejecución en marcha (solo una a la vez)


def idle_screen():
    """Pantalla de la primera VM encendida, para verla antes de ejecutar."""
    names = vmlib.running_vms()
    if not names:
        return None
    tmp = DATA / "pantalla.png"
    p = subprocess.run(["VBoxManage", "controlvm", names[0], "screenshotpng", str(tmp)], capture_output=True)
    return tmp.read_bytes() if p.returncode == 0 and tmp.exists() else None


# ---------------------------------------------------------------- servidor web

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json; charset=utf-8"):
        if not isinstance(body, (bytes, str)):
            body = json.dumps(body, ensure_ascii=False)
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data: blob:")
        self.end_headers()
        self.wfile.write(body)

    def allowed(self, api):
        if self.headers.get("Host") not in (f"127.0.0.1:{PORT}", f"localhost:{PORT}"):
            return False
        return not api or secrets.compare_digest(self.headers.get("X-Token", ""), TOKEN)

    def do_GET(self):
        global LAST_PING
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        api = u.path.startswith("/api/")
        if not self.allowed(api):
            return self.send(403, {"error": "no permitido"})
        try:
            if u.path == "/":
                html = (APP / "web/index.html").read_text(encoding="utf-8").replace("__TOKEN__", TOKEN)
                return self.send(200, html, "text/html; charset=utf-8")
            if u.path in ("/app.js", "/app.css"):
                ctype = "text/javascript" if u.path.endswith(".js") else "text/css"
                return self.send(200, (APP / "web" / u.path[1:]).read_bytes(), ctype + "; charset=utf-8")
            if u.path == "/api/ping":
                LAST_PING = time.time()
                return self.send(200, {"ok": True})
            if u.path == "/api/state":
                LAST_PING = time.time()
                return self.send(200, {"docs": list_docs(), "vms": vmlib.running_vms(), "out": str(OUT),
                                       "student": engine.load_student(), "layout": load_settings().get("layout", "es"),
                                       "onfail": load_settings().get("onfail", "ask"),
                                       "verify": bool(load_settings().get("verify")),
                                       "ia": ai.status() if load_settings().get("onfail") == "ia" or load_settings().get("verify") else None,
                                       "eye": eyes.installed()})
            if u.path == "/api/run":
                LAST_PING = time.time()
                return self.send(200, RUN.state() if RUN else {"status": "idle"})
            if u.path == "/api/screen":
                busy = RUN and RUN.status in ("running", "waiting")
                png = (RUN.screen if busy else None) or idle_screen()
                if not png:
                    return self.send(404, {"error": "sin pantalla"})
                return self.send(200, png, "image/png")
            if u.path == "/api/doc":
                return self.send(200, load_doc(q.get("id")))
        except (ValueError, FileNotFoundError):
            return self.send(404, {"error": "no existe"})
        self.send(404, {"error": "no existe"})

    def do_POST(self):
        global RUN
        if not self.allowed(True):
            return self.send(403, {"error": "no permitido"})
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if n > 30_000_000:
                return self.send(413, {"error": "Demasiado grande."})
            d = json.loads(self.rfile.read(n) or b"{}")
            path = urlparse(self.path).path
            if path == "/api/save":
                return self.send(200, save_doc(d.get("doc") or {}))
            if path == "/api/import":
                doc, problems = import_script(str(d.get("text") or "")[:2_000_000])
                return self.send(200, {"doc": doc, "problems": problems})
            if path == "/api/folder":
                folder = Path(RUN.result).parent if RUN and RUN.result else OUT
                folder.mkdir(parents=True, exist_ok=True)
                subprocess.Popen(["xdg-open", str(folder)], start_new_session=True,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return self.send(200, {"ok": True})
            if path == "/api/iaconf":
                subprocess.Popen(["xdg-open", str(ai.ensure_conf())], start_new_session=True,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return self.send(200, {"ok": True})
            if path == "/api/iatest":      # una pregunta de prueba a cada IA activada (dos casos de ejemplo, nada del alumno)
                return self.send(200, {"ia": ai.selftest()})
            if path == "/api/settings":
                engine.save_student(d.get("student") or {})
                layout = d.get("layout") if d.get("layout") in vmlib.LAYOUTS else "es"
                onfail = d.get("onfail") if d.get("onfail") in ("auto", "ia") else "ask"
                (DATA / "settings.json").write_text(json.dumps({"layout": layout, "onfail": onfail, "verify": bool(d.get("verify"))}),
                                                    encoding="utf-8")
                return self.send(200, {"ok": True})
            if path == "/api/run/answer":
                if RUN and RUN.status == "waiting":
                    RUN.answer(d.get("value"))
                return self.send(200, {"ok": True})
            if path == "/api/run/stop":
                if RUN:
                    RUN.stop()
                return self.send(200, {"ok": True})
            doc = load_doc(d.get("id"))
            if path == "/api/delete":
                doc_path(doc["id"]).unlink(missing_ok=True)
                return self.send(200, {"ok": True})
            if path == "/api/run/start":
                with LOCK:
                    if RUN and RUN.status in ("running", "waiting"):
                        return self.send(409, {"error": "Ya hay una práctica ejecutándose."})
                    if build_doc(doc)[0]:
                        return self.send(400, {"error": "La práctica tiene errores. Corrígelos antes de ejecutarla."})
                    start = max(0, min(int(d.get("from") or 0), len(doc["steps"])))
                    conf = load_settings()
                    RUN = engine.Run(doc, conf.get("layout", "es"), start, OUT, conf.get("onfail", "ask"), bool(conf.get("verify")))
                return self.send(200, {"ok": True})
        except (ValueError, FileNotFoundError, KeyError, TypeError):
            return self.send(400, {"error": "petición no válida"})
        self.send(404, {"error": "no existe"})


def watchdog(server):
    """Se cierra solo cuando la ventana lleva un rato cerrada y no hay nada en marcha."""
    while True:
        time.sleep(20)
        busy = RUN and RUN.status in ("running", "waiting")
        if not busy and time.time() - LAST_PING > 300:
            server.shutdown()
            return


def main():
    DOCS.mkdir(parents=True, exist_ok=True)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        sys.exit(0)  # ya hay una copia abierta
    if "--stay" not in sys.argv:
        threading.Thread(target=watchdog, args=(server,), daemon=True).start()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))      # al cerrar, que se apague también el modelo local
    try:
        server.serve_forever()
    finally:
        eyes.stop()


if __name__ == "__main__":
    main()
