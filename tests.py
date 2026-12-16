"""Pruebas rápidas de las partes que no necesitan una máquina virtual.

    .venv/bin/python -m unittest tests -v
"""
import os
import tempfile
import unittest

_tmp = tempfile.mkdtemp()
os.environ.update(SCRIPTS_ASIX_DATA=_tmp, SCRIPTS_ASIX_OUT=_tmp, SCRIPTS_ASIX_CONF=_tmp + "/conf",
                  SCRIPTS_ASIX_IA=_tmp + "/ia.json", SCRIPTS_ASIX_MEM=_tmp + "/mem",
                  SCRIPTS_ASIX_EYE="off", SCRIPTS_ASIX_MODELS=_tmp + "/modelos")       # las pruebas no encienden el modelo

import ai  # noqa: E402
import eyes  # noqa: E402
import icons  # noqa: E402
import server  # noqa: E402
import vm  # noqa: E402


def box(text, x, y, w=200, h=16):
    return {"text": text, "x": x, "y": y, "w": w, "h": h}


CODE = '''PRACTICA="T1"
TITOL="Prova"

manual "Engega la VM"
obre "lusrmgr.msc"
espera_text "Usuarios y grupos locales" 20
si_falla manual "Obre-la tu"
omple "Nombre de usuario" "admin$COGNOM"
desmarca "El usuario debe cambiar"
marca "La contraseña nunca expira"
clic_icona "Paperera" "esquerra"
clic_dret_icona "Fitxers"
clic_icona "X de tancar"
si_falla tecla "alt+F4"
si_veu "¿Desea continuar?" escriu "s"
roda "avall" "3"
captura_vm "a" "b"
final'''


class Validador(unittest.TestCase):
    def test_ida_y_vuelta(self):
        doc, problems = server.import_script(CODE)
        errors, _, code, _ = server.build_doc(doc)
        self.assertEqual((problems, errors), ([], []))
        self.assertEqual(server.import_script(code)[0], doc)

    def test_rechaza_lo_peligroso(self):
        for bad in ('executa "ls"; rm -rf /', 'rm -rf /', 'executa $(whoami)', 'funcio_inventada "x"'):
            doc, problems = server.import_script('PRACTICA="T"\nTITOL="t"\n' + bad + "\nfinal")
            errors = server.build_doc(doc)[0]
            self.assertTrue(problems or errors, bad)

    def test_variable_desconocida(self):
        # una variable que nadie ha preguntado no se sustituye: se deja tal cual para la terminal de la VM
        doc, _ = server.import_script('PRACTICA="T"\nTITOL="t"\nmanual "x"\nexecuta "ping $IP_KALI"\nfinal')
        self.assertIn('\\$IP_KALI', server.build_doc(doc)[2])


class Pantalla(unittest.TestCase):
    def test_buscar_texto(self):
        items = [box("Siguiénte", 0, 0, 90), box("Canceiar", 0, 20, 80), box("Nombre de usuario:", 100, 50, 180)]
        self.assertIsNotNone(vm.find_text(items, "Next|Siguiente"))
        self.assertIsNotNone(vm.find_text(items, "Cancelar"))          # una letra mal leída
        self.assertIsNone(vm.find_text(items, "Aceptar"))
        cx, cy, left, right, h = vm.find_span(items, "Nombre de usuario")
        self.assertEqual((left, right), (100.0, 270.0))

    def test_contrasena(self):
        self.assertTrue(vm.asks_password([box("[sudo] contraseña para joel:", 10, 120, 300)], 800))
        self.assertFalse(vm.asks_password([box("[sudo] contraseña para joel:", 10, 120, 300),
                                           box("joel@pc:~$ ls", 10, 140, 300)], 800))

    def test_bloqueo(self):
        self.assertTrue(vm.is_locked([box("Ubuntu-Client-Joel", 500, 460), box("Contraseña", 510, 525)]))
        self.assertTrue(vm.is_locked([box("11:47", 100, 900, 300, 134), box("miércoles, 16 de diciembre", 100, 1050, 600, 64)]))
        self.assertTrue(vm.is_locked([box("Joel", 900, 700), box("Contrasenia", 900, 760)] +
                                     [box(f"Usuari{n}", 30, 900 + 30 * n) for n in range(20)]))
        self.assertFalse(vm.is_locked([box("Papelera", 10, 10), box("11:47", 2450, 1444, 40, 14), box("16/12/2026", 2437, 1459, 70, 14)]))
        self.assertFalse(vm.is_locked([box("joel@pc:~$ passwd", 10, 10), box("Contraseña:", 10, 30)] +
                                      [box(f"linea {n}", 10, 50 + 20 * n) for n in range(12)]))

    def test_terminal(self):
        self.assertTrue(vm.prompt_back([box("hola", 10, 10), box("joel@pc:~$", 10, 30)], 800))
        self.assertTrue(vm.prompt_back([box("C:\\Users\\joel>", 10, 30)], 800))
        self.assertFalse(vm.prompt_back([box("joel@pc:~$ sleep 5", 10, 10), box("Leyendo lista de paquetes", 10, 30)], 800))
        self.assertIn("permiso denegado", vm.error_counts([box("cat: x: Permiso denegado", 10, 10)]))
        self.assertTrue(vm.error_counts([box("+ FullyQualifiedErrorId : CommandNotFoundException", 10, 10)]))


class Iconos(unittest.TestCase):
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


class RespuestasIA(unittest.TestCase):
    T = ["iNo esta en la lista?", "Ubuntu"]

    def test_acciones_permitidas(self):
        self.assertEqual(ai.parse('clic_text "No está en la lista"', self.T), ("clic_text", "No está en la lista"))
        self.assertEqual(ai.parse('<think>mmm</think>\nsalta', self.T), ("salta", ""))
        self.assertEqual(ai.parse('espera "500"', self.T), ("espera", "60"))
        self.assertEqual(ai.parse('clic_marca "3"', self.T, 5), ("clic_marca", "3"))

    def test_acciones_rechazadas(self):
        for bad in ('executa "rm -rf /"', 'escriu "contrasenya"', 'tecla "rm -rf"', 'clic_text "Boton inventado"',
                    'clic_marca "9"', "haz clic donde quieras"):
            self.assertIsNone(ai.parse(bad, self.T, 5), bad)


if __name__ == "__main__":
    unittest.main()
