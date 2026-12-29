"""Pruebas de buscar.py: nada sale a la red (la puerta `_abrir` o el abridor de urllib se sustituyen por respuestas de mentira)
y la carpeta de datos es la temporal de testkit."""
import os
import testkit  # noqa: F401
import gzip
import io
import json
import shutil
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import buscar
import conversaciones
import core
import motores


def wiki_busqueda(*claves):
    return {"pages": [{"key": k, "title": k.replace("_", " "), "excerpt": "x", "description": "d"} for k in claves]}


def wiki_resumen(titulo, texto="Es un protocolo de comunicación que sirve para transferir páginas web entre equipos.", tipo="standard"):
    return {"type": tipo, "title": titulo, "extract": texto,
            "content_urls": {"desktop": {"page": "https://es.wikipedia.org/wiki/" + titulo}}}


class Falso:
    """Sustituye a `buscar._abrir`: contesta según un trozo de la dirección y apunta cada llamada."""

    def __init__(self, respuestas):
        self.respuestas = respuestas
        self.llamadas = []
        self.cuerpos = []

    def __call__(self, url, timeout=buscar.PLAZO, cuerpo=None):
        self.llamadas.append(url)
        self.cuerpos.append(cuerpo)
        for trozo, resp in self.respuestas:
            if trozo in url:
                return resp() if callable(resp) else resp
        return {}


class Base(unittest.TestCase):
    def setUp(self):
        d = conversaciones.carpeta()
        for f in ("busquedas.json", "busquedas-dia.json", "ajustes.json"):
            (d / f).unlink(missing_ok=True)
        buscar._hasta.clear()
        buscar._recientes.clear()
        buscar._clave_mala.update(huella="", hasta=0)
        motores.quitar_clave_buscador()      # (ninguna prueba arranca con la clave de otra)
        Path(core.CONF).parent.mkdir(parents=True, exist_ok=True)
        Path(core.CONF).write_text("", encoding="utf-8")

    def usar(self, respuestas):
        f = Falso(respuestas)
        p = mock.patch.object(buscar, "_abrir", f)
        p.start()
        self.addCleanup(p.stop)
        return f

    def wiki(self, lang="es", titulo="HTTP"):
        return [(f"{lang}.wikipedia.org/w/rest.php", wiki_busqueda(titulo)),
                (f"{lang}.wikipedia.org/api/rest_v1/page/summary/{titulo}", wiki_resumen(titulo))]


class Limpiar(Base):
    def test_quita_lo_personal(self):
        t = buscar.limpiar("error en 192.168.1.20 con aa:bb:cc:dd:ee:ff, alumne@srv:~$ ls /home/usuari/x C:\\Users\\anna\\doc "
                           "mail anna" "@" "correo.org prova 12345678901 password=hola123 fin")
        for malo in ("192.168", "aa:bb", "alumne@", "srv:", "usuari", "anna", "correo.org", "12345678901", "hola123"):
            self.assertNotIn(malo, t)
        self.assertIn("error en", t)
        self.assertIn("fin", t)

    def test_quitar_maquinas_y_alumno(self):
        t = buscar.limpiar("el servidor srv-uno no arranca en SRV-UNO", quitar=("srv-uno",))
        self.assertNotIn("srv-uno", t.lower())
        self.assertIn("servidor", t)
        core.save_student({"ALUMNE": "Marta", "COGNOM": "Ejemplez", "INICIALS": "ME", "USUARI": "mejemplo"})
        t = buscar.limpiar("fallo de marta ejemplez con mejemplo en apache")
        for malo in ("marta", "ejemplez", "mejemplo"):
            self.assertNotIn(malo, t.lower())
        self.assertIn("apache", t)

    def test_clave_larga_y_numeros(self):
        t = buscar.limpiar("token abc1234567890abcdefghij12 y 1234567 y 123456 y sk" "-AbCd1234AbCd1234AbCd1234")
        self.assertNotIn("abc1234567890", t)
        self.assertNotIn("1234567", t.replace("123456", ""))
        self.assertIn("123456", t)
        self.assertNotIn("sk-AbCd", t)

    def test_tope_120_sin_partir_palabras(self):
        t = buscar.limpiar("palabra " * 40 + "final")
        self.assertLessEqual(len(t), 120)
        self.assertTrue(all(w == "palabra" for w in t.split()))
        self.assertEqual(buscar.limpiar("x" * 300).__len__(), 120)       # sin espacios no hay dónde cortar: corta a 120
        self.assertEqual(buscar.limpiar(None), "")

    def test_si_falla_load_student_sigue(self):
        with mock.patch.object(core, "load_student", side_effect=RuntimeError):
            self.assertEqual(buscar.limpiar("hola mundo"), "hola mundo")


class Terminos(unittest.TestCase):
    def test_idiomas(self):
        c = [("Explica què és el protocol HTTP, com funciona i per a què serveix", "ca", "protocol HTTP"),
             ("Quin és el fitxer de configuració del servidor?", "ca", "fitxer de configuració del servidor"),
             ("Explica qué es el protocolo HTTP y para qué sirve", "es", "protocolo HTTP"),
             ("¿Cuál es el fichero de configuración?", "es", "fichero de configuración"),
             ("What is the HTTP protocol?", "en", "HTTP protocol"),
             ("Explain DNS", "en", "DNS")]
        for p, i, esperado in c:
            self.assertEqual(buscar.terminos(p, i), esperado, p)


class Puerta(Base):
    """`_abrir` de verdad, con un abridor de mentira en lugar de la red."""

    def abridor(self, cuerpo=None, error=None, url_final=None, cab=None):
        class Resp:
            def __init__(s):
                s.headers = cab or {}

            def __enter__(s):
                return s

            def __exit__(s, *a):
                return False

            def read(s, n=-1):      # como una respuesta de verdad: el cuerpo una vez y luego nada
                d, s.cuerpo = s.__dict__.get("cuerpo", cuerpo), b""
                return d

            def geturl(s):
                return url_final or "https://es.wikipedia.org/x"
        op = mock.Mock()
        op.vistas = []

        def abrir(req, timeout=None):
            op.vistas.append((req, timeout))
            if error:
                raise error
            return Resp()
        op.open = abrir
        p = mock.patch.object(buscar, "_opener", op)
        p.start()
        self.addCleanup(p.stop)
        return op

    def test_user_agent_plazo_y_gzip(self):
        op = self.abridor(gzip.compress(b'{"a": 1}'), cab={"Content-Encoding": "gzip"})
        self.assertEqual(buscar._abrir("https://es.wikipedia.org/w/rest.php?q=a", timeout=99), {"a": 1})
        req, plazo = op.vistas[0]
        self.assertLessEqual(plazo, 6)
        ua = req.get_header("User-agent")
        self.assertIn("https://github.com/joel2008RN/scripts-asix", ua)
        self.assertTrue(ua.startswith("ScriptsASIX/"))
        self.assertNotIn("@", ua)
        self.assertNotIn(str(Path.home()), ua)
        self.assertEqual(req.get_header("Accept-encoding"), "gzip")

    def test_gzip_sin_cabecera_y_sin_comprimir(self):
        self.abridor(gzip.compress(b'{"b": 2}'))
        self.assertEqual(buscar._abrir("https://api.stackexchange.com/2.3/x"), {"b": 2})
        self.abridor(b'{"c": 3}')
        self.assertEqual(buscar._abrir("https://api.stackexchange.com/2.3/x"), {"c": 3})

    def test_rechaza_http_y_dominios_ajenos(self):
        op = self.abridor(b"{}")
        for u in ("http://es.wikipedia.org/x", "https://example.com/x", "https://wikipedia.org.malo.com/x",
                  "https://usuario" "@" "es.wikipedia.org/x", "https://es.wikipedia.org:8443/x", "ftp://es.wikipedia.org/", ""):
            self.assertEqual(buscar._abrir(u), {}, u)
        self.assertEqual(op.vistas, [])

    def test_redireccion_a_otro_dominio(self):
        self.abridor(b'{"a": 1}', url_final="https://example.com/x")
        self.assertEqual(buscar._abrir("https://es.wikipedia.org/x"), {})
        h = buscar._SoloMismoDominio()
        req = mock.Mock(full_url="https://es.wikipedia.org/x")
        self.assertIsNone(h.redirect_request(req, None, 302, "", {}, "https://example.com/x"))
        self.assertIsNone(h.redirect_request(req, None, 302, "", {}, "http://es.wikipedia.org/x"))

    def test_nunca_lanza(self):
        for e in (OSError("sin red"), TimeoutError(), urllib.error.URLError("x"), ValueError("raro"),
                  urllib.error.HTTPError("https://es.wikipedia.org/", 500, "x", {}, None)):
            self.abridor(error=e)
            self.assertEqual(buscar._abrir("https://es.wikipedia.org/x"), {})
        self.abridor(b"esto no es json")
        self.assertEqual(buscar._abrir("https://es.wikipedia.org/x"), {})
        self.abridor(b"[1, 2]")
        self.assertEqual(buscar._abrir("https://es.wikipedia.org/x"), {})
        self.abridor(b"\x1f\x8bbasura")
        self.assertEqual(buscar._abrir("https://es.wikipedia.org/x"), {})

    def test_429_con_retry_after(self):
        e = urllib.error.HTTPError("https://es.wikipedia.org/", 429, "x", {"Retry-After": "120"}, None)
        self.abridor(error=e)
        with mock.patch.object(buscar, "_ahora", return_value=1000.0):
            self.assertEqual(buscar._abrir("https://es.wikipedia.org/x"), {})
            self.assertTrue(buscar._en_espera("wikipedia"))
        with mock.patch.object(buscar, "_ahora", return_value=1119.0):
            self.assertTrue(buscar._en_espera("wikipedia"))
        with mock.patch.object(buscar, "_ahora", return_value=1121.0):
            self.assertFalse(buscar._en_espera("wikipedia"))
        buscar._hasta.clear()
        self.abridor(error=urllib.error.HTTPError("https://es.wikipedia.org/", 429, "x", {}, None))
        with mock.patch.object(buscar, "_ahora", return_value=1000.0):
            buscar._abrir("https://es.wikipedia.org/x")
            self.assertEqual(buscar._hasta["wikipedia"], 1000.0 + buscar.ESPERA_429)

    def test_429_no_se_vuelve_a_llamar(self):
        buscar._hasta["wikipedia"] = buscar._ahora() + 100
        f = self.usar(self.wiki())
        self.assertEqual(buscar.teoria("Explica què és HTTP", "es"), [])
        self.assertEqual(f.llamadas, [])


class Teoria(Base):
    def test_resultado_y_formas(self):
        f = self.usar(self.wiki())
        r = buscar.teoria("Explica qué es el protocolo HTTP", "es")
        self.assertEqual(len(r), 1)
        s = r[0]
        self.assertEqual(set(s), {"sitio", "titulo", "url", "licencia", "autor", "extracto", "idioma", "consulta"})
        self.assertEqual((s["sitio"], s["idioma"], s["licencia"]), ("Wikipedia", "es", "CC BY-SA 4.0"))
        self.assertLessEqual(len(s["extracto"]), 800)
        self.assertTrue(all(u.startswith("https://") for u in f.llamadas))
        self.assertTrue(f.llamadas[0].endswith("/page/summary/HTTP"), f.llamadas[0])      # (unas siglas: primero su página)

    def test_lo_que_sale_va_limpio(self):
        core.save_student({"ALUMNE": "Marta", "COGNOM": "Ejemplez", "INICIALS": "ME", "USUARI": "mejemplo"})
        f = self.usar(self.wiki())
        buscar.teoria("explica qué es apache en 10.0.0.5 de marta alumne@srv:~$ 123456789", "es")
        for u in f.llamadas:
            for malo in ("10.0.0", "marta", "alumne", "123456789"):
                self.assertNotIn(malo, u.lower())

    def test_cache_evita_segunda_llamada(self):
        f = self.usar(self.wiki())
        a = buscar.teoria("qué es HTTP", "es")
        n = len(f.llamadas)
        self.assertGreater(n, 0)
        b = buscar.teoria("qué es HTTP", "es")
        self.assertEqual(a, b)
        self.assertEqual(len(f.llamadas), n)
        t = {}
        buscar.teoria("qué es HTTP", "es", t)
        self.assertNotIn("consultas_web", t)         # lo que sale de la caché no gasta cupo
        buscar._cache_leer  # existe
        arch = conversaciones.carpeta() / "busquedas.json"
        self.assertTrue(arch.exists())
        self.assertEqual(oct(arch.stat().st_mode & 0o777), "0o600")

    def test_cache_caduca_y_archivo_roto(self):
        f = self.usar(self.wiki())
        buscar.teoria("qué es HTTP", "es")
        n = len(f.llamadas)
        with mock.patch.object(buscar, "_ahora", return_value=buscar._ahora() + 31 * 86400):
            buscar.teoria("qué es HTTP", "es")
        self.assertGreater(len(f.llamadas), n)
        (conversaciones.carpeta() / "busquedas.json").write_text("{roto", encoding="utf-8")
        n = len(f.llamadas)
        self.assertEqual(len(buscar.teoria("qué es HTTP", "es")), 1)
        self.assertGreater(len(f.llamadas), n)
        self.assertEqual(json.loads((conversaciones.carpeta() / "busquedas.json").read_text())["v"], 1)

    def test_cache_500_entradas(self):
        for i in range(buscar.MAX_CACHE + 20):
            buscar._cache_guardar(f"k{i}", [])
        ent = json.loads((conversaciones.carpeta() / "busquedas.json").read_text())["entradas"]
        self.assertEqual(len(ent), buscar.MAX_CACHE)
        self.assertIn(f"k{buscar.MAX_CACHE + 19}", ent)

    def test_de_ca_cae_a_es_y_a_en(self):
        f = self.usar([("ca.wikipedia.org", {"pages": []})] + self.wiki("es"))
        r = buscar.teoria("Què és HTTP", "ca")
        self.assertEqual(r[0]["idioma"], "es")
        self.assertIn("ca.wikipedia.org", f.llamadas[0])
        f = self.usar([("ca.wikipedia.org", {"pages": []}), ("es.wikipedia.org", {"pages": []})] + self.wiki("en", "Gopher"))
        buscar._recientes.clear()
        r = buscar.teoria("Què és el protocol Gopher", "ca")
        self.assertEqual(r[0]["idioma"], "en")
        self.assertEqual([u.split("/")[2].split(".")[0] for u in f.llamadas if "search/page" in u], ["ca", "es", "en"])

    def test_desambiguacion_y_sin_red(self):
        self.usar([("rest.php", wiki_busqueda("HTTP")), ("summary", wiki_resumen("HTTP", tipo="disambiguation"))])
        self.assertEqual(buscar.teoria("qué es HTTP", "es"), [])
        self.usar([])
        buscar._recientes.clear()
        self.assertEqual(buscar.teoria("qué es FTP", "es"), [])          # `{}`: sin red, JSON roto, 429… → [] sin lanzar

    def test_tarea_apunta_consultas(self):
        self.usar(self.wiki())
        t = {}
        buscar.teoria("qué es HTTP", "es", t)
        self.assertEqual(len(t["consultas_web"]), 1)
        self.assertEqual(set(t["consultas_web"][0]), {"sitio", "consulta", "url"})
        self.assertTrue(t["consultas_web"][0]["url"].startswith("https://es.wikipedia.org/"))

    def test_tope_por_tarea(self):
        f = self.usar(self.wiki())
        t = {"consultas_web": [{"sitio": "Wikipedia (es)", "consulta": str(i), "url": "u"} for i in range(buscar.TOPE_TAREA)]}
        self.assertEqual(buscar.teoria("qué es HTTP", "es", t), [])
        self.assertEqual(f.llamadas, [])
        t = {"consultas_web": [{"sitio": "Wikipedia (es)", "consulta": str(i), "url": "u"} for i in range(buscar.TOPE_TAREA - 1)]}
        self.assertEqual(len(buscar.teoria("qué es HTTP", "es", t)), 1)
        self.assertEqual(len(t["consultas_web"]), buscar.TOPE_TAREA)

    def test_tope_por_dia(self):
        f = self.usar(self.wiki())
        buscar._escribir_json("busquedas-dia.json", {"dia": buscar._hoy(), "n": buscar.TOPE_DIA})
        self.assertEqual(buscar.teoria("qué es HTTP", "es"), [])
        self.assertEqual(f.llamadas, [])
        buscar._escribir_json("busquedas-dia.json", {"dia": "2000-01-01", "n": 999})          # otro día: se cuenta de nuevo
        self.assertEqual(len(buscar.teoria("qué es HTTP", "es")), 1)
        self.assertEqual(buscar._gastadas_hoy(), 1)

    def test_apagado(self):
        f = self.usar(self.wiki() + [("stackexchange", {})])
        conversaciones.guardar_ajustes({"buscar": False})
        self.assertTrue(buscar.apagado())
        self.assertEqual(buscar.teoria("qué es HTTP", "es"), [])
        self.assertEqual(buscar.error("E: Unable to locate package foo"), [])
        self.assertEqual(f.llamadas, [])
        conversaciones.guardar_ajustes({"buscar": True})
        self.assertFalse(buscar.apagado())
        self.assertEqual(len(buscar.teoria("qué es HTTP", "es")), 1)


TODO = "apache2 failed start address already primer fallo otro distinto nuevo raro apache número ubuntu linux windows server"


class StackExchange(Base):
    def respuestas(self, backoff=None):
        busq = {"items": [{"title": TODO + " Can&#39;t start apache2", "accepted_answer_id": 11, "link": "https://askubuntu.com/q/1"},
                          {"title": TODO + " Otra", "accepted_answer_id": 12, "link": "https://askubuntu.com/q/2"},
                          {"title": "Sin aceptada", "link": "https://askubuntu.com/q/3"}]}
        if backoff:
            busq["backoff"] = backoff
        cuerpo = {"items": [{"answer_id": 11, "owner": {"display_name": "Ana &amp; Co"},
                             "body": "<p>Run <code>sudo systemctl start apache2</code></p><pre><code>line1\nline2</code></pre>"
                                     "<ul><li>uno</li><li>dos</li></ul><script>x()</script>"},
                            {"answer_id": 12, "owner": {"display_name": "Beto"}, "body": "<p>Otra respuesta</p>"}]}
        return [("/search/advanced", busq), ("/answers/11;12", cuerpo)]

    def test_resultado_texto_llano_y_citable(self):
        f = self.usar(self.respuestas())
        r = buscar.error("apache2 failed to start: address already in use")
        self.assertEqual(len(r), 2)
        self.assertLessEqual(len(f.llamadas), 2)
        s = r[0]
        self.assertEqual(s["sitio"], "Ask Ubuntu (Stack Exchange)")
        self.assertEqual((s["titulo"], s["autor"], s["url"]), (TODO + " Can't start apache2", "Ana & Co", "https://askubuntu.com/a/11"))
        self.assertNotIn("<", s["extracto"])
        self.assertNotIn("&amp;", s["extracto"])
        self.assertIn("sudo systemctl start apache2", s["extracto"])
        self.assertIn("line1\nline2", s["extracto"])
        self.assertIn("- uno", s["extracto"])
        self.assertIn("accepted=True", f.llamadas[0])
        self.assertIn("site=askubuntu", f.llamadas[0])

    def test_sitios_segun_sistema(self):
        for sistema, sitio in (("ubuntu", "askubuntu"), ("linux", "unix"), ("windows", "superuser"), ("server", "serverfault")):
            f = self.usar(self.respuestas())
            buscar._recientes.clear()
            buscar.error("fallo número " + sistema, sistema)
            self.assertIn(f"site={sitio}", f.llamadas[0], sistema)

    def test_backoff(self):
        f = self.usar(self.respuestas(backoff=30))
        buscar.error("primer fallo")
        self.assertTrue(buscar._en_espera("stackexchange"))
        n = len(f.llamadas)
        self.assertEqual(buscar.error("otro fallo distinto"), [])
        self.assertEqual(len(f.llamadas), n)
        with mock.patch.object(buscar, "_ahora", return_value=buscar._ahora() + 40):
            self.assertFalse(buscar._en_espera("stackexchange"))

    def test_tope_de_errores_por_tarea(self):
        f = self.usar(self.respuestas())
        t = {"consultas_web": [{"sitio": "Ask Ubuntu (Stack Exchange)", "consulta": str(i), "url": "u"}
                               for i in range(buscar.TOPE_ERRORES)]}
        self.assertEqual(buscar.error("nuevo fallo", tarea=t), [])
        self.assertEqual(f.llamadas, [])
        t = {"consultas_web": [{"sitio": "Wikipedia (es)", "consulta": str(i), "url": "u"} for i in range(buscar.TOPE_ERRORES)]}
        self.assertEqual(len(buscar.error("nuevo fallo", tarea=t)), 2)         # las de teoría no gastan el tope de errores

    def test_no_repite_antes_de_un_minuto_si_fallo(self):
        f = self.usar([])
        buscar.error("fallo raro")
        n = len(f.llamadas)
        buscar.error("fallo raro")
        self.assertEqual(len(f.llamadas), n)
        with mock.patch.object(buscar, "_ahora", return_value=buscar._ahora() + 61):
            buscar.error("fallo raro")
        self.assertGreater(len(f.llamadas), n)

    def test_cache(self):
        f = self.usar(self.respuestas())
        a = buscar.error("fallo con apache")
        n = len(f.llamadas)
        self.assertEqual(buscar.error("fallo con apache"), a)
        self.assertEqual(len(f.llamadas), n)

    def test_a_texto(self):
        self.assertEqual(buscar.a_texto("<p>a &lt;b&gt;</p><p>c</p>"), "a <b>\nc")


class ComoSeHace(Base):
    """`buscar.como`: frases de «cómo se hace» en los foros (pistas), con su propio filtro."""

    def respuestas(self):
        busq = {"items": [{"title": "Cannot login after adding a user", "accepted_answer_id": 25, "score": 900, "link": "https://askubuntu.com/q/25"},
                          {"title": "Adding users to groups from a script", "accepted_answer_id": 23, "score": 3, "link": "https://askubuntu.com/q/23"},
                          {"title": "Why is my printer offline", "accepted_answer_id": 22, "score": 50, "link": "https://askubuntu.com/q/22"},
                          {"title": "How do I add a user to a group?", "accepted_answer_id": 21, "score": 40, "link": "https://askubuntu.com/q/21"},
                          {"title": "Add user to group (sin aceptada)", "link": "https://askubuntu.com/q/24"}]}
        cuerpo = {"items": [{"answer_id": 21, "owner": {"display_name": "Ana"}, "body": "<p>Use <code>sudo usermod -aG grupo usuario</code></p>"},
                            {"answer_id": 23, "owner": {"display_name": "Beto"}, "body": "<p>Con <code>gpasswd -a</code></p>"}]}
        return [("/search/advanced", busq), ("/answers/21;23", cuerpo), ("/answers/11;12", {"items": []})]

    def test_devuelve_pistas_que_encajan_con_la_frase(self):
        f = self.usar(self.respuestas())
        t = {}
        r = buscar.como("add user to group ubuntu", "Ubuntu Server", t)
        self.assertEqual([x["titulo"] for x in r], ["How do I add a user to a group?", "Adding users to groups from a script"])
        self.assertIn("pagesize=10", f.llamadas[0])
        self.assertTrue(all(x["pista"] for x in r))
        self.assertIn("usermod -aG", r[0]["extracto"])
        self.assertEqual(r[0]["url"], "https://askubuntu.com/a/21")
        self.assertEqual(len(f.llamadas), 2)
        self.assertIn("site=askubuntu", f.llamadas[0])
        self.assertEqual([c["sitio"] for c in t["consultas_web"]], ["Ask Ubuntu (Stack Exchange)"])
        self.assertIn(buscar.ENCABEZADO_PISTAS, buscar.apuntes(r))
        buscar.como("add user to group ubuntu", "Ubuntu Server", t)      # la segunda vez, de la caché: ni red ni cupo
        self.assertEqual(len(f.llamadas), 2)
        self.assertEqual(len(t["consultas_web"]), 1)

    def test_el_filtro(self):
        si = (("add user to group", "How do I add a user to a group?"), ("add users to groups", "Add a user to a group"),
              ("install cockpit ubuntu server", "How to install Cockpit on Ubuntu 22.04"),
              ("setgid directory permissions", "What does the setgid bit do on a directory?"),
              ("ssh keys", "How do I set up SSH keys?"), ("setgid directory", "New files should inherit the group of the directory"))
        no = (("add user to group", "Why is my printer offline"), ("ubuntu server", "Ubuntu Server is slow"), ("", "x"),
              ("ssh", "ssh keys"), ("install cockpit", "Apache does not start"))
        for frase, titulo in si:
            self.assertTrue(buscar._encaja_como(frase, titulo), (frase, titulo))
        for frase, titulo in no:
            self.assertFalse(buscar._encaja_como(frase, titulo), (frase, titulo))
        self.assertEqual(buscar._en_titulo("add users to groups", "Add a user to a group"), 3)
        # primero el título que más palabras lleva; a igualdad, el más votado
        orden = sorted([("How to install Apache", {"score": 500}), ("What is Cockpit and how do I install it?", {"score": 2}),
                        ("Unable to install Cockpit on Bionic", {"score": 9})],
                       key=lambda x: buscar._puntos_como("install cockpit", x[0], x[1]), reverse=True)
        self.assertEqual([x[0] for x in orden], ["Unable to install Cockpit on Bionic", "What is Cockpit and how do I install it?",
                                                 "How to install Apache"])

    def test_no_sale_a_internet_lo_que_no_debe(self):
        f = self.usar(self.respuestas())
        self.assertEqual(buscar.como("ssh"), [])                      # una sola palabra con peso: no se busca
        self.assertEqual(buscar.como(""), [])
        self.assertEqual(f.llamadas, [])
        buscar.como("add user alumne@srv01:~$ to group 192.168.1.20 /home/pepet/x")
        self.assertEqual(len(f.llamadas), 2)
        self.assertNotIn("192.168", f.llamadas[0])
        self.assertNotIn("pepet", f.llamadas[0])
        self.assertNotIn("srv01", f.llamadas[0])

    def test_se_apaga_con_la_variable_de_entorno(self):
        self.assertFalse(buscar.apagado())
        for valor in ("0", "no", "OFF"):
            with mock.patch.dict(os.environ, {"SCRIPTS_ASIX_BUSCAR": valor}):
                self.assertTrue(buscar.apagado(), valor)
        with mock.patch.dict(os.environ, {"SCRIPTS_ASIX_BUSCAR": "1"}):
            self.assertFalse(buscar.apagado())

    def test_apagado_y_topes(self):
        f = self.usar(self.respuestas())
        t = {"consultas_web": [{"sitio": "Ask Ubuntu (Stack Exchange)", "consulta": str(i), "url": "u"}
                               for i in range(buscar.TOPE_ERRORES)]}
        self.assertEqual(buscar.como("add user to group", tarea=t), [])      # gasta el mismo tope que los errores
        self.assertEqual(f.llamadas, [])
        with mock.patch.object(buscar, "apagado", return_value=True):
            self.assertEqual(buscar.como("add user to group"), [])
        self.assertEqual(f.llamadas, [])

    def test_no_se_mezcla_en_la_cache_con_el_mismo_texto_como_error(self):
        f = self.usar(self.respuestas())
        self.assertEqual(len(buscar.como("add user to group")), 2)
        buscar.error("add user to group")      # como mensaje de error pasa por su filtro: otra búsqueda, no la guardada
        self.assertEqual(len(f.llamadas), 4)


class Citas(unittest.TestCase):
    W = {"sitio": "Wikipedia", "titulo": "HTTP", "url": "https://ca.wikipedia.org/wiki/HTTP", "licencia": "CC BY-SA 4.0",
         "autor": "", "extracto": "Un protocol.", "idioma": "ca", "consulta": "HTTP"}
    S = {"sitio": "Ask Ubuntu (Stack Exchange)", "titulo": "Apache", "url": "https://askubuntu.com/a/11",
         "licencia": "CC BY-SA 4.0", "autor": "Ana", "extracto": "Reinicia.", "idioma": "en", "consulta": "x"}

    def test_cita(self):
        self.assertEqual(buscar.cita(self.W, "ca"), "Font: Viquipèdia, «HTTP» (CC BY-SA 4.0), https://ca.wikipedia.org/wiki/HTTP")
        self.assertEqual(buscar.cita({**self.W, "idioma": "es"}, "es"),
                         "Fuente: Wikipedia, «HTTP» (CC BY-SA 4.0), https://ca.wikipedia.org/wiki/HTTP")
        self.assertTrue(buscar.cita({**self.W, "idioma": "en"}, "en").startswith("Source: Wikipedia, «HTTP»"))
        self.assertEqual(buscar.cita(self.S, "es"),
                         "Fuente: Ask Ubuntu (Stack Exchange), «Apache», respuesta de Ana (CC BY-SA 4.0), https://askubuntu.com/a/11")
        self.assertIn("resposta de Ana", buscar.cita(self.S, "ca"))
        self.assertIn("answer by Ana", buscar.cita(self.S, "en"))
        self.assertIn("Stack Exchange", buscar.cita(self.S, "ca"))

    def test_apuntes(self):
        t = buscar.apuntes([self.W, self.S])
        self.assertIn("«HTTP»", t)
        self.assertIn("Un protocol.", t)
        self.assertIn("Font: Viquipèdia", t)
        self.assertIn("answer by Ana", t)
        self.assertLessEqual(len(buscar.apuntes([self.W, self.S], tope=80)), 81)
        self.assertEqual(buscar.apuntes([]), "")


class Afinado(Base):
    """Los casos que salieron mal contra la red de verdad, con respuestas de mentira calcadas."""

    def ssh(self):
        pg = lambda *ks: ("rest.php/v1/search/title", wiki_busqueda(*ks))
        res = lambda k, txt: (f"summary/{k}", wiki_resumen(k.replace("_", " "), txt))
        return [pg("SSH_file_transfer_protocol", "Secure_Shell", "OpenSSH"), ("rest.php/v1/search/page", {"pages": []}),
                res("SSH_file_transfer_protocol", "In computing, the SSH File Transfer Protocol (SFTP) is a network protocol for files."),
                res("Secure_Shell", "Secure Shell (SSH) és un protocol de xarxa criptogràfic per operar serveis de xarxa."),
                res("OpenSSH", "OpenSSH (OpenBSD Secure Shell) és un conjunt d'utilitats de xarxa basades en el protocol.")]

    def test_ssh_gana_secure_shell(self):
        self.usar(self.ssh())
        r = buscar.teoria("Explica què és el protocol SSH, com funciona i per a què serveix", "ca", cuantas=3)
        # («OpenSSH» ya no pasa: no lleva «SSH» como palabra en el título ni se define con ella; trata de otra cosa)
        self.assertEqual([f["titulo"] for f in r], ["Secure Shell", "SSH file transfer protocol"])
        self.assertEqual(buscar.claves("Explica què és el protocol SSH, com funciona i per a què serveix"), ["SSH"])
        self.assertEqual(len(buscar.teoria("Explica què és el protocol SSH", "ca")), 2)       # `cuantas` vale 2 por defecto

    def test_x11_descarta_synergy(self):
        self.usar([("rest.php/v1/search", wiki_busqueda("Synergy")),
                   ("summary/Synergy", wiki_resumen("Synergy", "La sinergia es el efecto de dos o más elementos que se combinan."))])
        self.assertEqual(buscar.teoria("Explica qué es el X11 forwarding", "es"), [])
        self.assertEqual(buscar.claves("Explica qué es el X11 forwarding"), ["X11"])

    def test_claves(self):
        self.assertEqual(buscar.claves("Quin és el funcionament d'IPv4 i DNS?"), ["IPv4", "DNS"])
        self.assertEqual(buscar.claves("explica qué es un servidor"), ["servidor"])

    def test_titulo_directo_y_caida(self):
        f = self.usar([("ca.wikipedia.org", {}), ("es.wikipedia.org/api/rest_v1/page/summary/Secure_Shell",
                                                   wiki_resumen("Secure Shell", "Secure Shell (SSH) es un protocolo de red cifrado."))])
        r = buscar.teoria("Explica què és SSH", "ca", titulo="Secure Shell")
        self.assertEqual(r[0]["titulo"], "Secure Shell")
        self.assertTrue(all("search" not in u for u in f.llamadas))         # directo: no busca
        self.assertIn("ca.wikipedia.org/api/rest_v1/page/summary/Secure_Shell", f.llamadas[0])
        self.assertIn("es.wikipedia.org", f.llamadas[1])
        f = self.usar([("en.wikipedia.org/api/rest_v1/page/summary/Secure_Shell",
                        wiki_resumen("Secure Shell", "Secure Shell (SSH) is a cryptographic network protocol."))])
        buscar._recientes.clear()
        (conversaciones.carpeta() / "busquedas.json").unlink()
        r = buscar.teoria("Explica què és SSH", "ca", titulo="Secure Shell")
        self.assertEqual(r[0]["idioma"], "en")
        self.assertEqual(len(f.llamadas), 3)

    def test_redireccion_dentro_del_dominio(self):
        import urllib.request
        h = buscar._SoloMismoDominio()
        req = urllib.request.Request("https://ca.wikipedia.org/api/rest_v1/page/summary/SSH")
        self.assertIsNotNone(h.redirect_request(req, None, 302, "", {}, "https://ca.wikipedia.org/api/rest_v1/page/summary/Secure_Shell"))
        self.assertIsNone(h.redirect_request(req, None, 302, "", {}, "https://evil.example/x"))

    def test_es_de_manual(self):
        c = [("Per a què serveix la següent comanda? sudo systemctl enable ssh", "systemctl"),
             ("¿Para qué sirve el siguiente comando? sudo systemctl enable apache2", "systemctl"),
             ("What does the following command do? ls -la /etc", "ls"),
             ("Quin és el fitxer de configuració de sshd_config?", "sshd_config"),
             ("Quin és el fitxer de configuració del servidor ssh?", None),
             ("Explica què és el protocol HTTP", None)]
        for p, esperado in c:
            self.assertEqual(buscar.es_de_manual(p), esperado, p)
        self.assertEqual(buscar.terminos("Per a què serveix la següent comanda? sudo systemctl enable ssh", "ca"), "")

    def test_manual_y_archivo_no_van_a_wikipedia(self):
        f = self.usar(self.wiki())
        self.assertEqual(buscar.teoria("Per a què serveix la següent comanda? sudo systemctl enable ssh", "ca"), [])
        self.assertEqual(buscar.teoria("Quin és el fitxer de configuració del servidor ssh?", "ca"), [])
        self.assertEqual(f.llamadas, [])

    def test_como_busca_por_palabras_clave_y_tiene_segunda_oportunidad(self):
        """De verdad (25-12): la IA mandó «lock a user account without deleting it» y el foro, que exige todas las palabras,
        no devolvió nada. Salen solo las que pesan; y si aun así no hay nada, otra vez con las tres primeras."""
        busq = {"items": [{"title": "How do I lock a user account?", "accepted_answer_id": 7, "score": 40},
                          {"title": "Lock screen shortcut", "accepted_answer_id": 8, "score": 90}]}
        cuerpo = {"items": [{"answer_id": 7, "owner": {"display_name": "Ana"}, "body": "<p>Use passwd -l.</p>"}]}
        f = self.usar([("q=lock+user+account+deleting", {"items": []}), ("/search/advanced", busq), ("/answers/7", cuerpo)])
        r = buscar.como("lock a user account without deleting it")
        self.assertEqual([x["url"] for x in r], ["https://askubuntu.com/a/7"])
        buscadas = [u for u in f.llamadas if "/search/advanced" in u]
        self.assertEqual(len(buscadas), 2)
        self.assertIn("q=lock+user+account+deleting", buscadas[0])      # (sin «a», «without» ni «it»)
        self.assertRegex(buscadas[1], r"q=lock\+user\+account(&|$)")

    def test_error_ssh_connection_refused(self):
        busq = {"items": [{"title": "How to run ssh inside a docker container", "accepted_answer_id": 1},
                          {"title": "Connection refused by my internet provider", "accepted_answer_id": 2},
                          {"title": "ssh: connect to host: Connection refused on port", "accepted_answer_id": 3}]}
        cuerpo = {"items": [{"answer_id": 3, "owner": {"display_name": "Ana"}, "body": "<p>Start sshd.</p>"}]}
        f = self.usar([("/search/advanced", busq), ("/answers/3", cuerpo)])
        r = buscar.error("ssh: connect to host port 22: Connection refused")
        self.assertEqual([x["url"] for x in r], ["https://askubuntu.com/a/3"])
        self.assertTrue(r[0]["pista"])
        self.assertIn("answers/3?", f.llamadas[1])

    def test_error_cat_y_apt(self):
        busq = {"items": [{"title": "How to find files and chmod +x", "accepted_answer_id": 1},
                          {"title": "Why does cat give Permission denied", "accepted_answer_id": 2}]}
        cuerpo = {"items": [{"answer_id": 2, "owner": {"display_name": "Ana"}, "body": "<p>Mira los permisos.</p>"}]}
        self.usar([("/search/advanced", busq), ("/answers/2", cuerpo)])
        r = buscar.error("cat: /srv/dades/notes.txt: Permission denied")
        self.assertEqual([x["url"] for x in r], ["https://askubuntu.com/a/2"])
        busq = {"items": [{"title": "Unable to locate package cockpit in Fedora dnf", "accepted_answer_id": 5},
                          {"title": "apt: Unable to locate package cockpit", "accepted_answer_id": 6}]}
        cuerpo = {"items": [{"answer_id": 6, "owner": {"display_name": "Beto"}, "body": "<p>apt update</p>"}]}
        self.usar([("/search/advanced", busq), ("/answers/6", cuerpo)])
        buscar._recientes.clear()
        self.assertEqual([x["url"] for x in buscar.error("E: Unable to locate package cockpit")], ["https://askubuntu.com/a/6"])

    def test_validar_citas_y_es_cita(self):
        W = Citas.W
        S = Citas.S
        bien = buscar.cita(W, "ca")
        self.assertEqual(buscar.validar_citas([bien, bien.upper().replace(" ", "  "), "Font: Inventada, «X» (CC BY-SA 4.0), https://x.org",
                                               buscar.cita(S, "ca")], [W], "ca"), [True, True, False, False])
        self.assertEqual(buscar.validar_citas([], [W], "ca"), [])
        for l in ("Font: a", "Fuente: a", "Source: a", "Fonts: a", "Fuentes: a", "  fuente : a"):
            self.assertTrue(buscar.es_cita(l), l)
        for l in ("La fuente es", "Sources of x", "Fontana: a", ""):
            self.assertFalse(buscar.es_cita(l), l)

    def test_apuntes_separa_comprobadas_y_pistas(self):
        t = buscar.apuntes([{**Citas.S, "pista": True}, Citas.W])
        a, b = t.index("FUENTES COMPROBADAS"), t.index("PISTAS DE FOROS (pueden no venir al caso")
        self.assertLess(a, b)
        self.assertTrue(t.index("«HTTP»") < b < t.index("Apache"))
        self.assertNotIn("PISTAS", buscar.apuntes([Citas.W]))
        self.assertNotIn("COMPROBADAS", buscar.apuntes([{**Citas.S, "pista": True}]))


class DeVerdad2512(Base):
    """Lo que enseñaron las pruebas reales del 25-12 y las pruebas con la red fingida no veían."""

    def test_el_error_en_castellano_o_catalan_se_busca_en_ingles(self):
        for sucio, limpio in (
                ("ls: no se puede acceder a '/srv/x/notes.txt': No existe el archivo o el directorio",
                 "ls: cannot access '/srv/x/notes.txt': No such file or directory"),
                ("ls: no se puede acceder a 'x': No existe el fichero o directorio", "ls: cannot access 'x': No such file or directory"),
                ("cat: /etc/shadow: Permiso denegado", "cat: /etc/shadow: Permission denied"),
                ("bash: htop: orden no encontrada", "bash: htop: command not found"),
                ("E: No se ha podido localizar el paquete cockpitt", "E: Unable to locate package cockpitt"),
                ("useradd: el usuario «tec9» ya existe", "useradd: user «tec9» already exists"),
                ("groupadd: el grupo 'taller9' ya existe", "groupadd: group 'taller9' already exists"),
                ("mkdir: no se puede crear el directorio «/srv/a»: El archivo ya existe",
                 "mkdir: cannot create directory «/srv/a»: File exists"),
                ("ssh: connect to host srv port 22: Conexión rehusada", "ssh: connect to host srv port 22: Connection refused"),
                ("cat: /srv/x: No existeix el fitxer o el directori", "cat: /srv/x: No such file or directory"),
                ("bash: /srv/x: S'ha denegat el permís", "bash: /srv/x: Permission denied"),
                ("rmdir: failed to remove 'x': Directory not empty", "rmdir: failed to remove 'x': Directory not empty")):
            self.assertEqual(buscar.en_ingles(sucio), limpio)
        import urllib.parse
        falso = Falso([])
        with mock.patch.object(buscar, "_abrir", falso):
            buscar.error("ls: no se puede acceder a '/srv/x/notes.txt': No existe el archivo o el directorio", "ubuntu")
        self.assertTrue(falso.llamadas)
        q = urllib.parse.unquote_plus(falso.llamadas[0]).lower()
        self.assertIn("cannot access", q)
        self.assertIn("no such file or directory", q)
        self.assertNotIn("no existe", q)

    def test_el_error_se_pregunta_por_su_frase_y_no_por_lo_de_este_caso(self):
        """Con la ruta del archivo o el nombre del paquete dentro, el foro no encontraba nada; y pedir que el título nombrara
        el programa («ls», «cat») lo descartaba todo. Se pregunta por el programa y la frase hecha; si alguna pregunta
        nombra el programa, solo esas; si no, vale la que comparte la frase (son pistas)."""
        for mensaje, consulta in (
                ("ls: cannot access '/srv/x/notes.txt': No such file or directory", "ls cannot access No such file or directory"),
                ("ls: no se puede acceder a '/srv/x/notes.txt': No existe el archivo o el directorio",
                 "ls cannot access No such file or directory"),
                ("ssh: connect to host srv port 22: Conexión rehusada", "ssh Connection refused"),
                ("sudo: unable to resolve host aula-pc7: Name or service not known", "sudo unable to resolve host"),
                ("E: Unable to locate package cockpit", "apt Unable to locate package"),
                ("cat: /etc/shadow: Permiso denegado", "cat Permission denied"),
                ("useradd: el usuario «tec9» ya existe", "useradd already exists"),
                ("bash: htop: orden no encontrada", "bash command not found"),
                ("rare-tool: something 'odd' happened in /var/lib/x today", "rare-tool: something happened in today")):
            self.assertEqual(buscar._consulta_error(buscar.limpiar(buscar.en_ingles(mensaje))), consulta, mensaje)
        import urllib.parse
        busq = {"items": [{"title": "How to fix du: cannot access 'directory': No such file or directory?", "score": 1,
                           "accepted_answer_id": 1},
                          {"title": "cp: cannot stat 'filename': No such file or directory", "score": 5, "accepted_answer_id": 2},
                          {"title": "How do I install Java?", "score": 900, "accepted_answer_id": 3}]}
        cuerpo = {"items": [{"answer_id": 1, "owner": {"display_name": "Ana"}, "body": "<p>The path does not exist.</p>"},
                            {"answer_id": 2, "owner": {"display_name": "Beto"}, "body": "<p>Check the file name.</p>"}]}
        falso = Falso([("/search/advanced", busq), ("/answers/", cuerpo)])
        with mock.patch.object(buscar, "_abrir", falso):
            r = buscar.error("ls: no se puede acceder a '/srv/x/notes.txt': No existe el archivo o el directorio", "ubuntu")
        q = urllib.parse.unquote_plus(falso.llamadas[0])
        self.assertIn("q=ls cannot access No such file or directory&", q)
        self.assertEqual(buscar._consulta_error("sudo: unable to resolve host: Name or service not known", 2),
                         "sudo unable to resolve host Name or service not known")
        self.assertNotIn("notes.txt", q)
        self.assertIn("pagesize=10", q)
        self.assertEqual([x["url"] for x in r], ["https://askubuntu.com/a/1", "https://askubuntu.com/a/2"])      # (ninguna nombra «ls»)
        self.assertTrue(all(x["pista"] for x in r))

    def test_una_pregunta_larga_sin_titulo_no_busca_una_palabra_cualquiera(self):
        """«¿Para qué sirve el archivo shadow y en qué se diferencia de passwd?» buscaba «diferencia» y Wikipedia daba
        «Diferencias de sexo», que habría acabado citada en el documento. Sin siglas y sin título, no se busca."""
        falso = Falso([("wikipedia.org", wiki_busqueda("Diferencias_de_sexo"))])
        with mock.patch.object(buscar, "_abrir", falso):
            self.assertEqual(buscar.teoria("¿Para qué sirve el archivo shadow y en qué se diferencia de passwd?", "es"), [])
            self.assertEqual(buscar.teoria("Què és el bit setgid i per què és útil en una carpeta compartida", "ca"), [])
        self.assertEqual(falso.llamadas, [])
        falso = Falso([])
        with mock.patch.object(buscar, "_abrir", falso):      # (con siglas sí, y solo salen las siglas)
            buscar.teoria("Explica con detalle para qué se usa el protocolo SSH entre dos equipos de una red", "es")
        self.assertTrue(falso.llamadas)
        self.assertTrue(all(u.endswith("/page/summary/SSH") or "q=SSH&" in u for u in falso.llamadas), falso.llamadas)
        for w, es in (("SSH", True), ("IPv4", True), ("X11", True), ("OpenSSH", True), ("Linux", False), ("diferencia", False)):
            self.assertEqual(buscar._es_sigla(w), es, w)

    def test_una_frase_corta_sin_siglas_pide_todas_sus_palabras_en_la_pagina(self):
        """«Què és un grup secundari» traía «Goya al millor actor secundari» (lleva la palabra más larga, y bastaba). El
        programa añade la cita de la fuente que se le da a un apartado: una página así habría salido en el documento."""
        goya = wiki_resumen("Goya_al_millor_actor_secundari", "El Goya al millor actor secundari és un premi de cinema espanyol.")
        self.usar([("search/", wiki_busqueda("Goya_al_millor_actor_secundari")), ("summary/", goya)])
        self.assertEqual(buscar.teoria("Què és un grup secundari", "ca"), [])
        altra = wiki_resumen("Catedrático_de_Enseñanza_Secundaria", "Cuerpo docente que da clase a un grupo de secundaria en España.")
        self.assertFalse(buscar._pasa({"titulo": altra["title"], "extracto": altra["extract"]}, ["grup", "secundari"]))
        bona = {"titulo": "Grup secundari", "extracto": "En Unix, un grup secundari és un grup addicional de l'usuari."}
        self.assertTrue(buscar._pasa(bona, ["grup", "secundari"]))
        self.assertTrue(buscar._pasa({"titulo": "Sistema operatiu mòbil", "extracto": "x"}, ["sistema", "operatiu"]))
        # una sigla: en el título o al principio del extracto (la página trata de ella), no en cualquier sitio del texto
        shell = {"titulo": "Secure Shell", "extracto": "Secure Shell (SSH) és un protocol de xarxa xifrat per operar serveis."}
        tunel = {"titulo": "Túnel (informática)", "extracto": "Un túnel es una técnica que encapsula un protocolo de red sobre "
                                                              "otro, por ejemplo para pasar tráfico por SSH de forma segura."}
        self.assertTrue(buscar._pasa(shell, ["SSH"]))
        self.assertFalse(buscar._pasa(tunel, ["SSH"]))
        clau = {"titulo": "Clau SSH", "extracto": "Una clau SSH és un mètode d'autenticació."}
        sftp = {"titulo": "SSH file transfer protocol", "extracto": "SSH File Transfer Protocol és un protocol de xarxa."}
        orden = sorted([sftp, clau, shell], key=lambda f: buscar._orden_relevancia(f, ["SSH"]))
        self.assertEqual([f["titulo"] for f in orden], ["Secure Shell", "Clau SSH", "SSH file transfer protocol"])
        self.assertFalse(buscar._pasa({"titulo": "Servidor de claves", "extracto": "x"}, ["servidor", "web"]))
        # (de verdad: «Qué es AD…» traía «Argumento ad hominem» y «A'ad») las siglas, con sus mayúsculas y en una página de informática
        self.assertFalse(buscar._pasa({"titulo": "Argumento ad hominem", "extracto": "Es una falacia que ataca a la persona."}, ["AD"]))
        self.assertFalse(buscar._pasa({"titulo": "AD", "extracto": "AD es la abreviatura de Anno Domini, la era cristiana."}, ["AD"]))
        self.assertTrue(buscar._pasa({"titulo": "Active Directory", "extracto": "Active Directory (AD) es el servicio de "
                                      "directorio de una red de equipos Windows."}, ["AD"]))

    def test_unas_siglas_llevan_primero_a_su_pagina_si_es_de_informatica(self):
        """«SSH» lleva a «Secure Shell» (en catalán su resumen ni nombra «SSH» al principio y se quedaba fuera); «AD» lleva a
        «Anno Domini», que no es de informática: esa no, y se sigue por el buscador."""
        shell = wiki_resumen("Secure Shell", "Secure Shell és un protocol de xarxa criptogràfica per accedir a màquines remotes.")
        f = self.usar([("page/summary/SSH", shell)])
        r = buscar.teoria("Explica què és el protocol SSH, com funciona i per a què serveix", "ca")
        self.assertEqual([x["titulo"] for x in r], ["Secure Shell"])
        self.assertEqual(len(f.llamadas), 1)      # (una sola petición: ni busca)
        buscar._recientes.clear()
        anno = wiki_resumen("Anno Domini", "Anno Domini es una expresión latina que se usa para numerar los años de la era cristiana.")
        activo = wiki_resumen("Active Directory", "Active Directory (AD) es el servicio de directorio de una red de equipos Windows.")
        f = self.usar([("page/summary/AD", anno), ("search/", wiki_busqueda("Active_Directory")),
                       ("page/summary/Active_Directory", activo)])
        r = buscar.teoria("Qué es AD", "es")
        self.assertEqual([x["titulo"] for x in r], ["Active Directory"])


class LoDeEstePcYElAlumno(Base):
    """La red de `limpiar`, en el centro: ni el usuario ni el nombre de este ordenador ni ninguna palabra de los datos
    del alumno salen, los pase o no quien llama (la frase la propone una IA). El guion bajo cuenta como separador."""

    def test_usuario_y_equipo_de_este_pc_no_salen(self):
        with mock.patch("getpass.getuser", return_value="pepito"), \
                mock.patch("socket.gethostname", return_value="aula-pc7.local"):
            t = buscar.limpiar("add user pepito to group on aula-pc7 and AULA-PC7.local or pepito_copia")
        for malo in ("pepito", "aula-pc7", "AULA-PC7"):
            self.assertNotIn(malo, t)
        self.assertTrue(t.startswith("add user to group"), t)

    def test_cada_palabra_de_los_datos_del_alumno(self):
        datos = {"ALUMNE": "Anna Maria", "COGNOM": "Puig Serra", "INICIALS": "AMP", "USUARI": "apuig"}
        with mock.patch.object(core, "load_student", return_value=datos):
            for frase, queda in (("anna_puig cannot login", "cannot login"),
                                 ("permission denied for Serra in srv", "permission denied for in srv"),
                                 ("usuario APUIG no existe", "usuario no existe"), ("ANNA-MARIA home", "home"),
                                 ("maria db install", "db install"), ("annabel login failed", "annabel login failed")):
                self.assertEqual(buscar.limpiar(frase), queda, frase)

    def test_el_nombre_del_equipo_de_un_error_de_red_no_sale(self):
        for sucio, limpio in (
                ("sudo: unable to resolve host aula-pc7: Name or service not known",
                 "sudo: unable to resolve host: Name or service not known"),
                ("curl: (6) Could not resolve host: intranet.elcentre.lan", "curl: (6) Could not resolve host:"),
                ("ssh: Could not resolve hostname srv-dept.local: Name or service not known",
                 "ssh: Could not resolve hostname: Name or service not known"),
                ("ssh: connect to host srv1 port 22: Connection refused", "ssh: connect to host port 22: Connection refused"),
                ("ping: unknown host pc7", "ping: unknown host"),
                ("Host key verification failed.", "Host key verification failed.")):
            self.assertEqual(buscar.limpiar(sucio), limpio)
            self.assertEqual(buscar.limpiar(limpio), limpio)      # (y limpiar otra vez no se come nada más)

    def test_los_nombres_corrientes_no_se_quitan(self):
        datos = {"ALUMNE": "Alumne Prova", "COGNOM": "", "INICIALS": "", "USUARI": "usuari"}
        with mock.patch("getpass.getuser", return_value="ubuntu"), \
                mock.patch("socket.gethostname", return_value="localhost"), \
                mock.patch.object(core, "load_student", return_value=datos):
            self.assertEqual(buscar.limpiar("crear usuari root login ubuntu localhost", quitar=("Kali", "srv")),
                             "crear usuari root login ubuntu localhost")
            # (lo que pasa quien llama sí se quita siempre, sea lo que sea)
            self.assertEqual(buscar.limpiar("kali linux nmap srv scan", quitar=("Kali", "srv")), "linux nmap scan")


class Rev4Secretos(Base):
    """REV4: contraseñas y «usuario@equipo» de una frase larga no salen a internet."""

    def test_limpiar_quita_contrasenas_en_frase_opciones_y_usuario_equipo(self):
        for t in ("¿Qué es sudo? La contraseña de alumne es Hola1234 y no me deja",
                  "Què és sudo? la meva contrasenya per a root és Hola1234",
                  "What is sudo? my password for root is Hola1234",
                  "crea el usuario con la contraseña de siempre, que es Hola1234?",
                  "¿Qué es MySQL? uso mysql -u root -pHola1234",
                  "¿Qué es sshpass? sshpass -p Hola1234 ssh srv"):
            self.assertNotIn("hola1234", buscar.limpiar(t).lower(), t)
        self.assertNotIn("anna", buscar.limpiar("Què és SSH? faig ssh anna@portatil-anna i no va").lower())
        self.assertIn("-p 2222", buscar.limpiar("ssh -p 2222 srv"))      # el puerto de ssh no es una contraseña

    def test_teoria_de_frase_larga_solo_manda_las_claves(self):
        f = self.usar(self.wiki(titulo="SSH"))
        buscar.teoria("¿Qué es SSH? La contraseña de alumne es Hola1234 y desde prova7-portatil no me deja", "es")
        self.assertTrue(f.llamadas)
        for u in f.llamadas:
            for malo in ("hola1234", "prova7", "portatil", "deja"):
                self.assertNotIn(malo, u.lower())
            self.assertTrue(u.endswith("/page/summary/SSH") or "q=SSH&" in u, u)      # (solo salen las siglas)


class Rev5(Base):
    """REV5 (25-12): lo que un revisor a la contra consiguió sacar a la red o dar por malo."""

    def test_un_dato_del_alumno_sin_acento_con_cifra_o_pegado_no_sale(self):
        quitar = ["anna", "Rocamorà", "arocam"]
        for frase in ("add ROCAMORA to group sudo", "arocam2 command not found", "la carpeta de AnnaRocamora no abre",
                      "usermod: user Rocamorà_2 does not exist", "chown ANNA:arocam falla"):
            limpio = buscar.limpiar(frase, quitar).lower()
            for malo in ("rocamor", "arocam", "anna"):
                self.assertNotIn(malo, limpio, frase)
        self.assertIn("servidor", buscar.limpiar("el servidor no arranca", ["srv", "dor"]))      # (no se come trozos)

    def test_secretos_en_variables_y_rutas_de_otros_sistemas(self):
        for frase in ("MYSQL_PWD=Secreta99 mysql -u root falla", "PGPASSWORD=Secreta99 psql no conecta",
                      "GITHUB_TOKEN=Secreta99 git push falla"):
            self.assertNotIn("secreta99", buscar.limpiar(frase).lower(), frase)
        for frase in ("no such file C:/Users/aniita/doc.txt", "cannot open /Users/aniita/notas.txt"):
            self.assertNotIn("aniita", buscar.limpiar(frase).lower(), frase)
        self.assertIn("PasswordAuthentication", buscar.limpiar("ssh con PasswordAuthentication no entra"))

    def test_las_opciones_largas_no_pierden_un_guion_y_limpiar_dos_veces_da_lo_mismo(self):
        limpio = buscar.limpiar("rsync --delete falla y apt --fix-broken install tambien")
        self.assertIn("--delete", limpio)
        self.assertIn("--fix-broken", limpio)
        for frase in ("sudo: unable to resolve host srv9: Name", "ssh: connect to host srv9 port 22: Connection refused",
                      "rsync --delete falla"):
            una = buscar.limpiar(frase)
            self.assertEqual(buscar.limpiar(una), una, frase)
        self.assertNotIn("srv9", buscar.limpiar("sudo: unable to resolve host srv9: Name or service not known"))

    def test_el_plural_de_la_pregunta_no_deja_fuera_la_pagina_buena(self):
        self.assertTrue(buscar._pasa({"titulo": "Sistema de fitxers", "extracto": "x"}, ["sistemes", "fitxers"]))
        self.assertTrue(buscar._pasa({"titulo": "Còpia de seguretat", "extracto": "x"}, ["còpies", "seguretat"]))
        self.assertFalse(buscar._pasa({"titulo": "Grupo secundario", "extracto": "x"}, ["grup", "secundari"]))
        self.assertFalse(buscar._pasa({"titulo": "Portal", "extracto": "x"}, ["port"]))
        self.assertTrue(buscar._DE_INFORMATICA.search("RAID is a data storage virtualization technology that combines drives"))


class Rev4PlazoTotal(Puerta):
    """REV4: el plazo de `_abrir` es total, no por lectura: una respuesta letra a letra no lo alarga."""

    def test_respuesta_letra_a_letra_se_corta_en_el_plazo(self):
        import time

        class Goteo:
            headers = {}

            def __enter__(s):
                return s

            def __exit__(s, *a):
                return False

            def read1(s, n=-1):
                time.sleep(0.2)
                return b" "

            def geturl(s):
                return "https://es.wikipedia.org/x"
        op = mock.Mock()
        op.open = lambda req, timeout=None: Goteo()
        with mock.patch.object(buscar, "_opener", op), mock.patch.object(buscar, "PLAZO", 1):
            t0 = time.monotonic()
            self.assertEqual(buscar._abrir("https://es.wikipedia.org/w/rest.php?q=a"), {})
            self.assertLess(time.monotonic() - t0, 2)

    def test_con_https_el_enchufe_no_deja_cambiar_el_plazo_y_se_lee_igual(self):
        """(De verdad, 25-12.) Con https, urllib deja el enchufe «cerrado» para quien lo toque y `settimeout` lanza «Bad file
        descriptor»: `_abrir` se lo tragaba y devolvía {} SIEMPRE, así que ninguna búsqueda encontraba nada. Las pruebas no
        lo veían porque fingen la red. Se lee igual, con el plazo por lectura que ya llevaba."""
        import time

        class Enchufe:
            def settimeout(s, _):
                raise OSError(9, "Bad file descriptor")

        class Resp:
            headers = {}

            def __init__(s):
                s.cuerpo = io.BytesIO(json.dumps(wiki_busqueda("Secure_Shell")).encode("utf-8"))
                s.fp = mock.Mock(raw=mock.Mock(_sock=Enchufe()))

            def __enter__(s):
                return s

            def __exit__(s, *a):
                return False

            def read1(s, n=-1):
                return s.cuerpo.read(min(n, 7) if n and n > 0 else 7)

            def geturl(s):
                return "https://es.wikipedia.org/x"
        op = mock.Mock()
        op.open = lambda req, timeout=None: Resp()
        with mock.patch.object(buscar, "_opener", op):
            self.assertEqual(buscar._abrir("https://es.wikipedia.org/w/rest.php?q=a"), wiki_busqueda("Secure_Shell"))
        self.assertEqual(buscar._leer_con_plazo(Resp(), time.monotonic() + 5),
                         json.dumps(wiki_busqueda("Secure_Shell")).encode("utf-8"))



EXA = {"result": {"content": [{"type": "text", "text": (
    "Title: usermod(8) - Linux manual page\nURL: https://man7.org/linux/man-pages/man8/usermod.8.html\nPublished: N/A\n"
    "Author: N/A\nHighlights:\n## NAME\n\nusermod - modify a user account\n\n...\n\n-e, --expiredate EXPIRE_DATE\n"
    "    The date on which the account will be disabled.\n\n-L, --lock\n    Lock a user's password: it puts a '!' in front "
    "of the encrypted password of the user account.\n\n---\n\nTitle: Una trampa\nURL: javascript:alert(1)\nHighlights:\nx\n\n"
    "---\n\nTitle: How to Disable User Logins on Linux\nURL: https://www.baeldung.com/linux/disable-user-logins\n"
    "Published: 2022-01-10T00:00:00.000Z\nAuthor: N/A\nHighlights:\nWe can use passwd -l to lock a user account.\n")}]}}
RSS = ('<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>'
       '<item><title>Sale Ubuntu 26.10 - El Diario</title><link>https://news.google.com/rss/articles/A1?oc=5</link>'
       '<pubDate>Wed, 23 Dec 2026 09:00:00 GMT</pubDate><description>&lt;a href="https://x"&gt;Sale&lt;/a&gt;</description>'
       '<source url="https://eldiario.invalid">El Diario</source></item>'
       '<item><title><![CDATA[Fallo grave en anacron - La Gaceta]]></title><link>https://news.google.com/rss/articles/B2</link>'
       '<pubDate>Thu, 24 Dec 2026 18:30:00 GMT</pubDate><source url="https://gaceta.invalid">La Gaceta</source></item>'
       '<item><title>Sin enlace</title><link>ftp://malo</link></item></channel></rss>')
GEO = {"results": [{"name": "Sevilla", "latitude": 37.38283, "longitude": -5.97317, "admin1": "Andalucía", "country": "España"}]}
PREVISION = {"current": {"time": "2026-12-25T12:15", "temperature_2m": 14.2, "apparent_temperature": 13.4,
                         "relative_humidity_2m": 60, "weather_code": 0, "wind_speed_10m": 7.4},
             "daily": {"time": ["2026-12-25", "2026-12-26"], "weather_code": [1, 63], "temperature_2m_max": [17.4, 15.0],
                       "temperature_2m_min": [6.2, 8.0], "precipitation_probability_max": [10, 85]}}


class WebNoticiasTiempo(Base):
    """La web entera (Exa), las noticias (Google News) y el tiempo (Open-Meteo): sin clave y siempre con la red fingida."""

    def test_web_paginas_con_lo_que_toca_y_sin_datos_del_alumno(self):
        falso = self.usar([("mcp.exa.ai", EXA)])
        r = buscar.web("lock user account linux", "en")
        self.assertEqual([(x["sitio"], x["url"]) for x in r],
                         [("man7.org", "https://man7.org/linux/man-pages/man8/usermod.8.html"),
                          ("baeldung.com", "https://www.baeldung.com/linux/disable-user-logins")])      # (la trampa no pasa)
        self.assertTrue(all(x["pista"] and x["clase"] == "web" for x in r))
        self.assertIn("Lock a user's password", r[0]["extracto"])      # el párrafo que habla de bloquear, no solo el primero
        tabla = buscar._lo_que_toca("| Version | Release |\n| --- | --- |\n| Ubuntu 26.04 LTS | Apr 23, 2026 |\n```\n", "ubuntu version", 300)
        self.assertEqual(tabla, "| Version | Release |\n| Ubuntu 26.04 LTS | Apr 23, 2026 |")      # cada fila en su renglón
        self.assertTrue(r[1]["extracto"].startswith("(Published 10-01-2022) We can use passwd -l"))
        pedido = falso.cuerpos[0]
        self.assertEqual((falso.llamadas, pedido["method"], pedido["params"]["name"]),
                         ([buscar.URL_WEB], "tools/call", "web_search_exa"))
        self.assertEqual(pedido["params"]["arguments"]["query"], "lock user account linux")
        self.assertEqual(buscar.web("lock user account linux", "en"), r)      # la segunda vez, de la caché
        self.assertEqual(len(falso.llamadas), 1)
        buscar.web("how to ssh to anna@portatil-anna at 192.168.1.20 with password=Secreta123", "en")
        sale = falso.cuerpos[-1]["params"]["arguments"]["query"]
        for dato in ("anna", "192.168", "Secreta"):
            self.assertNotIn(dato, sale)

    def test_web_apagada_corta_o_con_error_no_trae_nada_ni_lo_guarda(self):
        with mock.patch("buscar.apagado", lambda: True):
            self.assertEqual(buscar.web("lock user account", "en"), [])
        self.assertEqual(buscar.web("a", "en"), [])
        falso = self.usar([("mcp.exa.ai", {"result": {"isError": True, "content": [{"type": "text", "text": "internal error"}]}})])
        self.assertEqual(buscar.web("lock user account", "en"), [])
        self.assertEqual(len(falso.llamadas), 1)
        self.assertFalse(buscar._en_espera("exa"))      # (un error cualquiera no lo aparca; el del límite sí: abajo)
        buscar._recientes.clear()
        falso.respuestas = [("mcp.exa.ai", EXA)]
        self.assertEqual(len(buscar.web("lock user account", "en")), 2)      # (el error no se quedó guardado)
        # una puerta de mentira antigua, que no sabe de cuerpos: como si no hubiera red
        with mock.patch.object(buscar, "_abrir", lambda url, timeout=None: {"result": {}}):
            self.assertEqual(buscar.web("otra cosa distinta", "en"), [])

    CORTE = {"result": {"isError": True, "content": [{"type": "text", "text": "You've hit Exa's free MCP rate limit. Sign in…"}]}}

    def test_si_el_buscador_corta_descansa_y_hay_plan_b_con_los_titulares(self):
        """De verdad (25-12): sin clave, el buscador cortó a la tercera búsqueda seguida («rate limit»)."""
        falso = self.usar([("mcp.exa.ai", self.CORTE), ("news.google.com", {"_texto": RSS})])
        self.assertEqual(buscar.web("última versión LTS de Ubuntu", "es"), [])      # sin plan B, nada
        self.assertTrue(buscar._en_espera("exa"))
        r = buscar.web("Gordo de la Lotería de Navidad 2026", "es", plan_b=True)
        # los titulares de Google News, en SU orden (lo que más viene al caso delante), no por fecha
        self.assertEqual([x["sitio"] for x in r], ["El Diario", "La Gaceta"])
        self.assertEqual(r[0]["consultado"]["sitio"], "Google News")
        # mientras descansa no se le vuelve a llamar: una sola petición al buscador en toda la prueba
        self.assertEqual([u for u in falso.llamadas if "exa" in u], [buscar.URL_WEB])
        self.assertIn("/rss/search?q=Gordo+de+la+Loter%C3%ADa+de+Navidad+2026&", falso.llamadas[-1])
        ahora = buscar._ahora()
        falso.respuestas = [("mcp.exa.ai", EXA)]
        with mock.patch.object(buscar, "_ahora", lambda: ahora + buscar.ESPERA_CORTE_WEB + 5):
            self.assertEqual(len(buscar.web("lock user account linux", "en", plan_b=True)), 2)      # pasado el descanso, vuelve
        self.assertEqual(len([u for u in falso.llamadas if "exa" in u]), 2)

    def test_plan_b_solo_si_el_buscador_falla(self):
        falso = self.usar([("mcp.exa.ai", EXA), ("news.google.com", {"_texto": RSS})])
        self.assertEqual(len(buscar.web("lock user account linux", "en", plan_b=True)), 2)
        self.assertEqual(falso.llamadas, [buscar.URL_WEB])                    # salió bien: no se miran las noticias
        falso.respuestas = [("mcp.exa.ai", {"result": {"content": [{"type": "text", "text": ""}]}}),
                            ("news.google.com", {"_texto": RSS})]
        self.assertEqual(buscar.web("algo que no existe en ninguna parte", "es", plan_b=True), [])      # buscó bien y no hay nada
        self.assertEqual(len(falso.llamadas), 2)

    def test_un_medio_que_viene_con_su_direccion_por_nombre(self):
        rss = RSS.replace(">El Diario</source>", ">https://www.eldiario.invalid/</source>")
        self.usar([("news.google.com", {"_texto": rss})])
        self.assertEqual([x["sitio"] for x in buscar.noticias("Ubuntu", "es")], ["La Gaceta", "eldiario.invalid"])

    def test_noticias_de_un_tema_y_de_portada(self):
        falso = self.usar([("news.google.com", {"_texto": RSS})])
        r = buscar.noticias("Ubuntu", "es")
        self.assertEqual([(x["sitio"], x["titulo"], x["extracto"]) for x in r],
                         [("La Gaceta", "Fallo grave en anacron", "Noticia del 24-12-2026."),
                          ("El Diario", "Sale Ubuntu 26.10", "Noticia del 23-12-2026.")])      # lo último primero
        # la dirección de cada noticia es larguísima: se enseña la página de esa búsqueda, y se nombra una sola vez
        pagina = "https://news.google.com/search?q=Ubuntu&hl=es&gl=ES&ceid=ES%3Aes"
        self.assertEqual((r[1]["enlace"], r[1]["url"]), ("https://news.google.com/rss/articles/A1?oc=5", pagina))
        self.assertEqual(r[0]["consultado"], {"sitio": "Google News", "titulo": "Ubuntu", "url": pagina})
        self.assertTrue(buscar.es_portada("Notícies d'avui") and buscar.es_portada("") and not buscar.es_portada("Linux"))
        self.assertIn("/rss/search?q=Ubuntu&hl=es&gl=ES&ceid=ES%3Aes", falso.llamadas[0])
        portada = buscar.noticias("hoy", "ca")
        self.assertEqual([x["sitio"] for x in portada], ["El Diario", "La Gaceta"])      # la portada, en su orden
        self.assertEqual(portada[0]["extracto"], "Notícia del 23-12-2026.")
        self.assertEqual(portada[0]["consultado"]["titulo"], "portada d'avui")
        self.assertTrue(portada[0]["url"].startswith("https://news.google.com/home?hl=ca"))
        self.assertTrue(falso.llamadas[1].startswith("https://news.google.com/rss?hl=ca&gl=ES"))
        self.usar([("news.google.com", {"_texto": "<html>no es un rss</html>"})])
        self.assertEqual(buscar.noticias("otra cosa", "es"), [])

    def test_tiempo_de_un_lugar_y_caduca_pronto(self):
        falso = self.usar([("geocoding-api.open-meteo.com", GEO), ("api.open-meteo.com/v1/forecast", PREVISION)])
        r = buscar.tiempo("Sevilla?", "es")
        self.assertEqual(len(r), 1)
        f = r[0]
        self.assertEqual((f["sitio"], f["titulo"], f["url"], f["pista"], f["licencia"]),
                         ("Open-Meteo", "El tiempo en Sevilla, Andalucía, España", "https://open-meteo.com/", False, "CC BY 4.0"))
        self.assertEqual(f["extracto"].split("\n"), [
            "Ahora (2026-12-25 12:15, hora de allí): 14,2 °C (sensación de 13 °C), despejado, viento de 7 km/h, humedad del 60 %.",
            "Hoy (2026-12-25): de 6 a 17 °C, poco nuboso, probabilidad de lluvia del 10 %.",
            "Mañana (2026-12-26): de 8 a 15 °C, lluvia, probabilidad de lluvia del 85 %.", "Datos de Open-Meteo."])
        self.assertIn("name=Sevilla&", falso.llamadas[0])
        self.assertIn("latitude=37.38&longitude=-5.97", falso.llamadas[1])
        self.assertEqual(len(buscar.tiempo("Sevilla", "es")), 1)
        self.assertEqual(len(falso.llamadas), 2)                      # de la caché
        ahora = buscar._ahora()
        with mock.patch.object(buscar, "_ahora", lambda: ahora + buscar.CADUCA_TIEMPO + 60):
            buscar.tiempo("Sevilla", "es")
        self.assertEqual(len(falso.llamadas), 4)                      # media hora después se pregunta otra vez
        self.assertIn("Now (2026-12-25 12:15, local time): 14.2 °C (feels like 13 °C), clear sky", buscar.tiempo("Sevilla", "en")[0]["extracto"])

    def test_lugar_que_no_existe(self):
        falso = self.usar([("geocoding-api.open-meteo.com", {"generationtime_ms": 0.2})])
        self.assertEqual(buscar.tiempo("Xqzwv", "es"), [])
        self.assertEqual(buscar.tiempo("Xqzwv", "es"), [])
        self.assertEqual(len(falso.llamadas), 1)                      # (se guarda: no se pregunta otra vez)
        self.assertEqual(buscar.tiempo("?", "es"), [])

    def test_apuntes_y_cita_de_una_pagina_de_la_web(self):
        self.usar([("mcp.exa.ai", EXA), ("geocoding-api.open-meteo.com", GEO), ("api.open-meteo.com/v1/forecast", PREVISION)])
        pagina, tiempo = buscar.web("lock user account linux", "en")[0], buscar.tiempo("Sevilla", "es")[0]
        self.assertEqual(buscar.cita(pagina, "es"),
                         "Fuente: man7.org, «usermod(8) - Linux manual page», https://man7.org/linux/man-pages/man8/usermod.8.html")
        self.assertEqual(buscar.cita(tiempo, "ca"), "Font: Open-Meteo, «El tiempo en Sevilla, Andalucía, España» (CC BY 4.0), https://open-meteo.com/")
        texto = buscar.apuntes([pagina, tiempo], tope=5000)
        self.assertRegex(texto, r"(?s)^FUENTES COMPROBADAS:\n\[1\] Open-Meteo.*RESULTADOS DE BUSCAR EN LA WEB \(hoy es \d\d-\d\d-\d{4};"
                                r".*\[2\] man7\.org: «usermod")
        self.assertNotIn("PISTAS DE FOROS", texto)

    def test_direcciones_permitidas(self):
        for u in ("https://mcp.exa.ai/mcp", "https://news.google.com/rss?hl=es", "https://api.open-meteo.com/v1/forecast?a=1",
                  "https://geocoding-api.open-meteo.com/v1/search?name=a"):
            self.assertTrue(buscar._url_permitida(u), u)
        for u in ("https://www.bing.com/search?q=a", "https://exa.ai/", "http://mcp.exa.ai/mcp", "https://www.google.com/search?q=a",
                  "https://mcp.exa.ai.invalid/mcp", "https://open-meteo.com/"):
            self.assertFalse(buscar._url_permitida(u), u)


CLAVE = "clave-de-prueba-buscador-" + "0003"      # (la del buscador: una de mentira)
CLAVE2 = "clave-de-prueba-buscador-" + "0004"


class ClaveDelBuscador(Base):
    """La clave gratuita y opcional del buscador: va en la cabecera x-api-key SOLO a mcp.exa.ai y solo si hay; nunca en una
    dirección; si el servidor la rechaza, se repite una vez sin ella y se recuerda 10 minutos. Todo con la red fingida."""

    def poner(self, clave=CLAVE):
        self.assertTrue(motores.guardar_clave_buscador(clave)["ok"])
        self.addCleanup(motores.quitar_clave_buscador)

    def opener(self, hacer):
        """Un abridor de urllib de mentira: `hacer(req)` devuelve los bytes de la respuesta o lanza el error; apunta cada petición."""
        class Resp:
            def __init__(s, datos):
                s.headers, s.datos = {}, datos

            def __enter__(s):
                return s

            def __exit__(s, *a):
                return False

            def read(s, n=-1):
                d, s.datos = s.datos, b""
                return d

            def geturl(s):
                return "https://mcp.exa.ai/mcp"
        op = mock.Mock()
        op.vistas = []

        def abrir(req, timeout=None):
            op.vistas.append(req)
            return Resp(hacer(req))
        op.open = abrir
        p = mock.patch.object(buscar, "_opener", op)
        p.start()
        self.addCleanup(p.stop)
        return op

    @staticmethod
    def error(codigo):
        return urllib.error.HTTPError("https://mcp.exa.ai/mcp", codigo, "x", {}, io.BytesIO(b"{}"))

    @staticmethod
    def texto_error(texto):
        return {"result": {"isError": True, "content": [{"type": "text", "text": texto}]}}

    def test_sin_clave_no_hay_cabecera(self):
        op = self.opener(lambda req: json.dumps(EXA).encode("utf-8"))
        self.assertEqual(buscar.clave_no_vale(), False)
        self.assertEqual(buscar._abrir(buscar.URL_WEB, cuerpo={"a": 1}), EXA)
        self.assertFalse(op.vistas[0].has_header("X-api-key"))
        self.assertEqual([h for h in op.vistas[0].headers if "key" in h.lower()], [])

    def test_la_cabecera_va_solo_al_host_del_buscador_y_nunca_en_la_direccion(self):
        self.poner()
        op = self.opener(lambda req: json.dumps(EXA).encode("utf-8"))
        buscar._abrir(buscar.URL_WEB, cuerpo={"jsonrpc": "2.0"})
        exa = op.vistas[0]
        self.assertEqual(exa.get_header("X-api-key"), CLAVE)
        self.assertNotIn(CLAVE, exa.full_url)
        self.assertNotIn(CLAVE, exa.data.decode("utf-8"))
        for u in ("https://es.wikipedia.org/w/rest.php?q=a", "https://api.stackexchange.com/2.3/search",
                  "https://news.google.com/rss/search?q=a", "https://api.open-meteo.com/v1/forecast?a=1",
                  "https://geocoding-api.open-meteo.com/v1/search?name=a", "https://mcp.exa.ai.invalid/mcp", "http://mcp.exa.ai/mcp"):
            buscar._abrir(u)
        for req in op.vistas[1:]:
            self.assertFalse(req.has_header("X-api-key"), req.full_url)
            self.assertNotIn(CLAVE, req.full_url)

    def test_la_clave_no_sigue_una_redireccion_a_otro_sitio(self):
        import urllib.request
        self.poner()
        h = buscar._SoloMismoDominio()
        req = urllib.request.Request(buscar.URL_WEB, data=b"{}", headers={"x-api-key": CLAVE})
        otro = h.redirect_request(req, None, 302, "", {}, "https://news.google.com/rss/x")
        self.assertIsNotNone(otro)
        self.assertFalse(otro.has_header("X-api-key"))
        self.assertEqual([h2 for h2 in otro.headers if "key" in h2.lower()], [])
        self.assertIsNone(h.redirect_request(req, None, 302, "", {}, "https://evil.example/x"))
        # al mismo servidor sí la lleva (es su sitio)
        suyo = h.redirect_request(req, None, 302, "", {}, "https://mcp.exa.ai/otra")
        self.assertEqual(suyo.get_header("X-api-key"), CLAVE)

    def test_clave_rechazada_por_http_se_repite_sin_ella_y_se_recuerda(self):
        self.poner()

        def hacer(req):
            if req.has_header("X-api-key"):
                raise self.error(401)
            return json.dumps(EXA).encode("utf-8")
        op = self.opener(hacer)
        r = buscar.web("lock user account linux", "en")
        self.assertEqual(len(r), 2)                                          # salió bien, sin la clave
        self.assertEqual([q.has_header("X-api-key") for q in op.vistas], [True, False])
        self.assertTrue(buscar.clave_no_vale())
        est = motores.estado()["buscador"]
        self.assertEqual((est["puesta"], est["no_vale"], est["final"]), (True, True, "…0003"))
        self.assertIn("no vale", est["por_que"])
        self.assertNotIn(CLAVE, json.dumps(motores.estado()))
        # durante 10 minutos ya no se manda (una petición, sin cabecera)
        buscar.web("otra cosa distinta de linux", "en")
        self.assertEqual([q.has_header("X-api-key") for q in op.vistas], [True, False, False])
        # pasado el plazo, se vuelve a probar con ella
        ahora = buscar._ahora()
        with mock.patch.object(buscar, "_ahora", lambda: ahora + buscar.ESPERA_CLAVE_MALA + 5):
            self.assertFalse(buscar.clave_no_vale())
            buscar.web("una tercera cosa distinta", "en")
        self.assertTrue(op.vistas[3].has_header("X-api-key"))

    def test_un_403_tambien_y_una_clave_nueva_se_prueba_sola(self):
        self.poner()
        op = self.opener(lambda req: (_ for _ in ()).throw(self.error(403)) if req.has_header("X-api-key")
                         else json.dumps(EXA).encode("utf-8"))
        self.assertEqual(len(buscar.web("lock user account linux", "en")), 2)
        self.assertTrue(buscar.clave_no_vale())
        self.poner(CLAVE2)                                                   # el alumno la cambia: ya no cuenta como rechazada
        self.assertFalse(buscar.clave_no_vale())
        self.assertFalse(motores.estado()["buscador"]["no_vale"])
        buscar.web("otra cosa que no es lo anterior", "en")
        self.assertEqual(op.vistas[-2].get_header("X-api-key"), CLAVE2)

    def test_un_429_con_clave_no_la_da_por_mala_y_aparca_el_sitio(self):
        self.poner()
        op = self.opener(lambda req: (_ for _ in ()).throw(self.error(429)))
        self.assertEqual(buscar.web("lock user account linux", "en"), [])
        self.assertEqual(len(op.vistas), 1)
        self.assertFalse(buscar.clave_no_vale())
        self.assertTrue(buscar._en_espera("exa"))

    def test_clave_rechazada_por_el_texto_se_repite_una_vez_sin_ella(self):
        self.poner()
        for texto in ("Invalid API key", "Unauthorized", "the api_key you sent is invalid"):
            buscar._clave_mala.update(huella="", hasta=0)
            buscar._recientes.clear()
            (conversaciones.carpeta() / "busquedas.json").unlink(missing_ok=True)
            vez = []

            def contesta():
                vez.append(1)
                return self.texto_error(texto) if len(vez) == 1 else EXA
            with mock.patch.object(buscar, "_abrir", Falso([("mcp.exa.ai", contesta)])) as _:
                self.assertEqual(len(buscar.web("lock user account linux", "en")), 2, texto)
            self.assertEqual(len(vez), 2, texto)
            self.assertTrue(buscar.clave_no_vale(), texto)

    def test_el_reintento_es_uno_solo_y_el_corte_despues_sigue_aparcando(self):
        self.poner()
        falso = self.usar([("mcp.exa.ai", self.texto_error("Invalid API key"))])
        self.assertEqual(buscar.web("lock user account linux", "en"), [])
        self.assertEqual(len(falso.llamadas), 2)                             # la primera y UNA repetición
        self.assertFalse(buscar._en_espera("exa"))
        buscar._clave_mala.update(huella="", hasta=0)
        buscar._recientes.clear()
        vez = []
        falso.respuestas = [("mcp.exa.ai", lambda: (vez.append(1), self.texto_error("Invalid API key") if len(vez) == 1 else self.CORTE)[1])]
        self.assertEqual(buscar.web("otra cosa cualquiera aqui", "en"), [])
        self.assertTrue(buscar._en_espera("exa"))                            # el límite aparca igual que antes

    CORTE = WebNoticiasTiempo.CORTE

    def test_el_corte_por_limite_o_un_error_cualquiera_no_dan_la_clave_por_mala(self):
        self.poner()
        corte_con_clave = self.texto_error("You've hit the rate limit. Get a free API key at dashboard.exa.ai/mcp-key")
        falso = self.usar([("mcp.exa.ai", corte_con_clave)])
        self.assertEqual(buscar.web("lock user account linux", "en"), [])
        self.assertEqual(len(falso.llamadas), 1)                             # sin repetir
        self.assertTrue(buscar._en_espera("exa"))
        self.assertFalse(buscar.clave_no_vale())
        buscar._hasta.clear()
        buscar._recientes.clear()
        falso.respuestas = [("mcp.exa.ai", self.texto_error("internal error"))]
        self.assertEqual(buscar.web("otra cosa cualquiera aqui", "en"), [])
        self.assertEqual(len(falso.llamadas), 2)
        self.assertFalse(buscar.clave_no_vale())

    def test_sin_clave_un_error_que_habla_de_claves_no_se_repite(self):
        falso = self.usar([("mcp.exa.ai", self.texto_error("Invalid API key"))])
        self.assertEqual(buscar.web("lock user account linux", "en"), [])
        self.assertEqual(len(falso.llamadas), 1)
        self.assertFalse(buscar.clave_no_vale())

    def test_la_clave_no_queda_en_la_cache_ni_en_los_archivos_de_datos(self):
        self.poner()
        self.opener(lambda req: json.dumps(EXA).encode("utf-8"))
        self.assertEqual(len(buscar.web("lock user account linux", "en")), 2)
        vistos = [f for f in conversaciones.carpeta().rglob("*") if f.is_file()]
        self.assertTrue(any(f.name == "busquedas.json" for f in vistos))
        for f in vistos:
            self.assertNotIn(CLAVE, f.read_text(encoding="utf-8", errors="replace"), f.name)


class PuertaNueva(Puerta):
    """La puerta de verdad con lo nuevo: un cuerpo (solo al buscador), respuestas en eventos y RSS como texto."""

    def test_cuerpo_solo_al_buscador_y_respuesta_en_eventos(self):
        op = self.abridor(b'event: message\ndata: {"result": {"x": 1}}\n\n', url_final="https://mcp.exa.ai/mcp")
        self.assertEqual(buscar._abrir("https://mcp.exa.ai/mcp", cuerpo={"a": 1}), {"result": {"x": 1}})
        req = op.vistas[0][0]
        self.assertEqual((req.data, req.get_method(), req.get_header("Content-type")), (b'{"a": 1}', "POST", "application/json"))
        self.assertIn("text/event-stream", req.get_header("Accept"))
        self.assertEqual(buscar._abrir("https://es.wikipedia.org/x", cuerpo={"a": 1}), {})      # a nadie más
        self.assertEqual(len(op.vistas), 1)

    def test_respuesta_json_corriente_y_rota(self):
        self.abridor(b'{"result": {"y": 2}}', url_final="https://mcp.exa.ai/mcp")
        self.assertEqual(buscar._abrir("https://mcp.exa.ai/mcp", cuerpo={"a": 1}), {"result": {"y": 2}})
        self.abridor(b"no es nada", url_final="https://mcp.exa.ai/mcp")
        self.assertEqual(buscar._abrir("https://mcp.exa.ai/mcp", cuerpo={"a": 1}), {})

    def test_rss_vuelve_como_texto(self):
        op = self.abridor(b"<rss><channel></channel></rss>", url_final="https://news.google.com/rss")
        self.assertEqual(buscar._abrir("https://news.google.com/rss?hl=es"), {"_texto": "<rss><channel></channel></rss>"})
        self.assertIn("rss+xml", op.vistas[0][0].get_header("Accept"))


if __name__ == "__main__":
    unittest.main()
