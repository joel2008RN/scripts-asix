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
import engine  # noqa: E402
import eyes  # noqa: E402
import icons  # noqa: E402
import rescue  # noqa: E402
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

    def test_rutas_de_windows(self):
        code = 'PRACTICA="T"\nTITOL="t"\nobre "C:\\Windows\\System32"\nexecuta "dir C:\\\\Users \\$HOME \\"hola\\""\nfinal'
        doc, problems = server.import_script(code)
        self.assertEqual(problems, [])
        self.assertEqual(doc["steps"][0]["a"][0], "C:\\Windows\\System32")          # las barras de una ruta no se pierden
        self.assertEqual(doc["steps"][1]["a"][0], 'dir C:\\Users $HOME "hola"')    # y lo escapado sigue funcionando
        errors, _, again, _ = server.build_doc(doc)
        self.assertEqual(errors, [])
        self.assertEqual(server.import_script(again)[0]["steps"], doc["steps"])     # ida y vuelta sin cambios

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
        self.assertTrue(vm.is_locked([box("16 de dic 22:20", 560, 4), box("Ubuntu-Client-Joel", 560, 390),
                                      box("iNo esta en la lista?", 580, 470), box("Ubuntu", 600, 740)]))      # lista de usuarios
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


class FakeVM:
    """Una VM de mentira: cada «pantalla» es una lista de textos, y `moves` dice a qué pantalla lleva cada tecla o clic."""

    def __init__(self, screens, moves, now="a"):
        self.screens, self.moves, self.now, self.did = screens, moves, now, []

    def go(self, what):
        self.did.append(what)
        self.now = self.moves.get((self.now, what), self.now)

    size = lambda self: (1000, 800)  # noqa: E731
    os_kind = lambda self: "windows"  # noqa: E731
    screenshot = lambda self: self.now.encode()  # noqa: E731
    move = lambda self, x, y, buttons=0: None  # noqa: E731
    key = lambda self, combo: self.go("tecla " + combo.lower())  # noqa: E731

    def scroll(self, x, y, n):      # cada 5 muescas de rueda, una pantalla
        for _ in range(abs(n) // 5):
            self.go("rueda abajo" if n > 0 else "rueda arriba")

    def click(self, x, y, button=1, double=False):
        hit = next((it["text"] for it in self.screens[self.now] if it["x"] <= x <= it["x"] + it["w"] and it["y"] <= y <= it["y"] + it["h"]), "nada")
        self.go("clic " + hit)


def fake_run(line, screens, moves, onfail="auto"):
    """Un ejecutor con un solo paso delante de una VM de mentira (sin hilo, sin esperas de verdad)."""
    doc, problems = server.import_script('PRACTICA="T"\nTITOL="t"\n' + line + "\nfinal")
    assert not problems, problems
    run = engine.Run.__new__(engine.Run)
    run.steps, run.onfail, run.i, run.cur = doc["steps"], onfail, 0, "vm"
    run.swap, run.log, run.notes, run.vars, run.known = {}, [], [], {}, [set()] * len(doc["steps"])
    run.last_point, run._stop, run._last_shot, run.screen, run.asked = None, False, 0, None, []
    fake = FakeVM(screens, moves)
    run.vms = {"vm": fake}
    run.sleep = lambda secs: None
    run.changed = lambda before, limit=3.0: fake.screenshot() != before
    run.ask = lambda kind, text, **extra: (run.asked.append(kind), fake.go("alumno"))[0]
    return run, fake


class fake_screen:
    """Mientras dura, «leer la pantalla» devuelve los textos de la pantalla de mentira."""

    def __init__(self, screens):
        self.screens = screens

    def __enter__(self):
        self.old = vm.read_screen, vm.is_blank, vm.changed_share
        vm.read_screen = lambda png, scale=None: self.screens[png.decode()]
        vm.is_blank, vm.changed_share = (lambda png: False), (lambda a, b: 0.0 if a == b else 1.0)

    def __exit__(self, *exc):
        vm.read_screen, vm.is_blank, vm.changed_share = self.old


def stuck(line, screens, moves, onfail="auto"):
    """Deja un paso atascado delante de una VM de mentira y prueba el rescate: (¿lo saca?, la VM, el ejecutor, lo probado)."""
    run, fake = fake_run(line, screens, moves, onfail)
    run.locate = lambda text, nth, timeout, **kw: run.asked.append(f"espera {timeout:g} s")      # esperar de verdad no hace falta aquí
    tried = []
    with fake_screen(screens):
        return run.unstick(0, tried), fake, run, tried


class Raton(unittest.TestCase):
    def test_el_raton_se_aparta_a_una_zona_vacia(self):
        import io
        import numpy as np
        from PIL import Image
        rng = np.random.default_rng(1)
        img = rng.integers(0, 255, (800, 1280), dtype="uint8")      # todo lleno de cosas…
        img[280:360, 340:430] = 240                                   # …menos un hueco liso a la izquierda
        buf = io.BytesIO()
        Image.fromarray(img).save(buf, "PNG")
        x, y = vm.quiet_spot(buf.getvalue())
        self.assertTrue(340 < x < 430 and 280 < y < 360, (x, y))
        flat = io.BytesIO()
        Image.new("L", (1280, 800), 30).save(flat, "PNG")            # un fondo liso entero: se queda cerca del centro
        self.assertEqual(vm.quiet_spot(flat.getvalue()), (640, 496))


class Rescate(unittest.TestCase):
    NOTEPAD = [box("Sin título: Bloc de notas", 40, 10), box("ArchivoEdicion Formato Ver Ayuda", 40, 40, 300), box("hola", 40, 80)]

    def test_que_se_prueba_en_cada_paso(self):
        self.assertEqual(rescue.ladder("clic_text")[0], "mismo")
        self.assertEqual(rescue.ladder("clic_text")[-1], "escape")          # lo que no se puede deshacer, lo último
        self.assertNotIn("escape", rescue.ladder("omple"))                  # en un formulario, Escape lo cerraría
        self.assertNotIn("menu", rescue.ladder("espera_text"))
        self.assertEqual(rescue.ladder("executa"), ())

    def test_mismo_boton_con_otro_nombre(self):
        screen = [box("Nombre:", 40, 600), box("Guardar", 700, 700, 60), box("Cancelar", 800, 700, 60), box("File Finder", 40, 300)]
        self.assertEqual(rescue.same_text("Desa", screen), "Guardar")
        self.assertEqual(rescue.same_text("Tanca|Desa", screen), "Guardar")
        self.assertEqual(rescue.same_text("Comptes", [box("Cuentas", 0, 0)], ["Cuentas", "Accounts"]), "Cuentas")
        self.assertIsNone(rescue.same_text("Fitxer", screen, ["Archivo", "File"]))       # «File Finder» no es «File»
        self.assertIsNone(rescue.same_text("Formato", screen))
        self.assertEqual(rescue.same_text("Usuari nou...", [box("Usuario nuevo...", 0, 0)], ["Nuevo usuario"]), "Usuario nuevo...")
        glued = [box("Privacidadyseguridad", 0, 0), box("Acercade", 0, 40), box("Fecha yhora", 0, 80)]      # el lector pega palabras
        self.assertEqual(rescue.same_text("Privadesa i seguretat", glued, ["Privacidad y seguridad", "Privacy and security"]), "Privacidadyseguridad")
        self.assertEqual(rescue.same_text("Quant a", glued), "Acercade")
        self.assertEqual(rescue.same_text("Data i hora", glued), "Fecha yhora")
        settings = [box("Configuración", 0, 0), box("Apagar", 0, 40), box("Terminal", 0, 80), box("Eliminar", 0, 120)]
        self.assertIsNone(rescue.same_text("Sistema", settings, ["Sistema", "System"]))  # ni «Configuración» ni «Terminal» son «Sistema»
        self.assertIsNone(rescue.same_text("Energia", settings))                         # «Energía» no es «Apagar»
        self.assertIsNone(rescue.same_text("Treu", settings, ["Eliminar", "Remove"]))    # el modelo no decide un botón que borra
        self.assertEqual(rescue.same_text("Suprimeix", settings), "Eliminar")            # la tabla sí: es lo que pedía el paso

    def test_barra_de_menus(self):
        bar = rescue.menu_bar(self.NOTEPAD)
        self.assertEqual([n for n, _, _ in bar], ["archivo", "edicion", "formato", "ver", "ayuda"])
        self.assertTrue(all(40 <= x <= 340 and y == 48 for _, x, y in bar))
        self.assertLess(bar[0][1], 80)                                       # «Archivo» cae al principio del renglón pegado
        self.assertEqual(rescue.menu_bar([box("Ver el estado de la red", 0, 0), box("Archivo", 0, 40), box("Historial de archivos", 0, 80)]), [])

    def test_donde_girar_la_rueda(self):
        side = [box(t, 60, 100 + 31 * n, 90) for n, t in enumerate(["Red", "Bluetooth", "Monitores", "Sonido", "Energía", "Multitarea"])]
        names = [box(f"carpeta{n}", 300, 104 + 20 * n, 80) for n in range(9)]
        dates = [box("07/12/2019", 500, 104 + 20 * n, 70) for n in range(9)]
        pts = rescue.scroll_points(side + names + dates + [box("Configuración", 80, 40)], (1000, 800))
        self.assertEqual(len(pts), 2)                                        # la tabla de archivos es UNA lista, no dos
        self.assertTrue(300 <= pts[0][0] <= 380 and 60 <= pts[1][0] <= 150)  # primero la más larga; luego el lateral
        self.assertEqual(rescue.scroll_points([box("Hola", 10, 10)], (1000, 800), (480, 300)), [(480, 300, None), (500.0, 800 * 0.55, None)])
        self.assertEqual(len(rescue.scroll_points([], (1000, 800), (500, 10))), 1)   # un clic en la barra de arriba no vale

    def test_usa_el_nombre_que_hay(self):
        ok, m, run, tried = stuck('clic_text "Desa"', {"a": [box("Guardar", 700, 700, 60), box("Cancelar", 800, 700, 60)]}, {})
        self.assertTrue(ok)
        self.assertEqual((run.swap, m.did, tried), ({0: "Guardar"}, [], ["(rescate)", 'igual "Guardar"']))
        self.assertEqual(len(run.notes), 1)                                  # queda avisado en el informe

    def test_ventana_de_detras(self):
        screens = {"a": [box("Este equipo", 40, 40)], "b": self.NOTEPAD}
        moves = {("a", "tecla alt+tab"): "b", ("b", "tecla alt+tab"): "a"}
        ok, m, _, tried = stuck('clic_text "Formato"', screens, moves)
        self.assertEqual((ok, m.did, m.now), (True, ["tecla alt+tab"], "b"))
        self.assertIn('tecla "alt+Tab"', tried)
        ok, m, run, _ = stuck('espera_text "No existe" "25"', screens, moves)     # si detrás tampoco está, se vuelve a la ventana de antes
        self.assertEqual((ok, m.did, m.now), (False, ["tecla alt+tab", "tecla alt+tab"], "a"))
        self.assertEqual(run.asked, ["espera 25 s"])                          # y se espera una vez más lo que decía el paso

    def test_baja_y_sube_en_la_lista(self):
        screens = {"a": [box("addins", 40, 100)], "b": [box("Help", 40, 100)], "c": [box("System32", 40, 300)], "z": [box("Arriba", 40, 60)]}
        moves = {("a", "rueda abajo"): "b", ("b", "rueda abajo"): "c", ("b", "rueda arriba"): "a", ("c", "rueda arriba"): "b", ("a", "rueda arriba"): "z", ("z", "rueda abajo"): "a"}
        ok, m, _, tried = stuck('doble_clic_text "System32"', screens, moves)
        self.assertEqual((ok, m.now, tried[-1]), (True, "c", 'roda "avall 10"'))
        ok, m, _, tried = stuck('doble_clic_text "Arriba"', screens, moves)
        self.assertEqual((ok, m.now, tried[-1]), (True, "z", 'roda "amunt 5"'))
        ok, m, _, _ = stuck('omple "No existe" "x"', screens, moves)
        self.assertEqual((ok, m.now), (False, "a"))                          # y si no está, la lista queda donde estaba

    def test_un_cartelito_no_es_una_lista_que_se_mueve(self):
        icons_ = [box(t, 20, 60 + 90 * n, 80) for n, t in enumerate(["Papelera", "Edge", "WinZip", "Backup", "Express"])]
        tip = icons_ + [box("Ubicación: Escritorio", 120, 300)]               # al parar el ratón sale un cartelito
        self.assertTrue(rescue.same_rows(icons_, tip))
        self.assertFalse(rescue.same_rows(icons_, [dict(t, y=t["y"] - 90) for t in icons_]))
        rest = [box(f"otra cosa {n}", 300 + 5 * n, 40 * n, 60) for n in range(40)]      # mucha pantalla quieta alrededor
        self.assertFalse(rescue.same_rows(icons_ + rest, [dict(t, y=t["y"] - 90) for t in icons_] + rest, left=20, width=1000))
        ok, m, _, _ = stuck('clic_text "No existe"', {"a": icons_, "t": tip}, {("a", "rueda abajo"): "t", ("t", "rueda arriba"): "a"})
        self.assertEqual((ok, m.did.count("rueda abajo")), (False, 1))        # una mirada basta para ver que no se ha movido

    def test_abre_los_menus(self):
        opened = self.NOTEPAD + [box("Guardar como...", 40, 120), box("Salir", 40, 140)]
        screens = {"a": self.NOTEPAD, "b": opened}
        hit = "clic ArchivoEdicion Formato Ver Ayuda"
        ok, m, _, tried = stuck('clic_text "Guardar como..."', screens, {("a", hit): "b"})
        self.assertEqual((ok, m.now, tried[-1]), (True, "b", 'clic_text "archivo"'))
        self.assertEqual([d for d in m.did if d.startswith("clic")], [hit])

    def test_escape_solo_sin_nadie_delante(self):
        screens = {"a": [box("Windows no puede encontrar el archivo", 300, 300), box("Aceptar", 500, 400, 60)], "b": self.NOTEPAD}
        moves = {("a", "tecla escape"): "b"}
        ok, m, _, tried = stuck('clic_text "Hola"', screens, moves)
        self.assertEqual((ok, m.now, tried[-1]), (True, "b", 'tecla "Escape"'))
        ok, m, run, _ = stuck('clic_text "Hola"', screens, moves, onfail="ask")
        self.assertEqual((ok, m.now, run._offer_escape), (False, "a", 0))     # con el alumno delante se le ofrece, no se pulsa
        self.assertNotIn("tecla escape", m.did)

    def test_nunca_toca_la_pantalla_de_bloqueo(self):
        screens = {"a": [box("joel", 400, 300), box("Contraseña", 400, 340)], "b": self.NOTEPAD}
        self.assertTrue(vm.is_locked(screens["a"]))
        ok, m, run, _ = stuck('clic_text "Formato"', screens, {("a", "alumno"): "b"})
        self.assertEqual((ok, m.did, run.asked), (True, ["alumno"], ["manual"]))   # ni una tecla: se le pide al alumno

    def test_si_el_primero_no_reacciona_prueba_el_siguiente(self):
        # «Sistema» sale dos veces: arriba es un título (no hace nada) y abajo, el apartado de la lista
        screens = {"a": [box("Sistema", 400, 100, 80), box(" Sistema", 60, 700, 80)], "b": [box("Usuarios", 400, 100)]}
        run, m = fake_run('clic_text "Sistema"', screens, {("a", "clic  Sistema"): "b"})
        with fake_screen(screens):
            run.step(run.steps[0])
        self.assertEqual((m.now, m.did), ("b", ["clic Sistema", "clic Sistema", "clic  Sistema"]))
        self.assertIn("2.º", run.notes[-1]["msg"])
        run, m = fake_run('clic_text "Sistema" "1"', screens, {("a", "clic  Sistema"): "b"})      # si el paso dice cuál, se respeta
        with fake_screen(screens):
            run.step(run.steps[0])
        self.assertEqual(m.now, "a")

    def test_tampoco_toca_una_peticion_de_contrasena(self):
        sudo = [box("joel@vm:~$ sudo apt update", 40, 100, 300), box("[sudo] contraseña para joel:", 40, 120, 260)]
        polkit = [box("Autenticación necesaria", 400, 300), box("Contraseña", 400, 380), box("Cancelar", 380, 440, 70), box("Autenticar", 520, 440, 70)]
        for screen in (sudo, polkit):
            ok, m, run, _ = stuck('clic_text "Formato"', {"a": screen, "b": self.NOTEPAD}, {("a", "alumno"): "b", ("a", "tecla escape"): "b"})
            self.assertEqual((ok, m.did, run.asked), (True, ["alumno"], ["manual"]))

    def test_si_la_contrasena_sigue_ahi_falla_sin_tocar_nada(self):
        behind = [box(t, 60, 40 + 30 * n) for n, t in enumerate(("16 de dic 23:59", "Configuración", "Aplicaciones", "Notificaciones", "Buscar", "Compartir",
                                                                  "Bienestar", "Teclado", "Impresoras", "Accesibilidad", "Sistema", "Usuarios"))]
        polkit = behind + [box("Se necesita autenticación", 400, 300), box("Contraseña", 400, 380), box("Cancelar", 380, 440, 70),
                           box("Autenticar", 520, 440, 70)]      # como en Ubuntu: la ventana de detrás se sigue leyendo
        screens = {"a": polkit, "b": self.NOTEPAD}
        run, m = fake_run('clic_text "Formato"', screens, {("a", "tecla escape"): "b"})      # el alumno no hace nada: sigue ahí
        tried = []
        with fake_screen(screens):
            first, second = run.unstick(0, tried), run.unstick(0, tried)
        self.assertEqual((first, second, m.did, run.asked), (True, False, ["alumno"], ["manual"]))

    def test_lo_recordado_se_puede_repetir(self):
        ok, m, run, tried = stuck('clic_text "Desa"', {"a": [box("Guardar", 700, 700, 60)]}, {})
        run.do_action('igual "Guardar"')
        self.assertEqual(run.swap[0], "Guardar")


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
