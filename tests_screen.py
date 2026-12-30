import testkit  # noqa: F401
import io
import unittest

from PIL import Image, ImageDraw, ImageFont

import screen

SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"


def box(text, x, y, w=None, h=18):
    return {"text": text, "x": float(x), "y": float(y), "w": float(w or 8 * len(text)), "h": float(h), "score": 0.98}


def png(draw=None, bg=(40, 60, 90), size=(1280, 800)):
    """Una captura fabricada de un solo color (con `draw(ImageDraw)` para pintar algo encima)."""
    img = Image.new("RGB", size, bg)
    if draw:
        draw(ImageDraw.Draw(img))
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


PLAIN = png(lambda d: d.rectangle((60, 60, 1220, 740), fill=(48, 10, 36)))          # una pantalla con algo: no está apagada


def kind(items, os_kind="linux", **kw):
    return screen.state(kw.pop("image", PLAIN), items, os_kind, **kw)["kind"]


def term(*lines, x=71, y=84):
    """Los renglones de una terminal con ventana, uno debajo de otro."""
    return [box(t, x, y + 18 * n) for n, t in enumerate(lines)]


# los 9 textos del aviso de administrador real, medidos en una pantalla de 1280×800
UAC = [box("Control de cuentas de usuario", 435, 253, 190), box("Quieres permitir que esta aplicacion haga", 435, 300, 330),
       box("cambios en el dispositivo?", 435, 324, 200), box("Procesador de comandos de Windows", 480, 372, 280),
       box("Editor comprobado:MicrosoftWindows", 480, 412, 270), box("Mostrar mas detalles", 435, 440, 140),
       box("Sf", 529, 508, 18, 17), box("No", 731, 508, 18, 17)]
UAC.insert(5, box("Windows", 480, 392, 60))      # el noveno texto que se lee: un trozo suelto del programa


def desktop_texts(n=40):
    """Lo que se lee de un escritorio con ventanas detrás del aviso: iconos, un cmd, la barra de tareas."""
    return ([box("Papelera de reciclaje", 15, 59 + 70 * k, 90) for k in range(6)]
            + [box("C:\\Windows\\system32>ipconfig /release", 161, 233 + 18 * k, 330) for k in range(n - 10)]
            + [box("Escribe aqui para buscar.", 58, 768, 198), box("22:50", 1176, 764, 33), box("22/12/2026", 1160, 779, 65),
               box("Activar Windows", 1050, 700, 150)])


class Apagada(unittest.TestCase):
    def test_negra_es_off(self):
        st = screen.state(png(bg=(0, 0, 0)), [])
        self.assertEqual((st["kind"], st["who"]), ("off", None))

    def test_de_un_solo_color_es_off(self):
        self.assertEqual(kind([], image=png(bg=(30, 30, 30))), "off")

    def test_una_consola_con_una_linea_no_esta_apagada(self):
        img = png(lambda d: d.text((0, 0), "anna@anna:~$ ", fill=(170, 170, 170), font=ImageFont.truetype(MONO, 14)), bg=(0, 0, 0))
        self.assertEqual(kind([box("anna@anna:~$", 0, 0, 100)], image=img), "desktop")

    def test_texto_en_una_esquina_sin_leer_no_es_arranque(self):
        img = png(lambda d: d.text((0, 0), "anna@anna:~$ ", fill=(170, 170, 170), font=ImageFont.truetype(MONO, 14)), bg=(0, 0, 0))
        self.assertEqual(kind([], image=img), "desktop")


class Arranque(unittest.TestCase):
    def test_logotipo_en_medio_sin_texto(self):
        img = png(lambda d: d.ellipse((500, 300, 780, 500), fill=(0, 120, 215)), bg=(0, 0, 0))
        self.assertEqual(kind([], image=img), "boot")

    def test_texto_de_la_bios(self):
        items = [box("VVirtualBox", 30, 137, 591, 87), box("ORACLE", 252, 317, 142, 33), box("Press F12 to select boot device", 303, 459, 282)]
        self.assertEqual(kind(items, image=png(lambda d: d.rectangle((255, 325, 588, 471), fill=(200, 200, 200)), bg=(0, 0, 0))), "boot")

    def test_logotipo_de_virtualbox_sin_el_renglon_f12(self):
        # (prueba de verdad: recién encendida, el logotipo se funde y en un fotograma aún no se lee «Press F12…»)
        bios = png(lambda d: d.rectangle((255, 325, 588, 471), fill=(200, 200, 200)), bg=(0, 0, 0))
        for items in ([box("CVirtualBox", 30, 137, 591, 87), box("ORACLE", 252, 317, 142, 33)],
                      [box("ORACLE", 252, 317, 142, 33)], [box("VirtualBox", 30, 137, 591, 87)]):
            self.assertEqual(kind(items, image=bios), "boot", items)
        # con la barra del sistema o un indicador delante, no es arrancar (una ventana que habla de VirtualBox)
        self.assertEqual(kind([box("Oracle VirtualBox", 300, 300, 200), box("12:30", 600, 2, 40)], image=bios), "desktop")
        self.assertEqual(kind([box("alumne@cli:~$ virtualbox", 0, 0, 220)], image=bios), "desktop")

    def test_listado_de_arranque_de_linux(self):
        items = term("[  OK  ] Started Network Manager.", "[  OK  ] Reached target Network.", "         Starting Login Service...",
                     "[    1.234567] usb 1-1: new device", x=0, y=0)
        self.assertEqual(kind(items), "boot")

    def test_avisos_del_nucleo_tras_el_indicador_no_son_arranque(self):
        items = term("anna@anna:~$ [ 7476.099496] rcu: INFO: x", *["[ 7476.1] rcu: stall"] * 6, x=0, y=0)
        self.assertEqual(kind(items), "desktop")

    def test_una_pagina_web_de_bienvenida_no_es_arranque(self):
        # práctica de servidor web: la página de prueba en el navegador, con la barra de arriba (y su reloj) y la dirección
        bar = [box("Actividades", 12, 8, 80), box("23 de dic  16:31", 580, 8, 120)]
        for title, body in (("Welcome to nginx!", "If you see this page, the nginx web server is successfully installed"),
                            ("Bienvenidos al servidor web", "Pagina de prueba del departamento de informatica.")):
            page = [box(title, 90, 46, 140), box("localhost", 176, 89, 70), box(title, 110, 150, 300, 34), box(body, 110, 210, 520)]
            self.assertEqual(kind(bar + page), "desktop", title)
            self.assertEqual(kind(page[1:]), "desktop", title)      # sin barra, la dirección también delata al navegador

    def test_la_bienvenida_de_windows_al_entrar_si_es_arranque(self):
        self.assertEqual(kind([box("Bienvenido", 560, 380, 160, 40)], os_kind="windows"), "boot")
        self.assertEqual(kind([box("Preparando Windows", 520, 380, 240, 30), box("No apague el equipo", 540, 420, 200)],
                              os_kind="windows"), "boot")

    def test_consola_tapada_de_avisos_del_nucleo_tras_horas_encendida_no_es_arranque(self):
        # visto en una máquina real: 13 horas encendida y toda la consola llena de «rcu:», sin indicador a la vista
        items = term(*["[49373.888236] rcu: rcu_preempt kthread timer wakeup didn't happen for 60047 jiffies!",
                       "[49373.888546] rcu: Possible timer handling issue on cpu=0 timer-softirq=15856",
                       "[49373.888840] rcu: rcu_preempt kthread starved for 60050 jiffies!"] * 4, x=0, y=0)
        self.assertEqual(kind(items), "desktop")
        pronto = term("[    0.412345] usb 1-1: new device", "[    1.234567] sd 0:0:0:0: [sda] Attached SCSI disk",
                      "[    2.001200] EXT4-fs (sda2): mounted filesystem", x=0, y=0)
        self.assertEqual(kind(pronto), "boot")

    def test_el_menu_de_grub(self):
        items = [box("GNU GRUB  version 2.12", 100, 60, 250)] + [box(t, 100, 100 + 20 * n, 300) for n, t in enumerate(
            ["*Ubuntu", "Advanced options for Ubuntu", "Memory test (memtest86+x64.efi)", "UEFI Firmware Settings"])]
        self.assertEqual(kind(items + [box("Press enter to boot the selected OS", 100, 400, 350)]), "boot")

    def test_la_palabra_cargando_junto_a_un_indicador_no_es_arranque(self):
        self.assertEqual(kind(term("anna@anna:~$ echo Loading", "Loading", "anna@anna:~$")), "desktop")

    def test_la_palabra_iniciando_en_un_documento_no_es_arranque(self):
        items = [box("Iniciando el servicio de red", 100, 100 + 30 * k, 300) for k in range(3)] + desktop_texts(20)
        self.assertEqual(kind(items), "desktop")


class Bloqueo(unittest.TestCase):
    def test_cortina_con_el_reloj(self):
        st = screen.state(PLAIN, [box("8:24", 22, 559, 179, 86), box("miércoles, 23 de diciembre", 23, 671, 518, 45)])
        self.assertEqual((st["kind"], st["who"]), ("curtain", "student"))

    def test_un_reloj_pequeno_no_es_cortina(self):
        self.assertEqual(kind([box("22:50", 1176, 764, 33, 15), box("22/12/2026", 1160, 779, 65, 20)]), "desktop")

    def test_kali_con_los_tres_botones_separados(self):
        items = [box("kali", 3, 5, 31, 19), box("Tuesday,December 22 23:26", 488, 3, 206, 22), box("kali", 519, 338, 42, 26),
                 box("Switch User", 438, 432, 83, 21), box("Cancel", 569, 433, 51, 19), box("Unlock", 683, 431, 54, 22)]
        st = screen.state(PLAIN, items, size=(1189, 781))
        self.assertEqual((st["kind"], st["who"], st["detail"]["user"]), ("lock", "student", "kali"))

    def test_kali_pantalla_de_entrada_es_iniciar_sesion(self):
        # (prueba de verdad: recién encendida, la pantalla de entrada de Kali —el usuario, «Cancel» y «Log In»— se tomaba
        # por escritorio: el Asistente no sacaba la tarjeta «Inicia sesión»)
        items = [box("kali", 3, 3, 30, 18), box("us 29 Dec,19:13", 993, 1, 191, 23), box("kali", 549, 334, 30, 19),
                 box("Cancel", 459, 437, 50, 22), box("Log In", 684, 436, 50, 25), box("KALI", 533, 638, 126, 54)]
        st = screen.state(PLAIN, items, size=(1189, 781))
        self.assertEqual((st["kind"], st["who"], st["detail"]["user"]), ("login", "student", "kali"))
        for cancelar, entrar in (("Cancelar", "Iniciar sesión"), ("Cancel·la", "Inicia la sessió")):
            otros = [box("kali", 549, 334, 30, 19), box(cancelar, 459, 437, 70, 22), box(entrar, 684, 436, 110, 25)]
            self.assertEqual(screen.state(PLAIN, otros, size=(1189, 781))["kind"], "login", entrar)
        # una ventana corriente (con «OK») o una terminal abierta no son la pantalla de entrada
        self.assertEqual(kind([box("Log In", 684, 436, 50, 25), box("Cancel", 459, 437, 50, 22), box("OK", 300, 437, 30, 22)]),
                         "desktop")
        self.assertEqual(kind([box("Log In", 684, 436, 50, 25), box("Cancel", 459, 437, 50, 22),
                               box("prova1@kali:~$", 10, 600, 120, 18)]), "desktop")

    def test_kali_con_un_logotipo_enorme_leido_como_texto(self):
        items = [box("kali", 3, 5, 32, 19), box("kali", 1205, 688, 42, 26), box("ALI", 1460, 720, 244, 144),
                 box("Switch User", 1123, 782, 85, 20), box("Cancel", 1255, 783, 51, 18), box("Unlock", 1369, 782, 53, 21)]
        st = screen.state(PLAIN, items, size=(2560, 1481))
        self.assertEqual((st["kind"], st["detail"]["user"]), ("lock", "kali"))

    def test_una_ventana_de_propiedades_no_es_la_pantalla_de_bloqueo(self):
        """(E1-r2) «Propiedades de Bloquear ping ICMPv4» (una regla del cortafuegos de Windows) con Aceptar y Cancelar
        se parece a «Desbloquear» y a XFCE (Unlock + Cancel). La pantalla de bloqueo de verdad no lleva título de
        «Propiedades…» ni Aceptar/OK/Aplicar: es el escritorio, y la práctica sigue."""
        fw = [box("Propiedades de Bloquear ping ICMPv4", 300, 110, 300, 18), box("General", 310, 140, 60),
              box("Nombre:", 330, 180, 70), box("Bloquear ping ICMPv4", 330, 200, 200), box("Descripción:", 330, 230, 90),
              box("Habilitado", 330, 280, 90), box("Acción", 330, 310, 60), box("Permitir la conexión", 350, 335, 160),
              box("Bloquear la conexión", 350, 385, 160), box("Aceptar", 420, 520, 75, 23), box("Cancelar", 505, 520, 75, 23)]
        for extra in ([], [box("Aplicar", 590, 520, 75, 23)]):
            with self.subTest(aplicar=bool(extra)):
                self.assertEqual(kind(fw + extra), "desktop")
        # sin el título, con un botón que dice OK: tampoco
        self.assertEqual(kind([box("Desbloquear el puerto 22", 330, 200, 200), box("OK", 420, 520, 75, 23),
                               box("Cancel", 505, 520, 75, 23)]), "desktop")
        # en inglés, «… Properties»
        self.assertEqual(kind([box("Unlock rule Properties", 300, 110, 300, 18), box("Cancel", 505, 520, 75, 23)]), "desktop")
        # y el bloqueo de XFCE de verdad (Unlock, Switch User, Cancel) sigue siendo bloqueo
        self.assertEqual(kind([box("alumne", 519, 338, 42, 26), box("Switch User", 438, 432, 83, 21),
                               box("Cancel", 569, 433, 51, 19), box("Unlock", 683, 431, 54, 22)]), "lock")

    def test_windows_bloqueado_pide_la_contrasena(self):
        items = [box("Anna", 600, 390, 81, 44), box("Contrasenia", 502, 478, 78, 17), box("Opciones de inicio de sesion", 560, 600, 200)]
        st = screen.state(PLAIN, items)
        self.assertEqual((st["kind"], st["detail"]["user"], st["field"] is not None), ("lock", "Anna", True))

    def test_inicio_de_windows_con_lista_de_usuarios(self):
        users = ["Anna", "adminanna", "MariaFerrer", "MariaFont", "MariaMas", "MariaPuig", "MariaRoca", "MariaSala"]
        items = [box(u, 93, 56 + 56 * n, 75) for n, u in enumerate(users)] + [box("Anna", 600, 390, 81, 44), box("Contrasenia", 502, 478, 78, 17)]
        st = screen.state(PLAIN, items)
        self.assertEqual((st["kind"], st["who"], st["detail"]["user"]), ("login", "student", "Anna"))

    def test_el_campo_dice_introduce_la_contrasena(self):
        for label in ("Enter password", "Introduce la contraseña", "Escribir PIN", "Password", "PIN"):
            self.assertEqual(kind([box("Anna", 600, 390, 81, 44), box(label, 502, 478, 150)]), "lock", label)

    def test_ctrl_alt_supr(self):
        self.assertEqual(kind([box("Presione Ctrl+Alt+Supr para desbloquear.", 440, 380, 400)]), "lock")
        self.assertEqual(kind([box("Presione Ctrl+Alt+Supr para iniciar sesión.", 440, 380, 400)]), "login")

    def test_lista_de_gnome_sin_elegir_usuario(self):
        self.assertEqual(kind([box("Anna", 500, 300, 60), box("¿No está en la lista?", 500, 600, 180)]), "login")

    def test_un_cuadro_de_cambiar_contrasena_no_es_bloqueo(self):
        items = [box("Cambiar contrasena", 500, 200, 150), box("Contrasenia", 500, 260, 80), box("Aceptar", 520, 400, 60),
                 box("Cancelar", 640, 400, 66)]
        self.assertEqual(kind(items), "desktop")

    def test_los_ajustes_con_una_fila_de_contrasena_no_son_inicio_de_sesion(self):
        side = ["Aplicaciones", "Notificaciones", "Buscar", "Compartir", "Bienestar", "Teclado", "Impresoras", "Accesibilidad"]
        items = [box(t, 200, 144 + 45 * n, 120) for n, t in enumerate(side)] + [box("Usuarios", 762, 110, 67)]
        items += [box("Nombre", 492, 379, 60), box("Contrasenia", 492, 437, 80), box("Idioma", 492, 500, 50)]
        self.assertEqual(kind(items), "desktop")

    def test_bloqueo_con_una_terminal_abierta_detras_no_vale(self):
        items = term("ubuntuanna@ubuntuanna-VirtualBox:~$ ls") + [box("Contrasenia", 500, 478, 78, 17)]
        self.assertNotEqual(kind(items), "lock")


class Consola(unittest.TestCase):
    def test_login_de_una_consola_de_texto(self):
        st = screen.state(PLAIN, [box("Ubuntu 26.04.1 LTS anna tty1", 0, 0), box("anna login:", 0, 32)])
        self.assertEqual((st["kind"], st["who"]), ("tty_login", "student"))

    def test_login_con_avisos_del_nucleo_detras(self):
        items = [box("Ubuntu 26.04.1 LTS anna tty1", 0, 0), box("anna login:", 0, 32), box("[  412.123456] rcu: INFO: stall", 0, 48)]
        self.assertEqual(kind(items), "tty_login")

    def test_contrasena_del_inicio_de_sesion(self):
        items = [box("anna login: anna", 0, 32), box("Password:", 0, 48)]
        st = screen.state(PLAIN, items)
        self.assertEqual((st["kind"], st["who"]), ("tty_password", "student"))

    def test_login_dentro_de_una_ventana_no_es_de_la_consola(self):
        # un telnet desde una terminal con ventana: lo contesta el guion, no el alumno
        self.assertEqual(kind(term("anna@kali:~$ telnet 10.0.0.5", "metasploitable login:")), "desktop")

    def test_la_consola_real_se_lee_con_los_tipos_del_sistema(self):
        import glyphs
        if glyphs.console_text(PLAIN) is None and not glyphs._console_font():
            self.skipTest("faltan los tipos de la consola")
        font = glyphs._console_font()
        inv = {c: k for k, c in font.items()}
        img = Image.new("RGB", (1280, 800), (0, 0, 0))
        for n, text in enumerate(["anna@anna:~$ sudo apt update", "[sudo] password for anna: "]):
            for i, ch in enumerate(text):
                if ch != " ":
                    cell = Image.new("L", (8, 16))
                    cell.putdata([170 if b else 0 for byte in inv[ch] for b in [(byte >> (7 - j)) & 1 for j in range(8)]])
                    img.paste(cell.convert("RGB"), (8 * i, 16 * n))
        out = io.BytesIO()
        img.save(out, "PNG")
        st = screen.state(out.getvalue())          # sin textos: los lee la consola exacta, sin el lector
        self.assertEqual((st["kind"], st["detail"]["sudo"]), ("password", True))


class Contrasena(unittest.TestCase):
    def test_sudo_en_sus_tres_formas(self):
        for line in ("[sudo] password for anna:", "[sudo] contraseña para ubuntuanna:", "[sudo: authenticate] Password:",
                     "[sudo] contraseia para ubuntuanna:"):
            st = screen.state(PLAIN, term("ubuntuanna@ubuntuanna-VirtualBox:~$ sudo apt update", line))
            self.assertEqual((st["kind"], st["who"], st["detail"]["sudo"]), ("password", "student", True), line)
            self.assertEqual(st["detail"]["line"], line)

    def test_otras_peticiones(self):
        for line in ("Contraseña:", "Password:", "Contrasenya:", "Contrasenia:", "contrasefia:", "contraseia:", "contrasena:",
                     "Enter passphrase for key '/home/anna/.ssh/id_rsa':", "Enter PEM pass phrase:", "anna@10.0.0.5's password:",
                     "Contraseña actual:", "(current) UNIX password:"):
            st = screen.state(PLAIN, term("anna@anna:~$ su -", line))
            self.assertEqual((st["kind"], st["detail"]["sudo"]), ("password", False), line)

    def test_la_nueva_contrasena_la_contesta_el_guion(self):
        for line in ("New password:", "Nueva contraseña:", "Retype new password:", "Vuelva a escribir la nueva contraseña:",
                     "Enter new UNIX password:", "Confirm password:"):
            self.assertEqual(kind(term("anna@anna:~$ passwd", line)), "desktop", line)

    def test_una_contrasena_mas_arriba_con_el_indicador_debajo_no_cuenta(self):
        self.assertEqual(kind(term("anna@anna:~$ su -", "Contraseña:", "su: Fallo de autenticación", "anna@anna:~$")), "desktop")

    def test_texto_del_mismo_renglon_a_la_derecha_no_cuenta_como_debajo(self):
        items = term("anna@anna:~$ su -", "Contraseña:") + [box("WinZip", 700, 100 + 18)]
        self.assertEqual(kind(items), "password")

    def test_la_barra_de_tareas_de_windows_no_cuenta(self):
        items = term("C:\\Windows\\system32>runas /user:admin cmd", "Enter the password for admin:", x=161, y=200)
        items += [box("Escribe aqui para buscar.", 58, 768, 198), box("22:50", 1176, 764, 33)]
        self.assertEqual(kind(items, "windows"), "password")

    def test_otra_ventana_debajo_en_otra_columna_no_cuenta_pero_en_la_misma_si(self):
        base = term("anna@anna:~$ su -", "Contraseña:")
        self.assertEqual(kind(base + [box("Papelera", 400, 300)]), "password")
        self.assertEqual(kind(base + [box("su: fallo", 72, 300)]), "desktop")

    def test_el_cursor_pegado_o_los_dos_puntos_perdidos_no_estropean(self):
        for line in ("Contraseña: _", "Contraseña: I", "Password:|", "[sudo] contraseña para anna", "Contraseña", "Password;"):
            self.assertEqual(kind(term("anna@anna:~$ su -", line)), "password", line)

    def test_un_renglon_final_que_solo_habla_de_contrasenas_no_es_una_peticion(self):
        for line in ("Cambiando la contraseña de anna.", "passwd: contraseña actualizada correctamente", "Cambiar contraseña"):
            self.assertEqual(kind(term("anna@anna:~$ passwd", line)), "desktop", line)


class AvisoAdministrador(unittest.TestCase):
    def test_el_aviso_real_de_consentimiento(self):
        st = screen.state(PLAIN, UAC, "windows")
        self.assertEqual((st["kind"], st["who"], st["detail"]["program"]), ("uac_consent", "app", "Procesador de comandos de Windows"))
        # el clic cae dentro del botón «Sí» (el texto está en 529-547 × 508-525)
        self.assertTrue(529 <= st["yes"][0] <= 547 and 508 <= st["yes"][1] <= 525, st["yes"])

    def test_con_40_textos_de_un_escritorio_detras(self):
        items = UAC + desktop_texts(40)
        self.assertGreater(len(items), 40)
        st = screen.state(PLAIN, items, "windows")
        self.assertEqual(st["kind"], "uac_consent")
        self.assertTrue(529 <= st["yes"][0] <= 547 and 508 <= st["yes"][1] <= 525, st["yes"])

    def test_si_no_se_lee_el_si_es_el_simetrico_del_no(self):
        items = [it for it in UAC if it["text"] != "Sf"]
        st = screen.state(PLAIN, items, "windows")
        self.assertEqual(st["kind"], "uac_consent")
        self.assertTrue(abs(st["yes"][0] - 539) <= 3 and abs(st["yes"][1] - 516) <= 3, st["yes"])

    def test_el_si_se_lee_de_varias_maneras(self):
        for text in ("Si", "Sí", "S1", "Sl", "Yes"):
            items = [box(text, 529, 508, 18, 17) if it["text"] == "Sf" else it for it in UAC]
            self.assertEqual(screen.state(PLAIN, items, "windows")["yes"], (538, 516), text)

    def test_en_ingles_y_en_catalan(self):
        en = [box("User Account Control", 435, 253, 170), box("Do you want to allow this app to make", 435, 300, 320),
              box("changes to your device?", 435, 324, 190), box("Windows Command Processor", 480, 372, 250),
              box("Verified publisher: Microsoft Windows", 480, 412, 290), box("Show more details", 435, 440, 120),
              box("Yes", 520, 508, 30, 17), box("No", 731, 508, 18, 17)]
        self.assertEqual(kind(en, "windows"), "uac_consent")
        ca = [box("Control de comptes d'usuari", 435, 253, 190), box("Voleu permetre que aquesta aplicacio faci", 435, 300, 330),
              box("canvis al dispositiu?", 435, 324, 160), box("Si", 529, 508, 18, 17), box("No", 731, 508, 18, 17)]
        self.assertEqual(kind(ca, "windows"), "uac_consent")

    def test_con_campo_de_contrasena(self):
        items = UAC[:6] + [box("Para continuar, escribe un nombre de usuario y", 435, 460, 330), box("Administrador", 500, 500, 100),
                           box("Contrasenia", 500, 530, 80), box("Si", 529, 580, 18, 17), box("No", 731, 580, 18, 17)]
        st = screen.state(PLAIN, items, "windows")
        self.assertEqual((st["kind"], st["who"]), ("uac_cred", "student"))
        self.assertIsNone(st["yes"])

    def test_las_palabras_dentro_de_un_documento_no_saltan(self):
        doc = [box("El Control de cuentas de usuario (UAC) avisa cuando un programa pide permisos; si aparece la", 100, 100, 700),
               box("pregunta Quieres permitir que esta aplicacion haga cambios en el dispositivo? hay que mirar el editor.", 100, 120, 760)]
        self.assertEqual(kind(doc, "windows"), "desktop")
        self.assertEqual(kind(doc + [box("Mostrar mas detalles", 100, 600, 140)], "windows"), "desktop")

    def test_las_palabras_en_una_terminal_no_saltan(self):
        items = term('C:\\Users\\Anna>echo "Control de cuentas de usuario"', "Control de cuentas de usuario",
                     "C:\\Users\\Anna>echo No", "No", "C:\\Users\\Anna>", x=161, y=200)
        self.assertEqual(kind(items, "windows"), "desktop")

    def test_titulo_y_pregunta_sin_los_botones_leidos(self):
        st = screen.state(PLAIN, UAC[:5], "windows")
        self.assertEqual((st["kind"], st["who"], st["yes"]), ("uac_consent", "student", None))

    def test_el_titulo_de_la_ventana_de_ajustes_no_es_el_aviso(self):
        items = [box("Configuracion de Control de cuentas de usuario", 300, 100, 400), box("Aceptar", 500, 500), box("Cancelar", 600, 500)]
        self.assertEqual(kind(items, "windows"), "desktop")


class Autenticacion(unittest.TestCase):
    ITEMS = [box("Se necesitaautenticacion", 521, 220, 238, 23), box("Authentication is needed to run /usr/bin/true' as the", 443, 259, 393),
             box("user", 623, 282), box("Kontrasena", 492, 445, 82), box("Cancelar", 502, 561, 66), box("Autenticar", 708, 563, 77)]

    def test_la_ventana_de_polkit(self):
        st = screen.state(PLAIN, self.ITEMS + desktop_texts(30))
        self.assertEqual((st["kind"], st["who"]), ("auth", "student"))

    def test_en_ingles_y_catalan(self):
        self.assertEqual(kind([box("Authentication Required", 500, 200), box("Cancel", 500, 500), box("Authenticate", 700, 500)]), "auth")
        self.assertEqual(kind([box("Cal autenticació", 500, 200), box("Cancel·la", 500, 500), box("Autentica", 700, 500)]), "auth")

    def test_el_texto_en_una_pagina_de_manual_no_es_una_ventana(self):
        items = term("polkit(8)", "Authentication is required for this action unless the user is allowed.", "anna@anna:~$")
        self.assertEqual(kind(items), "desktop")


class ProgramaNoResponde(unittest.TestCase):
    """El aviso de que un programa no responde (GNOME: «Forzar la salida · Esperar»; Windows: «Cerrar el programa ·
    Esperar a que el programa responda»): hay que esperar, nunca pulsar «Forzar la salida»."""
    # lo que se lee del aviso de GNOME en castellano (1280×800), con la ventana de Configuración y una terminal detrás
    GNOME = [box("«Configuracion>noresponde", 535, 349, 276, 25), box("Puede elegir esperar un momento para que continue o forzar", 466, 389, 412, 24),
             box("a la aplicacion a terminar", 586, 410, 174, 20), box("Forzar la salida", 512, 463, 108, 20), box("Esperar", 749, 464, 61, 20)]
    BEHIND = ([box("Region e idioma", 555, 172, 112, 23), box("Fecha y hora", 556, 230, 89, 20), box("Sistema", 199, 698, 88, 22)]
              + term(*["alumne@srv01:~$ ping -c 2 10.0.0.1", "64 bytes from 10.0.0.1"] * 8, "alumne@srv01:~$", x=70, y=157))

    def test_el_aviso_de_gnome_es_esperar(self):
        st = screen.state(PLAIN, self.GNOME + self.BEHIND)
        self.assertEqual((st["kind"], st["who"], st["yes"], st["field"]), ("busy", None, None, None))
        self.assertFalse(screen.needs_student(st))
        self.assertEqual(st["detail"]["program"], "Configuracion")
        self.assertEqual(st["why"], "«Configuracion» no responde: espero a que vuelva.")
        x, y = st["detail"]["wait"]                           # el centro del botón «Esperar» (749-810 × 464-484)
        self.assertTrue(749 <= x <= 810 and 464 <= y <= 484, st["detail"]["wait"])

    def test_en_catalan_y_en_ingles(self):
        ca = [box("«Parametres» no respon.", 540, 349, 230, 25), box("Força la sortida", 512, 463, 110, 20), box("Espera", 749, 464, 55, 20)]
        en = [box("“Settings” is not responding.", 520, 349, 260, 25), box("Force Quit", 512, 463, 80, 20), box("Wait", 749, 464, 35, 20)]
        for items, program in ((ca, "Parametres"), (en, "Settings")):
            st = screen.state(PLAIN, items + self.BEHIND)
            self.assertEqual((st["kind"], st["detail"]["program"]), ("busy", program), items[0]["text"])
            self.assertTrue(749 <= st["detail"]["wait"][0] <= 804, st["detail"])

    def test_el_aviso_de_windows(self):
        es = [box("Bloc de notas no responde", 420, 300, 220, 22), box("Si cierra el programa, puede perder informacion.", 420, 340, 340),
              box("Cerrar el programa", 450, 390, 150), box("Esperar a que el programa responda", 450, 430, 270)]
        en = [box("Notepad is not responding", 420, 300, 220, 22), box("Close the program", 450, 390, 140),
              box("Wait for the program to respond", 450, 430, 250)]
        for items, program in ((es, "Bloc de notas"), (en, "Notepad")):
            st = screen.state(PLAIN, items + desktop_texts(20), "windows")
            self.assertEqual((st["kind"], st["detail"]["program"]), ("busy", program), program)
            self.assertTrue(450 <= st["detail"]["wait"][0] <= 720 and 430 <= st["detail"]["wait"][1] <= 448, st["detail"])

    def test_con_la_frase_y_un_boton_o_con_los_dos_botones(self):
        st = screen.state(PLAIN, self.GNOME[:4] + self.BEHIND)          # «Esperar» sin leer: espera igual, sin punto
        self.assertEqual((st["kind"], st["detail"]["wait"]), ("busy", None))
        st = screen.state(PLAIN, self.GNOME[1:] + self.BEHIND)          # la frase sin leer, los dos botones sí
        self.assertEqual((st["kind"], st["detail"]["program"]), ("busy", ""))
        self.assertEqual(st["why"], "Un programa no responde: espero a que vuelva.")

    def test_no_responde_sin_botones_no_es_el_aviso(self):
        items = term("alumne@srv01:~$ ./comprueba.sh", "el servidor no responde", "alumne@srv01:~$")
        self.assertEqual(kind(items), "desktop")
        web = [box("Mozilla Firefox", 500, 10, 130), box("La pagina no responde", 450, 300, 200), box("Recargar", 520, 360, 70)]
        self.assertEqual(kind(web), "desktop")
        self.assertEqual(kind([box("Bloc de notas (No responde)", 300, 100, 230)] + desktop_texts(20), "windows"), "desktop")
        # un botón suelto lejos de la frase (otra ventana) tampoco
        self.assertEqual(kind(items + [box("Esperar", 1100, 760, 60)]), "desktop")


class Resultado(unittest.TestCase):
    def test_la_forma_del_resultado(self):
        st = screen.state(PLAIN, term("anna@anna:~$"))
        self.assertEqual(set(st), {"kind", "who", "why", "yes", "field", "detail"})
        self.assertEqual((st["kind"], st["who"], st["yes"]), ("desktop", None, None))

    def test_todos_los_avisos_para_el_alumno_tienen_frase(self):
        for items in (term("Contraseña:"), [box("Anna", 600, 390), box("Contrasenia", 502, 478)], UAC[:5]):
            st = screen.state(PLAIN, items)
            self.assertTrue(st["why"].endswith(".") and st["why"][0].isupper(), st["why"])

    def test_needs_student(self):
        self.assertTrue(screen.needs_student(screen.state(PLAIN, term("Contraseña:"))))
        self.assertFalse(screen.needs_student(screen.state(PLAIN, UAC, "windows")))     # lo puede aceptar la app
        self.assertFalse(screen.needs_student(screen.state(PLAIN, term("anna@anna:~$"))))

    def test_gone(self):
        ask = screen.state(PLAIN, term("anna@anna:~$ su -", "Contraseña:"))
        again = screen.state(PLAIN, term("anna@anna:~$ su -", "Contraseña:"))
        done = screen.state(PLAIN, term("anna@anna:~$ su -", "Contraseña:", "root@anna:~#"))
        second = screen.state(PLAIN, term("anna@anna:~$ su -", "Contraseña:", "su: fallo", "Contraseña:"))
        self.assertFalse(screen.gone(ask, again))
        self.assertTrue(screen.gone(ask, done))                  # la petición ya no es la última
        self.assertTrue(screen.gone(ask, second))                # otra petición, más abajo
        self.assertTrue(screen.gone(ask, screen.state(PLAIN, [])))


class ConElLector(unittest.TestCase):
    """Con una imagen fabricada y el lector de verdad (sin items): lo que se ve se clasifica."""

    @staticmethod
    def draw(lines, bg, fg, font, size=(1280, 800)):
        def paint(d):
            for text, x, y in lines:
                d.text((x, y), text, fill=fg, font=font)
        return png(paint, bg=bg, size=size)

    def test_peticion_de_sudo_en_una_terminal(self):
        font = ImageFont.truetype(MONO, 15)
        img = self.draw([("anna@anna:~$ sudo apt update", 70, 84), ("[sudo] password for anna:", 70, 104)], (48, 10, 36), (230, 230, 230), font)
        st = screen.state(img)
        self.assertEqual((st["kind"], st["detail"]["sudo"]), ("password", True))
        img = self.draw([("anna@anna:~$ sudo apt update", 70, 84), ("Hit:1 http://es.archive.ubuntu.com", 70, 104),
                         ("anna@anna:~$", 70, 124)], (48, 10, 36), (230, 230, 230), font)
        self.assertEqual(screen.state(img)["kind"], "desktop")

    def test_bloqueo_con_botones_separados(self):
        font = ImageFont.truetype(SANS, 17)
        big = ImageFont.truetype(SANS, 24)

        def paint(d):
            d.text((519, 338), "kali", fill=(255, 255, 255), font=big)
            for text, x in (("Switch User", 438), ("Cancel", 569), ("Unlock", 683)):
                d.text((x, 432), text, fill=(255, 255, 255), font=font)
        st = screen.state(png(paint, bg=(30, 40, 70), size=(1189, 781)))
        self.assertEqual((st["kind"], st["detail"]["user"]), ("lock", "kali"))

    def test_aviso_de_administrador(self):
        font = ImageFont.truetype(SANS, 15)

        def paint(d):
            d.rectangle((400, 230, 860, 560), fill=(240, 240, 240))
            for text, x, y in (("Control de cuentas de usuario", 435, 253), ("¿Quieres permitir que esta aplicación haga", 435, 300),
                               ("cambios en el dispositivo?", 435, 324), ("Procesador de comandos de Windows", 480, 372),
                               ("Sí", 529, 508), ("No", 731, 508)):
                d.text((x, y), text, fill=(0, 0, 0), font=font)
        st = screen.state(png(paint, bg=(15, 15, 20)), os_kind="windows")
        self.assertEqual(st["kind"], "uac_consent")
        self.assertTrue(500 <= st["yes"][0] <= 580 and 495 <= st["yes"][1] <= 535, st["yes"])

    def test_aviso_de_programa_que_no_responde(self):
        font, big = ImageFont.truetype(SANS, 15), ImageFont.truetype(SANS, 19)

        def paint(d):
            d.rounded_rectangle((440, 320, 900, 500), 14, fill=(250, 250, 250))
            d.text((530, 345), "«Configuración» no responde", fill=(30, 30, 30), font=big)
            d.text((466, 389), "Puede elegir esperar un momento para que continúe o forzar", fill=(30, 30, 30), font=font)
            d.text((512, 463), "Forzar la salida", fill=(30, 30, 30), font=font)
            d.text((749, 463), "Esperar", fill=(30, 30, 30), font=font)
        st = screen.state(png(paint, bg=(60, 60, 60)))
        self.assertEqual(st["kind"], "busy")
        self.assertTrue(740 <= st["detail"]["wait"][0] <= 820 and 455 <= st["detail"]["wait"][1] <= 485, st["detail"])


class ConsolaTapadaDeAvisos(unittest.TestCase):
    """Consola de texto llena de avisos del núcleo, con el indicador fuera de la pantalla: no es arranque, ni está
    ocupada; un Intro deja el indicador a la vista."""

    def test_un_intro_y_luego_la_orden(self):
        from tests_steps_term import Consola as FakeConsole, ready
        cons = FakeConsole()
        cons.lines = ["[49373.%06d] rcu: rcu_preempt kthread starved for %d jiffies!" % (k, 60000 + k) for k in range(24)]
        cons.prompt = ""
        with ready('executa "id"', cons) as (run, go):
            real = cons.enter
            cons.enter = lambda: (setattr(cons, "prompt", cons.base) if not cons.prompt else None, real())[1]
            self.assertEqual(go(), [])
            self.assertEqual([d[0] for d in cons.log], ["enter", "type", "enter"])
            self.assertEqual(cons.ran[-1], "id")


if __name__ == "__main__":
    unittest.main()
