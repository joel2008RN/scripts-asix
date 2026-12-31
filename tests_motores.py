"""Pruebas del motor de IA del Asistente (motores.py) contra un servicio de mentira en 127.0.0.1 (sin internet).

El código de red es el de verdad (http.client, SSE que llega a trozos, cortes, cancelar cerrando el enchufe): lo único
falso es el servidor del otro lado (testkit_asistente.FakeMotor).
"""
import testkit  # noqa: F401  (antes que nada: datos y claves a una carpeta temporal)
import testkit_asistente as tka

import importlib.util
import json
import os
import stat
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import ai
import motores

HOLA = [{"role": "user", "content": "hola"}]
GEMINI, NVIDIA = "clave-de-prueba-gemini-0001", "nvapi-" + "clave-de-prueba-0002"      # (troceada: tests_repo_publico)


def contador_a_cero():
    """El contador diario de ai.py es uno para todas las pruebas del día: se pone a cero."""
    ai._use.clear()
    ai._usage_file().unlink(missing_ok=True)


def poner_conf(**cambios_por_servicio):
    """Cambia campos de las entradas del archivo de claves de la prueba: poner_conf(Gemini={"max_dia": 100})."""
    data = json.loads(Path(ai.CONF).read_text(encoding="utf-8"))
    for e in data["servicios"]:
        e.update(cambios_por_servicio.get(e["name"], {}))
    Path(ai.CONF).write_text(json.dumps(data), encoding="utf-8")


# (ronda de arreglos, hallazgo X2: el aviso de NVIDIA ya no dice «sin cupo»; NVIDIA está saturado y se le vuelve a
# probar a los 15 minutos. Cambia el texto esperado en test_429_nvidia_pasa_a_gemini_con_un_aviso, test_429_del_dia_de_nvidia
# y test_simular_cupo)
SATURADO = "NVIDIA (Nemotron) está saturado ahora: vuelvo a probarlo en unos minutos. Sigo con Gemini."


class Avisos(list):
    def __call__(self, texto, clase, segundos):
        self.append((texto, clase, segundos))

    def de(self, clase):
        return [a for a in self if a[1] == clase]


class Base(unittest.TestCase):
    def setUp(self):
        contador_a_cero()
        motores._olvidar(disco=testkit.inside(motores._datos()))
        self._env = os.environ.pop("SCRIPTS_ASIX_SIMULAR_CUPO", None)

    def tearDown(self):
        if self._env is not None:
            os.environ["SCRIPTS_ASIX_SIMULAR_CUPO"] = self._env

    def motor(self, nvidia=None, gemini=None, claves=("gemini", "nvidia"), preferido="nvidia"):
        """Un servidor de mentira y un archivo de claves apuntando a él (se cierran solos al acabar la prueba)."""
        fake = tka.FakeMotor(nvidia=nvidia, gemini=gemini)
        self.addCleanup(fake.close)
        cm = tka.servicios_falsos(gemini=GEMINI if "gemini" in claves else None,
                                  nvidia=NVIDIA if "nvidia" in claves else None, preferido=preferido, fake=fake)
        cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        return fake


class SinClaves(Base):
    def test_sin_claves(self):
        with tka.servicios_falsos():
            with self.assertRaises(motores.SinMotor) as cm:
                motores.conversar(HOLA, "charla")
            self.assertTrue(cm.exception.sin_claves)
            self.assertEqual(cm.exception.motivo, "sin_claves")
            # (cambiada con la IA integrada, contrato §4: el texto ofrece las dos salidas)
            self.assertEqual(cm.exception.texto,
                             "No tienes ningún motor de IA: instala la IA integrada o pon una clave gratuita en Ajustes.")
            e = motores.estado()
            self.assertFalse(e["hay_motor"])
            self.assertEqual(e["servicios"]["nvidia"]["por_que"], "Sin clave.")

    def test_con_clave_pero_apagado(self):
        self.motor(gemini=["no debería llamarse"], claves=("gemini",))
        motores.usar("gemini", False)
        with self.assertRaises(motores.SinMotor) as cm:
            motores.conversar(HOLA, "charla")
        self.assertFalse(cm.exception.sin_claves)
        self.assertIn("apagado", cm.exception.texto)

    def test_papel_y_mensajes(self):
        with self.assertRaises(ValueError):
            motores.conversar(HOLA, "cantar")
        with self.assertRaises(ValueError):
            motores.conversar([], "charla")
        with self.assertRaises(ValueError):
            motores.conversar([{"role": "assistant", "content": "x"}], "charla")


class Peticiones(Base):
    def test_solo_gemini(self):
        fake = self.motor(gemini=["Hola, soy Gemini"], claves=("gemini",))
        trozos = []
        r = motores.conversar([{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"},
                               {"role": "user", "content": "c"}], "charla", "Eres el Asistente", al_trozo=trozos.append)
        self.assertEqual((r.texto, r.servicio, r.modelo), ("Hola, soy Gemini", "gemini", "gemini-3.8-flash"))
        self.assertEqual(r.etiqueta, "Gemini · gemini-3.8-flash")
        self.assertEqual(trozos, tka._trocear("Hola, soy Gemini"))
        self.assertEqual("".join(trozos), r.texto)
        self.assertTrue(r.rapido)
        self.assertFalse(r.cortada)
        self.assertEqual(r.consultas, 1)
        p = fake.seen[0]
        self.assertEqual(p["ruta"], "/v1beta/models/gemini-3.8-flash:streamGenerateContent?alt=sse")
        self.assertEqual(p["cabeceras"].get("x-goog-api-key"), GEMINI)
        self.assertNotIn("Authorization", p["cabeceras"])
        c = p["cuerpo"]
        self.assertEqual(c["systemInstruction"], {"parts": [{"text": "Eres el Asistente"}]})
        self.assertEqual([m["role"] for m in c["contents"]], ["user", "model", "user"])
        self.assertEqual(c["contents"][2]["parts"], [{"text": "c"}])
        g = c["generationConfig"]
        self.assertEqual(g["maxOutputTokens"], 3000 + 2000)
        self.assertEqual(g["temperature"], 0.7)
        self.assertEqual(g["thinkingConfig"], {"thinkingLevel": "LOW"})
        self.assertNotIn("responseMimeType", g)

    def test_gemini_json_y_escritor(self):
        fake = self.motor(gemini=["{}", "PRACTICA=..."], claves=("gemini",))
        motores.conversar(HOLA, "agente", json=True)
        motores.conversar(HOLA, "escritor")
        g1, g2 = fake.seen[0]["cuerpo"]["generationConfig"], fake.seen[1]["cuerpo"]["generationConfig"]
        self.assertEqual(g1["responseMimeType"], "application/json")
        self.assertIn("gemini-helium", fake.seen[0]["ruta"])
        self.assertEqual(g2["thinkingConfig"], {"thinkingLevel": "MEDIUM"})
        self.assertEqual(g2["maxOutputTokens"], 12000 + 2000)
        self.assertNotIn("responseMimeType", g2)

    def test_solo_nvidia(self):
        fake = self.motor(nvidia=[{"trozos": ["Ho", "la ", "NVIDIA"], "pensamiento": "esto no se enseña",
                                   "uso": {"entrada": 900, "salida": 120}}], claves=("nvidia",))
        trozos = []
        r = motores.conversar(HOLA, "agente", "Sistema", al_trozo=trozos.append)
        self.assertEqual(trozos, ["Ho", "la ", "NVIDIA"])
        self.assertEqual(r.texto, "Hola NVIDIA")
        self.assertEqual(r.modelo, "nvidia/nemotron-3.5-super-vl-120b-a12b")
        self.assertEqual(r.etiqueta, "NVIDIA · nemotron-3.5-super-vl-120b-a12b")
        self.assertFalse(r.rapido)
        self.assertEqual(r.tokens, {"entrada": 900, "salida": 120})
        p = fake.seen[0]
        self.assertEqual(p["ruta"], "/v1/chat/completions")
        self.assertEqual(p["cabeceras"].get("Authorization"), "Bearer " + NVIDIA)
        c = p["cuerpo"]
        self.assertEqual(c["messages"], [{"role": "system", "content": "Sistema"}, {"role": "user", "content": "hola"}])
        self.assertEqual((c["model"], c["max_tokens"], c["temperature"], c["top_p"]),
                         ("nvidia/nemotron-3.5-super-vl-120b-a12b", 1500, 0.3, 0.95))
        self.assertIs(c["stream"], True)
        self.assertEqual(c["stream_options"], {"include_usage": True})
        self.assertEqual(c["chat_template_kwargs"], {"enable_thinking": False})

    def test_charla_nvidia_usa_el_rapido(self):
        fake = self.motor(nvidia=["hola"], claves=("nvidia",))
        r = motores.conversar(HOLA, "charla")
        self.assertEqual(fake.seen[0]["cuerpo"]["model"], "nvidia/nemotron-3.5-lightning-30b-a3b")
        self.assertTrue(r.rapido)

    def test_sin_sse_un_solo_trozo(self):
        self.motor(nvidia=[{"sin_sse": True, "texto": "todo de golpe"}], gemini=[{"sin_sse": True, "texto": "también"}])
        trozos = []
        self.assertEqual(motores.conversar(HOLA, "charla", al_trozo=trozos.append).texto, "todo de golpe")
        self.assertEqual(trozos, ["todo de golpe"])
        self.assertEqual(motores.conversar(HOLA, "charla", solo="gemini").texto, "también")

    def test_piensa_en_voz_alta(self):
        self.motor(nvidia=[{"trozos": ["<thi", "nk>razono un rato</th", "ink>\nHola", " otra vez"]}], claves=("nvidia",))
        trozos = []
        r = motores.conversar(HOLA, "charla", al_trozo=trozos.append)
        self.assertEqual(r.texto, "Hola otra vez")
        self.assertEqual("".join(trozos), "Hola otra vez")

    def test_preferido_primero_y_solo(self):
        fake = self.motor(nvidia=["n"], gemini=["g", "g2"], preferido="gemini")
        self.assertEqual(motores.conversar(HOLA, "charla").servicio, "gemini")
        self.assertEqual(motores.conversar(HOLA, "charla", solo="nvidia").servicio, "nvidia")
        motores.poner_preferido("nvidia")
        self.assertEqual(motores.candidatos("charla")[0]["servicio"], "nvidia")
        self.assertEqual(len(fake.seen), 2)

    def test_candidatos(self):
        self.motor()
        c = motores.candidatos("agente")
        self.assertEqual(c[0], {"servicio": "nvidia", "modelo": "nvidia/nemotron-3.5-super-vl-120b-a12b", "rapido": False})
        self.assertEqual(c[1], {"servicio": "nvidia", "modelo": "nvidia/nemotron-3.5-lightning-30b-a3b", "rapido": True})
        # (cambiada en la ronda de arreglos, hallazgo R1: al final van los de último recurso, los rápidos que no estaban)
        self.assertEqual([x["modelo"] for x in c if x["servicio"] == "gemini"],
                         ["gemini-helium", "gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.6-flash",
                          "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-2.5-flash-lite"])
        self.assertEqual([(x["servicio"], x["modelo"], x["rapido"]) for x in c[6:]],
                         [("nvidia", "nvidia/nemotron-3.5-bolt-e4b", True), ("gemini", "gemini-3.5-flash-lite", True),
                          ("gemini", "gemini-3.1-flash-lite", True), ("gemini", "gemini-2.5-flash-lite", True)])
        poner_conf(NVIDIA={"modelo_rapido": "nvidia/mi-rapido"}, Gemini={"modelo_listo": "gemini-propio"})
        self.assertEqual(motores.candidatos("charla")[0]["modelo"], "nvidia/mi-rapido")
        self.assertIn("gemini-propio", [x["modelo"] for x in motores.candidatos("escritor")])
        vistas = motores.candidatos("charla", imagen=True)
        # lightning y bolt no ven: primero los Gemini y, como último recurso (hallazgo MOT-7), el grande de NVIDIA
        self.assertTrue(vistas and all(x["servicio"] == "gemini" for x in vistas[:-1]))
        self.assertEqual(vistas[-1], {"servicio": "nvidia", "modelo": "nvidia/nemotron-3.5-super-vl-120b-a12b", "rapido": False})
        self.assertIn("nvidia/nemotron-3.5-super-vl-120b-a12b", [x["modelo"] for x in motores.candidatos("agente", True)])
        with self.assertRaises(ValueError):
            motores.candidatos("cantar")


class Cupos(Base):
    def test_429_nvidia_pasa_a_gemini_con_un_aviso(self):
        fake = self.motor(nvidia=[{"status": 429, "retry": 10}, {"status": 429, "retry": 10}], gemini=["de Gemini", "otra"])
        avisos = Avisos()
        r = motores.conversar(HOLA, "charla", al_aviso=avisos)
        self.assertEqual(r.servicio, "gemini")
        self.assertEqual(avisos, [(SATURADO, "cambio", 0)])
        self.assertEqual(r.consultas, 2)      # NVIDIA cuenta el cupo por clave: no se prueba otro modelo suyo
        motores.conversar(HOLA, "charla", al_aviso=avisos)      # NVIDIA sigue apartado: ni se le llama ni se repite el aviso
        self.assertEqual(len(avisos), 1)
        self.assertEqual(len(fake.de("nvidia")), 1)
        self.assertEqual(fake.quedan("gemini"), 0)

    def test_429_del_dia_de_nvidia(self):
        # (cambiada en la ronda de arreglos, hallazgo X2: NVIDIA no tiene cupo «del día» que se renueve a las 09:00; su
        # 429 es que está saturado y se le vuelve a probar a los 15 minutos, y así se dice)
        self.motor(nvidia=[{"status": 429, "dia": True}, {"status": 429, "dia": True}], gemini=["hola"])
        avisos = Avisos()
        motores.conversar(HOLA, "charla", al_aviso=avisos)
        self.assertEqual(avisos.de("cambio")[0][0], SATURADO)
        cupos = json.loads((motores._datos() / "asistente" / "cupos.json").read_text(encoding="utf-8"))
        hasta = [v["hasta"] for v in cupos.values()]
        self.assertTrue(all(v["motivo"] == "minuto" for v in cupos.values()))
        for v in cupos.values():
            self.assertEqual(v["por_que"], "NVIDIA (Nemotron): está saturado ahora (vuelvo a probar en unos minutos)")
        self.assertEqual(motores.estado()["servicios"]["nvidia"]["por_que"], "Saturado ahora: vuelvo a probar en unos minutos.")
        from datetime import datetime
        for h in hasta:      # NVIDIA: 15 minutos
            self.assertAlmostEqual(datetime.fromisoformat(h).timestamp() - time.time(), 900, delta=5)

    def test_429_del_minuto_espera_y_sigue(self):
        fake = self.motor(gemini=[{"status": 429, "retry": 1}] * 4 + ["por fin"], claves=("gemini",))
        avisos = Avisos()
        with mock.patch.object(motores, "MIN_MINUTO", 0):
            t0 = time.time()
            r = motores.conversar(HOLA, "agente", al_aviso=avisos)
        self.assertEqual(r.texto, "por fin")
        self.assertEqual(len(avisos.de("espera")), 1)
        texto, _, segundos = avisos.de("espera")[0]
        self.assertEqual(texto, f"Espero {segundos} s: el motor gratuito pide una pausa.")
        self.assertLess(time.time() - t0, 5)
        self.assertEqual(len(fake.seen), 5)      # la espera no gasta consultas
        self.assertEqual(r.consultas, 5)

    def test_429_del_minuto_espera_que_se_puede_cancelar(self):
        fake = self.motor(gemini=[{"status": 429, "retry": 40}] * 4, claves=("gemini",))
        avisos, parar = Avisos(), threading.Event()
        threading.Timer(0.4, parar.set).start()
        t0 = time.time()
        with self.assertRaises(motores.Cancelado):
            motores.conversar(HOLA, "agente", al_aviso=avisos, cancelar=parar)
        self.assertLess(time.time() - t0, 1.9)
        self.assertEqual(len(avisos.de("espera")), 1)
        self.assertIn(avisos.de("espera")[0][2], (39, 40))
        self.assertEqual(avisos.de("espera")[0][0], f"Espero {avisos.de('espera')[0][2]} s: el motor gratuito pide una pausa.")
        self.assertEqual(len(fake.seen), 4)

    def test_429_del_minuto_que_tarda_mucho_no_espera(self):
        self.motor(gemini=[{"status": 429, "retry": 200}] * 4, claves=("gemini",))
        avisos = Avisos()
        with self.assertRaises(motores.SinMotor) as cm:
            motores.conversar(HOLA, "agente", al_aviso=avisos)
        self.assertEqual(avisos.de("espera"), [])
        self.assertIn("Gemini: cupo gratuito agotado por ahora", cm.exception.texto)

    def test_429_del_dia_sobrevive_a_recargar(self):
        fake = self.motor(gemini=[{"status": 429, "dia": True}, "con el siguiente", "otra vez"], claves=("gemini",))
        r = motores.conversar(HOLA, "charla")
        self.assertEqual(r.modelo, "gemini-3.6-flash")
        # una copia nueva del módulo (como al reiniciar la app), sin tocar el `motores` que usan las demás pruebas
        spec = importlib.util.spec_from_file_location("motores_recargado", motores.__file__)
        nuevo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(nuevo)
        nuevo.PERMITIR_HTTP_LOCAL = True
        self.assertEqual(nuevo.conversar(HOLA, "charla").modelo, "gemini-3.6-flash")
        self.assertNotIn("gemini-3.8-flash", fake.seen[-1]["ruta"])
        cupos = json.loads((motores._datos() / "asistente" / "cupos.json").read_text(encoding="utf-8"))
        (k, v), = cupos.items()
        self.assertTrue(k.endswith("|gemini-3.8-flash"))
        self.assertEqual(v["motivo"], "dia")
        from datetime import datetime
        self.assertAlmostEqual(datetime.fromisoformat(v["hasta"]).timestamp(), ai._next_reset(time.time()), delta=3)

    def test_404_aparta_el_modelo_sin_aviso(self):
        fake = self.motor(gemini=[{"status": 404}, "el segundo", "otra"], claves=("gemini",))
        avisos = Avisos()
        self.assertEqual(motores.conversar(HOLA, "charla", al_aviso=avisos).modelo, "gemini-3.6-flash")
        self.assertEqual(avisos, [])
        motores.conversar(HOLA, "charla")
        self.assertIn("gemini-3.6-flash", fake.seen[-1]["ruta"])
        cupos = json.loads((motores._datos() / "asistente" / "cupos.json").read_text(encoding="utf-8"))
        self.assertEqual([v["motivo"] for v in cupos.values()], ["404"])

    def test_401_deja_fuera_el_servicio_hasta_cambiar_la_clave(self):
        cuerpo = {"error": {"code": 401, "message": "invalid key " + NVIDIA}}      # aunque el servicio repita la clave…
        fake = self.motor(nvidia=[{"status": 401, "cuerpo": cuerpo}, "ya vale"], gemini=["de Gemini", "otra"])
        avisos = Avisos()
        r = motores.conversar(HOLA, "charla", al_aviso=avisos)
        self.assertEqual(r.servicio, "gemini")
        self.assertEqual(avisos, [("La clave de NVIDIA (Nemotron) no vale. Sigo con Gemini. Revísala en Ajustes.", "cambio", 0)])
        self.assertEqual(len(fake.de("nvidia")), 1)      # con la clave mala no se prueba otro modelo del mismo servicio
        e = motores.estado()
        self.assertEqual(e["servicios"]["nvidia"]["por_que"], "La clave no vale.")
        self.assertEqual(e["en_uso"], "gemini")
        motores.conversar(HOLA, "charla")
        self.assertEqual(len(fake.de("nvidia")), 1)
        for f in (motores._datos() / "asistente").rglob("*"):      # …no queda escrita en ningún sitio (ni en subcarpetas)
            if f.is_file():
                self.assertNotIn(NVIDIA, f.read_text(encoding="utf-8", errors="replace"), f.name)
        motores.guardar_clave("nvidia", "nvapi-" + "otra-clave-de-prueba-9999")
        self.assertTrue(motores.estado()["servicios"]["nvidia"]["listo"])
        self.assertEqual(motores.conversar(HOLA, "charla").servicio, "nvidia")

    def test_todos_fallan_dice_por_que(self):
        cuerpo = {"error": {"code": 403, "message": "Permission denied"}}
        self.motor(nvidia=[{"status": 403, "cuerpo": cuerpo}], gemini=[{"status": 500}] * 5)
        with self.assertRaises(motores.SinMotor) as cm:
            motores.conversar(HOLA, "charla")
        t = cm.exception.texto
        self.assertTrue(t.startswith("Ahora mismo no contesta ningún motor: "), t)
        self.assertTrue(t.endswith(". Prueba en un rato o revisa tus claves en Ajustes."), t)
        self.assertIn("NVIDIA (Nemotron): la clave no vale", t)
        self.assertIn("Gemini: error del servicio", t)
        self.assertNotIn("respuesta 500", t)
        self.assertEqual(cm.exception.motivo, "todos")

    def test_5xx_pasa_al_otro_y_lo_dice(self):
        self.motor(nvidia=[{"status": 500}, {"status": 503}], gemini=["hola"])
        avisos = Avisos()
        motores.conversar(HOLA, "charla", al_aviso=avisos)
        self.assertEqual(avisos.de("cambio")[0][0], "NVIDIA (Nemotron) no contesta. Sigo con Gemini.")

    def test_simular_cupo(self):
        fake = self.motor(nvidia=["no"], gemini=["sí"])
        os.environ["SCRIPTS_ASIX_SIMULAR_CUPO"] = "nvidia"
        try:
            avisos = Avisos()
            r = motores.conversar(HOLA, "charla", al_aviso=avisos)
            self.assertEqual(r.servicio, "gemini")
            # (cambiada en la ronda de arreglos, hallazgo X2: para NVIDIA, sin «hoy» ni «09:00»)
            self.assertEqual(avisos.de("cambio"), [(SATURADO, "cambio", 0)])
            self.assertEqual(fake.de("nvidia"), [])
            self.assertFalse(motores.estado()["servicios"]["nvidia"]["listo"])
            self.assertEqual(motores.estado()["servicios"]["nvidia"]["por_que"], "Saturado ahora: vuelvo a probar en unos minutos.")
            os.environ["SCRIPTS_ASIX_SIMULAR_CUPO"] = "gemini"
            self.assertEqual(motores.estado()["servicios"]["gemini"]["por_que"], "Sin cupo por hoy: se renueva a las 09:00.")
            self.assertFalse((motores._datos() / "asistente" / "cupos.json").exists())      # lo simulado no se guarda
        finally:
            os.environ.pop("SCRIPTS_ASIX_SIMULAR_CUPO", None)

    def test_ritmo_por_minuto(self):
        self.motor(gemini=["a", "b", "c"], claves=("gemini",))
        poner_conf(Gemini={"rpm": 2})
        esperas, avisos = [], Avisos()
        with mock.patch.object(motores, "_dormir", lambda s, c: esperas.append(s)):
            for _ in range(3):
                motores.conversar(HOLA, "charla", al_aviso=avisos)
        self.assertEqual(esperas[:2], [0.0, 0.0])
        self.assertGreater(esperas[2], 55)
        self.assertEqual(len(avisos.de("espera")), 1)


class Lectura(Base):
    def test_400_de_campo_opcional_se_repite_sin_el_y_se_recuerda(self):
        fake = self.motor(nvidia=[{"campo_malo": "stream_options"}, "ahora sí", "y otra"], claves=("nvidia",))
        r = motores.conversar(HOLA, "charla")
        self.assertEqual((r.texto, r.consultas), ("ahora sí", 2))
        self.assertIn("stream_options", fake.seen[0]["cuerpo"])
        self.assertNotIn("stream_options", fake.seen[1]["cuerpo"])
        self.assertTrue(fake.seen[1]["cuerpo"]["stream"])
        self.assertEqual(ai.usage()["por_modelo"]["nvidia/nemotron-3.5-lightning-30b-a3b"], 2)
        motores.conversar(HOLA, "charla")
        self.assertNotIn("stream_options", fake.seen[2]["cuerpo"])      # recordado por (dirección, modelo)

    def test_400_de_gemini_sin_thinking_ni_stream(self):
        fake = self.motor(gemini=[{"campo_malo": "thinkingConfig"}, {"campo_malo": "stream"}, "sin stream"],
                          claves=("gemini",))
        trozos = []
        r = motores.conversar(HOLA, "charla", "Sistema", al_trozo=trozos.append)
        self.assertEqual(r.texto, "sin stream")
        self.assertEqual(trozos, ["sin stream"])
        self.assertNotIn("thinkingConfig", fake.seen[1]["cuerpo"]["generationConfig"])
        self.assertEqual(fake.seen[2]["ruta"], "/v1beta/models/gemini-3.8-flash:generateContent")

    def test_400_sin_system_instruction(self):
        fake = self.motor(gemini=[{"campo_malo": "systemInstruction"}, "vale"], claves=("gemini",))
        motores.conversar(HOLA, "charla", "Eres el Asistente")
        c = fake.seen[1]["cuerpo"]
        self.assertNotIn("systemInstruction", c)
        self.assertTrue(c["contents"][0]["parts"][0]["text"].startswith("INSTRUCCIONES:\nEres el Asistente"))

    def test_400_de_otra_cosa_no_se_repite(self):
        fake = self.motor(nvidia=[{"status": 400, "cuerpo": {"error": {"message": "algo raro"}}}, "el segundo"],
                          claves=("nvidia",))
        r = motores.conversar(HOLA, "charla")
        self.assertEqual(r.modelo, "nvidia/nemotron-3.5-bolt-e4b")
        self.assertEqual(len(fake.seen), 2)

    def test_corte_con_trozos_es_cortada(self):
        self.motor(nvidia=[{"trozos": ["uno ", "dos ", "tres"], "cortar_tras": 2}], claves=("nvidia",))
        trozos = []
        r = motores.conversar(HOLA, "charla", al_trozo=trozos.append)
        self.assertEqual((r.texto, r.cortada), ("uno dos ", True))
        self.assertEqual(trozos, ["uno ", "dos "])

    def test_corte_antes_de_nada_pasa_al_siguiente(self):
        self.motor(nvidia=[{"texto": "nada", "cortar_tras": 0}, "el segundo"], claves=("nvidia",))
        r = motores.conversar(HOLA, "charla")
        self.assertEqual((r.texto, r.cortada, r.modelo), ("el segundo", False, "nvidia/nemotron-3.5-bolt-e4b"))

    def test_fin_por_tamaño_es_cortada(self):
        self.motor(nvidia=[{"cortada": True, "texto": "a medias"}], gemini=[{"cortada": True, "texto": "igual"}])
        self.assertTrue(motores.conversar(HOLA, "charla").cortada)
        self.assertTrue(motores.conversar(HOLA, "charla", solo="gemini").cortada)

    def test_vacia_y_cortada_se_repite_con_el_doble(self):
        fake = self.motor(nvidia=[{"cortada": True, "texto": ""}, "ahora cabe"], claves=("nvidia",))
        r = motores.conversar(HOLA, "agente", max_tokens=500)
        self.assertEqual((r.texto, r.consultas), ("ahora cabe", 2))
        self.assertEqual([p["cuerpo"]["max_tokens"] for p in fake.seen], [500, 1000])
        self.assertEqual(fake.seen[0]["cuerpo"]["model"], fake.seen[1]["cuerpo"]["model"])

    def test_cancelar_antes_del_primer_byte(self):
        self.motor(nvidia=[{"espera": 5, "texto": "tarde"}], claves=("nvidia",))
        parar = threading.Event()
        threading.Timer(0.3, parar.set).start()
        t0 = time.time()
        with self.assertRaises(motores.Cancelado):
            motores.conversar(HOLA, "charla", cancelar=parar)
        self.assertLess(time.time() - t0, 1.5)

    def test_cancelar_a_mitad_de_respuesta(self):
        self.motor(nvidia=[{"trozos": ["a"] * 20, "pausa": 0.5}], claves=("nvidia",))
        parar, trozos = threading.Event(), []

        def al_trozo(t):
            trozos.append(t)
            if len(trozos) == 2:
                parar.set()
        t0 = time.time()
        with self.assertRaises(motores.Cancelado):
            motores.conversar(HOLA, "charla", cancelar=parar, al_trozo=al_trozo)
        self.assertLess(time.time() - t0, 2.0)
        self.assertLess(len(trozos), 5)
        # y la conexión se corta de verdad (el servicio cierra al acabar, «Connection: close»): el hilo que leía se va
        # enseguida en vez de quedarse leyendo los ~9 s que le quedan a la respuesta
        hasta = time.time() + 1.5
        while time.time() < hasta and any("_hablar" in h.name for h in threading.enumerate()):
            time.sleep(0.05)
        self.assertFalse([h.name for h in threading.enumerate() if "_hablar" in h.name])

    def test_primer_byte_tarde_pasa_al_siguiente(self):
        self.motor(nvidia=[{"espera": 3, "texto": "tarde"}, "a tiempo"], claves=("nvidia",))
        with mock.patch.dict(motores.PAPEL["charla"], {"primer_byte": 0.5}):
            t0 = time.time()
            r = motores.conversar(HOLA, "charla")
        self.assertEqual(r.texto, "a tiempo")
        self.assertLess(time.time() - t0, 2.5)
        cupos = json.loads((motores._datos() / "asistente" / "cupos.json").read_text(encoding="utf-8"))
        self.assertEqual([v["motivo"] for v in cupos.values()], ["red"])

    def test_nadie_escucha(self):
        self.motor(gemini=["hola"])
        poner_conf(NVIDIA={"url": "http://127.0.0.1:1/v1"})      # ese puerto no lo escucha nadie
        avisos = Avisos()
        r = motores.conversar(HOLA, "charla", al_aviso=avisos)
        self.assertEqual(r.servicio, "gemini")
        self.assertEqual(avisos.de("cambio")[0][0], "NVIDIA (Nemotron) no contesta. Sigo con Gemini.")

    def test_http_de_fuera_y_redirecciones_no(self):
        self.motor(nvidia=[{"status": 302}], gemini=["hola"])
        poner_conf(Gemini={"url": "http://ejemplo.invalid/v1beta/openai"})
        with self.assertRaises(motores.SinMotor) as cm:
            motores.conversar(HOLA, "charla")
        self.assertIn("https://", cm.exception.texto)
        self.assertIn("redirige", cm.exception.texto)

    def test_sin_permiso_tampoco_http_local(self):
        self.motor(nvidia=["hola"], claves=("nvidia",))
        with mock.patch.object(motores, "PERMITIR_HTTP_LOCAL", False):
            with self.assertRaises(motores.SinMotor):
                motores.conversar(HOLA, "charla")


class NoContesta(Base):
    """RONDA 2, E: un servicio que no da ni un trozo a tiempo en el primer intento, habiendo otro listo, cuesta poco y
    queda fuera unos minutos para TODA la app (cupos.json), con el mismo aviso de siempre."""

    def cupos(self):
        ruta = motores._datos() / "asistente" / "cupos.json"
        return json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}

    def tarde(self):
        fake = self.motor(nvidia=[{"espera": 3, "texto": "tarde"}, "ya contesta"], gemini=["de Gemini", "otra de Gemini"])
        p = mock.patch.dict(motores.PRIMER_BYTE_CORTO, {"charla": 0.4})
        p.start()
        self.addCleanup(p.stop)
        return fake

    def test_no_contesta_aparta_el_servicio_para_toda_la_app(self):
        fake = self.tarde()
        avisos = Avisos()
        t0 = time.time()
        r = motores.conversar(HOLA, "charla", al_aviso=avisos)
        self.assertEqual(r.servicio, "gemini")
        self.assertLess(time.time() - t0, 2.5)          # (medio segundo de espera, no los 45 del papel)
        self.assertEqual(avisos.de("cambio"), [("NVIDIA (Nemotron) no contesta. Sigo con Gemini.", "cambio", 0)])
        c = self.cupos()
        self.assertEqual([(k.endswith("|*"), v["motivo"]) for k, v in c.items()], [(True, "no_contesta")])
        hasta = datetime.fromisoformat(list(c.values())[0]["hasta"]).timestamp()
        self.assertAlmostEqual(hasta - time.time(), 300, delta=5)
        # (otra llamada, de otra tarea: ni lo intenta, y el aviso no se repite)
        avisos2 = Avisos()
        self.assertEqual(motores.conversar(HOLA, "charla", al_aviso=avisos2).servicio, "gemini")
        self.assertEqual(len(fake.de("nvidia")), 1)
        self.assertEqual(avisos2.de("cambio"), [])

    def test_el_lento_que_contesta_no_se_pierde_si_el_otro_falla(self):
        # (arreglo final) NVIDIA tarda más que el plazo corto pero menos que el normal; Gemini da error: no se queda la
        # llamada sin motor ni se aparta NVIDIA cinco minutos: se le vuelve a probar con su plazo normal y contesta
        fake = self.motor(nvidia=[{"espera": 1, "texto": "tarde pero bien"}, "ya contesta"],
                          gemini=[{"status": 500}] * 6)
        with mock.patch.dict(motores.PAPEL["charla"], {"primer_byte": 4}), \
                mock.patch.dict(motores.PRIMER_BYTE_CORTO, {"charla": 0.4}):
            r = motores.conversar(HOLA, "charla")
        self.assertEqual(r.servicio, "nvidia")
        self.assertEqual(len(fake.de("nvidia")), 2)
        self.assertNotIn("no_contesta", [v.get("motivo") for v in self.cupos().values()])
        self.assertTrue(motores.estado()["servicios"]["nvidia"]["listo"])

    def test_el_aviso_es_el_de_red_y_no_se_repite(self):
        # (si hoy ya se ha dicho «NVIDIA (Nemotron) no contesta. Sigo con Gemini.» por la red, no se dice otra vez)
        self.tarde()
        motores._avisados.add(("nvidia", "red", time.strftime("%Y-%m-%d")))
        avisos = Avisos()
        self.assertEqual(motores.conversar(HOLA, "charla", al_aviso=avisos).servicio, "gemini")
        self.assertEqual(avisos.de("cambio"), [])

    def test_corto_en_ajustes(self):
        self.tarde()
        motores.conversar(HOLA, "charla")
        e = motores.estado()["servicios"]["nvidia"]
        self.assertFalse(e["listo"])
        self.assertEqual(e["por_que"], "No contesta: lo vuelvo a probar en unos minutos.")

    def test_pasados_cinco_minutos_vuelve(self):
        fake = self.tarde()
        motores.conversar(HOLA, "charla")
        ruta = motores._datos() / "asistente" / "cupos.json"
        c = self.cupos()
        for v in c.values():          # (como si ya hubieran pasado los cinco minutos)
            v["hasta"] = datetime.fromtimestamp(time.time() - 1).isoformat(timespec="seconds")
        ruta.write_text(json.dumps(c), encoding="utf-8")
        r = motores.conversar(HOLA, "charla")
        self.assertEqual((r.servicio, r.texto), ("nvidia", "ya contesta"))
        self.assertEqual(len(fake.de("nvidia")), 2)

    def test_guardar_clave_lo_suelta(self):
        self.tarde()
        motores.conversar(HOLA, "charla")
        motores.guardar_clave("nvidia", "nvapi-" + "otra-clave-de-prueba-7777")
        self.assertEqual(self.cupos(), {})
        self.assertTrue(motores.estado()["servicios"]["nvidia"]["listo"])
        self.assertEqual(motores.conversar(HOLA, "charla").servicio, "nvidia")

    def plazos(self, claves):
        vistos = []
        real = motores._pedir

        def espia(url, cuerpo, cabeceras, clave, nativa, stream, primer_byte, *a, **k):
            vistos.append(primer_byte)
            return real(url, cuerpo, cabeceras, clave, nativa, stream, primer_byte, *a, **k)
        self.motor(nvidia=["{}"], gemini=["{}"], claves=claves)
        with mock.patch.object(motores, "_pedir", espia):
            motores.conversar(HOLA, "agente", json=True)
        return vistos

    def test_primer_intento_corto_si_hay_otro(self):
        self.assertEqual(self.plazos(("gemini", "nvidia")), [30])
        self.assertEqual(self.plazos(("nvidia",)), [60])          # (sin otro al que pasar, el plazo de siempre)

    def test_sin_otro_listo_es_un_fallo_de_red_de_siempre(self):
        # (con otro servicio, pero apagado: no hay a quién pasar; se aparta solo el modelo, por «red»)
        self.motor(nvidia=[{"espera": 3, "texto": "tarde"}, "a tiempo"], gemini=["no"])
        motores.usar("gemini", False)
        with mock.patch.dict(motores.PAPEL["charla"], {"primer_byte": 0.5}):
            r = motores.conversar(HOLA, "charla")
        self.assertEqual(r.texto, "a tiempo")
        self.assertEqual([v["motivo"] for v in self.cupos().values()], ["red"])

    def test_otro_en_reserva_no_cuenta_como_listo(self):
        # (remate de la ronda 2: si el otro servicio ya no puede gastar hoy en este papel —reserva—, no contestaría:
        # NVIDIA no se aparta para toda la app; es el fallo de red de siempre, solo de ese modelo)
        self.motor(nvidia=[{"espera": 3, "texto": "tarde"}, "a tiempo"], gemini=["no"])
        poner_conf(Gemini={"max_dia": 10})
        ai._use.clear()
        ai._usage_file().write_text(json.dumps({"dia": ai._today(), "por_modelo": {"otro": 9}, "total": 9}),
                                    encoding="utf-8")
        with mock.patch.dict(motores.PAPEL["charla"], {"primer_byte": 0.5}), \
                mock.patch.dict(motores.PRIMER_BYTE_CORTO, {"charla": 0.2}):
            r = motores.conversar(HOLA, "charla")
        self.assertEqual(r.texto, "a tiempo")
        self.assertEqual([v["motivo"] for v in self.cupos().values()], ["red"])


class Presupuesto(Base):
    def usado(self, n):
        ai._use.clear()
        ai._usage_file().write_text(json.dumps({"dia": ai._today(), "por_modelo": {"otro": n}, "total": n}), encoding="utf-8")

    def test_reparto_70_90_y_reserva(self):
        self.motor(nvidia=["charla", "agente", "agente"], claves=("nvidia",))
        poner_conf(NVIDIA={"max_dia": 100})
        self.usado(69)
        self.assertEqual(motores.conversar(HOLA, "charla").texto, "charla")      # 69 → 70 tras contar
        with self.assertRaises(motores.SinMotor) as cm:
            motores.conversar(HOLA, "resumen")
        self.assertEqual(cm.exception.motivo, "reserva")
        self.assertEqual(cm.exception.texto, "Hoy ya llevas 70 de 100 consultas a la IA. Guardo las que quedan para que el "
                                             "motor de prácticas pueda desatascarse. Mañana se renuevan (a las 09:00).")
        self.assertEqual(motores.conversar(HOLA, "agente").texto, "agente")      # el agente llega al 90 %
        self.usado(90)
        with self.assertRaises(motores.SinMotor) as cm:
            motores.conversar(HOLA, "escritor")
        self.assertEqual(cm.exception.motivo, "reserva")

    def test_miles_con_punto(self):
        self.motor(gemini=["x"], claves=("gemini",))
        self.usado(1050)
        with self.assertRaises(motores.SinMotor) as cm:
            motores.conversar(HOLA, "charla")
        self.assertTrue(cm.exception.texto.startswith("Hoy ya llevas 1.050 de 1.500 consultas a la IA."))

    def test_conteo_y_tokens(self):
        self.motor(nvidia=[{"uso": {"entrada": 900, "salida": 120}, "texto": "con tokens"}], claves=("nvidia",))
        r = motores.conversar(HOLA, "charla")
        self.assertEqual(r.tokens, {"entrada": 900, "salida": 120})
        self.assertEqual(ai.usage()["total"], 1)
        self.assertEqual(json.loads(ai._usage_file().read_text(encoding="utf-8"))["total"], 1)
        lineas = (motores._datos() / "asistente" / "tokens.jsonl").read_text(encoding="utf-8").splitlines()
        ultima = json.loads(lineas[-1])
        self.assertEqual({k: ultima[k] for k in ("servicio", "modelo", "papel", "entrada", "salida")},
                         {"servicio": "nvidia", "modelo": "nvidia/nemotron-3.5-lightning-30b-a3b", "papel": "charla",
                          "entrada": 900, "salida": 120})
        self.assertEqual(set(ultima), {"t", "servicio", "modelo", "papel", "entrada", "salida", "segundos"})
        self.assertNotIn("con tokens", "\n".join(lineas))

    def test_tokens_se_renombra_a_1_mb(self):
        self.motor(nvidia=["a"], claves=("nvidia",))
        ruta = motores._carpeta() / "tokens.jsonl"
        ruta.write_text("x" * (motores.TOKENS_MAX + 10), encoding="utf-8")
        motores.conversar(HOLA, "charla")
        self.assertTrue((ruta.parent / "tokens.1.jsonl").exists())
        self.assertLess(ruta.stat().st_size, 1000)
        ruta.unlink()
        (ruta.parent / "tokens.1.jsonl").unlink()


class Imagenes(Base):
    def test_imagen_por_la_capa_openai(self):
        fake = self.motor(gemini=["veo un escritorio"])
        png = tka.png_falso()
        trozos = []
        r = motores.conversar(HOLA, "charla", "Sistema", imagen=(png, "image/png"), al_trozo=trozos.append)
        self.assertEqual((r.texto, r.servicio), ("veo un escritorio", "gemini"))      # NVIDIA rápido no ve: Gemini
        self.assertEqual(trozos, ["veo un escritorio"])
        p = fake.seen[0]
        self.assertEqual(p["ruta"], "/v1beta/openai/chat/completions")
        self.assertEqual(p["cabeceras"].get("Authorization"), "Bearer " + GEMINI)
        self.assertNotIn("stream", p["cuerpo"])
        ultimo = p["cuerpo"]["messages"][-1]["content"]
        self.assertEqual(ultimo[0], {"type": "text", "text": "hola"})
        self.assertTrue(ultimo[1]["image_url"]["url"].startswith("data:image/png;base64,"))

    def test_imagen_con_nvidia_vl(self):
        fake = self.motor(nvidia=["veo"], claves=("nvidia",))
        r = motores.conversar(HOLA, "agente", imagen=(tka.png_falso(), "image/jpeg"))
        self.assertEqual(r.modelo, "nvidia/nemotron-3.5-super-vl-120b-a12b")
        self.assertEqual(fake.seen[0]["ruta"], "/v1/chat/completions")
        self.assertTrue(fake.seen[0]["cuerpo"]["messages"][-1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg"))

    def test_nadie_ve_imagenes(self):
        # (cambiada en la ronda de arreglos, hallazgo MOT-7: el NVIDIA de fábrica SÍ ve imágenes con su modelo grande;
        # aquí nadie ve de verdad: un NVIDIA cuyo modelo grande no es «-vl-»)
        self.motor(nvidia=["no"], claves=("nvidia",))
        poner_conf(NVIDIA={"model": "nvidia/nemotron-sin-vista"})
        with self.assertRaises(motores.SinMotor) as cm:
            motores.conversar(HOLA, "charla", imagen=(tka.png_falso(), "image/png"))
        self.assertEqual(cm.exception.motivo, "imagen")
        self.assertEqual(cm.exception.texto, "Ninguno de tus motores puede ver imágenes ahora mismo. "
                                             "Describe lo que sale o pega el texto.")

    def test_imagen_demasiado_grande(self):
        self.motor(gemini=["no"])
        with self.assertRaises(ValueError) as cm:
            motores.conversar(HOLA, "charla", imagen=(b"\0" * (4 * 1024 * 1024 + 1), "image/png"))
        self.assertEqual(str(cm.exception), "La imagen es demasiado grande (máx. 4 MB).")


class Claves(Base):
    def test_guardar_clave(self):
        with tka.servicios_falsos(gemini=GEMINI) as ruta:
            data = json.loads(ruta.read_text(encoding="utf-8"))
            data["_ayuda"] = "texto mío"
            data["servicios"].insert(0, {"name": "Ollama (en este ordenador)", "on": True, "url": "http://127.0.0.1:11434/v1",
                                         "key": "", "model": "mio"})
            data["servicios"] = [e for e in data["servicios"] if e["name"] != "NVIDIA"]      # sin la entrada de NVIDIA
            ruta.write_text(json.dumps(data), encoding="utf-8")
            clave = "nvapi-" + "b" * 30
            r = motores.guardar_clave("nvidia", "  " + clave + "\n")
            self.assertEqual(r, {"ok": True, "aviso": ""})
            self.assertNotIn(clave, json.dumps(r))
            self.assertEqual(stat.S_IMODE(os.stat(ruta).st_mode), 0o600)
            data = json.loads(ruta.read_text(encoding="utf-8"))
            self.assertEqual(data["_ayuda"], "texto mío")
            ollama, gemini, nvidia = data["servicios"]
            self.assertEqual(ollama["model"], "mio")
            self.assertEqual(gemini["key"], GEMINI)
            self.assertEqual((nvidia["key"], nvidia["on"], nvidia["url"]), (clave, True, "https://integrate.api.nvidia.com/v1"))
            self.assertEqual([p.name for p in ruta.parent.iterdir() if p.name.endswith(".tmp")], [])      # nada a medias
            e = motores.estado()
            self.assertEqual(e["servicios"]["nvidia"]["final"], "…bbbb")
            self.assertNotIn(clave, json.dumps(e))
            self.assertEqual(motores.guardar_clave("nvidia", "corta"),
                             {"ok": False, "aviso": "La clave tiene que tener entre 20 y 200 letras."})
            self.assertEqual(motores.guardar_clave("nvidia", "x" * 201)["ok"], False)
            self.assertEqual(motores.guardar_clave("nvidia", "clave-de-prueba-sin-prefijo"),
                             {"ok": True, "aviso": "Las claves de NVIDIA suelen empezar por nvapi-"})
            self.assertEqual(motores.guardar_clave("gemini", "clave-de-prueba-gemini-nueva"), {"ok": True, "aviso": ""})
            motores.usar("gemini", False)
            motores.poner_preferido("gemini")
            data = json.loads(ruta.read_text(encoding="utf-8"))
            self.assertEqual(data["preferido"], "gemini")
            self.assertFalse(data["servicios"][1]["on"])
            self.assertEqual(data["servicios"][1]["key"], "clave-de-prueba-gemini-nueva")
            motores.quitar_clave("nvidia")
            data = json.loads(ruta.read_text(encoding="utf-8"))
            self.assertEqual((data["servicios"][2]["key"], data["servicios"][2]["on"]), ("", False))
            for f in (motores.usar, motores.guardar_clave):
                with self.assertRaises(ValueError):
                    f("ollama", "x" * 30)
            with self.assertRaises(ValueError):
                motores.poner_preferido("ollama")

    def test_archivo_estropeado_no_se_pisa(self):
        with tka.servicios_falsos() as ruta:
            ruta.write_text("{esto no es json", encoding="utf-8")
            with self.assertRaises(ValueError):
                motores.guardar_clave("gemini", "clave-de-prueba-0000000000")
            self.assertEqual(ruta.read_text(encoding="utf-8"), "{esto no es json")

    def test_final_de_clave(self):
        self.assertEqual(motores.final_de_clave("nvapi-abcdefa1b2"), "…a1b2")
        self.assertEqual(motores.final_de_clave(""), "")

    def test_probar(self):
        self.motor(gemini=["listo"], nvidia=[{"status": 401}])
        r = motores.probar("gemini")
        self.assertEqual((r["ok"], r["modelo"], r["por_que"]), (True, "gemini-3.8-flash", ""))
        self.assertIsInstance(r["segundos"], float)
        r = motores.probar("nvidia")
        self.assertEqual({k: r[k] for k in ("ok", "modelo", "por_que")}, {"ok": False, "modelo": "", "por_que": "La clave no vale."})
        with self.assertRaises(ValueError):
            motores.probar("ollama")

    def test_probar_sin_clave_y_apagado(self):
        fake = self.motor(gemini=["listo"], claves=("gemini",))
        self.assertEqual(motores.probar("nvidia")["por_que"], "Sin clave.")
        motores.usar("gemini", False)
        self.assertTrue(motores.probar("gemini")["ok"])      # Probar vale aunque esté apagado
        self.assertEqual(len(fake.seen), 1)


class ClaveBuscador(Base):
    """La tercera clave, opcional: la del buscador de la web. Mismo archivo, mismos permisos y misma máscara que las otras."""
    CLAVE = "clave-de-prueba-buscador-" + "0003"

    def test_guardar_leer_y_quitar(self):
        with tka.servicios_falsos(gemini=GEMINI) as ruta:
            antes = json.loads(ruta.read_text(encoding="utf-8"))
            motores_de_practicas = [x["name"] for x in ai.services()]
            self.assertEqual(motores.clave_buscador(), "")
            e = motores.estado()["buscador"]
            self.assertEqual(e, {"puesta": False, "final": "", "no_vale": False, "por_que": ""})
            self.assertEqual(motores.guardar_clave_buscador("  " + self.CLAVE + "\n"), {"ok": True, "aviso": ""})
            self.assertEqual(stat.S_IMODE(os.stat(ruta).st_mode), 0o600)
            self.assertEqual([p.name for p in ruta.parent.iterdir() if p.name.endswith(".tmp")], [])      # nada a medias
            data = json.loads(ruta.read_text(encoding="utf-8"))
            self.assertEqual(data["clave_buscador"], self.CLAVE)
            self.assertEqual(data["servicios"], antes["servicios"])      # no es un motor: la lista de servicios no cambia
            self.assertEqual(data["preferido"], antes["preferido"])
            self.assertEqual([x["name"] for x in ai.services()], motores_de_practicas)      # el motor de prácticas no la ve
            self.assertEqual(motores.clave_buscador(), self.CLAVE)
            e = motores.estado()
            self.assertEqual(e["buscador"], {"puesta": True, "final": "…0003", "no_vale": False, "por_que": ""})
            self.assertNotIn(self.CLAVE, json.dumps(e))
            self.assertEqual(e["servicios"]["gemini"]["final"], "…0001")      # las otras siguen como estaban
            motores.quitar_clave_buscador()
            self.assertNotIn("clave_buscador", json.loads(ruta.read_text(encoding="utf-8")))
            self.assertEqual((motores.clave_buscador(), motores.estado()["buscador"]["puesta"]), ("", False))

    def test_claves_que_no_valen_no_se_guardan(self):
        with tka.servicios_falsos() as ruta:
            antes = ruta.read_text(encoding="utf-8")
            r = motores.guardar_clave_buscador("corta")
            self.assertEqual((r["ok"], r["aviso"]), (False, "La clave tiene que tener entre 16 y 200 letras."))
            self.assertNotIn("corta", json.dumps(r))
            self.assertEqual(motores.guardar_clave_buscador("x" * 201)["ok"], False)
            r = motores.guardar_clave_buscador("clave-con-letras-raras-ñ-1234")
            self.assertEqual((r["ok"], r["aviso"]), (False, "La clave tiene letras raras: cópiala otra vez."))
            self.assertEqual(ruta.read_text(encoding="utf-8"), antes)
            # (a mano en el archivo, una clave con un salto de línea no llega nunca a una cabecera)
            data = json.loads(antes)
            data["clave_buscador"] = self.CLAVE + "\nX-Otra: 1"
            ruta.write_text(json.dumps(data), encoding="utf-8")
            self.assertEqual(motores.clave_buscador(), "")

    def test_archivo_estropeado_no_se_pisa_y_no_da_clave(self):
        with tka.servicios_falsos() as ruta:
            ruta.write_text("{esto no es json", encoding="utf-8")
            with self.assertRaises(ValueError):
                motores.guardar_clave_buscador(self.CLAVE)
            with self.assertRaises(ValueError):
                motores.quitar_clave_buscador()
            self.assertEqual(ruta.read_text(encoding="utf-8"), "{esto no es json")
            self.assertEqual(motores.clave_buscador(), "")
            self.assertEqual(motores.estado()["buscador"]["puesta"], False)

    def test_el_servidor_la_rechazo_lo_dice_ajustes_y_una_nueva_lo_borra(self):
        import buscar
        buscar._clave_mala.update(huella="", hasta=0)
        self.addCleanup(buscar._clave_mala.update, huella="", hasta=0)
        with tka.servicios_falsos():
            motores.guardar_clave_buscador(self.CLAVE)
            buscar._rechazar_clave(self.CLAVE)
            e = motores.estado()["buscador"]
            self.assertEqual((e["puesta"], e["no_vale"]), (True, True))
            self.assertEqual(e["por_que"], motores.TEXTO_BUSCADOR_NO_VALE)
            self.assertNotIn(self.CLAVE, json.dumps(e))
            motores.guardar_clave_buscador(self.CLAVE[:-1] + "9")
            self.assertEqual(motores.estado()["buscador"]["no_vale"], False)

    def test_no_se_usa_en_los_motores(self):
        with tka.servicios_falsos(gemini=GEMINI):
            motores.guardar_clave_buscador(self.CLAVE)
            for f in (motores.guardar_clave, motores.usar):
                with self.assertRaises(ValueError):
                    f("buscador", "x" * 30)
            self.assertEqual(motores.estado()["servicios"].keys(), {"gemini", "nvidia", "local"})


class Dobles(Base):
    def test_conversar_por_guion(self):
        avisos, trozos = Avisos(), []
        with tka.conversar_por_guion(["uno", {"trozos": ["a", "b"], "servicio": "nvidia", "rapido": True,
                                              "avisos": [("x", "cambio", 0)]}, motores.SinMotor("no")]) as llamadas:
            self.assertEqual(motores.conversar(HOLA, "charla", "S").texto, "uno")
            r = motores.conversar(HOLA, "agente", json=True, al_trozo=trozos.append, al_aviso=avisos)
            self.assertEqual((r.texto, r.servicio, r.rapido), ("ab", "nvidia", True))
            with self.assertRaises(motores.SinMotor):
                motores.conversar(HOLA, "escritor", imagen=(b"x", "image/png"))
            with self.assertRaises(AssertionError):
                motores.conversar(HOLA, "charla")
        self.assertEqual(trozos, ["a", "b"])
        self.assertEqual(avisos, [("x", "cambio", 0)])
        self.assertEqual([(ll["papel"], ll["json"], ll["imagen"]) for ll in llamadas],
                         [("charla", False, False), ("agente", True, False), ("escritor", False, True), ("charla", False, False)])
        self.assertEqual(llamadas[0]["sistema"], "S")
        self.assertIsNot(motores.conversar, None)
        self.assertEqual(motores.conversar.__name__, "conversar")      # al salir, el de verdad

    def test_guion_cancelable(self):
        parar = threading.Event()
        threading.Timer(0.2, parar.set).start()
        with tka.conversar_por_guion([{"texto": "tarde", "espera": 5}]):
            t0 = time.time()
            with self.assertRaises(motores.Cancelado):
                motores.conversar(HOLA, "charla", cancelar=parar)
            self.assertLess(time.time() - t0, 1.5)

    def test_run_y_puesto_falsos(self):
        doc = {"id": "a1b2c3d4e5f6", "practica": "P", "titol": "T", "steps": [
            {"fn": "titol", "a": ["Crear"]}, {"fn": "escriu", "a": ["Clau1234"]}, {"fn": "executa", "a": ["id prova1", "15"]},
            {"fn": "captura_vm", "a": ["Captura", ""]}]}
        puesto = tka.PuestoFalso(docs={doc["id"]: doc})
        self.assertEqual(puesto.cargar_doc(doc["id"])["practica"], "P")
        with self.assertRaises(ValueError):
            puesto.cargar_doc("../x")
        run = puesto.ocupar(lambda conf: tka.RunFalso(doc, pasos_mal={2: "no sale uid="}, segundos=0.01,
                                                     salidas={2: "uid=1001"}, motor_consultas=2,
                                                     tarjeta={"kind": "espera", "text": "Escribe la contraseña", "en": 1}))
        self.assertIs(puesto.actual(), run)
        hilo = threading.Thread(target=run._main)
        hilo.start()
        for _ in range(100):
            if run.prompt:
                break
            time.sleep(0.01)
        self.assertEqual(run.status, "waiting")
        self.assertFalse(puesto.libre())
        self.assertIs(puesto.adoptar(doc["id"]), run)
        with self.assertRaises(Exception):
            puesto.ocupar(lambda conf: None)
        run.answer("Secreta99")
        hilo.join(5)
        self.assertEqual(run.status, "done")
        self.assertEqual((run.done_steps, run.failed), ([0, 1, 3], [{"i": 2, "msg": "no sale uid="}]))
        self.assertEqual(run.last_out["text"], "uid=1001")
        self.assertTrue(run.result.endswith("X.docx"))
        self.assertEqual([e[1] for e in run.entries], ["h", "img"])
        self.assertEqual(set(run.secrets()), {"Clau1234", "Secreta99"})
        self.assertEqual(ai.usage()["por_modelo"].get("modelo-falso"), 2)
        self.assertTrue(puesto.libre())
        self.assertEqual(run.state()["failed"][0]["i"], 2)


class LectorTolerante(unittest.TestCase):
    """Lo que NVIDIA podría mandar y el servidor de mentira no hace: se le da al lector el texto crudo."""

    def leer(self, crudo, nativa=False):
        import io
        import queue
        cola = queue.Queue()
        lector = motores._Lector(nativa, cola, "https://x.invalid/v1/chat/completions", "clave-de-prueba-123456789")
        lector.sse(io.BytesIO(crudo.encode("utf-8")), None)
        trozos = []
        while not cola.empty():
            trozos.append(cola.get()[1])
        return lector, trozos

    def test_sse_raro(self):
        crudo = (": comentario del servidor\n\n"
                 "event: message\nid: 1\n"
                 'data:{"choices":[{"delta":{"role":"assistant"}}]}\n\n'      # sin espacio tras «data:» y sin texto
                 'data: {"choices":[{"delta":{"reasoning_content":"pienso"}}]}\n\n'
                 'data: {"choices":[{"delta":\ndata: {"content":"Hola"}}]}\n\n'      # un evento en dos líneas data:
                 'data: {"choices":[]}\n\n'
                 'data: {"choices":[{"delta":{"content":[{"type":"text","text":" mundo"}]},"finish_reason":null}]}\n\n'
                 'data: {"choices":[{"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":5,"completion_tokens":2}}\n\n'
                 "data: [DONE]\n\n"
                 'data: {"choices":[{"delta":{"content":"después de DONE no"}}]}\n\n')
        lector, trozos = self.leer(crudo)
        self.assertEqual(trozos, ["Hola", " mundo"])
        self.assertEqual((lector.texto, lector.fin, lector.tokens), ("Hola mundo", "stop", {"entrada": 5, "salida": 2}))

    def test_sin_done_ni_fin_es_corte(self):
        with self.assertRaises(motores._Corte) as cm:
            self.leer('data: {"choices":[{"delta":{"content":"a medias"}}]}\n\n')
        self.assertEqual(cm.exception.texto, "a medias")

    def test_gemini_acaba_sin_done(self):
        lector, trozos = self.leer('data: {"candidates":[{"content":{"parts":[{"text":"x","thought":true},{"text":"Hola"}]},'
                                   '"finishReason":"STOP"}]}\n\n', nativa=True)
        self.assertEqual((trozos, lector.fin), (["Hola"], "STOP"))

    def test_error_a_mitad(self):
        import urllib.error
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.leer('data: {"error":{"code":429,"message":"too many requests per minute"}}\n\n')
        self.assertEqual(cm.exception.code, 429)


class MasCasos(Base):
    def test_verificar_movil_y_pais(self):
        verif = {"error": {"code": 403, "message": "Please verify your account with a phone (verification required)"}}
        pais = {"error": {"code": 400, "status": "FAILED_PRECONDITION", "message": "User location is not supported"}}
        self.motor(gemini=[{"status": 403, "cuerpo": verif}], nvidia=[{"status": 400, "cuerpo": pais}])
        self.assertEqual(motores.probar("gemini")["por_que"],
                         "Google pide verificar tu cuenta con el móvil antes de usar la clave gratuita.")
        self.assertEqual(motores.probar("nvidia")["por_que"], "El nivel gratuito no está disponible en este país o en esta cuenta.")
        e = motores.estado()
        self.assertFalse(e["hay_motor"])
        self.assertEqual(e["servicios"]["gemini"]["por_que"],
                         "Google pide verificar tu cuenta con el móvil antes de usar la clave gratuita.")

    def test_estado_uso_y_la_clave_no_sale_en_errores(self):
        cuerpo = {"error": {"code": 401, "message": "bad key " + GEMINI}}
        self.motor(gemini=[{"status": 401, "cuerpo": cuerpo}], claves=("gemini",))
        with self.assertRaises(motores.SinMotor) as cm:
            motores.conversar(HOLA, "charla")
        self.assertNotIn(GEMINI, cm.exception.texto)
        self.assertNotIn(GEMINI, repr(cm.exception.motivos))
        e = motores.estado()
        self.assertEqual(e["uso"], {"hoy": 1, "tope": 1500})
        self.assertNotIn(GEMINI, json.dumps(e))


# ---------------------------------------------------------------- ronda de arreglos (zona A)

class Crudo:
    """Servidor de mentira que manda bytes tal cual (lo que FakeMotor no sabe hacer: el bloqueo de Gemini, un corte por
    su filtro, una página HTML, «: ping» sin fin…). Cada petición gasta una entrada del plan de su servicio: una
    función f(enchufe_escritor) o bytes. Solo 127.0.0.1. Apunta en `seen` la ruta (absoluta si llega por un proxy)."""

    def __init__(self, nvidia=(), gemini=()):
        import http.server
        crudo = self
        self.planes, self.seen, self.parar = {"nvidia": list(nvidia), "gemini": list(gemini)}, [], threading.Event()

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                servicio = "gemini" if "/v1beta/" in self.path else "nvidia"
                crudo.seen.append({"servicio": servicio, "ruta": self.path})
                plan = crudo.planes[servicio]
                paso = plan.pop(0) if plan else Crudo.json(500, {"error": "plan agotado"})
                try:
                    if callable(paso):
                        paso(self.wfile, crudo.parar)
                    else:
                        self.wfile.write(paso)
                    self.wfile.flush()
                except OSError:
                    pass
                self.close_connection = True

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        puerto = self.httpd.server_address[1]
        self.url_nvidia, self.url_gemini = f"http://127.0.0.1:{puerto}/v1", f"http://127.0.0.1:{puerto}/v1beta/openai"
        self.puerto = puerto
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    @staticmethod
    def json(code, obj, tipo="application/json"):
        cuerpo = obj if isinstance(obj, bytes) else json.dumps(obj).encode("utf-8")
        return (f"HTTP/1.1 {code} X\r\nContent-Type: {tipo}\r\nContent-Length: {len(cuerpo)}\r\nConnection: close\r\n\r\n"
                .encode("ascii") + cuerpo)

    @staticmethod
    def sse(eventos, done=False):
        cuerpo = b"".join(b"data: " + json.dumps(e).encode("utf-8") + b"\n\n" for e in eventos)
        cuerpo += b"data: [DONE]\n\n" if done else b""
        return b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n" + cuerpo

    @staticmethod
    def pings(cada=0.2, durante=6.0):
        """Abre el stream y solo manda comentarios «: ping» (un servicio atascado detrás de un balanceador)."""
        def f(w, parar):
            w.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n")
            hasta = time.time() + durante
            while time.time() < hasta and not parar.wait(cada):
                w.write(b": ping\n\n")
                w.flush()
        return f

    def close(self):
        self.parar.set()
        self.httpd.shutdown()
        self.httpd.server_close()


def gem(texto=None, fin=None):
    c = {"index": 0}
    if texto is not None:
        c["content"] = {"role": "model", "parts": [{"text": texto}]}
    if fin:
        c["finishReason"] = fin
    return {"candidates": [c]}


BLOQUEADA = {"promptFeedback": {"blockReason": "PROHIBITED_CONTENT"}, "usageMetadata": {"promptTokenCount": 12}}
TEXTO_BLOQUEO_GEMINI = "Gemini no contesta esta pregunta: su filtro la ha bloqueado. Prueba a preguntarlo de otra forma."


class Arreglos(Base):
    def crudo(self, nvidia=(), gemini=(), claves=("gemini", "nvidia"), preferido="nvidia"):
        fake = Crudo(nvidia=nvidia, gemini=gemini)
        self.addCleanup(fake.close)
        cm = tka.servicios_falsos(gemini=GEMINI if "gemini" in claves else None,
                                  nvidia=NVIDIA if "nvidia" in claves else None, preferido=preferido, fake=fake)
        cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        return fake

    def cupos(self):
        ruta = motores._datos() / "asistente" / "cupos.json"
        return json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}

    # R1 (acuerdo A8): sin cupo del día en los listos, los papeles listos bajan a los rápidos del mismo servicio
    def test_r1_listos_sin_cupo_del_dia_contesta_el_rapido(self):
        fake = self.motor(gemini=[{"status": 429, "dia": True}] * 4 + ["la IP es 22.22.22.10", "otra vez el pequeño"],
                          claves=("gemini",))
        r = motores.conversar(HOLA, "agente")
        self.assertEqual((r.texto, r.modelo, r.rapido), ("la IP es 22.22.22.10", "gemini-3.5-flash-lite", True))
        self.assertEqual(r.consultas, 5)
        self.assertEqual(len(fake.seen), 5)
        r = motores.conversar(HOLA, "escritor")      # los listos siguen apartados (cupos.json): directo al pequeño
        self.assertEqual((r.modelo, r.rapido, r.consultas), ("gemini-3.5-flash-lite", True, 1))
        self.assertEqual(motores.modelos("gemini", "agente", reserva=True),
                         ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-2.5-flash-lite"])
        self.assertEqual(motores.modelos("gemini", "charla", reserva=True), [])
        self.assertEqual(motores.modelos("nvidia", "agente"),
                         ["nvidia/nemotron-3.5-super-vl-120b-a12b", "nvidia/nemotron-3.5-lightning-30b-a3b"])
        self.assertEqual(motores.modelos("nvidia", "agente", reserva=True), ["nvidia/nemotron-3.5-bolt-e4b"])
        for malo in (("ollama", "agente"), ("gemini", "cantar")):
            with self.assertRaises(ValueError):
                motores.modelos(*malo)

    def test_r1_nvidia_baja_a_bolt_y_los_listos_primero_en_los_dos(self):
        fake = self.motor(nvidia=[{"status": 404}, {"status": 404}, "de bolt"], claves=("nvidia",))
        r = motores.conversar(HOLA, "agente")
        self.assertEqual((r.texto, r.modelo, r.rapido), ("de bolt", "nvidia/nemotron-3.5-bolt-e4b", True))
        self.assertEqual(len(fake.seen), 3)
        # con los dos servicios, antes que un pequeño va cualquier listo del otro servicio
        fake = self.motor(nvidia=[{"status": 404}, {"status": 404}], gemini=["listo de Gemini"])
        motores._olvidar(disco=True)
        r = motores.conversar(HOLA, "agente")
        self.assertEqual((r.servicio, r.modelo, r.rapido), ("gemini", "gemini-helium", False))

    # MOT-1: un bloqueo de Gemini es una respuesta del servicio, no un fallo de red
    def test_mot1_bloqueo_de_gemini_no_aparta_nada_y_lo_dice_en_llano(self):
        fake = self.crudo(gemini=[Crudo.sse([BLOQUEADA]), Crudo.sse([gem("RAID 1 es "), gem("espejo", "STOP")])],
                          claves=("gemini",))
        with self.assertRaises(motores.SinMotor) as cm:
            motores.conversar([{"role": "user", "content": "¿Cómo uso hydra contra mi Kali?"}], "charla")
        self.assertEqual(cm.exception.texto, TEXTO_BLOQUEO_GEMINI)
        self.assertEqual(cm.exception.motivo, "bloqueo")
        self.assertEqual(len(fake.seen), 1)                  # una sola consulta: otro modelo suyo diría lo mismo
        self.assertEqual(ai.usage()["total"], 1)
        self.assertEqual(self.cupos(), {})                   # nada apartado
        self.assertTrue(motores.estado()["servicios"]["gemini"]["listo"])
        r = motores.conversar([{"role": "user", "content": "¿Qué es RAID 1?"}], "charla")      # la siguiente va normal
        self.assertEqual((r.texto, r.cortada), ("RAID 1 es espejo", False))

    def test_mot1_bloqueo_pasa_una_vez_al_otro_servicio(self):
        self.crudo(gemini=[Crudo.sse([BLOQUEADA])], nvidia=[Crudo.sse([{"choices": [
            {"index": 0, "delta": {"content": "Con permiso, en tu laboratorio…"}, "finish_reason": "stop"}]}], done=True)],
            preferido="gemini")
        avisos = Avisos()
        r = motores.conversar(HOLA, "charla", al_aviso=avisos)
        self.assertEqual(r.servicio, "nvidia")
        self.assertEqual(avisos.de("cambio"), [("Gemini no contesta esta pregunta (su filtro la ha bloqueado). "
                                                "Sigo con NVIDIA (Nemotron).", "cambio", 0)])

    # MOT-2: respuestas vacías o cortadas por el filtro
    def test_mot2_filtro_sin_texto_es_bloqueo_y_a_media_frase_es_cortada(self):
        self.crudo(gemini=[Crudo.sse([gem(fin="SAFETY")]), Crudo.sse([gem(fin="RECITATION")]),
                           Crudo.sse([gem("Para escanear puertos con nmap primero "), gem(fin="SAFETY")])],
                   claves=("gemini",))
        for _ in range(2):
            with self.assertRaises(motores.SinMotor) as cm:
                motores.conversar(HOLA, "charla")
            self.assertEqual(cm.exception.motivo, "bloqueo")
        avisos = Avisos()
        r = motores.conversar(HOLA, "charla", al_aviso=avisos)
        self.assertEqual((r.texto, r.cortada), ("Para escanear puertos con nmap primero ", True))
        self.assertIn(("Gemini ha cortado la respuesta con su filtro: lo que ha salido está a medias.", "cambio", 0), avisos)

    def test_mot2_vacia_con_fin_normal_pasa_al_siguiente_sin_apartar(self):
        fake = self.motor(nvidia=[{"pensamiento": "pienso mucho…", "trozos": []}, "ahora sí"], claves=("nvidia",))
        r = motores.conversar(HOLA, "charla")
        self.assertEqual((r.texto, r.modelo, r.cortada), ("ahora sí", "nvidia/nemotron-3.5-bolt-e4b", False))
        self.assertEqual(len(fake.seen), 2)
        self.assertEqual(self.cupos(), {})
        self.motor(nvidia=[{"trozos": []}, {"trozos": []}], claves=("nvidia",))
        with self.assertRaises(motores.SinMotor) as cm:      # todos en blanco: se dice, nunca una respuesta vacía
            motores.conversar(HOLA, "charla")
        self.assertIn("NVIDIA (Nemotron): ha contestado en blanco", cm.exception.texto)

    # MOT-3: Probar y el chat dicen lo mismo; una página HTML 403 no deja la clave fuera 30 días
    def test_mot3_probar_bien_suelta_lo_apartado_por_la_clave(self):
        cuerpo = {"error": {"code": 401, "message": "API key not valid"}}
        fake = self.motor(gemini=[{"status": 401, "cuerpo": cuerpo}, "listo", "ya contesto"], claves=("gemini",))
        with self.assertRaises(motores.SinMotor):
            motores.conversar(HOLA, "charla")
        self.assertEqual(motores.estado()["servicios"]["gemini"]["por_que"], "La clave no vale.")
        self.assertTrue(motores.probar("gemini")["ok"])
        e = motores.estado()["servicios"]["gemini"]
        self.assertEqual((e["listo"], e["por_que"]), (True, ""))
        self.assertEqual(motores.conversar(HOLA, "charla").texto, "ya contesto")
        self.assertEqual(len(fake.seen), 3)

    def test_mot3_403_html_es_error_del_servicio_un_rato(self):
        html = Crudo.json(403, b"<html><body>Acceso bloqueado por la red del centro</body></html>", "text/html")
        self.crudo(gemini=[html], claves=("gemini",))
        with self.assertRaises(motores.SinMotor) as cm:
            motores.conversar(HOLA, "charla")
        self.assertNotIn("la clave no vale", cm.exception.texto.lower())
        (v,) = self.cupos().values()
        self.assertEqual(v["motivo"], "servicio")
        from datetime import datetime
        self.assertLess(datetime.fromisoformat(v["hasta"]).timestamp() - time.time(), 200)
        self.assertNotEqual(motores.estado()["servicios"]["gemini"]["por_que"], "La clave no vale.")

    # MOT-5: con las dos claves también se espera al cupo del minuto
    def test_mot5_con_dos_claves_tambien_espera_el_minuto(self):
        fake = self.motor(nvidia=[{"status": 429, "retry": 1}], gemini=[{"status": 429, "retry": 1}] * 5 + ["por fin"])
        avisos = Avisos()
        with mock.patch.object(motores, "MIN_MINUTO", 0):
            t0 = time.time()
            r = motores.conversar(HOLA, "charla", al_aviso=avisos)
        self.assertEqual((r.texto, r.servicio), ("por fin", "gemini"))
        self.assertEqual(len(avisos.de("espera")), 1)
        self.assertLess(time.time() - t0, 6)
        self.assertEqual(len(fake.de("nvidia")), 1)      # NVIDIA sigue apartado: no se le vuelve a llamar

    # MOT-7: con solo NVIDIA, charlar con una imagen usa su modelo grande, que sí ve
    def test_mot7_charla_con_imagen_solo_nvidia(self):
        fake = self.motor(nvidia=["veo una terminal con un error"], claves=("nvidia",))
        r = motores.conversar(HOLA, "charla", imagen=(tka.png_falso(), "image/png"))
        self.assertEqual((r.texto, r.modelo), ("veo una terminal con un error", "nvidia/nemotron-3.5-super-vl-120b-a12b"))
        self.assertEqual(fake.seen[0]["cuerpo"]["model"], "nvidia/nemotron-3.5-super-vl-120b-a12b")

    # MOT-8: plazos que no se renuevan con «: ping», tope total por papel y Probar corto
    def test_mot8_ping_sin_fin_no_deja_esperando(self):
        self.crudo(nvidia=[Crudo.pings(), Crudo.pings()], claves=("nvidia",))
        with mock.patch.dict(motores.PAPEL["charla"], {"primer_byte": 1}):
            t0 = time.time()
            with self.assertRaises(motores.SinMotor) as cm:
                motores.conversar(HOLA, "charla")
        self.assertLess(time.time() - t0, 4)
        self.assertIn("no contesta a tiempo", cm.exception.texto)

    def test_mot8_probar_no_espera_mas_de_su_plazo(self):
        self.crudo(gemini=[Crudo.pings()], claves=("gemini",))
        with mock.patch.object(motores, "PLAZO_PROBAR", 1):
            t0 = time.time()
            r = motores.probar("gemini")
        self.assertLess(time.time() - t0, 3)
        self.assertFalse(r["ok"])
        self.assertEqual(self.cupos(), {})      # se ha acabado el tiempo de Probar: no es culpa del modelo

    def test_mot8_tope_total_de_la_llamada(self):
        self.motor(nvidia=[{"trozos": ["a"] * 30, "pausa": 0.2}], claves=("nvidia",))
        with mock.patch.dict(motores.PAPEL["charla"], {"tope": 1}):
            t0 = time.time()
            r = motores.conversar(HOLA, "charla")
        self.assertLess(time.time() - t0, 2.5)
        self.assertTrue(r.cortada)
        self.assertTrue(0 < len(r.texto) < 30)

    # MOT-9: el proxy del sistema
    def test_mot9_va_por_el_proxy_del_sistema(self):
        proxy = Crudo(nvidia=[Crudo.sse([{"choices": [{"index": 0, "delta": {"content": "por el proxy"},
                                                        "finish_reason": "stop"}]}], done=True)])
        self.addCleanup(proxy.close)
        self.motor(nvidia=["directo"], claves=("nvidia",))
        px = f"http://127.0.0.1:{proxy.puerto}"
        with mock.patch.dict(os.environ, {"http_proxy": px, "HTTP_PROXY": px, "no_proxy": "", "NO_PROXY": ""}):
            r = motores.conversar(HOLA, "charla")
        self.assertEqual(r.texto, "por el proxy")
        self.assertTrue(proxy.seen[0]["ruta"].startswith("http://127.0.0.1:"))      # el proxy recibe la dirección entera

    def test_mot9_https_por_tunel(self):
        # (la «@» va aparte: el vigilante de tests_skill tomaría «usuario@máquina» por un correo)
        entorno = {"https_proxy": "http://alumno:secreta" + "@" + "proxy.ejemplo.invalid:3128", "no_proxy": ".centro.invalid"}
        entorno.update({k.upper(): v for k, v in entorno.items()})
        with mock.patch.dict(os.environ, entorno):
            host, puerto, cab = motores._proxy("https", "integrate.api.nvidia.com")
            self.assertEqual((host, puerto), ("proxy.ejemplo.invalid", 3128))
            self.assertTrue(cab["Proxy-Authorization"].startswith("Basic "))
            self.assertIsNone(motores._proxy("https", "ia.centro.invalid"))
            visto = {}

            class Conexion:
                def __init__(self, host, port, timeout=None, context=None):
                    visto["a"], self.sock = (host, port), None

                def set_tunnel(self, host, port, headers=None):
                    visto["tunel"] = (host, port)

                def connect(self):
                    raise ConnectionRefusedError()

                def close(self):
                    pass
            import queue
            cola = queue.Queue()
            with mock.patch("http.client.HTTPSConnection", Conexion):
                motores._hablar("https://integrate.api.nvidia.com/v1/chat/completions", {}, {}, "k", False, True, 5,
                                cola, {})
        self.assertEqual(visto, {"a": ("proxy.ejemplo.invalid", 3128), "tunel": ("integrate.api.nvidia.com", 443)})
        self.assertEqual(cola.get_nowait()[0], "error")

    # MOT-10: avisos de red en llano (el nombre técnico, solo al registro interno)
    def test_mot10_errores_de_red_en_llano(self):
        import socket
        import ssl
        self.motor(claves=("nvidia",))
        poner_conf(NVIDIA={"url": "http://127.0.0.1:1/v1"})
        with self.assertRaises(motores.SinMotor) as cm:
            motores.conversar(HOLA, "charla")
        self.assertIn("NVIDIA (Nemotron): no se puede conectar", cm.exception.texto)
        self.assertNotRegex(cm.exception.texto, r"Error|\(\w+\)$|errno")
        registro = (motores._datos() / "asistente" / "registro.txt").read_text(encoding="utf-8")
        self.assertIn("ConnectionRefusedError", registro)
        self.assertEqual(motores._texto_red(socket.gaierror(-3, "x")), "no hay conexión a internet")
        self.assertEqual(motores._texto_red(ssl.SSLCertVerificationError("x")),
                         "la conexión segura ha fallado (¿está bien puesta la hora del PC?)")
        self.assertEqual(motores._texto_red(TimeoutError()), "no contesta a tiempo")

    # MOT-11: un archivo de claves mal escrito no es «no tienes claves»
    def test_mot11_archivo_de_claves_roto(self):
        with tka.servicios_falsos(gemini=GEMINI) as ruta:
            ruta.write_text('{"servicios": [{"name": "Gemini", "key": "x"', encoding="utf-8")
            roto = "El archivo de claves está estropeado: arréglalo o bórralo y vuelve a poner las claves."
            e = motores.estado()
            self.assertEqual({s: e["servicios"][s]["por_que"] for s in ("gemini", "nvidia")}, {"gemini": roto, "nvidia": roto})
            with self.assertRaises(motores.SinMotor) as cm:
                motores.conversar(HOLA, "charla")
            self.assertEqual(cm.exception.texto, roto)
            self.assertFalse(cm.exception.sin_claves)
            self.assertEqual(motores.probar("gemini")["por_que"], roto)
            self.assertIs(e["roto"], True)      # (la clave que lee la página, acuerdo A↔D1)
            ruta.write_text("[]", encoding="utf-8")
            self.assertIs(motores.estado()["roto"], True)
            ruta.write_text('{"servicios": []}', encoding="utf-8")
            self.assertIs(motores.estado()["roto"], False)

    # X2: NVIDIA no tiene «cupo de hoy» ni «09:00»
    def test_x2_textos_de_nvidia_sin_hoy_ni_las_9(self):
        self.motor(nvidia=[{"status": 429, "dia": True}], claves=("nvidia",))
        with self.assertRaises(motores.SinMotor) as cm:
            motores.conversar(HOLA, "charla")
        t = cm.exception.texto
        self.assertIn("NVIDIA (Nemotron): está saturado ahora (vuelvo a probar en unos minutos)", t)
        self.assertNotIn("09:00", t)
        self.assertNotIn("hoy", t)
        self.assertEqual(motores.estado()["servicios"]["nvidia"]["por_que"], "Saturado ahora: vuelvo a probar en unos minutos.")

    # X3 (acuerdo A8): el banco usa la lista pública y no inventa cifras
    def test_x3_banco_usa_modelos_publico_y_deja_sin_medir(self):
        import tempfile
        import bench_asistente as bench
        fuente = Path(bench.__file__).read_text(encoding="utf-8")
        self.assertNotRegex(fuente, r"motores\._[a-z]")
        obj, nombre, f = bench._solo_modelo("gemini", "gemini-3.8-flash")
        self.assertEqual((obj, nombre), (motores, "modelos"))
        self.assertEqual(f("gemini", "agente"), ["gemini-3.8-flash"])
        self.assertEqual(f("gemini", "agente", reserva=True), [])      # ni los de último recurso…
        self.assertEqual(f("nvidia", "agente"), [])                    # …ni el otro servicio
        carpeta = Path(tempfile.mkdtemp(dir=testkit.TMP)) / "pruebas_respuestas"
        with tka.servicios_falsos(), mock.patch.object(bench, "CARPETA", carpeta), \
                mock.patch("builtins.print"):
            self.assertEqual(bench.main([]), 1)                         # sin ninguna clave
        resumen = (carpeta / "RESUMEN.md").read_text(encoding="utf-8")
        self.assertIn("Todavía no se ha medido ningún modelo", resumen)
        self.assertIn("| Gemini | gemini-helium | — | sin medir |", resumen)
        self.assertIn("nvidia/nemotron-3.5-lightning-30b-a3b", resumen)
        self.assertNotRegex(resumen, r"\d %")                          # ni una cifra


# ---------------------------------------------------------------- la IA integrada (servicio "local", contrato §4 y §11)

import ia_local  # noqa: E402

SIN_MEMORIA = ia_local.TXT_SIN_MEMORIA.format(n="1,2 GB")
LOCAL_MODELO = ia_local.MODELO
ESTADO_DE_VERDAD = ia_local.estado      # (el de verdad, antes de que ningún doble lo cambie)


class IAIntegrada(Base):
    def local(self, local=None, nvidia=None, gemini=None, claves=(), preferido="nvidia", donde=True):
        """Servidor de mentira con su plan `local` y la IA integrada «instalada» de mentira (sin procesos)."""
        fake = tka.FakeMotor(nvidia=nvidia, gemini=gemini, local=local)
        self.addCleanup(fake.close)
        cm = tka.servicios_falsos(gemini=GEMINI if "gemini" in claves else None,
                                  nvidia=NVIDIA if "nvidia" in claves else None, preferido=preferido, fake=fake,
                                  local=donde)
        cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)
        return fake

    def cupos(self):
        ruta = motores._datos() / "asistente" / "cupos.json"
        return json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}

    # --- quién es candidata y en qué orden

    def test_sin_instalar_no_es_candidata(self):
        self.motor(gemini=["de Gemini"], claves=("gemini",))      # (sin local=True: en la carpeta de pruebas no está)
        self.assertFalse(ia_local.instalada())
        self.assertNotIn("local", [c["servicio"] for c in motores.candidatos("charla")])
        self.assertEqual(motores.conversar(HOLA, "charla").servicio, "gemini")
        e = motores.estado()["servicios"]["local"]
        self.assertEqual(e, {"puesta": False, "final": "", "usar": True, "listo": False, "por_que": "Sin instalar."})
        with tka.servicios_falsos():      # sin claves y sin la IA integrada: el texto ofrece las dos salidas
            with self.assertRaises(motores.SinMotor) as cm:
                motores.conversar(HOLA, "charla")
            self.assertTrue(cm.exception.sin_claves)
            self.assertIn("instala la IA integrada", cm.exception.texto)

    def test_instalada_sin_claves_trabaja_sola(self):
        fake = self.local(local=[{"trozos": ["Hola, ", "soy la ", "integrada"]}])
        trozos = []
        r = motores.conversar(HOLA, "charla", "Sistema", al_trozo=trozos.append)
        self.assertEqual((r.texto, r.servicio, r.modelo), ("Hola, soy la integrada", "local", LOCAL_MODELO))
        self.assertEqual(trozos, ["Hola, ", "soy la ", "integrada"])
        self.assertEqual(r.etiqueta, "IA integrada · Nemotron 3.5 Bolt")
        self.assertEqual((r.rapido, r.cortada, r.consultas), (False, False, 0))
        self.assertEqual(r.tokens, {"entrada": 12, "salida": 3})
        self.assertEqual(len(fake.de("local")), 1)
        e = motores.estado()
        self.assertTrue(e["hay_motor"])
        self.assertEqual(e["en_uso"], "local")
        # sin preferido guardado y sin claves, la preferida es ella (sin escribir nada en el archivo)
        data = json.loads(Path(ai.CONF).read_text(encoding="utf-8"))
        data.pop("preferido")
        Path(ai.CONF).write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(motores.estado()["preferido"], "local")
        self.assertNotIn("preferido", json.loads(Path(ai.CONF).read_text(encoding="utf-8")))

    def test_con_claves_es_la_ultima_reserva(self):
        fake = self.local(local=["de la integrada"], nvidia=[{"status": 500}] * 2, gemini=[{"status": 500}] * 5,
                          claves=("gemini", "nvidia"))
        c = motores.candidatos("agente")
        self.assertEqual(c[-1], {"servicio": "local", "modelo": LOCAL_MODELO, "rapido": False})
        self.assertEqual([x["servicio"] for x in c].count("local"), 1)      # después incluso de los de último recurso
        self.assertTrue(all(x["servicio"] != "local" for x in c[:-1]))
        avisos = Avisos()
        r = motores.conversar(HOLA, "charla", al_aviso=avisos)
        self.assertEqual(r.servicio, "local")
        self.assertEqual((len(fake.de("nvidia")), len(fake.de("gemini")), len(fake.de("local"))), (2, 5, 1))
        self.assertIn(("NVIDIA (Nemotron) no contesta. Sigo con la IA integrada.", "cambio", 0), avisos)

    def test_con_claves_que_contestan_no_se_la_llama(self):
        fake = self.local(local=["no"], gemini=["de Gemini"], claves=("gemini",))
        self.assertEqual(motores.conversar(HOLA, "charla").servicio, "gemini")
        self.assertEqual(fake.de("local"), [])

    def test_preferida_va_la_primera(self):
        fake = self.local(local=["primero yo"], gemini=["no"], claves=("gemini",), preferido="local")
        self.assertEqual(motores.candidatos("charla")[0]["servicio"], "local")
        self.assertEqual(motores.conversar(HOLA, "charla").servicio, "local")
        self.assertEqual(fake.de("gemini"), [])
        motores.poner_preferido("gemini")
        self.assertEqual(motores.candidatos("charla")[-1]["servicio"], "local")

    # --- la petición y la lectura

    def test_cuerpo_exacto_de_api_chat(self):
        fake = self.local(local=["{}", "hola", "otra"])
        motores.conversar(HOLA, "agente", "S", json=True)
        p = fake.de("local")[0]
        self.assertEqual(p["ruta"], "/api/chat")
        self.assertEqual(p["cuerpo"], {
            "model": LOCAL_MODELO, "messages": [{"role": "system", "content": "S"}, {"role": "user", "content": "hola"}],
            "stream": True, "think": False, "keep_alive": "5m",
            "options": {"num_ctx": 24576, "num_predict": 1500, "temperature": 0.3}, "format": "json"})
        self.assertNotIn("Authorization", p["cabeceras"])
        self.assertNotIn("authorization", {k.lower() for k in p["cabeceras"]})
        self.assertEqual(p["cabeceras"].get("Accept"), "application/x-ndjson")
        motores.conversar(HOLA, "charla")      # sin JSON: sin «format»; sin sistema: sin mensaje de sistema
        c = fake.de("local")[1]["cuerpo"]
        self.assertNotIn("format", c)
        self.assertEqual(c["messages"], [{"role": "user", "content": "hola"}])
        self.assertEqual(c["options"], {"num_ctx": 24576, "num_predict": 3000, "temperature": 0.7})

    def test_cuerpo_en_procesador(self):
        fake = self.local(local=["hola"], donde="procesador")
        motores.conversar(HOLA, "charla")
        c = fake.de("local")[0]["cuerpo"]
        self.assertEqual(c["options"], {"num_ctx": 16384, "num_gpu": 0, "num_thread": 4, "num_predict": 3000,
                                        "temperature": 0.7})
        self.assertEqual(c["keep_alive"], "2m")

    def test_400_que_nombra_think_se_repite_sin_el(self):
        fake = self.local(local=[{"campo_malo": "thinking"}, "ahora sí"])
        self.assertEqual(motores.conversar(HOLA, "charla").texto, "ahora sí")
        self.assertIn("think", fake.de("local")[0]["cuerpo"])
        self.assertNotIn("think", fake.de("local")[1]["cuerpo"])

    def test_ndjson_partido_y_con_pensamiento(self):
        self.local(local=[{"trozos": ["Uno ", "dos ", "tres"], "partir": True, "pensamiento": "esto no se enseña"}])
        trozos = []
        r = motores.conversar(HOLA, "charla", al_trozo=trozos.append)
        self.assertEqual((r.texto, trozos), ("Uno dos tres", ["Uno ", "dos ", "tres"]))
        self.assertNotIn("enseña", r.texto)

    def test_lector_ndjson_crudo(self):
        import io
        import queue
        cola = queue.Queue()
        lector = motores._Lector("ollama", cola, "http://127.0.0.1:9/api/chat", "")
        crudo = ('{"message":{"role":"assistant","content":"","thinking":"pienso"},"done":false}\n'
                 '\n'
                 '{"message":{"role":"assistant","content":"Ho"},"done":false}\n'
                 'esto no es json\n'
                 '{"message":{"role":"assistant","content":"la"},"done":false}\n'
                 '{"message":{"role":"assistant","content":""},"done":true,"done_reason":"stop",'
                 '"prompt_eval_count":30,"eval_count":2}\n'
                 '{"message":{"role":"assistant","content":"después de done no"},"done":false}\n')
        lector.ndjson(io.BytesIO(crudo.encode("utf-8")), None)
        trozos = []
        while not cola.empty():
            trozos.append(cola.get()[1])
        self.assertEqual(trozos, ["Ho", "la"])
        self.assertEqual((lector.texto, lector.fin, lector.tokens), ("Hola", "stop", {"entrada": 30, "salida": 2}))
        with self.assertRaises(motores._Corte) as cm:      # sin el renglón «done»: cortada
            motores._Lector("ollama", queue.Queue(), "x", "").ndjson(io.BytesIO(
                b'{"message":{"content":"a medias"},"done":false}\n'), None)
        self.assertEqual(cm.exception.texto, "a medias")
        lector = motores._Lector("ollama", queue.Queue(), "x", "")      # sin stream: un solo JSON
        lector.entera(b'{"message":{"content":"entero"},"done":true,"done_reason":"length","eval_count":5}')
        self.assertEqual((lector.texto, lector.fin), ("entero", "length"))

    def test_corte_y_fin_por_tamano(self):
        self.local(local=[{"trozos": ["uno ", "dos ", "tres"], "cortar_tras": 2}, {"cortada": True, "texto": "a medias"}])
        r = motores.conversar(HOLA, "charla")
        self.assertEqual((r.texto, r.cortada), ("uno dos ", True))
        self.assertTrue(motores.conversar(HOLA, "charla").cortada)

    # --- RF: corte sin texto (A-5) y preferido sin clave (B-1)

    def test_a5_corte_sin_texto_se_repite_una_vez_y_contesta(self):
        """La IA integrada (única) corta antes de dar nada (el proceso se cayó): se pone en marcha otra vez y se repite
        UNA vez, sin que el alumno tenga que hacer nada ni se la aparte."""
        fake = self.local(local=[{"texto": "hola", "cortar_tras": 0}, "segunda, que sí contesta"])
        r = motores.conversar(HOLA, "charla")
        self.assertEqual((r.texto, r.servicio), ("segunda, que sí contesta", "local"))
        self.assertEqual(len(fake.de("local")), 2)
        self.assertEqual(self.cupos(), {})

    def test_a5_variante_dos_cortes_seguidos_dicen_en_un_momento_y_la_apartan(self):
        fake = self.local(local=[{"texto": "a", "cortar_tras": 0}, {"texto": "b", "cortar_tras": 0}, "tercera"])
        with self.assertRaises(motores.SinMotor) as cm:
            motores.conversar(HOLA, "charla")
        self.assertEqual(cm.exception.texto, "La IA integrada ha cortado la respuesta: prueba otra vez en un momento.")
        self.assertEqual(len(fake.de("local")), 2)       # (repetida UNA vez, no más)
        self.assertEqual([v["motivo"] for v in self.cupos().values()], ["red"])

    def test_a5_variante_asegurar_se_llama_otra_vez_al_repetir(self):
        fake = self.local(local=[{"texto": "a", "cortar_tras": 0}, "ya"])
        llamadas = []
        original = ia_local.asegurar

        def asegurar(cancelar=None, plazo=300):
            llamadas.append(1)
            return original(cancelar=cancelar, plazo=plazo)
        with mock.patch.object(ia_local, "asegurar", asegurar):
            self.assertEqual(motores.conversar(HOLA, "charla").texto, "ya")
        self.assertEqual((len(llamadas), len(fake.de("local"))), (2, 2))

    def test_a5_variante_corte_con_texto_ya_enseñado_no_se_repite(self):
        fake = self.local(local=[{"trozos": ["uno ", "dos ", "tres"], "cortar_tras": 2}, "no se pide"])
        trozos = []
        r = motores.conversar(HOLA, "charla", al_trozo=trozos.append)
        self.assertEqual((r.texto, r.cortada), ("uno dos ", True))
        self.assertEqual(len(fake.de("local")), 1)

    def test_b1_preferido_de_la_nube_sin_clave_y_solo_la_integrada_manda_ella(self):
        """Un «preferido» guardado (NVIDIA) al que ya se le quitó la clave no manda si solo queda la IA integrada (§4)."""
        self.local(local=["de la integrada"], claves=(), preferido="nvidia")
        e = motores.estado()
        self.assertEqual((e["preferido"], e["en_uso"], e["hay_motor"]), ("local", "local", True))
        self.assertEqual(motores.candidatos("charla")[0]["servicio"], "local")
        self.assertEqual(motores.conversar(HOLA, "charla").servicio, "local")

    def test_b1_variante_otro_servicio_de_la_nube_sin_clave_tambien(self):
        self.local(local=["x"], claves=(), preferido="gemini")
        self.assertEqual(motores.estado()["preferido"], "local")

    def test_b1_variante_con_una_clave_el_preferido_guardado_se_respeta(self):
        """Si queda alguna clave de la nube, lo elegido manda como siempre (aunque su clave ya no esté)."""
        self.local(local=["x"], gemini=["g"], claves=("gemini",), preferido="nvidia")
        self.assertEqual(motores.estado()["preferido"], "nvidia")
        motores.poner_preferido("gemini")
        self.assertEqual(motores.estado()["preferido"], "gemini")

    def test_b1_variante_sin_la_integrada_instalada_no_cambia_nada(self):
        self.motor(gemini=["g"], claves=(), preferido="nvidia")
        self.assertFalse(ia_local.instalada())
        self.assertEqual(motores.estado()["preferido"], "nvidia")

    def test_b1_variante_elegida_ella_misma_sigue_siendo_ella(self):
        self.local(local=["x"], claves=(), preferido="local")
        self.assertEqual(motores.estado()["preferido"], "local")

    # --- ponerla en marcha (asegurar) y sus plazos

    def test_asegurar_va_antes_y_su_espera_no_rompe_el_primer_byte(self):
        fake = self.local(local=["a tiempo", {"espera": 1.5, "texto": "tarde"}])
        orden = []

        def asegurar(cancelar=None, plazo=300):
            orden.append(("asegurar", len(fake.de("local"))))
            time.sleep(1.2)      # cargar el modelo tarda más que el primer byte…
            return fake.url_local
        with mock.patch.object(ia_local, "asegurar", asegurar), \
                mock.patch.dict(motores.PRIMER_BYTE_LOCAL, {"grafica": 0.8}):
            r = motores.conversar(HOLA, "charla")
            self.assertEqual(r.texto, "a tiempo")      # …y no cuenta: la respuesta llega bien
            self.assertEqual(orden, [("asegurar", 0)])      # antes de la petición
            with self.assertRaises(motores.SinMotor) as cm:      # pero el primer byte sí manda en la respuesta
                motores.conversar(HOLA, "charla")
        self.assertIn("no contesta", cm.exception.texto)

    def test_plazos_propios_segun_donde_va(self):
        for donde, segundos in (("grafica", 120), ("procesador", 600)):
            with tka.servicios_falsos(local=donde):
                ctx = {"limite": time.time() + 10, "limite_local": time.time() + 30}
                s = motores._preparar_local(motores._servicio("local"), "", HOLA, None, ctx)
                self.assertEqual(s["_primer_byte"], segundos)
                self.assertEqual(s["_base"], "http://127.0.0.1:9")
        self.assertEqual(motores.PRIMER_BYTE_LOCAL, {"grafica": 120, "procesador": 600})

    def test_tope_de_la_llamada_es_el_triple(self):
        self.local(local=[{"trozos": ["a"] * 10, "pausa": 0.2}], nvidia=[{"trozos": ["n"] * 10, "pausa": 0.2}],
                   claves=("nvidia",), preferido="local")
        with mock.patch.dict(motores.PAPEL["charla"], {"tope": 1}):
            r = motores.conversar(HOLA, "charla")      # ~2 s: más que el tope del papel, menos que el triple
            self.assertEqual((r.servicio, r.texto, r.cortada), ("local", "a" * 10, False))
            r = motores.conversar(HOLA, "charla", solo="nvidia")      # (NVIDIA sigue con el suyo)
            self.assertTrue(r.cortada)

    def test_cancelar_mientras_se_pone_en_marcha(self):
        self.local(local=["no llega"])

        def asegurar(cancelar=None, plazo=300):
            while not cancelar():
                time.sleep(0.05)
            raise ia_local.Cancelado()
        parar = threading.Event()
        threading.Timer(0.3, parar.set).start()
        t0 = time.time()
        with mock.patch.object(ia_local, "asegurar", asegurar):
            with self.assertRaises(motores.Cancelado):
                motores.conversar(HOLA, "charla", cancelar=parar)
        self.assertLess(time.time() - t0, 1.5)

    # --- fallos

    def test_sin_memoria_texto_tal_cual_y_sigue_con_otro(self):
        fake = self.local(local=["no"], gemini=["de Gemini"], claves=("gemini",), preferido="local")

        def asegurar(cancelar=None, plazo=300):
            raise ia_local.SinMemoria(SIN_MEMORIA)
        avisos = Avisos()
        with mock.patch.object(ia_local, "asegurar", asegurar):
            r = motores.conversar(HOLA, "charla", al_aviso=avisos)
            self.assertEqual(r.servicio, "gemini")
            self.assertEqual(avisos, [("La IA integrada no cabe ahora en la memoria de este PC. Sigo con Gemini.",
                                       "cambio", 0)])
            self.assertEqual(fake.de("local"), [])
            motores.quitar_clave("gemini")      # si era lo único, el error es la causa de verdad, tal cual
            with self.assertRaises(motores.SinMotor) as cm:
                motores.conversar(HOLA, "charla")
            self.assertEqual(cm.exception.texto, SIN_MEMORIA)
            self.assertEqual(cm.exception.motivos["local"][0], "memoria")
            self.assertEqual(motores.probar("local")["por_que"], SIN_MEMORIA)
        self.assertEqual(self.cupos(), {})      # la memoria puede liberarse enseguida: no se aparta

    def test_no_arranca_y_no_instalada(self):
        self.local(local=["no"])
        for error, motivo in ((ia_local.NoArranca(ia_local.TXT_NO_ARRANCA), "no_arranca"),
                              (ia_local.NoInstalada(ia_local.TXT_NO_INSTALADA), "sin_instalar")):
            def asegurar(cancelar=None, plazo=300, error=error):
                raise error
            with mock.patch.object(ia_local, "asegurar", asegurar):
                with self.assertRaises(motores.SinMotor) as cm:
                    motores.conversar(HOLA, "charla")
            self.assertEqual(cm.exception.texto, error.texto)
            self.assertEqual(cm.exception.motivos["local"][0], motivo)

    def test_conexion_rehusada_reintenta_una_vez_y_aparta_un_minuto(self):
        fake = self.local(local=["ya estoy"])
        llamadas = []

        def muerta(cancelar=None, plazo=300):
            llamadas.append(1)
            return "http://127.0.0.1:1"      # (ahí no escucha nadie: rehúsa)
        with mock.patch.object(ia_local, "asegurar", muerta):
            with self.assertRaises(motores.SinMotor) as cm:
                motores.conversar(HOLA, "charla")
        self.assertEqual(len(llamadas), 2)      # se pone en marcha otra vez y se repite UNA vez
        self.assertEqual(cm.exception.texto, "La IA integrada no contesta: prueba otra vez en un momento.")
        (k, v), = self.cupos().items()
        self.assertEqual(v["motivo"], "red")
        from datetime import datetime
        self.assertAlmostEqual(datetime.fromisoformat(v["hasta"]).timestamp() - time.time(), 60, delta=5)
        e = motores.estado()["servicios"]["local"]
        self.assertEqual((e["listo"], e["por_que"]), (False, "No contesta: prueba otra vez en un momento."))
        with mock.patch.object(ia_local, "asegurar", muerta):      # apartada: ni se intenta
            with self.assertRaises(motores.SinMotor):
                motores.conversar(HOLA, "charla")
        self.assertEqual(len(llamadas), 2)
        self.assertEqual(fake.de("local"), [])
        self.assertTrue(motores.probar("local")["ok"])      # «Probar» bien la suelta
        self.assertTrue(motores.estado()["servicios"]["local"]["listo"])

    def test_conexion_rehusada_y_al_reintentar_contesta(self):
        fake = self.local(local=["a la segunda"])
        bases = ["http://127.0.0.1:1", fake.url_local]

        def asegurar(cancelar=None, plazo=300):
            return bases.pop(0)
        with mock.patch.object(ia_local, "asegurar", asegurar):
            self.assertEqual(motores.conversar(HOLA, "charla").texto, "a la segunda")
        self.assertEqual(bases, [])
        self.assertEqual(self.cupos(), {})

    def test_404_y_503(self):
        self.local(local=[{"status": 404}])
        with self.assertRaises(motores.SinMotor) as cm:
            motores.conversar(HOLA, "charla")
        self.assertEqual(cm.exception.texto, ia_local.TXT_SIN_MODELO)
        self.assertEqual(motores.estado()["servicios"]["local"]["por_que"], "No está instalada del todo: pulsa Instalar.")
        (v,) = self.cupos().values()
        from datetime import datetime
        self.assertLessEqual(datetime.fromisoformat(v["hasta"]).timestamp() - time.time(), 61)
        motores._olvidar(disco=True)
        self.local(local=[{"status": 503}], gemini=["de Gemini"], claves=("gemini",), preferido="local")
        avisos = Avisos()
        r = motores.conversar(HOLA, "charla", al_aviso=avisos)
        self.assertEqual(r.servicio, "gemini")
        self.assertEqual(avisos.de("cambio")[0][0], "La IA integrada está ocupada con otra consulta. Sigo con Gemini.")
        self.assertEqual(self.cupos(), {})

    def test_demasiado_largo_se_salta(self):
        fake = self.local(local=["cabe justo"], gemini=["de Gemini"], claves=("gemini",), preferido="local")
        justo = "x" * (3 * (24576 - 1500) - 4)      # con «hola»: 23.076 tokens estimados, lo máximo que cabe
        r = motores.conversar(HOLA, "charla", justo)
        self.assertEqual(r.servicio, "local")
        self.assertEqual(fake.de("local")[0]["cuerpo"]["options"]["num_predict"], 1500)      # lo que queda, no 3000
        self.assertTrue(motores.cabe_en_ia_integrada(HOLA, justo))
        self.assertFalse(motores.cabe_en_ia_integrada(HOLA, justo + "x"))
        avisos = Avisos()
        with mock.patch.object(ia_local, "asegurar", side_effect=AssertionError("no se arranca para nada")):
            r = motores.conversar(HOLA, "charla", justo + "x", al_aviso=avisos)
        self.assertEqual(r.servicio, "gemini")
        self.assertEqual(len(fake.de("local")), 1)
        self.assertEqual(avisos.de("cambio")[0][0], "Esto es demasiado largo para la IA integrada. Sigo con Gemini.")
        motores.quitar_clave("gemini")
        with self.assertRaises(motores.SinMotor) as cm:
            motores.conversar(HOLA, "charla", justo + "x")
        self.assertEqual(cm.exception.texto, "Es demasiado largo para la IA integrada.")

    def test_largo_tras_ponerla_en_marcha_en_el_procesador(self):
        # antes de cargar cabía (gráfica, 24.576); la guardia la ha mandado al procesador (16.384): ya no cabe
        fake = self.local(local=["no"])
        cargada = []

        def asegurar(cancelar=None, plazo=300):
            cargada.append(1)
            return fake.url_local
        with mock.patch.object(ia_local, "asegurar", asegurar), \
                mock.patch.object(ia_local, "opciones", lambda: dict(tka.LOCAL_DONDE["procesador" if cargada else "grafica"][0])):
            with self.assertRaises(motores.SinMotor) as cm:
                motores.conversar(HOLA, "charla", "x" * 60000)
        self.assertEqual(cm.exception.texto, "Es demasiado largo para la IA integrada.")
        self.assertEqual(fake.de("local"), [])

    def test_num_predict_no_pasa_del_contexto_en_procesador(self):
        fake = self.local(local=["código"], donde="procesador")
        motores.conversar(HOLA, "escritor", "y" * 18000)      # 6.002 tokens de entrada: quedan 10.382 (no 12.000)
        self.assertEqual(fake.de("local")[0]["cuerpo"]["options"]["num_predict"], 16384 - 6002)

    def test_con_imagen_se_salta(self):
        fake = self.local(local=["no veo"], gemini=["veo un escritorio"], claves=("gemini",), preferido="local")
        r = motores.conversar(HOLA, "charla", imagen=(tka.png_falso(), "image/png"))
        self.assertEqual(r.servicio, "gemini")
        self.assertEqual(fake.de("local"), [])
        self.assertNotIn("local", [c["servicio"] for c in motores.candidatos("charla", imagen=True)])
        motores.quitar_clave("gemini")
        with self.assertRaises(motores.SinMotor) as cm:
            motores.conversar(HOLA, "charla", imagen=(tka.png_falso(), "image/png"))
        self.assertEqual(cm.exception.motivo, "imagen")

    def test_no_gasta_contador_ni_cupo_ni_ritmo(self):
        fake = self.local(local=["a", "b", "c", "d"])
        motores.usar("local", True)      # (escribe su entrada en el archivo de claves)
        poner_conf(**{"IA integrada": {"rpm": 1, "max_dia": 1}})
        ai._use.clear()
        ai._usage_file().write_text(json.dumps({"dia": ai._today(), "por_modelo": {"otro": 5000}, "total": 5000}),
                                    encoding="utf-8")      # el contador de las claves, gastado de sobra
        esperas = []
        with mock.patch.object(motores, "_dormir", lambda s, c: esperas.append(s)):
            for papel in ("charla", "agente", "escritor"):
                self.assertEqual(motores.conversar(HOLA, papel).consultas, 0)
        self.assertEqual(esperas, [0.0, 0.0, 0.0])      # sin ritmo por minuto
        self.assertEqual(ai.usage()["total"], 5000)      # no ha sumado nada
        self.assertEqual(len(fake.de("local")), 3)
        lineas = (motores._datos() / "asistente" / "tokens.jsonl").read_text(encoding="utf-8").splitlines()
        ultima = json.loads(lineas[-1])      # sí se apunta en el registro de uso (para ver tiempos)
        self.assertEqual((ultima["servicio"], ultima["modelo"], ultima["papel"]), ("local", LOCAL_MODELO, "escritor"))
        self.assertIn("segundos", ultima)

    def test_nunca_por_un_proxy_y_solo_a_este_pc(self):
        proxy = Crudo(nvidia=[Crudo.sse([{"choices": [{"index": 0, "delta": {"content": "por el proxy"},
                                                        "finish_reason": "stop"}]}], done=True)])
        self.addCleanup(proxy.close)
        fake = self.local(local=["directa"])
        px = f"http://127.0.0.1:{proxy.puerto}"
        with mock.patch.dict(os.environ, {"http_proxy": px, "HTTP_PROXY": px, "no_proxy": "", "NO_PROXY": ""}), \
                mock.patch.object(motores, "PERMITIR_HTTP_LOCAL", False):
            self.assertEqual(motores.conversar(HOLA, "charla").texto, "directa")
        self.assertEqual(proxy.seen, [])
        for fuera in ("http://192.0.2.10:8792", "https://127.0.0.1:8792"):      # nunca fuera de este PC ni otra cosa
            with mock.patch.object(ia_local, "asegurar", lambda cancelar=None, plazo=300, f=fuera: f):
                with self.assertRaises(motores.SinMotor):
                    motores.conversar(HOLA, "charla")
        self.assertEqual(len(fake.de("local")), 1)

    # --- Ajustes: probar, claves, usar, estado

    def test_probar_local(self):
        self.local(local=["listo"])
        r = motores.probar("local")
        self.assertEqual({k: r[k] for k in ("ok", "modelo", "por_que")}, {"ok": True, "modelo": "Nemotron 3.5 Bolt",
                                                                          "por_que": ""})
        self.assertIsInstance(r["segundos"], float)
        plazo = tka.ia_local_falsa.llamadas[-1]["plazo"]
        self.assertTrue(170 < plazo <= 180, plazo)      # tope de 180 s, ponerla en marcha incluido
        motores.usar("local", False)
        self.assertEqual(motores.probar("local")["por_que"], "Ha dado un error: prueba otra vez en un momento.")
        with mock.patch.object(ia_local, "instalada", lambda: False):      # sin instalar
            r = motores.probar("local")
        self.assertEqual((r["ok"], r["modelo"], r["por_que"]), (False, "", "Sin instalar."))

    def test_claves_y_usar(self):
        with tka.servicios_falsos(gemini=GEMINI, local=True) as ruta:
            for f, args in ((motores.guardar_clave, ("local", "clave-de-prueba-0000000000")),
                            (motores.quitar_clave, ("local",))):
                with self.assertRaises(ValueError) as cm:
                    f(*args)
                self.assertEqual(str(cm.exception), "La IA integrada no lleva clave.")
            self.assertTrue(motores.estado()["servicios"]["local"]["usar"])      # encendida mientras no se apague
            motores.usar("local", False)
            data = json.loads(ruta.read_text(encoding="utf-8"))
            (entrada,) = [e for e in data["servicios"] if e["name"] == "IA integrada"]
            self.assertEqual((entrada["asistente"], entrada["on"], entrada["key"], entrada["vision"]), (False, False, "", False))
            self.assertTrue(entrada["url"].startswith("http://127.0.0.1:") and entrada["url"].endswith("/v1"))
            self.assertEqual([e["key"] for e in data["servicios"] if e["name"] == "Gemini"], [GEMINI])      # lo demás, igual
            self.assertNotIn("local", [c["servicio"] for c in motores.candidatos("charla")])
            e = motores.estado()["servicios"]["local"]
            self.assertEqual((e["usar"], e["listo"], e["por_que"]), (False, False, "Apagada: pulsa «Usar este motor»."))
            motores.usar("local", True)
            self.assertIn("local", [c["servicio"] for c in motores.candidatos("charla")])
            motores.poner_preferido("local")
            self.assertEqual(json.loads(ruta.read_text(encoding="utf-8"))["preferido"], "local")

    def test_apagada_y_sola(self):
        self.local(local=["no"])
        motores.usar("local", False)
        with self.assertRaises(motores.SinMotor) as cm:
            motores.conversar(HOLA, "charla")
        self.assertFalse(cm.exception.sin_claves)
        self.assertEqual(cm.exception.texto, "La IA integrada está apagada en Ajustes.")

    def test_estado_forma_nueva(self):
        self.local(local=[], gemini=[], claves=("gemini",))
        e = motores.estado()
        # (vista: estado() dice también si hay un motor que ve imágenes para mirar ventanas)
        self.assertEqual(set(e), {"roto", "hay_motor", "preferido", "en_uso", "servicios", "uso", "ia_local", "buscador",
                                  "vision"})
        self.assertEqual(set(e["servicios"]), {"gemini", "nvidia", "local"})
        self.assertEqual(e["servicios"]["local"], {"puesta": True, "final": "", "usar": True, "listo": True, "por_que": ""})
        self.assertEqual(e["ia_local"]["fase"], "lista")
        self.assertEqual(e["ia_local"]["donde"], "grafica")
        self.assertEqual(e["en_uso"], "gemini")      # con clave, la integrada es la reserva
        self.assertEqual(e["uso"]["tope"], 1500)
        motores.quitar_clave("gemini")
        with mock.patch.object(ia_local, "instalada", lambda: False), \
                mock.patch.object(ia_local, "estado", ESTADO_DE_VERDAD):
            # sin instalar: la clave «ia_local» sigue ahí (lo que enseña Ajustes)
            e = motores.estado()
            self.assertFalse(e["hay_motor"])
            self.assertFalse(e["ia_local"]["instalada"])
            self.assertIn(e["ia_local"]["fase"], ("nada", "error"))
        self.assertEqual(motores.NOMBRES["local"], "IA integrada")
        self.assertEqual(motores.etiqueta("local", LOCAL_MODELO), "IA integrada · Nemotron 3.5 Bolt")

    def test_archivo_de_claves_viejo_sigue_valiendo(self):
        fake = tka.FakeMotor(gemini=["de Gemini"], local=["de la integrada"])
        self.addCleanup(fake.close)
        with tka.servicios_falsos(fake=fake, local=True) as ruta:
            viejo = {"_ayuda": "de antes", "servicios": [
                {"name": "Ollama (en este ordenador)", "on": False, "url": "http://127.0.0.1:11434/v1", "key": "", "model": ""},
                {"name": "Gemini", "on": True, "vision": True, "url": fake.url_gemini, "key": GEMINI, "model": "", "rpm": 0},
                {"name": "NVIDIA", "on": False, "vision": True, "url": "https://integrate.api.nvidia.com/v1", "key": "",
                 "model": "nvidia/nemotron-3.5-super-vl-120b-a12b"}]}      # sin «preferido» ni entrada de la integrada
            ruta.write_text(json.dumps(viejo), encoding="utf-8")
            e = motores.estado()
            self.assertEqual((e["preferido"], e["en_uso"]), ("nvidia", "gemini"))
            self.assertTrue(e["servicios"]["local"]["listo"])
            self.assertEqual(motores.conversar(HOLA, "charla").servicio, "gemini")
            motores.guardar_clave("nvidia", "nvapi-" + "c" * 30)      # escribir no añade nada que no se haya pedido
            nombres = [s["name"] for s in json.loads(ruta.read_text(encoding="utf-8"))["servicios"]]
            self.assertEqual(nombres, ["Ollama (en este ordenador)", "Gemini", "NVIDIA"])
            # una entrada «IA integrada» como la del motor de prácticas (on: False, sin «asistente») no la apaga aquí
            data = json.loads(ruta.read_text(encoding="utf-8"))
            data["servicios"].append({"name": "IA integrada", "on": False, "vision": False,
                                      "url": "http://127.0.0.1:8792/v1", "key": "", "model": "", "rpm": 0})
            ruta.write_text(json.dumps(data), encoding="utf-8")
            self.assertTrue(motores.estado()["servicios"]["local"]["usar"])
            self.assertIn("local", [c["servicio"] for c in motores.candidatos("charla")])

    def test_no_depende_de_la_entrada_del_motor_de_practicas(self):
        sin = {**ai.DEFAULT, "servicios": [d for d in ai.DEFAULT["servicios"] if d["name"] != "IA integrada"]}
        con = {**ai.DEFAULT, "servicios": sin["servicios"] + [
            {"name": "IA integrada", "on": False, "vision": False, "url": "http://127.0.0.1:8792/v1", "key": "", "model": ""}]}
        for fabrica in (sin, con):
            with mock.patch.object(ai, "DEFAULT", fabrica), tka.servicios_falsos(local=True) as ruta:
                self.assertTrue(motores.estado()["servicios"]["local"]["usar"])
                motores.usar("local", False)
                (entrada,) = [e for e in json.loads(ruta.read_text(encoding="utf-8"))["servicios"]
                              if e["name"] == "IA integrada"]
                self.assertIs(entrada["asistente"], False)
                self.assertIs(entrada["on"], False)      # el motor de prácticas no la enciende nunca por esto
                self.assertEqual(motores.modelos("local", "agente"), [LOCAL_MODELO])
                self.assertEqual(motores.modelos("local", "agente", reserva=True), [])
                self.assertEqual(motores.modelos("local", "charla", imagen=True), [])

    # --- el banco con la IA integrada (siempre con dobles)

    def test_banco_servicio_local_sin_instalar_lo_dice_y_sale_bien(self):
        import tempfile
        import bench_asistente as bench
        carpeta = Path(tempfile.mkdtemp(dir=testkit.TMP)) / "pruebas_respuestas"
        dicho = []
        with tka.servicios_falsos(), mock.patch.object(bench, "CARPETA", carpeta), \
                mock.patch("builtins.print", lambda *a, **k: dicho.append(" ".join(map(str, a)))):
            self.assertEqual(bench.main(["--servicio", "local"]), 0)
        self.assertIn("no está instalada", " ".join(dicho))
        self.assertFalse(carpeta.exists())      # no ha medido ni escrito nada

    def test_banco_fila_de_la_integrada_dice_donde(self):
        import tempfile
        import bench_asistente as bench
        carpeta = Path(tempfile.mkdtemp(dir=testkit.TMP)) / "pruebas_respuestas"
        carpeta.mkdir(parents=True)
        for donde in ("grafica", "procesador"):
            (carpeta / f"nemotron-3.5-bolt_e2b-{donde}.json").write_text(json.dumps({
                "servicio": "local", "modelo": LOCAL_MODELO, "fecha": "2026-12-24T10:00:00", "donde": donde,
                "contexto": 24576, "json_primera": None, "json_normalizado": None, "codigo_sin_errores": {},
                "casos": {}}), encoding="utf-8")
        with tka.servicios_falsos():
            resumen = bench.escribir_resumen(carpeta).read_text(encoding="utf-8")
        self.assertIn("| IA integrada (en gráfica) | nemotron-3.5-bolt:e2b | 2026-12-24 |", resumen)
        self.assertIn("| IA integrada (en procesador) | nemotron-3.5-bolt:e2b | 2026-12-24 |", resumen)
        with tka.servicios_falsos(local="procesador"):
            self.assertEqual(bench._donde_local(), {"donde": "procesador", "contexto": 16384})

    def test_banco_mide_la_integrada_con_dobles(self):
        import tempfile
        import bench_asistente as bench
        carpeta = Path(tempfile.mkdtemp(dir=testkit.TMP)) / "pruebas_respuestas"
        fake = self.local(local=["RAID 0 reparte los datos entre discos (más rápido, sin copia) y RAID 1 los copia "
                                 "en espejo (si un disco falla, no se pierde nada)."])
        import contextlib
        import io
        with mock.patch.object(bench, "CARPETA", carpeta), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(bench.main(["--servicio", "local", "--casos", "A"]), 0)
        (archivo,) = carpeta.glob("*.json")
        r = json.loads(archivo.read_text(encoding="utf-8"))
        self.assertEqual((r["servicio"], r["modelo"], r["donde"], r["contexto"]), ("local", LOCAL_MODELO, "grafica", 24576))
        self.assertEqual(r["casos"]["A"]["estado"], "hecho")
        self.assertEqual(archivo.name, "nemotron-3.5-bolt_e2b-grafica.json")
        self.assertIn("| IA integrada (en gráfica) |", (carpeta / "RESUMEN.md").read_text(encoding="utf-8"))
        self.assertEqual(len(fake.de("local")), 1)


if __name__ == "__main__":
    unittest.main()


class BarreraImagenesPC(Base):
    """(PC-2) Mientras `ai.NO_IMAGES` está puesto, ninguna imagen sale hacia la IA: ni se llama al servicio."""

    def test_no_images_para_la_imagen_antes_de_la_red(self):
        fake = self.motor(gemini=["veo"])
        ai.NO_IMAGES.set()
        self.addCleanup(ai.NO_IMAGES.clear)
        with self.assertRaises(motores.SinMotor) as cm:
            motores.conversar(HOLA, "charla", "Sistema", imagen=(tka.png_falso(), "image/png"))
        self.assertEqual((cm.exception.motivo, cm.exception.texto), ("imagen_bloqueada", "No mando imágenes de tu ordenador."))
        self.assertEqual(fake.seen, [])
        r = motores.conversar(HOLA, "charla", "Sistema")      # (sin imagen, todo sigue igual)
        self.assertEqual(r.texto, "veo")

    def test_sin_no_images_la_imagen_sale(self):
        fake = self.motor(gemini=["veo un escritorio"])
        ai.NO_IMAGES.clear()
        r = motores.conversar(HOLA, "charla", "Sistema", imagen=(tka.png_falso(), "image/png"))
        self.assertEqual(r.texto, "veo un escritorio")
        self.assertEqual(len(fake.seen), 1)

    def test_se_mira_el_modulo_cargado_sin_cargar_nada(self):
        import sys
        marca = threading.Event()
        marca.set()
        falso = type("AiFalso", (), {"NO_IMAGES": marca})()
        with mock.patch.dict(sys.modules, {"ai": falso}):
            self.assertTrue(motores._imagenes_vedadas())
        rota = type("AiRoto", (), {"NO_IMAGES": object()})()      # (si no se puede saber, ninguna imagen sale)
        with mock.patch.dict(sys.modules, {"ai": rota}):
            self.assertTrue(motores._imagenes_vedadas())
        sin = type("SinMarca", (), {})()
        with mock.patch.dict(sys.modules, {"ai": sin}):
            self.assertFalse(motores._imagenes_vedadas())


# ================================================================ (vista) la foto de UNA ventana: la única excepción
# CONTRATO-VISTA §3.5 y §6. Las fotos son de mentira (testkit_pc.foto_falsa: bytes generados en la prueba) y el servicio
# es el FakeMotor de 127.0.0.1, o `_pedir` cambiado por un doble que revienta: nada sale a la red.

import base64 as _b64
import re as _re
import sys as _sys

import testkit_pc
import pc_base
import pc_ventanas

FOTO_DATOS = b"\xff\xd8\xff\xe0" + b"FOTO-DE-PRUEBA-M2" * 16
PREG = [{"role": "user", "content": "PREGUNTA (es un dato) ¿Qué icono amplía?\nMARCAS: de 1 a 1."}]


class _Revienta:
    def __init__(self):
        self.llamadas = 0

    def __call__(self, *a, **k):
        self.llamadas += 1
        raise AssertionError("no se tenía que llamar a la red")


def vista_encendida(prueba):
    """(RONDA 2, G.4) «Mirar una ventana» está apagado de fábrica (pc_base.vista_encendida): estas pruebas lo encienden."""
    p = mock.patch.dict(os.environ, {"SCRIPTS_ASIX_VISTA": "1"})
    p.start()
    prueba.addCleanup(p.stop)


class VistaBase(Base):
    def setUp(self):
        super().setUp()
        vista_encendida(self)
        p = mock.patch.object(pc_ventanas, "pantalla_ajena", lambda: False, create=True)     # (la pantalla es nuestra)
        p.start()
        self.addCleanup(p.stop)

    def foto(self, **k):
        k.setdefault("motor", "gemini")
        return testkit_pc.foto_falsa(**k)

    def no_imagenes(self):
        ai.NO_IMAGES.set()          # (la propia captura de la pieza lo enciende: el camino de la foto no lo mira)
        self.addCleanup(ai.NO_IMAGES.clear)


class VistaBarrera(VistaBase):
    def test_m1_imagen_sigue_cerrada_con_no_images(self):
        self.motor(gemini=["no"])
        doble = _Revienta()
        falso = type("AiFalso", (), {"NO_IMAGES": threading.Event()})()
        falso.NO_IMAGES.set()
        with mock.patch.object(motores, "_pedir", doble), mock.patch.dict(_sys.modules, {"ai": falso}):
            with self.assertRaises(motores.SinMotor) as cm:
                motores.conversar(HOLA, "charla", "Sistema", imagen=(tka.png_falso(), "image/png"))
        self.assertEqual((cm.exception.motivo, cm.exception.texto), ("imagen_bloqueada", "No mando imágenes de tu ordenador."))
        self.assertEqual(doble.llamadas, 0)

    def test_m2_la_foto_sale_una_vez_y_solo_a_su_motor(self):
        fake = self.motor(gemini=['{"veo": "una lupa", "marca": 1}'], nvidia=["no"], preferido="nvidia")
        self.no_imagenes()
        foto = self.foto(datos=FOTO_DATOS)
        self.assertTrue(foto.vale("gemini"))
        r = motores.conversar(PREG, "charla", "Sistema de vista", json=True, foto=foto, max_tokens=200)
        self.assertEqual((r.texto, r.servicio), ('{"veo": "una lupa", "marca": 1}', "gemini"))
        self.assertEqual(len(fake.seen), 1)
        p = fake.seen[0]
        self.assertEqual(p["servicio"], "gemini")
        self.assertEqual(p["cabeceras"].get("Authorization"), "Bearer " + GEMINI)
        partes = [c for m in p["cuerpo"]["messages"] if isinstance(m.get("content"), list) for c in m["content"]]
        imagenes = [c for c in partes if c.get("type") == "image_url"]
        self.assertEqual(len(imagenes), 1)
        self.assertEqual(json.dumps(p["cuerpo"]).count("data:image"), 1)
        url = imagenes[0]["image_url"]["url"]
        self.assertEqual(url, "data:image/jpeg;base64," + _b64.b64encode(FOTO_DATOS).decode())
        self.assertFalse(foto.vale("gemini"))
        self.assertEqual(foto.sacar(), b"")
        self.assertTrue(ai.NO_IMAGES.is_set())          # (no la apaga)

    def test_m3_lo_que_no_es_una_foto_buena(self):
        self.motor(gemini=["no"], nvidia=["no"])
        doble = _Revienta()

        class Hija(pc_base.FotoVentana):
            __slots__ = ()

        class Parecida:
            motor, mime, id = "gemini", "image/jpeg", "f1"

            def vale(self, servicio):
                return True

            def sacar(self):
                return FOTO_DATOS

            def tirar(self):
                pass

        sacada = self.foto()
        sacada.sacar()
        tirada = self.foto()
        tirada.tirar()
        vieja = self.foto()
        tocada = self.foto()
        try:
            object.__setattr__(tocada, "_sello", "0" * 64)
        except Exception:  # noqa: BLE001
            tocada = None
        try:
            hija = Hija(FOTO_DATOS, app_id="org.ejemplo.Dibujo", app="Dibujo", motor="gemini", ventana="v1", marcas=())
        except Exception:  # noqa: BLE001
            hija = None
        casos = {"dict": {"datos": FOTO_DATOS, "motor": "gemini"}, "parecida": Parecida(), "bytes": FOTO_DATOS,
                 "sacada": sacada, "tirada": tirada, "tocada": tocada, "hija": hija}
        with mock.patch.object(motores, "_pedir", doble):
            for nombre, foto in casos.items():
                if foto is None:
                    continue
                with self.subTest(nombre):
                    with self.assertRaises(motores.SinMotor) as cm:
                        motores.conversar(PREG, "charla", "S", foto=foto)
                    self.assertEqual(cm.exception.motivo, "imagen_bloqueada")
            with mock.patch.object(pc_base, "_reloj", lambda: vieja.creada + pc_base.FOTO_VIDA + 1):
                with self.assertRaises(motores.SinMotor):
                    motores.conversar(PREG, "charla", "S", foto=vieja)
            with self.assertRaises(ValueError):
                motores.conversar(PREG, "charla", "S", foto=self.foto(), imagen=(tka.png_falso(), "image/png"))
            with mock.patch.object(pc_ventanas, "pantalla_ajena", lambda: True, create=True):
                with self.assertRaises(motores.SinMotor):
                    motores.conversar(PREG, "charla", "S", foto=self.foto())
        self.assertEqual(doble.llamadas, 0)

    def test_m3_sin_plan_b_y_motor_que_no_ve(self):
        doble = _Revienta()
        self.motor(nvidia=["no"], gemini=["no"], claves=("nvidia",))          # (sin clave de Gemini)
        with mock.patch.object(motores, "_pedir", doble):
            with self.assertRaises(motores.SinMotor) as cm:
                motores.conversar(PREG, "charla", "S", foto=self.foto(motor="gemini"))
            self.assertEqual(cm.exception.motivo, "sin_vision")
            poner_conf(NVIDIA={"model": "nvidia/nemotron-sin-vista"})
            motores._olvidar()
            with self.assertRaises(motores.SinMotor) as cm:
                motores.conversar(PREG, "charla", "S", foto=self.foto(motor="nvidia"))
            self.assertEqual(cm.exception.motivo, "sin_vision")
        self.assertEqual(doble.llamadas, 0)

    def test_m3_un_modelo_que_no_ve_nunca_aunque_lo_den_las_listas(self):
        # (aunque `modelos` diera uno que no ve, la foto no va a él)
        doble = _Revienta()
        self.motor(nvidia=["no"], claves=("nvidia",))
        with mock.patch.object(motores, "modelos", lambda serv, papel, imagen=False, reserva=False, data=None:
                               ["nvidia/nemotron-sin-vista"]), mock.patch.object(motores, "_pedir", doble):
            with self.assertRaises(motores.SinMotor) as cm:
                motores.conversar(PREG, "charla", "S", foto=self.foto(motor="nvidia"))
        self.assertEqual(cm.exception.motivo, "sin_vision")
        self.assertEqual(doble.llamadas, 0)

    def test_m3_un_fallo_no_prueba_otro_motor(self):
        fake = self.motor(gemini=[{"status": 500}], nvidia=["no tenía que llegar"])
        foto = self.foto()
        with self.assertRaises(motores.SinMotor) as cm:
            motores.conversar(PREG, "charla", "S", foto=foto)
        self.assertEqual([p["servicio"] for p in fake.seen], ["gemini"])
        self.assertIs(cm.exception.foto_salida, True)          # (ya había salido: el panel lo dirá)
        self.assertFalse(foto.vale("gemini"))

    def test_m3_la_ia_integrada_nunca(self):
        with self.assertRaises(ValueError):
            testkit_pc.foto_falsa(motor="local")
        foto = self.foto()
        self.assertFalse(foto.vale("local"))
        doble = _Revienta()
        with tka.servicios_falsos(), mock.patch.object(motores, "_pedir", doble):          # (sin claves: nadie)
            with self.assertRaises(motores.SinMotor) as cm:
                motores.conversar(PREG, "charla", "S", foto=foto)
            self.assertEqual(cm.exception.motivo, "sin_vision")
        self.assertIs(cm.exception.foto_salida, False)
        self.assertEqual(doble.llamadas, 0)
        self.assertFalse(foto.vale("gemini"))          # (aunque no haya salido, ya no vale)


class VistaRemate(VistaBase):
    """(remate) Un error DESPUÉS de mandar la foto (Parar, la red, otro) lo dice siempre, para el panel; y el
    interruptor se mira otra vez justo antes de mandarla, tras esperar el cupo."""

    def test_cualquier_error_tras_salir_lleva_foto_salida(self):
        self.motor(gemini=["no tenía que llegar"])
        for error in (motores.Cancelado, OSError, RuntimeError):
            foto = self.foto()
            salieron = []

            def una_peticion(*a, error=error, **k):
                salieron.append(a[6][0])          # (la imagen ya va en la petición)
                raise error()
            with mock.patch.object(motores, "_una_peticion", una_peticion):
                with self.assertRaises(error) as cm:
                    motores.conversar(PREG, "charla", "S", foto=foto)
            self.assertEqual(len(salieron), 1, error)
            self.assertIs(getattr(cm.exception, "foto_salida", None), True, error)
            self.assertFalse(foto.vale("gemini"))

    def test_el_interruptor_se_mira_tras_esperar_el_cupo(self):
        fake = self.motor(gemini=['{"veo": "x", "marca": 0}'])
        encendido = {"si": True}
        foto = self.foto()
        with mock.patch.object(motores, "_turno", lambda s: 5.0), \
                mock.patch.object(motores, "_dormir", lambda seg, cancelar: encendido.update(si=False)):
            with self.assertRaises(motores.SinMotor) as cm:
                motores.conversar(PREG, "charla", "S", foto=foto, seguir=lambda: encendido["si"])
        self.assertEqual(fake.seen, [])
        self.assertIs(cm.exception.foto_salida, False)
        self.assertFalse(foto.vale("gemini"))
        foto = self.foto()                           # (encendido: sale)
        r = motores.conversar(PREG, "charla", "S", foto=foto, seguir=lambda: True)
        self.assertEqual(len(fake.seen), 1)
        self.assertEqual(r.servicio, "gemini")


class VistaCodigo(unittest.TestCase):
    """M-4: lectura del código fuente. La foto solo tiene una puerta y está a la vista."""

    COMENTARIO = "# EXCEPCIÓN DE LA BARRERA DE IMÁGENES (vista):"

    def fuentes(self):
        base = os.path.dirname(os.path.abspath(motores.__file__))
        for n in sorted(os.listdir(base)):
            if n.endswith(".py") and not n.startswith(("tests_", "testkit")) and n != "testkit.py":
                with open(os.path.join(base, n), encoding="utf-8") as f:
                    yield n, f.read()

    def test_m4_una_sola_puerta(self):
        con_foto, sacar, image_url, comentario = [], [], [], []
        for n, texto in self.fuentes():
            for m in _re.finditer(r"conversar\(", texto):
                trozo, nivel, i = "", 0, m.end() - 1
                for i in range(m.end() - 1, min(len(texto), m.end() + 2000)):
                    c = texto[i]
                    nivel += c == "("
                    nivel -= c == ")"
                    if nivel == 0:
                        break
                trozo = texto[m.end():i]
                if _re.search(r"\bfoto\s*=", trozo) and not texto[max(0, m.start() - 4):m.start()].endswith("def "):
                    con_foto.append(n)
            if _re.search(r"\.\s*sacar\s*\(\s*\)", _codigo(texto)):          # (la de la foto no lleva datos: pc_docs tiene otra)
                sacar.append(n)
            for m in _re.finditer(r'"image_url"', texto):
                image_url.append((n, _funcion(texto, m.start())))
            comentario += [(n, _funcion(texto, m.start())) for m in _re.finditer(_re.escape(self.COMENTARIO), texto)]
        self.assertEqual(con_foto, ["herramientas.py"])
        self.assertEqual(sorted(set(sacar)), ["motores.py"])
        self.assertTrue(image_url)
        # (ai.py y eyes.py son los de las máquinas virtuales, de antes y en NO TOCAR: sus capturas son de la máquina, no
        # de este ordenador. Cualquier otro sitio nuevo hace fallar la prueba.)
        self.assertEqual({x for x in image_url}, {("motores.py", "_cuerpo"), ("ai.py", "_with_image"), ("eyes.py", "_point")})
        self.assertEqual(sorted(comentario), sorted([("herramientas.py", "consultar_foto"), ("motores.py", "_conversar_foto"),
                                                     ("pc_puente.py", "_hacer_mirar")]))


def _codigo(texto):
    """El código sin comentarios y con cada texto (docstrings incluidos) cambiado por TXT."""
    import io
    import tokenize
    out = []
    for t in tokenize.generate_tokens(io.StringIO(texto).readline):
        if t.type == tokenize.COMMENT:
            continue
        out.append("TXT" if t.type in (tokenize.STRING, getattr(tokenize, "FSTRING_MIDDLE", -1)) else t.string)
    return " ".join(out)


def _funcion(texto, pos):
    """El nombre de la función (def) en la que cae esa posición del texto."""
    antes = [m for m in _re.finditer(r"^\s*def (\w+)\(", texto, _re.M) if m.start() < pos]
    return antes[-1].group(1) if antes else ""


class VistaMotorVision(Base):
    def setUp(self):
        super().setUp()
        vista_encendida(self)
        self.doble = _Revienta()
        p = mock.patch.object(motores, "_pedir", self.doble)
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        self.assertEqual(self.doble.llamadas, 0)
        super().tearDown()

    def test_m5_sin_claves(self):
        with tka.servicios_falsos():
            self.assertIsNone(motores.motor_vision())
            self.assertFalse(motores.estado()["vision"])

    def test_m5_gemini_con_clave(self):
        self.motor(gemini=["no"], claves=("gemini",))
        v = motores.motor_vision()
        self.assertEqual((v["servicio"], v["nombre"]), ("gemini", "Gemini"))
        self.assertTrue(v["modelo"])
        self.assertTrue(motores.estado()["vision"])
        self.assertEqual(set(v), {"servicio", "nombre", "modelo"})

    def test_m5_nvidia_sin_vl(self):
        self.motor(nvidia=["no"], claves=("nvidia",))
        self.assertEqual(motores.motor_vision()["servicio"], "nvidia")          # (de fábrica, su modelo grande es -vl-)
        poner_conf(NVIDIA={"model": "nvidia/nemotron-sin-vista"})
        motores._olvidar()
        self.assertIsNone(motores.motor_vision())
        self.assertFalse(motores.estado()["vision"])

    def test_m5_un_candidato_que_no_ve_no_cuenta(self):
        self.motor(nvidia=["no"], claves=("nvidia",))
        with mock.patch.object(motores, "candidatos", lambda papel, imagen=False: [
                {"servicio": "nvidia", "modelo": "nvidia/nemotron-sin-vista", "rapido": False}]):
            self.assertIsNone(motores.motor_vision())

    def test_m5_solo_la_ia_integrada(self):
        with tka.servicios_falsos(), mock.patch.object(motores, "candidatos",
                                                       lambda papel, imagen=False: [{"servicio": "local", "modelo": "m",
                                                                                     "rapido": False}]):
            self.assertIsNone(motores.motor_vision())
