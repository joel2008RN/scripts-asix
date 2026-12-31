"""Las conversaciones del Asistente en el disco del alumno: el hilo de mensajes, la tarea en marcha, los resultados, los
adjuntos y los ajustes propios. Y el CANAL, por donde el agente manda sus eventos y el servidor los reparte a la página.

Todo vive en DATA/asistente (DATA = SCRIPTS_ASIX_DATA o ~/.local/share/scripts-asix). La carpeta se calcula EN CADA USO, no
al importar: un guion que importe este módulo antes que `testkit` no puede tocar así los datos del alumno.

Un solo escritor por campo: cada escritura lee, cambia y guarda con el mismo cerrojo, en un temporal 0600 que luego sustituye
al archivo de golpe (`os.replace`). Así dos hilos (el agente emitiendo y otro guardando la tarea) nunca se pisan.
"""
import collections
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime
from pathlib import Path

import peligro

ID = re.compile(r"[a-f0-9]{12}")
NO_PERSISTENTES = ("pensando", "trozo", "espera", "fin_turno", "recargar", "pc")
EN_MEMORIA = 2000            # eventos por conversación que se pueden volver a pedir sin recargar
MAX_LISTA = 300
VACIA_VIEJA = 24 * 3600     # una conversación sin mensajes se borra al arrancar si lleva esto sin tocarse (PAG-9)
MAX_ADJUNTO = 15 * 1024 * 1024
MAX_XML = 20 * 1024 * 1024   # un .docx con el XML más grande que esto es raro o una trampa (bomba de zip)
TOPE_TEXTO = 200_000         # lo que se guarda del texto de un adjunto
TOPE_LECTURA = 2 * TOPE_TEXTO  # lo que se junta como mucho al leer un .docx/.odt (antes de ordenar y recortar)
MAX_ESPACIOS = 200           # un <text:s text:c="N"/> del .odt da como mucho estos espacios (contra las bombas)
AVISO_CORTE = 30_000         # a partir de aquí el agente no lo usa entero: se avisa (= herramientas.MAX_ADJUNTOS_ESCRITOR)
TIPOS = {".txt": "texto", ".md": "texto", ".docx": "docx", ".odt": "odt", ".pdf": "pdf",
         ".png": "imagen", ".jpg": "imagen", ".jpeg": "imagen"}
FIRMAS = ((b"\x89PNG\r\n\x1a\n", "image/png", ".png"), (b"\xff\xd8\xff", "image/jpeg", ".jpg"))

E_PDF = "No puedo leer PDF en este PC. Guárdalo como .docx o .txt."
E_TIPO = "Ese tipo de archivo no lo leo. Sirven .txt, .md, .docx, .odt, .pdf, .png y .jpg."
E_VACIO = "El archivo está vacío o no se puede leer."
E_GRANDE = "Demasiado grande."
A_CORTE = "cortado: solo uso las primeras 30.000 letras"
A_CLAVE = "He quitado del adjunto algo que parecía una clave."
# «ordenador»: dejar que el Asistente trabaje en el ordenador de la persona (PC-2). APAGADO por defecto: cada uno lo
# enciende para SU ordenador (lo que lea se manda a SU servicio de IA), y aún no se ha probado con un modelo de verdad.
AJUSTES = {"arranque": "cuenta", "segundos": 5, "buscar": True, "ordenador": False}

_CERROJO = threading.RLock()


class Ocupado(Exception):
    """El Asistente (o el puesto de ejecución) ya está con otra cosa. str(e) es el texto para el alumno."""


# ---------------------------------------------------------------- carpetas y escritura segura

def _data():
    return Path(os.environ.get("SCRIPTS_ASIX_DATA") or Path.home() / ".local/share/scripts-asix")


def _dir(p):
    """Crea la carpeta (y las de encima) solo para el alumno: dentro hay lo que ha escrito."""
    p.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(p, 0o700)
    except OSError:
        pass
    return p


def carpeta():
    return _dir(_data() / "asistente")


def id_valido(x):
    return isinstance(x, str) and bool(ID.fullmatch(x))


def _ahora():
    return datetime.now().isoformat(timespec="seconds")


def _escribir(path, datos):
    """Temporal 0600 en la misma carpeta y luego `os.replace`: el archivo está entero o como antes, nunca a medias."""
    if isinstance(datos, str):
        datos = datos.encode("utf-8")
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".", suffix=".tmp")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(datos)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _json(path, obj):
    _escribir(path, json.dumps(obj, ensure_ascii=False, indent=1))


# ---------------------------------------------------------------- conversaciones

def _ruta(cid):
    if not id_valido(cid):
        raise ValueError("Esa conversación no existe.")
    return _dir(carpeta() / "conversaciones") / f"{cid}.json"


def _guardar(conv):
    _json(_ruta(conv["id"]), conv)


def nueva():
    ahora = _ahora()
    conv = {"v": 1, "id": secrets.token_hex(6), "titulo": "", "creada": ahora, "actualizada": ahora, "resumen": "",
            "resumen_hasta": 0, "mensajes": [], "tarea": None, "resultados": {}}
    with _CERROJO:
        _guardar(conv)
    return conv


def cargar(cid):
    return json.loads(_ruta(cid).read_text(encoding="utf-8"))


def existe(cid):
    """¿Hay una conversación con ese id? (sin tocar el disco si el id no tiene la forma buena)"""
    return id_valido(cid) and _ruta(cid).exists()


def _cambiar(cid, cambio):
    """Leer, cambiar y guardar con el cerrojo: el único camino para escribir una conversación que ya existe."""
    with _CERROJO:
        conv = cargar(cid)
        cambio(conv)
        conv["actualizada"] = _ahora()
        _guardar(conv)
        return conv


def lista():
    out = []
    for p in (carpeta() / "conversaciones").glob("*.json"):
        if not id_valido(p.stem):
            continue
        try:
            c = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        n = sum(1 for m in c.get("mensajes") or [] if isinstance(m, dict) and m.get("tipo") == "alumno")
        out.append({"id": c.get("id", p.stem), "titulo": c.get("titulo") or "Conversación nueva",
                    "actualizada": c.get("actualizada") or "", "n": n})
    out.sort(key=lambda c: c["actualizada"], reverse=True)
    return out[:MAX_LISTA]


def _titulo(texto):
    return " ".join(str(texto or "").split())


def renombrar(cid, titulo):
    t = _titulo(titulo)
    if not 1 <= len(t) <= 80:
        raise ValueError("El nombre tiene que tener entre 1 y 80 letras.")
    _cambiar(cid, lambda c: c.update(titulo=t))


def borrar(cid):
    ruta = _ruta(cid)
    with _CERROJO:
        if not ruta.exists():
            raise FileNotFoundError(cid)
        ruta.unlink()
        shutil.rmtree(carpeta() / "adjuntos" / cid, ignore_errors=True)
    CANAL.olvidar(cid)


def limpiar_vacias(edad=VACIA_VIEJA, menos=()):
    """PAG-9: borra del disco las conversaciones sin ningún mensaje ni tarea que llevan más de `edad` segundos sin
    tocarse (se crean al adjuntar un archivo; si el alumno no llega a enviar, quedaban para siempre). Nunca las de
    `menos` (la que trabaja ahora) ni una de hoy: puede ser la que el alumno está preparando. Devuelve cuántas borra."""
    borradas, ahora = 0, datetime.now()
    for p in (carpeta() / "conversaciones").glob("*.json"):
        if not id_valido(p.stem) or p.stem in menos:
            continue
        try:
            c = json.loads(p.read_text(encoding="utf-8"))
            cuando = datetime.fromisoformat(str(c.get("actualizada") or c.get("creada") or ""))
        except (OSError, ValueError):
            continue
        if c.get("mensajes") or c.get("tarea") or (ahora - cuando).total_seconds() < edad:
            continue
        try:
            borrar(p.stem)
            borradas += 1
        except (OSError, ValueError):
            pass
    return borradas


def guardar_tarea(cid, tarea):
    _cambiar(cid, lambda c: c.update(tarea=tarea))


def guardar_resumen(cid, texto, hasta):
    _cambiar(cid, lambda c: c.update(resumen=str(texto or ""), resumen_hasta=int(hasta)))


def guardar_resultado(cid, tarea_id, res):
    if not id_valido(tarea_id):
        raise ValueError("Esa tarea no existe.")
    limpio = {"word": str(res["word"]) if res.get("word") else None, "carpeta": str(res.get("carpeta") or ""),
              "capturas": [str(x) for x in (res.get("capturas") or [])][:4]}
    _cambiar(cid, lambda c: c.setdefault("resultados", {}).__setitem__(tarea_id, limpio))


def resultado(cid, tarea_id):
    if not id_valido(tarea_id):
        return None
    return (cargar(cid).get("resultados") or {}).get(tarea_id)


# ---------------------------------------------------------------- adjuntos

def _adjuntos(cid):
    if not id_valido(cid):
        raise ValueError("Esa conversación no existe.")
    return _dir(carpeta() / "adjuntos" / cid)


def _nombre(nombre):
    n = Path(str(nombre or "").replace("\\", "/")).name
    n = "".join(ch for ch in n if ch.isprintable()).strip()[:120]
    return peligro.quitar_claves(n) or "adjunto"


def _firma(datos):
    for firma, mime, ext in FIRMAS:
        if datos.startswith(firma):
            return mime, ext
    return None, None


def _xml(zf, nombre):
    """El XML de dentro del .docx/.odt, con topes: ni gigante ni con entidades propias (las bombas de XML)."""
    try:
        info = zf.getinfo(nombre)
    except KeyError:
        raise ValueError(E_VACIO) from None
    if info.file_size > MAX_XML:
        raise ValueError(E_GRANDE)
    datos = zf.read(info)
    if len(datos) > MAX_XML:
        raise ValueError(E_GRANDE)
    if b"<!DOCTYPE" in datos[:4096] or b"<!ENTITY" in datos:
        raise ValueError(E_VACIO)
    try:
        return ET.fromstring(datos)
    except ET.ParseError:
        raise ValueError(E_VACIO) from None


class _Tope:
    """Las letras que aún caben al leer un .docx/.odt. Se cuenta MIENTRAS se lee, no al final: un XML diminuto puede pedir
    millones de espacios (bomba), y así nunca se junta más de `TOPE_LECTURA`. Lo que no cabe se deja de leer."""

    def __init__(self, tope=TOPE_LECTURA):
        self.quedan = tope

    def lleno(self):
        return self.quedan <= 0

    def pon(self, trozos, s):
        """Añade a `trozos` lo que quepa de `s` y lo descuenta."""
        if s and self.quedan > 0:
            s = s[:self.quedan]
            self.quedan -= len(s)
            trozos.append(s)

    def linea(self, lineas, s):
        """Una línea entera ya montada (las barras de una tabla también cuentan)."""
        self.pon(lineas, s)
        self.quedan -= 1          # el salto de línea


def _espacios(valor):
    """Los espacios de un <text:s text:c="N"/>: N con tope (MAX_ESPACIOS); si N no es un número, uno."""
    try:
        n = int(str(valor).strip() or "1")
    except ValueError:
        n = 1
    return " " * max(0, min(n, MAX_ESPACIOS))


W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _docx(zf):
    root = _xml(zf, "word/document.xml")
    imagenes = len(root.findall(f".//{W}drawing")) + len(root.findall(f".//{W}pict"))
    lineas, tope = [], _Tope()

    def parrafo(p):
        trozos = []
        for el in p.iter():
            if tope.lleno():
                break
            if el.tag == W + "t":
                tope.pon(trozos, el.text or "")
            elif el.tag == W + "tab":
                tope.pon(trozos, "\t")
            elif el.tag in (W + "br", W + "cr"):
                tope.pon(trozos, "\n")
        return "".join(trozos)

    def bloques(padre):
        for el in padre if padre is not None else ():
            if tope.lleno():
                return
            if el.tag == W + "p":
                lineas.append(parrafo(el))
                tope.quedan -= 1
            elif el.tag == W + "tbl":
                for fila in el.findall(W + "tr"):
                    if tope.lleno():
                        return
                    celdas = []
                    for c in fila.findall(W + "tc"):
                        if tope.lleno():
                            break
                        celdas.append(" ".join(t for t in (parrafo(p).strip() for p in c.iter(W + "p")) if t))
                        tope.quedan -= 3      # « | »
                    lineas.append(" | ".join(celdas))
                    tope.quedan -= 1
            elif el.tag == W + "sdt":
                bloques(el.find(W + "sdtContent"))

    bloques(root.find(W + "body"))
    return "\n".join(lineas), imagenes


T = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
TB = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
OF = "{urn:oasis:names:tc:opendocument:xmlns:office:1.0}"
DR = "{urn:oasis:names:tc:opendocument:xmlns:drawing:1.0}"


def _odt(zf):
    root = _xml(zf, "content.xml")
    imagenes = len(root.findall(f".//{DR}image"))
    lineas, tope = [], _Tope()

    def texto(el):
        trozos = []
        tope.pon(trozos, el.text or "")
        for h in el:
            if tope.lleno():
                break
            if h.tag == T + "s":
                tope.pon(trozos, _espacios(h.get(T + "c", "1")))
            elif h.tag == T + "tab":
                tope.pon(trozos, "\t")
            elif h.tag == T + "line-break":
                tope.pon(trozos, "\n")
            else:
                trozos.append(texto(h))         # (lo de dentro ya se ha descontado)
            tope.pon(trozos, h.tail or "")
        return "".join(trozos)

    def filas(tabla):
        for el in tabla:
            if el.tag == TB + "table-row":
                yield el
            elif el.tag in (TB + "table-header-rows", TB + "table-rows", TB + "table-row-group"):
                yield from filas(el)

    def bloques(padre):
        for el in padre if padre is not None else ():
            if tope.lleno():
                return
            if el.tag in (T + "p", T + "h"):
                lineas.append(texto(el))
                tope.quedan -= 1
            elif el.tag == TB + "table":
                for fila in filas(el):
                    if tope.lleno():
                        return
                    celdas = []
                    for c in fila:
                        if tope.lleno():
                            break
                        if c.tag == TB + "table-cell":
                            celdas.append(" ".join(t for t in (texto(p).strip() for p in c.iter() if p.tag in (T + "p", T + "h"))
                                                   if t))
                            tope.quedan -= 3      # « | »
                    lineas.append(" | ".join(celdas))
                    tope.quedan -= 1
            elif el.tag in (T + "list", T + "list-item", T + "list-header", T + "section"):
                bloques(el)

    cuerpo = root.find(f"{OF}body")
    bloques(cuerpo.find(f"{OF}text") if cuerpo is not None else None)
    return "\n".join(lineas), imagenes


def _oficina(datos, lector):
    try:
        with zipfile.ZipFile(io.BytesIO(datos)) as zf:
            return lector(zf)
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, EOFError, RuntimeError, NotImplementedError):
        raise ValueError(E_VACIO) from None


def _plano(datos):
    """El texto de un .txt/.md: UTF-8 (con o sin BOM), UTF-16 con BOM (el «Unicode» del Bloc de notas) o latin-1. Si al final
    lleva caracteres nulos, no es texto (o es UTF-16 sin BOM): mejor decirlo que guardar basura."""
    if datos.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            texto = datos.decode("utf-16")          # el BOM dice el orden de los bytes, y se quita solo
        except UnicodeDecodeError:
            raise ValueError(E_VACIO) from None
    else:
        if datos.startswith(b"\xef\xbb\xbf"):
            datos = datos[3:]
        try:
            texto = datos.decode("utf-8")
        except UnicodeDecodeError:
            texto = datos.decode("latin-1")
    if "\x00" in texto:
        raise ValueError(E_VACIO)
    return texto


def _pdf(ruta):
    if not hay_pdf():
        raise ValueError(E_PDF)
    try:
        p = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", "-l", "40", str(ruta), "-"],
                           capture_output=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError(E_VACIO) from None
    if p.returncode != 0:
        raise ValueError(E_VACIO)
    return p.stdout.decode("utf-8", "replace")


def _ordenar(texto):
    """Sin espacios al final de cada línea ni montones de líneas en blanco: lo mismo, en menos letras."""
    texto = "\n".join(linea.rstrip() for linea in texto.replace("\r\n", "\n").replace("\r", "\n").split("\n"))
    return re.sub(r"\n{3,}", "\n\n", texto).strip()


def _meta_imagen(cid, datos, nombre, mime, ext):
    aid = secrets.token_hex(6)
    base = _adjuntos(cid)
    _escribir(base / f"{aid}{ext}", datos)
    meta = {"id": aid, "nombre": nombre, "clase": "imagen", "mime": mime, "bytes": len(datos), "chars": 0, "aviso": "",
            "clave_quitada": False}
    _json(base / f"{aid}.json", meta)
    return meta


def adjunto_guardar(cid, nombre, datos):
    """Lee el adjunto en el PC (nada sale de aquí) y guarda su texto ya sin claves. Devuelve la meta; ValueError con el texto
    para el alumno si no se puede."""
    if not _ruta(cid).exists():
        raise FileNotFoundError(cid)
    datos = bytes(datos or b"")
    if len(datos) > MAX_ADJUNTO:
        raise ValueError(E_GRANDE)
    nombre = _nombre(nombre)
    if not datos.strip():
        raise ValueError(E_VACIO)
    mime, ext = _firma(datos)
    if mime:
        return _meta_imagen(cid, datos, nombre, mime, ext)
    sufijo = Path(nombre).suffix.lower()
    tipo = TIPOS.get(sufijo)
    if tipo is None:
        raise ValueError(E_TIPO)
    if tipo == "imagen":            # dice .png o .jpg pero por dentro no lo es
        raise ValueError(E_VACIO)
    aid = secrets.token_hex(6)
    base = _adjuntos(cid)
    original = base / f"{aid}{sufijo}"
    imagenes = 0
    if tipo == "texto":
        texto = _plano(datos)
    elif tipo == "docx":
        texto, imagenes = _oficina(datos, _docx)
    elif tipo == "odt":
        texto, imagenes = _oficina(datos, _odt)
    else:
        if not datos.startswith(b"%PDF"):
            raise ValueError(E_VACIO)
        if not hay_pdf():
            raise ValueError(E_PDF)
        _escribir(original, datos)
        try:
            texto = _pdf(original)
        except ValueError:
            original.unlink(missing_ok=True)
            raise
    texto = _ordenar(texto)
    if not texto:
        original.unlink(missing_ok=True)
        raise ValueError(E_VACIO)
    sin_claves = peligro.quitar_claves(texto)
    quitada = sin_claves != texto
    avisos = []
    if imagenes:
        avisos.append(f"tiene {imagenes} imágenes que no puedo leer" if imagenes > 1 else "tiene 1 imagen que no puedo leer")
    if len(sin_claves) > AVISO_CORTE:
        avisos.append(A_CORTE)
    if quitada:
        avisos.append(A_CLAVE)
        original.unlink(missing_ok=True)      # el archivo tal cual llevaría la clave: solo se queda el texto ya limpio
    elif not original.exists() and sufijo != ".txt":       # (de un .txt, el original es el propio texto)
        _escribir(original, datos)
    texto = sin_claves[:TOPE_TEXTO]
    _escribir(base / f"{aid}.txt", texto)
    meta = {"id": aid, "nombre": nombre, "clase": "texto", "mime": "text/plain", "bytes": len(datos), "chars": len(texto),
            "aviso": "; ".join(avisos), "clave_quitada": quitada}
    _json(base / f"{aid}.json", meta)
    return meta


def adjunto_meta(cid, aid):
    if not id_valido(aid):
        raise FileNotFoundError(str(aid))
    return json.loads((_adjuntos(cid) / f"{aid}.json").read_text(encoding="utf-8"))


def adjunto_texto(cid, aid):
    meta = adjunto_meta(cid, aid)
    if meta.get("clase") != "texto":
        raise ValueError("Ese adjunto es una imagen.")
    return (_adjuntos(cid) / f"{aid}.txt").read_text(encoding="utf-8")


def adjunto_bytes(cid, aid):
    meta = adjunto_meta(cid, aid)
    if meta.get("clase") != "imagen":
        raise ValueError("Ese adjunto no es una imagen.")
    ext = ".png" if meta.get("mime") == "image/png" else ".jpg"
    return (_adjuntos(cid) / f"{aid}{ext}").read_bytes(), meta["mime"]


def imagen_guardar(cid, png, nombre):
    """Para las pantallas y salidas que enseña el agente: se guardan como un adjunto de imagen (la página las pide por id)."""
    datos = bytes(png or b"")
    mime, ext = _firma(datos)
    if not mime:
        raise ValueError("Eso no es una imagen.")
    return _meta_imagen(cid, datos, _nombre(nombre), mime, ext)


# ---------------------------------------------------------------- ajustes del Asistente

def ajustes():
    try:
        d = json.loads((carpeta() / "ajustes.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    out = dict(AJUSTES)
    if isinstance(d, dict):
        if d.get("arranque") in ("cuenta", "clic"):
            out["arranque"] = d["arranque"]
        if isinstance(d.get("segundos"), int) and not isinstance(d["segundos"], bool) and 3 <= d["segundos"] <= 15:
            out["segundos"] = d["segundos"]
        if isinstance(d.get("buscar"), bool):
            out["buscar"] = d["buscar"]
        if isinstance(d.get("ordenador"), bool):
            out["ordenador"] = d["ordenador"]
    return out


def guardar_ajustes(d):
    """Solo cambia lo que viene; lo que no vale se rechaza entero (ValueError) para que la página no crea que se ha guardado."""
    with _CERROJO:
        nuevo = ajustes()
        if "arranque" in d:
            if d["arranque"] not in ("cuenta", "clic"):
                raise ValueError("El arranque tiene que ser «cuenta» o «clic».")
            nuevo["arranque"] = d["arranque"]
        if "segundos" in d:
            s = d["segundos"]
            if isinstance(s, bool) or not isinstance(s, (int, float)) or s != int(s) or not 3 <= s <= 15:
                raise ValueError("La cuenta atrás tiene que ser de 3 a 15 segundos.")
            nuevo["segundos"] = int(s)
        if "buscar" in d:
            if not isinstance(d["buscar"], bool):
                raise ValueError("«Buscar» tiene que ser sí o no.")
            nuevo["buscar"] = d["buscar"]
        if "ordenador" in d:
            if not isinstance(d["ordenador"], bool):
                raise ValueError("«Trabajar en mi ordenador» tiene que ser sí o no.")
            nuevo["ordenador"] = d["ordenador"]
        _json(carpeta() / "ajustes.json", nuevo)
        return nuevo


def hay_pdf():
    return bool(shutil.which("pdftotext"))


# ---------------------------------------------------------------- el canal de eventos

class Canal:
    """Eventos del agente para la página. Cada uno lleva un número (`seq`) que solo crece en toda la app; la página pide «lo
    que haya después del N». Los persistentes también van al disco (los ve quien abre la conversación más tarde); los de paso
    (texto saliendo, «Pensando…», fin de turno) solo viven aquí."""

    def __init__(self):
        self._cond = threading.Condition()
        # el número empieza en la hora en milésimas: tras reiniciar el servidor sigue siendo mayor que los ya repartidos
        self._base = int(time.time() * 1000)
        self._seq = self._base
        self._mem = {}             # conv -> deque de eventos
        self._perdidos = {}        # conv -> seq del último evento que ya no cabe en memoria
        self._parcial = {}         # conv -> {"id", "texto"} de la respuesta que va saliendo

    def emitir(self, cid, ev):
        ev = {**ev, "conv": cid, "t": _ahora()}
        tipo = ev.get("tipo")
        with _CERROJO:
            with self._cond:
                self._seq += 1
                ev["seq"] = self._seq
            if tipo not in NO_PERSISTENTES:
                self._persistir(cid, ev)
            with self._cond:
                cola = self._mem.setdefault(cid, collections.deque())
                cola.append(ev)
                while len(cola) > EN_MEMORIA:
                    self._perdidos[cid] = cola.popleft()["seq"]
                self._apuntar_parcial(cid, ev)
                self._cond.notify_all()
        return dict(ev)

    def _persistir(self, cid, ev):
        def cambio(conv):
            msgs = conv.setdefault("mensajes", [])
            if ev.get("id") is not None:
                for k, m in enumerate(msgs):
                    if isinstance(m, dict) and m.get("id") == ev["id"]:
                        msgs[k] = ev
                        break
                else:
                    msgs.append(ev)
            else:
                msgs.append(ev)
            if ev.get("tipo") == "alumno" and not conv.get("titulo"):
                conv["titulo"] = _titulo(ev.get("texto"))[:60]
        try:
            _cambiar(cid, cambio)
        except (FileNotFoundError, ValueError):
            pass            # la conversación ya no existe (o el id no vale): el evento solo se reparte

    def _apuntar_parcial(self, cid, ev):
        tipo = ev.get("tipo")
        if tipo == "trozo":
            p = self._parcial.get(cid)
            if not p or p["id"] != ev.get("id"):
                p = self._parcial[cid] = {"id": ev.get("id"), "texto": ""}
            p["texto"] = (p["texto"] + str(ev.get("texto") or ""))[-3000:]
        elif tipo in ("respuesta", "fin_turno", "error") and cid in self._parcial:
            if tipo != "respuesta" or self._parcial[cid]["id"] == ev.get("id"):
                del self._parcial[cid]

    def leer(self, cid, desde, espera):
        """Los eventos de esa conversación con seq > desde. Si no hay ninguno, espera hasta `espera` segundos a que llegue
        alguno. Si la página pide desde un punto que ya no está en memoria, se le dice que recargue."""
        limite = time.monotonic() + max(0.0, float(espera))
        desde = int(desde)
        with self._cond:
            while True:
                if (desde and desde < self._base) or desde < self._perdidos.get(cid, 0):
                    return [{"tipo": "recargar", "conv": cid, "seq": self._seq, "t": _ahora()}]
                evs = [dict(e) for e in self._mem.get(cid, ()) if e["seq"] > desde]
                falta = limite - time.monotonic()
                if evs or falta <= 0:
                    return evs
                self._cond.wait(falta)

    def espera_al_alumno(self, cid, tarea=None):
        """¿El turno de esa conversación está parado en una tarjeta que espera un clic del alumno, tal como la ve la
        página? La cuenta atrás que espera «Empezar» (cuenta «contando» que no arranca sola) o la tarjeta de permiso
        («¿Lo hago?», confirmar «esperando»). Cuenta la última versión de cada evento desde el último fin de turno (lo de
        un turno ya acabado no espera a nadie) y, si se da `tarea`, solo los de esa tarea. La cuenta «auto» no espera al
        alumno: arranca sola. El servidor lo usa para no quedarse abierto para siempre con la ventana cerrada (N1)."""
        with self._cond:
            evs = list(self._mem.get(cid, ()))
        vivos = {}
        for ev in evs:
            if ev.get("tipo") == "fin_turno":
                vivos.clear()
            elif ev.get("tipo") in ("cuenta", "confirmar") and ev.get("id") is not None:
                vivos[ev["id"]] = ev
        for ev in vivos.values():
            if tarea and ev.get("tarea") not in (None, tarea):
                continue
            if ev.get("tipo") == "cuenta" and ev.get("estado") == "contando" and ev.get("modo") != "auto":
                return True
            if ev.get("tipo") == "confirmar" and ev.get("estado") == "esperando":
                return True
        return False

    def ultimo(self):
        with self._cond:
            return self._seq

    def parcial(self, cid):
        with self._cond:
            p = self._parcial.get(cid)
            return dict(p) if p else None

    def olvidar(self, cid):
        with self._cond:
            self._mem.pop(cid, None)
            self._perdidos.pop(cid, None)
            self._parcial.pop(cid, None)


CANAL = Canal()
