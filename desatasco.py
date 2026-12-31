"""Desatascar un paso sin IA, y no quedarse parado si aun así no sale.

La regla de la casa: lo único manual son las contraseñas (y lo que de verdad solo puede decidir la persona: la sesión, un
permiso, guardar o no unos cambios). Así que, antes de cualquier tarjeta que no sea de eso, el motor:

1. Sabe POR QUÉ ha fallado el paso (`motivo`): el que trae apuntado el propio fallo (`core.con_motivo`) o, si no trae
   ninguno, el que se deduce de la clase del error, de lo que se ve en la pantalla y de la frase.
2. Mira otra vez la pantalla y aplica la receta de ese motivo (`Desatasco.desatascar`): cerrar lo que tapa sin aceptar
   nada, traer delante la ventana del paso, cortar con Ctrl+C la orden que lanzó la app en ese paso (solo si repetirla no
   hace daño), despertar la pantalla, esperar a un programa que no responde, volver a preparar la máquina… Una pasada por
   paso y motivo, como mucho `PASADA_SECS` segundos, y nunca dentro de sí misma.
3. Si aun así no sale, el paso se deja para el final (`aparcar`): la práctica sigue con lo que no depende de él (la regla
   prudente: lo de detrás, del mismo apartado y en la misma máquina, espera con él) y, al acabar, UNA segunda vuelta
   (`segunda_vuelta`) vuelve a preparar la máquina, a desatascar y a hacer desde el primer pendiente de cada apartado
   (detrás de uno que sigue sin salir, lo que teclearía a ciegas no se hace). Lo que siga sin salir queda como no hecho,
   con su motivo en llano; y si la práctica se para antes de esa vuelta, lo dejado para el final, también
   (`cerrar_pendientes`).

Nada de aquí gasta consultas de IA, escribe contraseñas, acepta un aviso de permiso o de riesgo ni cierra lo que la app
no abrió. VirtualBox solo se toca por la lista cerrada de `vbox.py` (`arreglo_vbox`): una máquina en pausa se reanuda; una
apagada o con el estado guardado se enciende por el camino de siempre (la puesta a punto del motor); una colgada del todo
se reinicia SOLO con el permiso del alumno (una vez por ordenador, recordado en `permiso_reiniciar`, y se cambia en
Ajustes), y nunca más de una vez por máquina y práctica. La configuración de sus máquinas (memoria, ratón, red) no se
cambia en mitad de una práctica: si ayudaría, sale como consejo en el resumen final.

Se mezcla en `engine.Run`, como `recover.Recovery`.
"""
import re
import time

import core
import fleet
import recover
import screen
import vbox
import vm as vmlib

PASADA_SECS = 90          # lo más que dura una pasada de desatasco
ESPERA_SECS = 30          # lo más que se espera, dentro de una pasada, a que un programa vuelva o la pantalla cambie
DE_ALUMNO = "de_alumno"
# las causas que están en la máquina o en su pantalla (no en el paso): aunque el fallo diga «repetir no lo arregla», al
# final vale la pena volver a probar, cuando ya se haya desatascado
DE_MAQUINA = ("sin_terminal", "terminal_ocupada", "tapado", "sin_foco", "no_responde", "colgada", "negra", "vbox")
# con estas causas la orden no llegó a teclearse: se puede repetir al final aunque no sea de las que se repiten sin miedo
# («colgada», no: la app la da cuando lo tecleado ya se mandó dos veces y no salió; una máquina que vuelve lo ejecuta)
NADA_ENVIADO = ("sin_terminal", "tapado", "sin_foco", "negra", "vbox")
ORDENES = ("executa", "executa_error", "executa_tot", "repeteix_fins", "fitxer", "neteja")
TERMINAL = ORDENES + ("terminal", "escriu", "llegeix")      # pasos que escriben o leen en la terminal
# pasos que teclean donde esté el teclado, sin buscar antes su sitio (un campo, la terminal lista, un texto): detrás de un
# pendiente que en la segunda vuelta sigue sin salir, no se hacen (teclearían donde no toca)
A_CIEGAS = ("tecla", "tecleja", "escriu")
# pasos que se hacen siempre, también detrás de uno aparcado: el documento (títulos, textos) y el cambio de máquina
SIEMPRE = ("titol", "text", "context", "final", "vm", "pc")
# (encargo «preguntas», C) los pasos que comprueban la salida de la orden de antes: esperan con ella si se ha aparcado
MIRAN_SALIDA = ("ha_de_sortir", "llegeix", "espera_text", "captura_vm")
NO_REPITO = "No lo repito al final: la orden ya se tecleó y repetirla podría hacer daño."
NO_LLEGUE = "No he llegado a volver a este paso: la práctica se ha parado antes."
PAGINADOR = re.compile(r"\(END\)|--More--|^:\s*$|\blines \d+-\d+", re.I)
# reiniciar una máquina colgada: el permiso del alumno, una vez por ordenador (archivo de la memoria de la app, como el de
# Packet Tracer): "siempre", "nunca" o, sin archivo, preguntar
PERMISO_REINICIAR = "permiso-reiniciar"
REINICIAR = ("siempre", "nunca")
SI_SIEMPRE, SOLO_ESTA, NO_REINICIES = "Sí, y hazlo siempre que pase", "Solo esta vez", "No"
# memoria con la que un Windows suele ir holgado (para el consejo del resumen final; en Linux no se aconseja nada)
MEMORIA_WINDOWS = ((re.compile(r"windows\s*11", re.I), 4096), (re.compile(r"windows", re.I), 2048))

# por qué no ha salido un paso, en llano (lo que se lee en la lista final, en la página y en el Word)
EN_LLANO = {
    "sin_terminal": "no he conseguido una terminal lista en la máquina",
    "terminal_ocupada": "la terminal se ha quedado ocupada con otra orden",
    "tapado": "algo tapaba en la pantalla lo que hacía falta",
    "sin_foco": "la ventana del paso no estaba delante",
    "no_responde": "un programa de la máquina no respondía",
    "colgada": "la máquina parecía colgada",
    "negra": "la pantalla de la máquina estaba en negro",
    "vbox": "hace falta cambiar algo en VirtualBox",
    "no_encuentro": "no salía en la pantalla lo que buscaba el paso",
    "orden_fallida": "la orden ha dado error",
    DE_ALUMNO: "hacía falta que lo hicieras tú (una contraseña, la sesión o un permiso)",
    "sin_orden": "la orden de la que depende no se ha hecho",
}

# (una orden que preguntaba algo y se canceló porque el guion no traía la respuesta: su motivo es «orden_fallida», pero
# dicho así se entiende mejor)
PREGUNTA_SIN_RESPUESTA = "la orden preguntaba algo que el guion no contesta"
# (integridad) una orden cuyo programa no existe en la máquina, o no está instalado
NO_EXISTE = "el programa de la orden no existe en la máquina"
FALTA_PROGRAMA = "falta un programa en la máquina"

# (integridad, tarea 1) Programas corrientes de cada sistema, para corregir una orden mal escrita SIN IA («mkdri» →
# «mkdir»): solo los que miran o crean cosas sin peligro. Ninguno de los que borran, matan programas, cortan la sesión
# o la red, piden contraseñas o tocan discos (`consulta.NO_SOLA` y `peligro.peligrosa` lo vuelven a mirar al final).
CONOCIDOS = {
    "linux": ("ls", "cd", "pwd", "cat", "echo", "touch", "mkdir", "cp", "mv", "head", "tail", "less", "more", "grep",
              "egrep", "find", "sort", "uniq", "wc", "cut", "tr", "sed", "awk", "diff", "file", "stat", "chmod", "chown",
              "chgrp", "df", "du", "free", "uname", "hostname", "hostnamectl", "whoami", "id", "groups", "who", "date",
              "uptime", "ps", "top", "htop", "ip", "ifconfig", "ping", "traceroute", "tracepath", "ss", "netstat", "dig",
              "nslookup", "host", "curl", "wget", "ssh", "scp", "rsync", "tar", "gzip", "gunzip", "zip", "unzip", "apt",
              "apt-get", "dpkg", "systemctl", "journalctl", "service", "useradd", "usermod", "groupadd", "gpasswd",
              "getent", "lsblk", "blkid", "mount", "lscpu", "lsusb", "lspci", "history", "which", "whereis", "man",
              "nano", "vim", "tree", "ln", "tee", "basename", "dirname", "realpath", "readlink", "printf", "sleep",
              "crontab", "export", "alias", "clear", "sudo", "nmap", "netplan", "resolvectl", "timedatectl",
              "localectl", "base64", "md5sum", "sha256sum", "openssl", "python3", "mysql", "a2ensite", "a2enmod"),
    "windows": ("dir", "cd", "chdir", "copy", "xcopy", "robocopy", "move", "ren", "rename", "type", "echo", "mkdir", "md",
                "cls", "ipconfig", "ping", "tracert", "pathping", "netstat", "nslookup", "hostname", "whoami", "tasklist",
                "systeminfo", "ver", "set", "more", "find", "findstr", "sort", "tree", "attrib", "net", "sc", "getmac",
                "route", "arp", "icacls", "gpupdate", "gpresult", "Get-ChildItem", "Get-Content", "Set-Content",
                "Add-Content", "Set-Location", "Get-Location", "Get-Process", "Get-Service", "Start-Service",
                "Get-NetIPAddress", "Get-NetAdapter", "Get-NetIPConfiguration", "Test-Connection", "Test-NetConnection",
                "New-Item", "Copy-Item", "Move-Item", "Rename-Item", "Get-Item", "Get-Help", "Get-Command",
                "Select-String", "Get-Date", "Get-ComputerInfo", "Get-LocalUser", "Get-LocalGroup",
                "Get-LocalGroupMember", "Resolve-DnsName", "Get-Acl", "Get-WindowsFeature", "Get-ADUser"),
}

# lo que se deduce de la frase de un fallo que no trae su motivo apuntado (en orden: gana la primera que encaja)
FRASES = (
    ("sin_terminal", re.compile(r"abrir una terminal|ninguna terminal|abierto una terminal|abierto la terminal|"
                                r"cuadro «ejecutar|no se abre la terminal|no es la que pide", re.I)),
    ("terminal_ocupada", re.compile(r"sigue ocupada|no queda lista para escribir", re.I)),
    ("colgada", re.compile(r"colgad", re.I)),
    ("no_responde", re.compile(r"no responde", re.I)),
    ("negra", re.compile(r"en negro|no puedo ver la pantalla|no da imagen", re.I)),
    ("vbox", re.compile(r"virtualbox|tableta usb|rat[oó]n absoluto|red nat", re.I)),
    (DE_ALUMNO, re.compile(r"contraseña|inicia(r)? sesi[oó]n|permiso de administrador|bloquead", re.I)),
    ("sin_foco", re.compile(r"delante est[aá]|no est[aá] delante|el teclado no llega|no tecleo ah[ií]|no veo la ventana", re.I)),
    ("tapado", re.compile(r"\btapa|que no tocaba|ha cambiado otra cosa", re.I)),
    ("orden_fallida", re.compile(r"error|not found|no existe|denied|denegad|no se ha abierto: en la terminal", re.I)),
    ("no_encuentro", re.compile(r"no veo|no encuentro|no sale|no aparece|no ha salido|no llega", re.I)),
)


def motivo(run, e):
    """Por qué no ha salido el paso (uno de `core.MOTIVOS`, o "" si no se sabe): el que trae apuntado el fallo `e`; si no
    trae ninguno, el que se deduce, por este orden: lo tecleado no sale y nada cambia (colgada), la última mirada a la
    pantalla de la máquina (en negro, un programa que no responde, algo que solo puede hacer la persona) y la frase del
    fallo. No mira la pantalla de nuevo: usa la última mirada que ya tiene el motor."""
    got = core.motivo_de(e)
    if got or e is None or isinstance(e, core.Misstep):
        return got
    try:
        if run.frozen():
            return "colgada"
    except Exception:  # noqa: BLE001  (un ejecutor a medias, de las pruebas: se sigue con lo demás)
        pass
    looks = getattr(run, "_looks", None) or {}
    lk = looks.get(getattr(run, "cur", None)) if isinstance(looks, dict) else None
    st = (dict.get(lk, "state") if isinstance(lk, dict) else None) or {}
    kind = st.get("kind")
    if kind == "off":
        return "negra"
    if kind == "busy":
        return "no_responde"
    if st.get("who") == "student":
        return DE_ALUMNO
    text = str(e)
    for mot, rx in FRASES:
        if rx.search(text):
            return mot
    return ""


def permiso_reiniciar():
    """Lo que dijo el alumno de reiniciar una máquina colgada: "siempre", "nunca" o "" (preguntar)."""
    try:
        got = (core.MEM / PERMISO_REINICIAR).read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return got if got in REINICIAR else ""


def poner_permiso_reiniciar(valor):
    """Guarda "siempre" o "nunca"; cualquier otra cosa lo borra (vuelve a preguntar). True si se ha podido."""
    f = core.MEM / PERMISO_REINICIAR
    try:
        if valor in REINICIAR:
            core.MEM.mkdir(parents=True, exist_ok=True)
            f.write_text(valor + "\n", encoding="utf-8")
        else:
            f.unlink(missing_ok=True)
        return True
    except OSError:
        return False


class Reiniciada(core.Stuck):
    """La máquina se ha reiniciado (estaba colgada) y el paso no se puede repetir sin miedo: falla con esta frase."""


def _distancia(a, b):
    """Cuántas letras hay que cambiar, quitar, poner o intercambiar (dos de al lado) para pasar de `a` a `b`."""
    d = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for x in range(len(a) + 1):
        d[x][0] = x
    for y in range(len(b) + 1):
        d[0][y] = y
    for x in range(1, len(a) + 1):
        for y in range(1, len(b) + 1):
            d[x][y] = min(d[x - 1][y] + 1, d[x][y - 1] + 1, d[x - 1][y - 1] + (a[x - 1] != b[y - 1]))
            if x > 1 and y > 1 and a[x - 1] == b[y - 2] and a[x - 2] == b[y - 1]:
                d[x][y] = min(d[x][y], d[x - 2][y - 2] + 1)
    return d[-1][-1]


def es_errata(mal, bien):
    """¿`mal` es `bien` con una errata CLARA de teclear? Dos letras de al lado cambiadas de sitio («mkdri», «gerp», «cta»),
    una letra repetida de más («nanoo»), una que falta («sytemctl», «usradd»; nombres de 4 letras o más) o, en nombres de 5
    o más, una sola letra cambiada. Nada más: «mv» → «md», «whois» → «who», «dstat» → «stat» o «bat» → «cat» son OTRO
    programa, no una errata (revisión del 31-12). Sin mirar mayúsculas."""
    a, b = str(mal or "").lower(), str(bien or "").lower()
    if a == b or min(len(a), len(b)) < 3:
        return False
    if len(a) == len(b):
        diff = [k for k in range(len(a)) if a[k] != b[k]]
        if len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]]:
            return True
        return len(diff) == 1 and len(a) >= 5
    if len(a) == len(b) + 1:      # una de más: solo si repite la de al lado
        return any(a[:k] + a[k + 1:] == b and ((k > 0 and a[k] == a[k - 1]) or (k + 1 < len(a) and a[k] == a[k + 1]))
                   for k in range(len(a)))
    if len(b) == len(a) + 1 and len(a) >= 4:      # una de menos
        return any(b[:k] + b[k + 1:] == a for k in range(len(b)))
    return False


def programa_parecido(prog, os_kind="linux"):
    """El programa corriente (`CONOCIDOS`) del que el que no existe es una errata clara (`es_errata`), si es UNO solo; si
    no, "". En Windows sin mirar mayúsculas."""
    name = str(prog or "").rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    key = name.lower()
    if not key:
        return ""
    best = []
    for c in CONOCIDOS.get("windows" if os_kind == "windows" else "linux", ()):
        if c.lower() == key:
            return ""      # (existe con ese nombre: lo que falla es otra cosa)
        if es_errata(key, c):
            best.append(c)
    return best[0] if len(best) == 1 else ""


def cambia_programa(cmd, prog, nuevo):
    """La misma orden con SOLO el programa `prog` cambiado por `nuevo` (con su ruta delante, solo el nombre), allí donde
    está como PROGRAMA de un trozo (`term.programs`): no si sale como dato («echo gerp > f; gerp net f» cambia el segundo,
    no el texto del echo). "" si no se encuentra."""
    import term      # (como lo lee la terminal)
    cmd = str(cmd or "")
    rx = re.compile(r"(?<![\w.-])((?:[\w./\\-]*[/\\])?)" + re.escape(str(prog).rsplit("/", 1)[-1]) + r"(?![\w.-])")
    before = term.programs(cmd)
    for m in rx.finditer(cmd):
        new = cmd[:m.start()] + m.group(1) + nuevo + cmd[m.end():]
        after = term.programs(new)
        changed = [k for k in range(min(len(before), len(after))) if before[k] != after[k]]
        if len(before) == len(after) and len(changed) == 1:
            return new
    return ""


def _sin_efecto(old, new, prog):
    """¿Teclear `new` (la orden `old` con el programa `prog` corregido) no repite nada que ya se hizo? Sí si la orden de
    antes no llegó a hacer nada (`term.ran_nothing`: el programa que falta es el primero y lo de detrás va con `&&`) o si
    la corregida entera se puede repetir sin miedo. Con «echo … >> /etc/hosts && sytemctl …» o «… | tee -a f | grpe x»,
    lo de antes del programa que falta YA se ejecutó: no se vuelve a teclear."""
    import consulta      # (dentro: consulta importa este archivo)
    import term
    return term.ran_nothing(old, prog) or consulta._repetible_orden(new)


def en_llano(mot):
    """El motivo dicho en llano ("" si no se sabe)."""
    return EN_LLANO.get(mot or "", "")


def _repetible(st):
    """¿Repetir el paso no hace daño? (la regla del Asistente: `herramientas.paso_repetible`)."""
    try:
        from herramientas import paso_repetible      # (dentro: herramientas importa el motor)
    except Exception:  # noqa: BLE001  (sin poder saberlo, como si no se pudiera)
        return False
    try:
        return bool(paso_repetible(st))
    except Exception:  # noqa: BLE001
        return False


class Desatasco:
    """La parte del ejecutor que desatasca un paso sin IA, lo deja para el final si no sale y le da la segunda vuelta."""

    # ---------------------------------------------------------------- desatascar

    def desatascar(self, i, e, tried=None, mot=None, mirar=None):
        """Mira otra vez la pantalla y aplica la receta del motivo del fallo `e` del paso `i`. Devuelve "retry" (ha
        cambiado algo: hay que repetir el paso), "hecho" (lo que pedía el paso ya está hecho) o "" (no hay nada que hacer
        sin la persona, o no ha servido). `mot`: el motivo, si ya se sabe. `mirar`: desde una tarjeta que espera, la
        comprobación de que ya se ha arreglado (entonces solo se mira otra vez, con paciencia, sin tocar nada).
        Una pasada por paso, motivo y vuelta; como mucho `PASADA_SECS`; nunca dentro de otra pasada."""
        d = self.__dict__
        mot = mot if mot is not None else motivo(self, e)
        if not mot or mot == DE_ALUMNO or d.get("_desatascando") or self.on_pc():
            return ""
        if e is not None and 0 <= i < len(self.steps) and self.ya_tecleo_a_ciegas(i, mot):
            return ""      # (una respuesta o una tecla ya tecleadas: ninguna receta puede acabar en «repite el paso»)
        # (solo mirar, desde una tarjeta que espera, no gasta la receta de verdad de ese paso y motivo)
        key = (i, mot, d.get("_vuelta") or 0, mirar is not None)
        done = d.setdefault("_desatascados", set())
        if key in done:
            return ""
        receta = getattr(self, "_receta_" + mot, None)
        if receta is None:
            return ""
        done.add(key)
        d["_desatascando"], d["_desatasco_fin"] = True, time.time() + PASADA_SECS
        got = ""
        # (un paso que ya tecleó su orden, y esa orden no se puede repetir sin miedo: la receta puede arreglar la máquina
        # o la terminal, pero nunca acabar en «repite el paso», que la volvería a teclear)
        # (integridad) salvo si su programa no existía: no llegó a hacer nada, y la receta la corrige (`swap`)
        # (la receta solo la teclea corregida si no repite nada de lo que ya hizo: `_sin_efecto`)
        ya = e is not None and core.detalle_de(e).get("tecleado") and not _repetible(self._paso(i)) \
            and not core.detalle_de(e).get("no_existe")
        try:
            got = receta(i, e, mirar) or ""
            if ya and got == "retry":
                self.note(f"Paso {i + 1}: la terminal ya está libre, pero no repito la orden: ya se tecleó y repetirla "
                          "podría hacer daño.", i, interno=True)
                got = ""
        except (core.Stopped, Reiniciada, AssertionError):      # (AssertionError: el cerrojo de las pruebas)
            raise
        except Exception as x:  # noqa: BLE001  (desatascar es un extra: si algo falla, sigue lo de siempre)
            self.say("No he podido desatascarlo: sigo con lo de siempre.", "ia")
            self.note(f"Desatasco del paso {i + 1} ({mot}): {type(x).__name__}: {x}", i, interno=True)
            got = ""
        finally:
            d["_desatascando"] = False
        if got and tried is not None:
            tried.append(f"(desatasco: {mot})")
        return got

    def de_cero(self, i):
        """«Reintentar» en una tarjeta: el paso `i` vuelve a empezar su escalera, también el desatasco de cada motivo."""
        done = self.__dict__.get("_desatascados")
        if done:
            done.difference_update({k for k in done if k[0] == i})

    def desatascar_aqui(self, mot, mirar=None):
        """Lo mismo, desde un sitio que iba a enseñar una tarjeta de espera (pantalla en negro, programa que no responde…)
        en el paso de ahora. True si se ha arreglado."""
        try:
            return self.desatascar(self.i, None, None, mot, mirar) in ("retry", "hecho")
        except (core.Stopped, Reiniciada, AssertionError):
            raise
        except Exception:  # noqa: BLE001
            return False

    def _queda(self):
        """Segundos que le quedan a la pasada de ahora."""
        return self.__dict__.get("_desatasco_fin", 0) - time.time()

    def _mira_otra_vez(self, mirar, secs=ESPERA_SECS):
        """Espera mirando (cada 2 s) a que `mirar()` diga que ya está. True si sí."""
        end = time.time() + max(0.0, min(secs, self._queda()))
        while time.time() < end:
            self.sleep(2)
            try:
                if mirar():
                    return True
            except (core.Stopped, AssertionError):
                raise
            except Exception:  # noqa: BLE001  (mirar puede fallar un momento: se vuelve a mirar)
                pass
        return False

    def _paso(self, i):
        return self.steps[i] if 0 <= i < len(self.steps) else {"fn": "", "a": []}

    def _orden(self, i):
        """La orden que teclea el paso `i` (ya con sus datos puestos), o ""."""
        st = self._paso(i)
        if st["fn"] not in ORDENES or not st.get("a"):
            return ""
        try:
            return str(self.swap.get(i) or self.subst(st["a"][0])).strip()
        except Exception:  # noqa: BLE001
            return ""

    def _receta_negra(self, i, e, mirar):
        """Pantalla en negro: si VirtualBox dice que la máquina está en pausa, apagada o con el estado guardado, se
        reanuda o se enciende (`arreglo_vbox`, sin perder nada); si no, UNA pulsación de Mayúsculas (no escribe nada, ni en
        un campo de contraseña) y un barrido del ratón; luego se mira otra vez."""
        if self._vbox_suave(i, e, "negra") == "retry":
            return "retry"
        m = self.machine()
        self.say("La pantalla sigue en negro: pruebo a despertarla con la tecla Mayúsculas (no escribe nada).", "ia")
        m.key("shift")
        self.sleep(1.5)
        try:
            fleet.wake(m)
        except AssertionError:      # (el cerrojo de las pruebas: no se lo traga nadie)
            raise
        except Exception:  # noqa: BLE001  (una máquina sin ratón: basta la tecla)
            pass
        check = mirar or (lambda: self.look(fresh=True)["state"]["kind"] != "off")
        return "retry" if self._mira_otra_vez(check, 6) else ""

    def _receta_no_responde(self, i, e, mirar):
        """Un programa no responde: esperar un poco más y volver a mirar (nunca «Forzar la salida»)."""
        self.say("Un programa no responde: espero un poco más y vuelvo a mirar.", "ia")
        check = mirar or (lambda: self.look(fresh=True)["state"].get("kind") != "busy")
        return "retry" if self._mira_otra_vez(check) else ""

    def _receta_tapado(self, i, e, mirar):
        """Algo tapa: lo que abrió la app en los últimos pasos y sigue abierto se cierra con la lista cerrada de
        rectificar (Escape, «Cancelar»…; nunca aceptar nada); si no, un Escape solo si lo de delante puede ser algo que tapa
        (`escape_risk`: ni la ventana del paso, ni un diálogo con botones, ni una ventana con su barra). Desde una tarjeta
        de rectificar (`mirar`), solo se mira otra vez: lo de cerrar ya lo ha intentado ella."""
        if mirar is not None:
            self.settle(3)
            return "retry" if self._mira_otra_vez(mirar, 6) else ""
        lk = self.look(fresh=True)
        if screen.needs_student(lk["state"]):
            return ""
        try:
            s, own, _ = self._open_snap(self._snaps().get(self.cur))
        except Exception:  # noqa: BLE001  (sin fotos de rectificar: no hay nada abierto por la app que se sepa)
            s = own = None
        if own:
            if self.back_out(s, own) == "ok":
                self.say("Lo que tapaba lo había abierto la app: lo he cerrado sin aceptar nada.", "warn")
                return "retry"
            return ""
        lk = self.look(fresh=True)
        win = (self.subst(self._paso(i).get("w") or "") or "").strip() or None
        self.screen = lk["png"]
        if self.students_screen(lk["items"], lk["state"]) or self.escape_risk(lk["items"], win):
            return ""
        m = self.machine()
        before, sent = lk["png"], getattr(m, "last_input", None)
        self.say("Algo puede estar tapando lo que hace falta: pulso Escape para cerrarlo.", "warn")
        m.key("Escape")
        png = self.after_input(limit=2.0)
        if vmlib.changed_share(before, png) <= 0.03:      # no ha cambiado nada: ni ha cerrado ni ha abierto nada
            self.snap_keep(sent)
            return ""
        return "retry"

    def _receta_sin_foco(self, i, e, mirar):
        """La ventana del paso no está delante: con `dins`, un clic en la barra de título de esa ventana (si se ve);
        en un paso de terminal, el clic que le da el teclado a la terminal ya localizada."""
        st = self._paso(i)
        win = (self.subst(st.get("w") or "") or "").strip()
        lk = self.look(fresh=True)
        if screen.needs_student(lk["state"]):
            return ""
        m = self.machine()
        if win:
            b = recover._win_box(lk["png"], lk["items"], win)
            if not b or recover._win_front(lk["png"], lk["items"], win) is True:
                return ""
            self.say(f"La ventana «{win}» está detrás: la traigo delante con un clic en su barra de título.", "warn")
            m.click((b[0] + b[2]) // 2, b[1] + 8)
            self.after_input(limit=2.0)
            return "retry"
        box = (self.terms.get(self.cur) or {}).get("box")
        if st["fn"] in TERMINAL and box:
            self.say("Le doy el teclado a la terminal con un clic y repito el paso.", "ia")
            self._focus(box)
            return "retry"
        return ""

    def _receta_terminal_ocupada(self, i, e, mirar):
        """La terminal está ocupada: un paginador se cierra con «q»; Ctrl+C SOLO si lo que corre es la orden que la app
        tecleó en este paso y repetirla no hace daño; si no, esperar un poco por si termina."""
        ts = self.terms.get(self.cur) or {}
        box, m = ts.get("box"), self.machine()
        lk = self.look(fresh=True)
        if screen.needs_student(lk["state"]):
            return ""
        try:
            _, rows, w = self._scan(lk["png"])
        except Exception:  # noqa: BLE001
            rows, w = [], None
        last = rows[-1]["text"] if rows else ""
        if w in ("pager", "more") or PAGINADOR.search(last):
            self.say("La terminal está enseñando un texto largo: lo cierro con «q».", "ia")
            m.key("q")
            self.after_input(box)
            return "retry"
        cmd, sent = self._orden(i), str(ts.get("sent") or "").strip()
        # (la tecleó ESTE paso: una orden igual de un paso anterior que sigue corriendo no se corta; `sent_i` lo apunta
        # la terminal al teclear, y si falta, como antes)
        mine = ts.get("sent_i", i) == i
        if cmd and mine and " ".join(sent.split()) == " ".join(cmd.split()) and _repetible(self._paso(i)):
            self.say(f"La terminal sigue con «{cmd[:50]}», que ha lanzado este paso: la corto con Ctrl+C y la repito (se "
                     "puede repetir sin miedo).", "warn")
            m.key("ctrl+c")
            self.after_input(box)
            return "retry"
        if cmd and mine and " ".join(sent.split()) == " ".join(cmd.split()):
            self.say(f"La terminal sigue con «{cmd[:50]}», que ha lanzado este paso: no la corto, porque no se puede "
                     "repetir sin perder lo hecho; espero un poco por si termina.", "ia")
        else:
            self.say("La terminal sigue ocupada con algo que no ha lanzado este paso: no lo corto; espero un poco por si "
                     "termina.", "ia")
        before = lk["png"]
        return "retry" if self._mira_otra_vez(lambda: vmlib.changed_share(before, m.screenshot()) > 0.003, 12) else ""

    def _receta_sin_terminal(self, i, e, mirar):
        """No hay una terminal lista. Un `exit`/`logout` sin ninguna terminal a la vista ya está hecho. Si la pantalla es
        de bloqueo o de inicio de sesión, es cosa de la persona: la tarjeta de sesión de siempre (`guard`). Si no, se
        prepara la máquina (se olvida dónde estaba la terminal y se espera a que la pantalla sea usable) y se repite UNA vez
        (el freno de no abrir otra terminal encima sigue: no se olvida la que ya se lanzó)."""
        lk = self.look(fresh=True)
        if screen.needs_student(lk["state"]):
            self.guard()      # (inicio de sesión, bloqueo, contraseña: la tarjeta de siempre; sigue sola al acabar)
            return "retry"
        try:
            box, _, _ = self._scan(lk["png"])
        except Exception:  # noqa: BLE001
            box = None
        cmd = self._orden(i)
        if self._paso(i)["fn"] == "executa" and cmd.lower() in ("exit", "logout") and box is None:
            self.say("Lo que pedía este paso (cerrar la terminal) ya está hecho: no hay ninguna terminal abierta.", "ia")
            return "hecho"
        ts = self.terms.get(self.cur)
        if isinstance(ts, dict):
            ts.update(box=None, photo=None)
        self._looks.pop(self.cur, None)
        self._good.pop(self.cur, None)
        self.say("No consigo una terminal lista: vuelvo a mirar la máquina desde el principio y repito el paso una vez.", "warn")
        self.guard()
        return "retry"

    # ---------------------------------------------------------------- la orden cuyo programa no existe (integridad)

    def _receta_orden_fallida(self, i, e, mirar):
        """(integridad, tarea 1) La orden del paso `i` no ha hecho nada porque su programa no existe (`term.command_missing`,
        apuntado en el detalle del fallo como `no_existe`). Sin IA: si el propio aviso propone UNA orden, o un programa
        corriente de la máquina está a 1 o 2 letras (`programa_parecido`), se teclea la MISMA orden con solo ese nombre
        cambiado, si pasa el cerrojo (`cerrojo_corregida`). La orden de antes no llegó a ejecutarse: teclearla corregida no
        es repetirla. Si el programa no está instalado, no se instala nada: "" (el paso queda como no hecho, con su porqué).
        Devuelve "retry" (el paso se repite ya con la orden corregida, `swap`) o ""."""
        det = core.detalle_de(e) if e is not None else {}
        if not det.get("no_existe") or det.get("instalar") or mirar is not None or self.on_pc():
            return ""
        old = self._orden(i)
        new, why = self.orden_corregida(old, det)
        if not new:
            if why:
                self.note(f"Paso {i + 1}: no corrijo «{old[:50]}» sola: {why}.", i, interno=True)
            return ""
        self.swap[i] = new
        self.__dict__.setdefault("_corregidas", {})[i] = new
        self.say(f"La orden estaba mal escrita («{det['no_existe']}» no existe en la máquina): la tecleo corregida, «{new[:80]}».",
                 "warn")
        return "retry"

    def _no_corrio(self, i, e):
        """¿El fallo `e` del paso `i` es una orden cuyo programa no existe y que, por eso, no llegó a hacer NADA
        (`term.ran_nothing`)? Una que se quedó a medias («echo … >> f && frobx») sí hizo algo."""
        import term
        prog = core.detalle_de(e).get("no_existe") if e is not None else ""
        return bool(prog) and term.ran_nothing(self._orden(i), prog)

    def orden_corregida(self, old, det):
        """(La orden corregida, "") o ("", por qué no). El programa nuevo: el que propone el aviso (`propone`) o el corriente
        más parecido; el resto de la orden, igual."""
        prog = det.get("no_existe") or ""
        nuevo = det.get("propone") or programa_parecido(prog, self.os_kind())
        if det.get("propone") and _distancia(str(prog).rsplit("/", 1)[-1].lower(), str(nuevo).lower()) > 2:
            nuevo = ""      # (lo que propone el aviso es siempre un nombre parecido: si no, no me fío)
        if not nuevo:
            return "", "no sé qué programa quería decir"
        new = cambia_programa(old, prog, nuevo)
        if not new or new == old:
            return "", "no encuentro el programa en la orden"
        why = self.cerrojo_corregida(old, new, prog, nuevo)
        return ("", why) if why else (new, "")

    def cerrojo_corregida(self, old, new, prog, nuevo):
        """El mismo cerrojo que la orden que corrige la IA (`recover._ai_retype`): por qué NO se teclea sola, o "". Un solo
        renglón, sin datos tachados, sin contraseñas, nada que pida permiso al alumno (`peligro`), ningún programa de los que
        nunca van solos (`consulta.NO_SOLA`), y que no repita lo que ya hizo la orden de antes (`_sin_efecto`). Lo demás
        de la orden es igual por construcción (`cambia_programa` solo toca el nombre del programa)."""
        import consulta      # (dentro: consulta importa este archivo)
        import peligro
        if not new or "\n" in new or "\r" in new or len(new) > 200:
            return "tiene que ser una sola orden, en un renglón"
        if "•••" in new:
            return "lleva un dato tachado"
        base = str(nuevo).rsplit("/", 1)[-1].lower()
        if base in consulta.NO_SOLA or base in recover._DESTROY - {"cp", "mv", "ln", "tee", "touch", "chmod", "chown",
                                                                  "chgrp"} or base in ("rm", "rmdir", "del", "erase", "rd"):
            return f"«{nuevo}» no es de los programas que tecleo sola"
        if peligro.clave_en_orden(new) or peligro.peligrosa(new):
            return "esa orden no la tecleo sola: lleva una contraseña o puede estropear algo"
        if not _sin_efecto(old, new, prog):
            return "una parte de la orden ya se ha ejecutado y no se puede repetir sin miedo"
        return ""

    def programa_cambiado(self, k, old, new):
        """(Para el cerrojo de la IA, `recover._ai_retype`) Si el paso `k` falló porque el programa de su orden no existe y
        la orden `new` que propone la IA cambia ese programa por el que propone el aviso o por uno corriente a 1–2 letras,
        la orden vieja con ese programa ya cambiado (para comparar lo demás con las reglas de siempre); si no, ""."""
        det = (self.__dict__.get("_sin_programa") or {}).get(k) or {}
        prog = det.get("no_existe")
        if not prog or det.get("instalar"):
            return ""
        import term      # (como lo lee la terminal)
        nuevos = [p for p in term.programs(new) if p.lower() != str(prog).lower()]
        viejos = {p.lower() for p in term.programs(old)}
        for nuevo in nuevos:
            if nuevo.lower() in viejos:
                continue
            base = nuevo.rsplit("/", 1)[-1]
            ok = (det.get("propone") and base.lower() == str(det["propone"]).lower()) or \
                es_errata(str(prog).rsplit("/", 1)[-1], base)
            if ok and not self.cerrojo_corregida(old, cambia_programa(old, prog, base), prog, base):
                return cambia_programa(old, prog, base)
        return ""

    def _receta_colgada(self, i, e, mirar):
        return self.arreglo_vbox(i, e, "colgada", mirar=mirar)

    def _receta_vbox(self, i, e, mirar):
        return self.arreglo_vbox(i, e, "vbox")

    # ---------------------------------------------------------------- VirtualBox (solo por la lista cerrada de vbox.py)

    def _nombre_vbox(self):
        """El nombre en VirtualBox de la máquina del paso ("" en este ordenador o si no se sabe)."""
        if self.on_pc():
            return ""
        real = self.__dict__.get("vm_real") or {}
        return str(getattr(self.vms.get(self.cur), "name", "") or real.get(self.cur) or "")

    def vbox_sin_perder(self):
        """Desde fuera de una pasada (la terminal que no responde, `engine.hung`): lo de VirtualBox que no pierde nada
        (reanudar la que está en pausa, encender la apagada). True si ha hecho algo."""
        if self.on_pc() or self.__dict__.get("_desatascando"):
            return False
        return self._vbox_suave(self.i, None, "colgada") == "retry"

    def _vbox_suave(self, i, e, mot):
        """`arreglo_vbox` sin reiniciar; si VirtualBox no contesta (o no está), "" sin más."""
        try:
            return self.arreglo_vbox(i, e, mot, reiniciar=False)
        except (core.Stopped, Reiniciada, AssertionError):      # (AssertionError: el cerrojo de las pruebas)
            raise
        except Exception as x:  # noqa: BLE001  (VirtualBox es un extra: si no se puede mirar, lo de siempre)
            self.note(f"VirtualBox, paso {i + 1}: {type(x).__name__}: {x}", i, interno=True)
            return ""

    def arreglo_vbox(self, i, e, mot, reiniciar=True, mirar=None):
        """Lo que se arregla desde VirtualBox, de menos a más, y solo con las operaciones de `vbox.py`:
        - en pausa: se reanuda (no se pierde nada, no se pregunta);
        - apagada, abortada o con el estado guardado: se enciende por el camino de siempre del motor (la puesta a punto:
          espera al arranque y, si pide iniciar sesión, la tarjeta de siempre, que es del alumno);
        - colgada del todo (`mot` «colgada», ya pasadas las esperas): se reinicia con el permiso del alumno
          (`_permiso_reiniciar`), una sola vez por máquina y práctica, y se espera al arranque (`guard`). Si después
          repetir el paso no es seguro (una orden que no se repite sin miedo, algo tecleado a ciegas), el paso falla con su
          frase (`Reiniciada`) en vez de repetirse.
        Con «colgada» o «vbox», además, el consejo para el resumen final si la máquina mejoraría con otro ajuste (nada se
        cambia en mitad de la práctica). `mirar`: la comprobación de que la máquina ha vuelto (desde `engine.hung`), que se
        mira otra vez justo antes de reiniciar. Devuelve "retry" si ha cambiado algo, o ""."""
        name = self._nombre_vbox()
        if not name:
            return ""
        est = vbox.estado(name)
        if not est.get("ok"):
            return ""
        clase = (est.get("datos") or {}).get("clase") or ""
        llano = (est.get("datos") or {}).get("llano") or clase
        if clase == "pausada":
            if not vbox.reanudar(name).get("ok"):
                return ""
            self.say(f"«{name}» estaba en pausa en VirtualBox: la he reanudado (no se pierde nada).", "warn")
            self._pantalla_nueva()
            return "retry"
        if clase in ("apagada", "guardada"):
            self.say(f"«{name}» está {llano} en VirtualBox: la enciendo y espero a que arranque.", "warn")
            return "retry" if self._encender_de_nuevo() else ""
        if mot in ("colgada", "vbox"):
            self._consejos_vbox(name)
        if mot != "colgada" or not reiniciar or clase not in ("encendida", "colgada"):
            return ""
        return self._reiniciar_colgada(i, name, clase, mirar)

    def _pantalla_nueva(self):
        """Lo que se sabía de la pantalla y la terminal de la máquina de ahora ya no vale."""
        for d in (self.terms, self._looks, self._good):
            d.pop(self.cur, None)
        self.__dict__["_felt_at"] = None

    def _encender_de_nuevo(self):
        """Suelta la máquina y la vuelve a preparar como al empezar (`engine.prepare`: la enciende, espera al arranque y
        saca la tarjeta de inicio de sesión si hace falta). True si vuelve a estar lista."""
        self._pantalla_nueva()
        self.reconnect()
        try:
            self.machine()
        except core.Stopped:
            raise
        except vmlib.VMError:
            return False
        return self.cur in self.vms

    def _permiso_reiniciar(self, name):
        """¿Se puede reiniciar `name`? Con «ask» en «Código», nunca (ni con «siempre» guardado): la tarjeta de siempre le
        dice al alumno que la reinicie él, como antes. Con «auto», «ia» o en el Asistente, lo recordado («siempre» /
        «nunca») manda; si no hay nada, UNA tarjeta (es un permiso: reiniciar pierde lo que no esté guardado dentro de la
        máquina)."""
        if not self.automatico():
            return False
        got = permiso_reiniciar()
        if got in REINICIAR:
            return got == "siempre"
        ans = self.ask("vm", f"La máquina «{name}» no responde. ¿La reinicio? Se pierde lo que no esté guardado dentro de "
                             "ella.", options=[SI_SIEMPRE, SOLO_ESTA, NO_REINICIES], permiso="reiniciar")
        if ans == SI_SIEMPRE:
            poner_permiso_reiniciar("siempre")
            self.say("Me lo apunto: reiniciaré sola las máquinas que se cuelguen (se cambia en Ajustes).")
        elif ans == NO_REINICIES:
            poner_permiso_reiniciar("nunca")
            self.say("Me lo apunto: no reinicio ninguna máquina (se cambia en Ajustes).")
        return ans in (SI_SIEMPRE, SOLO_ESTA)

    def _reiniciar_colgada(self, i, name, clase, mirar=None):
        """Reinicia la máquina colgada (con permiso, una vez por máquina y práctica) y espera a que vuelva. Antes vuelve a
        mirarla: solo con una prueba fresca de que sigue colgada (lo tecleado en ESTE paso no sale, `frozen`, o la espera de
        `engine.hung`, que trae su `mirar`); en la segunda vuelta, lo que se vio en la primera ya no vale: se repite el paso
        y, si se vuelve a colgar, entonces. Y, si para el permiso ha hecho falta preguntar, se mira otra vez después."""
        d = self.__dict__
        d.pop("_sin_reiniciar", None)      # (lo de una vez anterior no vale para esta)
        hechas = d.setdefault("_reiniciadas", set())
        if name in hechas:
            return ""
        if mirar is None and not self.frozen():
            self.note(f"No reinicio «{name}»: ahora no hay señales de que siga colgada. Repito el paso.", i, interno=True)
            return ""
        if not self._permiso_reiniciar(name):
            d["_sin_reiniciar"] = name
            return ""
        if mirar is not None and self._ha_vuelto(mirar):
            self.say(f"«{name}» ha vuelto a responder sola: no la reinicio.", "warn")
            return "retry"
        hechas.add(name)
        self.say(f"«{name}» no responde: la reinicio desde VirtualBox y espero a que arranque.", "warn")
        if clase == "colgada":      # (VirtualBox la ha dado por perdida: se apaga y se vuelve a encender)
            ok = vbox.hacer("apagar_forzado", {"maquina": name}).get("ok") and self._encender_de_nuevo()
        else:
            ok = bool(vbox.reiniciar(name).get("ok"))
            if ok:
                self._pantalla_nueva()
                self.guard()      # (el arranque; si pide iniciar sesión, la tarjeta de siempre: eso es del alumno)
        if not ok:
            self.say(f"No he podido reiniciar «{name}» desde VirtualBox.", "warn")
            return ""
        self.note(f"He reiniciado «{name}» desde VirtualBox porque no respondía.", i, interno=False)
        st = self._paso(i)
        if st["fn"] in A_CIEGAS or (st["fn"] in ORDENES and not _repetible(st)):
            raise core.con_motivo(Reiniciada(
                f"He reiniciado «{name}», que no respondía. No repito este paso: ya se había tecleado y repetirlo podría "
                "hacer daño o escribir donde no toca."), "colgada")
        return "retry"

    def _ha_vuelto(self, mirar):
        """¿La comprobación de `engine.hung` dice ya que la máquina responde? (si falla al mirar, no)"""
        try:
            return bool(mirar())
        except (core.Stopped, AssertionError):
            raise
        except Exception:  # noqa: BLE001
            return False

    def _consejos_vbox(self, name):
        """Una vez por máquina: lo que mejoraría en su configuración de VirtualBox, como consejo para el resumen final
        (con la máquina apagada lo cambia el alumno, o el Asistente si se lo pide). Solo mira."""
        dichos = self.__dict__.setdefault("_aconsejadas", set())
        if name in dichos:
            return
        dichos.add(name)
        f = vbox.consultar(name)
        datos = (f.get("datos") or {}) if f.get("ok") else {}
        if not datos:
            return
        if datos.get("raton") and datos["raton"] != "usbtablet":
            self.note(f"Consejo para «{name}»: con la máquina apagada, ponle en VirtualBox el ratón «Tableta USB» "
                      "(Configuración → Sistema → Dispositivo apuntador). Así los clics caen donde toca.", interno=False)
        mem, sistema = datos.get("memoria") or 0, str(datos.get("sistema") or "")
        want = next((mb for rx, mb in MEMORIA_WINDOWS if rx.search(sistema)), 0)
        if mem and want and mem < want:
            self.note(f"Consejo para «{name}»: tiene {mem} MB de memoria y {sistema.split(' (')[0]} va mejor con {want} MB "
                      "o más. Si tu ordenador va sobrado, súbesela en VirtualBox con la máquina apagada (Configuración → "
                      "Sistema).", interno=False)

    # ---------------------------------------------------------------- dejar para el final

    def _mapa(self):
        """(apartado, máquina) de cada paso: el apartado cuenta los `titol`; la máquina, como al retomar (`replay_until`)."""
        d = self.__dict__
        out = d.get("_mapa_pasos")
        if out is not None and len(out) == len(self.steps):
            return out
        part, cur, out = 0, "vm", []
        for st in self.steps:
            fn, a = st["fn"], st.get("a") or []
            if fn == "titol":
                part += 1
            elif fn == "vm" and a:
                cur = a[0]
            elif fn in ("pc", "pc_obre", "pc_ip") and a:
                cur = "pc:" + a[0]
            out.append((part, cur))
        d["_mapa_pasos"] = out
        return out

    def vuelta(self):
        """0 en la primera pasada; 2 durante la segunda vuelta; 3 cuando ya se ha dado."""
        return self.__dict__.get("_vuelta") or 0

    def ya_tuvo_escalera(self, i):
        """En la segunda vuelta, ¿el paso `i` es uno de los dejados para el final? (ya tuvo su escalera entera, con lo
        recordado, el rescate y la IA: al final no se repiten ni se gasta una consulta más por él; lo que esperaba detrás
        de él, en cambio, aún no los ha tenido)."""
        return self.vuelta() >= 2 and any(p["i"] == i for p in self.__dict__.get("_aparcados") or ())

    def pendientes(self):
        """Los pasos que se han dejado para el final y aún no están ni hechos ni dados por no hechos (durante la segunda
        vuelta, los que quedan por volver a intentar): [{"i", "msg", "por"?}]."""
        d = self.__dict__
        if self.vuelta() >= 3:
            return []
        gone = set(self.done_steps) | {f["i"] for f in self.failed}
        return ([{"i": p["i"], "msg": p["msg"]} for p in d.get("_aparcados") or () if p["i"] not in gone]
                + [{"i": x["i"], "msg": x["msg"], "por": x["por"]} for x in d.get("_detras") or () if x["i"] not in gone])

    def cerrar_pendientes(self):
        """La práctica acaba sin la segunda vuelta entera (se ha parado, o algo la ha cortado): lo dejado para el final
        que no está hecho queda como no hecho, con su porqué (en el resumen, en la página, en el Word y en el registro):
        nunca como hecho."""
        d = self.__dict__
        gone = set(self.done_steps) | {f["i"] for f in self.failed}
        roots = {p["i"]: p for p in d.get("_aparcados") or ()}
        for p in sorted(roots.values(), key=lambda p: p["i"]):
            if p["i"] not in gone:
                self.failed.append(self.no_hecho(p["i"], f"{p['msg']} {NO_LLEGUE}", p.get("motivo"), otra_vez=False))
                gone.add(p["i"])
        for x in d.get("_detras") or ():
            if x["i"] not in gone:
                self.failed.append({"i": x["i"], "msg": f"no lo he hecho: va detrás del paso {x['por'] + 1} y la práctica se "
                                                        "ha parado antes de volver a ellos", "por": x["por"]})
                gone.add(x["i"])

    def aparcar(self, i, e, msg, mot):
        """¿Se deja para el final el paso `i`, que no ha salido? Solo en la primera pasada, con «auto» o «ia», si no es
        cosa de la persona y si repetirlo más tarde puede cambiar algo: un fallo que se puede reintentar o uno cuya causa
        está en la máquina. Tampoco lo que ya se rectificó con su escalera entera. True si se ha apartado."""
        if (self.vuelta() or getattr(self, "onfail", "ask") not in ("auto", "ia") or mot == DE_ALUMNO
                or core.detalle_de(e).get("rectificado")):
            return False
        retry = isinstance(e, vmlib.VMError) and not isinstance(e, core.NoRetry)
        det = core.detalle_de(e)
        if det.get("no_existe") and not det.get("instalar"):
            return False      # (integridad) una orden mal escrita que no se ha podido corregir: esperar no la arregla
        if not (retry or mot in DE_MAQUINA or det.get("instalar")):      # (falta un programa: un paso de después puede
            return False                                                   # instalarlo)
        if self.ya_tecleo_a_ciegas(i, mot):      # (no se promete una segunda vez que no se va a dar)
            return False
        part, vid = self._mapa()[i]
        p = {"i": i, "msg": msg, "motivo": mot, "part": part, "vid": vid}
        if self._no_corrio(i, e):
            p["no_corrio"] = True      # (su programa no existía: la orden no llegó a hacer nada, se puede volver a teclear)
        self.__dict__.setdefault("_aparcados", []).append(p)
        return True

    def detras_de_aparcado(self, i):
        """El paso aparcado del que depende `i` (del mismo apartado, en la misma máquina y por detrás), o None. Los del
        documento y el cambio de máquina se hacen siempre; un plan B, como siempre (corre si falla el de antes)."""
        st = self.steps[i]
        if self.vuelta() or st["fn"] in SIEMPRE or st.get("c") == "falla":
            return None
        mapa, parked = self._mapa(), self.__dict__.get("_aparcados") or ()
        got = next((p["i"] for p in parked if p["i"] < i and mapa[p["i"]] == mapa[i]), None)
        if got is None and (st["fn"] in MIRAN_SALIDA or st.get("c") == "surt"):
            # (encargo «preguntas», C) una comprobación de la salida de una orden aparcada (aunque vaya en otro apartado):
            # espera con ella, para mirar su salida cuando se repita
            dep = getattr(self, "orden_sin_hacer", lambda: None)()
            k = dep["i"] if dep else None
            if k is not None and any(p["i"] == k for p in parked) and mapa[k][1] == mapa[i][1]:
                got = k
        return got

    def detras_de_fallado(self, i):
        """(segunda vuelta) Si `i` teclea a ciegas (`A_CIEGAS`), el paso de esta vuelta del que depende (mismo apartado,
        misma máquina y por detrás) y que sigue sin salir (o no se ha podido repetir), o None. Lo demás de detrás se hace
        como siempre tras un paso que no sale: cada uno busca su sitio y falla solo si no lo encuentra (un clic en «Sí»
        que completa el paso, una orden que mira el resultado…)."""
        st = self.steps[i]
        if self.vuelta() != 2 or st["fn"] not in A_CIEGAS or st.get("c") == "falla":
            return None
        mapa, bad = self._mapa(), {f["i"] for f in self.failed}
        return next((j for j in sorted(self.__dict__.get("_ronda") or ()) if j < i and j in bad and mapa[j] == mapa[i]),
                    None)

    def sin_hacer_detras(self, i, j):
        """(segunda vuelta) El paso `i` no se hace: va detrás del paso `j`, que sigue sin salir."""
        self.failed.append({"i": i, "msg": f"no lo hago: va detrás del paso {j + 1}, que sigue sin salir, y teclearía donde "
                                          "no toca", "por": j})
        self.note(f"No hago el paso {i + 1}: va detrás del paso {j + 1}, que sigue sin salir.", i=i, interno=True)

    def fallo_resuelto(self, i):
        """El paso `i` ha salido en la segunda vuelta: la foto de cuando falló en la primera pasada ya no hace falta."""
        try:
            (self.outdir / f"fallo-paso-{i + 1}.png").unlink(missing_ok=True)
        except OSError:
            pass

    def dejar_detras(self, i, p):
        """El paso `i` espera a la segunda vuelta porque depende del aparcado `p`."""
        self.__dict__.setdefault("_detras", []).append({"i": i, "por": p, "msg": f"lo dejo para el final: va detrás del paso {p + 1}"})
        self.note(f"Paso {i + 1}: lo dejo para el final, junto con el paso {p + 1}.", i=i, interno=True)

    # ---------------------------------------------------------------- la segunda vuelta

    def segunda_vuelta(self):
        """UNA sola vez, al acabar la primera pasada: por cada apartado y máquina con pasos dejados para el final, se
        prepara la máquina, se desatasca y se hace desde el primer pendiente, sin repetir lo ya hecho ni lo que ya se
        tecleó y no se puede repetir. Sin IA. Lo que siga sin salir queda en `failed` con su motivo."""
        d = self.__dict__
        roots = sorted(d.get("_aparcados") or (), key=lambda p: p["i"])
        if not roots or self.vuelta():
            return
        d["_vuelta"] = 2
        deps = list(d.get("_detras") or ())
        self.say(f"Segunda vuelta: vuelvo a {len(roots) + len(deps)} paso(s) que había dejado para el final.", "warn")
        first = {}
        for p in roots:
            first.setdefault((p["part"], p["vid"]), p)
        try:
            for p in sorted(first.values(), key=lambda p: p["i"]):
                self._otra_vez(p, [q for q in roots if (q["part"], q["vid"]) == (p["part"], p["vid"])], deps)
        finally:
            d["_vuelta"] = 3
            self.entries.sort(key=lambda e: e[0])      # (las capturas de la segunda vuelta, en su sitio del documento)
        mine = {p["i"] for p in roots} | {x["i"] for x in deps}
        bad = sorted({f["i"] for f in self.failed} & mine)
        good = len(mine) - len(bad)
        self.say(f"Segunda vuelta acabada: han salido {good} de {len(mine)}." +
                 (f" Siguen sin salir: {', '.join(str(k + 1) for k in bad)}." if bad else ""), "warn" if bad else "ok")

    def _otra_vez(self, p, roots, deps):
        """La segunda vuelta de un apartado en una máquina, desde su primer pendiente `p`."""
        here = {q["i"] for q in roots}
        todo = here | {x["i"] for x in deps if x["por"] in here}
        self.__dict__.setdefault("_ronda", set()).update(todo)      # (lo de detrás de uno que siga sin salir, no se hace)
        for q in roots:
            if not self._repetir(q):
                todo.discard(q["i"])
                self.failed.append(self.no_hecho(q["i"], f"{q['msg']} {NO_REPITO}", q["motivo"], otra_vez=False))
        self.failed[:] = [f for f in self.failed if f["i"] not in todo]
        if not todo:
            return
        start = min(todo)
        end = next((k for k in range(p["i"] + 1, len(self.steps)) if self.steps[k]["fn"] == "titol"), len(self.steps))
        end = max(end, max(todo) + 1)      # (una comprobación de otro apartado que esperaba la salida de una de estas)
        with self.busy:
            self.cur, self.i = p["vid"], p["i"]
            try:
                self.machine()
                if not self.on_pc():
                    self.guard()      # que la pantalla sea usable (arranque, pantalla dormida, la sesión: lo de siempre)
                # (el primer pendiente que no se repite no se desatasca: su receta podría acabar en «repite el paso» o en
                # «ya está hecho», y ninguna de las dos vale para él; lo de detrás lo hace cada paso al fallar)
                got = (self.desatascar(p["i"], core.con_motivo(vmlib.VMError(p["msg"]), p["motivo"]), None, p["motivo"])
                       if p["i"] in todo else "")
            except core.Stopped:
                raise
            except Exception as x:  # noqa: BLE001  (la máquina no está: los pasos lo dirán al fallar)
                self.say("No he podido preparar la máquina para la segunda vuelta: lo intento igual.", "warn")
                self.note(f"Segunda vuelta, paso {p['i'] + 1}: {type(x).__name__}: {x}", p["i"], interno=True)
                got = ""
            if got == "hecho":
                todo.discard(p["i"])
                self.done_steps.append(p["i"])
                self.fallo_resuelto(p["i"])
        self.pasos(start, end, todo)

    def ya_tecleo_a_ciegas(self, i, mot):
        """¿El paso `i` teclea a ciegas (`A_CIEGAS`: una respuesta, una tecla) y su fallo llegó DESPUÉS de teclear? Entonces
        no se repite nunca, ni ahora ni al final: lo tecleado caería en lo que haya en ese momento en la pantalla (una
        contraseña escrita en otra pregunta, a la vista). Con las causas de `NADA_ENVIADO` no llegó a teclearse."""
        return self.steps[i]["fn"] in A_CIEGAS and mot not in NADA_ENVIADO

    def _repetir(self, q):
        """¿Se puede volver a hacer al final el paso aparcado `q`? Una orden ya tecleada que no se puede repetir sin miedo,
        no (con las causas de `NADA_ENVIADO` no llegó a teclearse); una respuesta o una tecla ya tecleadas, tampoco."""
        st = self.steps[q["i"]]
        if self.ya_tecleo_a_ciegas(q["i"], q["motivo"]):
            return False
        return st["fn"] not in ORDENES or q["motivo"] in NADA_ENVIADO or bool(q.get("no_corrio")) or _repetible(st)

    def no_hecho(self, i, msg, mot, otra_vez=None):
        """Lo que se apunta en `failed` de un paso que no ha salido: el mensaje y, si se sabe, por qué en llano. `otra_vez`
        (se ha vuelto a intentar al final y tampoco): si no se dice, solo un paso dejado para el final que falla ahora, en
        la segunda vuelta (no uno que no se repite, ni uno de detrás, que en la segunda vuelta se hace por primera vez)."""
        f = {"i": i, "msg": msg}
        if mot:
            f["motivo"] = mot
            llano = en_llano(mot)
            if mot == "orden_fallida" and "el guion no contesta" in msg:      # (una pregunta cancelada: no es un error)
                llano = PREGUNTA_SIN_RESPUESTA
            elif mot == "orden_fallida" and "falta el programa" in msg.lower():      # (integridad) no está instalado
                llano = FALTA_PROGRAMA
            elif mot == "orden_fallida" and "no existe en la máquina" in msg:      # (integridad) mal escrita
                llano = NO_EXISTE
            if llano and llano.lower() not in msg.lower():
                f["porque"] = llano
        if otra_vez is None:
            otra_vez = self.vuelta() == 2 and any(p["i"] == i for p in self.__dict__.get("_aparcados") or ())
        if otra_vez:
            f["otra_vez"] = True
        return f
