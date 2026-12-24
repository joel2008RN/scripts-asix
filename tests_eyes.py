"""Pruebas de `eyes.py`, el modelo local que mira la pantalla (aquí apagado: nunca se enciende en las pruebas).

    .venv/bin/python -m unittest tests_eyes -v
"""
import testkit  # noqa: F401
import unittest

import eyes
import icons


class OjoLocal(unittest.TestCase):
    def test_respuesta_del_modelo(self):
        self.assertEqual(eyes.parse_point('{"x": 512, "y": 30}'), (512, 30))
        self.assertEqual(eyes.parse_point('click at {"x":7.5,\n "y":999}'), (7.5, 999))
        self.assertIsNone(eyes.parse_point('{"x": 2000, "y": 3}'))      # fuera de la pantalla
        self.assertIsNone(eyes.parse_point("no lo veo"))
        self.assertIsNone(eyes.parse_point(""))

    def test_segunda_mirada(self):
        for point in ((0, 0), (1279, 799), (640, 400)):
            x, y, w, h = eyes.zoom_box(*point, (1280, 800))
            self.assertTrue(0 <= x and x + w <= 1280 and 0 <= y and y + h <= 800)
            self.assertTrue(x <= point[0] <= x + w and y <= point[1] <= y + h)
        self.assertEqual(eyes.zoom_box(100, 100, (500, 300))[2:], (500, 300))      # pantalla más pequeña que el recorte

    def test_apagado_no_molesta(self):
        self.assertFalse(eyes.installed())
        self.assertFalse(eyes.start())
        self.assertIsNone(eyes.locate(b"", "Trash"))
        self.assertIsNone(eyes.english("Paperera"))

    def test_cuando_fiarse_sin_rotulo(self):
        box = {"x": 100, "y": 10, "w": 20, "h": 20}
        other = {"x": 300, "y": 10, "w": 20, "h": 20}
        self.assertIs(icons.spot_at([{"box": box}], 124, 8)["box"], box)
        self.assertIsNone(icons.spot_at([{"box": box}], 200, 8))
        sure = [{"box": box, "label": "", "votes": 3, "main": 2}, {"box": other, "label": "", "votes": 3, "main": 0}]
        self.assertEqual(icons.blind_pick(sure, 6), (box, box))
        doubt = [{"box": box, "label": "", "votes": 2, "main": 1}, {"box": other, "label": "", "votes": 2, "main": 1}]
        self.assertEqual(icons.blind_pick(doubt, 6), (None, box))       # se le enseña al alumno, pero no se va solo
        named = [{"box": box, "label": "Firefox", "votes": 6, "main": 2}]
        self.assertEqual(icons.blind_pick(named, 6), (None, None))      # el sistema dice que es otra cosa
        self.assertEqual(icons.blind_pick([{"box": box, "label": "", "votes": 2, "main": 2}], 2), (box, box))
        self.assertEqual(icons.blind_pick([], 0), (None, None))
