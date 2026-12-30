"""Pruebas de pc_sistema (preguntas cerradas sobre el ordenador del alumno: equipo, memoria, discos, red, internet,
ping, puertos, procesos, servicios y programas).

Nada de aquí toca el ordenador de verdad: los archivos del sistema salen de un /proc de mentira dentro de la carpeta
temporal de las pruebas (pc_sistema.LECTOR) y los programas (ip, ss, ping…) del lanzador de mentira de testkit_pc.
"""
import testkit  # noqa: F401
import testkit_pc
import os
import unittest
from unittest import mock

import pc_base as B
import pc_sistema as S


def _stat(pid, nombre, utime, stime, rss_paginas=100):
    campos = ["1", str(pid), str(pid), "0", "-1", "4194560", "100", "0", "0", "0", str(utime), str(stime), "0", "0",
              "20", "0", "1", "0", "12345", "1000000", str(rss_paginas)]
    return f"{pid} ({nombre}) S " + " ".join(campos) + " 0 0 0\n"


MEMINFO = ("MemTotal:       16303544 kB\nMemFree:         1234567 kB\nMemAvailable:    8151772 kB\n"
           "SwapTotal:       2097148 kB\nSwapFree:        2097148 kB\n")

IP_ADDR = """[{"ifindex":1,"ifname":"lo","link_type":"loopback","address":"00:00:00:00:00:00","operstate":"UNKNOWN",
"addr_info":[{"family":"inet","local":"127.0.0.1","prefixlen":8,"scope":"host"}]},
{"ifindex":2,"ifname":"enp3s0","link_type":"ether","address":"aa:bb:cc:11:22:33","operstate":"UP",
"addr_info":[{"family":"inet","local":"192.168.1.40","prefixlen":24,"scope":"global"},
{"family":"inet6","local":"fe80::1","prefixlen":64,"scope":"link"}]},
{"ifindex":3,"ifname":"wlp2s0","link_type":"ether","address":"aa:bb:cc:44:55:66","operstate":"DOWN","addr_info":[]},
{"ifindex":4,"ifname":"vboxnet0","link_type":"ether","address":"0a:00:27:00:00:00","operstate":"UP",
"addr_info":[{"family":"inet","local":"192.168.56.1","prefixlen":24,"scope":"global"}]}]"""
IP_ROUTE = ('[{"dst":"default","gateway":"192.168.1.1","dev":"enp3s0","protocol":"dhcp"},'
            '{"dst":"192.168.1.0/24","dev":"enp3s0","prefsrc":"192.168.1.40"}]')
RESOLVECTL = "Global:\nLink 2 (enp3s0): 192.168.1.1 9.9.9.9#dns.quad9.net\nLink 4 (vboxnet0):\n"
PING_BIEN = ("PING 9.9.9.9 (9.9.9.9) 56(84) bytes of data.\n64 bytes from 9.9.9.9: icmp_seq=1 ttl=58 time=12.3 ms\n\n"
             "--- 9.9.9.9 ping statistics ---\n4 packets transmitted, 4 received, 0% packet loss, time 3004ms\n"
             "rtt min/avg/max/mdev = 11.1/12.5/14.0/1.1 ms\n")
PING_NADA = "--- 10.9.9.9 ping statistics ---\n4 packets transmitted, 0 received, 100% packet loss, time 3060ms\n"
SS = ("tcp   LISTEN 0 4096 127.0.0.53%lo:53 0.0.0.0:*\n"
      "tcp   LISTEN 0 128  0.0.0.0:22 0.0.0.0:*\n"
      "tcp   LISTEN 0 128  [::]:22 [::]:*\n"
      "tcp   LISTEN 0 511  127.0.0.1:8080 0.0.0.0:*\n"
      "udp   UNCONN 0 0    0.0.0.0:5353 0.0.0.0:*\n"
      "udp   UNCONN 0 0    *:* *:*\n")


class Base(testkit_pc.CasoPC):
    """Con un /proc de mentira montado en la carpeta de la prueba."""

    def setUp(self):
        super().setUp()
        self.raiz = os.path.join(self.base, "raiz")
        e = lambda rel, txt: self.casa.escribir(rel, txt, base=self.raiz)  # noqa: E731
        usb = os.path.join(self.casa.medios, "alumno", "USB")
        e("proc/meminfo", MEMINFO)
        e("proc/cpuinfo", "processor\t: 0\nmodel name\t: CPU de Ejemplo 3000\nprocessor\t: 1\nmodel name\t: CPU de Ejemplo 3000\n")
        e("proc/uptime", "93784.12 180000.00\n")
        e("proc/sys/kernel/osrelease", "6.8.0-ejemplo\n")
        e("etc/os-release", 'NAME="Linux"\nPRETTY_NAME="Linux de Ejemplo 24.04"\n')
        e("etc/resolv.conf", "nameserver 127.0.0.53\n")
        e("proc/self/mounts", "/dev/sda2 / ext4 rw 0 0\n/dev/sda1 /boot/efi vfat rw 0 0\n"
                              "/dev/loop3 /snap/firefox/123 squashfs ro 0 0\ntmpfs /run tmpfs rw 0 0\n"
                              f"/dev/sdb1 {usb} vfat rw 0 0\n/dev/sda2 /var/lib/docker ext4 rw 0 0\n"
                              "proc /proc proc rw 0 0\n")
        e("proc/net/route", "Iface\tDestination\tGateway \tFlags\nenp3s0\t00000000\t0101A8C0\t0003\n")
        for pid, nombre, ut, st, rss in ((101, "navegador", 500, 100, 60000), (102, "editor", 10, 5, 9000),
                                         (103, "servidor", 900, 300, 30000)):
            e(f"proc/{pid}/stat", _stat(pid, nombre, ut, st, rss))
            e(f"proc/{pid}/status", f"Name:\t{nombre}\nUid:\t{os.getuid()}\t0\t0\t0\nVmRSS:\t{rss * 4} kB\n")
            e(f"proc/{pid}/cmdline", f"{nombre}\x00--clave=secreta-{pid}\x00")
            e(f"proc/{pid}/environ", "CLAVE=secreta\x00")
        e("sys/class/net/enp3s0/operstate", "up\n")
        e("sys/class/net/enp3s0/address", "aa:bb:cc:11:22:33\n")
        e("sys/class/net/wlp2s0/operstate", "down\n")
        e("sys/class/net/wlp2s0/wireless/x", "")
        e("sys/class/net/lo/operstate", "unknown\n")
        self.lector = S._Lector(raiz=self.raiz, espacios={"/": (500 * 1024 ** 3, 120 * 1024 ** 3),
                                                           usb: (32 * 1024 ** 3, 30 * 1024 ** 3),
                                                           "/boot/efi": (512 * 1024 ** 2, 500 * 1024 ** 2)})
        for p in (mock.patch.object(S, "LECTOR", self.lector), mock.patch.object(S, "ESPERA_CPU", 0.02)):
            p.start()
            self.addCleanup(p.stop)

    def hacer(self, op, args=None, ctx=None):
        r = S.hacer(op, args or {}, ctx or self.ctx)
        self.assertEqual(set(r), set(B.CLAVES_RESULTADO))
        self.assertLessEqual(len(r["obs"]), 1200)
        self.assertSinRutasReales(r["texto"] + r["obs"])
        return r

    def programas(self, *nombres):
        self.sistema.programas.update(nombres)


class Lector(Base):
    def test_la_raiz_de_verdad_salta_el_cerrojo(self):
        with self.salta_cerrojo("sistema"):
            S._Lector().leer("proc/meminfo")

    def test_una_raiz_fuera_de_las_pruebas_salta_el_cerrojo(self):
        with self.salta_cerrojo("fuera de las pruebas"):
            S._Lector(raiz=os.path.dirname(testkit_pc.RAIZ)).leer("proc/meminfo")

    def test_nunca_lee_cmdline_ni_environ_ni_lo_de_fuera_de_la_lista(self):
        for rel in ("proc/101/cmdline", "proc/101/environ", "proc/101/../101/cmdline", "etc/shadow", "proc/self/environ",
                    "/proc/101/cmdline", "proc/101/stat/../cmdline"):
            self.assertIsNone(self.lector.leer(rel), rel)
            self.assertFalse(self.lector.existe(rel), rel)
        self.assertIn("navegador", self.lector.leer("proc/101/stat"))

    def test_solo_lista_proc_y_las_tarjetas(self):
        self.assertIn("101", self.lector.listar("proc"))
        self.assertEqual(self.lector.listar("proc/101"), [])
        self.assertEqual(self.lector.listar("etc"), [])


class Memoria(Base):
    def test_memoria(self):
        r = self.hacer("memoria")
        self.assertEqual(r["estado"], "hecho")
        self.assertTrue(r["comprobado"])
        self.assertIn("15,5 GB", r["texto"])
        self.assertIn("50 %", r["texto"])
        self.assertTrue(r["obs"].startswith("memoria (ok)"))

    def test_sin_meminfo(self):
        os.unlink(os.path.join(self.raiz, "proc/meminfo"))
        self.assertEqual(self.hacer("memoria")["estado"], "no_puedo")

    def test_tres_idiomas(self):
        textos = set()
        for i in B.IDIOMAS:
            ctx, _ = testkit_pc.ctx_falso(i)
            textos.add(self.hacer("memoria", ctx=ctx)["texto"])
        self.assertEqual(len(textos), 3)
        ctx, _ = testkit_pc.ctx_falso("en")
        self.assertIn("15.5 GB", self.hacer("memoria", ctx=ctx)["texto"])


class Equipo(Base):
    def test_equipo(self):
        r = self.hacer("equipo")
        self.assertEqual(r["estado"], "hecho")
        for trozo in ("Linux de Ejemplo 24.04", "6.8.0-ejemplo", "CPU de Ejemplo 3000", "2"):
            self.assertIn(trozo, r["texto"])
        self.assertIn("1 d", r["texto"])     # 26 horas encendido

    def test_el_nombre_del_equipo_no_va_al_modelo(self):
        r = self.hacer("equipo")
        self.assertNotIn("pc-aula", r["obs"])
        self.assertNotIn("alumno", r["obs"])


class Discos(Base):
    def test_discos_sin_snaps_ni_arranque_ni_repetidos(self):
        r = self.hacer("discos")
        self.assertEqual(r["estado"], "hecho")
        self.assertIn("120 GB", r["texto"])
        self.assertIn("USB", r["texto"])
        self.assertNotIn("snap", r["texto"])
        self.assertNotIn("efi", r["texto"])
        self.assertNotIn("docker", r["texto"])        # el mismo disco que «/»: una vez
        self.assertNotIn("alumno", r["texto"] + r["obs"])
        self.assertIn("discos (ok): 2 discos", r["obs"])

    def test_sin_montajes(self):
        self.casa.escribir("proc/self/mounts", "proc /proc proc rw 0 0\n", base=self.raiz)
        self.assertEqual(self.hacer("discos")["estado"], "no_puedo")


class Red(Base):
    def guion_red(self):
        self.programas("ip", "resolvectl")
        self.lanzador.guion.update({("ip", "-j", "addr"): (0, IP_ADDR, ""), ("ip", "-j", "route"): (0, IP_ROUTE, ""),
                                    ("resolvectl", "dns"): (0, RESOLVECTL, "")})

    def test_red_con_ip(self):
        self.guion_red()
        r = self.hacer("red")
        self.assertEqual(r["estado"], "hecho")
        t = r["texto"]
        self.assertIn("192.168.1.40/24", t)
        self.assertIn("192.168.1.1", t)
        self.assertIn("9.9.9.9", t)
        self.assertIn("VirtualBox", t)
        self.assertNotIn("127.0.0.1", t)
        self.assertNotIn("fe80", t)
        # la MAC la ve el alumno, pero no el modelo
        self.assertIn("aa:bb:cc:11:22:33", t)
        self.assertNotIn("aa:bb:cc:11:22:33", r["obs"])
        self.assertIn("192.168.1.40", r["obs"])

    def test_red_sin_ip_lee_sys_y_proc(self):
        r = self.hacer("red")
        self.assertEqual(r["estado"], "hecho")
        self.assertIn("enp3s0", r["texto"])
        self.assertIn("192.168.1.1", r["texto"])          # de /proc/net/route (0101A8C0)
        self.assertIn("wifi", r["texto"].lower())
        self.assertIn("127.0.0.53", r["texto"])           # resolv.conf: lo lleva el sistema
        self.assertEqual(self.lanzador.llamadas, [])

    def test_ip_que_no_se_entiende(self):
        self.programas("ip")
        self.lanzador.guion[("ip", "-j", "addr")] = (0, "esto no es json", "")
        self.assertEqual(self.hacer("red")["estado"], "fallo")


class Ping(Base):
    def test_ping_bien(self):
        self.programas("ping")
        self.lanzador.guion["ping"] = (0, PING_BIEN, "")
        r = self.hacer("ping", {"destino": "9.9.9.9", "veces": 4})
        self.assertEqual(r["estado"], "hecho")
        self.assertIn("4", r["texto"])
        self.assertIn("12,5", r["texto"])
        self.assertEqual(self.lanzador.llamadas[0]["args"], ["ping", "-c", "4", "-W", "2", "-n", "9.9.9.9"])

    def test_ping_sin_respuesta_y_nombre_que_no_existe(self):
        self.programas("ping")
        self.lanzador.guion["ping"] = (1, PING_NADA, "")
        r = self.hacer("ping", {"destino": "10.9.9.9"})
        self.assertEqual(r["estado"], "hecho")
        self.assertIn("0/4", r["obs"])
        self.lanzador.guion["ping"] = (2, "", "ping: noexiste.ejemplo: Name or service not known")
        r = self.hacer("ping", {"destino": "noexiste.ejemplo"})
        self.assertIn("no se resuelve", r["obs"])

    def test_destino_que_no_vale_ni_se_lanza(self):
        self.programas("ping")
        for d in ("-f", "--flood", "8.8.8.8; rm x", "a b", "", "$(id)", "ejemplo.org/../x", "a" * 300, None, 5):
            r = self.hacer("ping", {"destino": d})
            self.assertEqual(r["estado"], "no_puedo", d)
        self.assertEqual(self.lanzador.llamadas, [])

    def test_veces_se_acota(self):
        a, _ = S.validar("ping", {"destino": "https://usuario" "@ejemplo.org:8443/x", "veces": 999})
        self.assertEqual(a, {"destino": "ejemplo.org", "veces": 10})
        self.assertIsNotNone(S.validar("ping", {"destino": "ejemplo.org", "veces": "mucho"})[1])

    def test_motivos_exactos_y_numeros_raros(self):
        """Un destino con trampa no dice «falta destino»; «inf», «nan» o sí/no no son números (y no revientan)."""
        for malo in ("x; ls", "ejemplo.org | cat", "-f ejemplo.org"):
            _, m = S.validar("ping", {"destino": malo})
            self.assertIn("no vale", m, malo)
        self.assertIn("necesita «destino»", S.validar("ping", {})[1])
        for raro in ("inf", float("inf"), "nan", float("nan"), True, "1e999", [3]):
            self.assertIsNotNone(S.validar("ping", {"destino": "ejemplo.org", "veces": raro})[1], raro)
            self.assertIsNotNone(S.validar("procesos", {"n": raro})[1], raro)
        self.assertEqual(S.validar("ping", {"destino": "ejemplo.org", "veces": "3"})[0]["veces"], 3)
        self.assertEqual(S.validar("procesos", {"n": 10 ** 30})[0]["n"], 15)

    def test_sin_ping(self):
        self.assertEqual(self.hacer("ping", {"destino": "9.9.9.9"})["estado"], "no_puedo")

    def test_parar(self):
        self.programas("ping")
        self.lanzador.guion["ping"] = "lento"
        self.parada.tras = 3
        r = self.hacer("ping", {"destino": "9.9.9.9", "veces": 10})
        self.assertEqual(r["estado"], "fallo")


class Internet(Base):
    def preparar(self, ping, dns, ruta=True):
        self.programas("ip", "ping", "getent")
        self.lanzador.guion[("ip", "-j", "route")] = (0, IP_ROUTE if ruta else "[]", "")
        self.lanzador.guion["ping"] = (0, PING_BIEN, "") if ping else (1, PING_NADA, "")
        self.lanzador.guion["getent"] = (0, "93.184.215.14 example.com\n", "") if dns else (2, "", "")

    def test_los_cuatro_casos(self):
        for ping, dns, palabra in ((True, True, "SÍ"), (True, False, "DNS falla"), (False, True, "probablemente"),
                                   (False, False, "NO (ni ping")):
            self.preparar(ping, dns)
            r = self.hacer("internet")
            self.assertEqual(r["estado"], "hecho")
            self.assertIn(palabra, r["obs"], (ping, dns))

    def test_sin_puerta_de_enlace_no_hace_ping(self):
        self.preparar(True, True, ruta=False)
        r = self.hacer("internet")
        self.assertIn("NO, no hay puerta", r["obs"])
        self.assertFalse(any(l["args"][0] == "ping" for l in self.lanzador.llamadas))

    def test_describir_dice_a_quien_pregunta(self):
        d = S.describir("internet", {}, "es")
        self.assertIn(S.PING_INTERNET[0], d)
        self.assertIn(S.NOMBRE_INTERNET, d)


class Puertos(Base):
    def test_puertos(self):
        self.programas("ss")
        self.lanzador.guion[("ss", "-tulnH")] = (0, SS, "")
        r = self.hacer("puertos")
        self.assertEqual(r["estado"], "hecho")
        self.assertIn("22/tcp (ssh)", r["texto"])
        self.assertIn("puertos (ok): 2 abiertos a la red, 2 solo locales", r["obs"])

    def test_ninguno(self):
        self.programas("ss")
        self.lanzador.guion[("ss", "-tulnH")] = (0, "", "")
        self.assertIn("ninguno", self.hacer("puertos")["obs"])


class Procesos(Base):
    def test_por_memoria_sin_cmdline(self):
        r = self.hacer("procesos", {"orden": "ram", "n": 2})
        self.assertEqual(r["estado"], "hecho")
        self.assertLess(r["texto"].find("navegador"), r["texto"].find("servidor"))
        self.assertNotIn("editor", r["texto"])
        self.assertNotIn("secreta", r["texto"] + r["obs"])
        self.assertEqual(len(r["refs"]), 2)
        self.assertTrue(all(k.startswith("p") for k in r["refs"]))
        self.assertIn(B.MARCA, r["obs"])                      # los nombres van como datos

    def test_por_cpu_con_dos_miradas(self):
        llamadas = []
        real = S._procesos_ahora

        def contar():
            llamadas.append(1)
            d = real()
            if len(llamadas) == 2:
                d[102] = {**d[102], "ticks": d[102]["ticks"] + 5000}
            return d
        with mock.patch.object(S, "_procesos_ahora", contar):
            r = self.hacer("procesos", {"orden": "cpu", "n": 1})
        self.assertEqual(len(llamadas), 2)
        self.assertIn("editor", r["texto"])

    def test_nombre_proceso(self):
        self.assertEqual(S.nombre_proceso(101), "navegador")
        self.assertEqual(S.nombre_proceso(999), "")
        self.assertEqual(S.nombre_proceso("../1"), "")

    def test_n_se_acota_y_orden_mala(self):
        self.assertEqual(S.validar("procesos", {"n": 500})[0]["n"], 15)
        self.assertIsNotNone(S.validar("procesos", {"orden": "disco"})[1])

    def test_parar_mientras_mira(self):
        self.parada.tras = 1
        self.assertEqual(self.hacer("procesos", {"orden": "cpu"})["estado"], "fallo")


class Servicios(Base):
    def test_uno(self):
        self.programas("systemctl")
        self.lanzador.guion["systemctl"] = (0, "Id=ssh.service\nDescription=Servidor de ejemplo\nLoadState=loaded\n"
                                               "ActiveState=active\nSubState=running\nUnitFileState=enabled\n", "")
        r = self.hacer("servicios", {"nombre": "ssh"})
        self.assertEqual(r["estado"], "hecho")
        self.assertIn("ssh", r["texto"])
        args = self.lanzador.llamadas[0]["args"]
        self.assertEqual(args[:3], ["systemctl", "show", "ssh.service"])
        self.assertIn(B.MARCA, r["obs"])                      # la descripción va como datos

    def test_no_existe(self):
        self.programas("systemctl")
        self.lanzador.guion["systemctl"] = (0, "Id=nada.service\nLoadState=not-found\n", "")
        self.assertIn("no existe", self.hacer("servicios", {"nombre": "nada"})["obs"])

    def test_todos_y_de_usuario(self):
        self.programas("systemctl")
        self.lanzador.guion["systemctl"] = (0, "ssh.service loaded active running Servidor\n"
                                               "cups.service loaded failed failed Impresoras\n"
                                               "x.service loaded inactive dead X\n", "")
        r = self.hacer("servicios", {"de": "user"})
        self.assertIn("1 en marcha, 1 con fallo", r["obs"])
        self.assertIn("--user", self.lanzador.llamadas[0]["args"])

    def test_nombre_malo(self):
        for n in ("-H otro", "ssh;id", "--root=/", "a b", "ssh\\x"):
            self.assertEqual(self.hacer("servicios", {"nombre": n})["estado"], "no_puedo", n)
        self.assertEqual(self.lanzador.llamadas, [])


class Programas(Base):
    def test_uno_instalado(self):
        self.programas("dpkg-query", "nmap")
        self.lanzador.guion[("dpkg-query", "-W", "-f=${db:Status-Abbrev}|${Version}\n", "nmap")] = (0, "ii |7.94\n", "")
        r = self.hacer("programas", {"nombre": "nmap"})
        self.assertIn("SÍ", r["obs"])
        self.assertIn("7.94", r["texto"])

    def test_uno_que_no(self):
        self.programas("dpkg-query")
        self.lanzador.guion["dpkg-query"] = (1, "", "no packages found")
        self.assertIn("NO está", self.hacer("programas", {"nombre": "wireshark"})["obs"])

    def test_todos(self):
        self.programas("dpkg-query", "snap")
        self.lanzador.guion["dpkg-query"] = (0, "ii \nii \nrc \n", "")
        self.lanzador.guion[("snap", "list")] = (0, "Name Version Rev\nfirefox 1 2\ncore22 1 2\n", "")
        r = self.hacer("programas")
        self.assertIn("2 paquetes, 2 snaps, 0 flatpaks", r["obs"])

    def test_nombre_malo(self):
        for n in ("-a", "nmap;id", "../x", "a b"):
            self.assertEqual(self.hacer("programas", {"nombre": n})["estado"], "no_puedo", n)


class FormaComun(Base):
    def test_ops_son_de_nivel_cero(self):
        self.assertTrue(all(v["nivel"] == 0 for v in S.OPS.values()))
        self.assertEqual(set(S.OPS), set(S._HACER))

    def test_describir_en_tres_idiomas(self):
        for op in S.OPS:
            frases = {S.describir(op, {"destino": "9.9.9.9", "nombre": "ssh"}, i) for i in B.IDIOMAS}
            self.assertEqual(len(frases), 3, op)
            self.assertTrue(all(f and "{" not in f for f in frases), op)

    def test_todos_los_textos_en_tres_idiomas(self):
        for clave, trio in S.TEXTOS.items():
            self.assertEqual(len(trio), 3, clave)
            self.assertTrue(all(trio), clave)

    def test_hacer_nunca_lanza(self):
        raros = [None, 5, "x", [], {"destino": ["a"]}, {"n": {"a": 1}}, {"orden": None}, {"nombre": 3}, {"veces": -1}]
        for op in list(S.OPS) + ["nada", None, 7]:
            for a in raros:
                r = S.hacer(op, a, self.ctx)
                self.assertIn(r["estado"], B.ESTADOS)

    def test_op_desconocida(self):
        r = self.hacer("borrar")
        self.assertEqual(r["estado"], "no_puedo")

    def test_parado_antes_de_empezar(self):
        self.parada.pulsar()
        self.assertEqual(self.hacer("memoria")["estado"], "fallo")

    def test_ia_integrada_obs_corta(self):
        ctx, _ = testkit_pc.ctx_falso("es", local=True)
        self.programas("systemctl")
        self.lanzador.guion["systemctl"] = (0, "".join(f"s{i}.service loaded active running {'x' * 80}\n"
                                                       for i in range(300)), "")
        r = self.hacer("servicios", ctx=ctx)
        self.assertLessEqual(len(r["obs"]), 700)
        self.assertTrue(r["obs"].startswith("servicios (ok)"))

    def test_sin_ordenes_de_consola(self):
        with open(S.__file__, encoding="utf-8") as f:
            codigo = f.read()
        for palabra in ("shell=True", "os.system", "eval(", "exec(", "subprocess"):
            self.assertNotIn(palabra, codigo)


class Entender(unittest.TestCase):
    def test_preguntas_de_siempre(self):
        casos = {"¿cuál es mi IP?": "red", "haz ping a 8.8.8.8": "ping", "fes ping a ejemplo.cat": "ping",
                 "¿tengo internet?": "internet", "is there an internet connection?": "internet",
                 "¿cuánta memoria RAM tengo?": "memoria", "quanta memòria tinc": "memoria",
                 "¿cuánto espacio libre me queda en el disco?": "discos", "¿qué puertos tengo abiertos?": "puertos",
                 "¿qué procesos gastan más?": "procesos", "¿qué servicios hay?": "servicios",
                 "¿qué versión de ubuntu tengo?": "equipo", "¿está instalado nmap?": "programas",
                 "is nmap installed?": "programas"}
        for frase, op in casos.items():
            r = S.entender(frase)
            self.assertIsNotNone(r, frase)
            self.assertEqual(r[0], op, frase)
        self.assertEqual(S.entender("haz ping a 8.8.8.8")[1], {"destino": "8.8.8.8", "veces": 4})
        self.assertEqual(S.entender("¿está instalado nmap?")[1], {"nombre": "nmap"})
        self.assertEqual(S.entender("¿qué procesos gastan más cpu?")[1]["orden"], "cpu")

    def test_lo_demas_lo_decide_el_modelo(self):
        for frase in ("escribe un poema", "haz ping a -f", "", "x" * 300, "borra mis fotos"):
            self.assertIsNone(S.entender(frase), frase)


if __name__ == "__main__":
    unittest.main()
