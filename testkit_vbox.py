"""La VirtualBox de mentira para las pruebas de vbox.py (y de lo que lo use): `VirtualBoxFalsa`.

Es un modelo en memoria (máquinas con sus ajustes, estado, controladoras, discos, lector de DVD, adaptadores, reglas de
puertos, carpetas compartidas e instantáneas; redes NAT; redes solo anfitrión) con una carpeta de máquinas temporal de
verdad, donde los discos son archivos pequeños. Entiende SOLO las órdenes de la lista cerrada de vbox.py y contesta como
VBoxManage 7.2 (`showvminfo --machinereadable` con las claves que da esa versión, «0%...100%» en las largas). Una orden
o una opción que no entienda hace FALLAR la prueba (AssertionError), igual que una con «--delete-all».

Rechaza, con los mismos mensajes, lo que rechazó el VirtualBox 7.2.22 de verdad en la primera prueba real: `storagectl`
con menos de 4 argumentos tras la orden («Too few parameters»: «--name=SATA --portcount=2» no llega, «--name SATA
--portcount 2» sí), `natnetwork` con uno solo tras la acción («Not enough parameters»: «remove --netname=N»),
`dhcpserver modify` sobre una red sin servidor DHCP («DHCP server does not exist») y `--medium=additions` en un puerto
sin lector («Could not find file for the medium '<carpeta actual>/additions'»). Los errores de forma salen con la
cabecera «Oracle VirtualBox Command Line Management Interface…» delante, como en el de verdad.

El DHCP de las redes NAT, como lo midió la segunda prueba real (7.2.22): «natnetwork add --dhcp on» NO crea servidor
DHCP (`list dhcpservers` no lo enseña: VirtualBox lo crea más tarde, al arrancar la red); «dhcpserver add --network=N»
lo crea (y falla si ya hay uno); «dhcpserver modify» y «dhcpserver remove» sin servidor fallan («DHCP server does not
exist» · «Failed to find DHCP server for network 'N'»); y «natnetwork remove» deja el servidor huérfano. `dhcpserver`
entiende «--opción=valor» y «--opción valor», como el de verdad. `list dhcpservers` sale con las claves del de verdad
(«NetworkName:», «Dhcpd IP:», «LowerIPAddress:», «UpperIPAddress:», «NetworkMask:», «Enabled:») y los renglones de
opciones que lleva detrás.

Las redes NAT EN MARCHA, como las midieron a mano la tercera y la cuarta prueba real (7.2.22). Una red arrancada tiene
su proceso VBoxNetNAT y, si tiene DHCP, su VBoxNetDHCP con lo que tenía el servidor al arrancar (`vivos`: la dirección,
la máscara y el reparto que está usando, que no cambian con «dhcpserver modify» hasta reiniciarlo; `archivos`: lo que
lleva el archivo «<red>-Dhcpd.config», que se escribe al arrancarlo o reiniciarlo). Lo medido:
  · «natnetwork start» de una red con DHCP y sin servidor crea el de fábrica (en la .2, de red+3 a la penúltima). Si
    ya hay un VBoxNetDHCP de esa red funcionando (la red en marcha, o uno SUELTO con la red parada) falla con rc=2
    («Cannot start DHCP server because it is already running (pid …)») y NO arranca el VBoxNetNAT.
  · «natnetwork stop» va bien esté o no en marcha; para su VBoxNetNAT y el VBoxNetDHCP que la red lleva de la mano, y
    los procesos que quedaron de una red quitada con ese nombre. Un VBoxNetDHCP que la red NO lleva de la mano se queda
    vivo: el que arrancó «dhcpserver start» con la red parada, el que quedó tras un «natnetwork start» repetido, y el
    que arrancó «dhcpserver start» tras quitar y crear el servidor («remove» + «add») con la red en marcha (la red lleva
    de la mano el servidor con el que arrancó; `lleva`). Con ese suelto vivo, la red ya no arranca.
  · «dhcpserver restart» solo va si su VBoxNetDHCP ESTÁ funcionando (rc=1 «Failed to restart the server» si no, también
    con la red en marcha tras un «dhcpserver stop»); si va, entra lo nuevo (dirección, máscara y reparto).
  · «dhcpserver start» arranca un VBoxNetDHCP también con la red parada (suelto); con uno ya funcionando, rc=1 «Failed
    to start the server». La app no lo manda nunca: las pruebas lo exigen.
  · «dhcpserver add» con la red en marcha no arranca ningún VBoxNetDHCP; «dhcpserver modify» cambia también la
    dirección y la máscara del servidor; «dhcpserver stop» siempre va bien y para solo el VBoxNetDHCP;
    «natnetwork modify --dhcp off» no quita el servidor ni para su proceso.
  · «natnetwork remove» de una red en marcha deja sus procesos vivos y huérfanos (`huerfanos`).
Las pruebas exigen que `procesos()` quede vacío al quitar y que `sueltos()` (los VBoxNetDHCP que «natnetwork stop» no
pararía) quede vacío siempre. `lineas_de_procesos(nombre)` contesta como `vbox._procesos` (y `escribir_proc` monta un
/proc fingido de verdad, en una carpeta); con `sin_proc = True`, «no se sabe». Lo que no se midió va marcado
«(supuesto)».

Se le pueden meter fallos: `fallo(("createmedium",), "VBoxManage: error: …")`, `mentira(("modifyvm", "--memory=4096"))`
(dice que sí y no cambia nada), `sin_contestar(("clonevm",))` (tiempo agotado), `no_se_apaga = True`, y
`bloquear(nombre)` (la máquina abierta en otra ventana de VirtualBox).

    falsa = VirtualBoxFalsa(carpeta).instalar(self)      # sustituye vbox._vbox y lo demás, y lo quita al acabar
    falsa.maquina("UbuntuSrv", memoria=2048)
"""
import copy
import ipaddress
import os
import random
import re
import uuid as _uuid
from types import SimpleNamespace
from unittest import mock

DESC = {"Ubuntu_64": "Ubuntu (64-bit)", "Ubuntu24_LTS_64": "Ubuntu 24.04 LTS (Noble Numbat) (64-bit)",
        "Debian_64": "Debian (64-bit)", "Windows11_64": "Windows 11 (64-bit)", "Windows10_64": "Windows 10 (64-bit)",
        "Windows2022_64": "Windows Server 2022 (64-bit)", "Other_64": "Other/Unknown (64-bit)"}
ARM = {"Windows11_arm64": "Windows 11 on ARM (64-bit)", "Ubuntu_arm64": "Ubuntu (ARM 64-bit)"}
_NICS = ("none", "null", "nat", "bridged", "intnet", "hostonly", "natnetwork")
_CLAVES_DHCP = {"server-ip": "ip", "netmask": "mascara", "lower-ip": "de", "upper-ip": "a"}


class _Modulo:
    """Un módulo (time, shutil, os) igual que el de verdad salvo lo que se le cambia, solo para quien lo usa así."""

    def __init__(self, real, **cambios):
        self._real = real
        self.__dict__.update(cambios)

    def __getattr__(self, nombre):
        return getattr(self._real, nombre)


def _mac():
    return "080027" + "".join(random.choice("0123456789ABCDEF") for _ in range(6))


class VirtualBoxFalsa:
    def __init__(self, carpeta, libre_gb=200.0, memoria_total=16384, memoria_libre=12000):
        self.carpeta = os.path.realpath(carpeta)          # la carpeta de máquinas («Default machine folder»)
        os.makedirs(self.carpeta, exist_ok=True)
        self.maquinas = {}                                # uuid → máquina (en el orden en que se registran)
        self.natnets = {}                                 # nombre → {"red", "dhcp", "activa", "lleva"} (activa: en marcha;
        #                                                   lleva: el número del servidor con el que arrancó, o None)
        self.dhcps = {}                                   # red → {"ip", "mascara", "de", "a", "activo"} (list dhcpservers)
        self._num_srv, self._siguiente = {}, 1            # red → número de su servidor (cambia al quitarlo y crearlo)
        self.vivos = {}                                   # red → {"ip", "mascara", "de", "a", "ligado"} del VBoxNetDHCP
        #                                                   funcionando (ligado: la red lo lleva de la mano)
        self.archivos = {}                                # red → {"ip", "mascara", "de", "a"} de su «<red>-Dhcpd.config»
        self.huerfanos = []                               # (proceso, red) que siguen vivos sin su red
        self.sin_proc = False                             # no se pueden mirar los procesos (sin /proc)
        self.hostonly = {}                                # vboxnetN → {"ip", "mascara", "dhcp"}
        self.medios = {}                                  # uuid → {"ruta", "mb"} (los discos que VirtualBox conoce)
        self.puentes = [{"nombre": "eth0", "activa": True, "wifi": False}, {"nombre": "wlan0", "activa": False, "wifi": True}]
        self.libre_gb, self.memoria_total, self.memoria_libre = libre_gb, memoria_total, memoria_libre
        self.llamadas = []                                # {"args", "tope", "avance"} de cada orden, en orden
        self.desconocidas = []
        self._fallos, self._mentiras, self._sin_contestar = [], [], []
        self.no_se_apaga = False                          # el botón de apagado (ACPI) y «shutdown» no hacen nada
        self.sin_red_nueva = False                        # «hostonlyif create» falla (sin permisos en el PC)
        # la ISO de las Guest Additions («Default Guest Additions ISO»): un archivo pequeño de verdad; "" = no hay
        self.additions_iso = os.path.join(os.path.dirname(self.carpeta), "virtualbox", "VBoxGuestAdditions.iso")
        os.makedirs(os.path.dirname(self.additions_iso), exist_ok=True)
        with open(self.additions_iso, "wb") as f:
            f.write(b"iso de mentira")

    # ---------------------------------------------------------------- montar el escenario

    def instalar(self, prueba):
        """Pone esta VirtualBox en vez de la de verdad durante la prueba `prueba` (y la quita al acabar). Al acabar,
        además, falla si alguien le mandó una orden que no entiende."""
        import vbox
        meminfo = os.path.join(self.carpeta, "..", "meminfo-falso")
        with open(meminfo, "w", encoding="utf-8") as f:
            f.write(f"MemTotal:       {self.memoria_total * 1024} kB\nMemAvailable:   {self.memoria_libre * 1024} kB\n")
        # (solo para vbox: cambiar time.sleep, shutil.disk_usage u os.cpu_count del módulo de verdad lo cambiaría para
        # todo el programa, y una espera de otro hilo de la prueba, la tarjeta de permiso por ejemplo, no esperaría)
        libre = lambda _p: SimpleNamespace(total=10 ** 12, used=0, free=int(self.libre_gb * 1024 ** 3))  # noqa: E731
        parches = [mock.patch.object(vbox, "_vbox", self), mock.patch.object(vbox, "MEMINFO", meminfo),
                   mock.patch.object(vbox, "shutil", _Modulo(vbox.shutil, disk_usage=libre)),
                   mock.patch.object(vbox, "time", _Modulo(vbox.time, sleep=lambda _s: None)),
                   mock.patch.object(vbox, "os", _Modulo(vbox.os, cpu_count=lambda: 8)),
                   mock.patch.object(vbox, "_procesos", self.lineas_de_procesos)]      # (nunca el /proc de verdad)
        try:
            import vm
            parches.append(mock.patch.object(vm, "default_interface", lambda: "eth0"))
            if hasattr(vm, "_processes"):
                parches.append(mock.patch.object(vm, "_processes", self.lineas_de_procesos))
        except ImportError:
            pass
        for p in parches:
            p.start()
            prueba.addCleanup(p.stop)
        prueba.addCleanup(lambda: prueba.assertEqual(self.desconocidas, [], "órdenes que la VirtualBox de mentira no entiende"))
        return self

    def maquina(self, nombre, estado="poweroff", ostype="Ubuntu_64", memoria=2048, cpus=1, vram=16, disco=True,
                dvd=True, additions=False, nics=None, raton="ps2mouse", usb=False, firmware="BIOS"):
        """Registra una máquina y devuelve su UUID. `nics` = {1: ("nat", ""), 2: ("intnet", "RedClase")…}."""
        u = str(_uuid.uuid4())
        carpeta = os.path.join(self.carpeta, nombre)
        os.makedirs(carpeta, exist_ok=True)
        cfg = os.path.join(carpeta, nombre + ".vbox")
        with open(cfg, "w", encoding="utf-8") as f:
            f.write("<VirtualBox/>")
        m = {"nombre": nombre, "uuid": u, "ostype": ostype, "estado": estado, "memoria": memoria, "cpus": cpus, "vram": vram,
             "firmware": firmware, "tpm": "none", "nvram": [], "secureboot": False,
             "boot": ["floppy", "dvd", "disk", "none"], "clipboard": "disabled", "dnd": "disabled", "raton": raton,
             "usb": {"usb": usb, "ehci": False, "xhci": False}, "cfg": cfg, "additions": additions,
             "nics": {n: {"tipo": "none", "red": "", "cable": True, "mac": _mac(), "promisc": "deny", "reglas": []}
                      for n in range(1, 9)},
             "ctls": [{"nombre": "SATA", "tipo": "IntelAhci", "puertos": 2, "max": 30}],
             "ranuras": {}, "carpetas": {}, "instantaneas": [], "actual": "", "bloqueada": False}
        for n, (tipo, red) in (nics or {1: ("nat", "")}).items():
            m["nics"][n].update(tipo=tipo, red=red)
        if disco:
            ruta = os.path.join(carpeta, nombre + ".vdi")
            m["ranuras"][("SATA", 0, 0)] = {"clase": "hdd", "medio": ruta, "uuid": self._disco(ruta, 10240)}
        if dvd:
            m["ranuras"][("SATA", 1, 0)] = {"clase": "dvd", "medio": "emptydrive", "uuid": ""}
        self.maquinas[u] = m
        return u

    def disco_suelto(self, nombre, carpeta=None):
        """Un disco registrado en VirtualBox que no está puesto en ninguna máquina. Devuelve su ruta."""
        ruta = os.path.join(carpeta or self.carpeta, nombre)
        os.makedirs(os.path.dirname(ruta), exist_ok=True)
        self._disco(ruta, 2048)
        return ruta

    def _disco(self, ruta, mb):
        with open(ruta, "wb") as f:
            f.write(b"\0" * 1024)
        u = str(_uuid.uuid4())
        self.medios[u] = {"ruta": ruta, "mb": mb}
        return u

    def natnet(self, nombre, red, dhcp=True, activa=False):
        """Una red NAT, sin servidor DHCP (como la deja «natnetwork add»: el servidor se pone con `servidor_dhcp`).
        `activa`: ya en marcha (como si se hubiera arrancado ya con su servidor, que hay que poner antes)."""
        self.natnets[nombre] = {"red": red, "dhcp": dhcp, "activa": False, "lleva": None}
        if activa:
            self.arrancar(nombre)

    def arrancar(self, nombre):
        """Lo que hace «natnetwork start» con una red parada (también para montar el escenario): su VBoxNetNAT y, si
        tiene DHCP, su VBoxNetDHCP, que lleva de la mano; si no tiene servidor, VirtualBox crea el de fábrica (medido)."""
        n = self.natnets[nombre]
        n["activa"], n["lleva"] = True, None
        if not n["dhcp"]:      # (sin DHCP en la red no arranca su servidor aunque lo tenga: supuesto)
            return
        if nombre not in self.dhcps:
            red = ipaddress.ip_network(n["red"])
            base, ultima = int(red.network_address), int(red.broadcast_address)
            ip, de, a = (str(ipaddress.ip_address(x)) for x in (base + 2, base + 3, ultima - 1))
            self.servidor_dhcp(nombre, ip, de, a, str(red.netmask))
        if self.dhcps[nombre]["activo"]:      # (con el servidor apagado no arranca su proceso: supuesto)
            n["lleva"] = self._num(nombre)
            self._lanzar_dhcp(nombre, ligado=True)

    def _num(self, red):
        """El número del servidor de `red` (uno puesto a mano en `dhcps` también tiene el suyo)."""
        if red not in self._num_srv:
            self._num_srv[red], self._siguiente = self._siguiente, self._siguiente + 1
        return self._num_srv[red]

    def _lanzar_dhcp(self, red, ligado):
        """Un VBoxNetDHCP de la red `red` funcionando con lo que tiene ahora su servidor (y su archivo, escrito)."""
        foto = {k: self.dhcps[red][k] for k in ("ip", "mascara", "de", "a")}
        self.vivos[red] = dict(foto, ligado=ligado)
        self.archivos[red] = foto

    def procesos(self):
        """Los procesos de red de VirtualBox que quedan vivos: [(«VBoxNetNAT» o «VBoxNetDHCP», red)]."""
        return ([("VBoxNetNAT", n) for n, v in self.natnets.items() if v["activa"]]
                + [("VBoxNetDHCP", r) for r in self.vivos] + list(self.huerfanos))

    def sueltos(self):
        """Los VBoxNetDHCP que «natnetwork stop» ya no pararía (y con los que su red no vuelve a arrancar): los que la red
        no lleva de la mano, los de una red parada y los huérfanos. Tiene que quedar vacío."""
        return ([("VBoxNetDHCP", r) for r, v in self.vivos.items()
                 if not v["ligado"] or not self.natnets.get(r, {}).get("activa")] + list(self.huerfanos))

    def reparto(self, red):
        """(de, a) que está repartiendo ahora el VBoxNetDHCP de `red`, o None si no está funcionando."""
        v = self.vivos.get(red)
        return (v["de"], v["a"]) if v else None

    def lineas_de_procesos(self, nombre):
        """Como `vbox._procesos`: [argumentos] de cada proceso llamado exactamente `nombre`, con la forma medida
        («…/VBoxNetNAT --network <red>» · «…/VBoxNetDHCP --comment <red> --config …/<red>-Dhcpd.config --log …»).
        None con `sin_proc` (no se sabe)."""
        if self.sin_proc:
            return None
        cfg = "/home/USUARIO/.config/VirtualBox"
        lineas = {"VBoxNetNAT": lambda r: ["/usr/lib/virtualbox/VBoxNetNAT", "--network", r],
                  "VBoxNetDHCP": lambda r: ["/usr/lib/virtualbox/VBoxNetDHCP", "--comment", r, "--config",
                                            f"{cfg}/{r}-Dhcpd.config", "--log", f"{cfg}/{r}-Dhcpd.log"]}
        return [lineas[p](r) for p, r in self.procesos() if p == nombre]

    def escribir_proc(self, carpeta):
        """Un /proc fingido en `carpeta` con estos procesos (un directorio por pid con «comm» y «cmdline», separado
        por ceros como el de verdad) y otros que lo parecen sin serlo: un programa cualquiera que lleva en su línea
        «VBoxNetNAT --network <red>» con cada red, y entradas que no son procesos. Sale también este mismo programa
        (como en el de verdad: si no sale, la app no se fía de lo que ve). Devuelve la carpeta."""
        os.makedirs(carpeta, exist_ok=True)
        pid = 4000
        todos = [(p, a) for p in ("VBoxNetNAT", "VBoxNetDHCP") for a in self.lineas_de_procesos(p) or []]
        todos += [("python3", ["python3", "mirar.py", "VBoxNetNAT", "--network", n]) for n in self.natnets]
        yo = os.getpid()
        os.makedirs(os.path.join(carpeta, str(yo)), exist_ok=True)
        with open(os.path.join(carpeta, str(yo), "comm"), "w", encoding="utf-8") as f:
            f.write("python3\n")
        with open(os.path.join(carpeta, str(yo), "cmdline"), "wb") as f:
            f.write(b"python3\0-m\0unittest\0")
        for comm, args in todos:
            pid += 1 + (pid + 1 == yo)
            os.makedirs(os.path.join(carpeta, str(pid)))
            with open(os.path.join(carpeta, str(pid), "comm"), "w", encoding="utf-8") as f:
                f.write(comm + "\n")
            with open(os.path.join(carpeta, str(pid), "cmdline"), "wb") as f:
                f.write(b"\0".join(x.encode() for x in args) + b"\0")
        os.makedirs(os.path.join(carpeta, "self"), exist_ok=True)
        os.makedirs(os.path.join(carpeta, str(pid + 1 + (pid + 1 == yo))), exist_ok=True)      # (uno que se ha ido)
        with open(os.path.join(carpeta, "meminfo"), "w", encoding="utf-8") as f:
            f.write("MemTotal: 1 kB\n")
        return carpeta

    def servidor_dhcp(self, red, ip, de, a, mascara="255.255.255.0", activo=True):
        """Un servidor DHCP de VirtualBox para la red `red` (exista o no esa red: así quedan los huérfanos). Es un
        servidor nuevo (con su número): una red en marcha no lleva de la mano el que se cree después."""
        self.dhcps[red] = {"ip": ip, "mascara": mascara, "de": de, "a": a, "activo": activo}
        self._num_srv[red], self._siguiente = self._siguiente, self._siguiente + 1

    def red_solo_anfitrion(self, nombre="vboxnet0", ip="192.168.56.1"):
        self.hostonly[nombre] = {"ip": ip, "mascara": "255.255.255.0", "dhcp": False}

    def por_nombre(self, nombre):
        return next(m for m in self.maquinas.values() if m["nombre"] == nombre)

    def bloquear(self, nombre):
        self.por_nombre(nombre)["bloqueada"] = True

    def fallo(self, patron, mensaje="VBoxManage: error: algo ha ido mal", veces=1, efecto=None):
        """La próxima orden que lleve todas las palabras de `patron` falla con `mensaje` (`veces` veces). `efecto`: lo
        que deja hecho al fallar (para fingir una orden que falla a medias)."""
        self._fallos.append([tuple(patron), mensaje, veces, efecto])

    def mentira(self, patron):
        """Las órdenes con todas las palabras de `patron` dicen que sí pero no cambian nada."""
        self._mentiras.append(tuple(patron))

    def sin_contestar(self, patron):
        self._sin_contestar.append(tuple(patron))

    # ---------------------------------------------------------------- lo que se le ha pedido

    def cambios(self):
        """Las órdenes que cambian algo (todas menos list, showvminfo e import --dry-run), como tuplas."""
        return [c["args"] for c in self.llamadas
                if c["args"][0] not in ("list", "showvminfo") and not (c["args"][0] == "import" and "--dry-run" in c["args"])]

    def ordenes(self, palabra):
        return [c for c in self.cambios() if c[0] == palabra]

    # ---------------------------------------------------------------- VBoxManage

    def __call__(self, args, timeout=30, avance=None):
        a = [str(x) for x in args]
        self.llamadas.append({"args": tuple(a), "tope": timeout, "avance": avance is not None})
        if "--delete-all" in a:
            return self._no_entiendo(a)
        for f in self._fallos:
            if f[2] > 0 and all(p in a for p in f[0]):
                f[2] -= 1
                if f[3]:
                    f[3]()
                return False, "", f[1]
        if any(all(p in a for p in pat) for pat in self._sin_contestar):
            import vbox
            return False, "", vbox.ERR_TIEMPO
        if any(all(p in a for p in pat) for pat in self._mentiras):
            return True, "", ""
        hacer = getattr(self, "_o_" + a[0], None) if a else None
        if not hacer:
            return self._no_entiendo(a)
        if avance:
            for p in (0, 10, 50, 100):
                avance(p)
        try:
            r = hacer(a)
        except _NoEntiendo:
            return self._no_entiendo(a)
        if r is None:
            return True, "", ""
        if isinstance(r, str):
            return True, r, ""
        return r

    def _no_entiendo(self, a):
        self.desconocidas.append(tuple(a))
        raise AssertionError(f"la VirtualBox de mentira no entiende: {a}")

    def _m(self, ref):
        for m in self.maquinas.values():
            if ref in (m["uuid"], m["nombre"]):
                return m
        return None

    @staticmethod
    def _no_esta(ref):
        return False, "", f"VBoxManage: error: Could not find a registered machine named '{ref}'"

    @staticmethod
    def _opciones(resto):
        """{opción: valor} de «--opcion=valor»; una opción sin «=» o un argumento suelto es que no se entiende."""
        out = {}
        for x in resto:
            k, sep, v = x.partition("=")
            if not x.startswith("--"):
                raise _NoEntiendo
            out[k[2:]] = v if sep else True
        return out

    @staticmethod
    def _opciones_dos_formas(resto, sueltas=()):
        """{opción: valor} de «--opcion=valor» y de «--opcion valor», que el de verdad entiende las dos (`sueltas`: las
        que no llevan valor). None si falta un valor (el de verdad da un error de forma)."""
        out, k = {}, 0
        while k < len(resto):
            x = resto[k]
            if not x.startswith("--"):
                raise _NoEntiendo
            nombre, sep, v = x[2:].partition("=")
            if sep:
                out[nombre] = v
            elif nombre in sueltas:
                out[nombre] = True
            elif k + 1 < len(resto):
                k += 1
                out[nombre] = resto[k]
            else:
                return None
            k += 1
        return out

    @staticmethod
    def _sintaxis(orden, motivo):
        """Un error de forma como lo da VBoxManage 7.2: la cabecera delante, luego el renglón «error:» y la ayuda."""
        return False, "", ("Oracle VirtualBox Command Line Management Interface Version 7.2.22\n"
                           "Copyright (C) 2005-2025 Oracle and/or its affiliates\n\n"
                           f"VBoxManage: error: {motivo}\nUsage:\n\nVBoxManage {orden} <opciones…>\n")

    def _encendida(self, m):
        return m["estado"] in ("running", "paused")

    @staticmethod
    def _bloqueo(m):
        return False, "", (f"VBoxManage: error: The machine '{m['nombre']}' is already locked for a session (or being "
                           "unlocked)\nVBoxManage: error: Details: code VBOX_E_INVALID_OBJECT_STATE")

    # ---- list
    def _o_list(self, a):
        que = a[1] if len(a) > 1 else ""
        if que == "vms":
            return "".join(f'"{m["nombre"]}" {{{m["uuid"]}}}\n' for m in self.maquinas.values())
        if que == "runningvms":
            return "".join(f'"{m["nombre"]}" {{{m["uuid"]}}}\n' for m in self.maquinas.values() if self._encendida(m))
        if que == "systemproperties":
            return (f"API version:                     7_2\nMinimum guest RAM size:          4 Megabytes\n"
                    f"Maximum video RAM size:          256 Megabytes\nDefault machine folder:          {self.carpeta}\n"
                    f"Default Guest Additions ISO:     {self.additions_iso}\n")
        if que == "ostypes":
            out = "Supported guest OS types:\n\n"
            for ident, desc in DESC.items():
                fam = "Windows (Microsoft Windows)" if ident.startswith("Windows") else "Linux / Ubuntu (Linux)"
                out += f"ID / Description: {ident} -- {desc}\nFamily:           {fam}\nArchitecture:     x86 (64-bit)\n\n"
            for ident, desc in ARM.items():
                out += f"ID / Description: {ident} -- {desc}\nFamily:           Other (Other)\nArchitecture:     ARMv8 (64-bit)\n\n"
            return out
        if que in ("natnets", "natnetworks"):
            return "".join(f"Name:         {n}\nNetwork:      {v['red']}\nGateway:      x\nDHCP Server:  "
                           f"{'Yes' if v['dhcp'] else 'No'}\nIPv6:         No\n\n" for n, v in self.natnets.items())
        if que == "dhcpservers":
            return "".join(f"NetworkName:    {n}\nDhcpd IP:       {v['ip']}\nLowerIPAddress: {v['de']}\n"
                           f"UpperIPAddress: {v['a']}\nNetworkMask:    {v['mascara']}\n"
                           f"Enabled:        {'Yes' if v['activo'] else 'No'}\nGlobal Configuration:\n"
                           "    minLeaseTime:     default\n    defaultLeaseTime: default\n    maxLeaseTime:     default\n"
                           f"    Forced options:   None\n    Suppressed opts.: None\n        1/legacy: {v['mascara']}\n"
                           "Groups:               None\nIndividual Configs:   None\n\n" for n, v in self.dhcps.items())
        if que == "hostonlyifs":
            return "".join(f"Name:            {n}\nDHCP:            {'Enabled' if v['dhcp'] else 'Disabled'}\n"
                           f"IPAddress:       {v['ip']}\nNetworkMask:     {v['mascara']}\nStatus:          Down\n\n"
                           for n, v in self.hostonly.items())
        if que == "intnets":
            redes = sorted({n["red"] for m in self.maquinas.values() for n in m["nics"].values() if n["tipo"] == "intnet"})
            return "".join(f"Name:        {r}\n" for r in redes)
        if que == "bridgedifs":
            return "".join(f"Name:            {p['nombre']}\nWireless:        {'Yes' if p['wifi'] else 'No'}\n"
                           f"Status:          {'Up' if p['activa'] else 'Down'}\n\n" for p in self.puentes)
        if que == "hdds":
            return "".join(f"UUID:           {u}\nParent UUID:    base\nState:          created\nType:           normal (base)\n"
                           f"Location:       {d['ruta']}\nStorage format: VDI\nCapacity:       {d['mb']} MBytes\n"
                           f"Encryption:     disabled\n\n" for u, d in self.medios.items())
        raise _NoEntiendo

    # ---- showvminfo
    def _o_showvminfo(self, a):
        m = self._m(a[1]) if len(a) > 1 else None
        if not m:
            return self._no_esta(a[1] if len(a) > 1 else "")
        if a[2:] == ["--machinereadable"]:
            return self._ficha(m)
        if a[2:]:
            raise _NoEntiendo
        return "".join(f"NIC {n}:                       MAC: {v['mac']}, Attachment: x, Cable connected: "
                       f"{'on' if v['cable'] else 'off'}, Type: 82540EM, Promisc Policy: {v['promisc']}, Bandwidth group: none\n"
                       if v["tipo"] != "none" else f"NIC {n}:                       disabled\n" for n, v in m["nics"].items())

    def _ficha(self, m):
        L = [f'name="{m["nombre"]}"', 'platformArchitecture="x86"', f'ostype="{DESC.get(m["ostype"], m["ostype"])}"',
             f'UUID="{m["uuid"]}"', f'CfgFile="{m["cfg"]}"', f'memory={m["memoria"]}', f'vram={m["vram"]}',
             f'firmware="{m["firmware"]}"', f'cpus={m["cpus"]}']
        L += [f'boot{k}="{m["boot"][k - 1]}"' for k in range(1, 5)]
        L += [f'VMState="{m["estado"]}"']
        for k, c in enumerate(m["ctls"]):
            L += [f'storagecontrollername{k}="{c["nombre"]}"', f'storagecontrollertype{k}="{c["tipo"]}"',
                  f'storagecontrollermaxportcount{k}="{c["max"]}"', f'storagecontrollerportcount{k}="{c["puertos"]}"',
                  f'storagecontrollerbootable{k}="on"']
            sitios = [(p, d) for p in range(2) for d in range(2)] if c["tipo"] in ("PIIX4", "PIIX3", "ICH6") else \
                [(p, 0) for p in range(c["puertos"])]
            for p, d in sitios:
                r = m["ranuras"].get((c["nombre"], p, d))
                if not r:
                    L.append(f'"{c["nombre"]}-{p}-{d}"="none"')
                    continue
                L.append(f'"{c["nombre"]}-{p}-{d}"="{r["medio"]}"')
                if r["clase"] == "dvd":
                    L.append(f'"{c["nombre"]}-IsEjected-{p}-{d}"="off"')
                if r["uuid"]:
                    L.append(f'"{c["nombre"]}-ImageUUID-{p}-{d}"="{r["uuid"]}"')
        for n, v in m["nics"].items():
            clave = {"natnetwork": "nat-network", "intnet": "intnet", "bridged": "bridgeadapter",
                     "hostonly": "hostonlyadapter"}.get(v["tipo"])
            if v["tipo"] == "none":
                L.append(f'nic{n}="none"')
                continue
            if clave:
                L.append(f'{clave}{n}="{v["red"]}"')
            L += [f'macaddress{n}="{v["mac"]}"', f'cableconnected{n}="{"on" if v["cable"] else "off"}"',
                  f'nic{n}="{v["tipo"]}"', f'nictype{n}="82540EM"']
            L += [f'Forwarding({k})="{r}"' for k, r in enumerate(v["reglas"])]
        L += [f'hidpointing="{m["raton"]}"', f'clipboard="{m["clipboard"]}"', f'draganddrop="{m["dnd"]}"']
        L += [f'{k}="{"on" if v else "off"}"' for k, v in m["usb"].items()]
        if m["firmware"] == "EFI":
            L.append(f'SecureBoot="{"on" if m["secureboot"] else "off"}"')
        k = 1
        for nombre, c in m["carpetas"].items():
            tipo = "Transient" if c["transitoria"] else "Machine"
            L += [f'SharedFolderName{tipo}Mapping{k}="{nombre}"', f'SharedFolderPath{tipo}Mapping{k}="{c["ruta"]}"']
            k += 1
        if m["additions"]:
            L += ['GuestAdditionsRunLevel=2', 'GuestAdditionsVersion="7.2.0 r170000"']
        for k, s in enumerate(m["instantaneas"]):
            sufijo = "" if k == 0 else f"-{k}"
            L += [f'SnapshotName{sufijo}="{s["nombre"]}"', f'SnapshotUUID{sufijo}="{s["uuid"]}"']
        actual = next((s for s in m["instantaneas"] if s["uuid"] == m["actual"]), None)
        if actual:
            L += [f'CurrentSnapshotName="{actual["nombre"]}"', f'CurrentSnapshotUUID="{actual["uuid"]}"']
        L.append('description="una descripción\nVMState="running"\nmemory=1"')      # texto libre: no debe confundir
        return "\n".join(L) + "\n"

    # ---- crear
    def _o_createvm(self, a):
        o = self._opciones(a[1:])
        if set(o) - {"name", "ostype", "platform-architecture", "register", "default"} or o.get("register") is not True:
            raise _NoEntiendo
        if o.get("platform-architecture") != "x86" or not o.get("name"):
            raise _NoEntiendo
        if any(m["nombre"] == o["name"] for m in self.maquinas.values()):
            return False, "", f"VBoxManage: error: Machine settings file '{o['name']}.vbox' already exists"
        u = self.maquina(o["name"], ostype=o.get("ostype", "Other_64"), memoria=1024, disco=False, dvd=False, nics={1: ("nat", "")})
        m = self.maquinas[u]
        if o.get("default") is True:      # lo que pone «--default»: controladora SATA con un lector de DVD vacío
            m["ranuras"][("SATA", 1, 0)] = {"clase": "dvd", "medio": "emptydrive", "uuid": ""}
            m["raton"] = "usbtablet"
            m["usb"]["xhci"] = True
            if o.get("ostype", "").startswith("Windows11"):
                m.update(memoria=4096, cpus=2)
        return f"Virtual machine '{o['name']}' is created and registered.\nUUID: {u}\nSettings file: '{m['cfg']}'\n"

    def _o_modifyvm(self, a):
        m = self._m(a[1])
        if not m:
            return self._no_esta(a[1])
        resto = a[2:]
        borrar = None
        if len(resto) == 2 and re.fullmatch(r"--nat-pf\d=delete", resto[0]):
            borrar = resto[1]
            resto = [resto[0]]
        o = self._opciones(resto)
        if m["bloqueada"] or self._encendida(m):
            return self._bloqueo(m)
        if m["estado"] == "saved":
            return False, "", "VBoxManage: error: The machine is in saved state (state is Saved)"
        cambios = []
        for k, v in o.items():
            n = re.search(r"(\d)$", k)
            n = int(n.group(1)) if n else 0
            base = k[:-1] if n else k
            if k in ("memory", "cpus", "vram") and str(v).isdigit():
                cambios.append(({"memory": "memoria", "cpus": "cpus", "vram": "vram"}[k], int(v)))
            elif base == "boot" and v in ("none", "floppy", "dvd", "disk", "net"):
                cambios.append(lambda v=v, n=n: m["boot"].__setitem__(n - 1, v))
            elif k == "clipboard-mode" and v in ("disabled", "hosttoguest", "guesttohost", "bidirectional"):
                cambios.append(("clipboard", v))
            elif k == "drag-and-drop" and v in ("disabled", "hosttoguest", "guesttohost", "bidirectional"):
                cambios.append(("dnd", v))
            elif k == "mouse" and v in ("ps2", "usb", "usbtablet"):
                cambios.append(("raton", {"ps2": "ps2mouse", "usb": "usbmouse"}.get(v, v)))
            elif k == "usb-ohci" and v == "on":
                cambios.append(lambda: m["usb"].__setitem__("usb", True))
            elif k == "firmware" and v in ("bios", "efi"):
                cambios.append(("firmware", v.upper()))
            elif k == "tpm-type" and v in ("none", "1.2", "2.0"):
                cambios.append(("tpm", v))
            elif base == "nic" and v in _NICS:
                cambios.append(lambda v=v, n=n: m["nics"][n].update(tipo=v, red="" if v in ("nat", "none") else m["nics"][n]["red"]))
            elif base in ("intnet", "bridge-adapter", "host-only-adapter", "nat-network") and v:
                cambios.append(lambda v=v, n=n: m["nics"][n].update(red=v))
            elif base == "cable-connected" and v in ("on", "off"):
                cambios.append(lambda v=v, n=n: m["nics"][n].update(cable=v == "on"))
            elif base == "mac-address" and (v == "auto" or re.fullmatch(r"[0-9A-F]{12}", str(v))):
                cambios.append(lambda v=v, n=n: m["nics"][n].update(mac=_mac() if v == "auto" else v))
            elif base == "nic-promisc" and v in ("deny", "allow-vms", "allow-all"):
                cambios.append(lambda v=v, n=n: m["nics"][n].update(promisc=v))
            elif base == "nat-pf" and borrar:
                if not any(r.split(",")[0] == borrar for r in m["nics"][n]["reglas"]):
                    return False, "", "VBoxManage: error: A NAT rule of this name does not exist"
                cambios.append(lambda n=n: m["nics"][n].update(reglas=[r for r in m["nics"][n]["reglas"]
                                                                        if r.split(",")[0] != borrar]))
            elif base == "nat-pf" and isinstance(v, str) and len(v.split(",")) == 6:
                if m["nics"][n]["tipo"] != "nat":
                    return False, "", "VBoxManage: error: The adapter is not in NAT mode"
                cambios.append(lambda v=v, n=n: m["nics"][n]["reglas"].append(v))
            else:
                raise _NoEntiendo
        for cambio in cambios:
            if callable(cambio):
                cambio()
            else:
                m[cambio[0]] = cambio[1]
        return None

    def _o_modifynvram(self, a):
        m = self._m(a[1])
        if not m:
            return self._no_esta(a[1])
        if a[2:] in (["inituefivarstore"], ["enrollmssignatures"], ["enrollorclpk"]):
            m["nvram"].append(a[2])
        elif a[2:] == ["secureboot", "--enable"]:
            m["secureboot"] = True
        else:
            raise _NoEntiendo
        return None

    def _o_storagectl(self, a):
        # (el de verdad cuenta los argumentos antes de leerlos: menos de 4 tras «storagectl», contando la máquina, es
        # «Too few parameters». Así «VM --name=SATA --portcount=2» falla y «VM --name SATA --portcount 2» va)
        if len(a) - 1 < 4:
            return self._sintaxis("storagectl", "Too few parameters")
        m = self._m(a[1])
        if not m:
            return self._no_esta(a[1])
        o = self._opciones_dos_formas(a[2:], sueltas=("remove",))
        if o is None or any(v == "" for v in o.values()):
            return self._sintaxis("storagectl", "Missing value")
        if m["bloqueada"] or self._encendida(m):
            return self._bloqueo(m)
        if "add" in o and set(o) <= {"name", "add", "controller", "portcount", "bootable"} and o["add"] in ("sata", "ide"):
            if any(c["nombre"] == o["name"] for c in m["ctls"]):
                return False, "", "VBoxManage: error: Storage controller named already exists"
            tipo = o.get("controller", "IntelAhci" if o["add"] == "sata" else "PIIX4")
            m["ctls"].append({"nombre": o["name"], "tipo": tipo, "max": 30 if o["add"] == "sata" else 2,
                              "puertos": int(o.get("portcount", 30 if o["add"] == "sata" else 2))})
        elif set(o) == {"name", "portcount"} and str(o["portcount"]).isdigit():
            c = next((c for c in m["ctls"] if c["nombre"] == o["name"]), None)
            if not c:
                return False, "", "VBoxManage: error: Could not find a storage controller named"
            n = int(o["portcount"])
            if not 1 <= n <= c["max"] or any(s[0] == c["nombre"] and s[1] >= n for s in m["ranuras"]):
                return False, "", "VBoxManage: error: Invalid port count (a port in use or out of range)"
            c["puertos"] = n
        else:
            raise _NoEntiendo
        return None

    def _o_createmedium(self, a):
        if a[1:2] != ["disk"]:
            raise _NoEntiendo
        o = self._opciones(a[2:])
        if set(o) != {"filename", "size", "format", "variant"} or o["format"] != "VDI" or o["variant"] != "Standard":
            raise _NoEntiendo
        if os.path.exists(o["filename"]):
            return False, "", "VBoxManage: error: Failed to create medium\nVERR_ALREADY_EXISTS"
        u = self._disco(o["filename"], int(o["size"]))
        return f"0%...10%...20%...100%\nMedium created. UUID: {u}\n"

    def _o_storageattach(self, a):
        m = self._m(a[1])
        if not m:
            return self._no_esta(a[1])
        o = self._opciones(a[2:])
        if set(o) - {"storagectl", "port", "device", "type", "medium"} or "medium" not in o:
            raise _NoEntiendo
        c = next((c for c in m["ctls"] if c["nombre"] == o["storagectl"]), None)
        if not c:
            return False, "", f"VBoxManage: error: Could not find a controller named '{o['storagectl']}'"
        sitio = (c["nombre"], int(o["port"]), int(o["device"]))
        actual = m["ranuras"].get(sitio)
        medio = o["medium"]
        if self._encendida(m) and not (actual and actual["clase"] == "dvd" and o.get("type") == "dvddrive"):
            return self._bloqueo(m)      # en marcha solo se cambia el disco del lector que ya hay
        if m["bloqueada"]:
            return self._bloqueo(m)
        if medio == "none":
            m["ranuras"].pop(sitio, None)
            return None
        if o.get("type") == "dvddrive":
            if medio == "additions":
                # (el de verdad: si en ese puerto no hay ya un lector, toma «additions» por un archivo de la carpeta
                # actual; con lector, pone su ISO. Sin ISO en el PC el mensaje no se ha visto: este es inventado)
                if not (actual and actual["clase"] == "dvd"):
                    ruta = os.path.join(os.getcwd(), "additions")
                    return False, "", f"VBoxManage: error: Could not find file for the medium '{ruta}' (VERR_FILE_NOT_FOUND)"
                if not self.additions_iso or not os.path.isfile(self.additions_iso):
                    return False, "", "VBoxManage: error: Could not find the Guest Additions ISO (VERR_FILE_NOT_FOUND)"
                medio = self.additions_iso
            elif medio != "emptydrive" and not os.path.isfile(medio):
                return False, "", f"VBoxManage: error: Could not find file for the medium '{medio}' (VERR_FILE_NOT_FOUND)"
            m["ranuras"][sitio] = {"clase": "dvd", "medio": medio, "uuid": ""}
            return None
        if o.get("type") == "hdd":
            disco = next((u for u, d in self.medios.items() if d["ruta"] == medio or u == medio), None)
            if not disco:
                return False, "", f"VBoxManage: error: Could not find file for the medium '{medio}'"
            m["ranuras"][sitio] = {"clase": "hdd", "medio": self.medios[disco]["ruta"], "uuid": disco}
            return None
        raise _NoEntiendo

    def _o_closemedium(self, a):
        if a[1:2] != ["disk"] or a[3:] not in ([], ["--delete"]):
            raise _NoEntiendo
        u = next((u for u, d in self.medios.items() if a[2] in (u, d["ruta"])), None)
        if not u:
            return False, "", "VBoxManage: error: Could not find file for the medium"
        if any(r["uuid"] == u for m in self.maquinas.values() for r in m["ranuras"].values()):
            return False, "", "VBoxManage: error: Cannot close medium because it is still attached to 1 virtual machines"
        ruta = self.medios.pop(u)["ruta"]
        if "--delete" in a and os.path.exists(ruta):
            os.remove(ruta)
        return None

    def _o_sharedfolder(self, a):
        accion, m = a[1], self._m(a[2])
        if not m:
            return self._no_esta(a[2])
        o = self._opciones(a[3:])
        if accion == "add" and set(o) <= {"name", "hostpath", "readonly", "automount", "transient"} and "hostpath" in o:
            if self._encendida(m) != bool(o.get("transient")):
                return self._bloqueo(m) if self._encendida(m) else (False, "", "VBoxManage: error: Machine is not running")
            m["carpetas"][o["name"]] = {"ruta": o["hostpath"], "solo_lectura": bool(o.get("readonly")),
                                        "transitoria": bool(o.get("transient"))}
            return None
        if accion == "remove" and set(o) <= {"name", "transient"}:
            if o["name"] not in m["carpetas"]:
                return False, "", "VBoxManage: error: Could not find a shared folder named"
            del m["carpetas"][o["name"]]
            return None
        raise _NoEntiendo

    # ---- instantáneas, clonar, exportar, importar, borrar
    def _estado_copiable(self, m):
        return copy.deepcopy({k: m[k] for k in ("memoria", "cpus", "vram", "boot", "clipboard", "dnd", "raton", "nics",
                                                 "ranuras", "carpetas", "firmware")})

    def _o_snapshot(self, a):
        m = self._m(a[1])
        if not m:
            return self._no_esta(a[1])
        accion = a[2] if len(a) > 2 else ""
        if accion == "take" and len(a) >= 4:
            o = self._opciones(a[4:])
            if set(o) - {"description", "live"} or (self._encendida(m) and not o.get("live")):
                raise _NoEntiendo
            s = {"nombre": a[3], "uuid": str(_uuid.uuid4()), "copia": self._estado_copiable(m)}
            m["instantaneas"].append(s)
            m["actual"] = s["uuid"]
            return f"0%...10%...100%\nSnapshot taken. UUID: {s['uuid']}\n"
        s = next((s for s in m["instantaneas"] if a[3:4] and a[3] in (s["uuid"], s["nombre"])), None) if len(a) == 4 else None
        if accion in ("restore", "delete") and len(a) == 4:
            if not s:
                return False, "", "VBoxManage: error: Could not find a snapshot named"
            if self._encendida(m):
                return self._bloqueo(m)
            if accion == "restore":
                m.update(copy.deepcopy(s["copia"]))
                m["actual"] = s["uuid"]
            else:
                m["instantaneas"].remove(s)
                if m["actual"] == s["uuid"]:
                    m["actual"] = m["instantaneas"][-1]["uuid"] if m["instantaneas"] else ""
            return "0%...100%\n"
        raise _NoEntiendo

    def _o_clonevm(self, a):
        m = self._m(a[1])
        if not m:
            return self._no_esta(a[1])
        o = self._opciones(a[2:])
        if set(o) - {"name", "register", "mode", "options", "snapshot"} or o.get("mode") != "machine" or o.get("register") is not True:
            raise _NoEntiendo
        if ("options" in o) != ("snapshot" in o) or o.get("options", "Link") != "Link":
            raise _NoEntiendo
        if self._encendida(m):
            return self._bloqueo(m)
        if any(x["nombre"] == o["name"] for x in self.maquinas.values()):
            return False, "", "VBoxManage: error: Machine settings file already exists"
        u = self.maquina(o["name"], ostype=m["ostype"], memoria=m["memoria"], cpus=m["cpus"], disco=False, dvd=False)
        nueva = self.maquinas[u]
        nueva.update({k: copy.deepcopy(m[k]) for k in ("vram", "boot", "clipboard", "dnd", "raton", "nics", "ctls", "firmware")})
        for n in nueva["nics"].values():
            n["mac"] = _mac()
        for sitio, r in m["ranuras"].items():
            r = dict(r)
            if r["clase"] == "hdd":
                ruta = os.path.join(os.path.dirname(nueva["cfg"]), o["name"] + os.path.basename(r["medio"])[len(m["nombre"]):])
                r.update(medio=ruta, uuid=self._disco(ruta, self.medios.get(r["uuid"], {}).get("mb", 1)))
            nueva["ranuras"][sitio] = r
        return "0%...10%...100%\nMachine has been successfully cloned as \"" + o["name"] + "\"\n"

    def _o_export(self, a):
        m = self._m(a[1])
        if not m:
            return self._no_esta(a[1])
        o = self._opciones(a[2:])
        if set(o) != {"output", "ovf20", "manifest"}:
            raise _NoEntiendo
        if not os.path.isdir(os.path.dirname(o["output"])):
            return False, "", "VBoxManage: error: Appliance write failed (VERR_PATH_NOT_FOUND)"
        with open(o["output"], "wb") as f:
            f.write(b"ova de mentira")
        return "0%...10%...100%\nSuccessfully exported 1 machine(s).\n"

    def _o_import(self, a):
        archivo = a[1]
        if not os.path.isfile(archivo):
            return False, "", f"VBoxManage: error: Appliance read failed\nVBoxManage: error: File '{archivo}' not found"
        sugerido = os.path.splitext(os.path.basename(archivo))[0]
        if a[2:] == ["--dry-run"]:
            return (f"Interpreting {archivo}...\nOK.\nDisks:\n  vmdisk1\nVirtual system 0:\n"
                    f' 0: Suggested OS type: "Ubuntu_64"\n 1: Suggested VM name "{sugerido}"\n'
                    f" 4: Guest memory: 1024 MB\n 5: Number of CPUs: 1\n"
                    f" 9: Hard disk image: source image=x-disk001.vmdk, target path={self.carpeta}/x.vdi, controller=7;channel=0\n")
        o = self._opciones(a[2:])
        if set(o) != {"vsys", "vmname", "basefolder"} or o["vsys"] != "0" or os.path.realpath(o["basefolder"]) != self.carpeta:
            raise _NoEntiendo
        if any(x["nombre"] == o["vmname"] for x in self.maquinas.values()):
            return False, "", "VBoxManage: error: Machine settings file already exists"
        self.maquina(o["vmname"], memoria=1024)
        return "0%...10%...100%\nSuccessfully imported the appliance.\n"

    def _o_unregistervm(self, a):
        m = self._m(a[1])
        if not m:
            return self._no_esta(a[1])
        if a[2:] not in ([], ["--delete"]):
            raise _NoEntiendo
        if self._encendida(m) or m["bloqueada"]:
            return self._bloqueo(m)
        del self.maquinas[m["uuid"]]
        if "--delete" in a:
            for r in m["ranuras"].values():
                if r["clase"] == "hdd" and r["uuid"] in self.medios:
                    ruta = self.medios.pop(r["uuid"])["ruta"]
                    if os.path.exists(ruta):
                        os.remove(ruta)
            if os.path.exists(m["cfg"]):
                os.remove(m["cfg"])
            carpeta = os.path.dirname(m["cfg"])
            if os.path.isdir(carpeta) and not os.listdir(carpeta):
                os.rmdir(carpeta)
        return None

    # ---- encender, apagar y en marcha
    def _o_startvm(self, a):
        m = self._m(a[1])
        if not m:
            return self._no_esta(a[1])
        if a[2:] != ["--type=gui"]:
            raise _NoEntiendo
        if self._encendida(m):
            return False, "", "VBoxManage: error: The machine is already running"
        m["estado"] = "running"
        return f"Waiting for VM \"{m['nombre']}\" to power on...\nVM \"{m['nombre']}\" has been successfully started.\n"

    def _o_discardstate(self, a):
        m = self._m(a[1])
        if not m:
            return self._no_esta(a[1])
        if len(a) != 2:
            raise _NoEntiendo
        if m["estado"] != "saved":
            return False, "", "VBoxManage: error: Machine is not in saved state"
        m["estado"] = "poweroff"
        return None

    def _o_controlvm(self, a):
        m = self._m(a[1])
        if not m:
            return self._no_esta(a[1])
        resto = a[2:]
        if not resto:
            raise _NoEntiendo
        if m["estado"] not in ("running", "paused", "gurumeditation"):
            return False, "", f"VBoxManage: error: Machine '{m['nombre']}' is not currently running"
        orden, n = resto[0], re.search(r"(\d)$", resto[0])
        n = int(n.group(1)) if n else 0
        if orden == "acpipowerbutton" and len(resto) == 1:
            if not self.no_se_apaga and m["estado"] == "running":
                m["estado"] = "poweroff"
        elif orden == "shutdown" and len(resto) == 1:
            if not m["additions"]:
                return False, "", "VBoxManage: error: Guest Additions are not installed"
            if not self.no_se_apaga:
                m["estado"] = "poweroff"
        elif orden == "savestate" and len(resto) == 1:
            m["estado"] = "saved"
        elif orden == "poweroff" and len(resto) == 1:
            m["estado"] = "poweroff"
        elif orden == "reset" and len(resto) == 1:
            m["reinicios"] = m.get("reinicios", 0) + 1
        elif orden == "resume" and len(resto) == 1:
            m["estado"] = "running"
        elif re.fullmatch(r"nic\d", orden) and resto[1:2] and resto[1] in _NICS:
            m["nics"][n].update(tipo=resto[1], red=resto[2] if len(resto) > 2 else "")
        elif re.fullmatch(r"setlinkstate\d", orden) and resto[1:] in (["on"], ["off"]):
            m["nics"][n]["cable"] = resto[1] == "on"
        elif re.fullmatch(r"nicpromisc\d", orden) and resto[1:2] and resto[1] in ("deny", "allow-vms", "allow-all"):
            m["nics"][n]["promisc"] = resto[1]
        elif re.fullmatch(r"natpf\d", orden) and len(resto) == 2 and len(resto[1].split(",")) == 6:
            m["nics"][n]["reglas"].append(resto[1])
        elif re.fullmatch(r"natpf\ddelete", orden) and len(resto) == 2:
            n = int(orden[5])
            m["nics"][n]["reglas"] = [r for r in m["nics"][n]["reglas"] if r.split(",")[0] != resto[1]]
        elif orden == "clipboard" and resto[1:2] == ["mode"] and len(resto) == 3:
            m["clipboard"] = resto[2]
        elif orden == "draganddrop" and len(resto) == 2:
            m["dnd"] = resto[1]
        else:
            raise _NoEntiendo
        return None

    # ---- redes del anfitrión
    def _o_natnetwork(self, a):
        # (el de verdad: con un solo argumento tras la acción, «Not enough parameters»; así «remove --netname=N» falla
        # y «remove --netname N» va. «add» y «modify» con «=» llevan más de uno y van)
        accion = a[1] if len(a) > 1 else ""
        if len(a) - 2 <= 1:
            return self._sintaxis("natnetwork", "Not enough parameters")
        o = self._opciones_dos_formas(a[2:], sueltas=("enable", "disable"))
        if o is None:
            return self._sintaxis("natnetwork", "Missing value")
        nombre = o.get("netname")
        if accion == "add" and set(o) == {"netname", "network", "enable", "dhcp"} and o["dhcp"] in ("on", "off"):
            if nombre in self.natnets:
                return False, "", "VBoxManage: error: NATNetwork server already exists"
            self.natnet(nombre, o["network"], dhcp=o["dhcp"] == "on")
        elif accion == "modify" and set(o) == {"netname", "dhcp"} and o["dhcp"] in ("on", "off") and nombre in self.natnets:
            # (con «off» el servidor y su proceso siguen: medido; con «on» en una red en marcha no arranca ningún
            # VBoxNetDHCP: medido sin servidor, y supuesto con él)
            self.natnets[nombre]["dhcp"] = o["dhcp"] == "on"
        elif accion == "remove" and set(o) == {"netname"}:
            if nombre not in self.natnets:
                return False, "", f"VBoxManage: error: Failed to find the NAT network '{nombre}'"
            if self.natnets[nombre]["activa"]:      # en marcha: sus procesos se quedan vivos y huérfanos (medido)
                self.huerfanos.append(("VBoxNetNAT", nombre))
                if self.vivos.pop(nombre, None):      # (el que no lleva de la mano, igual: supuesto)
                    self.huerfanos.append(("VBoxNetDHCP", nombre))
            del self.natnets[nombre]          # (su servidor DHCP se queda: lo vio la prueba real)
        elif accion == "start" and set(o) == {"netname"}:
            if nombre not in self.natnets:
                return False, "", f"VBoxManage: error: Failed to find the NAT network '{nombre}'"
            # con un VBoxNetDHCP de esa red ya funcionando (la red en marcha, o uno suelto con ella parada): rc=2 y no
            # arranca el VBoxNetNAT (medido); el que ya estaba deja de ir de la mano de la red (medido: un «stop»
            # después no lo para). En marcha sin VBoxNetDHCP: lo mismo (supuesto)
            if nombre in self.vivos or self.natnets[nombre]["activa"]:
                if nombre in self.vivos:
                    self.vivos[nombre]["ligado"] = False
                return False, "", "VBoxManage: error: Cannot start DHCP server because it is already running (pid 4242)"
            self.arrancar(nombre)
        elif accion == "stop" and set(o) == {"netname"}:
            if nombre not in self.natnets:      # (lo que dijo tras quitar la red: medido)
                return False, "", "VBoxManage: error: NATNetwork server does not exist"
            self.natnets[nombre].update(activa=False, lleva=None)      # (rc=0 también si estaba parada: medido)
            # (y para los que quedaron de una red quitada con el mismo nombre: medido)
            self.huerfanos = [h for h in self.huerfanos if h[1] != nombre]
            if self.vivos.get(nombre, {}).get("ligado"):      # el que no lleva de la mano sigue vivo (medido)
                del self.vivos[nombre]
        else:
            raise _NoEntiendo
        return None

    def _o_dhcpserver(self, a):
        # (las dos formas valen en el de verdad: «--network=N» y «--network N»)
        accion = a[1] if len(a) > 1 else ""
        o = self._opciones_dos_formas(a[2:], sueltas=("enable", "disable"))
        if o is None:
            return self._sintaxis("dhcpserver", "Missing value")
        if "netname" in o and "network" not in o:      # («--netname» es otro nombre de «--network»)
            o["network"] = o.pop("netname")
        if ("network" in o) == ("interface" in o):
            raise _NoEntiendo
        # el servidor de una red solo anfitrión se llama «HostInterfaceNetworking-vboxnetN»
        red = o.get("network") or f"HostInterfaceNetworking-{o['interface']}"
        hay = self.dhcps.get(red)
        valores = {k: o[k] for k in ("server-ip", "netmask", "lower-ip", "upper-ip") if k in o}
        if not set(o) <= {"network", "interface", "server-ip", "netmask", "lower-ip", "upper-ip", "enable", "disable"} \
                or ("enable" in o and "disable" in o):
            raise _NoEntiendo
        if accion == "add":
            if len(valores) != 4:
                raise _NoEntiendo
            if "interface" in o and o["interface"] not in self.hostonly:
                raise _NoEntiendo
            if hay:      # (el texto del de verdad, medido; rc=2)
                return False, "", "VBoxManage: error: DHCP server already exists"
            self.servidor_dhcp(red, valores["server-ip"], valores["lower-ip"], valores["upper-ip"], valores["netmask"],
                               activo="enable" in o)
            if "interface" in o:
                self.hostonly[o["interface"]]["dhcp"] = "enable" in o
        elif accion == "modify":
            if not hay:
                return False, "", "VBoxManage: error: DHCP server does not exist"
            hay.update({_CLAVES_DHCP[k]: v for k, v in valores.items()})      # (el proceso en marcha sigue con el viejo)
            if "enable" in o or "disable" in o:
                hay["activo"] = "enable" in o
        elif accion == "restart" and set(o) == {"network"}:
            if not hay:      # (supuesto: como «modify»)
                return False, "", "VBoxManage: error: DHCP server does not exist"
            # solo va si su VBoxNetDHCP está funcionando: si no (la red parada, o en marcha tras un «dhcpserver stop» o
            # tras crear el servidor), rc=1 (medido)
            if red not in self.vivos:
                return False, "", "VBoxManage: error: Failed to restart the server"
            if hay["activo"]:      # entra lo nuevo: dirección, máscara y reparto (medido)
                self._lanzar_dhcp(red, ligado=self.vivos[red]["ligado"])
            else:      # (apagado: no vuelve a arrancar; supuesto)
                del self.vivos[red]
        elif accion == "start" and set(o) == {"network"}:
            if not hay:      # (supuesto: como «modify»)
                return False, "", "VBoxManage: error: DHCP server does not exist"
            if red in self.vivos:      # (ya funcionando: rc=1, medido)
                return False, "", "VBoxManage: error: Failed to start the server"
            # arranca también con la red parada (suelto: medido); la red solo lo lleva de la mano si está en marcha y es
            # el servidor con el que arrancó (tras «remove» + «add», no: medido)
            n = self.natnets.get(red, {})
            self._lanzar_dhcp(red, ligado=bool(n.get("activa")) and n.get("lleva") == self._num(red))
        elif accion == "stop" and set(o) == {"network"}:
            if not hay:      # (supuesto: como «remove»)
                return False, "", f"VBoxManage: error: Failed to find DHCP server for network '{red}'"
            self.vivos.pop(red, None)      # (rc=0 esté o no en marcha; para solo el VBoxNetDHCP: medido)
        elif accion == "remove" and set(o) in ({"network"}, {"interface"}):
            if not hay:
                return False, "", f"VBoxManage: error: Failed to find DHCP server for network '{red}'"
            if self.vivos.pop(red, None):      # (funcionando, su proceso se quedaría suelto: supuesto; la app lo para antes)
                self.huerfanos.append(("VBoxNetDHCP", red))
            del self.dhcps[red]
            self._num_srv.pop(red, None)
        else:
            raise _NoEntiendo
        return None

    def _o_hostonlyif(self, a):
        accion = a[1] if len(a) > 1 else ""
        if accion == "create" and len(a) == 2:
            if self.sin_red_nueva:
                return False, "", "VBoxManage: error: Failed to create the host-only adapter"
            k = 0
            while f"vboxnet{k}" in self.hostonly:
                k += 1
            self.hostonly[f"vboxnet{k}"] = {"ip": "", "mascara": "", "dhcp": False}
            return f"0%...100%\nInterface 'vboxnet{k}' was successfully created\n"
        if accion == "ipconfig" and len(a) == 5 and a[2] in self.hostonly:
            o = self._opciones(a[3:])
            if set(o) != {"ip", "netmask"}:
                raise _NoEntiendo
            self.hostonly[a[2]].update(ip=o["ip"], mascara=o["netmask"])
            return None
        if accion == "remove" and len(a) == 3:
            if a[2] not in self.hostonly:
                return False, "", "VBoxManage: error: Could not find interface"
            del self.hostonly[a[2]]
            self.dhcps.pop(f"HostInterfaceNetworking-{a[2]}", None)      # (supuesto: no se ha medido en el de verdad)
            self._num_srv.pop(f"HostInterfaceNetworking-{a[2]}", None)
            return None
        raise _NoEntiendo


class _NoEntiendo(Exception):
    pass
