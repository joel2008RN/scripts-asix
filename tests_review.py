"""Pruebas del revisor por tandas (`review.py`): qué apunta de cada paso, qué le cuenta a la IA, cuándo descansa, cuándo se
apaga y qué no sale nunca de este ordenador.

    .venv/bin/python -m unittest tests_review -v
"""
import testkit  # noqa: F401
import json
import time
import unittest
from unittest import mock

import ai
import core
import engine
import ocr
import term
import vm
from testkit import FakeAI, FakeVM, box, fake_fronts, fake_run, fake_screen, fake_services


def judge_all(seen=None, verdict=("OK", "")):
    """Un `ai.judge` de mentira que da el mismo veredicto a todos los puntos y apunta lo que recibe."""
    def judge(items, hide=(), image=None, brief=""):
        if seen is not None:
            seen.append({"items": [dict(it) for it in items], "hide": list(hide), "image": image, "brief": brief})
        return {it["n"]: verdict for it in items}, "Gemini", ""
    return judge


class Base(unittest.TestCase):
    def revisor(self, judge, onfail="auto", line='titol "1" "Instal·lació"\nexecuta "ls"'):
        run, vmx = fake_run(line, {"a": []}, {}, onfail)
        run.i, run.failed = 1, []
        run.doc, run.ctx_all, run.ctx_part, run.by_ai = {"practica": "T", "titol": "Prova"}, "Montar un servidor", "", False
        run.cards = {"vm": {"label": "Servidor", "system": "Ubuntu Server"}}
        self.addCleanup(setattr, ai, "judge", ai.judge)      # (el de verdad, tal como estaba antes de esta prueba)
        ai.judge = judge
        v = engine.Verifier(run)
        self.addCleanup(v.close)
        run.verifier = v
        run.sleep = lambda secs: time.sleep(0.01)
        return run, v


class RevisorIA(Base):
    """El revisor dentro de una práctica: marca cada paso, cuenta los fallos y nunca la tumba."""

    def test_el_revisor_marca_cada_paso_y_apunta_los_fallos(self):
        seen = []

        def judge(items, hide=(), image=None, brief=""):
            seen.append([it["n"] for it in items])
            return {it["n"]: (("FALLO", "no existe") if "vsftp" in it["what"] else ("OK", "")) for it in items}, "Gemini", ""
        run, v = self.revisor(judge)
        v.add(3, "orden", "ls -l", screen="total 0")
        v.add(4, "orden", "clear", screen="")                    # no hay nada que juzgar
        v.add(5, "orden", "apt install vsftp", screen="E: …")
        v.add(5, "orden", "apt install vsftp", screen="E: … (segundo intento)")      # repetido: vale el último
        v.flush(5)
        self.assertEqual(seen, [[4, 6]])                          # una sola pregunta para los dos pasos
        self.assertEqual(v.marks, {"3": ["OK", ""], "5": ["FALLO", "no existe"]})
        self.assertEqual([n["i"] for n in run.notes], [5])        # el fallo queda como aviso, en su paso
        self.assertIn("paso 4 bien", run.log[-1]["msg"])
        self.assertEqual(v.summary(), "Revisión de la IA: 1 bien, 1 con fallo (pasos 6).")
        self.assertFalse(run.review_pause())                      # en modo sin parar no se pregunta nada
        self.assertEqual(run.asked, [])

    def test_la_captura_de_una_maquina_se_manda_con_su_imagen_y_la_del_pc_no(self):
        seen = []
        run, v = self.revisor(judge_all(seen))
        v.add(2, "orden", "ls", screen="total 0")
        v.add(3, "captura", "La llista", screen="total 0", png=b"PNG-vm")
        v.flush(5)
        v.add(4, "captura", "El router", screen="Router#", png=None)      # la de este ordenador: sin imagen
        v.flush(5)
        self.assertEqual([s["image"] for s in seen], [(4, b"PNG-vm"), None])

    def test_una_accion_se_revisa_con_la_pantalla_que_ha_dejado(self):
        got = []

        def judge(items, hide=(), image=None, brief=""):
            got.extend((it["kind"], it["what"], it["screen"]) for it in items)
            return {it["n"]: ("DUDA", "no se ve") for it in items}, "Gemini", ""
        run, v = self.revisor(judge)
        old = (ocr.read, engine.vmlib.text_rows)
        ocr.read = lambda png: [{"text": "Ejecutar"}]
        engine.vmlib.text_rows = lambda items: items
        self.addCleanup(lambda: (setattr(ocr, "read", old[0]), setattr(engine.vmlib, "text_rows", old[1])))
        before = len(run.log)
        v.add(1, "accion", engine.Run.ACTIONS["obre"].format("cmd"), png=b"x", os="Windows")
        v.flush(5)
        self.assertEqual(got, [("accion", "Abrir el programa «cmd»", "Ejecutar")])
        self.assertEqual(v.count["DUDA"], 1)
        self.assertFalse([e for e in run.log[before:] if "no lo tiene claro" in e["msg"]])      # la duda de un clic no se cuenta al alumno

    def test_en_modo_preguntar_se_para_a_contarlo(self):
        run, v = self.revisor(lambda items, hide=(), image=None, brief="": ({items[0]["n"]: ("FALLO", "permiso denegado")}, "Gemini", ""),
                              onfail="ask")
        v.add(1, "orden", "cat /etc/shadow", screen="Permiso denegado")
        v.flush(5)
        self.assertTrue(run.review_pause())
        self.assertEqual(run.asked, ["manual"])
        self.assertFalse(run.review_pause())                      # cada fallo se cuenta una sola vez

    def test_un_error_interno_del_revisor_no_tumba_nada(self):
        calls = []

        def judge(items, hide=(), image=None, brief=""):
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("boom")
            return {it["n"]: ("OK", "") for it in items}, "Gemini", ""
        run, v = self.revisor(judge)
        v.add(1, "orden", "ls", screen="x")
        v.flush(5)
        self.assertFalse(v.off)                                   # un tropiezo suelto no lo apaga…
        v.rest_until = 0
        v.flush(5)
        self.assertEqual((len(calls), v.count["OK"], v.count["sin"]), (2, 1, 0))      # …y la tanda vuelve a probarse

    def test_el_texto_que_ve_el_revisor_es_el_de_la_ultima_orden(self):
        rows = ["anna@pc:~$ cat noexiste", "cat: noexiste: No existe el archivo o el directorio", "anna@pc:~$ sleep 4", "anna@pc:~$"]
        items = [box(t, 30, 20 + 20 * n) for n, t in enumerate(rows)]
        self.assertEqual(vm.output_text(items, "sleep 4", "anna@pc:~$"), "anna@pc:~$ sleep 4\nanna@pc:~$")
        router = [box("Router#terminal length 0", 30, 20), box("% Invalid input detected at '^' marker.", 30, 40), box("Router#", 30, 60)]
        self.assertIn("invalid input detected", term.errors_in(vm.output_text(router, "terminal length 0", "Router#")))


class Descanso(Base):
    """Un cupo del minuto no apaga el revisor: descansa y vuelve. Solo el del día lo apaga, y lo dice una vez."""

    def test_el_cupo_del_minuto_descansa_y_vuelve_con_lo_pendiente(self):
        answers = [({}, None, "cupo: Gemini: cupo gratuito agotado por ahora"),
                   ({}, None, "cupo: Gemini: cupo gratuito agotado por ahora")]
        calls = []

        def judge(items, hide=(), image=None, brief=""):
            calls.append([it["n"] for it in items])
            return answers.pop(0) if answers else ({it["n"]: ("OK", "") for it in items}, "Gemini", "")
        run, v = self.revisor(judge)
        v._wait = lambda: 1.2
        v.add(1, "orden", "ls", screen="a")
        v.add(2, "orden", "pwd", screen="b")
        v.flush(0.6)
        self.assertFalse(v.off)
        self.assertTrue(v.resting())
        self.assertEqual(len(calls), 1)
        v.add(3, "orden", "whoami", screen="c")                  # mientras descansa, sigue apuntando
        started = time.time()
        v.flush(0.1)                                              # pero no frena a la práctica
        self.assertLess(time.time() - started, 0.5)
        v.flush(4)
        self.assertEqual((v.count["OK"], v.count["sin"], v.off), (3, 0, False))
        self.assertEqual(len([e for e in run.log if "descansa" in e["msg"]]), 1)      # un solo aviso por descanso, no uno por intento
        self.assertEqual(calls[-1], [2, 3, 4])                    # lo pendiente vuelve a la cola junto con lo nuevo

    def test_el_cupo_del_dia_apaga_y_lo_dice_una_sola_vez(self):
        calls = []

        def judge(items, hide=(), image=None, brief=""):
            calls.append(len(items))
            return {}, None, "cupo: Gemini: cupo de hoy agotado (se renueva a las 09:00)"
        run, v = self.revisor(judge)
        v.add(1, "orden", "ls", screen="x")
        v.flush(5)
        self.assertTrue(v.off)
        v.add(2, "orden", "pwd", screen="y")                      # ya no se pregunta más
        v.flush(1)
        self.assertEqual(calls, [1])
        self.assertEqual(len([e for e in run.log if "deja de revisar" in e["msg"]]), 1)
        self.assertIn("La práctica sigue igual", run.log[-1]["msg"])
        self.assertEqual(v.summary(), "Revisión de la IA: 0 bien, 0 con fallo, 2 sin revisar.")
        self.assertFalse(run.review_capture(b"png", "pie"))       # y las capturas no esperan a nadie

    def test_clases_de_no_contesta(self):
        kind = engine.Verifier.kind
        self.assertEqual(kind("cupo: Gemini: cupo gratuito agotado por ahora"), "minuto")
        self.assertEqual(kind("cupo: Gemini: cupo de hoy agotado (se renueva a las 09:00)"), "dia")
        self.assertEqual(kind("Gemini: sin cupo: hoy ya se han hecho las 1500 llamadas permitidas (mañana se renueva)"), "dia")
        self.assertEqual(kind("Gemini: sin cupo para esto: llevas 1200 de 1500 llamadas de hoy y se guardan las que quedan"), "dia")
        self.assertEqual(kind("no hay ninguna IA configurada"), "nada")
        self.assertEqual(kind("Gemini: no responde (TimeoutError)"), "otro")

    def test_sin_ninguna_ia_se_apaga_a_la_primera_y_con_tropiezos_a_la_sexta(self):
        run, v = self.revisor(lambda items, hide=(), image=None, brief="": ({}, None, "no hay ninguna IA configurada"))
        v.add(1, "orden", "ls", screen="x")
        v.flush(5)
        self.assertTrue(v.off)
        run, v = self.revisor(lambda items, hide=(), image=None, brief="": ({}, None, "Gemini: no responde (URLError)"))
        for n in range(6):
            v.rest_until = 0
            v.add(n, "orden", f"ls {n}", screen="x")
            v.flush(5)
        self.assertTrue(v.off)
        self.assertEqual(len([e for e in run.log if "no ha podido revisar" in e["msg"]]), 1)      # el primer tropiezo se cuenta, los demás no

    def test_la_cola_no_crece_sin_limite(self):
        run, v = self.revisor(judge_all())
        v.rest_until = time.time() + 600
        for n in range(60):
            v.add(n, "orden", f"ls {n}", screen="x")
        self.assertEqual((len(v.q), v.count["sin"]), (v.QUEUE, 20))
        self.assertEqual(v.q[0]["i"], 20)                         # se pierde lo más antiguo


class Contexto(Base):
    """Lo que el motor le cuenta a la IA: qué se pretendía, qué se esperaba y qué ya comprobó el programa."""

    CODE = ('context "Montar un servidor de ficheros para la clase."\ntitol "1.2" "Instal·lació del servidor"\n'
            'context "Se instala vsftpd y se comprueba que arranca."\ntext "Instal·lem el paquet."\nexecuta "apt install vsftpd"\n'
            'ha_de_sortir "vsftpd"\ntext "Ara provem un accés sense permís."\nexecuta_error "cat /etc/shadow" "Permission denied|Permiso denegado"\n'
            'captura_vm "Es veu el paquet instal·lat" "La instal·lació"')

    def run_(self, i):
        run, vmx = fake_run(self.CODE, {"a": []}, {})
        run.doc, run.ctx_all, run.ctx_part, run.by_ai, run.cards = {"practica": "T"}, "", "", False, {"vm": {"label": "Servidor"}}
        run.i = i
        return run

    def test_el_contexto_dice_que_se_pretendia_y_no_mete_el_pie_de_una_captura_futura(self):
        run = self.run_(4)      # la orden apt install
        run.ctx_all = "Montar un servidor de ficheros para la clase."
        text = run.context()
        self.assertIn("Instal·lació del servidor", text)
        self.assertIn("Instal·lem el paquet.", text)
        self.assertIn("Se instala vsftpd", text)                  # el context del apartado
        self.assertIn("objetivo: Montar un servidor", text)       # el global
        self.assertIn("se espera ver: «vsftpd»", text)            # lo esperado del propio paso
        self.assertNotIn("La instal·lació", text)                 # NI el pie de la captura de después
        self.assertNotIn("después se captura", text)

    def test_expect_de_cada_paso(self):
        run = self.run_(4)
        self.assertEqual(run.expect(4)["expect"], "vsftpd")
        self.assertEqual(run.expect(7), {"goal": "Ara provem un accés sense permís. · Se instala vsftpd y se comprueba que arranca.",
                                         "expect": "", "must_fail": "Permission denied|Permiso denegado"})
        self.assertEqual(run.expect(8)["expect"], "Es veu el paquet instal·lat")
        self.assertIn("el error «Permission denied|Permiso denegado» se busca a propósito", run.context(7))

    def test_las_ordenes_anteriores_y_nada_de_datos_del_alumno(self):
        run = self.run_(7)
        run.vars = {"ALUMNE": "Marcos Pellicer"}
        self.assertIn("órdenes anteriores: apt install vsftpd", run.context())
        run.steps[3]["a"][0] = "Hola $ALUMNE"
        self.assertIn("$ALUMNE", run.context(4))                  # el texto del guion tal cual: el nombre real no sale de aquí
        self.assertNotIn("Marcos", run.context(4))

    def test_el_revisor_recibe_lo_esperado_y_lo_comprobado(self):
        seen = []
        run, v = self.revisor(judge_all(seen), line=self.CODE)
        run.cards = {"vm": {"label": "Servidor", "system": "Ubuntu Server"}}
        run.last_out = {"cmd": "cat /etc/shadow", "text": "cat: /etc/shadow: Permission denied", "back": True, "errors": ["permission denied"],
                        "last": "anna@srv:~$"}
        run.i = 7
        run.review_command("cat /etc/shadow", b"antes", b"despues", "anna@srv:~$ ", ["permission denied"])
        v.flush(5)
        item = seen[0]["items"][0]
        self.assertEqual(item["must_fail"], "Permission denied|Permiso denegado")
        self.assertIn("ha vuelto el indicador", item["local"])
        self.assertTrue(any("el error buscado" in x and "SÍ ha salido" in x for x in item["local"]))
        self.assertTrue(item["screen"].startswith("anna@srv:~$ cat /etc/shadow\ncat: /etc/shadow: Permission denied"))
        self.assertTrue(seen[0]["brief"].startswith("PRÁCTICA:"), seen[0]["brief"][:60])     # la ficha va con TODA llamada
        # y un FALLO de la IA sobre el error que se buscaba a propósito es un acierto
        run.verifier.count["OK"] = 0
        self.assertEqual(run.verifier.marks, {"7": ["OK", ""]})

    def test_un_fallo_sobre_el_error_buscado_no_se_cuenta_pero_otro_fallo_si(self):
        run, v = self.revisor(judge_all(verdict=("FALLO", "da error")), line=self.CODE)
        run.last_out = {"cmd": "cat /etc/shadow", "text": "cat: /etc/shadow: Permission denied", "back": True, "errors": []}
        run.i = 7
        run.review_command("cat /etc/shadow", b"a", b"b", "", [])
        run.i = 4
        run.last_out = {"cmd": "apt install vsftpd", "text": "E: no se puede", "back": True, "errors": []}
        run.review_command("apt install vsftpd", b"a", b"b", "", ["e:"])
        v.flush(5)
        self.assertEqual((v.marks["7"][0], v.marks["4"][0]), ("OK", "FALLO"))

    def test_lo_que_el_programa_no_ha_visto_tambien_se_dice(self):
        run, v = self.revisor(judge_all(), line=self.CODE)
        run.last_out = {"cmd": "apt install vsftpd", "text": "Leyendo lista de paquetes", "back": False, "errors": []}
        facts, ok = run.checked("apt install vsftpd", [], run.expect(4))
        self.assertIn("el indicador NO ha vuelto", facts[0])
        self.assertIn("no se ha leído en la salida", facts[1])
        self.assertFalse(ok)
        run.last_out = {"cmd": "otra", "text": "x", "back": True, "errors": []}      # de otra orden: no se aplica
        self.assertEqual(run.checked("apt install vsftpd", [], run.expect(4)), ([], False))

    def test_una_captura_lleva_lo_que_debe_verse(self):
        seen = []
        run, v = self.revisor(judge_all(seen), line=self.CODE)
        run.i = 8
        old = ocr.read
        ocr.read = lambda png, zone=None, scale=None: [box("vsftpd instalado", 10, 10)]
        self.addCleanup(lambda: setattr(ocr, "read", old))
        run.machine = lambda: type("M", (), {"host": False})()
        run.review_capture(b"png", "La instal·lació")
        self.assertEqual(seen[0]["items"][0]["expect"], "Es veu el paquet instal·lat")
        self.assertEqual(seen[0]["items"][0]["screen"], "vsftpd instalado")
        self.assertEqual(seen[0]["image"], (9, b"png"))

    def test_una_captura_justo_despues_de_un_error_buscado_lo_sabe(self):
        seen = []
        run, v = self.revisor(judge_all(seen), line=self.CODE + '\nexecuta "ls"\ncaptura_vm "La carpeta" "Otra"')
        old = ocr.read
        ocr.read = lambda png, zone=None, scale=None: [box("cat: /etc/shadow: Permission denied", 10, 10)]
        self.addCleanup(lambda: setattr(ocr, "read", old))
        run.machine = lambda: type("M", (), {"host": False})()
        run.last_out = {"cmd": "cat /etc/shadow", "text": "cat: /etc/shadow: Permission denied", "back": True, "errors": []}
        run.i = 8
        run.review_capture(b"png", "La instal·lació")
        item = seen[0]["items"][0]
        self.assertEqual(item["must_fail"], "Permission denied|Permiso denegado")
        self.assertTrue(item["must_ok"])
        self.assertTrue(any("SÍ ha salido" in x for x in item["local"]))
        self.assertIn("Se espera este error", ai.judge_text([item]))
        run.i = 10      # una captura después de otra orden normal: nada de error buscado
        run.review_capture(b"png", "Otra")
        self.assertFalse(seen[-1]["items"][-1].get("must_fail"))

    def test_nada_de_imagenes_de_este_ordenador(self):
        seen = []
        run, v = self.revisor(judge_all(seen), line=self.CODE)
        run.i = 8
        old = ocr.read
        ocr.read = lambda png, zone=None, scale=None: [box("Router#", 10, 10)]
        self.addCleanup(lambda: setattr(ocr, "read", old))
        run.cur, run.vms = "pc:Router0", {"pc:Router0": type("W", (), {"host": True, "os_kind": lambda s: "cisco"})()}
        run.review_capture(b"png", "El router")
        self.assertIsNone(seen[0]["image"])

    def test_la_historia_del_paso_es_para_la_ia_y_sin_contrasenas(self):
        run, _ = fake_run('escriu "Clave-9999"\nexecuta "ls"', {"a": []}, {})
        run.log, run.doc, run.cards = [{"i": 0, "msg": "algo", "kind": "warn"}], {"practica": "T"}, {"vm": {"label": "Servidor"}}
        run.i = 1
        text = run.story(1)
        self.assertIn('escriu "•••"', text)
        self.assertNotIn("Clave-9999", text)
        self.assertIn("1. escriu", text)
        self.assertIn("algo", text)


class Secretos(unittest.TestCase):
    """Lo que no sale de este ordenador hacia ninguna IA, aunque todavía no se haya escrito."""

    def run_(self, code):
        run, _ = fake_run(code, {"a": []}, {})
        run.vars = {"ALUMNE": "Marcos Pellicer", "COGNOM": "Pellicer", "PASSWORD_BD": "bd-clave-1", "USUARI": "marcos"}
        return run

    def test_todos_los_escriu_del_guion_incluidos_los_futuros(self):
        run = self.run_('executa "passwd ana"\nescriu "Zeta-77-clave"\nescriu "Zeta-77-clave"\nescriu "s"\nexecuta "echo x"\nescriu "otra-clave"')
        run.i = 0      # (ninguno se ha ejecutado todavía)
        self.assertEqual(run.secrets(), ["bd-clave-1", "Zeta-77-clave", "otra-clave"])      # «s» es una confirmación, no un secreto

    def test_las_contrasenas_dentro_de_una_orden_y_la_de_sessio(self):
        run = self.run_('executa "net user ana Qw3rty-9 /add"\nexecuta "sshpass -p \'Pw-sshpass\' ssh ana@srv"\n'
                        'executa_error "mysql -uroot -pMysql-777 -e x" "denied"\nsessio "ana" "Sesion-1234"\nexecuta "curl -u ana:$PASSWORD_BD http://x"')
        found = run.secrets()
        for secret in ("Qw3rty-9", "Pw-sshpass", "Mysql-777", "Sesion-1234", "bd-clave-1"):
            self.assertIn(secret, found)
        self.assertEqual(len(found), len(set(found)))

    def test_las_contrasenas_de_omple_tecleja_openssl_y_passwd(self):
        run = self.run_('dins "Usuario nuevo" omple "Contraseña" "Practica2027!"\nomple "Confirmar contraseña" "Practica2027!"\n'
                        'omple "Nombre" "maria"\nclic_prop "Contrasenya"\ntecleja "Clau-de-prova9"\n'
                        'executa "openssl passwd -6 -salt x \'Contrasenya_Prova1\'"\n'
                        'executa "echo -e \'Pw-nova-123\\nPw-nova-123\' | sudo passwd alumne"')
        run.i = 0
        found = run.secrets()
        for secret in ("Practica2027!", "Clau-de-prova9", "Contrasenya_Prova1", "Pw-nova-123"):
            self.assertIn(secret, found)
        self.assertNotIn("maria", found)      # un campo que no es de contraseña no se tacha
        lines = [run.safe_line(st) for st in run.steps]
        self.assertFalse([x for x in lines if "Practica2027" in x or "Clau-de-prova9" in x], lines)
        self.assertIn("maria", lines[2])
        ctx = run.story(len(run.steps) - 1) + "\n".join(lines)
        self.assertNotIn("Practica2027", ctx)

    def test_lo_ya_contestado_sigue_contando(self):
        run = self.run_('executa "ls"')
        run._answered = {"Qw9pass27", "s"}
        self.assertEqual(run.secrets(), ["bd-clave-1", "Qw9pass27"])

    def test_lo_que_se_tacha_incluye_el_nombre_del_alumno(self):
        run = self.run_('escriu "Zeta-77-clave"')
        self.assertEqual(run.hidden(), ["bd-clave-1", "Zeta-77-clave", "Marcos", "Pellicer", "Pellicer"])
        text = ai.judge_text([{"n": 1, "kind": "orden", "what": "ls", "screen": "Pellicer@srv Zeta-77-clave Marcos"}], run.hidden())
        for secret in ("Zeta-77-clave", "Marcos", "Pellicer"):
            self.assertNotIn(secret, text)

    def test_la_ia_de_verdad_no_recibe_nada_de_esto(self):
        run = self.run_('escriu "Zeta-77-clave"')
        run.i = 0
        seen = []
        run.vars["USUARI"] = "marcos"
        fake = FakeAI(["1 OK"])
        old, run.sleep = engine.Verifier, (lambda secs: time.sleep(0.01))
        run.by_ai, run.doc, run.ctx_all, run.ctx_part, run.cards = False, {"practica": "T", "titol": "Práctica de Marcos"}, "", "", {}
        try:
            with fake_services({"name": "Mía", "url": fake.url, "model": "m"}):
                run.verifier = v = engine.Verifier(run)
                v.add(0, "orden", "echo Zeta-77-clave", screen="Zeta-77-clave\nMarcos Pellicer", ctx="Práctica de Marcos")
                v.flush(5)
                v.close()
        finally:
            fake.close()
        body = json.dumps(fake.seen[0]["body"], ensure_ascii=False)
        for secret in ("Zeta-77-clave", "Marcos", "Pellicer"):
            self.assertNotIn(secret, body)
        self.assertEqual(old, engine.Verifier)
        self.assertEqual(seen, [])


class Inmediata(Base):
    """La comprobación inmediata de una acción de ventana (`check_action`): un «no» seguro avisa y, con «ia», se arregla."""

    def setUp(self):
        self.checks = []
        self.old = ai.check

        def check(question, yes, no, text="", image=None, hide=(), brief=""):
            self.checks.append({"q": question, "image": image, "text": text, "brief": brief})
            return self.answer
        ai.check = check
        self.addCleanup(lambda: setattr(ai, "check", self.old))
        self.old_ocr = ocr.read
        ocr.read = lambda png, zone=None, scale=None: [box("Bloc de notas", 10, 10)]
        self.addCleanup(lambda: setattr(ocr, "read", self.old_ocr))
        self.answer = ("si", 0.9, "Gemini")

    def run_(self, code, onfail="auto"):
        run, v = self.revisor(judge_all(), onfail=onfail, line=code)
        run.i, run.settle = 0, lambda secs: b"png"
        helped = []
        run.ai_help = lambda i, error, tried: helped.append((i, error, tried)) or True
        return run, v, helped

    def test_un_no_seguro_avisa_y_en_modo_ia_da_una_oportunidad(self):
        self.answer = ("no", 0.9, "Gemini")
        run, v, helped = self.run_('obre "notepad"', "ia")
        run.review_action("obre", ["notepad", "", ""])
        self.assertEqual(len(self.checks), 1)
        self.assertIn("Abrir el programa «notepad»", self.checks[0]["q"])
        self.assertTrue(self.checks[0]["brief"].startswith("PRÁCTICA: Prova"), self.checks[0]["brief"][:60])      # con la ficha
        self.assertIn("no ha salido", run.notes[-1]["msg"])
        self.assertEqual(len(helped), 1)
        self.assertIn("acción ya hecha", helped[0][2][0])         # a la IA se le dice que NO se repite
        run.review_action("obre", ["notepad", "", ""])            # una sola vez por paso
        self.assertEqual(len(helped), 1)

    def test_sin_modo_ia_solo_avisa_y_un_no_dudoso_no_es_nada(self):
        self.answer = ("no", 0.9, "Gemini")
        run, v, helped = self.run_('clic_text "Aceptar"', "auto")
        run.review_action("clic_text", ["Aceptar", "", ""])
        self.assertEqual((len(run.notes), helped), (1, []))
        self.answer = ("no", 0.6, "Gemini")
        run, v, helped = self.run_('clic_text "Aceptar"', "ia")
        run.review_action("clic_text", ["Aceptar", "", ""])
        self.assertEqual((run.notes, helped), ([], []))

    def test_abrir_una_terminal_no_lo_juzga_la_ia_por_lo_que_ya_habia_en_pantalla(self):
        """(REV-T) En la consola de texto seguían a la vista errores de una orden de ANTES de la práctica y la IA dio por
        fallado «Abrir una terminal». Ese paso ya lo comprueba el programa (indicador libre): ni revisor ni pregunta."""
        self.answer = ("no", 0.95, "Gemini")
        run, v, helped = self.run_('terminal', "ia")
        added = []
        v.add = lambda *a, **k: added.append(a)
        run.review_action("terminal", [""])
        self.assertEqual((self.checks, added, helped, run.notes), ([], [], [], []))
        run.review_action("clic_text", ["Aceptar", "", ""])      # las demás acciones, como siempre
        self.assertEqual((len(self.checks), len(added)), (1, 1))

    def test_no_se_pregunta_si_ya_hay_algo_que_lo_comprueba_o_lo_hizo_la_ia(self):
        for code in ('obre "notepad"\nha_de_sortir "Bloc"', 'clic_text "Aceptar"\nespera_text "Guardar" 5', 'obre "notepad" "Bloc de notas"'):
            run, v, helped = self.run_(code, "ia")
            run.review_action(run.steps[0]["fn"], run.steps[0]["a"])
        self.assertEqual(self.checks, [])
        run, v, helped = self.run_('clic_text "Aceptar"', "ia")
        run.by_ai = True
        run.review_action("clic_text", ["Aceptar", "", ""])
        self.assertEqual(self.checks, [])

    def test_si_la_ia_no_contesta_se_dice_una_vez(self):
        self.answer = ("duda", 0.0, f"Gemini: {ai.SLOW}")
        run, v, helped = self.run_('clic_text "Aceptar"\nclic_text "Guardar"', "ia")
        run.review_action("clic_text", ["Aceptar", "", ""])
        run.i = 1
        run.review_action("clic_text", ["Guardar", "", ""])
        said = [e for e in run.log if "no contesta" in e["msg"]]
        self.assertEqual((len(self.checks), len(said), helped), (2, 1, []))
        self.assertEqual(said[0]["kind"], "warn")

    def test_en_este_ordenador_el_check_va_sin_imagen(self):
        run, v, helped = self.run_('clic_text "Aceptar"', "ia")
        run.cur, run.vms = "pc:R", {"pc:R": type("W", (), {"host": True, "os_kind": lambda s: "cisco"})()}
        run.review_action("clic_text", ["Aceptar", "", ""])
        self.assertEqual((len(self.checks), self.checks[0]["image"]), (1, None))
        run.cur = "vm"
        run.i = 0
        run._checked = None
        run.review_action("clic_text", ["Aceptar", "", ""])
        self.assertEqual(self.checks[1]["image"], b"png")


class SegundaPregunta(unittest.TestCase):
    """(revisión 3) `check_action` dice «no» por error, pero la pregunta del caso dudoso (rectificar) dice «sí» con
    confianza: ni aviso de que no ha salido ni consulta al consejero (su `atras` cerraría el diálogo bueno sin avisar)."""
    WIN, DLG = (50, 50, 950, 750), (250, 200, 750, 500)
    TOP = [box("Configuración", 60, 60, 120), box("Sistema", 450, 60, 80)]
    SCREENS = {"inicio": TOP + [box("Cambiar configuración", 300, 300, 160)],
               "dlg": TOP + [box("Propiedades del sistema", 300, 215, 250), box("Nombre de equipo:", 300, 300, 160),
                             box("Aceptar", 450, 450, 90), box("Cancelar", 560, 450, 90)]}
    MOVES = {("inicio", "clic Cambiar configuración"): "dlg", ("dlg", "tecla escape"): "inicio", ("dlg", "clic Cancelar"): "inicio"}
    FRONTS = {"inicio": {"box": WIN}, "dlg": {"box": DLG, "title": "Propiedades del sistema"}}

    class Verifier:      # el revisor por tandas, encendido y sin opinión propia
        off, marks, fails = False, {}, []
        add = flush = close = lambda self, *a, **k: None  # noqa: E731
        news = lambda self: []  # noqa: E731
        summary = lambda self: ""  # noqa: E731

    def go(self, second):
        asked, advised = [], []

        def check(question, yes, no, text="", image=None, hide=(), brief=""):
            asked.append(question)
            return ("no", 0.9, "Mía") if len(asked) == 1 else second

        def advise(*a, **k):
            advised.append(a)
            return "atras", "", "Mía"
        assert testkit.inside(core.MEM), core.MEM
        for name in ("soluciones.json", "soluciones-fallos.json", "evitar.json"):
            (core.MEM / name).unlink(missing_ok=True)
        fake = FakeVM(self.SCREENS, self.MOVES, now="inicio", name="W", ostype="Windows10_64", os="windows")
        with mock.patch.object(ai, "ready", lambda: [{"name": "Mía"}]), mock.patch.object(ai, "resting", lambda *a, **k: ""), \
                mock.patch.object(ai, "check", check), mock.patch.object(ai, "advise", advise), fake_screen(self.SCREENS), \
                fake_fronts(self.FRONTS), \
                testkit.loop('clic_text "Cambiar configuración"\ntecleja "PC01"', {"W": fake}, ("alumne",), onfail="ia") as run:
            run.verifier = self.Verifier()
            run._main()
        return run, fake, asked, advised

    def test_si_la_segunda_dice_si_no_se_avisa_ni_se_consulta(self):
        run, fake, asked, advised = self.go(("si", 0.9, "Mía"))
        self.assertEqual((fake.did, fake.now, advised), (["clic Cambiar configuración", "escribe PC01"], "dlg", []))
        self.assertIn("¿La pantalla de ahora es la que tenía que salir", asked[1])      # (la que dijo «sí»)
        self.assertFalse([e["msg"] for e in run.log if "no ha salido" in e["msg"]])
        self.assertEqual(run.failed, [])

    def test_si_la_segunda_duda_sigue_el_aviso_y_la_consulta(self):
        run, fake, asked, advised = self.go(("si", 0.6, "Mía"))      # un «sí» flojo no quita la duda: como hasta ahora
        self.assertEqual(len(advised), 1)
        self.assertIn("¿La pantalla de ahora es la que tenía que salir", asked[1])      # (la segunda pregunta sí se hizo)
        self.assertTrue([e["msg"] for e in run.log if "no ha salido" in e["msg"]])


class LoEsperaElCodigo(unittest.TestCase):
    """(revisión 4, R4-CHECK-F2) `check_action` dice «no» por error, pero rectificar ve que lo abierto lo esperan los pasos
    siguientes (F2): ni aviso ni consulta. Antes el consejero contestaba `atras` y cerraba la confirmación que el autor
    iba a aceptar con el paso siguiente."""
    WIN, DLG = (50, 50, 950, 750), (300, 250, 700, 480)
    TOP = [box("Configuración", 60, 60, 120), box("Red", 450, 60, 60)]
    BASE = TOP + [box("Aplicar", 800, 700, 80), box("Dirección", 200, 300, 100)]
    SCREENS = {"inicio": BASE,
               "dlg": BASE + [box("Confirmar cambios", 330, 265, 200), box("¿Guardar la configuración?", 330, 330, 240),
                              box("Sí", 420, 440, 30), box("No", 560, 440, 30)],
               "hecho": TOP + [box("Guardado", 200, 400, 100), box("Dirección", 200, 300, 100)]}
    MOVES = {("inicio", "clic Aplicar"): "dlg", ("dlg", "tecla escape"): "inicio", ("dlg", "clic No"): "inicio",
             ("dlg", "clic Sí"): "hecho"}
    FRONTS = {"inicio": {"box": WIN, "title": "Red"}, "dlg": {"box": DLG, "title": "Confirmar cambios"},
              "hecho": {"box": WIN, "title": "Red"}}

    def test_lo_que_esperan_los_pasos_siguientes_no_lo_cierra_el_consejero(self):
        advised = []

        def advise(*a, **k):
            advised.append(a)
            return "atras", "", "Mía"
        assert testkit.inside(core.MEM), core.MEM
        for name in ("soluciones.json", "soluciones-fallos.json", "evitar.json"):
            (core.MEM / name).unlink(missing_ok=True)
        fake = FakeVM(self.SCREENS, self.MOVES, now="inicio", name="W", ostype="Ubuntu_64", os="linux")
        code = 'clic_text "Aplicar"\nsi_veu "Confirmar cambios" clic_text "Sí"\nespera_text "Guardado"'
        with mock.patch.object(ai, "ready", lambda: [{"name": "Mía"}]), mock.patch.object(ai, "resting", lambda *a, **k: ""), \
                mock.patch.object(ai, "check", lambda *a, **k: ("no", 0.9, "Mía")), mock.patch.object(ai, "advise", advise), \
                fake_screen(self.SCREENS), fake_fronts(self.FRONTS), \
                testkit.loop(code, {"W": fake}, ("alumne",), onfail="ia") as run:
            run.verifier = SegundaPregunta.Verifier()
            run._main()
        self.assertEqual((fake.did[:2], fake.now, advised, run.failed), (["clic Aplicar", "clic Sí"], "hecho", [], []))
        self.assertTrue([e["msg"] for e in run.log if "lo esperan los pasos siguientes" in e["msg"]])
        self.assertFalse([e["msg"] for e in run.log if "no ha salido" in e["msg"]])


class EngineHook(unittest.TestCase):
    def test_un_paso_que_la_ia_dio_por_hecho_no_se_repite(self):
        run, vmx = fake_run('executa "ls"', {"a": []}, {})
        run._dead = run._ended = None
        run.skip = {0}
        run.step(run.steps[0])
        self.assertEqual((run.skip, vmx.did), (set(), []))
        self.assertTrue(core and fake_screen)


class EsperarSuVeredicto(Base):
    """(integridad, tarea 3) La revisora da el veredicto de UNA orden a quien lo espera (`Verifier.wait_for`), con tope."""

    def test_el_veredicto_de_esa_orden(self):
        run, v = self.revisor(judge_all(verdict=("FALLO", "orden no encontrada")))
        it = v.add(3, "orden", "mkdri /tmp/b", screen="mkdri: orden no encontrada")
        start = time.time()
        self.assertEqual(v.wait_for(it, 12), ("FALLO", "orden no encontrada"))
        self.assertLess(time.time() - start, 5)      # (no espera la tanda: la pide ya)
        run2, v2 = self.revisor(judge_all(verdict=("FALLO", "x")))
        it = v2.add(4, "orden", "ls /no", screen="ls: no existe", must_ok=True)
        self.assertEqual(v2.wait_for(it, 12), ("OK", ""))      # (lo que buscaba el guion: un acierto)

    def test_si_no_llega_se_sigue(self):
        run, v = self.revisor(lambda items, hide=(), image=None, brief="": ({}, None, "no contesta"))
        it = v.add(3, "orden", "ls", screen="x")
        start = time.time()
        self.assertIsNone(v.wait_for(it, 1))
        self.assertLess(time.time() - start, 4)
        run, v = self.revisor(judge_all())
        v.rest_until = time.time() + 600      # (descansando más de lo que se puede esperar: ni se espera)
        it = v.add(3, "orden", "ls", screen="x")
        start = time.time()
        self.assertIsNone(v.wait_for(it, 12))
        self.assertLess(time.time() - start, 1)
        self.assertIsNone(v.wait_for(None, 12))

    def test_review_command_devuelve_lo_apuntado(self):
        run, v = self.revisor(judge_all())
        run.last_out = {"cmd": "ls", "text": "a", "back": True, "errors": [], "last": "$"}
        got = run.review_command("ls", None, None, "$ ", [])
        self.assertEqual((got["i"], got["what"]), (1, "ls"))
        run.verifier = None
        self.assertIsNone(run.review_command("ls", None, None, "$ ", []))


if __name__ == "__main__":
    unittest.main()
