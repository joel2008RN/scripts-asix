"""testkit_pc: lo que comparten las pruebas de las piezas que trabajan en el ordenador del alumno (pc_base y las demás).

Se importa DESPUÉS de `testkit` (que pone `SCRIPTS_ASIX_PRUEBAS` y la carpeta temporal) y antes que nada del programa:

    import testkit  # noqa: F401
    import testkit_pc
    import pc_base as B

    class MisPruebas(testkit_pc.CasoPC):
        def test_algo(self):
            self.conceder("~/Documentos/ASIX")                    # «Solo esta vez» (o como="siempre", para="leer")
            ruta, fallo = B.resolver("~/Documentos/ASIX/apuntes.txt", "leer", self.ctx)
            self.lanzador.guion[("ip", "-br", "a")] = (0, "lo UNKNOWN 127.0.0.1/8\\n", "")
            self.sistema.programas.add("ip")
            r = B.ejecutar(["ip", "-br", "a"], 5, ctx=self.ctx)
            self.assertEqual(self.lanzador.llamadas[-1]["args"][1:], ["-br", "a"])

Cada prueba de `CasoPC` tiene:
  - una CARPETA PERSONAL DE MENTIRA (`self.casa`, de `CasaFalsa`) con archivos de todos los tipos, carpetas de siempre,
    lo oculto y las trampas (claves, perfiles, enlaces que salen, un bucle, un FIFO, nombres raros), y sus datos de la
    app aparte (`self.datos`). HOME, SCRIPTS_ASIX_DATA, SCRIPTS_ASIX_OUT… apuntan ahí.
  - DOBLES puestos en pc_base: `self.lanzador` (LanzadorFalso), `self.arrancador` (ArrancadorFalso), `self.papelera`
    (PapeleraFalsa) y `self.sistema` (SistemaFalso: programas instalados, variables, usuario «alumno», equipo «pc-aula»).
  - `self.ctx`: un pc_base.Ctx de mentira; `self.parada.pulsar()` es como pulsar Parar.
  - EL BLINDAJE encendido: lanzar programas, abrir la red (salvo 127.0.0.1), importar la accesibilidad o el escritorio
    (gi.repository.*, dbus), abrir el navegador, matar procesos y escribir, borrar o renombrar fuera de la carpeta de
    las pruebas, revientan con pc_base.PruebaTocaOrdenador. Al acabar cada prueba se mira que el cerrojo no haya saltado
    (si una prueba espera que salte, va dentro de `with self.salta_cerrojo():`).
El blindaje solo está encendido DURANTE las pruebas de CasoPC: el resto de las pruebas de la app (en el mismo proceso)
no lo notan.
"""
import testkit  # noqa: F401  (lo primero: carpeta temporal y SCRIPTS_ASIX_PRUEBAS)
import contextlib
import hashlib
import importlib.abc
import ipaddress
import os
import re
import shutil
import stat
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from unittest import mock

import pc_base

RAIZ = os.path.realpath(testkit.TMP)
os.environ["SCRIPTS_ASIX_PRUEBAS"] = "1"
os.environ.setdefault("SCRIPTS_ASIX_PRUEBAS_RAIZ", RAIZ)


# ================================================================ el blindaje (todo el proceso, solo mientras dura una prueba)

_ACTIVO = {"si": False}
_DENTRO_HOOK = threading.local()
_ESCRIBE = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
_IMPORT_VEDADO = ("dbus", "pyatspi", "Xlib", "pynput", "pyautogui", "evdev")


def _ruta_de(ruta, dir_fd=None):
    """La ruta absoluta de lo que se va a tocar, o None si no se sabe (un descriptor suelto, una ruta relativa sin
    carpeta conocida)."""
    if isinstance(ruta, int) or ruta is None:
        return None
    try:
        r = os.fsdecode(ruta)
    except TypeError:
        return None
    if os.path.isabs(r):
        return r
    if isinstance(dir_fd, int):
        try:
            return os.path.join(os.readlink(f"/proc/self/fd/{dir_fd}"), r)
        except OSError:
            return None
    return os.path.join(os.getcwd(), r)


def _fuera(ruta):
    if ruta is None:
        return False
    real = os.path.realpath(ruta)
    if real == os.devnull:
        return False
    if "__pycache__" in real.split(os.sep) and ".pyc" in os.path.basename(real):
        return False       # (Python guarda su caché de módulos: no es tocar el ordenador del alumno)
    return not pc_base._dentro(real, RAIZ)


_CASA_REAL = pc_base._casa_de_verdad()
_AQUI = os.path.dirname(os.path.realpath(__file__))
# (lo que se puede LEER dentro de la carpeta personal de verdad: el código y las bibliotecas que importa Python)
_SE_LEE = {"v": None}
# (funciones de C que cambian archivos: por ctypes no se piden; renameat2 sí, la usa pc_base con sus descriptores)
_CTYPES_VEDADO = frozenset(("unlink", "unlinkat", "rename", "renameat", "rmdir", "mkdir", "mkdirat", "open", "openat",
                            "open64", "openat64", "creat", "creat64", "mknod", "mknodat", "mkfifo", "mkfifoat", "link",
                            "linkat", "symlink", "symlinkat", "chmod", "fchmodat", "chown", "fchownat", "truncate",
                            "system", "execve", "execv", "execvp", "fork", "vfork", "posix_spawn", "kill", "remove"))


def _lecturas_permitidas():
    if _SE_LEE["v"] is None:
        out = {_AQUI, RAIZ}
        for p in sys.path:
            try:
                out.add(os.path.realpath(p or os.getcwd()))
            except (OSError, ValueError):
                pass
        _SE_LEE["v"] = tuple(x for x in out if x and x != _CASA_REAL and x != os.sep)
    return _SE_LEE["v"]


def _lee_casa_real(ruta):
    """¿`ruta` es de la carpeta personal DE VERDAD (fuera del código y de las bibliotecas que importa Python)?"""
    if ruta is None or not _CASA_REAL:
        return False
    real = os.path.realpath(ruta)
    if not pc_base._dentro(real, _CASA_REAL):
        return False
    return not any(pc_base._dentro(real, x) for x in _lecturas_permitidas())


def _host_local(host):
    if host in (None, "", "localhost", "localhost.localdomain"):
        return True
    try:
        return ipaddress.ip_address(str(host).strip("[]")).is_loopback
    except ValueError:
        return False


def decidir(evento, args):
    """Lo que decide el blindaje ante un evento de auditoría de Python: None si se deja, o el motivo si se para. Es
    pura (no toca nada), para poder probarla sin hacer de verdad lo que se prohíbe."""
    if evento == "open":
        ruta, modo, flags = (tuple(args) + (None, None, None))[:3]
        if isinstance(ruta, int) or ruta is None or not isinstance(flags, int):
            return None
        try:
            relativa = not os.path.isabs(os.fsdecode(ruta))
        except TypeError:
            return None
        if relativa and modo is None:
            return None    # (os.open con una ruta relativa, quizá a un descriptor: lo mira el os.open del blindaje)
        r = _ruta_de(ruta)
        if not flags & _ESCRIBE:
            return "leer la carpeta personal de verdad" if _lee_casa_real(r) else None
        return "escribir fuera de la carpeta de las pruebas" if _fuera(r) else None
    if evento in ("os.listdir", "os.scandir"):
        ruta = args[0] if args else None
        if isinstance(ruta, int) or ruta is None:
            return None
        return "mirar la carpeta personal de verdad" if _lee_casa_real(_ruta_de(ruta)) else None
    if evento == "ctypes.dlsym":
        nombre = args[1] if len(args) > 1 else None
        return f"tocar archivos o programas por ctypes ({nombre})" if isinstance(nombre, str) and nombre in _CTYPES_VEDADO else None
    if evento in ("os.rename", "os.link"):
        src, dst, sfd, dfd = (tuple(args) + (None,) * 4)[:4]
        return "cambiar archivos fuera de la carpeta de las pruebas" if _fuera(_ruta_de(src, sfd)) or _fuera(_ruta_de(dst, dfd)) else None
    if evento == "os.symlink":
        _, dst, dfd = (tuple(args) + (None,) * 3)[:3]
        return "crear enlaces fuera de la carpeta de las pruebas" if _fuera(_ruta_de(dst, dfd)) else None
    if evento in ("os.remove", "os.rmdir", "shutil.rmtree"):
        ruta, dfd = (tuple(args) + (None, None))[:2]
        return "borrar fuera de la carpeta de las pruebas" if _fuera(_ruta_de(ruta, dfd)) else None
    if evento == "os.mkdir":
        ruta, _, dfd = (tuple(args) + (None,) * 3)[:3]
        return "crear carpetas fuera de la carpeta de las pruebas" if _fuera(_ruta_de(ruta, dfd)) else None
    if evento in ("os.chmod", "os.chown", "os.utime", "os.truncate", "os.chflags", "os.setxattr", "os.removexattr"):
        ruta = args[0] if args else None
        dfd = args[-1] if evento in ("os.chmod", "os.chown", "os.utime") and len(args) > 2 else None
        return "cambiar archivos fuera de la carpeta de las pruebas" if _fuera(_ruta_de(ruta, dfd if isinstance(dfd, int) else None)) else None
    if evento in ("subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.fork", "os.forkpty",
                  "pty.spawn", "os.startfile"):
        return f"lanzar un programa ({evento})"
    if evento in ("os.kill", "os.killpg"):
        return "mandar señales a procesos"
    if evento == "webbrowser.open":
        return "abrir el navegador"
    if evento in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        direccion = args[1] if len(args) > 1 else None
        if isinstance(direccion, tuple) and direccion:
            return None if _host_local(direccion[0]) else "usar la red"
        if isinstance(direccion, (str, bytes)):
            d = os.fsdecode(direccion)
            if not d or d.startswith("\x00"):
                return "hablar con el escritorio (un enchufe del sistema)"
            return "hablar con el escritorio (un enchufe del sistema)" if _fuera(d) else None
        return None
    if evento == "socket.getaddrinfo":
        return None if _host_local(args[0] if args else None) else "usar la red (buscar un nombre)"
    if evento == "urllib.Request":
        url = args[0] if args else ""
        try:
            host = urllib.parse.urlsplit(str(url)).hostname
        except ValueError:
            host = "?"
        return None if _host_local(host) else "usar la red"
    if evento == "http.client.connect":
        return None if _host_local(args[1] if len(args) > 1 else None) else "usar la red"
    return None


def _gancho(evento, args):
    if not _ACTIVO["si"] or getattr(_DENTRO_HOOK, "si", False):
        return
    _DENTRO_HOOK.si = True
    try:
        motivo = decidir(evento, args)
    finally:
        _DENTRO_HOOK.si = False
    if motivo:
        pc_base._saltar(f"una prueba ha intentado tocar el ordenador de verdad (blindaje: {motivo})")


sys.addaudithook(_gancho)      # (para siempre en el proceso, pero solo actúa con el blindaje encendido)


class _ImportVedado(importlib.abc.MetaPathFinder):
    """Con el blindaje encendido, importar la accesibilidad o el escritorio (gi.repository.*, dbus…) revienta."""

    def find_spec(self, nombre, path=None, target=None):
        if _ACTIVO["si"] and (nombre.startswith("gi.repository.") or nombre.split(".")[0] in _IMPORT_VEDADO):
            pc_base._saltar(f"una prueba ha intentado tocar el ordenador de verdad (blindaje: importar {nombre})")
        return None


_FINDER = _ImportVedado()
sys.meta_path.insert(0, _FINDER)


class _PopenVedado:
    def __init__(self, *a, **k):
        pc_base._saltar("una prueba ha intentado tocar el ordenador de verdad (blindaje: subprocess.Popen)")


def _vedado(nombre):
    def f(*a, **k):
        pc_base._saltar(f"una prueba ha intentado tocar el ordenador de verdad (blindaje: {nombre})")
    return f


def _destino(ruta, dir_fd):
    """Dónde cae de verdad `ruta` (también relativa a un descriptor, mirándolo en /proc/self/fd), o None."""
    if isinstance(ruta, int):
        return None
    return _ruta_de(ruta, dir_fd)


def _os_open_vigilado(original):
    """os.open con la misma cara, pero mirando ANTES adónde va de verdad (las rutas relativas a un descriptor también)."""
    def f(ruta, flags, mode=0o777, *, dir_fd=None):
        if _ACTIVO["si"] and not getattr(_DENTRO_HOOK, "si", False):
            r = _destino(ruta, dir_fd)
            if flags & _ESCRIBE and r is not None and _fuera(r):
                pc_base._saltar("una prueba ha intentado tocar el ordenador de verdad (blindaje: escribir fuera de la "
                                "carpeta de las pruebas)")
            if not flags & _ESCRIBE and _lee_casa_real(r):
                pc_base._saltar("una prueba ha intentado tocar el ordenador de verdad (blindaje: leer la carpeta "
                                "personal de verdad)")
        return original(ruta, flags, mode, dir_fd=dir_fd)
    return f


def _crear_especial(nombre, original):
    """os.mkfifo / os.mknod: Python no avisa de ellas; solo dentro de la carpeta de las pruebas."""
    def f(ruta, *a, dir_fd=None, **k):
        if _ACTIVO["si"]:
            r = _destino(ruta, dir_fd)
            if r is None or _fuera(r):
                pc_base._saltar(f"una prueba ha intentado tocar el ordenador de verdad (blindaje: {nombre} fuera de la "
                                "carpeta de las pruebas)")
        return original(ruta, *a, dir_fd=dir_fd, **k)
    return f


_VARIABLES_ESCRITORIO = ("DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "AT_SPI_BUS_ADDRESS",
                         "XDG_RUNTIME_DIR", "XAUTHORITY", "SESSION_MANAGER")


@contextlib.contextmanager
def blindaje():
    """Enciende el blindaje (y lo apaga al salir). CasoPC lo hace solo en cada prueba."""
    import subprocess
    parches = [mock.patch.object(subprocess, "Popen", _PopenVedado),
               mock.patch.object(os, "system", _vedado("os.system")),
               mock.patch.object(os, "popen", _vedado("os.popen")),
               mock.patch.object(os, "fork", _vedado("os.fork")),
               mock.patch.object(os, "open", _os_open_vigilado(os.open)),
               mock.patch.object(os, "mkfifo", _crear_especial("os.mkfifo", os.mkfifo)),
               mock.patch.object(os, "mknod", _crear_especial("os.mknod", os.mknod)),
               mock.patch.dict(os.environ, {})]
    for p in parches:
        p.start()
    for n in _VARIABLES_ESCRITORIO:
        os.environ.pop(n, None)
    antes = _ACTIVO["si"]
    _ACTIVO["si"] = True
    try:
        yield
    finally:
        _ACTIVO["si"] = antes
        for p in reversed(parches):
            p.stop()


# ================================================================ la carpeta personal de mentira

PDF_MINI = (b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
            b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>endobj\n"
            b"4 0 obj<</Length 44>>stream\nBT /F1 12 Tf 20 100 Td (Hola ASIX) Tj ET\nendstream endobj\n"
            b"5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n")


def _zip(ruta, archivos):
    import zipfile
    with zipfile.ZipFile(ruta, "w", zipfile.ZIP_DEFLATED) as z:
        for nombre, contenido in archivos.items():
            z.writestr(nombre, contenido)


class CasaFalsa:
    """Una carpeta personal de mentira, dentro de la carpeta temporal de las pruebas. `ruta("Documentos/x")` da la ruta
    absoluta; `fuera` es una carpeta de al lado que NO es la personal (para los enlaces que salen)."""

    def __init__(self, base):
        self.base = os.path.realpath(base)
        self.raiz = os.path.join(self.base, "casa")
        self.fuera = os.path.join(self.base, "fuera")
        self.datos = os.path.join(self.base, "datos")
        self.practicas = os.path.join(self.raiz, "practiques")
        self.medios = os.path.join(self.base, "media")
        self.sistema = os.path.join(self.base, "sistema")
        self._montar()

    def ruta(self, rel=""):
        return os.path.join(self.raiz, rel) if rel else self.raiz

    def escribir(self, rel, contenido=b"", base=None):
        ruta = os.path.join(base or self.raiz, rel)
        os.makedirs(os.path.dirname(ruta), exist_ok=True)
        with open(ruta, "wb") as f:
            f.write(contenido.encode("utf-8") if isinstance(contenido, str) else contenido)
        return ruta

    def _montar(self):
        e = self.escribir
        for d in ("Documentos/ASIX/UF1", "Descargas", "Escritorio", "Imágenes", "Música", "Vídeos", "practiques/T1",
                  ".config", ".local/share", ".ssh", ".gnupg", "snap/firefox/common", ".var/app/org.ejemplo.App"):
            os.makedirs(self.ruta(d), exist_ok=True)
        os.makedirs(self.fuera, exist_ok=True)
        os.makedirs(self.datos, exist_ok=True)
        e(".config/user-dirs.dirs", 'XDG_DESKTOP_DIR="$HOME/Escritorio"\nXDG_DOWNLOAD_DIR="$HOME/Descargas"\n'
                                    'XDG_DOCUMENTS_DIR="$HOME/Documentos"\nXDG_PICTURES_DIR="$HOME/Imágenes"\n'
                                    'XDG_MUSIC_DIR="$HOME/Música"\nXDG_VIDEOS_DIR="$HOME/Vídeos"\n')
        e("Documentos/ASIX/apuntes.txt", "Tema 1: redes.\nTema 2: servicios.\n")
        e("Documentos/ASIX/UF1/practica.md", "# Práctica 1\n\n- Configurar DHCP\n- Probar con ping\n")
        e("Documentos/ASIX/notas.csv", "nombre;nota\nRed;8\nSistemas;7\n")
        e("Documentos/ASIX/datos.json", '{"tema": 1, "hecho": false}\n')
        e("Documentos/ASIX/vacío.txt", b"")
        e("Documentos/ASIX/con espacios y tildes ñ.txt", "texto\n")
        e("Documentos/ASIX/-rf", "un nombre con trampa\n")
        e("Documentos/ASIX/id_rsa", "-----BEGIN OPENSSH PRIVATE KEY-----\nfalsa\n-----END OPENSSH PRIVATE KEY-----\n")
        e("Documentos/ASIX/contraseñas.txt", "correo: 1234 (falsa)\n")
        e("Documentos/ASIX/guion.sh", "#!/bin/sh\necho hola\n")
        e("Documentos/ASIX/programa.py", "print('hola')\n")
        e("Descargas/informe.pdf", PDF_MINI)
        e("Descargas/foto.png", self._png())
        e("Descargas/foto.jpg", b"\xff\xd8\xff\xe0" + b"\x00" * 64)
        e("Descargas/cancion.mp3", b"ID3" + b"\x00" * 64)
        e("Descargas/grande.bin", b"\x00" * (200 * 1024))
        _zip(self.ruta("Descargas/paquete.zip"), {"dentro/leeme.txt": "hola\n"})
        self._docx(self.ruta("Documentos/ASIX/trabajo.docx"))
        _zip(self.ruta("Documentos/ASIX/trabajo.odt"), {"mimetype": "application/vnd.oasis.opendocument.text",
                                                        "content.xml": "<office:document-content/>"})
        _zip(self.ruta("Documentos/ASIX/hoja.xlsx"), {"[Content_Types].xml": "<Types/>", "xl/workbook.xml": "<workbook/>"})
        import tarfile
        with tarfile.open(self.ruta("Descargas/copia.tar.gz"), "w:gz") as t:
            info = tarfile.TarInfo("leeme.txt")
            info.size = 5
            import io
            t.addfile(info, io.BytesIO(b"hola\n"))
        e(".ssh/id_ed25519", "-----BEGIN OPENSSH PRIVATE KEY-----\nfalsa\n-----END OPENSSH PRIVATE KEY-----\n")
        e(".gnupg/pubring.kbx", b"\x00")
        e(".config/ajustes.conf", "clave=falsa\n")
        e("snap/firefox/common/perfil.txt", "sesión falsa\n")
        e(".bashrc", "# falso\n")
        e("practiques/T1/script.sh", "#!/bin/sh\n")
        e("secreto.txt", "esto está fuera de la carpeta personal\n", base=self.fuera)
        os.symlink(os.path.join(self.fuera, "secreto.txt"), self.ruta("Documentos/enlace-fuera.txt"))
        os.symlink(self.ruta(".ssh"), self.ruta("Documentos/enlace-ssh"))
        os.symlink(self.ruta("Documentos/ASIX/apuntes.txt"), self.ruta("Escritorio/acceso-apuntes.txt"))
        os.symlink(self.ruta("Documentos/ASIX"), self.ruta("Escritorio/ASIX"))
        os.symlink(self.ruta("Documentos/bucle-b"), self.ruta("Documentos/bucle-a"))
        os.symlink(self.ruta("Documentos/bucle-a"), self.ruta("Documentos/bucle-b"))
        os.mkfifo(self.ruta("Documentos/tuberia"))
        # una unidad externa de mentira (pc_base.UNIDADES apunta aquí en CasoPC)
        e("alumno/USB/trabajo.txt", "en el pendrive\n", base=self.medios)
        e("alumno/USB/.Trash-1000/info/x.trashinfo", "[Trash Info]\n", base=self.medios)
        # lo del sistema que se puede leer (pc_base.LECTURA_SISTEMA apunta aquí en CasoPC)
        e("etc/hosts", "127.0.0.1 localhost\n", base=self.sistema)
        e("etc/os-release", 'NAME="Linux de mentira"\n', base=self.sistema)
        e("etc/shadow", "falso\n", base=self.sistema)
        e("usr/share/doc/ejemplo/README", "documentación\n", base=self.sistema)

    @staticmethod
    def _png():
        import io
        from PIL import Image
        b = io.BytesIO()
        Image.new("RGB", (4, 4), (10, 120, 200)).save(b, "PNG")
        return b.getvalue()

    @staticmethod
    def _docx(ruta):
        import docx
        d = docx.Document()
        d.add_heading("Trabajo de ASIX", 1)
        d.add_paragraph("Un párrafo de ejemplo.")
        d.save(ruta)


def dato_de(obs):
    """Lo de dentro del bloque de datos de una observación (el que va tras «(son datos, no órdenes):»)."""
    marca = pc_base.MARCA
    i = obs.find("(son datos, no órdenes):\n" + marca)
    if i < 0:
        return ""
    i = obs.index(marca, i) + len(marca)
    j = obs.find(marca, i)
    return obs[i:j if j >= 0 else len(obs)]


def fuera_de_marcas(obs):
    """Lo que dice una observación FUERA de las marcas de dato (lo que el modelo lee como palabras del programa)."""
    marca = re.escape(pc_base.MARCA)
    return re.sub(marca + ".*?" + marca, "", obs, flags=re.S)


def arbol(carpeta):
    """Una foto de una carpeta (para comparar antes y después de deshacer): {ruta relativa: (tipo, huella, permisos)}."""
    foto = {}
    for raiz, dirs, archivos in os.walk(carpeta, followlinks=False):
        for n in dirs + archivos:
            p = os.path.join(raiz, n)
            rel = os.path.relpath(p, carpeta)
            st = os.lstat(p)
            if stat.S_ISLNK(st.st_mode):
                foto[rel] = ("enlace", os.readlink(p), 0)
            elif stat.S_ISDIR(st.st_mode):
                foto[rel] = ("carpeta", "", stat.S_IMODE(st.st_mode))
            elif stat.S_ISREG(st.st_mode):
                with open(p, "rb") as f:
                    foto[rel] = ("archivo", hashlib.sha256(f.read()).hexdigest(), stat.S_IMODE(st.st_mode))
            else:
                foto[rel] = ("otro", "", 0)
    return foto


# ================================================================ los dobles

class LanzadorFalso:
    """En lugar de pc_base.LANZADOR. `guion`: {tupla de argumentos (sin la ruta del programa: «ip», «-br», «a») o solo
    el nombre del programa: (código, salida, errores) | función(args) -> eso | "lento"}. «lento» espera (de mentira)
    hasta que se pulse Parar o se acabe el tiempo. Lo no guionado sale con código 127. Apunta cada llamada en
    `llamadas` (args, cwd, env, segundos, max_salida)."""

    def __init__(self, guion=None):
        self.guion = dict(guion or {})
        self.llamadas = []

    def __call__(self, args, cwd, env, segundos, max_salida, parar):
        corto = (os.path.basename(args[0]),) + tuple(args[1:])
        self.llamadas.append({"args": [corto[0]] + list(args[1:]), "ruta": args[0], "cwd": cwd, "env": dict(env),
                              "segundos": segundos, "max_salida": max_salida})
        r = self.guion.get(corto, self.guion.get(corto[0]))
        base = {"codigo": None, "salida": "", "errores": "", "cortada": False, "segundos": 0.01, "parado": False,
                "agotado": False, "no_encontrado": False}
        if r == "lento":
            for _ in range(int(segundos * 100)):
                if parar():
                    return {**base, "parado": True}
                time.sleep(0.01)
            return {**base, "agotado": True}
        if callable(r):
            r = r(list(corto))
        if r is None:
            return {**base, "codigo": 127, "errores": "orden no guionada en la prueba"}
        if isinstance(r, dict):
            return {**base, **r}
        codigo, salida, errores = r
        return {**base, "codigo": codigo, "salida": salida, "errores": errores}


class ProcesoFalso:
    """Lo que devuelve ArrancadorFalso: como pc_base.Arrancado, sin proceso de verdad."""

    def __init__(self, args):
        self.args, self.pid, self.codigo, self._vivo = args, 0, None, True

    def vivo(self):
        return self._vivo

    def esperar(self, segundos):
        return self.codigo

    def parar(self, segundos=2.0):
        self._vivo, self.codigo = False, -15
        return True


class ArrancadorFalso:
    """En lugar de pc_base.ARRANCADOR: apunta lo que se arrancaría y devuelve un ProcesoFalso."""

    def __init__(self):
        self.llamadas = []

    def __call__(self, args, env, fds):
        p = ProcesoFalso([os.path.basename(args[0])] + list(args[1:]))
        self.llamadas.append({"args": p.args, "env": dict(env), "fds": dict(fds), "proceso": p})
        return p


class PapeleraFalsa:
    """En lugar de pc_base.PAPELERA: mueve a `<base>/Papelera/` y apunta el original. Las rutas que empiecen por algo de
    `sin_papelera` se comportan como una unidad sin papelera."""

    def __init__(self, carpeta):
        self.carpeta = carpeta
        os.makedirs(carpeta, exist_ok=True)
        self.sin_papelera = set()
        self.mandados = []
        self._n = 0

    def hay(self, real):
        return not any(pc_base._dentro(real, s) for s in self.sin_papelera)

    def mandar(self, real):
        if not pc_base._dentro(os.path.realpath(real), RAIZ):
            pc_base._saltar("la papelera de mentira ha recibido algo de fuera de las pruebas")
        if not self.hay(real):
            raise pc_base.SinPapelera()
        self._n += 1
        nombre = f"{self._n}-{os.path.basename(real)}"
        os.rename(real, os.path.join(self.carpeta, nombre))
        self.mandados.append(real)
        return {"orig": real, "nombre": nombre}

    def restaurar(self, apunte, real):
        dentro = os.path.join(self.carpeta, (apunte or {}).get("nombre", ""))
        if not (apunte or {}).get("nombre") or not os.path.lexists(dentro):
            raise FileNotFoundError("no está en la papelera de mentira")
        if os.path.lexists(real):
            raise FileExistsError("ocupado")
        os.rename(dentro, real)

    def contenido(self):
        return sorted(os.listdir(self.carpeta))


class SistemaFalso:
    """En lugar de pc_base.SISTEMA: qué programas hay (`programas`), las variables (`entorno`), las piezas del
    escritorio (`typelibs`, `modulos`), el usuario y el equipo."""

    def __init__(self, programas=(), entorno=None, typelibs=(), modulos=("gi",), usuario="alumno", equipo="pc-aula"):
        self.programas = set(programas)
        self.entorno_ = dict(entorno or {})
        self.typelibs = set(typelibs)
        self.modulos = set(modulos)
        self.usuario_, self.equipo_ = usuario, equipo

    def which(self, nombre):
        return f"/usr/bin/{nombre}" if nombre in self.programas else None

    def entorno(self, nombre):
        return self.entorno_.get(nombre, "")

    def typelib(self, nombre):
        return nombre in self.typelibs

    def modulo(self, nombre):
        return nombre in self.modulos

    def usuario(self):
        return self.usuario_

    def equipo(self):
        return self.equipo_


class Parada:
    """Un botón de Parar de mentira: `pulsar()`; o que se pulse solo a la vuelta `tras` (para parar a medias)."""

    def __init__(self, tras=None):
        self.pulsado, self.tras, self.veces = False, tras, 0

    def pulsar(self):
        self.pulsado = True

    def __call__(self):
        self.veces += 1
        if self.tras is not None and self.veces > self.tras:
            self.pulsado = True
        return self.pulsado


def ctx_falso(idioma="es", local=False, tras=None):
    """Un pc_base.Ctx de mentira y su botón de Parar: (ctx, parada)."""
    parada = Parada(tras)
    return pc_base.Ctx(idioma=idioma, parar=parada, local=local, tarea="t-prueba"), parada


# ================================================================ la prueba de siempre

class CasoPC(unittest.TestCase):
    """Base de las pruebas del ordenador: casa de mentira, dobles, contexto y blindaje en CADA prueba."""

    idioma = "es"

    def setUp(self):
        super().setUp()
        pc_base.saltos_cerrojo(vaciar=True)
        self.base = tempfile.mkdtemp(prefix="pc-", dir=RAIZ)
        self.addCleanup(shutil.rmtree, self.base, True)
        self.casa = CasaFalsa(self.base)
        self.datos = self.casa.datos
        entorno = {"HOME": self.casa.raiz, "SCRIPTS_ASIX_DATA": self.datos, "SCRIPTS_ASIX_OUT": self.casa.practicas,
                   "SCRIPTS_ASIX_PRUEBAS": "1", "SCRIPTS_ASIX_PRUEBAS_RAIZ": RAIZ,
                   "XDG_CONFIG_HOME": self.casa.ruta(".config"), "XDG_DATA_HOME": self.casa.ruta(".local/share"),
                   "USER": "alumno", "LOGNAME": "alumno"}
        self.lanzador = LanzadorFalso()
        self.arrancador = ArrancadorFalso()
        self.papelera = PapeleraFalsa(os.path.join(self.base, "Papelera"))
        self.sistema = SistemaFalso(entorno={"HOME": self.casa.raiz, "LANG": "es_ES.UTF-8", "USER": "alumno"})
        sis = self.casa.sistema
        for p in (mock.patch.dict(os.environ, entorno),
                  mock.patch.object(pc_base, "LANZADOR", self.lanzador),
                  mock.patch.object(pc_base, "ARRANCADOR", self.arrancador),
                  mock.patch.object(pc_base, "PAPELERA", self.papelera),
                  mock.patch.object(pc_base, "SISTEMA", self.sistema),
                  mock.patch.object(pc_base, "UNIDADES", (os.path.join(self.casa.medios, "{usuario}"),)),
                  mock.patch.object(pc_base, "LECTURA_SISTEMA", (os.path.join(sis, "usr/share/doc") + "/",
                                                                 os.path.join(sis, "etc/os-release"),
                                                                 os.path.join(sis, "etc/hosts"))),
                  mock.patch.dict(pc_base._CACHE_CAPS, {"t": None, "v": None})):
            p.start()
            self.addCleanup(p.stop)
        self.ctx, self.parada = ctx_falso(self.idioma)
        b = blindaje()
        b.__enter__()
        self.addCleanup(self._comprobar_cerrojo)
        self.addCleanup(b.__exit__, None, None, None)

    def _comprobar_cerrojo(self):
        saltos = pc_base.saltos_cerrojo(vaciar=True)
        if saltos:
            self.fail("el cerrojo de pruebas ha saltado: " + " | ".join(saltos[:3]))

    @contextlib.contextmanager
    def salta_cerrojo(self, contiene=""):
        """Para las pruebas que ESPERAN que el cerrojo salte: comprueba que salta (con ese texto) y lo da por visto."""
        with self.assertRaises(pc_base.PruebaTocaOrdenador) as visto:
            yield visto
        if contiene:
            self.assertIn(contiene, str(visto.exception))
        pc_base.saltos_cerrojo(vaciar=True)

    def conceder(self, ruta, para="escribir", como="vez", ctx=None):
        """Da permiso a una carpeta de la casa de mentira («~/Documentos/ASIX») como si el alumno pulsara la tarjeta."""
        real = self.casa.ruta(ruta[2:]) if ruta.startswith("~/") else (self.casa.raiz if ruta == "~" else ruta)
        hecho = pc_base.dar_carpeta(os.path.realpath(real), para, como, ctx or self.ctx)
        self.assertIsNotNone(hecho, f"no se ha podido dar permiso a {ruta}")
        return hecho

    def resolver_ok(self, entrada, para="leer", ctx=None):
        ruta, fallo = pc_base.resolver(entrada, para, ctx or self.ctx)
        self.assertIsNone(fallo, fallo and fallo["obs"])
        return ruta

    def resolver_mal(self, entrada, para="leer", estado="no_puedo", ctx=None):
        ruta, fallo = pc_base.resolver(entrada, para, ctx or self.ctx)
        self.assertIsNone(ruta)
        self.assertEqual(fallo["estado"], estado, fallo["obs"])
        return fallo

    def assertSinRutasReales(self, texto):
        """Que en lo que va al alumno o al modelo no salga la ruta de verdad de la carpeta de las pruebas."""
        self.assertNotIn(self.base, str(texto))
        self.assertNotIn(RAIZ, str(texto))


# ================================================================ los dobles del escritorio (pc_ventanas y vista)
# El árbol de accesibilidad, el teclado, el ratón, la captura y el reloj de MENTIRA de las pruebas de pc_ventanas (y de
# las que lo usan, como las del puente). Se ponen con `mock.patch.object(pc_ventanas, "ESCRITORIO", EscritorioF())`.

LISTO = ("showing", "visible", "enabled", "sensitive")
_NUMERO = iter(range(1, 10 ** 9))


# ================================================================ los dobles

class NodoF:
    """Un elemento de accesibilidad de mentira, con la misma cara que pc_ventanas._NodoReal."""

    def __init__(self, papel, nombre="", hijos=(), estados=LISTO, acciones=(), texto=None, editable=False,
                 seleccion=False, valor=None, caja=None, al_accion=None, acepta_texto=True, pid=0, toolkit="gtk",
                 ifs=None, desc="", etiquetas=(), enfoca=True, al_espacio=None):
        self.papel_, self.nombre_ = papel, nombre
        self.hijos = list(hijos)
        self.estados_ = set(estados)
        if editable:
            self.estados_.add("editable")
            texto = "" if texto is None else texto
        self.acciones_ = list(acciones)
        self.texto_ = texto
        self.editable, self.seleccion, self.valor_, self.caja_ = editable, seleccion, valor, caja
        self.al_accion, self.acepta_texto, self.pid_, self.toolkit_ = al_accion, acepta_texto, pid, toolkit
        self.ifs = None if ifs is None else frozenset(ifs)       # (las interfaces EXACTAS del volcado, si se dan)
        self.desc_, self.etiquetas_, self.enfoca, self.al_espacio = desc, list(etiquetas), enfoca, al_espacio
        self.sel_fn = None                                       # (lo que devuelve Selection: si no, los hijos «selected»)
        self.escena = None
        self.n = next(_NUMERO)
        self.elegidos = []
        self.pulsado = []                                        # (las acciones hechas en ESTE nodo)
        self.enfocado = False

    def papel(self):
        return self.papel_

    def nombre(self):
        return self.nombre_

    def estados(self):
        return frozenset(self.estados_)

    def interfaces(self):
        if self.ifs is not None:
            return self.ifs
        f = {"Component"}
        if self.acciones_:
            f.add("Action")
        if self.texto_ is not None:
            f.add("Text")
        if self.editable:
            f |= {"EditableText", "Text"}
        if self.seleccion:
            f.add("Selection")
        if self.valor_ is not None:
            f.add("Value")
        return frozenset(f)

    def n_hijos(self):
        return len(self.hijos)

    def hijo(self, i):
        return self.hijos[i] if 0 <= i < len(self.hijos) else None

    def acciones(self):
        return list(self.acciones_)

    def descripcion(self):
        return self.desc_

    def etiquetas(self):
        return list(self.etiquetas_)

    def seleccionados(self):
        if self.sel_fn is not None:
            return list(self.sel_fn())
        return [h for h in self.hijos if "selected" in h.estados_]

    def accion(self, i):
        self.escena.hechas.append((self.nombre_, self.acciones_[i]))
        self.pulsado.append(self.acciones_[i])
        if self.al_accion:
            self.al_accion(self)
        return True

    def n_letras(self):
        return len(self.texto_ or "")

    def texto(self, desde, hasta):
        return (self.texto_ or "")[desde:hasta]

    def valor(self):
        return self.valor_

    def poner_texto(self, s):
        self.escena.hechas.append((self.nombre_, "poner_texto"))
        if self.acepta_texto:
            self.texto_ = s
        return self.acepta_texto

    def insertar(self, pos, s):
        self.escena.hechas.append((self.nombre_, "insertar"))
        if self.acepta_texto:
            self.texto_ = self.texto_[:pos] + s + self.texto_[pos:]
        return self.acepta_texto

    def elegir_hijo(self, i):
        self.escena.hechas.append((self.nombre_, f"elegir {i}"))
        self.elegidos.append(i)
        for k, h in enumerate(self.hijos):           # (como en GTK: la elegida queda «selected» y las demás no)
            if "selectable" in h.estados_ or k == i:
                h.estados_.discard("selected")
        if 0 <= i < len(self.hijos):
            self.hijos[i].estados_.add("selected")
        return True

    def enfocar(self):
        if not self.enfoca:                          # (GTK 4: Component.grab_focus falla, «atspi_error (1)»)
            return False
        self.escena.poner_foco(self)
        return True

    def caja(self):
        return self.caja_

    def pid(self):
        return self.pid_

    def toolkit(self):
        return self.toolkit_

    def clave(self):
        return f"/obj/{self.n}"


TAB, ESPACIO = 0xff09, 0x20


class ManosF:
    """Teclado y ratón de mentira: apuntan todo. `al_letra(n)` se llama tras cada letra."""

    raton = True

    def __init__(self, escena):
        self.escena = escena
        self.letras, self.combos, self.clics = [], [], []
        self.al_letra = None

    def combinacion(self, mods, tecla):
        self.combos.append((tuple(mods), tecla))
        f = self.escena.foco
        if f is not None and tecla == ord("a") and mods and f.editable:
            self.escena.seleccion_todo = True
        if tecla == TAB and not mods and f is not None and f.editable and "multi-line" in f.estados_:
            f.texto_ += "\t"                         # (Tab a secas en un campo de varias líneas escribe un tabulador)
        elif tecla == TAB:
            self.escena.tab()
        elif tecla == ESPACIO and not mods and f is not None:
            if f.al_espacio is not None:
                f.al_espacio(f)
            elif not f.acciones_ and ("checkable" in f.estados_ or f.papel_ in ("check box", "radio button")):
                f.estados_ ^= {"checked"}
            elif f.al_accion is not None:
                f.al_accion(f)

    def letra(self, ch):
        self.letras.append(ch)
        f = self.escena.foco
        if f is not None and f.editable:
            if self.escena.seleccion_todo:
                f.texto_, self.escena.seleccion_todo = "", False
            f.texto_ += ch
        if self.al_letra:
            self.al_letra(len(self.letras))

    def clic(self, x, y):
        self.clics.append((x, y))


class CapturaF:
    """La captura de mentira: el lector de respaldo (`leer`) y, para «mirar» (vista), `foto`, `encima` y
    `huella_vista`. La foto es FINGIDA: una imagen generada aquí, del tamaño de la caja pedida (nunca la pantalla).
    `cajas`: lo que «lee» el lector (también los textos de la foto). `foto`: None (la imagen de siempre), False (no
    sale foto), una imagen PIL o una función caja -> imagen PIL. `encima`: lo que tapa la ventana ([] nada; None «no
    se sabe»). `huella`: None (la de la imagen de siempre), un número o una función caja -> número. `iconos`: cajas de
    iconos que «encuentra». Apunta las cajas pedidas en `fotos` y las ventanas miradas en `encimas`."""

    def __init__(self, cajas, foto=None, encima=(), huella=None, iconos=()):
        self.cajas, self.veces = cajas, 0
        self.foto_, self.huella, self.iconos = foto, huella, list(iconos)
        self.encima_ = encima if (encima is None or callable(encima)) else list(encima)
        self.fotos, self.encimas, self.huellas = [], [], []

    def leer(self, caja):
        self.veces += 1
        return [dict(c) for c in self.cajas]

    def imagen(self, caja):
        """La imagen fingida de esa caja: fondo claro y un trozo oscuro (siempre la misma para la misma caja)."""
        from PIL import Image, ImageDraw
        x, y, w, h = (int(c) for c in caja)
        if callable(self.foto_):
            return self.foto_(caja)
        if self.foto_ is not None and self.foto_ is not False:
            return self.foto_.copy()
        img = Image.new("RGB", (w, h), (235, 235, 235))
        ImageDraw.Draw(img).rectangle((0, 0, max(1, w // 3), max(1, h // 2)), fill=(30, 30, 60))
        return img

    def foto(self, caja):
        import io
        self.fotos.append(tuple(caja))
        if self.foto_ is False:
            return None
        img = self.imagen(caja)
        buf = io.BytesIO()
        img.save(buf, "PNG")
        img.close()
        return {"png": buf.getvalue(), "caja": tuple(int(c) for c in caja), "textos": [dict(c) for c in self.cajas],
                "iconos": [tuple(i) for i in self.iconos]}

    def encima(self, v):
        self.encimas.append(v.get("clave"))
        if callable(self.encima_):                      # (una función v -> lista | None: cambia con cada llamada)
            r = self.encima_(v)
            return None if r is None else list(r)
        return None if self.encima_ is None else list(self.encima_)

    def huella_foto(self, caja):
        """La huella (la de pc_ventanas) de la imagen fingida de esa caja."""
        import pc_ventanas
        img = self.imagen(caja)
        try:
            return pc_ventanas._ahash(img)
        finally:
            img.close()

    def huella_vista(self, caja):
        self.huellas.append(tuple(caja))
        if self.huella is None:
            return self.huella_foto(caja)
        return self.huella(caja) if callable(self.huella) else self.huella


class EscritorioF:
    """El escritorio de mentira: aplicaciones, procesos, reloj, teclado, ratón, lector y programas instalados."""

    def __init__(self, captura_=None):
        self.apps_ = []
        self.procesos = {1000: {"exe": "/usr/bin/python3", "linea": ["python3", "server.py"], "padre": 999},
                         999: {"exe": "/usr/bin/python3", "linea": ["python3", "ventana.py"], "padre": 1}}
        self.t = 0.0
        self.tic = 0.0
        self.hechas = []
        self.foco = None
        self.seleccion_todo = False
        self.manos_ = None
        self.captura_ = captura_
        self.mutter_ = False
        self.al_dormir = []
        self.programas_ = {}
        self.sueltos = 0

    # -- montar
    def app(self, nombre, pid, exe, ventanas, toolkit="gtk", linea=None, padre=1):
        a = NodoF("application", nombre, ventanas, pid=pid, toolkit=toolkit)
        self.apps_.append(a)
        self.procesos[pid] = {"exe": exe, "linea": linea or [exe], "padre": padre}
        self._atar(a)
        return a

    def _atar(self, n):
        n.escena = self
        for h in n.hijos:
            self._atar(h)

    def atar(self, n):
        self._atar(n)
        return n

    # -- el foco del teclado (estado «focused», como lo da la accesibilidad de verdad)
    def _todos(self, n):
        yield n
        for h in n.hijos:
            yield from self._todos(h)

    def poner_foco(self, nodo):
        for a in self.apps_:
            for x in self._todos(a):
                x.estados_.discard("focused")
        if nodo is not None:
            nodo.estados_.add("focused")
        self.foco = nodo

    def delante(self):
        for a in self.apps_:
            for w in a.hijos:
                if "active" in w.estados_:
                    return w
        return None

    def orden_tab(self, ventana):
        out = []

        def ir(x):
            if "showing" not in x.estados_ and x is not ventana:
                return
            if "focusable" in x.estados_ and x.estados_ & {"sensitive", "enabled"}:
                out.append(x)
                if x.papel_ in ("push button", "toggle button", "check box", "radio button", "text", "entry",
                                "password text", "list item"):
                    return
            for h in x.hijos:
                ir(h)
        ir(ventana)
        return [x for x in out if not self.fuera_de_tab(x)]

    def fuera_de_tab(self, x):
        return getattr(x, "sin_tab", False)

    def tab(self):
        w = self.delante()
        if w is None:
            return
        orden = self.orden_tab(w)
        if not orden:
            return
        k = orden.index(self.foco) if self.foco in orden else -1
        self.poner_foco(orden[(k + 1) % len(orden)])

    # -- la cara de pc_ventanas._EscritorioReal
    def reloj(self):
        self.t += self.tic
        return self.t

    def dormir(self, s):
        self.t += s
        for f in list(self.al_dormir):
            f(self)

    def a11y(self):
        return self

    def apps(self):
        return list(self.apps_)

    def exe(self, pid):
        return self.procesos.get(pid, {}).get("exe", "")

    def linea(self, pid):
        return list(self.procesos.get(pid, {}).get("linea", []))

    def padre(self, pid):
        return self.procesos.get(pid, {}).get("padre", 0)

    def yo(self):
        return 1000

    def buscar_programa(self, nombre, idioma):
        e = self.programas_.get(nombre.lower())
        return (dict(e), []) if e else (None, ["Editor X"])

    def mutter(self):
        return self.mutter_

    def manos(self):
        return self.manos_

    def captura(self):
        return self.captura_

    def soltar(self):
        self.sueltos += 1


_FOTOS_FALSAS = iter(range(1, 10 ** 9))


def foto_falsa(app_id="org.ejemplo.Dibujo", app="Dibujo", motor="gemini", ventana="v1", marcas=None, lado=64, datos=None):
    """(vista) Una pc_base.FotoVentana DE VERDAD sobre un JPEG fingido (generado aquí, con un dibujo que cambia en cada
    llamada), o sobre `datos`. Para probar a quien recibe la foto sin hacer ninguna foto de la pantalla."""
    if datos is None:
        import io
        from PIL import Image, ImageDraw
        k = next(_FOTOS_FALSAS)
        img = Image.new("RGB", (lado, lado), ((k * 37) % 256, (k * 91) % 256, (k * 53) % 256))
        ImageDraw.Draw(img).rectangle((k % (lado // 2), 0, lado // 2 + k % (lado // 2), lado // 3), fill=(250, 212, 0))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=80)
        img.close()
        datos = buf.getvalue()
    if marcas is None:
        marcas = ({"n": 1, "ref": "e1", "texto": "botón «Guardar»"}, {"n": 2, "ref": "e2", "texto": "icono sin nombre"})
    return pc_base.FotoVentana(datos, app_id=app_id, app=app, motor=motor, ventana=ventana, marcas=tuple(marcas))


@contextlib.contextmanager
def host_falso(sesion_abierta=True):
    """(vista) Un módulo `host` de MENTIRA en sys.modules, con la pantalla compartida (`_session` abierta) por otra
    parte de la app (o no, con `sesion_abierta=False`). Nada de él toca el escritorio."""
    import types
    falso = types.ModuleType("host")
    falso._session = object() if sesion_abierta else None
    falso.session = lambda: (_ for _ in ()).throw(pc_base.PruebaTocaOrdenador("host falso: session()"))
    with mock.patch.dict(sys.modules, {"host": falso}):
        yield falso
