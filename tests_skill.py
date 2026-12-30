import testkit  # noqa: F401
import hashlib
import inspect
import re
import subprocess
import unittest
import zipfile
from pathlib import Path

import dsl

RAIZ = Path(__file__).resolve().parent
SKILL = RAIZ / "skill" / "codi-practica-asix"
ZIP = RAIZ / "skill" / "codi-practica-asix.skill"
REFS = ("passos", "context-ia", "terminal", "finestres", "windows", "linux", "xarxes", "packet-tracer", "seguretat", "document", "comprovacio")
# Nombres propios que no pueden salir en un repositorio público. Solo se guarda su huella (sha256 de la palabra en
# minúsculas): así esta lista no dice los nombres. Para añadir uno: hashlib.sha256("palabra".encode()).hexdigest()
VETADOS = frozenset((
    "a4339a9a08e7d016accef07cf6b92ce575e46b640248a855fa45c79ec39d5985",
    "1dc867fc2c8671c8a5f81ffd1e9969e4c92a0aff68547ad15eacde918a68c14c",
    "a6761ccff1191f3ee53acada4f7965241538511ef6eb52d37974507ab5a9023e",
))
PALABRA = re.compile(r"[^\W\d_]{4,}")
TROZO = re.compile(r"[A-ZÀ-Þ]?[a-zß-ÿ]{4,}|[A-ZÀ-Þ]{4,}(?![a-zß-ÿ])")     # partes de palabraJunta o PALABRAJunta
CORREO = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}", re.I)
CLAVE = re.compile(r"AIza[0-9A-Za-z_\-]{20,}|sk-[A-Za-z0-9_\-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|xox[abprs]-[A-Za-z0-9-]{10,}")
SIN_ENSEÑAR = {"clic", "doble_clic", "clic_dret", "mou"}   # coordenadas: la skill prohíbe usarlas
BLOQUE = re.compile(r"```(\w*)\n(.*?)```", re.S)


def textos_md():
    """[(archivo, línea, etiqueta, código)] de todos los bloques de SKILL.md y referencia/*.md."""
    out = []
    for f in [SKILL / "SKILL.md"] + sorted((SKILL / "referencia").glob("*.md")):
        t = f.read_text(encoding="utf-8")
        for m in BLOQUE.finditer(t):
            out.append((f.name, t[:m.start()].count("\n") + 2, m.group(1), m.group(2)))
    return out


def publicados():
    """{ruta relativa: texto} de todo lo que se sube: lo que sigue git y lo nuevo que no ignora .gitignore."""
    try:
        r = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=RAIZ, capture_output=True, timeout=20)
        nombres = [n for n in r.stdout.decode("utf-8").split("\0") if n] if r.returncode == 0 else []
    except (OSError, subprocess.SubprocessError):
        nombres = []
    if not nombres:
        nombres = [str(f.relative_to(RAIZ)) for f in RAIZ.rglob("*")
                   if f.is_file() and not {".venv", "__pycache__", ".git"} & set(f.relative_to(RAIZ).parts)]
    out = {}
    for n in nombres:
        try:
            out[n] = (RAIZ / n).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue          # binarios (el .skill es un zip de la carpeta skill/, que sí se mira)
    return out


def palabras_vetadas(texto):
    """Las palabras del texto cuya huella está en VETADOS."""
    malas = set()
    for p in set(PALABRA.findall(texto)) | set(TROZO.findall(texto)):
        if hashlib.sha256(p.lower().encode("utf-8")).hexdigest() in VETADOS:
            malas.add(p)
    return malas


# La dirección pública del repositorio (la orden «git clone» del manual de instalar) lleva el usuario de GitHub de su
# dueño, que la pidió así. Es lo único que se salta, y no se escribe aquí: vale cualquier dueño de un «scripts-asix».
REPO_PUBLICO = re.compile(r"github\.com/[A-Za-z0-9-]+/scripts-asix\b")


def envuelto(codigo):
    if codigo.lstrip().startswith("PRACTICA="):
        return codigo
    return 'PRACTICA="X"\nTITOL="x"\n' + codigo.rstrip("\n") + "\nfinal\n"


def pasos_usados(codigo):
    usados = set()
    for linea in codigo.splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#"):
            continue
        sp = dsl.split_line(linea)
        m = re.match(r"[^\s\"'$]+", sp["rest"])
        if m:
            usados.add(m.group(0))
    return usados


class Cabecera(unittest.TestCase):
    def setUp(self):
        self.texto = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        m = re.match(r"---\n(.*?)\n---\n", self.texto, re.S)
        self.assertTrue(m, "SKILL.md tiene que empezar con una cabecera YAML entre ---")
        self.cab = m.group(1)

    def test_nombre_y_descripcion(self):
        self.assertRegex(self.cab, r'(?m)^name:\s*"?codi-practica-asix"?\s*$')
        d = re.search(r'(?m)^description:\s*"(.*)"\s*$', self.cab)
        self.assertTrue(d, "falta description entre comillas, en una sola línea")
        self.assertTrue(200 <= len(d.group(1)) <= 900, len(d.group(1)))
        self.assertNotIn("<", d.group(1))
        self.assertNotIn(">", d.group(1))

    def test_cuerpo_corto(self):
        self.assertLessEqual(len(self.texto.splitlines()), 170)


class Archivos(unittest.TestCase):
    def test_existen_todos(self):
        esperados = [SKILL / "SKILL.md", SKILL / "scripts" / "valida.py"] + [SKILL / "referencia" / f"{r}.md" for r in REFS]
        for f in esperados:
            self.assertTrue(f.is_file(), f)
        self.assertTrue(list((SKILL / "exemples").glob("*.txt")))

    def test_tamaños(self):
        for f in (SKILL / "referencia").glob("*.md"):
            if f.stem != "passos":
                self.assertLessEqual(len(f.read_text(encoding="utf-8").splitlines()), 200, f.name)
        self.assertLessEqual(len((SKILL / "referencia" / "context-ia.md").read_text(encoding="utf-8")), 6000)

    def test_la_chuleta_de_la_ia_llega_entera(self):
        """ai._cheat corta context-ia.md a 6000 letras: si pasa de ahí, la IA pierde el final (las reglas de prudencia)."""
        import ai
        texto = (SKILL / "referencia" / "context-ia.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(texto), 6000)
        self.assertEqual(ai._cheat(), "\n\n" + texto.strip())
        self.assertIn("«RECTIFICAR UN PASO»", texto)      # lo que hace la IA cuando el programa ya ha deshecho un paso
        self.assertIn("alt+F4 no existe", texto)

    def test_valida_es_copia_de_dsl(self):
        self.assertEqual((SKILL / "scripts" / "valida.py").read_bytes(), (RAIZ / "dsl.py").read_bytes(),
                         "valida.py tiene que ser idéntico a dsl.py: cópialo")

    def test_passos_es_la_salida_de_dsl(self):
        self.assertEqual((SKILL / "referencia" / "passos.md").read_text(encoding="utf-8").rstrip("\n"), dsl.table().rstrip("\n"),
                         "regenera referencia/passos.md con: python dsl.py --passos")

    def test_sin_nombres_vetados_ni_correos_ni_claves(self):
        """Todo lo que se sube (no solo la skill): ni nombres propios vetados, ni correos, ni claves de API."""
        textos = publicados()
        self.assertGreater(len(textos), 20)
        self.assertIn("tests_skill.py", textos)
        for n, t in textos.items():
            self.assertFalse(palabras_vetadas(REPO_PUBLICO.sub("", t)), f"{n}: nombre vetado")
            self.assertIsNone(CORREO.search(t), f"{n}: parece haber un correo")
            self.assertIsNone(CLAVE.search(t), f"{n}: parece haber una clave de API")

    def test_la_lista_de_vetados_no_dice_los_nombres(self):
        fuente = Path(__file__).read_text(encoding="utf-8")
        self.assertNotIn("rot" + "13", fuente)          # girar las letras se deshace en un segundo
        self.assertNotIn("import " + "codecs", fuente)
        self.assertTrue(VETADOS and all(re.fullmatch(r"[0-9a-f]{64}", h) for h in VETADOS))

    def test_el_vigilante_caza_lo_que_debe(self):
        nombre = "Zarandajo"            # palabra inventada: se mete su huella un momento para ver que se caza
        h = hashlib.sha256(nombre.lower().encode()).hexdigest()
        global VETADOS
        antes = VETADOS
        VETADOS = antes | {h}
        try:
            self.assertEqual(palabras_vetadas("ruta /home/zarandajo/x"), {"zarandajo"})
            self.assertEqual(palabras_vetadas("usuari=ZarandajoPC"), {"Zarandajo"})
            self.assertFalse(palabras_vetadas("alumne maria srv01"))
        finally:
            VETADOS = antes
        self.assertTrue(CORREO.search("escriu a maria.lopez" + "@" + "exemple.cat"))
        self.assertTrue(CLAVE.search("clau = AIza" + "B" * 35))
        self.assertIsNone(CLAVE.search("la clau de Gemini comença per AIza"))


class Codigo(unittest.TestCase):
    def test_ejemplos_sin_errores_ni_avisos(self):
        ficheros = sorted((SKILL / "exemples").glob("*.txt"))
        self.assertGreaterEqual(len(ficheros), 8)
        for f in ficheros:
            doc, problemas = dsl.import_script(f.read_text(encoding="utf-8"))
            self.assertEqual(problemas, [], f.name)
            errores, avisos = dsl.check_code(f.read_text(encoding="utf-8"))
            self.assertEqual((errores, avisos), ([], []), f.name)

    def test_bloques_bash_validan(self):
        n = 0
        for archivo, linea, etiqueta, codigo in textos_md():
            if etiqueta != "bash":
                continue
            n += 1
            errores, _ = dsl.check_code(envuelto(codigo))
            self.assertEqual(errores, [], f"{archivo} (bloque de la línea {linea})")
        self.assertGreater(n, 30)

    def test_ningun_obre_espera_un_texto_que_ya_puede_estar_en_pantalla(self):
        """La regla de `obre` (texto del título de la ventana nueva o de su panel) se cumple en TODO lo que enseña la skill."""
        n = 0
        for f in [SKILL / "SKILL.md"] + sorted((SKILL / "referencia").glob("*.md")) + sorted((SKILL / "exemples").glob("*.txt")):
            for m in re.finditer(r'\bobre(?:_admin)? (?:"[^"]*"|\'[^\']*\') "([^"]*)"', f.read_text(encoding="utf-8")):
                n += 1
                malos = [t for t in m.group(1).split("|") if t.strip().lower().rstrip(".:…") in dsl.GENERIC_OPEN]
                self.assertEqual(malos, [], f"{f.name}: {m.group(0)}")
        self.assertGreater(n, 10)

    def test_lo_nuevo_esta_contado(self):
        """README: aprender la letra de la terminal y volver atrás sin aceptar nada. Skill: Kali con lo comprobado."""
        readme = (RAIZ / "README.md").read_text(encoding="utf-8")
        self.assertIn("aprende su letra", readme)
        self.assertIn("nunca pulsa «Aceptar», «Sí»", readme)
        linux = (SKILL / "referencia" / "linux.md").read_text(encoding="utf-8")
        self.assertIn('obre "thunar" "Thunar"', linux)
        self.assertNotIn("xfce4-settings-manager", linux)          # no se ha probado
        self.assertIn("no amb el buscador ni amb `clic_text` a la barra lateral", linux)

    def test_el_esqueleto_de_skill_md_no_da_avisos(self):
        codigo = next(c for a, _, e, c in textos_md() if a == "SKILL.md" and e == "bash" and c.startswith("PRACTICA="))
        self.assertEqual(dsl.check_code(codigo), ([], []))

    def test_los_bloques_que_no_son_codigo_no_se_dicen_bash(self):
        for archivo, linea, etiqueta, _ in textos_md():
            self.assertIn(etiqueta, ("bash", "text"), f"{archivo} línea {linea}: usa ```bash o ```text")

    def test_todos_los_pasos_se_enseñan(self):
        usados = set()
        for f in (SKILL / "exemples").glob("*.txt"):
            usados |= pasos_usados(f.read_text(encoding="utf-8"))
        for _, _, etiqueta, codigo in textos_md():
            if etiqueta == "bash":
                usados |= pasos_usados(codigo)
        falta = set(dsl.SPEC) - usados - SIN_ENSEÑAR
        self.assertEqual(falta, set(), f"pasos que no sale en ningún ejemplo: {sorted(falta)}")


class Paquete(unittest.TestCase):
    def test_el_zip_es_la_carpeta(self):
        self.assertTrue(ZIP.is_file(), "falta skill/codi-practica-asix.skill: ejecuta python skill/empaqueta.py")
        enzip = {}
        with zipfile.ZipFile(ZIP) as z:
            for i in z.infolist():
                enzip[i.filename] = z.read(i)
        carpeta = {}
        for f in SKILL.rglob("*"):
            rel = f.relative_to(SKILL.parent)
            if f.is_file() and not any(p.startswith(".") or p == "__pycache__" for p in rel.parts):
                carpeta[rel.as_posix()] = f.read_bytes()
        self.assertEqual(set(enzip), set(carpeta), "el zip no tiene los mismos archivos: ejecuta python skill/empaqueta.py")
        for nombre, datos in carpeta.items():
            self.assertEqual(enzip[nombre], datos, f"{nombre} ha cambiado: ejecuta python skill/empaqueta.py")


class ManualDeInstalar(unittest.TestCase):
    """INSTALAR.md es el paso a paso por órdenes para un Ubuntu limpio: tiene que ir a la par del instalador."""

    def setUp(self):
        self.manual = (RAIZ / "INSTALAR.md").read_text(encoding="utf-8")
        self.instalador = (RAIZ / "instalar.sh").read_text(encoding="utf-8")

    def test_la_orden_de_paquetes_lleva_todos_los_del_instalador(self):
        orden = next(l for l in self.manual.splitlines() if l.startswith("sudo apt install -y git ")) + " "
        for lista in ("PKGS", "EXTRA"):
            for p in re.search(rf'^{lista}="([^"]+)"', self.instalador, re.M).group(1).split():
                self.assertIn(f" {p} ", orden, f"{p} ({lista}) no está en la orden del paso 1")
        self.assertIn(" python3-setuptools ", orden)      # antes de VirtualBox: sin él no coloca su pieza de Python
        self.assertLess(self.manual.index("python3-setuptools"), self.manual.index("sudo apt install -y virtualbox-7.2"))

    def test_cada_recuadro_es_una_sola_orden(self):
        bloques = re.findall(r"```bash\n(.*?)```", self.manual, re.S)
        self.assertGreater(len(bloques), 20)
        for b in bloques:
            self.assertEqual(len(b.strip().splitlines()), 1, b)

    def test_dice_lo_mismo_que_el_instalador_y_el_readme(self):
        for frase in ("bash instalar.sh", "git pull", "virtualbox-7.2", "--mouse=usbtablet", "import vboxapi",
                      "oracle-virtualbox-2016.gpg", "~/.local/share/scripts-asix", "Ubuntu 22.04 y 24.04", "./abrir.sh"):
            self.assertIn(frase, self.manual, frase)
        self.assertIn("(INSTALAR.md)", (RAIZ / "README.md").read_text(encoding="utf-8"))

    def test_los_avisos_que_cita_son_los_del_instalador(self):
        for aviso in ("VirtualBox no está instalado", "le falta su pieza de Python (vboxapi)",
                      "No se han podido instalar las piezas de Python", "Siguen sin instalar:", "Alguna prueba rápida falla"):
            self.assertIn(aviso, self.manual, aviso)
            self.assertIn(aviso, self.instalador, aviso)

    def test_la_direccion_del_repositorio_no_tapa_otros_nombres(self):
        self.assertEqual(REPO_PUBLICO.sub("", "git clone https://github.com/zarandajo/scripts-asix.git"), "git clone https://.git")
        self.assertIn("zarandajo", REPO_PUBLICO.sub("", "github.com/zarandajo/otra-cosa y /home/zarandajo"))


if __name__ == "__main__":
    unittest.main()


class Instalador(unittest.TestCase):
    def _corre(self, version):
        """instalar.sh (copiado a una carpeta temporal) con un python3 de mentira que dice ser `version`. Solo se prueban
        versiones que paran en el paso 1: con una buena seguiría instalando paquetes."""
        import os
        import shutil
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(RAIZ / "instalar.sh", tmp)
            fake = Path(tmp) / "bin"
            fake.mkdir()
            for name, body in (("python3", f"echo {version}"), ("apt-get", "exit 0")):
                (fake / name).write_text(f"#!/bin/sh\n{body}\n")
                (fake / name).chmod(0o755)
            env = {**os.environ, "PATH": f"{fake}:/usr/bin:/bin"}
            r = subprocess.run(["bash", str(Path(tmp) / "instalar.sh")], env=env, capture_output=True, text=True, timeout=30)
        return r.returncode, r.stdout

    def test_python_demasiado_nuevo_para_el_ocr_lo_dice_claro(self):
        for version in ("3.13", "3.14"):
            code, out = self._corre(version)
            self.assertEqual(code, 1, out)
            self.assertIn("demasiado nuevo", out)
            self.assertNotIn("2/5", out)

    def test_python_viejo_tambien_para(self):
        code, out = self._corre("3.9")
        self.assertEqual(code, 1, out)
        self.assertIn("3.10", out)
        self.assertNotIn("2/5", out)

    def test_el_readme_dice_las_versiones_que_valen(self):
        readme = (RAIZ / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("Python 3.10 o más nuevo", readme)
        self.assertIn("3.12", readme)


class Novedades(unittest.TestCase):
    """Encargo de unión, tarea 10: README e INSTALAR dicen, en una frase llana, lo nuevo que nota el alumno, y no prometen
    lo que no se ha probado."""

    def setUp(self):
        self.readme = (RAIZ / "README.md").read_text(encoding="utf-8")
        self.instalar = (RAIZ / "INSTALAR.md").read_text(encoding="utf-8")

    def test_ya_no_se_para_a_los_tres_fallos(self):
        self.assertNotIn("la práctica se para y te pregunta si seguir o parar", self.readme)
        self.assertIn("La práctica ya no se para porque fallen tres pasos seguidos", self.readme)
        # (lo que dice es lo que hace el motor: el freno solo con lo que es de la persona, y en el Asistente nunca)
        import desatasco
        import engine
        self.assertIn("mot != desatasco.DE_ALUMNO", inspect.getsource(engine.Run.give_up))
        self.assertIn("segunda_vuelta", dir(desatasco.Desatasco))

    def test_crea_y_cambia_maquinas_de_virtualbox(self):
        self.assertIn("**Crea y cambia máquinas de VirtualBox.**", self.readme)
        self.assertIn("también se lo puedes pedir a él («pon el ratón en Tableta USB en el servidor»)", self.instalar)
        import vbox
        for op in ("crear", "clonar", "borrar", "memoria", "red", "disco_nuevo", "instantanea", "raton"):
            self.assertIn(op, vbox.OPS, op)
        self.assertEqual(vbox.OPS["raton"].__class__.__name__, "Op")

    def test_el_ajuste_de_reiniciar_una_maquina_colgada_se_dice_como_es(self):
        # (REV-UNION, Asistente 10) lo que puede perder datos se cuenta, con las mismas palabras que la tarjeta y Ajustes
        import desatasco
        web = (RAIZ / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn("Si una máquina se queda colgada", web)
        self.assertIn("**Si una máquina se queda colgada**", self.readme)
        frase = f"«{desatasco.SI_SIEMPRE} · {desatasco.SOLO_ESTA} · {desatasco.NO_REINICIES}»"
        self.assertIn(frase, self.readme)
        self.assertIn("pierde lo que no esté guardado dentro de la máquina", self.readme)
        self.assertIn("Con «Parar y preguntarme» no la reinicia nunca", self.readme)
        self.assertIn("puente", self.readme)      # (lo de VirtualBox que no se ha probado de verdad)

    def test_windows_11_dice_que_no_se_ha_probado_en_uno_real(self):
        self.assertIn("no en un Windows 11 real", self.readme)
        for t in (self.readme, self.instalar):
            self.assertNotRegex(t, r"(?i)probad[oa] en (un )?Windows 11 (real|de verdad)")

    def test_la_tabla_de_archivos_lista_los_modulos_nuevos(self):
        for f in ("`ayuda_orden.py`", "`desatasco.py`", "`consulta.py`", "`vbox.py`", "`testkit_vbox.py`"):
            self.assertIn(f, self.readme, f)
            self.assertTrue((RAIZ / f.strip("`")).is_file(), f)


class Promesas(unittest.TestCase):
    def test_terminal_con_otro_modo_abre_otra_consola(self):
        # steps_term.term_ready: con modo, si la consola de delante no es la que pide (_wrong_kind), abre otra
        terminal = (SKILL / "referencia" / "terminal.md").read_text(encoding="utf-8")
        windows = (SKILL / "referencia" / "windows.md").read_text(encoding="utf-8")
        self.assertNotIn("amb qualsevol mode", terminal)
        self.assertIn("n'obre una de nova", terminal)
        self.assertNotIn('executa "powershell"', windows)

    def test_la_skill_explica_la_barra_delante_de_variable(self):
        terminal = (SKILL / "referencia" / "terminal.md").read_text(encoding="utf-8")
        self.assertIn('"C:\\Users\\\\$USUARI_VM', terminal)

    def test_las_contrasenas_dentro_de_ordenes_se_tachan_como_dice_el_readme(self):
        import ai
        clave = "Practica2027!"
        for orden in (f'echo -e "{clave}\\n{clave}" | sudo passwd alumne1', f'printf "{clave}\\n{clave}\\n" | sudo smbpasswd -a alumne1 -s',
                      f"sudo useradd -m -p $(openssl passwd -6 {clave}) alumne1", f'dsadd user "cn=maria,cn=Users,dc=asix,dc=local" -pwd {clave}',
                      f"CREATE USER 'web'@'localhost' IDENTIFIED BY '{clave}';", f"net use Z: \\\\srv01\\comp /user:maria {clave}",
                      f"net use Z: \\\\srv01\\comp {clave} /user:maria"):
            tachada = ai.mask(orden, ai.secrets_in(orden))
            self.assertNotIn(clave, tachada, orden)
            self.assertNotIn("$(openssl", ai.secrets_in(orden), orden)
        for orden in ("sudo passwd alumne1", "net use Z: /delete", 'echo "hola" | tee notas.txt', 'openssl passwd -6'):
            self.assertEqual(ai.secrets_in(orden), [], orden)

    def test_readme_y_ventana_dicen_lo_mismo_de_las_contrasenas_en_ordenes(self):
        readme = (RAIZ / "README.md").read_text(encoding="utf-8")
        ventana = (RAIZ / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("las más comunes, no todas", readme)
        self.assertNotIn("sí se envía", ventana)
        self.assertIn("no todas las formas", ventana)

    def test_la_skill_avisa_de_las_tres_trampas_vistas_en_las_maquinas(self):
        skill = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        for frase in ("ENTERES", "TOTA la pantalla", "`&` al final", "`sudo passwd X`"):
            self.assertIn(frase, skill)

    def test_obre_se_cuenta_como_es_ahora(self):
        # steps_gui._open: no abre otra vez solo si la VENTANA de delante ya es la del programa (no por un texto suelto)
        textos = [dsl.SPEC["obre"]["ajuda"], (RAIZ / "README.md").read_text(encoding="utf-8")]
        textos += [f.read_text(encoding="utf-8") for f in [SKILL / "SKILL.md"] + sorted((SKILL / "referencia").glob("*.md"))]
        for t in textos:
            self.assertNotIn("ya se ve", t)
            self.assertNotIn("ja es veu, `obre` no obre res", t)
            self.assertNotIn("Si ja es veu abans, NO obre res", t)
        self.assertIn("delante", dsl.SPEC["obre"]["ajuda"])

    def test_la_skill_cuenta_lo_visto_en_las_maquinas_de_verdad(self):
        finestres = (SKILL / "referencia" / "finestres.md").read_text(encoding="utf-8")
        windows = (SKILL / "referencia" / "windows.md").read_text(encoding="utf-8")
        readme = (RAIZ / "README.md").read_text(encoding="utf-8")
        self.assertIn('obre "gnome-control-center network"', finestres)       # el apartado que toca, directamente
        self.assertIn("clic_dret_text", finestres)
        self.assertIn("entrada del menú", finestres)
        self.assertIn('si_veu "', finestres)
        self.assertIn("sense extensió", windows)                              # hosts, lmhosts: desde el Bloc de notas
        self.assertIn("sin IA no se deshace nada", readme)
