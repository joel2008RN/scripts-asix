"""Pruebas del validador del código de práctica: lo que acepta, lo que rechaza y la ida y vuelta con el editor.

    .venv/bin/python -m unittest tests_dsl -v
"""
import testkit  # noqa: F401
import unittest

import server
from testkit import CODE


class Validador(unittest.TestCase):
    def test_ida_y_vuelta(self):
        doc, problems = server.import_script(CODE)
        errors, _, code, _ = server.build_doc(doc)
        self.assertEqual((problems, errors), ([], []))
        self.assertEqual(server.import_script(code)[0], doc)

    def test_rutas_de_windows(self):
        code = 'PRACTICA="T"\nTITOL="t"\nobre "C:\\Windows\\System32"\nexecuta "dir C:\\\\Users \\$HOME \\"hola\\""\nfinal'
        doc, problems = server.import_script(code)
        self.assertEqual(problems, [])
        self.assertEqual(doc["steps"][0]["a"][0], "C:\\Windows\\System32")          # las barras de una ruta no se pierden
        self.assertEqual(doc["steps"][1]["a"][0], 'dir C:\\Users \\$HOME "hola"')  # y lo escapado sigue funcionando (\$ en el JSON)
        errors, _, again, _ = server.build_doc(doc)
        self.assertEqual(errors, [])
        self.assertEqual(server.import_script(again)[0]["steps"], doc["steps"])     # ida y vuelta sin cambios

    def test_rechaza_lo_peligroso(self):
        for bad in ('executa "ls"; rm -rf /', 'rm -rf /', 'executa $(whoami)', 'funcio_inventada "x"'):
            doc, problems = server.import_script('PRACTICA="T"\nTITOL="t"\n' + bad + "\nfinal")
            errors = server.build_doc(doc)[0]
            self.assertTrue(problems or errors, bad)

    def test_variable_desconocida(self):
        # una variable que nadie ha preguntado no se sustituye: se deja tal cual para la terminal de la VM
        doc, _ = server.import_script('PRACTICA="T"\nTITOL="t"\nmanual "x"\nexecuta "ping $IP_KALI"\nfinal')
        self.assertIn('\\$IP_KALI', server.build_doc(doc)[2])

    def test_validador_ip_de(self):
        ok = 'PRACTICA="T"\nTITOL="t"\nmanual "x"\nip_de IP_META meta "Metasploitable 2"\nexecuta "ping -c 1 $IP_META"\nfinal'
        body = ok.split("\n", 2)[2]
        self.assertEqual(server.check_body(body)[0], [])
        for bad in ('ip_de ip_meta meta', 'ip_de IP_META "meta 2"', "ip_de IP_META"):
            self.assertTrue(server.check_body(body.replace('ip_de IP_META meta "Metasploitable 2"', bad))[0], bad)
        doc, problems = server.import_script(ok)
        self.assertEqual(problems, [])
        self.assertIn('ip_de IP_META meta "Metasploitable 2"', server.build_doc(doc)[2])


# ---------------------------------------------------------------- versión 2 del lenguaje

import ast
import json
import subprocess
import sys
from pathlib import Path

import dsl
import vm

HERE = Path(__file__).resolve().parent
HEAD = 'PRACTICA="T"\nTITOL="t"\n\n'
SKILL_EXEMPLES = HERE / "skill" / "codi-practica-asix" / "exemples"

V2 = r'''PRACTICA="T2"
TITOL="Prova v2"
MODUL="MP05"
RA="RA2"
PROFESSOR="Anna"
CURS="2026-27"

context "Objectiu de la practica"
titol "1" "Usuaris"
text "Un paràgraf sense captura"
context "Nomes aquest apartat"
xarxa_nat "ISO1" "22.22.22.0/24"
vm kali "Kali" kali
connecta_xarxa "ISO1"
connecta_pont 1
terminal "powershell admin"
obre "lusrmgr.msc" "Usuarios y grupos locales"
obre_admin "cmd"
neteja "sudo userdel -r jv1" 20
executa "id $USUARI_VM" 5
llegeix NUM "re:uid=(\d+)"
llegeix IP_X "ip" "inet"
executa "ping -c 1 $IP_X"
ha_de_sortir "1 received|1 recibidos" 10
executa_error "cat /root/x" "Permission denied|Permiso denegado" 5
repeteix_fins "systemctl is-active ssh" "active" 30
executa_tot "man ls" "(END)" 3
fitxer "/tmp/x.txt" "afegeix"
linia "primera"
linia "    sangrada"
linia ""
fi_fitxer
si_surt "error" executa "echo $NOM"
si_no_veu "Listo" dins "Terminal" clic_text "Aceptar" 2
dins "Usuario nuevo" omple "Nombre" "jv1" "dreta" 2
marca "Automático" 2
desmarca "Recordar"
tria "Idioma" "Español"
marca_cella "Cambiar" "Permitir"
desmarca_cella "Leer" "Denegar"
clic_prop "Papelera" "sobre" 30
roda "avall" 3
roda_fins "Final" "amunt"
clic_icona "Papelera" "dalt dreta"
doble_clic_icona "Papelera"
clic_dret_icona "Papelera"
doble_clic_text "Carpeta"
clic_dret_text "Carpeta" 2
clic 50 50
doble_clic 50 50 2
clic_dret 20 20
mou 10 10
espera 2
espera_text "Listo" 10
espera_no_text "Cargando" 30
espera_calma 5
ressalta "Listo|Hecho"
captura_vm "Se ve el usuario" "Usuario creado" "finestra"
sessio "jv1" "Clau123"
sessio_alumne
pc "Cisco Packet Tracer"
pc_obre "R1" "CLI"
pc_ip "PC0" "192.168.1.10" "255.255.255.0" "192.168.1.1"
tecla "ctrl+alt+t"
tecleja "hola"
escriu "s"
si_falla manual "Fes-ho tu"
ip_de IP_META meta "Metasploitable 2"
pregunta DADA "Quina dada?"
captura "Que" "x"
final
'''


def check(body, pre='executa "ls"', ctx=True):
    """Valida unas líneas puestas en un guion mínimo (con una orden antes y un context). Devuelve (errores, avisos)."""
    return dsl.check_code(HEAD + ('context "o"\n' if ctx else "") + (pre + "\n" if pre else "") + body + "\nfinal\n")


class Version2(unittest.TestCase):
    def test_un_guion_con_todos_los_pasos_nuevos_vale(self):
        errors, _ = dsl.check_code(V2)
        self.assertEqual(errors, [])
        self.assertEqual({s["fn"] for s in dsl.import_script(V2)[0]["steps"]} | {"final"}, set(dsl.FUNCS))     # usa todos los pasos

    def test_ida_y_vuelta_sin_perdidas(self):
        doc, problems = dsl.import_script(V2)
        self.assertEqual(problems, [])
        self.assertEqual((doc["modul"], doc["curs"]), ("MP05", "2026-27"))
        errors, _, code, _ = dsl.build_doc(doc)
        self.assertEqual(errors, [])
        self.assertEqual(dsl.check_code(code)[0], [])
        doc2, problems2 = dsl.import_script(code)
        self.assertEqual((problems2, doc2), ([], doc))
        self.assertEqual(dsl.build_doc(doc2)[2], code)          # y construir otra vez da el mismo código

    def test_condiciones_y_ventana_en_el_json(self):
        doc, _ = dsl.import_script(V2)
        by = {s["fn"]: s for s in doc["steps"]}
        self.assertEqual((by["omple"]["w"], by["omple"]["a"]), ("Usuario nuevo", ["Nombre", "jv1", "dreta", "2"]))
        self.assertEqual({k: by["clic_text"][k] for k in ("c", "ct", "w")}, {"c": "noveu", "ct": "Listo", "w": "Terminal"})
        self.assertEqual(by["echo"]["c"] if "echo" in by else [s for s in doc["steps"] if s.get("c") == "surt"][0]["ct"], "error")
        self.assertEqual([s["c"] for s in doc["steps"] if s.get("c") == "falla"], ["falla"])

    def test_pasos_de_la_version_1_dan_el_mismo_codigo(self):
        doc = {"practica": "T", "titol": "t", "steps": [
            {"fn": "omple", "a": ["Nombre", "x"]}, {"fn": "marca", "a": ["Casilla"]}, {"fn": "vm", "a": ["w", "Windows"]},
            {"fn": "obre", "a": ["cmd"]}, {"fn": "captura_vm", "a": ["a", "b"]}, {"fn": "clic_icona", "a": ["Papelera", ""]},
            {"fn": "roda", "a": ["avall", ""]}, {"fn": "espera_text", "a": ["Hola", "20"]}]}
        errors, _, code, _ = dsl.build_doc(doc)
        self.assertEqual(errors, [])
        body = code.split("\n\n", 1)[1].splitlines()
        self.assertEqual(body, ['omple "Nombre" "x"', 'marca "Casilla"', 'vm w "Windows"', 'obre "cmd"', 'captura_vm "a" "b"',
                                'clic_icona "Papelera"', 'roda "avall"', 'espera_text "Hola" 20', "final"])

    def test_los_pasos_de_la_version_1_se_importan_con_los_mismos_argumentos(self):
        doc, _ = dsl.import_script('PRACTICA="T"\nTITOL="t"\ntitol "1" "A"\nvm w "Win"\nobre "cmd"\nomple "E" "t"\nmarca "C"\n'
                                   'captura_vm "x" "y"\nexecuta "ls"\nclic_icona "X"\nvm k "K" kali\nomple "E" "t" "" 2\nfinal')
        self.assertEqual([len(s["a"]) for s in doc["steps"]], [2, 2, 1, 2, 1, 2, 2, 2, 3, 4])
        self.assertEqual(doc["steps"][5]["a"], ["x", "y"])         # lo que lee el motor de siempre (a[-1] = el texto de la captura)

    def test_numeros_opcionales_se_escriben_sin_comillas(self):
        doc = {"practica": "T", "titol": "t", "steps": [
            {"fn": "marca", "a": ["Automático", "2"]}, {"fn": "omple", "a": ["E", "t", "", "3"]}, {"fn": "clic", "a": ["50%", "40", ""]}]}
        errors, _, code, _ = dsl.build_doc(doc)
        self.assertEqual(errors, [])
        self.assertEqual(code.splitlines()[-4:], ['marca "Automático" 2', 'omple "E" "t" "" 3', "clic 50 40", "final"])

    def test_linia_conserva_los_espacios_del_principio(self):
        doc = {"practica": "T", "titol": "t", "steps": [
            {"fn": "fitxer", "a": ["/tmp/a.yaml", ""]}, {"fn": "linia", "a": ["network:"]}, {"fn": "linia", "a": ["    version: 2  "]},
            {"fn": "linia", "a": [""]}, {"fn": "fi_fitxer", "a": []}]}
        errors, _, code, _ = dsl.build_doc(doc)
        self.assertEqual(errors, [])
        self.assertIn('linia "    version: 2  "\nlinia ""\nfi_fitxer', code)
        self.assertEqual(dsl.import_script(code)[0]["steps"][2]["a"], ["    version: 2  "])

    def test_cabecera_nueva_se_escapa_y_vuelve(self):
        doc = {"practica": "T", "titol": 't "q" $x', "modul": "MP05 \\ `x`", "ra": "", "steps": []}
        _, _, code, _ = dsl.build_doc(doc)
        self.assertEqual(dsl.check_code(code)[0], [])
        back, _ = dsl.import_script(code)
        self.assertEqual((back["titol"], back["modul"], back["ra"]), (doc["titol"], doc["modul"], ""))
        self.assertNotIn("RA=", code)

    def test_la_cabecera_se_valida_en_el_texto(self):
        errors, _ = dsl.check_code('PRACTICA="T"\nTITOL="t"\nFOO="x"\nMODUL="a"\nMODUL="b"\nCURS="a "b""\nfinal\n')
        text = "\n".join(errors)
        for what in ("capçalera desconeguda FOO", "MODUL repetida", "cal escapar"):
            self.assertIn(what, text)
        self.assertIn("Falta la capçalera PRACTICA", dsl.check_code('TITOL="t"\nfinal\n')[0][0])
        self.assertIn("Falta la capçalera TITOL", dsl.check_code('PRACTICA="T"\nfinal\n')[0][0])

    def test_errores_que_dicen_como_arreglarlos(self):
        casos = [
            ('executa', "executa porta"),
            ('executa "ls" "x"', "ha de ser un número"),
            ('executa "ls" 3 4', "executa porta"),
            ('executa ""', "no pot ser buit"),
            ('clic 150 10', "0 a 100"),
            ('vm a "A" "solaris"', "ha de ser un d'aquests: windows"),
            ('vm "a b"', "paraula curta"),
            ('tecla "ctrl+plus"', "la tecla 'plus' no existeix"),
            ('tecla "Intro"', "no existeix"),
            ('roda "lateral"', "ha de ser un d'aquests: avall, amunt"),
            ('omple "E" "t" "arriba"', "ha de ser un d'aquests: dreta, sota, dins"),
            ('omple "E" "t" "" "dos"', "número enter"),
            ('clic_prop "T" "centre"', "ha de ser un d'aquests: sobre"),
            ('captura_vm "a" "b" "mitja"', "ha de ser un d'aquests: finestra"),
            ('terminal "root"', "ha de ser un d'aquests: admin"),
            ('si_veu executa "x"', "la condició no té darrere cap pas"),
            ('si_veu "" executa "x"', "no pot ser buit"),
            ('si_surt "x" si_veu "y" executa "z"', "només se'n pot posar una"),
            ('dins "V" si_veu "x" executa "y"', "va abans de «dins»"),
            ('dins "V" executa "ls"', "«dins» només serveix"),
            ('si_falla titol "1" "t"', "no admet condicions"),
            ('linia "x"', "només va entre «fitxer»"),
            ('fitxer "/tmp/a"\nexecuta "ls"\nfi_fitxer', "dins del bloc «fitxer»"),
            ('fitxer "/tmp/a"\nlinia "x"', "sense tancar"),
            ('fitxer "tmp/a"\nfi_fitxer', "la ruta ha de ser absoluta"),
            ('llegeix X "color"', "ha de ser un d'aquests: ip, mac"),
            ('llegeix X "re:(a"', "no es pot compilar"),
            ('llegeix X "re:abc"', "exactament un grup"),
            ('llegeix x "ip"', "majúscules"),
            ('llegeix ALUMNE "ip"', "reservat"),
            ('executa "echo $FOO"', "no s'ha omplert abans amb pregunta, llegeix o ip_de"),
            ('executa "echo $(whoami)"', "un $ que no és una variable"),
            ('executa "ls"; rm -rf /', "fora de cometes"),
            ('espera "tres"', "ha de ser un número"),
            ('pc_obre "R1" "CLI"', "necessita un «pc»"),
            ('pc "A"\nvm k "K"\npc_ip "PC" "1" "2"', "necessita un «pc»"),
            ('ejecuta "ls"', "Volies dir «executa»?"),
            ('clic_texto "x"', "Volies dir «clic_text»?"),
            ('xyzzy "x"', "Passos permesos:"),
            ('final\nexecuta "x"', "només pot ser l'última"),
            ('sessio "u"', "sessio porta 2 arguments"),
            ('pc_ip "a" "b"', "pc_ip porta 3 a 4 arguments"),
        ]
        for body, want in casos:
            errors, _ = check(body)
            self.assertTrue(any(want in e for e in errors), f"{body!r} → {errors}")
            self.assertTrue(all(e.startswith("Línia") or "última" in e for e in errors), errors)

    def test_errores_que_dependen_de_lo_de_antes(self):
        for body, pre, want in [('si_surt "x" executa "y"', "", "si_surt necessita una ordre"),
                                ('ha_de_sortir "x"', "", "ha_de_sortir va després d'una ordre"),
                                ('llegeix X "ip"', 'titol "1" "t"\nvm a "A"', "llegeix va després d'una ordre"),
                                ('si_falla executa "x"', "", "no pot ser al primer pas")]:
            self.assertTrue(any(want in e for e in check(body, pre)[0]), (body, check(body, pre)))
        self.assertEqual(check('ha_de_sortir "x"', 'espera 1')[0], [])          # una acción de pantalla también vale
        self.assertEqual(check('llegeix X "mac"\nexecuta "echo $X"')[0], [])

    def test_las_variables_automaticas_existen_siempre(self):
        self.assertEqual(check('executa "echo $NOM $USUARI_VM $HOST_VM $ALUMNE"')[0], [])
        self.assertTrue(check('executa "echo \\$FOO $IP_X"')[0])
        self.assertEqual(check('llegeix IP_X "ip"\nexecuta "ping ${IP_X}"\nsi_veu "$IP_X" tecla "Return"')[0], [])

    def test_las_teclas_son_las_de_la_maquina(self):
        self.assertEqual(set(dsl.KEYS), set(vm.KEYS))
        for k in ("Return", "ctrl+c", "alt+F4", "super", "ctrl+alt+t", "space", "F5"):
            self.assertEqual(check(f'tecla "{k}"')[0], [], k)

    def test_el_aviso_viejo_de_la_primera_comanda_ya_no_sale(self):
        warnings = check('executa "ls"', pre="")[1]
        self.assertFalse(any("acció manual" in w for w in warnings), warnings)

    def test_avisos_nuevos(self):
        casos = [
            ('manual "Engega la màquina virtual i inicia sessió"', "Ja no cal: l'aplicació ho fa sola"),
            ('manual "Inicia sesión en Kali"', "iniciar sessió"),
            ('manual "Abre una terminal"', "obrir una terminal"),
            ('manual "Escribe la contraseña de root"', "escriure la contrasenya"),
            ('manual "Acepta el control de cuentas de usuario (UAC)"', "administrador"),
            ('pregunta IP_K "Quina és la IP de Kali?"', "Ja no cal: l'aplicació ho fa sola"),
            ('pregunta NOMEQ "Quin és el nom de l\'equip?"', "llegeix o ip_de"),
            ('executa "sudo apt update"\nescriu "Clau123"', "la contrasenya de sudo l'escriu l'alumne"),
            ('captura_vm "" "Explicació"', "primer argument"),
            ('captura_vm "igual" "igual"', "primer argument"),
            ('executa "sudo vi /etc/x"\ntecleja "i"\ntecla "Return"\ntecleja "a"\ntecleja "b"', "fitxer … linia … fi_fitxer"),
            ('ressalta "algo"\nespera 1', "ressalta sense cap captura_vm"),
        ]
        for body, want in casos:
            warnings = check(body)[1]
            self.assertTrue(any(want in w for w in warnings), f"{body!r} → {warnings}")
        self.assertTrue(any("cap «context»" in w for w in check('executa "ls"', ctx=False)[1]))
        self.assertTrue(any("neteja" in w for w in check('executa "sudo userdel -r jv1"', pre="")[1]))

    def test_lo_que_no_es_aviso(self):
        for body in ('manual "Fes clic al botó Desa"', 'pregunta DADA "Quin resultat dóna el servidor?"', 'executa "sudo apt update"\nescriu "s"',
                     'neteja "sudo userdel -r jv1"', 'captura_vm "Se ve el resultado" "Resultado"'):
            self.assertEqual(check(body, pre="")[1], [], body)
        self.assertEqual(check('executa "sudo userdel -r jv1"')[1], [])        # tras otra orden ya no es «al principio»
        self.assertEqual(check('executa "sudo apt update"\nexecuta "ls"\nescriu "Clau123"')[1], [])

    def test_obre_con_un_texto_que_ya_puede_estar_en_pantalla_avisa(self):
        """Visto en Kali: `obre "thunar" "Thunar|Home|…"` no abrió nada porque «Home» ya estaba en el escritorio."""
        for body in ('obre "thunar" "Thunar|Home|Carpeta personal"', 'obre "nautilus" "Archivos"',
                     'obre "gnome-control-center network" "Red"', 'obre "explorer" "Inicio"', 'obre_admin "x.msc" "Escritorio"'):
            warnings = check(body)[1]
            self.assertTrue(any("ja pot ser a la pantalla" in w for w in warnings), f"{body!r} → {warnings}")
            self.assertEqual(check(body)[0], [], body)                  # es un aviso, no un error
        for body in ('obre "thunar" "Thunar"', 'obre "mousepad" "Mousepad"', 'obre "gnome-control-center network" "Cableado|VPN"',
                     'obre "ncpa.cpl" "Conexiones de red"', 'obre "lusrmgr.msc" "Usuarios y grupos locales"', 'obre "nautilus"'):
            self.assertEqual(check(body)[1], [], body)

    def test_sudo_passwd_y_adduser_con_escriu_no_avisan(self):
        """La contraseña NUEVA que pide passwd/adduser la escribe el guion; la de sudo, el alumno (contrato 15.3)."""
        cuerpo = 'executa "sudo passwd alumne1"\nescriu "Practica2027!"\nescriu "Practica2027!"'
        self.assertEqual(check(cuerpo)[1], [])
        self.assertEqual(check('executa "sudo adduser maria"\nescriu "Practica2027!"\nescriu "Practica2027!"\nescriu ""\nescriu ""')[1], [])
        # un tercer escriu seguido ya sería la contraseña de sudo (o sobra): ahí sí se avisa
        avisos = check(cuerpo + '\nescriu "Clau123"')[1]
        self.assertTrue(any("la contrasenya de sudo l'escriu l'alumne" in w for w in avisos), avisos)
        # otras órdenes con sudo siguen avisando
        self.assertTrue(any("sudo" in w for w in check('executa "sudo apt update"\nescriu "Clau123"')[1]))
        self.assertTrue(any("sudo" in w for w in check('executa "sudo passwdx alumne1"\nescriu "Clau123"')[1]))

    def test_ressalta_despues_de_su_captura_avisa(self):
        """`ressalta` vale para la captura SIGUIENTE: puesto detrás de la captura, o al acabar el apartado, no hace nada."""
        casos = [
            'executa "ls"\ncaptura_vm "Se ve la lista" "Lista"\nressalta "lista"\ntitol "2" "Otro"\nexecuta "ls"\ncaptura_vm "Se ve otra lista" "Otra"',
            'titol "1" "A"\nressalta "lista"\ntitol "2" "B"\nexecuta "ls"\ncaptura_vm "Se ve la lista" "Lista"',
        ]
        for body in casos:
            avisos = check(body)[1]
            self.assertTrue(any("ressalta sense cap captura_vm" in w for w in avisos), f"{body!r} → {avisos}")
        bien = 'titol "1" "A"\nexecuta "ls"\nressalta "lista"\nressalta "otro"\ncaptura_vm "Se ve la lista" "Lista"\ntitol "2" "B"\nexecuta "ls"\ncaptura_vm "Se ve otra" "Otra"'
        self.assertEqual(check(bien)[1], [])

    def test_la_firma_no_pone_corchetes_a_un_argumento_que_no_se_puede_quitar(self):
        """captura_vm "text" no vale (hacen falta 2 argumentos): la firma no puede enseñar el primero como opcional."""
        self.assertEqual(dsl.usage("captura_vm"), 'captura_vm "què es veu" "text" ["retall"]')
        self.assertIn('captura_vm "què es veu" "text" ["retall"]', dsl.table())
        errores, _ = check('captura_vm "text"')
        self.assertTrue(errores and 'captura_vm "què es veu" "text"' in errores[0] and '["què es veu"]' not in errores[0], errores)

    def test_el_editor_recibe_los_errores_en_su_paso(self):
        doc = {"practica": "T", "titol": "t", "steps": [
            {"fn": "executa", "a": ["ls"]}, {"fn": "tecla", "a": ["Intro"]}, {"fn": "executa", "a": ["echo $IP_X"]},
            {"fn": "llegeix", "a": ["IP_X", "ip"]}, {"fn": "ha_de_sortir", "a": ["", ""]}]}
        errors, _, _, _ = dsl.build_doc(doc)
        by = {e["step"]: e["msg"] for e in errors}
        self.assertIn("no existeix", by[1])
        self.assertIn("se usa antes de definirla", by[2])
        self.assertIn("Falta rellenar los textos (A|B)", by[4])
        self.assertEqual(sorted(by), [1, 2, 4])

    def test_el_editor_avisa_en_su_paso(self):
        doc = {"practica": "T", "titol": "t", "steps": [
            {"fn": "titol", "a": ["1", "A"]}, {"fn": "manual", "a": ["Engega la máquina"]}, {"fn": "captura_vm", "a": ["", "x"]}]}
        warnings = dsl.build_doc(doc)[1]
        self.assertEqual(sorted((w["step"], w["msg"][:12]) for w in warnings),
                         [(-1, "El guió no t"), (1, "Ja no cal: l"), (2, "captura_vm: ")])

    def test_condiciones_del_editor(self):
        doc = {"practica": "T", "titol": "t", "steps": [
            {"fn": "executa", "a": ["ls"]}, {"fn": "tecla", "a": ["Return"], "c": "noveu"}, {"fn": "tecla", "a": ["Return"], "c": "raro"},
            {"fn": "clic_text", "a": ["x", ""], "c": "surt", "ct": "ok", "w": "Ventana $HOST_VM"}]}
        errors, _, code, _ = dsl.build_doc(doc)
        self.assertEqual({e["step"] for e in errors}, {1, 2})
        self.assertIn("«si NO se ve»", errors[0]["msg"])
        self.assertIn('si_surt "ok" dins "Ventana $HOST_VM" clic_text "x"', code)

    def test_importar_dice_por_que_no_entiende_una_linea(self):
        doc, problems = dsl.import_script('PRACTICA="T"\nTITOL="t"\nexecuta "ls" 3 4\nxyzzy "a"\nexecuta "a"; b\nsi_veu executa "x"\nexecuta "ok"\nfinal')
        self.assertEqual([s["a"][0] for s in doc["steps"]], ["ok"])
        self.assertEqual(len(problems), 4)
        self.assertIn("massa arguments: executa", problems[0])
        self.assertIn("Passos permesos", problems[1])
        self.assertIn("fora de cometes", problems[2])
        self.assertIn("Línea 6", problems[3])

    def test_los_guiones_antiguos_con_marca_y_cabecera_de_bash_se_leen(self):
        old = '#!/usr/bin/env bash\nDIR="x"\nPRACTICA="OLD"\nTITOL="t"\n' + dsl.MARK + '\nexecuta "ls"\nfinal\n'
        self.assertEqual(dsl.check_code(old)[0], [])
        self.assertEqual(dsl.import_script(old)[0]["steps"][0]["a"][0], "ls")

    def test_el_codigo_pegado_con_vallas_de_markdown_se_lee(self):
        text = '```bash\n' + HEAD + 'executa "ls"\nfinal\n```\n'
        self.assertEqual(dsl.check_code(text)[0], [])
        self.assertEqual(len(dsl.import_script(text)[0]["steps"]), 1)

    # ------------------------------------------------------------ el $ escapado (\$) llega tal cual a la máquina

    ESCAPE = ('executa "echo Hola \\$NOM i $NOM; useradd \\${USUARI}"\n'
              'fitxer "/tmp/salut.sh"\nlinia "read -p \'Nom: \' NOM"\nlinia "echo Hola \\$NOM \\\\\\$HOME"\nfi_fitxer\n'
              'executa "mkdir C:\\dades\\\\$COGNOM"')

    def test_el_dolar_escapado_no_se_cambia_por_el_dato_del_alumno(self):
        from tests_steps_term import Consola, ready
        cons = Consola(prompt="alumne@srv01:~$")
        with ready(self.ESCAPE, cons) as (run, go):
            run.vars.update({"ALUMNE": "Maria", "COGNOM": "Prova", "USUARI": "maria"})
            self.assertEqual(go(), [])
        self.assertIn("echo Hola $NOM i Maria; useradd ${USUARI}", cons.ran)
        self.assertIn("mkdir C:\\dades\\Prova", cons.ran)                 # \\$VAR: la barra se queda y la variable se cambia
        self.assertEqual(cons.files.get("/tmp/salut.sh"), "read -p 'Nom: ' NOM\necho Hola $NOM \\$HOME\n")

    def test_el_dolar_escapado_sobrevive_al_editor(self):
        doc, problems = dsl.import_script(HEAD + self.ESCAPE + "\nfinal\n")
        self.assertEqual(problems, [])
        errors, _, code, _ = dsl.build_doc(doc)
        self.assertEqual(errors, [])
        self.assertIn('executa "echo Hola \\$NOM i $NOM; useradd \\${USUARI}"', code)
        self.assertIn('linia "echo Hola \\$NOM \\\\\\$HOME"', code)
        self.assertIn('executa "mkdir C:\\\\dades\\\\$COGNOM"', code)
        self.assertEqual(dsl.import_script(code)[0]["steps"], doc["steps"])
        # en el editor, \$ escribe un $ que no es variable: no cuenta como «usada antes de definirla»
        steps = [{"fn": "executa", "a": ["echo \\$IP_X"]}, {"fn": "llegeix", "a": ["IP_X", "ip"]}]
        errors, _, code, _ = dsl.build_doc({"practica": "T", "titol": "t", "steps": steps})
        self.assertEqual(errors, [])
        self.assertIn('executa "echo \\$IP_X"', code)

    def test_un_dato_del_alumno_escapado_no_se_pregunta(self):
        import types
        import engine
        steps = [{"fn": "executa", "a": ["echo \\$USUARI \\${COGNOM}"]}, {"fn": "executa", "a": ["mkdir C:\\\\$INICIALS"]}]
        self.assertEqual(engine.Run.wanted_vars(types.SimpleNamespace(steps=steps)), ["ALUMNE", "INICIALS"])

    def test_el_codigo_cortado_avisa_al_importar(self):
        full = (SKILL_EXEMPLES / "iso-linux-usuaris.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(dsl.import_script("\n".join(full))[1], [])
        for cut in (full[:49], full[:-3], full[:-1] + [full[-1][:3]]):
            problems = dsl.import_script("\n".join(cut))[1]
            self.assertTrue(any("cortado" in p and "final" in p for p in problems), problems)
            for p in problems:      # el aviso no nombra ninguna marca: el código puede venir del Asistente o de quien sea
                for marca in ("Claude", "Anthropic", "Cowork", "Gemini", "NVIDIA"):
                    self.assertNotIn(marca, p)
        self.assertEqual(dsl.import_script("```\n" + HEAD + 'executa "ls"\nfinal\n# fi\n```\n')[1], [])

    def test_connecta_pont_pide_el_numero_de_adaptador(self):
        self.assertTrue(any("connecta_pont" in e and "número" in e for e in check('vm u "Ubuntu"\nconnecta_pont "enp0s3"')[0]))
        self.assertEqual(check('vm u "Ubuntu"\nconnecta_pont 2')[0], [])
        self.assertEqual(check('vm u "Ubuntu"\nconnecta_pont')[0], [])
        # un guion guardado antes con el nombre de la tarjeta: fallo claro, sin el error de Python
        from testkit import FakeVM, box, fake_screen, loop
        # (el fallo «vbox» pasa por el desatasco, que mira la máquina en VirtualBox: la de mentira, sin máquinas; el
        # cerrojo de las pruebas ya no se lo traga nadie)
        import tempfile
        from testkit_vbox import VirtualBoxFalsa
        VirtualBoxFalsa(tempfile.mkdtemp()).instalar(self)
        desk = [box("Papelera", 10, 10)]
        with fake_screen({"a": desk}), loop('vm u "Ubuntu"\nconnecta_pont "enp0s3"',
                                            {"Ubuntu": FakeVM({"a": desk}, {}, name="Ubuntu", ostype="Ubuntu_64", os="linux")},
                                            answers=["Maria Prova", "Maria", "mp", "mp", "skip", "skip"]) as run:
            run._main()
        msgs = " ".join(f["msg"] for f in run.failed)
        self.assertIn("del 1 al 8", msgs)
        self.assertNotIn("convert", msgs)

    def test_ruta_de_windows_con_una_barra_delante_de_variable_avisa(self):
        for body in ('executa "mkdir C:\\dades\\$COGNOM"', 'executa "icacls C:\\Users\\${USUARI_VM}\\Desktop"'):
            warnings = check(body)[1]
            self.assertTrue(any("\\\\$" in w for w in warnings), f"{body!r} → {warnings}")
        for body in ('executa "mkdir C:\\dades\\\\$COGNOM"', 'executa "echo Hola \\$NOM"', 'executa "echo 5\\$"'):
            self.assertEqual(check(body)[1], [], body)


class Tabla(unittest.TestCase):
    def test_la_tabla_es_coherente(self):
        self.assertEqual(dsl.FUNCS, tuple(dsl.SPEC))
        self.assertEqual(set(dsl.ARITY), set(dsl.SPEC) - {"final"})
        grupos = {"document", "maquines", "ordres", "finestres", "comprovacions", "pc", "altres"}
        for fn, s in dsl.SPEC.items():
            self.assertIn(s["grup"], grupos, fn)
            self.assertTrue(s["ajuda"].strip() and isinstance(s["nou"], bool), fn)
            self.assertEqual(dsl.NAMES[fn], tuple(a["etiqueta"] for a in s["args"]), fn)
            self.assertLessEqual(len(s["args"]), 4, fn)
            seen_optional = False
            for k, a in enumerate(s["args"]):
                self.assertTrue(a["nom"] and a["tipus"] in ("text", "num", "id", "var", "tria"), (fn, a))
                self.assertEqual(bool(a["opcions"]), a["tipus"] == "tria", (fn, a))
                self.assertEqual((fn, k) in dsl.OPTIONAL, a["opcional"], (fn, k))
                if fn != "linia":
                    seen_optional = seen_optional or a["opcional"]
        json.dumps(dsl.SPEC)            # el editor la pide por la red: tiene que poder ir en JSON

    def test_los_pasos_de_la_version_1_siguen_con_sus_argumentos(self):
        v1 = {"titol": 2, "text": 1, "pregunta": 2, "ip_de": 3, "xarxa_nat": 2, "connecta_xarxa": 1, "pc": 1, "manual": 1, "executa": 2,
              "escriu": 1, "tecla": 1, "tecleja": 1, "clic": 3, "doble_clic": 3, "clic_dret": 3, "mou": 2, "espera": 1, "clic_text": 2,
              "doble_clic_text": 2, "clic_dret_text": 2, "espera_text": 2, "clic_icona": 2, "doble_clic_icona": 2, "clic_dret_icona": 2,
              "roda": 2, "captura": 2}
        for fn, n in v1.items():
            self.assertEqual(dsl.ARITY[fn], n, fn)
        self.assertEqual((dsl.ARITY["vm"], dsl.ARITY["obre"], dsl.ARITY["omple"], dsl.ARITY["captura_vm"]), (3, 2, 4, 3))
        self.assertEqual({fn: dsl.PAD[fn] for fn in v1}, v1)       # lo que guarda `a` en la versión 1 no cambia
        self.assertEqual([dsl.PAD[fn] for fn in ("vm", "obre", "omple", "marca", "desmarca", "captura_vm", "fitxer")], [2, 1, 2, 1, 1, 2, 2])
        self.assertEqual({fn for fn, s in dsl.SPEC.items() if s["nou"]} & set(v1), set())
        self.assertIn(("executa", 1), dsl.OPTIONAL)
        self.assertNotIn(("executa", 0), dsl.OPTIONAL)

    def test_server_ofrece_los_mismos_nombres(self):
        for name in ("FUNCS", "STUDENT_VARS", "COND_RE", "MOUSE", "TEXTCLICK", "RESERVED", "ARITY", "OPTIONAL", "NAMES", "scan_line",
                     "check_body", "clean", "quote", "build_doc", "import_script", "MARK"):
            self.assertIs(getattr(server, name), getattr(dsl, name), name)

    def test_dsl_solo_usa_la_biblioteca_estandar(self):
        tree = ast.parse((HERE / "dsl.py").read_text(encoding="utf-8"))
        mods = {n.names[0].name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import)}
        mods |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertEqual(mods - set(sys.stdlib_module_names), set())

    def test_la_ayuda_dice_como_se_comparan_los_textos(self):
        for fn in ("ha_de_sortir", "executa_error", "repeteix_fins"):
            self.assertIn("expresión regular", dsl.SPEC[fn]["ajuda"], fn)
        self.assertIn("sessio_alumne", dsl.SPEC["sessio"]["ajuda"])
        self.assertIn("variable", dsl.SPEC["fitxer"]["ajuda"])

    def test_la_copia_de_la_skill_es_identica(self):
        copy = HERE / "skill" / "codi-practica-asix" / "scripts" / "valida.py"
        if not copy.exists():
            self.skipTest("la skill todavía no lleva su copia")
        self.assertEqual(copy.read_bytes(), (HERE / "dsl.py").read_bytes())


class LineaDeOrdenes(unittest.TestCase):
    def run_dsl(self, *args):
        return subprocess.run([sys.executable, str(HERE / "dsl.py"), *args], capture_output=True, text=True, encoding="utf-8", timeout=30)

    def test_guion_correcto_acaba_con_0_y_con_avisos(self):
        path = Path(testkit.tempfile.mkdtemp()) / "ok.txt"
        path.write_text(HEAD + 'manual "Engega la màquina"\nexecuta "ls"\nfinal\n', encoding="utf-8")
        r = self.run_dsl(str(path))
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("AVÍS   Línia 4: Ja no cal", r.stdout)
        self.assertTrue(r.stdout.rstrip().endswith("0 errors, 2 avisos"), r.stdout)

    def test_guion_con_errores_acaba_con_1_y_su_linea(self):
        path = Path(testkit.tempfile.mkdtemp()) / "mal.txt"
        path.write_text(HEAD + 'executa "ls"\ntecla "Intro"\nfinal\n', encoding="utf-8")
        r = self.run_dsl(str(path))
        self.assertEqual(r.returncode, 1)
        self.assertIn("ERROR  Línia 5: la tecla 'intro' no existeix", r.stdout)

    def test_sin_archivo_o_sin_argumentos(self):
        self.assertEqual(self.run_dsl("/no/existe.txt").returncode, 2)
        self.assertEqual(self.run_dsl().returncode, 2)

    def test_passos_imprime_la_tabla(self):
        r = self.run_dsl("--passos")
        self.assertEqual(r.returncode, 0)
        for fn in dsl.FUNCS:
            self.assertIn(f"`{dsl.usage(fn)}`", r.stdout)
        self.assertIn('`executa "ordre" [segons]`', r.stdout)
