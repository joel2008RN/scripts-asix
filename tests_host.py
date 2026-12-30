"""Pruebas de la ventana de Packet Tracer de este ordenador (`host.py`) y de cómo la trata el motor.

    .venv/bin/python -m unittest tests_host -v
"""
import testkit  # noqa: F401
import contextlib
import io
import os
import unittest
from unittest import mock

from PIL import Image, ImageDraw

import ai
import core
import engine
import ocr
import steps_pc
import term
import vm
from testkit import FakeDesk, fake_run


def _no_lanzar():
    raise AssertionError("una prueba ha intentado abrir Packet Tracer de verdad: las pruebas nunca lo lanzan")


def setUpModule():
    """Ninguna prueba de este archivo puede abrir Packet Tracer de verdad (se probó sin querer: abrió dos). Solo
    `AbrirPacketTracer` usa la función real, y con `subprocess.Popen` sustituido por un registro."""
    import host
    global _LANZAR_DE_VERDAD, _GUARDIA
    _LANZAR_DE_VERDAD = host.launch_pt
    _GUARDIA = mock.patch.object(host, "launch_pt", _no_lanzar)
    _GUARDIA.start()


def tearDownModule():
    _GUARDIA.stop()


@contextlib.contextmanager
def pt_abierto():
    """Packet Tracer «ya abierto» para las pruebas que llegan a `open_pc` sin querer hablar de abrirlo: hay una ventana suya y,
    si algo intentara lanzarlo, la prueba falla (nunca se lanza de verdad)."""
    import host

    def lanzar():
        raise AssertionError("no se debe abrir Packet Tracer: ya hay una ventana suya")
    old = host.windows, host.launch_pt
    host.windows, host.launch_pt = (lambda only=None: [{"id": 1, "title": "Cisco Packet Tracer"}]), lanzar
    try:
        yield
    finally:
        host.windows, host.launch_pt = old


class PantallaDelPC(unittest.TestCase):
    """La ventana de Packet Tracer de este ordenador: qué se deja tocar y qué no."""

    def test_solo_ventanas_de_programas_permitidos(self):
        import host
        with FakeDesk({0x01e00035: ("Cisco Packet Tracer - red.pkt", "PacketTracer"), 0x01e00049: ("Router0", "PacketTracer"),
                       0x03a00007: ("Terminal", "Gnome-terminal"), 0x04000003: ("Router0 - Mozilla Firefox", "firefox"),
                       0x05000001: ("Router0", "www.ejemplo.com__packettracer", "Chromium")}):
            wins = host.windows()
            self.assertEqual([w["title"] for w in wins], ["Cisco Packet Tracer - red.pkt", "Router0"])      # ni terminal ni navegadores
            self.assertFalse(host.allowed(0x05000001))      # llevar «packettracer» en el nombre no basta: cuenta la clase entera
            self.assertFalse(host.allowed(0x0badbad))       # una ventana que ya no existe tampoco
        self.assertEqual(host.pick("Router0", wins)["id"], 0x01e00049)
        self.assertEqual(host.pick("cisco packet tracer", wins)["id"], 0x01e00035)      # la principal, con el archivo detrás
        self.assertIsNone(host.pick("Terminal", wins))

    def test_el_aparato_tiene_que_ser_ese_y_no_uno_parecido(self):
        import host
        wins = [{"id": 1, "title": "Cisco Packet Tracer - PC0-lab.pkt"}, {"id": 2, "title": "R10"}, {"id": 3, "title": "Router1"}]
        self.assertIsNone(host.pick("R1", wins))            # «R10» no es «R1»: mejor preguntar que configurar otro aparato
        self.assertIsNone(host.pick("PC0", wins))           # que el archivo se llame así no convierte la principal en el PC
        self.assertIsNone(host.pick("R", wins))
        self.assertEqual(host.pick("r10", wins)["id"], 2)
        self.assertIsNone(host.pick("R10", wins + [{"id": 4, "title": "R10"}]))      # dos iguales: no se adivina

    def test_a_media_frase_si_otra_ventana_se_pone_delante_se_para(self):
        with FakeDesk({0x49: ("Router0", "PacketTracer"), 0x99: ("Mensajes", "Chat")}, active=0x49) as desk:
            w = desk.window("Router0")
            desk.steal_at = 5                               # tras la quinta tecla, un aviso coge el foco
            with self.assertRaises(vm.VMError):
                w.type("show running-config")
            self.assertEqual(len(desk.keys), 5)             # ni una tecla más va a la otra ventana
            self.assertNotIn(("wmctrl", "-i", "-a", hex(0x49)), desk.ran)      # y no se le quita el foco para seguir
            desk.active, desk.keys, desk.steal_at = 0x99, [], None
            desk.focus_after = 3                            # la ventana tarda en venir delante: se mira otra vez al final
            w.type("ok")
            self.assertEqual(len(desk.keys), 2)
            desk.active, desk.focus_after = 0x99, None
            with self.assertRaises(vm.VMError):             # y si no viene, no se teclea ni se hace clic
                w.click(10, 10)
            self.assertEqual(desk.buttons, 0)

    def test_si_packet_tracer_encoge_la_ventana_se_vuelve_a_agrandar(self):
        with FakeDesk({0x49: ("Router0", "PacketTracer")}, active=0x49) as desk:
            desk.geo[0x49] = (1068, 637, 424, 360)          # la ventana de un aparato recién abierto: no se lee nada
            w = desk.window("Router0")
            self.assertEqual(desk.geo[0x49][2:], (940, 760))
            desk.geo[0x49] = (1068, 637, 424, 360)          # al volver delante, Packet Tracer la deja otra vez pequeña
            w.type("enable")
            self.assertEqual(desk.geo[0x49][2:], (940, 760))
            self.assertEqual(len(desk.keys), 6)

    def test_si_la_ventana_se_cierra_no_se_toca_la_que_herede_su_numero(self):
        with FakeDesk({0x49: ("Router0", "PacketTracer")}, active=0x49) as desk:
            w = desk.window("Router0")
            desk.wins[0x49] = ("Banco", "firefox")          # se cierra el router y otro programa recibe ese número
            with self.assertRaises(vm.VMError):
                w.type("enable")
            self.assertEqual(desk.keys, [])

    def test_pantalla_ampliada_y_sesion_compartida(self):
        import host
        with FakeDesk({0x49: ("Router0", "PacketTracer"), 0x50: ("PC0", "PacketTracer")}, active=0x49) as desk:
            desk.session.monitor["scale"] = 1.5             # ampliada, y las medidas no cuadran: no se toca nada
            desk.root = (1707, 1067)
            with self.assertRaises(host.Unavailable):
                host.Window("Router0")
            desk.session.monitor["scale"], desk.root = 2.0, (2560, 1600)      # ampliada pero todo en los mismos píxeles: vale
            a, b = host.Window("Router0"), host.Window("PC0")
            self.assertIs(a.s, b.s)
            a.close()                                       # soltar una ventana no deja a la otra sin sesión
            self.assertEqual(desk.stops, 0)
            self.assertIsNone(a.wake())                     # (una captura en negro no rompe por falta de «despertar»)

    def test_una_ia_no_decide_nada_en_este_ordenador(self):
        run, _ = fake_run('pc "Router0"\nclic_text "CLI"', {"a": []}, {}, "ia")
        run.cur, run.vms = "pc:Router0", {"pc:Router0": type("W", (), {"host": True})(), "vm": object()}
        run.doc = {"practica": "T"}
        old = ai.advise, core.mem_load
        ai.advise = lambda *a, **k: self.fail("no se pregunta a la IA por la pantalla de este ordenador")
        core.mem_load = lambda: {run.key(1): ['tecla "Escape"']}
        try:
            self.assertFalse(run.ai_help(1, "no encuentro CLI", []))
            self.assertFalse(run.remembered(1, []))
        finally:
            ai.advise, core.mem_load = old

    def test_si_se_deja_de_compartir_se_vuelve_a_pedir_permiso(self):
        import host
        run, _ = fake_run('pc "Router0"', {"a": []}, {})
        run.cur, run.vms, run._pc_ok = "pc:Router0", {"pc:Router0": object(), "pc:PC0": object(), "vm": object()}, True
        old, stops = host.stop, []
        host.stop = lambda: stops.append(1)
        try:
            run.pc_lost()
        finally:
            host.stop = old
        self.assertEqual((list(run.vms), run._pc_ok, stops), (["vm"], False, [1]))

    def test_combinaciones_del_sistema_no(self):
        import host
        for combo in ("super", "alt+Tab", "alt+F4", "ctrl+alt+t", "ctrl+alt+Delete", "win+r",
                      "alt+F1", "alt+F6", "alt+F7", "alt+F8", "alt+F10", "alt+space", "alt+Escape", "shift+alt+Tab"):
            with self.assertRaises(vm.VMError, msg=combo):
                host.parse_combo(combo)
        self.assertEqual(host.parse_combo("alt+a"), ([0xffe9], ord("a")))      # los menús del programa sí
        self.assertEqual(host.parse_combo("ctrl+c"), ([0xffe3], ord("c")))
        self.assertEqual(host.parse_combo("Return"), ([], 0xff0d))
        self.assertEqual(host.parse_combo("ctrl+shift+F6"), ([0xffe3, 0xffe1], 0xffc3))
        self.assertEqual((host.keysym("a"), host.keysym("ñ"), host.keysym("€")), (0x61, 0xf1, 0x010020ac))

    def test_consola_de_un_router(self):
        rows = ["Router(config-if)#no shutdown", "Router(config-if)#", "%LINK-3-UPDOWN: Interface GigabitEthernet0/0, changed state to down"]
        self.assertEqual(term.waiting([{"text": t} for t in rows]), "prompt")      # el aviso del router no tapa el indicador
        self.assertEqual([term.waiting([{"text": t}]) for t in (" --More-- ", "--Más--(12%)", "Router#")], ["more", "more", "prompt"])

    def test_si_el_pc_no_da_imagen_no_se_insiste(self):
        import host
        old, calls = host.Window, []

        def window(title):
            calls.append(title)
            raise (host.Unavailable("sin imagen") if title == "R1" else vm.VMError("No encuentro la ventana"))
        host.Window = window
        try:
            with pt_abierto():
                run, _ = fake_run('pc "R1"', {"a": []}, {}, onfail="ask")      # (con «ask»: las tarjetas de espera)
                with self.assertRaises(engine.NoRetry):       # no se puede ver la pantalla: ni una pregunta, se deja al alumno
                    run.open_pc("R1")
                self.assertEqual((calls, run.asked), (["R1"], ["manual"]))      # (la única pregunta es el permiso)
                with self.assertRaises(engine.NoRetry):       # la ventana no aparece: se pregunta tres veces y basta
                    run.open_pc("PC0")
                self.assertEqual((len(calls), len(run.asked)), (5, 4))
        finally:
            host.Window = old

    def test_packet_tracer_cerrado_se_espera_sin_pedir_continuar(self):
        # La ventana que falta no se pide con una tarjeta «pulsa Continuar»: se espera a verla aparecer (el alumno no pulsa nada).
        import host
        old_window, old_windows, tarjetas = host.Window, host.windows, []

        def window(title):
            raise vm.VMError("No encuentro la ventana")
        host.Window = window
        try:
            run, _ = fake_run('pc "PC0"', {"a": []}, {}, onfail="ask")      # (con «ask»; sin tarjeta: la de abajo)
            run._pc_ok = True
            run.wait_student = lambda msg, check=None, extra=None: (tarjetas.append((msg, check)), run.asked.append("espera"))[0]
            with pt_abierto(), self.assertRaises(engine.NoRetry):
                run.open_pc("PC0")
            self.assertEqual(run.asked, ["espera"] * 3)      # ninguna tarjeta manual
            self.assertTrue(all("Continuar" not in msg for msg, _ in tarjetas))
            check = tarjetas[0][1]
            host.windows = lambda only=None: []
            self.assertFalse(check())      # sin ventana: sigue esperando
            host.windows = lambda only=None: [{"id": 1, "title": "PC0"}]
            self.assertTrue(check())      # aparece: sigue sola
            host.windows = lambda only=None: [{"id": 1, "title": "PC0"}, {"id": 2, "title": "PC0"}]
            self.assertFalse(check())      # dos con el mismo nombre: no se adivina
            host.windows = lambda only=None: (_ for _ in ()).throw(host.Unavailable("sin imagen"))
            self.assertTrue(check())      # no se puede mirar: que lo diga open_pc, no esperar para siempre
        finally:
            host.Window, host.windows = old_window, old_windows

    def test_sin_alumno_la_ventana_que_falta_se_espera_acotado_y_falla_en_llano(self):
        # (sin alumno) en el Asistente (`hazlo_tu` False) y, en «Código», con «auto» o «ia» (tarea 7 de la unión) no hay
        # tarjeta: se espera como mucho SOLO_PC_SECS y el paso falla en llano (y se deja para el final)
        import host
        import testkit
        old_window = host.Window

        def window(title):
            raise vm.VMError("No encuentro la ventana")
        host.Window = window
        try:
            for onfail, codigo in (("ask", False), ("auto", True), ("ia", True)):
                run, _ = fake_run('pc "PC0"', {"a": []}, {}, onfail=onfail)
                if not codigo:
                    run.__class__ = type("Asistente", (type(run),), {"hazlo_tu": False})
                run._pc_ok = True
                with pt_abierto(), testkit.clock() as c, self.assertRaises(core.Stuck) as e:
                    run.sleep = c.sleep
                    t0 = c.now
                    try:
                        run.open_pc("PC0")
                    finally:
                        secs = c.now - t0
                self.assertEqual(run.asked, [], onfail)      # ni tarjeta de espera ni manual
                self.assertIn("«PC0»", str(e.exception))
                self.assertIn(f"{steps_pc.SOLO_PC_SECS} s", str(e.exception))
                self.assertTrue(steps_pc.SOLO_PC_SECS <= secs < steps_pc.SOLO_PC_SECS + 5, secs)
        finally:
            host.Window = old_window      # (con `hazlo_tu` True: la prueba de arriba, «se espera sin pedir continuar»)

    def test_en_el_pc_no_se_abren_programas_ni_se_rescata(self):
        run, _ = fake_run('pc "Router0"\nobre "gnome-terminal"', {"a": []}, {})
        run._dead = run._ended = None
        win = type("W", (), {"host": True, "windows": False, "name": "pc", "size": lambda self: (900, 700)})()
        run.vms, run.cur = {"pc:Router0": win}, "pc:Router0"
        with self.assertRaises(engine.NoRetry):
            run.i = 1
            run.step(run.steps[1])
        self.assertFalse(run.try_unstick(1, []))


class Minimizada(FakeDesk):
    """Un escritorio donde la ventana está minimizada hasta que se la trae con `wmctrl -a`."""

    def run(self, *a):
        if a[:2] == ("xwininfo", "-id") and getattr(self, "hidden", False):
            return "  Map State: IsUnMapped\n"
        if a[:3] == ("wmctrl", "-i", "-a"):
            self.hidden = False
        return super().run(*a)


class SeguridadDelPC(unittest.TestCase):
    """Lo que protege al ordenador del alumno: solo Packet Tracer, y con la ventana delante y con su título."""

    def test_una_ventana_minimizada_se_trae_y_solo_esa(self):
        with Minimizada({0x49: ("Router0", "PacketTracer"), 0x99: ("Mensajes", "Chat")}, active=0x49) as desk:
            desk.hidden = True
            w = desk.window("Router0")
            self.assertEqual(w.rect()[2:], desk.geo[0x49][2:])
            self.assertEqual([a for a in desk.ran if a[:3] == ("wmctrl", "-i", "-a")], [("wmctrl", "-i", "-a", hex(0x49))])

    def test_si_la_ventana_cambia_de_nombre_no_se_teclea_en_ella(self):
        with FakeDesk({0x49: ("Router0", "PacketTracer")}, active=0x49) as desk:
            w = desk.window("Router0")
            desk.wins[0x49] = ("Cisco Packet Tracer - red.pkt", "PacketTracer")      # sigue siendo PT, pero ya no es ese aparato
            with self.assertRaises(vm.VMError):
                w.type("enable")
            self.assertEqual(desk.keys, [])
            desk.wins[0x4a] = ("Router0", "PacketTracer")      # y si hay otra con ese nombre, es esa
            desk.geo[0x4a], desk.focus_after = desk.geo[0x49], 1
            w.type("ok")
            self.assertEqual((w.wid, len(desk.keys)), (0x4a, 2))
            desk.active = 0x4a

    def test_preguntar_por_una_ventana_solo_mira_la_clase_de_esa(self):
        import host
        with FakeDesk({0x49: ("Router0", "PacketTracer"), 0x50: ("PC0", "PacketTracer"), 0x99: ("Mensajes", "Chat")}) as desk:
            self.assertEqual([w["title"] for w in host.windows("pc0")], ["PC0"])
            self.assertEqual([a[2] for a in desk.ran if a[:2] == ("xprop", "-id")], [hex(0x50)])      # solo miró esa
            self.assertEqual(len(host.windows()), 2)

    def test_al_retomar_a_mitad_se_sabe_en_que_aparato_se_estaba(self):
        run, _ = fake_run('pc "Cisco Packet Tracer"\npc_obre "R1" "CLI"\npc_ip "PC0" "10.0.0.2" "255.0.0.0"\ntext "x"', {"a": []}, {})
        run.ctx_part = run.ctx_all = ""
        run.replay_until(2)
        self.assertEqual(run.cur, "pc:R1")
        run.replay_until(3)
        self.assertEqual(run.cur, "pc:PC0")

    def test_dos_ventanas_con_el_mismo_nombre_se_dicen(self):
        import host
        with FakeDesk({0x49: ("PC0", "PacketTracer"), 0x4a: ("PC0", "PacketTracer")}, active=0x49) as desk:
            with self.assertRaisesRegex(vm.VMError, "2 ventanas"):
                desk.window("PC0")

    def test_perder_el_foco_para_la_practica_y_lo_dice(self):
        with FakeDesk({0x49: ("Router0", "PacketTracer"), 0x99: ("Mensajes", "Chat")}, active=0x49) as desk:
            w = desk.window("Router0")
            desk.steal_at = 3
            with self.assertRaises(core.NoRetry) as cm:
                w.type("show version")
            self.assertIn("no toques el ratón", str(cm.exception).lower())

    def test_con_la_pantalla_compartida_ninguna_imagen_va_a_la_ia(self):
        import host

        class Sesion:
            stops = 0

            def stop(self):
                Sesion.stops += 1
        old = host.Session, host._session
        host.Session, host._session = Sesion, None
        try:
            self.assertFalse(ai.NO_IMAGES.is_set())
            host.session()
            self.assertTrue(ai.NO_IMAGES.is_set())
            msgs = [{"role": "user", "content": "qué se ve"}]
            self.assertEqual(ai._with_image({}, "m", msgs, b"imagen"), msgs)      # solo el texto
            inp, _ = ai._decide_body({"q": {"ask": "¿?", "yes": "s", "no": "n"}}, "texto", b"imagen", (), "low")
            self.assertEqual([b["type"] for b in inp], ["text"])
            host.stop()
            self.assertFalse(ai.NO_IMAGES.is_set())
            inp, _ = ai._decide_body({"q": {"ask": "¿?", "yes": "s", "no": "n"}}, "texto", b"imagen", (), "low")
            self.assertEqual([b["type"] for b in inp], ["text", "image"])      # fuera de Packet Tracer, como siempre
            host.Session = lambda: (_ for _ in ()).throw(host.Unavailable("sin permiso"))      # y si no hay sesión, no se queda cerrado
            with self.assertRaises(host.Unavailable):
                host.session()
            self.assertFalse(ai.NO_IMAGES.is_set())
        finally:
            host.Session, host._session = old
            ai.NO_IMAGES.clear()


class AbrirPacketTracer(unittest.TestCase):
    """HR-17: si no hay ninguna ventana de Packet Tracer, la app lo abre ella (y solo a él). Nunca se lanza nada de verdad:
    `subprocess.Popen` es un registro, los ejecutables son archivos de mentira de la carpeta temporal y las ventanas las da
    una lista."""

    def setUp(self):
        import host
        self.host = host
        self.dir = os.path.join(testkit.TMP, f"pt-{self.id().split('.')[-1]}")
        os.makedirs(self.dir, exist_ok=True)
        self.popen, self.eventos, self.vistazos = [], [], 0
        self.ventanas_desde = None      # a partir de qué vistazo hay ventana (None: nunca)
        self.PATH = {"wmctrl": "/usr/bin/wmctrl"}      # lo que «encuentra» shutil.which
        parches = [mock.patch.object(host, "launch_pt", _LANZAR_DE_VERDAD),
                   mock.patch.object(host.subprocess, "Popen", self.lanzar), mock.patch.object(host, "windows", self.windows),
                   mock.patch.object(host.shutil, "which", lambda name, *a, **k: self.PATH.get(name)),
                   mock.patch.object(host, "PT_PATHS", ()),
                   mock.patch.object(host, "Window", self.Window)]
        for p in parches:
            p.start()
            self.addCleanup(p.stop)

    def lanzar(self, *args, **kw):
        self.popen.append((args, kw))
        self.eventos.append("popen")
        return mock.Mock()

    def windows(self, only=None):
        self.vistazos += 1
        if self.ventanas_desde is not None and self.vistazos >= self.ventanas_desde:
            return [{"id": 1, "title": "Cisco Packet Tracer"}]
        return []

    def Window(self, title):
        self.eventos.append(f"Window:{title}")
        return type("W", (), {"title": title})()

    def exe(self, nombre="packettracer", modo=0o755):
        """Un ejecutable de mentira (un archivo vacío con permisos) y su ruta."""
        ruta = os.path.join(self.dir, nombre)
        with open(ruta, "w"):
            pass
        os.chmod(ruta, modo)
        return ruta

    def correr(self, title="Cisco Packet Tracer", permiso=True):
        run, _ = fake_run('pc "Cisco Packet Tracer"', {"a": []}, {})
        run._pc_ok = permiso
        run.sleeps = []
        run.sleep = lambda secs: (run.sleeps.append(secs), self.eventos.append("sleep"))[0]
        run.ask = lambda kind, text, **extra: (run.asked.append(kind), run.cards.setdefault("texts", []).append(text),
                                              self.eventos.append("ask"))[0]
        run.wait_student = lambda msg, check=None, extra=None: (run.asked.append("espera"), self.eventos.append("espera"))[0]
        return run

    # ------------------------------------------------------------ lo que hace bien

    def test_si_no_esta_abierto_se_lanza_su_ejecutable_y_sigue_cuando_sale_la_ventana(self):
        host = self.host
        for variante in ("path", "conocida-1", "conocida-2", "conocida-3"):
            self.setUp()
            ruta = self.exe(variante)
            if variante == "path":
                self.PATH["packettracer"] = ruta
            else:
                falsas = [os.path.join(self.dir, f"no-{variante}-{k}") for k in range(3)]
                host.PT_PATHS = tuple(falsas[:int(variante[-1]) - 1]) + (ruta,)
            self.ventanas_desde = 4      # el tercer vistazo del bucle (el primero, antes de lanzar, es el de «¿hay alguna?»)
            run = self.correr()
            w = run.open_pc("Cisco Packet Tracer")
            self.assertEqual(self.popen, [(([ruta],), {"start_new_session": True, "stdin": host.subprocess.DEVNULL,
                                                        "stdout": host.subprocess.DEVNULL, "stderr": host.subprocess.DEVNULL})], variante)
            self.assertEqual(run.sleeps, [1.0, 1.0], variante)      # miró cada segundo hasta verla
            self.assertEqual(self.eventos, ["popen", "sleep", "sleep", "ask", "Window:Cisco Packet Tracer"], variante)
            self.assertEqual(run.asked, ["manual"], variante)      # una sola tarjeta (el permiso ya estaba dado)
            card = run.cards["texts"][0]
            self.assertIn("He abierto Packet Tracer", card)
            self.assertIn("iniciar sesión", card)
            self.assertIn("«Hecho, continuar»", card)
            self.assertEqual(w.title, "Cisco Packet Tracer")

    def test_el_permiso_va_antes_de_abrir_nada(self):
        ruta = self.exe()
        self.PATH["packettracer"] = ruta
        self.ventanas_desde = 2
        run = self.correr(permiso=False)
        run.open_pc("Cisco Packet Tracer")
        self.assertEqual(self.eventos[:3], ["ask", "popen", "ask"])      # permiso, Packet Tracer, la tarjeta de «he abierto»
        self.assertEqual(run.asked, ["manual", "manual"])
        self.assertIn("lo abre ella", run.cards["texts"][0])      # y el permiso dice que lo abrirá
        self.assertIn("ESTE ordenador", run.cards["texts"][0])

    def test_si_la_ventana_no_sale_en_el_plazo_falla_en_llano(self):
        ruta = self.exe()
        self.PATH["packettracer"] = ruta
        for desde, sale in ((None, False), (92, False), (91, True)):      # 1 de «¿hay alguna?» + 90 vistazos al esperar
            self.vistazos, self.eventos, self.popen = 0, [], []
            self.ventanas_desde = desde
            run = self.correr()
            if sale:
                run.open_pc("Cisco Packet Tracer")
                self.assertEqual(len(run.sleeps), 89, desde)
                continue
            with self.assertRaises(engine.NoRetry) as cm:
                run.open_pc("Cisco Packet Tracer")
            self.assertEqual((len(run.sleeps), run.asked, len(self.popen)), (90, [], 1), desde)      # ni la tarjeta de «he abierto»
            msg = str(cm.exception)
            self.assertIn("90 segundos", msg)
            self.assertIn("Ábrelo tú", msg)
            self.assertNotIn("Traceback", msg)
            self.assertNotIn(ruta, msg)
            self.assertNotIn("/", msg)

    def test_si_no_esta_instalado_se_dice_y_no_se_lanza_nada(self):
        host = self.host
        casos = {"nada": lambda: None,
                 "sin permiso de ejecutar": lambda: setattr(host, "PT_PATHS", (self.exe("a", 0o644),)),
                 "es una carpeta": lambda: (os.makedirs(os.path.join(self.dir, "b"), exist_ok=True),
                                            setattr(host, "PT_PATHS", (os.path.join(self.dir, "b"),))),
                 "el PATH apunta a algo que no existe": lambda: self.PATH.update(packettracer=os.path.join(self.dir, "fantasma"))}
        for nombre, prepara in casos.items():
            self.setUp()
            prepara()
            run = self.correr()
            with self.assertRaises(engine.NoRetry) as cm:
                run.open_pc("Cisco Packet Tracer")
            msg = str(cm.exception)
            self.assertIn("no está instalado en este ordenador", msg, nombre)
            self.assertIn("Ábrelo tú", msg, nombre)
            self.assertEqual((self.popen, run.sleeps, run.asked), ([], [], []), nombre)

    def test_con_una_ventana_ya_abierta_no_se_lanza_nada(self):
        ruta = self.exe()
        self.PATH["packettracer"] = ruta
        for ventanas in ([{"id": 1, "title": "Cisco Packet Tracer - red.pkt"}], [{"id": 1, "title": "Router0"}],
                         [{"id": 1, "title": "R1"}, {"id": 2, "title": "R2"}]):      # cualquier ventana de Packet Tracer vale
            self.vistazos, self.eventos = 0, []
            with mock.patch.object(self.host, "windows", lambda only=None, v=ventanas: v):
                run = self.correr()
                run.open_pc("Cisco Packet Tracer")
            self.assertEqual((self.popen, run.sleeps, run.asked), ([], [], []), ventanas)
            self.assertEqual(self.eventos, ["Window:Cisco Packet Tracer"])

    def test_nada_del_guion_llega_a_la_orden(self):
        host = self.host
        ruta = self.exe()
        self.PATH["packettracer"] = ruta
        for title in ("Router0; reboot", "$(touch /tmp/x)", "R1 --no-sandbox -e /bin/sh", "`id`", "../../bin/sh", "x\nrm -rf ~"):
            self.setUp()
            self.PATH["packettracer"] = ruta
            self.ventanas_desde = 2
            self.correr().open_pc(title)
            (args, kw), = self.popen
            self.assertEqual(args, ([ruta],), title)      # la lista de la orden es solo el ejecutable
            self.assertNotIn("shell", kw, title)
            self.assertNotIn("env", kw)
            self.assertNotIn("cwd", kw)
            self.assertEqual(kw, {"start_new_session": True, "stdin": host.subprocess.DEVNULL, "stdout": host.subprocess.DEVNULL,
                                  "stderr": host.subprocess.DEVNULL}, title)

    def test_solo_se_lanza_una_vez_por_practica_y_sin_wmctrl_no_se_lanza(self):
        ruta = self.exe()
        self.PATH["packettracer"] = ruta
        self.ventanas_desde = 2
        run = self.correr()
        run.open_pc("Cisco Packet Tracer")
        self.vistazos, self.ventanas_desde = 0, None      # lo cierra el alumno a mitad: no se vuelve a lanzar
        run.open_pc("Cisco Packet Tracer")      # (sigue como siempre: lo pide al alumno)
        self.assertEqual(len(self.popen), 1)
        self.setUp()
        self.PATH.pop("wmctrl")      # sin la herramienta de ventanas «no hay ninguna» sería mentira: no se abre nada
        self.PATH["packettracer"] = ruta
        self.correr().open_pc("Cisco Packet Tracer")
        self.assertEqual(self.popen, [])

    def test_si_el_sistema_no_lo_deja_arrancar_se_dice_en_llano(self):
        ruta = self.exe()
        self.PATH["packettracer"] = ruta

        def mal(*a, **k):
            raise PermissionError(13, "Permission denied")
        with mock.patch.object(self.host.subprocess, "Popen", mal):
            run = self.correr()
            with self.assertRaises(engine.NoRetry) as cm:
                run.open_pc("Cisco Packet Tracer")
        self.assertIn("No he podido abrir Packet Tracer", str(cm.exception))
        self.assertNotIn("Permission", str(cm.exception))
        self.assertEqual(run.asked, [])

    def test_la_cabecera_dice_la_verdad(self):
        self.assertNotIn("No abre programas", self.host.__doc__)
        self.assertIn("launch_pt", self.host.__doc__)


class MundoPT:
    """Packet Tracer de mentira: la ventana principal con rótulos bajo sus iconos y las ventanas de aparato con sus
    pestañas. Las imágenes se dibujan con PIL (recuadros) y lo que «lee» el lector lo da el mundo, con los errores
    de lectura que se le pidan (`reads`: «R1» se lee «RI»). Apunta todos los clics y teclas."""

    MAIN = "Cisco Packet Tracer - red.pkt"
    TABS = {"router": [("Physical", 21, 70), ("Config", 86, 127), ("CLI", 140, 175), ("Attributes", 185, 245)],
            "pc": [("Physical", 21, 70), ("Config", 86, 127), ("Desktop", 140, 200), ("Programming", 209, 290),
                   ("Attributes", 306, 366)]}

    def __init__(self, devices, reads=None, delay=0, wrong=()):
        self.devices = devices      # {nombre: (x, y, tipo)}: dónde está su rótulo en la principal
        self.reads, self.delay, self.wrong = reads or {}, delay, set(wrong)
        self.state, self.pending = {}, {}
        self.clicks, self.keys, self.texts, self.focus = [], [], {}, None
        self.wins = {}

    def titles(self):
        return [{"id": 1, "title": self.MAIN}] + [{"id": 2 + n, "title": t} for n, t in enumerate(self.state)
                                                  if self.pending.get(t, 0) <= 0]

    @staticmethod
    def icon(x, y):
        """El icono que hay encima del rótulo (que está en (x, y), de 60 de ancho)."""
        return (x + 10, y - 56, x + 50, y - 16)

    def vms_title(self, cur):
        return self.MAIN if cur[3:].startswith("Cisco Packet Tracer") else cur[3:]

    def windows(self, only=None):
        for t in self.pending:
            self.pending[t] -= 1
        return self.titles()

    def window(self, title):
        w = host_pick(title, self.titles())
        if not w:
            raise vm.VMError(f"No encuentro en este ordenador la ventana «{title}» de Packet Tracer.")
        return self.wins.setdefault(w["title"], VentanaPT(self, w["title"]))

    def draw(self, size, items, frame=None, body=None, icons=()):
        img = Image.new("RGB", size, "white")
        d = ImageDraw.Draw(img)
        for icon in icons:
            d.rectangle(icon, fill="#3070b0")
            d.line((icon[0] + 20, icon[1] - 30, icon[0] + 20, icon[1]), fill="#3070b0", width=2)      # un cable que sale de él
        if body:
            d.rectangle(body, fill="black")
        if frame:
            d.rectangle(frame, outline="black")
        buf = io.BytesIO()
        img.save(buf, "PNG")
        self.texts[buf.getvalue()] = items
        return buf.getvalue()

    def render(self, title):
        def it(text, x, y, w=60, h=16):
            return {"text": text, "x": x, "y": y, "w": w, "h": h, "score": 0.95}
        if title == self.MAIN:
            return self.draw((1280, 900), [it(self.reads.get(n, n), x, y) for n, (x, y, _k) in self.devices.items()]
                             + [it("File", 10, 5), it("Logical", 1100, 40)],
                             icons=[self.icon(x, y) for x, y, _k in self.devices.values()])
        st, kind = self.state[title], self.devices[title][2]
        items = [it(self.reads.get(t, t), (a + b) / 2 - 20, 55) for t, a, b in self.TABS[kind]] + [it(title, 460, 10)]
        if st["tab"] == "CLI":
            items += [it("IOS Command Line Interface", 380, 86, 200)]
            items += [it(t, 30, 120 + 16 * n, 400) for n, t in enumerate(st["lines"][-30:])]
            return self.draw((940, 760), items, frame=(24, 110, 914, 700))
        if st["tab"] == "Desktop" and not st["util"]:
            items += [it("Command", 300, 200), it("Prompt", 300, 216), it("IP", 100, 200), it("Configuration", 100, 216)]
        elif st["tab"] == "Desktop" and st["util"] == "Command Prompt":
            items += [it("Cisco Packet Tracer PC Command Line 1.0", 30, 100, 300)]
            items += [it(t, 30, 120 + 16 * n, 400) for n, t in enumerate(st["lines"][-30:])]
            return self.draw((940, 760), items, body=(24, 88, 914, 700))
        return self.draw((940, 760), items)

    def click(self, title, x, y):
        self.clicks.append((title, x, y))
        if title == self.MAIN:
            for n, (lx, ly, kind) in self.devices.items():
                ix0, iy0, ix1, iy1 = self.icon(lx, ly)
                if ix0 <= x <= ix1 and iy0 <= y <= iy1 and n not in self.wrong:
                    self.state.setdefault(n, {"tab": "Config", "util": None, "lines": []})
                    self.pending.setdefault(n, self.delay)
            return
        st, kind = self.state[title], self.devices[title][2]
        if y < 100:
            st["tab"] = next((t for t, a, b in self.TABS[kind] if a <= x <= b), st["tab"])
        elif st["tab"] == "Desktop" and not st["util"] and 280 < x < 380 and 150 < y < 200:
            st["util"], st["lines"] = "Command Prompt", ["C:\\>"]
        elif (24 < x < 914 and 110 < y < 700):
            self.focus = title

    def run(self, title, cmd, out=()):
        """Lo que hace la consola de verdad: la orden queda escrita y salen sus renglones."""
        st = self.state[title]
        st["lines"] += [f"C:\\>{cmd}", *out, "C:\\>"] if st["util"] else [f"Router#{cmd}", *out, "Router#"]


def host_pick(title, wins):
    import host
    return host.pick(title, wins)


class VentanaPT:
    """La ventana de mentira que da `MundoPT`: como `host.Window`, pero sin escritorio."""
    host, windows, layout, last_input, kind = True, False, "es", 0.0, "cisco"

    def __init__(self, world, title):
        self.world, self.title, self.name = world, title, "este ordenador · " + title

    def size(self):
        return (1280, 900) if self.title == self.world.MAIN else (940, 760)

    def screenshot(self):
        return self.world.render(self.title)

    def click(self, x, y, button=1, double=False):
        w, h = self.size()
        assert 0 <= x < w and 0 <= y < h, f"clic fuera de la ventana «{self.title}»: {(x, y)}"      # nunca fuera de ella
        self.world.click(self.title, x, y)

    def key(self, combo):
        self.world.keys.append((self.title, combo))

    def enter(self):
        self.world.keys.append((self.title, "Return"))

    def type(self, text, slow=False):
        self.world.keys.append((self.title, text))
        return []

    release_keys = lambda self: None  # noqa: E731
    close = release_keys


@contextlib.contextmanager
def mundo(world, line, ask=None):
    """Un ejecutor con un paso, delante de un Packet Tracer de mentira."""
    import host
    run, _ = fake_run(line, {"a": []}, {})
    run._pc_flag = True
    run.vms.clear()
    run.cur = "pc:" + world.MAIN
    run.after_input = lambda box=None, limit=4.0: world.render(world.vms_title(run.cur))
    run.ask = lambda kind, text, **extra: run.asked.append((kind, text))
    old = host.windows, host.Window, host.stop, ocr.read, ocr.read_union

    def read(png, zone=None, scale=None):
        return [i for i in world.texts.get(png, []) if not zone or (zone[0] <= i["x"] + i["w"] / 2 <= zone[2] and zone[1] <= i["y"] + i["h"] / 2 <= zone[3])]
    host.windows, host.Window, host.stop = world.windows, world.window, lambda: None
    ocr.read = ocr.read_union = read
    try:
        yield run
    finally:
        host.windows, host.Window, host.stop, ocr.read, ocr.read_union = old


RED = {"R1": (300, 300, "router"), "PC0": (600, 300, "pc"), "PC-F": (900, 300, "pc")}


def hace(world, line, setup=None):
    """Ejecuta el paso `line` delante de ese mundo: (el ejecutor, lo que ha fallado o None)."""
    with mundo(world, line) as run:
        if setup:
            setup(run)
        try:
            getattr(run, "do_" + line.split()[0])([x for x in run.steps[0]["a"]], run.steps[0])
            return run, None
        except vm.VMError as e:
            return run, e


class PasosDePacketTracer(unittest.TestCase):
    """`pc_obre` y `pc_ip`: abrir la ventana de un aparato, su pestaña y su utilidad, y dejar el teclado dentro."""

    def test_abre_el_router_aunque_el_lector_lea_RI_y_CLT(self):
        w = MundoPT(RED, reads={"R1": "RI", "CLI": "CLT"})
        run, err = hace(w, 'pc_obre "R1" "CLI"')
        self.assertIsNone(err)
        self.assertEqual(run.cur, "pc:R1")
        self.assertEqual(w.state["R1"]["tab"], "CLI")
        self.assertEqual(w.focus, "R1")                              # el clic final cayó dentro de la zona de texto
        self.assertEqual(run.ts()["box"][:2], (27, 112))            # y la zona queda dicha para quien teclee
        self.assertEqual(run.os_kind(), "cisco")
        main = [c for c in w.clicks if c[0] == w.MAIN]
        self.assertEqual(len(main), 1)                               # un solo clic en el icono, sobre su rótulo
        self.assertEqual(main[0][1:], (330, 264))                    # justo en el centro del icono, no en el rótulo
        self.assertEqual(w.keys, [(w.MAIN, "Escape")])               # y a la principal solo se le manda Esc

    def test_si_la_ventana_ya_esta_abierta_no_se_toca_la_principal(self):
        w = MundoPT(RED)
        w.state["R1"] = {"tab": "CLI", "util": None, "lines": []}
        run, err = hace(w, 'pc_obre "R1" "CLI"')
        self.assertIsNone(err)
        self.assertEqual({c[0] for c in w.clicks}, {"R1"})
        self.assertEqual(w.keys, [])

    def test_pc_command_prompt_es_una_consola_de_windows(self):
        w = MundoPT(RED, reads={"PC0": "PCO"})
        run, err = hace(w, 'pc_obre "PC0" "Desktop" "Command Prompt"')
        self.assertIsNone(err)
        self.assertEqual((w.state["PC0"]["tab"], w.state["PC0"]["util"], w.focus), ("Desktop", "Command Prompt", "PC0"))
        self.assertEqual(run.os_kind(), "windows")
        run, err = hace(w, 'pc_obre "PC0" "Desktop" "Command Prompt"')      # otra vez: ya estaba, no se vuelve a pulsar
        self.assertIsNone(err)
        self.assertEqual(sum(1 for c in w.clicks if c[0] == "PC0" and c[2] > 150 and c[2] < 200), 1)

    def test_nombre_con_guion_y_lectura_con_punto(self):
        w = MundoPT(RED, reads={"PC-F": "PC.F"})
        run, err = hace(w, 'pc_obre "PC-F" "Config"')
        self.assertIsNone(err)
        self.assertEqual(w.state["PC-F"]["tab"], "Config")
        self.assertIsNone(w.focus)                                   # sin consola no se hace clic dentro

    def test_la_pestana_que_no_se_lee_se_busca_entre_sus_vecinas(self):
        w = MundoPT(RED, reads={"CLI": "ΔΔ"})                        # el lector no da nada parecido a «CLI»
        run, err = hace(w, 'pc_obre "R1" "CLI"')
        self.assertIsNone(err)
        self.assertEqual(w.state["R1"]["tab"], "CLI")
        w2 = MundoPT(RED, reads={"CLI": "ΔΔ", "Config": "ΔΔ", "Physical": "ΔΔ"})       # sin vecinas a un lado no se adivina
        run, err = hace(w2, 'pc_obre "R1" "CLI"')
        self.assertIn("No consigo abrir la pestaña «CLI»", str(err))

    def test_un_aparato_que_no_esta_se_dice_con_los_nombres_que_si(self):
        w = MundoPT(RED)
        run, err = hace(w, 'pc_obre "R9" "CLI"')
        self.assertIsInstance(err, core.NoRetry)
        self.assertIn("«R9»", str(err))
        self.assertIn("R1", str(err))
        self.assertEqual(w.clicks, [])

    def test_un_clic_que_no_abre_nada_no_se_repite_en_el_mismo_sitio(self):
        w = MundoPT(RED, wrong={"R1"})                               # el clic no abre nada (p. ej. otra herramienta elegida)
        run, err = hace(w, 'pc_obre "R1" "CLI"')
        self.assertIn("no se ha abierto", str(err))
        self.assertEqual(len(w.clicks), 1)                           # el segundo intento no encontró otro sitio donde pulsar

    def test_si_la_ventana_tarda_en_salir_se_espera_y_no_se_vuelve_a_pulsar(self):
        w = MundoPT(RED, delay=6)
        run, err = hace(w, 'pc_obre "R1" "CLI"')
        self.assertIsNone(err)
        self.assertEqual(len([c for c in w.clicks if c[0] == w.MAIN]), 1)

    def test_packet_tracer_cerrado_se_pregunta_y_se_para(self):
        w = MundoPT(RED)
        w.titles = lambda: []                                        # no hay ninguna ventana de Packet Tracer
        # (la app ya lo abrió una vez en esta práctica y el alumno lo ha cerrado: no se vuelve a abrir, se espera)
        # (con «ask»: con «auto» o «ia» no hay tarjeta, `test_sin_alumno_la_ventana_que_falta_se_espera_acotado…`)
        run, err = hace(w, 'pc_obre "R1" "CLI"', lambda run: (setattr(run, "_pt_launched", True), setattr(run, "onfail", "ask")))
        self.assertIsInstance(err, core.NoRetry)
        self.assertEqual(run.asked, ["espera"] * 3)      # espera sola a ver la ventana (ni una tarjeta de «pulsa Continuar»)
        self.assertIn("Haz tú este apartado", str(err))

    def test_dos_ventanas_iguales_y_pasos_mal_escritos(self):
        w = MundoPT(RED)
        w.state["R1"] = {"tab": "CLI", "util": None, "lines": []}
        w.titles = lambda: [{"id": 1, "title": w.MAIN}, {"id": 2, "title": "R1"}, {"id": 3, "title": "R1"}]
        run, err = hace(w, 'pc_obre "R1" "CLI"', lambda run: setattr(run, "onfail", "ask"))
        self.assertIn("2 ventanas", str(err))
        run, err = hace(MundoPT(RED), 'pc_obre "R1" "Consola"')
        self.assertIn("No conozco la pestaña", str(err))
        run, err = hace(MundoPT(RED), 'pc_obre "R1" "CLI" "Command Prompt"')
        self.assertIn("solo se abre en la pestaña Desktop", str(err))

    def test_router_recien_encendido_pide_un_intro(self):
        w = MundoPT(RED)
        w.state["R1"] = {"tab": "CLI", "util": None, "lines": ["Self decompressing the image", "Press RETURN to get started!"]}
        run, err = hace(w, 'pc_obre "R1" "CLI"')
        self.assertIsNone(err)
        self.assertEqual(w.keys, [("R1", "Return")])
        w.keys.clear()
        w.state["R1"]["lines"] = ["Router#"]
        hace(w, 'pc_obre "R1" "CLI"')
        self.assertEqual(w.keys, [])                                  # con el indicador delante no se pulsa nada

    def test_pc_elige_la_ventana_sin_tocar_nada(self):
        # El paso `pc` solo dice a qué ventana van los pasos siguientes: la busca, olvida el último punto y no pulsa nada.
        w = MundoPT(RED)
        w.state["R1"] = {"tab": "CLI", "util": None, "lines": ["Router#"]}
        for title, want in (("Cisco Packet Tracer", w.MAIN), ("R1", "R1")):
            run, err = hace(w, f'pc "{title}"', lambda run: setattr(run, "last_point", (5, 5)))
            self.assertIsNone(err)
            self.assertEqual(run.cur, "pc:" + title)
            self.assertEqual(run.vms[run.cur].title, want)
            self.assertIsNone(run.last_point)
        self.assertEqual((w.clicks, w.keys), ([], []))

    def test_pc_sin_ventana_espera_sola_y_lo_deja_al_alumno(self):
        w = MundoPT(RED)
        w.titles = lambda: []                                        # Packet Tracer cerrado
        msgs = []

        def espera(run):
            run._pt_launched = True      # (ya lo abrió la app y el alumno lo ha cerrado: no se vuelve a abrir, se espera)
            run.onfail = "ask"      # (con «auto» o «ia», sin tarjeta)
            run.wait_student = lambda msg, check=None, extra=None: (msgs.append(msg), run.asked.append("espera"))[0]
        run, err = hace(w, 'pc "Cisco Packet Tracer"', espera)
        self.assertIsInstance(err, core.NoRetry)
        self.assertIn("Haz tú este apartado", str(err))
        self.assertEqual(run.asked, ["espera"] * 3)                  # sin tarjetas de «pulsa Continuar»
        self.assertIn("Packet Tracer no está abierto", msgs[0])
        self.assertNotIn(run.cur, run.vms)
        self.assertEqual((w.clicks, w.keys), ([], []))

    def test_pc_con_dos_ventanas_iguales_no_dice_que_no_esta_abierto(self):
        # Dos prácticas abiertas a la vez: Packet Tracer SÍ está abierto; hay que decir que sobra una, no que falta.
        w = MundoPT(RED)
        w.titles = lambda: [{"id": 1, "title": w.MAIN}, {"id": 2, "title": "Cisco Packet Tracer - otra.pkt"}]
        msgs = []

        def espera(run):
            run.onfail = "ask"      # (con «auto» o «ia», sin tarjeta)
            run.wait_student = lambda msg, check=None, extra=None: (msgs.append(msg), run.asked.append("espera"))[0]
        run, err = hace(w, 'pc "Cisco Packet Tracer"', espera)
        self.assertIsInstance(err, core.NoRetry)
        self.assertTrue(msgs and all("no está abierto" not in m and "Ábrel" not in m for m in msgs), msgs)
        self.assertIn("cierra las que sobren", msgs[0])
        self.assertEqual((w.clicks, w.keys), ([], []))

    def test_pc_ip_pone_la_ip_y_la_comprueba(self):
        w = MundoPT(RED)
        sent = []

        def orden(run):
            def do(a, st):
                sent.append(a[0])
                out = ()
                if a[0] == "ipconfig":
                    out = ("FastEthernet0 Connection:(default port)", "IPv4 Address......: 192.168.1.2",
                           "Subnet Mask........: 255.255.255.0", "Default Gateway.....: 192.168.1.1")
                w.run("PC0", a[0], out)
                run.last_out = {"cmd": a[0], "text": "\n".join(out)}
            run.do_executa = do
        run, err = hace(w, 'pc_ip "PC0" "192.168.1.2" "255.255.255.0" "192.168.1.1"', orden)
        self.assertIsNone(err)
        self.assertEqual(sent, ["ipconfig 192.168.1.2 255.255.255.0 192.168.1.1", "ipconfig"])
        self.assertEqual(w.state["PC0"]["util"], "Command Prompt")

    def test_pc_ip_dice_si_el_pc_no_ha_quedado_con_esa_ip(self):
        w = MundoPT(RED)

        def orden(run):
            def do(a, st):
                w.run("PC0", a[0], ("Invalid Command.",) if a[0] != "ipconfig" else ("IPv4 Address......: 0.0.0.0",))
                run.last_out = None                                   # obliga a leer la pantalla: queda escrita la orden de la IP
            run.do_executa = do
        run, err = hace(w, 'pc_ip "PC0" "192.168.1.2" "255.255.255.0"', orden)
        self.assertIn("no ha quedado con 192.168.1.2, 255.255.255.0", str(err))

    def test_pc_ip_con_numeros_imposibles_ni_empieza(self):
        w = MundoPT(RED)
        for line, bad in (('pc_ip "PC0" "192.168.1.300" "255.255.255.0"', "192.168.1.300"),
                          ('pc_ip "PC0" "192.168.1.2" "255.0.255.0"', "255.0.255.0")):
            run, err = hace(w, line)
            self.assertIsInstance(err, core.NoRetry)
            self.assertIn(bad, str(err))
        self.assertEqual(w.clicks, [])                                # no se ha tocado nada
        run, err = hace(w, 'pc_ip "PC0" "192.168.1.2" "255.255.255.0" "192.168.2.1"', lambda r: setattr(r, "do_executa", lambda a, st: (_ for _ in ()).throw(core.NoRetry("para"))))
        self.assertTrue(any("no está en la misma red" in n["msg"] for n in run.notes))


class FigurasDeLaConsola(unittest.TestCase):
    """Las funciones que miran la ventana: la zona de texto, los rótulos en dos renglones y las pestañas."""

    def test_zona_de_texto_de_la_cli_y_del_command_prompt(self):
        w = MundoPT(RED)
        w.state["R1"] = {"tab": "CLI", "util": None, "lines": []}
        self.assertEqual(steps_pc.console_box(w.render("R1")), (27, 112, 914, 699))
        w.state["PC0"] = {"tab": "Desktop", "util": "Command Prompt", "lines": []}
        # (el fondo negro empieza en y=88: antes se recortaba a ciegas el 12 % de arriba y la zona empezaba 3 px tarde)
        self.assertEqual(steps_pc.console_box(w.render("PC0")), (27, 90, 914, 699))
        w.state["PC-F"] = {"tab": "Config", "util": None, "lines": []}
        self.assertIsNone(steps_pc.console_box(w.render("PC-F")))      # sin consola no se inventa una zona

    def _ventana(self, size, caja, grosor, barra=None):
        """Una ventana de aparato dibujada a mano: fondo blanco, el recuadro de la consola y, si se pide, una barra de título."""
        img = Image.new("RGB", size, "white")
        d = ImageDraw.Draw(img)
        if barra:
            d.rectangle(barra, fill="#333333")
        d.rectangle(caja, outline="black", width=grosor)
        buf = io.BytesIO()
        img.save(buf, "PNG")
        return buf.getvalue()

    def test_recuadro_pegado_a_las_pestanas_como_en_packet_tracer_9(self):
        """Visto de verdad con Packet Tracer 9.0.1: la ventana del router mide 940x760 y el recuadro de la CLI empieza en
        y=71 (menos del 12 % de la altura, que era lo que se saltaba por arriba): no se encontraba la consola."""
        self.assertEqual(steps_pc.console_box(self._ventana((940, 760), (24, 71, 915, 663), 2)), (27, 73, 915, 662))
        self.assertEqual(steps_pc.console_box(self._ventana((940, 760), (24, 71, 915, 663), 1)), (27, 73, 915, 662))
        # con otra medida de ventana y el recuadro aún más arriba
        self.assertEqual(steps_pc.console_box(self._ventana((800, 600), (20, 40, 780, 520), 1)), (23, 42, 780, 519))

    def test_recuadro_bajo_una_barra_de_titulo_oscura(self):
        """Si la captura trae la barra de título (oscura y de lado a lado), el recuadro es el de debajo, no la barra."""
        png = self._ventana((940, 790), (24, 101, 915, 693), 2, barra=(0, 0, 940, 28))
        self.assertEqual(steps_pc.console_box(png), (27, 103, 915, 692))

    def test_un_recuadro_bajito_no_es_la_consola(self):
        """Una caja de texto de un renglón (menos de la cuarta parte de la ventana) no se toma por la consola."""
        self.assertIsNone(steps_pc.console_box(self._ventana((940, 760), (24, 300, 915, 340), 1)))

    def test_la_barra_de_titulo_oscura_no_se_toma_por_la_consola(self):
        img = Image.new("RGB", (700, 700), "white")
        ImageDraw.Draw(img).rectangle((0, 8, 700, 36), fill="#333333")      # la barra de título
        buf = io.BytesIO()
        img.save(buf, "PNG")
        self.assertIsNone(steps_pc.console_box(buf.getvalue()))

    def test_rotulos_de_dos_renglones(self):
        it = lambda t, x, y: {"text": t, "x": x, "y": y, "w": 60, "h": 16, "score": 0.9}  # noqa: E731
        self.assertEqual(steps_pc.label([it("CommandPrompt", 100, 200)], "Command Prompt")["text"], "CommandPrompt")
        two = [it("Command", 100, 200), it("Prompt", 100, 218), it("Prompt", 400, 500)]
        self.assertEqual(steps_pc.label(two, "Command Prompt")["y"], 208)                 # el primer renglón (su centro)
        self.assertAlmostEqual(steps_pc.label([it("Prompt", 100, 218)], "Command Prompt")["y"], 226 - 1.3 * 16)      # solo el segundo: se sube
        self.assertIsNone(steps_pc.label([it("Web", 100, 200)], "Command Prompt"))

    def test_el_icono_se_busca_por_sus_pixeles(self):
        w = MundoPT({"R1": (300, 300, "router")})
        png = w.render(w.MAIN)
        hit = {"x": 330.0, "y": 308.0, "top": 300.0, "left": 300.0, "right": 360.0, "bottom": 316.0, "h": 16}
        self.assertEqual(steps_pc.icon_point(png, hit), (330.0, 264.0))      # el cable que sale del icono no lo descentra
        import gui
        blank = Image.new("RGB", (400, 400), "white")
        buf = io.BytesIO()
        blank.save(buf, "PNG")
        self.assertEqual(steps_pc.icon_point(buf.getvalue(), hit), gui.near(hit, "sobre"))      # sin icono, lo de siempre

    def test_el_indicador_esperado_decide_con_la_letra_fina(self):
        """Lecturas REALES de la consola de Packet Tracer (mal leído el último signo) frente al indicador que toca."""
        for read, want in (("Router", "Router#"), ("Routert", "Router#"), ("Router4", "Router#"), ("Router#", "Router#"),
                           ("Router(confia)4", "Router(config)#"), ("Router(config)#", "Router(config)#"),
                           ("GAD", "GAD#"), ("RI#", "R1#"), ("Router>", "Router>"), ("Router(config-if", "Router(config-if)#")):
            self.assertTrue(steps_pc.cisco_back(read, want), (read, want))
        for read, want in (("Router>", "Router#"), ("Router#", "Router>"), ("GAD", "Router#"), ("WH8", "GAD#"),
                           ("", "Router#"), ("Router(config)#", "Router#"), ("--More--", "Router#"),
                           ("Would you like to enter the initial configuration dialog? [yes/no]:", "Router>")):
            self.assertFalse(steps_pc.cisco_back(read, want), (read, want))

    def test_nombres_que_se_ven(self):
        it = lambda t, x, y: {"text": t, "x": x, "y": y, "w": 40, "h": 16, "score": 0.9}  # noqa: E731
        items = [it("R1", 10, 10), it("PC0", 50, 10), it("Logical", 1100, 10), it("Router-PT", 10, 40), it("R1", 10, 80)]
        self.assertEqual(steps_pc.names_near(items, (0, 0, 800, 200)), ["R1", "PC0", "Router-PT"])
