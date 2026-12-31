"""Pruebas de `vm.py`: lo que saca de una pantalla ya leída (textos, contraseñas, bloqueo), la red de VirtualBox (NAT y
puente) y la conexión con una máquina (teclado, ratón, despertar), con una VirtualBox de mentira.

    .venv/bin/python -m unittest tests_vm -v
"""
import testkit  # noqa: F401
import io
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from PIL import Image, ImageDraw, ImageFont

import dsl
import fleet
import ocr
import server
import term
import vm
from testkit import box


class Pantalla(unittest.TestCase):
    def test_buscar_texto(self):
        items = [box("Siguiénte", 0, 0, 90), box("Canceiar", 0, 20, 80), box("Nombre de usuario:", 100, 50, 180)]
        self.assertIsNotNone(ocr.find(items, "Next|Siguiente"))      # (lo que hacía vm.find_text lo hace ahora ocr.find)
        self.assertIsNotNone(ocr.find(items, "Cancelar"))          # una letra mal leída
        self.assertIsNone(ocr.find(items, "Aceptar"))
        hit = ocr.find(items, "Nombre de usuario")
        self.assertEqual((hit["left"], hit["right"]), (100.0, 280.0))

    def test_contrasena(self):
        self.assertTrue(vm.asks_password([box("[sudo] contraseña para anna:", 10, 120, 300)], 800))
        self.assertFalse(vm.asks_password([box("[sudo] contraseña para anna:", 10, 120, 300),
                                           box("anna@pc:~$ ls", 10, 140, 300)], 800))

    def test_bloqueo(self):
        self.assertTrue(vm.is_locked([box("Ubuntu-Client-Anna", 500, 460), box("Contraseña", 510, 525)]))
        self.assertTrue(vm.is_locked([box("16 de dic 22:20", 560, 4), box("Ubuntu-Client-Anna", 560, 390),
                                      box("iNo esta en la lista?", 580, 470), box("Ubuntu", 600, 740)]))      # lista de usuarios
        self.assertTrue(vm.is_locked([box("11:47", 100, 900, 300, 134), box("miércoles, 16 de diciembre", 100, 1050, 600, 64)]))
        self.assertTrue(vm.is_locked([box("Anna", 900, 700), box("Contrasenia", 900, 760)] +
                                     [box(f"Usuari{n}", 30, 900 + 30 * n) for n in range(20)]))
        self.assertFalse(vm.is_locked([box("Papelera", 10, 10), box("11:47", 2450, 1444, 40, 14), box("16/12/2026", 2437, 1459, 70, 14)]))
        self.assertFalse(vm.is_locked([box("anna@pc:~$ passwd", 10, 10), box("Contraseña:", 10, 30)] +
                                      [box(f"linea {n}", 10, 50 + 20 * n) for n in range(12)]))

    def test_terminal(self):      # (lo que hacían vm.prompt_back y vm.error_counts lo hacen ahora term.waiting y term.errors_in)
        self.assertEqual(term.waiting([{"text": "hola"}, {"text": "anna@pc:~$"}]), "prompt")
        self.assertEqual(term.waiting([{"text": "C:\\Users\\anna>"}]), "prompt")
        self.assertIsNone(term.waiting([{"text": "anna@pc:~$ sleep 5"}, {"text": "Leyendo lista de paquetes"}]))
        self.assertIn("permiso denegado", term.errors_in("cat: x: Permiso denegado"))
        self.assertTrue(term.errors_in("+ FullyQualifiedErrorId : CommandNotFoundException"))


class VBoxRedes:
    """Las redes NAT y los servidores DHCP de una VirtualBox de mentira, como los midieron la segunda, la tercera y la
    cuarta prueba real (7.2.22): «natnetwork add --dhcp on» NO crea servidor DHCP; «dhcpserver modify» sin servidor
    falla («DHCP server does not exist») y con él cambia también la dirección y la máscara; «dhcpserver add» lo crea (y
    falla si ya hay uno: «DHCP server already exists») sin arrancar nada; «natnetwork remove» deja el servidor;
    «dhcpserver remove» sin servidor falla («Failed to find DHCP server for network 'N'»).
    Las redes pueden estar en marcha (`live`: el VBoxNetDHCP funcionando, con lo que tenía su servidor al arrancarlo, y
    si la red lo lleva de la mano; `files`: su «<red>-Dhcpd.config»):
      · «natnetwork start» de una red con DHCP y sin servidor crea el de fábrica (en la .2, de la .3 a la penúltima);
        con un VBoxNetDHCP de esa red ya funcionando (la red en marcha, o uno suelto) falla con rc=2 («Cannot start DHCP
        server because it is already running») y no arranca el VBoxNetNAT; el que estaba deja de ir de la mano.
      · «natnetwork stop» va bien esté o no en marcha y para el VBoxNetNAT, el VBoxNetDHCP que lleva de la mano y los
        huérfanos de una red quitada con ese nombre; el que no lleva de la mano sigue vivo (el de «dhcpserver start» con
        la red parada, o tras quitar y crear el servidor con ella en marcha).
      · «dhcpserver restart» solo va con su VBoxNetDHCP funcionando («Failed to restart the server» si no, también con la
        red en marcha); «dhcpserver start» lo arranca también con la red parada (suelto) y repetido falla («Failed to
        start the server»); «dhcpserver stop» para solo el VBoxNetDHCP.
      · «natnetwork remove» de una red en marcha deja sus procesos huérfanos (`orphans`), como «dhcpserver remove» de un
        servidor funcionando (este, supuesto).
    `cmdlines(comm)` contesta como `vm._processes` («…/VBoxNetNAT --network <red>»); con `no_proc`, «no se sabe».
    `dhcpserver` entiende «--opción=valor» y «--opción valor». Todo lo que se le manda queda en `calls`.
    `fail[(orden…)] = "mensaje"` hace fallar la próxima que empiece así; `lie` = órdenes que dicen que sí y no cambian
    nada. Una orden que no entiende hace fallar la prueba (también «list runningvms»: para el reparto ya no se mira
    quién usa la red)."""

    def __init__(self, info='nic1="nat"\nVMState="running"\n'):
        self.nets, self.dhcps, self.calls, self.fail, self.lie, self.info = {}, {}, [], {}, set(), info
        self.live, self.files, self.orphans = {}, {}, []      # red → VBoxNetDHCP funcionando · su archivo · sueltos
        self.ids, self.next_id, self.no_proc = {}, 1, False   # red → número de su servidor (cambia al quitarlo y crearlo)

    def net(self, name, network, dhcp=True, running=False):
        self.nets[name] = {"network": network, "dhcp": dhcp, "running": False, "holds": None}
        if running:
            self.start(name)

    def server(self, name, ip, lower, upper, mask="255.255.255.0", enabled=True):
        """Un servidor nuevo (con su número): una red en marcha no lleva de la mano el que se cree después."""
        self.dhcps[name] = {"ip": ip, "mask": mask, "lower": lower, "upper": upper, "enabled": enabled}
        self.ids[name], self.next_id = self.next_id, self.next_id + 1

    def _id(self, name):
        if name not in self.ids:
            self.ids[name], self.next_id = self.next_id, self.next_id + 1
        return self.ids[name]

    def _launch(self, name, tied):
        shot = {k: self.dhcps[name][k] for k in ("ip", "mask", "lower", "upper")}
        self.live[name], self.files[name] = dict(shot, tied=tied), shot

    def start(self, name):
        """Lo que hace «natnetwork start» con una red parada: si tiene DHCP y no hay servidor, el de fábrica; su
        VBoxNetDHCP va de la mano de la red."""
        import ipaddress
        n = self.nets[name]
        n["running"], n["holds"] = True, None
        if n["dhcp"]:
            if name not in self.dhcps:
                net = ipaddress.ip_network(n["network"])
                b, last = int(net.network_address), int(net.broadcast_address)
                self.server(name, *(str(ipaddress.ip_address(x)) for x in (b + 2, b + 3, last - 1)), mask=str(net.netmask))
            if self.dhcps[name]["enabled"]:
                n["holds"] = self._id(name)
                self._launch(name, tied=True)

    def range_live(self, name):
        v = self.live.get(name)
        return (v["lower"], v["upper"]) if v else None

    def processes(self):
        return ([("VBoxNetNAT", n) for n, v in self.nets.items() if v["running"]]
                + [("VBoxNetDHCP", n) for n in self.live] + list(self.orphans))

    def loose(self):
        """Los VBoxNetDHCP que «natnetwork stop» ya no pararía: tiene que quedar vacío."""
        return ([("VBoxNetDHCP", n) for n, v in self.live.items()
                 if not v["tied"] or not self.nets.get(n, {}).get("running")] + list(self.orphans))

    def cmdlines(self, comm):
        if self.no_proc:
            return None
        cfg = "/home/USUARIO/.config/VirtualBox"
        shape = {"VBoxNetNAT": lambda n: ["/usr/lib/virtualbox/VBoxNetNAT", "--network", n],
                 "VBoxNetDHCP": lambda n: ["/usr/lib/virtualbox/VBoxNetDHCP", "--comment", n, "--config",
                                           f"{cfg}/{n}-Dhcpd.config", "--log", f"{cfg}/{n}-Dhcpd.log"]}
        return [shape[p](n) for p, n in self.processes() if p == comm]

    def changes(self):
        return [c for c in self.calls if c[0] not in ("list", "showvminfo")]

    @staticmethod
    def _opts(rest, flags=("enable", "disable")):
        out, k = {}, 0
        while k < len(rest):
            name, sep, v = rest[k][2:].partition("=")
            assert rest[k].startswith("--"), rest
            if not sep and name not in flags:
                k += 1
                v = rest[k]
            out[name] = v if sep or name not in flags else True
            k += 1
        return out

    def __call__(self, *a):
        self.calls.append(a)
        for pat in list(self.fail):
            if a[:len(pat)] == pat:
                return False, self.fail.pop(pat)
        if any(a[:len(p)] == p for p in self.lie):
            return True, ""
        if a[:2] == ("list", "natnetworks"):
            return True, "".join(f"Name:        {n}\nNetwork:     {v['network']}\nGateway:     x\nDHCP Server: "
                                 f"{'Yes' if v['dhcp'] else 'No'}\nIPv6:        No\n\n" for n, v in self.nets.items())
        if a[:2] == ("list", "dhcpservers"):
            return True, "".join(f"NetworkName:    {n}\nDhcpd IP:       {v['ip']}\nLowerIPAddress: {v['lower']}\n"
                                 f"UpperIPAddress: {v['upper']}\nNetworkMask:    {v['mask']}\n"
                                 f"Enabled:        {'Yes' if v['enabled'] else 'No'}\nGlobal Configuration:\n"
                                 f"    minLeaseTime:     default\n        1/legacy: {v['mask']}\nGroups:               None\n"
                                 "Individual Configs:   None\n\n" for n, v in self.dhcps.items())
        if a[0] == "showvminfo":
            return True, self.info
        if a[0] in ("controlvm", "modifyvm"):
            return True, ""
        if a[0] == "natnetwork":
            o = self._opts(a[2:])
            name = o.get("netname")
            if a[1] == "add":
                assert set(o) == {"netname", "network", "enable", "dhcp"}, a
                if name in self.nets:
                    return False, "VBoxManage: error: NATNetwork server already exists"
                self.net(name, o["network"], o["dhcp"] == "on")      # (sin servidor DHCP)
            elif a[1] == "modify" and set(o) == {"netname", "dhcp"}:
                # (con «off», el servidor y su proceso siguen; con «on» en marcha no arranca ningún VBoxNetDHCP: medido
                # sin servidor, supuesto con él)
                self.nets[name]["dhcp"] = o["dhcp"] == "on"
            elif a[1] in ("start", "stop", "remove") and set(o) == {"netname"}:
                if name not in self.nets:
                    return False, ("VBoxManage: error: NATNetwork server does not exist" if a[1] == "stop"
                                   else f"VBoxManage: error: Failed to find the NAT network '{name}'")
                running = self.nets[name]["running"]
                if a[1] == "remove":
                    if running:      # sus procesos se quedan vivos y huérfanos
                        self.orphans += [("VBoxNetNAT", name)] + ([("VBoxNetDHCP", name)] if self.live.pop(name, None) else [])
                    del self.nets[name]      # (su servidor DHCP se queda)
                elif a[1] == "start":
                    if running or name in self.live:      # (en marcha, o con un VBoxNetDHCP suelto: rc=2, medido)
                        if name in self.live:
                            self.live[name]["tied"] = False
                        return False, "VBoxManage: error: Cannot start DHCP server because it is already running (pid 4242)"
                    self.start(name)
                else:
                    self.nets[name].update(running=False, holds=None)
                    if self.live.get(name, {}).get("tied"):      # (el que no lleva de la mano sigue vivo: medido)
                        del self.live[name]
                    self.orphans = [x for x in self.orphans if x[1] != name]
            else:
                raise AssertionError(f"no entiendo {a}")
            return True, ""
        if a[0] == "dhcpserver":
            o = self._opts(a[2:])
            name = o.pop("network", None) or o.pop("netname", None)
            assert name, a
            have = self.dhcps.get(name)
            keys = {"server-ip": "ip", "netmask": "mask", "lower-ip": "lower", "upper-ip": "upper"}
            if a[1] == "add":
                assert set(o) == set(keys) | {"enable"}, a
                if have:
                    return False, "VBoxManage: error: DHCP server already exists"
                self.server(name, o["server-ip"], o["lower-ip"], o["upper-ip"], o["netmask"])      # (no arranca nada)
            elif a[1] == "modify":
                assert set(o) <= set(keys) | {"enable"}, a
                if not have:
                    return False, "VBoxManage: error: DHCP server does not exist"
                have.update({keys[k]: v for k, v in o.items() if k in keys})      # (el proceso sigue con lo viejo)
                have["enabled"] = have["enabled"] or "enable" in o
            elif a[1] in ("restart", "start", "stop", "remove") and not o:
                if not have:
                    return False, ("VBoxManage: error: DHCP server does not exist" if a[1] in ("restart", "start")
                                   else f"VBoxManage: error: Failed to find DHCP server for network '{name}'")
                if a[1] == "restart":      # solo con su VBoxNetDHCP funcionando (medido)
                    if name not in self.live:
                        return False, "VBoxManage: error: Failed to restart the server"
                    if have["enabled"]:
                        self._launch(name, tied=self.live[name]["tied"])
                    else:      # (apagado, no vuelve: supuesto)
                        del self.live[name]
                elif a[1] == "start":      # también con la red parada: suelto (medido)
                    if name in self.live:
                        return False, "VBoxManage: error: Failed to start the server"
                    n = self.nets.get(name, {})
                    self._launch(name, tied=bool(n.get("running")) and n.get("holds") == self._id(name))
                elif a[1] == "stop":
                    self.live.pop(name, None)      # (rc=0 esté o no en marcha: medido)
                else:
                    if self.live.pop(name, None):      # (funcionando, su proceso se quedaría suelto: supuesto)
                        self.orphans.append(("VBoxNetDHCP", name))
                    del self.dhcps[name]
                    self.ids.pop(name, None)
            else:
                raise AssertionError(f"no entiendo {a}")
            return True, ""
        raise AssertionError(f"no entiendo {a}")


ADD_ISO1 = ("dhcpserver", "add", "--network=ISO1", "--server-ip=22.22.22.2", "--netmask=255.255.255.0",
            "--lower-ip=22.22.22.100", "--upper-ip=22.22.22.200", "--enable")
MODIFY_ISO1 = ("dhcpserver", "modify", "--network=ISO1", "--lower-ip=22.22.22.100", "--upper-ip=22.22.22.200")
RESTART_ISO1 = ("dhcpserver", "restart", "--network=ISO1")      # (nunca «natnetwork stop/start» para el reparto)
REDO_ISO1 = [("dhcpserver", "modify", "--network=ISO1", "--server-ip=22.22.22.2", "--netmask=255.255.255.0",
              "--lower-ip=22.22.22.100", "--upper-ip=22.22.22.200", "--enable")]      # (una orden: nunca quitarlo y crearlo)
PROCESSES_REAL, NAT_RUNNING_REAL = vm._processes, vm._nat_running      # (las de verdad, con un /proc fingido)
NOT_RUNNING = " La red no está en marcha: lo cogerá cuando arranque."
RUNNING = (" Ojo: la red está en marcha y su servidor DHCP no: el reparto empezará cuando la red vuelva a arrancar "
           "(al apagar y encender las máquinas que la usan).")
DONT_KNOW = " Si la red está en marcha, el reparto empezará cuando vuelva a arrancar."


class RedNat(unittest.TestCase):
    """La red NAT que la app monta en VirtualBox (con una VirtualBox de mentira: no se toca la de verdad)."""

    def setUp(self):
        self.vb = VBoxRedes()
        self.vb.net("XarxaClasse", "10.0.10.0/24")
        self.by_app = []      # (lo que manda la app, no lo que hace una prueba con la falsa)

        def gate(*a):
            self.by_app.append(a)
            return self.vb(*a)

        old, vm._vbox = vm._vbox, gate
        self.addCleanup(lambda: setattr(vm, "_vbox", old))
        old_p, vm._processes = vm._processes, lambda comm: self.vb.cmdlines(comm)      # (los procesos, de la falsa)
        self.addCleanup(lambda: setattr(vm, "_processes", old_p))

    def tearDown(self):
        # la app nunca manda «dhcpserver start» ni «natnetwork start», y no deja ningún VBoxNetDHCP suelto
        self.assertEqual([a for a in self.by_app if a[:2] in (("dhcpserver", "start"), ("natnetwork", "start"))], [])
        self.assertEqual(self.vb.loose(), [])

    def test_red_nat_de_virtualbox(self):
        import vm as vmlib
        calls, state = self.vb.calls, self.vb
        r = vmlib.nat_network("ISO1", "22.22.22.0/24")
        self.assertEqual(r, "He creado en VirtualBox la red NAT «ISO1» (22.22.22.0/24) con DHCP, que reparte de la "
                            "22.22.22.100 a la 22.22.22.200.")
        self.assertIn(("natnetwork", "add", "--netname", "ISO1", "--network", "22.22.22.0/24", "--enable", "--dhcp", "on"), calls)
        self.assertEqual(self.vb.changes()[1:], [ADD_ISO1])      # red nueva: sin parar ni arrancar nada
        self.assertEqual(vmlib.nat_network("ISO1", "22.22.22.0/24"), "La red NAT «ISO1» (22.22.22.0/24, con DHCP) ya existía.")
        self.assertEqual(len(self.vb.changes()), 2)                                          # repetir no hace nada
        with self.assertRaises(vmlib.VMError):
            vmlib.nat_network("XarxaClasse", "22.22.22.0/24")                                 # existe con otra dirección: no se toca
        for bad in ("22.22.22.5/24", "hola", "22.22.22.0/33"):
            with self.assertRaises(vmlib.VMError):
                vmlib.nat_network("X", bad)
        with self.assertRaises(vmlib.VMError):
            vmlib.nat_network("a; rm -rf", "22.22.22.0/24")
        self.assertIn("antes estaba en NAT", vmlib.attach_nat("Ubuntu", "ISO1"))
        self.assertIn(("controlvm", "Ubuntu", "nic1", "natnetwork", "ISO1"), calls)          # encendida: en caliente
        self.assertEqual(calls[-1], ("controlvm", "Ubuntu", "setlinkstate1", "on"))          # y se «reenchufa» el cable
        kali = [{"text": t} for t in ("kali Friday, December18 04:39", "kali", "Switch User Cancel Unlock", "ALI")]
        self.assertTrue(vmlib.is_locked(kali))                                                # el bloqueo de Kali
        state.info = 'nic1="natnetwork"\nnat-network1="ISO1"\nVMState="poweroff"\n'
        self.assertIn("ya estaba", vmlib.attach_nat("Ubuntu", "ISO1"))
        with self.assertRaises(vmlib.VMError):
            vmlib.attach_nat("Ubuntu", "NoExiste")
        doc, problems = server.import_script('PRACTICA="T"\nTITOL="t"\nxarxa_nat "ISO1" "22.22.22.0/24"\nvm w "Windows"\nconnecta_xarxa "ISO1"\nfinal')
        self.assertEqual((problems, [s["fn"] for s in doc["steps"]][:3]), ([], ["xarxa_nat", "vm", "connecta_xarxa"]))

    def test_red_que_existia_sin_servidor_se_le_pone(self):
        self.vb.net("ISO1", "22.22.22.0/24")      # (la dejó así una versión vieja: su «dhcpserver modify» fallaba)
        r = vm.nat_network("ISO1", "22.22.22.0/24")
        self.assertEqual(r, "La red NAT «ISO1» (22.22.22.0/24, con DHCP) ya existía; le he puesto el reparto de la "
                            "22.22.22.100 a la 22.22.22.200." + NOT_RUNNING)
        self.assertEqual(self.vb.changes(), [ADD_ISO1])

    def test_red_en_marcha_sin_servidor_se_le_pone_y_lo_dice(self):
        # «dhcpserver add» con la red en marcha no arranca ningún VBoxNetDHCP (medido), y la app no lo arranca (nunca
        # «dhcpserver start»): lo dice, y es verdad que entra al volver a arrancar la red
        self.vb.net("ISO1", "22.22.22.0/24", dhcp=False, running=True)
        r = vm.nat_network("ISO1", "22.22.22.0/24")
        self.assertEqual(r, "La red NAT «ISO1» (22.22.22.0/24) ya existía; le he activado el DHCP, que reparte de la "
                            "22.22.22.100 a la 22.22.22.200." + RUNNING)
        self.assertEqual(self.vb.changes(), [("natnetwork", "modify", "--netname", "ISO1", "--dhcp", "on"), ADD_ISO1])
        self.assertEqual(self.vb.processes(), [("VBoxNetNAT", "ISO1")])
        for order in ("stop", "start"):      # (lo que hace VirtualBox al apagar y encender las máquinas que la usan)
            self.assertTrue(self.vb("natnetwork", order, "--netname", "ISO1")[0])
        self.assertEqual(self.vb.range_live("ISO1"), ("22.22.22.100", "22.22.22.200"))
        # sin poder mirar los procesos: con un «si»
        self.vb.dhcps.clear()
        self.vb.live.clear()
        self.vb.no_proc = True
        r = vm.nat_network("ISO1", "22.22.22.0/24")
        self.assertTrue(r.endswith("a la 22.22.22.200." + DONT_KNOW), r)

    def test_red_en_marcha_con_su_servidor_parado(self):
        # «restart» falla también con la red en marcha si su servidor no funciona (medido): no se dice que esté parada
        self.vb.net("ISO1", "22.22.22.0/24", running=True)      # con el de fábrica
        self.assertTrue(self.vb("dhcpserver", "stop", "--network=ISO1")[0])
        self.vb.calls.clear()
        r = vm.nat_network("ISO1", "22.22.22.0/24")
        self.assertEqual(r, "La red NAT «ISO1» (22.22.22.0/24, con DHCP) ya existía; le he puesto el reparto de la "
                            "22.22.22.100 a la 22.22.22.200." + RUNNING)
        self.assertEqual(self.vb.changes(), [MODIFY_ISO1, RESTART_ISO1])
        self.assertEqual(self.vb.processes(), [("VBoxNetNAT", "ISO1")])
        self.vb.dhcps["ISO1"].update(lower="22.22.22.3", upper="22.22.22.254")
        self.vb.no_proc = True
        self.assertTrue(vm.nat_network("ISO1", "22.22.22.0/24").endswith("a la 22.22.22.200." + DONT_KNOW))

    def test_mirar_si_la_red_esta_en_marcha(self):
        # con un /proc fingido (nunca el del ordenador): primero el nombre del proceso, luego sus argumentos
        with tempfile.TemporaryDirectory() as proc:
            def write(pid, comm, *args):
                os.makedirs(os.path.join(proc, pid))
                with open(os.path.join(proc, pid, "comm"), "w") as f:
                    f.write(comm + "\n")
                with open(os.path.join(proc, pid, "cmdline"), "wb") as f:
                    f.write(b"".join(x.encode() + b"\0" for x in args))
            write("4001", "VBoxNetNAT", "/usr/lib/virtualbox/VBoxNetNAT", "--network", "ISO1")
            write("4002", "VBoxNetDHCP", "/usr/lib/virtualbox/VBoxNetDHCP", "--comment", "ISO2", "--config", "x")
            write("4003", "python3", "python3", "-c", "VBoxNetNAT --network ISO2")      # (nombra la red, pero no es ella)
            os.makedirs(os.path.join(proc, "4004"))                                      # (se ha ido mientras se miraba)
            os.makedirs(os.path.join(proc, "self"))
            if not os.path.isdir(os.path.join(proc, str(os.getpid()))):      # (este mismo programa, como en el de verdad)
                write(str(os.getpid()), "python3", "python3", "-m", "unittest")
            with mock.patch.object(vm, "PROC", proc), mock.patch.object(vm, "_processes", PROCESSES_REAL):
                self.assertEqual(vm._processes("VBoxNetNAT"), [["/usr/lib/virtualbox/VBoxNetNAT", "--network", "ISO1"]])
                self.assertIs(NAT_RUNNING_REAL("ISO1"), True)
                self.assertIs(NAT_RUNNING_REAL("ISO2"), False)
                self.assertIs(NAT_RUNNING_REAL("ISO"), False)
            with mock.patch.object(vm, "PROC", os.path.join(proc, "no")), mock.patch.object(vm, "_processes", PROCESSES_REAL):
                self.assertIsNone(NAT_RUNNING_REAL("ISO1"))      # sin /proc: no se sabe
            # un /proc en el que no sale este mismo programa (vacío, o el de otro espacio de procesos): no se sabe
            os.makedirs(os.path.join(proc, "vacio", "self"))
            with mock.patch.object(vm, "PROC", os.path.join(proc, "vacio")), mock.patch.object(vm, "_processes", PROCESSES_REAL):
                self.assertIsNone(NAT_RUNNING_REAL("ISO1"))
                self.assertIsNone(NAT_RUNNING_REAL("ISO2"))
            # un VBoxNetNAT que sigue ahí y no deja leer su línea: tampoco se sabe
            os.remove(os.path.join(proc, "4001", "cmdline"))
            os.makedirs(os.path.join(proc, "4001", "cmdline"))      # (abrirlo falla, como si no dejara)
            with mock.patch.object(vm, "PROC", proc), mock.patch.object(vm, "_processes", PROCESSES_REAL):
                self.assertIsNone(NAT_RUNNING_REAL("ISO1"))
                self.assertIsNone(NAT_RUNNING_REAL("ISO2"))
        with mock.patch.object(vm, "PROC", "/proc"), self.assertRaises(AssertionError):
            PROCESSES_REAL("VBoxNetNAT")      # bajo las pruebas, el de verdad nunca

    def test_red_sin_dhcp_se_le_activa_y_se_le_pone(self):
        self.vb.net("ISO1", "22.22.22.0/24", dhcp=False)
        r = vm.nat_network("ISO1", "22.22.22.0/24")
        self.assertEqual(r, "La red NAT «ISO1» (22.22.22.0/24) ya existía; le he activado el DHCP, que reparte de la "
                            "22.22.22.100 a la 22.22.22.200." + NOT_RUNNING)
        self.assertEqual(self.vb.changes(), [("natnetwork", "modify", "--netname", "ISO1", "--dhcp", "on"), ADD_ISO1])
        self.assertTrue(r.endswith("22.22.22.200." + NOT_RUNNING))

    def test_activar_el_dhcp_con_el_servidor_ya_puesto(self):
        # el DHCP apagado y el servidor ya bien en la lista: se activa y se prueba un «restart», que dice si su servidor
        # está funcionando (nunca «ya existía» a secas si no reparte)
        on = ("natnetwork", "modify", "--netname", "ISO1", "--dhcp", "on")
        lead = "La red NAT «ISO1» (22.22.22.0/24) ya existía; le he activado el DHCP, que reparte de la 22.22.22.100 a la 22.22.22.200."
        self.vb.net("ISO1", "22.22.22.0/24", dhcp=False)
        self.vb.server("ISO1", "22.22.22.2", "22.22.22.100", "22.22.22.200")
        self.assertEqual(vm.nat_network("ISO1", "22.22.22.0/24"), lead + NOT_RUNNING)
        self.assertEqual(self.vb.changes(), [on, RESTART_ISO1])
        # la red en marcha arrancada sin DHCP (sin VBoxNetDHCP): lo dice
        self.vb.nets["ISO1"]["dhcp"] = False
        self.vb.start("ISO1")
        self.vb.calls.clear()
        self.assertEqual(vm.nat_network("ISO1", "22.22.22.0/24"), lead + RUNNING)
        self.assertEqual(self.vb.changes(), [on, RESTART_ISO1])
        self.assertEqual(self.vb.processes(), [("VBoxNetNAT", "ISO1")])
        for order in ("stop", "start"):
            self.assertTrue(self.vb("natnetwork", order, "--netname", "ISO1")[0])
        self.assertEqual(self.vb.range_live("ISO1"), ("22.22.22.100", "22.22.22.200"))
        # en marcha con su VBoxNetDHCP funcionando (el DHCP se apagó con la red en marcha: el proceso sigue): va bien
        self.assertTrue(self.vb("natnetwork", "modify", "--netname", "ISO1", "--dhcp", "off")[0])
        self.assertEqual(vm.nat_network("ISO1", "22.22.22.0/24"), lead)
        # un reparto puesto a mano, con la red en marcha sin VBoxNetDHCP: no se toca, y lo dice
        self.vb("dhcpserver", "stop", "--network=ISO1")
        self.vb.dhcps["ISO1"].update(lower="22.22.22.10", upper="22.22.22.50")
        self.vb.nets["ISO1"]["dhcp"] = False
        self.vb.calls.clear()
        self.assertEqual(vm.nat_network("ISO1", "22.22.22.0/24"), "La red NAT «ISO1» (22.22.22.0/24) ya existía; le he "
                         "activado el DHCP, que reparte de la 22.22.22.10 a la 22.22.22.50 (es un reparto puesto a mano: "
                         "no lo cambio)." + RUNNING)
        self.assertEqual(self.vb.changes(), [on, RESTART_ISO1])

    def test_servidor_de_fabrica_se_cambia_sin_parar_la_red(self):
        self.vb.net("ISO1", "22.22.22.0/24", running=True)      # arrancada sin servidor: VirtualBox pone el suyo
        self.assertEqual(self.vb.dhcps["ISO1"], {"ip": "22.22.22.2", "mask": "255.255.255.0", "lower": "22.22.22.3",
                                                 "upper": "22.22.22.254", "enabled": True})
        self.assertEqual(vm.nat_network("ISO1", "22.22.22.0/24"), "La red NAT «ISO1» (22.22.22.0/24, con DHCP) ya existía; "
                         "le he puesto el reparto de la 22.22.22.100 a la 22.22.22.200.")
        self.assertEqual(self.vb.changes(), [MODIFY_ISO1, RESTART_ISO1])
        self.assertEqual(self.vb.range_live("ISO1"), ("22.22.22.100", "22.22.22.200"))      # el nuevo, ya en marcha
        self.assertTrue(self.vb.nets["ISO1"]["running"])                                   # y la red sin parar
        self.assertNotIn(("list", "runningvms"), [c[:2] for c in self.vb.calls])
        self.assertNotIn("showvminfo", [c[0] for c in self.vb.calls])

    def test_servidor_apagado_se_enciende(self):
        self.vb.net("ISO1", "22.22.22.0/24")
        self.vb.server("ISO1", "22.22.22.2", "22.22.22.100", "22.22.22.200", enabled=False)
        self.assertIn("le he puesto el reparto", vm.nat_network("ISO1", "22.22.22.0/24"))
        self.assertEqual(self.vb.changes(), [MODIFY_ISO1 + ("--enable",), RESTART_ISO1])

    def test_servidor_huerfano(self):
        self.vb.server("ISO1", "22.22.22.2", "22.22.22.3", "22.22.22.254")      # de una red quitada con el mismo nombre
        self.assertIn("que reparte de la 22.22.22.100", vm.nat_network("ISO1", "22.22.22.0/24"))
        self.assertEqual(self.vb.changes()[1:], [MODIFY_ISO1])      # la red es nueva: no se reinicia
        self.vb.nets.clear()
        self.vb.server("ISO1", "10.9.9.2", "10.9.9.100", "10.9.9.200")          # el de otra red: se cambia entero
        self.vb.calls.clear()
        self.assertIn("que reparte de la 22.22.22.100", vm.nat_network("ISO1", "22.22.22.0/24"))
        self.assertEqual(self.vb.changes()[1:], REDO_ISO1)
        self.assertEqual(self.vb.dhcps["ISO1"], {"ip": "22.22.22.2", "mask": "255.255.255.0", "lower": "22.22.22.100",
                                                 "upper": "22.22.22.200", "enabled": True})

    def test_si_add_falla_la_practica_sigue_y_lo_dice(self):
        self.vb.fail[("dhcpserver", "add")] = "Oracle VirtualBox Command Line Management Interface Version 7.2.22\n" \
                                             "VBoxManage: error: algo ha ido mal"
        r = vm.nat_network("ISO1", "22.22.22.0/24")      # (no lanza: la red existe y tiene DHCP)
        self.assertEqual(r, "He creado en VirtualBox la red NAT «ISO1» (22.22.22.0/24) con DHCP, pero no he podido "
                            "ponerle el reparto de la 22.22.22.100 a la 22.22.22.200 (algo ha ido mal). La red funciona "
                            "y las direcciones las reparte VirtualBox con su rango por defecto. Si una máquina Windows "
                            "dice «dirección en uso», ponle la IP a mano.")
        self.assertTrue(self.vb.nets["ISO1"]["dhcp"])

    def test_si_modify_falla_dice_lo_que_reparte(self):
        self.vb.net("ISO1", "22.22.22.0/24")
        self.vb.server("ISO1", "22.22.22.2", "22.22.22.3", "22.22.22.254")
        self.vb.fail[("dhcpserver", "modify")] = "VBoxManage: error: no"
        r = vm.nat_network("ISO1", "22.22.22.0/24")
        self.assertIn("pero no he podido ponerle el reparto", r)
        self.assertIn("sigue repartiendo de la 22.22.22.3 a la 22.22.22.254", r)
        self.assertEqual(self.vb.changes(), [MODIFY_ISO1])      # sin cambio no se para la red

    def test_si_la_comprobacion_no_cuadra_no_dice_el_rango(self):
        self.vb.lie.add(("dhcpserver", "add"))
        r = vm.nat_network("ISO1", "22.22.22.0/24")
        self.assertIn("(VirtualBox dice que sí, pero al volver a mirar no lo veo)", r)
        self.assertNotIn("que reparte de la", r)

    def test_si_no_se_pueden_leer_los_servidores(self):
        self.vb.fail[("list", "dhcpservers")] = "VBoxManage: error: no"
        r = vm.nat_network("ISO1", "22.22.22.0/24")
        self.assertIn("no puedo leer los servidores DHCP de VirtualBox", r)
        self.assertEqual([c for c in self.vb.changes() if c[0] == "dhcpserver"], [])

    def test_restart_mirando_el_resultado(self):
        self.vb.net("ISO1", "22.22.22.0/24")      # parada: «Failed to restart the server», y no hace falta nada
        self.vb.server("ISO1", "22.22.22.2", "22.22.22.3", "22.22.22.254")
        self.assertEqual(vm.nat_network("ISO1", "22.22.22.0/24"), "La red NAT «ISO1» (22.22.22.0/24, con DHCP) ya existía; "
                         "le he puesto el reparto de la 22.22.22.100 a la 22.22.22.200." + NOT_RUNNING)
        self.assertEqual(self.vb.changes(), [MODIFY_ISO1, RESTART_ISO1])
        self.vb.start("ISO1")      # (al arrancar, coge el rango guardado: medido)
        self.assertEqual(self.vb.range_live("ISO1"), ("22.22.22.100", "22.22.22.200"))
        self.vb.server("ISO1", "22.22.22.2", "22.22.22.3", "22.22.22.254")      # otro fallo: se dice, y la práctica sigue
        self.vb.fail[("dhcpserver", "restart")] = "VBoxManage: error: algo raro"
        r = vm.nat_network("ISO1", "22.22.22.0/24")
        self.assertEqual(r, "La red NAT «ISO1» (22.22.22.0/24, con DHCP) ya existía; le he puesto el reparto de la "
                            "22.22.22.100 a la 22.22.22.200. No he podido reiniciar su servidor DHCP (algo raro): el cambio "
                            "se notará cuando la red vuelva a arrancar.")
        self.assertEqual([c[:2] for c in self.vb.changes() if c[0] == "natnetwork"], [])

    def test_si_la_red_no_se_puede_crear(self):
        self.vb.fail[("natnetwork", "add")] = "VBoxManage: error: no"
        with self.assertRaises(vm.VMError):
            vm.nat_network("ISO1", "22.22.22.0/24")
        self.assertEqual([c for c in self.vb.changes() if c[0] == "dhcpserver"], [])

    def test_red_pequena_con_el_reparto_de_virtualbox(self):
        self.assertEqual(vm.nat_network("ISO1", "22.22.22.8/29"), "He creado en VirtualBox la red NAT «ISO1» (22.22.22.8/29) con DHCP.")
        self.assertEqual([c for c in self.vb.changes() if c[0] == "dhcpserver"], [])
        self.assertIn("que reparte de la 22.22.23.4 a la 22.22.23.14", vm.nat_network("ISO2", "22.22.23.0/28"))

    def test_la_falsa_como_el_de_verdad(self):
        vb = self.vb
        self.assertTrue(vb("natnetwork", "add", "--netname", "N1", "--network", "10.200.79.0/24", "--enable", "--dhcp", "on")[0])
        self.assertEqual(vm.dhcp_servers(), {})                         # «add --dhcp on» NO crea el servidor
        self.assertEqual(vb("dhcpserver", "modify", "--network=N1", "--lower-ip=10.200.79.100", "--upper-ip=10.200.79.200"),
                         (False, "VBoxManage: error: DHCP server does not exist"))
        self.assertTrue(vb("dhcpserver", "add", "--network", "N1", "--server-ip", "10.200.79.2", "--netmask", "255.255.255.0",
                           "--lower-ip", "10.200.79.100", "--upper-ip", "10.200.79.200", "--enable")[0])
        self.assertEqual(vm.dhcp_servers(), {"N1": {"ip": "10.200.79.2", "mask": "255.255.255.0", "lower": "10.200.79.100",
                                                    "upper": "10.200.79.200", "enabled": True}})
        self.assertTrue(vb("natnetwork", "remove", "--netname", "N1")[0])
        self.assertIn("N1", vm.dhcp_servers())                          # huérfano
        self.assertTrue(vb("dhcpserver", "remove", "--network=N1")[0])
        self.assertEqual(vb("dhcpserver", "remove", "--network=N1"),
                         (False, "VBoxManage: error: Failed to find DHCP server for network 'N1'"))
        vb.fail[("list", "dhcpservers")] = "x"
        self.assertIsNone(vm.dhcp_servers())

    # ---- lo del remate (lo que encontró el revisor)

    def test_reparto_puesto_a_mano_no_se_toca(self):
        self.vb.server("ISO1", "22.22.22.2", "22.22.22.10", "22.22.22.50")
        self.vb.net("ISO1", "22.22.22.0/24", running=True)
        self.assertEqual(vm.nat_network("ISO1", "22.22.22.0/24"), "La red NAT «ISO1» (22.22.22.0/24, con DHCP) ya existía; "
                         "reparte de la 22.22.22.10 a la 22.22.22.50 (es un reparto puesto a mano: no lo cambio).")
        self.assertEqual(self.vb.changes(), [])
        self.vb.dhcps["ISO1"]["enabled"] = False      # apagado: solo se enciende
        self.assertEqual(vm.nat_network("ISO1", "22.22.22.0/24"), "La red NAT «ISO1» (22.22.22.0/24, con DHCP) ya existía; "
                         "le he encendido su servidor DHCP, que reparte de la 22.22.22.10 a la 22.22.22.50 (es un reparto "
                         "puesto a mano: no lo cambio).")
        self.assertEqual(self.vb.changes(), [("dhcpserver", "modify", "--network=ISO1", "--enable"), RESTART_ISO1])
        self.assertEqual((self.vb.dhcps["ISO1"]["lower"], self.vb.dhcps["ISO1"]["upper"]), ("22.22.22.10", "22.22.22.50"))
        # con el DHCP apagado en la red, solo se le activa; fuera de la .2 y a mano, tampoco se toca
        self.vb.calls.clear()
        self.vb.nets["ISO1"]["dhcp"] = False
        self.assertEqual(vm.nat_network("ISO1", "22.22.22.0/24"), "La red NAT «ISO1» (22.22.22.0/24) ya existía; le he "
                         "activado el DHCP, que reparte de la 22.22.22.10 a la 22.22.22.50 (es un reparto puesto a mano: "
                         "no lo cambio).")      # (su VBoxNetDHCP seguía funcionando: el «restart» va bien)
        self.assertEqual(self.vb.changes(), [("natnetwork", "modify", "--netname", "ISO1", "--dhcp", "on"), RESTART_ISO1])
        self.vb.calls.clear()
        self.vb.server("ISO1", "22.22.22.5", "22.22.22.10", "22.22.22.50")
        self.assertIn("(es un reparto puesto a mano: no lo cambio)", vm.nat_network("ISO1", "22.22.22.0/24"))
        self.assertEqual(self.vb.changes(), [])

    def test_reparto_a_mano_que_no_se_puede_encender(self):
        self.vb.net("ISO1", "22.22.22.0/24")
        self.vb.server("ISO1", "22.22.22.2", "22.22.22.10", "22.22.22.50", enabled=False)
        self.vb.fail[("dhcpserver", "modify")] = "VBoxManage: error: no"
        self.assertEqual(vm.nat_network("ISO1", "22.22.22.0/24"), "La red NAT «ISO1» (22.22.22.0/24, con DHCP) ya existía, "
                         "pero no he podido encender su servidor DHCP (no). Su servidor DHCP está apagado: puede que no "
                         "reparta direcciones.")
        self.vb.lie.add(("dhcpserver", "modify"))      # dice que sí y no lo enciende: no se da por hecho
        self.assertIn("no he podido encender su servidor DHCP (VirtualBox dice que sí, pero al volver a mirar no lo veo)",
                      vm.nat_network("ISO1", "22.22.22.0/24"))

    def test_la_falsa_con_redes_en_marcha(self):
        vb = self.vb
        vb.net("N1", "10.200.79.0/24")
        start, stop = ("natnetwork", "start", "--netname", "N1"), ("natnetwork", "stop", "--netname", "N1")
        already = (False, "VBoxManage: error: Cannot start DHCP server because it is already running (pid 4242)")
        no_restart = (False, "VBoxManage: error: Failed to restart the server")
        self.assertTrue(vb(*start)[0])
        self.assertEqual(vb.dhcps["N1"]["lower"], "10.200.79.3")      # el de fábrica
        self.assertEqual(vb.cmdlines("VBoxNetNAT"), [["/usr/lib/virtualbox/VBoxNetNAT", "--network", "N1"]])
        self.assertTrue(vb("dhcpserver", "modify", "--network=N1", "--lower-ip=10.200.79.100", "--upper-ip=10.200.79.200")[0])
        self.assertEqual(vb.range_live("N1"), ("10.200.79.3", "10.200.79.254"))      # en marcha, el de antes
        self.assertTrue(vb("dhcpserver", "restart", "--network=N1")[0])
        self.assertEqual((vb.range_live("N1"), vb.files["N1"]["lower"]), (("10.200.79.100", "10.200.79.200"), "10.200.79.100"))
        # su servidor parado con la red en marcha: «restart» falla; «dhcpserver start» lo arranca y, repetido, falla
        self.assertTrue(vb("dhcpserver", "stop", "--network=N1")[0])
        self.assertEqual(vb("dhcpserver", "restart", "--network=N1"), no_restart)
        self.assertTrue(vb("dhcpserver", "start", "--network=N1")[0])
        self.assertEqual(vb("dhcpserver", "start", "--network=N1"), (False, "VBoxManage: error: Failed to start the server"))
        self.assertEqual(vb.loose(), [])                     # (el de siempre, de la mano de la red)
        self.assertEqual(vb(*start), already)                # en marcha: rc=2, y ya no lo lleva de la mano
        self.assertTrue(vb(*stop)[0])
        self.assertEqual(vb.processes(), [("VBoxNetDHCP", "N1")])
        self.assertEqual(vb(*start), already)                # con un suelto, la red no arranca (medido)
        self.assertFalse(vb.nets["N1"]["running"])
        self.assertTrue(vb("dhcpserver", "stop", "--network=N1")[0])
        # «dhcpserver start» con la red parada: suelto, y «natnetwork stop» no lo para
        self.assertTrue(vb("dhcpserver", "start", "--network=N1")[0])
        self.assertEqual(vb.loose(), [("VBoxNetDHCP", "N1")])
        self.assertTrue(vb(*stop)[0])
        self.assertEqual(vb.processes(), [("VBoxNetDHCP", "N1")])
        self.assertTrue(vb("dhcpserver", "stop", "--network=N1")[0])
        # quitar y crear el servidor con la red en marcha: el que arranque ya no va de la mano de la red (medido)
        self.assertTrue(vb(*start)[0])
        self.assertTrue(vb("dhcpserver", "stop", "--network=N1")[0])
        self.assertTrue(vb("dhcpserver", "remove", "--network=N1")[0])
        self.assertTrue(vb("dhcpserver", "add", "--network=N1", "--server-ip=10.200.79.2", "--netmask=255.255.255.0",
                           "--lower-ip=10.200.79.110", "--upper-ip=10.200.79.120", "--enable")[0])
        self.assertEqual(vb.processes(), [("VBoxNetNAT", "N1")])      # «add» no arranca nada
        self.assertEqual(vb("dhcpserver", "restart", "--network=N1"), no_restart)
        self.assertTrue(vb("dhcpserver", "start", "--network=N1")[0])
        self.assertTrue(vb(*stop)[0])
        self.assertEqual(vb.processes(), [("VBoxNetDHCP", "N1")])
        self.assertTrue(vb("dhcpserver", "stop", "--network=N1")[0])
        # «modify» cambia la dirección y la máscara aunque venga de otra subred; con «restart» entra (medido)
        self.assertTrue(vb("dhcpserver", "modify", "--network=N1", "--server-ip=10.200.79.5", "--netmask=255.255.0.0")[0])
        self.assertTrue(vb(*start)[0])
        self.assertEqual((vb.files["N1"]["ip"], vb.files["N1"]["mask"]), ("10.200.79.5", "255.255.0.0"))
        self.assertTrue(vb(*stop)[0])
        vb.no_proc = True
        self.assertIsNone(vb.cmdlines("VBoxNetNAT"))
        vb.no_proc = False
        self.assertTrue(vb(*start)[0])
        self.assertTrue(vb("natnetwork", "remove", "--netname", "N1")[0])      # en marcha: deja procesos huérfanos
        self.assertEqual(sorted(vb.processes()), [("VBoxNetDHCP", "N1"), ("VBoxNetNAT", "N1")])
        self.assertEqual(vb("natnetwork", "stop", "--netname", "N1"), (False, "VBoxManage: error: NATNetwork server does not exist"))
        vb.net("N1", "10.200.79.0/24")
        self.assertEqual(vb("dhcpserver", "restart", "--network=N1"), (False, "VBoxManage: error: Failed to restart the server"))
        self.assertTrue(vb("natnetwork", "stop", "--netname", "N1")[0])      # parada: va bien, y para los huérfanos
        self.assertEqual(vb.processes(), [])
        # quitar el servidor en marcha sin pararlo deja su proceso suelto (supuesto); parado antes, no
        self.assertTrue(vb("natnetwork", "start", "--netname", "N1")[0])
        self.assertTrue(vb("dhcpserver", "remove", "--network=N1")[0])
        self.assertEqual(sorted(vb.processes()), [("VBoxNetDHCP", "N1"), ("VBoxNetNAT", "N1")])
        self.assertEqual(vb.loose(), [("VBoxNetDHCP", "N1")])
        vb.orphans.clear()
        self.assertTrue(vb("dhcpserver", "add", "--network=N1", "--server-ip=10.200.79.2", "--netmask=255.255.255.0",
                           "--lower-ip=10.200.79.100", "--upper-ip=10.200.79.200", "--enable")[0])
        self.assertEqual(vb("dhcpserver", "restart", "--network=N1"), (False, "VBoxManage: error: Failed to restart the server"))
        self.assertTrue(vb("dhcpserver", "stop", "--network=N1")[0])
        self.assertTrue(vb("dhcpserver", "remove", "--network=N1")[0])
        self.assertEqual(vb.processes(), [("VBoxNetNAT", "N1")])
        with self.assertRaises(AssertionError):
            vb("list", "runningvms")

    def test_si_no_se_quita_el_huerfano_de_otra_red_no_cuenta_su_rango(self):
        self.vb.server("ISO1", "10.9.9.2", "10.9.9.100", "10.9.9.200")
        self.vb.fail[("dhcpserver", "modify")] = "VBoxManage: error: no"
        r = vm.nat_network("ISO1", "22.22.22.0/24")
        self.assertIn("(no). Le ha quedado el servidor DHCP de otra red con el mismo nombre (10.9.9.2): no sé qué reparte.", r)
        self.assertNotIn("10.9.9.100", r)

    def test_lo_que_reparte_solo_si_se_ve(self):
        self.vb.fail[("list", "dhcpservers")] = "VBoxManage: error: no"
        r = vm.nat_network("ISO1", "22.22.22.0/24")
        self.assertIn("(no puedo leer los servidores DHCP de VirtualBox). No sé qué rango reparte la red.", r)
        self.vb.server("ISO1", "22.22.22.2", "22.22.22.100", "22.22.22.200", enabled=False)
        self.vb.fail[("dhcpserver", "modify")] = "VBoxManage: error: no"
        self.assertIn("(no). Su servidor DHCP está apagado: puede que no reparta direcciones.",
                      vm.nat_network("ISO1", "22.22.22.0/24"))

    def test_si_la_ultima_lectura_falla_no_dice_que_no_lo_ve(self):
        vb, veces = self.vb, []

        def segunda_falla(*a):      # (la 1.ª, antes de crear el servidor; la 2.ª, la de comprobar)
            if a[:2] == ("list", "dhcpservers"):
                veces.append(1)
                if len(veces) >= 2:
                    return False, "VBoxManage: error: no"
            return vb(*a)

        vm._vbox = segunda_falla
        r = vm.nat_network("ISO1", "22.22.22.0/24")
        self.assertIn("(no puedo leer los servidores DHCP de VirtualBox). No sé qué rango reparte la red.", r)
        self.assertNotIn("por defecto", r)
        self.assertEqual(vb.dhcps["ISO1"]["lower"], "22.22.22.100")      # (sí se había puesto)

    def test_nombres_que_no_valen(self):
        self.vb.dhcps["HostInterfaceNetworking-vboxnet0"] = {"ip": "192.168.56.100", "mask": "255.255.255.0",
                                                              "lower": "192.168.56.101", "upper": "192.168.56.254",
                                                              "enabled": True}
        self.vb.net("Red Clase", "22.22.22.0/24")
        for name in ("HostInterfaceNetworking-vboxnet0", "hostinterfacenetworking-vboxnet0", "Red Clase "):
            with self.assertRaises(vm.VMError, msg=name):
                vm.nat_network(name, "22.22.23.0/24")
        self.assertEqual(self.vb.changes(), [])
        self.assertIn("ya existía", vm.nat_network("Red Clase", "22.22.22.0/24"))      # (con espacio en medio sí vale)

    def test_servidor_fuera_de_la_2_se_rehace(self):
        self.vb.net("ISO1", "22.22.22.0/24")
        self.vb.server("ISO1", "22.22.22.1", "22.22.22.100", "22.22.22.200")
        self.assertIn("le he puesto el reparto", vm.nat_network("ISO1", "22.22.22.0/24"))
        self.assertEqual(self.vb.changes(), REDO_ISO1 + [RESTART_ISO1])
        self.assertEqual(self.vb.dhcps["ISO1"]["ip"], "22.22.22.2")
        self.assertNotIn("dhcpserver", [c[0] for c in self.vb.changes() if c[1] in ("add", "remove", "stop")])

    def test_huerfano_con_la_misma_ip_y_otra_mascara(self):
        self.vb.server("ISO1", "22.22.22.2", "22.22.22.100", "22.22.22.200", mask="255.255.0.0")
        self.assertIn("que reparte de la 22.22.22.100", vm.nat_network("ISO1", "22.22.22.0/24"))
        self.assertEqual(self.vb.changes()[1:], REDO_ISO1)
        self.assertEqual(self.vb.dhcps["ISO1"]["mask"], "255.255.255.0")

    # ---- lo del segundo remate (lo que encontró el segundo revisor)

    def test_rehacer_un_servidor_en_marcha_no_deja_procesos_sueltos(self):
        # lo que falló en la prueba real nº6 (con «stop», «remove» y «add», el «restart» fallaba y la red quedaba sin
        # reparto): una orden «modify» con la dirección y la máscara, y el «restart» va bien, con el mismo VBoxNetDHCP
        for ip, low, high in (("22.22.22.5", "22.22.22.100", "22.22.22.200"), ("10.9.9.2", "10.9.9.100", "10.9.9.200")):
            self.vb.calls.clear()
            self.vb.nets.clear()
            self.vb.live.clear()
            self.vb.server("ISO1", ip, low, high)
            self.vb.net("ISO1", "22.22.22.0/24", running=True)
            self.assertEqual(vm.nat_network("ISO1", "22.22.22.0/24"), "La red NAT «ISO1» (22.22.22.0/24, con DHCP) ya "
                             "existía; le he puesto el reparto de la 22.22.22.100 a la 22.22.22.200.")
            self.assertEqual(self.vb.changes(), REDO_ISO1 + [RESTART_ISO1])
            self.assertEqual(sorted(self.vb.processes()), [("VBoxNetDHCP", "ISO1"), ("VBoxNetNAT", "ISO1")], ip)
            self.assertEqual(self.vb.files["ISO1"], {"ip": "22.22.22.2", "mask": "255.255.255.0", "lower": "22.22.22.100",
                                                     "upper": "22.22.22.200"}, ip)
            self.assertEqual(self.vb.loose(), [], ip)

    def test_reparto_a_mano_con_otra_mascara_no_se_toca(self):
        self.vb.server("ISO1", "22.22.22.2", "22.22.22.10", "22.22.22.50", mask="255.255.0.0")
        self.vb.net("ISO1", "22.22.22.0/24", running=True)
        self.assertEqual(vm.nat_network("ISO1", "22.22.22.0/24"), "La red NAT «ISO1» (22.22.22.0/24, con DHCP) ya existía; "
                         "reparte de la 22.22.22.10 a la 22.22.22.50 (es un reparto puesto a mano: no lo cambio).")
        self.assertEqual(self.vb.changes(), [])
        for low, high in (("22.22.22.100", "22.22.22.200"), ("22.22.22.3", "22.22.22.254")):      # el nuestro o el de fábrica
            self.vb.calls.clear()
            self.vb.server("ISO1", "22.22.22.2", low, high, mask="255.255.0.0")
            self.assertIn("le he puesto el reparto", vm.nat_network("ISO1", "22.22.22.0/24"))
            self.assertEqual(self.vb.changes(), REDO_ISO1 + [RESTART_ISO1])
            self.assertEqual(self.vb.dhcps["ISO1"]["mask"], "255.255.255.0")

    def test_comprobar_mira_tambien_encendido_y_mascara(self):
        self.vb.net("ISO1", "22.22.22.0/24")
        self.vb.server("ISO1", "22.22.22.2", "22.22.22.100", "22.22.22.200", enabled=False)
        self.vb.lie.add(("dhcpserver", "modify"))      # dice que sí y no lo enciende
        r = vm.nat_network("ISO1", "22.22.22.0/24")
        self.assertIn("(VirtualBox dice que sí, pero al volver a mirar no lo veo). Su servidor DHCP está apagado", r)
        self.vb.server("ISO1", "22.22.22.2", "22.22.22.100", "22.22.22.200", mask="255.255.0.0")
        self.vb.lie |= {("dhcpserver", "modify")}      # no lo rehace
        self.assertIn("pero no he podido ponerle el reparto", vm.nat_network("ISO1", "22.22.22.0/24"))

    def test_reparto_a_mano_que_cambia_al_encenderlo_no_se_da_por_hecho(self):
        vb = self.vb
        vb.net("ISO1", "22.22.22.0/24")
        for change in ({"lower": "22.22.22.20"}, {"upper": "22.22.22.60"}, {"mask": "255.255.0.0"}):
            vb.server("ISO1", "22.22.22.2", "22.22.22.10", "22.22.22.50", enabled=False)

            def changes_it(*a, change=change):
                r = vb(*a)
                if a[:2] == ("dhcpserver", "modify") and r[0]:
                    vb.dhcps["ISO1"].update(change)
                return r

            vm._vbox = changes_it
            self.assertIn("pero no he podido encender su servidor DHCP (VirtualBox dice que sí, pero al volver a mirar no "
                          "lo veo)", vm.nat_network("ISO1", "22.22.22.0/24"), change)

    def test_otras_redes_de_punta_a_punta(self):
        for cidr, mask, srv, low, high in (("22.22.22.64/26", "255.255.255.192", "22.22.22.66", "22.22.22.68", "22.22.22.126"),
                                           ("10.7.0.0/16", "255.255.0.0", "10.7.0.2", "10.7.0.100", "10.7.0.200")):
            self.vb.calls.clear()
            name = "Red" + cidr.split("/")[1]
            self.assertTrue(vm.nat_network(name, cidr).endswith(f"que reparte de la {low} a la {high}."))
            self.assertEqual(self.vb.changes(), [
                ("natnetwork", "add", "--netname", name, "--network", cidr, "--enable", "--dhcp", "on"),
                ("dhcpserver", "add", f"--network={name}", f"--server-ip={srv}", f"--netmask={mask}", f"--lower-ip={low}",
                 f"--upper-ip={high}", "--enable")])
            self.assertEqual(self.vb.dhcps[name], {"ip": srv, "mask": mask, "lower": low, "upper": high, "enabled": True})

    def test_ninguna_orden_deja_un_servidor_suelto(self):
        """Recorre nat_network en todos los casos: la red sin crear, con y sin DHCP, parada, en marcha y en marcha con
        su servidor parado; cada clase de servidor; cada orden fallando una vez; y con y sin poder mirar los procesos.
        Nunca «dhcpserver start» ni «natnetwork start/stop»; en una red que ya tenía servidor, nunca «dhcpserver add»,
        «stop» ni «remove»; y ningún VBoxNetDHCP suelto. La frase, la de verdad: «no está en marcha» solo si no lo está."""
        import itertools
        b = "22.22.22."
        servers = {"none": None, "ours": (b + "2", b + "100", b + "200", "255.255.255.0", True),
                   "ours_off": (b + "2", b + "100", b + "200", "255.255.255.0", False),
                   "factory": (b + "2", b + "3", b + "254", "255.255.255.0", True),
                   "by_hand": (b + "2", b + "10", b + "50", "255.255.255.0", True),
                   "by_hand_off": (b + "2", b + "10", b + "50", "255.255.255.0", False),
                   "not_2": (b + "5", b + "100", b + "200", "255.255.255.0", True),
                   "other_mask": (b + "2", b + "100", b + "200", "255.255.0.0", True),
                   "other_subnet": ("10.9.9.2", "10.9.9.100", "10.9.9.200", "255.255.255.0", True)}
        fails = (None, ("dhcpserver", "add"), ("dhcpserver", "modify"), ("dhcpserver", "restart"),
                 ("natnetwork", "add"), ("natnetwork", "modify"), ("list", "dhcpservers"), ("list", "natnetworks"))
        seen = 0
        for dhcp, (kind, srv), state, fail, no_proc in itertools.product(
                (None, True, False), servers.items(), ("stopped", "running", "dhcp_stopped"), fails, (False, True)):
            if dhcp is None and state != "stopped":
                continue
            self.vb = vb = VBoxRedes()
            vb.no_proc = no_proc
            if dhcp is not None:
                vb.net("ISO1", "22.22.22.0/24", dhcp=dhcp)
            if srv:
                vb.server("ISO1", *srv[:3], mask=srv[3], enabled=srv[4])
            if state != "stopped":
                vb.start("ISO1")
                if not srv:
                    vb.dhcps.pop("ISO1", None)
                    vb.live.pop("ISO1", None)
                if state == "dhcp_stopped":
                    vb.live.pop("ISO1", None)
            vb.calls.clear()
            if fail:
                vb.fail[fail] = "VBoxManage: error: no"
            self.by_app.clear()
            try:
                r = vm.nat_network("ISO1", "22.22.22.0/24")
            except vm.VMError as e:
                r = f"VMError: {e}"
            case = (dhcp, kind, state, fail, no_proc, r)
            for c in vb.changes():
                self.assertNotIn(c[:2], (("dhcpserver", "start"), ("natnetwork", "start"), ("natnetwork", "stop"),
                                         ("natnetwork", "remove")), case)
                if srv:
                    self.assertNotIn(c[:2], (("dhcpserver", "add"), ("dhcpserver", "stop"), ("dhcpserver", "remove")), case)
            self.assertEqual(vb.loose(), [], case)
            running = dhcp is not None and state != "stopped"
            if "no está en marcha" in r:
                self.assertFalse(running or no_proc, case)
            if "Ojo: la red está en marcha" in r:
                self.assertTrue(running and not no_proc, case)
            if running and not fail and not no_proc and vb.range_live("ISO1") is None and "reparto de la" in r:
                self.assertIn(RUNNING, r, case)      # (puesto, pero sin funcionar con la red en marcha: se dice)
            seen += 1
        self.assertGreater(seen, 400)


# ---------------------------------------------------------------- una máquina de mentira conectada con vm.VM

class Maquina:
    """Lo que ve `vm.VM` de VirtualBox. Todo lo que se le manda queda apuntado, en orden, en `log`:
    ("send", códigos) · ("release",) · ("mouse", x, y, rueda, botones) · ("rel", dx, dy, rueda, botones) · ("sleep", segundos)."""

    def __init__(self, ostype="Linux26_64", live="", size=(1280, 800)):
        self.log, self.fail_keys, self.shots, self.size, self.fail_rel = [], 0, [], size, False
        log = self.log
        outer = self

        class Teclado:
            def putScancodes(self, codes):
                if outer.fail_keys:
                    outer.fail_keys -= 1
                    raise RuntimeError("VirtualBox no contesta")
                log.append(("send", list(codes)))

            def releaseKeys(self):
                log.append(("release",))

        class Raton:
            absoluteSupported = True

            def putMouseEventAbsolute(self, x, y, wheel, _h, buttons):
                log.append(("mouse", x - 1, y - 1, wheel, buttons))

            def putMouseEvent(self, dx, dy, dz, _dw, buttons):      # suceso relativo (el camino de los botones)
                if outer.fail_rel:
                    raise RuntimeError("esta máquina no admite sucesos relativos")
                log.append(("rel", dx, dy, dz, buttons))

        class Pantalla:
            def getScreenResolution(self, _n):
                return (*outer.size, 32, 0, 0, 0)

            def takeScreenShotToArray(self, _n, w, h, _fmt):
                log.append(("shot", w, h))
                what = outer.shots.pop(0) if outer.shots else b"png"
                if isinstance(what, Exception):
                    raise what
                return what

        self.console = SimpleNamespace(keyboard=Teclado(), mouse=Raton(), display=Pantalla(), guest=SimpleNamespace(OSTypeId=live),
                                       state=0)
        machine = SimpleNamespace(OSTypeId=ostype, lockMachine=lambda session, kind: None)
        session = SimpleNamespace(console=self.console, unlockMachine=lambda: log.append(("unlock",)))
        self.mgr = SimpleNamespace(initPerThread=lambda: None, getVirtualBox=lambda: SimpleNamespace(findMachine=lambda n: machine),
                                   getSessionObject=lambda: session, getArray=lambda obj, name: [],
                                   constants=SimpleNamespace(LockType_Shared=1, MachineState_Paused=2, KeyboardLED_CapsLock=4,
                                                             BitmapFormat_PNG=5))

    def sent(self):
        return [e[1] for e in self.log if e[0] == "send"]

    def moves(self):
        return [(e[1], e[2]) for e in self.log if e[0] == "mouse"]


class Conexion(unittest.TestCase):
    """Cada prueba: una máquina de mentira, `vm._mgr` apuntando a ella y el reloj parado (los sleep se apuntan en el log)."""

    def conectar(self, layout="es", **kw):
        self.m = Maquina(**kw)
        old = vm._mgr
        vm._mgr = self.m.mgr
        self.addCleanup(lambda: setattr(vm, "_mgr", old))
        patcher = mock.patch.object(vm.time, "sleep", lambda secs: self.m.log.append(("sleep", secs)))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.v = vm.VM("Prueba", layout)
        self.v._warm = True                  # sin la pausa de la primera tecla (la prueba de esa pausa la quita)
        self.m.log.clear()
        return self.v

    def setUp(self):
        self.conectar()


class Entrada(Conexion):
    def test_ultima_entrada_y_puntero(self):
        v = self.v
        self.assertEqual((v.last_input, v.pointer), (0.0, None))
        v.move(100, 50)
        self.assertEqual((v.last_input, v.pointer), (0.0, (100, 50)))        # mover el ratón no es «mandar algo» a la máquina
        for what in (lambda: v.type("a"), lambda: v.key("ctrl+c"), lambda: v.enter(), lambda: v.backspace(2),
                     lambda: v.click(10, 20), lambda: v.scroll(10, 20, 3)):
            v.last_input = 0.0
            what()
            self.assertGreater(v.last_input, 1.0)
        self.assertEqual(v.pointer, (10, 20))

    def test_la_entrada_se_apunta_aunque_falle(self):
        self.m.fail_keys = 1
        with self.assertRaises(RuntimeError):
            self.v.enter()
        self.assertGreater(self.v.last_input, 1.0)

    def test_primera_pulsacion_va_precedida_de_una_pausa(self):
        self.v._warm = False
        self.v.type("ls")
        first = next(i for i, e in enumerate(self.m.log) if e[0] == "send")
        pausa = [e for e in self.m.log[:first] if e[0] == "sleep"]
        self.assertTrue(pausa and pausa[0][1] >= 0.5, self.m.log[:first])
        self.assertEqual(self.m.log[0], ("release",))                       # y antes se suelta todo lo que hubiera pulsado
        self.m.log.clear()
        self.v.type("ls")
        self.assertFalse([e for e in self.m.log if e[0] == "sleep" and e[1] >= 0.5])      # solo la primera vez

    def test_borrar_exactamente_n(self):
        for n in (0, 1, 7, 10, 11, 25):
            self.m.log.clear()
            self.v.backspace(n)
            codes = [c for part in self.m.sent() for c in part]
            self.assertEqual(codes, [0x0E, 0x8E] * n, n)
            self.assertTrue(all(len(part) <= 20 for part in self.m.sent()))      # de diez en diez como mucho

    def test_cerrar_suelta_las_teclas(self):
        self.v.close()
        self.assertEqual(self.m.log, [("release",), ("unlock",)])


class Meneo(Conexion):
    """Ubuntu/Kali con «Tableta USB»: tras unos segundos quieto, la máquina ve apretar el botón pero no soltarlo (ni la
    última muesca de la rueda) hasta el siguiente suceso del ratón. Todo clic y toda rueda acaban con un meneo relativo
    de 1 px y vuelta, siempre con los botones sueltos, y el ratón vuelve exactamente a su sitio."""

    def rel(self):
        return [i for i, e in enumerate(self.m.log) if e[0] == "rel"]

    def comprobar_meneo_final(self, x, y):
        log, rel = self.m.log, self.rel()
        self.assertEqual([log[i][1:] for i in rel], [(1, 0, 0, 0), (-1, 0, 0, 0)], log)      # uno solo, y sin botones
        antes = [e for e in log[:rel[0]] if e[0] == "mouse"]
        self.assertEqual(antes[-1][4], 0, log)                                  # nunca con un botón apretado
        despues = [e for e in log[rel[-1]:] if e[0] == "mouse"]
        self.assertEqual(despues, [("mouse", x, y, 0, 0)], log)               # el ratón, exactamente donde estaba
        self.assertEqual(self.v.pointer, (x, y))

    def test_clic_acaba_con_meneo(self):
        for button in (1, 2):
            self.m.log.clear()
            self.v.click(100, 50, button)
            self.assertEqual(self.m.log[:6], [("mouse", 100, 50, 0, 0), ("sleep", 0.25), ("mouse", 100, 50, 0, button),
                                              ("sleep", 0.06), ("mouse", 100, 50, 0, 0), ("sleep", 0.09)])      # tiempos medidos: iguales
            self.comprobar_meneo_final(100, 50)
            self.assertGreaterEqual(self.m.log[6], ("sleep", 0.1))             # el meneo, un momento después de soltar

    def test_doble_clic_un_solo_meneo_al_final(self):
        self.v.click(30, 40, double=True)
        apretones = [i for i, e in enumerate(self.m.log) if e[0] == "mouse" and e[4]]
        self.assertEqual(len(apretones), 2)
        self.assertLess(apretones[-1], self.rel()[0])                          # tras la segunda suelta, no entre las dos
        self.comprobar_meneo_final(30, 40)

    def test_rueda_acaba_con_meneo(self):
        for notches in (3, -2):
            self.m.log.clear()
            self.v.scroll(10, 20, notches)
            ruedas = [i for i, e in enumerate(self.m.log) if e[0] == "mouse" and e[3]]
            self.assertEqual(len(ruedas), abs(notches))
            self.assertLess(ruedas[-1], self.rel()[0])
            self.comprobar_meneo_final(10, 20)

    def test_si_la_maquina_no_admite_el_meneo_el_clic_sigue_valiendo(self):
        self.m.fail_rel = True
        self.v.click(100, 50)
        self.v.click(100, 50, double=True)
        self.v.scroll(10, 20, 3)
        self.assertEqual(self.rel(), [])
        self.assertEqual(len([e for e in self.m.log if e[0] == "mouse" and e[4]]), 3)
        self.assertEqual(self.v.pointer, (10, 20))
        self.assertGreater(self.v.last_input, 1.0)


class Teclas(Conexion):
    def test_teclas_completas(self):
        for n in range(1, 13):
            self.assertIn(f"f{n}", vm.KEYS)
        self.assertEqual([vm.KEYS[f"f{n}"] for n in (1, 5, 10, 11, 12)], [[0x3B], [0x3F], [0x44], [0x57], [0x58]])
        for name in ("insert", "delete", "supr", "home", "inicio", "end", "fin", "pageup", "repag", "pagedown", "avpag", "up",
                     "down", "left", "right", "menu", "printscreen", "numlock", "ctrl", "alt", "shift", "super"):
            self.assertIn(name, vm.KEYS)
        self.assertEqual((vm.KEYS["inicio"], vm.KEYS["fin"], vm.KEYS["supr"]), (vm.KEYS["home"], vm.KEYS["end"], vm.KEYS["delete"]))
        self.assertEqual(vm.KEYS["numlock"], [0x45])
        self.assertEqual(set(dsl.KEYS), set(vm.KEYS))                       # el validador acepta las mismas teclas que la máquina

    def test_combinaciones(self):
        self.v.key("ctrl+alt+Supr")
        self.assertEqual(self.m.sent(), [[0x1D, 0x38, 0xE0, 0x53], [0xE0, 0xD3, 0xB8, 0x9D]])      # se pulsan y se sueltan al revés
        self.m.log.clear()
        self.v.key("super+inicio")
        self.assertEqual(self.m.sent(), [[0xE0, 0x5B, 0xE0, 0x47], [0xE0, 0xC7, 0xE0, 0xDB]])
        self.m.log.clear()
        self.v.key("F5")
        self.assertEqual(self.m.sent(), [[0x3F], [0xBF]])

    def test_tecla_desconocida_no_manda_nada(self):
        with self.assertRaises(vm.VMError):
            self.v.key("ctrl+nada")
        self.assertEqual(self.m.sent(), [])

    def test_key_suelta_los_modificadores_aunque_falle(self):
        self.m.fail_keys = 1                       # falla al pulsar
        with self.assertRaises(RuntimeError):
            self.v.key("ctrl+alt+t")
        self.assertEqual(self.m.sent(), [[0x94, 0xB8, 0x9D]])                  # lo único que salió fue soltar T, Alt y Ctrl
        self.m.log.clear()
        self.m.fail_keys = 2                       # falla al pulsar y al soltar: se le pide a VirtualBox que suelte todo
        with self.assertRaises(RuntimeError):
            self.v.key("shift+a")
        self.assertEqual(self.m.log[-1], ("release",))

    def test_key_suelta_si_falla_a_medias(self):
        orig = self.v._send
        calls = []

        def send(codes):
            calls.append(list(codes))
            if len(calls) == 1:
                orig(codes)
                raise KeyboardInterrupt            # el alumno para la práctica justo con Ctrl pulsado
            orig(codes)
        self.v._send = send
        with self.assertRaises(KeyboardInterrupt):
            self.v.key("ctrl+c")
        self.assertEqual(self.m.sent(), [[0x1D, 0x2E], [0xAE, 0x9D]])

    def test_type_no_deja_modificadores_pulsados_si_falla(self):
        self.m.fail_keys = 1
        with self.assertRaises(RuntimeError):
            self.v.type("Hola")
        self.assertIn(("release",), self.m.log)

    def test_escribir(self):
        self.assertEqual(self.v.type("aA@á"), [])
        self.assertEqual(self.m.sent(), [[0x1E, 0x9E], [0x2A, 0x1E, 0x9E, 0xAA], [0xE0, 0x38, 0x03, 0x83, 0xE0, 0xB8],
                                         [0x28, 0xA8], [0x1E, 0x9E]])         # «á» = tecla muerta ´ y luego la a
        self.assertEqual(self.v.type("€\n"), ["\n"])                          # el salto de línea no es una tecla

    def test_can_type(self):
        self.assertEqual(self.v.can_type("Hola, mundo: ñandú ¿qué? €~|@#"), [])
        self.assertEqual(self.v.can_type("a\tb\n日"), ["\t", "\n", "日"])
        self.assertEqual(self.m.sent(), [])                                    # no teclea nada
        us = self.conectar("us")
        self.assertEqual(us.can_type("ñ¿€"), ["ñ", "¿", "€"])
        self.assertEqual(us.can_type("a|~"), [])
        self.assertEqual(self.v.type("ñ¿€"), ["ñ", "¿", "€"])                  # lo que dice can_type es lo que type no escribe

    def test_tilde_en_windows_lleva_su_espacio(self):
        self.assertEqual(self.v.type("~"), [])
        self.assertEqual(len(self.m.sent()), 1)
        win = self.conectar(ostype="Windows10_64")
        win.type("~")
        self.assertEqual(len(self.m.sent()), 2)

    CAPS = [0x3A, 0xBA]      # Bloq Mayús, pulsar y soltar

    def test_mayuscula_con_tilde_en_windows_va_con_bloq_mayus(self):
        """PowerShell pierde «tecla muerta + Mayús+vocal»: en Windows se teclea Bloq Mayús, la muerta, la vocal sin Mayús,
        Bloq Mayús otra vez."""
        win = self.conectar(ostype="Windows10_64")
        self.assertEqual(win.type("Á"), [])
        self.assertEqual(self.m.sent(), [self.CAPS, [0x28, 0xA8], [0x1E, 0x9E], self.CAPS])
        self.m.log.clear()
        win.type("Ü")                                                          # la diéresis sí lleva su Mayús (es la muerta)
        self.assertEqual(self.m.sent(), [self.CAPS, [0x2A, 0x28, 0xA8, 0xAA], [0x16, 0x96], self.CAPS])
        self.m.log.clear()
        texto = "áéíóúàèòïüçñÁÉÍÓÚÀÈÒÏÜÇÑ·¿¡ Ángel"
        self.assertEqual(win.type(texto), [])
        enviado = self.m.sent()
        self.assertEqual(enviado.count(self.CAPS), 2 * sum(c in "ÁÉÍÓÚÀÈÒÏÜ" for c in texto))      # siempre por parejas
        self.assertEqual(win.can_type("ÁÈÏ"), [])

    def test_mayuscula_con_tilde_en_linux_no_cambia(self):
        self.assertEqual(self.v.type("Á"), [])
        self.assertEqual(self.m.sent(), [[0x28, 0xA8], [0x2A, 0x1E, 0x9E, 0xAA]])
        self.assertNotIn(self.CAPS, self.m.sent())

    def test_si_falla_a_medias_bloq_mayus_se_deshace(self):
        win = self.conectar(ostype="Windows10_64")
        teclado, llamadas = self.m.console.keyboard, []
        original = type(teclado).putScancodes

        def falla_la_muerta(codes):      # 1ª «a», 2ª Bloq Mayús, 3ª la tecla muerta de la «É»: falla
            llamadas.append(list(codes))
            if len(llamadas) == 3:
                raise RuntimeError("VirtualBox no contesta")
            original(teclado, codes)
        teclado.putScancodes = falla_la_muerta
        with self.assertRaises(RuntimeError):
            win.type("aÉb")
        self.assertEqual(self.m.sent().count(self.CAPS), 2, self.m.log)      # pulsado y vuelto a pulsar: no queda en mayúsculas
        self.assertEqual(self.m.sent()[-1], self.CAPS)
        self.assertIn(("release",), self.m.log)                                # y nada se queda pulsado
    def test_despertar_sin_teclas_y_con_barrido_amplio(self):
        self.v.move(300, 200)
        self.m.log.clear()
        self.v.last_input = 5.0
        self.v.wake()
        self.assertEqual([e for e in self.m.log if e[0] in ("send", "release")], [])      # nada de teclas: ni Mayús
        moves = self.m.moves()
        sweep = moves[:8]
        self.assertEqual(len(set(sweep)), 8)
        self.assertGreater(sweep[-1][0] - sweep[0][0], 600)                    # amplio: uno corto no despierta a Kali
        self.assertEqual(moves[-1], (300, 200))                                # el ratón vuelve a donde estaba
        self.assertEqual(self.v.pointer, (300, 200))
        self.assertEqual(self.v.last_input, 5.0)                               # y no cuenta como entrada de la app

    def test_despertar_sin_puntero_conocido(self):
        self.v.wake()
        self.assertGreaterEqual(len(self.m.moves()), 8)

    def test_la_foto_que_falla_despierta_con_el_raton_y_vuelve_a_leer_el_tamano(self):
        self.m.shots = [RuntimeError("0x80004005"), RuntimeError("0x80004005")]
        png = self.v.screenshot()
        self.assertEqual(png, b"png")
        self.assertEqual([e[0] for e in self.m.log if e[0] in ("send", "release")], [])
        self.assertEqual(len([e for e in self.m.log if e[0] == "shot"]), 3)
        self.assertGreaterEqual(len(self.m.moves()), 16)                       # un barrido por cada fallo

    def test_la_foto_que_no_sale_da_un_error_claro(self):
        self.m.shots = [RuntimeError("x")] * 4
        with self.assertRaises(vm.VMError) as err:
            self.v.screenshot()
        self.assertIn("apagada", str(err.exception))
        self.m.size = (0, 0)
        with self.assertRaises(vm.VMError):
            self.v.screenshot()


class SistemaOperativo(Conexion):
    def test_sistema_por_el_tipo_elegido(self):
        for ostype, kind in (("Windows10_64", "windows"), ("Windows2019_64", "windows"), ("Debian_64", "linux"),
                             ("Linux26_64", "linux"), ("Other", "linux"), ("FreeBSD_64", "linux"), ("", "linux")):
            v = self.conectar(ostype=ostype)
            self.assertEqual((v.os_kind(), v.windows), (kind, kind == "windows"), ostype)

    def test_manda_el_sistema_que_corre_de_verdad(self):
        self.assertEqual(self.conectar(ostype="Windows10_64", live="Linux26_64").os_kind(), "linux")      # doble arranque
        self.assertEqual(self.conectar(ostype="Debian_64", live="Windows11_64").os_kind(), "windows")
        self.assertEqual(self.conectar(ostype="Windows10_64", live="").os_kind(), "windows")             # aún no lo cuenta

    def test_si_virtualbox_no_contesta_vale_el_tipo_elegido(self):
        v = self.conectar(ostype="Windows10_64")
        v.console.guest = None
        self.assertEqual(v.os_kind(), "windows")


class Redes(unittest.TestCase):
    def test_encendidas_con_tope_de_tiempo(self):
        out = '"Ubuntu Client" {1111-2222}\n"Kali Linux" {3333-4444}\n'
        with mock.patch.object(vm.subprocess, "run", return_value=SimpleNamespace(stdout=out)) as run:
            self.assertEqual(vm.running_vms(), ["Ubuntu Client", "Kali Linux"])
            self.assertLessEqual(run.call_args.kwargs["timeout"], 15)
        for err in (vm.subprocess.TimeoutExpired("VBoxManage", 10), FileNotFoundError("VBoxManage")):
            with mock.patch.object(vm.subprocess, "run", side_effect=err):
                self.assertEqual(vm.running_vms(), [])                        # sin VirtualBox, la app sigue viva

    def test_ip_mira_todas_las_tarjetas(self):
        def ips(*found):
            with mock.patch.object(fleet, "card", return_value={"ips": list(found)}) as card:
                got = vm.guest_ip("Kali")
            card.assert_called_once_with("Kali")
            return got
        self.assertEqual(ips("10.0.2.15", "22.22.22.101"), "22.22.22.101")      # la NAT de fábrica no ve a las demás máquinas
        self.assertEqual(ips("169.254.3.4", "192.168.1.50"), "192.168.1.50")
        self.assertEqual(ips("10.0.2.15"), "10.0.2.15")                         # si no hay otra, esa
        self.assertEqual(ips("22.22.22.5", "22.22.22.6"), "22.22.22.5")
        self.assertIsNone(ips())

    def prueba_puente(self, info, rutas, ifaces):
        """Un VBoxManage de mentira (ifaces = lo que dice `list bridgedifs`) y una tabla de rutas del ordenador."""
        calls = []

        def vbox(*a):
            calls.append(a)
            if a[:2] == ("list", "bridgedifs"):
                return True, ifaces
            if a[0] == "showvminfo":
                return True, info
            return True, ""
        old = vm._vbox
        vm._vbox = vbox
        self.addCleanup(lambda: setattr(vm, "_vbox", old))
        tabla = tempfile.NamedTemporaryFile("w", suffix=".route", delete=False)
        tabla.write("Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT\n" + rutas)
        tabla.close()
        self.addCleanup(os.unlink, tabla.name)
        patcher = mock.patch.multiple(vm, ROUTES=tabla.name)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(vm.time, "sleep")
        patcher.start()
        self.addCleanup(patcher.stop)
        return calls

    IFACES = ("Name:            wlp3s0\nGUID:            aaa\nHardwareAddress: 90:74:ae:11:df:18\nWireless:        Yes\nStatus:          Up\n"
              "\nName:            docker0\nWireless:        No\nStatus:          Up\n"
              "\nName:            enp2s0\nWireless:        No\nStatus:          Down\n")
    RUTAS = ("wlp3s0\t00000000\t0101A8C0\t0003\t0\t0\t600\t00000000\t0\t0\t0\n"
             "docker0\t000011AC\t00000000\t0001\t0\t0\t0\tFFFF0000\t0\t0\t0\n"
             "enp2s0\t00000000\t0101A8C0\t0001\t0\t0\t100\t00000000\t0\t0\t0\n")

    def test_puente_con_la_interfaz_de_la_ruta_por_defecto(self):
        calls = self.prueba_puente('nic1="nat"\nVMState="running"\n', self.RUTAS, self.IFACES)
        self.assertEqual(vm.default_interface(), "enp2s0")                      # dos rutas por defecto: gana la de menos coste
        frase = vm.attach_bridged("Ubuntu", 1)
        self.assertIn("«enp2s0»", frase)
        self.assertIn("antes estaba en NAT", frase)
        self.assertIn(("controlvm", "Ubuntu", "nic1", "bridged", "enp2s0"), calls)      # encendida: en caliente
        self.assertEqual(calls[-1], ("controlvm", "Ubuntu", "setlinkstate1", "on"))      # y se «reenchufa» el cable

    def test_puente_con_wifi_y_tarjeta_2_apagada(self):
        calls = self.prueba_puente('nic2="natnetwork"\nnat-network2="ISO1"\nVMState="poweroff"\n', self.RUTAS.splitlines(True)[0] + "docker0\t000011AC\t0\t1\t0\t0\t0\tFFFF0000\n", self.IFACES)
        frase = vm.attach_bridged("Ubuntu", "2")
        self.assertIn(("modifyvm", "Ubuntu", "--nic2", "bridged", "--bridgeadapter2", "wlp3s0"), calls)
        self.assertIn("la red NAT «ISO1»", frase)
        self.assertIn("wifi", frase)
        self.assertFalse([c for c in calls if c[0] == "controlvm"])

    def test_puente_ya_puesto_no_cambia_nada(self):
        calls = self.prueba_puente('nic1="bridged"\nbridgeadapter1="enp2s0"\nVMState="running"\n', self.RUTAS, self.IFACES)
        self.assertIn("ya estaba", vm.attach_bridged("Ubuntu"))
        self.assertFalse([c for c in calls if c[0] in ("controlvm", "modifyvm")])

    def test_puente_sin_ruta_usa_la_primera_fisica_conectada(self):
        self.prueba_puente('nic1="nat"\nVMState="poweroff"\n', "", self.IFACES)
        self.assertIsNone(vm.default_interface())
        self.assertEqual(vm.bridge_interface()["name"], "wlp3s0")               # docker0 es virtual y enp2s0 está sin cable

    def test_puente_sin_ninguna_interfaz_usable(self):
        self.prueba_puente('nic1="nat"\nVMState="poweroff"\n', "", "Name: docker0\nStatus: Up\n\nName: enp2s0\nStatus: Down\n")
        with self.assertRaises(vm.VMError):
            vm.attach_bridged("Ubuntu")

    def test_puente_tarjeta_no_valida(self):
        self.prueba_puente('nic1="nat"\n', self.RUTAS, self.IFACES)
        for bad in (0, 9, "x", "dos"):
            with self.assertRaises(vm.VMError):
                vm.attach_bridged("Ubuntu", bad)

    def test_puente_que_virtualbox_rechaza(self):
        self.prueba_puente('nic1="nat"\nVMState="poweroff"\n', self.RUTAS, self.IFACES)
        vm._vbox = lambda *a: (False, "No such machine") if a[0] == "modifyvm" else (True, self.IFACES if a[0] == "list" else 'nic1="nat"')
        with self.assertRaises(vm.VMError) as err:
            vm.attach_bridged("Ubuntu")
        self.assertIn("No such machine", str(err.exception))


class PantallaNegra(unittest.TestCase):
    FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"

    def png(self, size=(1280, 800), text=None, back=(0, 0, 0), ink=(220, 220, 220), at=(0, 0)):
        img = Image.new("RGB", size, back)
        if text:
            ImageDraw.Draw(img).text(at, text, fill=ink, font=ImageFont.truetype(self.FONT, 16))
        buf = io.BytesIO()
        img.save(buf, "PNG")
        return buf.getvalue()

    def test_apagada(self):
        self.assertTrue(vm.is_blank(self.png()))
        self.assertTrue(vm.is_blank(self.png(back=(18, 18, 18))))              # un fondo liso, sea del color que sea
        self.assertTrue(vm.is_blank(self.png(back=(255, 255, 255))))
        self.assertTrue(vm.is_blank(self.png(size=(2560, 1467))))

    def test_una_consola_con_un_renglon_no_esta_apagada(self):
        for size in ((1280, 800), (2560, 1467)):
            for text in ("anna@anna:~$", "anna@anna:~$ clear", "anna login:"):      # lo que queda tras «clear» o en el inicio de sesión
                self.assertFalse(vm.is_blank(self.png(size, text)), (size, text))
        self.assertFalse(vm.is_blank(self.png(text="C:\\>", back=(12, 12, 12), ink=(204, 204, 204), at=(0, 780))))


class Traza(Conexion):
    """SCRIPTS_ASIX_TRACE: apunta cuándo se manda algo a la máquina, cuántas teclas y qué punto, nunca qué se teclea."""

    def test_sin_la_variable_no_escribe_nada(self):
        ruta = os.path.join(tempfile.mkdtemp(), "traza.txt")
        with mock.patch.object(vm, "TRACE", ""):
            self.v.type("Zq9#Xw!k")
            self.v.click(10, 20)
        self.assertFalse(os.path.exists(ruta))

    def test_apunta_cuantas_teclas_pero_nunca_cuales(self):
        ruta = os.path.join(tempfile.mkdtemp(), "traza.txt")
        clave = "Zq9#Xw!k"      # una «contraseña» de prueba
        with mock.patch.object(vm, "TRACE", ruta):
            self.v.type(clave)
            self.v.enter()
            self.v.click(10, 20)
        with open(ruta, encoding="utf-8") as f:
            lineas = f.read().splitlines()
        texto = "\n".join(lineas)
        self.assertTrue(any(" teclas " in l for l in lineas), texto)
        self.assertTrue(any(l.endswith("teclas 2 INTRO") for l in lineas), texto)
        self.assertTrue(any(" raton 10,20 b1" in l for l in lineas), texto)
        self.assertTrue(any(l.endswith(" meneo") for l in lineas), texto)       # el empujón tras soltar, también
        os.remove(ruta)
        with mock.patch.object(vm, "TRACE", ruta):
            self.v.key("Return")                                               # la tecla Intro por su nombre: la misma marca
        with open(ruta, encoding="utf-8") as f:
            self.assertEqual([l.split(" ", 2)[2] for l in f.read().splitlines()], ["teclas 2 INTRO"])
        for trozo in (clave, "Zq9", "Xw!", "#X"):
            self.assertNotIn(trozo, texto)
        for l in lineas:      # cada línea: hora, hilo y qué; de las teclas, solo cuántas (ni sus códigos)
            hora, _hilo, que = l.split(" ", 2)
            float(hora)
            self.assertRegex(que, r"^(teclas \d+( INTRO| ESC)?|raton \d+,\d+ b\d|soltar|meneo)$")


class SinPiezaDePython(unittest.TestCase):
    """VirtualBox de la tienda de Ubuntu: VBoxManage funciona pero falta `vboxapi`. Se avisa claro y no se enciende nada."""

    def setUp(self):
        old = vm._mgr
        vm._mgr = None
        self.addCleanup(lambda: setattr(vm, "_mgr", old))
        sin = mock.patch.dict("sys.modules", {"vboxapi": None})      # `import vboxapi` falla como si no estuviera
        sin.start()
        self.addCleanup(sin.stop)

    def test_conectar_da_un_aviso_claro(self):
        with self.assertRaises(vm.NoAPI) as e:
            vm.manager()
        self.assertIsInstance(e.exception, vm.VMError)
        self.assertIn("virtualbox.org", str(e.exception))
        self.assertNotIn("No module", str(e.exception))
        with self.assertRaises(vm.NoAPI):
            vm.VM("Prueba")
        with self.assertRaises(vm.NoAPI):
            vm.check_api()

    def test_la_practica_se_para_sin_encender_ninguna_maquina(self):
        from testkit import FakeVM, fake_screen, loop
        real = vm.check_api
        desk = [box("Papelera", 10, 10)]
        for modo in ("ask", "auto"):
            m = FakeVM({"a": desk}, {}, now="a", name="srv01", ostype="Ubuntu_64", os="linux", state="poweroff")
            with fake_screen({"a": desk}), loop('vm u "srv01" ubuntu\ntecla "Return"\ncaptura_vm "x" "y"', {"srv01": m},
                                                ["Alumne Prova", "stop"], onfail=modo) as run:
                vm.check_api = real      # la de verdad (el bucle de prueba la cambia por una que no mira nada)
                run._main()
                self.assertEqual(run.started, [], modo)
                self.assertEqual(run.status, "error", modo)
                errores = [l["msg"] for l in run.log if l["kind"] == "error"]
                self.assertTrue(errores and "virtualbox.org" in errores[-1], (modo, errores))
                self.assertNotIn("Algo ha fallado dentro de la aplicación", errores[-1], modo)      # falta instalar algo, no es un fallo
                self.assertFalse(any("No module" in l["msg"] or "Sigo sin" in l["msg"] for l in run.log), modo)
                self.assertEqual([k for k, _t, _p in run.asked if k == "error"], [], modo)
