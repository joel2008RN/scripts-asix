#!/usr/bin/env python3
"""Scripts ASIX: ejecutor de prácticas. Lee el código de la práctica (una lista
de pasos) y lo hace dentro de la máquina virtual de VirtualBox: escribe, hace
clic, espera, captura la pantalla y monta el documento. Sin IA.
"""
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import ai
import engine
import eyes
import report
import vm as vmlib
# el lenguaje de pasos vive en dsl.py (sin dependencias, para copiarlo a la skill); aquí se ofrece con los mismos nombres
from dsl import (ARITY, AUTO_VARS, COND_CODE, COND_NAME, COND_RE, DINS_OK, FUNCS, HEADERS, MARK, MOUSE, NAMES, NO_COND,  # noqa: F401
                 OPTIONAL, RESERVED, SHELL, SPEC, STUDENT_VARS, SYSTEMS, TEXTCLICK, build_doc, check_body, clean, import_script,
                 quote, scan_line)

APP = Path(__file__).resolve().parent
PORT = int(os.environ.get("SCRIPTS_ASIX_PORT", "8765"))
DATA = Path(os.environ.get("SCRIPTS_ASIX_DATA", Path.home() / ".local/share/scripts-asix"))
OUT = Path(os.environ.get("SCRIPTS_ASIX_OUT", Path.home() / "practiques"))
DOCS = DATA / "practiques"
TOKEN = secrets.token_urlsafe(24)

# ---------------------------------------------------------------- lo que sabe la ventana del lenguaje

# nombre corto de cada paso para los botones y las filas del editor (el resto de cada paso sale de dsl.SPEC)
TITLES = {
    "titol": "Título", "text": "Texto", "context": "Nota para la IA", "vm": "Cambiar de máquina", "terminal": "Terminal abierta",
    "xarxa_nat": "Crear red NAT", "connecta_xarxa": "Conectar a una red NAT", "connecta_pont": "Conectar en puente",
    "sessio": "Iniciar sesión (prueba)", "sessio_alumne": "Volver a mi sesión (prueba)", "executa": "Comanda",
    "executa_tot": "Comanda con páginas", "repeteix_fins": "Repetir hasta que salga", "executa_error": "Comanda que debe fallar",
    "neteja": "Limpieza", "fitxer": "Escribir un archivo", "linia": "Línea del archivo", "fi_fitxer": "Fin del archivo",
    "escriu": "Respuesta", "tecleja": "Escribir sin Enter", "tecla": "Tecla", "llegeix": "Leer un dato", "obre": "Abrir programa",
    "obre_admin": "Abrir como administrador", "clic_text": "Clic en texto", "doble_clic_text": "Doble clic en texto",
    "clic_dret_text": "Clic derecho en texto", "clic_prop": "Clic junto a un texto", "omple": "Rellenar campo",
    "marca": "Marcar casilla", "desmarca": "Desmarcar casilla", "tria": "Elegir en un desplegable",
    "marca_cella": "Marcar casilla de rejilla", "desmarca_cella": "Desmarcar casilla de rejilla", "roda": "Rueda del ratón",
    "roda_fins": "Rueda hasta ver un texto", "clic_icona": "Clic en icono", "doble_clic_icona": "Doble clic en icono",
    "clic_dret_icona": "Clic derecho en icono", "clic": "Clic en un punto", "doble_clic": "Doble clic", "clic_dret": "Clic derecho",
    "mou": "Mover el ratón", "espera_text": "Esperar un texto", "espera_no_text": "Esperar a que se vaya un texto",
    "espera_calma": "Esperar a que se calme", "ha_de_sortir": "Debe salir…", "ressalta": "Recuadrar texto",
    "captura_vm": "Captura de la VM", "captura": "Captura manual", "pc": "Ventana de este PC", "pc_obre": "Abrir aparato",
    "pc_ip": "Poner IP a un PC", "manual": "Acción manual", "pregunta": "Pregunta", "ip_de": "IP de una máquina", "espera": "Esperar",
}
GROUPS = [("document", "Documento"), ("maquines", "Máquinas y redes"), ("ordres", "Órdenes y teclado"),
          ("finestres", "Ventanas y ratón"), ("comprovacions", "Comprobaciones y capturas"), ("pc", "Packet Tracer"), ("altres", "Otros")]


def spec_payload():
    """Lo que el editor necesita para pintar sus pasos, sacado de la tabla del lenguaje: nada de esto está copiado en app.js."""
    return {"spec": {fn: {**s, "nombre": TITLES.get(fn, fn)} for fn, s in SPEC.items()},
            "grupos": [{"id": g, "titulo": t} for g, t in GROUPS],
            "condiciones": {k: {"codigo": COND_CODE[k], "nombre": COND_NAME[k]} for k in COND_CODE},
            "sin_condicion": list(NO_COND), "dins": list(DINS_OK), "orden": list(SHELL), "raton": list(MOUSE), "ocultos": ["final"],
            "cabecera": [h.lower() for h in HEADERS],
            "vars_alumne": ["ALUMNE", "COGNOM", "INICIALS", "USUARI"],
            "vars_app": [v for v in ("NOM", "USUARI_VM", "HOST_VM") if v in AUTO_VARS]}


# ---------------------------------------------------------------- prácticas guardadas

LOCK = threading.Lock()
LAST_PING = time.time()


def doc_path(did):
    if not re.fullmatch(r"[a-f0-9]{12}", did or ""):
        raise ValueError("práctica no válida")
    return DOCS / f"{did}.json"


def load_doc(did):
    return json.loads(doc_path(did).read_text(encoding="utf-8"))


def list_docs():
    items = []
    for p in DOCS.glob("*.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            items.append({k: d.get(k) for k in ("id", "practica", "titol", "updated")})
        except Exception:
            pass
    return sorted(items, key=lambda d: -(d.get("updated") or 0))


def load_settings():
    try:
        return json.loads((DATA / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        # quien todavía no ha elegido nada y ya tiene una IA puesta con su clave: que la IA resuelva y revise, sin preguntar.
        # (la de este ordenador no cuenta: viene activada de serie aunque no esté instalada)
        return {"onfail": "ia", "verify": True} if any(s.get("key") for s in ai.ready()) else {}


def run_settings(conf=None):
    """Los ajustes de la práctica que lee el motor (`Run(settings=…)`). Lo que falta vale lo de siempre: aceptar sola el aviso
    de administrador, mantener despiertas las máquinas y el documento propio de la app."""
    conf = load_settings() if conf is None else conf
    return {"uac_auto": bool(conf.get("uac_auto", True)), "latido": bool(conf.get("latido", True)),
            "plantilla": str(conf.get("plantilla") or "").strip()}


def template_state(path):
    """None si no hay plantilla; si la hay, si se puede abrir (si no, el documento sale con el formato propio de la app)."""
    return report.template_ok(path) if path else None


def ia_today():
    """Lo gastado hoy de la IA, como lo cuenta el motor durante la práctica: {"hoy", "tope"}."""
    try:
        u = ai.usage()
        return {"hoy": u.get("total", 0), "tope": u.get("limite")}
    except Exception:  # noqa: BLE001  (la ventana funciona igual sin este dato)
        return None


def save_doc(d):
    with LOCK:
        doc = {"id": d.get("id") or uuid.uuid4().hex[:12], "practica": clean(d.get("practica"))[:60],
               "titol": clean(d.get("titol"))[:200], "steps": [], "updated": time.time()}
        for key in HEADERS[2:]:      # módulo, RA, profesor y curso: opcionales
            doc[key.lower()] = clean(d.get(key.lower()))[:200]
        for st in (d.get("steps") or [])[:2000]:
            fn = st.get("fn")
            if fn in ARITY:
                new = {"fn": fn, "a": [str(x)[:4000] for x in (list(st.get("a") or []) + [""] * 4)[:ARITY[fn]]]}
                if st.get("c") in COND_CODE:
                    new["c"] = st["c"]
                    if st["c"] != "falla":
                        new["ct"] = str(st.get("ct") or "")[:300]
                if st.get("w"):
                    new["w"] = str(st["w"])[:300]
                doc["steps"].append(new)
        errors, warnings, code, stats = build_doc(doc)
        path = doc_path(doc["id"])
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)
    return {"id": doc["id"], "errors": errors, "warnings": warnings, "code": code, "stats": stats}


RUN = None   # la ejecución en marcha (solo una a la vez)
_CARD = {"obj": None, "n": 0}      # la última tarjeta (pregunta) vista y su número
_CARD_LOCK = threading.Lock()


def card_id(prompt):
    """Número de la tarjeta que tiene puesta la práctica: cambia con cada pregunta nueva, aunque diga lo mismo que la
    anterior. La ventana lo devuelve con la respuesta y así el segundo clic de un doble clic no contesta la siguiente."""
    if prompt is None:
        return None
    with _CARD_LOCK:
        if prompt is not _CARD["obj"]:      # (se guarda la tarjeta misma: su número no se confunde con el de otra)
            _CARD["obj"], _CARD["n"] = prompt, _CARD["n"] + 1
        return _CARD["n"]


def pick_file():
    """Abre el selector de archivos de Word del escritorio y devuelve {"path"} ("" si se cancela o no hay selector)."""
    cmd = ["zenity", "--file-selection", "--title=Plantilla de Word (.docx)", "--file-filter=Word | *.docx"]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired):
        return {"path": "", "why": "No puedo abrir el selector de archivos: escribe la ruta a mano."}
    return {"path": p.stdout.strip() if p.returncode == 0 else ""}


def idle_screen():
    """Pantalla de la primera VM encendida, para verla antes de ejecutar."""
    names = vmlib.running_vms()
    if not names:
        return None
    tmp = DATA / "pantalla.png"
    p = subprocess.run(["VBoxManage", "controlvm", names[0], "screenshotpng", str(tmp)], capture_output=True)
    return tmp.read_bytes() if p.returncode == 0 and tmp.exists() else None


# ---------------------------------------------------------------- servidor web

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json; charset=utf-8"):
        if not isinstance(body, (bytes, str)):
            body = json.dumps(body, ensure_ascii=False)
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data: blob:")
        self.end_headers()
        self.wfile.write(body)

    def allowed(self, api):
        if self.headers.get("Host") not in (f"127.0.0.1:{PORT}", f"localhost:{PORT}"):
            return False
        return not api or secrets.compare_digest(self.headers.get("X-Token", ""), TOKEN)

    def do_GET(self):
        global LAST_PING
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        api = u.path.startswith("/api/")
        if not self.allowed(api):
            return self.send(403, {"error": "no permitido"})
        try:
            if u.path == "/":
                html = (APP / "web/index.html").read_text(encoding="utf-8").replace("__TOKEN__", TOKEN)
                return self.send(200, html, "text/html; charset=utf-8")
            if u.path in ("/app.js", "/app.css"):
                ctype = "text/javascript" if u.path.endswith(".js") else "text/css"
                return self.send(200, (APP / "web" / u.path[1:]).read_bytes(), ctype + "; charset=utf-8")
            if u.path == "/api/spec":
                return self.send(200, spec_payload())
            if u.path == "/api/ping":
                LAST_PING = time.time()
                return self.send(200, {"ok": True})
            if u.path == "/api/state":
                LAST_PING = time.time()
                return self.send(200, {"docs": list_docs(), "vms": vmlib.running_vms(), "out": str(OUT),
                                       "student": engine.load_student(), "layout": load_settings().get("layout", "es"),
                                       "onfail": load_settings().get("onfail", "ask"),
                                       "verify": bool(load_settings().get("verify")),
                                       **run_settings(), "plantilla_ok": template_state(run_settings()["plantilla"]),
                                       "ia_uso": ia_today(),
                                       "ia": ai.status() if load_settings().get("onfail") == "ia" or load_settings().get("verify") else None,
                                       "eye": eyes.installed()})
            if u.path == "/api/run":
                LAST_PING = time.time()
                if not RUN:
                    return self.send(200, {"status": "idle"})
                st = RUN.state()
                return self.send(200, {**st, "pid": card_id(st.get("prompt"))})
            if u.path == "/api/screen":
                busy = RUN and RUN.status in ("running", "waiting")
                png = (RUN.screen if busy else None) or idle_screen()
                if not png:
                    return self.send(404, {"error": "sin pantalla"})
                return self.send(200, png, "image/png")
            if u.path == "/api/doc":
                return self.send(200, load_doc(q.get("id")))
        except (ValueError, FileNotFoundError):
            return self.send(404, {"error": "no existe"})
        self.send(404, {"error": "no existe"})

    def do_POST(self):
        global RUN
        if not self.allowed(True):
            return self.send(403, {"error": "no permitido"})
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if n > 30_000_000:
                return self.send(413, {"error": "Demasiado grande."})
            d = json.loads(self.rfile.read(n) or b"{}")
            path = urlparse(self.path).path
            if path == "/api/save":
                return self.send(200, save_doc(d.get("doc") or {}))
            if path == "/api/import":
                doc, problems = import_script(str(d.get("text") or "")[:2_000_000])
                return self.send(200, {"doc": doc, "problems": problems})
            if path == "/api/folder":
                folder = Path(RUN.result).parent if RUN and RUN.result else OUT
                folder.mkdir(parents=True, exist_ok=True)
                subprocess.Popen(["xdg-open", str(folder)], start_new_session=True,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return self.send(200, {"ok": True})
            if path == "/api/iaconf":
                subprocess.Popen(["xdg-open", str(ai.ensure_conf())], start_new_session=True,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return self.send(200, {"ok": True})
            if path == "/api/iatest":      # una pregunta de prueba a cada IA activada (dos casos de ejemplo, nada del alumno)
                return self.send(200, {"ia": ai.selftest()})
            if path == "/api/settings":
                # solo cambia lo que viene: un ajuste suelto no borra los datos del alumno ni devuelve lo demás al de fábrica
                if isinstance(d.get("student"), dict):
                    engine.save_student({**engine.load_student(), **d["student"]})
                old = load_settings()

                def pick(k, valid, default):
                    ok = [v for v in (d.get(k), old.get(k)) if isinstance(v, str) and v in valid]
                    return ok[0] if ok else default
                layout = pick("layout", vmlib.LAYOUTS, "es")
                onfail = pick("onfail", ("ask", "auto", "ia"), "ask")
                verify = bool(d["verify"] if "verify" in d else old.get("verify"))
                new = run_settings({**old, **{k: d[k] for k in ("uac_auto", "latido", "plantilla") if k in d}})
                new["plantilla"] = os.path.expanduser(new["plantilla"])[:500]
                (DATA / "settings.json").write_text(
                    json.dumps({"layout": layout, "onfail": onfail, "verify": verify, **new}), encoding="utf-8")
                return self.send(200, {"ok": True, "plantilla_ok": template_state(new["plantilla"])})
            if path == "/api/pickfile":      # el selector de archivos del escritorio: un navegador no dice la ruta de lo que se elige
                return self.send(200, pick_file())
            if path == "/api/run/answer":
                # solo cuenta la respuesta a la tarjeta que se ve ahora (no la de un clic que llega tarde)
                if RUN and RUN.status == "waiting" and d.get("pid") is not None and d.get("pid") == card_id(RUN.prompt):
                    RUN.answer(d.get("value"))
                return self.send(200, {"ok": True})
            if path == "/api/run/stop":
                if RUN:
                    RUN.stop()
                return self.send(200, {"ok": True})
            doc = load_doc(d.get("id"))
            if path == "/api/delete":
                doc_path(doc["id"]).unlink(missing_ok=True)
                return self.send(200, {"ok": True})
            if path == "/api/run/start":
                with LOCK:
                    if RUN and RUN.status in ("running", "waiting"):
                        return self.send(409, {"error": "Ya hay una práctica ejecutándose."})
                    if build_doc(doc)[0]:
                        return self.send(400, {"error": "La práctica tiene errores. Corrígelos antes de ejecutarla."})
                    start = max(0, min(int(d.get("from") or 0), len(doc["steps"])))
                    conf = load_settings()
                    RUN = engine.Run(doc, conf.get("layout", "es"), start, OUT, conf.get("onfail", "ask"), bool(conf.get("verify")),
                                     run_settings(conf))
                return self.send(200, {"ok": True})
        except (ValueError, FileNotFoundError, KeyError, TypeError):
            return self.send(400, {"error": "petición no válida"})
        self.send(404, {"error": "no existe"})


def watchdog(server):
    """Se cierra solo cuando la ventana lleva un rato cerrada y no hay nada en marcha."""
    while True:
        time.sleep(20)
        busy = RUN and RUN.status in ("running", "waiting")
        if not busy and time.time() - LAST_PING > 300:
            server.shutdown()
            return


def main():
    DOCS.mkdir(parents=True, exist_ok=True)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        sys.exit(0)  # ya hay una copia abierta
    if "--stay" not in sys.argv:
        threading.Thread(target=watchdog, args=(server,), daemon=True).start()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))      # al cerrar, que se apague también el modelo local
    try:
        server.serve_forever()
    finally:
        eyes.stop()


if __name__ == "__main__":
    main()
