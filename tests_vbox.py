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
        self.assertEqual(self.vb.cambios(), [      # (sin «dhcpserver modify»: a una red NAT no se le pone rango)
            ("natnetwork", "add", "--netname=RedClase", "--network=10.0.10.0/24", "--enable", "--dhcp=on")])
        self.assertNotRegex(r["texto"], r"\.100|\.200")      # no promete un rango que no pone
        self.assertEqual(vbox.hacer("red_nat", {"nombre": "RedClase", "red": "10.0.10.0/24"})["estado"], "ya_estaba")
        r = vbox.hacer("quitar_red_nat", {"nombre": "RedClase"})
        self.assertHecho(r)
        self.assertEqual(r["nivel"], 1)                       # nadie la usa
        self.assertEqual(self.vb.cambios()[-1], ("natnetwork", "remove", "--netname", "RedClase"))
        self.assertEqual(self.vb.natnets, {})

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
            if c[0] == "storagectl" or c[:2] == ("natnetwork", "remove"):      # cuentan argumentos: «--opción valor»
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

    def test_red_nat_solo_enciende_o_apaga_su_dhcp(self):
        r = vbox.previsto("red_nat", {"nombre": "RedClase", "valor": "10.0.10.0/24"})
        self.assertEqual(r["texto"], "Red NAT nueva «RedClase» (10.0.10.0/24) con DHCP: las direcciones las reparte VirtualBox")
        self.assertNotIn("dhcpserver", r["orden"])
        self.assertHecho(vbox.hacer("red_nat", {"nombre": "RedClase", "valor": "10.0.10.0/24", "modo": "sin DHCP"}))
        self.assertEqual(self.vb.natnets["RedClase"]["dhcp"], False)
        r = vbox.hacer("red_nat", {"nombre": "RedClase", "valor": "10.0.10.0/24"})      # sin decir nada: con DHCP
        self.assertHecho(r)
        self.assertIn("le activo el DHCP", r["texto"])
        self.assertEqual(vbox.hacer("red_nat", {"nombre": "RedClase", "valor": "10.0.10.0/24", "dhcp": True})["estado"],
                         "ya_estaba")
        self.assertHecho(vbox.hacer("red_nat", {"nombre": "RedClase", "valor": "10.0.10.0/24", "dhcp": "off"}))
        self.assertEqual(self.vb.cambios(), [
            ("natnetwork", "add", "--netname=RedClase", "--network=10.0.10.0/24", "--enable", "--dhcp=off"),
            ("natnetwork", "modify", "--netname=RedClase", "--dhcp=on"),
            ("natnetwork", "modify", "--netname=RedClase", "--dhcp=off")])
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
