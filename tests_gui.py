"""Pruebas de gui.py. Todas con capturas fabricadas con PIL y textos de mentira (sin lector de pantalla).

    .venv/bin/python -m unittest tests_gui -v
"""
import testkit  # noqa: F401

import io
import unittest

from PIL import Image, ImageDraw, ImageFont

import gui
import ocr

SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT = ImageFont.truetype(SANS, 14)


def canvas(size=(640, 420), back=(240, 240, 240)):
    img = Image.new("RGB", size, back)
    return img, ImageDraw.Draw(img)


def png_of(img):
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def put(draw, xy, text, fill=(0, 0, 0)):
    """Escribe un texto y devuelve el `item` que lo leería el lector."""
    draw.text(xy, text, font=FONT, fill=fill)
    x0, y0, x1, y1 = draw.textbbox(xy, text, font=FONT)
    return {"text": text, "x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0, "score": 0.95}


def hit(items, query):
    return ocr.find(items, query)


def inside(point, box):
    return box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]


def check(draw, x, y, state, dark=False, size=13):
    """Una casilla al estilo de Windows (tema claro u oscuro): borde, y una marca dentro si está marcada."""
    edge, tick = ((150, 150, 160), (255, 255, 255)) if dark else ((51, 51, 51), (0, 0, 0))
    draw.rectangle([x, y, x + size - 1, y + size - 1], fill=(35, 37, 46) if dark else (255, 255, 255), outline=edge)
    if state:
        draw.line([(x + 3, y + 6), (x + 5, y + 9), (x + 10, y + 3)], fill=tick, width=2)


def radio(draw, x, y, state, size=13):
    draw.ellipse([x, y, x + size - 1, y + size - 1], fill=(255, 255, 255), outline=(51, 51, 51))
    if state:
        draw.ellipse([x + 4, y + 4, x + size - 5, y + size - 5], fill=(0, 0, 0))


def switch(draw, x, y, on, back=(255, 255, 255)):
    """Un interruptor al estilo de GNOME: píldora de 46×26 con el botón blanco a un lado."""
    draw.rounded_rectangle([x, y, x + 45, y + 25], radius=13, fill=(228, 84, 32) if on else (190, 190, 190))
    left = x + 22 if on else x + 2
    draw.ellipse([left, y + 2, left + 21, y + 23], fill=(255, 255, 255))


class Formularios(unittest.TestCase):
    def test_windows_etiqueta_a_la_izquierda_y_campo_a_la_derecha(self):
        img, d = canvas()
        items = [put(d, (20, 32), "Contraseña:"), put(d, (20, 72), "Confirmar contraseña:")]
        d.rectangle([180, 28, 420, 50], fill=(255, 255, 255), outline=(122, 122, 122))
        d.rectangle([180, 68, 420, 90], fill=(255, 255, 255), outline=(122, 122, 122))
        png = png_of(img)
        first, second = gui.field(png, hit(items, "Contraseña:")), gui.field(png, hit(items, "Confirmar contraseña:"))
        self.assertTrue(inside(first, (180, 28, 420, 50)), first)
        self.assertTrue(inside(second, (180, 68, 420, 90)), second)

    def test_windows_campo_con_texto_dentro_y_alto_justo(self):
        img, d = canvas()
        items = [put(d, (20, 32), "Máscara de subred:")]
        d.rectangle([180, 30, 400, 49], fill=(255, 255, 255), outline=(122, 122, 122))
        put(d, (186, 33), "255.255.255.0")
        self.assertTrue(inside(gui.field(png_of(img), hit(items, "Máscara de subred:")), (180, 30, 400, 49)))

    def test_gnome_etiqueta_encima_y_campo_debajo(self):
        img, d = canvas(back=(255, 255, 255))
        items = [put(d, (20, 20), "Nombre completo"), put(d, (20, 100), "Nombre de usuario")]
        d.rounded_rectangle([20, 46, 420, 82], radius=5, fill=(235, 235, 235))
        d.rounded_rectangle([20, 126, 420, 162], radius=5, fill=(235, 235, 235))
        png = png_of(img)
        self.assertTrue(inside(gui.field(png, hit(items, "Nombre completo"), "sota"), (20, 46, 420, 82)))
        self.assertTrue(inside(gui.field(png, hit(items, "Nombre de usuario"), "sota"), (20, 126, 420, 162)))
        self.assertTrue(inside(gui.field(png, hit(items, "Nombre de usuario")), (20, 126, 420, 162)))      # «auto»: debajo
        self.assertIsNone(gui.field(png, hit(items, "Nombre de usuario"), "dreta"))

    def test_etiqueta_escrita_dentro_del_campo(self):
        img, d = canvas(back=(255, 255, 255))
        d.rectangle([20, 20, 300, 48], fill=(255, 255, 255), outline=(150, 150, 150))
        items = [put(d, (30, 27), "Buscar", fill=(130, 130, 130))]
        self.assertTrue(inside(gui.field(png_of(img), hit(items, "Buscar"), "dins"), (20, 20, 300, 48)))

    def test_sin_campo_no_inventa_uno(self):
        img, d = canvas()
        items = [put(d, (20, 32), "Usuario:"), put(d, (300, 200), "Aceptar")]
        png = png_of(img)
        self.assertIsNone(gui.field(png, hit(items, "Usuario:")))
        self.assertIsNone(gui.field(png, hit(items, "Aceptar")))

    def test_tema_oscuro(self):
        img, d = canvas(back=(51, 51, 51))
        items = [put(d, (20, 32), "Servidor:", fill=(230, 230, 230))]
        d.rectangle([140, 28, 400, 50], fill=(35, 37, 46), outline=(110, 110, 120))
        self.assertTrue(inside(gui.field(png_of(img), hit(items, "Servidor:")), (140, 28, 400, 50)))


class Controles(unittest.TestCase):
    def marcada(self, dark, state):
        img, d = canvas(back=(51, 51, 51) if dark else (240, 240, 240))
        check(d, 30, 40, state, dark)
        items = [put(d, (52, 38), "Recordar la configuración", fill=(230, 230, 230) if dark else (0, 0, 0))]
        return gui.toggle(png_of(img), hit(items, "Recordar la configuración"))

    def test_casilla_marcada_y_vacia_en_tema_claro(self):
        on, off = self.marcada(False, True), self.marcada(False, False)
        self.assertEqual((on["kind"], on["state"], off["kind"], off["state"]), ("check", True, "check", False))
        self.assertTrue(inside((on["x"], on["y"]), (30, 40, 43, 53)))

    def test_casilla_marcada_y_vacia_en_tema_oscuro(self):
        """El fallo de siempre: en un tema oscuro toda casilla vacía salía «marcada»."""
        self.assertIs(self.marcada(True, True)["state"], True)
        self.assertIs(self.marcada(True, False)["state"], False)

    def test_casilla_con_relleno_de_color(self):
        img, d = canvas(back=(255, 255, 255))
        for y, on in ((40, True), (80, False)):
            fill = (228, 84, 32) if on else (255, 255, 255)
            d.rounded_rectangle([30, y, 49, y + 19], radius=4, outline=(200, 200, 200), fill=fill)
            if on:
                d.line([(35, y + 10), (39, y + 14), (45, y + 6)], fill=(255, 255, 255), width=2)
        items = [put(d, (60, 42), "Conectar automáticamente"), put(d, (60, 82), "Conexión medida")]
        png = png_of(img)
        self.assertIs(gui.toggle(png, hit(items, "Conectar automáticamente"))["state"], True)
        self.assertIs(gui.toggle(png, hit(items, "Conexión medida"))["state"], False)

    def test_casilla_en_la_fila_resaltada_de_una_lista(self):
        # visto en GTK4 (zenity --checklist): la fila elegida tiene fondo de color y el borde de su casilla casi no se ve
        img, d = canvas(size=(520, 200), back=(255, 255, 255))
        d.rectangle([26, 38, 500, 63], fill=(241, 196, 184))
        items = []
        for n, (name, on) in enumerate((("ssh", False), ("apache", False), ("ftp", True))):
            y = 41 + 34 * n
            fill = (228, 84, 32) if on else None
            d.rounded_rectangle([30, y, 49, y + 19], radius=4, outline=(218, 172, 162) if n == 0 else (150, 150, 150), fill=fill)
            if on:
                d.line([(35, y + 10), (39, y + 14), (45, y + 6)], fill=(255, 255, 255), width=2)
            it = put(d, (60, y + 2), name)
            it.update(y=y, h=20)      # la caja que da el lector, con su margen (como en la captura real)
            items.append(it)
        png = png_of(img)
        got = [gui.toggle(png, hit(items, name)) for name in ("ssh", "apache", "ftp")]
        self.assertTrue(all(got), got)
        self.assertEqual([(g["kind"], g["state"]) for g in got], [("check", False), ("check", False), ("check", True)])
        self.assertTrue(inside((got[0]["x"], got[0]["y"]), (30, 41, 49, 60)))

    def test_opciones_solo_una_marcada(self):
        img, d = canvas()
        names = ["Automático (DHCP)", "Manual", "Compartida con otros equipos"]
        items = []
        for n, name in enumerate(names):
            radio(d, 30, 40 + 30 * n, state=(n == 1))
            items.append(put(d, (52, 38 + 30 * n), name))
        png = png_of(img)
        got = [gui.toggle(png, hit(items, name)) for name in names]
        self.assertEqual([g["kind"] for g in got], ["radio"] * 3)
        self.assertEqual([g["state"] for g in got], [False, True, False])

    def test_interruptor_encendido_y_apagado_al_final_de_la_fila(self):
        img, d = canvas(back=(255, 255, 255))
        items = [put(d, (20, 40), "Conectado"), put(d, (20, 100), "Iniciar sesión automáticamente")]
        switch(d, 360, 30, on=True)
        switch(d, 360, 90, on=False)
        png = png_of(img)
        on, off = gui.toggle(png, hit(items, "Conectado")), gui.toggle(png, hit(items, "Iniciar sesión automáticamente"))
        self.assertEqual((on["kind"], on["state"]), ("switch", True))
        self.assertEqual((off["kind"], off["state"]), ("switch", False))
        self.assertTrue(inside((on["x"], on["y"]), (360, 30, 406, 56)))

    def test_texto_sin_control_no_da_control(self):
        img, d = canvas()
        items = [put(d, (60, 40), "Aceptar y continuar")]
        self.assertIsNone(gui.toggle(png_of(img), hit(items, "Aceptar y continuar")))

    def test_rejilla_de_permisos(self):
        img, d = canvas(size=(480, 200))
        items = [put(d, (250, 15), "Permitir"), put(d, (340, 15), "Denegar")]
        truth = {("Control total", 0): False, ("Control total", 1): False, ("Modificar", 0): True, ("Modificar", 1): False,
                 ("Leer", 0): True, ("Leer", 1): False}
        for n, row in enumerate(("Control total", "Modificar", "Leer")):
            y = 50 + 28 * n
            items.append(put(d, (20, y), row))
            for c, x in enumerate((256, 351)):
                check(d, x, y + 2, truth[(row, c)])
        png = png_of(img)
        for (row, c), want in truth.items():
            x, y = gui.cell(items, row, ("Permitir", "Denegar")[c])
            got = gui.toggle(png, {"x": x, "y": y, "left": x, "right": x, "top": y - 8, "bottom": y + 8, "h": 16})
            self.assertEqual((got["kind"], got["state"]), ("check", want), (row, c))

    def test_cruce_sin_cabecera_encima(self):
        items = [{"text": "Leer", "x": 20, "y": 50, "w": 30, "h": 16, "score": 1.0},
                 {"text": "Permitir", "x": 250, "y": 90, "w": 60, "h": 16, "score": 1.0}]
        self.assertIsNone(gui.cell(items, "Leer", "Permitir"))
        self.assertIsNone(gui.cell(items, "Leer", "Denegar"))

    def test_cruce_prefiere_la_fila_de_texto_exacto(self):
        """Permisos NTFS: «Lectura y ejecución» está más cerca de la cabecera, pero la fila pedida es «Lectura»."""
        def it(text, x, y):
            return {"text": text, "x": x, "y": y, "w": 8 * len(text), "h": 16, "score": 1.0}
        items = [it("Permitir", 250, 15), it("Denegar", 340, 15), it("Control total", 20, 50),
                 it("Lectura y ejecución", 20, 78), it("Mostrar el contenido de la carpeta", 20, 106), it("Lectura", 20, 134)]
        self.assertEqual(gui.cell(items, "Lectura", "Permitir")[1], 142)
        self.assertEqual(gui.cell(items, "Lectura y ejecución", "Denegar")[1], 86)
        self.assertEqual(gui.cell(items, "Mostrar el contenido", "Permitir")[1], 114)      # sin fila exacta, la que empieza así


class Cambios(unittest.TestCase):
    def pantalla(self):
        img, d = canvas(size=(1280, 800), back=(255, 255, 255))
        put(d, (100, 200), "Dirección IP:")
        put(d, (400, 200), "22.22.22.50")
        put(d, (100, 300), "Terminal de pruebas")
        return img, d

    def test_cambio_pequeno_pero_real_cuenta(self):
        """Una IP que pasa de .50 a .51 son pocos píxeles; la antigua `same_screen` se los traga."""
        a, d = self.pantalla()
        b, e = self.pantalla()
        e.rectangle([480, 198, 520, 222], fill=(255, 255, 255))
        put(e, (480, 200), "51")
        r = gui.effect(png_of(a), png_of(b), (470, 210))
        self.assertTrue(r["changed"])
        self.assertTrue(r["near"])
        self.assertFalse(r["big"])
        self.assertLess(gui.effect(png_of(a), png_of(b), (900, 700))["near"], 1)

    def test_el_cursor_que_parpadea_no_cuenta(self):
        a, _ = self.pantalla()
        for w, h in ((9, 17), (2, 16)):
            b, e = self.pantalla()
            e.rectangle([300, 300, 300 + w - 1, 300 + h - 1], fill=(0, 0, 0))
            r = gui.effect(png_of(a), png_of(b))
            self.assertFalse(r["changed"], (w, h))
        b, e = self.pantalla()
        e.rectangle([300, 300, 308, 316], outline=(0, 0, 0))            # cursor hueco (la ventana sin foco)
        self.assertFalse(gui.effect(png_of(a), png_of(b))["changed"])

    def test_el_reloj_no_cuenta_salvo_que_se_haya_pulsado_ahi(self):
        a, _ = self.pantalla()
        b, e = self.pantalla()
        e.rectangle([600, 4, 700, 22], fill=(30, 30, 30))
        put(e, (610, 5), "08:33", fill=(255, 255, 255))
        self.assertFalse(gui.effect(png_of(a), png_of(b))["changed"])
        self.assertTrue(gui.effect(png_of(a), png_of(b), (650, 14))["changed"])

    def test_una_ventana_nueva_es_un_cambio_grande(self):
        a, _ = self.pantalla()
        b, e = self.pantalla()
        e.rectangle([300, 250, 800, 600], fill=(30, 30, 30), outline=(0, 120, 215))
        r = gui.effect(png_of(a), png_of(b), (500, 400))
        self.assertEqual((r["changed"], r["near"], r["big"]), (True, True, True))
        self.assertFalse(gui.effect(png_of(a), png_of(b), box=(0, 620, 1280, 800))["changed"])      # fuera de la caja: nada
        self.assertTrue(gui.effect(png_of(a), png_of(b), box=(0, 500, 1280, 800))["changed"])

    def test_una_fila_que_se_resalta_flojito_cuenta_como_movida_junto_al_punto(self):
        """(M89) Una fila que pasa de blanco a gris muy claro: `effect` no la ve (colores muy parecidos), `stirred` sí, pero
        solo cerca del punto pulsado; el cursor que parpadea no llega."""
        a, _ = self.pantalla()
        b, e = self.pantalla()
        e.rectangle([80, 285, 700, 330], fill=(238, 238, 242))
        put(e, (100, 300), "Terminal de pruebas")
        self.assertFalse(gui.effect(png_of(a), png_of(b), (200, 307))["changed"])
        self.assertTrue(gui.stirred(png_of(a), png_of(b), (200, 307)))
        self.assertFalse(gui.stirred(png_of(a), png_of(b), (1000, 700)))      # lejos del punto: no
        self.assertFalse(gui.stirred(png_of(a), png_of(a), (200, 307)))
        c, e = self.pantalla()
        e.rectangle([300, 300, 315, 329], fill=(0, 0, 0))                     # un cursor (aunque sea grande)
        self.assertFalse(gui.stirred(png_of(a), png_of(c), (305, 310)))

    def test_nada_cambia_si_son_iguales_o_cambia_todo_si_el_tamano_no(self):
        a, _ = self.pantalla()
        same = gui.effect(png_of(a), png_of(a))
        self.assertEqual((same["changed"], same["share"], same["big"]), (False, 0.0, False))
        small, _ = canvas(size=(640, 400))
        self.assertTrue(gui.effect(png_of(a), png_of(small))["big"])
        self.assertEqual(gui.changed(png_of(a), png_of(small)), 1.0)

    def test_changed_mide_en_toda_la_imagen_o_en_una_caja(self):
        a, _ = self.pantalla()
        b, e = self.pantalla()
        e.rectangle([0, 0, 639, 399], fill=(0, 0, 0))
        self.assertAlmostEqual(gui.changed(png_of(a), png_of(b)), 0.25, delta=0.01)
        self.assertAlmostEqual(gui.changed(png_of(a), png_of(b), (0, 0, 640, 400)), 1.0, delta=0.01)
        self.assertEqual(gui.changed(png_of(a), png_of(b), (700, 500, 900, 600)), 0.0)


class Ventanas(unittest.TestCase):
    def escena(self, dimmed=True):
        """Un escritorio azul, una ventana con barra de título y un diálogo delante, con la ventana atenuada."""
        img, d = canvas(size=(900, 560), back=(30, 90, 160))
        d.rectangle([40, 30, 860, 520], fill=(170, 170, 170) if dimmed else (255, 255, 255))
        d.rectangle([40, 30, 860, 70], fill=(150, 150, 150) if dimmed else (230, 230, 230))
        d.rectangle([260, 130, 640, 420], fill=(255, 255, 255))
        d.rectangle([260, 130, 640, 172], fill=(245, 245, 245))
        title = put(d, (400, 142), "Cableada")
        ok = put(d, (280, 142), "Cancelar")
        return png_of(img), [title, ok, put(d, (60, 42), "Configuración")]

    def test_el_dialogo_de_delante_sobre_su_ventana(self):
        png, items = self.escena()
        got = gui.front(png, items)
        self.assertIsNotNone(got)
        x0, y0, x1, y1 = got["box"]
        self.assertTrue(abs(x0 - 260) <= 4 and abs(y0 - 130) <= 4 and abs(x1 - 640) <= 4 and abs(y1 - 420) <= 4, got)
        self.assertEqual(got["title"], "Cableada")

    def test_el_titulo_sale_aunque_no_se_den_los_textos(self):
        """Sin `items` lee solo la franja de arriba de la ventana (aquí se cambia el lector por uno de mentira)."""
        png, items = self.escena()
        from unittest import mock
        with mock.patch.object(ocr, "read", return_value=items) as read:
            got = gui.front(png)
        self.assertEqual(got["title"], "Cableada")
        self.assertEqual(read.call_args.kwargs["zone"][1], got["box"][1])

    def test_sin_ventana_distinguible_da_none(self):
        img, _ = canvas(size=(900, 560), back=(30, 90, 160))
        self.assertIsNone(gui.front(png_of(img)))
        img, d = canvas(size=(900, 560), back=(255, 255, 255))
        d.rectangle([100, 100, 800, 460], fill=(252, 252, 252))               # una tarjeta casi igual que el fondo
        self.assertIsNone(gui.front(png_of(img)))

    def test_dialogo_claro_con_marco_sobre_ventana_blanca(self):
        """Windows: un diálogo gris con barra de título blanca y borde, sobre una ventana blanca (poco contraste)."""
        img, d = canvas(size=(900, 560), back=(0, 120, 215))
        d.rectangle([40, 30, 860, 520], fill=(255, 255, 255), outline=(0, 0, 0))
        d.rectangle([260, 130, 640, 420], fill=(240, 240, 240), outline=(60, 60, 60))
        d.rectangle([261, 131, 639, 160], fill=(255, 255, 255))
        got = gui.front(png_of(img), [put(d, (280, 136), "Propiedades de Ethernet")])
        self.assertIsNotNone(got)
        x0, y0, x1, y1 = got["box"]
        self.assertTrue(abs(x0 - 261) <= 4 and abs(y0 - 131) <= 4 and abs(x1 - 639) <= 4 and abs(y1 - 419) <= 4, got)
        self.assertEqual(got["title"], "Propiedades de Ethernet")

    def test_dos_ventanas_que_se_solapan_gana_la_entera(self):
        img, d = canvas(size=(900, 560), back=(0, 120, 215))
        d.rectangle([200, 140, 700, 440], fill=(12, 12, 12))               # detrás
        d.rectangle([200, 110, 700, 140], fill=(255, 255, 255))
        d.rectangle([120, 60, 620, 360], fill=(12, 12, 12))                # delante, desplazada
        d.rectangle([120, 30, 620, 60], fill=(255, 255, 255))
        got = gui.front(png_of(img), [put(d, (130, 36), "Administrador: cmd"), put(d, (210, 116), "cmd")])
        self.assertEqual(got["title"], "Administrador: cmd")
        self.assertTrue(abs(got["box"][0] - 120) <= 4 and abs(got["box"][1] - 30) <= 4, got["box"])

    def test_el_titulo_no_es_un_renglon_de_detras_pegado_encima(self):
        """GNOME: Configuración delante de una terminal. El final de una orden queda justo encima del borde de la ventana;
        la cabecera está partida («Configuración» a la izquierda, el apartado «Sistema» en el centro)."""
        img, d = canvas(size=(900, 560), back=(30, 30, 30))
        line = put(d, (520, 80), "2>818", fill=(220, 220, 220))
        d.rectangle([150, 90, 800, 520], fill=(250, 250, 250))
        d.rectangle([150, 90, 340, 520], fill=(235, 235, 235))
        items = [line, put(d, (170, 105), "Configuración"), put(d, (543, 105), "Sistema")]      # centrado en el panel derecho
        got = gui.front(png_of(img), items)
        self.assertIsNotNone(got)
        self.assertTrue(abs(got["box"][1] - 90) <= 4, got["box"])
        self.assertEqual(got["title"], "Sistema")
        self.assertIsNotNone(gui.window(png_of(img), items, "Configuración"))      # `dins` acepta los dos
        self.assertIsNotNone(gui.window(png_of(img), items, "Sistema"))

    # Windows 10: barra de título de 30 px con «—  ☐  ✕» (o solo ✕ en un diálogo) a la derecha y borde de 1 px.
    # Las consolas llevan a la derecha la barra de desplazamiento (17 px, gris claro).
    def win10(self, d, box, title, body, buttons=3, glyph=(0, 0, 0), scroll=True):
        x0, y0, x1, y1 = box
        d.rectangle(box, fill=body, outline=(120, 120, 120))
        d.rectangle([x0 + 1, y0 + 1, x1 - 1, y0 + 30], fill=(255, 255, 255))
        if scroll:
            d.rectangle([x1 - 17, y0 + 31, x1 - 1, y1 - 1], fill=(240, 240, 240))
        cx = x1 - 23
        d.line([cx - 5, y0 + 10, cx + 4, y0 + 19], fill=glyph)                 # ✕
        d.line([cx + 4, y0 + 10, cx - 5, y0 + 19], fill=glyph)
        if buttons == 3:
            d.rectangle([cx - 51, y0 + 10, cx - 42, y0 + 19], outline=glyph)  # ☐
            d.line([cx - 97, y0 + 15, cx - 88, y0 + 15], fill=glyph)           # —
        return put(d, (x0 + 30, y0 + 8), title, fill=glyph)

    def escritorio(self):
        """Escritorio azul con una franja de iconos (con su nombre debajo) a la izquierda y la barra de tareas abajo. La
        ventana de detrás llega al borde derecho y casi a la barra de tareas: del escritorio solo se ven la franja de los
        iconos y una tira de 10 px encima de la barra (como en la foto real, no hay «escritorio» donde quepa nada)."""
        img, d = canvas(size=(1000, 620), back=(0, 120, 215))
        for y in range(0, 560, 60):
            d.rectangle([10, y, 40, y + 22], fill=(250, 210, 60))
            d.rectangle([0, y + 24, 54, y + 30], fill=(230, 230, 230))
        d.rectangle([0, 580, 1000, 620], fill=(20, 30, 40))
        return img, d

    def caja(self, got, box, tol=4):
        self.assertIsNotNone(got)
        self.assertTrue(all(abs(a - b) <= tol for a, b in zip(got["box"], box)), (got, box))

    def test_powershell_grande_pegada_arriba(self):
        """La ventana llena casi toda la pantalla (no cabe dentro de nada): su barra de título y su ✕ bastan."""
        img, d = self.escritorio()
        items = [self.win10(d, (55, 0, 999, 569), "Windows PowerShell", (1, 36, 86), glyph=(0, 0, 0))]
        items.append(put(d, (70, 40), "PS C:\\Users\\alumne>", fill=(238, 237, 240)))
        got = gui.front(png_of(img), items)
        self.caja(got, (56, 1, 999, 569))
        self.assertEqual(got["title"], "Windows PowerShell")

    def test_tres_consolas_apiladas_gana_la_de_delante(self):
        """Delante una cmd que sobresale de la PowerShell de detrás; entre las dos, otra cmd negra tapada."""
        img, d = self.escritorio()
        items = [self.win10(d, (55, 0, 999, 569), "Windows PowerShell", (1, 36, 86), glyph=(150, 150, 150))]
        items.append(self.win10(d, (200, 160, 960, 540), "Símbolo del sistema", (12, 12, 12), glyph=(150, 150, 150)))
        items.append(self.win10(d, (30, 50, 760, 420), "C:\\Windows\\system32\\cmd.exe", (12, 12, 12)))
        got = gui.front(png_of(img), items)
        self.caja(got, (31, 51, 760, 420))
        self.assertEqual(got["title"], "C:\\Windows\\system32\\cmd.exe")

    def test_dialogo_pequeno_que_sobresale_de_su_ventana(self):
        """«Acerca de Windows»: diálogo gris con solo la ✕, justo debajo de la barra de la PowerShell y saliéndose de
        ella por la izquierda. Su barra no es parte de la de detrás."""
        img, d = self.escritorio()
        items = [self.win10(d, (55, 0, 999, 569), "Windows PowerShell", (1, 36, 86), glyph=(150, 150, 150))]
        items.append(self.win10(d, (38, 32, 496, 455), "Acerca de Windows", (240, 240, 240), buttons=1, scroll=False))
        got = gui.front(png_of(img), items)
        self.caja(got, (39, 33, 496, 455))
        self.assertEqual(got["title"], "Acerca de Windows")

    def explorador(self, close=True):
        """Windows 10 a 1280×800: un Explorador blanco (barra de título blanca) y, encima y dentro de él, una ventana
        pequeña también blanca con su propia barra (título a la izquierda, — ☐ ✕ a la derecha), como «File Association
        Helper». Sin `close`, la de dentro es una tarjeta con marco y un título, pero sin ✕."""
        img, d = canvas(size=(1280, 800), back=(2, 124, 221))
        d.rectangle([0, 760, 1280, 800], fill=(20, 30, 40))
        items = [self.win10(d, (259, 92, 1041, 650), "etc", (255, 255, 255), scroll=False)]
        items.append(put(d, (300, 140), "Nombre"))
        items.append(put(d, (330, 170), "hosts"))
        if close:
            items.append(self.win10(d, (407, 245, 873, 507), "File Association Helper", (255, 255, 255), scroll=False))
        else:
            d.rectangle([407, 245, 873, 507], fill=(255, 255, 255), outline=(120, 120, 120))
            items.append(put(d, (437, 253), "File Association Helper"))
        items.append(put(d, (480, 300), "Nombre de archivo:  lmhosts.sam"))
        d.rectangle([780, 470, 860, 495], fill=(225, 225, 225), outline=(0, 120, 215))
        items.append(put(d, (795, 474), "Buscar"))
        return png_of(img), items

    def test_ventana_pequena_con_barra_propia_encima_del_explorador(self):
        """Foto real: la ventana pequeña, del mismo blanco que el Explorador de detrás, es la de delante."""
        png, items = self.explorador()
        got = gui.front(png, items)
        self.caja(got, (408, 246, 873, 507))
        self.assertEqual(got["title"], "File Association Helper")
        self.assertEqual(gui.front(self.explorador(close=False)[0], self.explorador(close=False)[1])["title"], "etc")

    def test_ventana_sola_sin_cerrar_clasico_sigue_sin_distinguirse(self):
        """Una ventana grande con cabecera pero sin la ✕ clásica (sin otra ventana debajo): como antes, None."""
        img, d = self.escritorio()
        d.rectangle([55, 0, 999, 579], fill=(48, 10, 36))
        d.rectangle([55, 0, 999, 46], fill=(60, 60, 60))
        self.assertIsNone(gui.front(png_of(img)))

    def gnome(self, dialog=False):
        """Ubuntu (GNOME) a 1280×800, como en las fotos reales: Configuración > Sistema delante de una terminal morada. En
        el panel de la derecha, una tarjeta blanca con seis filas (cada una con su «›» al final; una, resaltada). Con
        `dialog`, el diálogo «Shell segura» abierto encima: caja blanca redondeada con el título centrado y la ✕ arriba a
        la derecha; GNOME apenas oscurece lo de detrás (no llega a ser otro color)."""
        def dim(c):
            return tuple(int(v * 0.86) for v in c) if dialog else c

        def cross(cx, cy, fill):
            d.line([cx - 4, cy - 4, cx + 4, cy + 4], fill=fill, width=2)
            d.line([cx + 4, cy - 4, cx - 4, cy + 4], fill=fill, width=2)
        img, d = canvas(size=(1280, 800), back=(18, 18, 18))
        d.rectangle([68, 33, 1280, 800], fill=(35, 9, 47))
        d.rectangle([68, 33, 1280, 77], fill=(48, 48, 48))
        d.rectangle([184, 97, 1161, 734], fill=dim((249, 249, 249)))
        d.rectangle([184, 97, 470, 734], fill=dim((235, 235, 235)))
        items = [put(d, (200, 110), "Configuración", fill=dim((30, 30, 30))), put(d, (790, 110), "Sistema", fill=dim((30, 30, 30)))]
        cross(1135, 117, dim((40, 40, 40)))
        d.rounded_rectangle([515, 165, 1074, 495], 12, fill=dim((225, 225, 225)))       # filas separadas por una raya de 1 px
        rows = ("Región e idioma", "Fecha y hora", "Usuarios", "Escritorio remoto", "Shell segura", "Acerca de")
        for k, name in enumerate(rows):
            y = 167 + 55 * k
            d.rectangle([516, y - 1, 1073, y + 52], fill=dim((248, 248, 248) if k == 4 else (255, 255, 255)))
            items.append(put(d, (557, y + 8), name, fill=dim((30, 30, 30))))
            if k != 4:
                items.append(put(d, (557, y + 28), "Ajustes de " + name.lower(), fill=dim((90, 90, 90))))
            d.text((1045, y + 16), "›", font=FONT, fill=dim((60, 60, 60)))
        if dialog:
            d.rounded_rectangle([494, 286, 851, 546], 12, fill=(249, 249, 249))
            items = [it for it in items if not inside((it["x"] + it["w"] / 2, it["y"] + it["h"] / 2), (494, 286, 851, 546))]
            items.append(put(d, (628, 298), "Shell segura", fill=(30, 30, 30)))
            cross(830, 308, (40, 40, 40))
            d.rectangle([506, 416, 839, 467], fill=(254, 254, 254))
            d.rectangle([506, 471, 839, 522], fill=(255, 255, 255))
            items += [put(d, (520, 432), "Shell segura", fill=(30, 30, 30)), put(d, (520, 487), "Inicio de sesion", fill=(30, 30, 30))]
        return png_of(img), items

    def test_una_tarjeta_de_filas_dentro_de_configuracion_no_es_una_ventana(self):
        """Fotos reales: la tarjeta blanca con la lista de filas (cada una acaba en «›») no es la ventana de delante,
        aunque una fila resaltada la haga parecer una caja con su barra arriba: lo es la ventana de Configuración."""
        png, items = self.gnome()
        got = gui.front(png, items)
        self.caja(got, (184, 97, 1162, 735))
        self.assertEqual(got["title"], "Sistema")

    def test_dialogo_de_gnome_sin_oscurecer_lo_de_detras(self):
        """Foto real: el diálogo «Shell segura» (título centrado, ✕ arriba a la derecha) sobre Configuración, que apenas
        se oscurece. Es la ventana de delante, no una mezcla con la tarjeta de detrás."""
        png, items = self.gnome(dialog=True)
        got = gui.front(png, items)
        self.caja(got, (494, 286, 852, 547))
        self.assertEqual(got["title"], "Shell segura")

    # Kali (XFCE, tema oscuro): panel oscuro arriba, fondo azul con bloques lisos de otros azules.
    def kali(self):
        img, d = canvas(size=(1000, 620), back=(50, 98, 181))
        d.rectangle([0, 0, 1000, 33], fill=(43, 56, 84))
        d.polygon([(0, 300), (200, 250), (260, 600), (0, 620)], fill=(30, 70, 150))
        return img, d

    def test_fondo_con_bloques_lisos_sin_barra_da_none(self):
        """Un bloque liso del dibujo del fondo, sin título ni barra ni botones, no es una ventana."""
        img, d = self.kali()
        d.rectangle([246, 385, 471, 590], fill=(10, 73, 154))
        self.assertIsNone(gui.front(png_of(img), []))

    def terminal_kali(self, d, x0=230, y0=35):
        """QTerminal: borde oscuro de 1 px, barra oscura con el título centrado y tres botones redondos a la derecha (el
        de cerrar azul con su ✕), menú debajo y cuerpo medio transparente (no liso). Se sale de la pantalla por abajo y
        por la derecha."""
        W, H = 1000, 620
        d.rectangle([x0 - 1, y0, W, H], fill=(17, 18, 23))
        d.rectangle([x0 + 1, y0 + 2, W, H], fill=(35, 37, 46))
        for y in range(y0 + 56, H):                                       # el fondo que se transparenta
            d.line([(x0 + 1, y), (W, y)], fill=(52, 41, 36) if y % 2 else (60, 46, 40))
        for k, cx in enumerate((W - 70, W - 46, W - 22)):
            d.ellipse([cx - 7, y0 + 9, cx + 6, y0 + 22], fill=(35, 108, 230) if k == 2 else (51, 55, 68))
        d.line([W - 25, y0 + 12, W - 19, y0 + 18], fill=(255, 255, 255), width=2)
        d.line([W - 19, y0 + 12, W - 25, y0 + 18], fill=(255, 255, 255), width=2)
        items = [put(d, (560, y0 + 8), "kali@kali: ~", fill=(220, 220, 220))]
        items += [put(d, (x0 + 14, y0 + 34), "Session", fill=(230, 230, 230)),
                  put(d, (x0 + 80, y0 + 34), "Actions", fill=(230, 230, 230))]
        items.append(put(d, (x0 + 14, y0 + 70), "(kali@kali)-[~]", fill=(80, 140, 230)))
        return items

    def test_terminal_oscura_de_kali_que_se_sale_de_la_pantalla(self):
        img, d = self.kali()
        items = self.terminal_kali(d)
        png = png_of(img)
        got = gui.front(png, items)
        self.caja(got, (230, 37, 1000, 620))
        self.assertEqual(got["title"], "kali@kali: ~")
        box = gui.window(png, items, "kali@kali")                        # `dins "kali@kali"`: la terminal, no la pantalla
        self.assertTrue(box and all(abs(a - b) <= 4 for a, b in zip(box, (230, 37, 1000, 620))), box)

    def test_terminal_kali_sin_textos_lee_el_titulo_de_la_barra(self):
        img, d = self.kali()
        items = self.terminal_kali(d)
        from unittest import mock
        with mock.patch.object(ocr, "read", return_value=items):
            got = gui.front(png_of(img))
        self.caja(got, (230, 37, 1000, 620))
        self.assertEqual(got["title"], "kali@kali: ~")

    def test_dos_puntos_redondos_en_el_fondo_no_son_botones(self):
        """Dos círculos iguales sobre una zona lisa, sin título al lado: no hay ventana."""
        img, d = self.kali()
        for cx in (900, 924):
            d.ellipse([cx - 7, 44, cx + 6, 57], fill=(51, 55, 68))
        self.assertIsNone(gui.front(png_of(img), []))

    def test_window_por_titulo(self):
        png, items = self.escena()
        box = gui.window(png, items, "Cableada")
        self.assertTrue(abs(box[0] - 260) <= 4 and abs(box[3] - 420) <= 4, box)
        self.assertIsNone(gui.window(png, items, "Calculadora"))
        self.assertIsNotNone(gui.window(png, items, "Cableáda"))           # tolera lo que el lector lea mal


class Puntos(unittest.TestCase):
    H = {"x": 200.0, "y": 100.0, "left": 150.0, "right": 250.0, "top": 92.0, "bottom": 108.0, "h": 16.0}

    def test_near_por_defecto(self):
        self.assertEqual(gui.near(self.H, "sobre"), (200, 60))        # 2,5 veces el alto, hacia arriba
        self.assertEqual(gui.near(self.H, "sota"), (200, 140))
        self.assertEqual(gui.near(self.H, "esquerra"), (120, 100))    # medio ancho + 30 px
        self.assertEqual(gui.near(self.H, "dreta"), (280, 100))

    def test_near_con_distancia(self):
        self.assertEqual(gui.near(self.H, "sobre", 50), (200, 50))
        self.assertEqual(gui.near(self.H, "dreta", 10), (210, 100))
        with self.assertRaises(ValueError):
            gui.near(self.H, "encima")

    def test_mark_pinta_el_recuadro_y_no_toca_lo_demas(self):
        img, _ = canvas(size=(200, 120), back=(255, 255, 255))
        out = Image.open(io.BytesIO(gui.mark(png_of(img), [(50, 40, 120, 80)]))).convert("RGB")
        self.assertEqual(out.size, (200, 120))
        self.assertEqual(out.getpixel((85, 38)), (220, 0, 0))             # el borde de arriba, por fuera de la caja
        self.assertEqual(out.getpixel((85, 60)), (255, 255, 255))         # dentro: igual
        self.assertEqual(out.getpixel((10, 10)), (255, 255, 255))
        blue = Image.open(io.BytesIO(gui.mark(png_of(img), [(50, 40, 120, 80)], color=(0, 0, 255), width=1))).convert("RGB")
        self.assertEqual(blue.getpixel((49, 60)), (0, 0, 255))

    def test_crop_con_margen_y_sin_salirse(self):
        img, _ = canvas(size=(200, 120))
        png = png_of(img)
        self.assertEqual(Image.open(io.BytesIO(gui.crop(png, (50, 40, 120, 80)))).size, (82, 52))
        self.assertEqual(Image.open(io.BytesIO(gui.crop(png, (50, 40, 120, 80), pad=0))).size, (70, 40))
        self.assertEqual(Image.open(io.BytesIO(gui.crop(png, (0, 0, 30, 30), pad=10))).size, (40, 40))
        self.assertEqual(Image.open(io.BytesIO(gui.crop(png, (180, 100, 200, 120), pad=10))).size, (30, 30))

    def test_quiet_spot_busca_lo_liso(self):
        img, d = canvas(size=(1280, 800), back=(255, 255, 255))
        for y in range(250, 700, 12):                                   # texto por toda la parte central, salvo una zona
            d.text((300, y), "texto texto texto texto texto texto texto texto texto texto", font=FONT, fill=(0, 0, 0))
        d.rectangle([860, 380, 1100, 620], fill=(255, 255, 255))
        x, y = gui.quiet_spot(png_of(img))
        patch = img.crop((x - 16, y - 16, x + 16, y + 16))
        self.assertEqual(patch.getextrema(), ((255, 255), (255, 255), (255, 255)), (x, y))

    def test_imagen_que_no_es_imagen(self):
        with self.assertRaises(ValueError):
            gui.front(b"no es un png")


if __name__ == "__main__":
    unittest.main()
