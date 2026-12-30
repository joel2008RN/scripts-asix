"""Pruebas de los pasos de ventana (`steps_gui.py`): buscar dentro de una ventana, preferir la de delante, hacer clic y
comprobar su efecto, rellenar campos, casillas, opciones e interruptores, abrir programas, esperas, capturas y cambio de sesión.

Las pantallas están fabricadas con PIL (la imagen) y con los textos que leería el lector; todo lo demás (`gui`, `ocr.find`,
`screen.state`, el motor) es el de verdad. Las esperas van con un reloj de mentira.

    .venv/bin/python -m unittest tests_steps_gui -v
"""
import testkit  # noqa: F401
import base64
import contextlib
import io
import unittest
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import core
import glyphs
import gui
import ocr
import report
import steps_gui
import term
import vm
from testkit import box, fake_run, fake_screen

FONT = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 14)
BLUE, DIM, WHITE = (30, 90, 160), (170, 170, 170), (255, 255, 255)


class Escena:
    """Una pantalla fabricada: la imagen y los textos que leería el lector."""
    count = 0

    def __init__(self, size=(900, 560), back=BLUE):
        Escena.count += 1
        self.img = Image.new("RGB", size, back)
        self.d = ImageDraw.Draw(self.img)
        self.d.point((0, 0), (Escena.count % 256, Escena.count // 256, 7))      # cada pantalla, una imagen distinta
        self.items = []

    def text(self, s, xy, fill=(0, 0, 0), h=None):
        """Escribe un texto; `h` es el alto que le daría el lector (un reloj enorme, un nombre en grande…)."""
        self.d.text(xy, s, font=FONT, fill=fill)
        x0, y0, x1, y1 = self.d.textbbox(xy, s, font=FONT)
        self.items.append({"text": s, "x": x0, "y": y0, "w": x1 - x0, "h": h or y1 - y0, "score": 0.95})
        return self

    def rect(self, xy, fill, outline=None):
        self.d.rectangle(xy, fill=fill, outline=outline)
        return self

    def field(self, xy, value=""):
        self.rect(xy, WHITE, (122, 122, 122))
        return self.text(value, (xy[0] + 6, xy[1] + 4)) if value else self

    def check(self, x, y, on):
        self.d.rectangle([x, y, x + 12, y + 12], fill=WHITE, outline=(51, 51, 51))
        if on:
            self.d.line([(x + 3, y + 6), (x + 5, y + 9), (x + 10, y + 3)], fill=(0, 0, 0), width=2)
        return self

    def radio(self, x, y, on):
        self.d.ellipse([x, y, x + 12, y + 12], fill=WHITE, outline=(51, 51, 51))
        if on:
            self.d.ellipse([x + 4, y + 4, x + 8, y + 8], fill=(0, 0, 0))
        return self

    def switch(self, x, y, on):
        self.d.rounded_rectangle([x, y, x + 45, y + 25], radius=13, fill=(228, 84, 32) if on else (190, 190, 190))
        left = x + 22 if on else x + 2
        self.d.ellipse([left, y + 2, left + 21, y + 23], fill=WHITE)
        return self

    @property
    def png(self):
        buf = io.BytesIO()
        self.img.save(buf, "PNG")
        return buf.getvalue()


def dialogo(user="", pwd="", conf="", check=False, radio=True, switch=True, back_text=True):
    """Una ventana atenuada con un diálogo delante: tres campos (Usuario, Contraseña y Confirmar contraseña), una casilla, una
    opción, un interruptor y el botón «Aceptar». Detrás, otro «Aceptar» más arriba."""
    e = Escena().rect([40, 30, 860, 520], DIM).rect([40, 30, 860, 70], (150, 150, 150)).text("Configuración", (60, 42))
    if back_text:
        e.text("Aceptar", (80, 100))
    e.rect([260, 130, 640, 440], WHITE).rect([260, 130, 640, 172], (245, 245, 245)).text("Propiedades", (400, 142))
    e.text("Usuario:", (280, 185)).field([460, 181, 620, 205], user)
    e.text("Contraseña:", (280, 225)).field([460, 221, 620, 245], pwd)
    e.text("Confirmar contraseña:", (280, 265)).field([460, 261, 620, 285], conf)
    e.check(280, 322, check).text("Recordar", (300, 320))
    e.radio(280, 352, radio).text("Manual", (300, 350))
    e.text("Conectado", (280, 385)).switch(480, 380, switch)
    return e.text("Aceptar", (300, 410))


def lleno(items, zone):
    return [it for it in items if zone is None or (zone[0] <= it["x"] + it["w"] / 2 <= zone[2] and zone[1] <= it["y"] + it["h"] / 2 <= zone[3])]


class Maquina:
    """Una VM de mentira que enseña pantallas fabricadas. `al(vm, qué)` dice a qué pantalla se pasa tras cada tecla, texto o
    clic (qué = ("click", x, y), ("key", "alt+f2"), ("type", "cmd"), ("enter",), ("scroll", n) o ("alumno",)). `late`: una
    pantalla que llega tarde, tras ese número de capturas."""

    def __init__(self, escenas, ahora, al=None, os="windows"):
        self.escenas, self.now, self.al, self.os, self.late, self.clock = escenas, ahora, al, os, None, None
        self.did, self.last_input, self.pointer, self.shots = [], None, None, 0
        self.name, self.layout, self.windows, self.state, self.ostype = "VM", "es", os == "windows", "running", "Windows10_64"

    def go(self, what):
        self.did.append(what)
        self.last_input = self.clock.now if self.clock else 0.0
        nxt = self.al(self, what) if self.al else None
        self.now = nxt or self.now

    def sent(self, kind=None):
        return [d for d in self.did if kind is None or d[0] == kind]

    def screenshot(self):
        self.shots += 1
        if self.late and self.shots >= self.late[1]:
            self.now, self.late = self.late[0], None
        return self.escenas[self.now].png

    size = lambda self: self.escenas[self.now].img.size  # noqa: E731
    os_kind = lambda self: self.os  # noqa: E731
    key = lambda self, combo: self.go(("key", combo.lower()))  # noqa: E731
    enter = lambda self: self.go(("enter",))  # noqa: E731
    click = lambda self, x, y, button=1, double=False: self.go(("click", int(x), int(y)) + ((button,) if button != 1 else ()))  # noqa: E731
    scroll = lambda self, x, y, n: self.go(("scroll", n))  # noqa: E731
    ready = lambda self: []  # noqa: E731
    close = release_keys = wake = lambda self: None  # noqa: E731

    def type(self, text, slow=False):
        self.go(("type", text))
        return []

    def move(self, x, y, buttons=0):
        self.pointer = (int(x), int(y))


@contextlib.contextmanager
def correr(codigo, maquina, onfail="auto"):
    """Un ejecutor con los pasos de `codigo` delante de la máquina, con reloj de mentira y leyendo los textos de las pantallas."""
    table = {e.png: e.items for e in maquina.escenas.values()}

    def read(png, zone=None, scale=None):
        if png not in table:      # una pantalla hecha durante la prueba
            table.update({e.png: e.items for e in maquina.escenas.values()})
        return lleno(table.get(png, []), zone)
    old = ocr.read, ocr.read_union, glyphs.console_text
    ocr.read, ocr.read_union, glyphs.console_text = read, (lambda png, zone=None: read(png, zone)), (lambda png: None)
    try:
        with testkit.clock() as c:
            run, _ = fake_run(codigo, {}, {}, onfail)
            maquina.clock = c
            run.vms["vm"], run.sleep = maquina, c.sleep
            run.marks, run.n, run.last_png, run.entries, run.outdir = [], 0, None, [], Path(testkit.TMP) / "caps"
            run.wait_student = lambda msg, check=None, extra=None: (run.asked.append(msg), maquina.go(("alumno",)))[0]
            yield run
    finally:
        ocr.read, ocr.read_union, glyphs.console_text = old


def paso(run, k=0):
    run.i = k
    run.step(run.steps[k])


def dentro(click, xy):
    return xy[0] <= click[1] <= xy[2] and xy[1] <= click[2] <= xy[3]


class Raton(unittest.TestCase):
    def test_el_raton_se_aparta_a_una_zona_vacia(self):
        import numpy as np
        rng = np.random.default_rng(1)
        img = rng.integers(0, 255, (800, 1280), dtype="uint8")      # todo lleno de cosas…
        img[280:360, 340:430] = 240                                   # …menos un hueco liso a la izquierda
        buf = io.BytesIO()
        Image.fromarray(img).save(buf, "PNG")
        x, y = gui.quiet_spot(buf.getvalue())
        self.assertTrue(340 < x < 430 and 280 < y < 360, (x, y))
        flat = io.BytesIO()
        Image.new("L", (1280, 800), 30).save(flat, "PNG")            # un fondo liso entero: se queda cerca del centro
        self.assertEqual(gui.quiet_spot(flat.getvalue()), (640, 496))

    def test_si_el_primero_no_reacciona_prueba_el_siguiente(self):
        # «Sistema» sale dos veces: arriba es un título (no hace nada) y abajo, el apartado de la lista
        screens = {"a": [box("Sistema", 400, 100, 80), box(" Sistema", 60, 700, 80)], "b": [box("Usuarios", 400, 100)]}
        run, m = fake_run('clic_text "Sistema"', screens, {("a", "clic  Sistema"): "b"})
        with fake_screen(screens):
            run.step(run.steps[0])
        # el primero se pulsa dos veces (la segunda tras volver a buscarlo y seguir en el mismo sitio) y luego el segundo
        self.assertEqual((m.now, m.did), ("b", ["clic Sistema", "clic Sistema", "clic  Sistema"]))
        self.assertIn("2.º", run.notes[-1]["msg"])
        run, m = fake_run('clic_text "Sistema" "1"', screens, {("a", "clic  Sistema"): "b"})      # si el paso dice cuál, se respeta
        with fake_screen(screens):
            run.step(run.steps[0])
        self.assertEqual(m.now, "a")

    def test_a9_si_el_clic_lo_pidio_la_ia_lo_de_varias_veces_es_interno_y_no_pide_cambiar_el_paso(self):
        # (R7, caso real) «"Configuracion" sale varias veces… indica cuál en el paso (clic_text "Configuracion" "2")» salió
        # en la tarjeta por un clic que había pedido la IA: el alumno no ha escrito ese paso
        screens = {"a": [box("Sistema", 400, 100, 80), box(" Sistema", 60, 700, 80)], "b": [box("Usuarios", 400, 100)]}
        run, m = fake_run('clic_text "Sistema"', screens, {("a", "clic  Sistema"): "b"}, "ia")
        run.by_ai = True
        with fake_screen(screens):
            run.step(run.steps[0])
        run.by_ai = False
        self.assertEqual(m.now, "b")
        self.assertEqual(run.notes, [])      # nada en «Avisos para repasar»
        inside = [e["msg"] for e in run.log if e["kind"] == "ia"]
        self.assertIn("«Sistema» sale varias veces: el primero no hacía nada y he pulsado el 2.º, que sí.", inside)
        self.assertFalse([t for t in inside if "indica cuál" in t])

    def test_a9_clic_sin_efecto_de_la_ia_es_interno_y_el_del_guion_no(self):
        # (MPR-6) cada clic de prueba de la IA que no cambia nada dejaba «He hecho clic pero la pantalla no ha cambiado.»
        screens = {"a": [box("Uno", 300, 200, 80), box("Dos", 300, 300, 80)]}
        for by_ai, notes in ((True, []), (False, ["He hecho clic pero la pantalla no ha cambiado."])):
            run, m = fake_run('clic_text "Uno"', screens, {}, "ia")
            run.by_ai = by_ai
            with fake_screen(screens), testkit.clock() as c:
                run.sleep = c.sleep
                run.step(run.steps[0])
            run.by_ai = False
            self.assertEqual([n["msg"] for n in run.notes], notes, by_ai)
            self.assertEqual(any(e["kind"] == "ia" and "no ha cambiado" in e["msg"] for e in run.log), by_ai)

    def test_mpr12_lo_parecido_ya_pulsado_no_es_no_encuentro(self):
        # (ADDENDA-2 J) «Red de SSH» y «Red de casa» (aciertos flojos de «Red») ya se pulsaron en este paso y abrieron un
        # diálogo que no tocaba: los dos siguen a la vista, así que nunca «No encuentro el texto «Red»». Es un fallo normal
        # (no `Vetoed`): el «Red» bueno puede estar más abajo en la lista y la escalera tiene que seguir buscándolo
        screens = {"a": [box("Ajustes", 60, 60, 120), box("Red de SSH", 300, 330, 150), box("Red de casa", 300, 400, 150)]}
        run, m = fake_run('clic_text "Red"', screens, {}, "ia")
        run.avoid = {0: [{"x": None, "line": ocr.fold("Red de SSH")}, {"x": None, "line": ocr.fold("Red de casa")}]}
        run._rect = {"first": {"what": "el diálogo «Shell segura»"}}
        with fake_screen(screens), testkit.clock() as c:
            run.sleep = c.sleep
            with self.assertRaises(vm.VMError) as err:
                run.step(run.steps[0])
        self.assertNotIsInstance(err.exception, core.Vetoed)
        self.assertEqual(str(err.exception), "Lo que veo parecido a «Red» ya lo pulsé y abrió el diálogo «Shell segura»: no lo "
                                             "vuelvo a pulsar.")
        self.assertEqual(m.did, [])      # y no se ha vuelto a pulsar nada

    def test_clic_doble_clic_clic_dret_y_mou_no_se_confunden(self):
        # los cuatro pasos los hace el mismo código: lo que cambia es el nombre del paso
        run, m = fake_run('clic "50" "25"\ndoble_clic "50" "25"\nclic_dret "50" "25"\nmou "10" "10"', {"a": []}, {})
        done = []
        run.click = lambda x, y, button=1, double=False, quiet=False: done.append(("clic", x, y, button, double))
        m.move = lambda x, y, buttons=0: done.append(("mou", x, y))
        for i, st in enumerate(run.steps):
            run.i = i
            run.step(st)
        self.assertEqual(done, [("clic", 500, 200, 1, False), ("clic", 500, 200, 1, True), ("clic", 500, 200, 2, False),
                                ("mou", 100, 80)])

    def test_un_boton_de_ventana_va_por_teclado_y_los_demas_iconos_se_buscan(self):
        run, m = fake_run('clic_icona "X de tancar"\nclic_icona "X de tancar" "dalt"\ndoble_clic_icona "X de tancar"\n'
                          'clic_dret_icona "Paperera"', {"a": []}, {})
        done = []
        run.park = lambda: None
        run.guard = lambda: {"items": [], "png": b""}
        run._front = lambda lk: {"box": (0, 0, 800, 600), "title": "Bloc de notas"}      # hay una ventana delante (R7)
        run.find_icon = lambda desc, zone="": done.append((desc, zone)) or (30, 40)
        run.click = lambda x, y, button=1, double=False, quiet=False: done.append((x, y, button, double))
        for i, st in enumerate(run.steps):
            run.i = i
            run.step(st)
        self.assertEqual(m.did, ["tecla alt+f4"])      # solo el clic sencillo y sin zona es «cerrar la ventana de delante»
        self.assertEqual(done, [("X de tancar", "dalt"), (30, 40, 1, False), ("X de tancar", ""), (30, 40, 1, True),
                                ("Paperera", ""), (30, 40, 2, False)])


class Buscar(unittest.TestCase):
    def test_prefiere_la_ventana_de_delante_aunque_el_otro_texto_salga_antes(self):
        e = {"a": dialogo()}
        m = Maquina(e, "a")
        with correr('clic_text "Aceptar"', m) as run:
            paso(run)
        self.assertTrue(dentro(m.sent("click")[0], (290, 405, 360, 435)), m.sent("click"))      # el del diálogo, no el de y=100

    def test_dins_busca_solo_en_su_ventana_y_si_no_la_ve_falla_con_su_nombre(self):
        e = Escena().rect([20, 30, 440, 520], DIM).rect([20, 30, 440, 70], (150, 150, 150)).text("Ventana A", (40, 42))
        e.text("Aceptar", (60, 300)).rect([460, 30, 880, 520], DIM).rect([460, 30, 880, 70], (150, 150, 150)).text("Ventana B", (480, 42))
        e.text("Aceptar", (500, 400))
        m = Maquina({"a": e}, "a")
        with correr('clic_text "Aceptar"\ndins "Ventana B" clic_text "Aceptar"\ndins "Otra cosa" clic_text "Aceptar"', m) as run:
            paso(run, 0)
            run.win = None
            self.assertTrue(dentro(m.sent("click")[0], (50, 290, 130, 320)))      # sin dins: el primero en el orden de lectura
            run.step(run.steps[1])
            self.assertTrue(dentro(m.sent("click")[-1], (490, 390, 580, 420)), m.sent("click"))
            with self.assertRaises(vm.VMError) as err:
                run.step(run.steps[2])
        self.assertIn("No veo la ventana «Otra cosa»", str(err.exception))

    def test_una_etiqueta_que_no_esta_falla_con_un_mensaje_claro(self):
        m = Maquina({"a": dialogo()}, "a")
        with correr('clic_text "Siguiente"', m) as run:
            with self.assertRaises(vm.VMError) as err:
                paso(run)
        self.assertIn("No encuentro el texto «Siguiente»", str(err.exception))
        self.assertEqual(m.sent("click"), [])

    def test_no_hace_clic_en_una_palabra_suelta_dentro_de_una_frase(self):
        """Configuración desplazada: no se ve el apartado «Red», solo el «red» de «Acceso a la red por SSH». Para mirar
        vale; para hacer clic no: falla diciendo dónde la ha visto, sin pulsar nada."""
        e = Escena().rect([40, 30, 860, 520], WHITE).text("Configuración", (60, 42)).text("Shell segura", (300, 200))
        e.text("Acceso a la red por SSH", (300, 222)).text("Uso compartido de escritorio", (300, 280))
        m = Maquina({"a": e}, "a", os="linux")
        with correr('clic_text "Red"\nmarca "Red"\nespera_text "Red" "5"', m) as run:
            with self.assertRaises(vm.VMError) as err:
                paso(run, 0)
            self.assertIn("«Acceso a la red por SSH»", str(err.exception))
            self.assertIn("no hago clic", str(err.exception))
            with self.assertRaises(vm.VMError) as err:
                paso(run, 1)
            self.assertIn("«Acceso a la red por SSH»", str(err.exception))
            paso(run, 2)                                     # mirar sí vale
        self.assertEqual(m.sent("click"), [])
        # los casos buenos siguen igual: «Aceptar» al principio de «Aceptar y continuar», y el «Red» suelto antes que la frase
        e2 = Escena().rect([40, 30, 860, 520], WHITE).text("Acceso a la red por SSH", (300, 150)).text("Red", (60, 300))
        e2.text("Aceptar y continuar", (300, 400))
        m = Maquina({"a": e2}, "a", lambda vm_, what: "b" if what[0] == "click" else None, os="linux")
        m.escenas["b"] = Escena()
        with correr('clic_text "Red"\nclic_text "Aceptar"', m) as run:
            paso(run, 0)
            m.now = "a"
            paso(run, 1)
        self.assertTrue(dentro(m.sent("click")[0], (55, 295, 95, 320)), m.sent("click"))
        self.assertTrue(dentro(m.sent("click")[1], (295, 395, 470, 420)), m.sent("click"))

    def test_un_clic_sin_efecto_se_repite_una_vez_y_si_la_pantalla_solo_tardo_no(self):
        m = Maquina({"a": dialogo(back_text=False), "b": dialogo(back_text=False).text("Hecho", (300, 300))}, "a")
        with correr('clic_text "Aceptar"', m) as run:
            paso(run)
        self.assertEqual(len(m.sent("click")), 2)      # no pasó nada: tras volver a mirar sigue en su sitio, un clic más
        self.assertIn("no ha cambiado", run.notes[-1]["msg"])
        m = Maquina({"a": dialogo(back_text=False), "b": dialogo(back_text=False).text("Hecho", (300, 300))}, "a")
        m.late = ("b", 14)      # la pantalla reacciona cuando ya se había dejado de mirar
        with correr('clic_text "Aceptar"', m) as run:
            paso(run)
        self.assertEqual(len(m.sent("click")), 1)
        self.assertEqual(run.notes, [])

    def test_con_un_programa_lento_la_fila_resaltada_basta_y_no_se_repite_el_clic(self):
        """(M89) Configuración de Ubuntu de verdad: el clic en «Shell segura» solo deja la fila resaltada en gris muy claro
        y el diálogo sale a los 8 s. Un segundo clic se quedaría en cola y caería DENTRO del diálogo: un solo clic."""
        def conf(fila=False):
            e = Escena().rect([40, 30, 860, 520], WHITE).text("Configuración", (60, 42))
            if fila:
                e.rect([280, 190, 700, 225], (238, 238, 242))
            return e.text("Shell segura", (300, 200)).text("Uso compartido de escritorio", (300, 280))
        dlg = Escena().rect([40, 30, 860, 520], DIM).rect([250, 120, 650, 420], WHITE).text("Acceso remoto", (300, 140))
        for tarda in (8, 30):      # y aunque tarde mucho: el clic ya hizo algo, no se repite
            m = Maquina({"a": conf(), "fila": conf(True), "dlg": dlg}, "a",
                        lambda vm_, what: ("fila" if vm_.now == "a" else None) if what[0] == "click" else None, os="linux")
            pulsado = []
            antes = m.screenshot

            def lenta(m=m, antes=antes, pulsado=pulsado):
                if m.now == "fila" and not pulsado:
                    pulsado.append(m.clock.now)
                if m.now == "fila" and m.clock.now - pulsado[0] >= tarda:
                    m.now = "dlg"
                return antes()
            m.screenshot = lenta
            with correr('clic_text "Shell segura"', m) as run:
                paso(run)
            self.assertEqual(len(m.sent("click")), 1, (tarda, m.sent("click")))
            self.assertFalse([n for n in run.notes if "no ha cambiado" in n["msg"]], tarda)

    def test_si_la_pantalla_reacciona_a_los_5_s_tampoco_se_repite(self):
        """(M89) Nada se ve en 4 s, pero el programa estaba atascado y el diálogo sale a los 5 s: antes de repetir se espera
        a ~6 s de quietud, y así el segundo clic no cae dentro del diálogo."""
        m = Maquina({"a": dialogo(back_text=False), "b": dialogo(back_text=False).text("Hecho", (300, 300))}, "a")
        hora = []
        antes = m.screenshot

        def lenta():
            if m.sent("click") and not hora:
                hora.append(m.clock.now)
            if hora and m.clock.now - hora[0] >= 5:
                m.now = "b"
            return antes()
        m.screenshot = lenta
        with correr('clic_text "Aceptar"', m) as run:
            paso(run)
        self.assertEqual(len(m.sent("click")), 1, m.sent("click"))
        self.assertEqual(run.notes, [])

    def test_clic_prop_hace_clic_junto_al_texto(self):
        m = Maquina({"a": dialogo()}, "a", lambda vm_, what: "b" if what[0] == "click" else None)
        m.escenas["b"] = dialogo(check=True)
        with correr('clic_prop "Recordar" "esquerra" "30"', m) as run:
            paso(run)
        x, y = m.sent("click")[0][1:]
        self.assertTrue(abs(x - 270) <= 40 and abs(y - 329) <= 10, (x, y))      # a la izquierda del texto


class Campos(unittest.TestCase):
    def maquina(self, **esto):
        e = {"a": dialogo(), "b": dialogo(**esto)}
        return Maquina(e, "a", lambda vm_, what: "b" if what[0] == "type" else None)

    def test_contrasena_no_va_a_confirmar_contrasena(self):
        m = self.maquina(pwd="secreto1")
        with correr('omple "Contraseña" "secreto1"', m) as run:
            paso(run)
        clics = m.sent("click")
        self.assertEqual(len(clics), 1)
        self.assertTrue(dentro(clics[0], (460, 221, 620, 245)), clics)      # el campo de la primera, no el de debajo
        self.assertEqual(m.sent("type"), [("type", "secreto1")])
        self.assertEqual(run.notes, [])

    def test_confirmar_contrasena_se_pide_por_su_nombre(self):
        m = self.maquina(conf="secreto1")
        with correr('omple "Confirmar contraseña" "secreto1"', m) as run:
            paso(run)
        self.assertTrue(dentro(m.sent("click")[0], (460, 261, 620, 285)), m.sent("click"))

    def test_lo_escrito_se_comprueba_leyendo_el_campo(self):
        m = self.maquina(user="pepe")
        with correr('omple "Usuario" "pepe"', m) as run:
            paso(run)
        self.assertEqual((len(m.sent("type")), run.notes), (1, []))
        m = self.maquina(user="otra cosa")      # lo que sale no es lo escrito: se repite despacio una vez y luego falla
        with correr('omple "Usuario" "pepe"', m) as run:
            with self.assertRaises(vm.VMError) as err:
                paso(run)
        self.assertEqual(len(m.sent("type")), 2)
        self.assertIn("el campo dice «otra cosa»", str(err.exception))

    def test_si_no_hay_campo_junto_a_la_etiqueta_falla_sin_hacer_clic(self):
        m = self.maquina()
        with correr('omple "Recordar" "x"', m) as run:
            with self.assertRaises(vm.VMError) as err:
                paso(run)
        self.assertIn("No veo dónde escribir junto a «Recordar»", str(err.exception))
        self.assertEqual(m.sent("click") + m.sent("type"), [])

    def test_un_valor_de_ip_en_un_campo_normal_se_escribe_tal_cual(self):
        m = self.maquina(user="10.0.0.5")
        with correr('omple "Usuario" "10.0.0.5"', m) as run:
            paso(run)
        self.assertEqual(m.sent("type"), [("type", "10.0.0.5")])      # no es el control de cuatro casillas: nada de puntos aparte


class Casillas(unittest.TestCase):
    def prueba(self, linea, antes, despues=None, bloqueada=False):
        """Una máquina con la casilla / opción / interruptor como diga `antes`; al hacer clic pasa a `despues`."""
        e = {"a": dialogo(**antes), "b": dialogo(**(despues or antes))}
        m = Maquina(e, "a", lambda vm_, what: None if bloqueada or what[0] != "click" else "b")
        with correr(linea, m) as run:
            try:
                paso(run)
                err = None
            except vm.VMError as ex:
                err = str(ex)
        return m, run, err

    def test_la_casilla_se_pulsa_una_vez_y_si_ya_esta_como_se_pide_no_se_toca(self):
        m, run, err = self.prueba('marca "Recordar"', {"check": False}, {"check": True})
        self.assertEqual((len(m.sent("click")), err), (1, None))
        self.assertTrue(dentro(m.sent("click")[0], (278, 320, 296, 338)), m.sent("click"))
        m, run, err = self.prueba('marca "Recordar"', {"check": True})
        self.assertEqual(m.sent("click"), [])
        self.assertTrue(any("ya estaba marcada" in x["msg"] for x in run.log))
        m, run, err = self.prueba('desmarca "Recordar"', {"check": True}, {"check": False})
        self.assertEqual(len(m.sent("click")), 1)

    def test_una_casilla_bloqueada_falla_y_no_se_pulsa_dos_veces(self):
        m, run, err = self.prueba('marca "Recordar"', {"check": False}, bloqueada=True)
        self.assertEqual(len(m.sent("click")), 1)
        self.assertIn("sigue desmarcada", err)

    def test_una_opcion_elegida_no_se_toca_y_no_se_puede_desmarcar(self):
        m, run, err = self.prueba('marca "Manual"', {"radio": True})
        self.assertEqual((m.sent("click"), err), ([], None))
        m, run, err = self.prueba('desmarca "Manual"', {"radio": True})
        self.assertEqual(m.sent("click"), [])
        self.assertIn("no se puede desmarcar", err)
        m, run, err = self.prueba('marca "Manual"', {"radio": False}, {"radio": True})
        self.assertEqual((len(m.sent("click")), err), (1, None))

    def test_un_interruptor_se_apaga_con_un_clic_en_su_pastilla(self):
        m, run, err = self.prueba('desmarca "Conectado"', {"switch": True}, {"switch": False})
        self.assertEqual((len(m.sent("click")), err), (1, None))
        self.assertTrue(dentro(m.sent("click")[0], (480, 380, 526, 406)), m.sent("click"))

    def test_sin_nada_que_marcar_junto_a_la_etiqueta_falla(self):
        m, run, err = self.prueba('marca "Contraseña:"', {})
        self.assertEqual(m.sent("click"), [])
        self.assertIn("No veo ninguna casilla", err)

    def test_marca_cella_busca_el_cruce_de_la_fila_y_la_columna(self):
        def rejilla(on):
            e = Escena(back=WHITE).text("Permitir", (400, 40)).text("Denegar", (520, 40)).text("Cambiar", (60, 100))
            e.check(406, 102, on).check(526, 102, False)
            return e
        m = Maquina({"a": rejilla(False), "b": rejilla(True)}, "a", lambda vm_, what: "b" if what[0] == "click" else None)
        with correr('marca_cella "Cambiar" "Permitir"', m) as run:
            paso(run)
        self.assertEqual(len(m.sent("click")), 1)
        self.assertTrue(dentro(m.sent("click")[0], (400, 96, 424, 120)), m.sent("click"))


class Abrir(unittest.TestCase):
    def windows(self, linea, uac=True):
        run_dlg = Escena(back=(30, 90, 160)).rect([100, 300, 480, 420], (240, 240, 240)).text("Ejecutar", (120, 310))
        run_dlg.text("Abrir:", (110, 360))
        desk = Escena().text("Papelera", (20, 20))
        shown = Escena(back=(0, 0, 0)).rect([60, 40, 840, 500], WHITE).text("Administrador: Símbolo del sistema", (80, 50))
        dim = Escena(back=(20, 20, 20)).rect([200, 150, 700, 400], (240, 240, 240))
        for t, p in (("Control de cuentas de usuario", (240, 160)), ("Quieres permitir que esta aplicacion haga", (230, 200)),
                     ("cambios en el dispositivo?", (230, 225)), ("Procesador de comandos de Windows", (230, 260)),
                     ("Editor comprobado:MicrosoftWindows", (230, 290)), ("Mostrar mas detalles", (230, 320)),
                     ("Sí", (330, 370)), ("No", (500, 370))):
            dim.text(t, p)

        def al(vm_, what):
            if what == ("key", "super+r"):
                return "run"
            if what == ("key", "ctrl+shift+enter"):
                return "uac" if uac else "ok"
            if what == ("enter",):
                return "ok"
            if what[0] == "click" and vm_.now == "uac":
                return "ok"
        return Maquina({"desk": desk, "run": run_dlg, "uac": dim, "ok": shown}, "desk", al)

    def test_obre_admin_acepta_el_aviso_de_administrador_y_espera_a_ver_la_ventana(self):
        m = self.windows("")
        with correr('obre_admin "cmd" "Administrador"', m) as run:
            paso(run)
        self.assertEqual([d for d in m.sent() if d[0] != "click"], [("key", "super+r"), ("type", "cmd"), ("key", "ctrl+shift+enter")])
        self.assertEqual(len(m.sent("click")), 1)
        self.assertTrue(any("He aceptado el aviso de administrador" in n["msg"] for n in run.notes), run.notes)
        self.assertEqual(m.now, "ok")

    def test_obre_no_teclea_si_no_sale_el_cuadro_de_ejecutar(self):
        m = Maquina({"desk": Escena().text("Papelera", (20, 20))}, "desk")
        with correr('obre "lusrmgr.msc"', m) as run:
            with self.assertRaises(vm.VMError) as err:
                paso(run)
        self.assertIn("«Ejecutar»", str(err.exception))
        self.assertEqual(m.sent("type"), [])

    def test_si_su_ventana_ya_esta_delante_no_abre_nada(self):
        # (hace falta su VENTANA delante; un texto suelto no basta: ver AbrirDeVerdad)
        cmd = Escena().rect([120, 60, 620, 360], (12, 12, 12)).rect([120, 30, 620, 60], WHITE).text("Administrador: Símbolo del sistema", (130, 36))
        m = Maquina({"a": cmd}, "a")
        with correr('obre "cmd" "Administrador"', m) as run:
            paso(run)
        self.assertEqual(m.sent(), [])

    def test_obre_con_un_programa_que_no_existe_lo_dice(self):
        err = Escena().rect([200, 200, 700, 400], WHITE).text("Windows no puede encontrar 'zzz'. Asegúrese de que ha escrito", (210, 220))
        m = self.windows("")
        m.escenas["ok"] = err
        with correr('obre "zzz"', m) as run:
            with self.assertRaises(core.NoRetry) as ex:
                paso(run)
        self.assertIn("Windows no encuentra «zzz»", str(ex.exception))

    def gnome(self, nombre="Configuración", web=False):
        desk = Escena(size=(1280, 800)).text("Terminal", (20, 20))
        altf2 = Escena(size=(1280, 800), back=(20, 20, 20)).rect([430, 320, 850, 470], WHITE).text("Ejecutar una orden", (551, 343)).text("Pulse Esc para cerrar", (461, 446))
        over = Escena(size=(1280, 800), back=(40, 40, 60))
        if web:      # lo que pasó de verdad: lo único que sale es buscar en la web con Firefox
            over.text("cambiar de usu", (525, 54)).text("Firefox", (224, 126)).text("Búsqueda por conexión Buscar «cambiar de usu» en la web", (397, 123))
        else:
            over.text("configur", (523, 53)).text("Configurac...", (556, 182)).text("Configurac...", (698, 182))
        done = Escena(size=(1280, 800)).text("Usuarios", (500, 200))

        def al(vm_, what):
            if what[0] == "type" and vm_.now == "altf2":      # lo tecleado sale en el campo del cuadro
                vm_.escenas["typed"] = Escena(size=(1280, 800), back=(20, 20, 20)).rect([430, 320, 850, 470], WHITE).text("Ejecutar una orden", (551, 343)).text(
                    what[1], (470, 390)).text("Pulse Esc para cerrar", (461, 446))
                return "typed"
            return {("key", "alt+f2"): "altf2", ("key", "super"): "over"}.get(what) or ("done" if what == ("enter",) and vm_.now in ("typed", "over") else None)
        return Maquina({"desk": desk, "altf2": altf2, "over": over, "done": done}, "desk", al, os="linux")

    def test_una_orden_en_gnome_va_por_alt_f2(self):
        m = self.gnome()
        with correr('obre "gnome-control-center users" "Usuarios"', m) as run:
            paso(run)
        self.assertEqual(m.sent(), [("key", "alt+f2"), ("type", "gnome-control-center users"), ("enter",)])

    def test_obre_abierto_en_otro_apartado_busca_en_su_ventana_y_no_lo_relanza(self):
        """Configuración se abre en el último apartado visitado, con la barra lateral desplazada: «Bluetooth» no se ve.
        No se vuelve a lanzar: se gira la rueda en su ventana (arriba y abajo) y, si no sale, se dice la verdad."""
        def config(lateral):
            e = Escena(size=(1280, 800), back=(20, 20, 20)).rect([200, 100, 1100, 700], WHITE).rect([200, 100, 450, 700], (235, 235, 235))
            e.text("Configuración", (220, 115)).text("Sistema", (740, 115))
            for k, t in enumerate(lateral):
                e.text(t, (220, 200 + 40 * k))
            return e
        for sale in (True, False):
            m = self.gnome()
            m.escenas.update(done=config(["Usuarios", "Sistema"]), arriba=config(["Red", "Bluetooth"] if sale else ["Ratón", "Teclado"]))
            old = m.al
            m.al = lambda vm_, what, old=old: ("arriba" if what[1] < 0 and what[2] < 450 and vm_.now == "done" else None) if what[0] == "scroll" else old(vm_, what)
            m.scroll = lambda x, y, n, m=m: m.go(("scroll", n, int(x)))
            with correr('obre "gnome-control-center" "Bluetooth"', m) as run:
                if sale:
                    paso(run)
                    self.assertEqual(m.now, "arriba")
                else:
                    with self.assertRaises(vm.VMError) as err:
                        paso(run)
                    self.assertIn("no veo «Bluetooth» en su ventana", str(err.exception))
                    self.assertNotIn("no existe", str(err.exception))
                    paso_again = len(m.sent("key"))
                    with self.assertRaises(vm.VMError):
                        paso(run)                            # el reintento: la ventana sigue delante, no se relanza
                    self.assertEqual(len(m.sent("key")), paso_again)
            self.assertEqual(m.sent("key"), [("key", "alt+f2")])
            self.assertTrue(m.sent("scroll"))

    def test_alt_f2_si_el_intro_se_pierde_lo_pulsa_otra_vez(self):
        # visto en una máquina: el cuadro se quedó con la orden bien escrita, sin error, y el Intro no hizo nada
        m = self.gnome()
        old = m.al
        lost = [1]

        def al(vm_, what):
            if what == ("enter",) and vm_.now == "typed" and lost:
                lost.pop()
                return None
            return old(vm_, what)
        m.al = al
        with correr('obre "gnome-control-center bluetooth" "Usuarios"', m) as run:
            paso(run)
        self.assertEqual(m.sent(), [("key", "alt+f2"), ("type", "gnome-control-center bluetooth"), ("enter",), ("enter",)])
        self.assertEqual(m.now, "done")

    def test_alt_f2_con_el_aviso_de_que_no_existe_no_insiste_y_guarda_la_foto(self):
        m = self.gnome()
        old = m.al

        def al(vm_, what):
            if what == ("enter",) and vm_.now == "typed":
                vm_.escenas["error"] = Escena(size=(1280, 800), back=(20, 20, 20)).rect([430, 320, 850, 470], WHITE).text("Ejecutar una orden", (551, 343)).text(
                    "zzzorden", (470, 390)).text("No existe el archivo o el directorio", (470, 415))
                return "error"
            if what == ("key", "escape"):
                return "desk"
            return old(vm_, what)
        m.al = al
        with correr('obre "zzzorden"', m) as run:
            with self.assertRaises(core.NoRetry) as err:
                paso(run)
            self.assertTrue((run.outdir / "fallo-paso-1-antes.png").exists())
        self.assertEqual(m.sent(), [("key", "alt+f2"), ("type", "zzzorden"), ("enter",), ("key", "escape")])
        self.assertIn("no existe", str(err.exception))

    def test_alt_f2_si_falta_una_letra_la_borra_y_la_teclea_otra_vez(self):
        m = self.gnome()
        old = m.al
        first = [1]

        def al(vm_, what):
            if what[0] == "type" and first:
                first.pop()
                return old(vm_, ("type", what[1].replace("-center", "-cente")))
            if what == ("key", "ctrl+a"):
                return "altf2"
            return old(vm_, what)
        m.al = al
        with correr('obre "gnome-control-center users" "Usuarios"', m) as run:
            paso(run)
        self.assertEqual(m.sent(), [("key", "alt+f2"), ("type", "gnome-control-center users"), ("key", "ctrl+a"),
                                    ("type", "gnome-control-center users"), ("enter",)])

    def test_alt_f2_en_xfce_abre_el_buscador_de_aplicaciones(self):
        desk = Escena(size=(1280, 800)).text("Terminal", (20, 20))
        finder = Escena(size=(1280, 800)).rect([400, 300, 880, 380], WHITE).text("Application Finder", (580, 305))
        done = Escena(size=(1280, 800)).text("Settings", (500, 200))

        def al(vm_, what):
            if what == ("key", "alt+f2"):
                return "finder"
            if what[0] == "type" and vm_.now == "finder":
                vm_.escenas["typed"] = Escena(size=(1280, 800)).rect([400, 300, 880, 380], WHITE).text(
                    "Application Finder", (580, 305)).text(what[1], (420, 345))
                return "typed"
            if what == ("enter",) and vm_.now == "typed":
                return "done"
        m = Maquina({"desk": desk, "finder": finder, "done": done}, "desk", al, os="linux")
        with correr('obre "xfce4-settings-manager" "Settings"', m) as run:
            paso(run)
        self.assertEqual(m.sent(), [("key", "alt+f2"), ("type", "xfce4-settings-manager"), ("enter",)])

    def test_win_r_si_el_intro_se_pierde_lo_pulsa_otra_vez(self):
        m = self.windows("")
        typed = Escena(back=(30, 90, 160)).rect([100, 300, 480, 420], (240, 240, 240)).text("Ejecutar", (120, 310))
        typed.text("Abrir:", (110, 360)).text("notepad", (170, 360))
        m.escenas["typed"] = typed
        old, lost = m.al, [1]

        def al(vm_, what):
            if what[0] == "type" and vm_.now == "run":
                return "typed"
            if what == ("enter",) and lost:
                lost.pop()
                return None
            return old(vm_, what)
        m.al = al
        with correr('obre "notepad" "Administrador"', m) as run:
            paso(run)
        self.assertEqual(m.sent(), [("key", "super+r"), ("type", "notepad"), ("enter",), ("enter",)])
        self.assertEqual(m.now, "ok")

    def test_un_nombre_en_gnome_va_por_el_buscador_y_comprueba_que_hay_un_programa(self):
        m = self.gnome()
        with correr('obre "Configuración" "Usuarios"', m) as run:
            paso(run)
        self.assertEqual(m.sent(), [("key", "super"), ("type", "Configuración"), ("enter",)])
        m = self.gnome(web=True)
        with correr('obre "cambiar de usuario"', m) as run:
            with self.assertRaises(core.NoRetry) as err:
                paso(run)
        self.assertEqual(m.sent(), [("key", "super"), ("type", "cambiar de usuario"), ("key", "escape"), ("key", "escape")])      # y ni Intro
        self.assertIn("no sale ningún programa", str(err.exception))


class Esperas(unittest.TestCase):
    def test_espera_no_text_pide_dos_miradas_seguidas_sin_el_texto(self):
        e = {"a": dialogo(), "b": dialogo(back_text=False), "c": Escena().text("Hecho", (100, 100))}
        m = Maquina(e, "a")
        m.late = ("c", 6)
        with correr('espera_no_text "Propiedades" "30"', m) as run:
            paso(run)
        self.assertEqual(m.now, "c")
        m = Maquina({"a": dialogo()}, "a")
        with correr('espera_no_text "Propiedades" "3"', m) as run:
            with self.assertRaises(vm.VMError) as err:
                paso(run)
        self.assertIn("sigue en la pantalla", str(err.exception))

    def test_espera_no_text_no_cuenta_la_orden_tecleada_en_la_terminal(self):
        """La ventana de zenity se cierra, pero su título sigue escrito en la orden que tecleó la app: eso no cuenta.
        El título de una ventana que nombra el archivo de la orden («notas.txt - gedit») sí cuenta."""
        def escena(ventana, linea, titulo):
            e = Escena(back=(20, 20, 20)).text(linea, (10, 20), fill=(230, 230, 230))
            return e.rect([300, 150, 700, 400], WHITE).text(titulo, (420, 160)) if ventana else e
        orden = "zenity --forms --title='Formulari de prova' &"
        m = Maquina({"a": escena(True, "alumne@srv01:~$ " + orden, "Formulari de prova"),
                     "b": escena(False, "alumne@srv01:~$ " + orden, "")}, "a", os="linux")
        m.late = ("b", 4)
        with correr(f'executa "{orden}"\nespera_no_text "Formulari de prova" "10"', m) as run:
            paso(run, 1)
        self.assertEqual(m.now, "b")
        m = Maquina({"a": escena(True, "alumne@srv01:~$ gedit notas.txt &", "notas.txt - gedit")}, "a", os="linux")
        with correr('executa "gedit notas.txt &"\nespera_no_text "notas.txt" "3"', m) as run:
            with self.assertRaises(vm.VMError):
                paso(run, 1)

    def test_roda_usa_una_lista_cerrada_de_direcciones(self):
        m = Maquina({"a": dialogo(), "b": dialogo(back_text=False)}, "a", lambda vm_, what: "b" if what[0] == "scroll" else None)
        with correr('roda "subir" "2"\nroda "avall" "4"\nroda "lateral"', m) as run:
            paso(run, 0)
            paso(run, 1)
            with self.assertRaises(vm.VMError):
                paso(run, 2)
        self.assertEqual(m.sent("scroll"), [("scroll", -2), ("scroll", 4)])      # «subir» sube, nunca baja

    def test_roda_fins_gira_hasta_ver_el_texto_y_falla_al_llegar_al_final(self):
        e = {"a": Escena().text("Uno", (50, 50)), "b": Escena().text("Dos", (50, 50)), "c": Escena().text("Objetivo", (50, 50))}
        pasos = {"a": "b", "b": "c"}
        m = Maquina(e, "a", lambda vm_, what: pasos.get(vm_.now) if what[0] == "scroll" else None)
        with correr('roda_fins "Objetivo"', m) as run:
            paso(run)
        self.assertEqual(len(m.sent("scroll")), 2)
        m = Maquina(e, "a", lambda vm_, what: pasos.get(vm_.now) if what[0] == "scroll" else None)
        with correr('roda_fins "Inexistente"', m) as run:
            with self.assertRaises(vm.VMError) as err:
                paso(run)
        self.assertIn("final de la lista", str(err.exception))

    def test_roda_fins_gira_donde_fue_el_ultimo_clic_y_luego_en_los_otros_paneles(self):
        """Configuración con barra lateral: tras pulsar «Sonido» (a la izquierda), «Sistema» está más abajo en la MISMA barra.
        Girar en el centro mueve el panel derecho; hay que girar donde fue el clic."""
        def escena(lateral, derecha):
            e = Escena().rect([40, 30, 860, 520], WHITE).rect([40, 30, 300, 520], (235, 235, 235))
            for k, t in enumerate(lateral):
                e.text(t, (60, 100 + 30 * k))
            return e.text(derecha, (400, 200))
        e = {"a": escena(["Pantallas", "Sonido"], "Volumen"), "a2": escena(["Pantallas", "Sonido"], "Micrófono"),
             "b": escena(["Sonido", "Sistema"], "Volumen"), "b2": escena(["Sonido", "Sistema"], "Micrófono")}

        def al(vm_, what):
            if what[0] != "scroll":
                return None
            if what[2] < 300:                                # la barra lateral
                return {"a": "b", "a2": "b2"}.get(vm_.now)
            return {"a": "a2", "b": "b2"}.get(vm_.now)       # el panel derecho (luego ya está al final)
        for last in ((100, 130), None):
            m = Maquina(e, "a", al, os="linux")
            m.scroll = lambda x, y, n, m=m: m.go(("scroll", n, int(x)))
            with correr('roda_fins "Sistema"', m) as run:
                run.last_point = last
                paso(run)
            self.assertIn(m.now, ("b", "b2"), (last, m.did))
            if last:
                self.assertEqual([d[2] for d in m.sent("scroll")], [100])      # directo a la barra, sin tocar el otro panel

    def test_espera_calma_acaba_con_pantallas_de_mentira(self):
        m = Maquina({"a": dialogo()}, "a")
        with correr('espera_calma "3"', m) as run:
            paso(run)


class Capturas(unittest.TestCase):
    def test_ressalta_recuadra_y_finestra_recorta_a_la_ventana_de_delante(self):
        m = Maquina({"a": dialogo()}, "a")
        with correr('ressalta "Recordar"\ncaptura_vm "El diálogo" "Diálogo" "finestra"\ncaptura_vm "Todo" "Todo"', m) as run:
            paso(run, 0)
            paso(run, 1)
            paso(run, 2)
        first, second = (Path(testkit.TMP) / "caps" / f"captura-{k}.png" for k in (1, 2))
        a, b = Image.open(first), Image.open(second)
        self.assertTrue(abs(a.width - 380) <= 20 and abs(a.height - 310) <= 20, a.size)      # solo el diálogo
        self.assertEqual(b.size, (900, 560))
        red = [p for p in a.convert("RGB").getdata() if p[0] > 200 and p[1] < 40 and p[2] < 40]
        self.assertGreater(len(red), 100)      # el recuadro rojo
        self.assertFalse([p for p in b.convert("RGB").getdata() if p[0] > 200 and p[1] < 40 and p[2] < 40])      # los recuadros valían para UNA captura
        self.assertEqual(run.marks, [])

    def test_una_captura_nunca_es_de_un_bloqueo(self):
        lock = Escena(back=(70, 70, 90)).text("kali", (400, 200)).text("Unlock", (500, 300)).text("Cancel", (400, 300)).text("Switch User", (300, 300))
        m = Maquina({"lock": lock, "a": dialogo()}, "lock", lambda vm_, what: "a" if what == ("alumno",) else None, os="linux")
        with correr('captura_vm "El diálogo" "Diálogo"', m) as run:
            paso(run)
        self.assertEqual(run.asked and m.sent(), [("alumno",)])      # esperó al alumno antes de capturar
        self.assertEqual(m.now, "a")

    def test_un_recuadro_que_no_se_encuentra_se_avisa(self):
        m = Maquina({"a": dialogo()}, "a")
        with correr('ressalta "Texto inexistente"\ncaptura_vm "x" "y"', m) as run:
            paso(run, 0)
            paso(run, 1)
        self.assertTrue(any("Texto inexistente" in n["msg"] for n in run.notes))


class CapturaRepetida(unittest.TestCase):
    """HR-4: «La captura N es igual que la anterior: puede que el paso de en medio no hiciera nada» solo cuando entre las
    dos capturas hay un paso que ACTÚA; si solo hay títulos, textos o comprobaciones, la segunda repite la primera por el
    código: una nota suave en el registro, que no es un aviso ni cuenta como duda."""

    AVISO, SUAVE = "es igual que la anterior", "repite la anterior"

    def correr_todo(self, codigo):
        m = Maquina({"a": dialogo()}, "a")      # (la pantalla no cambia nunca)
        with correr(codigo, m) as run:
            for k in range(len(run.steps)):
                paso(run, k)
        avisos = [n["msg"] for n in run.notes if self.AVISO in n["msg"]]
        suaves = [x["msg"] for x in run.log if self.SUAVE in x["msg"]]
        return run, avisos, suaves

    def test_el_caso_real_sin_paso_en_medio(self):
        run, avisos, suaves = self.correr_todo('titol "1" "Uno"\ncaptura_vm "La ventana" "Al final del 1"\n'
                                               'titol "2" "Dos"\ncontext "Se ve igual."\ncaptura_vm "La ventana" "Sola en el 2"')
        self.assertEqual(run.n, 2)
        self.assertEqual(avisos, [])
        self.assertEqual(suaves, ["La captura 2 repite la anterior."])
        self.assertEqual(getattr(run, "dudosos", None) or [], [])

    def test_solo_comprobaciones_en_medio(self):
        for medio in ('espera_text "Propiedades"', 'espera_no_text "Inexistente"', 'espera_calma',
                      'text "Explico la ventana."\nespera "1"'):
            with self.subTest(medio=medio):
                run, avisos, suaves = self.correr_todo(f'captura_vm "A" "a"\n{medio}\ncaptura_vm "B" "b"')
                self.assertEqual(avisos, [])
                self.assertEqual(len(suaves), 1)

    def test_con_un_paso_que_actua_en_medio_sigue_el_aviso(self):
        for medio in ('clic_text "Recordar"', 'titol "2" "Dos"\nclic_text "Manual"\ncontext "c"'):
            with self.subTest(medio=medio):
                run, avisos, suaves = self.correr_todo(f'captura_vm "A" "a"\n{medio}\ncaptura_vm "B" "b"')
                self.assertEqual(avisos, ["La captura 2 es igual que la anterior: puede que el paso de en medio no hiciera "
                                          "nada."])
                self.assertEqual(suaves, [])


class Sesion(unittest.TestCase):
    def inicio(self, mensaje="", campo=False, elegido="adminanna"):
        """El inicio de sesión de Windows: la lista de usuarios a la izquierda y el elegido en grande con su campo."""
        e = Escena(size=(1280, 800), back=(30, 60, 100))
        for k, name in enumerate(("Anna", "adminanna", "MariaFont")):
            e.text(name, (120, 300 + 60 * k))
        e.text(elegido, (600, 300), h=45).text("Contraseña", (600, 380))
        if campo:
            e.field([590, 410, 900, 440])
        return e.text(mensaje, (500, 500)) if mensaje else e

    def maquina(self, bien=True):
        desk = Escena(size=(1280, 800)).text("Papelera", (20, 20))
        runw = Escena(size=(1280, 800)).rect([100, 600, 480, 700], (240, 240, 240)).text("Ejecutar", (120, 610)).text("Abrir:", (110, 650))
        curtain = Escena(size=(1280, 800), back=(60, 70, 110)).text("8:24", (600, 300), h=90)
        work = Escena(size=(1280, 800)).text("Papelera", (20, 20)).text("12:35", (1200, 770))
        escenas = {"desk": desk, "run": runw, "curtain": curtain, "lista": self.inicio(), "picked": self.inicio(campo=True),
                   "work": work, "bad": self.inicio("La contraseña es incorrecta. Inténtalo de nuevo.")}

        def al(vm_, what):
            if what == ("key", "super+r"):
                return "run"
            if what == ("enter",) and vm_.now == "run":
                return "curtain"
            if what[0] == "click" and vm_.now == "curtain":
                return "lista"
            if what[0] == "click" and vm_.now == "lista":
                return "picked"
            if what == ("enter",) and vm_.now == "picked":
                return "work" if bien else "bad"
        return Maquina(escenas, "desk", al)

    def test_sessio_desconecta_busca_el_usuario_con_texto_estricto_y_escribe_la_contrasena(self):
        m = self.maquina()
        with correr('sessio "adminanna" "Clau-prova1"', m) as run:
            paso(run)
        self.assertEqual(m.sent("type"), [("type", "tsdiscon"), ("type", "Clau-prova1")])
        clic = m.sent("click")[-2]      # el último antes del campo: el de la lista, en «adminanna» y no en «Anna»
        self.assertTrue(abs(clic[2] - 360) <= 20 and clic[1] < 500, m.sent("click"))
        self.assertEqual(m.now, "work")

    def test_sessio_hace_un_solo_intento_si_la_contrasena_no_sirve(self):
        m = self.maquina(bien=False)
        with correr('sessio "adminanna" "Clau-mala"', m) as run:
            with self.assertRaises(vm.VMError) as err:
                paso(run)
        self.assertEqual(m.sent("type"), [("type", "tsdiscon"), ("type", "Clau-mala")])      # ni un segundo intento
        self.assertIn("un solo intento", str(err.exception))
        self.assertNotIn("Clau-mala", str(err.exception))

    def test_sessio_no_vale_para_la_cuenta_del_alumno(self):
        m = self.maquina()
        with correr('sessio "Anna" "lo-que-sea"', m) as run:
            run.card = lambda vid=None: {"user": "Anna"}
            with self.assertRaises(vm.VMError) as err:
                paso(run)
        self.assertIn("es tu cuenta", str(err.exception))
        self.assertEqual(m.sent(), [])

    def test_sessio_si_el_clic_no_cambia_de_usuario_no_teclea_la_contrasena(self):
        # la máquina va cargada y el clic en la lista se pierde: sigue elegida la cuenta del alumno
        m = self.maquina()
        m.escenas["lista"] = m.escenas["picked"] = self.inicio(campo=True, elegido="Anna")
        with correr('sessio "adminanna" "Clau-prova1"', m) as run:
            with self.assertRaises(core.NoRetry) as err:
                paso(run)
        self.assertEqual(m.sent("type"), [("type", "tsdiscon")])      # la contraseña no se ha tecleado en ningún sitio
        self.assertNotIn(("enter",), m.did[m.did.index(("type", "tsdiscon")) + 2:])
        self.assertIn("adminanna", str(err.exception))

    def test_sessio_alumne_cierra_la_sesion_y_espera_al_alumno_con_su_usuario_elegido(self):
        m = self.maquina()
        with correr("sessio_alumne", m) as run:
            run.card = lambda vid=None: {"user": "Anna"}
            paso(run)
        self.assertEqual(m.sent("type"), [("type", "logoff")])
        self.assertEqual(len(run.asked), 1)      # esperó a que el alumno escribiera su contraseña
        self.assertNotIn(("type", "lo-que-sea"), m.sent())

    def test_sessio_en_linux_sin_el_menu_esperado_no_hace_clics_a_ciegas(self):
        desk = Escena(size=(1280, 800)).text("Terminal", (20, 20))
        m = Maquina({"a": desk}, "a", os="linux")
        with correr('sessio "pepe" "clau"', m) as run:
            with self.assertRaises(core.NoRetry) as err:
                paso(run)
        self.assertIn("pulsa «Ya lo he hecho yo, seguir»", str(err.exception))      # el botón que sí tiene la tarjeta de error
        self.assertNotIn("Continuar", str(err.exception))
        self.assertEqual(m.sent("type"), [])
        self.assertEqual(m.sent("key")[-2:], [("key", "escape"), ("key", "escape")])
        self.assertEqual(len(m.sent("click")), 1)      # solo el clic de abrir el menú, arriba a la derecha


def escritorio():
    """Un escritorio de Linux con los rótulos de sus iconos («Home», «File System», «Trash») y sin ventanas."""
    e = Escena(size=(1000, 700), back=(40, 70, 130))
    return e.text("Home", (30, 110)).text("File System", (14, 170)).text("Trash", (30, 230))


def con_terminal(e):
    """La terminal de la app delante, a la derecha del escritorio, con su indicador libre."""
    e.rect([300, 40, 980, 70], WHITE).text("alumne@srv01: ~", (560, 47))
    return e.rect([300, 70, 980, 660], (12, 12, 12)).text("alumne@srv01:~$", (310, 80), fill=(200, 200, 200))


def con_thunar(e):
    """El gestor de archivos delante de la terminal: título «Home - Thunar» y su barra lateral."""
    e.rect([340, 100, 900, 600], (235, 235, 235)).rect([340, 100, 900, 128], (250, 250, 250)).text("Home - Thunar", (570, 106))
    return e.text("Home", (350, 150)).text("Desktop", (350, 180)).text("Trash", (350, 210)).text("network", (500, 150))


def lanzador(escenas, ahora, abre):
    """Una máquina Linux en la que Alt+F2 saca el cuadro «Ejecutar una orden» y el Intro pasa a la pantalla `abre` (la de
    antes si el programa no llega a abrirse)."""
    escenas = dict(escenas, altf2=Escena(size=escenas[ahora].img.size, back=(20, 20, 20)).rect([300, 250, 700, 400], WHITE)
                   .text("Ejecutar una orden", (420, 270)))
    start = [ahora]

    def al(vm_, what):
        if what == ("key", "alt+f2"):
            start[0] = vm_.now
            return "altf2"
        if what[0] == "type" and vm_.now == "altf2":
            vm_.escenas["typed"] = Escena(size=escenas[ahora].img.size, back=(20, 20, 20)).rect([300, 250, 700, 400], WHITE).text(
                "Ejecutar una orden", (420, 270)).text(what[1], (330, 320))
            return "typed"
        if what == ("enter",) and vm_.now == "typed":
            return abre or start[0]
    return Maquina(escenas, ahora, al, os="linux")


@contextlib.contextmanager
def correr_pasos(codigo, maquina):
    """`correr` con lo que el motor apunta entre pasos (qué orden no se abrió, qué pasos se han hecho)."""
    with correr(codigo, maquina) as run:
        run._dead = run._ended = None
        run.done_steps = []
        yield run


class AbrirDeVerdad(unittest.TestCase):
    """`obre` da un programa por abierto solo si ve SU ventana (M61), las teclas no van a la terminal cuando tocaba una
    ventana (M62) y la rueda gira encima de las listas, no en la raya entre la barra lateral y el panel (M52)."""

    def test_un_rotulo_del_escritorio_no_es_el_programa_abierto(self):
        m = lanzador({"term": con_terminal(escritorio()), "thunar": con_thunar(con_terminal(escritorio()))}, "term", "thunar")
        with correr_pasos('obre "thunar" "Thunar|Home|Carpeta personal"', m) as run:
            paso(run)
        self.assertEqual(m.sent()[:2], [("key", "alt+f2"), ("type", "thunar")])      # «Home» del escritorio no cuenta: se lanza
        self.assertEqual(m.now, "thunar")
        self.assertFalse(any("ya" in n["msg"] and "no abro" in n["msg"] for n in run.notes + run.log if isinstance(n, dict)))

    def test_si_no_se_abre_el_rotulo_de_antes_no_lo_da_por_bueno(self):
        m = lanzador({"term": con_terminal(escritorio())}, "term", None)
        with correr_pasos('obre "thunar" "Thunar|Home|Carpeta personal"', m) as run:
            with self.assertRaises(vm.VMError) as err:
                paso(run)
        self.assertIn("no veo", str(err.exception))

    def test_con_su_ventana_delante_no_lo_abre_otra_vez(self):
        m = lanzador({"thunar": con_thunar(con_terminal(escritorio()))}, "thunar", None)
        with correr_pasos('obre "thunar" "Thunar|Home"', m) as run:
            paso(run)
        self.assertEqual(m.sent(), [])
        cmd = Escena().rect([120, 60, 620, 360], (12, 12, 12)).rect([120, 30, 620, 60], WHITE).text("Administrador: Símbolo del sistema", (130, 36))
        m = Maquina({"a": cmd}, "a")
        with correr_pasos('obre "cmd" "Administrador"', m) as run:      # lo que se abre ES una terminal: su título vale
            paso(run)
        self.assertEqual(m.sent(), [])

    def test_lo_esperado_escrito_fuera_de_una_ventana_no_evita_abrirlo(self):
        m = Maquina({"a": Escena().text("Administrador: Símbolo del sistema", (80, 50))}, "a")
        with correr_pasos('obre "cmd" "Administrador"', m) as run:
            with self.assertRaises(vm.VMError):
                paso(run)      # (en esta máquina de mentira no sale el cuadro «Ejecutar»)
        self.assertEqual(m.sent()[0], ("key", "super+r"))

    def test_tras_un_obre_que_no_abrio_nada_no_se_teclea_en_la_terminal(self):
        m = lanzador({"term": con_terminal(escritorio())}, "term", None)
        with correr_pasos('obre "thunar" "Thunar"\ntecla "ctrl+l"\ntecleja "/etc/network"\ntecla "Return"', m) as run:
            with self.assertRaises(vm.VMError):
                paso(run, 0)
            for k in (1, 2, 3):
                paso(run, k)
        self.assertEqual(m.sent("type"), [("type", "thunar")])
        self.assertNotIn(("key", "ctrl+l"), m.sent())
        self.assertNotIn(("key", "return"), m.sent())
        self.assertTrue(any("thunar" in n["msg"] and "no se abrió" in n["msg"] for n in run.notes), run.notes)

    def test_tras_un_obre_bueno_si_se_teclea(self):
        m = lanzador({"term": con_terminal(escritorio()), "thunar": con_thunar(con_terminal(escritorio()))}, "term", "thunar")
        with correr_pasos('obre "thunar" "Thunar"\ntecleja "/etc/network"', m) as run:
            paso(run, 0)
            paso(run, 1)
        self.assertEqual(m.sent("type")[-1], ("type", "/etc/network"))

    def test_si_alumno_lo_abrio_a_mano_tras_el_fallo_si_se_teclea(self):
        m = lanzador({"term": con_terminal(escritorio()), "thunar": con_thunar(con_terminal(escritorio()))}, "term", None)
        with correr_pasos('obre "thunar" "Thunar"\ntecleja "/etc/network"', m) as run:
            with self.assertRaises(vm.VMError):
                paso(run, 0)
            m.now = "thunar"      # «Ya lo he hecho yo, seguir»
            paso(run, 1)
        self.assertEqual(m.sent("type")[-1], ("type", "/etc/network"))

    def test_si_delante_esta_la_terminal_y_no_la_ventana_no_teclea(self):
        m = lanzador({"term": con_terminal(escritorio()), "thunar": con_thunar(con_terminal(escritorio()))}, "term", "thunar")
        with correr_pasos('obre "thunar" "Thunar"\ntecleja "/etc/network"\ntecla "alt+tab"', m) as run:
            paso(run, 0)
            m.now = "term"      # la ventana se ha cerrado (o ha perdido el teclado): delante, la terminal
            with self.assertRaises(vm.VMError) as err:
                paso(run, 1)
            paso(run, 2)
        self.assertIn("Delante está la terminal", str(err.exception))
        self.assertNotIn(("type", "/etc/network"), m.sent())
        self.assertEqual(m.sent()[-1], ("key", "alt+tab"))      # moverse entre ventanas sí

    def test_las_teclas_de_la_terminal_van_a_la_terminal(self):
        m = Maquina({"term": con_terminal(escritorio())}, "term", os="linux")
        with correr_pasos('terminal\ntecla "ctrl+c"', m) as run:
            paso(run, 1)
        self.assertEqual(m.sent(), [("key", "ctrl+c")])

    @staticmethod
    def configuracion(lateral, panel=("Región e idioma", "Fecha y hora", "Usuarios", "Escritorio remoto", "Shell segura")):
        """Configuración de GNOME (184,97→1162,735) con la barra lateral estrecha a la izquierda (hasta x=428)."""
        e = Escena(size=(1280, 800), back=(30, 30, 30)).rect([184, 97, 1162, 735], (250, 250, 250)).rect([184, 97, 428, 735], (235, 235, 235))
        e.text("Configuración", (196, 110)).text("Sistema", (740, 110))
        for k, t in enumerate(lateral):
            e.text(t, (228, 170 + 40 * k))
        for k, t in enumerate(panel):
            e.text(t, (556, 170 + 40 * k))
        return e

    def test_la_rueda_gira_encima_de_la_lista_y_no_en_la_raya(self):
        """Lo visto en Ubuntu: Configuración se abre con la barra lateral bajada. Girar a un cuarto del ancho (x=428) cae en
        la raya entre la barra y el panel y no mueve nada: hay que girar encima de los renglones de la barra."""
        bajada = self.configuracion(["Aplicaciones", "Notificaciones", "Buscar", "Compartir", "Bienestar", "Sistema"])
        arriba = self.configuracion(["Red", "Bluetooth", "Pantallas", "Sonido", "Energía", "Monitores"])
        m = lanzador({"desk": Escena(size=(1280, 800)).text("Terminal", (20, 20)), "bajada": bajada, "arriba": arriba}, "desk", "bajada")
        old = m.al
        m.al = lambda vm_, what: (("arriba" if what[1] < 0 and 190 < what[2] < 420 and vm_.now == "bajada" else None)
                                  if what[0] == "scroll" else old(vm_, what))
        m.scroll = lambda x, y, n: m.go(("scroll", n, int(x)))
        with correr_pasos('obre "gnome-control-center" "Bluetooth"', m) as run:
            paso(run)
        self.assertEqual(m.now, "arriba")
        first = m.sent("scroll")[0]
        self.assertTrue(190 < first[2] < 420 and first[1] < 0, m.sent("scroll"))      # encima de la barra, primero hacia arriba

    def test_si_la_rueda_no_mueve_nada_prueba_un_poco_mas_adentro(self):
        bajada = self.configuracion(["Aplicaciones", "Notificaciones", "Buscar", "Compartir", "Bienestar", "Sistema"])
        arriba = self.configuracion(["Red", "Bluetooth", "Pantallas", "Sonido", "Energía", "Monitores"])
        m = Maquina({"bajada": bajada, "arriba": arriba}, "bajada", os="linux")
        m.al = lambda vm_, what: "arriba" if what[0] == "scroll" and 280 <= what[2] < 420 and what[1] < 0 else None
        m.scroll = lambda x, y, n: m.go(("scroll", n, int(x)))
        with correr_pasos('roda_fins "Bluetooth" "amunt"', m) as run:
            paso(run)
        self.assertEqual(m.now, "arriba")
        xs = [d[2] for d in m.sent("scroll")]
        self.assertEqual(xs[1] - xs[0], 30, xs)      # el primero no movió nada: 30 px más adentro, en la misma lista



DARK, LIGHT = (20, 20, 20), (230, 230, 230)


class Lector:
    """El lector exacto de mentira de una terminal (el `glyphs.Reader` que ya conoce la letra): lee `rows` tal cual."""

    def __init__(self, rows, x0=10, cw=8):
        self.rows, self.x0, self.cw = rows, x0, cw

    knows = lambda self, png, box: True  # noqa: E731
    read = lambda self, png, box: [dict(r) for r in self.rows]  # noqa: E731
    grid = lambda self, png, box: {"cw": self.cw, "ch": 18, "x0": self.x0, "y0": 0, "cols": 100, "rows": 20}  # noqa: E731


def renglon(escena, k=-1, unknown=0, text=None):
    """El renglón del lector exacto donde la escena escribió su texto `k` (con otro texto si se dice)."""
    it = escena.items[k]
    return {"text": text if text is not None else it["text"], "x": it["x"], "y": it["y"] - 2, "h": it["h"] + 4, "unknown": unknown}


def con_lector(run, lector, box=(0, 0, 900, 300)):
    ts = run.ts()
    ts["box"], ts["reader"], ts["tty"] = box, lector, False


class TerminalExacta(unittest.TestCase):
    """M41b: `espera_text`, `si_veu` y `espera_no_text` leen la terminal de la app con sus letras aprendidas."""

    def escena(self):
        e = Escena(back=DARK).text("alumne@srv01:~$ ip -4 addr show eth0", (10, 20), fill=LIGHT)
        e.text("inet 192.168.1.18/24 brd 192.168.1.255", (10, 44), fill=LIGHT)
        lector = Lector([renglon(e, 0), renglon(e, 1)])
        e.items[1] = dict(e.items[1], text="inet 192.168.1.10/24 brd 192.168.1.255")      # el lector general confunde 8 y 0
        return e, lector

    def test_la_terminal_se_lee_con_sus_letras_y_no_con_el_lector_general(self):
        e, lector = self.escena()
        m = Maquina({"a": e}, "a", os="linux")
        with correr('espera_text "192.168.1.18" "3"\nespera_text "192.168.1.10" "2"\nespera_no_text "192.168.1.10" "5"', m) as run:
            con_lector(run, lector)
            paso(run, 0)                                     # lo que de verdad pone
            with self.assertRaises(vm.VMError):
                paso(run, 1)                                 # lo que leía mal el lector general ya no sale
            paso(run, 2)
            self.assertFalse(run.cond_ok({"c": "veu", "ct": "192.168.1.10"}))
            self.assertTrue(run.cond_ok({"c": "veu", "ct": "192.168.1.18"}))
        self.assertEqual(m.sent(), [])

    def test_sin_lector_o_con_letras_desconocidas_manda_el_lector_general(self):
        e, lector = self.escena()
        m = Maquina({"a": e}, "a", os="linux")
        with correr('espera_text "192.168.1.10" "2"', m) as run:
            paso(run)                                        # sin terminal localizada: como antes
            lector.rows[1] = renglon(e, 1, unknown=2, text="inet 192.168.1.\ufffd\ufffd/24 brd 192.168.1.255")
            con_lector(run, lector)
            run._looks.clear()
            paso(run)                                        # ese renglón no lo lee entero: queda lo del lector general

    def test_los_clics_siguen_con_el_lector_general(self):
        e, lector = self.escena()
        m = Maquina({"a": e}, "a", os="linux")
        with correr('clic_text "192.168.1.10"', m) as run:
            con_lector(run, lector)
            paso(run)
        self.assertTrue(m.sent("click"))      # pulsa donde el lector general lo ve (los clics no cambian)


class OrdenLarga(unittest.TestCase):
    """M24b: la orden tecleada que no cabe en un renglón tampoco cuenta en su segundo renglón."""

    def escena(self, ventana, renglones):
        e = Escena(back=DARK)
        for k, r in enumerate(renglones):
            e.text(r, (10, 20 + 18 * k), fill=LIGHT)
        return e.rect([300, 150, 700, 400], WHITE).text("Formulari de prova", (420, 160)) if ventana else e

    def test_el_texto_en_el_segundo_renglon_de_la_orden_no_cuenta(self):
        orden = "zenity --info --width=400 --text='Hola alumne' --title='Formulari de prova' &"
        lineas = ["alumne@srv01:~$ zenity --info --width=400 --text='Hola alumne' --ti", "tle='Formulari de prova' &"]
        m = Maquina({"a": self.escena(True, lineas), "b": self.escena(False, lineas)}, "a", os="linux")
        m.late = ("b", 4)
        with correr(f'executa "{orden}"\nespera_no_text "Formulari de prova" "10"', m) as run:
            paso(run, 1)
        self.assertEqual(m.now, "b")

    def test_la_salida_de_debajo_de_una_orden_corta_si_cuenta(self):
        lineas = ["alumne@srv01:~$ echo 'Formulari de prova'", "Formulari de prova"]
        m = Maquina({"a": self.escena(False, lineas)}, "a", os="linux")
        with correr('executa "echo \'Formulari de prova\'"\nespera_no_text "Formulari de prova" "3"', m) as run:
            with self.assertRaises(vm.VMError):
                paso(run, 1)


class CerrarVentana(unittest.TestCase):
    """R7: «Tancar» se hace con Alt+F4 solo si hay una ventana delante (en el escritorio abriría «Apagar»)."""

    def test_sin_ventana_delante_no_pulsa_alt_f4(self):
        m = Maquina({"a": Escena().text("Papelera de reciclaje", (20, 80))}, "a")
        with correr('clic_icona "Tancar"', m) as run:
            paso(run)
        self.assertEqual(m.sent("key"), [])
        self.assertIn("no pulso alt+F4", run.notes[-1]["msg"])

    def test_con_ventana_delante_si(self):
        m = Maquina({"a": dialogo()}, "a")
        with correr('clic_icona "Tancar"', m) as run:
            paso(run)
        self.assertEqual(m.sent("key"), [("key", "alt+f4")])

    def test_con_dins_hace_falta_esa_ventana(self):
        m = Maquina({"a": dialogo()}, "a")
        with correr('dins "Otra ventana" clic_icona "Tancar"', m) as run:
            paso(run)
        self.assertEqual(m.sent("key"), [])
        self.assertIn("«Otra ventana»", run.notes[-1]["msg"])


class CapturaEnElPC(unittest.TestCase):
    """HR-18: en este ordenador la «máquina» es la propia ventana del aparato: la captura ya es solo esa ventana y el aviso
    «No distingo la ventana de delante» (pensado para las máquinas virtuales) asustaba sin ser verdad."""

    AVISO = "No distingo la ventana de delante"

    def escenas(self):
        """Tres pantallas en las que no hay ninguna ventana «de delante» que distinguir: lisa con un texto, solo texto y
        una consola oscura a pantalla completa."""
        return [Escena().text("Router0", (60, 40)), Escena(back=(255, 255, 255)).text("Physical  Config  CLI", (20, 10)),
                Escena(back=(10, 10, 10)).text("Router#", (20, 20), fill=(220, 220, 220))]

    def captura(self, escena, donde, crop="finestra"):
        m = Maquina({"a": escena}, "a")
        with correr(f'captura_vm "La ventana" "Ventana" "{crop}"', m) as run:
            if donde != "vm":
                run.cur, run.vms = donde, {donde: m}
            paso(run)
            with Image.open(Path(testkit.TMP) / "caps" / f"captura-{run.n}.png") as got:
                return [n["msg"] for n in run.notes], got.size, escena.img.size

    def test_en_el_pc_no_sale_el_aviso_y_la_captura_es_la_ventana_entera(self):
        for k, escena in enumerate(self.escenas()):
            for donde in ("pc:Router0", "pc:Cisco Packet Tracer", "pc:PC0"):
                notas, size, entera = self.captura(escena, donde)
                self.assertFalse([n for n in notas if self.AVISO in n], (k, donde, notas))
                self.assertEqual(size, entera)

    def test_en_el_pc_con_la_ventana_de_delante_tampoco_se_recorta_ni_se_avisa(self):
        e = dialogo()      # aquí SÍ se distingue un diálogo delante, pero en el PC la captura es la ventana del aparato entera
        notas, size, entera = self.captura(e, "pc:Router0")
        self.assertEqual((notas, size), ([], entera))

    def test_en_una_maquina_virtual_el_aviso_sigue_saliendo_cuando_toca(self):
        for escena in self.escenas():
            notas, size, entera = self.captura(escena, "vm")
            self.assertTrue([n for n in notas if self.AVISO in n], notas)
            self.assertEqual(size, entera)
        notas, size, entera = self.captura(dialogo(), "vm")      # y con un diálogo delante se recorta, sin aviso
        self.assertFalse([n for n in notas if self.AVISO in n])
        self.assertLess(size[0], entera[0])


class CapturaJusta(unittest.TestCase):
    def test_finestra_recorta_justo_la_ventana_sin_lo_de_detras(self):
        """M4: con margen se veía una tira de 4 px de lo de detrás (la terminal, con trozos de letras)."""
        e = dialogo()
        m = Maquina({"a": e}, "a")
        with correr('captura_vm "El diálogo" "Diálogo" "finestra"', m) as run:
            paso(run)
        box = gui.front(e.png, e.items)["box"]
        with Image.open(Path(testkit.TMP) / "caps" / "captura-1.png") as got:
            self.assertEqual(got.size, (box[2] - box[0], box[3] - box[1]))


TIP = (12, 34, 56)      # (R14) el color del cartelito de mentira: no sale en nada más de las pantallas


class ConCartelito(Maquina):
    """(R14) Al dejar el ratón quieto, poco después sale junto a él un cartelito negro (como el «Modo subíndice [Alt]» del
    botón de la calculadora, que salió en medio de una captura). `every`: sale en cada sitio; si no, solo en el primero."""

    def __init__(self, make, every=False, os="linux"):
        super().__init__({"a": make()}, "a", os=os)
        self.make, self.every, self.moves = make, every, []

    def move(self, x, y, buttons=0):
        super().move(x, y, buttons)
        self.moves.append(self.pointer)
        self.now, self.late = "a", None      # al moverlo, el cartelito de antes se va
        if self.every or len(self.moves) == 1:
            name = f"tip{len(self.moves)}"
            self.escenas[name] = self.make().rect([x + 10, y + 18, x + 190, y + 44], TIP).text("Modo subíndice [Alt]", (x + 16, y + 22), fill=WHITE)
            self.late = (name, self.shots + 2)      # (la foto de nada más dejarlo aún no lo tiene; la de después, sí)


def textura(win=(330, 120, 690, 740), size=(1000, 800)):
    """El caso del revisor: un escritorio con textura y una calculadora centrada, lisa y sin marco que la distinga."""
    import random
    rnd = random.Random(1)
    img = Image.new("RGB", size)
    img.putdata([(v, v, v) for v in (rnd.randint(40, 200) for _ in range(size[0] * size[1]))])
    d = ImageDraw.Draw(img)
    d.rectangle(win, fill=(245, 245, 245))
    for k in range(5):
        d.rectangle((win[0] + 10 + 70 * k, win[1] + 80, win[0] + 70 + 70 * k, win[1] + 130), outline=(90, 90, 90))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


class RatonFueraDeLaCaptura(unittest.TestCase):
    """(R14) Antes de una captura limpia, el ratón se deja fuera de lo que se captura y se comprueba que no ha sacado
    nada: en una prueba real salió el cartelito de un botón de la calculadora en medio de la captura de su ventana."""

    def edges(self, m, xy):
        w, h = m.size()
        x0, x1, y0, y1 = steps_gui.QUIET_EDGE
        self.assertTrue(w * x0 - 1 <= xy[0] <= w * x1 + 1 and h * y0 - 1 <= xy[1] <= h * y1 + 1, xy)      # ni esquinas ni barras

    def test_con_finestra_el_raton_queda_fuera_de_la_ventana(self):
        # el cartelito sale en cualquier sitio donde se deje el ratón: se elige uno desde el que no llegue a la ventana
        m = ConCartelito(dialogo, every=True)
        with correr('captura_vm "El diálogo" "Diálogo" "finestra"', m) as run:
            paso(run)
        win = gui.front(dialogo().png)["box"]
        self.assertEqual(len(m.moves), 1, m.moves)
        x, y = m.moves[0]
        self.assertFalse(win[0] <= x <= win[2] and win[1] <= y <= win[3], (m.moves, win))
        self.edges(m, m.moves[0])
        with Image.open(Path(testkit.TMP) / "caps" / "captura-1.png") as got:
            self.assertFalse([p for p in got.convert("RGB").getdata() if p == TIP])      # sin cartelito

    def test_ventana_lisa_sin_marco_sobre_un_escritorio_con_textura(self):
        win = (330, 120, 690, 740)
        run, m = fake_run('captura_vm "x" "x"', {"a": []}, {})
        m.images = {"a": textura(win)}
        run.park()
        x, y = m.pointer
        self.assertFalse(win[0] <= x <= win[2] and win[1] <= y <= win[3], (x, y))
        self.edges(m, (x, y))
        run._clear_view("")      # (la captura de la pantalla entera, igual)
        self.assertFalse(win[0] <= m.pointer[0] <= win[2] and win[1] <= m.pointer[1] <= win[3], m.pointer)

    def test_si_al_dejar_el_raton_sale_un_cartelito_en_la_captura_se_mueve_otra_vez(self):
        m = ConCartelito(dialogo)      # solo en el primer sitio
        with correr('captura_vm "Todo" "Todo"', m) as run:
            paso(run)
        self.assertEqual(len(m.moves), 2, m.moves)
        (x1, y1), (x2, y2) = m.moves
        self.assertGreaterEqual(abs(x1 - x2) + abs(y1 - y2), 160)
        for xy in m.moves:
            self.edges(m, xy)
        with Image.open(Path(testkit.TMP) / "caps" / "captura-1.png") as got:
            self.assertFalse([p for p in got.convert("RGB").getdata() if p == TIP])      # la captura, sin cartelito
        self.assertTrue(any("lo aparto a otro sitio" in str(x) for x in run.log))

    def test_si_sale_en_todos_los_sitios_no_lo_mueve_sin_fin(self):
        m = ConCartelito(dialogo, every=True)
        with correr('captura_vm "Todo" "Todo"', m) as run:
            paso(run)
        self.assertEqual(len(m.moves), steps_gui.QUIET_TRIES)
        self.assertEqual(run.n, 1)      # y la captura se hace igual

    def test_lo_que_cambia_lejos_del_raton_no_lo_mueve(self):
        # una ventana que cambia sola (un reloj, una barra de progreso) lejos del ratón: no es cosa suya
        m = ConCartelito(dialogo)
        far = dialogo().rect([280, 400, 330, 420], (200, 30, 30))
        real = m.move

        def move(x, y, buttons=0):
            real(x, y, buttons)
            m.escenas["lejos"], m.late = far, ("lejos", m.shots + 2)
        m.move = move
        with correr('captura_vm "Todo" "Todo"', m) as run:
            paso(run)
        self.assertEqual(len(m.moves), 1, m.moves)

    def test_maquina_sin_imagen_el_sitio_de_siempre(self):
        run, m = fake_run('captura_vm "x" "x"', {"a": []}, {})      # máquina de mentira sin imagen: el sitio de siempre
        run.park(watch=True)
        self.assertEqual(m.pointer, (500, 496))


class RevisionCaptura(unittest.TestCase):
    """M5: a la IA le llega el texto de la terminal con sus espacios del principio, y el aviso solo si está muy segura."""

    def setUp(self):
        import ai
        self.sent, old = [], ai.check
        ai.check = lambda q, yes, no, text="", image=None, hide=(), brief="": (self.sent.append(text), self.answer)[1]
        self.addCleanup(setattr, ai, "check", old)
        self.answer = ("si", 1.0, "Mía")

    def correr(self, codigo, m):
        cm = correr(codigo, m)
        run = cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        run.verifier = type("V", (), {"off": False})()
        run.review_capture = lambda png, text: False
        return run

    def test_la_terminal_va_con_sus_espacios(self):
        e = Escena(back=DARK).text("alumne@srv01:~$ cat -A notas.txt", (10, 20), fill=LIGHT)
        e.text("hola$", (10, 38), fill=LIGHT).text("dos espacios$", (26, 56), fill=LIGHT)
        lector = Lector([renglon(e, 0), renglon(e, 1), renglon(e, 2)])
        run = self.correr('captura_vm "el fitxer amb els espais del principi" "Fitxer" "terminal"', Maquina({"a": e}, "a", os="linux"))
        con_lector(run, lector)
        paso(run)
        self.assertIn("\nhola$\n  dos espacios$", self.sent[-1])

    def test_un_no_poco_seguro_no_avisa(self):
        self.answer = ("no", 0.85, "Mía")
        run = self.correr('captura_vm "El diálogo" "Diálogo"', Maquina({"a": dialogo()}, "a"))
        run.misstep_now = lambda why: False
        paso(run)
        self.assertFalse([n for n in run.notes if "no parece enseñar" in n["msg"]])
        self.answer = ("no", 0.95, "Mía")
        run.i = 0
        run.step(run.steps[0])
        self.assertTrue([n for n in run.notes if "no parece enseñar" in n["msg"]])

    def test_en_el_asistente_la_captura_que_no_ensena_lo_que_dice_queda_sin_comprobar(self):
        """(Práctica real del 25-12.) Con el Asistente nadie repasa la captura a mano: no basta una nota en el registro."""
        self.answer = ("no", 0.95, "Mía")
        run = self.correr('captura_vm "El diálogo" "Diálogo"', Maquina({"a": dialogo()}, "a"))
        run.misstep_now = lambda why: False
        run.hazlo_tu = False
        paso(run)
        self.assertFalse([n for n in run.notes if "no parece enseñar" in n["msg"]])
        self.assertEqual([d["i"] for d in run.doubts()], [0])
        self.assertIn("no enseña «El diálogo»", run.doubts()[0]["msg"])
        self.answer = ("no", 0.85, "Mía")      # (poco segura: ni nota ni duda)
        otro = self.correr('captura_vm "El diálogo" "Diálogo"', Maquina({"a": dialogo()}, "a"))
        otro.misstep_now = lambda why: False
        otro.hazlo_tu = False
        paso(otro)
        self.assertEqual(otro.doubts(), [])

    def test_en_modo_preguntar_una_sola_consulta_por_captura(self):
        """S5c-9: en «parar y preguntarme» no se deshace nada (`misstep_now` no actúa): a la IA se le pregunta una vez por
        captura, también si el alumno ha tocado algo tras un aviso del revisor (entonces, por la captura de después)."""
        for touched in (False, True):
            self.sent.clear()
            run = self.correr('captura_vm "El diálogo" "Diálogo"', Maquina({"a": dialogo()}, "a"))
            run.onfail = "ask"
            run.review_capture = lambda png, text, t=touched: t
            paso(run)
            self.assertEqual(len(self.sent), 1, touched)


class SesionDePaso(unittest.TestCase):
    """M64: una sola foto de «inicio de sesión» (justo al cerrarse una ventana) no basta para pedirle al alumno que entre."""

    def lock(self):
        return Escena(back=(70, 70, 90)).text("kali", (400, 200)).text("Unlock", (500, 300)).text("Cancel", (400, 300)).text("Switch User", (300, 300))

    def test_una_foto_de_paso_no_avisa(self):
        m = Maquina({"lock": self.lock(), "desk": Escena().text("Papelera", (20, 80))}, "lock", os="linux")
        m.late = ("desk", 2)
        with correr('espera_calma "1"', m) as run:
            self.alumno(run, m)
            run.wait_ready(["vm"], {"vm": False})
        self.assertEqual(run.asked, [])

    def alumno(self, run, m):
        run.prompt, run.vm_real = None, {}
        run.wait_student = lambda msg, check=None, extra=None: (run.asked.append(msg), m.go(("alumno",)), check and check())[0]

    def test_si_sigue_ahi_se_avisa_una_vez(self):
        m = Maquina({"lock": self.lock(), "desk": Escena().text("Papelera", (20, 80))}, "lock",
                    lambda vm_, what: "desk" if what == ("alumno",) else None, os="linux")
        with correr('espera_calma "1"', m) as run:
            self.alumno(run, m)
            run.wait_ready(["vm"], {"vm": False})
        self.assertEqual(len(run.asked), 1)
        self.assertIn("Inicia sesión", run.asked[0])



def desplegable(valor, abierto=False):
    """Una ventana con «Idioma:» y su desplegable; abierto, con la lista de opciones debajo."""
    e = Escena().rect([40, 30, 860, 520], WHITE).text("Preferencias", (60, 42))
    e.text("Idioma:", (100, 120)).field([260, 116, 460, 140], valor)
    if abierto:
        e.rect([260, 141, 460, 230], (245, 245, 245), (122, 122, 122))
        for k, t in enumerate(("Español", "Català", "English")):
            e.text(t, (270, 150 + 25 * k))
    return e


class SinPrueba(unittest.TestCase):
    """R60v: las funciones de steps_gui que no ejecutaba ninguna prueba (camino normal y un fallo)."""

    def test_locate_da_el_sitio_o_none(self):
        m = Maquina({"a": dialogo()}, "a")
        with correr('espera_calma "1"', m) as run:
            run.i = 0
            x, y = run.locate("Propiedades", 1, 2)
            self.assertTrue(390 <= x <= 500 and 140 <= y <= 160, (x, y))
            self.assertIsNone(run.locate("Siguiente", 1, 1))
        self.assertEqual(m.sent("click"), [])

    def test_espera_text_espera_a_que_salga_y_si_no_falla(self):
        m = Maquina({"a": dialogo(), "b": dialogo().text("Hecho", (300, 300))}, "a")
        m.late = ("b", 5)
        with correr('espera_text "Hecho" "30"', m) as run:
            paso(run)
        self.assertEqual(m.now, "b")
        m = Maquina({"a": dialogo()}, "a")
        with correr('espera_text "Hecho" "3"', m) as run:
            with self.assertRaises(vm.VMError) as err:
                paso(run)
        self.assertIn("no aparece «Hecho»", str(err.exception))

    def test_tria_abre_el_desplegable_y_elige_la_opcion(self):
        def al(vm_, what):
            if what[0] != "click":
                return None
            if vm_.now == "a":
                return "lista"
            if vm_.now == "lista" and 140 <= what[2] <= 240:
                return "hecho" if 170 <= what[2] < 195 else "otro"
            return None
        e = {"a": desplegable("Español"), "lista": desplegable("Español", True), "hecho": desplegable("Català"),
             "otro": desplegable("English")}
        m = Maquina(e, "a", al, os="linux")
        with correr('tria "Idioma" "Català"', m) as run:
            paso(run)
        self.assertEqual((m.now, run.notes, m.sent("type")), ("hecho", [], []))      # con un clic en la opción, sin teclear
        self.assertTrue(dentro(m.sent("click")[0], (260, 116, 460, 140)), m.sent("click"))      # primero, el desplegable

    def test_tria_falla_si_el_desplegable_dice_otra_cosa(self):
        e = {"a": desplegable("Español"), "lista": desplegable("Español", True), "otro": desplegable("English")}
        m = Maquina(e, "a", lambda vm_, what: {"click": "lista", "enter": "otro"}.get(what[0]) if vm_.now != "otro" else None,
                    os="linux")
        with correr('tria "Idioma" "Deutsch"', m) as run:
            with self.assertRaises(vm.VMError) as err:
                paso(run)
        self.assertIn("el desplegable dice «English»", str(err.exception))
        self.assertEqual(m.sent("type"), [("type", "Deut")])      # no estaba en la lista: tecleó sus primeras letras

    def test_omple_no_escribe_si_el_clic_cambia_otra_cosa(self):
        m = Maquina({"a": dialogo(), "b": dialogo().rect([60, 450, 240, 510], (200, 30, 30)).text("Aviso nuevo", (70, 470))},
                    "a", lambda vm_, what: "b" if what[0] == "click" else None)
        with correr('omple "Usuario" "maria"', m) as run:
            with self.assertRaises(vm.VMError) as err:
                paso(run)
        self.assertIn("ha cambiado otra cosa", str(err.exception))
        self.assertEqual(m.sent("type"), [])

    def test_captura_sin_preguntas_o_con_la_imagen_del_alumno(self):
        for onfail in ("ia", "auto"):      # (encargo de unión, tarea 7: con «auto» tampoco hay tarjeta)
            m = Maquina({"a": dialogo()}, "a")
            with correr('captura "La configuración" "Configuración"', m, onfail=onfail) as run:
                paso(run)
            self.assertEqual((run.n, run.asked), (1, []), onfail)
            self.assertIn("sin preguntarte", run.notes[-1]["msg"])
        mine = Escena(size=(300, 200)).text("Mía", (20, 20)).png
        m = Maquina({"a": dialogo()}, "a")
        with correr('captura "La configuración" "Configuración"', m, onfail="ask") as run:
            run.ask = lambda kind, text, **extra: (run.asked.append(kind), {"image": base64.b64encode(mine).decode()})[1]
            paso(run)
        self.assertEqual(run.asked, ["captura"])
        self.assertEqual((Path(testkit.TMP) / "caps" / "captura-1.png").read_bytes(), mine)

    def icono(self, labels, run):
        boxes = [{"n": k + 1, "x": 40 + 60 * k, "y": 60, "w": 32, "h": 32} for k in range(len(labels))]
        old = vm.icon_boxes
        vm.icon_boxes = lambda png, items, limit=70: [dict(b) for b in boxes]
        self.addCleanup(setattr, vm, "icon_boxes", old)
        run.icon_memory = lambda desc, zone: (Path(testkit.TMP) / "no-existe.png", {})
        run.icon_remember = lambda *a: self.remembered.append(a[3])
        run.eye_queries = lambda desc, zones: []
        run.hover_label = lambda b, base, park: labels[b["n"] - 1]
        self.remembered = []
        return boxes

    def test_find_icon_por_su_rotulo_y_si_no_none(self):
        import ai
        old = ai.find_icon
        ai.find_icon = lambda *a, **k: (None, "sin IA")
        self.addCleanup(setattr, ai, "find_icon", old)
        m = Maquina({"a": Escena()}, "a")
        with correr('espera_calma "1"', m) as run:
            run.i = 0
            # (la pantalla de mentira no tiene ningún texto: `guard` la vería en negro y, con «auto», el paso fallaría sin
            # tarjeta, tarea 7 del encargo de unión; aquí solo se prueba cómo se busca el icono)
            run.guard = lambda *a, **k: None
            boxes = self.icono(["Equipo", "Papelera de reciclaje", "Documentos"], run)
            x, y = run.find_icon("Papelera")
            self.assertEqual((x, y), (boxes[1]["x"] + 16, boxes[1]["y"] + 16))
            self.assertEqual(self.remembered, ["Papelera de reciclaje"])      # se apunta para la próxima
            self.icono(["Equipo", "Documentos", ""], run)
            self.assertIsNone(run.find_icon("Papelera"))
            self.assertIn("Equipo", run.icon_seen)
        self.assertEqual(m.sent("click"), [])


TERM_BOX = (67, 79, 1280, 800)


def terminal_llena():
    """Ubuntu con la terminal de la app a pantalla completa (67,79→1280,800), llena de renglones y con el indicador libre
    en el ÚLTIMO renglón, abajo del todo. Su barra de título no dice nada que se lea."""
    e = Escena(size=(1280, 800), back=(40, 40, 40)).rect([0, 0, 1280, 30], (0, 0, 0)).rect([0, 30, 66, 800], (60, 60, 60))
    e.rect([67, 45, 1280, 78], (48, 48, 48)).rect(list(TERM_BOX), (24, 24, 24))
    for k in range(38):
        e.text(f"{k + 2}: enp0s{k % 9}    UP    10.0.{k}.15/24", (74, 84 + 18 * k), fill=(200, 200, 200))
    return e.text("alumne@srv01:~$", (74, 775), fill=(200, 200, 200))


def con_ventana(e, caja, titulo, texto):
    """Una ventana clara de otro programa encima de la terminal (sin tapar su último renglón)."""
    e.rect(list(caja), (250, 250, 250)).rect([caja[0], caja[1], caja[2], caja[1] + 40], (235, 235, 235))
    return e.text(titulo, ((caja[0] + caja[2]) // 2 - 20, caja[1] + 12)).text(texto, (caja[0] + 40, caja[1] + 80))


class VentanaSobreTerminal(unittest.TestCase):
    """M80: una ventana encima del CENTRO de una terminal grande no es la terminal. La de delante es la terminal solo si
    el indicador libre que se ve queda dentro de su caja (si la ventana de otro programa lo tapara, no se vería)."""

    def correr(self, delante, despues=None, prog="gnome-control-center network", expect="Cableado|Cableada"):
        """`obre` que abre `delante`; luego, con `despues` delante (si lo hay), `tecla "alt+F4"`. La terminal ya conocida:
        su caja y la foto de su indicador, como las deja el paso `terminal`."""
        base = terminal_llena()
        escenas = {"term": base, "abre": delante}
        if despues is not None:
            escenas["despues"] = despues
        m = lanzador(escenas, "term", "abre")
        with correr_pasos(f'obre "{prog}" "{expect}"\ntecla "alt+F4"', m) as run:
            photo = term.Photo()
            self.assertTrue(photo.take(base.png, base.items[-1], TERM_BOX))
            run.ts().update(box=TERM_BOX, photo=photo, open=True)
            paso(run, 0)
            if despues is not None:
                m.now = "despues"
            try:
                paso(run, 1)
                err = None
            except vm.VMError as e:
                err = e
        return m, err

    def test_una_ventana_encima_del_centro_con_el_indicador_a_la_vista_no_es_la_terminal(self):
        conf = con_ventana(terminal_llena(), (184, 97, 1162, 735), "Red", "Cableado")
        m, err = self.correr(conf)
        self.assertIsNone(err)
        self.assertEqual(m.sent()[-1], ("key", "alt+f4"))

    def test_un_dialogo_pequeno_encima_del_centro_tampoco(self):
        calc = con_ventana(terminal_llena(), (520, 330, 860, 560), "Calculadora", "7  8  9")
        m, err = self.correr(calc, prog="gnome-calculator", expect="Calculadora")
        self.assertIsNone(err)
        self.assertEqual(m.sent()[-1], ("key", "alt+f4"))

    def test_con_la_terminal_delante_de_verdad_sigue_sin_teclear(self):
        conf = con_ventana(terminal_llena(), (184, 97, 1162, 735), "Red", "Cableado")
        for despues in (terminal_llena(),                                                     # nada se distingue: manda el indicador
                        Escena(size=(1280, 800), back=(30, 90, 160)).rect([67, 45, 1280, 78], (230, 230, 230))
                        .rect(list(TERM_BOX), (24, 24, 24)).text("alumne@srv01:~$", (74, 775), fill=(200, 200, 200))):
            m, err = self.correr(conf, despues)
            self.assertIsNotNone(err)
            self.assertIn("Delante está la terminal", str(err))
            self.assertNotIn(("key", "alt+f4"), m.sent())


def rojos(im):
    return sum(1 for p in im.getdata() if p == report.RED)


class CapturaDeConsola(unittest.TestCase):
    """Una consola de texto sin ventanas (un servidor): al documento va lo escrito, no la pantalla entera en negro, y con
    el dato que comprobó el `ha_de_sortir` de antes recuadrado en rojo aunque nadie haya puesto `ressalta`."""
    LINEAS = ["alumne@servidor:~$ id daw1", "uid=1003(daw1) gid=1004(DAW) groups=1004(DAW),1005(taller)", "alumne@servidor:~$"]

    def capturar(self, codigo, proofs=(), consola=True):
        if consola:
            escena = Escena(size=(1280, 800), back=(0, 0, 0))
            for n, t in enumerate(self.LINEAS):
                escena.text(t, (0, 16 * n), fill=(170, 170, 170))
        else:
            escena = Escena().text("Servicio de impresión", (100, 60)).text("Estado: activo", (100, 100))
        m = Maquina({"a": escena}, "a")
        with correr(codigo, m) as run:
            if consola:
                glyphs.console_text = lambda png: list(self.LINEAS)      # (al salir, `correr` lo deja como estaba)
            run.evidence = list(proofs)
            for k in range(len(run.steps)):
                paso(run, k)
            with Image.open(Path(testkit.TMP) / "caps" / f"captura-{run.n}.png") as got:
                return run, got.convert("RGB").copy(), escena

    def test_se_guarda_recortada_y_con_el_dato_en_rojo(self):
        run, got, _ = self.capturar('captura_vm "La salida de id" "Compruebo el grupo"', ["taller"])
        self.assertEqual(got.size, (664, 88))                    # 80 columnas y 4 renglones, no 1280×800
        self.assertGreater(rojos(got), 100)
        a = self.LINEAS[1].index("taller")
        self.assertGreater(rojos(got.crop((12 + a * 8 - 8, 12 + 8, 12 + (a + 6) * 8 + 8, 12 + 40))), 100)      # y está en su sitio
        self.assertEqual(run.evidence, [])                         # ya está recuadrado: no pasa a la captura siguiente
        self.assertEqual([n["msg"] for n in run.notes], [])

    def test_sin_nada_comprobado_no_hay_recuadro_y_lo_que_no_esta_no_se_avisa(self):
        for proofs in ([], ["no-sale-en-pantalla"]):
            run, got, _ = self.capturar('captura_vm "La salida de id" "Compruebo el grupo"', proofs)
            self.assertEqual((got.size, rojos(got)), ((664, 88), 0), proofs)
            self.assertEqual([n["msg"] for n in run.notes], [], proofs)

    def test_con_tot_va_la_pantalla_entera(self):
        run, got, escena = self.capturar('captura_vm "La salida de id" "Compruebo el grupo" "tot"', ["taller"])
        self.assertEqual(got.size, escena.img.size)
        self.assertGreater(rojos(got), 100)

    def test_un_ressalta_escrito_manda_sobre_lo_comprobado(self):
        run, got, _ = self.capturar('ressalta "daw1"\ncaptura_vm "La salida de id" "Compruebo el grupo"', ["taller"])
        a = self.LINEAS[1].index("taller")
        self.assertGreater(rojos(got), 50)
        self.assertEqual(rojos(got.crop((12 + a * 8, 12 + 16, 12 + (a + 6) * 8, 12 + 32))), 0)      # «taller» no se recuadra

    def test_en_una_ventana_solo_si_el_texto_se_ve_tal_cual(self):
        run, got, escena = self.capturar('captura_vm "El servicio" "Estado del servicio"', ["Estado: activo"], consola=False)
        self.assertEqual(got.size, escena.img.size)              # una ventana no se recorta
        self.assertGreater(rojos(got), 50)
        run, got, _ = self.capturar('captura_vm "El servicio" "Estado del servicio"', ["Estado: parado"], consola=False)
        self.assertEqual(rojos(got), 0)
        self.assertEqual([n["msg"] for n in run.notes], [])


class TituloDeTerminal(unittest.TestCase):
    """El título de la ventana de delante dice si es una terminal, también cuando el lector lo lee mal o cortado."""

    def delante(self, title):
        run, _ = fake_run('tecla "a"', {"a": []}, {})
        run._front = lambda lk: {"title": title, "box": (0, 0, 800, 600)}
        run.ts = lambda: {}
        return run._term_front({"png": b""})

    def test_cmd_y_la_de_administrador_aunque_se_lean_mal(self):
        for title in ("C:\\Windowslsystem32)..x", "Administrador: Windo… x", "Administrator: Windo… x",
                      "Símbolo del sistema", "alumne@srv01: ~"):
            self.assertTrue(self.delante(title), title)

    def test_lo_que_no_es_una_terminal_no_cuela(self):
        for title in ("Administrador de tareas", "Administrador de dispositivos", "System32", "Bloc de notas",
                      "C:\\Windows\\System32\\drivers", "Administrador: Windows Update"):      # (REV-UNION 10)
            self.assertFalse(self.delante(title), title)


if __name__ == "__main__":
    unittest.main()
