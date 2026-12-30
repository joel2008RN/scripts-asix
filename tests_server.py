import testkit  # noqa: F401
import json
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import dsl
import engine
import server

APP = Path(server.__file__).resolve().parent

# un guion con casi todo lo nuevo: cabecera, condiciones, «dins», cuatro argumentos, listas, un archivo con sangrado
SCRIPT = '''PRACTICA="ISO-A2.3"
TITOL="Prova"
MODUL="MP02"
RA="RA3"
PROFESSOR="Prof"
CURS="ASIX1"

context "Crear un usuario y comprobarlo"
vm w "Windows 10" "windows"
terminal "powershell admin"
titol "1" "Usuarios"
executa "net user jv1 /add" 5
si_surt "correctamente" executa "net user jv1"
ha_de_sortir "jv1|Nombre" 6
llegeix IP_W "ip" "Dirección"
repeteix_fins "ipconfig" "192.168" 30
executa_error "net user zz" "no se pudo|no existe"
neteja "net user jv1 /delete"
si_no_veu "Administrador" obre_admin "lusrmgr.msc" "Usuarios y grupos locales"
dins "Usuarios y grupos locales" omple "Nombre" "jv1" "dins" 2
dins "Usuarios y grupos locales" marca "Cuenta" 2
tria "Tipo" "Estándar"
marca_cella "Lectura" "Permitir"
clic_prop "Aceptar" "sobre" 20
roda "avall" 3
roda_fins "Final" "avall"
espera_no_text "Cargando" 30
espera_calma 5
ressalta "jv1"
captura_vm "usuario creado" "Se ve el usuario" "finestra"
pc "Cisco Packet Tracer"
pc_obre "R1" "CLI"
pc_ip "PC0" "192.168.1.2" "255.255.255.0" "192.168.1.1"
vm u "Ubuntu" "ubuntu"
fitxer "/tmp/a.txt" "afegeix"
linia "  sangrado"
linia ""
linia "fin"
fi_fitxer
executa_tot "show run" "--More--" 3
si_falla tecla "ctrl+c"
final
'''
SMALL = {"practica": "T1", "titol": "Prova", "steps": [{"fn": "espera", "a": ["1"]}]}


def trim(steps):
    """Los pasos sin los argumentos vacíos del final (guardar los rellena hasta el tamaño del paso; no cambia lo que dicen)."""
    out = []
    for st in steps:
        a = list(st["a"])
        while a and not a[-1]:
            a.pop()
        out.append({**st, "a": a})
    return out


class Servidor(unittest.TestCase):
    """El servidor de verdad en un puerto libre, con carpetas temporales (nunca los datos del alumno)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.saved = (server.DATA, server.DOCS, server.OUT, server.PORT, server.RUN)
        cls.running, server.vmlib.running_vms = server.vmlib.running_vms, (lambda: [])      # ni VBoxManage ni las VMs de este PC
        server.DATA, server.DOCS, server.OUT, server.RUN = Path(cls.tmp), Path(cls.tmp) / "practiques", Path(cls.tmp) / "out", None
        server.DOCS.mkdir(parents=True)
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        server.PORT = cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        server.DATA, server.DOCS, server.OUT, server.PORT, server.RUN = cls.saved
        server.vmlib.running_vms = cls.running
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        for f in Path(self.tmp).glob("settings.json"):
            f.unlink()
        for f in server.DOCS.glob("*"):
            f.unlink()
        server.RUN = None

    def call(self, path, body=None, token=True):
        """(código, respuesta): JSON ya leído, o los bytes si no es JSON."""
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", headers={"X-Token": server.TOKEN} if token else {})
        if body is not None:
            req.data, req.method = json.dumps(body).encode(), "POST"
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                code, data, ctype = r.status, r.read(), r.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            code, data, ctype = e.code, e.read(), e.headers.get("Content-Type", "")
        return code, (json.loads(data) if "json" in ctype else data)

    def save(self, doc):
        code, r = self.call("/api/save", {"doc": doc})
        self.assertEqual(code, 200)
        return r

    # ------------------------------------------------------------ /api/spec

    def test_spec_trae_toda_la_tabla_del_lenguaje(self):
        code, r = self.call("/api/spec")
        self.assertEqual(code, 200)
        self.assertEqual(list(r["spec"]), list(dsl.SPEC))
        self.assertEqual({s["grup"] for s in r["spec"].values()} - {g["id"] for g in r["grupos"]}, set())     # ningún grupo sin título
        for fn, s in r["spec"].items():
            self.assertEqual(s["args"], dsl.SPEC[fn]["args"], fn)
            self.assertTrue(s["ajuda"], fn)
        self.assertEqual(set(r["condiciones"]), {"falla", "veu", "noveu", "surt"})
        self.assertEqual(r["cabecera"], ["practica", "titol", "modul", "ra", "professor", "curs"])
        self.assertIn("final", r["ocultos"])
        self.assertTrue(set(r["dins"]) <= set(dsl.SPEC) and set(r["sin_condicion"]) <= set(dsl.SPEC))

    def test_cada_paso_tiene_nombre_para_el_alumno(self):
        _, r = self.call("/api/spec")
        for fn in dsl.SPEC:
            if fn != "final":
                self.assertIn(fn, server.TITLES, fn)
                self.assertEqual(r["spec"][fn]["nombre"], server.TITLES[fn])
                self.assertNotEqual(r["spec"][fn]["nombre"], fn, fn)
        self.assertFalse(set(server.TITLES) - set(dsl.SPEC))      # ni nombres de pasos que ya no existen

    def test_spec_pide_la_clave_de_la_sesion(self):
        self.assertEqual(self.call("/api/spec", token=False)[0], 403)

    def test_todo_paso_validado_tiene_quien_lo_haga_en_el_motor(self):
        # `final` lo pone la aplicación sola y el bucle principal lo para antes de buscarle un `do_`
        missing = [fn for fn in dsl.SPEC if fn != "final" and not callable(getattr(engine.Run, "do_" + fn, None))]
        self.assertEqual(missing, [])

    # ------------------------------------------------------------ guardar y leer sin perder nada

    def test_ida_y_vuelta_con_los_pasos_y_condiciones_nuevos(self):
        doc, problems = server.import_script(SCRIPT)
        self.assertEqual(problems, [])
        errors, _, code, _ = server.build_doc(doc)
        self.assertEqual(errors, [])
        saved = self.save({**doc, "id": None})
        self.assertEqual((saved["errors"], saved["warnings"]), ([], []))
        self.assertEqual(saved["code"], code)
        _, back = self.call("/api/doc?id=" + saved["id"])
        for key in ("practica", "titol", "modul", "ra", "professor", "curs"):
            self.assertEqual(back[key], doc[key], key)
        self.assertEqual(trim(back["steps"]), trim(doc["steps"]))
        again = server.import_script(saved["code"])[0]
        self.assertEqual(trim(again["steps"]), trim(doc["steps"]))
        self.assertEqual(again["modul"], "MP02")

    def test_guardar_dos_veces_da_lo_mismo(self):
        doc = server.import_script(SCRIPT)[0]
        first = self.save({**doc, "id": None})
        _, back = self.call("/api/doc?id=" + first["id"])
        second = self.save(back)
        self.assertEqual((second["id"], second["code"]), (first["id"], first["code"]))

    def test_conserva_las_cuatro_condiciones_y_la_ventana(self):
        steps = [{"fn": "espera", "a": ["1"]},
                 {"fn": "clic_text", "a": ["A", ""], "c": "veu", "ct": "uno"},
                 {"fn": "clic_text", "a": ["B", ""], "c": "noveu", "ct": "dos", "w": "Ventana B"},
                 {"fn": "executa", "a": ["ls", ""], "c": "surt", "ct": "tres"},
                 {"fn": "tecla", "a": ["Return"], "c": "falla", "ct": "se descarta"},
                 {"fn": "tecla", "a": ["Tab"], "c": "inventada", "ct": "x"}]
        r = self.save({**SMALL, "steps": steps})
        got = self.call("/api/doc?id=" + r["id"])[1]["steps"]
        self.assertEqual([(s.get("c"), s.get("ct"), s.get("w")) for s in got],
                         [(None, None, None), ("veu", "uno", None), ("noveu", "dos", "Ventana B"), ("surt", "tres", None),
                          ("falla", None, None), (None, None, None)])

    def test_un_paso_de_cuatro_argumentos_no_pierde_el_cuarto(self):
        r = self.save({**SMALL, "steps": [{"fn": "pc_ip", "a": ["PC0", "10.0.0.2", "255.0.0.0", "10.0.0.1"]}, {"fn": "espera", "a": ["1"]}]})
        self.assertEqual(self.call("/api/doc?id=" + r["id"])[1]["steps"][0]["a"], ["PC0", "10.0.0.2", "255.0.0.0", "10.0.0.1"])

    def test_los_errores_y_avisos_salen_tal_cual_los_da_dsl(self):
        doc = {**SMALL, "steps": [{"fn": "executa", "a": ["", "x"]}, {"fn": "roda", "a": ["lado", ""]}]}
        r = self.save(doc)
        self.assertEqual((r["errors"], r["warnings"]), build_two(r["id"]))
        self.assertTrue(r["errors"])

    def test_ya_no_avisa_de_la_accion_manual_del_principio(self):
        r = self.save({**SMALL, "steps": [{"fn": "executa", "a": ["ls", ""]}]})
        self.assertFalse([w for w in r["warnings"] if "manual" in w["msg"].lower()])
        self.assertNotIn("conviene una acci", json.dumps(r, ensure_ascii=False))
        for name in ("web/app.js", "web/index.html"):
            self.assertNotIn("conviene una acci", (APP / name).read_text(encoding="utf-8"))

    # ------------------------------------------------------------ ajustes

    def test_ajustes_nuevos_por_defecto(self):
        s = self.call("/api/state")[1]
        self.assertEqual((s["uac_auto"], s["latido"], s["plantilla"], s["plantilla_ok"]), (True, True, "", None))
        self.assertEqual(server.run_settings(), {"uac_auto": True, "latido": True, "plantilla": ""})

    def test_ajustes_nuevos_se_guardan_y_se_leen(self):
        self.assertEqual(self.call("/api/settings", {"student": {}, "layout": "us", "onfail": "auto", "verify": True,
                                                       "uac_auto": False, "latido": False, "plantilla": "  /no/existe.docx "})[0], 200)
        saved = json.loads((Path(self.tmp) / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual((saved["uac_auto"], saved["latido"], saved["plantilla"], saved["layout"]), (False, False, "/no/existe.docx", "us"))
        s = self.call("/api/state")[1]
        self.assertEqual((s["uac_auto"], s["latido"], s["plantilla"], s["plantilla_ok"], s["onfail"]), (False, False, "/no/existe.docx", False, "auto"))

    def test_un_cliente_viejo_sin_los_ajustes_nuevos_no_los_borra(self):
        self.call("/api/settings", {"student": {}, "uac_auto": False, "latido": False, "plantilla": "/x.docx"})
        self.call("/api/settings", {"student": {}, "layout": "es", "onfail": "ask"})
        s = self.call("/api/state")[1]
        self.assertEqual((s["uac_auto"], s["latido"], s["plantilla"]), (False, False, "/x.docx"))

    def test_guardar_un_ajuste_suelto_no_borra_los_datos_del_alumno(self):
        datos = {"ALUMNE": "Maria", "COGNOM": "Puig", "INICIALS": "MP", "USUARI": "alumne"}
        engine.save_student(datos)
        self.call("/api/settings", {"layout": "us", "onfail": "auto", "verify": True})        # sin «student»
        self.assertEqual(engine.load_student(), datos)
        self.call("/api/settings", {"student": "no es un diccionario"})
        self.assertEqual(engine.load_student(), datos)
        self.call("/api/settings", {"student": {"USUARI": "maria", "COGNOM": ""}})            # solo cambia lo que viene
        self.assertEqual(engine.load_student(), {**datos, "USUARI": "maria", "COGNOM": ""})
        engine.save_student({})

    def test_un_ajuste_que_no_viene_se_conserva(self):
        self.call("/api/settings", {"student": {}, "layout": "us", "onfail": "auto", "verify": True})
        self.call("/api/settings", {"latido": False})                                         # ni layout, ni onfail, ni verify
        s = self.call("/api/state")[1]
        self.assertEqual((s["layout"], s["onfail"], s["verify"], s["latido"]), ("us", "auto", True, False))
        self.call("/api/settings", {"onfail": "ask", "verify": False})
        s = self.call("/api/state")[1]
        self.assertEqual((s["layout"], s["onfail"], s["verify"]), ("us", "ask", False))

    def test_el_permiso_de_reiniciar_se_ve_y_se_cambia_en_ajustes(self):
        import desatasco
        self.addCleanup(desatasco.poner_permiso_reiniciar, "")
        desatasco.poner_permiso_reiniciar("")
        self.assertEqual(self.call("/api/state")[1]["reiniciar"], "preguntar")
        for valor, guardado in (("siempre", "siempre"), ("nunca", "nunca"), ("cualquier cosa", "nunca"),
                                ("preguntar", "")):
            self.call("/api/settings", {"reiniciar": valor})
            self.assertEqual(desatasco.permiso_reiniciar(), guardado, valor)
            self.assertEqual(self.call("/api/state")[1]["reiniciar"], guardado or "preguntar")
        desatasco.poner_permiso_reiniciar("siempre")      # (lo que contestó en la tarjeta de la práctica, también se ve)
        self.call("/api/settings", {"latido": False})      # (un ajuste suelto no lo cambia)
        self.assertEqual(self.call("/api/state")[1]["reiniciar"], "siempre")
        html = (APP / "web" / "index.html").read_text(encoding="utf-8")
        sel = html[html.index('<select id="s_reiniciar">'):]
        sel = sel[:sel.index("</select>")]
        self.assertEqual(re.findall(r'value="(\w+)"', sel), ["preguntar", "siempre", "nunca"])
        js = (APP / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn('$("s_reiniciar").value = s.reiniciar || "preguntar";', js)
        self.assertIn('reiniciar: $("s_reiniciar").value', js)

    def test_plantilla_buena_y_la_tilde_se_expande(self):
        import docx
        home = Path(self.tmp) / "casa"
        home.mkdir(exist_ok=True)
        docx.Document().save(str(home / "mia.docx"))
        with mock.patch.dict("os.environ", {"HOME": str(home)}):
            _, r = self.call("/api/settings", {"student": {}, "plantilla": "~/mia.docx"})
        self.assertEqual(r["plantilla_ok"], True)
        self.assertEqual(self.call("/api/state")[1]["plantilla"], str(home / "mia.docx"))

    def test_la_practica_arranca_con_los_ajustes(self):
        seen = []

        class Falsa:
            status = "running"

            def __init__(self, *args):
                seen.append(args)

        doc = self.save(SMALL)["id"]
        self.call("/api/settings", {"student": {}, "layout": "us", "onfail": "auto", "verify": True,
                                    "uac_auto": False, "latido": True, "plantilla": "/p.docx"})
        with mock.patch.object(engine, "Run", Falsa):
            self.assertEqual(self.call("/api/run/start", {"id": doc, "from": 0})[0], 200)
            server.RUN = None
            self.call("/api/settings", {"student": {}, "uac_auto": True, "latido": False, "plantilla": ""})
            self.assertEqual(self.call("/api/run/start", {"id": doc, "from": 0})[0], 200)
        (d, layout, start, out, onfail, verify, st), (_, _, _, _, _, _, st2) = seen
        self.assertEqual((d["id"], layout, start, onfail, verify), (doc, "us", 0, "auto", True))
        self.assertEqual(st, {"uac_auto": False, "latido": True, "plantilla": "/p.docx"})
        self.assertEqual(st2, {"uac_auto": True, "latido": False, "plantilla": ""})

    def test_el_motor_de_verdad_recibe_los_ajustes(self):
        class Quieta(engine.Run):
            autostart = False

        run = Quieta({"id": "x", "steps": [{"fn": "espera", "a": ["1"]}]}, "es", 0, Path(self.tmp) / "o", "ask", False,
                     {"uac_auto": False, "latido": False, "plantilla": "/p.docx"})
        self.assertEqual((run.settings["uac_auto"], run.settings["latido"], run.settings["plantilla"]), (False, False, "/p.docx"))

    def test_elegir_archivo_de_plantilla(self):
        ok = subprocess.CompletedProcess([], 0, stdout="/home/a/b.docx\n", stderr="")
        with mock.patch.object(subprocess, "run", return_value=ok):
            self.assertEqual(self.call("/api/pickfile", {})[1], {"path": "/home/a/b.docx"})
        with mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 1, stdout="", stderr="")):
            self.assertEqual(self.call("/api/pickfile", {})[1], {"path": ""})        # cancelar no es un error
        with mock.patch.object(subprocess, "run", side_effect=FileNotFoundError):
            r = self.call("/api/pickfile", {})[1]
        self.assertEqual(r["path"], "")
        self.assertIn("escribe la ruta", r["why"])

    # ------------------------------------------------------------ lo que la ventana ve de la práctica

    def test_el_estado_trae_el_uso_de_la_ia_de_hoy(self):
        uso = self.call("/api/state")[1]["ia_uso"]
        self.assertEqual(set(uso), {"hoy", "tope"})

    def test_la_ventana_recibe_maquinas_ia_y_tarjeta_de_espera(self):
        class Quieta(engine.Run):
            autostart = False

        run = Quieta({"id": "abc", "practica": "P", "steps": [{"fn": "espera", "a": ["1"]}]}, "es", 0, Path(self.tmp) / "o", "ask")
        run._mstate = {"w": "esperando a que inicies sesión", "k": "lista"}
        run.vm_names = {"vm": "x", "w": "Windows 10", "k": "Kali"}
        run.prompt = {"kind": "espera", "text": "Inicia sesión en: «Windows 10». Sigo sola cuando estén dentro.", "auto": True,
                      "machines": run.machines()}
        run.status = "waiting"
        server.RUN = run
        r = self.call("/api/run")[1]
        self.assertEqual([(m["name"], m["estado"]) for m in r["machines"]], [("Windows 10", "esperando a que inicies sesión"), ("Kali", "lista")])
        self.assertEqual(set(r["ia"]), {"hoy", "tope"})
        self.assertEqual((r["prompt"]["kind"], r["prompt"]["auto"], len(r["prompt"]["machines"])), ("espera", True, 2))
        # el botón «Continuar» de la tarjeta contesta (con el número de la tarjeta que se ve)
        self.assertEqual(self.call("/api/run/answer", {"value": True, "pid": r["pid"]})[0], 200)
        self.assertTrue(run._event.is_set() and run._answer is True)

    def test_recien_instalada_sin_clave_no_se_pone_en_modo_ia(self):
        import ai
        ollama = {"name": "Ollama (en este ordenador)", "on": True, "url": "http://127.0.0.1:11434/v1", "key": "", "model": ""}
        gemini = {"name": "Gemini", "on": True, "url": "https://generativelanguage.googleapis.com/v1beta/openai", "key": "", "model": ""}
        with mock.patch.object(ai, "services", return_value=[ollama, gemini]):      # como viene de serie: sin ninguna clave
            self.assertEqual(server.load_settings(), {})
            s = self.call("/api/state")[1]
            self.assertEqual((s["onfail"], s["verify"]), ("ask", False))
        with mock.patch.object(ai, "services", return_value=[ollama, {**gemini, "key": "x"}]):      # ya ha puesto su clave
            self.assertEqual(server.load_settings(), {"onfail": "ia", "verify": True})

    def test_un_doble_clic_no_contesta_la_pregunta_siguiente(self):
        class Quieta(engine.Run):
            autostart = False

        run = Quieta({"id": "abc", "practica": "P", "steps": [{"fn": "manual", "a": ["Haz A"]}]}, "es", 0, Path(self.tmp) / "o", "ask")
        server.RUN = run
        run.prompt, run.status = {"kind": "manual", "text": "Haz A"}, "waiting"
        pid = self.call("/api/run")[1]["pid"]
        self.call("/api/run/answer", {"value": True, "pid": pid})          # primer clic: vale
        self.assertTrue(run._event.is_set() and run._answer is True)
        # el motor pasa a la pregunta siguiente antes de que llegue el segundo clic
        run._event.clear()
        run._answer = None
        run.prompt = {"kind": "pregunta", "text": "Nombre del grupo"}
        self.call("/api/run/answer", {"value": True, "pid": pid})          # segundo clic del doble clic: se descarta
        self.assertFalse(run._event.is_set())
        self.assertIsNone(run._answer)
        self.call("/api/run/answer", {"value": True})                      # sin número de tarjeta tampoco vale
        self.assertFalse(run._event.is_set())
        # aunque la tarjeta nueva sea igual que la anterior (manual + manual), tiene otro número
        run.prompt = {"kind": "manual", "text": "Haz A"}
        pid2 = self.call("/api/run")[1]["pid"]
        self.assertNotEqual(pid2, pid)
        self.call("/api/run/answer", {"value": "grupo1", "pid": pid2})
        self.assertEqual(run._answer, "grupo1")
        # y la ventana desactiva los botones de la tarjeta al primer clic
        js = (Path(server.__file__).parent / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("pid", js)
        self.assertIn("disabled = true", js)

    # ------------------------------------------------------------ la ventana

    def test_la_pagina_trae_los_campos_nuevos(self):
        code, html = self.call("/")
        self.assertEqual(code, 200)
        html = html.decode()
        for ident in ("modul", "ra", "professor", "curs", "s_uac", "s_latido", "s_plantilla", "s_pick", "palette", "now", "fleet"):
            self.assertIn(f'id="{ident}"', html, ident)
        self.assertIn("Aceptar sola el aviso de administrador", html)
        self.assertIn("Mantener despiertas las máquinas", html)
        self.assertIn(server.TOKEN, html)
        self.assertEqual(self.call("/app.js")[0], 200)
        self.assertEqual(self.call("/app.css")[0], 200)

    def test_la_ventana_no_pinta_texto_ajeno_como_html(self):
        js = (APP / "web/app.js").read_text(encoding="utf-8")
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
            self.assertNotIn(bad, js)
        self.assertIn("Sigo sola en cuanto acabes", js)       # la tarjeta «espera»
        self.assertIn("/api/spec", js)

    @unittest.skipUnless(shutil.which("node"), "sin node no se puede comprobar la sintaxis")
    def test_app_js_tiene_buena_sintaxis(self):
        p = subprocess.run(["node", "--check", str(APP / "web/app.js")], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_no_se_sirve_a_otro_host(self):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/spec", headers={"X-Token": server.TOKEN, "Host": "otro.com"})
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(cm.exception.code, 403)


def build_two(did):
    """Errores y avisos de un guion guardado, calculados otra vez con dsl."""
    doc = json.loads((server.DOCS / f"{did}.json").read_text(encoding="utf-8"))
    errors, warnings, _, _ = dsl.build_doc(doc)
    return errors, warnings


class CapturaDeAntes(unittest.TestCase):
    """La pantalla de la máquina antes de ejecutar (`idle_screen`) va por la puerta de vbox.py: con tope de tiempo, sin
    las variables de Qt de la app y, con las pruebas en marcha, sin llegar nunca a un VBoxManage de verdad."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.data = mock.patch.object(server, "DATA", Path(self.tmp))
        self.vms = mock.patch.object(server.vmlib, "running_vms", lambda: ["Kali Prueba"])
        self.data.start(), self.vms.start()
        self.addCleanup(self.data.stop)
        self.addCleanup(self.vms.stop)

    def test_con_las_pruebas_no_llega_al_virtualbox_de_verdad(self):
        self.assertIs(subprocess.run.__module__, "subprocess")      # (la de verdad: el cerrojo tiene que saltar)
        with self.assertRaises(AssertionError) as got:
            server.idle_screen()
        self.assertIn("VirtualBox de verdad", str(got.exception))

    def test_solo_por_lo_publico_de_vbox(self):
        # (REV-UNION 11) nada de `vbox._vbox` desde fuera: la captura tiene su puerta (`vbox.captura`)
        import inspect
        self.assertNotRegex(inspect.getsource(server), r"vbox\._\w")
        calls = []
        with mock.patch.object(server.vbox, "captura", lambda m, ruta, timeout=15: calls.append((m, timeout)) or False):
            self.assertIsNone(server.idle_screen())
        self.assertEqual(calls, [("Kali Prueba", server.SHOT_SECS)])

    def test_con_tope_de_tiempo_y_entorno_limpio(self):
        calls = []

        def run(cmd, **kw):
            calls.append((cmd, kw))
            Path(cmd[-1]).write_bytes(b"png")
            return subprocess.CompletedProcess(cmd, 0, "", "")
        with mock.patch.dict("os.environ", {"QT_QPA_PLATFORM_PLUGIN_PATH": "/opencv/qt"}), \
                mock.patch("subprocess.run", run):
            self.assertEqual(server.idle_screen(), b"png")
        cmd, kw = calls[0]
        self.assertEqual(cmd[:4], ["VBoxManage", "controlvm", "Kali Prueba", "screenshotpng"])
        self.assertEqual(kw["timeout"], server.SHOT_SECS)
        self.assertLessEqual(server.SHOT_SECS, 15)
        self.assertNotIn("QT_QPA_PLATFORM_PLUGIN_PATH", kw["env"])


if __name__ == "__main__":
    unittest.main()
