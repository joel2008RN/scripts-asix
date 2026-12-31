"""pc_captura: la foto de UNA ventana en un escritorio Wayland, por el cuadro del sistema «compartir ventana».

En Wayland un programa no puede saber dónde está una ventana ni fotografiar la pantalla por su cuenta. El camino correcto
es el portal del escritorio (`org.freedesktop.portal.ScreenCast`): el sistema enseña SU cuadro, la persona elige UNA
ventana y al programa le llega la imagen de esa ventana y de nada más. Esta pieza es el cliente de ese portal (con Gio)
y la toma de UN fotograma (con GStreamer), y nada más: no sabe de accesibilidad, permisos, motores ni idiomas de la
tarea. Recibe una clave opaca y devuelve la imagen de la ventana en memoria (más lo que lee en ella el lector local), o
el motivo de un «no».

Líneas rojas (CONTRATO-VISTA-WAYLAND §0.1):
  - Solo tipo ventana (`types=2`, `multiple=False`); un stream que no sea UNO y de tipo 2 se tira.
  - Solo el portal del escritorio, con la ventana padre vacía y sin pedir que se recuerde nada (nunca persistencia).
  - La imagen vive solo en memoria: ningún archivo; los cachés del lector se vacían.
  - Bajo las pruebas, cada puerta al sistema revienta (`B.cerrojo`); importar esta pieza no carga `gi`.
  - Una sesión por clave y como mucho UNA viva en todo el programa; todo con tope y cancelable.

Todo lo del bus va por UN hilo propio (`pc-captura`): el bus de verdad usa un contexto de GLib propio de ese hilo.
"""
import io
import queue
import secrets
import threading
import time

import pc_base as B

# ================================================================ 1. CONSTANTES (la cara pública)

TOPE_PETICION = 10.0     # s: CreateSession, SelectSources, OpenPipeWireRemote y Properties.Get (sin cuadro)
CREAR_INTENTOS = 3       # veces que se pide la sesión si el servicio contesta con un fallo (medido: tras un corte)
CREAR_ESPERA = 1.0       # s entre un intento y el siguiente
TOPE_CUADRO = 120.0      # s: lo que se espera a que la persona elija en el cuadro del sistema
TOPE_FOTOGRAMA = 8.0     # s: lo que se espera a que llegue el fotograma de UNA mirada
TOPE_LECTOR = 20.0       # s: lo que se espera al lector local sobre la imagen
TOPE_CIERRE = 5.0        # s: lo que se espera a que se cierre una sesión
ESPERA_PARAR = 0.5       # s: lo que cerrar_todas() espera al hilo; si está atascado (GStreamer), el cierre queda apuntado
INACTIVA = 180.0         # s: una sesión sin miradas se cierra sola
SONDEO = 0.05            # s: cada cuánto se mira Parar mientras se espera
LADO_MIN = 20            # px: una imagen de ventana más pequeña no vale
MAX_PIXELES = 7680 * 4320  # un fotograma más grande no vale (memoria). Cabe un 4K al 125 % (6144×3456, H-15)
SIN_IMAGEN_SEGUIDAS = 2  # miradas seguidas sin fotograma tras las que la sesión se cierra (el nodo puede estar muerto)
VENTANA = 2              # tipo de fuente del portal: SOLO ventana
CACHE_DISPONIBLE = 60.0  # s que vale lo que dice disponible()

MOTIVOS = ("dijo_no", "tope_cuadro", "parado", "cerrada", "no_es_ventana", "sin_imagen", "imagen_mala",
           "sin_lector", "ocupado", "fallo")

# Los motivos tras los que la sesión de esa clave se cierra (los demás la dejan como estaba).
CIERRAN = frozenset(("dijo_no", "tope_cuadro", "parado", "cerrada", "no_es_ventana", "fallo"))

_VUELTA = 1.0            # s: lo que el hilo espera trabajo antes de dar una vuelta (girar las sesiones y caducar)

_PORTAL = "org.freedesktop.portal.Desktop"
_OBJETO = "/org/freedesktop/portal/desktop"
_SC = "org.freedesktop.portal.ScreenCast"
_PETICION = "org.freedesktop.portal.Request"
_SESION = "org.freedesktop.portal.Session"
_RUTA_PETICION = "/org/freedesktop/portal/desktop/request/"

# ================================================================ 2. TEXTOS (es, ca, en)

TEXTOS = {
    "sin_wayland": ("Esto solo sirve en escritorios Wayland.",
                    "Això només serveix en escriptoris Wayland.",
                    "This only works on Wayland desktops."),
    "sin_piezas": ("En este ordenador falta una pieza del sistema para ver ventanas (PipeWire o GStreamer): no puedo "
                   "mirarlas.",
                   "En aquest ordinador falta una peça del sistema per veure finestres (PipeWire o GStreamer): no les "
                   "puc mirar.",
                   "This computer is missing a system part to see windows (PipeWire or GStreamer): I can't look at "
                   "them."),
    "sin_portal": ("Tu escritorio no deja compartir ventanas con los programas: no puedo mirarlas.",
                   "El teu escriptori no deixa compartir finestres amb els programes: no les puc mirar.",
                   "Your desktop doesn't let programs share windows: I can't look at them."),
    "sin_ventanas": ("Tu escritorio solo deja compartir la pantalla entera, y yo solo miro una ventana: no puedo "
                     "mirarla.",
                     "El teu escriptori només deixa compartir la pantalla sencera, i jo només miro una finestra: no la "
                     "puc mirar.",
                     "Your desktop only lets you share the whole screen, and I only look at one window: I can't look "
                     "at it."),
}


def texto(motivo, idioma="es"):
    """La frase de TEXTOS[motivo] en ese idioma (desconocido: castellano); "" si el motivo no tiene frase."""
    t = TEXTOS.get(motivo)
    if not t:
        return ""
    return t[B.IDIOMAS.index(idioma)] if idioma in B.IDIOMAS else t[0]


# ================================================================ 3. LAS PUERTAS AL SISTEMA DE VERDAD

class _BusReal:
    """Una conexión PROPIA al bus de sesión (no la compartida del programa), con un contexto de GLib propio, empujado
    como el predeterminado del hilo que lo crea (siempre `pc-captura`). Una por sesión del portal, y una suelta para
    `disponible`. Nunca se usa desde otro hilo. Al cerrarla se corta la conexión: el portal da por cerradas las sesiones
    de un cliente que se va (H-18), así que la sesión no se queda viva aunque `Session.Close` haya fallado."""

    def __init__(self):
        from gi.repository import Gio, GLib
        self.Gio, self.GLib = Gio, GLib
        self.contexto = GLib.MainContext.new()
        self.contexto.push_thread_default()
        try:
            direccion = Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None)
            self.con = Gio.DBusConnection.new_for_address_sync(
                direccion, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
                | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
        except Exception:
            self.contexto.pop_thread_default()
            raise
        self._empujado = True

    def _ms(self, tope):
        return int(max(0.1, float(tope)) * 1000)

    def _parametros(self, firma, args):
        if firma in ("", "()") and not args:
            return None
        conv = []
        for a in args:
            if isinstance(a, dict):          # opciones a{sv}: {"clave": ("firma", valor)}
                a = {k: self.GLib.Variant(f, v) for k, (f, v) in a.items()}
            conv.append(a)
        return self.GLib.Variant(firma, tuple(conv))

    def nombre_unico(self):
        return self.con.get_unique_name()

    def propiedad(self, interfaz, nombre):
        r = self.con.call_sync(_PORTAL, _OBJETO, "org.freedesktop.DBus.Properties", "Get",
                               self.GLib.Variant("(ss)", (interfaz, nombre)), self.GLib.VariantType.new("(v)"),
                               self.Gio.DBusCallFlags.NONE, self._ms(TOPE_PETICION), None)
        return r.unpack()[0]

    def llamar(self, interfaz, metodo, firma, args, objeto=None, tope=TOPE_PETICION):
        r = self.con.call_sync(_PORTAL, objeto or _OBJETO, interfaz, metodo, self._parametros(firma, args), None,
                               self.Gio.DBusCallFlags.NONE, self._ms(tope), None)
        return tuple(r.unpack()) if r is not None else ()

    def llamar_fd(self, interfaz, metodo, firma, args, tope=TOPE_PETICION):
        r, lista = self.con.call_with_unix_fd_list_sync(
            _PORTAL, _OBJETO, interfaz, metodo, self._parametros(firma, args), self.GLib.VariantType.new("(h)"),
            self.Gio.DBusCallFlags.NONE, self._ms(tope), None, None)
        indice = r.unpack()[0]
        return lista.get(indice)            # (una COPIA propia del descriptor: se cierra con cerrar_fd)

    def suscribir(self, interfaz, senal, ruta, funcion):
        def recibir(_con, _emisor, _ruta, _interfaz, _senal, params, *_):
            funcion(tuple(params.unpack()) if params is not None else ())
        return self.con.signal_subscribe(_PORTAL, interfaz, senal, ruta, None, self.Gio.DBusSignalFlags.NONE, recibir)

    def desuscribir(self, ident):
        self.con.signal_unsubscribe(ident)

    def girar(self):
        return bool(self.contexto.iteration(False))

    def cerrar(self):
        if self._empujado:
            self._empujado = False
            try:
                self.con.close_sync(None)        # (la conexión es solo nuestra: cortarla cierra lo que quede en el portal)
            except Exception:  # noqa: BLE001
                pass
            finally:
                self.contexto.pop_thread_default()


class _VideoReal:
    """GStreamer desde `gi` (sin los añadidos de python3-gst): UN fotograma por mirada, con una tubería nueva cada vez."""

    _iniciado = False

    def _gst(self):
        import gi
        gi.require_version("Gst", "1.0")
        gi.require_version("GstApp", "1.0")
        from gi.repository import Gst, GstApp  # noqa: F401  (GstApp: try_pull_sample del sumidero)
        if not _VideoReal._iniciado:
            Gst.init(None)
            _VideoReal._iniciado = True
        return Gst

    def hay(self):
        try:
            Gst = self._gst()
            return all(Gst.ElementFactory.find(n) is not None for n in ("pipewiresrc", "videoconvert", "appsink"))
        except B.PruebaTocaOrdenador:
            raise
        except Exception:  # noqa: BLE001
            return False

    def fotograma(self, fd, nodo, tope, parar):
        Gst = self._gst()
        tuberia = Gst.parse_launch(
            f"pipewiresrc fd={int(fd)} path={int(nodo)} always-copy=true keepalive-time=250 ! video/x-raw ! "
            "videoconvert ! video/x-raw,format=RGBx ! appsink name=sumidero max-buffers=1 drop=true sync=false "
            "emit-signals=false")
        try:
            sumidero = tuberia.get_by_name("sumidero")
            mensajes = tuberia.get_bus()
            tuberia.set_state(Gst.State.PLAYING)
            inicio = time.monotonic()
            while time.monotonic() - inicio < float(tope):
                if parar():
                    return None
                muestra = sumidero.try_pull_sample(200_000_000)          # (nanosegundos: 0,2 s)
                if muestra is not None:
                    forma = muestra.get_caps().get_structure(0)
                    ok_a, ancho = forma.get_int("width")
                    ok_b, alto = forma.get_int("height")
                    if not (ok_a and ok_b):
                        return None
                    buf = muestra.get_buffer()
                    n = buf.get_size()
                    if n != ancho * alto * 4:
                        return None
                    return ancho, alto, buf.extract_dup(0, n)
                if mensajes is not None and mensajes.pop_filtered(Gst.MessageType.ERROR | Gst.MessageType.EOS):
                    return None
            return None
        finally:
            tuberia.set_state(Gst.State.NULL)


class _PuertasReales:
    """Todo lo que esta pieza toca del sistema. Cada puerta empieza por el cerrojo: bajo las pruebas, revienta."""

    def bus(self):
        B.cerrojo("el portal del escritorio")
        return _BusReal()

    def video(self):
        B.cerrojo("PipeWire y GStreamer")
        return _VideoReal()

    def leer(self, png):
        B.cerrojo("el lector de pantalla")
        import ocr
        try:
            return ocr.read(png)
        finally:
            for nombre in ("_open", "_cached"):
                try:
                    getattr(ocr, nombre).cache_clear()
                except Exception:  # noqa: BLE001
                    pass
            try:
                ocr._cache.clear()
            except Exception:  # noqa: BLE001
                pass

    def cerrar_fd(self, fd):
        B.cerrojo("un descriptor del sistema")
        import os
        try:
            os.close(int(fd))
        except (OSError, ValueError, TypeError):
            pass

    def reloj(self):
        return time.monotonic()

    def dormir(self, s):
        time.sleep(max(0.0, s))


PUERTAS = _PuertasReales()

# ================================================================ 4. EL ESTADO: sesiones, cerrojos y el hilo


class _Sesion:
    __slots__ = ("clave", "bus", "ruta", "sub", "cerrada", "nodo", "fd", "iniciada", "usada", "nacida", "vacias")

    def __init__(self, clave, bus, ahora):
        self.clave, self.bus, self.ruta, self.sub = clave, bus, None, None
        self.cerrada, self.nodo, self.fd, self.iniciada = False, None, -1, False
        self.usada = self.nacida = ahora
        self.vacias = 0                  # (miradas seguidas sin fotograma)

    def viva(self):
        return self.iniciada and self.nodo is not None and not self.cerrada


_SESIONES = {}                       # clave -> _Sesion (como mucho una viva)
_ESTADO = threading.RLock()          # para _SESIONES, la generación y lo apuntado
_OCUPADO = threading.Lock()          # una sola `tomar` a la vez
_GEN = [0]                           # sube con cerrar_todas(): las esperas en marcha acaban como «parado»
_APUNTADO = {"todas": False, "claves": set()}     # cierres pendientes si el hilo estaba atascado
_CACHE_DISP = {"t": None, "v": None}              # lo último que dijo disponible() (sin el texto)


class _NoContesta(Exception):
    """El hilo `pc-captura` no ha acabado el trabajo a tiempo."""


class _Trabajo:
    __slots__ = ("f", "hecho", "valor", "error")

    def __init__(self, f):
        self.f, self.hecho, self.valor, self.error = f, threading.Event(), None, None


class _HiloCaptura:
    """UN hilo para todo lo del bus, con su cola. Nace con el primer trabajo y se acaba solo cuando no quedan trabajos
    ni sesiones. Entre trabajos da una vuelta cada `_VUELTA` s: gira las sesiones vivas (para recibir `Closed`) y
    caduca las que llevan mucho sin usarse."""

    def __init__(self):
        self._cola = queue.Queue()
        self._hilo = None
        self._cerrojo = threading.Lock()

    def es_este(self):
        return self._hilo is not None and threading.current_thread() is self._hilo

    def hacer(self, f, segundos):
        if self.es_este():
            return f()
        tr = _Trabajo(f)
        with self._cerrojo:
            self._cola.put(tr)
            if self._hilo is None or not self._hilo.is_alive():
                self._hilo = threading.Thread(target=self._bucle, name="pc-captura", daemon=True)
                self._hilo.start()
        if not tr.hecho.wait(max(0.1, float(segundos))):
            raise _NoContesta()
        if tr.error is not None:
            raise tr.error
        return tr.valor

    def _bucle(self):
        while True:
            try:
                _hacer_apuntado()
            except BaseException:  # noqa: BLE001  (lo que salte aquí lo apunta el cerrojo)
                pass
            try:
                tr = self._cola.get(timeout=_VUELTA)
            except queue.Empty:
                try:
                    _vuelta()
                except BaseException:  # noqa: BLE001
                    pass
                with self._cerrojo:
                    if self._cola.empty() and not _hay_sesiones() and not _hay_apuntado():
                        self._hilo = None
                        return
                continue
            try:
                tr.valor = tr.f()
            except BaseException as e:  # noqa: BLE001  (se devuelve a quien lo pidió)
                tr.error = e
            finally:
                tr.hecho.set()


_HILO = _HiloCaptura()


def _hay_sesiones():
    with _ESTADO:
        return bool(_SESIONES)


def _hay_apuntado():
    with _ESTADO:
        return _APUNTADO["todas"] or bool(_APUNTADO["claves"])


def _hacer_apuntado():
    """(en el hilo) Los cierres que quedaron apuntados porque el hilo estaba atascado: antes que cualquier otra cosa."""
    with _ESTADO:
        todas, claves = _APUNTADO["todas"], set(_APUNTADO["claves"])
        _APUNTADO["todas"] = False
        _APUNTADO["claves"].clear()
    if todas:
        _cerrar_todas_en_hilo()
    for c in claves:
        ses = _SESIONES.get(c)
        if ses is not None:
            _cerrar_sesion(ses)


def _vuelta():
    """(en el hilo, sin trabajo) Gira cada sesión viva para recibir `Closed`, y caduca las que llevan mucho sin uso."""
    if not _hay_sesiones():
        return
    for ses in list(_SESIONES.values()):
        _girar(ses)
        if ses.cerrada:
            _cerrar_sesion(ses)
    _caducar_en_hilo()


def _ignorar(f, *a, **k):
    """Llama y se traga los errores (menos el del cerrojo de pruebas, que pasa tal cual)."""
    try:
        return f(*a, **k)
    except B.PruebaTocaOrdenador:
        raise
    except Exception:  # noqa: BLE001
        return None


def _girar(ses, veces=20):
    """Deja que lleguen las señales pendientes de esa sesión (como mucho `veces` vueltas)."""
    if ses.bus is None:
        return
    for _ in range(veces):
        if not _ignorar(ses.bus.girar):
            break


def _cerrar_sesion(ses):
    """(en el hilo) Cierra una sesión, siempre en este orden: el descriptor, la sesión del portal (si el sistema no la
    cerró ya), la suscripción a `Closed` y el bus; y la saca de la tabla. Cada paso se intenta aunque falle otro."""
    error = []

    def paso(f, *a, **k):
        try:
            f(*a, **k)
        except B.PruebaTocaOrdenador as e:
            error.append(e)
        except Exception:  # noqa: BLE001
            pass

    fd, ses.fd = ses.fd, -1
    if isinstance(fd, int) and fd >= 0:
        paso(PUERTAS.cerrar_fd, fd)
    bus = ses.bus
    if bus is not None and ses.ruta and not ses.cerrada:
        paso(bus.llamar, _SESION, "Close", "()", (), objeto=ses.ruta)
    ses.cerrada = True
    if bus is not None and ses.sub is not None:
        paso(bus.desuscribir, ses.sub)
    ses.sub = None
    if bus is not None:
        paso(bus.cerrar)
    ses.bus = None
    with _ESTADO:
        if _SESIONES.get(ses.clave) is ses:
            del _SESIONES[ses.clave]
    if error:
        raise error[0]


def _cerrar_todas_en_hilo():
    n = 0
    for ses in list(_SESIONES.values()):
        _cerrar_sesion(ses)
        n += 1
    return n


def _caducar_en_hilo():
    ahora = PUERTAS.reloj()
    n = 0
    for ses in list(_SESIONES.values()):
        if ahora - ses.usada > INACTIVA:
            _cerrar_sesion(ses)
            n += 1
    return n


# ================================================================ 5. ESPERAR UNA RESPUESTA SIN CARRERAS

def _pedir(bus, metodo, firma, args, extra, tope, parar, ses=None):
    """Llama a un método del portal que devuelve un Request y espera su `Response`, suscrito ANTES de llamar.
    Devuelve (código, resultados) o (None, causa) con causa "parado", "cerrada" o "tope"."""
    token = "vista_" + secrets.token_hex(8)
    emisor = bus.nombre_unico()[1:].replace(".", "_")
    ruta = _RUTA_PETICION + emisor + "/" + token
    respuesta = []

    def recibir(params):
        if not respuesta:
            respuesta.append(params)

    subs = [(bus.suscribir(_PETICION, "Response", ruta, recibir))]
    try:
        # Parar (o cerrar_todas) justo antes de pedir: no se pide nada (con Start, el cuadro ni llega a salir)
        if ses is not None and ses.cerrada:
            return None, "cerrada"
        if parar():
            return None, "parado"
        opciones = {"handle_token": ("s", token)}
        opciones.update(extra)
        devuelto = bus.llamar(_SC, metodo, firma, tuple(args) + (opciones,))
        devuelta = devuelto[0] if devuelto else ruta
        if isinstance(devuelta, str) and devuelta and devuelta != ruta:
            bus.desuscribir(subs.pop())
            ruta = devuelta
            subs.append(bus.suscribir(_PETICION, "Response", ruta, recibir))
        inicio = PUERTAS.reloj()
        causa = None
        while True:
            if respuesta:                  # (la respuesta primero: un «No» y `Closed` a la vez siguen siendo un «No»)
                break
            elif ses is not None and ses.cerrada:
                causa = "cerrada"
            elif parar():
                causa = "parado"
            elif PUERTAS.reloj() - inicio >= tope:
                causa = "tope"
            if causa:
                break
            if not bus.girar():
                PUERTAS.dormir(SONDEO)
        if causa:
            # MEDIDO en un escritorio de verdad (GNOME 46): cerrar la PETICIÓN (Request.Close) con el cuadro delante tumba
            # el servicio del cuadro del sistema. Aquí no se cierra nada: quien llama cierra la SESIÓN en seguida
            # (`_cerrar_sesion`), y eso quita el cuadro al instante y deja el servicio vivo.
            return None, causa
        params = respuesta[0]
        codigo = params[0] if len(params) > 0 else None
        resultados = params[1] if len(params) > 1 and isinstance(params[1], dict) else {}
        return codigo, resultados
    finally:
        for s in subs:
            _ignorar(bus.desuscribir, s)


# ================================================================ 6. UNA SESIÓN NUEVA Y UNA MIRADA

def _no(motivo, cuadro=False):
    return {"ok": False, "motivo": motivo, "cuadro": bool(cuadro)}


def _un_stream(resultados):
    """(nodo) si `streams` trae exactamente UNO y de tipo ventana (2); si no, None."""
    streams = resultados.get("streams") if isinstance(resultados, dict) else None
    if not isinstance(streams, (list, tuple)) or len(streams) != 1:
        return None
    s = streams[0]
    if not isinstance(s, (list, tuple)) or len(s) != 2:
        return None
    nodo, props = s
    if type(nodo) is not int or nodo < 0 or not isinstance(props, dict):
        return None
    tipo = props.get("source_type")
    if type(tipo) is not int or tipo != VENTANA:
        return None
    return nodo                       # (props["size"] NO es el tamaño de la ventana: no se usa)


def _abrir(clave, parar, tope_cuadro, estado):
    """(en el hilo) CreateSession → SelectSources → Start (el cuadro) → OpenPipeWireRemote. Devuelve (sesión, None) o
    (None, motivo); con un motivo, la sesión ya está cerrada."""
    bus = PUERTAS.bus()
    ses = _Sesion(clave, bus, PUERTAS.reloj())
    try:
        motivo = _abrir_pasos(ses, parar, tope_cuadro, estado)
    except BaseException:
        try:
            _cerrar_sesion(ses)
        except BaseException:  # noqa: BLE001  (ya salta otro error)
            pass
        raise
    if motivo:
        _cerrar_sesion(ses)
        return None, motivo
    return ses, None


def _abrir_pasos(ses, parar, tope_cuadro, estado):
    bus = ses.bus
    # b · la sesión. Su ruta se sabe de antemano (la del portal, con nuestro token): si la respuesta no llega, se cierra
    # igual por esa ruta, por si el portal la llegó a crear.
    # MEDIDO: justo después de un corte, el servicio del cuadro tarda ≈1 s en volver y el primer CreateSession contesta
    # con un fallo en seguida: se reintenta (solo si contestó que no o dio error; si no contesta nada, no se insiste).
    ruta = None
    for intento in range(CREAR_INTENTOS):
        token = "vista_" + secrets.token_hex(8)
        ses.ruta = "/org/freedesktop/portal/desktop/session/" + bus.nombre_unico()[1:].replace(".", "_") + "/" + token
        try:
            codigo, res = _pedir(bus, "CreateSession", "(a{sv})", (), {"session_handle_token": ("s", token)},
                                 TOPE_PETICION, parar)
        except B.PruebaTocaOrdenador:
            raise
        except Exception:  # noqa: BLE001  (el servicio puede estar volviendo a arrancar)
            codigo, res = 2, {}
        if codigo is None:
            return "parado" if res == "parado" else "fallo"
        ruta = res.get("session_handle") if codigo == 0 and isinstance(res, dict) else None
        if isinstance(ruta, str) and ruta:
            break
        ruta = None
        _ignorar(bus.llamar, _SESION, "Close", "()", (), objeto=ses.ruta)     # (por si llegó a crearse)
        if intento + 1 < CREAR_INTENTOS:
            if parar():
                return "parado"
            PUERTAS.dormir(CREAR_ESPERA)
    if ruta is None:
        return "fallo"
    ses.ruta = ruta
    with _ESTADO:
        _SESIONES[ses.clave] = ses

    def al_cerrar(_params):
        ses.cerrada = True
    ses.sub = bus.suscribir(_SESION, "Closed", ruta, al_cerrar)
    # c · SOLO una ventana, y nada más en las opciones
    codigo, res = _pedir(bus, "SelectSources", "(oa{sv})", (ruta,),
                         {"types": ("u", VENTANA), "multiple": ("b", False)}, TOPE_PETICION, parar, ses)
    if codigo is None:
        return {"parado": "parado", "cerrada": "cerrada"}.get(res, "fallo")
    if codigo != 0:
        return "fallo"
    # e · el cuadro del sistema (con Parar ya pulsado, ni se pide)
    if ses.cerrada:
        return "cerrada"
    if parar():
        return "parado"
    estado["cuadro"] = True
    codigo, res = _pedir(bus, "Start", "(osa{sv})", (ruta, ""), {}, tope_cuadro, parar, ses)
    if codigo is None:
        return {"parado": "parado", "cerrada": "cerrada", "tope": "tope_cuadro"}[res]
    if codigo in (1, 2):
        return "dijo_no"
    if codigo != 0:
        return "fallo"
    if ses.cerrada:                       # (dijo que sí, pero el sistema ya ha cerrado la sesión)
        return "cerrada"
    # f · exactamente UN stream de tipo ventana
    nodo = _un_stream(res)
    if nodo is None:
        return "no_es_ventana"
    # g · el descriptor (una vez por sesión)
    fd = bus.llamar_fd(_SC, "OpenPipeWireRemote", "(oa{sv})", (ruta, {}))
    if type(fd) is not int or fd < 0:
        return "fallo"
    ses.fd = fd
    if ses.cerrada:
        return "cerrada"
    if parar():
        return "parado"
    ses.nodo, ses.iniciada = nodo, True
    return None


def _mirada(ses, parar, estado):
    """(en el hilo) Un fotograma NUEVO de la sesión, recortado a la ventana y pasado a PNG en memoria."""
    cuadro = estado["cuadro"]
    try:
        r = PUERTAS.video().fotograma(ses.fd, ses.nodo, TOPE_FOTOGRAMA, parar)
    except B.PruebaTocaOrdenador:
        raise
    except Exception:  # noqa: BLE001
        _cerrar_sesion(ses)
        return _no("fallo", cuadro)
    if r is None:
        if parar():
            _cerrar_sesion(ses)
            return _no("parado", cuadro)
        ses.vacias += 1
        if ses.vacias >= SIN_IMAGEN_SEGUIDAS:      # (el nodo puede estar muerto: la próxima vez, el cuadro otra vez)
            _cerrar_sesion(ses)
        return _no("sin_imagen", cuadro)
    ses.vacias = 0
    if parar():                                    # (Parar o cerrar_todas mientras llegaba: la imagen se tira)
        del r
        _cerrar_sesion(ses)
        return _no("parado", cuadro)
    try:
        ancho, alto, datos = r
    except (TypeError, ValueError):
        return _no("imagen_mala", cuadro)
    del r
    img = recortar(ancho, alto, datos)
    del datos                         # (los bytes grandes, fuera en cuanto hay recorte)
    if img is None:
        return _no("imagen_mala", cuadro)
    try:
        buf = io.BytesIO()
        img.save(buf, "PNG", compress_level=1)
        png = buf.getvalue()
        w, h = img.size
    finally:
        img.close()
    del buf
    ses.usada = PUERTAS.reloj()
    return {"ok": True, "png": png, "ancho": w, "alto": h, "cuadro": cuadro}


def _tomar_en_hilo(clave, parar, tope_cuadro, estado):
    try:
        ses = _SESIONES.get(clave)
        if ses is not None:
            _girar(ses)
            if not ses.viva():                     # (el sistema la cerró: se empieza de nuevo, con cuadro)
                _cerrar_sesion(ses)
                ses = None
        if ses is None:
            for otra in list(_SESIONES.values()):  # (como mucho UNA viva en todo el programa)
                _cerrar_sesion(otra)
            if not estado.get("avisado"):          # (la sesión acaba de caducar o de cerrarse: el aviso, aquí mismo)
                _avisar(estado)
            ses, motivo = _abrir(clave, parar, tope_cuadro, estado)
            if motivo:
                return _no(motivo, estado["cuadro"])
        ses.usada = PUERTAS.reloj()
        return _mirada(ses, parar, estado)
    except BaseException as e:
        ses = _SESIONES.get(clave)
        if ses is not None:
            try:
                _cerrar_sesion(ses)
            except BaseException:  # noqa: BLE001
                pass
        if isinstance(e, B.PruebaTocaOrdenador):
            raise
        return _no("fallo", estado["cuadro"])


def _avisar(estado):
    """Llama a `avisar()` (si la hay) UNA sola vez por `tomar`; lo que devuelva o lance se ignora."""
    avisar = estado.get("avisar")
    if avisar is None or estado.get("avisado"):
        return
    estado["avisado"] = True
    try:
        avisar()
    except B.PruebaTocaOrdenador:
        raise
    except Exception:  # noqa: BLE001
        pass


def _vigente_en_hilo(clave):
    ses = _SESIONES.get(clave)
    if ses is None:
        return False
    _girar(ses)
    return ses.viva()


def _parada(parar):
    """`parar` envuelta: si lanza, cuenta como True."""
    def f():
        try:
            return bool(parar())
        except B.PruebaTocaOrdenador:
            raise
        except Exception:  # noqa: BLE001
            return True
    return f


def _entero(n):
    """Un número del lector como entero: el de verdad (ocr.read) da x, y, w, h con DECIMALES (`min(xs) / scale + x0`),
    o números de numpy. None si no es un número normal (ni texto, ni sí/no, ni NaN, ni infinito)."""
    if isinstance(n, (bool, str, bytes, bytearray)) or n is None:
        return None
    try:
        f = float(n)
    except (TypeError, ValueError, OverflowError):
        return None
    if f != f or f in (float("inf"), float("-inf")):
        return None
    return int(round(f))


def _limpios(textos):
    """Lo que da el lector, con la forma pedida: {"text": str, "x", "y", "w", "h": int} (los decimales del lector de
    verdad se redondean); lo demás se quita."""
    out = []
    for t in textos:
        if not isinstance(t, dict) or not isinstance(t.get("text"), str):
            continue
        nums = [_entero(t.get(k)) for k in ("x", "y", "w", "h")]
        if any(n is None for n in nums):
            continue
        out.append({"text": t["text"], "x": nums[0], "y": nums[1], "w": nums[2], "h": nums[3]})
    return out


_LECTOR = [None]                       # el último hilo `pc-captura-lector` (para no amontonar lecturas)


def _leer(png):
    """El lector local sobre el PNG, en un hilo de ayuda esperado `TOPE_LECTOR` s. None si lanza o no llega. Si la
    lectura anterior aún no ha acabado (llegó tarde), se la espera; si sigue sin acabar, None sin lanzar otra: así no
    se amontonan lecturas, cada una con su imagen en la mano."""
    anterior = _LECTOR[0]
    if anterior is not None and anterior.is_alive():
        anterior.join(max(0.05, float(TOPE_LECTOR)))
        if anterior.is_alive():
            return None
    caja = {}

    def leer():
        try:
            caja["v"] = PUERTAS.leer(png)
        except BaseException as e:  # noqa: BLE001
            caja["e"] = e

    h = threading.Thread(target=leer, name="pc-captura-lector", daemon=True)
    _LECTOR[0] = h
    h.start()
    h.join(max(0.05, float(TOPE_LECTOR)))
    if h.is_alive():
        return None                    # (si llega tarde, se tira)
    if isinstance(caja.get("e"), B.PruebaTocaOrdenador):
        raise caja["e"]
    v = caja.get("v")
    if "e" in caja or not isinstance(v, (list, tuple)):
        return None
    return _limpios(v)


# ================================================================ 7. LA CARA PÚBLICA

def disponible(idioma="es", refrescar=False):
    """¿Se pueden mirar ventanas en este escritorio? {"hay", "motivo", "texto"}; lo que se mira vale
    `CACHE_DISPONIBLE` s (con `refrescar=True` se vuelve a mirar)."""
    try:
        motivo = _disponible(refrescar)
    except B.PruebaTocaOrdenador:
        raise
    except Exception:  # noqa: BLE001
        motivo = "sin_portal"
    return {"hay": motivo is None, "motivo": motivo, "texto": texto(motivo, idioma) if motivo else ""}


def _disponible(refrescar):
    ahora = PUERTAS.reloj()
    with _ESTADO:
        t, v = _CACHE_DISP["t"], _CACHE_DISP["v"]
    if not refrescar and t is not None and 0 <= ahora - t <= CACHE_DISPONIBLE:
        return v
    if B.capacidades("es").get("sesion") != "wayland":
        motivo = "sin_wayland"
    else:
        try:
            motivo = _HILO.hacer(_disponible_en_hilo, TOPE_PETICION + 5)
        except _NoContesta:
            return "sin_portal"        # (no se guarda: la próxima vez se vuelve a mirar)
    with _ESTADO:
        _CACHE_DISP.update(t=ahora, v=motivo)
    return motivo


def _disponible_en_hilo():
    if not PUERTAS.video().hay():
        return "sin_piezas"
    bus = PUERTAS.bus()
    try:
        try:
            tipos = bus.propiedad(_SC, "AvailableSourceTypes")
        except B.PruebaTocaOrdenador:
            raise
        except Exception:  # noqa: BLE001
            return "sin_portal"
    finally:
        _ignorar(bus.cerrar)
    if type(tipos) is not int:
        return "sin_portal"
    return None if tipos & VENTANA else "sin_ventanas"


def tomar(clave, *, parar, avisar=None, tope_cuadro=TOPE_CUADRO):
    """La foto de UNA ventana: con sesión viva para `clave`, un fotograma nuevo sin cuadro; si no, el cuadro del sistema
    (antes, `avisar()` en este hilo). Devuelve {"ok": True, "png", "ancho", "alto", "textos", "cuadro", "segundos"} o
    {"ok": False, "motivo", "cuadro"}. No lanza (salvo el cerrojo de pruebas)."""
    inicio = PUERTAS.reloj()
    parar = _parada(parar)
    try:
        hash(clave)
    except TypeError:
        return _no("fallo")
    if parar():
        if _OCUPADO.acquire(blocking=False):
            try:
                cerrar(clave)
            finally:
                _OCUPADO.release()
        return _no("parado")
    if not _OCUPADO.acquire(blocking=False):
        return _no("ocupado")
    try:
        return _tomar(clave, parar, avisar, tope_cuadro, inicio)
    except B.PruebaTocaOrdenador:
        raise
    except Exception:  # noqa: BLE001
        return _no("fallo")
    finally:
        _OCUPADO.release()


def _tomar(clave, parar, avisar, tope_cuadro, inicio):
    try:
        tope_cuadro = float(tope_cuadro)
    except (TypeError, ValueError):
        tope_cuadro = TOPE_CUADRO
    if not tope_cuadro > 0:
        tope_cuadro = TOPE_CUADRO
    with _ESTADO:
        gen = _GEN[0]
        hay = clave in _SESIONES
    viva = False
    if hay:
        try:
            viva = _HILO.hacer(lambda: _vigente_en_hilo(clave), TOPE_CIERRE)
        except _NoContesta:
            viva = abierta(clave)
    estado = {"cuadro": False, "avisar": avisar, "avisado": False}
    if not viva:                                   # (va a salir el cuadro: se avisa ANTES de encolar el trabajo)
        _avisar(estado)

    def parar_aqui():
        return _GEN[0] != gen or parar()

    tope = 3 * TOPE_PETICION + tope_cuadro + TOPE_FOTOGRAMA + 5
    try:
        r = _HILO.hacer(lambda: _tomar_en_hilo(clave, parar_aqui, tope_cuadro, estado), tope)
    except _NoContesta:
        with _ESTADO:                               # (la espera se cancela y el cierre queda apuntado)
            _GEN[0] += 1
            _APUNTADO["todas"] = True
        return _no("fallo", estado["cuadro"])
    if not r.get("ok"):
        return _no(r.get("motivo") if r.get("motivo") in MOTIVOS else "fallo", r.get("cuadro"))
    segundos = max(0.0, float(PUERTAS.reloj() - inicio))
    png = r.pop("png")
    textos = _leer(png)
    if textos is None:
        del png
        return _no("sin_lector", r["cuadro"])
    return {"ok": True, "png": png, "ancho": r["ancho"], "alto": r["alto"], "textos": textos, "cuadro": r["cuadro"],
            "segundos": segundos}


def abierta(clave):
    """¿Hay una sesión viva (iniciada, con nodo y sin `Closed`) para esa clave? No toca ninguna puerta."""
    try:
        with _ESTADO:
            ses = _SESIONES.get(clave)
        return bool(ses is not None and ses.viva())
    except Exception:  # noqa: BLE001
        return False


def _en_hilo(f, tope):
    return _HILO.hacer(f, tope)


def cerrar(clave):
    """Cierra la sesión de esa clave. True si había una (la segunda vez, False)."""
    try:
        with _ESTADO:
            hay = clave in _SESIONES
    except TypeError:
        return False
    if not hay:
        return False

    def f():
        ses = _SESIONES.get(clave)
        if ses is not None:
            _cerrar_sesion(ses)
    try:
        _en_hilo(f, TOPE_CIERRE)
    except _NoContesta:
        with _ESTADO:
            _APUNTADO["claves"].add(clave)
    except B.PruebaTocaOrdenador:
        raise
    except Exception:  # noqa: BLE001
        pass
    return True


def cerrar_todas():
    """Toda espera en marcha acaba como «parado» y se cierran TODAS las sesiones. Devuelve cuántas había. Sin
    sesiones no toca ninguna puerta ni arranca el hilo."""
    with _ESTADO:
        _GEN[0] += 1
        n = len(_SESIONES)
    if n == 0:
        return 0
    try:
        _en_hilo(_cerrar_todas_en_hilo, min(TOPE_CIERRE, ESPERA_PARAR))     # (no se congela a quien pulsa Parar)
    except _NoContesta:
        with _ESTADO:
            _APUNTADO["todas"] = True
    except B.PruebaTocaOrdenador:
        raise
    except Exception:  # noqa: BLE001
        pass
    return n


def caducar():
    """Cierra las sesiones que llevan más de `INACTIVA` s sin una `tomar`. Devuelve cuántas."""
    if not _hay_sesiones():
        return 0
    try:
        return int(_en_hilo(_caducar_en_hilo, TOPE_CIERRE) or 0)
    except B.PruebaTocaOrdenador:
        raise
    except Exception:  # noqa: BLE001  (_NoContesta incluido)
        return 0


def recortar(ancho, alto, datos):
    """(pura) El fotograma de una ventana mide lo que el monitor, con la ventana arriba a la izquierda y el resto en
    negro: se recorta a lo que no es negro. Devuelve una imagen RGB nueva, o None si no vale."""
    try:
        if type(ancho) is not int or type(alto) is not int or ancho < LADO_MIN or alto < LADO_MIN:
            return None
        if ancho * alto > MAX_PIXELES:
            return None
        if not isinstance(datos, (bytes, bytearray)) or len(datos) != ancho * alto * 4:
            return None
        from PIL import Image
        img = Image.frombytes("RGB", (ancho, alto), bytes(datos), "raw", "RGBX")
        try:
            caja = img.getbbox()
            if caja is None:
                return None
            x0, y0, x1, y1 = caja
            if x1 - x0 < LADO_MIN or y1 - y0 < LADO_MIN:
                return None
            recorte = img.crop(caja)
            recorte.load()
            return recorte
        finally:
            img.close()
    except Exception:  # noqa: BLE001
        return None
