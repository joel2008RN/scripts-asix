import testkit  # noqa: F401

import io
import os
import unittest
import numpy as np

from PIL import Image, ImageDraw, ImageFilter, ImageFont

import glyphs

MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
CW, CH, X0, Y0 = 9, 18, 6, 4             # celdas enteras, como en una terminal de verdad
DARK = ((30, 30, 30), (220, 220, 220))
LIGHT = ((250, 250, 250), (20, 20, 20))
ABC = "abcdefghijklmnopqrstuvwxyz ABCDEFGHIJKLMNOPQRSTUVWXYZ 0123456789 -_./:@$~"
PROMPT = "anna@pc:~$ "


def png(img):
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def term(lines, cursor=None, colors=DARK, cols=60, rows=8, paint=None):
    """Una terminal fabricada: cada letra dibujada en su celda (como hacen las terminales) y el cursor de bloque."""
    bg, fg = colors
    img = Image.new("RGB", (X0 + cols * CW + 3, Y0 + rows * CH + 3), bg)
    d, f = ImageDraw.Draw(img), ImageFont.truetype(MONO, 13)
    for r, line in enumerate(lines):
        for c, ch in enumerate(line):
            d.text((X0 + c * CW, Y0 + r * CH), ch, font=f, fill=(paint or {}).get(r, fg))
    if cursor:
        r, c = cursor
        d.rectangle([X0 + c * CW, Y0 + r * CH, X0 + (c + 1) * CW - 1, Y0 + (r + 1) * CH - 1], fill=fg)
    return png(img)


def area(shot):
    w, h = Image.open(io.BytesIO(shot)).size
    return (0, 0, w, h)


def typed(text, colors=DARK, cols=60, row=2, history=True):
    """(antes, después) de teclear `text` tras el indicador en el renglón `row`, con texto de antes encima."""
    top = ["ls -la /etc", "total 1234 drwxr-xr-x 2 root root 4096 hosts"][:row] if history else [""] * row
    before = term(top + [PROMPT], (row, len(PROMPT)), colors, cols)
    lines, r, c = list(top), row, len(PROMPT)
    full = PROMPT + text
    while full:                                      # da la vuelta al llegar al borde, como bash
        lines.append(full[:cols])
        full = full[cols:]
    end = len(PROMPT) + len(text)
    after = term(lines, (row + end // cols, end % cols), colors, cols)
    return before, after


class TestRejilla(unittest.TestCase):
    def test_mide_celdas_en_fondo_oscuro_y_claro(self):
        for colors in (DARK, LIGHT):
            shot = term([ABC[:40], "uid=1005(daw1) gid=1006(DAW)", "Paquetes: enviados = 4", ABC[20:60]], colors=colors)
            g = glyphs.Reader().grid(shot, area(shot))
            self.assertEqual((g["cw"], g["ch"]), (CW, CH))
            self.assertIn((g["x0"] - X0) % CW, (0, 1, CW - 1))          # la esquina, con un píxel de holgura
            self.assertIn((g["y0"] - Y0) % CH, (0, 1, CH - 1))

    def test_letra_de_ancho_variable_no_es_rejilla(self):
        img = Image.new("RGB", (560, 160), DARK[0])
        d, f = ImageDraw.Draw(img), ImageFont.truetype(SANS, 15)
        for i, line in enumerate(["Configuración de red y Internet", "Wi-Fi, Ethernet, VPN, modo avión",
                                  "Mostrar más detalles del adaptador", "Propiedades de hardware"]):
            d.text((10, 10 + 30 * i), line, font=f, fill=DARK[1])
        shot = png(img)
        self.assertIsNone(glyphs.Reader().grid(shot, area(shot)))

    def test_cursor_de_bloque_da_el_alto_con_un_solo_renglon(self):
        shot = term([PROMPT + "echo hola"], (0, len(PROMPT) + 9))
        g = glyphs.Reader().grid(shot, area(shot))
        self.assertEqual((g["cw"], g["ch"], (g["y0"] - Y0) % CH), (CW, CH, 0))


class TestAprenderYLeer(unittest.TestCase):
    def test_aprende_lo_tecleado_y_lee_otro_renglon_de_otro_color(self):
        for colors in (DARK, LIGHT):
            rd = glyphs.Reader()
            shot = term([PROMPT + ABC], (0, len(PROMPT) + len(ABC)), colors, cols=100)
            self.assertGreater(rd.learn(shot, area(shot), Y0 + CH // 2, ABC, x=X0 + len(PROMPT) * CW), 50)
            out = term(["inet 10.0.2.15/24 brd 10.0.2.255", "Total: 42 OK"], colors=colors, cols=100,
                       paint={1: (90, 200, 90) if colors == DARK else (0, 110, 0)})
            rows = rd.read(out, area(out))
            self.assertEqual([r["text"] for r in rows], ["inet 10.0.2.15/24 brd 10.0.2.255", "Total: 42 OK"])
            self.assertEqual(rows[0]["unknown"], 0)
            text, unknown = rd.read_row(out, area(out), Y0 + CH + 5)
            self.assertEqual((text, unknown), ("Total: 42 OK", 0))

    def test_sin_x_encuentra_el_texto_al_final_del_renglon(self):
        rd = glyphs.Reader()
        shot = term([PROMPT + "sudo apt update"], (0, len(PROMPT) + 15))
        self.assertEqual(rd.learn(shot, area(shot), Y0 + 3, "sudo apt update"), 8)       # 8 letras distintas
        self.assertEqual(rd.read_row(shot, area(shot), Y0 + 3)[0][-15:], "sudo apt update")

    def test_letra_sin_aprender_sale_como_desconocida_y_no_inventa(self):
        rd = glyphs.Reader()
        shot = term([PROMPT + "abc"], (0, len(PROMPT) + 3))
        rd.learn(shot, area(shot), Y0 + 3, "abc", x=X0 + len(PROMPT) * CW)
        out = term(["cab xyz"])
        self.assertEqual(rd.read_row(out, area(out), Y0 + 3), ("cab " + glyphs.UNKNOWN * 3, 3))

    def test_no_aprende_si_el_texto_no_encaja_con_las_celdas(self):
        rd = glyphs.Reader()
        shot = term([PROMPT + "ls -la"], (0, len(PROMPT) + 6))
        self.assertEqual(rd.learn(shot, area(shot), Y0 + 3, "ls  -la", x=X0 + len(PROMPT) * CW), 0)
        self.assertEqual(rd.coverage(), 0)

    def test_guarda_y_carga_y_empieza_de_cero_si_cambia_la_letra(self):
        path = os.path.join(testkit.TMP, "letras", "pc1.npz")
        rd = glyphs.Reader(path)
        shot = term([PROMPT + ABC], (0, len(PROMPT) + len(ABC)), cols=100)
        rd.learn(shot, area(shot), Y0 + 3, ABC, x=X0 + len(PROMPT) * CW)
        rd.save()
        again = glyphs.Reader(path)
        self.assertEqual((again.coverage(), again.cw, again.ch), (rd.coverage(), CW, CH))
        img = Image.new("RGB", (700, 60), DARK[0])            # otra letra: celdas de 11×22
        d, f = ImageDraw.Draw(img), ImageFont.truetype(MONO, 16)
        for c, ch in enumerate("$ echo hola"):
            d.text((4 + 11 * c, 4), ch, font=f, fill=DARK[1])
        d.rectangle([4 + 11 * 11, 4, 4 + 11 * 12 - 1, 4 + 22 - 1], fill=DARK[1])
        big = png(img)
        again.learn(big, area(big), 10, "echo hola", x=4 + 2 * 11)
        self.assertEqual((again.cw, again.ch, again.coverage()), (11, 22, 6))

    def test_leer_con_otro_tamano_de_letra_no_revienta(self):
        rd = glyphs.Reader()
        shot = term([PROMPT + ABC], (0, len(PROMPT) + len(ABC)), cols=100)
        rd.learn(shot, area(shot), Y0 + 3, ABC, x=X0 + len(PROMPT) * CW)
        img = Image.new("RGB", (700, 60), DARK[0])            # la pantalla cambia de tamaño: celdas de 11×22
        d, f = ImageDraw.Draw(img), ImageFont.truetype(MONO, 16)
        for c, ch in enumerate("$ echo hola"):
            d.text((4 + 11 * c, 4), ch, font=f, fill=DARK[1])
        big = png(img)
        text, unknown = rd.read_row(big, area(big), 10)      # lo aprendido no vale: desconocidas, sin error
        self.assertEqual((text.replace(glyphs.UNKNOWN, "?"), unknown), ("? ???? ????", 9))

    def test_dos_tamanos_de_letra_en_la_misma_maquina_no_se_pisan(self):
        # la cmd (celdas de 9×18) y la PowerShell (11×22) de una misma máquina: aprender una no borra la otra
        path = os.path.join(testkit.TMP, "letras", "pc2.npz")
        rd = glyphs.Reader(path)
        shot = term([PROMPT + ABC], (0, len(PROMPT) + len(ABC)), cols=100)
        rd.learn(shot, area(shot), Y0 + 3, ABC, x=X0 + len(PROMPT) * CW)
        small = rd.coverage()

        def draw(text):
            img = Image.new("RGB", (700, 60), DARK[0])
            d, f = ImageDraw.Draw(img), ImageFont.truetype(MONO, 16)
            for c, ch in enumerate(text):
                d.text((4 + 11 * c, 4), ch, font=f, fill=DARK[1])
            d.rectangle([4 + 11 * len(text), 4, 4 + 11 * (len(text) + 1) - 1, 4 + 22 - 1], fill=DARK[1])
            return png(img)
        big = draw("$ echo hola")
        chk = rd.check_typed(draw("$ "), big, area(big), "echo hola")    # la letra nueva: se comprueban las celdas
        self.assertEqual((chk["ok"], chk["cells"], chk["left"]), (None, 9, 4 + 2 * 11))
        self.assertGreater(rd.learn(big, area(big), 10, "$ echo hola", x=4), 0)
        self.assertEqual((rd.cw, rd.ch), (11, 22))
        for r in (rd, glyphs.Reader(path)):                   # también guardado
            self.assertEqual(r.read_row(shot, area(shot), Y0 + 3), (PROMPT + ABC, 0))
            self.assertEqual((r.cw, r.ch, r.coverage()), (CW, CH, small))
            self.assertEqual(r.read_row(big, area(big), 10), ("$ echo hola", 0))
            self.assertEqual((r.cw, r.ch), (11, 22))

    def test_volver_a_lo_aprendido_antes(self):
        rd = glyphs.Reader()
        shot = term([PROMPT + ABC], (0, len(PROMPT) + len(ABC)), cols=100)
        snap = rd.snapshot()
        rd.learn(shot, area(shot), Y0 + 3, ABC, x=X0 + len(PROMPT) * CW)
        self.assertGreater(rd.coverage(), 50)
        self.assertTrue(rd.knows(shot, area(shot)))
        rd.restore(snap)
        self.assertEqual(rd.coverage(), 0)
        self.assertFalse(rd.knows(shot, area(shot)))

    def test_el_ultimo_renglon_cortado_por_abajo_tambien_cuenta(self):
        # la ventana de la cmd corta 1 px el último renglón (donde está el indicador): también se lee y se comprueba
        rd = glyphs.Reader()
        lines = ["Microsoft Windows", "", "", "", "", "", "", "C:\\Users\\alumne>dir"]
        shot = term(lines, (7, 20))
        w, h = Image.open(io.BytesIO(shot)).size
        cut = (0, 0, w, Y0 + 8 * CH - 1)
        self.assertEqual(rd.grid(shot, cut)["rows"], 8)
        self.assertGreater(rd.learn(shot, cut, Y0 + 7 * CH + 9, lines[-1], x=X0), 10)
        self.assertEqual(rd.read_row(shot, cut, Y0 + 7 * CH + 9), (lines[-1], 0))

    def test_tras_el_abecedario_no_confunde_las_letras_gemelas(self):
        # con las letras aprendidas de unas líneas tecleadas (el «abecedario»), un renglón con las letras que el lector
        # de pantalla confunde se lee exacto
        rd = glyphs.Reader()
        for line in ("abcdefghijklmnopqrstuvwxyz0123456789", "ABCDEFGHIJKLMNOPQRSTUVWXYZ.,:;_-+*/=",
                     "<>()[]{}@#%&|\\\"'~$?!", "áéíóúàèòïüçñÁÉÍÓÚÀÈÒÏÜÇÑ·¿¡"):
            shot = term([PROMPT + line], (0, len(PROMPT) + len(line)), cols=70)
            self.assertGreater(rd.learn(shot, area(shot), Y0 + 3, line, x=X0 + len(PROMPT) * CW), 0, line)
        row = "O0 l1I| S5 B8 ~;{} DESKTOP-AB5C210 camió plaça"
        out = term(["C:\\Users\\alumne>hostname", row, "C:\\Users\\alumne>"], (2, 17), cols=70)
        self.assertEqual(rd.read_row(out, area(out), Y0 + CH + 9), (row, 0))


class TestComprobarLoTecleado(unittest.TestCase):
    CMD = "sudo useradd -m -d /home/jv1 -s /bin/bash jv1"

    @classmethod
    def setUpClass(cls):
        cls.rd = glyphs.Reader()
        for colors in (DARK, LIGHT):
            b, a = typed(ABC, colors, cols=100)
            r = cls.rd.check_typed(b, a, area(a), ABC)
            cls.rd.learn(a, area(a), r["y"], ABC, x=r["left"])

    def test_bien_tecleado(self):
        for colors in (DARK, LIGHT):
            b, a = typed(self.CMD, colors)
            r = self.rd.check_typed(b, a, area(a), self.CMD)
            self.assertIs(r["ok"], True, r["why"])
            self.assertEqual((r["seen"], r["front"], r["cells"]), (self.CMD, PROMPT.strip(), len(self.CMD)))
            self.assertEqual((r["left"], r["y"]), (X0 + len(PROMPT) * CW, Y0 + 2 * CH + CH // 2))

    def test_tecla_de_menos(self):
        b, a = typed(self.CMD.replace("useradd", "useadd"))
        r = self.rd.check_typed(b, a, area(a), self.CMD)
        self.assertIs(r["ok"], False, r["why"])

    def test_primera_tecla_perdida(self):
        b, a = typed("lear")
        self.assertIs(self.rd.check_typed(b, a, area(a), "clear")["ok"], False)

    def test_tecla_de_mas_en_medio_y_al_final(self):
        for wrong in (self.CMD.replace("/bin", "//bin"), self.CMD + "1"):
            b, a = typed(wrong)
            r = self.rd.check_typed(b, a, area(a), self.CMD)
            self.assertIs(r["ok"], False, wrong)

    def test_tecla_cambiada(self):
        b, a = typed(self.CMD.replace("jv1", "jb1", 1))
        r = self.rd.check_typed(b, a, area(a), self.CMD)
        self.assertIs(r["ok"], False)
        self.assertIn("«b»", r["why"])

    def test_sin_letras_aprendidas_no_se_atreve_pero_cuenta_las_celdas(self):
        rd = glyphs.Reader()
        b, a = typed("ls -la")
        self.assertIsNone(rd.check_typed(b, a, area(a), "ls -la")["ok"])
        self.assertIsNone(rd.check_typed(b, a, area(a), "ls -lb")["ok"])      # una letra cambiada no la puede ver
        self.assertIs(rd.check_typed(b, a, area(a), "ls -l")["ok"], False)
        self.assertIs(rd.check_typed(b, a, area(a), "ls  -la")["ok"], False)

    def test_orden_larga_que_da_la_vuelta(self):
        long = "echo linia llarga que ha de donar la volta a la finestra paraula01 paraula02"
        b, a = typed(long, cols=40)
        r = self.rd.check_typed(b, a, area(a), long)
        self.assertIs(r["ok"], True, r["why"])
        self.assertEqual(r["cells"], len(long))
        b, a = typed(long.replace("finestra", "finesta"), cols=40)
        self.assertIs(self.rd.check_typed(b, a, area(a), long)["ok"], False)

    def test_da_la_vuelta_en_el_ultimo_renglon_y_sube_la_pantalla(self):
        long = "echo " + "abcdefghij " * 4
        top = ["uno", "dos", "tres", "cuatro", "cinco", "seis", "siete"]
        b = term(top + [PROMPT], (7, len(PROMPT)), cols=40)
        full = PROMPT + long
        a = term(top[1:] + [full[:40], full[40:]], (7, len(full) - 40), cols=40)
        r = self.rd.check_typed(b, a, area(a), long)
        self.assertIsNot(r["ok"], False, r["why"])

    def test_letra_de_otro_tamano_no_rompe_la_comprobacion(self):
        rd = glyphs.Reader()
        rd.cw, rd.ch, rd.chars, rd.pics = 8, 16, ["a"], glyphs.np.zeros((1, 128), glyphs.np.uint8)      # aprendida en otra letra
        b, a = typed("ls -l")
        self.assertIsNone(rd.check_typed(b, a, area(a), "ls -l")["ok"])

    def test_texto_desconocido_sin_rejilla(self):
        shot = term([""])
        self.assertIsNone(self.rd.check_typed(shot, shot, area(shot), "ls")["ok"])


BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
WHITE, BLUE, GREY = (225, 225, 225), (80, 150, 255), (140, 160, 190)


def kali(rows, cursor=None, cols=70, nrows=10, inside=""):
    """Una terminal como la QTerminal de Kali: fondo medio transparente (degradado y manchas), letras de colores, tramos
    en negrita, subrayados (zsh subraya lo que no reconoce) y «&&» dibujado como una sola ligadura; el cursor de bloque
    1 px más bajo que el renglón. `rows`: cada renglón, una lista de (texto, color, estilo) con estilo «b» negrita,
    «u» subrayado, «h» subrayado que tapa el «_», «l» ligadura. `inside`: la letra que se ve oscura dentro del cursor (la sugerencia de zsh)."""
    w, h = X0 + cols * CW + 3, Y0 + nrows * CH + 3
    x = np.linspace(0, 1, w)[None, :, None]
    y = np.linspace(0, 1, h)[:, None, None]
    bg = np.array([28, 30, 42]) + x * np.array([22, 14, 24]) + y * np.array([6, 10, 4])
    spots = Image.new("L", (w, h), 0)
    ImageDraw.Draw(spots).ellipse([w // 3, 10, w // 3 + 120, 70], fill=14)
    ImageDraw.Draw(spots).ellipse([w - 200, h - 60, w - 90, h - 5], fill=10)
    bg = bg + np.asarray(spots.filter(ImageFilter.GaussianBlur(12)), np.float64)[:, :, None]
    img = Image.fromarray(np.clip(bg, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(img)
    fonts = {False: ImageFont.truetype(MONO, 13), True: ImageFont.truetype(BOLD, 13)}
    for r, segs in enumerate(rows):
        c = 0
        for text, color, style in segs:
            top = Y0 + r * CH
            if "l" in style:                                 # dos signos dibujados juntos, apretados hacia el centro
                d.text((X0 + c * CW + 3, top), text[0], font=fonts[True], fill=color)
                d.text((X0 + (c + 1) * CW - 3, top), text[1], font=fonts[True], fill=color)
            else:
                for k, ch in enumerate(text):
                    d.text((X0 + (c + k) * CW, top), ch, font=fonts["b" in style], fill=color)
            if "u" in style or "h" in style:      # «h»: en la misma fila que el «_», que queda tapado (la QTerminal real)
                yl = top + (15 if "h" in style else CH - 4)
                d.line([X0 + c * CW, yl, X0 + (c + len(text)) * CW - 1, yl], fill=color)
            c += len(text)
    if cursor:
        r, c = cursor
        d.rectangle([X0 + c * CW, Y0 + r * CH, X0 + (c + 1) * CW - 1, Y0 + (r + 1) * CH - 2], fill=WHITE)
        if inside:
            d.text((X0 + c * CW, Y0 + r * CH), inside, font=fonts[False], fill=(30, 32, 44))
    return png(img)


HEAD = [("(alumne@kali)-[~]", BLUE, "")]


def kali_line(segs, history=()):
    """(antes, después) de teclear los tramos `segs` detrás del «$ » del indicador de dos renglones."""
    n = sum(len(t) for t, _c, _s in segs)
    top = list(history)
    before = kali(top + [HEAD, [("$ ", BLUE, "")]], (len(top) + 1, 2))
    after = kali(top + [HEAD, [("$ ", BLUE, "")] + segs], (len(top) + 1, 2 + n))
    return before, after


def kali_reader():
    """Un lector que ha hecho el abecedario en esa terminal: las 4 líneas salen subrayadas y en blanco."""
    import steps_term
    rd = glyphs.Reader()
    for line in steps_term.ABC:
        line = "".join(c for c in line if c.isascii() or c in "áéíóúàèòïüçñÁÉÍÓÚÀÈÒÏÜÇÑ·¿¡")
        b, a = kali_line([(line, WHITE, "u")])
        r = rd.check_typed(b, a, area(a), line)
        if r["ok"] is None and r["y"] is not None:
            rd.learn(a, area(a), r["y"], line, x=r["left"])
    return rd


class TestTerminalDeKali(unittest.TestCase):
    """La QTerminal de Kali con zsh: fondo medio transparente, colores, negrita, subrayados y ligaduras."""
    CMD = [("mkdir", BLUE, ""), (" ", WHITE, ""), ("-p", GREY, ""), (" ", WHITE, ""), ("~/prova_1", WHITE, ""),
           (" ", WHITE, ""), ("&&", BLUE, "bl"), (" ", WHITE, ""), ("whoami", BLUE, "")]

    @classmethod
    def setUpClass(cls):
        cls.rd = kali_reader()

    def test_el_abecedario_subrayado_se_aprende_entero(self):
        self.assertGreaterEqual(self.rd.coverage(), 85)
        self.assertIn("_", self.rd.chars)          # (un «_» encima del subrayado: lo que asoma por debajo)
        self.assertIn((CW, CH - 1), self.rd._loose | {(self.rd.cw, self.rd.ch)})

    def test_orden_de_colores_con_ligadura(self):
        b, a = kali_line(self.CMD)
        cmd = "mkdir -p ~/prova_1 && whoami"
        r = self.rd.check_typed(b, a, area(a), cmd)
        self.assertIsNot(r["ok"], False, r["why"])                       # azul, gris, blanco: la misma letra
        self.assertEqual(set(r["unsure"] or []), {19, 20}, r["why"])    # solo la ligadura queda sin saber
        for wrong in ("mkdir -p ~/prova_2 && whoami", "mkdir -p ~/prova_1 && whoani"):
            self.assertIs(self.rd.check_typed(b, a, area(a), wrong)["ok"], False, wrong)
        self.assertIsNot(self.rd.check_typed(b, a, area(a), cmd.replace("&&", "||"))["ok"], True)

    def test_subrayado_con_espacios_y_guion_bajo(self):
        b, a = kali_line([("nmap -sV srv_01 a_b", WHITE, "u")])
        r = self.rd.check_typed(b, a, area(a), "nmap -sV srv_01 a_b")
        self.assertIs(r["ok"], True, r["why"])
        self.assertIs(self.rd.check_typed(b, a, area(a), "nmap -sV srv_02 a_b")["ok"], False)

    def test_guion_bajo_tapado_por_el_subrayado(self):
        # dentro de un heredoc zsh subraya la primera palabra de cada renglón en la fila del «_»: al quitar la raya, el
        # «_» se queda sin tinta. Con el «_» aprendido se comprueba igual; una tecla perdida o cambiada sigue fallando
        doc = [("heredoc> ", WHITE, "")]
        before = kali([doc], (0, 9))
        shots = {}
        for line in ("mi_variable=3", "FI_ASIX"):
            img = Image.open(io.BytesIO(kali([doc + [(line, WHITE, "h")]], (0, 9 + len(line)))))
            x = X0 + (9 + line.index("_") + 1) * CW - 1      # (el suavizado de la letra de al lado asoma en el borde
            img.putpixel((x, Y0 + 9), tuple(v + 70 for v in img.getpixel((x, Y0 + 9))))      # de la celda del «_»)
            after = shots[line] = png(img)
            r = self.rd.check_typed(before, after, area(after), line)
            self.assertIs(r["ok"], True, (line, r["why"]))
            for wrong in (line.replace("_", ""), line.replace("_", "-"), line.replace("_", "?"), line.replace("_", "__")):
                self.assertIs(self.rd.check_typed(before, after, area(after), wrong)["ok"], False, wrong)
        # sin el «_» aprendido: no se sabe (nunca un fallo), y dice qué celda es la tapada (las demás, comprobadas)
        rd = kali_reader()
        keep = [i for i, c in enumerate(rd.chars) if c != "_"]
        rd.chars, rd.pics, rd.holes = [rd.chars[i] for i in keep], rd.pics[keep], rd._holes()[keep]
        r = rd.check_typed(before, shots["mi_variable=3"], area(before), "mi_variable=3")
        self.assertIsNone(r["ok"], r["why"])
        self.assertEqual((r["unsure"], r["lost"]), ([2], [2]))
        self.assertIs(rd.check_typed(before, shots["mi_variable=3"], area(before), "mi-variable=3")["ok"], False)

    def test_negrita_no_es_otra_letra(self):
        b, a = kali_line([("cat ", BLUE, ""), ("/etc/hostname", WHITE, "b"), (" /etc/no-existe", WHITE, "")])
        cmd = "cat /etc/hostname /etc/no-existe"
        r = self.rd.check_typed(b, a, area(a), cmd)
        self.assertIsNot(r["ok"], False, r["why"])
        self.assertIsNot(self.rd.check_typed(b, a, area(a), cmd.replace("hostname", "hostnome"))["ok"], True)
        self.assertIs(self.rd.check_typed(b, a, area(a), cmd.replace("no-existe", "no-exista"))["ok"], False)
        text = self.rd.read_row(a, area(a), Y0 + CH + 9)[0]
        for got, want in zip(text, "$ " + cmd):
            self.assertIn(got, (want, glyphs.UNKNOWN), text)            # la negrita: la letra o «no lo sé»

    def test_varios_renglones_dan_el_alto_bueno_y_se_sigue_leyendo(self):
        out = [[("kali", WHITE, "")], [("6.19.14-amd64", WHITE, "")], [("eth0", GREY, ""), ("     UP   ", WHITE, ""),
                                                                      ("22.22.22.101/24", BLUE, "")]]
        shot = kali([HEAD, [("$ ", BLUE, ""), ("uname -r", BLUE, "")]] + out + [HEAD, [("$ ", BLUE, "")]], (6, 2))
        rd = kali_reader()
        rows = [r["text"] for r in rd.read(shot, area(shot))]
        self.assertEqual((rd.cw, rd.ch), (CW, CH))                        # el del cursor era 1 px corto
        self.assertEqual(rows[2:5], ["kali", "6.19.14-amd64", "eth0     UP   22.22.22.101/24"])
        b, a = kali_line([("ls -la", BLUE, "")])
        self.assertIs(rd.check_typed(b, a, area(a), "ls -la")["ok"], True)      # y la línea del indicador también

    def test_la_sugerencia_gris_de_zsh_no_esta_tecleada(self):
        # tecleado «ls -l»; zsh sugiere en gris «a /etc/hosts» y el cursor (un bloque claro) tapa la «a», que sale oscura
        before = kali([HEAD, [("$ ", BLUE, "")]], (1, 2))
        after = kali([HEAD, [("$ ", BLUE, ""), ("ls -l", WHITE, ""), ("a /etc/hosts", (95, 100, 112), "")]], (1, 7),
                     inside="a")
        for rd in (self.rd, glyphs.Reader()):
            r = rd.check_typed(before, after, area(after), "ls -l")
            self.assertIsNot(r["ok"], False, r["why"])
            self.assertEqual(r["cells"], 5)
            for longer in ("ls -la", "ls -la /etc/hosts"):
                self.assertIs(rd.check_typed(before, after, area(after), longer)["ok"], False, longer)
        self.assertIs(self.rd.check_typed(before, after, area(after), "ls -l")["ok"], True)


class TestConsolaDeTexto(unittest.TestCase):
    def setUp(self):
        if not glyphs._console_font():
            self.skipTest("no están los tipos de la consola en este ordenador")
        self.font = {}
        for key, ch in glyphs._console_font().items():
            self.font.setdefault(ch, key)

    def console(self, lines, cursor=None, inverse=(), colors=None):
        img = Image.new("RGB", (640, 160), (0, 0, 0))
        px = img.load()
        for r, line in enumerate(lines):
            fg = (colors or {}).get(r, (170, 170, 170))
            for c, ch in enumerate(line):
                bits = self.font.get(ch, bytes(16))
                for y in range(16):
                    for x in range(8):
                        on = bool(bits[y] >> (7 - x) & 1) != (r in inverse)
                        if on:
                            px[c * 8 + x, r * 16 + y] = fg
        if cursor:
            r, c = cursor
            for y in (14, 15):
                for x in range(8):
                    px[c * 8 + x, r * 16 + y] = (170, 170, 170)
        return png(img)

    def test_lee_exacta_con_colores_video_inverso_y_cursor(self):
        lines = ["anna@anna:~$ [ 7476.099496] rcu: INFO: rcu_preempt", "Contraseña: ñ Ç à é 0O 1lI",
                 "--More--(12%)", "anna@anna:~$ ls"]
        shot = self.console(lines, cursor=(3, 15), inverse=(2,), colors={1: (255, 85, 85)})
        rows = glyphs.console_text(shot)
        self.assertEqual(rows[:4], lines)
        self.assertEqual(len(rows), 10)

    def test_una_ventana_no_es_una_consola(self):
        shot = term([PROMPT + "sudo apt update", "Obj:1 http://es.archive.ubuntu.com noble InRelease"])
        self.assertIsNone(glyphs.console_text(shot))
        self.assertIsNone(glyphs.console_text(png(Image.new("RGB", (640, 160)))))


class TestCeldaAdivinada(unittest.TestCase):
    """Una PowerShell recién abierta en el Terminal de Windows 11: la cabecera con sus renglones en blanco, el indicador
    y el cursor de barra. Con tan pocos renglones el alto de la celda no se puede medir y se supone (sale 16 por 18): un
    «no» sacado de esa suposición no es seguro. Antes daba por mal tecleadas órdenes bien tecleadas («falta tinta en la
    posición 8», «sobra alguna tecla»), el motor las reescribía tres veces y dejaba el paso sin hacer."""
    TOP = ["Windows PowerShell", "Copyright (C) Microsoft Corporation. Todos los derechos reservados.", "",
           "Instale la versión más reciente de PowerShell para obtener nuevas características", ""]
    P = "PS C:\\Users\\alumne> "

    def shot(self, typed):
        cols, rows, m = 80, 12, 8
        img = Image.new("RGB", (m + cols * CW + 3, m + rows * CH + 3), (12, 12, 12))
        d, f = ImageDraw.Draw(img), ImageFont.truetype(MONO, 13)
        lines = self.TOP + [self.P + typed]
        for r, line in enumerate(lines):
            for c, ch in enumerate(line):
                d.text((m + c * CW, m + r * CH), ch, font=f, fill=(204, 204, 204))
        r, c = len(lines) - 1, len(lines[-1])                # el cursor: una barra fina de todo el alto de la celda
        d.rectangle([m + c * CW, m + r * CH, m + c * CW, m + (r + 1) * CH - 1], fill=(204, 204, 204))
        return png(img)

    def test_una_orden_bien_tecleada_no_es_un_no_seguro(self):
        before = self.shot("")
        for text in ("ping 10.0.0.1 -n 2", "ssh alumne@192.168.56.10", "hostname", "dir C:\\Users"):
            rd, after = glyphs.Reader(), self.shot(text)
            self.assertTrue(rd._grid(after, area(after))[0]["guess"], "la prueba ya no fabrica una celda adivinada")
            r = rd.check_typed(before, after, area(after), text)
            self.assertIsNot(r["ok"], False, (text, r["why"]))
            self.assertIsNone(r.get("unsure"))               # sin celda segura tampoco hay letras «comprobadas»


    def test_el_alto_supuesto_es_el_de_los_renglones(self):
        """Con la cabecera y sus renglones en blanco el alto no se puede medir (se supone), pero el supuesto sale del
        paso que más se repite entre los renglones con letra: 18, no 16 (el alto de una letra más 2)."""
        after = self.shot("hostname")
        g = glyphs.Reader()._grid(after, area(after))[0]
        self.assertEqual((g["ch"], g["guess"]), (CH, True))


class TestCursorDeBarra(unittest.TestCase):
    """El cursor de barra a la izquierda de su celda: la del Terminal de Windows 11 no llega al 85 % del alto (se ha
    visto al 78 %) y se contaba como una tecla de más («sobra alguna tecla»). Ninguna letra puede pasar por él."""
    SIZES = ((9, 19, 15), (11, 24, 18), (14, 28, 23), (9, 18, 13))      # celda (ancho, alto) y tamaño de letra

    @staticmethod
    def cell(cw, ch, size, char=None, dx=0, bar=None):
        img = Image.new("L", (cw * 3, ch), 0)
        d = ImageDraw.Draw(img)
        if char:
            d.text((cw + dx, 1), char, font=ImageFont.truetype(MONO, size), fill=255)
        if bar:
            width, frac = bar
            tall = int(round(frac * ch))
            top = (ch - tall) // 2
            d.rectangle([cw + dx, top, cw + dx + width - 1, top + tall - 1], fill=255)
        a = np.asarray(img)[:, cw:2 * cw].astype(float)
        return np.clip(np.rint(255 * a / max(a.max(), 1)), 0, 255).astype(np.uint8).reshape(-1)

    def test_la_barra_baja_es_el_cursor(self):
        for cw, ch, size in self.SIZES:
            for width in (1, 2):
                for frac in (0.7, 0.78, 0.85, 1.0):
                    for dx in (0, 1):
                        self.assertTrue(glyphs.Reader._cursor(self.cell(cw, ch, size, bar=(width, frac), dx=dx), ch, cw),
                                        (cw, width, frac, dx))

    def test_ninguna_letra_es_el_cursor(self):
        for cw, ch, size in self.SIZES:
            for char in "l|I1i!:;[]jJtf":
                for dx in (-1, 0, 1):
                    self.assertFalse(glyphs.Reader._cursor(self.cell(cw, ch, size, char, dx), ch, cw), (cw, char, dx))


if __name__ == "__main__":
    unittest.main()
