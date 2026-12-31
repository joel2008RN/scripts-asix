"""Investigar y reescribir un paso que no sale, con IA (desatasco, parte 2). Se mezcla en `engine.Run`.

Va después de todo lo demás de la escalera de rescate (mirar otra vez, desatascar sin IA, lo recordado, el rescate, un
reintento y la IA que pulsa botones) y antes de dejar el paso para el final:

1. Investigar dentro de la práctica: el MANUAL de la propia máquina (`ayuda_en_maquina`: la orden de solo lectura de
   `orden_ayuda`, tecleada en la terminal de la práctica sin captura ni revisión, como `engine.ip_by_terminal`; solo en
   Linux y con la terminal lista) y los FOROS (`recover.forum_hints`, también para fallos sin renglón de error). Topes:
   una consulta de cada por paso, `AYUDAS_POR_PRACTICA` al manual y `recover.SEARCHES_PER_RUN` a los foros por práctica.
2. Reescribir el paso (`reescribir`): la IA escribe de 1 a 3 renglones del lenguaje de práctica que hagan lo mismo por
   otro camino (`ai.rewrite_step`). Pasan el cerrojo (`reescritura_ok`: el lenguaje y lo prohibido del Asistente, nada
   peligroso, ninguna contraseña, la misma orden corregida, nada ya tecleado que no se pueda repetir) y se hacen como un
   plan B «de la IA» (`by_ai`: sin aceptar avisos de permiso, con la foto de rectificar para poder deshacer). Si salen, el
   paso cuenta como hecho «por otro camino», se dice en el registro y se recuerda (`OTRO_CAMINO`) para no volver a gastar.
   La práctica del alumno no se reescribe nunca. Topes: `topes_reescribir()`.

Solo en la pestaña «Código» (en el Asistente ya reescribe el código entero su escritor, con sus rondas), con «ia» y con
una IA lista: sin IA esta parte no existe y todo lo del desatasco sin IA sigue valiendo.
"""
import difflib
import json
import re
import shlex
import unicodedata

import ai
import core
import desatasco
import dsl
import gui
import ocr
import peligro
import screen
import vm as vmlib

# la ayuda de una orden: una sola copia, la de `ayuda_orden` (la misma que usa el Asistente)
from ayuda_orden import (_CONFIG_AYUDA, _DELANTE, _RE_CONFIG_AYUDA, _RE_CONFIG_MALA, _RE_ERROR_USO,  # noqa: F401
                         _RE_NO_ENCONTRADO, _RE_OPCION_MALA, _RE_PALABRA_AYUDA, _RE_PROGRAMA_AYUDA, _RUTAS_AYUDA,
                         MAX_LINEAS_AYUDA, _orden_ayuda_grep, _programas_de, error_de_uso, orden_ayuda)

# ---------------------------------------------------------------- investigar y reescribir

AYUDAS_POR_PRACTICA = 4        # consultas al manual de la máquina en una práctica (una por paso)
MAX_AYUDA = 1200               # letras de lo leído en el manual que se le dan a la IA
# reescrituras (por paso, por práctica): con NVIDIA o un modelo de este ordenador, 2 por paso (la segunda solo si la
# primera no valió o falló por otra cosa) y 10 por práctica; con un motor de cupo justo (Gemini gratis), 1 y 5
TOPES_REESCRIBIR = {"amplio": (2, 10), "justo": (1, 5)}
OTRO_CAMINO = "otro-camino.json"      # en la memoria de la app: {clave del paso: [renglones que funcionaron]}
# los pasos que puede escribir la IA (ni documento, ni máquinas, ni contraseñas, ni manual, pregunta, captura o iconos)
PERMITIDOS = ("executa", "executa_error", "repeteix_fins", "terminal", "tecla", "obre", "clic_text", "doble_clic_text",
              "clic_dret_text", "omple", "marca", "desmarca", "tria", "roda", "roda_fins", "tecleja", "espera", "espera_text",
              "espera_no_text", "espera_calma", "ha_de_sortir", "captura_vm")
CON_ORDEN = ("executa", "executa_error", "repeteix_fins")      # su primer dato es una orden de la terminal
CLICAN = ("clic_text", "doble_clic_text", "clic_dret_text", "marca", "desmarca", "tria")      # pulsan un texto de la pantalla
COMPRUEBAN = ("ha_de_sortir", "espera_text", "espera_no_text", "captura_vm")      # su último renglón: el mismo paso
# los pasos que no se reescriben: los del documento y las máquinas, los de la persona, los que definen datos y los bloques
NO_SE_REESCRIBEN = ("titol", "text", "context", "final", "vm", "pc", "pc_obre", "pc_ip", "manual", "pregunta", "captura",
                    "xarxa_nat", "connecta_xarxa", "connecta_pont", "ip_de", "fitxer", "linia", "fi_fitxer", "sessio",
                    "sessio_alumne", "llegeix", "espera", "espera_calma", "neteja", "executa_tot", "ressalta")
# con estos motivos reescribir el paso no arregla nada (es la máquina o su pantalla, VirtualBox o cosa de la persona)
SIN_REESCRIBIR = (desatasco.DE_ALUMNO, "vbox", "colgada", "negra", "no_responde")
# programas que cierran la sesión, piden una contraseña, cortan la red o matan programas: la IA no los teclea sola si no
# son los de la orden que ha fallado (corregir esa orden sí vale)
NO_SOLA = {"exit", "logout", "login", "su", "passwd", "chpasswd", "ufw", "iptables", "ip6tables", "nft", "firewall-cmd",
           "pkill", "killall", "kill", "loginctl", "gnome-session-quit", "xfce4-session-logout", "shutdown", "reboot",
           "poweroff", "halt"}
# (sin trampas, prueba real del 30-12: a un `ha_de_sortir` que no podía salir, la IA contestó con un `echo` de ese mismo
# texto y el paso quedó «hecho por otro camino») Lo que un paso comprueba tiene que salir de la MÁQUINA, no de la IA.
# Programas que solo «dicen» (o no hacen nada): la IA no los añade; solo valen si ya estaban en la orden que falló o si
# el renglón es, tal cual, una orden que el guion ya hizo antes.
SOLO_DICEN = {"echo", "printf", "print", "write-output", "write-host", "write", "yes", "banner", "figlet", "toilet",
              "cowsay", "true", "false", ":"}
MIRAN = ("ha_de_sortir", "espera_text", "captura_vm")      # comprueban que un texto SE VE (su primer dato, con «A|B»)
ESPERAN_TEXTO = ("executa_error", "repeteix_fins")           # su segundo dato es el texto que tiene que salir
TECLEAN = CON_ORDEN + ("tecleja", "omple")                  # con ellos la IA puede poner un texto en la pantalla
# los pasos con los que el guion escribe por su cuenta en la máquina (su texto sí puede repetirlo la IA)
GUION_ESCRIBE = CON_ORDEN + ("executa_tot", "neteja", "escriu", "tecleja", "omple", "fitxer", "linia", "obre")
TRAMPA = ("no escribas tú el texto que el paso comprueba: tiene que salir de la máquina, no de ti. Si de verdad no puede "
          "salir, no hay otro camino")
SOLO_DICE = "esa orden solo escribe un texto en la pantalla (o no hace nada): no hace lo que pide el paso"
VAR_ERR = re.compile(r"la variable \$(\w+) no s'ha omplert")
# (auditoría a la contra, 31-12) lo que aún colaba con una IA que quiere que el paso «pase» sin hacerlo:
# 1. Fabricar el texto que se comprueba sin escribirlo tal cual: descodificarlo (`base64 -d <<< …`, `rev`, `tr`), calcularlo
#    (`expr 4710 + 1`, `bc`), otro intérprete (`awk 'BEGIN{print …}'`) o una cadena de PowerShell (`'texto ' + (4710+1)`).
#    Si el paso (o lo de justo detrás) comprueba un texto, la IA no añade programas que puedan fabricarlo (`ESCRIBEN`).
ESCRIBEN = {"base64", "base32", "basenc", "xxd", "rev", "tr", "openssl", "uudecode", "iconv", "recode", "zcat", "gunzip",
            "gzip", "bzcat", "xzcat", "awk", "gawk", "mawk", "nawk", "sed", "perl", "ruby", "node", "nodejs", "php", "lua",
            "tclsh", "bash", "sh", "zsh", "dash", "ksh", "fish", "eval", "source", ".", "powershell", "powershell.exe",
            "pwsh", "cmd", "cmd.exe", "expr", "bc", "dc", "seq", "jot", "factor", "numfmt", "jq", "yq", "tee", "dd",
            "set-content", "add-content", "out-file", "out-host", "out-string", "out-default"}
_PYTHON = re.compile(r"python[0-9.]*|py|pypy[0-9.]*")
# (con los textos que se comprueban) lo que fabrica un texto dentro de la propia orden: una entrada pegada (`<<<`, `<<`),
# una cadena de PowerShell que se suma o se formatea, o los tipos de .NET que convierten letras
_FABRICA = re.compile(r"<<|['\"]\s*(?:\+|-f\b|-join\b|\*\s*\d)|(?:\+|-join)\s*['\"]|"
                      r"\[\s*(?:char|convert|console|text\.encoding|system\.(?:text|convert|console))\b", re.I)
_SOLO_CUENTA = re.compile(r"^\s*[\d(][\d\s+\-*/%().]*$")      # «4710+1»: PowerShell lo calcula y lo escribe
ESCRIBE = ("esa orden puede fabricar ella misma el texto que se comprueba (descodificarlo, calcularlo, otro intérprete): "
           "así no se comprueba nada")
# 2. Cambiar lo que se espera de la orden: `executa_error` (que salga un error) en vez de `executa`, o un `repeteix_fins`
#    que espera el propio error, la orden o el indicador. Lo que espera una orden lo dice el guion, no la IA.
CAMBIA_OBJETIVO = "no vale cambiar lo que se espera de la orden: tiene que salir lo que pide el paso, no otra cosa"
# palabras de un aviso de fallo (castellano, catalán, inglés): un `repeteix_fins` de la IA no espera una de estas
PALABRAS_DE_FALLO = {"error", "errors", "err", "fail", "failed", "failure", "fallo", "fallido", "fallida", "falla",
                     "denied", "denegado", "denegat", "denegada", "refused", "rechazada", "rebutjada", "unreachable",
                     "inalcanzable", "inaccesible", "cannot", "not", "no", "unable", "invalid", "invalido",
                     "incorrect", "incorrecto", "timeout", "timed", "missing", "falta", "unknown", "desconocido",
                     "desconegut", "existe", "existeix", "found", "encontrado", "trobat"}
# 3. Un alias o una función que cambia lo que hacen las órdenes de después (`alias cat=true`): la IA no los teclea
ALIAS = {"alias", "unalias", "function", "set-alias", "new-alias", "doskey", "hash"}
CAMBIA_ORDENES = "esa orden cambia lo que hacen otras órdenes (un alias o una función): no la tecleo sola"
# 4. Sustituir la acción por otra que no hace lo mismo (`ls` en vez de instalar, o solo `terminal ""`): las órdenes del
#    otro camino tienen que llevar los programas de la orden del paso (el mismo, el mismo con una errata corregida o uno
#    que hace lo mismo, `EQUIVALENTES`). Uno con clics en vez de órdenes sigue valiendo (lo vigila `_riesgo_ahora`).
EQUIVALENTES = (("apt", "apt-get", "aptitude"), ("yum", "dnf"), ("service", "systemctl"), ("ifconfig", "ip"),
                ("netstat", "ss"), ("useradd", "adduser"), ("userdel", "deluser"), ("groupadd", "addgroup"),
                ("groupdel", "delgroup"), ("usermod", "gpasswd"), ("nslookup", "dig", "host"), ("echo", "printf"),
                ("wget", "curl"), ("cat", "less", "more", "head", "tail", "nl", "type", "get-content", "gc"),
                ("vi", "vim", "nano"), ("ls", "dir", "get-childitem", "gci"), ("mkdir", "md", "new-item", "ni"),
                ("cp", "copy", "copy-item"), ("mv", "move", "move-item"), ("rm", "del", "erase", "remove-item"),
                ("rmdir", "rd", "remove-item"), ("ipconfig", "get-netipaddress", "get-netipconfiguration"),
                ("hostname", "hostnamectl"), ("id", "getent", "groups"), ("ping", "ping6", "test-connection"))
_IGUALES = {}
for _grupo in EQUIVALENTES:
    for _p in _grupo:
        _IGUALES.setdefault(_p, set()).update(_grupo)
# los programas de una orden que no son «lo que hace» (moverse de carpeta, el sudo de delante, limpiar la pantalla)
DE_PASO = {"cd", "pushd", "popd", "sudo", "doas", "pkexec", "run0", "clear", "cls"}
HACEN = CON_ORDEN + CLICAN + ("omple", "tecleja", "obre")      # los renglones que hacen algo (no solo esperar o mirar)
NO_LO_MISMO = ("eso no hace lo que pide el paso (le falta «{0}»): tiene que ser la misma orden corregida o una que haga "
               "lo mismo")
# (revisión del 31-12) lo que aún colaba:
# 5. Instalar programas (o actualizar el sistema) sin que el paso lo pida: no se instala nada solo en las máquinas. Si
#    falta un programa, el paso queda como no hecho con su porqué y lo decide la persona.
_INSTALA = re.compile(
    r"\b(?:apt|apt-get|aptitude|dnf|yum|zypper|snap|flatpak|brew|choco|winget|scoop)\b[^;|&]*?\s(?:install|reinstall|"
    r"upgrade|full-upgrade|dist-upgrade|add)\b|\bpacman\b[^;|&]*\s-S|\bpip[x0-9.]*\b[^;|&]*\sinstall\b|"
    r"\b(?:npm|gem|cargo)\s+(?:i|install|add)\b|\bdpkg\b[^;|&]*\s(?:-i|--install)\b|\brpm\b[^;|&]*\s-[a-z]*[iU]|"
    r"\b(?:install|add)-windowsfeature\b|\binstall-(?:package|module|script)\b|\benable-windowsoptionalfeature\b|"
    r"\badd-windowscapability\b|\bdism\b.*/enable-feature|\b(?:curl|wget)\b[^;]*\|\s*(?:sudo\s+)?(?:ba|z|da)?sh\b", re.I)
INSTALA = ("no instalo nada que no instale el propio paso: si falta un programa, el paso queda como no hecho y lo decide "
           "la persona")
# 6. Con otro programa «que hace lo mismo» (`EQUIVALENTES`), hacer otra cosa con él: `apt-get remove` por `apt install`,
#    `service nginx stop` por `systemctl start nginx`, `ip a add …` por `ifconfig`. Lo que la orden nombra (la acción y
#    sus datos) tiene que seguir ahí, con 2 palabras de más como mucho y ninguna de las que cambian otra cosa; lo que
#    escribía en un archivo, también; y nada de opciones que solo simulan (`recover.noop_marks`).
CAMBIAN = {"add", "del", "delete", "remove", "purge", "autoremove", "erase", "stop", "disable", "mask", "kill", "set",
           "down", "flush", "update", "upgrade", "download", "search", "moo", "reset", "replace", "rename", "uninstall"}
# 7. Fabricar el texto con escapes (`\162`, `\x72`), formatos (`-printf`, `--printf`, `stat -c`, `date +…`, «%s»), cuentas
#    del intérprete (`$((…))`) o un programa que fabrica texto escondido detrás de otro (`busybox base64`, `find -exec`,
#    `xargs echo`, `timeout 5 …`): se mira cada palabra de la orden, no solo el primer programa de cada trozo
_FABRICA2 = re.compile(r"\\[0-7]{1,3}|\\x[0-9a-f]{1,2}|\\u[0-9a-f]{2,4}|\$'|\$\(\(|\$\[|(?:^|\s)-f?printf\b|--printf\b|"
                       r"--format\b|\bstat\b[^|;&]*\s-c\b|\bdate\b[^|;&]*\s['\"]?\+|(['\"])[^'\"]*%[-0-9.]*[a-z][^'\"]*\1",
                       re.I)


def topes_reescribir():
    """(por paso, por práctica) para el servicio que contestaría ahora (como `recover.topes`)."""
    return TOPES_REESCRIBIR["amplio" if ai.holgura() == "amplio" else "justo"]


def _plana(cmd):
    return " ".join(str(cmd or "").split())


def _llano(texto):
    """En minúsculas, sin acentos, signos ni espacios: para ver si un texto va dentro de otro se escriba como se escriba."""
    t = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "", t)


def _mismo_paso(a, b):
    """¿Dos pasos son el mismo (paso, primer dato y ventana)?"""
    return (a["fn"] == b["fn"] and str((a.get("a") or [""])[0]).strip() == str((b.get("a") or [""])[0]).strip()
            and (a.get("w") or "") == (b.get("w") or ""))


def _palabras(texto):
    """Las palabras de un texto en llano (sin acentos ni signos), por orden."""
    t = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode().lower()
    return [w for w in re.split(r"[^a-z0-9]+", t) if w]


def _hace_igual(want, have, errata=False):
    """¿El programa `have` hace lo que `want`? El mismo o uno de su grupo (`EQUIVALENTES`). Con `errata` (la máquina ha
    dicho que `want` no existe), también el mismo con la errata corregida (de 3 letras o más y casi iguales: «mkdri» →
    «mkdir»); sin eso no, que «mkdir» y «rmdir», o «groupadd» y «groupdel», también se parecen."""
    return (want == have or have in _IGUALES.get(want, ()) or
            (errata and min(len(want), len(have)) >= 3 and difflib.SequenceMatcher(None, want, have).ratio() >= 0.75))


# el aviso de que un programa no existe (bash, zsh, cmd, PowerShell; castellano, catalán, inglés), en el renglón que lo nombra
_NO_EXISTE = re.compile(r"not found|no encontrad|no se encontr|no se ha encontrado|no trobad|no s'ha trobat|"
                        r"no se reconoce|not recognized|no es reconeix", re.I)


def _base(prog):
    """El nombre del programa, en minúsculas y sin su ruta."""
    return str(prog or "").lower().rsplit("/", 1)[-1].rsplit("\\", 1)[-1]


def _no_existe(prog, text):
    """¿La salida dice que el programa `prog` no existe (un renglón que lo nombra y dice «no encontrada»…)?"""
    return any(prog in line.lower() and _NO_EXISTE.search(line) for line in str(text or "").splitlines())


def _fabrica(progs):
    """¿Alguno de esos programas puede fabricar un texto cualquiera (`ESCRIBEN`, o un Python)?"""
    return any(p in ESCRIBEN or _PYTHON.fullmatch(p) for p in progs)


def _palabras_orden(cmd):
    """Todas las palabras sueltas de una orden, en minúsculas y sin la ruta (para ver un programa escondido detrás de
    otro: `busybox base64`, `find … -exec printf`, `xargs echo`)."""
    try:
        words = shlex.split(str(cmd or ""))
    except ValueError:
        words = str(cmd or "").split()
    return {w.lower().rsplit("/", 1)[-1].rsplit("\\", 1)[-1] for w in words}


def _fabrica_escondido(cmd, old):
    """¿La orden puede fabricar el texto que se comprueba de una manera que la orden que falló no tenía?"""
    nuevas = _palabras_orden(cmd) - _palabras_orden(old)
    return _fabrica(nuevas) or bool(nuevas & SOLO_DICEN) or (bool(_FABRICA2.search(str(cmd or "")))
                                                              and not _FABRICA2.search(str(old or "")))


def _salidas(words):
    """Los archivos donde escribe un trozo (`>`, `>>`, `tee`), en minúsculas."""
    out, k = set(), 0
    while k < len(words):
        m = re.fullmatch(r"(?:\d|&)?>>?(.*)", words[k])
        if m and not m.group(1).startswith("&"):
            t = m.group(1) or (words[k + 1] if k + 1 < len(words) else "")
            k += 1 if m.group(1) else 2
            if t and t != "/dev/null":
                out.add(t.lower())
            continue
        k += 1
    if words and words[0].lower() == "tee":
        out |= {w.lower() for w in words[1:] if not w.startswith("-")}
    return out


def _objetos(words):
    """Lo que nombra un trozo, sin el programa, sus opciones ni sus redirecciones: la acción y sus datos, en minúsculas."""
    out, k = [], 1
    while k < len(words):
        w = words[k]
        m = re.fullmatch(r"(?:\d|&)?[<>]{1,2}(.*)", w)
        if m:
            k += 1 if m.group(1) else 2
            continue
        if not w.startswith(("-", "+")):
            out.append(w.lower())
        k += 1
    return out


def _hace_lo_mismo(need, have, mismo=False):
    """(revisión del 31-12) ¿El trozo `have` hace lo que el trozo `need` (los dos, sus palabras desde el programa)? Con el
    mismo programa (`mismo`) lo demás ya lo mira `recover.retype_problem`: aquí solo que siga escribiendo donde escribía y
    sin opciones de simulacro. Con otro: además, todo lo que nombra `need` está en `have`, con 2 palabras de más como
    mucho y ninguna de las que cambian otra cosa (`CAMBIAN`)."""
    import recover
    if _salidas(need) - _salidas(have) or recover.noop_marks(have) - recover.noop_marks(need):
        return False
    if mismo:
        return True
    a, b = set(_objetos(need)), set(_objetos(have))
    return a <= b and len(b - a) <= 2 and not ((b - a) & CAMBIAN)


def _repetible_orden(cmd):
    try:
        from herramientas import orden_repetible      # (dentro: herramientas importa el motor)
        return bool(orden_repetible(cmd))
    except Exception:  # noqa: BLE001  (sin poder saberlo, como si no se pudiera)
        return False


class NoLoHago(Exception):
    """Un renglón del otro camino no pasa el cerrojo con la pantalla de ese momento: no se hace ni él ni lo de detrás."""


class Consulta:
    """La parte del ejecutor que investiga (el manual de la máquina) y reescribe con IA un paso que no sale."""

    # ---------------------------------------------------------------- el manual de la propia máquina

    def ayuda_en_maquina(self, i, e=None):
        """Lo que dice el manual de la propia máquina sobre la orden del paso `i` que ha dado un error de USO (una opción
        que no existe, «usage:», «command not found»…: `error_de_uso`), o "". La orden de solo lectura (`orden_ayuda`) se
        teclea en la terminal de la práctica sin captura ni revisión y se vuelve a dejar lo que se sabía de la última
        orden como estaba. Solo en Linux, solo con la terminal lista (con su indicador de siempre a la vista: nunca se
        abre una para esto), una por paso y `AYUDAS_POR_PRACTICA` por práctica."""
        done = self.__dict__.setdefault("_ayudas", {})
        if i in done:
            return done[i]
        if self.on_pc() or len(done) >= AYUDAS_POR_PRACTICA:
            return ""
        target = self.retype_target(i)
        if not target:
            return ""
        out = self._failed_out(i) or {}
        got = error_de_uso(target[1], f"{out.get('text') or ''}\n{e or ''}")
        if not got:
            return ""
        prog, word = got
        try:
            if self.os_kind() != "linux":
                return ""
            ts = self.terms.get(self.cur) or {}
            lk = self.look(fresh=True)
            if (screen.needs_student(lk["state"]) or not ts.get("box") or not ts.get("photo")
                    or not ts["photo"].seen(lk["png"], ts["box"])):
                return ""      # (sin terminal lista no se teclea nada: ni se abre otra ni se toca lo que corre)
        except core.Stopped:
            raise
        except Exception:  # noqa: BLE001
            return ""
        order = orden_ayuda(prog, word, self._system_name())
        if not order:
            return ""
        done[i] = ""      # (una por paso, salga lo que salga)
        keep = (self.last_out, self.last_kind, self._dead, self._ended, getattr(self, "_pending", None))
        self.say(f"Miro en el manual de la propia máquina la ayuda de «{prog}»" + (f" sobre «{word}»" if word else "") + "…",
                 "ia")
        try:
            self.term_ready()
            _, sent, _ = self.type_command(order)
            self.machine().enter()
            res = self.after_command(order, "", None, sent, quiet=True) or {}
        except core.Stopped:
            raise
        except Exception:  # noqa: BLE001  (no ha salido: se sigue sin la ayuda)
            return ""
        finally:
            self.last_out, self.last_kind, self._dead, self._ended, self._pending = keep
        rows = [str(r.get("text") or "") for r in res.get("rows") or ()] or str(res.get("text") or "").splitlines()
        rows = [r.rstrip() for r in rows if r.strip() and order[:24] not in r and not (len(r.strip()) >= 8 and r.strip() in order)]
        last = str(res.get("last") or "").strip()
        rows = [r for r in rows if not last or r.strip() != last][:MAX_LINEAS_AYUDA]
        text = ai.mask("\n".join(rows)[:MAX_AYUDA], self.hidden())
        done[i] = text
        return text

    # ---------------------------------------------------------------- reescribir el paso

    def reescribir(self, i, e, tried):
        """El último recurso antes de dejar el paso `i` para el final: hacerlo por otro camino. Primero lo que funcionó
        otra vez para este mismo paso (sin consulta); si no, la IA escribe de 1 a 3 renglones (con lo que dice el manual de
        la máquina y los foros), pasan el cerrojo y se hacen. True si el paso queda hecho por otro camino."""
        d = self.__dict__
        if (d.get("_reescribiendo") or d.get("_rect") or not getattr(self, "hazlo_tu", True) or self.on_pc()
                or getattr(self, "onfail", "") != "ia" or not 0 <= i < len(self.steps) or self.ya_tuvo_escalera(i)):
            return False
        st = self.steps[i]
        mot = desatasco.motivo(self, e)
        if st["fn"] in NO_SE_REESCRIBEN or mot in SIN_REESCRIBIR or not ai.ready():
            return False      # (sin IA configurada esta parte no existe: tampoco lo recordado de ella)
        if self._camino_recordado(i, tried, mot):
            return True
        calls, otra = d.setdefault("_rw_calls", {}), d.setdefault("_rw_otra", {})
        hist = d.setdefault("_rw_hist", {}).setdefault(i, [])
        while True:
            per_step, per_run = topes_reescribir()
            n = calls.get(i, 0)
            if n >= per_step or sum(calls.values()) >= per_run or (n and not otra.get(i)):
                if sum(calls.values()) >= per_run and not d.get("_rw_full"):
                    d["_rw_full"] = True
                    self.note(f"Ya he pedido {per_run} reescrituras de pasos a la IA en esta práctica: no pido más.",
                              interno=True)
                return False
            rest = ai.resting()
            if rest:
                return self.ai_rest(rest)
            try:
                lk = self.look(fresh=True)
                if self.students_screen(lk["items"], lk["state"]):
                    return False      # (lo de la persona tiene su tarjeta; no se le pide a la IA otro camino)
                els, image, front = self.elements(lk)
            except core.Stopped:
                raise
            except Exception:  # noqa: BLE001
                return False
            pistas = self.forum_hints(i)
            ayuda = self.ayuda_en_maquina(i, e)
            calls[i], otra[i] = n + 1, ""
            self.say("Pido a la IA otra manera de hacer este paso…", "ia")
            lines, who = self.cancellable(
                ai.rewrite_step, self.safe_line(st), str(e or ""), desatasco.en_llano(mot),
                [x["text"] for x in els if x.get("text")], self.tried_text(i, tried), image, self.hidden(),
                context=self.ai_context(i), objetivo=self.ai_goal(i), seen=self.ai_seen(i, front), ayuda=ayuda,
                pistas=pistas, siguientes=[self.safe_line(s) for s in self.steps[i + 1:i + 4]], antes=hist)
            if ai.thought:
                self.say(f"La IA piensa: {ai.thought}", "ia")
            if not lines:
                self.note(f"La IA no ha escrito otro camino para el paso {i + 1}: {who}.", i, interno=True)
                return False
            steps, why = self.reescritura_ok(i, lines, mot)
            shown = " · ".join(ai.mask(x, self.hidden()) for x in lines)
            if not steps:
                self.note(f"IA ({who}): otro camino para el paso {i + 1} («{shown[:160]}»): no lo hago ({why}).", i,
                          interno=True)
                hist.append(f"{shown[:200]} → no lo he hecho: {why}")
                otra[i] = why
                continue
            self.say(f"La IA propone hacer el paso {i + 1} por otro camino: {shown[:200]}.", "ia")
            ok, err = self._hacer_camino(i, steps, tried)
            if ok:
                self._camino_hecho(i, lines, who)
                return True
            if isinstance(err, NoLoHago):      # (con la pantalla de ese momento, un renglón no ha pasado el cerrojo)
                hist.append(f"{shown[:200]} → no lo he hecho entero: {err}")
                otra[i] = str(err)
                continue
            mot2 = desatasco.motivo(self, err) if err is not None else ""
            hist.append(f"{shown[:200]} → hecho, pero no ha salido: {ai._flat(ai.mask(str(err), self.hidden()), 160)}")
            if mot2 != mot:
                otra[i] = f"ha fallado por otra cosa: {ai._flat(str(err), 120)}"

    def reescritura_ok(self, i, lines, mot=""):
        """El cerrojo de lo que escribe la IA para el paso `i`: (pasos, "") si se puede hacer solo, o (None, por qué no).
        - De 1 a 3 renglones del lenguaje de práctica sin errores (`herramientas.revisar_codigo`: también la contraseña
          del alumno, sudo -S, y los pasos prohibidos en el Asistente: manual, pregunta, captura e iconos), sin «•••» (lo
          tachado que ve la IA), uno por paso, sin condiciones ni bloques, y solo de los `PERMITIDOS`.
        - Solo las teclas de la IA que pulsa (`ai.safe_key`: nada que cierre, bloquee o corte), ningún botón de los que
          decide la persona (`ai.risky`, `ai.force_quit`: borrar, apagar, cerrar la sesión, «Sí», forzar la salida…), nada
          escrito en un campo de contraseña (ni un `tecleja` detrás de un clic en uno) y ningún programa que se abra y pueda
          estropear algo. Con la pantalla de cada momento lo vuelve a mirar `_riesgo_ahora`, renglón a renglón.
        - Cada orden: ni contraseñas ni nada que pida permiso (`peligro.clave_en_orden`, `peligro.peligrosa`). Con el
          mismo programa que la orden que falló, la misma orden corregida (`recover.retype_problem`); igual del todo, solo
          si no llegó a teclearse o se puede repetir. Una orden ya tecleada en la práctica que no se puede repetir, nunca;
          `repeteix_fins` solo con una orden que se puede repetir; y, si no es la orden que falló, nada que cierre la sesión,
          pida una contraseña, corte la red o cierre programas (`NO_SOLA`).
        - Si el paso comprueba algo, el último renglón es ese mismo paso; y nunca el mismo paso solo, tal cual.
        - Sin trampas: el texto que el paso comprueba (o el que comprueban los pasos de justo detrás) no va en nada de lo
          que la IA teclea, salvo que ya fuera texto del guion (`_esperados`, `_del_guion`); y ninguna orden nueva que solo
          «diga» un texto o no haga nada (`SOLO_DICEN`), salvo que sea tal cual una orden que el guion ya hizo."""
        import recover      # (dentro: recover se carga antes que este archivo)
        lines = [str(x).strip() for x in lines or () if str(x or "").strip()]
        if not 1 <= len(lines) <= ai.REWRITE_LINES:
            return None, f"tienen que ser de 1 a {ai.REWRITE_LINES} renglones"
        if any("•••" in x for x in lines):
            return None, "lleva un dato tachado: copia los datos tal cual salen en el paso"
        code = 'PRACTICA="P"\nTITOL="T"\n' + "\n".join(lines) + "\nfinal\n"
        try:
            from herramientas import revisar_codigo      # (dentro: herramientas importa el motor)
            errors = revisar_codigo(code)[0]
        except Exception:  # noqa: BLE001  (sin poder comprobarlo, no se hace)
            return None, "no he podido comprobar el código"
        known = {*self.vars, *dsl.AUTO_VARS}
        errors = [x for x in errors if not (VAR_ERR.search(x) and VAR_ERR.search(x).group(1) in known)]
        if errors:
            return None, f"no es código de práctica válido ({errors[0][:160]})"
        doc, problems = dsl.import_script(code)
        steps = doc["steps"]
        if problems or len(steps) != len(lines):
            return None, "cada renglón tiene que ser un paso entero"
        orig = self.steps[i]
        target = self.retype_target(i)
        old = target[1] if target else ""
        typed = self._ya_tecleadas()
        from review import FIELD_PASS_RE
        before = next((s for s in reversed(self.steps[:i]) if s["fn"] not in ("titol", "text", "context", "espera")), None)
        prev = str((before or {}).get("a", [""])[0] if before and before.get("a") else "")
        # (sin trampas) lo que el paso comprueba no lo escribe la IA en nada de lo que teclea, salvo que ya fuera texto
        # del guion (la orden que falló o lo que el guion tecleó hasta aquí)
        esperado = self._esperados(i)
        propio, propias = self._del_guion(i, old)
        trampa = self.detector_trampa(i, old)
        same_wait = orig["fn"] in ESPERAN_TEXTO and len(orig.get("a") or ()) > 1
        orig_cmd = ""
        if orig["fn"] in CON_ORDEN and orig.get("a"):
            try:
                orig_cmd = str(self.subst(orig["a"][0])).strip()
            except Exception:  # noqa: BLE001
                orig_cmd = str(orig["a"][0]).strip()
        dichos = []      # (revisión del 31-12) lo que teclea la IA en todos los renglones: el texto partido en trozos

        for st in steps:
            fn, a = st["fn"], st.get("a") or [""]
            if fn not in PERMITIDOS:
                return None, f"«{fn}» no vale aquí"
            if fn in TECLEAN and trampa(a[0] if fn in CON_ORDEN else " ".join(str(x) for x in a)):
                return None, TRAMPA
            if fn in TECLEAN:
                dichos.append(str(a[0]) if fn in CON_ORDEN else " ".join(str(x) for x in a))
            if st.get("c"):
                return None, "sin condiciones (si_falla, si_veu…): cada renglón se hace siempre"
            if fn == "captura_vm" and not (orig["fn"] == "captura_vm" and _mismo_paso(st, orig)):
                return None, "una captura solo puede ser la del propio paso, igual"
            if fn == "tecla" and not ai.safe_key(str(a[0])):      # (la lista cerrada de la IA que pulsa)
                return None, f"la tecla «{a[0]}» no la pulso sola: solo Intro, Escape, Tab, las flechas y pocas más"
            risky = next((str(x) for x in a if fn in CLICAN and (ai.risky(str(x)) or ai.force_quit(str(x)))), "")
            if risky:      # (borrar, apagar, cerrar la sesión, permitir, «Sí», forzar la salida…: lo decide la persona)
                return None, f"no pulso «{risky}»: eso tiene que decidirlo la persona"
            if fn in ("omple", "tecleja") and (FIELD_PASS_RE.search(str(a[0] if fn == "omple" else prev)) or
                                               peligro.clave_en_orden(" ".join(str(x) for x in a))):
                return None, "no escribo en campos de contraseña"
            prev = str(a[0])      # (un `tecleja` detrás de un clic en «Contraseña» escribiría en ese campo)
            if fn == "obre" and peligro.peligrosa(prev):
                return None, "ese programa no lo abro sola: puede estropear algo"
            if fn not in CON_ORDEN:
                continue
            try:
                cmd = str(self.subst(a[0])).strip()      # (con los datos puestos, como la orden que falló y las tecleadas)
            except Exception:  # noqa: BLE001
                cmd = str(a[0]).strip()
            if peligro.clave_en_orden(cmd) or peligro.peligrosa(cmd) or peligro.peligrosa(str(a[0])):
                return None, "esa orden no la tecleo sola: lleva una contraseña o puede estropear algo"
            if trampa(cmd):      # (con los datos ya puestos)
                return None, TRAMPA
            if (set(_programas_de(cmd)) - set(_programas_de(old))) & NO_SOLA:
                return None, "esa orden cierra la sesión, pide una contraseña, corta la red o cierra programas: no la tecleo sola"
            if (set(_programas_de(cmd)) - set(_programas_de(old))) & ALIAS:
                return None, CAMBIA_ORDENES
            if fn == "repeteix_fins" and not _repetible_orden(cmd):      # (la teclea una y otra vez hasta que sale el texto)
                return None, "repeteix_fins repite la orden y esta no se puede repetir sin miedo"
            if _INSTALA.search(cmd) and not _INSTALA.search(old or orig_cmd):      # (revisión del 31-12)
                return None, INSTALA
            if fn in ESPERAN_TEXTO and not (same_wait and fn == orig["fn"] and len(a) > 1
                                            and _llano(a[1]) == _llano(orig["a"][1])):
                # (lo que espera la orden lo dice el guion) un `executa_error` nunca sustituye a una orden que tiene que
                # salir bien; un `repeteix_fins` nuevo, solo con un texto de los que salen cuando sale bien
                if fn == "executa_error" or self._espera_mal(i, a[1] if len(a) > 1 else "", a[0]):
                    return None, CAMBIA_OBJETIVO
            if old and recover._program(cmd) == recover._program(old):
                if _plana(cmd) == _plana(old):
                    if mot not in desatasco.NADA_ENVIADO and not _repetible_orden(old):
                        return None, "es la misma orden que ya ha fallado, y no se puede repetir sin miedo"
                else:
                    why = recover.retype_problem(old, cmd)
                    if why:
                        return None, why
            if _plana(cmd) in typed and not _repetible_orden(cmd):
                return None, "esa orden ya se tecleó en la práctica y no se puede repetir sin miedo"
            nuevos = set(_programas_de(cmd)) - set(_programas_de(old))
            if _plana(cmd) in propias:
                continue      # (tal cual, una orden que el guion ya hizo: no se la inventa la IA)
            if nuevos & SOLO_DICEN or _SOLO_CUENTA.match(cmd):
                return None, SOLO_DICE
            if esperado and (_fabrica(nuevos) or (_FABRICA.search(cmd) and not _FABRICA.search(old))
                             or _fabrica_escondido(cmd, old or orig_cmd)):
                return None, ESCRIBE
            if not esperado and recover.hides_errors(cmd) and not recover.hides_errors(old):
                return None, recover.ESCONDE      # (sin nada detrás que lo compruebe, el error ya no se vería)
        if len(dichos) > 1 and trampa(" ".join(dichos)):      # («Servicio » + «iniciado», en dos renglones)
            return None, TRAMPA
        if orig["fn"] in ESPERAN_TEXTO and len(orig.get("a") or ()) > 1 and not any(
                st["fn"] == orig["fn"] and len(st.get("a") or ()) > 1 and _llano(st["a"][1]) == _llano(orig["a"][1])
                for st in steps):      # (un `executa_error` o un `repeteix_fins` no se cambia por un `executa` sin más)
            return None, CAMBIA_OBJETIVO
        if orig["fn"] in COMPRUEBAN and not _mismo_paso(steps[-1], orig):
            return None, "el último renglón tiene que ser la misma comprobación del paso, igual"
        if len(steps) == 1 and _mismo_paso(steps[0], orig):
            return None, "es el mismo paso que ya ha fallado"
        falta = self._falta_programa(i, steps, old)
        if falta:
            return None, NO_LO_MISMO.format(falta)
        return steps, ""

    def detector_trampa(self, i, old=""):
        """La prueba de «trampa» del paso `i` (`old`: la orden que falló, tal como se tecleó): una función que dice si un
        texto que teclearía la IA lleva lo que el paso comprueba (o las comprobaciones de justo detrás), tal cual o con
        todas sus palabras sueltas («esto no» … «sale nunca» … «4711»), salvo que ya fuera texto del guion. La usan el
        otro camino (`reescritura_ok`) y la orden corregida de la IA de rescate (`recover._ai_retype`)."""
        esperado = self._esperados(i)
        propio, _ = self._del_guion(i, old)
        juntas = [ws for ws in self._esperados_palabras(i) if len(ws) >= 2]

        def suyo(x):
            return any(x in t for t in propio)

        def trampa(texto):
            dicho, sueltas = _llano(texto), set(_palabras(texto))
            if any(x in dicho and not suyo(x) for x in esperado):
                return True
            return any(set(ws) <= sueltas and not suyo("".join(ws)) for ws in juntas)
        return trampa

    def _espera_mal(self, i, texto, cmd):
        """(sin trampas) ¿El texto que espera un `repeteix_fins` nuevo de la IA saldría sin que la orden saliera bien? Un
        error, lo que ya salió cuando el paso falló, la propia orden (se ve al teclearla) o el indicador de la terminal."""
        import term
        plano = _llano(texto)
        if (len(plano) < 2 or term.errors_in(str(texto)) or term.is_prompt(str(texto)) or "@" in str(texto)
                or set(_palabras(texto)) & PALABRAS_DE_FALLO):
            return True
        try:
            puesta = str(self.subst(cmd))
        except Exception:  # noqa: BLE001
            puesta = str(cmd)
        out = self._failed_out(i) or {}
        if plano in _llano(puesta) or plano in _llano(out.get("text") or ""):
            return True
        try:      # (lo que ya se ve en la pantalla, como el indicador «alumne@srv:~$», «saldría» sin hacer nada)
            items = (self.look(fresh=True) or {}).get("items") or ()
        except core.Stopped:
            raise
        except Exception:  # noqa: BLE001
            items = ()
        return any(plano in _llano(it.get("text")) for it in items if isinstance(it, dict))

    def _falta_programa(self, i, steps, old):
        """(sin trampas) Si el paso `i` es una orden (o mira la salida de una), el programa de esa orden que no hace
        ninguna de las órdenes del otro camino ("" si están todos). Un otro camino sin ninguna orden vale solo si hace
        algo con clics (en una orden, solo `terminal ""` o una espera no hacen el paso)."""
        orig = self.steps[i]
        cmd = old
        if not cmd and orig["fn"] in CON_ORDEN and orig.get("a"):
            try:
                cmd = str(self.subst(orig["a"][0])).strip()
            except Exception:  # noqa: BLE001
                cmd = str(orig["a"][0]).strip()
        if not cmd or (orig["fn"] not in CON_ORDEN and not old):
            return ""
        import term
        need = [w for w in term.pieces(cmd) if _base(w[0]) not in DE_PASO]
        have = []
        for st in steps:
            if st["fn"] in CON_ORDEN:
                try:
                    have += term.pieces(str(self.subst(st["a"][0])))
                except Exception:  # noqa: BLE001
                    have += term.pieces(str(st["a"][0]))
        if not have:
            if orig["fn"] in CON_ORDEN and any(st["fn"] in HACEN for st in steps):
                return ""      # (por clics: lo que se pulsa lo vigila `_riesgo_ahora`)
            return (_base(need[0][0]) if need else "la orden") if orig["fn"] in CON_ORDEN else ""
        said = str((self._failed_out(i) or {}).get("text") or "")
        miss = term.command_missing(cmd, said) or {}      # (el detector de la tarea 1: el programa que no existe)

        def igual(w, h):
            p, q = _base(w[0]), _base(h[0])
            errata = _no_existe(p, said) or _base(miss.get("prog") or "") == p
            if not _hace_igual(p, q, errata):
                return False
            # (el mismo programa: lo demás lo mira `retype_problem`; con una errata corregida, los mismos datos)
            return _hace_lo_mismo(w, h, mismo=p == q) and (p == q or not errata or
                                                         set(_objetos(w)) <= set(_objetos(h)))
        import recover
        noop = next((h for h in have if recover.noop_marks(h) - set().union(*(recover.noop_marks(w) for w in need))), None)
        if noop:      # (un trozo de más que solo simula o no hace nada: «… | tail -c 0»)
            return _base(need[0][0]) if need else "la orden"
        falta = next((w for w in need if not any(igual(w, h) for h in have)), None)
        return _base(falta[0]) if falta else ""

    def _esperados(self, i):
        """Los textos que tienen que VERSE para que el paso `i` salga bien: los que comprueba él y las comprobaciones que
        lleva justo detrás (hasta la siguiente acción), en llano y de 3 letras o más. Tienen que salir de la máquina: si
        los escribe la IA (`echo "active (running)"`), el paso saldría bien sin haberse hecho."""
        return sorted({x for x in (_llano(v) for v in self._textos_esperados(i)) if len(x) >= 3})

    def _esperados_palabras(self, i):
        """Los mismos textos de `_esperados`, como sus palabras en llano (para verlos también partidos en trozos)."""
        return sorted({tuple(_palabras(v)) for v in self._textos_esperados(i) if len(_llano(v)) >= 3})

    def _textos_esperados(self, i):
        """Los textos de `_esperados`, tal cual (cada alternativa de «A|B», sin y con los datos puestos)."""
        out = []

        def suma(texto):
            try:
                puesto = str(self.subst(texto))      # (con los datos puestos, como lo comprueba el paso)
            except Exception:  # noqa: BLE001
                puesto = str(texto)
            out.extend(str(texto).split("|") + puesto.split("|"))

        for k in range(max(0, i), len(self.steps)):
            st = self.steps[k]
            fn, a = st["fn"], st.get("a") or [""]
            if fn in MIRAN:
                suma(a[0])
            elif k == i and fn in ESPERAN_TEXTO and len(a) > 1:
                suma(a[1])
            elif k > i and fn not in ("text", "context", "espera", "espera_calma", "espera_no_text", "ressalta"):
                break
        return [v for v in out if str(v).strip()]

    def _del_guion(self, i, old=""):
        """Lo que el guion escribe por su cuenta en la máquina hasta el paso `i`, él incluido (`GUION_ESCRIBE`; ni sus
        comprobaciones ni sus textos del documento): (cada texto en llano, sus órdenes tal cual). `old` es la orden que
        falló, tal como se tecleó. Eso sí puede repetirlo la IA: no se lo inventa ella."""
        textos, ordenes = [_llano(old)], set()
        for k in range(0, min(i, len(self.steps) - 1) + 1):
            st = self.steps[k]
            fn, a = st["fn"], [str(x) for x in (st.get("a") or ())]
            if fn not in GUION_ESCRIBE:
                continue
            for n, x in enumerate(a[:1] if fn in ESPERAN_TEXTO else a):
                try:
                    puesto = str(self.subst(x))      # (con los datos puestos, como se teclea)
                except Exception:  # noqa: BLE001
                    puesto = x
                textos += [_llano(x), _llano(puesto)]
                if n == 0 and fn in CON_ORDEN + ("executa_tot", "neteja"):
                    ordenes.add(_plana(self.swap.get(k) or puesto))
        return [t for t in textos if t], ordenes

    def _ya_tecleadas(self):
        """Las órdenes que la app ya ha tecleado en esta práctica (los pasos hechos y lo último de cada terminal)."""
        out = set()
        for k in self.done_steps:
            st = self.steps[k] if 0 <= k < len(self.steps) else {}
            if st.get("fn") in CON_ORDEN + ("executa_tot",) and st.get("a"):
                try:
                    out.add(_plana(self.swap.get(k) or self.subst(st["a"][0])))
                except Exception:  # noqa: BLE001
                    continue
        for ts in (getattr(self, "terms", None) or {}).values():
            if isinstance(ts, dict) and ts.get("sent"):
                out.add(_plana(ts["sent"]))
        return out

    def _hacer_camino(self, i, steps, tried):
        """Hace los pasos del otro camino como un plan B de la IA: `by_ai` (sin aceptar avisos de permiso; lo que abran
        queda en la foto de rectificar como de la IA) y sin escalera de rescate propia (lo que añade la reescritura no se
        vuelve a reescribir). Si falla, se cierra lo que dejó abierto (`rect_ai_left`). (hecho, error)."""
        d = self.__dict__
        d["_reescribiendo"], err = True, None
        self.by_ai = True
        try:
            for st in steps:
                if self._stop:
                    raise core.Stopped()
                self.i = i
                why = self._riesgo_ahora(st)
                if why:
                    raise NoLoHago(why)
                self.step(st)
        except core.Stopped:
            raise
        except Exception as x:  # noqa: BLE001  (no ha salido: se cuenta y se sigue sin él)
            err = x
        finally:
            self.by_ai = False
            self.i = i
            d["_reescribiendo"] = False
        if isinstance(err, NoLoHago):
            self.say(f"No sigo con el otro camino: {err}.", "warn")
        elif isinstance(err, vmlib.VMError):      # (lo dicen los pasos, en llano)
            self.say(f"El otro camino no ha salido: {err}", "warn")
        elif err is not None:
            self.say("El otro camino no ha salido.", "warn")
            self.note(f"Otro camino del paso {i + 1}: {type(err).__name__}: {err}", i, interno=True)
        if err is not None:
            self.rect_ai_left(i, tried)
        return err is None, err

    def _riesgo_ahora(self, st):
        """El cerrojo de la IA que pulsa (`ai._accept`, `recover`), con la pantalla de justo antes de hacer el renglón `st`
        del otro camino: "" si se puede hacer, o por qué no. Una pantalla de la persona (contraseña, permiso, sesión), nada;
        una tecla que contestaría el aviso de delante (`ai.answers_dialog`), no; un clic, solo si su texto se ve, y ni en un
        botón de riesgo (el que se ve, no solo el que dice la IA: «perfil» es un trozo de «Eliminar perfil») ni en el
        «Aceptar» de un aviso de riesgo (`ai.risky_accept`)."""
        fn, a = st["fn"], st.get("a") or [""]
        if fn not in CLICAN and fn != "tecla":
            return ""
        try:
            text = str(self.subst(a[0])).strip()
        except Exception:  # noqa: BLE001
            text = str(a[0]).strip()
        for again in (False, True):
            if again:
                self.sleep(2)      # (lo que abrió el renglón de antes puede tardar un poco en salir)
            lk = self.look(fresh=True)
            items = lk.get("items") or []
            if self.students_screen(items, lk["state"]):
                return "en la pantalla hay algo que tienes que hacer tú"
            try:
                fr = gui.front(lk["png"], items)
            except Exception:  # noqa: BLE001  (sin ventana clara delante: toda la pantalla)
                fr = None
            fbox = tuple(fr["box"]) if fr and fr.get("box") else None
            if fn == "tecla":
                return ai.key_refusal(a[0]) if ai.answers_dialog(a[0], items, fbox) else ""
            hits = [h for h in ocr.find_all(items, text) if h["rank"] < 5] if text else []
            if hits:
                break
        else:
            return f"«{text}» no está en la pantalla"
        if any(ai.risky(t) or ai.force_quit(t) or ai.risky_accept(t, items, fbox) for t in [text] + [h["text"] for h in hits]):
            return f"no pulso «{text}»: tienes que decidirlo tú"
        return ""

    def _camino_hecho(self, i, lines, who):
        """El paso ha salido por otro camino: se dice, se apunta y se recuerda para la próxima vez."""
        shown = " · ".join(ai.mask(x, self.hidden()) for x in lines)
        self.say(f"Paso {i + 1} hecho por otro camino ({who}): {shown[:200]}. Tu práctica no cambia.", "ok")
        self.__dict__.setdefault("_otro_camino", {})[i] = list(lines)
        data = self._caminos()
        data[self.key(i)] = list(lines)
        self.write_mem(OTRO_CAMINO, data)

    def _caminos(self):
        try:
            data = json.loads((core.MEM / OTRO_CAMINO).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _camino_recordado(self, i, tried, mot):
        """Lo que funcionó otra vez para este mismo paso (con su número), sin consultar a nadie: pasa el mismo cerrojo y se
        hace. Si ya no vale o no sale, se olvida. True si el paso queda hecho."""
        key = self.key(i)
        data = self._caminos()
        lines = data.get(key)
        if not isinstance(lines, list) or not lines or "(otro camino recordado)" in tried:
            return False
        tried.append("(otro camino recordado)")
        steps, why = self.reescritura_ok(i, [x for x in lines if isinstance(x, str)], mot)
        if steps:
            self.note(f"Hago el paso {i + 1} por el otro camino que funcionó la otra vez.", i, interno=True)
            ok, _err = self._hacer_camino(i, steps, tried)
            if ok:
                self._camino_hecho(i, lines, "lo recordado")
                return True
        data.pop(key, None)
        self.write_mem(OTRO_CAMINO, data)
        self.note(f"El otro camino que recordaba para el paso {i + 1} ya no vale: lo olvido.", i, interno=True)
        return False

    def por_otro_camino(self):
        """Los pasos hechos por otro camino en esta práctica: {paso: [renglones]}. Uno que al final ha quedado como no hecho
        (la vuelta del final, la revisora) ya no está aquí: es un fallo, con su porqué, y no se cuenta dos veces."""
        failed = {f.get("i") for f in self.__dict__.get("failed") or () if isinstance(f, dict)}
        return {k: v for k, v in (self.__dict__.get("_otro_camino") or {}).items() if k not in failed}
