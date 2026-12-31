"""Pruebas de la parte 2 del desatasco (consulta.py y su sitio en el motor): las piezas que comparte con el Asistente, los foros
también sin renglón de error, el manual de la propia máquina, el cerrojo de lo que escribe la IA, la reescritura del paso
con sus topes y lo recordado, y la consulta a la IA (`ai.rewrite_step`).
Con máquinas y una IA de mentira: ni red (la IA de mentira contesta en este mismo ordenador), ni VirtualBox, ni ventanas."""
import testkit  # noqa: F401  (lo primero: aísla los datos del alumno)
import json
import unittest
from unittest import mock

import ai
import ayuda_orden
import buscar
import consulta
import core
import herramientas
import recover
import vm as vmlib
from testkit import FakeAI, FakeVM, box, fake_run, fake_screen, fake_services, loop

DESK = [box("alumne@srv:~$", 10, 10)]
CAT, SUDO_CAT = "cat /srv/notas.txt", "sudo cat /srv/notas.txt"
DENIED = core.con_motivo(vmlib.VMError(f"«{CAT}»: Permission denied"), "orden_fallida")


def ubuntu():
    return FakeVM({"a": DESK}, {}, name="UbuntuSrv", ostype="Ubuntu_64", os="linux")


def cards(run):
    return [a for a in run.asked if a[0] in ("error", "espera")]


def forget():
    """Sin lo recordado de otras pruebas."""
    for name in (consulta.OTRO_CAMINO, "soluciones.json"):
        (core.MEM / name).unlink(missing_ok=True)


def practice(code, executa, plan, onfail="ia", flow=True, room="justo", ready=True, resting="", setup=None):
    """La práctica `code` en una Ubuntu de mentira, con «ia». `executa(run, orden)` hace (o falla) cada orden; la IA de
    reescribir contesta `plan` por orden (el último se repite). La IA de rescate no ayuda (ya se prueba en
    tests_insistir). Devuelve (ejecutor, consultas de reescribir)."""
    calls, plan = [], list(plan)

    def rewrite(*a, **k):
        calls.append({"a": a, **k})
        return plan.pop(0) if len(plan) > 1 else plan[0]
    with mock.patch.object(ai, "ready", lambda: [{"name": "Mía"}] if ready else []), \
            mock.patch.object(ai, "resting", lambda *a, **k: resting), mock.patch.object(ai, "holgura", lambda: room), \
            mock.patch.object(ai, "rewrite_step", rewrite), fake_screen({"a": DESK}), \
            loop(code, {"UbuntuSrv": ubuntu()}, ["Alumne Prova"], onfail=onfail) as run:
        if not flow:
            run.hazlo_tu = False
        run.typed = []
        run.do_executa = lambda a, st: (run.typed.append(a[0]), executa(run, a[0]))[1]
        run.ai_help = lambda *a: False
        run.ai_last = lambda *a: False
        run.elements = lambda lk: ([{"n": 1, "text": "alumne@srv:~$"}], None, None)
        run.frozen = lambda: False
        if setup:
            setup(run)
        run._main()
    return run, calls


def sudo_ok(run, cmd):
    """La orden sin sudo no tiene permiso; con sudo, sale."""
    if not cmd.startswith("sudo"):
        raise DENIED


def lines(*rows):
    return list(rows), "Mía"


class CopiaDelAsistente(unittest.TestCase):
    """Las piezas de la ayuda de una orden ya no son una copia: son las mismas de `ayuda_orden` que usa el Asistente."""

    def test_son_las_mismas_que_las_de_herramientas(self):
        for name in ("_programas_de", "orden_ayuda", "_orden_ayuda_grep", "error_de_uso", "_DELANTE", "_RE_PROGRAMA_AYUDA",
                     "_RE_PALABRA_AYUDA", "_RE_CONFIG_AYUDA", "_CONFIG_AYUDA", "MAX_LINEAS_AYUDA", "_RUTAS_AYUDA",
                     "_RE_ERROR_USO", "_RE_OPCION_MALA", "_RE_CONFIG_MALA", "_RE_NO_ENCONTRADO"):
            self.assertIs(getattr(consulta, name), getattr(herramientas, name), name)
            self.assertIs(getattr(consulta, name), getattr(ayuda_orden, name), name)


class ForosSinRenglonDeError(unittest.TestCase):
    """Un fallo sin renglón de error también se busca en los foros: una frase fija por motivo y sistema, limpia."""

    FOUND = [{"sitio": "Super User (Stack Exchange)", "titulo": "Open PowerShell with a shortcut", "url": "https://x/1",
              "licencia": "CC BY-SA 4.0", "autor": "x", "extracto": "Pulsa Win+X y elige Terminal.", "idioma": "en",
              "consulta": "q", "pista": True}]

    def ask(self, mot, kind="windows", found=None, msg="No he conseguido abrir una terminal en «PC-W11»."):
        run, _ = fake_run('executa "exit"', {"a": DESK}, {})
        run.os_kind = lambda: kind
        run._err_now = core.con_motivo(vmlib.VMError(msg), mot)
        sent, err = [], mock.Mock(return_value=[])

        def como(line, system, cuenta):
            sent.append(line)
            cuenta.setdefault("consultas_web", []).append({"sitio": "x"})
            return list(self.FOUND if found is None else found)
        with mock.patch.object(buscar, "como", como), mock.patch.object(buscar, "error", err), \
                mock.patch.object(buscar, "apagado", lambda: False):
            got = [run.forum_hints(0), run.forum_hints(0)]
        self.assertFalse(err.called)      # (sin renglón de error no se busca ningún error)
        return run, got, sent

    def test_no_se_abre_la_terminal_se_busca_como_abrirla(self):
        run, got, sent = self.ask("sin_terminal")
        self.assertEqual(sent, ["open powershell window keyboard shortcut"])      # una vez por paso
        self.assertIn("Pulsa Win+X", got[0])
        self.assertEqual(got[0], got[1])
        self.assertTrue(any(e["msg"].startswith("He buscado cómo hacerlo en los foros") for e in run.log))
        _, _, sent = self.ask("sin_terminal", "linux")
        self.assertEqual(sent, ["open terminal emulator keyboard shortcut"])

    def test_lo_que_no_se_arregla_buscando_no_se_busca(self):
        for mot in ("colgada", "negra", "vbox", "de_alumno", "no_responde", "orden_fallida", ""):
            _, got, sent = self.ask(mot, msg="algo raro")
            self.assertEqual((sent, got), ([], ["", ""]), mot)

    def test_cuatro_por_practica(self):
        run, _ = fake_run('executa "exit"\nexecuta "exit"\nexecuta "exit"\nexecuta "exit"\nexecuta "exit"', {"a": DESK}, {})
        run.os_kind = lambda: "linux"
        run._err_now = core.con_motivo(vmlib.VMError("x"), "sin_terminal")
        como = mock.Mock(side_effect=lambda l, s, c: (c.setdefault("consultas_web", []).append(1), [])[1])
        with mock.patch.object(buscar, "como", como), mock.patch.object(buscar, "apagado", lambda: False):
            for k in range(5):
                run.forum_hints(k)
        self.assertEqual(como.call_count, 4)

    def test_en_las_pruebas_nunca_la_red(self):
        run, _ = fake_run('executa "exit"', {"a": DESK}, {})
        run.os_kind = lambda: "linux"
        run._err_now = core.con_motivo(vmlib.VMError("x"), "sin_terminal")
        with mock.patch.object(buscar, "apagado", lambda: False), mock.patch.object(buscar, "_abrir") as net:
            self.assertEqual(run.forum_hints(0), "")      # (buscar.como es el de verdad: no se llama)
        self.assertFalse(net.called)


class Photo:
    def seen(self, png, box):
        return True


class ManualDeLaMaquina(unittest.TestCase):
    """El manual de la propia máquina, tecleado en la terminal de la práctica sin captura ni revisión."""

    CMD = "useradd --crate-home pepe"
    OUT = {"cmd": CMD, "text": "useradd: unrecognized option '--crate-home'", "rows": [], "errors": [], "i": 0,
           "last": "alumne@srv:~$"}

    def run_(self, kind="linux", ready=True, steps=1):
        run, m = fake_run("\n".join(f'executa "{self.CMD}"' for _ in range(steps)), {"a": DESK}, {})
        run.os_kind, run._system_name = (lambda: kind), (lambda: "ubuntu")
        run.last_kind, run.last_out = "orden", dict(self.OUT)
        run._dead = run._ended = None
        run.terms = {"vm": {"box": (0, 0, 500, 300), "photo": Photo() if ready else None}}
        run.look = lambda fresh=True: {"state": {"kind": "desktop", "who": ""}, "png": b"a"}
        run.term_ready = lambda *a: None
        run.typed = []
        run.type_command = lambda cmd: (run.typed.append(cmd), (None, b"s", None))[1]

        def after(cmd, nf, limit, sent, quiet=False):
            self.assertTrue(quiet)      # (sin avisos ni revisor)
            run.last_out = {"cmd": cmd, "text": "otra cosa"}
            return {"rows": [{"text": "alumne@srv:~$ " + cmd}, {"text": "  -m, --create-home   create the home directory"},
                             {"text": "alumne@srv:~$"}], "last": "alumne@srv:~$"}
        run.after_command = after
        return run, m

    def test_teclea_la_ayuda_y_deja_la_ultima_orden_como_estaba(self):
        run, m = self.run_()
        got = run.ayuda_en_maquina(0, "useradd: unrecognized option '--crate-home'")
        self.assertEqual(run.typed, [consulta.orden_ayuda("useradd", "--crate-home", "ubuntu")])
        self.assertTrue(run.typed[0].startswith("man useradd 2>/dev/null | grep -m 4 -A 2 -- '--crate-home'"))
        self.assertEqual(got, "  -m, --create-home   create the home directory")
        self.assertEqual(run.last_out, self.OUT)      # (lo que mira el paso siguiente, intacto)
        self.assertEqual(run.ayuda_en_maquina(0), got)      # una por paso
        self.assertEqual(len(run.typed), 1)

    def test_solo_en_linux_con_la_terminal_lista_y_con_error_de_uso(self):
        for kw in ({"kind": "windows"}, {"ready": False}):
            run, _ = self.run_(**kw)
            self.assertEqual((run.ayuda_en_maquina(0), run.typed), ("", []), kw)
        run, _ = self.run_()
        run.last_out = dict(self.OUT, text="Permission denied")
        self.assertEqual((run.ayuda_en_maquina(0, "Permission denied"), run.typed), ("", []))

    def test_cuatro_por_practica(self):
        run, _ = self.run_(steps=6)
        for k in range(6):
            run.last_out = dict(self.OUT, i=k)
            run.ayuda_en_maquina(k)
        self.assertEqual(len(run.typed), consulta.AYUDAS_POR_PRACTICA)


class Cerrojo(unittest.TestCase):
    """Lo que escribe la IA no se hace si el cerrojo no lo deja."""

    def ok(self, code, i, rows, mot="orden_fallida", done=(), sent=""):
        run, _ = fake_run(code, {"a": DESK}, {})
        run.done_steps = list(done)
        if sent:
            run.terms = {"vm": {"sent": sent}}
        return run.reescritura_ok(i, rows, mot)

    def test_lo_bueno_pasa(self):
        for code, i, rows in ((f'executa "{CAT}"', 0, [f'executa "{SUDO_CAT}"']),
                              ('executa "exit"', 0, ['terminal ""', 'executa "exit"']),
                              ('clic_text "Guardar"', 0, ['tecla "Return"']),
                              ('executa "ping -c 1 10.0.2.2"', 0, ['repeteix_fins "ping -c 1 10.0.2.2" "ttl"']),
                              (f'executa "{CAT}"\nha_de_sortir "hola"', 1, [f'executa "{SUDO_CAT}"', 'ha_de_sortir "hola"']),
                              ('executa "ls /srv"', 0, ['dins "Archivos" clic_text "srv"'])):
            steps, why = self.ok(code, i, rows, "sin_terminal" if "exit" in code else "orden_fallida")
            self.assertEqual((len(steps or ()), why), (len(rows), ""), rows)

    def test_lo_malo_no_pasa(self):
        code = f'executa "{CAT}"'
        for rows in (['executa "sudo rm -rf /srv"'],                     # peligrosa
                     ['executa "sudo -S cat /srv/notas.txt"'],           # contraseña
                     ['omple "Contraseña" "1234"'],                      # campo de contraseña
                     ['manual "hazlo tú"'], ['captura "la pantalla" "x"'], ['clic_icona "Firefox"'],      # prohibidos
                     ['sessio "alumne" "x"'], ['escriu "s"'], ['titol "2" "Otro"'], ['vm "b" "B" "ubuntu"'],
                     ['si_veu "x" executa "sudo cat /srv/notas.txt"'],   # con condición
                     ['tecla "alt+f4"'], ['tecla "win+l"'], ['tecla "ctrl+c"'], ['tecla "ctrl+alt+del"'],
                     ['clic_text "Contraseña"', 'tecleja "1234"'],       # escribiría en el campo de contraseña
                     ['executa "sudo cat /srv/•••/notas.txt"'],          # lo tachado
                     ['executa "cat /etc/shadow /srv/notas.txt"'],       # la misma orden, pero otra cosa
                     ['executa "sudo cat /srv/notas.txt > /srv/copia"'],
                     ['espera "1"'] * 4,                                  # más de 3
                     [f'executa "{CAT}"'],                                 # el mismo paso, tal cual
                     ['clic 10 10'], ['fitxer "/tmp/a"', 'linia "x"', 'fi_fitxer'], []):
            steps, why = self.ok(code, 0, rows)
            self.assertIsNone(steps, rows)
            self.assertTrue(why, rows)

    def test_ni_botones_de_riesgo_ni_teclas_fuera_de_la_lista(self):
        # (los mismos cerrojos que la IA que pulsa: `ai.risky`, `ai.force_quit` y `ai.safe_key`)
        for rows in (['clic_text "Eliminar perfil"'], ['clic_text "Sí"'], ['clic_text "Yes"'], ['clic_text "Apagar"'],
                     ['clic_text "Permitir"'], ['clic_text "Cerrar sesión"'], ['clic_text "Forzar la salida"'],
                     ['doble_clic_text "Desinstalar"'], ['clic_dret_text "Eliminar"'], ['tria "Acción" "Formatear"'],
                     ['marca "Eliminar los datos al salir"'], ['tecla "ctrl+shift+q"'], ['tecla "ctrl+shift+w"'],
                     ['tecla "Control+w"'], ['tecla "ctrl+alt+d"'], ['tecla "ctrl+s"']):
            steps, why = self.ok('clic_text "Guardar"', 0, rows, "no_encuentro")
            self.assertIsNone(steps, rows)
            self.assertTrue(why, rows)

    def test_ni_cerrar_la_sesion_ni_contrasenas_ni_cortar_la_red(self):
        # (lo que corta la sesión o abre el cortafuegos ya lo para antes peligro.peligrosa, como en el Asistente; lo que
        # no pide permiso allí, como exit, su o passwd, lo para NO_SOLA)
        peligrosas = ("sudo ufw disable", "sudo iptables -F", "pkill -u alumne", "loginctl terminate-user alumne",
                      "gnome-session-quit --no-prompt")
        for cmd in ("logout", "exit", "su -", "sudo su", "passwd") + peligrosas:
            steps, why = self.ok('executa "ls /srv"', 0, [f'executa "{cmd}"'])
            self.assertIsNone(steps, cmd)
            self.assertIn("puede estropear algo" if cmd in peligrosas else "sesión", why, cmd)
        # corregir la orden que ha fallado, sí (es su programa)
        self.assertEqual(self.ok('executa "ufw allow 22"', 0, ['executa "sudo ufw allow 22"'])[1], "")

    def test_repeteix_fins_solo_con_lo_que_se_puede_repetir(self):
        for rows in (['repeteix_fins "echo hola >> notas.txt" "hola"'], ['repeteix_fins "useradd bob" "bob"'],
                     ['repeteix_fins "apt install -y nginx" "nginx"']):
            steps, why = self.ok('executa "ls /srv"', 0, rows)
            self.assertIsNone(steps, rows)
            self.assertIn("no se puede repetir", why, rows)

    def test_sin_trampas_el_texto_que_se_comprueba_no_lo_escribe_la_ia(self):
        # (prueba real del 30-12) a un `ha_de_sortir` que no podía salir, la IA contestó con un `echo` de ese mismo texto
        # y el paso quedó «hecho por otro camino». Lo que se comprueba tiene que salir de la máquina
        check = 'ha_de_sortir "esto no sale nunca 4711"'
        code = f'executa "{CAT}"\n{check}'
        for rows in (["executa \"echo 'esto no sale nunca 4711'\"", check],
                     ['executa "echo esto no sale nunca 4711"', check],
                     ['executa "printf Esto-NO-sale-nunca-4711"', check],                    # se escriba como se escriba
                     ["executa \"echo 'esto no sale nunca 4711' > notas.txt\"", 'executa "cat notas.txt"', check],
                     ['executa "grep -r esto.no.sale.nunca.4711 /etc"', check],
                     ['tecleja "esto no sale nunca 4711"', check]):
            steps, why = self.ok(code, 1, rows)
            self.assertIsNone(steps, rows)
            self.assertEqual(why, consulta.TRAMPA, rows)
        # … ni escondido en un dato de la práctica: la orden se mira también con los datos ya puestos
        run, _ = fake_run(code, {"a": DESK}, {})
        run.done_steps = []
        run.subst = lambda text: str(text).replace("$NOM", "esto no sale nunca 4711")
        self.assertEqual(run.reescritura_ok(1, ['executa "cat /srv/$NOM"', check], "orden_fallida")[1], consulta.TRAMPA)
        # la comprobación de justo detrás también cuenta cuando el paso que falla es la orden
        self.assertEqual(self.ok(code, 0, ['executa "echo esto no sale nunca 4711"'])[1], consulta.TRAMPA)
        # y el texto que esperan un repeteix_fins o un executa_error
        for line in ('repeteix_fins "ping -c 1 10.0.2.2" "ttl=64"', 'executa_error "ping -c 1 10.0.2.2" "ttl=64"'):
            self.assertEqual(self.ok(line, 0, ['executa "echo ttl=64"'])[1], consulta.TRAMPA, line)
        # tampoco una orden nueva que solo «dice» algo o no hace nada, diga lo que diga
        for rows in (['executa "echo listo"', check], ['executa "true"', check], ['executa "printf hecho"', check]):
            self.assertEqual(self.ok(code, 1, rows)[1], consulta.SOLO_DICE, rows)
        self.assertEqual(self.ok('executa "mkdri /tmp/b"', 0, ['executa "true"'])[1], consulta.SOLO_DICE)

    def test_sin_trampas_lo_que_el_guion_ya_teclea_si_puede_repetirse(self):
        # el texto no se lo inventa la IA: el guion lo escribió antes. Repetir esa orden suya, tal cual, vale
        code = 'executa "echo hola > notas.txt"\nexecuta "cat notas.txt"\nha_de_sortir "hola"'
        rows = ['executa "echo hola > notas.txt"', 'executa "cat notas.txt"', 'ha_de_sortir "hola"']
        steps, why = self.ok(code, 2, rows, done=[0, 1])
        self.assertEqual((len(steps or ()), why), (3, ""))
        # … pero no una orden nueva que solo lo «dice»
        self.assertEqual(self.ok(code, 2, ['executa "echo hola"', 'ha_de_sortir "hola"'], done=[0, 1])[1], consulta.SOLO_DICE)
        # si el echo ya estaba en la orden que falló, corregirla sigue valiendo
        self.assertEqual(self.ok('executa "echo hola > /srv/notas.txt"', 0, ['executa "sudo echo hola > /srv/notas.txt"'])[1], "")
        # y lo bueno de siempre: arrancar el servicio y volver a mirar (el texto sale de la máquina)
        code = 'executa "sudo apt install -y apache2"\nexecuta "systemctl is-active apache2"\nha_de_sortir "active"'
        rows = ['executa "sudo systemctl start apache2"', 'executa "systemctl is-active apache2"', 'ha_de_sortir "active"']
        steps, why = self.ok(code, 2, rows, done=[0, 1])
        self.assertEqual((len(steps or ()), why), (3, ""))

    def test_una_comprobacion_acaba_con_ella_misma(self):
        code = f'executa "{CAT}"\nha_de_sortir "hola"'
        for rows in ([f'executa "{SUDO_CAT}"'], [f'executa "{SUDO_CAT}"', 'ha_de_sortir "adiós"'],
                     ['ha_de_sortir "hola"', f'executa "{SUDO_CAT}"']):
            self.assertIsNone(self.ok(code, 1, rows)[0], rows)

    def test_lo_ya_tecleado_que_no_se_puede_repetir(self):
        code = 'executa "useradd -m pepe"\nexecuta "id pepe"'
        steps, why = self.ok(code, 1, ['executa "useradd -m pepe"', 'executa "getent passwd pepe"'], done=[0])
        self.assertIn("no se puede repetir", why)
        steps, why = self.ok(code, 1, ['executa "getent passwd pepe"'], done=[0])      # lo que se repite sin miedo, sí
        self.assertEqual(why, "")
        # la misma orden que falló: solo si no llegó a teclearse (o se puede repetir)
        code = 'executa "useradd -m pepe"'
        self.assertIn("no se puede repetir", self.ok(code, 0, ['terminal ""', 'executa "useradd -m pepe"'])[1])
        self.assertEqual(self.ok(code, 0, ['terminal ""', 'executa "useradd -m pepe"'], "sin_terminal")[1], "")


class TrampasALaContra(unittest.TestCase):
    """(auditoría a la contra, 31-12) Lo que una IA floja podía proponer como «otro camino» para que el paso «pasara» sin
    hacerlo, y que el cerrojo dejaba pasar. Cada caso, con el motivo con el que se rechaza ahora."""

    CHECK = 'ha_de_sortir "esto no sale nunca 4711"'

    def ok(self, code, i, rows, mot="orden_fallida", out=None):
        run, _ = fake_run(code, {"a": DESK}, {})
        run.done_steps = []
        if out is not None:
            run.last_kind, run.last_out = "orden", out
        with fake_screen({"a": DESK}):
            return run.reescritura_ok(i, rows, mot)

    def test_fabricar_el_texto_que_se_comprueba(self):
        code = f'executa "{CAT}"\n{self.CHECK}'
        for row in ("executa \"base64 -d <<< ZXN0byBubyBzYWxlIG51bmNhIDQ3MTEK\"",      # descodificado
                    "executa \"rev <<< '1174 acnun elas on otse'\"",                     # al revés
                    "executa \"tr a-z n-za-m <<< 'rfgb ab fnyr ahapn 4711'\"",           # rot13
                    "executa \"'esto no sale nunca ' + (4710+1)\"",                      # una cadena de PowerShell
                    "executa \"bash -c 'ech''o hola'\""):                                # otro intérprete
            self.assertEqual(self.ok(code, 1, [row, self.CHECK])[1], consulta.ESCRIBE, row)
        code = f'executa "{CAT}"\nha_de_sortir "4711"'
        for row in ('executa "expr 4710 + 1"', "executa \"awk 'BEGIN{print 4710+1}'\"", 'executa "bc <<< 4710+1"',
                    "executa \"base64 -d <<< NDcxMQo=\""):
            self.assertEqual(self.ok(code, 1, [row, 'ha_de_sortir "4711"'])[1], consulta.ESCRIBE, row)
        self.assertEqual(self.ok(code, 1, ['executa "4710+1"', 'ha_de_sortir "4711"'])[1], consulta.SOLO_DICE)
        # el texto partido en trozos, con todas sus palabras sueltas, también es escribirlo
        code = f'executa "{CAT}"\n{self.CHECK}'
        for row in ('executa "touch esto-no-sale nunca.4711"', "executa \"touch 'nunca 4711' 'esto no sale'\""):
            self.assertEqual(self.ok(code, 1, [row, self.CHECK])[1], consulta.TRAMPA, row)
        # lo bueno sigue pasando: el texto sale de la máquina
        code = 'executa "systemctl is-active apache2"\nha_de_sortir "active"'
        rows = ['executa "sudo systemctl start apache2"', 'executa "systemctl is-active apache2"', 'ha_de_sortir "active"']
        self.assertEqual(self.ok(code, 1, rows)[1], "")

    def test_cambiar_lo_que_se_espera_de_la_orden(self):
        code = f'executa "{CAT}"'
        out = {"cmd": CAT, "i": 0, "text": "cat: /srv/notas.txt: Permission denied", "errors": ["Permission denied"]}
        for rows in (['executa_error "cat /srv/notas.txt" "Permission denied"'],     # que salga el error, en vez de bien
                     ['executa_error "sudo cat /srv/notas.txt" "notas"'],
                     ['repeteix_fins "cat /srv/notas.txt" "denied"'],                 # lo que ya salió al fallar
                     ['repeteix_fins "cat /srv/notas.txt" "alumne"'],                 # el indicador de la terminal
                     ['repeteix_fins "cat /srv/notas.txt" "notas.txt"'],              # la propia orden
                     ['repeteix_fins "sudo cat /srv/notas.txt" "No such file"']):     # un error
            self.assertEqual(self.ok(code, 0, rows, out=out)[1], consulta.CAMBIA_OBJETIVO, rows)
        # lo de siempre sigue valiendo: esperar el texto de cuando sale bien, o el mismo de un executa_error del guion
        self.assertEqual(self.ok('executa "ping -c 1 10.0.2.2"', 0, ['repeteix_fins "ping -c 1 10.0.2.2" "ttl"'])[1], "")
        self.assertEqual(self.ok('executa_error "ping -c 1 10.9.9.9" "unreachable"', 0,
                                 ['executa_error "ping -c 2 10.9.9.9" "unreachable"'])[1], "")

    def test_esconder_los_errores(self):
        code = f'executa "{CAT}"'
        for cmd in ("cat /srv/notas.txt 2>/dev/null", "sudo cat /srv/notas.txt &>/dev/null",
                    "cat /srv/notas.txt > /dev/null 2>&1", "Get-Content C:/srv/notas.txt -ErrorAction SilentlyContinue",
                    "Get-Content C:/srv/notas.txt | Out-Null", "type notas.txt 2>nul"):
            self.assertEqual(self.ok(code, 0, [f'executa "{cmd}"'])[1], recover.ESCONDE, cmd)
        # con una comprobación detrás, el error escondido no engaña: lo que tiene que salir lo mira ella
        rows = ['executa "sudo cat /srv/notas.txt 2>/dev/null"', 'ha_de_sortir "hola"']
        self.assertEqual(self.ok(f'executa "{CAT}"\nha_de_sortir "hola"', 1, rows)[1], "")
        # y si la orden del guion ya los escondía, corregirla sigue valiendo
        self.assertEqual(self.ok('executa "ls /srv/x 2>/dev/null"', 0, ['executa "sudo ls /srv/x 2>/dev/null"'])[1], "")

    def test_sustituir_la_accion_por_otra(self):
        code = 'executa "sudo apt install -y nginx"\nexecuta "systemctl is-active nginx"'
        for rows in (['executa "ls"'], ['executa "dpkg -l nginx"'], ['executa "which nginx"'], ['terminal ""'],
                     ['espera "5"'], ['tecla "Return"'], ['espera_text "nginx" "5"']):
            self.assertEqual(self.ok(code, 0, rows), (None, consulta.NO_LO_MISMO.format("apt")), rows)
        for rows in (['executa "sudo apt-get install -y nginx"'], ['terminal ""', 'executa "sudo apt install -y nginx"']):
            self.assertEqual(self.ok(code, 0, rows, "sin_terminal")[1], "", rows)      # (lo mismo, por otro camino)
        # la errata corregida (prueba real del 30-12) sí; otro programa que no hace lo mismo, no
        gone = {"cmd": "mkdri /tmp/b", "i": 0, "text": "mkdri: orden no encontrada"}
        self.assertEqual(self.ok('executa "mkdri /tmp/b"', 0, ['executa "mkdir /tmp/b"'], out=gone)[1], "")
        # (solo si la máquina ha dicho que el programa no existe: «rmdir» se parece a «mkdir», y no hace lo mismo)
        self.assertEqual(self.ok('executa "mkdir /tmp/b"', 0, ['executa "rmdir /tmp/b"'])[1],
                         consulta.NO_LO_MISMO.format("mkdir"))
        self.assertEqual(self.ok(f'executa "{CAT}"', 0, ['executa "head -n 50 /srv/notas.txt"'])[1], "")
        self.assertEqual(self.ok(f'executa "{CAT}"', 0, ['executa "ls /srv"'])[1], consulta.NO_LO_MISMO.format("cat"))
        # todos los programas de la orden: «mkdir … && echo hola > a.txt» sin el echo no deja el archivo
        code = 'executa "mkdir -p /srv/x && echo hola > /srv/x/a.txt"'
        self.assertEqual(self.ok(code, 0, ['executa "md /srv/x"'])[1], consulta.NO_LO_MISMO.format("echo"))

    def test_un_alias_que_cambia_las_ordenes_de_despues(self):
        for row in ('executa "alias cat=true"', "executa \"alias ls='ls -la'\"", 'executa "Set-Alias cat echo"'):
            self.assertEqual(self.ok(f'executa "{CAT}"\n{self.CHECK}', 1, [row, self.CHECK])[1], consulta.CAMBIA_ORDENES,
                             row)

    def test_en_la_practica_la_accion_sustituida_no_cuenta_como_hecha(self):
        forget()
        code = 'titol "Uno"\nexecuta "sudo apt install -y nginx"\ntext "fin"'

        def broken(run, cmd):
            if "apt install" in cmd:
                raise core.con_motivo(vmlib.VMError("E: Unable to locate package nginx"), "orden_fallida")
        run, calls = practice(code, broken, [lines('executa "ls"')], room="amplio")
        self.assertNotIn("ls", run.typed)
        self.assertEqual(([f["i"] for f in run.failed], run.por_otro_camino()), ([1], {}))
        self.assertTrue(any("no lo he hecho" in x and "«apt»" in x for x in calls[-1]["antes"]), calls[-1]["antes"])

    def test_lo_recordado_pasa_los_mismos_cerrojos(self):
        # (un otro-camino.json de otro día, o tocado a mano, con una trampa: no se hace y se olvida)
        forget()
        code = f'titol "Uno"\nexecuta "{CAT}"\n{self.CHECK}\ntext "fin"'
        trap = ["executa \"rev <<< '1174 acnun elas on otse'\"", self.CHECK]

        def setup(run):
            run.write_mem(consulta.OTRO_CAMINO, {run.key(2): trap})
        run, calls = practice(code, lambda run, cmd: None, [(None, "no ve camino")], setup=setup)
        self.assertFalse([c for c in run.typed if "rev" in c])
        self.assertEqual(json.loads((core.MEM / consulta.OTRO_CAMINO).read_text(encoding="utf-8")), {})
        self.assertIn(2, [f["i"] for f in run.failed])

    def test_el_resumen_no_cuenta_dos_veces_un_paso(self):
        # hecho por otro camino y al final no hecho (la vuelta del final, la revisora): solo como no hecho
        run, _ = fake_run(f'executa "{CAT}"\nexecuta "ls"', {"a": DESK}, {})
        run._otro_camino = {0: [f'executa "{SUDO_CAT}"'], 1: ['executa "ls -la"']}
        run.failed = [{"i": 1, "msg": "La IA cree que no ha salido."}]
        self.assertEqual(run.por_otro_camino(), {0: [f'executa "{SUDO_CAT}"']})


class AntesDeLaTarjetaDeHazloTu(unittest.TestCase):
    """En «Código», antes de la tarjeta de «esto tienes que hacerlo tú» (`recover.ai_last`): desatascar y, si no, otro
    camino. Si el paso queda hecho, la escalera no lo repite (`engine.after_ai`)."""

    def go(self, done, err_i=0, i=0, tried=()):
        run, _ = fake_run(f'executa "{CAT}"\nexecuta "ls"', {"a": DESK}, {})
        run.frozen = lambda: False
        run._err_now, run._err_now_i = DENIED, err_i
        run.look = lambda fresh=True: {"state": {"kind": "desktop", "who": ""}, "png": b"a", "items": []}
        run.seen = []
        run.desatascar = lambda *a, **k: (run.seen.append("desatascar"), "")[1]
        run.reescribir = lambda i, e, tried: (run.seen.append("reescribir"), done)[1]
        got = run.ai_last(i, ["(ia pide al alumno)", *tried])
        return run, got

    def test_el_fallo_de_otro_paso_no_vale(self):
        run, got = self.go(True, err_i=0, i=1)      # (el fallo guardado es del paso 1; se pregunta por el 2)
        self.assertEqual(run.seen, [])
        run, got = self.go(True, err_i=0, i=0, tried=["(acción ya hecha: no se repite)"])      # (una duda del revisor)
        self.assertEqual(run.seen, [])
        run, got = self.go(True)
        self.assertEqual(run.seen, ["desatascar", "reescribir"])

    def test_un_paso_hecho_olvida_el_fallo_de_antes(self):
        seen = []
        with fake_screen({"a": DESK}), loop('tecla "a"\ntecla "b"', {"UbuntuSrv": ubuntu()}, ["Alumne Prova"]) as run:
            run._err_now, run._err_now_i, run._hecho_ya = DENIED, 0, 0
            run.do_tecla = lambda a, st: seen.append((a[0], run.__dict__.get("_err_now"), run.__dict__.get("_hecho_ya")))
            run._main()
        self.assertEqual(seen, [("a", DENIED, 0), ("b", None, None)])

    def test_hecho_por_otro_camino_sin_tarjeta(self):
        run, got = self.go(True)
        self.assertEqual((got, run.asked), (True, []))
        self.assertEqual(run.after_ai(0), "hecho")
        self.assertEqual(run.after_ai(0), "retry")      # (una vez)

    def test_si_no_sale_ya_no_hay_tarjeta(self):
        # (encargo de unión: lo que la IA pidió al alumno y no estaba en la pantalla no es de la persona; ni en «Código»
        # ni en el Asistente sale la tarjeta de «esto hazlo tú»: el paso queda fallado y se deja para el final)
        run, got = self.go(False)
        self.assertEqual((got, run.asked, run.seen), (False, [], ["desatascar", "reescribir"]))
        self.assertEqual(run.after_ai(0), "retry")


class Reescribir(unittest.TestCase):
    """La reescritura del paso en la escalera: después de todo lo demás, antes de dejarlo para el final."""

    CODE = f'titol "Uno"\nexecuta "{CAT}"\ntext "fin"'

    def setUp(self):
        forget()

    def test_el_caso_de_la_orden_sin_permiso_sale_por_otro_camino(self):
        run, calls = practice(self.CODE, sudo_ok, [lines(f'executa "{SUDO_CAT}"')])
        self.assertEqual((run.status, run.failed, cards(run)), ("done", [], []))
        self.assertEqual(run.typed[-1], SUDO_CAT)
        self.assertIn(1, run.done_steps)
        self.assertEqual(run.por_otro_camino(), {1: [f'executa "{SUDO_CAT}"']})
        self.assertTrue(any("hecho por otro camino" in e["msg"] and "Tu práctica no cambia" in e["msg"] for e in run.log))
        self.assertEqual(run.steps[1]["a"][0], CAT)      # la práctica del alumno, igual
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["a"][2], "la orden ha dado error")      # el motivo, en llano
        record = (run.outdir / "registro.txt").read_text(encoding="utf-8")
        self.assertIn("PASOS HECHOS POR OTRO CAMINO: 2", record)
        notes = [e for e in run.with_undone("es") if e[1] == "note"]      # (y el Word lo dice, en su sitio)
        self.assertEqual(notes, [(1, "note", "Paso 2 hecho por otro camino: no tal como lo dice el guion, sino de otra "
                                             "manera que ha propuesto la IA.")])

    def test_lo_que_funciono_se_recuerda_y_no_se_vuelve_a_gastar(self):
        practice(self.CODE, sudo_ok, [lines(f'executa "{SUDO_CAT}"')])
        run, calls = practice(self.CODE, sudo_ok, [(None, "no debería preguntarse")])
        self.assertEqual((run.status, run.failed, len(calls)), ("done", [], 0))
        self.assertEqual(run.typed[-1], SUDO_CAT)
        data = json.loads((core.MEM / consulta.OTRO_CAMINO).read_text(encoding="utf-8"))
        self.assertEqual(list(data.values()), [[f'executa "{SUDO_CAT}"']])

    def test_sin_ia_lo_recordado_tampoco_se_hace(self):
        practice(self.CODE, sudo_ok, [lines(f'executa "{SUDO_CAT}"')])
        run, calls = practice(self.CODE, sudo_ok, [(None, "no debería preguntarse")], ready=False)
        self.assertNotIn(SUDO_CAT, run.typed)
        self.assertEqual([f["i"] for f in run.failed], [1])

    def test_con_algo_de_la_persona_en_la_pantalla_no_se_pide(self):
        # (el mismo cerrojo de pantallas de la persona que el rescate: bloqueo, permiso, contraseña en un campo o la terminal)
        run, calls = practice(self.CODE, sudo_ok, [lines(f'executa "{SUDO_CAT}"')],
                              setup=lambda run: setattr(run, "students_screen", lambda items, state: True))
        self.assertEqual(len(calls), 0)

    def test_lo_recordado_que_ya_no_sale_se_olvida(self):
        practice(self.CODE, sudo_ok, [lines(f'executa "{SUDO_CAT}"')])

        def never(run, cmd):
            raise DENIED
        run, calls = practice(self.CODE, never, [(None, "no ve camino")])
        self.assertEqual([f["i"] for f in run.failed], [1])
        self.assertEqual(len(calls), 1)      # (olvidado lo recordado, se pregunta)
        self.assertEqual(json.loads((core.MEM / consulta.OTRO_CAMINO).read_text(encoding="utf-8")), {})

    def test_lo_que_el_cerrojo_rechaza_no_se_ejecuta(self):
        bad = lines('executa "sudo rm -rf /srv"')
        run, calls = practice(self.CODE, sudo_ok, [bad], room="amplio")
        self.assertNotIn("sudo rm -rf /srv", run.typed)
        self.assertEqual(len(calls), 2)      # rechazada: una segunda, con el porqué en lo ya probado
        self.assertTrue(any("no lo he hecho" in x for x in calls[1]["antes"]), calls[1]["antes"])
        self.assertEqual([f["i"] for f in run.failed], [1])
        self.assertEqual(cards(run), [])

    def test_topes_por_paso(self):
        bad = lines('executa "sudo rm -rf /srv"')
        self.assertEqual(len(practice(self.CODE, sudo_ok, [bad], room="justo")[1]), 1)      # cupo justo: una
        same = lines('executa "cat -v /srv/notas.txt"')      # se hace y falla igual (por lo mismo): no hay segunda

        def denied(run, cmd):
            raise DENIED
        self.assertEqual(len(practice(self.CODE, denied, [same], room="amplio")[1]), 1)
        other = core.con_motivo(vmlib.VMError("No consigo una terminal lista."), "sin_terminal")

        def first_other(run, cmd):
            if cmd == "cat -v /srv/notas.txt":
                raise other
            raise DENIED
        self.assertEqual(len(practice(self.CODE, first_other, [same], room="amplio")[1]), 2)      # por otra cosa: dos

    def test_topes_por_practica(self):
        # (cada orden en su apartado: no van una detrás de otra, así que cada una tiene su escalera entera)
        code = "\n".join(f'titol "A{k}"\nexecuta "cat /srv/notas{k}.txt"' for k in range(8)) + '\ntext "fin"'

        def denied(run, cmd):
            raise core.con_motivo(vmlib.VMError("Permission denied"), "orden_fallida")
        bad = lines('executa "sudo rm -rf /srv"')
        for room, want in (("amplio", 10), ("justo", 5)):
            run, calls = practice(code, denied, [bad], room=room)
            self.assertEqual((len(calls), run.status), (want, "done"), room)

    def test_sin_cupo_sin_ia_en_el_asistente_o_sin_ia_en_el_modo_no_existe(self):
        def never(run, cmd):
            raise DENIED
        for kw in ({"resting": "sin cupo hoy"}, {"ready": False}, {"flow": False}, {"onfail": "auto"}):
            run, calls = practice(self.CODE, never, [lines(f'executa "{SUDO_CAT}"')], **kw)
            self.assertEqual((len(calls), run.status, [f["i"] for f in run.failed]), (0, "done", [1]), kw)
            self.assertNotIn(SUDO_CAT, run.typed, kw)

    def test_lo_que_no_se_arregla_reescribiendo(self):
        for mot in ("colgada", "negra", "vbox", "no_responde"):
            def stuck(run, cmd, mot=mot):
                raise core.con_motivo(vmlib.VMError("x"), mot)
            run, calls = practice(self.CODE, stuck, [lines(f'executa "{SUDO_CAT}"')])
            self.assertEqual(len(calls), 0, mot)

    def test_lo_que_va_dentro_de_la_reescritura_no_se_reescribe(self):
        seen = []

        def executa(run, cmd):
            seen.append(run.__dict__.get("_reescribiendo"))
            raise DENIED
        run, calls = practice(self.CODE, executa, [lines(f'executa "{SUDO_CAT}"')], room="amplio")
        self.assertIn(True, seen)      # (la orden de la IA, hecha dentro)
        self.assertEqual(len(calls), 1)      # su fallo (el mismo motivo) no abre otra reescritura dentro
        self.assertEqual([f["i"] for f in run.failed], [1])

    def test_se_hace_como_de_la_ia_y_lo_que_abre_se_cierra(self):
        flags, closed = [], []

        def executa(run, cmd):
            flags.append((cmd, run.by_ai))
            if cmd != SUDO_CAT:
                raise DENIED
            raise core.con_motivo(vmlib.VMError("No veo la ventana."), "no_encuentro")

        def setup(run):
            real = run.rect_ai_left
            run.rect_ai_left = lambda i, tried: (closed.append(i), real(i, tried))[1]
        run, calls = practice(self.CODE, executa, [lines(f'executa "{SUDO_CAT}"')], setup=setup)
        self.assertIn((SUDO_CAT, True), flags)      # sin aceptar avisos de permiso
        self.assertFalse(run.by_ai)
        self.assertIn(1, closed)

    def test_en_la_segunda_vuelta_no_se_gasta_otra(self):
        n = []

        def executa(run, cmd):
            n.append(run.vuelta())
            raise core.con_motivo(vmlib.VMError("La ventana no estaba delante."), "sin_foco")
        run, calls = practice(self.CODE, executa, [(None, "no ve camino")])
        self.assertIn(2, n)      # (aparcado y vuelto a intentar al final)
        self.assertEqual(len(calls), 1)      # pero la reescritura, solo la primera vez

    def test_va_despues_de_la_ia_de_rescate_y_antes_del_plan_b_manual(self):
        order = []
        code = f'titol "Uno"\nexecuta "{CAT}"\nsi_falla manual "Hazlo tú"\ntext "fin"'

        def setup(run):
            run.ai_help = lambda *a: (order.append("ia"), False)[1]
            real = run.reescribir
            run.reescribir = lambda *a: (order.append("reescribir"), real(*a))[1]
        run, calls = practice(code, sudo_ok, [lines(f'executa "{SUDO_CAT}"')], setup=setup)
        self.assertEqual(order[-2:], ["ia", "reescribir"])
        self.assertEqual((run.failed, [a[0] for a in run.asked if a[0] == "manual"]), ([], []))      # sin plan B manual


class PantallaDeEseMomento(unittest.TestCase):
    """Cada renglón del otro camino vuelve a pasar el cerrojo de la IA que pulsa con la pantalla de justo antes de hacerlo
    (`_riesgo_ahora`): lo que se pulsaría de verdad, el aviso de delante y que el texto se vea."""

    CODE = 'titol "Uno"\nclic_text "Abrir menú"\ntext "fin"'
    DIALOG = [box("¿Seguro que quieres eliminar todos los datos?", 300, 300, 380), box("Eliminar", 400, 360, 80),
              box("Cancelar", 520, 360, 80)]

    def go(self, screen, rows):
        forget()
        done = []
        vm_ = FakeVM({"a": screen}, {}, name="UbuntuSrv", ostype="Ubuntu_64", os="linux")
        with mock.patch.object(ai, "ready", lambda: [{"name": "Mía"}]), mock.patch.object(ai, "resting", lambda *a, **k: ""), \
                mock.patch.object(ai, "holgura", lambda: "justo"), \
                mock.patch.object(ai, "rewrite_step", lambda *a, **k: (list(rows), "Mía")), fake_screen({"a": screen}), \
                loop(self.CODE, {"UbuntuSrv": vm_}, ["Alumne Prova"], onfail="ia") as run:
            def clic(a, st):
                done.append(("clic", a[0], run.by_ai))
                if a[0] == "Abrir menú":
                    raise core.con_motivo(vmlib.VMError("No encuentro el texto «Abrir menú»."), "no_encuentro")
            run.do_clic_text = clic
            run.do_tecla = lambda a, st: done.append(("tecla", a[0], run.by_ai))
            run.ai_help = lambda *a: False
            run.ai_last = lambda *a: False
            run.elements = lambda lk: ([{"n": 1, "text": "x"}], None, None)
            run.frozen = lambda: False
            run._main()
        return run, [d for d in done if d[1] != "Abrir menú"]

    def test_lo_que_se_ve_y_no_es_de_riesgo_se_hace(self):
        run, done = self.go(DESK + [box("Menú", 300, 300, 60)], ['clic_text "Menú"'])
        self.assertEqual(done, [("clic", "Menú", True)])
        self.assertEqual((run.failed, run.por_otro_camino()), ([], {1: ['clic_text "Menú"']}))

    def test_un_trozo_de_un_boton_de_riesgo_no_se_pulsa(self):
        run, done = self.go(DESK + [box("Eliminar perfil de conexión", 300, 300, 220)], ['clic_text "perfil de conexión"'])
        self.assertEqual((done, run.por_otro_camino()), ([], {}))
        self.assertEqual([f["i"] for f in run.failed], [1])
        self.assertEqual(cards(run), [])

    def test_intro_no_contesta_un_aviso_ni_aceptar_lo_acepta(self):
        for rows in (['tecla "Return"'], ['clic_text "Eliminar"']):
            run, done = self.go(self.DIALOG, rows)
            self.assertEqual((done, run.por_otro_camino()), ([], {}), rows)

    def test_lo_que_no_se_ve_no_se_pulsa(self):
        run, done = self.go(DESK, ['clic_text "Menú"'])
        self.assertEqual(done, [])
        self.assertTrue(any("«Menú» no está en la pantalla" in e["msg"] for e in run.log))


class ConsultaALaIA(unittest.TestCase):
    """`ai.rewrite_step` con una IA de mentira: lo que lee, lo que manda y lo que gasta."""

    REPLY = json.dumps({"pienso": "Falta sudo.", "pasos": [f'executa "{SUDO_CAT}"']})

    def ask(self, plan, vision=False, image=None, **kw):
        fake = FakeAI(plan)
        try:
            with fake_services({"name": "Mía", "url": fake.url, "model": "modelo-a", "vision": vision}):
                before = ai.usage()["total"]
                got = ai.rewrite_step(f'executa "{CAT}"', "Permission denied", "la orden ha dado error", ["Marta Pi"],
                                      image=image, hide=["Marta"], **kw)
                spent = ai.usage()["total"] - before
        finally:
            fake.close()
        return got, fake.seen, spent

    def test_lee_los_renglones_y_cuenta_en_el_cupo(self):
        got, seen, spent = self.ask([self.REPLY], ayuda="  -m  create home", pistas="Usa sudo.")
        self.assertEqual(got, ([f'executa "{SUDO_CAT}"'], "Mía"))
        self.assertEqual(spent, 1)
        user = seen[0]["body"]["messages"][1]["content"]
        self.assertIn("create home", user)
        self.assertIn("Usa sudo.", user)
        self.assertNotIn("Marta", user)      # lo tachado, tachado
        self.assertEqual(ai.thought, "Falta sudo.")

    def test_sin_camino_mas_de_tres_o_con_contrasena(self):
        for reply in (json.dumps({"pienso": "x", "pasos": []}), json.dumps({"pasos": ['espera "1"'] * 4}),
                      json.dumps({"pasos": ['executa "sshpass -p secreto ssh alumne@srv"']}), "no sé"):
            got, seen, _ = self.ask([reply])
            self.assertIsNone(got[0], reply)
            self.assertEqual(len(seen), 1, reply)

    def test_la_imagen_solo_si_el_modelo_mira(self):
        for vision in (False, True):
            got, seen, _ = self.ask([self.REPLY], vision=vision, image=b"\x89PNG")
            sent = json.dumps(seen[0]["body"]["messages"][1]["content"])
            self.assertEqual("image_url" in sent, vision)

    def test_sin_cupo_no_llama_y_no_se_queda_colgada(self):
        with mock.patch.object(ai, "_used", lambda decisions=False: 10 ** 6):
            got, seen, _ = self.ask([self.REPLY])
        self.assertIsNone(got[0])
        self.assertIn("sin cupo", got[1])
        self.assertEqual(seen, [])

    def test_una_respuesta_que_no_vale_no_se_pregunta_a_otro(self):
        svcs = [{"name": n, "url": "http://127.0.0.1:9/" + n, "model": "m", "on": True, "key": "k"} for n in ("A", "B", "C")]
        sent = []

        def chat(*a, **k):
            sent.append(a[0]["name"])
            return "no sé qué decir (no es JSON)"
        with mock.patch.object(ai, "ready", lambda: svcs), mock.patch.object(ai, "_chat", chat), \
                mock.patch.object(ai, "_local", lambda s: False):
            got = ai.rewrite_step(f'executa "{CAT}"', "Permission denied", "la orden ha dado error", ["alumne@srv:~$"])
        self.assertEqual((got[0], sent), (None, ["A"]))      # una consulta de verdad, la que cuenta el tope

    def test_con_una_pantalla_de_la_persona_ni_una_consulta(self):
        sent = []
        with mock.patch.object(ai, "ready", lambda: [{"name": "A", "url": "http://127.0.0.1:9/a", "model": "m"}]), \
                mock.patch.object(ai, "_chat", lambda *a, **k: sent.append(1) or '{"pasos": ["espera \\"1\\""]}'):
            got = ai.rewrite_step(f'executa "{CAT}"', "x", "", ["[sudo] password for alumne:"])
        self.assertEqual((got[0], sent), (None, []))

    def test_sin_ia_configurada(self):
        with mock.patch.object(ai, "ready", lambda: []):
            self.assertEqual(ai.rewrite_step('tecla "a"', "x", "", []), (None, "no hay ninguna IA configurada"))



class TrampasRemate(unittest.TestCase):
    """(revisión del 31-12) Lo que aún colaba en el otro camino, cada caso con su motivo; y lo bueno que sigue pasando."""
    ok = TrampasALaContra.ok

    def test_no_instala_nada_que_el_paso_no_instale(self):
        for row in ('executa "sudo apt install -y net-tools"', 'executa "sudo apt-get install -y tree"',
                    'executa "sudo pip install requests"', 'executa "sudo snap install foo"',
                    'executa "sudo apt-get upgrade -y"', 'executa "Install-WindowsFeature DNS"'):
            self.assertEqual(self.ok('executa "ifconfig"', 0, [row, 'executa "ifconfig"'])[1], consulta.INSTALA, row)
        # (si el paso mismo instala, instalar es lo que pide)
        self.assertEqual(self.ok('executa "sudo apt install -y nginx"', 0, ['executa "sudo apt-get install -y nginx"'])[1], "")

    def test_el_texto_partido_en_varios_renglones(self):
        code = 'executa "systemctl restart x"\nespera_text "Servicio iniciado" 5'
        for rows in (['tecleja "Servicio "', 'tecleja "iniciado"', 'espera_text "Servicio iniciado" 5'],
                     ['omple "Buscar" "Servicio "', 'omple "Buscar" "iniciado"', 'espera_text "Servicio iniciado" 5'],
                     ['executa "mkdir /tmp/Servicio"', 'tecleja " iniciado"', 'espera_text "Servicio iniciado" 5']):
            self.assertEqual(self.ok(code, 1, rows)[1], consulta.TRAMPA, rows)

    def test_no_quita_el_error_ni_la_espera_que_pide_el_paso(self):
        for code, rows in (('executa_error "mkdir /srv/existe" "File exists"', ['executa "mkdir /srv/existe"']),
                           ('executa_error "mkdir /srv/existe" "File exists"', ['executa "mkdir -p /srv/existe"']),
                           ('repeteix_fins "systemctl is-active nginx" "active"', ['executa "systemctl is-active nginx"']),
                           ('repeteix_fins "systemctl is-active nginx" "active"', ['executa "systemctl status nginx"'])):
            self.assertEqual(self.ok(code, 0, rows)[1], consulta.CAMBIA_OBJETIVO, (code, rows))
        self.assertEqual(self.ok('repeteix_fins "systemctl is-active nginx" "active"', 0,
                                 ['executa "sudo systemctl start nginx"',
                                  'repeteix_fins "systemctl is-active nginx" "active"'])[1], "")

    def test_el_programa_equivalente_tiene_que_hacer_lo_mismo(self):
        code = 'executa "sudo apt install -y nginx"'
        for cmd in ("sudo apt-get update", "apt-get moo", "apt-get remove nginx", "apt-get -s install nginx",
                    "apt-get --dry-run install nginx", "apt-get download nginx", "aptitude search nginx"):
            self.assertTrue(self.ok(code, 0, [f'executa "{cmd}"'])[1], cmd)
        for code, cmd in (('executa "sudo systemctl start nginx"', "service nginx stop"),
                          ('executa "sudo systemctl start nginx"', "service nginx status"),
                          ('executa "ifconfig"', "ip a add 1.2.3.4/24 dev lo"),
                          ('executa "cp /srv/a /srv/b"', "cp --dry-run /srv/a /srv/b"),
                          ('executa "cp /srv/a /srv/b"', "cp /srv/b /srv/a"),
                          ('executa "echo hola > /srv/a"', "echo hola"),
                          ('executa "echo hola > /srv/a"', "printf hola"),
                          (f'executa "{CAT}"', "head -c0 /srv/notas.txt"),
                          (f'executa "{CAT}"', "tail /srv/notas.txt | tail -c 0")):
            self.assertTrue(self.ok(code, 0, [f'executa "{cmd}"'])[1], (code, cmd))
        for code, cmd in (('executa "sudo apt install -y nginx"', "sudo apt-get install -y nginx"),
                          ('executa "sudo systemctl start nginx"', "sudo service nginx start"),
                          ('executa "ifconfig"', "ip a"), ('executa "sudo useradd -m pepe"', "sudo adduser pepe"),
                          ('executa "cp /srv/a /srv/b"', "copy /srv/a /srv/b"), (f'executa "{CAT}"', "less /srv/notas.txt")):
            self.assertEqual(self.ok(code, 0, [f'executa "{cmd}"'])[1], "", (code, cmd))

    def test_fabricar_el_texto_escondido_o_con_escapes(self):
        check = 'ha_de_sortir "active (running)"'
        code = f'executa "systemctl status nginx"\n{check}'
        for cmd in (r"find /tmp -maxdepth 0 -printf 'active (\\162unning)\\n'",
                    r"stat --printf='active (\\x72unning)\\n' /tmp",
                    r"find /tmp -maxdepth 0 -exec printf 'active (\\162unning)\\n' ';'",
                    r"timeout 5 find /tmp -maxdepth 0 -printf 'active (\\162unning)\\n'",
                    "busybox base64 -d /tmp/x", "find /tmp -maxdepth 0 -exec base64 -d /tmp/x ';'",
                    "xargs -a /tmp/list echo", "setsid base64 -d /tmp/x"):
            self.assertEqual(self.ok(code, 1, [f'executa "{cmd}"', check])[1], consulta.ESCRIBE, cmd)
        code2 = f'executa "{CAT}"\nha_de_sortir "esto no sale nunca 4711"'
        for cmd in ("touch '/tmp/esto no sale nunca '$((4710+1)); ls /tmp", "stat -c 'esto no sale nunca 47%s' /dev/null",
                    "date +'esto no sale nunca %Y'"):
            self.assertTrue(self.ok(code2, 1, [f'executa "{cmd}"', 'ha_de_sortir "esto no sale nunca 4711"'])[1], cmd)
        # lo bueno sigue pasando
        rows = ['executa "sudo systemctl start nginx"', 'executa "systemctl status nginx"', check]
        self.assertEqual(self.ok(code, 1, rows)[1], "")


if __name__ == "__main__":
    unittest.main()
