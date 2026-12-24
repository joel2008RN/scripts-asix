"""Pruebas de `undo.py`: reconocer qué ha hecho la última acción (un menú, un diálogo, otra ventana, un interruptor…), con qué
se puede volver atrás sin riesgo (el botón de cancelar, el cerrojo de Alt+F4) y si la pantalla ya vuelve a estar como antes.

Las pantallas son imágenes PIL pequeñas (640x400) y los textos se dan ya leídos (`testkit.box`): el lector no corre. La
ventana de delante se da tal como la daría `gui.front`, con un título FALSO a propósito donde importa (nadie debe creérselo).

    .venv/bin/python -m unittest tests_undo -v
"""
import testkit  # noqa: F401
import io
import unittest

from PIL import Image, ImageDraw, ImageFont

import core
import gui
import undo
from testkit import box, fake_fronts, fake_toggle

FONT = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 12)
SIZE = (640, 400)
DESK, WIN, DIM, WHITE, PANE = (40, 60, 90), (235, 235, 235), (120, 120, 120), (255, 255, 255), (200, 220, 245)
MAIN = (20, 20, 620, 380)          # la ventana de la práctica (casi toda la pantalla)


def png(*shapes):
    """Una pantalla: escritorio y, encima, cada forma (caja, color, textos [(x, y, texto)])."""
    img = Image.new("RGB", SIZE, DESK)
    d = ImageDraw.Draw(img)
    for rect, col, texts in shapes:
        d.rectangle(rect, fill=col, outline=(60, 60, 60))
        for x, y, t in texts:
            d.text((x, y), t, fill=(20, 20, 20), font=FONT)
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def front(rect, title="Region e idioma"):
    return {"box": tuple(rect), "title": title}


def side(b, a, point=(300, 200), fn="clic_text", wanted=False):
    """`undo.kind` con la foto de antes (`b`) y la de ahora (`a`): (png, items, front, toggle) cada una."""
    pack = lambda t: {"png": t[0], "items": t[1], "front": t[2], "toggle": t[3] if len(t) > 3 else None}  # noqa: E731
    return undo.kind(fn, point, pack(b), dict(pack(a), state=None), SIZE, wanted)


# lo de antes del caso real: Configuración en «Sistema», con sus filas
ROWS = [box("Configuración", 30, 26, 100), box("Sistema", 300, 26, 60), box("Region e idioma", 220, 70, 120),
        box("Fecha y hora", 220, 110, 100), box("Shell segura", 220, 150, 100), box("Acceso a la red por SSH", 220, 168, 180)]
BEFORE = png((MAIN, WIN, [(30, 26, "Configuración"), (300, 26, "Sistema"), (220, 70, "Region e idioma"),
                          (220, 110, "Fecha y hora"), (220, 150, "Shell segura"), (220, 168, "Acceso a la red por SSH")]))


class Kind(unittest.TestCase):
    def test_dialogo_dentro_de_su_ventana_con_el_titulo_de_los_textos_nuevos(self):
        dlg = (170, 110, 470, 290)
        after = png((MAIN, DIM, [(220, 70, "Region e idioma")]),
                    (dlg, PANE, [(250, 120, "Shell segura"), (190, 160, "Comando SSH")]))
        items = [box("Region e idioma", 220, 70, 120), box("Shell segura", 250, 120, 90), box("Comando SSH", 190, 160, 100)]
        got = side((BEFORE, ROWS, front(MAIN, "Sistema")), (after, items, front(dlg)), point=(260, 172))
        self.assertEqual((got["kind"], got["box"], got["src"]), ("dialog", dlg, "front"))
        self.assertEqual(got["title"], "Shell segura")          # no «Region e idioma», que es lo que dice gui.front
        self.assertEqual(undo.what(got), "el diálogo «Shell segura»")

    def test_menu_pequeno_junto_al_punto_aunque_la_caja_de_delante_no_cambie(self):
        # añadido C: gui.front da la misma ventana antes y después; los textos nuevos forman la superficie y mandan
        menu = (300, 175, 420, 245)
        after = png((MAIN, WIN, [(220, 150, "Shell segura")]), (menu, WHITE, [(310, 180, "Abrir"), (310, 200, "Copiar"),
                                                                              (310, 220, "Propiedades")]))
        items = ROWS + [box("Abrir", 310, 180, 50), box("Copiar", 310, 200, 50), box("Propiedades", 310, 220, 80)]
        got = side((BEFORE, ROWS, front(MAIN)), (after, items, front(MAIN)), point=(300, 172))
        self.assertEqual((got["kind"], got["src"]), ("menu", "texts"))
        self.assertEqual(got["title"], "")      # (segundo añadido, F) un menú no tiene título: «Abrir» es su primera entrada

    def test_menu_de_clic_derecho_con_textos_releidos_lejos(self):
        # V4 de verdad: con el menú abierto, el lector lee un poco distinto el título de la ventana («|etc» → «=|etc») y el
        # buscador de la barra de tareas («aquí» → «aquf»). No son nuevos: la caja de lo nuevo es la del menú, no media pantalla
        menu = (300, 175, 440, 300)
        old = [box("|etc", 30, 26, 40), box("hosts", 220, 168, 60), box("Escribe aquí para buscar.", 30, 383, 180)]
        before = png((MAIN, WIN, [(30, 26, "|etc"), (220, 168, "hosts")]))
        after = png((MAIN, WIN, [(28, 26, "=|etc"), (220, 168, "hosts")]),
                    (menu, WHITE, [(310, 180, "Abrir con"), (310, 205, "Compartir"), (310, 230, "Enviar a"), (310, 255, "Cortar"),
                                   (310, 280, "Propiedades")]))
        items = [box("=|etc", 28, 26, 44), box("hosts", 220, 168, 60), box("O Escribe aquf para buscar.", 18, 383, 197),
                 box("Abrir con", 310, 180, 70), box("Compartir", 310, 205, 70), box("Enviar a", 310, 230, 60),
                 box("Cortar", 310, 255, 50), box("Propiedades", 310, 280, 90)]
        got = side((before, old, front(MAIN, "etc")), (after, items, front(MAIN, "etc")), point=(250, 176), fn="clic_dret_text")
        self.assertEqual((got["kind"], got["title"]), ("menu", ""))
        self.assertTrue(got["box"][0] >= 290 and got["box"][1] >= 165 and got["box"][3] <= 310, got["box"])
        self.assertEqual(undo.what(got), "un menú")

    def test_ventana_grande_nueva_fuera(self):
        left, new = (10, 10, 300, 390), (330, 20, 630, 380)
        b = png((left, WIN, [(20, 14, "Archivos"), (20, 60, "notas.txt")]))
        a = png((left, WIN, [(20, 14, "Archivos"), (20, 60, "notas.txt")]), (new, WHITE, [(340, 24, "notas.txt - Bloc de notas"),
                                                                                         (340, 60, "hola")]))
        items0 = [box("Archivos", 20, 14, 70), box("notas.txt", 20, 60, 70)]
        items1 = items0 + [box("notas.txt - Bloc de notas", 340, 24, 180), box("hola", 340, 60, 40)]
        got = side((b, items0, front(left)), (a, items1, front(new, "Archivos")), point=(40, 66), fn="doble_clic_text")
        self.assertEqual((got["kind"], got["box"], got["title"]), ("window", new, "notas.txt - Bloc de notas"))

    def test_ventana_ya_vista_que_pasa_delante_es_focus(self):
        a_box, b_box = (10, 10, 360, 390), (200, 40, 630, 380)
        before = png((b_box, PANE, [(400, 44, "Documentos")]), (a_box, WIN, [(20, 14, "Editor")]))
        after = png((a_box, WIN, [(20, 14, "Editor")]), (b_box, PANE, [(400, 44, "Documentos"), (210, 90, "informe.txt"),
                                                                         (210, 120, "notas.txt")]))
        items0 = [box("Documentos", 400, 44, 90), box("Editor", 20, 14, 60)]
        items1 = [box("Editor", 20, 14, 60), box("Documentos", 400, 44, 90), box("informe.txt", 210, 90, 80),
                  box("notas.txt", 210, 120, 70)]
        got = side((before, items0, front(a_box)), (after, items1, front(b_box)), point=(500, 300))
        # el título calculado sale de lo que antes quedaba tapado («informe.txt»), pero su barra («Documentos») ya se veía
        self.assertEqual(got["kind"], "focus")
        as_window = dict(got, kind="window")
        self.assertFalse(undo.may_close(as_window, front(b_box), front(b_box), front(a_box), items0, [], before, after))

    def test_dialogo_con_el_nombre_del_renglon_pulsado_no_es_focus(self):
        # V1 de verdad: la caja de `gui.front` sube más que el diálogo y arriba se ve, oscurecida y en su sitio, la ventana
        # de detrás («Region e idioma»). El título nuevo es el renglón pulsado: lo ha abierto el clic, no estaba detrás
        rows = [(220, 30, "Region e idioma"), (220, 70, "Fecha y hora"), (220, 150, "Shell segura")]
        main, dlg = (110, 20, 630, 300), (180, 200, 460, 350)
        before = png((main, WIN, rows))
        after = png((main, DIM, rows), (dlg, PANE, [(280, 210, "Shell segura"), (200, 260, "Comando SSH")]))
        items0 = [box(t, x, y, 100) for x, y, t in rows]
        items1 = items0 + [box("Shell segura", 280, 210, 90), box("Comando SSH", 200, 260, 100)]
        got = side((before, items0, front(main)), (after, items1, front((90, 20, 620, 360))), point=(260, 156))
        self.assertEqual((got["kind"], got["title"]), ("window", "Shell segura"))
        # con el clic en otro sitio (sin texto), lo de arriba que ya se veía sigue diciendo «estaba detrás»
        got = side((before, items0, front(main)), (after, items1, front((90, 20, 620, 360))), point=(300, 250))
        self.assertEqual(got["kind"], "focus")

    def test_mismo_marco_con_otro_contenido_es_navigate(self):
        pane = (210, 50, 615, 375)
        texts = [(220, 60 + 40 * n, f"Opcion numero {n} de la red") for n in range(8)] + [(420, 350, "Avanzado del todo")]
        after = png((MAIN, WIN, [(30, 26, "Configuración")]), (pane, PANE, texts))
        items = [box("Configuración", 30, 26, 100)] + [box(t, x, y, 180) for x, y, t in texts]
        got = side((BEFORE, ROWS, front(MAIN)), (after, items, front(MAIN)), point=(60, 120))
        self.assertEqual(got["kind"], "navigate")
        self.assertEqual(undo.what(got), "otro apartado de la ventana")

    def test_interruptor_de_encendido_a_apagado(self):
        a = png((MAIN, WIN, [(220, 150, "Shell segura")]), ((560, 148, 600, 166), (90, 90, 90), []))
        b = png((MAIN, WIN, [(220, 150, "Shell segura")]), ((560, 148, 600, 166), (60, 140, 230), []))
        sw = lambda state: {"x": 580, "y": 157, "kind": "switch", "state": state, "box": (560, 148, 600, 166)}  # noqa: E731
        got = side((b, ROWS, front(MAIN), sw(True)), (a, ROWS, front(MAIN), sw(False)), point=(260, 157))
        self.assertEqual(got["kind"], "toggle")
        self.assertEqual(undo.what(got), "el interruptor de esa fila")

    def test_solo_parpadea_el_cursor_o_pasa_el_reloj_es_nothing(self):
        clock0 = png((MAIN, WIN, []), ((300, 2, 340, 13), DESK, [(302, 1, "18:27")]))
        clock1 = png((MAIN, WIN, []), ((300, 2, 340, 13), DESK, [(302, 1, "18:28")]), ((400, 300, 401, 314), (0, 0, 0), []))
        got = side((clock0, [box("lun 18:27", 290, 1, 60)], front(MAIN)), (clock1, [box("lun 18:28", 290, 1, 60)], front(MAIN)))
        self.assertEqual(got["kind"], "nothing")

    def test_se_necesita_autenticacion_es_del_alumno(self):
        dlg = (170, 110, 470, 290)
        a = png((MAIN, DIM, []), (dlg, WHITE, [(200, 120, "Se necesita autenticación"), (200, 200, "Contraseña")]))
        items = [box("Se necesita autenticación", 200, 120, 180), box("Contraseña", 200, 200, 90)]
        self.assertEqual(side((BEFORE, ROWS, front(MAIN)), (a, items, front(dlg)))["kind"], "student")

    def test_panel_grande_pegado_al_punto_abajo_a_la_izquierda_es_menu(self):
        # añadido A: el buscador de la barra de tareas; ni pequeño, ni centrado, ni dentro de la ventana, ni visto por front
        win, panel = (300, 20, 630, 300), (0, 150, 240, 385)
        b = png((win, WIN, [(310, 24, "Explorador")]), ((0, 386, 640, 400), (20, 20, 20), []))
        results = [(10, 160 + 30 * n, f"Resultado {n}") for n in range(7)]
        a = png((win, WIN, [(310, 24, "Explorador")]), (panel, (30, 30, 30), results), ((0, 386, 640, 400), (20, 20, 20), []))
        items0 = [box("Explorador", 310, 24, 80), box("Escribe aquí para buscar.", 8, 388, 160, 10)]
        items1 = items0 + [box(f"Resultado {n}", 10, 160 + 30 * n, 200) for n in range(7)]
        for fb, fa in ((front(win), front(win)), (None, None)):
            got = side((b, items0, fb), (a, items1, fa), point=(60, 393))
            self.assertEqual(got["kind"], "menu", (fb, got))
            self.assertEqual(undo.MOVES[got["kind"]], ("escape", "escape"))

    def test_sin_ventana_delante_un_dialogo_centrado_es_dialog(self):
        # añadido C: gui.front no ve nada antes; lo nuevo centrado y pequeño es un diálogo, nunca una ventana a cerrar
        dlg = (190, 120, 450, 290)
        b = png()
        a = png((dlg, WHITE, [(200, 130, "Aviso"), (200, 200, "No hay red")]))
        items = [box("Aviso", 200, 130, 50), box("No hay red", 200, 200, 80)]
        got = side((b, [], None), (a, items, front(dlg)), point=(20, 20))
        self.assertEqual((got["kind"], got["title"]), ("dialog", "Aviso"))


    def test_otro_apartado_con_pocos_textos_en_la_misma_ventana_no_es_algo_abierto(self):
        # el clic BUENO cambia de apartado: pocos textos nuevos junto al punto, pero se ha ido lo de alrededor
        after = png((MAIN, WIN, [(30, 26, "Configuración"), (300, 26, "Sistema"), (220, 110, "Cableado"), (220, 130, "Conectado"),
                                 (220, 150, "VPN")]))
        items = [box("Configuración", 30, 26, 100), box("Sistema", 300, 26, 60), box("Cableado", 220, 110, 80),
                 box("Conectado", 220, 130, 80), box("VPN", 220, 150, 40)]
        got = side((BEFORE, ROWS, front(MAIN)), (after, items, front(MAIN)), point=(230, 100))
        self.assertNotIn(got["kind"], undo.SURFACE)
        self.assertEqual(undo.MOVES[got["kind"]], ())

    def test_una_notificacion_lejos_del_clic_no_la_ha_abierto_el_clic(self):
        texts = [(30, 26, "Configuración"), (300, 26, "Sistema"), (220, 70, "Region e idioma"), (220, 110, "Fecha y hora"),
                 (220, 150, "Shell segura"), (220, 168, "Acceso a la red por SSH")]
        after = png((MAIN, WIN, texts), ((380, 300, 610, 360), WHITE, [(390, 310, "Actualizaciones disponibles"),
                                                                       (390, 330, "Hay 3 actualizaciones")]))
        items = ROWS + [box("Actualizaciones disponibles", 390, 310, 200), box("Hay 3 actualizaciones", 390, 330, 180)]
        got = side((BEFORE, ROWS, front(MAIN)), (after, items, front(MAIN)), point=(260, 118))
        self.assertNotIn(got["kind"], undo.SURFACE)

    def test_sin_ventana_delante_despues_un_cambio_de_contenido_no_es_cerrada(self):
        # añadido C: `gui.front` no ve nada después; si siguen la mayoría de los textos de la ventana, no se ha cerrado
        # (volver a lanzar el programa abriría otro encima). Si se han ido todos, sí
        after = png((MAIN, PANE, [(30, 26, "Configuración"), (300, 26, "Sistema"), (220, 70, "Region e idioma"),
                                  (220, 110, "Fecha y hora"), (220, 150, "Pantallas")]))
        items = ROWS[:4] + [box("Pantallas", 220, 150, 80)]
        self.assertEqual(side((BEFORE, ROWS, front(MAIN)), (after, items, None), point=(260, 172))["kind"], "unknown")
        self.assertEqual(side((BEFORE, ROWS, front(MAIN)), (png(), [], None), point=(260, 172))["kind"], "closed")


class Cancel(unittest.TestCase):
    BOX = (100, 100, 400, 300)

    def test_encuentra_cancelar_dentro_e_ignora_el_de_fuera(self):
        items = [box("Aceptar", 120, 260, 60), box("Cancelar", 300, 260, 60), box("Cancelar", 500, 30, 60)]
        hit = undo.cancel_button(items, self.BOX)
        self.assertEqual((hit["text"], hit["x"], hit["y"], hit["loose"]), ("Cancelar", 330, 268, False))
        self.assertEqual(undo.cancel_button([box("Cancel·la", 300, 260, 60)], self.BOX)["text"], "Cancel·la")
        self.assertEqual(undo.cancel_button([box("Ahora no", 300, 260, 60)], self.BOX)["text"], "Ahora no")

    def test_dos_distintos_ninguno(self):
        self.assertIsNone(undo.cancel_button([box("Cancelar", 300, 260, 60), box("Cerrar", 200, 260, 60)], self.BOX))

    def test_nunca_aceptar_ni_lo_que_se_le_parece(self):
        for text in ("Aceptar", "No", "No guardar", "Descartar", "Cerrar sin guardar", "Cancelar suscripción", "Cerrar sesión",
                     "OK", "Sí", "Eliminar"):
            self.assertIsNone(undo.cancel_button([box(text, 300, 260, 120)], self.BOX), text)
        self.assertIsNone(undo.cancel_button([box("Cancelar", 300, 260, 60)], None))


class MayClose(unittest.TestCase):
    OLD, NEW = (10, 10, 300, 390), (330, 20, 630, 380)

    def setUp(self):
        self.b = png((self.OLD, WIN, [(20, 14, "Archivos")]))
        self.a = png((self.OLD, WIN, [(20, 14, "Archivos")]), (self.NEW, WHITE, [(340, 24, "notas.txt - Bloc de notas")]))
        self.items0 = [box("Archivos", 20, 14, 70)]
        self.eff = {"kind": "window", "src": "front", "box": self.NEW, "title": "notas.txt - Bloc de notas",
                    "top": ["notas.txt - Bloc de notas"]}

    def ok(self, eff=None, fa=None, again=None, fb=None, items0=None, terms=(), a=None):
        fa = front(self.NEW) if fa is None else fa
        again = fa if again is None else again
        fb = front(self.OLD) if fb is None else fb
        return undo.may_close(eff or self.eff, fa or None, again, fb, self.items0 if items0 is None else items0, list(terms),
                              self.b, a or self.a)

    def test_ventana_nueva_de_verdad(self):
        self.assertTrue(self.ok())

    def test_cada_condicion_lo_impide(self):
        self.assertFalse(self.ok(fa={}))                                                     # escritorio: no hay ventana delante
        self.assertFalse(self.ok(items0=self.items0 + [box("notas.txt - Bloc de notas", 20, 60, 180)]))      # título ya visto
        self.assertFalse(self.ok(fb=front(self.NEW)))                                        # la misma caja que la de antes
        self.assertFalse(self.ok(fb=front((300, 10, 640, 395))))                             # cae dentro de la de antes
        user = dict(self.eff, title="alumne@client01: ~", top=["alumne@client01: ~"])
        self.assertFalse(self.ok(eff=user))                                                  # una terminal
        self.assertFalse(self.ok(eff=dict(self.eff, title="Windows PowerShell", top=[])))
        self.assertFalse(self.ok(terms=[(400, 100, 500, 200)]))                              # la terminal de la app dentro
        self.assertFalse(self.ok(eff=dict(self.eff, kind="dialog")))
        self.assertFalse(self.ok(again=front((330, 60, 630, 390))))                          # cambia entre las dos miradas
        self.assertFalse(self.ok(eff=dict(self.eff, title="", top=[])))                      # sin título
        self.assertFalse(self.ok(a=self.b))                                                  # su sitio no ha cambiado

    def test_sin_ventana_antes_nunca(self):
        # añadido C: gui.front dio None antes (le pasa con una PowerShell grande pegada arriba): nunca Alt+F4
        self.assertFalse(undo.may_close(self.eff, front(self.NEW), front(self.NEW), None, self.items0, [], self.b, self.a))


class Back(unittest.TestCase):
    def setUp(self):
        arrow = ((300, 200, 306, 212), (0, 0, 0), [])                       # el ratón, en el sitio de antes
        self.before = png((MAIN, WIN, [(220, 150, "Shell segura")]), arrow)
        self.again = png((MAIN, WIN, [(220, 150, "Shell segura")]), arrow)
        self.piece = png((MAIN, WIN, [(220, 150, "Shell segura")]), ((170, 110, 470, 160), PANE, []), arrow)

    def test_dialogo_cerrado_y_raton_devuelto(self):
        self.assertTrue(undo.is_back(self.before, self.again, front(MAIN), front(MAIN, "Otra cosa"), None, None, None))

    def test_queda_un_trozo_del_dialogo(self):
        self.assertFalse(undo.is_back(self.before, self.piece, front(MAIN), front(MAIN), None, None, None))

    def test_otra_ventana_delante_o_del_alumno(self):
        self.assertFalse(undo.is_back(self.before, self.again, front(MAIN), front((170, 110, 470, 290)), None, None, None))
        self.assertFalse(undo.is_back(self.before, self.again, front(MAIN), None, None, None, None))
        student = {"kind": "auth", "who": "student"}
        self.assertFalse(undo.is_back(self.before, self.again, front(MAIN), front(MAIN), student, None, None))

    def test_el_interruptor_no_es_el_de_antes(self):
        on, off = {"x": 580, "y": 157, "state": True}, {"x": 580, "y": 157, "state": False}
        self.assertFalse(undo.is_back(self.before, self.again, front(MAIN), front(MAIN), None, on, off))
        self.assertTrue(undo.is_back(self.before, self.again, front(MAIN), front(MAIN), None, on, dict(on)))

    def test_sin_ventana_se_compara_la_pantalla_entera(self):
        # añadido C: con fb None, cualquier resto en cualquier sitio cuenta
        panel = png((MAIN, WIN, [(220, 150, "Shell segura")]), ((0, 150, 240, 385), (30, 30, 30), []),
                    ((300, 200, 306, 212), (0, 0, 0), []))
        self.assertTrue(undo.is_back(self.before, self.again, None, None, None, None, None))
        self.assertFalse(undo.is_back(self.before, panel, None, None, None, None, None))

    def test_un_panel_fuera_de_la_ventana_tambien_tiene_que_irse(self):
        win = (300, 20, 630, 300)
        b = png((win, WIN, []))
        a = png((win, WIN, []), ((0, 150, 240, 385), (30, 30, 30), []))
        self.assertTrue(undo.is_back(b, a, front(win), front(win), None, None, None))             # mirando solo la ventana
        self.assertFalse(undo.is_back(b, a, front(win), front(win), None, None, None, surf=(0, 150, 240, 385)))


class Texts(unittest.TestCase):
    def test_regla_de_los_12_px_y_textos_movidos(self):
        old = [box("Shell segura", 100, 100, 90), box("Red", 100, 140, 30)]
        new = undo.new_texts(old, [box("Shell segura", 110, 108, 90), box("Red", 100, 170, 30), box("VPN", 100, 200, 30),
                                   box("ab", 300, 300, 20), box("23 de dic 18:28", 300, 2, 100), box("Bluetooth", 100, 230, 80)])
        self.assertEqual([it["text"] for it in new], ["Red", "VPN", "Bluetooth"])      # «Red» se ha movido 30 px: nuevo

    def test_titulo_el_mas_alto_dentro_de_la_caja(self):
        new = [box("Fuera", 10, 10, 50), box("Comando", 200, 200, 80), box("Shell segura", 200, 130, 90), box("12", 200, 100, 20)]
        self.assertEqual(undo.title_in(new, (150, 90, 450, 300)), "Shell segura")
        self.assertEqual(undo.title_in([], (150, 90, 450, 300)), "")
        self.assertEqual(undo.title_in(new, None), "")

    def test_palabras_compartidas(self):
        self.assertFalse(undo.shared_word("Shell segura", ["Red", "Cableado|VPN", "Configuración"]))
        self.assertTrue(undo.shared_word("Configuración de red", "configuracion"))
        self.assertTrue(undo.shared_word("Cableado", "Cableado|VPN"))
        self.assertFalse(undo.shared_word("la red", "de la"))          # menos de 3 letras no cuentan


# SEGUNDO AÑADIDO, N: una hoja de Propiedades que YA estaba (con Aceptar y Cancelar) y solo cambia por dentro
SHEET, BEHIND = (60, 30, 580, 370), (20, 10, 620, 390)
SHEET_ITEMS = [box("Propiedades de Ethernet", 70, 36, 160), box("General", 80, 60, 50), box("Opciones", 140, 60, 60),
               box("Aceptar", 400, 345, 60), box("Cancelar", 480, 345, 60)]
GENERAL = SHEET_ITEMS + [box("Fecha y hora", 90, 110, 100)]
OPTIONS = SHEET_ITEMS + [box("Velocidad del enlace", 90, 84, 140), box("Modo de ahorro", 90, 110, 110),
                         box("Prioridad VLAN", 90, 136, 110)]


def sheet(items, pane=WIN):
    texts = [(it["x"], it["y"], it["text"]) for it in items]
    return png((BEHIND, WIN, []), (SHEET, WIN, []), ((70, 76, 570, 330), pane, []), (SHEET, None, texts))


# V4 caso 2 (Windows de verdad), con la MISMA geometría que la pareja de fotos (1280x800) y fabricado aquí: el doble clic en
# «lmhosts.sam» abre «File Association Helper», una ventana pequeña de otro programa con barra propia (título a la izquierda
# y × a la derecha), dentro del Explorador; `gui.front` sigue dando el Explorador y un trozo de «Archivo SAM» que la ventana
# deja a medias («to SAM») queda arriba a la derecha de lo nuevo
BIG, EXPLORER, HELPER = (1280, 800), (258, 91, 1042, 650), (407, 245, 873, 507)


def etc_items(helper=False):
    items = [box("etc", 300, 96, 30), box("Nombre", 455, 200, 60), box("Tipo", 838, 200, 40)]
    for name, y in (("hosts", 220), ("lmhosts.sam", 242), ("networks", 264), ("protocol", 284), ("services", 306)):
        items += [box(name, 455, y, 70), box("07/12/2019 10:12", 693, y, 95), box("Archivo SAM" if "." in name else "Archivo",
                                                                                     838, y, 75 if "." in name else 45)]
    if not helper:
        return items
    covered = lambda it: it["x"] < HELPER[2] and it["x"] + it["w"] > HELPER[0] and HELPER[1] <= it["y"] + 8 <= HELPER[3]  # noqa
    return [it for it in items if not covered(it)] + [
        box("to SAM", 872, 243, 39, 14), box("×", 841, 251, 17, 17), box("File Association Helper", 414, 253, 125, 17),
        box("No se ha podido encontrar el software para abrir este archivo:", 486, 295, 301, 11),
        box("Nombre de archivo: lmhosts.sam", 485, 314, 174, 17), box("Que desea hacer?", 447, 345, 97, 14),
        box("Buscar en la web un software adecuado para abrir este archivo.", 485, 365, 358, 20),
        box("Buscar a traves de Windows.", 486, 411, 175, 17), box("Buscar", 795, 467, 38, 15)]


def etc_png(helper=False, close_mark=True, sel=None, extra=()):
    """`sel`: la fila seleccionada (resaltada en azul, como en el Explorador de verdad); `extra`: textos (box) que el diálogo
    pinta más tarde."""
    img = Image.new("RGB", BIG, DESK)
    d = ImageDraw.Draw(img)
    d.rectangle(EXPLORER, fill=WHITE, outline=(60, 60, 60))
    for it in etc_items():
        if it["text"] == sel:
            d.rectangle((EXPLORER[0] + 2, it["y"] - 3, EXPLORER[2] - 2, it["y"] + 17), fill=(204, 232, 255))
    for it in etc_items():
        d.text((it["x"], it["y"]), it["text"], fill=(20, 20, 20), font=FONT)
    if helper:
        d.rectangle(HELPER, fill=WHITE, outline=(40, 40, 40))
        for it in etc_items(True):
            if HELPER[0] <= it["x"] <= HELPER[2] and HELPER[1] <= it["y"] <= HELPER[3] and (close_mark or it["text"] != "×"):
                d.text((it["x"], it["y"]), it["text"], fill=(20, 20, 20), font=FONT)
        for it in extra:
            d.rectangle((it["x"] - 4, it["y"] - 3, it["x"] + it["w"] + 4, it["y"] + it["h"] + 3), outline=(90, 90, 90))
            d.text((it["x"], it["y"]), it["text"], fill=(20, 20, 20), font=FONT)
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


class NuevaDeVerdad(unittest.TestCase):
    """Segundo añadido, N e I: qué se puede cerrar. Una hoja que ya estaba no se cierra nunca; una ventana pequeña con barra
    propia es un diálogo (con su título de verdad), y su Alt+F4 tiene un cerrojo propio."""

    def test_cambio_de_pestana_en_una_hoja_con_aceptar_y_cancelar_no_es_un_menu(self):
        # el contenido nuevo sale pegado a la pestaña y tapa al de antes: sin nada que desaparezca fuera; y lo mismo con
        # `gui.front` sin ver nada después, o dando la ventana de detrás (añadido C)
        b, a = sheet(GENERAL), sheet(OPTIONS)
        for fa in (front(SHEET), None, front(BEHIND)):
            got = side((b, GENERAL, front(SHEET)), (a, OPTIONS, fa), point=(170, 68))
            self.assertNotIn(got["kind"], undo.SURFACE, (fa, got))
            self.assertEqual(undo.MOVES[got["kind"]], (), (fa, got))

    def test_la_hoja_que_ya_estaba_no_es_un_dialogo_aunque_front_antes_diera_la_de_detras(self):
        # añadido C: antes `gui.front` da la ventana de DETRÁS (más grande) y después la hoja: la hoja parece nueva, pero su
        # título ya estaba en su sitio
        b, a = sheet(GENERAL), sheet(OPTIONS, PANE)
        got = side((b, GENERAL, front(BEHIND)), (a, OPTIONS, front(SHEET)), point=(170, 68))
        self.assertNotIn(got["kind"], undo.SURFACE + ("closed",), got)
        self.assertEqual(undo.MOVES[got["kind"]], ())
        # y el «Cancelar» que ya estaba antes no es el de lo nuevo
        self.assertIsNone(undo.cancel_button(OPTIONS, SHEET, GENERAL))
        self.assertEqual(undo.cancel_button(OPTIONS, SHEET)["text"], "Cancelar")
        self.assertEqual(undo.cancel_button(OPTIONS, SHEET, [box("Cancelar", 480, 300, 60)])["text"], "Cancelar")

    def test_dialogo_nuevo_con_la_caja_de_delante_mas_alta_y_la_ventana_de_detras_oscurecida(self):
        # el caso del dueño (V1 de verdad): GNOME oscurece Configuración y `gui.front` da una caja más alta que el diálogo; en
        # su franja de arriba se leen, oscurecidas, filas de detrás que ya estaban. El título «Shell segura» es nuevo: se cierra
        dlg, tall = (170, 120, 470, 290), (170, 60, 470, 300)
        rows = [(220, 70, "Region e idioma"), (220, 88, "Idioma y ubicacion")]
        b_rows = ROWS + [box("Idioma y ubicacion", 220, 88, 130)]
        before = png((MAIN, WIN, [(30, 26, "Configuración"), (300, 26, "Sistema")] + rows))
        after = png((MAIN, DIM, [(30, 26, "Configuración"), (300, 26, "Sistema")] + rows),
                    (dlg, PANE, [(270, 130, "Shell segura"), (190, 170, "Comando SSH")]))
        items = [box("Configuración", 30, 26, 100), box("Sistema", 300, 26, 60), box("Region e idioma", 220, 70, 120),
                 box("Idioma y ubicacion", 220, 88, 130), box("Shell segura", 270, 130, 90), box("Comando SSH", 190, 170, 100)]
        for pt in ((260, 172), (300, 200)):          # (con el ratón encima de la fila o lejos: lo mismo)
            got = side((before, b_rows, front(MAIN, "Sistema")), (after, items, front(tall)), point=pt)
            self.assertIn(got["kind"], ("dialog", "window"), (pt, got))
            self.assertEqual(got["title"], "Shell segura", got)
        # y la contraria: la misma hoja SIN oscurecer (solo ha cambiado por dentro) sigue sin tocarse
        same = png((MAIN, WIN, [(30, 26, "Configuración"), (300, 26, "Sistema")] + rows),
                   (dlg, PANE, [(270, 130, "Shell segura"), (190, 170, "Comando SSH")]))
        got = side((before, b_rows, front(MAIN, "Sistema")), (same, items, front(tall)), point=(260, 172))
        self.assertNotIn(got["kind"], undo.SURFACE, got)

    def test_dialogo_blanco_sobre_blanco_con_su_titulo_es_un_dialogo_y_no_un_menu(self):
        # M86, V1 de verdad: el diálogo «Shell segura» de GNOME, blanco sobre Configuración blanca y sin oscurecerla, cambia
        # poco de su caja (un 11 %) y es pequeño y junto al clic. `gui.front` lo ve (una caja nueva dentro de la de antes) y
        # su título nuevo va centrado en la franja de arriba: es un diálogo con ese título, no un menú
        dlg = (200, 130, 440, 300)
        rows = [(30, 26, "Configuración"), (300, 26, "Sistema"), (220, 70, "Region e idioma"), (220, 110, "Fecha y hora")]
        after = png((MAIN, WIN, rows + [(220, 150, "Shell segura"), (220, 168, "Acceso a la red por SSH")]),
                    (dlg, (238, 238, 238), [(283, 136, "Shell segura"), (215, 170, "Acceso a este equipo"),
                                            (215, 220, "Shell segura"), (215, 260, "Comando de inicio de sesion")]))
        self.assertLess(undo.steps_gui._changed(BEFORE, after, dlg), 0.25)      # (como el de verdad: casi no cambia)
        items = [box(t, x, y, 100) for x, y, t in rows] + [
            box("Shell segura", 283, 136, 74), box("Acceso a este equipo", 215, 170, 140), box("Shell segura", 215, 220, 80),
            box("Comando de inicio de sesion", 215, 260, 180)]
        got = side((BEFORE, ROWS, front(MAIN, "Sistema")), (after, items, front(dlg, "Region e idioma")), point=(260, 156))
        self.assertEqual((got["kind"], got["box"], got["src"], got["title"]), ("dialog", dlg, "front", "Shell segura"))
        self.assertEqual(undo.what(got), "el diálogo «Shell segura»")
        # un menú de verdad que `gui.front` también ve delante (una lista de opciones junto al clic, sin título: empieza
        # por su primera entrada, a la izquierda) sigue siendo un menú; y lo mismo con un clic derecho
        menu = (250, 160, 470, 260)
        after = png((MAIN, WIN, rows), (menu, (238, 238, 238), [(260, 166, "Abrir"), (260, 190, "Copiar el enlace"),
                                                                 (260, 214, "Propiedades")]))
        items = [box(t, x, y, 100) for x, y, t in rows] + [box("Abrir", 260, 166, 40), box("Copiar el enlace", 260, 190, 110),
                                                            box("Propiedades", 260, 214, 80)]
        for fn in ("clic_text", "clic_dret_text"):
            got = side((BEFORE, ROWS, front(MAIN)), (after, items, front(menu)), point=(260, 156), fn=fn)
            self.assertEqual((got["kind"], got["title"]), ("menu", ""), fn)

    def kind_etc(self, close_mark=True, fa=EXPLORER):
        items1 = etc_items(True) if close_mark else [it for it in etc_items(True) if it["text"] != "×"]
        b = {"png": etc_png(), "items": etc_items(), "front": front(EXPLORER, "etc"), "toggle": None}
        a = {"png": etc_png(True, close_mark), "items": items1, "front": fa and front(fa, "etc"), "toggle": None, "state": None}
        return undo.kind("doble_clic_text", (490, 250), b, a, BIG), b, a

    def test_ventana_pequena_con_barra_propia_es_un_dialogo_con_su_titulo(self):
        for fa in (EXPLORER, None):
            got, _b, a = self.kind_etc(fa=fa)
            self.assertEqual((got["kind"], got["title"], got["bar"]), ("dialog", "File Association Helper", True), (fa, got))
            self.assertTrue(undo.own_bar(a["items"], a["png"], got["box"]))
        # el trozo de un texto de detrás cortado por la ventana nunca es un título
        self.assertEqual(undo.title_in(etc_items(True), (406, 235, 919, 490)), "File Association Helper")
        # sin una × leída ni marcas en la barra, no hay barra propia medida: lo de hoy (pequeño y junto al punto: un menú)
        got, _b, a = self.kind_etc(close_mark=False)
        self.assertFalse(undo.own_bar(a["items"], None, got["box"]))
        self.assertEqual(got["kind"], "menu")
        self.assertFalse(undo.own_bar([box("Abrir", 310, 180, 50), box("×", 600, 300, 12, 12)], None, (300, 170, 420, 250)))
        # el orden del diálogo: Escape, su «Cancelar», Alt+F4 (solo con su cerrojo) y Escape
        self.assertEqual(undo.MOVES["dialog"], ("escape", "cancel", "alt+f4", "escape"))

    def test_m88_ventana_de_windows_que_gui_front_ve_delante_y_titulo_de_detras_releido(self):
        # M88, Windows de verdad: con «File Association Helper» delante, `gui.front` YA da su caja (no la del Explorador), su
        # título va a la IZQUIERDA y su × a la derecha, y el lector lee el título del Explorador «|etc» antes y «etc» después.
        # Blanca sobre blanco, su sitio cambia poco (un 17 % en la de verdad). Es un diálogo con su título y su barra, nunca
        # «unknown» (ni el «etc» de detrás como título)
        fab = (409, 247, 871, 506)
        items0 = [dict(it, text="|etc") if it["text"] == "etc" else it for it in etc_items()]
        b = {"png": etc_png(), "items": items0, "front": front(EXPLORER, "|etc"), "toggle": None}
        a = {"png": etc_png(True), "items": etc_items(True), "toggle": None, "state": None}
        self.assertLess(undo.steps_gui._changed(b["png"], a["png"], fab), 0.25)      # (como la de verdad: casi no cambia)

        def got(fa, items1=None):
            a1 = dict(a, front=fa and front(fa, "File Association Helper"), items=items1 or a["items"])
            return undo.kind("doble_clic_text", (490, 250), b, a1, BIG)
        for fa in (fab, EXPLORER, None):
            g = got(fa)
            self.assertEqual((g["kind"], g["title"], g["bar"]), ("dialog", "File Association Helper", True), (fa, g))
        self.assertEqual((got(fab)["box"], got(fab)["src"]), (fab, "front"))      # la caja de delante es la suya
        self.assertEqual(undo.what(got(fab)), "el diálogo «File Association Helper»")
        # el lector leyendo distinto un texto de antes en su sitio («|etc» → «etc») no es nada nuevo; otra palabra, sí
        self.assertTrue(undo._reread(box("etc", 341, 100, 44, 14), [box("|etc", 341, 100, 44, 14)]))
        self.assertFalse(undo._reread(box("Redes", 341, 100, 44, 14), [box("Red", 341, 100, 30, 14)]))
        self.assertFalse(undo._reread(box("etc", 341, 100, 44, 14), [box("|etc", 341, 140, 44, 14)]))
        # sin la × leída no hay barra propia medida: un título a la izquierda no basta (un menú también empieza así)
        self.assertEqual(got(fab, [it for it in etc_items(True) if it["text"] != "×"])["kind"], "menu")

    def test_cerrojo_de_alt_f4_con_barra_propia(self):
        eff, b, a = self.kind_etc()
        items0, items1, fb = b["items"], a["items"], b["front"]
        moved = [dict(it, y=it["y"] + 60) if it["text"] == "File Association Helper" else it for it in items1]

        def ok(eff=eff, fa=front(EXPLORER, "etc"), fb=fb, items0=items0, now=items1, again=items1, escaped=True, terms=()):
            return undo.may_close(eff, fa, fa, fb, items0, list(terms), b["png"], a["png"], now=now, again=again,
                                  escaped=escaped)
        self.assertTrue(ok())
        self.assertTrue(ok(fa=None))                                      # con `gui.front` sin verla (ni nada), vale su barra
        self.assertFalse(ok(escaped=False))                               # primero Escape
        self.assertFalse(ok(now=items1 + [box("Cancelar", 700, 467, 60)]))      # con «Cancelar», nunca
        self.assertFalse(ok(items0=items0 + [box("File Association Helper", 414, 253, 125, 17)]))      # ya estaba
        self.assertFalse(ok(fb=None))                                     # nunca sobre el escritorio
        self.assertFalse(ok(again=moved))                                 # las dos miradas no dan lo mismo
        shifted = [dict(it, x=it["x"] + 30) if it["text"] == "File Association Helper" else it for it in items1]
        self.assertFalse(ok(again=shifted))                               # su barra se mueve entre las dos miradas
        self.assertFalse(ok(again=[it for it in items1 if it["text"] != "×"]))
        self.assertFalse(ok(terms=[(500, 300, 700, 400)]))                # la terminal de la app debajo
        self.assertFalse(ok(eff=dict(eff, bar=False)))                    # sin barra propia: lo de siempre (dentro de fb, no)
        self.assertFalse(ok(eff=dict(eff, title="alumne@srv01: ~")))      # una terminal
        self.assertFalse(ok(eff=dict(eff, kind="menu")))

    def test_lo_abierto_encima_ya_no_esta_aunque_cambie_la_fila_seleccionada(self):
        # V4 de verdad: antes, «hosts» seleccionada; al cerrarse «File Association Helper» queda seleccionada «lmhosts.sam».
        # Lo de dentro del Explorador ha cambiado más de un 4 % (`is_back` no), pero lo abierto ya no está y delante vuelve
        # a estar el Explorador con sus textos en su sitio: ha vuelto
        eff, _b, _a = self.kind_etc()
        before, closed = etc_png(sel="hosts"), etc_png(sel="lmhosts.sam")
        fb, items0, items1 = front(EXPLORER, "etc"), etc_items(), etc_items(True)
        self.assertFalse(undo.is_back(before, closed, fb, fb, None, None, None, None, eff["box"]))

        def gone(png1=closed, now=etc_items(), fa=fb, state=None):
            return undo.gone_back(before, png1, fb, fa, items0, items1, now, eff["box"], state)
        self.assertTrue(gone())
        # y no si sigue abierto (aunque `gui.front` no lo vea), si delante hay otra cosa, si la ventana de antes ha cambiado
        # de verdad (otra carpeta) o si la pantalla pide algo al alumno
        self.assertFalse(gone(png1=etc_png(True, sel="lmhosts.sam"), now=items1))
        self.assertFalse(gone(fa=front((100, 100, 700, 500))))
        self.assertFalse(gone(fa=None))
        other = [box(t, 455, 220 + 22 * n, 90) for n, t in enumerate(("drivers", "en-US", "DriverStore", "spool", "wbem"))]
        self.assertFalse(gone(now=[it for it in items0 if it["y"] < 215] + other))
        self.assertFalse(gone(state={"kind": "uac", "who": "student"}))

    def test_cerrado_aunque_gui_front_de_otra_caja_de_la_misma_ventana(self):
        # V1 de verdad (M83), la segunda vez: con el diálogo «Shell segura» ya cerrado y la fila pulsada resaltada,
        # `gui.front` da una tarjeta de DENTRO de Configuración (o, al revés, la ventana entera cuando antes daba la tarjeta).
        # La prueba la hace lo abierto (sus textos ya no están y su sitio vuelve a ser el de antes), no esa caja
        dlg, card = (170, 110, 470, 290), (200, 60, 600, 200)
        open_ = png((MAIN, WIN, [(30, 26, "Configuración"), (300, 26, "Sistema"), (220, 70, "Region e idioma"),
                                 (220, 110, "Fecha y hora"), (220, 150, "Shell segura"), (220, 168, "Acceso a la red por SSH")]),
                    (dlg, PANE, [(250, 120, "Shell segura"), (190, 160, "Comando SSH"), (190, 250, "Cancelar")]))
        items1 = [it for it in ROWS if it["y"] < 100] + [box("Shell segura", 250, 120, 90), box("Comando SSH", 190, 160, 100),
                                                          box("Cancelar", 190, 250, 70)]
        closed = png((MAIN, WIN, [(30, 26, "Configuración"), (300, 26, "Sistema"), (220, 70, "Region e idioma"),
                                  (220, 110, "Fecha y hora"), (220, 168, "Acceso a la red por SSH")]),
                     ((216, 146, 600, 166), PANE, [(220, 150, "Shell segura")]))      # la fila pulsada, resaltada
        eff = side((BEFORE, ROWS, front(MAIN)), (open_, items1, front(dlg)), point=(260, 157))
        self.assertEqual(eff["kind"], "dialog")

        def gone(png1=closed, now=ROWS, fb=front(MAIN), fa=front(card)):
            return undo.gone_back(BEFORE, png1, fb, fa, ROWS, items1, now, eff["box"])
        self.assertTrue(gone())                                         # una tarjeta de dentro de la ventana de antes
        self.assertTrue(gone(fb=front(card), fa=front(MAIN)))           # o al revés: la ventana que contiene la de antes
        self.assertTrue(gone(fa=front(MAIN)))                           # (la de siempre)
        # y no si sigue abierto, si delante está lo abierto o si delante hay otra ventana que no es de la de antes
        self.assertFalse(gone(png1=open_, now=items1))
        self.assertFalse(gone(fa=front(dlg)))
        self.assertFalse(gone(fa=front((400, 20, 640, 400))))


class What(unittest.TestCase):
    def test_frases(self):
        cases = [({"kind": "menu"}, "un menú"), ({"kind": "dialog", "title": "Shell segura"}, "el diálogo «Shell segura»"),
                 ({"kind": "dialog", "title": ""}, "un diálogo"),
                 ({"kind": "window", "title": "Bloc de notas"}, "la ventana «Bloc de notas»"),
                 ({"kind": "window"}, "otra ventana"), ({"kind": "focus", "title": "X"}, "otra ventana que estaba detrás"),
                 ({"kind": "toggle"}, "el interruptor de esa fila"), ({"kind": "value"}, "el valor de un desplegable"),
                 ({"kind": "navigate"}, "otro apartado de la ventana"), ({"kind": "unknown"}, "algo que no esperaba"),
                 ({"kind": "closed"}, "algo que no esperaba")]
        for eff, text in cases:
            self.assertEqual(undo.what(eff), text)


class Pieces(unittest.TestCase):
    def test_la_lista_cerrada_no_lleva_nada_que_acepte(self):
        moves = {m for ms in undo.MOVES.values() for m in ms}
        self.assertEqual(moves, {"escape", "cancel", "alt+f4", "alt+tab", "click_same", "wheel_back", "clear_field", "reopen"})
        for bad in ("return", "enter", "space", "tab", "delete", "ctrl+z", "ctrl+w", "ctrl+q", "super"):
            self.assertNotIn(bad, undo.KEYS)
        self.assertEqual(set(undo.MOVES), set(undo.KINDS))
        self.assertEqual(undo.MOVES["navigate"] + undo.MOVES["unknown"] + undo.MOVES["student"], ())

    def test_teclado_fuera_de_la_ventana(self):
        self.assertTrue(undo.focus_lost((10, 395), front(MAIN)))
        self.assertTrue(undo.focus_lost((300, 200), None))
        self.assertFalse(undo.focus_lost((300, 200), front(MAIN)))
        self.assertFalse(undo.focus_lost(None, front(MAIN)))

    def test_misstep_lleva_el_paso_y_el_motivo(self):
        e = core.Misstep(3, "la IA cree que no ha salido")
        self.assertEqual((e.k, e.why, str(e)), (3, "la IA cree que no ha salido", "la IA cree que no ha salido"))

    def test_fronts_y_interruptores_de_mentira(self):
        with fake_fronts({"ssh": {"box": (1, 2, 3, 4), "title": "Region e idioma"}}), fake_toggle({"ssh": False}):
            self.assertEqual(gui.front(b"ssh"), {"box": (1, 2, 3, 4), "title": "Region e idioma"})
            self.assertIsNone(gui.front(b"sistema"))
            self.assertIsNone(gui.front(BEFORE))                   # una captura de verdad no es una pantalla de mentira
            self.assertEqual(gui.toggle(b"ssh", {"x": 50.0, "y": 20})["state"], False)
            self.assertIsNone(gui.toggle(b"sistema", {"x": 50, "y": 20}))
        self.assertEqual(gui.front.__name__, "front")


if __name__ == "__main__":
    unittest.main()
