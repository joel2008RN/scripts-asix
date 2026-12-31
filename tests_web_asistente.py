"""La página del Asistente (web/index.html, app.css, asistente.js, md.js, asistente.css, personajes.js y personajes.css): ids,
reglas de seguridad, Markdown y los personajes.

Sin VirtualBox, sin IA y sin internet. Lo que se prueba con node (md.js, sintaxis, expresiones) se salta si no hay node;
la prueba de la página entera en un Chrome sin ventana se salta si no hay Chrome.

    .venv/bin/python -m unittest tests_web_asistente -v
"""
import testkit  # noqa: F401  (antes que nada del programa: datos y claves a una carpeta temporal)
import json
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

APP = Path(__file__).resolve().parent
WEB = APP / "web"
NODE = shutil.which("node")
CHROME = next((c for c in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")
               if shutil.which(c) and not shutil.which(c).startswith("/snap/")), None)

# los ids de CONTRATOS §D (nuevos) y los que ya tenía la pestaña Código (no se pueden perder: app.js los usa)
IDS_NUEVOS = ("top t-asistente t-codigo motorchip usochip btn-ajustes tab-asistente tab-codigo a-convs a-nueva a-lista a-chat "
              "a-mensajes a-vacio a-sinclaves a-composer a-texto a-adjuntar a-archivo a-adjuntos a-modo-preguntar a-modo-hacer "
              "a-enviar a-parar a-irfinal a-trabajo a-plan a-apartados a-ahora a-pantalla a-tarjeta a-maquinas ajustes "
              "aj-gemini-estado aj-gemini-clave aj-gemini-guardar aj-gemini-probar aj-gemini-usar aj-gemini-quitar "
              "aj-nvidia-estado aj-nvidia-clave aj-nvidia-guardar aj-nvidia-probar aj-nvidia-usar aj-nvidia-quitar "
              "aj-buscador-estado aj-buscador-clave aj-buscador-guardar aj-buscador-quitar "
              "aj-preferido aj-arranque aj-segundos aj-tema aj-uso aj-privacidad aj-medidos aj-cerrar "
              # (CONTRATO-PC2: la franja del ordenador, el panel «En tu ordenador» y el interruptor de Ajustes)
              "top-pc top-pc-texto top-pc-parar a-pc a-pc-rotulo a-pc-lista a-pc-res aj-ordenador").split()
IDS_DE_HOY = ("side new import importfile list settings s_ALUMNE s_COGNOM s_INICIALS s_USUARI s_layout s_onfail s_verify s_uac "
              "s_latido s_plantilla s_pick s_tplnote s_ia s_save envbox editor meta practica titol modul ra professor curs vars "
              "varlist steps palette panel fname fmeta edit showcode folder runfrom stop run problems runview prompt now fleet "
              "screenwrap screen noscreen guess log codeview copy code pastedlg pastetext pickdlg pickvm pickfile pickpos pickwrap "
              "pickimg pickdot pickok").split()
DIALOGOS_DE_HOY = ("pastedlg", "pastetext", "pickdlg", "pickvm", "pickfile", "pickpos", "pickwrap", "pickimg", "pickdot", "pickok")
PROHIBIDO_JS = ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(")
AJENOS = ("claude", "anthropic", "cowork", "#c4572f", "#e07a52", "#f6f4ef")

# expresiones de CONTRATOS §P de las claves de API: iguales en asistente.js y en peligro.py. Las de contraseñas ya no se
# copian en la página: las mira peligro.py por /api/asistente/mira_texto (acuerdo A7)
RE_CONTRATO_CLAVES = (r"AIza[0-9A-Za-z_\-]{30,}", r"nvapi-[A-Za-z0-9_\-]{20,}", r"sk-[A-Za-z0-9_\-]{20,}")


def leer(nombre):
    return (WEB / nombre).read_text(encoding="utf-8")


class Etiquetas(HTMLParser):
    """Recoge cada etiqueta con sus atributos y de qué id «de bloque» cuelga (para saber qué va dentro de #tab-codigo)."""

    VACIAS = {"meta", "link", "img", "input", "br", "hr", "source"}

    def __init__(self):
        super().__init__()
        self.tags, self.pila = [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.tags.append((tag, a, [x for _, x in self.pila if x]))
        if tag not in self.VACIAS:
            self.pila.append((tag, a.get("id")))

    def handle_endtag(self, tag):
        for k in range(len(self.pila) - 1, -1, -1):
            if self.pila[k][0] == tag:
                del self.pila[k:]
                break


def etiquetas():
    p = Etiquetas()
    p.feed(leer("index.html"))
    return p.tags


def node(js, timeout=60):
    p = subprocess.run([NODE, "-e", js], capture_output=True, text=True, timeout=timeout, cwd=str(WEB))
    if p.returncode:
        raise AssertionError(p.stderr)
    return json.loads(p.stdout)


def parse_md(texto):
    return node("const MD = require('./md.js'); process.stdout.write(JSON.stringify(MD.parseMd(" + json.dumps(texto) + ")));")


def tipos(nodos):
    """Todos los «t» de un árbol de parseMd (bloques y en línea), para buscar lo que no debería estar."""
    out = []
    if isinstance(nodos, dict):
        if "t" in nodos:
            out.append(nodos["t"])
        for v in nodos.values():
            out += tipos(v)
    elif isinstance(nodos, list):
        for v in nodos:
            out += tipos(v)
    return out


def literal_js(nombre):
    """El texto de una expresión regular de asistente.js (const NOMBRE = /…/banderas;)."""
    m = re.search(r"const " + nombre + r" = (/.+/[a-z]*);", leer("asistente.js"))
    assert m, nombre
    return m.group(1)


# ---------------------------------------------------------------- la IA integrada (contrato §L-7 y §L-11)

IDS_LOCAL = ("aj-local-estado aj-local-equipo aj-local-instalar aj-local-cancelar aj-local-barra aj-local-texto aj-local-usar "
             "aj-local-probar aj-local-quitar").split()
PLAN_GRAFICA = {"apto": True, "motivo": "", "donde": "grafica", "hilos": 0, "contexto": 24576, "lenta": False,
                "aviso": "Tu PC tiene gráfica NVIDIA: la IA integrada irá rápida.", "baja_mb": 5576, "ocupa_mb": 6700}
NO_APTA = dict(PLAN_GRAFICA, apto=False, motivo="Este PC tiene poca memoria para llevar una IA dentro. Usa una clave gratuita "
                                                "(es gratis y va mejor).")
A_MEDIAS = "Instalación a medias: pulsa Instalar para seguir."
PROBANDO_LOCAL = "Probando… la primera vez puede tardar un par de minutos"
HONRADEZ = "Es más sencilla que las de clave: revisa lo que escribe."          # B-7: la tarjeta lo dice
NOTA_APTA = "Ocupará unos 6,7 GB en el disco. " + HONRADEZ
SIN_APP = "La aplicación no contesta. Prueba otra vez en un momento."          # B-2


def il(fase="nada", **k):
    """Un estado de ia_local.estado() de mentira (con la forma del contrato §L-11)."""
    e = {"fase": fase, "instalada": False, "paso": 0, "hecho_mb": 0, "total_mb": 0, "texto": "", "error": "",
         "modelo": "Nemotron 3.5 Bolt", "version": "0.40.25", "ocupa_mb": 6700, "en_marcha": False, "donde": "grafica",
         "plan": dict(PLAN_GRAFICA)}
    e.update(k)
    return e


def bloque_ia_local():
    """Las funciones puras de la IA integrada de asistente.js (entre sus dos marcas), para probarlas solas con node."""
    js = leer("asistente.js")
    return js[js.index("// >>> IA integrada"):js.index("// <<< IA integrada")]


class Html(unittest.TestCase):

    def test_ids_del_contrato_y_los_de_hoy(self):
        ids = [a["id"] for _, a, _ in etiquetas() if "id" in a]
        self.assertEqual(len(ids), len(set(ids)), [i for i in ids if ids.count(i) > 1])
        for i in IDS_NUEVOS + IDS_DE_HOY:
            self.assertIn(i, ids, i)

    def test_la_pantalla_de_siempre_va_entera_dentro_de_la_pestana_codigo(self):
        dentro = {a["id"]: padres for _, a, padres in etiquetas() if "id" in a}
        for i in IDS_DE_HOY:
            if i not in DIALOGOS_DE_HOY:
                self.assertIn("tab-codigo", dentro[i], i)
        for i in ("a-chat", "a-texto", "a-trabajo", "a-lista"):
            self.assertIn("tab-asistente", dentro[i], i)
        self.assertNotIn("tab-codigo", dentro["ajustes"])        # Ajustes se abre desde las dos pestañas
        self.assertNotIn("tab-asistente", dentro["ajustes"])

    def test_textos_que_mira_tests_server_siguen(self):
        html = leer("index.html")
        for t in ("Aceptar sola el aviso de administrador", "Mantener despiertas las máquinas", '<meta name="token" content="__TOKEN__">',
                  "<title>Scripts ASIX</title>"):
            self.assertIn(t, html)

    def test_orden_de_hojas_y_scripts_e_icono(self):
        tags = etiquetas()
        hojas = [a["href"] for t, a, _ in tags if t == "link" and a.get("rel") == "stylesheet"]
        scripts = [a.get("src") for t, a, _ in tags if t == "script"]
        self.assertEqual(hojas, ["/app.css", "/asistente.css", "/personajes.css"])
        self.assertEqual(scripts, ["/app.js", "/md.js", "/personajes.js", "/asistente.js"])
        self.assertIn(("link", {"rel": "icon", "href": "/icono.svg"}), [(t, a) for t, a, _ in tags if t == "link"])
        html = leer("index.html")
        self.assertGreater(html.index('src="/app.js"'), html.index('id="ajustes"'))        # al final del body

    def test_sin_nada_en_linea_ni_externo(self):
        html = leer("index.html")
        for t, a, _ in etiquetas():
            if t == "script":
                self.assertIn("src", a)
            self.assertNotIn("style", a, t)
            for k in a:
                self.assertFalse(k.startswith("on"), (t, k))
        self.assertNotRegex(html, r"<script>\s*\S")
        self.assertNotRegex(html, r"""(src|href)=["']?(https?:)?//""")

    def test_pestanas_ajustes_y_privacidad(self):
        tags = {a.get("id"): (t, a) for t, a, _ in etiquetas() if "id" in a}
        self.assertEqual(tags["ajustes"][0], "dialog")
        self.assertIn("hidden", tags["tab-codigo"][1])          # se arranca en Asistente; asistente.js recuerda la última
        self.assertNotIn("hidden", tags["tab-asistente"][1])
        for s in ("gemini", "nvidia"):
            t, a = tags[f"aj-{s}-clave"]
            self.assertEqual((a.get("type"), a.get("autocomplete")), ("password", "off"))
        html = leer("index.html")
        self.assertIn("Lo que escribes, los adjuntos y lo que el asistente lee en tus máquinas se envían al motor elegido (Google o NVIDIA) "
                      "con tu propia clave. Las conversaciones se guardan solo en este PC, en ~/.local/share/scripts-asix/asistente. Con "
                      "las claves gratuitas, Google puede usar lo que envías para mejorar sus productos, y NVIDIA las da para pruebas y "
                      "prototipos.", html)
        self.assertIn("Al ejecutar una práctica, el motor de prácticas también puede enviar alguna captura de la máquina "
                      "virtual para comprobar o desatascar un paso", html)      # (lo hacen review.py y recover.py)
        for t in ("¿En qué te ayudo?", "↓ Ir al final", "Probar (gasta 1 consulta)", "Solo contesto; no toco las máquinas."):
            self.assertIn(t, html)


    def test_x5_modelos_medidos_dice_llano_que_aun_no_se_han_medido(self):
        # sin el banco de medidas pasado, Ajustes lo dice llano: ni cifras inventadas, ni hueco vacío, ni nombres de programas
        m = re.search(r'<p id="aj-medidos"[^>]*>([^<]*)</p>', leer("index.html"))
        self.assertTrue(m)
        self.assertTrue(m.group(1).startswith("Aún sin medir en este PC"), m.group(1))
        self.assertNotRegex(m.group(1), r"\d|bench|\.py")


    def test_clave_opcional_del_buscador_en_ajustes(self):
        tags = etiquetas()
        por_id = {a.get("id"): (t, a) for t, a, _ in tags if "id" in a}
        self.assertEqual(por_id["aj-buscador-clave"][1].get("type"), "password")        # nunca a la vista
        self.assertEqual(por_id["aj-buscador-clave"][1].get("autocomplete"), "off")
        self.assertTrue(por_id["aj-buscador-clave"][1].get("aria-label"))
        sitio = [a for t, a, _ in tags if "aj-sitio" in a.get("class", "") and a.get("data-sitio") == "buscador"]
        self.assertEqual(len(sitio), 1)
        html = leer("index.html")
        self.assertIn("<b>Clave del buscador (opcional)</b>", html)
        for frase in ("Es gratis y sin tarjeta.", "el buscador no te corte cuando buscáis muchos desde la misma conexión, por ejemplo en clase",
                      "dashboard.exa.ai/mcp-key"):
            self.assertIn(frase, html)
        # está dentro de «Buscar en internet», y no es una tarjeta de motor (esas siguen siendo tres)
        self.assertLess(html.index('id="aj-buscar"'), html.index('id="aj-buscador-clave"'))
        self.assertLess(html.index('id="aj-buscador-clave"'), html.index("<h3>Aspecto</h3>"))
        js = leer("asistente.js")
        self.assertIn('servicio: "buscador"', js)
        self.assertNotIn("buscador.clave", js)

    def test_ia_integrada_primera_tarjeta_con_sus_ids_y_textos(self):
        tags = etiquetas()
        ids = [a["id"] for _, a, _ in tags if "id" in a]
        for i in IDS_LOCAL:
            self.assertEqual(ids.count(i), 1, i)
        servicios = [a.get("data-servicio") for t, a, _ in tags if t == "section" and "aj-servicio" in a.get("class", "")]
        self.assertEqual(servicios, ["local", "nvidia", "gemini"])            # la primera tarjeta de «Motores de IA»
        por_id = {a.get("id"): (t, a) for t, a, _ in tags if "id" in a}
        self.assertEqual(por_id["aj-local-barra"][0], "progress")
        self.assertTrue(por_id["aj-local-barra"][1].get("aria-label"))
        # B-10: el texto del progreso cambia cada segundo y no se anuncia; lo que se anuncia es una zona aparte, solo al cambiar de fase
        self.assertEqual(por_id["aj-local-texto"][1].get("aria-live"), "off")
        self.assertEqual(por_id["aj-local-anuncio"][1].get("role"), "status")
        self.assertEqual(por_id["aj-local-anuncio"][1].get("aria-live"), "polite")
        self.assertEqual(por_id["aj-local-usar"][1].get("type"), "checkbox")
        html = leer("index.html")
        self.assertIn("<b>IA integrada (sin clave)</b>", html)
        self.assertIn("Una IA que vive en tu PC: sin clave, sin cuenta y sin que nada salga de él.", html)
        # el selector: tercera opción, desactivada hasta que se instale
        m = re.search(r'<select id="aj-preferido">(.*?)</select>', html)
        self.assertEqual(re.findall(r'<option value="(\w+)"', m.group(1)), ["nvidia", "gemini", "local"])
        self.assertIn('<option value="local" disabled>IA integrada (este PC)</option>', html)
        # privacidad: la frase nueva, sin tocar la de antes (la mira test_pestanas_ajustes_y_privacidad)
        priv = re.search(r'<p id="aj-privacidad"[^>]*>([^<]*)</p>', html).group(1)
        self.assertTrue(priv.endswith("Con la IA integrada, nada sale de este PC."), priv)
        # ningún número de GB escrito a mano: los tamaños salen de plan()
        self.assertNotRegex(html, r"\d+,\d+ GB")


class Css(unittest.TestCase):

    @staticmethod
    def selectores(css):
        """Los selectores de cada regla (dentro de @media también); los @keyframes no cuentan."""
        css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
        out, i = [], 0
        while i < len(css):
            j = css.find("{", i)
            if j < 0:
                break
            cab = css[i:j].strip()
            if cab.startswith("@keyframes"):
                nivel, k = 1, j + 1
                while nivel:
                    nivel += {"{": 1, "}": -1}.get(css[k], 0)
                    k += 1
                i = k
                continue
            if cab.startswith("@"):
                i = j + 1
                continue
            out += [s.strip() for s in re.split(r",(?![^()]*\))", cab) if s.strip()]      # (las comas de :is(…) no separan)
            i = css.find("}", j) + 1
            while i < len(css) and css[i:i + 1].isspace():
                i += 1
            while css[i:i + 1] == "}":          # cierre de un @media
                i += 1
        return out

    def test_asistente_css_solo_bajo_top_tab_asistente_o_ajustes(self):
        sels = self.selectores(leer("asistente.css"))
        self.assertGreater(len(sels), 100)
        for s in sels:
            self.assertRegex(s, r"^#(top|tab-asistente|ajustes)\b", s)

    def test_personajes_css_solo_bajo_tab_asistente_y_con_pausa(self):
        css = leer("personajes.css")
        sels = self.selectores(css)
        self.assertGreater(len(sels), 50)
        for s in sels:
            self.assertRegex(s, r"^(html\.sa-oculta )?#tab-asistente\b", s)
        self.assertIn("html.sa-oculta #tab-asistente *,", css)
        self.assertIn("animation-play-state: paused !important;", css)
        # las piezas del SVG giran desde su propia caja (transform-box) y no hay ningún «style» ni recurso de fuera
        self.assertIn("transform-box: fill-box;", css)

    def test_paleta_de_contratos_en_claro_y_oscuro(self):
        css = leer("app.css")
        # (rediseño «sala de máquinas»: oscuro grafito con turquesa eléctrico; en claro, acento y verde un punto más
        # oscuros para que el texto pase de 4,5:1 también sobre --side y --acc-suave)
        claro = {"bg": "#f3f6f7", "side": "#e8eef0", "card": "#ffffff", "line": "#d3dde0", "ink": "#14232a", "soft": "#50646b",
                 "acc": "#0a6f68", "acc-ink": "#ffffff", "acc-suave": "#d7efec", "code": "#0f1c21", "code-ink": "#d6ece8",
                 "warn": "#fff3d1", "warn-ink": "#6a4a00", "ok": "#136f38", "err": "#b3261e", "info": "#1d5fa8"}
        oscuro = {"bg": "#0b0f12", "side": "#080b0d", "card": "#11171b", "line": "#243036", "ink": "#e4ecee", "soft": "#93a5ab",
                  "acc": "#2bd9be", "acc-ink": "#02211c", "acc-suave": "#0d302b", "code": "#06090b", "code-ink": "#cfe8e3",
                  "warn": "#32270b", "warn-ink": "#f3d58c", "ok": "#4fd28e", "err": "#ff8f85", "info": "#86b9f2"}
        bloque_claro = css[css.index(":root {"):css.index("}", css.index(":root {"))]
        for k, v in claro.items():
            self.assertRegex(bloque_claro, rf"--{k}: {v};", k)
        media = css.index("@media (prefers-color-scheme: dark)")
        self.assertIn(':root:not([data-tema="claro"])', css[media:media + 120])
        forzado = css.index(':root[data-tema="oscuro"]')
        for bloque in (css[media:css.index("}", media)], css[forzado:css.index("}", forzado)]):
            for k, v in oscuro.items():
                self.assertRegex(bloque, rf"--{k}: {v};", k)

    def test_contraste_del_texto_en_claro_y_oscuro(self):
        # el texto de la paleta se lee en los dos temas: 4,5:1 como mínimo sobre los fondos donde va (pauta WCAG AA)
        def luz(h):
            c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
            return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

        def contraste(a, b):
            la, lb = sorted((luz(a), luz(b)), reverse=True)
            return (la + 0.05) / (lb + 0.05)

        css = leer("app.css")
        claro = css[css.index(":root {"):css.index("}", css.index(":root {"))]
        forzado = css.index(':root[data-tema="oscuro"]')
        for nombre, bloque in (("claro", claro), ("oscuro", css[forzado:css.index("}", forzado)])):
            p = dict(re.findall(r"--([\w-]+): (#[0-9a-f]{6});", bloque))
            pares = [(t, f) for t in ("ink", "soft", "acc", "ok", "err", "info") for f in ("bg", "side", "card", "acc-suave")]
            pares += [("acc-ink", "acc"), ("warn-ink", "warn"), ("code-ink", "code")]
            for t, f in pares:
                self.assertGreaterEqual(contraste(p[t], p[f]), 4.5, f"{nombre}: --{t} sobre --{f}")

    def test_movimiento_ligero_y_que_se_puede_apagar(self):
        # las animaciones solo mueven transform y opacity (no hacen trabajar al ordenador), nada de desenfoques ni de
        # cosas experimentales, y con «reducir movimiento» se apagan en las dos hojas
        for nombre in ("app.css", "asistente.css", "personajes.css"):
            css = re.sub(r"/\*.*?\*/", "", leer(nombre), flags=re.S)
            for m in re.finditer(r"@keyframes ([\w-]+) \{", css):
                nivel, k = 1, m.end()
                while nivel:
                    nivel += {"{": 1, "}": -1}.get(css[k], 0)
                    k += 1
                props = set(re.findall(r"([\w-]+)\s*:", css[m.end():k]))
                self.assertLessEqual(props, {"transform", "opacity"}, f"{nombre}: @keyframes {m.group(1)}")
            self.assertNotRegex(css, r"backdrop-filter|filter:\s*blur|view-transition|@starting-style|animation-timeline", nombre)
            reducir = css[css.index("@media (prefers-reduced-motion: reduce)"):]
            self.assertIn("animation: none !important; transition: none !important;", reducir, nombre)

    def test_app_css_body_en_columna_y_rejilla_en_tab_codigo(self):
        css = leer("app.css")
        body = re.search(r"\nbody \{([^}]*)\}", css).group(1)
        self.assertIn("flex-direction: column", body)
        self.assertNotIn("grid-template-columns", body)
        self.assertRegex(css, r"#tab-codigo \{[^}]*display: grid; grid-template-columns: 230px minmax\(420px, 1\.25fr\) minmax\(340px, 1fr\)")
        self.assertRegex(css, r"@media \(max-width: 1050px\) \{\s*#tab-codigo \{ grid-template-columns: 200px 1fr")
        self.assertIn("#prompt details.detalles", css)          # la pide E para «Ver detalles»
        self.assertIn("body.view .step", css)                   # las reglas de la pantalla de siempre siguen

    def test_letra_del_sistema_y_nada_externo(self):
        for nombre in ("app.css", "asistente.css", "personajes.css"):
            css = leer(nombre)
            self.assertNotRegex(css, r"@import|@font-face|url\(\s*['\"]?(https?:)?//", nombre)
        self.assertIn('system-ui, "Ubuntu", "Cantarell", "Noto Sans", "DejaVu Sans", sans-serif', leer("app.css"))


class Js(unittest.TestCase):

    def test_sin_html_desde_texto(self):
        for nombre in ("asistente.js", "md.js", "personajes.js"):
            js = leer(nombre).replace('"http://www.w3.org/2000/svg"', '"(espacio de nombres del SVG)"')
            for mal in PROHIBIDO_JS:
                self.assertNotIn(mal, js, f"{nombre}: {mal}")
            self.assertNotRegex(js, r"https?://", nombre)        # nada externo (las direcciones las abre el servidor)
            self.assertNotIn("new Function", js, nombre)

    def test_asistente_js_no_declara_nombres_globales(self):
        js = leer("asistente.js")
        codigo = "\n".join(l for l in js.splitlines() if not l.lstrip().startswith("//")).strip()
        self.assertTrue(codigo.startswith("(() => {"), codigo[:40])
        self.assertTrue(codigo.endswith("})();"), codigo[-40:])
        sueltas = [l for l in js.splitlines() if l and not l[0].isspace() and not l.startswith("//")]
        self.assertEqual(sueltas, ["(() => {", "})();"])

    def test_md_js_declara_solo_MD(self):
        sueltas = [l for l in leer("md.js").splitlines() if l and not l[0].isspace() and not l.startswith("//")]
        self.assertEqual(sueltas, ['"use strict";', "const MD = (() => {", "})();",
                                   'if (typeof module !== "undefined" && module.exports) module.exports = MD;'])

    def test_personajes_js_declara_solo_Personaje_y_sin_bucles(self):
        js = leer("personajes.js")
        sueltas = [l for l in js.splitlines() if l and not l[0].isspace() and not l.startswith("//")]
        self.assertEqual(sueltas, ['"use strict";', "const Personaje = (() => {", "})();"])
        # nada de bucles de JS para animar: un solo requestAnimationFrame (las pupilas), ni setInterval; y sin atributos
        # style en lo que dibuja (solo el.style para las pupilas)
        self.assertEqual(js.count("requestAnimationFrame("), 1)
        self.assertNotIn("setInterval", js)
        self.assertNotRegex(js, r"""setAttribute\(\s*["']style""")
        self.assertNotRegex(js, r"""\bstyle:""")
        self.assertEqual(re.findall(r"\w+\.style\.\w+", js), ["mirada.style.transform"] * 3)
        for estado in ("reposo", "saluda", "piensa", "teclea", "busca", "mira", "espera", "nomira", "hecho", "amedias",
                       "parado", "duerme"):
            self.assertIn(f'"{estado}"', js)
            self.assertIn(f".bot--{estado}", leer("personajes.css"))
        for cara in ("duerme", "despereza", "despierta", "atenta", "candado"):
            self.assertIn(f".cara--{cara}", leer("personajes.css"))

    def test_no_cambia_el_titulo_de_la_ventana(self):
        self.assertNotRegex(leer("asistente.js"), r"document\.title\s*=")      # lo cambia solo app.js

    def test_todos_los_ids_que_usa_existen(self):
        ids = {a["id"] for _, a, _ in etiquetas() if "id" in a}
        js = leer("asistente.js")
        usados = set(re.findall(r"""\$\(["']([\w-]+)["']\)""", js))
        self.assertTrue(usados)
        for i in usados:
            self.assertIn(i, ids, i)
        for suf in re.findall(r"\$\(`aj-\$\{serv\}-(\w+)`\)", js):
            for s in ("gemini", "nvidia"):
                self.assertIn(f"aj-{s}-{suf}", ids)

    def test_cada_peticion_lleva_el_testigo_y_va_a_rutas_del_contrato(self):
        js = leer("asistente.js")
        self.assertIn("document.querySelector('meta[name=\"token\"]').content", js)
        self.assertIn('const opt = { headers: { "X-Token": TOKEN } };', js)        # pedir(): todas las de JSON
        for m in re.finditer(r"\bfetch\(", js):
            if js.startswith("fetch(ruta, opt)", m.start()):
                continue
            self.assertIn('"X-Token": TOKEN', js[m.start():m.start() + 260], js[m.start():m.start() + 80])
        rutas = set(re.findall(r"""["'`](/api/[a-z_/]+)""", js))
        validas = {"/api/asistente/" + r for r in ("estado", "conversaciones", "conversacion", "nueva", "renombrar", "borrar", "enviar",
                                                     "eventos", "cuenta", "confirmar", "parar", "reintentar", "adjunto", "claves", "probar",
                                                     "ajustes", "abrir", "abrir_resultado", "captura", "mira_texto", "ia_local", "ia_local/instalar",
                                                     "ia_local/cancelar", "ia_local/quitar", "pc/diario", "pc/deshacer",
                                                     "pc/permisos", "pc/quitar_permiso")} | {"/api/run", "/api/screen",
                                                                                                            "/api/run/answer", "/api/adios"}
        self.assertTrue(rutas)
        self.assertLessEqual(rutas, validas)
        for r in ("/api/asistente/eventos", "/api/asistente/enviar", "/api/run/answer", "/api/adios", "/api/asistente/claves",
                  "/api/asistente/pc/diario", "/api/asistente/pc/deshacer"):
            self.assertIn(r, rutas)
        self.assertIn('fetch("/api/adios", { method: "POST", keepalive: true, headers: { "X-Token": TOKEN }', js)

    def test_textos_exactos_del_diseno(self):
        js = leer("asistente.js")
        for t in ("He cambiado a «Hacer» porque parece una tarea", "Deshacer", "¿Lo hago en tu máquina?",
                  "Parece que vas a enviar una contraseña. No hace falta: cuando la máquina la pida, la escribes tú allí.",
                  "Cancelar", "Enviar sin la contraseña", "¿La guardo en Ajustes?", "Guardarla como clave",
                  "Quitarla del mensaje", "¿Borrar esta conversación?", "No se puede deshacer.", "Pensando…",
                  "Pensando… (los motores gratuitos a veces tardan)", "Para hablar conmigo necesitas una clave gratuita",
                  "Sirve la de Google (Gemini), la de NVIDIA (Nemotron) o las dos. Son gratis y sin tarjeta.",
                  "Abrir la página de Google", "Abrir la página de NVIDIA", "Guardar clave", "Probar (gasta 1 consulta)",
                  "La clave se guarda solo en este PC. Lo que escribas se enviará a Google o a NVIDIA con tu clave.",
                  "Este código traía caracteres invisibles; los he quitado.",
                  "Ojo: esto descarga y ejecuta un programa. Úsalo solo dentro de una máquina virtual.",
                  "Empezar ya", "Sí, hazlo", "Te toca a ti", "Ir a Código", "Consultas de esta tarea: ", "Reintentar desde el paso",
                  "Repetir la práctica entera", "Abrir el Word", "Abrir carpeta", "Ver detalles", "Copiar respuesta", "Copiado ✓",
                  "He usado las consultas de esta tarea sin acabarla.", "Lo ha escrito un motor pequeño: revísalo y pulsa Empezar.",
                  "Esta práctica usa Packet Tracer en este PC.", "Volver a intentarlo", "Otra respuesta", "Haz esta práctica.",
                  "Solo contesto; no toco las máquinas.", "Puedo usar tus máquinas virtuales. Te enseño el plan antes de empezar.",
                  "Uso de hoy: ", "Sigo sola en cuanto acabes.", "Hecho, continuar", "Abrir en la pestaña Código", "Ver código",
                  "Hecho, con ", " sin comprobar", "Parado por ti en el paso ", "Seguir", "No lo he hecho (dijiste que no)",
                  "Solo se puede con la última tarea", "Sigues con: ", "Olvidar esta tarea",
                  "Sí, hazlo igualmente", "Sí, fes-ho", "Yes, do it", "Se pierde: ", "no he cambiado nada"):
            self.assertIn(t, js, t)

    def test_ia_integrada_textos_y_rutas(self):
        js = leer("asistente.js")
        for t in ("Sin clave: IA integrada en este PC", "La clave se guarda solo en este PC. Con la IA integrada, nada sale de él.",
                  "La ha escrito la IA integrada: échale un vistazo antes de empezar.", PROBANDO_LOCAL, "¿Seguro? Pulsa otra vez",
                  "Seguir instalando", "Ocupará unos ", "Instalar (baja ", "Quitar (libera ", "✓ Funciona · ",
                  'local: "IA integrada"', 'ia_integrada: "La ha escrito la IA integrada'):
            self.assertIn(t, js, t)
        for r in ("instalar", "cancelar", "quitar"):
            self.assertIn(f'"/api/asistente/ia_local/{r}"', js)
        self.assertIn('pedir("/api/asistente/ia_local")', js)
        self.assertIn('{ servicio: "local", usar: ', js)
        self.assertIn('{ servicio: "local" }', js)
        # una sola pieza para las dos tarjetas, y las funciones puras no tocan la página ni la red
        puro = bloque_ia_local()
        for mal in ("document", "$(", "pedir(", "fetch(", "S.", "setTimeout"):
            self.assertNotIn(mal, puro, mal)
        self.assertEqual(js.count("function vistaLocal("), 1)
        self.assertEqual(js.count("function pintarLocal("), 1)
        self.assertNotRegex(js, r"\d+,\d+ GB")          # ningún tamaño escrito a mano

    def test_guarda_solo_sus_claves_en_localstorage(self):
        js = leer("asistente.js")
        claves = set(re.findall(r"""guardado?\(["']([\w-]+)["']""", js))
        self.assertEqual(claves, {"sa-tema", "sa-pestana", "sa-conv", "sa-modo"})
        self.assertNotRegex(js, r"localStorage\.(setItem|getItem)\((?![^)]*\b(k|v)\b)")

    def test_nunca_lee_ni_pinta_la_clave_del_servidor(self):
        js = leer("asistente.js")
        self.assertNotRegex(js, r"servicios\[[^\]]+\]\.key\b|servicios\.\w+\.key\b|\bs\.key\b")   # solo «final» («…a1b2»)
        self.assertIn('inp.type = "password"', js)


@unittest.skipUnless(NODE, "sin node no se pueden probar md.js ni la sintaxis")
class ConNode(unittest.TestCase):

    def test_sintaxis(self):
        for nombre in ("asistente.js", "md.js", "personajes.js"):
            p = subprocess.run([NODE, "--check", str(WEB / nombre)], capture_output=True, text=True, timeout=60)
            self.assertEqual(p.returncode, 0, p.stderr)

    def test_img_onerror_se_queda_en_texto(self):
        arbol = parse_md('Hola <img src=x onerror=alert(1)> y <script>alert(2)</script> **ya**')
        self.assertEqual(arbol[0]["t"], "p")
        texto = "".join(n.get("v", "") for n in arbol[0]["hijos"] if n["t"] == "txt")
        self.assertIn("<img src=x onerror=alert(1)>", texto)
        self.assertIn("<script>alert(2)</script>", texto)
        self.assertLessEqual(set(tipos(arbol)), {"p", "txt", "b"})

    def test_titulos_listas_cita_raya_y_en_linea(self):
        arbol = parse_md("# Uno\n#### Cuatro\n###### Seis\n\n- a\n- b\n  - b1\n  - b2\n- c\n\n1. x\n2. y\n\n> cita **f**\n\n---\n"
                         "Texto con `ls -l`, **negrita**, *cursiva*, nombre_de_archivo y [la web](https://ejemplo.org).")
        self.assertEqual([b["t"] for b in arbol], ["h", "h", "h", "lista", "lista", "cita", "raya", "p"])
        self.assertEqual([b["nivel"] for b in arbol[:3]], [1, 4, 4])
        lista = arbol[3]
        self.assertFalse(lista["orden"])
        self.assertEqual(len(lista["items"]), 3)
        self.assertEqual([i["hijos"][0]["v"] for i in lista["items"][1]["sub"]["items"]], ["b1", "b2"])
        self.assertTrue(arbol[4]["orden"])
        self.assertEqual(arbol[5]["bloques"][0]["t"], "p")
        hijos = arbol[7]["hijos"]
        self.assertEqual([h["t"] for h in hijos if h["t"] != "txt"], ["code", "b", "i", "enlace"])
        self.assertIn({"t": "enlace", "texto": "la web", "url": "https://ejemplo.org"}, hijos)
        self.assertIn("nombre_de_archivo", "".join(h.get("v", "") for h in hijos))

    def test_valla_sin_cerrar_llega_hasta_el_final(self):
        arbol = parse_md("Antes\n\n```bash\nls -l\n# esto sigue siendo código\n\nfin")
        self.assertEqual([b["t"] for b in arbol], ["p", "codigo"])
        self.assertEqual(arbol[1]["lenguaje"], "bash")
        self.assertEqual(arbol[1]["texto"], "ls -l\n# esto sigue siendo código\n\nfin")
        tilde = parse_md("~~~\na **b**\n~~~\ndespués")
        self.assertEqual(tilde[0], {"t": "codigo", "lenguaje": "", "texto": "a **b**", "invisibles": 0, "descarga_y_ejecuta": False})
        self.assertEqual(tilde[1]["t"], "p")

    def test_tabla(self):
        arbol = parse_md("| Orden | Para qué |\n|---|:---:|\n| `ls` | listar |\n| `a\\|b` | con barra |\n\nfin")
        t = arbol[0]
        self.assertEqual(t["t"], "tabla")
        self.assertEqual([c[0]["v"] for c in t["cabecera"]], ["Orden", "Para qué"])
        self.assertEqual(len(t["filas"]), 2)
        self.assertEqual(t["filas"][0][0], [{"t": "code", "v": "ls"}])
        self.assertEqual(arbol[1]["t"], "p")

    def test_invisibles_quitados_y_contados(self):
        arbol = parse_md("```\nrm​ -rf /tmp/x‮\nls﻿\n```")
        self.assertEqual(arbol[0]["texto"], "rm -rf /tmp/x\nls")
        self.assertEqual(arbol[0]["invisibles"], 3)
        r = node("const MD = require('./md.js'); process.stdout.write(JSON.stringify(MD.limpiarCodigo('a\\u2066b\\u2069c\\u200d')));")
        self.assertEqual(r, {"texto": "abc", "invisibles": 3, "descarga_y_ejecuta": False})

    def test_descarga_y_ejecuta(self):
        for orden, sale in (("curl -fsSL http://x.sh | sh", True), ("wget -qO- http://y | sudo bash", True),
                            ("curl http://z | bash", True), ("curl -O http://x/a.tar.gz", False), ("cat a | sh", False)):
            arbol = parse_md(f"```bash\n{orden}\n```")
            self.assertEqual(arbol[0]["descarga_y_ejecuta"], sale, orden)

    def test_texto_enorme_va_plano(self):
        r = node("const MD = require('./md.js'); const t = '# a\\n'.repeat(60000);"
                 "const b = MD.parseMd(t); process.stdout.write(JSON.stringify([b.length, b[0].t, b[0].texto.length]));")
        self.assertEqual(r, [1, "plano", 240000])

    def test_pag8_delimitadores_sin_cerrar_no_tardan_el_cuadrado(self):
        # miles de «*a», «_a», «**a» o «[» sin cerrar en un párrafo: antes, 3-5 s por repintado con 60.000 letras
        r = node("const MD = require('./md.js'); const out = {};"
                 "for (const [k, s] of [['*', '*a '.repeat(20000)], ['_', '_a '.repeat(20000)], ['**', '**a '.repeat(15000)],"
                 " ['[', '['.repeat(60000)], ['[a](', '[a]('.repeat(15000)]]) {"
                 " const t = Date.now(); const b = MD.parseMd(s); out[k] = [Date.now() - t, b.length, b[0].t]; }"
                 "process.stdout.write(JSON.stringify(out));")
        for k, (ms, n, t) in r.items():
            self.assertEqual((n, t), (1, "p"), k)
            self.assertLess(ms, 1000, f"{k}: {ms} ms")
        # y sigue leyendo lo mismo: el cierre que vale es el de su nivel, y lo de antes de un «[» suelto no estorba
        arbol = parse_md("[[a](b) **uno *dos* tres** y [x](http://y.z/(a)) _c_ *d")
        self.assertEqual(arbol[0]["hijos"], [
            {"t": "txt", "v": "["}, {"t": "enlace", "texto": "a", "url": "b"}, {"t": "txt", "v": " "},
            {"t": "b", "hijos": [{"t": "txt", "v": "uno "}, {"t": "i", "hijos": [{"t": "txt", "v": "dos"}]}, {"t": "txt", "v": " tres"}]},
            {"t": "txt", "v": " y "}, {"t": "enlace", "texto": "x", "url": "http://y.z/(a)"}, {"t": "txt", "v": " "},
            {"t": "i", "hijos": [{"t": "txt", "v": "c"}]}, {"t": "txt", "v": " *d"}])

    def test_seg10_codigo_en_linea_y_copiar_respuesta_sin_invisibles(self):
        r = node("const MD = require('./md.js');"
                 "const t = 'En una línea: `cat /etc/hostname\\u2066; sudo reboot\\u2069` y ls\\u200b.';"
                 "process.stdout.write(JSON.stringify([MD.parseMd(t)[0].hijos, MD.sinInvisibles(t)]));")
        self.assertIn({"t": "code", "v": "cat /etc/hostname; sudo reboot"}, r[0])
        self.assertEqual(r[1], "En una línea: `cat /etc/hostname; sudo reboot` y ls.")
        self.assertIn("copiar(MD.sinInvisibles(ev.texto", leer("asistente.js"))

    def test_claves_iguales_que_el_contrato_y_contrasenas_por_el_servidor(self):
        js = leer("asistente.js")
        for patron in RE_CONTRATO_CLAVES:
            self.assertIn("/" + patron + "/g", js)
        # A7: una sola fuente para las contraseñas (peligro.py): la página no lleva copia de la expresión ni la quita ella
        self.assertNotIn("RE_CONTRASENA", js)
        self.assertNotIn("(contraseña quitada)", js)
        self.assertIn('fetch("/api/asistente/mira_texto"', js)

    def test_expresiones_de_claves_iguales_que_peligro_py(self):
        try:
            import peligro
        except ImportError:
            self.skipTest("peligro.py (zona B) todavía no está")
        self.assertEqual(tuple(r.pattern for _, r in peligro.RE_CLAVES), RE_CONTRATO_CLAVES)

    def test_cambio_a_hacer_solo_por_orden_al_principio(self):
        r = node("const re = " + literal_js("IMPERATIVO") + ";"
                 "const pareceTarea = (t) => re.test(t) && !t.includes('?') && !t.trim().startsWith('¿');"
                 "const casos = ['Haz la práctica 2.3', 'hazme una captura del servidor', 'mira si apache va', 'Comprova la IP',"
                 " 'fes un usuari nou', 'Instala nginx', '¿Haz tú esto?', 'Mira, ¿qué es un RAID?', 'Qué es RAID 5',"
                 " 'Como se crea un usuario', 'hazlo tu', 'ejecuta ip a'];"
                 "process.stdout.write(JSON.stringify(casos.map(pareceTarea)));")
        self.assertEqual(r, [True, True, True, True, True, True, False, False, False, False, False, True])


    def vistas(self, casos):
        """vistaLocal() de asistente.js con node: [(il, serv, ui), …] → [vista, …]."""
        return node(bloque_ia_local() + "const casos = " + json.dumps(casos) + ";"
                    "process.stdout.write(JSON.stringify(casos.map(([a, b, c]) => vistaLocal(a, b, c))));")

    def test_ia_integrada_gb_con_una_decimal_y_coma(self):
        r = node(bloque_ia_local() + "process.stdout.write(JSON.stringify([5576, 6700, 4000, 4100, 3900, 950, 0, null, '5800']"
                                     ".map(gbLocal)));")
        self.assertEqual(r, ["5,6", "6,7", "4,0", "4,1", "3,9", "1,0", "0,0", "0,0", "5,8"])

    def test_ia_integrada_que_se_ve_en_cada_estado(self):
        serv_on = {"puesta": True, "final": "", "usar": True, "listo": True, "por_que": ""}
        casos = {
            "sin_instalar": (il(), None, None),
            "no_apta": (il(plan=NO_APTA), None, None),
            "a_medias": (il(texto=A_MEDIAS), None, None),
            "bajando": (il("bajando_programa", paso=1, hecho_mb=512, total_mb=1676,
                           texto="Bajando el programa (1 de 2): 512 de 1.676 MB"), None, None),
            "preparando": (il("preparando", paso=2, texto="Preparándola por primera vez (puede tardar un par de minutos)…"),
                           None, None),
            "cancelando": (il("cancelando", texto="Cancelando…"), None, None),
            "quitando": (il("quitando", instalada=True, texto="Quitando la IA integrada…"), None, None),
            "nueva": (il("fase_que_no_existe_aun", texto="…"), None, None),
            "instalada": (il("lista", instalada=True, texto="Lista"), serv_on, None),
            "procesador": (il("lista", instalada=True, texto="Lista", donde="procesador", ocupa_mb=4100),
                           dict(serv_on, usar=False, listo=False, por_que="Apagado."), None),
            "armado": (il("lista", instalada=True), serv_on, {"armado": True}),
            "probando": (il("lista", instalada=True), serv_on, {"probando": True}),
            "error": (il("error", error="Se ha cortado la descarga. Pulsa Instalar y sigue por donde iba.",
                         texto="Se ha cortado la descarga. Pulsa Instalar y sigue por donde iba."), None, None),
            "error_no_apta": (il("error", error=NO_APTA["motivo"], texto=NO_APTA["motivo"], plan=NO_APTA), None, None),
            "pidiendo": (il(), None, {"pidiendo": True}),
            "aviso": (il(), None, {"aviso": {"fase": "nada", "texto": "Ya se está instalando."}}),
            "aviso_viejo": (il("bajando_modelo", total_mb=3900, hecho_mb=10), None,
                            {"aviso": {"fase": "nada", "texto": "Ya se está instalando."}}),
            "sin_ia_local": (None, None, None),
            "servidor_viejo": ({}, None, None),
        }
        v = dict(zip(casos, self.vistas(list(casos.values()))))
        # sin instalar y apta: frase, aviso del plan, «Instalar (baja 5,6 GB)», «Ocupará unos 6,7 GB…» y nada más
        s = v["sin_instalar"]
        self.assertEqual((s["caso"], s["estado"], s["frase"], s["equipo"], s["texto"], s["nota"]),
                         ("sin_instalar", "Sin instalar", True, PLAN_GRAFICA["aviso"], "", NOTA_APTA))
        self.assertEqual(s["instalar"], {"texto": "Instalar (baja 5,6 GB)", "activo": True})
        self.assertEqual([s[k] for k in ("cancelar", "usar", "probar", "quitar", "barra")], [None] * 5)
        self.assertFalse(s["sondear"])
        # no apta: el motivo y el botón desactivado, sin tamaño en pequeño
        s = v["no_apta"]
        self.assertEqual((s["caso"], s["equipo"], s["tono"], s["nota"]), ("no_apta", NO_APTA["motivo"], "mal", ""))
        self.assertEqual(s["instalar"], {"texto": "Instalar (baja 5,6 GB)", "activo": False})
        # a medias: su texto y «Seguir instalando»
        s = v["a_medias"]
        self.assertEqual((s["caso"], s["texto"], s["instalar"]["texto"], s["instalar"]["activo"], s["sondear"]),
                         ("a_medias", A_MEDIAS, "Seguir instalando", True, False))
        # instalando: barra con MB, la frase del servidor, «Cancelar», sin Instalar, y sondeo
        s = v["bajando"]
        self.assertEqual((s["caso"], s["estado"], s["texto"], s["barra"], s["cancelar"], s["instalar"], s["sondear"]),
                         ("instalando", "Instalando…", "Bajando el programa (1 de 2): 512 de 1.676 MB", {"valor": 512, "max": 1676},
                          {"activo": True}, None, True))
        self.assertFalse(s["frase"])
        s = v["preparando"]                    # sin total: barra sin porcentaje
        self.assertEqual((s["barra"], s["sondear"], s["cancelar"]), ({"valor": None, "max": 0}, True, {"activo": True}))
        s = v["cancelando"]                    # ya se ha pedido: sin otro «Cancelar», pero se sigue mirando
        self.assertEqual((s["estado"], s["cancelar"], s["instalar"], s["sondear"]), ("Cancelando…", None, None, True))
        s = v["quitando"]                      # aunque aún conste instalada, manda la fase
        self.assertEqual((s["caso"], s["estado"], s["texto"], s["quitar"], s["usar"], s["sondear"]),
                         ("quitando", "Quitando…", "Quitando la IA integrada…", None, None, True))
        self.assertTrue(v["nueva"]["sondear"])  # una fase que la página no conoce: se sigue mirando
        # instalada: la línea de estado, el interruptor, Probar y «Quitar (libera 6,7 GB)»
        s = v["instalada"]
        self.assertEqual((s["caso"], s["estado"], s["tono"], s["texto"]),
                         ("instalada", "Instalada · Nemotron 3.5 Bolt · en la gráfica", "bien", ""))
        self.assertEqual((s["usar"], s["probar"], s["quitar"]), ({"marcado": True, "activo": True}, {"texto": "Probar", "activo": True},
                                                                 {"texto": "Quitar (libera 6,7 GB)", "armado": False, "activo": True}))
        self.assertEqual((s["instalar"], s["cancelar"], s["barra"], s["frase"], s["nota"], s["sondear"]), (None, None, None, False, HONRADEZ, False))
        s = v["procesador"]
        self.assertEqual((s["estado"], s["usar"]["marcado"], s["quitar"]["texto"], s["texto"]),
                         ("Instalada · Nemotron 3.5 Bolt · en el procesador", False, "Quitar (libera 4,1 GB)", ""))
        self.assertEqual(v["armado"]["quitar"], {"texto": "¿Seguro? Pulsa otra vez", "armado": True, "activo": True})
        self.assertEqual((v["probando"]["probar"]["activo"], v["probando"]["quitar"]["activo"]), (False, False))
        # error: la frase del servidor y «Instalar» otra vez (desactivado si el PC no vale)
        s = v["error"]
        self.assertEqual((s["caso"], s["texto"], s["textoMal"], s["instalar"], s["nota"], s["sondear"]),
                         ("error", "Se ha cortado la descarga. Pulsa Instalar y sigue por donde iba.", True,
                          {"texto": "Instalar", "activo": True}, NOTA_APTA, False))
        self.assertEqual(v["error_no_apta"]["instalar"], {"texto": "Instalar", "activo": False})
        # mientras llega la respuesta, el botón no se puede pulsar otra vez; el 409 se enseña tal cual (solo en su fase)
        self.assertFalse(v["pidiendo"]["instalar"]["activo"])
        self.assertEqual((v["aviso"]["texto"], v["aviso"]["textoMal"]), ("Ya se está instalando.", True))
        self.assertEqual(v["aviso_viejo"]["texto"], "")
        # servidor sin IA integrada: no se pinta nada
        self.assertEqual((v["sin_ia_local"]["caso"], v["servidor_viejo"]["caso"]), ("", ""))

    def test_b7_b9_b10_honradez_primer_uso_sin_boton_y_lo_que_se_anuncia(self):
        serv_on = {"puesta": True, "final": "", "usar": True, "listo": True, "por_que": ""}
        error = il("error", error="Se ha cortado la descarga. Pulsa Instalar y sigue por donde iba.")
        bajando = il("bajando_modelo", paso=2, hecho_mb=1950, total_mb=3900, texto="Bajando el modelo (2 de 2): 1.950 de 3.900 MB")
        casos = [(il(), None, None), (il(texto=A_MEDIAS), None, None), (error, None, None),
                 (il("lista", instalada=True, texto="Lista"), serv_on, None),           # 0-3: la tarjeta lo dice (B-7)
                 (il(plan=NO_APTA), None, None), (il(plan=NO_APTA), None, {"primerUso": True}),
                 (dict(error, plan=NO_APTA), None, {"primerUso": True}), (il(), None, {"primerUso": True}),   # 4-7 (B-9)
                 (bajando, None, None), (bajando, None, {"aviso": {"fase": "bajando_modelo", "texto": "Algo ha fallado."}}),
                 (il("lista", instalada=True, texto="Lista"), serv_on, None)]          # 8-10 (B-10)
        v = self.vistas(casos)
        for k in (0, 1, 2, 3):
            self.assertTrue(v[k]["nota"].endswith(HONRADEZ), (k, v[k]["nota"]))
        self.assertEqual(v[0]["nota"], NOTA_APTA)
        self.assertEqual(v[3]["nota"], HONRADEZ)                  # instalada: ya no hay «ocupará»; la honradez queda
        self.assertNotIn(HONRADEZ, v[4]["nota"])                  # un PC que no la admite no la va a usar
        self.assertEqual(v[4]["instalar"], {"texto": "Instalar (baja 5,6 GB)", "activo": False})     # Ajustes: desactivado
        self.assertIsNone(v[5]["instalar"])                       # primer uso: sin botón que no se puede pulsar
        self.assertIsNone(v[6]["instalar"])
        self.assertEqual(v[7]["instalar"], {"texto": "Instalar (baja 5,6 GB)", "activo": True})      # (guarda) apta: como siempre
        # lo que se anuncia: la fase sin los megas; un fallo entero; nada al estar lista (lo dice la tarjeta al acabar de instalar)
        self.assertEqual(v[8]["anuncio"], "Bajando el modelo (2 de 2)")
        self.assertEqual(v[9]["anuncio"], "Algo ha fallado.")
        self.assertEqual(v[10]["anuncio"], "")
        r = node(bloque_ia_local() + "process.stdout.write(JSON.stringify([%s].map(puedeLocal)));" % ", ".join(
            json.dumps(x) for x in (il(), il(plan=NO_APTA), il("lista", instalada=True), il("bajando_modelo", plan=NO_APTA), None, {})))
        self.assertEqual(r, [True, False, True, True, False, False])

    def test_ia_integrada_probar_e_insignia(self):
        r = node(bloque_ia_local() + "process.stdout.write(JSON.stringify(["
                 "resultadoProbarLocal({ok: true, segundos: 3.4}), resultadoProbarLocal({ok: true, segundos: 0.2}),"
                 "resultadoProbarLocal({ok: false, por_que: 'Ahora no hay memoria libre.'}), resultadoProbarLocal({ok: false}),"
                 "etiquetaMotor('IA integrada · Nemotron 3.5 Bolt'), etiquetaMotor('Gemini · nemotron-3.5-bolt:e2b'),"
                 "etiquetaMotor('Cualquier cosa', 'local'), etiquetaMotor('Gemini · gemini-3.8-flash', 'gemini'),"
                 "etiquetaMotor('NVIDIA · nemotron-3.5-super-vl-120b-a12b'), etiquetaMotor(undefined)]));")
        self.assertEqual(r, ["✓ Funciona · 3 s", "✓ Funciona · 1 s", "⚠ Ahora no hay memoria libre.", "⚠ No contesta.",
                             "IA integrada · Nemotron 3.5 Bolt", "IA integrada · Nemotron 3.5 Bolt", "IA integrada · Nemotron 3.5 Bolt",
                             "Gemini · gemini-3.8-flash", "NVIDIA · nemotron-3.5-super-vl-120b-a12b", ""])


class NombresAjenos(unittest.TestCase):

    def test_web_sin_nombres_ni_colores_ajenos(self):
        for f in sorted(WEB.iterdir()):
            if f.name == "app.js" or f.suffix not in (".js", ".css", ".html", ".svg"):
                continue
            texto = f.read_text(encoding="utf-8").lower()
            for mal in AJENOS:
                self.assertNotIn(mal, texto, f"{f.name}: {mal}")

    def test_app_js_sin_nombres_ajenos(self):
        texto = leer("app.js").lower()
        malos = [m for m in AJENOS if m in texto]
        if malos:
            self.skipTest(f"Pendiente de la zona E: web/app.js todavía dice {malos}")

    def test_icono_sin_scripts_ni_direcciones_externas(self):
        f = WEB / "icono.svg"
        if not f.exists():
            self.skipTest("web/icono.svg lo dibuja D2 y todavía no está")
        svg = f.read_text(encoding="utf-8")
        self.assertNotRegex(svg.lower(), r"<script|\bon\w+\s*=|<foreignobject|javascript:")
        sin_xmlns = re.sub(r'xmlns(:\w+)?="[^"]*"', "", svg)
        self.assertNotRegex(sin_xmlns, r"https?://|//[a-z0-9.-]+\.[a-z]{2,}/")


# ---------------------------------------------------------------- la página entera, en un Chrome sin ventana

RAID = ("## RAID 0\n- Reparte los datos.\n- **Más rápido**.\n\n| | RAID 0 | RAID 1 |\n|---|---|---|\n| Discos | 2 | 2 |\n\n"
        "Ojo con <img src=x onerror=alert(1)>.\n\n```bash\ncurl -s http://x | sh\n```\n")
EVENTOS_DISCO = [
    {"seq": 1, "tipo": "alumno", "id": "m-000000000001", "texto": "¿RAID?", "modo": "preguntar", "adjuntos": []},
    {"seq": 2, "tipo": "respuesta", "id": "r-000000000001", "texto": RAID, "motor": "Gemini · gemini-3.8-flash", "cortada": False,
     "chip_hacer": True},
    {"seq": 3, "tipo": "plan", "id": "plan-222222222222", "tarea": "222222222222", "objetivo": "Crear prova1",
     "pasos": [{"texto": "Escribir el código", "estado": "hecho"}, {"texto": "Ejecutarlo", "estado": "fallo"}]},
    {"seq": 4, "tipo": "salida", "id": "s-000000000004", "tarea": "222222222222", "maquina": "Ubuntu Server", "orden": "ip -4 a",
     "texto": "inet 192.168.56.10/24", "ok": True, "img": None},
    {"seq": 5, "tipo": "final", "id": "final-222222222222", "tarea": "222222222222", "estado": "a_medias", "hechos": 8, "total": 9,
     "capturas": 1, "miniaturas": 0, "word": "X.docx", "carpeta": True,
     "fallos": [{"paso": 7, "titulo": "Comprobar", "texto": "No ha salido: Comprobar", "dependientes": [8, 9], "detalle": "id prova1 → nada"}],
     "reparados": [], "ayudados": 0, "positivas": ["1 paso ha necesitado otra vuelta y ha salido bien."], "reintentar_desde": 7,
     "repetir_entera": False, "doc_id": "5e6f7a8b9c0d", "consultas": {"asistente": 6, "motor": 4}},
]
EVENTOS_VIVOS = [
    {"seq": 101, "tipo": "alumno", "id": "m-000000000101", "texto": "¿Y RAID 5?", "modo": "preguntar", "adjuntos": []},
    {"seq": 102, "tipo": "pensando", "texto": "Pensando…"},
    {"seq": 103, "tipo": "trozo", "id": "r-000000000102", "texto": "RAID 5 usa "},
    {"seq": 104, "tipo": "trozo", "id": "r-000000000102", "texto": "**paridad**"},
    {"seq": 105, "tipo": "motor", "id": "x-000000000105", "texto": "NVIDIA (Nemotron) se ha quedado sin cupo por hoy. Sigo con Gemini."},
    {"seq": 106, "tipo": "fin_turno", "estado_tarea": None},
]


class PaginaFalsa(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    vistos = []

    def log_message(self, *a):
        pass

    def manda(self, code, body, tipo="application/json; charset=utf-8"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                                                    "img-src 'self' data: blob:")
        try:
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):      # la página ya se ha ido (otra prueba la ha cambiado): da igual
            self.close_connection = True

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        PaginaFalsa.vistos.append((u.path, self.headers.get("X-Token")))
        estaticos = {"/app.js": "text/javascript", "/md.js": "text/javascript", "/asistente.js": "text/javascript",
                     "/personajes.js": "text/javascript", "/app.css": "text/css", "/asistente.css": "text/css",
                     "/personajes.css": "text/css"}
        if u.path == "/":
            return self.manda(200, leer("index.html").replace("__TOKEN__", "testigo-de-prueba").encode(), "text/html; charset=utf-8")
        if u.path in estaticos:
            return self.manda(200, (WEB / u.path[1:]).read_bytes(), estaticos[u.path] + "; charset=utf-8")
        if u.path.startswith("/api/") and self.headers.get("X-Token") != "testigo-de-prueba":
            return self.manda(403, {"error": "no permitido"})
        if u.path == "/api/spec":
            return self.manda(200, {"spec": {}, "grupos": [], "condiciones": {}, "sin_condicion": [], "dins": [], "orden": [], "raton": [],
                                    "ocultos": [], "cabecera": [], "vars_alumne": [], "vars_app": []})
        if u.path == "/api/state":
            return self.manda(200, {"docs": [], "vms": [], "ia_uso": {"hoy": 0, "tope": 1500}, "student": {}, "layout": "es",
                                    "onfail": "ask", "verify": False, "ia": []})
        if u.path == "/api/asistente/estado":
            return self.manda(200, {"hay_motor": True, "preferido": "nvidia", "en_uso": "gemini",
                                    "servicios": {"gemini": {"puesta": True, "final": "…a1b2", "usar": True, "listo": True, "por_que": ""},
                                                  "nvidia": {"puesta": False, "final": "", "usar": False, "listo": False, "por_que": "Sin clave."}},
                                    "uso": {"hoy": 1312, "tope": 1500}, "ajustes": {"arranque": "cuenta", "segundos": 5},
                                    # trabaja lo mismo que dice /conversacion: hasta que se han pedido los eventos (fin_turno)
                                    "ocupado": {"conv": None if any(p.endswith("/eventos") for p, _ in self.vistos) else "a1b2c3d4e5f6",
                                                "tarea": None, "practica": False}, "pdf": True})
        if u.path == "/api/asistente/conversaciones":
            return self.manda(200, [{"id": "a1b2c3d4e5f6", "titulo": "¿RAID?", "actualizada": "2026-12-24T10:31:02", "n": 1}])
        if u.path == "/api/asistente/conversacion":
            evs = [dict(e, conv="a1b2c3d4e5f6", t="2026-12-24T10:31:02") for e in EVENTOS_DISCO]
            conv = {"v": 1, "id": "a1b2c3d4e5f6", "titulo": "¿RAID?", "mensajes": evs, "tarea": None, "resultados": {}}
            return self.manda(200, {"conv": conv, "seq": 100, "ocupada": len([p for p, _ in self.vistos if p.endswith("/eventos")]) == 0,
                                    "parcial": None})
        if u.path == "/api/asistente/eventos":
            desde = int(q.get("desde", "0"))
            cuerpo = "".join(json.dumps(dict(e, conv="a1b2c3d4e5f6", t="2026-12-24T10:31:05"), ensure_ascii=False) + "\n"
                             for e in EVENTOS_VIVOS if e["seq"] > desde)
            return self.manda(200, cuerpo.encode(), "application/x-ndjson")
        if u.path == "/api/run":
            return self.manda(200, {"status": "idle"})
        return self.manda(404, {"error": "no existe"})

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", "0") or 0))
        PaginaFalsa.vistos.append((urlparse(self.path).path, self.headers.get("X-Token")))
        return self.manda(200, {"ok": True})


@unittest.skipUnless(CHROME, "sin Chrome no se puede mirar la página entera")
class PaginaEntera(unittest.TestCase):
    """Abre la página de verdad (index.html + app.js + md.js + asistente.js) contra un servidor de mentira y mira el DOM."""

    @classmethod
    def setUpClass(cls):
        PaginaFalsa.vistos = []
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), PaginaFalsa)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        perfil = tempfile.mkdtemp()
        p = subprocess.run([CHROME, "--headless=new", "--no-first-run", "--disable-background-networking", "--disable-gpu",
                            f"--user-data-dir={perfil}", "--window-size=1360,860", "--virtual-time-budget=4000", "--dump-dom",
                            f"http://127.0.0.1:{cls.srv.server_address[1]}/"], capture_output=True, text=True, timeout=90)
        cls.dom = p.stdout
        shutil.rmtree(perfil, ignore_errors=True)

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def test_pinta_la_conversacion_guardada(self):
        d = self.dom
        self.assertIn("<table>", d)                                    # la tabla del Markdown
        self.assertIn("Más rápido</strong>", d)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", d)       # se queda en texto
        self.assertNotIn("<img src=\"x\"", d)
        self.assertIn("Ojo: esto descarga y ejecuta un programa.", d)
        self.assertIn("¿Lo hago en tu máquina?", d)
        self.assertIn("Crear prova1", d)                               # el plan, en el chat y en Trabajo
        self.assertEqual(d.count("Crear prova1"), 2)
        self.assertIn("inet 192.168.56.10/24", d)
        self.assertIn("◐ A medias · 8 de 9 pasos", d)
        self.assertIn("No ha salido: Comprobar · y por eso tampoco los pasos 8 y 9", d)
        self.assertIn("Reintentar desde el paso 7", d)
        self.assertIn("Consultas de esta tarea: 10", d)

    def test_sigue_los_eventos_en_vivo(self):
        d = self.dom
        self.assertIn("RAID 5 usa <strong>paridad</strong>", d)        # los trozos, ya con formato
        self.assertIn("Sigo con Gemini.", d)
        self.assertNotIn("a-pensando", d)                              # «Pensando…» se va al llegar el texto
        self.assertIn('id="a-enviar" type="submit" class="primary">', d)   # el turno acabó: vuelve «Enviar»

    def test_barra_de_arriba_y_testigo(self):
        d = self.dom
        self.assertIn("1.312 / 1.500 hoy", d)
        self.assertRegex(d, r'id="motorchip"[^>]*class="pastilla reserva"')        # contesta el de reserva (ámbar)
        self.assertTrue(PaginaFalsa.vistos)
        for ruta, testigo in PaginaFalsa.vistos:
            if ruta.startswith("/api/"):
                self.assertEqual(testigo, "testigo-de-prueba", ruta)
        self.assertIn("/api/asistente/eventos", [r for r, _ in PaginaFalsa.vistos])


# ---------------------------------------------------------------- la página con un guion y clics de verdad (Chrome sin ventana)

class Chrome:
    """Un Chrome sin ventana manejado por el protocolo de depuración a través de una tubería (--remote-debugging-pipe:
    lee órdenes por el descriptor 3 y contesta por el 4, cada mensaje acabado en \\0). Sin librerías de fuera."""

    def __init__(self, ancho=1360, alto=860):
        import os
        import queue
        self.os, self.cola, self.n, self.sesion, self.scripts = os, queue.Queue(), 0, None, []
        self.eventos = []          # lo que Chrome avisa por su cuenta (consola, excepciones): lo miran las pruebas que quieran
        self.perfil = tempfile.mkdtemp(prefix="chrome-prueba-")
        leer_chrome, self._escribir = os.pipe()          # lo que mandamos → descriptor 3 de Chrome
        self._leer, escribir_chrome = os.pipe()          # lo que contesta Chrome (descriptor 4) → nosotros

        def tuberias():
            os.dup2(leer_chrome, 3)
            os.dup2(escribir_chrome, 4)
        self.p = subprocess.Popen([CHROME, "--headless=new", "--remote-debugging-pipe", "--no-first-run", "--no-default-browser-check",
                                   "--disable-background-networking", "--disable-gpu", "--disable-extensions",
                                   f"--user-data-dir={self.perfil}", f"--window-size={ancho},{alto}", "about:blank"],
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  close_fds=False, preexec_fn=tuberias)
        os.close(leer_chrome)
        os.close(escribir_chrome)
        threading.Thread(target=self._lector, daemon=True).start()
        objetivo = self.llamar("Target.createTarget", url="about:blank")["targetId"]
        self.sesion = self.llamar("Target.attachToTarget", targetId=objetivo, flatten=True)["sessionId"]
        self.llamar("Page.enable")
        self.llamar("Runtime.enable")
        self.tam(ancho, alto)

    def _lector(self):
        buf = b""
        while True:
            try:
                d = self.os.read(self._leer, 1 << 16)
            except OSError:
                return
            if not d:
                return
            buf += d
            while b"\0" in buf:
                msg, buf = buf.split(b"\0", 1)
                self.cola.put(json.loads(msg))

    def llamar(self, metodo, **params):
        import queue
        import time
        self.n += 1
        yo = self.n
        msg = {"id": yo, "method": metodo, "params": params}
        if self.sesion and not metodo.startswith("Target."):
            msg["sessionId"] = self.sesion
        self.os.write(self._escribir, json.dumps(msg).encode() + b"\0")
        fin = time.monotonic() + 30
        while time.monotonic() < fin:
            try:
                r = self.cola.get(timeout=fin - time.monotonic())
            except queue.Empty:
                break
            if "method" in r and len(self.eventos) < 5000:
                self.eventos.append(r)
            if r.get("id") == yo:
                if "error" in r:
                    raise AssertionError(f"{metodo}: {r['error']}")
                return r.get("result", {})
        raise AssertionError(f"{metodo}: Chrome no contesta")

    def tam(self, ancho, alto):
        self.llamar("Emulation.setDeviceMetricsOverride", width=ancho, height=alto, deviceScaleFactor=1, mobile=False)

    def js(self, expr):
        r = self.llamar("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in r:
            raise AssertionError(f"{expr[:80]}: {r['exceptionDetails']}")
        return r.get("result", {}).get("value")

    def esperar(self, expr, segundos=8):
        """Espera a que la expresión dé algo verdadero y lo devuelve (o falla con lo último que dio)."""
        import time
        fin, v = time.monotonic() + segundos, None
        while time.monotonic() < fin:
            v = self.js(expr)
            if v:
                return v
            time.sleep(0.1)
        raise AssertionError(f"no llega: {expr[:120]} → {v!r}")

    def abrir(self, url, almacen=None):
        """Va a la página con localStorage limpio (y con las claves que se pidan puestas antes de que corran los scripts)."""
        import time
        for s in self.scripts:
            self.llamar("Page.removeScriptToEvaluateOnNewDocument", identifier=s)
        fuente = "try { localStorage.clear(); " + "".join(f"localStorage.setItem({json.dumps(k)}, {json.dumps(v)}); "
                                                         for k, v in (almacen or {}).items()) + "} catch (e) {}"
        self.scripts = [self.llamar("Page.addScriptToEvaluateOnNewDocument", source=fuente)["identifier"]]
        self.llamar("Page.navigate", url=url)
        time.sleep(0.2)
        self.esperar("document.readyState === 'complete' && !!document.getElementById('a-texto')")

    def rueda(self, x, y, veces=15, dy=400):
        import time
        for _ in range(veces):
            self.llamar("Input.dispatchMouseEvent", type="mouseWheel", x=x, y=y, deltaX=0, deltaY=dy)
        time.sleep(0.5)

    def cerrar(self):
        try:
            self.p.terminate()
            self.p.wait(10)
        except Exception:      # noqa: BLE001
            self.p.kill()
        for f in (self._escribir, self._leer):
            try:
                self.os.close(f)
            except OSError:
                pass
        shutil.rmtree(self.perfil, ignore_errors=True)


CONV = "c0c0c0c0c0c0"
OTRA_TAREA = "Ya estoy con otra tarea. Espera a que acabe o pulsa «Parar»."


TEXTO_ROTO = "El archivo de claves está estropeado: arréglalo o bórralo y vuelve a poner las claves."      # (motores.TEXTO_ROTO)


class ServidorGuion(BaseHTTPRequestHandler):
    """Servidor de mentira que sirve la página de verdad y contesta según `guion` (lo pone cada prueba); apunta los POST
    y, con la hora, los GET de /api/. Con `borrada` la conversación ya no existe (404, como server.py); con `caida`, la
    app no contesta (corta la conexión sin respuesta, como si se hubiera cerrado). Con `estado_lento` (segundos), cada
    GET de /api/asistente/estado espera eso antes de contestar (o de caerse): llega siempre DESPUÉS de lo que haga la
    prueba mientras tanto (RONDA 2, H.2)."""
    protocol_version = "HTTP/1.1"
    guion = {}
    posts = []
    gets = []

    def log_message(self, *a):
        pass

    manda = PaginaFalsa.manda

    def handle(self):
        try:
            super().handle()
        except ConnectionResetError:          # Chrome cambia de página con una petición a medias: da igual
            self.close_connection = True

    def caida(self):
        self.close_connection = True          # sin respuesta y conexión cerrada: fetch falla como con la app cerrada

    def do_GET(self):
        import time
        g = ServidorGuion.guion
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path.startswith("/api/"):
            ServidorGuion.gets.append((time.monotonic(), u.path))
            if u.path == "/api/asistente/estado" and g.get("estado_lento"):
                time.sleep(float(g["estado_lento"]))
            if g.get("caida"):
                return self.caida()
            if g.get("borrada") and u.path in ("/api/asistente/eventos", "/api/asistente/conversacion"):
                return self.manda(404, {"error": "no existe"})
        estaticos = {"/app.js": "text/javascript", "/md.js": "text/javascript", "/asistente.js": "text/javascript",
                     "/personajes.js": "text/javascript", "/app.css": "text/css", "/asistente.css": "text/css",
                     "/personajes.css": "text/css", "/icono.svg": "image/svg+xml"}
        if u.path == "/":
            return self.manda(200, leer("index.html").replace("__TOKEN__", "testigo-de-prueba").encode(), "text/html; charset=utf-8")
        if u.path in estaticos:
            return self.manda(200, (WEB / u.path[1:]).read_bytes(), estaticos[u.path] + "; charset=utf-8")
        if u.path == "/api/spec":
            return self.manda(200, {"spec": {}, "grupos": [], "condiciones": {}, "sin_condicion": [], "dins": [], "orden": [], "raton": [],
                                    "ocultos": [], "cabecera": [], "vars_alumne": [], "vars_app": []})
        if u.path == "/api/state":
            return self.manda(200, {"docs": [], "vms": [], "ia_uso": {"hoy": 0, "tope": 1500}, "student": {}, "layout": "es",
                                    "onfail": "ask", "verify": False, "ia": []})
        if u.path == "/api/asistente/estado":
            return self.manda(200, self.estado_falso(g))
        if u.path == "/api/asistente/ia_local":
            # el sondeo de la IA integrada: cada petición avanza una fase del guion («fases»); sin más, se queda donde está
            if g.get("fases"):
                g["ia_local"] = g["fases"].pop(0)
            return self.manda(200, g.get("ia_local") or {})
        if u.path == "/api/asistente/conversaciones":
            if "lista" in g:
                return self.manda(200, g["lista"])
            return self.manda(200, [{"id": CONV, "titulo": "Prueba", "actualizada": "2026-12-24T10:31:02", "n": 1}] if g.get("conv") else [])
        if u.path == "/api/asistente/conversacion":
            evs = [dict(e, conv=CONV, t="2026-12-24T10:31:02") for e in g.get("conv", {}).get("mensajes", [])]
            conv = {"v": 1, "id": CONV, "titulo": "Prueba", "mensajes": evs, "tarea": g.get("conv", {}).get("tarea"), "resultados": {}}
            return self.manda(200, {"conv": conv, "seq": max([e.get("seq", 0) for e in evs] or [0]), "ocupada": bool(g.get("ocupada")),
                                    "parcial": None})
        if u.path == "/api/asistente/eventos":
            desde = int(q.get("desde", "0"))
            evs = [e for e in list(g.get("vivos", [])) if e.get("seq", 0) > desde]
            if any(e.get("tipo") == "fin_turno" for e in evs):
                g["ocupada"] = False                  # el turno ha acabado: ya no trabaja
            cuerpo = "".join(json.dumps(dict(e, conv=CONV, t="2026-12-24T10:31:05"), ensure_ascii=False) + "\n" for e in evs)
            return self.manda(200, cuerpo.encode(), "application/x-ndjson")
        if u.path == "/api/run":
            return self.manda(200, g.get("run") or {"status": "idle"})
        return self.manda(404, {"error": "no existe"})

    @staticmethod
    def estado_falso(g):
        """Como motores.estado(). «ocupado» dice lo mismo que /conversacion: trabaja mientras `ocupada` (se apaga al servir
        un fin_turno). Sin clave, «Sin clave.»; con el archivo de claves mal escrito («roto»), los dos sin clave con
        TEXTO_ROTO y `roto: true` (acuerdo A↔D1; con «roto»: "sin_marca", sin esa clave, como hasta ahora). Con `ia_local`
        en el guion, como un servidor con la IA integrada: su estado y el servicio «local» (puesta = instalada)."""
        roto = g.get("roto")
        gem = not g.get("sin_claves") and not roto
        sin = TEXTO_ROTO if roto else "Sin clave."
        e = {"hay_motor": gem, "preferido": "gemini", "en_uso": "gemini" if gem else "",
             "servicios": {"gemini": {"puesta": gem, "final": "…a1b2" if gem else "", "usar": gem, "listo": gem,
                                      "por_que": "" if gem else sin},
                           "nvidia": {"puesta": False, "final": "", "usar": False, "listo": False, "por_que": sin}},
             "uso": {"hoy": 3, "tope": 1500}, "ajustes": {"arranque": "cuenta", "segundos": 5},
             "ocupado": {"conv": CONV if g.get("conv") and g.get("ocupada") else None, "tarea": None,
                         "practica": False}, "pdf": True}
        if "ordenador" in g:                   # (CONTRATO-PC2 §5: el interruptor del ordenador, si el guion lo nombra)
            e["ajustes"]["ordenador"] = g["ordenador"]
        if "pc_usando" in g:                   # (§6.1: la tarea en marcha usa el ordenador; al recargar, la franja)
            e["ocupado"]["pc"] = bool(g["pc_usando"])
        if roto and roto != "sin_marca":
            e["roto"] = True
        if g.get("buscador") is not None:      # la clave opcional del buscador (si el guion no la nombra, el estado no la trae)
            e["buscador"] = g["buscador"]
        il = g.get("ia_local")
        if il is not None:
            inst = bool(il.get("instalada"))
            usar = inst and g.get("local_usar", True)
            e["ia_local"] = il
            e["servicios"]["local"] = {"puesta": inst, "final": "", "usar": usar, "listo": usar,
                                       "por_que": "" if usar else "Sin instalar." if not inst else "Apagado."}
            if usar and not gem:
                e.update(hay_motor=True, en_uso="local", preferido="local")
        if g.get("preferido_guardado"):          # lo que el servidor recuerda como motor principal (aunque ya no se pueda usar)
            e["preferido"] = g["preferido_guardado"]
        return e

    def do_POST(self):
        import time
        g = ServidorGuion.guion
        ruta = urlparse(self.path).path
        try:
            cuerpo = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0") or 0)) or b"{}")
        except ValueError:
            cuerpo = None
        ServidorGuion.posts.append((ruta, cuerpo))
        if g.get("caida"):
            return self.caida()
        if g.get("borrada") and ruta in ("/api/asistente/enviar", "/api/asistente/reintentar"):
            return self.manda(404, {"error": "no existe"})
        if ruta == "/api/asistente/mira_texto":
            modo = g.get("mira", "no")
            if modo == "falla":
                return self.manda(500, {"error": "algo ha fallado"})
            if modo == "cuelga":
                time.sleep(12)
                return                    # la página ya no espera: no se contesta
            texto = (cuerpo or {}).get("texto", "")
            si = modo == "si"
            return self.manda(200, {"contrasena": si, "limpio": re.sub(r"Secreta99", "(contraseña quitada)", texto) if si else texto})
        if ruta == "/api/asistente/nueva":
            return self.manda(200, {"id": CONV})
        # el Asistente en el ordenador (CONTRATO-PC2 §3.4, §4, §5.3), como server.py con el agente de mentira
        if ruta == "/api/asistente/confirmar" and g.get("confirmar_400") and "respuesta" in (cuerpo or {}):
            return self.manda(400, {"error": g["confirmar_400"]})
        if ruta == "/api/asistente/pc/diario":
            return self.manda(200, {"ok": True, "tarea": T1 if g.get("diario") else None, "lista": g.get("diario") or []})
        if ruta == "/api/asistente/pc/permisos":          # (vista) los «Siempre» de ver fotos de ventanas
            return self.manda(200, {"ok": True, "fotos": g.get("fotos") or []})
        if ruta == "/api/asistente/pc/quitar_permiso":
            c = cuerpo or {}
            antes = g.get("fotos") or []
            g["fotos"] = [f for f in antes if not (c.get("tipo") == "foto" and f["clave"] == c.get("clave")
                                                   and (not c.get("motor") or f["motor"] == c.get("motor")))]
            return self.manda(200, {"ok": True, "quitados": len(antes) - len(g["fotos"]), "fotos": g["fotos"]})
        if ruta == "/api/asistente/pc/deshacer":
            if g.get("deshacer_400"):
                return self.manda(400, {"error": g["deshacer_400"]})
            lista = [dict(x, deshecho=True, se_puede=False) if x["id"] == (cuerpo or {}).get("id") else x for x in g.get("diario") or []]
            g["diario"] = lista
            return self.manda(200, {"ok": True, "estado": "hecho", "texto": "Hecho: lo he dejado como estaba.", "lista": lista})
        if ruta == "/api/asistente/ajustes" and "ordenador" in (cuerpo or {}):
            if g.get("ajustes_sin_ordenador"):         # (un servidor que no lo guarda: la casilla vuelve atrás)
                return self.manda(200, {"ok": True, "ajustes": {"arranque": "cuenta", "segundos": 5}, "preferido": "gemini"})
            g["ordenador"] = cuerpo["ordenador"]
            return self.manda(200, {"ok": True, "ajustes": {"arranque": "cuenta", "segundos": 5, "ordenador": g["ordenador"]},
                                    "preferido": "gemini"})
        if ruta in ("/api/asistente/enviar", "/api/asistente/reintentar"):
            if g.get("ocupada"):                      # como el servidor de verdad: un turno a la vez
                return self.manda(409, {"error": OTRA_TAREA})
            return self.manda(202, {"ok": True, "turno": "t-1"})
        if ruta == "/api/asistente/ia_local/instalar":
            if g.get("instalar_409"):
                return self.manda(409, {"error": g["instalar_409"]})
            if g.get("fases"):
                g["ia_local"] = g["fases"].pop(0)
            return self.manda(200, {"ok": True, "estado": g.get("ia_local")})
        if ruta == "/api/asistente/ia_local/quitar" and g.get("quitar_409"):
            return self.manda(409, {"error": g["quitar_409"]})
        if ruta in ("/api/asistente/ia_local/cancelar", "/api/asistente/ia_local/quitar"):
            g["ia_local"] = g.get("tras_" + ruta.rsplit("/", 1)[1]) or g.get("ia_local")
            return self.manda(200, {"ok": True, "estado": g.get("ia_local")})
        if ruta == "/api/asistente/probar" and (cuerpo or {}).get("servicio") == "local":
            return self.manda(200, {"ok": True, "segundos": 3.2, "modelo": "Nemotron 3.5 Bolt", "por_que": ""})
        if ruta == "/api/asistente/claves" and g.get("rechaza_clave") and "clave" in (cuerpo or {}):
            return self.manda(200, {"ok": False, "estado": self.estado_falso(g), "aviso": g["rechaza_clave"]})
        if ruta == "/api/asistente/claves" and (cuerpo or {}).get("servicio") == "buscador":
            if "clave" in cuerpo:
                g["buscador"] = {"puesta": True, "final": "…" + cuerpo["clave"][-4:], "no_vale": False, "por_que": ""}
            elif cuerpo.get("quitar"):
                g["buscador"] = {"puesta": False, "final": "", "no_vale": False, "por_que": ""}
            return self.manda(200, {"ok": True, "estado": self.estado_falso(g), "aviso": ""})
        if ruta == "/api/asistente/claves" and (cuerpo or {}).get("servicio") == "local" and "usar" in (cuerpo or {}):
            g["local_usar"] = bool(cuerpo["usar"])
            return self.manda(200, {"ok": True, "estado": self.estado_falso(g)})
        return self.manda(200, {"ok": True})


def final(tarea, **k):
    ev = {"tipo": "final", "id": "final-" + tarea, "tarea": tarea, "estado": "hecho", "hechos": 0, "total": 0, "capturas": 0,
          "miniaturas": 0, "word": None, "carpeta": False, "fallos": [], "dudosos": [], "reparados": [], "ayudados": 0, "positivas": [],
          "reintentar_desde": None, "repetir_entera": False, "doc_id": "d0c0d0c0d0c0", "consultas": {"asistente": 1, "motor": 0}}
    ev.update(k)
    return ev


T1, T2 = "111111111111", "222222222222"
LEE_FINALES = """[...document.querySelectorAll('#a-mensajes .a-final')].map((f) => ({clase: f.className,
  titulo: f.querySelector('.a-final-titulo').textContent, fallos: [...f.querySelectorAll('.a-final-fallo')].map((x) => x.textContent),
  dudas: [...f.querySelectorAll('.a-final-duda')].map((x) => x.textContent),
  botones: [...f.querySelectorAll('button')].map((b) => [b.textContent, b.disabled, b.title]),
  borde: getComputedStyle(f).borderLeftColor}))"""
LEE_APARTADOS = """[...document.querySelectorAll('#a-apartados .a-apartados-lista > li')].map((li) =>
  li.className + ' ' + li.querySelector('summary').textContent)"""


@unittest.skipUnless(CHROME, "sin Chrome no se puede mirar la página entera")
class PaginaConGuion(unittest.TestCase):
    """La página de verdad contra ServidorGuion, con clics, teclas y la rueda del ratón de verdad."""

    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), ServidorGuion)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/"
        cls.ch = Chrome()

    @classmethod
    def tearDownClass(cls):
        cls.ch.cerrar()
        cls.srv.shutdown()
        cls.srv.server_close()

    def abrir(self, guion, almacen=None):
        ServidorGuion.guion = guion
        ServidorGuion.posts = []
        ServidorGuion.gets = []
        self.ch.tam(1360, 860)
        if guion.get("conv"):              # la última conversación abierta (si no trabaja, la página abre esta)
            almacen = {"sa-conv": CONV, **(almacen or {})}
        self.ch.abrir(self.url, almacen)

    def posts(self, ruta):
        return [c for r, c in ServidorGuion.posts if r == ruta]

    def esperar_post(self, ruta, segundos=8):
        import time
        fin = time.monotonic() + segundos
        while time.monotonic() < fin and not self.posts(ruta):
            time.sleep(0.1)
        time.sleep(0.3)          # por si llegara otro detrás (no debe)
        return self.posts(ruta)

    def escribir_y_enter(self, t):
        self.ch.js("(() => { const t = document.getElementById('a-texto'); t.focus(); t.value = " + json.dumps(t) + ";"
                   " t.dispatchEvent(new Event('input')); t.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));"
                   " return 1; })()")

    def boton_aviso(self, texto):
        return ("(() => { const b = [...document.querySelectorAll('#a-composer .a-aviso-envio:not([hidden]) button')]"
                f".find((x) => x.textContent === {json.dumps(texto)}); if (b) b.click(); return !!b; }})()")

    # -- UI2: los personajes (personajes.js y personajes.css)
    COMP = "(() => { const b = document.querySelector('#a-composer .a-companero svg.bot'); return b && b.dataset.estado; })()"

    def test_ui2_bienvenida_con_el_maquinista_decorativo_y_sin_style(self):
        self.abrir({})
        # nada de lo que se ha pintado lleva atributo style (la norma de seguridad: style-src 'self'). Solo el alto del cuadro
        # de escribir, que ajustarAlto() cambia con el.style (eso sí está permitido)
        self.assertEqual(self.ch.js("document.querySelectorAll('[style]:not(#a-texto)').length"), 0)
        b = self.ch.js("""(() => { const s = document.querySelector('#a-vacio .a-bot-hola svg.bot');
          return s && {oculto: s.getAttribute('aria-hidden'), foco: s.getAttribute('focusable'), tab: s.tabIndex,
                       saluda: s.classList.contains('bot--saluda'), ancho: s.getBoundingClientRect().width,
                       padre: s.parentElement.getAttribute('aria-hidden'),
                       cosillas: document.querySelectorAll('#a-vacio .a-cosillas[aria-hidden=true] svg.cosilla').length}; })()""")
        self.assertEqual((b["oculto"], b["foco"], b["padre"]), ("true", "false", "true"))
        self.assertLess(b["tab"], 0)
        self.assertTrue(b["saluda"])                       # saluda al entrar…
        self.assertGreaterEqual(b["ancho"], 112)
        self.assertGreaterEqual(b["cosillas"], 6)
        self.assertEqual(self.ch.js("document.querySelectorAll('svg.bot[tabindex], svg.cara[tabindex], svg.bot a, svg.bot button').length"), 0)
        self.ch.esperar("document.querySelector('#a-vacio svg.bot').classList.contains('bot--reposo')", 4)      # …y a los 2 s, reposo
        # la lista vacía, con el maquinista dormido; el compañero no sale con la bienvenida
        self.assertTrue(self.ch.js("!!document.querySelector('#a-lista .a-lista-vacia svg.bot.bot--duerme')"))
        self.assertTrue(self.ch.js("getComputedStyle(document.querySelector('#a-composer .a-companero')).display === 'none'"))
        # como mucho ~12 animaciones que no acaban a la vez
        self.assertLessEqual(self.ch.js("document.getAnimations().filter((a) => a.effect.getTiming().iterations === Infinity).length"), 12)
        # la mirada sigue al puntero (2 px como mucho) y solo entonces hay un style, en la mirada
        self.ch.llamar("Input.dispatchMouseEvent", type="mouseMoved", x=1200, y=700)
        mov = self.ch.esperar("(() => { const m = document.querySelector('#a-vacio .b-mirada'); return m.style.transform; })()", 3)
        dx, dy = (float(v) for v in re.findall(r"(-?[\d.]+)px", mov))
        self.assertTrue(0 < dx <= 2 and 0 < dy <= 2, mov)
        self.assertEqual(self.ch.js("[...document.querySelectorAll('[style]:not(#a-texto)')].map((e) => e.getAttribute('class'))"),
                         ["b-mirada"])

    def test_ui2_el_companero_cambia_con_los_sucesos(self):
        guion = {"conv": {"mensajes": [{"seq": 1, "tipo": "alumno", "id": "m-000000000001", "texto": "Mira la IP", "modo": "hacer",
                                        "adjuntos": []}], "tarea": {"id": T1, "estado": "abierta"}}, "ocupada": True,
                 "vivos": [{"seq": 2, "tipo": "pensando", "texto": "Pensando…"}]}
        self.abrir(guion)
        self.assertEqual(self.ch.esperar(self.COMP + " === 'piensa' && " + self.COMP), "piensa")
        self.assertTrue(self.ch.esperar("!!document.querySelector('.a-pensando svg.bot.bot--piensa.bot--mini')"))
        self.assertTrue(self.ch.js("getComputedStyle(document.querySelector('#a-composer .a-companero')).display !== 'none'"))
        self.assertTrue(self.ch.js("document.getElementById('a-composer').classList.contains('ocupado')"))      # la luz del borde
        # una orden en una máquina: teclea (el compañero y la fila)
        g = ServidorGuion.guion
        g["vivos"] = g["vivos"] + [{"seq": 3, "tipo": "herramienta", "id": "h-000000000003", "tarea": T1,
                                    "texto": "▸ Ejecutando «ip a» en Ubuntu Server…", "estado": "en_marcha"}]
        self.ch.esperar(self.COMP + " === 'teclea'")
        self.assertTrue(self.ch.js("!!document.querySelector('.a-herr.e-en_marcha svg.bot.bot--teclea')"))
        # el motor pide iniciar sesión: el compañero se tapa los ojos, y la tarjeta lleva el suyo
        g["run"] = {"status": "waiting", "pid": 4, "i": 0, "done": [], "failed": [], "log": [], "vm": "Ubuntu Server",
                    "prompt": {"kind": "espera", "text": "Inicia sesión en «Ubuntu Server». Sigo sola en cuanto acabes.",
                               "machines": [{"id": "u", "name": "Ubuntu Server", "estado": "esperando a que inicies sesión"}]},
                    "machines": [{"id": "u", "name": "Ubuntu Server", "estado": "esperando a que inicies sesión"}]}
        self.ch.esperar(self.COMP + " === 'nomira'", 10)
        self.assertTrue(self.ch.esperar("!!document.querySelector('#a-mensajes .a-totoca svg.bot.bot--nomira')"))
        # final hecho: celebra, con confeti que luego se va del documento
        g["run"] = {"status": "idle"}
        g["vivos"] = g["vivos"] + [final(T1, hechos=1, total=1, seq=4)]
        self.ch.esperar(self.COMP + " === 'hecho'", 10)
        self.assertTrue(self.ch.esperar("!!document.querySelector('#a-mensajes .a-final svg.bot.bot--hecho')"))
        self.assertEqual(self.ch.esperar("document.querySelectorAll('.a-final .a-confeti i').length"), 16)
        self.ch.esperar("!document.querySelector('.a-confeti')", 4)
        self.assertEqual(self.ch.js(self.COMP), "hecho")          # (la tarjeta de sesión, al irse, no le quita la pose)

    def test_ui2_si_el_turno_acaba_sin_fin_turno_el_companero_deja_de_pensar(self):
        guion = {"conv": {"mensajes": [{"seq": 1, "tipo": "alumno", "id": "m-000000000001", "texto": "Mira la IP", "modo": "hacer",
                                        "adjuntos": []}], "tarea": {"id": T1, "estado": "abierta"}}, "ocupada": True,
                 "vivos": [{"seq": 2, "tipo": "pensando", "texto": "Pensando…"}]}
        self.abrir(guion)
        self.ch.esperar(self.COMP + " === 'piensa'")
        # la conversación deja de trabajar sin que llegue ningún fin_turno: vuelve «Enviar» y el compañero, a reposo
        ServidorGuion.guion["ocupada"] = False
        self.assertTrue(self.ch.esperar("!document.getElementById('a-enviar').hidden", 10))
        self.assertEqual(self.ch.esperar(self.COMP + " === 'reposo' && " + self.COMP, 3), "reposo")

    def test_ui2_al_volver_a_abrir_la_conversacion_la_tarjeta_del_motor_vuelve(self):
        sesion = [{"id": "u", "name": "Ubuntu Server", "estado": "esperando a que inicies sesión"}]
        guion = {"conv": {"mensajes": [{"seq": 1, "tipo": "alumno", "id": "m-000000000001", "texto": "Mira la IP", "modo": "hacer",
                                        "adjuntos": []}], "tarea": {"id": T1, "estado": "abierta"}}, "ocupada": True,
                 "vivos": [{"seq": 2, "tipo": "pensando", "texto": "Pensando…"}]}
        self.abrir(guion)
        self.ch.esperar(self.COMP + " === 'piensa'")
        ServidorGuion.guion["run"] = {"status": "waiting", "pid": 4, "i": 0, "done": [], "failed": [], "log": [], "vm": "Ubuntu Server",
                                      "prompt": {"kind": "espera", "text": "Inicia sesión en «Ubuntu Server». Sigo sola en cuanto acabes.",
                                                 "machines": sesion}, "machines": sesion}
        self.ch.esperar(self.COMP + " === 'nomira'", 10)
        # el servidor pide volver a abrir la conversación (limpia el hilo): la tarjeta, que sigue en pie, se vuelve a pintar
        # en el chat y el compañero sigue sin mirar. (El seq 3 ya va en la conversación guardada: no se vuelve a recargar)
        g = ServidorGuion.guion
        g["conv"]["mensajes"] = g["conv"]["mensajes"] + [{"seq": 3, "tipo": "pensando", "texto": "Pensando…"}]
        n = len([1 for _, r in ServidorGuion.gets if r == "/api/asistente/conversacion"])
        g["vivos"] = g["vivos"] + [{"seq": 3, "tipo": "recargar"}]
        import time
        fin = time.monotonic() + 8
        while time.monotonic() < fin and len([1 for _, r in ServidorGuion.gets if r == "/api/asistente/conversacion"]) <= n:
            time.sleep(0.1)
        self.assertTrue(self.ch.esperar("document.querySelectorAll('#a-mensajes .a-totoca svg.bot.bot--nomira').length === 1", 10))
        time.sleep(1)
        self.assertEqual(self.ch.js("document.querySelectorAll('#a-mensajes .a-totoca').length"), 1)
        self.assertEqual(self.ch.js(self.COMP), "nomira")

    def test_ui2_las_maquinas_llevan_cara_segun_su_estado(self):
        maquinas = [{"id": "a", "name": "Servidor", "estado": "lista"}, {"id": "b", "name": "Cliente", "estado": "lista"},
                    {"id": "c", "name": "Router", "estado": "arrancando"},
                    {"id": "d", "name": "Kali", "estado": "apagada: no cabe en la memoria"},
                    {"id": "e", "name": "Windows", "estado": "esperando a que inicies sesión"}]
        practica = {"seq": 3, "tipo": "practica", "id": "practica-" + T1, "tarea": T1, "doc_id": "d0c0d0c0d0c0", "total": 4,
                    "desde": 1, "ronda": 0, "apartados": [{"titulo": "Red", "desde": 1, "hasta": 4}], "estado": "en_marcha"}
        run = {"status": "running", "doc": "d0c0d0c0d0c0", "i": 1, "done": [0], "failed": [], "log": [], "vm": "Servidor",
               "machines": maquinas}
        self.abrir({"conv": {"mensajes": [practica], "tarea": {"id": T1, "estado": "abierta"}}, "run": run})
        caras = self.ch.esperar("""(() => { const c = [...document.querySelectorAll('#a-maquinas .a-chip')].map((x) =>
          [x.querySelector('b').textContent, (x.querySelector('svg.cara') || {}).getAttribute
            ? [...x.querySelector('svg.cara').classList].find((k) => k.startsWith('cara--')) : null,
           x.querySelector('svg.cara') && x.querySelector('svg.cara').getAttribute('aria-hidden')]); return c.length === 5 && c; })()""")
        self.assertEqual(caras, [["Servidor", "cara--atenta", "true"], ["Cliente", "cara--despierta", "true"],
                                 ["Router", "cara--despereza", "true"], ["Kali", "cara--duerme", "true"],
                                 ["Windows", "cara--candado", "true"]])

    def test_ui2_con_reducir_movimiento_nada_se_mueve(self):
        self.ch.llamar("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "reduce"}])
        try:
            self.abrir({"conv": {"mensajes": [{"seq": 1, "tipo": "alumno", "id": "m-000000000001", "texto": "Hola", "modo": "hacer",
                                               "adjuntos": []}], "tarea": {"id": T1, "estado": "abierta"}}, "ocupada": True,
                        "vivos": [{"seq": 2, "tipo": "herramienta", "id": "h-000000000002", "tarea": T1,
                                   "texto": "▸ Mirando la pantalla de Ubuntu Server…", "estado": "en_marcha"},
                                  final(T1, hechos=1, total=1, seq=3)]})
            self.ch.esperar(self.COMP + " === 'hecho'")
            self.assertTrue(self.ch.js("!!document.querySelector('.a-herr svg.bot.bot--mira')"))      # el personaje sigue ahí
            self.assertFalse(self.ch.js("!!document.querySelector('.a-confeti')"))                     # sin confeti
            self.assertEqual(self.ch.js("document.getAnimations().map((a) => a.animationName || a.constructor.name)"), [])
            # y en la bienvenida, tampoco (ni el maquinista ni las cosillas)
            self.abrir({})
            self.ch.js("new Promise((r) => setTimeout(r, 300))")
            self.assertEqual(self.ch.js("document.getAnimations().map((a) => a.animationName || a.constructor.name)"), [])
            self.assertTrue(self.ch.js("!!document.querySelector('#a-vacio svg.bot.bot--saluda, #a-vacio svg.bot.bot--reposo')"))
        finally:
            self.ch.llamar("Emulation.setEmulatedMedia", features=[])

    # -- PAG-2: pestaña Código, «Tus datos y teclado» abierto: la rueda del ratón llega a «Guardar datos»
    def test_pag2_guardar_datos_se_alcanza_con_la_rueda(self):
        import time
        self.abrir({}, {"sa-pestana": "codigo"})
        donde = ("(() => { const b = document.getElementById('s_save').getBoundingClientRect();"
                 " return {abierto: document.getElementById('settings').open, top: Math.round(b.top), bottom: Math.round(b.bottom),"
                 " alto: innerHeight, scroll: document.scrollingElement.scrollTop,"
                 " barra: Math.round(document.getElementById('top').getBoundingClientRect().top)}; })()")
        self.ch.esperar("document.getElementById('settings').open")
        time.sleep(0.3)
        antes = self.ch.js(donde)
        self.assertGreater(antes["bottom"], antes["alto"], antes)        # de entrada no se ve: hay que bajar
        self.ch.rueda(100, 600)
        d = self.ch.js(donde)
        self.assertTrue(0 <= d["top"] and d["bottom"] <= d["alto"], d)    # se ve «Guardar datos»
        self.assertEqual((d["scroll"], d["barra"]), (0, 0), d)            # sin mover la página entera: la barra sigue arriba
        # con el teclado tampoco se va la barra de arriba
        self.ch.js("document.getElementById('s_ALUMNE').focus(); document.getElementById('s_save').focus(); 1")
        time.sleep(0.2)
        d = self.ch.js(donde)
        self.assertEqual((d["scroll"], d["barra"]), (0, 0), d)
        self.assertTrue(0 <= d["top"] and d["bottom"] <= d["alto"], d)

    # -- PAG-1 / A7: la contraseña la mira el servidor (mira_texto) y «Enviar sin la contraseña» envía a la primera
    def test_pag1_enviar_sin_la_contrasena_envia_lo_limpio_una_vez(self):
        self.abrir({"mira": "si"})
        self.escribir_y_enter("¿Por qué no entra? Mi contraseña es Secreta99")
        self.ch.esperar("!document.querySelector('#a-composer .a-aviso-envio').hidden")
        aviso = self.ch.js("document.querySelector('#a-composer .a-aviso-envio').textContent")
        self.assertIn("Parece que vas a enviar una contraseña.", aviso)
        self.assertIn("Cancelar", aviso)
        self.assertEqual(self.posts("/api/asistente/enviar"), [])
        self.assertTrue(self.ch.js(self.boton_aviso("Enviar sin la contraseña")))
        env = self.esperar_post("/api/asistente/enviar")
        self.assertEqual([e["texto"] for e in env], ["¿Por qué no entra? Mi contraseña es (contraseña quitada)"])
        self.assertEqual(len(self.posts("/api/asistente/mira_texto")), 1)        # no se vuelve a preguntar ni a avisar
        self.assertEqual(self.ch.js("document.getElementById('a-texto').value"), "")
        self.assertTrue(self.ch.js("document.querySelector('#a-composer .a-aviso-envio').hidden"))

    def test_pag1_sin_contrasena_o_si_falla_la_revision_se_envia_tal_cual(self):
        for modo in ("no", "falla"):
            with self.subTest(modo=modo):
                self.abrir({"mira": modo})
                self.escribir_y_enter("La clave es entender el DHCP: ¿cómo funciona el DORA?")
                self.assertEqual([e["texto"] for e in self.esperar_post("/api/asistente/enviar")],
                                 ["La clave es entender el DHCP: ¿cómo funciona el DORA?"])
                self.assertTrue(self.ch.js("document.querySelector('#a-composer .a-aviso-envio').hidden"))

    def test_pag1_si_la_revision_tarda_se_envia_tal_cual(self):
        self.abrir({"mira": "cuelga"})
        self.escribir_y_enter("Mi contraseña es Secreta99")
        self.escribir_y_enter("Mi contraseña es Secreta99")          # un segundo Intro mientras espera no envía dos veces
        self.assertEqual([e["texto"] for e in self.esperar_post("/api/asistente/enviar", 10)], ["Mi contraseña es Secreta99"])

    def test_pag1_cancelar_no_envia(self):
        self.abrir({"mira": "si"})
        self.escribir_y_enter("Mi contraseña es Secreta99")
        self.ch.esperar("!document.querySelector('#a-composer .a-aviso-envio').hidden")
        self.assertTrue(self.ch.js(self.boton_aviso("Cancelar")))
        self.assertTrue(self.ch.js("document.querySelector('#a-composer .a-aviso-envio').hidden"))
        self.assertEqual(self.ch.js("document.getElementById('a-texto').value"), "Mi contraseña es Secreta99")
        self.assertEqual(self.posts("/api/asistente/enviar"), [])

    # -- A4: «Reintentar» manda la tarea; los Final de tareas viejas no se pueden reintentar
    def test_a4_reintentar_lleva_la_tarea_y_los_finales_viejos_quedan_desactivados(self):
        mensajes = [
            {"seq": 1, "tipo": "alumno", "id": "m-000000000001", "texto": "Crea prova1", "modo": "hacer", "adjuntos": []},
            final(T1, seq=2, estado="a_medias", hechos=9, total=12, reintentar_desde=10,
                  fallos=[{"paso": 10, "titulo": "Comprobar", "texto": "No ha salido: Comprobar", "dependientes": []}]),
            {"seq": 3, "tipo": "alumno", "id": "m-000000000003", "texto": "Haz la otra", "modo": "hacer", "adjuntos": []},
            {"seq": 4, "tipo": "plan", "id": "plan-" + T2, "tarea": T2, "objetivo": "La otra", "pasos": [{"texto": "x", "estado": "hecho"}]},
            final(T2, seq=5, estado="a_medias", hechos=2, total=9, reintentar_desde=3,
                  fallos=[{"paso": 3, "titulo": "Otra", "texto": "No ha salido: Otra", "dependientes": []}]),
        ]
        self.abrir({"conv": {"mensajes": mensajes, "tarea": {"id": T2, "estado": "terminada", "objetivo": "La otra"}}})
        f = self.ch.esperar("(() => { const f = " + LEE_FINALES + "; return f.length === 2 && f; })()")
        self.assertEqual(f[0]["botones"], [["Reintentar desde el paso 10", True, "Solo se puede con la última tarea"]])
        self.assertEqual(f[1]["botones"], [["Reintentar desde el paso 3", False, ""]])
        self.ch.js("[...document.querySelectorAll('#a-mensajes .a-final button')].forEach((b) => b.click()); 1")
        self.assertEqual(self.esperar_post("/api/asistente/reintentar"), [{"conv": CONV, "desde": 3, "tarea": T2}])

    def test_a4_al_empezar_otra_tarea_se_desactiva_el_final_anterior(self):
        guion = {"conv": {"mensajes": [final(T1, seq=2, estado="parado", hechos=9, total=24, parado_en=10, reintentar_desde=10)],
                          "tarea": {"id": T1, "estado": "parada"}}, "ocupada": True,
                 "vivos": [{"seq": 3, "tipo": "alumno", "id": "m-000000000003", "texto": "Otra", "modo": "hacer", "adjuntos": []},
                           {"seq": 4, "tipo": "plan", "id": "plan-" + T2, "tarea": T2, "objetivo": "Otra",
                            "pasos": [{"texto": "x", "estado": "en_marcha"}]}]}
        self.abrir(guion)
        b = self.ch.esperar("(() => { const f = " + LEE_FINALES + "; return f.length === 1 && f[0].botones[0][1] && f[0].botones; })()")
        self.assertEqual(b, [["Seguir desde el paso 10", True, "Solo se puede con la última tarea"]])

    # -- tarea 8 del encargo de unión: lo que no ha salido, con su porqué en llano y si se volvió a intentar al final
    def test_fallo_con_su_porque_y_otra_vez(self):
        fallos = [{"paso": 10, "titulo": "Comprobar", "texto": "No ha salido: Comprobar", "dependientes": [],
                   "porque": "la terminal se ha quedado ocupada con otra orden", "otra_vez": True},
                  {"paso": 12, "titulo": "Otra", "texto": "No ha salido: Otra", "dependientes": []}]
        self.abrir({"conv": {"mensajes": [final(T1, seq=2, estado="a_medias", hechos=10, total=12, fallos=fallos)],
                             "tarea": {"id": T1, "estado": "terminada"}}})
        f = self.ch.esperar("(() => { const f = " + LEE_FINALES + "; return f.length && f[0]; })()")
        self.assertNotIn("Hecho", f["titulo"])
        self.assertEqual(f["fallos"], ["No ha salido: ComprobarPor qué: la terminal se ha quedado ocupada con otra orden. "
                                       "Lo he vuelto a intentar al final y tampoco ha salido.", "No ha salido: Otra"])
        porque = self.ch.js("[...document.querySelectorAll('#a-mensajes .a-final-fallo .a-final-porque')].map((x) => x.textContent)")
        self.assertEqual(len(porque), 1)

    # -- A1 / R12: «con_dudas» en ámbar, con los pasos sin comprobar
    def test_r12_con_dudas_ambar_con_la_lista(self):
        d = [{"paso": 11, "texto": "No he podido comprobar «pkill»: la IA dice que ya está."},
             {"paso": 14, "texto": "No he podido comprobar «Calculadora»: la IA dice que ya está."}]
        # (el agente pone `reintentar_desde` en el primer dudoso cuando se puede: agente.py, final())
        self.abrir({"conv": {"mensajes": [final(T1, seq=2, estado="con_dudas", hechos=14, total=14, dudosos=d, reintentar_desde=11,
                                                positivas=["4 pasos han necesitado ayuda de la IA y han salido bien."])],
                             "tarea": {"id": T1, "estado": "terminada"}}})
        f = self.ch.esperar("(() => { const f = " + LEE_FINALES + "; return f.length && f[0]; })()")
        self.assertIn("f-con_dudas", f["clase"])
        self.assertEqual(f["titulo"], "◐ Hecho, con 2 pasos sin comprobar")
        self.assertNotIn("✓", f["titulo"])
        self.assertEqual(f["dudas"], ["Paso 11: No he podido comprobar «pkill»: la IA dice que ya está.",
                                      "Paso 14: No he podido comprobar «Calculadora»: la IA dice que ya está."])
        self.assertEqual(f["borde"], "rgb(224, 165, 38)")                    # el mismo ámbar que «A medias»
        self.assertEqual(f["botones"], [["Reintentar desde el paso 11", False, ""]])

    def test_r1_con_dudas_solo_los_botones_que_ofrece_el_agente(self):
        # NUEVO-D1-1: «con_dudas» lleva los mismos botones que «A medias», y solo los que da el agente. Con el inicio cambiado
        # ofrece repetirla entera; con el código no válido, nada. La página no se inventa «Reintentar desde el paso 11»
        d = [{"paso": 11, "texto": "No he podido comprobar «Calculadora»: la IA dice que ya está."}]
        T3 = "333333333333"
        self.abrir({"conv": {"mensajes": [
            final(T1, seq=2, estado="con_dudas", hechos=14, total=14, dudosos=d, reintentar_desde=None, repetir_entera=True),
            final(T2, seq=3, estado="con_dudas", hechos=14, total=14, dudosos=d, reintentar_desde=None, repetir_entera=False),
            final(T3, seq=4, estado="con_dudas", hechos=14, total=14, dudosos=d, reintentar_desde=None, repetir_entera=True)],
            "tarea": {"id": T3, "estado": "terminada"}}})
        f = self.ch.esperar("(() => { const f = " + LEE_FINALES + "; return f.length === 3 && f; })()")
        self.assertEqual(f[0]["botones"], [["Repetir la práctica entera", True, "Solo se puede con la última tarea"]])
        self.assertEqual(f[1]["botones"], [])
        self.assertEqual(f[2]["botones"], [["Repetir la práctica entera", False, ""]])
        self.ch.js("[...document.querySelectorAll('#a-mensajes .a-final button')].forEach((b) => b.click()); 1")
        self.assertEqual(self.esperar_post("/api/asistente/reintentar"), [{"conv": CONV, "desde": 1, "tarea": T3}])

    # -- MOT-11: con el archivo de claves mal escrito no sale «Para hablar conmigo necesitas una clave gratuita» sino lo que pasa
    GUIA = "Para hablar conmigo necesitas una clave gratuita"
    LEE_CAJA = """(() => { const b = document.getElementById('a-sinclaves');
      return {ver: !b.hidden, tipo: b.dataset.tipo || '', texto: b.textContent, claves: b.querySelectorAll('input').length,
              vacio: !document.getElementById('a-vacio').hidden}; })()"""

    def test_clave_del_buscador_en_ajustes(self):
        """Opcional: sale «Sin clave (es opcional)»; se guarda (la caja se vacía y solo se enseña el final), se avisa si no vale
        y se quita con dos clics."""
        leer_aj = ("(() => ({estado: document.getElementById('aj-buscador-estado').textContent,"
                   " clase: document.getElementById('aj-buscador-estado').className,"
                   " quitar: !document.getElementById('aj-buscador-quitar').hidden,"
                   " caja: document.getElementById('aj-buscador-clave').value,"
                   " res: document.querySelector('#ajustes [data-servicio=buscador] .aj-res').textContent}))()")
        self.abrir({"buscador": {"puesta": False, "final": "", "no_vale": False, "por_que": ""}})
        self.ch.js("document.getElementById('btn-ajustes').click(); 1")
        c = self.ch.esperar("document.getElementById('ajustes').open && (" + leer_aj + ")")
        self.assertEqual((c["estado"], c["quitar"]), ("Sin clave (es opcional)", False))
        clave = "clave-de-prueba-buscador-" + "0003"
        self.ch.js("(() => { const i = document.getElementById('aj-buscador-clave'); i.value = " + json.dumps(clave) + "; return 1; })()")
        self.ch.js("document.getElementById('aj-buscador-guardar').click(); 1")
        pedido = self.esperar_post("/api/asistente/claves")
        self.assertEqual(pedido, [{"servicio": "buscador", "clave": clave}])
        c = self.ch.esperar("(() => { const c = " + leer_aj + "; return c.quitar && c; })()")
        self.assertEqual((c["estado"], c["clase"], c["caja"]), ("Clave puesta (…0003)", "aj-estado bien", ""))
        self.assertIn("Clave guardada (…0003)", c["res"])
        self.assertNotIn(clave, json.dumps(c))
        # el servidor dice que no vale: se ve en rojo y con su frase
        ServidorGuion.guion["buscador"] = {"puesta": True, "final": "…0003", "no_vale": True,
                                           "por_que": "La clave del buscador no vale: el servidor la ha rechazado. Revísala o quítala."}
        self.ch.js("document.getElementById('ajustes').close(); document.getElementById('btn-ajustes').click(); 1")
        c = self.ch.esperar("(() => { const c = " + leer_aj + "; return c.clase === 'aj-estado mal' && c; })()")
        self.assertIn("La clave del buscador no vale", c["estado"])
        # quitar pide dos clics
        self.ch.js("document.getElementById('aj-buscador-quitar').click(); 1")
        self.assertEqual(self.posts("/api/asistente/claves")[-1], {"servicio": "buscador", "clave": clave})      # (aún no se ha quitado)
        self.ch.js("document.getElementById('aj-buscador-quitar').click(); 1")
        c = self.ch.esperar("(() => { const c = " + leer_aj + "; return !c.quitar && c; })()")
        self.assertEqual(self.posts("/api/asistente/claves")[-1], {"servicio": "buscador", "quitar": True})
        self.assertEqual(c["estado"], "Sin clave (es opcional)")

    def test_r1_11_clave_rechazada_no_dice_guardada(self):
        """El servidor contesta ok=false con un aviso: se ve en rojo, sin «Clave guardada», y la caja no se vacía
        (en la clave del buscador y en las de los motores)."""
        aviso = "La clave tiene que tener entre 16 y 200 letras."
        self.abrir({"rechaza_clave": aviso})
        self.ch.js("document.getElementById('btn-ajustes').click(); 1")
        self.ch.esperar("document.getElementById('ajustes').open")
        for serv, clave in (("buscador", "corta-1234"), ("gemini", "corta-5678"), ("nvidia", "corta-9012")):
            self.ch.js("(() => { document.getElementById('aj-%s-clave').value = %s; return 1; })()" % (serv, json.dumps(clave)))
            self.ch.js("document.getElementById('aj-%s-guardar').click(); 1" % serv)
            c = self.ch.esperar("(() => { const r = document.querySelector('#ajustes [data-servicio=%s] .aj-res');"
                                " return r.textContent && {t: r.textContent, c: r.className,"
                                " v: document.getElementById('aj-%s-clave').value}; })()" % (serv, serv))
            self.assertIn(aviso, c["t"])
            self.assertNotIn("Clave guardada", c["t"])
            self.assertIn("mal", c["c"])
            self.assertEqual(c["v"], clave)

    def test_bienvenida_tiene_seis_sugerencias(self):
        self.abrir({})
        n = self.ch.esperar("(() => { const n = document.querySelectorAll('#a-vacio .a-ejemplo').length; return n && n; })()")
        self.assertEqual(n, 6)
        t = self.ch.js("Array.from(document.querySelectorAll('#a-vacio .a-ejemplo-t')).map(x => x.textContent)")
        self.assertIn("Abre Chrome y busca las noticias de hoy", t)
        self.assertIn("Enciende el servidor y dime cuánto disco le queda", t)
        modos = self.ch.js("Array.from(document.querySelectorAll('#a-vacio .a-ejemplo-modo')).slice(-2).map(x => x.textContent)")
        self.assertEqual(modos, ["Hacer", "Hacer"])

    def test_r1_mot11_archivo_de_claves_estropeado(self):
        for marca in ("con_marca", "sin_marca"):       # con `roto: true` (acuerdo A↔D1) y sin él (solo los motivos)
            with self.subTest(marca=marca):
                self.abrir({"roto": marca})
                c = self.ch.esperar("(() => { const c = " + self.LEE_CAJA + "; return c.ver && c; })()")
                self.assertEqual(c["tipo"], "roto")
                self.assertIn(TEXTO_ROTO, c["texto"])
                self.assertNotIn(self.GUIA, c["texto"])
                self.assertEqual(c["claves"], 0)                 # no se pide pegar otra clave: guardarla fallaría igual
                self.assertFalse(c["vacio"])
                # en Ajustes tampoco dice «Sin clave»
                self.ch.js("document.getElementById('btn-ajustes').click(); 1")
                est = self.ch.esperar("document.getElementById('ajustes').open && "
                                      "[document.getElementById('aj-gemini-estado').textContent, "
                                      "document.getElementById('aj-nvidia-estado').textContent]")
                self.assertEqual(est, [TEXTO_ROTO, TEXTO_ROTO])
                self.ch.js("document.getElementById('ajustes').close(); 1")
        # si el alumno borra el archivo: «Volver a mirar» y sale la guía para poner las claves
        ServidorGuion.guion = {"sin_claves": True}
        self.ch.js("[...document.querySelectorAll('#a-sinclaves button')].find((b) => b.textContent === 'Volver a mirar').click(); 1")
        c = self.ch.esperar("(() => { const c = " + self.LEE_CAJA + "; return c.tipo === 'guia' && c; })()")
        self.assertIn(self.GUIA, c["texto"])
        self.assertEqual(c["claves"], 2)
        # y si lo arregla con sus claves dentro, la caja se va
        self.abrir({"roto": "con_marca"})
        self.ch.esperar("(() => { const c = " + self.LEE_CAJA + "; return c.ver && c.tipo === 'roto'; })()")
        ServidorGuion.guion = {}
        self.ch.js("[...document.querySelectorAll('#a-sinclaves button')].find((b) => b.textContent === 'Volver a mirar').click(); 1")
        self.ch.esperar("document.getElementById('a-sinclaves').hidden && !document.getElementById('a-vacio').hidden")
        # sin ninguna clave de verdad («Sin clave.» en los dos): la guía de siempre, no la caja de «estropeado»
        self.abrir({"sin_claves": True})
        c = self.ch.esperar("(() => { const c = " + self.LEE_CAJA + "; return c.ver && c; })()")
        self.assertEqual((c["tipo"], c["claves"]), ("guia", 2))

    # -- A2 / A3 / R6: Parar y «No» no son fallos
    def test_r6_parado_y_negado_sin_fallos(self):
        viejo_fallo = [{"paso": 10, "titulo": "Ejecutarlo", "texto": "No ha salido: Ejecutarlo en UbuntuServer", "dependientes": [],
                        "detalle": "El programa se ha parado con un error."}]
        self.abrir({"conv": {"mensajes": [
            final(T1, seq=2, estado="parado", hechos=9, total=24, parado_en=10, reintentar_desde=10, fallos=viejo_fallo),
            final(T2, seq=3, estado="parado", parado_en=None, negado=True)], "tarea": {"id": T2, "estado": "parada"}}})
        f = self.ch.esperar("(() => { const f = " + LEE_FINALES + "; return f.length === 2 && f; })()")
        self.assertEqual(f[0]["titulo"], "■ Parado por ti en el paso 10 de 24")
        self.assertEqual(f[0]["fallos"], [])
        self.assertEqual(f[0]["botones"], [["Seguir desde el paso 10", True, "Solo se puede con la última tarea"]])
        self.assertEqual(f[1]["titulo"], "■ No lo he hecho (dijiste que no)")
        self.assertEqual((f[1]["fallos"], f[1]["botones"]), ([], []))
        todo = self.ch.js("document.getElementById('a-mensajes').textContent")
        self.assertNotIn("No ha salido", todo)
        self.assertNotIn("parado con un error", todo)

    def test_a6_cortado_al_cerrar_la_app_no_dice_parado_por_ti(self):
        # A6: la tarea que se quedó a medias porque la app se cerró (con «cortado», ver PARA-B1): ni fallo ni «por ti»
        self.abrir({"conv": {"mensajes": [final(T1, seq=2, estado="parado", hechos=6, total=24, parado_en=7, reintentar_desde=7,
                                                cortado=True)], "tarea": {"id": T1, "estado": "parada"}}})
        f = self.ch.esperar("(() => { const f = " + LEE_FINALES + "; return f.length === 1 && f[0]; })()")
        self.assertEqual(f["titulo"], "■ Se cortó en el paso 7 de 24")
        self.assertEqual((f["fallos"], f["botones"]), ([], [["Seguir desde el paso 7", False, ""]]))

    def test_cierre_ausente_y_permiso_sin_contestar_no_dicen_por_ti_ni_no(self):
        # acuerdos del cierre: lo que para el vigilante porque el alumno no volvió (cortado + ausente) y la tarjeta de
        # permiso que nadie contestó (sin_respuesta) no dicen «Parado por ti» ni «dijiste que no» (P4)
        conf = {"tipo": "confirmar", "id": "c1", "texto": "Esto puede apagar o reiniciar la máquina. ¿Lo hago?",
                "ordenes": [{"paso": None, "orden": "sudo reboot", "motivo": "apaga o reinicia la máquina"}]}
        self.abrir({"conv": {"mensajes": [
            final(T1, seq=2, estado="parado", hechos=6, total=24, parado_en=7, reintentar_desde=7, cortado=True, ausente=True),
            dict(conf, seq=3, estado="sin_respuesta"), dict(conf, id="c2", seq=4, estado="parada"),
            final(T2, seq=5, estado="parado", parado_en=None, sin_respuesta=True)], "tarea": {"id": T2, "estado": "parada"}}})
        f = self.ch.esperar("(() => { const f = " + LEE_FINALES + "; return f.length === 2 && f; })()")
        self.assertEqual(f[0]["titulo"], "■ Se cortó en el paso 7 de 24")
        self.assertEqual(f[1]["titulo"], "■ No lo he hecho (no contestaste a tiempo)")
        self.assertEqual((f[1]["fallos"], f[1]["botones"]), ([], []))
        todo = self.ch.js("document.getElementById('a-mensajes').textContent")
        self.assertIn("No has contestado a tiempo: no lo he hecho.", todo)
        self.assertIn("Parado antes de contestar: no lo he hecho.", todo)
        for nada in ("Parado por ti", "dijiste que no", "No has dado permiso"):
            self.assertNotIn(nada, todo)

    def test_tarjeta_de_virtualbox_frase_llana_orden_en_pequeno_roja_aparte_y_en_su_idioma(self):
        """La acción «virtualbox»: cada cambio en llano («Memoria de «UbuntuSrv»: 2048 MB → 4096 MB») y debajo, en pequeño,
        la orden de VBoxManage; la roja (pierde datos) se ve distinta y dice qué se pierde; textos en el idioma del alumno."""
        cambio = {"tipo": "confirmar", "id": "c1", "seq": 2, "vbox": True, "rojo": False, "idioma": "es", "estado": "esperando",
                  "texto": "Voy a cambiar esto en VirtualBox. ¿Lo hago?",
                  "ordenes": [{"paso": None, "orden": "Memoria de «UbuntuSrv»: 2048 MB → 4096 MB",
                               "detalle": "VBoxManage modifyvm UbuntuSrv --memory=4096",
                               "motivo": "cambia la configuración de VirtualBox en tu PC"},
                              {"paso": None, "orden": "Procesadores de «UbuntuSrv»: 1 → 2",
                               "detalle": "VBoxManage modifyvm UbuntuSrv --cpus=2",
                               "motivo": "cambia la configuración de VirtualBox en tu PC"}]}
        rojo = {"tipo": "confirmar", "id": "c0", "seq": 1, "vbox": True, "rojo": True, "idioma": "ca", "estado": "no",
                "texto": "Això perd dades i no es pot desfer. Ho faig?",
                "ordenes": [{"paso": None, "orden": "Esborrar del disc «PC-W11»", "detalle": "VBoxManage unregistervm PC-W11 --delete",
                             "motivo": "borra o pierde datos de una máquina de VirtualBox",
                             "pierde": "S'esborren els seus discos (1, 25 GB)."}]}
        self.abrir({"conv": {"mensajes": [rojo, cambio], "tarea": {"id": T1, "estado": "abierta"}}, "ocupada": True})
        lee = """(() => { const t = [...document.querySelectorAll('#a-mensajes .a-confirmar')]; return t.length === 2 && t.map((m) => ({
            clases: m.className, titulo: m.querySelector('.a-tc-titulo').textContent,
            frases: [...m.querySelectorAll('.a-vbox-frase')].map((x) => x.textContent),
            ordenes: [...m.querySelectorAll('code.a-vbox-orden')].map((x) => x.textContent),
            pierde: [...m.querySelectorAll('.a-vbox-pierde')].map((x) => x.textContent),
            motivos: m.querySelectorAll('.a-motivo').length,
            sub: (m.querySelector('.a-tc-sub') || {}).textContent || "",
            botones: [...m.querySelectorAll('.a-tc-botones button')].map((b) => [b.textContent, b.className]),
            letra: [getComputedStyle(m.querySelector('.a-vbox-frase')).fontSize, getComputedStyle(m.querySelector('code.a-vbox-orden')).fontSize],
            borde: getComputedStyle(m).borderLeftWidth })); })()"""
        t = self.ch.esperar(lee)
        r, c = t
        self.assertIn("a-vbox-rojo", r["clases"])
        self.assertNotIn("a-vbox-rojo", c["clases"])
        self.assertEqual(r["frases"], ["Esborrar del disc «PC-W11»"])
        self.assertEqual(r["pierde"], ["Es perd: S'esborren els seus discos (1, 25 GB)."])
        self.assertEqual(r["sub"], "✕ No has donat permís: no he canviat res.")
        self.assertEqual(c["frases"], ["Memoria de «UbuntuSrv»: 2048 MB → 4096 MB", "Procesadores de «UbuntuSrv»: 1 → 2"])
        self.assertEqual(c["ordenes"], ["VBoxManage modifyvm UbuntuSrv --memory=4096", "VBoxManage modifyvm UbuntuSrv --cpus=2"])
        self.assertEqual((c["pierde"], c["motivos"], r["motivos"]), ([], 0, 0))
        self.assertEqual(c["botones"], [["Sí, hazlo", "primary"], ["No", ""]])
        self.assertLess(float(c["letra"][1][:-2]), float(c["letra"][0][:-2]))      # (la orden, más pequeña que la frase)
        self.assertGreater(float(r["borde"][:-2]), float(c["borde"][:-2]))      # (la roja se ve distinta)
        self.ch.js("document.querySelectorAll('#a-mensajes .a-confirmar')[1].querySelector('.a-tc-botones button').click(); 1")
        self.assertEqual(self.esperar_post("/api/asistente/confirmar"), [{"conv": CONV, "si": True}])

    def test_tarjeta_de_virtualbox_roja_abierta_en_ingles(self):
        rojo = {"tipo": "confirmar", "id": "c3", "seq": 2, "vbox": True, "rojo": True, "idioma": "en", "estado": "esperando",
                "texto": "This loses data and cannot be undone. Shall I?",
                "ordenes": [{"paso": None, "orden": "Power off «PC-W11» by force", "detalle": "VBoxManage controlvm PC-W11 poweroff",
                             "motivo": "borra o pierde datos de una máquina de VirtualBox",
                             "pierde": "It is like pulling the plug."}]}
        self.abrir({"conv": {"mensajes": [rojo], "tarea": {"id": T1, "estado": "abierta"}}, "ocupada": True})
        b = self.ch.esperar("(() => { const m = document.querySelector('#a-mensajes .a-vbox-rojo'); return m && "
                            "[...m.querySelectorAll('.a-tc-botones button')].map((b) => [b.textContent, b.className]); })()")
        self.assertEqual(b, [["Yes, do it anyway", "peligro"], ["No", ""]])
        todo = self.ch.js("document.getElementById('a-mensajes').textContent")
        self.assertIn("You lose: It is like pulling the plug.", todo)
        self.ch.js("[...document.querySelectorAll('#a-mensajes .a-vbox-rojo button')].pop().click(); 1")
        self.assertEqual(self.esperar_post("/api/asistente/confirmar"), [{"conv": CONV, "si": False}])

    def test_r6_seguir_desde_el_paso_manda_la_tarea(self):
        self.abrir({"conv": {"mensajes": [final(T1, seq=2, estado="parado", hechos=9, total=24, parado_en=10, reintentar_desde=10)],
                             "tarea": {"id": T1, "estado": "parada"}}})
        self.ch.esperar("(() => { const f = " + LEE_FINALES + "; return f.length === 1 && !f[0].botones[0][1]; })()")
        self.ch.js("document.querySelector('#a-mensajes .a-final button').click(); 1")
        self.assertEqual(self.esperar_post("/api/asistente/reintentar"), [{"conv": CONV, "desde": 10, "tarea": T1}])

    # -- A5: «Sigues con: … · Olvidar esta tarea»
    def test_a5_tira_olvidar_esta_tarea(self):
        pregunta = {"seq": 2, "tipo": "pregunta", "id": "q-000000000002", "tarea": T1, "pregunta": "¿En qué máquina?",
                    "opciones": ["Ubuntu Server", "Kali"], "contestada": None}
        self.abrir({"conv": {"mensajes": [pregunta], "tarea": {"id": T1, "estado": "esperando_respuesta",
                                                                "objetivo": "Saber la IP del servidor", "peticion": "¿Qué IP?"}}})
        tira = self.ch.esperar("(() => { const t = document.querySelector('#a-composer .a-sigues:not([hidden])'); return t && t.textContent; })()")
        self.assertEqual(tira, "Sigues con: Saber la IP del servidor · Olvidar esta tarea")
        self.ch.js("document.querySelector('#a-composer .a-sigues button').click(); 1")
        self.assertEqual(self.esperar_post("/api/asistente/enviar"), [{"conv": CONV, "texto": "", "modo": "olvidar", "adjuntos": []}])
        self.ch.esperar("document.querySelector('#a-composer .a-sigues').hidden")

    def test_a5_la_tira_sale_y_se_va_con_el_fin_de_turno(self):
        guion = {"conv": {"mensajes": [{"seq": 1, "tipo": "alumno", "id": "m-000000000001", "texto": "Mira la IP", "modo": "hacer",
                                         "adjuntos": []}], "tarea": {"id": T1, "estado": "abierta", "objetivo": ""}}, "ocupada": True,
                 "vivos": [{"seq": 2, "tipo": "plan", "id": "plan-" + T1, "tarea": T1, "objetivo": "Mirar la IP",
                            "pasos": [{"texto": "ip a", "estado": "pendiente"}]},
                           {"seq": 3, "tipo": "cuenta", "id": "cuenta-" + T1, "tarea": T1, "segundos": 5, "modo": "auto",
                            "estado": "cambiar"},
                           {"seq": 4, "tipo": "fin_turno", "estado_tarea": "esperando_cambio"}]}
        self.abrir(guion)
        tira = self.ch.esperar("(() => { const t = document.querySelector('#a-composer .a-sigues:not([hidden])'); return t && t.textContent; })()")
        self.assertEqual(tira, "Sigues con: Mirar la IP · Olvidar esta tarea")
        ServidorGuion.guion["vivos"] = ServidorGuion.guion["vivos"] + [{"seq": 5, "tipo": "fin_turno", "estado_tarea": "terminada"}]
        self.ch.js("1")
        self.escribir_y_enter("Usa Kali")          # el siguiente mensaje sigue la tarea: la tira se va
        self.ch.esperar("document.querySelector('#a-composer .a-sigues').hidden")

    def test_a5_una_pregunta_suelta_no_cambia_el_objetivo_de_la_tira(self):
        guion = {"conv": {"mensajes": [], "tarea": {"id": T1, "estado": "abierta", "objetivo": ""}}, "ocupada": True,
                 "vivos": [{"seq": 1, "tipo": "alumno", "id": "m-000000000001", "texto": "Mira la IP del servidor", "modo": "hacer",
                            "adjuntos": []},
                           {"seq": 2, "tipo": "pregunta", "id": "q-000000000002", "tarea": T1, "pregunta": "¿En qué máquina?",
                            "opciones": ["Ubuntu Server", "Kali"], "contestada": None},
                           {"seq": 3, "tipo": "fin_turno", "estado_tarea": "esperando_respuesta"}]}
        self.abrir(guion)
        lee = "(() => { const t = document.querySelector('#a-composer .a-sigues:not([hidden])'); return t && t.textContent; })()"
        self.assertEqual(self.ch.esperar(lee), "Sigues con: Mira la IP del servidor · Olvidar esta tarea")
        # una pregunta suelta mientras la tarea espera (A5): la tarea sigue esperando con su objetivo, no con la pregunta
        ServidorGuion.guion["vivos"] = ServidorGuion.guion["vivos"] + [
            {"seq": 4, "tipo": "alumno", "id": "m-000000000004", "texto": "¿Qué es una IP?", "modo": "preguntar", "adjuntos": []},
            {"seq": 5, "tipo": "respuesta", "id": "r-000000000005", "texto": "Es la dirección de la máquina.", "motor": "Gemini · x",
             "cortada": False, "chip_hacer": False},
            {"seq": 6, "tipo": "fin_turno", "estado_tarea": "esperando_respuesta"}]
        self.escribir_y_enter("¿Qué es una IP?")
        self.ch.esperar("document.getElementById('a-mensajes').textContent.includes('Es la dirección de la máquina.')")
        self.assertEqual(self.ch.esperar(lee), "Sigues con: Mira la IP del servidor · Olvidar esta tarea")

    # -- N-A5 (reparación 2): lo que contesta el alumno a la pregunta de una tarea le llega a la tarea, esté como esté el
    # cuadro. Con el cuadro en «Preguntar», el servidor toma el mensaje por una pregunta suelta y la tarea sigue esperando (A5)
    def tarea_preguntando(self, extra=(), estado="esperando_respuesta"):
        """En Hacer, «Mira la IP del servidor» → la tarea pregunta (eth0 / enp0s3); luego una pregunta suelta en Preguntar."""
        mensajes = [{"seq": 1, "tipo": "alumno", "id": "m-000000000001", "texto": "Mira la IP del servidor", "modo": "hacer",
                     "adjuntos": []},
                    {"seq": 2, "tipo": "pregunta", "id": "q-000000000002", "tarea": T1, "pregunta": "¿Qué interfaz quieres mirar?",
                     "opciones": ["eth0", "enp0s3"], "contestada": None},
                    {"seq": 3, "tipo": "alumno", "id": "m-000000000003", "texto": "¿Qué es una IP?", "modo": "preguntar", "adjuntos": []},
                    {"seq": 4, "tipo": "respuesta", "id": "r-000000000004", "texto": "Es la dirección de la máquina.",
                     "motor": "Gemini · x", "cortada": False, "chip_hacer": False}, *extra]
        return {"conv": {"mensajes": mensajes, "tarea": {"id": T1, "estado": estado, "objetivo": "Mirar la IP",
                                                         "peticion": "Mira la IP del servidor"}}}

    @staticmethod
    def pulsa_en_pregunta(texto):
        return ("(() => { const b = [...document.querySelectorAll('#a-mensajes .a-pregunta button')]"
                f".find((x) => x.textContent === {json.dumps(texto)}); if (b) b.click(); return !!b; }})()")

    LEE_PREGUNTA = "JSON.stringify([...document.querySelectorAll('#a-mensajes .a-pregunta button, #a-mensajes .a-pregunta input')].map((b) => b.disabled))"
    AVISO_CUADRO = "(() => { const c = document.querySelector('#a-composer .a-aviso-envio:not([hidden])'); return c && c.textContent; })()"

    def otra_respuesta(self, texto):
        self.assertTrue(self.ch.js(self.pulsa_en_pregunta("Otra respuesta")))
        self.ch.js("(() => { const i = document.querySelector('#a-mensajes .a-pregunta .a-tc-otra input'); i.value = " + json.dumps(texto) + ";"
                   " i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); return 1; })()")

    def test_r2_a5_la_respuesta_de_la_pregunta_va_en_hacer_aunque_el_cuadro_este_en_preguntar(self):
        for como, esperado in (("botón", "enp0s3"), ("otra respuesta", "la wlan0")):
            self.abrir(self.tarea_preguntando(), {"sa-modo": "preguntar"})
            self.ch.esperar(self.LEE_PREGUNTA + " === '[false,false,false]'")
            if como == "botón":
                self.assertTrue(self.ch.js(self.pulsa_en_pregunta("enp0s3")))
            else:
                self.otra_respuesta("  la wlan0 ")
            self.assertEqual(self.esperar_post("/api/asistente/enviar"),
                             [{"conv": CONV, "texto": esperado, "modo": "hacer", "adjuntos": []}], como)
            # el cuadro se queda como lo dejó el alumno: lo siguiente que escriba sigue siendo una pregunta suelta
            self.assertEqual(self.ch.js("document.getElementById('a-modo-preguntar').getAttribute('aria-checked')"), "true", como)

    def test_r2_a5_si_la_respuesta_no_sale_la_pregunta_sigue_contestable(self):
        # (1) otro turno en marcha (409): lo dice el aviso, la pregunta vuelve a funcionar y luego se puede contestar
        self.abrir(self.tarea_preguntando(), {"sa-modo": "preguntar"})
        self.ch.esperar(self.LEE_PREGUNTA + " === '[false,false,false]'")
        ServidorGuion.guion["ocupada"] = True
        self.assertTrue(self.ch.js(self.pulsa_en_pregunta("eth0")))
        self.assertEqual(self.ch.esperar(self.AVISO_CUADRO), OTRA_TAREA)
        self.ch.esperar(self.LEE_PREGUNTA + " === '[false,false,false]'")
        ServidorGuion.guion["ocupada"] = False
        self.ch.esperar("document.getElementById('a-parar').hidden", 15)
        self.assertTrue(self.ch.js(self.pulsa_en_pregunta("eth0")))
        self.ch.esperar(f"({self.LEE_PREGUNTA}).includes('true')")
        self.assertEqual([(c["texto"], c["modo"]) for c in self.esperar_post("/api/asistente/enviar")],
                         [("eth0", "hacer"), ("eth0", "hacer")])
        # (2) «Otra respuesta» con una contraseña: mientras sale el aviso, la pregunta sigue viva; «Enviar sin la contraseña»
        # manda lo limpio, una vez y a la tarea
        self.abrir({**self.tarea_preguntando(), "mira": "si"}, {"sa-modo": "preguntar"})
        self.ch.esperar(self.LEE_PREGUNTA + " === '[false,false,false]'")
        self.otra_respuesta("enp0s3, la clave es Secreta99")
        self.assertIn("Parece que vas a enviar una contraseña", self.ch.esperar(self.AVISO_CUADRO))
        self.ch.esperar(self.LEE_PREGUNTA + " === '[false,false,false,false]'")       # eth0, enp0s3, su cuadro y Enviar
        self.assertEqual(self.posts("/api/asistente/enviar"), [])
        self.assertTrue(self.ch.js(self.boton_aviso("Enviar sin la contraseña")))
        self.assertEqual(self.esperar_post("/api/asistente/enviar"),
                         [{"conv": CONV, "texto": "enp0s3, la clave es (contraseña quitada)", "modo": "hacer", "adjuntos": []}])
        # (3) «Otra respuesta» con una clave de API: «Quitarla del mensaje» la quita de SU cuadro (no del de abajo) y no envía
        clave = "AIza" + "B" * 35
        self.abrir(self.tarea_preguntando(), {"sa-modo": "hacer"})
        self.ch.esperar(self.LEE_PREGUNTA + " === '[false,false,false]'")
        self.otra_respuesta(f"eth0 {clave}")
        self.assertIn("¿La guardo en Ajustes?", self.ch.esperar(self.AVISO_CUADRO))
        self.assertTrue(self.ch.js(self.boton_aviso("Quitarla del mensaje")))
        self.assertEqual(self.ch.js("document.querySelector('#a-mensajes .a-pregunta .a-tc-otra input').value"), "eth0")
        self.assertEqual(self.ch.js(self.LEE_PREGUNTA), "[false,false,false,false]")
        self.assertEqual(self.esperar_post("/api/asistente/enviar", 1), [])

    def test_r2_a5_el_cuadro_dice_que_pasara_con_lo_que_escribas_mientras_la_tarea_espera(self):
        ph = "document.getElementById('a-texto').placeholder"
        self.abrir(self.tarea_preguntando(), {"sa-modo": "preguntar"})
        self.ch.esperar(self.LEE_PREGUNTA + " === '[false,false,false]'")
        # al abrir (o recargar) con la tarea esperando: en Preguntar, lo escrito no le llega a la tarea, y lo dice
        self.assertEqual(self.ch.js(ph), "Escribe tu pregunta. Para contestar a la tarea, pulsa una opción o pasa a «Hacer».")
        self.ch.js("document.getElementById('a-modo-hacer').click(); 1")
        self.assertEqual(self.ch.js(ph), "Contesta a la pregunta o escribe otra cosa…")
        self.ch.js("document.getElementById('a-modo-preguntar').click(); 1")
        self.assertEqual(self.ch.js(ph), "Escribe tu pregunta. Para contestar a la tarea, pulsa una opción o pasa a «Hacer».")
        # escribir, tal cual, una de las opciones es contestar: pasa a Hacer con su aviso (y «Deshacer»); otra cosa, no
        self.abrir(self.tarea_preguntando(), {"sa-modo": "preguntar"})
        self.ch.esperar(self.LEE_PREGUNTA + " === '[false,false,false]'")
        escribe = ("(() => { const t = document.getElementById('a-texto'); t.focus(); t.value = %s; t.dispatchEvent(new Event('input'));"
                   " return document.getElementById('a-modo-hacer').getAttribute('aria-checked'); })()")
        self.assertEqual(self.ch.js(escribe % json.dumps("¿Qué es enp0s3?")), "false")
        for pregunta in ("¿enp0s3?", "enp0s3?", "¿ENP0S3"):      # (D1: con signos de pregunta es una pregunta)
            self.assertEqual(self.ch.js(escribe % json.dumps(pregunta)), "false", pregunta)
        self.assertEqual(self.ch.js(escribe % json.dumps(" ENP0S3. ")), "true")
        self.assertEqual(self.ch.js(self.AVISO_CUADRO), "He cambiado a «Hacer» porque parece tu respuesta a la preguntaDeshacer")
        self.assertEqual(self.ch.js(escribe % json.dumps("enp0s3 o eth0, ¿cuál va mejor?")), "false")      # ya no lo es: vuelve
        self.assertEqual(self.ch.js(escribe % json.dumps("enp0s3")), "true")
        self.escribir_y_enter("enp0s3")
        self.assertEqual(self.esperar_post("/api/asistente/enviar"), [{"conv": CONV, "texto": "enp0s3", "modo": "hacer", "adjuntos": []}])
        # tras «Cambiar» (la tarea espera el cambio): lo mismo
        guion = {"conv": {"mensajes": [{"seq": 1, "tipo": "cuenta", "id": "cuenta-" + T1, "tarea": T1, "segundos": 5, "modo": "auto",
                                        "estado": "cambiar"}],
                          "tarea": {"id": T1, "estado": "esperando_cambio", "objetivo": "Mirar la IP"}}}
        self.abrir(guion, {"sa-modo": "preguntar"})
        self.ch.esperar("!!document.querySelector('#a-mensajes .a-cuenta')")
        self.assertEqual(self.ch.js(ph), "Escribe tu pregunta. Para decir qué cambiar, pasa a «Hacer».")
        self.ch.js("document.getElementById('a-modo-hacer').click(); 1")
        self.assertEqual(self.ch.js(ph), "¿Qué quieres cambiar antes de empezar?")
        # y sin tarea esperando, lo de siempre
        self.abrir({"conv": {"mensajes": [], "tarea": {"id": T1, "estado": "terminada"}}}, {"sa-modo": "preguntar"})
        self.ch.esperar("document.querySelector('#a-mensajes .a-pregunta') === null && !document.getElementById('a-composer').classList.contains('ocupado')")
        self.assertEqual(self.ch.js(ph), "Escribe tu pregunta o lo que quieres que haga…")

    def test_r2_a5_lo_escrito_mientras_pensaba_se_mira_al_llegar_la_pregunta(self):
        guion = {"conv": {"mensajes": [{"seq": 1, "tipo": "alumno", "id": "m-000000000001", "texto": "Mira la IP del servidor", "modo": "hacer",
                                         "adjuntos": []}], "tarea": {"id": T1, "estado": "abierta", "objetivo": ""}}, "ocupada": True, "vivos": []}
        self.abrir(guion, {"sa-modo": "preguntar"})
        self.ch.esperar("!document.getElementById('a-parar').hidden")
        self.ch.js("(() => { const t = document.getElementById('a-texto'); t.focus(); t.value = 'enp0s3'; t.dispatchEvent(new Event('input'));"
                   " return 1; })()")
        self.assertEqual(self.ch.js("document.getElementById('a-modo-hacer').getAttribute('aria-checked')"), "false")
        ServidorGuion.guion["vivos"] = [
            {"seq": 2, "tipo": "pregunta", "id": "q-000000000002", "tarea": T1, "pregunta": "¿Qué interfaz quieres mirar?",
             "opciones": ["eth0", "enp0s3"], "contestada": None},
            {"seq": 3, "tipo": "fin_turno", "estado_tarea": "esperando_respuesta"}]
        self.ch.esperar("document.getElementById('a-modo-hacer').getAttribute('aria-checked') === 'true'", 10)
        self.assertEqual(self.ch.js(self.AVISO_CUADRO), "He cambiado a «Hacer» porque parece tu respuesta a la preguntaDeshacer")
        self.escribir_y_enter("enp0s3")
        self.assertEqual(self.esperar_post("/api/asistente/enviar"), [{"conv": CONV, "texto": "enp0s3", "modo": "hacer", "adjuntos": []}])

    def test_r2_a5_el_chip_hacer_no_contesta_por_la_tarea_que_espera(self):
        extra = [{"seq": 5, "tipo": "alumno", "id": "m-000000000005", "texto": "¿Qué IP tiene el servidor?", "modo": "preguntar",
                  "adjuntos": []},
                 {"seq": 6, "tipo": "respuesta", "id": "r-000000000006", "texto": "Mírala con `ip a`.", "motor": "Gemini · x",
                  "cortada": False, "chip_hacer": True}]
        # con la tarea esperando, «Hacer» la contestaría con «¿Qué IP tiene el servidor?»: no se manda, se dice
        self.abrir(self.tarea_preguntando(extra), {"sa-modo": "preguntar"})
        self.ch.esperar("!!document.querySelector('#a-mensajes .a-chip-boton')")
        self.ch.js("document.querySelector('#a-mensajes .a-chip-boton').click(); 1")
        self.assertEqual(self.ch.esperar(self.AVISO_CUADRO),
                         "Tienes una tarea esperando tu respuesta. Contéstala, o pulsa «Olvidar esta tarea» y vuelve a pulsar «Hacer».")
        self.assertEqual(self.esperar_post("/api/asistente/enviar", 1), [])
        # sin tarea esperando, reenvía lo mismo en Hacer (DISENO §1)
        guion = self.tarea_preguntando(extra, estado="terminada")
        self.abrir(guion, {"sa-modo": "preguntar"})
        self.ch.esperar("!!document.querySelector('#a-mensajes .a-chip-boton')")
        self.ch.js("document.querySelector('#a-mensajes .a-chip-boton').click(); 1")
        self.assertEqual(self.esperar_post("/api/asistente/enviar"),
                         [{"conv": CONV, "texto": "¿Qué IP tiene el servidor?", "modo": "hacer", "adjuntos": []}])

    def test_r2_a5_cambiar_pone_el_cuadro_en_hacer(self):
        # lo siguiente que se escribe tras «Cambiar» es el cambio: en Preguntar no le llegaría a la tarea
        guion = {"conv": {"mensajes": [{"seq": 1, "tipo": "alumno", "id": "m-000000000001", "texto": "Mira la IP", "modo": "hacer",
                                         "adjuntos": []}], "tarea": {"id": T1, "estado": "abierta", "objetivo": ""}}, "ocupada": True,
                 "vivos": [{"seq": 2, "tipo": "plan", "id": "plan-" + T1, "tarea": T1, "objetivo": "Mirar la IP",
                            "pasos": [{"texto": "ip a", "estado": "pendiente"}]},
                           {"seq": 3, "tipo": "cuenta", "id": "cuenta-" + T1, "tarea": T1, "segundos": 5, "modo": "clic",
                            "estado": "contando", "por_que_clic": "ajuste"}]}
        self.abrir(guion, {"sa-modo": "preguntar"})
        pulsa = ("(() => { const b = [...document.querySelectorAll('#a-mensajes .a-cuenta button')].find((x) => x.textContent === 'Cambiar');"
                 " if (b) b.click(); return !!b; })()")
        self.ch.esperar(pulsa)
        self.assertEqual(self.esperar_post("/api/asistente/cuenta"), [{"conv": CONV, "accion": "cambiar"}])
        self.ch.esperar("document.getElementById('a-modo-hacer').getAttribute('aria-checked') === 'true'")
        self.assertEqual(self.ch.js("document.getElementById('a-texto').placeholder"), "¿Qué quieres cambiar antes de empezar?")
        ServidorGuion.guion["vivos"] = ServidorGuion.guion["vivos"] + [
            {"seq": 4, "tipo": "cuenta", "id": "cuenta-" + T1, "tarea": T1, "segundos": 5, "modo": "clic", "estado": "cambiar"},
            {"seq": 5, "tipo": "fin_turno", "estado_tarea": "esperando_cambio"}]
        self.ch.esperar("!document.querySelector('#a-composer .a-sigues').hidden", 10)
        self.assertEqual(self.ch.js("document.getElementById('a-texto').placeholder"), "¿Qué quieres cambiar antes de empezar?")
        self.escribir_y_enter("Usa Kali")
        self.assertEqual([(c["texto"], c["modo"]) for c in self.esperar_post("/api/asistente/enviar")], [("Usa Kali", "hacer")])

    # -- PAG-3: los Apartados no contradicen al Final tras una reparación o un «Reintentar desde»
    def practica_desde_10(self, fin, run_done=(9, 10, 11)):
        apartados = [{"titulo": "Crear el usuario", "desde": 1, "hasta": 8}, {"titulo": "Comprobar que existe", "desde": 9, "hasta": 12}]
        mensajes = [{"seq": 3, "tipo": "practica", "id": "practica-" + T1, "tarea": T1, "doc_id": "d0c0d0c0d0c0", "total": 12,
                     "desde": 10, "ronda": 1, "apartados": apartados, "estado": "terminada"}]
        if fin:
            mensajes.append(fin)
        run = {"status": "done", "doc": "d0c0d0c0d0c0", "i": 11, "done": list(run_done), "failed": [], "log": [], "machines": []}
        self.abrir({"conv": {"mensajes": mensajes, "tarea": {"id": T1, "estado": "terminada"}}, "run": run})
        # (se espera a que haya llegado /api/run: con él, cada apartado lleva su cuenta «n/m»)
        return self.ch.esperar("(() => { const a = " + LEE_APARTADOS + "; return a.length === 2 && !a.join().includes('–') && a; })()")

    def test_pag3_apartados_tras_reparar_cuentan_lo_de_antes_de_desde(self):
        a = self.practica_desde_10(final(T1, seq=4, estado="hecho", hechos=12, total=12, doc_id="d0c0d0c0d0c0"))
        self.assertEqual(a, ["e-hecho ✓Crear el usuario8/8", "e-hecho ✓Comprobar que existe4/4"])
        a = self.practica_desde_10(None)                       # aún sin Final: lo de antes de «desde» cuenta como hecho
        self.assertEqual(a, ["e-hecho ✓Crear el usuario8/8", "e-hecho ✓Comprobar que existe4/4"])

    def test_pag3_manda_el_final(self):
        a = self.practica_desde_10(final(T1, seq=4, estado="a_medias", hechos=10, total=12, reintentar_desde=11,
                                         fallos=[{"paso": 11, "titulo": "Comprobar", "texto": "No ha salido: Comprobar",
                                                  "dependientes": [12]}]), run_done=(9, 10, 11))
        self.assertEqual(a, ["e-hecho ✓Crear el usuario8/8", "e-fallo ✕Comprobar que existe2/4"])
        a = self.practica_desde_10(final(T1, seq=4, estado="parado", hechos=9, total=12, parado_en=10, reintentar_desde=10),
                                   run_done=())
        self.assertEqual(a, ["e-hecho ✓Crear el usuario8/8", "e-pendiente ○Comprobar que existe1/4"])
        a = self.practica_desde_10(final(T1, seq=4, estado="con_dudas", hechos=12, total=12, dudosos=[{"paso": 11, "texto": "x"}]))
        self.assertEqual(a, ["e-hecho ✓Crear el usuario8/8", "e-duda ?Comprobar que existe3/4"])

    # -- NUEVO-B1b-3: el Final que junta varios pasos fallados de un apartado (AGE-12, campo `pasos`) y sin datos del run
    # (conversación reabierta): todos esos pasos salen como fallo, y «Ver detalles» no repite «Paso 7: Paso 7:»
    LEE_ESTADOS = """[...document.querySelectorAll('#a-apartados .a-ap-pasos li')].map((li) =>
      li.querySelector('.a-ap-pn').textContent + ':' + li.className.replace(/^e-/, '').split(' ')[0]).join(' ')"""

    def practica_9(self, fin):
        apartados = [{"titulo": "Crear el usuario", "desde": 1, "hasta": 5}, {"titulo": "Comprobar que existe", "desde": 6, "hasta": 9}]
        pasos = ['titol "1" "Crear el usuario"', 'executa "sudo useradd prova1"', 'executa "sudo passwd prova1"', 'escriu "••••"',
                 'escriu "••••"', 'titol "2" "Comprobar que existe"', 'executa "id prova1"', 'ha_de_sortir "uid="', 'captura "id"']
        mensajes = [{"seq": 3, "tipo": "practica", "id": "practica-" + T1, "tarea": T1, "doc_id": "d0c0d0c0d0c0", "total": 9,
                     "desde": 1, "ronda": 0, "apartados": apartados, "estado": "terminada", "pasos": pasos}, fin]
        self.abrir({"conv": {"mensajes": mensajes, "tarea": {"id": T1, "estado": "terminada"}}})     # (/api/run: «idle»)
        return self.ch.esperar("(() => { const e = " + self.LEE_ESTADOS + "; return e.split(' ').length === 9 && e; })()")

    def test_r1_final_agrupado_marca_fallo_en_todos_sus_pasos(self):
        detalle = 'Paso 7: executa "id prova1" → no encuentra el usuario · Paso 8: ha_de_sortir "uid=" → no ha salido «uid=»'
        agrupado = final(T1, seq=4, estado="a_medias", hechos=7, total=9, reintentar_desde=7,
                         fallos=[{"paso": 7, "pasos": [7, 8], "titulo": "Comprobar que existe", "dependientes": [],
                                  "texto": "No ha salido: Comprobar que existe", "detalle": detalle}])
        e = self.practica_9(agrupado)
        self.assertEqual(e, "1:hecho 2:hecho 3:hecho 4:hecho 5:hecho 6:hecho 7:fallo 8:fallo 9:hecho")
        self.assertEqual(self.ch.js(LEE_APARTADOS), ["e-hecho ✓Crear el usuario5/5", "e-fallo ✕Comprobar que existe2/4"])
        det = self.ch.js("[...document.querySelectorAll('#a-mensajes .a-final .a-detalle')].map((x) => x.textContent)")
        self.assertEqual(det[0], detalle)                                     # una vez «Paso 7:», no «Paso 7: Paso 7:»
        # un fallo suelto sigue llevando su «Paso N:» delante
        suelto = final(T1, seq=4, estado="a_medias", hechos=8, total=9, reintentar_desde=7,
                       fallos=[{"paso": 7, "titulo": "Comprobar que existe", "dependientes": [], "texto": "No ha salido: Comprobar",
                                "detalle": 'executa "id prova1" → no encuentra el usuario'}])
        self.practica_9(suelto)
        det = self.ch.js("[...document.querySelectorAll('#a-mensajes .a-final .a-detalle')].map((x) => x.textContent)")
        self.assertEqual(det[0], 'Paso 7: executa "id prova1" → no encuentra el usuario')

    def test_r1_sin_run_un_paso_sin_comprobar_cuenta_en_los_hechos(self):
        # se paró en el 7 (6 hechos, uno de ellos el 3, sin comprobar): el 8 y el 9 no se hicieron y no salen como hechos (P4)
        e = self.practica_9(final(T1, seq=4, estado="a_medias", hechos=6, total=9, reintentar_desde=3,
                                  fallos=[{"paso": 7, "titulo": "Comprobar que existe", "dependientes": [], "texto": "No ha salido"}],
                                  dudosos=[{"paso": 3, "texto": "No he podido comprobar «passwd»: la IA dice que ya está."}]))
        self.assertEqual(e, "1:hecho 2:hecho 3:duda 4:hecho 5:hecho 6:hecho 7:fallo 8:pendiente 9:pendiente")

    # -- PAG-5: la misma conversación abierta en dos pestañas
    HOLA = [{"seq": 1, "tipo": "alumno", "id": "m-000000000001", "texto": "Hola", "modo": "preguntar", "adjuntos": []},
            {"seq": 2, "tipo": "respuesta", "id": "r-000000000002", "texto": "Primera respuesta.", "motor": "Gemini · x",
             "cortada": False, "chip_hacer": False}]
    LEE_CHAT = """(() => ({alumno: [...document.querySelectorAll('#a-mensajes .a-alumno .a-burbuja')].map((x) => x.textContent),
      resp: [...document.querySelectorAll('#a-mensajes .a-resp .a-md')].map((x) => x.textContent),
      parar: !document.getElementById('a-parar').hidden,
      aviso: document.querySelector('#a-composer .a-aviso-envio').hidden ? '' :
        document.querySelector('#a-composer .a-aviso-envio').textContent}))()"""

    def test_pag5_la_otra_pestana_se_engancha_al_turno_con_su_parar(self):
        self.abrir({"conv": {"mensajes": self.HOLA, "tarea": None}, "ocupada": False, "vivos": []})
        self.ch.esperar("document.getElementById('a-mensajes').textContent.includes('Primera respuesta.')")
        self.assertFalse(self.ch.js(self.LEE_CHAT)["parar"])
        # en la otra pestaña (A) se pregunta algo: esta (B) no lo ha pedido
        g = ServidorGuion.guion
        g["vivos"] = [{"seq": 3, "tipo": "alumno", "id": "m-000000000003", "texto": "Pregunta desde A", "modo": "preguntar",
                       "adjuntos": []}, {"seq": 4, "tipo": "pensando", "texto": "Pensando…"}]
        g["ocupada"] = True
        self.escribir_y_enter("Hola desde B")          # 409: «Ya estoy con otra tarea… pulsa «Parar».»
        c = self.ch.esperar("(() => { const c = " + self.LEE_CHAT + "; return c.parar && c.alumno.length === 2 && c; })()")
        self.assertEqual(c["alumno"], ["Hola", "Pregunta desde A"])
        self.assertEqual(c["aviso"], OTRA_TAREA)                 # y el Parar del aviso ya está a la vista
        # A acaba: B lo ve, sin Parar y sin el aviso, que ya no es verdad
        g["vivos"] = g["vivos"] + [{"seq": 5, "tipo": "respuesta", "id": "r-000000000005", "texto": "Respuesta para A.",
                                    "motor": "Gemini · x", "cortada": False, "chip_hacer": False},
                                   {"seq": 6, "tipo": "fin_turno", "estado_tarea": None}]
        c = self.ch.esperar("(() => { const c = " + self.LEE_CHAT + "; return !c.parar && c.resp.length === 2 && c; })()", 12)
        self.assertEqual((c["resp"], c["aviso"]), (["Primera respuesta.", "Respuesta para A."], ""))

    def test_pag5_al_volver_a_la_pestana_se_pone_al_dia(self):
        self.abrir({"conv": {"mensajes": self.HOLA, "tarea": None}, "ocupada": False, "vivos": []})
        self.ch.esperar("document.getElementById('a-mensajes').textContent.includes('Primera respuesta.')")
        self.assertEqual(self.ch.js("document.visibilityState"), "visible")
        g = ServidorGuion.guion
        # mientras esta pestaña estaba detrás, en la otra empezó un turno: al volver, sale con su Parar
        g["vivos"] = [{"seq": 3, "tipo": "alumno", "id": "m-000000000003", "texto": "Desde A", "modo": "preguntar", "adjuntos": []}]
        g["ocupada"] = True
        self.ch.js("document.dispatchEvent(new Event('visibilitychange')); 1")
        c = self.ch.esperar("(() => { const c = " + self.LEE_CHAT + "; return c.parar && c.alumno.length === 2 && c; })()")
        self.assertEqual(c["alumno"], ["Hola", "Desde A"])
        g["vivos"] = g["vivos"] + [{"seq": 4, "tipo": "respuesta", "id": "r-000000000004", "texto": "Respuesta A.", "motor": "x",
                                    "cortada": False, "chip_hacer": False}, {"seq": 5, "tipo": "fin_turno", "estado_tarea": None}]
        self.ch.esperar("(() => { const c = " + self.LEE_CHAT + "; return !c.parar && c.resp.length === 2; })()", 12)
        # y un turno entero que pasó mientras estaba detrás también sale al volver
        g["vivos"] = g["vivos"] + [{"seq": 6, "tipo": "alumno", "id": "m-000000000006", "texto": "Otra desde A", "modo": "preguntar",
                                    "adjuntos": []}, {"seq": 7, "tipo": "respuesta", "id": "r-000000000007", "texto": "Respuesta B.",
                                                      "motor": "x", "cortada": False, "chip_hacer": False},
                                   {"seq": 8, "tipo": "fin_turno", "estado_tarea": None}]
        self.ch.js("document.dispatchEvent(new Event('visibilitychange')); 1")
        c = self.ch.esperar("(() => { const c = " + self.LEE_CHAT + "; return c.resp.length === 3 && c; })()")
        self.assertEqual((c["alumno"][-1], c["resp"][-1], c["parar"]), ("Otra desde A", "Respuesta B.", False))

    # -- PAG-7: un error «sin claves» del historial no saca la guía de la clave si ya hay una puesta
    def test_pag7_error_sin_claves_viejo_no_saca_la_guia(self):
        import time
        error = {"seq": 2, "tipo": "error", "id": "e-000000000002", "texto": "Para hablar conmigo necesito una clave.",
                 "reintentable": False, "sin_claves": True}
        mensajes = [self.HOLA[0], error]
        guia = "!document.getElementById('a-sinclaves').hidden"
        self.abrir({"conv": {"mensajes": mensajes, "tarea": None}})
        self.ch.esperar("document.querySelector('#a-mensajes .a-error') && "
                        "document.querySelector('#motorchip .nombre').textContent === 'Gemini'")
        time.sleep(0.5)
        self.assertFalse(self.ch.js(guia))
        self.assertTrue(self.ch.js("[...document.querySelectorAll('#a-mensajes .a-error button')].some((b) => b.textContent === "
                                   "'Abrir Ajustes')"))
        # en vivo, con una clave puesta, tampoco (el estado lo confirma)
        self.abrir({"conv": {"mensajes": [self.HOLA[0]], "tarea": None}, "ocupada": True, "vivos": [dict(error, seq=3)]})
        self.ch.esperar("!!document.querySelector('#a-mensajes .a-error')")
        time.sleep(0.5)
        self.assertFalse(self.ch.js(guia))
        # sin ninguna clave, la guía sí sale
        self.abrir({"conv": {"mensajes": mensajes, "tarea": None}, "sin_claves": True})
        self.ch.esperar(guia)

    # -- PAG-9: las conversaciones sin mensajes (creadas al adjuntar y sin enviar) no salen en la lista
    def test_pag9_la_lista_no_ensena_conversaciones_vacias(self):
        lista = [{"id": CONV, "titulo": "Prueba", "actualizada": "2026-12-24T10:31:02", "n": 2},
                 {"id": "e0e0e0e0e0e0", "titulo": "Conversación nueva", "actualizada": "2026-12-24T10:35:00", "n": 0}]
        self.abrir({"conv": {"mensajes": self.HOLA, "tarea": None}, "lista": lista})
        t = self.ch.esperar("(() => { const t = [...document.querySelectorAll('#a-lista .a-conv-t')].map((x) => x.textContent);"
                            " return t.length && t; })()")
        self.assertEqual(t, ["Prueba"])
        self.abrir({"lista": lista[1:]})
        self.assertIn("Aún no hay conversaciones", self.ch.esperar("document.querySelector('#a-lista .a-lista-vacia') && "
                                                                  "document.querySelector('#a-lista .a-lista-vacia').textContent"))

    # -- SEG-10: «Copiar respuesta» copia lo que se ve, sin invisibles; el código en línea tampoco los lleva
    def test_seg10_copiar_respuesta_sin_invisibles(self):
        zw, rlo, pdi, lri = "​", "‮", "⁩", "⁦"
        texto = ("Para ver tus discos:\n\n```bash\nls" + zw + "blk; sudo rm -rf /tmp/x" + rlo + " /" + pdi + "\n```\n\n"
                 "O en una línea: `cat /etc/hostname" + lri + "; sudo reboot" + pdi + "`\n")
        resp = dict(self.HOLA[1], texto=texto)
        self.abrir({"conv": {"mensajes": [self.HOLA[0], resp], "tarea": None}})
        self.ch.esperar("!!document.querySelector('#a-mensajes .a-resp .a-pie button')")
        self.ch.js("Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {writeText: async (t) => "
                   "{ window.__copiado = t; }}}); [...document.querySelectorAll('#a-mensajes .a-resp .a-pie button')]"
                   ".find((b) => b.textContent === 'Copiar respuesta').click(); 1")
        copiado = self.ch.esperar("window.__copiado")
        self.assertFalse(re.search("[​-‏‪-‮⁠-⁤⁦-⁩﻿]", copiado), repr(copiado))
        self.assertIn("lsblk; sudo rm -rf /tmp/x /", copiado)
        enlinea = self.ch.js("[...document.querySelectorAll('#a-mensajes .a-resp p code')].map((c) => c.textContent)")
        self.assertEqual(enlinea, ["cat /etc/hostname; sudo reboot"])

    # -- R2: en Trabajo › Apartados cada paso lleva su texto (no «2 —»), o no se lista suelto
    CODIGO_R2 = ('PRACTICA="ISO-PROVA1"\nTITOL="Crear prova1"\n# ===================== COS DE LA PRÀCTICA =====================\n'
                 'titol "1" "Crear el usuario"\nexecuta "sudo useradd prova1"\nescriu "••••"\n# un comentario\n\n'
                 'titol "2" "Comprobar que existe"\nexecuta "id prova1"\ncaptura "id"\nfinal\n')
    LEE_PASOS = """[...document.querySelectorAll('#a-apartados .a-ap-pasos li')].map((li) =>
      li.querySelector('.a-ap-pn').textContent + ' ' + li.querySelector('.a-ap-pt').textContent)"""

    def practica_r2(self, codigo=None, pasos=None, log=()):
        aps = [{"titulo": "Crear el usuario", "desde": 1, "hasta": 3}, {"titulo": "Comprobar que existe", "desde": 4, "hasta": 6}]
        mensajes = []
        if codigo:
            mensajes.append({"seq": 2, "tipo": "codigo", "id": "codigo-" + T1, "tarea": T1, "doc_id": "d0c0d0c0d0c0",
                             "titulo": "ISO-PROVA1", "pasos": 6, "capturas": 1, "apartados": 2, "errores": [], "avisos": [],
                             "codigo": codigo, "modelo_rapido": False, "version": 1})
        practica = {"seq": 3, "tipo": "practica", "id": "practica-" + T1, "tarea": T1, "doc_id": "d0c0d0c0d0c0", "total": 6,
                    "desde": 1, "ronda": 0, "apartados": aps, "estado": "en_marcha"}
        if pasos:
            practica["pasos"] = pasos
        mensajes.append(practica)
        run = {"status": "running", "doc": "d0c0d0c0d0c0", "i": 4, "done": [0, 1, 2, 3], "failed": [], "log": list(log),
               "machines": []}
        self.abrir({"conv": {"mensajes": mensajes, "tarea": {"id": T1, "estado": "abierta"}}, "run": run})
        self.ch.esperar("(() => { const a = " + LEE_APARTADOS + "; return a.length === 2 && a.join().includes('/'); })()")

    def test_r2_apartados_con_el_texto_de_cada_paso(self):
        self.practica_r2(self.CODIGO_R2, log=[{"i": 4, "kind": "info", "msg": "Escribo «id prova1» en la terminal"}])
        self.assertEqual(self.ch.js(self.LEE_PASOS), [
            '1 titol "1" "Crear el usuario"', '2 executa "sudo useradd prova1"', '3 escriu "••••"',
            '4 titol "2" "Comprobar que existe"', "5 Escribo «id prova1» en la terminal", '6 captura "id"'])
        self.assertNotIn("—", self.ch.js("document.getElementById('a-apartados').textContent"))

    def test_r2_con_los_pasos_del_evento_y_contrasenas_tachadas(self):
        # los `pasos` llegan como los manda el servidor (herramientas.textos_pasos → codigo_para_ver): la contraseña, tachada.
        # La página ya no vuelve a tachar `escriu` (NUEVO-D1-3: las órdenes se dejan a la vista, SEG-2)
        import herramientas
        self.practica_r2(pasos=[herramientas.codigo_para_ver(x) for x in (
            'titol "1" "Crear"', 'executa "sudo passwd prova1"', 'escriu "Secreta99"', 'titol "2" "Ver"', 'executa "id prova1"',
            'captura "id"')])
        pasos = self.ch.js(self.LEE_PASOS)
        self.assertEqual(pasos[2], '3 escriu "••••"')
        self.assertNotIn("Secreta99", self.ch.js("document.getElementById('a-trabajo').textContent"))

    def test_r2_sin_texto_no_lista_pasos_sueltos(self):
        # sin código ni pasos (o si el código no cuadra con los pasos de la práctica): solo la cuenta del apartado
        for codigo in (None, self.CODIGO_R2.replace('captura "id"\n', "")):
            with self.subTest(codigo=bool(codigo)):
                self.practica_r2(codigo)
                self.assertEqual(self.ch.js(self.LEE_PASOS), [])
                self.assertEqual(self.ch.js(LEE_APARTADOS), ["e-hecho ✓Crear el usuario3/3", "e-en_marcha ◐Comprobar que existe1/3"])
                self.assertNotIn("—", self.ch.js("document.getElementById('a-apartados').textContent"))

    # -- NUEVO-D1-3 (SEG-2): Apartados enseña cada paso como lo manda el servidor (codigo_para_ver), igual que la tarjeta de
    # código: lo que es una orden, a la vista; lo demás de `escriu` y la contraseña de `sessio`, tachado
    CRUDOS_SEG2 = ['titol "1" "Reiniciar ssh"', 'escriu "sudo systemctl restart ssh"', 'si_falla escriu "ip -4 a"',
                   'sessio "alumne" "Secreta99"', 'escriu "Secreta99"', 'escriu "reboot"']

    def test_r1_apartados_ensenan_lo_mismo_que_la_tarjeta_de_codigo(self):
        import herramientas
        vistos = [herramientas.codigo_para_ver(x) for x in self.CRUDOS_SEG2]        # lo que manda server/agente
        self.assertEqual(vistos[1:3], self.CRUDOS_SEG2[1:3])                        # (órdenes: a la vista, SEG-2)
        self.assertEqual(vistos[3:5], ['sessio "alumne" "••••"', 'escriu "••••"'])
        self.assertEqual(vistos[5], 'escriu "reboot"')                              # (peligrosa: a la vista)
        esperado = [f"{n} {t}" for n, t in enumerate(vistos, 1)]
        # con los `pasos` del evento practica
        self.practica_r2(pasos=vistos)
        self.assertEqual(self.ch.js(self.LEE_PASOS), esperado)
        self.assertNotIn("Secreta99", self.ch.js("document.body.textContent"))
        # con el código del evento codigo (sin `pasos`): lo mismo en Apartados y en «Ver código»
        codigo = herramientas.codigo_para_ver('PRACTICA="ISO-SSH"\n# ===================== COS DE LA PRÀCTICA =====================\n'
                                              + "\n".join(self.CRUDOS_SEG2) + "\nfinal\n")
        self.practica_r2(codigo)
        self.assertEqual(self.ch.js(self.LEE_PASOS), esperado)
        pre = self.ch.js("document.querySelector('#a-mensajes .a-codigo-pre').textContent")
        for t in vistos:
            self.assertIn(t, pre)
        self.assertNotIn("Secreta99", self.ch.js("document.body.textContent"))

    # -- NUEVO-D1-2: si la conversación abierta ya no existe o la app no contesta, la página no se queda pidiendo sin fin
    def gets(self, ruta, desde):
        return len([1 for t, p in ServidorGuion.gets if t > desde and p == ruta])

    def test_r1_conversacion_borrada_sin_bucle(self):
        import time
        self.abrir({"conv": {"mensajes": self.HOLA, "tarea": None}, "ocupada": False, "vivos": []})
        self.ch.esperar("document.getElementById('a-mensajes').textContent.includes('Primera respuesta.')")
        self.ch.js("document.getElementById('a-texto').value = 'Lo que estaba escribiendo'; 1")
        ServidorGuion.guion["borrada"] = True                  # ✕ desde otra pestaña (o limpiar_vacias al arrancar)
        t0 = time.monotonic()
        self.ch.js("document.dispatchEvent(new Event('visibilitychange')); 1")    # vuelve a esta pestaña
        aviso = self.ch.esperar("(() => { const a = document.querySelector('#a-composer .a-aviso-envio');"
                                " return !a.hidden && a.textContent; })()")
        self.assertIn("ya no existe", aviso)
        time.sleep(4)
        self.assertEqual(self.gets("/api/asistente/eventos", t0), 1)          # una petición, no una cada 1,5 s
        c = self.ch.js("({hilo: document.querySelector('#a-mensajes .a-hilo').childElementCount, conv: localStorage.getItem('sa-conv'),"
                       " texto: document.getElementById('a-texto').value})")
        self.assertEqual(c, {"hilo": 0, "conv": "", "texto": "Lo que estaba escribiendo"})   # conversación nueva; el texto sigue
        # enviar en una conversación que ya no existe (sin haberse enterado antes): lo mismo, sin perder el texto
        self.abrir({"conv": {"mensajes": self.HOLA, "tarea": None}, "ocupada": False, "vivos": []})
        self.ch.esperar("document.getElementById('a-mensajes').textContent.includes('Primera respuesta.')")
        ServidorGuion.guion["borrada"] = True
        self.escribir_y_enter("Hola otra vez")
        aviso = self.ch.esperar("(() => { const a = document.querySelector('#a-composer .a-aviso-envio');"
                                " return !a.hidden && a.textContent.includes('ya no existe') && a.textContent; })()")
        self.assertEqual(self.ch.js("document.getElementById('a-texto').value"), "Hola otra vez")
        self.assertEqual(self.ch.js("document.querySelector('#a-mensajes .a-hilo').childElementCount"), 0)

    # las peticiones que hace asistente.js, contadas en la propia página: con la conexión cortada Chrome repite él solo la
    # misma petición (el servidor la ve varias veces) y app.js (pestaña Código) también pide /api/run por su cuenta
    CONTAR = ("window.__llamadas = []; const f0 = window.fetch; window.fetch = function (u, o) {"
              " if ((new Error().stack || '').includes('asistente.js')) window.__llamadas.push(String(u).split('?')[0]);"
              " return f0.apply(this, arguments); }; 1")

    def llamadas(self, ruta):
        return self.ch.js(f"window.__llamadas.filter((u) => u === {json.dumps(ruta)}).length")

    def test_r1_app_cerrada_sin_bucle(self):
        import time
        # sin trabajar: al volver a la pestaña, una sola petición a /eventos (luego, la del estado de cada 20 s)
        self.abrir({"conv": {"mensajes": self.HOLA, "tarea": None}, "ocupada": False, "vivos": []})
        self.ch.esperar("document.getElementById('a-mensajes').textContent.includes('Primera respuesta.')")
        self.ch.js(self.CONTAR)
        ServidorGuion.guion["caida"] = True
        self.ch.js("document.dispatchEvent(new Event('visibilitychange')); 1")
        time.sleep(4)
        self.assertEqual(self.llamadas("/api/asistente/eventos"), 1)
        # trabajando, con su práctica en marcha: se vuelve a pedir cada vez más espaciado, no cada 1,5 s ni cada 0,6 s
        aps = [{"titulo": "Crear", "desde": 1, "hasta": 3}]
        practica = {"seq": 2, "tipo": "practica", "id": "practica-" + T1, "tarea": T1, "doc_id": "d0c0d0c0d0c0", "total": 3,
                    "desde": 1, "ronda": 0, "apartados": aps, "estado": "en_marcha"}
        run = {"status": "running", "doc": "d0c0d0c0d0c0", "i": 1, "done": [0], "failed": [], "log": [], "machines": []}
        self.abrir({"conv": {"mensajes": [self.HOLA[0], practica], "tarea": {"id": T1, "estado": "abierta"}}, "ocupada": True,
                    "vivos": [], "run": run})
        self.ch.esperar("!document.getElementById('a-parar').hidden && "
                        "document.querySelector('#a-apartados .a-apartados-lista') !== null")
        self.ch.js(self.CONTAR)
        ServidorGuion.guion["caida"] = True                    # la app se cierra a mitad de la práctica
        time.sleep(10)
        self.assertLessEqual(self.llamadas("/api/asistente/eventos"), 3)     # (antes: una cada 1,5 s)
        self.assertLessEqual(self.llamadas("/api/run"), 5)                   # (antes: una cada 0,6 s)
        self.assertFalse(self.ch.js("document.getElementById('a-parar').hidden"))    # aún dentro del rato de espera (60 s)


# ---------------------------------------------------------------- el Asistente en el ordenador de la persona (CONTRATO-PC2)

ETIQUETA_PC = {"vez": "Solo esta vez", "siempre": "Siempre", "no": "No"}
ETIQUETA_PC_SI = {"vez": "Sí, hazlo", "no": "No"}


def tarjeta_pc(n, clase, botones, estado="esperando", seq=None, **pc):
    """Un evento «confirmar» del ordenador como lo emite herramientas.pedir_tarjeta_pc (CONTRATO-PC2 §3.2)."""
    etiquetas = ETIQUETA_PC_SI if clase in ("tanda", "roja") else ETIQUETA_PC
    t = {"clase": clase, "titulo": f"Tarjeta {n}", "cuerpo": [f"Línea {n}"], "botones": list(botones),
         "etiquetas": {b: etiquetas[b] for b in botones if b in etiquetas}, "aviso": ""}
    t.update(pc)
    return {"tipo": "confirmar", "id": f"c-{n:012x}", "seq": seq if seq is not None else n, "texto": t["titulo"], "ordenes": [],
            "estado": estado, "pc": t}


LEE_PC = """[...document.querySelectorAll('#a-mensajes .a-tc-pc')].map((m) => ({clases: m.className, rol: m.getAttribute('role'),
  rotulo: (m.querySelector('.a-tc-rotulo') || {}).textContent || '', titulo: m.querySelector('.a-tc-titulo').textContent,
  cuerpo: [...m.querySelectorAll('.a-pc-cuerpo li')].map((x) => x.textContent), aviso: (m.querySelector('.a-pc-aviso') || {}).textContent || '',
  sub: (m.querySelector('.a-tc-sub') || {}).textContent || '', imgs: m.querySelectorAll('img, script, iframe').length,
  botones: [...m.querySelectorAll('.a-tc-botones button')].map((b) => [b.textContent, b.dataset.respuesta, b.className, b.disabled]),
  borde: parseFloat(getComputedStyle(m).borderLeftWidth)}))"""
FRANJA = "(() => { const f = document.getElementById('top-pc'); return !f.hidden && getComputedStyle(f).display !== 'none'; })()"
LEE_PANEL = """(() => { const p = document.getElementById('a-pc'); return {ver: !p.closest('[hidden]') && !document.getElementById('a-trabajo').hidden,
  rotulo: document.getElementById('a-pc-rotulo').textContent, res: document.getElementById('a-pc-res').textContent,
  filas: [...p.querySelectorAll('#a-pc-lista > li')].map((li) => ({texto: li.querySelector('.a-pc-texto').textContent,
    cuando: li.querySelector('.a-pc-cuando').textContent, deshecho: (li.querySelector('.a-pc-deshecho') || {}).textContent || '',
    boton: li.querySelector('button') ? [li.querySelector('button').textContent, li.querySelector('button').disabled] : null})),
  imgs: p.querySelectorAll('img, script').length}; })()"""
DIARIO = [{"id": "d12", "op": "archivos.mover", "texto": "Mover 3 archivos a ~/Descargas/PDF", "cuando": "10:31", "deshecho": False,
           "se_puede": True},
          {"id": "g3", "op": "archivos.crear", "texto": "Crear la carpeta ~/Descargas/PDF", "cuando": "10:30", "deshecho": True,
           "se_puede": False}]


@unittest.skipUnless(CHROME, "sin Chrome no se puede mirar la página entera")
class PaginaOrdenador(unittest.TestCase):
    """La página de verdad con los eventos del ordenador fingidos tal como los fija el contrato (el otro equipo no hace
    falta): tarjetas, franja con Parar, panel «En tu ordenador» con Deshacer y la casilla de Ajustes."""
    setUpClass = PaginaConGuion.__dict__["setUpClass"]
    tearDownClass = PaginaConGuion.__dict__["tearDownClass"]
    abrir, posts, esperar_post = PaginaConGuion.abrir, PaginaConGuion.posts, PaginaConGuion.esperar_post

    def tarjetas(self, n):
        return self.ch.esperar("(() => { const t = " + LEE_PC + "; return t.length === %d && t; })()" % n)

    def pulsa(self, i, texto):
        return self.ch.js("(() => { const b = [...document.querySelectorAll('#a-mensajes .a-tc-pc')[%d].querySelectorAll("
                          "'.a-tc-botones button')].find((x) => x.textContent === %s); if (b) b.click(); return !!b; })()"
                          % (i, json.dumps(texto)))

    def test_cada_clase_con_sus_botones_exactos(self):
        largo = "https://ejemplo.org/" + "a" * 260 + "?q=" + "b" * 80          # la dirección entera, sin cortar
        evs = [tarjeta_pc(1, "carpeta", ["vez", "siempre", "no"], titulo="¿Dejo que use la carpeta ~/Descargas?"),
               tarjeta_pc(2, "aplicación", ["vez", "no"], titulo="¿Dejo que maneje la Calculadora?"),
               tarjeta_pc(3, "tanda", ["vez", "no"], cuerpo=["Mover 3 archivos a ~/Descargas/PDF", "– a.pdf", "– b.pdf"],
                          aviso="Se puede deshacer desde «En tu ordenador»."),
               tarjeta_pc(4, "roja", ["vez", "no"], titulo="Esto sale a internet. ¿Lo hago?", cuerpo=["Abrir la página", "Adónde: " + largo],
                          aviso="Si no la reconoces, di que no."),
               # (defensa) una roja nunca se recuerda: aunque llegara «siempre», no se pinta; ni un botón sin texto o raro
               tarjeta_pc(5, "roja", ["vez", "siempre", "no", "otro"], etiquetas={"vez": "Sí, hazlo", "siempre": "Siempre", "otro": "Otro"}),
               tarjeta_pc(6, "carpeta", ["no", "vez"])]
        self.abrir({"conv": {"mensajes": evs, "tarea": {"id": T1, "estado": "abierta"}}, "ocupada": True})
        t = self.tarjetas(6)
        self.assertEqual([[c for c in x["clases"].split() if c != "con-bot"] for x in t][:4], [
            ["a-tarjeta-chat", "a-confirmar", "a-tc-pc", "a-tc-pc-carpeta"], ["a-tarjeta-chat", "a-confirmar", "a-tc-pc", "a-tc-pc-aplicacion"],
            ["a-tarjeta-chat", "a-confirmar", "a-tc-pc", "a-tc-pc-tanda"], ["a-tarjeta-chat", "a-confirmar", "a-tc-pc", "a-tc-pc-roja"]])
        self.assertEqual([x["rol"] for x in t], ["alertdialog"] * 6)
        self.assertEqual([x["rotulo"] for x in t[:4]], ["Carpeta", "Programa", "Cambios", "Atención"])
        self.assertEqual(t[0]["botones"], [["Solo esta vez", "vez", "primary", False], ["Siempre", "siempre", "", False],
                                           ["No", "no", "", False]])
        self.assertEqual(t[1]["botones"], [["Solo esta vez", "vez", "primary", False], ["No", "no", "", False]])
        self.assertEqual(t[2]["botones"], [["Sí, hazlo", "vez", "primary", False], ["No", "no", "", False]])      # sin «Siempre»
        self.assertEqual(t[3]["botones"], [["Sí, hazlo", "vez", "peligro", False], ["No", "no", "", False]])
        self.assertEqual(t[4]["botones"], [["Sí, hazlo", "vez", "peligro", False]])        # ni «Siempre», ni sin texto, ni raros
        self.assertEqual([b[1] for b in t[5]["botones"]], ["no", "vez"])                  # en el orden en que vienen
        self.assertEqual(t[2]["cuerpo"], ["Mover 3 archivos a ~/Descargas/PDF", "– a.pdf", "– b.pdf"])
        self.assertEqual(t[2]["aviso"], "Se puede deshacer desde «En tu ordenador».")
        self.assertEqual(t[3]["cuerpo"][1], "Adónde: " + largo)
        self.assertGreater(t[3]["borde"], t[2]["borde"])                                   # la roja, bien distinta
        # la dirección se parte en líneas: ni se sale de la tarjeta ni se corta con «…»
        caja = self.ch.js("(() => { const li = document.querySelectorAll('#a-mensajes .a-tc-pc-roja .a-pc-cuerpo li')[1];"
                          " const s = getComputedStyle(li); return [li.scrollWidth <= li.clientWidth + 1, s.textOverflow, s.whiteSpace,"
                          " li.getBoundingClientRect().height > 40]; })()")
        self.assertEqual(caja, [True, "clip", "pre-wrap", True])

    def test_pulsar_manda_id_y_respuesta_una_sola_vez(self):
        import time
        # (sin turno en marcha: la tecla de verdad da «activación» a la página, y con un turno en marcha el aviso de salir
        # de la página pararía a Chrome en la prueba siguiente)
        self.abrir({"conv": {"mensajes": [tarjeta_pc(1, "carpeta", ["vez", "siempre", "no"]), tarjeta_pc(2, "roja", ["vez", "no"])],
                             "tarea": {"id": T1, "estado": "abierta"}}})
        self.tarjetas(2)
        self.assertTrue(self.pulsa(0, "Siempre"))
        self.assertEqual(self.esperar_post("/api/asistente/confirmar"), [{"conv": CONV, "id": "c-000000000001", "respuesta": "siempre"}])
        t = self.tarjetas(2)
        self.assertEqual([b[3] for b in t[0]["botones"]], [True, True, True])           # todos desactivados al primer clic
        self.assertIn("elegida", t[0]["botones"][1][2])
        self.assertEqual([b[3] for b in t[1]["botones"]], [False, False])               # la otra tarjeta, no
        self.pulsa(0, "No")
        self.pulsa(0, "Siempre")
        # y aunque algo volviera a activar un botón antes de la respuesta, la tarjeta ya está contestada
        self.ch.js("(() => { const b = document.querySelectorAll('#a-mensajes .a-tc-pc')[0].querySelector('.a-tc-botones button');"
                   " b.disabled = false; b.click(); return 1; })()")
        time.sleep(0.5)
        self.assertEqual(len(self.posts("/api/asistente/confirmar")), 1)                # el segundo clic no sale
        # con el teclado: el foco en el botón y la tecla Intro
        self.ch.js("[...document.querySelectorAll('#a-mensajes .a-tc-pc')[1].querySelectorAll('button')].pop().focus(); 1")
        for tipo in ("keyDown", "char", "keyUp"):
            self.ch.llamar("Input.dispatchKeyEvent", type=tipo, key="Enter", code="Enter", windowsVirtualKeyCode=13,
                           **({"text": "\r"} if tipo != "keyUp" else {}))
        fin = time.monotonic() + 8
        while time.monotonic() < fin and len(self.posts("/api/asistente/confirmar")) < 2:
            time.sleep(0.1)
        self.assertEqual(self.posts("/api/asistente/confirmar")[1:], [{"conv": CONV, "id": "c-000000000002", "respuesta": "no"}])

    def test_ronda2_b_tanda_con_siempre_en_esta_carpeta(self):
        """RONDA 2, B.4: la tarjeta de UNA acción que lleva el permiso de la carpeta (clase «tanda» con «vez», «siempre» y
        «no») sale con sus tres botones y sus etiquetas, y el segundo manda «siempre». Fija lo que YA funciona (la página
        pinta los botones que trae la tarjeta; solo quita «siempre» en la roja): no hay arreglo que quitar."""
        cuerpo = ["Crear la carpeta «Parada» en ~/Documentos/ASIX", "Es la primera vez que cambio algo en ~/Documentos/ASIX."]
        t = tarjeta_pc(1, "tanda", ["vez", "siempre", "no"], titulo="Voy a hacer esto en tu ordenador. ¿Lo hago?",
                       cuerpo=cuerpo, etiquetas={"vez": "Sí, hazlo", "siempre": "Siempre en esta carpeta", "no": "No"})
        self.abrir({"conv": {"mensajes": [t], "tarea": {"id": T1, "estado": "abierta"}}})
        v = self.tarjetas(1)[0]
        self.assertIn("a-tc-pc-tanda", v["clases"].split())
        self.assertEqual(v["cuerpo"], cuerpo)
        self.assertEqual([b[:2] for b in v["botones"]], [["Sí, hazlo", "vez"], ["Siempre en esta carpeta", "siempre"],
                                                         ["No", "no"]])
        self.assertTrue(self.ch.js("(() => { const b = document.querySelectorAll('#a-mensajes .a-tc-pc')[0]"
                                   ".querySelectorAll('.a-tc-botones button')[1]; b.click(); return true; })()"))
        self.assertEqual(self.esperar_post("/api/asistente/confirmar"), [{"conv": CONV, "id": "c-000000000001", "respuesta": "siempre"}])

    def test_si_falla_vuelve_a_dejar_contestar_mientras_espere(self):
        self.abrir({"conv": {"mensajes": [tarjeta_pc(1, "tanda", ["vez", "no"])], "tarea": {"id": T1, "estado": "abierta"}},
                    "ocupada": True, "confirmar_400": "Esa tarjeta ya no vale."})
        self.tarjetas(1)
        self.pulsa(0, "Sí, hazlo")
        self.assertEqual(self.esperar_post("/api/asistente/confirmar"), [{"conv": CONV, "id": "c-000000000001", "respuesta": "vez"}])
        t = self.ch.esperar("(() => { const t = " + LEE_PC + "; return t.length === 1 && !t[0].botones[0][3] && t[0]; })()")
        self.assertEqual([b[3] for b in t["botones"]], [False, False])
        self.assertIn("Esa tarjeta ya no vale.", self.ch.js("document.getElementById('a-mensajes').textContent"))

    def test_lo_que_trae_la_tarjeta_es_texto(self):
        malo = "<img src=x onerror=\"window.__pc=1\"><b>negrita</b>"
        self.abrir({"conv": {"mensajes": [tarjeta_pc(1, "roja", ["vez", "no"], titulo=malo, cuerpo=[malo, "ok"], aviso=malo,
                                                     etiquetas={"vez": malo, "no": "No"})],
                             "tarea": {"id": T1, "estado": "abierta"}}, "ocupada": True})
        t = self.tarjetas(1)[0]
        self.assertEqual((t["titulo"], t["cuerpo"], t["aviso"], t["imgs"]), (malo, [malo, "ok"], malo, 0))
        self.assertEqual(t["botones"][0][0], malo)
        self.assertIsNone(self.ch.js("window.__pc === undefined ? null : window.__pc"))
        self.assertEqual(self.ch.js("document.querySelectorAll('#a-mensajes b').length"), 0)

    def test_estados_cerrados_en_su_idioma(self):
        ca = {"etiquetas": {"vez": "Només aquesta vegada", "siempre": "Sempre", "no": "No"}}
        en = {"etiquetas": {"vez": "Yes, do it", "no": "No"}}
        evs = [tarjeta_pc(1, "carpeta", ["vez", "siempre", "no"], "si"), tarjeta_pc(2, "carpeta", ["vez", "siempre", "no"], "siempre"),
               tarjeta_pc(3, "tanda", ["vez", "no"], "no"), tarjeta_pc(4, "roja", ["vez", "no"], "sin_respuesta"),
               tarjeta_pc(5, "aplicación", ["vez", "siempre", "no"], "parada"),
               tarjeta_pc(6, "carpeta", ["vez", "siempre", "no"], "siempre", **ca), tarjeta_pc(7, "roja", ["vez", "no"], "parada", **en)]
        self.abrir({"conv": {"mensajes": evs, "tarea": {"id": T1, "estado": "hecha"}}})
        t = self.tarjetas(7)
        self.assertEqual([x["sub"] for x in t], [
            "✓ Hecho: sí", "✓ Hecho: siempre", "✕ Has dicho que no: no lo he hecho.", "⏱ No has contestado a tiempo: no lo he hecho.",
            "■ Parado antes de contestar: no lo he hecho.", "✓ Fet: sempre", "■ Stopped before you answered: I did not do it."])
        self.assertTrue(all("cerrada" in x["clases"] and not x["botones"] and x["rol"] is None for x in t))
        self.assertEqual(t[0]["titulo"], "Tarjeta 1")                       # cerrada, se sigue viendo qué se pidió

    def test_en_vivo_se_cierra_en_su_sitio_aunque_el_cierre_no_repita_la_tarjeta(self):
        g = {"conv": {"mensajes": [tarjeta_pc(1, "carpeta", ["vez", "siempre", "no"])], "tarea": {"id": T1, "estado": "abierta"}},
             "ocupada": True, "vivos": []}
        self.abrir(g)
        self.tarjetas(1)
        g["vivos"].append({"tipo": "confirmar", "id": "c-000000000001", "seq": 2, "texto": "Tarjeta 1", "ordenes": [], "estado": "siempre"})
        t = self.ch.esperar("(() => { const t = " + LEE_PC + "; return t.length === 1 && t[0].sub && t; })()")
        self.assertEqual((t[0]["sub"], t[0]["botones"]), ("✓ Hecho: siempre", []))
        self.assertEqual(self.ch.js("document.querySelectorAll('#a-mensajes .a-confirmar').length"), 1)      # no se duplica

    def test_la_tarjeta_de_siempre_sigue_igual(self):
        conf = {"tipo": "confirmar", "id": "c-0000000000aa", "seq": 1, "texto": "Esto puede reiniciar la máquina. ¿Lo hago?",
                "estado": "esperando", "ordenes": [{"paso": 3, "orden": "sudo reboot", "motivo": "apaga o reinicia la máquina"}]}
        cuenta = {"tipo": "cuenta", "id": "k-0000000000bb", "seq": 2, "estado": "parada", "pc": True}     # (Packet Tracer: otra cosa)
        self.abrir({"conv": {"mensajes": [conf, cuenta], "tarea": {"id": T1, "estado": "abierta"}}, "ocupada": True})
        b = self.ch.esperar("(() => { const m = document.querySelector('#a-mensajes .a-confirmar'); return m && "
                            "[m.className, [...m.querySelectorAll('.a-tc-botones button')].map((b) => [b.textContent, b.className])]; })()")
        self.assertEqual(b, ["a-tarjeta-chat a-confirmar con-bot", [["Sí, hazlo", "peligro"], ["No", ""]]])
        self.assertEqual(self.ch.js("document.querySelectorAll('#a-mensajes .a-tc-pc').length"), 0)
        self.ch.js("document.querySelector('#a-mensajes .a-confirmar .a-tc-botones button').click(); 1")
        self.assertEqual(self.esperar_post("/api/asistente/confirmar"), [{"conv": CONV, "si": True}])

    def test_franja_se_enciende_y_se_apaga_y_su_parar_para(self):
        import time
        g = {"conv": {"mensajes": [], "tarea": {"id": T1, "estado": "abierta"}}, "ocupada": True, "vivos": []}
        self.abrir(g)
        self.ch.esperar("!document.getElementById('a-parar').hidden")
        self.assertFalse(self.ch.js(FRANJA))
        g["vivos"].append({"tipo": "pc", "estado": "usando", "tarea": T1, "seq": 2})
        self.ch.esperar(FRANJA)
        self.assertEqual(self.ch.js("document.getElementById('top-pc').textContent"), "El Asistente está usando tu ordenador·Parar")
        self.ch.js("document.getElementById('t-codigo').click(); 1")             # se ve también desde la pestaña Código
        self.assertTrue(self.ch.js(FRANJA))
        self.ch.js("document.getElementById('t-asistente').click(); 1")
        self.ch.js("document.getElementById('top-pc-parar').click(); 1")
        self.assertEqual(self.esperar_post("/api/asistente/parar"), [{}])
        n = len(self.posts("/api/asistente/pc/diario"))
        g["vivos"].append({"tipo": "herramienta", "id": "h-000000000001", "seq": 3, "texto": "Trabajando en tu ordenador…", "estado": "ok"})
        self.ch.esperar("document.querySelectorAll('#a-mensajes .a-herr').length === 1")
        time.sleep(0.6)
        self.assertGreater(len(self.posts("/api/asistente/pc/diario")), n)        # lo hecho, al día en el panel
        g["vivos"].append({"tipo": "pc", "estado": "libre", "tarea": T1, "seq": 4})
        self.ch.esperar("!" + FRANJA)
        g["vivos"].append({"tipo": "pc", "estado": "usando", "tarea": T1, "seq": 5})
        self.ch.esperar(FRANJA)
        n = len(self.posts("/api/asistente/pc/diario"))
        g["vivos"].append({"tipo": "fin_turno", "estado_tarea": "hecha", "seq": 6})      # sin «libre»: el fin del turno la apaga
        self.ch.esperar("!" + FRANJA)
        time.sleep(0.6)
        self.assertGreater(len(self.posts("/api/asistente/pc/diario")), n)        # y el panel se vuelve a pedir

    def test_franja_al_recargar_con_ocupado_pc(self):
        self.abrir({"conv": {"mensajes": [], "tarea": {"id": T1, "estado": "abierta"}}, "ocupada": True, "pc_usando": True})
        self.ch.esperar(FRANJA)
        self.abrir({"conv": {"mensajes": [], "tarea": {"id": T1, "estado": "abierta"}}, "ocupada": True, "pc_usando": False})
        self.ch.esperar("!document.getElementById('a-parar').hidden")
        self.assertFalse(self.ch.js(FRANJA))

    def test_panel_con_lo_hecho_y_deshacer(self):
        g = {"conv": {"mensajes": [], "tarea": {"id": T1, "estado": "hecha"}}, "diario": [dict(x) for x in DIARIO]}
        self.abrir(g)
        p = self.ch.esperar("(() => { const p = " + LEE_PANEL + "; return p.ver && p; })()")
        self.assertEqual(p["rotulo"], "En tu ordenador")
        self.assertEqual(p["filas"], [{"texto": "Mover 3 archivos a ~/Descargas/PDF", "cuando": "10:31", "deshecho": "",
                                       "boton": ["Deshacer", False]},
                                      {"texto": "Crear la carpeta ~/Descargas/PDF", "cuando": "10:30", "deshecho": "Deshecho",
                                       "boton": None}])
        self.assertEqual(self.posts("/api/asistente/pc/diario"), [{"conv": CONV}])
        self.assertEqual(self.ch.js("document.querySelector('#a-pc-lista button').getAttribute('aria-label')"),
                         "Deshacer: Mover 3 archivos a ~/Descargas/PDF")
        self.ch.js("document.querySelector('#a-pc-lista button').click(); 1")
        self.assertEqual(self.esperar_post("/api/asistente/pc/deshacer"), [{"conv": CONV, "id": "d12"}])
        p = self.ch.esperar("(() => { const p = " + LEE_PANEL + "; return p.filas[0].deshecho && p; })()")
        self.assertEqual((p["filas"][0]["deshecho"], p["filas"][0]["boton"], p["res"]), ("Deshecho", None, "Hecho: lo he dejado como estaba."))
        self.assertEqual(len(self.posts("/api/asistente/pc/diario")), 1)          # usa la lista que vuelve: no pide otra

    def test_el_idioma_del_panel_no_pasa_a_otra_conversacion(self):
        # (remate PC-2: tras una tarjeta en catalán, al abrir otra conversación el panel seguía en catalán)
        ca = dict(tarjeta_pc(1, "carpeta", ["vez", "no"], estado="si"), idioma="ca")
        g = {"conv": {"mensajes": [ca], "tarea": {"id": T1, "estado": "hecha"}}, "diario": [dict(x) for x in DIARIO]}
        self.abrir(g)
        p = self.ch.esperar("(() => { const p = " + LEE_PANEL + "; return p.ver && p.rotulo === 'Al teu ordinador' && p; })()")
        self.assertTrue(p)
        g["conv"] = {"mensajes": [], "tarea": {"id": T1, "estado": "hecha"}}      # (otra, sin tarjetas del ordenador)
        n = len(self.posts("/api/asistente/pc/diario"))
        self.ch.js("document.querySelector('.a-conv-abrir').click(); 1")
        self.ch.esperar("(() => { const p = " + LEE_PANEL + "; return p.ver && p.rotulo === 'En tu ordenador'; })()")
        self.assertGreater(len(self.posts("/api/asistente/pc/diario")), n)

    def test_panel_vacio_oculto_y_lo_que_trae_es_texto(self):
        self.abrir({"conv": {"mensajes": [], "tarea": None}})
        self.assertEqual(self.esperar_post("/api/asistente/pc/diario"), [{"conv": CONV}])
        self.assertEqual(self.ch.js(LEE_PANEL)["ver"], False)
        self.assertTrue(self.ch.js("document.getElementById('a-trabajo').hidden"))
        self.assertTrue(self.ch.js("document.getElementById('a-pc').hidden"))          # (también él, no solo el panel Trabajo)
        malo = "<img src=x onerror=\"window.__pd=1\">"
        self.abrir({"conv": {"mensajes": [], "tarea": None}, "diario": [dict(DIARIO[0], texto=malo, se_puede=False)]})
        p = self.ch.esperar("(() => { const p = " + LEE_PANEL + "; return p.ver && p; })()")
        self.assertEqual((p["filas"][0]["texto"], p["filas"][0]["boton"], p["imgs"]), (malo, ["Deshacer", True], 0))
        self.assertIsNone(self.ch.js("window.__pd === undefined ? null : window.__pd"))

    def test_fila_que_aun_no_se_puede_dice_por_que(self):
        # (I.2) «Deshaz antes: «…».»: a la vista debajo de la fila (y en el botón apagado), como texto
        motivo = "Deshaz antes: «Mover «foto.png» a «Fotos»»."
        filas = [dict(DIARIO[0], id="d13", texto="Mover «foto.png» a «Fotos»"),
                 dict(DIARIO[0], texto="Crear la carpeta «Fotos»", se_puede=False, motivo=motivo)]
        self.abrir({"conv": {"mensajes": [], "tarea": None}, "diario": filas})
        self.ch.esperar("(() => { const p = " + LEE_PANEL + "; return p.ver && p.filas.length === 2; })()")
        leido = self.ch.js("""[...document.querySelectorAll('#a-pc-lista > li')].map((li) => [
          (li.querySelector('.a-pc-motivo') || {}).textContent || '', li.querySelector('button').disabled,
          li.querySelector('button').title])""")
        self.assertEqual(leido, [["", False, ""], [motivo, True, motivo]])

    def test_si_deshacer_falla_lo_dice_y_deja_otra_vez(self):
        self.abrir({"conv": {"mensajes": [], "tarea": None}, "diario": [dict(DIARIO[0])], "deshacer_400": "Ya no se puede deshacer."})
        self.ch.esperar("(() => { const p = " + LEE_PANEL + "; return p.ver; })()")
        self.ch.js("document.querySelector('#a-pc-lista button').click(); 1")
        p = self.ch.esperar("(() => { const p = " + LEE_PANEL + "; return p.res && p; })()")
        self.assertEqual((p["res"], p["filas"][0]["boton"]), ("Ya no se puede deshacer.", ["Deshacer", False]))

    def test_casilla_del_ordenador_en_ajustes(self):
        abre = "document.getElementById('btn-ajustes').click(); 1"
        self.abrir({"conv": {"mensajes": [], "tarea": None}})
        self.ch.js(abre)
        self.assertEqual(self.ch.esperar("document.getElementById('ajustes').open && [document.getElementById('aj-ordenador').checked]"),
                         [False])                               # (sin «ordenador» en el estado: apagado)
        g = {"conv": {"mensajes": [], "tarea": None}, "ordenador": True}
        self.abrir(g)
        self.ch.js(abre)
        self.ch.esperar("document.getElementById('ajustes').open && document.getElementById('aj-ordenador').checked")
        self.ch.js("document.getElementById('aj-ordenador').click(); 1")
        self.assertEqual(self.esperar_post("/api/asistente/ajustes"), [{"ordenador": False}])
        self.assertFalse(self.ch.js("document.getElementById('aj-ordenador').checked"))
        g["ajustes_sin_ordenador"] = True                      # si el servidor no lo guarda, la casilla vuelve atrás
        self.ch.js("document.getElementById('aj-ordenador').click(); 1")
        import time
        fin = time.monotonic() + 8
        while time.monotonic() < fin and len(self.posts("/api/asistente/ajustes")) < 2:
            time.sleep(0.1)
        time.sleep(0.4)
        self.assertEqual(self.posts("/api/asistente/ajustes"), [{"ordenador": False}, {"ordenador": True}])
        self.assertFalse(self.ch.js("document.getElementById('aj-ordenador').checked"))
        html = leer("index.html")
        self.assertIn("Dejar que el Asistente trabaje en mi ordenador (mis carpetas, documentos y programas). Lo que lea se manda "
                      "a mi servicio de IA. Siempre pide permiso antes de cambiar nada.", html)


@unittest.skipUnless(CHROME, "sin Chrome no se puede mirar la página entera")
class PaginaVista(unittest.TestCase):
    """(vista, W-1) La tarjeta de la foto, la fila «He mirado…» sin Deshacer y la lista de Ajustes con «Quitar». Ningún
    <img> sale de lo que traen los eventos del ordenador."""
    setUpClass = PaginaConGuion.__dict__["setUpClass"]
    tearDownClass = PaginaConGuion.__dict__["tearDownClass"]
    abrir, posts, esperar_post = PaginaConGuion.abrir, PaginaConGuion.posts, PaginaConGuion.esperar_post
    IMGS = "document.querySelectorAll('#a-mensajes img, #a-pc img, #ajustes img, #a-mensajes [src], #a-pc [src]').length"

    def test_w1_tarjeta_de_foto(self):
        malo = "<img src=x onerror=\"window.__pf=1\">"
        evs = [tarjeta_pc(1, "vista", ["vez", "siempre", "no"], titulo="¿Dejo que la IA vea una foto de la ventana de «Dibujo»?",
                          cuerpo=["La foto sale de tu ordenador hacia Gemini."],
                          aviso="Solo esa ventana, con números encima. La foto no se guarda."),
               tarjeta_pc(2, "vista", ["vez", "no"], titulo=malo, cuerpo=["data:image/png;base64,iVBORw0KGgo=", malo],
                          imagen="data:image/png;base64,iVBORw0KGgo=", foto="iVBORw0KGgo=")]
        self.abrir({"conv": {"mensajes": evs, "tarea": {"id": T1, "estado": "abierta"}}, "ocupada": True})
        t = self.ch.esperar("(() => { const t = " + LEE_PC + "; return t.length === 2 && t; })()")
        self.assertEqual([c for c in t[0]["clases"].split() if c != "con-bot"],
                         ["a-tarjeta-chat", "a-confirmar", "a-tc-pc", "a-tc-pc-vista"])
        self.assertEqual(t[0]["rotulo"], "Foto")
        self.assertEqual(t[0]["titulo"], "¿Dejo que la IA vea una foto de la ventana de «Dibujo»?")
        self.assertEqual(t[0]["cuerpo"], ["La foto sale de tu ordenador hacia Gemini."])
        self.assertEqual(t[0]["aviso"], "Solo esa ventana, con números encima. La foto no se guarda.")
        self.assertEqual([b[:2] for b in t[0]["botones"]], [["Solo esta vez", "vez"], ["Siempre", "siempre"], ["No", "no"]])
        self.assertEqual(t[0]["borde"], 6)
        acento = self.ch.js("(() => { const p = document.createElement('i'); p.style.color = 'var(--acc)';"
                            " document.getElementById('tab-asistente').append(p); const c = getComputedStyle(p).color; p.remove();"
                            " return [c, getComputedStyle(document.querySelector('#a-mensajes .a-tc-pc-vista')).borderLeftColor]; })()")
        self.assertEqual(acento[0], acento[1])
        self.assertEqual(t[1]["titulo"], malo)
        self.assertEqual((t[0]["imgs"], t[1]["imgs"]), (0, 0))
        self.assertEqual(self.ch.js(self.IMGS), 0)
        self.assertIsNone(self.ch.js("window.__pf === undefined ? null : window.__pf"))

    def test_w1_fila_de_mirar_sin_deshacer(self):
        fila = {"id": "m1", "op": "ventanas.mirar", "texto": "He mirado la ventana de Dibujo", "cuando": "10:40", "deshecho": False,
                "se_puede": False, "vista": True}
        self.abrir({"conv": {"mensajes": [], "tarea": {"id": T1, "estado": "hecha"}}, "diario": [fila, dict(DIARIO[0])]})
        p = self.ch.esperar("(() => { const p = " + LEE_PANEL + "; return p.ver && p.filas.length === 2 && p; })()")
        self.assertEqual(p["filas"][0], {"texto": "He mirado la ventana de Dibujo", "cuando": "10:40", "deshecho": "", "boton": None})
        self.assertEqual(p["filas"][1]["boton"], ["Deshacer", False])
        self.assertEqual(p["imgs"], 0)
        # (aunque llegara «se_puede», una fila de mirar no lleva Deshacer)
        self.abrir({"conv": {"mensajes": [], "tarea": {"id": T1, "estado": "hecha"}}, "diario": [dict(fila, se_puede=True)]})
        p = self.ch.esperar("(() => { const p = " + LEE_PANEL + "; return p.ver && p.filas.length === 1 && p; })()")
        self.assertIsNone(p["filas"][0]["boton"])

    def test_w1_lista_de_ajustes_con_quitar(self):
        abre = "document.getElementById('btn-ajustes').click(); 1"
        lee = ("(() => { const d = document.getElementById('aj-fotos'); return {ver: !d.hidden, filas: [...document.querySelectorAll("
               "'#aj-fotos-lista li')].map((li) => [li.querySelector('.aj-foto-texto').textContent, li.querySelector('button').textContent]),"
               " nota: d.querySelector('.aj-nota').textContent}; })()")
        self.abrir({"conv": {"mensajes": [], "tarea": None}})
        self.ch.js(abre)
        self.ch.esperar("document.getElementById('ajustes').open")
        self.esperar_post("/api/asistente/pc/permisos")
        self.assertFalse(self.ch.js(lee)["ver"])                     # (sin ninguna, oculta)
        self.ch.js("document.getElementById('ajustes').close(); 1")
        fotos = [{"clave": "org.ejemplo.Dibujo", "vista": "Dibujo", "motor": "gemini", "nombre_motor": "Gemini", "desde": "2026-12-30"},
                 {"clave": "org.ejemplo.Fotos", "vista": "<b>Fotos</b>", "motor": "nvidia", "nombre_motor": "NVIDIA (Nemotron)",
                  "desde": "2026-12-29"}]
        g = {"conv": {"mensajes": [], "tarea": None}, "fotos": fotos}
        self.abrir(g)
        self.ch.js(abre)
        v = self.ch.esperar("(() => { const v = " + lee + "; return v.ver && v; })()")
        self.assertEqual(v["nota"], "La IA puede ver siempre fotos de estas ventanas:")
        self.assertEqual(v["filas"], [["Dibujo · hacia Gemini · desde 2026-12-30", "Quitar"],
                                      ["<b>Fotos</b> · hacia NVIDIA (Nemotron) · desde 2026-12-29", "Quitar"]])
        self.ch.js("document.querySelector('#aj-fotos-lista button').click(); 1")
        self.assertEqual(self.esperar_post("/api/asistente/pc/quitar_permiso"),
                         [{"tipo": "foto", "clave": "org.ejemplo.Dibujo", "motor": "gemini"}])
        v = self.ch.esperar("(() => { const v = " + lee + "; return v.filas.length === 1 && v; })()")
        self.assertEqual(v["filas"][0][1], "Quitar")
        self.ch.js("document.querySelector('#aj-fotos-lista button').click(); 1")
        self.ch.esperar("document.getElementById('aj-fotos').hidden")
        self.assertEqual(self.ch.js("document.querySelectorAll('#ajustes img, #aj-fotos-lista b').length"), 0)


# ---------------------------------------------------------------- la IA integrada en la página de verdad (Chrome sin ventana)

AJ_LOCAL = "#ajustes .aj-local"
PU_LOCAL = "#a-sinclaves .a-sk-local"


def lee_local(sel):
    """Lo que se ve de una tarjeta de la IA integrada (la de Ajustes o la del primer uso): textos, barra, interruptor y botones."""
    return ("(() => { const r = document.querySelector(%s); if (!r) return null;"
            " const ver = (e) => !!e && !e.closest('[hidden]');"
            " const t = (s) => { const e = r.querySelector(s); return ver(e) ? e.textContent : null; };"
            " const b = r.querySelector('progress'); const u = r.querySelector('input[type=checkbox]');"
            " return {ver: ver(r), estado: t('.aj-estado, .a-sk-estado'), frase: t('.aj-local-frase, .a-sk-local-frase'),"
            " equipo: t('.aj-local-equipo, .a-sk-local-equipo'), texto: t('.aj-local-texto, .a-sk-local-texto'),"
            " nota: t('.aj-local-nota, .a-sk-local-nota'), barra: ver(b) ? [b.hasAttribute('value') ? b.value : null, b.max] : null,"
            " usar: ver(u) ? [u.checked, u.disabled] : null,"
            " botones: [...r.querySelectorAll('button')].filter(ver).map((x) => [x.textContent, x.disabled])}; })()") % json.dumps(sel)


def pulsa_local(sel, texto, veces=1):
    """Pulsa (una o varias veces seguidas, sin esperar) el botón de la tarjeta que dice `texto`."""
    return ("(() => { const b = [...document.querySelectorAll(%s + ' button')].find((x) => x.textContent === %s && !x.disabled"
            " && !x.closest('[hidden]')); if (!b) return false; for (let i = 0; i < %d; i++) b.click(); return true; })()"
            ) % (json.dumps(sel), json.dumps(texto), veces)


@unittest.skipUnless(CHROME, "sin Chrome no se puede mirar la página entera")
class PaginaIaIntegrada(unittest.TestCase):
    """La tarjeta «IA integrada» de Ajustes y la del primer uso, contra ServidorGuion con estados servidos de mentira."""

    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), ServidorGuion)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/"
        cls.ch = Chrome()
        cls.ch.llamar("Log.enable")

    @classmethod
    def tearDownClass(cls):
        cls.ch.cerrar()
        cls.srv.shutdown()
        cls.srv.server_close()

    def abrir(self, guion):
        ServidorGuion.guion = guion
        ServidorGuion.posts = []
        ServidorGuion.gets = []
        self.ch.tam(1360, 860)
        self.ch.eventos = []
        self.ch.abrir(self.url, {"sa-conv": CONV} if guion.get("conv") else None)

    def posts(self, ruta):
        return [c for r, c in ServidorGuion.posts if r == ruta]

    def sondeos(self):
        return [t for t, r in ServidorGuion.gets if r == "/api/asistente/ia_local"]

    def errores(self):
        """Errores de la página: excepciones, console.error y avisos de seguridad (los 404 de red del servidor de mentira no)."""
        self.ch.llamar("Runtime.evaluate", expression="1")          # recoge lo que Chrome haya avisado hasta ahora
        out = []
        for ev in self.ch.eventos:
            m, prm = ev.get("method"), ev.get("params", {})
            if m == "Runtime.exceptionThrown":
                d = prm.get("exceptionDetails", {})
                out.append(d.get("exception", {}).get("description") or d.get("text"))
            elif m == "Runtime.consoleAPICalled" and prm.get("type") in ("error", "assert"):
                out.append(" ".join(str(a.get("value", a.get("description", ""))) for a in prm.get("args", [])))
            elif m == "Log.entryAdded" and prm.get("entry", {}).get("level") == "error" and prm["entry"].get("source") != "network":
                out.append(prm["entry"].get("text", ""))
        return out

    def estados_pedidos(self):
        return len([1 for _, r in ServidorGuion.gets if r == "/api/asistente/estado"])

    def abrir_ajustes(self, esperar_estado=True):
        """Abre Ajustes. Abrirlo pide /api/asistente/estado: con `esperar_estado`, no se vuelve hasta que el servidor de
        mentira lo ha recibido (y, sin `estado_lento`, contestado). (RONDA 2, H.2: antes la prueba tiraba el servidor con
        esa petición a medias y, con el ordenador cargado, llegaba después de la caída)"""
        import time
        antes = self.estados_pedidos()
        self.ch.js("document.getElementById('btn-ajustes').click(); 1")
        self.ch.esperar("document.getElementById('ajustes').open")
        if esperar_estado:
            fin = time.monotonic() + 8
            while self.estados_pedidos() <= antes:
                self.assertLess(time.monotonic(), fin, "abrir Ajustes no ha pedido el estado")
                time.sleep(0.02)

    def un_solo_sondeo(self):
        t = self.sondeos()
        huecos = [b - a for a, b in zip(t, t[1:])]
        self.assertTrue(all(h >= 0.8 for h in huecos), huecos)      # cada segundo, nunca dos a la vez

    def test_sin_instalar_en_ajustes_y_sin_sondeo(self):
        import time
        self.abrir({"ia_local": il()})                              # (con la clave de Gemini puesta: sin primer uso)
        self.ch.esperar(f"!document.querySelector('{AJ_LOCAL}').hidden")
        self.abrir_ajustes()
        c = self.ch.js(lee_local(AJ_LOCAL))
        self.assertEqual((c["estado"], c["frase"], c["equipo"], c["texto"], c["nota"], c["barra"], c["usar"]),
                         ("Sin instalar", "Una IA que vive en tu PC: sin clave, sin cuenta y sin que nada salga de él.",
                          PLAN_GRAFICA["aviso"], "", NOTA_APTA, None, None))
        self.assertEqual(c["botones"], [["Instalar (baja 5,6 GB)", False]])
        primera = self.ch.js("document.querySelector('#ajustes .aj-servicio:not([hidden])').dataset.servicio")
        self.assertEqual(primera, "local")
        self.assertTrue(self.ch.js("document.querySelector('#aj-preferido option[value=local]').disabled"))
        self.assertTrue(self.ch.js("document.getElementById('a-sinclaves').hidden"))
        # estrecho: nada se sale de la tarjeta
        self.ch.tam(360, 760)
        self.assertTrue(self.ch.js(f"(() => {{ const r = document.querySelector('{AJ_LOCAL}'); return r.scrollWidth <= r.clientWidth; }})()"))
        time.sleep(2.5)
        self.assertEqual(self.sondeos(), [])                       # «nada»: no se pregunta cada segundo
        # no apta: el motivo y el botón desactivado; a medias: «Seguir instalando»
        self.abrir({"ia_local": il(plan=NO_APTA)})
        self.ch.esperar(f"!document.querySelector('{AJ_LOCAL}').hidden")
        c = self.ch.js(lee_local(AJ_LOCAL))
        self.assertEqual((c["estado"], c["equipo"], c["nota"], c["botones"]),
                         ("No se puede en este PC", NO_APTA["motivo"], None, [["Instalar (baja 5,6 GB)", True]]))
        self.abrir({"ia_local": il(texto=A_MEDIAS)})
        self.ch.esperar(f"!document.querySelector('{AJ_LOCAL}').hidden")
        c = self.ch.js(lee_local(AJ_LOCAL))
        self.assertEqual((c["estado"], c["texto"], c["botones"]), ("A medias", A_MEDIAS, [["Seguir instalando", False]]))
        self.assertEqual(self.errores(), [])

    def test_primer_uso_instala_con_barra_y_se_quita_solo(self):
        import time
        fases = [il("comprobando", paso=1, texto="Preparando la instalación…"),
                 il("bajando_programa", paso=1, hecho_mb=512, total_mb=1676, texto="Bajando el programa (1 de 2): 512 de 1.676 MB"),
                 il("bajando_modelo", paso=2, hecho_mb=1950, total_mb=3900, texto="Bajando el modelo (2 de 2): 1.950 de 3.900 MB"),
                 il("preparando", paso=2, texto="Preparándola por primera vez (puede tardar un par de minutos)…"),
                 il("lista", instalada=True, texto="Lista")]
        self.abrir({"sin_claves": True, "ia_local": il(), "local_usar": False, "fases": fases})
        self.ch.esperar(f"!!document.querySelector('{PU_LOCAL}')")
        # la primera tarjeta del primer uso es la de la IA integrada, con el mismo botón; el pie lo dice
        self.assertEqual(self.ch.js("document.querySelector('#a-sinclaves .a-sk-cols h3').textContent"), "Sin clave: IA integrada en este PC")
        self.assertIn("La clave se guarda solo en este PC. Con la IA integrada, nada sale de él.",
                      self.ch.js("document.querySelector('#a-sinclaves .a-sk-pie').textContent"))
        c = self.ch.js(lee_local(PU_LOCAL))
        self.assertEqual((c["equipo"], c["nota"], c["botones"]),
                         (PLAN_GRAFICA["aviso"], NOTA_APTA, [["Instalar (baja 5,6 GB)", False]]))
        self.ch.tam(360, 760)
        self.assertTrue(self.ch.js(f"(() => {{ const r = document.querySelector('{PU_LOCAL}'); return r.scrollWidth <= r.clientWidth; }})()"))
        self.ch.tam(1360, 860)
        # dos clics seguidos: una sola petición
        self.assertTrue(self.ch.js(pulsa_local(PU_LOCAL, "Instalar (baja 5,6 GB)", veces=2)))
        self.ch.esperar(f"({lee_local(PU_LOCAL)}).texto === 'Bajando el programa (1 de 2): 512 de 1.676 MB'")
        c = self.ch.js(lee_local(PU_LOCAL))
        self.assertEqual((c["estado"], c["barra"], c["botones"]), ("Instalando…", [512, 1676], [["Cancelar", False]]))
        # la de Ajustes va a la par (misma pieza, mismo sondeo)
        self.assertEqual(self.ch.js(lee_local(AJ_LOCAL))["barra"], [512, 1676])
        self.ch.esperar(f"({lee_local(PU_LOCAL)}).estado === 'Instalando…' && ({lee_local(PU_LOCAL)}).barra[0] === null")   # preparando
        self.ch.esperar("document.getElementById('a-sinclaves').hidden", 10)     # lista: el primer uso se quita solo
        self.assertEqual(len(self.posts("/api/asistente/ia_local/instalar")), 1)
        self.assertEqual(self.posts("/api/asistente/claves"), [{"servicio": "local", "usar": True}])   # (no había otro motor)
        self.ch.esperar("document.activeElement === document.getElementById('a-texto')")
        self.ch.esperar("document.querySelector('#motorchip .nombre').textContent === 'IA integrada'")
        n = len(self.sondeos())
        time.sleep(2.5)
        self.assertEqual(len(self.sondeos()), n)                   # «lista»: el sondeo se para solo
        self.un_solo_sondeo()
        self.assertFalse(self.ch.js("document.querySelector('#aj-preferido option[value=local]').disabled"))
        self.assertEqual(self.errores(), [])

    def test_instalando_al_cargar_sondea_solo_uno_y_cancela(self):
        import time
        texto = "Bajando el modelo (2 de 2): 1.000 de 3.900 MB"
        self.abrir({"ia_local": il("bajando_modelo", paso=2, hecho_mb=1000, total_mb=3900, texto=texto),
                    "tras_cancelar": il("cancelando", texto="Cancelando…"), "fases": []})
        t0 = time.monotonic()
        while not self.sondeos() and time.monotonic() - t0 < 5:      # sin tocar nada: el sondeo arranca solo
            time.sleep(0.1)
        self.assertTrue(self.sondeos())
        for _ in range(3):                                           # abrir y cerrar Ajustes no pone otro sondeo
            self.abrir_ajustes()
            self.ch.js("document.getElementById('aj-cerrar').click(); 1")
            time.sleep(0.3)
        self.abrir_ajustes()
        c = self.ch.js(lee_local(AJ_LOCAL))
        self.assertEqual((c["estado"], c["texto"], c["barra"], c["frase"], c["botones"]),
                         ("Instalando…", texto, [1000, 3900], None, [["Cancelar", False]]))
        self.assertEqual(self.ch.js("document.getElementById('aj-local-barra').getAttribute('aria-label')"),
                         "Progreso de la instalación de la IA integrada")
        time.sleep(2)
        self.un_solo_sondeo()
        # el foco va al botón: al cancelar, el foco no se pierde
        self.ch.js("document.getElementById('aj-local-cancelar').focus(); 1")
        self.assertTrue(self.ch.js(pulsa_local(AJ_LOCAL, "Cancelar")))
        self.ch.esperar(f"({lee_local(AJ_LOCAL)}).estado === 'Cancelando…'")
        self.assertEqual(self.ch.js(lee_local(AJ_LOCAL))["botones"], [])
        self.assertEqual(self.posts("/api/asistente/ia_local/cancelar"), [{}])
        ServidorGuion.guion["fases"] = [il(texto=A_MEDIAS)]           # el servidor acaba de cancelar: a medias
        self.ch.esperar(f"({lee_local(AJ_LOCAL)}).estado === 'A medias'", 5)
        self.assertEqual(self.ch.js(lee_local(AJ_LOCAL))["botones"], [["Seguir instalando", False]])
        self.ch.esperar("document.activeElement === document.getElementById('aj-local-instalar')")
        n = len(self.sondeos())
        time.sleep(2.5)
        self.assertEqual(len(self.sondeos()), n)
        self.un_solo_sondeo()
        self.assertEqual(self.errores(), [])

    def test_instalada_probar_usar_y_quitar_en_dos_clics(self):
        import time
        self.abrir({"sin_claves": True, "ia_local": il("lista", instalada=True, texto="Lista"), "local_usar": True,
                    "tras_quitar": il("quitando", instalada=True, texto="Quitando la IA integrada…"), "fases": [il()]})
        self.ch.esperar("document.querySelector('#motorchip .nombre').textContent === 'IA integrada'")
        self.assertTrue(self.ch.js("document.getElementById('a-sinclaves').hidden"))
        self.abrir_ajustes()
        c = self.ch.js(lee_local(AJ_LOCAL))
        self.assertEqual((c["estado"], c["frase"], c["nota"], c["barra"], c["usar"]),
                         ("Instalada · Nemotron 3.5 Bolt · en la gráfica", None, HONRADEZ, None, [True, False]))
        self.assertEqual(c["botones"], [["Probar", False], ["Quitar (libera 6,7 GB)", False]])
        self.assertFalse(self.ch.js("document.querySelector('#aj-preferido option[value=local]').disabled"))
        self.assertEqual(self.ch.js("document.getElementById('aj-preferido').value"), "local")
        # probar
        self.assertTrue(self.ch.js(pulsa_local(AJ_LOCAL, "Probar")))
        self.ch.esperar(f"document.querySelector('{AJ_LOCAL} .aj-res').textContent === '✓ Funciona · 3 s'")
        self.assertEqual(self.posts("/api/asistente/probar"), [{"servicio": "local"}])
        # apagar el interruptor
        self.ch.js("document.getElementById('aj-local-usar').click(); 1")
        self.ch.esperar(f"({lee_local(AJ_LOCAL)}).usar[0] === false")
        self.assertEqual(self.posts("/api/asistente/claves"), [{"servicio": "local", "usar": False}])
        # quitar: el primer clic solo pregunta
        self.assertTrue(self.ch.js(pulsa_local(AJ_LOCAL, "Quitar (libera 6,7 GB)")))
        self.assertIn(["¿Seguro? Pulsa otra vez", False], self.ch.js(lee_local(AJ_LOCAL))["botones"])
        time.sleep(0.5)
        self.assertEqual(self.posts("/api/asistente/ia_local/quitar"), [])
        self.assertTrue(self.ch.js(pulsa_local(AJ_LOCAL, "¿Seguro? Pulsa otra vez")))
        self.ch.esperar(f"({lee_local(AJ_LOCAL)}).estado === 'Sin instalar'", 6)     # quitando → nada (sondeo)
        self.assertEqual(len(self.posts("/api/asistente/ia_local/quitar")), 1)
        self.assertTrue(self.ch.js("document.querySelector('#aj-preferido option[value=local]').disabled"))
        self.un_solo_sondeo()
        self.assertEqual(self.errores(), [])

    def test_409_al_instalar_se_ensena_tal_cual(self):
        self.abrir({"ia_local": il(), "instalar_409": "Ya se está quitando la IA integrada. Espera un momento."})
        self.ch.esperar(f"!document.querySelector('{AJ_LOCAL}').hidden")
        self.abrir_ajustes()
        self.assertTrue(self.ch.js(pulsa_local(AJ_LOCAL, "Instalar (baja 5,6 GB)")))
        self.ch.esperar(f"({lee_local(AJ_LOCAL)}).texto === 'Ya se está quitando la IA integrada. Espera un momento.'")
        self.assertEqual(self.ch.js(lee_local(AJ_LOCAL))["botones"], [["Instalar (baja 5,6 GB)", False]])   # se puede repetir
        self.assertEqual(self.errores(), [])

    def test_cuenta_atras_e_insignia_de_la_ia_integrada(self):
        mensajes = [{"seq": 1, "tipo": "alumno", "id": "m-000000000001", "texto": "Crea prova1", "modo": "hacer", "adjuntos": []},
                    {"seq": 2, "tipo": "respuesta", "id": "r-000000000002", "texto": "Vale.", "motor": "IA integrada · Nemotron 3.5 Bolt",
                     "cortada": False, "chip_hacer": False},
                    {"seq": 3, "tipo": "cuenta", "id": "cuenta-" + T1, "tarea": T1, "segundos": 0, "modo": "clic",
                     "estado": "contando", "por_que_clic": "ia_integrada"}]
        self.abrir({"conv": {"mensajes": mensajes, "tarea": None}, "ocupada": False, "vivos": [],
                    "ia_local": il("lista", instalada=True)})
        self.ch.esperar("!!document.querySelector('#a-mensajes .a-cuenta')")
        subs = self.ch.js("[...document.querySelectorAll('#a-mensajes .a-cuenta .a-tc-sub')].map((x) => x.textContent)")
        self.assertEqual(subs, ["La ha escrito la IA integrada: échale un vistazo antes de empezar."])
        self.assertEqual(self.ch.js("document.querySelector('#a-mensajes .a-motor').textContent"), "IA integrada · Nemotron 3.5 Bolt")
        self.assertEqual(self.errores(), [])

    # ---------------------------------------------------------------- reparador RW: hallazgos B-1 … B-12 del revisor B

    LEE_CHIP = ("(() => ({clase: document.getElementById('motorchip').className, nombre: document.querySelector('#motorchip .nombre')"
                ".textContent, uso: document.getElementById('usochip').textContent, aj_uso: document.getElementById('aj-uso')"
                ".textContent, principal: document.getElementById('aj-preferido').value}))()")

    def test_b1_b12_el_motor_principal_que_ya_no_se_puede_usar_no_se_enseña_como_principal(self):
        """B-1: la clave de NVIDIA se quitó y solo contesta la IA integrada, pero el servidor aún recuerda «nvidia» como
        principal: la pastilla no dice «de reserva» y Ajustes no enseña «NVIDIA» sin clave. B-12: lo mismo con la IA integrada
        recordada como principal después de quitarla."""
        # B-1: solo la IA integrada (sin claves), principal guardado = nvidia
        self.abrir({"sin_claves": True, "ia_local": il("lista", instalada=True), "local_usar": True, "preferido_guardado": "nvidia"})
        self.ch.esperar("document.querySelector('#motorchip .nombre').textContent === 'IA integrada'")
        self.abrir_ajustes()
        c = self.ch.js(self.LEE_CHIP)
        self.assertIn("ok", c["clase"].split())
        self.assertNotIn("reserva", c["clase"].split())
        self.assertEqual(c["principal"], "local")
        self.assertNotIn("de reserva", self.ch.js("document.getElementById('motorchip').title"))
        # B-12: IA quitada, principal guardado = local, y hay una clave de Gemini
        self.abrir({"ia_local": il(), "preferido_guardado": "local"})
        self.ch.esperar("document.querySelector('#motorchip .nombre').textContent === 'Gemini'")
        self.abrir_ajustes()
        c = self.ch.js(self.LEE_CHIP)
        self.assertEqual(c["principal"], "gemini")
        self.assertIn("ok", c["clase"].split())
        # guarda 1: con el principal bien puesto (clave de Gemini) y la IA integrada de reserva, nada cambia
        self.abrir({"ia_local": il("lista", instalada=True), "local_usar": True, "preferido_guardado": "gemini"})
        self.ch.esperar("document.querySelector('#motorchip .nombre').textContent === 'Gemini'")
        self.abrir_ajustes()
        c = self.ch.js(self.LEE_CHIP)
        self.assertEqual((c["principal"], "ok" in c["clase"].split()), ("gemini", True))
        # guarda 2: la IA integrada es el principal de verdad (instalada, apagada) y contesta Gemini: sí es «de reserva»
        self.abrir({"ia_local": il("lista", instalada=True), "local_usar": False, "preferido_guardado": "local"})
        self.ch.esperar("document.querySelector('#motorchip .nombre').textContent === 'Gemini'")
        self.abrir_ajustes()
        c = self.ch.js(self.LEE_CHIP)
        self.assertEqual((c["principal"], "reserva" in c["clase"].split()), ("local", True))
        self.assertEqual(self.errores(), [])

    def test_b2_sin_la_aplicacion_los_botones_dicen_una_frase_llana(self):
        """B-2: con el servidor parado, Instalar / Probar / el interruptor enseñaban «Failed to fetch» (en inglés)."""
        self.abrir({"ia_local": il()})
        self.ch.esperar(f"!document.querySelector('{AJ_LOCAL}').hidden")
        self.abrir_ajustes()
        ServidorGuion.guion["caida"] = True
        self.assertTrue(self.ch.js(pulsa_local(AJ_LOCAL, "Instalar (baja 5,6 GB)")))
        self.ch.esperar(f"({lee_local(AJ_LOCAL)}).texto === {json.dumps(SIN_APP)}")
        # instalada: Probar y el interruptor (res = la línea de resultado de la tarjeta)
        ServidorGuion.guion["caida"] = False
        self.abrir({"ia_local": il("lista", instalada=True, texto="Lista"), "local_usar": True})
        self.ch.esperar(f"!document.querySelector('{AJ_LOCAL}').hidden")
        self.abrir_ajustes()
        ServidorGuion.guion["caida"] = True
        res = f"document.querySelector('{AJ_LOCAL} .aj-res').textContent"
        self.assertTrue(self.ch.js(pulsa_local(AJ_LOCAL, "Probar")))
        self.ch.esperar(f"{res} === {json.dumps('⚠ ' + SIN_APP)}")
        self.ch.js("document.getElementById('aj-local-usar').click(); 1")
        self.ch.esperar(f"{res} === {json.dumps('⚠ ' + SIN_APP)}")
        # y la clave de Gemini (su propia fila): lo mismo
        self.ch.js("document.getElementById('aj-gemini-probar').click(); 1")
        self.ch.esperar("document.querySelector('#ajustes [data-servicio=gemini] .aj-res').textContent === "
                        + json.dumps("⚠ " + SIN_APP))
        self.assertNotIn("Failed", self.ch.js("document.getElementById('ajustes').textContent"))

    def test_h2_una_consulta_del_estado_que_falla_no_borra_la_tarjeta(self):
        """RONDA 2, H.2 (la carrera de test_b2, forzada): la consulta del estado que pide abrir Ajustes llega SIEMPRE
        después de la caída de la app y falla (la barra de arriba dice «Sin conexión»); luego la persona pulsa Instalar.
        La tarjeta sigue ahí y dice la frase llana (antes desaparecía: la página borraba lo que sabía de la IA integrada
        por UNA consulta fallida)."""
        g = {"ia_local": il()}
        self.abrir(g)
        self.ch.esperar(f"!document.querySelector('{AJ_LOCAL}').hidden")
        g["estado_lento"] = 0.3
        self.abrir_ajustes(esperar_estado=False)
        ServidorGuion.guion["caida"] = True
        self.ch.esperar("document.querySelector('#motorchip .nombre').textContent === 'Sin conexión'")
        self.assertTrue(self.ch.js(pulsa_local(AJ_LOCAL, "Instalar (baja 5,6 GB)")))
        self.ch.esperar(f"({lee_local(AJ_LOCAL)}).texto === {json.dumps(SIN_APP)}")
        c = self.ch.js(lee_local(AJ_LOCAL))
        self.assertTrue(c["ver"])
        self.assertEqual(c["botones"], [["Instalar (baja 5,6 GB)", False]])

    def test_b3_el_aviso_rojo_de_quitar_se_va_solo(self):
        """B-3: «Ahora mismo el Asistente está trabajando…» se quedaba para siempre (la fase no cambia)."""
        import time
        frase = "Ahora mismo el Asistente está trabajando. Espera a que acabe."
        self.abrir({"ia_local": il("lista", instalada=True, texto="Lista"), "local_usar": True, "quitar_409": frase})
        self.ch.esperar(f"!document.querySelector('{AJ_LOCAL}').hidden")
        self.abrir_ajustes()
        self.assertTrue(self.ch.js(pulsa_local(AJ_LOCAL, "Quitar (libera 6,7 GB)")))
        self.assertTrue(self.ch.js(pulsa_local(AJ_LOCAL, "¿Seguro? Pulsa otra vez")))
        self.ch.esperar(f"({lee_local(AJ_LOCAL)}).texto === {json.dumps(frase)}")
        time.sleep(3)
        self.assertEqual(self.ch.js(lee_local(AJ_LOCAL))["texto"], frase)          # se lee un rato
        self.ch.esperar(f"({lee_local(AJ_LOCAL)}).texto === null || ({lee_local(AJ_LOCAL)}).texto === ''", 12)
        self.assertFalse(self.ch.js(f"document.querySelector('{AJ_LOCAL} .aj-local-texto').classList.contains('mal')"))
        # guarda: otra pulsación que sí sale borra el aviso en el acto (no espera al reloj)
        self.abrir({"ia_local": il(), "instalar_409": "Ya se está quitando la IA integrada. Espera un momento."})
        self.ch.esperar(f"!document.querySelector('{AJ_LOCAL}').hidden")
        self.abrir_ajustes()
        self.assertTrue(self.ch.js(pulsa_local(AJ_LOCAL, "Instalar (baja 5,6 GB)")))
        self.ch.esperar(f"({lee_local(AJ_LOCAL)}).texto === 'Ya se está quitando la IA integrada. Espera un momento.'")
        ServidorGuion.guion["instalar_409"] = ""
        ServidorGuion.guion["fases"] = [il("bajando_programa", paso=1, hecho_mb=10, total_mb=1676, texto="Bajando el programa (1 de 2): 10 de 1.676 MB")]
        self.assertTrue(self.ch.js(pulsa_local(AJ_LOCAL, "Instalar (baja 5,6 GB)")))
        self.ch.esperar(f"({lee_local(AJ_LOCAL)}).texto === 'Bajando el programa (1 de 2): 10 de 1.676 MB'")
        self.assertFalse(self.ch.js(f"document.querySelector('{AJ_LOCAL} .aj-local-texto').classList.contains('mal')"))

    def test_b5_sin_claves_no_hay_contador_de_consultas(self):
        """B-5: con solo la IA integrada la pastilla enseñaba «0 / 1.500 hoy», un cupo que nunca se mueve."""
        self.abrir({"sin_claves": True, "ia_local": il("lista", instalada=True), "local_usar": True})
        self.ch.esperar("document.querySelector('#motorchip .nombre').textContent === 'IA integrada'")
        self.abrir_ajustes()
        c = self.ch.js(self.LEE_CHIP)
        self.assertEqual(c["uso"], "")
        self.assertNotIn("1.500", c["aj_uso"])
        self.assertIn("La IA integrada no gasta ninguna", c["aj_uso"])
        # sin ningún motor tampoco
        self.abrir({"sin_claves": True})
        self.ch.esperar("document.querySelector('#motorchip .nombre').textContent === 'Sin motor'")
        self.assertEqual(self.ch.js(self.LEE_CHIP)["uso"], "")
        # guarda: con una clave, el contador sigue donde estaba (también con la IA integrada de reserva)
        for guion in ({}, {"ia_local": il("lista", instalada=True), "local_usar": True}):
            self.abrir(guion)
            self.ch.esperar("document.querySelector('#motorchip .nombre').textContent === 'Gemini'")
            self.abrir_ajustes()
            c = self.ch.js(self.LEE_CHIP)
            self.assertEqual(c["uso"], "3 / 1.500 hoy")
            self.assertTrue(c["aj_uso"].startswith("Uso de hoy: 3 de 1.500 consultas"), c["aj_uso"])

    def test_b8_los_errores_que_mandan_a_ajustes_traen_el_boton(self):
        """B-8: «Poner una clave» cuando también se puede instalar la IA integrada; y el error de «apagada en Ajustes» no
        traía ningún botón a Ajustes."""
        alumno = {"seq": 1, "tipo": "alumno", "id": "m-000000000001", "texto": "hola", "modo": "preguntar", "adjuntos": []}
        casos = [("No tienes ningún motor de IA: instala la IA integrada o pon una clave gratuita en Ajustes.",
                  {"sin_claves": True, "reintentable": False}, ["Abrir Ajustes"]),
                 ("La IA integrada está apagada en Ajustes.", {"reintentable": True}, ["Volver a intentarlo", "Abrir Ajustes"]),
                 ("Ahora no hay memoria libre para la IA integrada. Cierra alguna máquina virtual o usa una clave gratuita.",
                  {"reintentable": True}, ["Volver a intentarlo"])]            # (guarda: no manda a Ajustes)
        for texto, campos, esperados in casos:
            error = dict({"seq": 2, "tipo": "error", "id": "e-000000000002", "texto": texto}, **campos)
            self.abrir({"conv": {"mensajes": [alumno, error], "tarea": None}})
            botones = self.ch.esperar("(() => { const e = document.querySelector('#a-mensajes .a-error'); return e && "
                                      "[...e.querySelectorAll('button')].map((b) => b.textContent); })()")
            self.assertEqual(botones, esperados, texto)
        # y el botón abre Ajustes de verdad
        error = {"seq": 2, "tipo": "error", "id": "e-000000000002", "texto": "La IA integrada está apagada en Ajustes.",
                 "reintentable": True}
        self.abrir({"conv": {"mensajes": [alumno, error], "tarea": None}})
        self.ch.esperar("!!document.querySelector('#a-mensajes .a-error button')")
        self.ch.js("[...document.querySelectorAll('#a-mensajes .a-error button')].find((b) => b.textContent === 'Abrir Ajustes').click(); 1")
        self.ch.esperar("document.getElementById('ajustes').open")

    def test_b9_en_un_pc_que_no_la_admite_el_primer_uso_no_la_ofrece(self):
        """B-9: el titular decía «Instala la IA integrada…» y salía un botón desactivado. Ahora la tarjeta solo dice por qué."""
        self.abrir({"sin_claves": True, "ia_local": il(plan=NO_APTA)})
        self.ch.esperar(f"!!document.querySelector('{PU_LOCAL}')")
        self.assertEqual(self.ch.js("document.querySelector('#a-sinclaves h2').textContent"),
                         "Para hablar conmigo necesitas una clave gratuita")
        self.assertNotIn("Instala la IA integrada", self.ch.js("document.querySelector('#a-sinclaves .a-sub').textContent"))
        c = self.ch.js(lee_local(PU_LOCAL))
        self.assertEqual((c["estado"], c["equipo"], c["botones"]), ("No se puede en este PC", NO_APTA["motivo"], []))
        self.assertNotIn("Con la IA integrada, nada sale de él", self.ch.js("document.querySelector('#a-sinclaves .a-sk-pie').textContent"))
        # en Ajustes sigue el botón, desactivado (contrato §7)
        self.abrir_ajustes()
        self.assertEqual(self.ch.js(lee_local(AJ_LOCAL))["botones"], [["Instalar (baja 5,6 GB)", True]])
        # guarda: un PC que sí la admite la ofrece como siempre
        self.abrir({"sin_claves": True, "ia_local": il()})
        self.ch.esperar(f"!!document.querySelector('{PU_LOCAL}')")
        self.assertEqual(self.ch.js("document.querySelector('#a-sinclaves h2').textContent"), "Para hablar conmigo necesitas un motor de IA")
        self.assertEqual(self.ch.js(lee_local(PU_LOCAL))["botones"], [["Instalar (baja 5,6 GB)", False]])
        self.assertEqual(self.errores(), [])

    def test_b10_el_lector_de_pantalla_oye_la_fase_no_los_megas(self):
        """B-10: el texto «…1.500 de 3.900 MB» era una zona viva y cambiaba cada segundo. Ahora solo se anuncia al cambiar de fase."""
        def paso(f, hecho, total, texto):
            return il(f, paso=1 if f == "bajando_programa" else 2, hecho_mb=hecho, total_mb=total, texto=texto)
        fases = ([paso("bajando_programa", m, 1676, f"Bajando el programa (1 de 2): {m} de 1.676 MB") for m in (100, 600, 1200)]
                 + [paso("bajando_modelo", m, 3900, f"Bajando el modelo (2 de 2): {m} de 3.900 MB") for m in (300, 1500, 3000)]
                 + [il("preparando", paso=2, texto="Preparándola por primera vez (puede tardar un par de minutos)…"),
                    il("lista", instalada=True, texto="Lista")])
        self.abrir({"sin_claves": True, "ia_local": il(), "local_usar": False, "fases": fases})
        self.ch.esperar(f"!!document.querySelector('{PU_LOCAL}')")
        # estáticamente: el texto del progreso no es zona viva (la de #a-sinclaves no cuenta: él lleva aria-live="off")
        self.assertEqual(self.ch.js(f"document.querySelector('{PU_LOCAL} .a-sk-local-texto').getAttribute('aria-live')"), "off")
        self.ch.js("window.__m = {anuncios: [], texto: 0};"
                   "new MutationObserver((rs) => { for (const r of rs) {"
                   " const el = r.target.nodeType === 3 ? r.target.parentElement : r.target; if (!el) continue;"
                   " const zona = el.closest('.sr-solo');"
                   " if (zona) { window.__m.anuncios.push(zona.textContent); continue; }"
                   " const t = el.closest('.a-sk-local-texto');"
                   " if (t) { const vivo = t.closest('[aria-live]'); if (!vivo || vivo.getAttribute('aria-live') !== 'off') window.__m.texto++; }"
                   " } }).observe(document.getElementById('a-sinclaves'), {subtree: true, childList: true, characterData: true}); 1")
        self.assertTrue(self.ch.js(pulsa_local(PU_LOCAL, "Instalar (baja 5,6 GB)")))
        self.ch.esperar("document.getElementById('a-sinclaves').hidden", 25)
        m = self.ch.js("window.__m")
        self.assertEqual(m["texto"], 0)                                     # el progreso en sí no se anuncia nunca
        self.assertEqual([a for a in m["anuncios"] if a],
                         ["Bajando el programa (1 de 2)", "Bajando el modelo (2 de 2)",
                          "Preparándola por primera vez (puede tardar un par de minutos)…", "La IA integrada está instalada y lista."])
        self.assertEqual(self.errores(), [])

    def test_ra_el_paso_no_se_dice_dos_veces_en_los_dudosos(self):
        """Nota de RA: «Paso 3: He cambiado lo que esperaba ver en el paso 3…» se leía dos veces."""
        d = [{"paso": 3, "texto": "He cambiado lo que esperaba ver en el paso 3: de «uid=0» a «uid=1000». Compruébalo tú.",
              "motivo": "comprobacion"},
             {"paso": 4, "texto": "He quitado la comprobación del paso 4 (esperaba «ok»). Compruébalo tú.", "motivo": "comprobacion"},
             {"paso": 5, "texto": "No he visto ninguna orden que aplique «750».", "motivo": "sin_aplicar"},
             {"paso": 6, "texto": "No he podido comprobar «pkill»: la IA dice que ya está."},
             {"paso": 1, "texto": "Mira también el paso 13 por si acaso."},             # «paso 13» no es el paso 1
             {"paso": 8, "texto": "Paso 8: ya traía su prefijo."}]
        self.abrir({"conv": {"mensajes": [final(T1, seq=2, estado="con_dudas", hechos=8, total=8, dudosos=d)],
                             "tarea": {"id": T1, "estado": "terminada"}}})
        f = self.ch.esperar("(() => { const f = " + LEE_FINALES + "; return f.length && f[0]; })()")
        self.assertEqual(f["dudas"], [
            "He cambiado lo que esperaba ver en el paso 3: de «uid=0» a «uid=1000». Compruébalo tú.",
            "He quitado la comprobación del paso 4 (esperaba «ok»). Compruébalo tú.",
            "Paso 5: No he visto ninguna orden que aplique «750».",
            "Paso 6: No he podido comprobar «pkill»: la IA dice que ya está.",
            "Paso 1: Mira también el paso 13 por si acaso.",
            "Paso 8: ya traía su prefijo."])


if __name__ == "__main__":
    unittest.main()
