"""Dobles para probar el Asistente sin IA de verdad, sin VirtualBox y sin internet (CONTRATOS §T).

Se importa DESPUÉS de `testkit` (que manda datos y claves a una carpeta temporal):

    import testkit
    import testkit_asistente as tka

- `FakeMotor`: un servidor HTTP de mentira en 127.0.0.1 que habla como NVIDIA (/chat/completions con SSE) y como Gemini
  nativa (streamGenerateContent?alt=sse). Sirve para probar el código de red de verdad de `motores.py`.
  También hace de IA integrada (un Ollama: /api/chat en NDJSON) con su plan `local`.
- `servicios_falsos`: un archivo de claves temporal con claves «clave-de-prueba-…» (y, con `local=True`, la IA
  integrada «instalada» de mentira, sin procesos ni descargas).
- `conversar_por_guion`: cambia `motores.conversar` por un guion (para probar el agente sin red).
- `RunFalso` y `PuestoFalso`: imitan lo que el agente lee de `engine.Run` y de `server.Puesto`.

Cada doble importa dentro lo que usa del programa: así `import testkit_asistente` no arrastra nada.
"""
import contextlib
import copy
import http.server
import io
import json
import secrets
import threading
import time
from pathlib import Path

import testkit

TMP = testkit.TMP


# ---------------------------------------------------------------- un servicio de IA de mentira (NVIDIA y Gemini)

def _trocear(texto, n=3):
    """El texto en `n` trozos seguidos (menos si es muy corto)."""
    texto = str(texto)
    if not texto:
        return []
    n = max(1, min(n, len(texto)))
    paso = -(-len(texto) // n)
    return [texto[k:k + paso] for k in range(0, len(texto), paso)]


def _cuerpo_429(retry, dia):
    """Un 429 como los de Google: el tipo de cupo va en el nombre del cupo (por minuto o por día) y la espera en RetryInfo."""
    cupo = "GenerateRequestsPerDayPerProjectPerModel-FreeTier" if dia else "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"
    return {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED",
                      "message": "You exceeded your current limit. Please retry later.",
                      "details": [{"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [{"quotaId": cupo}]},
                                  {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": f"{retry}s"}]}}


class FakeMotor:
    """Servidor de mentira. Cada lista (`nvidia`, `gemini`) se gasta en orden, una entrada por petición a ese servicio
    (las de imagen de Gemini, que van por su capa compatible con OpenAI, también gastan de `gemini`). Lista vacía → 500
    {"error": "plan agotado"}. Entradas:

        "texto"                              SSE en 3 trozos y fin normal
        {"trozos": [..]}                     SSE con esos trozos
        {"status": 429, "retry": 40, "dia": False}   429 del minuto (retryDelay 40 s), o del día con dia=True
        {"status": 401|403|404|500, "cuerpo": {...}} ese error (302 lleva Location a otro sitio)
        {"espera": 3.0, ...}                 tarda eso antes del primer byte
        {"cortar_tras": 2, ...}              corta la conexión tras 2 trozos
        {"sin_sse": True, "texto": ..}       JSON entero sin stream
        {"campo_malo": "stream_options"}     400 que nombra ese campo
        {"uso": {"entrada": 900, "salida": 120}, "texto": ..}   con tokens
        {"cortada": True, "texto": ..}       acaba con finish_reason "length" / "MAX_TOKENS"
        {"pensamiento": "…", "texto": ..}    además, razonamiento aparte (reasoning_content / partes con thought)
        {"pausa": 0.2, ...}                  tiempo entre trozos (por defecto 0,01 s: llegan poco a poco)

    `seen` apunta cada petición: {"servicio", "ruta", "cabeceras", "cuerpo"}. Si una petición pide stream o no, lo dice
    ella: sin "stream": true (NVIDIA, imagen) o por :generateContent (Gemini), contesta JSON entero.

    `local` es la IA integrada (un Ollama): `POST /api/chat` contesta en NDJSON (`message.content`, y al final `done`,
    `done_reason`, `prompt_eval_count`, `eval_count`) con las mismas entradas; además {"partir": True} parte cada renglón
    en dos trozos de HTTP, "pensamiento" va en `message.thinking`, un 404 dice «model … not found» y "stream": false da
    un solo JSON. `GET /api/version`, `/api/tags` y `/api/ps` contestan como un Ollama con el modelo instalado. Su
    dirección base es `url_local` (http://127.0.0.1:<puerto>, sin «/v1»)."""

    def __init__(self, nvidia=None, gemini=None, local=None):
        fake = self
        self.planes = {"nvidia": list(nvidia or []), "gemini": list(gemini or []), "local": list(local or [])}
        self.seen = []
        self._parar = threading.Event()
        self._lock = threading.Lock()

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def handle(self):      # el cliente puede irse sin leerlo todo (al cancelar, tras [DONE]): no es un error
                try:
                    super().handle()
                except (ConnectionResetError, BrokenPipeError, TimeoutError):
                    pass

            def end_headers(self):      # una petición por conexión, como hace el motor
                self.send_header("Connection", "close")
                self.close_connection = True
                super().end_headers()

            def _json(self, code, data, extra=()):
                body = json.dumps(data).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                for k, v in extra:
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def _trozo(self, texto):
                data = texto.encode("utf-8")
                self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))
                self.wfile.flush()

            def do_GET(self):
                if self.path == "/api/version":
                    return self._json(200, {"version": "0.40.25"})
                if self.path in ("/api/tags", "/api/ps"):
                    return self._json(200, {"models": [{"name": _modelo_local(), "model": _modelo_local()}]})
                self._json(404, {"error": {"message": "no existe"}})

            def do_POST(self):
                try:
                    self._post()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    self.close_connection = True

            def _post(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                try:
                    cuerpo = json.loads(raw.decode("utf-8") or "{}")
                except ValueError:
                    cuerpo = {"_crudo": raw.decode("utf-8", "replace")}
                if self.path.startswith("/api/"):
                    return self._local(cuerpo)
                servicio = "gemini" if self.path.startswith("/v1beta/") else "nvidia"
                nativa = servicio == "gemini" and "/models/" in self.path and ":" in self.path
                stream = ":streamGenerateContent" in self.path if nativa else cuerpo.get("stream") is True
                with fake._lock:
                    fake.seen.append({"servicio": servicio, "ruta": self.path, "cabeceras": dict(self.headers.items()),
                                      "cuerpo": cuerpo})
                    plan = fake.planes[servicio]
                    paso = plan.pop(0) if plan else None
                if paso is None:
                    return self._json(500, {"error": "plan agotado"})
                if not isinstance(paso, dict):
                    paso = {"texto": str(paso)}
                if paso.get("espera") and fake._parar.wait(float(paso["espera"])):
                    return
                if "campo_malo" in paso:
                    campo = paso["campo_malo"]
                    return self._json(400, {"error": {"code": 400, "status": "INVALID_ARGUMENT",
                                                      "message": f'Invalid JSON payload received. Unknown name "{campo}": '
                                                                 f"Cannot find field {campo}."}})
                status = int(paso.get("status") or 200)
                if status == 302:
                    return self._json(302, {}, [("Location", paso.get("a", "http://127.0.0.1:9/otro"))])
                if status == 429:
                    return self._json(429, _cuerpo_429(paso.get("retry", 40), bool(paso.get("dia"))))
                if status != 200:
                    return self._json(status, paso.get("cuerpo") or {"error": {"code": status, "message": f"error {status}"}})
                trozos = list(paso["trozos"]) if "trozos" in paso else _trocear(paso.get("texto", ""))
                if paso.get("sin_sse") or not stream:
                    return self._json(200, self._entero(nativa, "".join(trozos), paso, cuerpo))
                self._sse(nativa, trozos, paso)

            # ---- la IA integrada (Ollama nativo)
            def _local(self, cuerpo):
                if self.path != "/api/chat":
                    return self._json(404, {"error": "no existe"})
                with fake._lock:
                    fake.seen.append({"servicio": "local", "ruta": self.path, "cabeceras": dict(self.headers.items()),
                                      "cuerpo": cuerpo})
                    plan = fake.planes["local"]
                    paso = plan.pop(0) if plan else None
                if paso is None:
                    return self._json(500, {"error": "plan agotado"})
                if not isinstance(paso, dict):
                    paso = {"texto": str(paso)}
                if paso.get("espera") and fake._parar.wait(float(paso["espera"])):
                    return
                if "campo_malo" in paso:
                    return self._json(400, {"error": f'"{cuerpo.get("model")}" does not support {paso["campo_malo"]}'})
                status = int(paso.get("status") or 200)
                if status == 404:
                    return self._json(404, paso.get("cuerpo") or {
                        "error": f'model "{cuerpo.get("model")}" not found, try pulling it first'})
                if status == 503:
                    return self._json(503, paso.get("cuerpo") or {
                        "error": "server busy, please try again.  maximum pending requests exceeded"})
                if status != 200:
                    return self._json(status, paso.get("cuerpo") or {"error": f"error {status}"})
                trozos = list(paso["trozos"]) if "trozos" in paso else _trocear(paso.get("texto", ""))
                uso = paso.get("uso") or {}
                final = {"model": cuerpo.get("model"), "created_at": "2026-12-24T00:00:00Z",
                         "message": {"role": "assistant", "content": ""}, "done": True,
                         "done_reason": "length" if paso.get("cortada") else "stop",
                         "prompt_eval_count": uso.get("entrada", 12), "eval_count": uso.get("salida", len(trozos))}
                if cuerpo.get("stream") is False:
                    final["message"]["content"] = "".join(trozos)
                    return self._json(200, final)
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                lineas = []
                if paso.get("pensamiento"):
                    lineas.append({"model": cuerpo.get("model"), "message": {"role": "assistant", "content": "",
                                                                             "thinking": paso["pensamiento"]}, "done": False})
                lineas += [{"model": cuerpo.get("model"), "message": {"role": "assistant", "content": t}, "done": False}
                           for t in trozos]
                pausa, cortar = float(paso.get("pausa", 0.01)), paso.get("cortar_tras")
                for n, linea in enumerate(lineas):
                    if cortar is not None and n >= cortar:
                        break
                    if n and fake._parar.wait(pausa):
                        return
                    texto = json.dumps(linea, ensure_ascii=False) + "\n"
                    if paso.get("partir") and len(texto) > 2:      # un renglón en dos trozos de HTTP
                        mitad = len(texto) // 2
                        self._trozo(texto[:mitad])
                        if fake._parar.wait(pausa):
                            return
                        self._trozo(texto[mitad:])
                    else:
                        self._trozo(texto)
                if cortar is not None:      # se va sin el renglón «done»
                    self.close_connection = True
                    with contextlib.suppress(OSError):
                        self.connection.shutdown(2)
                    return
                self._trozo(json.dumps(final) + "\n")
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()

            def _entero(self, nativa, texto, paso, cuerpo):
                uso = paso.get("uso")
                if nativa:
                    out = {"candidates": [{"content": {"role": "model", "parts": [{"text": texto}]},
                                           "finishReason": "MAX_TOKENS" if paso.get("cortada") else "STOP"}]}
                    if uso:
                        out["usageMetadata"] = {"promptTokenCount": uso.get("entrada"), "candidatesTokenCount": uso.get("salida")}
                    return out
                out = {"id": "falsa", "object": "chat.completion", "model": cuerpo.get("model"),
                       "choices": [{"index": 0, "message": {"role": "assistant", "content": texto},
                                    "finish_reason": "length" if paso.get("cortada") else "stop"}]}
                if uso:
                    out["usage"] = {"prompt_tokens": uso.get("entrada"), "completion_tokens": uso.get("salida")}
                return out

            def _sse(self, nativa, trozos, paso):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                pausa = float(paso.get("pausa", 0.01))
                cortar = paso.get("cortar_tras")
                uso, fin_malo = paso.get("uso"), bool(paso.get("cortada"))
                if paso.get("pensamiento"):
                    if nativa:
                        ev = {"candidates": [{"content": {"role": "model", "parts": [{"text": paso["pensamiento"], "thought": True}]}}]}
                    else:
                        ev = {"choices": [{"index": 0, "delta": {"reasoning_content": paso["pensamiento"]}, "finish_reason": None}]}
                    self._trozo("data: " + json.dumps(ev) + "\n\n")
                for n, t in enumerate(trozos):
                    if cortar is not None and n >= cortar:
                        break
                    if n and fake._parar.wait(pausa):
                        return
                    if nativa:
                        ev = {"candidates": [{"content": {"role": "model", "parts": [{"text": t}]}}]}
                    else:
                        ev = {"choices": [{"index": 0, "delta": {"content": t}, "finish_reason": None}]}
                    self._trozo("data: " + json.dumps(ev, ensure_ascii=False) + "\n\n")
                if cortar is not None:      # se va sin despedirse: ni el último trozo vacío de HTTP ni [DONE]
                    self.close_connection = True
                    with contextlib.suppress(OSError):
                        self.connection.shutdown(2)
                    return
                if nativa:
                    ev = {"candidates": [{"content": {"role": "model", "parts": [{"text": ""}]},
                                          "finishReason": "MAX_TOKENS" if fin_malo else "STOP"}]}
                    if uso:
                        ev["usageMetadata"] = {"promptTokenCount": uso.get("entrada"), "candidatesTokenCount": uso.get("salida")}
                    self._trozo("data: " + json.dumps(ev) + "\n\n")
                else:
                    ev = {"choices": [{"index": 0, "delta": {}, "finish_reason": "length" if fin_malo else "stop"}]}
                    self._trozo("data: " + json.dumps(ev) + "\n\n")
                    if uso:      # como hace OpenAI con include_usage: un trozo final sin «choices»
                        self._trozo("data: " + json.dumps({"choices": [], "usage": {
                            "prompt_tokens": uso.get("entrada"), "completion_tokens": uso.get("salida")}}) + "\n\n")
                    self._trozo("data: [DONE]\n\n")
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        puerto = self.httpd.server_address[1]
        self.url_nvidia = f"http://127.0.0.1:{puerto}/v1"
        self.url_gemini = f"http://127.0.0.1:{puerto}/v1beta/openai"
        self.url_local = f"http://127.0.0.1:{puerto}"
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def quedan(self, servicio):
        """Cuántas entradas del plan de ese servicio quedan sin gastar."""
        return len(self.planes[servicio])

    def de(self, servicio):
        """Las peticiones que ha recibido ese servicio."""
        return [s for s in self.seen if s["servicio"] == servicio]

    def close(self):
        self._parar.set()
        self.httpd.shutdown()
        self.httpd.server_close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _modelo_local():
    import ia_local
    return ia_local.MODELO


# Lo que hace de IA integrada instalada (sin procesos ni descargas), según dónde «va»: así lo dirían opciones(),
# mantener() y estado()["donde"] de ia_local en un PC con gráfica NVIDIA o sin ella.
LOCAL_DONDE = {"grafica": ({"num_ctx": 24576}, "5m"),
               "procesador": ({"num_ctx": 16384, "num_gpu": 0, "num_thread": 4}, "2m")}


def ia_local_falsa(base="http://127.0.0.1:9", donde="grafica"):
    """Los cambios que dejan `ia_local` como una IA integrada instalada y lista en `base`, sin procesos ni descargas:
    [(nombre, función)] para `instalada`, `asegurar`, `direccion`, `opciones`, `mantener` y `estado`. `asegurar` apunta
    cada llamada en `ia_local_falsa.llamadas` (una lista nueva en cada uso) y respeta `cancelar` como la de verdad."""
    import ia_local
    opciones, mantener = LOCAL_DONDE[donde]
    llamadas = []

    def asegurar(cancelar=None, plazo=300):
        llamadas.append({"plazo": plazo})
        if cancelar is not None and cancelar():
            raise ia_local.Cancelado()
        return base

    def estado():
        plan = {"apto": True, "motivo": "", "donde": donde, "hilos": 0 if donde == "grafica" else 4,
                "contexto": opciones["num_ctx"], "lenta": donde != "grafica", "aviso": "", "baja_mb": 5600,
                "ocupa_mb": 6700 if donde == "grafica" else 4000}
        return {"fase": "lista", "instalada": True, "paso": 0, "hecho_mb": 0, "total_mb": 0, "texto": "Lista", "error": "",
                "modelo": ia_local.NOMBRE_MODELO, "version": ia_local.VERSION, "ocupa_mb": plan["ocupa_mb"],
                "en_marcha": True, "donde": donde, "plan": plan}
    ia_local_falsa.llamadas = llamadas
    return [("instalada", lambda: True), ("asegurar", asegurar), ("direccion", lambda: base),
            ("opciones", lambda: dict(opciones)), ("mantener", lambda: mantener), ("estado", estado)]


@contextlib.contextmanager
def _cambiar_ia_local(cambios):
    """Pone esos cambios en `ia_local` mientras dura y lo deja como estaba al salir (aunque la prueba falle)."""
    import ia_local
    antes = [(n, getattr(ia_local, n)) for n, _ in cambios]
    for n, f in cambios:
        setattr(ia_local, n, f)
    try:
        yield
    finally:
        for n, f in reversed(antes):
            setattr(ia_local, n, f)


# ---------------------------------------------------------------- un archivo de claves de mentira

@contextlib.contextmanager
def servicios_falsos(gemini=None, nvidia=None, preferido="nvidia", fake=None, local=False):
    """Mientras dura, el archivo de claves (`ai.CONF`) es uno temporal (0600) con estas claves: un texto es la clave tal
    cual (que empiece por «clave-de-prueba»), True pone «clave-de-prueba-<servicio>» y None deja el servicio sin clave ni
    encendido. Con `fake`, las direcciones son las del servidor de mentira y se permite http:// a 127.0.0.1. Sin ritmo
    por minuto (rpm 0), para que las pruebas no esperen. Al salir, todo como estaba (también lo que `motores` recuerda).

    `local`: False (por defecto) no toca la IA integrada (en la carpeta temporal de las pruebas no está instalada);
    True, "grafica" o "procesador" la deja «instalada» de mentira (`ia_local_falsa`: sin procesos ni descargas) y, con
    `fake`, contestando en el servidor de mentira (su plan `local`). Al salir, `ia_local` queda como estaba."""
    import ai
    import motores
    testkit.isolate()
    ruta = Path(TMP) / f"ia-falsa-{secrets.token_hex(4)}.json"
    if not testkit.inside(ruta):
        raise RuntimeError("Las pruebas no escriben en el archivo de claves de verdad.")
    fabrica = {d["name"]: d for d in ai.DEFAULT["servicios"]}

    def entrada(nombre, clave, url):
        if clave is True:
            clave = "clave-de-prueba-" + nombre.lower()
        e = {**copy.deepcopy(fabrica[nombre]), "on": bool(clave), "key": clave or "", "rpm": 0}
        if url:
            e["url"] = url
        return e

    datos = {"preferido": preferido, "servicios": [
        entrada("Gemini", gemini, fake.url_gemini if fake else None),
        entrada("NVIDIA", nvidia, fake.url_nvidia if fake else None)]}
    ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
    ruta.chmod(0o600)
    antes = ai.CONF, motores.PERMITIR_HTTP_LOCAL
    ai.CONF = ruta
    motores.PERMITIR_HTTP_LOCAL = bool(fake) or antes[1]
    motores._olvidar(disco=testkit.inside(motores._datos()))
    cambios = []
    if local:
        cambios = ia_local_falsa(fake.url_local if fake else "http://127.0.0.1:9",
                                 local if local in LOCAL_DONDE else "grafica")
    try:
        with _cambiar_ia_local(cambios):
            yield ruta
    finally:
        ai.CONF = antes[0]
        motores.PERMITIR_HTTP_LOCAL = antes[1]
        motores._olvidar(disco=testkit.inside(motores._datos()))
        ruta.unlink(missing_ok=True)


# ---------------------------------------------------------------- conversar por guion (sin red)

@contextlib.contextmanager
def conversar_por_guion(respuestas):
    """Mientras dura, `motores.conversar` contesta por guion, una entrada por llamada:

        "texto"                          esa respuesta (un solo trozo)
        función mensajes -> entrada      la entrada la decide un «modelo» que lee los mensajes que le llegan
        Exception (o su clase)           se lanza (p. ej. motores.SinMotor("…"))
        {"texto", "servicio", "modelo", "rapido", "cortada", "consultas", "trozos": [..], "espera": s,
         "avisos": [(texto, clase, segundos)], "tokens": {...}}

    Llama a `al_trozo` con los trozos y a `al_aviso` con los avisos; si se marca `cancelar` (antes o durante la espera
    o los trozos), lanza `motores.Cancelado`. Como el de verdad, suma las consultas al contador de `ai.py` y lanza
    ValueError con un papel desconocido o sin mensajes. Devuelve la lista `llamadas`:
    [{"papel", "sistema", "mensajes", "json", "imagen": bool, "max_tokens", "solo"}]. Si se acaba el guion, AssertionError."""
    import ai
    import motores
    guion, llamadas, original = list(respuestas), [], motores.conversar

    def falso(mensajes, papel, sistema="", *, json=False, imagen=None, al_trozo=None, al_aviso=None, cancelar=None,
              max_tokens=None, solo=None):
        if papel not in motores.PAPELES:
            raise ValueError(f"papel desconocido: {papel}")
        if not mensajes:
            raise ValueError("no hay mensajes")
        llamadas.append({"papel": papel, "sistema": sistema, "mensajes": copy.deepcopy(list(mensajes)), "json": json,
                         "imagen": imagen is not None, "max_tokens": max_tokens, "solo": solo})
        if not guion:
            raise AssertionError(f"Se ha acabado el guion de conversar y ha llegado otra llamada (papel «{papel}»).")
        paso = guion.pop(0)
        if callable(paso) and not (isinstance(paso, type) and issubclass(paso, BaseException)):
            paso = paso(copy.deepcopy(list(mensajes)))      # (un modelo de mentira que lee lo que le llega)
        cortado = lambda: cancelar is not None and cancelar.is_set()  # noqa: E731
        if cortado():
            raise motores.Cancelado()
        if isinstance(paso, BaseException) or (isinstance(paso, type) and issubclass(paso, BaseException)):
            raise paso
        if not isinstance(paso, dict):
            paso = {"texto": str(paso)}
        inicio = time.time()
        for aviso in paso.get("avisos") or ():
            if al_aviso is not None:
                al_aviso(*aviso)
        if paso.get("espera"):
            if cancelar is not None:
                if cancelar.wait(float(paso["espera"])):
                    raise motores.Cancelado()
            else:
                time.sleep(float(paso["espera"]))
        trozos = list(paso["trozos"]) if "trozos" in paso else [paso.get("texto", "")]
        for t in trozos:
            if cortado():
                raise motores.Cancelado()
            if al_trozo is not None and t:
                al_trozo(t)
        if cortado():
            raise motores.Cancelado()
        servicio = paso.get("servicio", "gemini")
        modelo = paso.get("modelo") or ("gemini-3.8-flash" if servicio == "gemini" else _modelo_local() if servicio == "local"
                                        else "nvidia/nemotron-3.5-super-vl-120b-a12b")
        consultas = int(paso.get("consultas", 0 if servicio == "local" else 1))      # (la IA integrada no gasta)
        for _ in range(consultas):
            ai._count(modelo)
        return motores.Respuesta(
            texto=paso.get("texto", "".join(trozos)), servicio=servicio, modelo=modelo, cortada=bool(paso.get("cortada")),
            segundos=round(time.time() - inicio, 2), etiqueta=motores.etiqueta(servicio, modelo),
            rapido=bool(paso.get("rapido")), consultas=consultas,
            tokens=dict(paso.get("tokens") or {"entrada": None, "salida": None}))

    motores.conversar = falso
    try:
        yield llamadas
    finally:
        motores.conversar = original


# ---------------------------------------------------------------- una práctica y un puesto de mentira

def png_falso(ancho=64, alto=40, color=(20, 40, 48)):
    """Una imagen PNG fabricada (no es ninguna captura de verdad)."""
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (ancho, alto), color).save(buf, "PNG")
    return buf.getvalue()


_TECLEAN = ("executa", "executa_tot", "executa_error", "neteja", "repeteix_fins")


class RunFalso:
    """Imita lo que el agente lee de `engine.Run` (CONTRATOS §E). Los índices de paso van de 0, como en `engine`.

    `pasos_mal` = {i: "mensaje"}: esos pasos acaban en `failed`; los demás en `done_steps`. `salidas` = {i: texto}: lo que
    «sale» en los pasos que teclean (si no, «salida del paso N»). `tarjeta` = {"kind", "text", …, "en": i}: en el paso
    `en` (por defecto el primero) abre esa tarjeta y espera a `answer()` o a `stop()`. `motor_consultas`: cuántas veces se
    suma «modelo-falso» al contador de `ai.py` (para que el agente lo vea en `ai.usage()`). `segundos`: lo que tarda cada
    paso. `dudosos` = {i: "mensaje"}: esos pasos se dan por hechos, pero solo porque «la IA lo dice» (como `Run.doubt`,
    ACUERDOS A1): van a `state()["dudosos"]` y no a `ayudados`. Un valor de `pasos_mal` puede ser un dict con lo que
    apunta el desatasco del motor ({"msg", "motivo", "porque", "otra_vez"}). `aparcados` = {i: {"msg", "motivo", "sale"}}:
    como el desatasco, esos pasos se dejan para el final (`pendientes()`), y al acabar la primera pasada hay una segunda
    vuelta (`vuelta()` 2 y luego 3) en la que salen (`sale`) o quedan fallados con su porqué y `otra_vez`. No arranca
    solo (como el `RunAsistente` del agente): hay que llamar a `_main()`, en un hilo o no."""
    autostart = False

    def __init__(self, doc, pasos_mal=None, segundos=0.05, secretos=(), salidas=None, tarjeta=None, motor_consultas=0,
                 layout="es", start=0, out_root=None, onfail="ask", verify=False, settings=None, dudosos=None,
                 aparcados=None):
        self.doc = doc
        self.steps = list(doc.get("steps") or [])
        self.pasos_mal, self.segundos, self.secretos = dict(pasos_mal or {}), segundos, list(secretos)
        self._guion_salidas, self.tarjeta, self.motor_consultas = dict(salidas or {}), dict(tarjeta) if tarjeta else None, motor_consultas
        self.layout, self.start, self.onfail, self.verify, self.settings = layout, start, onfail, verify, dict(settings or {})
        self.status, self.i, self.log, self.prompt = "running", start, [], None
        self.done_steps, self.failed, self.notes, self.entries = [], [], [], []
        self.result, self.screen, self.last_out, self.vars = None, png_falso(), None, {}
        self.outdir = Path(out_root or Path(TMP) / "out") / (doc.get("practica") or "practica")
        self.respuestas, self.ayudados = [], []
        self._guion_dudosos, self.dudosos = dict(dudosos or {}), []
        self._guion_aparcados, self._aparcados, self._vuelta = dict(aparcados or {}), [], 0
        self._event, self._stop = threading.Event(), False

    # lo que el agente usa
    def line(self, st):
        return st["fn"] + "".join(f' "{x}"' for x in st.get("a") or [] if x)

    def secrets(self):
        import ai
        found = list(self.secretos)
        for st in self.steps:
            fn, a = st["fn"], st.get("a") or []
            if fn == "escriu" and a:
                found.append(a[0])
            elif fn == "sessio" and len(a) > 1:
                found.append(a[1])
            elif fn in _TECLEAN and a:
                found += ai.secrets_in(a[0])
        found += [str(r) for r in self.respuestas]
        out = []
        for v in found:
            v = str(v).strip()
            if len(v) >= 4 and v not in out:
                out.append(v)
        return out

    def answer(self, valor):
        self.respuestas.append(valor)
        self._event.set()

    def stop(self):
        self._stop = True
        self._event.set()

    def say(self, msg, kind="info", i=None):
        self.log.append({"i": self.i if i is None else i, "msg": msg, "kind": kind})

    def doubt(self, msg, i=None):
        """Como `engine.Run.doubt` (ACUERDOS A1): un apunte por paso en `dudosos`, y fuera de `ayudados`."""
        i = self.i if i is None else i
        if not any(d["i"] == i for d in self.dudosos):
            self.dudosos.append({"i": i, "msg": msg})
            self.say(f"dudoso: {msg}", "warn", i)
        if i in self.ayudados:
            self.ayudados.remove(i)

    def state(self):
        import ai
        u = ai.usage()
        return {"status": self.status, "i": self.i, "log": self.log[-200:], "prompt": self.prompt, "result": self.result,
                "done": self.done_steps, "failed": self.failed, "notes": self.notes[-40:], "doc": self.doc.get("id"),
                "ai": {}, "ai_summary": "", "vm": None, "machines": [], "ia": {"hoy": u.get("total", 0), "tope": u.get("limite")},
                "ayudados": self.ayudados, "dudosos": list(self.dudosos), "pendientes": self.pendientes(),
                "vuelta": self.vuelta()}

    def vuelta(self):
        """Como `desatasco.Desatasco.vuelta`: 0 en la primera pasada, 2 en la segunda vuelta, 3 cuando ya se ha dado."""
        return self._vuelta

    def pendientes(self):
        """Como `desatasco.Desatasco.pendientes`: lo dejado para el final que aún no está ni hecho ni fallado."""
        if self._vuelta >= 3:
            return []
        hechos = set(self.done_steps) | {f["i"] for f in self.failed}
        return [{"i": i, "msg": self._guion_aparcados[i].get("msg", "")} for i in self._aparcados if i not in hechos]

    def step(self, st):
        """Un paso «hecho»: deja `last_out` en los que teclean, la captura en `entries` y el título."""
        i, fn, a = self.i, st["fn"], st.get("a") or [""]
        if fn in _TECLEAN:
            self.last_out = {"i": i, "cmd": a[0], "text": self._guion_salidas.get(i, f"salida del paso {i + 1}"), "errors": [],
                             "rows": [], "png": None}
        elif fn == "captura_vm":
            self.outdir.mkdir(parents=True, exist_ok=True)
            ruta = self.outdir / f"captura-{i + 1}.png"
            ruta.write_bytes(png_falso())
            self.entries.append((i, "img", str(ruta)))
        elif fn == "titol":
            self.entries.append((i, "h", 1, a[0]))

    def _segunda_vuelta(self):
        """La segunda vuelta de mentira: deja ver `vuelta()` 2 con sus pendientes un rato y luego los hace o los deja."""
        import desatasco
        self._vuelta = 2
        self.say(f"Segunda vuelta: vuelvo a {len(self._aparcados)} paso(s) que había dejado para el final.", "warn")
        self._event.wait(max(self.segundos, 0.08))
        for i in self._aparcados:
            if self._stop:
                break
            g = self._guion_aparcados[i]
            self.i = i
            if g.get("sale"):
                self.step(self.steps[i])
                self.done_steps.append(i)
            else:
                mot = g.get("motivo", "")
                self.failed.append({"i": i, "msg": g.get("msg", ""), "motivo": mot, "porque": desatasco.en_llano(mot),
                                    "otra_vez": True})
        self._vuelta = 3

    def _esperar_tarjeta(self):
        p = {k: v for k, v in self.tarjeta.items() if k != "en"}
        self.tarjeta = None
        self._event.clear()
        self.prompt, self.status = p, "waiting"
        while not self._event.wait(0.02):
            pass
        self.prompt, self.status = None, "running"

    def _main(self):
        import ai
        for _ in range(self.motor_consultas):
            ai._count("modelo-falso")
        for i in range(self.start, len(self.steps)):
            if self._stop:
                break
            self.i = i
            if self.tarjeta is not None and int(self.tarjeta.get("en", self.start)) == i:
                self._esperar_tarjeta()
                if self._stop:
                    break
            if self.segundos and self._event.wait(self.segundos) and self._stop:
                break
            st = self.steps[i]
            if i in self._guion_aparcados:      # (como el desatasco: se deja para el final)
                self._aparcados.append(i)
                self.say(f"Paso {i + 1}: lo dejo para el final.", "warn", i)
                continue
            self.step(st)
            if i in self.pasos_mal:
                mal = self.pasos_mal[i]
                self.failed.append({"i": i, **mal} if isinstance(mal, dict) else {"i": i, "msg": mal})
                self.say(mal["msg"] if isinstance(mal, dict) else mal, "error", i)
            else:
                self.done_steps.append(i)
                self.say(f"Paso {i + 1}: {self.line(st)}", "ok", i)
                if i in self._guion_dudosos:
                    self.doubt(self._guion_dudosos[i], i)
        if self._aparcados and not self._stop:
            self._segunda_vuelta()
        if self._stop:
            self.say("Parado.", "warn")
            self.status = "stopped"
            return
        self.outdir.mkdir(parents=True, exist_ok=True)
        docx = self.outdir / "X.docx"
        docx.write_bytes(b"PK falso")
        self.i, self.result = len(self.steps), str(docx)
        self.status = "done"


class PuestoFalso:
    """Imita `server.Puesto` (CONTRATOS §C): la única plaza de ejecución. `docs` = {id: doc}; `ocupado_por` = una práctica
    que ya está en marcha (de la pestaña Código, por ejemplo). `creados` = los Run que han salido de las fábricas."""

    def __init__(self, docs=None, ocupado_por=None):
        self.docs = {k: copy.deepcopy(v) for k, v in (docs or {}).items()}
        self.run = ocupado_por
        self.creados = []
        self.conf = {"layout": "es", "settings": {}, "out": Path(TMP) / "out"}

    def libre(self):
        return self.run is None or getattr(self.run, "status", "") not in ("running", "waiting")

    def actual(self):
        return self.run

    def ocupar(self, fabrica):
        if not self.libre():
            try:
                from conversaciones import Ocupado
            except ImportError:      # mientras la zona C no lo entrega
                Ocupado = RuntimeError
            raise Ocupado("Ya hay una práctica ejecutándose.")
        self.run = fabrica(self.conf)
        self.creados.append(self.run)
        return self.run

    def adoptar(self, doc_id):
        r = self.run
        if r is not None and getattr(r, "status", "") in ("running", "waiting") and (r.doc or {}).get("id") == doc_id:
            return r
        return None

    def guardar_doc(self, doc):
        import dsl
        doc = copy.deepcopy(doc)
        doc["id"] = doc.get("id") or secrets.token_hex(6)
        errors, warnings, code, stats = dsl.build_doc(doc)
        self.docs[doc["id"]] = doc
        return {"id": doc["id"], "errors": errors, "warnings": warnings, "code": code, "stats": stats}

    def cargar_doc(self, doc_id):
        import re
        if not re.fullmatch(r"[a-f0-9]{12}", str(doc_id or "")):
            raise ValueError("práctica no válida")
        if doc_id not in self.docs:
            raise FileNotFoundError(doc_id)
        return copy.deepcopy(self.docs[doc_id])

    def errores_doc(self, doc):
        import dsl
        return dsl.build_doc(doc)[0]


# ---------------------------------------------------------------- PC-2: el puente del ordenador, de mentira

CLAVES_PC = ("estado", "obs", "texto", "tarjeta", "hechos", "pendiente", "parado", "aviso", "corte")


def resp_pc(estado="hecho", obs="", texto="", *, tarjeta=None, hechos=(), corte=None, aviso="", parado=False,
            pendiente=()):
    """Una respuesta de pc_puente.Sesion.pedir/responder con su forma fija (las nueve claves, en orden)."""
    obs = obs or f"RESULTADO ordenador ({'ok' if estado == 'hecho' else estado}) · {texto or 'hecho'}"
    return {"estado": estado, "obs": obs, "texto": texto, "tarjeta": tarjeta, "hechos": [dict(h) for h in hechos],
            "pendiente": list(pendiente), "parado": bool(parado), "aviso": aviso, "corte": corte}


def tarjeta_pc(clase="carpeta", titulo="¿Dejo que el Asistente use «Descargas»?", botones=None):
    """Una tarjeta como la del puente (id «t» + 16 hex; tanda y roja sin «Siempre»)."""
    if botones is None:
        botones = ["vez", "no"] if clase in ("tanda", "roja") else ["vez", "siempre", "no"]
    etiquetas = {"vez": "Solo esta vez", "siempre": "Siempre", "no": "No"}
    return {"id": "t" + secrets.token_hex(8), "clase": clase, "titulo": titulo, "cuerpo": ["– Descargas"],
            "botones": list(botones), "etiquetas": {b: etiquetas[b] for b in botones}, "aviso": ""}


class VigilanteFalso:
    """Lo que el agente usa del vigilante: consulta() (None o un corte, por guion) y persona_contesta()."""

    def __init__(self, cortes=()):
        self.cortes = list(cortes)
        self.consultas = 0
        self.contestas = 0

    def consulta(self):
        self.consultas += 1
        return self.cortes.pop(0) if self.cortes else None

    def persona_contesta(self):
        self.contestas += 1


class SesionFalsa:
    """Doble de pc_puente.Sesion (CONTRATO-PC2): `guion` es la lista de respuestas que van dando pedir() y responder(),
    en orden (dicts de `resp_pc` o funciones sesion -> dict). Apunta todo lo que se le pide. Sin guion, «hecho»."""

    def __init__(self, idioma="es", parar=None, local=False, tarea="", peticion="", *, reloj=None, vigilante="auto",
                 guion=None, cortes=()):
        self.idioma, self.parar, self.local, self.tarea, self.peticion = idioma, parar, local, tarea, peticion
        self.guion = list(guion or [])
        self.vigilante = VigilanteFalso(cortes)
        self.pedidas, self.respuestas, self.alumnos, self.atadas, self.catalogos = [], [], [], [], []
        self.cerradas = 0
        self.lista = []           # lo que da diario()
        self.deshechos = []
        self.deshacer_da = None   # lo que da deshacer()
        self._pendiente = None
        if peticion:
            self.alumno(peticion)

    def _siguiente(self):
        paso = self.guion.pop(0) if self.guion else resp_pc("hecho", texto="Hecho.")
        if callable(paso):
            paso = paso(self)
        r = {k: copy.deepcopy(paso.get(k)) for k in CLAVES_PC}
        r["hechos"] = r["hechos"] or []
        r["pendiente"] = r["pendiente"] or []
        r["parado"] = bool(r["parado"])
        r["aviso"] = r["aviso"] or ""
        self._pendiente = (r["tarjeta"] or {}).get("id")
        return r

    def pedir(self, accion):
        self.pedidas.append(copy.deepcopy(accion))
        return self._siguiente()

    def responder(self, id_tarjeta, respuesta):
        self.respuestas.append((id_tarjeta, respuesta))
        return self._siguiente()

    def catalogo(self, texto=""):
        self.catalogos.append(str(texto))
        return "archivos.listar(ref) — lista una carpeta\narchivos.mover(ref, a) — mueve"

    def diario(self):
        return [dict(x) for x in self.lista]

    def deshacer(self, id_):
        self.deshechos.append(id_)
        return dict(self.deshacer_da or resp_pc("hecho", obs="RESULTADO ordenador.deshacer (ok) · deshecho", texto="Deshecho."))

    def cerrar(self):
        self.cerradas += 1
        self._pendiente = None
        return []

    def alumno(self, texto):
        self.alumnos.append(str(texto))

    def atar(self, parar):
        self.atadas.append(parar)
        self.parar = parar

    @property
    def esperando(self):
        return self._pendiente


@contextlib.contextmanager
def sesiones_falsas(*guiones, cortes=()):
    """Mientras dura, pc_puente.Sesion es SesionFalsa: la primera que se crea lleva el primer guion, la segunda el
    segundo… (las de más, sin guion). Devuelve la lista de las sesiones creadas."""
    import pc_puente
    creadas, pendientes, original = [], list(guiones), pc_puente.Sesion

    def fabrica(*a, **k):
        k.pop("guion", None)
        s = SesionFalsa(*a, guion=pendientes.pop(0) if pendientes else None, cortes=cortes, **k)
        creadas.append(s)
        return s

    pc_puente.Sesion = fabrica
    try:
        yield creadas
    finally:
        pc_puente.Sesion = original
