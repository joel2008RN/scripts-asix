import testkit  # noqa: F401

import io
import time
import unittest

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import glyphs
import term

MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
PROMPT = "anna@pc:~$ "


def png(img):
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def desktop(lines, cursor=True, light_desk=True, dark_term=True, icons=True):
    """Un escritorio fabricado: una ventana de terminal con `lines`, rótulos de iconos a su izquierda y un buscador a su
    derecha, a la altura del último renglón (lo que antes se mezclaba con la orden)."""
    desk, win = ((225, 225, 225) if light_desk else (35, 40, 60)), ((25, 25, 25) if dark_term else (250, 250, 250))
    ink = (220, 220, 220) if dark_term else (20, 20, 20)
    img = Image.new("RGB", (1000, 560), desk)
    d, f, sans = ImageDraw.Draw(img), ImageFont.truetype(MONO, 16), ImageFont.truetype(SANS, 14)
    d.rectangle([200, 80, 800, 110], fill=(90, 90, 120))                 # barra de título
    d.text((210, 86), "Terminal", font=sans, fill=(255, 255, 255))
    d.rectangle([200, 110, 800, 420], fill=win)
    y = 116 + 22 * len(lines) - 22
    if icons:
        d.text((30, y), "WinZip", font=sans, fill=(0, 0, 0) if light_desk else (255, 255, 255))
        d.text((830, y), "Buscar en", font=sans, fill=(0, 0, 0) if light_desk else (255, 255, 255))
    for n, line in enumerate(lines):
        d.text((206, 116 + 22 * n), line, font=f, fill=ink)
    if cursor:
        x = 206 + int(f.getlength(lines[-1]))
        d.rectangle([x, y + 2, x + 9, y + 19], fill=ink)
    return png(img)


def console(lines):
    """Una consola de texto de Linux dibujada con el propio tipo del sistema (celdas de 8×16)."""
    table = {c: k for k, c in glyphs._console_font().items()}
    img = np.zeros((25 * 16, 80 * 8), np.uint8)
    for r, line in enumerate(lines):
        for c, ch in enumerate(line):
            if ch != " ":
                bits = np.unpackbits(np.frombuffer(table[ch], np.uint8)).reshape(16, 8)
                img[r * 16:(r + 1) * 16, c * 8:(c + 1) * 8] = bits * 170
    return png(Image.fromarray(img).convert("RGB"))


def cells(lines, cursor, cols=60, rows=8):
    """Una terminal con cada letra en su celda de 9×18 (como las de verdad, lo que el lector exacto sabe medir)."""
    img = Image.new("RGB", (6 + cols * 9 + 3, 4 + rows * 18 + 3), (30, 30, 30))
    d, f = ImageDraw.Draw(img), ImageFont.truetype(MONO, 13)
    for r, line in enumerate(lines):
        for c, ch in enumerate(line):
            d.text((6 + c * 9, 4 + r * 18), ch, font=f, fill=(220, 220, 220))
    r, c = cursor
    d.rectangle([6 + c * 9, 4 + r * 18, 6 + c * 9 + 8, 4 + r * 18 + 17], fill=(220, 220, 220))
    return png(img)


def underlined(lines, cursor, under, cols=60):
    """`cells` con un subrayado en la misma fila que el «_», que queda tapado (zsh en la QTerminal de Kali). `under` =
    (renglón, columna donde empieza, columna donde acaba)."""
    img = Image.open(io.BytesIO(cells(lines, cursor, cols)))
    r, c0, c1 = under
    ImageDraw.Draw(img).line([6 + c0 * 9, 4 + r * 18 + 15, 6 + c1 * 9 - 1, 4 + r * 18 + 15], fill=(220, 220, 220))
    return png(img)


class TestIndicador(unittest.TestCase):
    def test_indicadores_con_cursor_y_lecturas_reales(self):
        for t in ("anna@anna:~$", "anna@anna:~$_", "anna@anna:~$ _", "anna@anna:~$~", "anna@anna:~$.", "amna@inna:~s~",
                  "anna@anna:/etc#", "root@srv:~# |", "ubuntuinnaaubuntuinna-VirtualBox:~S",
                  "ubuntuanna@ubuntuanna-Vtrtua LBox:~S", "anna@anna:~5", "C:\\Users\\Anna>", "C: \\Users\\Anna>.",
                  "C:\\Users\\Anna>-", "PS C:\\Windows\\system32>", "Router>", "R1(config-if)#", "Routert#", "mysql>",
                  ">>>", "└─$", "└─#", "L-$", "T$■", "└─$□", "┌──(kali㉿kali)-[~] └─$", "msf6 >",
                  "msf6 exploit(handler) >",
                  "sqlite>", "(venv) anna@anna:~/p$"):
            self.assertTrue(term.is_prompt(t), t)

    def test_lo_que_no_es_indicador(self):
        for t in ("Contraseña:", "anna login:", "--More--", "¿Desea continuar? [S/n]", "network:$", "$",
                  "<BROADCAST,MULTICAST,UP,LOWER_UP>", "15/11/2026  13:30    <DIR>", "Introduzca el nombre:",
                  "hola que tal", "> ", ">>", "anna@anna:~$ ls -la", ""):
            self.assertFalse(term.is_prompt(t), t)

    def test_el_renglon_de_la_orden_no_cuenta(self):
        self.assertFalse(term.is_prompt("anna@anna:~$ sudo -s#", "sudo -s#"))

    def test_prompt_row_y_cabecera_de_kali(self):
        rows = [{"text": t, "x": 0, "y": 16 * n, "h": 16} for n, t in enumerate(["salida", "(kalikali)-[~]", "└─$"])]
        self.assertEqual(term.prompt_row(rows)["text"], "└─$")
        self.assertEqual(term.waiting(["salida", "┌──(kali㉿kali)-[~]"]), "prompt")
        self.assertIsNone(term.prompt_row(["anna@anna:~$ ls", "a.txt b.txt"]))


class TestIndicadorPublico(unittest.TestCase):
    """`term.indicador` (lo usa `ai._terminal`, M1): el indicador de un intérprete de órdenes, también el renglón de
    arriba del de Kali, que `shell` no cuenta; nunca el de otro programa ni el texto de un aviso."""

    def test_indicador(self):
        for t in ("alumne@ubuntu:~$", "alumne@ubuntu:~S", "bash-5.2$", "[root@srv ~]#", "└─$", "C:\\Users\\Ana>",
                  "PS C:\\>", "┌──(kali㉿kali)-[~]", "—(kali kali) - [~]"):
            with self.subTest(t=t):
                self.assertTrue(term.indicador(t))
        self.assertFalse(term.shell("┌──(kali㉿kali)-[~]"))
        for t in ("mysql>", ">>>", "ftp>", "¿Desea continuar?", "Aceptar", "Cancelar", "", "hola que tal"):
            with self.subTest(no=t):
                self.assertFalse(term.indicador(t))


class TestPowerShellPegado(unittest.TestCase):
    """HR-5: el lector pega «PS» a la unidad («PSC:\\Users\\alumne>») o lee espacios de más: sigue siendo el indicador
    libre de PowerShell. Sin romper la consola cmd ni tomar por indicador un renglón de salida que empiece por «PS»."""

    def test_el_caso_real(self):
        rows = ["PS C:\\Users\\alumne> Get-Date -Format yyyy", "2026", "", "PSC:\\Users\\alumne>"]
        self.assertEqual(term.waiting(rows, "Get-Date -Format yyyy"), "prompt")
        self.assertTrue(term.is_prompt("PSC:\\Users\\alumne>"))
        self.assertTrue(term.powershell("PSC:\\Users\\alumne>"))
        self.assertEqual(term.prompt_row(rows), "PSC:\\Users\\alumne>")

    def test_cualquier_numero_de_espacios(self):
        for t in ("PSC:\\>", "PS C:\\Windows\\system32>", "PS   C:\\Users\\alumne>", "ps c:\\users\\alumne>",
                  "P5C:\\Users\\alumne>_", "PSD:\\datos>"):
            with self.subTest(t=t):
                self.assertTrue(term.is_prompt(t))
                self.assertTrue(term.shell(t))
                self.assertTrue(term.powershell(t))
                self.assertEqual(term.waiting(["algo de antes", t]), "prompt")
        self.assertEqual(term.waiting(["PSC:\\Users\\alumne>dir"]), "leftover")      # con algo tecleado detrás

    def test_la_consola_cmd_sigue_igual(self):
        for t in ("C:\\Users\\alumne>", "C: \\Users\\Anna>.", "C:\\Windows\\system32>"):
            with self.subTest(t=t):
                self.assertTrue(term.is_prompt(t))
                self.assertFalse(term.powershell(t))

    def test_salida_que_empieza_por_ps_no_es_indicador(self):
        for t in ("PSComputerName : PC01", "PSVersion 5.1.19041.1", "PS C:\\Users\\alumne", "PSC:\\Users\\alumne",
                  "PSReadLine 2.0.0", "PSDrive C: 40,2 GB", "PS C:\\temp tiene 3 archivos"):
            with self.subTest(t=t):
                self.assertFalse(term.is_prompt(t))
                self.assertFalse(term.powershell(t))
                self.assertNotEqual(term.waiting(["algo de antes", t]), "prompt")


class TestQueEspera(unittest.TestCase):
    def test_cada_caso(self):
        cases = {
            "prompt": ["anna@anna:~$ ", "anna@anna:~$_", "C:\\Windows\\system32>", "R1(config)#", "└─$"],
            "sudo": ["[sudo] password for anna:", "[sudo] contraseña para anna: ", "[sudo: authenticate] Password:",
                     "[sudo: authenticate] Contraseña:", "[sudo] contraseia para ubuntuanna:"],
            "password": ["Contraseña:", "Contrasena:", "Password:", "Contrasenya:", "Nueva contraseña:",
                         "Vuelva a escribir la nueva contrasefia:", "Contrasenia:", "Enter PEM pass phrase:",
                         "anna@10.0.2.5's password:", "Enter passphrase for key '/home/anna/.ssh/id_rsa':"],
            "login": ["anna login:", "metasploitable login: "],
            "more": ["--More--", "--More--(12%)", "-- Más  --", " --More-- "],
            "pager": ["(END)", ":", "lines 1-23", "lines 1-20/20 (END)", "/etc/hostname (END)",
                      "Manual page ls(1) line 1 (press h for help or q to quit)", "Página de manual ls(1) línea 1"],
            "leftover": ["anna@anna:~$ q", "C:\\Users\\Anna>dir", "└─$ ls"],
            "yesno": ["¿Desea continuar? [S/n]", "Do you want to continue? [Y/n]",
                      "Are you sure you want to continue connecting (yes/no/[fingerprint])?"],
            "input": [">", "> ", ">>", "> network:"],
            "question": ["Introduzca el nombre:", "¿Seguro?", "Full Name []:"],
            None: ["PING 8.8.8.8 (8.8.8.8) 56(84) bytes of data.", "64 bytes from 8.8.8.8: icmp_seq=1",
                   "alumne@pc01-VirtualBox: ~", "alumne@pc01: ~"],      # (el título de la ventana: la ~ es la carpeta)
        }
        for want, lines in cases.items():
            for line in lines:
                self.assertEqual(term.waiting(["algo de antes", line]), want, line)

    def test_la_orden_escrita_sin_ejecutar_no_es_resto(self):
        self.assertIsNone(term.waiting(["anna@anna:~$ ls -la"], "ls -la"))
        self.assertEqual(term.waiting(["anna@anna:~$ ls -la"], "pwd"), "leftover")

    def test_zsh_pide_mas_renglones_con_lo_que_falta_cerrar(self):
        """zsh (Kali) no pide los renglones de un bloque con «>» sino con lo que falta cerrar: «heredoc>», «dquote>»,
        «cmdsubst dquote>»; el lector exacto puede dejar el «>» como letra dudosa. Eso no es un indicador (ni de Cisco):
        es «input». Un renglón de salida que acaba en «>» no lo es."""
        u = glyphs.UNKNOWN
        for line in ("heredoc>", "heredoc> ", "heredoc> network:", "dquote>", "quote> 'a b", "cmdsubst dquote>",
                     "for if>", "pipe>", "heredoc" + u, "heredoc" + u + " tee ~/notes.txt >/dev/null <<'FI_ASIX'"):
            self.assertEqual(term.waiting(["algo de antes", line]), "input", line)
            self.assertIsNone(term.prompt_row(["algo de antes", line]), line)
            self.assertFalse(term.is_prompt(line), line)
        for line in ("<html>", "  <body>", "heredocs>", "mi heredoc>", "if x>", "Router>"):
            self.assertNotEqual(term.waiting(["algo de antes", line]), "input", line)
        self.assertEqual(term.waiting(["heredoc> FI_ASIX", "┌──(alumne㉿srv01)-[~]", "└─$"]), "prompt")

    def test_avisos_del_sistema(self):
        self.assertTrue(term.noise("[ 7476.099496] rcu: INFO: rcu_preempt detected stalls"))
        self.assertTrue(term.noise("%LINK-5-CHANGED: Interface FastEthernet0/0, changed state to up"))
        self.assertFalse(term.noise("anna@anna:~$"))
        for misread in ("sSYS-5-CoNFIG_I: Configured from console by console", "8LINEPROTO-5-UPDOWN: Line protocol on Interface",
                        "&SYs-5-coNFIG I:Configured from console"):      # el «%» y las mayúsculas mal leídos en la letra fina
            self.assertTrue(term.noise(misread), misread)
            self.assertEqual(term.waiting(["R2(config-if)#end", "R2#", misread]), "prompt", misread)
        self.assertFalse(term.noise("total 0") or term.noise("anna@pc:~$ ls -1") or term.noise("2-1-3: x"))
        rows = ["drwx------ 2 root root 16384 lost+found", "anna@anna:~$ [ 7476.099496] rcu: INFO: rcu_preempt detected"] \
            + [f"[ 7476.0995{n}] rcu: aviso {n}" for n in range(15)]
        self.assertEqual(term.waiting(rows), "prompt")
        self.assertTrue(term.dirty(rows))
        self.assertFalse(term.dirty(["[ 1.0] rcu: x", "anna@anna:~$"]))
        cisco = ["R1(config-if)#no shutdown", "R1(config-if)#",
                 "%LINEPROTO-5-UPDOWN: Line protocol on Interface FastEthernet0/0, changed state to up for real", "up"]
        self.assertEqual(term.waiting(cisco), "prompt")
        self.assertTrue(term.dirty(cisco))


class TestFoto(unittest.TestCase):
    def test_vuelve_el_indicador_y_no_antes(self):
        before = desktop([PROMPT])
        box = term.area(before)
        row = term.prompt_row(term.tail(before, box, 2))
        photo = term.Photo()
        self.assertTrue(photo.take(before, row, box))
        self.assertIsNotNone(photo.seen(before, box))
        self.assertIsNone(photo.seen(desktop([PROMPT + "ls -la"], cursor=False), box))      # escrita, sin Intro
        self.assertIsNone(photo.seen(desktop([PROMPT + "ls", "a.txt b.txt"]), box))          # a media salida
        done = desktop([PROMPT + "ls", "a.txt b.txt", PROMPT])
        t = time.time()
        self.assertIsNotNone(photo.seen(done, box))
        self.assertLess(time.time() - t, 0.1)

    def test_terminal_atenuada_detras_de_un_cuadro_no_esta_lista(self):
        # un cuadro (como el de Alt+F2) oscurece toda la pantalla: el indicador sigue ahí, pero lo tecleado iría al cuadro
        from PIL import ImageEnhance
        for dark in (True, False):
            before = desktop([PROMPT], dark_term=dark)
            box = term.area(before)
            photo = term.Photo()
            self.assertTrue(photo.take(before, term.prompt_row(term.tail(before, box, 2)), box))
            img = ImageEnhance.Brightness(Image.open(io.BytesIO(before)).convert("RGB")).enhance(0.45)
            ImageDraw.Draw(img).rectangle([380, 220, 640, 330], fill=(54, 54, 54))
            self.assertIsNotNone(photo.seen(before, box))
            self.assertIsNone(photo.seen(png(img), box), dark)


class TestTecleado(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = desktop(["anna@pc:~$ echo hola", "hola", PROMPT])
        cls.after = desktop(["anna@pc:~$ echo hola", "hola", PROMPT + "ls -la /tmp"])
        cls.box = term.area(cls.before)

    def test_bien_tecleada_y_sin_mezclar_los_rotulos_de_al_lado(self):
        r = term.typed(self.before, self.after, "ls -la /tmp", "es", self.box)
        self.assertEqual(r["verdict"], "ok")
        self.assertNotIn("winzip", r["front"])
        self.assertIn("anna@pc", r["front"])
        self.assertNotIn("buscar", r["seen"])

    def test_una_letra_de_menos_no_pasa(self):
        r = term.typed(self.before, self.after, "ls -la /tmpx", "es", self.box)
        self.assertNotEqual(r["verdict"], "ok")
        self.assertTrue(r["short"])

    def test_el_lector_exacto_ve_la_orden_mal_escrita_y_no_la_da_por_buena(self):
        rd, p = glyphs.Reader(), "alumne@pc:~$ "
        before = cells(["echo hola", "hola", p], (2, len(p)))
        good = cells(["echo hola", "hola", p + "ls -la /tmp"], (2, len(p) + 11))
        bad = cells(["echo hola", "hola", p + "ls -al /tmp"], (2, len(p) + 11))
        box = (0, 0) + Image.open(io.BytesIO(before)).size
        self.assertEqual(term.typed(before, good, "ls -la /tmp", "es", box, rd)["verdict"], "ok")
        self.assertTrue(rd.chars)                                    # ha aprendido las letras de la orden
        self.assertIs(rd.check_typed(before, bad, box, "ls -la /tmp")["ok"], False)
        r = term.typed(before, bad, "ls -la /tmp", "es", box, rd)
        self.assertEqual(r["verdict"], "duda")                       # nunca «ok»: se borra y se repite, sin Intro
        self.assertFalse(r["exact"])
        r = term.typed(before, good, "ls -la /tmp", "es", box, rd)
        self.assertEqual((r["verdict"], r["exact"]), ("ok", True))

    def test_letras_que_el_lector_nunca_lee_bien_no_atascan_la_orden(self):
        # con letra pequeña el lector lee siempre «&&» como «66»: el exacto ve las celdas justas, solo le faltan esas
        # letras; se da por buena y las aprende. Con demasiadas letras sin ver, o una que sea otra, nunca «ok».
        from unittest import mock
        p, train = "alumne@pc:~$ ", "chmod 750 /srv/dades; chown root:alumnes /srv/dades"
        cmd = "chmod 750 /srv/dades && chown root:alumnes /srv/dades"
        before = cells(["echo hola", "hola", p], (2, len(p)), cols=70)
        shot = cells(["echo hola", "hola", p + train], (2, len(p) + len(train)), cols=70)
        box = (0, 0) + Image.open(io.BytesIO(before)).size
        real = term._read_band

        def misread(png, band, scale=None):
            return real(png, band, scale).replace("&&", "66")

        def fresh():
            rd = glyphs.Reader()
            self.assertGreater(rd.learn(shot, box, 4 + 2 * 18 + 9, p + train, x=6), 20)
            return rd
        good = cells(["echo hola", "hola", p + cmd], (2, len(p) + len(cmd)), cols=70)
        with mock.patch.object(term, "_read_band", misread):
            rd = fresh()
            self.assertNotIn("&", rd.chars)
            self.assertEqual(term.typed(before, good, cmd, "es", box, None)["verdict"], "duda")   # sin el exacto, duda
            self.assertEqual(term.typed(before, good, cmd, "es", box, rd)["verdict"], "ok")
            self.assertIn("&", rd.chars)                                  # y ya la sabe leer
            # una letra de las aprendidas cambiada por otra: nunca «ok»
            bad = cells(["echo hola", "hola", p + cmd.replace("750", "760")], (2, len(p) + len(cmd)), cols=70)
            self.assertNotEqual(term.typed(before, bad, cmd, "es", box, fresh())["verdict"], "ok")
            # muchos signos sin aprender, bien escritos y con las celdas justas: también (lo que manda son las celdas)
            many = "echo {[(<&&>)]} %% ##"
            shot2 = cells(["echo hola", "hola", p + many], (2, len(p) + len(many)), cols=70)
            self.assertEqual(term.typed(before, shot2, many, "es", box, fresh())["verdict"], "ok")
            # pero con una tecla de más, nunca
            more = cells(["echo hola", "hola", p + many + "#"], (2, len(p) + len(many) + 1), cols=70)
            self.assertNotEqual(term.typed(before, more, many, "es", box, fresh())["verdict"], "ok")

    def test_signos_que_el_lector_no_lee_no_atascan_una_orden_bien_escrita(self):
        # Windows: el lector no lee «~» ni «;» (lee «echo a~b vc #e f g»). La consola es una rejilla: con las celdas
        # justas (tinta y huecos en su sitio), las letras y cifras leídas tal cual y los signos con tinta, la orden está bien
        # escrita aunque el exacto no sepa aún ninguna letra; y aprende los signos para la vez siguiente.
        from unittest import mock
        p, cmd = "C:\\Users\\alumne>", "echo a~b ~c #e ~f ;g"
        before = cells(["Microsoft Windows", "", p], (2, len(p)), cols=70)
        box = (0, 0) + Image.open(io.BytesIO(before)).size
        real = term._read_band

        def misread(png, band, scale=None):
            return real(png, band, scale).replace("~c", "vc").replace("~f", "f").replace(";", "")

        def shot(t):
            return cells(["Microsoft Windows", "", p + t], (2, len(p) + len(t)), cols=70)
        with mock.patch.object(term, "_read_band", misread):
            self.assertEqual(term.typed(before, shot(cmd), cmd, "es", box)["verdict"], "duda")      # sin el exacto, duda
            rd = glyphs.Reader()
            self.assertEqual(term.typed(before, shot(cmd), cmd, "es", box, rd)["verdict"], "ok")
            self.assertTrue({"~", ";", "#"} <= set(rd.chars))                  # los ha aprendido
            r = term.typed(before, shot(cmd), cmd, "es", box, rd)
            self.assertEqual((r["verdict"], r["exact"]), ("ok", True))         # y ya lo comprueba celda a celda
            # una tecla de menos o de más, otro signo, otra letra o el AltGr perdido («4» por «~»): nunca «ok»
            for bad in ("echo a~b ~c #e ~f g", "echo a~b ~c #e ~f ;gg", "echo a~b ~c #e ~f :g", "echo a~b ~c #e ~f ;q",
                        "echo a~b 4c #e ~f ;g"):
                self.assertNotEqual(term.typed(before, shot(bad), cmd, "es", box, glyphs.Reader())["verdict"], "ok", bad)
            # solo signos sin leer que cambian con el otro teclado, y ninguno de los que cambian visto bien: duda
            self.assertNotEqual(term.typed(before, shot("echo ~f;g"), "echo ~f;g", "es", box, glyphs.Reader())["verdict"], "ok")

    def test_otro_teclado_o_mal_escrito_solo_con_prueba(self):
        # Kali: el lector de pantalla lee «&&» como «66» y la «i» como «l», o cree ver el otro teclado; el exacto ve las
        # celdas justas y la mayoría de las letras bien (las «&&», ligadura, no las sabe): ni «no» ni «otro», duda
        from unittest import mock
        p, cmd = "alumne@kali:~$ ", "mkdir -p ~/prova_1 && whoami"
        before = cells(["", p], (1, len(p)), cols=70)
        after = cells(["", p + cmd], (1, len(p) + len(cmd)), cols=70)
        box = (0, 0) + Image.open(io.BytesIO(after)).size
        rd = glyphs.Reader()
        train = p + "mkdir -p ~/prova_1 whoami"
        shot = cells([train], (0, len(train)), cols=70)
        self.assertGreater(rd.learn(shot, box, 4 + 9, train, x=6), 15)
        snap = rd.snapshot()
        for seen in ("mkdlr-p~/prova_166whoaml", "mkdir /p &prova?1 ^^ whoami", "MKDIR -P ~/PROVA_1 && WHOAMI"):
            rd.restore(snap)                                 # (lo que aprende de una vez no vale para la siguiente)
            with mock.patch.object(term, "_read_band", lambda png, band, scale=None, s=seen: p + s):
                v = term.typed(before, after, cmd, "es", box, rd)["verdict"]
            self.assertNotIn(v, ("no", "otro", "mayus"), seen)
        with mock.patch.object(term, "_read_band", lambda png, band, scale=None: p + "mkdir /p &prova?1 ^^ whoami"):
            self.assertEqual(term.typed(before, after, cmd, "es", box)["verdict"], "otro")     # (sin el exacto, como antes)

    def test_nada_si_no_ha_cambiado(self):
        self.assertEqual(term.typed(self.before, self.before, "ls", "es", self.box)["verdict"], "nada")

    def test_consola_exacta(self):
        if not glyphs._console_font():
            self.skipTest("faltan los tipos de la consola")
        b, a = console([PROMPT]), console([PROMPT + "sudo apt update"])
        r = term.typed(b, a, "sudo apt update", "es", (0, 0, 640, 400))
        self.assertEqual((r["verdict"], r["exact"], r["front"], r["left"]), ("ok", True, "anna@pc:~$", len(PROMPT) * 8))
        self.assertEqual(term.typed(b, console([PROMPT + "sudo apt updat"]), "sudo apt update", "es")["short"], True)
        self.assertEqual(term.typed(b, console([PROMPT + "udo apt update"]), "sudo apt update", "es")["verdict"], "duda")
        self.assertEqual(term.typed(b, b, "sudo apt update", "es")["verdict"], "nada")

    def test_consola_orden_que_da_la_vuelta_al_renglon(self):
        if not glyphs._console_font():
            self.skipTest("faltan los tipos de la consola")
        p = "alumne@srv01:~$ "
        cmd = "echo " + "abcdefghij" * 9 + " fin"                  # no cabe en las 80 columnas que quedan
        cut = 80 - len(p)
        b, a = console([p]), console([p + cmd[:cut], cmd[cut:]])
        r = term.typed(b, a, cmd, "es", (0, 0, 640, 400))
        self.assertEqual((r["verdict"], r["seen"]), ("ok", cmd))
        tres = "x" * (cut + 80 + 5)                                    # tres renglones
        a = console([p + tres[:cut], tres[cut:cut + 80], tres[cut + 80:]])
        self.assertEqual(term.typed(b, a, tres, "es", (0, 0, 640, 400))["verdict"], "ok")


class TestRectangulo(unittest.TestCase):
    def test_ventana_oscura_en_escritorio_claro_y_clara_en_oscuro(self):
        for light_desk, dark_term in ((True, True), (False, False)):
            shot = desktop(["anna@pc:~$ ls", "a.txt  b.txt", PROMPT], light_desk=light_desk, dark_term=dark_term)
            box = term.area(shot)
            self.assertIsNotNone(box)
            self.assertTrue(all(abs(a - b) <= 2 for a, b in zip(box, (200, 110, 801, 421))), box)
            self.assertEqual(term.area(shot, hint=(230, 150)), box)

    def test_pantalla_al_doble_con_un_solo_renglon(self):
        img = Image.new("RGB", (2560, 1600), (225, 225, 225))      # (letra al doble: el renglón con el cursor mide 43 px)
        d, f = ImageDraw.Draw(img), ImageFont.truetype(MONO, 34)
        d.rectangle([300, 200, 2200, 1400], fill=(25, 25, 25))
        d.text((312, 214), PROMPT, font=f, fill=(220, 220, 220))
        x = 312 + int(f.getlength(PROMPT))
        d.rectangle([x, 212, x + 20, 254], fill=(220, 220, 220))
        box = term.area(png(img))
        self.assertTrue(box and all(abs(a - b) <= 2 for a, b in zip(box, (300, 200, 2201, 1401))), box)

    def test_una_fila_de_configuracion_no_es_una_terminal(self):
        # Configuración delante: una lista de filas blancas sobre gris; la última, «Proxy   Apagado >», parece un
        # indicador de Cisco («ProxyApagado>»). Una fila de 54 px no es una terminal, ni con la pista de dónde estaba.
        img = Image.new("RGB", (1280, 800), (60, 60, 80))
        d, sans = ImageDraw.Draw(img), ImageFont.truetype(SANS, 15)
        d.rectangle([300, 100, 1150, 700], fill=(235, 235, 235))
        d.text((330, 120), "Red", font=sans, fill=(20, 20, 20))
        for n, (left, right) in enumerate((("Cableada", "Conectado"), ("VPN", "+"), ("Proxy", "Apagado >"))):
            y = 260 + 90 * n
            d.rectangle([516, y, 1074, y + 54], fill=(255, 255, 255))
            d.text((536, y + 18), left, font=sans, fill=(20, 20, 20))
            d.text((1074 - 20 - int(sans.getlength(right)), y + 18), right, font=sans, fill=(20, 20, 20))
        shot = png(img)
        self.assertIsNone(term.area(shot, hint=(540, 460)))
        box = term.area(shot)
        self.assertTrue(box is None or box[3] - box[1] >= 120, box)
        self.assertTrue(term.cisco_only("ProxyApagado>"))
        for t in ("Router>", "R1(config-if)#"):
            self.assertTrue(term.cisco_only(t), t)
        for t in ("ftp>", "DISKPART>", "alumne@pc:~$", "C:\\Users\\alumne>", "mysql>", "texto normal"):
            self.assertFalse(term.cisco_only(t), t)

    def test_consola_de_texto_es_toda_la_pantalla(self):
        if not glyphs._console_font():
            self.skipTest("faltan los tipos de la consola")
        self.assertEqual(term.area(console([PROMPT])), (0, 0, 640, 400))


class TestSalida(unittest.TestCase):
    def test_con_error_y_con_el_indicador_de_vuelta(self):
        if not glyphs._console_font():
            self.skipTest("faltan los tipos de la consola")
        old = ["anna@pc:~$ ls", "a.txt"]
        before = console(old + [PROMPT + "cat /nada"])
        after = console(old + [PROMPT + "cat /nada", "cat: /nada: No existe el archivo o el directorio", PROMPT])
        o = term.output(before, after, (0, 0, 640, 400), "cat /nada")
        self.assertEqual([r["text"] for r in o["rows"]], ["cat: /nada: No existe el archivo o el directorio"])
        self.assertIn("no existe el archivo o el directorio", o["errors"])
        self.assertTrue(o["back"])
        self.assertEqual(o["waiting"], "prompt")
        half = console(old + [PROMPT + "ping -c 4 8.8.8.8", "PING 8.8.8.8 56(84) bytes of data."])
        o = term.output(before, half, (0, 0, 640, 400), "ping -c 4 8.8.8.8")
        self.assertFalse(o["back"])
        self.assertEqual(o["rows"][0]["text"], "PING 8.8.8.8 56(84) bytes of data.")

    def test_aviso_largo_del_nucleo_no_esconde_la_salida(self):
        if not glyphs._console_font():
            self.skipTest("faltan los tipos de la consola")
        p = "alumne@srv01:~$ "
        aviso = "[ 7476.099496] rcu: INFO: rcu_preempt detected stalls on CPUs/tasks: {1-}"   # 74 letras: no da la vuelta
        uid = "uid=1000(alumne) gid=1000(alumne) grupos=1000(alumne),27(sudo)"
        o = term.output(console([p + "id"]), console([p + "id", aviso, uid, "Hecho", p]), (0, 0, 640, 400), "id")
        self.assertEqual([r["text"] for r in o["rows"]], [uid, "Hecho"])
        err = "E: No se ha podido localizar el paquete nginxx"
        o = term.output(console([p + "apt install nginxx"]), console([p + "apt install nginxx", aviso, err, p]),
                        (0, 0, 640, 400), "apt install nginxx")
        self.assertTrue(o["errors"], o)
        largo = aviso + " 2 jiffies s: 7 root: 0 idle=9e2"                          # este sí da la vuelta
        o = term.output(console([p + "id"]), console([p + "id", largo[:80], largo[80:], uid, p]), (0, 0, 640, 400), "id")
        self.assertEqual([r["text"] for r in o["rows"]], [uid])

    def test_salida_leida_con_el_lector(self):
        before = desktop(["anna@pc:~$ id", "uid=1000(anna)", PROMPT + "echo adios"])
        after = desktop(["anna@pc:~$ id", "uid=1000(anna)", PROMPT + "echo adios", "adios", PROMPT])
        o = term.output(before, after, term.area(after), "echo adios")
        self.assertEqual([r["text"] for r in o["rows"]], ["adios"])
        self.assertTrue(o["back"])

    def test_con_las_letras_aprendidas_la_salida_se_lee_exacta(self):
        # el lector de pantalla lee «DESKT0P» y «amb-1letra»; el exacto, que ya conoce la letra, lee lo que pone. Un
        # renglón con celdas que no conoce («├──») lo completa el otro lector, pero lo que el exacto conoce manda.
        from unittest import mock
        p = "alumne@srv01:~$ "
        before = cells(["", p], (1, len(p)), cols=60)
        after = cells(["", p + "tree", "├── DESKTOP-AB5C210", "amb-lletra", p], (4, len(p)), cols=60)
        box = (0, 0) + Image.open(io.BytesIO(after)).size
        rd = glyphs.Reader()
        train = p + "DESKTOP-AB5C210 amb-lletra tree"
        shot = cells([train], (0, len(train)), cols=60)
        self.assertGreater(rd.learn(shot, box, 4 + 9, train, x=6), 20)
        real = term._read_band

        def misread(png, band, scale=None):
            return real(png, band, scale).replace("DESKTOP", "DESKT0P").replace("lletra", "1letra")
        with mock.patch.object(term, "_read_band", misread):
            o = term.output(before, after, box, "tree", reader=rd)
            plain = term.output(before, after, box, "tree")
        rows = o["rows"]
        self.assertEqual([r["text"] for r in rows][1:], ["amb-lletra"])
        self.assertTrue(rows[0]["text"].endswith(" DESKTOP-AB5C210"), rows[0]["text"])
        self.assertNotIn(glyphs.UNKNOWN, rows[0]["text"])
        self.assertEqual([r["exact"] for r in rows], [False, True])
        self.assertIn("amb-1letra", [r["text"] for r in plain["rows"]])     # (sin el exacto, como antes)

    def test_completar_un_renglon_a_medias(self):
        u = glyphs.UNKNOWN
        self.assertEqual(term._merge(u * 3 + " DESKTOP-AB5C210", "|-- DESKT0P-AB5C210"), "|-- DESKTOP-AB5C210")
        self.assertEqual(term._merge(f"cami{u} pla{u}a", "cami6 placa"), "cami6 placa")
        self.assertEqual(term._merge(f"ok {u}{u} fin", "ok fin"), "ok fin")       # lo que el otro no ve, fuera

    def test_errores_y_esperados(self):
        self.assertEqual(term.errors_in("Orden «qpkexec» no encontrada"), ["orden … no encontrada"])
        self.assertIn("unit … not found", term.errors_in("Unit ssh.service not found."))
        self.assertIn("100% perdidos", term.errors_in("(100% perdidos),"))
        self.assertIn("acceso denegado", term.errors_in("Accesodenegado."))
        self.assertEqual(term.errors_in("todo bien"), [])
        out = "Direccion IPv4. . . . . : 22.22.22.100\nMascara de subred . . . : 255.255.255.0"
        self.assertTrue(term.expected(out, "22.22.22.100"))
        self.assertFalse(term.expected(out, "22.22.22.10"))
        self.assertTrue(term.expected(out, "Mascara de subred|Subnet mask"))
        self.assertTrue(term.expected({"text": "passwd: contrasefia actualizada"}, "contraseña actualizada"))
        self.assertFalse(term.expected(out, "Puerta de enlace"))

    def test_esperado_con_las_cifras_en_su_sitio(self):
        # un ping que lo pierde todo no cumple «sin pérdidas»
        pt = "Packets: Sent = 4, Received = 0, Lost = 4 (100% loss),"
        lin = "4 packets transmitted, 0 received, 100% packet loss, time 3060ms"
        win = "Paquetes: enviados = 4, recibidos = 0, perdidos = 4\n(100% perdidos),"
        self.assertFalse(term.expected(pt, "Lost = 0"))
        self.assertFalse(term.expected(lin, "0% packet loss"))
        self.assertFalse(term.expected(win, "perdidos = 0|Lost = 0"))
        self.assertTrue(term.expected("Packets: Sent = 4, Received = 4, Lost = 0 (0% loss),", "Lost = 0"))
        self.assertTrue(term.expected("4 packets transmitted, 4 received, 0% packet loss, time 3004ms", "0% packet loss"))
        self.assertTrue(term.expected("Paquetes: enviados = 4, recibidos = 4, perdidos = 0", "perdidos = 0|Lost = 0"))
        self.assertTrue(term.expected("4 packets transmitted, 4 received, O% packet loss", "0% packet loss"))
        # las cifras, enteras: alumne1 no es alumne10, ni la .1 es la .10
        self.assertFalse(term.expected("alumne10:x:1010:1010::/home/alumne10:/bin/bash", "alumne1"))
        self.assertTrue(term.expected("alumne1:x:1001:1001::/home/alumne1:/bin/bash", "alumne1"))
        self.assertFalse(term.expected("default via 10.10.10.10 dev enp0s3", "default via 10.10.10.1"))
        self.assertTrue(term.expected("    inet 192.168.1.10/24 brd 192.168.1.255 scope global", "inet 192.168.1.10"))
        self.assertTrue(term.expected("    inet l92.168.1.10/24 brd 192.168.1.255 scope global", "inet 192.168.1.10"))
        # las palabras cortas también se miran, y como palabra entera
        self.assertFalse(term.expected("lo UNKNOWN 127.0.0.1/8\nenp0s3 DOWN", "UP"))
        self.assertTrue(term.expected("lo UNKNOWN 127.0.0.1/8\nenp0s3 UP 10.0.0.5/24", "UP"))
        self.assertFalse(term.expected("Error: fallo total", "OK"))
        self.assertFalse(term.expected("", "Sí"))
        self.assertFalse(term.expected("From 10.0.0.1 icmp_seq=1 Destination Host Unreachable", "reachable"))
        self.assertTrue(term.expected("Active: active (running) since Tue", "active (running)"))
        self.assertTrue(term.expected("Accesodenegado.", "Acceso denegado|Access is denied"))
        # un renglón que llega al borde sigue en el siguiente
        rows = {"text": "", "rows": [{"text": "4 packets transmitted, 4 received, 0% pack", "full": True},
                                     {"text": "et loss, time 3004ms", "full": False}]}
        self.assertTrue(term.expected(rows, "0% packet loss"))

    def test_esperado_con_acentos_que_el_lector_no_conoce(self):
        # el lector lee «ó» como «6», «ñ» como «n», «ç» como «c», «ü» como «u» y «l·l» como «l-l» o «ll»
        want = "camió plaça España pingüí"
        for seen in ("cami6 placa Espana pingui", "camio placa Espana pingui", "camió plaça España pingüí"):
            self.assertTrue(term.expected({"text": seen}, want), seen)
        for seen in ("col-legi", "collegi", "col·legi"):
            self.assertTrue(term.expected(seen, "col·legi"), seen)
        # lo demás, igual de exigente
        self.assertFalse(term.expected("camión", "camio"))
        self.assertFalse(term.expected("cami6n", "camió"))
        self.assertFalse(term.expected("cam6 placa", "camió plaça"))
        self.assertFalse(term.expected("versió 10", "versió 1"))


class TestOrdenes(unittest.TestCase):
    def test_reinicia_o_apaga(self):
        for cmd in ("reboot", "sudo reboot", "shutdown -r now", "systemctl reboot", "init 6", "shutdown /r /t 0",
                    "Restart-Computer", "sudo apt update && sudo reboot"):
            self.assertEqual(term.restarts(cmd), "reboot", cmd)
        for cmd in ("poweroff", "halt", "shutdown -h now", "shutdown now", "systemctl poweroff", "init 0",
                    "shutdown /s /t 0", "Stop-Computer"):
            self.assertEqual(term.restarts(cmd), "poweroff", cmd)
        for cmd in ("shutdown -c", "shutdown /a", "shutdown /l", "ls", "echo reboot"):
            self.assertIsNone(term.restarts(cmd), cmd)

    def test_se_queda_abierta_y_paginadores(self):
        for cmd in ("sudo -i", "sudo -s", "sudo su", "ssh anna@10.0.2.5", "nano a.txt", "mysql -u root -p", "crontab -e",
                    "sudo fdisk /dev/sda", "nc -lvp 4444", "python3 -m http.server", "ping -t 8.8.8.8", "cat a | less",
                    "tail -f /var/log/syslog", "sudo -u postgres psql"):
            self.assertTrue(term.stays_open(cmd), cmd)
        for cmd in ("ls -la", "sudo fdisk -l", "mysql -u root -e 'show databases'", "sudo apt update", "crontab -l"):
            self.assertFalse(term.stays_open(cmd), cmd)
        self.assertTrue(term.is_pager("man ls"))
        self.assertTrue(term.is_pager("cat /etc/services | more"))
        self.assertFalse(term.is_pager("ls"))
        self.assertTrue(term.asks_sudo("sudo apt update"))
        self.assertTrue(term.asks_sudo("echo hola | sudo tee a"))
        self.assertTrue(term.asks_sudo("cd /tmp && sudo ls"))
        self.assertFalse(term.asks_sudo("echo sudo"))

    def test_cisco(self):
        steps = [("Router>", "enable", "Router#"), ("Router>", "en", "Router#"), ("Router#", "configure terminal",
                 "Router(config)#"), ("Router#", "conf t", "Router(config)#"), ("Router(config)#", "hostname R1",
                 "R1(config)#"), ("R1(config)#", "interface fa0/0", "R1(config-if)#"), ("R1(config)#", "int range fa0/1-4",
                 "R1(config-if-range)#"), ("R1(config-if)#", "exit", "R1(config)#"), ("R1(config)#", "router rip",
                 "R1(config-router)#"), ("R1(config)#", "line vty 0 4", "R1(config-line)#"), ("R1(config-line)#", "end",
                 "R1#"), ("R1(config)#", "exit", "R1#"), ("R1#", "disable", "R1>")]
        for prompt, cmd, want in steps:
            self.assertEqual(term.cisco_next(prompt, cmd), want, (prompt, cmd))
        for prompt, cmd in (("R1(config-if)#", "ip address 10.0.0.1 255.0.0.0"), ("R1#", "show ip route"),
                            ("R1(config-if)#", "interface fa0/1"), ("Router>", "ping 10.0.0.1")):
            self.assertIsNone(term.cisco_next(prompt, cmd), (prompt, cmd))



def _pwsh(rows, size=(1280, 800), box=(55, 31, 1255, 752), at=None, mark=True):
    """Una consola grande de Windows (PowerShell, fondo azul) con `rows` arriba (o desde `at`) y, ENCIMA de su esquina
    de abajo a la derecha, la marca de agua translúcida de Windows sin activar."""
    img = Image.new("RGB", size, (20, 60, 110))
    d, f, sans = ImageDraw.Draw(img), ImageFont.truetype(MONO, 15), ImageFont.truetype(SANS, 15)
    d.rectangle([box[0], box[1] - 30, box[2], box[1]], fill=(255, 255, 255))
    d.rectangle(box, fill=(1, 36, 86))
    y = box[1] + 4 if at is None else at
    for line in rows:
        d.text((box[0] + 2, y), line, font=f, fill=(238, 238, 238))
        y += 16
    if mark:
        w, h = size
        d.text((w - 326, h - 115), "Activar Windows", font=sans, fill=(120, 130, 150))
        d.text((w - 326, h - 91), "Ve a Configuración para activar Windows.", font=sans, fill=(120, 130, 150))
    return png(img)


def _cmd(rows, box=(190, 213, 1150, 693), size=(1280, 800), mark=True, extra=None):
    """Una consola negra de Windows (cmd, renglones cada 16 px, barra de desplazamiento clara a la derecha) sobre el
    escritorio azul, con `rows` hasta abajo del todo y, ENCIMA de la esquina de abajo a la derecha de la pantalla, la
    marca de agua de verdad: letra blanca a medio transparentar (gris sobre la consola, azul claro sobre el escritorio).
    Con la caja por defecto la consola cruza la esquina, como en la máquina de verdad. `extra` = (x, y, texto, tamaño):
    algo más pintado encima (un aviso)."""
    img = Image.new("RGB", size, (1, 92, 199))
    d, f = ImageDraw.Draw(img), ImageFont.truetype(MONO, 13)
    d.rectangle([box[0], box[1] - 30, box[2] + 16, box[1]], fill=(255, 255, 255))
    d.rectangle([box[0], box[1], box[2], box[3]], fill=(12, 12, 12))
    d.rectangle([box[2], box[1], box[2] + 16, box[3]], fill=(240, 240, 240))
    y = box[3] - 29 - 16 * (len(rows) - 1)
    for line in rows:
        d.text((box[0], y), line, font=f, fill=(204, 204, 204))
        y += 16
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    dl = ImageDraw.Draw(layer)
    if mark:
        w, h = size
        dl.text((w - 327, h - 119), "Activar Windows", font=ImageFont.truetype(SANS, 17), fill=(255, 255, 255, 120))
        dl.text((w - 328, h - 95), "Ve a Configuración para activar Windows.", font=ImageFont.truetype(SANS, 13),
                fill=(255, 255, 255, 120))
    if extra:
        dl.text(extra[:2], extra[2], font=ImageFont.truetype(SANS, extra[3]), fill=(255, 255, 255, 200))
    return png(Image.alpha_composite(img.convert("RGBA"), layer).convert("RGB"))


def _wt(lines, size=(1024, 768), win=(26, 26, 1010, 700), desk=(0, 0, 0), light=True, cursor=True, admin=False, px=15):
    """El Terminal de Windows 11 (la app de pestañas que abre cmd y PowerShell): la pestaña activa es del color del
    fondo de la terminal y va pegada a él, la ventana tiene las esquinas redondeadas y un borde de 1 px, el cursor es
    una barra y no hay barra de título."""
    img = Image.new("RGB", size, desk)
    d, f, sans = ImageDraw.Draw(img), ImageFont.truetype(MONO, px), ImageFont.truetype(SANS, 12)
    for k, name in enumerate(("Papelera", "Edge")):
        d.rectangle((14, 20 + 80 * k, 46, 52 + 80 * k), fill=(90, 150, 220))
        d.text((6, 56 + 80 * k), name, font=sans, fill=(255, 255, 255))
    x0, y0, x1, y1 = win
    strip = (232, 232, 232) if light else (32, 32, 32)
    d.rounded_rectangle(win, 8, fill=(12, 12, 12), outline=(110, 110, 110))
    d.rounded_rectangle((x0 + 1, y0 + 1, x1 - 1, y0 + 40), 8, fill=strip)
    d.rectangle((x0 + 1, y0 + 20, x1 - 1, y0 + 40), fill=strip)
    d.rounded_rectangle((x0 + 8, y0 + 8, x0 + 248, y0 + 48), 6, fill=(12, 12, 12))      # la pestaña activa
    d.rectangle((x0 + 18, y0 + 17, x0 + 32, y0 + 31), fill=(1, 86, 180))
    d.text((x0 + 40, y0 + 16), ("Administrador: " if admin else "") + "Windows PowerShell", font=sans,
           fill=(255, 255, 255))
    ink = (40, 40, 40) if light else (230, 230, 230)
    d.text((x0 + 262, y0 + 12), "+   v", font=ImageFont.truetype(SANS, 15), fill=ink)
    d.text((x1 - 120, y0 + 10), "—      □      ✕", font=sans, fill=ink)
    step, y = int(px * 1.35), y0 + 52
    for k, line in enumerate(lines):
        d.text((x0 + 10, y), line, font=f, fill=(204, 204, 204))
        if cursor and k == len(lines) - 1:
            w = d.textlength(line, font=f)
            d.rectangle((x0 + 10 + w, y + 1, x0 + 11 + w, y + step - 3), fill=(255, 255, 255))
        y += step
    d.rectangle((0, size[1] - 48, size[0], size[1]), fill=(28, 32, 40))      # la barra de tareas
    return png(img)


WT_NEW = ["Windows PowerShell", "Copyright (C) Microsoft Corporation. Todos los derechos reservados.", "",
          "PS C:\\Users\\alumne> "]


class TestTerminalDeWindows11(unittest.TestCase):
    """Visto de verdad (30-12): en un Windows 11 el motor decía «No he conseguido abrir una terminal» con una
    PowerShell abierta delante. Dos causas: la pestaña activa del Terminal de Windows es del color del fondo y va
    pegada a él (la primera semilla de la rejilla caía en la pestaña y se tiraba toda la zona), y las esquinas
    redondeadas de la ventana se leían como un renglón más, el último, que tapaba el indicador."""

    def test_se_ve_la_terminal_aunque_la_semilla_caiga_en_la_pestana(self):
        for kw in ({}, {"light": False}, {"desk": (0, 99, 177)}, {"admin": True}, {"win": (60, 60, 1160, 700)},
                   {"size": (1920, 1080), "win": (100, 80, 1500, 900), "px": 18}):
            with self.subTest(kw):
                box = term.area(_wt(WT_NEW, **kw), os_kind="windows")
                self.assertIsNotNone(box)
                top = kw.get("win", (26, 26, 1010, 700))[1] + 41              # justo debajo de la tira de pestañas
                self.assertLessEqual(abs(box[1] - top), 8)
                self.assertGreaterEqual(box[3] - box[1], 500)

    def test_la_semilla_en_un_saliente_solo_vale_con_body(self):
        img = term._img(_wt(WT_NEW))[0]
        self.assertIsNone(term._fill(img, (40, 40))[0])                       # (40, 40) cae en la pestaña activa
        self.assertEqual(term._fill(img, (40, 40), body=True)[0], (27, 67, 1010, 700))
        self.assertEqual(term._fill(img, (500, 400))[0], (27, 67, 1010, 700))  # desde dentro, lo de siempre

    def test_las_esquinas_redondeadas_no_son_un_renglon(self):
        for kw in ({}, {"cursor": False}, {"light": False}, {"desk": (0, 99, 177)}, {"px": 12}):
            with self.subTest(kw):
                shot = _wt(WT_NEW, **kw)
                rows = term.tail(shot, term.area(shot, os_kind="windows"), 3)
                self.assertEqual(term.waiting(rows), "prompt")
                self.assertTrue(term.powershell(term._text(term.prompt_row(rows) or rows[-1])))

    def test_que_es_una_mota_de_esquina(self):
        mota = np.zeros((200, 300), bool)
        mota[192:200, 0:8] = True                # toca el lado izquierdo y el de abajo y cabe en la esquina
        mota[0:6, 294:300] = True                # y otra arriba a la derecha
        self.assertFalse(term._uncorner(mota).any())
        letra = np.zeros((200, 300), bool)
        letra[184:197, 0:9] = True               # una letra pegada al lado izquierdo, pero no al de abajo
        raya = np.zeros((200, 300), bool)
        raya[198:200, 0:120] = True              # un subrayado largo: se sale del cuadro de la esquina
        for other in (letra, raya):
            self.assertTrue((term._uncorner(other) == other).all())
        self.assertIs(term._uncorner(letra), letra)                           # sin motas, la misma tinta

    def test_la_foto_del_indicador_vuelve_a_verse(self):
        """`Photo.seen` es el atajo de cada paso («el indicador ha vuelto», sin leer): con las esquinas redondeadas contadas
        como un renglón más no lo veía NUNCA en Windows 11, cada orden iba por el camino lento y, con una sesión ssh
        dentro, el camino lento daba la ventana por «equivocada» y abría otra."""
        png = _wt(WT_NEW)
        box = term.area(png)
        photo = term.Photo()
        self.assertTrue(photo.take(png, term.prompt_row(term.tail(png, box, 2)), box))
        self.assertIsNotNone(photo.seen(png, box))
        self.assertIsNotNone(photo.seen(_wt(WT_NEW, cursor=False), box))            # el cursor parpadea
        self.assertIsNone(photo.seen(_wt(WT_NEW[:-1] + [WT_NEW[-1] + "dir"]), box))  # algo tecleado: aún no ha vuelto
        back = _wt(WT_NEW[:-1] + [WT_NEW[-1] + "hostname", "PC-W11", WT_NEW[-1]])
        self.assertIsNotNone(photo.seen(back, box))                                 # la orden ha acabado

    def test_que_es_un_indicador_de_windows(self):
        for text in ("PS C:\\Users\\alumne>", "PSC:\\Users\\anna> dir", "C:\\Users\\anna>", "C:\\>", "C:>"):
            self.assertTrue(term.windows_prompt(text), text)
        for text in ("alumne@srv01:~$", "root@srv01:/etc# ls", "[alumne@srv01 ~]$", "└─$", "Router#", "", None):
            self.assertFalse(term.windows_prompt(text), text)


class TestMarcaDeAgua(unittest.TestCase):
    """Windows sin activar pinta «Activar Windows / Ve a Configuración…» encima de todo: no es texto de la consola."""

    def test_consola_grande_con_la_marca_encima_esta_libre(self):
        p = _pwsh(["Windows PowerShell", "Copyright (C) Microsoft Corporation.", "", "PS C:\\Users\\alumne>"])
        box = term.area(p, os_kind="windows")
        rows = term.tail(p, box, 6)
        self.assertEqual(term.waiting(rows), "prompt", [r["text"] for r in rows])
        self.assertIsNotNone(term.prompt_row(rows))
        self.assertFalse(any("ndows" in r["text"] and "ctiv" in r["text"] for r in rows))

    def test_la_marca_en_el_mismo_renglon_que_el_indicador(self):
        lines = ["linea %d de la salida" % n for n in range(40)] + ["C:\\Users\\alumne>"]
        p = _pwsh(lines, at=752 - 16 * len(lines) - 26)
        rows = term.tail(p, (55, 31, 1255, 752), 6)
        self.assertEqual(term.waiting(rows), "prompt", [r["text"] for r in rows])
        before = _pwsh(lines[:-2] + ["C:\\Users\\alumne>echo hola"], at=752 - 16 * len(lines) - 26 + 16)
        o = term.output(before, p, (55, 31, 1255, 752), "echo hola")
        self.assertTrue(o["back"], o["last"])
        self.assertFalse(any("ndows" in r["text"] for r in o["rows"]), [r["text"] for r in o["rows"]])

    def test_un_renglon_suelto_a_la_derecha_lejos_de_todo_no_es_de_la_consola(self):
        p = _pwsh(["C:\\Users\\alumne>"], mark=False)
        img = Image.open(io.BytesIO(p))
        ImageDraw.Draw(img).text((900, 600), "Aviso flotante", font=ImageFont.truetype(SANS, 15), fill=(200, 200, 200))
        rows = term.tail(png(img), (55, 31, 1255, 752), 6)
        self.assertEqual(term.waiting(rows), "prompt", [r["text"] for r in rows])

    def test_la_salida_alineada_a_la_derecha_si_cuenta(self):
        p = _pwsh(["C:\\Users\\alumne>dir", "                                               12 archivos", "C:\\Users\\alumne>"],
                  mark=False)
        rows = term.tail(p, (55, 31, 1255, 752), 6)
        self.assertEqual(len(rows), 3, [r["text"] for r in rows])

    ROWS = ["C:\\Users\\alumne>dir C:\\no-existe", "No se encuentra el archivo", "", "C:\\Users\\alumne>"]

    def test_la_consola_cruza_la_esquina_y_la_marca_no_es_su_ultimo_renglon(self):
        # (pasó de verdad: con media esquina negra y media azul la marca no se veía y «Activarwindows» era el último
        # renglón: la terminal quedaba «ocupada» para siempre)
        p = _cmd(self.ROWS)
        mark = term._mark(p)
        self.assertIsNotNone(mark)
        self.assertTrue(mark[0] <= 955 and mark[1] <= 684 and mark[2] >= 1218 and mark[3] >= 718, mark)
        box = term.area(p, os_kind="windows")
        rows = term.tail(p, box, 6)
        self.assertEqual(term.waiting(rows), "prompt", [r["text"] for r in rows])
        self.assertFalse(any("ndows" in r["text"] for r in rows), [r["text"] for r in rows])

    def test_la_marca_sale_igual_con_el_escritorio_vacio_y_con_la_consola_donde_caiga(self):
        empty = term._mark(_cmd(self.ROWS, box=(100, 100, 700, 500)))
        self.assertIsNotNone(empty)
        for box in ((190, 213, 1150, 693), (190, 213, 1150, 686), (190, 213, 1150, 700), (190, 213, 1150, 712),
                    (300, 300, 1240, 730), (190, 213, 1010, 693)):
            mark = term._mark(_cmd(self.ROWS, box=box))
            self.assertIsNotNone(mark, box)
            self.assertTrue(all(abs(a - b) <= 12 for a, b in zip(mark, empty)), (box, mark, empty))

    def test_la_salida_que_sigue_bajo_la_marca_y_una_pregunta_cuentan(self):
        p = _cmd(self.ROWS[:-1] + ["C:\\Users\\alumne>del *.txt", "C:\\Users\\alumne\\*.txt, ¿Desea continuar (S/N)? "])
        rows = term.tail(p, term.area(p, os_kind="windows"), 6)
        self.assertEqual(term.waiting(rows), "yesno", [r["text"] for r in rows])
        p = _cmd(self.ROWS + ["   Respuesta desde 10.0.0.1: bytes=32 tiempo<1m TTL=64"])
        rows = term.tail(p, term.area(p, os_kind="windows"), 6)
        self.assertIsNone(term.waiting(rows), [r["text"] for r in rows])

    def test_algo_pintado_debajo_del_indicador_fuera_de_la_rejilla_no_es_de_la_consola(self):
        # sin reconocer el letrero: un aviso de otra letra, muy a la derecha y fuera de la rejilla de 16 px
        p = _cmd(self.ROWS, mark=False, extra=(760, 685, "Nueva notificación", 17))
        self.assertIsNone(term._mark(p))
        rows = term.tail(p, (190, 213, 1150, 693), 6)
        self.assertEqual(term.waiting(rows), "prompt", [r["text"] for r in rows])
        self.assertIsNotNone(term.prompt_row(rows))
        # en la rejilla, con la letra de la consola, sí es de la consola (aunque empiece a la derecha)
        p = _cmd(self.ROWS + [" " * 70 + "12 archivos"], box=(190, 213, 1150, 709), mark=False)
        rows = term.tail(p, (190, 213, 1150, 709), 6)
        self.assertIsNone(term.waiting(rows), [r["text"] for r in rows])


class TestErroresCoreutils(unittest.TestCase):
    """HR-12: los coreutils nuevos (uutils) dicen algunos fallos con otras palabras («mkdir: /home: El archivo existe»).
    Cada fallo, en inglés, castellano y catalán; y ninguna frase nueva sale en la salida normal de las órdenes de siempre."""

    def test_el_caso_real(self):
        self.assertEqual(term.errors_in("mkdir: /home: El archivo existe"), ["el archivo existe"])

    def test_cada_fallo_en_los_tres_idiomas(self):
        salidas = {
            "file exists": ["mkdir: cannot create directory '/home': File exists", "mkdir: /home: File exists"],
            "el archivo existe": ["mkdir: /home: El archivo existe"],
            "el fitxer existeix": ["mkdir: /home: El fitxer existeix"],
            "el archivo ya existe": ["mkdir: no se puede crear el directorio «/home»: El archivo ya existe"],
            "el fitxer ja existeix": ["mkdir: no es pot crear el directori «/home»: El fitxer ja existeix"],
            "no se puede crear": ["touch: no se puede crear '/x/y': No existe el archivo o el directorio"],
            "no es pot crear": ["touch: no es pot crear '/x/y'"], "cannot create": ["bash: /etc/x: cannot create"],
            "directory not empty": ["rmdir: failed to remove 'd': Directory not empty"],
            "el directorio no esta vacio": ["rmdir: d: El directorio no está vacío"],
            "el directori no es buit": ["rmdir: d: El directori no és buit"],
            "not a directory": ["cd: notas.txt: Not a directory"], "no es un directorio": ["cd: notas.txt: No es un directorio"],
            "no es un directori": ["cd: notas.txt: No és un directori"],
            "is a directory": ["cat: /etc: Is a directory"], "es un directorio": ["cat: /etc: Es un directorio"],
            "es un directori": ["cat: /etc: És un directori"],
            "invalid argument": ["chmod: /x: Invalid argument"], "argumento invalido": ["ln: x: Argumento inválido"],
            "argument no valid": ["ln: x: Argument no vàlid"],
            "invalid option": ["ls: invalid option -- 'z'"], "opcion invalida": ["ls: opción inválida -- «z»"],
            "opcio no valida": ["ls: opció no vàlida -- «z»"],
            "unrecognized option": ["ls: unrecognized option '--zz'"], "opcion no reconocida": ["ls: opción no reconocida «--zz»"],
            "opcio no reconeguda": ["ls: opció no reconeguda «--zz»"],
            "missing operand": ["mkdir: missing operand"], "falta un operando": ["mkdir: falta un operando"],
            "falta un operand": ["mkdir: falta un operand"],
        }
        for error, textos in salidas.items():
            for t in textos:
                with self.subTest(t=t):
                    self.assertIn(error, term.errors_in(t))
        for fila in term._COREUTILS:
            self.assertEqual(len(fila), 3)
            self.assertTrue(set(fila) <= set(term.ERRORS))

    def test_cada_fallo_una_vez(self):
        """Uno que sale dentro de otro más largo no se repite en el aviso."""
        self.assertEqual(term.errors_in("cd: x: No es un directorio"), ["no es un directorio"])
        self.assertEqual(term.errors_in("mkdir: x: El archivo ya existe"), ["el archivo ya existe"])
        self.assertEqual(sorted(term.errors_in("rmdir: d: El directorio no está vacío\ncat: x: Permiso denegado")),
                         ["el directorio no esta vacio", "permiso denegado"])

    def test_sin_falsos_avisos(self):
        normales = [
            # ls -l
            "total 12\ndrwxr-xr-x 2 alumne alumne 4096 dic 24 10:00 Documentos\n-rw-r--r-- 1 alumne alumne 220 dic 24 "
            "10:00 notas.txt\nlrwxrwxrwx 1 root root 7 abr 22 bin -> usr/bin",
            # ip a
            "1: lo: <LOOPBACK,UP,LOWER_UP> mtu 65536 qdisc noqueue state UNKNOWN group default qlen 1000\n"
            "    inet 127.0.0.1/8 scope host lo\n2: enp0s3: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc fq_codel "
            "state UP\n    link/ether 08:00:27:ab:cd:ef brd ff:ff:ff:ff:ff:ff\n    inet 10.0.2.15/24 brd 10.0.2.255 scope "
            "global dynamic enp0s3\n       valid_lft 86393sec preferred_lft 86393sec",
            # systemctl status
            "● ssh.service - OpenBSD Secure Shell server\n     Loaded: loaded (/usr/lib/systemd/system/ssh.service; enabled; "
            "preset: enabled)\n     Active: active (running) since Tue 2026-12-24 10:00:00 CET; 5min ago\n       Docs: "
            "man:sshd(8)\n   Main PID: 812 (sshd)\n      Tasks: 1 (limit: 4608)\n     CGroup: /system.slice/ssh.service\n"
            "dic 24 10:00:00 srv sshd[812]: Server listening on 0.0.0.0 port 22.",
            # apt-get install (castellano, catalán, inglés)
            "Leyendo lista de paquetes... Hecho\nCreando árbol de dependencias... Hecho\nLeyendo la información de estado... "
            "Hecho\ntree ya está en su versión más reciente (2.1.1-2).\nSe instalarán los siguientes paquetes NUEVOS:\n  "
            "tree\n0 actualizados, 1 nuevos se instalarán, 0 para eliminar y 0 no actualizados.\n(Leyendo la base de datos "
            "... 74263 ficheros o directorios instalados actualmente.)\nDesempaquetando tree (2.1.1-2) ...\nConfigurando "
            "tree (2.1.1-2) ...\nProcesando disparadores para man-db (2.12.0-4build2) ...",
            "S'està llegint la llista de paquets… Fet\nS'està construint l'arbre de dependències… Fet\nS'instal·laran els "
            "paquets NOUS següents:\n  tree\nS'està configurant tree (2.1.1-2)…",
            "Reading package lists... Done\nBuilding dependency tree... Done\nThe following NEW packages will be installed:\n"
            "  tree\n(Reading database ... 74263 files and directories currently installed.)\nSetting up tree (2.1.1-2) ...",
            # df -h (castellano, catalán, inglés)
            "S.ficheros     Tamaño Usados  Disp Uso% Montado en\ntmpfs            197M   1,1M  196M   1% /run\n/dev/sda2"
            "         24G   9,8G   13G  44% /",
            "Sistema de fitxers Mida En ús Lliure Ús% Muntat a\n/dev/sda2 24G 9,8G 13G 44% /",
            "Filesystem      Size  Used Avail Use% Mounted on\n/dev/sda2        24G  9.8G   13G  44% /",
        ]
        for t in normales:
            with self.subTest(t=t[:30]):
                self.assertEqual(term.errors_in(t), [])


class TestDato(unittest.TestCase):
    def test_ip_mac_y_puerta_de_enlace(self):
        ip_a = ["2: enp0s3: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc fq_codel state UP",
                "    link/ether 08:00:27:ab:cd:ef brd ff:ff:ff:ff:ff:ff",
                "    inet 10.0.2.15/24 brd 10.0.2.255 scope global dynamic enp0s3"]
        self.assertEqual(term.pick(ip_a, "ip", "inet"), "10.0.2.15")
        self.assertEqual(term.pick(ip_a, "mac", "link/ether"), "08:00:27:ab:cd:ef")
        self.assertEqual(term.pick(ip_a, "ip"), "10.0.2.15")
        win = ["Adaptador de Ethernet Ethernet:", "   Dirección IPv4. . . . . . . . . . . . . . : 22.22.22.50",
               "   Máscara de subred . . . . . . . . . . . . : 255.255.255.0",
               "   Puerta de enlace predeterminada . . . . . :", "                                       22.22.22.1",
               "   Dirección física. . . . . . . . . . . . . : O8-00-27-AB-CD-EF"]
        self.assertEqual(term.pick(win, "ip", "Dirección IPv4|IPv4 Address"), "22.22.22.50")
        self.assertEqual(term.pick(win, "ip", "Puerta de enlace|Default Gateway"), "22.22.22.1")
        self.assertEqual(term.pick(win, "mac", "física"), "08-00-27-AB-CD-EF")
        self.assertEqual(term.pick([{"text": "Direcci6n IPv4. . . : 22.22.22.l00"}], "ip", "Dirección IPv4"), "22.22.22.100")
        self.assertEqual(term.pick(["uid=1000(anna) gid=1000(anna)"], "re:uid=(\\d+)"), "1000")
        self.assertEqual(term.pick(["Nombre de host: PC-ANNA"], "paraula", "Nombre de host"), "PC-ANNA")
        self.assertIsNone(term.pick(win, "ip", "Servidor DNS"))


def _scrolled(bar=True, tree=False):
    """Una terminal de GNOME llena de `date +%S`, con la barrita de desplazamiento (3 px, a la derecha) junto a los 6
    últimos renglones; con `tree`, rayas «│ ├ └» seguidas pegadas al texto, a la izquierda."""
    bg, fg = (48, 10, 36), (230, 230, 230)
    img = Image.new("RGB", (700, 12 * 18 + 8), bg)
    d, f = ImageDraw.Draw(img), ImageFont.truetype(MONO, 13)
    p = "alumne@pc01:~$ "
    lines = []
    for k in range(5):
        lines += [p + "date +%S", str(10 + 11 * k)]
    lines += [p + "tree", p]
    for r, line in enumerate(lines):
        d.text((6, 4 + 18 * r), line, font=f, fill=fg)
    if tree:
        x = 10
        d.line([x, 4 + 18 * 2 + 9, x, 4 + 18 * 7 + 9], fill=fg)       # «│» de arriba abajo, con brazos «├──» y «└──»
        for r in range(2, 8):
            d.line([x, 4 + 18 * r + 9, x + 12, 4 + 18 * r + 9], fill=fg)
    if bar:
        d.rectangle([700 - 7, 4 + 18 * 6, 700 - 5, 12 * 18 + 6], fill=(89, 59, 80))
    return png(img)


class TestBarraDeDesplazamiento(unittest.TestCase):
    def test_la_barrita_no_parte_los_renglones(self):
        box = (0, 0, 700, 12 * 18 + 8)
        clean, barred = _scrolled(bar=False), _scrolled()
        self.assertEqual([b[:2] for b in term._bands(barred, box)], [b[:2] for b in term._bands(clean, box)])
        rows = term.tail(barred, box, 4)
        self.assertEqual([r["text"] for r in rows], [r["text"] for r in term.tail(clean, box, 4)])
        self.assertEqual(term.waiting(rows), "prompt")
        self.assertIsNotNone(term.prompt_row(rows))
        photo = term.Photo()
        self.assertTrue(photo.take(clean, rows[-1], box))
        self.assertIsNotNone(photo.seen(barred, box))

    def test_las_rayas_de_tree_se_quedan(self):
        shot = _scrolled(bar=False, tree=True)
        g = term._img(shot)[1]
        ink = np.abs(g.astype(np.int16) - term._bg(g)) > term.INK
        self.assertTrue((term._unbar(ink) == ink).all())


def colored(rows, cursor=None, inside="", cols=60):
    """Una terminal de celdas 9×18 con colores: cada renglón, una lista de (texto, color). `inside`: la letra que se ve
    oscura dentro del cursor (la sugerencia de zsh)."""
    img = Image.new("RGB", (6 + cols * 9 + 3, 4 + max(8, len(rows) + 1) * 18 + 3), (30, 30, 30))
    d, f = ImageDraw.Draw(img), ImageFont.truetype(MONO, 13)
    for r, segs in enumerate(rows):
        c = 0
        for text, color in segs:
            for ch in text:
                d.text((6 + c * 9, 4 + r * 18), ch, font=f, fill=color)
                c += 1
    if cursor:
        r, c = cursor
        d.rectangle([6 + c * 9, 4 + r * 18, 6 + c * 9 + 8, 4 + r * 18 + 17], fill=(220, 220, 220))
        d.text((6 + c * 9, 4 + r * 18), inside, font=f, fill=(30, 30, 30))
    return png(img)


BLUE, LIGHT, GREY, GREEN, VIOLET = (80, 140, 240), (220, 220, 220), (95, 100, 112), (90, 220, 90), (190, 110, 230)


class TestKali(unittest.TestCase):
    def test_la_sugerencia_gris_de_zsh_no_esta_tecleada(self):
        # tecleado «ls -l»; zsh sugiere en gris «a /etc/hosts» y el cursor tapa la «a» (sale oscura dentro)
        p = [("alumne@pc01:~$ ", BLUE)]
        before = colored([[("ok", LIGHT)], p], (1, 15))
        after = colored([[("ok", LIGHT)], p + [("ls -l", LIGHT), ("a /etc/hosts", GREY)]], (1, 20), inside="a")
        box = (0, 0) + Image.open(io.BytesIO(after)).size
        rows = term.tail(after, box)
        self.assertEqual(term._split(rows[-1]["text"])[1], "ls -l")
        self.assertIsNone(term.waiting(rows, "ls -l"))               # la orden puesta, sin ejecutar
        self.assertEqual(term.typed(before, after, "ls -l", "es", box)["verdict"], "ok")
        self.assertNotEqual(term.typed(before, after, "ls -la /etc/hosts", "es", box)["verdict"], "ok")
        self.assertNotEqual(term.typed(before, after, "ls -la /etc/hosts", "es", box, glyphs.Reader())["verdict"], "ok")
        # lo tecleado del mismo color que lo de detrás del cursor (un editor, una orden a medio corregir) sí cuenta
        same = colored([[("ok", LIGHT)], p + [("ls -l", LIGHT), ("a /etc/hosts", LIGHT)]], (1, 20), inside="a")
        self.assertIn("hosts", term.tail(same, box)[-1]["text"])

    def _ip(self, user, sign):
        head = [("┌──(", GREEN), (user + "@kali", BLUE), (")-[", GREEN), ("~", LIGHT), ("]", GREEN)]
        cmd = "ip -4 -br addr"
        lines = [head, [("└─", GREEN), (sign + " ", BLUE), (cmd, LIGHT)],
                 [("lo               ", LIGHT), ("UNKNOWN        ", GREY), ("127.0.0.1/8", VIOLET)],
                 [("eth0             ", LIGHT), ("UP             ", GREEN), ("10.0.2.15/24", VIOLET)],
                 [], head, [("└─", GREEN), (sign + " ", BLUE)]]
        before = colored(lines[:2], (1, 4 + len(cmd)))
        after = colored(lines, (6, 4))
        return before, after, (0, 0) + Image.open(io.BytesIO(after)).size, cmd

    def test_columnas_con_sus_huecos_y_el_indicador_de_dos_renglones(self):
        import re
        for user, sign in (("alumne", "$"), ("root", "#")):
            before, after, box, cmd = self._ip(user, sign)
            out = term.output(before, after, box, cmd)
            texts = [r["text"] for r in out["rows"]]
            self.assertEqual(len(texts), 2, texts)                    # ni la cabecera ni el «└─$» de debajo
            self.assertTrue(re.search(r"UNKNOWN\s+127\.0\.0\.1/8", texts[0]), texts)
            self.assertTrue(re.search(r"\bUP\s+10\.0\.2\.15/24", texts[1]), texts)
            self.assertTrue(term.expected(out, "eth0 UP"))
            self.assertTrue(out["back"])
            self.assertEqual(out["errors"], [])
            rows = term.tail(after, box)
            self.assertEqual(term.waiting(rows), "prompt")
            self.assertIsNotNone(term.prompt_row(rows))

    def test_guion_bajo_tapado_por_el_subrayado_no_es_un_fallo(self):
        # dentro de un heredoc zsh subraya la primera palabra de cada renglón en la fila del «_», que se queda sin
        # tinta: el lector exacto (aún sin el «_» aprendido) ve las celdas justas y comprueba las demás letras; el de
        # pantalla lee un espacio o nada en su sitio. No es un fallo; una tecla perdida o cambiada sigue sin ser «ok»
        p, line = "heredoc> ", "mi_variable"
        before = cells([p], (0, len(p)))
        box = (0, 0) + Image.open(io.BytesIO(before)).size
        rd = glyphs.Reader()
        train = p + "mivariable"
        self.assertGreater(rd.learn(cells([train], (0, len(train))), box, 4 + 9, train, x=6), 8)
        snap = rd.snapshot()

        def shot(t):
            return underlined([p + t], (0, len(p + t)), (0, len(p), len(p + t)))
        self.assertEqual(term.typed(before, shot(line), line, "es", box, rd)["verdict"], "ok")
        for bad in ("mivariable", "mi-variable", "mi?variable", "mi__variable"):
            rd.restore(snap)
            self.assertNotEqual(term.typed(before, shot(bad), line, "es", box, rd)["verdict"], "ok", bad)
        rd.restore(snap)
        self.assertNotEqual(term.typed(before, shot(line), line, "es", box)["verdict"], "ok")     # sin el exacto, no se sabe

    def test_el_lector_exacto_pone_los_huecos_de_las_columnas(self):
        u = glyphs.UNKNOWN
        self.assertEqual(term._merge(u * 2 + " " * 15 + "UNKNOWN" + " " * 8 + u * 10 + "8", "loUNKNOWN127.0.0.1/8"),
                         "lo UNKNOWN 127.0.0.1/8")
        self.assertEqual(term._merge(u * 4 + " " * 13 + u * 2 + " " * 13 + u * 13 + "24", "eth0UP22.22.22.101/24"),
                         "eth0 UP 22.22.22.101/24")
        self.assertEqual(term._merge(u * 3 + " dir", "├── dir"), "├── dir")              # (como antes)

    def test_la_raya_baja_no_es_un_renglon(self):
        # la «_» de «a~b_c-d» queda 1 px por debajo de su renglón: no es un renglón aparte («=»)
        img = Image.new("RGB", (6 + 30 * 9, 4 + 4 * 18), (30, 30, 30))
        d, f = ImageDraw.Draw(img), ImageFont.truetype(MONO, 13)
        d.text((6, 4), "a~b c-d", font=f, fill=LIGHT)
        d.text((6, 4 + 18), "/etc/network  /usr/share/doc", font=f, fill=LIGHT)
        ys = [y for y in range(4, 22) if any(img.getpixel((x, y))[0] > 100 for x in range(6, 70))]
        d.line([(6 + 27, ys[-1] + 2), (6 + 34, ys[-1] + 2)], fill=LIGHT)
        shot = png(img)
        box = (0, 0) + img.size
        self.assertEqual(len(term._bands(shot, box)), 2)
        self.assertEqual([r["text"].replace(" ", "") for r in term.tail(shot, box)][-1], "/etc/network/usr/share/doc")


class TestPocasSinConfirmar(unittest.TestCase):
    """`_few_unsure` (nota de E2, R2): una mayúscula o una tilde que el lector exacto aún no conoce no se da por vista
    solo porque el otro lector, que compara sin mayúsculas ni tildes, lea lo mismo (y así `learn` no aprende «v» como «V»)."""

    def test_mayuscula_o_tilde_sin_confirmar_no_vale(self):
        for texto, visto in (("Videos", "videos"), ("vídeos", "videos")):
            with self.subTest(texto=texto):
                self.assertFalse(term._few_unsure({"unsure": [0, 1]}, texto, "es", visto))

    def test_minuscula_sin_confirmar_leida_tal_cual_si_vale(self):
        self.assertTrue(term._few_unsure({"unsure": [0]}, "videos", "es", "videos"))



class TestIndicadorPeladoHR19(unittest.TestCase):
    """(HR-19, visto de verdad) El «C:\\>» del Command Prompt de un PC de Packet Tracer se lee «C:>» o «C:(>»: con eso la
    terminal «seguía ocupada» y la orden no se escribía nunca."""

    def test_el_indicador_sin_la_barra_es_un_indicador(self):
        for t in ("C:>", "C:(>", "C:|>", "C: >", "C:\\>", "c:>", "C:1>", "C:l>"):
            self.assertTrue(term.is_prompt(t), t)

    def test_con_la_orden_detras_no_esta_libre(self):
        for t in ("C:>ipconfig", "C:(>ping 192.168.1.1"):
            self.assertFalse(term.is_prompt(t), t)

    def test_no_se_toma_por_indicador_un_renglon_cualquiera(self):
        for t in ("Nota: mira >", "C:ab>", "IP: 1>2", "Reply from 10.0.0.1: bytes=32 time<1ms TTL=128", "a: b: c >"):
            self.assertFalse(term.is_prompt(t), t)


class FaltanPermisosM1(unittest.TestCase):
    """(M1) Reconocer que a una orden le faltaban permisos de administrador y saber si poner sudo delante es correcto."""

    def test_los_mensajes_de_ubuntu_en_tres_idiomas(self):
        for t in ("cat: /srv/projecte5/notes.txt: Permission denied", "cat: /srv/x: Permiso denegado",
                  "cat: /srv/x: S'ha denegat el permís", "kill: (812) - Operation not permitted",
                  "kill: (812) - Operación no permitida", "kill: (812) - L'operació no és permesa",
                  "E: Unable to acquire the dpkg frontend lock (/var/lib/dpkg/lock-frontend), are you root?",
                  "E: No se pudo bloquear el directorio de administración, ¿es usted superusuario?",
                  "mount: only root can do that", "ERROR: You need to be root to run this script"):
            self.assertTrue(term.needs_root(t), t)
            # (REV-10) ya no se mira aquí `errors_in`: el aviso de errores de siempre ve solo lo que veía antes de M1
            # (`SudoBienPuestoREV.test_los_errores_nuevos_de_m1_no_estan_en_errors`)
        for t in ("Reunió dilluns a les 10", "cat: /srv/x: No such file or directory", "drwxrwx--- 2 root projecte"):
            self.assertFalse(term.needs_root(t), t)

    def test_sudo_delante_solo_donde_es_correcto(self):
        self.assertEqual(term.with_sudo("cat /srv/projecte5/notes.txt"), "sudo cat /srv/projecte5/notes.txt")
        self.assertEqual(term.with_sudo("ls -ld '/srv/a b'"), "sudo ls -ld '/srv/a b'")
        self.assertEqual(term.with_sudo("useradd -m alumne5"), "sudo useradd -m alumne5")
        for cmd in ("sudo cat x", "su - alumne5", "cd /srv/projecte5", "source ~/.bashrc", ". ~/.profile", "export A=1",
                    "alias x=ls", "ll /root", "echo hola > /srv/x", "echo hola >> /srv/x", "sort < /srv/x",
                    "cat /srv/x | wc -l", "mkdir /srv/a && ls", "ls; id", "sleep 9 &", "echo $(cat /srv/x)",
                    "echo `id`", "./guion.sh", "/srv/x/notes.txt", "LANG=C ls /root", "ssh alumne@10.0.0.2",
                    "cat 'sin cerrar", "", "cat a\nid"):
            self.assertEqual(term.with_sudo(cmd), "", cmd)



class SudoBienPuestoREV(unittest.TestCase):
    """(REV-10, REV-11, REV-1b, REV-12) Lo que la pestaña «Código» ve como error no cambia; sudo nunca delante de
    intérpretes, editores ni órdenes que preguntan; saber cuándo la terminal pasa a ser de otro usuario o equipo; y si la
    lectura ha encontrado el renglón de la orden."""

    def test_los_errores_nuevos_de_m1_no_estan_en_errors(self):
        for t in ("ERROR: You need to be root to run this script", "mount: only root can do that",
                  "E: Unable to acquire the dpkg frontend lock (/var/lib/dpkg/lock-frontend), are you root?",
                  "cat: /srv/x: S'ha denegat el permís", "kill: (812) - L'operació no és permesa"):
            self.assertEqual(term.errors_in(t), [], t)
            self.assertTrue(term.needs_root(t), t)
        self.assertEqual(term.errors_in("cat: /srv/x: Permission denied"), ["permission denied"])      # ya estaban
        self.assertEqual(term.errors_in("cat: /srv/x: Permiso denegado"), ["permiso denegado"])

    def test_nunca_sudo_delante_de_interpretes_editores_ni_lo_que_pregunta(self):
        for cmd in ("bash script.sh", "sh -c 'echo hola'", "dash x.sh", "zsh", "python3 x.py", "python x.py",
                    "python3.12 x.py", "perl x.pl", "ruby x.rb", "node x.js", "visudo", "vipw", "vigr", "crontab -e",
                    "passwd alumne5", "nano /etc/hosts", "vi /etc/hosts", "vim /etc/hosts", "less /var/log/syslog",
                    "more /etc/passwd", "man ls", "apt install apache2", "apt-get remove apache2", "apt purge x",
                    "apt upgrade", "apt full-upgrade", "apt-get dist-upgrade", "apt autoremove", "dpkg -i x.deb",
                    "dpkg --purge x"):
            self.assertEqual(term.with_sudo(cmd), "", cmd)
        for cmd in ("apt install -y apache2", "apt-get --yes remove x", "apt --assume-yes upgrade", "apt-get -qy install x",
                    "apt update", "apt list --installed", "dpkg -l"):
            self.assertEqual(term.with_sudo(cmd), "sudo " + cmd, cmd)

    def test_ordenes_que_cambian_la_sesion(self):
        for cmd in ("su", "su - alumne2", "sudo -i", "sudo -s", "sudo su", "sudo su - alumne2", "sudo bash", "sudo",
                    "ssh alumne@10.0.0.2", "docker exec -it web bash", "lxc exec c1 -- bash", "newgrp projecte",
                    "cat 'sin cerrar"):
            self.assertTrue(term.changes_session(cmd), cmd)
        for cmd in ("cat /srv/x", "sudo cat /srv/x", "sudo -u alumne2 cat /srv/x", "docker ps", "ls -l /home"):
            self.assertFalse(term.changes_session(cmd), cmd)

    def test_lo_que_hace_su_trabajo_y_vuelve_no_cambia_la_sesion(self):
        """(Práctica real del 25-12.) Tras `sudo sh -c "echo … > archivo"` la terminal sigue siendo la del alumno: si
        contara como cambio de sesión, ya no se repetiría nada con sudo en lo que queda de terminal."""
        for cmd in ('sudo sh -c "echo \'Reunió dilluns a les 10\' > /srv/projecte5/notes.txt"', "sudo bash -c 'ls /root'",
                    "sudo bash guion.sh", "su -c 'id' alumne2", "su alumne2 -c id", "ssh alumne@10.0.0.2 hostname",
                    "ssh -p 2222 alumne@10.0.0.2 'ls -l'", "sudo -i ls /root", "docker exec web ls",
                    "kubectl exec pod -- ls", "echo x | sudo tee /srv/a", "runuser -u alumne2 -- id", "chroot /mnt ls",
                    "docker run -d --name web nginx", "sudo sh -c 'a && b; c'", "", "ssh alumne@10.0.0.2 -p 22 hostname",
                    "LANG=C sudo cat /srv/x", "sudo env LANG=C cat /srv/x", "timeout 10 ls /srv", "tmux"):
            self.assertFalse(term.changes_session(cmd), cmd)
        for cmd in ("cd /tmp && sudo -i", "ssh -t alumne@10.0.0.2 sudo -i", "sudo -u alumne2 bash", "sudo -u alumne2 -i",
                    "sudo bash -l", "runuser -l alumne2", "chroot /mnt", "/usr/bin/sudo -i", "sudo sh",
                    "ssh alumne@10.0.0.2 bash", "kubectl exec -it pod -- bash", "ls; su - alumne2", "sudo -E bash",
                    "ssh alumne@10.0.0.2 -t", "ssh alumne@10.0.0.2 -p 22", "sudo env bash", "LANG=C su -", "time sudo -i",
                    "nohup sudo -s", "timeout 10 su - alumne2", "sudo tmux", "sudo nice -n 5 bash", "env sudo su"):
            self.assertTrue(term.changes_session(cmd), cmd)

    def test_permisos_en_numero_son_los_que_ls_escribe_con_letras(self):
        """(Práctica real del 25-12.) `ls -ld carpeta` + `ha_de_sortir "2770"`: `ls` lo enseña como «drwxrws---»."""
        self.assertEqual([term.perm_string(x) for x in ("2770", "644", "1777", "4755", "750", "0770", "6644")],
                         ["rwxrws---", "rw-r--r--", "rwxrwxrwt", "rwsr-xr-x", "rwxr-x---", "rwxrwx---", "rwSr-Sr--"])
        self.assertEqual([term.perm_string(x) for x in ("99", "abc", "", "27700", "8")], [""] * 5)
        una = "drwxrws--- 2 root copias 4096 Dec 25 01:31 /srv/copias7"
        self.assertTrue(term.expected(una, "2770"))
        self.assertTrue(term.expected({"rows": [{"text": una}], "text": una}, "2770"))
        self.assertTrue(term.expected(una, "755|2770"))
        self.assertTrue(term.expected("total 4\n-rw-r--r-- 1 root root 5 Dec 25 01:31 a.txt", "644"))
        self.assertTrue(term.expected("drwxrw5--- 2 root copias 4096 Dec 25 01:31 /srv/copias7", "2770"))      # (s leída 5)
        for otra in ("770", "2775", "750", "0770"):      # otros permisos: no
            self.assertFalse(term.expected(una, otra), otra)
        varios = una + "\n-rw-r--r-- 1 root root 5 Dec 25 01:31 a.txt"      # no se sabe de cuál se habla
        self.assertFalse(term.expected(varios, "2770"))
        self.assertFalse(term.expected("cat: /srv/x: Permission denied", "644"))
        self.assertFalse(term.expected("", "644"))
        self.assertTrue(term.expected("  File: /srv/copias7\nAccess: (2770/drwxrws---)  Uid: (0/root)", "2770"))      # (stat)

    def test_un_error_del_sistema_vale_igual_en_el_idioma_de_la_maquina(self):
        """De verdad (25-12): la comprobación esperaba el mensaje en inglés y el servidor lo escribió en castellano."""
        salida = "ls: no se puede acceder a '/srv/noexisteix8/notes.txt': No existe el archivo o el directorio\n"
        self.assertTrue(term.expected(salida, "No such file or directory|No s'ha trobat el fitxer o el directori"))
        self.assertTrue(term.expected("bash: /srv/x/y.txt: Permiso denegado\n", "Permission denied"))
        self.assertFalse(term.expected(salida, "Permission denied"))
        self.assertFalse(term.expected("total 0\n", "No such file or directory"))

    def test_el_punto_asterisco_pide_los_trozos_en_orden_y_distintos(self):
        """REV5: con «.*» se daba por bueno un renglón con los trozos al revés, o con uno solo repetido."""
        self.assertFalse(term.expected("1000 x root\n", "root.*1000"))
        self.assertTrue(term.expected("root x 1000\n", "root.*1000"))
        self.assertFalse(term.expected("todo ok\n", "ok.*ok"))
        self.assertTrue(term.expected("ok y otra vez ok\n", "ok.*ok"))
        self.assertFalse(term.expected("root\n1000\n", "root.*1000"))      # (cada uno en su renglón: no)

    def test_un_punto_asterisco_en_la_comprobacion_es_lo_que_sea(self):
        """(Práctica real del 25-12.) `cat -n` + `ha_de_sortir "1.*tornavisos 12"`: no es una expresión regular, pero el que
        lo escribe quiere decir «un 1 y, más allá, tornavisos 12» en el mismo renglón."""
        out = "     1  tornavisos 12\n     2  alicates 7"
        for wanted in ("1.*tornavisos 12", "2.*alicates 7", "2 .* alicates", "1.+tornavisos", "x|2.*?alicates 7"):
            self.assertTrue(term.expected(out, wanted), wanted)
        for wanted in ("3.*alicates 7", "1.*alicates 7", "2.*tornavisos 12", "1.*martell", ".*", "9.*"):
            self.assertFalse(term.expected(out, wanted), wanted)
        self.assertTrue(term.expected("patron: a.*b", "a.*b"))      # (y si de verdad sale escrito así, también)

    def test_output_dice_si_ha_encontrado_el_renglon_de_la_orden(self):
        if not glyphs._console_font():
            self.skipTest("faltan los tipos de la consola")
        box = (0, 0, 640, 400)
        shot = console([PROMPT + "cat /srv/x", "cat: /srv/x: Permission denied", PROMPT])
        self.assertTrue(term.output(None, shot, box, "cat /srv/x")["found"])
        shot = console(["cat: /srv/x: Permission denied", PROMPT])      # restos de otra orden; la de ahora no se ve
        self.assertFalse(term.output(None, shot, box, "ls /srv")["found"])


class TestCursorDeRaya(unittest.TestCase):
    """El cursor del Terminal de Windows 11 es una raya fina detrás de lo tecleado. Leída con el renglón, el lector la
    tomaba por una letra más («ipconfigl», «cd .:») y una orden bien tecleada parecía mal escrita."""

    def last(self, typed, **kw):
        shot = _wt(WT_NEW[:-1] + [WT_NEW[-1] + typed], **kw)
        return term.tail(shot, term.area(shot, os_kind="windows"), 2)[-1]["text"].strip()

    def test_lo_tecleado_se_lee_sin_la_raya(self):
        for px in (15, 18, 23):
            for typed in ("ipconfig", "cd ..", "hostname"):
                with self.subTest(px=px, typed=typed):
                    self.assertTrue(self.last(typed, px=px).endswith(typed), self.last(typed, px=px))

    def test_que_es_la_raya_del_cursor(self):
        ink = np.zeros((19, 120), bool)
        ink[4:14, 2:60] = True                       # lo de antes (unas letras)
        raya = ink.copy()
        raya[0:19, 70] = True                        # la raya: 1 px, lisa, de todo el alto
        self.assertEqual(term._bar_cursor(raya), 70)
        baja = ink.copy()
        baja[2:17, 70:72] = True                     # al 78 % y de 2 px
        self.assertEqual(term._bar_cursor(baja), 70)
        for name, cut in (("la «l» con su pata", lambda m: (m.__setitem__((slice(0, 15), 70), True),
                                                            m.__setitem__((slice(13, 15), slice(70, 74)), True))),
                          ("la «I» con remates", lambda m: (m.__setitem__((slice(2, 15), 71), True),
                                                            m.__setitem__((2, slice(69, 74)), True),
                                                            m.__setitem__((14, slice(69, 74)), True))),
                          ("la «i» partida", lambda m: (m.__setitem__((slice(2, 4), 70), True),
                                                        m.__setitem__((slice(6, 15), 70), True))),
                          ("una raya corta («-» de pie)", lambda m: m.__setitem__((slice(8, 12), 70), True))):
            m = ink.copy()
            cut(m)
            self.assertIsNone(term._bar_cursor(m), name)
        self.assertIsNone(term._bar_cursor(ink))     # sin nada detrás

    def test_sin_cursor_a_la_vista_el_palo_de_la_d_no_es_la_raya(self):
        """Con el cursor apagado (en su parpadeo) o sin cursor, el palo derecho de una «d» o una «q» parecía la raya del
        cursor pegada a la letra y se cortaba: «pwd» se leía «pwc», «cd» «cc», «ssh -q» «ssh -0»."""
        for size in (14, 16):
            f = ImageFont.truetype(MONO, size)
            asc, desc = f.getmetrics()
            ch, cw = asc + desc + 2, int(round(f.getlength("M")))
            for cmd in ("pwd", "cd", "id", "find", "ls -ld", "sed", "ssh -q", "cmd", "ping -q", "hostname"):
                lines = ["ls -la /etc", "total 12", "alumne@UbuntuSrv:~$ " + cmd]
                img = Image.new("RGB", (6 + 70 * cw + 3, 4 + (len(lines) + 2) * ch + 3), (30, 30, 30))
                d = ImageDraw.Draw(img)
                for r, line in enumerate(lines):
                    for c, letter in enumerate(line):
                        d.text((6 + c * cw, 4 + r * ch), letter, font=f, fill=(220, 220, 220))
                with self.subTest(size=size, cmd=cmd):
                    got = term.tail(png(img), (0, 0) + img.size, 2)[-1]["text"].strip()
                    self.assertTrue(got.endswith(cmd), got)

    def test_si_lo_tecleado_acaba_en_barra_vertical_no_se_corta(self):
        shot = _wt(WT_NEW[:-1] + [WT_NEW[-1] + "dir"])
        band = term._bands(shot, term.area(shot, os_kind="windows"))[-1]
        self.assertIsNotNone(term._typed_end(shot, band))
        self.assertIsNone(term._typed_end(shot, band, bar=False))


class TestCabeceraDePing(unittest.TestCase):
    """La cabecera de ping en Windows acaba en «:» pero no pregunta nada: tomada por pregunta, se cancelaba el ping
    con Ctrl+C antes de que saliera ninguna respuesta."""

    def test_no_es_una_pregunta(self):
        for text in ("Haciendo ping a 192.168.56.10 con 32 bytes de datos:", "Pinging 10.0.0.1 with 32 bytes of data:",
                     "Haciendo ping a srv01 [192.168.56.10] con 32 bytes de datos:",
                     "Fem ping a 10.0.0.1 amb 32 bytes de dades:"):
            row = {"text": text, "x": 0.0, "y": 0.0, "h": 16.0, "w": 300.0}
            self.assertIsNone(term.waiting([row]), text)
            self.assertFalse(term._ask(text), text)
        for text in ("Nombre de usuario:", "Escriba el nombre del archivo:"):
            self.assertEqual(term.waiting([{"text": text, "x": 0.0, "y": 0.0, "h": 16.0, "w": 300.0}]), "question")


class PreguntaSinRespuesta(unittest.TestCase):
    """Una orden pregunta algo que el guion no contesta: qué se puede contestar con Intro sin el alumno, qué nunca, qué
    teclearía la IA para sí y para no, y cuándo la orden aún no ha hecho nada."""

    def test_intro_solo_con_lo_que_propone_la_pregunta(self):
        for q in ("¿Desea continuar? [S/n]", "Do you want to continue? [Y/n]", "¿Es correcta la información? [S/n] ",
                  "Nombre completo []:", "Country Name (2 letter code) [AU]:", "Room Number []: "):
            self.assertTrue(term.default_enter(q), q)
        for q in ("¿Desea continuar? [s/N]", "Do you want to continue? [y/N]", "¿Sobrescribir? (S/N)", "Nombre completo:",
                  "Are you sure you want to continue connecting (yes/no/[fingerprint])?", "Escriba el valor:", ""):
            self.assertFalse(term.default_enter(q), q)

    def test_nunca_un_secreto_ni_lo_que_borra_o_pierde_algo(self):
        self.assertEqual(term.ask_risk("Nombre completo []:", "adduser alumne1"), "")
        self.assertEqual(term.ask_risk("Do you want to continue? [Y/n]", "sudo apt install -y tree",
                                       ["0 upgraded, 1 newly installed, 0 to remove and 3 not upgraded."]), "")
        self.assertEqual(term.ask_risk("Is the information correct? [Y/n]", "adduser bob"), "")      # (in-FORMAT-ion, no)
        for q, cmd, rows in (("Clave de acceso []:", "x", ()), ("Enter PIN [1234]:", "x", ()), ("Passphrase []:", "x", ()),
                             ("cp: ¿sobrescribir 'b.txt'? (s/n)", "cp -i a.txt b.txt", ()),
                             ("rm: remove regular file 'notas.txt'?", "rm -i notas.txt", ()),
                             ("¿Desea continuar? [S/n]", "sudo apt remove tree", ()),
                             ("¿Desea continuar? [S/n]", "sudo apt autoremove", ()),
                             ("¿Desea continuar? [S/n]", "sudo apt install tree", ["Los siguientes paquetes se ELIMINARÁN:"]),
                             ("Do you want to continue? [Y/n]", "sudo apt upgrade", ["The following packages will be REMOVED:"]),
                             ("Proceed? [Y/n]", "sudo rm -r /srv/web", ()), ("¿Reiniciar ahora? [S/n]", "x", ()),
                             ("", "ls", ())):
            self.assertTrue(term.ask_risk(q, cmd, rows), (q, cmd))
        # (los renglones pueden venir como los da la lectura de la terminal)
        self.assertTrue(term.ask_risk("[Y/n]", "x", [{"text": "The following packages will be REMOVED:"}]))

    def test_un_corchete_de_eleccion_con_dos_puntos_no_es_un_campo(self):
        # (REV-UNION 4) «[s/N]:» con Intro diría «no»; «[yes/no]:» no propone nada: ninguno se contesta con Intro
        for q in ("¿Desea continuar? [s/N]:", "Continue [y/N]:", "Continue [y/n]:", "Guardar [yes/no]:", "Room [1/2]:",
                  "¿Seguro? [si/no]: "):
            self.assertFalse(term.default_enter(q), q)
        for q in ("¿Desea continuar? [S/n]:", "Home directory [/home/bob]:", "Country Name (2 letter code) [AU]:"):
            self.assertTrue(term.default_enter(q), q)

    def test_sobreescribir_con_las_dos_grafias_y_en_catalan(self):
        # (REV-UNION 2) «sobrescribir» y «sobreescribir» (las dos se ven), «sobreescriure» en catalán, «Reformat»
        for q in ("¿Sobreescribir el archivo existente? [S/n]", "¿Sobrescribir el archivo existente? [S/n]",
                  "Voleu sobreescriure el fitxer? [S/n]", "Overwrite file? [Y/n]", "Reformat the disk? [Y/n]"):
            self.assertTrue(term.ask_risk(q, "mytool --go"), q)

    def test_apt_que_elimina_aunque_la_cabecera_quede_lejos_o_solo_se_vea_el_resumen(self):
        # (REV-UNION 3) la cabecera a más de 15 renglones, o solo el resumen «N to remove» / «N para eliminar»
        lejos = ["Los siguientes paquetes se ELIMINARÁN:"] + [f"  p{k}" for k in range(20)] + ["0 actualizados, 0 nuevos"]
        self.assertTrue(term.ask_risk("¿Desea continuar? [S/n]", "sudo apt install nuevo", lejos))
        for resumen in ("0 upgraded, 1 newly installed, 4 to remove and 0 not upgraded.",
                        "0 actualizados, 1 nuevos se instalarán, 2 para eliminar y 0 no actualizados.",
                        "0 actualitzats, 1 nous s'instal·laran, 3 per eliminar i 0 no actualitzats."):
            self.assertTrue(term.ask_risk("¿Desea continuar? [S/n]", "sudo apt install nuevo", [resumen]), resumen)
        self.assertEqual(term.ask_risk("Do you want to continue? [Y/n]", "sudo apt install nuevo",
                                       ["0 upgraded, 1 newly installed, 0 to remove and 3 not upgraded."]), "")

    def test_secretos_en_catalan_y_rm_con_su_ruta(self):
        # (REV-UNION 9) «clau», «frase de pas»; `/bin/rm`
        for q in ("Introdueix la clau [ ]:", "Frase de pas []:"):
            self.assertTrue(term.ask_risk(q, "x"), q)
        self.assertTrue(term.ask_risk("Proceed? [Y/n]", "/bin/rm -ri /srv/web"))

    def test_lo_que_se_teclea_para_si_y_para_no_sale_de_la_pregunta(self):
        self.assertEqual(term.answer_keys("¿Añadir al grupo? [s/n]"), ("s", "n"))
        self.assertEqual(term.answer_keys("Do you want to continue? [Y/n]"), ("y", "n"))
        self.assertEqual(term.answer_keys("Are you sure you want to continue connecting (yes/no/[fingerprint])?"),
                         ("yes", "no"))
        self.assertEqual(term.answer_keys("Voleu continuar? [S/n]"), ("s", "n"))
        for q in ("Nombre completo []:", "¿Qué grupo?", "Elige (a/b)", "Room [1/2]:"):
            self.assertEqual(term.answer_keys(q), ("", ""), q)

    def test_la_confirmacion_de_antes_de_empezar(self):
        for q in ("¿Desea continuar? [S/n]", "Do you want to continue? [Y/n]", "Voleu continuar? [S/n]",
                  "Are you sure you want to continue connecting (yes/no/[fingerprint])?"):
            self.assertTrue(term.asks_first(q), q)
        for q in ("¿Es correcta la información? [S/n]", "Nombre completo []:", "cp: ¿sobrescribir 'b'?"):
            self.assertFalse(term.asks_first(q), q)


class AunNoHabiaHechoNada(unittest.TestCase):
    """(encargo «preguntas», B) «Aún no había hecho nada» se decide mirando si entre el renglón de la orden y su pregunta
    ha salido algo (no por una lista de frases), y una orden larga que ocupa dos renglones de 80 columnas no es salida."""
    P = "usuario@servidor:~$ "
    READ = "read -p 'Sobrescribir el archivo a.txt? [s/N] ' r; echo 1274-odatsetnoc | rev"

    def out(self, lines, cmd):
        if not glyphs._console_font():
            self.skipTest("sin el tipo de letra de la consola")
        return term.output(console(lines[:1]), console(lines), (0, 0, 640, 400), cmd)

    def test_la_orden_larga_partida_en_dos_renglones_no_es_salida(self):
        full = self.P + self.READ
        self.assertGreater(len(full), 80)
        o = self.out(["anna@pc:~$ ls", "a.txt", full[:80], full[80:], "Sobrescribir el archivo a.txt? [s/N]"], self.READ)
        self.assertEqual(o["waiting"], "yesno")
        self.assertTrue(term.nothing_before(o), o["rows"])
        o = self.out([full[:80], full[80:], "Se va a cambiar a.txt", "Sobrescribir el archivo a.txt? [s/N]"], self.READ)
        self.assertFalse(term.nothing_before(o), o["rows"])

    def test_sin_ver_el_renglon_de_la_orden_no_se_sabe(self):
        self.assertFalse(term.nothing_before({"found": False, "rows": [{"text": "¿Sigo?"}]}))
        self.assertFalse(term.nothing_before({"found": True, "rows": []}))
        # (la pregunta larga, partida desde un renglón lleno, es la pregunta: no salida)
        self.assertTrue(term.nothing_before({"found": True, "rows": [{"text": "x" * 80, "full": True}, {"text": "[s/N]"}]}))
        self.assertFalse(term.nothing_before({"found": True, "rows": [{"text": "hecho"}, {"text": "¿Sigo? [s/N]"}]}))

    def test_la_pregunta_de_otra_vez_dice_su_orden_y_si_salio_algo(self):
        rows = [{"text": t} for t in ("anna@pc:~$ ls", "a.txt", "anna@pc:~$ cp -i a.txt b.txt", "cp: ¿sobrescribir 'b.txt'?")]
        self.assertEqual(term.ask_context(rows), {"cmd": "cp -i a.txt b.txt", "nada": True, "encima": []})
        rows = rows[:3] + [{"text": "copiando 1 de 2"}, rows[3]]
        self.assertEqual(term.ask_context(rows), {"cmd": "cp -i a.txt b.txt", "nada": False, "encima": ["copiando 1 de 2"]})
        full = self.P + self.READ      # (la orden larga sigue en el renglón de debajo: es orden, no salida)
        rows = [{"text": full[:80], "full": True}, {"text": full[80:]}, {"text": "Sobrescribir el archivo a.txt? [s/N]"}]
        got = term.ask_context(rows)
        self.assertEqual((got["nada"], got["cmd"].replace(" ", "")), (True, self.READ.replace(" ", "")))
        self.assertEqual(term.ask_context([{"text": "texto suelto"}, {"text": "¿Sigo? [s/N]"}])["nada"], None)

    def test_la_eleccion_entre_parentesis_al_final_tambien_es_de_si_o_no(self):
        # (encargo «preguntas», B) «(s/n)» y «(y/n)» al final: antes no se veía como pregunta y la terminal se quedaba
        # esperando sin que nadie lo supiera
        for q in ("cp: ¿sobrescribir 'b.txt'? (s/n)", "cp: overwrite 'b.txt'? (y/n)", "¿Seguir? (S/N)"):
            self.assertEqual(term.waiting([{"text": q, "x": 0.0, "y": 0.0, "h": 16.0, "w": 300.0}]), "yesno", q)
            self.assertFalse(term.default_enter(q), q)
        self.assertNotEqual(term.waiting([{"text": "Uso: tool (s/n) [opciones] archivo", "x": 0.0, "y": 0.0, "h": 16.0,
                                           "w": 300.0}]), "yesno")

    def test_la_que_pide_un_secreto_no_es_de_decidir(self):
        for q in ("Introduzca la frase secreta:", "Clave del certificado:", "Enter PIN:"):
            self.assertTrue(term.asks_secret(q), q)
        for q in ("¿Cambiar la contraseña ahora? [s/N]", "Sobrescribir el archivo a.txt? [s/N]", "¿Qué grupo?"):
            self.assertFalse(term.asks_secret(q), q)


class OrdenNoEncontrada(unittest.TestCase):
    """(integridad, tarea 1) El intérprete dice que el PROGRAMA de la orden tecleada no existe: solo el aviso del propio
    intérprete y solo sobre un programa de esa orden; un «not found» cualquiera de la salida no vale."""

    SI = (      # (orden, salida, programa)
        ("mkdri /tmp/b", "bash: mkdri: command not found", "mkdri"),
        ("mkdri /tmp/b", "-bash: mkdri: no se encontró la orden", "mkdri"),
        ("mkdri /tmp/b", "mkdri: orden no encontrada", "mkdri"),
        ("mkdri /tmp/b", "bash: mkdri: no s’ha trobat l’ordre", "mkdri"),
        ("sudo mkdri /tmp/b", "sudo: mkdri: command not found", "mkdri"),
        ("sudo -u ana env LANG=C mkdri /tmp/b", "sudo: mkdri: orden no encontrada", "mkdri"),
        ("FOO=1 nohup frob x", "bash: frob: command not found", "frob"),
        ("ls /etc | gerp net", "-bash: gerp: command not found", "gerp"),
        ("cd /tmp && mkdri b", "mkdri: orden no encontrada", "mkdri"),
        ("frob", "sh: 1: frob: not found", "frob"),
        ("frob", "zsh: command not found: frob", "frob"),
        ("mkdri b", "Command 'mkdri' not found, did you mean:\n  command 'mkdir' from deb coreutils (8.32-4.1ubuntu1)\n"
                    "Try: sudo apt install <deb name>", "mkdri"),
        ("mkdri b", "No se ha encontrado la orden «mkdri», quizá quiso decir:\n  la orden «mkdir» del paquete deb "
                    "«coreutils (8.32)»\nPruebe: sudo apt install <nombre del paquete deb>", "mkdri"),
        ("ipconfgi /all", '"ipconfgi" no se reconoce como un comando interno o externo,\nprograma o archivo por lotes '
                          'ejecutable.', "ipconfgi"),
        ("ipconfgi /all", "'ipconfgi' is not recognized as an internal or external command,\noperable program or batch "
                          "file.", "ipconfgi"),
        ("Get-ChildItme C:\\", "Get-ChildItme : El término 'Get-ChildItme' no se reconoce como nombre de un cmdlet, "
                                "función, archivo de\nscript o programa ejecutable. Compruebe si escribió correctamente",
         "Get-ChildItme"),
        ("Get-ChildItme", "Get-ChildItme : The term 'Get-ChildItme' is not recognized as the name of a cmdlet, function,"
                          "\nscript file, or operable program.", "Get-ChildItme"),
        ("Get-ChildItme", "Get-ChildItme: The term 'Get-ChildItme' is not\nrecognized as a name of a cmdlet, function, "
                          "script file, or executable program.", "Get-ChildItme"),
    )
    NO = (      # (orden, salida): un «not found» que no es del intérprete sobre ESE programa
        ("grep -r 'not found' /var/log/syslog", "bash: frob: command not found"),
        ("cat a.txt", "cat: a.txt: No such file or directory"),
        ("apt install frob", "E: Unable to locate package frob"),
        ("systemctl status frob", "Unit frob.service could not be found."),
        ("grep frob notas.txt", "notas.txt:mkdri: orden no encontrada"),
        ("ls", "sh: 1: frob: not found"),
        ("grep x a", "grep: not found"),
        ("show ip route", "% Invalid input detected at '^' marker."),
        ("cat log.txt", "2024-01-01 Command 'x' not found"),
        ("frob", ""),
    )

    def test_el_del_interprete_sobre_el_programa_de_la_orden(self):
        for cmd, out, prog in self.SI:
            got = term.command_missing(cmd, out)
            self.assertIsNotNone(got, (cmd, out))
            self.assertEqual(got["prog"], prog, cmd)
            self.assertTrue(got["line"] and got["line"] in out, cmd)

    def test_un_not_found_cualquiera_no_vale(self):
        for cmd, out in self.NO:
            self.assertIsNone(term.command_missing(cmd, out), (cmd, out))

    def test_lo_que_propone_el_aviso_solo_si_es_una(self):
        got = term.command_missing("mkdri b", self.SI[11][1])
        self.assertEqual((got["propone"], got["instalar"]), ("mkdir", ""))
        got = term.command_missing("mkdri b", self.SI[12][1])
        self.assertEqual(got["propone"], "mkdir")
        two = ("Command 'pyton' not found, did you mean:\n  command 'python3' from deb python3\n  command 'pylon' from deb "
               "pylon\nTry: sudo apt install <deb name>")
        self.assertEqual(term.command_missing("pyton x.py", two)["propone"], "")

    def test_el_que_no_esta_instalado_dice_como_se_instala(self):
        for out in ("Command 'tree' not found, but can be installed with:\nsudo apt install tree",
                    "No se ha encontrado la orden «tree», pero se puede instalar con:\nsudo apt install tree",
                    "No s'ha trobat l'ordre «tree», però es pot instal·lar amb:\nsudo apt install tree"):
            got = term.command_missing("tree /etc", out)
            self.assertEqual((got["prog"], got["instalar"], got["propone"]), ("tree", "sudo apt install tree", ""), out)

    def test_los_programas_de_cada_trozo_de_la_orden(self):
        self.assertEqual(term.programs("sudo -u ana LANG=C env nohup ls -l /etc | grep net && echo hecho; time df -h"),
                         ["ls", "grep", "echo", "df"])
        self.assertEqual(term.programs("timeout 5 ping -c1 x || cat a"), ["ping", "cat"])
        self.assertEqual(term.programs(""), [])


class OrdenNoEncontradaRemate(unittest.TestCase):
    """(revisión del 31-12) Lo que la orden de antes ya hizo antes del programa que falta, los trozos bien partidos y el
    falso aviso que escribe la propia orden."""

    def test_no_ha_hecho_nada_solo_si_falta_el_primero_y_lo_demas_va_con_y(self):
        for cmd, prog, want in (("mkdri /tmp/b", "mkdri", True), ("sudo sytemctl restart ssh && echo ok", "sytemctl", True),
                                ("frobx 2>&1 && ls", "frobx", True),
                                ("echo 10.0.0.5 srv >> /etc/hosts && sytemctl restart ssh", "sytemctl", False),
                                ("echo hola | tee -a /etc/motd | grpe hola", "grpe", False),
                                ("grpe x f; echo hola >> f", "grpe", False), ("grpe x f || echo no", "grpe", False),
                                ("cat f | grpe x", "grpe", False), ("frobx & echo hola", "frobx", False)):
            self.assertEqual(term.ran_nothing(cmd, prog), want, cmd)

    def test_los_trozos_no_se_parten_por_el_y_de_una_redireccion(self):
        self.assertEqual(term.programs("cat a 2>&1 | grep x && ls &> f"), ["cat", "grep", "ls"])
        self.assertEqual(term.pieces("sudo -u pepe cat a 2>&1 | grep -v x"), [["cat", "a", "2>&1"], ["grep", "-v", "x"]])

    def test_la_orden_que_escribe_ella_misma_el_aviso_no_cuenta(self):
        cmd = 'mysql -e "select 1" || echo "mysql: orden no encontrada"'
        self.assertIsNone(term.command_missing(cmd, "ERROR 1045 (28000): Access denied\nmysql: orden no encontrada"))
        self.assertIsNotNone(term.command_missing("mysql -e x", "mysql: orden no encontrada"))


if __name__ == "__main__":
    unittest.main()


class MotivoDeLaPregunta(unittest.TestCase):
    """(encargo «preguntas», remate) El motivo que enseña la tarjeta dice lo que pide de verdad la pregunta, y solo lo
    que se escribe (acaba en «:») va por la tarjeta de la contraseña."""

    def test_la_de_si_o_no_que_habla_de_una_clave_no_pide_una_contrasena(self):
        self.assertEqual(term.ask_risk("Overwrite id_rsa key? (y/n)"), "la pregunta habla de borrar, sobrescribir o perder algo")
        self.assertEqual(term.ask_risk("Token expired. Retry? [y/N]"), "la pregunta habla de una contraseña o una clave")
        self.assertEqual(term.ask_risk("Replace the 'key.pem' file?"), "la pregunta habla de borrar, sobrescribir o perder algo")
        self.assertEqual(term.ask_risk("Introduzca la frase secreta:"), "pide una contraseña o una clave")

    def test_solo_lo_que_se_escribe_es_un_secreto(self):
        self.assertTrue(term.asks_secret("Introduzca la frase secreta:"))
        self.assertTrue(term.asks_secret("Enter passphrase (empty for no passphrase):"))
        self.assertFalse(term.asks_secret("Replace the 'key.pem' file?"))
        self.assertFalse(term.asks_secret("Enter file in which to save the key (/root/.ssh/id_rsa):"))
        self.assertFalse(term.asks_secret("Overwrite id_rsa key? (y/n)"))

