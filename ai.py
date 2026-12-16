"""IA de apoyo: solo se la llama cuando un paso falla y no tiene plan B.

Prueba por orden los servicios activados en el archivo de claves y se queda con el primero
que conteste. Todos hablan el mismo formato (el de «chat completions»), también Ollama en local.
La IA nunca escribe comandas: solo puede elegir una acción de una lista corta y segura.
"""
import base64
import json
import os
import re
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

CONF = Path(os.environ.get("SCRIPTS_ASIX_IA", Path.home() / ".config" / "scripts-asix-ia.json"))

# model vacío = se elige solo (el primero instalado en Ollama, o uno gratuito en OpenRouter)
DEFAULT = {
    "_ayuda": "Pon tu clave entre las comillas de 'key' y cambia 'on' a true. Ollama no necesita clave. "
              "Se prueban por orden, de arriba abajo. Si un modelo deja de existir, cambia 'model'. "
              "'vision': true indica que ese modelo sabe mirar imágenes (hace falta para los iconos).",
    "servicios": [
        {"name": "Ollama (en este ordenador)", "on": True, "url": "http://127.0.0.1:11434/v1", "key": "", "model": ""},
        {"name": "Gemini", "on": False, "vision": True, "url": "https://generativelanguage.googleapis.com/v1beta/openai", "key": "", "model": "gemini-2.5-flash"},
        {"name": "OpenRouter", "on": False, "url": "https://openrouter.ai/api/v1", "key": "", "model": ""},
        {"name": "Groq", "on": False, "url": "https://api.groq.com/openai/v1", "key": "", "model": "llama-3.3-70b-versatile"},
        {"name": "Cerebras", "on": False, "url": "https://api.cerebras.ai/v1", "key": "", "model": "llama-3.3-70b"},
        {"name": "NVIDIA", "on": False, "url": "https://integrate.api.nvidia.com/v1", "key": "", "model": "meta/llama-3.3-70b-instruct"},
        {"name": "SambaNova", "on": False, "url": "https://api.sambanova.ai/v1", "key": "", "model": "Meta-Llama-3.3-70B-Instruct"},
        {"name": "Mistral", "on": False, "url": "https://api.mistral.ai/v1", "key": "", "model": "mistral-small-latest"},
        {"name": "Cohere", "on": False, "url": "https://api.cohere.ai/compatibility/v1", "key": "", "model": "command-r-plus"},
    ],
}

VISION_RE = re.compile(r"(vl|vision|llava|gemma3|gemini|pixtral|minicpm|moondream|gpt-4o|ui-tars)", re.I)
ACTIONS = ("clic_marca", "clic_text", "doble_clic_text", "clic_dret_text", "tecla", "espera", "reintenta", "salta")
KEY_RE = re.compile(r"^[A-Za-z0-9_+]{1,40}$")

SYSTEM = """Ayudas a un programa que ejecuta, paso a paso, una práctica dentro de una máquina virtual.
Un paso ha fallado. Recibes el paso, el error, los pasos siguientes y el texto que se lee en la pantalla.
Contesta con UNA sola línea, sin explicaciones, eligiendo una de estas acciones:
clic_text "Texto exacto que se ve en pantalla"
doble_clic_text "Texto exacto que se ve en pantalla"
clic_dret_text "Texto exacto que se ve en pantalla"
tecla "Return"        (también Escape, Tab, alt+F4, ctrl+alt+t, super...)
espera "5"            (segundos, si la pantalla aún está cargando)
reintenta             (repetir el paso tal cual)
salta                 (el paso ya está hecho o no se puede hacer)
Reglas: en clic_text usa solo textos que aparezcan en la lista de pantalla, copiados tal cual.
Si hay una ventana o aviso tapando (actualizaciones, errores, «¿desea...?»), ciérrala primero.
Nunca escribas comandas ni contraseñas. Si dudas, contesta salta."""


def ensure_conf():
    """Crea el archivo de claves la primera vez, solo legible por el usuario."""
    if not CONF.exists():
        CONF.parent.mkdir(parents=True, exist_ok=True)
        CONF.write_text(json.dumps(DEFAULT, ensure_ascii=False, indent=2), encoding="utf-8")
        os.chmod(CONF, 0o600)
    return CONF


def services():
    try:
        data = json.loads(ensure_conf().read_text(encoding="utf-8"))
        return [s for s in data.get("servicios", []) if isinstance(s, dict) and s.get("url")]
    except (OSError, ValueError):
        return []


def _local(s):
    return "127.0.0.1" in s["url"] or "localhost" in s["url"]


def _get(s, path, timeout=4):
    req = urllib.request.Request(s["url"].rstrip("/") + path)
    if s.get("key"):
        req.add_header("Authorization", "Bearer " + s["key"])
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _model(s):
    """El modelo a usar; si no hay uno puesto, se busca uno disponible."""
    if s.get("model"):
        return s["model"]
    models = [str(m.get("id", "")) for m in _get(s, "/models").get("data", [])]
    if "openrouter" in s["url"]:
        models = [m for m in models if m.endswith(":free")]
    seeing = [m for m in models if VISION_RE.search(m)]      # mejor uno que sepa mirar imágenes
    return (seeing or models or [None])[0]


def _sees(s, model):
    return bool(s["vision"]) if "vision" in s else bool(VISION_RE.search(model or ""))


def status():
    """Qué servicios están listos, sin enseñar nunca las claves."""
    out = []
    for s in services():
        if not s.get("on"):
            continue
        if _local(s):
            try:
                ok = bool(_model(s))
                why = "" if ok else "no tiene ningún modelo descargado"
            except (OSError, ValueError):
                ok, why = False, "no está instalado o no está en marcha"
        else:
            ok = bool(s.get("key"))
            why = "" if ok else "falta la clave"
        try:
            sees = ok and _sees(s, s.get("model") or (_model(s) if _local(s) else ""))
        except (OSError, ValueError):
            sees = False
        out.append({"name": s.get("name", "?"), "ok": ok, "why": why, "vision": sees})
    return out


def _chat(s, messages, timeout, image=None):
    model = _model(s)
    if not model:
        raise ValueError("sin modelo")
    if image and _sees(s, model):
        url = "data:image/png;base64," + base64.b64encode(image).decode("ascii")
        messages = messages[:-1] + [{"role": "user", "content": [
            {"type": "text", "text": messages[-1]["content"]}, {"type": "image_url", "image_url": {"url": url}}]}]
    elif image:
        raise ValueError("no ve imágenes")
    body = json.dumps({"model": model, "messages": messages, "temperature": 0, "max_tokens": 600}).encode("utf-8")
    req = urllib.request.Request(s["url"].rstrip("/") + "/chat/completions", data=body,
                                 headers={"Content-Type": "application/json"})
    if s.get("key"):
        req.add_header("Authorization", "Bearer " + s["key"])
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8"))
    return data["choices"][0]["message"].get("content") or ""


def _plain(s):
    s = unicodedata.normalize("NFD", s.lower())
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in s if unicodedata.category(c) != "Mn"))


def parse(reply, screen_texts, marks=0):
    """Convierte la respuesta en (acción, argumento) o None si no es una acción permitida."""
    reply = re.sub(r"<think>.*?</think>", "", reply, flags=re.S)
    for line in reply.splitlines():
        line = line.strip().strip("`").strip()
        m = re.match(r'^([a-z_]+)(?:\s+"([^"\n]{0,200})")?\s*$', line)
        if not m or m.group(1) not in ACTIONS:
            continue
        fn, arg = m.group(1), (m.group(2) or "").strip()
        if fn in ("reintenta", "salta"):
            return fn, ""
        if fn == "clic_marca":
            if arg.isdigit() and 1 <= int(arg) <= marks:
                return fn, arg
            continue
        if not arg:
            continue
        if fn == "tecla" and not KEY_RE.match(arg):
            continue
        if fn == "espera":
            try:
                arg = str(max(1, min(60, int(float(arg)))))
            except ValueError:
                continue
        if fn.endswith("_text"):
            low = _plain(arg)
            if len(low) < 2 or not any(low in _plain(t) or (len(_plain(t)) > 3 and _plain(t) in low) for t in screen_texts):
                continue      # la IA se ha inventado un texto que no está en pantalla
        return fn, arg
    return None


VISION_EXTRA = """
Además recibes la captura de pantalla. Los iconos y botones sin texto están recuadrados en rosa con un número.
Para pulsar uno de ellos usa:  clic_marca "número"."""


def advise(step_line, error, next_lines, screen_texts, tried, image=None, marks=0):
    """Pregunta a la IA qué hacer. Devuelve (acción, argumento, servicio) o (None, None, motivo)."""
    ready = [s for s in services() if s.get("on") and (_local(s) or s.get("key"))]
    if not ready:
        return None, None, "no hay ninguna IA configurada"
    user = (f"Paso que ha fallado: {step_line}\nError: {error}\n"
            f"Pasos siguientes: {' / '.join(next_lines) or '(ninguno)'}\n"
            f"Ya probado sin éxito: {', '.join(tried) or 'nada'}\n"
            "Textos que se leen en la pantalla, de arriba abajo:\n- " + "\n- ".join(screen_texts[:120]))
    last = "ninguna IA ha contestado"
    for s in ready:
        try:
            see = bool(image) and _sees(s, s.get("model") or _model(s))
            messages = [{"role": "system", "content": SYSTEM + (VISION_EXTRA if see else "")},
                        {"role": "user", "content": user}]
            got = parse(_chat(s, messages, 120 if _local(s) else 30, image if see else None),
                        screen_texts, marks if see else 0)
        except urllib.error.HTTPError as e:
            last = f"{s.get('name')}: respuesta {e.code}" + (" (cupo agotado)" if e.code == 429 else "")
            continue
        except (OSError, ValueError, KeyError, IndexError) as e:
            last = f"{s.get('name')}: no responde ({type(e).__name__})"
            continue
        if got:
            return got[0], got[1], s.get("name", "IA")
        last = f"{s.get('name')}: respuesta no válida"
    return None, None, last


def find_icon(description, image, marks, labels=None):
    """Pregunta a una IA qué número de recuadro es el icono descrito. Devuelve (n, servicio) o (None, motivo).

    Con vista mira la captura numerada. Sin vista también sirve si se han leído rótulos: elige entre ellos."""
    ready = [s for s in services() if s.get("on") and (_local(s) or s.get("key"))]
    labels = labels or {}
    listed = "\n".join(f"{n}: {t[:60]}" for n, t in sorted(labels.items()))
    last = "no hay ninguna IA configurada"
    for s in ready:
        try:
            see = _sees(s, s.get("model") or _model(s))
            if not see and not labels:
                last = f"{s.get('name')}: no ve imágenes y no hay rótulos que darle"
                continue
            if see:
                system = ("Recibes una captura de pantalla con los iconos y botones sin texto recuadrados en rosa y numerados. "
                          "Te describen un icono. Contesta SOLO con el número de su recuadro, o 0 si no está.")
                user = f"Icono buscado: {description}\nHay {marks} recuadros." + (
                    f"\nRótulos que muestra el sistema en algunos de ellos:\n{listed}" if listed else "")
            else:
                system = ("Te dan una lista numerada con los rótulos (tooltips) de los iconos de una pantalla, en castellano, "
                          "catalán o inglés, a veces con ruido. Te describen un icono. Contesta SOLO con el número del que "
                          "corresponde, o 0 si ninguno corresponde claramente.")
                user = f"Icono buscado: {description}\nRótulos:\n{listed}"
            reply = _chat(s, [{"role": "system", "content": system}, {"role": "user", "content": user}],
                          120 if _local(s) else 30, image if see else None)
        except urllib.error.HTTPError as e:
            last = f"{s.get('name')}: respuesta {e.code}"
            continue
        except (OSError, ValueError, KeyError, IndexError) as e:
            last = f"{s.get('name')}: no responde ({type(e).__name__})"
            continue
        m = re.search(r"\d+", re.sub(r"<think>.*?</think>", "", reply, flags=re.S))
        if m and 1 <= int(m.group()) <= marks and (see or int(m.group()) in labels):
            return int(m.group()), s.get("name", "IA")
        last = f"{s.get('name')}: dice que no lo ve"
    return None, last
