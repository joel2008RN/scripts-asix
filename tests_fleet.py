"""Pruebas de fleet.py: no hablan con VirtualBox ni tocan ninguna máquina (VBoxManage y las máquinas son de mentira).

    .venv/bin/python -m unittest tests_fleet -v
"""
import testkit  # noqa: F401

import inspect
import json
import re
import subprocess
import threading
import time
import unittest
from unittest import mock

import fleet

REAL_RUN = subprocess.run


def setUpModule():
    """Ninguna prueba habla con el VirtualBox de verdad: la que lo intente, falla."""
    patcher = mock.patch.object(subprocess, "run", side_effect=AssertionError("una prueba ha llamado al VBoxManage de verdad"))
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)


# ---------------------------------------------------------------- textos de ejemplo con la forma real de VBoxManage 7.2

LIST_VMS = '''"Windows 10 client" {11111111-1111-4111-8111-111111111111}
"UbuntuServer" {22222222-2222-4222-8222-222222222222}
"kali-linux-2026.2-virtualbox-amd64" {33333333-3333-4333-8333-333333333333}
"<inaccessible>" {44444444-4444-4444-8444-444444444444}
'''

OSTYPES = '''Supported guest OS types:

ID / Description: Other -- Other/Unknown
Family:           Other (Other)
Architecture:     x86

ID / Description: Windows10_64 -- Windows 10 (64-bit)
Family:           Windows (Microsoft Windows)
Architecture:     x86 (64-bit)

ID / Description: Debian_64 -- Debian (64-bit)
Family:           Linux / Debian (Linux)
Architecture:     x86 (64-bit)

ID / Description: Ubuntu25_64 -- Ubuntu 25.04 (Plucky Puffin) (64-bit)
Family:           Linux / Ubuntu (Linux)
Architecture:     x86 (64-bit)

ID / Description: FreeBSD_64 -- FreeBSD (64-bit)
Family:           BSD (BSD)
Architecture:     x86 (64-bit)
'''

INFO_WIN = '''name="Windows 10 client"
ostype="Windows 10 (64-bit)"
memory=6647
cpus=2
VMState="running"
nat-network1="Lab"
macaddress1="080027AAAA01"
nic1="natnetwork"
nic2="none"
hidpointing="usbtablet"
VideoMode="1280,800,32"@0,0 1
GuestOSType="Windows10_64"
GuestAdditionsRunLevel=3
'''

INFO_SERVER = '''name="UbuntuServer"
ostype="Ubuntu 25.04 (Plucky Puffin) (64-bit)"
memory=2048
cpus=5
VMState="running"
nat-network1="Lab"
macaddress1="080027AAAA02"
nic1="natnetwork"
nic2="intnet"
intnet2="interna"
macaddress2="080027AAAA03"
nic3="none"
VideoMode="1280,800,32"@0,0 1
GuestOSType="Linux26_64"
GuestAdditionsRunLevel=1
'''

INFO_KALI = '''name="kali-linux-2026.2-virtualbox-amd64"
ostype="Debian (64-bit)"
memory=4096
cpus=4
VMState="poweroff"
nat-network1="Lab"
macaddress1="080027AAAA04"
nic1="natnetwork"
description="Kali Rolling (2026.2) x64
cpus=99
VMState="running"

Username: kali
"
'''

PROPS_WIN = '''/VirtualBox/GuestAdd/Version                     = '7.2.22'                       @ 2026-01-01T10:00:00.000Z
/VirtualBox/GuestInfo/Net/0/MAC                  = '080027AAAA01'                 @ 2026-01-01T10:00:00.000Z TRANSIENT, TRANSRESET
/VirtualBox/GuestInfo/Net/0/Status               = 'Up'                           @ 2026-01-01T10:00:00.000Z TRANSIENT, TRANSRESET
/VirtualBox/GuestInfo/Net/0/V4/IP                = '10.10.10.70'                  @ 2026-01-01T10:00:00.000Z TRANSIENT, TRANSRESET
/VirtualBox/GuestInfo/Net/1/Status               = 'Down'                         @ 2026-01-01T10:00:00.000Z TRANSIENT, TRANSRESET
/VirtualBox/GuestInfo/Net/1/V4/IP                = '169.254.7.7'                  @ 2026-01-01T10:00:00.000Z TRANSIENT, TRANSRESET
/VirtualBox/GuestInfo/Net/2/Status               = 'Up'                           @ 2026-01-01T10:00:00.000Z TRANSIENT, TRANSRESET
/VirtualBox/GuestInfo/Net/2/V4/IP                = '192.168.56.20'                @ 2026-01-01T10:00:00.000Z TRANSIENT, TRANSRESET
/VirtualBox/GuestInfo/Net/Count                  = '3'                            @ 2026-01-01T10:00:00.000Z TRANSIENT, TRANSRESET
/VirtualBox/GuestInfo/OS/LoggedInUsersList       = 'alumne'                       @ 2026-01-01T10:00:00.000Z TRANSIENT, TRANSRESET
/VirtualBox/GuestInfo/OS/Product                 = 'Windows 10'                   @ 2026-01-01T10:00:00.000Z
/VirtualBox/GuestInfo/OS/ServicePack             = ''                             @ 2026-01-01T10:00:00.000Z
'''

PROPS_NONE = '''/VirtualBox/HostInfo/GUI/LanguageID = 'es_ES'  @ 2026-01-01T10:00:00.000Z RDONLYGUEST
/VirtualBox/HostInfo/VBoxVer        = '7.2.22' @ 2026-01-01T10:00:00.000Z TRANSIENT, RDONLYGUEST
'''

LEASE = '''IP Address:  10.10.10.104
MAC Address: 08:00:27:aa:aa:02
State:       {}
Issued:      2026-01-01T10:00:00Z (1767261600)
Expire:      2026-01-01T10:10:00Z (1767262200)
TTL:         600 sec, currently 440 sec left
'''

NOT_FOUND = ("VBoxManage: error: Could not find a registered machine named 'X'\n"
             "VBoxManage: error: Details: code VBOX_E_OBJECT_NOT_FOUND (0x80bb0001), component VirtualBoxWrap")


class Box:
    """Un VBoxManage de mentira: contesta lo que tenga para el principio de cada orden y apunta todo lo que le piden."""

    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def __call__(self, *args, timeout=15):
        self.asked.append(args)
        for start, text in self.answers.items():
            if args[:len(start)] == start:
                return True, text, ""
        return False, "", NOT_FOUND


def box(**more):
    answers = {("list", "vms"): LIST_VMS, ("list", "ostypes"): OSTYPES,
               ("showvminfo", "Windows 10 client"): INFO_WIN, ("showvminfo", "UbuntuServer"): INFO_SERVER,
               ("showvminfo", "kali-linux-2026.2-virtualbox-amd64"): INFO_KALI,
               ("guestproperty", "enumerate", "Windows 10 client"): PROPS_WIN,
               ("guestproperty", "enumerate", "UbuntuServer"): PROPS_NONE,
               ("guestproperty", "enumerate", "kali-linux-2026.2-virtualbox-amd64"): PROPS_NONE}
    answers.update({tuple(k.split("|")): v for k, v in more.items()})
    return Box(answers)


class ConVBoxDeMentira(unittest.TestCase):
    def setUp(self):
        fleet._TYPES.clear()
        (fleet.MEM / "maquinas.json").unlink(missing_ok=True)
        (fleet.MEM / "teclados.json").unlink(missing_ok=True)

    def use(self, fake):
        patcher = mock.patch.object(fleet, "_vbox", fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        return fake


class Inventario(ConVBoxDeMentira):
    def test_todas_las_maquinas_con_su_estado_y_su_sistema(self):
        self.use(box())
        self.assertEqual(fleet.inventory(), [
            {"name": "Windows 10 client", "state": "running", "ostype": "Windows10_64", "family": "windows", "ram": 6647,
             "cpus": 2},
            {"name": "UbuntuServer", "state": "running", "ostype": "Ubuntu25_64", "family": "linux", "ram": 2048, "cpus": 5},
            {"name": "kali-linux-2026.2-virtualbox-amd64", "state": "poweroff", "ostype": "Debian_64", "family": "linux",
             "ram": 4096, "cpus": 4}])      # la «<inaccessible>» no sale, y la descripción de la Kali no engaña

    def test_la_lista_de_sistemas_se_pide_una_sola_vez(self):
        fake = self.use(box())
        fleet.inventory()
        fleet.inventory()
        self.assertEqual(fake.asked.count(("list", "ostypes")), 1)

    def test_sin_la_lista_de_sistemas_la_familia_sale_de_la_descripcion(self):
        fake = box()
        del fake.answers[("list", "ostypes")]
        self.use(fake)
        self.assertEqual([(m["ostype"], m["family"]) for m in fleet.inventory()],
                         [("Windows 10 (64-bit)", "windows"), ("Ubuntu 25.04 (Plucky Puffin) (64-bit)", "linux"),
                          ("Debian (64-bit)", "linux")])
        self.assertEqual(fleet._ostype("FreeBSD (64-bit)"), ("FreeBSD (64-bit)", "other"))

    def test_una_familia_que_no_es_windows_ni_linux_es_otra(self):
        self.use(box())
        self.assertEqual(fleet._ostype("FreeBSD (64-bit)"), ("FreeBSD_64", "other"))

    def test_si_virtualbox_no_contesta_no_hay_maquinas(self):
        self.use(Box({}))
        self.assertEqual(fleet.inventory(), [])

    def test_el_estado_sale_tal_cual_aunque_sea_raro(self):
        for state in ("gurumeditation", "saved", "aborted-saved", "paused"):      # «gurumeditation» = la máquina se ha colgado
            fleet._TYPES.clear()
            self.use(box(**{"showvminfo|UbuntuServer": INFO_SERVER.replace('VMState="running"', f'VMState="{state}"')}))
            self.assertEqual(fleet.inventory()[1]["state"], state)

    def test_nombres_con_espacios_parentesis_y_comillas(self):
        names = ['Ubuntu (copia) 2', 'Con "comillas" dentro', "L'equip d'en Pau", "  con espacios  ", "{llaves} {x}",
                 "Màquina ñ ç"]
        listing = "\n\n".join(f'"{n}" {{0000000{i}-1111-4111-8111-111111111111}}' for i, n in enumerate(names))
        info = 'name="x"\n\nostype="Debian (64-bit)"\nmemory=512\n=\nrenglón sin igual\ncpus=1\nVMState="poweroff"\n'
        fake = self.use(Box({("list", "vms"): "\r\n" + listing + '\nWARNING: un aviso\n"sin llave"\n',
                             ("list", "ostypes"): OSTYPES, ("showvminfo",): info}))
        self.assertEqual([m["name"] for m in fleet.inventory()], names)
        self.assertEqual({a[1] for a in fake.asked if a[0] == "showvminfo"}, set(names))      # tal cual, sin recortar
        fake.answers[("showvminfo",)] = 'name="x"\nostype="Debian (64-bit)"\nmemory=mucha\ncpus=\nVMState="poweroff"\n'
        self.assertEqual({(m["ram"], m["cpus"]) for m in fleet.inventory()}, {(0, 0)})      # un número ilegible no rompe

    def test_sin_maquinas_no_pregunta_nada_mas(self):
        fake = self.use(Box({}))      # VirtualBox no contesta: no hay que esperarle otra vez por la lista de sistemas
        self.assertEqual(fleet.inventory(), [])
        self.assertEqual(fake.asked, [("list", "vms")])

    def test_una_salida_con_letras_rotas_no_rompe(self):
        def run(cmd, **kw):      # una orden de verdad (printf) que escribe bytes que no son UTF-8, en vez de VBoxManage
            return REAL_RUN(["printf", r'"M\341quina \377 rara" {1}\n'], **kw)
        with mock.patch.object(subprocess, "run", run):
            ok, out, _err = fleet._vbox("list", "vms")
        self.assertTrue(ok)
        self.assertRegex(out, r'^"M.quina . rara" \{1\}\n$')

    def test_solo_pregunta_no_cambia_nada(self):
        fake = self.use(box(**{"dhcpserver|findlease": LEASE.format("acked")}))
        fleet.inventory()
        for name in ("Windows 10 client", "UbuntuServer", "kali-linux-2026.2-virtualbox-amd64"):
            fleet.card(name)
        asked = {a[:2] if a[0] in ("guestproperty", "dhcpserver", "list") else a[:1] for a in fake.asked}
        self.assertEqual(asked, {("list", "vms"), ("list", "ostypes"), ("showvminfo",), ("guestproperty", "enumerate"),
                                 ("dhcpserver", "findlease")})

    def test_la_orden_lleva_limite_de_tiempo_y_un_fallo_no_es_un_error_de_python(self):
        done = subprocess.CompletedProcess([], 0, stdout="hola\n", stderr="")
        with mock.patch.object(subprocess, "run", return_value=done) as run:
            self.assertEqual(fleet._vbox("list", "vms"), (True, "hola\n", ""))
        self.assertEqual(run.call_args.args[0], ["VBoxManage", "list", "vms"])
        self.assertEqual(run.call_args.kwargs["timeout"], 15)
        with mock.patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("VBoxManage", 15)):
            self.assertFalse(fleet._vbox("list", "vms")[0])      # VirtualBox colgado
        with mock.patch.object(subprocess, "run", side_effect=FileNotFoundError("VBoxManage")):
            self.assertEqual(fleet._vbox("list", "vms")[:2], (False, ""))      # VirtualBox sin instalar
        with mock.patch.object(subprocess, "run", side_effect=PermissionError("no me dejan")):
            self.assertEqual(fleet._vbox("list", "vms"), (False, "", "no me dejan"))


# ---------------------------------------------------------------- emparejar

def machine(name, ostype, family, state="poweroff", ram=4096, cpus=4):
    return {"name": name, "state": state, "ostype": ostype, "family": family, "ram": ram, "cpus": cpus}


KALI = "kali-linux-2026.2-virtualbox-amd64"
INV = [machine("Windows server 2022", "Windows2022_64", "windows"),
       machine("Ubuntu Client", "Ubuntu24_LTS_64", "linux", "running"),
       machine("Dual Boot Ubuntu + W10", "Windows10_64", "windows"),
       machine(KALI, "Debian_64", "linux", "running"),
       machine("Windows 10 client", "Windows10_64", "windows", "running", ram=6647, cpus=2),
       machine("UbuntuServer", "Ubuntu25_64", "linux", "running", ram=2048, cpus=5),
       machine("Hosting", "Windows10_64", "windows", ram=2048, cpus=1),
       machine("Metasploitable2", "Ubuntu", "linux", ram=1024, cpus=1)]
OFF = [{**m, "state": "poweroff"} for m in INV]


def need(vid, label, system=""):
    return {"id": vid, "label": label, "os": system}


def one(vid, label, system="", inv=INV, memory=None):
    return fleet.match([need(vid, label, system)], inv, memory)[vid]


class Emparejar(unittest.TestCase):
    def test_las_cuatro_maquinas_de_una_practica(self):
        needs = [need("win", "Windows 10/11", "windows"), need("kali", "Kali Linux", "kali"),
                 need("ubuntu", "Ubuntu Desktop", "ubuntu"), need("server", "Ubuntu Server", "ubuntu-server")]
        for inv in (INV, OFF, INV[::-1]):      # encendidas o apagadas, y en cualquier orden
            got = fleet.match(needs, inv)
            self.assertEqual({k: v["name"] for k, v in got.items()},
                             {"win": "Windows 10 client", "kali": KALI, "ubuntu": "Ubuntu Client", "server": "UbuntuServer"})
            self.assertEqual(list(got), ["win", "kali", "ubuntu", "server"])
            for v in got.values():
                self.assertEqual(v["options"][0], v["name"])
                self.assertTrue(v["why"])

    def test_peticiones_claras(self):
        for vid, label, system, expected in [
                ("win", "Windows 10/11", "", "Windows 10 client"), ("w", "Windows 10", "windows", "Windows 10 client"),
                ("ws", "Windows Server", "windows-server", "Windows server 2022"),
                ("ws", "Windows Server 2022", "", "Windows server 2022"),
                ("kali", "Kali Linux", "kali", KALI), ("atac", "Kali", "", KALI), ("k", "La màquina Kali", "", KALI),
                ("ubuntu", "Ubuntu", "ubuntu", "Ubuntu Client"), ("ubuntu", "Ubuntu", "", "Ubuntu Client"),
                ("client", "Ubuntu de escritorio", "", "Ubuntu Client"), ("u", "Ubuntu 24.04", "ubuntu", "Ubuntu Client"),
                ("server", "Ubuntu Server", "", "UbuntuServer"), ("srv", "Servidor Ubuntu", "", "UbuntuServer"),
                ("server", "Ubuntu", "", "UbuntuServer"),      # el id también cuenta: «vm server "Ubuntu"»
                ("meta", "Metasploitable 2", "metasploitable", "Metasploitable2"), ("m", "Metasploitable", "", "Metasploitable2"),
                ("h", "Hosting", "", "Hosting"), ("d", "Dual Boot Ubuntu + W10", "", "Dual Boot Ubuntu + W10")]:
            for inv in (INV, OFF):
                self.assertEqual(one(vid, label, system, inv)["name"], expected, (vid, label, system))

    def test_ante_la_duda_no_elige_y_da_las_opciones_ordenadas(self):
        for vid, label, system, first in [
                ("w11", "Windows 11", "windows", "Windows 10 client"),            # solo hay Windows 10
                ("ws", "Windows Server 2019", "windows-server", "Windows server 2022"),      # el que hay es el 2022
                ("deb", "Debian", "debian", KALI),                                # está apuntada como Debian, pero es Kali
                ("lin", "Linux", "linux", KALI),                                  # hay cuatro Linux
                ("srv", "Servidor", "", "UbuntuServer"),                          # ¿el de Ubuntu o el de Windows?
                ("vm", "la màquina virtual", "", "Ubuntu Client"),                # no dice nada
                ("pc1", "PC1", "", "Ubuntu Client")]:
            got = one(vid, label, system)
            self.assertIsNone(got["name"], (label, got))
            self.assertEqual(got["options"][0], first, (label, got))
            self.assertTrue(got["why"])
        self.assertEqual(one("lin", "Linux", "linux")["options"], [KALI, "Ubuntu Client", "UbuntuServer", "Metasploitable2"])
        self.assertEqual(len(one("vm", "la màquina virtual")["options"]), 8)

    def test_nunca_una_de_otra_familia(self):
        linux = [m for m in INV if m["family"] == "linux"]
        self.assertEqual(one("win", "Windows 10", "windows", linux),
                         {"name": None, "options": [], "why": "Ninguna máquina libre encaja."})
        windows = [m for m in INV if m["family"] == "windows"]
        got = one("kali", "Kali Linux", "kali", windows)
        self.assertEqual((got["name"], got["options"]), (None, []))
        got = one("ubuntu", "Ubuntu", "ubuntu", windows)      # el arranque dual se llama «… Ubuntu …»: se ofrece y ya
        self.assertEqual((got["name"], got["options"]), (None, ["Dual Boot Ubuntu + W10"]))

    def test_un_servidor_no_vale_de_escritorio_ni_al_reves(self):
        self.assertIsNone(one("ubuntu", "Ubuntu", "ubuntu", [INV[5]])["name"])
        self.assertIsNone(one("server", "Ubuntu Server", "ubuntu-server", [INV[1]])["name"])
        self.assertIsNone(one("win", "Windows 10", "windows", [INV[0]])["name"])
        self.assertIsNone(one("ws", "Windows Server", "windows-server", [INV[4], INV[6]])["name"])

    def test_ubuntu_y_ubuntu_server_con_dos_maquinas(self):
        two = [INV[1], INV[5]]
        needs = [need("a", "Ubuntu", "ubuntu"), need("b", "Ubuntu Server", "ubuntu-server")]
        for inv in (two, two[::-1], [{**m, "state": "poweroff"} for m in two]):
            for ns in (needs, needs[::-1]):
                got = fleet.match(ns, inv)
                self.assertEqual((got["a"]["name"], got["b"]["name"]), ("Ubuntu Client", "UbuntuServer"))

    def test_una_maquina_no_se_da_a_dos_pasos(self):
        got = fleet.match([need("k1", "Kali Linux", "kali"), need("k2", "Kali Linux", "kali")], INV)
        self.assertEqual(got["k1"]["name"], KALI)
        self.assertIsNone(got["k2"]["name"])
        self.assertNotIn(KALI, got["k2"]["options"])
        needs = [need("a", "Windows 10", "windows"), need("b", "Windows", "windows"), need("c", "Windows 10/11", ""),
                 need("d", "Ubuntu", ""), need("e", "Ubuntu Desktop", "ubuntu"), need("f", "Linux", "linux")]
        got = fleet.match(needs, INV)
        names = [v["name"] for v in got.values() if v["name"]]
        self.assertEqual(len(names), len(set(names)))
        for vid, v in got.items():      # y lo que se ofrece a un paso no es de otro
            self.assertFalse(set(v["options"]) & {o["name"] for k, o in got.items() if k != vid})

    def test_por_descarte_cuando_otra_ya_tiene_dueno(self):
        inv = [OFF[4], OFF[6]]
        self.assertIsNone(one("b", "Windows", "windows", inv)["name"])      # sola, no se sabe cuál de las dos
        got = fleet.match([need("b", "Windows", "windows"), need("a", "Windows 10 client", "windows")], inv)
        self.assertEqual((got["a"]["name"], got["b"]["name"]), ("Windows 10 client", "Hosting"))

    def test_la_memoria_manda_si_la_maquina_sigue_existiendo(self):
        got = one("ubuntu", "Ubuntu", "ubuntu", memory={"ubuntu": "Dual Boot Ubuntu + W10"})
        self.assertEqual((got["name"], got["why"]), ("Dual Boot Ubuntu + W10", "Es la misma que la última vez."))
        self.assertEqual(got["options"][:2], ["Dual Boot Ubuntu + W10", "Ubuntu Client"])
        self.assertEqual(one("ubuntu", "Ubuntu", "ubuntu", memory={"ubuntu": "Una que ya borré"})["name"], "Ubuntu Client")
        self.assertEqual(one("x", "  UBUNTU ", "ubuntu", memory={"ubuntu": "Hosting"})["name"], "Hosting")
        # la recordada por un paso ya no se le da a otro, ni aunque los dos la recuerden
        memory = {"kali linux": "Ubuntu Client", "atacant": "Ubuntu Client"}
        needs = [need("u", "Ubuntu Desktop", "ubuntu"), need("k", "Kali Linux", "kali"), need("a", "Atacant")]
        got = fleet.match(needs, INV, memory)
        self.assertEqual((got["k"]["name"], got["u"]["name"], got["a"]["name"]), ("Ubuntu Client", None, None))
        self.assertNotIn("Ubuntu Client", got["u"]["options"] + got["a"]["options"])

    def test_las_encendidas_van_delante(self):
        inv = [machine("Ubuntu A", "Ubuntu_64", "linux"), machine("Ubuntu B", "Ubuntu_64", "linux", "running")]
        got = one("u", "Ubuntu", "ubuntu", inv)
        self.assertEqual((got["name"], got["options"]), (None, ["Ubuntu B", "Ubuntu A"]))      # iguales: se pregunta
        self.assertEqual(one("w", "Windows", "windows", INV)["name"], "Windows 10 client")      # encendida y con mejor nombre
        self.assertIsNone(one("w", "Windows", "windows", OFF)["name"])
        self.assertEqual(one("vm", "la màquina virtual")["options"][:4],
                         ["Ubuntu Client", KALI, "Windows 10 client", "UbuntuServer"])

    def test_con_una_sola_maquina(self):
        only = [machine("Pruebas", "Ubuntu_64", "linux")]
        self.assertEqual(one("vm", "la màquina virtual", "", only)["name"], "Pruebas")      # no hay otra ni se pide nada
        self.assertEqual(one("u", "Ubuntu", "ubuntu", only)["name"], "Pruebas")             # lo dice VirtualBox
        self.assertIsNone(one("w", "Windows 10", "windows", only)["name"])
        self.assertIsNone(one("k", "Kali Linux", "kali", only)["name"])                     # podría serlo: se ofrece
        self.assertEqual(one("k", "Kali Linux", "kali", only)["options"], ["Pruebas"])

    def test_nombres_abreviados_y_con_tildes(self):
        inv = [machine("W11", "Windows11_64", "windows"), machine("Win10", "Windows10_64", "windows"),
               machine("Servidor Débian", "Debian12_64", "linux"), machine("kali", "Linux_64", "linux")]
        self.assertEqual(one("a", "Windows 11", "windows", inv)["name"], "W11")
        self.assertEqual(one("b", "Windows 10", "", inv)["name"], "Win10")
        self.assertEqual(one("c", "Debian Server", "", inv)["name"], "Servidor Débian")
        self.assertEqual(one("d", "Kali Linux", "kali", inv)["name"], "kali")
        self.assertEqual(fleet._words("Dual Boot Ubuntu + W10"), {"dual", "boot", "ubuntu", "windows", "10"})
        self.assertEqual(fleet._words("UbuntuServer"), {"ubuntu", "server"})


    def test_otra_version_no_se_elige_aunque_comparta_el_decimal(self):
        old = [machine("Ubuntu 22.04", "Ubuntu22_LTS_64", "linux"), machine("W10", "Windows10_64", "windows")]
        got = one("u", "Ubuntu 24.04", "ubuntu", old)      # el «04» es de las dos: no vale para decir que es la misma
        self.assertEqual((got["name"], got["options"]), (None, ["Ubuntu 22.04"]))
        new = [machine("Ubuntu 24.04", "Ubuntu24_LTS_64", "linux")]
        self.assertIsNone(one("u", "Ubuntu 22.04", "ubuntu", new)["name"])
        self.assertEqual(one("u", "Ubuntu 24.04", "ubuntu", old + new)["name"], "Ubuntu 24.04")
        self.assertEqual(one("u", "Ubuntu 24.04.3 LTS", "ubuntu", new)["name"], "Ubuntu 24.04")
        self.assertIsNone(one("d", "Debian 12", "debian", [machine("Debian 11", "Debian11_64", "linux")])["name"])

    def test_un_numero_de_orden_en_el_nombre_no_tapa_la_version_de_virtualbox(self):
        inv = [machine("VM1", "Windows10_64", "windows"), machine("VM2", "Ubuntu24_LTS_64", "linux")]
        self.assertEqual(one("win", "Windows 10/11", "windows", inv)["name"], "VM1")      # VirtualBox dice que es un 10
        self.assertEqual(one("u", "Ubuntu 24.04", "ubuntu", inv)["name"], "VM2")
        self.assertIsNone(one("win", "Windows 11", "windows", inv)["name"])
        self.assertIsNone(one("u", "Ubuntu 22.04", "ubuntu", inv)["name"])

    def test_nombres_pegados_y_en_minusculas(self):
        self.assertEqual(fleet._words("ubuntuserver"), {"ubuntu", "server"})
        self.assertEqual(fleet._words("WINSERVER2022"), {"windows", "server", "2022"})
        self.assertEqual(fleet._words("kalilinux"), {"kali", "linux"})
        self.assertEqual(fleet._words("Observer"), {"observer"})      # no es un «server»
        self.assertEqual(fleet._words("ubuntuweb"), {"ubuntuweb"})
        for name in ("ubuntuserver", "UBUNTUSERVER", "ubuntu-server", "Ubuntu_Server"):
            inv = [machine(name, "Ubuntu_64", "linux"), machine("W10", "Windows10_64", "windows")]
            self.assertIsNone(one("u", "Ubuntu", "ubuntu", inv)["name"], name)      # el de escritorio no es ese servidor
            self.assertEqual(one("s", "Ubuntu Server", "ubuntu-server", inv)["name"], name)
        inv = [machine("winserver", "Windows10_64", "windows"), machine("kalilinux", "Debian_64", "linux"),
               machine("debian", "Debian_64", "linux")]
        self.assertIsNone(one("w", "Windows", "windows", inv)["name"])
        self.assertEqual(one("k", "Kali Linux", "kali", inv)["name"], "kalilinux")

    def test_la_de_arranque_dual_no_se_elige_sola(self):
        dual = [INV[2]]      # «Dual Boot Ubuntu + W10»: no se sabe con cuál de los dos sistemas arranca
        for vid, label, system in [("w", "Windows 10", "windows"), ("w", "Windows", "windows"), ("u", "Ubuntu", "ubuntu"),
                                   ("w", "W10", "")]:
            got = one(vid, label, system, dual)
            self.assertEqual((got["name"], got["options"]), (None, ["Dual Boot Ubuntu + W10"]), label)
        self.assertEqual(one("d", "dual boot ubuntu + w10", "", dual)["name"], "Dual Boot Ubuntu + W10")      # por su nombre
        mixed = [machine("Metasploitable2 (Ubuntu)", "Ubuntu", "linux")]
        self.assertIsNone(one("u", "Ubuntu", "ubuntu", mixed)["name"])

    def test_una_etiqueta_que_habla_de_dos_sistemas_no_elige_sola(self):
        for label in ("Ubuntu + Windows 10", "Kali o Ubuntu", "Windows 10 (o Debian)"):
            got = one("x", label)
            self.assertIsNone(got["name"], (label, got))
            self.assertTrue(got["options"])
        self.assertEqual(one("x", "Kali o Ubuntu", "kali")["name"], KALI)      # el sistema del paso deshace la duda
        self.assertEqual(one("x", "Kali Linux")["name"], KALI)                 # «linux» no es un segundo sistema

    def test_sin_etiqueta_no_casa_con_un_nombre_sin_letras(self):
        inv = [machine("测试", "Ubuntu_64", "linux"), machine("Ubuntu A", "Ubuntu_64", "linux")]
        self.assertIsNone(one("vm1", "", "", inv)["name"])
        self.assertIsNone(one("x", "---", "", [machine("!!!", "Ubuntu_64", "linux"), *inv])["name"])
        self.assertEqual(one("x", None, None)["name"], None)
        self.assertEqual(fleet.match([{"id": "kali"}], INV)["kali"]["name"], KALI)      # sin etiqueta ni sistema: queda el id

    def test_un_sistema_mal_escrito_no_saca_las_de_otra_familia(self):
        for system in ("Windows 10", "WINDOWS", "win", "windows_10"):
            got = one("w", "Windows 10", system)
            self.assertEqual((got["name"], got["options"][-1]), ("Windows 10 client", "Windows server 2022"), system)
        for system in ("ubuntu server", "Ubuntu_Server", "UBUNTU-SERVER"):
            self.assertEqual(one("s", "El servidor", system)["name"], "UbuntuServer", system)
        got = one("p", "PC de l'alumne", "no-sé")      # un sistema que no dice nada: como si no lo hubieran puesto
        self.assertEqual((got["name"], len(got["options"])), (None, 8))

    def test_una_memoria_con_cosas_raras_no_rompe(self):
        for odd in (["x"], None, 7, {"a": 1}):
            self.assertEqual(one("k", "Kali Linux", "kali", memory={"kali linux": odd})["name"], KALI)

    def test_sin_maquinas_o_sin_pasos(self):
        self.assertEqual(fleet.match([], INV), {})
        self.assertEqual(one("k", "Kali", "kali", []), {"name": None, "options": [], "why": "Ninguna máquina libre encaja."})


class Memoria(ConVBoxDeMentira):
    def test_recordar_y_usar(self):
        self.assertEqual(fleet.memory(), {})
        fleet.remember("Kali  Línux", KALI)
        fleet.remember("Windows 10/11", "Hosting")
        self.assertEqual(fleet.memory(), {"kali linux": KALI, "windows 10 11": "Hosting"})
        got = fleet.match([need("win", "Windows 10/11", "windows")], INV, fleet.memory())
        self.assertEqual(got["win"]["name"], "Hosting")
        fleet.remember("windows 10/11", "Windows 10 client")      # cambiar de idea
        self.assertEqual(fleet.memory()["windows 10 11"], "Windows 10 client")

    def test_el_usuario_no_pisa_las_etiquetas_ni_al_reves(self):
        fleet.remember_user(KALI, "kali")
        fleet.remember("Kali Linux", KALI)
        fleet.remember_user("UbuntuServer", "alumne")
        saved = json.loads((fleet.MEM / "maquinas.json").read_text(encoding="utf-8"))
        self.assertEqual(saved, {"usuarios": {KALI: "kali", "UbuntuServer": "alumne"}, "etiquetas": {"kali linux": KALI}})

    def test_un_archivo_roto_no_molesta(self):
        self.use(box())
        fleet.MEM.mkdir(parents=True, exist_ok=True)
        for broken in ("{esto no es json", "[1, 2]", '{"etiquetas": null}', '{"etiquetas": [1, 2]}', '{"etiquetas": "x"}',
                       '{"etiquetas": {"a": ["x"], "b": 3}, "usuarios": 3}'):
            (fleet.MEM / "maquinas.json").write_text(broken, encoding="utf-8")
            self.assertEqual(fleet.memory(), {}, broken)
            fleet.remember("Kali", KALI)
            fleet.remember_user(KALI, "kali")
            self.assertEqual(fleet.memory(), {"kali": KALI}, broken)
            self.assertEqual(fleet.card(KALI)["user"], "kali", broken)

    def test_dos_hilos_apuntando_a_la_vez_no_pierden_nada(self):
        def many(fn, word):
            for i in range(40):
                fn(f"{word} {i}", "x")

        threads = [threading.Thread(target=many, args=(fleet.remember, "etiqueta")),
                   threading.Thread(target=many, args=(fleet.remember_user, "maquina"))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        saved = json.loads((fleet.MEM / "maquinas.json").read_text(encoding="utf-8"))
        self.assertEqual((len(saved["etiquetas"]), len(saved["usuarios"])), (40, 40))
        self.assertEqual([f.name for f in fleet.MEM.iterdir() if f.name.startswith("maquinas")], ["maquinas.json"])


class Power:
    """Un VBoxManage de mentira con una sola máquina que cambia de estado como la de verdad: startvm solo funciona si
    está apagada, y `controlvm poweroff` la apaga. `locked` = cuántos startvm fallan aún después de apagarla (VirtualBox
    tarda en soltar su sesión); `stuck` = no se deja apagar."""
    LOCKED = ("VBoxManage: error: The machine 'Hosting' is already locked by a session (or being locked or unlocked)\n"
              "VBoxManage: error: Details: code VBOX_E_INVALID_OBJECT_STATE (0x80bb0007), component MachineWrap")

    def __init__(self, state, locked=0, stuck=False):
        self.state, self.locked, self.stuck, self.asked = state, locked, stuck, []

    def __call__(self, *args, timeout=15):
        self.asked.append(args)
        if args[0] == "showvminfo":
            return True, f'name="{args[1]}"\nVMState="{self.state}"\n', ""
        if args[0] == "controlvm" and args[2:] == ("poweroff",) and not self.stuck:
            self.state = "poweroff"
            return True, "", "0%...10%...20%...30%...40%...50%...60%...70%...80%...90%...100%"
        if args[0] == "startvm" and self.state in ("poweroff", "saved", "aborted") and not self.locked:
            self.state = "running"
            return True, f'Waiting for VM "{args[1]}" to power on...\nVM "{args[1]}" has been successfully started.\n', ""
        if args[0] == "startvm" and self.state == "poweroff":
            self.locked -= 1
        return False, "", self.LOCKED

    def changes(self):
        """Lo que se le ha pedido que no sea solo mirar."""
        return [a for a in self.asked if a[0] != "showvminfo"]


class Encender(ConVBoxDeMentira):
    def test_cabe_o_no_cabe(self):
        names = ["Windows server 2022", "Hosting", "Ubuntu Client"]      # 4096 + 2048 apagadas; la tercera ya está en marcha
        with mock.patch.object(fleet, "_free_mb", return_value=4096 + 2048 + 2048):
            ok, why = fleet.ram_ok(names, INV)
            self.assertTrue(ok)
            self.assertIn("6,0 GB", why)
        with mock.patch.object(fleet, "_free_mb", return_value=4096 + 2048 + 2047):
            ok, why = fleet.ram_ok(names, INV)
            self.assertFalse(ok)
            for piece in ("«Windows server 2022»", "«Hosting»", "6,0 GB", "8,0 GB", "2,0 GB"):
                self.assertIn(piece, why)
            self.assertNotIn("Ubuntu Client", why)

    def test_las_que_ya_estan_en_marcha_no_cuentan(self):
        with mock.patch.object(fleet, "_free_mb", return_value=100):
            self.assertEqual(fleet.ram_ok(["Ubuntu Client", KALI], INV), (True, ""))
            self.assertEqual(fleet.ram_ok([], INV), (True, ""))
            # en pausa, arrancando o colgada ya tiene cogida su memoria: volver a encender la colgada no pide más
            for state in ("paused", "starting", "restoring", "gurumeditation"):
                self.assertEqual(fleet.ram_ok(["Windows server 2022"], [{**INV[0], "state": state}]), (True, ""), state)
            for state in ("poweroff", "saved", "aborted", "aborted-saved"):
                self.assertFalse(fleet.ram_ok(["Windows server 2022"], [{**INV[0], "state": state}])[0], state)

    def test_si_no_se_sabe_la_memoria_libre_no_se_estorba(self):
        with mock.patch.object(fleet, "_free_mb", return_value=None):
            self.assertEqual(fleet.ram_ok(["Hosting"], INV), (True, ""))

    def test_memoria_libre_del_ordenador(self):
        text = "MemTotal:       32127304 kB\nMemFree:          990212 kB\nMemAvailable:    7048012 kB\nBuffers:  1 kB\n"
        with mock.patch.object(fleet.Path, "read_text", return_value=text):
            self.assertEqual(fleet._free_mb(), 6882)
        with mock.patch.object(fleet.Path, "read_text", return_value="otra cosa"):
            self.assertIsNone(fleet._free_mb())
        with mock.patch.object(fleet.Path, "read_text", side_effect=OSError):
            self.assertIsNone(fleet._free_mb())

    def test_encender_con_ventana(self):
        for state in ("poweroff", "saved", "aborted"):
            fake = self.use(Power(state))
            self.assertEqual(fleet.start("Hosting"), (True, "He encendido «Hosting»."), state)
            self.assertEqual(fake.changes(), [("startvm", "Hosting", "--type", "gui")])
            self.assertEqual(fake.state, "running")

    def test_la_que_ya_esta_encendida_no_se_toca(self):
        for state in ("running", "paused", "starting", "restoring"):
            fake = self.use(Power(state))
            self.assertEqual(fleet.start("Hosting"), (True, "«Hosting» ya estaba encendida."), state)
            self.assertEqual(fake.changes(), [])

    def test_la_que_se_ha_colgado_se_apaga_y_se_vuelve_a_encender(self):
        fake = self.use(Power("gurumeditation"))
        self.assertEqual(fleet.start("Hosting"),
                         (True, "«Hosting» se había quedado colgada: la he apagado y la he vuelto a encender."))
        self.assertEqual(fake.changes(), [("controlvm", "Hosting", "poweroff"), ("startvm", "Hosting", "--type", "gui")])
        self.assertEqual(fake.state, "running")

    def test_tras_apagar_la_colgada_espera_a_que_virtualbox_la_suelte(self):
        fake = self.use(Power("gurumeditation", locked=2))      # las dos primeras veces aún dice «already locked by a session»
        with mock.patch.object(fleet.time, "sleep") as sleep:
            self.assertTrue(fleet.start("Hosting")[0])
        self.assertEqual([c[0] for c in fake.changes()], ["controlvm", "startvm", "startvm", "startvm"])
        self.assertEqual(sleep.call_count, 2)

    def test_si_la_colgada_no_se_deja_apagar_lo_dice_y_no_insiste_sin_fin(self):
        fake = self.use(Power("gurumeditation", stuck=True))
        with mock.patch.object(fleet.time, "sleep"):
            ok, why = fleet.start("Hosting")
        self.assertFalse(ok)
        self.assertIn("«Hosting»", why)
        self.assertIn("colgada", why)
        self.assertIn("already locked by a session", why)
        self.assertEqual([c[0] for c in fake.changes()].count("controlvm"), 1)
        self.assertLessEqual(len(fake.changes()), 5)

    def test_solo_se_apaga_la_que_esta_colgada(self):
        for state in ("running", "paused", "poweroff", "saved", "aborted", "starting", "stopping", "saving", ""):
            fake = self.use(Power(state))
            with mock.patch.object(fleet.time, "sleep"):
                fleet.start("Hosting")
            self.assertNotIn("controlvm", [c[0] for c in fake.changes()], state)

    def test_si_no_se_enciende_dice_por_que(self):
        fake = self.use(Box({}))
        self.assertEqual(fleet.start("X"), (False, "No he podido encender «X»: Could not find a registered machine named 'X'"))
        self.assertEqual([a[0] for a in fake.asked], ["showvminfo", "startvm"])      # una vez, sin insistir

    def test_las_unicas_ordenes_que_cambian_algo_estan_en_start(self):
        source = inspect.getsource(fleet)
        orders = set(re.findall(r'_vbox\(\s*"(\w+)"(?:,\s*"(\w+)")?', source))
        self.assertEqual(orders, {("list", "vms"), ("list", "ostypes"), ("showvminfo", ""), ("guestproperty", "enumerate"),
                                  ("dhcpserver", "findlease"), ("startvm", ""), ("controlvm", "")})
        rest = source.replace(inspect.getsource(fleet.start), "")
        for order in ("startvm", "controlvm", "modifyvm", "putscancode", "putMouse", "putKey"):
            self.assertNotIn(order, rest, order)
        self.assertEqual(inspect.getsource(fleet.start).count("controlvm"), 1)

    def test_si_virtualbox_se_cuelga_al_encender_no_se_cuelga_la_app(self):
        with mock.patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("VBoxManage", 90)) as run:
            ok, why = fleet.start("X")
        self.assertEqual(run.call_args.args[0], ["VBoxManage", "startvm", "X", "--type", "gui"])
        self.assertEqual(run.call_args.kwargs["timeout"], 90)
        self.assertEqual((ok, why), (False, "No he podido encender «X»: VirtualBox no ha contestado a tiempo"))

    def test_sin_virtualbox_instalado_lo_dice_en_cristiano(self):
        with mock.patch.object(subprocess, "run", side_effect=FileNotFoundError(2, "No such file or directory", "VBoxManage")):
            self.assertEqual(fleet.start("X"), (False, "No he podido encender «X»: no encuentro VirtualBox en este ordenador"))


class Ficha(ConVBoxDeMentira):
    def test_windows_con_guest_additions(self):
        self.use(box())
        self.assertEqual(fleet.card("Windows 10 client"), {
            "name": "Windows 10 client", "family": "windows", "ostype": "Windows10_64", "system": "Windows 10",
            "screen": (1280, 800), "ips": ["10.10.10.70", "192.168.56.20"],      # la tarjeta caída no cuenta
            "additions": True, "user": "alumne", "layout": None})

    def test_el_usuario_se_recuerda_para_cuando_no_haya_sesion(self):
        fake = self.use(box())
        fleet.card("Windows 10 client")
        fake.answers[("guestproperty", "enumerate", "Windows 10 client")] = PROPS_NONE
        got = fleet.card("Windows 10 client")
        self.assertEqual((got["user"], got["additions"], got["ips"]), ("alumne", False, []))
        self.assertEqual(fleet.memory(), {})      # y eso no toca las etiquetas

    def test_sin_guest_additions_la_direccion_sale_del_dhcp(self):
        fake = self.use(box(**{"dhcpserver|findlease|--network=Lab": LEASE.format("acked")}))
        got = fleet.card("UbuntuServer")
        self.assertEqual(got, {"name": "UbuntuServer", "family": "linux", "ostype": "Ubuntu25_64",
                               "system": "Ubuntu Server (consola de texto)", "screen": (1280, 800), "ips": ["10.10.10.104"],
                               "additions": False, "user": None, "layout": None})
        self.assertIn(("dhcpserver", "findlease", "--network=Lab", "--mac-address=080027AAAA02"), fake.asked)
        self.assertIn(("dhcpserver", "findlease", "--network=interna", "--mac-address=080027AAAA03"), fake.asked)      # todas

    def test_una_concesion_caducada_no_vale(self):
        self.use(box(**{"dhcpserver|findlease": LEASE.format("expired")}))
        self.assertEqual(fleet.card("UbuntuServer")["ips"], [])

    def test_apagada(self):
        fake = self.use(box(**{"dhcpserver|findlease": LEASE.format("acked")}))
        got = fleet.card(KALI)
        self.assertEqual((got["system"], got["ostype"], got["family"], got["screen"], got["ips"]),
                         ("Kali Linux", "Debian_64", "linux", None, []))
        self.assertFalse([a for a in fake.asked if a[0] == "dhcpserver"])      # a una apagada no se le busca dirección

    def test_teclado_y_usuario_de_la_memoria(self):
        self.use(box())
        fleet.MEM.mkdir(parents=True, exist_ok=True)
        (fleet.MEM / "teclados.json").write_text(json.dumps({"UbuntuServer": "us", KALI: "dvorak"}), encoding="utf-8")
        fleet.remember_user("UbuntuServer", "alumne")
        got = fleet.card("UbuntuServer")
        self.assertEqual((got["layout"], got["user"]), ("us", "alumne"))
        self.assertIsNone(fleet.card(KALI)["layout"])      # un teclado que la app no conoce no se da por bueno

    def test_con_la_conexion_abierta_la_pantalla_es_la_de_ahora(self):
        self.use(box())
        vm = FakeVM(size=(1920, 1080))
        self.assertEqual(fleet.card("Windows 10 client", vm)["screen"], (1920, 1080))
        self.assertEqual(vm.bad, [])

    def test_si_la_conexion_falla_la_pantalla_es_la_que_dice_virtualbox(self):
        self.use(box())
        for vm in (FakeVM(broken=True), FakeVM(size=(0, 0))):      # la máquina se acaba de apagar o aún no tiene pantalla
            self.assertEqual(fleet.card("Windows 10 client", vm)["screen"], (1280, 800))
            self.assertEqual(vm.bad, [])
        self.assertIsNone(fleet.card(KALI, FakeVM(broken=True))["screen"])

    def test_sistema_dicho_para_personas(self):
        for name, desc, ostype, family, props, expected in [
                ("Ubuntu Client", "Ubuntu 24.04 LTS (Noble Numbat) (64-bit)", "Ubuntu24_LTS_64", "linux", {},
                 "Ubuntu de escritorio"),
                ("Pruebas", "Ubuntu (64-bit)", "Ubuntu_64", "linux", {}, "Ubuntu de escritorio"),
                ("Servidor web", "Ubuntu (64-bit)", "Ubuntu_64", "linux", {}, "Ubuntu Server (consola de texto)"),
                ("Metasploitable2", "Ubuntu (32-bit)", "Ubuntu", "linux", {}, "Metasploitable"),
                ("Pentest", "Debian (64-bit)", "Debian_64", "linux",
                 {"/VirtualBox/GuestInfo/OS/Release": "6.19.14+kali-amd64"}, "Kali Linux"),
                ("Base de datos", "Debian (64-bit)", "Debian_64", "linux", {}, "Debian"),
                ("Windows server 2022", "Windows Server 2022 (64-bit)", "Windows2022_64", "windows", {}, "Windows Server 2022"),
                ("Hosting", "Windows 10 (64-bit)", "Windows10_64", "windows",
                 {"/VirtualBox/GuestInfo/OS/Product": "Windows 11"}, "Windows 11"),
                ("Router", "FreeBSD (64-bit)", "FreeBSD_64", "other", {}, "FreeBSD")]:
            self.assertEqual(fleet._system(name, desc, ostype, family, props), expected, name)

    def test_una_maquina_que_no_existe_da_una_ficha_vacia(self):
        self.use(box())
        self.assertEqual(fleet.card("No existe"), {"name": "No existe", "family": "other", "ostype": "", "system": "",
                                                   "screen": None, "ips": [], "additions": False, "user": None, "layout": None})


# ---------------------------------------------------------------- latido

class FakeVM:
    """Una máquina de mentira que apunta lo que le piden. Pedirle algo que no sea move o size queda apuntado en `bad`."""

    def __init__(self, size=(1280, 800), pointer=None, last_input=0.0, busy=None, broken=False):
        self.name, self.pointer, self.last_input = "de mentira", pointer, last_input
        self.calls, self.bad, self.unlocked = [], [], 0
        self._size, self._busy, self._broken = size, busy, broken

    def size(self):
        self.calls.append(("size",))
        if self._broken:
            raise RuntimeError("la máquina está apagada")
        return self._size

    def move(self, x, y):
        self.calls.append(("move", x, y))
        if self._busy and not self._busy.locked():
            self.unlocked += 1

    def __getattr__(self, attr):      # teclas, clics o cualquier otra cosa
        self.__dict__.setdefault("bad", []).append(attr)
        raise AttributeError(attr)

    def moves(self):
        return [c[1:] for c in self.calls if c[0] == "move"]


def until(done, seconds=5.0):
    """Espera (poco) a que pase algo en otro hilo."""
    end = time.time() + seconds
    while not done() and time.time() < end:
        time.sleep(0.005)
    return done()


class Latido(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(fleet, "PAUSE", 0.0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def beat(self, vm, **kw):
        """Un latido suelto, sin hilo."""
        heart = fleet.Heartbeat(**kw)
        heart.watch(vm)
        heart._beat(heart._vms[id(vm)])
        return heart

    def test_va_a_un_punto_vecino_y_vuelve_a_donde_estaba(self):
        vm = FakeVM(pointer=(600, 400))
        self.beat(vm)
        self.assertEqual(vm.moves(), [(648, 414), (600, 400)])
        self.assertEqual((vm.bad, vm.pointer, vm.last_input), ([], (600, 400), 0.0))      # ni teclas ni clics; no le cambia nada

    def test_junto_al_borde_no_se_sale_de_la_pantalla(self):
        for pointer, first in [((1270, 400), (1222, 414)), ((600, 795), (648, 781)), ((1279, 799), (1231, 785)),
                               ((1231, 785), (1279, 799))]:
            vm = FakeVM(pointer=pointer)
            self.beat(vm)
            self.assertEqual(vm.moves(), [first, pointer])

    def test_sin_saber_donde_esta_el_raton(self):
        vm = FakeVM()
        self.beat(vm)
        self.assertEqual(vm.moves(), [(640, 496), (688, 510)])
        small = FakeVM(size=(720, 400))
        self.beat(small)
        self.assertEqual(small.moves(), [(360, 248), (408, 262)])

    def test_dos_puntos_distintos_y_separados(self):
        for vm in (FakeVM(), FakeVM(pointer=(3, 3)), FakeVM(pointer=(1279, 799)), FakeVM(size=(640, 480), pointer=(639, 479))):
            self.beat(vm)
            (ax, ay), (bx, by) = vm.moves()
            self.assertEqual((abs(ax - bx), abs(ay - by)), (48, 14))
            for x, y in vm.moves():
                self.assertTrue(0 <= x < vm._size[0] and 0 <= y < vm._size[1])

    def test_si_la_pantalla_ha_encogido_el_punto_recordado_ya_no_vale(self):
        for size, pointer in [((1189, 781), (2000, 1200)), ((640, 480), (1000, 100)), ((1280, 800), (1280, 800)),
                              ((1280, 800), (-5, 300)), ((1280, 800), (300, 800))]:
            vm = FakeVM(size=size, pointer=pointer)      # la app dejó el ratón ahí cuando la ventana era más grande
            self.beat(vm)
            (ax, ay), (bx, by) = vm.moves()
            self.assertEqual((abs(ax - bx), abs(ay - by)), (48, 14))
            for x, y in vm.moves():
                self.assertTrue(0 <= x < size[0] and 0 <= y < size[1], (size, pointer, vm.moves()))
            self.assertEqual(vm.pointer, pointer)

    def test_no_molesta_a_la_que_la_app_acaba_de_usar(self):
        vm = FakeVM(last_input=time.time() - 10)
        heart = self.beat(vm, every=50)
        self.assertEqual(vm.calls, [])
        vm.last_input = time.time() - 51
        heart._beat(heart._vms[id(vm)])
        self.assertEqual(len(vm.moves()), 2)
        self.assertLess(vm.last_input, time.time() - 50)      # el latido no cuenta como uso de la app
        heart._beat(heart._vms[id(vm)])                       # y no repite hasta que vuelve a tocar
        self.assertEqual(len(vm.moves()), 2)

    def test_no_actua_con_el_cerrojo_cogido(self):
        busy = threading.Lock()
        vm = FakeVM(pointer=(100, 100), busy=busy)
        with busy:
            heart = self.beat(vm, busy=busy)
            self.assertEqual(vm.calls, [])
            heart._beat(heart._vms[id(vm)])
            self.assertEqual(vm.calls, [])
        heart._beat(heart._vms[id(vm)])      # libre: ahora sí, y con el cerrojo cogido mientras mueve
        self.assertEqual((len(vm.moves()), vm.unlocked), (2, 0))
        self.assertFalse(busy.locked())

    def test_pide_el_cerrojo_sin_esperar_y_solo_suelta_el_que_ha_cogido(self):
        class Lock:      # un cerrojo de mentira que apunta cómo se lo piden
            def __init__(self, free):
                self.free, self.asked, self.released = free, [], 0

            def acquire(self, blocking=True, timeout=-1):
                self.asked.append((blocking, timeout))
                return self.free

            def release(self):
                self.released += 1

        for free in (False, True):
            lock, vm = Lock(free), FakeVM()
            self.beat(vm, busy=lock)
            self.assertEqual((lock.asked, lock.released, len(vm.moves())), ([(False, -1)], int(free), 2 * free))

    def test_un_cerrojo_que_vale_falso_tambien_se_respeta(self):
        class Lock:      # un cerrojo hecho a mano que, preguntado como sí o no, dice «no»
            tried = 0

            def __bool__(self):
                return False

            def acquire(self, blocking=True):
                self.tried += 1
                return False

            def release(self):
                raise AssertionError("no lo había cogido")

        lock, vm = Lock(), FakeVM()
        self.beat(vm, busy=lock)
        self.assertEqual((vm.calls, lock.tried), ([], 1))

    def test_si_el_motor_ha_tecleado_justo_antes_de_soltar_el_cerrojo_no_late(self):
        vm = FakeVM(pointer=(100, 100))

        class Lock:      # el motor usa la máquina mientras el latido está pidiendo el cerrojo, y lo suelta
            released = 0

            def acquire(self, blocking=True):
                vm.last_input = time.time()
                return True

            def release(self):
                self.released += 1

        lock = Lock()
        self.beat(vm, busy=lock, every=50)
        self.assertEqual((vm.calls, lock.released), ([], 1))

    def test_suelta_el_cerrojo_aunque_la_maquina_falle(self):
        busy = threading.Lock()
        heart = fleet.Heartbeat(busy=busy)
        vm = FakeVM(broken=True)
        heart.watch(vm)
        with self.assertRaises(RuntimeError):
            heart._beat(heart._vms[id(vm)])
        self.assertFalse(busy.locked())
        heart._beat(heart._vms[id(vm)])      # y no insiste hasta el siguiente turno
        self.assertEqual(vm.calls, [("size",)])

    def test_una_maquina_sin_pantalla_no_recibe_nada(self):
        vm = FakeVM(size=(0, 0))
        self.beat(vm)
        self.assertEqual(vm.moves(), [])

    def test_el_hilo_espera_al_motor_y_late_cuando_puede(self):
        class Busy:      # el cerrojo del motor, contando las veces que el latido lo pide sin esperar
            def __init__(self):
                self.lock, self.tried = threading.Lock(), 0

            def acquire(self, blocking=True):
                self.tried += not blocking
                return self.lock.acquire(blocking)

            def release(self):
                self.lock.release()

            def locked(self):
                return self.lock.locked()

        busy = Busy()
        vm = FakeVM(pointer=(200, 300), busy=busy)
        heart = fleet.Heartbeat(busy=busy, every=0.02)
        heart.watch(vm)
        busy.acquire()      # el motor está haciendo un paso
        heart.start()
        try:
            self.assertTrue(until(lambda: busy.tried >= 5))      # lo ha intentado varias veces…
            self.assertEqual(vm.calls, [])                       # …y no ha hecho nada
            busy.release()
            self.assertTrue(until(lambda: len(vm.moves()) >= 4))      # late una y otra vez
        finally:
            heart.stop()
            heart.join(5)
        self.assertFalse(heart.is_alive())
        self.assertEqual((vm.bad, vm.unlocked), ([], 0))
        self.assertEqual({c[0] for c in vm.calls}, {"size", "move"})
        self.assertEqual(set(vm.moves()), {(248, 314), (200, 300)})
        self.assertTrue(busy.acquire(blocking=False))

    def test_una_maquina_rota_no_tumba_el_hilo_ni_deja_sin_latido_a_las_demas(self):
        broken, good = FakeVM(broken=True), FakeVM()
        heart = fleet.Heartbeat(every=0.02)
        heart.watch(broken)
        heart.watch(good)
        heart.start()
        try:
            self.assertTrue(until(lambda: len(broken.calls) >= 2 and len(good.moves()) >= 4))
            self.assertTrue(heart.is_alive())
            heart.unwatch(good)      # dejar de vigilarla
            turns = len(broken.calls)      # la rota va delante en cada vuelta del hilo: sirve para contarlas
            self.assertTrue(until(lambda: len(broken.calls) >= turns + 2))      # la vuelta que estaba a medias ya ha acabado
            seen = len(good.calls)
            self.assertTrue(until(lambda: len(broken.calls) >= turns + 4))
            self.assertEqual(len(good.calls), seen)
        finally:
            heart.stop()
            heart.join(5)
        self.assertFalse(heart.is_alive())
        self.assertEqual(good.bad + broken.bad, [])

    def test_vigilar_dos_veces_no_duplica(self):
        heart, vm = fleet.Heartbeat(), FakeVM()
        heart.watch(vm)
        heart.watch(vm)
        self.assertEqual(len(heart._vms), 1)
        heart.unwatch(vm)
        heart.unwatch(vm)
        self.assertEqual(heart._vms, {})

    def test_con_la_maquina_de_hoy_que_aun_no_dice_donde_esta_el_raton(self):
        class Old:      # vm.VM todavía no tiene pointer ni last_input
            def __init__(self):
                self.calls = []

            def size(self):
                return 1280, 800

            def move(self, x, y):
                self.calls.append((x, y))

        vm = Old()
        self.beat(vm)
        self.assertEqual(vm.calls, [(640, 496), (688, 510)])


class Despertar(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(fleet, "PAUSE", 0.0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_barrido_amplio_y_vuelta(self):
        vm = FakeVM(size=(1189, 781), pointer=(900, 60))
        fleet.wake(vm)
        moves = vm.moves()
        self.assertEqual((len(moves), moves[-1]), (9, (900, 60)))
        sweep = moves[:8]
        for (ax, ay), (bx, by) in zip(sweep, sweep[1:]):
            self.assertEqual((bx - ax, by - ay), (90, 20))
        self.assertGreater(sweep[-1][0] - sweep[0][0], 600)
        for x, y in sweep:
            self.assertTrue(0 < x < 1189 and 0 < y < 781)
        self.assertEqual(vm.bad, [])
        self.assertEqual({c[0] for c in vm.calls}, {"size", "move"})

    def test_sin_puntero_conocido_no_vuelve_a_ningun_sitio(self):
        for vm in (FakeVM(), FakeVM(size=(1189, 781), pointer=(2000, 1200))):      # o conocido pero ya fuera de la pantalla
            fleet.wake(vm)
            self.assertEqual(len(vm.moves()), 8)

    def test_en_una_pantalla_pequena_no_se_sale(self):
        vm = FakeVM(size=(640, 480))
        fleet.wake(vm)
        sweep = vm.moves()
        self.assertEqual(len(set(sweep)), 8)      # ocho puntos distintos
        for x, y in sweep:
            self.assertTrue(0 < x < 640 and 0 < y < 480)

    def test_sin_pantalla_no_hace_nada(self):
        vm = FakeVM(size=(0, 0), pointer=(5, 5))
        fleet.wake(vm)
        self.assertEqual(vm.moves(), [])


if __name__ == "__main__":
    unittest.main()
