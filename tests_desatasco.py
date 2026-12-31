"""Pruebas del desatasco sin IA (desatasco.py y su sitio en el motor): el motivo de cada fallo, los dos botones
arreglados, las recetas, dejar un paso para el final con su segunda vuelta, la página, los modos y la prueba guardián.
Con máquinas de mentira: ni red, ni VirtualBox, ni ventanas."""
import testkit  # noqa: F401  (lo primero: aísla los datos del alumno)
import ast
import importlib
import inspect
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import core
import desatasco
import fleet
import recover
import tests_engine
import vm as vmlib
from testkit import FakeVM, box, fake_run, fake_screen, fixed_state, loop
from testkit_vbox import VirtualBoxFalsa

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
        # (sin máquinas en la VirtualBox de mentira: antes el desatasco se tragaba el cerrojo de la de verdad)
        VirtualBoxFalsa(tempfile.mkdtemp()).instalar(self)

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

    def ocupada(self, line, sent, last="alumne@srv01:~$ ", **ts):
        run, m = self.run_(line)
        run.terms = {"vm": {"box": (0, 0, 800, 600), "sent": sent, **ts}}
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

    def test_terminal_ocupada_dice_bien_por_que_no_corta_la_orden_de_este_paso(self):
        # (para_otros de la terminal) la orden SÍ es de este paso, pero no se puede repetir: no decir «no la ha lanzado»
        run, m = self.run_('executa "rm -r carpeta"')
        run.terms = {"vm": {"box": (0, 0, 800, 600), "sent": "rm -r carpeta", "sent_i": 0}}
        run._scan = lambda png: ((0, 0, 800, 600), [{"text": "x"}], None)
        run.after_input = lambda *a, **k: None
        with testkit.clock() as c, fake_screen({"a": DESK}):
            run.sleep = c.sleep
            run.desatascar(0, None, [], "terminal_ocupada")
        said = " ".join(e["msg"] for e in run.log)
        self.assertIn("que ha lanzado este paso: no la corto", said)
        self.assertNotIn("no ha lanzado este paso", said)

    def test_una_orden_ya_tecleada_que_no_se_repite_nunca_sale_con_retry(self):
        # (REV-UNION 1) aunque la pantalla cambie (el alumno la contesta a mano), «retry» la volvería a teclear
        run, m = self.run_('executa "rm -r carpeta"', screens={"a": DESK})
        run.terms = {"vm": {"box": (0, 0, 800, 600), "sent": "rm -r carpeta", "sent_i": 0}}
        run._scan = lambda png: ((0, 0, 800, 600), [{"text": "x"}], None)
        run.after_input = lambda *a, **k: None
        run._mira_otra_vez = lambda *a, **k: True      # (la pantalla ha cambiado)
        e = core.con_motivo(core.NoRetry("pregunta algo"), "terminal_ocupada", tecleado=True)
        with fake_screen({"a": DESK}):
            self.assertEqual(run.desatascar(0, e, [], "terminal_ocupada"), "")
        run, m = self.run_('executa "ls -l"', screens={"a": DESK})      # (la que se repite sin miedo, sí)
        run.terms = {"vm": {"box": (0, 0, 800, 600), "sent": "top", "sent_i": 0}}
        run._scan = lambda png: ((0, 0, 800, 600), [{"text": "x"}], None)
        run.after_input = lambda *a, **k: None
        run._mira_otra_vez = lambda *a, **k: True
        e = core.con_motivo(core.NoRetry("pregunta algo"), "terminal_ocupada", tecleado=True)
        with fake_screen({"a": DESK}):
            self.assertEqual(run.desatascar(0, e, [], "terminal_ocupada"), "retry")

    def test_terminal_ocupada_no_corta_la_misma_orden_de_otro_paso(self):
        # (L9) la orden que corre es igual que la de este paso, pero la tecleó otro paso (el 4): este aún no ha tecleado
        # nada, así que no se corta
        got, did = self.ocupada('executa "ping -c 4 10.0.2.2"', "ping -c 4 10.0.2.2", sent_i=3)
        self.assertNotIn("tecla ctrl+c", did)
        self.assertEqual(self.ocupada('executa "ping -c 4 10.0.2.2"', "ping -c 4 10.0.2.2", sent_i=0),
                         ("retry", ["tecla ctrl+c"]))      # la tecleó este paso (el 1): sí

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

    def test_virtualbox_solo_por_la_lista_cerrada_de_vbox(self):
        src = inspect.getsource(desatasco)
        self.assertNotIn("vboxmanage", src.lower())      # ni VBoxManage, ni subprocess: solo las operaciones de vbox.py
        self.assertNotIn("subprocess", src)
        self.assertEqual(sorted(set(re.findall(r"\bvbox\.(\w+)\(", src))),
                         ["consultar", "estado", "hacer", "reanudar", "reiniciar"])
        self.assertEqual(re.findall(r'vbox\.hacer\("(\w+)"', src), ["apagar_forzado"])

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
        run.onfail = "ask"      # (con «ask», en «Código»: la tarjeta de siempre, después de desatascar)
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

    def setUp(self):
        VirtualBoxFalsa(tempfile.mkdtemp()).instalar(self)      # (ninguna prueba llega a la de verdad)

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

    def test_otra_vez_solo_si_de_verdad_se_ha_vuelto_a_intentar(self):
        # (REV-UNION, Asistente 2) lo que no se repite al final, y lo de detrás, que en la segunda vuelta se hace por
        # primera vez, no llevan «lo he vuelto a intentar al final»; el que se dejó y se ha repetido, sí
        code = 'titol "Uno"\nexecuta "rm -r carpeta"\ntext "fin"'
        with fake_screen({"a": DESK}), loop(code, {"Kali": kali()}, ["Ana Pi"]) as run:
            def executa(a, st):
                raise core.con_motivo(vmlib.VMError("La terminal sigue ocupada."), "terminal_ocupada")
            run.do_executa = executa
            run._main()
        self.assertIn("No lo repito al final", run.failed[0]["msg"])
        self.assertFalse(run.failed[0].get("otra_vez"))

        def tecla(run, k):
            if (k == "a" and not run.vuelta()) or k == "b":
                raise core.con_motivo(vmlib.VMError("No veo la ventana."), "sin_foco")
        run = self.practice(tecla)
        self.assertEqual([(f["i"], bool(f.get("otra_vez"))) for f in run.failed], [(2, False)])

        def tecla(run, k):
            if k == "a":
                raise core.con_motivo(vmlib.VMError("No veo la ventana."), "sin_foco")
            if k == "c":
                raise core.Stopped()
        run = self.practice(tecla)      # (se para antes de la segunda vuelta: «no he llegado», no «otra vez»)
        self.assertEqual([bool(f.get("otra_vez")) for f in run.failed], [False, False])

    def test_el_primer_pendiente_que_no_se_repite_no_se_desatasca_en_la_segunda_vuelta(self):
        # (REV-UNION 1) su receta podría acabar en «repite el paso» (lo volvería a teclear) o en «ya está hecho»
        code = 'titol "Uno"\nexecuta "useradd bob"\nexecuta "id bob"\ntext "fin"'
        seen = []
        with fake_screen({"a": DESK}), loop(code, {"Kali": kali()}, ["Ana Pi"]) as run:
            def executa(a, st):
                raise core.con_motivo(vmlib.VMError("La terminal sigue ocupada."), "terminal_ocupada")
            run.do_executa = executa
            real = run.desatascar

            def desatascar(i, *a, **k):
                seen.append((i, run.vuelta()))
                return "hecho" if run.vuelta() == 2 else real(i, *a, **k)
            run.desatascar = desatascar
            run.ai_help = lambda *a: False
            run.ai_last = lambda *a: False
            run._main()
        self.assertNotIn((1, 2), seen)
        self.assertNotIn(1, run.done_steps)
        self.assertIn("No lo repito al final", next(f for f in run.failed if f["i"] == 1)["msg"])

    def test_una_pregunta_cancelada_se_explica_como_pregunta(self):
        with fake_screen({"a": DESK}), loop('tecla "a"', {"Kali": kali()}, ["Ana Pi"]) as run:
            f = run.no_hecho(0, "«ls» pregunta «¿Seguir?» y el guion no contesta (falta un escriu): la he cancelado.",
                             "orden_fallida")
            g = run.no_hecho(0, "«ls» ha fallado.", "orden_fallida")
        self.assertEqual(f["porque"], desatasco.PREGUNTA_SIN_RESPUESTA)
        self.assertEqual(g["porque"], "la orden ha dado error")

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
        # (sin máquinas en la VirtualBox de mentira: antes el desatasco se tragaba el cerrojo de la de verdad)
        VirtualBoxFalsa(tempfile.mkdtemp()).instalar(self)

    def tearDown(self):
        fleet.wake = self.old_wake

    def go(self, mot, onfail, flow, sitios=None):
        """Una práctica de mentira en la que fallan cuatro teclas con el motivo `mot`. `sitios`: una lista donde apuntar,
        por cada tarjeta, de qué sitio del motor sale y su entrada de `TARJETAS`."""
        code = 'titol "Uno"\ntecla "a"\ntecla "b"\ntecla "c"\ntecla "d"\ntext "fin"'
        with fake_screen({"a": DESK}), loop(code, {"Kali": kali()}, ["Ana Pi"], onfail=onfail) as run:
            if not flow:
                run.hazlo_tu = False
            if sitios is not None:
                apuntar(run, sitios)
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


# (encargo de unión, tarea 7) TODAS las tarjetas del motor, una por sitio del código: (módulo, función, principio del
# texto) → de quién es. «persona»: solo la puede contestar la persona (contraseña o inicio de sesión, un permiso que pide
# credenciales o que han pedido los encargos —reiniciar, perder datos—, algo físico, un dato suyo o lo que el autor de la
# práctica le pide a mano). «ask»: solo con «preguntar siempre» (el código mira `onfail`). «automatico»: con «auto», «ia»
# o en el Asistente no sale (el código mira `self.automatico()`: espera acotada, desatasco y, si no, el paso se aparca).
# El segundo dato es, para «ask» y «automatico», lo que tiene que estar en el código de la función (u otra: «función:…»).
# Un sitio nuevo que no esté aquí hace fallar la prueba: hay que decidir de quién es.
TARJETAS = {
    ("engine", "value", ""): ("persona", "un dato del alumno (nombre, usuario…) o el que pide la práctica (los que lee "
                                         "la propia práctica, con «auto» o «ia», fallan sin tarjeta: `_buscado`)"),
    ("engine", "prepare", ""): ("persona", "no caben todas las máquinas en la memoria: con cuáles sigue lo decide él"),
    ("engine", "choose", ""): ("persona", "cuál de sus máquinas es la de la práctica: solo lo sabe él"),
    ("engine", "wait_ready", ""): ("persona", "su contraseña o su permiso al arrancar"),
    ("engine", "guard", "Windows pide permiso de administrador"): ("persona", "el permiso de administrador de Windows"),
    ("engine", "guard", ""): ("persona", "contraseña, bloqueo o inicio de sesión (`who` == student)"),
    ("engine", "guard", "La pantalla de la máquina sigue en negro"): ("automatico", "self.automatico()"),
    ("engine", "wait_busy", "{} no responde"): ("automatico", "self.automatico()"),
    ("engine", "accept_uac", "Windows sigue preguntando"): ("persona", "el permiso de administrador de Windows"),
    ("engine", "hung", "Lo que tecleo en la terminal"): ("automatico", "self.automatico()"),
    ("engine", "do_manual", ""): ("persona", "lo que el autor de la práctica pide hacer a mano (algo físico, por ejemplo)"),
    ("engine", "do_pregunta", ""): ("persona", "el dato que el autor de la práctica le pregunta"),
    ("engine", "do_ip_de", "No he podido saber sola la IP"): ("automatico", "self.automatico()"),
    ("engine", "give_up", "Han fallado {} en {}"): ("persona", "solo con fallos de la persona (`de_alumno`) en «Código»"),
    ("engine", "pasos", ""): ("ask", 'rescue_order:return "ask" if self.onfail == "ask" else "fail"'),
    ("recover", "unstick", ""): ("persona", "un bloqueo o un permiso de administrador en mitad del rescate"),
    ("recover", "unstick", "La máquina está pidiendo una contraseña"): ("persona", "su contraseña"),
    ("recover", "try_unstick", ""): ("persona", "algo suyo (contraseña o permiso) ha salido en mitad del rescate"),
    ("recover", "_ai_help", ""): ("persona", "la pantalla necesita al alumno (`screen.needs_student`)"),
    ("recover", "ai_do", ""): ("persona", "la pantalla necesita al alumno (`screen.needs_student`)"),
    ("recover", "_ai_student", ""): ("persona", "solo con algo suyo en pantalla o un aviso de riesgo que decide él"),
    ("rectify", "_wait_card", ""): ("automatico", "self.automatico()"),
    ("rectify", "_back_out", ""): ("automatico", "_sin_tarjeta_rect"),      # (C1 o «guardar o no»: `_wait_card`)
    ("review", "review_pause", "{}\nMíralo en la máquina"): ("ask", 'self.onfail != "ask"'),
    ("steps_gui", "find_icon", "Creo que el icono"): ("ask", 'self.onfail == "ask"'),
    ("steps_gui", "find_icon", "No encuentro solo el icono"): ("ask", 'self.onfail == "ask"'),
    ("steps_gui", "do_sessio_alumne", "Escribe tu contraseña"): ("persona", "su contraseña"),
    ("steps_gui", "do_sessio_alumne", "Elige tu usuario y escribe"): ("persona", "su usuario y su contraseña"),
    ("steps_gui", "do_captura", ""): ("automatico", "self.automatico()"),
    ("steps_pc", "pc_permit", "Esta práctica va a manejar"): ("persona", "el permiso para manejar este ordenador"),
    ("steps_pc", "pc_launch", "He abierto Packet Tracer"): ("persona", "iniciar sesión en Packet Tracer"),
    # (pendiente: en «Código» con «auto» o «ia» sigue saliendo; cambiarlo rompe pruebas de tests_host.py, que no es de
    # este encargo. En el Asistente ya no sale: `hazlo_tu`)
    ("steps_pc", "open_pc", "{}."): ("automatico", "self.automatico()"),
    ("steps_term", "term_ready", "«{}» pide una contraseña"): ("persona", "su contraseña"),
    ("steps_term", "after_command", "«{}» pide {} en la terminal"): ("persona", "su contraseña"),
    # (encargo «preguntas», A) una pregunta de la terminal que el guion no contesta y que solo puede decidir ella (de
    # riesgo, o de una orden que ya ha hecho cosas y no se puede cortar): de la clase «decidir», como guardar o no
    ("steps_term", "_decide", "{} «{}» y el guion no trae la respuesta"): ("persona", "decidir la respuesta a una pregunta "
                                                                           "de riesgo de la terminal (encargo «preguntas»)"),
    ("desatasco", "_permiso_reiniciar", "La máquina «{}» no responde"): ("persona", "el permiso de reiniciar (encargos)"),
}
PENDIENTES = set()      # (las que quedan por convertir, con nombre: ya ninguna)
MOTOR = ("engine", "recover", "rectify", "review", "steps_gui", "steps_pc", "steps_term", "desatasco", "consulta", "screen")
_TARJETA = ("ask", "wait_student", "_wait_card", "_student_wait")


def _texto(node):
    """El principio fijo del texto de una tarjeta ("" si no es un texto escrito ahí)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in node.values)
    if isinstance(node, ast.BinOp):
        return _texto(node.left)
    if isinstance(node, ast.IfExp):      # (`a if … else b`: el primero)
        return _texto(node.body)
    return ""


def sitios_de_tarjeta():
    """[(módulo, función, texto, línea)]: cada llamada a una tarjeta en el código del motor (`self.ask`,
    `self.wait_student`, `self._wait_card`, `self._student_wait`)."""
    out = []
    for mod in MOTOR:
        tree = ast.parse(Path(f"{mod}.py").read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for n in ast.walk(fn):
                if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in _TARJETA
                        and isinstance(n.func.value, ast.Name) and n.func.value.id == "self"):
                    continue
                k = 1 if n.func.attr in ("ask", "_student_wait") else 0      # (`ask`: tipo y texto; `_student_wait`: la espera)
                out.append((mod, fn.name, _texto(n.args[k]) if len(n.args) > k else "", n.lineno))
    return out


def clase_de(mod, fn, texto):
    """La entrada de `TARJETAS` de un sitio: la de su texto (la más larga que encaja) o, si no, la de la función sin texto."""
    hits = [k for k in TARJETAS if k[:2] == (mod, fn) and k[2] and texto.startswith(k[2])]
    key = max(hits, key=lambda k: len(k[2])) if hits else (mod, fn, "")
    return key, TARJETAS.get(key)


class GuardianDeTodas(unittest.TestCase):
    """Tarea 7 del encargo de unión: con «auto», con «ia» y en el Asistente solo quedan las tarjetas que solo puede
    contestar la persona. Se recorren TODAS las del motor: cada una tiene que estar en `TARJETAS` y, si no es de la
    persona, su código tiene que mirar el modo. Y en las prácticas de mentira, una tarjeta que salga en modo automático
    tiene que venir de un sitio «persona»."""

    def test_cada_tarjeta_del_motor_tiene_dueno(self):
        sitios = sitios_de_tarjeta()
        self.assertGreater(len(sitios), 30)
        sin_dueno = [s for s in sitios if clase_de(*s[:3])[1] is None]
        self.assertEqual(sin_dueno, [], "tarjetas nuevas: di en TARJETAS si son de la persona")
        usadas = {clase_de(*s[:3])[0] for s in sitios}
        self.assertEqual(sorted(set(TARJETAS) - usadas), [], "entradas de TARJETAS que ya no existen")

    def test_las_que_no_son_de_la_persona_miran_el_modo(self):
        for mod, fn, texto, line in sitios_de_tarjeta():
            clase, guarda = clase_de(mod, fn, texto)[1] or ("", "")
            if clase == "persona":
                continue
            with self.subTest(sitio=f"{mod}.{fn}:{line}"):
                self.assertIn(clase, ("ask", "automatico", "pendiente"))
                if clase == "pendiente":      # (las que quedan por convertir, con nombre: ni una más)
                    self.assertIn((mod, fn), PENDIENTES)
                donde, _, guarda = guarda.partition(":") if ":" in guarda.split(" ")[0] else ("", "", guarda)
                self.assertIn(guarda, inspect.getsource(getattr(_clase_con(mod, donde or fn), donde or fn)))

    def test_en_modo_automatico_solo_sale_la_de_la_persona(self):
        for onfail, codigo, mot in [(o, c, m) for o in ("auto", "ia") for c in (True, False)
                                    for m in NO_ES_DE_LA_PERSONA + ("de_alumno",)]:
            with self.subTest(onfail=onfail, codigo=codigo, mot=mot):
                seen = []
                run = Guardian.go(self, mot, onfail, codigo, sitios=seen)
                malas = [x for x in seen if x[1] is None or x[1][0] not in ("persona", "pendiente")]
                self.assertEqual(malas, [])
                self.assertTrue(seen)      # (al menos la del nombre del alumno: la envoltura apunta de verdad)


def _clase_con(mod, fn):
    """La clase del módulo `mod` que define `fn`."""
    m = importlib.import_module(mod)
    for v in vars(m).values():
        if isinstance(v, type) and v.__module__ == mod and fn in vars(v):
            return v
    raise LookupError(f"{mod}.{fn}")


def apuntar(run, sitios):
    """Envuelve las tarjetas de `run` para apuntar en `sitios`, por cada una, (sitio del motor, entrada de `TARJETAS`)."""
    todos = sitios_de_tarjeta()

    def sello():
        donde = sitio_que_llama()
        if not donde:
            return (None, None)
        mod, fn, line = donde
        antes = [s for s in todos if s[:2] == (mod, fn) and s[3] <= line]
        s = max(antes, key=lambda s: s[3]) if antes else None
        return (donde, clase_de(*s[:3])[1] if s else None)
    for name in ("ask", "wait_student"):
        old = getattr(run, name)
        setattr(run, name, lambda *a, _old=old, **k: (sitios.append(sello()), _old(*a, **k))[1])


def sitio_que_llama():
    """(módulo, función, línea) del motor desde donde se ha pedido la tarjeta de ahora (saltando los envoltorios)."""
    for f in inspect.stack()[2:]:
        mod = Path(f.filename).stem
        if mod in MOTOR and f.function not in _TARJETA + ("<lambda>",):
            return mod, f.function, f.lineno
    return None


class VirtualBox(unittest.TestCase):
    """Pieza 6: el desatasco usa VirtualBox (con la VirtualBox de mentira: jamás la de verdad). En pausa, se reanuda; apagada
    o guardada, se enciende por el camino de siempre; colgada del todo, se reinicia con permiso (una vez por ordenador y
    recordado) y nunca más de una vez por máquina y práctica."""

    def setUp(self):
        self.falsa = VirtualBoxFalsa(tempfile.mkdtemp()).instalar(self)
        self.addCleanup(desatasco.poner_permiso_reiniciar, "")      # (el permiso no pasa a otras pruebas)
        desatasco.poner_permiso_reiniciar("")

    def run_(self, estado="running", line='executa "ls -l"', onfail="auto", answers=(), **kw):
        self.falsa.maquina("Kali", estado=estado, **kw)
        run, m = fake_run(line, {"a": DESK}, {}, onfail=onfail)
        m.name = "Kali"
        run.frozen = lambda: True      # (lo tecleado en este paso no sale: la prueba fresca de que sigue colgada)
        run.after_input = lambda *a, **k: m.screenshot()
        run.guard = lambda *a, **k: run.asked.append("arranque")
        script = list(answers)
        run.ask = lambda kind, text, **extra: (run.asked.append((kind, text, extra)), script.pop(0) if script else None)[1]
        return run, m

    def resets(self):
        """Los reinicios de la «Kali» de ahora en la VirtualBox de mentira."""
        return self.falsa.por_nombre("Kali").get("reinicios", 0)

    def test_en_pausa_se_reanuda_sin_preguntar(self):
        run, m = self.run_("paused")
        self.assertEqual(run.desatascar(0, None, [], "colgada"), "retry")
        self.assertEqual([c[2] for c in self.falsa.ordenes("controlvm")], ["resume"])
        self.assertEqual(self.falsa.por_nombre("Kali")["estado"], "running")
        self.assertEqual(run.asked, [])      # (no se pierde nada: ni tarjeta)

    def test_apagada_o_guardada_se_enciende_por_el_camino_de_siempre(self):
        for estado in ("poweroff", "aborted", "saved"):
            with self.subTest(estado=estado):
                self.falsa.maquinas.clear()
                run, m = self.run_(estado)
                prepared = []
                run.prepare = lambda ids, run=run, m=m: (prepared.append(ids), run.vms.update({run.cur: m}))
                self.assertEqual(run.desatascar(0, None, [], "negra"), "retry")
                self.assertEqual(prepared, [["vm"]])      # (la puesta a punto: encender, el arranque, la sesión)
                self.assertEqual(run.asked, [])
                self.assertNotIn("tecla shift", m.did)      # (antes que despertar una pantalla que no está)

    def test_colgada_pide_permiso_y_lo_recuerda(self):
        run, m = self.run_(answers=[desatasco.SI_SIEMPRE])
        self.assertEqual(run.desatascar(0, None, [], "colgada"), "retry")
        card = run.asked[0]
        self.assertEqual((card[0], card[2]["options"]),
                         ("vm", [desatasco.SI_SIEMPRE, desatasco.SOLO_ESTA, desatasco.NO_REINICIES]))
        self.assertIn("«Kali» no responde. ¿La reinicio? Se pierde lo que no esté guardado", card[1])
        self.assertEqual(self.resets(), 1)
        self.assertIn("arranque", run.asked)      # (y espera a que arranque, con lo de siempre)
        self.assertEqual(desatasco.permiso_reiniciar(), "siempre")
        self.assertTrue(any("He reiniciado «Kali»" in n["msg"] for n in run.notes))      # (lo dice el resumen final)
        self.falsa.maquinas.clear()
        run, m = self.run_()      # otra práctica en este ordenador: ya no pregunta
        self.assertEqual(run.desatascar(0, None, [], "colgada"), "retry")
        self.assertEqual([a for a in run.asked if a != "arranque"], [])
        self.assertEqual(self.resets(), 1)

    def test_solo_esta_vez_y_no(self):
        run, m = self.run_(answers=[desatasco.SOLO_ESTA])
        self.assertEqual(run.desatascar(0, None, [], "colgada"), "retry")
        self.assertEqual((self.resets(), desatasco.permiso_reiniciar()), (1, ""))
        self.falsa.maquinas.clear()
        run, m = self.run_(answers=[desatasco.NO_REINICIES])
        self.assertEqual(run.desatascar(0, None, [], "colgada"), "")      # sin permiso: el paso se deja para el final
        self.assertEqual((self.resets(), desatasco.permiso_reiniciar()), (0, "nunca"))
        self.falsa.maquinas.clear()
        run, m = self.run_()
        self.assertEqual(run.desatascar(0, None, [], "colgada"), "")      # «No» también se recuerda: ni tarjeta
        self.assertEqual((run.asked, self.resets()), ([], 0))

    def test_nunca_mas_de_un_reinicio_por_maquina_y_practica(self):
        run, m = self.run_(line='executa "ls -l"\nexecuta "ls -a"', answers=[desatasco.SOLO_ESTA, desatasco.SOLO_ESTA])
        self.assertEqual(run.desatascar(0, None, [], "colgada"), "retry")
        run.i = 1
        self.assertEqual(run.desatascar(1, None, [], "colgada"), "")
        self.assertEqual(self.resets(), 1)
        self.assertEqual(len([a for a in run.asked if isinstance(a, tuple)]), 1)

    def test_con_ask_ni_tarjeta_nueva_ni_reinicio_aunque_dijera_siempre(self):
        # (REV-UNION 5) con «ask» todo sigue como antes: la tarjeta de siempre («reiníciala tú»), también con «siempre»
        run, m = self.run_(onfail="ask")
        self.assertEqual(run.desatascar(0, None, [], "colgada"), "")
        self.assertEqual((run.asked, self.resets()), ([], 0))
        desatasco.poner_permiso_reiniciar("siempre")
        run, m = self.run_(onfail="ask")
        self.assertEqual(run.desatascar(0, None, [], "colgada"), "")
        self.assertEqual((run.asked, self.resets()), ([], 0))
        run, m = self.run_(onfail="auto")      # (con «auto», lo guardado sí vale)
        self.assertEqual(run.desatascar(0, None, [], "colgada"), "retry")
        self.assertEqual(self.resets(), 1)

    def test_en_el_asistente_tambien_pide_el_permiso(self):
        run, m = self.run_(onfail="ask", answers=[desatasco.SOLO_ESTA])
        run.hazlo_tu = False
        self.assertEqual(run.desatascar(0, None, [], "colgada"), "retry")
        self.assertEqual(run.asked[0][0], "vm")

    def test_tras_reiniciar_no_repite_lo_que_no_se_puede_repetir(self):
        for line in ('executa "useradd bob"', 'escriu "Secreta-99"', 'tecla "Return"'):
            with self.subTest(line=line):
                self.falsa.maquinas.clear()
                desatasco.poner_permiso_reiniciar("siempre")
                run, m = self.run_(line=line)
                with self.assertRaises(desatasco.Reiniciada) as got:
                    run.desatascar(0, None, [], "colgada")
                self.assertEqual(core.motivo_de(got.exception), "colgada")
                self.assertIn("No repito este paso", str(got.exception))
                self.assertEqual(self.resets(), 1)

    def test_si_virtualbox_ya_la_da_por_perdida_se_apaga_y_se_enciende(self):
        desatasco.poner_permiso_reiniciar("siempre")
        run, m = self.run_("gurumeditation")
        run.prepare = lambda ids: run.vms.update({run.cur: m})
        self.assertEqual(run.desatascar(0, None, [], "colgada"), "retry")
        self.assertEqual([c[2] for c in self.falsa.ordenes("controlvm")], ["poweroff"])

    def test_la_configuracion_no_se_toca_y_sale_como_consejo(self):
        run, m = self.run_(ostype="Windows11_64", memoria=2048, raton="ps2mouse")
        run.ask = lambda *a, **k: desatasco.NO_REINICIES
        self.assertEqual(run.desatascar(0, None, [], "colgada"), "")
        self.assertEqual(self.falsa.cambios(), [])      # (ni ratón, ni memoria: nada cambiado en mitad de la práctica)
        tips = [n["msg"] for n in run.notes if n["msg"].startswith("Consejo")]
        self.assertEqual(len(tips), 2)
        self.assertIn("ratón «Tableta USB»", tips[0])
        self.assertIn("tiene 2048 MB de memoria y Windows 11 va mejor con 4096 MB", tips[1])
        run.desatascar(0, None, [], "vbox")      # (una vez por máquina)
        self.assertEqual(len([n for n in run.notes if n["msg"].startswith("Consejo")]), 2)
        self.falsa.maquinas.clear()
        run, m = self.run_(raton="usbtablet")      # (un Linux con «Tableta USB»: nada que aconsejar)
        run.desatascar(0, None, [], "vbox")
        self.assertEqual([n for n in run.notes if n["msg"].startswith("Consejo")], [])

    def test_de_punta_a_punta_la_terminal_colgada_se_reinicia_y_sigue(self):
        self.falsa.maquina("Kali", estado="running")
        tries = []
        code = 'titol "Uno"\nexecuta "ls -l"\ntext "fin"'
        with fake_screen({"a": DESK}), loop(code, {"Kali": kali()}, ["Ana Pi", desatasco.SOLO_ESTA]) as run:
            def executa(a, st):
                tries.append(1)
                if len(tries) == 1:
                    run._felt_at = {"i": run.i, "vid": "vm", "typed": 2, "live": False, "png": None}
                    raise vmlib.VMError("pues no")
            run.do_executa = executa
            run.ai_help = lambda *a: False
            run._main()
        self.assertEqual((run.status, run.failed), ("done", []))
        self.assertEqual(self.resets(), 1)
        self.assertEqual([a[0] for a in run.asked], ["pregunta", "vm"])      # (el nombre del alumno y el permiso)
        self.assertEqual(len(tries), 2)


    def test_sin_una_prueba_fresca_no_reinicia(self):
        # (fleco c) en la segunda vuelta lo visto en la primera ya no vale: sin que lo tecleado en ESTE paso deje de salir
        # (`frozen`) ni la espera de `engine.hung` (`mirar`), no se reinicia; se repite el paso
        desatasco.poner_permiso_reiniciar("siempre")
        run, m = self.run_()
        run.frozen = lambda: False
        run._vuelta = 2
        self.assertEqual(run.desatascar(0, core.con_motivo(vmlib.VMError("colgada"), "colgada"), None, "colgada"), "")
        self.assertEqual(self.resets(), 0)
        run.frozen = lambda: True      # (y si se vuelve a colgar en esta vuelta, entonces sí)
        run.de_cero(0)
        self.assertEqual(run.desatascar(0, None, [], "colgada"), "retry")
        self.assertEqual(self.resets(), 1)

    def test_si_vuelve_sola_mientras_se_pide_el_permiso_no_reinicia(self):
        # (fleco c) la tarjeta del permiso puede tardar: justo antes de reiniciar se vuelve a mirar la máquina
        run, m = self.run_(answers=[desatasco.SOLO_ESTA])
        run.frozen = lambda: False
        self.assertTrue(run.desatascar_aqui("colgada", lambda: True))      # (ha vuelto mientras estaba la tarjeta)
        self.assertEqual(self.resets(), 0)
        self.assertEqual(len([a for a in run.asked if isinstance(a, tuple)]), 1)      # (la tarjeta sí ha salido)
        self.assertTrue(any("ha vuelto a responder sola" in x["msg"] for x in run.log))

    def test_el_no_tengo_permiso_no_se_queda_rancio(self):
        # (fleco c) «No la reinicio: no tengo tu permiso» solo si ESTA vez se ha negado el permiso
        run, m = self.run_(answers=[desatasco.SOLO_ESTA])
        run._sin_reiniciar = "Kali"      # (de una vez anterior)
        self.assertEqual(run.desatascar(0, None, [], "colgada"), "retry")
        self.assertNotIn("_sin_reiniciar", run.__dict__)
        self.falsa.maquinas.clear()
        run, m = self.run_()
        run._reiniciadas = {"Kali"}      # (ya se reinició una vez en esta práctica: no se pregunta nada)
        run._sin_reiniciar = "Kali"
        self.assertEqual(run.desatascar(0, None, [], "colgada"), "")
        self.assertNotIn("_sin_reiniciar", run.__dict__)


class CerrojoDePruebas(unittest.TestCase):
    """(fleco b) El cerrojo de las pruebas (un AssertionError: alguien ha llegado al VirtualBox de verdad) no se lo traga el
    desatasco: la prueba tiene que fallar."""

    def test_el_virtualbox_de_verdad_no_se_esconde(self):
        for mot in ("negra", "colgada", "vbox"):
            with self.subTest(mot=mot):
                run, m = fake_run('tecla "Return"', {"a": DESK}, {})
                m.name = "Kali"
                run.frozen = lambda: True
                run.after_input = lambda *a, **k: m.screenshot()
                with self.assertRaises(AssertionError):
                    run.desatascar(0, None, [], mot)
        run, m = fake_run('tecla "Return"', {"a": DESK}, {})
        m.name = "Kali"
        with self.assertRaises(AssertionError):
            run.vbox_sin_perder()

    def test_el_raton_de_verdad_tampoco(self):
        VirtualBoxFalsa(tempfile.mkdtemp()).instalar(self)

        def wake(vm):
            raise AssertionError("una prueba ha intentado usar el VirtualBox de verdad")

        def cerrojo():
            raise AssertionError("una prueba ha intentado usar el VirtualBox de verdad")
        for mirar in (None, cerrojo):
            run, m = fake_run('tecla "Return"', {"a": DESK}, {})
            run.frozen = lambda: False
            run.after_input = lambda *a, **k: m.screenshot()
            with mock.patch.object(fleet, "wake", wake if mirar is None else (lambda vm: None)), \
                    self.assertRaises(AssertionError):
                run.desatascar_aqui("negra", mirar)


class OrdenMalEscrita(unittest.TestCase):
    """(integridad, tarea 1) La orden cuyo programa no existe: la receta SIN IA y su cerrojo."""

    def test_el_programa_corriente_mas_parecido_si_es_uno_solo(self):
        for prog, sistema, want in (("mkdri", "linux", "mkdir"), ("gerp", "linux", "grep"), ("sytemctl", "linux", "systemctl"),
                                    ("cta", "linux", "cat"), ("ipconfgi", "windows", "ipconfig"),
                                    ("Get-ChildItme", "windows", "Get-ChildItem"), ("pign", "windows", "ping"),
                                    ("sl", "linux", ""), ("lss", "linux", ""), ("frobnicate", "linux", ""),
                                    ("ls", "linux", ""), ("mkdri", "windows", "mkdir")):
            self.assertEqual(desatasco.programa_parecido(prog, sistema), want, (prog, sistema))
        self.assertEqual(desatasco._distancia("mkdri", "mkdir"), 1)      # (dos letras de al lado cambiadas: una)

    def test_nunca_uno_que_borra_mata_o_corta(self):
        import consulta
        conocidos = {p.lower() for lista in desatasco.CONOCIDOS.values() for p in lista}
        self.assertEqual(conocidos & consulta.NO_SOLA, set())
        self.assertEqual(conocidos & {"rm", "rmdir", "del", "erase", "rd", "dd", "shred", "truncate", "mkfs", "fdisk",
                                      "userdel", "taskkill", "remove-item", "stop-process", "format", "diskpart"}, set())

    def test_solo_cambia_el_programa(self):
        self.assertEqual(desatasco.cambia_programa("sudo mkdri -p /tmp/mkdri/b", "mkdri", "mkdir"),
                         "sudo mkdir -p /tmp/mkdri/b")
        self.assertEqual(desatasco.cambia_programa("ls /etc | /usr/bin/gerp net", "/usr/bin/gerp", "grep"),
                         "ls /etc | /usr/bin/grep net")
        self.assertEqual(desatasco.cambia_programa("ls", "mkdri", "mkdir"), "")

    def run_(self, line):
        run, m = fake_run(line, {"a": DESK}, {})
        run.frozen = lambda: False
        run.vm_os["vm"] = "linux"
        return run, m

    @staticmethod
    def fallo(**det):
        return core.con_motivo(vmlib.VMError("no existe"), "orden_fallida", tecleado=True, **det)

    def test_la_receta_teclea_la_misma_orden_con_el_programa_corregido(self):
        run, m = self.run_('executa "usradd -m bob"')      # (aunque no se pueda repetir: la de antes no hizo nada)
        e = self.fallo(no_existe="usradd", propone="")
        self.assertEqual(run.desatascar(0, e, [], "orden_fallida"), "retry")
        self.assertEqual(run.swap[0], "useradd -m bob")
        run, m = self.run_('executa "mkdri /tmp/b"')
        self.assertEqual(run.desatascar(0, self.fallo(no_existe="mkdri", propone=""), [], "orden_fallida"), "retry")
        self.assertEqual(run.swap[0], "mkdir /tmp/b")
        self.assertEqual(run._corregidas, {0: "mkdir /tmp/b"})
        self.assertTrue(any("estaba mal escrita" in x["msg"] for x in run.log))
        run, m = self.run_('executa "rn /tmp/b"')      # (lo que propone el aviso pasa el mismo cerrojo: rm, nunca)
        self.assertEqual(run.desatascar(0, self.fallo(no_existe="rn", propone="rm"), [], "orden_fallida"), "")
        self.assertNotIn(0, run.swap)

    def test_si_no_esta_instalado_no_se_instala_nada(self):
        run, m = self.run_('executa "tree /etc"')
        e = self.fallo(no_existe="tree", propone="", instalar="sudo apt install tree")
        self.assertEqual(run.desatascar(0, e, [], "orden_fallida"), "")
        self.assertEqual((run.swap, m.did), ({}, []))

    def test_otro_fallo_de_orden_no_lo_toca(self):
        run, m = self.run_('executa "cat /tmp/no"')
        self.assertEqual(run.desatascar(0, core.con_motivo(vmlib.VMError("x"), "orden_fallida"), [], "orden_fallida"), "")
        self.assertEqual(run.swap, {})

    def test_el_cerrojo_de_la_ia_acepta_el_programa_corregido_y_nada_mas(self):
        # (para `recover._ai_retype`) el programa que no existía, cambiado por el del aviso o por uno a 1–2 letras
        run, m = self.run_('executa "mkdri /tmp/b"')
        run._sin_programa = {0: {"no_existe": "mkdri", "propone": "", "instalar": ""}}
        self.assertEqual(run.programa_cambiado(0, "mkdri /tmp/b", "mkdir -p /tmp/b"), "mkdir /tmp/b")
        self.assertEqual(run.programa_cambiado(0, "mkdri /tmp/b", "touch /tmp/b"), "")       # (otro programa: otro camino)
        self.assertEqual(run.programa_cambiado(0, "mkdri /tmp/b", "rm -rf /tmp/b"), "")
        run._sin_programa = {0: {"no_existe": "mkdri", "propone": "", "instalar": "sudo apt install mkdri"}}
        self.assertEqual(run.programa_cambiado(0, "mkdri /tmp/b", "mkdir /tmp/b"), "")       # (no instalado: no se corrige)
        self.assertEqual(run.programa_cambiado(1, "mkdri /tmp/b", "mkdir /tmp/b"), "")       # (otro paso)

    def test_el_porque_en_llano(self):
        run, m = self.run_('executa "tree"')
        f = run.no_hecho(0, "Falta el programa «tree» en la máquina: se instala con «sudo apt install tree».", "orden_fallida")
        self.assertEqual(f["porque"], desatasco.FALTA_PROGRAMA)
        f = run.no_hecho(0, "«mkdri b» no ha hecho nada: el programa «mkdri» no existe en la máquina (…).", "orden_fallida")
        self.assertEqual(f["porque"], desatasco.NO_EXISTE)

class OrdenMalEscritaRemate(unittest.TestCase):
    """(revisión del 31-12) La corrección sin IA solo con una errata clara, solo en el programa y nunca repitiendo lo que
    la orden de antes ya hizo."""

    def test_otro_programa_no_es_una_errata(self):
        for prog, sistema in (("mv", "windows"), ("cp", "windows"), ("dig", "windows"), ("ls", "windows"),
                              ("nc", "linux"), ("whois", "linux"), ("dstat", "linux"), ("bat", "linux"),
                              ("pstree", "linux")):
            self.assertEqual(desatasco.programa_parecido(prog, sistema), "", (prog, sistema))
        for mal, bien in (("mkdri", "mkdir"), ("nanoo", "nano"), ("usradd", "useradd"), ("systemctk", "systemctl")):
            self.assertTrue(desatasco.es_errata(mal, bien), mal)
        for mal, bien in (("whois", "who"), ("dstat", "stat"), ("bat", "cat"), ("mv", "md"), ("ls", "cls")):
            self.assertFalse(desatasco.es_errata(mal, bien), mal)

    def test_solo_cambia_el_nombre_donde_es_el_programa(self):
        self.assertEqual(desatasco.cambia_programa("echo gerp > f; gerp net f", "gerp", "grep"), "echo gerp > f; grep net f")

    def run_(self, line):
        run, m = fake_run(line, {"a": DESK}, {})
        run.frozen = lambda: False
        run.vm_os["vm"] = "linux"
        return run, m

    def test_no_repite_lo_que_la_orden_de_antes_ya_hizo(self):
        for cmd, prog in (("echo 10.0.0.5 srv >> /etc/hosts && sytemctl restart ssh", "sytemctl"),
                          ("echo hola | tee -a /etc/motd | grpe hola", "grpe")):
            run, m = self.run_(f'executa "{cmd}"')
            new, why = run.orden_corregida(cmd, {"no_existe": prog, "propone": ""})
            self.assertEqual(new, "", cmd)
            self.assertIn("ya se ha ejecutado", why, cmd)
        # (lo de antes se puede repetir sin miedo: sí)
        run, m = self.run_('executa "ls /etc | gerp net"')
        self.assertEqual(run.orden_corregida("ls /etc | gerp net", {"no_existe": "gerp", "propone": ""})[0],
                         "ls /etc | grep net")

    def test_lo_que_propone_el_aviso_tiene_que_parecerse(self):
        run, m = self.run_('executa "mkdri /tmp/b"')
        self.assertEqual(run.orden_corregida("mkdri /tmp/b", {"no_existe": "mkdri", "propone": "touch"})[0], "")
        self.assertEqual(run.orden_corregida("mkdri /tmp/b", {"no_existe": "mkdri", "propone": "mkdir"})[0], "mkdir /tmp/b")

    def test_el_cerrojo_de_la_corregida_uno_por_uno(self):
        run, m = self.run_('executa "chmdo -R 777 /etc"')
        c = run.cerrojo_corregida
        self.assertIn("un renglón", c("mkdri a", "mkdir a\nrm -rf /", "mkdri", "mkdir"))
        self.assertIn("tachado", c("mkdri •••", "mkdir •••", "mkdri", "mkdir"))
        self.assertIn("no es de los programas", c("pkil x", "pkill x", "pkil", "pkill"))      # (consulta.NO_SOLA)
        self.assertIn("no es de los programas", c("dd2 if=a of=b", "dd if=a of=b", "dd2", "dd"))      # (recover._DESTROY)
        self.assertIn("puede estropear algo", c("chmdo -R 777 /etc", "chmod -R 777 /etc", "chmdo", "chmod"))
        self.assertEqual(c("mkdri /tmp/b", "mkdir /tmp/b", "mkdri", "mkdir"), "")

    def test_la_ia_tampoco_con_lo_de_antes_ya_hecho(self):
        cmd = "echo 1 >> /etc/hosts && sytemctl restart ssh"
        run, m = self.run_(f'executa "{cmd}"')
        run._sin_programa = {0: {"no_existe": "sytemctl", "propone": "", "instalar": ""}}
        self.assertEqual(run.programa_cambiado(0, cmd, "echo 1 >> /etc/hosts && systemctl restart ssh"), "")
        run._sin_programa = {0: {"no_existe": "whois", "propone": "", "instalar": ""}}
        self.assertEqual(run.programa_cambiado(0, "whois example.com", "who example.com"), "")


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
