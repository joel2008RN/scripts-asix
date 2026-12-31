"""Pruebas del flujo general del motor (`engine.py`): lo que no es de terminal, de ventana, de rescate ni de revisión.
También lo que no puede romper el reparto del motor en archivos, y la puerta única de las pruebas (`tests.py`).

    .venv/bin/python -m unittest tests_engine -v
"""
import testkit  # noqa: F401
import unittest
from unittest import mock
from pathlib import Path

import ai
import core
import dsl
import engine
import review
import vm
from testkit import FakeAI, fake_run, fake_services


class Flujo(unittest.TestCase):
    """Lo que el motor hace por su cuenta: averiguar un dato de una máquina y guardarse los secretos."""

    def test_ip_de(self):
        from tests_steps_term import Consola, ready
        code = 'ip_de IP_META meta "Metasploitable 2"\nexecuta "ping -c 1 $IP_META"'
        old = vm.guest_ip
        try:
            for ip, want, asked, onfail in (("10.0.10.14", "ping -c 1 10.0.10.14", [], "auto"),
                                            # VirtualBox no lo sabe (ni la terminal): con «ask», se pregunta
                                            (None, "ping -c 1 10.0.10.99", ["pregunta"], "ask")):
                vm.guest_ip = lambda name, ip=ip: {"Metasploitable2": ip}.get(name)
                cons, seen = Consola(), []
                with ready(code, cons) as (run, go):
                    run.onfail = onfail
                    run.vms["meta"] = type("V", (), {"name": "Metasploitable2"})()
                    run.ask = lambda kind, text, **extra: seen.append(kind) or "10.0.10.99"
                    self.assertEqual(go(), [])
                self.assertEqual((cons.ran, seen), ([want], asked))
            # (tarea 7) con «auto» o «ia», o en el Asistente: ni pregunta ni orden con la IP vacía; los dos pasos fallan
            vm.guest_ip = lambda name: None
            for onfail, codigo in (("auto", True), ("ia", True), ("auto", False)):
                cons, seen = Consola(), []
                with ready(code, cons) as (run, go):
                    run.onfail, run.hazlo_tu = onfail, codigo
                    run.vms["meta"] = type("V", (), {"name": "Metasploitable2"})()
                    run.ask = lambda kind, text, **extra: seen.append(kind) or "10.0.10.99"
                    errs = [str(e) for e in go()]
                self.assertEqual((cons.ran, seen), ([], []), (onfail, codigo))
                self.assertIn("No he podido saber la IP de Metasploitable 2", errs[0])
                self.assertIn("el paso que la buscaba no ha salido", errs[1])
        finally:
            vm.guest_ip = old

    def test_un_dato_que_lee_la_practica_y_no_sale_no_se_le_pide_al_alumno(self):
        # (REV-UNION 6, tarea 7) `llegeix` no encuentra el dato: con «auto» o «ia», y en el Asistente, lo que lo usa falla
        # también, sin la tarjeta «Hace falta el dato»; con «ask», como antes: se pregunta. Un dato que ningún paso busca
        # (de la persona) se sigue preguntando.
        from tests_steps_term import Consola, ready
        code = 'executa "echo hola"\nllegeix "IPX" "ip"\nexecuta "ping -c 1 $IPX"'
        for onfail, codigo, asked in (("auto", True, []), ("ia", True, []), ("auto", False, []),
                                      ("ask", True, ["pregunta"])):
            cons, seen = Consola(answers={"echo hola": (["hola"], "anna@pc:~$")}), []
            with ready(code, cons) as (run, go):
                run.onfail, run.hazlo_tu = onfail, codigo
                run.ask = lambda kind, text, **extra: seen.append(kind) or "10.0.0.5"
                errs = [str(e) for e in go()]
            self.assertEqual(seen, asked, (onfail, codigo))
            if not asked:
                self.assertEqual(cons.ran, ["echo hola"], onfail)
                self.assertIn("el paso que lo buscaba no ha salido", errs[-1])
        cons, seen, said = Consola(), [], ["", "10.0.0.7"]
        with ready('pregunta "SERVIDOR" "¿Qué IP tiene el servidor?"\nexecuta "ping -c 1 $SERVIDOR"', cons) as (run, go):
            run.onfail = "auto"
            run.ask = lambda kind, text, **extra: seen.append(kind) or said.pop(0)
            go()
        self.assertEqual((seen, cons.ran), (["pregunta", "pregunta"], ["ping -c 1 10.0.0.7"]))

    def test_ip_de_sin_guest_additions_la_lee_en_su_terminal(self):
        from tests_steps_term import Consola, ready
        code = 'ip_de IP_META meta "Metasploitable 2"\nexecuta "ping -c 1 $IP_META"'
        old = vm.guest_ip
        vm.guest_ip = lambda name: None      # sin Guest Additions VirtualBox no la sabe
        try:
            for out, want in ((["10.0.2.15 10.0.10.20 "], "ping -c 1 10.0.10.20"),      # con dos, la que no es la NAT de fábrica
                              (["10.0.10.21 "], "ping -c 1 10.0.10.21")):
                cons, meta, seen = Consola(), Consola("alumne@srv01:~$", {"hostname -I": (out, "alumne@srv01:~$")}, name="M"), []
                with ready(code, cons) as (run, go):
                    run.vms["meta"], run.vm_os["meta"] = meta, "linux"
                    run.ask = lambda kind, text, **extra: seen.append(kind) or "1.1.1.1"
                    self.assertEqual(go(), [])
                    self.assertEqual(run.cur, "vm")      # ha vuelto a la máquina en la que estaba
                self.assertEqual((meta.ran, cons.ran, seen), (["hostname -I"], [want], []))
        finally:
            vm.guest_ip = old
        self.assertEqual(engine._pick_ip([{"text": "Dirección IPv4. . . . : 192.168.10.5"},
                                          {"text": "Máscara de subred . . : 255.255.255.0"},
                                          {"text": "Puerta de enlace predeterminada . : 192.168.10.1"}]), "192.168.10.5")
        self.assertEqual(engine._pick_ip([{"text": "10.0.2.15 172.16.0.4 22.22.22.7"}], ["22.22.22.0/24"]), "22.22.22.7")
        self.assertIsNone(engine._pick_ip([{"text": "127.0.0.1"}]))

    def test_las_contrasenas_de_la_practica_se_tachan(self):
        run, _ = fake_run('executa "passwd alumne1"\nescriu "Qw9pass27"', {"a": []}, {})
        run.vars, run._answered = {"ALUMNE": "Maria", "CONTRASENYA_FTP": "Ftp-2027"}, {"Qw9pass27", "s"}
        self.assertEqual(sorted(run.secrets()), ["Ftp-2027", "Qw9pass27"])      # («s» es una confirmación, no un secreto)
        text = ai.judge_text([{"n": 1, "kind": "orden", "what": "ftp -u alumne1:Ftp-2027 servidor",
                               "screen": "New password: Qw9pass27\nlogin Ftp-2027 ok"}], run.secrets())
        self.assertNotIn("Qw9pass27", text)
        self.assertNotIn("Ftp-2027", text)
        self.assertIn("ftp -u alumne1:••• servidor", text)
        fake = FakeAI(["salta"])
        try:
            with fake_services({"name": "Mía", "url": fake.url, "model": "m"}):
                ai.advise('escriu "Qw9pass27"', "no sale", ['escriu "Qw9pass27"'], ["Password: Qw9pass27"], [], hide=run.secrets())
        finally:
            fake.close()
        self.assertNotIn("Qw9pass27", str(fake.seen[0]["body"]))


class Reparto(unittest.TestCase):
    """El motor está repartido en varios archivos: lo que eso no puede romper."""

    def test_cada_paso_del_validador_tiene_quien_lo_haga(self):
        self.assertEqual([fn for fn in dsl.ARITY if not callable(getattr(engine.Run, "do_" + fn, None))], [])
        # y al revés: todo do_<paso> del motor es un paso del lenguaje (`final` lo para el bucle antes de buscarle un do_)
        dos = {n[3:] for n in dir(engine.Run) if n.startswith("do_") and callable(getattr(engine.Run, n))}
        self.assertEqual(dos ^ set(dsl.SPEC), {"final"})

    def test_lo_que_se_fue_a_otro_archivo_se_sigue_pidiendo_al_motor(self):
        for name in ("MEM", "CONF", "STUDENT_VARS", "STUDENT_ASK", "VAR_RE", "Stopped", "NoRetry", "mem_load", "mem_save",
                     "kb_load", "kb_save", "icon_file", "load_student", "save_student"):
            self.assertIs(getattr(engine, name), getattr(core, name), name)
        self.assertIs(engine.Verifier, review.Verifier)
        self.assertIs(engine.vmlib, vm)

    def test_un_paso_recibe_sus_datos_ya_puestos_y_despues_lo_mira_el_revisor(self):
        run, _ = fake_run('tecleja "hola $COGNOM"\nescriu "s"', {"a": []}, {})
        run.vars, run.known, run._dead, run._ended, seen = {"COGNOM": "roca"}, [{"COGNOM"}] * 2, None, None, []
        run.do_tecleja = run.do_escriu = lambda a, st: seen.append(("hace", st["fn"], a, st["a"]))
        run.review_action = lambda fn, a: seen.append(("revisa", fn, a))
        run.step(run.steps[0])
        self.assertEqual(seen, [("hace", "tecleja", ["hola roca"], ["hola $COGNOM"]), ("revisa", "tecleja", ["hola roca"])])
        run.i, run._ended = 1, "cmd"      # la orden de antes ya había terminado: la respuesta ni se escribe ni se revisa
        run.step(run.steps[1])
        self.assertEqual(len(seen), 2)


class Puerta(unittest.TestCase):
    """`tests.py`, la puerta única de las pruebas."""

    def test_un_discover_no_lanza_cada_prueba_dos_veces(self):
        # `python -m unittest` a secas encuentra tests.py y, además, cada tests_*.py: la puerta no los repite
        import tests
        found = unittest.TestSuite()
        got = tests.load_tests(unittest.TestLoader(), found, "test*.py")
        self.assertTrue(got is found, f"la puerta añade {got.countTestCases()} pruebas que el discover ya recoge por su cuenta")


# ---------------------------------------------------------------- FASE 2: el núcleo (F2.1 y F2.2)

import threading  # noqa: E402
import time  # noqa: E402

import fleet  # noqa: E402
import screen  # noqa: E402
from testkit import FakeVM, box, fake_screen, fixed_state, loop  # noqa: E402

DESK = [box("Papelera", 10, 10)]
LOCK = [box("alumne", 400, 300), box("Contraseña", 400, 340)]
UAC = {"kind": "uac_consent", "who": "app", "why": "aviso", "yes": (600, 500), "field": None, "detail": {"program": "cmd.exe"}}


class Mirar(unittest.TestCase):
    """guard(): antes de tocar, mira; lo que necesita al alumno se espera sin mandar nada."""

    def setUp(self):
        self.old_wake = fleet.wake
        fleet.wake = lambda m: m.did.append("despierta")
        # (sin máquinas en la VirtualBox de mentira: antes el desatasco se tragaba el cerrojo de la de verdad)
        import tempfile
        from testkit_vbox import VirtualBoxFalsa
        VirtualBoxFalsa(tempfile.mkdtemp()).instalar(self)

    def tearDown(self):
        fleet.wake = self.old_wake

    def run_(self, screens, *states):
        # (con «ask», el de siempre: con «auto» o «ia», lo que no es de la persona ya no tiene tarjeta, ver `SinAlumno`)
        run, m = fake_run('tecla "Return"', screens, {("a", "alumno"): "b"}, onfail="ask")
        return run, m

    def test_escritorio_no_hace_nada(self):
        run, m = self.run_({"a": DESK})
        with fake_screen({"a": DESK}):
            self.assertEqual(run.guard()["state"]["kind"], "desktop")
        self.assertEqual((m.did, run.asked), ([], []))

    def test_bloqueo_y_contrasenas_se_esperan_sin_tocar(self):
        sudo = DESK + [box("[sudo] contraseña para alumne:", 40, 700, 260)]
        polkit = [box("Autenticación necesaria", 400, 300), box("Contraseña", 400, 380), box("Cancelar", 380, 440, 70),
                  box("Autenticar", 520, 440, 70)]
        for scr in (LOCK, sudo, polkit):
            run, m = self.run_({"a": scr, "b": DESK})
            with fake_screen({"a": scr, "b": DESK}):
                self.assertEqual(run.guard()["state"]["kind"], "desktop")
            self.assertEqual((m.did, run.asked), (["alumno"], ["espera"]), scr[-1]["text"])      # ni una tecla

    def test_cortina_un_solo_clic(self):
        run, m = self.run_({"a": DESK})
        with fake_screen({"a": DESK}), fixed_state("curtain", "curtain", "desktop"):
            run.guard()
        self.assertEqual([d for d in m.did if d.startswith("clic")], ["clic nada"])
        self.assertEqual(run.asked, ["espera"])      # sigue la cortina tras el clic: ya no se insiste, se espera al alumno

    def test_arranque_se_espera_y_pantalla_dormida_se_despierta(self):
        run, m = self.run_({"a": DESK})
        with fake_screen({"a": DESK}), fixed_state("boot", "boot", "off", "desktop") as fs:
            self.assertEqual(run.guard()["state"]["kind"], "desktop")
        self.assertEqual((fs.seen, m.did, run.asked), (4, ["despierta"], []))
        run, m = self.run_({"a": DESK})
        with fake_screen({"a": DESK}), fixed_state("off", "off", "off", "off", "desktop"):
            # sigue en negro tras 3 barridos: detrás puede haber un bloqueo, así que nada de teclear a ciegas; antes de la
            # tarjeta, el desatasco: UNA Mayúsculas (no escribe nada) y otro barrido, y la pantalla vuelve: ni tarjeta
            self.assertEqual(run.guard()["state"]["kind"], "desktop")
        self.assertEqual((m.did, run.asked), (["despierta"] * 3 + ["tecla shift", "despierta"], []))
        run, m = self.run_({"a": DESK})
        with fake_screen({"a": DESK}), fixed_state("off"):
            self.assertEqual(run.guard()["state"]["kind"], "off")      # el alumno pulsa «Continuar» en negro: él manda
        self.assertEqual((m.did, run.asked), (["despierta"] * 3 + ["tecla shift", "despierta", "alumno"], ["espera"]))

    def test_aviso_de_administrador_solo_si_se_cumple_todo(self):
        def try_(setup=lambda run, m: None, states=(UAC, "desktop")):
            run, m = self.run_({"a": DESK, "b": DESK})
            m.last_input = time.time()
            setup(run, m)
            with fake_screen({"a": DESK}), fixed_state(*states):
                run.guard()
            return [d for d in m.did if d.startswith("clic")], run
        clicks, run = try_()
        self.assertEqual(clicks, ["clic nada"])
        self.assertIn("cmd.exe", run.notes[-1]["msg"])
        for why, setup in (("ajuste apagado", lambda r, m: r.settings.update(uac_auto=False)),
                           ("lo propuso la IA", lambda r, m: setattr(r, "by_ai", True)),
                           ("nadie mandó nada hace poco", lambda r, m: setattr(m, "last_input", time.time() - 120))):
            clicks, run = try_(setup)
            self.assertEqual((clicks, run.asked), ([], ["espera"]), why)
        clicks, run = try_(states=(UAC,) * 9 + ("desktop",))      # el clic no sirve: nunca un segundo clic
        self.assertEqual((clicks, set(run.asked)), (["clic nada"], {"espera"}))      # (la prueba no cambia la pantalla al esperar)
        self.assertFalse(run.can_accept_uac({**UAC, "yes": None}))

    def test_aviso_que_sale_tras_una_accion_de_la_ia_o_de_la_memoria_no_se_acepta(self):
        # el aviso tarda 1-3 s en salir: lo ve el paso que se repite, cuando `by_ai` ya vuelve a ser False
        def ia(run, m):
            run.by_ai = True
            m.go("tecla return")
            run.by_ai = False

        def memoria(run, m):
            run.remembered = lambda i, tried: (m.go("tecla return"), True)[1]
            self.assertEqual(run.rescue_order(0, RuntimeError("no sale"), ["(segunda mirada)"]), "retry")

        def nada(run, m):      # no había nada recordado: el aviso lo ha provocado el propio paso y vale
            run.remembered = lambda i, tried: False
            run.rescue_order(0, RuntimeError("no sale"), ["(segunda mirada)"])
        for why, act, want in (("nada", nada, ["clic nada"]), ("memoria", memoria, []), ("ia", ia, [])):
            run, m = self.run_({"a": DESK, "b": DESK})
            m.go("tecla x")      # lo que tecleó el paso
            act(run, m)
            with fake_screen({"a": DESK}), fixed_state(UAC, "desktop"):
                run.guard()
            self.assertEqual([d for d in m.did if d.startswith("clic")], want, why)
            self.assertEqual(run.asked, [] if want else ["espera"], why)
        m.last_input = time.time() + 1      # el paso vuelve a mandar algo suyo: un aviso nuevo ya es del guion
        run._good.clear()
        with fake_screen({"a": DESK}), fixed_state(UAC, "desktop"):
            run.guard()
        self.assertEqual([d for d in m.did if d.startswith("clic")], ["clic nada"])

    def test_atajo_sin_cambios_no_vuelve_a_leer(self):
        import numpy as np
        import cv2
        img = np.full((1467, 2560, 3), 40, np.uint8)
        png = cv2.imencode(".png", img)[1].tobytes()
        run, m = self.run_({"a": DESK})
        m.screenshot = lambda: png
        with fixed_state("desktop") as fs:
            run.guard()
            run.guard()
            run.guard()
        self.assertEqual(fs.seen, 1)      # la primera mirada lee; las otras dos ven que no ha cambiado nada

    def test_atajo_no_deja_pasar_una_ventana_de_contrasena_ni_un_cambio_grande(self):
        import io
        from PIL import Image, ImageDraw, ImageFont
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 15)

        def shot(dialog=(), big=False):
            img = Image.new("RGB", (1000, 800), (52, 101, 164))
            d = ImageDraw.Draw(img)
            d.rectangle((60, 80, 640, 560), fill=(245, 245, 245))
            d.text((80, 100), "Usuarios", font=font, fill="black")
            d.text((80, 140), "Añadir usuario", font=font, fill="black")
            if dialog:      # una ventana pequeña de polkit (menos del 12 % de la pantalla)
                d.rectangle((360, 300, 700, 470), fill=(250, 250, 250), outline=(120, 120, 120))
                d.rectangle((380, 380, 680, 405), fill="white", outline=(100, 100, 100))
                for t, y in dialog:
                    d.text((380, y), t, font=font, fill="black")
            if big:         # algo que tapa mucho (aquí, sin nada de riesgo): siempre se lee la pantalla entera
                d.rectangle((330, 240, 730, 600), fill=(205, 205, 205), outline=(90, 90, 90))
                d.text((350, 250), "Preferencias", font=font, fill="black")
                d.text((640, 570), "Cerrar", font=font, fill="black")
            b = io.BytesIO()
            img.save(b, "PNG")
            return b.getvalue()
        desk = shot()
        polkit = shot([("Se necesita autenticación", 315), ("Contraseña", 360), ("Cancelar        Autenticar", 430)])
        for why, other, want in (("polkit", polkit, ["espera"]), ("grande", shot(big=True), [])):
            run, m = self.run_({"a": DESK})
            shots = {"now": desk}
            m.screenshot = lambda: shots["now"]
            m.os, run.vm_os = "linux", {"vm": "linux"}
            run.wait_student = lambda msg, check=None, extra=None: (run.asked.append("espera"), shots.update(now=desk))
            self.assertEqual(run.guard()["state"]["kind"], "desktop")
            shots["now"] = other
            lk = run.guard()
            self.assertFalse(lk.get("quick"), why)      # el atajo no la da por usable: la lee entera
            self.assertEqual((run.asked, m.did), (want, []), why)

    # M82 (V1 de verdad): el aviso de GNOME «"Configuración" no responde · Forzar la salida · Esperar»
    HUNG = DESK + [box("“Configuración” no responde", 380, 420, 220), box("Forzar la salida", 380, 492, 130),
                   box("Esperar", 560, 492, 80)]

    def hung(self, secs, wait=(600, 500), program="Configuración"):
        """guard() con el aviso «no responde» delante durante `secs` segundos (reloj de mentira; `screen.state` contesta
        el diccionario del contrato «busy»). Devuelve (el ejecutor, la máquina, lo que da guard)."""
        import screen
        run, m = self.run_({"a": self.HUNG})
        run.seen = []
        run.wait_student = lambda msg, check=None, extra=None: (run.asked.append("espera"), run.seen.append(msg), m.go("alumno"))
        why = f"«{program}» no responde: espero a que vuelva." if program else "Un programa no responde: espero a que vuelva."
        busy = {"kind": "busy", "who": None, "why": why, "yes": None, "field": None,
                "detail": {"wait": wait, "program": program}}
        with testkit.clock() as c, fake_screen({"a": self.HUNG}):
            end, old = c.now + secs, screen.state
            screen.state = lambda png, items=None, os_kind="linux", size=None: (
                dict(busy) if c.now < end else screen._out("desktop"))
            run.sleep = c.sleep
            try:
                got = run.guard()
            finally:
                screen.state = old
        return run, m, got

    def test_programa_que_no_responde_se_espera_sin_tocar_nada(self):
        run, m, got = self.hung(6)
        self.assertEqual((got["state"]["kind"], m.did, run.asked), ("desktop", [], []))      # ni una tecla ni un clic
        self.assertEqual([e["msg"] for e in run.log if "no responde" in e["msg"]],
                         ["«Configuración» no responde: espero a que vuelva."])            # dicho una vez

    def test_si_sigue_un_solo_clic_en_esperar_y_luego_la_tarjeta(self):
        run, m, got = self.hung(300)
        self.assertEqual(m.did, ["clic Esperar", "alumno"])      # jamás «Forzar la salida» («alumno»: la tarjeta)
        self.assertEqual(run.asked, ["espera"])
        self.assertEqual(run.seen, ["El programa «Configuración» de la máquina no responde. Espera a que vuelva o ciérralo tú; "
                                "sigo sola en cuanto el aviso se vaya."])
        # sin el punto de «Esperar», ningún clic; sin el nombre del programa, la tarjeta sin nombre
        run, m, got = self.hung(300, wait=None, program="")
        self.assertEqual((m.did, run.asked), (["alumno"], ["espera"]))
        self.assertTrue(run.seen[0].startswith("Un programa de la máquina no responde."), run.seen)

    def test_antes_de_un_rescate_se_espera_al_programa_que_no_responde(self):
        run, m = self.run_({"a": self.HUNG})
        order = []
        run._looks["vm"] = {"state": {"kind": "busy", "who": None, "why": "", "detail": {}}}
        run.guard = lambda allow=(): order.append("espera")
        run.remembered = lambda i, tried: (order.append("rescate"), True)[1]
        self.assertEqual(run.rescue_order(0, RuntimeError("no sale"), ["(segunda mirada)"]), "retry")
        self.assertEqual(order, ["espera", "rescate"])

    def test_el_atajo_no_deja_pasar_el_aviso_de_no_responde(self):
        # el aviso es pequeño: la franja que cambia se lee y, si es él, se lee la pantalla entera (y guard espera)
        self.assertTrue(engine._risky(self.HUNG, 1000, 800))
        self.assertFalse(engine._risky(DESK + [box("Esperar", 560, 492, 80)], 1000, 800))


class Esperar(unittest.TestCase):
    """wait_student(): el alumno no pulsa nada; dos síes seguidos y se sigue. Y el cerrojo queda libre."""

    def test_dos_sies_seguidos_continuar_y_parar(self):
        answers = iter([True, False, True, True])
        with loop('text "x"', {}) as run:
            run.wait_student("Escribe la contraseña.", lambda: next(answers))
            self.assertEqual((run.asked[-1][0], run.asked[-1][2]["auto"], run.prompt), ("espera", True, None))
            self.assertEqual(run.log[-1]["msg"], "Sigo.")
            self.assertRaises(StopIteration, next, answers)      # ha necesitado los cuatro: el sí suelto no vale
        with loop('text "x"', {}, student=lambda run, p: run.answer("ok")) as run:
            run.wait_student("Inicia sesión.", lambda: False)      # «Continuar» también vale
        with loop('text "x"', {}, student=lambda run, p: run.stop()) as run:
            self.assertRaises(core.Stopped, run.wait_student, "Inicia sesión.", lambda: False)

    def test_mientras_espera_suelta_el_cerrojo_y_al_acabar_no_lo_deja_cogido(self):
        free = []

        def student(run, p):
            t = threading.Thread(target=lambda: free.append(run.busy.acquire(timeout=1) and (run.busy.release() or True)))
            t.start()
            t.join()
            run.answer("ok")
        with loop('text "x"', {}, student=student) as run:
            with run.busy, run.busy:
                run.wait_student("Espera.", lambda: False)
                self.assertTrue(run.busy._is_owned())      # lo vuelve a tener igual que antes
            self.assertEqual(free, [True])
        with loop('tecla "Return"', {"Kali": FakeVM({"a": DESK}, {}, name="Kali")}, answers=["Ana Pi"]) as run:
            run.do_tecla = lambda a, st: 1 / 0
            run._main()
            ok = []
            t = threading.Thread(target=lambda: ok.append(run.busy.acquire(timeout=1)))
            t.start()
            t.join()
            self.assertEqual((run.status, ok), ("done", [True]))


class Latido(unittest.TestCase):
    """El latido (otro hilo) despierta las demás máquinas mientras el motor espera, pero no toca la que se está usando."""

    def setUp(self):
        self.pause, fleet.PAUSE = fleet.PAUSE, 0
        run, a = fake_run('tecla "a"', {"a": DESK}, {})
        del run.sleep, run.ask      # los de verdad
        b = FakeVM({"a": DESK}, {}, name="otra")
        run.vms["b"], run._event, run.prompt, run.status = b, threading.Event(), None, "running"
        self.moved = []
        for name, m in (("en uso", a), ("otra", b)):
            m.pointer = (100, 100)
            m.move = lambda x, y, buttons=0, name=name: self.moved.append(name)
        run.heart = fleet.Heartbeat(run.busy, every=0)
        run.heart.watch(a)
        run.heart.watch(b)
        self.run_ = run

    def tearDown(self):
        fleet.PAUSE = self.pause

    def beat(self):
        """Una vuelta del latido desde su hilo (como cada segundo en la app)."""
        t = threading.Thread(target=lambda: [self.run_.heart._beat(e) for e in list(self.run_.heart._vms.values())])
        t.start()
        t.join()

    def test_en_un_paso_manual_no_se_mueve_el_raton_de_la_maquina_del_alumno(self):
        run = self.run_
        run.idle = lambda secs: (self.beat(), run.answer("ok"), True)[2]
        with run.busy:
            self.assertEqual(run.ask("manual", "Crea tú el usuario"), "ok")
        self.assertEqual(self.moved, ["otra", "otra"])      # la del alumno, nada (ni se le suelta un arrastre)
        self.assertEqual(len(run.heart._vms), 2)      # al acabar se vuelve a vigilar

    def test_las_esperas_cortas_de_un_paso_dejan_latir_a_las_otras(self):
        run = self.run_
        run._nap = lambda secs: self.beat()
        with run.busy, run.busy:
            run.sleep(0.3)      # como mientras se espera la salida de un apt install
            self.assertTrue(run.busy._is_owned())
        self.assertEqual(self.moved, ["otra", "otra"])
        self.assertEqual(len(run.heart._vms), 2)
        run.heart.unwatch(run.vms["vm"])      # una que no se vigilaba (la espera al alumno) sigue sin vigilarse
        with run.busy:
            run.sleep(0.3)
        self.assertEqual(list(run.heart._vms.values())[0][0], run.vms["b"])


class Preparar(unittest.TestCase):
    """prepare(): las máquinas quedan listas antes del primer paso, sin preguntar si no hace falta."""

    def vm(self, name, state="running", ostype="Debian_64", now="a"):
        return FakeVM({"a": DESK, "l": LOCK, "b": DESK}, {}, now=now, name=name, state=state, ostype=ostype, os="linux")

    def test_casa_enciende_y_reanima_sin_preguntar(self):
        vms = {"Kali Linux 2024": self.vm("x", "poweroff"), "Windows 10 client": self.vm("y", "gurumeditation", "Windows10_64"),
               "Ubuntu Server": self.vm("z")}
        code = 'vm k "Kali" "kali"\ntecla "Return"\nvm w "Windows 10" "windows"\ntecla "Return"\nvm u "Ubuntu Server"\ntecla "Return"'
        with fake_screen({"a": DESK, "b": DESK}), loop(code, vms, answers=["Ana Pi"]) as run:
            run._main()
            self.assertEqual(run.status, "done")
            self.assertEqual(sorted(run.started), ["Kali Linux 2024", "Windows 10 client"])
            self.assertEqual({k: v.name for k, v in run.vms.items()}, {"k": "Kali Linux 2024", "w": "Windows 10 client", "u": "Ubuntu Server"})
            self.assertEqual([a[0] for a in run.asked], ["pregunta"])      # solo el nombre del alumno
            self.assertEqual({m["estado"] for m in run.machines()}, {"lista"})

    def test_recien_encendida_no_se_da_por_lista_con_un_fotograma_del_logotipo(self):
        # (prueba de verdad: «Ubuntu Client» apagada se dio por lista a los 2 s, con el logotipo de VirtualBox delante)
        # apagada → logotipo a medias (leído como escritorio, el peor caso) → arranque → inicio de sesión → escritorio
        import screen
        seen = []

        class Arrancando(FakeVM):
            t1, forced = None, None

            def screenshot(self):
                now = run.clock.now
                self.t1 = now if self.t1 is None else self.t1
                t = now - self.t1
                self.now = self.forced or ("off" if t < 2 else "logo" if t < 7 else "boot" if t < 20 else "login")
                return self.now.encode()

            def key(self, combo):
                seen.append(self.now)
                super().key(combo)
        kinds = {"off": "off", "logo": "desktop", "boot": "boot", "login": "login", "desk": "desktop"}
        m = Arrancando({k: [] for k in kinds}, {}, name="Ubuntu Client", state="poweroff", ostype="Ubuntu_64", os="linux")

        def student(run, p):
            m.forced = "desk"
        with fake_screen({k: [] for k in kinds}), \
                mock.patch("screen.state", lambda png, items=None, os_kind="linux", size=None: screen._out(kinds[png.decode()])), \
                loop('vm u "Ubuntu Client"\ntecla "Return"', {"Ubuntu Client": m}, ["Ana Pi"], student=student) as run:
            run._main()
            self.assertEqual(run.started, ["Ubuntu Client"])
            self.assertEqual(seen, ["desk"])      # nada se toca hasta el escritorio de después de iniciar sesión
            cards = [x[1] for x in run.asked if x[0] == "espera"]
            self.assertEqual(len(cards), 1)      # la tarjeta, una sola vez
            self.assertIn("Inicia sesión en: «Ubuntu Client»", cards[0])
            self.assertEqual((run.status, {x["estado"] for x in run.machines()}), ("done", {"lista"}))

    def test_recien_encendida_sin_pantalla_todavia_se_espera(self):
        # (diagnóstico de verdad: justo al encender, VirtualBox aún no le ha dado pantalla y `screenshot` lanza «La máquina
        # todavía no tiene pantalla»; ese error cortaba la espera entera y, en una práctica SIN pasos —la que usa el
        # Asistente para encender una máquina—, todo acababa a los 2 s con el logotipo de arranque delante y sin tarjeta)
        import screen
        import vm as vmlib

        class SinPantalla(FakeVM):
            t1, forced = None, None

            def screenshot(self):
                now = run.clock.now
                self.t1 = now if self.t1 is None else self.t1
                t = now - self.t1
                if not self.forced and t < 3:
                    raise vmlib.NoScreen("La máquina todavía no tiene pantalla.")
                self.now = self.forced or ("boot" if t < 20 else "login")
                return self.now.encode()
        kinds = {"boot": "boot", "login": "login", "desk": "desktop"}
        m = SinPantalla({k: [] for k in kinds}, {}, name="Ubuntu Client", state="poweroff", ostype="Ubuntu_64", os="linux")

        def student(run, p):
            m.forced = "desk"
        with fake_screen({k: [] for k in kinds}), \
                mock.patch("screen.state", lambda png, items=None, os_kind="linux", size=None: screen._out(kinds[png.decode()])), \
                loop('vm u "Ubuntu Client"', {"Ubuntu Client": m}, ["Ana Pi"], student=student) as run:
            run._main()
            self.assertEqual(run.started, ["Ubuntu Client"])
            cards = [x[1] for x in run.asked if x[0] == "espera"]
            self.assertEqual(len(cards), 1)      # ha esperado al arranque y ha sacado la tarjeta, una sola vez
            self.assertIn("Inicia sesión en: «Ubuntu Client»", cards[0])
            self.assertFalse([x for x in run.log if "No he podido preparar" in str(x)])
            self.assertEqual((run.status, {x["estado"] for x in run.machines()}), ("done", {"lista"}))

    def test_una_sola_tarjeta_para_las_que_piden_sesion(self):
        a, b = self.vm("a", now="l"), self.vm("b", now="l")

        def student(run, p):
            a.now = b.now = "b"
        code = 'vm k "Kali" "kali"\ntecla "Return"\nvm d "Debian" "linux"\ntecla "Return"'
        with fake_screen({"a": DESK, "l": LOCK, "b": DESK}), loop(code, {"Kali": a, "Debian 12": b}, ["Ana Pi"], student=student) as run:
            run._main()
            cards = [x for x in run.asked if x[0] == "espera"]
            self.assertEqual(len(cards), 1)
            self.assertIn("«Kali», «Debian»", cards[0][1])
            self.assertEqual([m["id"] for m in cards[0][2]["machines"]], ["k", "d"])
            self.assertEqual((a.did, b.did), (["tecla return"], ["tecla return"]))      # nada antes de que entrara el alumno
            self.assertEqual(run.status, "done")

    def test_si_pide_la_contrasena_de_sudo_no_dice_inicia_sesion(self):
        sudo = DESK + [box("[sudo] contraseña para alumne:", 40, 700, 260)]
        a = FakeVM({"s": sudo, "b": DESK}, {}, now="s", name="k", os="linux")

        def student(run, p):
            a.now = "b"
        with fake_screen({"s": sudo, "b": DESK}), loop('vm k "Kali" "kali"\ntecla "Return"', {"Kali": a}, ["Ana Pi"], student=student) as run:
            run._main()
            cards = [x[1] for x in run.asked if x[0] == "espera"]
            self.assertEqual(len(cards), 1)
            self.assertIn("contraseña", cards[0])
            self.assertNotIn("Inicia sesión", cards[0])
            self.assertEqual((a.did, run.status), (["tecla return"], "done"))

    def test_empate_se_pregunta_una_vez_y_se_recuerda(self):
        vms = {"Ubuntu A": self.vm("a", "poweroff", "Ubuntu_64"), "Ubuntu B": self.vm("b", "poweroff", "Ubuntu_64")}
        with fake_screen({"a": DESK}), loop('vm u "Ubuntu"\ntecla "Return"', vms, ["Ana Pi", "Ubuntu B"]) as run:
            run._main()
            self.assertEqual([x[0] for x in run.asked], ["pregunta", "vm"])
            self.assertEqual((run.started, run.learned), (["Ubuntu B"], [("Ubuntu", "Ubuntu B")]))
        vms["Ubuntu A"].state = vms["Ubuntu B"].state = "poweroff"
        vms["Ubuntu A"].state = "running"      # entre las que encajan igual, gana la encendida
        with fake_screen({"a": DESK}), loop('vm u "Ubuntu"\ntecla "Return"', vms, ["Ana Pi"]) as run:
            run._main()
            self.assertEqual((run.vms["u"].name, run.started), ("Ubuntu A", []))

    def test_si_ninguna_encaja_se_puede_decir_que_no_la_tienes_y_nada_se_recuerda(self):
        def fleet_(): return {"Kali": self.vm("k", "poweroff", "Debian_64"), "Ubuntu Server": self.vm("u", "poweroff", "Ubuntu_64")}
        code = 'vm w "Windows 10" "windows"\ntecla "a"\ntecla "b"\ntecla "c"\ntecla "d"\nvm w "Windows 10"\ntecla "e"'
        vms = fleet_()
        with fake_screen({"a": DESK}), loop(code, vms, ["Ana Pi", "No la tengo"]) as run:
            run._main()
            self.assertEqual([x[0] for x in run.asked], ["pregunta", "vm"])      # una sola vez, y sin el freno
            self.assertEqual(run.asked[1][2]["options"], ["Kali", "Ubuntu Server", "No la tengo"])
            self.assertEqual((run.status, run.started, run.learned), ("done", [], []))
            self.assertEqual((vms["Kali"].did, vms["Ubuntu Server"].did), ([], []))
            self.assertIn("No tengo Windows 10", run.failed[0]["msg"])
        vms = fleet_()
        with fake_screen({"a": DESK}), loop(code, vms, ["Ana Pi", "Kali"]) as run:
            run._main()      # la elige el alumno: vale para esta vez, pero no se apunta para siempre (no encajaba)
            self.assertEqual((run.started, run.learned, vms["Kali"].did[0]), (["Kali"], [], "tecla a"))
        vms = fleet_()
        with fake_screen({"a": DESK}), loop(code, vms, ["Ana Pi", "x", "x", "x"]) as run:
            run._main()      # tres respuestas que no valen: ninguna al azar
            self.assertEqual((run.started, run.learned, vms["Kali"].did), ([], [], []))

    def test_si_no_caben_se_pregunta_si_seguir(self):
        vms = {"Kali": self.vm("a", "poweroff")}
        with fake_screen({"a": DESK}), loop('vm k "Kali"\ntecla "Return"', vms, ["Ana Pi", "Parar"], ram=(False, "No caben.")) as run:
            run._main()
            self.assertEqual((run.status, run.started), ("stopped", []))

    def test_si_no_caben_se_pregunta_una_sola_vez_y_sin_freno(self):
        vms = {"Kali": self.vm("a", "poweroff"), "Ubuntu Server": self.vm("b", "poweroff")}
        code = 'vm k "Kali"\ntecla "a"\nvm u "Ubuntu Server"\ntecla "b"\ntecla "c"\ntecla "d"\nvm k "Kali"\ntecla "e"'
        with fake_screen({"a": DESK}), loop(code, vms, ["Ana Pi", "Seguir con las que caben"]) as run:
            # solo cabe una encendida a la vez
            fleet.ram_ok = lambda names, inv: (len(names) + sum(m["state"] == "running" for m in inv) <= 1, "No caben las dos.")
            run._main()
            self.assertEqual([x[0] for x in run.asked], ["pregunta", "vm"])      # ni otra vez lo de la memoria ni el freno
            self.assertEqual((run.status, run.started, vms["Kali"].did), ("done", ["Kali"], ["tecla a", "tecla e"]))
            self.assertEqual([f["i"] for f in run.failed], [2, 3, 4, 5])      # el paso vm y los tres de esa máquina
            self.assertIn("no cabe en la memoria", run.failed[0]["msg"])

    def test_guion_de_antes_sin_vm_usa_la_maquina_implicita(self):
        with fake_screen({"a": DESK}), loop('manual "Abre la terminal"\ntecla "Return"', {"Kali": self.vm("k")}, ["Ana Pi", "ok"]) as run:
            run._main()
            self.assertEqual((run.status, run.vms["vm"].name), ("done", "Kali"))
            self.assertEqual([x[0] for x in run.asked], ["pregunta", "manual"])


class Bucle(unittest.TestCase):
    """_main(): condiciones nuevas, tipo del último paso, el orden ante un fallo y el freno."""

    def setUp(self):
        # (sin máquinas en la VirtualBox de mentira: antes el desatasco se tragaba el cerrojo de la de verdad)
        import tempfile
        from testkit_vbox import VirtualBoxFalsa
        VirtualBoxFalsa(tempfile.mkdtemp()).instalar(self)

    def test_condiciones_y_ultimo_tipo(self):
        code = ('si_no_veu "Papelera" tecla "a"\nsi_no_veu "Nada" tecla "b"\nsi_surt "hola" tecla "c"\n'
                'si_surt "adios" tecla "d"\ntext "x"')
        m = FakeVM({"a": DESK}, {}, name="Kali", os="linux")
        with fake_screen({"a": DESK}), loop(code, {"Kali": m}, ["Ana Pi"]) as run:
            run.locate = lambda text, *a: text == "Papelera"
            run.last_out = "hola mundo"
            run._main()
            self.assertEqual(m.did, ["tecla b", "tecla c"])
            self.assertEqual(run.last_kind, "accion")      # el «text» del final no lo cambia

    def test_dins_llega_al_paso_y_se_quita_despues(self):
        seen = []
        with fake_screen({"a": DESK}), loop('dins "Bloc de notas" tecla "a"\ntecla "b"', {"Kali": FakeVM({"a": DESK}, {})}, ["Ana Pi"]) as run:
            run.do_tecla = lambda a, st: seen.append(run.win)
            run._main()
        self.assertEqual((seen, run.win), (["Bloc de notas", None], None))

    def test_freno_tras_tres_fallos_seguidos(self):
        # (desatasco) el FRENO solo para lo que es de la persona (motivo «de_alumno»)
        with fake_screen({"a": DESK}), loop('tecla "a"\ntecla "b"\ntecla "c"\ntecla "d"', {"Kali": FakeVM({"a": DESK}, {})},
                                            ["Ana Pi", "stop"]) as run:
            def tecla(a, st):
                raise core.con_motivo(core.NoRetry("no va"), "de_alumno")
            run.do_tecla = tecla
            run._main()
            self.assertEqual((run.status, [f["i"] for f in run.failed]), ("stopped", [0, 1, 2]))
            self.assertIn("3 pasos seguidos", run.asked[-1][1])

    def test_sin_freno_si_no_es_de_la_persona(self):
        # lo mismo con un fallo que no es de la persona: ni tarjeta ni parada; los cuatro, sin hacer y con su porqué
        with fake_screen({"a": DESK}), loop('tecla "a"\ntecla "b"\ntecla "c"\ntecla "d"', {"Kali": FakeVM({"a": DESK}, {})},
                                            ["Ana Pi", "stop"]) as run:
            def tecla(a, st):
                raise core.con_motivo(core.NoRetry("no va"), "orden_fallida")
            run.do_tecla = tecla
            run._main()
            self.assertEqual((run.status, [f["i"] for f in run.failed]), ("done", [0, 1, 2, 3]))
            self.assertEqual([a for a in run.asked if a[0] == "error"], [])
            self.assertEqual(run.failed[0]["porque"], "la orden ha dado error")

    def test_primero_segunda_mirada_y_plan_b_antes_que_ia(self):
        tries = []

        def tecla(a, st):
            tries.append(a[0])
            if a[0] == "a":
                raise vm.VMError("no lo veo")
        with fake_screen({"a": DESK}), loop('tecla "a"\nsi_falla tecla "b"', {"Kali": FakeVM({"a": DESK}, {})}, ["Ana Pi"], onfail="ia") as run:
            run.do_tecla = tecla
            run.ai_help = lambda *a: self.fail("la IA no va antes que el plan B")
            run._main()
        self.assertEqual(tries, ["a", "a", "b"])      # segunda mirada, luego el plan B escrito

    def test_maquina_que_no_responde_se_dice_y_se_espera_sin_ia(self):
        from tests_steps_term import Consola
        cons = Consola("alumne@srv01:~$", {"ls": (["a.txt"], "alumne@srv01:~$")})
        cons.drop = 99      # colgada: nada de lo que se teclea llega, y los clics tampoco cambian nada
        cards = []

        def student(run, p):      # el alumno la reinicia desde VirtualBox: vuelve a responder
            if p["text"] not in cards:
                cards.append(p["text"])
                cons.drop, cons.lines = 0, ["(reiniciada)"]
        # (con «ask» el alumno ha pedido que se le pregunte: la tarjeta de siempre)
        with loop('executa "ls"\ntecla "Return"', {"Srv": cons}, ["Ana Pi"], onfail="ask", student=student) as run:
            run.ai_help = lambda *a: self.fail("la IA no puede arreglar una máquina colgada")
            run._main()
            self.assertEqual(run.status, "done")
        self.assertEqual(len(cards), 1)
        self.assertIn("Lo que tecleo en la terminal de «Srv» no sale", cards[0])      # lo que se ha visto, sin afirmar más
        self.assertIn("reiníciala", cards[0])
        self.assertEqual((cons.ran, run.failed), (["ls"], []))      # al volver, el paso se repite y sale

    def test_maquina_colgada_con_ia_no_deja_a_nadie_esperando(self):
        from tests_steps_term import Consola
        cons = Consola("alumne@srv01:~$", {"ls": (["a.txt"], "alumne@srv01:~$")})
        cons.drop = 99
        with loop('executa "ls"\ntecla "Return"', {"Srv": cons}, ["Ana Pi"], onfail="ia",
                  student=lambda run, p: run.stop()) as run:
            run.ai_help = lambda *a: self.fail("la IA no puede arreglar una máquina colgada")
            run._main()
        self.assertEqual((run.status, [a for a in run.asked if a[0] in ("espera", "error")]), ("done", []))
        self.assertEqual([(f["i"], f.get("motivo"), f.get("por")) for f in run.failed], [(0, "colgada", None), (1, None, 0)])
        self.assertIn("parece colgada", run.failed[0]["msg"])

    def _quiet_vm(self):
        """Una máquina de mentira con un rótulo («Cableado») que no reacciona a nada: ni a clics ni a teclas."""
        import io
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (1000, 800), (240, 240, 240))
        ImageDraw.Draw(img).text((110, 102), "Cableado", fill=(20, 20, 20))
        buf = io.BytesIO()
        img.save(buf, "PNG")
        screens = {"a": [box("Cableado", 100, 100, 120, 16)]}
        return FakeVM(screens, {}, name="Ubuntu", os="linux", images={"a": buf.getvalue()}), screens

    def _no_hung_card(self, code, setup):
        """Corre `code` delante de `_quiet_vm` con `setup(run, m)`; si sale una tarjeta de espera, se apunta y se para."""
        m, screens = self._quiet_vm()
        cards = []

        def student(run, p):
            cards.append(p["text"])
            run.stop()
        with fake_screen(screens, m.images), loop(code, {"Ubuntu": m}, ["Ana Pi"], onfail="ia", student=student) as run:
            setup(run, m)
            run._main()
        return run, m, cards

    def test_dos_clics_sin_efecto_en_un_rotulo_no_son_una_maquina_colgada(self):
        # (M81, práctica real en Ubuntu) el paso falla SIN mandar nada, la IA pide pulsar un rótulo que no reacciona: el
        # clic y su propio reintento no cambian nada. Eso no prueba que esté colgada: nada de mandar a reiniciarla.
        def setup(run, m):
            def tecla(a, st):
                raise vm.VMError("Delante está otra ventana: no tecleo ahí.")      # falla sin mandar nada

            def ai_help(i, err, tried):
                if "(ia-clic)" in tried:
                    return False
                tried.append("(ia-clic)")
                run.run_action('clic_text "Cableado"')
                return True
            run.do_tecla, run.ai_help = tecla, ai_help
        run, m, cards = self._no_hung_card('tecla "alt+F4"', setup)
        self.assertEqual(m.did.count("clic Cableado"), 2)      # el clic y su reintento, los dos sin efecto
        self.assertEqual(cards, [])
        self.assertEqual((run.status, [f["i"] for f in run.failed]), ("done", [0]))      # el paso sigue su camino normal

    def test_un_clic_y_un_escape_sin_efecto_no_son_una_maquina_colgada(self):
        def setup(run, m):
            def tecla(a, st):
                m.click(160, 108)
                run.after_input()
                m.key("escape")      # la tecla de rescate tampoco prueba nada
                run.after_input()
                raise vm.VMError("No ha pasado nada.")
            run.do_tecla = tecla
            run.ai_help = lambda *a: False
        run, m, cards = self._no_hung_card('tecla "a"', setup)
        self.assertEqual(cards, [])
        self.assertEqual((run.status, [f["i"] for f in run.failed]), ("done", [0]))

    def test_tecleado_que_no_sale_una_sola_vez_y_clics_sin_efecto_no_son_una_maquina_colgada(self):
        def setup(run, m):
            def tecla(a, st):
                if not m.did:
                    m.type("ls")
                    run.after_input((100, 100, 900, 700))      # en la terminal, UNA vez: puede que no tuviera el teclado
                    for x in (160, 163):                       # un clic y su reintento
                        m.click(x, 108)
                        run.after_input()
                raise vm.VMError("No ha pasado nada.")
            run.do_tecla = tecla
            run.ai_help = lambda *a: False
        run, m, cards = self._no_hung_card('tecla "a"', setup)
        self.assertEqual(cards, [])

    def test_plan_b_detras_de_un_bloque_fitxer(self):
        def mal(a, st):
            raise core.NoRetry("no se puede escribir")
        for plan_b, fitxer, want in (('tecla "b"', mal, (["tecla b"], [])), ('manual "Escríbelo tú"', mal, ([], ["manual"])),
                                     ('tecla "b"', lambda a, st: None, ([], []))):
            m = FakeVM({"a": DESK}, {}, name="Kali", os="linux")
            code = f'vm k "Kali" "kali"\nfitxer "/tmp/a.txt"\nlinia "uno"\nlinia "dos"\nfi_fitxer\nsi_falla {plan_b}\ntecla "c"'
            with fake_screen({"a": DESK}), loop(code, {"Kali": m}, ["Ana Pi", "ok"]) as run:
                run.do_fitxer = fitxer
                run._main()
                self.assertEqual((m.did[:-1], [x[0] for x in run.asked[1:]]), want, plan_b)
                self.assertEqual((m.did[-1], run.status), ("tecla c", "done"))
                self.assertEqual(run.failed, [])      # (el plan B ha salido; los renglones no cuentan como fallos)

    def test_un_fallo_de_disco_o_de_la_app_no_se_trata_como_un_corte_de_virtualbox(self):
        from errno import ENOSPC
        for exc, want in ((OSError(ENOSPC, "No space left on device"), "disco lleno"), (KeyError("x"), "dentro de la aplicación")):
            reconnected, tries = [], []

            def tecla(a, st, exc=exc):
                tries.append(a[0])
                if a[0] == "a":
                    raise exc
            with fake_screen({"a": DESK}), loop('tecla "a"\ntecla "b"', {"Kali": FakeVM({"a": DESK}, {})}, ["Ana Pi"], onfail="ia") as run:
                run.do_tecla = tecla
                run.ai_help = lambda *a: self.fail("la IA no arregla un fallo de disco ni de la app")
                run.reconnect = lambda: reconnected.append(1)
                run._main()
                self.assertEqual((run.status, reconnected), ("done", []), exc)      # nada de cerrar y re-preparar la máquina
                self.assertIn(want, run.failed[0]["msg"])
            self.assertEqual(tries.count("a"), 1)      # y no se reintenta: repetir no lo arregla

    def test_una_captura_que_no_se_guarda_no_gasta_numero(self):
        import io
        import tempfile
        from pathlib import Path
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (60, 40), (30, 90, 160)).save(buf, "PNG")
        png = buf.getvalue()
        with loop('text "x"', {}) as run, tempfile.TemporaryDirectory() as d:
            (Path(d) / "f").write_text("no es una carpeta")
            good, run.outdir = run.outdir, Path(d) / "f"
            for _ in range(3):
                self.assertRaises(OSError, run.shot, png, "t")
            self.assertEqual((run.n, run.last_png), (0, None))
            run.outdir = good
            run.shot(png, "t")
            self.assertEqual(run.n, 1)
            self.assertTrue((good / "captura-1.png").exists())

    def test_parar_con_la_ia_pensando_vuelve_al_momento_y_no_aplica_nada(self):
        import threading
        import time
        from testkit import box
        from tests_recover import ai_run
        dialog = [box("Ventana de actualizaciones", 300, 200), box("Más tarde", 300, 300, 80), box("Aceptar", 500, 300, 80)]
        old, free = ai.advise, threading.Event()
        try:
            for how in ("mientras piensa", "justo al contestar"):
                run, vmx = ai_run('clic_text "Hola"', {"a": dialog})
                run._stop = False
                stop = lambda run=run: setattr(run, "_stop", True)  # noqa: E731  (este ejecutor no tiene hilo ni evento)

                def advise(*a, **kw):
                    if how == "mientras piensa":
                        threading.Timer(0.3, stop).start()
                        free.wait(5)
                    else:
                        stop()      # «Parar» llega justo antes de que conteste
                    return "tecla", "Return", "servicio"
                ai.advise = advise
                with fake_services({"name": "Mía", "url": "http://127.0.0.1:9/v1", "model": "m"}), fake_screen({"a": dialog}):
                    t0 = time.time()
                    self.assertRaises(core.Stopped, run.ai_help, 0, "No veo «Hola».", [])
                    self.assertLess(time.time() - t0, 3, how)      # no espera a que la IA acabe
                free.set()
                self.assertEqual(vmx.did, [], how)      # y no se ha pulsado nada
                self.assertNotIn("IA (", " ".join(e["msg"] for e in run.log))
                stop()
                self.assertRaises(core.Stopped, run.run_action, 'tecla "Return"')      # tampoco por la memoria
        finally:
            ai.advise = old
            free.set()

    def test_tras_parar_no_se_enciende_otra_maquina(self):
        a, b = FakeVM({"a": DESK}, {}, name="Kali", os="linux"), FakeVM({"a": DESK}, {}, name="Ubuntu", os="linux")
        a.state = b.state = "poweroff"
        with fake_screen({"a": DESK}), loop('vm k "Kali" "kali"\nvm u "Ubuntu" "ubuntu"\ntecla "a"', {"Kali": a, "Ubuntu": b}, ["Ana Pi"]) as run:
            real = engine.fleet.start

            def start(name):
                run._stop = True      # «Parar» llega mientras VirtualBox enciende la primera
                return real(name)
            engine.fleet.start = start
            try:
                self.assertRaises(core.Stopped, run.prepare)
            finally:
                engine.fleet.start = real
            self.assertEqual(len(run.started), 1)

    def test_paso_sin_quien_lo_haga(self):
        run, _ = fake_run('text "x"', {"a": DESK}, {})
        self.assertRaisesRegex(core.NoRetry, "todavía no está disponible", run.step, {"fn": "inventado", "a": []})


class Datos(unittest.TestCase):
    """Variables que pone la app, contexto, lo esperado de un paso y el documento."""

    def test_variables_de_la_app(self):
        run, _ = fake_run('text "x"', {"a": DESK}, {})
        run.vars = {"ALUMNE": "Àlex Pérez Ruiz"}
        self.assertEqual(run.value("NOM"), "Alex")
        self.assertRaisesRegex(vm.VMError, "HOST_VM", run.value, "HOST_VM")
        run.ts().update(user="alumne", host="kali01")
        self.assertEqual((run.value("HOST_VM"), run.value("USUARI_VM")), ("kali01", "alumne"))

    def test_contexto_y_lo_esperado(self):
        code = ('context "Montar un FTP"\ntitol "1" "Instalar"\ncontext "Con vsftpd"\ntext "Instalamos el paquete."\n'
                'executa "apt install vsftpd"\nha_de_sortir "vsftpd"\ntitol "2" "Probar"\nexecuta_error "ftp x" "refused"')
        with loop(code, {}) as run:
            for k in range(4):
                run.i = k
                run.step(run.steps[k])
            self.assertEqual((run.ctx_all, run.ctx_part), ("Montar un FTP", "Con vsftpd"))
            self.assertEqual(run.expect(4), {"goal": "Instalamos el paquete. · Con vsftpd", "expect": "vsftpd", "must_fail": ""})
            self.assertEqual(run.expect(7)["must_fail"], "refused")
            run.step(run.steps[6])
            self.assertEqual(run.ctx_part, "")

    def test_el_arnes_nunca_escribe_en_los_datos_de_verdad(self):
        # pasó de verdad: un guion importó el motor ANTES que testkit y `loop` vació los datos del alumno
        import core
        import testkit
        real = core.CONF
        try:
            core.CONF = Path.home() / ".config" / "practiques-asix.conf"      # como si core se hubiera importado antes
            with loop('titol "1" "A"', {}):
                self.assertTrue(testkit.inside(core.CONF))                     # `loop` lo ha devuelto a la carpeta de pruebas
        finally:
            core.CONF = real
        self.assertFalse(testkit.inside(Path.home() / ".config" / "practiques-asix.conf"))

    def test_el_arnes_lleva_tambien_los_modelos_del_lector_a_la_carpeta_temporal(self):
        import ocr
        import testkit
        real = ocr.MODELS
        try:
            ocr.MODELS = Path.home() / ".local" / "share" / "scripts-asix" / "modelos"      # como si ocr se hubiera importado antes
            testkit.isolate()
            self.assertTrue(testkit.inside(ocr.MODELS))
        finally:
            ocr.MODELS = real

    def test_una_pasada_de_pruebas_no_deja_carpetas_en_tmp(self):
        import subprocess
        import sys
        import tempfile
        with tempfile.TemporaryDirectory() as outer:      # el guion es de verdad otro proceso, con su carpeta de pruebas
            code = "import testkit, tempfile; tempfile.mkdtemp(); print(testkit.TMP)"
            out = subprocess.run([sys.executable, "-c", code], cwd=str(Path(__file__).parent), capture_output=True, text=True,
                                 timeout=120, env={**__import__("os").environ, "TMPDIR": outer})
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertFalse(Path(out.stdout.strip()).exists())
            self.assertEqual(list(Path(outer).iterdir()), [])

    def test_lo_esperado_lleva_las_variables_puestas(self):
        # visto en una máquina real: a la IA le llegaba «se espera ver: $IPSRV» y marcaba el paso como fallado
        code = ('titol "1" "Xarxa"\npregunta IPSRV "Quina IP té el servidor?"\nexecuta "ip -4 -br addr"\n'
                'ha_de_sortir "$IPSRV"\ncaptura_vm "La IP $IPSRV del servidor" "Text"\n'
                'executa_error "ping $IPSRV" "$IPSRV unreachable"\nexecuta "echo"\nha_de_sortir "$ENCARA_NO"')
        with loop(code, {}) as run:
            run.vars["IPSRV"] = "22.22.22.10"
            run.i = 6
            self.assertEqual(run.expect(2)["expect"], "22.22.22.10")
            self.assertEqual(run.expect(4)["expect"], "La IP 22.22.22.10 del servidor")
            self.assertEqual(run.expect(5)["must_fail"], "22.22.22.10 unreachable")
            self.assertEqual(run.expect(6)["expect"], "$ENCARA_NO")      # sin valor todavía: se deja como está

    def test_documento_con_plantilla_que_no_sirve(self):
        import os
        bad = os.path.join(testkit.TMP, "mala.docx")
        with open(bad, "w") as f:
            f.write("no es un docx")
        with loop('text "Hola"', {}, ["Ana Pi"], settings={"plantilla": bad}, header='MODUL="M01"\n') as run:
            run._main()
            self.assertTrue(run.result.endswith(".docx") and os.path.exists(run.result))
            self.assertIn("plantilla", run.notes[-1]["msg"])

    def test_el_registro_lleva_las_contrasenas_tachadas(self):
        code = 'executa "sudo passwd maria"\nescriu "Sup3rSecreta"\nexecuta "net user maria Otr4Clave /add"'
        with loop(code, {}) as run:
            run.log = [{"i": 1, "kind": "info", "msg": "Escrito Sup3rSecreta."}, {"i": 2, "kind": "info", "msg": "Hecha."}]
            run.write_record()
            text = (run.outdir / "registro.txt").read_text(encoding="utf-8")
        self.assertNotIn("Sup3rSecreta", text)
        self.assertNotIn("Otr4Clave", text)
        self.assertIn('[2] escriu "•••"', text)
        self.assertIn('[3] executa "net user maria ••• /add"', text)

    def test_al_repetir_desde_el_principio_se_quitan_las_capturas_de_fallo_de_antes(self):
        for start, want in ((0, []), (1, ["fallo-paso-3.png"])):
            with loop('text "Hola"\ntext "Adios"', {}, start=start) as run:
                run.outdir.mkdir(parents=True, exist_ok=True)
                (run.outdir / "fallo-paso-3.png").write_bytes(b"x")
                (run.outdir / "otra.txt").write_text("se queda")
                run._main()
                self.assertEqual(sorted(p.name for p in run.outdir.glob("fallo-paso-*.png")), want, start)
                self.assertTrue((run.outdir / "otra.txt").exists())
                (run.outdir / "fallo-paso-3.png").unlink(missing_ok=True)
                (run.outdir / "otra.txt").unlink()

    def test_el_registro_se_lee_sin_jerga(self):
        with loop('text "Hola"', {}, onfail="ia") as run:
            run.status = "done"
            run.log = [{"i": 0, "kind": "warn", "msg": "algo"}, {"i": 0, "kind": "info", "msg": "otra cosa"}]
            run.write_record()
            text = (run.outdir / "registro.txt").read_text(encoding="utf-8")
        self.assertIn("estado: terminada · si falla: que lo resuelva la IA", text)
        self.assertIn("aviso: algo", text)
        self.assertNotIn("warn:", text)
        self.assertNotIn("info:", text)

    def test_si_se_para_o_falla_algo_raro_sale_el_documento_hasta_ahi(self):
        import os

        def stop(a, st):
            raise core.Stopped()

        def odd():
            if run.i == 1:
                raise RuntimeError("algo raro")
        for how in ("parar", "error"):
            with loop('text "Hola"\ntecla "a"', {"Kali": FakeVM({"a": DESK}, {}, name="Kali")}, ["Ana Pi"]) as run:
                if how == "parar":
                    run.do_tecla = stop
                else:
                    run.review_pause = odd
                run._main()
                self.assertEqual(run.status, "stopped" if how == "parar" else "error")
                self.assertTrue(run.result and run.result.endswith(".docx") and os.path.exists(run.result), how)
                self.assertIn("hasta el paso 1", " ".join(e["msg"] for e in run.log))
        with loop('tecla "a"', {"Kali": FakeVM({"a": DESK}, {}, name="Kali")}, ["Ana Pi"]) as run:
            run.do_tecla = stop
            run._main()
            self.assertEqual((run.status, run.result), ("stopped", None))      # sin nada hecho, no hay documento

    def test_retomar_dentro_de_un_fitxer_repite_el_bloque(self):
        code = 'vm k "Kali" "kali"\nfitxer "/tmp/a.txt"\nlinia "uno"\nlinia "dos"\nfi_fitxer'
        with loop(code, {}, start=3) as run:
            self.assertEqual((run.start, run.cur, run.vm_os["k"]), (1, "k", "kali"))


class PasosSueltos(unittest.TestCase):
    """Los pasos del motor que no pasan por la pantalla: `pregunta`, `espera`, el «Reintentar» del FRENO y los de red
    (`xarxa_nat`, `connecta_xarxa`, `connecta_pont`), cada uno con su camino normal y un fallo. VirtualBox, de mentira."""

    def setUp(self):
        # (sin máquinas en la VirtualBox de mentira: antes el desatasco se tragaba el cerrojo de la de verdad)
        import tempfile
        from testkit_vbox import VirtualBoxFalsa
        VirtualBoxFalsa(tempfile.mkdtemp()).instalar(self)

    def kali(self):
        return FakeVM({"a": DESK}, {}, name="Kali", ostype="Debian_64", os="linux")

    def warns(self, run):
        return " ".join(e["msg"] for e in run.log if e["kind"] in ("warn", "error"))

    def test_pregunta_guarda_la_respuesta_sin_espacios_y_parar_para(self):
        code = 'pregunta EQUIP "¿Cómo se llama tu equipo?"\ntecla "Return"'
        with fake_screen({"a": DESK}), loop(code, {"Kali": self.kali()}, ["Ana Pi", "  srv01 "]) as run:
            run._main()
            self.assertEqual((run.status, run.failed, run.vars["EQUIP"]), ("done", [], "srv01"))
            self.assertEqual(run.asked[-1][:2], ("pregunta", "¿Cómo se llama tu equipo?"))
            self.assertEqual(run.asked[-1][2]["var"], "EQUIP")
            run.i = 1
            self.assertEqual(run.subst("ping $EQUIP"), "ping srv01")      # los pasos de después la usan
        m = self.kali()
        with fake_screen({"a": DESK}), loop(code, {"Kali": m}, ["Ana Pi"]) as run:      # el alumno pulsa «Parar»
            run._main()
            self.assertEqual((run.status, run.failed, m.did), ("stopped", [], []))      # no se sigue con lo de después

    def test_espera_espera_esos_segundos_y_un_numero_que_no_lo_es_falla_claro_sin_reintentos(self):
        m = self.kali()
        with fake_screen({"a": DESK}), loop('espera "2,5"\ntecla "Return"', {"Kali": m}, ["Ana Pi"]) as run:
            waited = []
            sleep, run.sleep = run.sleep, lambda s: (waited.append(s), sleep(s))
            run._main()
            self.assertEqual((run.status, run.failed, waited[:1]), ("done", [], [2.5]))
            self.assertEqual(m.did, ["tecla return"])
        for bad in ("dos", "-3", "inf", "nan"):      # sale de una variable: el validador no lo puede ver
            m = self.kali()
            with fake_screen({"a": DESK}), loop('pregunta S "¿Segundos?"\nespera "$S"\ntecla "Return"', {"Kali": m},
                                                ["Ana Pi", bad]) as run:
                start = run.clock.now
                run._main()
                self.assertEqual(([f["i"] for f in run.failed], run.status), ([1], "done"), bad)
                self.assertIn("no es un número de segundos", run.failed[0]["msg"], bad)
                self.assertNotIn("convert", self.warns(run), bad)      # nada del error de Python
                self.assertNotIn("Reintento", self.warns(run), bad)      # repetir no lo arregla
                self.assertLess(run.clock.now - start, 60, bad)      # y no se queda esperando para siempre
                self.assertEqual(m.did, ["tecla return"], bad)      # sigue con el paso siguiente
        m = self.kali()
        with fake_screen({"a": DESK}), loop('espera "30"\ntecla "Return"', {"Kali": m}, ["Ana Pi"]) as run:
            nap = run._nap

            def parar(secs):
                run.stop()      # «Parar» pulsado a mitad de la espera
                return nap(secs)
            run._nap = parar
            run._main()
            self.assertEqual((run.status, m.did), ("stopped", []))

    def test_reintentar_en_el_freno_repite_el_paso_y_lo_quita_de_los_fallos(self):
        tries = []

        def tecla(a, st):
            tries.append(a[0])
            if tries.count(a[0]) == 1 and a[0] in "abc":      # a, b y c fallan la primera vez; c sale al repetirla
                raise core.con_motivo(core.NoRetry("no va"), "de_alumno")
        code = 'tecla "a"\ntecla "b"\ntecla "c"\ntecla "d"\ntecla "e"\ntecla "f"'
        with fake_screen({"a": DESK}), loop(code, {"Kali": self.kali()}, ["Ana Pi", "retry"]) as run:
            run.do_tecla = tecla
            run._main()
            self.assertEqual(run.status, "done")
            self.assertIn("3 pasos seguidos", run.asked[-1][1])
            self.assertIn("«Reintentar» repite el paso 3", run.asked[-1][1])
            self.assertEqual(tries, ["a", "b", "c", "c", "d", "e", "f"])
            self.assertEqual([f["i"] for f in run.failed], [0, 1])      # el 3 ya no consta como fallado
            self.assertEqual((run._fails_row, run._fails_part), (0, 0))      # el FRENO vuelve a contar de cero
        tries.clear()

        def siempre(a, st):      # al repetirlo vuelve a fallar: cuenta como un fallo nuevo, sin otra pregunta enseguida
            tries.append(a[0])
            if a[0] in "abc":
                raise core.con_motivo(core.NoRetry("no va"), "de_alumno")
        with fake_screen({"a": DESK}), loop(code, {"Kali": self.kali()}, ["Ana Pi", "retry"]) as run:
            run.do_tecla = siempre
            run._main()
            self.assertEqual(run.status, "done")
            self.assertEqual(tries, ["a", "b", "c", "c", "d", "e", "f"])
            self.assertEqual([f["i"] for f in run.failed], [0, 1, 2])
            self.assertEqual(sum(1 for k, *_ in run.asked if k == "error"), 1)

    def net(self, **fakes):
        """Pone funciones de red de mentira en `vm` y las devuelve a su sitio al acabar la prueba."""
        for name, fn in fakes.items():
            self.addCleanup(setattr, vm, name, getattr(vm, name))
            setattr(vm, name, fn)

    def test_xarxa_nat_crea_la_red_y_un_error_de_virtualbox_no_se_repite(self):
        calls = []
        self.net(nat_network=lambda name, cidr: calls.append((name, cidr)) or f"He creado la red NAT «{name}» ({cidr}).")
        with loop('xarxa_nat "ISO1" "22.22.22.0/24"\ntext "x"', {}, ["Ana Pi"]) as run:
            run._main()
            self.assertEqual((run.status, run.failed, calls), ("done", [], [("ISO1", "22.22.22.0/24")]))
            self.assertIn("He creado la red NAT «ISO1»", " ".join(e["msg"] for e in run.log))

        def mal(name, cidr):
            calls.append((name, cidr))
            raise vm.VMError("En VirtualBox ya hay una red NAT «ISO1» pero con otra dirección. No la cambio.")
        calls.clear()
        self.net(nat_network=mal)
        with loop('xarxa_nat "ISO1" "22.22.22.0/24"\ntext "x"', {}, ["Ana Pi"]) as run:
            run._main()
            self.assertEqual((run.status, len(calls)), ("done", 1))      # ni segunda mirada ni reintento
            self.assertEqual([f["i"] for f in run.failed], [0])
            self.assertIn("No la cambio", run.failed[0]["msg"])

    def test_connecta_xarxa_conecta_y_espera_la_direccion(self):
        code = 'vm u "Ubuntu"\nconnecta_xarxa "ISO1"\ntecla "Return"'
        ubuntu = lambda: FakeVM({"a": DESK}, {}, name="Ubuntu", ostype="Ubuntu_64", os="linux")  # noqa: E731
        for done, leases, want in (("He conectado «Ubuntu» a la red NAT «ISO1» (antes estaba en NAT).", [None, None, "22.22.22.101"],
                                    "le ha dado la dirección 22.22.22.101"),
                                   ("He conectado «Ubuntu» a la red NAT «ISO1» (antes estaba en NAT).", [], "no ha pedido dirección en un minuto"),
                                   ("«Ubuntu» ya estaba en la red NAT «ISO1».", None, "ya estaba")):
            asked, m = [], ubuntu()
            seq = list(leases or [])
            self.net(attach_nat=lambda name, net, done=done: asked.append(("conecta", name, net)) or done,
                     has_lease=lambda name, net, seq=seq: asked.append(("mira", name, net)) or (seq.pop(0) if seq else None))
            with fake_screen({"a": DESK}), loop(code, {"Ubuntu": m}, ["Ana Pi"]) as run:
                start = run.clock.now
                run._main()
                took = run.clock.now - start
                self.assertEqual((run.status, run.failed, m.did), ("done", [], ["tecla return"]), want)
                self.assertIn(want, " ".join(e["msg"] for e in run.log), want)
                self.assertEqual(asked[0], ("conecta", "Ubuntu", "ISO1"))
                if leases is None:      # ya estaba: ni se espera ni se mira la dirección
                    self.assertEqual((len(asked), any("conecta" in n["msg"] for n in run.notes)), (1, False))
                else:
                    self.assertTrue(all(a == ("mira", "Ubuntu", "ISO1") for a in asked[1:]), want)
                    self.assertTrue(any("He conectado" in n["msg"] for n in run.notes), want)      # se repasa al final
                    self.assertGreaterEqual(took, 9 if leases[-1:] != [] else 60, want)
                    self.assertLess(took, 90, want)      # un minuto como mucho, no para siempre

    def test_connecta_xarxa_que_falla_o_en_este_ordenador_no_se_repite(self):
        calls = []

        def mal(name, net):
            calls.append(net)
            raise vm.VMError("En VirtualBox no hay ninguna red NAT «ISO9»: créala antes (paso xarxa_nat).")
        self.net(attach_nat=mal, has_lease=lambda *a: self.fail("sin conectar no se mira la dirección"))
        with fake_screen({"a": DESK}), loop('vm u "Ubuntu"\nconnecta_xarxa "ISO9"\ntecla "Return"',
                                            {"Ubuntu": FakeVM({"a": DESK}, {}, name="Ubuntu", os="linux")}, ["Ana Pi"]) as run:
            run._main()
            self.assertEqual((run.status, calls, [f["i"] for f in run.failed]), ("done", ["ISO9"], [1]))
            self.assertIn("créala antes", run.failed[0]["msg"])
        with loop('text "x"', {}) as run:
            run.cur = "pc:este"
            for step in (run.do_connecta_xarxa, run.do_connecta_pont):
                with self.assertRaises(core.NoRetry) as e:
                    step(["ISO1"], {"a": ["ISO1"]})
                self.assertIn("no este ordenador", str(e.exception))
        self.assertEqual(calls, ["ISO9"])      # en este ordenador no se ha tocado VirtualBox

    def test_connecta_pont_pasa_la_tarjeta_y_un_error_no_se_repite(self):
        for line, card, done, slept in (('connecta_pont', 1, "He pasado «Ubuntu» a adaptador puente con «eth0» (antes estaba en NAT).", True),
                                        ('connecta_pont 2', "2", "He pasado «Ubuntu» a adaptador puente con «eth0» (antes estaba en NAT).", True),
                                        ('connecta_pont', 1, "«Ubuntu» ya estaba en adaptador puente con «eth0».", False)):
            calls, m = [], FakeVM({"a": DESK}, {}, name="Ubuntu", ostype="Ubuntu_64", os="linux")
            self.net(attach_bridged=lambda name, c, done=done: calls.append((name, c)) or done)
            with fake_screen({"a": DESK}), loop(f'vm u "Ubuntu"\n{line}\ntecla "Return"', {"Ubuntu": m}, ["Ana Pi"]) as run:
                waited = []
                sleep, run.sleep = run.sleep, lambda s: (waited.append(s), sleep(s))
                run._main()
                self.assertEqual((run.status, run.failed, m.did, calls), ("done", [], ["tecla return"], [("Ubuntu", card)]), line)
                self.assertEqual(8 in waited, slept, line)      # tras cambiarla, unos segundos para que pida dirección
                self.assertEqual(any("adaptador puente" in n["msg"] for n in run.notes), slept, line)
        calls = []

        def mal(name, c):
            calls.append(c)
            raise vm.VMError("No he podido pasar «Ubuntu» a adaptador puente con «eth0»: está bloqueada.")
        self.net(attach_bridged=mal)
        with fake_screen({"a": DESK}), loop('vm u "Ubuntu"\nconnecta_pont\ntecla "Return"',
                                            {"Ubuntu": FakeVM({"a": DESK}, {}, name="Ubuntu", os="linux")}, ["Ana Pi"]) as run:
            run._main()
            self.assertEqual((run.status, calls, [f["i"] for f in run.failed]), ("done", [1], [1]))
            self.assertIn("está bloqueada", run.failed[0]["msg"])


class Dudosos(unittest.TestCase):
    """(R12, acuerdo A1) Un paso que se da por bueno SOLO porque lo dice la IA va aparte («sin comprobar»): ni cuenta
    como «ha salido bien con ayuda de la IA», ni se pierde. Caso real: «✓ Hecho · 14 de 14» con la calculadora abierta."""

    def test_doubt_va_aparte_una_vez_por_paso_y_no_cuenta_como_ayudado(self):
        with loop('text "Hola"\ntext "Adios"\ntext "Tres"', {}, onfail="ia") as run:
            run.done_steps, run._ai_calls, run.status = [0, 1, 2], {1: 2, 2: 1}, "done"
            self.assertEqual((run.state()["dudosos"], run.state()["ayudados"]), ([], [1, 2]))      # (sin dudas: lista vacía)
            run.doubt("No he podido comprobar «pkill»: la IA dice que ya está.", i=1)
            run.doubt("Otra vez lo mismo.", i=1)      # un solo apunte por paso
            run.i = 2
            run.doubt("No he podido comprobar «Calculadora»: la IA dice que ya está.")      # sin `i`: el paso de ahora
            st = run.state()
            self.assertEqual(st["dudosos"], [{"i": 1, "msg": "No he podido comprobar «pkill»: la IA dice que ya está."},
                                             {"i": 2, "msg": "No he podido comprobar «Calculadora»: la IA dice que ya está."}])
            self.assertEqual(st["ayudados"], [])
            self.assertEqual(st["notes"], [])      # ni un aviso: va aparte
            self.assertEqual([(e["i"], e["kind"]) for e in run.log], [(1, "dudoso"), (2, "dudoso")])
            run.failed = [{"i": 2, "msg": "No ha salido."}]      # si al final no sale, ya no es una duda: es un fallo
            self.assertEqual([d["i"] for d in run.state()["dudosos"]], [1])

    def test_el_registro_acaba_con_los_pasos_sin_comprobar(self):
        with loop('text "Hola"\ntext "Adios"', {}, onfail="ia") as run:
            run.status = "done"
            run.write_record()
            self.assertNotIn("SIN COMPROBAR", (run.outdir / "registro.txt").read_text(encoding="utf-8"))
            run.doubt("No he podido comprobar «x»: la IA dice que ya está.", i=1)
            run.write_record()
            text = (run.outdir / "registro.txt").read_text(encoding="utf-8")
        self.assertIn("      dudoso: No he podido comprobar «x»: la IA dice que ya está.", text)
        self.assertEqual(text.splitlines()[-1], "PASOS SIN COMPROBAR: 2")


class AvisosDeLaIA(unittest.TestCase):
    """(R7, MPR-6, acuerdo A9) Lo que pasa mientras se hace una acción que pidió la IA es interno: va al registro (y a
    «Ver detalles»), no a «Avisos para repasar». Salvo que quien avisa lo pida (`interno=False`) o sea otro hilo."""

    def test_aviso_durante_una_accion_de_la_ia_es_interno(self):
        run, _ = fake_run('text "Hola"', {"a": DESK}, {}, "ia")
        run.by_ai = True
        run.note("He hecho clic pero la pantalla no ha cambiado.")
        run.note("La máquina se ha quedado sin red: revísalo.", interno=False)      # (pide algo al alumno: sale)
        run.by_ai = False
        run.note("He hecho clic pero la pantalla no ha cambiado.")      # el mismo, en un clic del guion: sí sale
        self.assertEqual([n["msg"] for n in run.notes], ["La máquina se ha quedado sin red: revísalo.",
                                                        "He hecho clic pero la pantalla no ha cambiado."])
        self.assertEqual([e["kind"] for e in run.log], ["ia", "warn", "warn"])

    def test_el_aviso_de_otro_hilo_no_se_vuelve_interno(self):
        # el revisor va en su propio hilo: su «La IA cree que no ha salido» es para el alumno aunque la IA esté actuando
        run, _ = fake_run('text "Hola"', {"a": DESK}, {}, "ia")
        run.by_ai = True
        t = threading.Thread(target=lambda: run.note("La IA (Mía) cree que «Hola» no ha salido bien: no se ve."))
        t.start()
        t.join()
        run.by_ai = False
        self.assertEqual([n["msg"] for n in run.notes], ["La IA (Mía) cree que «Hola» no ha salido bien: no se ve."])


class LoQueVeLaVentana(unittest.TestCase):
    """(MPR-7) `state()`: lo interno va aparte (`internos`, las 80 últimas) y no se pierde en una práctica larga; y los
    avisos no se recortan a 40 (la tarjeta dice «…y N más» con la cuenta buena)."""

    def run_(self):
        run, _ = fake_run('text "Hola"', {"a": DESK}, {}, "ia")
        run.doc, run._mstate, run._ia_at, run._ia, run.verifier = {"id": "x"}, {}, 1e18, {}, None
        run.status, run.result, run.prompt, run.done_steps, run.failed = "done", None, None, [0], []
        return run

    def test_lo_interno_aparte_aunque_el_registro_sea_largo(self):
        run = self.run_()
        for n in range(30):
            run.note(f"IA (Mía): movimiento {n}", 0, interno=True)
        for n in range(250):
            run.say(f"linea {n}")
        st = run.state()
        self.assertEqual(sum(e["kind"] == "ia" for e in st["log"]), 0)      # el registro de la ventana va recortado…
        self.assertEqual([e["msg"] for e in st["internos"]], [f"IA (Mía): movimiento {n}" for n in range(30)])      # …esto no
        for n in range(100):
            run.note(f"IA (Mía): otro {n}", 0, interno=True)
        self.assertEqual(len(run.state()["internos"]), engine.INSIDE_MAX)
        self.assertEqual(run.state()["internos"][-1]["msg"], "IA (Mía): otro 99")

    def test_los_avisos_no_se_recortan_a_40(self):
        run = self.run_()
        for n in range(60):
            run.note(f"Aviso {n}", 0)
        self.assertEqual(len(run.state()["notes"]), 60)


class SinMarcas(unittest.TestCase):
    """(X1) La app no nombra ninguna marca: tras un fallo de la propia app, «Pásale registro.txt al Asistente»."""

    def test_ni_claude_ni_anthropic_en_los_textos_del_motor(self):
        for name in ("engine.py", "steps_term.py", "steps_gui.py", "web/app.js"):
            text = (Path(__file__).parent / name).read_text(encoding="utf-8").lower()
            for brand in ("claude", "anthropic", "cowork"):
                self.assertNotIn(brand, text, name)

    def test_un_fallo_de_la_app_manda_el_registro_al_asistente(self):
        def odd():
            if run.i == 1:
                raise RuntimeError("algo raro")
        with loop('text "Hola"\ntecla "a"', {"Kali": FakeVM({"a": DESK}, {}, name="Kali")}, ["Ana Pi"]) as run:
            run.review_pause = odd
            run._main()
        err = [e["msg"] for e in run.log if e["kind"] == "error"]
        self.assertTrue(any("Pásale registro.txt al Asistente (o a quien te ayude)." in m for m in err), err)


import json  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402

NODE = shutil.which("node")
APP = Path(__file__).parent
HARNESS = r"""
function node(tag) { return { tag, className: "", textContent: "", kids: [], append(...k) { this.kids.push(...k); },
  replaceChildren(...k) { this.kids = k; } }; }
globalThis.document = { createElement: node };
function el(tag, cls, text) {
  const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e;
}
let doc = DOC;
let run = RUN;
const boxes = { log: node("div") };
const $ = (id) => boxes[id];
SRC
const box = node("div");
WHAT;
const flat = (n) => ({ tag: n.tag, cls: n.className, text: n.textContent, kids: n.kids.map(flat) });
console.log(JSON.stringify(flat(box).kids));
"""


@unittest.skipUnless(NODE, "sin node no se puede probar la tarjeta final de app.js")
class TarjetaCodigo(unittest.TestCase):
    """La tarjeta final y el registro de la pestaña Código (`finalCard` y `renderLog` de web/app.js, los de verdad), con
    un DOM mínimo de mentira en node."""

    def js(self, run, steps, what="finalCard(box, run)", start="// ---------------------------------------------------------------- tarjeta final",
           end="function renderPrompt() {"):
        js = (APP / "web" / "app.js").read_text(encoding="utf-8")
        src = js[js.index(start):js.index(end)]
        code = (HARNESS.replace("SRC", src).replace("DOC", json.dumps({"steps": steps})).replace("RUN", json.dumps(run))
                .replace("WHAT", what))
        p = subprocess.run([NODE, "-e", code], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def texts(self, run, n=4):
        return [k["text"] for k in self.js({"result": "/x.docx", "failed": [], "notes": [], "ayudados": [], "log": [], **run},
                                           [{"fn": "executa", "a": ["x"]}] * n)]

    def test_r12_pasos_sin_comprobar_la_cabecera_no_es_verde(self):
        dud = [{"i": 12, "msg": "No he podido comprobar «pkill gnome-calculator»: la IA dice que ya está."}]
        t = self.texts({"dudosos": dud, "ayudados": [8, 10, 12]}, 14)
        self.assertEqual(t[0], "◐ Terminada, con 1 paso sin comprobar")
        self.assertIn("Paso 13: No he podido comprobar «pkill gnome-calculator»: la IA dice que ya está.", t)
        self.assertIn("Revisa esos pasos en la VM y las capturas del documento.", t)
        self.assertIn("2 pasos han necesitado ayuda de la IA y han salido bien", t)      # (el 13 no: no se sabe)
        dud.append({"i": 13, "msg": "No he podido comprobar «Calculadora»: la IA dice que ya está."})
        t = self.texts({"dudosos": dud, "failed": [{"i": 3, "msg": "no sale"}]}, 14)
        self.assertEqual(t[0], "◐ Terminada, con 1 paso(s) que no han salido y 2 pasos sin comprobar")
        self.assertEqual(self.texts({})[0], "✅ Práctica terminada")

    def test_x4_la_cabecera_cuenta_solo_los_que_fallaron_por_si_mismos(self):
        failed = [{"i": 1, "msg": "no sale"}, {"i": 2, "msg": "dependía del paso 2", "por": 1},
                  {"i": 3, "msg": "dependía del paso 2", "por": 1}]
        t = self.texts({"failed": failed})
        self.assertEqual(t[0], "✅ Práctica terminada, con 1 paso(s) que no han salido")
        self.assertIn("Paso 2: no sale, y por eso tampoco los pasos 3 y 4", t)      # los que dependían, aparte

    def test_mpr7_avisos_repetidos_por_paso_y_texto_y_de_un_paso_fallado_solo_lo_repetido(self):
        same = "He hecho clic pero la pantalla no ha cambiado."
        t = self.texts({"ayudados": [0], "notes": [{"i": 0, "msg": same}, {"i": 1, "msg": same}, {"i": 1, "msg": same}]})
        self.assertEqual([x for x in t if x.startswith(("Avisos", "·"))],
                         ["Avisos para repasar (2):", f"· Paso 1: {same}", f"· Paso 2: {same}"])      # el del paso 2 no se pierde
        uac = "He aceptado el aviso de administrador de Windows («Símbolo del sistema»)."
        t = self.texts({"failed": [{"i": 0, "msg": "No veo la terminal de administrador."}],
                        "notes": [{"i": 0, "msg": uac}, {"i": 0, "msg": "No veo la terminal de administrador."},
                                  {"i": 0, "msg": "La IA (Mía) cree que «cmd» no ha salido bien: no se ve."}]})
        self.assertEqual([x for x in t if x.startswith(("Avisos", "·"))], ["Avisos para repasar (1):", f"· Paso 1: {uac}"])

    def test_mpr7_mas_de_12_avisos_dice_cuantos_faltan_y_detalles_de_internos(self):
        notes = [{"i": n, "msg": f"Aviso distinto {n}"} for n in range(15)]
        kids = self.js({"result": "/x.docx", "failed": [], "notes": notes, "ayudados": [], "log": [],
                        "internos": [{"i": 0, "msg": "IA (Mía): clic en «Uno»", "kind": "ia"}]}, [{"fn": "executa", "a": ["x"]}] * 15)
        t = [k["text"] for k in kids]
        self.assertIn("Avisos para repasar (15):", t)
        self.assertEqual(sum(x.startswith("· Paso") for x in t), 12)
        self.assertIn("…y 3 más", t)
        self.assertEqual([k["text"] for k in kids[-1]["kids"]], ["Ver detalles", "Paso 1: IA (Mía): clic en «Uno»"])

    def test_x4_el_registro_de_codigo_no_pinta_las_ordenes_sueltas_del_asistente(self):
        log = [{"i": 3, "msg": "He ejecutado «ls».", "kind": "info"}]
        cut = dict(what="renderLog(); box.append(...boxes.log.kids)", start="function renderLog() {", end="async function pollRun() {")
        self.assertEqual(self.js({"doc": None, "log": log}, [], **cut), [])      # la mini-práctica de una orden: sin id
        self.assertEqual([k["text"] for k in self.js({"doc": "ISO-1", "log": log}, [], **cut)], ["4. He ejecutado «ls»."])


class SinAlumnoRun(engine.Run):
    """Como el `Run` del Asistente: `hazlo_tu` False (lo hace todo la app; solo las contraseñas son del alumno)."""
    hazlo_tu = False


class SinAlumno(unittest.TestCase):
    """(sin alumno) Con `hazlo_tu` False, lo que no es contraseña no espera al alumno: el motor lo intenta solo, espera un
    tiempo acotado (reloj de mentira) y el paso falla con una frase llana (`core.Stuck`). Con `hazlo_tu` True, como siempre."""

    def setUp(self):
        self.old_wake = fleet.wake
        fleet.wake = lambda m: m.did.append("despierta")
        # (sin máquinas en la VirtualBox de mentira: antes el desatasco se tragaba el cerrojo de la de verdad)
        import tempfile
        from testkit_vbox import VirtualBoxFalsa
        VirtualBoxFalsa(tempfile.mkdtemp()).instalar(self)

    def tearDown(self):
        fleet.wake = self.old_wake

    def guard(self, flow, *states, screens=None, setup=None, onfail="ask"):
        """guard() con `screen.state` contestando `states`. `flow` True = «Código» (con `onfail`: «ask», el de siempre;
        con «auto» o «ia», sin tarjeta, como el Asistente); False = Asistente. Devuelve (ejecutor, máquina, lo que da
        guard o la excepción, segundos de mentira que ha tardado)."""
        screens = screens or {"a": DESK, "b": DESK}
        run, m = fake_run('tecla "Return"', screens, {("a", "alumno"): "b"}, onfail=onfail if flow else "auto")
        if not flow:
            run.__class__ = SinAlumnoRun
        with testkit.clock() as c, fake_screen(screens), fixed_state(*states):
            run.sleep = c.sleep
            if setup:
                setup(run, m)
            t0 = c.now
            try:
                got = run.guard()
            except core.Stuck as e:
                got = e
        return run, m, got, c.now - t0

    def plain(self, e, *words):
        self.assertIsInstance(e, core.Stuck)
        for w in words:
            self.assertIn(w, str(e))
        self.assertNotIn('"', str(e))      # en llano: nada del código del guion

    def test_pantalla_negra(self):
        run, m, got, secs = self.guard(False, "off")
        self.plain(got, "sigue en negro", f"{engine.SOLO_OFF_SECS} s")
        # ni tarjeta ni teclas a ciegas: solo el desatasco, UNA Mayúsculas (no escribe nada) y otro barrido
        self.assertEqual((m.did, run.asked), (["despierta"] * 3 + ["tecla shift", "despierta"], []))
        self.assertTrue(engine.SOLO_OFF_SECS <= secs < engine.SOLO_OFF_SECS + 15, secs)
        run, m, got, secs = self.guard(False, "off", "off", "off", "off", "off", "desktop")      # vuelve sola: sigue
        self.assertEqual((got["state"]["kind"], run.asked), ("desktop", []))
        run, m, got, secs = self.guard(True, "off", "off", "off", "off", "desktop")      # «Código»: la despierta el desatasco
        self.assertEqual((got["state"]["kind"], run.asked), ("desktop", []))
        run, m, got, secs = self.guard(True, *("off",) * 9, "desktop")      # y si no, con «ask», la tarjeta de siempre
        self.assertEqual(run.asked, ["espera"])
        for onfail in ("auto", "ia"):      # (tarea 7) en «Código» con «auto» o «ia», como en el Asistente: sin tarjeta
            run, m, got, secs = self.guard(True, "off", onfail=onfail)
            self.plain(got, "sigue en negro")
            self.assertEqual(run.asked, [], onfail)

    def test_al_repetir_el_paso_no_se_vuelve_a_esperar(self):
        run, m = fake_run('tecla "Return"', {"a": DESK}, {})
        run.__class__ = SinAlumnoRun
        with testkit.clock() as c, fake_screen({"a": DESK}), fixed_state("off"):
            run.sleep = c.sleep
            self.assertRaises(core.Stuck, run.guard)
            t0 = c.now
            self.assertRaises(core.Stuck, run.guard)
            self.assertLess(c.now - t0, 10)

    def test_cortina_que_no_se_quita(self):
        run, m, got, secs = self.guard(False, "curtain")
        self.plain(got, "cortina", f"{engine.SOLO_CURTAIN_SECS} s")
        self.assertEqual((m.did, run.asked), (["clic nada"], []))
        run, m, got, secs = self.guard(True, "curtain", "curtain", "desktop")
        self.assertEqual(run.asked, ["espera"])
        for onfail in ("auto", "ia"):      # (tarea 7) en «Código» con «auto» o «ia»: sin tarjeta
            run, m, got, secs = self.guard(True, "curtain", onfail=onfail)
            self.plain(got, "cortina")
            self.assertEqual(run.asked, [], onfail)

    def test_aviso_de_administrador_que_no_se_acepta_solo(self):
        off = lambda run, m: run.settings.update(uac_auto=False)  # noqa: E731
        run, m, got, secs = self.guard(False, UAC, setup=off)
        self.plain(got, "permiso de administrador", "no lo acepto sola")
        self.assertEqual((m.did, run.asked), ([], []))      # el «Sí» no se pulsa si no toca (no se rebaja esa comprobación)
        self.assertTrue(engine.SOLO_UAC_SECS <= secs < engine.SOLO_UAC_SECS + 15, secs)
        run, m, got, secs = self.guard(True, UAC, "desktop", setup=off)
        self.assertEqual(run.asked, ["espera"])

    def test_aviso_de_administrador_que_sigue_tras_el_si(self):
        now = lambda run, m: setattr(m, "last_input", engine.time.time())  # noqa: E731
        run, m, got, secs = self.guard(False, UAC, setup=now)
        self.plain(got, "he pulsado «Sí» una vez")
        self.assertEqual(([d for d in m.did if d.startswith("clic")], run.asked), (["clic nada"], []))      # un solo clic
        run, m, got, secs = self.guard(True, *(UAC,) * 9, "desktop", setup=now)
        self.assertEqual(set(run.asked), {"espera"})      # (la prueba no cambia la pantalla al esperar)

    def test_programa_que_no_responde(self):
        busy = {"kind": "busy", "who": None, "why": "«Configuración» no responde: espero a que vuelva.", "yes": None,
                "field": None, "detail": {"wait": (600, 500), "program": "Configuración"}}
        run, m, got, secs = self.guard(False, busy, screens={"a": Mirar.HUNG})
        self.plain(got, "«Configuración»", "no responde", "he pulsado «Esperar»")
        self.assertEqual((m.did, run.asked), (["clic Esperar"], []))      # jamás «Forzar la salida»
        self.assertTrue(engine.BUSY_SECS + engine.SOLO_BUSY_SECS <= secs < engine.BUSY_SECS + engine.SOLO_BUSY_SECS + 15)
        run, m, got, secs = self.guard(True, *(busy,) * 40, "desktop", screens={"a": Mirar.HUNG})
        self.assertEqual(run.asked, ["espera"])
        for onfail in ("auto", "ia"):      # (tarea 7) en «Código» con «auto» o «ia»: sin tarjeta
            run, m, got, secs = self.guard(True, busy, screens={"a": Mirar.HUNG}, onfail=onfail)
            self.plain(got, "no responde")
            self.assertEqual(run.asked, [], onfail)

    def test_terminal_colgada(self):
        for flow, onfail in ((False, "auto"), (True, "ask"), (True, "auto"), (True, "ia")):
            run, m = fake_run('tecla "Return"', {"a": DESK}, {}, onfail=onfail)
            if not flow:
                run.__class__ = SinAlumnoRun
            run._felt_at = {"i": 0, "vid": "vm", "typed": 2, "live": False, "png": b"x"}
            with testkit.clock() as c, mock.patch.object(engine, "_moved", lambda a, b, box=None: False):
                run.sleep = c.sleep
                t0 = c.now
                if onfail == "ask":      # (en «Código», y el alumno ha pedido que se le pregunte)
                    run.hung()
                    self.assertEqual(run.asked, ["espera"])
                    continue
                with self.assertRaises(core.Stuck) as e:
                    run.hung()
                self.plain(e.exception, "parece colgada", f"{engine.SOLO_HUNG_SECS} s")
                self.assertEqual(run.asked, [])
                self.assertGreaterEqual(c.now - t0, engine.SOLO_HUNG_SECS)

    def test_en_la_practica_entera_el_paso_falla_en_llano_y_sigue(self):
        vm_ = FakeVM({"a": DESK}, {}, now="a", name="Ubuntu Server", ostype="Ubuntu_64", os="linux")
        code = 'vm u "Ubuntu Server"\ntecla "Return"'
        with fake_screen({"a": DESK}), loop(code, {"Ubuntu Server": vm_}, answers=["alumne"]) as run:
            run.hazlo_tu = False
            with fixed_state("off"):
                run._main()
        self.assertEqual([a[0] for a in run.asked if a[0] == "espera"], [])
        self.assertEqual(len(run.failed), 1)
        self.assertIn("sigue en negro", run.failed[0]["msg"])


ES = ["Primero compruebo los usuarios que existen en el servidor y miro a qué grupo pertenece cada uno de ellos.",
      "Después creo un grupo nuevo para los alumnos y añado a los usuarios, porque así los permisos se pueden dar a todos a la vez.",
      "También cambio el propietario de la carpeta y compruebo que el servicio sigue funcionando sin problemas."]
CA = ["Primer comprovo els usuaris que existeixen al servidor i miro a quin grup pertany cadascun d'ells.",
      "Després creo un grup nou per als alumnes i afegeixo els usuaris, perquè així els permisos es poden donar a tots alhora.",
      "També canvio el propietari de la carpeta i comprovo que el servei continua funcionant sense problemes."]
EN = ["First I check the users that exist on the server and look at the group each one of them belongs to.",
      "Then I create a new group for the students and add the users to it, so that the permissions are given to all of them.",
      "I also change the owner of the folder and check that the service is still running with no problems at all."]
PANTALLA = ["Permission denied", "active (running) since Mon 2026-12-21", "Failed to start the service: unit not found",
            "uid=1003(daw1) gid=1004(DAW) groups=1004(DAW),27(sudo)", "the file is not in the group and this is for the user"]


class IdiomaDelDocumento(unittest.TestCase):
    """El idioma de los rótulos del Word sale de la prosa del documento (`Run.doc_language` y `core.idioma_de_prosa`)."""

    def entradas(self, prosa, pantalla=()):
        out = [(0, "h", 1, "1 " + prosa[0][:20])]
        for n, t in enumerate(prosa):
            out += [(n * 3 + 1, "p", t)]
        for n, t in enumerate(pantalla):
            out += [(50 + n, "p", t), (51 + n, "img", "/x.png")]      # pies de captura: no cuentan
        return out

    def meta_enviada(self, entries, titol="Prova"):
        seen = {}

        def build(meta, entries, out_path, template=None):
            seen.update(meta)
            return out_path
        with loop('text "Hola"', {}, ["Ana Pi"]) as run:
            run.doc["titol"] = titol
            run.entries = entries
            with mock.patch.object(engine.report, "build", build):
                run.write_docx()
        return seen["idioma"]

    def test_cada_idioma(self):
        for prosa, want in ((ES, "es"), (CA, "ca"), (EN, "en")):
            self.assertEqual(self.meta_enviada(self.entradas(prosa)), want)

    def test_catalan_con_ordenes_y_salidas_en_ingles(self):
        entries = self.entradas(CA, PANTALLA)
        entries += [(90, "code", "sudo systemctl status ssh the and with of to is are"), (91, "note", " ".join(PANTALLA))]
        self.assertEqual(self.meta_enviada(entries), "ca")

    def test_los_pies_de_captura_no_cuentan(self):
        self.assertEqual(self.meta_enviada(self.entradas(CA[:1], PANTALLA * 4)), "ca")

    def test_dos_renglones_son_catalan(self):
        self.assertEqual(self.meta_enviada([(0, "h", 1, "1 Usuarios"), (1, "p", "Compruebo los usuarios.")]), "ca")

    def test_catalan_que_cita_castellano(self):
        entries = self.entradas(CA + ["La pantalla muestra: «los usuarios del grupo no pueden entrar sin permisos».",
                                      "Y también: «el archivo está dentro de la carpeta de este servicio»."])
        self.assertEqual(self.meta_enviada(entries), "ca")

    def test_el_titulo_de_la_practica_cuenta(self):
        entries = self.entradas(ES)[:-1]
        self.assertEqual(self.meta_enviada(entries, "Usuarios y permisos en el servidor, también sin contraseña"), "es")

    def test_detector_casos_limite(self):
        f = core.idioma_de_prosa
        self.assertEqual(f([]), "ca")
        self.assertEqual(f(None), "ca")
        self.assertEqual(f([""]), "ca")
        self.assertEqual(f(ES), "es")
        self.assertEqual(f(EN), "en")
        self.assertEqual(f(CA), "ca")
        self.assertEqual(f(ES[:1]), "ca")                      # un solo párrafo: sin texto de sobra
        self.assertEqual(f(ES + CA), "ca")                     # mezclado
        self.assertEqual(f(EN + CA), "ca")
        self.assertEqual(f(ES + EN), "ca")
        self.assertEqual(f(["Apache DHCP SSH " * 20]), "ca")   # solo nombres propios
        self.assertEqual(f(["12 34 56 " * 30]), "ca")          # solo números
        self.assertEqual(f([None, 7, ""] + ES), "es")          # lo que no es texto no estorba


class ResumenSinMezclas(unittest.TestCase):
    """(integridad, tarea 4) El resumen distingue siempre: hecho, hecho por otro camino, sin comprobar, no hecho (con su
    porqué) y «la revisora cree que no ha salido»; y el Word dice qué orden se tecleó corregida."""

    def test_cada_cosa_en_su_lista(self):
        class Rev:
            marks = {"0": ["FALLO", "sale un error"], "1": ["FALLO", "no existe"], "2": ["OK", ""]}
            off = False

            def summary(self):
                return ""
        with loop('executa "ls"\nexecuta "id"\nexecuta "pwd"\nexecuta "cat a"', {}) as run:
            run.verifier = Rev()
            run.done_steps = [0, 2, 3]
            run.failed = [{"i": 1, "msg": "no", "motivo": "orden_fallida"}]
            run._otro_camino = {3: ['executa "less a"']}
            run._ai_calls = {3: 1, 2: 1}
            run._corregidas = {2: "pwd"}
            st = run.state()
            self.assertEqual(st["otro_camino"], {"3": ['executa "less a"']})
            self.assertEqual(st["revisora_no"], [0])      # (el 1 ya es un no hecho: no se cuenta dos veces)
            self.assertEqual(run.helped(), [2])      # (el 3 es «por otro camino»: no se mezcla con los ayudados)
            run.write_record()
            text = (run.outdir / "registro.txt").read_text(encoding="utf-8")
            self.assertIn("LA REVISORA CREE QUE NO HA SALIDO: 1", text)
            self.assertIn("paso 1: sale un error", text)
            notes = [e for e in run.with_undone("es") if e[1] == "note"]
            self.assertIn((2, "note", "Paso 3: la orden estaba mal escrita; se ha tecleado corregida: «pwd»."), notes)
