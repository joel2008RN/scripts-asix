"""Pruebas del punto I de la ronda 2 del ordenador: «Deshacer» exacto o se niega.

I.1: antes de deshacer, cada cosa de la fila tiene que seguir EXACTAMENTE como se dejó; si no, no se toca nada y se dice
por qué en una frase llana (sin códigos del sistema). I.2: una fila de la que depende otra posterior sin deshacer no se
puede deshacer todavía («Deshaz antes: «…».»), ni en el panel ni al pedirlo. I.3: copiar o mover con otro nombre es UNA
operación y UNA tarjeta. I.4: los textos («1 título», «la página 1», «He copiado 1 archivo…»).

Las dos tareas de las pruebas de verdad (H23 y H24) van con la Sesion de verdad, la casa de mentira de testkit_pc y
nombres inventados: nada sale a la red, nada se abre y no se llama a ninguna IA."""
import testkit  # noqa: F401  (lo primero: carpetas temporales y variables de las pruebas)

import errno
import json
import os
import re
import stat
import time
import unittest
from datetime import datetime
from unittest import mock

import testkit_pc
import pc_archivos as A
import pc_base as B
import pc_docs as D
import pc_puente as P
import tests_pc_puente as TP

CODIGOS = re.compile(r"\b(E[A-Z]{3,}|Errno|errno|Traceback|OSError|PermissionError)\b")


class Caso(TP.Caso):
    idioma = "es"

    def setUp(self):
        super().setUp()
        self.docs = self.casa.ruta("Documentos")
        self.descargas = self.casa.ruta("Descargas")

    def sesion(self, **k):
        # (A.0: solo valen los nombres que ha escrito la persona) todas las peticiones de aquí hablan de Documentos/ASIX
        k["peticion"] = k.get("peticion", "") + ", en Documentos/ASIX"
        return super().sesion(**k)

    def foto(self):
        """Todo lo que hay en Documentos y en Descargas (para ver que no ha cambiado NADA)."""
        return testkit_pc.arbol(self.docs), testkit_pc.arbol(self.descargas)

    def hecho(self, s, accion):
        r = self.todo_si(s, self.pedir(s, accion))
        self.assertEqual(r["estado"], "hecho", r["obs"])
        self.assertEqual(len(r["hechos"]), 1, r["hechos"])
        return r, r["hechos"][0]["deshacer"]

    def fila(self, s, id_):
        return next(f for f in s.diario() if f["id"] == id_)

    def sin_codigos(self, r):
        self.assertIsNone(CODIGOS.search(r["texto"]), r["texto"])
        self.assertIsNone(CODIGOS.search(r["obs"]), r["obs"])

    def deshacer(self, s, id_):
        r = self.mirar(s, s.deshacer(id_))
        self.sin_codigos(r)
        return r


# ================================================================ I.2 con las dos tareas reales

class TareaH24(Caso):
    """(H24) Copiar notas.txt al lado («notas (2).txt») y luego cambiarle el nombre a notas-copia.txt."""

    def hacer(self):
        self.casa.escribir("Documentos/ASIX/notas.txt", "Notas de la práctica.\n")
        antes = self.foto()
        s = self.sesion(peticion="copia notas.txt de Documentos/ASIX y llama a la copia notas-copia.txt")
        r1, d1 = self.hecho(s, {"op": "archivos.copiar", "refs": ["documentos/ASIX/notas.txt"], "a": "documentos/ASIX"})
        self.assertTrue(os.path.isfile(os.path.join(self.docs, "ASIX", "notas (2).txt")))
        self.assertIn("He copiado 1 archivo", r1["texto"])                                   # (I.4, H26) qué
        self.assertIn("«notas (2).txt»", r1["texto"])
        ref = self.ref(r1["obs"], r"(a\d+) notas \(2\)\.txt")          # (como el modelo: el número del RESULTADO)
        r2, d2 = self.hecho(s, {"op": "archivos.renombrar", "ref": ref, "nombre": "notas-copia.txt"})
        self.assertTrue(os.path.isfile(os.path.join(self.docs, "ASIX", "notas-copia.txt")))
        return s, antes, d1, d2

    def test_orden_malo_no_cambia_nada_y_dice_que_hacer(self):
        s, _, d1, d2 = self.hacer()
        texto_d2 = self.fila(s, d2)["texto"]
        motivo = B.t("deshaz_antes", "es", texto=texto_d2)
        # el panel: la copia no se puede deshacer todavía, y dice por qué
        f1 = self.fila(s, d1)
        self.assertEqual((f1["se_puede"], f1["deshecho"], f1["motivo"]), (False, False, motivo))
        self.assertTrue(self.fila(s, d2)["se_puede"])
        self.assertNotIn("motivo", self.fila(s, d2))
        # y al pedirlo, lo mismo, sin tocar nada
        foto = self.foto()
        r = self.deshacer(s, d1)
        self.assertEqual(r["estado"], "no_puedo", r["obs"])
        self.assertEqual(r["texto"], motivo)
        self.assertEqual(self.foto(), foto)
        self.assertEqual(self.papelera.mandados, [])
        self.assertIn("No se ha tocado nada", r["obs"])

    def test_orden_bueno_deja_la_carpeta_igual(self):
        s, antes, d1, d2 = self.hacer()
        r = self.deshacer(s, d2)
        self.assertEqual(r["estado"], "hecho", r["obs"])
        self.assertTrue(self.fila(s, d1)["se_puede"])                 # (I.2) al deshacer la posterior, vuelve a poderse
        self.assertNotIn("motivo", self.fila(s, d1))
        r = self.deshacer(s, d1)
        self.assertEqual(r["estado"], "hecho", r["obs"])
        self.assertNotIn("..", r["texto"])                            # (I.4, H21) sin dos puntos seguidos
        self.assertEqual(self.foto(), antes)
        # (un archivo creado, como siempre, a la papelera: es SU copia, la misma que dejó, y lo dice)
        self.assertEqual([os.path.basename(x) for x in self.papelera.mandados], ["notas (2).txt"])
        self.assertIn("papelera", r["texto"])


class TareaH23(Caso):
    """(H23) Crear la carpeta Fotos en Descargas y mover foto-prueba.png dentro."""

    def hacer(self):
        self.casa.escribir("Descargas/foto-prueba.png", "PNG de mentira\n")
        antes = self.foto()
        s = self.sesion(peticion="crea una carpeta Fotos en Descargas y mete dentro foto-prueba.png")
        _, d1 = self.hecho(s, {"op": "archivos.crear_carpeta", "en": "descargas", "nombre": "Fotos"})
        r2, d2 = self.hecho(s, {"op": "archivos.mover", "refs": ["descargas/foto-prueba.png"], "a": "descargas/Fotos"})
        self.assertIn("He movido 1 archivo", r2["texto"])
        self.assertTrue(os.path.isfile(os.path.join(self.descargas, "Fotos", "foto-prueba.png")))
        return s, antes, d1, d2

    def test_orden_malo_no_cambia_nada_y_dice_que_hacer(self):
        s, _, d1, d2 = self.hacer()
        motivo = B.t("deshaz_antes", "es", texto=self.fila(s, d2)["texto"])
        self.assertEqual((self.fila(s, d1)["se_puede"], self.fila(s, d1)["motivo"]), (False, motivo))
        foto = self.foto()
        r = self.deshacer(s, d1)
        self.assertEqual((r["estado"], r["texto"]), ("no_puedo", motivo))
        self.assertEqual(self.foto(), foto)
        self.assertEqual(self.papelera.mandados, [])

    def test_orden_bueno_deja_la_carpeta_igual(self):
        s, antes, d1, d2 = self.hacer()
        self.assertEqual(self.deshacer(s, d2)["estado"], "hecho")
        r = self.deshacer(s, d1)
        self.assertEqual(r["estado"], "hecho", r["obs"])
        self.assertEqual(self.foto(), antes)
        self.assertEqual(self.papelera.mandados, [])                 # (la carpeta vacía se quita sin papelera)

    def test_la_regla_de_I1_manda_aunque_no_haya_otra_fila(self):
        # quien mete algo en Fotos es la persona (no una fila): la carpeta no se quita, y lo dice
        s, _, d1, d2 = self.hacer()
        self.assertEqual(self.deshacer(s, d2)["estado"], "hecho")
        self.casa.escribir("Descargas/Fotos/otra.png", "otra\n")
        foto = self.foto()
        r = self.deshacer(s, d1)
        self.assertEqual(r["estado"], "no_puedo", r["obs"])
        self.assertEqual(r["texto"], B.t("deshacer_lleno_1", "es", vista="~/Descargas/Fotos"))
        self.assertEqual(self.foto(), foto)
        self.assertEqual(self.papelera.mandados, [])


# ================================================================ I.1, cada regla con un cambio por fuera

class Comprobar(Caso):
    def test_archivo_creado_cambiado_por_dentro(self):
        s = self.sesion(peticion="crea nota.txt en Documentos/ASIX")
        _, d = self.hecho(s, {"op": "archivos.escribir", "en": "documentos/ASIX", "nombre": "nota.txt", "texto": "hola\n"})
        real = os.path.join(self.docs, "ASIX", "nota.txt")
        with open(real, "a", encoding="utf-8") as f:
            f.write("lo que ha escrito la persona\n")
        foto = self.foto()
        r = self.deshacer(s, d)
        self.assertEqual(r["estado"], "no_puedo", r["obs"])
        self.assertEqual(r["texto"], B.t("deshacer_cambiado", "es", vista="~/Documentos/ASIX/nota.txt"))
        self.assertEqual(self.foto(), foto)
        self.assertEqual(self.papelera.mandados, [])

    def test_archivo_creado_cambiado_por_otro_con_el_mismo_nombre(self):
        s = self.sesion(peticion="crea nota.txt en Documentos/ASIX")
        _, d = self.hecho(s, {"op": "archivos.escribir", "en": "documentos/ASIX", "nombre": "nota.txt", "texto": "hola\n"})
        real = os.path.join(self.docs, "ASIX", "nota.txt")
        os.rename(real, os.path.join(self.docs, "ASIX", "guardada.txt"))
        with open(real, "w", encoding="utf-8") as f:
            f.write("otra cosa, de la persona\n")
        foto = self.foto()
        r = self.deshacer(s, d)
        self.assertEqual(r["estado"], "no_puedo")
        self.assertEqual(r["texto"], B.t("deshacer_cambiado", "es", vista="~/Documentos/ASIX/nota.txt"))
        self.assertEqual(self.foto(), foto)

    def test_archivo_creado_que_ya_no_esta(self):
        # (antes: «hecho» sin haber quitado nada) se ha movido: no se dice «hecho»
        s = self.sesion(peticion="crea nota.txt en Documentos/ASIX")
        _, d = self.hecho(s, {"op": "archivos.escribir", "en": "documentos/ASIX", "nombre": "nota.txt", "texto": "hola\n"})
        os.rename(os.path.join(self.docs, "ASIX", "nota.txt"), os.path.join(self.docs, "nota.txt"))
        foto = self.foto()
        r = self.deshacer(s, d)
        self.assertEqual(r["estado"], "no_puedo")
        self.assertEqual(r["texto"], B.t("deshacer_cambiado", "es", vista="~/Documentos/ASIX/nota.txt"))
        self.assertEqual(self.foto(), foto)
        self.assertFalse(self.fila(s, d)["deshecho"])

    def test_movido_que_ya_no_esta_en_su_sitio(self):
        s = self.sesion(peticion="mueve notas.csv a Descargas")
        _, d = self.hecho(s, {"op": "archivos.mover", "refs": ["documentos/ASIX/notas.csv"], "a": "descargas"})
        os.rename(os.path.join(self.descargas, "notas.csv"), os.path.join(self.descargas, "notas-viejas.csv"))
        foto = self.foto()
        r = self.deshacer(s, d)
        self.assertEqual(r["estado"], "no_puedo")
        self.assertEqual(r["texto"], B.t("deshacer_cambiado", "es", vista="~/Descargas/notas.csv"))
        self.assertEqual(self.foto(), foto)

    def test_movido_cambiado_por_otro_con_el_mismo_nombre(self):
        s = self.sesion(peticion="mueve notas.csv a Descargas")
        _, d = self.hecho(s, {"op": "archivos.mover", "refs": ["documentos/ASIX/notas.csv"], "a": "descargas"})
        llegado = os.path.join(self.descargas, "notas.csv")
        os.rename(llegado, os.path.join(self.descargas, "guardadas.csv"))
        with open(llegado, "w", encoding="utf-8") as f:
            f.write("otras notas, de la persona\n")
        foto = self.foto()
        r = self.deshacer(s, d)
        self.assertEqual(r["estado"], "no_puedo")
        self.assertEqual(r["texto"], B.t("deshacer_cambiado", "es", vista="~/Descargas/notas.csv"))
        self.assertEqual(self.foto(), foto)

    def test_movido_con_el_sitio_de_antes_ocupado(self):
        s = self.sesion(peticion="mueve notas.csv a Descargas")
        _, d = self.hecho(s, {"op": "archivos.mover", "refs": ["documentos/ASIX/notas.csv"], "a": "descargas"})
        self.casa.escribir("Documentos/ASIX/notas.csv", "otro notas.csv nuevo\n")
        foto = self.foto()
        r = self.deshacer(s, d)
        self.assertEqual(r["estado"], "no_puedo")
        self.assertEqual(r["texto"], B.t("deshacer_ocupado", "es", vista="~/Documentos/ASIX/notas.csv"))
        self.assertEqual(self.foto(), foto)

    def test_cambio_de_texto_y_luego_otro_cambio_por_fuera(self):
        s = self.sesion(peticion="añade una línea al final de apuntes.txt")
        _, d = self.hecho(s, {"op": "archivos.anadir", "ref": "documentos/ASIX/apuntes.txt", "texto": "Tema 3.\n"})
        with open(os.path.join(self.docs, "ASIX", "apuntes.txt"), "a", encoding="utf-8") as f:
            f.write("Tema 4, escrito a mano.\n")
        foto = self.foto()
        r = self.deshacer(s, d)
        self.assertEqual(r["estado"], "no_puedo", r["obs"])
        self.assertEqual(r["texto"], B.t("deshacer_cambiado", "es", vista="~/Documentos/ASIX/apuntes.txt"))
        self.assertEqual(self.foto(), foto)

    def test_varias_cosas_todas_o_ninguna(self):
        # una fila con dos cosas movidas; una de ellas, cambiada por fuera: no se deshace NINGUNA, y se dice cuál
        self.casa.escribir("Documentos/ASIX/b.txt", "b\n")
        s = self.sesion(peticion="mueve notas.csv y b.txt a Descargas")
        _, d = self.hecho(s, {"op": "archivos.mover", "refs": ["documentos/ASIX/notas.csv", "documentos/ASIX/b.txt"],
                              "a": "descargas"})
        with open(os.path.join(self.descargas, "b.txt"), "a", encoding="utf-8") as f:
            f.write("más\n")
        foto = self.foto()
        r = self.deshacer(s, d)
        self.assertEqual(r["estado"], "no_puedo")
        self.assertEqual(r["texto"], B.t("deshacer_cambiado", "es", vista="~/Descargas/b.txt"))
        self.assertEqual(self.foto(), foto)
        self.assertTrue(os.path.isfile(os.path.join(self.descargas, "notas.csv")))      # (la otra tampoco ha vuelto)

    def test_varias_cosas_se_mira_todo_antes_de_empezar(self):
        # lo que impide es la PRIMERA cosa de la fila (la que se desharía la última): tampoco se toca la otra
        self.casa.escribir("Documentos/ASIX/b.txt", "b\n")
        s = self.sesion(peticion="mueve notas.csv y b.txt a Descargas")
        _, d = self.hecho(s, {"op": "archivos.mover", "refs": ["documentos/ASIX/notas.csv", "documentos/ASIX/b.txt"],
                              "a": "descargas"})
        with open(os.path.join(self.descargas, "notas.csv"), "a", encoding="utf-8") as f:
            f.write("más\n")
        foto = self.foto()
        r = self.deshacer(s, d)
        self.assertEqual(r["estado"], "no_puedo")
        self.assertEqual(r["texto"], B.t("deshacer_cambiado", "es", vista="~/Descargas/notas.csv"))
        self.assertEqual(self.foto(), foto)
        self.assertTrue(os.path.isfile(os.path.join(self.descargas, "b.txt")))

    def test_nunca_hecho_a_medias_ni_codigos(self):
        # el sistema falla a mitad (después de comprobar): se dice en llano que se ha quedado a medias, nunca «hecho»
        self.casa.escribir("Documentos/ASIX/b.txt", "b\n")
        s = self.sesion(peticion="mueve notas.csv y b.txt a Descargas")
        _, d = self.hecho(s, {"op": "archivos.mover", "refs": ["documentos/ASIX/notas.csv", "documentos/ASIX/b.txt"],
                              "a": "descargas"})
        real = B._deshacer_paso
        vistos = []

        def segundo_falla(p, *a, **k):
            vistos.append(p)
            if len(vistos) == 2:
                raise OSError(errno.EIO, "Input/output error")
            return real(p, *a, **k)
        with mock.patch.object(B, "_deshacer_paso", segundo_falla):
            r = self.deshacer(s, d)
        self.assertNotEqual(r["estado"], "hecho")
        self.assertFalse(self.fila(s, d)["deshecho"])
        self.assertNotIn("Input/output", r["texto"] + r["obs"])

    def test_error_del_sistema_al_comprobar_sin_codigos(self):
        s = self.sesion(peticion="mueve notas.csv a Descargas")
        _, d = self.hecho(s, {"op": "archivos.mover", "refs": ["documentos/ASIX/notas.csv"], "a": "descargas"})
        foto = self.foto()
        with mock.patch.object(B, "_comprobar_fila", side_effect=PermissionError(errno.EACCES, "Permission denied")):
            r = self.deshacer(s, d)
        self.assertEqual(r["estado"], "no_puedo")
        self.assertEqual(r["texto"], B.t("deshacer_sistema", "es"))
        self.assertEqual(self.foto(), foto)


class CarpetasConTodo(Caso):
    """Una carpeta copiada (o sacada de un comprimido) por UNA fila: vuelve entera solo si sigue como la dejó."""

    def copiar_uf1(self, s):
        self.casa.escribir("Documentos/ASIX/UF1/tema.txt", "Tema\n")
        return self.hecho(s, {"op": "archivos.copiar", "refs": ["documentos/ASIX/UF1"], "a": "descargas"})[1]

    def test_carpeta_copiada_igual_se_deshace(self):
        self.casa.escribir("Documentos/ASIX/UF1/tema.txt", "Tema\n")
        antes = self.foto()
        s = self.sesion(peticion="copia UF1 a Descargas")
        _, d = self.hecho(s, {"op": "archivos.copiar", "refs": ["documentos/ASIX/UF1"], "a": "descargas"})
        self.assertTrue(os.path.isdir(os.path.join(self.descargas, "UF1")))
        r = self.deshacer(s, d)
        self.assertEqual(r["estado"], "hecho", r["obs"])
        self.assertEqual(self.foto(), antes)

    def test_carpeta_copiada_con_algo_nuevo_dentro_no_se_toca(self):
        s = self.sesion(peticion="copia UF1 a Descargas")
        d = self.copiar_uf1(s)
        self.casa.escribir("Descargas/UF1/mio.txt", "de la persona\n")
        foto = self.foto()
        r = self.deshacer(s, d)
        self.assertEqual(r["estado"], "no_puedo", r["obs"])
        self.assertEqual(r["texto"], B.t("deshacer_cambiado", "es", vista="~/Descargas/UF1"))
        self.assertEqual(self.foto(), foto)
        self.assertEqual(self.papelera.mandados, [])

    def test_carpeta_copiada_con_algo_cambiado_dentro_no_se_toca(self):
        s = self.sesion(peticion="copia UF1 a Descargas")
        d = self.copiar_uf1(s)
        with open(os.path.join(self.descargas, "UF1", "tema.txt"), "a", encoding="utf-8") as f:
            f.write("cambio\n")
        foto = self.foto()
        r = self.deshacer(s, d)
        self.assertEqual(r["estado"], "no_puedo")
        self.assertEqual(self.foto(), foto)
        self.assertEqual(self.papelera.mandados, [])

    def test_carpeta_copiada_editada_dentro_y_deshecho_en_orden(self):
        # (arreglo final) copiar UF1, añadir una línea a un archivo de dentro, deshacer esa línea y luego la copia: en
        # el orden bueno se tiene que poder (el archivo vuelve igual, aunque con otro inodo) y todo queda como estaba
        self.casa.escribir("Documentos/ASIX/UF1/tema.txt", "Tema\n")
        antes = self.foto()
        s = self.sesion(peticion="copia UF1 a Descargas y añade una línea a tema.txt")
        _, d1 = self.hecho(s, {"op": "archivos.copiar", "refs": ["documentos/ASIX/UF1"], "a": "descargas"})
        _, d2 = self.hecho(s, {"op": "archivos.anadir", "ref": "descargas/UF1/tema.txt", "texto": "Otra.\n"})
        self.assertEqual(self.deshacer(s, d1)["estado"], "no_puedo")          # (orden malo: antes, la línea)
        self.assertEqual(self.deshacer(s, d2)["estado"], "hecho")
        r = self.deshacer(s, d1)
        self.assertEqual(r["estado"], "hecho", r["texto"])
        self.assertEqual(self.foto(), antes)


class DeshacerCambioDeTexto(Caso):
    def test_si_falla_al_poner_lo_de_antes_no_se_toca_lo_de_ahora(self):
        # (arreglo final) deshacer «añadir»: si no se puede poner lo de antes (aquí, la copia guardada no se puede leer),
        # lo de ahora NO se ha mandado antes a la papelera: sigue en su sitio, tal cual
        s = self.sesion(peticion="añade una línea al final de apuntes.txt")
        _, d = self.hecho(s, {"op": "archivos.anadir", "ref": "documentos/ASIX/apuntes.txt", "texto": "Tema 3.\n"})
        real = os.path.join(self.docs, "ASIX", "apuntes.txt")
        with open(real, encoding="utf-8") as f:
            ahora = f.read()
        foto = self.foto()
        abrir = open

        def copia_ilegible(ruta, *a, **k):
            if os.path.dirname(os.path.abspath(str(ruta))) == os.path.abspath(B._carpeta_copias()):
                raise PermissionError(errno.EACCES, "Permission denied")
            return abrir(ruta, *a, **k)
        with mock.patch("builtins.open", copia_ilegible):
            r = self.deshacer(s, d)
        self.assertNotEqual(r["estado"], "hecho")
        self.assertEqual(self.papelera.mandados, [])
        self.assertEqual(self.foto(), foto)
        with open(real, encoding="utf-8") as f:
            self.assertEqual(f.read(), ahora)
        self.assertFalse(self.fila(s, d)["deshecho"])
        # y luego, sin el fallo, se deshace bien (lo de ahora a la papelera y lo de antes en su sitio)
        r = self.deshacer(s, d)
        self.assertEqual(r["estado"], "hecho", r["obs"])
        self.assertEqual(len(self.papelera.mandados), 1)


class PasosViejos(testkit_pc.CasoPC):
    """Filas de antes de esta ronda (sin inodo ni fecha): solo lo que se puede comprobar sin dudas."""

    def setUp(self):
        super().setUp()
        self.conceder("~/Documentos/ASIX", "escribir")

    def test_carpeta_vieja_con_cosas_no_se_toca(self):
        real = self.casa.ruta("Documentos/ASIX/Vieja")
        os.mkdir(real)
        self.casa.escribir("Documentos/ASIX/Vieja/algo.txt", "algo\n")
        id_ = B.apuntar(self.ctx, "crear_carpeta", "Crear la carpeta ~/Documentos/ASIX/Vieja",
                        [{"tipo": "creado", "real": os.path.realpath(real), "carpeta": True}])
        r = B.deshacer(id_, self.ctx)
        self.assertEqual(r["estado"], "no_puedo")
        self.assertEqual(r["texto"], B.t("deshacer_lleno_1", "es", vista="~/Documentos/ASIX/Vieja"))
        self.assertTrue(os.path.isfile(os.path.join(real, "algo.txt")))
        self.assertEqual(self.papelera.mandados, [])

    def test_movido_viejo_sin_huella_no_se_deshace(self):
        de = os.path.realpath(self.casa.ruta("Documentos/ASIX")) + "/antes.txt"
        a = os.path.realpath(self.casa.ruta("Documentos/ASIX/apuntes.txt"))
        id_ = B.apuntar(self.ctx, "mover", "Mover", [{"tipo": "movido", "de": de, "a": a}])
        r = B.deshacer(id_, self.ctx)
        self.assertEqual(r["estado"], "no_puedo")
        self.assertEqual(r["texto"], B.t("deshacer_viejo", "es", vista="~/Documentos/ASIX/apuntes.txt"))
        self.assertTrue(os.path.isfile(a))
        self.assertFalse(os.path.lexists(de))


# ================================================================ remate de la ronda 2 (hallazgos de los revisores)

class FilaViejaDeTexto(Caso):
    """Una fila de «añadir», «cambiar texto» o «escribir pisando» de ANTES de la ronda 2 no apunta cómo quedó el archivo
    («despues»): no hay con qué saber que lo de ahora es lo que dejó. Se niega si hay algo en su sitio (nunca a la
    papelera); si el sitio está libre, se pone la copia de antes (no se pisa ni se tira nada)."""

    def fila_vieja(self, s):
        _, d = self.hecho(s, {"op": "archivos.anadir", "ref": "documentos/ASIX/apuntes.txt", "texto": "Tema 3.\n"})
        ruta = os.path.join(self.datos, "asistente", "pc", "diario.json")
        with open(ruta, encoding="utf-8") as f:
            j = json.load(f)
        for e in j["entradas"]:
            for p in e["pasos"]:
                p.pop("despues", None)
                p.get("antes", {}).pop("atime", None)
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump(j, f)
        return d

    def test_cambiada_por_la_persona_no_se_toca(self):
        s = self.sesion(peticion="añade una línea a apuntes.txt")
        d = self.fila_vieja(s)
        with open(os.path.join(self.docs, "ASIX", "apuntes.txt"), "a", encoding="utf-8") as f:
            f.write("Tema 4, escrito a mano.\n")
        foto = self.foto()
        r = self.deshacer(s, d)
        self.assertEqual(r["estado"], "no_puedo", r["obs"])
        self.assertEqual(r["texto"], B.t("deshacer_viejo", "es", vista="~/Documentos/ASIX/apuntes.txt"))
        self.assertEqual(self.papelera.mandados, [])
        self.assertEqual(self.foto(), foto)

    def test_una_carpeta_con_cosas_en_su_sitio_no_va_a_la_papelera(self):
        s = self.sesion(peticion="añade una línea a apuntes.txt")
        d = self.fila_vieja(s)
        real = os.path.join(self.docs, "ASIX", "apuntes.txt")
        os.rename(real, os.path.join(self.descargas, "apartado.txt"))
        self.casa.escribir("Documentos/ASIX/apuntes.txt/mio.txt", "mis cosas\n")
        foto = self.foto()
        r = self.deshacer(s, d)
        self.assertEqual(r["estado"], "no_puedo", r["obs"])
        self.assertEqual(self.papelera.mandados, [])
        self.assertEqual(self.foto(), foto)

    def test_con_el_sitio_libre_vuelve_la_de_antes(self):
        real = os.path.join(self.docs, "ASIX", "apuntes.txt")
        with open(real, "rb") as f:
            original = f.read()
        s = self.sesion(peticion="añade una línea a apuntes.txt")
        d = self.fila_vieja(s)
        os.unlink(real)
        r = self.deshacer(s, d)
        self.assertEqual(r["estado"], "hecho", r["obs"])
        with open(real, "rb") as f:
            self.assertEqual(f.read(), original)
        self.assertEqual(self.papelera.mandados, [])


class CarpetaDeArribaRenombrada(Caso):
    """(I.2) Un archivo creado en «Uno» y luego «Uno» renombrada a «Dos»: la fila del archivo depende de la del cambio de
    nombre (el panel lo dice y el botón también), y al deshacer el cambio de nombre vuelve a poderse."""

    def test_deshaz_antes_el_cambio_de_nombre(self):
        s = self.sesion(peticion="crea la carpeta Uno con nota.txt dentro y luego cámbiale el nombre a Dos")
        r1, _ = self.hecho(s, {"op": "archivos.crear_carpeta", "en": "documentos/ASIX", "nombre": "Uno"})
        ref = self.ref(r1["obs"], r"\b(c\d+)\b")
        _, d2 = self.hecho(s, {"op": "archivos.escribir", "en": ref, "nombre": "nota.txt", "texto": "hola\n"})
        r3, d3 = self.hecho(s, {"op": "archivos.renombrar", "ref": ref, "nombre": "Dos"})
        fila = self.fila(s, d2)
        texto3 = self.fila(s, d3)["texto"].rstrip(". ")
        self.assertFalse(fila["se_puede"])
        self.assertEqual(fila["motivo"], B.t("deshaz_antes", "es", texto=texto3))
        foto = self.foto()
        r = self.deshacer(s, d2)
        self.assertEqual(r["estado"], "no_puedo", r["obs"])
        self.assertEqual(r["texto"], B.t("deshaz_antes", "es", texto=texto3))
        self.assertEqual(self.foto(), foto)
        self.assertEqual(self.deshacer(s, d3)["estado"], "hecho")
        self.assertTrue(self.fila(s, d2)["se_puede"])
        self.assertEqual(self.deshacer(s, d2)["estado"], "hecho")
        self.assertFalse(os.path.lexists(os.path.join(self.docs, "ASIX", "Uno", "nota.txt")))


def _bloqueos_a_mano(entradas, ids=None):
    """(I.2) La regla tal cual, fila a fila (lo que hacía `_bloqueos` antes del arreglo final): la referencia."""
    vivas = [e for e in entradas if not e.get("deshecho") and e.get("pasos")]
    huellas = [B._huella_fila(e) for e in vivas]
    out = {}
    for k, e in enumerate(vivas):
        if ids is not None and e.get("id") not in ids:
            continue
        for j in range(len(vivas) - 1, k, -1):
            if B._depende(huellas[j], huellas[k]):
                out[e.get("id")] = vivas[j]
                break
    return out


class OrdenConDiarioGrande(testkit_pc.CasoPC):
    """(I.2, arreglo final) El orden entre filas con un diario grande: lo mismo que la regla fila a fila, pero sin
    quedarse esperando (antes, 100 filas de «ordenar» de 300 pasos: casi dos minutos con el diario cogido; aquí, 30 de
    60 para que la prueba sea corta: se cuentan las comparaciones)."""

    def test_lo_mismo_que_fila_a_fila(self):
        import random
        azar = random.Random(7)
        sitios = ["/c/D", "/c/D/A", "/c/D/A/x.txt", "/c/D/B", "/c/D/B/y.txt", "/c/E", "/c/E/z.txt", "/c/D/Ab",
                  "/c/D/A/S", "/c/D/A/S/w.txt", "/c/E/A", "/c/D/B/"]
        for vuelta in range(300):
            entradas = []
            for i in range(azar.randint(1, 9)):
                pasos = []
                for _ in range(azar.randint(1, 4)):
                    tipo = azar.choice(["creado", "movido", "copia", "en_papelera"])
                    if tipo == "movido":
                        pasos.append({"tipo": tipo, "de": azar.choice(sitios), "a": azar.choice(sitios)})
                    else:
                        pasos.append({"tipo": tipo, "real": azar.choice(sitios), "carpeta": azar.random() < 0.5})
                entradas.append({"id": f"d{i + 1}", "texto": f"fila {i + 1}", "pasos": pasos,
                                 "deshecho": azar.random() < 0.15})
            ids = None if vuelta % 2 else {f"d{azar.randint(1, 9)}" for _ in range(3)}
            with self.subTest(vuelta=vuelta):
                self.assertEqual({k: v["id"] for k, v in B._bloqueos(entradas, ids).items()},
                                 {k: v["id"] for k, v in _bloqueos_a_mano(entradas, ids).items()})

    def test_diario_grande_sin_esperar(self):
        import time
        entradas = []
        for i in range(30):
            pasos = [{"tipo": "movido", "de": f"/c/Descargas/f{i}_{k}.pdf", "a": f"/c/Descargas/PDF/f{i}_{k}.pdf",
                      "carpeta": False, "bytes": 5, "mtime": 7} for k in range(60)]
            entradas.append({"id": f"d{i + 1}", "cuando": "x", "tarea": "t", "op": "archivos.ordenar",
                             "texto": "Ordenar", "pasos": pasos, "deshecho": False})
        B._escribir_json("diario.json", {"n": 30, "entradas": entradas})
        llamadas = []
        dentro = B._dentro

        def cuenta(*a):
            llamadas.append(1)
            return dentro(*a)
        t0 = time.monotonic()
        with mock.patch.object(B, "_dentro", cuenta):
            lista = B.lo_hecho(B.TOPE_DIARIO)
            B.bloqueos([e["id"] for e in lista[:40]])
        self.assertLess(len(llamadas), 1000, "se compara cada ruta con cada ruta de cada fila")
        self.assertLess(time.monotonic() - t0, 20)
        self.assertTrue(all(e["se_puede"] for e in lista))


class _GioFalso:
    """Lo justo de Gio para `pc_base._PapeleraGio`, con una papelera que es una carpeta de la prueba: los nombres se
    reutilizan (como al vaciarla) y cada cosa lleva su sitio de origen y su fecha de borrado (`fecha`, que la prueba
    puede adelantar)."""

    class Error(Exception):
        def matches(self, *a):
            return False

    class FileQueryInfoFlags:
        NONE, NOFOLLOW_SYMLINKS = 0, 1

    class FileCopyFlags:
        NOFOLLOW_SYMLINKS = 1

    class FileType:
        REGULAR, DIRECTORY = 1, 2

    IOErrorEnum = mock.Mock()

    def __init__(self, carpeta):
        self.carpeta = carpeta
        os.makedirs(carpeta, exist_ok=True)
        self.orig, self.borrado = {}, {}
        self.adelanto = 0
        gio = self

        class Info:
            def __init__(i, nombre):
                i.n = nombre
                i.st = os.lstat(os.path.join(gio.carpeta, nombre))

            def get_name(i):
                return i.n

            def get_attribute_byte_string(i, k):
                return gio.orig[i.n]

            def get_attribute_as_string(i, k):
                return datetime.fromtimestamp(gio.borrado[i.n]).isoformat(timespec="seconds")

            def get_file_type(i):
                return gio.FileType.DIRECTORY if stat.S_ISDIR(i.st.st_mode) else gio.FileType.REGULAR

            def get_size(i):
                return i.st.st_size

            def get_attribute_uint64(i, k):
                return int(i.st.st_mtime)

            def get_attribute_boolean(i, k):
                return True

        class File:
            def __init__(f, ruta=None, uri=None):
                f.ruta, f.uri = ruta, uri

            @staticmethod
            def new_for_path(r):
                return File(ruta=r)

            @staticmethod
            def new_for_uri(u):
                return File(uri=u)

            def nombre(f):
                return f.uri[len("trash:///"):]

            def query_info(f, *a):
                if f.ruta is not None:
                    return Info.__new__(Info)
                if f.nombre() not in gio.orig:
                    raise gio.Error("no está")
                return Info(f.nombre())

            def trash(f, _):
                n = os.path.basename(f.ruta)
                os.rename(f.ruta, os.path.join(gio.carpeta, n))
                gio.orig[n], gio.borrado[n] = f.ruta, time.time() + gio.adelanto

            def move(f, destino, *a):
                os.rename(os.path.join(gio.carpeta, f.nombre()), destino.ruta)
                gio.orig.pop(f.nombre())

            def enumerate_children(f, *a):
                return [Info(n) for n in sorted(gio.orig)]

            def get_child(f, n):
                return File(uri="trash:///" + n)

            def get_uri(f):
                return f.uri
        self.File = File

    def vaciar(self):
        for n in list(self.orig):
            os.unlink(os.path.join(self.carpeta, n))
        self.orig.clear()

    def tirar(self, real):
        self.File.new_for_path(real).trash(None)


class PapeleraDeVerdad(Caso):
    """(I.1) «Deshacer» de «tirar a la papelera» saca LO QUE TIRÓ esa fila, no otra cosa con el mismo nombre que haya
    ahora en la papelera (la papelera de verdad, `_PapeleraGio`, con un Gio de mentira)."""

    def setUp(self):
        super().setUp()
        self.gio = _GioFalso(os.path.join(self.base, "papelera-gio"))
        for p in (mock.patch.object(B, "PAPELERA", B._PapeleraGio()),
                  mock.patch.object(B._PapeleraGio, "_gio", lambda _s: (None, self.gio, self.gio))):
            p.start()
            self.addCleanup(p.stop)
        self.real = os.path.join(self.docs, "ASIX", "notas.csv")

    def tirar(self):
        s = self.sesion(peticion="tira notas.csv a la papelera")
        _, d = self.hecho(s, {"op": "archivos.papelera", "refs": ["documentos/ASIX/notas.csv"]})
        self.assertFalse(os.path.lexists(self.real))
        return s, d

    def otro_de_la_persona(self, texto, adelanto=0):
        self.gio.vaciar()
        with open(self.real, "w", encoding="utf-8") as f:
            f.write(texto)
        self.gio.adelanto = adelanto
        self.gio.tirar(self.real)

    def test_lo_suyo_vuelve(self):
        with open(self.real, "rb") as f:
            antes = f.read()
        s, d = self.tirar()
        r = self.deshacer(s, d)
        self.assertEqual(r["estado"], "hecho", r["obs"])
        with open(self.real, "rb") as f:
            self.assertEqual(f.read(), antes)

    def test_otro_con_el_mismo_nombre_y_otro_tamano_no_sale(self):
        s, d = self.tirar()
        self.otro_de_la_persona("trabajo nuevo de la persona, más largo que el de antes\n")
        r = self.deshacer(s, d)
        self.assertEqual(r["estado"], "no_puedo", r["obs"])
        self.assertEqual(r["texto"], B.t("deshacer_cambiado", "es", vista="~/Documentos/ASIX/notas.csv"))
        self.assertFalse(os.path.lexists(self.real))
        self.assertEqual(list(self.gio.orig), ["notas.csv"])

    def test_otro_tirado_mucho_despues_no_sale(self):
        with open(self.real, encoding="utf-8") as f:
            igual = f.read()
        s, d = self.tirar()
        self.otro_de_la_persona(igual, adelanto=3600)          # (el mismo tamaño, pero tirado una hora después)
        r = self.deshacer(s, d)
        self.assertEqual(r["estado"], "no_puedo", r["obs"])
        self.assertFalse(os.path.lexists(self.real))

    def test_sin_su_direccion_no_se_saca_la_mas_nueva(self):
        s, d = self.tirar()
        ruta = os.path.join(self.datos, "asistente", "pc", "diario.json")
        with open(ruta, encoding="utf-8") as f:
            j = json.load(f)
        for e in j["entradas"]:
            for p in e["pasos"]:
                p["apunte"]["uri"] = ""
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump(j, f)
        r = self.deshacer(s, d)
        self.assertEqual(r["estado"], "no_puedo", r["obs"])
        self.assertFalse(os.path.lexists(self.real))


# ================================================================ I.3, copiar o mover con otro nombre

class OtroNombre(Caso):
    def test_copiar_con_otro_nombre_es_una_tarjeta_y_una_fila(self):
        self.casa.escribir("Documentos/ASIX/notas.txt", "Notas de la práctica.\n")
        antes = self.foto()
        s = self.sesion(peticion="haz una copia de notas.txt que se llame notas-copia.txt")
        r = self.pedir(s, {"op": "archivos.copiar", "refs": ["documentos/ASIX/notas.txt"], "a": "documentos/ASIX",
                           "nombre": "notas-copia.txt"})
        tarjetas = 0
        while r["estado"] == "necesita_permiso":
            tarjetas += 1
            self.assertIn("notas-copia.txt", r["tarjeta"]["titulo"] + "\n".join(r["tarjeta"]["cuerpo"]))
            r = self.responder(s, r, "vez")
        self.assertEqual(r["estado"], "hecho", r["obs"])
        self.assertLessEqual(tarjetas, 1)
        self.assertEqual(len(r["hechos"]), 1)
        self.assertEqual(r["texto"].split("\n")[0].split(" COMPROBADO")[0][:200].count("notas-copia.txt") >= 1, True)
        self.assertTrue(os.path.isfile(os.path.join(self.docs, "ASIX", "notas-copia.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.docs, "ASIX", "notas (2).txt")))
        self.assertEqual(len([f for f in s.diario() if not f.get("vista")]), 1)
        r = self.deshacer(s, r["hechos"][0]["deshacer"])
        self.assertEqual(r["estado"], "hecho", r["obs"])
        self.assertEqual(self.foto(), antes)

    def test_con_otro_nombre_que_ya_existe_no_pisa_ni_cambia_el_nombre(self):
        s = self.sesion(peticion="copia notas.csv a Documentos/ASIX con el nombre apuntes.txt")
        foto = self.foto()
        r = self.todo_si(s, self.pedir(s, {"op": "archivos.copiar", "refs": ["documentos/ASIX/notas.csv"],
                                            "a": "documentos/ASIX", "nombre": "apuntes.txt"}))
        self.assertEqual(r["estado"], "no_puedo", r["obs"])
        self.assertEqual(self.foto(), foto)

    def test_mover_con_otro_nombre(self):
        s = self.sesion(peticion="mueve notas.csv a Descargas y llámalo notas-2025.csv")
        antes = self.foto()
        _, d = self.hecho(s, {"op": "archivos.mover", "refs": ["documentos/ASIX/notas.csv"], "a": "descargas",
                              "nombre": "notas-2025.csv"})
        self.assertTrue(os.path.isfile(os.path.join(self.descargas, "notas-2025.csv")))
        self.assertFalse(os.path.exists(os.path.join(self.docs, "ASIX", "notas.csv")))
        self.assertEqual(self.deshacer(s, d)["estado"], "hecho")
        self.assertEqual(self.foto(), antes)

    def test_nombre_solo_con_una_cosa(self):
        self.casa.escribir("Documentos/ASIX/b.txt", "b\n")
        s = self.sesion(peticion="copia notas.csv y b.txt a Descargas con el nombre x.txt")
        foto = self.foto()
        r = self.todo_si(s, self.pedir(s, {"op": "archivos.copiar", "a": "descargas", "nombre": "x.txt",
                                            "refs": ["documentos/ASIX/notas.csv", "documentos/ASIX/b.txt"]}))
        self.assertEqual(r["estado"], "no_puedo", r["obs"])
        self.assertIn("«nombre» solo vale con una sola cosa", r["obs"])
        self.assertEqual(self.foto(), foto)

    def test_lo_ensenan_la_pista_y_las_guias(self):
        self.assertIn("nombre", P.PISTAS[("archivos", "copiar")])
        self.assertIn("nombre", P.PISTAS[("archivos", "mover")])
        self.assertIn("nombre", A.OPS["copiar"]["args"])
        self.assertIn("nombre", A.OPS["mover"]["args"])
        base = os.path.join(os.path.dirname(os.path.abspath(P.__file__)), "instrucciones")
        for n in ("pc.md", "pc-mixta.md", "pc-local.md"):
            with open(os.path.join(base, n), encoding="utf-8") as f:
                texto = f.read()
            self.assertRegex(texto, r"(?i)copiar[^\n]*otro nombre[^\n]*UNA operación|otro nombre[^\n]*UNA operación", n)


# ================================================================ I.4, los textos

class Textos(testkit_pc.CasoPC):
    def test_singular_y_plural_de_lo_que_hay(self):
        for idioma, uno, dos in (("es", "1 título", "2 títulos"), ("ca", "1 títol", "2 títols"),
                                 ("en", "1 heading", "2 headings")):
            self.assertEqual(D._cuantos("r_titulos", 1, idioma), uno)
            self.assertEqual(D._cuantos("r_titulos", 2, idioma), dos)
        self.assertEqual(D._cuantos("r_palabras", 1, "es"), "1 palabra")
        self.assertEqual(D._cuantos("r_tablas", 1, "es"), "1 tabla")
        self.assertEqual(D._cuantos("r_diapos", 1, "en"), "1 slide")

    def test_las_paginas_para_la_persona(self):
        self.assertEqual(D._paginas_texto([1], "es"), "1")
        self.assertEqual(D._paginas_texto([1, 3], "es"), "1 y 3")
        self.assertEqual(D._paginas_texto([1, 3], "ca"), "1 i 3")
        self.assertEqual(D._paginas_texto([1, 2, 3, 5, 7], "en"), "1-3, 5 and 7")

    def test_describir_sacar_paginas_sin_corchetes(self):
        # (H20) la lista llega ya validada (paginas: [1]) y validar puede pasar dos veces: nunca «[1]»
        for paginas, idioma, trozo in (([1], "es", "Sacar la página 1 de"), ([1, 3], "es", "Sacar las páginas 1 y 3 de"),
                                       ([2], "ca", "Treure la pàgina 2 de"), ([4, 5], "en", "Take pages 4-5 of")):
            a = {"paginas": paginas, "_paginas": str(paginas), "_vista": "~/Documentos/x.pdf", "_destino": "~/Documentos/y.pdf"}
            t = D.describir("sacar_paginas", a, idioma)
            self.assertIn(trozo, t)
            self.assertNotIn("[", t)

    def test_describir_crear_en_singular(self):
        # (H19) «1 título, 24 palabras», no «1 títulos»
        t = D.describir("crear", {"_vista": "~/Documentos/x.docx", "_resumen": {"titulos": 1, "palabras": 24, "tablas": 1}})
        self.assertIn("1 título, 24 palabras, 1 tabla", t)
        self.assertNotIn("1 títulos", t)

    def test_que_se_ha_copiado(self):
        self.assertEqual(A._cuantas_cosas(["archivo"], "es"), "1 archivo")
        self.assertEqual(A._cuantas_cosas(["archivo", "archivo"], "es"), "2 archivos")
        self.assertEqual(A._cuantas_cosas(["carpeta"], "ca"), "1 carpeta")
        self.assertEqual(A._cuantas_cosas(["archivo", "carpeta", "carpeta"], "en"), "1 file and 2 folders")

    def test_he_deshecho_sin_dos_puntos(self):
        for idioma in B.IDIOMAS:
            self.assertNotIn("..", B.t("deshecho", idioma, texto=B._sin_punto("Mover «a.txt» a «Fotos».")))
        self.assertEqual(B._sin_punto("Copiar x."), "Copiar x")

    def test_los_textos_de_deshacer_en_tres_idiomas_y_sin_codigos(self):
        for clave in ("deshacer_cambiado", "deshacer_ocupado", "deshacer_falta", "deshacer_lleno", "deshacer_lleno_1",
                      "deshacer_viejo", "deshacer_sistema", "deshaz_antes"):
            fila = B.TEXTOS[clave]
            self.assertEqual(len(fila), 3, clave)
            for t in fila:
                self.assertIsNone(CODIGOS.search(t), (clave, t))
        self.assertEqual(B.t("deshaz_antes", "es", texto="Mover x"), "Deshaz antes: «Mover x».")


if __name__ == "__main__":
    unittest.main()
