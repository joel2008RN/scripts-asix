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


class RedNat(unittest.TestCase):
    """La red NAT que la app monta en VirtualBox (con una VirtualBox de mentira: no se toca la de verdad)."""

    def test_red_nat_de_virtualbox(self):
        import vm as vmlib
        calls, state = [], {"nets": "Name:         XarxaClasse\nNetwork:      10.0.10.0/24\nDHCP Server:  Yes\n",
                            "info": 'nic1="nat"\nVMState="running"\n'}

        def vbox(*a):
            calls.append(a)
            if a[:2] == ("list", "natnetworks"):
                return True, state["nets"]
            if a[0] == "showvminfo":
                return True, state["info"]
            if a[:2] == ("natnetwork", "add"):
                state["nets"] += f"\nName:         {a[3]}\nNetwork:      {a[5]}\nDHCP Server:  Yes\n"
            return True, ""
        old, vmlib._vbox = vmlib._vbox, vbox
        self.addCleanup(lambda: setattr(vmlib, "_vbox", old))
        self.assertIn("He creado", vmlib.nat_network("ISO1", "22.22.22.0/24"))
        self.assertIn(("natnetwork", "add", "--netname", "ISO1", "--network", "22.22.22.0/24", "--enable", "--dhcp", "on"), calls)
        self.assertIn("ya existía", vmlib.nat_network("ISO1", "22.22.22.0/24"))            # repetir no hace nada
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
        state["info"] = 'nic1="natnetwork"\nnat-network1="ISO1"\nVMState="poweroff"\n'
        self.assertIn("ya estaba", vmlib.attach_nat("Ubuntu", "ISO1"))
        with self.assertRaises(vmlib.VMError):
            vmlib.attach_nat("Ubuntu", "NoExiste")
        doc, problems = server.import_script('PRACTICA="T"\nTITOL="t"\nxarxa_nat "ISO1" "22.22.22.0/24"\nvm w "Windows"\nconnecta_xarxa "ISO1"\nfinal')
        self.assertEqual((problems, [s["fn"] for s in doc["steps"]][:3]), ([], ["xarxa_nat", "vm", "connecta_xarxa"]))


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
