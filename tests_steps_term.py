"""Pruebas de los pasos de órdenes (`steps_term.py`) y de las piezas de `vm.py` que leían una terminal.

Las órdenes se prueban delante de una consola de texto de mentira que se DIBUJA con el tipo de letra de verdad de la
consola de Linux: así pasan por el camino de verdad (term, glyphs, screen), que la lee exacta y deprisa.

    .venv/bin/python -m unittest tests_steps_term -v
"""
import testkit  # noqa: F401
import contextlib
import functools
import hashlib
import io
import re
import time
import unittest
from unittest import mock

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import core
import desatasco
import engine
import glyphs
import recover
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


class Larga(Consola):
    """Una consola que, como una terminal de verdad, sigue en el renglón de debajo lo que no cabe en 80 columnas."""

    @staticmethod
    def _cut(text):
        return [text[k:k + 80] for k in range(0, len(text), 80)] or [""]

    def rows(self):
        last = self.prompt + (" " if self.prompt else "") + self.line
        parts = self._cut(last.rstrip() if not self.line else last)
        return self.lines[-(25 - len(parts)):] + parts

    def enter(self):
        super().enter()
        self.lines = [part for t in self.lines for part in self._cut(t)]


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
        run.shot = lambda png, text, tty=None: run.shots.append(text)      # (`tty`: la consola, para recortarla)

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

    # (R13, caso real 24-12) una orden larga ocupa dos renglones; el lector exacto solo mira el del cursor (y se come un
    # espacio: «cut-c8-150») y dice «mal escrita»: la app estuvo más de 5 minutos borrando y reescribiendo la orden buena
    LONG = ("journalctl -b -1 --no-pager -o short --since 06:42:10 --until 06:43:30 | grep -v dbus-daemon | "
            "cut -c8-150 | tail -16")

    # (R13, nuevo defecto) la orden real, con comillas y «\|»: 69 letras en el primer renglón (detrás de «anna@pc:~$ »)
    REAL = ("journalctl -b -1 --no-pager -o short --since 06:42:10 --until 06:43:30 | grep -v 'dbus-daemon\\|10440\\|rtkit' "
            "| cut -c8-150 | tail -16")

    def long_run(self, cons, typing=None, cmd=None, misread=lambda s: s.replace("cut -c", "cut-c")):
        sent = []
        real = cons.type
        cmd = cmd or self.LONG

        def type_(text, slow=False):
            sent.append(text)
            return real(typing(text) if typing else text, slow)

        class Exact:      # el lector exacto de una ventana de terminal: solo ve el renglón del cursor (y lo lee `misread`)
            def check_typed(self, before, after, area, text):
                last = misread(cons.rows()[-1])
                return {"ok": False, "seen": last, "why": "", "left": None, "y": None, "front": "", "cells": len(last)}

            def learn(self, *a, **k):
                return 0

            def knows(self, png, area):
                return False

            def grid(self, png, area):
                return None
        cons.type = type_
        with ready(f'executa "{cmd}"', cons) as (run, go), mock.patch.object(term, "_typed_console", lambda *a: None):
            run._reader = Exact
            return run, go(), sent

    def test_r13_orden_larga_en_dos_renglones_se_comprueba_entera_y_se_ejecuta(self):
        cons = Larga()
        run, errors, sent = self.long_run(cons)
        self.assertEqual(errors, [])
        self.assertEqual(cons.ran, [self.LONG])
        self.assertEqual(sent, [self.LONG])      # a la primera: ni borrar ni reescribir
        self.assertNotIn("ctrl+u", cons.keys)

    def test_r13_lo_mal_escrito_se_reescribe_dos_veces_y_luego_fallo_llano(self):
        # el teclado se come una letra del segundo renglón SIEMPRE: tres veces escrita (dos reescrituras), nunca
        # ejecutada, el renglón vacío y un fallo que no se repite (NoRetry), en vez de borrar y reescribir sin fin
        cons = Larga()
        run, errors, sent = self.long_run(cons, typing=lambda t: t[:100] + t[101:])
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], core.NoRetry)
        self.assertIn("No consigo escribir bien", str(errors[0]))
        self.assertIn("3 veces", str(errors[0]))
        self.assertEqual((len(sent), cons.ran, cons.line), (3, [], ""))

    def test_r13_parecido_sin_espacios_y_con_letras_del_lector(self):
        alike = steps_term._alike
        self.assertTrue(alike("grep -v dbus | cut-c8-150 | tail -16", "grep -v dbus | cut -c8-150 | tail -16"))
        self.assertTrue(alike("journalctl -b -1 --no-pager | grep -v dbus-daemen", "journalctl -b -1 --no-pager | grep -v dbus-daemon"))
        self.assertFalse(alike("userdel -r ana", "userdel -r anna"))                 # una letra de menos: tecla perdida
        self.assertFalse(alike("userdel -r jv", "userdel -r jv3"))
        self.assertFalse(alike("useradd -m alumne2 -s /bin/bash", "useradd -m alumne3 -s /bin/bash"))      # cifra distinta
        self.assertFalse(alike("rm -rf /hame/ana", "rm -rf /home/ana"))               # orden corta: ni una letra
        self.assertFalse(alike("journalctl -b -1 --na-pagar | grep -v dbus-daemen", "journalctl -b -1 --no-pager | grep -v dbus-daemon"))

    def test_r13_la_orden_real_con_comillas_partida_en_renglones_se_ejecuta_a_la_primera(self):
        # el caso real (comillas y «\|») en 2 renglones, con el lector exacto comiéndose el espacio de «cut -c» y además
        # leyendo una letra como otra («daemen»): el lector de la consola ve la orden entera tal cual
        for misread in (lambda s: s.replace("cut -c", "cut-c"), lambda s: s.replace("daemon", "daemen").replace("cut -c", "cut-c"),
                        lambda s: s.replace(" | ", "|")):
            cons = Larga()
            run, errors, sent = self.long_run(cons, cmd=self.REAL, misread=misread)
            self.assertEqual((errors, cons.ran, sent), ([], [self.REAL], [self.REAL]))

    def test_r13_una_orden_larga_mal_tecleada_de_verdad_nunca_se_ejecuta(self):
        # (nuevo defecto de R13) el teclado deja la orden mal de verdad y el lector exacto lo ve: antes se comparaba sin
        # comillas, sin mayúsculas y sin espacios, y se ejecutaba «grep -v dbus-daemon\|…'» (la terminal se quedaba en «>»),
        # «tee …/documentos/…» o «tail - 16». Ahora: 3 veces escrita, nunca ejecutada, el renglón vacío y un fallo llano
        mayus = self.REAL.replace("tail -16", "tee /home/alumne/Documentos/Registro.txt")
        cases = {
            "falta la comilla": (self.REAL, lambda t: t.replace("'dbus", "dbus")),
            "se pierde la Mayús": (mayus, lambda t: t.replace("Documentos", "documentos")),
            "un espacio de más": (self.REAL, lambda t: t.replace("tail -16", "tail - 16")),
            "un espacio de menos": (self.REAL, lambda t: t.replace("cut -c8", "cut-c8")),
            "una letra cambiada de verdad": (self.REAL, lambda t: t.replace("daemon", "daemen")),
            "un espacio de más al final del 1.er renglón": (self.REAL, lambda t: t[:68] + " " + t[68:]),
            "un espacio de más al principio del 2.º renglón": (self.REAL, lambda t: t[:69] + " " + t[69:]),
            "una letra de menos en el 1.er renglón": (self.REAL, lambda t: t.replace("short", "shrt")),
        }
        for name, (cmd, typing) in cases.items():
            with self.subTest(name):
                cons = Larga()
                run, errors, sent = self.long_run(cons, typing=typing, cmd=cmd)
                self.assertEqual((len(sent), cons.ran, cons.line), (3, [], ""))
                self.assertEqual(len(errors), 1)
                self.assertIsInstance(errors[0], core.NoRetry)
                self.assertIn("No consigo escribir bien", str(errors[0]))
                # el aviso enseña el sitio donde está la tecla mal (antes: el principio de la orden y el final de lo visto)
                bad = typing(cmd)
                at = next(k for k, (a, b) in enumerate(zip(cmd, bad)) if a != b)
                self.assertIn(bad[max(0, at - 6):at + 6].strip(), str(errors[0]))

    def test_r13_el_aviso_dice_donde_se_tuerce(self):
        where, text = steps_term._where, self.REAL
        self.assertEqual(where("ls -la", "ls -1a"), ("ls -la", "ls -1a"))
        want, got = where(text, text.replace("tail -16", "tail - 16"))
        self.assertTrue(want.endswith("| tail -16") and got.endswith("| tail - 16") and got.startswith("…"), (want, got))
        want, got = where(text, text.replace("'dbus", "dbus")[69:])      # (solo el renglón del cursor)
        self.assertIn("grep -v 'dbus", want)
        self.assertIn("grep -v dbus", got)
        for w in where(text, text.replace("short", "shrt")):
            self.assertLessEqual(len(w), 58)
            self.assertFalse(w.strip("…").startswith(" ") or w.strip("…").endswith(" "))

    def test_r13_comparar_con_los_dos_lectores(self):
        alike, text = steps_term._alike, self.REAL
        # el lector de pantalla (una ventana): se come espacios, confunde |/l/I, 0/O, las comillas de otra forma, la tilde
        ocr_row = "journalctl -b -1 --no-pager -o short --since 06:42:1O --until 06:43:3\n0 | grep -v ’dbus-daemon\\l10440\\lrtkit' | cut-c8-150 l tail -16"
        self.assertTrue(alike(ocr_row, text))
        # (2.ª revisión) una tilde que el de pantalla no ve: es también lo que deja la tecla muerta perdida («Música» →
        # «Musica»). Sin el exacto nadie la ha visto y no vale; si el exacto la ve en su sitio, era cosa del otro lector
        self.assertFalse(alike("ls -l /home/alumne/Musica | grep -v Cosas", "ls -l /home/alumne/Música | grep -v Cosas"))
        self.assertTrue(alike("ls -l /home/alumne/Musica | grep -v Cosas", "ls -l /home/alumne/Música | grep -v Cosas",
                              exact="ls -l /home/alumne/Música | grep -v Cosas"))
        self.assertTrue(alike("cat /etc/hosts | grep -v localhost | sort | uniq -c", "cat /etc/hosts | grep -v localhost | sort | uniq -c"))
        # lo que deja una tecla perdida o de más, nunca
        self.assertFalse(alike(ocr_row.replace("’dbus", "dbus"), text))                       # una comilla que falta
        self.assertFalse(alike(ocr_row.replace("tail -16", "tail - 16"), text))               # un espacio de más
        self.assertFalse(alike("tee /home/alumne/documentos/Registro.txt | sort", "tee /home/alumne/Documentos/Registro.txt | sort"))
        self.assertFalse(alike("grep -v Cosas | sort -n | tail -n 20 | xargs", "grep -v cosas | sort -n | tail -n 20 | xargs", exact="grep -v Cosas | sort -n | tail -n 20 | xargs"))
        # un corte de renglón vale por los espacios que caigan ahí; en la consola de texto, tal cual
        self.assertTrue(alike("echo uno dos tres cuatro cinco seis\nsiete ocho", "echo uno dos tres cuatro cinco seis siete ocho"))
        self.assertFalse(alike("echo uno dos tres cuatro cinco seis  siete ocho", "echo uno dos tres cuatro cinco seis siete ocho", cells=True))
        # el exacto: su lectura es el final de la orden, sin perdonar comillas, mayúsculas ni tildes
        self.assertTrue(alike(ocr_row, text, exact="0 | grep -v 'dbus-daemon\\|10440\\|rtkit' | cut -c8-150 | tail -16"))
        self.assertTrue(alike(ocr_row, text, exact="0 | grep -v 'dbus-d�emon\\|10440\\|rtkit' | cut -c8-150 | tail -16"))
        self.assertFalse(alike(ocr_row, text, exact="0 | grep -v dbus-daemon\\|10440\\|rtkit' | cut -c8-150 | tail -16"))
        self.assertFalse(alike(ocr_row, text, exact="0 | grep -v ’dbus-daemon\\|10440\\|rtkit' | cut -c8-150 | tail -16"))
        self.assertFalse(alike(ocr_row, text, exact=" 0 | grep -v 'dbus-daemon\\|10440\\|rtkit' | cut -c8-150 | tail -16"))
        self.assertFalse(alike(ocr_row, text, exact=""))
        # un espacio que no ve ninguno de los dos es una tecla perdida; si uno lo ve, era el otro lector
        self.assertFalse(alike(ocr_row, text, exact="0 | grep -v 'dbus-daemon\\|10440\\|rtkit' | cut-c8-150 | tail -16"))
        self.assertTrue(alike(ocr_row.replace("cut-c8", "cut -c8"), text, exact="0 | grep -v 'dbus-daemon\\|10440\\|rtkit' | cut-c8-150 | tail -16"))
        # una letra leída como otra solo si el otro lector la ve bien en ese sitio
        self.assertTrue(alike(ocr_row, text, exact="0 | grep -v 'dbus-daemen\\|10440\\|rtkit' | cut -c8-150 | tail -16"))
        self.assertFalse(alike(ocr_row.replace("daemon", "daemen"), text, exact="0 | grep -v 'dbus-daemen\\|10440\\|rtkit' | cut -c8-150 | tail -16"))
        # con las celdas en su sitio (True), los espacios ya están comprobados: los de más del lector de pantalla no cuentan
        self.assertTrue(alike(ocr_row.replace("tail -16", "tail - 16"), text, exact=True))
        self.assertFalse(alike(ocr_row.replace("’dbus", "dbus"), text, exact=True))
        # las comillas dobles, que el lector de pantalla a veces lee como dos simples; una simple sola es otra tecla
        quoted = 'grep -v "dbus-daemon" /var/log/syslog | tail -n 40'
        self.assertTrue(alike(quoted.replace('"', "''").replace(" -n", "\n-n"), quoted))
        self.assertFalse(alike(quoted.replace('"', "'").replace(" -n", "\n-n"), quoted))

    def test_r13_mayus_o_tilde_perdidas_solo_valen_si_el_exacto_ve_la_letra_buena(self):
        # (R13, 2.ª revisión) el lector de pantalla no distingue «Vídeos» de «Videos» ni «Scripts» de «scripts», y eso
        # mismo deja el teclado cuando pierde la tecla muerta o la Mayús (o le sobra la Mayús). Antes se perdonaban
        # todas, sin límite y sin apuntarlas («videos/clases/sistemas» pasaba). Ahora solo si el exacto ve la buena
        alike = steps_term._alike
        T = ("cp -r /home/alumne/Vídeos/Clases/Sistemas/ /home/alumne/Escritorio/Copia/ && journalctl -b -1 --no-pager "
             "| grep -v 'dbus' | tail -16")

        def rows(s):      # en dos renglones, como los junta `_wrapped_seen` en una ventana
            return s[:80] + "\n" + s[80:]
        bad = {"tilde perdida": T.replace("Vídeos", "Videos"),
               "Mayús perdida en C y S": T.replace("Clases/Sistemas", "clases/sistemas"),
               "todo junto": T.replace("Vídeos/Clases/Sistemas", "videos/clases/sistemas"),
               "Mayús de más en una o": T.replace("Copia", "COpia"),
               "Mayús perdida y leída «5»": T.replace("Sistemas", "5istemas"),
               "en el 2.º renglón": T.replace("--no-pager", "--nO-pager")}
        for name, typed in bad.items():
            with self.subTest(name):
                self.assertEqual(len(typed), len(T))
                self.assertFalse(alike(rows(typed), T))                     # sin el exacto, nadie ha visto esa letra
                self.assertFalse(alike(rows(typed), T, exact=True))         # las celdas en su sitio, las letras sin ver
                self.assertFalse(alike(rows(typed), T, exact=typed))        # el exacto ve la letra mal
                blind = "".join(a if a == b else glyphs.UNKNOWN for a, b in zip(T, typed))
                self.assertFalse(alike(rows(typed), T, exact=blind))        # el exacto no sabe leer esa celda
                if typed[:80] != T[:80]:
                    self.assertFalse(alike(rows(typed), T, exact=T[80:]))   # el exacto no llega al 1.er renglón
                # el exacto ve la letra buena: lo del de pantalla era cosa suya (y no gasta las letras de `_budget`)
                self.assertTrue(alike(rows(typed), T, exact=T))
                self.assertTrue(alike(rows(typed), T, exact=blind, blind_ok=True))      # (lo único: nadie la ha visto)
        # lo que solo confunde el lector se le sigue perdonando sin el exacto (y una letra leída como otra, con tope)
        ocr = rows(T).replace("| grep", "l grep").replace("-1 ", "-l ").replace("'dbus'", "’dbus’").replace("| tail", "1 tail")
        self.assertTrue(alike(ocr, T))
        self.assertTrue(alike(ocr.replace("dbus", "dbas"), T))
        self.assertFalse(alike(ocr.replace("dbus", "dbas").replace("tail", "taul").replace("grep", "grop"), T))
        # el aviso: lo leído en un renglón (el corte de «journalc|tl» no lleva espacio) y el sitio de la letra dudosa
        shown, spot = steps_term._show(rows(T.replace("Vídeos", "videos")), T)
        self.assertEqual(shown, T.replace("Vídeos", "videos"))
        want, got = steps_term._where(T, shown, spot=spot)
        self.assertIn("/Vídeos/", want)
        self.assertIn("/videos/", got)
        # qué es lo que también deja el teclado (y lo que el lector lee de eso)
        slip = steps_term._slip
        for t, s in (("S", "s"), ("S", "5"), ("V", "v"), ("C", "c"), ("o", "O"), ("í", "i"), ("í", "l"), ("Í", "i"),
                     ("Í", "I"), ("ú", "u"), ("à", "a"), ("I", "l"), ("Z", "2"), ("ñ", "n"),
                     ("o", "0"), ("s", "5"), ("i", "l")):      # (la Mayús de más, y el lector lee esa mayúscula como su gemela)
            self.assertTrue(slip(t, s), (t, s))
        # y lo que solo confunde el lector (una cifra o un signo con su gemela, las comillas de otra forma)
        for t, s in (("0", "O"), ("0", "o"), ("|", "l"), ("|", "1"), ("|", "I"), ("1", "l"), ("1", "I"), ("l", "I"),
                     ("l", "1"), ("5", "S"), ("8", "B"), ("2", "Z"), ("'", "’"), ("'", "`"), ('"', "“"), ("a", "a")):
            self.assertFalse(slip(t, s), (t, s))

    def test_r13_el_cursor_de_detras_no_es_una_tecla_de_mas(self):
        # en una ventana, el lector de pantalla lee a veces el cursor del final como «I» o «|»: no es parte de la orden
        cmd = "journalctl -b -1 --no-pager | grep -v rtkit | cut -c8-150 | tail -n 16 | sort | uniq -c | sort -rn"
        rows = [{"text": "anna@pc:~$ " + cmd[:69], "x": 4}, {"text": cmd[69:] + " I", "x": 4}]
        me = mock.Mock(ts=lambda: {})
        with mock.patch.object(term, "tail", lambda *a: rows):
            seen = steps_term.TermSteps._wrapped_seen(me, b"", (0, 0, 640, 400), cmd)
            self.assertEqual(seen, cmd[:69] + "\n" + cmd[69:])
            self.assertTrue(steps_term._alike(seen, cmd))
            rows[1]["text"] = cmd[69:] + "nI"      # (el cursor sí se quita; una letra de más, no)
            self.assertFalse(steps_term._alike(steps_term.TermSteps._wrapped_seen(me, b"", (0, 0, 640, 400), cmd), cmd))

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

    # (X6, caso real 24-12) tras `executa "gnome-calculator &"` el programa suelta muchos avisos detrás del indicador:
    # el indicador queda muy arriba (o fuera de la pantalla) y la app decía «sigue ocupada» y no tecleaba la orden siguiente
    P6 = "alumne@ubuntu-client:~$"
    WARN6 = (["(gnome-calculator:10042): Adwaita-WARNING **: 06:39:32.023: Using GtkSettings:gtk-application-prefer-dark",
              "h media queries instead.", ""] * 2
             + ["** (gnome-calculator:10042): WARNING **: 06:39:32.023: Couldn't download Banco Central Europeo rates",
                "t, retrying", ""] * 2
             + ["libEGL warning: failed to get driver name for fd -1", "", "MESA: error: ZINK: failed to choose pdev",
                "libEGL warning: egl: failed to create dri2 screen"])

    def bg6(self, lines, sent="gnome-calculator &", bg=True):
        cons = Consola(prompt=self.P6)
        cons.lines, cons.prompt, cons.stages = lines, "", [([], self.P6)]
        with ready('executa "pkill gnome-calculator"', cons) as (run, go):
            run.ts().update(bg=bg, sent=sent)
            return cons, run, go()

    def test_x6_avisos_de_un_programa_de_fondo_tapan_el_indicador_un_intro_y_la_orden(self):
        p = self.P6
        up = [p + " gnome-calculator &", "[1] 10042", p] + self.WARN6      # el indicador, 16 renglones más arriba
        gone = up[:3] + self.WARN6 + self.WARN6                             # el indicador, fuera de la pantalla
        for name, lines in (("arriba", up), ("fuera", gone)):
            cons, run, errors = self.bg6(lines)
            self.assertEqual(errors, [], name)
            self.assertEqual(cons.ran, ["", "pkill gnome-calculator"], name)      # UN Intro y la orden siguiente
            self.assertEqual((cons.keys, notes(run)), ([], []), name)

    def test_x6_sin_ampersand_ni_indicador_a_la_vista_no_se_pulsa_intro(self):
        # la última orden NO iba a segundo plano y no se ve ningún indicador: puede seguir trabajando, no se toca
        lines = [self.P6 + " journalctl -f"] + self.WARN6 + self.WARN6
        cons, run, errors = self.bg6(lines, sent="journalctl -f", bg=False)
        self.assertEqual(len(errors), 1)
        self.assertIn("sigue ocupada", str(errors[0]))
        self.assertEqual(cons.log, [])

    def test_x6_si_detras_del_indicador_algo_pide_respuesta_no_se_pulsa_intro(self):
        p = self.P6
        for ask in ("[sudo] password for alumne:", "Do you want to continue? [Y/n]"):
            # (debajo, renglones que no son avisos del sistema: si no, la pregunta ya es «el último renglón» y se atiende antes)
            lines = [p + " gnome-calculator &", "[1] 10042", p] + self.WARN6[:6] + [ask, "t, retrying", "h media queries instead."]
            cons, run, errors = self.bg6(lines)
            self.assertEqual(len(errors), 1, ask)
            self.assertIn("sigue ocupada", str(errors[0]), ask)
            self.assertEqual(cons.log, [], ask)      # ni un Intro, que contestaría la pregunta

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

    def test_pregunta_sin_respuesta_en_el_guion_falla_sin_contestarla(self):
        # (1 bis, y encargo «preguntas») borraría: en todos los modos es de la persona (su tarjeta); aquí elige «Cancelar
        # la orden»: Ctrl+C, sin teclear nada más
        for onfail in ("auto", "ia", "ask"):
            cons = Consola(answers={"apt remove tree": ([], "¿Desea continuar? [S/n]")})
            with ready('executa "apt remove tree"', cons) as (run, go):
                run.onfail = onfail
                cards = []
                run.ask = lambda kind, text, **k: (cards.append(k.get("decidir")), steps_term.CANCELAR)[1]
                errors = go()
                self.assertEqual(len(errors), 1)
                self.assertIn("pregunta", str(errors[0]))
                self.assertEqual(cards, [True], onfail)
                self.assertEqual(cons.keys, ["ctrl+c"], onfail)
                self.assertEqual(cons.ran, ["apt remove tree"], onfail)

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
            # lo comprobado se apunta para recuadrarlo en la captura siguiente; lo que no ha salido, no
            self.assertEqual(run.evidence, ["active|activo"])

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

    def test_paso_cerrado_tampoco_pregunta_para_leer(self):
        """Nota de E1 (NUEVO-E1-2): un paso por el que ya no se pregunta a la IA (recover.CLOSED) tampoco hace la
        consulta de lectura de `llegeix`, aunque le queden consultas."""
        cons = Consola(answers={"ip -4 -br addr": (self.OUT, "anna@pc:~$")})
        seen = []

        def spy(what, cands, image=None, text="", hide=(), brief=""):
            seen.append(list(cands))
            return cands.index("22.22.22.80"), "IA de mentira"

        with mock.patch.object(steps_term.ai, "ready", lambda: True), \
                mock.patch.object(steps_term.ai, "read_value", spy):
            with ready('executa "ip -4 -br addr"\nllegeix IPCLI "ip" "enp0s3"', cons) as (run, go):
                run.__dict__[recover.CLOSED] = set(range(len(run.steps)))      # (todos cerrados)
                errors = go()
        self.assertEqual((len(errors), run.vars.get("IPCLI"), seen), (1, None, []))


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


class VentanaLarga(Ventana):
    """Una terminal con ventana que, como las de verdad, sigue en el renglón de debajo lo que no cabe en 80 columnas."""

    @staticmethod
    def _cut(text):
        return [text[k:k + 80] for k in range(0, len(text), 80)] or [""]

    def rows(self):
        last = self.prompt + (" " if self.prompt else "") + self.line
        parts = self._cut(last.rstrip() if not self.line else last)
        return self.lines[-(20 - len(parts)):] + parts

    def screenshot(self):
        if self._late > 0:
            self._late -= 1
            return self._old
        rows = self.rows()
        return window(rows, (len(self.prompt) + 1 + len(self.line)) % 80 if self.prompt else len(rows[-1]))

    def enter(self):
        super().enter()
        self.lines = [part for t in self.lines for part in self._cut(t)]


class LargaEnVentana(unittest.TestCase):
    """(R13) Una orden larga partida en dos renglones de una terminal con ventana, con el lector exacto (que ha aprendido
    la letra con el abecedario) y el lector de pantalla de verdad."""
    REAL = Ordenes.REAL

    def setUp(self):
        forget_letters()

    def long_run(self, cmd, typing=None, opinion=None):
        """(consola, errores, veces escrita). `typing`: lo que le pasa a la orden al teclearla; `opinion`: lo que dice el
        lector exacto de la orden en vez de lo suyo (de las demás líneas, lo suyo)."""
        cons = VentanaLarga(prompt="alumne@srv01:~$")
        cons.lines = ["Bienvenido a srv01", ""]
        real = cons.type
        cons.type = lambda text, slow=False: real(typing(text) if typing and text == cmd else text, slow)
        with ready(f'terminal\nexecuta "{cmd}"', cons) as (run, go):
            if opinion:
                mine = run._reader

                def reader():
                    r = mine()

                    class Opina:
                        def __getattr__(self, k):
                            return getattr(r, k)

                        def check_typed(self, before, after, area, text):
                            got = r.check_typed(before, after, area, text)
                            return opinion(got) if text == cmd else got
                    return Opina() if r is not None else None
                run._reader = reader
            errors = go()
        return cons, errors, len([t for t in typed_lines(cons) if t not in steps_term.ABC])

    def test_bien_escrita_se_ejecuta_a_la_primera(self):
        cons, errors, times = self.long_run(self.REAL)
        self.assertEqual((errors, cons.ran, times), ([], [self.REAL], 1))

    def test_si_el_exacto_lee_mal_lo_que_el_otro_lector_ve_bien_se_ejecuta(self):
        # como en el caso real: el exacto dice «mal escrita» y en su lectura falta el espacio de «cut -c» (o lee una
        # letra por otra), pero el lector de pantalla ve ese espacio y esa letra bien: es cosa del exacto
        for misread in (lambda s: s.replace("cut -c", "cut-c"), lambda s: s.replace("daemon", "daemen")):
            forget_letters()
            cons, errors, times = self.long_run(
                self.REAL, opinion=lambda got: dict(got, ok=False, seen=misread(got["seen"])) if got["ok"] else got)
            self.assertEqual((errors, cons.ran, times), ([], [self.REAL], 1))

    def test_mal_tecleada_de_verdad_nunca_se_ejecuta(self):
        mayus = self.REAL.replace("tail -16", "tee /home/alumne/Documentos/Registro.txt")
        cases = {"falta la comilla": (self.REAL, lambda t: t.replace("'dbus", "dbus")),
                 "se pierde la Mayús": (mayus, lambda t: t.replace("Documentos", "documentos")),
                 "un espacio de más": (self.REAL, lambda t: t.replace("tail -16", "tail - 16")),
                 "un espacio de menos": (self.REAL, lambda t: t.replace("cut -c8", "cut-c8"))}
        for name, (cmd, typing) in cases.items():
            with self.subTest(name):
                forget_letters()
                cons, errors, times = self.long_run(cmd, typing)
                self.assertEqual((cons.ran, times, cons.line), ([], 3, ""))
                self.assertEqual(len(errors), 1)
                self.assertIsInstance(errors[0], core.NoRetry)

    # (R13, 2.ª revisión) órdenes con una carpeta con Mayúscula o con tilde
    SCR = ("cp /home/alumne/Scripts/copia_seguridad.sh /tmp/x.sh && journalctl -b -1 --no-pager -o short --since 06:42:10 "
           "| grep -v 'dbus-daemon' | cut -c8-150 | tail -16")
    VIDEOS = REAL.replace("tail -16", "tee /home/alumne/Vídeos/lista.txt")
    # (sin rejilla, term.typed dice «ok» de esta: el corte de renglón cae en un espacio y el lector la lee entera)
    SALIDA = ("journalctl --no-pager -o short --since 06:42:10 --until 06:43:30 | grep -v 'dbus-daemon\\|rtkit' "
              "| cut -c8-150 | tee /tmp/Salida.txt")

    @staticmethod
    def no_grid(got):
        """El lector exacto no ve la rejilla: decide solo el lector de pantalla (como en el caso real de R13)."""
        return {"ok": None, "seen": "", "why": "no veo una terminal de letra fija", "left": None, "y": None, "front": "",
                "cells": 0}

    def test_r13_sin_rejilla_la_mayus_o_la_tilde_perdidas_nunca_se_ejecutan(self):
        # antes se ejecutaban: el lector de pantalla lee «videos» por «Vídeos» y «scripts» por «Scripts», y `_alike`
        # perdonaba la tilde y la Mayús sin límite (term.typed decía «duda»); y con «tee /tmp/salida.txt» o la comilla de
        # cierre perdida term.typed ya decía «ok» (compara sin mayúsculas, tildes ni comillas) y nadie lo miraba entero.
        # Ahora: 3 veces escrita, nunca ejecutada, el renglón vacío y un fallo que dice dónde y por qué
        cases = {
            "tilde perdida en el 2.º renglón": (self.VIDEOS, lambda t: t.replace("Vídeos", "Videos"), "Vídeos"),
            "tilde perdida en el 1.er renglón": ("ls /home/alumne/Vídeos/ && " + self.REAL,
                                                 lambda t: t.replace("Vídeos", "Videos"), "Vídeos"),
            "Mayús perdida (S) en el 1.er renglón": (self.SCR, lambda t: t.replace("Scripts", "scripts"), "Scripts"),
            "Mayús perdida (S) en el 2.º renglón, con «ok» de term.typed": (
                self.SALIDA, lambda t: t.replace("Salida", "salida"), "Salida"),
            "Mayús perdida (V) en el 1.er renglón": ("ls /home/alumne/Videos/ && " + self.REAL,
                                                     lambda t: t.replace("Videos", "videos"), "Videos"),
            "comilla de cierre perdida, con «ok» de term.typed": (self.SALIDA, lambda t: t.replace("rtkit'", "rtkit"), None),
        }
        for name, (cmd, typing, word) in cases.items():
            with self.subTest(name):
                forget_letters()
                cons, errors, times = self.long_run(cmd, typing, opinion=self.no_grid)
                self.assertEqual((cons.ran, times, cons.line), ([], 3, ""))
                self.assertEqual(len(errors), 1)
                self.assertIsInstance(errors[0], core.NoRetry)
                msg = str(errors[0])
                if word:      # lo único que no cuadra es una letra que el lector no distingue: se dice así, y dónde
                    self.assertIn("No puedo comprobar", msg)
                    self.assertIn(word, msg)
                    self.assertIn(typing(word).lower(), msg.lower().split("se lee", 1)[1])
                    self.assertNotIn("no sale igual", msg)
                else:
                    self.assertIn("No consigo escribir bien", msg)
                    self.assertIn("rtkit", msg)

    def test_r13_sin_rejilla_lo_bien_escrito_que_se_ve_igual_se_ejecuta_a_la_primera(self):
        for cmd in (self.REAL, self.SCR, self.SALIDA):      # (de SALIDA, term.typed dice «ok» y se mira entera)
            with self.subTest(cmd[:20]):
                forget_letters()
                cons, errors, times = self.long_run(cmd, opinion=self.no_grid)
                self.assertEqual((errors, cons.ran, times), ([], [cmd], 1))

    def test_sin_rejilla_una_orden_corta_con_la_mayus_o_la_tilde_perdidas_no_se_ejecuta(self):
        # lo mismo en una orden de UN renglón: term.typed dice «ok» (compara sin mayúsculas ni tildes) y antes se ejecutaba
        # «ls -l /home/alumne/Videos» o «cat /tmp/salida.txt». Lo bien escrito que se lee igual, a la primera
        for cmd, typing in (("ls -l /home/alumne/Vídeos", lambda t: t.replace("Vídeos", "Videos")),
                            ("cat /tmp/Salida.txt", lambda t: t.replace("Salida", "salida")),
                            ("cp a.sh /home/alumne/Scripts/", lambda t: t.replace("Scripts", "scripts"))):
            with self.subTest(cmd):
                forget_letters()
                cons, errors, times = self.long_run(cmd, typing, opinion=self.no_grid)
                self.assertEqual((cons.ran, times, cons.line), ([], 3, ""))
                self.assertIsInstance(errors[0], core.NoRetry)
                self.assertIn("No puedo comprobar", str(errors[0]))
                self.assertIn(typing(cmd), str(errors[0]))
        for cmd in ("cat /tmp/Salida.txt", "cp a.sh /home/alumne/Scripts/", "grep -v 'dbus' /var/log/syslog | tail -n 5",
                    "cd C:\\Users\\Anna\\Documents"):
            with self.subTest(cmd):
                forget_letters()
                cons, errors, times = self.long_run(cmd, opinion=self.no_grid)
                self.assertEqual((errors, cons.ran, times), ([], [cmd], 1))

    def test_r13_la_tilde_que_nadie_ve_no_se_da_por_buena(self):
        # (P4) bien escrita, pero el lector de pantalla lee «videos» y el exacto no puede mirar o no confirma ninguna
        # letra: no se ejecuta a ciegas, y el fallo dice que no se ha podido comprobar (no que esté mal escrita)
        unsure = lambda got: dict(got, ok=None, unsure=list(range(len(self.VIDEOS)))) if got["ok"] is True else got  # noqa: E731
        for name, opinion in (("sin rejilla", self.no_grid), ("sin letras comprobadas", unsure)):
            with self.subTest(name):
                forget_letters()
                cons, errors, times = self.long_run(self.VIDEOS, opinion=opinion)
                self.assertEqual((cons.ran, times), ([], 3))
                self.assertIn("No puedo comprobar", str(errors[0]))
                self.assertNotIn("no sale igual", str(errors[0]))
        # con el lector exacto (que ha aprendido la letra con el abecedario), la misma orden se ejecuta a la primera
        for cmd in (self.VIDEOS, self.SCR):
            with self.subTest(cmd[:20]):
                forget_letters()
                cons, errors, times = self.long_run(cmd)
                self.assertEqual((errors, cons.ran, times), ([], [cmd], 1))

    # (T1, revisión 2 de R13) la tilde perdida en la «Í» Y el lector de pantalla lee esa «I» como «l», su gemela
    INDICE = "cat /home/alumne/Índice.txt && " + Ordenes.REAL

    @staticmethod
    def reads_l(mine):
        """El lector de pantalla de verdad, pero leyendo «Indice» como «lndice» (la «I» y la «l» son gemelas)."""
        def seen(self, *a, **k):
            return mine(self, *a, **k).replace("Indice", "lndice")
        return mock.patch.object(steps_term.TermSteps, "_wrapped_seen", seen)

    def test_r13_indice_tecleado_indice_y_leido_lndice_sin_exacto_no_se_ejecuta(self):
        # antes se ejecutaba: `_misread` no junta «Í» con «l», la «l» acababa entre las letras leídas como otra, que se
        # perdonan en una orden larga, y la tilde perdida no contaba. Ahora es una letra que nadie ha podido ver bien
        for name, cmd in (("orden larga, 1.er renglón", self.INDICE), ("orden corta", "cat /home/alumne/Índice.txt")):
            with self.subTest(name):
                forget_letters()
                typing = lambda t: t.replace("Índice", "Indice")  # noqa: E731
                with self.reads_l(steps_term.TermSteps._wrapped_seen):
                    cons, errors, times = self.long_run(cmd, typing, opinion=self.no_grid)
                self.assertEqual((cons.ran, times, cons.line), ([], 3, ""))
                self.assertEqual(len(errors), 1)
                self.assertIsInstance(errors[0], core.NoRetry)
                self.assertIn("No puedo comprobar", str(errors[0]))
                self.assertNotIn("no sale igual", str(errors[0]))
        # y lo bien escrito sigue a la primera, con el mismo lector (el de verdad, sin rejilla)
        for cmd in (self.REAL, self.SCR):
            with self.subTest(cmd[:20]):
                forget_letters()
                with self.reads_l(steps_term.TermSteps._wrapped_seen):
                    cons, errors, times = self.long_run(cmd, opinion=self.no_grid)
                self.assertEqual((errors, cons.ran, times), ([], [cmd], 1))

    def test_r13_tilde_perdida_leida_como_gemela_nunca_vale_y_se_dice_que_no_se_puede_comprobar(self):
        # (T1) la letra con tilde o Mayús que el teclado deja sin ella Y que el lector lee como la gemela de la que queda
        # (`_slip` sí, `_misread` no): «Í»→«I» leída «l», «1» o «i»; «í»→«i» leída «l» o «|»; «ó»/«ò»→«o» leída «0». Sin
        # el exacto no vale nunca (antes, las leídas «l» valían), y lo que falla es que nadie la ha visto (antes, las
        # otras decían «no sale igual»): «No puedo comprobar». Lo bien leído sigue valiendo
        r = " && journalctl -b -1 --no-pager -o short --since 06:42:10 | grep -v 'dbus-daemon' | tail -16"
        cases = [("cat /home/alumne/Índice.txt" + r, "Índice", "lndice"),
                 ("cat /home/alumne/Índice.txt" + r, "Índice", "1ndice"),
                 ("cat /home/alumne/Índice.txt" + r, "Índice", "indice"),
                 ("cat /home/alumne/línia.txt" + r, "línia", "llnia"),
                 ("cat /home/alumne/línia.txt" + r, "línia", "l|nia"),
                 ("cat /etc/hosts" + r + " | tee /home/alumne/Configuración.txt", "Configuración", "Configuraci0n"),
                 ("ls /home/alumne/Còpia/" + r, "Còpia", "C0pia"),
                 ('sudo cat "/home/alumne/Mis Fotografías/lista.txt"' + r, "Fotografías", "Fotograflas"),
                 ("cd /home/alumne && cat Índice.txt" + r, "Índice", "lndice"),
                 ("Get-Content C:\\Users\\alumne\\Documents\\Índice.txt | Select-Object -First 20 | Out-File C:\\temp\\x.txt",
                  "Índice", "lndice"),
                 ("cat /home/alumne/Índice.txt", "Índice", "lndice")]

        def rows(s):
            return s[:80].rstrip() + "\n" + s[80:].lstrip() if len(s) > 80 else s
        for cmd, good, read in cases:
            with self.subTest(f"{good} leída {read} en «{cmd[:24]}…»"):
                seen = rows(cmd.replace(good, read))
                self.assertFalse(steps_term._alike(seen, cmd, None))
                self.assertTrue(steps_term._alike(seen, cmd, None, blind_ok=True))      # (solo falla que nadie la ve)
                self.assertTrue(steps_term._alike(rows(cmd), cmd, None))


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


class SegundaLecturaHR20(unittest.TestCase):
    """(HR-20, visto de verdad en Packet Tracer 9) El cursor de sus consolas es una barra pegada a la última letra: el
    renglón suelto se leía «enablem» y la orden no se ejecutaba. La zona entera leída al doble sale bien y decide."""

    class _Run:
        def __init__(self, rows, boom=False):
            self.rows, self.boom = rows, boom

        def pc_rows(self, png, n=8):
            if self.boom:
                raise RuntimeError("sin zona")
            return [{"text": r} for r in self.rows][-n:]

    DUDA = {"verdict": "duda", "score": 0.923, "seen": "enablem", "front": "swltch>", "exact": False, "short": False}

    def zona(self, rows, text, res=None, boom=False):
        return steps_term.TermSteps._typed_zone(self._Run(rows, boom), dict(res or self.DUDA), b"", text)

    def test_la_zona_lee_la_orden_tal_cual(self):
        for rows, text in ((["Switch>enable"], "enable"), (["%LINK-5", "Switch#show vlan brlef"], "show vlan brief"),
                           (["C:>ipconfig"], "ipconfig"), (["R1(config-if)#ip address 10.0.0.1 255.255.255.0"],
                                                           "ip address 10.0.0.1 255.255.255.0")):
            out = self.zona(rows, text)
            self.assertEqual((out["verdict"], out["seen"], out["exact"]), ("ok", text, False), rows)

    def test_la_barra_del_cursor_leida_como_una_raya_se_perdona(self):
        self.assertEqual(self.zona(["Switch>enable|"], "enable")["verdict"], "ok")
        self.assertEqual(self.zona(["Switch>enablel"], "enable")["verdict"], "ok")

    def test_lo_que_no_es_la_orden_sigue_en_duda(self):
        for rows, text in ((["Switch>enablem"], "enable"), (["Switch>enabl"], "enable"), (["Switch>"], "enable"),
                           (["Switch>enable extra"], "enable"), (["una frase cualquiera enable"], "enable"), ([], "enable"),
                           (["Switch>enable"], "   ")):
            self.assertEqual(self.zona(rows, text)["verdict"], "duda", rows)

    def test_si_no_se_puede_leer_la_zona_vale_la_primera_lectura(self):
        self.assertEqual(self.zona(["Switch>enable"], "enable", boom=True), self.DUDA)


class MotivoDeHaDeSortirHR15(unittest.TestCase):
    """HR-15, punto 3: un `ha_de_sortir` que no se cumple dice en su motivo lo que se esperaba Y lo que salió de verdad
    (recortado y sin los datos del alumno), que es lo que luego lee el Asistente para replantear el paso."""

    def fails(self, lines, vars_=None):
        cons = Consola(answers={"systemctl status ssh --no-pager": (lines, "anna@srv:~$")})
        with ready('executa "systemctl status ssh --no-pager"\nha_de_sortir "active (running)" 2', cons) as (run, go):
            run.vars.update(vars_ or {})
            errors = go()
        self.assertEqual(len(errors), 1)
        return str(errors[0])

    def test_el_caso_exacto(self):
        msg = self.fails(["Unit ssh.service could not be found."])
        self.assertIn("«active (running)»", msg)
        self.assertIn("ha salido: «Unit ssh.service could not be found.»", msg)

    def test_sin_salida_lo_dice(self):
        self.assertIn("no ha salido nada", self.fails([]))

    def test_una_salida_larga_se_recorta(self):
        msg = self.fails(["Loaded: loaded (/lib/systemd/system/ssh.service; enabled)", "Active: inactive (dead)",
                          "Docs: man:sshd(8) man:sshd_config(5)", "Process: 811 ExecStartPre=/usr/sbin/sshd -t",
                          "Main PID: 812 (code=exited, status=0/SUCCESS)"])
        self.assertIn("ha salido: «Loaded: loaded", msg)
        self.assertIn("…»", msg)
        self.assertLess(len(msg), 330)

    def test_sin_datos_del_alumno(self):
        msg = self.fails(["Unit ssh.service could not be found for alumne prova7"],
                         {"ALUMNE": "Alumne", "COGNOM": "Prova7"})
        self.assertNotIn("prova7", msg.lower())
        self.assertIn("•••", msg)


class IndicadorPowerShellPegadoNotaRP4(unittest.TestCase):
    """(nota 4 de RP) «PSC:\\…>» (PowerShell leído pegado) es PowerShell también para `_who` y `_wrong_kind`: la única
    regla es `term.powershell`."""

    def test_who_con_el_indicador_pegado_o_con_espacios_de_mas(self):
        for text, user in (("PSC:\\Users\\anna>", "anna"), ("PS  C:\\Users\\prova7>", "prova7"),
                           ("P5C:\\Users\\alumne>", "alumne"), ("PS C:\\Users\\Ana>", "Ana")):
            self.assertEqual(steps_term._who([{"text": text}]), (user, ""), text)

    def test_wrong_kind_con_el_indicador_pegado(self):
        class Fake:
            def __init__(self, prompt):
                self.prompt = prompt

            def ts(self):
                return {"prompt": self.prompt, "photo": "algo"}

            def os_kind(self):
                return "windows"
        with mock.patch.object(steps_term.ocr, "read", lambda *a, **k: [{"text": "Administrador: Windows PowerShell"}]):
            for prompt in ("PSC:\\Users\\anna>", "PSC:\\Windows\\system32>", "psc:\\users\\prova7>"):
                self.assertFalse(steps_term.TermSteps._wrong_kind(Fake(prompt), None, (0, 0, 10, 10), "powershell"), prompt)
                self.assertFalse(steps_term.TermSteps._wrong_kind(Fake(prompt), None, (0, 50, 10, 60), "powershell admin"),
                                 prompt)
                self.assertTrue(steps_term.TermSteps._wrong_kind(Fake(prompt), None, (0, 50, 10, 60), "admin"), prompt)
            self.assertTrue(steps_term.TermSteps._wrong_kind(Fake("C:\\Users\\anna>"), None, (0, 0, 10, 10), "powershell"))

    def test_dentro_de_una_sesion_ssh_la_ventana_no_se_juzga(self):
        """(visto en Windows 11) Con un `ssh` abierto dentro de la PowerShell pedida, el indicador es el de la otra
        máquina: la ventana es la misma. Darla por «equivocada» abría otra terminal encima y las órdenes siguientes se
        tecleaban fuera de la sesión."""
        class Fake:
            def __init__(self, prompt, hops=0):
                self.t = {"prompt": prompt, "photo": "algo", "hops": hops}

            def ts(self):
                return self.t

            def os_kind(self):
                return "windows"
        wrong = steps_term.TermSteps._wrong_kind
        with mock.patch.object(steps_term.ocr, "read", lambda *a, **k: [{"text": "Windows PowerShell"}]):
            for mode in ("powershell", "powershell admin", "admin"):
                for prompt, hops in (("alumne@srv01:~$", 1), ("alumne@srv01:~$", 0), ("root@srv01:/etc#", 2),
                                     ("PS C:\\Users\\alumne>", 1), ("C:\\Users\\alumne>", 1)):
                    fake = Fake(prompt, hops)
                    self.assertFalse(wrong(fake, None, (0, 50, 10, 60), mode), (mode, prompt, hops))
                    self.assertEqual(fake.t["photo"], "algo")                  # y su foto no se olvida
            fake = Fake("C:\\Users\\alumne>")                               # fuera de una sesión se juzga como siempre
            self.assertTrue(wrong(fake, None, (0, 0, 10, 10), "powershell"))
            self.assertIsNone(fake.t["photo"])
            self.assertTrue(wrong(Fake("PS C:\\Users\\alumne>"), None, (0, 50, 10, 60), "powershell admin"))


class PermisoDenegadoConSudoM1(unittest.TestCase):
    """(M1) En el Asistente (`hazlo_tu` False), una orden de Linux que acaba con «Permission denied» (o lo mismo en
    castellano o catalán) y no llevaba sudo se repite UNA vez con sudo delante, sin preguntar a ninguna IA: lo que mira el
    paso siguiente es la salida nueva, el revisor solo ve la repetida y queda una nota llana en el registro. En la pestaña
    «Código» (`hazlo_tu` True), todo como siempre. Donde sudo delante no es correcto, tampoco cambia nada."""
    DENIED = (["cat: /srv/projecte5/notes.txt: Permission denied"], "alumne@srv:~$")
    CODE = 'executa "cat /srv/projecte5/notes.txt"\nha_de_sortir "Reunio dilluns a les 10" 1'

    def run_it(self, code, answers, hazlo_tu=False):
        cons, reviewed = Consola(prompt="alumne@srv:~$", answers=answers), []
        with ready(code, cons) as (run, go):
            run.hazlo_tu = hazlo_tu
            run.review_command = lambda cmd, *a, **k: reviewed.append(cmd)
            errors = go()
        return cons, run, errors, reviewed

    def test_el_caso_real_se_repite_con_sudo_y_el_paso_siguiente_mira_la_salida_nueva(self):
        cons, run, errors, reviewed = self.run_it(self.CODE, {
            "cat /srv/projecte5/notes.txt": self.DENIED,
            "sudo cat /srv/projecte5/notes.txt": (["Reunio dilluns a les 10"], "alumne@srv:~$")})
        self.assertEqual(errors, [])
        self.assertEqual(cons.ran, ["cat /srv/projecte5/notes.txt", "sudo cat /srv/projecte5/notes.txt"])
        self.assertEqual(run.last_out["cmd"], "sudo cat /srv/projecte5/notes.txt")
        self.assertEqual(run.last_out["text"], "Reunio dilluns a les 10")
        self.assertEqual(reviewed, ["sudo cat /srv/projecte5/notes.txt"])      # la del error no la juzga el revisor
        self.assertIn("Para «cat /srv/projecte5/notes.txt» hacían falta permisos de administrador: la repito con sudo.",
                      notes(run))
        self.assertFalse(any("Permission denied" in n or "permission denied" in n for n in notes(run)))

    def test_una_sola_vez_aunque_con_sudo_siga_fallando(self):
        cons, run, errors, _ = self.run_it(self.CODE, {
            "cat /srv/projecte5/notes.txt": self.DENIED,
            "sudo cat /srv/projecte5/notes.txt": (["cat: /srv/projecte5/notes.txt: Permission denied"], "alumne@srv:~$")})
        self.assertEqual(cons.ran, ["cat /srv/projecte5/notes.txt", "sudo cat /srv/projecte5/notes.txt"])
        self.assertEqual(len(errors), 1)      # el ha_de_sortir sigue sin cumplirse: lo trata el rescate, como siempre

    def test_en_catalan_y_en_castellano_tambien(self):
        for said in ("cat: /srv/projecte5/notes.txt: S'ha denegat el permis", "cat: /srv/projecte5/notes.txt: Permiso denegado"):
            cons, _, errors, _ = self.run_it(self.CODE, {
                "cat /srv/projecte5/notes.txt": ([said], "alumne@srv:~$"),
                "sudo cat /srv/projecte5/notes.txt": (["Reunio dilluns a les 10"], "alumne@srv:~$")})
            self.assertEqual((errors, cons.ran[-1]), ([], "sudo cat /srv/projecte5/notes.txt"), said)

    def test_si_sudo_pide_la_contrasena_la_escribe_el_alumno(self):
        cons, run, errors, _ = self.run_it(self.CODE, {
            "cat /srv/projecte5/notes.txt": self.DENIED,
            "sudo cat /srv/projecte5/notes.txt": [([], "[sudo] password for alumne:"),
                                                  (["Reunio dilluns a les 10"], "alumne@srv:~$")]})
        self.assertEqual(errors, [])
        self.assertEqual(len(run.cards_seen), 1)      # la única tarjeta: la contraseña de sudo
        self.assertEqual(run.last_out["cmd"], "sudo cat /srv/projecte5/notes.txt")

    def test_en_la_pestana_codigo_como_siempre(self):
        cons, run, errors, reviewed = self.run_it(self.CODE, {
            "cat /srv/projecte5/notes.txt": self.DENIED,
            "sudo cat /srv/projecte5/notes.txt": (["Reunio dilluns a les 10"], "alumne@srv:~$")}, hazlo_tu=True)
        self.assertEqual(cons.ran, ["cat /srv/projecte5/notes.txt"])
        self.assertEqual(len(errors), 1)
        self.assertEqual(reviewed, ["cat /srv/projecte5/notes.txt"])
        self.assertFalse(any("la repito con sudo" in n for n in notes(run)))

    def test_donde_sudo_delante_no_es_correcto_no_se_repite(self):
        for cmd in ("cd /srv/projecte5", "echo hola > /srv/projecte5/notes.txt", "cat /srv/projecte5/notes.txt | wc -l",
                    "mkdir /srv/projecte5/a && ls /srv/projecte5", "./notes.sh", "ssh alumne@10.0.0.2",
                    "sudo cat /srv/projecte5/notes.txt"):
            cons, run, _, _ = self.run_it(f'executa "{cmd}"', {cmd: (["bash: algo: Permission denied"], "alumne@srv:~$")})
            self.assertEqual(cons.ran, [cmd], cmd)
            self.assertFalse(any("la repito con sudo" in n for n in notes(run)), cmd)

    def test_con_sudo_peligrosa_no_se_repite(self):
        cmd = "rm -rf /srv/projecte5"
        cons, _, _, _ = self.run_it(f'executa "{cmd}"', {cmd: (["rm: cannot remove '/srv/projecte5/notes.txt': "
                                                                "Permission denied"], "alumne@srv:~$")})
        self.assertEqual(cons.ran, [cmd])

    def test_sin_error_de_permisos_no_se_repite(self):
        cons, _, _, _ = self.run_it('executa "cat /srv/x"', {"cat /srv/x": (["cat: /srv/x: No such file or directory"],
                                                                          "alumne@srv:~$")})
        self.assertEqual(cons.ran, ["cat /srv/x"])


class SudoSoloCuandoTocaREV(unittest.TestCase):
    """(REV-1, REV-10, REV-12) La repetición con sudo de M1 NO salta cuando la denegación es lo que enseña la práctica,
    cuando la terminal ya es de otro usuario o equipo, ni cuando el «Permission denied» no es de ESA orden. Y la pestaña
    «Código» ve exactamente los mismos errores que antes de M1."""
    CAT = "cat /srv/projecte5/notes.txt"
    DENIED = (["cat: /srv/projecte5/notes.txt: Permission denied"], "alumne@srv:~$")
    OK = (["Reunio dilluns a les 10"], "alumne@srv:~$")

    def run_it(self, code, answers, hazlo_tu=False, prompt="alumne@srv:~$"):
        cons, reviewed = Consola(prompt=prompt, answers=answers), []
        with ready(code, cons) as (run, go):
            run.hazlo_tu = hazlo_tu
            run.review_command = lambda cmd, sent, png, pr, errs, *a, **k: reviewed.append((cmd, list(errs)))
            errors = go()
        return cons, run, errors, reviewed

    def test_la_denegacion_esperada_no_se_repite_con_sudo(self):
        for after in ('ha_de_sortir "Permission denied"', 'captura_vm "el missatge de permís denegat" "alumne2 no pot llegir"',
                      'text "Com que no té permís, alumne2 no pot llegir el fitxer."'):
            code = f'executa "{self.CAT}"\n{after}'
            cons, run, _, _ = self.run_it(code, {self.CAT: self.DENIED, "sudo " + self.CAT: self.OK})
            self.assertEqual(cons.ran, [self.CAT], after)
            self.assertFalse(any("la repito con sudo" in n for n in notes(run)), after)
        code = f'titol "3" "Comprovar que alumne2 no pot llegir"\nexecuta "{self.CAT}"'      # lo dice el título de antes
        cons, _, _, _ = self.run_it(code, {self.CAT: self.DENIED, "sudo " + self.CAT: self.OK})
        self.assertEqual(cons.ran, [self.CAT])

    def test_la_terminal_de_otro_usuario_no_se_repite_con_sudo(self):
        code = f'executa "su - alumne2"\nexecuta "{self.CAT}"\nha_de_sortir "Reunio"'
        other = "alumne2@srv:~$"      # (la consola de mentira, con otro indicador, contesta por etapas)
        cons, run, _, _ = self.run_it(code, {"su - alumne2": [([], other), (self.DENIED[0], other),
                                                              (["alumne2 is not in the sudoers file."], other)]})
        self.assertEqual(cons.ran, ["su - alumne2", self.CAT])
        self.assertFalse(any("la repito con sudo" in n for n in notes(run)))

    def test_dentro_de_otro_sistema_aunque_el_indicador_se_lea_igual(self):
        code = f'executa "docker exec -it web bash"\nexecuta "{self.CAT}"\nha_de_sortir "Reunio"'
        cons, _, _, _ = self.run_it(code, {"docker exec -it web bash": ([], "alumne@srv:~$"), self.CAT: self.DENIED,
                                           "sudo " + self.CAT: self.OK})
        self.assertEqual(cons.ran, ["docker exec -it web bash", self.CAT])

    def test_una_orden_que_va_bien_y_cuya_salida_lleva_la_frase_no_se_repite(self):
        cmd = 'grep "Permission denied" /var/log/auth.log'
        cons, _, _, _ = self.run_it(f"executa '{cmd}'", {cmd: (["Dec 25 10:00:01 srv sshd[812]: error: Permission denied "
                                                               "(publickey) for alumne"], "alumne@srv:~$"),
                                                         "sudo " + cmd: self.OK})
        self.assertEqual(cons.ran, [cmd])

    def test_restos_de_otra_orden_en_la_pantalla_no_se_repite(self):
        cons, run, _, _ = self.run_it(f'executa "{self.CAT}"', {self.CAT: self.OK})
        run.i = 0
        stale = {"found": False, "text": "cat: /srv/projecte5/notes.txt: Permission denied\nalumne@srv:~$ ls",
                 "rows": [{"text": "cat: /srv/projecte5/notes.txt: Permission denied"}]}
        self.assertEqual(run._with_sudo("ls /srv", stale), "")      # sin el renglón de la orden: no se sabe de quién es
        self.assertEqual(run._with_sudo(self.CAT, dict(stale, found=True)), "sudo " + self.CAT)      # el caso bueno sigue

    def test_en_la_pestana_codigo_los_errores_de_siempre(self):
        cmd = "ufw status"
        for said in ("ERROR: You need to be root to run this script", "mount: only root can do that"):
            cons, run, errors, reviewed = self.run_it(f'executa "{cmd}"', {cmd: ([said], "alumne@srv:~$")}, hazlo_tu=True)
            self.assertEqual(reviewed, [(cmd, [])], said)      # antes de M1, ni el revisor ni las notas lo veían
            self.assertFalse(any("sale en la terminal" in n for n in notes(run)), said)
        cons, run, errors, reviewed = self.run_it(f'executa "{self.CAT}"', {self.CAT: self.DENIED}, hazlo_tu=True)
        self.assertEqual(reviewed, [(self.CAT, ["permission denied"])])      # el que ya estaba sigue





class SudoConMensajePartidoREV2(unittest.TestCase):
    """(REV2-M1) En una consola de 80 columnas el mensaje de permisos sale partido en dos renglones («…Permission deni» +
    «ed»): se mira unido al de arriba (que llega al borde) y la orden se repite con sudo, como antes de FIX-MOTOR."""
    P = "alumne@srv:~$"

    def run_it(self, code, answers):
        cons = Larga(prompt=self.P, answers=answers)
        with ready(code, cons) as (run, go):
            run.hazlo_tu = False
            run.review_command = lambda *a, **k: None
            errors = go()
        return cons, errors

    def test_cat_con_ruta_larga(self):
        cmd = "cat /srv/projecte5/documentacio/departament/informes/notes.txt"
        cons, errors = self.run_it(f'executa "{cmd}"\nha_de_sortir "Reunio"',
                                   {cmd: ([f"cat: {cmd[4:]}: Permission denied"], self.P), "sudo " + cmd: (["Reunio"], self.P)})
        self.assertEqual(cons.ran, [cmd, "sudo " + cmd])
        self.assertEqual(errors, [])

    def test_apt_update(self):
        lock = "E: Could not open lock file /var/lib/apt/lists/lock - open (13: Permission denied)"
        cons, _ = self.run_it('executa "apt update"', {"apt update": (["Reading package lists... Done", lock,
                                                                       "E: Unable to lock directory /var/lib/apt/lists/"], self.P),
                                                       "sudo apt update": (["Done"], self.P)})
        self.assertEqual(cons.ran, ["apt update", "sudo apt update"])


# ---------------------------------------------------------------- Windows 11: el Terminal de Windows, dibujado

SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
W11_CELLS = {100: (9, 19, 15), 125: (11, 24, 18), 150: (14, 28, 23)}      # tamaño de letra: (ancho y alto de celda, letra)
W11_SCHEMES = {"oscuro": dict(bg=(12, 12, 12), fg=(204, 204, 204), cur=(255, 255, 255)),      # Campbell, el de siempre
               "azul": dict(bg=(1, 36, 86), fg=(204, 204, 204), cur=(255, 255, 255)),         # el de PowerShell antiguo
               "claro": dict(bg=(250, 250, 250), fg=(56, 58, 66), cur=(0, 0, 0))}             # One Half Light
W11_STRIP = {"oscuro": (32, 32, 32), "claro": (243, 243, 243)}
W11_PS = ["Windows PowerShell", "Copyright (C) Microsoft Corporation. Todos los derechos reservados.", "",
          "Instale la versión más reciente de PowerShell para obtener nuevas características y mejoras. https://aka.ms/PSWindows",
          ""]
W11_CMD = ["Microsoft Windows [Versión 10.0.22631.4602]", "(c) Microsoft Corporation. Todos los derechos reservados.", ""]
W11_FILL = ["Renglón %02d de la salida de una orden anterior" % k for k in range(25)]


@functools.lru_cache(maxsize=None)
def _font(path, size):
    return ImageFont.truetype(path, size)


@functools.lru_cache(maxsize=32)
def _w11_shape(w, h, radius):
    """La forma de una ventana de esquinas redondas y la de su interior (sin el borde de 1 px): máscaras suavizadas,
    dibujadas al cuádruple y bajadas."""
    def rounded(inset, r):
        m = Image.new("L", (w * 4, h * 4), 0)
        ImageDraw.Draw(m).rounded_rectangle((inset * 4, inset * 4, w * 4 - 1 - inset * 4, h * 4 - 1 - inset * 4),
                                            max(0, r) * 4, fill=255)
        return m.resize((w, h), Image.LANCZOS)
    return rounded(0, radius), rounded(1, radius - 1)


@functools.lru_cache(maxsize=32)
def _w11_shadow(size, box, radius):
    """La sombra suave de una ventana en `box` sobre una pantalla de `size`."""
    full = Image.new("L", size, 0)
    full.paste(_w11_shape(box[2] - box[0], box[3] - box[1], radius)[0], box[:2])
    return full.filter(ImageFilter.GaussianBlur(10)).point(lambda v: int(v * 0.45))


def w11_desktop(size=(1024, 768), desk="flor", icons=()):
    """El escritorio de Windows 11: la «flor» azul (o un color liso), dos iconos (y los de `icons`) y la barra de tareas
    con los iconos en el centro."""
    w, h = size
    im = Image.new("RGB", size, (10, 40, 100) if desk == "flor" else desk)
    d = ImageDraw.Draw(im)
    if desk == "flor":
        for r, col in ((int(h * .42), (0, 60, 140)), (int(h * .30), (10, 90, 190)), (int(h * .17), (60, 140, 230))):
            d.ellipse((w // 2 - r, h // 2 - r, w // 2 + r, h // 2 + r), fill=col)
    for k, name in enumerate(("Papelera de reciclaje", "Microsoft Edge") + tuple(icons)):
        d.rectangle((14, 20 + 80 * k, 46, 52 + 80 * k), fill=(90, 150, 220))
        d.text((6, 56 + 80 * k), name, font=_font(SANS, 12), fill=(255, 255, 255))
    d.rectangle((0, h - 48, w, h), fill=(28, 32, 40))
    for k in range(6):
        d.rounded_rectangle((w // 2 - 130 + 44 * k, h - 40, w // 2 - 98 + 44 * k, h - 8), 6, fill=(60 + 25 * k, 110, 200))
    d.text((w - 70, h - 40), "17:38\n30/12/2026", font=_font(SANS, 12), fill=(255, 255, 255))
    return im


def w11_window(im, box, lines, kind="ps", scheme="oscuro", strip="oscuro", cursor="bar", bar=1, bar_h=1.0, dpi=100,
               admin=False, active=True, radius=8, shadow=True):
    """Pinta sobre `im` UNA ventana del Terminal de Windows en `box` (la ventana entera; lo que sale de la pantalla se
    corta): la tira de pestañas con la pestaña activa del color del fondo y pegada a él, los botones, las esquinas
    redondas con su borde y su sombra, y los renglones, una letra por celda. El cursor va detrás del último renglón:
    «bar» (una barra de `bar` px de ancho y `bar_h` del alto de la celda), «block», «underline» u «off» (en su parpadeo)."""
    sc = W11_SCHEMES[scheme]
    cw, ch, fpx = W11_CELLS[dpi]
    k = dpi / 100
    x0, y0, x1, y1 = box
    W, H = x1 - x0, y1 - y0
    top = int(40 * k)
    lay = Image.new("RGB", (W, H), sc["bg"])
    d = ImageDraw.Draw(lay)
    d.rectangle((0, 0, W, top), fill=W11_STRIP[strip])
    tab = int(200 * k)
    d.rounded_rectangle((8, int(4 * k), 8 + tab, top + 10), 6, fill=sc["bg"])
    ink = (255, 255, 255) if sum(sc["bg"]) < 384 else (20, 20, 20)
    d.rectangle((16, int(14 * k), 16 + int(14 * k), int(28 * k)), fill=(230, 170, 0) if admin else (1, 86, 180))
    name = {"ps": "Windows PowerShell", "cmd": "C:\\Windows\\system32\\cmd.exe"}[kind]
    title = ("Administrador: " if admin else "") + name
    small = _font(SANS, int(12 * k))
    if d.textlength(title, font=small) > tab - 70 * k:
        title = title[:int((tab - 70 * k) / (6.5 * k))] + "…"
    d.text((16 + int(22 * k), int(12 * k)), title, font=small, fill=ink)
    d.text((8 + tab - int(22 * k), int(11 * k)), "x", font=small, fill=ink)
    btn = (40, 40, 40) if strip == "claro" else (230, 230, 230)
    d.text((8 + tab + int(14 * k), int(8 * k)), "+   v", font=_font(SANS, int(15 * k)), fill=btn)
    d.text((W - int(138 * k), int(9 * k)), "—       □       ✕", font=small, fill=btn)
    if not active:
        lay = Image.blend(lay, Image.new("RGB", (W, H), (128, 128, 128)), 0.12)
        d = ImageDraw.Draw(lay)
    mono, pad = _font(MONO, fpx), 8
    rows = (H - top - 2 * pad) // ch
    shown = list(lines)[-rows:]
    for r, line in enumerate(shown):
        for c, letter in enumerate(line[:(W - 2 * pad) // cw]):
            if letter != " ":
                d.text((pad + c * cw, top + pad + r * ch), letter, font=mono, fill=sc["fg"])
    cx, cy = pad + len(shown[-1]) * cw, top + pad + (len(shown) - 1) * ch
    if cursor == "bar":
        d.rectangle((cx, cy, cx + bar - 1, cy + max(1, int(ch * bar_h)) - 1), fill=sc["cur"])
    elif cursor == "block":
        d.rectangle((cx, cy, cx + cw - 1, cy + ch - 1), fill=sc["cur"])
    elif cursor == "underline":
        d.rectangle((cx, cy + ch - 3, cx + cw - 1, cy + ch - 1), fill=sc["cur"])
    if shadow:
        im.paste(Image.new("RGB", im.size, (0, 0, 0)), (0, 0), _w11_shadow(im.size, tuple(box), radius))
    outer, inner = _w11_shape(W, H, radius)
    for mask, what in ((outer, Image.new("RGB", (W, H), (110, 110, 110))), (inner, lay)):
        im.paste(what, (x0, y0), mask)
    return im


def w11_png(im):
    buf = io.BytesIO()
    im.save(buf, "PNG", compress_level=1)
    return buf.getvalue()


class W11(Consola):
    """Una máquina Windows 11 de mentira con el Terminal de Windows DIBUJADO (no una consola de texto). Win+R abre el
    cuadro «Ejecutar» y cada Intro en él abre OTRA ventana en cascada (con Ctrl+Mayús+Intro, el aviso de administrador
    delante: su «Sí» la abre como administrador); «exit» cierra la ventana o sale de la sesión ssh que haya dentro; el
    cursor es una barra que parpadea; `slow`: las primeras capturas de una ventana nueva salen vacías (arranque lento).
    Escape borra el renglón en PowerShell y cmd, y Ctrl+U dentro de una sesión ssh (allí Escape no borra nada). La
    tecla Windows abre el buscador de Inicio y Win+X su menú (`start`, `winx`: si responden). Lo que pasa queda en
    `opened` (cada ventana abierta: (lo escrito, administrador)), `closed`, `tabs` (clics en «+») y lo de `Consola`.
    `wins`: ventanas abiertas al empezar ([{"kind", "lines"}]); `hops`: orden → (salida, indicador) de las que abren
    una sesión dentro de la ventana; `icons`: iconos de más en el escritorio; `step`: cuánto baja cada ventana de la
    cascada respecto de la anterior."""
    windows = True

    def __init__(self, wins=(), slow=0, blink=True, dpi=100, scheme="oscuro", strip="oscuro", desk="flor", bar=1,
                 bar_h=1.0, cursor="bar", answers=None, hops=None, size=(1024, 768), win_size=(900, 560), run=True,
                 start=True, winx=True, ps="PS C:\\Users\\alumne>", cmd="C:\\Users\\alumne>", icons=(), step=30):
        self.w = {"lines": [], "line": "", "prompt": "", "base": ""}
        super().__init__(prompt="", answers=answers)
        self.wins, self.where, self.query, self.uac = [], "desk", "", None
        self.slow, self.blink, self.dpi, self.scheme, self.strip, self.desk = slow, blink, dpi, scheme, strip, desk
        self.bar, self.bar_h, self.cursor, self._size, self.win_size = bar, bar_h, cursor, size, win_size
        self.hops, self.ps, self.cmd, self.can = hops or {}, ps, cmd, {"run": run, "start": start, "winx": winx}
        self.ostype, self.tick, self.opened, self.closed, self.tabs = "Windows11_64", 0, [], 0, 0
        self._png, self.icons, self.step = {}, tuple(icons), step
        for win in wins:
            self._open(win.get("kind", "ps"), win.get("admin", False))
            self.w.update(age=99, lines=list(win.get("lines", [])))

    lines = property(lambda s: s.w["lines"], lambda s, v: s.w.__setitem__("lines", v))
    line = property(lambda s: s.w["line"], lambda s, v: s.w.__setitem__("line", v))
    prompt = property(lambda s: s.w["prompt"], lambda s, v: s.w.__setitem__("prompt", v))
    base = property(lambda s: s.w["base"], lambda s, v: s.w.__setitem__("base", v))
    os_kind = lambda self: "windows"  # noqa: E731
    size = lambda self: self._size  # noqa: E731

    def _open(self, query, admin):
        ps = "powershell" in query or query in ("ps", "terminal")
        base = self.ps if ps else self.cmd
        if admin:
            base = base.replace("Users\\alumne", "WINDOWS\\system32")
        self.w = {"lines": [], "line": "", "prompt": base, "base": base, "kind": "ps" if ps else "cmd", "admin": admin,
                  "banner": list(W11_PS if ps else W11_CMD), "age": 0, "stack": [], "max": False}
        self.wins.append(self.w)
        self.where = "term"
        self.opened.append((query, admin))

    def _close(self):
        self.wins.remove(self.w)
        self.closed += 1
        self.w = self.wins[-1] if self.wins else {"lines": [], "line": "", "prompt": "", "base": ""}
        self.where = "term" if self.wins else "desk"

    def _box(self, k):
        W, H = self._size
        if self.wins[k]["max"]:
            return 0, 0, W, H - 48
        x, y = 26 + self.step * k, 20 + self.step * k
        return x, y, x + self.win_size[0], y + self.win_size[1]

    def _rows(self, w):
        p = w["prompt"]
        last = p + (" " if p and w["kind"] == "ps" and p.endswith(">") or w["stack"] else "") + w["line"] if p else w["line"]
        return w["banner"] + w["lines"] + [last]

    def screenshot(self):
        if self._late > 0:
            self._late -= 1
            return self._old
        self.tick += 1
        blink = self.blink and self.tick % 2 == 0
        if self.wins and self.wins[-1]["age"] <= self.slow + 1:
            self.wins[-1]["age"] += 1
        state = [self.where, self.query, bool(self.uac)]
        for k, w in enumerate(self.wins):
            front = k == len(self.wins) - 1
            if w["age"] <= self.slow:
                rows, cur = [""], "off"                      # arranque lento: la ventana sale vacía
            elif w["age"] <= self.slow + 1:
                rows, cur = w["banner"][:2] or [""], "off"
            else:
                rows, cur = self._rows(w), self.cursor if front and not blink else "off"
            state.append((tuple(rows), cur, w["kind"], w["admin"], front, self._box(k)))
        key = repr(state)
        if key not in self._png:
            self._png[key] = self._draw(state)
            while len(self._png) > 40:
                self._png.pop(next(iter(self._png)))
        return self._png[key]

    def _draw(self, state):
        im = w11_desktop(self._size, self.desk, self.icons)
        for rows, cur, kind, admin, front, box in state[3:]:
            full = box[1] == 0 and box[0] == 0
            w11_window(im, box, rows, kind=kind, scheme=self.scheme, strip=self.strip, cursor=cur, bar=self.bar,
                       bar_h=self.bar_h, dpi=self.dpi, admin=admin, active=front, radius=0 if full else 8, shadow=not full)
        d, W, H = ImageDraw.Draw(im), *self._size
        if self.where == "run":
            y = H - 48 - 200
            d.rounded_rectangle((4, y, 400, y + 192), 8, fill=(243, 243, 243), outline=(150, 150, 150))
            d.text((16, y + 10), "Ejecutar", font=_font(SANS, 13), fill=(0, 0, 0))
            d.text((16, y + 44), "Escriba el nombre de un programa, carpeta,\ndocumento o recurso de Internet y\nWindows "
                   "lo abrirá por usted.", font=_font(SANS, 12), fill=(0, 0, 0))
            d.text((16, y + 112), "Abrir:", font=_font(SANS, 12), fill=(0, 0, 0))
            d.rectangle((70, y + 106, 380, y + 130), fill=(255, 255, 255), outline=(120, 120, 120))
            d.text((74, y + 110), self.query, font=_font(SANS, 12), fill=(0, 0, 0))
        elif self.where == "start":
            d.rounded_rectangle((W // 2 - 300, 120, W // 2 + 300, H - 60), 10, fill=(238, 240, 245))
            d.rectangle((W // 2 - 280, 140, W // 2 + 280, 176), fill=(255, 255, 255), outline=(160, 160, 160))
            d.text((W // 2 - 270, 150), self.query or "Escribe aquí para buscar", font=_font(SANS, 14), fill=(60, 60, 60))
            for n, (name, _q) in enumerate(self._found()):
                d.text((W // 2 - 260, 220 + 40 * n), name, font=_font(SANS, 15), fill=(0, 0, 0))
        elif self.where == "winx":
            d.rectangle((0, H - 48 - 330, 260, H - 48), fill=(243, 243, 243), outline=(150, 150, 150))
            for n, (name, _q, _a) in enumerate(self._menu()):
                d.text((14, H - 48 - 320 + 30 * n), name, font=_font(SANS, 13), fill=(0, 0, 0))
        if self.uac:
            ov = Image.new("RGBA", im.size, (0, 0, 0, 150))
            im = Image.alpha_composite(im.convert("RGBA"), ov).convert("RGB")
            d = ImageDraw.Draw(im)
            d.rectangle((W // 2 - 230, H // 2 - 150, W // 2 + 230, H // 2 + 150), fill=(243, 243, 243))
            d.text((W // 2 - 210, H // 2 - 130), "Control de cuentas de usuario", font=_font(SANS, 14), fill=(0, 0, 0))
            d.text((W // 2 - 210, H // 2 - 90), "¿Quieres permitir que esta aplicación haga\ncambios en el dispositivo?",
                   font=_font(SANS, 14), fill=(0, 0, 0))
            d.text((W // 2 - 210, H // 2 - 30), "Windows PowerShell", font=_font(SANS, 14), fill=(0, 0, 0))
            d.text((W // 2 - 210, H // 2 - 10), "Editor comprobado: Microsoft Windows", font=_font(SANS, 12), fill=(0, 0, 0))
            d.rectangle((W // 2 - 210, H // 2 + 80, W // 2 - 20, H // 2 + 120), fill=(0, 100, 200))
            d.text((W // 2 - 130, H // 2 + 92), "Sí", font=_font(SANS, 14), fill=(255, 255, 255))
            d.rectangle((W // 2 + 20, H // 2 + 80, W // 2 + 210, H // 2 + 120), fill=(200, 200, 200))
            d.text((W // 2 + 100, H // 2 + 92), "No", font=_font(SANS, 14), fill=(0, 0, 0))
        return w11_png(im)

    def _found(self):
        """Los resultados del buscador de Inicio para lo escrito: [(rótulo, lo que abre)]."""
        q = self.query.lower()
        apps = [("Windows PowerShell", "powershell"), ("Símbolo del sistema", "cmd"), ("Terminal", "terminal")]
        return [a for a in apps if q and (q in a[0].lower() or q == a[1])]

    def _menu(self):
        """Las entradas del menú de Win+X que abren una terminal: [(rótulo, lo que abre, administrador)]."""
        return [("Aplicaciones instaladas", "", False), ("Configuración", "", False), ("Terminal", "terminal", False),
                ("Terminal (Administrador)", "terminal", True), ("Administrador de tareas", "", False)]

    def _sent(self, *what):
        super()._sent(*what)
        self.last_input = time.time()      # (como una máquina de verdad: el aviso de administrador lo provoca el guion)

    def _launch(self, query, admin):
        if admin:
            self.uac, self.where = (query, True), "desk"
        else:
            self._open(query, False)

    def type(self, text, slow=False):
        if self.where in ("run", "start"):
            self._sent("type", text)
            self.query += text
            return []
        if self.where != "term" or self.uac or not self.wins:
            self._sent("type", text)
            return []
        return super().type(text, slow)

    def enter(self, admin=False):
        if self.where == "run" or (self.where == "start" and self._found()):
            self._sent("enter")
            q = self.query if self.where == "run" else self._found()[0][1]
            self._launch(q, admin)
            return
        if self.where != "term" or self.uac or not self.wins:
            self._sent("enter")
            return
        cmd = self.line.strip()
        if cmd.lower() == "exit":
            self._sent("enter")
            self.ran.append(cmd)
            if self.w["stack"]:
                self.lines.append(self._rows(self.w)[-1])
                self.line = ""
                self.prompt, self.base = self.w["stack"].pop()
            else:
                self._close()
            return
        if cmd in self.hops:                              # ssh: otra sesión dentro de la misma ventana
            self._sent("enter")
            self.ran.append(cmd)
            out, inner = self.hops[cmd]
            self.lines.append(self._rows(self.w)[-1])
            self.lines += out
            self.w["stack"].append((self.prompt, self.base))
            self.line, self.prompt, self.base = "", inner, inner
            return
        if cmd.lower() in ("cls", "clear") and not self.stages:
            self._sent("enter")
            self.ran.append(cmd)
            self.line, self.w["lines"], self.w["banner"] = "", [], []
            return
        shown, before = self._rows(self.w)[-1], len(self.lines)
        super().enter()
        if len(self.lines) > before:
            self.lines[before] = shown                    # (el renglón de la orden, tal como se veía)

    def key(self, combo):
        k = combo.lower()
        if k in ("win+r", "win+x", "win", "win+up", "ctrl+shift+return") or self.where != "term" or self.uac:
            self._sent("key", k)
            self.keys.append(k)
            if k == "win+r" and self.can["run"]:
                self.where, self.query = "run", ""
            elif k == "win" and self.can["start"] and not self.uac:
                self.where, self.query = ("start", "") if self.where != "start" else ("term" if self.wins else "desk", "")
            elif k == "win+x" and self.can["winx"] and not self.uac:
                self.where = "winx"
            elif k == "win+up" and self.wins and self.where == "term":
                self.w["max"] = True
            elif k == "ctrl+shift+return" and self.where in ("run", "start"):
                self.keys.pop()
                self.log.pop()
                return self.enter(admin=True)
            elif k == "escape" and self.where in ("run", "start", "winx"):
                self.where = "term" if self.wins else "desk"
            elif self.where == "winx" and k in ("i", "a"):
                self.where = "term" if self.wins else "desk"
                self._launch("terminal", k == "a")
            return
        if self.w["stack"] and k == "escape":             # dentro de la sesión ssh (bash) Escape no borra el renglón
            self._sent("key", k)
            self.keys.append(k)
            return
        if not self.w["stack"] and k == "ctrl+u":          # y en PowerShell y cmd, Ctrl+U no lo borra
            self._sent("key", k)
            self.keys.append(k)
            return
        return super().key(combo)

    def click(self, x, y, button=1, double=False):
        self._sent("click", x, y)
        self.clicks.append((x, y))
        W, H = self._size
        if self.uac:
            if W // 2 - 210 <= x <= W // 2 - 20 and H // 2 + 80 <= y <= H // 2 + 120:
                q, _a = self.uac
                self.uac = None
                self._open(q, True)
            return
        if self.where == "winx":
            for n, (name, q, admin) in enumerate(self._menu()):
                if q and 0 <= x <= 260 and abs(y - (H - 48 - 320 + 30 * n + 8)) <= 12:
                    self.where = "term" if self.wins else "desk"
                    return self._launch(q, admin)
            return
        for k in range(len(self.wins) - 1, -1, -1):        # la ventana de más arriba que hay en ese punto pasa delante
            x0, y0, x1, y1 = self._box(k)
            if x0 <= x < x1 and y0 <= y < y1:
                win = self.wins[k]
                strip = y - y0 < int(40 * self.dpi / 100)
                tab = int(200 * self.dpi / 100)
                if strip and x0 + 8 + tab <= x <= x0 + 8 + tab + int(40 * self.dpi / 100):
                    self.tabs += 1                          # el «+»: otra pestaña (no debe pasar nunca)
                    return
                if strip and x0 + 8 + tab - int(26 * self.dpi / 100) <= x <= x0 + 8 + tab:
                    self.w = win                            # la «x» de la pestaña: la cierra (no debe pasar nunca)
                    return self._close()
                self.wins.remove(win)
                self.wins.append(win)
                self.w, self.where = win, "term"
                return
        self.focus = True


W11_P = "PS C:\\Users\\alumne>"
W11_ANS = {"hostname": (["PC-W11"], W11_P), "whoami": (["pc-w11\\alumne"], W11_P),
           "ipconfig": (["", "Configuración IP de Windows", "", "   Dirección IPv4. . . : 192.168.56.20"], W11_P)}


def w11_go(cons, code):
    """Pasa el guion `code` en la máquina Windows 11 de mentira `cons`: (run, errores)."""
    with ready(code, cons) as (run, go):
        run.vm_os["vm"] = "windows"
        return run, go()


def w11_front_has(cons, text):
    """¿En la ventana de delante hay un renglón que acaba en `text`?"""
    return any(r.rstrip().endswith(text) for r in cons.w["lines"])


class Windows11Terminal(unittest.TestCase):
    """El Terminal de Windows 11 dibujado (no una consola de texto), de punta a punta: abrir o usar la ventana, teclear y
    comprobar las órdenes, `exit`, ssh dentro, administrador con su aviso, varias ventanas en cascada y los tamaños,
    temas y cursores de verdad. Lo que nunca puede pasar: abrir una ventana encima de otra que ya se abrió, hacer clic
    en el «+» o en la «x» de la pestaña, o teclear las órdenes fuera de la sesión ssh."""

    def ok(self, run, errs, cons):
        self.assertEqual([str(e) for e in errs], [])
        self.assertEqual((cons.tabs, [k for k in cons.keys if k in ("alt+f4", "ctrl+w")]), (0, []))

    def test_a_powershell_abierta_tres_ordenes_y_exit(self):
        cons = W11(wins=[{"kind": "ps"}], answers=W11_ANS)
        run, errs = w11_go(cons, 'terminal "powershell"\nexecuta "hostname"\nexecuta "ipconfig"\nexecuta "whoami"\n'
                                 'executa "exit"')
        self.ok(run, errs, cons)
        self.assertEqual(cons.ran, ["hostname", "ipconfig", "whoami", "exit"])
        self.assertEqual((len(cons.opened), cons.closed, [k for k in cons.keys if k.startswith("win")]), (1, 1, []))

    def test_b_nada_abierto_win_r_y_una_sola_ventana(self):
        for slow in (0, 12, 40):
            with self.subTest(lento=slow):
                cons = W11(slow=slow, answers=W11_ANS)
                run, errs = w11_go(cons, 'terminal "powershell"\nexecuta "hostname"')
                self.ok(run, errs, cons)
                self.assertEqual((cons.opened, cons.keys.count("win+r"), cons.ran), ([("powershell", False)], 1, ["hostname"]))

    def test_b_arranque_lentisimo_no_abre_otra(self):
        """La ventana sale vacía más de lo que se espera (tope de 90 s): el paso falla diciendo lo que ve, y el siguiente
        intento usa la MISMA ventana cuando por fin enseña su indicador."""
        cons = W11(slow=120, answers=W11_ANS)
        run, errs = w11_go(cons, 'terminal "powershell"\nexecuta "hostname"')
        self.assertEqual(len(errs), 1)
        self.assertIn("aún parecía estar abriéndose", str(errs[0]))
        self.assertEqual(core.motivo_de(errs[0]), "sin_terminal")
        self.assertEqual((cons.opened, cons.ran), ([("powershell", False)], ["hostname"]))

    def test_c_exit_cierra_y_la_siguiente_abre_otra_y_exit_sin_nada_esta_hecho(self):
        cons = W11(wins=[{"kind": "ps"}], answers=W11_ANS)
        run, errs = w11_go(cons, 'terminal "powershell"\nexecuta "hostname"\nexecuta "exit"\nexecuta "hostname"\n'
                                 'executa "exit"\nexecuta "exit"')
        self.ok(run, errs, cons)
        self.assertEqual(cons.ran, ["hostname", "exit", "hostname", "exit"])
        self.assertEqual((len(cons.opened), cons.closed, cons.wins), (2, 2, []))      # el último exit no abre ninguna
        self.assertTrue(any("ya está hecho" in n for n in notes(run)), notes(run))

    def test_d_ssh_dentro_de_powershell(self):
        ssh = {"ssh alumne@192.168.56.10": (["alumne@192.168.56.10's password: ", "Welcome to Ubuntu 24.04.1 LTS", ""],
                                            "alumne@srv01:~$")}
        ans = dict(W11_ANS, **{"uname -n": (["srv01"], "alumne@srv01:~$"),
                               "ip -br a": (["lo UNKNOWN 127.0.0.1/8", "enp0s3 UP 192.168.56.10/24"], "alumne@srv01:~$")})
        code = ('terminal "powershell"\nexecuta "hostname"\nexecuta "ssh alumne@192.168.56.10"\nexecuta "uname -n"\n'
                'executa "ip -br a"\nexecuta "exit"\nexecuta "hostname"')
        for fill in (0, 25):      # pocos renglones (la cabecera recién abierta) y muchos
            with self.subTest(renglones=fill):
                cons = W11(wins=[{"kind": "ps", "lines": W11_FILL[:fill]}], answers=ans, hops=ssh)
                run, errs = w11_go(cons, code)
                self.ok(run, errs, cons)
                self.assertEqual(cons.ran, ["hostname", "ssh alumne@192.168.56.10", "uname -n", "ip -br a", "exit", "hostname"])
                self.assertEqual((len(cons.opened), cons.w["stack"], cons.prompt), (1, [], W11_P))
                self.assertTrue(w11_front_has(cons, "alumne@srv01:~$ uname -n"))      # dentro de la sesión
                inside = [d for d in cons.log if d[-1] == "alumne@srv01:~$" and d[:2] == ("key", "escape")]
                self.assertEqual(inside, [])      # dentro de bash, Escape no borra el renglón: Ctrl+U

    def test_e_administrador_con_el_aviso_delante(self):
        for scheme in ("oscuro", "claro"):      # (claro: la tira de las pestañas es del color del fondo)
            with self.subTest(tema=scheme):
                cons = W11(scheme=scheme, strip=scheme,
                           answers={"whoami": (["pc-w11\\alumne"], "PS C:\\WINDOWS\\system32>")})
                run, errs = w11_go(cons, 'terminal "powershell admin"\nexecuta "whoami"\nexecuta "exit"')
                self.ok(run, errs, cons)
                self.assertEqual((cons.opened, cons.ran, cons.closed), ([("powershell", True)], ["whoami", "exit"], 1))
                self.assertTrue(any("aviso de administrador" in n for n in notes(run)))

    def test_e_un_usuario_que_se_llama_administrador_no_es_tener_permisos(self):
        """Tras un «cls», el indicador «PS C:\\Users\\Administrador>» de una PowerShell SIN permisos queda arriba del todo
        y se tomaba por el rótulo «Administrador:» de la ventana: el guion seguía sin permisos y sin avisar."""
        ps = "PS C:\\Users\\Administrador>"
        for scheme in ("oscuro", "claro"):
            with self.subTest(tema=scheme):
                cons = W11(wins=[{"kind": "ps"}], ps=ps, scheme=scheme, strip=scheme,
                           answers={"whoami": (["pc-w11\\administrador"], ps)})
                cons.w["banner"] = []
                run, errs = w11_go(cons, 'terminal "powershell admin"\nexecuta "whoami"')
                self.ok(run, errs, cons)
                self.assertEqual((cons.opened, cons.ran), ([("ps", False), ("powershell", True)], ["whoami"]))
        # y una cmd de administrador con el tema claro (el rótulo, dentro del rectángulo, lleva su ruta) sí lo es
        cons = W11(wins=[{"kind": "cmd", "admin": True}], scheme="claro", strip="claro",
                   answers={"whoami": (["pc-w11\\alumne"], "C:\\WINDOWS\\system32>")})
        run, errs = w11_go(cons, 'terminal "cmd admin"\nexecuta "whoami"')
        self.ok(run, errs, cons)
        self.assertEqual((cons.opened, cons.ran), ([("cmd", True)], ["whoami"]))

    def test_f_el_incidente_un_reconocimiento_fallido_no_apila_ventanas(self):
        """Visto de verdad: sin reconocer la ventana nueva, cada intento pulsaba Win+R otra vez (4 ventanas) y el aviso
        no decía nada de lo que se veía."""
        cons = W11(answers=W11_ANS)
        with mock.patch.object(term, "area", lambda *a, **k: None):
            run, errs = w11_go(cons, 'terminal "powershell"\nexecuta "hostname"')
        self.assertEqual((cons.opened, cons.keys.count("win+r")), ([("powershell", False)], 1))
        self.assertTrue(errs)
        self.assertIn("ha aparecido una ventana nueva, pero no la reconozco", str(errs[0]))
        self.assertIn("No abro otra encima", str(errs[-1]))
        self.assertEqual({core.motivo_de(e) for e in errs}, {"sin_terminal"})
        self.assertTrue(core.detalle_de(errs[0]).get("ventana_nueva"))

    def test_g_cmd_con_espacios_barras_y_redirecciones(self):
        c = "C:\\Users\\alumne>"
        ans = {"ipconfig": (["Configuración IP de Windows", "", "   Dirección IPv4. . . : 192.168.56.20"], c),
               "ping 192.168.56.10 -n 2": (["", "Haciendo ping a 192.168.56.10 con 32 bytes de datos:",
                                            "Respuesta desde 192.168.56.10: bytes=32 tiempo<1m TTL=64"], c),
               "dir C:\\Users": (["Directorio de C:\\Users", "", "30/12/2026  17:38    <DIR>          alumne"], c),
               "type nul > a.txt": ([], c), "echo hola mundo > C:\\Users\\alumne\\saludo.txt": ([], c)}
        cmds = ["ipconfig", "ping 192.168.56.10 -n 2", "dir C:\\Users", "type nul > a.txt",
                "echo hola mundo > C:\\Users\\alumne\\saludo.txt", "exit"]
        cons = W11(wins=[{"kind": "cmd"}], answers=ans)
        run, errs = w11_go(cons, 'terminal "cmd"\n' + "\n".join('executa "%s"' % k.replace("\\", "\\\\") for k in cmds))
        self.ok(run, errs, cons)
        self.assertEqual((cons.ran, len(cons.opened)), (cmds, 1))

    def test_h_ventanas_en_cascada_usa_la_de_delante(self):
        for n in (2, 3):
            with self.subTest(ventanas=n):
                cons = W11(wins=[{"kind": "ps", "lines": W11_FILL[:3 * k]} for k in range(n)], answers=W11_ANS)
                back = cons.wins[:-1]
                run, errs = w11_go(cons, 'terminal "powershell"\nexecuta "hostname"\nexecuta "exit"\nexecuta "hostname"')
                self.ok(run, errs, cons)
                self.assertEqual((len(cons.opened), cons.closed, len(cons.wins)), (n, 1, n - 1))
                self.assertTrue(w11_front_has(cons, "hostname"))      # la segunda, en la que ha quedado delante
                self.assertTrue(all(not any(r.endswith("hostname") for r in w["lines"]) for w in back[:-1]))

    def test_h_tras_exit_la_de_detras_es_otra_ventana(self):
        """`exit` cierra la PowerShell de delante y asoma una cmd que estaba detrás, en cascada (30 px más arriba): no es
        «volver a la sesión de antes». Se mira de qué tipo es, y como el guion pide una PowerShell, se abre una y la orden
        siguiente va en ella, no en la cmd."""
        c = "C:\\Users\\alumne>"
        cons = W11(wins=[{"kind": "cmd"}, {"kind": "ps"}], answers=dict(W11_ANS, hostname=(["PC-W11"], c)))
        cmd = cons.wins[0]
        run, errs = w11_go(cons, 'terminal "powershell"\nexecuta "exit"\nexecuta "hostname"')
        self.ok(run, errs, cons)
        self.assertEqual((cons.ran, cons.opened[-1], cons.closed), (["exit", "hostname"], ("powershell", False), 1))
        self.assertFalse(any(r.endswith("hostname") for r in cmd["lines"]))
        self.assertTrue(w11_front_has(cons, "hostname"))

    def test_i_tamanos_temas_fondos_y_cursores(self):
        for kw in ({"dpi": 125}, {"dpi": 150}, {"scheme": "claro", "strip": "claro"}, {"scheme": "azul"},
                   {"desk": (0, 0, 0)}, {"desk": (0, 99, 177)}, {"blink": False}, {"cursor": "off"}, {"bar": 2},
                   {"bar_h": 0.78}):
            with self.subTest(**{k: str(v) for k, v in kw.items()}):
                cons = W11(wins=[{"kind": "ps"}], answers=W11_ANS, **kw)
                run, errs = w11_go(cons, 'terminal "powershell"\nexecuta "hostname"\nexecuta "ipconfig"')
                self.ok(run, errs, cons)
                self.assertEqual((cons.ran, len(cons.opened)), (["hostname", "ipconfig"], 1))

    def test_i_ordenes_que_acaban_en_d_con_el_cursor_apagado(self):
        """Con el cursor apagado en su parpadeo, el palo de la «d» final parecía la raya del cursor: «pwd» se leía «pwc» y
        la orden, bien tecleada, no se ejecutaba («No consigo escribir bien…»)."""
        ans = {k: (["x"], W11_P) for k in ("pwd", "id", "cd")}
        for kw in ({"cursor": "off"}, {"cursor": "off", "dpi": 125}, {"blink": True}):
            with self.subTest(**{k: str(v) for k, v in kw.items()}):
                cons = W11(wins=[{"kind": "ps"}], answers=ans, **kw)
                run, errs = w11_go(cons, 'terminal "powershell"\nexecuta "pwd"\nexecuta "id"\nexecuta "cd"')
                self.ok(run, errs, cons)
                self.assertEqual(cons.ran, ["pwd", "id", "cd"])


class Windows11PlanB(unittest.TestCase):
    """Abrir la terminal en Windows 11 cuando Win+R no sirve, y ventanas que no se ven bien a la primera."""

    def test_sin_win_r_abre_desde_el_buscador_de_inicio(self):
        for mode, got in (("powershell", "powershell"), ("cmd", "cmd")):
            with self.subTest(mode=mode):
                cons = W11(run=False, answers=W11_ANS)
                run, errs = w11_go(cons, f'terminal "{mode}"\nexecuta "hostname"')
                self.assertEqual([str(e) for e in errs], [])
                self.assertEqual((cons.opened, cons.ran), ([(got, False)], ["hostname"]))
                self.assertNotIn("win+x", cons.keys)

    def test_sin_win_r_ni_inicio_abre_desde_el_menu_de_win_x(self):
        for mode, admin in (("powershell", False), ("powershell admin", True)):
            with self.subTest(mode=mode):
                cons = W11(run=False, start=False, answers=dict(W11_ANS, hostname=(["PC-W11"], "PS C:\\WINDOWS\\system32>")))
                run, errs = w11_go(cons, f'terminal "{mode}"\nexecuta "hostname"')
                self.assertEqual([str(e) for e in errs], [])
                self.assertEqual((cons.opened, cons.ran), ([("terminal", admin)], ["hostname"]))

    def test_sin_ninguna_via_escape_y_fuera_sin_teclear(self):
        """Ni Win+R, ni Inicio, ni Win+X (o se pide una cmd, que Win+X no abre): nada abierto, cada menú cerrado con
        Escape, nada tecleado y un aviso que dice lo que se ve, con su motivo."""
        for kw, mode in (({"run": False, "start": False, "winx": False}, "powershell"),
                         ({"run": False, "start": False}, "cmd")):
            with self.subTest(mode=mode):
                cons = W11(answers=W11_ANS, **kw)
                run, errs = w11_go(cons, f'terminal "{mode}"\nexecuta "hostname"')
                self.assertTrue(errs)
                self.assertEqual((cons.opened, cons.where, [d for d in cons.log if d[0] == "type"]), ([], "desk", []))
                self.assertIn("no veo ninguna ventana que parezca una terminal", str(errs[0]))
                self.assertEqual(core.motivo_de(errs[0]), "sin_terminal")

    def test_lanzada_con_win_r_no_se_prueba_otra_via(self):
        """El cuadro «Ejecutar» se ha cerrado con el Intro: la terminal está lanzada aunque no se vea (una máquina muy
        lenta, o una ventana que no se reconoce sobre un escritorio oscuro). Probar el buscador de Inicio y el menú de
        Win+X encima abría hasta tres ventanas por intento: como mucho una por intento, y sin las otras vías."""
        class Late(W11):      # la ventana tarda 65 capturas en dibujarse, sin que cambie nada en la pantalla
            def _open(self, q, a):
                super()._open(q, a)
                self.born = self.tick

            def screenshot(self):
                if getattr(self, "born", None) is not None and self.tick - self.born < 65 and self.wins:
                    real, self.wins = self.wins, []
                    try:
                        self.tick += 1
                        return super().screenshot()
                    finally:
                        self.wins = real
                return super().screenshot()
        cons = Late(answers=W11_ANS)
        run, errs = w11_go(cons, 'terminal "powershell"\nexecuta "hostname"')
        self.assertEqual((len(cons.opened), "win" in cons.keys, "win+x" in cons.keys), (cons.keys.count("win+r"), False, False))
        cons = Late(run=False, answers=W11_ANS)      # (y lanzada desde el buscador de Inicio, tampoco el menú de Win+X)
        run, errs = w11_go(cons, 'terminal "powershell"\nexecuta "hostname"')
        self.assertEqual((len(cons.opened), "win+x" in cons.keys), (cons.keys.count("win"), False))
        for desk in ((0, 0, 0), (20, 24, 40)):
            with self.subTest(escritorio=desk):
                cons = W11(answers=W11_ANS, desk=desk)
                with mock.patch.object(term, "area", lambda *a, **k: None):
                    run, errs = w11_go(cons, 'terminal "powershell"\nexecuta "hostname"')
                self.assertEqual((cons.opened, cons.keys), ([("powershell", False)], ["win+r"]))
                self.assertIn("No abro otra encima", str(errs[-1]))

    def test_las_otras_vias_no_toman_lo_que_ya_estaba_en_la_pantalla(self):
        """Un icono «Windows PowerShell» en el escritorio NO es un resultado del buscador de Inicio (que aún no ha sacado
        nada) ni una entrada del menú de Win+X (que no se ha abierto): ni Intro en el buscador (en Windows, una búsqueda
        en internet) ni clic en el icono."""
        class Slow(W11):
            def _found(self):
                return []      # el buscador aún no ha sacado ningún resultado
        cons = Slow(run=False, winx=False, icons=("Windows PowerShell",), answers=W11_ANS)
        run, errs = w11_go(cons, 'terminal "powershell"\nexecuta "hostname"')
        self.assertTrue(errs)
        self.assertEqual((cons.opened, cons.clicks), ([], []))
        self.assertEqual([d for d in cons.log if d[0] == "enter"] + [k for k in cons.keys if k == "ctrl+shift+return"], [])

    def test_sin_decir_cual_win_x_no_abre_una_powershell(self):
        """`terminal` sin decir cuál (o un `executa` sin `terminal`) abre una cmd con Win+R; el «Terminal» del menú de
        Win+X abre una PowerShell, que no es lo mismo: esa vía no se usa."""
        cons = W11(run=False, start=False, answers=W11_ANS)
        run, errs = w11_go(cons, 'executa "hostname"')
        self.assertTrue(errs)
        self.assertEqual((cons.opened, "win+x" in cons.keys), ([], False))

    def test_ventana_que_no_cabe_se_maximiza_una_vez(self):
        """La ventana llega más abajo que la pantalla y su indicador queda escondido: un clic en su barra (ni en el «+»
        ni en la «x» de la pestaña), Windows+Flecha arriba UNA vez y se usa, sin abrir otra. También con el tema claro:
        maximizada, su rectángulo empieza en la esquina de la pantalla y se tomaba por el escritorio (y se abría otra)."""
        for theme in ("oscuro", "claro"):
            with self.subTest(tema=theme):
                cons = W11(wins=[{"kind": "ps", "lines": (W11_FILL * 2)[:40]}], win_size=(900, 820), answers=W11_ANS,
                           scheme=theme, strip=theme)
                run, errs = w11_go(cons, 'terminal "powershell"\nexecuta "hostname"')
                self.assertEqual([str(e) for e in errs], [])
                self.assertEqual((len(cons.opened), cons.keys.count("win+up"), cons.tabs, cons.closed), (1, 1, 0, 0))
                self.assertEqual(cons.ran, ["hostname"])

    def test_ya_maximizada_no_se_vuelve_a_maximizar(self):
        """Maximizada y con la letra al 150 %, su rectángulo empieza más abajo (la barra de las pestañas es más alta): no
        es una ventana que no cabe, y Windows+Flecha arriba no hace falta."""
        cons = W11(wins=[{"kind": "ps"}], dpi=150, answers=W11_ANS)
        cons.wins[0]["max"] = True
        with ready('terminal "powershell"', cons) as (run, go):
            run.vm_os["vm"] = "windows"
            self.assertEqual([str(e) for e in go()], [])
            box = term.area(cons.screenshot(), None, "windows")
            self.assertGreater(box[1], 60)
            self.assertFalse(run._fit(box))
        self.assertNotIn("win+up", cons.keys)

    def test_tema_claro_ya_maximizada_se_usa(self):
        """PowerShell con el tema claro, ya maximizada: es la terminal (no el escritorio) y se usa, sin abrir otra."""
        for dpi in (100, 150):
            with self.subTest(dpi=dpi):
                cons = W11(wins=[{"kind": "ps"}], scheme="claro", strip="claro", dpi=dpi, answers=W11_ANS)
                cons.wins[0]["max"] = True
                self.assertIsNotNone(term.area(cons.screenshot(), None, "windows"))
                run, errs = w11_go(cons, 'terminal "powershell"\nexecuta "hostname"\nexecuta "ipconfig"')
                self.assertEqual([str(e) for e in errs], [])
                self.assertEqual((cons.opened, cons.ran), ([("ps", False)], ["hostname", "ipconfig"]))

    def test_puntos_de_clic_seguros_en_la_barra(self):
        for dpi in (100, 125, 150):
            for size in ((900, 560), (420, 240)):
                cons = W11(wins=[{"kind": "ps"}, {"kind": "ps"}], dpi=dpi, win_size=size)
                box = term.area(cons.screenshot(), None, "windows")
                cons.click(*steps_term.TermSteps._safe_spot(box))
                self.assertEqual((cons.tabs, cons.closed, len(cons.wins)), (0, 0, 2), (dpi, size))

    def test_el_escritorio_no_es_una_terminal(self):
        """El escritorio liso con las etiquetas de sus iconos parecía un fondo con renglones: «veo una ventana de
        311×720 cuyo último renglón es «Microsoft Edge»» (y un `exit` sin terminal abría una para cerrarla)."""
        for desk in ("flor", (0, 0, 0), (0, 99, 177)):
            self.assertIsNone(term.area(W11(desk=desk).screenshot(), None, "windows"), desk)

    def test_con_la_rejilla_supuesta_no_aprende_el_abecedario(self):
        """PowerShell recién abierta (la cabecera con renglones en blanco): el alto de la celda es supuesto y con él no
        se aprende nada (lo aprendido con la rejilla mal puesta no valdría); se vuelve a probar en otro paso."""
        cons = W11(wins=[{"kind": "ps"}], answers=W11_ANS)
        with ready('terminal "powershell"', cons) as (run, go):
            run.vm_os["vm"] = "windows"
            self.assertEqual([str(e) for e in go()], [])
            ts = run.ts()
            self.assertIsNone(ts.get("abc_at"))
            self.assertEqual(ts.get("abc_try"), (ts["box"], 0))
        self.assertEqual([d for d in cons.log if d[0] == "type"], [])


# ---------------------------------------------------------------- (unión) motivos, lo ya tecleado y las preguntas sin contestar

def srv(answers=None, **kw):
    """Una consola de mentira de un servidor de la práctica, con el indicador de root."""
    return Consola(prompt="root@srv01:~#", answers=answers or {}, name="Srv", **kw)


def practica(cons, code, onfail="auto", setup=None):
    """La práctica ENTERA delante de la consola (`_main`: la escalera de rescate, el desatasco, dejar para el final y la
    segunda vuelta), con la consola como máquina «Srv». `setup(run)` cambia lo que haga falta antes de empezar."""
    with loop('vm s "Srv" "linux"\ntitol "1" "Uno"\n' + code, {"Srv": cons}, answers=("Alumne Prova",), onfail=onfail) as run:
        if setup:
            setup(run)
        run._main()
    return run


def typed(cons, text):
    """Cuántas veces se ha tecleado `text` en la consola."""
    return sum(1 for d in cons.log if d[0] == "type" and d[1] == text)


def en_negro_tras(cons, run, text):
    """Justo después del Intro de `text` (lo último tecleado), la espera a la pantalla falla como en el Asistente con la
    pantalla en negro (`core.Stuck`, motivo «negra»): lo de después del tecleo no sale."""
    real = run.after_input

    def after_input(*a, **k):
        last = [d for d in cons.log if d[0] == "type"][-1:]
        if last and last[0][1] == text and cons.log[-1][0] == "enter":
            raise core.con_motivo(core.Stuck("La pantalla de la máquina sigue en negro."), "negra")
        return real(*a, **k)
    run.after_input = after_input


class MotivoDeCadaFallo(unittest.TestCase):
    """Tarea 1: cada fallo de la terminal trae su motivo apuntado y el desatasco lo lee tal cual, sin mirar la frase."""

    def test_todos_los_fallos_del_archivo_llevan_un_motivo_de_la_lista(self):
        import ast
        import inspect
        src = inspect.getsource(steps_term)
        tree = ast.parse(src)
        wrapped, bad = set(), []
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "_tecleado":
                wrapped |= {id(n) for n in ast.walk(node)}      # (re-apunta el motivo de un fallo que ya lo traía)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or id(node) in wrapped:
                continue
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            line = ast.get_source_segment(src, node)[:70]
            if name == "fail_step":
                mot = next((k.value for k in node.keywords if k.arg == "motivo"), None)
                if not (isinstance(mot, ast.Constant) and mot.value in core.MOTIVOS):
                    bad.append(line)
            elif name == "con_motivo":
                mot = node.args[1] if len(node.args) > 1 else None
                ok = isinstance(mot, ast.Constant) and mot.value in core.MOTIVOS
                again = ast.unparse(mot) == "core.motivo_de(e)" if mot is not None else False
                if not (ok or again):
                    bad.append(line)
            elif name in ("NoRetry", "VMError", "Stuck"):      # (un error suelto, sin su motivo)
                bad.append(line)
        for node in ast.walk(tree):      # los que van dentro de un con_motivo no cuentan como sueltos
            if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "con_motivo" and node.args:
                inner = ast.get_source_segment(src, node.args[0])[:70]
                if inner in bad:
                    bad.remove(inner)
        self.assertEqual(bad, [])

    def check(self, code, cons, want, setup=None):
        with ready(code, cons) as (run, go):
            if setup:
                setup(run)
            errors = go()
            self.assertTrue(errors, code)
            e = errors[0]
            self.assertEqual(core.motivo_de(e), want, str(e))
            with mock.patch.object(desatasco, "FRASES", ()):      # sin poder deducirlo de la frase
                self.assertEqual(desatasco.motivo(run, e), want, str(e))

    def test_cada_fallo_dice_por_que(self):
        busy = Consola()
        busy.lines, busy.prompt = ["anna@pc:~$ ping 10.0.0.1", "64 bytes from 10.0.0.1: icmp_seq=1 ttl=64"], ""
        self.check('executa "ls"', busy, "terminal_ocupada")                      # «sigue ocupada»
        lost = Consola()
        lost.drop = 9                                                             # nada de lo tecleado llega
        self.check('executa "ls"', lost, "sin_foco")                              # «el teclado no llega»
        self.check('executa "echo \'hola"', Consola(answers={"echo 'hola": ([], ">")}), "orden_fallida")      # a medias

        def windows(run):
            run.vm_os["vm"] = "windows"
        self.check('fitxer "/tmp/a.txt"\nlinia "x"\nfi_fitxer', Consola(), "sin_terminal", windows)
        self.check('executa "id"\nha_de_sortir "uid=999"', Consola(answers={"id": (["uid=0(root)"], "anna@pc:~$")}),
                   "no_encuentro")


class LoYaTecleadoNoSeVuelveATeclear(unittest.TestCase):
    """Tarea 1 (repaso de lo que hace el desatasco con cada motivo): lo que un paso ya ha tecleado no se vuelve a
    teclear, ni con la escalera, ni con el desatasco, ni en la segunda vuelta; lo que se puede repetir, sí."""

    def test_una_respuesta_tecleada_no_se_repite_aunque_luego_la_pantalla_se_quede_en_negro(self):
        # Antes: la pantalla en negro (motivo «negra», de los de «no se llegó a teclear») hacía repetir el escriu, y la
        # contraseña acababa tecleada en lo que hubiera entonces en la pantalla.
        cons = srv({"passwd alumne1": lambda c, line: [([], "Nueva contraseña:"), (["Cambiando..."], "")]})
        run = practica(cons, 'executa "passwd alumne1"\nescriu "Secreta-99"\ntitol "2" "Dos"\nexecuta "ls"',
                       setup=lambda run: en_negro_tras(cons, run, "Secreta-99"))
        self.assertEqual(typed(cons, "Secreta-99"), 1)
        f = next(f for f in run.failed if f["i"] == 3)
        self.assertNotIn(f["motivo"], desatasco.NADA_ENVIADO)
        self.assertFalse(f.get("otra_vez"))      # (ni se ha dejado para el final)
        self.assertFalse(any("Lo dejo para el final" in str(x.get("msg")) and x.get("i") == 3 for x in run.log))

    def test_una_orden_que_no_se_puede_repetir_se_teclea_una_sola_vez_en_cada_paso_de_ordenes(self):
        # (REV-UNION 8) también executa_error, executa_tot y repeteix_fins (`_una_vez`)
        for paso in ('executa_error "useradd bob" "error"', 'executa_tot "useradd bob" "hecho"',
                     'repeteix_fins "useradd bob" "hecho"'):
            cons = srv({"useradd bob": (["hecho"], "root@srv01:~#")})
            practica(cons, f'{paso}\ntitol "2" "Dos"\nexecuta "id"',
                     setup=lambda run, cons=cons: en_negro_tras(cons, run, "useradd bob"))
            self.assertEqual(cons.ran.count("useradd bob"), 1, paso)

    def test_una_orden_que_no_se_puede_repetir_se_teclea_una_sola_vez(self):
        for cmd, veces in (("useradd bob", 1), ("ls -l", None)):
            cons = srv({cmd: (["hecho"], "root@srv01:~#")})
            run = practica(cons, f'executa "{cmd}"\ntitol "2" "Dos"\nexecuta "id"',
                           setup=lambda run, cons=cons, cmd=cmd: en_negro_tras(cons, run, cmd))
            if veces:
                self.assertEqual(cons.ran.count(cmd), veces, cmd)
                f = next(f for f in run.failed if f["i"] == 2)
                self.assertIn("No lo repito al final", f["msg"])
            else:      # (lo que se puede repetir sin miedo, se sigue reintentando como siempre)
                self.assertGreater(cons.ran.count(cmd), 1, cmd)

    def test_un_archivo_que_se_anade_no_se_vuelve_a_escribir_entero(self):
        code = 'fitxer "/tmp/prova.txt" "afegeix"\nlinia "  version: 2"\nfi_fitxer\ntitol "2" "Dos"\nexecuta "id"'
        cons = srv()
        cons.mangle = True                     # no cuadra nunca: se escribe dos veces (como siempre) y se deja
        practica(cons, code)
        self.assertEqual(cons.ran.count("tee -a /tmp/prova.txt >/dev/null <<'PRACTEXT'"), 2)
        cons = srv()                           # escrito entero, repetirlo lo deja igual: la escalera lo repite
        cons.mangle = True
        practica(cons, code.replace(' "afegeix"', ""))
        self.assertGreater(cons.ran.count("tee /tmp/prova.txt >/dev/null <<'PRACTEXT'"), 2)

    def test_lo_que_falla_antes_de_teclear_no_cuenta_como_tecleado(self):
        # tecleja mira la pantalla ANTES de teclear: si eso falla, no se ha tecleado nada y el paso se puede repetir
        cons = Consola()
        with ready('tecleja "hola"', cons) as (run, go):
            def guard(*a, **k):
                raise core.con_motivo(core.Stuck("La pantalla de la máquina sigue en negro."), "negra")
            run.guard = guard
            with self.assertRaises(vm.VMError) as got:
                run.do_tecleja(["hola"], run.steps[0])
        self.assertEqual(typed(cons, "hola"), 0)
        self.assertEqual((core.motivo_de(got.exception), core.detalle_de(got.exception).get("tecleado")), ("negra", None))

    def test_el_paso_que_manda_la_orden_queda_apuntado(self):
        # (tarea 2) el desatasco solo corta con Ctrl+C la orden que ha mandado ESTE paso
        cons = Consola(answers={"ls": (["a"], "anna@pc:~$"), "man ls": (["LS(1)"], ":")})
        code = 'executa "id"\nexecuta "ls"\nexecuta_tot "man ls" "manual"\nfitxer "/tmp/a.txt"\nlinia "x"\nfi_fitxer'
        seen = []
        with ready(code, cons) as (run, go):
            real = run.after_command

            def after(cmd, *a, **k):
                seen.append((cmd.split()[0], run.ts().get("sent_i"), run.i))
                return real(cmd, *a, **k)
            run.after_command = after
            go()
        self.assertTrue(seen)
        self.assertEqual([s for s in seen if s[1] != s[2]], [])
        self.assertEqual({s[0] for s in seen} >= {"id", "ls", "man", "tee", "md5sum"}, True)


class PreguntaSinRespuestaEnElGuion(unittest.TestCase):
    """Tarea 1 bis: una orden pregunta algo y el guion no trae la respuesta."""

    ADDUSER = [(["Añadiendo el usuario `bob' ..."], "Nombre completo []:"), ([], "Número de habitación []:"),
               ([], "¿Es correcta la información? [S/n]"), (["Hecho."], "root@srv01:~#")]

    def test_sin_ia_intro_en_lo_que_propone_la_pregunta(self):
        cons = srv({"adduser bob": lambda c, line: list(self.ADDUSER)})
        run = practica(cons, 'executa "adduser bob"\nexecuta "id bob"')
        self.assertEqual(cons.ran, ["adduser bob", "", "", "", "id bob"])
        self.assertEqual(run.failed, [])
        self.assertEqual(sum("he pulsado Intro" in n["msg"] for n in run.notes), 3)      # (y se dice)
        cons = srv({"apt install tree": [(["Se instalarán los siguientes paquetes NUEVOS:", "  tree"],
                                          "¿Desea continuar? [S/n]"), (["Configurando tree ..."], "root@srv01:~#")]})
        run = practica(cons, 'executa "apt install tree"')
        self.assertEqual((cons.ran, run.failed), (["apt install tree", ""], []))

    def test_la_ya_contestada_no_se_vuelve_a_contestar(self):
        # tras el Intro la orden se queda trabajando y su pregunta sigue en el último renglón: no es otra pregunta
        for ask in ("¿Es correcta la información? [S/n]", "Nombre completo []:"):
            cons = srv({"adduser bob": [([], ask), ([], "")]})
            practica(cons, 'executa "adduser bob"')
            self.assertEqual(cons.ran, ["adduser bob", ""], ask)

    def test_nunca_sola_lo_que_borra_ni_lo_que_no_propone_si(self):
        # (encargo «preguntas») lo de riesgo, a la tarjeta de decidir (aquí, «Cancelar la orden»); lo que no propone sí y
        # aún no había escrito nada, cancelado solo con Ctrl+C. En los dos casos, nada tecleado por la app
        for cmd, ask, card in (("apt remove tree", "¿Desea continuar? [S/n]", True),
                               ("cp -i a.txt b.txt", "cp: ¿sobrescribir 'b.txt'?", True),
                               ("apt install tree", "¿Desea continuar? [s/N]", False),
                               ("adduser bob", "¿Qué grupo quieres?", False)):
            cons = srv({cmd: [([], ask), (["hecho"], "root@srv01:~#")]})
            with loop('vm s "Srv" "linux"\ntitol "1" "Uno"\n' + f'executa "{cmd}"', {"Srv": cons},
                      answers=("Alumne Prova", steps_term.CANCELAR)) as run:
                run._main()
            self.assertEqual(cons.ran, [cmd], cmd)      # ni Intro ni nada tecleado
            self.assertEqual(cons.keys, ["ctrl+c"], cmd)
            self.assertEqual([f["i"] for f in run.failed], [2], cmd)
            self.assertEqual(len(decisiones(run)), 1 if card else 0, cmd)

    def test_sin_contestar_se_cancela_si_no_ha_hecho_nada_o_se_puede_repetir(self):
        # (encargo «preguntas», B) sin riesgo: Ctrl+C si se puede repetir o si entre la orden y la pregunta no ha salido
        # NADA (también la confirmación de antes de empezar), y lo de detrás se hace; si ya ha escrito cosas y no se
        # repite, ni se corta sola ni se deja esperando en silencio: la tarjeta de decidir
        for cmd, out, ask, cancel in (("apt install tree", [], "¿Desea continuar? [s/N]", True),
                                      ("ls /srv", ["a b"], "¿Mostrar también los ocultos?", True),
                                      ("adduser bob", [], "¿Qué grupo quieres?", True),
                                      ("adduser bob", ["Añadiendo el usuario `bob' ..."], "¿Qué grupo quieres?", False)):
            cons = srv({cmd: [(out, ask), (["hecho"], "root@srv01:~#")], "id": (["uid=0(root)"], "root@srv01:~#")})
            with loop('vm s "Srv" "linux"\ntitol "1" "Uno"\n' + f'executa "{cmd}"\nexecuta "id"', {"Srv": cons},
                      answers=("Alumne Prova", steps_term.CANCELAR)) as run:
                run._main()
            self.assertEqual(cons.keys, ["ctrl+c"], cmd)
            self.assertEqual(cons.ran, [cmd, "id"], cmd)
            self.assertEqual(cons.ran.count(cmd), 1, cmd)      # (ni la escalera ni la segunda vuelta la repiten)
            first = next(f for f in run.failed if f["i"] == 2)
            self.assertIn("cancelado con Ctrl+C" if cancel else "has elegido cancelarla", first["msg"], (cmd, out))
            self.assertEqual(len(decisiones(run)), 0 if cancel else 1, (cmd, out))
            if cancel and cmd != "ls /srv":
                self.assertIn("aún no había hecho nada", first["msg"], cmd)
            self.assertIn(3, run.done_steps, cmd)

    def test_si_el_alumno_la_contesta_a_mano_no_se_vuelve_a_teclear(self):
        # (REV-UNION 1, y encargo «preguntas») la orden que no se repite y ya ha escrito cosas: la tarjeta de decidir; el
        # alumno la contesta a mano en la máquina y pulsa «Ya la he contestado yo»: la orden NO se teclea otra vez (ni en
        # la escalera ni en la segunda vuelta), el paso sale hecho y lo de detrás también
        cons = srv({"adduser bob": [(["Añadiendo el usuario `bob' ..."], "¿Qué grupo quieres?"),
                                    ([f"Hecho. renglón {k} de lo que escribe adduser" for k in range(20)], "root@srv01:~#")],
                    "id bob": (["uid=1001(bob)"], "root@srv01:~#")})
        hecho = []

        def alumno(run):
            def ask(kind, text, **extra):
                run.asked.append((kind, text, dict(extra, kind=kind, text=text)))
                if not extra.get("decidir"):
                    return "Alumne Prova"      # (el nombre del alumno)
                hecho.append(1)
                cons.type("alumnes")      # (contesta a mano mientras la tarjeta espera)
                cons.enter()
                return steps_term.YA_CONTESTADA
            run.ask = ask
        run = practica(cons, 'executa "adduser bob"\nexecuta "id bob"', setup=alumno)
        self.assertEqual(len(hecho), 1)
        self.assertEqual(cons.ran.count("adduser bob"), 1, cons.ran)
        self.assertEqual(typed(cons, "alumnes"), 1)      # (lo suyo; la app no ha tecleado nada más)
        self.assertIn("id bob", cons.ran)
        self.assertEqual((run.failed, sorted(run.done_steps)[-2:]), ([], [2, 3]))

    def test_lo_que_contesta_el_guion_no_lleva_un_intro_de_mas(self):
        # (REV-UNION 7) el escriu «s» contesta; la orden calla un rato y su pregunta sigue a la vista con la «s» detrás:
        # no es otra pregunta (antes se pulsaba Intro encima)
        cons = srv({"apt install tree": [(["Se instalarán: tree"], "¿Desea continuar? [S/n]"), ([], ""),
                                         (["Configurando tree"], "root@srv01:~#")]})
        with ready('executa "apt install tree"\nescriu "s"\nexecuta "id"', cons) as (run, go):
            run.onfail = "auto"
            go()
        self.assertEqual(cons.ran[:2], ["apt install tree", "s"])
        self.assertNotIn("", cons.ran)

    def test_una_orden_que_pide_permiso_no_se_contesta_sola(self):
        # (REV-UNION 8) la pregunta no dice nada de borrar, pero la orden abre el cortafuegos (`peligro.peligrosa`)
        cons = srv({"ufw disable": [([], "¿Continuar? [S/n]"), (["hecho"], "root@srv01:~#")]})
        practica(cons, 'executa "ufw disable"')
        self.assertEqual(cons.ran, ["ufw disable"])

    def test_como_mucho_ASK_MAX_respuestas_solas_a_una_orden(self):
        # (REV-UNION 8) una orden que no para de preguntar: no se le contesta para siempre
        etapas = [([], f"Campo {k} []:") for k in range(steps_term.ASK_MAX + 4)] + [(["hecho"], "root@srv01:~#")]
        cons = srv({"adduser bob": lambda c, line: list(etapas)})
        practica(cons, 'executa "adduser bob"')
        self.assertEqual(cons.ran.count(""), steps_term.ASK_MAX)

    def test_con_ask_igual_que_antes(self):
        cons = srv({"adduser bob": lambda c, line: list(self.ADDUSER)})
        run = practica(cons, 'executa "adduser bob"', onfail="ask")
        self.assertEqual((cons.ran, cons.keys), (["adduser bob"], []))
        self.assertTrue(any(a[0] == "error" and "falta un escriu" in a[1] for a in run.asked))

    def ia(self, ask, got, cmd="adduser bob"):
        """Con «ia»: la IA (de mentira) elige `got` de la lista cerrada. Devuelve (consola, errores, preguntas a la IA). Si
        sale la tarjeta de decidir, se contesta «Cancelar la orden» (apuntada en `self.cards`)."""
        calls, self.cards = [], []

        def answer(q, c, choices=(), **k):
            calls.append((q, c, tuple(choices)))
            return got, "Mía"
        cons = srv({cmd: [(["Añadiendo el usuario `bob' ..."], ask), (["hecho"], "root@srv01:~#")]})
        with mock.patch.object(steps_term.ai, "ready", lambda: [{"name": "Mía"}]), \
                mock.patch.object(steps_term.ai, "answer_question", answer):
            with ready(f'executa "{cmd}"', cons) as (run, go):
                run.onfail = "ia"
                run.ask = lambda kind, text, **k: (self.cards.append(text), steps_term.CANCELAR)[1]
                errors = go()
        return cons, errors, calls

    def test_con_ia_elige_de_una_lista_cerrada(self):
        cons, errors, calls = self.ia("¿Añadir al grupo «alumnes»? [s/n]", "si")
        self.assertEqual((cons.ran, errors), (["adduser bob", "s"], []))
        self.assertEqual(calls[0][2], ("intro", "si", "no"))
        cons, errors, calls = self.ia("¿Añadir al grupo «alumnes»? [s/n]", "no")
        self.assertEqual(cons.ran, ["adduser bob", "n"])
        cons, errors, calls = self.ia("¿Qué grupo quieres?", "intro")
        self.assertEqual((cons.ran, calls[0][2]), (["adduser bob", ""], ("intro",)))      # (sin opciones: ni sí ni no)
        for got in ("dejar", None, "rm -rf /"):      # dejarla, ninguna o algo que no es de la lista: nada tecleado
            cons, errors, calls = self.ia("¿Añadir al grupo «alumnes»? [s/n]", got)
            self.assertEqual((cons.ran, len(errors)), (["adduser bob"], 1), got)

    def test_con_ia_lo_de_riesgo_ni_se_le_pregunta(self):
        # (encargo «preguntas») la IA no la contesta: es de la persona, en su tarjeta de decidir
        for cmd, ask in (("adduser bob", "¿Borrar su carpeta? [s/n]"), ("apt purge tree", "¿Desea seguir? [s/n]")):
            cons, errors, calls = self.ia(ask, "si", cmd)
            self.assertEqual((cons.ran, calls), ([cmd], []), cmd)
            self.assertEqual(len(self.cards), 1, cmd)


# ---------------------------------------------------------------- integridad (tareas 1, 2 y 3) y flecos

CNF_MKDRI = ["Command 'mkdri' not found, did you mean:", "  command 'mkdir' from deb coreutils (8.32-4.1ubuntu1)",
             "Try: sudo apt install <deb name>"]
CNF_TREE = ["Command 'tree' not found, but can be installed with:", "sudo apt install tree"]
ROOT = "root@srv01:~#"


class Tarda(Consola):
    """Una consola de servidor en la que, cuando una orden la deja trabajando (sin indicador y sin escribir nada), a los
    `delay` segundos (del reloj de mentira) del Intro sale `luego` (renglones, indicador). El reloj lo pone `practica`
    (`con_reloj`)."""

    def __init__(self, answers, luego, delay):
        super().__init__(prompt=ROOT, answers=answers, name="Srv")
        self.luego, self.delay, self.clock, self.at = luego, delay, None, None

    def enter(self):
        super().enter()
        if self.prompt == "" and self.at is None and self.luego:
            self.at = self.clock.now + self.delay

    def screenshot(self):
        if self.at is not None and self.clock.now >= self.at:
            self.at, luego, self.luego = None, self.luego, None
            self._stage(luego)
        return super().screenshot()


def con_reloj(cons, more=None):
    """`setup` de `practica` que le da a la consola el reloj de mentira (y hace `more(run)` si se da)."""
    def setup(run):
        cons.clock = run.clock
        if more:
            more(run)
    return setup


def tarjetas(run):
    """Las tarjetas de error o de espera que ha visto el alumno."""
    return [a for a in run.asked if a[0] in ("error", "espera")]


def said(run, text):
    return [x["msg"] for x in run.log if text in str(x["msg"])]


def decisiones(run):
    """(encargo «preguntas») Las tarjetas de decidir que ha visto la persona: [(texto, botones)]."""
    return [(a[1], a[2].get("options")) for a in run.asked if a[2].get("decidir")]


class OrdenQueNoExiste(unittest.TestCase):
    """(integridad, tarea 1) El intérprete dice que el programa de la orden no existe: el paso falla en los tres modos y,
    sin IA, se teclea la misma orden con el programa corregido (el que propone el aviso o uno corriente a 1–2 letras)."""

    def test_mal_escrita_se_teclea_corregida_en_los_tres_modos(self):
        for onfail in ("auto", "ia", "ask"):
            cons = srv({"mkdri /tmp/b": (CNF_MKDRI, ROOT), "mkdir /tmp/b": ([], ROOT), "ls /tmp": (["b"], ROOT)})

            def setup(run):
                run.ai_help = run.reescribir = lambda *a: self.fail("no hace falta la IA")
            run = practica(cons, 'executa "mkdri /tmp/b"\nexecuta "ls /tmp"\nha_de_sortir "b"', onfail=onfail, setup=setup)
            self.assertEqual(cons.ran, ["mkdri /tmp/b", "mkdir /tmp/b", "ls /tmp"], onfail)
            self.assertEqual((run.failed, run.status), ([], "done"), onfail)
            self.assertEqual(run.corregidas(), {2: "mkdir /tmp/b"}, onfail)
            self.assertIn(2, run.helped())
            self.assertTrue(said(run, "La orden estaba mal escrita"), onfail)
            self.assertEqual(tarjetas(run), [], onfail)
            self.assertIn("PASOS CON LA ORDEN CORREGIDA: 3", (run.outdir / "registro.txt").read_text(encoding="utf-8"))
            self.assertEqual(run.state()["corregidas"], {"2": "mkdir /tmp/b"})

    def test_sin_que_lo_proponga_el_aviso_un_programa_corriente(self):
        cons = srv({"ls /etc | gerp net": (["-bash: gerp: command not found"], ROOT), "ls /etc | grep net": (["netplan"], ROOT)})
        run = practica(cons, 'executa "ls /etc | gerp net"')
        self.assertEqual((cons.ran, run.failed), (["ls /etc | gerp net", "ls /etc | grep net"], []))

    def test_la_que_no_se_puede_repetir_tambien_pero_una_vez_cada_una(self):
        cons = srv({"usradd -m bob": (["bash: usradd: command not found"], ROOT), "useradd -m bob": ([], ROOT)})
        run = practica(cons, 'executa "usradd -m bob"\ntitol "2" "Dos"\nexecuta "id"')
        self.assertEqual(cons.ran, ["usradd -m bob", "useradd -m bob", "id"])
        self.assertEqual(run.failed, [])

    def test_nunca_lo_que_borra_aunque_lo_proponga_el_aviso(self):
        cnf = ["Command 'rn' not found, did you mean:", "  command 'rm' from deb coreutils (8.32-4.1ubuntu1)"]
        cons = srv({"rn /tmp/a.txt": (cnf, ROOT)})
        run = practica(cons, 'executa "rn /tmp/a.txt"\ntitol "2" "Dos"\nexecuta "id"')
        self.assertNotIn("rm /tmp/a.txt", cons.ran)
        self.assertEqual(cons.ran.count("rn /tmp/a.txt"), 1)      # (ni repetida tal cual: no cambiaría nada)
        f = next(f for f in run.failed if f["i"] == 2)
        self.assertEqual((f["motivo"], f.get("porque")), ("orden_fallida", desatasco.NO_EXISTE))
        self.assertIn("id", cons.ran)

    def test_si_no_esta_instalado_no_se_instala_y_queda_para_el_final(self):
        cons = srv({"tree /etc": (CNF_TREE, ROOT)})
        run = practica(cons, 'executa "tree /etc"\ntitol "2" "Dos"\nexecuta "id"')
        self.assertEqual(cons.ran, ["tree /etc", "id", "tree /etc"])      # (la segunda vuelta, por si ya estaba)
        self.assertFalse([r for r in cons.ran if "install" in r])
        f = next(f for f in run.failed if f["i"] == 2)
        self.assertIn("Falta el programa «tree» en la máquina: se instala con «sudo apt install tree»", f["msg"])
        self.assertEqual((f.get("porque"), f.get("otra_vez")), (desatasco.FALTA_PROGRAMA, True))

    def test_si_un_paso_de_despues_lo_instala_sale_en_la_segunda_vuelta(self):
        cons = srv({"tree /etc": lambda c, line: ((["/etc", "+-- hosts"], ROOT) if "apt-get install -y tree" in c.ran
                                                  else (CNF_TREE, ROOT)),
                    "apt-get install -y tree": (["Configurando tree"], ROOT)})
        run = practica(cons, 'executa "tree /etc"\ntitol "2" "Dos"\nexecuta "apt-get install -y tree"')
        self.assertEqual(cons.ran, ["tree /etc", "apt-get install -y tree", "tree /etc"])
        self.assertEqual(run.failed, [])

    def test_la_que_no_se_puede_repetir_tambien_vuelve_en_la_segunda_vuelta(self):
        # (`no_corrio`) «ufw enable» no se repite nunca a ciegas; pero si su programa no existía, no llegó a hacer nada
        cnf = ["Command 'ufw' not found, but can be installed with:", "sudo apt install ufw"]
        cons = srv({"ufw enable": lambda c, line: ((["Firewall is active"], ROOT) if "apt-get install -y ufw" in c.ran
                                                   else (cnf, ROOT)),
                    "apt-get install -y ufw": (["Configurando ufw"], ROOT)})
        run = practica(cons, 'executa "ufw enable"\ntitol "2" "Dos"\nexecuta "apt-get install -y ufw"')
        self.assertEqual(cons.ran, ["ufw enable", "apt-get install -y ufw", "ufw enable"])
        self.assertEqual(run.failed, [])

    def test_lo_que_busca_el_guion_no_es_un_fallo(self):
        for code in ('executa_error "mkdri /tmp/b" "command not found"',
                     'executa "mkdri /tmp/b"\nha_de_sortir "command not found"',
                     'neteja "mkdri /tmp/b"'):
            cons = srv({"mkdri /tmp/b": (["bash: mkdri: command not found"], ROOT)})
            run = practica(cons, code)
            self.assertEqual((cons.ran, run.failed), (["mkdri /tmp/b"], []), code)

    def test_el_editor_que_no_existe_tampoco_recibe_lo_de_dentro(self):
        cons = srv({"nanoo a.txt": (["bash: nanoo: command not found"], ROOT), "nano a.txt": ([], "GNU nano 6.2")})
        with ready('executa "nanoo a.txt"\ntecleja "hola"', cons) as (run, go):
            errors = go()
        self.assertEqual(len(errors), 1)
        self.assertEqual(core.detalle_de(errors[0]).get("no_existe"), "nanoo")
        self.assertEqual(typed(cons, "hola"), 0)


class SalidaQueLlegaTarde(unittest.TestCase):
    """(integridad, tarea 2) La orden que al pasar su tiempo aún no ha escrito nada: un poco más de espera; y si aun así se
    sigue, el paso siguiente mira antes de teclear cómo acabó."""

    def test_sin_nada_debajo_espera_un_poco_mas(self):
        cons = Tarda({"mkdri /tmp/b": ([], ""), "mkdir /tmp/b": ([], ROOT)}, (["bash: mkdri: command not found"], ROOT), 15)
        run = practica(cons, 'executa "mkdri /tmp/b"', setup=con_reloj(cons))
        self.assertEqual((cons.ran, run.failed), (["mkdri /tmp/b", "mkdir /tmp/b"], []))
        self.assertEqual(said(run, "He seguido"), [])
        self.assertTrue(said(run, "aún no ha escrito nada en 12 s: espero hasta 6 s más"))

    def test_si_sale_algo_o_se_queda_abierta_no_se_espera_de_mas(self):
        for code, answers in (('executa "ping 10.0.0.9"', {"ping 10.0.0.9": (["PING 10.0.0.9 56(84) bytes"], "")}),
                              ('executa "top"', {"top": ([], "")}),
                              ('executa "mkdri /tmp/b"\nescriu "s"', {"mkdri /tmp/b": ([], "")})):
            cons = srv(answers)
            with ready(code, cons) as (run, go):
                go()
            self.assertEqual(said(run, "aún no ha escrito nada"), [], code)

    def test_si_aun_asi_no_acaba_se_arregla_antes_de_la_orden_siguiente(self):
        cons = Tarda({"mkdri /tmp/b": ([], ""), "mkdir /tmp/b": ([], ROOT), "ls /tmp": (["b"], ROOT)},
                     (CNF_MKDRI, ROOT), 22)
        run = practica(cons, 'executa "mkdri /tmp/b"\nexecuta "ls /tmp"', setup=con_reloj(cons))
        self.assertTrue(said(run, "He seguido"))
        self.assertEqual(cons.ran, ["mkdri /tmp/b", "mkdir /tmp/b", "ls /tmp"])      # (la corregida, ANTES de la nueva)
        self.assertEqual(run.failed, [])
        self.assertEqual(run.corregidas(), {2: "mkdir /tmp/b"})
        self.assertTrue(said(run, "La orden del paso 3 estaba mal escrita"))

    def test_si_no_se_puede_arreglar_el_paso_de_antes_pasa_a_no_hecho(self):
        for luego, porque in ((["bash: frobx: command not found"], desatasco.NO_EXISTE), (CNF_TREE, desatasco.FALTA_PROGRAMA)):
            prog = "frobx" if "frobx" in luego[0] else "tree"
            cons = Tarda({f"{prog} /tmp/b": ([], ""), "ls /tmp": (["b"], ROOT)}, (luego, ROOT), 22)
            run = practica(cons, f'executa "{prog} /tmp/b"\nexecuta "ls /tmp"', setup=con_reloj(cons))
            self.assertEqual(cons.ran, [f"{prog} /tmp/b", "ls /tmp"], prog)
            self.assertNotIn(2, run.done_steps, prog)
            f = next(f for f in run.failed if f["i"] == 2)
            self.assertEqual((f["motivo"], f.get("porque")), ("orden_fallida", porque), prog)
            self.assertIn(3, run.done_steps, prog)


class Revisora:
    """Una revisora de mentira: apunta lo que le llega y, a quien espera, le da `verdict`."""
    off, marks, fails = False, {}, []

    def __init__(self, verdict):
        self.verdict, self.items, self.waits = verdict, [], []

    def add(self, i, kind, what, **more):
        it = {"i": i, "kind": kind, "what": what, **more}
        self.items.append(it)
        return it

    def wait_for(self, it, wait):
        self.waits.append((it["i"], it["what"], wait))
        return self.verdict

    def news(self):
        return []

    def summary(self):
        return ""

    def flush(self, wait):
        pass

    def close(self):
        pass


class OrdenConErrorYRevisora(unittest.TestCase):
    """(integridad, tarea 3) Con «si falla: IA» y la revisión: una orden con error que la revisora confirma no cuenta como
    hecha; entra en la escalera y, si no sale, queda como no hecha con su porqué y se sigue (sin tarjeta)."""
    CAT = {"cat /tmp/no.txt": (["cat: /tmp/no.txt: No such file or directory"], ROOT), "id": (["uid=0(root)"], ROOT)}

    def go(self, verdict, code='executa "cat /tmp/no.txt"\ntitol "2" "Dos"\nexecuta "id"', onfail="ia"):
        rev, cons = Revisora(verdict), srv(dict(self.CAT))

        def setup(run):
            run.verifier = rev
            run.ai_help = run.ai_last = lambda *a: False
            run.reescribir = lambda *a: False
        return practica(cons, code, onfail=onfail, setup=setup), rev, cons

    def test_si_la_revisora_dice_fallo_el_paso_no_cuenta_como_hecho(self):
        run, rev, cons = self.go(("FALLO", "el archivo no existe"))
        self.assertEqual(rev.waits[0], (2, "cat /tmp/no.txt", steps_term.REVIEW_WAIT))
        self.assertEqual(len(rev.waits), 1)      # (la misma orden con el mismo error: no se espera otra vez)
        f = next(f for f in run.failed if f["i"] == 2)
        self.assertEqual((f["motivo"], f.get("otra_vez")), ("orden_fallida", True))
        self.assertIn("la IA revisora lo confirma", f["msg"])
        self.assertNotIn(2, run.done_steps)
        self.assertIn(4, run.done_steps)
        self.assertEqual(tarjetas(run), [])
        self.assertGreater(cons.ran.count("cat /tmp/no.txt"), 1)      # (la escalera: se puede repetir sin miedo)

    def test_sin_veredicto_o_con_ok_como_siempre(self):
        for verdict in (None, ("OK", ""), ("DUDA", "no lo sé")):
            run, rev, cons = self.go(verdict)
            self.assertEqual((run.failed, len(rev.waits)), ([], 1), verdict)
            self.assertTrue(any("sale en la terminal: no such file" in n["msg"] for n in run.notes), verdict)

    def test_con_otro_modo_o_lo_que_buscaba_el_guion_ni_se_espera(self):
        for code, onfail in (('executa "cat /tmp/no.txt"', "auto"), ('executa "cat /tmp/no.txt"', "ask"),
                             ('executa "cat /tmp/no.txt"\nha_de_sortir "No such file"', "ia"),
                             ('executa_error "cat /tmp/no.txt" "No such file"', "ia")):
            run, rev, cons = self.go(("FALLO", "x"), code, onfail)
            self.assertEqual((rev.waits, run.failed), ([], []), (code, onfail))


class FlecosDeLaPreguntaSola(unittest.TestCase):
    """Fleco (a): lo que la pregunta que el guion no contesta mira antes de contestar sola, con pruebas que muerden."""

    def test_intro_no_contesta_el_aviso_que_hay_delante(self):
        # `ai.answers_dialog("Return", …)`: con un aviso delante, Intro lo contestaría por el alumno
        cons = srv({"adduser bob": lambda c, line: [([], "Nombre completo []:"), (["Hecho."], ROOT)]})
        with mock.patch.object(steps_term.ai, "answers_dialog", lambda key, items, box=None: key == "Return"):
            run = practica(cons, 'executa "adduser bob"')
        self.assertEqual(cons.ran, ["adduser bob"])
        self.assertTrue(run.failed)

    def test_la_ia_solo_si_quedan_consultas_en_el_paso(self):
        calls = []

        def answer(q, c, choices=(), **k):
            calls.append(q)
            return "si", "Mía"
        for spent in (True, False):
            calls.clear()
            cons = srv({"adduser bob": [([], "¿Añadir al grupo «alumnes»? [s/n]"), (["hecho"], ROOT)]})
            with mock.patch.object(steps_term.ai, "ready", lambda: [{"name": "Mía"}]), \
                    mock.patch.object(steps_term.ai, "answer_question", answer):
                with ready('executa "adduser bob"', cons) as (run, go):
                    run.onfail = "ia"
                    per_step = recover.topes()[0]
                    if spent:
                        run._ai_calls = {0: per_step}      # (las consultas del paso ya gastadas)
                    go()
            self.assertEqual((len(calls), cons.ran), (0, ["adduser bob"]) if spent else (1, ["adduser bob", "s"]), spent)
            if not spent:
                self.assertEqual(run._ai_calls[0], 1)      # (y la que se usa, se gasta)

    def test_la_ya_contestada_que_sigue_a_la_vista_espera_el_tiempo_entero(self):
        # «and not again»: tras el Intro solo, la pregunta sigue en su renglón mientras la orden trabaja (9 s); no se da por
        # no contestada a los 2 s de quietud (eso la cortaría o la dejaría colgada)
        cons = Tarda({"adduser bob": [([], "¿Es correcta la información? [S/n]"), ([], "")], "id": (["uid=0"], ROOT)},
                     (["Hecho."], ROOT), 9)
        run = practica(cons, 'executa "adduser bob"\nexecuta "id"', setup=con_reloj(cons))
        self.assertEqual((cons.ran, cons.keys, run.failed), (["adduser bob", "", "id"], [], []))

    def test_la_dejada_se_olvida_en_cuanto_la_terminal_vuelve(self):
        # `ts.pop("dejada")` en los dos sitios de `term_ready` donde la terminal está lista: una pregunta igual que salga
        # después ya no es «la que se dejó» (se cancela con Ctrl+C como cualquier otra, no se para la práctica por ella)
        old = {"q": "¿Qué grupo quieres?", "cmd": "adduser bob", "i": 0}
        for first in (True, False):
            cons = srv({"id": (["uid=0"], ROOT), "ls": (["a"], ROOT)})
            with ready('executa "id"\nexecuta "ls"', cons) as (run, go):
                if first:
                    run.ts()["dejada"] = dict(old)      # (antes de que se conozca el indicador: la mirada entera)
                    run.i = 0
                    run.step(run.steps[0])
                else:
                    run.i = 0
                    run.step(run.steps[0])
                    run.ts()["dejada"] = dict(old)      # (con el indicador ya conocido: la mirada rápida)
                    run.i = 1
                    run.step(run.steps[1])
                self.assertNotIn("dejada", run.ts(), first)


class LaContestadaQueSeCalla(unittest.TestCase):
    """Fleco (d): el guion YA ha contestado la pregunta y la orden se queda callada hasta agotar su tiempo: el mensaje no
    dice «falta un escriu», y el paso siguiente no la corta a ciegas."""

    def test_no_dice_que_falta_un_escriu(self):
        for onfail in ("auto", "ask"):
            cons = srv({"adduser bob": [([], "¿Es correcta la información? [S/n]"), ([], "")]})
            with ready('executa "adduser bob"\nescriu "s"\nexecuta "id"', cons) as (run, go):
                run.onfail = onfail
                errors = go()
            text = " ".join(str(e) for e in errors)
            self.assertNotIn("falta un escriu", text, onfail)
            self.assertIn("ya tiene su respuesta", text, onfail)
            self.assertEqual((typed(cons, "s"), cons.keys), (1, []), onfail)
            self.assertNotIn("id", cons.ran, onfail)


class OrdenQueNoExisteRemate(unittest.TestCase):
    """(revisión del 31-12) La orden corregida nunca repite lo que la de antes ya hizo, nunca cambia de programa sin una
    errata clara, y el mensaje no dice «no ha hecho nada» cuando sí hizo algo."""

    def test_lo_de_antes_del_programa_que_falta_no_se_repite(self):
        for cmd, bad in (("echo 10.0.0.5 srv >> /etc/hosts && sytemctl restart ssh", "bash: sytemctl: command not found"),
                         ("echo hola | tee -a /etc/motd | grpe hola", "grpe: orden no encontrada"),
                         ("grpe hola /etc/motd; echo hola >> /etc/motd", "grpe: orden no encontrada")):
            cons = srv({cmd: ([bad], ROOT), "id": (["uid=0(root)"], ROOT)})
            run = practica(cons, f'executa "{cmd}"\ntitol "2" "Dos"\nexecuta "id"')
            self.assertEqual(cons.ran.count(cmd), 1, cmd)
            self.assertFalse([r for r in cons.ran if r not in (cmd, "id")], cmd)
            self.assertEqual(run.corregidas(), {}, cmd)
            f = next(f for f in run.failed if f["i"] == 2)
            self.assertIn("se ha quedado a medias", f["msg"], cmd)
            self.assertNotIn("no ha hecho nada", f["msg"], cmd)
            self.assertIn(4, run.done_steps, cmd)

    def test_en_la_segunda_vuelta_tampoco(self):
        cmd = "echo hola >> /tmp/f && tree /etc"
        cons = srv({cmd: lambda c, line: ((["/etc"], ROOT) if "apt-get install -y tree" in c.ran else (CNF_TREE, ROOT)),
                    "apt-get install -y tree": (["Configurando tree"], ROOT)})
        run = practica(cons, f'executa "{cmd}"\ntitol "2" "Dos"\nexecuta "apt-get install -y tree"')
        self.assertEqual(cons.ran.count(cmd), 1)
        f = next(f for f in run.failed if f["i"] == 2)
        self.assertIn("se ha quedado a medias", f["msg"])

    def test_otro_programa_no_es_corregir(self):
        cons = srv({"whois example.com": (["bash: whois: command not found"], ROOT), "id": (["uid=0(root)"], ROOT)})
        run = practica(cons, 'executa "whois example.com"\ntitol "2" "Dos"\nexecuta "id"')
        self.assertEqual(cons.ran, ["whois example.com", "id"])
        self.assertEqual((run.corregidas(), [f["i"] for f in run.failed]), ({}, [2]))
        self.assertNotIn(2, run.helped())

    def test_la_que_llega_tarde_a_medias_pasa_a_no_hecha(self):
        cmd = "echo 1 >> /tmp/f && gerp x /tmp/f"
        cons = Tarda({cmd: ([], ""), "ls /tmp": (["f"], ROOT)}, (["bash: gerp: command not found"], ROOT), 22)
        run = practica(cons, f'executa "{cmd}"\nexecuta "ls /tmp"', setup=con_reloj(cons))
        self.assertEqual(cons.ran, [cmd, "ls /tmp"])
        f = next(f for f in run.failed if f["i"] == 2)
        self.assertIn("se quedó a medias", f["msg"])
        self.assertNotIn(2, run.done_steps)

    def test_la_espera_de_mas_solo_sin_nada_debajo(self):
        g = steps_term.TermSteps._grace_ok
        nada = {"found": True, "rows": [], "waiting": None}
        self.assertTrue(g("mkdri b", "executa", nada, False, False))
        self.assertFalse(g("top", "executa", nada, True, False))           # (se queda abierta)
        self.assertFalse(g("show run", "executa", nada, False, True))      # (Packet Tracer)
        self.assertFalse(g("mkdri b", "escriu", nada, False, False))       # (el paso siguiente contesta)
        self.assertFalse(g("mkdri b", "executa", dict(nada, found=False), False, False))
        self.assertFalse(g("mkdri b", "executa", dict(nada, rows=[{"text": "x"}]), False, False))
        self.assertFalse(g("mkdri b", "executa", dict(nada, waiting="prompt"), False, False))


# ---------------------------------------------------------------- encargo «preguntas»: decidir, nunca en silencio, y
# ninguna comprobación sin su orden

SOBRE = "cp: ¿sobrescribir 'b.txt'? (s/n)"


def con_tarjeta(answers, seen=None, act=None, wait=0):
    """`setup` de `practica`: contesta las tarjetas de decidir por orden con `answers` (y el nombre del alumno con «Alumne
    Prova»). `seen` apunta (texto, botones, renglones tecleados al salir, renglones tecleados al contestar); `act(run)`
    hace lo que haría la persona en la máquina antes de contestar; con `wait`, la tarjeta espera tantas vueltas antes de
    contestarse (para ver que mientras tanto no se teclea nada)."""
    answers = list(answers)

    def setup(run):
        real = run.idle

        def idle(secs):
            p = run.prompt
            if p and p.get("decidir") and not run._event.is_set():
                if not run.asked or run.asked[-1][2] is not p:
                    run.asked.append((p["kind"], p["text"], p))
                    run._dec_log = len(run.vms["s"].log) if "s" in run.vms else 0
                    run._dec_wait = wait
                if run._dec_wait > 0:
                    run._dec_wait -= 1
                    run.clock.sleep(secs)
                    return False
                if act:
                    act(run)
                if seen is not None:
                    seen.append((p["text"], p.get("options"), run._dec_log, len(run.vms["s"].log)))
                if answers:
                    run.answer(answers.pop(0))
                else:
                    run.stop()
                return True
            return real(secs)
        run.idle = idle
    return setup


class PreguntaDeRiesgoEsDeLaPersona(unittest.TestCase):
    """(encargo «preguntas», A) Una pregunta de riesgo que el guion no contesta es una decisión de la persona: su tarjeta,
    en los tres modos y en el Asistente; nada tecleado mientras espera; se teclea lo que elige."""

    def go(self, answers, onfail="auto", stages=None, code='executa "cp -i a.txt b.txt"\ntitol "2" "Dos"\nexecuta "id"',
           act=None, wait=0, more=None):
        cons = srv({"cp -i a.txt b.txt": stages or [(["copiando a.txt"], SOBRE), (["hecho"], ROOT)],
                    "id": (["uid=0(root)"], ROOT)})
        seen = []
        setup = con_tarjeta(answers, seen, act, wait)

        def both(run):
            setup(run)
            if more:
                more(run)
        run = practica(cons, code, onfail=onfail, setup=both)
        return run, cons, seen

    def test_sale_en_los_tres_modos_y_mientras_espera_no_se_teclea_nada(self):
        for onfail in ("ask", "auto", "ia"):
            for flow in (True, False):      # (False: el Asistente, `hazlo_tu`)
                with self.subTest(onfail=onfail, codigo=flow), \
                        mock.patch.object(steps_term.ai, "answer_question", lambda *a, **k: self.fail("la IA no contesta")):
                    run, cons, seen = self.go(["No (n)"], onfail, wait=3,
                                              more=None if flow else (lambda r: setattr(r, "hazlo_tu", False)))
                    self.assertEqual(len(seen), 1)
                    text, options, at_card, at_answer = seen[0]
                    self.assertEqual(options, ["Sí (s)", "No (n)", steps_term.CANCELAR, steps_term.YA_CONTESTADA])
                    self.assertEqual(at_card, at_answer)      # (nada mandado a la máquina mientras la tarjeta espera)
                    self.assertIn("«cp -i a.txt b.txt»", text)
                    self.assertIn(SOBRE, text)
                    self.assertIn("copiando a.txt", text)      # (lo de encima)
                    self.assertEqual(cons.ran, ["cp -i a.txt b.txt", "n", "id"])
                    self.assertEqual((run.status, run.failed), ("done", []))
                    self.assertIn(2, run.done_steps)      # (la orden ha terminado: el paso está hecho)
                    self.assertEqual([a for a in run.asked if a[0] in ("error", "espera")], [])

    def test_las_teclas_son_las_que_ensena_la_pregunta(self):
        for ask, label, key in (("Are you sure you want to continue connecting (yes/no)? Overwrite key", "Sí (yes)", "yes"),
                                ("Sobrescribir el archivo a.txt? [s/N]", "Sí (s)", "s"),
                                ("Overwrite existing file? [y/N]", "No (n)", "n")):
            run, cons, seen = self.go([label], stages=[([], ask), (["hecho"], ROOT)])
            self.assertIn(label, seen[0][1], ask)
            self.assertEqual(cons.ran[:2], ["cp -i a.txt b.txt", key], ask)

    def test_sin_teclas_a_la_vista_solo_cancelar_o_ya_contestada(self):
        run, cons, seen = self.go([steps_term.CANCELAR], stages=[([], "cp: ¿sobrescribir 'b.txt'?"), (["hecho"], ROOT)])
        self.assertEqual(seen[0][1], [steps_term.CANCELAR, steps_term.YA_CONTESTADA])

    def test_cancelar_es_ctrl_c_y_el_paso_queda_sin_hacer_sin_repetirse_ni_otro_camino(self):
        def no_ia(run):
            run.reescribir = run.ai_help = lambda *a, **k: self.fail("lo ha decidido la persona: ni IA ni otro camino")
        for onfail in ("auto", "ia", "ask"):
            run, cons, seen = self.go([steps_term.CANCELAR], onfail, more=no_ia)
            self.assertEqual(len(seen), 1, onfail)
            self.assertEqual((cons.ran, cons.keys), (["cp -i a.txt b.txt", "id"], ["ctrl+c"]), onfail)
            f = next(f for f in run.failed if f["i"] == 2)
            self.assertEqual((f["motivo"], f.get("porque"), f.get("otra_vez")),
                             ("orden_fallida", desatasco.PREGUNTA_SIN_RESPUESTA, None), onfail)
            self.assertIn("has elegido cancelarla", f["msg"], onfail)
            self.assertIn(4, run.done_steps, onfail)
            self.assertEqual([a for a in run.asked if a[0] == "error"], [], onfail)      # (ni otra tarjeta por lo mismo)

    def test_si_pregunta_otra_cosa_se_decide_desde_el_principio(self):
        # tras el «sí», una pregunta sin riesgo que propone algo (Intro, sola) y otra de riesgo (otra tarjeta)
        stages = [(["copiando a.txt"], SOBRE), ([], "Comentario del cambio []:"),
                  (["Quedan copias viejas"], "¿Borrar las copias viejas? [s/N]"), (["hecho"], ROOT)]
        run, cons, seen = self.go(["Sí (s)", "No (n)"], stages=stages)
        self.assertEqual(len(seen), 2)
        self.assertIn("¿Borrar las copias viejas? [s/N]", seen[1][0])
        self.assertEqual(cons.ran, ["cp -i a.txt b.txt", "s", "", "n", "id"])
        self.assertEqual(run.failed, [])

    def test_con_un_tope_si_dice_que_la_ha_contestado_y_no_es_verdad(self):
        # (remate) tras DECIDE_MAX tarjetas con la misma pregunta, el paso falla; el paso siguiente que necesita la
        # terminal vuelve a sacar la tarjeta (no falla en silencio): aquí la persona la cancela y sigue
        run, cons, seen = self.go([steps_term.YA_CONTESTADA] * steps_term.DECIDE_MAX + [steps_term.CANCELAR])
        self.assertEqual(len(seen), steps_term.DECIDE_MAX + 1)
        self.assertEqual((cons.ran, cons.keys), (["cp -i a.txt b.txt", "id"], ["ctrl+c"]))
        f = next(f for f in run.failed if f["i"] == 2)
        self.assertIn("sigue esperando la respuesta", f["msg"])
        self.assertEqual([f["i"] for f in run.failed], [2])
        self.assertIn(4, run.done_steps)
        self.assertEqual(len([n for n in notes(run) if "dices que la has contestado tú" in n]), steps_term.DECIDE_MAX)

    def test_ya_la_he_contestado_yo_vuelve_a_mirar_y_sigue(self):
        def persona(run):
            cons = run.vms["s"]
            cons.type("n")
            cons.enter()
        run, cons, seen = self.go([steps_term.YA_CONTESTADA], act=persona)
        self.assertEqual(len(seen), 1)
        self.assertEqual((cons.ran, run.failed), (["cp -i a.txt b.txt", "n", "id"], []))
        self.assertIn(2, run.done_steps)

    def test_si_la_terminal_cambia_mientras_decide_no_se_teclea_encima(self):
        def persona(run):      # (la contesta en la máquina y, además, pulsa «Sí»)
            cons = run.vms["s"]
            cons.type("n")
            cons.enter()
        run, cons, seen = self.go(["Sí (s)"], act=persona)
        self.assertEqual(cons.ran, ["cp -i a.txt b.txt", "n", "id"])
        self.assertEqual(typed(cons, "s"), 0)

    def test_nunca_para_una_contrasena(self):
        cons = srv({"gpg --gen-key": [(["Generando"], "Introduzca la frase secreta:"), (["hecho"], ROOT)]})
        with ready('executa "gpg --gen-key"', cons) as (run, go):
            run.onfail = "auto"
            errors = go()
        self.assertEqual(errors, [])
        self.assertEqual(decisiones(run), [])
        self.assertTrue([c for c in run.cards_seen if c["kind"] == "espera" and "contraseña" in c["text"]])
        self.assertEqual(cons.ran, ["gpg --gen-key"])      # (la escribe el alumno: la app no teclea nada)

    def test_la_sin_riesgo_que_propone_algo_se_sigue_contestando_sola(self):
        run, cons, seen = self.go([], stages=[(["Copiando"], "¿Quieres continuar? [S/n]"), (["hecho"], ROOT)])
        self.assertEqual((seen, cons.ran, run.failed), ([], ["cp -i a.txt b.txt", "", "id"], []))


class NuncaEsperandoEnSilencio(unittest.TestCase):
    """(encargo «preguntas», B) Una pregunta pendiente que no ha lanzado el paso de ahora (de un paso de antes o de otra
    vez que se usó la app) se trata igual: de riesgo, o de una orden que ya ha hecho cosas, su tarjeta; si no, Ctrl+C."""

    def pendiente(self, lines, ask, answers, onfail="auto"):
        cons = srv({"id": (["uid=0(root)"], ROOT)})
        cons.lines, cons.prompt = list(lines), ask
        cons.stages = [(["hecho"], ROOT)]
        seen = []
        run = practica(cons, 'terminal\nexecuta "id"', onfail=onfail, setup=con_tarjeta(answers, seen))
        return run, cons, seen

    def test_la_de_riesgo_de_otra_vez_saca_la_tarjeta_al_empezar(self):
        for onfail in ("auto", "ask"):
            run, cons, seen = self.pendiente([f"{ROOT} cp -i a.txt b.txt"], SOBRE, ["No (n)"], onfail)
            self.assertEqual(len(seen), 1, onfail)
            self.assertIn("cp -i a.txt b.txt", seen[0][0])
            self.assertEqual((cons.ran, cons.keys), (["n", "id"], []), onfail)
            self.assertEqual(run.failed, [], onfail)

    def test_cancelar_desde_la_tarjeta_de_antes_corta_y_sigue(self):
        run, cons, seen = self.pendiente([f"{ROOT} cp -i a.txt b.txt"], SOBRE, [steps_term.CANCELAR])
        self.assertEqual((cons.ran, cons.keys), (["id"], ["ctrl+c"]))
        self.assertEqual(run.failed, [])

    def test_la_sin_riesgo_que_no_habia_hecho_nada_se_corta_sola(self):
        run, cons, seen = self.pendiente([f"{ROOT} adduser bob"], "¿Qué grupo quieres?", [])
        self.assertEqual((seen, cons.keys, cons.ran), ([], ["ctrl+c"], ["id"]))

    def test_la_sin_riesgo_de_una_orden_que_ya_hizo_cosas_es_de_la_persona(self):
        run, cons, seen = self.pendiente([f"{ROOT} adduser bob", "Añadiendo el usuario `bob' ..."], "¿Qué grupo quieres?",
                                         [steps_term.YA_CONTESTADA, steps_term.CANCELAR])
        self.assertEqual(len(seen), 2)      # («ya la he contestado» sin hacerlo: la misma tarjeta otra vez)
        self.assertEqual((cons.keys, cons.ran), (["ctrl+c"], ["id"]))

    def test_la_dejada_saca_la_misma_tarjeta_y_no_una_ristra_de_fallos(self):
        cons = srv({"id": (["uid=0(root)"], ROOT), "ls": (["a"], ROOT)})
        seen = []
        with ready('executa "id"\nexecuta "ls"', cons) as (run, go):
            run.onfail = "auto"
            con_tarjeta(["No (n)"], seen)(run)
            run.vms["s"] = cons
            run.i = 0
            run.step(run.steps[0])
            cons.lines.append(f"{ROOT} cp -i a.txt b.txt")
            cons.prompt, cons.stages = SOBRE, [(["hecho"], ROOT)]
            run.ts()["dejada"] = {"q": SOBRE, "cmd": "cp -i a.txt b.txt", "i": 0, "nada": False}
            run.i = 1
            run.step(run.steps[1])
        self.assertEqual(len(seen), 1)
        self.assertIn("cp -i a.txt b.txt", seen[0][0])
        self.assertEqual(cons.ran[-2:], ["n", "ls"])
        self.assertNotIn("dejada", run.ts())


class ComprobacionSinSuOrden(unittest.TestCase):
    """(encargo «preguntas», C y D) Una comprobación de la salida de la orden de antes no vale sin esa orden: si no se
    tecleó o no terminó, falla diciendo de qué paso depende (y espera o se repite con él); nunca pasa por lo que había
    en la pantalla de antes. Y el mensaje nombra la orden de la que depende."""

    def test_en_la_segunda_vuelta_no_pasa_por_el_texto_de_la_pantalla_vieja(self):
        # el caso real: la orden de la comprobación no se llega a teclear (la terminal sigue ocupada) y el texto que
        # busca está en la pantalla de antes. Antes salía HECHA en la segunda vuelta
        cons = srv({"echo a.txt; sleep 500": (["a.txt"], ""), "ls -la /tmp/d": (["a.txt"], ROOT)})
        run = practica(cons, 'executa "echo a.txt; sleep 500"\ntitol "2" "Dos"\nexecuta "ls -la /tmp/d"\n'
                             'ha_de_sortir "a.txt"')
        self.assertNotIn("ls -la /tmp/d", cons.ran)
        self.assertNotIn(5, run.done_steps)
        f = next(f for f in run.failed if f["i"] == 5)
        self.assertEqual((f["motivo"], f.get("porque")), ("sin_orden", desatasco.en_llano("sin_orden")))
        self.assertIn("depende del paso 5 («ls -la /tmp/d»)", f["msg"])

    def test_tras_una_orden_que_falla_nombra_esa_orden_y_no_la_de_antes(self):
        cons = srv({"mkdir /tmp/d": ([], ROOT), "cp -i a.txt b.txt": [(["copiando"], SOBRE), (["copiado-1"], ROOT)]})
        run = practica(cons, 'executa "mkdir /tmp/d"\nexecuta "cp -i a.txt b.txt"\nha_de_sortir "copiado-1"\n'
                             'titol "2" "Dos"\nexecuta "ls"', setup=con_tarjeta([steps_term.CANCELAR]))
        f = next(f for f in run.failed if f["i"] == 4)
        self.assertIn("«cp -i a.txt b.txt»", f["msg"])
        self.assertNotIn("mkdir", f["msg"])
        self.assertIn(6, run.done_steps)

    def test_llegeix_y_si_surt_tampoco_miran_la_pantalla_vieja(self):
        cons = srv({"echo 10.0.0.7": (["10.0.0.7"], ROOT), "cp -i a.txt b.txt": [([], SOBRE), (["10.0.0.9"], ROOT)],
                    "echo surt": (["surt"], ROOT)})
        run = practica(cons, 'executa "echo 10.0.0.7"\nexecuta "cp -i a.txt b.txt"\nllegeix "IP" "ip"\n'
                             'si_surt "10.0.0.7" executa "echo surt"', setup=con_tarjeta([steps_term.CANCELAR]))
        f = next(f for f in run.failed if f["i"] == 4)
        self.assertEqual(f["motivo"], "sin_orden")
        self.assertNotIn("IP", run.vars)
        self.assertNotIn("echo surt", cons.ran)

    def test_detras_de_pasos_que_no_teclean_sigue_valiendo(self):
        cons = srv({"ls /srv": (["web"], ROOT), "hostname -I": (["10.0.0.5"], ROOT)})
        run = practica(cons, 'executa "ls /srv"\ntitol "2" "Dos"\ntext "Se ve la carpeta"\nespera "1"\ncontext "x"\n'
                             'ha_de_sortir "web"\nexecuta "hostname -I"\ncaptura_vm "La IP"\nllegeix "IP" "ip"')
        self.assertEqual(run.failed, [])
        self.assertEqual(run.vars.get("IP"), "10.0.0.5")

    def test_la_de_otro_apartado_espera_con_su_orden_aparcada_y_sale_con_ella(self):
        # la orden no se puede teclear (la terminal sigue ocupada con otra cosa) y se deja para el final; su comprobación,
        # en el apartado siguiente, se deja con ella (no pasa por el «a.txt» viejo de la pantalla); al final la terminal
        # ya está libre: salen las dos
        cons = srv({"echo a.txt; sleep 500": (["a.txt"], ""), "ls -la /tmp/d": (["a.txt"], ROOT)})

        def setup(run):
            real = run.segunda_vuelta

            def vuelta():
                cons.lines.append("")      # (el «sleep» termina antes de la segunda vuelta)
                cons.prompt = ROOT
                return real()
            run.segunda_vuelta = vuelta
        run = practica(cons, 'executa "echo a.txt; sleep 500"\ntitol "2" "Dos"\nexecuta "ls -la /tmp/d"\n'
                             'titol "3" "Tres"\nha_de_sortir "a.txt"', setup=setup)
        self.assertTrue(said(run, "Paso 7: lo dejo para el final, junto con el paso 5"), [x["msg"] for x in run.log])
        self.assertIn("ls -la /tmp/d", cons.ran)
        self.assertEqual(run.failed, [])
        self.assertEqual({4, 6} - set(run.done_steps), set())


class CasoRealDeLaPreguntaDeRiesgo(unittest.TestCase):
    """(encargo «preguntas», E) La práctica B de la prueba real del 31-12, con una consola de 80 columnas en la que la
    orden larga ocupa dos renglones: UNA tarjeta y, tras «No» o «Cancelar», lo de detrás (listar, limpiar) HECHO. Y la A
    (una pregunta sin riesgo que propone algo): se contesta sola con Intro, sin tarjeta."""
    D = "/tmp/zz-prueba-1"
    READ = "read -p 'Sobrescribir el archivo a.txt? [s/N] ' r; echo 1274-odatsetnoc | rev"
    P = "usuario@servidor:~$"

    def code(self, read, check):
        d = self.D
        return (f'terminal\ntitol "1" "Preparar la carpeta"\nexecuta "mkdir -p {d} && echo hola > {d}/a.txt" 10\n'
                f'titol "2" "Una pregunta"\nexecuta "{read}" 20\nha_de_sortir "{check}" 5\ntitol "3" "Después"\n'
                f'executa "ls -la {d}" 10\nha_de_sortir "a.txt" 5\ntitol "4" "Limpiar"\n'
                f'executa "rm -rf {d} && echo limpio-1" 10\nha_de_sortir "limpio-1" 5')

    def cons(self, read, ask, out):
        d, p = self.D, self.P
        return Larga(prompt=p, name="Srv", answers={
            f"mkdir -p {d} && echo hola > {d}/a.txt": ([], p), read: [([], ask), ([out], p)],
            f"ls -la {d}": (["total 12", "-rw-rw-r-- 1 u u 5 dic 31 a.txt"], p), f"rm -rf {d} && echo limpio-1": (["limpio-1"], p)})

    def test_una_tarjeta_y_lo_de_detras_hecho(self):
        self.assertGreater(len(self.P + " " + self.READ), 80)
        for onfail in ("auto", "ia", "ask"):
            for answer in ("No (n)", steps_term.CANCELAR):
                with self.subTest(onfail=onfail, answer=answer):
                    cons, seen = self.cons(self.READ, "Sobrescribir el archivo a.txt? [s/N]", "contestado-4721"), []
                    with loop('vm s "Srv" "linux"\n' + self.code(self.READ, "contestado-4721"), {"Srv": cons},
                              answers=("Alumne Prova",), onfail=onfail) as run:
                        con_tarjeta([answer], seen)(run)
                        run._main()
                    self.assertEqual(run.status, "done")
                    self.assertEqual(len(seen), 1)
                    self.assertEqual([a for a in run.asked if a[0] in ("error", "espera")], [])
                    self.assertEqual(cons.ran.count(self.READ), 1)
                    self.assertEqual({8, 9, 11, 12} - set(run.done_steps), set())      # (listar y limpiar, hechos)
                    if answer == steps_term.CANCELAR:
                        self.assertEqual(sorted(f["i"] for f in run.failed), [5, 6])
                        self.assertIn("depende del paso 6", next(f for f in run.failed if f["i"] == 6)["msg"])
                    else:
                        self.assertEqual(run.failed, [])
                        self.assertIn("n", cons.ran)

    def test_la_pregunta_sin_riesgo_sigue_contestandose_sola(self):
        read = "read -p 'Quieres continuar? [S/n] ' r; echo 0274-somiuges | rev"
        cons, seen = self.cons(read, "Quieres continuar? [S/n]", "seguimos-4720"), []
        with loop('vm s "Srv" "linux"\n' + self.code(read, "seguimos-4720"), {"Srv": cons}, answers=("Alumne Prova",),
                  onfail="auto") as run:
            con_tarjeta([], seen)(run)
            run._main()
        self.assertEqual((run.status, run.failed, seen), ("done", [], []))
        self.assertEqual(cons.ran.count(""), 1)      # (un Intro)


class RemateDePreguntas(unittest.TestCase):
    """(encargo «preguntas», remate) Lo que encontraron los revisores: el tope de tarjetas, la pantalla que cambia mientras
    se decide, lo decidido que no se rehace por otro camino, las comprobaciones con pantalla vieja por otros caminos, la
    rama de Packet Tracer y las preguntas que el guion sí contesta (detrás de una captura)."""

    def test_muchas_preguntas_distintas_de_una_orden_no_llegan_al_tope(self):
        stages = [([], f"cp: ¿sobrescribir 'f{k}.txt'? (s/n)") for k in range(7)] + [(["hecho"], ROOT)]
        cons = srv({"cp -i *.txt dest/": stages, "ls": (["dest"], ROOT), "id": (["uid=0(root)"], ROOT),
                    "pwd": (["/root"], ROOT)})
        seen = []
        run = practica(cons, 'executa "cp -i *.txt dest/"\nexecuta "ls"\nexecuta "id"\nexecuta "pwd"',
                       setup=con_tarjeta(["No (n)"] * 7, seen))
        self.assertEqual(len(seen), 7)
        self.assertEqual(cons.ran, ["cp -i *.txt dest/"] + ["n"] * 7 + ["ls", "id", "pwd"])
        self.assertEqual(run.failed, [])
        # (y si las contesta ella en la máquina y pulsa «Ya la he contestado yo»: cada una es otra pregunta)
        def persona(run):
            c = run.vms["s"]
            c.type("n")
            c.enter()
        cons = srv({"cp -i *.txt dest/": list(stages), "ls": (["dest"], ROOT)})
        seen = []
        run = practica(cons, 'executa "cp -i *.txt dest/"\nexecuta "ls"',
                       setup=con_tarjeta([steps_term.YA_CONTESTADA] * 7, seen, act=persona))
        self.assertEqual(len(seen), 7)
        self.assertEqual((cons.ran[-1], run.failed), ("ls", []))

    def test_pendiente_al_empezar_si_la_contesta_en_la_maquina_no_se_teclea_encima(self):
        def persona(run):
            c = run.vms["s"]
            c.type("n")
            c.enter()
        cons = srv({"id": (["uid=0(root)"], ROOT)})
        cons.lines, cons.prompt, cons.stages = [f"{ROOT} cp -i a.txt b.txt"], SOBRE, [(["hecho"], ROOT)]
        for answer in ("Sí (s)", steps_term.CANCELAR):
            with self.subTest(answer=answer):
                c = srv({"id": (["uid=0(root)"], ROOT)})
                c.lines, c.prompt, c.stages = list(cons.lines), SOBRE, [(["hecho"], ROOT)]
                seen = []
                run = practica(c, 'terminal\nexecuta "id"', setup=con_tarjeta([answer], seen, act=persona))
                self.assertEqual(len(seen), 1)
                self.assertEqual((typed(c, "s"), c.keys, c.ran), (0, [], ["n", "id"]))
                self.assertEqual(run.failed, [])

    def test_cancelar_no_corta_lo_que_ya_corre_si_la_ha_contestado_en_la_maquina(self):
        def persona(run):
            c = run.vms["s"]
            c.type("n")
            c.enter()
        run, cons, seen = PreguntaDeRiesgoEsDeLaPersona.go(self, [steps_term.CANCELAR], act=persona)
        self.assertEqual((cons.keys, cons.ran, run.failed), ([], ["cp -i a.txt b.txt", "n", "id"], []))
        self.assertTrue([n for n in notes(run) if "La terminal ha cambiado mientras decidías: no mando Ctrl+C" in n])

    def test_lo_decidido_con_si_o_no_ni_la_ia_ni_otro_camino_ni_su_plan_b(self):
        cons = srv({"cp -i a.txt b.txt": [(["copiando"], SOBRE), (["cp: no se ha copiado"], ROOT)],
                    "cp -f a.txt b.txt": ([], ROOT), "ls": (["a.txt"], ROOT)})
        seen = []
        setup = con_tarjeta(["No (n)"], seen)

        def both(run):
            setup(run)
            real = run._done

            def done(cmd, *a, **k):
                out = real(cmd, *a, **k)
                if cmd.startswith("cp -i"):      # (la revisora dice que la orden ha salido mal)
                    run.fail_step("La copia no ha salido.", motivo="orden_fallida")
                return out
            run._done = done
            run.reescribir = run.ai_help = lambda *a, **k: self.fail("lo ha decidido la persona: ni IA ni otro camino")
        run = practica(cons, 'executa "cp -i a.txt b.txt"\nsi_falla executa "cp -f a.txt b.txt"\nexecuta "ls"', "ia", both)
        self.assertEqual(len(seen), 1)
        self.assertEqual(cons.ran, ["cp -i a.txt b.txt", "n", "ls"])
        self.assertEqual([f["i"] for f in run.failed], [2])
        self.assertTrue([n for n in notes(run) if "No hago el plan B del paso 3" in n])
        self.assertTrue([n for n in notes(run) if "has elegido «No (n)» y lo he tecleado" in n])

    def test_tras_cancelar_su_plan_b_no_corre(self):
        cons = srv({"cp -i a.txt b.txt": [(["copiando"], SOBRE), (["hecho"], ROOT)], "cp -f a.txt b.txt": ([], ROOT),
                    "ls": (["a.txt"], ROOT)})
        run = practica(cons, 'executa "cp -i a.txt b.txt"\nsi_falla executa "cp -f a.txt b.txt"\nexecuta "ls"',
                       setup=con_tarjeta([steps_term.CANCELAR]))
        self.assertEqual(cons.ran, ["cp -i a.txt b.txt", "ls"])
        self.assertTrue([n for n in notes(run) if "No hago el plan B del paso 3" in n])

    def test_espera_text_y_captura_vm_tampoco_pasan_por_la_pregunta_de_una_orden_cancelada(self):
        cons = srv({"cp -i a.txt b.txt": [(["copiando a.txt"], SOBRE), (["hecho"], ROOT)], "id": (["uid=0(root)"], ROOT)})
        run = practica(cons, 'executa "cp -i a.txt b.txt"\nespera_text "a.txt" 5\ncaptura_vm "a.txt" "Listado"\n'
                             'titol "2" "Dos"\nexecuta "id"', setup=con_tarjeta([steps_term.CANCELAR]))
        self.assertEqual(sorted(f["i"] for f in run.failed), [2, 3, 4])
        for k in (3, 4):
            f = next(f for f in run.failed if f["i"] == k)
            self.assertEqual(f["motivo"], "sin_orden")
            self.assertIn("depende del paso 3 («cp -i a.txt b.txt»)", f["msg"])
        self.assertIn(6, run.done_steps)

    def test_tras_la_respuesta_del_guion_que_no_sale_la_comprobacion_no_mira_la_pregunta(self):
        ask = "Sobrescribir el archivo a.txt? [s/N]"
        cons = srv({"mi-script": [([], ask), ([], ask)]})
        run = practica(cons, 'executa "mi-script"\nescriu "n"\nha_de_sortir "a.txt"')
        self.assertNotIn(4, run.done_steps)
        f = next(f for f in run.failed if f["i"] == 4)
        self.assertEqual(f["motivo"], "sin_orden")
        self.assertIn("depende del paso 3 («mi-script»)", f["msg"])
        self.assertIn("su pregunta del paso 4", f["msg"])

    def test_si_la_respuesta_del_guion_sale_bien_la_comprobacion_vale(self):
        ask = "Sobrescribir el archivo a.txt? [s/N]"
        cons = srv({"mi-script": [([], ask), (["a.txt sin tocar"], ROOT)]})
        run = practica(cons, 'executa "mi-script"\nha_de_sortir "Sobrescribir"\nescriu "n"\nha_de_sortir "sin tocar"')
        self.assertEqual(run.failed, [])
        self.assertEqual(cons.ran, ["mi-script", "n"])

    def test_la_pregunta_que_contesta_el_guion_detras_de_una_captura_no_es_de_la_persona(self):
        cons = srv({"cp -i a.txt b.txt": [([], SOBRE), (["hecho-9"], ROOT)]})
        seen = []
        run = practica(cons, 'executa "cp -i a.txt b.txt"\ncaptura_vm "La pregunta" "La pregunta"\nescriu "s"\n'
                             'ha_de_sortir "hecho-9"', setup=con_tarjeta([], seen))
        self.assertEqual(seen, [])
        self.assertEqual((cons.ran, run.failed), (["cp -i a.txt b.txt", "s"], []))

    def test_si_surt_tras_una_orden_cancelada_falla_con_su_motivo(self):
        cons = srv({"cp -i a.txt b.txt": [(["copiado-1"], SOBRE), (["hecho"], ROOT)], "echo surt": (["surt"], ROOT),
                    "id": (["uid=0(root)"], ROOT)})
        run = practica(cons, 'executa "cp -i a.txt b.txt"\nsi_surt "copiado-1" executa "echo surt"\ntitol "2" "Dos"\n'
                             'executa "id"', setup=con_tarjeta([steps_term.CANCELAR]))
        self.assertNotIn("echo surt", cons.ran)
        f = next(f for f in run.failed if f["i"] == 3)
        self.assertEqual(f["motivo"], "sin_orden")
        self.assertIn("depende del paso 3", f["msg"])
        self.assertIn(5, run.done_steps)

    def test_pendiente_sin_ver_su_orden_no_se_corta_sola(self):
        cons = srv({"id": (["uid=0(root)"], ROOT)})
        cons.lines = [f"{ROOT} adduser bob"] + [f"Copiando fichero {k} de 40 ..." for k in range(40)]
        cons.prompt, cons.stages = "¿Qué grupo quieres?", [(["hecho"], ROOT)]
        seen = []
        run = practica(cons, 'terminal\nexecuta "id"', setup=con_tarjeta([steps_term.CANCELAR], seen))
        self.assertEqual(len(seen), 1)
        self.assertEqual((cons.keys, cons.ran), (["ctrl+c"], ["id"]))
        self.assertTrue([n for n in notes(run) if n.startswith("Has cancelado")])
        self.assertEqual(run.failed, [])

    def test_pendiente_que_pide_un_secreto_va_por_la_tarjeta_de_la_contrasena(self):
        cons = srv({"id": (["uid=0(root)"], ROOT)})
        cons.lines, cons.prompt = [f"{ROOT} gpg --gen-key", "Generando"], "Introduzca la frase secreta:"
        cons.stages = [(["hecho"], ROOT)]
        with ready('terminal\nexecuta "id"', cons) as (run, go):
            run.onfail = "auto"
            errors = go()
        self.assertEqual(errors, [])
        self.assertEqual(decisiones(run), [])
        self.assertTrue([c for c in run.cards_seen if c["kind"] == "espera" and "contraseña" in c["text"]])

    def test_lo_dado_por_hecho_sin_teclear_su_orden_lo_dice_la_comprobacion(self):
        cons = srv({"ls /srv": (["web"], ROOT)})
        run = practica(cons, 'executa "ls /srv"\nha_de_sortir "web"', setup=lambda r: setattr(r, "skip", {2}))
        self.assertNotIn("ls /srv", cons.ran)
        f = next(f for f in run.failed if f["i"] == 3)
        self.assertIn("se ha dado por hecho sin teclear su orden", f["msg"])

    def test_packet_tracer_lo_que_borra_es_de_la_persona_y_lo_que_guarda_no(self):
        for onfail in ("ask", "auto", "ia"):
            cons = Consola(prompt="R1>", answers={
                "enable": lambda c, line: (setattr(c, "base", "R1#"), ([], "R1#"))[1],
                "delete flash:vlan.dat": [([], "Delete filename [vlan.dat]?"), (["Deleted"], "R1#")],
                "copy running-config startup-config": [([], "Destination filename [startup-config]?"),
                                                       (["Building configuration...", "[OK]"], "R1#")]})
            cons.host = True
            with ready('executa "enable"\nexecuta "delete flash:vlan.dat"\nexecuta "copy running-config startup-config"',
                       cons, vid="pc:R1") as (run, go):
                run.onfail = onfail
                cards = []
                run.ask = lambda kind, text, **k: (cards.append(k.get("options")), "Aceptar «vlan.dat» (Intro)")[1]
                start = run.clock.time()
                self.assertEqual(go(), [], onfail)
                self.assertLess(run.clock.time() - start, 12, onfail)      # (es una pregunta clara: sin esperar su tiempo)
            self.assertEqual(cards, [["Aceptar «vlan.dat» (Intro)", steps_term.CANCELAR, steps_term.YA_CONTESTADA]], onfail)
            self.assertEqual(cons.ran, ["enable", "delete flash:vlan.dat", "", "copy running-config startup-config", ""],
                             onfail)

