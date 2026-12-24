"""Pruebas de los pasos de órdenes (`steps_term.py`) y de las piezas de `vm.py` que leían una terminal.

Las órdenes se prueban delante de una consola de texto de mentira que se DIBUJA con el tipo de letra de verdad de la
consola de Linux: así pasan por el camino de verdad (term, glyphs, screen), que la lee exacta y deprisa.

    .venv/bin/python -m unittest tests_steps_term -v
"""
import testkit  # noqa: F401
import contextlib
import hashlib
import io
import re
import unittest
from unittest import mock

import numpy as np
from PIL import Image

import core
import engine
import glyphs
import steps_term
import term
import testkit
import vm
from testkit import box, loop

FONT = {}
for _k, _c in glyphs._console_font().items():
    FONT.setdefault(_c, _k)


def draw(rows, cols=80, height=25):
    """Una consola de texto de 640×400 con esos renglones, letra a letra con el tipo de la consola."""
    a = np.zeros((height * 16, cols * 8), np.uint8)
    for r, text in enumerate(rows[-height:]):
        for c, ch in enumerate(text[:cols]):
            k = FONT.get(ch)
            if k is not None and ch != " ":
                a[r * 16:r * 16 + 16, c * 8:c * 8 + 8] = np.unpackbits(np.frombuffer(k, np.uint8)).reshape(16, 8) * 170
    buf = io.BytesIO()
    Image.fromarray(a).save(buf, "PNG")
    return buf.getvalue()


class Consola:
    """Una consola de mentira: lo tecleado sale detrás del indicador. `answers`: orden → (renglones de salida,
    indicador que queda), o una lista de etapas así (la primera al Intro de la orden; las demás, en cada Intro
    siguiente o cuando el alumno escribe su contraseña: `student()`), o una función (consola, orden) → etapa.
    Lo que recibe queda en `ran` (lo ejecutado), `keys`, `clicks` y `log` (cada cosa con el indicador que había)."""
    windows = False

    def __init__(self, prompt="anna@pc:~$", answers=None, real="es", caps=False, focus=True, name="VM"):
        self.base = self.prompt = prompt
        self.answers, self.real, self.caps, self.focus, self.name = answers or {}, real, caps, focus, name
        self.layout, self.state, self.ostype = "es", "running", "Ubuntu_64"
        self.lines, self.line, self.ran, self.keys, self.clicks, self.log = [], "", [], [], [], []
        self.files, self.heredoc, self.stages, self.pages = {}, None, [], []
        self.end = steps_term.END                # la palabra que cierra el bloque que hay abierto
        self.last_input = self.pointer = None
        self.eat = self.drop = self.lag = 0      # letras que se pierden, órdenes que no llegan, capturas de retraso
        self.mangle = False                      # al guardar un archivo se come los espacios del principio
        self._old, self._late = None, 0

    os_kind = lambda self: "linux"  # noqa: E731
    size = lambda self: (640, 400)  # noqa: E731
    can_type = lambda self, text: []  # noqa: E731
    ready = release_keys = close = lambda self: None  # noqa: E731

    def rows(self):
        last = self.prompt + (" " if self.prompt else "") + self.line
        return self.lines[-24:] + [last.rstrip() if not self.line else last]

    def screenshot(self):
        if self._late > 0:
            self._late -= 1
            return self._old
        return draw(self.rows())

    def _sent(self, *what):
        self.log.append(what + (self.prompt,))
        self.last_input = 0.0
        if self.lag:
            self._old, self._late = draw(self.rows()), self.lag

    def type(self, text, slow=False):
        self._sent("type", text)
        if self.drop:
            self.drop -= 1
            return []
        if self.eat:
            text, self.eat = text[self.eat:], 0
        if self.focus:
            out = vm.as_typed(text, self.layout, self.real)
            self.line += out.swapcase() if self.caps else out
        return []

    def _stage(self, stage):
        out, self.prompt = stage
        self.lines += out

    def enter(self):
        self._sent("enter")
        line, shown = self.line, (self.prompt + " " + self.line).rstrip()
        self.line = ""
        self.lines.append(shown)
        if self.heredoc is not None:
            if line == self.end:
                path, text = self.heredoc
                self.files[path] = re.sub(r"(?m)^ +", "", text) if self.mangle else text
                self.heredoc, self.prompt = None, self.base
            else:
                self.heredoc[1] += line + "\n"
            return
        if self.stages:
            self.ran.append(line)
            return self._stage(self.stages.pop(0))
        self.ran.append(line)
        if self.prompt != self.base:      # contestar a algo que no estaba preguntando: no pasa nada
            return
        ans = self.answers.get(line)
        if callable(ans):
            ans = ans(self, line)
        if isinstance(ans, list):
            ans, self.stages = ans[0], ans[1:]
        if ans is not None:
            return self._stage(ans)
        doc = re.match(r"(?:sudo )?tee (-a )?(\S+) >/dev/null <<'(\w+)'$", line)
        if doc:
            self.heredoc, self.prompt = [doc.group(2), self.files.get(doc.group(2), "") if doc.group(1) else ""], ">"
            self.end = doc.group(3)
            return
        md5 = re.match(r"(?:sudo )?md5sum (\S+)$", line)
        if md5:
            self.lines.append(hashlib.md5(self.files.get(md5.group(1), "").encode()).hexdigest() + "  " + md5.group(1))
        cat = re.match(r"(?:sudo )?cat -A (\S+)$", line)
        if cat:
            self.lines += [t + "$" for t in self.files.get(cat.group(1), "").split("\n")[:-1]]

    def student(self):
        """El alumno escribe su contraseña (sin eco) y pulsa Intro."""
        self.lines.append(self.prompt)
        self._stage(self.stages.pop(0) if self.stages else ([], self.base))

    def backspace(self, n):
        self.line = self.line[:-n] if n < len(self.line) else ""

    def key(self, combo):
        self._sent("key", combo.lower())
        k = combo.lower()
        self.keys.append(k)
        if k == "capslock":
            self.caps = not self.caps
        elif k in ("ctrl+u", "escape"):
            self.line = ""
        elif k == "ctrl+c":
            self.lines.append((self.prompt + " " + self.line + "^C").strip())
            self.line, self.prompt, self.heredoc, self.stages = "", self.base, None, []
        elif k == "space" and self.pages:
            self.lines += self.pages.pop(0)
            if not self.pages:
                self.prompt = self.base
        elif k == "q" and self.prompt != self.base:
            self.prompt, self.pages = self.base, []

    def click(self, x, y, button=1, double=False):
        self._sent("click", x, y)
        self.clicks.append((x, y))
        self.focus = True

    def move(self, x, y, buttons=0):
        self.pointer = (x, y)


@contextlib.contextmanager
def ready(code, cons, vid="vm", student=None):
    """Un `Run` de verdad (reloj de mentira) con la consola como máquina actual, sin la puesta a punto. Devuelve (run,
    función que hace todos los pasos y da la lista de errores). En las tarjetas de espera el alumno hace `student()`."""
    def pupil(run, p):
        if p not in run.cards_seen:
            run.cards_seen.append(p)
            run.typed_then = [d for d in cons.log if d[0] == "type"]
            (student or (lambda r, c: c.student()))(run, cons)
    with loop(code, {"VM": cons}, student=pupil) as run:
        run.cards_seen = []
        run.cur, run.vms[vid], run.vm_os[vid] = vid, cons, "linux"
        run.shots = []
        run.shot = lambda png, text: run.shots.append(text)

        def go():
            errors = []
            for i, st in enumerate(run.steps):
                run.i = i
                try:
                    run.step(st)
                    run.set_kind(st)
                except vm.VMError as e:
                    errors.append(e)
            return errors
        yield run, go


def notes(run):
    return [n["msg"] for n in run.notes]


class Ordenes(unittest.TestCase):
    """executa: escribir, comprobar que ha salido bien escrito, y solo entonces Intro."""

    def test_orden_normal(self):
        cons = Consola(answers={'ls -l /etc | grep "net"': (["drwxr-xr-x 2 root root 4096 netplan"], "anna@pc:~$")})
        with ready('executa "ls -l /etc | grep \\"net\\""', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual(cons.ran, ['ls -l /etc | grep "net"'])
            self.assertEqual(notes(run), [])
            self.assertEqual(run.last_out["text"], "drwxr-xr-x 2 root root 4096 netplan")
            self.assertEqual((run.ts()["user"], run.ts()["host"]), ("anna", "pc"))

    def test_teclado_equivocado_se_corrige_solo_y_se_recuerda(self):
        cons, saved = Consola(real="us"), []      # la máquina tiene el teclado en inglés y la app cree que es español
        old, core.kb_save = core.kb_save, lambda name, layout: saved.append((name, layout))
        try:
            with ready('executa "ls -l /etc | grep net > a.txt"\nexecuta "cat a.txt | wc -l"', cons) as (run, go):
                self.assertEqual(go(), [])
                self.assertEqual(cons.ran, ["ls -l /etc | grep net > a.txt", "cat a.txt | wc -l"])      # nunca la mal escrita
                self.assertEqual((cons.layout, saved), ("us", [("VM", "us")]))
                self.assertEqual(len(run.notes), 1)
        finally:
            core.kb_save = old

    def test_mayusculas_bloqueadas(self):
        cons = Consola(caps=True)
        with ready('executa "cat Notas.txt"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual(cons.ran, ["cat Notas.txt"])
            self.assertIn("capslock", cons.keys)

    def test_algo_escrito_de_antes_se_borra(self):
        cons = Consola()
        cons.line = "q"                        # se quedó una letra suelta en el renglón
        with ready('executa "ls -l"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual(cons.ran, ["ls -l"])
            self.assertEqual(cons.keys, ["ctrl+u"])

    def test_si_se_queda_a_medio_escribir_se_vacia_el_renglon_antes_de_repetir(self):
        cons = Consola()
        real, cut = cons.type, [True]

        def typing(text, slow=False):          # la primera vez, la conexión se corta a media orden
            if cut and cut.pop():
                real(text[:9])
                raise vm.VMError("se ha cortado la conexión")
            return real(text)
        cons.type = typing
        with ready('executa "ip address show dev enp0s3"', cons) as (run, go):
            self.assertEqual(len(go()), 1)     # el primer intento falla, con medio renglón escrito
            self.assertEqual(cons.line, "ip addres")
            self.assertEqual(go(), [])         # al repetir, primero se vacía el renglón
            self.assertEqual(cons.ran, ["ip address show dev enp0s3"])

    def test_si_se_traga_la_primera_letra_no_vale(self):
        cons = Consola()
        cons.eat = 1                           # la primera tecla tras conectar se pierde («clear» llega «lear»)
        with ready('executa "copy-config startup"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual(cons.ran, ["copy-config startup"])      # nunca se llegó a ejecutar «opy-config…»
            self.assertEqual([d[1] for d in cons.log if d[0] == "type"], ["copy-config startup"] * 2)

    def test_si_el_lector_exacto_dice_mal_escrita_no_se_pulsa_intro(self):
        # en una ventana de terminal el que decide es el lector exacto de letras: si dice que no es la orden, se borra
        # y se repite; nunca se ejecuta la orden equivocada
        cons = Consola(prompt="alumne@pc:~$")
        sent = []
        real_type = cons.type

        def type_(text, slow=False):
            sent.append(text)
            return real_type("sl -la" if len(sent) == 1 else text, slow)      # la primera vez sale mal escrita

        class Exact:
            asked = 0

            def check_typed(self, before, after, area, text):
                Exact.asked += 1
                return {"ok": cons.line == text, "seen": cons.line, "why": "", "left": None, "y": None, "front": "",
                        "cells": len(cons.line)}

            def learn(self, *a, **k):
                return 0

            def knows(self, png, area):
                return False

            def grid(self, png, area):
                return None
        cons.type = type_
        with ready('executa "ls -la"', cons) as (run, go), mock.patch.object(term, "_typed_console", lambda *a: None):
            run._reader = Exact
            self.assertEqual(go(), [])
            self.assertEqual(cons.ran, ["ls -la"])                 # «sl -la» nunca se ejecutó
            self.assertGreaterEqual(Exact.asked, 2)
            self.assertEqual(sent, ["ls -la", "ls -la"])

    def test_si_no_sale_escrito_no_pulsa_enter(self):
        cons = Consola(focus=False)            # el teclado no llega a la terminal
        real = cons.click
        cons.click = lambda x, y, button=1, double=False: (real(x, y), setattr(cons, "focus", False))
        with ready('executa "rm -r practica"', cons) as (run, go):
            errors = go()
            self.assertEqual(len(errors), 1)
            self.assertIn("no ha salido en la terminal", str(errors[0]))
            self.assertEqual(cons.ran, [])
            self.assertEqual(len(cons.clicks), 1)      # un clic para darle el teclado, y no más

    def test_una_orden_que_no_llega_se_vuelve_a_teclear_tras_un_clic(self):
        cons = Consola()
        cons.drop = 1                          # la orden entera no llega a la máquina (pasó de verdad el 23-12)
        with ready('executa "id"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual((cons.ran, len(cons.clicks)), (["id"], 1))

    def test_con_retraso_se_vuelve_a_mirar_antes_de_repetir(self):
        cons = Consola()
        cons.lag = 2                           # las dos capturas siguientes aún no enseñan lo tecleado
        with ready('executa "echo hola"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual(cons.ran, ["echo hola"])
            self.assertEqual(len([d for d in cons.log if d[0] == "type"]), 1)      # no se ha tecleado dos veces

    def test_una_orden_mal_tecleada_no_se_ejecuta(self):
        cons = Consola()
        real, bad = cons.type, ["userdel -r jv"]

        def typing(text, slow=False):          # la primera vez se pierde la última letra
            return real(bad.pop() if bad else text)
        cons.type = typing
        with ready('executa "userdel -r jv3"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual(cons.ran, ["userdel -r jv3"])
            self.assertIn("ctrl+u", cons.keys)

    def test_respuesta_que_sobra_no_se_escribe(self):
        cons = Consola(answers={"rm -i noexiste.txt": (["rm: no se puede borrar 'noexiste.txt': No existe el archivo o el "
                                                         "directorio"], "anna@pc:~$")})
        with ready('executa "rm -i noexiste.txt"\nescriu "s"\nexecuta "ls"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual(cons.ran, ["rm -i noexiste.txt", "ls"])

    def test_pregunta_de_verdad_se_contesta(self):
        cons = Consola(answers={"rm -i a.txt": [([], "rm: ¿borrar el fichero regular vacío 'a.txt'? (s/n)"), ([], "anna@pc:~$")]})
        with ready('executa "rm -i a.txt"\nescriu "s"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual(cons.ran, ["rm -i a.txt", "s"])
            self.assertEqual(run.cards_seen, [])

    def test_programa_que_no_se_abre(self):
        cons = Consola(answers={"vim a.txt": (["No se ha encontrado la orden «vim», pero se puede instalar con:"], "anna@pc:~$")})
        with ready('executa "vim a.txt"\ntecla "i"\ntecleja "hola"\ntecla "Escape"\nexecuta "ls"', cons) as (run, go):
            errors = go()
            self.assertEqual(len(errors), 1)
            self.assertIsInstance(errors[0], engine.NoRetry)
            self.assertEqual(cons.ran, ["vim a.txt", "ls"])       # lo que iba dentro de vim no se ha tecleado en la terminal
            self.assertEqual(cons.keys, [])

    def test_paginador_que_ya_ha_terminado(self):
        cons = Consola(answers={"cat /etc/hostname | more": (["pc"], "anna@pc:~$")})
        with ready('executa "cat /etc/hostname | more"\ntecla "q"\nexecuta "ls"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual((cons.ran, cons.keys), (["cat /etc/hostname | more", "ls"], []))

    def test_paginador_abierto_si_recibe_la_q(self):
        cons = Consola(answers={"cat /etc/passwd | more": (["root:x:0:0"], "--Más--")})
        with ready('executa "cat /etc/passwd | more"\ntecla "q"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual(cons.keys, ["q"])

    def test_paginador_que_el_guion_no_cierra_lo_cierra_la_orden_siguiente(self):
        cons = Consola(answers={"man ls": (["LS(1)   User Commands   LS(1)"], "Manual page ls(1) line 1 (press h for help or q to quit)")})
        with ready('executa "man ls"\nexecuta "id"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual((cons.ran, cons.keys), (["man ls", "id"], ["q"]))

    def test_dentro_de_otro_programa_si_se_escribe(self):
        cons = Consola(answers={"mysql -u root": (["Welcome to the MariaDB monitor."], "MariaDB [(none)]>")})
        with ready('executa "mysql -u root"\nescriu "show databases;"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual(cons.ran, ["mysql -u root", "show databases;"])

    def test_error_de_la_orden_se_anota_y_no_se_hereda(self):
        cons = Consola(answers={"cat noexiste.txt": (["cat: noexiste.txt: No such file or directory"], "anna@pc:~$")})
        with ready('executa "cat noexiste.txt"\nexecuta "sleep 1"\nexecuta "echo hola"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual([n["i"] for n in run.notes], [0])     # solo la primera orden lleva aviso


class Preparada(unittest.TestCase):
    """term_ready: antes de teclear, la terminal tiene que estar esperando una orden."""

    def test_avisos_del_nucleo_pegados_un_intro_y_luego_la_orden(self):
        cons = Consola()
        cons.lines = ["anna@pc:~$ [ 7476.099496] rcu: INFO: rcu_preempt detected stalls on CPUs/tasks:",
                      "[ 7476.099510] rcu:     0-...!: (1 GPs behind) idle=8a4c/0/0x0"]
        cons.prompt = ""                       # el cursor, solo en el último renglón
        with ready('executa "id"', cons) as (run, go):
            cons.base = "anna@pc:~$"
            real = cons.enter
            cons.enter = lambda: (setattr(cons, "prompt", cons.base) if not cons.prompt else None, real())[1]
            self.assertEqual(go(), [])
            self.assertEqual([d[0] for d in cons.log], ["enter", "type", "enter"])

    def test_peticion_de_contrasena_espera_al_alumno_sin_teclear_nada(self):
        cons = Consola()
        cons.lines, cons.prompt = ["anna@pc:~$ sudo apt update"], "[sudo] password for anna:"
        with ready('executa "ls"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual(len(run.cards_seen), 1)
            self.assertEqual(run.typed_then, [])       # mientras pedía la contraseña no se tecleó NADA
            self.assertEqual(cons.ran, ["ls"])

    def test_peticion_de_contrasena_que_solo_ve_la_terminal_espera_al_alumno(self):
        # dentro de una terminal ya localizada lo que espera lo dice term.waiting, no la mirada de la pantalla: aunque
        # la mirada no la reconozca, ante una petición de contraseña no se teclea nada hasta que el alumno conteste
        for prompt in ("[sudo] password for alumne:", "Contraseña:"):
            cons = Consola(prompt="alumne@pc:~$")
            cons.lines, cons.prompt = ["alumne@pc:~$ sudo apt update"], prompt
            with ready('executa "ls"', cons) as (run, go):
                run.guard = lambda allow=(): run.look(fresh=True)
                self.assertEqual(go(), [], prompt)
                self.assertEqual(len(run.cards_seen), 1, prompt)
                self.assertIn("contraseña", str(run.cards_seen[0]))
                self.assertEqual(run.typed_then, [], prompt)
                self.assertEqual(cons.keys, [], prompt)
                self.assertEqual(cons.ran, ["ls"], prompt)

    def test_el_interprete_pide_mas_renglones_ctrl_c(self):
        cons = Consola()
        cons.lines, cons.prompt = ["anna@pc:~$ echo 'hola"], ">"
        with ready('executa "ls"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual((cons.keys, cons.ran), (["ctrl+c"], ["ls"]))

    def test_una_pregunta_que_nadie_contesto_se_cancela_y_se_avisa(self):
        cons = Consola()
        cons.prompt = "¿Desea continuar? [S/n]"
        with ready('executa "ls"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual((cons.keys, cons.ran), (["ctrl+c"], ["ls"]))
            self.assertIn("preguntaba", notes(run)[0])

    def test_terminal_ocupada_no_se_teclea(self):
        cons = Consola()
        cons.lines, cons.prompt = ["anna@pc:~$ ping 10.0.0.1", "64 bytes from 10.0.0.1: icmp_seq=1 ttl=64"], ""
        with ready('executa "ls"', cons) as (run, go):
            errors = go()
            self.assertEqual(len(errors), 1)
            self.assertIn("sigue ocupada", str(errors[0]))
            self.assertEqual(cons.log, [])

    def test_salida_de_un_programa_en_segundo_plano_tras_el_indicador_un_intro(self):
        # `programa &`: el indicador sale enseguida y luego el programa escribe detrás. La terminal está libre: UN Intro
        # saca un indicador nuevo y se sigue sin avisar a nadie
        p = "alumne@pc:~$"
        tail = [p + " libEGL warning: failed to get driver name for fd -1", "libEGL warning: egl: failed to create dri2",
                "Alumne Prova|Sabadell|Kali"]
        for notice, flag in ((True, False), (False, True)):
            cons = Consola(prompt=p)
            cons.lines = [p + " zenity --forms --add-entry=Nom &"] + (["[1] 4777"] if notice else []) + tail
            cons.prompt, cons.stages = "", [([], p)]
            with ready('executa "echo fet"', cons) as (run, go):
                if flag:
                    run.ts().update(bg=True, sent="zenity --forms --add-entry=Nom &")
                self.assertEqual(go(), [], (notice, flag))
                self.assertEqual(cons.ran, ["", "echo fet"], (notice, flag))
                self.assertEqual((cons.keys, notes(run)), ([], []), (notice, flag))

    def test_segundo_plano_nunca_mas_de_un_intro_ni_con_la_orden_aun_trabajando(self):
        p = "alumne@pc:~$"
        # el Intro no saca el indicador: no se insiste
        cons = Consola(prompt=p)
        cons.lines = [p + " zenity --forms &", "[1] 4777", p + " libEGL warning: failed", "Alumne Prova|Kali"]
        cons.prompt = ""
        with ready('executa "echo fet"', cons) as (run, go):
            errors = go()
            self.assertEqual(len(errors), 1)
            self.assertIn("sigue ocupada", str(errors[0]))
            self.assertEqual([d[0] for d in cons.log], ["enter"])
        # lo último lo tecleó la app y aún trabaja (un ping): no es salida de segundo plano, no se toca
        cons = Consola(prompt=p)
        cons.lines = [p + " zenity --forms &", "[1] 4777", p + " ping 10.0.0.1", "64 bytes from 10.0.0.1: icmp_seq=1 ttl=64"]
        cons.prompt = ""
        with ready('executa "echo fet"', cons) as (run, go):
            run.ts().update(bg=True, sent="ping 10.0.0.1")
            errors = go()
            self.assertEqual(len(errors), 1)
            self.assertIn("sigue ocupada", str(errors[0]))
            self.assertEqual(cons.log, [])

    def test_orden_con_ampersand_se_apunta_en_la_terminal(self):
        cons = Consola(prompt="alumne@pc:~$", answers={"zenity --info &": (["[1] 4777"], "alumne@pc:~$")})
        with ready('executa "zenity --info &"\nexecuta "ls && pwd"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertTrue(run.ts().get("bg"))
            self.assertEqual(run.ts().get("sent"), "ls && pwd")

    def test_nombre_con_signo_mayor_fuera_de_cisco_no_es_indicador(self):
        # «Proxy   Apagado >» de Configuración se lee «ProxyApagado>»: en Linux no se teclea ahí ni se hace clic
        cons = Consola(prompt="ProxyApagado>")
        with ready('executa "ip a"', cons) as (run, go):
            errors = go()
            self.assertEqual(len(errors), 1)
            self.assertEqual([d for d in cons.log if d[0] in ("type", "click", "enter")], [])

    def test_ya_lista_no_se_lee_entera_cada_vez(self):
        cons = Consola()
        with ready('executa "id"\nexecuta "pwd"\nexecuta "ls"', cons) as (run, go):
            calls, real = [], term.tail
            term.tail = lambda *a, **k: (calls.append(1), real(*a, **k))[1]
            try:
                self.assertEqual(go(), [])
            finally:
                term.tail = real
            self.assertLessEqual(len(calls), 2)       # la foto del indicador basta para saber que está lista


class LaIAVeElIndicador(unittest.TestCase):
    """M71b: el programa cree ocupada la terminal (un indicador que no conoce, algo pintado encima) y la IA, con la foto
    delante, ve el indicador libre: lo dice con `reintenta "indicador"` y el programa lo comprueba antes de fiarse."""
    P = "alumne@pc ~ %"      # (el de zsh sin configurar: el programa no lo reconoce como indicador)

    def _run(self, said, lines=(), prompt=None, eat=0):
        cons = Consola(prompt=self.P, answers={"ls": (["notas.txt"], self.P)})
        cons.eat = eat      # (se come la primera letra: la orden se borra y se reescribe con otro term_ready)
        cons.lines, cons.prompt = list(lines), self.P if prompt is None else prompt
        asked = []

        def advise(step, error, *a, **k):
            asked.append(error)
            return "reintenta", said, "IA de mentira"
        with mock.patch.object(steps_term.ai, "ready", lambda: True), \
                mock.patch.object(steps_term.ai, "advise", advise), \
                mock.patch.object(steps_term.ai, "resting", lambda *a, **k: ""):
            with ready('executa "ls"', cons) as (run, go):
                first = go()
                helped = run.ai_help(0, str(first[0]), []) if first else None
                again = go()
                if not again:      # en el paso siguiente ya no vale: la IA lo dijo para ESE paso
                    run.i = 1
                    with self.assertRaises(vm.VMError):
                        run.term_ready()
                return cons, run, first, helped, again, asked

    def test_la_ia_ve_el_indicador_y_el_programa_lo_comprueba(self):
        cons, run, first, helped, again, asked = self._run("alumne@pc ~ %", eat=1)
        self.assertIn("sigue ocupada", str(first[0]))
        self.assertTrue(helped)
        self.assertEqual((again, cons.ran, len(asked)), ([], ["ls"], 1))      # una sola consulta y la orden sale
        self.assertTrue(any("La IA ve el indicador «alumne@pc ~ %» libre" in str(x) for x in run.log), run.log)
        self.assertEqual(sum("La IA ve el indicador" in str(x) for x in run.log), 1)      # dicho una vez
        self.assertIsNone(run.__dict__.get("_ai_prompt"))
        # lo que contesta la IA de verdad: el indicador va en «arg» y se guarda (antes se tiraba)
        self.assertEqual(steps_term.ai.parse('{"accion": "reintenta", "arg": "alumne@pc ~ %"}', []),
                         ("reintenta", "alumne@pc ~ %"))
        self.assertEqual(steps_term.ai.parse('{"accion": "reintenta"}', []), ("reintenta", ""))

    def test_lo_que_no_se_ve_o_no_esta_libre_no_vale(self):
        for said, lines, prompt in (
                ("alumne@srv01:~$", (), None),                                   # no está en la pantalla
                ("alumne@pc ~ % ping 10.0.0.1", ("alumne@pc ~ % ping 10.0.0.1",), ""),      # con una orden detrás
                ("alumne@pc ~ %", ("alumne@pc ~ % ping -t 10.0.0.1", "alumne@pc ~ %",
                                   "Respuesta desde 10.0.0.1: bytes=32"), "")):  # debajo, salida de la consola
            cons, run, first, helped, again, asked = self._run(said, lines, prompt)
            self.assertEqual(len(again), 1, said)
            self.assertIn("sigue ocupada", str(again[0]))
            self.assertIn(f"La IA dijo que veía libre el indicador «{said}»", str(again[0]))     # se le dirá la próxima vez
            self.assertEqual([d for d in cons.log if d[0] in ("type", "enter")], [], said)      # nada tecleado


class Despues(unittest.TestCase):
    """after_command: saber cuándo ha terminado y qué hacer con lo que pregunta."""

    def test_escriu_sin_orden_que_pregunte_no_teclea_en_un_inicio_de_sesion(self):
        # p. ej. un clic que abre una petición de contraseña y luego un escriu: nadie del guion la ha pedido, así que
        # es la del alumno; se le espera y no se teclea nada mientras está a la vista
        for lines, prompt in ((["Ubuntu 24.04 LTS srv01 tty1", ""], "srv01 login:"),
                              (["Ubuntu 24.04 LTS srv01 tty1", "srv01 login: alumne"], "Password:")):
            cons = Consola(prompt="alumne@srv01:~$")
            cons.lines, cons.prompt = lines, prompt
            with ready('escriu "s"', cons) as (run, go):
                self.assertIsNone(getattr(run, "_pending", None))
                self.assertEqual(go(), [], prompt)
                self.assertEqual(len(run.cards_seen), 1, prompt)
                self.assertEqual(run.typed_then, [], prompt)       # nada tecleado en el usuario ni en la contraseña
                self.assertEqual(cons.log[0][2], "alumne@srv01:~$", prompt)      # «s» llegó ya con la sesión abierta

    def test_sudo_siempre_lo_escribe_el_alumno_aunque_siga_un_escriu(self):
        stages = [([], "[sudo] password for anna:"), ([], "Nueva contraseña:"), ([], "Vuelva a escribir la nueva contraseña:"),
                  (["passwd: contraseña actualizada correctamente"], "anna@pc:~$")]
        cons = Consola(answers={"sudo passwd jv1": stages})
        with ready('executa "sudo passwd jv1"\nescriu "Jv1-2027"\nescriu "Jv1-2027"\nexecuta "id"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual(len(run.cards_seen), 1)
            self.assertFalse([d for d in cons.log if "sudo" in d[-1] and d[0] == "type"])     # nada tecleado en la de sudo
            self.assertEqual(cons.ran, ["sudo passwd jv1", "Jv1-2027", "Jv1-2027", "id"])
            self.assertEqual(notes(run), [])

    def test_sudo_que_termina_se_salta_el_escriu(self):
        cons = Consola(answers={"sudo apt update": [([], "[sudo] password for anna:"), (["Leyendo lista de paquetes..."], "anna@pc:~$")]})
        with ready('executa "sudo apt update"\nescriu "secreto"\nexecuta "id"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual(cons.ran, ["sudo apt update", "id"])

    def test_contrasena_que_no_es_de_sudo_la_contesta_el_guion(self):
        cons = Consola(answers={"su - jv1": [([], "Contraseña:"), ([], "jv1@pc:~$")]})
        with ready('executa "su - jv1"\nescriu "Jv1-2027"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual((cons.ran, run.cards_seen), (["su - jv1", "Jv1-2027"], []))

    def test_contrasena_sin_escriu_la_escribe_el_alumno(self):
        cons = Consola(answers={"passwd": [([], "Contraseña actual:"), ([], "anna@pc:~$")]})
        with ready('executa "passwd"\nexecuta "id"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual((cons.ran, len(run.cards_seen)), (["passwd", "id"], 1))

    def test_contrasena_actual_del_alumno_la_escribe_el_alumno_aunque_siga_un_escriu(self):
        # passwd del propio alumno: «Contraseña actual» es SU contraseña; los escriu contestan las dos nuevas
        stages = [([], "Contraseña actual:"), ([], "Nueva contraseña:"), ([], "Vuelva a escribir la nueva contraseña:"),
                  (["passwd: contraseña actualizada correctamente"], "alumne@pc:~$")]
        cons = Consola(prompt="alumne@pc:~$", answers={"passwd": stages})
        with ready('executa "passwd"\nescriu "Nova-1234"\nescriu "Nova-1234"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual(len(run.cards_seen), 1)
            self.assertFalse([d for d in cons.log if d[0] == "type" and "actual" in d[-1]])
            self.assertEqual(cons.ran, ["passwd", "Nova-1234", "Nova-1234"])

    def test_contrasena_actual_de_un_usuario_de_la_practica_la_contesta_el_guion(self):
        def su(c, line):                       # dentro de «su - alumne1» el indicador es el de alumne1
            c.base = "alumne1@pc:~$"
            return [([], "Contraseña:"), ([], c.base)]
        stages = [([], "Contraseña actual:"), ([], "Nueva contraseña:"), ([], "Vuelva a escribir la nueva contraseña:"),
                  (["passwd: contraseña actualizada correctamente"], "alumne1@pc:~$")]
        cons = Consola(prompt="alumne@pc:~$", answers={"su - alumne1": su, "passwd": stages})
        code = 'executa "id"\nexecuta "su - alumne1"\nescriu "Vella-1"\nexecuta "passwd"\nescriu "Vella-1"\nescriu "Nova-2"\nescriu "Nova-2"'
        with ready(code, cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual(run.cards_seen, [])
            self.assertEqual(cons.ran, ["id", "su - alumne1", "Vella-1", "passwd", "Vella-1", "Nova-2", "Nova-2"])

    def test_una_respuesta_ya_tecleada_no_se_repite_si_falla_lo_de_despues(self):
        # adduser pide la contraseña dos veces y luego «Nombre completo []:»; el guion solo trae los dos escriu.
        # El segundo escriu ya ha tecleado: si falla la espera de después, no se vuelve a teclear en otra pregunta.
        stages = [(["Añadiendo el usuario `alumne1' ..."], "Nueva contraseña:"), ([], "Vuelva a escribir la nueva contraseña:"),
                  (["passwd: contraseña actualizada correctamente"], "Nombre completo []:"), ([], "Número de habitación []:")]
        cons = Consola(prompt="root@srv01:~#", answers={"adduser alumne1": stages}, name="Srv")
        code = 'vm s "Srv" "linux"\nexecuta "adduser alumne1"\nescriu "Secreta-99"\nescriu "Secreta-99"'
        with loop(code, {"Srv": cons}, answers=("Alumne Prova",)) as run:
            run._main()
        typed = [d for d in cons.log if d[0] == "type" and d[1] == "Secreta-99"]
        self.assertEqual([d[-1] for d in typed], ["Nueva contraseña:", "Vuelva a escribir la nueva contraseña:"])
        self.assertFalse(any(r.startswith("Nombre") and "Secreta-99" in r for r in cons.rows()))

    def test_pregunta_sin_respuesta_en_el_guion_falla_sin_pulsar_nada(self):
        cons = Consola(answers={"apt remove tree": ([], "¿Desea continuar? [S/n]")})
        with ready('executa "apt remove tree"', cons) as (run, go):
            errors = go()
            self.assertEqual(len(errors), 1)
            self.assertIn("pregunta", str(errors[0]))
            self.assertEqual(cons.keys, [])

    def test_comillas_sin_cerrar_se_cancela(self):
        cons = Consola(answers={"echo 'hola": ([], ">")})
        with ready('executa "echo \'hola"', cons) as (run, go):
            errors = go()
            self.assertIn("a medias", str(errors[0]))
            self.assertEqual(cons.keys, ["ctrl+c"])

    def test_orden_que_no_vuelve_avisa_con_el_ultimo_renglon(self):
        cons = Consola(answers={"ping 10.0.0.1": (["64 bytes from 10.0.0.1"], "")})
        with ready('executa "ping 10.0.0.1"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertIn("64 bytes from 10.0.0.1", notes(run)[0])

    def test_reinicio_espera_al_alumno_y_la_terminal_se_vuelve_a_buscar(self):
        def reboot(c, line):
            c.lines = ["Ubuntu 26.04 LTS pc tty1", ""]
            return [], "pc login:"
        cons = Consola(answers={"sudo reboot": reboot})
        with ready('executa "sudo reboot"\nexecuta "id"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual(cons.ran, ["sudo reboot", "id"])
            self.assertEqual(len(run.cards_seen), 1)
            self.assertEqual(notes(run), [])

    def test_limites_por_orden(self):
        self.assertEqual(steps_term._limit("sudo apt install -y tree", "linux"), 300)
        self.assertEqual(steps_term._limit("ping -c 4 10.0.0.1", "linux"), 10)
        self.assertEqual(steps_term._limit("ping 10.0.0.1", "windows"), 25)
        self.assertEqual(steps_term._limit("sudo systemctl restart ssh", "linux"), 60)
        self.assertEqual(steps_term._limit("ls", "linux"), 12)

    def test_usuario_y_equipo_del_indicador(self):
        row = lambda t: [{"text": t}]  # noqa: E731
        self.assertEqual(steps_term._who(row("anna@servidor:~$")), ("anna", "servidor"))
        self.assertEqual(steps_term._who(row("C:\\Users\\Anna>")), ("Anna", ""))
        self.assertEqual(steps_term._who(row("PS C:\\Users\\Ana>")), ("Ana", ""))
        self.assertEqual(steps_term._who([{"text": "┌──(kali㉿kali)-[~]"}, {"text": "└─$"}]), ("kali", "kali"))
        self.assertEqual(steps_term._who(row("R1(config)#"), cisco=True), ("", "R1"))
        self.assertEqual(steps_term._who(row("mysql>")), ("", ""))


class Cisco(unittest.TestCase):
    """La consola de un aparato de Packet Tracer: se lleva la cuenta del indicador esperado."""

    def setUp(self):
        self.cons = Consola(prompt="R1>", answers={
            "enable": lambda c, line: (setattr(c, "base", "R1t"), ([], "R1t"))[1],      # el «#» leído «t»: es el esperado
            "copy running-config startup-config": [([], "Destination filename [startup-config]?"),
                                                   (["Building configuration...", "[OK]"], "R1#")]})
        self.cons.host = True

    def test_indicador_esperado_aunque_se_lea_mal_y_guardar_sin_preguntar(self):
        with ready('executa "enable"\nexecuta "copy running-config startup-config"', self.cons, vid="pc:R1") as (run, go):
            start = run.clock.time()
            self.assertEqual(go(), [])
            self.assertEqual(self.cons.ran, ["enable", "copy running-config startup-config", ""])      # Intro a lo propuesto
            self.assertEqual(notes(run), [])
            self.assertLess(run.clock.time() - start, 12)
            self.assertEqual(run.ts()["host"], "R1")


class Fitxer(unittest.TestCase):
    """fitxer / linia / fi_fitxer: el archivo queda exactamente como dice el guion, y se comprueba."""

    CODE = ('fitxer "/tmp/prova.txt"\nlinia "network:"\nlinia "  version: 2"\nlinia "    dhcp4: no   # amb $HOME"\n'
            'linia ""\nfi_fitxer\nexecuta "id"')

    def test_archivo_entero_con_espacios_y_renglon_vacio(self):
        cons = Consola()
        with ready(self.CODE, cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual(cons.files["/tmp/prova.txt"], "network:\n  version: 2\n    dhcp4: no   # amb $HOME\n\n")
            self.assertEqual(cons.ran[0], "tee /tmp/prova.txt >/dev/null <<'PRACTEXT'")
            self.assertIn("md5sum /tmp/prova.txt", cons.ran)
            self.assertEqual(cons.ran[-1], "id")

    def test_fuera_de_la_carpeta_del_usuario_con_sudo_y_la_contrasena_la_escribe_el_alumno(self):
        cons = Consola()
        real = cons.enter

        def enter():                           # sudo pide la contraseña al cerrar el bloque (bash lo lee antes)
            closing = cons.heredoc is not None and cons.line == "PRACTEXT"
            real()
            if closing:
                cons.prompt, cons.stages = "[sudo] password for anna:", [([], cons.base)]
        cons.enter = enter
        with ready('fitxer "/etc/netplan/01.yaml"\nlinia "network:"\nfi_fitxer', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual(cons.ran[0], "sudo tee /etc/netplan/01.yaml >/dev/null <<'PRACTEXT'")
            self.assertEqual(cons.files["/etc/netplan/01.yaml"], "network:\n")
            self.assertEqual(len(run.cards_seen), 1)

    def test_si_no_cuadra_se_repite_una_vez_y_dice_que_renglon(self):
        cons = Consola()
        cons.mangle = True                     # algo se come los espacios del principio
        with ready(self.CODE, cons) as (run, go):
            errors = go()
            self.assertEqual(len(errors), 1)
            self.assertIn("renglón 2", str(errors[0]))
            self.assertEqual(cons.ran.count("tee /tmp/prova.txt >/dev/null <<'PRACTEXT'"), 2)

    def test_la_palabra_de_cierre_se_lee_con_cualquier_lector_y_no_es_un_renglon(self):
        # zsh subraya la primera palabra de cada renglón del bloque, y un «_» se funde con la raya: la palabra de cierre
        # va sin «_» y sin letras gemelas (I/l/1, O/0, S/5); si el archivo tiene un renglón igual, se cierra con otra
        self.assertRegex(steps_term.END, r"^[A-Z]{4,}$")
        self.assertIsNone(steps_term.TWINS.search(steps_term.END))
        cons = Consola()
        code = 'fitxer "/tmp/p.txt"\nlinia "PRACTEXT"\nlinia "PRACTEXTX"\nlinia "fi"\nfi_fitxer'
        with ready(code, cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual(cons.ran[0], "tee /tmp/p.txt >/dev/null <<'PRACTEXTXX'")
            self.assertEqual(cons.files["/tmp/p.txt"], "PRACTEXT\nPRACTEXTX\nfi\n")


class Zsh(Consola):
    """La terminal de Kali (zsh): el indicador es de dos renglones y, dentro de un bloque, zsh pide cada renglón con
    lo que falta cerrar, «heredoc>» (no «>»). `lost`: renglón del archivo que no llega la primera vez que se teclea."""
    HEAD = "┌──(alumne@srv01)-[~]"

    def __init__(self, lost=None):
        super().__init__(prompt="└─$")
        self.lost = lost

    def rows(self):
        r = super().rows()
        return r[:-1] + [self.HEAD] + r[-1:] if self.prompt == self.base else r

    def type(self, text, slow=False):
        if self.heredoc is not None and text == self.lost:
            self._sent("type", text)
            return []
        return super().type(text, slow)

    def enter(self):
        if self.prompt == self.base:
            self.lines.append(self.HEAD)
        super().enter()
        if self.heredoc is not None:
            self.prompt = "heredoc>"

    def key(self, combo):
        if combo.lower() == "ctrl+c" and self.prompt == self.base:
            self.lines.append(self.HEAD)
        if combo.lower() == "ctrl+c" and self.heredoc is not None:
            self.lost = None      # (el siguiente intento ya llega)
        super().key(combo)


class FitxerZsh(unittest.TestCase):
    """fitxer en zsh: «heredoc>» es «sigue escribiendo»; si algo falla a medias, la app sale del bloque que ha abierto
    ella antes de fallar, y nunca teclea una orden dentro de un bloque sin cerrar."""

    HEAD = "tee /tmp/prova.txt >/dev/null <<'PRACTEXT'"

    def test_escribe_el_archivo_con_heredoc(self):
        cons = Zsh()
        with ready(Fitxer.CODE, cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual(cons.files["/tmp/prova.txt"], "network:\n  version: 2\n    dhcp4: no   # amb $HOME\n\n")
            self.assertEqual(cons.ran.count(self.HEAD), 1)
            self.assertEqual(cons.ran[-1], "id")
            self.assertNotIn("ctrl+c", cons.keys)
            self.assertEqual(run.ts()["prompt"], "└─$")      # «heredoc>» no se ha aprendido como indicador

    def test_si_falla_a_medias_sale_del_bloque_y_no_teclea_dentro(self):
        cons = Zsh(lost="  version: 2")
        with ready(Fitxer.CODE, cons) as (run, go):
            self.assertEqual(len(go()), 1)
            inside = [d for d in cons.log if d[-1] == "heredoc>"]
            self.assertIn(("key", "ctrl+c", "heredoc>"), inside)      # ha salido del bloque con Ctrl+C
            self.assertFalse([d for d in inside if d[0] == "type" and d[1] in (self.HEAD, "id")], inside)
            self.assertEqual(cons.ran, [self.HEAD, "id"])
            run.i = 0
            run.step(run.steps[0])      # el reintento empieza limpio
            self.assertEqual(cons.files.get("/tmp/prova.txt"), "network:\n  version: 2\n    dhcp4: no   # amb $HOME\n\n")
            self.assertFalse([d for d in cons.log if d[-1] == "heredoc>" and d[0] == "type" and d[1] == self.HEAD])

    def test_si_cancela_el_bloque_la_ia_no_puede_darlo_por_hecho(self):
        # la app ha cancelado con Ctrl+C el bloque a medias: sabe que el archivo NO se ha escrito. Lo dice en el error
        # (lo lee la IA) y un «ya_esta» de la IA no lo da por bueno; si el reintento sale, ya no cuenta
        cons = Zsh(lost="  version: 2")
        with ready(Fitxer.CODE, cons) as (run, go):
            errors = go()
            self.assertEqual(len(errors), 1)
            self.assertIn("no se ha escrito", str(errors[0]))
            self.assertIn(0, run.not_done)
            self.assertFalse(run.done_by_ai(0))
            self.assertNotIn(0, getattr(run, "skip", ()))
            run.i = 0
            run.step(run.steps[0])
            self.assertNotIn(0, run.not_done)
            self.assertIn("/tmp/prova.txt", cons.files)

    def test_si_tras_la_cabecera_no_pide_renglones_sale_antes_de_fallar(self):
        cons = Zsh()
        real = cons.enter

        def enter():
            real()
            if cons.heredoc is not None:
                cons.prompt = "heredoc]"      # algo que no se entiende
        cons.enter = enter
        with ready(Fitxer.CODE, cons) as (run, go):
            errors = go()
            self.assertEqual(len(errors), 1)
            self.assertIn("no pide los renglones", str(errors[0]))
            self.assertEqual(cons.ran, [self.HEAD, "id"])
            self.assertEqual([d[:2] for d in cons.log if d[-1] == "heredoc]"], [("key", "ctrl+c")])

    def test_una_terminal_que_se_quedo_en_un_bloque_se_cancela_antes_de_escribir(self):
        cons = Zsh()
        with ready('executa "id"', cons) as (run, go):
            cons.heredoc, cons.prompt = ["/tmp/otro.txt", ""], "heredoc>"      # quedó así de antes
            cons.lines += [cons.HEAD, "└─$ tee /tmp/otro.txt >/dev/null <<'PRACTEXT'"]
            self.assertEqual(go(), [])
            self.assertEqual(cons.ran, ["id"])
            self.assertEqual([d[0] for d in cons.log if d[-1] == "heredoc>"], ["key"])      # solo el Ctrl+C
            self.assertTrue(any("Ctrl+C" in n for n in notes(run)), notes(run))


class OtrosPasos(unittest.TestCase):
    """ha_de_sortir, llegeix, executa_error, neteja, repeteix_fins, executa_tot y terminal."""

    def test_ha_de_sortir(self):
        cons = Consola(answers={"systemctl is-active ssh": (["active"], "anna@pc:~$")})
        with ready('executa "systemctl is-active ssh"\nha_de_sortir "active|activo"\nha_de_sortir "inactive" 2', cons) as (run, go):
            errors = go()
            self.assertEqual(len(errors), 1)
            self.assertIn("inactive", str(errors[0]))

    def test_llegeix_cerca_del_ancla_y_nunca_inventa(self):
        cons = Consola(answers={"ip -4 -br addr": (["lo  UNKNOWN  127.0.0.1/8", "enp0s3  UP  22.22.22.80/24"], "anna@pc:~$")})
        code = 'executa "ip -4 -br addr"\nllegeix IP "ip" "enp0s3"\nllegeix PRIMERA "ip"\nllegeix MAC "mac"'
        with ready(code, cons) as (run, go):
            errors = go()
            self.assertEqual((run.vars["IP"], run.vars["PRIMERA"]), ("22.22.22.80", "127.0.0.1"))
            self.assertEqual(len(errors), 1)
            self.assertNotIn("MAC", run.vars)

    def test_executa_error_y_neteja(self):
        cons = Consola(answers={"ftp 10.0.0.9": (["ftp: connect: Connection refused"], "anna@pc:~$"),
                                "sudo userdel -r jv1": (["userdel: el usuario «jv1» no existe"], "anna@pc:~$")})
        with ready('neteja "sudo userdel -r jv1"\nexecuta_error "ftp 10.0.0.9" "refused"\nexecuta_error "id" "denied"', cons) as (run, go):
            errors = go()
            self.assertEqual(len(errors), 1)
            self.assertIn("Se esperaba el error", str(errors[0]))
            self.assertEqual(run.notes, [])          # ni el error buscado ni el de la limpieza son avisos

    def test_repeteix_fins(self):
        count = []
        cons = Consola(answers={"systemctl is-active ssh": lambda c, l: (count.append(1),
                                                                         (["active" if len(count) == 3 else "activating"], c.base))[1]})
        with ready('repeteix_fins "systemctl is-active ssh" "active"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual(len(count), 3)

    def test_repeteix_fins_cuenta_solo_la_espera_y_dice_lo_que_ha_salido(self):
        for secs, tries in (("20", 4), ("5", 3)):      # 0, 6, 12, 18 s de espera; y con poco tiempo, 3 intentos igual
            secs_seen = iter(range(26, 99, 15))
            cons = Consola(answers={"date +%S": lambda c, l: ([str(next(secs_seen))], c.base)})
            with ready(f'repeteix_fins "date +%S" "5" {secs}', cons) as (run, go):
                errors = go()
                self.assertEqual(len(cons.ran), tries, secs)
                self.assertEqual(len(errors), 1)
                self.assertIn(f"He repetido «date +%S» {tries} veces", str(errors[0]))
                self.assertIn("ha ido saliendo: 26, 41, 56", str(errors[0]))

    def test_executa_tot_una_captura_por_pagina(self):
        cons = Consola(answers={"more /etc/services": (["tcpmux 1/tcp"], "--More--(12%)")})
        cons.pages = [["echo 7/tcp"], ["discard 9/tcp"]]
        with ready('executa_tot "more /etc/services" "Serveis"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual(run.shots, ["Serveis", "Serveis (2)", "Serveis (3)"])
            self.assertEqual(cons.keys, ["space", "space"])

    def test_terminal_en_la_consola_no_abre_nada(self):
        cons = Consola()
        with ready('terminal', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual(cons.log, [])
            self.assertTrue(run.ts()["open"] and run.ts()["tty"])


class LlegeixConIA(unittest.TestCase):
    """`llegeix` que no encuentra el dato: antes de fallar, la IA elige entre los datos de ese tipo que hay escritos en
    la salida (nunca escribe ella el valor)."""
    OUT = ["lo  UNKNOWN  127.0.0.1/8", "enp0s3", "   UP", "   22.2 2.22.80/24"]      # (el dato, lejos y partido)

    def _run(self, ia=None):
        cons = Consola(answers={"ip -4 -br addr": (self.OUT, "anna@pc:~$")})
        seen = []

        def spy(what, cands, image=None, text="", hide=(), brief=""):
            seen.append(list(cands))
            return ia(cands)
        with contextlib.ExitStack() as stack:
            if ia is not None:
                stack.enter_context(mock.patch.object(steps_term.ai, "ready", lambda: True))
                stack.enter_context(mock.patch.object(steps_term.ai, "read_value", spy))
            with ready('executa "ip -4 -br addr"\nllegeix IPCLI "ip" "enp0s3"', cons) as (run, go):
                errors = go()
                return errors, run.vars.get("IPCLI"), notes(run), seen, run

    def test_la_ia_elige_el_dato_que_esta_en_pantalla(self):
        errors, value, said, seen, run = self._run(lambda c: (c.index("22.22.22.80"), "IA de mentira"))
        self.assertEqual((errors, value), ([], "22.22.22.80"))
        self.assertEqual(seen, [["127.0.0.1", "22.22.22.80"]])      # solo datos del tipo y escritos en la salida
        self.assertTrue(any("IPCLI = 22.22.22.80" in n and "IA" in n and "compruébalo" in n for n in said), said)
        self.assertEqual(sum(run._ai_calls.values()), 1)            # cuenta como una consulta del paso

    def test_lo_que_no_esta_entre_los_datos_de_la_pantalla_se_rechaza(self):
        for answer in ((7, "IA de mentira"), (None, "ningún candidato encaja")):
            errors, value, _said, seen, _run = self._run(lambda c, a=answer: a)
            self.assertEqual(len(errors), 1)
            self.assertIn("No encuentro", str(errors[0]))
            self.assertIsNone(value)
            self.assertEqual(len(seen), 1)

    def test_sin_ia_falla_como_siempre(self):
        errors, value, said, seen, _run = self._run()
        self.assertEqual((len(errors), value, seen), (1, None, []))


class Agrandable(Consola):
    """Un escritorio Linux con UNA ventana de terminal en `rects[0]` (x0, x1); cada Super+Flecha arriba la pasa a la
    siguiente de `rects` (si no quedan, no cambia nada)."""

    def __init__(self, rects):
        super().__init__()
        self.rects = list(rects)

    size = lambda self: (1000, 600)  # noqa: E731

    def screenshot(self):
        from PIL import ImageDraw, ImageFont
        img = Image.new("RGB", (1000, 600), (60, 110, 170))
        d, f = ImageDraw.Draw(img), ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 15)
        x0, x1 = self.rects[0]
        d.rectangle([x0, 30, x1, 60], fill=(70, 70, 70))
        d.rectangle([x0, 60, x1, 600], fill=(25, 25, 25))
        for n, line in enumerate(["total 8", "-rw-r--r-- 1 anna anna 12 notas.txt", "anna@pc:~$"]):
            d.text((x0 + 6, 66 + 22 * n), line, font=f, fill=(220, 220, 220))
        buf = io.BytesIO()
        img.save(buf, "PNG")
        return buf.getvalue()

    def key(self, combo):
        super().key(combo)
        if combo.lower() == "super+up" and len(self.rects) > 1:
            self.rects.pop(0)


class Agrandar(unittest.TestCase):
    """Una terminal con ventana en Linux que no está a toda la pantalla se agranda (Super+Flecha arriba) antes de teclear:
    en Kali se abría saliéndose por abajo y la salida larga escondía el indicador."""

    def grow(self, rects):
        cons = Agrandable(rects)
        with ready('executa "ls"', cons) as (run, go):
            run.ts()["tty"] = False
            png = cons.screenshot()
            done = run._grow(png, term.area(png, None, "linux"))
            return done, cons.keys, notes(run), run.ts()

    def test_ventana_pequena_a_la_derecha_se_agranda_una_vez(self):
        done, keys, said, ts = self.grow([(300, 1000), (0, 1000)])
        self.assertTrue(done)
        self.assertEqual(keys, ["super+up"])
        self.assertEqual(said, [])
        self.assertIsNone(ts["box"])      # la caja y la foto del indicador se vuelven a tomar

    def test_ventana_ya_a_toda_la_pantalla_no_se_toca(self):
        self.assertEqual(self.grow([(0, 1000), (300, 1000)])[:2], (False, []))

    def test_si_la_tecla_la_encoge_se_pulsa_otra_vez(self):
        done, keys, said, _ = self.grow([(300, 1000), (400, 900), (0, 1000)])
        self.assertEqual((done, keys, said), (True, ["super+up", "super+up"], []))

    def test_si_la_tecla_no_hace_nada_una_vez_y_nota(self):
        done, keys, said, _ = self.grow([(300, 1000)])
        self.assertEqual((done, keys), (True, ["super+up"]))
        self.assertEqual(len(said), 1)
        self.assertIn("No he podido agrandar", said[0])

    def test_al_adoptar_la_terminal_se_agranda_y_se_vuelve_a_medir(self):
        cons = Agrandable([(300, 1000), (0, 1000)])
        with ready('executa "ls"', cons) as (run, go):
            run._abc = lambda png, box: False
            ts = run.term_ready()
            self.assertEqual((cons.keys, ts["box"][0], ts["prompt"]), (["super+up"], 0, "anna@pc:~$"))
            run.term_ready()
            self.assertEqual(cons.keys, ["super+up"])      # una vez agrandada no se vuelve a pulsar

    def test_en_windows_y_en_la_consola_de_texto_nada(self):
        cons = Agrandable([(300, 1000), (0, 1000)])
        with ready('executa "ls"', cons) as (run, go):
            run.vm_os[run.cur] = "windows"
            run.ts()["tty"] = False
            png = cons.screenshot()
            self.assertFalse(run._grow(png, term.area(png, None, "windows")))
            run.vm_os[run.cur], run.ts()["tty"] = "linux", True
            self.assertFalse(run._grow(png, term.area(png, None, "linux")))
            self.assertEqual(cons.keys, [])


class Terminal(unittest.TestCase):
    """Piezas sueltas de la terminal: las de vm.py que siguen usando el revisor y el rescate, y lo que aprendieron las
    que ya no están (ahora en term.py y en el reconocimiento del indicador Cisco)."""

    def test_el_indicador_mal_leido_no_se_toma_por_texto_que_sobra(self):
        def like(want, read):
            t = steps_term.TermSteps()
            t.ts = lambda: {"cisco": want}
            return t._cisco_like(read)
        self.assertTrue(like("Router#", "Routert"))                  # la lectura confunde la almohadilla
        self.assertTrue(like("R1(config-if)#", "Rl (config-if) #"))
        self.assertTrue(like("Router(config)#", "Router(confia)4"))  # (lectura real de Packet Tracer)
        self.assertFalse(like("R1(config-if)#", "R1(config-if)#ip address 192."))      # aquí sí quedaba algo escrito
        self.assertFalse(like("", "Router#") or like("Router#", ""))
        self.assertTrue(like("R2#", "R2t"))
        self.assertFalse(like("R2#", "R2#q"))                        # una letra suelta de más no es el indicador
        self.assertFalse(like("Router#", "Router>"))                 # otro modo del aparato

    def test_si_se_traga_la_primera_letra_no_vale(self):
        cmd = "copy running-config startup-config"
        row = lambda t: [{"text": t, "x": 10, "y": 100}]  # noqa: E731
        self.assertEqual(vm.typed_verdict(row("R2#opy running-config startup-config"), cmd, "es")[0], "duda")
        self.assertEqual(vm.typed_verdict(row("R2#copy running-config startup-config"), cmd, "es")[0], "ok")
        self.assertEqual(vm.typed_verdict(row("R2#copy runnlng-conflg startup-config"), cmd, "es")[0], "ok")      # esto sí es la lectura

    def test_los_avisos_del_router_no_tapan_el_indicador_aunque_se_lean_mal(self):
        for noise in ("%SYS-5-CONFIG_I: Configured from console by console", "sSYS-5-CoNFIG_I: Configured from console by console",
                      "%LINK-3-UPDOWN: Interface GigabitEthernet0/1, changed state to down", "8LINEPROTO-5-UPDOWN: Line protocol on Interface"):
            rows = [{"text": t} for t in ("R2(config-if)#end", "R2#", noise)]
            self.assertEqual((term.waiting(rows), term.prompt_row(rows)["text"]), ("prompt", "R2#"), noise)
        self.assertIsNone(term.waiting([{"text": "anna@pc:~$ ls"}, {"text": "total 0"}]))      # una salida normal sigue contando

    def test_como_sale_con_el_otro_teclado(self):
        self.assertEqual(vm.as_typed('ls -l /etc/*.conf | grep "net"', "es", "us"), "ls /l &etc&}.conf  grep @net@")
        self.assertEqual(vm.as_typed("ls", "es", "us"), "ls")

    def test_veredicto(self):
        row = lambda t: [{"text": t, "x": 10, "y": 30}]  # noqa: E731
        cmd = 'cat /etc/passwd | grep "root" > a.txt'
        self.assertEqual(vm.typed_verdict(row("anna@pc:~$ " + cmd), cmd, "es")[0], "ok")
        self.assertEqual(vm.typed_verdict(row("anna@pc:~S cat/etc/passwd|grep“root”>a.txt"), cmd, "es")[0], "ok")      # como lo lee el lector
        self.assertEqual(vm.typed_verdict(row("anna@pc:~$ " + vm.as_typed(cmd, "es", "us")), cmd, "es")[0], "otro")
        self.assertEqual(vm.typed_verdict(row("anna@pc:~$ CAT nOTAS.TXT"), "cat Notas.txt", "es")[0], "mayus")
        self.assertEqual(vm.typed_verdict(row("anna@pc:~$ cat /etc/pas"), cmd, "es")[0], "no")
        self.assertEqual(vm.typed_verdict(row("anna@pc:~$ cat /etc/passwd | grep root"), cmd, "es")[0], "duda")
        # la orden partida en dos renglones porque no cabía
        two = [{"text": "anna@pc:~$ cat /etc/passwd | gr", "x": 10, "y": 30}, {"text": 'ep "root" > a.txt', "x": 10, "y": 50}]
        self.assertEqual(vm.typed_verdict(two, cmd, "es")[0], "ok")
        self.assertEqual(vm.typed_verdict(row("anna@pc:~$ q" + cmd), cmd, "es")[3][-2:], "$q")      # lo que había delante

    def test_ordenes_que_se_quedan_abiertas(self):
        for cmd in ("nano f.txt", "sudo vim /etc/hosts", "cat /var/log/syslog | more", "sudo su", "su - jv1", "python3",
                    "ssh a@b", "tail -f x", "top", "passwd jv1", "man ls", "sudo netdiscover -r 10.0.10.0/24"):
            self.assertTrue(term.stays_open(cmd), cmd)
        for cmd in ("ls -l", "python3 a.py", "tail -n 5 x", "ping -c 4 a", "sudo apt install tree -y", "cat nano.txt",
                    "sudo netdiscover -P -r 10.0.10.0/24"):
            self.assertFalse(term.stays_open(cmd), cmd)
        self.assertTrue(term.is_pager("cat x | more") and term.is_pager("man ls") and not term.is_pager("nano x"))

    def test_indicador(self):
        for t in ("anna@pc:~$", "anna@pc:~/Activitat2.2S", "root@kali:/home/kali#", "C:\\Users\\anna>", "PS C:\\Users\\anna>",
                  "Router#", "mysql>", "└─$"):
            self.assertTrue(vm.is_prompt(t), t)
        for t in ("--Más--(12%)", "rm: ¿borrar 'a.txt'?", "[sudo] contraseña para anna:", "64 bytes from 10.0.10.1", ""):
            self.assertFalse(vm.is_prompt(t), t)
        self.assertFalse(vm.is_prompt('anna@pc:~$ cat a | grep -v "#"', 'cat a | grep -v "#"'))      # el renglón de la propia orden

    def test_errores_solo_de_la_ultima_orden(self):
        rows = ["anna@pc:~$ cat noexiste.txt", "cat: noexiste.txt: No such file or directory", "anna@pc:~$ sleep 4", "anna@pc:~$"]
        items = [box(t, 10, 20 + 20 * n) for n, t in enumerate(rows)]
        self.assertEqual(term.errors_in(vm.output_text(items, "sleep 4", "anna@pc:~$")), [])
        self.assertEqual(term.errors_in(vm.output_text(items, "s1eep A", "anna@pc:~$")), [])      # aunque la orden se lea mal
        self.assertIn("no such file or directory", term.errors_in(vm.output_text(items[:3], "cat noexiste.txt")))

    def test_el_cursor_que_parpadea_no_es_un_cambio(self):
        def shot(*rects):
            from PIL import ImageDraw
            img = Image.new("RGB", (1280, 800), (48, 10, 36))
            for r in rects:
                ImageDraw.Draw(img).rectangle(r, fill=(255, 255, 255))
            buf = io.BytesIO()
            img.save(buf, "PNG")
            return buf.getvalue()
        base = shot()
        self.assertTrue(vm.same_screen(base, shot((300, 400, 308, 417))))                 # el bloque del cursor
        self.assertFalse(vm.same_screen(base, shot((70, 400, 400, 417))))                 # un renglón nuevo
        self.assertFalse(vm.same_screen(base, shot((300, 400, 308, 417), (640, 5, 700, 15))))      # cursor y otra cosa lejos


def gui(texts, bg=(60, 90, 140), boxes=()):
    """Una pantalla de escritorio fabricada (640×400): rectángulos y rótulos [(texto, x, y, tamaño, color)]."""
    from PIL import ImageDraw, ImageFont
    img = Image.new("RGB", (640, 400), bg)
    d = ImageDraw.Draw(img)
    for rect, fill in boxes:
        d.rectangle(rect, fill=fill)
    for text, x, y, size, fill in texts:
        d.text((x, y), text, font=ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", size), fill=fill)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


DESK = gui([("Carpeta personal", 20, 70, 13, (255, 255, 255)), ("Papelera", 20, 150, 13, (255, 255, 255))])


class Escritorio(Consola):
    """Un escritorio sin terminal abierta. `opens`: lo que abre la terminal («ctrl+alt+t», «menu» = tecla Super,
    «terminal» e Intro, «run» = Win+R, «cmd» e Intro; nada = no se abre nunca). `menu`: lo que hace la tecla Super
    («search» = el buscador con resultados, «empty» = el buscador sin programas, None = nada). La terminal que se abre
    es la consola de mentira de siempre."""

    def __init__(self, opens="ctrl+alt+t", menu="search", prompt="anna@pc:~$", **kw):
        super().__init__(prompt=prompt, **kw)
        self.opens, self.menu, self.where, self.query = opens, menu, "desk", ""
        self.typed = []

    def screenshot(self):
        if self.where == "desk":
            return DESK
        if self.where == "search":
            res = [("Terminal", 280, 200, 15, (255, 255, 255))] if self.menu == "search" and "termin" in self.query else []
            return gui([(self.query or "Escribe para buscar", 230, 18, 15, (255, 255, 255))] + res, bg=(30, 30, 30),
                       boxes=[((200, 10, 440, 44), (70, 70, 70))])
        if self.where == "run":
            return gui([("Ejecutar", 40, 210, 14, (0, 0, 0)), ("Abrir:", 40, 260, 13, (0, 0, 0)),
                        (self.query, 100, 260, 13, (0, 0, 0))], boxes=[((30, 200, 420, 330), (240, 240, 240))])
        return super().screenshot()

    def type(self, text, slow=False):
        if self.where == "term":
            return super().type(text, slow)
        self._sent("type", text)
        self.typed.append(text)
        if self.where in ("search", "run"):
            self.query += text
        return []

    def enter(self):
        if self.where == "term":
            return super().enter()
        self._sent("enter")
        if (self.where, self.opens, self.query) in (("search", "menu", "terminal"), ("run", "run", "cmd"),
                                                     ("run", "run", "powershell")):
            self.where = "term"

    def key(self, combo):
        if self.where == "term":
            return super().key(combo)
        self._sent("key", combo.lower())
        k = combo.lower()
        self.keys.append(k)
        if k == "ctrl+alt+t" and self.opens == "ctrl+alt+t":
            self.where = "term"
        elif k == "super" and self.menu and self.where == "desk":
            self.where, self.query = "search", ""
        elif k == "win+r" and self.where == "desk":
            self.where, self.query = "run", ""
        elif k == "ctrl+shift+return" and self.where == "run" and self.opens == "run":
            self.where = "term"
        elif k == "escape":
            self.where = "desk"



class Ventanas(Escritorio):
    """Windows con ventanas de consola de verdad (no una consola de texto): Win+R abre el cuadro «Ejecutar» aunque ya
    haya una consola delante, y cada Intro en él abre una ventana nueva que enseña `shows(lo que se escribió)`. Lo que se
    teclea dentro de una consola queda en `inside`."""

    def __init__(self, shows):
        super().__init__(opens="run", prompt="")
        self.shows, self.opened, self.inside = shows, [], []

    def screenshot(self):
        if self.where != "term":
            return super().screenshot()
        rows = self.shows(self.opened[-1])
        return gui([("Windows PowerShell" if "powershell" in self.opened[-1] else "Símbolo del sistema", 60, 40, 13,
                     (0, 0, 0))] + [(t, 56, 66 + 20 * n, 14, (230, 230, 230)) for n, t in enumerate(rows)],
                   boxes=[((50, 34, 600, 60), (240, 240, 240)), ((50, 60, 600, 380), (12, 12, 12))])

    def type(self, text, slow=False):
        if self.where == "term":
            self._sent("type", text)
            self.inside.append(text)
            return []
        return super().type(text, slow)

    def enter(self):
        self._sent("enter")
        if self.where == "run":
            self.opened.append(self.query)
            self.where = "term"

    def key(self, combo):
        k = combo.lower()
        self._sent("key", k)
        self.keys.append(k)
        if k == "win+r":
            self.where, self.query = "run", ""
        elif k == "ctrl+shift+return" and self.where == "run":
            self.enter()
        elif k == "escape" and self.where == "run":
            self.where = "term" if self.opened else "desk"


class AbrirEnWindows(unittest.TestCase):
    """La terminal que se acaba de abrir se adopta: nunca se lanza otra encima, y las órdenes de PowerShell no se
    teclean en una cmd."""

    def test_si_no_se_ve_su_indicador_no_abre_otra_encima(self):
        cons = Ventanas(lambda q: ["Windows PowerShell", "Cargando el perfil del usuario"])
        with ready('terminal "powershell"', cons) as (run, go):
            run.vm_os["vm"] = "windows"
            calls, first = [], run.open_terminal
            run.open_terminal = lambda mode="": (calls.append(mode), first(mode))[1]
            errs = go() + go()                                   # el paso, y otra vez (la segunda mirada del motor)
            self.assertEqual(len(errs), 2)
            self.assertEqual(len(calls), 2)
            self.assertEqual(cons.keys.count("win+r"), 1, cons.keys)     # la segunda vez no lanza otra PowerShell
            self.assertIn("No abro otra", str(errs[1]))

    def test_powershell_pedida_y_sale_una_cmd_no_teclea_nada(self):
        cons = Ventanas(lambda q: ["Microsoft Windows [Version 10.0]", "", "C:\\Users\\alumne>"])
        with ready('terminal "powershell"\nexecuta "Get-Date -Format yyyy"', cons) as (run, go):
            run.vm_os["vm"] = "windows"
            errs = go()
            self.assertEqual(len(errs), 2)
            self.assertEqual(cons.keys.count("win+r"), 1, cons.keys)
            self.assertEqual(cons.inside, [])                    # «Get-Date» no acaba en la cmd

    def test_la_powershell_pedida_sirve_para_los_pasos_siguientes(self):
        cons = Ventanas(lambda q: ["Windows PowerShell", "", "PS C:\\Users\\alumne>" if "powershell" in q else
                                   "C:\\Users\\alumne>"])
        with ready('terminal "powershell"', cons) as (run, go):
            run.vm_os["vm"] = "windows"
            self.assertEqual(go(), [])
            self.assertEqual((cons.opened, run.ts()["want"]), (["powershell"], "powershell"))
            run.ts()["photo"] = None
            run.term_ready()                                     # (lo que hace `executa` antes de teclear)
            self.assertEqual(cons.keys.count("win+r"), 1, cons.keys)
            self.assertIsNone(run.ts()["launch"])


class Abrir(unittest.TestCase):
    """Abrir una terminal (paso `terminal`, o cuando un paso necesita una y no la hay)."""

    def test_gnome_con_ctrl_alt_t(self):
        cons = Escritorio()
        with ready('terminal\nexecuta "ls"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual((cons.keys[:1], cons.typed, cons.ran), (["ctrl+alt+t"], [], ["ls"]))

    def test_gnome_plan_b_con_el_buscador(self):
        cons = Escritorio(opens="menu")
        with ready("terminal", cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual((cons.keys, cons.typed, cons.where), (["ctrl+alt+t", "super"], ["terminal"], "term"))

    def test_gnome_si_la_tecla_super_no_abre_nada_no_teclea(self):
        cons = Escritorio(opens=None, menu=None)
        with ready("terminal", cons) as (run, go):
            errs = go()
            self.assertEqual(len(errs), 1)
            self.assertEqual(cons.typed, [])                     # «terminal» no acaba en otra ventana
            self.assertNotIn("enter", [d[0] for d in cons.log])
            self.assertIn("buscador", str(errs[0]))

    def test_gnome_si_en_el_buscador_no_sale_la_terminal_no_pulsa_intro(self):
        cons = Escritorio(opens=None, menu="empty")
        with ready("terminal", cons) as (run, go):
            errs = go()
            self.assertEqual(len(errs), 1)
            self.assertNotIn("enter", [d[0] for d in cons.log])
            self.assertIn("escape", cons.keys)
            self.assertEqual(cons.where, "desk")

    def test_windows_con_ejecutar(self):
        for mode, key in (("", None), ("admin", "ctrl+shift+return")):
            cons = Escritorio(opens="run", prompt="C:\\Users\\alumne>")
            with ready(f'terminal "{mode}"' if mode else "terminal", cons) as (run, go):
                run.vm_os["vm"] = "windows"
                run._wrong_kind = lambda png, box, mode: False      # (la consola de mentira no tiene título que leer)
                self.assertEqual(go(), [], mode)
                self.assertEqual((cons.keys[0], cons.typed, cons.where), ("win+r", ["cmd"], "term"), mode)
                self.assertEqual(key in cons.keys, bool(key), mode)

    def test_sin_manera_de_abrirla_falla_sin_teclear_nada(self):
        cons = Escritorio(opens=None, menu=None)
        with ready('executa "ls"', cons) as (run, go):
            errs = go()
            self.assertEqual(len(errs), 1)
            self.assertEqual((cons.typed, cons.ran), ([], []))

    def test_tecleja_escribe_sin_intro(self):
        cons = Consola()
        with ready('tecleja "hola"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual(cons.line, "hola")
            self.assertNotIn("enter", [d[0] for d in cons.log])


MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"


def window(rows, cursor, cols=80, nrows=20):
    """Una terminal CON VENTANA sobre un escritorio (900×520): letra de ancho fijo y suavizada, cada letra en su celda de
    9×18 (como las de verdad) y el cursor de bloque en la columna `cursor` del último renglón. No es la consola de texto:
    se lee con el lector de pantalla y con el exacto (`glyphs.Reader`)."""
    from PIL import ImageDraw, ImageFont
    img = Image.new("RGB", (900, 520), (60, 90, 140))
    d, f = ImageDraw.Draw(img), ImageFont.truetype(MONO, 13)
    x0, y0 = 60, 70
    d.rectangle([x0 - 6, y0 - 28, x0 + cols * 9 + 6, y0 - 1], fill=(225, 225, 225))
    d.rectangle([x0 - 6, y0, x0 + cols * 9 + 6, y0 + nrows * 18 + 6], fill=(20, 20, 20))
    rows = rows[-nrows:]
    for r, text in enumerate(rows):
        for c, ch in enumerate(text[:cols]):
            d.text((x0 + c * 9, y0 + 3 + r * 18), ch, font=f, fill=(220, 220, 220))
    r = len(rows) - 1
    d.rectangle([x0 + cursor * 9, y0 + 3 + r * 18, x0 + cursor * 9 + 8, y0 + 3 + r * 18 + 17], fill=(220, 220, 220))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


class Ventana(Consola):
    """La consola de mentira, pero dibujada como una terminal con ventana (GNOME, cmd). Teclea tal cual (con tildes)
    si el teclado es el elegido. `lose`: letras que no llegan nunca (PowerShell pierde las mayúsculas con tilde);
    `stuck`: teclas de borrar que no borran (cuántas veces)."""

    def __init__(self, lose="", stuck=0, **kw):
        super().__init__(**kw)
        self.lose, self.stuck = lose, stuck

    def screenshot(self):
        if self._late > 0:
            self._late -= 1
            return self._old
        rows = self.rows()
        return window(rows, len(self.prompt) + 1 + len(self.line) if self.prompt else len(rows[-1]))

    def type(self, text, slow=False):
        if self.layout != self.real or not self.focus:
            return super().type(text, slow)
        self._sent("type", text)
        self.line += "".join(c for c in text if c not in self.lose)
        return []

    def key(self, combo):
        if combo.lower() in ("ctrl+u", "escape", "ctrl+c") and self.stuck:
            self.stuck -= 1
            self._sent("key", combo.lower())
            self.keys.append(combo.lower())
            return
        super().key(combo)


def typed_lines(cons):
    return [d[1] for d in cons.log if d[0] == "type"]


def forget_letters():
    """Borra las letras aprendidas que han guardado otras pruebas (en la carpeta temporal de testkit)."""
    import shutil
    assert str(core.MEM).startswith(testkit.TMP)
    shutil.rmtree(core.MEM / "letras", ignore_errors=True)


class Abecedario(unittest.TestCase):
    """Al adoptar una terminal con ventana se aprende su letra tecleando el abecedario SIN Intro y borrándolo; después
    se lee celda a celda (0/O, 1/l/I/|, 5/S, 8/B no se confunden)."""
    ROW = "O0 l1I| S5 B8 ~;{} srv-AB5C210"

    def setUp(self):
        forget_letters()

    def test_aprende_sin_intro_y_luego_lee_exacto(self):
        cons = Ventana(prompt="alumne@srv01:~$", answers={"hostname": ([self.ROW], "alumne@srv01:~$")})
        cons.lines = ["Bienvenido a srv01", ""]
        with ready('terminal\nexecuta "hostname"\nllegeix NOM "linia"', cons) as (run, go):
            self.assertEqual(go(), [])
            sent = typed_lines(cons)
            self.assertEqual(sent, list(steps_term.ABC) + ["hostname"])
            kinds = [d[0] if d[0] != "key" else d[1] for d in cons.log if d[0] in ("type", "key", "enter")]
            self.assertEqual(kinds, ["type", "ctrl+u"] * 4 + ["type", "enter"])      # ningún Intro con el abecedario
            self.assertEqual(cons.ran, ["hostname"])
            self.assertGreaterEqual(run._reader().coverage(), 100)
            self.assertTrue(any("Aprendo la letra" in str(x) for x in run.log))
            self.assertEqual(run.vars["NOM"], self.ROW)
            self.assertTrue(run.last_out["rows"][-1]["exact"])
        # en otra práctica, con lo aprendido guardado, basta la primera línea para comprobarlo
        cons2 = Ventana(prompt="alumne@srv01:~$")
        cons2.lines = ["Bienvenido a srv01", ""]
        with ready("terminal", cons2) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual(typed_lines(cons2), [steps_term.ABC[0]])
            self.assertNotIn("enter", [d[0] for d in cons2.log])

    def test_linea_a_la_que_le_faltan_letras_no_se_aprende(self):
        cons = Ventana(prompt="alumne@srv01:~$", lose="ÁÉÍÓÚÀÈÒÏÜ")
        cons.lines = ["", ""]
        with ready("terminal", cons) as (run, go):
            self.assertEqual(go(), [])
            chars = set(run._reader().chars)
            self.assertTrue({"a", "Z", "~", "{"} <= chars)
            self.assertFalse({"á", "ç", "Á"} & chars)                      # la línea 4 entera, fuera
            self.assertNotIn("enter", [d[0] for d in cons.log])

    def test_teclado_cambiado_no_aprende_nada(self):
        cons = Ventana(prompt="alumne@srv01:~$", real="us")
        cons.lines = ["", ""]
        with ready("terminal", cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual(run._reader().coverage(), 0)
            self.assertEqual(len(typed_lines(cons)), 2)                     # la segunda ya no cuadra: se para ahí
            self.assertNotIn("enter", [d[0] for d in cons.log])
        # cuando la primera orden descubre el teclado de verdad, se aprende ya con él
        forget_letters()
        cons = Ventana(prompt="alumne@srv01:~$", real="us")
        cons.lines = ["", ""]
        with ready('terminal\nexecuta "ls -l"', cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual((cons.layout, cons.ran), ("us", ["ls -l"]))
            self.assertGreaterEqual(run._reader().coverage(), 100)
            self.assertEqual([d[0] for d in cons.log].count("enter"), 1)

    def test_linea_que_no_se_borra_plan_b_y_sigue(self):
        cons = Ventana(prompt="alumne@srv01:~$", stuck=1)                   # el primer Ctrl+U no borra
        cons.lines = ["", ""]
        with ready("terminal", cons) as (run, go):
            self.assertEqual(go(), [])
            self.assertEqual(cons.keys[:2], ["ctrl+u", "ctrl+c"])
            self.assertEqual(len(typed_lines(cons)), 4)
            self.assertGreaterEqual(run._reader().coverage(), 100)
            self.assertNotIn("enter", [d[0] for d in cons.log])
        forget_letters()
        cons = Ventana(prompt="C:\\Users\\alumne>", stuck=1)                # Windows: se borra con Escape (y otro)
        cons.lines = ["Microsoft Windows [Versión 10.0]", ""]
        with ready("terminal", cons) as (run, go):
            run.vm_os["vm"] = "windows"
            self.assertEqual(go(), [])
            self.assertEqual(cons.keys[:3], ["escape", "escape", "escape"])
            self.assertEqual(len(typed_lines(cons)), 4)
            self.assertNotIn("enter", [d[0] for d in cons.log])

    def test_si_no_hay_manera_de_borrarla_se_deja_de_aprender_y_nunca_intro(self):
        cons = Ventana(prompt="alumne@srv01:~$", stuck=99)
        cons.lines = ["", ""]
        with ready("terminal", cons) as (run, go):
            go()
            self.assertEqual(typed_lines(cons), [steps_term.ABC[0]])
            self.assertNotIn("enter", [d[0] for d in cons.log])

    def test_si_la_pantalla_deja_de_ser_la_terminal_se_para(self):
        cons = Ventana(prompt="alumne@srv01:~$")
        cons.lines = ["", ""]
        with ready("terminal", cons) as (run, go):
            real, away = run.guard, []

            def guard(allow=()):
                if len(typed_lines(cons)) == 1 and not cons.line and not away:
                    away.append(1)
                    return dict(real(allow), png=DESK)     # justo antes de la segunda línea: otra pantalla
                return real(allow)
            run.guard = guard
            self.assertEqual(go(), [])
            self.assertEqual(typed_lines(cons), [steps_term.ABC[0]])
            self.assertNotIn("enter", [d[0] for d in cons.log])

    def test_ni_en_la_consola_de_texto_ni_dentro_de_otro_programa(self):
        for cons in (Consola(prompt="alumne@srv01:~$"), Ventana(prompt="mysql>")):
            cons.lines = ["", ""]
            with ready("terminal", cons) as (run, go):
                go()
                self.assertEqual(typed_lines(cons), [], cons.prompt)


class LlegeixDudoso(unittest.TestCase):
    """`llegeix` con un dato leído solo por el lector de pantalla y con letras que se confunden."""

    def setUp(self):
        forget_letters()

    def _run(self, again_same=False, ia=None):
        cons = Ventana(prompt="alumne@srv01:~$", answers={"hostname": (["DESKTOP-AB5C210"], "alumne@srv01:~$")})
        cons.lines = ["", ""]
        real = term._read_band

        def misread(png, band, scale=None):      # a su escala lee «DESKT0P»; a la otra, bien (o igual de mal)
            t = real(png, band, scale)
            if "DESK" not in t:
                return t
            return "DESKT0P-AB5C210" if scale is None or again_same else "DESKTOP-AB5C210"
        stack = contextlib.ExitStack()
        stack.enter_context(mock.patch.object(term, "_read_band", misread))
        if ia is not None:
            stack.enter_context(mock.patch.object(steps_term.ai, "ready", lambda: True))
            stack.enter_context(mock.patch.object(steps_term.ai, "read_value", ia))
        with stack, ready('executa "hostname"\nllegeix NOMPC "linia"', cons) as (run, go):
            run._abc = lambda png, box: False      # (sin el abecedario: solo el lector de pantalla)
            self.assertEqual(go(), [])
            return run.vars["NOMPC"], [n for n in notes(run) if "NOMPC" in n]

    def test_dos_lecturas_que_no_coinciden_y_sin_ia_avisa(self):
        value, said = self._run()
        self.assertEqual(value, "DESKT0P-AB5C210")
        self.assertTrue(any("NOMPC" in n and "compruébalo" in n for n in said), said)

    def test_la_ia_elige_viendo_el_recorte(self):
        seen = []

        def ia(what, cands, image=None, text="", hide=(), brief=""):
            seen.append((cands, image is not None))
            good = [k for k, c in enumerate(cands) if c == "DESKTOP-AB5C210"]
            return (good or [next(k for k, c in enumerate(cands) if "DESK" in c)])[0], "IA de mentira"
        value, said = self._run(ia=ia)
        self.assertEqual(value, "DESKTOP-AB5C210")
        self.assertEqual(said, [])
        self.assertTrue(seen[-1][1])                                 # con el recorte

    def test_dos_lecturas_iguales_valen(self):
        value, said = self._run(again_same=True)
        self.assertEqual((value, said), ("DESKT0P-AB5C210", []))


class ConDialogo(Ventana):
    """Una terminal con ventana en la que una orden con «&» abre un cuadro de diálogo que tapa sus últimos renglones."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.dialog = False

    def enter(self):
        line = self.line
        super().enter()
        if line.rstrip().endswith("&"):
            self.lines.append("[1] 5636")
            self.dialog = True

    def screenshot(self):
        png = super().screenshot()
        if not self.dialog:
            return png
        from PIL import ImageDraw, ImageFont
        img = Image.open(io.BytesIO(png)).convert("RGB")
        d, f = ImageDraw.Draw(img), ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 13)
        d.rectangle([300, 250, 700, 500], fill=(240, 240, 240))
        d.rectangle([300, 250, 700, 280], fill=(200, 200, 200))
        d.text((320, 258), "Formulari de prova", font=f, fill=(0, 0, 0))
        d.text((520, 470), "Cancelar   Aceptar", font=f, fill=(0, 0, 0))
        buf = io.BytesIO()
        img.save(buf, "PNG")
        return buf.getvalue()


class VentanaEncima(unittest.TestCase):
    """Una orden con «&» que abre una ventana encima de la terminal: no se espera el tiempo entero ni se avisa."""

    def setUp(self):
        forget_letters()

    def test_la_ventana_nueva_da_la_orden_por_lanzada(self):
        cons = ConDialogo(prompt="alumne@srv01:~$")
        cons.lines = ["", ""]
        with ready('executa "zenity --forms --title=prova &" 12', cons) as (run, go):
            run._abc = lambda png, box: False
            t0 = steps_term.time.time()
            self.assertEqual(go(), [])
            self.assertLess(steps_term.time.time() - t0, 10)          # no ha esperado los 12 s
            self.assertEqual(notes(run), [])                         # ni «no había terminado» ni «Cancelar Aceptar»
            self.assertEqual(run.last_out["waiting"], "window")

    def test_aviso_de_un_programa_tras_el_indicador_no_es_ocupada(self):
        rows = [{"text": t} for t in ("anna@pc:~$ zenity --info &", "[1] 5636", "anna@pc:~$",
                                      "LibEGL warning: egl: failed to create dri2 screen")]
        self.assertEqual(term.waiting(rows), "prompt")
        self.assertTrue(term.noise("(zenity:5636): Gtk-WARNING **: 10:20:11.512: x") and term.noise("Gtk-Message: x"))
        self.assertFalse(term.noise("Libro de warning"))
