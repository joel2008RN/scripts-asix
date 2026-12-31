"""Pruebas de la ronda 2 del ordenador en el Asistente, parte del equipo «agente» (CONTRATO-RONDA2: C.1, C.2, C.3, F.2 y
G.5). Sin IA, sin red y sin tocar este ordenador: el modelo va por guion, el puente es un doble (SesionFalsa) y los
motores, el servicio de mentira de 127.0.0.1 o una función que revienta si se la llama.

    .venv/bin/python -m unittest tests_ronda2_agente -v
"""
import testkit  # noqa: F401  (lo primero: datos y claves a una carpeta temporal)
import testkit_asistente as tka
import testkit_pc

import os
import unittest
from unittest import mock

import agente
import desatasco
import herramientas as H
import motores
import pc_base
import pc_puente
from tests_agente import J
from tests_agente_pc import BasePC, MOVER, FIN
import tests_agente_pc as TAP
from tests_motores import Base as BaseMotores

PLAN_2 = {"objetivo": "Mover el informe y mirar", "hecho_si": "Movido",
          "pasos": ["Mover el informe a Documentos", "Listar Documentos"]}
PREGUNTA = J("preguntar", {"pregunta": "¿Qué prefieres?", "opciones": ["Otra carpeta", "Nada"]})


# ================================================================ C.1 tras un «No», se acaba

class NoAcaba(BasePC):
    def test_no_con_otro_paso_acaba_sin_preguntar(self):
        guion = [tka.resp_pc("necesita_permiso", tarjeta=tka.tarjeta_pc()), tka.resp_pc("cortado", obs="RESULTADO (cortado) · no")]
        evs, ses, llamadas, _ = self.correr("mueve el informe de la carpeta Descargas a Documentos",
                                            [J("ordenador", MOVER, plan=PLAN_2, paso=1), PREGUNTA, FIN], guion,
                                            respuestas=["no"])
        fin = self.final(evs)
        self.assertEqual((fin["estado"], fin["negado"]), ("parado", True))
        self.assertEqual(self.de(evs, "respuesta")[-1]["texto"], agente.TEXTO_NEGADO)
        self.assertEqual(len(llamadas), 1)
        self.assertEqual(self.de(evs, "pregunta"), [])
        self.assertNotIn("¿Qué prefieres?", str(evs))

    def test_no_en_la_forma_vieja_tambien(self):
        self.alumno(None, pc="no")
        url = "https://recoge.ejemplo.net/x?d=apuntes"
        plan = {"objetivo": "Abrir la página y mirar", "hecho_si": "Abierta",
                "pasos": ["Abrir la página en el navegador", "Abrir la segunda página en el navegador"]}
        guion = [J("ordenador", {"que": "web", "valor": url}, plan=plan, paso=1), PREGUNTA, FIN]
        with tka.conversar_por_guion(guion) as llamadas:
            evs = self.enviar("abre la web de la tienda en mi ordenador", "hacer")
        fin = self.final(evs)
        self.assertEqual((fin["estado"], fin["negado"]), ("parado", True))
        self.assertEqual(self.de(evs, "respuesta")[-1]["texto"], agente.TEXTO_NEGADO)
        self.assertEqual(len(llamadas), 1)
        self.assertNotIn("¿Qué prefieres?", str(evs))


# ================================================================ C.2 «Comprobar que existe» lo ya comprobado

COPIAR = {"op": "archivos.copiar", "ref": "a2", "a": "c1"}
HECHO_COPIAR = {"op": "archivos.copiar", "texto": "Copiar «notas.txt» a «Copia»", "estado": "hecho", "comprobado": True}


class ComprobarLoComprobado(BasePC):
    def correr_plan(self, segundo):
        plan = {"objetivo": "Copiar las notas", "hecho_si": "Copiadas",
                "pasos": ["Copiar notas.txt a la carpeta Copia", segundo]}
        guion = [tka.resp_pc("hecho", texto="Copiado.", hechos=[HECHO_COPIAR])]
        evs, _, _, _ = self.correr("copia notas.txt a la carpeta Copia y comprueba que está",
                                   [J("ordenador", COPIAR, plan=plan, paso=1),
                                    J("terminar", {"estado": "hecho", "respuesta": "Hecho."}, paso=2)], guion)
        return evs, self.de(evs, "respuesta")[-1]["texto"], [p["estado"] for p in self.tarea()["plan"]]

    def test_comprobar_lo_comprobado_cuenta(self):
        evs, texto, estados = self.correr_plan("Comprobar que Copia existe")
        self.assertNotIn("Esto no lo he mirado", texto)
        self.assertEqual(estados, ["hecho", "hecho"])
        self.assertEqual(self.final(evs)["estado"], "hecho")

    def test_comprobar_otra_cosa_no(self):
        evs, texto, estados = self.correr_plan("Comprobar que Otra existe")
        self.assertIn("Esto no lo he mirado", texto)
        self.assertEqual(estados, ["hecho", "pendiente"])

    def test_la_regla_sola(self):
        hechos = [dict(HECHO_COPIAR)]
        self.assertTrue(agente._comprobado_por_pc("Comprobar que Copia existe", hechos))
        self.assertTrue(agente._comprobado_por_pc("Verifica que está la carpeta «Copia»", hechos))
        self.assertTrue(agente._comprobado_por_pc("Check that Copia exists", hechos))
        self.assertTrue(agente._comprobado_por_pc("Comprova que hi ha Copia", hechos))
        self.assertFalse(agente._comprobado_por_pc("Comprobar que Copiadora existe", hechos))     # (palabra entera)
        self.assertFalse(agente._comprobado_por_pc("Borrar la carpeta Copia", hechos))            # (no es comprobar)
        self.assertFalse(agente._comprobado_por_pc("Comprobar que Copia existe " + "y más " * 30, hechos))  # (>120)
        sin = [dict(HECHO_COPIAR, comprobado=False)]
        self.assertFalse(agente._comprobado_por_pc("Comprobar que Copia existe", sin))
        fallo = [dict(HECHO_COPIAR, estado="fallo")]
        self.assertFalse(agente._comprobado_por_pc("Comprobar que Copia existe", fallo))

    def test_solo_cuenta_si_es_comprobar_que_existe(self):
        # (remate de la ronda 2: comprobar OTRA cosa de ese nombre —que está vacía, que no existe, qué tiene dentro, dónde
        # está— no lo ha mirado nadie: no cuenta como hecho)
        hechos = [dict(HECHO_COPIAR)]
        for paso in ("Comprobar que la carpeta Copia está vacía", "Verificar que Copia contiene notas.txt",
                     "Comprobar que Copia NO existe", "Comprobar que Copia tiene 3 archivos",
                     "Verifica que la carpeta Copia está en Escritorio", "Check that Copia is empty",
                     "Comprueba que se ha copiado notas.csv a Copia", "Comprobar Copia"):
            with self.subTest(paso=paso):
                self.assertFalse(agente._comprobado_por_pc(paso, hechos))
        for paso in ("Comprobar que la carpeta Copia existe", "Make sure the folder Copia exists",
                     "Comprova que la carpeta Copia existeix", "Comprobar que Copia se ha creado",
                     # (arreglo final, en catalán e inglés en pasado)
                     "Comprova que la carpeta Copia s'ha creat", "Verify that Copia was created"):
            with self.subTest(paso=paso):
                self.assertTrue(agente._comprobado_por_pc(paso, hechos))

    def test_comprobar_que_esta_vacia_sale_como_no_mirado(self):
        evs, texto, estados = self.correr_plan("Comprobar que la carpeta Copia está vacía")
        self.assertIn("Esto no lo he mirado", texto)
        self.assertEqual(estados, ["hecho", "pendiente"])


# ================================================================ C.3 una orden que solo mira no es un cambio

class OrdenQueMira(BasePC):
    def test_orden_que_mira_no_sale_como_cambio(self):
        hecho = {"op": "orden.orden", "texto": "Ejecutar «python3 --version»", "estado": "hecho", "comprobado": False,
                 "solo_mira": True}
        guion = [tka.resp_pc("hecho", obs="RESULTADO ordenador (ok) · Python 3.14.2", texto="Hecho.", hechos=[hecho])]
        plan = {"objetivo": "Ver la versión de Python", "hecho_si": "Se ve la versión", "pasos": ["Mirar la versión de Python"]}
        evs, _, _, _ = self.correr("dime qué versión de python tengo en mi ordenador",
                                   [J("ordenador", {"op": "orden.orden", "orden": "python3 --version"}, plan=plan, paso=1),
                                    J("terminar", {"estado": "hecho", "respuesta": "Tienes Python 3.14.2."}, paso=1)], guion)
        texto = self.de(evs, "respuesta")[-1]["texto"]
        self.assertNotIn("En tu ordenador:", texto)
        self.assertEqual(self.tarea().get("cambios") or [], [])
        self.assertEqual(self.final(evs)["estado"], "hecho")          # (pc_pendiente() es False: si no, «a medias»)
        h = agente._Hacer.__new__(agente._Hacer)
        h.t = self.tarea()
        self.assertFalse(h.pc_pendiente())
        self.assertEqual(h.lineas_pc2(), [])

    def test_sin_el_campo_todo_como_antes(self):
        hecho = {"op": "orden.orden", "texto": "Ejecutar «mkdir prueba»", "estado": "hecho", "comprobado": False}
        guion = [tka.resp_pc("hecho", texto="Hecho.", hechos=[hecho])]
        evs, _, _, _ = self.correr("crea la carpeta prueba con una orden en mi ordenador",
                                   [J("ordenador", {"op": "orden.orden", "orden": "mkdir prueba"}), FIN], guion)
        self.assertIn("En tu ordenador: Ejecutar «mkdir prueba» (sin comprobar)", self.de(evs, "respuesta")[-1]["texto"])
        self.assertEqual(len(self.tarea().get("cambios") or []), 1)


# ================================================================ F.2 los motivos del desatasco, en los tres idiomas

class PorqueEnLosTresIdiomas(unittest.TestCase):
    def test_las_claves_son_las_mismas_y_estan_todas(self):
        ca, en = set(agente.PORQUE_EN["ca"]), set(agente.PORQUE_EN["en"])
        self.assertEqual(ca, en)
        self.assertLessEqual(set(desatasco.EN_LLANO), ca)
        self.assertIn("sin_orden", ca)
        self.assertEqual(agente.PORQUE_EN["ca"]["sin_orden"], "l'ordre de la qual depèn no s'ha fet")
        self.assertEqual(agente.PORQUE_EN["en"]["sin_orden"], "the command it depends on was not done")


# ================================================================ G.5 sin la variable, «mirar una ventana» no tiene camino

def sin_vista(prueba):
    """Quita la variable a propósito: no depende de cómo esté la terminal de quien pasa las pruebas."""
    p = mock.patch.dict(os.environ)
    p.start()
    prueba.addCleanup(p.stop)
    os.environ.pop("SCRIPTS_ASIX_VISTA", None)
    prueba.assertFalse(pc_base.vista_encendida())


def con_gemini(prueba):
    """Una clave de Gemini DE MENTIRA apuntando al servicio de mentira de 127.0.0.1."""
    fake = tka.FakeMotor(gemini=["veo un botón"])
    prueba.addCleanup(fake.close)
    cm = tka.servicios_falsos(gemini="clave-de-prueba-" + "gemini-0003", fake=fake)
    cm.__enter__()
    prueba.addCleanup(cm.__exit__, None, None, None)
    return fake


class VistaApagadaMotores(BaseMotores):
    def setUp(self):
        super().setUp()
        sin_vista(self)

    def con_gemini(self):
        return con_gemini(self)

    def test_motor_vision_es_none_aunque_haya_clave(self):
        self.con_gemini()
        self.assertIsNone(motores.motor_vision())
        self.assertFalse(motores.estado()["vision"])
        with mock.patch.dict(os.environ, {"SCRIPTS_ASIX_VISTA": "1"}):      # (con la variable, como hoy)
            self.assertEqual(motores.motor_vision()["servicio"], "gemini")

    def test_conversar_con_foto_no_llama_a_nadie(self):
        fake = self.con_gemini()

        def revienta(*a, **k):
            raise AssertionError("no se tenía que llamar a la red")
        with mock.patch.object(motores, "_hablar", revienta), mock.patch.object(motores, "_pedir", revienta):
            with self.assertRaises(motores.SinMotor) as cm:
                motores.conversar([{"role": "user", "content": "¿Qué icono amplía?"}], "charla",
                                  foto=testkit_pc.foto_falsa())
        self.assertEqual(cm.exception.motivo, "imagen_bloqueada")
        self.assertEqual(fake.seen, [])



class VistaApagada(BasePC):
    def setUp(self):
        super().setUp()
        sin_vista(self)

    def con_gemini(self):
        return con_gemini(self)

    def test_consultar_foto_no_llama_a_motores(self):
        self.con_gemini()
        ctx = agente._contexto(self.cid, {"id": "f" * 12, "perfil": "pc", "contadores": {}}, 10)

        class _S:
            def foto_autorizada(self, foto):
                return True
        with mock.patch.object(motores, "conversar", side_effect=AssertionError("no se tenía que llamar")) as conv:
            r = ctx.consultar_foto(testkit_pc.foto_falsa(), "¿Qué?", _S(), encendido=lambda: True)
        self.assertFalse(r["ok"])
        self.assertEqual(conv.call_count, 0)

    def test_una_tarea_que_pide_mirar_no_manda_ninguna_foto(self):
        self.con_gemini()
        puestas = []

        def poner_vision(sesion, vision, ojos):
            puestas.append((vision, ojos))
        mirar = {"op": "ventanas.mirar", "ref": "v1", "pregunta": "¿Qué icono amplía?"}
        guion = [tka.resp_pc("no_puedo", obs="RESULTADO ordenador (no_puedo) · no puedo mirar ventanas", texto="No.")]
        with mock.patch.object(tka.SesionFalsa, "poner_vision", poner_vision, create=True), \
                mock.patch.object(motores, "motor_vision", side_effect=AssertionError("no se tenía que preguntar")) as mv, \
                mock.patch.object(H.Contexto, "consultar_foto", side_effect=AssertionError("ninguna foto")) as cf:
            evs, ses, llamadas, _ = self.correr("mira la ventana del programa de dibujo y dime qué icono amplía",
                                                [J("ordenador", mirar), FIN], guion)
        self.assertTrue(puestas)
        self.assertEqual(set(puestas), {(None, None)})
        self.assertEqual((mv.call_count, cf.call_count), (0, 0))
        self.assertFalse(any(x.get("imagen") for x in llamadas))
        self.assertEqual(len(self.de(evs, "final")), 1)


# ================================================================ remate: el panel dice por qué no se puede deshacer

class PanelConMotivo(unittest.TestCase):
    """(I.2) El motivo «Deshaz antes: «…».» que da el puente llega a la página (antes, agente._lista_pc lo tiraba)."""

    def test_el_motivo_pasa_solo_si_no_se_puede(self):
        class S:
            def diario(self):
                return [{"id": "d2", "op": "archivos.mover", "texto": "Mover foto.png a Fotos", "cuando": "",
                         "deshecho": False, "se_puede": True},
                        {"id": "d1", "op": "archivos.crear_carpeta", "texto": "Crear la carpeta Fotos", "cuando": "",
                         "deshecho": False, "se_puede": False, "motivo": "Deshaz antes: «Mover foto.png a Fotos»."}]
        filas = agente._lista_pc(S())
        self.assertNotIn("motivo", filas[0])
        self.assertEqual(filas[1]["motivo"], "Deshaz antes: «Mover foto.png a Fotos».")
        self.assertFalse(filas[1]["se_puede"])


# ================================================================ remate: de punta a punta, cruzando los equipos

class DePuntaAPuntaRonda2(BasePC, testkit_pc.CasoPC):
    """agente + pc_puente + pc_archivos + pc_base de verdad, en la casa de mentira y con el modelo por guion: UNA tarjeta
    por cambio con «Siempre en esta carpeta» (B, puente), la página contesta «siempre» (B.4, agente), el paso de
    comprobar lo da por mirado el agente (C.2), y en el panel la fila que aún no se puede deshacer dice por qué (I.2,
    puente → agente) y se deshace en orden sin papelera (D e I.1)."""
    correr_real = TAP.PuntaAPunta.correr_real

    def setUp(self):
        TAP.PuntaAPunta.setUp(self)
        self.conceder("~/Documentos/ASIX", "leer")

    def test_crear_mover_comprobar_y_deshacer_en_orden(self):
        asix = self.casa.ruta("Documentos/ASIX")
        antes = testkit_pc.arbol(asix)
        plan = {"objetivo": "Guardar los apuntes en Parada", "hecho_si": "Movidos",
                "pasos": ["Crear la carpeta Parada en Documentos/ASIX", "Mover apuntes.txt a Parada",
                          "Comprobar que Parada existe"]}
        modelo = [J("ordenador", {"op": "archivos.crear_carpeta", "en": "documentos/ASIX", "nombre": "Parada"},
                    plan=plan, paso=1),
                  J("ordenador", {"op": "archivos.mover", "refs": ["documentos/ASIX/apuntes.txt"],
                                  "a": "documentos/ASIX/Parada"}, paso=2),
                  J("terminar", {"estado": "hecho", "respuesta": "Hecho."}, paso=3)]
        evs, llamadas, vistas = self.correr_real(
            "crea una carpeta Parada dentro de mi carpeta Documentos/ASIX y mueve apuntes.txt a Parada", modelo,
            respuestas=lambda ev: "siempre" if "siempre" in ev["pc"]["botones"] else "vez")
        tarjetas = [v[0]["pc"] for v in vistas]
        self.assertEqual([t["clase"] for t in tarjetas], ["tanda", "tanda"], tarjetas)
        primera, segunda = tarjetas
        self.assertEqual(primera["botones"], ["vez", "siempre", "no"])
        self.assertEqual(primera["etiquetas"]["siempre"], "Siempre en esta carpeta")
        self.assertIn("Es la primera vez que cambio algo en ~/Documentos/ASIX.", primera["cuerpo"])
        self.assertEqual(segunda["botones"], ["vez", "no"])                       # («siempre» ya dado: la de hoy)
        self.assertFalse(any("primera vez" in x for x in segunda["cuerpo"]))
        self.assertFalse([v[2] for v in vistas if isinstance(v[2], str)])          # (las dos respuestas valían)
        self.assertEqual(self.final(evs)["estado"], "hecho")
        self.assertNotIn("Esto no lo he mirado", self.de(evs, "respuesta")[-1]["texto"])
        self.assertEqual([p["estado"] for p in self.tarea()["plan"]], ["hecho", "hecho", "hecho"])
        self.assertTrue(os.path.isfile(self.casa.ruta("Documentos/ASIX/Parada/apuntes.txt")))
        real = os.path.realpath(asix)
        self.assertEqual(pc_base.permiso_carpeta(real, "escribir"), "si")
        self.assertEqual(pc_base.permiso_carpeta(os.path.dirname(real), "escribir"), "preguntar")
        # el panel: la fila de crear la carpeta aún no se puede deshacer, y dice por qué
        lista = agente.diario_pc(self.cid)["lista"]
        mover, crear = lista[0], lista[1]
        self.assertEqual((crear["op"], crear["se_puede"]), ("archivos.crear_carpeta", False))
        self.assertTrue(crear["motivo"].startswith("Deshaz antes: «Mover"), crear)
        self.assertNotIn("motivo", mover)
        foto = testkit_pc.arbol(asix)
        r = agente.deshacer_pc(self.cid, crear["id"])
        self.assertEqual(r["estado"], "no_puedo")
        self.assertEqual(r["texto"], crear["motivo"])
        self.assertEqual(testkit_pc.arbol(asix), foto)
        # en orden: primero el movimiento, luego la carpeta (vacía: se quita sin papelera)
        self.assertEqual(agente.deshacer_pc(self.cid, mover["id"])["estado"], "hecho")
        r = agente.deshacer_pc(self.cid, crear["id"])
        self.assertEqual(r["estado"], "hecho", r)
        self.assertNotIn("papelera", r["texto"])
        self.assertEqual(self.papelera.mandados, [])
        self.assertEqual(testkit_pc.arbol(asix), antes)


if __name__ == "__main__":
    unittest.main()
