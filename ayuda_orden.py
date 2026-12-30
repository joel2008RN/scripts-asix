"""La ayuda de una orden: qué programas lanza, la orden de SOLO LECTURA que enseña su ayuda en la máquina y si un error
es de USO (una opción que no existe, «usage:», «command not found»…).

Lo usan el Asistente (`herramientas`) y el desatasco del motor (`consulta`), con los mismos nombres de siempre en los dos.
Es una sola copia a propósito: no importa ni el motor ni el Asistente (solo `re`), para que cualquiera pueda usarlo sin
ciclos de importación.
"""
import re

_DELANTE = {"env", "nohup", "time", "nice", "ionice", "timeout", "command", "builtin", "exec", "stdbuf", "xargs", "then",
            "do", "else", "if", "while", "!", "{"}


def _programas_de(orden: str) -> list[str]:
    """Los programas que lanza una orden (el primero de cada trozo entre `;`, `&&`, `||`, `|`, `(`, `$(`, comillas o
    comillas invertidas), en minúsculas y sin la ruta, saltando lo que va delante sin ser el programa (env, nohup, VAR=x,
    las opciones de sudo…). Basta para saber qué se ejecuta, no para ejecutarlo."""
    out = []
    for trozo in re.split(r"&&|\|\||[;|&()`'\"\n]|\$\(", str(orden or "")):
        palabras = trozo.split()
        k = 0
        while k < len(palabras):
            w = palabras[k].lower()
            if w in _DELANTE or re.fullmatch(r"[A-Za-z_]\w*=\S*", palabras[k]) or (k and w.startswith("-")):
                k += 1
                continue
            out.append(w.rsplit("/", 1)[-1].rsplit("\\", 1)[-1])
            if w.rsplit("/", 1)[-1] not in ("sudo", "doas", "pkexec", "run0"):
                break
            k += 1      # (tras sudo, el programa que lanza también cuenta)
    return out


# ---------------------------------------------------------------- la orden que enseña la ayuda
# la construye el PROGRAMA con dos palabras validadas, nunca con texto de un modelo

_RE_PROGRAMA_AYUDA = re.compile(r"[a-z0-9][a-z0-9_.+-]{0,30}")      # (con «_»: «sshd_config»)
_RE_PALABRA_AYUDA = re.compile(r"[A-Za-z0-9._-]{2,30}")
_RE_CONFIG_AYUDA = re.compile(r"(?:_config|\.conf|\.cfg|\.ini|\.cnf)$")
_CONFIG_AYUDA = {"fstab", "sudoers", "hosts", "crontab.d", "interfaces", "exports", "hostname", "passwd", "group",
                 "shadow", "login.defs"}
MAX_LINEAS_AYUDA = 14        # renglones de la ayuda de la máquina de UNA consulta (se leen de la pantalla)
_RUTAS_AYUDA = ("/usr/bin", "/usr/sbin", "/usr/local/bin", "/usr/local/sbin")


def orden_ayuda(programa: str, palabra: str = "", sistema: str = "") -> str:
    """La orden de SOLO LECTURA que enseña la ayuda real de `programa` en la máquina ("" si el programa o la palabra no
    valen, o si es Windows). Primero el MANUAL de la máquina (`man`, peligro.solo_lectura lo da por bueno solo en su
    forma inocua: «man [sección] página», sin opciones): con palabra, los renglones del manual que la tienen (con dos de
    contexto); sin ella, las primeras líneas (NOMBRE y SINOPSIS). Los archivos de configuración («sshd_config», «*.conf»,
    «fstab»…) se miran en la sección 5. Si el manual no está o no dice nada, `grep` sale con 1 y corre lo de siempre
    (`_orden_ayuda_grep`: los textos de ayuda que lleva dentro el ejecutable, o los renglones de /etc con la palabra).
    Corta a propósito: la salida se lee de la pantalla. `--help` no se usa: ejecutar un programa cualquiera no es seguro."""
    p, w = str(programa or "").strip().lower(), str(palabra or "").strip()
    if "win" in str(sistema or "").lower() or not _RE_PROGRAMA_AYUDA.fullmatch(p):
        return ""
    if w and not _RE_PALABRA_AYUDA.fullmatch(w):
        return ""
    config = bool(_RE_CONFIG_AYUDA.search(p) or p in _CONFIG_AYUDA)
    pagina = f"man 5 {p}" if config else f"man {p}"
    if w:
        mayus = "" if w.startswith("-") else "-i "      # (-P y -p son opciones distintas)
        mira = f"grep {mayus}-m 4 -A 2 -- '{w}'"
    else:
        mira = f"grep -m {MAX_LINEAS_AYUDA} -- '[[:alnum:]]'"
    return f"{pagina} 2>/dev/null | {mira} || {_orden_ayuda_grep(p, w, config)}"


def _orden_ayuda_grep(p: str, w: str, config: bool) -> str:
    """Lo de siempre, ya con `p` y `w` validados: solo `grep` (de un programa, los textos de ayuda de su ejecutable; de un
    archivo de configuración, sus renglones de /etc)."""
    if config:
        if w:
            return f"grep -r -h -s -i -m 6 --include='{p}*' -- '{w}' /etc | head -n 15"
        return f"grep -r -h -s -m 15 --include='{p}' -- '[[:alnum:]]' /etc | head -n 15"
    rutas = " ".join(f"{d}/{p}" for d in _RUTAS_AYUDA)
    if not w:
        return f"grep -a -h -s -i -o -m 3 -- '[[:print:]]*usage:[[:print:]]*' {rutas} | head -n 15"
    mayus = "" if w.startswith("-") else "-i "
    return f"grep -a -h -s {mayus}-o -m 8 -- '[[:print:]]*{w}[[:print:]]*' {rutas} | head -n 12"


# ---------------------------------------------------------------- ¿es un error de uso?

_RE_ERROR_USO = re.compile(r"(?i)(?:invalid|unrecogni[sz]ed|unknown|illegal)\s+option|\busage:|bad configuration option|"
                           r"command not found|no such option")
_RE_OPCION_MALA = re.compile(r"(?i)(?:invalid|unrecogni[sz]ed|unknown|illegal)\s+option\s*(?::\s*)?(?:--\s+)?"
                             r"[\"'‘`]?(-{0,2}[A-Za-z0-9][\w.-]*)")
_RE_CONFIG_MALA = re.compile(r"(?i)(?:([\w./-]+):\s*line\s+\d+:\s*)?bad configuration option:?\s*([A-Za-z0-9._-]+)")
_RE_NO_ENCONTRADO = re.compile(r"(?i)(?:^|[\s:])([a-z0-9][\w.+-]*):\s*(?:command\s+)?not found|command\s+'([^']+)'\s+not found")


def error_de_uso(orden: str, error: str) -> tuple[str, str] | None:
    """(programa, opción) si `error` es un error de USO de la orden (opción que no existe, «usage:», «Bad configuration
    option», «command not found»): lo que se mira en la ayuda de la máquina. La opción puede ser "" (se mira el
    «usage:»). Programa y opción, solo si valen para orden_ayuda; si no, None."""
    e = str(error or "")
    if not _RE_ERROR_USO.search(e):
        return None
    progs = [x for x in _programas_de(orden) if x not in ("sudo", "doas", "pkexec", "run0")]
    prog, opcion = (progs[0] if progs else ""), ""
    m = _RE_CONFIG_MALA.search(e)
    if m:
        if m.group(1):
            prog = m.group(1).rsplit("/", 1)[-1].lower()
        elif prog in ("sshd", "ssh"):
            prog += "_config"
        opcion = m.group(2)
    elif re.search(r"(?i)not found", e) and _RE_NO_ENCONTRADO.search(e):
        m = _RE_NO_ENCONTRADO.search(e)
        prog, opcion = (m.group(1) or m.group(2) or prog).lower(), ""
    else:
        m = _RE_OPCION_MALA.search(e)
        if m:
            opcion = m.group(1)
            if not opcion.startswith("-"):
                opcion = ("-" if len(opcion) == 1 else "--") + opcion
        lider = re.match(r"\s*([a-z0-9][\w.+-]*):\s", e)
        if lider and lider.group(1).lower() in progs:
            prog = lider.group(1).lower()
    if not _RE_PROGRAMA_AYUDA.fullmatch(prog or ""):
        return None
    return prog, (opcion if _RE_PALABRA_AYUDA.fullmatch(opcion or "") else "")
