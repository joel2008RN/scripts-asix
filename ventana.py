"""La ventana propia de Scripts ASIX: arranca (o aprovecha) el servidor local y enseña la página sin barra de navegador.

    /usr/bin/python3 ventana.py          # lo hace abrir.sh, y el lanzador del menú llama a abrir.sh

Va con el Python DEL SISTEMA porque es el que trae GTK 3 + WebKit2 (la ventana nativa); el del .venv no lo tiene. Por eso
aquí solo hay biblioteca estándar y `gi`, y con el servidor se habla por HTTP, como la página (nunca se importa server.py).

Tres maneras, de mejor a peor:
  A. GTK 3 + WebKit2 4.1: ventana nativa con su título y su icono. Al cerrarla se apaga el servidor.
  B. Google Chrome o Chromium en modo aplicación (--app=), con un perfil propio. Al cerrarlo se apaga el servidor; si
     algo trabaja, no se corta (no hay cómo preguntar): se avisa de verdad de lo que pasará (ver `al_cerrar_chrome`).
  C. Una pestaña del navegador de siempre (xdg-open). El servidor se apaga solo: la página avisa al cerrarse
     (/api/adios) y el vigilante del servidor lo cierra cuando lleva un rato sin nadie.

Para probar a mano una manera concreta: SCRIPTS_ASIX_VENTANA=webkit|chrome|navegador ./abrir.sh
"""
import fcntl
import hashlib
import html
import http.client
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

APP = Path(__file__).resolve().parent
ICONO = APP / "web" / "icono.svg"
NOMBRE = "scripts-asix"            # prgname, clase de la ventana y StartupWMClass del lanzador: los tres iguales
TITULO = "Scripts ASIX"            # hasta que la página ponga el suyo (lo pone app.js)
NAVEGADORES = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")
ANCHO, ALTO = 1360, 860
MIN_ANCHO, MIN_ALTO = 900, 600
ESPERA_SERVIDOR = 8.0              # segundos que se espera a que conteste un servidor recién lanzado
ESPERA_APAGADO = 5.0               # tras /api/apagar, lo que se le deja para cerrarse solo antes de terminarlo a la fuerza
CHROME_PRESTADO = 3.0              # si Chrome sale antes de esto, la ventana se la ha quedado otro Chrome que ya estaba abierto

AVISO_BREVE = 4                    # segundos que dura el aviso «ya está abierto» (se cierra solo)
AVISO_LARGO = 8                    # los avisos que no piden nada pero conviene leer
TOPE_EVENTOS = 500                 # como mucho, vueltas para vaciar los eventos pendientes de GTK (nunca un bucle sin fin)

YA_ABIERTO = "Scripts ASIX ya está abierto."
SIN_SERVIDOR = "El servidor no responde. Cierra y vuelve a abrir."      # la app dejó de contestar con la ventana abierta
SIN_VENV = "Falta instalar la aplicación: abre una terminal en su carpeta y ejecuta  bash instalar.sh"
SIN_ARRANCAR = "La aplicación no ha podido arrancar."
SIN_MENSAJE = "No ha dejado ningún mensaje. Vuelve a ejecutar  bash instalar.sh  en la carpeta de la aplicación."
PUERTO_AJENO = ("El puerto {p} lo usa otro programa, y ahí no puede abrirse Scripts ASIX. Cierra ese programa, o abre la "
                "aplicación en otro puerto desde una terminal en su carpeta:  SCRIPTS_ASIX_PORT={otro} ./abrir.sh")
VERSION_VIEJA = ("Sigue abierta una versión anterior de Scripts ASIX. Cierra su ventana o su pestaña (si tiene una práctica "
                 "en marcha, espera a que acabe) y vuelve a abrir dentro de unos minutos.")
CHROME_ROTO = "Google Chrome no ha podido abrirse: abro Scripts ASIX en tu navegador."
# Al cerrarse Chrome con algo en marcha (APP-1, N1). Cuánto espera el servidor a un alumno que no está lo dice el propio
# servidor («espera_alumno» de /api/ocupado), pero su vigilante solo para lo que él ve que espera: la ventana solo cuenta
# con ese tope cuando el servidor dice que lo ve (ver `Servidor.trabajo`). Nunca promete algo que no va a pasar (P4).
AVISO_CIERRE = 60                  # esos avisos se leen con calma (se cierran al aceptar; si no, a los 60 s)
ID_CONVERSACION = re.compile(r"[a-f0-9]{12}")       # la forma de los ids de conversación (la misma que conversaciones.ID)
PIDE = {"práctica": "que contestes una pregunta o hagas un paso que te toca a ti",
        "tarea": "que contestes una pregunta, hagas un paso que te toca a ti o pulses «Empezar»",
        "empezar": "que pulses «Empezar»"}
SIGUE_EN_MARCHA = "La {que} sigue en marcha aunque hayas cerrado la ventana. Para verla, vuelve a abrir Scripts ASIX."
SI_PIDE_ALGO = "Si necesita {pide} y no vuelves en {tiempo}, se parará sola. Cuando acabe, la aplicación se cerrará sola."
SI_PIDE_ALGO_SIN_TOPE = ("Si acaba sin necesitarte, la aplicación se cerrará sola. Si necesita {pide}, sin ti no puede "
                         "seguir: vuelve a abrirla para hacerlo.")
TE_ESPERA = ("La {que} está esperando a {pide}: sin ti no puede seguir. Vuelve a abrir Scripts ASIX para seguir. Si no "
             "vuelves en {tiempo}, se parará sola y la aplicación se cerrará; lo hecho hasta ahí queda guardado.")
PARADA_AL_CERRAR = ("La {que} te estaba esperando y, con la ventana cerrada, no podía seguir: la he parado y he cerrado la "
                    "aplicación. Lo hecho hasta ahí queda guardado: vuelve a abrir Scripts ASIX y sigue desde ese paso.")
PARADA_EMPEZAR = ("La tarea estaba esperando a que pulsaras «Empezar» y, con la ventana cerrada, no podía seguir: la he "
                  "parado sin empezar y he cerrado la aplicación. Lo hecho hasta ahí queda guardado: vuelve a abrir "
                  "Scripts ASIX y en el Asistente verás dónde se quedó.")
# (C1) Con dos cosas a la vez («tambien» de /api/ocupado): lo que espera se para solo, pero la aplicación sigue abierta
# hasta que acabe la otra. Que el aviso no prometa que se cerrará antes.
TE_ESPERA_Y = ("La {que} está esperando a {pide}: sin ti no puede seguir. Vuelve a abrir Scripts ASIX para seguir. Si no "
               "vuelves en {tiempo}, se parará sola; lo hecho hasta ahí queda guardado. Además sigue en marcha la {otra}: "
               "la aplicación no se cerrará hasta que acabe.")
TAMBIEN_SIGUE = "Además sigue en marcha la {otra}: la aplicación no se cerrará hasta que acabe."
TAMBIEN_PARADA = "También he parado la {otra}."
CERRAR_TITULO = {"tarea": "Hay una tarea en marcha", "práctica": "Hay una práctica en marcha",
                 "instalación": "Se está instalando la IA integrada", "quitar": "Se está quitando la IA integrada"}
# «Quitar» la IA integrada también cuenta como «instalación» para el servidor (lo ocupado es lo mismo: no se apaga a
# mitad), pero al alumno no se le dice que se instala algo que se está borrando. La ventana lo distingue mirando la fase
# de la IA integrada («quitando»); un servidor que ya mande «quitar» en «que» también vale.
NOMBRE_COSA = {"instalación": "instalación", "quitar": "retirada de la IA integrada"}
# Si se cierra Chrome a mitad de la instalación de la IA integrada: no espera nada del alumno, así que no se le habla de
# preguntas ni de «Empezar». El servidor no se apaga solo hasta que acaba (cuenta como ocupado).
INSTALACION_SIGUE = ("La instalación de la IA integrada sigue en marcha aunque hayas cerrado la ventana. Para verla, vuelve "
                     "a abrir Scripts ASIX. Cuando acabe, la aplicación se cerrará sola.")
QUITAR_SIGUE = ("La IA integrada se sigue quitando aunque hayas cerrado la ventana. Cuando acabe, la aplicación se cerrará "
                "sola.")
CERRAR_TEXTO = "Si cierras ahora, se para."
SEGUIR, PARAR = "Seguir aquí", "Parar y cerrar"


# ------------------------------------------------------------------ rutas (se leen en cada uso: así testkit las cambia)

def datos():
    """Carpeta de datos de la app. Se lee en cada uso, nunca en una constante: un guion que importe este módulo antes
    que testkit no debe tocar los datos del alumno."""
    return Path(os.environ.get("SCRIPTS_ASIX_DATA", Path.home() / ".local/share/scripts-asix"))


def puerto():
    try:
        return int(os.environ.get("SCRIPTS_ASIX_PORT", "8765"))
    except ValueError:
        return 8765


def direccion(p=None):
    return f"http://127.0.0.1:{p or puerto()}/"


def registro_servidor():
    """Donde va lo que dice el servidor que lanza la ventana (se rehace en cada arranque): si no arranca, ahí está el porqué."""
    return datos() / "servidor.log"


def huella(carpeta=None):
    """Huella del código de la app: sha256 de los `*.py` de su carpeta (sin los de pruebas, que el servidor no carga), por
    nombre y contenido, en orden. server.py calcula la misma al arrancar y la da en /api/ocupado («huella»): si no
    coincide con la de los archivos de ahora, ese servidor es de una versión anterior (se actualizó con él en marcha)."""
    h = hashlib.sha256()
    for ruta in sorted(Path(carpeta or APP).glob("*.py")):
        if ruta.name.startswith("test"):
            continue
        h.update(ruta.name.encode("utf-8") + b"\0" + ruta.read_bytes() + b"\0")
    return h.hexdigest()[:16]


def puerto_ocupado(p, espera=0.5):
    """¿Hay algo escuchando en 127.0.0.1:p? (conteste o no por HTTP)."""
    try:
        with socket.create_connection(("127.0.0.1", p), timeout=espera):
            return True
    except OSError:
        return False


# ------------------------------------------------------------------ una sola copia

def cerrojo(modo=""):
    """Coge `DATA/ventana.lock` con flock. Devuelve el archivo abierto (hay que guardarlo mientras dure la ventana: al
    cerrarse el proceso, el sistema suelta el cerrojo solo, aunque se cuelgue) o None si otra copia ya lo tiene.
    Quien lo coge escribe dentro «<pid> <modo>», para que una segunda copia pueda pedirle que se ponga delante."""
    carpeta = datos()
    carpeta.mkdir(parents=True, exist_ok=True)
    f = open(carpeta / "ventana.lock", "a+")
    try:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    # antes de decir nuestro pid: un SIGUSR1 («ponte delante») no debe matarnos nunca, ni antes de tener ventana
    signal.signal(signal.SIGUSR1, signal.SIG_IGN)
    f.seek(0)
    f.truncate()
    f.write(f"{os.getpid()} {modo}\n")
    f.flush()
    return f


def dueno_del_cerrojo(ruta=None, locks="/proc/locks"):
    """(pid, modo) de la copia que tiene el cerrojo, o None. El pid escrito solo vale si el sistema confirma (en
    /proc/locks) que ese proceso tiene de verdad el cerrojo de ese archivo: así nunca se avisa a un proceso ajeno."""
    ruta = Path(ruta or datos() / "ventana.lock")
    try:
        partes = ruta.read_text(encoding="utf-8").split()
        pid, modo = int(partes[0]), (partes[1] if len(partes) > 1 else "")
        inodo = ruta.stat().st_ino
        tabla = Path(locks).read_text(encoding="utf-8")
    except (OSError, ValueError, IndexError):
        return None
    for linea in tabla.splitlines():
        c = linea.split()
        # «1: FLOCK  ADVISORY  WRITE 4242 fd:01:1311254 0 EOF»
        if len(c) >= 6 and c[1] == "FLOCK" and c[4] == str(pid) and c[5].rsplit(":", 1)[-1] == str(inodo):
            return pid, modo
    return None


def traer_delante(dueno=dueno_del_cerrojo, matar=os.kill, correr=subprocess.run, which=shutil.which):
    """La segunda copia intenta poner delante la ventana que ya está abierta. Con la ventana propia se lo pide al primer
    proceso (SIGUSR1 → present()); con Chrome, wmctrl por la clase de la ventana. En Wayland puede que el escritorio no
    deje: entonces queda solo el aviso. Nunca falla."""
    quien = dueno()
    if not quien:
        return False
    pid, modo = quien
    try:
        if modo == "webkit":
            matar(pid, signal.SIGUSR1)
            return True
        if modo == "chrome" and which("wmctrl"):
            correr(["wmctrl", "-x", "-a", NOMBRE], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=3)
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    return False


# ------------------------------------------------------------------ el servidor, por HTTP

class Servidor:
    """El servidor de Scripts ASIX visto desde fuera: arrancarlo o adoptarlo, preguntar si trabaja y apagarlo.
    Las peticiones a /api/ llevan X-Token y ningún Origin (así las acepta `allowed()` del servidor)."""

    def __init__(self, p=None, reloj=time.monotonic, dormir=time.sleep):
        self.puerto = p or puerto()
        self.reloj, self.dormir = reloj, dormir
        self.token = ""
        self.proc = None            # solo si lo hemos lanzado nosotros: uno adoptado no se mata, se le pide que se apague

    def _peticion(self, metodo, ruta, cuerpo=None, cabeceras=None, espera=3.0):
        """(estado, bytes) o (0, b"") si no contesta. Nunca lanza: quien llama decide qué hacer sin servidor."""
        conn = http.client.HTTPConnection("127.0.0.1", self.puerto, timeout=espera)
        try:
            datos_ = None if cuerpo is None else json.dumps(cuerpo).encode("utf-8")
            h = dict(cabeceras or {})
            if datos_ is not None:
                h["Content-Type"] = "application/json"
            conn.request(metodo, ruta, body=datos_, headers=h)
            r = conn.getresponse()
            return r.status, r.read()
        except (OSError, http.client.HTTPException):
            return 0, b""
        finally:
            conn.close()

    def portada(self):
        """(estado, html) de GET /: (200, html) si es una web; (404, …) si contesta otra cosa; (0, "") si nadie contesta."""
        estado, cuerpo = self._peticion("GET", "/", espera=1.0)
        return estado, cuerpo.decode("utf-8", "replace")

    def pagina(self):
        """El HTML de la portada, o None si no hay servidor."""
        estado, html_ = self.portada()
        return html_ if estado == 200 else None

    def leer_token(self, pagina):
        m = re.search(r'<meta\s+name="token"\s+content="([^"]+)"', pagina or "")
        self.token = m.group(1) if m else ""
        return self.token

    def _esperar_portada(self, proc=None):
        """Espera hasta ESPERA_SERVIDOR s a que alguien conteste en el puerto. Si `proc` (el que hemos lanzado) sale antes,
        se mira una última vez (otra copia pudo quedarse el puerto justo ahora) y se deja de esperar."""
        hasta = self.reloj() + ESPERA_SERVIDOR
        while self.reloj() < hasta:
            self.dormir(0.2)
            estado, html_ = self.portada()
            if estado:
                return estado, html_
            if proc is not None and proc.poll() is not None:
                self.proc = None
                return self.portada()
        return 0, ""

    def _matar_lanzado(self):
        if self.proc is not None:              # lanzado pero sin servir: no se deja colgado por ahí
            self.proc.kill()
            self.proc.wait()
            self.proc = None

    def _ajeno(self):
        self._matar_lanzado()
        return PUERTO_AJENO.format(p=self.puerto, otro=8770 if self.puerto != 8770 else 8771)

    def _no_arranca(self, log):
        """El texto para el alumno cuando el servidor no llega a arrancar: con lo último que dijo, que suele ser el porqué
        (una pieza de Python que falta, un archivo roto…), y dónde está entero."""
        try:
            lineas = [x.rstrip()[:200] for x in log.read_text(encoding="utf-8", errors="replace").splitlines() if x.strip()]
        except OSError:
            lineas = []
        if not lineas:
            return f"{SIN_ARRANCAR} {SIN_MENSAJE}"
        return f"{SIN_ARRANCAR} Lo último que ha dicho:\n\n" + "\n".join(lineas[-8:]) + f"\n\n(Entero, en {log})"

    def arrancar(self, _reintento=False):
        """Adopta el servidor si ya contesta; si no, lo lanza con el Python del .venv y espera hasta ESPERA_SERVIDOR s.
        Devuelve "" si ya está listo, o el texto que hay que enseñar al alumno si no se ha podido."""
        estado, pagina = self.portada()
        if estado == 0 and puerto_ocupado(self.puerto):
            # alguien tiene el puerto pero aún no contesta (¿la app arrancando?): se le da el mismo margen
            estado, pagina = self._esperar_portada()
            if estado == 0:
                return self._ajeno()
        if estado == 0:
            python = APP / ".venv" / "bin" / "python"
            if not python.exists():
                return SIN_VENV
            log = registro_servidor()
            log.parent.mkdir(parents=True, exist_ok=True)
            # sesión propia: un Ctrl+C en la terminal llega solo a la ventana, que apaga el servidor con orden.
            # Lo que diga el servidor va a su registro (antes se perdía): si no arranca, se enseña.
            with open(log, "wb") as salida:
                self.proc = subprocess.Popen([str(python), str(APP / "server.py")], cwd=str(APP), stdin=subprocess.DEVNULL,
                                             stdout=salida, stderr=subprocess.STDOUT, start_new_session=True)
            estado, pagina = self._esperar_portada(self.proc)
            if estado == 0:
                if self.proc is None and puerto_ocupado(self.puerto):
                    return self._ajeno()          # salió porque el puerto lo tiene otro que no contesta
                self._matar_lanzado()
                return self._no_arranca(log)
        if estado != 200 or not self.leer_token(pagina):
            return self._ajeno()                  # contesta una web, pero no es Scripts ASIX
        if self.proc is None:
            return self._comprobar_version(_reintento)
        return ""

    def _comprobar_version(self, reintento):
        """Un servidor adoptado tiene que ser de esta versión. Si es de una anterior (se actualizó con él en marcha): si no
        trabaja, se le pide que se apague y se lanza el nuevo; si no se deja, se le dice al alumno (nunca se adopta)."""
        estado, cuerpo = self._peticion("GET", "/api/ocupado", cabeceras={"X-Token": self.token})
        if estado == 200:
            try:
                info = json.loads(cuerpo.decode("utf-8"))
            except ValueError:
                info = {}
            suya = info.get("huella") if isinstance(info, dict) else None
            if not suya or suya == huella():
                return ""                        # sin huella: aún no la da (versión de transición), se acepta
            ocupado = bool(info.get("ocupado"))
        elif estado == 404:
            ocupado = None                       # anterior a /api/ocupado: no sabemos si trabaja ni se le puede apagar
        else:
            return ""
        if ocupado is False and not reintento:
            self.api("POST", "/api/apagar", {})
            hasta = self.reloj() + ESPERA_APAGADO
            while self.reloj() < hasta and puerto_ocupado(self.puerto):
                self.dormir(0.2)
            if not puerto_ocupado(self.puerto):
                self.token = ""
                return self.arrancar(_reintento=True)
        self.token = ""
        return VERSION_VIEJA

    def api(self, metodo, ruta, cuerpo=None):
        """Llama a una ruta /api/ con el testigo. Devuelve el JSON (dict) o None."""
        estado, cuerpo_ = self._peticion(metodo, ruta, cuerpo, {"X-Token": self.token})
        if estado != 200:
            return None
        try:
            return json.loads(cuerpo_.decode("utf-8"))
        except ValueError:
            return None

    def _ocupado_json(self):
        r = self.api("GET", "/api/ocupado")
        return r if isinstance(r, dict) else {}

    @staticmethod
    def _que(r):
        if not r.get("ocupado"):
            return ""
        return r.get("que") if r.get("que") in CERRAR_TITULO else "tarea"

    def _afinar(self, cosa):
        """«instalación» o «quitar»: el servidor llama «instalación» a las dos (instalar y quitar la IA integrada son lo
        mismo para él: algo que no se debe cortar). Si la IA integrada está en la fase «quitando», es «quitar»: así el
        diálogo y el aviso no dicen «se está instalando» de algo que se está borrando. Si no contesta, se queda como estaba."""
        if cosa != "instalación":
            return cosa
        il = self.api("GET", "/api/asistente/ia_local")
        return "quitar" if isinstance(il, dict) and il.get("fase") == "quitando" else cosa

    def ocupado(self):
        """"tarea", "práctica", "instalación", "quitar" o "" (también "" si el servidor no contesta o es uno viejo sin esa
        ruta)."""
        return self._afinar(self._que(self._ocupado_json()))

    def trabajo(self):
        """Lo que hace el servidor, para decidir al cerrarse Chrome: {"que": "tarea"|"práctica"|"", "esperando": bool,
        "espera_alumno": segundos o None, "empezar": True|False|None} y, si hay más cosas en marcha a la vez, "tambien"
        (C1: la lista de las demás, para no prometer que la aplicación se cerrará antes de que acaben).
        - «esperando»: lo que está en marcha espera ahora al alumno (una pregunta, un paso que le toca, «Empezar»). Lo dice
          el servidor («esperando»); si no lo dice, se mira la práctica en /api/run (status «waiting»). Una tarea que
          espera el clic en «Empezar» espera al alumno aunque el servidor no lo vea.
        - «empezar»: solo con una tarea. True si espera ahora el clic en «Empezar» (lo mira la propia ventana: ver
          `_espera_empezar`), False si no, None si no se ha podido saber. Si el servidor vigila en vivo lo que espera el
          Asistente («vigila_tarea») y dice que no espera nada, manda lo que dice él.
        - «espera_alumno»: cuánto le esperará el servidor, con la ventana cerrada, antes de pararlo y cerrarse, SOLO si de
          verdad lo va a hacer en este caso; si no, None (P4). El servidor da su tope en «espera_alumno», pero su
          vigilante solo para lo que él ve que espera al alumno. Por eso:
            · si ya espera, el tope vale solo si el propio servidor dice «esperando»: true (si no, nadie lo pararía: una
              tarea en «Empezar» con un servidor que no mira esa espera esperaría para siempre);
            · si aún trabaja, vale para una práctica (sus esperas, el servidor las ve todas: «waiting»); para una tarea,
              solo si el servidor dice que también ve los clics que espera el Asistente («vigila_tarea»: true). Si no, una
              tarea que más tarde espere «Empezar» tampoco la pararía nadie."""
        r = self._ocupado_json()
        que = self._afinar(self._que(r))
        if not que:
            return {"que": "", "esperando": False, "espera_alumno": None, "empezar": False}
        tambien = r.get("tambien") if isinstance(r.get("tambien"), list) else []
        tambien = [self._afinar(c) for c in dict.fromkeys(tambien) if c in CERRAR_TITULO]
        tambien = [c for c in dict.fromkeys(tambien) if c != que]                              # (C1: lo demás en marcha)
        dice = r.get("esperando") if isinstance(r.get("esperando"), bool) else None
        tope = r.get("espera_alumno")
        if isinstance(tope, bool) or not isinstance(tope, (int, float)) or not 0 < tope < 10 ** 6:
            tope = None
        empezar = self._espera_empezar() if que == "tarea" else False
        if empezar is True and dice is False and r.get("vigila_tarea") is True:
            empezar = None          # el servidor mira esas esperas en vivo y dice que no espera: lo del disco no manda
        if dice is None:
            run = self.api("GET", "/api/run")
            esperando = isinstance(run, dict) and run.get("status") == "waiting"
        else:
            esperando = dice
        esperando = esperando or empezar is True
        if esperando:
            vale = dice is True
        else:
            vale = dice is False and (que == "práctica" or r.get("vigila_tarea") is True)
        return {"que": que, "esperando": esperando, "espera_alumno": tope if vale else None, "empezar": empezar,
                **({"tambien": tambien} if tambien else {})}

    def _espera_empezar(self):
        """¿La tarea en marcha espera ahora el clic del alumno en «Empezar»? Es la cuenta atrás en modo «clic» (el ajuste
        «esperar a que pulse Empezar», el código de un modelo pequeño o el que abrió en «Código»): sin ese clic no sigue
        nunca. Se mira como la página: /api/asistente/estado dice qué conversación y qué tarea trabajan, y en esa
        conversación su evento «cuenta-<tarea>» está en modo «clic» y «contando», y es lo último que se ha guardado.
        True / False, o None si no se ha podido saber (un servidor que no contesta esas rutas, datos raros o algo
        guardado después de esa cuenta)."""
        estado = self.api("GET", "/api/asistente/estado")
        oc = estado.get("ocupado") if isinstance(estado, dict) else None
        if not isinstance(oc, dict):
            return None
        conv, tarea = oc.get("conv"), oc.get("tarea")
        conv_bueno = isinstance(conv, str) and bool(ID_CONVERSACION.fullmatch(conv))
        if conv is None or (conv_bueno and tarea is None):
            return False            # sin turno, o un turno sin tarea (una charla): no hay cuenta atrás que esperar
        if not conv_bueno or not isinstance(tarea, str) or not tarea:
            return None             # datos raros: no se sabe (y un id con mala forma ni se pide: va en la dirección)
        r = self.api("GET", f"/api/asistente/conversacion?id={conv}")
        datos_ = r.get("conv") if isinstance(r, dict) else None
        mensajes = datos_.get("mensajes") if isinstance(datos_, dict) else None
        if not isinstance(mensajes, list) or not all(isinstance(m, dict) for m in mensajes):
            return None             # una conversación que no tiene la forma de siempre: no se sabe (nunca «no espera»)
        cuenta = next((m for m in mensajes if m.get("id") == f"cuenta-{tarea}"), None)
        if not (isinstance(cuenta, dict) and cuenta.get("tipo") == "cuenta" and cuenta.get("modo") == "clic"
                and cuenta.get("estado") == "contando"):
            return False
        # Mientras espera el clic, el turno está parado: su cuenta es lo último que se ha guardado en la conversación. Si
        # hay algo guardado después, puede ser una cuenta vieja de un turno que murió a medias (esas solo se cierran al
        # arrancar la aplicación) y el turno de ahora estar trabajando: no se sabe, y nunca se corta por eso.
        seq = cuenta.get("seq")
        if isinstance(seq, bool) or not isinstance(seq, int):
            return None
        if any(isinstance(m.get("seq"), int) and not isinstance(m.get("seq"), bool) and m["seq"] > seq for m in mensajes):
            return None
        return True

    def adios(self):
        self.api("POST", "/api/adios", {})

    def apagar(self):
        """Pide al servidor que pare lo que haga y se cierre; si lo lanzamos nosotros y a los 5 s sigue vivo, se le
        termina (y, si ni así, se mata). Un servidor adoptado solo recibe la petición."""
        self.api("POST", "/api/apagar", {})
        proc, self.proc = self.proc, None
        if proc is None:
            return
        try:
            proc.wait(timeout=ESPERA_APAGADO)
            return
        except subprocess.TimeoutExpired:
            proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


# ------------------------------------------------------------------ qué ventana se puede abrir

def cargar_webkit():
    """(Gtk, WebKit2, GLib, Gdk) si este Python tiene GTK 3 + WebKit2 (4.1, o 4.0 en sistemas algo más viejos) y hay
    pantalla; si no, None. Nunca abre nada: solo importa."""
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return None
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")           # sin esto gi podría traer el Gdk 4, que no casa con Gtk 3
        for version in ("4.1", "4.0"):
            try:
                gi.require_version("WebKit2", version)
                break
            except ValueError:
                continue
        else:
            return None
        # el nombre va ANTES de importar Gtk: al importarse, Gtk abre la pantalla y fija la clase de las ventanas
        from gi.repository import GLib
        GLib.set_prgname(NOMBRE)
        from gi.repository import Gdk, Gtk, WebKit2
    except (ImportError, ValueError, AttributeError, RuntimeError):     # RuntimeError: Gtk no pudo abrir la pantalla
        return None
    return Gtk, WebKit2, GLib, Gdk


def es_snap(ruta):
    """Chrome o Chromium de la tienda (snap) no pueden guardar el perfil en ~/.local/share (carpeta oculta): se descartan.
    En Ubuntu, /usr/bin/chromium-browser es a veces un guion que solo lanza el snap: también cuenta."""
    real = os.path.realpath(ruta)
    # /snap/bin/chromium → /usr/bin/snap → /usr/lib/snapd/snapd: el destino final delata al snap
    if ruta.startswith("/snap/") or real.startswith("/snap/") or os.path.basename(real) in ("snap", "snapd"):
        return True
    try:
        with open(real, "rb") as f:
            cabeza = f.read(4096)
    except OSError:
        return False
    return cabeza.startswith(b"#!") and b"/snap/" in cabeza


def buscar_chrome(which=shutil.which):
    for nombre in NAVEGADORES:
        ruta = which(nombre)
        if ruta and not es_snap(ruta):
            return ruta
    return None


def argumentos_chrome(ruta, url, carpeta_datos):
    return [ruta, f"--app={url}", f"--user-data-dir={Path(carpeta_datos) / 'navegador'}", f"--class={NOMBRE}",
            f"--window-size={ANCHO},{ALTO}", "--no-first-run", "--no-default-browser-check"]


def elegir(webkit=cargar_webkit, chrome=buscar_chrome):
    """("webkit", (Gtk, WebKit2, GLib, Gdk)) · ("chrome", ruta) · ("navegador", None). SCRIPTS_ASIX_VENTANA obliga a una
    (si esa no se puede, se sigue bajando por la lista, nunca se queda sin ventana)."""
    forzada = os.environ.get("SCRIPTS_ASIX_VENTANA", "").strip().lower()
    orden = {"chrome": ("chrome", "navegador"), "navegador": ("navegador",)}.get(forzada, ("webkit", "chrome", "navegador"))
    for modo in orden:
        if modo == "webkit":
            mods = webkit()
            if mods:
                return "webkit", mods
        elif modo == "chrome":
            ruta = chrome()
            if ruta:
                return "chrome", ruta
    return "navegador", None


# ------------------------------------------------------------------ A · GTK 3 + WebKit2

def permitida(uri, p):
    """La ventana solo navega por la propia app. Lo demás (un enlace de fuera, otra web) no se abre aquí."""
    if uri in ("about:blank", ""):
        return True
    return uri.startswith(f"http://127.0.0.1:{p}/") or uri.startswith(f"http://localhost:{p}/")


def pagina_de_error(texto):
    return ("<!DOCTYPE html><html lang=\"es\"><head><meta charset=\"utf-8\"><title>Scripts ASIX</title></head>"
            "<body style=\"font:16px system-ui,sans-serif;margin:3em;color:#14232a;background:#f3f6f7\">"
            f"<p>{html.escape(texto)}</p></body></html>")


class VentanaWebKit:
    """La ventana nativa. Recibe los módulos de `gi` ya cargados (así las pruebas le pasan unos de mentira)."""

    def __init__(self, servidor, Gtk, WebKit2, GLib, Gdk=None):
        self.servidor = servidor
        self.Gtk, self.WebKit2, self.GLib, self.Gdk = Gtk, WebKit2, GLib, Gdk
        self.cerrando = False
        self.ventana = self.vista = None

    def montar(self):
        Gtk, WebKit2, GLib = self.Gtk, self.WebKit2, self.GLib
        # antes de crear nada: así el escritorio asocia la ventana al lanzador (StartupWMClass y, en Wayland, app_id)
        GLib.set_prgname(NOMBRE)
        GLib.set_application_name(TITULO)
        if self.Gdk is not None and hasattr(self.Gdk, "set_program_class"):
            self.Gdk.set_program_class(NOMBRE)
        self.ventana = Gtk.Window(title=TITULO)
        self.ventana.set_default_size(ANCHO, ALTO)
        self.ventana.set_size_request(MIN_ANCHO, MIN_ALTO)
        try:
            self.ventana.set_icon_from_file(str(ICONO))
        except Exception:          # sin el lector de SVG del sistema: la ventana sale con el icono genérico, nada más
            pass
        self.vista = WebKit2.WebView()
        ajustes = self.vista.get_settings()
        ajustes.set_javascript_can_access_clipboard(True)          # «Copiar» de los bloques de código
        ajustes.set_javascript_can_open_windows_automatically(False)
        self.vista.connect("decide-policy", self.decidir)
        self.vista.connect("create", self.nueva_ventana)
        self.vista.connect("load-failed", self.fallo_al_cargar)
        self.vista.connect("notify::title", self.cambia_titulo)
        self.ventana.add(self.vista)
        self.ventana.connect("delete-event", self.al_cerrar_ventana)
        for senal in (signal.SIGTERM, signal.SIGINT):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, senal, self.al_recibir_senal)
        # una segunda copia (el alumno pulsa el icono otra vez) pide así que la ventana se ponga delante
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, self.presentar)
        self.vista.load_uri(direccion(self.servidor.puerto))
        self.ventana.show_all()
        return self

    def correr(self):
        self.Gtk.main()
        return 0

    # --- lo que pasa dentro de la ventana

    def decidir(self, vista, decision, tipo):
        """Navegar solo por la app; ninguna ventana nueva; descargas, ninguna (el Word se abre desde el servidor)."""
        T = self.WebKit2.PolicyDecisionType
        if tipo in (T.NAVIGATION_ACTION, T.NEW_WINDOW_ACTION):
            uri = decision.get_navigation_action().get_request().get_uri()
            if tipo == T.NEW_WINDOW_ACTION or not permitida(uri, self.servidor.puerto):
                decision.ignore()
                return True
            return False
        if tipo == T.RESPONSE and not decision.is_mime_type_supported():
            decision.ignore()
            return True
        return False

    def nueva_ventana(self, *_):
        return None                # WebKit no abre ninguna ventana si aquí no se le da una vista

    def fallo_al_cargar(self, vista, _evento, uri, error):
        """Si la propia app no carga (servidor caído), se dice en llano. Las navegaciones que corta `decidir` también
        llegan aquí como «cancelada»: esas no son un fallo."""
        if not permitida(uri, self.servidor.puerto) or self._es_cancelada(error):
            return False
        vista.load_alternate_html(pagina_de_error(SIN_SERVIDOR), uri, None)
        return True

    def _es_cancelada(self, error):
        # GLib.Error de pygobject trae el dominio como texto («WebKitNetworkError», «WebKitPolicyError») y el código
        W = self.WebKit2
        dominio, codigo = str(getattr(error, "domain", "")), getattr(error, "code", None)
        try:
            if "Network" in dominio and codigo == int(W.NetworkError.CANCELLED):
                return True
            return "Policy" in dominio and codigo == int(W.PolicyError.FRAME_LOAD_INTERRUPTED_BY_POLICY_CHANGE)
        except (AttributeError, TypeError, ValueError):
            return False

    def cambia_titulo(self, vista, _param):
        self.ventana.set_title(vista.get_title() or TITULO)

    def presentar(self, *_):
        if self.ventana is not None and not self.cerrando:
            self.ventana.present()
        return True                # la señal sigue atendida para la próxima vez

    # --- cerrar

    def preguntar(self, que):
        """Diálogo «Hay una tarea en marcha». True = parar y cerrar. Esc o cerrar el diálogo = seguir (lo seguro)."""
        Gtk = self.Gtk
        dialogo = Gtk.MessageDialog(transient_for=self.ventana, modal=True, message_type=Gtk.MessageType.WARNING,
                                    buttons=Gtk.ButtonsType.NONE, text=CERRAR_TITULO.get(que, CERRAR_TITULO["tarea"]))
        dialogo.format_secondary_text(CERRAR_TEXTO)
        dialogo.add_button(SEGUIR, 1)
        dialogo.add_button(PARAR, 2)
        dialogo.set_default_response(1)
        respuesta = dialogo.run()
        dialogo.destroy()
        return respuesta == 2

    def cerrar(self, preguntar=True):
        """Al cerrar: si hay trabajo en marcha, se pregunta; luego se apaga el servidor y se sale."""
        if self.cerrando:
            return
        if preguntar:
            que = self.servidor.ocupado()
            if que and not self.preguntar(que):
                return
        self.cerrando = True
        if self.ventana is not None:
            self.ventana.hide()
            vaciar_eventos(self.Gtk)                 # que la ventana desaparezca ya, sin esperar al apagado
        self.servidor.apagar()
        self.Gtk.main_quit()

    def al_cerrar_ventana(self, *_):
        self.cerrar(preguntar=True)
        return True                # la ventana la quita cerrar(); si el alumno dice «Seguir aquí», se queda

    def al_recibir_senal(self, *_):
        # una señal (apagar el PC, Ctrl+C en la terminal) no espera respuesta de nadie: se para y se cierra sin diálogo
        self.cerrar(preguntar=False)
        return False


def con_webkit(servidor, mods):
    Gtk, WebKit2, GLib, Gdk = mods
    return VentanaWebKit(servidor, Gtk, WebKit2, GLib, Gdk).montar().correr()


# ------------------------------------------------------------------ B · Chrome en modo aplicación

def en_minutos(segundos):
    m = max(1, round(segundos / 60))
    return "1 minuto" if m == 1 else f"{m} minutos"


def _lo_que_espera(que, empezar):
    """Lo que la práctica o la tarea espera YA del alumno, para el aviso: lo justo si se sabe."""
    if que != "tarea" or empezar is False:
        return PIDE["práctica"]             # una pregunta, un paso suyo o la tarjeta de permiso: no es «Empezar»
    return PIDE["empezar"] if empezar is True else PIDE["tarea"]


def al_cerrar_chrome(servidor):
    """Chrome se ha cerrado y no había cómo preguntar antes. Decide, lo hace y devuelve el aviso para el alumno ("" si no
    hace falta ninguno). Nunca promete algo que el servidor no vaya a hacer (P4): «espera_alumno» de `trabajo()` solo
    llega cuando el servidor de verdad parará eso si el alumno no vuelve.
    - nada en marcha: se apaga, como siempre;
    - ya espera al alumno y el servidor lo ve y tiene tope: no se corta nada; adiós y se le dice que vuelva y cuánto se le
      espera;
    - ya espera al alumno y el servidor no lo pararía nunca (sin tope, o no ve esa espera, como «Empezar» en un servidor
      que no la mira): esperaría para siempre con la aplicación abierta y la máquina cogida, así que se para como antes
      de APP-1 y se le dice;
    - trabaja: no se corta; adiós. Si el servidor vigila todo lo que puede llegar a esperarle, se le dice cuánto se le
      esperará; si no, solo que, si le pide algo, sin él no puede seguir (sin prometer que se parará sola)."""
    t = servidor.trabajo()
    que = t["que"]
    if not que:
        servidor.apagar()
        return ""
    empezar = t.get("empezar") if que == "tarea" else False
    otra = " y la ".join(NOMBRE_COSA.get(c, c) for c in t.get("tambien") or [])      # (C1: lo demás que sigue en marcha a la vez)
    if t["esperando"]:
        if t["espera_alumno"]:
            servidor.adios()
            if otra:
                return TE_ESPERA_Y.format(que=que, pide=_lo_que_espera(que, empezar), tiempo=en_minutos(t["espera_alumno"]),
                                          otra=otra)
            return TE_ESPERA.format(que=que, pide=_lo_que_espera(que, empezar), tiempo=en_minutos(t["espera_alumno"]))
        servidor.apagar()
        texto = PARADA_EMPEZAR if empezar is True else PARADA_AL_CERRAR.format(que=que)
        return texto + (" " + TAMBIEN_PARADA.format(otra=otra) if otra else "")
    servidor.adios()
    extra = " " + TAMBIEN_SIGUE.format(otra=otra) if otra else ""
    if que in ("instalación", "quitar"):
        return (INSTALACION_SIGUE if que == "instalación" else QUITAR_SIGUE) + extra
    pide = PIDE.get(que, PIDE["tarea"])
    if t["espera_alumno"]:
        return (SIGUE_EN_MARCHA.format(que=que) + " "
                + SI_PIDE_ALGO.format(pide=pide, tiempo=en_minutos(t["espera_alumno"])) + extra)
    return SIGUE_EN_MARCHA.format(que=que) + " " + SI_PIDE_ALGO_SIN_TOPE.format(pide=pide) + extra


def con_chrome(servidor, ruta, reloj=time.monotonic, popen=subprocess.Popen, soltar=None):
    """Chrome en modo aplicación. `soltar`: suelta el cerrojo de «una sola copia» (lo pasa main); se llama en cuanto Chrome
    se ha ido y el servidor ya sabe qué hacer, ANTES de cualquier aviso: si el aviso dice «vuelve a abrir Scripts ASIX»,
    al pulsar el icono se abre de verdad (y no «Scripts ASIX ya está abierto» mientras el aviso sigue en pantalla)."""
    args = argumentos_chrome(ruta, direccion(servidor.puerto), datos())
    inicio = reloj()
    proc = popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    anteriores, por_senal = {}, []

    def parar(*_):
        por_senal.append(True)
        proc.terminate()
    for senal in (signal.SIGTERM, signal.SIGINT):
        anteriores[senal] = signal.signal(senal, parar)
    codigo = 0
    try:
        while True:
            try:
                codigo = proc.wait()
                break
            except KeyboardInterrupt:
                por_senal.append(True)
                proc.terminate()
    finally:
        for senal, antes in anteriores.items():
            signal.signal(senal, antes)
    if por_senal:
        # Ctrl+C en la terminal o se apaga el PC: como la ventana propia, se para y se cierra sin preguntar ni avisar
        # (nadie va a contestar; y un Chrome terminado así no es un Chrome roto)
        servidor.apagar()
        return 0
    if reloj() - inicio < CHROME_PRESTADO:
        if codigo != 0:
            # Chrome no arranca (roto, le falta algo, perfil dañado): no es «otro Chrome»; se abre el navegador de siempre
            print(f"Chrome ha salido enseguida con el código {codigo}.", file=sys.stderr)
            con_navegador(servidor)
            if soltar:
                soltar()
            avisar(CHROME_ROTO, segundos=AVISO_LARGO)
            return 0
        # salió bien y enseguida: la ventana la abrió otro Chrome que ya estaba en marcha con este perfil y no sabemos
        # cuándo se cierra. Lo nota la página (/api/adios al cerrarse) y, si no, el vigilante del servidor.
        servidor.adios()
        return 0
    aviso = al_cerrar_chrome(servidor)
    if soltar:
        soltar()
    if aviso:
        avisar(aviso, segundos=AVISO_CIERRE)
    return 0


# ------------------------------------------------------------------ C · el navegador de siempre

def con_navegador(servidor, popen=subprocess.Popen):
    url = direccion(servidor.puerto)
    try:
        popen(["xdg-open", url], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        print(f"Abre esta dirección en tu navegador: {url}")
    # no hay ventana que vigilar: el servidor se apaga solo cuando la pestaña se cierra (/api/adios + vigilante)
    return 0


# ------------------------------------------------------------------ avisos y arranque

def vaciar_eventos(Gtk, tope=None):
    """Atiende los eventos pendientes de GTK (para que una ventana o un diálogo quitados desaparezcan ya), con un tope de
    vueltas: si `events_pending()` dijera siempre que sí (un escritorio raro, o un doble de pruebas), no se queda
    dando vueltas para siempre ni se come la memoria."""
    for _ in range(TOPE_EVENTOS if tope is None else tope):
        if not Gtk.events_pending():
            return
        Gtk.main_iteration()


def hay_pantalla():
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def cargar_gtk():
    """(Gtk, None, GLib, None) con solo GTK 3, para los avisos cuando falta WebKit (el Python del sistema suele traer GTK
    aunque no tenga WebKit). None si no hay GTK 3 o no hay pantalla. Nunca abre nada: solo importa."""
    if not hay_pantalla():
        return None
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        from gi.repository import GLib
        GLib.set_prgname(NOMBRE)
        from gi.repository import Gtk
    except (ImportError, ValueError, AttributeError, RuntimeError):
        return None
    return Gtk, None, GLib, None


def _dialogo(texto, mods, segundos=None):
    """El aviso con un diálogo de GTK. Si `segundos`, se cierra solo (o antes, al aceptar). True si se ha enseñado."""
    Gtk, GLib = mods[0], (mods[2] if len(mods) > 2 else None)
    principal, _, resto = texto.partition("\n\n")
    try:
        d = Gtk.MessageDialog(message_type=Gtk.MessageType.INFO, buttons=Gtk.ButtonsType.OK, text=principal)
        if resto:
            d.format_secondary_text(resto)
        d.set_title(TITULO)
        if segundos and GLib is not None:
            GLib.timeout_add_seconds(segundos, lambda *_: (d.response(Gtk.ResponseType.OK), False)[1])
        d.run()
        d.destroy()
        vaciar_eventos(Gtk)                  # que desaparezca ya, aunque el proceso siga un rato
    except Exception:
        return False
    return True


def _aviso_programa(texto, segundos=None, which=shutil.which, correr=subprocess.run):
    """Sin GTK: el aviso con zenity (un diálogo) o, si no, con notify-send (una notificación del escritorio)."""
    try:
        if which("zenity"):
            orden = ["zenity", "--info", "--no-markup", f"--title={TITULO}", f"--text={texto}"]
            if segundos:
                orden.append(f"--timeout={segundos}")
            correr(orden, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   timeout=(segundos + 5) if segundos else None)
            return True
        if which("notify-send"):
            orden = ["notify-send", "-a", TITULO, "-i", NOMBRE]
            if segundos:
                orden.append(f"--expire-time={segundos * 1000}")
            correr(orden + [TITULO, texto], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=10)
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    return False


def avisar(texto, mods=None, segundos=None):
    """Un aviso al alumno, siempre visible si hay escritorio (lo lanza el menú, sin terminal a la vista): diálogo de GTK
    (el de la ventana o, si falta WebKit, uno con solo GTK), si no zenity o notify-send; y siempre en la salida.
    Con `segundos`, se cierra solo."""
    print(texto, file=sys.stderr)
    if not hay_pantalla():
        return
    mods = mods or cargar_gtk()
    if mods and _dialogo(texto, mods, segundos):
        return
    _aviso_programa(texto, segundos)


def main(argv=None):
    modo, extra = elegir()
    mods = extra if modo == "webkit" else None
    cierre = cerrojo(modo)
    if cierre is None:
        traer_delante()
        avisar(YA_ABIERTO, mods, segundos=AVISO_BREVE)
        return 0
    try:
        servidor = Servidor()
        problema = servidor.arrancar()
        if problema:
            avisar(problema, mods)
            return 1
        if modo == "webkit":
            return con_webkit(servidor, extra)
        if modo == "chrome":
            return con_chrome(servidor, extra, soltar=cierre.close)
        return con_navegador(servidor)
    finally:
        cierre.close()             # suelta el cerrojo (al salir lo soltaría el sistema igualmente)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
