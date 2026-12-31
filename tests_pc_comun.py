"""Pruebas comunes a TODAS las piezas del ordenador (archivos, documentos, sistema, órdenes, ventanas, navegador).

Lo que tiene que cumplir cualquier pieza, mirado igual en todas: `validar` nunca revienta (ni con argumentos que no
son un objeto, ni con «inf», «nan» o números enormes) y contesta siempre (args, None) o (None, motivo); lo que sale de
`validar` vuelve a valer si se valida otra vez (quien llama puede pasar a `hacer` lo ya validado); y una respuesta
con tarjeta lleva siempre el estado «necesita_permiso». Nada de aquí toca el ordenador: carpeta de mentira y dobles.
"""
import testkit  # noqa: F401
import testkit_pc
import json
import math
import unittest

import pc_archivos as A
import pc_base as B
import pc_docs as D
import pc_navegador as N
import pc_orden as O
import pc_sistema as S
import pc_ventanas as W

PIEZAS = {"archivos": A, "docs": D, "sistema": S, "orden": O, "ventanas": W, "navegador": N, "base": B}

# argumentos raros que un modelo pequeño manda de verdad
RAROS_FUERA = ("texto", 5, True, [1, 2], ("a",), 3.5)
RAROS_DENTRO = ({"desde": "inf"}, {"desde": float("inf")}, {"segundos": float("nan")}, {"segundos": "inf"},
                {"pagina": 10 ** 400}, {"n": "nan"}, {"veces": float("-inf")}, {"dias": "1e999"},
                {"mayor_mb": "nan"}, {"ruta": 5}, {"ref": ["a1"]}, {"url": {"x": 1}}, {"orden": 7},
                {"paginas": [True]}, {"reglas": {"pdf": 5}}, {"pasos": "pulsar"}, {"valor": float("inf")})


class Contrato(testkit_pc.CasoPC):

    def _forma(self, salida, que):
        self.assertIsInstance(salida, tuple, que)
        self.assertEqual(len(salida), 2, que)
        args, motivo = salida
        if args is None:
            self.assertIsInstance(motivo, str, que)
            self.assertTrue(motivo.strip(), que)
        else:
            self.assertIsInstance(args, dict, que)
            self.assertIsNone(motivo, que)

    def test_validar_nunca_revienta(self):
        for nombre, mod in PIEZAS.items():
            for op in mod.OPS:
                for raro in RAROS_FUERA:
                    que = f"{nombre}.{op} {raro!r}"
                    salida = mod.validar(op, raro, self.ctx)
                    self._forma(salida, que)
                    self.assertIsNone(salida[0], que)
                for raro in RAROS_DENTRO:
                    self._forma(mod.validar(op, dict(raro), self.ctx), f"{nombre}.{op} {raro!r}")
                self._forma(mod.validar(op, None, self.ctx), f"{nombre}.{op} None")
            self._forma(mod.validar("op-que-no-existe", {}, self.ctx), nombre)

    def test_ningun_numero_imposible_pasa(self):
        """Lo que sí pasa de `validar` no lleva nunca inf ni nan (ni números que no caben)."""
        def limpio(v):
            if isinstance(v, float):
                return math.isfinite(v)
            if isinstance(v, int) and not isinstance(v, bool):
                return abs(v) < 10 ** 15
            if isinstance(v, dict):
                return all(limpio(x) for x in v.values())
            if isinstance(v, (list, tuple)):
                return all(limpio(x) for x in v)
            return True
        for nombre, mod in PIEZAS.items():
            for op in mod.OPS:
                for raro in RAROS_DENTRO:
                    args, _ = mod.validar(op, dict(raro), self.ctx)
                    if args is not None:
                        self.assertTrue(limpio(args), f"{nombre}.{op} {raro!r} -> {args!r}")

    def test_hacer_con_lo_que_no_vale(self):
        """Con lo que `validar` rechaza, `hacer` contesta «no_puedo» con la forma de siempre, sin lanzar nada, y al
        alumno le habla en su idioma (el motivo exacto va solo en `obs`, para el modelo)."""
        for idioma in ("es", "ca", "en"):
            ctx, _ = testkit_pc.ctx_falso(idioma)
            ctx.concedido = self.ctx.concedido
            for nombre, mod in PIEZAS.items():
                if nombre == "base":
                    continue
                for op in mod.OPS:
                    for raro in RAROS_FUERA + RAROS_DENTRO:
                        if mod.validar(op, raro, ctx)[0] is not None:
                            continue                       # (lo que vale ya lo prueba cada pieza con sus dobles)
                        r = mod.hacer(op, raro, ctx)
                        que = f"{nombre}.{op} {raro!r} ({idioma})"
                        self.assertEqual(set(r), set(B.CLAVES_RESULTADO), que)
                        self.assertEqual(r["estado"], "no_puedo", que)
                        self.assertTrue(r["obs"], que)
                        json.dumps(r)
                        if idioma != "es" and not (nombre == "orden" and op == "orden"):
                            self.assertNotIn("tiene que", r["texto"], que)      # (nada del motivo en castellano)
        self.assertEqual(self.lanzador.llamadas, [])


class DosVeces(testkit_pc.CasoPC):
    """`validar(validar(x)[0])` da lo mismo que `validar(x)`: lo normalizado vuelve a valer."""

    def casos(self):
        self.conceder("~/Documentos/ASIX")
        self.conceder("~/Descargas")
        c = A.ref_para("~/Documentos/ASIX", self.ctx, "leer")[0]
        a = A.ref_para("~/Documentos/ASIX/apuntes.txt", self.ctx, "leer")[0]
        d = A.ref_para("~/Descargas", self.ctx, "leer")[0]
        z = A.ref_para("~/Descargas/paquete.zip", self.ctx, "leer")[0]
        return [
            (A, "listar", {"ref": c, "orden": "fecha", "tipo": "txt"}), (A, "listar", {"ref": "descargas", "desde": "2"}),
            (A, "buscar", {"nombre": "ap", "contiene": "redes", "dias": "3", "mayor_mb": "0,5", "en": "descargas"}),
            (A, "buscar", {"tipo": "imagenes", "en": "descargas"}), (A, "leer", {"ref": a, "desde": "2"}), (A, "info", {"ref": a}),
            (A, "crear_carpeta", {"nombre": "N", "en": c}), (A, "escribir", {"nombre": "x.txt", "texto": "h", "pisar": "si"}),
            (A, "añadir", {"ref": a, "texto": "x"}), (A, "cambiar_texto", {"ref": a, "buscar": "Tema", "poner": "T", "todas": "sí"}),
            (A, "renombrar", {"ref": a, "nombre": "b.txt"}), (A, "mover", {"refs": a + "," + z, "a": d}),
            (A, "copiar", {"refs": [a], "destino": c}), (A, "ordenar", {"ref": d, "por": "extension"}),
            (A, "ordenar", {"ref": d, "reglas": "pdf=P; jpg png=F; *.iso=Discos"}),
            (A, "comprimir", {"refs": [a, z], "nombre": "q", "formato": "tgz"}), (A, "descomprimir", {"ref": z, "en": d}),
            (A, "papelera", {"refs": [a]}),
            (D, "leer", {"ruta": "~/Documentos/ASIX/trabajo.docx", "desde": "5", "pagina": "2"}),
            (D, "leer", {"archivo": "~/Documentos/ASIX/trabajo.docx"}),
            (D, "crear", {"ruta": "~/Documentos/ASIX/n", "formato": "Word", "contenido": "# x", "reemplazar": "sí"}),
            (D, "crear", {"ruta": "~/Documentos/ASIX/n.csv", "formato": "csv", "contenido": [["a", "b"], [1, 2]]}),
            (D, "convertir", {"ruta": "~/Documentos/ASIX/trabajo.docx", "a": "PDF", "destino": "~/Documentos/ASIX/z"}),
            (D, "juntar_pdf", {"rutas": ["~/Descargas/informe.pdf", "~/Descargas/informe.pdf"], "destino": "~/Documentos/ASIX/j"}),
            (D, "sacar_paginas", {"ruta": "~/Descargas/informe.pdf", "paginas": "3,1-2"}),
            (D, "separar_pdf", {"ruta": "~/Descargas/informe.pdf"}),
            (S, "ping", {"destino": "192.168.1.1", "veces": "3"}), (S, "procesos", {"orden": "CPU", "n": "5"}),
            (S, "servicios", {"nombre": "ssh", "de": "usuario"}),
            (O, "orden", {"orden": "ip -br a", "carpeta": "practicas", "segundos": "20"}), (O, "orden", {"orden": "git status"}),
            (O, "instalar", {"nombre": "nmap", "fuente": "apt"}), (O, "desinstalar", {"nombre": "nmap"}),
            (O, "descargar", {"url": "https://ejemplo.org/a.zip", "nombre": "a.zip"}),
            (O, "ajuste", {"clave": "tema_oscuro", "valor": "sí"}), (O, "ajuste", {"clave": "tamano_letra", "valor": "1,2"}),
            (N, "abrir", {"url": "https://ejemplo.org/x"}), (N, "abrir", {"ref": a}),
            (N, "leer", {"que": "texto", "pagina": "2"}), (N, "esperar", {"segundos": "3"}),
            (W, "esperar", {"segundos": "3"}), (W, "abiertas", {}),
        ]

    def test_lo_validado_vale_otra_vez(self):
        self.sistema.programas.update({"ip", "git", "nmap", "apt", "pkexec", "pkcon", "gsettings"})
        malos = []
        for mod, op, args in self.casos():
            v, m = mod.validar(op, args, self.ctx)
            if v is None:
                malos.append(f"{mod.__name__}.{op}: no pasa la primera vez ({m})")
                continue
            w, m2 = mod.validar(op, v, self.ctx)
            if w is None:
                malos.append(f"{mod.__name__}.{op}: lo validado no vuelve a valer ({m2})")
                continue
            sin = lambda x: {k: y for k, y in x.items() if not k.startswith("_")}  # noqa: E731
            if sin(v) != sin(w):
                malos.append(f"{mod.__name__}.{op}: cambia al validar otra vez: {sin(v)} -> {sin(w)}")
        self.assertEqual(malos, [])


class Tarjetas(testkit_pc.CasoPC):
    def test_con_tarjeta_siempre_necesita_permiso(self):
        """Toda respuesta que trae tarjeta (`permiso`) va con el estado «necesita_permiso», en todas las piezas."""
        self.conceder("~/Descargas")
        vistos = []
        for mod, op, args in ((A, "listar", {"ref": "documentos"}), (A, "ordenar", {"ref": "descargas"}),
                              (D, "leer", {"ruta": "~/Documentos/ASIX/trabajo.docx"})):
            r = mod.hacer(op, args, self.ctx)
            vistos.append(r["estado"])
            if r["permiso"] is not None:
                self.assertEqual(r["estado"], "necesita_permiso", (op, r["obs"]))
        self.sistema.programas.add("git")
        r = O.hacer("orden", {"orden": "git init", "carpeta": "~/practiques/T1"}, self.ctx)
        if r["permiso"] is not None and r["permiso"]["tipo"] == "carpeta":
            B.responder_tarjeta(r["permiso"], "si", self.ctx)
            r = O.hacer("orden", {"orden": "git init", "carpeta": "~/practiques/T1"}, self.ctx)
        self.assertEqual((r["estado"], r["permiso"]["tipo"]), ("necesita_permiso", "orden"))
        self.assertIn("necesita_permiso", vistos)


if __name__ == "__main__":
    unittest.main()
