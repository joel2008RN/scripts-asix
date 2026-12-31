"""pc_sistema: lo que el Asistente puede MIRAR del ordenador del alumno (capacidad F). Solo consultas, sin tarjeta.

Catálogo cerrado (todas de nivel 0: miran y no cambian nada):
    equipo     sistema, núcleo, procesador, memoria, escritorio y tiempo encendido (el nombre del equipo, solo con
               «nombre»: true, que vale solo si la persona lo ha preguntado: `pide_nombre`)
    memoria    memoria total, libre y de intercambio
    discos     cuánto ocupa y cuánto queda en cada disco (y en cuál está la carpeta personal)
    red        IP de cada tarjeta, puerta de enlace y DNS
    internet   ¿hay salida a internet? (un ping a un servidor público y un nombre resuelto)
    ping       ping a un sitio (de 1 a 10 veces)
    puertos    qué puertos están escuchando en este ordenador
    procesos   los que más memoria o procesador gastan (SIN su línea de órdenes: puede llevar contraseñas)
    servicios  los servicios en marcha y los que han fallado, o cómo está uno
    programas  si un programa está instalado, o cuántos hay

Cada operación da una RESPUESTA DIRECTA para el alumno (`texto`, en su idioma) y una observación corta para el modelo
(`obs`, tapada: sin usuario, equipo ni MAC). `entender(texto)` reconoce las preguntas de siempre («¿cuál es mi IP?»)
para contestarlas sin gastar consultas al modelo.

Puertas al ordenador de verdad (las pruebas las cambian por dobles; las de verdad revientan bajo el cerrojo):
    pc_base.ejecutar     para los programas (ip, ss, ping, systemctl, dpkg-query…)
    LECTOR               para los archivos del sistema (/proc, /sys, /etc/os-release…), con una lista cerrada de lo
                         que se puede leer: nunca /proc/N/cmdline ni /proc/N/environ.
"""
import ipaddress
import json
import os
import re
import time

import pc_base as B

# ================================================================ catálogo

OPS = {
    "equipo": {"nivel": 0, "args": ("nombre",), "segundos": 10},
    "memoria": {"nivel": 0, "args": (), "segundos": 5},
    "discos": {"nivel": 0, "args": (), "segundos": 10},
    "red": {"nivel": 0, "args": (), "segundos": 15},
    "internet": {"nivel": 0, "args": (), "segundos": 20},
    "ping": {"nivel": 0, "args": ("destino", "veces"), "segundos": 30},
    "puertos": {"nivel": 0, "args": (), "segundos": 10},
    "procesos": {"nivel": 0, "args": ("orden", "n"), "segundos": 10},
    "servicios": {"nivel": 0, "args": ("nombre", "de"), "segundos": 15},
    "programas": {"nivel": 0, "args": ("nombre",), "segundos": 30},
}

# Lo de fuera que mira «internet» (fijo: el modelo no lo elige)
PING_INTERNET = ("9.9.9.9", "1.1.1.1")
NOMBRE_INTERNET = "example.com"
ESPERA_CPU = 0.5            # entre las dos miradas a /proc para calcular el % de procesador

# ================================================================ textos (es, ca, en)

TEXTOS = {
    "op_mala": ("No sé hacer «{op}» con el sistema.", "No sé fer «{op}» amb el sistema.", "I can't do «{op}» with the system."),
    "falta": ("No puedo saberlo: falta «{prog}» en este ordenador.", "No ho puc saber: falta «{prog}» en aquest ordinador.",
              "I can't tell: «{prog}» is missing on this computer."),
    "no_salio": ("No he podido mirarlo ({motivo}).", "No ho he pogut mirar ({motivo}).", "I couldn't check it ({motivo})."),
    "parado": ("Has pulsado Parar: he parado.", "Has premut Atura: he parat.", "You pressed Stop: I stopped."),
    # equipo
    # (H4, REAL-PC-1: el nombre del equipo suele llevar el de la persona; solo sale si lo ha preguntado ella)
    "equipo": ("Tu ordenador: {so}, núcleo {nucleo} ({arq}). Procesador: {cpu} ({nucleos} núcleos). "
               "Memoria: {mem}. Escritorio: {escritorio} ({sesion}). Encendido desde hace {encendido}.",
               "El teu ordinador: {so}, nucli {nucleo} ({arq}). Processador: {cpu} ({nucleos} nuclis). "
               "Memòria: {mem}. Escriptori: {escritorio} ({sesion}). Encès des de fa {encendido}.",
               "Your computer: {so}, kernel {nucleo} ({arq}). Processor: {cpu} ({nucleos} cores). "
               "Memory: {mem}. Desktop: {escritorio} ({sesion}). On for {encendido}."),
    "equipo_nombre": ("Tu ordenador se llama «{nombre}».", "El teu ordinador es diu «{nombre}».",
                      "Your computer is called «{nombre}»."),
    "desconocido": ("no lo sé", "no ho sé", "unknown"),
    # memoria
    # (del lado de lo libre, como el disco: dicho de una sola manera)
    "memoria": ("Tienes {total} de memoria: quedan libres {libre} ({pct} % libre). Intercambio: {swap_usado} usados de {swap}.",
                "Tens {total} de memòria: en queden lliures {libre} ({pct} % lliure). Intercanvi: {swap_usado} usats de {swap}.",
                "You have {total} of memory: {libre} free ({pct} % free). Swap: {swap_usado} used of {swap}."),
    # discos
    "discos": ("Discos: {lista}.", "Discos: {lista}.", "Disks: {lista}."),
    # (H5: del lado de lo libre, que es lo que se pregunta; dicho de una sola manera)
    "disco": ("{donde}: quedan {libre} de {total} ({pct} % libre)", "{donde}: queden {libre} de {total} ({pct} % lliure)",
              "{donde}: {libre} free of {total} ({pct} % free)"),
    "disco_casa": ("Tu carpeta personal está en «{donde}»: te quedan {libre}.",
                   "La teva carpeta personal és a «{donde}»: et queden {libre}.",
                   "Your home folder is on «{donde}»: {libre} left."),
    "sin_discos": ("No he encontrado discos que mirar.", "No he trobat discos per mirar.", "I found no disks to check."),
    # red
    "red_tarjeta": ("{nombre} ({tipo}, {estado}): {ips}", "{nombre} ({tipo}, {estado}): {ips}", "{nombre} ({tipo}, {estado}): {ips}"),
    "red_puerta": ("Puerta de enlace: {puerta} (por {dev}).", "Porta d'enllaç: {puerta} (per {dev}).", "Gateway: {puerta} (via {dev})."),
    "red_sin_puerta": ("No tienes puerta de enlace: este ordenador no tiene salida a otras redes.",
                       "No tens porta d'enllaç: aquest ordinador no té sortida a altres xarxes.",
                       "You have no gateway: this computer can't reach other networks."),
    "red_dns": ("DNS: {dns}.", "DNS: {dns}.", "DNS: {dns}."),
    "red_dns_sistema": ("DNS: lo gestiona el sistema ({dns}).", "DNS: el gestiona el sistema ({dns}).",
                        "DNS: managed by the system ({dns})."),
    "red_nada": ("No veo ninguna tarjeta de red con IP.", "No veig cap targeta de xarxa amb IP.", "I see no network card with an IP."),
    "sin_ip": ("sin IP", "sense IP", "no IP"),
    "tipo_wifi": ("wifi", "wifi", "wifi"), "tipo_cable": ("cable", "cable", "cable"),
    "tipo_virtual": ("virtual", "virtual", "virtual"), "tipo_vbox": ("red de VirtualBox", "xarxa de VirtualBox", "VirtualBox network"),
    "tipo_otra": ("otra", "altra", "other"),
    "conectada": ("conectada", "connectada", "connected"), "desconectada": ("desconectada", "desconnectada", "disconnected"),
    # internet
    "internet_si": ("Sí, tienes internet: responde un servidor de fuera ({ms} ms) y los nombres se resuelven.",
                    "Sí, tens internet: respon un servidor de fora ({ms} ms) i els noms es resolen.",
                    "Yes, you have internet: an outside server answers ({ms} ms) and names resolve."),
    "internet_sin_dns": ("Hay salida a internet, pero el DNS falla: los nombres de las webs no se resuelven.",
                         "Hi ha sortida a internet, però el DNS falla: els noms de les webs no es resolen.",
                         "There is a way out to the internet, but DNS fails: web names don't resolve."),
    "internet_sin_ping": ("Parece que sí hay internet (los nombres se resuelven), aunque el ping no pasa: puede estar bloqueado.",
                          "Sembla que sí que hi ha internet (els noms es resolen), tot i que el ping no passa: pot estar bloquejat.",
                          "It looks like there is internet (names resolve), but ping doesn't get through: it may be blocked."),
    "internet_no": ("No tienes internet: ni responde un servidor de fuera ni se resuelven los nombres.",
                    "No tens internet: ni respon un servidor de fora ni es resolen els noms.",
                    "You have no internet: no outside server answers and names don't resolve."),
    "internet_sin_puerta": ("No tienes internet: no hay puerta de enlace (¿cable o wifi desconectados?).",
                            "No tens internet: no hi ha porta d'enllaç (cable o wifi desconnectats?).",
                            "You have no internet: there is no gateway (cable or wifi unplugged?)."),
    # ping
    "ping_ok": ("Ping a {destino}: {recibidos} de {enviados} respuestas, {ms} ms de media.",
                "Ping a {destino}: {recibidos} de {enviados} respostes, {ms} ms de mitjana.",
                "Ping to {destino}: {recibidos} of {enviados} replies, {ms} ms average."),
    "ping_nada": ("Ping a {destino}: ninguna respuesta de {enviados}.", "Ping a {destino}: cap resposta de {enviados}.",
                  "Ping to {destino}: no reply out of {enviados}."),
    "ping_nombre": ("No encuentro el sitio «{destino}» (el nombre no se resuelve).",
                    "No trobo el lloc «{destino}» (el nom no es resol).", "I can't find «{destino}» (the name doesn't resolve)."),
    # puertos
    "puertos": ("Puertos escuchando: {red} abiertos a la red y {local} solo para este ordenador.",
                "Ports escoltant: {red} oberts a la xarxa i {local} només per a aquest ordinador.",
                "Listening ports: {red} open to the network and {local} only for this computer."),
    "puertos_nada": ("No hay ningún puerto escuchando.", "No hi ha cap port escoltant.", "No port is listening."),
    "abierto_red": ("abierto a la red", "obert a la xarxa", "open to the network"),
    "solo_local": ("solo este ordenador", "només aquest ordinador", "only this computer"),
    # procesos
    "procesos": ("Los que más {que} gastan (de {total} procesos):", "Els que més {que} gasten (de {total} processos):",
                 "Top {que} users (of {total} processes):"),
    "que_memoria": ("memoria", "memòria", "memory"), "que_cpu": ("procesador", "processador", "CPU"),
    "tuyo": ("tuyo", "teu", "yours"), "del_sistema": ("del sistema", "del sistema", "system"),
    # servicios
    "servicios": ("Servicios{de}: {activos} en marcha y {fallidos} con fallo.", "Serveis{de}: {activos} en marxa i {fallidos} amb error.",
                  "Services{de}: {activos} running and {fallidos} failed."),
    "de_usuario": (" de tu usuario", " del teu usuari", " of your user"),
    "fallidos": ("Con fallo: {lista}.", "Amb error: {lista}.", "Failed: {lista}."),
    "servicio": ("El servicio «{nombre}» ({desc}) está {estado}; al arrancar el ordenador: {arranque}.",
                 "El servei «{nombre}» ({desc}) està {estado}; en engegar l'ordinador: {arranque}.",
                 "The service «{nombre}» ({desc}) is {estado}; at boot: {arranque}."),
    "servicio_no": ("No hay ningún servicio que se llame «{nombre}».", "No hi ha cap servei que es digui «{nombre}».",
                    "There is no service called «{nombre}»."),
    "activo": ("en marcha", "en marxa", "running"), "inactivo": ("parado", "aturat", "stopped"),
    "fallido": ("con fallo", "amb error", "failed"), "arrancando": ("arrancando", "engegant-se", "starting"),
    "habilitado": ("se arranca solo", "s'engega sol", "starts by itself"),
    "deshabilitado": ("no se arranca solo", "no s'engega sol", "doesn't start by itself"),
    "estatico": ("lo arranca otro servicio", "l'engega un altre servei", "started by another service"),
    "enmascarado": ("bloqueado (no se puede arrancar)", "bloquejat (no es pot engegar)", "blocked (can't be started)"),
    # programas
    "programa_si": ("Sí: «{nombre}» está instalado ({como}).", "Sí: «{nombre}» està instal·lat ({como}).",
                    "Yes: «{nombre}» is installed ({como})."),
    "programa_no": ("No: «{nombre}» no está instalado.", "No: «{nombre}» no està instal·lat.", "No: «{nombre}» is not installed."),
    "como_apt": ("paquete del sistema, versión {v}", "paquet del sistema, versió {v}", "system package, version {v}"),
    "como_snap": ("snap, versión {v}", "snap, versió {v}", "snap, version {v}"),
    "como_flatpak": ("flatpak, versión {v}", "flatpak, versió {v}", "flatpak, version {v}"),
    "como_orden": ("se puede lanzar como «{v}»", "es pot llançar com a «{v}»", "can be run as «{v}»"),
    "programas": ("Tienes {apt} paquetes del sistema, {snap} snaps y {flatpak} flatpaks.",
                  "Tens {apt} paquets del sistema, {snap} snaps i {flatpak} flatpaks.",
                  "You have {apt} system packages, {snap} snaps and {flatpak} flatpaks."),
    # describir
    "d_equipo": ("Mirar qué ordenador es (sistema, procesador, memoria).", "Mirar quin ordinador és (sistema, processador, memòria).",
                 "Check what computer this is (system, processor, memory)."),
    "d_equipo_nombre": ("Mirar cómo se llama este ordenador y qué ordenador es.",
                        "Mirar com es diu aquest ordinador i quin ordinador és.",
                        "Check what this computer is called and what computer it is."),
    "d_memoria": ("Mirar cuánta memoria hay y cuánta queda libre.", "Mirar quanta memòria hi ha i quanta en queda de lliure.",
                  "Check how much memory there is and how much is free."),
    "d_discos": ("Mirar cuánto espacio queda en los discos.", "Mirar quant espai queda als discos.", "Check how much disk space is left."),
    "d_red": ("Mirar la IP, la puerta de enlace y el DNS.", "Mirar la IP, la porta d'enllaç i el DNS.", "Check the IP, gateway and DNS."),
    "d_internet": ("Comprobar si hay internet (un ping a {ip} y buscar «{nombre}»).",
                   "Comprovar si hi ha internet (un ping a {ip} i buscar «{nombre}»).",
                   "Check for internet (a ping to {ip} and looking up «{nombre}»)."),
    "d_ping": ("Hacer ping a {destino} ({veces} veces).", "Fer ping a {destino} ({veces} vegades).", "Ping {destino} ({veces} times)."),
    "d_puertos": ("Mirar qué puertos escuchan en este ordenador.", "Mirar quins ports escolten en aquest ordinador.",
                  "Check which ports are listening on this computer."),
    "d_procesos": ("Mirar qué programas gastan más {que}.", "Mirar quins programes gasten més {que}.", "Check which programs use most {que}."),
    "d_servicios": ("Mirar los servicios{que}.", "Mirar els serveis{que}.", "Check the services{que}."),
    "d_programas": ("Mirar si «{nombre}» está instalado.", "Mirar si «{nombre}» està instal·lat.", "Check whether «{nombre}» is installed."),
    "d_programas_todos": ("Contar los programas instalados.", "Comptar els programes instal·lats.", "Count the installed programs."),
}


def _t(clave, ctx, **datos):
    return B.t(clave, B.idioma_de(ctx), tabla=TEXTOS, **datos)


# ================================================================ la puerta a los archivos del sistema

# Lo ÚNICO que se lee de /proc, /sys y /etc (rutas sin la «/» del principio). Nunca cmdline, environ, maps, fd…
_LEGIBLE = re.compile(r"^(?:proc/(?:meminfo|cpuinfo|uptime|loadavg|self/mounts|net/route|sys/kernel/osrelease)"
                      r"|proc/[0-9]{1,9}/(?:stat|status)"
                      r"|etc/(?:os-release|resolv\.conf)"
                      r"|sys/class/net/[A-Za-z0-9._@-]{1,40}/(?:operstate|type|wireless|address))$")
_LISTABLE = ("proc", "sys/class/net")


class _Lector:
    """Lee archivos del sistema de una lista cerrada (`_LEGIBLE`). `raiz` es «/» de verdad; las pruebas dan una carpeta
    con un /proc de mentira y `espacios` (lo que daría statvfs por punto de montaje). Con «/» bajo las pruebas, revienta."""

    def __init__(self, raiz=os.sep, espacios=None):
        self.raiz = raiz
        self.espacios = espacios

    def _ruta(self, rel):
        rel = str(rel).lstrip("/")
        if self.raiz == os.sep:
            B.cerrojo("leer los archivos del sistema (/proc, /sys)")
        elif B.en_pruebas():
            raiz = B.raiz_pruebas()
            real = os.path.realpath(self.raiz)
            if not raiz or not (real == raiz or real.startswith(raiz + os.sep)):
                B.cerrojo("leer los archivos del sistema (una raíz fuera de las pruebas)")
        return os.path.join(self.raiz, rel)

    def leer(self, rel, tope=262144):
        """El texto de ese archivo (como mucho `tope` bytes), o None si no se puede o no está en la lista."""
        if not _LEGIBLE.match(str(rel).lstrip("/")):
            return None
        try:
            with open(self._ruta(rel), "rb") as f:
                return f.read(tope).decode("utf-8", "replace")
        except OSError:
            return None

    def existe(self, rel):
        if not _LEGIBLE.match(str(rel).lstrip("/")):
            return False
        return os.path.exists(self._ruta(rel))

    def listar(self, rel):
        rel = str(rel).strip("/")
        if rel not in _LISTABLE:
            return []
        try:
            return sorted(os.listdir(self._ruta(rel)))
        except OSError:
            return []

    def espacio(self, punto):
        """(total, disponible) en bytes del disco montado en `punto`, o None."""
        if self.espacios is not None:
            return self.espacios.get(punto)
        try:
            st = os.statvfs(self._ruta(punto))
        except OSError:
            return None
        return st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize


LECTOR = _Lector()

# ================================================================ ayudas


def _num(n, ctx, decimales=1):
    """Un número con la coma de su idioma (es/ca «1,5»; en «1.5»)."""
    s = f"{n:.{decimales}f}" if decimales else f"{int(round(n))}"
    if decimales and s.endswith("." + "0" * decimales):
        s = s[: -(decimales + 1)]
    return s if B.idioma_de(ctx) == "en" else s.replace(".", ",")


def _tam(n, ctx):
    """Bytes en llano: «7,6 GB», «512 MB», «12 KB»."""
    n = float(n or 0)
    for unidad, valor in (("TB", 1024 ** 4), ("GB", 1024 ** 3), ("MB", 1024 ** 2), ("KB", 1024)):
        if n >= valor:
            return f"{_num(n / valor, ctx, 1 if n / valor < 100 else 0)} {unidad}"
    return f"{int(n)} B"


def _duracion(segundos, ctx):
    s = int(segundos or 0)
    d, h, m = s // 86400, (s % 86400) // 3600, (s % 3600) // 60
    idioma = B.idioma_de(ctx)
    pal = {"es": ("días", "h", "min"), "ca": ("dies", "h", "min"), "en": ("days", "h", "min")}[idioma]
    if d:
        return f"{d} {pal[0]} {h} {pal[1]}"
    if h:
        return f"{h} {pal[1]} {m} {pal[2]}"
    return f"{m} {pal[2]}"


def _plano(texto, tope=120):
    s = re.sub(r"[\x00-\x1f\x7f]", " ", str(texto or "")).replace("⟦", "[").replace("⟧", "]")
    s = re.sub(r" {2,}", " ", s).strip()
    return s if len(s) <= tope else s[: max(1, tope - 1)] + "…"


def _ejecutar(args, segundos, ctx, **k):
    """B.ejecutar con la respuesta en tres casos: (salida, None) si ha ido, (None, resultado) si no se ha podido."""
    r = B.ejecutar(args, segundos, ctx=ctx, **k)
    if r["parado"]:
        return None, B.resultado("fallo", _t("parado", ctx), "parado: el alumno ha pulsado Parar.")
    if r["no_encontrado"]:
        return None, B.resultado("no_puedo", _t("falta", ctx, prog=args[0]), f"no_puedo: falta «{args[0]}» en este ordenador.")
    if r["rechazo"]:
        return None, B.resultado("no_puedo", _t("no_salio", ctx, motivo=r["rechazo"]), "rechazado: " + r["rechazo"])
    if r["agotado"]:
        return None, B.resultado("fallo", _t("no_salio", ctx, motivo=f"{int(segundos)} s"), f"fallo: «{args[0]}» no ha acabado a tiempo.")
    return r, None


def _hay(prog):
    return bool(B.programa(prog))


def _ok(texto, primera, ctx, datos=None, origen="datos del sistema", refs=None):
    return B.resultado("hecho", texto, B.obs(primera, datos, origen=origen, ctx=ctx), refs=refs, comprobado=True)


# ================================================================ memoria y equipo


def _meminfo():
    t = LECTOR.leer("proc/meminfo") or ""
    v = {}
    for linea in t.splitlines():
        m = re.match(r"^(\w+):\s+(\d+)\s*kB", linea)
        if m:
            v[m.group(1)] = int(m.group(2)) * 1024
    return v


def _datos_memoria():
    v = _meminfo()
    if "MemTotal" not in v:
        return None
    total = v["MemTotal"]
    libre = v.get("MemAvailable", v.get("MemFree", 0))
    swap, swap_libre = v.get("SwapTotal", 0), v.get("SwapFree", 0)
    pct = round(100 * (total - libre) / total) if total else 0
    return {"total": total, "libre": libre, "pct": pct, "swap": swap, "swap_usado": max(0, swap - swap_libre)}


def _memoria(args, ctx):
    d = _datos_memoria()
    if d is None:
        return B.resultado("no_puedo", _t("no_salio", ctx, motivo="/proc/meminfo"), "no_puedo: no se puede leer la memoria.")
    pct = round(100 * d["libre"] / d["total"]) if d["total"] else 0
    texto = _t("memoria", ctx, total=_tam(d["total"], ctx), libre=_tam(d["libre"], ctx), pct=pct,
               swap=_tam(d["swap"], ctx), swap_usado=_tam(d["swap_usado"], ctx))
    primera = (f"memoria (ok): total {_tam(d['total'], None)}, libre {_tam(d['libre'], None)} ({pct} % libre), "
               f"intercambio {_tam(d['swap_usado'], None)} de {_tam(d['swap'], None)}")
    return _ok(texto, primera, ctx)


def _os_release():
    t = LECTOR.leer("etc/os-release") or ""
    v = {}
    for linea in t.splitlines():
        m = re.match(r'^([A-Z_]+)=(.*)$', linea.strip())
        if m:
            v[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    return v.get("PRETTY_NAME") or " ".join(x for x in (v.get("NAME"), v.get("VERSION")) if x) or ""


def _cpu():
    t = LECTOR.leer("proc/cpuinfo") or ""
    modelo = ""
    n = 0
    for linea in t.splitlines():
        if re.match(r"^processor\s*:", linea):
            n += 1
        m = re.match(r"^(model name|Model|Hardware)\s*:\s*(.+)$", linea)
        if m and not modelo:
            modelo = re.sub(r"\s+", " ", m.group(2)).strip()
    return modelo, n or (os.cpu_count() or 0)


def _equipo(args, ctx):
    desconocido = _t("desconocido", ctx)
    so = _plano(_os_release(), 80) or desconocido
    nucleo = _plano((LECTOR.leer("proc/sys/kernel/osrelease") or "").strip(), 60) or desconocido
    try:
        arq = os.uname().machine
    except (AttributeError, OSError):
        arq = desconocido
    cpu, nucleos = _cpu()
    mem = _datos_memoria()
    up = (LECTOR.leer("proc/uptime") or "").split()
    try:
        encendido = _duracion(float(up[0]), ctx) if up else desconocido
    except ValueError:
        encendido = desconocido
    caps = B.capacidades(B.idioma_de(ctx))
    nombre = _plano(B.SISTEMA.equipo(), 60) or desconocido
    datos_ = dict(nombre=nombre, so=so, nucleo=nucleo, arq=arq, cpu=_plano(cpu, 80) or desconocido, nucleos=nucleos,
                  mem=_tam(mem["total"], ctx) if mem else desconocido, escritorio=caps["escritorio"],
                  sesion=caps["sesion"], encendido=encendido)
    texto = _t("equipo", ctx, **datos_)
    if args.get("nombre"):
        texto = _t("equipo_nombre", ctx, nombre=nombre) + " " + texto
    detalle = (f"sistema: {so}\nnúcleo: {nucleo} ({arq})\nprocesador: {datos_['cpu']} ({nucleos} núcleos)\n"
               f"memoria: {_tam(mem['total'], None) if mem else '?'}\nescritorio: {caps['escritorio']} ({caps['sesion']})\n"
               f"encendido: {_duracion(float(up[0]), None) if up and re.match(r'^[0-9.]+$', up[0]) else '?'}")
    return _ok(texto, f"equipo (ok): {so}, {nucleos} núcleos", ctx, detalle)


# ================================================================ discos

_FS_REALES = {"ext2", "ext3", "ext4", "btrfs", "xfs", "vfat", "exfat", "ntfs", "ntfs3", "fuseblk", "f2fs", "zfs", "jfs",
              "reiserfs", "hfsplus", "msdos"}
_PUNTOS_FUERA = ("/snap/", "/var/snap/", "/boot", "/proc", "/sys", "/dev", "/run/")


def _octal(s):
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), s)


def _montajes():
    """[(dispositivo, punto)] de los discos de verdad (sin snaps, ni /boot, ni sistemas virtuales ni de red)."""
    vistos, out = set(), []
    usuario = str(B.SISTEMA.usuario() or "")
    bases = [os.path.realpath(pl.format(usuario=usuario)) for pl in B.UNIDADES] if usuario else []
    for linea in (LECTOR.leer("proc/self/mounts") or "").splitlines():
        p = linea.split()
        if len(p) < 3 or p[2] not in _FS_REALES:
            continue
        dev, punto = _octal(p[0]), _octal(p[1])
        unidad = any(punto.startswith(b + "/") for b in bases)
        if punto != "/" and any(punto == f.rstrip("/") or punto.startswith(f if f.endswith("/") else f + "/")
                                for f in _PUNTOS_FUERA) and not unidad:
            continue
        if dev in vistos:
            continue
        vistos.add(dev)
        out.append((dev, punto))
    return out


def _donde(punto):
    """Cómo se enseña un punto de montaje: «/», «/home», «[USB]» (nunca el nombre de usuario)."""
    if punto == "/":
        return "/"
    v = B.vista(punto)
    if v.startswith("[") or v.startswith("~"):
        return v
    return punto if not re.search(r"/(media|run/media)/", punto) else os.path.basename(punto)


def _discos(args, ctx):
    filas, lineas_obs = [], []
    casa = B.casa()
    punto_casa, largo = None, -1
    for dev, punto in _montajes():
        if B._parado(ctx):
            return B.resultado("fallo", _t("parado", ctx), "parado: el alumno ha pulsado Parar.")
        e = LECTOR.espacio(punto)
        if not e or not e[0]:
            continue
        total, libre = e
        pct = round(100 * libre / total)
        donde = _donde(punto)
        filas.append(_t("disco", ctx, donde=donde, libre=_tam(libre, ctx), total=_tam(total, ctx), pct=pct))
        lineas_obs.append(f"{donde}: quedan {_tam(libre, None)} de {_tam(total, None)} ({pct} % libre)")
        if casa and (casa == punto or casa.startswith(punto.rstrip("/") + "/")) and len(punto) > largo:
            punto_casa, largo = (donde, libre), len(punto)
    if not filas:
        return B.resultado("no_puedo", _t("sin_discos", ctx), "no_puedo: no se ven discos montados.")
    texto = _t("discos", ctx, lista="; ".join(filas))
    if punto_casa:
        texto += " " + _t("disco_casa", ctx, donde=punto_casa[0], libre=_tam(punto_casa[1], ctx))
        lineas_obs.append(f"la carpeta personal está en {punto_casa[0]}")
    return _ok(texto, f"discos (ok): {len(filas)} discos", ctx, "\n".join(lineas_obs))


# ================================================================ red


def _ip_json(objeto, ctx):
    """La salida de «ip -j <objeto>» ya leída (lista), o (None, resultado)."""
    r, fallo = _ejecutar(["ip", "-j", objeto], 10, ctx)
    if fallo:
        return None, fallo
    try:
        v = json.loads(r["salida"] or "[]")
        return (v if isinstance(v, list) else []), None
    except ValueError:
        return None, B.resultado("fallo", _t("no_salio", ctx, motivo="ip"), "fallo: la salida de «ip -j» no se entiende.")


def _ruta_por_proc():
    """La puerta de enlace leyendo /proc/net/route (si no está «ip»): [(gateway, dev)]."""
    out = []
    for linea in (LECTOR.leer("proc/net/route") or "").splitlines()[1:]:
        p = linea.split()
        if len(p) >= 3 and p[1] == "00000000" and re.fullmatch(r"[0-9A-Fa-f]{8}", p[2]):
            g = bytes.fromhex(p[2])[::-1]
            out.append((str(ipaddress.IPv4Address(g)), p[0]))
    return out


def _clave_tipo(nombre):
    """«wifi», «cable», «virtual», «vbox» u «otra», por el nombre de la tarjeta (y /sys/class/net/X/wireless)."""
    n = nombre.lower()
    if n.startswith("vboxnet"):
        return "vbox"
    if LECTOR.existe(f"sys/class/net/{nombre}/wireless") or n.startswith(("wl", "wifi")):
        return "wifi"
    if n.startswith(("docker", "br-", "virbr", "veth", "tun", "tap", "vmnet", "lxc", "tailscale", "wg")):
        return "virtual"
    if n.startswith(("en", "eth")):
        return "cable"
    return "otra"


def _dns(ctx):
    """(lista de servidores DNS, gestionado_por_el_sistema)."""
    if _hay("resolvectl"):
        r = B.ejecutar(["resolvectl", "dns"], 8, ctx=ctx)
        if r["ok"]:
            ips = []
            for linea in r["salida"].splitlines():
                for x in linea.split(":", 1)[-1].split() if ":" in linea else ():
                    x = x.split("#")[0].split("%")[0]
                    try:
                        ip = ipaddress.ip_address(x)
                    except ValueError:
                        continue
                    if str(ip) not in ips:
                        ips.append(str(ip))
            if ips:
                return ips, False
    ips = re.findall(r"^\s*nameserver\s+(\S+)", LECTOR.leer("etc/resolv.conf") or "", re.M)
    ips = [x for x in ips if re.fullmatch(r"[0-9A-Fa-f.:]+", x)]
    sistema = bool(ips) and all(x.startswith("127.") for x in ips)
    return ips, sistema


def _red(args, ctx):
    tarjetas, puertas = [], []
    if _hay("ip"):
        addrs, fallo = _ip_json("addr", ctx)
        if fallo:
            return fallo
        rutas, fallo = _ip_json("route", ctx)
        if fallo:
            return fallo
        for a in addrs:
            if not isinstance(a, dict) or a.get("link_type") == "loopback" or a.get("ifname") == "lo":
                continue
            ips = [f"{i.get('local')}/{i.get('prefixlen')}" for i in a.get("addr_info", []) if isinstance(i, dict)
                   and i.get("local") and i.get("scope") == "global"]
            tarjetas.append({"nombre": str(a.get("ifname", "?"))[:40], "estado": str(a.get("operstate", "")),
                             "mac": str(a.get("address", "")), "ips": ips})
        puertas = [(r.get("gateway"), r.get("dev")) for r in rutas
                   if isinstance(r, dict) and r.get("dst") == "default" and r.get("gateway")]
    else:
        for nombre in LECTOR.listar("sys/class/net"):
            if nombre == "lo":
                continue
            estado = (LECTOR.leer(f"sys/class/net/{nombre}/operstate") or "").strip()
            tarjetas.append({"nombre": nombre[:40], "estado": estado, "mac": (LECTOR.leer(f"sys/class/net/{nombre}/address") or "").strip(),
                             "ips": []})
        puertas = _ruta_por_proc()
    dns, dns_sistema = _dns(ctx)
    filas, filas_obs = [], []
    for tj in sorted(tarjetas, key=lambda x: (not x["ips"], x["nombre"])):
        conectada = tj["estado"].upper() in ("UP", "UNKNOWN") and bool(tj["ips"])
        tipo = "tipo_" + _clave_tipo(tj["nombre"])
        mac = tj["mac"] if tj["mac"] and tj["mac"] != "00:00:00:00:00:00" else ""
        filas.append(_t("red_tarjeta", ctx, nombre=tj["nombre"], tipo=_t(tipo, ctx),
                        estado=_t("conectada" if conectada else "desconectada", ctx),
                        ips=", ".join(tj["ips"]) or _t("sin_ip", ctx)) + (f" · MAC {mac}" if mac else ""))
        filas_obs.append(f"{tj['nombre']} ({B.t(tipo, 'es', tabla=TEXTOS)}, {'conectada' if conectada else 'desconectada'}): "
                         f"{', '.join(tj['ips']) or 'sin IP'}" + (f" MAC {mac}" if mac else ""))
    if not filas:
        filas.append(_t("red_nada", ctx))
    if puertas:
        g, dev = puertas[0]
        filas.append(_t("red_puerta", ctx, puerta=g, dev=dev))
        filas_obs.append(f"puerta de enlace: {g} por {dev}")
    else:
        filas.append(_t("red_sin_puerta", ctx))
        filas_obs.append("sin puerta de enlace")
    if dns:
        filas.append(_t("red_dns_sistema" if dns_sistema else "red_dns", ctx, dns=", ".join(dns[:4])))
        filas_obs.append("DNS: " + ", ".join(dns[:4]) + (" (del sistema)" if dns_sistema else ""))
    con_ip = sum(1 for tj in tarjetas if tj["ips"])
    return _ok("\n".join(filas), f"red (ok): {con_ip} tarjetas con IP, puerta {'sí' if puertas else 'no'}", ctx,
               "\n".join(filas_obs))


# ================================================================ ping e internet

_NOMBRE_SITIO = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
                           r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*\.?$")


def destino_valido(texto):
    """El destino de un ping, limpio («8.8.8.8», «ejemplo.org»), o "" si no vale. Admite una dirección web (se queda con
    el sitio). Nunca algo que empiece por «-» (sería una opción de ping)."""
    s = str(texto or "").strip()
    m = re.match(r"^[a-z]+://([^/?#]+)", s, re.I)
    if m:
        s = m.group(1).rsplit("@", 1)[-1]
        if s.startswith("["):
            s = s[1:].split("]", 1)[0]
        elif s.count(":") == 1:
            s = s.split(":", 1)[0]
    if not s or s.startswith("-") or len(s) > 253:
        return ""
    try:
        return str(ipaddress.ip_address(s))
    except ValueError:
        pass
    return s.rstrip(".").lower() if _NOMBRE_SITIO.match(s) else ""


def _leer_ping(salida):
    """(enviados, recibidos, media_ms | None) de la salida de ping (con o sin traducir)."""
    enviados = recibidos = 0
    media = None
    for linea in salida.splitlines():
        if "%" in linea and not enviados:
            nums = re.findall(r"(\d+)", linea)
            if len(nums) >= 2:
                enviados, recibidos = int(nums[0]), int(nums[1])
        m = re.search(r"=\s*([0-9.]+)/([0-9.]+)/([0-9.]+)", linea)
        if m:
            media = float(m.group(2))
    return enviados, recibidos, media


def _hacer_ping(destino, veces, ctx):
    """(enviados, recibidos, media, resultado_fallo, salida)."""
    args = ["ping", "-c", str(veces), "-W", "2", "-n", destino]
    r, fallo = _ejecutar(args, veces * 2 + 8, ctx)
    if fallo:
        return 0, 0, None, fallo, ""
    enviados, recibidos, media = _leer_ping(r["salida"])
    if not enviados and r["codigo"] == 2:
        return 0, 0, None, "nombre", r["errores"]
    return enviados or veces, recibidos, media, None, r["salida"]


def _ping(args, ctx):
    destino, veces = args["destino"], args["veces"]
    enviados, recibidos, media, fallo, salida = _hacer_ping(destino, veces, ctx)
    if fallo == "nombre":
        return B.resultado("hecho", _t("ping_nombre", ctx, destino=destino),
                           B.obs(f"ping {destino} (ok): el nombre no se resuelve", ctx=ctx), comprobado=True)
    if fallo:
        return fallo
    if recibidos:
        texto = _t("ping_ok", ctx, destino=destino, recibidos=recibidos, enviados=enviados, ms=_num(media or 0, ctx))
    else:
        texto = _t("ping_nada", ctx, destino=destino, enviados=enviados)
    primera = f"ping {destino} (ok): {recibidos}/{enviados} respuestas" + (f", media {media:.1f} ms" if media else "")
    return _ok(texto, primera, ctx, salida[-600:], origen=f"salida de ping {destino}")


def _internet(args, ctx):
    puertas = []
    if _hay("ip"):
        rutas, fallo = _ip_json("route", ctx)
        if fallo:
            return fallo
        puertas = [r for r in rutas if isinstance(r, dict) and r.get("dst") == "default"]
    else:
        puertas = _ruta_por_proc()
    if not puertas:
        return _ok(_t("internet_sin_puerta", ctx), "internet (ok): NO, no hay puerta de enlace", ctx)
    ms = None
    for ip in PING_INTERNET:
        _, recibidos, media, fallo, _ = _hacer_ping(ip, 1, ctx)
        if fallo and fallo != "nombre":
            if B._parado(ctx):
                return fallo
            continue
        if recibidos:
            ms = media or 0.0
            break
    r = B.ejecutar(["getent", "hosts", NOMBRE_INTERNET], 8, ctx=ctx)
    if r["parado"]:
        return B.resultado("fallo", _t("parado", ctx), "parado: el alumno ha pulsado Parar.")
    dns = r["ok"] and bool(r["salida"].strip())
    if ms is not None and dns:
        return _ok(_t("internet_si", ctx, ms=_num(ms, ctx, 0)), f"internet (ok): SÍ ({ms:.0f} ms, DNS bien)", ctx)
    if ms is not None:
        return _ok(_t("internet_sin_dns", ctx), "internet (ok): hay salida pero el DNS falla", ctx)
    if dns:
        return _ok(_t("internet_sin_ping", ctx), "internet (ok): probablemente sí (DNS bien, ping bloqueado)", ctx)
    return _ok(_t("internet_no", ctx), "internet (ok): NO (ni ping ni DNS)", ctx)


# ================================================================ puertos

_SERVICIOS_CONOCIDOS = {22: "ssh", 53: "dns", 67: "dhcp", 68: "dhcp", 80: "web", 443: "web", 8080: "web", 631: "impresoras",
                        139: "samba", 445: "samba", 3306: "mysql", 5432: "postgresql", 5353: "mdns", 3389: "escritorio remoto",
                        5900: "vnc", 25: "correo", 21: "ftp", 23: "telnet", 69: "tftp", 123: "hora (ntp)", 161: "snmp",
                        389: "ldap", 1883: "mqtt", 27017: "mongodb", 6379: "redis"}


def _local(dir_):
    """(dirección, puerto) de la columna «local» de ss: «0.0.0.0:22», «[::]:80», «127.0.0.53%lo:53», «*:5353»."""
    m = re.match(r"^\[?(.*?)\]?(?:%[^:\]]+)?\]?:(\d+|\*)$", dir_)
    if not m or m.group(2) == "*":
        return None
    return m.group(1).split("%")[0], int(m.group(2))


def _puertos(args, ctx):
    r, fallo = _ejecutar(["ss", "-tulnH"], 8, ctx)
    if fallo:
        return fallo
    vistos = {}
    for linea in r["salida"].splitlines():
        p = linea.split()
        if len(p) < 5:
            continue
        proto = "tcp" if p[0].startswith("tcp") else "udp" if p[0].startswith("udp") else p[0]
        loc = _local(p[4])
        if not loc:
            continue
        dirr, puerto = loc
        try:
            local = ipaddress.ip_address(dirr).is_loopback
        except ValueError:
            local = False
        clave = (proto, puerto)
        vistos[clave] = vistos.get(clave, True) and local
    if not vistos:
        return _ok(_t("puertos_nada", ctx), "puertos (ok): ninguno escuchando", ctx)
    filas, filas_obs = [], []
    for (proto, puerto), local in sorted(vistos.items(), key=lambda x: (x[1], x[0][1])):
        nombre = _SERVICIOS_CONOCIDOS.get(puerto, "")
        alcance = _t("solo_local", ctx) if local else _t("abierto_red", ctx)
        filas.append(f"{puerto}/{proto}" + (f" ({nombre})" if nombre else "") + f": {alcance}")
        filas_obs.append(f"{puerto}/{proto}{' ' + nombre if nombre else ''}: {'solo local' if local else 'abierto a la red'}")
    red = sum(1 for v in vistos.values() if not v)
    texto = _t("puertos", ctx, red=red, local=len(vistos) - red) + "\n" + "\n".join(filas[:40])
    return _ok(texto, f"puertos (ok): {red} abiertos a la red, {len(vistos) - red} solo locales", ctx, "\n".join(filas_obs))


# ================================================================ procesos

def _leer_proceso(pid):
    """{"pid", "nombre", "ticks", "rss", "uid"} de /proc/<pid>/stat y status (nunca cmdline), o None."""
    st = LECTOR.leer(f"proc/{pid}/stat", 4096)
    if not st or ")" not in st:
        return None
    nombre = st[st.find("(") + 1: st.rfind(")")]
    resto = st[st.rfind(")") + 2:].split()
    try:
        ticks = int(resto[11]) + int(resto[12])          # utime + stime (campos 14 y 15)
        rss_paginas = int(resto[21])                      # campo 24
    except (IndexError, ValueError):
        return None
    uid = None
    estado = LECTOR.leer(f"proc/{pid}/status", 8192) or ""
    m = re.search(r"^Uid:\s+(\d+)", estado, re.M)
    if m:
        uid = int(m.group(1))
    m = re.search(r"^VmRSS:\s+(\d+)\s*kB", estado, re.M)
    rss = int(m.group(1)) * 1024 if m else rss_paginas * os.sysconf("SC_PAGE_SIZE")
    return {"pid": int(pid), "nombre": _plano(nombre, 40), "ticks": ticks, "rss": rss, "uid": uid}


def _procesos_ahora():
    out = {}
    for n in LECTOR.listar("proc"):
        if n.isdigit():
            p = _leer_proceso(n)
            if p:
                out[p["pid"]] = p
    return out


def nombre_proceso(pid):
    """El nombre corto de un proceso (de /proc/<pid>/stat), o "" si no existe. Lo usa pc_orden para la tarjeta de kill."""
    p = _leer_proceso(str(int(pid))) if str(pid).isdigit() else None
    return p["nombre"] if p else ""


def _procesos(args, ctx):
    por, n = args["orden"], args["n"]
    antes = _procesos_ahora()
    if not antes:
        return B.resultado("no_puedo", _t("no_salio", ctx, motivo="/proc"), "no_puedo: no se pueden leer los procesos.")
    t0 = time.monotonic()
    if por == "cpu":
        fin = t0 + ESPERA_CPU
        while time.monotonic() < fin:
            if B._parado(ctx):
                return B.resultado("fallo", _t("parado", ctx), "parado: el alumno ha pulsado Parar.")
            time.sleep(min(0.1, max(0.0, fin - time.monotonic())))
        despues = _procesos_ahora()
    else:
        despues = antes
    dt = max(0.001, time.monotonic() - t0)
    hz = os.sysconf("SC_CLK_TCK") or 100
    yo = os.getuid()
    lista = []
    for pid, p in despues.items():
        cpu = 0.0
        if pid in antes and por == "cpu":
            cpu = max(0.0, (p["ticks"] - antes[pid]["ticks"]) / hz / dt * 100)
        lista.append({**p, "cpu": cpu})
    lista.sort(key=lambda x: (x["cpu"], x["rss"]) if por == "cpu" else (x["rss"], x["cpu"]), reverse=True)
    elegidos = lista[:n]
    refs = {}
    filas, filas_obs = [], []
    for p in elegidos:
        ref = ctx.refs.poner("p", p["pid"], vista=p["nombre"], origen="lectura")
        refs[ref] = p["nombre"]
        de = _t("tuyo", ctx) if p["uid"] == yo else _t("del_sistema", ctx)
        filas.append(f"{p['nombre']} (pid {p['pid']}, {de}): {_tam(p['rss'], ctx)}"
                     + (f", {_num(p['cpu'], ctx)} %" if por == "cpu" else ""))
        filas_obs.append(f"{ref} {p['nombre']} pid {p['pid']} {'tuyo' if p['uid'] == yo else 'sistema'}: "
                         f"{_tam(p['rss'], None)}" + (f", {p['cpu']:.1f} % CPU" if por == "cpu" else ""))
    que = _t("que_cpu" if por == "cpu" else "que_memoria", ctx)
    texto = _t("procesos", ctx, que=que, total=len(despues)) + "\n" + "\n".join(filas)
    return B.resultado("hecho", texto, B.obs(f"procesos (ok): {len(despues)} en total, los {len(elegidos)} que más "
                                             f"{'CPU' if por == 'cpu' else 'memoria'} gastan",
                                             "\n".join(filas_obs), origen="nombres de procesos", ctx=ctx),
                       refs=refs, comprobado=True)


# ================================================================ servicios

_NOMBRE_SERVICIO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9@._:-]{0,99}$")


def _estado_servicio(activo, ctx):
    return _t({"active": "activo", "inactive": "inactivo", "failed": "fallido", "activating": "arrancando",
               "deactivating": "inactivo", "reloading": "activo"}.get(activo, "desconocido"), ctx)


def _arranque(valor, ctx):
    clave = {"enabled": "habilitado", "enabled-runtime": "habilitado", "disabled": "deshabilitado", "static": "estatico",
             "masked": "enmascarado", "indirect": "estatico", "generated": "estatico", "alias": "estatico"}.get(valor)
    return _t(clave, ctx) if clave else (_plano(valor, 30) or _t("desconocido", ctx))


def _servicios(args, ctx):
    usuario = args["de"] == "usuario"
    base = ["systemctl"] + (["--user"] if usuario else [])
    if args["nombre"]:
        nombre = args["nombre"] if "." in args["nombre"] else args["nombre"] + ".service"
        r, fallo = _ejecutar(base + ["show", nombre, "--no-pager",
                                     "-p", "Id,Description,LoadState,ActiveState,SubState,UnitFileState"], 10, ctx,
                             escritorio=usuario)
        if fallo:
            return fallo
        v = dict(l.split("=", 1) for l in r["salida"].splitlines() if "=" in l)
        if v.get("LoadState") in (None, "", "not-found"):
            return B.resultado("hecho", _t("servicio_no", ctx, nombre=args["nombre"]),
                               B.obs(f"servicios {args['nombre']} (ok): no existe ese servicio", ctx=ctx), comprobado=True)
        texto = _t("servicio", ctx, nombre=nombre.removesuffix(".service"), desc=_plano(v.get("Description", ""), 80),
                   estado=_estado_servicio(v.get("ActiveState", ""), ctx), arranque=_arranque(v.get("UnitFileState", ""), ctx))
        return _ok(texto, f"servicios {nombre} (ok): {v.get('ActiveState', '?')} ({v.get('SubState', '?')}), "
                          f"arranque {v.get('UnitFileState', '?')}", ctx,
                   f"descripción: {v.get('Description', '')}", origen="descripción del servicio")
    r, fallo = _ejecutar(base + ["list-units", "--type=service", "--all", "--plain", "--no-legend", "--no-pager"], 12, ctx,
                         escritorio=usuario)
    if fallo:
        return fallo
    activos, fallidos = [], []
    for linea in r["salida"].splitlines():
        p = linea.split(None, 4)
        if len(p) < 4 or not p[0].endswith(".service"):
            continue
        nombre = p[0].removesuffix(".service")
        if p[2] == "failed":
            fallidos.append(nombre)
        elif p[2] == "active" and p[3] == "running":
            activos.append(nombre)
    de = _t("de_usuario", ctx) if usuario else ""
    texto = _t("servicios", ctx, de=de, activos=len(activos), fallidos=len(fallidos))
    if fallidos:
        texto += " " + _t("fallidos", ctx, lista=", ".join(fallidos[:15]))
    detalle = (f"con fallo: {', '.join(fallidos[:20]) or 'ninguno'}\nen marcha: {', '.join(activos[:40])}"
               + (" …" if len(activos) > 40 else ""))
    return _ok(texto, f"servicios (ok): {len(activos)} en marcha, {len(fallidos)} con fallo", ctx, detalle,
               origen="lista de servicios")


# ================================================================ programas

_NOMBRE_PROGRAMA = re.compile(r"^[A-Za-z0-9][A-Za-z0-9+._-]{0,99}$")


def _programas(args, ctx):
    nombre = args["nombre"]
    if not nombre:
        apt = snap = flatpak = 0
        nombres_snap = []
        if _hay("dpkg-query"):
            r = B.ejecutar(["dpkg-query", "-W", "-f=${db:Status-Abbrev}\n"], 20, ctx=ctx, max_salida=1 << 20)
            apt = sum(1 for l in r["salida"].splitlines() if l.startswith("ii"))
        if _hay("snap"):
            r = B.ejecutar(["snap", "list"], 15, ctx=ctx)
            filas = [l.split()[0] for l in r["salida"].splitlines()[1:] if l.split()] if r["ok"] else []
            snap, nombres_snap = len(filas), filas
        if _hay("flatpak"):
            r = B.ejecutar(["flatpak", "list", "--app", "--columns=application"], 15, ctx=ctx)
            flatpak = len([l for l in r["salida"].splitlines() if l.strip()]) if r["ok"] else 0
        if B._parado(ctx):
            return B.resultado("fallo", _t("parado", ctx), "parado: el alumno ha pulsado Parar.")
        return _ok(_t("programas", ctx, apt=apt, snap=snap, flatpak=flatpak),
                   f"programas (ok): {apt} paquetes, {snap} snaps, {flatpak} flatpaks", ctx,
                   "snaps: " + ", ".join(nombres_snap[:30]) if nombres_snap else None, origen="lista de snaps")
    hallado = []
    if _hay("dpkg-query"):
        r = B.ejecutar(["dpkg-query", "-W", "-f=${db:Status-Abbrev}|${Version}\n", nombre], 10, ctx=ctx)
        if r["ok"]:
            for l in r["salida"].splitlines():
                estado, _, version = l.partition("|")
                if estado.startswith("ii"):
                    hallado.append(("como_apt", _plano(version, 40)))
                    break
    if _hay("snap") and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", nombre):
        r = B.ejecutar(["snap", "list", nombre], 10, ctx=ctx)
        if r["ok"]:
            filas = [l.split() for l in r["salida"].splitlines()[1:] if l.split()]
            if filas and filas[0][0] == nombre:
                hallado.append(("como_snap", _plano(filas[0][1] if len(filas[0]) > 1 else "?", 40)))
    if _hay("flatpak") and nombre.count(".") >= 2:
        r = B.ejecutar(["flatpak", "list", "--app", "--columns=application,version"], 10, ctx=ctx)
        for l in r["salida"].splitlines() if r["ok"] else ():
            p = l.split("\t")
            if p and p[0].strip() == nombre:
                hallado.append(("como_flatpak", _plano(p[1] if len(p) > 1 else "?", 40)))
    if B.programa(nombre):
        hallado.append(("como_orden", nombre))
    if B._parado(ctx):
        return B.resultado("fallo", _t("parado", ctx), "parado: el alumno ha pulsado Parar.")
    if not hallado:
        return B.resultado("hecho", _t("programa_no", ctx, nombre=nombre),
                           B.obs(f"programas {nombre} (ok): NO está instalado", ctx=ctx), comprobado=True)
    como = "; ".join(_t(c, ctx, v=v) for c, v in hallado)
    como_obs = "; ".join(B.t(c, "es", tabla=TEXTOS, v=v) for c, v in hallado)
    return B.resultado("hecho", _t("programa_si", ctx, nombre=nombre, como=como),
                       B.obs(f"programas {nombre} (ok): SÍ está instalado ({como_obs})", ctx=ctx), comprobado=True)


# ================================================================ la forma común: validar, describir, hacer

_HACER = {"equipo": _equipo, "memoria": _memoria, "discos": _discos, "red": _red, "internet": _internet, "ping": _ping,
          "puertos": _puertos, "procesos": _procesos, "servicios": _servicios, "programas": _programas}


@B.validador
def validar(op, args, ctx=None):
    """(args_normalizados, None) o (None, motivo corto para el modelo). Lo que no es de la operación se tira."""
    if op not in OPS:
        return None, f"operación desconocida: «{_plano(op, 30)}»; las de «sistema» son: " + ", ".join(OPS)
    if args is not None and not isinstance(args, dict):
        return None, "los argumentos tienen que ir como un objeto"
    a = dict(args or {})
    if op == "ping":
        bruto = a.get("destino")
        destino = destino_valido(bruto) if isinstance(bruto, str) else ""
        if not destino:
            if bruto in (None, ""):
                return None, "ping necesita «destino»: una IP o un nombre de sitio (sin espacios ni opciones)"
            return None, "ese «destino» no vale: solo una IP o un nombre de sitio, sin espacios, «;», «|» ni opciones"
        veces, motivo = B.numero(a.get("veces"), "veces", 0, float("inf"), defecto=4)
        if motivo:
            return None, motivo + " (de 1 a 10)"
        return {"destino": destino, "veces": min(10, max(1, veces))}, None
    if op == "procesos":
        orden = str(a.get("orden", "memoria") or "memoria").strip().lower()
        orden = {"ram": "memoria", "mem": "memoria", "memory": "memoria", "memòria": "memoria", "procesador": "cpu",
                 "processador": "cpu", "cpu": "cpu"}.get(orden, orden)
        if orden not in ("memoria", "cpu"):
            return None, "«orden» tiene que ser «memoria» o «cpu»"
        n, motivo = B.numero(a.get("n"), "n", 0, float("inf"), defecto=10)
        if motivo:
            return None, motivo + " (de 1 a 15)"
        return {"orden": orden, "n": min(15, max(1, n))}, None
    if op == "servicios":
        nombre = str(a.get("nombre", "") or "").strip()
        if nombre and not _NOMBRE_SERVICIO.match(nombre):
            return None, "«nombre» tiene que ser el nombre de un servicio (como «ssh» o «cups.service»)"
        de = str(a.get("de", "sistema") or "sistema").strip().lower()
        de = {"user": "usuario", "usuari": "usuario", "system": "sistema"}.get(de, de)
        if de not in ("sistema", "usuario"):
            return None, "«de» tiene que ser «sistema» o «usuario»"
        return {"nombre": nombre, "de": de}, None
    if op == "programas":
        nombre = str(a.get("nombre", "") or "").strip()
        if nombre and not _NOMBRE_PROGRAMA.match(nombre):
            return None, "«nombre» tiene que ser el nombre de un programa o paquete (letras, números, «-», «.», «+»)"
        return {"nombre": nombre}, None
    if op == "equipo":
        v = a.get("nombre")
        si = v is True or (isinstance(v, (int, float)) and not isinstance(v, bool) and v == 1) or \
            (isinstance(v, str) and B._plegar(v) in ("true", "si", "yes", "1", "nombre"))
        return ({"nombre": True} if si else {}), None
    return {}, None


def describir(op, args=None, idioma="es"):
    """La frase llana de lo que se va a hacer (la escribe el programa, nunca el modelo)."""
    a = dict(args or {})
    i = idioma if idioma in B.IDIOMAS else "es"
    if op == "internet":
        return B.t("d_internet", i, tabla=TEXTOS, ip=PING_INTERNET[0], nombre=NOMBRE_INTERNET)
    if op == "ping":
        return B.t("d_ping", i, tabla=TEXTOS, destino=_plano(a.get("destino", "?"), 60), veces=a.get("veces", 4))
    if op == "procesos":
        return B.t("d_procesos", i, tabla=TEXTOS,
                   que=B.t("que_cpu" if a.get("orden") == "cpu" else "que_memoria", i, tabla=TEXTOS))
    if op == "servicios":
        que = (" «" + _plano(a["nombre"], 60) + "»") if a.get("nombre") else ""
        return B.t("d_servicios", i, tabla=TEXTOS, que=que)
    if op == "equipo" and a.get("nombre"):
        return B.t("d_equipo_nombre", i, tabla=TEXTOS)
    if op == "programas":
        if a.get("nombre"):
            return B.t("d_programas", i, tabla=TEXTOS, nombre=_plano(a["nombre"], 60))
        return B.t("d_programas_todos", i, tabla=TEXTOS)
    if op in OPS:
        return B.t("d_" + op, i, tabla=TEXTOS)
    return B.t("op_mala", i, tabla=TEXTOS, op=_plano(op, 30))


@B.seguro
def hacer(op, args, ctx):
    """Hace la consulta y devuelve el resultado de siempre (nunca lanza hacia fuera, salvo el cerrojo de pruebas)."""
    args_n, motivo = validar(op, args, ctx)
    if motivo:
        if op not in OPS:
            return B.resultado("no_puedo", _t("op_mala", ctx, op=_plano(op, 30)), "rechazado: " + motivo)
        return B.rechazado(motivo, ctx)
    if B._parado(ctx):
        return B.resultado("fallo", _t("parado", ctx), "parado: el alumno ha pulsado Parar.")
    return _HACER[op](args_n, ctx)


# ================================================================ entender preguntas de siempre (sin modelo)

_PREGUNTAS = (
    ("ping", r"\b(?:haz(?:me)?|fes(?:-me)?|do|make|hacer|fer)?\s*(?:un\s+)?ping\s+(?:a\s+|al\s+|to\s+)?(\S+)"),
    ("internet", r"\b(?:hay|tengo|tinc|hi ha|have i|do i have|is there)\b.*\b(?:internet|conexi[oó]n|connexi[oó]|connection)\b"
                 r"|\bfunciona (?:el |l')?internet\b|\binternet\b.*\?"),
    ("red", r"\b(?:mi|la meva|my)\s+(?:ip|direcci[oó]n ip|adre[cç]a ip|ip address)\b|\bpuerta de enlace\b|\bporta d'enlla[cç]\b"
            r"|\bgateway\b|\b(?:qu[eé]|cu[aá]l|quina|what)\b.*\b(?:ip|dns)\b"),
    ("procesos", r"\b(?:procesos|processos|processes)\b|\b(?:qu[eé]|quin|what)\b.*\b(?:gasta|consume|consumeix|uses?)\b"),
    ("memoria", r"\b(?:memoria|mem[oò]ria|ram|memory)\b"),
    ("discos", r"\b(?:disco|discos|disc|disk|espacio libre|espai lliure|disk space|me queda de espacio|em queda d'espai)\b"),
    ("puertos", r"\b(?:puertos?|ports?)\b.*\b(?:abiertos?|oberts?|open|escuchando|escoltant|listening)\b"
                r"|\b(?:abiertos?|oberts?|open)\b.*\b(?:puertos?|ports?)\b"),
    ("servicios", r"\b(?:servicios?|serveis?|services?)\b"),
    ("programas", r"\b(?:est[aà] instal·?lat|est[aá] instalado|is installed|tengo instalado|tinc instal·lat)\b"
                  r"|\bis\s+[a-z0-9][a-z0-9+._-]{1,40}\s+installed\b"),
    ("equipo", r"\b(?:qu[eé] (?:ordenador|equipo|sistema)|quin (?:ordinador|equip|sistema)|what (?:computer|system)"
               r"|versi[oó]n de (?:ubuntu|linux)|versi[oó] d'(?:ubuntu|linux)|procesador|processador|cpu)\b"),
)


# (H4) ¿La persona pregunta cómo se llama su equipo? Solo entonces vale «nombre»: true en «equipo».
_EQUIPO_ES = r"(?:equipo|ordenador|pc|portatil|maquina(?! virtual))"
_EQUIPO_CA = r"(?:equip|ordinador|pc|portatil|maquina(?! virtual))"
_PIDE_NOMBRE = re.compile(
    r"\bhost ?name\b"
    r"|\bcomo se llama (?:mi |el |la |este |esta )?" + _EQUIPO_ES + r"\b"
    r"|\bque nombre tiene (?:mi |el |la |este |esta )?" + _EQUIPO_ES + r"\b"
    r"|\bnombre (?:de |del )?(?:mi |este |esta |el |la )?" + _EQUIPO_ES + r"\b"
    r"|\bcom es diu (?:el meu |la meva |l'|aquest |aquesta )?" + _EQUIPO_CA + r"\b"
    r"|\bquin nom te (?:el meu |la meva |l'|aquest |aquesta )?" + _EQUIPO_CA + r"\b"
    r"|\bnom (?:de |del )?(?:l'|el meu |la meva |aquest |aquesta |la )?" + _EQUIPO_CA + r"\b"
    r"|\b(?:computer|pc|laptop|machine)(?:'s)? name\b|\bname of (?:my |the |this )?(?:computer|pc|laptop|machine)\b"
    r"|\bwhat is my (?:computer|pc|laptop|machine) called\b")
# (lo que NO es preguntarlo: cambiarlo o pedir que no se diga)
_NO_PIDE_NOMBRE = re.compile(
    r"\b(?:cambia|cambiar|cambiale|renombra|renombrar|pon|ponle|poner|modifica|modificar"
    r"|canvia|canviar|canvia-li|reanomena|reanomenar|posa|posa-li|posar"
    r"|change|rename|set)\b"
    r"|\b(?:no|ni|nunca|never|don't|dont|do not)\b[^.?!]{0,25}\b(?:dig|digas|diguis|digui|muestr|ensenyi|ensenyis|"
    r"tell|show|say|donis|ensenes|pongas|posis)")


def pide_nombre(texto):
    """¿Ese texto (de la PERSONA) pregunta el nombre de su equipo? («¿cómo se llama mi equipo?», «¿qué nombre tiene mi
    máquina?», «quin nom té el meu ordinador», «what's my computer's name?», «hostname»). Cambiarlo («cambia el nombre
    del equipo…») o pedir que no se diga («no me digas el nombre…») no es preguntarlo."""
    s = B._plegar(str(texto or "").replace("’", "'"))
    return bool(_PIDE_NOMBRE.search(s)) and not _NO_PIDE_NOMBRE.search(s)


def entender(texto):
    """Una pregunta de siempre → (op, args) para `hacer`, o None si no es una de ellas (entonces decide el modelo).
    Reconoce castellano, catalán e inglés: «¿cuál es mi IP?», «haz ping a 8.8.8.8», «¿cuánta memoria tengo?»…"""
    s = str(texto or "").strip().lower()
    if not s or len(s) > 200:
        return None
    if pide_nombre(s):
        return "equipo", {"nombre": True}
    for op, patron in _PREGUNTAS:
        m = re.search(patron, s)
        if not m:
            continue
        if op == "ping":
            destino = destino_valido(m.group(1).strip("¿?¡!.,;:«»\"'"))
            if not destino:
                return None
            return "ping", {"destino": destino, "veces": 4}
        if op == "programas":
            m2 = (re.search(r"\bis\s+([a-z0-9][a-z0-9+._-]{1,40})\s+installed\b", s)
                  or re.search(r"([a-z0-9][a-z0-9+._-]{1,40})\s+(?:est[aàá]|is)\s", s)
                  or re.search(r"(?:instalado|instal·lat|installed)\s+(?:el |la |l')?([a-z0-9][a-z0-9+._-]{1,40})", s))
            nombre = m2.group(1).strip("._-") if m2 else ""
            if not nombre or nombre in ("programa", "program", "paquete", "paquet", "ya", "ja", "it", "esto", "aixo"):
                return None
            return "programas", {"nombre": nombre}
        if op == "procesos":
            return "procesos", {"orden": "cpu" if re.search(r"\b(?:cpu|procesador|processador)\b", s) else "memoria", "n": 10}
        return op, {}
    return None
