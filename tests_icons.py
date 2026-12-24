"""Pruebas de `icons.py`: cómo se llama un icono, en qué zona está y por dónde se empieza a buscar.

    .venv/bin/python -m unittest tests_icons -v
"""
import testkit  # noqa: F401
import unittest

import icons


class Iconos(unittest.TestCase):
    def test_sistema_no_es_la_terminal(self):
        self.assertGreaterEqual(icons.score("Símbol del sistema", "Terminal"), 0.62)
        self.assertGreaterEqual(icons.score("Terminal", "Símbolo del sistema"), 0.62)
        self.assertLess(icons.score("Sistema", "Terminal"), 0.62)
        self.assertLess(icons.score("Sistema", "Símbolo del sistema"), 0.62)

    def test_nombres(self):
        self.assertEqual(icons.score("Paperera", "Papelera"), 1)
        self.assertEqual(icons.score("icona de la paperera", "Papelera"), 1)
        self.assertEqual(icons.score("engranatge", "Ajustes"), 1)
        self.assertEqual(icons.score("Usuari nou", "Usuario nuevo"), 1)
        self.assertEqual(icons.score("Configuració de xarxa", "Configuración de red"), 1)
        self.assertGreater(icons.score("Terminal", "Terminal"), icons.score("Terminal", "Nueva terminal"))
        self.assertGreater(icons.score("Menú principal", "Menu principal 12:03"), 0.62)

    def test_no_se_confunde(self):
        for desc, label in (("Paperera", "Firefox"), ("Usuario nuevo", "Nueva terminal"), ("carpeta", "Archivos"),
                            ("Exportar", "Importar lista"), ("Icona que no existeix", "Mostrar aplicaciones")):
            self.assertLess(icons.score(desc, label), 0.62, (desc, label))

    def test_zonas(self):
        self.assertEqual(icons.parse_zone("a dalt a la dreta"), {"top", "right"})
        b = {"x": 1200, "y": 10, "w": 20, "h": 20}
        self.assertTrue(icons.in_zone(b, {"top", "right"}, (1280, 800)))
        self.assertFalse(icons.in_zone(b, {"bottom"}, (1280, 800)))

    def test_candidatos(self):
        col = [{"x": 10, "y": 40 + 64 * k, "w": 46, "h": 46, "n": k} for k in (0, 1, 2, 3, 5, 6)]
        full = icons.complete(col)
        self.assertEqual(len(full), 7)                       # añade el que falta en la columna
        self.assertTrue(any(b.get("guess") and abs(b["y"] - 296) < 3 for b in full))
        first = icons.order(full, (1280, 800), near=(33, 319))[0]
        self.assertTrue(first.get("guess"))                  # empieza por donde estaba la otra vez
        self.assertEqual(icons.box_at(full, 500, 500)["n"], 0)

    def test_nombres_de_varias_palabras(self):
        self.assertEqual(icons.score("Vista de tasques", "Vista de tareas"), 1)
        self.assertEqual(icons.score("Centre d'aplicacions", "Centro de aplicaciones"), 1)
        self.assertEqual(icons.score("Menú d'inici", "Inicio"), 1)
        self.assertLess(icons.score("Centre d'aplicacions", "Mostrar aplicaciones"), 0.62)
        self.assertEqual(icons.expand("Paperera")[0], "paperera")       # lo que se ha escrito va primero

    def test_en_ingles(self):
        self.assertEqual(icons.english("Paperera"), ("Trash", 2))
        self.assertEqual(icons.english("icona de la xarxa"), ("Network", 2))
        self.assertEqual(icons.english("Explorador d'arxius|Explorador de archivos"), ("File Explorer", 2))
        self.assertEqual(icons.english("Usuari nou")[1], 1)             # trozo a trozo: mejor que lo traduzca el modelo
        self.assertEqual(icons.english("Icona estranya")[1], 0)
        self.assertEqual(icons.zone_english({"top", "right"}), " at the top right of the screen")
        self.assertEqual(icons.zone_english(set()), "")

    def test_botones_de_ventana(self):
        self.assertEqual(icons.window_key("X de tancar la finestra", "linux"), "alt+F4")
        self.assertEqual(icons.window_key("Cerrar", "windows"), "alt+F4")
        self.assertIsNone(icons.window_key("Cerrar pestaña", "linux"))
        self.assertIsNone(icons.window_key("Paperera", "linux"))
