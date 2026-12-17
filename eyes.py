"""El «ojo» local: un modelo pequeño que mira una captura y dice dónde está lo que se busca.

Funciona en este ordenador, sin internet y sin claves: el modelo Holo2-4B servido por llama.cpp.
Solo propone un punto; quien decide si vale es el motor (lo confirma con el rótulo del sistema cuando lo hay).

Qué hace falta (se instala una vez, ver README):
  - el programa `llama` (llama.cpp) en ~/.local/bin
  - los dos archivos .gguf del modelo en ~/.local/share/scripts-asix/modelos/
Si falta algo, el ojo simplemente no está y la aplicación sigue como siempre.
"""
import atexit
import base64
import io
import json
import math
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

MODELS = Path(os.environ.get("SCRIPTS_ASIX_MODELS", Path.home() / ".local" / "share" / "scripts-asix" / "modelos"))
PORT = int(os.environ.get("SCRIPTS_ASIX_EYE_PORT", "8791"))
# SCRIPTS_ASIX_EYE=off lo apaga; SCRIPTS_ASIX_EYE=http://host:puerto usa un servidor que ya está en marcha
MODE = os.environ.get("SCRIPTS_ASIX_EYE", "")
URL = MODE if MODE.startswith("http") else f"http://127.0.0.1:{PORT}"
NAME = "ojo"

SCHEMA = {"type": "object", "properties": {"x": {"type": "integer", "minimum": 0, "maximum": 1000},
                                           "y": {"type": "integer", "minimum": 0, "maximum": 1000}}, "required": ["x", "y"]}
# el modelo está entrenado con esta frase y contesta en milésimas del ancho y del alto
PROMPT = ("Localize an element on the GUI image according to the provided target and output a click position.\n"
          " * You must output a valid JSON following the format: " + json.dumps(SCHEMA) + "\n Your target is:\n")
TRANSLATE = ("You translate names of desktop icons, buttons and tooltips (Catalan or Spanish) into the usual English "
             "name of that UI element. Reply with the English name only, 1 to 4 words, no quotes.")

_proc = None
_lock = threading.Lock()
_failed_at = 0.0
_stuck = False      # el modelo se ha quedado colgado sin poder cerrarlo (tarjeta gráfica que no responde): no se reintenta


def binary():
    for p in (shutil.which("llama"), Path.home() / ".local" / "bin" / "llama", Path.home() / ".llama-app" / "llama"):
        if p and Path(p).is_file():
            return str(p)
    return None


def files():
    """(modelo, parte que ve) o None si no están los dos."""
    if not MODELS.is_dir():
        return None
    ggufs = sorted(MODELS.glob("*.gguf"))
    proj = [f for f in ggufs if "mmproj" in f.name.lower()]
    main = [f for f in ggufs if "mmproj" not in f.name.lower()]
    return (main[0], proj[0]) if main and proj else None


def installed():
    return MODE != "off" and (MODE.startswith("http") or bool(binary() and files()))


def up(timeout=1.5):
    try:
        with urllib.request.urlopen(URL + "/health", timeout=timeout) as r:
            return r.status == 200
    except (OSError, ValueError):
        return False


def start(wait=90):
    """Pone el modelo en marcha si no lo está. Tarda unos 20 s la primera vez; después contesta en décimas."""
    global _proc, _failed_at
    if MODE == "off" or _stuck:
        return False
    if up():
        return True
    if MODE.startswith("http") or not installed() or time.time() - _failed_at < 300:
        return False
    with _lock:
        if up():
            return True
        model, proj = files()
        log = open(MODELS / "llama.log", "wb")       # de cero cada vez: si no, crece sin parar
        try:
            _proc = subprocess.Popen(
                [binary(), "serve", "-m", str(model), "--mmproj", str(proj), "--host", "127.0.0.1", "--port", str(PORT),
                 "-ngl", "99", "-c", "6144", "-np", "1", "--image-max-tokens", "4096", "--reasoning", "off", "--no-webui",
                 "--alias", NAME, "--sleep-idle-seconds", "900"],
                stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            _failed_at = time.time()
            return False
        atexit.register(stop)
        end = time.time() + wait
        while time.time() < end:
            if _proc.poll() is not None:
                break
            if up():
                return True
            time.sleep(0.5)
        stop()
        _failed_at = time.time()      # no ha arrancado (¿sin memoria en la gráfica?): no se reintenta en un rato
        return False


def stop():
    global _proc, _stuck
    if _proc and _proc.poll() is None:
        _proc.terminate()
        try:
            _proc.wait(8)
        except subprocess.TimeoutExpired:
            _proc.kill()
            try:
                _proc.wait(3)
            except subprocess.TimeoutExpired:
                _stuck = True      # ni a la fuerza: está atascado dentro del controlador de la gráfica. Arrancar otro
                # dejaría otro proceso igual de colgado, así que en esta sesión ya no se intenta más.
    _proc = None


def status():
    if MODE == "off":
        return {"ok": False, "why": "apagado"}
    if _stuck:
        return {"ok": False, "why": "la tarjeta gráfica no responde: reinicia el ordenador"}
    if not installed():
        return {"ok": False, "why": "no está instalado"}
    f = files()
    return {"ok": True, "running": up(), "model": f[0].name if f else URL}


def _post(body, timeout):
    req = urllib.request.Request(URL + "/v1/chat/completions", json.dumps(body).encode("utf-8"),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))["choices"][0]["message"].get("content") or ""


def _fit(img, max_tokens=4096, factor=32):
    """El modelo mira la imagen en cuadritos de 32 px: se ajusta a múltiplos de 32 sin pasarse de tamaño."""
    from PIL import Image
    w, h = img.size
    W, H = max(factor, round(w / factor) * factor), max(factor, round(h / factor) * factor)
    if W * H > max_tokens * factor * factor:
        beta = math.sqrt(w * h / (max_tokens * factor * factor))
        W, H = math.floor(w / beta / factor) * factor, math.floor(h / beta / factor) * factor
    return img if (W, H) == (w, h) else img.resize((W, H), Image.LANCZOS)


def _point(img, target, timeout=40):
    buf = io.BytesIO()
    _fit(img).save(buf, "PNG")
    body = {"model": NAME, "temperature": 0, "max_tokens": 40,
            "messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")}},
                {"type": "text", "text": PROMPT + target}]}],
            "response_format": {"type": "json_schema", "json_schema": {"name": "click", "schema": SCHEMA}}}
    return parse_point(_post(body, timeout))


def parse_point(text):
    """(x, y) en milésimas a partir de la respuesta del modelo, o None."""
    m = re.search(r'"x"\s*:\s*(\d+(?:\.\d+)?)\D+?"y"\s*:\s*(\d+(?:\.\d+)?)', text or "", re.S) or \
        re.search(r"\(?\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*\)?", text or "")
    if not m:
        return None
    x, y = float(m.group(1)), float(m.group(2))
    return (x, y) if 0 <= x <= 1000 and 0 <= y <= 1000 else None


def zoom_box(x, y, size):
    """Recorte alrededor de un punto para la segunda mirada: un tercio de la pantalla, como mínimo 640×416."""
    W, H = size
    cw, ch = min(W, max(640, W // 3)), min(H, max(416, H // 3))
    x0, y0 = int(min(max(0, x - cw / 2), W - cw)), int(min(max(0, y - ch / 2), H - ch))
    return x0, y0, cw, ch


def locate(png, target):
    """Dónde está «target» en la captura: {"x", "y", "first": (x, y)} en píxeles, o None.

    Mira dos veces: la pantalla entera y, después, un recorte ampliado alrededor de lo que ha señalado.
    «first» es la primera mirada: si las dos caen lejos una de otra, el modelo duda."""
    from PIL import Image
    if not start():
        return None
    try:
        img = Image.open(io.BytesIO(png)).convert("RGB")
        W, H = img.size
        p = _point(img, target)
        if not p:
            return None
        x, y = p[0] / 1000 * W, p[1] / 1000 * H
        first = (x, y)
        x0, y0, cw, ch = zoom_box(x, y, (W, H))
        crop = img.crop((x0, y0, x0 + cw, y0 + ch))
        if cw < 1280:
            crop = crop.resize((cw * 2, ch * 2), Image.LANCZOS)
        p2 = _point(crop, target)
        if p2:
            x, y = x0 + p2[0] / 1000 * cw, y0 + p2[1] / 1000 * ch
        return {"x": x, "y": y, "first": first}
    except (OSError, ValueError, KeyError, IndexError):
        return None


def english(name):
    """El nombre en inglés de un icono o botón, que es como mejor lo entiende el modelo. None si no sale nada fiable."""
    if not start():
        return None
    try:
        out = _post({"model": NAME, "temperature": 0, "max_tokens": 16,
                     "messages": [{"role": "system", "content": TRANSLATE}, {"role": "user", "content": name}]}, 30)
    except (OSError, ValueError, KeyError, IndexError):
        return None
    out = out.strip().strip("\"'.").strip()
    if not out or len(out.split()) > 5 or len(out) > 40 or "\n" in out or out.lower() == str(name).strip().lower():
        return None
    return out


# ---------------------------------------------------------------- traducir nombres (para el rescate)

TRANSLATE_UI = ("You translate short labels of desktop user interfaces (buttons, menu entries, window titles, settings sections). "
                "The label may be written in Catalan, Spanish or English. Say how that same button or entry is called on a Spanish "
                "(Spain) Windows or Ubuntu desktop, and on an English one. Give 1 to 3 likely names for each language, the most usual first.")
_NAMES = {"type": "array", "items": {"type": "string", "maxLength": 50}, "minItems": 1, "maxItems": 3}
TRANSLATE_SCHEMA = {"type": "object", "properties": {"es": _NAMES, "en": _NAMES}, "required": ["es", "en"]}


def _json(body, timeout):
    try:
        return json.loads(_post(body, timeout))
    except (OSError, ValueError, KeyError, IndexError):
        return None


def translate(label):
    """Cómo se llama ese botón o menú en un escritorio en castellano y en uno en inglés: [castellano, inglés] (o []).

    Se pide una lista de nombres porque así acierta más, pero solo se usa el primero de cada idioma: los demás son
    relleno («Sistema» → «Configuración»). Medido con 47 rótulos (39 en catalán o inglés y 8 ya en castellano): 43 bien."""
    if not start():
        return []
    out = _json({"model": NAME, "temperature": 0, "max_tokens": 120,
                 "messages": [{"role": "system", "content": TRANSLATE_UI}, {"role": "user", "content": str(label)[:80]}],
                 "response_format": {"type": "json_schema", "json_schema": {"name": "names", "schema": TRANSLATE_SCHEMA}}}, 30) or {}
    names = [str((out.get(lang) or [""])[0]).strip() for lang in ("es", "en")]
    return list(dict.fromkeys(n for n in names if n))
