"""Pruebas del desatasco sin IA (desatasco.py y su sitio en el motor): el motivo de cada fallo, los dos botones
arreglados, las recetas, dejar un paso para el final con su segunda vuelta, la página, los modos y la prueba guardián.
Con máquinas de mentira: ni red, ni VirtualBox, ni ventanas."""
import testkit  # noqa: F401  (lo primero: aísla los datos del alumno)
import inspect
import unittest
from unittest import mock

import core
import desatasco
import fleet
import recover
import tests_engine
import vm as vmlib
from testkit import FakeVM, box, fake_run, fake_screen, fixed_state, loop

DESK = [box("Papelera", 10, 10)]
LOCK = [box("alumne", 400, 300), box("Contraseña", 400, 340)]
ERRORS = ("error",)      # la tarjeta del FRENO y la de «Reintentar / Parar»
NO_ES_DE_LA_PERSONA = ("sin_terminal", "terminal_ocupada", "tapado", "sin_foco", "no_responde", "colgada", "negra", "vbox",
                       "no_encuentro", "orden_fallida")


def kali(screens=None, moves=None):
    return FakeVM(screens or {"a": DESK}, moves or {}, name="Kali", ostype="Debian_64", os="linux")


def cards(run, kinds=("error", "espera")):
    """Las tarjetas que ha visto el alumno, de esos tipos."""
    return [a for a in run.asked if (a[0] if isinstance(a, tuple) else a) in kinds]


class Motivo(unittest.TestCase):
    """Pieza 1: por qué no ha salido el paso."""

    def run_(self, line='tecla "Return"'):
        run, m = fake_run(line, {"a": DESK}, {})
        run.frozen = lambda: False
        return run, m

    def test_el_apuntado_gana(self):
        run, _ = self.run_()
        e = core.con_motivo(vmlib.VMError("No veo la ventana «Bloc de notas»."), "tapado")
        self.assertEqual(desatasco.motivo(run, e), "tapado")

    def test_se_deduce_de_la_pantalla(self):
        run, _ = self.run_()
        e = vmlib.VMError("algo raro")
        for kind, who, want in (("off", None, "negra"), ("busy", None, "no_responde"), ("lock", "student", "de_alumno")):
            run._looks = {"vm": {"state": {"kind": kind, "who": who}}}
            self.assertEqual(desatasco.motivo(run, e), want, kind)
        run._looks = {}
        run.frozen = lambda: True
        self.assertEqual(desatasco.motivo(run, e), "colgada")

    def test_se_deduce_de_la_frase(self):
        run, _ = self.run_()
        for text, want in (("No consigo abrir una terminal en la máquina.", "sin_terminal"),
                           ("He abierto la terminal (admin) en «PC-W11», pero no es la que pide el paso.", "sin_terminal"),
                           ("He tecleado «ls» y no ha salido en la terminal de «PC-W11»: el teclado no llega.", "sin_foco"),
                           ("La terminal sigue ocupada con otra orden.", "terminal_ocupada"),
                           ("«Configuración» no responde.", "no_responde"),
                           ("La pantalla está en negro.", "negra"),
                           ("Ponle a la máquina el ratón «Tableta USB» en VirtualBox.", "vbox"),
                           ("Escribe tú la contraseña.", "de_alumno"),
                           ("Delante está la terminal, no el Bloc de notas: no tecleo ahí.", "sin_foco"),
                           ("Algo tapa la ventana.", "tapado"),
                           ("bash: foo: command not found", "orden_fallida"),
                           ("No encuentro el texto «Red».", "no_encuentro"),
                           ("pues no", "")):
            self.assertEqual(desatasco.motivo(run, vmlib.VMError(text)), want, text)

    def test_los_fallos_de_mis_archivos_lo_llevan_apuntado(self):
        run, m = fake_run('clic_text "Red"', {"a": DESK}, {})
        run.frozen = lambda: False
        with fake_screen({"a": DESK}):
            with self.assertRaises(vmlib.VMError) as got:
                run.do_clic_text(["Red"], run.steps[0])
        self.assertEqual(core.motivo_de(got.exception), "no_encuentro")
        no = mock.patch.object(vmlib, "nat_network", lambda *a: (_ for _ in ()).throw(vmlib.VMError("No puedo crearla.")))
        with no, loop('xarxa_nat "ISO1" "22.22.22.0/24"\ntext "x"', {}, ["Ana Pi"]) as run:
            run._main()
        self.assertEqual([(f["i"], f["motivo"]) for f in run.failed], [(0, "vbox")])

    def test_en_llano(self):
        self.assertEqual(desatasco.en_llano("negra"), "la pantalla de la máquina estaba en negro")
        self.assertEqual(desatasco.en_llano(""), "")
        self.assertEqual(set(desatasco.EN_LLANO), set(core.MOTIVOS))      # todos los motivos, dichos en llano


class Botones(unittest.TestCase):
    """Pieza 2: «Ya lo he hecho yo, seguir» en el FRENO y «Reintentar» en la tarjeta del paso."""

    def test_ya_lo_he_hecho_yo_cuenta_el_paso_como_hecho(self):
        with fake_screen({"a": DESK}), loop('tecla "a"\ntecla "b"\ntecla "c"\ntecla "d"', {"Kali": kali()},
                                            ["Ana Pi", "skip"]) as run:
            def tecla(a, st):
                if a[0] in "abc":
                    raise core.con_motivo(core.NoRetry("Escribe tú la contraseña."), "de_alumno")
            run.do_tecla = tecla
            run._main()
            self.assertEqual(run.status, "done")
            self.assertIn("«Ya lo he hecho yo, seguir» lo cuenta como hecho", cards(run, ERRORS)[0][1])
            self.assertEqual([f["i"] for f in run.failed], [0, 1])      # el 3, ya no: lo ha hecho el alumno
            self.assertIn(2, run.done_steps)

    def test_reintentar_vuelve_a_empezar_la_escalera(self):
        looks = []
        with fake_screen({"a": DESK}), loop('tecla "a"', {"Kali": kali()}, ["Ana Pi", "retry", "stop"], onfail="ask") as run:
            def tecla(a, st):
                raise vmlib.VMError("pues no")
            run.do_tecla = tecla
            real = run.say
            run.say = lambda msg, kind="info": (looks.append(msg) if "Vuelvo a mirar" in msg else None, real(msg, kind))[1]
            run._main()
        self.assertEqual(run.status, "stopped")
        self.assertEqual(len(looks), 2)      # la segunda mirada, otra vez: la escalera desde el principio

    def test_reintentar_vuelve_a_pasar_por_el_desatasco(self):
        recipes = []
        with fake_screen({"a": DESK}), loop('tecla "a"', {"Kali": kali()}, ["Ana Pi", "retry", "retry", "stop"],
                                            onfail="ask") as run:
            run.do_tecla = lambda a, st: (_ for _ in ()).throw(core.con_motivo(vmlib.VMError("No veo la ventana."), "sin_foco"))
            run._receta_sin_foco = lambda *a: recipes.append(1) or ""
            run.ai_help = lambda *a: False
            run.ai_last = lambda *a: False
            run._main()
        self.assertEqual((run.status, len(cards(run, ERRORS)), len(recipes)), ("stopped", 3, 3))      # una por tarjeta


class Recetas(unittest.TestCase):
    """Pieza 3: mirar otra vez y aplicar la receta del motivo."""

    def setUp(self):
        self.old_wake = fleet.wake
        fleet.wake = lambda m: m.did.append("despierta")

    def tearDown(self):
        fleet.wake = self.old_wake

    def run_(self, line='tecla "Return"', screens=None, moves=None):
        run, m = fake_run(line, screens or {"a": DESK, "b": DESK + [box("hola", 10, 300)]}, moves or {})
        run.frozen = lambda: False
        run.after_input = lambda *a, **k: m.screenshot()
        run.settle = lambda *a, **k: None
        return run, m

    def test_pantalla_negra_mayusculas_y_otra_mirada(self):
        run, m = self.run_()
        with testkit.clock() as c, fake_screen({"a": DESK}), fixed_state("off", "desktop"):
            run.sleep = c.sleep
            self.assertEqual(run.desatascar(0, vmlib.VMError("x"), [], "negra"), "retry")
        self.assertEqual(m.did, ["tecla shift", "despierta"])      # una sola tecla, que no escribe nada

    def test_una_pasada_por_paso_y_motivo_y_nunca_dentro_de_otra(self):
        run, m = self.run_()
        with testkit.clock() as c, fake_screen({"a": DESK}), fixed_state("off"):
            run.sleep = c.sleep
            t0 = c.now
            self.assertEqual(run.desatascar(0, None, [], "negra"), "")
            self.assertLessEqual(c.now - t0, desatasco.PASADA_SECS)
            self.assertEqual(run.desatascar(0, None, [], "negra"), "")      # la segunda, nada
            self.assertEqual(m.did.count("tecla shift"), 1)
            run._desatascando = True
            self.assertEqual(run.desatascar(1, None, [], "negra"), "")      # dentro de otra pasada, nada
        self.assertEqual(m.did.count("tecla shift"), 1)
        self.assertEqual(run.desatascar(2, None, [], "de_alumno"), "")      # lo de la persona, nunca

    def test_no_responde_espera_acotada(self):
        run, m = self.run_()
        with testkit.clock() as c, fake_screen({"a": DESK}), fixed_state({"kind": "busy", "who": None}):
            run.sleep = c.sleep
            t0 = c.now
            self.assertEqual(run.desatascar(0, None, [], "no_responde"), "")
            self.assertLessEqual(c.now - t0, desatasco.ESPERA_SECS + 2)
        self.assertEqual(m.did, [])      # ni «Forzar la salida» ni nada: solo esperar

    def ocupada(self, line, sent, last="alumne@srv01:~$ "):
        run, m = self.run_(line)
        run.terms = {"vm": {"box": (0, 0, 800, 600), "sent": sent}}
        run._scan = lambda png: ((0, 0, 800, 600), [{"text": last}], None)
        run.after_input = lambda *a, **k: None
        with testkit.clock() as c, fake_screen({"a": DESK}):
            run.sleep = c.sleep
            got = run.desatascar(0, None, [], "terminal_ocupada")
        return got, m.did

    def test_terminal_ocupada_ctrl_c_solo_a_lo_suyo_y_si_se_puede_repetir(self):
        self.assertEqual(self.ocupada('executa "ping -c 4 10.0.2.2"', "ping -c 4 10.0.2.2"), ("retry", ["tecla ctrl+c"]))
        got, did = self.ocupada('executa "ping -c 4 10.0.2.2"', "top")      # no la lanzó este paso: no se corta
        self.assertNotIn("tecla ctrl+c", did)
        got, did = self.ocupada('executa "rm -r carpeta"', "rm -r carpeta")      # repetirla no es seguro: no se corta
        self.assertNotIn("tecla ctrl+c", did)
        self.assertEqual(self.ocupada('executa "man ls"', "man ls", last="(END)"), ("retry", ["tecla q"]))      # paginador

    def test_sin_terminal_exit_ya_hecho_y_bloqueo_es_de_la_persona(self):
        run, m = self.run_('executa "exit"')
        run._scan = lambda png: (None, [], None)
        with fake_screen({"a": DESK}):
            self.assertEqual(run.desatascar(0, None, [], "sin_terminal"), "hecho")
        run, m = self.run_('executa "ls"', screens={"a": LOCK, "alumno": DESK}, moves={("a", "alumno"): "alumno"})
        m.moves = {("a", "alumno"): "alumno"}
        with fake_screen({"a": LOCK, "alumno": DESK}):
            self.assertEqual(run.desatascar(0, None, [], "sin_terminal"), "retry")
        self.assertEqual(run.asked, ["espera"])      # la tarjeta de sesión de siempre: la contraseña la escribe la persona
        self.assertNotIn("tecla", " ".join(m.did))

    def test_sin_foco_trae_delante_la_ventana_del_paso(self):
        run, m = self.run_('dins "Bloc de notas" tecla "a"')
        run.win = "Bloc de notas"
        with fake_screen({"a": DESK}), mock.patch.object(recover, "_win_box", lambda png, items, t: (100, 290, 500, 600)), \
                mock.patch.object(recover, "_win_front", lambda png, items, t: False):
            self.assertEqual(run.desatascar(0, None, [], "sin_foco"), "retry")
        self.assertEqual(m.pointer, (300, 298))      # en su barra de título

    def test_tapado_escape_solo_si_puede_tapar(self):
        screens = {"a": DESK + [box("Menú", 300, 300)], "b": DESK}
        run, m = self.run_(screens=screens, moves={("a", "tecla escape"): "b"})
        run.escape_risk = lambda items, win: ""
        run.students_screen = lambda items, st: False
        run._snaps = lambda: {}
        with fake_screen(screens):
            self.assertEqual(run.desatascar(0, None, [], "tapado"), "retry")
        self.assertEqual(m.did, ["tecla escape"])
        run, m = self.run_(screens=screens, moves={("a", "tecla escape"): "b"})
        run.escape_risk = lambda items, win: "es un diálogo con botones"
        run.students_screen = lambda items, st: False
        run._snaps = lambda: {}
        with fake_screen(screens):
            self.assertEqual(run.desatascar(0, None, [], "tapado"), "")
        self.assertEqual(m.did, [])      # nada de Escape sobre lo que puede ser del alumno

    def test_solo_mirar_desde_una_tarjeta_no_gasta_la_receta(self):
        run, m = self.run_()
        calls = []
        run._receta_tapado = lambda i, e, mirar: calls.append(mirar is not None) or ""
        run.desatascar(0, None, [], "tapado", mirar=lambda: False)      # (la tarjeta de rectificar que espera)
        run.desatascar(0, None, [], "tapado")      # (el paso falla por eso: la receta de verdad, también)
        run.desatascar(0, None, [], "tapado")      # (y una sola vez)
        self.assertEqual(calls, [True, False])

    def test_la_espera_cabe_en_la_pasada(self):
        run, m = self.run_()
        with testkit.clock() as c:
            run.sleep = c.sleep
            run._desatasco_fin = c.now + 5      # (a la pasada le quedan 5 s)
            t0 = c.now
            self.assertFalse(run._mira_otra_vez(lambda: False, 30))
            self.assertLessEqual(c.now - t0, 7)

    def test_un_fallo_dentro_no_se_le_ensena_crudo_al_alumno(self):
        run, m = self.run_()
        run._receta_tapado = lambda *a: {}["boom"]
        self.assertEqual(run.desatascar(0, None, [], "tapado"), "")
        said = [e for e in run.log if "desatascarlo" in e["msg"]]
        self.assertEqual([e["msg"] for e in said], ["No he podido desatascarlo: sigo con lo de siempre."])
        self.assertTrue(any("KeyError" in e["msg"] and e["kind"] == "ia" for e in run.log))      # (el detalle, interno)

    def test_ninguna_receta_manda_repetir_una_respuesta_ya_tecleada(self):
        # aunque la receta diga «repite el paso» (la pantalla ha cambiado), un `escriu` o una tecla que ya han tecleado no
        # se repiten: caerían en otra pregunta. Una orden sí puede repetirse, y lo que no llegó a teclearse, también.
        for line, mot, want in (('escriu "Secreta-99"', "terminal_ocupada", ""), ('tecla "Return"', "terminal_ocupada", ""),
                                ('tecleja "hola"', "no_responde", ""), ('escriu "Secreta-99"', "sin_foco", "retry"),
                                ('executa "ls"', "terminal_ocupada", "retry")):
            run, m = self.run_(line)
            for name in ("terminal_ocupada", "no_responde", "sin_foco"):
                setattr(run, "_receta_" + name, lambda i, e, mirar: "retry")
            e = core.con_motivo(core.NoRetry("Pregunta otra cosa y el guion no contesta."), mot)
            self.assertEqual(run.desatascar(0, e, []), want, (line, mot))
        # desde una tarjeta de espera (antes de que el paso teclee nada: sin fallo del paso) la receta sigue valiendo
        run, m = self.run_('tecla "Return"')
        run._receta_no_responde = lambda i, e, mirar: "retry"
        self.assertEqual(run.desatascar(0, None, [], "no_responde"), "retry")

    def test_virtualbox_es_un_enganche_que_no_hace_nada(self):
        run, m = self.run_()
        self.assertEqual(run.desatascar(0, None, [], "colgada"), "")
        self.assertEqual(run.desatascar(0, None, [], "vbox"), "")
        self.assertEqual(m.did, [])
        self.assertNotIn("vboxmanage", inspect.getsource(desatasco).lower())

    def test_en_la_escalera_va_tras_la_segunda_mirada_y_antes_de_lo_recordado(self):
        run, m = self.run_()
        calls = []
        run.desatascar = lambda i, e, tried: calls.append(i) or "retry"
        run.remembered = lambda *a: self.fail("lo recordado va después")
        with fake_screen({"a": DESK}):
            self.assertEqual(run.rescue_order(0, vmlib.VMError("x"), []), "retry")      # la segunda mirada, antes
            self.assertEqual(calls, [])
            self.assertEqual(run.rescue_order(0, vmlib.VMError("x"), ["(segunda mirada)"]), "retry")
        self.assertEqual(calls, [0])

    def test_antes_de_las_tarjetas_que_piden_trabajo_manual(self):
        run, m = self.run_()
        calls = []
        run.desatascar_aqui = lambda mot, mirar=None: calls.append(mot) or True
        self.assertLess(run._wait_card("Cierra tú la ventana.", lambda: False, solo=True), 1)      # rectificar
        self.assertEqual((calls, run.asked), (["tapado"], []))
        run._wait_card("¿Guardas los cambios?", lambda: True, solo=True, decide=True)      # la decisión es del alumno
        self.assertEqual((calls, run.asked), (["tapado"], ["espera"]))
        run.desatascar = lambda i, e, tried, mot=None: "retry"      # «esto tienes que hacerlo tú» (recover.ai_last)
        run._err_now = core.con_motivo(vmlib.VMError("x"), "sin_foco")
        run._student_hint = None
        with fake_screen({"a": DESK}):
            self.assertTrue(run.ai_last(0, [recover._ASKED]))      # (la IA le pidió algo al alumno)


class Aparcar(unittest.TestCase):
    """Pieza 4: lo que no sale se deja para el final; la práctica sigue; UNA segunda vuelta."""

    CODE = 'titol "Uno"\ntecla "a"\ntecla "b"\ntitol "Dos"\ntecla "c"\ntext "fin"'

    def practice(self, tecla, code=None, onfail="auto", answers=("Ana Pi",)):
        with fake_screen({"a": DESK}), loop(code or self.CODE, {"Kali": kali()}, list(answers), onfail=onfail) as run:
            run.do_tecla = lambda a, st: tecla(run, a[0])
            run.ai_help = lambda *a: False
            run.ai_last = lambda *a: False
            run._main()
        return run

    def test_se_deja_para_el_final_y_sale_en_la_segunda_vuelta(self):
        tries = []

        def tecla(run, k):
            tries.append(k)
            run.entries.append((run.i, "p", k))
            if k == "a" and "c" not in tries:      # la máquina se desatasca sola más tarde
                raise core.con_motivo(vmlib.VMError("La ventana no estaba delante."), "sin_foco")
        run = self.practice(tecla)
        self.assertEqual(run.status, "done")
        self.assertEqual(run.failed, [])
        self.assertEqual([k for k in tries if k != "a"][:1], ["c"])      # «c» (otro apartado) no espera a «a»
        self.assertLess(tries.index("c"), tries.index("b"))      # «b» (detrás de «a») espera con él
        self.assertEqual(cards(run), [])
        steps = [e[0] for e in run.entries]
        self.assertEqual(steps, sorted(steps))      # lo de la segunda vuelta, en su sitio del documento
        self.assertTrue(any("Segunda vuelta" in e["msg"] for e in run.log))

    def test_lo_que_sigue_sin_salir_queda_dicho_con_su_porque(self):
        def tecla(run, k):
            if k == "a":
                raise core.con_motivo(vmlib.VMError("No veo la ventana."), "sin_foco")
        run = self.practice(tecla)
        self.assertEqual((run.status, [f["i"] for f in run.failed]), ("done", [1, 2]))
        f = run.failed[0]
        self.assertEqual((f["porque"], f.get("otra_vez")), ("la ventana del paso no estaba delante", True))
        self.assertEqual(run.failed[1]["por"], 1)      # («b» va detrás de «a»: tampoco, y se dice por qué)
        self.assertEqual(cards(run), [])
        notes = [e for e in run.with_undone("es") if e[1] == "note"]
        self.assertEqual(notes, [(1, "note", "Paso 2 sin hacer: la ventana del paso no estaba delante."),
                                 (2, "note", "Paso 3 sin hacer: no lo hago: va detrás del paso 2, que sigue sin salir, y "
                                             "teclearía donde no toca.")])
        self.assertEqual(run.entries, [e for e in run.entries if e[1] != "note"])      # (las entradas no cambian)
        self.assertEqual(run.pendientes(), [])

    def test_una_sola_segunda_vuelta(self):
        n = []

        def tecla(run, k):
            if k == "a":
                n.append(run.vuelta())
                raise core.con_motivo(vmlib.VMError("No veo la ventana."), "sin_foco")
        run = self.practice(tecla)
        self.assertEqual(sorted(set(n)), [0, 2])
        run.segunda_vuelta()      # otra llamada: nada
        self.assertEqual(sorted(set(n)), [0, 2])

    def test_la_orden_ya_tecleada_que_no_se_puede_repetir_no_se_repite(self):
        runs = []
        code = 'titol "Uno"\nexecuta "rm -r carpeta"\ntext "fin"'
        with fake_screen({"a": DESK}), loop(code, {"Kali": kali()}, ["Ana Pi"]) as run:
            def executa(a, st):
                runs.append(run.vuelta())
                raise core.con_motivo(vmlib.VMError("La terminal sigue ocupada."), "terminal_ocupada")
            run.do_executa = executa
            run._main()
        self.assertEqual(sorted(set(runs)), [0])
        self.assertIn("No lo repito al final", run.failed[0]["msg"])

    def test_en_la_segunda_vuelta_lo_de_detras_espera_al_que_sigue_sin_salir(self):
        calls = []
        code = 'titol "Uno"\nclic_text "Campo"\ntecleja "hola"\ntecla "Return"\ntitol "Dos"\ntecla "c"'
        with fake_screen({"a": DESK}), loop(code, {"Kali": kali()}, ["Ana Pi"]) as run:
            def clic(a, st):
                calls.append(("clic", run.vuelta()))
                raise core.con_motivo(vmlib.VMError("No veo la ventana."), "sin_foco")
            run.do_clic_text = clic
            run.do_tecleja = lambda a, st: calls.append(("tecleja", run.vuelta()))
            run.do_tecla = lambda a, st: calls.append((a[0], run.vuelta()))
            run.ai_help = lambda *a: False
            run.ai_last = lambda *a: False
            run._main()
        self.assertNotIn(("tecleja", 2), calls)      # no se teclea donde no toca
        self.assertNotIn(("Return", 2), calls)
        self.assertEqual([(f["i"], f.get("por")) for f in run.failed], [(1, None), (2, 1), (3, 1)])
        self.assertTrue(any("han salido 0 de 3" in e["msg"] for e in run.log))

    def test_una_respuesta_ya_tecleada_ni_se_deja_para_el_final_ni_se_repite(self):
        # Un `escriu` que YA ha tecleado y falla después (la orden pregunta otra cosa): repetirlo al final escribiría la
        # respuesta (una contraseña) en lo que hubiera entonces en la pantalla, a la vista. Ni se aparca ni se repite.
        # Si no llegó a teclearse (el teclado no llegaba a la ventana), sí se deja para el final, como cualquier otro.
        for mot, vueltas, aparcado in (("terminal_ocupada", [0], False), ("sin_foco", [0, 2], True)):
            calls = []
            code = 'titol "Uno"\nescriu "Secreta-99"\ntitol "Dos"\ntext "fin"'
            with fake_screen({"a": DESK}), loop(code, {"Kali": kali()}, ["Ana Pi"]) as run:
                def escriu(a, st, mot=mot, run=run, calls=calls):
                    calls.append(run.vuelta())
                    raise core.con_motivo(core.NoRetry("Pregunta otra cosa y el guion no contesta."), mot)
                run.do_escriu = escriu
                run.desatascar = lambda *a, **k: ""      # (aquí no se prueban las recetas)
                run.ai_help = lambda *a: False
                run.ai_last = lambda *a: False
                run._main()
            self.assertEqual(sorted(set(calls)), vueltas, mot)
            self.assertEqual([f["i"] for f in run.failed], [1], mot)
            dejado = any("Lo dejo para el final" in str(x.get("msg")) for x in run.log)
            self.assertEqual(dejado, aparcado, mot)
            self.assertEqual(bool(run.failed[0].get("otra_vez")), aparcado, mot)

    def test_si_el_pendiente_no_se_puede_repetir_lo_de_detras_no_teclea_a_ciegas(self):
        calls = []
        code = 'titol "Uno"\nexecuta "useradd bob"\nescriu "s"\nexecuta "id bob"\ntitol "Dos"\ntecla "c"'
        with fake_screen({"a": DESK}), loop(code, {"Kali": kali()}, ["Ana Pi"]) as run:
            def executa(a, st):
                calls.append((a[0], run.vuelta()))
                if a[0] == "useradd bob":
                    raise core.con_motivo(vmlib.VMError("La terminal sigue ocupada."), "terminal_ocupada")
            run.do_executa = executa
            run.do_escriu = lambda a, st: calls.append(("escriu", run.vuelta()))
            run.do_tecla = lambda a, st: None
            run.ai_help = lambda *a: False
            run.ai_last = lambda *a: False
            run._main()
        # la respuesta a la pregunta de useradd, no (en la terminal sería otra orden); la orden que mira, sí, como siempre
        self.assertEqual([c for c in calls if c[1] == 2], [("id bob", 2)])
        self.assertEqual([(f["i"], f.get("por")) for f in run.failed], [(1, None), (2, 1)])

    def test_la_orden_que_colgo_la_maquina_no_se_vuelve_a_teclear(self):
        calls = []
        code = 'titol "Uno"\nexecuta "useradd bob"\ntitol "Dos"\ntecla "c"'
        with fake_screen({"a": DESK}), loop(code, {"Kali": kali()}, ["Ana Pi"]) as run:
            def executa(a, st):
                calls.append(run.vuelta())
                raise core.con_motivo(core.Stuck("La máquina «Kali» parece colgada."), "colgada")
            run.do_executa = executa
            run.do_tecla = lambda a, st: None
            run.ai_help = lambda *a: False
            run.ai_last = lambda *a: False
            run._main()
        self.assertNotIn(2, calls)      # (ya se tecleó: una máquina que vuelve la ejecutaría otra vez)
        self.assertIn("No lo repito al final", run.failed[0]["msg"])

    def test_la_orden_que_no_llego_a_teclearse_si_se_repite_al_final(self):
        calls = []
        code = 'titol "Uno"\nexecuta "useradd bob"\ntitol "Dos"\ntecla "c"'
        with fake_screen({"a": DESK}), loop(code, {"Kali": kali()}, ["Ana Pi"]) as run:
            def executa(a, st):
                calls.append(run.vuelta())
                if not run.vuelta():
                    raise core.con_motivo(vmlib.VMError("No he conseguido abrir una terminal."), "sin_terminal")
            run.do_executa = executa
            run.do_tecla = lambda a, st: None
            run.ai_help = lambda *a: False
            run.ai_last = lambda *a: False
            run._main()
        self.assertEqual((calls[-1], run.failed), (2, []))

    def test_si_se_para_antes_de_la_segunda_vuelta_lo_dejado_queda_sin_hacer(self):
        import herramientas
        code = 'titol "Uno"\ntecla "a"\ntecla "b"\ntitol "Dos"\ntecla "c"\ntecla "d"'

        def tecla(run, k):
            if k == "a":
                raise core.con_motivo(vmlib.VMError("No veo la ventana."), "sin_foco")
            if k == "d":
                raise core.Stopped()
        run = self.practice(tecla, code)
        self.assertEqual(run.status, "stopped")
        self.assertEqual(run.pendientes(), [])
        self.assertEqual([(f["i"], f.get("por")) for f in run.failed], [(1, None), (2, 1)])
        self.assertIn("No he llegado a volver a este paso", run.failed[0]["msg"])
        self.assertEqual([e[0] for e in run.with_undone("es") if e[1] == "note"], [1, 2])      # (el Word lo dice)
        got = herramientas.resumen_ejecucion(run)      # (el Asistente no los cuenta como hechos)
        self.assertEqual(sorted(f["paso"] for f in got["fallidos"]), [2, 3])

    def test_rectificar_en_la_segunda_vuelta_no_borra_lo_de_despues(self):
        snap = {}
        code = 'titol "Uno"\ntecla "a"\ntecla "b"\ntitol "Dos"\ntecla "c"\ntecla "d"'

        def tecla(run, k):
            run.entries.append((run.i, "p", k))
            if k == "a" and not run.vuelta():
                raise core.con_motivo(vmlib.VMError("No veo la ventana."), "sin_foco")
            if k == "a":      # (lo que hace `rect_rewind` con una rectificación abierta sobre este paso)
                before = sorted(run.done_steps), [e for e in run.entries if e[0] > 2]
                run._back_to(run.i, run.i)
                snap["got"] = (before, (sorted(run.done_steps), [e for e in run.entries if e[0] > 2]))
        self.practice(tecla, code)
        before, after = snap["got"]
        self.assertEqual(after, before)
        self.assertEqual(before[0], [0, 3, 4, 5])

    def test_la_foto_del_fallo_se_quita_si_sale_al_final(self):
        seen = []

        def tecla(run, k):
            seen.append(sorted(f.name for f in run.outdir.glob("fallo-*.png")))
            if k == "a" and not run.vuelta():
                raise core.con_motivo(vmlib.VMError("No veo la ventana."), "sin_foco")
        run = self.practice(tecla)
        self.assertIn(["fallo-paso-2.png"], seen)      # (la que guarda `give_up` al dejarlo para el final)
        self.assertEqual((run.failed, list(run.outdir.glob("fallo-*.png"))), ([], []))

    def test_en_la_segunda_vuelta_lo_pendiente_no_incluye_lo_ya_hecho(self):
        seen = []

        def tecla(run, k):
            if run.vuelta() == 2 and k == "b":
                seen.append([p["i"] for p in run.pendientes()])
            if k == "a" and not run.vuelta():
                raise core.con_motivo(vmlib.VMError("No veo la ventana."), "sin_foco")
        self.practice(tecla)
        self.assertEqual(seen, [[2]])      # («a» ya ha salido; queda «b»)

    def test_con_ask_no_se_deja_nada_para_el_final(self):
        def tecla(run, k):
            if k == "a":
                raise core.con_motivo(vmlib.VMError("No veo la ventana."), "sin_foco")
        run = self.practice(tecla, onfail="ask", answers=("Ana Pi", "skip"))
        self.assertEqual(run.__dict__.get("_aparcados"), None)
        self.assertEqual(len(cards(run, ERRORS)), 1)      # su tarjeta, como siempre…

    def test_con_ask_la_tarjeta_sale_despues_de_desatascar(self):
        order = []
        with fake_screen({"a": DESK}), loop('tecla "a"', {"Kali": kali()}, ["Ana Pi", "skip"], onfail="ask") as run:
            run.do_tecla = lambda a, st: (_ for _ in ()).throw(core.con_motivo(vmlib.VMError("x"), "sin_foco"))
            real_d, real_ask = run.desatascar, run.ask
            run.desatascar = lambda *a, **k: (order.append("desatascar"), real_d(*a, **k))[1]
            run.ask = lambda kind, *a, **k: (order.append(kind), real_ask(kind, *a, **k))[1]
            run._main()
        self.assertLess(order.index("desatascar"), order.index("error"))      # …después de la fase automática

    def test_el_registro_dice_lo_no_hecho(self):
        def tecla(run, k):
            if k == "a":
                raise core.con_motivo(vmlib.VMError("No veo la ventana."), "sin_foco")
        run = self.practice(tecla)
        text = "\n".join(p.read_text(encoding="utf-8") for p in run.outdir.glob("*.txt"))
        if not text:      # (el registro puede tener otro nombre: se busca el que tiene la lista)
            text = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in run.outdir.rglob("*") if p.is_file()
                             and p.suffix in (".txt", ".log", ".md"))
        self.assertIn("paso 2: No veo la ventana.", text)
        self.assertIn("por qué: la ventana del paso no estaba delante", text)


class Guardian(unittest.TestCase):
    """Pieza 7: con «auto» y con «ia», en «Código» y en el Asistente, ningún fallo que no sea de la persona deja una
    tarjeta ni al alumno esperando; lo que sí es de la persona, su tarjeta (en «Código»)."""

    def setUp(self):
        self.old_wake = fleet.wake
        fleet.wake = lambda m: m.did.append("despierta")

    def tearDown(self):
        fleet.wake = self.old_wake

    def go(self, mot, onfail, flow):
        code = 'titol "Uno"\ntecla "a"\ntecla "b"\ntecla "c"\ntecla "d"\ntext "fin"'
        with fake_screen({"a": DESK}), loop(code, {"Kali": kali()}, ["Ana Pi"], onfail=onfail) as run:
            if not flow:
                run.hazlo_tu = False
            run.do_tecla = lambda a, st: (_ for _ in ()).throw(core.con_motivo(vmlib.VMError("pues no"), mot))
            run.ai_help = lambda *a: False
            run._main()
        return run

    def test_la_maquina_colgada_de_verdad_no_espera_a_nadie(self):
        # (con `frozen` de verdad: lo tecleado en el paso 2 no ha salido dos veces y nada ha cambiado la pantalla)
        for onfail in ("auto", "ia", "ask"):
            for flow in (True, False):
                with self.subTest(onfail=onfail, codigo=flow), fake_screen({"a": DESK}), \
                        loop('titol "Uno"\ntecla "a"\ntecla "b"\ntext "fin"', {"Kali": kali()}, ["Ana Pi", "skip", "skip"],
                             onfail=onfail, student=lambda r, p: r.stop()) as run:
                    if not flow:
                        run.hazlo_tu = False
                    run.do_tecla = lambda a, st: (_ for _ in ()).throw(vmlib.VMError("pues no"))
                    run.ai_help = lambda *a: False
                    run._felt_at = {"i": 1, "vid": "vm", "typed": 2, "live": False, "png": None}
                    run._main()
                    if onfail == "ask":      # (el alumno ha pedido que se le pregunte: en «Código», su tarjeta)
                        self.assertEqual(bool([c for c in cards(run, ("espera",)) if "parece colgada" in c[1]]), flow)
                        continue
                    self.assertEqual((run.status, cards(run)), ("done", []))
                    self.assertEqual(run.failed[0]["motivo"], "colgada")

    def test_nada_que_no_sea_de_la_persona_para_la_practica(self):
        for mot in NO_ES_DE_LA_PERSONA:
            for onfail in ("auto", "ia"):
                for flow in (True, False):
                    with self.subTest(mot=mot, onfail=onfail, codigo=flow):
                        run = self.go(mot, onfail, flow)
                        self.assertEqual(run.status, "done")
                        self.assertEqual(cards(run), [])
                        self.assertEqual(sorted(f["i"] for f in run.failed), [1, 2, 3, 4])

    def test_lo_de_la_persona_si_tiene_su_tarjeta(self):
        run = self.go("de_alumno", "auto", True)
        self.assertEqual(run.status, "stopped")      # (la prueba no contesta: como si pulsara «Parar»)
        self.assertIn("Han fallado 3 pasos seguidos", cards(run, ERRORS)[0][1])
        run = self.go("de_alumno", "auto", False)      # en el Asistente, ni esa: no hay nadie a quien preguntar
        self.assertEqual((run.status, cards(run, ERRORS)), ("done", []))


@unittest.skipUnless(tests_engine.NODE, "sin node no se puede probar la página")
class Pagina(unittest.TestCase):
    """Pieza 5: la página dice lo dejado para el final, la segunda vuelta y lo no hecho con su porqué (las funciones de
    verdad de web/app.js, en node, con el DOM de mentira de tests_engine)."""

    def js(self, run, what="finalCard(box, run)"):
        base = {"result": "/x.docx", "failed": [], "notes": [], "ayudados": [], "log": []}
        return tests_engine.TarjetaCodigo.js(self, {**base, **run}, [{"fn": "tecla", "a": ["x"]}] * 6, what)

    def test_lista_final_con_el_porque_y_la_segunda_vuelta(self):
        t = [k["text"] for k in self.js({"vuelta": 3, "failed": [
            {"i": 4, "msg": "No veo la ventana.", "porque": "la ventana del paso no estaba delante", "otra_vez": True}]})]
        self.assertIn("He dado una segunda vuelta a lo que había dejado para el final.", t)
        self.assertIn("Paso 5: No veo la ventana. (por qué: la ventana del paso no estaba delante); lo he vuelto a "
                      "intentar al final", t)
        t = [k["text"] for k in self.js({"failed": [{"i": 4, "msg": "No veo la ventana."}]})]
        self.assertIn("Paso 5: No veo la ventana.", t)      # sin porqué ni segunda vuelta, como antes
        self.assertFalse([x for x in t if "segunda vuelta" in x])

    def test_lo_dejado_para_el_final_se_ve(self):
        what = ("box.append(el('div', '', parkedText({pendientes: [{i: 2, msg: 'x'}, {i: 3, msg: 'y', por: 2}], vuelta: 0})),"
                " el('div', '', parkedText({pendientes: [{i: 2, msg: 'x'}], vuelta: 2})),"
                " el('div', '', parkedText({pendientes: [{i: 2, msg: 'x'}, {i: 4, msg: 'y'}], vuelta: 2})),"
                " el('div', '', parkedText({pendientes: [], vuelta: 3})))")
        t = [k["text"] for k in self.js({}, what)]
        self.assertTrue(t[0].startswith("Lo dejo para el final: pasos 3, 4."), t[0])
        self.assertEqual(t[1], "Segunda vuelta: vuelvo al paso 3, que había dejado para el final.")
        self.assertEqual(t[2], "Segunda vuelta: vuelvo a los pasos 3, 5, que había dejado para el final.")
        self.assertEqual(t[3], "")


if __name__ == "__main__":
    unittest.main()
