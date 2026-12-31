"""PC-2, de punta a punta: la página (sus peticiones HTTP, tal cual las manda asistente.js) → server.py DE VERDAD →
agente.py DE VERDAD → pc_puente y las piezas DE VERDAD, en la casa de mentira de testkit_pc, con el modelo por guion.

Sin IA, sin red, sin VirtualBox y sin tocar este ordenador: la carpeta personal, la papelera y los programas son los de
mentira de testkit_pc (su cerrojo revienta si algo intenta salir), el motor es `testkit_asistente.conversar_por_guion` y
el servidor solo escucha en 127.0.0.1 en un puerto libre.

Lo que se comprueba es lo que hace la persona en la página: encender el interruptor, contestar las tarjetas
(«Solo esta vez», «Siempre», «No»), pulsar Parar, mirar el panel «En tu ordenador» y pulsar «Deshacer», y que con el
interruptor apagado todo sea como antes.

    .venv/bin/python -m unittest tests_pc_union -v
"""
import testkit  # noqa: F401  (lo primero: datos y claves a una carpeta temporal)
import testkit_asistente as tka
import testkit_pc

import json
import os
import re
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import agente
import conversaciones
import herramientas as H
import server
from tests_agente import J
import tests_agente_pc as tap      # (el módulo, no sus clases: si no, unittest pasaría aquí también las suyas)

LISTAR = {"op": "archivos.listar", "ref": "descargas"}
ORDENAR = {"op": "archivos.ordenar", "ref": "descargas"}
FIN = J("terminar", {"estado": "hecho", "respuesta": "Listo."})


class Union(tap.BasePC, testkit_pc.CasoPC):
    """server.Handler de verdad en 127.0.0.1, con el agente y el puente de verdad detrás."""
    setUp_casa = tap.PuntaAPunta.setUp

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="union-", dir=testkit.TMP)
        cls.guardado = (server.DATA, server.DOCS, server.OUT, server.PORT, server.RUN)
        server.DATA, server.DOCS, server.OUT, server.RUN = (Path(cls.tmp), Path(cls.tmp) / "practiques",
                                                            Path(cls.tmp) / "out", None)
        server.DOCS.mkdir(parents=True)
        server.OUT.mkdir(parents=True)
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        server.PORT = cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        server.DATA, server.DOCS, server.OUT, server.PORT, server.RUN = cls.guardado

    def setUp(self):
        self.setUp_casa()
        self.abiertos = []
        for p in (mock.patch.object(server.vmlib, "running_vms", lambda: []),
                  mock.patch.object(server, "abrir_externo", lambda d: self.abiertos.append(str(d)))):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.assertEqual, self.abiertos, [])      # (el servidor no abre nada en este ordenador)
        self.clics = []

    # ---------------------------------------------------------------- lo que hace la página

    def http(self, ruta, cuerpo=None):
        """(código, JSON) de una petición como las de asistente.js: con el testigo y del mismo origen."""
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{ruta}",
                                     headers={"X-Token": server.TOKEN, "Content-Type": "application/json",
                                              "Origin": f"http://127.0.0.1:{self.port}"})
        if cuerpo is not None:
            req.data, req.method = json.dumps(cuerpo).encode(), "POST"
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def interruptor(self, encendido):
        codigo, r = self.http("/api/asistente/ajustes", {"ordenador": encendido})
        self.assertEqual(codigo, 200, r)
        self.assertIs(r["ajustes"]["ordenador"], encendido)

    def turno(self, texto, contestar=lambda ev: "vez", modo="hacer", tiempo=40.0):
        """Manda un mensaje y lee los eventos por /api/asistente/eventos (NDJSON) hasta el fin del turno. Cada tarjeta del
        ordenador que llega la contesta `contestar(evento)` con un POST /api/asistente/confirmar {conv, id, respuesta},
        como el botón de la página (None: no contesta). Devuelve los eventos tal cual llegaron a la «página»."""
        codigo, r = self.http(f"/api/asistente/conversacion?id={self.cid}")
        self.assertEqual(codigo, 200, r)
        desde = int(r["seq"])
        codigo, r = self.http("/api/asistente/enviar", {"conv": self.cid, "texto": texto, "modo": modo, "adjuntos": []})
        self.assertEqual(codigo, 202, r)
        evs, limite = [], time.time() + tiempo
        while time.time() < limite:
            req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/asistente/eventos?conv={self.cid}&desde={desde}",
                                         headers={"X-Token": server.TOKEN})
            with urllib.request.urlopen(req, timeout=40) as resp:
                for linea in resp:
                    ev = json.loads(linea)
                    evs.append(ev)
                    desde = max(desde, int(ev.get("seq") or 0))
                    if ev["tipo"] == "confirmar" and ev.get("estado") == "esperando" and isinstance(ev.get("pc"), dict):
                        respuesta = contestar(ev)
                        if respuesta is not None:
                            self.clics.append((ev, respuesta, self.http("/api/asistente/confirmar",
                                                                        {"conv": self.cid, "id": ev["id"],
                                                                         "respuesta": respuesta})))
                    if ev["tipo"] == "fin_turno":
                        return evs
        self.fail(f"No ha llegado el fin del turno: {[e['tipo'] for e in evs]}")

    @staticmethod
    def cerradas(evs):
        """Las tarjetas del ordenador en su último estado: [(clase, estado)]."""
        out = {}
        for ev in evs:
            if ev["tipo"] == "confirmar" and isinstance(ev.get("pc"), dict):
                out[ev["id"]] = (ev["pc"]["clase"], ev.get("estado"))
        return list(out.values())

    def sin_nada_real(self, evs, llamadas):
        al_modelo = json.dumps([(x["sistema"], [m for m in x["mensajes"] if m["role"] == "user"]) for x in llamadas],
                               ensure_ascii=False)
        self.assertSinRutasReales(al_modelo)
        self.assertSinRutasReales(json.dumps(evs, ensure_ascii=False))
        self.assertIsNone(tap.ID_TARJETA.search(al_modelo), "un id de tarjeta del puente ha llegado al modelo")
        self.assertIsNone(tap.ID_TARJETA.search(json.dumps(evs)), "un id de tarjeta del puente ha llegado a la página")
        self.assertFalse(any(x["imagen"] for x in llamadas))

    # ---------------------------------------------------------------- las pruebas

    def test_apagado_es_lo_de_antes(self):
        self.interruptor(False)
        antes = testkit_pc.arbol(self.casa.ruta("Descargas"))
        with tka.conversar_por_guion([J("ordenador", LISTAR), FIN]) as llamadas:
            evs = self.turno("lista lo que hay en la carpeta Descargas")
        self.assertIn("RESULTADO (fallo): " + tap.TEXTO_APAGADO, llamadas[1]["mensajes"][-1]["content"])
        self.assertEqual([e for e in evs if e["tipo"] == "pc"], [])
        self.assertEqual(self.cerradas(evs), [])
        self.assertEqual(testkit_pc.arbol(self.casa.ruta("Descargas")), antes)
        self.assertEqual(self.http("/api/asistente/pc/diario", {"conv": self.cid}), (200, {"ok": True, "tarea": None,
                                                                                            "lista": []}))

    def test_tarea_entera_siempre_y_deshacer(self):
        self.interruptor(True)
        antes = testkit_pc.arbol(self.casa.ruta("Descargas"))

        def siempre(ev):
            return "siempre" if "siempre" in ev["pc"]["botones"] else "vez"
        with tka.conversar_por_guion([J("ordenador", ORDENAR), FIN]) as llamadas:
            evs = self.turno("ordena mis descargas", siempre)
        # (la franja: «usando» y luego «libre», sin id; la tarjeta de carpeta, contestada con «Siempre»)
        pcs = [(e.get("estado"), "id" in e) for e in evs if e["tipo"] == "pc"]
        self.assertEqual(pcs[0], ("usando", False))
        self.assertIn(("libre", False), pcs)
        self.assertIn(("carpeta", "siempre"), self.cerradas(evs))
        self.assertTrue(all(c[2][0] == 200 for c in self.clics), self.clics)
        self.assertNotEqual(testkit_pc.arbol(self.casa.ruta("Descargas")), antes)
        final = [e for e in evs if e["tipo"] == "final"][-1]
        self.assertTrue(any(x.startswith("En tu ordenador: ") for x in final.get("ordenador") or []), final)
        self.sin_nada_real(evs, llamadas)
        # (el panel «En tu ordenador» y su Deshacer, como los pide la página)
        codigo, d = self.http("/api/asistente/pc/diario", {"conv": self.cid})
        self.assertEqual(codigo, 200)
        self.assertTrue(d["lista"])
        self.assertSinRutasReales(json.dumps(d, ensure_ascii=False))
        for fila in d["lista"]:
            if fila["se_puede"] and not fila["deshecho"]:
                codigo, r = self.http("/api/asistente/pc/deshacer", {"conv": self.cid, "id": fila["id"]})
                self.assertEqual((codigo, r["estado"]), (200, "hecho"), r)
        self.assertEqual(testkit_pc.arbol(self.casa.ruta("Descargas")), antes)
        codigo, d = self.http("/api/asistente/pc/diario", {"conv": self.cid})
        self.assertTrue(all(f["deshecho"] or not f["se_puede"] for f in d["lista"]), d)
        # (otra tarea: «Siempre» se recuerda; ya no se pregunta por la carpeta)
        self.clics = []
        with tka.conversar_por_guion([J("ordenador", ORDENAR), FIN]):
            evs = self.turno("ordena mis descargas", siempre)
        self.assertNotIn("carpeta", [c for c, _ in self.cerradas(evs)])

    def test_no_no_cambia_nada(self):
        self.interruptor(True)
        antes = testkit_pc.arbol(self.casa.ruta("Descargas"))
        with tka.conversar_por_guion([J("ordenador", ORDENAR), FIN]):
            evs = self.turno("ordena mis descargas", lambda ev: "no")
        self.assertEqual(testkit_pc.arbol(self.casa.ruta("Descargas")), antes)
        self.assertEqual(self.cerradas(evs)[-1][1], "no")
        final = [e for e in evs if e["tipo"] == "final"][-1]
        self.assertEqual((final["estado"], final["negado"]), ("parado", True))

    def test_parar_con_la_tarjeta_abierta_y_clic_tarde(self):
        self.interruptor(True)
        antes = testkit_pc.arbol(self.casa.ruta("Descargas"))
        vistas = []

        def parar(ev):
            vistas.append(ev)
            self.assertEqual(self.http("/api/asistente/parar", {})[0], 200)      # (el botón Parar de la franja)
            return None
        with tka.conversar_por_guion([J("ordenador", ORDENAR), FIN]):
            evs = self.turno("ordena mis descargas", parar)
        self.assertEqual(testkit_pc.arbol(self.casa.ruta("Descargas")), antes)
        self.assertEqual(self.cerradas(evs)[-1][1], "parada")
        self.assertEqual([e for e in evs if e["tipo"] == "final"][-1]["estado"], "parado")
        self.assertIn(("libre", False), [(e.get("estado"), "id" in e) for e in evs if e["tipo"] == "pc"])
        codigo, r = self.http("/api/asistente/confirmar", {"conv": self.cid, "id": vistas[0]["id"], "respuesta": "vez"})
        self.assertEqual(codigo, 400)
        self.assertIn("ya no vale", json.dumps(r, ensure_ascii=False))

    def test_contestaciones_que_no_valen(self):
        self.interruptor(True)
        respuestas = []

        def malas(ev):
            for cuerpo in ({"conv": self.cid, "si": True},                                   # (la forma vieja)
                           {"conv": self.cid, "id": "c-000000000000", "respuesta": "vez"},   # (otra tarjeta)
                           {"conv": self.cid, "id": ev["id"], "respuesta": "si"},            # (un botón que no es)
                           {"conv": self.cid, "id": ev["id"], "respuesta": "vez", "si": True},
                           {"conv": self.cid, "id": "../c-1", "respuesta": "vez"}):
                respuestas.append(self.http("/api/asistente/confirmar", cuerpo)[0])
            if ev["pc"]["clase"] in ("tanda", "roja"):
                respuestas.append(self.http("/api/asistente/confirmar",
                                            {"conv": self.cid, "id": ev["id"], "respuesta": "siempre"})[0])
            return "vez"
        with tka.conversar_por_guion([J("ordenador", ORDENAR), FIN]):
            evs = self.turno("ordena mis descargas", malas)
        self.assertTrue(respuestas)
        self.assertEqual(set(respuestas), {400})
        self.assertTrue(all(c[2][0] == 200 for c in self.clics), self.clics)
        self.assertEqual({e for _, e in self.cerradas(evs)}, {"si"})

    def test_deshacer_con_ids_malos(self):
        self.interruptor(True)
        for malo in ("../d1", "x1", "d", "d1; rm", 5):
            codigo, r = self.http("/api/asistente/pc/deshacer", {"conv": self.cid, "id": malo})
            self.assertEqual(codigo, 400, (malo, r))
        codigo, r = self.http("/api/asistente/pc/deshacer", {"conv": self.cid, "id": "d1"})
        self.assertEqual(codigo, 400)      # (sin nada hecho en esta conversación)


if __name__ == "__main__":
    unittest.main()
