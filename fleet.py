"""Las máquinas de VirtualBox vistas desde fuera: cuáles hay, cuál toca en cada paso «vm», encenderlas,
la ficha de cada una y un latido que las mantiene despiertas.

Todo se pregunta con VBoxManage (órdenes cortas y con límite de tiempo), sin abrir sesión con ninguna máquina.
Las únicas órdenes que cambian algo están en `start()`: encender, y apagar antes la que se ha quedado colgada.
Lo único que se le manda a una máquina por dentro son movimientos de ratón: nunca teclas ni clics.
"""
import json
import os
import re
import subprocess
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pc

MEM = Path(os.environ.get("SCRIPTS_ASIX_MEM", Path.home() / ".local" / "share" / "scripts-asix" / "memoria"))

# ---------------------------------------------------------------- lo que dice VBoxManage


def _vbox(*args, timeout=15):
    """Una orden a VBoxManage. Devuelve (ha ido bien, lo que ha escrito, el error)."""
    if os.environ.get("SCRIPTS_ASIX_PRUEBAS") and getattr(subprocess.run, "__module__", "") == "subprocess":
        # bajo las pruebas solo se llega a VBoxManage si `subprocess.run` es un doble: la de verdad, nunca (como host.py)
        raise AssertionError("una prueba ha intentado usar el VirtualBox de verdad")
    try:
        r = subprocess.run(["VBoxManage", *args], capture_output=True, text=True, errors="replace", timeout=timeout,
                           env=pc.entorno_limpio())
        return r.returncode == 0, r.stdout, r.stderr.strip()
    except subprocess.TimeoutExpired:
        return False, "", "VirtualBox no ha contestado a tiempo"
    except FileNotFoundError:
        return False, "", "no encuentro VirtualBox en este ordenador"
    except (OSError, subprocess.SubprocessError) as e:
        return False, "", str(e)


def _info(name):
    """Lo que VirtualBox tiene apuntado de una máquina (showvminfo): {clave: valor}. Vacío si no existe o no contesta."""
    info = {}
    for line in _vbox("showvminfo", name, "--machinereadable")[1].splitlines():
        key, sep, value = line.partition("=")
        if sep:      # la primera vez que sale una clave es la buena: detrás viene la descripción, que es texto libre
            info.setdefault(key.strip('"'), value.strip().strip('"'))
    return info


def _props(name):
    """Lo que cuentan las Guest Additions de una máquina (guestproperty enumerate): {clave: valor}."""
    return dict(re.findall(r"^(/\S.*?)\s+= '(.*?)'\s+@ ", _vbox("guestproperty", "enumerate", name)[1], re.M))


_TYPES = {}


def _types():
    """Los sistemas que conoce VirtualBox: {descripción: (identificador, familia)}. La lista se pide una sola vez."""
    if not _TYPES:      # se llena de golpe: otro hilo no la ve nunca a medias
        _TYPES.update({text.strip(): (ident, {"Windows": "windows", "Linux": "linux"}.get(family, "other"))
                       for ident, text, family in re.findall(r"^ID / Description:\s*(\S+) -- (.+)\nFamily:\s*(\w+)",
                                                             _vbox("list", "ostypes")[1], re.M)})
    return _TYPES


def _ostype(desc):
    """De la descripción que da showvminfo («Windows 10 (64-bit)») al identificador y la familia: ("Windows10_64",
    "windows"). Si VirtualBox no da su lista de sistemas, se queda la descripción y la familia se saca de ella."""
    low = desc.lower()
    guess = "windows" if "windows" in low else "linux" if re.search("linux|ubuntu|debian", low) else "other"
    return _types().get(desc) or (desc, guess)


def inventory():
    """Todas las máquinas de VirtualBox, encendidas o no:
    [{"name", "state": "running"|"poweroff"|"saved"|"paused"|"aborted"…, "ostype", "family", "ram": MB, "cpus"}].
    El estado es el que dice VirtualBox, tal cual: una máquina colgada sale como "gurumeditation"."""
    names = re.findall(r'^"(.+)" \{', _vbox("list", "vms")[1], re.M)
    if not names:      # no hay máquinas o VirtualBox no contesta: no se le espera otra vez
        return []
    with ThreadPoolExecutor(max_workers=9) as pool:      # una orden por máquina, todas a la vez
        pool.submit(_types)
        infos = list(pool.map(_info, names))
    out = []
    for name, info in zip(names, infos):
        if info:      # una máquina que VirtualBox no puede abrir («<inaccessible>») no da datos: no se cuenta
            ostype, family = _ostype(info.get("ostype", ""))
            out.append({"name": name, "state": info.get("VMState", ""), "ostype": ostype, "family": family,
                        "ram": int("0" + re.sub(r"\D", "", info.get("memory", ""))),
                        "cpus": int("0" + re.sub(r"\D", "", info.get("cpus", "")))})
    return out


# ---------------------------------------------------------------- qué máquina es la de cada paso «vm»

KINDS = ("windows", "metasploitable", "kali", "ubuntu", "debian")      # en este orden se buscan en una etiqueta
SAME = {"win": "windows", "meta": "metasploitable", "msf": "metasploitable", "servidor": "server", "srv": "server",
        "cliente": "client", "desktop": "client", "escritorio": "client", "escriptori": "client"}
FILLER = {*KINDS, "linux", "server", "la", "el", "de", "del", "un", "una", "maquina", "virtual", "vm", "mv", "amb", "con",
          "i", "y", "o", "bit", "bits"}
BITS = {"32", "64", "86"}
GLUED = re.compile("|".join(sorted({*KINDS, *SAME, "linux", "server", "client"}, key=len, reverse=True)))
MIN, LEAD = 3.0, 1.5      # puntos mínimos para elegir sola una máquina y ventaja que le tiene que sacar a la segunda


def _plain(text):
    """En minúsculas y sin tildes."""
    return unicodedata.normalize("NFD", str(text)).encode("ascii", "ignore").decode().lower()


def _words(text):
    """Las palabras y los números de un nombre, con los sinónimos igualados y las conocidas despegadas:
    «UbuntuServer» y «ubuntuserver» → {ubuntu, server}; «Dual Boot Ubuntu + W10» → {dual, boot, ubuntu, windows, 10}."""
    text = _plain(re.sub(r"([a-z])([A-Z])", r"\1 \2", str(text)))
    text = re.sub(r"\bw(?=\d)", "windows", text)
    words = set()
    for word in re.findall(r"[a-z]+|\d+", text):
        parts = GLUED.findall(word)      # solo se despega si TODO son palabras conocidas: «observer» no es un «server»
        words.update(parts if "".join(parts) == word else [word])
    return {SAME.get(w, w) for w in words}


def _versions(text):
    """Los números de un texto que pueden ser una versión: «Ubuntu 24.04» → {24}; «W10» → {10}; «Windows10_64» → {10}.
    No cuentan lo de detrás del punto (el «04» lo llevan la 22.04 y la 24.04) ni los de «64 bits»."""
    return set(re.findall(r"(?<![\d.,])\d+", _plain(text))) - BITS


def _wants(need):
    """Lo que pide un paso «vm»: (sistema, si tiene que ser un servidor (None = da igual), palabras de la etiqueta y del
    id, si habla de dos sistemas a la vez). Un sistema que no dice nada conocido («no-sé») es como no ponerlo: se saca
    de la etiqueta."""
    system = _words(need.get("os") or "")
    words = _words(need.get("label") or "") | {w for w in _words(need["id"]) if w.isalpha()}
    kinds = [k for k in (*KINDS, "linux") if k in system] or [k for k in (*KINDS, "linux") if k in words]
    kind, mixed = kinds[0] if kinds else None, len(set(kinds) - {"linux"}) > 1
    if "server" in system | words:
        return kind, True, words, mixed
    return kind, False if kind in ("windows", "ubuntu") else None, words, mixed      # «ubuntu» a secas es el de escritorio


def _fits(kind, m):
    """Cuánto casa el tipo que la máquina tiene apuntado en VirtualBox con el sistema pedido:
    2 = es ese, 1 = podría serlo (Kali está apuntada como Debian; Metasploitable, como Ubuntu), 0 = es otro."""
    low = m["ostype"].lower()
    mine = next((k for k in ("ubuntu", "debian") if k in low), "linux") if m["family"] == "linux" else m["family"]
    if kind in (mine, m["family"]):
        return 2
    return int(m["family"] == "linux" and kind != "windows" and (mine == "linux" or kind not in ("ubuntu", "debian")))


def _score(need, m):
    """Los puntos de una máquina como candidata a un paso «vm». Con menos de MIN no se elige sola."""
    kind, server, words, doubt = _wants(need)      # con una duda de fondo nunca se elige sola, tenga los puntos que tenga
    name, label = _words(m["name"]), need.get("label") or ""
    pts = 0.5 if m["state"] == "running" else 0.0      # a igualdad de puntos, delante la que ya está encendida
    if kind:
        fit = _fits(kind, m)
        pts += (4 if fit else 2) if kind in name else (0, 1, 3)[fit]      # lo dice el nombre, VirtualBox, o los dos
        other = name & set(KINDS) - {kind}
        if other and (kind != "linux" or "windows" in other):
            pts, doubt = pts - 2, True      # el nombre habla de otro sistema (o de dos, como un arranque dual)
    if server is not None:
        is_server = "server" in name or bool(re.match(r"windows20\d\d", m["ostype"].lower()))
        pts += (2 if server else 0) if server == is_server else -2.5      # un servidor no vale de escritorio, ni al revés
    pts += 2 * len((words - FILLER) & name)      # lo demás de la etiqueta que sale en el nombre: «10», «client»…
    if name and _words(label) == name:
        pts, doubt = pts + 4, False      # la etiqueta es el nombre de la máquina: la han pedido a ella
    asked, has = _versions(label), _versions(m["name"]) | _versions(m["ostype"])
    if asked and has and not asked & has:
        pts, doubt = pts - 3, True      # piden una versión y esta es de otra (Windows 11 y hay un Windows 10)
    return min(pts, MIN - 1) if doubt else pts


def _rank(need, free):
    """Las máquinas libres que pueden ser la de un paso «vm», de más a menos puntos: [(puntos, nombre)]."""
    kind = _wants(need)[0]
    return sorted(((_score(need, m), m["name"]) for m in free if not kind or _fits(kind, m) or kind in _words(m["name"])),
                  key=lambda s: -s[0])


def match(needs, inv, memory=None):
    """Reparte las máquinas del inventario entre los pasos «vm» del guion.

    `needs` = [{"id", "label", "os"}]; `memory` = {etiqueta normalizada: nombre} de otras veces.
    Devuelve {id: {"name": nombre o None, "options": [candidatas, la mejor primero], "why": por qué}}.
    Solo pone nombre cuando no hay duda: la recordada, o una candidata con puntos de sobra y ventaja sobre la segunda.
    Si no, `name` es None y decide el alumno entre las `options`. Una máquina no se da a dos pasos."""
    given = {}      # id → (nombre, por qué)

    def free():
        return [m for m in inv if m["name"] not in {name for name, _why in given.values()}]

    for need in needs:      # (1) la de otras veces, si sigue existiendo
        name = (memory or {}).get(_key(need.get("label") or need["id"]))
        if name in [m["name"] for m in free()]:
            given[need["id"]] = (name, "Es la misma que la última vez.")
    while True:      # (2) y (3) por nombre y por sistema: primero el paso que lo tiene más claro
        clear = []
        for need in needs:
            rank = [] if need["id"] in given else _rank(need, free())
            enough = rank and (rank[0][0] >= MIN or (len(inv) == 1 and not _wants(need)[0]))
            if enough and (len(rank) == 1 or rank[0][0] - rank[1][0] >= LEAD):
                clear.append((rank[0][0], need["id"], rank[0][1], len(rank)))
        if not clear:
            break
        _pts, vid, name, rivals = max(clear, key=lambda c: c[0])
        given[vid] = (name, "Es la única que encaja." if rivals == 1 else "Es la que mejor encaja por el nombre y el sistema.")
    out = {}
    for need in needs:      # las opciones: lo que queda libre al final, la mejor primero
        name, why = given.get(need["id"], (None, ""))
        names = [n for _pts, n in _rank(need, free())]
        if not name:
            why = ("Ninguna máquina libre encaja." if not names else "Hay varias que podrían ser y ninguna destaca."
                   if len(names) > 1 else f"«{names[0]}» podría ser, pero no está claro.")
        out[need["id"]] = {"name": name, "options": ([name] if name else []) + names, "why": why}
    return out


# ---------------------------------------------------------------- memoria: maquinas.json


def _key(label):
    return " ".join(re.findall(r"[a-z0-9]+", _plain(label)))


def _load(file):
    try:
        data = json.loads((MEM / file).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _part(data, part):
    """Una de las dos partes de maquinas.json («etiquetas» o «usuarios»): {clave: texto}. Lo que no tenga esa forma no cuenta."""
    got = data.get(part)
    return {k: v for k, v in got.items() if isinstance(v, str)} if isinstance(got, dict) else {}


_WRITING = threading.Lock()


def _save(part, key, value):
    with _WRITING:      # card() apunta desde cualquier hilo: de uno en uno, y el archivo se cambia entero de golpe
        data = _load("maquinas.json")
        data[part] = {**_part(data, part), key: value}
        try:
            MEM.mkdir(parents=True, exist_ok=True)
            fresh = MEM / "maquinas.json.nuevo"
            fresh.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(fresh, MEM / "maquinas.json")
        except OSError:
            pass


def memory():
    """Qué máquina fue cada etiqueta otras veces: {etiqueta normalizada: nombre de la máquina}."""
    return _part(_load("maquinas.json"), "etiquetas")


def remember(label, name):
    """Apunta que la etiqueta `label` de un guion («Kali Linux») es en este ordenador la máquina `name`."""
    _save("etiquetas", _key(label), name)


def remember_user(name, user):
    """Apunta con qué usuario se entra en una máquina (sale luego en su ficha)."""
    _save("usuarios", name, user)


def usuario_recordado(maquina) -> str:
    """Con qué usuario se entra en esa máquina, si ya se ha visto (lo que apuntó remember_user); "" si no se sabe. Es
    la forma pública de leerlo: el Asistente lo usa para saber de quién es una cuenta antes de borrarla (HR-1)."""
    try:
        return str(_part(_load("maquinas.json"), "usuarios").get(str(maquina or "")) or "")
    except Exception:  # noqa: BLE001  (sin memoria de máquinas: no se sabe)
        return ""


# ---------------------------------------------------------------- encender

RESERVE = 2048      # MB que se le dejan libres al ordenador
OFF = ("poweroff", "saved", "aborted", "aborted-saved", "teleported")      # estados en los que no ocupa memoria
HUNG = "gurumeditation"      # así deja VirtualBox a la que se ha colgado: no responde y solo se sale apagándola


def _free_mb():
    """La memoria que el ordenador puede dar ahora mismo (MemAvailable de /proc/meminfo), en MB. None si no se sabe."""
    try:
        return int(re.search(r"^MemAvailable:\s+(\d+) kB", Path("/proc/meminfo").read_text(), re.M)[1]) // 1024
    except (OSError, TypeError, ValueError):
        return None


def ram_ok(names, inv):
    """¿Cabe encender esas máquinas? Suma la memoria de las que están apagadas (la que está en marcha, en pausa o
    colgada ya tiene cogida la suya). Devuelve (cabe, frase)."""
    off = [m for m in inv if m["name"] in names and m["state"] in OFF]
    need, free = sum(m["ram"] for m in off), _free_mb()
    if not off or free is None:
        return True, ""
    gb = lambda mb: f"{mb / 1024:.1f}".replace(".", ",")  # noqa: E731
    which = ", ".join(f"«{m['name']}»" for m in off)
    if free - need >= RESERVE:
        return True, f"Hay memoria para encender {which}: piden {gb(need)} GB y el ordenador tiene {gb(free)} GB libres."
    return False, (f"No hay memoria para encender {which}: piden {gb(need)} GB y el ordenador solo tiene {gb(free)} GB libres "
                   f"(hay que dejarle {gb(RESERVE)} GB). Apaga alguna máquina o cierra algún programa que no uses.")


def start(name):
    """Enciende una máquina con su ventana (el alumno necesita dónde escribir la contraseña). Devuelve (encendida, frase).
    A la que se ha quedado colgada la apaga antes (es lo ÚNICO que se apaga aquí: una colgada ya no tiene nada que perder)."""
    state = _info(name).get("VMState", "")
    if state in ("running", "paused", "starting", "restoring"):
        return True, f"«{name}» ya estaba encendida."
    hung = state == HUNG
    if hung:
        _vbox("controlvm", name, "poweroff", timeout=60)
    for left in (3, 2, 1, 0) if hung else (0,):      # VirtualBox tarda un momento en soltar a la que acaba de apagar
        ok, _out, err = _vbox("startvm", name, "--type", "gui", timeout=90)
        if ok or not left:
            break
        time.sleep(3)
    if ok:
        return True, (f"«{name}» se había quedado colgada: la he apagado y la he vuelto a encender." if hung
                      else f"He encendido «{name}».")
    said = err.splitlines()[0].replace("VBoxManage: error: ", "")[:200] if err else "VirtualBox no ha contestado"
    return False, f"No he podido encender «{name}»{', que se había quedado colgada' if hung else ''}: {said}"


# ---------------------------------------------------------------- la ficha de una máquina


def _system(name, desc, ostype, family, props):
    """El sistema dicho para personas: «Windows 10», «Ubuntu Server (consola de texto)», «Kali Linux»…"""
    words, product = _words(name), props.get("/VirtualBox/GuestInfo/OS/Product", "")
    if family == "windows" and product.startswith("Windows"):
        return product      # lo que dice el propio Windows manda sobre lo que se eligió al crear la máquina
    if family == "linux" and ("kali" in words or "kali" in props.get("/VirtualBox/GuestInfo/OS/Release", "")):
        return "Kali Linux"
    if family == "linux" and "metasploitable" in words:
        return "Metasploitable"
    if family == "linux" and ("ubuntu" in words or "ubuntu" in ostype.lower()):
        return "Ubuntu Server (consola de texto)" if "server" in words else "Ubuntu de escritorio"
    return re.sub(r"\s*\([^()]*bit\)", "", desc)


def _ips(info, props):
    """Las direcciones de todas las tarjetas: las que dicen las Guest Additions o, si no dicen nada y la máquina está
    en marcha, las que le ha dado el DHCP de sus redes de VirtualBox."""
    ips = [v for k, v in sorted(props.items()) if re.fullmatch(r"/VirtualBox/GuestInfo/Net/\d+/V4/IP", k)
           and props.get(k[:-len("V4/IP")] + "Status", "Up") == "Up"]
    if ips or info.get("VMState") != "running":
        return ips
    for n in range(1, 9):
        net = {"natnetwork": info.get(f"nat-network{n}"), "intnet": info.get(f"intnet{n}"),
               "hostonly": "HostInterfaceNetworking-" + info.get(f"hostonlyadapter{n}", "")}.get(info.get(f"nic{n}"))
        mac = info.get(f"macaddress{n}")
        if net and mac:
            out = _vbox("dhcpserver", "findlease", f"--network={net}", f"--mac-address={mac}")[1]
            ip = re.search(r"IP Address:\s*(\d+\.\d+\.\d+\.\d+)", out)
            if ip and re.search(r"State:\s*acked", out):      # una concesión caducada ya no dice dónde está la máquina
                ips.append(ip.group(1))
    return ips


def card(name, vm=None):
    """La ficha de una máquina, para la app, para la IA y para el informe:
    {"name", "family", "ostype", "system", "screen": (ancho, alto) o None, "ips", "additions", "user", "layout"}.
    Con `vm` (la conexión ya abierta) el tamaño de la pantalla es el de este momento."""
    info, props = _info(name), _props(name)
    ostype, family = _ostype(info.get("ostype", ""))
    mode = re.match(r"(\d+),(\d+),", info.get("VideoMode", ""))
    screen = (int(mode[1]), int(mode[2])) if mode else None
    try:
        size = tuple(vm.size()) if vm else None
    except Exception:  # noqa: BLE001      la máquina se acaba de apagar o la conexión se ha caído: vale lo que dice VirtualBox
        size = None
    user = props.get("/VirtualBox/GuestInfo/OS/LoggedInUsersList", "").split(",")[0].strip()
    known = _part(_load("maquinas.json"), "usuarios")
    if user and known.get(name) != user:
        remember_user(name, user)      # para saberlo también cuando la máquina esté en la pantalla de inicio de sesión
    layout = _load("teclados.json").get(name)
    return {"name": name, "family": family, "ostype": ostype,
            "system": _system(name, info.get("ostype", ""), ostype, family, props),
            "screen": size if size and all(size) else screen,
            "ips": _ips(info, props), "additions": "/VirtualBox/GuestAdd/Version" in props,
            "user": user or known.get(name), "layout": layout if layout in ("es", "us") else None}


# ---------------------------------------------------------------- mantenerlas despiertas (solo ratón)

NEAR = (48, 14)      # el punto vecino del latido: con menos distancia no siempre cuenta como actividad
PAUSE = 0.2          # segundos entre un punto y el siguiente


def _spot(vm, w, h):
    """Dónde dejó la app el ratón, o None si no se sabe o ese punto ya no cae en la pantalla (la ventana ha encogido)."""
    spot = getattr(vm, "pointer", None)
    return spot if spot and 0 <= spot[0] < w and 0 <= spot[1] < h else None


def _nudge(vm):
    """Mueve el ratón a un punto vecino y lo devuelve a donde lo dejó la app (dos puntos distintos)."""
    w, h = vm.size()
    if not w or not h:
        return
    spot = _spot(vm, w, h)
    if spot:
        x, y = spot
        vm.move(x + NEAR[0] if x + NEAR[0] < w else x - NEAR[0], y + NEAR[1] if y + NEAR[1] < h else y - NEAR[1])
        time.sleep(PAUSE)
        vm.move(x, y)
    else:
        x, y = int(w * 0.5), int(h * 0.62)
        vm.move(x, y)
        time.sleep(PAUSE)
        vm.move(x + NEAR[0], y + NEAR[1])


def wake(vm):
    """Despierta una pantalla dormida con un barrido amplio del ratón (8 puntos separados unos 90 px: uno corto no
    basta) y lo devuelve a donde estaba. Sin teclas ni clics."""
    w, h = vm.size()
    if not w or not h:
        return
    for k in range(8):
        vm.move(min(w - 2, int(w * 0.15) + 90 * k), min(h - 2, int(h * 0.4) + 20 * k))
        time.sleep(PAUSE)
    spot = _spot(vm, w, h)
    if spot:
        vm.move(*spot)


class Heartbeat(threading.Thread):
    """El latido: mantiene despiertas las máquinas de la práctica para que no se apaguen ni se bloqueen.

    Cada `every` segundos, a cada máquina vigilada que lleve ese tiempo sin recibir nada de la app le mueve un poco
    el ratón. `busy` es el cerrojo que el motor tiene cogido mientras hace un paso: el latido solo actúa si lo
    consigue sin esperar, y lo suelta al acabar. De cada máquina solo usa `size()`, `move()`, `pointer` y `last_input`.
    Usa las conexiones que ya tiene abiertas el motor, sin preparar nada en este hilo (con VirtualBox 7.2 se ha
    comprobado que desde otro hilo se pueden LEER tal cual y que llamar aquí a `deinitPerThread` tumba el programa;
    mover el ratón desde otro hilo está por probar en una máquina de verdad)."""

    def __init__(self, busy=None, every=50.0):
        super().__init__(daemon=True, name="latido")
        self.busy, self.every = busy, every
        self._vms = {}      # id de la máquina → [máquina, cuándo fue su último latido]
        self._halt = threading.Event()

    def watch(self, vm):
        self._vms.setdefault(id(vm), [vm, 0.0])

    def unwatch(self, vm):
        self._vms.pop(id(vm), None)

    def stop(self):
        self._halt.set()

    def _due(self, entry):
        return time.time() - max(getattr(entry[0], "last_input", None) or 0.0, entry[1]) >= self.every

    def _beat(self, entry):
        if not self._due(entry) or (self.busy is not None and not self.busy.acquire(blocking=False)):
            return
        try:
            if self._due(entry):      # el motor puede haber tecleado justo antes de soltar el cerrojo
                entry[1] = time.time()
                _nudge(entry[0])
        finally:
            if self.busy is not None:
                self.busy.release()

    def run(self):
        while not self._halt.wait(min(1.0, self.every / 5)):
            for entry in list(self._vms.values()):
                try:
                    self._beat(entry)
                except Exception:  # noqa: BLE001      una máquina apagada o desconectada no tumba el latido
                    pass
