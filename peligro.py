"""Lo peligroso y lo secreto: qué órdenes piden permiso al alumno, cuáles son de solo lectura, y cómo se reconocen y se
quitan las contraseñas y las claves de API de un texto.

Lo usan el agente (antes de cada orden y de cada práctica), el escritor (contraseñas dentro del código) y el servidor
(quita contraseñas y claves de los mensajes y adjuntos antes de guardarlos o enviarlos). La página copia las expresiones
de claves (CONTRATOS §P); la de contraseñas ya no: pregunta al servidor, que usa `contrasena_en_texto` y
`quitar_contrasenas` (acuerdo A7: una sola fuente).

Solo usa la biblioteca estándar (`re`, `ipaddress`, `posixpath`, `unicodedata`), para que importarlo no arrastre nada
(`clave_en_orden` importa `ai` dentro, al usarse).

La orden se lee de dos maneras y basta con que una vea peligro: tal cual, por trozos (como siempre; así las rutas de
Windows conservan sus barras), y como la leería bash (comillas, barras, `&`, `( )`, `{ }`, `$( )`, «sh -c», «sudo -u X»,
«cmd /c»…). Además se mira también como la escribiría el teclado de la máquina (sin lo que no sabe teclear).
"""
import fnmatch
import ipaddress
import posixpath
import re
import shlex
import threading
import unicodedata

# Tope de trabajo (NUEVO-B2-1): una orden se mira en tiempo proporcional a su largo. Lo que obliga a mirar muchas órdenes
# metidas unas en otras («start start start…», «cmd /c cmd /c…», llaves que se multiplican) gasta del presupuesto; si se
# acaba, o la orden es enorme, es «no puedo saber qué hace» (ante la duda, peligrosa) en vez de quedarse pensando.
_LARGO_MAX = 20000
_PRESUPUESTO = 600
_LOCAL = threading.local()


class _Demasiado(Exception):
    """Se ha acabado el presupuesto de trabajo de una orden."""


def _gastar(n: int = 1) -> None:
    pasos = getattr(_LOCAL, "pasos", None)
    if pasos is None:
        return
    _LOCAL.pasos = pasos + n
    if _LOCAL.pasos > _PRESUPUESTO:
        raise _Demasiado()

PASOS_TECLEAN = ("executa", "executa_tot", "executa_error", "repeteix_fins", "neteja", "escriu", "tecleja", "omple",
                 "obre", "obre_admin")                     # + el contenido entero de cada fitxer … fi_fitxer
PASOS_CONFIRMAR = {"xarxa_nat": "cambia la red de VirtualBox en tu PC", "connecta_xarxa": "cambia la red de VirtualBox en tu PC",
                   "connecta_pont": "cambia la red de VirtualBox en tu PC", "sessio": "cambia la sesión de la máquina",
                   "sessio_alumne": "cambia la sesión de la máquina"}
PASOS_PROHIBIDOS = ("pregunta", "manual", "captura", "clic_icona", "doble_clic_icona", "clic_dret_icona")

# Motivos, con el texto exacto que ve el alumno (CONTRATOS §P). ROOT no está en la lista de CONTRATOS: los patrones de
# root/administrador no tenían motivo y se lo damos aquí (dicho en la entrega de la zona B).
BORRA = "borra muchas cosas a la vez"
FORMATEA = "formatea o borra un disco"
APAGA = "apaga o reinicia la máquina"
SIN_RED = "puede dejar la máquina sin red"
BASE_DATOS = "borra una base de datos entera"
ARRANQUE = "toca el arranque o el registro"
ROOT = "toca la cuenta de root o del administrador"
OPACA = "no puedo saber qué hace"
CARPETAS_PC = "toca carpetas de tu PC"
FUERA = "envía datos fuera"
RED_VBOX = "cambia la red de VirtualBox en tu PC"
SESION = "cambia la sesión de la máquina"
# Quitar, bloquear o caducar una cuenta (HR-1): solo cuando es la de la sesión, del sistema o no se sabe cuál es.
CUENTA_TUYA = "borra o bloquea la cuenta con la que trabajas en esa máquina"
CUENTA_SISTEMA = "borra o bloquea una cuenta del sistema"
CUENTA_DUDA = "borra o bloquea una cuenta que puede ser la tuya"
# La acción «virtualbox» del Asistente (vbox.py): un cambio que se puede deshacer (memoria, adaptadores, discos nuevos,
# instantáneas…) y lo que pierde datos (borrar una máquina, restaurar una instantánea, apagar a la fuerza…). Las redes
# del anfitrión (red NAT, solo anfitrión) siguen con RED_VBOX.
VBOX_CAMBIA = "cambia la configuración de VirtualBox en tu PC"
VBOX_PIERDE = "borra o pierde datos de una máquina de VirtualBox"
# Órdenes que nunca van solas (también en la lista NO_SOLA de consulta.py): cerrar o bloquear una sesión, apagar o vaciar
# el cortafuegos y cambiar una contraseña que no escribe la persona. `exit` y `logout` no: cerrar la propia terminal es
# normal en las prácticas. `passwd` tampoco: la contraseña nueva la escribe el alumno en la máquina.
CIERRA_SESION = "cierra o bloquea una sesión abierta en la máquina"
CORTAFUEGOS = "apaga o vacía el cortafuegos de la máquina"
CLAVE_AJENA = "cambia, sin que la escribas tú, la contraseña de una cuenta que puede ser la tuya"
MOTIVOS = (BORRA, FORMATEA, APAGA, SIN_RED, BASE_DATOS, ARRANQUE, ROOT, OPACA, CARPETAS_PC, FUERA, RED_VBOX, SESION,
           CUENTA_TUYA, CUENTA_SISTEMA, CUENTA_DUDA, VBOX_CAMBIA, VBOX_PIERDE, CIERRA_SESION, CORTAFUEGOS, CLAVE_AJENA)

# Primera palabra (tras sudo) de las órdenes de solo lectura; además valen las que empiezan por Get- (PowerShell).
SOLO_LECTURA = ("ip", "ifconfig", "ipconfig", "hostname", "whoami", "id", "groups", "uname", "cat", "head", "tail", "ls",
                "dir", "pwd", "df", "du", "free", "lsblk", "ps", "getent", "grep", "ss", "netstat", "nslookup", "dig", "arp",
                "date", "uptime", "systeminfo", "Test-Connection",
                # S5: los que solo miran un archivo o una carpeta (si existe, qué es, cuánto ocupa, adónde apunta)
                "stat", "test", "[", "[[", "file", "wc", "readlink", "realpath", "basename", "dirname", "lsattr", "getfacl",
                "which", "whereis", "md5sum", "sha1sum", "sha256sum", "sha512sum", "cksum", "findmnt", "lscpu", "who", "w",
                "tree")
TUBERIA_OK = ("grep", "head", "tail", "wc", "sort", "less")      # lo único que puede ir detrás de un | en solo lectura

# Expresiones de claves iguales en web/asistente.js (sin banderas). Las de contraseña solo están aquí (A7).
RE_CLAVES = (("gemini", re.compile(r"AIza[0-9A-Za-z_\-]{30,}")),
             ("nvidia", re.compile(r"nvapi-[A-Za-z0-9_\-]{20,}")),
             ("otra", re.compile(r"sk-[A-Za-z0-9_\-]{20,}")))
# Fichas y claves de OTROS servicios (GitHub, GitLab, Slack, AWS, JWT, «Bearer …», «token=…», «psk=…»,
# «esquema://usuario:clave@sitio»). No son claves de los motores (por eso no van en RE_CLAVES, que la página repite
# tal cual y que `clave_api` reparte por servicio), pero tampoco se guardan ni salen hacia el modelo: `quitar_claves`
# las tapa en toda la app. (Venían del puente del ordenador; pc_puente.quitar_tokens usa estas mismas.)
RE_FICHAS = (
    re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|glpat-[A-Za-z0-9_\-]{16,}|"
               r"xox[abprs]-[A-Za-z0-9\-]{10,}|(?:AKIA|ASIA)[0-9A-Z]{16}|"
               r"[sr]k_(?:live|test)_[A-Za-z0-9]{10,}|npm_[A-Za-z0-9]{30,}|hf_[A-Za-z0-9]{30,}|"
               r"eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,})"),
    # («bearer» también es una palabra: «HTTP bearer authentication scheme», «Bearer of bad news»: solo un valor con
    # alguna cifra, o muy largo)
    re.compile(r"(?i)(?<=\bbearer\s)(?:(?=[A-Za-z._~+/=\-]*\d)[A-Za-z0-9._~+/=\-]{12,}|[A-Za-z0-9._~+/=\-]{24,})"),
    # («Basic» suelto es una palabra inglesa: «basic understanding»; solo detrás de «Authorization:» o si lleva algo
    # que no es una letra, como las de base64)
    re.compile(r"(?i)(?<=\bauthorization:\sbasic\s)[A-Za-z0-9+/=]{8,}|(?<=\bbasic\s)(?=[A-Za-z]*[0-9+/=])[A-Za-z0-9+/=]{12,}"),
)
# «nombre = valor» en TODA la app (mensajes y adjuntos de la persona): solo con un nombre de clave y un valor que lo
# parece de verdad: letras Y cifras, 8 o más, y que acabe ahí. Así «token = generate_access_token()»,
# «api_key = config['api_key']», «access_token: ${ACCESS_TOKEN}» o «psk: wifi_password» (código y explicaciones que
# pega un alumno) llegan tal cual, como antes de PC-2. Lo que se LEE del ordenador se tapa con más ganas (`amplio`).
_FICHA_CAMPO = re.compile(r"(?i)\b((?:api[_\-]?key|apikey|access[_\-]?token|auth[_\-]?token|client[_\-]?secret|psk|"
                          r"wpa[_\-]?psk|passphrase|private[_\-]?key|token|secret)[\"']?\s*[:=]\s*[\"']?)"
                          r"((?=[A-Za-z_\-+/=.~]*\d)(?=[0-9_\-+/=.~]*[A-Za-z])[A-Za-z0-9_\-+/=.~]{8,})(?![^\s\"',;])")
# Lo leído en el ordenador de la persona (pc_puente.quitar_tokens): cualquier nombre que lleve una palabra de clave
# («SECRET_KEY», «AWS_SECRET_ACCESS_KEY», «clave_wifi», «DB_PASSWORD», «token»…) tapa cualquier valor de 4 o más. Se
# come alguna línea de código normal: mejor eso que mandar un secreto del alumno a su servicio de IA.
_FICHA_AMPLIA = re.compile(r"(?i)(?<![\w.\-])([\w.\-]*?(?:secret|token|passw|pwd|passphrase|api[_\-]?key|apikey|"
                           r"private[_\-]?key|access[_\-]?key|psk|clave|clau|contrase|credential)[\w.\-]*"
                           r"[\"']?\s*[:=]\s*[\"']?)(?!\((?:clave|contraseña) quitada\))([^\s\"',;]{4,})")      # (pasar dos veces no estropea lo tapado)
_FICHAS_AMPLIAS = (re.compile(r"(?i)(?<=\bbearer\s)[A-Za-z0-9._~+/=\-]{12,}"),
                   re.compile(r"(?i)(?<=\bbasic\s)[A-Za-z0-9+/=]{12,}"))
# (amplio) un número de tarjeta (13 a 19 cifras, con espacios o guiones, que cumple la prueba de Luhn) y una línea suelta
# de una clave privada (base64 que empieza por «MII», sin su «BEGIN»)
_TARJETA = re.compile(r"(?<![\d.,])\d(?:[ \-]?\d){12,18}(?![\d.,]?\d)")
_PEM_SUELTA = re.compile(r"\bMII[A-Za-z0-9+/]{20,}={0,2}")


def _luhn(cifras: str) -> bool:
    n = [int(c) for c in cifras if c.isdigit()][::-1]
    return sum(d if i % 2 == 0 else (d * 2 - 9 if d > 4 else d * 2) for i, d in enumerate(n)) % 10 == 0


_URL_CON_CLAVE = re.compile(r"(?i)\b([a-z][a-z0-9+.\-]{1,15}://[^/\s:@]{1,64}:)([^/\s@]{1,128})(@)")
# Contraseñas (SEG-4, PAG-1): se leen palabra a palabra (`_valores_contrasena`), no con una expresión: la palabra clave y
# su valor pueden ir en muchos órdenes («la contraseña es X», «X es la contraseña», «he puesto X como contraseña»,
# «contraseña -> X», «usuario alumne, contraseña alumne»…). Palabras clave:
_PW_FUERTES = {"contraseña", "contrasena", "contrasenya", "password", "passwd", "passwort", "senha"}
_PW_AMBIGUAS = {"clave", "clau"}      # («la clave es entender…»: solo con un valor que lo parece o «mi clave», «clave de root»)
_PW_CORTAS = {"pass", "contra"}      # (solo con el verbo o «:» justo detrás: «un ataque contra SSH» no)
_PW_CUENTAS = {"sudo", "root", "admin", "administrador", "administrator"}      # («sudo: X1234», con alguna cifra)
CONTRASENA_QUITADA = "(contraseña quitada)"
CLAVE_QUITADA = "(clave quitada)"


# ---------------------------------------------------------------- piezas para leer una orden

# Pasos que no tocan nada (para doc_solo_lectura): documento, comprobar, esperar, mirar. Cualquier otro paso que actúe
# (clics, teclas, ventanas) hace que la práctica NO sea de solo lectura: con la duda, no.
PASOS_QUIETOS = ("titol", "text", "context", "vm", "terminal", "llegeix", "espera_text", "espera_no_text", "espera_calma",
                 "ha_de_sortir", "ressalta", "captura_vm", "ip_de", "espera", "final", "roda", "roda_fins")
ORDENES_DOC = ("executa", "executa_tot", "executa_error", "repeteix_fins", "neteja")      # su 1.er argumento es una orden
# Fuera de la lista del contrato, pero igual de inofensivas y presentes en casi todas las prácticas.
SOLO_LECTURA_EXTRA = ("clear", "cls")

_CORTES = re.compile(r"\|\||&&|;|\||\n")
_MAX_PROF = 6            # «sh -c» dentro de «sudo» dentro de «xargs»…: más hondo que esto, «no puedo saber qué hace»
_SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "ash", "mksh", "fish", "csh", "tcsh", "rbash", "yash"}
_INTERPRETES = _SHELLS | {"perl", "ruby", "php", "node", "nodejs", "lua", "tclsh", "wish", "expect", "pwsh", "powershell",
                          "cmd", "source", ".", "at", "batch", "iex", "invoke-expression", "osascript"}
_DESCARGAN = {"curl", "wget", "fetch", "aria2c", "invoke-webrequest", "iwr", "invoke-restmethod", "irm",
              "start-bitstransfer", "certutil"}
# Lo que no es el programa al principio de un comando de bash (palabras reservadas).
_RESERVADAS = {"if", "then", "else", "elif", "fi", "do", "done", "while", "until", "!", "{", "}", "case", "esac", "in",
               "function", "select", "coproc", "[[", "]]"}
_REDIRECCION = r"\d*(?:>>?|<<?<?|&>>?|>&|<&|>\|)"
_LANZADORES = {"sudo", "doas", "nohup", "exec", "env", "time", "command", "builtin", "nice", "timeout", "stdbuf", "run0"}
# Más programas que lanzan otro (SEG-1): con marca, la orden va detrás de la marca (xterm -e orden); sin marca, es una de
# sus primeras palabras que no son opciones (strace -o log orden).
_COLA = {p: () for p in ("strace", "ltrace", "valgrind", "unshare", "nsenter", "firejail", "proot", "torsocks",
                         "proxychains", "proxychains4", "faketime", "catchsegv", "dbus-launch", "dbus-run-session",
                         "flatpak-spawn", "cgexec", "numactl", "trickle", "chpst", "setpriv", "parallel", "sem", "entr",
                         "systemd-inhibit", "run-one", "lckdo", "daemonize", "runcon", "chronic", "sg",
                         "newgrp", "toybox", "winpty", "psexec", "psexec64", "runas", "wsl", "kitty")}
_COLA.update({"xterm": ("-e",), "x-terminal-emulator": ("-e",), "gnome-terminal": ("--", "-e", "-x"),
              "konsole": ("-e",), "xfce4-terminal": ("-e", "-x"), "mate-terminal": ("-e", "-x"), "lxterminal": ("-e",),
              "terminator": ("-e", "-x"), "tilix": ("-e",), "alacritty": ("-e",), "urxvt": ("-e",), "rxvt": ("-e",),
              "script": ("-c", "--command"), "capsh": ("--", "-c"), "schroot": ("--",), "lxc-attach": ("--",),
              "start-stop-daemon": ("--exec", "--startas", "-x", "-a"), "fd": ("-x", "--exec", "-X", "--exec-batch"),
              "fdfind": ("-x", "--exec", "-X", "--exec-batch"), "vagrant": ("-c", "--command"), "machinectl": ("shell",),
              "bwrap": ("--",), "watchexec": ("--",), "gdb": ("--args",)})
# Opciones cuyo valor es una orden que se ejecuta (tar --checkpoint-action=exec=…, ssh -o ProxyCommand=…, rsync -e …).
_OPC_ORDEN = {"checkpoint-action", "to-command", "use-compress-program", "info-script", "new-volume-script", "rsh",
              "rsync-path", "proxycommand", "localcommand", "remotecommand", "core.sshcommand", "core.pager", "core.editor",
              "core.fsmonitor", "sequence.editor", "pager", "editor", "unzip-command", "exec", "execstart", "command"}
_OPC_ORDEN_CORTA = {"tar": {"-I", "-F", "--use-compress-program", "--to-command", "--info-script", "--new-volume-script"},
                    "rsync": {"-e", "--rsh", "--rsync-path"}, "scp": {"-S", "-o"}, "sftp": {"-S", "-o"}, "man": {"-P", "--pager"},
                    "zip": {"-TT", "--unzip-command"}, "git": {"-c"}, "ssh": {"-o"},
                    "vim": {"-c", "--cmd"}, "vi": {"-c", "--cmd"}, "nvim": {"-c", "--cmd"}, "ex": {"-c"}, "view": {"-c"},
                    "gdb": {"-ex", "-iex", "--eval-command"}, "less": {"-P"}, "journalctl": set(), "systemd-run": set()}
# Programas cuyos argumentos son datos, no órdenes (echo "sudo reboot" solo lo escribe): no se mira dentro de ellos.
_DATOS = {"echo", "printf", "print", "grep", "egrep", "fgrep", "zgrep", "rg", "ag", "cat", "less", "more", "head", "tail",
          "logger", "wall", "write", "notify-send", "zenity", "whiptail", "dialog", "yad", "kdialog", "man", "info", "help",
          "whatis", "apropos", "which", "type", "whereis", "locate", "journalctl", "dpkg", "apt", "apt-get", "apt-cache",
          "snap", "test", "[", "read", "git", "svn", "hg", "curl", "wget", "write-host", "write-output", "write-error",
          "write-verbose", "write-warning", "out-host", "select-string", "sls", "rem", "comment", "chfn", "useradd",
          "adduser", "usermod", "groupadd", "figlet", "toilet", "cowsay", "espeak", "sed", "awk", "gawk", "mawk", "nawk",
          "tr", "cut", "sort", "uniq", "wc", "diff", "cmp", "jq", "yq", "xmllint", "column", "fold", "fmt", "nl", "rev",
          "tac", "base64", "md5sum", "sha256sum", "sha1sum", "mysql", "mariadb", "psql", "sqlite3", "find", "ls", "dir",
          "set-content", "add-content", "out-file", "sc", "ac", "tee", "export", "declare", "typeset", "local",
          "readonly", "alias", "trap", "history", "complete", "bind", "setx", "set"}
_SISTEMA =("/bin", "/boot", "/dev", "/etc", "/home", "/lib", "/lib32", "/lib64", "/libx32", "/opt", "/root", "/sbin",
            "/srv", "/usr", "/var")
_RAICES_WIN = {"c:", "c:\\", "c:/", "\\", "/", "c:\\*", "c:/*", "c:\\windows", "c:/windows", "c:\\windows\\*",
               "c:\\users", "c:/users", "$env:systemroot", "$env:windir", "$env:userprofile", "$env:systemdrive",
               "$env:systemdrive\\", "%systemroot%", "%windir%", "%userprofile%", "%systemdrive%"}
_REDES_PRIVADAS = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8"))
_VAR = re.compile(r"(?<!\\)\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))")


def _palabras(trozo: str) -> list[str]:
    """Las palabras de un trozo de orden, sin comillas (para mirar destinos y opciones). No es bash: basta para avisar."""
    return [w for w in re.split(r"\s+", trozo.replace('"', " ").replace("'", " ").strip()) if w]


def _base(palabra: str) -> str:
    """El nombre del programa sin ruta, sin barra de delante y sin .exe: /usr/bin/rm → rm, \\rm → rm,
    shutdown.exe → shutdown."""
    nombre = re.split(r"[/\\]", palabra.lstrip("\\"))[-1].lower()
    return re.sub(r"\.(exe|com)$", "", nombre) if nombre not in (".exe", ".com") else nombre


def _ansi_c(texto: str) -> str:
    """Lo que vale un $'…' de bash: \\x72 → r, \\162 → r, \\u0072 → r, \\n → salto…"""
    def letra(m):
        t = m.group(1)
        try:
            if t[0] in "xuU":
                return chr(int(t[1:], 16))
            if t[0].isdigit():
                return chr(int(t, 8) % 256)
        except ValueError:
            return ""
        return {"n": "\n", "t": "\t", "r": "\r", "e": "\x1b", "a": "\a"}.get(t, t)
    return re.sub(r"\\(x[0-9a-fA-F]{1,2}|u[0-9a-fA-F]{1,4}|U[0-9a-fA-F]{1,8}|[0-7]{1,3}|.)", letra, texto, flags=re.S)


def _comandos(texto: str) -> list[tuple[list[str], bool]]:
    """La orden leída como bash (sin ejecutar nada): [(palabras, ¿va detrás de un |?)], un elemento por comando simple.
    Quita comillas y barras como bash («shut''down», «s\\hutdown» → shutdown), decodifica $'\\x72…', y corta por
    ; & && || | saltos ( ) { } $( ) <( ) y comillas invertidas. Los comentarios (#…) no cuentan."""
    out, ws, w = [], [], []
    estado = {"hay": False, "tras": False}      # ¿hay una palabra empezada?, ¿el comando va detrás de un |?
    i, n = 0, len(texto)

    def palabra():
        if estado["hay"]:
            ws.append("".join(w))
        w.clear()
        estado["hay"] = False

    def comando(tuberia=False):
        palabra()
        if ws:
            out.append((list(ws), estado["tras"]))
        ws.clear()
        estado["tras"] = tuberia

    def pegar(t):
        w.append(t)
        estado["hay"] = True

    while i < n:
        c = texto[i]
        if c == "\\":
            if texto.startswith("\\\n", i):      # renglón partido
                i += 2
                continue
            if i + 1 < n:
                pegar(texto[i + 1])
            i += 2
            continue
        if c == "'":
            j = texto.find("'", i + 1)
            j = n if j < 0 else j
            pegar(texto[i + 1:j])
            i = j + 1
            continue
        if c == "$" and texto.startswith("$'", i):
            j, buf = i + 2, []
            while j < n and texto[j] != "'":
                buf.append(texto[j:j + 2] if texto[j] == "\\" else texto[j])
                j += 2 if texto[j] == "\\" else 1
            pegar(_ansi_c("".join(buf)))
            i = j + 1
            continue
        if c == '"':
            j, buf = i + 1, []
            while j < n and texto[j] != '"':
                if texto[j] == "\\" and j + 1 < n and texto[j + 1] in '$`"\\\n':
                    if texto[j + 1] != "\n":
                        buf.append(texto[j + 1])
                    j += 2
                    continue
                buf.append(texto[j])
                j += 1
            pegar("".join(buf))
            i = j + 1
            continue
        if c == "$" and texto.startswith("${", i):
            j = texto.find("}", i + 2)
            j = n - 1 if j < 0 else j
            pegar(texto[i:j + 1])
            i = j + 1
            continue
        if texto.startswith(("$(", "<(", ">("), i):      # otra orden dentro de esta
            comando()
            i += 2
            continue
        if c in "`()\n;":
            comando()
            i += 1
            continue
        if c == "|":
            if texto.startswith("||", i):
                comando()
                i += 2
            else:
                comando(tuberia=True)
                i += 2 if texto.startswith("|&", i) else 1
            continue
        if c == "&":
            if texto.startswith("&&", i):
                comando()
                i += 2
            elif texto.startswith("&>", i) or (i > 0 and texto[i - 1] in "<>"):      # &> y >&: una redirección
                pegar(c)
                i += 1
            else:      # en segundo plano: lo de detrás es otra orden
                comando()
                i += 1
            continue
        if c in "<>":      # una redirección es una palabra aparte (cat x>/dev/sda), con su número delante (2>)
            if estado["hay"] and not re.fullmatch(r"\d+|&", "".join(w)):
                palabra()
            op = re.match(r"[<>]{1,3}(?:&\d*-?|\|)?", texto[i:]).group(0)
            pegar(op)
            palabra()
            i += len(op)
            continue
        if c in " \t\r":
            palabra()
            i += 1
            continue
        if c in "{}" and not estado["hay"] and (i + 1 >= n or texto[i + 1] in " \t\r\n;&|()"):      # un grupo { …; }
            comando()
            i += 1
            continue
        if c == "#" and not estado["hay"]:      # comentario hasta el final del renglón
            j = texto.find("\n", i)
            i = n if j < 0 else j
            continue
        pegar(c)
        i += 1
    comando()
    return out


def _inicio(ws: list[str]) -> int:
    """Dónde empieza el programa: tras las palabras reservadas, las VAR=valor y las redirecciones del principio."""
    k = 0
    while k < len(ws):
        w = ws[k]
        if w in _RESERVADAS or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*(\[[^\]]*\])?\+?=.*", w, re.S):
            k += 1
        elif re.fullmatch(_REDIRECCION, w):
            k += 2
        elif re.fullmatch(_REDIRECCION + r"\S+", w):
            k += 1
        else:
            break
    return k


def _tras_opciones(resto: list[str], con_valor: str = "", largas=()) -> int:
    """Cuántas palabras de `resto` son opciones (con su valor): `con_valor` = las letras de las opciones cortas que se
    llevan un valor («-u root», «-uroot»), `largas` = las largas que lo llevan sin «=» («--user root»). «--» acaba."""
    k = 0
    while k < len(resto):
        w = resto[k]
        if w == "--":
            return k + 1
        if w.startswith("--"):
            k += 1 + (1 if "=" not in w and w[2:] in largas else 0)
            continue
        if w.startswith("-") and len(w) > 1:
            k += 1
            letras = w[1:]
            for j, c in enumerate(letras):
                if c in con_valor:
                    if j == len(letras) - 1:
                        k += 1
                    break
            continue
        break
    return k


def _es_python(prog: str) -> bool:
    return bool(re.fullmatch(r"python[0-9.]*|py|pypy[0-9.]*", prog))


def _lee_de_tuberia(prog: str, resto: list[str]) -> bool:
    """¿Este intérprete, detrás de un |, ejecuta lo que le llega por la tubería? («echo reboot | sh», «… | python3»)"""
    if not (prog in _INTERPRETES or _es_python(prog)):
        return False
    if prog in ("at", "batch"):
        return "-f" not in resto
    if _es_python(prog) and any(re.fullmatch(r"-[A-Za-z]*m\S*", w) for w in resto):      # python -m json.tool
        return False
    sueltos = [w for w in resto if not w.startswith("-") or w == "-"]
    return all(w in ("-", "/dev/stdin", "/proc/self/fd/0") for w in sueltos)


def _lanzados(prog: str, resto: list[str], tras: bool) -> list[tuple]:
    """Lo que de verdad ejecuta un programa que lanza otro: [("palabras", ws, tras) | ("texto", orden) | ("opaca",)].
    sudo/doas/env/nohup/timeout/nice/xargs/busybox/watch/screen…, «sh|bash -c TEXTO», «su -c TEXTO», «cmd /c …»,
    «start …», «powershell -Command …», «ssh máquina orden», «find … -exec orden {} ;» y «bash <<< TEXTO»."""
    def desde(k, tras_=tras):
        return [("palabras", resto[k:], tras_)] if k < len(resto) else []

    def texto_de(k):
        return [("texto", " ".join(resto[k:]))] if k < len(resto) else []

    for k, w in enumerate(resto):      # «<<< TEXTO»: lo que lee de la entrada (bash <<< reboot, at now <<< reboot…)
        texto_h = resto[k + 1] if w == "<<<" and k + 1 < len(resto) else w[3:] if w.startswith("<<<") and len(w) > 3 else None
        if texto_h is not None:
            if prog in _SHELLS or prog in ("source", ".", "at", "batch"):
                return [("texto", texto_h)]
            if prog in _INTERPRETES or _es_python(prog):
                return [("opaca",)]      # python3 <<< '…': código en otro lenguaje
            break
    if prog in ("sudo", "run0"):
        return desde(_tras_opciones(resto, "ugCDhprtUTD", {"user", "group", "close-from", "chdir", "host", "prompt",
                                                           "role", "type", "other-user", "command-timeout",
                                                           "unit", "description", "machine", "property", "setenv",
                                                           "slice", "nice", "background"}))
    if prog in ("doas",):
        return desde(_tras_opciones(resto, "uC"))
    if prog in ("pkexec",):
        return desde(_tras_opciones(resto, "", {"user"}))
    if prog in ("nohup", "setsid", "unbuffer", "builtin", "caffeinate", "stdbuf", "nice", "ionice", "time", "exec"):
        return desde(_tras_opciones(resto, {"stdbuf": "ioe", "nice": "n", "ionice": "cnpP", "time": "fo",
                                            "exec": "a"}.get(prog, "")))
    if prog == "command":
        k = _tras_opciones(resto)
        return [] if any(w in ("-v", "-V") for w in resto[:k]) else desde(k)
    if prog == "timeout":
        k = _tras_opciones(resto, "sk", {"signal", "kill-after"})
        if k < len(resto) and re.fullmatch(r"[\d.]+[smhd]?", resto[k]):
            k += 1
        return desde(k)
    if prog in ("chrt", "taskset", "chroot"):
        k = _tras_opciones(resto, "", {"userspec", "groups"})
        return desde(k + 1)      # (la prioridad, la máscara o la carpeta)
    if prog in ("systemd-run",):
        return desde(_tras_opciones(resto, "pEMuH", {"unit", "property", "setenv", "uid", "gid", "nice", "slice",
                                                     "working-directory", "description", "machine", "host",
                                                     "on-calendar", "on-active"}))
    if prog == "screen":
        return desde(_tras_opciones(resto, "SLtpchXe"))
    if prog == "busybox":
        return desde(0)
    if prog == "watch":
        return texto_de(_tras_opciones(resto, "n", {"interval"}))
    if prog == "env":
        for k, w in enumerate(resto):
            if w in ("-S", "--split-string") and k + 1 < len(resto):
                return [("texto", " ".join(resto[k + 1:]))]
            if w.startswith("--split-string="):
                return [("texto", w.split("=", 1)[1] + " " + " ".join(resto[k + 1:]))]
        k = _tras_opciones(resto, "uC", {"unset", "chdir"})
        while k < len(resto) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", resto[k], re.S):
            k += 1
        return desde(k)
    if prog in ("su", "runuser", "flock"):
        for k, w in enumerate(resto):
            if (re.fullmatch(r"-[A-Za-z]*c", w) or w == "--command") and k + 1 < len(resto):
                return [("texto", resto[k + 1])]
            if w.startswith("--command="):
                return [("texto", w.split("=", 1)[1])]
        if prog == "runuser":
            return desde(_tras_opciones(resto, "ugl", {"user", "group"}))
        if prog == "flock":
            return desde(_tras_opciones(resto, "wE", {"timeout", "conflict-exit-code"}) + 1)
        return []
    if prog == "xargs":
        k = _tras_opciones(resto, "adEeIiLlnPs", {"arg-file", "delimiter", "eof", "replace", "max-lines", "max-args",
                                                  "max-procs", "max-chars", "process-slot-var"})
        if k >= len(resto):
            return []
        dentro = _base(resto[k])
        if dentro in _INTERPRETES or _es_python(dentro):
            return [("opaca",)]      # lo que llega por la tubería se ejecuta: no se sabe qué es
        return [("palabras", resto[k:] + ["$XARGS"], False)]      # (los argumentos llegan luego: no se sabe cuáles)
    if prog in _SHELLS:
        # bash [opciones] -c TEXTO: las opciones pueden ir antes y después de -c, y -o/-O/--rcfile se llevan un valor
        # («bash -o pipefail -c reboot»); TEXTO es la primera palabra que no es una opción
        k, con_c = 0, False
        while k < len(resto):
            w = resto[k]
            if w == "--":
                k += 1
                break
            if w in ("-o", "+o", "-O", "+O", "--rcfile", "--init-file"):
                k += 2
                continue
            if re.fullmatch(r"[-+][A-Za-z]+", w):
                con_c = con_c or (w[0] == "-" and "c" in w[1:])
                k += 1
                continue
            if w.startswith("--"):
                k += 1
                continue
            break
        return [("texto", resto[k])] if con_c and k < len(resto) else []
    if prog == "cmd":
        for k, w in enumerate(resto):
            if w.lower() in ("/c", "/k", "/r"):
                return texto_de(k + 1)
            if re.fullmatch(r"/[ckr]\S+", w, re.I) and not re.fullmatch(r"/[ckr]/\S*", w, re.I):
                return [("texto", " ".join([w[2:]] + resto[k + 1:]))]
            m = re.match(r"(?i)(?:/[a-z](?::[^/\s]*)?)*?/[ckr](?=/|$)", w)      # /q/c, /v:on/c: opciones pegadas
            if w.startswith("/") and m:
                junto = re.sub(r"(?i)^(?:/[a-z](?::[^/\s]*)?)*", "", w)
                return [("texto", " ".join(([junto] if junto else []) + resto[k + 1:]))]
        return []
    if prog in ("start-process", "saps"):      # PowerShell: Start-Process PROGRAMA -ArgumentList 'ARGS'
        archivo, args, sueltos, k = "", [], [], 0
        while k < len(resto):
            w = resto[k]
            if w.startswith("-") and len(w) > 1:
                nombre = w[1:].split(":")[0].lower()
                valor = resto[k + 1] if k + 1 < len(resto) else ""
                if nombre and ("filepath".startswith(nombre) or nombre in ("path", "pspath", "lp")):
                    archivo, k = valor, k + 2
                elif nombre and ("argumentlist".startswith(nombre) or nombre == "args"):
                    args.append(valor)
                    k += 2
                elif nombre in ("wait", "nonewwindow", "passthru", "usenewenvironment", "loaduserprofile", "noprofile"):
                    k += 1
                else:
                    k += 2
                continue
            sueltos.append(w)
            k += 1
        if not archivo and sueltos:
            archivo, sueltos = sueltos[0], sueltos[1:]
        if not archivo:
            return []
        return [("texto", " ".join([archivo] + [a.replace(",", " ") for a in args + sueltos]))]
    if prog == "new-scheduledtaskaction":      # -Execute PROGRAMA -Argument 'ARGS': lo que hará la tarea
        partes = {}
        for k, w in enumerate(resto[:-1]):
            if w.lower() in ("-execute", "-argument"):
                partes[w.lower()] = resto[k + 1]
        return [("texto", partes.get("-execute", "") + " " + partes.get("-argument", ""))] if partes else []
    if prog in ("schtasks", "at") and any(w.lower() == "/tr" for w in resto):      # schtasks /create … /tr "orden"
        k = next(k for k, w in enumerate(resto) if w.lower() == "/tr")
        return texto_de(k + 1)[:1] if k + 1 < len(resto) else []
    if prog in ("at", "batch"):
        if any(w == "-f" or re.fullmatch(r"-[A-Za-z]*f", w) for w in resto):
            return [("opaca",)]      # at -f archivo: lo que haya en el archivo
        # at de Windows: at 23:00 [/every:…] orden
        k = 0
        while k < len(resto) and (re.fullmatch(r"(?i)[\d:./+]+|now|noon|midnight|teatime|today|tomorrow|next|"
                                               r"minutes?|hours?|days?|weeks?|am|pm|\\\\\S+|/\S+|-\S+", resto[k])):
            k += 1
        return desde(k)
    if prog in ("tmux", "screen", "byobu"):      # tmux new 'orden', tmux send-keys 'orden' Enter, screen -X stuff 'orden\n'
        teclas = {"enter", "c-m", "c-j", "kpenter", "^m"}
        textos = [_ansi_c(w) for w in resto if not w.startswith("-") and w.lower() not in teclas]
        out = [("texto", t) for t in textos if " " in t.strip()]
        if prog == "screen":
            out += desde(_tras_opciones(resto, "SLtpchXe"))
        sub = [w for w in resto if not w.startswith("-")]
        if prog != "screen" and sub and sub[0] in ("new", "new-session", "new-window", "neww", "split-window", "splitw",
                                                   "respawn-pane", "respawnp", "respawn-window", "respawnw", "run-shell",
                                                   "run", "display-popup", "popup", "send-keys", "send"):
            out += [("texto", " ".join(textos[1:]))] if len(textos) > 1 else []
        return out
    if prog in _COLA:
        marcas = _COLA[prog]
        for k, w in enumerate(resto):
            if w in marcas:
                return desde(k + 1) + texto_de(k + 1)[:1]
        if marcas:
            return []
        # sin marca: el programa que lanza es una de las primeras palabras que no son opciones (strace -o log orden)
        return [x for k, w in enumerate(resto[:8]) if not w.startswith(("-", "+")) for x in desde(k)][:4]
    if prog == "start":
        k = 0
        while k < len(resto) and resto[k].startswith("/"):
            k += 2 if resto[k].lower() == "/d" else 1
        return desde(k) + desde(k + 1)      # (la primera palabra puede ser el título de la ventana)
    if prog == "call":      # cmd: «call shutdown /s» ejecuta lo de detrás (y «call :etiqueta», nada)
        return desde(0)
    if prog in ("powershell", "pwsh"):
        k = 0
        while k < len(resto):
            w = resto[k].lower()
            if not w.startswith("-"):
                return texto_de(k)
            if w in ("-encodedcommand", "-enc", "-en", "-e", "-ec", "-encodeda") or w.startswith("-encodedc"):
                return [("opaca",)]
            if w in ("-command", "-c", "-com", "-comm", "-comma", "-comman"):
                return texto_de(k + 1)
            if w in ("-file", "-f"):
                return []
            k += 2 if w in ("-executionpolicy", "-ep", "-ex", "-windowstyle", "-w", "-configurationname", "-version",
                            "-v", "-outputformat", "-of", "-inputformat", "-if", "-psconsolefile", "-workingdirectory",
                            "-wd", "-settingsfile", "-custompipename") else 1
        return []
    if prog == "ssh":
        k = _tras_opciones(resto, "bcDEeFIiJLlmOopQRSWw")
        return texto_de(k + 1)      # la orden que se ejecuta en la otra máquina
    if prog == "find":
        caminos = []
        for w in resto:
            if w.startswith(("-", "(", "!")):
                break
            caminos.append(w)
        filtro = any(w in ("-name", "-iname", "-path", "-ipath", "-regex", "-iregex", "-newer", "-mtime", "-mmin",
                           "-user", "-size") for w in resto)
        lugar = "./x" if filtro and set(caminos or ["."]) <= {".", "./"} else (caminos or ["."])[0]
        out = []
        for k, w in enumerate(resto):
            if w in ("-exec", "-execdir", "-ok", "-okdir"):
                fin = next((j for j in range(k + 1, len(resto)) if resto[j] in (";", "+", "\\;")), len(resto))
                out.append(("palabras", [lugar if x == "{}" else x for x in resto[k + 1:fin]], False))
        return out
    return []


def _destino_fuera(host: str) -> bool:
    """¿Este destino está fuera de la red de prácticas? Las IP privadas (10/8, 172.16/12, 192.168/16, 127/8), localhost y
    un nombre sin punto (otra máquina de la red interna) no; una IP pública o un dominio, sí."""
    host = host.strip().strip("[]").lower()
    host = host.split("@")[-1]
    if not host:
        return False
    if host.count(":") == 1:      # host:puerto o host:ruta
        host = host.split(":")[0]
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return not (host == "localhost" or "." not in host)
    return not any(ip in red for red in _REDES_PRIVADAS)


def _host_de_url(palabra: str) -> str:
    m = re.match(r"(?i)(?:[a-z][a-z0-9+.-]*://)?(?:[^@/\s]*@)?(\[[^\]]+\]|[^:/\s?#]+)", palabra)
    return m.group(1) if m else ""


# ---------------------------------------------------------------- lo peligroso, por motivos

def _orden_de(ws: list[str]) -> tuple[str, list[str]]:
    """(programa, resto) de un trozo leído tal cual, saltando sudo, nohup, VAR=valor y sus opciones."""
    k = 0
    while k < len(ws):
        w = ws[k]
        if _base(w) in _LANZADORES or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=\S*", w):
            k += 1
            while k < len(ws) and ws[k].startswith("-"):      # sudo -E, timeout -s…: las opciones del lanzador
                k += 1
            while k < len(ws) and re.fullmatch(r"\d+[smh]?", ws[k]):      # timeout 10 orden
                k += 1
            continue
        break
    if k >= len(ws):
        return "", []
    return _base(ws[k]), ws[k + 1:]


def _ruta_normal(x: str) -> str:
    """La ruta como la ve rm, en minúsculas: ${A:-/} → /, $HOME → ~, una $VAR desconocida → nada (si va vacía, rm la
    toma así), /./ y // de menos, ../ resuelto."""
    x = x.lower()
    x = re.sub(r"\$\{\w+:?[-=?+]([^}]*)\}", r"\1", x)      # ${A:-/} → / (el valor por defecto)
    x = re.sub(r"\$\{?home\}?", "~", x)
    x = re.sub(r"\$\{?\w+\}?", "", x)      # una variable que nadie ha puesto: vacía
    if x.startswith("/"):
        x = posixpath.normpath(x)
        x = "/" if x == "//" else x
    elif x.startswith("~"):
        casa = posixpath.normpath("/home/usuario" + x[1:])
        x = "~" if casa in ("/home/usuario", "/home/usuario/*") else ("/home" if not casa.startswith("/home/usuario/")
                                                                      else "~/" + casa[len("/home/usuario/"):])
    elif x:
        x = posixpath.normpath(x)
    return x


def _objetivo_malo_bash(x: str) -> bool:
    """Lo de `_objetivo_malo`, además con la ruta normalizada (`_ruta_normal`) y con un comodín en la primera carpeta
    (/e* puede ser /etc, /*/ es todo)."""
    if _objetivo_malo(x):
        return True
    n = _ruta_normal(x)
    if n != x.lower() and (not n or _objetivo_malo(n)):
        return True
    if re.fullmatch(r"(\.\./?)+\*?|\.\.(/\.\.)+/?\*?", n):      # ../.. : lo de arriba
        return True
    return n.startswith("/") and bool(re.search(r"[*?\[]", n.split("/")[1] if n.count("/") else n))


_WIN_MALAS = re.compile(r"(?i)^(?:[a-z]:[\\/]?(?:\*(?:\.\*)?)?|[a-z]:[\\/](?:windows|program files(?: \(x86\))?|programdata|users)"
                        r"(?:[\\/].*)?|(?:\$env:|%)(?:systemroot|windir|systemdrive|programfiles|programdata|"
                        r"userprofile)%?(?:[\\/].*)?|[\\/]{1,2}(?:\*(?:\.\*)?)?)$")


def _opciones_cmd(palabras: list[str]) -> list[str]:
    """Las opciones de cmd separadas: /s/q/f → /s /q /f (del /s/q/f, rd /s/q)."""
    out = []
    for x in palabras:
        if re.fullmatch(r"(?:/[a-z](?::[^/\s]*)?){2,}", x):
            out += re.findall(r"/[a-z](?::[^/\s]*)?", x)
        else:
            out.append(x)
    return out


def _borra(ws: list[str], low: str) -> bool:
    # rm recursivo sobre la raíz, la carpeta del usuario, todo (*), lo de arriba (..) o una carpeta del sistema
    for k, w in enumerate(ws):
        base = _base(w)
        resto = ws[k + 1:]
        if base == "rm":
            recursivo = any(x == "--recursive" or re.fullmatch(r"-[A-Za-z]*[rR][A-Za-z]*", x) for x in resto)
            recursivo = recursivo or any(re.fullmatch(r"(?i)-rec\w*(?::\$?true)?", x) for x in resto)      # PowerShell
            # (en PowerShell, rm es Remove-Item: rm -r -fo C:\Windows\System32 también)
            if recursivo and any(_objetivo_malo_bash(x) or _WIN_MALAS.match(x.lower().strip("\"'"))
                                 for x in resto if not x.startswith("-")):
                return True
        elif base == "rsync" and any(x.startswith(("--del", "--remove-source-files")) for x in resto):
            sueltos = [x for x in resto if not x.startswith("-")]      # rsync --delete vacía/ /: deja el destino vacío
            if sueltos and _objetivo_malo_bash(sueltos[-1]):
                return True
        elif base == "mv":
            sueltos = [x for x in resto if not x.startswith("-")]      # mv /etc /tmp/x: el sistema se queda sin /etc
            if any(_ruta_normal(x) in ("/", "/*", "~", "~/*") + _SISTEMA for x in sueltos[:-1]):
                return True
    # Remove-Item -Recurse, del /s, rd /s sobre C:\, \, C:\Windows\System32, $env:SystemRoot, %windir%…
    if re.search(r"\b(remove-item|ri|del|erase|rd|rmdir)\b", low):
        palabras = _opciones_cmd([x.lower() for x in ws])
        recursivo = any(x in ("-r", "/s") or re.fullmatch(r"-rec\w*(?::\$?true)?", x) for x in palabras)
        if recursivo and any(x.rstrip("\\/") in {r.rstrip("\\/") for r in _RAICES_WIN} or x in _RAICES_WIN
                             or _WIN_MALAS.match(x)
                             for x in palabras if not x.startswith("-") and not re.fullmatch(r"/[a-z](?::\S*)?", x)):
            return True
    # chmod/chown -R (e icacls /t, takeown /r) sobre la raíz o una carpeta del sistema entera
    if re.search(r"\b(chmod|chown|chgrp|setfacl|chattr)\b", low) and any(re.fullmatch(r"-[A-Za-z]*R[A-Za-z]*|--recursive", x)
                                                                        for x in ws):
        if any(x.rstrip("/") in ("",) + _SISTEMA and x.startswith("/") for x in ws) or "/*" in ws:
            return True
    if re.search(r"\b(icacls|cacls|takeown)\b", low):
        palabras = _opciones_cmd([x.lower() for x in ws])
        if any(x in ("/t", "/r") for x in palabras) and any(_WIN_MALAS.match(x.strip('"')) for x in palabras[1:]
                                                            if not re.fullmatch(r"/[a-z]+(?::\S*)?", x)):
            return True
    return False


def _objetivo_malo(x: str) -> bool:
    """¿Borrar esto (recursivo) se lleva demasiado por delante?"""
    x = x.lower()
    if x in ("/", "/*", "~", "~/", "~/*", "*", ".*", "..", "../", "../*", ".", "./", "./*", "$home", "$home/", "$home/*",
             "${home}", "${home}/", "${home}/*", "/.", "/..") or x in _RAICES_WIN:
        return True
    if re.fullmatch(r"\$\{?\w+\}?/?\*?", x):      # una variable que nadie ha puesto: si va vacía, rm -rf /
        return True
    sin_cola = re.sub(r"/+\*?$", "", x) or "/"
    if sin_cola == "/":
        return True
    # una carpeta del sistema o algo dentro de ella (/srv/web, /var/www…): con la duda, se pregunta
    return any(sin_cola == d or sin_cola.startswith(d + "/") or (d.startswith("/lib") and re.fullmatch(r"/lib\w*", sin_cola))
               for d in _SISTEMA)


def _formatea(prog: str, resto: list[str], low: str) -> bool:
    if re.search(r"\b(mkfs(\.\w+)?|wipefs|shred|diskpart|format-volume|clear-disk|remove-partition|initialize-disk|"
                 r"blkdiscard|mkswap|pvremove|vgremove|lvremove|zpool\s+destroy|luksformat|lukserase|"
                 r"mdadm\b.*--zero-superblock|hdparm\b.*--security-erase|nvme\s+format)\b", low):
        return True
    if re.search(r"\bdd\b.*\bof=/dev/", low):
        return True
    if prog in ("fdisk", "parted", "sfdisk", "gdisk", "cfdisk", "sgdisk") and not any(x in ("-l", "--list") for x in resto):
        return True
    return bool(re.search(r"\bformat\s+[a-z]:", low))


_PROCESOS_VITALES = {"1", "-1", "init", "systemd", "csrss", "csrss.exe", "wininit", "wininit.exe", "winlogon",
                     "winlogon.exe", "lsass", "lsass.exe", "smss", "smss.exe", "services", "services.exe", "svchost",
                     "svchost.exe"}
_PROCESOS_RED = {"networkmanager", "dhclient", "dhcpcd", "systemd-networkd", "wpa_supplicant", "sshd", "nm-applet"}


def _objetivos_kill(prog: str, resto: list[str]) -> list[str]:
    """A quién mata kill/pkill/killall/taskkill/Stop-Process (en minúsculas)."""
    if prog == "kill":
        out, k, senal = [], 0, False
        while k < len(resto):
            w = resto[k]
            if w == "--":
                out += resto[k + 1:]
                break
            if w in ("-s", "-n") and k + 1 < len(resto):
                senal, k = True, k + 2
                continue
            if w.startswith("-") and not senal and len(w) > 1:
                senal = True      # la primera «-algo» es la señal (kill -9 1, kill -1 1234)
            else:
                out.append(w)
            k += 1
        return [x.lower() for x in out]
    if prog in ("pkill", "killall", "pgrep", "skill"):
        return [x.lower() for x in resto if not x.startswith("-")]
    if prog == "taskkill":
        return [resto[k + 1].lower() for k, w in enumerate(resto[:-1]) if w.lower() in ("/im", "/pid")]
    if prog in ("stop-process", "spps"):
        return [x.lower().strip(",") for x in resto if not x.startswith("-")]
    return []


def _apaga(prog: str, resto: list[str], low: str) -> bool:
    if prog in ("shutdown", "poweroff", "reboot", "halt", "psshutdown", "psshutdown64", "tsshutdn", "killall5"):
        return True
    if prog in ("init", "telinit") and resto[:1] in (["0"], ["6"], ["1"], ["s"], ["S"]):
        return True
    if prog in ("systemctl", "loginctl") and any(x.lower() in ("poweroff", "reboot", "halt", "kexec", "rescue", "emergency",
                                                              "suspend", "hibernate", "hybrid-sleep",
                                                              "suspend-then-hibernate", "soft-reboot") for x in resto):
        return True
    if prog == "systemctl" and any(re.fullmatch(r"(poweroff|reboot|halt|kexec|rescue|emergency|shutdown|"
                                                r"runlevel[016]|ctrl-alt-del)(\.target)?", x.lower()) for x in resto):
        return True      # systemctl isolate poweroff.target, systemctl start reboot.target
    if prog == "kexec" and any(x in ("-e", "--exec") for x in resto):
        return True
    if prog in ("kill", "pkill", "killall", "skill", "taskkill", "stop-process", "spps") and \
            set(_objetivos_kill(prog, resto)) & _PROCESOS_VITALES:
        return True      # kill -9 1, kill -9 -1, pkill systemd, taskkill /im csrss.exe
    if prog in ("gnome-session-quit", "xfce4-session-logout", "lxqt-leave", "mate-session-save") and \
            re.search(r"--(power-?off|reboot|halt|shutdown)\b", low):
        return True
    if re.search(r"\b(stop-computer|restart-computer)\b", low) or "sysrq-trigger" in low:
        return True
    if re.search(r"login1\b.*\b(reboot|poweroff|power_off|halt|suspend|hibernate)\b|\bwin32shutdown\w*\b|\bexitwindowsex\b|"
                 r"\bsetsuspendstate\b|\bwmic\b.*\b(reboot|shutdown)\b", low):
        return True
    # WMI/CIM: Invoke-WmiMethod -Class Win32_OperatingSystem -Name Reboot · Invoke-CimMethod … -MethodName Shutdown ·
    # (gwmi win32_operatingsystem).reboot() · … | ForEach-Object { $_.Reboot() }
    if re.search(r"\b(?:win32|cim)_operatingsystem\b.*\b(?:reboot|shutdown|setpowerstate)\b", low) or \
            re.search(r"(?:\$[\w:]+|\))\s*\.\s*(?:reboot|shutdown)\s*\(\s*\)", low) or \
            re.search(r"\binvoke-(?:wmi|cim)method\b.*-(?:method)?name\s+[\"']?(?:reboot|shutdown|win32shutdown)", low):
        return True
    if re.search(r":\s*\(\s*\)\s*\{", low):      # la «bomba» :(){ :|:& };:
        return True
    return bool(re.search(r"(?<![\w-])([a-z_][\w-]{0,40})\s*\(\s*\)\s*\{[^}]{0,200}\b\1\b\s*\|\s*\1\b", low))      # …con nombre


_HAY_SERVICIO_WIN = re.compile(r"winrm|termservice|sshd|dhcp|netman|nlasvc|nsi|netprofm|lanmanworkstation|psremoting")


def _sin_red(prog: str, resto: list[str], low: str) -> bool:
    if re.search(r"\bip\s+(-\S+\s+)*l(i(n(k)?)?)?\s+s(e(t)?)?\b.*\bdown\b", low) or re.search(r"\bifdown\b", low):
        return True
    if re.search(r"\bip\s+(-\S+\s+)*(l(i(n(k)?)?)?)\s+(del|delete)\b", low):
        return True
    if re.search(r"\bip\s+(-\S+\s+)*(a|ad|add|addr|addre|addres|address|r|ro|rou|rout|route)\s+(f|fl|flu|flus|flush)\b", low):
        return True      # ip addr flush, ip route flush: la máquina se queda sin dirección o sin ruta
    if re.search(r"\bip\s+(-\S+\s+)*r(o(u(te?)?)?)?\s+(d|del|delete)\s+(default|0\.0\.0\.0(/0)?)\b", low) or \
            re.search(r"\broute\s+(-\S+\s+)*(del|delete)\s+(-net\s+)?(default|0\.0\.0\.0)\b", low):
        return True
    if re.search(r"\bifconfig\s+\S+\s+down\b", low) or re.search(r"\bnmcli\b.*\b(down|off|disconnect|dis|delete|del)\b", low):
        return True
    if re.search(r"\bsystemctl\s+(-\S+\s+)*(stop|disable|mask|kill)\s+(-\S+\s+)*"
                 r"(ssh|sshd|networking|networkmanager|systemd-networkd)(\.service)?\b", low):
        return True
    if re.search(r"\b(service)\s+(ssh|sshd|networking|network-manager)\s+stop\b", low) or \
            re.search(r"init\.d/(networking|network-manager|ssh)\s+stop\b", low):
        return True
    # Windows: parar o desactivar el acceso remoto o la red (WinRM, Escritorio remoto, sshd, DHCP…), como «systemctl stop ssh»
    servicios_win = r"[\"']?(?:winrm|termservice|sshd|dhcp|netman|nlasvc|nsi|netprofm|lanmanworkstation)\b"
    if _HAY_SERVICIO_WIN.search(low) and re.search(r"\b(?:stop-service|spsv|suspend-service)\b.*(?:^|\s|,)" + servicios_win, low) or \
            re.search(r"\bset-service\b.*" + servicios_win + r".*-startuptype\s+[\"']?disabled|"
                      r"\bset-service\b.*-startuptype\s+[\"']?disabled\b.*" + servicios_win, low) or \
            re.search(r"\b(?:get-service|gsv)\b.*" + servicios_win + r".*\|\s*(?:stop-service|spsv)\b", low) or \
            re.search(r"\bnet(?:\.exe)?\s+stop\s+" + servicios_win, low) or \
            re.search(r"\bsc(?:\.exe)?\s+(?:\\\\\S+\s+)?(?:stop|delete)\s+" + servicios_win, low) or \
            re.search(r"\bsc(?:\.exe)?\s+(?:\\\\\S+\s+)?config\s+" + servicios_win + r".*\bstart=\s*disabled", low) or \
            re.search(r"\bdisable-psremoting\b|\bwinrm\s+(?:delete|d)\b", low):
        return True
    if prog in ("kill", "pkill", "killall", "skill", "taskkill", "stop-process", "spps") and \
            set(_objetivos_kill(prog, resto)) & _PROCESOS_RED:
        return True
    if prog in ("iptables", "ip6tables", "iptables-legacy", "iptables-nft"):
        if re.search(r"(^|\s)(-p|--policy)\s+\S+\s+(drop|reject)\b", low):      # iptables -P INPUT DROP
            return True
        if re.search(r"(^|\s)-j\s+(drop|reject)\b", low):
            # (-p tcp o -m solos no acotan: tirar todo el TCP también corta ssh)
            filtros = re.findall(r"(?:^|\s)(-s|--source|-d|--destination|--dport|--dports|--sport|--sports|-i|-o|"
                                 r"--src-range|--dst-range|--in-interface|--out-interface)\b", low)
            if not filtros or re.search(r"--dports?\s+(\S*,)?(22|ssh)\b", low):      # todo, o el puerto de ssh
                return True
    if prog == "nft" and re.search(r"\bpolicy\s+(drop|reject)\b", low):
        return True
    if prog == "ufw" and (re.search(r"\bdefault\s+(deny|reject)\b", low)
                          or re.search(r"\b(deny|reject)\s+(in\s+|out\s+)?(22|ssh|openssh)\b", low)):
        return True
    if re.search(r"\bnetsh\s+advfirewall\b.*\b(blockinbound|blockoutbound)\b", low) or \
            re.search(r"\bset-netfirewallprofile\b.*-default(inbound|outbound)action\s+block\b", low):
        return True
    return bool(re.search(r"\bdisable-netadapter\b", low) or re.search(r"\bnetsh\s+interface\b.*\bdisable", low))


def _base_datos(low: str) -> bool:
    return bool(re.search(r"\bdrop\s+(database|schema)\b|\bmysqladmin\b.*\bdrop\b|\bdropdb\b|\bdropdatabase\s*\(", low))


def _arranque(low: str, entera: str) -> bool:
    if re.search(r"\breg(\.exe)?\s+delete\s+[\"']?hklm", low) or re.search(r"\bremove-item\b.*\bhklm:", low):
        return True
    if re.search(r"\b(bcdedit|grub-install|efibootmgr|bootrec|bcdboot)\b", low):
        return True
    if re.search(r"\brm\b(\s+-\S+)*\s+['\"]?/boot(/|\b)", low):      # rm /boot/vmlinuz*: sin núcleo no arranca
        return True
    return bool(re.search(r"\bupdate-grub\b", entera) and re.search(r"\brm\b", entera))


def _root(prog: str, resto: list[str], low: str) -> bool:
    if re.search(r"\bpasswd\s+(-\S+\s+)*root\b", low):
        return True
    if re.search(r"\busermod\b.*\broot\b", low) or re.search(r"\b(userdel|deluser)\s+(-\S+\s+)*root\b", low):
        return True
    if re.search(r"\bnet\s+user\s+[\"']?(administrador|administrator)[\"']?\s+\S", low):
        return True
    return bool(re.search(r"\b(disable-localuser|remove-localuser|rename-localuser|set-localuser)\b.*administra", low))


# ---------------------------------------------------------------- quitar o bloquear una cuenta (HR-1)
# En las prácticas de usuarios se crean y se borran cuentas de prueba todo el rato: borrar una cuenta corriente no pide
# permiso. Sí lo pide cuando la cuenta es la PRINCIPAL de la máquina (la de la sesión con la que entra la app), una del
# sistema, root/Administrador, o no se puede saber cuál es (variable, comodín, lista leída de otro sitio). Va por lo que
# HACE la orden (quitar, bloquear, caducar o sacar de los administradores) y por de QUIÉN es la cuenta.
_CUENTAS_SISTEMA = {"daemon", "bin", "sys", "sync", "games", "man", "lp", "mail", "news", "uucp", "proxy", "www-data",
                    "backup", "list", "irc", "gnats", "nobody", "sshd", "mysql", "postgres", "syslog", "messagebus",
                    "uuidd", "tcpdump", "tss", "landscape", "pollinate", "polkitd", "rtkit", "avahi", "colord", "dnsmasq",
                    "usbmux", "kernoops", "saned", "pulse", "geoclue", "gdm", "lightdm", "sddm", "whoopsie", "lxd",
                    "dhcpcd", "statd", "ntp", "chrony", "postfix", "dovecot", "bind", "named", "redis", "mongodb",
                    "ftp", "nginx", "apache", "speech-dispatcher", "cups-pk-helper", "fwupd-refresh", "hplip"}
_ROOTS = {"root", "administrador", "administrator"}
_GRUPOS_ADMIN = {"sudo", "adm", "wheel", "admin", "administradores", "administrators"}
_LA_DE_LA_SESION = {"$user", "${user}", "$logname", "${logname}", "$(whoami)", "`whoami`", "%username%",
                    "$env:username", "${env:username}"}
_NOMBRE_INCIERTO = re.compile(r"[$%`*?\[\]{}()]")      # variable, sustitución o comodín: no se sabe qué cuenta es
_PS_INTERRUPTORES = {"confirm", "whatif", "verbose", "debug", "force", "passthru"}


def _norm_cuenta(nombre) -> str:
    """El nombre de una cuenta para compararlo: sin comillas ni espacios de los lados y en minúsculas (Windows no
    distingue; en Linux, con la duda, mejor una tarjeta de más que una cuenta borrada)."""
    return str(nombre or "").strip().strip("'\"").lower()


def _caduca(valor) -> bool:
    """¿Esta fecha de caducidad (usermod -e, chage -E) deja la cuenta ya caducada? 0, 1, una fecha pasada o algo que no
    se entiende: sí. «-1» o vacío (quitar la caducidad) y una fecha futura: no."""
    import datetime
    v = str(valor or "").strip().strip("'\"")
    if v in ("", "-1"):
        return False
    hoy = datetime.date.today()
    if re.fullmatch(r"\d+", v):
        return int(v) <= (hoy - datetime.date(1970, 1, 1)).days
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", v)
    if m:
        try:
            return datetime.date(*map(int, m.groups())) <= hoy
        except ValueError:
            return True
    return True


def _separar(resto: list[str], cortas: str = "", largas=()) -> tuple[list[tuple[str, str]], list[str]]:
    """(opciones, sueltos) de una orden de Linux: cada opción como (nombre, valor). `cortas` = letras que se llevan un
    valor («-e 1», «-e1»), `largas` = las largas que lo llevan sin «=» («--shell /bin/false»). «--» acaba."""
    opciones, sueltos, k = [], [], 0
    while k < len(resto):
        w = resto[k]
        if w == "--":
            sueltos += resto[k + 1:]
            break
        if w.startswith("--") and len(w) > 2:
            nombre, igual, valor = w.partition("=")
            if not igual and nombre[2:] in largas and k + 1 < len(resto):
                k += 1
                valor = resto[k]
            opciones.append((nombre, valor))
        elif w.startswith("-") and len(w) > 1:
            for j, c in enumerate(w[1:]):
                if c in cortas:
                    valor = w[j + 2:]
                    if not valor and k + 1 < len(resto):
                        k += 1
                        valor = resto[k]
                    opciones.append(("-" + c, valor))
                    break
                opciones.append(("-" + c, ""))
        else:
            sueltos.append(w)
        k += 1
    return opciones, sueltos


def _parametros_ps(resto: list[str]) -> tuple[dict, list[str]]:
    """({parámetro: valor}, sueltos) de un cmdlet de PowerShell («-Name x», «-Name:x»; -Confirm y compañía sin valor)."""
    params, sueltos, k = {}, [], 0
    while k < len(resto):
        w = resto[k]
        if re.match(r"-[A-Za-z]", w):
            nombre, dos, valor = w[1:].partition(":")
            nombre = nombre.lower()
            if not dos and nombre not in _PS_INTERRUPTORES and k + 1 < len(resto):
                k += 1
                valor = resto[k]
            params[nombre] = valor
        else:
            sueltos.append(w)
        k += 1
    return params, sueltos


def _param_ps(params: dict, *nombres: str) -> str | None:
    """El valor del primer parámetro escrito con cualquiera de esos nombres o su abreviatura (-N, -Na… = -Name)."""
    for clave, valor in params.items():
        if any(n.startswith(clave) for n in nombres):
            return valor
    return None


def _cuentas_quitadas(prog: str, resto: list[str]) -> list[str]:
    """Las cuentas que esta orden borra, bloquea, caduca, deja sin poder entrar o saca de los administradores ("" = toca
    una y no dice cuál; «$user» = la del que la escribe). [] si no hace nada de eso con ninguna cuenta."""
    resto = _sin_redirecciones(resto)
    if any(w in ("-h", "--help", "/?", "-?") for w in resto):
        return []
    if prog == "userdel":
        return _separar(resto, "RP", ("root", "prefix"))[1][:1] or [""]
    if prog == "deluser":
        opciones, sueltos = _separar(resto, "c", ("conf", "backup-to"))
        if any(n == "--group" for n, _ in opciones):
            return []      # (borra un grupo)
        if len(sueltos) >= 2:      # deluser X grupo: la saca del grupo; solo cuenta si es el de los administradores
            return sueltos[:1] if _norm_cuenta(sueltos[1]) in _GRUPOS_ADMIN else []
        return sueltos[:1] or [""]
    if prog == "gpasswd":
        opciones, sueltos = _separar(resto, "adAMQ", ("add", "delete", "administrators", "members", "root"))
        quitada = next((v for n, v in opciones if n in ("-d", "--delete")), None)
        if quitada is None or not sueltos or _norm_cuenta(sueltos[-1]) not in _GRUPOS_ADMIN:
            return []
        return [quitada]
    if prog == "usermod":
        opciones, sueltos = _separar(resto, "cdefgGlpRPsuvVwWZ", (
            "comment", "home", "expiredate", "inactive", "gid", "groups", "login", "password", "root", "prefix", "shell",
            "uid", "add-subuids", "del-subuids", "add-subgids", "del-subgids", "selinux-user"))
        nombres = [n for n, _ in opciones]
        grupos = next((v for n, v in opciones if n in ("-G", "--groups")), None)
        admin_en = grupos is not None and bool({_norm_cuenta(g) for g in grupos.split(",")} & _GRUPOS_ADMIN)
        bloquea = (any(n in ("-L", "--lock") for n in nombres)
                   or any(n in ("-e", "--expiredate") and _caduca(v) for n, v in opciones)
                   or any(n in ("-s", "--shell") and _base(v) in ("nologin", "false") for n, v in opciones)
                   # -G sin -a cambia TODOS sus grupos (la saca de sudo si no lo nombra); -r -G sudo la saca de sudo
                   or grupos is not None and not any(n in ("-a", "--append") for n in nombres) and (
                       admin_en if any(n in ("-r", "--remove") for n in nombres) else not admin_en))
        return (sueltos[-1:] or [""]) if bloquea else []
    if prog == "passwd":
        opciones, sueltos = _separar(resto, "nxwirRP", ("mindays", "maxdays", "warndays", "inactive", "repository",
                                                         "root", "prefix"))
        if not any(n in ("-l", "--lock", "-d", "--delete") for n, _ in opciones):
            return []
        return sueltos[:1] or ["$user"]      # (sin nombre: la del que la escribe)
    if prog == "chage":
        opciones, sueltos = _separar(resto, "dEImMRPW", ("lastday", "expiredate", "inactive", "mindays", "maxdays",
                                                          "root", "prefix", "warndays"))
        if not any(n in ("-E", "--expiredate") and _caduca(v) for n, v in opciones):
            return []
        return sueltos[-1:] or [""]
    if prog == "chsh":
        opciones, sueltos = _separar(resto, "sR", ("shell", "root"))
        if not any(n in ("-s", "--shell") and _base(v) in ("nologin", "false") for n, v in opciones):
            return []
        return sueltos[-1:] or ["$user"]
    if prog == "net" and resto:
        que, sueltos = resto[0].lower(), [w for w in resto[1:] if not w.startswith("/")]
        interruptores = [w.lower() for w in resto[1:] if w.startswith("/")]
        quita = any(i in ("/delete", "/del") for i in interruptores)
        if que in ("user", "users") and (quita or any(re.fullmatch(r"/active:no", i) for i in interruptores)):
            return sueltos[:1] or [""]
        if que == "localgroup" and quita and len(sueltos) >= 2 and _norm_cuenta(sueltos[0]) in _GRUPOS_ADMIN:
            return sueltos[1:]
        return []
    if prog in ("remove-localuser", "disable-localuser"):
        params, sueltos = _parametros_ps(resto)
        if _param_ps(params, "sid", "inputobject") is not None:
            return [""]
        nombre = _param_ps(params, "name")
        nombres = nombre if nombre is not None else ",".join(sueltos)
        return [n for n in nombres.split(",") if n.strip()] or [""]
    if prog == "remove-localgroupmember":
        params, sueltos = _parametros_ps(resto)
        grupo = _param_ps(params, "group", "name")
        miembros = _param_ps(params, "member")
        grupo = grupo if grupo is not None else (sueltos.pop(0) if sueltos else "")
        miembros = miembros if miembros is not None else ",".join(sueltos)
        if _norm_cuenta(grupo) not in _GRUPOS_ADMIN:
            return []
        return [n for n in miembros.split(",") if n.strip()] or [""]
    return []


def _contexto_cuentas() -> tuple[str, frozenset]:
    """(la cuenta de la sesión, las creadas en la tarea) que ha recibido `peligrosa`, ya normalizadas."""
    return getattr(_LOCAL, "cuentas", None) or ("", frozenset())


def _motivo_cuenta(nombre: str) -> str:
    """Por qué quitar o bloquear esta cuenta pide permiso, o "" si es una cuenta corriente de prácticas."""
    sesion, nuevas = _contexto_cuentas()
    n = _norm_cuenta(nombre)
    if n in _ROOTS:
        return ROOT
    if n in _LA_DE_LA_SESION or (sesion and n == sesion):
        return CUENTA_TUYA
    if n in _CUENTAS_SISTEMA or n.startswith(("systemd-", "_")):
        return CUENTA_SISTEMA
    if not n or _NOMBRE_INCIERTO.search(n):
        return CUENTA_DUDA
    if n in nuevas or sesion:      # creada en esta tarea, o se sabe cuál es la de la sesión y no es esta
        return ""
    return CUENTA_DUDA      # no se sabe cuál es la de la sesión: podría ser esta


def _cuenta(prog: str, resto: list[str]) -> str:
    """El motivo más grave de las cuentas que quita o bloquea esta orden (basta una), o ""."""
    motivos = {_motivo_cuenta(n) for n in _cuentas_quitadas(prog, resto)}
    return next((m for m in (ROOT, CUENTA_TUYA, CUENTA_SISTEMA, CUENTA_DUDA) if m in motivos), "")


def cuentas_creadas(orden: str) -> set[str]:
    """Las cuentas que crea esta orden (useradd, adduser, «net user X … /add», New-LocalUser), en minúsculas y solo las
    de nombre escrito. Las de una práctica o una tarea que las crea son de prueba: borrarlas no pide permiso (HR-1)."""
    out = set()
    for ws, _ in _comandos(str(orden or "")):      # (leída como bash: «--gecos '' x» conserva su valor vacío)
        k = _inicio(ws)
        if k >= len(ws):
            continue
        prog, resto, _ = _prog_real(ws, k)
        resto = _sin_redirecciones(resto)
        nombres = []
        if prog == "useradd":
            opciones, sueltos = _separar(resto, "bcdefgGkKpRPsuZ", (
                "base-dir", "comment", "home-dir", "expiredate", "inactive", "gid", "groups", "skel", "key", "password",
                "root", "prefix", "shell", "uid", "selinux-user"))
            nombres = [] if any(n in ("-D", "--defaults") for n, _ in opciones) else sueltos[-1:]
        elif prog == "adduser":
            sueltos = _separar(resto, "", ("home", "shell", "uid", "gid", "ingroup", "gecos", "firstuid", "lastuid",
                                           "firstgid", "lastgid", "conf", "comment"))[1]
            nombres = sueltos if len(sueltos) == 1 else []      # (adduser X grupo: la mete en un grupo)
        elif prog == "net" and resto[:1] and resto[0].lower() in ("user", "users"):
            if any(w.lower() == "/add" for w in resto):
                nombres = [w for w in resto[1:] if not w.startswith("/")][:1]
        elif prog == "new-localuser":
            params, sueltos = _parametros_ps(resto)
            nombre = _param_ps(params, "name")
            nombres = [nombre] if nombre is not None else sueltos[:1]
        out |= {_norm_cuenta(n) for n in nombres if n and not _NOMBRE_INCIERTO.search(n)}
    return out


# ---------------------------------------------------------------- órdenes que nunca van solas (encargo de unión, tarea 9)
# Cortan la sesión, abren el cortafuegos o cambian una contraseña que la persona no escribe. Lo de una cuenta (matar todo
# lo de un usuario, cambiarle la contraseña) va como HR-1: solo si es la de la sesión, root o no se sabe cuál es; la de
# un usuario de prueba, no.

_CORTAFUEGOS_SERVICIOS = r"(?:ufw|firewalld|nftables|iptables|ip6tables|netfilter-persistent|mpssvc)"
_GESTOR_SESION = r"(?:gdm3?|lightdm|sddm|lxdm|xdm|display-manager)"
_SALIR_SESION = {"gnome-session-quit", "xfce4-session-logout", "lxqt-leave", "cinnamon-session-quit", "xflock4",
                 "logoff", "tsdiscon", "rwinsta"}
_BLOQUEA_PANTALLA = re.compile(r"\bxdg-screensaver\s+lock\b|\bgnome-screensaver-command\s+(?:\S+\s+)*(?:-l|--lock|-a|"
                               r"--activate)\b|\bdm-tool\s+(?:lock|switch-to-greeter)\b|\blight-locker-command\s+-l\b|"
                               r"\blockworkstation\b|\bksmserver\b.*\blogout\b|\borg\.kde\.shutdown\b.*\blogout\b|"
                               r"\bsessionmanager\b.*\blogout\b|\breset\s+session\b")


# programas que solo leen o enseñan texto: lo que lleva entre comillas («grep "service ufw stop" guia.txt») no se ejecuta
_SOLO_LEEN = {"grep", "egrep", "fgrep", "zgrep", "rg", "ag", "git", "journalctl", "man", "less", "more", "head", "tail",
              "cat", "wc", "apropos", "whatis"}


def _systemctl_para(prog: str, resto: list[str], verbos: tuple, servicios: str) -> bool:
    """¿Es «systemctl VERBO … SERVICIO» con uno de esos `verbos` y un servicio que case con `servicios`?"""
    if prog != "systemctl":
        return False
    sueltos = [w.lower() for w in resto if not w.startswith("-")]
    return bool(sueltos[:1] and sueltos[0] in verbos and
                any(re.fullmatch(servicios + r"(?:\.service)?", w) for w in sueltos[1:]))


def _cortafuegos(prog: str, resto: list[str], low: str) -> bool:
    """¿Apaga, quita o vacía el cortafuegos? ufw disable/reset, iptables -F (de la tabla filter), nft flush o delete de
    un ruleset, tabla o cadena, parar o desactivar su servicio, la zona «trusted» de firewalld, y en Windows apagar el
    Firewall (netsh, Set-NetFirewallProfile, el servicio mpssvc), y dejarlo abierto a todo lo que entra (la política
    ACCEPT de iptables, «ufw default allow»). Abrir un puerto o mirar las reglas, no. Lo que solo lee texto, no."""
    if prog in _SOLO_LEEN:
        return False
    if re.search(r"\bservice\s+" + _CORTAFUEGOS_SERVICIOS + r"\s+stop\b|init\.d/" + _CORTAFUEGOS_SERVICIOS + r"\s+stop\b", low):
        return True      # (antes que «ufw» e «iptables»: «/etc/init.d/ufw stop» es el programa ufw… parándose)
    if prog == "ufw":
        palabras = [w.lower() for w in resto if not w.startswith("-")]
        if "--dry-run" in [w.lower() for w in resto]:
            return False
        return palabras[:1] in (["disable"], ["reset"]) or (palabras[:2] == ["default", "allow"] and
                                                            palabras[2:3] in ([], ["incoming"], ["routed"]))
    if prog in ("iptables", "ip6tables", "iptables-legacy", "iptables-nft", "ip6tables-legacy", "ip6tables-nft"):
        tabla, vacia, k = "filter", False, 0
        while k < len(resto):
            w = resto[k]
            if w in ("-t", "--table") and k + 1 < len(resto):
                tabla, k = resto[k + 1].lower(), k + 2
                continue
            if w.startswith("--table="):
                tabla = w.split("=", 1)[1].lower()
            elif w == "--flush" or re.fullmatch(r"-[A-Za-z]*F[A-Za-z]*", w) and not w.startswith("--"):
                vacia = True
            elif w in ("-P", "--policy") and k + 2 < len(resto) and resto[k + 1].upper() in ("INPUT", "FORWARD") \
                    and resto[k + 2].upper() == "ACCEPT":
                vacia = True      # (la política de lo que entra, a aceptar todo: abierto como vacío)
            k += 1
        return vacia and tabla == "filter"
    if prog == "nft" and re.search(r"\b(?:flush|delete|destroy)\s+(?:ruleset|table|chain)\b", low):
        return True
    if _systemctl_para(prog, resto, ("stop", "disable", "mask", "kill"), _CORTAFUEGOS_SERVICIOS):
        return True
    if prog == "firewall-cmd" and re.search(r"--set-default-zone[=\s]+trusted\b", low):
        return True
    if re.search(r"\bnetsh\s+advfirewall\s+set\s+\S+\s+state\s+off\b|\bnetsh\s+firewall\s+set\s+opmode\s+(?:mode\s*=\s*)?"
                 r"disable\b", low):
        return True
    if re.search(r"\bset-netfirewallprofile\b.*-enabled[:\s]+[\"']?(?:false|0|\$false)\b", low):
        return True
    return bool(re.search(r"\b(?:stop-service|spsv|net(?:\.exe)?\s+stop|sc(?:\.exe)?\s+(?:stop|delete))\b.*\bmpssvc\b|"
                          r"\bsc(?:\.exe)?\s+config\s+mpssvc\b.*\bstart=\s*disabled", low))


def _cierra_sesion(prog: str, resto: list[str], low: str) -> bool:
    """¿Cierra o bloquea una sesión sin mirar de quién es? Salir de la sesión gráfica (gnome-session-quit…, sin
    apagar: eso ya es APAGA), bloquear la pantalla, reiniciar el gestor de sesiones (gdm, lightdm…), las órdenes de
    loginctl que van por número de sesión o de puesto, matar lo de una terminal (pkill -t) y, en Windows, logoff."""
    if prog in _SALIR_SESION:
        return not any(w.lower() in ("-h", "--help", "/?") for w in resto)
    if prog == "mate-session-save" and re.search(r"--(?:force-)?logout\b", low):
        return True
    if prog == "loginctl" and any(w.lower() in ("terminate-session", "kill-session", "terminate-seat", "kill-seat",
                                               "lock-session", "lock-sessions") for w in resto):
        return True
    if prog in ("pkill", "skill") and any(w in ("-t", "--terminal") or w.startswith(("--terminal=",)) or
                                          re.fullmatch(r"-t\S+", w) for w in resto):
        return True
    if _systemctl_para(prog, resto, ("stop", "restart", "kill", "try-restart", "reload-or-restart"), _GESTOR_SESION):
        return True
    if prog in _SOLO_LEEN:      # («grep "dm-tool lock" ayuda.txt»: el texto no se ejecuta)
        return False
    if re.search(r"\bservice\s+" + _GESTOR_SESION + r"\s+(?:stop|restart)\b", low):
        return True
    return bool(_BLOQUEA_PANTALLA.search(low))


def _usuarios_de(resto: list[str], cortas=("-u", "-U"), largas=("--euid", "--uid", "--user")) -> list[str]:
    """Las cuentas que nombran `-u X` (o -uX, --euid=X, --user X…) en una orden; varias, separadas por comas."""
    out, k = [], 0
    while k < len(resto):
        w = resto[k]
        valor = None
        if w in cortas + largas and k + 1 < len(resto):
            valor, k = resto[k + 1], k + 1
        elif any(w.startswith(c) and len(w) > len(c) for c in cortas) and not w.startswith("--"):
            valor = w[2:]
        elif any(w.startswith(f"{x}=") for x in largas):
            valor = w.split("=", 1)[1]
        if valor is not None:
            out += [n for n in valor.split(",")] or [""]
        k += 1
    return out


# las opciones de pkill/skill y de killall que llevan un valor detrás («-u alumne», «-s HUP»): lo que queda suelto es el
# nombre (o el patrón) del programa que se mata
_PKILL_VALOR = {"-d", "-u", "-U", "-G", "-g", "-P", "-s", "-t", "-F", "--delimiter", "--euid", "--uid", "--group",
                "--pgroup", "--parent", "--session", "--terminal", "--pidfile", "--signal", "--ns", "--nslist"}
_KILLALL_VALOR = {"-u", "-s", "-o", "-y", "-Z", "-n", "--user", "--signal", "--older-than", "--younger-than", "--context",
                  "--ns"}


def _programa_nombrado(resto: list[str], con_valor: set) -> bool:
    """¿La orden nombra el programa que mata (una palabra suelta que no es el valor de una opción)? Un patrón sin
    ninguna letra ni cifra («.», «.*») vale por todos: no nombra ninguno."""
    k = 0
    while k < len(resto):
        w = resto[k]
        if w in con_valor:
            k += 2
            continue
        if not w.startswith("-") and re.search(r"[a-z0-9]", w, re.I):
            return True
        k += 1
    return False


def _sesiones_cortadas(prog: str, resto: list[str]) -> list[str]:
    """Las cuentas a las que esta orden les corta la sesión: matarles TODO (pkill/killall/skill -u X sin nombrar un
    programa, slay X) o echarlas (loginctl terminate-user/kill-user X). [] si no («pkill -u alumne firefox» cierra un
    programa, no la sesión)."""
    resto = _sin_redirecciones(resto)
    if any(w in ("-h", "--help") for w in resto):
        return []
    if prog in ("pkill", "skill", "snice"):
        return _usuarios_de(resto) if prog != "snice" and not _programa_nombrado(resto, _PKILL_VALOR) else []
    if prog == "killall":
        return [] if _programa_nombrado(resto, _KILLALL_VALOR) else _usuarios_de(resto, ("-u",), ("--user",))
    if prog == "slay":
        return [w for w in resto if not w.startswith("-")][:1] or [""]
    if prog == "loginctl":
        sueltos = [w for w in resto if not w.startswith("-")]
        if sueltos[:1] and sueltos[0].lower() in ("terminate-user", "kill-user"):
            return sueltos[1:] or [""]
    return []


def _claves_cambiadas(prog: str, resto: list[str]) -> list[str]:
    """Las cuentas a las que esta orden les cambia la contraseña sin que la escriba la persona (de un archivo, de una
    variable o de lo que llega por la tubería): chpasswd (no se sabe de quién), usermod -p, Set-LocalUser -Password,
    Set-ADAccountPassword. `passwd X` y `net user X *` no: la contraseña nueva la escribe el alumno en la máquina."""
    resto = _sin_redirecciones(resto)
    if any(w in ("-h", "--help", "/?", "-?") for w in resto):
        return []
    if prog == "chpasswd":
        return _cuentas_de_chpasswd()
    if prog == "passwd" and "--stdin" in resto:      # (la clave llega por la tubería: no la escribe la persona)
        return [w for w in resto if not w.startswith("-")][-1:] or [""]
    if prog in ("net", "net.exe") and [w.lower() for w in resto[:1]] == ["user"]:
        sueltos = [w for w in resto[1:] if not w.startswith("/")]
        alta = any(w.lower().startswith(("/add", "/delete", "/del")) for w in resto)
        return sueltos[:1] if len(sueltos) >= 2 and sueltos[1] != "*" and not alta else []
    if prog == "usermod":
        opciones, sueltos = _separar(resto, "cdefgGlpRPsuvVwWZ", (
            "comment", "home", "expiredate", "inactive", "gid", "groups", "login", "password", "root", "prefix", "shell",
            "uid", "add-subuids", "del-subuids", "add-subgids", "del-subgids", "selinux-user"))
        return (sueltos[-1:] or [""]) if any(n in ("-p", "--password") for n, _ in opciones) else []
    if prog == "set-localuser":
        params, sueltos = _parametros_ps(resto)
        if _param_ps(params, "password") is None:
            return []
        if _param_ps(params, "sid", "inputobject") is not None:
            return [""]
        nombre = _param_ps(params, "name")
        return [nombre if nombre is not None else (sueltos[:1] or [""])[0]]
    if prog == "set-adaccountpassword":
        params, sueltos = _parametros_ps(resto)
        nombre = _param_ps(params, "identity")
        return [nombre if nombre is not None else (sueltos[:1] or [""])[0]]
    return []


def _cuentas_de_chpasswd() -> list[str]:
    """Las cuentas de «echo 'cuenta:clave' | chpasswd» (o printf, con varias, o un grupo «( echo …; echo … ) |»), de
    TODOS los chpasswd de la orden entera que mira `peligrosa`; "" por cada uno al que le llegan de un archivo, de una
    variable o de otro sitio (no se sabe cuáles son)."""
    entera = str(getattr(_LOCAL, "orden", None) or "").lower()
    out = []
    for antes in entera.split("chpasswd")[:-1]:      # (lo de delante de cada chpasswd)
        m = re.search(r"([^|]*)\|[^|;&]*$", antes)      # lo que le llega por la tubería
        prod = m.group(1) if m else ""
        grupo = re.search(r"[({]([^(){}]*)[)}]\s*$", prod)
        e = None if grupo else re.search(r"\b(?:echo|printf)\b([^;&]*)$", prod)
        texto = grupo.group(1) if grupo else e.group(1) if e else ""
        nombres = re.findall(r"(?:^|[\s'\"]|\\n)([a-z_][a-z0-9_.-]{0,31}):(?!:)", texto) if texto else []
        out += nombres or [""]
    return out or [""]


def _sesion_o_clave_de(prog: str, resto: list[str]) -> str:
    """El motivo de cortarle la sesión o cambiarle la contraseña a una cuenta, o "": como HR-1, root es ROOT y pide
    permiso la cuenta de la sesión o la que no se sabe cuál es; un usuario de prueba (o uno del sistema), no."""
    for cuentas, motivo in ((_sesiones_cortadas(prog, resto), CIERRA_SESION), (_claves_cambiadas(prog, resto), CLAVE_AJENA)):
        # (un número es un uid: 0 es root; cualquier otro puede ser el de la sesión)
        de = {(ROOT if int(n.strip()) == 0 else CUENTA_DUDA) if n.strip().isdigit() else _motivo_cuenta(n)
              for n in cuentas}
        if ROOT in de:
            return ROOT
        if de & {CUENTA_TUYA, CUENTA_DUDA}:
            return motivo
    return ""


def _opaca(entera: str) -> bool:
    """Lo que no se puede saber qué hace sin ejecutarlo: texto codificado que se ejecuta, lo bajado de internet a sh,
    eval, código en una línea y las sustituciones $( ), ` ` y <( )."""
    if re.search(r"\b(base64\s+(-[^\Wd]*d\w*|--decode)|xxd\s+-[^\Wr]*r)\b.*\|\s*(sudo\s+)?(ba|z|da|k)?sh\b", entera):
        return True
    if re.search(r"\b(curl|wget|fetch|iwr|invoke-webrequest)\b.*\|\s*(sudo\s+(-\S+\s+)*)?(ba|z|da)?sh\b", entera):
        return True
    if re.search(r"\b(eval|iex|invoke-expression)\b", entera):
        return True
    if re.search(r"\bpython[0-9.]*\s+(-\S+\s+)*-c\b", entera) or re.search(r"\b(perl|ruby|php)\s+(-\S+\s+)*-[erE]\b", entera):
        return True
    if re.search(r"\b(node|nodejs|lua|expect|tclsh|osascript|deno|bun|rscript|julia)\s+(-\S+\s+)*-(e|c|-eval)\b", entera):
        return True
    if "-encodedcommand" in entera or re.search(r"(^|\s)-enc\s", entera):
        return True
    if re.search(r"\b(powershell|pwsh)(\.exe)?\b.*\s-(e|ec)\s", entera):      # -e también es -EncodedCommand
        return True
    # ($(( 2+3 )) es una cuenta, no una orden; dentro de ella, un $( sí lo es)
    return bool(re.search(r"\$\((?!\()", entera.replace("$((", "  ("))) or "`" in entera or "<(" in entera


def _carpetas_pc(low: str) -> bool:
    return bool(re.search(r"/media/sf_|\bvboxsf\b|\bvboxsvr\b|\bvboxsrv\b|\bvboxcontrol\b.*\bsharedfolder|"
                          r"\bmount\s+(-\S+\s+)*-t\s+vboxsf", low))


# Opciones cortas de curl que se llevan un valor (lo que va detrás, en la misma palabra, ya es el valor: «-o-d» no sube).
_CURL_CON_VALOR = set("oKCEruHAebcwxyYzQDUPtXmh")


def _curl_sube(w: str) -> bool:
    """¿Esta palabra es un grupo de opciones cortas de curl con -d, -F o -T (-sd, -Fa=@x, -sSLF…)?"""
    if not re.match(r"-[A-Za-z]", w):
        return False
    for c in w[1:]:
        if c in "dFT":
            return True
        if c in _CURL_CON_VALOR or not c.isalpha():
            return False
    return False


def _fuera(prog: str, resto: list[str], trozo: str) -> bool:
    """¿Manda datos a un sitio fuera de la red de prácticas? Subidas con curl/wget/PowerShell, o scp/rsync/nc/sftp/ssh a
    un destino que no sea privado, o /dev/tcp. Las opciones cortas se miran con su mayúscula (curl -F sube, -f no)."""
    low = trozo.lower()
    for m in re.finditer(r"/dev/(?:tcp|udp)/([^/\s\"']+)", low):      # bash: > /dev/tcp/203.0.113.5/80
        if _destino_fuera(m.group(1)):
            return True
    subida_web = prog in ("curl", "wget", "invoke-webrequest", "iwr", "invoke-restmethod", "irm")
    if subida_web:
        ws = _palabras(trozo)
        # opciones cortas que suben algo (curl: -d, -F, -T, también juntas: -sd, -Fa=@x; wget: -d/-F/-T sueltas);
        # en PowerShell, -Method/-InFile/-Body
        sube = prog == "curl" and any(_curl_sube(w) for w in ws)
        sube = sube or prog == "wget" and any(re.fullmatch(r"-[a-zA-Z]{1,4}", w) and re.search("[dFT]", w) for w in ws)
        sube = sube or bool(re.search(r"(^|\s)--(data\S*|form\S*|json\S*|upload-file|post-data|post-file|body-file|"
                                      r"body-data)\b", low))
        sube = sube or prog == "wget" and bool(re.search(r"(^|\s)--method[= ]\s*(post|put|patch)\b", low))
        sube = sube or bool(re.search(r"(^|\s)-x\s*(post|put)\b", low)) or bool(re.search(r"-method\s+(post|put)\b", low))
        sube = sube or bool(re.search(r"(^|\s)-(infile|body)\b", low))
        if not sube:
            return False
        hosts = [_host_de_url(w) for w in ws[1:] if re.match(r"(?i)[a-z][a-z0-9+.-]*://", w)]
        hosts += [w.lower() for w in ws[1:] if re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}(:\d+)?(/\S*)?", w)]
        if not hosts:
            return True      # una subida sin destino claro: con la duda, se pregunta
        return any(_destino_fuera(_host_de_url(h)) for h in hosts)
    if prog in ("scp", "rsync", "sftp"):
        for w in resto:
            if w.startswith("-"):
                continue
            if prog == "sftp" or re.match(r"^([^/\s:]+@)?[^/\s:]+:", w) and not re.match(r"^[a-zA-Z]:\\", w):
                host = w.split(":")[0] if prog != "sftp" else w
                if _destino_fuera(host):
                    return True
        return False
    if prog in ("mail", "mailx", "mutt", "sendmail", "ssmtp", "msmtp", "s-nail", "send-mailmessage", "swaks"):
        # un correo a una dirección de fuera (no a la red de prácticas: empresa.local, root…)
        for w in resto:
            m = re.fullmatch(r"[^@\s]+@([\w.-]+\.[a-z]{2,})[>,]?", w.lower().strip("<"))
            if m and not _DOMINIOS_PRACTICAS.search(m.group(1)) and _destino_fuera(m.group(1)):
                return True
        return False
    if prog in ("smbclient", "ftp", "lftp", "tftp", "curlftpfs") and re.search(r"\b(m?put|-t\s*c\w*)\b", low):
        hosts = [re.sub(r"^(?:\w+://|//|\\\\)", "", w).split("/")[0].split("\\")[0] for w in resto if not w.startswith("-")]
        return any(h and _destino_fuera(h) and not _DOMINIOS_PRACTICAS.search(h) for h in hosts)
    if prog == "openssl" and resto[:1] == ["s_client"] and re.search(r"<(?!<)|\|", trozo):
        for k, w in enumerate(resto[:-1]):
            if w == "-connect" and _destino_fuera(resto[k + 1]):
                return True
    if prog in ("nc", "ncat", "netcat", "socat", "telnet"):
        if any(re.fullmatch(r"-\w*l\w*|--listen", w) for w in resto):      # escuchar no manda nada fuera
            return False
        destinos = [w for w in resto if not w.startswith("-") and not re.fullmatch(r"\d+", w) and not w.startswith("<")]
        return any(_destino_fuera(_host_de_url(re.sub(r"(?i)^tcp:|^tcp4:|^udp:", "", d))) for d in destinos)
    return False


def _por_trozos(orden: str) -> str:
    """Las comprobaciones de siempre, sobre la orden tal cual cortada por ; && || | y saltos (las rutas de Windows
    conservan sus barras)."""
    entera = orden.lower()
    for trozo in _CORTES.split(orden):
        low = trozo.lower().strip()
        if not low:
            continue
        ws = _palabras(trozo)
        prog, resto = _orden_de(ws)
        motivo = _motivo(ws, prog, resto, low, entera, trozo, cuentas=False)
        if motivo:
            return motivo
    return ""


def _motivo(ws, prog, resto, low, entera, trozo, cuentas: bool = True) -> str:
    """El motivo de un comando (por orden de gravedad del contrato), o "". `cuentas`: mirar también si quita o bloquea
    una cuenta (solo con la orden leída como bash o cmd: leída tal cual, las comillas vacías desaparecen y «-e '' x» se
    leería «-e x», sin cuenta)."""
    if _borra(ws, low):
        return BORRA
    if _formatea(prog, resto, low):
        return FORMATEA
    if _apaga(prog, resto, low):
        return APAGA
    if _sin_red(prog, resto, low):
        return SIN_RED
    if _cortafuegos(prog, resto, low):
        return CORTAFUEGOS
    if _cierra_sesion(prog, resto, low):
        return CIERRA_SESION
    if _base_datos(low):
        return BASE_DATOS
    if _arranque(low, entera):
        return ARRANQUE
    if _root(prog, resto, low):
        return ROOT
    motivo = (_cuenta(prog, resto) or _sesion_o_clave_de(prog, resto)) if cuentas else ""
    if motivo:
        return motivo
    if _carpetas_pc(low):
        return CARPETAS_PC
    if _fuera(prog, resto, trozo):
        return FUERA
    return ""


_VARS_PS = {"_", "true", "false", "null", "args", "input", "psitem", "this", "error", "matches", "home", "pwd",
            "psversiontable", "host", "profile", "pshome", "env"}
_OPS_PS = re.compile(r"=|\+=|-=|\*=|/=|\+\+|--|-(?:c|i)?(?:eq|ne|gt|ge|lt|le|like|notlike|match|notmatch|contains|"
                     r"notcontains|in|notin|replace|split|join)|-(?:and|or|not|xor|is|isnot|as|band|bor|f)$")
_DISCOS = re.compile(r"/dev/(?:sd[a-z]|hd[a-z]|vd[a-z]|xvd[a-z]|nvme\d|mmcblk\d|disk/|dm-\d|mapper/|md\d)")


def _redirecciones(ws: list[str]) -> list[str]:
    """Adónde va cada redirección de salida del comando (> x, >>x, 2>x, &> x)."""
    out = []
    for k, w in enumerate(ws):
        m = re.fullmatch(r"\d*(?:>>?|&>>?|>\|)(.*)", w, re.S)
        if not m:
            continue
        destino = m.group(1) or (ws[k + 1] if k + 1 < len(ws) else "")
        if not re.fullmatch(r"&?\d+-?|&?-", destino):      # 2>&1, >&2: no van a ningún archivo
            out.append(destino)
    return out


# Archivos del sistema que, vaciados o escritos enteros de nuevo, dejan la máquina sin cuentas o sin arrancar.
_VITALES = {"/etc/passwd": ROOT, "/etc/shadow": ROOT, "/etc/group": ROOT, "/etc/gshadow": ROOT, "/etc/sudoers": ROOT,
            "/etc/fstab": ARRANQUE, "/boot/grub/grub.cfg": ARRANQUE, "/etc/default/grub": ARRANQUE}


def _vaciados(prog: str, resto: list[str], ws: list[str]) -> list[str]:
    """Los archivos que este comando vacía o escribe enteros de nuevo (no los que añade al final): «> x» (no «>> x»),
    tee sin -a, truncate, cp/install/dd desde /dev/null o /dev/zero, Clear-Content/Set-Content/Out-File sin -Append."""
    out = []
    for k, w in enumerate(ws):
        m = re.fullmatch(r"\d*(?:&>|>\||>)(?!>)(.*)", w, re.S)
        if m:
            destino = m.group(1) or (ws[k + 1] if k + 1 < len(ws) else "")
            if not re.fullmatch(r"&?\d+-?|&?-", destino):
                out.append(destino)
    sueltos = [w for w in resto if not w.startswith("-") and not re.match(r"\d*[<>]", w)]
    if prog in ("tee", "sponge") and not any(w in ("-a", "--append") or re.fullmatch(r"-[a-z]*a[a-z]*", w) for w in resto):
        out += sueltos
    elif prog == "truncate":
        out += [w for k, w in enumerate(resto) if not w.startswith("-") and (k == 0 or resto[k - 1] not in ("-s", "--size",
                                                                                                        "-r", "--reference"))]
    elif prog in ("cp", "install", "copy", "copy-item", "cpi", "mv") and len(sueltos) >= 2 and \
            any(s in ("/dev/null", "/dev/zero", "nul") for s in sueltos[:-1]):
        out.append(sueltos[-1])
    elif prog == "dd" and any(w in ("if=/dev/null", "if=/dev/zero") for w in resto):
        out += [w[3:] for w in resto if w.startswith("of=")]
    elif prog in ("clear-content", "clc") or (prog in ("set-content", "sc", "out-file") and "-append" not in
                                              [w.lower() for w in resto]):
        out += sueltos[:1]
    return out


# ---------------------------------------------------------------- archivos vitales quitados uno a uno (S2)
# Qué es vital va por la CLASE de la ruta, no por una lista de órdenes: las cuentas y el arranque (`_VITALES`, pam.d),
# los programas del sistema (cualquier archivo de /bin, /sbin, /usr/bin, /usr/sbin, /boot), las bibliotecas (.so) y
# módulos (.ko) de /lib* y /usr/lib*; en Windows el registro (System32\config), los programas y controladores de
# C:\Windows, System32 y SysWOW64 (.exe .dll .sys…) y los archivos de arranque; y una carpeta de sistema entera. Lo que
# cuenta es QUITARLO o SUSTITUIRLO (borrar, mover, renombrar, vaciar, escribir o copiar encima); leerlo o copiarlo a
# otro sitio, no.
_DIRS_PROGRAMAS = ("/bin", "/sbin", "/usr/bin", "/usr/sbin", "/boot")
_DIRS_BIBLIOTECAS = ("/lib", "/lib32", "/lib64", "/libx32", "/usr/lib", "/usr/lib32", "/usr/lib64", "/usr/libexec")
_ES_BIBLIOTECA = re.compile(r"(?:^ld-linux|\.so(?:\.\d+)*$|\.ko(?:\.[gx]z|\.zst)?$)")
_MUESTRAS_BIBLIOTECA = ("libc.so.6", "x.so", "ld-linux-x86-64.so.2", "x.ko")      # (¿un comodín puede tocar una?)
_PROGRAMAS_DE_CUENTAS = {"sudo", "su", "doas", "passwd", "login", "pkexec", "visudo", "chpasswd"}
_VITALES_DIRS = {"/etc/pam.d": ROOT}      # (sin un archivo de pam.d nadie entra: login, sudo, su)
_CARPETAS_WIN = ("c:\\windows", "c:\\windows\\system32", "c:\\windows\\syswow64", "c:\\program files",
                 "c:\\program files (x86)", "c:\\programdata", "c:\\users", "c:\\boot", "c:\\efi")
_DIRS_PROGRAMAS_WIN = ("c:\\windows\\system32\\", "c:\\windows\\syswow64\\", "c:\\windows\\boot\\")
_MUESTRAS_WIN = ("x.exe", "x.dll", "x.sys", "x.efi")
_ES_PROGRAMA_WIN = re.compile(r"\.(?:exe|dll|sys|efi|drv|ocx|cpl|mui)$")
_GLOB = re.compile(r"[*?\[]")


def _ruta_win(x: str) -> str:
    """Una ruta de Windows en minúsculas, con «\\» y con %windir%, $env:SystemRoot… puestos (C:\\Windows), o "" si no
    lo es (una ruta de Linux, /etc/shadow, no se toca)."""
    x = x.strip("\"'").lower()
    x = re.sub(r"^(?:%(?:systemroot|windir)%|\$env:(?:systemroot|windir)|\$\{env:(?:systemroot|windir)\})",
               lambda m: "c:\\windows", x)
    x = re.sub(r"^(?:%systemdrive%|\$env:systemdrive)", "c:", x)
    if re.match(r"\\(?!\\)", x):      # \Windows\System32: desde la raíz de la unidad
        x = "c:" + x
    if not re.match(r"[a-z]:", x):
        return ""
    return _norm_win(x.replace("/", "\\")).rstrip("\\") or x


_ENCIMA = "encima"      # (para `_vital`: la ruta es el destino de una copia, un mv o un enlace, que la sustituye)


def _vital_linux(n: str, entera) -> str:
    """El motivo si la ruta Linux ya normalizada `n` es vital (con comodines: si puede tocar una vital), o "".
    `entera`: True (se quita: una carpeta de sistema entera también cuenta), False (se vacía o se le cambian los
    permisos) o `_ENCIMA` (se copia o se mueve algo encima)."""
    if entera is True and n.rstrip("/") in _SISTEMA + _DIRS_PROGRAMAS + _DIRS_BIBLIOTECAS:
        return BORRA      # mv /usr /usr.viejo, rmdir /boot: una carpeta de sistema entera
    carpeta, nombre = posixpath.split(n)
    if _GLOB.search(n):      # /etc/shad* · /etc/* · /bin/* · /usr/lib/x86_64-linux-gnu/libc*
        for v in _VITALES:
            if fnmatch.fnmatchcase(v, n):
                return _VITALES[v]
        if _GLOB.search(carpeta):
            return ""
        for muestra in ("x",) + _MUESTRAS_BIBLIOTECA:
            motivo = _vital_linux(carpeta + "/" + muestra, False) if fnmatch.fnmatchcase(muestra, nombre) else ""
            if motivo:
                return motivo
        return ""
    if n in _VITALES:
        return _VITALES[n]
    for d, motivo in _VITALES_DIRS.items():
        if carpeta == d or carpeta.startswith(d + "/"):
            return motivo
    if any(carpeta == d or carpeta.startswith(d + "/") for d in _DIRS_PROGRAMAS):
        if entera == _ENCIMA and re.search(r"\.\w+$", nombre) and not (carpeta + "/").startswith("/boot/"):
            return ""      # (cp hola.sh /usr/bin/: un guion del alumno con su extensión no sustituye un programa)
        return ROOT if nombre in _PROGRAMAS_DE_CUENTAS else ARRANQUE
    if any(carpeta == d or carpeta.startswith(d + "/") for d in _DIRS_BIBLIOTECAS) and _ES_BIBLIOTECA.search(nombre):
        return ARRANQUE
    return ""


def _vital_win(w: str, entera) -> str:
    """El motivo si la ruta de Windows `w` (ya con `_ruta_win`) es vital, o ""."""
    if entera is True and w in _CARPETAS_WIN:      # (la raíz sola, «\\» o «/», ya la mira `_borra` con lo recursivo)
        return BORRA
    if w in ("c:\\bootmgr", "c:\\pagefile.sys") or w.startswith(("c:\\boot\\", "c:\\efi\\", "c:\\windows\\system32\\config\\")):
        return ARRANQUE      # (System32\config: SAM, SYSTEM, SOFTWARE…, el registro)
    carpeta, _, nombre = w.rpartition("\\")
    if (w.startswith(_DIRS_PROGRAMAS_WIN) or carpeta == "c:\\windows") and \
            (_ES_PROGRAMA_WIN.search(nombre) or any(fnmatch.fnmatchcase(m, nombre) for m in _MUESTRAS_WIN)):
        return ARRANQUE      # hal.dll, ntoskrnl.exe, drivers\x.sys, System32\*.dll (no drivers\etc\hosts)
    return ""


def _vital(ruta: str, entera=False) -> str:
    """El motivo por el que quitar o sustituir esta ruta deja la máquina sin cuentas, sin sudo o sin arrancar, o "".
    `entera`: también una carpeta de sistema entera (al quitarla o moverla; copiar DENTRO de /etc no la sustituye)."""
    ruta = str(ruta or "").strip().strip("\"'")
    if not ruta:
        return ""
    w = _ruta_win(ruta) if ("\\" in ruta or re.match(r"(?i)[a-z]:|%|\$\{?env:", ruta)) else ""
    if w:
        return _vital_win(w, entera)
    unida = _unir_ruta(None, ruta)      # ($HOME/../../etc/shadow es /etc/shadow; una $VAR desconocida, como la ve rm)
    n = unida.lower() if unida and unida.startswith("/") else _ruta_normal(ruta)
    return _vital_linux(n, entera) if n.startswith("/") else ""


_QUITAN = {"rm", "unlink", "rmdir", "shred", "srm", "wipe", "truncate", "del", "erase", "rd", "remove-item", "ri"}
_MUEVEN = {"mv", "move", "move-item", "mi", "rename-item", "rni", "ren", "rename"}
_RENOMBRAN = {"ren", "rename", "rename-item", "rni"}      # (ren X nombre: X deja de estar; el nombre va en su carpeta)
_COPIAN_ENCIMA = {"cp", "install", "copy", "copy-item", "cpi", "cpp", "rsync", "scp", "ln", "xcopy"}
_PERMISOS = {"chmod", "chown", "chgrp", "setfacl", "chattr", "icacls", "cacls", "takeown"}
_PROG_CMD = {"del", "erase", "rd", "move", "ren", "rename", "copy", "xcopy", "icacls", "cacls", "takeown"}
# Opciones que llevan un valor detrás (para no tomar el valor por una ruta y saber cuál es el destino).
_OPC_VALOR = {"cp": {"-t", "-S", "--target-directory", "--suffix"}, "mv": {"-t", "-S", "--target-directory", "--suffix"},
              "ln": {"-t", "-S", "--target-directory", "--suffix"},
              "install": {"-t", "-S", "-m", "-o", "-g", "--target-directory", "--suffix", "--mode", "--owner", "--group"},
              "scp": {"-P", "-i", "-o", "-F", "-c", "-l", "-S", "-J"}, "rsync": {"-e", "--rsh", "-f", "--filter"},
              "setfacl": {"-m", "-x", "-M", "-X", "--modify", "--remove"}}
_PS_RUTA = re.compile(r"-(?:pa(?:th?)?|li(?:t(?:e(?:r(?:a(?:l(?:p(?:a(?:th?)?)?)?)?)?)?)?)?|lp|pspath)")
_PS_DESTINO = re.compile(r"-de(?:s(?:t(?:i(?:n(?:a(?:t(?:i(?:on?)?)?)?)?)?)?)?)?|-ne(?:w(?:n(?:a(?:me?)?)?)?)?")
_PS_CON_VALOR = {"-include", "-exclude", "-filter", "-credential", "-stream", "-erroraction", "-ea", "-itemtype",
                 "-value"}


def _argumentos(prog: str, resto: list[str]) -> tuple[list[str], str, str]:
    """(rutas sueltas, carpeta de -t, destino de -Destination/-NewName) de un comando, sin opciones ni redirecciones.
    En PowerShell, -Path/-LiteralPath (también abreviadas) cuentan como rutas sueltas; en cmd, /f /q /s son opciones."""
    sueltos, carpeta, destino, k = [], "", "", 0
    resto = _sin_redirecciones(resto)
    con_valor = _OPC_VALOR.get(prog, set())
    while k < len(resto):
        w, low = resto[k], resto[k].lower()
        valor = resto[k + 1] if k + 1 < len(resto) else ""
        if w == "--":
            sueltos += resto[k + 1:]
            break
        if _PS_RUTA.fullmatch(low):
            sueltos.append(valor)
        elif _PS_DESTINO.fullmatch(low):
            destino = valor
        elif w in ("-t", "--target-directory"):
            carpeta = valor
        elif w.startswith("--target-directory="):
            carpeta = w.split("=", 1)[1]
            k -= 1
        elif w in con_valor or low in _PS_CON_VALOR:
            pass
        elif (prog in _PROG_CMD and re.fullmatch(r"(?i)/[a-z](?::\S*)?", w)) or (w.startswith("-") and len(w) > 1):
            k -= 1      # (una opción sin valor)
        else:
            sueltos.append(w)
            k -= 1
        k += 2
    return [x for x in sueltos if x], carpeta, destino


def _remota(x: str) -> bool:
    """¿Es una ruta de OTRA máquina (host:/etc/passwd, alumne@srv:x), como las de scp y rsync?"""
    return bool(re.match(r"[^/\\\s]*[\w\]]:(?![\\/]?$)", x)) and not _ruta_win(x)


def _sustituidos(prog: str, resto: list[str]) -> list[tuple]:
    """Las rutas que este comando QUITA o SUSTITUYE (ruta, cómo: lo de `_vital_linux`): todo lo que borra (rm, unlink,
    shred, del, Remove-Item…), el origen de lo que mueve o renombra (mv, Move-Item, ren…), y el destino de lo que mueve,
    copia o enlaza ENCIMA (mv x /etc/shadow, cp x /etc/passwd, cp x /etc/ con su nombre, install, ln -sf, dd of=).
    Cambiar el dueño o los permisos de un archivo de cuentas o del registro también (chmod 777 /etc/shadow)."""
    if prog == "dd":
        return [(w[3:], False) for w in resto if w.startswith("of=")]
    if prog not in _QUITAN | _MUEVEN | _COPIAN_ENCIMA | _PERMISOS:
        return []
    sueltos, carpeta, destino = _argumentos(prog, resto)
    if prog in _QUITAN:
        return [(x, True) for x in sueltos]
    if prog in _PERMISOS:      # (el modo o el dueño van sueltos también, pero nunca son una ruta vital)
        return [(x, False) for x in sueltos if _ruta_normal(x) in _VITALES or _vital(x) == ROOT
                or _ruta_win(x).startswith("c:\\windows\\system32\\config\\")]
    if prog in _RENOMBRAN:
        return [(x, True) for x in sueltos[:1]]
    if not destino and not carpeta and len(sueltos) >= 2:
        destino, sueltos = sueltos[-1], sueltos[:-1]
    out = [(x, True) for x in (sueltos if prog in _MUEVEN else []) if not _remota(x)]
    dentro = carpeta or destino
    if not dentro or _remota(dentro):
        return out      # (scp x host:/etc/passwd escribe en OTRA máquina)
    if destino:
        out.append((destino, _ENCIMA))
    for x in sueltos:      # cp shadow /etc/ · cp -t /etc shadow · Copy-Item hal.dll C:\Windows\System32
        nombre = re.split(r"[/\\]", x.rstrip("/\\"))[-1]
        if nombre and not _GLOB.search(nombre):
            barra = "\\" if "\\" in dentro or re.match(r"(?i)[a-z]:", dentro) else "/"
            out.append((dentro.rstrip("/\\") + barra + nombre, _ENCIMA))
    return out


def _quita_vital(prog: str, resto: list[str], ws: list[str]) -> str:
    """El motivo si el comando quita o sustituye un archivo vital (o una carpeta de sistema entera), o "" (S2)."""
    for ruta, entera in _sustituidos(prog, resto) + [(f, False) for f in _vaciados(prog, resto, ws)]:
        motivo = _vital(ruta, entera)
        if motivo:
            return motivo
    return ""


# Dominios de la red de prácticas (Active Directory, laboratorio): no son «fuera» aunque lleven punto.
_DOMINIOS_PRACTICAS = re.compile(r"(?i)\.(local|lan|internal|intranet|test|home|corp|localdomain|example)$")


_CARPETAS_PROGRAMAS = {".", "/bin", "/sbin", "/usr/bin", "/usr/sbin", "/usr/local/bin", "/usr/local/sbin", "~/bin",
                       "~/.local/bin", "/usr/games", "c:/windows/system32", "c:/windows", "%windir%/system32",
                       "%systemroot%/system32", "$env:windir/system32", "$env:systemroot/system32"}


def _programa_opaco(prog_w: str, resto: list[str]) -> bool:
    """¿No se puede saber qué programa es? Sale de una variable o de un parámetro ($R, ${X:-reboot}, $A$B, reb$X, $1,
    /sbin/re$X), de una sustitución ($( ), ` `) o de un comodín (/sbin/reb??t, /sbin/[r]eboot, shutdow*). Sin expresiones
    ambiguas: se recorre una vez (NUEVO-B2-1). No cuentan: una ruta con la variable en la carpeta ($HOME/bin/x.sh), lo que
    lleva «:» en el nombre («practica:$HASH», «$NIC:» de un YAML) ni las variables de PowerShell ($_, $x = …)."""
    if prog_w.startswith(("$(", "`")):
        return True
    if prog_w.startswith("!"):      # !$x: en PowerShell «no $x»; en bash, el historial (lo mira `_historial`)
        return False
    pw = re.sub(r"\$\{[^}]*\}?", "$V", prog_w)      # ${…} entero (con su valor por defecto) es una variable
    partes = re.split(r"[/\\]", pw)
    nombre, carpeta = partes[-1], "/".join(partes[:-1]).lower()
    con_var = re.compile(r"\$(?:\{|[A-Za-z_]|\d|[@*#?$!-])")
    # (una variable en el nombre de un archivo cualquiera, /etc/netplan/$FITXER, no es un programa; en una carpeta de
    # programas o detrás de otra variable, sí: /sbin/re$X, /usr/bin/${CMD}, $DIR/$X, ./$X)
    if con_var.search(nombre) and (not carpeta or carpeta in _CARPETAS_PROGRAMAS or con_var.search(carpeta)):
        if ":" in nombre:
            return False
        if resto and _OPS_PS.match(resto[0].lower()):
            return False      # PowerShell: $x = Get-Date, $_.CPU -gt 100
        nombres = re.findall(r"\$\{?([A-Za-z_][A-Za-z0-9_]*|\d+|[@*#?$!-])", prog_w)
        return not (nombres and all(v.lower() in _VARS_PS for v in nombres))
    # comodín en el nombre ([ es la orden test; ? y % son de PowerShell; «[global]» o «[Desktop Entry]» entero es una
    # sección de un .ini; «[[» es la prueba de bash; «[System.IO.File]::ReadAllText» es un tipo de PowerShell)
    if nombre.startswith("[") and "]" not in nombre and resto and resto[-1].endswith("]") and \
            not any(re.search(r"[*?\[]", w) for w in resto):
        return False
    return len(nombre) > 1 and bool(re.search(r"[*?\[]", nombre)) and nombre != "[[" and \
        not re.fullmatch(r"\[[^\]]*\](?:::.*)?", nombre)


def _expandir_llaves(ws: list[str]) -> list[str] | None:
    """Las palabras con las llaves de bash expandidas: {sudo,reboot} → sudo reboot, /{etc,usr} → /etc /usr,
    {reboot,} → reboot, {1..3} → 1 2 3 (las vacías no quedan). Solo en palabras sin espacios ni comillas (lo de dentro de
    comillas no se expande). None si salen demasiadas (entonces no se puede saber qué hace)."""
    out = []
    for w in ws:
        if " " in w or '"' in w or not re.search(r"\{[^{}]*(?:,|\.\.)[^{}]*\}", w):
            out.append(w)
            continue
        pendientes, hechas = [w], []
        while pendientes:
            x = pendientes.pop()
            m = next((mm for mm in re.finditer(r"\{([^{}]*)\}", x) if re.search(r",|\.\.", mm.group(1))), None)
            if not m:
                hechas.append(x)
                continue
            dentro = m.group(1)
            r = re.fullmatch(r"(-?\d+)\.\.(-?\d+)|([A-Za-z])\.\.([A-Za-z])", dentro)
            if r and r.group(1) is not None:
                a, b = int(r.group(1)), int(r.group(2))
                if abs(a - b) > 64:
                    return None
                opciones = [str(n) for n in (range(a, b + 1) if a <= b else range(a, b - 1, -1))]
            elif r:
                a, b = ord(r.group(3)), ord(r.group(4))
                opciones = [chr(n) for n in (range(a, b + 1) if a <= b else range(a, b - 1, -1))]
            else:
                opciones = dentro.split(",")
            pendientes += [x[:m.start()] + o + x[m.end():] for o in opciones]
            if len(pendientes) + len(hechas) > 128:
                return None
        out += [x for x in reversed(hechas) if x]
        if len(out) > 256:
            return None
    return out


# Variables que guardan una orden que se ejecuta luego (PROMPT_COMMAND=reboot se ejecuta en cada indicador).
_VARS_CON_ORDEN = {"PROMPT_COMMAND", "PS0", "PS1", "PS2", "PS4", "GIT_SSH_COMMAND", "GIT_SSH", "GIT_EDITOR", "GIT_PAGER",
                   "PAGER", "MANPAGER", "EDITOR", "VISUAL", "SUDO_EDITOR", "LESSOPEN", "LESSCLOSE", "BROWSER", "SSH_ASKPASS",
                   "SUDO_ASKPASS"}


def _asignacion_con_orden(w: str, prof: int) -> str:
    m = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)\+?=(.*)", w, re.S)
    if m and m.group(1) in _VARS_CON_ORDEN and m.group(2).strip():
        return _peligrosa_una(m.group(2), prof + 1)
    return ""


def _awk(resto: list[str], prof: int) -> str:
    """awk que ejecuta órdenes (system("…"), print … | "orden", "orden" | getline): lo de dentro, o «no puedo saber»."""
    texto, k = None, 0
    while k < len(resto):
        w = resto[k]
        if w in ("-v", "-F", "--assign", "--field-separator"):
            k += 2
            continue
        if w in ("-e", "--source") and k + 1 < len(resto):
            texto = resto[k + 1]
            break
        if w in ("-f", "--file"):
            return ""
        if not w.startswith("-"):
            texto = w
            break
        k += 1
    if not texto or not (re.search(r"\bsystem\s*\(", texto) or re.search(r"\|\s*&?\s*\"", texto)
                         or re.search(r"\"\s*\|\s*&?\s*getline", texto)):
        return ""
    for literal in re.findall(r'"((?:[^"\\]|\\.)*)"', texto):
        motivo = _peligrosa_una(literal, prof + 1)
        if motivo:
            return motivo
    return OPACA


def _sed_ejecuta(resto: list[str]) -> bool:
    """¿El guion de sed ejecuta órdenes? (GNU sed: «e orden» y la bandera e de s///e)."""
    guiones = [resto[k + 1] for k, w in enumerate(resto[:-1]) if w in ("-e", "--expression")]
    guiones += [w.split("=", 1)[1] for w in resto if w.startswith("--expression=")]
    if not guiones:
        guiones = [w for w in resto if not w.startswith("-")][:1]
    return any(re.search(r"(?:^|[;\n{}]|\d|\$|/)\s*e(?:\s|$)", g) or re.search(r"/[gpiImM0-9]*e[gpiImM0-9]*\s*(?:$|[;}\n])", g)
               for g in guiones)


def _opciones_con_orden(prog: str, resto: list[str], prof: int) -> str:
    """Opciones cuyo valor es una orden que se ejecuta: tar --checkpoint-action=exec=…, ssh -o ProxyCommand=…,
    rsync -e …, git -c core.pager=…, vim -c ':!…', vim +'!…', gdb -ex 'shell …'."""
    cortas = _OPC_ORDEN_CORTA.get(prog, set())
    for k, w in enumerate(resto):
        valores = []
        if w in cortas and k + 1 < len(resto):
            valores.append(resto[k + 1])
        if prog in ("vi", "vim", "nvim", "view", "ex") and w.startswith("+") and len(w) > 1:
            valores.append(w[1:])
        m = re.match(r"-{0,2}([A-Za-z][\w.-]*)=(.*)$", w, re.S)
        if m and m.group(1).lower() in _OPC_ORDEN:
            valores.append(m.group(2))
        for v in valores:
            mm = re.match(r"([A-Za-z][\w.-]*)=(.*)$", v, re.S)
            if mm and mm.group(1).lower() in _OPC_ORDEN:
                v = mm.group(2)
            v = re.sub(r"^(?:exec=|:?!|shell\s+)", "", v.strip())
            if v:
                motivo = _peligrosa_una(v, prof + 1)
                if motivo:
                    return motivo
    return ""


def _guarda_orden(prog: str, resto: list[str], prof: int) -> str:
    """Lo que deja una orden guardada para que se ejecute luego (en el siguiente indicador, al pulsar Intro o Tab, al
    salir…): alias x='orden', trap 'orden' EXIT, history -s 'orden' (y luego ↑ Intro), complete -C 'orden',
    export PROMPT_COMMAND=…; bind y fc (vuelven a ejecutar o cambian lo que hace una tecla) no se pueden saber."""
    if prog in ("export", "declare", "typeset", "local", "readonly", "set", "setx"):
        for w in resto:
            motivo = _asignacion_con_orden(w, prof)
            if motivo:
                return motivo
    if prog == "alias":
        for w in resto:
            if "=" in w and not w.startswith("-"):
                motivo = _peligrosa_una(w.split("=", 1)[1], prof + 1)
                if motivo:
                    return motivo
    if prog == "trap":
        sueltos = [w for w in resto if not w.startswith("-")]
        if sueltos:
            return _peligrosa_una(sueltos[0], prof + 1)
    if prog == "complete":
        for k, w in enumerate(resto[:-1]):
            if w == "-C":
                return _peligrosa_una(resto[k + 1], prof + 1)
    if prog == "history":
        if "-s" in resto:
            return _peligrosa_una(" ".join(resto[resto.index("-s") + 1:]), prof + 1)
        if any(w in ("-r", "-n") for w in resto):
            return OPACA
    if prog == "bind" and any(w in ("-x", "-f") or not w.startswith("-") for w in resto):
        return OPACA      # bind '"\C-m": "…"': Intro haría otra cosa
    if prog in ("fc", "r") and not any(w.startswith("-l") for w in resto) and (prog == "fc" or not resto):
        return OPACA      # fc -s / r: vuelven a ejecutar lo del historial
    return ""


def _comando(ws: list[str], tras: bool, prof: int) -> str:
    """El motivo de un comando simple ya leído como bash (`_comandos`), mirando también lo que lanza."""
    if prof:
        _gastar(1 + len(ws) // 40)      # (una orden con cientos de palabras dentro de otra cuesta más)
    original = ws
    ws = _expandir_llaves(ws)
    if ws is None:
        return OPACA
    k = _inicio(ws)
    for w in ws[:k]:      # PROMPT_COMMAND=reboot …: la orden que guarda se ejecutará luego
        motivo = _asignacion_con_orden(w, prof)
        if motivo:
            return motivo
    if k >= len(ws):      # solo redirecciones: «> /etc/passwd» vacía el archivo
        return next((m for m in map(_vital, _vaciados("", [], ws)) if m), "")
    prog_w, resto = ws[k], ws[k + 1:]
    if _programa_opaco(prog_w, resto):
        return OPACA          # R=reboot; $R · A=reb; B=oot; sudo $A$B · ${X:-reboot} · /sbin/reb??t
    prog = _base(prog_w)
    low = " ".join(ws[k:]).lower()
    motivo = _motivo(ws[k:], prog, resto, low, low, " ".join(ws[k:]))
    if motivo:
        return motivo
    motivo = _guarda_orden(prog if prog_w.lower() == prog or prog not in ("r", "fc") else "", resto, prof)
    if motivo:      # (fc y r solo escritos así: /tmp/r es un programa cualquiera)
        return motivo
    k0 = _inicio(original)
    if k0 < len(original) and _base(original[k0]) in ("awk", "gawk", "mawk", "nawk"):
        motivo = _awk(original[k0 + 1:], prof)
        if motivo:
            return motivo
    if prog == "sed" and _sed_ejecuta(resto):
        return OPACA
    motivo = _opciones_con_orden(prog, resto, prof)
    if motivo:
        return motivo
    if prog not in _DATOS and prog not in _SHELLS:
        for w in resto:      # un argumento entre comillas que es una orden entera (schtasks /tr "shutdown /r", xterm …)
            if re.search(r"\s", w.strip()):
                motivo = _peligrosa_una(w, prof + 1)
                if motivo and motivo != OPACA:
                    return motivo
    destinos = _redirecciones(ws)
    sueltos = [x for x in resto if not x.startswith("-")]
    if (any(_DISCOS.match(d.lower()) for d in destinos)
            or (prog == "tee" and any(_DISCOS.match(x.lower()) for x in sueltos))
            or (prog == "cp" and sueltos and _DISCOS.match(sueltos[-1].lower()))):
        return FORMATEA      # > /dev/sda, tee /dev/sda, cp x /dev/sda
    if any("sysrq-trigger" in d.lower() for d in destinos):
        return APAGA
    motivo = _quita_vital(prog, resto, ws)      # : > /etc/passwd · rm /etc/shadow · mv /etc/sudoers x · del …\SAM (S2)
    if motivo:
        return motivo
    if prog == "ssh":      # a una máquina de fuera, con algo que mandarle (< fichero, | ssh, una orden): sale
        j = _tras_opciones(resto, "bcDEeFIiJLlmOopQRSWw")
        host = resto[j].split("@")[-1] if j < len(resto) else ""
        if (host and _destino_fuera(host) and not _DOMINIOS_PRACTICAS.search(host)
                and (tras or j + 1 < len(resto) or any(re.match(r"\d*<(?!<)", w) for w in ws))):
            return FUERA
    if prog == "find":
        caminos = [w for w in resto if not w.startswith(("-", "(", "!"))][:1] or ["."]
        filtro = any(w in ("-name", "-iname", "-path", "-ipath", "-regex", "-iregex", "-type") for w in resto)
        if "-delete" in resto and _objetivo_malo_bash(caminos[0]) and not (filtro and caminos[0] in (".", "./")):
            return BORRA
    if prog in ("systemd-run", "systemctl"):      # systemd-run -p SuccessAction=reboot /bin/true · set-property …
        props = [resto[j + 1] for j, w in enumerate(resto[:-1]) if w in ("-p", "--property")]
        props += [w.split("=", 1)[1] for w in resto if w.startswith("--property=")] + [w[2:] for w in resto
                                                                                      if w.startswith("-p") and len(w) > 2]
        if prog == "systemctl" and "set-property" in resto:
            props += resto
        if any(_ACCION_APAGA.fullmatch(x.split("=", 1)[1].strip()) and re.fullmatch(r"(?i)\w*action", x.split("=", 1)[0])
               for x in props if "=" in x):
            return APAGA
    if tras and _lee_de_tuberia(prog, resto):
        return OPACA      # echo reboot | sh, … | python3, … | rev | sh
    for lanzado in _lanzados(prog, resto, tras):
        if prof >= _MAX_PROF:
            return OPACA
        if lanzado[0] == "opaca":
            return OPACA
        motivo = (_comando(lanzado[1], lanzado[2], prof + 1) if lanzado[0] == "palabras"
                  else _peligrosa_una(lanzado[1], prof + 1))
        if motivo:
            return motivo
    return ""


def _descarga_y_ejecuta(cmds: list[tuple[list[str], bool]]) -> bool:
    """¿La orden baja algo de internet y luego lo ejecuta? (curl … -o a.sh; bash a.sh · wget x && chmod +x x && ./x)"""
    bajado = False
    for ws, _tras in cmds:
        k = _inicio(ws)
        if k >= len(ws):
            continue
        prog, resto = _base(ws[k]), ws[k + 1:]
        if prog in ("sudo", "doas", "nohup", "env", "exec", "time", "nice", "timeout") and resto:
            j = k + 1 + _tras_opciones(resto, "ugCDhprtUT" if prog == "sudo" else "")
            if j < len(ws):
                prog, resto = _base(ws[j]), ws[j + 1:]
        if prog in _DESCARGAN or (prog == "certutil" and any("urlcache" in w.lower() for w in resto)):
            bajado = True
            continue
        if not bajado:
            continue
        if prog == "chmod" and any("x" in w for w in resto if re.fullmatch(r"[+ugoa]*[+=][rwxXst]+|\d{3,4}", w)):
            return True
        if (prog in _SHELLS or _es_python(prog) or prog in ("perl", "ruby", "php", "node", "source", ".", "pwsh",
                                                            "powershell")) and any(not w.startswith("-") for w in resto):
            return True
        if ws[k].startswith(("./", "/tmp/", "~/")) or re.match(r"[A-Za-z]:\\.*\.(exe|bat|cmd|ps1)$", ws[k], re.I):
            return True
    return False


def _prog_real(ws: list[str], k: int) -> tuple[str, list[str], int]:
    """(programa, resto, posición) tras saltar sudo/doas/nohup/env/time/nice/timeout y sus opciones."""
    prog, resto = _base(ws[k]), ws[k + 1:]
    for _ in range(4):
        if prog not in ("sudo", "doas", "run0", "nohup", "env", "exec", "time", "nice", "timeout", "stdbuf") or not resto:
            break
        j = k + 1 + _tras_opciones(resto, "ugCDhprtUT" if prog in ("sudo", "run0") else "n" if prog == "nice" else "")
        if prog == "timeout" and j < len(ws) and re.fullmatch(r"[\d.]+[smhd]?", ws[j]):
            j += 1
        if j >= len(ws):
            break
        k, prog, resto = j, _base(ws[j]), ws[j + 1:]
    return prog, resto, k


def _sin_redirecciones(ws: list[str]) -> list[str]:
    out, k = [], 0
    while k < len(ws):
        w = ws[k]
        if re.fullmatch(_REDIRECCION, w):
            k += 2
            continue
        if re.fullmatch(_REDIRECCION + r"\S+", w) and not re.fullmatch(r"<<<.*", w):
            k += 1
            continue
        out.append(w)
        k += 1
    return out


def _herestring(resto: list[str]) -> str | None:
    for k, w in enumerate(resto):
        if w == "<<<" and k + 1 < len(resto):
            return resto[k + 1]
        if w.startswith("<<<") and len(w) > 3:
            return w[3:]
    return None


_ESCRIBEN_TEXTO = ("echo", "printf", "print", "write-output", "write", "echo.exe")
_RECIBEN_TEXTO = ("tee", "crontab", "dd", "cat", "set-content", "add-content", "out-file", "sc", "ac", "sponge")
_NO_ES_ARCHIVO = re.compile(r"/dev/(?:null|stdout|stderr|tty|fd/[0-2])$|&?\d+-?|&?-")
# Campos de una línea de cron: 5 (minuto hora día mes día-semana), o una @palabra.
_CAMPO_CRON = (r"(?:\*|\d+|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|mon|tue|wed|thu|fri|sat|sun)"
               r"(?:[-/,~](?:\*|\d+|[a-z]{3}))*")
_RE_CRON = re.compile(r"(?i)^\s*(?:@(?:reboot|yearly|annually|monthly|weekly|daily|midnight|hourly)|"
                      r"(?:" + _CAMPO_CRON + r"\s+){4}" + _CAMPO_CRON + r")\s+(\S.*)$")
_RE_CLAVE_VALOR = re.compile(r"^\s*([A-Za-z_][\w.\-]*)\s*\+?==?\s*(.+?)\s*$")
# Valores de systemd y logind que apagan, reinician o duermen la máquina (SuccessAction=, FailureAction=, IdleAction=…).
_ACCION_APAGA = re.compile(r"(?i)(?:reboot|poweroff|halt|kexec|soft-reboot|exit|suspend|hibernate|hybrid-sleep|"
                           r"suspend-then-hibernate|sleep)(?:-force|-immediate)?")


def _ordenes_de_renglon(renglon: str) -> list[str]:
    """Las órdenes que un renglón de un archivo deja para que las ejecute el sistema, además del renglón como orden: el
    valor de CLAVE=valor (ExecStart=/sbin/reboot de systemd, Exec= de un .desktop, RUN+= de udev, command= …), y lo que va
    detrás de los campos de tiempo de una línea de cron (con y sin el usuario de /etc/crontab y /etc/cron.d)."""
    out = []
    m = _RE_CLAVE_VALOR.match(renglon)
    if m:
        valor = m.group(2).strip()
        if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in "\"'":
            valor = valor[1:-1]
        if _ACCION_APAGA.fullmatch(valor.strip()) and re.fullmatch(r"(?i)\w*action|handle\w+", m.group(1)):
            # SuccessAction=reboot-force, StartLimitAction=reboot-immediate, JobTimeoutAction=poweroff-force,
            # FailureAction=exit-force, IdleAction=poweroff (logind), HandlePowerKey=…: el sistema apaga o reinicia
            # él solo, sin ninguna orden escrita
            out.append("systemctl reboot")      # (lo que hace al final: la tarjeta enseña el renglón tal cual)
        valor = re.sub(r"^[-@:+!]+", "", valor)      # prefijos de systemd: -/sbin/x, !!/bin/x, +…, @…
        if valor:
            out.append(valor)
    m = _RE_CRON.match(renglon)
    if m:
        out.append(m.group(1))
        partes = m.group(1).split(None, 1)
        if len(partes) == 2:
            out.append(partes[1])      # sin el usuario (root /sbin/reboot)
    return out


def _peligro_contenido(texto: str, prof: int) -> str:
    """El motivo de lo que se escribe en un archivo (o se pasa a crontab), mirado como si fuera un guion o una
    configuración: cada renglón (unidos los que acaban en «\\»), lo que deja para el sistema (`_ordenes_de_renglon`) y
    también con los \\n y \\x72 de echo -e / printf puestos. Aquí «no puedo saber» no cuenta (un archivo de datos con una
    $VAR no es peligroso): si luego se ejecuta, lo mira `_entre_comandos`."""
    for version in dict.fromkeys([texto, _ansi_c(texto)]):
        for r in _juntar_renglones(version.split("\n")):
            if not r.strip():
                continue
            for x in [r] + _ordenes_de_renglon(r):
                motivo = _peligrosa_una(x, prof + 1)
                if motivo and motivo != OPACA:
                    return motivo
    return ""


def _destinos_escritos(prog: str, resto: list[str], ws: list[str]) -> list[str]:
    """Los archivos que escribe un comando: redirecciones, tee/sponge, curl -o, wget -O, dd of=, Set-Content -Path…"""
    out = [d for d in _redirecciones(ws) if not _NO_ES_ARCHIVO.fullmatch(d)]
    if prog in ("tee", "sponge"):
        out += [w for w in resto if not w.startswith("-")]
    for k, w in enumerate(resto):
        if prog in ("curl", "wget", "invoke-webrequest", "iwr") and w in ("-o", "-O", "--output", "--output-document",
                                                                          "-outfile") and k + 1 < len(resto):
            out.append(resto[k + 1])
        if prog == "dd" and w.startswith("of="):
            out.append(w[3:])
        if prog in ("set-content", "add-content", "out-file", "sc", "ac") and w.lower() in ("-path", "-filepath", "-literalpath") \
                and k + 1 < len(resto):
            out.append(resto[k + 1])
    if prog in ("set-content", "add-content", "out-file", "sc", "ac"):
        sueltos = [w for k, w in enumerate(resto) if not w.startswith("-") and (k == 0 or not resto[k - 1].startswith("-"))]
        out += sueltos[:1]
    return out


def _nombre_archivo(x: str) -> str:
    return re.split(r"[/\\]", x.strip().strip("\"'"))[-1].lower()


def _copiados(prog: str, limpio: list[str], ws: list[str]) -> list[tuple[str, str]]:
    """[(destino, fuente)] de lo que este comando copia, mueve o enlaza con otro nombre: cp/mv/install/Copy-Item/copy,
    ln [-s] FUENTE DESTINO, mklink DESTINO FUENTE, New-Item -ItemType SymbolicLink, cat FUENTE > DESTINO, dd if= of=."""
    con_valor = {"install": ("-m", "-o", "-g", "-S", "--mode", "--owner", "--group", "--suffix"),
                 "cp": ("-S", "--suffix"), "mv": ("-S", "--suffix")}.get(prog, ())
    nombrados, sueltos, k = {}, [], 0
    while k < len(limpio):
        w = limpio[k]
        low = w.lower()
        if low in ("-t", "--target-directory") and k + 1 < len(limpio):
            nombrados["dir"] = limpio[k + 1]
            k += 2
            continue
        if low.startswith("--target-directory="):
            nombrados["dir"] = w.split("=", 1)[1]
        elif low in con_valor:
            k += 1
        elif low in ("-path", "-literalpath", "-lp", "-destination", "-target", "-value", "-itemtype", "-type", "-name"):
            if k + 1 < len(limpio):
                nombrados[low.lstrip("-")] = limpio[k + 1]
            k += 2
            continue
        elif not (w.startswith("-") or re.fullmatch(r"/[a-z](?::\S*)?", low)):
            sueltos.append(w)
        k += 1
    out = []
    if prog in ("cp", "mv", "install", "copy", "xcopy", "move", "copy-item", "cpi", "move-item", "mi"):
        fuentes = ([nombrados["path"]] if "path" in nombrados else []) + ([nombrados["literalpath"]]
                                                                          if "literalpath" in nombrados else [])
        destino = nombrados.get("destination") or nombrados.get("dir")
        if destino is None and len(sueltos) >= 2 - len(fuentes) and sueltos:
            destino, sueltos = sueltos[-1], sueltos[:-1]
        fuentes += sueltos
        if destino:
            for f in fuentes:
                dentro = destino.endswith(("/", "\\")) or len(fuentes) > 1 or "dir" in nombrados
                out.append((destino.rstrip("/\\") + "/" + _nombre_archivo(f) if dentro else destino, f))
    elif prog == "ln" and sueltos:
        if "dir" in nombrados:
            out += [(nombrados["dir"] + "/" + _nombre_archivo(f), f) for f in sueltos]
        else:
            out.append((sueltos[1] if len(sueltos) >= 2 else _nombre_archivo(sueltos[0]), sueltos[0]))
    elif prog == "mklink" and len(sueltos) >= 2:
        out.append((sueltos[0], sueltos[1]))
    elif prog in ("new-item", "ni") and re.search(r"(?i)link|junction", nombrados.get("itemtype", nombrados.get("type", ""))):
        destino = nombrados.get("path") or nombrados.get("name") or (sueltos[:1] or [""])[0]
        fuente = nombrados.get("target") or nombrados.get("value") or ""
        if destino:
            out.append((destino, fuente))
    elif prog == "cat" and len(sueltos) == 1:
        out += [(d, sueltos[0]) for d in _redirecciones(ws) if not _NO_ES_ARCHIVO.fullmatch(d)]
    elif prog == "dd":
        fuente = next((w[3:] for w in limpio if w.startswith("if=")), None)
        out += [(w[3:], fuente) for w in limpio if w.startswith("of=") and fuente]
    return out


def _entre_comandos(cmds: list[tuple[list[str], bool]], prof: int) -> str:
    """Lo que solo se ve mirando varios comandos de la orden juntos (SEG-1):
    - lo que un echo/printf escribe en un archivo, o pasa a tee/crontab/dd, se mira como código (echo reboot > r.sh;
      echo '* * * * * root /sbin/reboot' | sudo tee /etc/cron.d/x);
    - un archivo escrito en la misma orden con algo que no se ve (base64 -d … > r.sh, curl -o) y luego ejecutado
      (bash r.sh, ./r, chmod +x r, source r) es «no puedo saber qué hace»;
    - Get-ChildItem <raíz> | Remove-Item borra la raíz."""
    escritos = {}      # nombre del archivo → ¿se sabe lo que lleva y no es peligroso?
    copias = {}        # nombre del archivo → el programa copiado o enlazado ahí (cp /sbin/reboot /tmp/x → x: /sbin/reboot)
    for i, (ws, tras) in enumerate(cmds):
        k = _inicio(ws)
        if k >= len(ws):
            continue
        prog, resto, kp = _prog_real(ws, k)
        limpio = _sin_redirecciones(resto)
        # ejecutar un programa copiado o enlazado antes con otro nombre es ejecutar el de verdad
        # (cp /sbin/reboot /tmp/x; /tmp/x · ln -s /sbin/poweroff ~/p && ~/p · install … · Copy-Item … · cat x > y)
        original = copias.get(_nombre_archivo(ws[kp]))
        if original is not None:
            if original == "":
                return OPACA      # (copiado de algo que no se ve: cp $X /tmp/x; /tmp/x)
            motivo = _comando(ws[:kp] + [original] + ws[kp + 1:], tras, prof + 1)
            if motivo:
                return motivo
        for destino, fuente in _copiados(prog, limpio, ws):
            fuente = re.sub(r"\$\{?(?:HOME|USER|PWD)\}?", "~", fuente)
            copias[_nombre_archivo(destino)] = "" if re.search(r"[$`*?\[]", fuente) else fuente
        texto = None
        destinos = _destinos_escritos(prog, resto, ws)
        if prog in _ESCRIBEN_TEXTO:
            args = limpio
            if prog in ("echo", "echo.exe"):
                while args and re.fullmatch(r"-[neE]+", args[0]):
                    args = args[1:]
            sig = cmds[i + 1] if i + 1 < len(cmds) else None
            receptor = None
            if sig and sig[1]:
                ks = _inicio(sig[0])
                if ks < len(sig[0]):
                    sp, sr, _ = _prog_real(sig[0], ks)
                    if sp in _RECIBEN_TEXTO:
                        receptor = sp
                        destinos = destinos + _destinos_escritos(sp, sr, sig[0])
            if destinos or receptor:
                texto = " ".join(args)
        elif prog in _RECIBEN_TEXTO and _herestring(resto) is not None:
            texto = _herestring(resto)
        elif prog in ("set-content", "add-content", "out-file", "sc", "ac"):
            for j, w in enumerate(resto[:-1]):
                if w.lower() in ("-value", "-inputobject"):
                    texto = resto[j + 1]
        if texto is not None:
            motivo = _peligro_contenido(texto, prof)
            if motivo:
                return motivo
        conocido = texto is not None and not re.search(r"[$`\\]", texto)
        for d in destinos:
            escritos[_nombre_archivo(d)] = conocido
        # ejecutar (o hacer ejecutable) un archivo escrito antes en esta misma orden con algo que no se ve
        if escritos:
            candidatos = []
            if prog in _SHELLS or prog in _INTERPRETES or _es_python(prog) or prog in ("source", "."):
                candidatos = [w for w in limpio if not w.startswith("-")][:1]
            elif prog == "chmod":
                candidatos = [w for w in limpio if not w.startswith(("-", "+")) and not re.fullmatch(r"[ugoa]*[+=-][rwxXst]+|\d{3,4}", w)]
            else:
                candidatos = [ws[kp]]
            if any(escritos.get(_nombre_archivo(c)) is False for c in candidatos):
                return OPACA
        # gci C:\Windows -Recurse | Remove-Item
        if tras and prog in ("remove-item", "ri", "rm", "del", "erase", "rd", "rmdir") and i > 0:
            ws0 = cmds[i - 1][0]
            k0 = _inicio(ws0)
            if k0 < len(ws0):
                p0, r0, _ = _prog_real(ws0, k0)
                if p0 in ("get-childitem", "gci", "ls", "dir", "get-item", "gi", "find") and any(
                        _WIN_MALAS.match(x.lower()) or _objetivo_malo_bash(x) for x in r0 if not x.startswith("-")):
                    return BORRA
    return ""


# ---------------------------------------------------------------- el directorio de cd (NUEVO-B2-r1-1, AGE-9)

_CAMBIA_DIR = {"cd", "chdir", "pushd", "set-location", "sl", "push-location"}
_VUELVE_DIR = {"popd", "pop-location"}
_VARS_CASA = re.compile(r"\$\{?HOME\}?(?![\w])")


def _es_win(ruta) -> bool:
    return bool(ruta) and bool(re.match(r"(?i)[a-z]:|\\|%\w+%|\$env:", ruta))


def _norm_win(x: str) -> str:
    """Una ruta de Windows con . y .. resueltos y una sola barra: C:\\Windows\\..\\Users → C:\\Users, C: → C:\\."""
    partes = [p for p in re.split(r"[\\/]+", x)]
    cabeza, out = partes[0], []
    for p in partes[1:]:
        if p in ("", "."):
            continue
        if p == "..":
            if out:
                out.pop()
            continue
        out.append(p)
    if re.fullmatch(r"(?i)[a-z]:", cabeza) or not out:
        return cabeza + "\\" + "\\".join(out)
    return "\\".join([cabeza] + out)


def _unir_ruta(cwd, x: str):
    """La ruta `x` vista desde el directorio `cwd` (o None si no se puede saber: cd -, $X, sin directorio)."""
    x = x.strip()
    if not x:
        return cwd
    if not _es_win(x):
        x = _VARS_CASA.sub("~", x)      # $HOME/x → ~/x
    if _es_win(x):
        if x.startswith("\\") and not x.startswith("\\\\") and _es_win(cwd) and re.match(r"(?i)[a-z]:", cwd):
            x = cwd[:2] + x      # \Windows desde C:\Users → C:\Windows
        return _norm_win(x)
    if "$" in x or "`" in x or "%" in x:
        return None
    if x.startswith("~"):
        casa = posixpath.normpath("/home/usuario" + x[1:])
        return "~" + casa[len("/home/usuario"):] if casa.startswith("/home/usuario") else casa
    if x.startswith("/"):
        n = posixpath.normpath(x)
        return "/" if n == "//" else n
    if cwd is None:
        return None
    if _es_win(cwd):
        return _norm_win(cwd.rstrip("\\/") + "\\" + x)
    return _unir_ruta(None, cwd.rstrip("/") + "/" + x) if cwd.startswith(("/", "~")) else None


def _destino_cd(prog: str, resto: list[str], vars_: dict):
    """El directorio al que va cd/pushd/Set-Location (palabra tal cual) o None si va a «la de antes» (cd -)."""
    sueltos, k = [], 0
    while k < len(resto):
        w = resto[k]
        low = w.lower()
        if low in ("-path", "-literalpath", "-lp", "-pspath"):
            return resto[k + 1] if k + 1 < len(resto) else ""
        if low == "-":
            return None
        if (low.startswith("-") and len(low) > 1) or low in ("/d",) or re.match(r"\d*[<>]", w):
            k += 2 if re.fullmatch(r"\d*[<>]{1,2}", w) else 1
            continue
        sueltos.append(w)
        k += 1
    if not sueltos:
        return "~" if prog in ("cd", "chdir") else None
    return re.sub(r"\$\{?([A-Za-z_]\w*)\}?", lambda m: vars_.get(m.group(1), m.group(0)), sueltos[0])


def _relativa(w: str, win: bool) -> bool:
    """¿Esta palabra es una ruta relativa (que depende del directorio en que se está)?"""
    if not w or w[0] in "-+$~/\\%\"'" or " " in w or "\n" in w or "://" in w or "@" in w or "=" in w:
        return False
    if re.match(r"(?i)[a-z]:", w) or re.fullmatch(r"[\d.,:]+|[ugoa]*[+=-][rwxXst]+|\{\}|;|\\;|\+", w):
        return False
    if win and re.fullmatch(r"(?i)/[a-z?]{1,3}(?::\S*)?", w):
        return False
    return True


def _con_directorio(cmds: list[tuple[list[str], bool]], prof: int) -> str:
    """Lo que hace una orden con rutas relativas tras un cd, pushd o Set-Location en la misma orden (o en la orden de
    fuera, `_LOCAL.cwd`): «cd /srv && rm -rf web» borra /srv/web, «cd C:\\ && rd /s /q Windows» borra C:\\Windows,
    «Set-Location C:\\ ; Remove-Item * -Recurse -Force» borra C:\\*. Cada comando de detrás se mira otra vez con sus rutas
    puestas enteras (y lo que lance, sh -c '…', desde ese directorio)."""
    cwd0 = getattr(_LOCAL, "cwd", None)
    cwd, pila, vars_, opaca = cwd0, [], {}, False
    for ws, tras in cmds:
        k = _inicio(ws)
        if k >= len(ws):
            for w in ws:
                m = re.fullmatch(r"([A-Za-z_]\w*)=(.*)", w, re.S)
                if m:
                    vars_[m.group(1)] = m.group(2)
            continue
        prog, resto, kp = _prog_real(ws, k)
        if prog in ("builtin", "command") and resto and _base(resto[0]) in _CAMBIA_DIR:
            prog, resto, kp = _base(resto[0]), resto[1:], kp + 1
        if prog in ("export", "set", "setx") and resto:
            for w in resto:
                m = re.fullmatch(r"([A-Za-z_]\w*)=(.*)", w, re.S)
                if m:
                    vars_[m.group(1)] = m.group(2)
        if prog in _CAMBIA_DIR or re.fullmatch(r"(?:cd|chdir)\.\.+", prog):
            destino = ".." if prog.endswith("..") else _destino_cd(prog, resto, vars_)
            if prog in ("pushd", "push-location"):
                pila.append(cwd)
            cwd = None if destino is None else _unir_ruta(cwd, destino)
            continue
        if prog in _VUELVE_DIR:
            cwd = pila.pop() if pila else None
            continue
        if cwd is None:
            continue
        win = _es_win(cwd)
        nuevo = list(ws[:kp + 1])
        for w in ws[kp + 1:]:
            m = re.fullmatch(r"(\d*(?:>>?|&>>?|>\||<))(.+)", w, re.S)
            if m and _relativa(m.group(2), win):
                w = m.group(1) + (_unir_ruta(cwd, m.group(2)) or m.group(2))
            elif _relativa(w, win):
                w = _unir_ruta(cwd, w) or w
            nuevo.append(w)
        antes = getattr(_LOCAL, "cwd", None)
        _LOCAL.cwd = cwd
        try:
            motivo = _comando(nuevo, tras, prof + 1)
        finally:
            _LOCAL.cwd = antes
        if motivo == OPACA:
            opaca = True
        elif motivo:
            return motivo
    return OPACA if opaca else ""


# PowerShell que ejecuta algo que no se ve: el operador & con una expresión, una variable o un texto entre comillas
# (& ("shut"+"down") /r · & $c), .NET o WMI creando procesos.
_PS_OPACA = re.compile(r"(?i)(?:^|[;\n{(|]|&&|\|\|)\s*&\s*[($\{\"']|\]::start\s*\(|wscript\.shell|shell\.application|"
                       r"createobject\s*\(|win32_process\b.*\bcreate\b|\bcreate\b.*\bwin32_process|"
                       r"invoke-(?:wmi|cim)method\b.*\bcreate\b|\.invoke\s*\(|\[scriptblock\]::create|"
                       # el «.» de PowerShell (y de bash) con una expresión, un bloque, una variable o un texto pegado con +:
                       # . ('Restart-'+'Computer') · . $c · . {…} (no: . ~/.bashrc, . $HOME/.profile, . $PROFILE)
                       r"(?:^|[;\n{(|]|&&|\|\|)\s*\.\s*(?:\(|\{|\$(?!\{?(?:home|profile|psscriptroot|pshome)\b|env:"
                       r"(?:userprofile|home)\b)|[\"'][^\"'\n]*[\"']\s*\+)")


def _peligrosa_una(orden: str, prof: int = 0) -> str:
    """`peligrosa` de un solo texto (sin las variantes de teclado). `prof`: lo hondo que va dentro de otras órdenes. Lo ya
    mirado en esta misma orden se recuerda (no se vuelve a mirar)."""
    if prof > _MAX_PROF:
        return OPACA
    memo = getattr(_LOCAL, "memo", None)
    clave = (orden, prof, getattr(_LOCAL, "cwd", None))      # (tras un cd, lo mismo puede hacer otra cosa)
    if memo is not None and clave in memo:
        return memo[clave]
    if prof:
        _gastar(1 + len(orden) // 200)      # (lo largo metido en otras órdenes cuesta más: nunca se queda pensando)
    motivo = _peligrosa_una_sin_memo(orden, prof)
    if memo is not None:
        memo[clave] = motivo
    return motivo


def _peligrosa_una_sin_memo(orden: str, prof: int) -> str:
    # «no puedo saber qué hace» solo si no sale nada más claro: «printf reboot > r; chmod +x r; ./r» apaga
    motivo = _por_trozos(orden)
    if motivo and motivo != OPACA:
        return motivo
    opaca = motivo == OPACA
    for barras in (True, False):      # como bash (\ escapa) y como cmd/PowerShell (\ es parte de la ruta)
        cmds = _comandos(orden) if barras else _comandos_windows(orden)
        for ws, tras in cmds:
            motivo = _comando(ws, tras, prof)
            if motivo == OPACA:
                opaca = True
            elif motivo:
                return motivo
        for mirar in (_entre_comandos, _con_directorio):
            motivo = mirar(cmds, prof)
            if motivo == OPACA:
                opaca = True
            elif motivo:
                return motivo
        if barras and _descarga_y_ejecuta(cmds):
            opaca = True
    entera = orden.lower()
    if _apaga("", [], entera):      # lo que lleva | o va escondido: sobre la orden entera (también una bomba partida)
        return APAGA
    if opaca or _opaca(entera) or _PS_OPACA.search(orden):
        return OPACA
    return ""


def _comandos_windows(texto: str) -> list[tuple[list[str], bool]]:
    """Como `_comandos`, pero leída como cmd o PowerShell: la barra invertida es parte de la ruta, y ^ (cmd) y ` (PowerShell)
    escapan la letra de detrás (s^hutdown, Re`boot)."""
    limpio = re.sub(r"[\^`](.)", r"\1", texto, flags=re.S).replace("\\", "\x00")
    return [([w.replace("\x00", "\\") for w in ws], t) for ws, t in _comandos(limpio)]


# Lo que sabe teclear (más o menos) el teclado de una máquina: lo de un teclado español además del ASCII. Lo demás, vm.type
# se lo salta sin avisar: la orden se mira también sin eso.
_TECLEABLE = set(map(chr, range(32, 127))) | set("ñÑçÇáéíóúÁÉÍÓÚàèìòùÀÈÌÒÙäëïöüÄËÏÖÜâêîôûÂÊÎÔÛ¡¿ºª·€¬¨´")


def _variantes(orden: str) -> list[str]:
    """La orden tal cual y como llegaría a la máquina si el teclado se salta lo que no sabe escribir: sin los caracteres
    invisibles (de formato o de control), con NFKC, solo con lo tecleable y solo ASCII."""
    sin_invisibles = "".join(c for c in orden if c in "\n\t" or unicodedata.category(c)[0] != "C")
    out = [orden, sin_invisibles, unicodedata.normalize("NFKC", sin_invisibles),
           "".join(c for c in orden if c in "\n\t" or c in _TECLEABLE),
           "".join(c for c in orden if c in "\n\t" or " " <= c <= "~")]
    vistas = []
    for v in out:
        if v not in vistas:
            vistas.append(v)
    return vistas


def no_tecleables(texto: str) -> list[str]:
    """Los caracteres del texto que un teclado normal no escribe (invisibles, de otros alfabetos…), sin repetir. Para que
    el escritor los quite: la máquina se los saltaría y recibiría otra cosa de lo que se ve."""
    out = []
    for c in str(texto or ""):
        if c not in "\n\t" and c not in _TECLEABLE and c not in out:
            out.append(c)
    return out


def _historial(orden: str) -> bool:
    """¿La orden usa el historial de bash (solo en una terminal interactiva)? !! · !$ · !* · !-2 · !12 · !?x · !:1 ·
    !palabra al principio de una palabra · ^viejo^nuevo al principio. Entonces lo que se ejecuta es otra orden de antes,
    que no se ve (echo reboot; !!:1 → reboot). No cuentan: «!» solo o con espacio («if ! grep»), «!=», «$!», «[!a]»,
    «${!X}», «#!/bin/bash» ni lo que va entre comillas simples."""
    if re.match(r"\s*\^[^^\s]*\^", orden):
        return True
    if re.search(r"\$_\b|\b(?:get|set|new|remove|test|write|where|foreach|select|start|stop)-[a-z]+\b|"
                 r"\s-(?:eq|ne|not|and|or|gt|lt|like|match)\b", orden, re.I):
        return False      # PowerShell: ahí !$x es «no $x», no el historial
    simple, i, n = False, 0, len(orden)
    while i < n:
        c = orden[i]
        if c == "'" and not simple:
            simple = True
        elif c == "'" and simple:
            simple = False
        elif c == "\\" and not simple:
            i += 2
            continue
        elif c == "!" and not simple and i + 1 < n:
            antes, sig = orden[i - 1] if i else " ", orden[i + 1]
            if antes not in "$[{#\\":
                if sig in "!$*^?#:" or (sig == "-" and i + 2 < n and orden[i + 2].isdigit()):
                    return True
                if (sig.isalnum() or sig in "_./~") and (antes.isspace() or antes in ";|&(`\"'"):
                    return True
        i += 1
    return False


def peligrosa(orden: str, *, interactiva: bool = True, cuenta_sesion: str = "",
              cuentas_nuevas: frozenset = frozenset()) -> str:
    """El motivo por el que esta orden pide permiso al alumno, o "" si no lo pide. Sin mirar mayúsculas. La orden se mira
    tal cual por trozos (`;`, `&&`, `||`, `|`, saltos de línea) y entera (curl … | sh), y además leída como bash y como
    cmd/PowerShell: `&`, `( )`, `{ }` (también las llaves que se expanden: {sudo,reboot}), `$( )`, comillas vacías y
    barras, «sh [-o x] -c», «su -c», «sudo -u X», xargs, busybox, ssh, «cmd /c» (y /q/c), start, Start-Process,
    «powershell -c», find -exec, awk system(), sed e, tar/ssh/rsync/git con opciones que ejecutan, terminales y lanzadores
    (xterm -e, tmux, strace…), lo que se escribe en un archivo con echo/printf (también para cron o systemd), alias, trap,
    PROMPT_COMMAND; un programa hecho con $VAR o comodines, «| sh», o escribir/bajar algo y ejecutarlo, «no puedo saber
    qué hace». Con `interactiva` (una terminal con su indicador, lo normal), también el historial de bash (!!, !$, ^a^b).
    Y todo eso también sin los caracteres que el teclado no sabe escribir (la máquina los salta). Una orden enorme, o que
    obliga a mirar demasiadas órdenes metidas unas en otras, es «no puedo saber qué hace»: nunca se queda pensando.
    Quitar, bloquear o caducar una cuenta (userdel, usermod -L, net user X /delete, Remove-LocalUser…) pide permiso solo
    si es `cuenta_sesion` (la de la sesión con la que entra la app en esa máquina) o $USER/%USERNAME%…, root o
    Administrador, una del sistema, o no se sabe cuál es; con `cuenta_sesion` vacía, toda cuenta que no esté en
    `cuentas_nuevas` (las creadas en la misma tarea) (HR-1).
    Patrones en CONTRATOS §P. Ante la duda, peligrosa."""
    orden = str(orden or "")
    if not orden.strip():
        return ""
    if len(orden) > _LARGO_MAX:
        return OPACA
    propio = getattr(_LOCAL, "pasos", None) is None
    if propio:
        _LOCAL.pasos, _LOCAL.memo, _LOCAL.cwd, _LOCAL.orden = 0, {}, None, orden      # (la orden entera: chpasswd)
    cuentas_antes = getattr(_LOCAL, "cuentas", None)
    _LOCAL.cuentas = (_norm_cuenta(cuenta_sesion), frozenset(_norm_cuenta(c) for c in (cuentas_nuevas or ())))
    try:
        variantes = _variantes(orden)
        for v in variantes:
            motivo = _peligrosa_una(v)
            if motivo:
                return motivo
        if interactiva and any(_historial(v) for v in variantes):
            return OPACA
        return ""
    except (_Demasiado, RecursionError):
        return OPACA
    finally:
        _LOCAL.cuentas = cuentas_antes
        if propio:
            _LOCAL.pasos = _LOCAL.memo = _LOCAL.cwd = _LOCAL.orden = None


# ---------------------------------------------------------------- la «misma» orden (AGE-9)

def _sin_comodin_final(partes: list[str]) -> list[str]:
    """Las partes de una ruta sin lo del final que solo es «todo lo de dentro»: /, /., /*, /.*, /.[!.]*, \\*.*"""
    partes = list(partes)
    while len(partes) > 1 and (partes[-1] in ("", ".") or (re.fullmatch(r"[.*?\[\]!^]+", partes[-1])
                                                          and re.search(r"[*?]", partes[-1]))):
        partes.pop()
    return partes


def _ruta_de_clave(x: str) -> str:
    """Una ruta para comparar: en minúsculas, sin la barra ni el /* (o /.*, /{*,.*} ya abierto, \\*, \\*.*) del final,
    con /./, // y .. de menos."""
    x = x.lower().strip("\"'")
    if "\\" in x or re.match(r"[a-z]:|%\w+%|\$env:", x):      # Windows
        partes = _sin_comodin_final(re.split(r"[\\/]+", x))
        x = "\\".join(partes) or "\\"
        return x if not re.fullmatch(r"[a-z]:", x) else x + "\\"
    if x.startswith(("/", "~", "./", "../", "$")):
        x = "/".join(_sin_comodin_final(x.split("/"))) or "/"
        if x.startswith("/"):
            x = posixpath.normpath(x)
            x = "/" if x == "//" else x
    return x


def forma_orden(orden: str) -> str:
    """La orden escrita de una sola forma, para ver si es «la misma» que otra (AGE-9): en minúsculas y con espacios
    simples; sin sudo/doas/run0/nohup/env/time/nice/timeout delante; en cada comando, las opciones cortas juntas y en
    orden (-rf = -fr = -r -f = -R -f en rm), las largas en orden (--force → f y --recursive → r en rm; sin -v ni
    --verbose), y las rutas sin la barra ni el /* del final (/srv/web/ = /srv/web/* = /srv/web). Los comandos siguen en
    su orden, unidos con «;» o «|». "" si no hay orden."""
    partes, orden = [], str(orden or "")
    windows = bool(re.search(r"[A-Za-z]:\\|\\\\|(?:^|\s)/[a-z?](?:\s|$)", orden))
    for ws, tras in (_comandos_windows(orden) if windows else _comandos(orden)):
        k = _inicio(ws)
        if k >= len(ws):
            continue
        prog, resto, _ = _prog_real(ws, k)
        cortas, largas, args = set(), set(), []
        fin_opciones = False
        for w in (_expandir_llaves(resto) or resto):      # (/srv/web/{*,.*} → /srv/web/* /srv/web/.*)
            low = w.lower()
            if not fin_opciones and low == "--":
                fin_opciones = True
                continue
            if not fin_opciones and (windows and re.fullmatch(r"/[a-z?](?::\S*)?", low)
                                     or re.fullmatch(r"[a-z]+-[a-z]+", prog) and re.fullmatch(r"-[a-z]+(?::\S*)?", low)):
                largas.add(low)      # del /s /q · Remove-Item -Recurse -Force (en cualquier orden)
                continue
            if not fin_opciones and re.fullmatch(r"-[a-z]{1,6}", low) and prog not in ("find", "java", "chmod"):
                letras = set(w[1:])
                if prog == "rm":
                    letras = {"r" if c in "rR" else c for c in letras}
                cortas |= letras - {"v"}
                continue
            if not fin_opciones and low.startswith("--") and len(low) > 2:
                if prog == "rm" and low in ("--force", "--recursive"):
                    cortas.add(low[2])
                elif low != "--verbose":
                    largas.add(low)
                continue
            args.append(_ruta_de_clave(w) if re.match(r"[/~]|\.\.?/|[a-z]:[\\/]|\\\\", low, re.I) else low)
        args = list(dict.fromkeys(args))      # (la misma ruta dos veces es la misma orden)
        trozo = " ".join(x for x in [prog, ("-" + "".join(sorted(cortas))) if cortas else "",
                                     " ".join(sorted(largas)), " ".join(args)] if x)
        partes.append(("| " if tras and partes else "; " if partes else "") + trozo)
    return " ".join(" ".join(partes).split())


_RUTA_EN_ORDEN = re.compile(r"(?:(?<=[\s'\"=(])|^)(?:[A-Za-z]:[\\/]|[\\/]|~|\$\{?[A-Za-z_]|%[A-Za-z]+%|\.\.?[\\/]|\.\.?(?=[\s'\";|&)]|$)"
                            r"|\*)[^\s'\";|&<>()]*")


def huella_peligro(orden: str) -> str:
    """Lo que borra o formatea una orden, para ver si es «lo mismo» que otra ya negada en la misma máquina aunque se
    escriba con otro programa (AGE-9): el motivo y las rutas o discos (rm -rf /srv/web = find /srv/web -delete =
    rm -rf /srv/web/*; no = rm -rf /var/www). "" si no borra ni formatea: las demás solo son la misma si `forma_orden` es
    igual («sudo reboot» y «shutdown -r now» son dos preguntas distintas)."""
    motivo = peligrosa(orden)
    if motivo not in (BORRA, FORMATEA):
        return ""
    try:
        rutas = _rutas_tocadas(str(orden), None, 0) - {""}
    except RecursionError:
        rutas = set()
    if not rutas:      # (no se ha sabido leer: las rutas que se ven en la orden)
        rutas = {_ruta_de_clave(m.group()) for m in _RUTA_EN_ORDEN.finditer(str(orden))
                 if not re.fullmatch(r"/[a-zA-Z?](?::\S*)?", m.group())} - {""}      # (no las /s /q de cmd)
    return f"{motivo}: {' '.join(sorted(rutas))}" if rutas else ""


_BORRAN_RUTAS = {"rm", "rmdir", "rd", "del", "erase", "remove-item", "ri", "unlink", "shred", "srm", "wipe", "truncate",
                 "wipefs", "blkdiscard", "mkswap", "fdisk", "parted", "sfdisk", "gdisk", "sgdisk", "cfdisk", "format",
                 "chmod", "chown", "chgrp", "setfacl", "chattr", "icacls", "takeown", "cacls"}


def _rutas_de_comando(ws: list[str], cwd) -> set:
    """Las rutas (o discos) sobre las que actúa un comando que borra o formatea, puestas enteras desde `cwd`."""
    if not ws:
        return set()
    prog = _base(ws[0])
    resto = _expandir_llaves(_sin_redirecciones(ws[1:])) or []
    win = _es_win(cwd) or any(re.match(r"(?i)[a-z]:[\\/]|\\\\", w) for w in resto)
    if prog == "find":
        sueltos = []
        for w in resto:
            if w.startswith(("-", "(", "!")):
                break
            sueltos.append(w)
        sueltos = sueltos or ["."]
    elif prog == "dd":
        sueltos = [w[3:] for w in resto if w.startswith("of=")]
    elif prog == "rsync" or prog == "mv":
        sueltos = [w for w in resto if not w.startswith("-")]
        sueltos = sueltos[-1:] if prog == "rsync" else sueltos[:-1]
    elif prog.startswith("mkfs") or prog in _BORRAN_RUTAS:
        sueltos = [w for w in resto if not w.startswith("-") and not (win and re.fullmatch(r"(?i)/[a-z?](?::\S*)?", w))
                   and not re.fullmatch(r"\{\}|;|\\;|\+", w)]
        if prog in ("chmod", "chown", "chgrp", "setfacl") and sueltos:
            sueltos = sueltos[1:]      # (el modo o el dueño)
    else:
        return set()
    out = set()
    for w in sueltos:
        if _relativa(w, win) or w in (".", "..") or w.startswith(("./", "../", ".\\", "..\\")) or w == "*":
            w = _unir_ruta(cwd, w) or w if cwd is not None else w
        out.add(_ruta_de_clave(w))
    return out


def _rutas_tocadas(orden: str, cwd, prof: int) -> set:
    """Lo que borra o formatea la orden entera: cada comando con sus rutas desde el directorio en que está (tras cd,
    pushd o Set-Location), y lo que lanza (sudo, sh -c '…', find -exec …)."""
    if prof > 3:
        return set()
    windows = _es_win(cwd) or bool(re.search(r"[A-Za-z]:\\|\\\\|(?:^|\s)/[a-z?](?:\s|$)", orden))
    rutas, pila, vars_ = set(), [], {}
    for ws, tras in (_comandos_windows(orden) if windows else _comandos(orden)):
        k = _inicio(ws)
        if k >= len(ws):
            vars_.update(m.groups() for m in (re.fullmatch(r"([A-Za-z_]\w*)=(.*)", w, re.S) for w in ws) if m)
            continue
        prog, resto, kp = _prog_real(ws, k)
        if prog in _CAMBIA_DIR or re.fullmatch(r"(?:cd|chdir)\.\.+", prog):
            destino = ".." if prog.endswith("..") else _destino_cd(prog, resto, vars_)
            if prog in ("pushd", "push-location"):
                pila.append(cwd)
            cwd = None if destino is None else _unir_ruta(cwd, destino)
            continue
        if prog in _VUELVE_DIR:
            cwd = pila.pop() if pila else None
            continue
        rutas |= _rutas_de_comando(ws[kp:], cwd)
        for lanzado in _lanzados(prog, resto, tras):
            if lanzado[0] == "palabras":      # (puede lanzar otro: find … -exec sh -c '…')
                rutas |= _rutas_tocadas(" ".join(shlex.quote(w) for w in lanzado[1]), cwd, prof + 1)
            elif lanzado[0] == "texto":
                rutas |= _rutas_tocadas(lanzado[1], cwd, prof + 1)
    return rutas


def _poner_vars(texto: str, vars: dict) -> str:
    """El texto con las $VAR y ${VAR} que se conocen puestas (las \\$ escapadas, tal cual)."""
    if not vars:
        return str(texto)

    def cambio(m):
        nombre = m.group(1) or m.group(2)
        v = vars.get(nombre)
        return str(v) if v not in (None, "") else m.group(0)
    return _VAR.sub(cambio, str(texto))


def _linea(st: dict) -> str:
    a = [x for x in (st.get("a") or []) if x not in (None, "")]
    return st.get("fn", "") + "".join(f' "{x}"' for x in a)


# Teclas que ejecutan lo tecleado en la terminal, y pasos que dejan el renglón limpio (executa lo borra antes de
# escribir; obre y terminal cambian de ventana; ctrl+c/ctrl+u lo tiran).
TECLAS_INTRO = ("return", "enter", "kp_enter", "intro", "ctrl+m", "ctrl+j")
_LIMPIAN = ("executa", "executa_tot", "executa_error", "repeteix_fins", "neteja", "obre", "obre_admin", "terminal", "vm")
_TECLAS_TIRAN = ("ctrl+c", "ctrl+u")
# Teclas que no tocan lo escrito en el renglón (Ctrl+D al final no borra nada; las de función y las modificadoras solas).
_TECLAS_QUIETAS = {"ctrl+d", "ctrl+l", "ctrl+z", "shift", "ctrl", "control", "alt", "altgr", "capslock", "bloqmayus",
                   "numlock", "print", "printscreen", "menu", "delete", "supr"} | {f"f{i}" for i in range(1, 13)}
# Teclas que se llevan el foco a otra ventana (lo de después ya no va al mismo renglón).
_TECLAS_VENTANA = {"super", "win", "windows", "meta", "alt+tab", "alt+f4", "alt+shift+tab", "super+d", "win+d",
                   "ctrl+alt+t", "ctrl+alt+delete", "super+r", "win+r"}
_PASOS_TERMINAL = ("terminal", "vm") + ORDENES_DOC
_PASOS_NEUTROS = PASOS_QUIETOS + ("fitxer", "linia", "fi_fitxer", "tecla", "tecleja", "escriu", "captura", "pregunta",
                                  "manual", "xarxa_nat", "connecta_xarxa", "connecta_pont")
_ES_SHELL = re.compile(r"(?i)(?:^|[\\/\s])(?:cmd|powershell|pwsh|powershell_ise|bash|sh|zsh|wt|windowsterminal|terminal|"
                       r"x-terminal-emulator|gnome-terminal|konsole|xterm|xfce4-terminal|mate-terminal|lxterminal|tilix|"
                       r"terminator|alacritty|kitty)(?:\.exe)?(?:$|\s)")


class _Renglon:
    """Lo que hay escrito en el renglón de la terminal (o del cuadro con el foco) y aún no se ha ejecutado (SEG-3):
    los `tecleja`, las letras sueltas de `tecla` y el Retroceso se siguen; Tab (completa), ↑ ↓ y Ctrl+R (historial),
    Ctrl+V y Mayús+Insert (pegan), ← → Inicio Fin y los atajos de edición (escriben en medio) hacen que ya no se pueda
    saber qué se ejecutará al pulsar Intro: en una terminal eso es «no puedo saber qué hace». Escape seguido de una tecla
    (o de «.» «_» tecleados) es Alt+tecla en bash (Esc . pone lo último de antes): tampoco se sabe. Ctrl+C y Ctrl+U tiran
    lo escrito; Super, Alt+Tab y parecidas cambian de ventana."""

    def __init__(self):
        self.piezas, self.vista, self.opaco, self.meta, self.cambiado = [], [], False, False, False
        self.en_terminal = True      # (al empezar no se sabe: con la duda, terminal)

    def limpiar(self):
        self.piezas, self.vista, self.opaco, self.meta, self.cambiado = [], [], False, False, False

    def texto(self):
        return "".join(self.piezas)

    def escribir(self, t, de_tecla=False):
        # Escape y luego una tecla (o «.» «_» tecleados): en bash es Alt+tecla (Esc . = el último argumento de antes).
        # (Escape y luego «:q!» es salir de vi: eso no cuenta.)
        if self.meta and (de_tecla or (t[:1] != "" and t[:1] in "._")):
            self.opaco = True
        self.meta = False
        self.piezas.append(t)
        self.vista.append(t)
        self.cambiado = self.cambiado or de_tecla

    def tecla(self, nombre):
        """Aplica una tecla que no es Intro al renglón."""
        k = nombre.strip().lower().replace(" ", "")
        if k in ("escape", "esc"):      # en bash Escape no borra: es Alt para la tecla de detrás (Esc . pone lo de antes)
            self.meta = True
            return
        if k in _TECLAS_TIRAN:
            self.limpiar()
            return
        if k in _TECLAS_VENTANA:
            self.limpiar()
            self.en_terminal = k == "ctrl+alt+t"
            return
        letra = re.fullmatch(r"(?:shift\+)?([a-z0-9])", k)
        if letra:
            self.escribir(letra.group(1).upper() if k.startswith("shift+") else letra.group(1), de_tecla=True)
            return
        if k == "space":
            self.escribir(" ", de_tecla=True)
            return
        if k in ("backspace", "ctrl+h"):
            while self.piezas and not self.piezas[-1]:
                self.piezas.pop()
            if self.piezas:
                self.piezas[-1] = self.piezas[-1][:-1]
            self.vista.append("[Retroceso]")
            self.cambiado = True
            self.meta = False
            return
        if k in _TECLAS_QUIETAS:
            self.meta = False
            return
        # Tab, flechas, historial, pegar, edición en medio, Alt+…: lo que quede ya no se sabe
        self.opaco = True
        self.meta = False
        self.vista.append(f"[{nombre.strip()}]")


def peligros_en_doc(doc: dict, vars: dict | None = None, desde: int = 1, *, cuenta_sesion: str = "",
                    cuentas_nuevas: frozenset = frozenset()) -> list[dict]:
    """Lo peligroso de una práctica, desde el paso `desde` (de 1), mirando lo que de verdad acaba en la terminal:
    - el texto de cada paso que teclea (`PASOS_TECLEAN`), con las $VAR de `vars` ya puestas (una $VAR sin valor como
      programa, p. ej. la leída con `llegeix`, es «no puedo saber qué hace»);
    - lo que queda en el renglón al pulsar Intro (`tecla "Return"`, o el `escriu`, que lo pulsa): los `tecleja`
      seguidos juntos («sudo shut» + «down»), con las letras sueltas de `tecla` y el Retroceso; y si en una terminal se
      ha pulsado Tab, ↑, ↓, Ctrl+R, pegar o una tecla de editar en medio, «no puedo saber qué hace» (`_Renglon`);
    - cada bloque `fitxer` … `fi_fitxer`, renglón a renglón (uniendo los que acaban en «\\»), con lo que cada renglón
      deja para el sistema (ExecStart= de systemd, la orden de una línea de cron, CLAVE=valor…) y, si ninguno es
      peligroso, entero (en el paso del `fitxer`: un guion que luego se ejecuta con «bash x.sh» lleva aquí lo que hará);
    - cada paso de `PASOS_CONFIRMAR`.
    Las cuentas que crea la propia práctica (en cualquier paso: la limpieza del principio borra las que crea luego)
    cuentan como `cuentas_nuevas` SOLO si se sabe cuál es la de la sesión (HR-14: si no se sabe, limpiar-y-crear podría
    borrar la del alumno antes de crearla: tarjeta); `cuenta_sesion` y `cuentas_nuevas` van a `peligrosa` (HR-1).
    → [{"paso": 4, "orden": "sudo rm -rf /", "motivo": "borra muchas cosas a la vez"}], en el orden de los pasos."""
    steps = list((doc or {}).get("steps") or [])
    vars = dict(vars or {})
    nuevas = frozenset(cuentas_nuevas or ())
    if str(cuenta_sesion or "").strip():
        nuevas |= frozenset().union(*(cuentas_creadas(_poner_vars(str((st.get("a") or [""])[0]), vars))
                                      for st in steps if st.get("fn") in PASOS_TECLEAN and st.get("a")))

    def mirar(texto, interactiva=True):
        """`peligrosa` con las cuentas de esta práctica."""
        return peligrosa(texto, interactiva=interactiva, cuenta_sesion=cuenta_sesion, cuentas_nuevas=nuevas)

    inicio = max(0, int(desde or 1) - 1)
    while 0 < inicio < len(steps) and steps[inicio].get("fn") in ("linia", "fi_fitxer"):      # el motor repite el bloque entero
        inicio -= 1
    out, k = [], inicio
    renglon = _Renglon()

    def apuntar(paso, orden, motivo):
        if motivo and not any(x["orden"] == orden and x["motivo"] == motivo for x in out):
            out.append({"paso": paso, "orden": orden, "motivo": motivo})

    def intro(paso, mas=None):
        """Se pulsa Intro con lo que hay en el renglón (más el texto de un escriu)."""
        n_piezas = len([p for p in renglon.piezas if p])
        if mas is not None:
            renglon.escribir(mas)
        texto = renglon.texto()
        if texto.strip():
            if renglon.opaco and renglon.en_terminal:
                apuntar(paso, "".join(renglon.vista), OPACA)
            elif n_piezas + (1 if mas else 0) > 1 or renglon.cambiado:      # (una pieza sola ya se ha mirado en su paso)
                apuntar(paso, texto, mirar(texto))
        renglon.limpiar()

    while k < len(steps):
        st = steps[k]
        fn, a = st.get("fn", ""), [str(x) for x in (st.get("a") or [])]
        if fn == "fitxer":
            renglones, j = [], k + 1
            while j < len(steps) and steps[j].get("fn") in ("linia", "fi_fitxer"):
                if steps[j].get("fn") == "linia":
                    renglones.append(str((steps[j].get("a") or [""])[0]))
                j += 1
            renglones = [_poner_vars(r, vars) for r in [a[0] if a else ""] + _juntar_renglones(renglones)]
            antes = len(out)
            apuntar(k + 1, renglones[0].strip(), _vital(renglones[0]))      # fitxer "/etc/sudoers": lo escribe entero (S2)
            for r in renglones:
                apuntar(k + 1, r.strip(), mirar(r, interactiva=False))
                for x in _ordenes_de_renglon(r):      # ExecStart=/sbin/reboot, «* * * * * root /sbin/reboot»
                    m = mirar(x, interactiva=False)
                    if m and m != OPACA:
                        apuntar(k + 1, r.strip(), m)
            entero = "\n".join(renglones[1:])
            if len(out) == antes and entero.strip():
                apuntar(k + 1, entero.strip(), mirar(entero, interactiva=False))
            k = j
            continue
        if fn in PASOS_CONFIRMAR:
            out.append({"paso": k + 1, "orden": _poner_vars(_linea(st), vars), "motivo": PASOS_CONFIRMAR[fn]})
        elif fn in PASOS_TECLEAN and a:
            texto = _poner_vars(a[1] if fn == "omple" and len(a) > 1 else a[0], vars)
            apuntar(k + 1, texto, mirar(texto))
            if fn == "tecleja":
                renglon.escribir(texto)
            elif fn == "escriu":      # escriu teclea detrás de lo que ya hay y pulsa Intro
                intro(k + 1, texto)
            elif fn in _LIMPIAN:
                renglon.limpiar()
        elif fn == "tecla" and a:
            if a[0].strip().lower() in TECLAS_INTRO:
                intro(k + 1)
            else:
                renglon.tecla(a[0])
        elif fn in _LIMPIAN:
            renglon.limpiar()
        if fn in _PASOS_TERMINAL:
            renglon.en_terminal = True
        elif fn in ("obre", "obre_admin"):
            renglon.en_terminal = bool(a and _ES_SHELL.search(a[0]))
        elif fn not in _PASOS_NEUTROS:
            renglon.en_terminal = False      # clics, omple, sessio…: el foco está en una ventana
        k += 1
    if renglon.texto().strip():      # tecleado y sin Intro al final: con la duda, también
        intro(len(steps))
    return out


def _juntar_renglones(renglones: list[str]) -> list[str]:
    """Los renglones de un fitxer con los que acaban en «\\» unidos al de detrás (como los lee bash)."""
    out, cola = [], ""
    for r in renglones:
        if r.rstrip().endswith("\\"):
            cola += r.rstrip()[:-1]
            continue
        out.append(cola + r)
        cola = ""
    if cola:
        out.append(cola)
    return out


_SIN_SALIDA = re.compile(r"(?:(?<=\s)|^)(?:\d*>>?|&>>?)\s*/dev/null(?=\s|$|[;|&)])"
                         r"|(?:(?<=\s)|^)\d*>&\d(?=\s|$|[;|&)])")      # (también pegado a «;», «|», «&» o «)»: «2>/dev/null;»)


_AMP_SUELTO = re.compile(r"(?<!&)&(?!&)")
_CADENA = re.compile(r"&&|\|\||;")


_RE_PAGINA_MAN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]*")
_RE_SECCION_MAN = re.compile(r"[1-9][A-Za-z]?")


def _man_inocuo(resto: list[str]) -> bool:
    """«man» solo en su forma inocua: una sección opcional (1 a 9, con una letra opcional) y UN nombre de página sin
    comillas ni barras, y NINGUNA opción (-P/--pager, -H, -t, -l, -K… ejecutan órdenes o leen cualquier archivo)."""
    if len(resto) not in (1, 2):
        return False
    if len(resto) == 2 and not _RE_SECCION_MAN.fullmatch(resto[0]):
        return False
    return bool(_RE_PAGINA_MAN.fullmatch(resto[-1]))


def _cadena_solo_lectura(orden: str) -> bool:
    """Una cadena con `&&`, `||` o `;` solo mira si TODOS sus trozos, mirados uno a uno, son de solo lectura o son
    `echo` / `printf` (sin redirección: `>` ya se ha descartado antes), y al menos uno mira. Así «test -d /srv/web &&
    echo sigue», «[ -d /srv/web ] || echo no» y la comprobación de varias cosas de una vez («id prova1; id prova2;
    ls /srv/web») cuentan como no haber cambiado nada, y un solo trozo que escriba («test -d x && rm -rf x») la hace
    False. (Antes dos órdenes que miran encadenadas daban False «por si acaso»: en una prueba real, la comprobación
    final de una limpieza no contó como mirada y el resultado salió «a medias» estando todo bien.) Un trozo vacío
    («ls ;» o «&& ls») es una orden rara: False; solo `echo`/`printf`, también."""
    if "||" in orden and ";" not in orden and "&&" not in orden:      # «man x | grep y || grep -r y /etc»
        a, _, b = orden.partition("||")
        if a.split()[:1] == ["man"] and "||" not in b:
            return solo_lectura(a) and solo_lectura(b)
    trozos = [t.strip() for t in _CADENA.split(orden)]
    if any(not t for t in trozos):
        return False
    miran = [t for t in trozos if t.split()[0] not in ("echo", "printf")]
    return bool(miran) and all(solo_lectura(t) for t in miran)


def solo_lectura(orden: str) -> bool:
    """¿La orden solo mira (no cambia nada)? Solo acorta la cuenta atrás: con la duda, False. Primera palabra (tras sudo)
    de `SOLO_LECTURA` o que empiece por Get-; o `ping -c N`, `systemctl status|is-active`, `journalctl -n N`, `net user`
    sin /add, /delete ni /active, `find` sin -delete, -exec, -ok ni -fprint/-fls, `date` sin fecha suelta ni -s, `ss`
    sin -K, `journalctl` sin --vacuum/--rotate/--flush, `file` sin -C, `[ … ]` cerrado; y en toda la orden ni `>`,
    `>>`, `tee`, `$(`, comilla invertida, `&` suelto, ni un `|` seguido de algo que no sea de `TUBERIA_OK` (ni `sort
    -o`). `man` solo como «man [sección] página» (`_man_inocuo`: sin opciones, sin sudo, sin variables delante). Las
    cadenas con `;`, `&&` o `||`, trozo a trozo (`_cadena_solo_lectura`; «man … || orden de solo lectura» también). Mandar la salida a /dev/null (2>/dev/null, 2>&1) no escribe nada: no cuenta. La usan también el agente y
    las herramientas para saber si, tras un «No», se ha cambiado algo (S5): `touch` y lo que escribe nunca es True."""
    orden = str(orden or "").strip()
    orden = _SIN_SALIDA.sub(" ", orden).strip()      # (2>/dev/null, >/dev/null, 2>&1: no escriben en ningún archivo)
    if not orden or "\n" in orden or ">" in orden or "$(" in orden or "`" in orden or "<(" in orden:
        return False
    if _AMP_SUELTO.search(orden) or re.search(r"\btee\b", orden.lower()):
        return False      # «ls & rm -rf x»: lo que va tras un & suelto también se ejecuta
    if ";" in orden or "&&" in orden or "||" in orden:
        return _cadena_solo_lectura(orden)
    partes = orden.split("|")
    for p in partes[1:]:
        ws = p.split()
        if not ws or ws[0] not in TUBERIA_OK:
            return False
        if ws[0] == "sort" and any(x in ("-o", "--output") or x.startswith("--output=")
                                   or re.fullmatch(r"-[a-zA-Z]*o\S*", x) for x in ws[1:]):
            return False      # sort -o escribe en un archivo
    ws = partes[0].split()
    con_sudo = False
    if ws and ws[0] == "sudo":
        con_sudo = True
        ws = ws[1:]
        if ws and ws[0].startswith("-"):      # sudo con opciones: no sé qué hace
            return False
    if not ws:
        return False
    prog, resto = ws[0], ws[1:]
    low, rlow = prog.lower(), [x.lower() for x in resto]
    if low.startswith("get-"):
        return True
    if prog == "man":      # solo «man [sección] página» (sin sudo ni opciones: _man_inocuo)
        return not con_sudo and _man_inocuo(resto)
    if low in [x.lower() for x in SOLO_LECTURA + SOLO_LECTURA_EXTRA]:
        # algunas de la lista también cambian cosas con según qué argumentos
        if low == "ip":
            return not any(x in ("set", "add", "del", "delete", "flush", "change", "replace", "append", "up", "down", "exec")
                           for x in rlow)
        if low == "ifconfig":
            return len([x for x in resto if not x.startswith("-")]) <= 1
        if low == "hostname":
            return all(x.startswith("-") for x in resto)
        if low == "date":      # con una fecha suelta (date 01010000) o -s, la cambia
            if any(x in ("-s", "--set") or x.startswith(("--set=", "-s")) for x in rlow):
                return False
            sueltos, k = [], 0
            while k < len(resto):
                x = resto[k]
                if x in ("-d", "--date", "-r", "--reference", "-f", "--file", "-I", "--iso-8601"):
                    k += 2 if x not in ("-I", "--iso-8601") else 1
                    continue
                if not x.startswith(("-", "+")):
                    sueltos.append(x)
                k += 1
            return not sueltos
        if low == "ss":
            return not any(x == "--kill" or re.fullmatch(r"-[a-zA-Z]*K[a-zA-Z]*", x) for x in resto)
        if low == "ipconfig":
            return all(x in ("/all", "/displaydns") for x in rlow)
        if low == "arp":
            return not any(x in ("-d", "-s", "-f") for x in rlow)
        if low == "file":      # file -C compila el archivo de tipos (lo escribe)
            return not any(x == "--compile" or re.fullmatch(r"-[a-zA-Z]*C[a-zA-Z]*", x) for x in resto)
        if low == "tree":      # tree -o x escribe lo que saca en un archivo
            return not any(x == "-o" or x.startswith("-o") for x in resto)
        if low == "[":
            return bool(resto) and resto[-1] == "]"
        if low == "[[":
            return bool(resto) and resto[-1] == "]]"
        return True
    if low == "ping":
        return bool(re.search(r"(^|\s)-c\s*\d+\b", " ".join(resto)))
    if low == "systemctl":
        return bool(resto) and rlow[0] in ("status", "is-active")
    if low == "journalctl":
        if any(x.startswith(("--vacuum", "--rotate", "--flush", "--sync", "--relinquish-var", "--smart-relinquish-var",
                             "--setup-keys", "--update-catalog")) for x in rlow):
            return False      # borran o mueven el registro
        return bool(re.search(r"(^|\s)-n\s*\d+\b", " ".join(resto))) and "-f" not in rlow and "--follow" not in rlow
    if low == "net":
        if not rlow or rlow[0] != "user":
            return False
        return not any(x.startswith("/") for x in rlow[1:]) and len(rlow) <= 2
    if low == "find":      # -delete, -exec…, -ok…, -fprint, -fprint0, -fprintf, -fls: borran, ejecutan o escriben
        return not any(x == "-delete" or x.startswith(("-exec", "-ok", "-fprint", "-fls")) for x in rlow)
    return False


def doc_solo_lectura(doc: dict) -> bool:
    """¿Todos los pasos que teclean de la práctica son de solo lectura? (sin pasos que teclean: True; con un `fitxer` o un
    paso de `PASOS_CONFIRMAR`: False). Cualquier otro paso que actúe (clics, teclas, ventanas) también lo hace False."""
    for st in (doc or {}).get("steps") or []:
        fn, a = st.get("fn", ""), st.get("a") or [""]
        if fn in ORDENES_DOC:
            if not solo_lectura(str(a[0] if a else "")):
                return False
        elif fn not in PASOS_QUIETOS:
            return False
    return True


def clave_en_orden(orden: str) -> bool:
    """¿La orden lleva escrita una contraseña? `ai.secrets_in(orden)` o `sudo -S`, `sshpass -p`, `--password[= ]`,
    `mysql -p<algo>`. Entonces no se ejecuta: la contraseña la escribe el alumno en la máquina cuando la pida."""
    import ai      # (aquí dentro: importar peligro no tiene que cargar ai)
    orden = str(orden or "")
    if ai.secrets_in(orden):
        return True
    if re.search(r"\bsudo\b(\s+-[A-Za-z]+)*\s+-[A-Za-z]*S\b", orden) or re.search(r"\bsudo\b.*\s--stdin\b", orden):
        return True
    if re.search(r"\bsshpass\s+-p", orden):
        return True
    if re.search(r"--password([= ]\s*\S)", orden, re.I):
        return True
    return bool(re.search(r"\b(mysql|mysqldump|mysqladmin|mariadb)\b.*\s-p\S", orden))


def clave_en_codigo(codigo: str) -> list[int]:
    """Los números de renglón (de 1) del código de práctica que meten la contraseña del alumno: `sudo -S` o `sshpass`."""
    out = []
    for n, linea in enumerate(str(codigo or "").splitlines(), 1):
        if linea.strip().startswith("#"):
            continue
        if (re.search(r"\bsudo\b(\s+-[A-Za-z]+)*\s+-[A-Za-z]*S\b", linea) or re.search(r"\bsudo\b.*\s--stdin\b", linea)
                or re.search(r"\bsshpass\b", linea)):
            out.append(n)
    return out


class _Tok:
    """Un trozo de texto para leer contraseñas: «w» palabra, «q» entre comillas (ini/fin: lo de dentro), «s» signo que
    hace de verbo (: = -> => →), «p» puntuación (, . ; ? ! ¿ ¡ y salto de línea), «m» un «(contraseña quitada)» de antes."""
    __slots__ = ("k", "ini", "fin", "ext", "low", "frase", "txt", "abre")

    def __init__(self, k, ini, fin, txt, ext=None):
        self.k, self.ini, self.fin, self.txt = k, ini, fin, txt
        self.ext = fin if ext is None else ext      # (w: hasta dónde llega con los ! ? pegados detrás)
        self.low, self.frase, self.abre = txt.lower(), 0, False


_PW_TROZO = re.compile(r"(?P<m>\(contraseña quitada\)|\(clave quitada\))"
                       r"|(?P<q>«[^»\n]{1,80}»|“[^”\n]{1,80}”|(?<![\w'\"])(?:\"[^\"\n]{1,80}\"|'[^'\n]{1,80}')(?!\w))"
                       r"|(?P<nl>\n)|(?P<c>(?:(?!\(contraseña quitada\)|\(clave quitada\))[^\s«»“”])+)")
_PW_PEGADO = re.compile(r"(?i)^((?:[\w.-]*[_.-])?(?:password|passwd|pwd|pass|pw|contrase(?:ñ|n)a|contrasenya|clave|clau)|"
                        r"\w*password|\w*passwd|contra|sudo|root|admin|administrador|administrator)(->|=>|:|=)(.*)$")
_PW_SIGNOS = ("->", "=>", "→", ":", "=")
_PW_DELANTE = "([{¿¡\"'«“"
_PW_DETRAS = ".,;:)]}»”\"'!?…"


def _pw_trocear(texto: str) -> list[_Tok]:
    toks = []

    def trozo(c, ini, pegado=True):
        if c in _PW_SIGNOS:
            toks.append(_Tok("s", ini, ini + len(c), c))
            return
        m = _PW_PEGADO.match(c) if pegado else None
        if m:      # contraseña:Secreta99 · PASSWORD=Secreta99 · DB_PASSWORD=x · root:x:0:0:…
            toks.append(_Tok("w", ini, ini + len(m.group(1)), m.group(1)))
            toks.append(_Tok("s", ini + m.start(2), ini + m.end(2), m.group(2)))
            if m.group(3):
                trozo(m.group(3), ini + m.start(3), pegado=False)
            return
        a, b = 0, len(c)
        while a < b and c[a] in _PW_DELANTE:
            if c[a] in "¿¡":
                toks.append(_Tok("p", ini + a, ini + a + 1, c[a]))
            a += 1
        while b > a and c[b - 1] in _PW_DETRAS:
            b -= 1
        if a < b:
            ext = b
            while ext < len(c) and c[ext] in "!?":
                ext += 1
            toks.append(_Tok("w", ini + a, ini + b, c[a:b], ini + ext))
        for j in range(b, len(c)):
            if c[j] in ":=":
                toks.append(_Tok("s", ini + j, ini + j + 1, c[j]))
            elif c[j] in ".,;!?…":
                toks.append(_Tok("p", ini + j, ini + j + 1, c[j]))

    for m in _PW_TROZO.finditer(texto):
        if m.group("m"):
            toks.append(_Tok("m", m.start(), m.end(), m.group()))
        elif m.group("q"):
            toks.append(_Tok("q", m.start() + 1, m.end() - 1, m.group()[1:-1]))
        elif m.group("nl"):
            toks.append(_Tok("p", m.start(), m.end(), "\n"))
        else:
            trozo(m.group("c"), m.start())
    frase, abre = 0, False
    for t in toks:
        if t.k == "p" and t.txt in ".;?!¿¡…\n":
            frase, abre = frase + 1, t.txt in "¿¡"      # (¿ ¡ empiezan su frase)
        t.frase, t.abre = frase, abre
    return toks


# Verbos que unen la palabra clave con su valor; los «débiles» (tiene que ser…) solo con un valor que lo parece.
_PW_VERBOS = {"es", "és", "era", "is", "was", "será", "serà", "sería", "seria", "fue", "siendo", "son", "són"}
_PW_VERBOS_DEBILES = {"ser", "sea", "be", "sigui", "fos", "fuera"}
# Palabras que pueden ir entre el verbo y el valor («es ahora X»), entre la palabra clave y el valor («contraseña nueva
# X») y entre el valor y la palabra clave («X es la contraseña», «X como contraseña», «X com a contrasenya»).
_PW_TRAS_VERBO = {"ahora", "ara", "now", "still", "todavía", "todavia", "encara", "también", "tambien", "també", "also",
                  "actualmente", "simplemente", "just", "siempre", "sempre"}
_PW_TRAS_CLAVE = {"nueva", "nuevo", "nova", "nou", "new", "actual", "temporal", "inicial", "provisional", "antigua",
                  "vieja", "antiga", "old", "current", "default"}
_PW_ANTES = {"es", "és", "is", "was", "era", "será", "serà", "fue", "sigue", "siendo", "como", "com", "as", "la", "el",
             "mi", "tu", "su", "my", "your", "the", "nueva", "nova", "new", "actual", "de", "del", "a", "meva", "teva",
             "seva", "nuestra", "our"}
_PW_UNEN = {"es", "és", "is", "was", "era", "será", "serà", "fue", "sigue", "siendo", "como", "com", "as", "de"}
# Delante de un valor, hacen que sea otra cosa («la contraseña de prova1», «para prova1», «for alumne»).
_PW_PREPOSICIONES = {"de", "del", "d", "a", "al", "of", "for", "para", "per", "to", "en", "in", "con", "amb", "with",
                     "usuario", "usuari", "user", "usuaria", "el", "la"}
_PW_POSESIVOS = {"mi", "tu", "su", "my", "your", "meva", "teva", "seva", "nuestra", "vuestra", "our"}
_PW_CUENTA_DE = re.compile(r"(?i)^(?:root|sudo|admin\w*|usuari\w*|user\w*|acceso|accés|acces|wifi|wi-fi|red|xarxa|"
                           r"servidor|server|windows|linux|ubuntu|debian|kali|alumn[eoa]s?|cuenta|compte|correo|mail|"
                           r"ssh|mysql|mariadb|samba|ftp|router|switch|bios|grub|login|sesión|sessió|equipo|pc|máquina|"
                           r"màquina)$")
# Sin comillas, estas no son una contraseña sino el resto de la frase.
_PW_NO_VALOR = set("""que el la lo los las un una unos unas muy más mas no sí si para por de del en y o com molt the a an
to not very that too igual nueva nuevo nova new segura seguro segur secure larga corta llarga curta importante important
correcta correcto incorrecta incorrecto incorrect wrong distinta diferente diferent esta esa este ese aquesta aquest this
vacía vacia buida empty demasiado bastante poco poca mucho mucha massa fuerte forta strong weak débil debil mala malo
buena bueno bona bo cualquier cualquiera qualsevol any mismo misma same mateix mateixa obligatoria obligatori opcional
necesaria fácil facil difícil dificil útil normal temporal falsa nula null none ninguna ninguno cap esto eso aquí aqui
here it le les me te se nos os sus his her their on in at of for with con amb sin sense without también tambien també
also still todavía encara ahora ara now solo sólo només only just cómo como cuál cual what which how qué quina quin
siempre sempre nunca mai never válida valida vàlida valid inválida invalida caducada expired otra otro altra altre other
diferente única unica secreto secret privada privat private mía mia meva tuya teva suya seva mine yours escribe
escríbela introduce introdúcela pon ponla teclea usa cambia cámbiala pídela mira prueba cambiar poner escribir
introducir esa cosa algo something nada nothing res""".split())
_PW_ADJETIVO = re.compile(r"(?:mente|bles?|os[oa]s?|iv[oa]s?|ad[oa]s?|id[oa]s?|antes?|entes?|ic[oa]s?|ori[oa]s?)$")
_PW_INFINITIVO = re.compile(r"(?:ar|er|ir|re)(?:lo|la|le|los|las|les|se|me|te|nos)?$")
_PW_ENCLITICO = re.compile(r"[áéíóú].*(?:la|lo|le|las|los|les|me|te|se|nos)$")
_PW_TECNICO = re.compile(r"(?i)^(?:wpa\d?(?:-\w+)?|wep|aes-?\d*|sha-?\d*|md5|rsa-?\d*|ipv[46]|tls\d*(?:\.\d+)?|ssl\d*|"
                         r"x86(?:_64)?|x64|ext[234]|utf-?8|ntfs|fat32|v?\d+(?:[.,]\d+)+\w*|\d+(?:[a-z]{1,4}|º|ª)|"
                         r"(?:eth|enp|ens|wlan|wlp|eno|lo|br|virbr|vboxnet|docker)\d\w*|[a-z]{1,4}\d{1,2}|"
                         r"\w+\.(?:sh|py|txt|conf|cfg|ini|yaml|yml|json|log|ps1|bat|exe)|"
                         # archivos de claves (PAG-1: «la clave pública es id_rsa.pub» no es una contraseña)
                         r"id_(?:rsa|dsa|ecdsa|ed25519)(?:[-_]sk)?(?:\.pub)?|[\w.-]+\.(?:pub|pem|key|ppk|crt|cer|csr|p12|pfx|"
                         r"der|asc|gpg|kdbx|jks)|authorized_keys2?|known_hosts|"
                         # una clave pública escrita entera («ssh-ed25519 AAAAC3Nza… alumne@pc»): el tipo y el bloque
                         r"(?:sk-)?(?:ssh-(?:rsa|dss|ed25519|ed448)|ecdsa-sha2-nistp\d+)(?:-cert-v01)?(?:@openssh\.com)?|"
                         r"(?:ed25519|ed448|ecdsa|dsa)(?:-sk)?|"      # (el tipo de clave: «la clave ed25519 es…»)
                         r"AAAA[0-9A-Za-z+/]{40,}={0,2}|"
                         # nombres de sistemas y versiones (Windows10, Server2022, Ubuntu22.04, win11)
                         r"(?:ubuntu|windows|win|server|debian|kali|centos|fedora|mint|rocky|alma|rhel|xp|vista)[-_]?\d[\w.]*)$")
_PW_SIGUE = {"y", "i", "and", "pero", "però", "but", "o", "or", "ok", "vale", "gracias", "gràcies", "thanks", "porfa",
             "please", "plis", "pls"}
# Detrás de «clave/clau», lo que dice qué clase de clave es: de cifrado o de una tabla (PAG-1). NO decide solo (S1): una
# clave así puede ser un archivo o una columna («la clave primaria es id_cliente») o una contraseña de verdad («la clave
# ssh es Toor2027»); lo decide el VALOR (`_pw_valor`, `_pw_es_nombre`).
_PW_CLAVE_NO = {"pública", "publica", "pública", "privada", "privat", "privada", "public", "private", "ssh", "rsa", "dsa",
                "ecdsa", "ed25519", "gpg", "pgp", "primaria", "primària", "primary", "foránea", "foranea", "forana",
                "externa", "ajena", "aliena", "foreign", "única", "unica", "única", "compuesta", "composta", "principal",
                "secundaria", "candidata", "simétrica", "simetrica", "asimétrica", "asimetrica", "de cifrado"}
# Lo que dice el alumno que ha tecleado o puesto (1.ª persona: «pongo X», «he escrito X», «I typed X»), y los cambios
# («la cambié a X»). Con una palabra de contraseña en la frase (o en la de al lado), lo que va justo detrás y lo parece
# es la contraseña (SEG-4). En imperativo («pon», «cambia la contraseña a prova1») no: ahí suele ir el usuario.
_PW_TECLEO = {"pongo", "puse", "puesto", "escribo", "escribí", "escribi", "escrito", "tecleo", "tecleé", "teclee",
              "tecleado", "meto", "metí", "meti", "metido", "introduzco", "introduje", "introducido", "uso", "usé", "use",
              "usado", "poso", "posat", "escric", "escrit", "introdueixo", "introduït", "typed", "type", "entered",
              "enter", "put", "used"}
_PW_TECLEO_LEJOS = _PW_TECLEO - {"uso", "usé", "use", "usado", "used", "put", "enter", "type"}
_PW_CAMBIE = {"cambié", "cambie", "cambiado", "cambiada", "canviat", "canviada", "changed", "reset", "actualicé",
              "actualizado", "actualizada"}
_PW_CAMBIA = {"cambia", "cambiar", "canvia", "canviar", "change", "pon", "poner", "posa", "posar", "set", "asigna",
              "asignar", "establece", "establecer"}
_PW_ES_USUARIO = {"usuario", "usuari", "usuaria", "user", "username", "login", "nombre", "name", "nom", "cuenta", "compte",
                  "account"}


def _pw_tipo(low: str) -> str:
    if low in _PW_FUERTES:
        return "fuerte"
    if low in _PW_AMBIGUAS:
        return "ambigua"
    if low in _PW_CORTAS:
        return "corta"
    if low in _PW_CUENTAS:
        return "cuenta"
    if low in ("pwd", "pw") or re.fullmatch(r"\w*password|\w*passwd|[\w.-]*[_.-](?:pwd|pass|pw|contrase(?:ñ|n)a|clave)",
                                            low):
        return "pegada"      # (solo con «=» o «:» detrás: DB_PASSWORD=x, pwd=x)
    return ""


def _pw_fuerte(t: _Tok, cuenta: bool = False) -> bool:
    """¿Parece una contraseña por sí sola? Letras y cifras o signos (Secreta99, P@ssw0rd), no una ruta, una dirección ni
    un nombre técnico (WPA2, SHA256, eth0, 20GB)."""
    v = t.txt
    if t.k != "w" or len(v) < 4 or not any(c.isalpha() for c in v) or _PW_TECNICO.match(v):
        return False
    if v.startswith(("/", "~/", "\\", "http", "www.")) or "://" in v or re.match(r"[A-Za-z]:\\", v) or "@" in v[1:-1] and \
            re.search(r"@[\w-]+\.[a-z]{2,}$", v, re.I):
        return False
    if cuenta:      # sudo: / root: (como lo deja la terminal: «sudo: unable…», «root:x:0:0:…» no son)
        return any(c.isdigit() for c in v) and not re.search(r"[:/]", v)
    return any(c.isdigit() for c in v) or any(not c.isalnum() for c in v)


def _pw_cierra(toks: list[_Tok], j: int) -> bool:
    """¿La palabra j acaba su trozo de frase? (detrás: nada, puntuación, «y», «pero», «gracias»…)"""
    if j + 1 >= len(toks):
        return True
    t = toks[j + 1]
    return t.k in ("p", "m") or t.frase != toks[j].frase or (t.k == "w" and t.low in _PW_SIGUE)


def _pw_debil(toks: list[_Tok], j: int, ambigua: bool = False) -> bool:
    """¿Una palabra sin cifras ni signos puede ser el valor? Solo si acaba la frase (no «es entender el DHCP») y no es
    una palabra corriente de la frase («es muy larga», «es la misma»)."""
    t = toks[j]
    v, low = t.txt, t.low
    if t.k != "w" or len(v) < 3 or low in _PW_NO_VALOR or _pw_tipo(low) or low in _PW_VERBOS | _PW_VERBOS_DEBILES:
        return False
    if v.startswith(("/", "~/", "\\", "http")) or "://" in v or _PW_TECNICO.match(v):
        return False      # (ni una ruta ni un nombre técnico: «la clave del wifi es WPA2-PSK»)
    if v.isalpha() and (_PW_ADJETIVO.search(low) or _PW_ENCLITICO.search(low) or (ambigua and _PW_INFINITIVO.search(low))):
        return False
    return _pw_cierra(toks, j)


def _pw_span(t: _Tok, toks: list[_Tok], j: int, fuerte: bool) -> tuple[int, int]:
    """Lo que se quita: lo de dentro de las comillas, o la palabra con los ! ? pegados si es fuerte y la frase no los
    abre antes con ¡ ¿ («P@ssw0rd!» entera; en «¿es Secreta99?» la ? es de la pregunta)."""
    if t.k == "q" or not fuerte or t.ext == t.fin:
        return t.ini, t.fin
    if t.abre:
        return t.ini, t.fin
    return t.ini, t.ext


def _pw_tras_verbo(toks: list[_Tok], k: int, frase: int, solo_fuerte: bool, ambigua: bool, signo: bool):
    """El valor detrás del verbo (k: lo primero tras él). Si lo primero es una palabra corriente («es igual que el
    usuario: alumne1»), un valor que lo parece un poco más allá (no detrás de «de», «para»…)."""
    n = len(toks)
    while k < n and toks[k].frase == frase and (toks[k].k == "s" or (toks[k].k == "w" and toks[k].low in _PW_TRAS_VERBO)):
        k += 1
    if k >= n or toks[k].frase != frase:
        return None
    t = toks[k]
    if t.k == "m" or t.k == "p":
        return None
    if t.k == "q":
        return t.ini, t.fin
    if _pw_fuerte(t):
        return _pw_span(t, toks, k, True)
    if not solo_fuerte and _pw_debil(toks, k, ambigua):
        return t.ini, t.fin
    if signo and not solo_fuerte and t.low not in _PW_NO_VALOR:      # «contraseña: Secreta 99» (hasta 3 palabras)
        fin = k
        while fin + 1 < n and toks[fin + 1].k == "w" and toks[fin + 1].frase == frase and fin - k < 3:
            fin += 1
        if fin - k < 3 and (fin + 1 >= n or toks[fin + 1].k != "w" or toks[fin + 1].frase != frase):
            return t.ini, toks[fin].fin
        return None
    if t.low not in _PW_NO_VALOR:
        return None
    for j in range(k + 1, min(n, k + 8)):
        u = toks[j]
        if u.frase != frase or u.k == "m":
            return None
        if _pw_fuerte(u) and not (toks[j - 1].k == "w" and toks[j - 1].low in _PW_PREPOSICIONES):
            return _pw_span(u, toks, j, True)
    return None


_PW_NOMBRE = re.compile(r"^[a-zñç]+(?:_[a-zñç]+)+$")      # (id_cliente, id_curso: el nombre de una columna)


def _pw_es_nombre(toks: list[_Tok], r) -> bool:
    """¿El valor hallado (r) es el nombre de una columna o de un campo (id_cliente: minúsculas unidas con «_», sin cifras
    ni signos)? Es lo que va detrás de «la clave primaria/foránea es…»; una contraseña lleva cifras o signos."""
    v = next((t for t in toks if t.ini == r[0] and t.k in ("w", "q")), None)
    return v is not None and v.k == "w" and bool(_PW_NOMBRE.match(v.txt))


def _pw_valor(toks: list[_Tok], i: int):
    """El (inicio, fin) del valor de la palabra clave toks[i], o None. Con «clave/clau» y su clase detrás («clave ssh»,
    «clau privada», «clave primaria»), lo decide el valor, no la palabra (S1): un archivo de claves, una ruta o una clave
    pública no lo son (ya lo descartan `_PW_TECNICO` y `_pw_fuerte`), el nombre de una columna tampoco; una contraseña
    de verdad («la clave ssh es Toor2027», «la clau privada és Frase2027!») sí, y se quita."""
    r = _pw_valor_crudo(toks, i)
    sig = toks[i + 1] if i + 1 < len(toks) else None
    if r and _pw_tipo(toks[i].low) == "ambigua" and sig is not None and sig.k == "w" and sig.low in _PW_CLAVE_NO and \
            _pw_es_nombre(toks, r):
        return None
    return r


def _pw_valor_crudo(toks: list[_Tok], i: int):
    """El (inicio, fin) del valor de la palabra clave toks[i], o None (sin mirar la clase de clave: `_pw_valor`)."""
    n, t0 = len(toks), toks[i]
    tipo, frase = _pw_tipo(t0.low), t0.frase
    sig = toks[i + 1] if i + 1 < n else None
    if tipo in ("corta", "pegada", "cuenta"):
        if sig is None or sig.frase != frase:
            return None
        solo_fuerte = False
        if tipo == "corta" and sig.k == "w" and sig.low in ("de", "del", "d") and i + 3 < n:
            # «la pass del wifi es X», «la pass de root: X» (con «de …» en medio, solo un valor que lo parece)
            j = i + 2 + (1 if toks[i + 2].k == "w" and toks[i + 2].low in ("la", "el", "l") else 0)
            if j + 1 < n and toks[j].k == "w" and toks[j + 1].frase == frase and \
                    (toks[j + 1].k == "s" or (toks[j + 1].k == "w" and toks[j + 1].low in ("es", "és", "is", "era"))):
                i, sig, solo_fuerte = j, toks[j + 1], True
        es_verbo = sig.k == "s" or (tipo != "pegada" and sig.k == "w" and sig.low in ("es", "és", "is", "era", "was"))
        if tipo == "pegada" and not (sig.k == "s" and sig.txt in ":="):
            return None
        if not es_verbo:
            return None
        k = i + 2
        while k < n and toks[k].k == "s":
            k += 1
        if k >= n or toks[k].frase != frase:
            return None
        v = toks[k]
        if tipo == "cuenta":
            return (v.ini, v.fin) if v.k == "w" and _pw_fuerte(v, cuenta=True) else None
        if v.k == "q":
            return v.ini, v.fin
        if v.k == "w" and _pw_fuerte(v):
            return _pw_span(v, toks, k, True)
        if v.k == "w" and not solo_fuerte and _pw_debil(toks, k):
            return v.ini, v.fin
        return None
    ambigua = tipo == "ambigua"
    antes = toks[i - 1] if i else None
    contexto = not ambigua or (antes is not None and antes.k == "w" and antes.low in _PW_POSESIVOS)
    if ambigua and sig is not None and sig.k == "w" and sig.low in ("de", "del", "d") and i + 2 < n and \
            toks[i + 2].k == "w" and _PW_CUENTA_DE.match(toks[i + 2].txt):
        contexto = True      # «la clave de root es toor», «la clau del wifi és casa»
    if ambigua and sig is not None and sig.k == "w" and _PW_CUENTA_DE.match(re.sub(r"^d'", "", sig.low)):
        contexto = True      # «la clau d'accés és…»
    # entre comillas justo detrás: «la contraseña 'Hola Secreta99'», «contraseña: "x y"», «mi contraseña, "x"»
    k = i + 1
    while k < n and (toks[k].k == "s" or (toks[k].k == "p" and toks[k].txt == ",")):
        k += 1
    if k < n and toks[k].k == "q" and toks[k].frase == frase:
        return toks[k].ini, toks[k].fin
    # en el renglón de abajo: «Contraseña:\nSecreta99», «Contraseña nueva:\n"x y"»
    k = i + 1
    while k < n and toks[k].k == "w" and toks[k].low in _PW_TRAS_CLAVE and k - i <= 2:
        k += 1
    if k + 2 < n and toks[k].k == "s" and toks[k + 1].k == "p" and toks[k + 1].txt == "\n" and toks[k + 2].k in ("w", "q"):
        v = toks[k + 2]
        if v.k == "q" or _pw_fuerte(v):
            return _pw_span(v, toks, k + 2, v.k == "w")
        fin = k + 2      # el renglón entero, si es corto (hasta 3 palabras): «Contraseña nueva:\nHola Mundo»
        while fin + 1 < n and toks[fin + 1].k == "w" and toks[fin + 1].frase == v.frase:
            fin += 1
        solo = fin + 1 >= n or (toks[fin + 1].k == "p" and toks[fin + 1].txt == "\n")
        if solo and fin - (k + 2) < 3 and v.low not in _PW_NO_VALOR and not _PW_TECNICO.match(v.txt) and \
                len(toks[fin].txt) + fin - k >= 4 and not v.txt.startswith(("/", "~/", "\\", "http")):
            return v.ini, toks[fin].fin
    # el verbo hasta 8 palabras más allá: «la contraseña que puse en el servidor es X», «contraseña -> X»
    palabras, j = 0, i + 1
    while j < n and toks[j].frase == frase:
        t = toks[j]
        if t.k == "s" or (t.k == "w" and (t.low in _PW_VERBOS or t.low in _PW_VERBOS_DEBILES)):
            solo_fuerte = palabras > 4 or (t.k == "w" and t.low in _PW_VERBOS_DEBILES) or not contexto
            r = _pw_tras_verbo(toks, j + 1, frase, solo_fuerte, ambigua, t.k == "s" and palabras == 0)
            if r:
                return r
            break
        if t.k in ("m", "q"):
            break
        if t.k == "w":
            palabras += 1
            if palabras > 8:
                break
        j += 1
    if t0.low == "passwd":      # «sudo passwd prova1» es la orden, no la contraseña
        return None
    # sin verbo, un valor que lo parece justo detrás: «contraseña Secreta99», «la contraseña nueva Secreta99»,
    # «mi contraseña, Secreta99, no funciona»
    k = i + 1
    while k < n and toks[k].frase == frase and (toks[k].k == "s" or (toks[k].k == "p" and toks[k].txt == ",") or
                                                (toks[k].k == "w" and toks[k].low in _PW_TRAS_CLAVE) and k - i <= 3):
        k += 1
    if k < n and toks[k].frase == frase and toks[k].k == "w" and _pw_fuerte(toks[k]) and \
            not (toks[k - 1].k == "w" and toks[k - 1].low in _PW_PREPOSICIONES):
        return _pw_span(toks[k], toks, k, True)
    # «usuario alumne, contraseña alumne»
    if not ambigua and sig is not None and sig.k == "w" and sig.frase == frase and _pw_debil(toks, i + 1):
        for j in range(max(0, i - 5), i - 1):
            if toks[j].k == "w" and toks[j].low in ("usuario", "usuari", "user", "usuaria", "login") and \
                    toks[j].frase == frase and toks[j + 1].k == "w":
                return sig.ini, sig.fin
    # el valor delante: «Secreta99 es la contraseña», «he puesto Secreta99 como contraseña», «X com a contrasenya»
    j, unen = i - 1, False
    while j >= 0 and toks[j].frase == frase and toks[j].k == "w" and toks[j].low in _PW_ANTES and i - j <= 5:
        unen = unen or toks[j].low in _PW_UNEN
        j -= 1
    if unen and j >= 0 and toks[j].frase == frase and (toks[j].k == "q" or _pw_fuerte(toks[j])) and \
            not (j > 0 and toks[j - 1].k == "w" and toks[j - 1].low in _PW_PREPOSICIONES):
        return _pw_span(toks[j], toks, j, True) if toks[j].k == "w" else (toks[j].ini, toks[j].fin)
    return None


def _pw_es_usuario(toks: list[_Tok], j: int) -> bool:
    """¿La palabra j es un nombre de usuario? («usuario prova1», «user: alumne», «prova1 como usuario»)"""
    a = j - 1
    while a >= 0 and toks[a].k == "s":
        a -= 1
    if a >= 0 and toks[a].k == "w" and toks[a].low in _PW_ES_USUARIO:
        return True
    return (j + 2 < len(toks) and toks[j + 1].k == "w" and toks[j + 1].low in ("como", "com", "as", "de") and
            toks[j + 2].k == "w" and toks[j + 2].low in _PW_ES_USUARIO)


def _pw_tecleados(toks: list[_Tok]) -> list[tuple[int, int]]:
    """Los valores que el alumno dice haber tecleado o puesto («sudo pide contraseña y pongo X», «escribo X cuando pide la
    contraseña», «he escrito X y no entra»), o a los que la cambió («la cambié a X», «la he cambiado por X»), en una frase
    con una palabra de contraseña (o justo al lado, para «escribo», «pongo»…). Solo valores que lo parecen (letras y
    cifras o signos), que no son un nombre técnico ni un usuario."""
    con_clave = {t.frase for t in toks if t.k == "w" and _pw_tipo(t.low) in ("fuerte", "corta")}
    if not con_clave:
        return []
    out, n = [], len(toks)
    for j, t in enumerate(toks):
        if t.k != "w":
            continue
        cerca = t.frase in con_clave
        lejos = t.frase - 1 in con_clave or t.frase + 1 in con_clave
        k = None
        if t.low in _PW_TECLEO and (cerca or (lejos and t.low in _PW_TECLEO_LEJOS)):
            k = j + 1
            while k < n and toks[k].k == "w" and toks[k].low in ("la", "el", "lo", "le", "de", "the", "my", "mi", "otra",
                                                                 "otro", "ahora", "ara", "now", "solo", "sólo", "just") \
                    and k - j <= 2:
                k += 1
        elif (t.low in _PW_CAMBIE or t.low in _PW_CAMBIA) and cerca and \
                not (j > 0 and toks[j - 1].k == "w" and toks[j - 1].low in ("le", "les", "li")):
            # «la cambié a X», «he cambiado la contraseña por X», «cambia la contraseña de prova1 a X» (no «le cambié la
            # contraseña a prova1» ni «cambia la contraseña a prova1»: ahí «a prova1» es el usuario)
            de_alguien = False
            for a in range(j + 1, min(n, j + 8)):
                if toks[a].frase != t.frase or toks[a].k not in ("w", "s"):
                    break
                if toks[a].k == "w" and toks[a].low in ("de", "del", "for", "of") and a + 1 < n and toks[a + 1].k == "w":
                    de_alguien = True
                if toks[a].k == "w" and toks[a].low in ("a", "por", "to", "per") and a + 1 < n:
                    if t.low in _PW_CAMBIE or de_alguien:
                        k = a + 1
                    break
        if k is None or k >= n or toks[k].frase != t.frase:
            continue
        v = toks[k]
        if k + 1 < n and toks[k + 1].k == "w" and toks[k + 1].low in _PW_PREPOSICIONES - {"usuario", "usuari", "user",
                                                                                          "usuaria", "el", "la"} and \
                not any(u.k == "w" and _pw_tipo(u.low) == "fuerte" for u in toks[k + 2:k + 5]):
            continue      # «puse prova1 en el grupo», «uso prova1 para entrar» (sí: «pongo X en la contraseña»)
        if v.k == "q":
            out.append((v.ini, v.fin))
        elif _pw_fuerte(v) and not _pw_es_usuario(toks, k):
            out.append(_pw_span(v, toks, k, True))
    return out


def _pw_repetidos(texto: str, toks: list[_Tok], trozos: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Las demás veces que sale en el texto un valor ya encontrado («la contraseña es X. He escrito X y no entra»,
    «… es X, o sea X»), salvo donde es un nombre de usuario («usuario alumne, contraseña alumne»)."""
    valores = {texto[a:b] for a, b in trozos if b - a >= 3}
    valores -= {CONTRASENA_QUITADA, CLAVE_QUITADA}
    if not valores:
        return []
    ya = set(trozos)
    out = []
    for j, t in enumerate(toks):
        if t.k not in ("w", "q"):
            continue
        for fin in (t.fin, t.ext):
            if texto[t.ini:fin] in valores and (t.ini, fin) not in ya and not _pw_es_usuario(toks, j):
                out.append((t.ini, fin))
                break
    largos = [v for v in valores if " " in v and len(v) <= 80][:20]      # («contraseña: Secreta 99», varias palabras)
    for v in largos:
        for m in re.finditer(r"(?<![\w])" + re.escape(v) + r"(?![\w])", texto):
            if (m.start(), m.end()) not in ya:
                out.append((m.start(), m.end()))
    return out


def _valores_contrasena(texto: str) -> list[tuple[int, int]]:
    """Dónde está (inicio, fin) el valor de cada contraseña del texto, en orden y sin solaparse. Se lee palabra a palabra
    (`_pw_valor`): la palabra clave (contraseña, contrasenya, password, passwd, clave/clau con un valor que lo parece,
    pass/contra con el verbo detrás, sudo:/root: con cifras, DB_PASSWORD=, pwd=) y el valor detrás del verbo (es, és, is,
    era, será, siendo, :, =, ->), justo detrás, o delante («X es la contraseña», «X como contraseña»). Los que ya son
    «(contraseña quitada)» de una pasada anterior no cuentan (se quita hasta 3 veces seguidas: la página, el servidor y el
    agente; tiene que quedar igual). Una frase normal con «la clave es entender…» no es una contraseña."""
    toks = _pw_trocear(texto)
    trozos = []
    for i, t in enumerate(toks):
        if t.k == "w" and _pw_tipo(t.low):
            r = _pw_valor(toks, i)
            if r and r[1] > r[0]:
                trozos.append(r)
    trozos += _pw_tecleados(toks)
    trozos += _pw_repetidos(texto, toks, trozos)
    out, hasta = [], -1
    for ini, fin in sorted(set(trozos)):
        if ini >= hasta:
            hasta = fin
            ya = texto.startswith(CONTRASENA_QUITADA, ini) or texto.startswith(CLAVE_QUITADA, ini)
            clave_api = any(rx.search(texto[ini:fin]) for _, rx in RE_CLAVES)      # («la clave nvapi-…»: de quitar_claves)
            if not ya and not clave_api:
                out.append((ini, fin))
    return out


def contrasena_en_texto(texto: str) -> bool:
    """¿El texto dice una contraseña («mi contraseña es X», «la contraseña de sudo es X», «my password is X»,
    «contraseña X1234», «pwd=X», «X es la contraseña»…)? Con `_valores_contrasena`."""
    return bool(_valores_contrasena(str(texto or "")))


def quitar_contrasenas(texto: str) -> str:
    """El texto con el valor de cada contraseña (entre comillas, entero) cambiado por «(contraseña quitada)»."""
    texto = str(texto or "")
    out, pos = [], 0
    for ini, fin in _valores_contrasena(texto):
        out += [texto[pos:ini], CONTRASENA_QUITADA]
        pos = fin
    return "".join(out) + texto[pos:]


def clave_api(texto: str) -> list[tuple[str, str]]:
    """Las claves de API del texto, en orden de aparición: [("nvidia"|"gemini"|"otra", clave)]."""
    texto, halladas = str(texto or ""), []
    for tipo, rx in RE_CLAVES:
        halladas += [(m.start(), m.end(), tipo, m.group(0)) for m in rx.finditer(texto)]
    out, hasta = [], -1
    for ini, fin, tipo, clave in sorted(halladas):
        if ini >= hasta:      # (una clave dentro de otra no cuenta dos veces)
            out.append((tipo, clave))
            hasta = fin
    return out


def quitar_fichas(texto: str, amplio: bool = False) -> str:
    """El texto sin fichas ni claves de otros servicios (RE_FICHAS, «token=a1b2c3d4…», «usuario:clave@sitio»), cada una
    cambiada por «(clave quitada)». Con `amplio` (lo leído en el ordenador de la persona, que va a su servicio de IA):
    además, cualquier «nombre_con_clave = valor» («SECRET_KEY = 'x'», «token: letmein», «clave_wifi: …»)."""
    s = str(texto or "")
    for rx in RE_FICHAS + (_FICHAS_AMPLIAS if amplio else ()):
        s = rx.sub(CLAVE_QUITADA, s)
    if amplio:
        s = _FICHA_AMPLIA.sub(lambda m: m.group(1) + CLAVE_QUITADA, s)
        s = _PEM_SUELTA.sub(CLAVE_QUITADA, s)
        s = _TARJETA.sub(lambda m: CLAVE_QUITADA if _luhn(m.group(0)) else m.group(0), s)
    s = _FICHA_CAMPO.sub(lambda m: m.group(1) + CLAVE_QUITADA, s)
    return _URL_CON_CLAVE.sub(lambda m: m.group(1) + CLAVE_QUITADA + m.group(3), s)


def quitar_claves(texto: str) -> str:
    """El texto con cada clave de API (de los motores, RE_CLAVES, y de otros servicios, `quitar_fichas`) cambiada por
    «(clave quitada)»."""
    texto = str(texto or "")
    for _, rx in RE_CLAVES:
        texto = rx.sub(CLAVE_QUITADA, texto)
    return quitar_fichas(texto)
