"""Pruebas de vbox.py (crear y cambiar máquinas de VirtualBox) con la VirtualBox de mentira de testkit_vbox.py.

Aquí NO se toca VirtualBox de verdad: `vbox._vbox` está sustituida por `VirtualBoxFalsa`, que falla si recibe una orden
que no entiende, y el cerrojo de pruebas revienta si alguien llegase a la de verdad. La carpeta personal y la de
máquinas son temporales.

    .venv/bin/python -m unittest tests_vbox -v
"""
import testkit  # noqa: F401
import ast
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import fleet
import pc
import vbox
import vm
from testkit_vbox import VirtualBoxFalsa

VBOX_REAL = vbox._vbox            # (la de verdad, para probar la puerta y el cerrojo con subprocess fingido)
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
SIN_IGUAL = {"--register", "--default", "--enable", "--readonly", "--automount", "--transient", "--live", "--delete",
             "--dry-run", "--ovf20", "--manifest"}


class Base(unittest.TestCase):
    def setUp(self):
        self.raiz = Path(tempfile.mkdtemp(prefix="vbox-"))
        self.addCleanup(shutil.rmtree, str(self.raiz), True)
        self.casa = self.raiz / "casa"
        (self.casa / "practiques").mkdir(parents=True)
        p = mock.patch.dict(os.environ, {"HOME": str(self.casa), "SCRIPTS_ASIX_OUT": str(self.casa / "practiques")})
        p.start()
        self.addCleanup(p.stop)
        self.vb = VirtualBoxFalsa(self.casa / "VirtualBox VMs").instalar(self)
        self.u = self.vb.maquina("UbuntuSrv")
        self.m = self.vb.maquinas[self.u]

    def hacer(self, op, idioma="es", textos=None, **datos):
        datos.setdefault("maquina", "UbuntuSrv")
        return vbox.hacer(op, datos, idioma, textos)

    def sin_cambios(self):
        self.assertEqual(self.vb.cambios(), [])

    def assertHecho(self, r):
        self.assertEqual(r["estado"], "hecho", r["texto"])
        self.assertTrue(r["ok"])
        self.assertIn("comprobado", r["texto"])

    def iso(self, nombre="ubuntu.iso"):
        (self.casa / "isos").mkdir(exist_ok=True)
        ruta = self.casa / "isos" / nombre
        ruta.write_bytes(b"iso")
        return str(ruta)


# ---------------------------------------------------------------- la forma del resultado y la tabla


class Forma(Base):
    def test_siempre_las_mismas_claves(self):
        for r in (self.hacer("memoria", memoria=4096), self.hacer("consultar"), self.hacer("memoria", memoria="mucha"),
                  vbox.hacer("no_existe"), self.hacer("memoria", maquina="NoHay", memoria=1024),
                  vbox.previsto("cpus", {"maquina": "UbuntuSrv", "cpus": 2}), vbox.hacer("estado", None)):
            self.assertEqual(tuple(r), vbox.CLAVES)
            self.assertIn(r["estado"], vbox.ESTADOS)

    def test_operacion_que_no_esta_en_la_lista(self):
        r = vbox.hacer("unattended", {"maquina": "UbuntuSrv"})
        self.assertEqual(r["estado"], "no_permitido")
        self.assertIn("memoria", r["texto"])          # dice las que hay
        self.sin_cambios()

    def test_la_tabla_esta_completa(self):
        self.assertEqual(set(vbox.OPS), set(vbox._HACER))
        for op, o in vbox.OPS.items():
            self.assertIn(o.nivel, (0, 1, 2), op)
            self.assertIn(o.necesita, ("cualquiera", "apagada", "encendida", "pausada", "guardada", "nueva", "ninguna"), op)
            self.assertGreater(o.tope, 0, op)
        for op in ("restaurar", "borrar_instantanea", "apagar_forzado", "descartar_estado", "quitar_disco", "borrar_disco",
                   "borrar", "reiniciar"):
            self.assertEqual(vbox.OPS[op].nivel, 2, op)
        self.assertEqual(vbox.nivel("borrar", {"modo": "lista"}), 1)
        self.assertEqual(vbox.nivel("memoria"), 1)
        self.assertEqual(vbox.nivel("consultar"), 0)
        self.assertNotIn("unattended", vbox.OPS)      # instalar el sistema solo pide la contraseña en la orden: no

    def test_nunca_lanza(self):
        with mock.patch.object(vbox, "_info", side_effect=RuntimeError("roto")):
            r = self.hacer("memoria", memoria=4096)
        self.assertEqual(r["estado"], "error")
        self.assertIn("inesperado", r["texto"])


# ---------------------------------------------------------------- órdenes exactas (con «=» y con el UUID)


class Ordenes(Base):
    def test_memoria(self):
        r = self.hacer("memoria", memoria=4096)
        self.assertHecho(r)
        self.assertEqual(self.vb.cambios(), [("modifyvm", self.u, "--memory=4096")])
        self.assertIn("Memoria de «UbuntuSrv»: 2048 MB → 4096 MB", r["texto"])
        self.assertEqual((r["antes"], r["ahora"]), ("2048 MB", "4096 MB"))
        self.assertEqual(r["orden"], "VBoxManage modifyvm UbuntuSrv --memory=4096")      # se enseña con el nombre
        self.assertEqual(self.m["memoria"], 4096)

    def test_memoria_en_gb(self):
        self.assertHecho(self.hacer("memoria", memoria="4 GB"))
        self.assertEqual(self.vb.cambios(), [("modifyvm", self.u, "--memory=4096")])

    def test_cpus_video_arranque(self):
        self.assertHecho(self.hacer("cpus", cpus=2))
        self.assertHecho(self.hacer("video", valor=64))
        self.assertHecho(self.hacer("arranque", valor="dvd, disco"))
        self.assertEqual(self.vb.cambios(), [("modifyvm", self.u, "--cpus=2"), ("modifyvm", self.u, "--vram=64"),
                                             ("modifyvm", self.u, "--boot1=dvd", "--boot2=disk", "--boot3=none", "--boot4=none")])

    def test_portapapeles_apagada_y_encendida(self):
        self.assertHecho(self.hacer("portapapeles", modo="bidireccional"))
        self.assertEqual(self.vb.cambios(), [("modifyvm", self.u, "--clipboard-mode=bidirectional",
                                              "--drag-and-drop=bidirectional")])
        u2 = self.vb.maquina("PC-W11", estado="running", additions=True)
        r = self.hacer("portapapeles", maquina="PC-W11", modo="hosttoguest")
        self.assertHecho(r)
        self.assertIn("el cambio se nota ya", r["texto"])
        self.assertEqual(self.vb.cambios()[1:], [("controlvm", u2, "clipboard", "mode", "hosttoguest"),
                                                 ("controlvm", u2, "draganddrop", "hosttoguest")])

    def test_portapapeles_sin_guest_additions_lo_avisa(self):
        self.assertIn("Guest Additions", self.hacer("portapapeles", modo="bidirectional")["texto"])

    def test_raton_tableta_usb_con_su_controladora(self):
        r = vbox.raton_tableta("UbuntuSrv")
        self.assertHecho(r)
        self.assertEqual(self.vb.cambios(), [("modifyvm", self.u, "--mouse=usbtablet", "--usb-ohci=on")])
        self.assertEqual(vbox.raton_tableta("UbuntuSrv")["estado"], "ya_estaba")

    def test_red_interna(self):
        r = self.hacer("red", adaptador=2, tipo="red interna", red="RedClase")
        self.assertHecho(r)
        self.assertEqual(self.vb.cambios(), [("modifyvm", self.u, "--nic2=intnet", "--intnet2=RedClase")])
        self.assertIn("Adaptador 2 de «UbuntuSrv»: sin red → red interna «RedClase»", r["texto"])

    def test_red_de_cada_tipo(self):
        self.vb.natnet("RedNatClase", "10.0.10.0/24")
        self.vb.red_solo_anfitrion("vboxnet0")
        self.assertHecho(self.hacer("red", adaptador=1, tipo="puente"))
        self.assertHecho(self.hacer("red", adaptador=2, tipo="solo anfitrion", red="vboxnet0"))
        self.assertHecho(self.hacer("red", adaptador=3, tipo="natnetwork", red="RedNatClase"))
        self.assertHecho(self.hacer("red", adaptador=4, tipo="nat"))
        self.assertHecho(self.hacer("red", adaptador=4, tipo="ninguno"))
        self.assertEqual(self.vb.cambios(), [
            ("modifyvm", self.u, "--nic1=bridged", "--bridge-adapter1=eth0"),
            ("modifyvm", self.u, "--nic2=hostonly", "--host-only-adapter2=vboxnet0"),
            ("modifyvm", self.u, "--nic3=natnetwork", "--nat-network3=RedNatClase"),
            ("modifyvm", self.u, "--nic4=nat"), ("modifyvm", self.u, "--nic4=none")])

    def test_red_encendida_en_caliente_y_reenchufa_el_cable(self):
        u2 = self.vb.maquina("PC-W11", estado="running", nics={1: ("nat", ""), 2: ("nat", "")})
        r = self.hacer("red", maquina="PC-W11", adaptador=2, tipo="intnet", red="RedClase")
        self.assertHecho(r)
        self.assertEqual(self.vb.cambios(), [("controlvm", u2, "nic2", "intnet", "RedClase"),
                                             ("controlvm", u2, "setlinkstate2", "off"), ("controlvm", u2, "setlinkstate2", "on")])

    def test_red_encendida_que_estaba_sin_adaptador_necesita_apagarla(self):
        self.vb.maquina("PC-W11", estado="running")
        r = self.hacer("red", maquina="PC-W11", adaptador=3, tipo="nat")
        self.assertEqual((r["estado"], r["necesita"]), ("necesita_apagada", "apagar"))
        self.sin_cambios()

    def test_cable_mac_promiscuo(self):
        self.assertHecho(self.hacer("cable", adaptador=1, valor="desconectado"))
        r = self.hacer("mac", adaptador=1)
        self.assertHecho(r)
        self.assertHecho(self.hacer("mac", adaptador=1, valor="08:00:27:AA:BB:CC"))
        self.assertHecho(self.hacer("promiscuo", adaptador=1, modo="allow-vms"))
        self.assertEqual(self.vb.cambios(), [("modifyvm", self.u, "--cable-connected1=off"),
                                             ("modifyvm", self.u, "--mac-address1=auto"),
                                             ("modifyvm", self.u, "--mac-address1=080027AABBCC"),
                                             ("modifyvm", self.u, "--nic-promisc1=allow-vms")])
        self.assertEqual(self.m["nics"][1]["promisc"], "allow-vms")

    def test_cable_y_promiscuo_en_marcha(self):
        u2 = self.vb.maquina("PC-W11", estado="running")
        self.assertHecho(self.hacer("cable", maquina="PC-W11", adaptador=1, valor=False))
        self.assertHecho(self.hacer("promiscuo", maquina="PC-W11", adaptador=1, modo="todo"))
        self.assertEqual(self.vb.cambios(), [("controlvm", u2, "setlinkstate1", "off"),
                                             ("controlvm", u2, "nicpromisc1", "allow-all")])

    def test_regla_de_puertos(self):
        r = self.hacer("puerto", nombre="ssh", puerto_pc=2222, puerto_maquina=22)
        self.assertHecho(r)
        self.assertEqual(self.vb.cambios(), [("modifyvm", self.u, "--nat-pf1=ssh,tcp,127.0.0.1,2222,,22")])
        self.assertIn("ssh -p 2222 usuario@127.0.0.1", r["texto"])
        self.assertHecho(self.hacer("quitar_puerto", nombre="ssh"))
        self.assertEqual(self.vb.cambios()[1], ("modifyvm", self.u, "--nat-pf1=delete", "ssh"))
        self.assertEqual(self.m["nics"][1]["reglas"], [])

    def test_regla_de_puertos_en_marcha(self):
        u2 = self.vb.maquina("PC-W11", estado="running")
        self.assertHecho(self.hacer("puerto", maquina="PC-W11", nombre="rdp", puerto_pc=3390, puerto_maquina=3389))
        self.assertHecho(self.hacer("quitar_puerto", maquina="PC-W11", nombre="rdp"))
        self.assertEqual(self.vb.cambios(), [("controlvm", u2, "natpf1", "rdp,tcp,127.0.0.1,3390,,3389"),
                                             ("controlvm", u2, "natpf1delete", "rdp")])

    def test_disco_nuevo(self):
        r = self.hacer("disco_nuevo", gb=10)
        self.assertHecho(r)
        carpeta = os.path.realpath(self.casa / "VirtualBox VMs" / "UbuntuSrv")
        archivo = os.path.join(carpeta, "UbuntuSrv-disco2.vdi")
        self.assertEqual(self.vb.cambios(), [
            ("storagectl", self.u, "--name", "SATA", "--portcount", "3"),      # (storagectl: «--opción valor»)
            ("createmedium", "disk", f"--filename={archivo}", "--size=10240", "--format=VDI", "--variant=Standard"),
            ("storageattach", self.u, "--storagectl=SATA", "--port=2", "--device=0", "--type=hdd", f"--medium={archivo}")])
        self.assertIn("~/VirtualBox VMs/UbuntuSrv/UbuntuSrv-disco2.vdi", r["texto"])

    def test_iso_sacarla_y_guest_additions(self):
        iso = self.iso()
        self.assertHecho(self.hacer("iso", textos=[f"ponle la ISO {iso}"], ruta=iso))
        self.assertHecho(self.hacer("sacar_iso"))
        self.assertHecho(self.hacer("guest_additions"))
        self.assertEqual(self.vb.cambios(), [
            ("storageattach", self.u, "--storagectl=SATA", "--port=1", "--device=0", "--type=dvddrive", f"--medium={iso}"),
            ("storageattach", self.u, "--storagectl=SATA", "--port=1", "--device=0", "--type=dvddrive", "--medium=emptydrive"),
            ("storageattach", self.u, "--storagectl=SATA", "--port=1", "--device=0", "--type=dvddrive",
             f"--medium={self.vb.additions_iso}")])      # (por su ruta entera, la de «Default Guest Additions ISO»)

    def test_iso_con_la_ruta_corta_del_alumno(self):
        iso = self.iso()
        self.assertHecho(self.hacer("iso", textos=["ponle ~/isos/ubuntu.iso por favor"], ruta="~/isos/ubuntu.iso"))
        self.assertIn(f"--medium={iso}", self.vb.cambios()[0])

    def test_carpeta_compartida_de_solo_lectura(self):
        (self.casa / "Documentos" / "practicas").mkdir(parents=True)
        real = os.path.realpath(self.casa / "Documentos" / "practicas")
        r = self.hacer("carpeta", textos=["comparte ~/Documentos/practicas"], ruta="~/Documentos/practicas")
        self.assertHecho(r)
        self.assertEqual(self.vb.cambios(), [("sharedfolder", "add", self.u, "--name=practicas", f"--hostpath={real}",
                                              "--readonly", "--automount")])
        self.assertIn("podrá leer lo que hay en «~/Documentos/practicas»", r["texto"])
        self.assertHecho(self.hacer("quitar_carpeta", nombre="practicas"))
        self.assertEqual(self.vb.cambios()[1], ("sharedfolder", "remove", self.u, "--name=practicas"))

    def test_carpeta_compartida_en_marcha_es_transitoria(self):
        u2 = self.vb.maquina("PC-W11", estado="running")
        (self.casa / "datos").mkdir()
        self.assertHecho(self.hacer("carpeta", maquina="PC-W11", textos=["comparte ~/datos"], ruta="~/datos"))
        self.assertEqual(self.vb.cambios()[0][-1], "--transient")
        self.assertEqual(self.vb.cambios()[0][2], u2)

    def test_instantaneas(self):
        r = self.hacer("instantanea", nombre="Antes de la práctica")
        self.assertEqual(r["estado"], "no_permitido")      # con tilde no vale (VirtualBox lo pondría en la carpeta)
        self.assertHecho(self.hacer("instantanea", nombre="Antes de la practica", descripcion="limpia"))
        self.assertEqual(self.vb.cambios(), [("snapshot", self.u, "take", "Antes de la practica", "--description=limpia")])
        self.assertHecho(self.hacer("memoria", memoria=3072))
        r = self.hacer("restaurar", nombre="Antes de la practica")
        self.assertHecho(r)
        sid = self.m["instantaneas"][0]["uuid"]
        self.assertEqual(self.vb.cambios()[-1], ("snapshot", self.u, "restore", sid))
        self.assertEqual(self.m["memoria"], 2048)          # ha vuelto
        self.assertHecho(self.hacer("borrar_instantanea", nombre="antes de la practica"))
        self.assertEqual(self.vb.cambios()[-1], ("snapshot", self.u, "delete", sid))
        lista = self.hacer("instantaneas")
        self.assertEqual(lista["datos"]["instantaneas"], [])

    def test_instantanea_en_marcha_es_en_vivo(self):
        u2 = self.vb.maquina("PC-W11", estado="running")
        self.assertHecho(self.hacer("instantanea", maquina="PC-W11", nombre="uno"))
        self.assertEqual(self.vb.cambios(), [("snapshot", u2, "take", "uno", "--live")])

    def test_clonar(self):
        r = self.hacer("clonar", nombre="UbuntuSrv-2")
        self.assertHecho(r)
        self.assertEqual(self.vb.cambios(), [("clonevm", self.u, "--name=UbuntuSrv-2", "--register", "--mode=machine")])
        clon = self.vb.por_nombre("UbuntuSrv-2")
        self.assertNotEqual(clon["nics"][1]["mac"], self.m["nics"][1]["mac"])
        self.assertNotIn("misma MAC", r["texto"])

    def test_clon_enlazado_necesita_instantanea(self):
        r = self.hacer("clonar", nombre="Enlazada", modo="enlazado")
        self.assertEqual(r["estado"], "no_permitido")
        self.sin_cambios()
        self.hacer("instantanea", nombre="base")
        self.assertHecho(self.hacer("clonar", nombre="Enlazada", modo="enlazado"))
        sid = self.m["instantaneas"][0]["uuid"]
        self.assertEqual(self.vb.cambios()[-1], ("clonevm", self.u, "--name=Enlazada", "--register", "--mode=machine",
                                                 "--options=Link", f"--snapshot={sid}"))

    def test_exportar_e_importar(self):
        r = self.hacer("exportar")
        self.assertHecho(r)
        ova = os.path.join(os.path.realpath(self.casa / "VirtualBox VMs"), "Exportadas", "UbuntuSrv.ova")
        self.assertEqual(self.vb.cambios(), [("export", self.u, f"--output={ova}", "--ovf20", "--manifest")])
        self.assertTrue(os.path.isfile(ova))
        (self.casa / "Descargas").mkdir()
        mia = self.casa / "Descargas" / "Servidor.ova"
        shutil.copy(ova, mia)
        r = vbox.hacer("importar", {"ruta": str(mia), "nombre": "ServidorWeb"}, "es", [f"importa {mia}"])
        self.assertHecho(r)
        dry = [c["args"] for c in self.vb.llamadas if c["args"][0] == "import"]
        self.assertEqual(dry[0], ("import", str(mia), "--dry-run"))          # primero se mira, sin crear nada
        self.assertEqual(self.vb.cambios()[-1], ("import", str(mia), "--vsys=0", "--vmname=ServidorWeb",
                                                 f"--basefolder={os.path.realpath(self.casa / 'VirtualBox VMs')}"))

    def test_importar_con_el_nombre_que_trae(self):
        (self.casa / "Descargas").mkdir()
        mia = self.casa / "Descargas" / "Router.ova"
        mia.write_bytes(b"ova")
        r = vbox.hacer("importar", {"ruta": "~/Descargas/Router.ova"}, "es", ["importa ~/Descargas/Router.ova"])
        self.assertHecho(r)
        self.assertEqual(r["maquina"], "Router")

    def test_borrar(self):
        r = self.hacer("borrar")
        self.assertHecho(r)
        self.assertEqual(self.vb.cambios(), [("unregistervm", self.u, "--delete")])
        self.assertFalse((self.casa / "VirtualBox VMs" / "UbuntuSrv").exists())
        u2 = self.vb.maquina("PC-W11")
        r = self.hacer("borrar", maquina="PC-W11", modo="lista")
        self.assertHecho(r)
        self.assertEqual(r["nivel"], 1)
        self.assertEqual(self.vb.cambios()[-1], ("unregistervm", u2))
        self.assertTrue((self.casa / "VirtualBox VMs" / "PC-W11" / "PC-W11.vbox").exists())      # los archivos se quedan

    def test_quitar_disco_y_borrarlo(self):
        self.hacer("disco_nuevo", gb=1)
        r = self.hacer("quitar_disco", nombre="UbuntuSrv-disco2.vdi")
        self.assertHecho(r)
        self.assertEqual(self.vb.cambios()[-1], ("storageattach", self.u, "--storagectl=SATA", "--port=2", "--device=0",
                                                 "--medium=none"))
        disco = next(u for u, d in self.vb.medios.items() if d["ruta"].endswith("disco2.vdi"))
        r = vbox.hacer("borrar_disco", {"nombre": "UbuntuSrv-disco2.vdi"})
        self.assertHecho(r)
        self.assertEqual(self.vb.cambios()[-1], ("closemedium", "disk", disco, "--delete"))

    def test_no_quita_el_disco_de_arranque(self):
        r = self.hacer("quitar_disco", nombre="UbuntuSrv.vdi")
        self.assertEqual(r["estado"], "no_permitido")
        self.sin_cambios()

    def test_red_nat_nueva_y_quitarla(self):
        r = vbox.hacer("red_nat", {"nombre": "RedClase", "valor": "10.0.10.0/24"})
        self.assertHecho(r)
        self.assertEqual(r["texto"], "Red NAT nueva «RedClase» (10.0.10.0/24) con DHCP de la 10.0.10.100 a la "
                                     "10.0.10.200. Hecho y comprobado.")
        self.assertEqual(self.vb.cambios(), [      # («natnetwork add» no crea el servidor DHCP: se crea aparte)
            ("natnetwork", "add", "--netname=RedClase", "--network=10.0.10.0/24", "--enable", "--dhcp=on"),
            ("dhcpserver", "add", "--network=RedClase", "--server-ip=10.0.10.2", "--netmask=255.255.255.0",
             "--lower-ip=10.0.10.100", "--upper-ip=10.0.10.200", "--enable")])
        self.assertEqual(self.vb.dhcps["RedClase"], {"ip": "10.0.10.2", "mascara": "255.255.255.0", "de": "10.0.10.100",
                                                     "a": "10.0.10.200", "activo": True})
        self.assertEqual(vbox.hacer("red_nat", {"nombre": "RedClase", "red": "10.0.10.0/24"})["estado"], "ya_estaba")
        r = vbox.hacer("quitar_red_nat", {"nombre": "RedClase"})
        self.assertHecho(r)
        self.assertEqual(r["nivel"], 1)                       # nadie la usa
        self.assertEqual(self.vb.cambios()[-4:], [      # (parada antes, para que no le queden procesos en marcha)
            ("natnetwork", "stop", "--netname", "RedClase"), ("dhcpserver", "stop", "--network=RedClase"),
            ("natnetwork", "remove", "--netname", "RedClase"), ("dhcpserver", "remove", "--network=RedClase")])
        self.assertEqual((self.vb.natnets, self.vb.dhcps), ({}, {}))

    def test_red_solo_anfitrion_nueva_y_quitarla(self):
        self.vb.red_solo_anfitrion("vboxnet0", "192.168.56.1")
        r = vbox.hacer("red_solo_anfitrion", {})
        self.assertHecho(r)
        self.assertEqual(self.vb.cambios(), [
            ("hostonlyif", "create"), ("hostonlyif", "ipconfig", "vboxnet1", "--ip=192.168.57.1", "--netmask=255.255.255.0"),
            ("dhcpserver", "add", "--interface=vboxnet1", "--server-ip=192.168.57.100", "--netmask=255.255.255.0",
             "--lower-ip=192.168.57.101", "--upper-ip=192.168.57.254", "--enable")])
        self.assertHecho(vbox.hacer("quitar_red_solo_anfitrion", {"nombre": "vboxnet1"}))
        self.assertEqual(self.vb.cambios()[-1], ("hostonlyif", "remove", "vboxnet1"))

    def test_red_solo_anfitrion_a_medias_se_quita(self):
        self.vb.fallo(("dhcpserver",))
        r = vbox.hacer("red_solo_anfitrion", {})
        self.assertEqual(r["estado"], "error")
        self.assertEqual(self.vb.hostonly, {})
        self.assertEqual(self.vb.cambios()[-1], ("hostonlyif", "remove", "vboxnet0"))

    def test_encender_y_apagar(self):
        self.assertHecho(self.hacer("encender"))
        self.assertHecho(self.hacer("guardar_estado"))
        self.assertHecho(self.hacer("descartar_estado"))
        self.assertHecho(self.hacer("encender"))
        self.assertHecho(self.hacer("reiniciar"))
        self.assertHecho(self.hacer("apagar"))
        self.assertEqual(self.vb.cambios(), [("startvm", self.u, "--type=gui"), ("controlvm", self.u, "savestate"),
                                             ("discardstate", self.u), ("startvm", self.u, "--type=gui"),
                                             ("controlvm", self.u, "reset"), ("controlvm", self.u, "acpipowerbutton")])

    def test_apagar_a_la_fuerza_y_reanudar(self):
        u2 = self.vb.maquina("PC-W11", estado="paused")
        self.assertHecho(vbox.reanudar("PC-W11"))
        self.assertHecho(self.hacer("apagar_forzado", maquina="PC-W11"))
        self.assertEqual(self.vb.cambios(), [("controlvm", u2, "resume"), ("controlvm", u2, "poweroff")])

    def test_crear_maquina(self):
        r = vbox.hacer("crear", {"nombre": "UbuntuLab", "sistema": "Ubuntu", "memoria": 2048, "cpus": 2, "gb": 20})
        self.assertHecho(r)
        nueva = self.vb.por_nombre("UbuntuLab")
        u = nueva["uuid"]
        carpeta = os.path.realpath(self.casa / "VirtualBox VMs" / "UbuntuLab")
        vdi = os.path.join(carpeta, "UbuntuLab.vdi")
        self.assertEqual(self.vb.cambios(), [
            ("createvm", "--name=UbuntuLab", "--ostype=Ubuntu_64", "--platform-architecture=x86", "--register", "--default"),
            ("modifyvm", u, "--memory=2048", "--cpus=2"),
            ("createmedium", "disk", f"--filename={vdi}", "--size=20480", "--format=VDI", "--variant=Standard"),
            ("storageattach", u, "--storagectl=SATA", "--port=0", "--device=0", "--type=hdd", f"--medium={vdi}")])
        self.assertEqual(nueva["estado"], "poweroff")          # no se enciende sola
        self.assertIn("crece según se usa", r["texto"])

    def test_crear_con_iso_arranca_del_dvd(self):
        iso = self.iso("debian.iso")
        r = vbox.hacer("crear", {"nombre": "Deb", "sistema": "Debian_64", "ruta": iso}, "es", [f"usa {iso}"])
        self.assertHecho(r)
        u = self.vb.por_nombre("Deb")["uuid"]
        self.assertIn(("storageattach", u, "--storagectl=SATA", "--port=1", "--device=0", "--type=dvddrive",
                       f"--medium={iso}"), self.vb.cambios())
        self.assertEqual(self.vb.cambios()[-1], ("modifyvm", u, "--boot1=dvd", "--boot2=disk", "--boot3=none", "--boot4=none"))

    def test_crear_windows_11_con_efi_tpm_y_arranque_seguro(self):
        r = vbox.hacer("crear", {"nombre": "Win11-Lab", "sistema": "Windows 11"})
        self.assertHecho(r)
        m = self.vb.por_nombre("Win11-Lab")
        u = m["uuid"]
        self.assertIn(("modifyvm", u, "--firmware=efi", "--tpm-type=2.0"), self.vb.cambios())
        for paso in (("inituefivarstore",), ("enrollmssignatures",), ("enrollorclpk",), ("secureboot", "--enable")):
            self.assertIn(("modifynvram", u, *paso), self.vb.cambios())
        self.assertEqual((m["firmware"], m["tpm"], m["secureboot"]), ("EFI", "2.0", True))
        self.assertIn("--size=65536", [x for c in self.vb.ordenes("createmedium") for x in c])      # 64 GB, lo que pide

    def test_la_maquina_va_siempre_por_su_uuid_y_las_opciones_con_igual(self):
        iso = self.iso()
        self.vb.natnet("RedNat", "10.9.9.0/24")
        textos = [f"ponle {iso}"]
        for op, datos in (("memoria", {"memoria": 3000}), ("cpus", {"cpus": 3}), ("video", {"valor": 32}),
                          ("red", {"adaptador": 2, "tipo": "natnetwork", "red": "RedNat"}), ("cable", {"adaptador": 1, "valor": "off"}),
                          ("puerto", {"puerto_pc": 8080, "puerto_maquina": 80}), ("iso", {"ruta": iso}),
                          ("disco_nuevo", {"gb": 2}), ("instantanea", {"nombre": "uno"}), ("clonar", {"nombre": "Copia"}),
                          ("exportar", {}), ("encender", {}), ("apagar", {})):
            self.assertHecho(self.hacer(op, textos=textos, **datos))
        self.assertTrue(self.vb.ordenes("storagectl"))
        for c in self.vb.cambios():
            if c[0] in ("modifyvm", "storageattach", "snapshot", "clonevm", "export", "startvm", "controlvm", "storagectl"):
                self.assertRegex(c[1], UUID, c)
            if c[0] == "storagectl" or c[:2] in (("natnetwork", "remove"), ("natnetwork", "start"), ("natnetwork", "stop")):
                # (cuentan argumentos: «--opción valor»)
                resto = list(c[2:])
                while resto:
                    self.assertTrue(resto[0].startswith("--") and "=" not in resto[0], c)
                    self.assertTrue(len(resto) > 1 and resto[1] and not resto[1].startswith("-"), c)
                    resto = resto[2:]
                continue
            for a in c:
                if a.startswith("--"):
                    self.assertTrue("=" in a or a in SIN_IGUAL, c)


# ---------------------------------------------------------------- nombres, rutas y límites


class Nombres(Base):
    MALOS = ("--help", "-x", "a/b", "a\\b", "..", "a..b", 'a"b', "a'b", "a\x07b", "x" * 64, "", "Máquina", "con;punto")

    def test_nombres_que_no_valen(self):
        for malo in self.MALOS:
            for op, datos in (("crear", {"nombre": malo, "sistema": "Ubuntu_64"}), ("clonar", {"maquina": "UbuntuSrv", "nombre": malo}),
                              ("instantanea", {"maquina": "UbuntuSrv", "nombre": malo})):
                r = vbox.hacer(op, datos)
                self.assertIn(r["estado"], ("no_permitido",), (op, malo, r["texto"]))
        self.sin_cambios()

    def test_el_mas_largo_que_vale(self):
        self.assertHecho(vbox.hacer("crear", {"nombre": "x" * 63, "sistema": "Ubuntu_64"}))

    def test_nombre_que_ya_existe(self):
        for nombre in ("UbuntuSrv", "ubuntusrv"):
            r = vbox.hacer("crear", {"nombre": nombre, "sistema": "Ubuntu_64"})
            self.assertEqual(r["estado"], "no_permitido")
            self.assertIn("Ya hay una máquina", r["texto"])
        self.sin_cambios()

    def test_nombres_de_red(self):
        for malo in ("Red Clase", "-r", "a/b", "..", "red;x"):
            self.assertEqual(self.hacer("red", adaptador=2, tipo="intnet", red=malo)["estado"], "no_permitido", malo)
            self.assertEqual(vbox.hacer("red_nat", {"nombre": malo, "valor": "10.1.1.0/24"})["estado"], "no_permitido", malo)
        self.sin_cambios()

    def test_maquina_que_no_existe(self):
        r = self.hacer("memoria", maquina="NoHay", memoria=1024)
        self.assertEqual(r["estado"], "no_encontrado")
        self.assertIn("«NoHay»", r["texto"])

    def test_maquina_sin_mirar_mayusculas(self):
        self.assertHecho(self.hacer("cpus", maquina="ubuntusrv", cpus=2))

    def test_sistema_desconocido(self):
        r = vbox.hacer("crear", {"nombre": "X1", "sistema": "Plan9 de Bell"})
        self.assertEqual(r["estado"], "no_permitido")
        self.sin_cambios()

    def test_sistemas_que_se_entienden(self):
        c = vbox._Op("crear", {}, "es", None, "hacer", None)
        self.assertEqual(vbox._elegir_sistema(c, "Windows 11")[0], "Windows11_64")      # nunca el de ARM
        self.assertEqual(vbox._elegir_sistema(c, "ubuntu")[0], "Ubuntu_64")
        self.assertEqual(vbox._elegir_sistema(c, "Ubuntu 24.04")[0], "Ubuntu24_LTS_64")
        self.assertEqual(vbox._elegir_sistema(c, "kali")[0], "Debian_64")


class Rutas(Base):
    def test_iso_que_no_vale(self):
        iso = self.iso()
        (self.casa / "isos" / "notas.txt").write_text("x")
        enlace = self.casa / "isos" / "enlace.iso"
        os.symlink(iso, enlace)
        casos = [(iso, None, "no_permitido"),                                   # el alumno no ha escrito nada
                 (iso, ["ponle una ISO"], "no_permitido"),                      # no la ha escrito él
                 (iso + "x", [f"ponle {iso}x"], "no_permitido"),               # no acaba en .iso
                 (str(self.casa / "isos" / "notas.txt"), [f"{self.casa}/isos/notas.txt"], "no_permitido"),
                 (str(enlace), [f"ponle {enlace}"], "no_permitido"),            # un enlace
                 (str(self.casa / "isos" / "otra.iso"), [f"ponle {self.casa}/isos/otra.iso"], "no_encontrado"),
                 ("https://ejemplo.org/ubuntu.iso", ["https://ejemplo.org/ubuntu.iso"], "no_permitido")]
        for ruta, textos, estado in casos:
            r = self.hacer("iso", textos=textos, ruta=ruta)
            self.assertEqual(r["estado"], estado, (ruta, r["texto"]))
        self.sin_cambios()

    def test_iso_escrita_como_trozo_de_otra_no_vale(self):
        iso = self.iso("a.iso")
        r = self.hacer("iso", textos=[f"{iso}.bak no, la otra"], ruta=iso)
        self.assertEqual(r["estado"], "no_permitido")

    def test_carpeta_compartida_que_no_vale(self):
        (self.casa / ".ssh").mkdir()
        fuera = self.raiz / "fuera"
        fuera.mkdir()
        os.symlink(fuera, self.casa / "atajo")
        for ruta in ("~", str(self.casa), "~/.ssh", ".ssh", str(fuera), "~/atajo", "~/../fuera", "~/no-existe"):
            r = self.hacer("carpeta", textos=[f"comparte {ruta}"], ruta=ruta)
            self.assertIn(r["estado"], ("no_permitido", "no_encontrado"), (ruta, r["texto"]))
        self.sin_cambios()

    def test_carpeta_compartida_aunque_el_buscador_de_rutas_la_diera_por_buena(self):
        (self.casa / ".config" / "x").mkdir(parents=True)
        for real in (str(self.casa), str(self.casa / ".config" / "x")):
            with mock.patch.object(pc, "_resolver_ruta", return_value=("ok", real, "")):
                r = self.hacer("carpeta", textos=["comparte ~/cosas"], ruta="~/cosas")
            self.assertEqual(r["estado"], "no_permitido", real)
        self.sin_cambios()

    def test_carpeta_con_escritura_solo_si_la_pide(self):
        (self.casa / "datos").mkdir()
        r = self.hacer("carpeta", textos=["comparte ~/datos"], ruta="~/datos", solo_lectura=False)
        self.assertEqual(r["estado"], "no_permitido")
        self.sin_cambios()
        r = self.hacer("carpeta", textos=["comparte ~/datos con escritura, que pueda guardar"], ruta="~/datos",
                       solo_lectura=False)
        self.assertHecho(r)
        self.assertNotIn("--readonly", self.vb.cambios()[0])
        self.assertIn("leer y cambiar", r["texto"])

    def test_escritura_solo_con_frase_clara_en_el_mismo_mensaje_que_la_carpeta(self):
        (self.casa / "datos").mkdir()
        malos = [["comparte ~/datos con UbuntuSrv", "y quiero cambiar la memoria a 4 GB"],      # otra cosa, otro mensaje
                 ["comparte ~/datos con UbuntuSrv", "guardar los apuntes ahí"],
                 ["comparte ~/datos", "con escritura"],                                     # la pide, pero en otro mensaje
                 ["comparte ~/datos para guardar y modificar los apuntes"],                  # palabras sueltas
                 ["comparte ~/datos sin escritura"], ["comparte ~/datos, que no pueda escribir"],
                 ["comparteix ~/datos només de lectura"], ["share ~/datos read-only, no write access"]]
        for textos in malos:
            r = self.hacer("carpeta", textos=textos, ruta="~/datos", solo_lectura=False)
            self.assertEqual(r["estado"], "no_permitido", textos)
            self.assertIn("mismo mensaje", r["texto"])
        self.sin_cambios()
        for textos in (["comparte ~/datos con escritura"], ["comparteix ~/datos amb escriptura"],
                       ["share ~/datos with write access"]):
            r = vbox.previsto("carpeta", {"maquina": "UbuntuSrv", "ruta": "~/datos", "solo_lectura": False}, "es", textos)
            self.assertEqual(r["estado"], "previsto", textos)
            self.assertIn("leer y cambiar", r["texto"])

    def test_la_carpeta_de_maquinas_no_se_comparte(self):
        maquinas = self.casa / "VirtualBox VMs"
        for ruta in ("~/VirtualBox VMs", "~/VirtualBox VMs/UbuntuSrv"):      # ella o una de dentro
            r = self.hacer("carpeta", textos=[f"comparte {ruta}"], ruta=ruta)
            self.assertEqual(r["estado"], "no_permitido", ruta)
            self.assertIn("carpeta de máquinas", r["texto"])
        (self.casa / "Labs").mkdir()      # una que la tiene dentro
        with mock.patch.object(vbox, "_carpeta_maquinas", return_value=os.path.realpath(self.casa / "Labs" / "VMs")):
            r = self.hacer("carpeta", textos=["comparte ~/Labs"], ruta="~/Labs")
        self.assertEqual(r["estado"], "no_permitido")
        self.assertIn("carpeta de máquinas", r["texto"])
        self.assertTrue(maquinas.is_dir())
        self.sin_cambios()

    def test_disco_y_exportar_fuera_de_la_carpeta_de_maquinas(self):
        fuera = self.raiz / "otra"
        fuera.mkdir()
        self.m["cfg"] = str(fuera / "UbuntuSrv.vbox")          # una máquina con su carpeta fuera de la de máquinas
        (fuera / "UbuntuSrv.vbox").write_text("x")
        self.assertEqual(self.hacer("disco_nuevo", gb=1)["estado"], "no_permitido")
        os.symlink(fuera, self.casa / "VirtualBox VMs" / "enlace")
        self.m["cfg"] = str(self.casa / "VirtualBox VMs" / "enlace" / "UbuntuSrv.vbox")      # dentro solo de nombre
        self.assertEqual(self.hacer("disco_nuevo", gb=1)["estado"], "no_permitido")
        self.sin_cambios()

    def test_exportar_a_otra_carpeta_solo_si_la_nombra_y_es_suya(self):
        (self.casa / "Documentos").mkdir()
        r = self.hacer("exportar", textos=["expórtala a ~/Documentos"], ruta="~/Documentos")
        self.assertHecho(r)
        self.assertIn(f"--output={os.path.realpath(self.casa / 'Documentos')}/UbuntuSrv.ova", self.vb.cambios()[0])
        for ruta in ("~/.config", str(self.raiz)):
            r = self.hacer("exportar", textos=[f"a {ruta}"], ruta=ruta)
            self.assertEqual(r["estado"], "no_permitido", ruta)
        r = self.hacer("exportar", textos=["expórtala a ~/Documentos"], ruta="~/Documentos")
        self.assertEqual(r["estado"], "no_permitido")          # ya hay un .ova: no se sobrescribe
        self.assertIn("no lo sobrescribo", r["texto"])

    def test_importar_que_no_vale(self):
        (self.casa / "x.txt").write_text("x")
        for ruta, estado in (("~/x.txt", "no_permitido"), ("~/no.ova", "no_encontrado")):
            r = vbox.hacer("importar", {"ruta": ruta}, "es", [f"importa {ruta}"])
            self.assertEqual(r["estado"], estado, ruta)
        r = vbox.hacer("importar", {"ruta": "~/no.ova"}, "es", None)
        self.assertEqual(r["estado"], "no_permitido")
        self.sin_cambios()

    def test_borrar_con_un_disco_fuera_o_compartido(self):
        fuera = self.raiz / "fuera.vdi"
        disco = self.vb.disco_suelto("fuera.vdi", str(self.raiz))
        self.m["ranuras"][("SATA", 0, 0)] = {"clase": "hdd", "medio": disco, "uuid": next(iter(
            u for u, d in self.vb.medios.items() if d["ruta"] == str(fuera)))}
        r = self.hacer("borrar")
        self.assertEqual(r["estado"], "no_permitido")
        self.assertIn("fuera de la carpeta de máquinas", r["texto"])
        otra = self.vb.maquina("Otra")
        self.vb.maquinas[otra]["ranuras"][("SATA", 2, 0)] = dict(self.vb.maquinas[otra]["ranuras"][("SATA", 0, 0)])
        u3 = self.vb.maquina("Tercera")
        self.vb.maquinas[u3]["ranuras"][("SATA", 0, 0)] = dict(self.vb.maquinas[otra]["ranuras"][("SATA", 0, 0)])
        r = self.hacer("borrar", maquina="Tercera")
        self.assertEqual(r["estado"], "no_permitido")
        self.assertIn("lo usa también «Otra»", r["texto"])
        self.sin_cambios()

    def test_borrar_una_maquina_con_su_carpeta_fuera_no_vale(self):
        fuera = self.casa / "Documentos" / "lab"
        fuera.mkdir(parents=True)
        u = self.vb.maquina("LabFuera", disco=False)      # sin discos: lo único que se borraría es su carpeta
        cfg = fuera / "LabFuera.vbox"
        cfg.write_text("<VirtualBox/>")
        self.vb.maquinas[u]["cfg"] = str(cfg)
        for r in (vbox.previsto("borrar", {"maquina": "LabFuera"}, "es", []),
                  vbox.hacer("borrar", {"maquina": "LabFuera"}, "es", [])):
            self.assertEqual(r["estado"], "no_permitido", r["texto"])
            self.assertIn("fuera de la carpeta de máquinas", r["texto"])
        self.assertTrue(cfg.exists())
        self.sin_cambios()
        r = vbox.previsto("borrar", {"maquina": "UbuntuSrv"}, "es", [])      # la tarjeta dice qué carpeta se va
        self.assertIn("«~/VirtualBox VMs/UbuntuSrv»", r["texto"])

    def test_borrar_disco_en_uso_o_fuera(self):
        r = vbox.hacer("borrar_disco", {"nombre": "UbuntuSrv.vdi"})
        self.assertEqual(r["estado"], "no_permitido")
        self.vb.disco_suelto("suelto.vdi", str(self.raiz))
        self.assertEqual(vbox.hacer("borrar_disco", {"nombre": "suelto.vdi"})["estado"], "no_encontrado")
        self.sin_cambios()


class Limites(Base):
    def test_memoria(self):          # el PC de mentira tiene 16384 MB: se le dejan 2048
        for v in (16384, 14337, "2 MB", "mucha", -5, True):
            r = self.hacer("memoria", memoria=v)
            self.assertEqual(r["estado"], "no_permitido", v)
        self.assertIn("el ordenador tiene 16384 MB", self.hacer("memoria", memoria=20000)["texto"])
        self.assertHecho(self.hacer("memoria", memoria=14336))
        self.assertEqual(len(self.vb.cambios()), 1)

    def test_cpus_video_disco_adaptador(self):
        for op, datos in (("cpus", {"cpus": 9}), ("cpus", {"cpus": 0}), ("video", {"valor": 300}),
                          ("disco_nuevo", {"gb": 0}), ("disco_nuevo", {"gb": 5000}), ("red", {"adaptador": 0, "tipo": "nat"}),
                          ("red", {"adaptador": 5, "tipo": "nat"}), ("red", {"adaptador": "uno", "tipo": "nat"}),
                          ("red", {"adaptador": 2, "tipo": "wifi"}), ("red", {"adaptador": 2, "tipo": "intnet"}),
                          ("arranque", {"valor": "disco, disco"}), ("arranque", {"valor": "usb"}),
                          ("portapapeles", {"modo": "a veces"})):
            r = self.hacer(op, **datos)
            self.assertEqual(r["estado"], "no_permitido", (op, datos, r["texto"]))
        self.sin_cambios()

    def test_puertos(self):
        for pp in (80, 1023, 70000):
            self.assertEqual(self.hacer("puerto", puerto_pc=pp, puerto_maquina=22)["estado"], "no_permitido", pp)
        self.assertEqual(self.hacer("puerto", puerto_pc=2222, puerto_maquina=0)["estado"], "no_permitido")
        self.assertEqual(self.hacer("puerto", puerto_pc=2222, puerto_maquina=22, protocolo="icmp")["estado"], "no_permitido")

        class Ocupado:
            def __init__(self, *a):
                pass

            def bind(self, _dir):
                raise OSError("Address already in use")

            def close(self):
                pass
        with mock.patch.object(vbox.socket, "socket", Ocupado):
            r = self.hacer("puerto", puerto_pc=2222, puerto_maquina=22)
        self.assertEqual(r["estado"], "no_permitido")
        self.assertIn("ya lo está usando otro programa", r["texto"])
        self.sin_cambios()

    def test_puerto_que_ya_usa_otra_maquina(self):
        otra = self.vb.maquina("PC-W11")
        self.vb.maquinas[otra]["nics"][1]["reglas"].append("ssh,tcp,127.0.0.1,2222,,22")
        r = self.hacer("puerto", puerto_pc=2222, puerto_maquina=22)
        self.assertEqual(r["estado"], "no_permitido")
        self.assertIn("«PC-W11»", r["texto"])

    def test_puerto_solo_en_nat(self):
        self.vb.maquina("SinNat", nics={1: ("intnet", "RedClase")})
        r = self.hacer("puerto", maquina="SinNat", puerto_pc=2222, puerto_maquina=22)
        self.assertEqual(r["estado"], "no_permitido")
        self.assertIn("ningún adaptador en NAT", r["texto"])
        r = self.hacer("puerto", maquina="SinNat", adaptador=1, puerto_pc=2222, puerto_maquina=22)
        self.assertIn("solo valen en un adaptador en NAT", r["texto"])

    def test_puerto_abierto_a_toda_la_red_solo_si_se_pide_y_lo_dice(self):
        r = vbox.previsto("puerto", {"maquina": "UbuntuSrv", "puerto_pc": 8080, "puerto_maquina": 80, "modo": "toda la red"})
        self.assertIn("abierta a la red del aula", r["texto"])
        self.assertIn("--nat-pf1=tcp8080,tcp,,8080,,80", r["orden"])
        r = vbox.previsto("puerto", {"maquina": "UbuntuSrv", "puerto_pc": 8080, "puerto_maquina": 80})
        self.assertIn("127.0.0.1,8080", r["orden"])

    def test_mac(self):
        for malo in ("010203040506", "0800ZZAABBCC", "08002", "000000000000"):
            self.assertEqual(self.hacer("mac", adaptador=1, valor=malo)["estado"], "no_permitido", malo)
        self.sin_cambios()

    def test_red_nat_y_solo_anfitrion(self):
        for malo in ("10.0.10.5/24", "hola", "10.0.10.0/33", "10.0.0.0/4"):
            self.assertEqual(vbox.hacer("red_nat", {"nombre": "R", "valor": malo})["estado"], "no_permitido", malo)
        for malo in ("10.0.0.1/24", "192.168.70.1", "192.168.56.1/16"):
            self.assertEqual(vbox.hacer("red_solo_anfitrion", {"valor": malo})["estado"], "no_permitido", malo)
        self.vb.red_solo_anfitrion("vboxnet0", "192.168.56.1")
        r = vbox.hacer("red_solo_anfitrion", {"valor": "192.168.56.1"})
        self.assertIn("ya la tiene la red «vboxnet0»", r["texto"])
        self.assertEqual(vbox.hacer("quitar_red_solo_anfitrion", {"nombre": "eth0"})["estado"], "no_permitido")
        self.sin_cambios()

    def test_red_nat_que_existe_con_otra_direccion_no_se_toca(self):
        self.vb.natnet("RedClase", "10.0.10.0/24")
        r = vbox.hacer("red_nat", {"nombre": "RedClase", "valor": "22.22.22.0/24"})
        self.assertEqual(r["estado"], "no_permitido")
        self.sin_cambios()

    def test_encender_sin_memoria(self):
        self.vb.maquina("Grande", memoria=11000)
        r = self.hacer("encender", maquina="Grande")
        self.assertEqual(r["estado"], "no_cabe")
        self.sin_cambios()


# ---------------------------------------------------------------- estados de la máquina


class Estados(Base):
    APAGAR = ("memoria", {"memoria": 4096}), ("cpus", {"cpus": 2}), ("video", {"valor": 32}), ("arranque", {"valor": "disco"}), \
        ("mac", {"adaptador": 1}), ("disco_nuevo", {"gb": 1}), ("raton", {}), ("restaurar", {"nombre": "uno"}), \
        ("borrar", {}), ("clonar", {"nombre": "Copia"}), ("exportar", {})

    def maquina(self, estado):
        u = self.vb.maquina("PC-W11", estado=estado, ostype="Windows11_64")
        self.vb.maquinas[u]["instantaneas"].append({"nombre": "uno", "uuid": "11111111-2222-3333-4444-555555555555",
                                                    "copia": self.vb._estado_copiable(self.vb.maquinas[u])})
        return u

    def test_encendida_necesita_apagarla_sin_tocar_nada(self):
        self.maquina("running")
        for op, datos in self.APAGAR:
            r = self.hacer(op, maquina="PC-W11", **datos)
            self.assertEqual((r["estado"], r["necesita"]), ("necesita_apagada", "apagar"), op)
            self.assertIn("hay que apagar «PC-W11»", r["texto"])
        self.sin_cambios()

    def test_guardada_colgada_y_cambiando(self):
        for estado, quiero, necesita in (("saved", "necesita_apagada", "descartar_estado"),
                                         ("gurumeditation", "necesita_apagada", "apagar_forzado"),
                                         ("starting", "ocupado", ""), ("paused", "necesita_apagada", "apagar")):
            self.vb.maquinas.pop(next((u for u, m in self.vb.maquinas.items() if m["nombre"] == "PC-W11"), ""), None)
            self.maquina(estado)
            r = self.hacer("memoria", maquina="PC-W11", memoria=4096)
            self.assertEqual((r["estado"], r["necesita"]), (quiero, necesita), estado)
        self.sin_cambios()

    def test_lo_que_se_puede_en_marcha_va_por_controlvm(self):
        self.maquina("running")
        iso = self.iso()
        for op, datos in (("puerto", {"puerto_pc": 2200, "puerto_maquina": 22}), ("cable", {"adaptador": 1, "valor": "off"}),
                          ("red", {"adaptador": 1, "tipo": "intnet", "red": "R1"}), ("portapapeles", {"modo": "bidirectional"}),
                          ("iso", {"ruta": iso}), ("instantanea", {"nombre": "dos"}), ("guardar_estado", {})):
            r = self.hacer(op, maquina="PC-W11", textos=[iso], **datos)
            self.assertHecho(r)
        self.assertFalse([c for c in self.vb.cambios() if c[0] == "modifyvm"])

    def test_el_motor_puede_desatascar_solo(self):
        self.maquina("paused")
        self.assertEqual(vbox.estado("PC-W11")["datos"]["clase"], "pausada")
        self.assertHecho(vbox.reanudar("PC-W11"))
        self.assertHecho(vbox.reiniciar("PC-W11"))
        self.assertHecho(vbox.guardar_estado("PC-W11"))
        self.assertEqual(vbox.estado("PC-W11")["datos"]["estado"], "saved")
        self.assertEqual(vbox.raton_tableta("PC-W11")["estado"], "necesita_apagada")      # guardada: no se toca
        self.assertFalse(hasattr(vbox, "apagar_forzado"))      # (atajos: solo los del encargo; forzar va con tarjeta roja)

    def test_apagar_ordenado_que_no_hace_caso_no_fuerza(self):
        u = self.maquina("running")
        self.vb.no_se_apaga = True
        r = self.hacer("apagar", maquina="PC-W11")
        self.assertEqual((r["estado"], r["necesita"]), ("no_comprobado", "apagar_forzado"))
        self.assertIn("a la fuerza", r["texto"])
        self.assertEqual(self.vb.cambios(), [("controlvm", u, "acpipowerbutton")])      # ni shutdown (sin Guest Additions) ni poweroff
        self.vb.maquinas[u]["additions"] = True
        self.hacer("apagar", maquina="PC-W11")
        self.assertEqual(self.vb.cambios()[1:], [("controlvm", u, "acpipowerbutton"), ("controlvm", u, "shutdown")])

    def test_ya_estaba_no_manda_nada(self):
        self.vb.natnet("RedNat", "10.0.10.0/24")
        self.m["nics"][2].update(tipo="intnet", red="RedClase")
        self.m["carpetas"]["datos"] = {"ruta": os.path.realpath(self.casa / "practiques"), "transitoria": False}
        for op, datos in (("memoria", {"memoria": 2048}), ("cpus", {"cpus": 1}), ("video", {"valor": 16}),
                          ("arranque", {"valor": "disquete dvd disco"}), ("portapapeles", {"modo": "desactivado"}),
                          ("red", {"adaptador": 1, "tipo": "nat"}), ("red", {"adaptador": 2, "tipo": "intnet", "red": "RedClase"}),
                          ("cable", {"adaptador": 1, "valor": "on"}), ("promiscuo", {"adaptador": 1, "modo": "deny"}),
                          ("sacar_iso", {}), ("apagar", {}), ("apagar_forzado", {}), ("guardar_estado", {}),
                          ("descartar_estado", {}), ("carpeta", {"ruta": "~/practiques", "nombre": "datos"})):
            r = self.hacer(op, textos=["~/practiques"], **datos)
            self.assertEqual(r["estado"], "ya_estaba", (op, r["texto"]))
            self.assertTrue(r["ok"])
            self.assertIn("ya estaba", r["texto"])
        self.sin_cambios()

    def test_la_descripcion_de_la_maquina_no_se_lee_como_configuracion(self):
        # como la da VirtualBox 7.2: la descripción (texto libre, puede venir de un OVA) en varias líneas, con sus
        # comillas de dentro escritas «\"»; y VideoMode, que abre comillas y no acaba en ellas
        salida = "\n".join([
            'name="Lab"', 'CfgFile="/x/VirtualBox VMs/Lab/Lab.vbox"', 'VMState="poweroff"', 'memory=2048',
            'VideoMode="1280,800,32"@0,0 1', 'vrde="off"',
            'description="una descripción de un OVA', 'Forwarding(0)=\\"falsa,tcp,,2222,,22\\"',
            'SharedFolderNameMachineMapping1=\\"falsa\\"', 'SharedFolderPathMachineMapping1=\\"/etc\\"',
            'SnapshotName=\\"Falsa\\"', 'CurrentSnapshotUUID=\\"11111111-2222-3333-4444-555555555555\\"',
            'GuestAdditionsVersion=\\"7.2.0\\"', 'y una línea con \\\\ y \\"comillas\\""',
            'GuestOSType="Ubuntu_64"']) + "\n"
        with mock.patch.object(vbox, "_vbox", lambda a, t=30, av=None: (True, salida, "")):
            i = vbox._info("u")
        self.assertEqual((vbox._reglas(i), vbox._carpetas(i), vbox._instantaneas(i), vbox._additions(i)), ([], {}, [], False))
        self.assertEqual((i["VMState"], i["memory"], i["vrde"], i["GuestOSType"]), ("poweroff", "2048", "off", "Ubuntu_64"))
        for k in ("SnapshotName", "CurrentSnapshotUUID", "GuestAdditionsVersion", "SharedFolderNameMachineMapping1"):
            self.assertNotIn(k, i)


# ---------------------------------------------------------------- comprobar, crear a medias, espacio


class Comprobar(Base):
    def test_si_dice_que_si_pero_no_cambia_no_es_hecho(self):
        self.vb.mentira(("modifyvm",))
        r = self.hacer("memoria", memoria=4096)
        self.assertEqual(r["estado"], "no_comprobado")
        self.assertFalse(r["ok"])
        self.assertIn("no veo el cambio", r["texto"])
        self.vb.mentira(("snapshot",))
        self.assertEqual(self.hacer("instantanea", nombre="uno")["estado"], "no_comprobado")

    def test_lo_que_dice_virtualbox_en_llano(self):
        self.vb.bloquear("UbuntuSrv")
        r = self.hacer("memoria", memoria=4096)
        self.assertEqual(r["estado"], "ocupado")
        self.assertIn("abierta en otra ventana de VirtualBox", r["texto"])
        self.vb.por_nombre("UbuntuSrv")["bloqueada"] = False
        self.vb.sin_contestar(("modifyvm",))
        self.assertIn("no ha contestado a tiempo", self.hacer("cpus", cpus=2)["texto"])
        self.vb._sin_contestar.clear()
        self.vb.fallo(("modifyvm",), "VBoxManage: error: VERR_DISK_FULL en /home/alumne/x")
        self.assertEqual(self.hacer("cpus", cpus=2)["estado"], "no_cabe")
        self.vb.fallo(("modifyvm",), "VBoxManage: error: Algo raro\nVBoxManage: error: Details: code E_FAIL")
        r = self.hacer("cpus", cpus=2)
        self.assertEqual(r["estado"], "error")
        self.assertIn("VirtualBox no lo ha dejado hacer: Algo raro", r["texto"])

    def test_la_descripcion_no_engana(self):      # la falsa pone «VMState="running"» dentro de la descripción
        r = self.hacer("estado")
        self.assertEqual(r["datos"]["estado"], "poweroff")

    def test_crear_a_medias_se_deshace(self):
        self.vb.fallo(("createmedium",), "VBoxManage: error: VERR_DISK_FULL")
        r = vbox.hacer("crear", {"nombre": "Mitad", "sistema": "Ubuntu_64"})
        self.assertEqual(r["estado"], "no_cabe")
        self.assertIn("no ha quedado nada a medias", r["texto"])
        self.assertFalse(any(m["nombre"] == "Mitad" for m in self.vb.maquinas.values()))
        self.assertFalse((self.casa / "VirtualBox VMs" / "Mitad").exists())
        self.assertIn(("unregistervm",), {c[:1] for c in self.vb.cambios()})

    def test_crear_con_el_disco_hecho_pero_sin_conectar_lo_borra(self):
        self.vb.fallo(("storageattach",), "VBoxManage: error: algo")
        r = vbox.hacer("crear", {"nombre": "Mitad", "sistema": "Ubuntu_64"})
        self.assertEqual(r["estado"], "error")
        self.assertFalse(any(d["ruta"].endswith("Mitad.vdi") for d in self.vb.medios.values()))
        self.assertFalse((self.casa / "VirtualBox VMs" / "Mitad").exists())
        self.assertIn("no ha quedado nada a medias", r["texto"])

    def test_disco_nuevo_que_no_se_conecta_no_queda_suelto(self):
        self.vb.fallo(("storageattach",), "VBoxManage: error: algo")
        r = self.hacer("disco_nuevo", gb=1)
        self.assertEqual(r["estado"], "error")
        self.assertEqual(self.vb.cambios()[-2][:2], ("closemedium", "disk"))
        self.assertEqual(self.vb.cambios()[-1], ("storagectl", self.u, "--name", "SATA", "--portcount", "2"))
        self.assertFalse(any(d["ruta"].endswith("disco2.vdi") for d in self.vb.medios.values()))
        self.assertEqual(self.m["ctls"][0]["puertos"], 2)                   # la controladora, como estaba
        self.assertIn("no ha quedado nada a medias", r["texto"])

    def test_espacio(self):
        self.vb.libre_gb = 4.9
        for op, datos in (("disco_nuevo", {"gb": 1}), ("clonar", {"nombre": "Copia"}), ("exportar", {})):
            r = self.hacer(op, **datos)
            self.assertEqual(r["estado"], "no_cabe", op)
            self.assertIn("quedan 4,9 GB libres", r["texto"])
        self.assertEqual(vbox.hacer("crear", {"nombre": "Nueva", "sistema": "Ubuntu_64"})["estado"], "no_cabe")
        (self.casa / "a.ova").write_bytes(b"x")
        self.assertEqual(vbox.hacer("importar", {"ruta": "~/a.ova"}, "es", ["~/a.ova"])["estado"], "no_cabe")
        self.sin_cambios()

    def test_aviso_si_el_disco_puede_crecer_mas_que_lo_libre(self):
        self.vb.libre_gb = 8
        r = self.hacer("disco_nuevo", gb=20)
        self.assertHecho(r)
        self.assertIn("puede crecer hasta 20 GB", r["texto"])

    def test_clon_que_ocupa_mas_de_lo_que_queda(self):
        with mock.patch.object(vbox, "_tam_maquina", return_value=50.0):
            self.vb.libre_gb = 54
            self.assertEqual(self.hacer("clonar", nombre="Copia")["estado"], "no_cabe")
            self.vb.libre_gb = 61
            self.assertHecho(self.hacer("clonar", nombre="Copia"))

    def test_topes_de_tiempo_y_avance(self):
        vistos = []
        vbox.hacer("memoria", {"maquina": "UbuntuSrv", "memoria": 4096})
        vbox.hacer("clonar", {"maquina": "UbuntuSrv", "nombre": "Copia"}, avance=vistos.append)
        topes = {c["args"][0]: (c["tope"], c["avance"]) for c in self.vb.llamadas if c["args"][0] in ("modifyvm", "clonevm")}
        self.assertEqual(topes, {"modifyvm": (vbox.OPS["memoria"].tope, False), "clonevm": (vbox.OPS["clonar"].tope, True)})
        self.assertEqual(vistos[-1], 100)
        self.assertTrue(all(c["tope"] for c in self.vb.llamadas))


# ---------------------------------------------------------------- previsto, validar y niveles


class Previsto(Base):
    def test_previsto_no_cambia_nada_y_dice_la_linea_de_la_tarjeta(self):
        r = vbox.previsto("memoria", {"maquina": "UbuntuSrv", "memoria": 4096})
        self.assertEqual(r["estado"], "previsto")
        self.assertTrue(r["ok"])
        self.assertEqual(r["texto"], "Memoria de «UbuntuSrv»: 2048 MB → 4096 MB")
        self.assertEqual(r["orden"], "VBoxManage modifyvm UbuntuSrv --memory=4096")
        self.assertEqual(r["nivel"], 1)
        iso = self.iso()
        for op, datos in (("crear", {"nombre": "Nueva", "sistema": "Windows 11", "ruta": iso}), ("red", {"adaptador": 2, "tipo": "nat"}),
                          ("disco_nuevo", {"gb": 2}), ("clonar", {"nombre": "C"}), ("exportar", {}), ("borrar", {}),
                          ("red_solo_anfitrion", {}), ("red_nat", {"nombre": "R", "valor": "10.2.2.0/24"}), ("apagar_forzado", {}),
                          ("encender", {}), ("iso", {"ruta": iso})):
            datos = dict(datos)
            if op not in ("crear", "red_solo_anfitrion", "red_nat"):
                datos["maquina"] = "UbuntuSrv"
            r = vbox.previsto(op, datos, "es", [iso])
            self.assertIn(r["estado"], ("previsto", "ya_estaba"), (op, r["texto"]))
            self.assertTrue(r["orden"] or r["estado"] == "ya_estaba", op)
        self.sin_cambios()
        self.assertEqual([m["nombre"] for m in self.vb.maquinas.values()], ["UbuntuSrv"])

    def test_los_de_nivel_dos_dicen_que_se_pierde(self):
        self.vb.maquina("PC-W11", estado="running")
        self.hacer("instantanea", nombre="uno")
        for op, maquina, datos, pierde in (("borrar", "UbuntuSrv", {}, "No se puede deshacer"),
                                           ("restaurar", "UbuntuSrv", {"nombre": "uno"}, "desde esa instantánea"),
                                           ("borrar_instantanea", "UbuntuSrv", {"nombre": "uno"}, "volver a ese punto"),
                                           ("apagar_forzado", "PC-W11", {}, "quitarle el enchufe"),
                                           ("reiniciar", "PC-W11", {}, "se pierde lo no guardado")):
            r = vbox.previsto(op, dict(datos, maquina=maquina))
            self.assertEqual((r["estado"], r["nivel"]), ("previsto", 2), op)
            self.assertIn(pierde, r["datos"]["pierde"])
            self.assertIn(pierde, r["texto"])
        r = vbox.previsto("borrar", {"maquina": "UbuntuSrv"})
        self.assertIn("discos (1, ", r["datos"]["pierde"])

    def test_quitar_una_red_que_usan_es_de_nivel_dos(self):
        self.vb.natnet("RedClase", "10.0.10.0/24")
        self.m["nics"][2].update(tipo="natnetwork", red="RedClase")
        r = vbox.previsto("quitar_red_nat", {"nombre": "RedClase"})
        self.assertEqual(r["nivel"], 2)
        self.assertIn("«UbuntuSrv»", r["datos"]["pierde"])
        self.m["estado"] = "running"
        self.assertEqual(vbox.hacer("quitar_red_nat", {"nombre": "RedClase"})["estado"], "ocupado")
        self.sin_cambios()

    def test_validar(self):
        self.assertEqual(vbox.validar("memoria", {"maquina": "UbuntuSrv", "memoria": 4096}), "")
        self.assertIn("entre 4 y 14336", vbox.validar("memoria", {"maquina": "UbuntuSrv", "memoria": 99999}))
        self.assertIn("«NoHay»", vbox.validar("cpus", {"maquina": "NoHay", "cpus": 2}))
        self.assertIn("del 1 al 4", vbox.validar("red", {"maquina": "UbuntuSrv", "adaptador": 7, "tipo": "nat"}))
        self.assertIn("no es una operación", vbox.validar("formatear", {}))
        self.assertEqual(vbox.validar("crear", {"nombre": "Nueva", "sistema": "Ubuntu"}), "")
        self.sin_cambios()


# ---------------------------------------------------------------- textos


class Textos(Base):
    def test_cada_texto_en_tres_idiomas_con_los_mismos_huecos(self):
        for clave, trio in vbox.T.items():
            self.assertEqual(len(trio), 3, clave)
            self.assertTrue(all(isinstance(t, str) and t for t in trio), clave)
            huecos = [sorted(re.findall(r"\{(\w+)\}", t)) for t in trio]
            self.assertTrue(huecos[0] == huecos[1] == huecos[2], clave)

    def test_ningun_texto_repetido_en_la_tabla(self):      # (una clave repetida tapa a la otra sin avisar)
        tabla = next(n.value for n in ast.walk(ast.parse(Path(vbox.__file__).read_text(encoding="utf-8")))
                     if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "T")
        claves = [k.value for k in tabla.keys]
        self.assertEqual(sorted({k for k in claves if claves.count(k) > 1}), [])

    def test_cada_texto_que_se_usa_existe(self):
        fuente = Path(vbox.__file__).read_text(encoding="utf-8")
        usadas = set(re.findall(r"""\b_?t\(\s*["'](\w+)["']\s*[,)]""", fuente))
        self.assertTrue(usadas)
        self.assertEqual(usadas - set(vbox.T), set())

    def test_en_catalan_y_en_ingles(self):
        r = self.hacer("memoria", "ca", memoria=4096)
        self.assertEqual(r["texto"], "Memòria de «UbuntuSrv»: 2048 MB → 4096 MB. Fet i comprovat.")
        r = self.hacer("cpus", "en", cpus=2)
        self.assertEqual(r["texto"], "Processors of «UbuntuSrv»: 1 → 2. Done and checked.")
        self.assertIn("A VirtualBox no hi ha cap màquina", self.hacer("cpus", "ca", maquina="NoHay", cpus=2)["texto"])
        self.assertIn("ja estava així", self.hacer("cpus", "ca", cpus=2)["texto"])
        self.m["estado"] = "running"
        self.assertIn("has to be shut down first", self.hacer("video", "en", valor=32)["texto"])
        self.assertIn("ninguna", self.hacer("consultar", "fr")["texto"] + " ninguna")      # idioma raro: castellano

    def test_textos_llanos_y_bien_escritos(self):
        self.assertIn("el primer parell ha de ser parell", vbox.T["mac_mal"][1])
        self.assertTrue(vbox.T["m_discos"][1].startswith("Discs i DVD"))
        for clave, trio in vbox.T.items():      # sin los nombres de dentro de las operaciones («red_nat», «mac»…)
            for t in trio:
                self.assertIsNone(re.search(r"(operación|operació|operation) «", t), clave)
        self.assertEqual([vbox._como_entrar(2222, 22, i) for i in vbox.IDIOMAS],
                         ["ssh -p 2222 usuario@127.0.0.1", "ssh -p 2222 usuari@127.0.0.1", "ssh -p 2222 user@127.0.0.1"])
        self.assertEqual(vbox._como_entrar(3390, 3389, "ca"), "127.0.0.1:3390 (Escriptori remot)")
        r = self.hacer("puerto", "en", nombre="ssh", puerto_pc=2222, puerto_maquina=22)
        self.assertIn("ssh -p 2222 user@127.0.0.1", r["texto"])

    def test_sin_rutas_absolutas_ni_el_usuario(self):
        iso = self.iso()
        (self.casa / "datos").mkdir()
        textos = [iso, "~/datos"]
        resultados = [self.hacer("disco_nuevo", gb=1), self.hacer("iso", textos=textos, ruta=iso),
                      self.hacer("carpeta", textos=textos, ruta="~/datos"), self.hacer("exportar"),
                      self.hacer("consultar"), vbox.hacer("espacio", {}), vbox.previsto("crear", {"nombre": "N", "sistema": "Ubuntu"}),
                      self.hacer("iso", textos=["otra"], ruta=str(self.casa / "isos" / "nada.iso"))]
        for r in resultados:
            for campo in ("texto", "orden", "antes", "ahora"):
                self.assertNotIn(str(self.raiz), str(r[campo]), (r["op"], campo, r[campo]))
                self.assertNotIn(os.path.realpath(self.raiz), str(r[campo]), (r["op"], campo))
        ficha = self.hacer("consultar")
        self.assertNotIn(str(self.raiz), repr(ficha["datos"]))

    def test_la_ficha(self):
        self.m["nics"][1]["reglas"].append("ssh,tcp,127.0.0.1,2222,,22")
        self.m["instantaneas"].append({"nombre": "uno", "uuid": "11111111-2222-3333-4444-555555555555", "copia": {}})
        self.m["actual"] = "11111111-2222-3333-4444-555555555555"
        r = self.hacer("consultar")
        f = r["datos"]
        self.assertEqual((f["memoria"], f["cpus"], f["estado"], f["firmware"]), (2048, 1, "poweroff", "bios"))
        self.assertEqual(f["adaptadores"][0]["tipo"], "nat")
        self.assertEqual(f["reglas"], [{"nombre": "ssh", "proto": "tcp", "ip": "127.0.0.1", "pp": "2222", "pm": "22"}])
        self.assertEqual(f["instantaneas"], [{"nombre": "uno", "actual": True}])
        self.assertEqual([d["tipo"] for d in f["discos"]], ["hdd", "dvd"])
        for trozo in ("«UbuntuSrv» (Ubuntu (64-bit)): apagada", "Adaptador 1: NAT", "ssh 127.0.0.1:2222 → 22", "uno (la actual)"):
            self.assertIn(trozo, r["texto"])

    def test_redes_y_espacio(self):
        self.vb.natnet("RedClase", "10.0.10.0/24")
        self.m["nics"][2].update(tipo="natnetwork", red="RedClase")
        r = vbox.hacer("redes", {})
        self.assertEqual(r["datos"]["nat"][0]["maquinas"], ["UbuntuSrv"])
        self.assertIn("«RedClase» 10.0.10.0/24 (la usan: «UbuntuSrv»)", r["texto"])
        self.assertEqual(vbox.hacer("espacio", {})["datos"]["libre_gb"], 200.0)
        self.assertEqual(vbox.hacer("sistemas", {"sistema": "windows 11"})["datos"]["sistemas"],
                         [{"id": "Windows11_64", "descripcion": "Windows 11 (64-bit)"}])


class ReglasSueltas(Base):
    """Reglas que no tenían ninguna prueba que fallara al quitarlas."""

    def test_exportar_no_sale_de_la_carpeta_de_maquinas_por_un_enlace(self):
        fuera = self.raiz / "fuera"
        fuera.mkdir()
        os.symlink(fuera, self.casa / "VirtualBox VMs" / "Exportadas")      # «Exportadas» lleva fuera
        r = self.hacer("exportar")
        self.assertEqual(r["estado"], "no_permitido")
        self.assertIn("fuera de la carpeta de máquinas", r["texto"])
        self.assertEqual(os.listdir(fuera), [])
        self.sin_cambios()

    def test_exportar_no_escribe_a_traves_de_un_enlace_roto(self):
        (self.casa / "VirtualBox VMs" / "Exportadas").mkdir()
        os.symlink(self.raiz / "fuera" / "x.ova", self.casa / "VirtualBox VMs" / "Exportadas" / "UbuntuSrv.ova")
        r = self.hacer("exportar")
        self.assertEqual(r["estado"], "no_permitido")
        self.assertIn("no lo sobrescribo", r["texto"])
        self.sin_cambios()

    def test_apagar_ensena_el_boton_de_apagado_no_el_de_cortar(self):
        u = self.vb.maquina("PC-W11", estado="running", ostype="Windows11_64")
        r = vbox.previsto("apagar", {"maquina": "PC-W11"})
        self.assertEqual(r["estado"], "previsto")
        self.assertIn("acpipowerbutton", r["orden"])
        self.assertNotIn("poweroff", r["orden"])
        self.assertEqual(self.vb.maquinas[u]["estado"], "running")
        self.sin_cambios()

    def test_borrar_solo_es_hecho_si_ya_no_esta(self):
        self.vb.mentira(("unregistervm", "--delete"))      # (VirtualBox dice que sí y no borra nada)
        r = self.hacer("borrar")
        self.assertEqual((r["ok"], r["estado"]), (False, "no_comprobado"))
        self.assertTrue((self.casa / "VirtualBox VMs" / "UbuntuSrv" / "UbuntuSrv.vbox").exists())

    def test_instantanea_con_un_nombre_que_ya_tiene_no_vale(self):
        self.assertHecho(self.hacer("instantanea", nombre="Antes"))
        r = self.hacer("instantanea", nombre="antes")
        self.assertEqual(r["estado"], "no_permitido")
        self.assertEqual(len([c for c in self.vb.ordenes("snapshot") if "take" in c]), 1)

    def test_regla_con_el_mismo_nombre_y_otros_datos_no_es_ya_estaba(self):
        self.m["nics"][1]["reglas"].append("ssh,tcp,127.0.0.1,2222,,22")
        r = self.hacer("puerto", nombre="ssh", puerto_pc=2223, puerto_maquina=22)
        self.assertEqual((r["ok"], r["estado"]), (False, "no_permitido"))
        self.assertIn("con otros datos", r["texto"])
        self.sin_cambios()


# ---------------------------------------------------------------- lo que vio la primera prueba con el VirtualBox de verdad


class PruebaReal(Base):
    """Lo que rechazó VirtualBox 7.2.22 en la primera prueba real (y la falsa aceptaba): ahora la falsa lo rechaza igual
    y vbox.py manda la forma que sí funciona."""

    def test_la_falsa_rechaza_las_formas_que_rechaza_el_de_verdad(self):
        vb, u = self.vb, self.u
        for args in (["storagectl", u, "--name=SATA", "--portcount=3"], ["storagectl", u, "--name=IDE", "--add=ide"],
                     ["storagectl", u, "--name=IDE", "--remove"]):
            ok, _out, err = vb(args)
            self.assertFalse(ok, args)
            self.assertTrue(err.startswith("Oracle VirtualBox Command Line Management Interface"), err)
            self.assertIn("error: Too few parameters", err)
        self.assertTrue(vb(["storagectl", u, "--name", "SATA", "--portcount", "3"])[0])
        self.assertEqual(self.m["ctls"][0]["puertos"], 3)
        self.assertTrue(vb(["storagectl", u, "--name=SATA2", "--add=sata", "--controller=IntelAhci"])[0])      # 4: llega
        vb.natnet("RedClase", "10.0.10.0/24")
        ok, _out, err = vb(["natnetwork", "remove", "--netname=RedClase"])
        self.assertEqual((ok, "error: Not enough parameters" in err), (False, True))
        self.assertIn("RedClase", vb.natnets)
        ok, _out, err = vb(["dhcpserver", "modify", "--network=RedClase", "--lower-ip=10.0.10.100", "--upper-ip=10.0.10.200"])
        self.assertEqual((ok, err), (False, "VBoxManage: error: DHCP server does not exist"))
        self.assertTrue(vb(["natnetwork", "remove", "--netname", "RedClase"])[0])
        self.assertEqual(vb.natnets, {})
        # «additions» en un puerto sin lector: VirtualBox lo toma por un archivo de la carpeta actual
        ok, _out, err = vb(["storageattach", u, "--storagectl=SATA", "--port=2", "--device=0", "--type=dvddrive",
                            "--medium=additions"])
        self.assertFalse(ok)
        self.assertIn(f"Could not find file for the medium '{os.path.join(os.getcwd(), 'additions')}'", err)
        self.assertTrue(vb(["storageattach", u, "--storagectl=SATA", "--port=1", "--device=0", "--type=dvddrive",
                            "--medium=additions"])[0])      # con un lector ya puesto, sí
        self.assertEqual(self.m["ranuras"][("SATA", 1, 0)]["medio"], vb.additions_iso)
        vb.additions_iso = ""
        self.assertFalse(vb(["storageattach", u, "--storagectl=SATA", "--port=1", "--device=0", "--type=dvddrive",
                             "--medium=additions"])[0])      # sin ISO en el PC, tampoco
        self.assertEqual(vb.desconocidas, [])

    def test_el_error_es_el_renglon_de_error_y_nunca_la_cabecera(self):
        sintaxis = ("Oracle VirtualBox Command Line Management Interface Version 7.2.22\nCopyright (C) 2005-2025 Oracle\n\n"
                    "VBoxManage: error: Too few parameters\nUsage:\n\nVBoxManage storagectl <uuid|vmname> --name=<name>\n")
        estado, texto = vbox._traducir(sintaxis, "es")
        self.assertEqual(estado, "error")
        self.assertNotIn("Oracle", texto)
        self.assertIn("no ha entendido la orden", texto)
        self.assertIn("Too few parameters", texto)
        self.assertIn("fallo de esta app", texto)
        self.assertEqual(vbox._traducir("VBoxManage: error: DHCP server does not exist", "es")[1],
                         "VirtualBox no lo ha dejado hacer: DHCP server does not exist")
        self.assertEqual(vbox._traducir("Oracle VirtualBox Command Line Management Interface Version 7.2.22\n\n"
                                        "VBoxManage: error: Algo raro\nVBoxManage: error: Details: code E_FAIL", "es")[1],
                         "VirtualBox no lo ha dejado hacer: Algo raro")
        self.vb.fallo(("modifyvm",), sintaxis)
        r = self.hacer("cpus", cpus=2)
        self.assertNotIn("Oracle", r["texto"])
        self.assertIn("Too few parameters", r["texto"])

    def test_el_valor_suelto_nunca_vacio_ni_con_guion(self):
        c = vbox._Op("quitar_red_nat", {}, "es", None, "hacer", None)
        for malo in ("", "  ", "-x", "--help", "a\x07b", None):
            with self.assertRaises(vbox._NoVale, msg=repr(malo)):
                c.par("--netname", malo)
        self.assertEqual(c.par("--netname", "RedClase"), ["--netname", "RedClase"])
        # una red NAT que alguien llamó «-x» fuera de la app: no se manda «natnetwork remove --netname -x»
        self.vb.natnet("-x", "10.3.3.0/24")
        self.assertIn("empezar por «-»", vbox.validar("quitar_red_nat", {"nombre": "-x"}))
        self.assertEqual(vbox.hacer("quitar_red_nat", {"nombre": "-x"})["estado"], "no_permitido")
        # una controladora llamada «-SATA» y llena: no se manda «storagectl … --name -SATA»
        u2 = self.vb.maquina("Rara", disco=False, dvd=False)
        m = self.vb.maquinas[u2]
        m["ctls"] = [{"nombre": "-SATA", "tipo": "IntelAhci", "puertos": 1, "max": 30}]
        m["ranuras"][("-SATA", 0, 0)] = {"clase": "hdd", "medio": "x.vdi", "uuid": ""}
        for r in (vbox.previsto("disco_nuevo", {"maquina": "Rara", "gb": 1}), self.hacer("disco_nuevo", maquina="Rara", gb=1)):
            self.assertEqual(r["estado"], "no_permitido", r["texto"])
            self.assertIn("«-SATA»", r["texto"])
        self.sin_cambios()

    def test_guest_additions_sin_la_iso_en_el_ordenador(self):
        for quitar in (lambda: os.remove(self.vb.additions_iso), lambda: setattr(self.vb, "additions_iso", "")):
            quitar()
            r = self.hacer("guest_additions")
            self.assertEqual(r["estado"], "no_encontrado")
            self.assertIn("no está la ISO de las Guest Additions", r["texto"])
            self.assertIn("virtualbox-guest-additions-iso", r["texto"])
            self.assertNotIn("VERR_", r["texto"])
            self.assertIn("Guest Additions", vbox.validar("guest_additions", {"maquina": "UbuntuSrv"}))
        self.assertIn("Les Guest Additions".lower(), self.hacer("guest_additions", "ca")["texto"].lower())
        self.sin_cambios()

    def test_guest_additions_sin_lector_por_la_ruta_entera(self):
        u2 = self.vb.maquina("SinLector", dvd=False)          # SATA de 2 puertos: el 0 con el disco, el 1 libre
        self.assertHecho(self.hacer("guest_additions", maquina="SinLector"))
        self.assertEqual(self.vb.cambios(), [("storageattach", u2, "--storagectl=SATA", "--port=1", "--device=0",
                                              "--type=dvddrive", f"--medium={self.vb.additions_iso}")])
        self.assertEqual(self.hacer("guest_additions", maquina="SinLector")["estado"], "ya_estaba")
        u3 = self.vb.maquina("Llena", dvd=False)
        self.vb.maquinas[u3]["ctls"][0]["puertos"] = 1         # sin sitio: hay que ampliar la controladora
        r = vbox.previsto("guest_additions", {"maquina": "Llena"})
        self.assertIn("storagectl Llena --name SATA --portcount 2", r["orden"])
        self.assertHecho(self.hacer("guest_additions", maquina="Llena"))
        self.assertEqual(self.vb.cambios()[-2:], [
            ("storagectl", u3, "--name", "SATA", "--portcount", "2"),
            ("storageattach", u3, "--storagectl=SATA", "--port=1", "--device=0", "--type=dvddrive",
             f"--medium={self.vb.additions_iso}")])

    def test_lector_nuevo_que_no_se_pone_deja_la_controladora_como_estaba(self):
        u3 = self.vb.maquina("Llena", dvd=False)
        self.vb.maquinas[u3]["ctls"][0]["puertos"] = 1
        self.vb.fallo(("storageattach",), "VBoxManage: error: algo")
        r = self.hacer("guest_additions", maquina="Llena")
        self.assertEqual(r["estado"], "error")
        self.assertIn("no ha quedado nada a medias", r["texto"])
        self.assertEqual(self.vb.maquinas[u3]["ctls"][0]["puertos"], 1)
        self.assertEqual(self.vb.cambios()[-1], ("storagectl", u3, "--name", "SATA", "--portcount", "1"))

    def test_disco_nuevo_a_medias(self):
        # falla al crear el disco: la controladora vuelve a 2 puertos
        self.vb.fallo(("createmedium",), "VBoxManage: error: algo")
        r = self.hacer("disco_nuevo", gb=1)
        self.assertEqual(r["estado"], "error")
        self.assertIn("no ha quedado nada a medias", r["texto"])
        self.assertEqual(self.m["ctls"][0]["puertos"], 2)
        # falla lo primero (ampliar la controladora): no se ha creado nada y no dice que haya deshecho nada
        self.vb.fallo(("storagectl",), "VBoxManage: error: algo")
        r = self.hacer("disco_nuevo", gb=1)
        self.assertEqual(r["texto"], "VirtualBox no lo ha dejado hacer: algo")
        # falla al conectarlo y tampoco se puede deshacer: dice exactamente qué ha quedado
        self.vb.fallo(("storageattach",), "VBoxManage: error: algo")
        self.vb.fallo(("closemedium",), "VBoxManage: error: no")
        self.vb.fallo(("--portcount", "2"), "VBoxManage: error: no")
        r = self.hacer("disco_nuevo", gb=1)
        self.assertEqual(r["estado"], "error")
        self.assertNotIn("no ha quedado nada a medias", r["texto"])
        self.assertIn("ha quedado: el disco «~/VirtualBox VMs/UbuntuSrv/UbuntuSrv-disco2.vdi», sin conectar", r["texto"])
        self.assertIn("la controladora «SATA» de «UbuntuSrv» con 3 puertos (antes 2", r["texto"])

    def test_red_nat_enciende_o_apaga_su_dhcp(self):
        r = vbox.previsto("red_nat", {"nombre": "RedClase", "valor": "10.0.10.0/24"})
        self.assertEqual(r["texto"], "Red NAT nueva «RedClase» (10.0.10.0/24) con DHCP de la 10.0.10.100 a la 10.0.10.200")
        self.assertEqual(r["orden"].splitlines(), [      # «previsto» enseña las órdenes de verdad
            "VBoxManage natnetwork add --netname=RedClase --network=10.0.10.0/24 --enable --dhcp=on",
            "VBoxManage dhcpserver add --network=RedClase --server-ip=10.0.10.2 --netmask=255.255.255.0 "
            "--lower-ip=10.0.10.100 --upper-ip=10.0.10.200 --enable"])
        self.assertHecho(vbox.hacer("red_nat", {"nombre": "RedClase", "valor": "10.0.10.0/24", "modo": "sin DHCP"}))
        self.assertEqual((self.vb.natnets["RedClase"]["dhcp"], self.vb.dhcps), (False, {}))
        r = vbox.hacer("red_nat", {"nombre": "RedClase", "valor": "10.0.10.0/24"})      # sin decir nada: con DHCP
        self.assertHecho(r)
        self.assertIn("le activo el DHCP, de la 10.0.10.100 a la 10.0.10.200", r["texto"])
        self.assertEqual(vbox.hacer("red_nat", {"nombre": "RedClase", "valor": "10.0.10.0/24", "dhcp": True})["estado"],
                         "ya_estaba")
        r = vbox.hacer("red_nat", {"nombre": "RedClase", "valor": "10.0.10.0/24", "dhcp": "off"})
        self.assertHecho(r)
        self.assertIn("le apago el DHCP, y le quito el servidor DHCP que quedaba de antes", r["texto"])
        add = ("dhcpserver", "add", "--network=RedClase", "--server-ip=10.0.10.2", "--netmask=255.255.255.0",
               "--lower-ip=10.0.10.100", "--upper-ip=10.0.10.200", "--enable")
        self.assertEqual(self.vb.cambios(), [
            ("natnetwork", "add", "--netname=RedClase", "--network=10.0.10.0/24", "--enable", "--dhcp=off"),
            ("natnetwork", "modify", "--netname=RedClase", "--dhcp=on"), add,
            ("natnetwork", "modify", "--netname=RedClase", "--dhcp=off"), ("dhcpserver", "stop", "--network=RedClase"),
            ("dhcpserver", "remove", "--network=RedClase")])
        self.assertEqual(self.vb.dhcps, {})
        self.assertEqual(vbox.hacer("red_nat", {"nombre": "Otra", "valor": "10.0.11.0/24", "modo": "rango"})["estado"],
                         "no_permitido")

    def test_portapapeles_en_marcha_a_medias(self):
        self.vb.maquina("PC-W11", estado="running", additions=True)
        self.vb.fallo(("draganddrop",), "VBoxManage: error: algo")
        r = self.hacer("portapapeles", maquina="PC-W11", modo="bidireccional")
        self.assertEqual(r["estado"], "error")
        self.assertIn("no ha quedado nada a medias", r["texto"])
        self.assertEqual(self.vb.por_nombre("PC-W11")["clipboard"], "disabled")
        self.vb.fallo(("draganddrop",), "VBoxManage: error: algo")
        self.vb.fallo(("clipboard", "mode", "disabled"), "VBoxManage: error: no")
        r = self.hacer("portapapeles", maquina="PC-W11", modo="bidireccional")
        self.assertIn("ha quedado: el portapapeles de «PC-W11» en «en los dos sentidos»", r["texto"])

    def test_red_en_marcha_a_medias_vuelve_a_su_red_y_al_cable(self):
        self.vb.maquina("PC-W11", estado="running", nics={1: ("nat", ""), 2: ("nat", "")})
        self.vb.fallo(("setlinkstate2", "on"), "VBoxManage: error: algo")
        r = self.hacer("red", maquina="PC-W11", adaptador=2, tipo="intnet", red="RedClase")
        self.assertEqual(r["estado"], "error")
        self.assertIn("no ha quedado nada a medias", r["texto"])
        nic = self.vb.por_nombre("PC-W11")["nics"][2]
        self.assertEqual((nic["tipo"], nic["cable"]), ("nat", True))

    def test_red_en_marcha_con_el_cable_quitado_no_lo_enchufa(self):
        u2 = self.vb.maquina("PC-W11", estado="running", nics={1: ("nat", ""), 2: ("nat", "")})
        self.vb.por_nombre("PC-W11")["nics"][2]["cable"] = False
        self.assertHecho(self.hacer("red", maquina="PC-W11", adaptador=2, tipo="intnet", red="RedClase"))
        self.assertEqual(self.vb.cambios(), [("controlvm", u2, "nic2", "intnet", "RedClase")])
        self.assertFalse(self.vb.por_nombre("PC-W11")["nics"][2]["cable"])

    def test_red_solo_anfitrion_que_no_se_puede_quitar_lo_dice(self):
        self.vb.fallo(("dhcpserver",))
        self.vb.fallo(("hostonlyif", "remove"), "VBoxManage: error: no")
        r = vbox.hacer("red_solo_anfitrion", {})
        self.assertEqual(r["estado"], "error")
        self.assertNotIn("no ha quedado nada a medias", r["texto"])
        self.assertIn("ha quedado: la red solo anfitrión «vboxnet0»", r["texto"])

    def test_exportar_a_medias_no_deja_el_archivo_ni_la_carpeta(self):
        exportadas = self.casa / "VirtualBox VMs" / "Exportadas"
        ova = exportadas / "UbuntuSrv.ova"
        self.vb.fallo(("export",), "VBoxManage: error: Appliance write failed", efecto=lambda: ova.write_bytes(b"a medias"))
        r = self.hacer("exportar")
        self.assertEqual(r["estado"], "error")
        self.assertIn("no ha quedado nada a medias", r["texto"])
        self.assertFalse(exportadas.exists())
        exportadas.mkdir()                                      # la carpeta ya estaba (con algo dentro): se queda
        (exportadas / "otra.ova").write_bytes(b"suya")
        self.vb.fallo(("export",), "VBoxManage: error: Appliance write failed", efecto=lambda: ova.write_bytes(b"a medias"))
        self.hacer("exportar")
        self.assertEqual(sorted(os.listdir(exportadas)), ["otra.ova"])
        self.vb.fallo(("export",), "VBoxManage: error: Appliance write failed")      # no deja nada: no dice que deshace
        self.assertEqual(self.hacer("exportar")["texto"], "VirtualBox no lo ha dejado hacer: Appliance write failed")

    def test_crear_sin_controladora_la_anade_con_opcion_valor(self):
        crear = self.vb._o_createvm

        def sin_controladora(a):
            out = crear(a)
            m = self.vb.por_nombre("Nueva")
            m["ctls"], m["ranuras"] = [], {}
            return out

        with mock.patch.object(self.vb, "_o_createvm", sin_controladora):
            self.assertHecho(vbox.hacer("crear", {"nombre": "Nueva", "sistema": "Ubuntu_64", "gb": 2}))
        u = self.vb.por_nombre("Nueva")["uuid"]
        self.assertIn(("storagectl", u, "--name", "SATA", "--add", "sata", "--controller", "IntelAhci", "--portcount", "2",
                       "--bootable", "on"), self.vb.cambios())


# ---------------------------------------------------------------- la puerta, el cerrojo y el entorno


# ---------------------------------------------------------------- el DHCP de las redes NAT (segunda prueba real)


ADD_10 = ("dhcpserver", "add", "--network=RedClase", "--server-ip=10.0.10.2", "--netmask=255.255.255.0",
          "--lower-ip=10.0.10.100", "--upper-ip=10.0.10.200", "--enable")
MODIFY_10 = ("dhcpserver", "modify", "--network=RedClase", "--lower-ip=10.0.10.100", "--upper-ip=10.0.10.200")
MODIFY_TODO_10 = ("dhcpserver", "modify", "--network=RedClase", "--server-ip=10.0.10.2", "--netmask=255.255.255.0",
                  "--lower-ip=10.0.10.100", "--upper-ip=10.0.10.200", "--enable")      # (nunca quitarlo y crearlo)
RESTART_10 = ("dhcpserver", "restart", "--network=RedClase")      # (nunca «natnetwork stop/start» para el reparto)
PROCESOS_REAL, EN_MARCHA_REAL = vbox._procesos, vbox._red_en_marcha      # (las de verdad, con un /proc fingido)
AVISO_EN_MARCHA = (" Ojo: la red está en marcha y su servidor DHCP no: el reparto empezará cuando la red vuelva a "
                   "arrancar (al apagar y encender las máquinas que la usan).")
AVISO_NO_SE = " Si la red está en marcha, el reparto empezará cuando vuelva a arrancar."
STOP_SRV_10 = ("dhcpserver", "stop", "--network=RedClase")
STOP_10 = ("natnetwork", "stop", "--netname", "RedClase")
REMOVE_10 = ("natnetwork", "remove", "--netname", "RedClase")


class DhcpRedNat(Base):
    """El reparto de direcciones de una red NAT, como lo midió la segunda prueba real con VirtualBox 7.2.22: la red se
    crea sin servidor DHCP, se le crea («dhcpserver add») o se le cambia («dhcpserver modify»), se comprueba en «list
    dhcpservers», y al quitar la red se quita también su servidor."""

    def red_nat(self, **datos):
        datos = dict({"nombre": "RedClase", "valor": "10.0.10.0/24"}, **datos)
        return vbox.hacer("red_nat", datos)

    def test_la_falsa_como_el_de_verdad(self):
        vb = self.vb
        self.assertTrue(vb(["natnetwork", "add", "--netname=N1", "--network=10.200.79.0/24", "--enable", "--dhcp=on"])[0])
        self.assertIn("DHCP Server:  Yes", vb(["list", "natnets"])[1])
        self.assertEqual(vb(["list", "dhcpservers"]), (True, "", ""))      # «add --dhcp on» NO crea el servidor
        ok, _out, err = vb(["dhcpserver", "modify", "--netname=N1", "--lower-ip=10.200.79.100", "--upper-ip=10.200.79.200"])
        self.assertEqual((ok, err), (False, "VBoxManage: error: DHCP server does not exist"))
        add = ["dhcpserver", "add", "--network=N1", "--server-ip=10.200.79.2", "--netmask=255.255.255.0",
               "--lower-ip=10.200.79.100", "--upper-ip=10.200.79.200", "--enable"]
        self.assertTrue(vb(add)[0])
        self.assertFalse(vb(add)[0])                                       # ya existe
        salida = vb(["list", "dhcpservers"])[1]
        for renglon in ("NetworkName:    N1", "Dhcpd IP:       10.200.79.2", "LowerIPAddress: 10.200.79.100",
                        "UpperIPAddress: 10.200.79.200", "NetworkMask:    255.255.255.0", "Enabled:        Yes"):
            self.assertIn(renglon, salida.splitlines())
        # con espacios también vale; y con servidor, «modify» cambia el rango
        self.assertTrue(vb(["dhcpserver", "add", "--network", "N2", "--server-ip", "10.201.79.2", "--netmask",
                            "255.255.255.0", "--lower-ip", "10.201.79.100", "--upper-ip", "10.201.79.200", "--enable"])[0])
        self.assertTrue(vb(["dhcpserver", "modify", "--network=N1", "--lower-ip=10.200.79.110", "--upper-ip=10.200.79.120"])[0])
        self.assertEqual((vb.dhcps["N1"]["de"], vb.dhcps["N1"]["a"]), ("10.200.79.110", "10.200.79.120"))
        self.assertTrue(vb(["natnetwork", "remove", "--netname", "N1"])[0])
        self.assertIn("N1", vb.dhcps)                                      # huérfano
        self.assertTrue(vb(["dhcpserver", "remove", "--network=N1"])[0])
        ok, _out, err = vb(["dhcpserver", "remove", "--network=N1"])
        self.assertEqual((ok, err), (False, "VBoxManage: error: Failed to find DHCP server for network 'N1'"))
        self.assertTrue(vb(["dhcpserver", "remove", "--network", "N2"])[0])
        self.assertEqual(vb.dhcps, {})

    def test_la_falsa_con_redes_en_marcha_como_el_de_verdad(self):
        vb = self.vb
        vb.natnet("N1", "10.200.79.0/24")
        start, stop = ["natnetwork", "start", "--netname", "N1"], ["natnetwork", "stop", "--netname", "N1"]
        srv_stop, srv_start = ["dhcpserver", "stop", "--network=N1"], ["dhcpserver", "start", "--network=N1"]
        restart = ["dhcpserver", "restart", "--network=N1"]
        ya_va = (False, "", "VBoxManage: error: Cannot start DHCP server because it is already running (pid 4242)")
        no_reinicia = (False, "", "VBoxManage: error: Failed to restart the server")
        self.assertTrue(vb(start)[0])      # sin servidor: VirtualBox pone el de fábrica
        self.assertEqual(vb.dhcps["N1"], {"ip": "10.200.79.2", "mascara": "255.255.255.0", "de": "10.200.79.3",
                                          "a": "10.200.79.254", "activo": True})
        self.assertEqual(sorted(vb.procesos()), [("VBoxNetDHCP", "N1"), ("VBoxNetNAT", "N1")])
        self.assertEqual(vb.lineas_de_procesos("VBoxNetNAT"), [["/usr/lib/virtualbox/VBoxNetNAT", "--network", "N1"]])
        self.assertEqual(vb.lineas_de_procesos("VBoxNetDHCP")[0][1:3], ["--comment", "N1"])
        self.assertEqual(vb.sueltos(), [])
        self.assertEqual(vb(start), ya_va)                            # ya en marcha: rc=2
        self.assertTrue(vb(stop)[0])
        self.assertEqual(vb.procesos(), [("VBoxNetDHCP", "N1")])      # (tras el «start» repetido, el DHCP queda suelto)
        # con ese suelto la red ya no arranca (rc=2 y sin VBoxNetNAT); «dhcpserver stop» lo arregla (medido)
        self.assertEqual(vb(start), ya_va)
        self.assertEqual((vb.natnets["N1"]["activa"], vb.sueltos()), (False, [("VBoxNetDHCP", "N1")]))
        self.assertTrue(vb(srv_stop)[0])
        self.assertEqual(vb.procesos(), [])
        self.assertTrue(vb(stop)[0])                                  # parada: también va bien
        self.assertTrue(vb(start)[0])
        modify = ["dhcpserver", "modify", "--network=N1", "--lower-ip=10.200.79.100", "--upper-ip=10.200.79.200"]
        self.assertTrue(vb(modify)[0])
        self.assertEqual((vb.dhcps["N1"]["de"], vb.reparto("N1")), ("10.200.79.100", ("10.200.79.3", "10.200.79.254")))
        self.assertTrue(vb(restart)[0])      # funcionando: entra el rango nuevo (y su archivo lo lleva)
        self.assertEqual((vb.reparto("N1"), vb.archivos["N1"]["de"]), (("10.200.79.100", "10.200.79.200"), "10.200.79.100"))
        self.assertEqual(vb(["dhcpserver", "add", "--network=N1", "--server-ip=10.200.79.2", "--netmask=255.255.255.0",
                             "--lower-ip=10.200.79.100", "--upper-ip=10.200.79.200", "--enable"]),
                         (False, "", "VBoxManage: error: DHCP server already exists"))
        self.assertTrue(vb(["natnetwork", "modify", "--netname=N1", "--dhcp=off"])[0])
        self.assertEqual(("N1" in vb.dhcps, vb.reparto("N1") is not None), (True, True))      # ni lo quita ni lo para
        vb.natnets["N1"]["dhcp"] = True
        self.assertTrue(vb(srv_stop)[0])
        self.assertTrue(vb(srv_stop)[0])                              # parado: también va bien
        self.assertEqual(vb.procesos(), [("VBoxNetNAT", "N1")])
        # la red en marcha y su servidor parado: «restart» falla (solo vale si está funcionando; medido)
        self.assertEqual(vb(restart), no_reinicia)
        # «dhcpserver start» lo arranca; repetido, rc=1; el de siempre va de la mano de la red: «stop» para los dos
        self.assertTrue(vb(srv_start)[0])
        self.assertEqual(vb(srv_start), (False, "", "VBoxManage: error: Failed to start the server"))
        self.assertEqual(vb.sueltos(), [])
        self.assertTrue(vb(stop)[0])
        self.assertEqual(vb.procesos(), [])
        self.assertEqual(vb(restart), no_reinicia)                    # la red parada
        # «dhcpserver start» con la red parada: un servidor suelto, y con él la red no arranca (medido)
        self.assertTrue(vb(srv_start)[0])
        self.assertEqual((vb.procesos(), vb.sueltos()), ([("VBoxNetDHCP", "N1")], [("VBoxNetDHCP", "N1")]))
        self.assertEqual(vb(start), ya_va)
        self.assertTrue(vb(stop)[0])
        self.assertEqual(vb.procesos(), [("VBoxNetDHCP", "N1")])      # «natnetwork stop» no lo para
        self.assertTrue(vb(srv_stop)[0])
        # quitar y crear el servidor con la red en marcha: «add» no arranca nada, «restart» falla, y el que arranca
        # «dhcpserver start» ya no va de la mano de la red: «natnetwork stop» lo deja vivo (medido)
        self.assertTrue(vb(start)[0])
        self.assertTrue(vb(srv_stop)[0])
        self.assertTrue(vb(["dhcpserver", "remove", "--network=N1"])[0])
        self.assertTrue(vb(["dhcpserver", "add", "--network=N1", "--server-ip=10.200.79.2", "--netmask=255.255.255.0",
                            "--lower-ip=10.200.79.110", "--upper-ip=10.200.79.120", "--enable"])[0])
        self.assertEqual(vb.procesos(), [("VBoxNetNAT", "N1")])
        self.assertEqual(vb(restart), no_reinicia)
        self.assertEqual(vb.archivos["N1"]["de"], "10.200.79.100")    # (su archivo, aún el de antes)
        self.assertTrue(vb(srv_start)[0])
        self.assertEqual((vb.archivos["N1"]["de"], vb.sueltos()), ("10.200.79.110", [("VBoxNetDHCP", "N1")]))
        self.assertTrue(vb(stop)[0])
        self.assertEqual(vb.procesos(), [("VBoxNetDHCP", "N1")])
        self.assertTrue(vb(srv_stop)[0])
        # «modify» cambia también la dirección y la máscara, aunque venga de otra subred; con «restart» entra (medido)
        self.assertTrue(vb(["dhcpserver", "remove", "--network=N1"])[0])
        self.assertTrue(vb(["dhcpserver", "add", "--network=N1", "--server-ip=192.168.77.2", "--netmask=255.255.255.0",
                            "--lower-ip=192.168.77.10", "--upper-ip=192.168.77.20", "--enable"])[0])
        self.assertTrue(vb(["dhcpserver", "modify", "--network=N1", "--server-ip=10.200.79.2", "--netmask=255.255.255.0",
                            "--lower-ip=10.200.79.100", "--upper-ip=10.200.79.200", "--enable"])[0])
        self.assertEqual(vb.dhcps["N1"], {"ip": "10.200.79.2", "mascara": "255.255.255.0", "de": "10.200.79.100",
                                          "a": "10.200.79.200", "activo": True})
        self.assertTrue(vb(start)[0])
        self.assertTrue(vb(["dhcpserver", "modify", "--network=N1", "--server-ip=10.200.79.5", "--netmask=255.255.0.0",
                            "--lower-ip=10.200.79.130", "--upper-ip=10.200.79.140"])[0])
        self.assertEqual(vb.vivos["N1"]["ip"], "10.200.79.2")         # funcionando, aún con lo de antes
        self.assertTrue(vb(restart)[0])
        self.assertEqual(vb.archivos["N1"], {"ip": "10.200.79.5", "mascara": "255.255.0.0", "de": "10.200.79.130",
                                             "a": "10.200.79.140"})
        self.assertEqual(vb.sueltos(), [])                            # (el «restart» no lo suelta de la red)
        # quitarla en marcha deja sus procesos huérfanos; crear otra con el nombre y pararla, los para
        self.assertTrue(vb(["natnetwork", "remove", "--netname", "N1"])[0])
        self.assertEqual(sorted(vb.procesos()), [("VBoxNetDHCP", "N1"), ("VBoxNetNAT", "N1")])
        self.assertEqual(vb(stop), (False, "", "VBoxManage: error: NATNetwork server does not exist"))
        self.assertTrue(vb(["natnetwork", "add", "--netname=N1", "--network=10.200.79.0/24", "--enable", "--dhcp=on"])[0])
        self.assertTrue(vb(stop)[0])
        self.assertEqual(vb.procesos(), [])
        # quitar el servidor funcionando sin pararlo deja su proceso suelto (supuesto); parado antes, no
        self.assertTrue(vb(start)[0])
        self.assertTrue(vb(["dhcpserver", "remove", "--network=N1"])[0])
        self.assertEqual(sorted(vb.procesos()), [("VBoxNetDHCP", "N1"), ("VBoxNetNAT", "N1")])
        self.assertEqual(vb.sueltos(), [("VBoxNetDHCP", "N1")])
        vb.sin_proc = True
        self.assertIsNone(vb.lineas_de_procesos("VBoxNetNAT"))      # sin /proc: no se sabe

    def test_mirar_si_la_red_esta_en_marcha(self):
        # con un /proc fingido de verdad (nunca el del ordenador): primero el nombre del proceso, luego sus argumentos
        vb = self.vb
        vb.natnet("RedClase", "10.0.10.0/24", activa=True)
        vb.natnet("RedClase-2", "10.0.11.0/24")      # parada, con un nombre que empieza igual
        proc = vb.escribir_proc(str(self.raiz / "proc"))
        with mock.patch.object(vbox, "PROC", proc), mock.patch.object(vbox, "_procesos", PROCESOS_REAL):
            self.assertEqual(vbox._procesos("VBoxNetNAT"), [["/usr/lib/virtualbox/VBoxNetNAT", "--network", "RedClase"]])
            self.assertEqual([a[1:3] for a in vbox._procesos("VBoxNetDHCP")], [["--comment", "RedClase"]])
            self.assertIn(["python3", "mirar.py", "VBoxNetNAT", "--network", "RedClase-2"], vbox._procesos("python3"))
            self.assertIs(EN_MARCHA_REAL("RedClase"), True)
            self.assertIs(EN_MARCHA_REAL("RedClase-2"), False)      # (un programa la nombra, pero no es VBoxNetNAT)
            self.assertIs(EN_MARCHA_REAL("Red"), False)
        with mock.patch.object(vbox, "PROC", str(self.raiz / "no-hay")), mock.patch.object(vbox, "_procesos", PROCESOS_REAL):
            self.assertIsNone(EN_MARCHA_REAL("RedClase"))           # sin /proc: no se sabe
        with mock.patch.object(vbox, "PROC", "/proc"), self.assertRaises(AssertionError):
            PROCESOS_REAL("VBoxNetNAT")                             # bajo las pruebas, el de verdad nunca
        with mock.patch.object(vbox, "PROC", proc), mock.patch.dict(os.environ, {"SCRIPTS_ASIX_PRUEBAS": ""}), \
                mock.patch.object(vbox, "_procesos", PROCESOS_REAL):
            self.assertIs(EN_MARCHA_REAL("RedClase"), True)         # (fuera de las pruebas, el mismo camino)
        # un /proc en el que no sale este mismo programa (vacío, o el de otro espacio de procesos): no se sabe
        vacio = self.raiz / "proc-vacio"
        (vacio / "self").mkdir(parents=True)
        with mock.patch.object(vbox, "PROC", str(vacio)), mock.patch.object(vbox, "_procesos", PROCESOS_REAL):
            self.assertIsNone(EN_MARCHA_REAL("RedClase"))
            self.assertIsNone(EN_MARCHA_REAL("Otra"))
        # un VBoxNetNAT que sigue ahí y no deja leer su línea: tampoco se sabe (ni de esa red ni de otra)
        pid = next(d for d in os.listdir(proc) if d.isdigit() and (Path(proc) / d / "comm").is_file()
                   and (Path(proc) / d / "comm").read_text().strip() == "VBoxNetNAT")
        (Path(proc) / pid / "cmdline").unlink()
        (Path(proc) / pid / "cmdline").mkdir()      # (abrirlo falla, como si no dejara)
        with mock.patch.object(vbox, "PROC", proc), mock.patch.object(vbox, "_procesos", PROCESOS_REAL):
            self.assertIsNone(EN_MARCHA_REAL("RedClase"))
            self.assertIsNone(EN_MARCHA_REAL("RedClase-2"))
        self.sin_cambios()

    def test_leer_los_servidores(self):
        self.vb.red_solo_anfitrion("vboxnet0")
        self.assertTrue(self.vb(["dhcpserver", "add", "--interface=vboxnet0", "--server-ip=192.168.56.100",
                                 "--netmask=255.255.255.0", "--lower-ip=192.168.56.101", "--upper-ip=192.168.56.254",
                                 "--enable"])[0])
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.100", "10.0.10.200", activo=False)
        self.assertEqual(vbox._dhcps(), {
            "HostInterfaceNetworking-vboxnet0": {"ip": "192.168.56.100", "mascara": "255.255.255.0", "de": "192.168.56.101",
                                                 "a": "192.168.56.254", "activo": True},
            "RedClase": {"ip": "10.0.10.2", "mascara": "255.255.255.0", "de": "10.0.10.100", "a": "10.0.10.200",
                         "activo": False}})
        self.vb.fallo(("list", "dhcpservers"))
        self.assertIsNone(vbox._dhcps())                                   # no contesta: no se sabe (no es «ninguno»)

    def test_el_rango_es_el_de_vm(self):
        import ipaddress
        for cidr, quiero in (("10.0.10.0/24", ("10.0.10.2", "10.0.10.100", "10.0.10.200")),
                             ("10.1.0.0/16", ("10.1.0.2", "10.1.0.100", "10.1.0.200")),
                             ("10.0.10.64/26", ("10.0.10.66", "10.0.10.68", "10.0.10.126")),
                             ("10.0.10.16/28", ("10.0.10.18", "10.0.10.20", "10.0.10.30")),
                             ("10.0.10.8/29", None), ("10.0.10.4/30", None)):
            red = ipaddress.ip_network(cidr)
            self.assertEqual(vbox._rango_nat(red), quiero, cidr)
            self.assertEqual(vm._dhcp_range(red), quiero, cidr)

    def test_ya_estaba_mira_tambien_el_rango(self):
        self.vb.natnet("RedClase", "10.0.10.0/24")
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.100", "10.0.10.200")
        r = self.red_nat()
        self.assertEqual(r["estado"], "ya_estaba")
        self.assertIn("10.0.10.0/24, con DHCP de la 10.0.10.100 a la 10.0.10.200", r["texto"])
        self.vb.dhcps["RedClase"].update(de="10.0.10.3", a="10.0.10.254")      # el de fábrica de VirtualBox
        self.assertEqual(vbox.previsto("red_nat", {"nombre": "RedClase", "valor": "10.0.10.0/24"})["estado"], "previsto")
        self.vb.dhcps["RedClase"].update(de="10.0.10.100", a="10.0.10.200", activo=False)      # apagado: tampoco está bien
        self.assertEqual(vbox.previsto("red_nat", {"nombre": "RedClase", "valor": "10.0.10.0/24"})["estado"], "previsto")
        self.sin_cambios()

    def test_red_que_existe_sin_servidor_se_le_crea(self):
        self.vb.natnet("RedClase", "10.0.10.0/24")      # (como la deja «natnetwork add», o una versión vieja de la app)
        r = self.red_nat()
        self.assertHecho(r)
        self.assertEqual(r["texto"], "La red NAT «RedClase» (10.0.10.0/24) ya existe con DHCP: le pongo el reparto de la "
                                     "10.0.10.100 a la 10.0.10.200 (la red no está en marcha: lo cogerá cuando arranque). "
                                     "Hecho y comprobado.")
        self.assertEqual(self.vb.cambios(), [ADD_10])      # sin servidor de antes: ni restart ni parar la red

    def test_servidor_nuevo_en_una_red_en_marcha_lo_dice(self):
        # la red en marcha sin servidor: «dhcpserver add» no arranca ningún VBoxNetDHCP (medido) y la app no lo arranca
        # (nunca «dhcpserver start»): lo dice, y es verdad que entra cuando la red vuelve a arrancar
        self.vb.natnet("RedClase", "10.0.10.0/24", dhcp=False, activa=True)
        p = vbox.previsto("red_nat", {"nombre": "RedClase", "valor": "10.0.10.0/24"})
        self.assertEqual(p["orden"].splitlines(), [
            "VBoxManage natnetwork modify --netname=RedClase --dhcp=on",
            "VBoxManage dhcpserver add --network=RedClase --server-ip=10.0.10.2 --netmask=255.255.255.0 "
            "--lower-ip=10.0.10.100 --upper-ip=10.0.10.200 --enable"])
        r = self.red_nat()
        self.assertHecho(r)
        self.assertEqual(r["texto"], "La red NAT «RedClase» (10.0.10.0/24) ya existe: le activo el DHCP, de la 10.0.10.100 "
                                     "a la 10.0.10.200. Hecho y comprobado." + AVISO_EN_MARCHA)
        self.assertEqual(self.vb.cambios(), [("natnetwork", "modify", "--netname=RedClase", "--dhcp=on"), ADD_10])
        self.assertEqual((self.vb.procesos(), self.vb.sueltos()), ([("VBoxNetNAT", "RedClase")], []))
        for orden in ("stop", "start"):      # (lo que hace VirtualBox al apagar y encender las máquinas que la usan)
            self.assertTrue(self.vb(["natnetwork", orden, "--netname", "RedClase"])[0])
        self.assertEqual(self.vb.reparto("RedClase"), ("10.0.10.100", "10.0.10.200"))
        # en catalán y en inglés; y si no se puede saber si está en marcha, se dice con un «si»
        self.vb.natnets["RedClase"].update(dhcp=False)
        self.vb.dhcps.clear()
        self.vb.vivos.clear()
        self.assertTrue(vbox.hacer("red_nat", {"nombre": "RedClase", "valor": "10.0.10.0/24"}, "ca")["texto"].endswith(
            " Compte: la xarxa està en marxa i el seu servidor DHCP no: el repartiment començarà quan la xarxa torni a "
            "arrencar (en apagar i engegar les màquines que la fan servir)."))
        self.vb.natnets["RedClase"].update(dhcp=False)
        self.vb.dhcps.clear()
        self.assertIn("Careful: the network is running and its DHCP server is not",
                      vbox.hacer("red_nat", {"nombre": "RedClase", "valor": "10.0.10.0/24"}, "en")["texto"])
        self.vb.natnets["RedClase"].update(dhcp=False)
        self.vb.dhcps.clear()
        self.vb.sin_proc = True
        r = self.red_nat()
        self.assertHecho(r)
        self.assertTrue(r["texto"].endswith("Hecho y comprobado." + AVISO_NO_SE), r["texto"])
        self.assertNotIn("no está en marcha", r["texto"])
        self.assertNotIn(("dhcpserver", "start"), [c[:2] for c in self.vb.cambios()])

    def test_servidor_de_fabrica_se_cambia_sin_parar_la_red(self):
        self.vb.natnet("RedClase", "10.0.10.0/24", activa=True)      # arrancada sin servidor: VirtualBox pone el suyo
        self.assertEqual(self.vb.dhcps["RedClase"], {"ip": "10.0.10.2", "mascara": "255.255.255.0", "de": "10.0.10.3",
                                                     "a": "10.0.10.254", "activo": True})
        p = vbox.previsto("red_nat", {"nombre": "RedClase", "valor": "10.0.10.0/24"})
        self.assertEqual(p["orden"].splitlines(), [
            "VBoxManage dhcpserver modify --network=RedClase --lower-ip=10.0.10.100 --upper-ip=10.0.10.200",
            "VBoxManage dhcpserver restart --network=RedClase"])
        self.assertIn("y reinicio su servidor DHCP para que se note sin parar la red", p["texto"])
        r = self.red_nat()
        self.assertHecho(r)
        self.assertEqual(r["texto"], "La red NAT «RedClase» (10.0.10.0/24) ya existe con DHCP: le pongo el reparto de la "
                                     "10.0.10.100 a la 10.0.10.200, y reinicio su servidor DHCP para que se note sin parar "
                                     "la red. Hecho y comprobado.")
        self.assertEqual(self.vb.cambios(), [MODIFY_10, RESTART_10])
        self.assertEqual(self.vb.reparto("RedClase"), ("10.0.10.100", "10.0.10.200"))      # el nuevo, ya en marcha
        self.assertTrue(self.vb.natnets["RedClase"]["activa"])                              # y la red no se ha parado
        self.assertEqual(self.vb.sueltos(), [])

    def test_en_marcha_con_su_servidor_parado_lo_dice(self):
        # la red en marcha y su servidor parado: «restart» falla (medido: solo vale si está funcionando). No es que la
        # red esté parada: se mira su VBoxNetNAT y se dice la verdad (y nunca «dhcpserver start»)
        self.vb.natnet("RedClase", "10.0.10.0/24", activa=True)      # con el de fábrica
        self.assertTrue(self.vb(["dhcpserver", "stop", "--network=RedClase"])[0])
        self.vb.llamadas.clear()
        r = self.red_nat()
        self.assertHecho(r)
        self.assertEqual(r["texto"], "La red NAT «RedClase» (10.0.10.0/24) ya existe con DHCP: le pongo el reparto de la "
                                     "10.0.10.100 a la 10.0.10.200. Hecho y comprobado." + AVISO_EN_MARCHA)
        self.assertNotIn("no está en marcha", r["texto"])
        self.assertEqual(self.vb.cambios(), [MODIFY_10, RESTART_10])
        self.assertEqual((self.vb.procesos(), self.vb.sueltos()), ([("VBoxNetNAT", "RedClase")], []))
        # sin poder mirar los procesos, ni «no está en marcha» ni «está en marcha»: con un «si»
        self.vb.dhcps["RedClase"].update(de="10.0.10.3", a="10.0.10.254")
        self.vb.sin_proc = True
        r = self.red_nat()
        self.assertTrue(r["texto"].endswith("10.0.10.200. Hecho y comprobado." + AVISO_NO_SE), r["texto"])

    def test_servidor_apagado_se_enciende(self):
        self.vb.natnet("RedClase", "10.0.10.0/24")
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.100", "10.0.10.200", activo=False)
        self.assertHecho(self.red_nat())
        self.assertEqual(self.vb.cambios(), [MODIFY_10 + ("--enable",), RESTART_10])
        self.assertTrue(self.vb.dhcps["RedClase"]["activo"])

    def test_servidor_huerfano_de_la_misma_red(self):
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.3", "10.0.10.254")      # quedó de una red quitada
        self.assertHecho(self.red_nat())
        self.assertEqual(self.vb.cambios(), [      # la red es nueva: no estaba en marcha, no se reinicia
            ("natnetwork", "add", "--netname=RedClase", "--network=10.0.10.0/24", "--enable", "--dhcp=on"), MODIFY_10])

    def test_servidor_huerfano_de_otra_red_se_cambia_entero(self):
        self.vb.servidor_dhcp("RedClase", "10.9.9.2", "10.9.9.100", "10.9.9.200")
        self.assertHecho(self.red_nat())
        self.assertEqual(self.vb.cambios()[1:], [MODIFY_TODO_10])      # la red es nueva: no se reinicia
        self.assertEqual(self.vb.dhcps["RedClase"]["ip"], "10.0.10.2")

    def test_si_add_falla_la_red_queda_y_lo_dice(self):
        self.vb.fallo(("dhcpserver", "add"), "VBoxManage: error: algo ha ido mal")
        r = self.red_nat()
        self.assertEqual((r["estado"], r["ok"]), ("no_comprobado", False))
        self.assertEqual(r["texto"], "La red NAT «RedClase» (10.0.10.0/24) está creada y con DHCP, pero no he podido "
                                     "ponerle el reparto de la 10.0.10.100 a la 10.0.10.200: VirtualBox no lo ha dejado "
                                     "hacer: algo ha ido mal. Las direcciones las reparte VirtualBox con su rango por defecto.")
        self.assertEqual(self.vb.natnets["RedClase"]["dhcp"], True)
        self.assertEqual(self.vb.dhcps, {})
        self.assertNotIn("comprobado", r["texto"])

    def test_si_modify_falla_dice_lo_que_reparte(self):
        self.vb.natnet("RedClase", "10.0.10.0/24")
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.3", "10.0.10.254")
        self.vb.fallo(("dhcpserver", "modify"), "VBoxManage: error: no")
        r = self.red_nat()
        self.assertEqual(r["estado"], "no_comprobado")
        self.assertTrue(r["texto"].endswith("Ahora reparte de la 10.0.10.3 a la 10.0.10.254."), r["texto"])
        self.assertEqual(self.vb.cambios(), [MODIFY_10])      # sin cambio no se para la red

    def test_si_la_comprobacion_no_cuadra_no_dice_el_rango(self):
        self.vb.mentira(("dhcpserver", "add"))
        r = self.red_nat()
        self.assertEqual(r["estado"], "no_comprobado")
        self.assertIn("VirtualBox dice que sí, pero al volver a mirar no lo veo", r["texto"])
        self.assertIn("Las direcciones las reparte VirtualBox con su rango por defecto.", r["texto"])
        self.assertNotIn("Hecho", r["texto"])

    def test_si_no_se_pueden_leer_los_servidores(self):
        self.vb.fallo(("list", "dhcpservers"), veces=9)
        r = self.red_nat()
        self.assertEqual(r["estado"], "no_comprobado")
        self.assertIn("no puedo leer los servidores DHCP de VirtualBox", r["texto"])
        self.assertEqual(self.vb.ordenes("dhcpserver"), [])      # a ciegas no se manda nada

    def test_si_la_red_no_se_puede_crear_no_se_toca_el_dhcp(self):
        self.vb.fallo(("natnetwork", "add"), "VBoxManage: error: no")
        r = self.red_nat()
        self.assertEqual(r["estado"], "error")
        self.assertEqual((self.vb.natnets, self.vb.ordenes("dhcpserver")), ({}, []))

    def test_restart_con_la_red_parada_no_hace_falta_nada(self):
        self.vb.natnet("RedClase", "10.0.10.0/24")
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.3", "10.0.10.254")      # el de fábrica, la red parada
        r = self.red_nat()
        self.assertHecho(r)      # «Failed to restart the server»: la red no está en marcha, no es un fallo
        self.assertEqual(r["texto"], "La red NAT «RedClase» (10.0.10.0/24) ya existe con DHCP: le pongo el reparto de la "
                                     "10.0.10.100 a la 10.0.10.200 (la red no está en marcha: lo cogerá cuando arranque). "
                                     "Hecho y comprobado.")
        self.assertEqual(self.vb.cambios(), [MODIFY_10, RESTART_10])
        self.assertEqual(self.vb.ordenes("natnetwork"), [])
        self.vb.arrancar("RedClase")      # (al arrancar, coge el rango guardado: medido)
        self.assertEqual(self.vb.reparto("RedClase"), ("10.0.10.100", "10.0.10.200"))

    def test_restart_que_falla_por_otra_cosa_no_rompe_la_operacion(self):
        self.vb.natnet("RedClase", "10.0.10.0/24", activa=True)
        self.vb.fallo(("dhcpserver", "restart"), "VBoxManage: error: algo raro")
        r = self.red_nat()
        self.assertHecho(r)      # el reparto está puesto y se ve en «list dhcpservers»
        self.assertTrue(r["texto"].endswith("10.0.10.200. Hecho y comprobado. No he podido reiniciar su servidor DHCP "
                                            "(VirtualBox no lo ha dejado hacer: algo raro): el cambio se notará cuando la "
                                            "red vuelva a arrancar."), r["texto"])
        self.assertNotIn("y reinicio", r["texto"])
        self.assertEqual(self.vb.cambios(), [MODIFY_10, RESTART_10])
        self.assertEqual(self.vb.reparto("RedClase"), ("10.0.10.3", "10.0.10.254"))      # en marcha, aún el de antes
        self.assertTrue(self.vb.natnets["RedClase"]["activa"])

    def test_sin_dhcp_quita_el_servidor_que_quedaba(self):
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.100", "10.0.10.200")
        r = self.red_nat(modo="sin dhcp")
        self.assertHecho(r)
        self.assertIn("sin DHCP: cada máquina lleva su dirección puesta a mano, y le quito el servidor DHCP", r["texto"])
        self.assertEqual(self.vb.cambios()[1:], [STOP_SRV_10, ("dhcpserver", "remove", "--network=RedClase")])
        self.assertEqual(self.vb.dhcps, {})
        self.assertEqual(self.red_nat(modo="sin dhcp")["estado"], "ya_estaba")
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.100", "10.0.10.200")      # la red ya sin DHCP, pero con él
        r = self.red_nat(modo="sin dhcp")
        self.assertHecho(r)
        self.assertIn("ya existe sin DHCP: le quito el servidor DHCP que le quedaba", r["texto"])

    def test_sin_dhcp_comprueba_que_no_queda_servidor(self):
        self.vb.natnet("RedClase", "10.0.10.0/24", dhcp=False)
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.100", "10.0.10.200")
        self.vb.mentira(("dhcpserver", "remove"))
        self.assertEqual(self.red_nat(modo="sin dhcp")["estado"], "no_comprobado")

    def test_sin_dhcp_a_medias_se_deshace(self):
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.100", "10.0.10.200")
        self.vb.fallo(("dhcpserver", "remove"), "VBoxManage: error: no", veces=2)      # ni al hacer ni al deshacer
        r = self.red_nat(modo="sin dhcp")
        self.assertEqual(r["estado"], "error")
        self.assertEqual(self.vb.natnets, {})                                          # la red nueva, quitada
        self.assertIn("ha quedado: el servidor DHCP de la red «RedClase»", r["texto"])
        self.vb.fallo(("dhcpserver", "remove"), "VBoxManage: error: no")               # al deshacer sí se puede
        r = self.red_nat(modo="sin dhcp")
        self.assertIn("no ha quedado nada a medias", r["texto"])
        self.assertEqual((self.vb.natnets, self.vb.dhcps), ({}, {}))

    def test_sin_dhcp_en_una_red_con_dhcp_a_medias_vuelve_a_encenderlo(self):
        self.vb.natnet("RedClase", "10.0.10.0/24")
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.100", "10.0.10.200")
        self.vb.fallo(("dhcpserver", "remove"), "VBoxManage: error: no")
        r = self.red_nat(modo="sin dhcp")
        self.assertEqual(r["estado"], "error")
        self.assertIn("no ha quedado nada a medias", r["texto"])
        self.assertEqual(self.vb.natnets["RedClase"]["dhcp"], True)
        self.assertEqual(self.vb.cambios()[-1], ("natnetwork", "modify", "--netname=RedClase", "--dhcp=on"))

    def test_si_la_red_no_se_ve_no_se_toca_el_dhcp(self):
        self.vb.mentira(("natnetwork", "add"))
        r = self.red_nat()
        self.assertEqual(r["estado"], "no_comprobado")
        self.assertEqual(self.vb.ordenes("dhcpserver"), [])

    def test_red_pequena_con_el_reparto_de_virtualbox(self):
        r = self.red_nat(valor="10.0.10.8/29")
        self.assertHecho(r)
        self.assertIn("las direcciones las reparte VirtualBox", r["texto"])
        self.assertEqual(self.vb.ordenes("dhcpserver"), [])
        r = vbox.hacer("red_nat", {"nombre": "Otra", "valor": "10.0.10.16/28"})
        self.assertIn("de la 10.0.10.20 a la 10.0.10.30", r["texto"])

    def test_quitar_la_red_sin_servidor(self):
        self.vb.natnet("RedClase", "10.0.10.0/24")
        r = vbox.hacer("quitar_red_nat", {"nombre": "RedClase"})
        self.assertHecho(r)
        self.assertNotIn("servidor", r["texto"])
        self.assertEqual(self.vb.cambios(), [STOP_10, REMOVE_10])      # (parar una red parada va bien: medido)

    def test_quitar_la_red_con_servidor(self):
        self.vb.natnet("RedClase", "10.0.10.0/24")
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.100", "10.0.10.200")
        self.m["nics"][2].update(tipo="natnetwork", red="RedClase")
        p = vbox.previsto("quitar_red_nat", {"nombre": "RedClase"})      # (la usa una máquina: nivel 2)
        self.assertEqual((p["nivel"], p["orden"].splitlines()), (2, [
            "VBoxManage natnetwork stop --netname RedClase", "VBoxManage dhcpserver stop --network=RedClase",
            "VBoxManage natnetwork remove --netname RedClase", "VBoxManage dhcpserver remove --network=RedClase"]))
        self.assertIn("(y su servidor DHCP)", p["texto"])
        self.assertHecho(vbox.hacer("quitar_red_nat", {"nombre": "RedClase"}))
        self.assertEqual((self.vb.natnets, self.vb.dhcps), ({}, {}))

    def test_quitar_una_red_en_marcha_no_deja_procesos(self):
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.100", "10.0.10.200")
        self.vb.natnet("RedClase", "10.0.10.0/24", activa=True)
        self.vb.huerfanos.append(("VBoxNetNAT", "RedClase"))      # (y uno suelto de otra red quitada con ese nombre)
        self.assertEqual(sorted(self.vb.procesos()), [("VBoxNetDHCP", "RedClase"), ("VBoxNetNAT", "RedClase"),
                                                      ("VBoxNetNAT", "RedClase")])
        self.assertHecho(vbox.hacer("quitar_red_nat", {"nombre": "RedClase"}))
        self.assertEqual(self.vb.cambios(), [STOP_10, STOP_SRV_10, REMOVE_10, ("dhcpserver", "remove", "--network=RedClase")])
        self.assertEqual((self.vb.natnets, self.vb.dhcps, self.vb.procesos()), ({}, {}, []))

    def test_quitar_si_no_se_puede_parar_no_quita_nada(self):
        self.vb.natnet("RedClase", "10.0.10.0/24", activa=True)
        self.vb.fallo(("natnetwork", "stop"), "VBoxManage: error: no")
        r = vbox.hacer("quitar_red_nat", {"nombre": "RedClase"})
        self.assertEqual(r["estado"], "error")
        self.assertEqual(self.vb.cambios(), [STOP_10])
        self.assertIn("RedClase", self.vb.natnets)

    def test_quitar_si_el_servidor_ya_no_esta_no_lo_manda_quitar(self):
        # (no medido: si «natnetwork remove» se llevara el servidor, «dhcpserver remove» fallaría sin motivo)
        self.vb.natnet("RedClase", "10.0.10.0/24")
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.100", "10.0.10.200")
        vb = self.vb

        def se_lo_lleva(args, timeout=30, avance=None):
            r = vb(args, timeout, avance)
            if list(args)[:2] == ["natnetwork", "remove"] and r[0]:
                vb.dhcps.pop("RedClase", None)
            return r

        with mock.patch.object(vbox, "_vbox", se_lo_lleva):
            self.assertHecho(vbox.hacer("quitar_red_nat", {"nombre": "RedClase"}))
        self.assertEqual(self.vb.cambios(), [STOP_10, STOP_SRV_10, REMOVE_10])

    def test_deshacer_una_red_nueva_la_para_y_la_quita(self):
        # «sin dhcp» sobre un huérfano que no se deja quitar: la red nueva se deshace sin dejar procesos sueltos
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.100", "10.0.10.200")
        self.vb.huerfanos += [("VBoxNetNAT", "RedClase"), ("VBoxNetDHCP", "RedClase")]      # de una red quitada en marcha
        self.vb.fallo(("dhcpserver", "remove"), "VBoxManage: error: no")
        r = self.red_nat(modo="sin dhcp")
        self.assertEqual(r["estado"], "error")
        self.assertIn("no ha quedado nada a medias", r["texto"])
        self.assertEqual(self.vb.cambios()[3:], [STOP_10, STOP_SRV_10, REMOVE_10,      # (se quita: nada que rearrancar)
                                                 ("dhcpserver", "remove", "--network=RedClase")])
        self.assertEqual((self.vb.natnets, self.vb.dhcps, self.vb.procesos()), ({}, {}, []))

    def test_quitar_la_red_si_el_servidor_no_se_va_lo_dice(self):
        self.vb.natnet("RedClase", "10.0.10.0/24")
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.100", "10.0.10.200")
        self.vb.fallo(("dhcpserver", "remove"), "VBoxManage: error: no")
        r = vbox.hacer("quitar_red_nat", {"nombre": "RedClase"})
        self.assertEqual(r["estado"], "error")
        self.assertIn("ha quedado: el servidor DHCP de la red «RedClase» (la red sí está quitada)", r["texto"])
        self.assertNotIn("parad", r["texto"])      # (la red ya no está: no se dice que se ha quedado parada)
        self.assertEqual((self.vb.natnets, list(self.vb.dhcps)), ({}, ["RedClase"]))
        self.vb.natnet("RedClase", "10.0.10.0/24")
        self.vb.mentira(("dhcpserver", "remove"))
        self.assertEqual(vbox.hacer("quitar_red_nat", {"nombre": "RedClase"})["estado"], "no_comprobado")

    def test_quitar_la_red_sin_poder_leer_los_servidores_no_da_por_hecho(self):
        self.vb.natnet("RedClase", "10.0.10.0/24")
        self.vb.fallo(("list", "dhcpservers"), veces=9)
        r = vbox.hacer("quitar_red_nat", {"nombre": "RedClase"})
        self.assertEqual(r["estado"], "no_comprobado")
        self.assertEqual(self.vb.natnets, {})

    # ---- lo del remate (lo que encontró el revisor)

    def test_red_en_uso_tampoco_se_para_ni_se_mira_quien_la_usa(self):
        self.vb.natnet("RedClase", "10.0.10.0/24", activa=True)
        self.m["nics"][1].update(tipo="natnetwork", red="RedClase")
        self.m["estado"] = "running"
        p = vbox.previsto("red_nat", {"nombre": "RedClase", "valor": "10.0.10.0/24"})
        self.assertEqual((p["nivel"], p["orden"].splitlines()), (1, [
            "VBoxManage dhcpserver modify --network=RedClase --lower-ip=10.0.10.100 --upper-ip=10.0.10.200",
            "VBoxManage dhcpserver restart --network=RedClase"]))
        self.assertHecho(self.red_nat())
        self.assertEqual(self.vb.cambios(), [MODIFY_10, RESTART_10])      # ni «natnetwork stop» ni «start»
        leidas = [c["args"][:2] for c in self.vb.llamadas]
        self.assertNotIn(("list", "runningvms"), leidas)
        self.assertNotIn("showvminfo", [a[0] for a in leidas])            # (ya no hace falta saber quién la usa)
        self.assertTrue(self.vb.natnets["RedClase"]["activa"])

    def test_reparto_puesto_a_mano_no_se_toca(self):
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.10", "10.0.10.50")
        self.vb.natnet("RedClase", "10.0.10.0/24", activa=True)
        for r in (vbox.previsto("red_nat", {"nombre": "RedClase", "valor": "10.0.10.0/24"}), self.red_nat()):
            self.assertEqual((r["estado"], r["ok"], r["orden"]), ("ya_estaba", True, ""))
            self.assertEqual(r["texto"], "La red NAT «RedClase» (10.0.10.0/24) ya tiene DHCP, de la 10.0.10.10 a la "
                                         "10.0.10.50: no lo cambio porque lo ha puesto alguien a mano.")
        self.assertIn("l'ha posat algú a mà", vbox.hacer("red_nat", {"nombre": "RedClase", "valor": "10.0.10.0/24"},
                                                         "ca")["texto"])
        self.sin_cambios()
        # apagado: solo se enciende, sin tocarle el rango
        self.vb.dhcps["RedClase"]["activo"] = False
        p = vbox.previsto("red_nat", {"nombre": "RedClase", "valor": "10.0.10.0/24"})
        self.assertEqual(p["orden"].splitlines(), ["VBoxManage dhcpserver modify --network=RedClase --enable",
                                                   "VBoxManage dhcpserver restart --network=RedClase"])
        r = self.red_nat()
        self.assertHecho(r)
        self.assertEqual(r["texto"], "La red NAT «RedClase» (10.0.10.0/24) ya existe con DHCP: le enciendo su servidor "
                                     "DHCP, que estaba apagado, y reinicio su servidor DHCP para que se note sin parar la "
                                     "red. Su servidor DHCP reparte de la 10.0.10.10 a la 10.0.10.50: no lo cambio porque lo "
                                     "ha puesto alguien a mano. Hecho y comprobado.")
        self.assertEqual(self.vb.cambios(), [("dhcpserver", "modify", "--network=RedClase", "--enable"), RESTART_10])
        self.assertEqual(self.vb.dhcps["RedClase"], {"ip": "10.0.10.2", "mascara": "255.255.255.0", "de": "10.0.10.10",
                                                     "a": "10.0.10.50", "activo": True})

    def test_reparto_a_mano_con_el_dhcp_apagado_solo_enciende_el_dhcp(self):
        self.vb.natnet("RedClase", "10.0.10.0/24", dhcp=False)
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.10", "10.0.10.50")
        r = self.red_nat()
        self.assertHecho(r)
        self.assertEqual(r["texto"], "La red NAT «RedClase» (10.0.10.0/24) ya existe: le activo el DHCP (la red no está en "
                                     "marcha: lo cogerá cuando arranque). Su servidor DHCP reparte de la 10.0.10.10 a la "
                                     "10.0.10.50: no lo cambio porque lo ha puesto alguien a mano. Hecho y comprobado.")
        # (el «restart» no cambia nada guardado: solo dice si su servidor está funcionando)
        self.assertEqual(self.vb.cambios(), [("natnetwork", "modify", "--netname=RedClase", "--dhcp=on"), RESTART_10])
        self.assertEqual(self.vb.dhcps["RedClase"], {"ip": "10.0.10.2", "mascara": "255.255.255.0", "de": "10.0.10.10",
                                                     "a": "10.0.10.50", "activo": True})
        # en marcha arrancada sin DHCP: lo dice
        self.vb.natnets["RedClase"]["dhcp"] = False
        self.vb.arrancar("RedClase")
        self.assertTrue(self.red_nat()["texto"].endswith(" Hecho y comprobado." + AVISO_EN_MARCHA))

    def test_reparto_a_mano_que_no_se_puede_encender_lo_dice(self):
        self.vb.natnet("RedClase", "10.0.10.0/24")
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.10", "10.0.10.50", activo=False)
        self.vb.fallo(("dhcpserver", "modify"), "VBoxManage: error: no")
        r = self.red_nat()
        self.assertEqual(r["estado"], "no_comprobado")
        self.assertEqual(r["texto"], "La red NAT «RedClase» (10.0.10.0/24) tiene DHCP, pero no he podido encender su "
                                     "servidor DHCP: VirtualBox no lo ha dejado hacer: no. Su servidor DHCP está apagado: "
                                     "puede que no reparta direcciones.")
        self.vb.mentira(("dhcpserver", "modify"))      # dice que sí y no lo enciende: no se da por hecho
        self.assertEqual(self.red_nat()["estado"], "no_comprobado")

    def test_si_no_se_quita_el_huerfano_de_otra_red_no_cuenta_su_rango(self):
        self.vb.servidor_dhcp("RedClase", "10.9.9.2", "10.9.9.100", "10.9.9.200")
        self.vb.fallo(("dhcpserver", "modify"), "VBoxManage: error: no")
        r = self.red_nat()
        self.assertEqual(r["estado"], "no_comprobado")
        self.assertTrue(r["texto"].endswith("Le ha quedado el servidor DHCP de otra red con el mismo nombre (10.9.9.2): no "
                                            "sé qué reparte."), r["texto"])
        self.assertNotIn("10.9.9.100", r["texto"])

    def test_lo_que_reparte_solo_si_se_ve(self):
        self.vb.fallo(("list", "dhcpservers"), veces=2)      # no se pueden leer: no se sabe (no es «por defecto»)
        r = self.red_nat()
        self.assertTrue(r["texto"].endswith("no puedo leer los servidores DHCP de VirtualBox. No sé qué rango reparte "
                                            "ahora."), r["texto"])
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.100", "10.0.10.200", activo=False)
        self.vb.fallo(("dhcpserver", "modify"), "VBoxManage: error: no")      # apagado y sin poder encenderlo
        r = self.red_nat()
        self.assertTrue(r["texto"].endswith("Su servidor DHCP está apagado: puede que no reparta direcciones."), r["texto"])

    def test_si_la_ultima_lectura_falla_no_dice_que_no_lo_ve(self):
        leer, veces = vbox._dhcps, []

        def tercera_falla():      # (la 1.ª y la 2.ª, antes de crear el servidor; la 3.ª, la de comprobar)
            veces.append(1)
            return None if len(veces) >= 3 else leer()

        with mock.patch.object(vbox, "_dhcps", tercera_falla):
            r = self.red_nat()
        self.assertEqual(r["estado"], "no_comprobado")
        self.assertIn("no puedo leer los servidores DHCP de VirtualBox. No sé qué rango reparte ahora.", r["texto"])
        self.assertNotIn("por defecto", r["texto"])
        self.assertEqual(self.vb.dhcps["RedClase"]["de"], "10.0.10.100")      # (sí se había puesto)

    def test_nombre_del_servidor_de_una_solo_anfitrion(self):
        self.vb.red_solo_anfitrion("vboxnet0")
        self.vb.servidor_dhcp("HostInterfaceNetworking-vboxnet0", "192.168.56.100", "192.168.56.101", "192.168.56.254")
        antes = dict(self.vb.dhcps)
        for nombre in ("HostInterfaceNetworking-vboxnet0", "hostinterfacenetworking-vboxnet0"):
            datos = {"nombre": nombre, "valor": "10.0.10.0/24"}
            self.assertIn("así llama VirtualBox al reparto de direcciones de una red solo anfitrión",
                          vbox.validar("red_nat", datos))
            r = vbox.hacer("red_nat", datos)
            self.assertEqual(r["estado"], "no_permitido", nombre)
            self.assertIn("así llama VirtualBox al reparto de direcciones de una red solo anfitrión", r["texto"])
        self.sin_cambios()
        # una red NAT que ya se llamaba así (hecha a mano): se quita la red, pero no ese servidor
        self.vb.natnet("HostInterfaceNetworking-vboxnet0", "10.0.10.0/24")
        r = vbox.hacer("quitar_red_nat", {"nombre": "HostInterfaceNetworking-vboxnet0"})
        self.assertHecho(r)
        self.assertNotIn("servidor", r["texto"])
        self.assertEqual(self.vb.cambios(), [("natnetwork", "stop", "--netname", "HostInterfaceNetworking-vboxnet0"),
                                             ("natnetwork", "remove", "--netname", "HostInterfaceNetworking-vboxnet0")])
        self.assertEqual(self.vb.dhcps, antes)

    def test_servidor_fuera_de_la_2_se_rehace(self):
        self.vb.natnet("RedClase", "10.0.10.0/24")
        self.vb.servidor_dhcp("RedClase", "10.0.10.1", "10.0.10.100", "10.0.10.200")      # en la puerta de enlace
        p = vbox.previsto("red_nat", {"nombre": "RedClase", "valor": "10.0.10.0/24"})
        self.assertEqual(p["estado"], "previsto")
        self.assertEqual(p["orden"].splitlines(), [
            "VBoxManage dhcpserver modify --network=RedClase --server-ip=10.0.10.2 --netmask=255.255.255.0 "
            "--lower-ip=10.0.10.100 --upper-ip=10.0.10.200 --enable", "VBoxManage dhcpserver restart --network=RedClase"])
        self.assertHecho(self.red_nat())
        self.assertEqual(self.vb.cambios(), [MODIFY_TODO_10, RESTART_10])
        self.assertEqual(self.vb.dhcps["RedClase"]["ip"], "10.0.10.2")
        # fuera de la .2 con el de fábrica: también; con uno puesto a mano: no se toca
        self.vb.llamadas.clear()
        self.vb.servidor_dhcp("RedClase", "10.0.10.5", "10.0.10.3", "10.0.10.254")
        self.assertHecho(self.red_nat())
        self.assertEqual(self.vb.cambios(), [MODIFY_TODO_10, RESTART_10])
        self.vb.llamadas.clear()
        self.vb.servidor_dhcp("RedClase", "10.0.10.5", "10.0.10.10", "10.0.10.50")
        r = self.red_nat()
        self.assertEqual(r["estado"], "ya_estaba")
        self.assertIn("de la 10.0.10.10 a la 10.0.10.50: no lo cambio porque lo ha puesto alguien a mano", r["texto"])
        self.sin_cambios()

    def test_huerfano_con_la_misma_ip_y_otra_mascara(self):
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.100", "10.0.10.200", mascara="255.255.0.0")
        self.assertHecho(self.red_nat())
        self.assertEqual(self.vb.cambios()[1:], [MODIFY_TODO_10])
        self.assertEqual(self.vb.dhcps["RedClase"]["mascara"], "255.255.255.0")

    # ---- lo del segundo remate (lo que encontró el segundo revisor)

    def test_rehacer_un_servidor_en_marcha_no_deja_procesos_sueltos(self):
        # fuera de la .2 con el nuestro, y de otra red, con la red en marcha (lo que falló en la prueba real nº6: con
        # «stop», «remove» y «add» el «restart» fallaba y la red se quedaba sin reparto): UNA orden «modify» con la
        # dirección y la máscara, y «restart», que va bien; el mismo VBoxNetDHCP, de la mano de la red
        for ip, de, a in (("10.0.10.5", "10.0.10.100", "10.0.10.200"), ("10.9.9.2", "10.9.9.100", "10.9.9.200")):
            self.vb.llamadas.clear()
            self.vb.natnets.clear()
            self.vb.vivos.clear()
            self.vb.servidor_dhcp("RedClase", ip, de, a)
            self.vb.natnet("RedClase", "10.0.10.0/24", activa=True)
            p = vbox.previsto("red_nat", {"nombre": "RedClase", "valor": "10.0.10.0/24"})
            self.assertEqual(p["orden"].splitlines(), [
                "VBoxManage dhcpserver modify --network=RedClase --server-ip=10.0.10.2 --netmask=255.255.255.0 "
                "--lower-ip=10.0.10.100 --upper-ip=10.0.10.200 --enable", "VBoxManage dhcpserver restart --network=RedClase"])
            r = self.red_nat()
            self.assertHecho(r)
            self.assertIn("y reinicio su servidor DHCP para que se note sin parar la red", r["texto"])
            self.assertEqual(self.vb.cambios(), [MODIFY_TODO_10, RESTART_10])
            self.assertEqual(sorted(self.vb.procesos()), [("VBoxNetDHCP", "RedClase"), ("VBoxNetNAT", "RedClase")], ip)
            self.assertEqual(self.vb.sueltos(), [], ip)
            self.assertEqual(self.vb.archivos["RedClase"], {"ip": "10.0.10.2", "mascara": "255.255.255.0",
                                                            "de": "10.0.10.100", "a": "10.0.10.200"}, ip)
            self.assertTrue(self.vb(["natnetwork", "stop", "--netname", "RedClase"])[0])      # y la red la para entera
            self.assertEqual(self.vb.procesos(), [], ip)

    def test_reparto_a_mano_con_otra_mascara_no_se_toca(self):
        # (su dirección cae en la red: es de esta red, aunque la máscara sea otra; solo la dirección dice «de otra red»)
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.10", "10.0.10.50", mascara="255.255.0.0")
        self.vb.natnet("RedClase", "10.0.10.0/24", activa=True)
        r = self.red_nat()
        self.assertEqual((r["estado"], r["texto"]), ("ya_estaba", "La red NAT «RedClase» (10.0.10.0/24) ya tiene DHCP, de "
                                                     "la 10.0.10.10 a la 10.0.10.50: no lo cambio porque lo ha puesto "
                                                     "alguien a mano."))
        self.sin_cambios()
        # con otra máscara y el nuestro o el de fábrica: se rehace con la máscara de la red
        for de, a in (("10.0.10.100", "10.0.10.200"), ("10.0.10.3", "10.0.10.254")):
            self.vb.llamadas.clear()
            self.vb.servidor_dhcp("RedClase", "10.0.10.2", de, a, mascara="255.255.0.0")
            self.assertHecho(self.red_nat())
            self.assertEqual(self.vb.cambios(), [MODIFY_TODO_10, RESTART_10])
            self.assertEqual(self.vb.dhcps["RedClase"]["mascara"], "255.255.255.0")

    def test_comprobar_mira_tambien_encendido_y_mascara(self):
        # dice que sí y no lo enciende: el rango es el nuestro, pero apagado no está bien
        self.vb.natnet("RedClase", "10.0.10.0/24")
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.100", "10.0.10.200", activo=False)
        self.vb.mentira(("dhcpserver", "modify"))
        r = self.red_nat()
        self.assertEqual(r["estado"], "no_comprobado")
        self.assertTrue(r["texto"].endswith("Su servidor DHCP está apagado: puede que no reparta direcciones."), r["texto"])
        # dice que sí y no lo rehace: el nuestro y encendido, pero con otra máscara, no está bien
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.100", "10.0.10.200", mascara="255.255.0.0")
        for orden in ("stop", "remove", "add"):
            self.vb.mentira(("dhcpserver", orden))
        self.assertEqual(self.red_nat()["estado"], "no_comprobado")

    def test_reparto_a_mano_que_cambia_al_encenderlo_no_se_da_por_hecho(self):
        vb = self.vb

        def lo_cambia(**cambio):
            def vbox_falsa(args, timeout=30, avance=None):
                r = vb(args, timeout, avance)
                if list(args)[:2] == ["dhcpserver", "modify"] and r[0]:
                    vb.dhcps["RedClase"].update(cambio)
                return r
            return vbox_falsa

        vb.natnet("RedClase", "10.0.10.0/24")
        for cambio in ({"de": "10.0.10.20"}, {"a": "10.0.10.60"}, {"mascara": "255.255.0.0"}):
            vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.10", "10.0.10.50", activo=False)
            with mock.patch.object(vbox, "_vbox", lo_cambia(**cambio)):
                r = self.red_nat()
            self.assertEqual(r["estado"], "no_comprobado", cambio)
            self.assertNotIn("Hecho", r["texto"])

    def test_quitar_a_medias_dice_que_la_red_queda_parada(self):
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.100", "10.0.10.200")
        for falla in (("dhcpserver", "stop"), ("natnetwork", "remove")):
            self.vb.natnet("RedClase", "10.0.10.0/24", activa=True)
            self.vb.fallo(falla, "VBoxManage: error: no")
            r = vbox.hacer("quitar_red_nat", {"nombre": "RedClase"})
            self.assertEqual(r["estado"], "error", falla)
            self.assertIn("ha quedado: la red NAT «RedClase» y su servidor DHCP, parados (no los he quitado)", r["texto"])
            self.assertFalse(self.vb.natnets["RedClase"]["activa"])
        self.vb.dhcps.clear()      # sin servidor
        self.vb.fallo(("natnetwork", "remove"), "VBoxManage: error: no")
        r = vbox.hacer("quitar_red_nat", {"nombre": "RedClase"})
        self.assertIn("ha quedado: la red NAT «RedClase», parada (no la he quitado)", r["texto"])
        self.vb.fallo(("natnetwork", "remove"), "VBoxManage: error: no")
        self.assertIn("la xarxa NAT «RedClase», aturada (no l'he treta)",
                      vbox.hacer("quitar_red_nat", {"nombre": "RedClase"}, "ca")["texto"])

    def test_otras_redes_de_punta_a_punta(self):
        for cidr, mascara, srv, de, a in (("10.0.10.64/26", "255.255.255.192", "10.0.10.66", "10.0.10.68", "10.0.10.126"),
                                          ("10.7.0.0/16", "255.255.0.0", "10.7.0.2", "10.7.0.100", "10.7.0.200")):
            self.vb.llamadas.clear()
            nombre = "Red" + cidr.split("/")[1]
            r = vbox.hacer("red_nat", {"nombre": nombre, "valor": cidr})
            self.assertHecho(r)
            self.assertIn(f"con DHCP de la {de} a la {a}", r["texto"])
            self.assertEqual(self.vb.cambios(), [
                ("natnetwork", "add", f"--netname={nombre}", f"--network={cidr}", "--enable", "--dhcp=on"),
                ("dhcpserver", "add", f"--network={nombre}", f"--server-ip={srv}", f"--netmask={mascara}",
                 f"--lower-ip={de}", f"--upper-ip={a}", "--enable")])
            self.assertEqual(self.vb.dhcps[nombre], {"ip": srv, "mascara": mascara, "de": de, "a": a, "activo": True})

    def test_encender_el_dhcp_con_el_servidor_ya_bien(self):
        # el DHCP apagado y un servidor ya bien: se enciende y se prueba un «restart» (no cambia nada guardado), que dice
        # si su servidor está funcionando. Con la red parada, lo cogerá al arrancar
        encender = ("natnetwork", "modify", "--netname=RedClase", "--dhcp=on")
        self.vb.natnet("RedClase", "10.0.10.0/24", dhcp=False)
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.100", "10.0.10.200")
        p = vbox.previsto("red_nat", {"nombre": "RedClase", "valor": "10.0.10.0/24"})
        self.assertEqual(p["orden"].splitlines(), ["VBoxManage natnetwork modify --netname=RedClase --dhcp=on",
                                                   "VBoxManage dhcpserver restart --network=RedClase"])
        r = self.red_nat()
        self.assertHecho(r)
        self.assertEqual(r["texto"], "La red NAT «RedClase» (10.0.10.0/24) ya existe: le activo el DHCP, de la 10.0.10.100 "
                                     "a la 10.0.10.200 (la red no está en marcha: lo cogerá cuando arranque). Hecho y "
                                     "comprobado.")
        self.assertEqual(self.vb.cambios(), [encender, RESTART_10])
        # la red EN MARCHA arrancada sin DHCP (sin VBoxNetDHCP) y el servidor ya en la lista: no se dice «hecho» a secas
        self.vb.llamadas.clear()
        self.vb.natnets["RedClase"]["dhcp"] = False
        self.vb.arrancar("RedClase")
        self.assertEqual(self.vb.procesos(), [("VBoxNetNAT", "RedClase")])
        r = self.red_nat()
        self.assertHecho(r)
        self.assertEqual(r["texto"], "La red NAT «RedClase» (10.0.10.0/24) ya existe: le activo el DHCP, de la 10.0.10.100 "
                                     "a la 10.0.10.200. Hecho y comprobado." + AVISO_EN_MARCHA)
        self.assertEqual(self.vb.cambios(), [encender, RESTART_10])
        self.assertEqual((self.vb.procesos(), self.vb.sueltos()), ([("VBoxNetNAT", "RedClase")], []))
        for orden in ("stop", "start"):      # (al apagar y encender las máquinas que la usan) reparte el nuestro
            self.assertTrue(self.vb(["natnetwork", orden, "--netname", "RedClase"])[0])
        self.assertEqual(self.vb.reparto("RedClase"), ("10.0.10.100", "10.0.10.200"))
        # en marcha, con su VBoxNetDHCP funcionando (el DHCP se apagó a mano con la red en marcha: el proceso sigue,
        # medido): el «restart» va bien y se dice que se nota sin parar la red
        self.assertTrue(self.vb(["natnetwork", "modify", "--netname=RedClase", "--dhcp=off"])[0])
        self.vb.llamadas.clear()
        r = self.red_nat()
        self.assertEqual(r["texto"], "La red NAT «RedClase» (10.0.10.0/24) ya existe: le activo el DHCP, de la 10.0.10.100 "
                                     "a la 10.0.10.200, y reinicio su servidor DHCP para que se note sin parar la red. "
                                     "Hecho y comprobado.")
        self.assertEqual(self.vb.cambios(), [encender, RESTART_10])
        # sin poder mirar los procesos, con un «si»
        self.assertTrue(self.vb(["dhcpserver", "stop", "--network=RedClase"])[0])
        self.vb.natnets["RedClase"]["dhcp"] = False
        self.vb.sin_proc = True
        self.assertTrue(self.red_nat()["texto"].endswith("Hecho y comprobado." + AVISO_NO_SE))

    def test_si_no_se_puede_deshacer_dice_lo_que_queda(self):
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.100", "10.0.10.200")      # huérfano; la red, nueva
        self.vb.fallo(("dhcpserver", "remove"), "VBoxManage: error: no", veces=2)
        self.vb.fallo(("natnetwork", "remove"), "VBoxManage: error: no")
        r = self.red_nat(modo="sin dhcp")
        self.assertIn("ha quedado: la red NAT «RedClase» (10.0.10.0/24); el servidor DHCP de la red «RedClase»", r["texto"])
        self.vb.natnets.clear()
        self.vb.natnet("RedClase", "10.0.10.0/24")      # la red con DHCP: al deshacer no se le vuelve a encender
        self.vb.fallo(("dhcpserver", "remove"), "VBoxManage: error: no")
        self.vb.fallo(("natnetwork", "--dhcp=on"), "VBoxManage: error: no")
        r = self.red_nat(modo="sin dhcp")
        self.assertIn("ha quedado: la red NAT «RedClase» (10.0.10.0/24, sin DHCP)", r["texto"])

    def test_si_el_servidor_cambia_entre_lecturas_vale_la_segunda(self):
        # (la 1.ª lectura lo ve bien; tras encender el DHCP, la 2.ª lo ve con otro reparto)
        vb = self.vb

        def lo_cambia(de, a):
            def vbox_falsa(args, timeout=30, avance=None):
                r = vb(args, timeout, avance)
                if list(args)[:2] == ["natnetwork", "modify"] and "--dhcp=on" in args and r[0]:
                    vb.dhcps["RedClase"].update(de=de, a=a)
                return r
            return vbox_falsa

        vb.natnet("RedClase", "10.0.10.0/24", dhcp=False)
        vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.100", "10.0.10.200")
        with mock.patch.object(vbox, "_vbox", lo_cambia("10.0.10.3", "10.0.10.254")):      # el de fábrica: se cambia
            r = self.red_nat()
        self.assertHecho(r)
        self.assertEqual(vb.cambios(), [("natnetwork", "modify", "--netname=RedClase", "--dhcp=on"), MODIFY_10, RESTART_10])
        vb.llamadas.clear()
        vb.natnets["RedClase"]["dhcp"] = False
        with mock.patch.object(vbox, "_vbox", lo_cambia("10.0.10.10", "10.0.10.50")):      # uno a mano: no se toca
            r = self.red_nat()
        self.assertHecho(r)
        self.assertIn("reparte de la 10.0.10.10 a la 10.0.10.50: no lo cambio porque lo ha puesto alguien a mano", r["texto"])
        self.assertEqual(vb.cambios(), [("natnetwork", "modify", "--netname=RedClase", "--dhcp=on"), RESTART_10])

    def test_sin_dhcp_con_la_red_en_marcha_para_y_quita_el_servidor(self):
        # («natnetwork modify --dhcp off» no quita el servidor ni para su proceso: medido)
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.100", "10.0.10.200")
        self.vb.natnet("RedClase", "10.0.10.0/24", activa=True)
        self.assertIn(("VBoxNetDHCP", "RedClase"), self.vb.procesos())
        p = vbox.previsto("red_nat", {"nombre": "RedClase", "valor": "10.0.10.0/24", "modo": "sin dhcp"})
        self.assertEqual(p["orden"].splitlines(), ["VBoxManage natnetwork modify --netname=RedClase --dhcp=off",
                                                   "VBoxManage dhcpserver stop --network=RedClase",
                                                   "VBoxManage dhcpserver remove --network=RedClase"])
        self.assertHecho(self.red_nat(modo="sin dhcp"))
        self.assertEqual(self.vb.cambios(), [("natnetwork", "modify", "--netname=RedClase", "--dhcp=off"), STOP_SRV_10,
                                             ("dhcpserver", "remove", "--network=RedClase")])
        self.assertEqual((self.vb.natnets["RedClase"]["dhcp"], self.vb.dhcps), (False, {}))
        self.assertEqual(self.vb.procesos(), [("VBoxNetNAT", "RedClase")])      # la red sigue, sin su DHCP suelto

    def test_sin_dhcp_en_marcha_a_medias_dice_que_su_servidor_queda_parado(self):
        # parado su servidor, no hay manera de volver a arrancarlo solo («restart» falla si no está funcionando, medido;
        # y «dhcpserver start» lo dejaría suelto): se dice en llano, y la red vuelve a tener DHCP
        self.vb.servidor_dhcp("RedClase", "10.0.10.2", "10.0.10.100", "10.0.10.200")
        self.vb.natnet("RedClase", "10.0.10.0/24", activa=True)
        self.vb.fallo(("dhcpserver", "remove"), "VBoxManage: error: no")
        r = self.red_nat(modo="sin dhcp")
        self.assertEqual(r["estado"], "error")
        self.assertIn("ha quedado: el servidor DHCP de la red «RedClase», parado (volverá a repartir cuando la red vuelva "
                      "a arrancar)", r["texto"])
        self.assertEqual(self.vb.cambios(), [("natnetwork", "modify", "--netname=RedClase", "--dhcp=off"), STOP_SRV_10,
                                             ("dhcpserver", "remove", "--network=RedClase"),
                                             ("natnetwork", "modify", "--netname=RedClase", "--dhcp=on")])
        self.assertEqual((self.vb.natnets["RedClase"]["dhcp"], self.vb.procesos(), self.vb.sueltos()),
                         (True, [("VBoxNetNAT", "RedClase")], []))
        for orden in ("stop", "start"):      # (y es verdad: vuelve al arrancar la red)
            self.assertTrue(self.vb(["natnetwork", orden, "--netname", "RedClase"])[0])
        self.assertEqual(self.vb.reparto("RedClase"), ("10.0.10.100", "10.0.10.200"))
        # sin poder saber si está en marcha, con un «si»; con la red parada no se ha perdido nada
        self.vb.sin_proc = True
        self.vb.fallo(("dhcpserver", "remove"), "VBoxManage: error: no")
        self.assertIn("el servidor DHCP de la red «RedClase», parado si la red estaba en marcha",
                      self.red_nat(modo="sin dhcp")["texto"])
        self.vb.sin_proc = False
        self.assertTrue(self.vb(["natnetwork", "stop", "--netname", "RedClase"])[0])
        self.vb.fallo(("dhcpserver", "remove"), "VBoxManage: error: no")
        self.assertIn("no ha quedado nada a medias", self.red_nat(modo="sin dhcp")["texto"])
        self.assertNotIn("dhcpserver restart", " ".join(" ".join(c) for c in self.vb.cambios()))

    def test_ninguna_orden_de_las_redes_nat_deja_un_servidor_suelto(self):
        """Recorre TODAS las órdenes de red_nat (con y sin DHCP) y quitar_red_nat, en «previsto» y en «hacer», con sus
        deshacer: la red sin crear, con y sin DHCP, parada, en marcha y en marcha con su servidor parado; cada clase de
        servidor (ninguno, el nuestro, el de fábrica, a mano, encendidos o apagados, fuera de la .2, con otra máscara,
        de otra subred); cada orden fallando una vez; y con y sin poder mirar los procesos. Nunca «dhcpserver start» ni
        «natnetwork start»; «natnetwork stop» solo para quitar una red; en una red que ya tenía servidor, nunca
        «dhcpserver add», ni, fuera de quitar la red o de «sin DHCP», «dhcpserver stop» o «remove»; y al acabar,
        ningún VBoxNetDHCP suelto (los que «natnetwork stop» ya no pararía)."""
        import itertools
        vb, b = self.vb, "10.0.10."
        servidores = {"ninguno": None, "nuestro": (b + "2", b + "100", b + "200", "255.255.255.0", True),
                      "nuestro_apagado": (b + "2", b + "100", b + "200", "255.255.255.0", False),
                      "fabrica": (b + "2", b + "3", b + "254", "255.255.255.0", True),
                      "fabrica_apagado": (b + "2", b + "3", b + "254", "255.255.255.0", False),
                      "a_mano": (b + "2", b + "10", b + "50", "255.255.255.0", True),
                      "a_mano_apagado": (b + "2", b + "10", b + "50", "255.255.255.0", False),
                      "fuera_de_la_2": (b + "5", b + "100", b + "200", "255.255.255.0", True),
                      "fuera_de_la_2_fabrica": (b + "5", b + "3", b + "254", "255.255.255.0", True),
                      "otra_mascara": (b + "2", b + "100", b + "200", "255.255.0.0", True),
                      "otra_subred": ("192.168.77.2", "192.168.77.10", "192.168.77.20", "255.255.255.0", True)}
        fallos = (None, ("dhcpserver", "add"), ("dhcpserver", "modify"), ("dhcpserver", "restart"),
                  ("dhcpserver", "stop"), ("dhcpserver", "remove"), ("natnetwork", "add"), ("natnetwork", "modify"),
                  ("natnetwork", "stop"), ("natnetwork", "remove"), ("list", "dhcpservers"), ("list", "natnets"))
        vistos, estados = 0, set()
        for dhcp, (clase, srv), marcha, op, falla, sin_proc in itertools.product(
                (None, True, False), servidores.items(), ("parada", "en_marcha", "su_dhcp_parado"),
                ("con", "sin", "quitar"), fallos, (False, True)):
            if dhcp is None and (marcha != "parada" or op == "quitar"):      # (sin red: ni en marcha ni que quitar)
                continue
            for d in (vb.natnets, vb.dhcps, vb.vivos, vb.archivos, vb._num_srv):
                d.clear()
            vb.huerfanos.clear()
            vb._fallos.clear()
            vb.sin_proc = sin_proc
            if dhcp is not None:
                vb.natnet("RedClase", "10.0.10.0/24", dhcp=dhcp)
            if srv:
                vb.servidor_dhcp("RedClase", srv[0], srv[1], srv[2], srv[3], activo=srv[4])
            if marcha != "parada":
                vb.arrancar("RedClase")
                if not srv:      # (en marcha sin servidor: el de fábrica que puso al arrancar, quitado a mano)
                    vb.dhcps.pop("RedClase", None)
                    vb.vivos.pop("RedClase", None)
                if marcha == "su_dhcp_parado":
                    vb.vivos.pop("RedClase", None)
            datos = {"nombre": "RedClase"} if op == "quitar" else dict(
                {"nombre": "RedClase", "valor": "10.0.10.0/24"}, **({"modo": "sin dhcp"} if op == "sin" else {}))
            que = "quitar_red_nat" if op == "quitar" else "red_nat"
            vb.llamadas.clear()
            previstas = [ln.split()[1:] for ln in vbox.previsto(que, datos)["orden"].splitlines()]
            self.assertEqual(vb.cambios(), [])
            if falla:
                vb.fallo(falla, "VBoxManage: error: no")
            r = vbox.hacer(que, datos)
            caso = (dhcp, clase, marcha, op, falla, sin_proc, r["estado"], r["texto"])
            estados.add(r["estado"])
            hechas = [list(o) for o in vb.cambios()]
            quita_la_red = op == "quitar" or any(o[:2] == ["natnetwork", "remove"] for o in hechas)
            for o in hechas + previstas:
                self.assertNotIn(o[:2], (["dhcpserver", "start"], ["natnetwork", "start"]), caso)
                if o[:2] == ["natnetwork", "stop"]:
                    self.assertTrue(quita_la_red and (o in hechas or op == "quitar"), caso)
                if srv:      # la red ya tenía servidor: ni se crea otro ni, para cambiarlo, se quita
                    self.assertNotEqual(o[:2], ["dhcpserver", "add"], caso)
                    if op == "con" and not quita_la_red:
                        self.assertNotIn(o[:2], (["dhcpserver", "stop"], ["dhcpserver", "remove"]), caso)
            self.assertEqual(vb.sueltos(), [], caso)
            en_marcha = dhcp is not None and marcha != "parada"      # la frase, la de verdad
            if "no está en marcha" in r["texto"]:
                self.assertFalse(en_marcha or sin_proc, caso)
            if "Ojo: la red está en marcha" in r["texto"]:
                self.assertTrue(en_marcha and not sin_proc, caso)
            if en_marcha and op == "con" and not falla and not sin_proc and vb.reparto("RedClase") is None and \
                    r["estado"] == "hecho" and "dhcpserver" in " ".join(" ".join(o) for o in hechas):
                self.assertIn(AVISO_EN_MARCHA, r["texto"], caso)
            if op == "quitar" and r["estado"] == "hecho":
                self.assertEqual(vb.procesos(), [], caso)
            vistos += 1
        self.assertGreater(vistos, 2500)
        self.assertTrue({"hecho", "ya_estaba", "error", "no_comprobado"} <= estados, estados)


class Puerta(unittest.TestCase):
    def test_la_orden_va_como_lista_con_tope_y_entorno_limpio(self):
        hecho = subprocess.CompletedProcess([], 0, stdout="hola\n", stderr="")
        sucio = {"QT_QPA_PLATFORM_PLUGIN_PATH": "/x/.venv/lib/python3.12/site-packages/cv2/qt/plugins",
                 "QT_QPA_FONTDIR": "/x/site-packages/cv2/qt/fonts", "LD_LIBRARY_PATH": "/x/cv2/../../lib64:/opt/mia/lib"}
        with mock.patch.dict(os.environ, sucio), mock.patch.object(subprocess, "run", return_value=hecho) as run:
            self.assertEqual(VBOX_REAL(["list", "vms"], 7), (True, "hola\n", ""))
        args, kw = run.call_args
        self.assertEqual(args[0], ["VBoxManage", "list", "vms"])
        self.assertEqual(kw["timeout"], 7)
        self.assertFalse(kw.get("shell"))
        self.assertNotIn("QT_QPA_PLATFORM_PLUGIN_PATH", kw["env"])
        self.assertNotIn("QT_QPA_FONTDIR", kw["env"])
        self.assertEqual(kw["env"]["LD_LIBRARY_PATH"], "/opt/mia/lib")

    def test_virtualbox_colgado_o_sin_instalar(self):
        with mock.patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("VBoxManage", 5)):
            self.assertEqual(VBOX_REAL(["list", "vms"], 5), (False, "", vbox.ERR_TIEMPO))
        with mock.patch.object(subprocess, "run", side_effect=FileNotFoundError("VBoxManage")):
            self.assertEqual(VBOX_REAL(["list", "vms"]), (False, "", vbox.ERR_FALTA))
        self.assertIn("no ha contestado", vbox._traducir(vbox.ERR_TIEMPO, "es")[1])
        self.assertIn("No trobo VirtualBox", vbox._traducir(vbox.ERR_FALTA, "ca")[1])

    def test_las_largas_leen_el_avance(self):
        class Proceso:
            def __init__(self, args, **kw):
                self.args, self.kw, self.returncode = args, kw, 0
                import io
                self.stdout = io.BufferedReader(io.BytesIO(b"Machine has been successfully cloned\n"))
                self.stderr = io.BufferedReader(io.BytesIO(b"0%...10%...50%...100%\n"))

            def wait(self, timeout=None):
                return 0
        vistos = []
        with mock.patch.object(subprocess, "Popen", Proceso):
            ok, out, err = VBOX_REAL(["clonevm", "x"], 60, vistos.append)
        self.assertTrue(ok)
        self.assertIn("cloned", out)
        self.assertEqual(vistos, [0, 10, 50, 100])

    def test_cerrojo_si_una_prueba_llega_al_virtualbox_de_verdad(self):
        self.assertEqual(os.environ.get("SCRIPTS_ASIX_PRUEBAS"), "1")
        for llamar in (lambda: VBOX_REAL(["list", "vms"]), lambda: VBOX_REAL(["clonevm", "x"], 5, print),
                       lambda: fleet._vbox("list", "vms"), lambda: vm._vbox("list", "vms"), vm.running_vms):
            with self.assertRaises(AssertionError):
                llamar()

    def test_el_cerrojo_no_se_lo_traga_nadie(self):
        with mock.patch.object(vbox, "_vbox", VBOX_REAL), self.assertRaises(AssertionError):
            vbox.hacer("estado", {"maquina": "UbuntuSrv"})

    def test_fleet_y_vm_pasan_el_entorno_limpio(self):
        hecho = subprocess.CompletedProcess([], 0, stdout="", stderr="")
        with mock.patch.dict(os.environ, {"QT_QPA_FONTDIR": "/x/cv2/qt/fonts"}), \
                mock.patch.object(subprocess, "run", return_value=hecho) as run:
            fleet._vbox("list", "vms")
            vm._vbox("list", "vms")
            vm.running_vms()
        for llamada in run.call_args_list:
            self.assertNotIn("QT_QPA_FONTDIR", llamada.kwargs["env"])


class EntornoLimpio(unittest.TestCase):
    def test_quita_lo_de_opencv_y_deja_lo_del_alumno(self):
        base = {"QT_QPA_PLATFORM_PLUGIN_PATH": "/a/site-packages/cv2/qt/plugins", "QT_QPA_FONTDIR": "/usr/share/fonts/mias",
                "LD_LIBRARY_PATH": "/a/site-packages/cv2/../../lib64", "PATH": "/usr/bin", "HOME": "/home/alumne"}
        env = pc.entorno_limpio(base)
        self.assertNotIn("QT_QPA_PLATFORM_PLUGIN_PATH", env)
        self.assertEqual(env["QT_QPA_FONTDIR"], "/usr/share/fonts/mias")      # la del alumno se queda
        self.assertNotIn("LD_LIBRARY_PATH", env)
        self.assertEqual((env["PATH"], env["HOME"]), ("/usr/bin", "/home/alumne"))
        self.assertEqual(base["LD_LIBRARY_PATH"], "/a/site-packages/cv2/../../lib64")      # no toca el de la app

    def test_lo_del_entorno_virtual_de_la_app(self):
        if sys.prefix == sys.base_prefix:
            self.skipTest("sin entorno virtual")
        env = pc.entorno_limpio({"LD_LIBRARY_PATH": os.path.join(sys.prefix, "lib") + ":/opt/x"})
        self.assertEqual(env["LD_LIBRARY_PATH"], "/opt/x")


# ---------------------------------------------------------------- guardias leyendo el código


class Guardias(unittest.TestCase):
    FUENTE = Path(vbox.__file__).read_text(encoding="utf-8")

    def test_sin_consola_ni_evaluar_texto(self):
        for p in ("shell" + "=True", "os." + "system", "os." + "popen", "ev" + "al(", "ex" + "ec("):
            self.assertNotIn(p, self.FUENTE)

    def test_solo_vbox_llama_a_subprocess(self):
        fuera = []
        for nodo in ast.walk(ast.parse(self.FUENTE)):
            if isinstance(nodo, ast.FunctionDef) and nodo.name != "_vbox":
                for n in ast.walk(nodo):
                    if isinstance(n, ast.Call) and ast.unparse(n.func).startswith(("subprocess.", "os.exec", "os.spawn")):
                        fuera.append((nodo.name, ast.unparse(n.func)))
        self.assertEqual(fuera, [])
        vbox_fn = next(n for n in ast.walk(ast.parse(self.FUENTE)) if isinstance(n, ast.FunctionDef) and n.name == "_vbox")
        llamadas = {ast.unparse(n.func) for n in ast.walk(vbox_fn) if isinstance(n, ast.Call)}
        self.assertTrue({"subprocess.run", "subprocess.Popen"} <= llamadas)

    def test_solo_biblioteca_estandar_y_nada_de_red(self):
        importados = set()
        for n in ast.walk(ast.parse(self.FUENTE)):
            if isinstance(n, ast.Import):
                importados |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom) and n.module:
                importados.add(n.module.split(".")[0])
        self.assertTrue(importados - {"pc", "vm"} <= set(sys.stdlib_module_names), importados)
        for red in ("urllib", "http", "ftplib", "requests", "smtplib"):
            self.assertNotIn(red, importados)

    def test_nunca_borra_tambien_las_iso(self):
        self.assertNotIn("--delete" + "-all", self.FUENTE)
        self.assertNotIn("unattended", self.FUENTE.split('"""', 2)[2])      # fuera del texto de arriba, ni nombrarlo

    def test_sin_nombres_de_maquinas_ni_rutas_personales(self):
        self.assertNotRegex(self.FUENTE, r"/home/[a-z]")
        for fuente in (self.FUENTE, Path(__file__).read_text(encoding="utf-8"),
                       Path(vbox.__file__).with_name("testkit_vbox.py").read_text(encoding="utf-8")):
            self.assertNotRegex(fuente, r"/home/(?!alumne\b)[a-z]")


if __name__ == "__main__":
    unittest.main()
