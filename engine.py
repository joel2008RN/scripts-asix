"""El ejecutor: recorre los pasos de una práctica y los hace dentro de las máquinas.

Va en un hilo propio. Antes del primer paso deja listas las máquinas (`prepare`: casarlas con las de VirtualBox,
encenderlas y esperar a que arranquen). Antes de teclear o hacer clic mira la pantalla (`guard`): si hace falta el
alumno (una contraseña, un bloqueo) le avisa con una tarjeta y sigue solo cuando ya no hace falta (`wait_student`).
Para las preguntas de verdad deja una pregunta en `prompt` y espera la respuesta (`ask`).

Aquí está el flujo general. Lo demás se mezcla en `Run` desde otros archivos: los pasos de terminal
(`steps_term.py`), los de ventana (`steps_gui.py`), los de Packet Tracer (`steps_pc.py`), el rescate
(`recover.py`), el desatasco sin IA con la segunda vuelta (`desatasco.py`), investigar y reescribir un paso con IA
(`consulta.py`) y la revisión con IA (`review.py`).
"""
import contextlib
import datetime
import json
import re
import threading
import time
import unicodedata
from pathlib import Path

import cv2
import numpy as np

import ai
import core
import desatasco
import dsl
import fleet
import glyphs
import gui
import host
import ocr
import recover
import report
import screen
import term
import vm as vmlib
# lo que antes estaba aquí se sigue pudiendo pedir como engine.X (así lo usan server.py y las pruebas)
from core import (CONF, MEM, STUDENT_ASK, STUDENT_VARS, VAR_RE, NoRetry, Stopped, icon_file, kb_load, kb_save,  # noqa: F401
                  load_student, mem_load, mem_save, save_student)
from consulta import Consulta
from desatasco import Desatasco
from recover import Recovery
from rectify import WINDOW_ACTIONS, Rectify
from review import Review, Verifier
from steps_gui import GuiSteps
from steps_pc import PcSteps
from steps_term import TermSteps

class AppError(Exception):
    """Un fallo de dentro de la app (no de VirtualBox ni de la máquina): conectar otra vez no lo arregla."""


STATUS_ES = {"done": "terminada", "stopped": "parada", "error": "con error", "running": "en marcha", "waiting": "esperándote"}
ONFAIL_ES = {"ask": "parar y preguntarte", "auto": "reintentar y seguir", "ia": "que lo resuelva la IA"}      # (lo del registro.txt)
KIND_ES = {"info": "nota", "warn": "aviso", "ok": "bien", "ia": "IA", "dudoso": "dudoso"}
INSIDE_MAX = 80           # las últimas líneas internas (clase «ia») que manda `state()` para «Ver detalles»
CRASH = "Pásale registro.txt al Asistente (o a quien te ayude)."      # lo que se dice tras un fallo de la propia app
SETTINGS = {"uac_auto": True, "latido": True, "plantilla": ""}      # lo que falte en los ajustes vale esto
AUTO_VARS = ("NOM", "USUARI_VM", "HOST_VM")                          # las pone la app: no se preguntan
DESK = {"kind": "desktop", "who": None, "why": "", "yes": None, "field": None, "detail": {}}
# pasos que no tocan ninguna máquina: no necesitan puesta a punto ni cambian lo que se sabe de la última orden
PAPER = ("titol", "text", "context", "manual", "pregunta", "espera", "final", "vm", "pc", "xarxa_nat", "ip_de", "ressalta",
         "linia", "fi_fitxer")
QUIET = ("titol", "text", "context", "espera", "captura_vm", "captura", "espera_text", "pregunta", "ip_de", "pc", "xarxa_nat",
         "connecta_xarxa", "connecta_pont", "ressalta", "ha_de_sortir", "llegeix", "espera_no_text", "espera_calma", "linia",
         "fi_fitxer")
ORDERS = ("executa", "executa_error", "neteja", "executa_tot", "repeteix_fins", "fitxer", "pc_ip")
ANSWER_STEPS = ("escriu", "tecla", "tecleja")      # los que contestan a lo que pregunta una orden (steps_term.ANSWERS)
NOT_ACTIONS = QUIET + ("manual", "vm", "final")       # lo que no cuenta como «acción» para last_kind ni para el freno
UAC_SECS = 90             # el aviso de administrador solo se acepta si la app ha mandado algo a esa máquina hace menos
QUICK = 0.12              # parte de la miniatura que puede cambiar sin volver a leer la pantalla entera
BOOT_SECS, READY_SECS = 180, 300      # cuánto se espera a que deje de arrancar (en un paso) y a que esté lista (al empezar)
FRESH_SECS = 12      # una máquina que acaba de encender la app no se da por lista antes (desde apagada no se llega antes)
BUSY_CLICK, BUSY_SECS = 15, 45       # un programa que no responde: a los 15 s, un clic en «Esperar»; a los 45 s, el alumno
# (sin alumno) con `hazlo_tu` False (el Asistente) nada que no sea una contraseña espera al alumno: el motor espera como
# mucho esto, mirando si la pantalla se arregla sola, y luego el paso falla con una frase llana (`core.Stuck`). Es una
# sola espera por paso y sitio: al repetir el paso (segunda mirada, reintento, IA) ya no se vuelve a esperar.
SOLO_OFF_SECS = 90        # pantalla en negro tras 3 barridos del ratón: lo que tarda en volver de la suspensión o arrancar
SOLO_CURTAIN_SECS = 60    # la cortina de bloqueo que no se quita con el clic (suele irse sola en segundos)
SOLO_UAC_SECS = 60        # el aviso de administrador que no se acepta solo: a veces lo cierra el propio programa
SOLO_BUSY_SECS = 75       # «no responde», además de los 45 s de `wait_busy`: unos 2 min en total
SOLO_HUNG_SECS = 120      # la terminal no responde (también en «Código» con «auto» o «ia»): puede tardar un par de minutos
PC_OK = "permiso-packet-tracer"       # archivo de la memoria: el alumno ya dejó manejar Packet Tracer en este ordenador
NO_ROOM = "apagada: no cabe en la memoria"      # el alumno eligió seguir sin ella: sus pasos se saltan sin el freno
NOT_HAVE = "me has dicho que no la tienes en VirtualBox"      # ídem: ninguna encajaba y el alumno dijo «No la tengo»
NO_VM = "No la tengo"      # la respuesta para eso en la tarjeta de elegir máquina


def _thumb(png):
    """Miniatura en gris para comparar dos pantallas deprisa (o None si no es una imagen: máquinas de mentira)."""
    try:
        g = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_GRAYSCALE)
        return None if g is None else (cv2.resize(g, (160, 100), interpolation=cv2.INTER_AREA).astype(np.int16), g.shape)
    except (cv2.error, TypeError, ValueError):
        return None


def _console(png):
    """Los renglones exactos si la captura es una consola de texto; None si no lo es (o no se puede saber)."""
    try:
        return glyphs.console_text(png)
    except Exception:  # noqa: BLE001
        return None


def _moved(a, b, box=None):
    """¿Ha cambiado algo de verdad entre dos capturas (dentro de `box`, si se da)? No cuentan el cursor que parpadea ni
    el reloj."""
    try:
        return gui.effect(a, b, box=box)["changed"]
    except (ValueError, cv2.error):
        return a != b


def _gray(png):
    try:
        return cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_GRAYSCALE)
    except (cv2.error, TypeError, ValueError):
        return None


def _risky(items, w, h):
    """¿Hay en estos textos algo que pida al alumno (contraseña, bloqueo, autenticación, aviso de administrador) o el aviso
    de que un programa no responde (M82)? Solo con los textos: para la franja pequeña que ha cambiado. Ante la duda, sí (y
    se lee la pantalla entera)."""
    try:
        busy = getattr(screen, "_busy", None)
        return bool(any(screen._ask(it, screen._ending(it["text"])) for it in items) or screen._uac(items, w, h)
                    or screen._auth(items, h) or screen._lock(items, w, h) or screen._tty(items, False)
                    or (busy and busy(items, w, h)))
    except Exception:  # noqa: BLE001
        return True


def _pick_ip(rows, nets=()):
    """La IP de una máquina en la salida de `hostname -I` o `ipconfig`: ni 127.x, ni 169.254.x, ni máscaras, puertas de
    enlace o DNS. Si hay varias, la de una red de la práctica (`nets`, en CIDR); si no, la que no es la NAT de fábrica
    (10.0.2.x, que no ve a las otras máquinas). None si no hay ninguna."""
    import ipaddress
    found = []
    for r in rows:
        t = r.get("text", "")
        if "ipv4" not in t.lower() and re.search(r"(?i)m[áa]scara|mask|puerta|gateway|enlace|dns|servidor|server", t):
            continue
        for s in re.findall(r"(?<![\d.])(\d{1,3}(?:\.\d{1,3}){3})(?![\d.])", t):
            try:
                ip = ipaddress.ip_address(s)
            except ValueError:
                continue
            if not (ip.is_loopback or ip.is_link_local or ip.is_unspecified or s.startswith("255.") or s in found):
                found.append(s)
    for net in nets:
        try:
            inside = [s for s in found if ipaddress.ip_address(s) in ipaddress.ip_network(net.strip(), strict=False)]
        except ValueError:
            continue
        if inside:
            return inside[0]
    return next((s for s in found if not s.startswith("10.0.2.")), found[0] if found else None)


def _plain(text):
    return unicodedata.normalize("NFD", text).encode("ascii", "ignore").decode()


class Look(dict):
    """Una mirada a la pantalla: {"png", "items", "state", "t"}. Los textos («items») se leen la primera vez que alguien
    los pide: leer la pantalla entera cuesta de 0,3 a varios segundos y muchas veces basta con saber qué pantalla es.
    (Por eso `look.get("items")` puede dar None: hay que pedirlos como `look["items"]`.)"""

    def __missing__(self, key):
        if key != "items":
            raise KeyError(key)
        lines = dict.get(self, "lines")
        self["items"] = screen._console_items(lines) if lines is not None else ocr.read(self["png"])
        return self["items"]


# (integridad) el aviso en gris del Word para un paso cuya orden estaba mal escrita y se tecleó corregida
FIXED_TEXT = {"ca": "Pas {n}: l'ordre estava mal escrita; s'ha teclejat corregida: «{cmd}».",
              "es": "Paso {n}: la orden estaba mal escrita; se ha tecleado corregida: «{cmd}».",
              "en": "Step {n}: the command was mistyped; it was typed corrected: «{cmd}»."}


class Run(TermSteps, GuiSteps, PcSteps, Recovery, Review, Rectify, Desatasco, Consulta):
    verify, verifier = False, None      # la revisión con IA es opcional: sin ella, nada cambia
    autostart = True                    # las pruebas del bucle principal lo ponen a False y llaman a _main() ellas

    def __init__(self, doc, layout="es", start=0, out_root=None, onfail="ask", verify=False, settings=None):
        self.doc, self.layout, self.start, self.onfail = doc, layout, start, onfail
        self.settings = {**SETTINGS, **{k: v for k, v in (settings or {}).items() if v is not None}}
        self.verify, self.verifier = verify, None
        self.failed, self.notes = [], []     # pasos que no han salido y avisos para repasar
        self.dudosos = []                    # pasos dados por buenos solo porque lo dice la IA (sin poder comprobarlo)
        self.vm_real, self.last_png = {}, None
        self._dead = self._ended = None      # qué pasó con la última orden: no se abrió / ya había terminado
        self.steps = doc.get("steps") or []
        self.status, self.i, self.log, self.prompt = "running", start, [], None
        self.screen, self.result, self.done_steps = None, None, []
        self._answer, self._event, self._stop = None, threading.Event(), False
        self.vars = {k: v for k, v in core.load_student().items() if v}
        self.vms, self.vm_names, self.vm_os, self.cur = {}, {"vm": "la máquina virtual"}, {}, "vm"
        self.entries, self.n = [], 0
        self.outdir = Path(out_root or Path.home() / "practiques") / (doc.get("practica") or "practica")
        self._last_shot = 0
        self.progress = self.outdir / "progres.json"
        self.vm_hint = {}
        self.swap = {}       # paso → texto que hay que buscar en su lugar (el mismo botón con otro nombre)
        self.last_point = None
        # lo nuevo de la versión 2 (ver FASE2.md, F2.1)
        self.busy = threading.RLock()        # lo tiene el hilo de la práctica mientras hace un paso (el latido espera)
        self.heart, self.cards, self.terms = None, {}, {}
        self.last_out = self.last_kind = self.win = None
        self.marks, self.ctx_all, self.ctx_part, self.by_ai = [], "", "", False
        self._looks, self._good, self._mstate = {}, {}, {}     # última mirada y última mirada usable, por máquina
        self._pc_flag = (core.MEM / PC_OK).exists()
        self._fails_row = self._fails_part = 0
        self._ia, self._ia_at = {}, 0.0
        # rectificar (rectify.py): la última foto por máquina, los sitios malos por paso (con la trampa de otras veces) y la
        # rectificación abierta
        self._snap, self.avoid, self._rect, self._rect_n, self._rect_checks = {}, self.traps(), None, 0, 0
        for st in self.steps:
            if st["fn"] == "vm":
                self.vm_names[st["a"][0]] = (st["a"][1:2] or [""])[0] or st["a"][0]
        if start > 0:
            self.start = self.i = start = self.block_start(start)
            self.load_progress()
            self.replay_until(start)
        else:      # al repetir la práctica entera se recuerda qué máquina era cada una, si sigue encendida
            try:
                self.vm_hint = json.loads(self.progress.read_text(encoding="utf-8")).get("vms") or {}
            except (OSError, ValueError, AttributeError):
                pass
        # qué variables existen en cada paso: las del alumno, las que pone la app y las de los pasos anteriores
        known, self.known = set(STUDENT_VARS) | set(AUTO_VARS), []
        for st in self.steps:
            self.known.append(set(known))
            if st["fn"] in dsl.VAR_FIRST and st["a"]:
                known.add(st["a"][0].strip())
        self.known.append(set(known))
        # el hilo de la práctica, guardado: el servidor espera a que acabe de pararse (Word a medias) antes de cerrarse
        self.hilo = None
        if self.autostart:
            self.hilo = threading.Thread(target=self._main, daemon=True)
            self.hilo.start()

    def block_start(self, start):
        """Al retomar desde un paso que cae dentro de un bloque `fitxer`, el bloque entero se repite desde su `fitxer`."""
        for k in range(min(start, len(self.steps)) - 1, -1, -1):
            fn = self.steps[k]["fn"]
            if fn == "fitxer":
                return k
            if fn != "linia":
                break
        return start

    def block_end(self, i):
        """El último paso del bloque que empieza en `i` (un `fitxer` con sus `linia` y su `fi_fitxer`); si no, el mismo
        `i`. Lo de detrás de un bloque (su plan B) va detrás de su `fi_fitxer`, no detrás del `fitxer`."""
        j = i
        if self.steps[i]["fn"] == "fitxer":
            while j + 1 < len(self.steps) and self.steps[j + 1]["fn"] in ("linia", "fi_fitxer"):
                j += 1
                if self.steps[j]["fn"] == "fi_fitxer":
                    break
        return j

    def replay_until(self, start):
        """Al retomar, lo que ya se sabía en ese punto sin repetir nada: en qué máquina se estaba, qué sistema tiene cada
        una y el contexto de la práctica y del apartado."""
        for st in self.steps[:start]:
            fn, a = st["fn"], st["a"]
            if fn == "vm":
                self.cur = a[0]
                self.vm_os[a[0]] = (a[2:3] or [""])[0]
            elif fn in ("pc", "pc_obre", "pc_ip"):
                self.cur = "pc:" + a[0]
            elif fn == "titol":
                self.ctx_part = ""
            elif fn == "context":
                self.add_context(a[0], st)

    # ---------------------------------------------------------------- comunicación con la ventana

    def state(self):
        """Lo que ve la ventana (`/api/run`). `log` lleva las 200 últimas líneas; lo interno (clase «ia») va además aparte, en
        `internos` (las 80 últimas): si no, en una práctica larga «Ver detalles» se quedaba sin lo de los primeros pasos."""
        return {"status": self.status, "i": self.i, "log": self.log[-200:], "prompt": self.prompt,
                "result": self.result, "done": self.done_steps, "failed": self.failed, "notes": self.notes[-200:], "doc": self.doc.get("id"),
                "ayudados": self.helped(), "dudosos": self.doubts(), "internos": self.inside(),
                "ai": dict(self.verifier.marks) if self.verifier else {}, "ai_summary": self.verifier.summary() if self.verifier else "",
                "vm": self.vms[self.cur].name if self.cur in self.vms else None,
                "machines": self.machines(), "ia": self.ia_use(),
                "pendientes": self.pendientes(), "vuelta": self.vuelta(),
                "corregidas": {str(k): v for k, v in self.corregidas().items()},
                # (integridad, tarea 4) cada cosa en su lista: hecho por otro camino y «la revisora cree que no ha salido»
                "otro_camino": {str(k): v for k, v in self.por_otro_camino().items()},
                "revisora_no": self.revisora_no()}

    def helped(self):
        """(P3) Los pasos hechos (contando desde 0) que necesitaron alguna consulta de rescate a la IA y han salido bien: la
        tarjeta final lo dice en positivo («1 paso ha necesitado ayuda de la IA y ha salido bien»). Un paso que solo se dio
        por bueno porque lo dijo la IA (`dudosos`) no cuenta: no se sabe si ha salido."""
        calls = self.__dict__.get("_ai_calls") or {}
        fixed = self.corregidas()      # (integridad) la orden mal escrita que se tecleó corregida (sin IA o con ella)
        failed = {f.get("i") for f in self.failed if isinstance(f, dict)}
        doubt = {d["i"] for d in self.doubts()}
        other = self.por_otro_camino()      # (tarea 4) lo hecho por otro camino tiene su lista: no se mezcla aquí
        return sorted({k for k in self.done_steps if (calls.get(k, 0) > 0 or k in fixed) and k not in failed
                       and k not in doubt and k not in other})

    def revisora_no(self):
        """(integridad, tarea 4) Los pasos (desde 0) que cuentan como hechos y la IA revisora cree que no han salido
        (FALLO). Los que ya están como no hechos no: tienen su porqué en `failed`."""
        marks = dict(self.verifier.marks) if self.verifier else {}
        failed = {f.get("i") for f in self.failed if isinstance(f, dict)}
        out = []
        for k, v in marks.items():
            try:
                n = int(k)
            except (TypeError, ValueError):
                continue
            if isinstance(v, (list, tuple)) and v and v[0] == "FALLO" and n not in failed:
                out.append(n)
        return sorted(out)

    def corregidas(self):
        """(integridad) Los pasos cuya orden estaba mal escrita (su programa no existía) y se tecleó corregida: {paso: la
        orden que se tecleó de verdad}. Solo los que han salido."""
        failed = {f.get("i") for f in self.failed if isinstance(f, dict)}
        return {k: v for k, v in (self.__dict__.get("_corregidas") or {}).items() if k in self.done_steps and k not in failed}

    def doubts(self):
        """(A1) Los pasos «sin comprobar»: [{"i" (desde 0), "msg"}]. Uno que al final no ha salido ya no es una duda: es
        un fallo, y va en `failed`."""
        failed = {f.get("i") for f in self.__dict__.get("failed") or () if isinstance(f, dict)}
        return [dict(d) for d in self.__dict__.get("dudosos") or () if d["i"] not in failed]

    def inside(self):
        """Las últimas `INSIDE_MAX` líneas internas del registro (clase «ia»), para «Ver detalles» de la tarjeta final."""
        out = []
        for e in reversed(self.log):
            if e.get("kind") == "ia":
                out.append(e)
                if len(out) >= INSIDE_MAX:
                    break
        return out[::-1]

    def machines(self):
        """Las máquinas de la práctica para el panel de la ventana: [{"id", "name", "estado"}]."""
        return [{"id": vid, "name": self.vm_real.get(vid) or self.vm_names.get(vid, vid), "estado": estado}
                for vid, estado in list(self._mstate.items())]

    def ia_use(self):
        """Cuánto se ha usado hoy la IA: {"hoy", "tope"} (se mira como mucho cada 10 s: la ventana pregunta muy a menudo)."""
        if time.time() - self._ia_at > 10:
            self._ia_at = time.time()
            u = ai.usage()
            self._ia = {"hoy": u.get("total", 0), "tope": u.get("limite")}
        return self._ia

    def answer(self, value):
        self._answer = value
        self._event.set()

    def stop(self):
        self._stop = True
        self._event.set()

    def say(self, msg, kind="info", i=None):
        self.log.append({"i": self.i if i is None else i, "msg": msg, "kind": kind})

    def note(self, msg, i=None, interno=None):
        """Aviso que no para la práctica pero conviene repasar al final. `interno` (P3): lo que el programa hace por dentro
        (lo que eligió la IA, lo que recordaba, un paso que no se hace porque dependía de otro): va solo al registro, con la
        clase «ia», y la tarjeta final lo enseña bajo «Ver detalles», no en la lista de avisos. Sin decirlo (A9): es interno
        todo aviso que nace mientras se hace una acción que pidió la IA (`ai_acting`); quien quiera que el alumno lo vea
        aunque sea así (porque le pide algo) pasa `interno=False`."""
        if interno is None:
            interno = self.ai_acting()
        if interno:
            self.say(msg, "ia", i)
            return
        self.say(msg, "warn", i)
        self.notes.append({"i": self.i if i is None else i, "msg": msg})

    def doubt(self, msg, i=None):
        """(A1) Un paso que se da por bueno SOLO porque lo dice la IA, sin que el programa haya podido comprobarlo: va aparte
        (`dudosos`, uno por paso), al registro como «dudoso» y a la tarjeta final como «sin comprobar». No cuenta como
        «ha salido bien» (`helped`). `i` desde 0; por defecto, el paso de ahora."""
        k = self.i if i is None else i
        lst = self.__dict__.setdefault("dudosos", [])
        if any(d["i"] == k for d in lst):
            return
        lst.append({"i": k, "msg": msg})
        self.say(msg, "dudoso", k)

    def ai_acting(self):
        """¿Se está haciendo ahora, en ESTE hilo, una acción que pidió la IA? (el revisor, que va en su propio hilo, no lo
        está aunque la IA esté actuando a la vez en el de la práctica)."""
        d = self.__dict__
        return bool(d.get("_by_ai")) and d.get("_ai_thread", threading.get_ident()) == threading.get_ident()

    def add(self, kind, *rest):
        self.entries.append((self.i, kind, *rest))

    def load_progress(self):
        """Al retomar desde un paso, recupera lo que ya se había hecho antes de ese paso."""
        try:
            d = json.loads(self.progress.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        self.entries = [tuple(e) for e in d.get("entries", []) if e[0] < self.start]
        self.n = sum(1 for e in self.entries if e[1] == "img")
        for k, v in (d.get("vars") or {}).items():
            self.vars.setdefault(k, v)
        self.vm_real = d.get("vms") or {}

    def save_progress(self):
        try:
            self.outdir.mkdir(parents=True, exist_ok=True)
            self.progress.write_text(json.dumps({"entries": self.entries, "vars": self.vars, "vms": self.vm_real},
                                                ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    @contextlib.contextmanager
    def unbusy(self):
        """Suelta del todo el cerrojo `busy` mientras se espera (al alumno, o un rato largo) para que el latido pueda
        mantener despiertas las demás máquinas, y lo vuelve a coger igual que estaba, pase lo que pase."""
        n = 0
        while True:
            try:
                self.busy.release()
            except RuntimeError:      # ya no lo tiene este hilo (o no lo tenía)
                break
            n += 1
        try:
            yield
        finally:
            for _ in range(n):
                self.busy.acquire()

    @contextlib.contextmanager
    def quiet(self):
        """Mientras dura, el latido no toca la máquina en uso (la está usando el alumno o la mira el paso: moverle el
        ratón le soltaría un arrastre o cambiaría lo que se mira). Al acabar la deja como estaba: si no se vigilaba
        (la espera al alumno), sigue sin vigilarse."""
        m = None if self.on_pc() else self.vms.get(self.cur)
        held = self.heart._vms.pop(id(m), None) if self.heart and m else None
        try:
            yield
        finally:
            if held:
                self.heart._vms.setdefault(id(m), held)

    def idle(self, secs):
        """Espera `secs` segundos o hasta que el alumno conteste (o pare). True si ha contestado o parado."""
        return self._event.wait(secs)

    def cancellable(self, fn, *args, **kw):
        """Hace una llamada larga (la IA: hasta 40 s por servicio) en un hilo y la espera mirando «Parar»: al pararla se
        vuelve al momento (la respuesta que llegue luego se tira) y, si llega después de parar, no se usa."""
        box = {}

        def work():
            try:
                box["r"] = fn(*args, **kw)
            except BaseException as e:  # noqa: BLE001  (se vuelve a lanzar en el hilo de la práctica)
                box["e"] = e
        t = threading.Thread(target=work, daemon=True)
        t.start()
        while t.is_alive():
            if self._stop:
                raise Stopped()
            t.join(0.2)
        if self._stop:
            raise Stopped()
        if "e" in box:
            raise box["e"]
        return box.get("r")

    def ask(self, kind, text, **extra):
        self.snap_cut(student=True)      # lo que haga el alumno mientras tanto no se deshace
        if self._stop:      # «Parar» pulsado mientras el motor trabajaba: no se deja una pregunta colgada
            raise Stopped()
        self._event.clear()
        self._answer = None
        self.prompt = {"kind": kind, "text": text, **extra}
        self.status = "waiting"
        try:
            with self.quiet(), self.unbusy():      # un paso manual o una captura: el alumno trabaja en la máquina
                while not self.idle(1.0) and not self._stop:
                    self.refresh()
        finally:
            self.prompt, self.status = None, "running"
        if self._stop:
            raise Stopped()
        return self._answer

    def wait_student(self, msg, check=None, extra=None):
        """Espera a que el alumno haga algo en la máquina (escribir una contraseña, iniciar sesión) SIN que tenga que
        pulsar nada: cada 1,5 s mira con `check()` (por defecto: «la pantalla ya no necesita al alumno») y con dos síes
        seguidos sigue. El botón «Continuar» de la tarjeta también vale. Mientras, suelta el cerrojo y no le da latidos a
        esa máquina (no se le toca nada mientras el alumno escribe)."""
        self.snap_cut(student=True)      # lo que toque el alumno no se deshace (quien está deshaciendo guarda su propia foto)
        if self._stop:
            raise Stopped()
        m = None if self.on_pc() else self.vms.get(self.cur)      # (a este ordenador no se le dan latidos)
        if check is None:
            check = lambda: not screen.needs_student(self.look(fresh=True)["state"])  # noqa: E731
        self.say(msg, "warn")
        self._event.clear()
        self._answer = None
        self.prompt = {"kind": "espera", "text": msg, "auto": True, **(extra or {})}
        self.status = "waiting"
        if self.heart and m:
            self.heart.unwatch(m)
        yes = 0
        try:
            with self.unbusy():
                while not self.idle(1.5) and not self._stop:
                    self.refresh()
                    try:
                        yes = yes + 1 if check() else 0
                    except Stopped:
                        raise
                    except Exception:  # noqa: BLE001  (mirar puede fallar un momento: se vuelve a mirar)
                        yes = 0
                    if yes >= 2:
                        break
        finally:
            self.prompt, self.status = None, "running"
            if self.heart and m:
                self.heart.watch(m)
        if self._stop:
            raise Stopped()
        self.say("Sigo.")

    def automatico(self):
        """¿Nadie espera a nadie? Con «auto» o «ia» en «Código», y siempre en el Asistente (`hazlo_tu` False): solo salen
        las tarjetas de lo que únicamente puede hacer la persona (contraseña, sesión, un permiso…); lo demás se espera
        acotado y, si no sale, el paso se deja para el final. Con «ask» en «Código», no: las tarjetas de siempre."""
        return not getattr(self, "hazlo_tu", True) or getattr(self, "onfail", "ask") in ("auto", "ia")

    def solo_done(self, key):
        """(sin alumno) ¿Ya se esperó en este paso, en esta máquina, por `key` (y no se arregló)?"""
        return (self.i, self.cur, key) in self.__dict__.get("_solo", ())

    def wait_solo(self, key, check, secs):
        """(sin alumno) Lo que hace el Asistente (`hazlo_tu` False) donde la pestaña «Código» esperaría al alumno en algo
        que no es una contraseña: espera SIN tarjeta, como mucho `secs` segundos, mirando con `check()` cada 1,5 s (dos
        síes seguidos, como `wait_student`). True si se ha arreglado sola. Una vez por paso, máquina y `key`: al repetir el
        paso no se vuelve a esperar (False al momento), para que la escalera de rescate no multiplique la espera."""
        done = self.__dict__.setdefault("_solo", set())
        if (self.i, self.cur, key) in done:
            return False
        done.add((self.i, self.cur, key))
        end, yes = time.time() + secs, 0
        while time.time() < end:
            if self._stop:
                raise Stopped()
            self.sleep(1.5)
            try:
                yes = yes + 1 if check() else 0
            except Stopped:
                raise
            except Exception:  # noqa: BLE001  (mirar puede fallar un momento: se vuelve a mirar)
                yes = 0
            if yes >= 2:
                done.discard((self.i, self.cur, key))      # se ha arreglado: si vuelve a pasar en este paso, otra espera
                return True
        return False

    def refresh(self, force=False):
        """Actualiza la imagen de la VM que se ve en la ventana."""
        if self.cur in self.vms and (force or time.time() - self._last_shot > 1.2):
            try:
                m = self.vms[self.cur]      # una ventana de este ordenador se mira sin traerla delante
                self.screen = (m.peek() if hasattr(m, "peek") else m.screenshot()) or self.screen
            except Exception:  # noqa: BLE001
                pass
            self._last_shot = time.time()

    def sleep(self, secs):
        if secs >= 1:      # una espera larga no tiene por qué dejar sin latido a las demás máquinas
            with self.unbusy():
                return self._nap(secs)
        with self.quiet(), self.unbusy():      # las cortas de un paso (mirar si ya ha salido algo) también, salvo a la que mira
            return self._nap(secs)

    def _nap(self, secs):
        end = time.time() + secs
        while True:
            if self._stop:
                raise Stopped()
            self.refresh()
            left = end - time.time()
            if left <= 0:
                return
            time.sleep(min(0.2, left))

    # ---------------------------------------------------------------- datos

    def value(self, name):
        if name == "NOM":      # el primer nombre del alumno, sin acentos ni espacios
            return re.sub(r"[^A-Za-z0-9]", "", _plain((self.value("ALUMNE").split() or [""])[0]))
        if name == "USUARI_VM":      # el usuario que se ha visto en la máquina actual; si no se sabe, el de siempre
            return self.ts()["user"] or self.card().get("user") or self.value("USUARI")
        if name == "HOST_VM":
            if not self.ts()["host"]:
                self.fail_step("Todavía no sé cómo se llama el equipo de esta máquina ($HOST_VM): lo aprendo al ver el "
                               "indicador de su terminal. Pon antes un paso que abra la terminal o ejecute una orden.")
            return self.ts()["host"]
        if not self.vars.get(name) and name in self.__dict__.get("_sin_ip", ()):
            self.fail_step(f"Este paso usa la IP de ${name}, y el paso que la buscaba no ha salido.", "no_encuentro")
        if not self.vars.get(name) and self.automatico() and self._buscado(name):
            # (sin tarjeta) un dato que lee la propia práctica (`llegeix`, `ip_de`) y no se ha podido leer: no es del
            # alumno; el paso falla y se deja para el final, como el que lo buscaba
            self.fail_step(f"Este paso usa el dato ${name}, y el paso que lo buscaba no ha salido.", "no_encuentro")
        if not self.vars.get(name):
            self.vars[name] = str(self.ask("pregunta", STUDENT_ASK.get(name, f"Hace falta el dato {name}"), var=name) or "").strip()
            if name in STUDENT_VARS:
                core.save_student({**core.load_student(), **{k: self.vars.get(k, "") for k in STUDENT_VARS if self.vars.get(k)}})
        return self.vars[name]

    def _buscado(self, name):
        """¿El dato `name` lo busca un paso de la práctica (`llegeix`, `ip_de`) en vez de darlo el alumno?"""
        return any(st["fn"] in dsl.VAR_FIRST - {"pregunta"} and str((st.get("a") or [""])[0]).strip() == name
                   for st in self.steps)

    def subst(self, s):
        known = self.known[min(self.i, len(self.known) - 1)]
        # en el JSON, \$ es un $ que va tal cual a la máquina (dsl.expand)
        return dsl.expand(re.sub(r"[\r\n\t]+", " ", s or "").strip(), lambda v: self.value(v) if v in known else None)

    def wanted_vars(self):
        """Los datos del alumno que hay que tener antes de empezar: el nombre (va en el documento) y los que usa el guion."""
        used = {v for st in self.steps for x in [*st["a"], st.get("ct", "")] for v in dsl.used_vars(x)}      # \$X va tal cual
        if "NOM" in used:
            used.add("ALUMNE")
        return [k for k in STUDENT_VARS if k == "ALUMNE" or k in used]

    def ts(self):
        """El estado de la terminal de la máquina actual (se crea la primera vez)."""
        return self.terms.setdefault(self.cur, {"box": None, "photo": None, "reader": None, "prompt": "", "open": False,
                                                "tty": None, "cisco": None, "user": "", "host": "", "first": True})

    def card(self, vid=None):
        """La ficha de una máquina (`fleet.card`) con lo aprendido durante la práctica: usuario, equipo y teclado."""
        vid = vid or self.cur
        m = self.vms.get(vid)
        if vid not in self.cards and m is not None and not vid.startswith("pc:"):
            try:
                self.cards[vid] = fleet.card(m.name, m)
            except Exception:  # noqa: BLE001  (VirtualBox no contesta: la ficha es un extra)
                self.cards[vid] = {}
        c = {"id": vid, "label": self.vm_names.get(vid, vid), **self.cards.get(vid, {})}
        t = self.terms.get(vid) or {}
        for k, v in (("user", t.get("user")), ("host", t.get("host")), ("layout", getattr(m, "layout", None))):
            if v:
                c[k] = v
        return c

    def os_kind(self):
        """"windows", "linux" o "cisco" (una ventana de Packet Tracer) de la máquina actual."""
        if self.on_pc():
            return getattr(self.vms.get(self.cur), "kind", "cisco")      # el Command Prompt de un PC de Packet Tracer: "windows"
        said = self.vm_os.get(self.cur, "")
        if said:
            return "windows" if said.startswith("windows") else "linux"
        m = self.vms.get(self.cur)
        kind = m.os_kind() if m is not None and hasattr(m, "os_kind") else ""
        return kind if kind in ("windows", "linux") else ("windows" if self.cards.get(self.cur, {}).get("family") == "windows" else "linux")

    def brief(self):
        """La ficha fija de la práctica y del apartado actual: va al principio de toda llamada a la IA."""
        title = next((s["a"][-1] for s in reversed(self.steps[:self.i + 1]) if s["fn"] == "titol"), "")
        machines = []
        for vid in [v for v in self.vms if not v.startswith("pc:")]:
            c = self.card(vid)
            machines.append({"id": vid, "name": c.get("label"), "os": c.get("system") or self.vm_os.get(vid), "user": c.get("user"),
                             "ip": ", ".join(c.get("ips") or []), "layout": c.get("layout")})
        return ai.brief(self.doc.get("titol") or self.doc.get("practica") or "", self.ctx_all, machines,
                        " · ".join(x for x in (title, self.ctx_part) if x))

    def expect(self, i=None):
        """Lo que se espera del paso i: {"goal", "expect", "must_fail"}. `goal`: el texto más cercano hacia atrás en el
        apartado y su contexto; `expect`: lo que tiene que verse (un ha_de_sortir o espera_text justo después, o el «qué
        se ve» de una captura); `must_fail`: el error que se busca a propósito (executa_error)."""
        i = self.i if i is None else i
        st = self.steps[i]
        nxt = self.steps[i + 1] if i + 1 < len(self.steps) else {}
        out = {"goal": "", "expect": "", "must_fail": ""}
        if st["fn"] == "executa_error":
            out["must_fail"] = self._filled((st["a"][1:2] or [""])[0])
        if st["fn"] == "captura_vm":
            out["expect"] = self._filled(st["a"][0])
        elif nxt.get("fn") in ("ha_de_sortir", "espera_text") and not nxt.get("c"):
            out["expect"] = self._filled(nxt["a"][0])
        text, ctx = "", []
        for s in reversed(self.steps[:i]):
            if s["fn"] == "titol":
                break
            if s["fn"] == "text" and not text:
                text = s["a"][0]
            if s["fn"] == "context":
                ctx.insert(0, s["a"][0])
        out["goal"] = " · ".join(x for x in (text, " ".join(ctx)) if x)
        return out

    def _filled(self, text):
        """El texto con las variables de la práctica ya puestas ($IPSRV → 22.22.22.10). Si alguna aún no tiene valor
        (se lee más adelante), el texto se deja como está: lo esperado no puede hacer fallar el paso."""
        try:
            return self.subst(text) if text else text
        except Exception:  # noqa: BLE001
            return text

    def fail_step(self, msg, motivo="", **detalle):
        """El paso no se puede hacer: lanza su error con este mensaje (lo trata el bucle: rescate, plan B…). Con `motivo`
        (uno de `core.MOTIVOS`) y `detalle`, el fallo dice además por qué no ha salido y qué se veía."""
        raise core.con_motivo(vmlib.VMError(msg), motivo, **detalle)

    # ---------------------------------------------------------------- máquinas

    def on_pc(self):
        return self.cur.startswith("pc:")

    @property
    def _pc_ok(self):
        return self._pc_flag

    @_pc_ok.setter
    def _pc_ok(self, ok):
        """El permiso para manejar Packet Tracer se recuerda en la memoria: se pide la primera vez, no en cada práctica.
        (Si se corta a mitad, `pc_lost` lo quita para esta ejecución y se vuelve a pedir.)"""
        self._pc_flag = ok
        if ok and not (core.MEM / PC_OK).exists():
            try:
                core.MEM.mkdir(parents=True, exist_ok=True)
                (core.MEM / PC_OK).write_text(datetime.date.today().isoformat() + "\n", encoding="utf-8")
            except OSError:
                pass

    def machine(self):
        if self.cur.startswith("pc:"):
            if self.cur not in self.vms:
                self.vms[self.cur] = self.open_pc(self.cur[3:])
            return self.vms[self.cur]
        if self.cur not in self.vms:      # no está lista (o se ha caído a mitad): se prepara solo esta
            self.prepare([self.cur])
            if self.cur not in self.vms:
                label = self.vm_names.get(self.cur, self.cur)
                raise core.con_motivo(NoRetry(f"No tengo {label} lista: "
                                              f"{self._mstate.get(self.cur, 'no la encuentro en VirtualBox')}."), "vbox")
            self.refresh(force=True)
        return self.vms[self.cur]

    def needs(self):
        """Las máquinas que va a usar el guion desde el paso de inicio: [{"id", "label", "os"}], por orden. Si hay pasos
        de máquina antes del primer `vm` (o no hay ningún `vm`), también la máquina implícita «vm»."""
        out, cur, plain = {}, self.cur, False
        if not cur.startswith("pc:") and cur != "vm":
            out[cur] = {"id": cur, "label": self.vm_names.get(cur, cur), "os": self.vm_os.get(cur, "")}
        for st in self.steps[self.start:]:
            fn, a = st["fn"], st["a"]
            if fn == "vm":
                cur = a[0]
                out.setdefault(cur, {"id": cur, "label": (a[1:2] or [""])[0] or cur, "os": (a[2:3] or [""])[0]})
            elif fn == "pc":
                cur = "pc:"
            elif fn == "ip_de":
                vid = (a[1:2] or [""])[0] or "vm"
                plain |= vid == "vm"
                if vid != "vm":
                    out.setdefault(vid, {"id": vid, "label": (a[2:3] or [""])[0] or self.vm_names.get(vid, vid), "os": ""})
            elif fn not in PAPER:
                plain |= cur == "vm"
        return ([{"id": "vm", "label": self.vm_names["vm"], "os": ""}] if plain else []) + list(out.values())

    def prepare(self, ids=None):
        """La puesta a punto: casa las máquinas del guion con las de VirtualBox, enciende las apagadas, reanima las
        colgadas, espera a que arranquen y, si alguna necesita al alumno (iniciar sesión), UNA sola tarjeta para todas.
        Al acabar, sus fichas y el latido. Con `ids`, solo esas (una máquina que se ha caído a mitad de práctica)."""
        needs = [n for n in (self.needs() if ids is None else [self.need_of(v) for v in ids])
                 if n["id"] not in self.vms and self._mstate.get(n["id"]) != NOT_HAVE]      # (no se vuelve a preguntar)
        if not needs:
            return
        for n in needs:
            self._mstate[n["id"]] = "buscándola"
        inv = fleet.inventory()
        if not inv:
            for n in needs:
                self._mstate[n["id"]] = "no encuentro ninguna máquina en VirtualBox"
            self.say("No encuentro ninguna máquina en VirtualBox (¿está instalado y abierto?).", "error")
            return
        try:
            vmlib.check_api()      # sin la pieza de Python de VirtualBox no se maneja ninguna: ni se encienden
        except vmlib.NoAPI:
            for n in needs:
                self._mstate[n["id"]] = "falta la pieza de Python de VirtualBox"
            raise
        names = self.pick(needs, inv)
        state = {m["name"]: m["state"] for m in inv}
        todo = [n for n in needs if names.get(n["id"])]
        off = [names[n["id"]] for n in todo if state[names[n["id"]]] in fleet.OFF + (fleet.HUNG,)]
        fits, msg = fleet.ram_ok(off, inv)
        if not fits:
            left = self.__dict__.setdefault("_no_room", set())      # las que el alumno ya aceptó dejar apagadas
            if not {n["id"] for n in todo if names[n["id"]] in off} <= left:      # se pregunta UNA vez, no en cada paso
                self.say(msg, "warn")
                ans = self.ask("vm", msg + " ¿Sigo con las que caben?", options=["Seguir con las que caben", "Parar"])
                if ans == "Parar":
                    raise Stopped()
            room = []
            for name in off:
                if fleet.ram_ok(room + [name], inv)[0]:
                    room.append(name)
            for n in todo:
                if names[n["id"]] in off and names[n["id"]] not in room:
                    self._mstate[n["id"]] = NO_ROOM
                    left.add(n["id"])
            todo = [n for n in todo if names[n["id"]] not in off or names[n["id"]] in room]
        how = {}
        for n in todo:
            name, was = names[n["id"]], state[names[n["id"]]]
            how[n["id"]] = {"running": "ya estaba encendida", "paused": "estaba en pausa: la he reanudado"}.get(was, "")
            if was in fleet.OFF or was == fleet.HUNG:
                self._mstate[n["id"]] = "encendiéndola"
                if was == fleet.HUNG:
                    self.say(f"«{name}» se ha quedado colgada: la apago y la vuelvo a encender.", "warn")
                if self._stop:      # encender tarda: tras «Parar» no se enciende la siguiente
                    raise Stopped()
                ok, said = fleet.start(name)
                self.say(said, "info" if ok else "error")
                if self._stop:
                    raise Stopped()
                if not ok:
                    self._mstate[n["id"]] = "no he podido encenderla"
                    continue
                how[n["id"]] = "se había colgado: la he reiniciado" if was == fleet.HUNG else "la he encendido yo"
        for n in todo:
            if n["id"] in how and self._mstate[n["id"]] != "no he podido encenderla":
                self.connect(n["id"], names[n["id"]])
        ready = [n for n in todo if n["id"] in self.vms]
        self.wait_ready([n["id"] for n in ready], {n["id"]: how[n["id"]] == "la he encendido yo" or "colgado" in how[n["id"]]
                                                   for n in ready})
        if self.settings.get("latido") and self.heart is None and ready:
            self.heart = fleet.Heartbeat(self.busy)
            self.heart.start()
        for n in ready:
            vid, m = n["id"], self.vms[n["id"]]
            self.cards.pop(vid, None)
            self.card(vid)
            if self.heart:
                self.heart.watch(m)
            self.say(f"{n['label']} = «{m.name}» ({how[vid]})")

    def need_of(self, vid):
        return {"id": vid, "label": self.vm_names.get(vid, vid), "os": self.vm_os.get(vid, "")}

    def pick(self, needs, inv):
        """Qué máquina de VirtualBox es cada una del guion: {id: nombre}. Preguntar es el ÚLTIMO recurso: entre las que
        encajan casi igual gana la que ya está encendida, después la recordada y después la que más se parece; solo si
        sigue el empate se pregunta UNA vez, y la respuesta se recuerda para siempre."""
        running = {m["name"] for m in inv if m["state"] == "running"}
        taken = {m.name for v, m in self.vms.items() if not v.startswith("pc:")}
        free = [m for m in inv if m["name"] not in taken]
        mem = fleet.memory()
        for n in needs:      # lo de la última vez en esta misma práctica (lo recordado en progres.json)
            old = self.vm_real.get(n["id"]) or (self.vm_hint.get(n["id"]) if self.vm_hint.get(n["id"]) in running else None)
            if old in {m["name"] for m in free}:
                mem[fleet._key(n["label"] or n["id"])] = old
        got, out = fleet.match(needs, free, mem), {}
        for n in needs:
            name = got[n["id"]]["name"]
            if name in out.values():
                name = None
            if not name:
                name = self.tie(n, got[n["id"]]["options"], [m for m in free if m["name"] not in out.values()], running)
            out[n["id"]] = name
            if not name and self._mstate.get(n["id"]) != NOT_HAVE:
                self._mstate[n["id"]] = "no hay ninguna máquina libre que encaje"
        return out

    def tie(self, need, options, free, running):
        """Desempata entre las candidatas de una máquina del guion (ver `pick`). None si no hay ninguna."""
        names = {m["name"] for m in free}
        opts = [o for o in options if o in names]
        if not opts:      # ninguna encaja por nombre ni sistema: que elija el alumno entre todas o diga que no la tiene
            return self.choose(need, sorted(names), fits=False) if names else None
        if len(opts) == 1:
            return opts[0]
        ranked = fleet._rank(need, [m for m in free if m["name"] in opts]) or [(0.0, o) for o in opts]
        group = [nm for pts, nm in ranked if pts >= ranked[0][0] - fleet.LEAD] or opts
        hint = self.vm_real.get(need["id"]) or self.vm_hint.get(need["id"])
        base = {nm: pts - (0.5 if nm in running else 0) for pts, nm in ranked}
        best = max(base.get(nm, 0) for nm in group)
        for choice in ([nm for nm in group if nm in running], [nm for nm in group if nm == hint],
                       [nm for nm in group if base.get(nm, 0) == best]):
            if len(choice) == 1:
                self.say(f"Para {need['label']} uso «{choice[0]}» (la que mejor encaja).")
                return choice[0]
        return self.choose(need, group)

    def choose(self, need, group, fits=True):
        """Pregunta UNA vez cuál es la máquina y lo recuerda para siempre (si la etiqueta dice algo). Si ninguna encaja
        (`fits` falso), también vale «No la tengo» (sus pasos se saltan sin el freno) y lo elegido NO se recuerda: vale
        solo para esta práctica. Sin una respuesta de la lista, None: nunca una al azar."""
        label = need["label"]
        if fits:
            text, options = f"¿Cuál de estas máquinas es {label}? Me lo apunto y no te lo vuelvo a preguntar.", group
        else:
            text = (f"No encuentro {label} en VirtualBox: ninguna se le parece. Si es una de estas, elígela; si no la "
                    f"tienes, pulsa «{NO_VM}» y sigo sin ella (sus pasos se quedan sin hacer).")
            options = group + [NO_VM]
        for _ in range(3):      # solo vale un nombre de la lista (un doble clic puede mandar otra cosa)
            ans = self.ask("vm", text, options=options)
            if ans == NO_VM and not fits:
                self._mstate[need["id"]] = NOT_HAVE
                self.__dict__.setdefault("_no_room", set()).add(need["id"])
                self.say(f"Sigo sin {label}: sus pasos se quedan sin hacer.", "warn")
                return None
            if ans in group:
                if fits and (fleet._words(label) - fleet.FILLER or fleet._wants(need)[0]):      # una etiqueta que no dice nada no se recuerda
                    fleet.remember(label, ans)
                return ans
        return None

    def connect(self, vid, name):
        """Abre la conexión con una máquina encendida (recién encendida tarda un poco en dejarse) y la deja lista."""
        layout = core.kb_load().get(name)
        end = time.time() + 60
        while True:
            try:
                m = vmlib.VM(name, layout if layout in vmlib.LAYOUTS else self.layout)
                break
            except vmlib.VMError as e:
                if time.time() > end:
                    self._mstate[vid] = "no consigo conectar con ella"
                    self.say(str(e), "error")
                    return
                self.sleep(2)
        self.vms[vid], self.vm_real[vid] = m, name
        for n in m.ready():
            self.note(n)

    def wait_ready(self, vids, fresh):
        """Espera (hasta 5 min) a que cada máquina esté usable mirando su pantalla: si arranca, se espera; la cortina se
        quita con un clic; una pantalla dormida se despierta con el ratón; inicio de sesión o bloqueo → el alumno, con UNA
        tarjeta para todas. `fresh[vid]` dice si la ha encendido la app (entonces la negra es que aún arranca)."""
        cur, t0 = self.cur, time.time()
        info = {v: {"student": False, "click": 0.0, "wake": 0.0} for v in vids}
        pending = set(vids)

        def round_():
            for vid in sorted(pending, key=vids.index):
                self.cur = vid
                blind = False
                try:
                    st = self.look(fresh=True)["state"]
                except vmlib.NoScreen:
                    # Justo al encenderla, VirtualBox aún no le ha dado pantalla: es que arranca. (Diagnóstico de verdad:
                    # este error cortaba la espera entera —`_main` se lo traga— y, en una práctica sin pasos como la que
                    # usa el Asistente para encender una máquina, nadie esperaba al arranque ni sacaba la tarjeta.)
                    st, blind = screen._out("off"), True
                d, m = info[vid], self.vms[vid]
                kind, now = st["kind"], time.time()
                if kind not in ("desktop", "busy"):
                    d.pop("desk", None)
                if kind in ("desktop", "busy") and fresh[vid] and not d["student"] and (
                        now - t0 < FRESH_SECS or now - d.setdefault("desk", now) < 2):
                    # recién encendida por la app: UNA mirada no basta. El logotipo de VirtualBox se funde al aparecer y un
                    # fotograma a medias («ORACLE» sin «Press F12») se lee como escritorio: hace falta otra mirada igual al
                    # menos 2 s después, y nunca en los primeros segundos (desde apagada no se llega tan pronto)
                    d.setdefault("desk", now)
                    self._mstate[vid] = "arrancando"
                elif kind in ("desktop", "busy"):      # (un programa que no responde lo espera `guard` antes de tocar nada)
                    if d["student"] or fresh[vid]:
                        self.settle(8)      # tras iniciar sesión (sobre todo en Windows) el escritorio tarda en asentarse
                    pending.discard(vid)
                    self._mstate[vid] = "lista"
                elif kind in ("off", "boot") and now - t0 > READY_SECS:      # (al alumno se le espera lo que haga falta)
                    pending.discard(vid)
                    self._mstate[vid] = "no ha terminado de arrancar"
                    self.note(f"{self.vm_names.get(vid, vid)} no ha terminado de arrancar en 5 minutos: sigo igualmente.")
                elif kind in ("off", "boot"):
                    self._mstate[vid] = "arrancando"
                    if kind == "off" and not blind and not fresh[vid] and not d["student"] and now - d["wake"] > 10:
                        d["wake"] = now      # estaba encendida con la pantalla dormida: se despierta con el ratón
                        fleet.wake(m)
                elif kind == "curtain" and not d["student"] and now - d["click"] > 8:
                    d["click"] = now
                    w, h = m.size()
                    m.click(w // 2, h // 2)      # quitar la cortina no es contraseña
                elif screen.needs_student(st) or kind == "uac_consent":
                    if not d["student"] and now - d.setdefault("odd", now) < 1.5:
                        continue      # una sola foto no basta (justo al cerrarse una ventana sale una de paso): se mira otra vez
                    d["student"], d["kind"] = True, kind
                    self._mstate[vid] = "esperando a que inicies sesión" if kind in ("login", "lock") else "esperando tu contraseña"
                if not (screen.needs_student(st) or kind == "uac_consent"):
                    d.pop("odd", None)
            self.cur = cur

        def ask_text():
            who = [v for v in vids if v in pending and info[v]["student"]] or [v for v in vids if info[v]["student"]]
            names = ", ".join(f"«{self.vm_names.get(v, v)}»" for v in who)
            if all(info[v].get("kind") in ("login", "lock") for v in who):
                return "Inicia sesión en: " + names + ". Sigo sola cuando estén dentro."
            # (sudo, la ventana de autenticación, el aviso de administrador…: no es iniciar sesión)
            return (f"Hay algo esperando tu contraseña o tu permiso en: {names}. Escríbela tú en la máquina (o cancela). "
                    "Sigo sola cuando termines.")

        try:
            round_()
            while pending:
                if any(info[v]["student"] for v in pending):
                    def check():
                        round_()
                        if self.prompt:      # la tarjeta se actualiza en vivo
                            self.prompt.update(text=ask_text(), machines=self.machines())
                        return not pending
                    self.wait_student(ask_text(), check, {"machines": self.machines()})
                    continue
                self.sleep(2)
                round_()
        finally:
            self.cur = cur

    def reconnect(self):
        """Se suelta de la VM para volver a conectar en el siguiente intento (si se ha caído, se vuelve a preparar)."""
        m = self.vms.pop(self.cur, None)
        self._looks.pop(self.cur, None)
        self._good.pop(self.cur, None)
        if m:
            if self.heart:
                self.heart.unwatch(m)
            m.close()

    # ---------------------------------------------------------------- mirar antes de tocar

    def look(self, fresh=False):
        """{"png", "items", "state", "t"} de la máquina actual. Reutiliza la última mirada si tiene menos de 0,8 s y la
        app no ha mandado nada a la máquina desde entonces; con `fresh`, mira siempre de nuevo. `state` es el de
        `screen.state` (en una ventana de este ordenador, siempre «desktop»). Los textos se leen solo si se piden."""
        m = self.machine()
        old = self._looks.get(self.cur)
        sent = getattr(m, "last_input", None)
        if (not fresh and old is not None and old["vm"] is m and sent is not None and sent <= old["t"]
                and time.time() - old["t"] < 0.8):
            return old
        png = m.screenshot()
        lk = Look(png=png, t=time.time(), vm=m)
        if self.on_pc():
            lk["state"] = dict(DESK)
        else:
            lk["lines"] = _console(png)
            lk["state"] = screen.state(png, None if lk["lines"] is not None else lk["items"], self.os_kind())
        self._looks[self.cur], self.screen, self._last_shot = lk, png, time.time()
        return lk

    def _quick(self, m):
        """Los atajos de `guard`: la mirada de ahora si la pantalla se puede dar por usable sin leerla entera, o None.
        1) Es la misma captura que la última vez que era usable. 2) Ha cambiado poco (menos del 12 % de la pantalla: un
        aviso de administrador, un bloqueo o una ventana de autenticación tapan u oscurecen mucho más) y en la franja que
        ha cambiado no hay nada que pida al alumno (una petición de contraseña de la terminal es UN renglón): se lee solo
        esa franja. Un cambio grande o repartido (el cursor arriba y el reloj abajo) solo vale si no es un cambio de verdad."""
        good = self._good.get(self.cur)
        if not good or good["vm"] is not m:
            return None
        png = m.screenshot()
        lk = Look(png=png, t=time.time(), vm=m, state=good["state"], quick=True)
        if png == good["png"]:
            lk.update({k: good[k] for k in ("lines", "gray") if k in good})
        else:
            if "gray" not in good:
                good["gray"] = _gray(good["png"])
            g = _gray(png)
            if g is None or good["gray"] is None or g.shape != good["gray"].shape:
                return None
            lk["gray"] = g
            ys, xs = np.nonzero(cv2.absdiff(g, good["gray"]) > 24)
            H, W = g.shape
            if len(xs) >= QUICK * H * W:
                return None
            if len(xs):
                x0, y0, x1, y1 = max(0, int(xs.min()) - 16), max(0, int(ys.min()) - 16), min(W, int(xs.max()) + 17), min(H, int(ys.max()) + 17)
                if (x1 - x0) * (y1 - y0) > 0.25 * H * W:      # trocitos lejos unos de otros: ¿solo el cursor y el reloj?
                    try:
                        if gui.effect(good["png"], png)["changed"]:
                            return None
                    except (ValueError, cv2.error):
                        return None
                else:
                    lines = _console(png) if good.get("lines") is not None else None
                    if lines is not None:
                        lk["lines"] = lines
                    items = screen._console_items(lines) if lines is not None else ocr.read(png, zone=(x0, y0, x1, y1))
                    if _risky(items, W, H):
                        return None      # algo pide al alumno (o lo parece): que lo decida la lectura entera
        # la siguiente vez se compara con esta: solo cuenta lo que cambie a partir de aquí
        self._good[self.cur] = self._looks[self.cur] = lk
        self.screen, self._last_shot = png, time.time()
        return lk

    def guard(self, allow=()):
        """Se llama ANTES de teclear o hacer clic. Devuelve la mirada cuando la pantalla es usable: espera a que arranque,
        despierta la pantalla dormida, quita la cortina con un clic, acepta el aviso de administrador solo si se puede
        (`can_accept_uac`) y, si hace falta el alumno, le espera sin tocar nada. Nunca lanza por «no sé qué pantalla es»:
        ante la duda, devuelve. OJO: dentro de una terminal ya localizada, lo que espera (orden, contraseña de sudo…) lo
        dice `term.waiting`, no esto."""
        if self.on_pc():
            return self.look()
        m = self.machine()
        lk = self._quick(m)
        if lk is not None:
            return lk
        woke = clicked = accepted = turns = 0
        boot, carded = None, False
        while turns < 40:
            lk = self.look(fresh=True)
            st = lk["state"]
            kind = st["kind"]
            if kind == "desktop" or kind in allow:
                if kind == "desktop":
                    self._good[self.cur] = lk
                return lk
            if kind == "busy":      # un programa no responde: no se teclea nada, se espera
                if carded:
                    return lk      # ha pulsado «Continuar» con el aviso delante: él manda
                carded = self.wait_busy(st)
                continue
            if kind == "boot":
                if boot is None:
                    boot = time.time()
                    self.say("La máquina está arrancando: espero a que termine.")
                if time.time() - boot > BOOT_SECS:
                    self.note("La máquina lleva más de 3 minutos arrancando: sigo igualmente.")
                    return lk
                self.sleep(2)
                continue
            turns += 1
            if kind == "off":
                if woke < 3:
                    woke += 1
                    fleet.wake(m)
                    self.sleep(1.5)
                    continue
                if woke == 3:      # teclear a ciegas no: detrás puede haber un bloqueo con su campo de contraseña
                    woke += 1
                    if self.desatascar_aqui("negra", lambda: self.look(fresh=True)["state"]["kind"] != "off"):
                        continue      # (desatasco: Mayúsculas, que no escribe nada, y otra mirada)
                    if self.automatico():      # (sin tarjeta: «auto», «ia» y el Asistente) espera acotada y, si no, falla
                        if not self.wait_solo("off", lambda: self.look(fresh=True)["state"]["kind"] != "off", SOLO_OFF_SECS):
                            raise core.con_motivo(core.Stuck(
                                "La pantalla de la máquina sigue en negro: le he movido el ratón tres veces y he esperado "
                                f"{SOLO_OFF_SECS} s, y no se ve nada (puede estar apagada, dormida o colgada)."), "negra")
                        continue
                    self.wait_student("La pantalla de la máquina sigue en negro aunque he movido el ratón: puede estar "
                                      "dormida, bloqueada o apagada. Muévele el ratón tú (si pide la contraseña, escríbela) "
                                      "y sigo sola cuando se vea.", lambda: self.look(fresh=True)["state"]["kind"] != "off")
                    continue
                return lk      # el alumno ha pulsado «Continuar» con la pantalla en negro: él manda
            if kind == "curtain" and not clicked:
                clicked = 1
                w, h = m.size()
                self.say("Quito la cortina de bloqueo con un clic.")
                m.click(w // 2, h // 2)
                self.after_input()
                continue
            if kind == "uac_consent" and not accepted and self.can_accept_uac(st):
                accepted = 1      # un solo clic de «Sí» por cada vez que se mira: si vuelve a salir, contesta el alumno
                self.accept_uac(m, st)
                continue
            if kind == "uac_consent" and not getattr(self, "hazlo_tu", True):
                # (sin alumno) el «Sí» solo lo pulsa `can_accept_uac` (no se rebaja esa comprobación): si no toca, se
                # espera acotado por si lo cierra el propio programa y, si no, el paso falla para replantearlo
                if not self.wait_solo("uac", lambda: self.look(fresh=True)["state"]["kind"] != "uac_consent", SOLO_UAC_SECS):
                    raise core.con_motivo(core.Stuck(
                        "Windows pide permiso de administrador y no lo acepto sola (no lo ha provocado el guion justo "
                        f"antes, o el ajuste de aceptarlo está apagado); he esperado {SOLO_UAC_SECS} s y el aviso sigue ahí."),
                        "de_alumno")
                continue
            if kind == "uac_consent":
                # (no vale su «why»: dice que la app lo acepta, y aquí justo no se acepta solo)
                self.wait_student("Windows pide permiso de administrador: contesta tú en la máquina.",
                                  lambda: self.look(fresh=True)["state"]["kind"] != "uac_consent")
                continue
            if kind == "curtain" and self.automatico():
                # (sin tarjeta) la cortina no es contraseña: si el clic no la ha quitado, se espera acotado y, si no, falla
                if not self.wait_solo("curtain", lambda: self.look(fresh=True)["state"]["kind"] != "curtain",
                                      SOLO_CURTAIN_SECS):
                    raise core.con_motivo(core.Stuck(
                        "La pantalla de la máquina sigue con la cortina de bloqueo: he hecho clic en ella y he esperado "
                        f"{SOLO_CURTAIN_SECS} s, y no se quita."), "tapado")
                continue
            if st.get("who") == "student":      # (lo demás es contraseña, bloqueo o inicio de sesión: siempre el alumno)
                self.wait_student(st.get("why") or "La máquina necesita que hagas algo en ella.")
                continue
            return lk
        return lk

    def busy_now(self):
        """(M85) ¿Ahora mismo sale el aviso «el programa no responde»? Con el atajo de `guard` si la pantalla apenas ha
        cambiado; si no, una mirada nueva. En este ordenador, o sin poder mirar, no."""
        try:
            if self.on_pc():
                return False
            lk = self._quick(self.machine()) or self.look(fresh=True)
            return lk["state"].get("kind") == "busy"
        except core.Stopped:
            raise
        except Exception:  # noqa: BLE001
            return False

    def wait_busy(self, st):
        """«El programa no responde» (`screen.state` «busy», M82): no se manda nada, se ESPERA. Lo dice una vez y mira cada
        2 s; a los 15 s, UN clic en «Esperar» si se sabe dónde está (lo único que se pulsa de ese aviso: nunca «Forzar la
        salida» ni «Cerrar el programa»); si a los 45 s sigue, una tarjeta que sigue sola cuando el aviso se va. True si ha
        hecho falta la tarjeta."""
        program = str((st.get("detail") or {}).get("program") or "").strip()
        solo = self.automatico()      # (sin tarjeta: «auto», «ia» y el Asistente; con «ask», la de siempre)
        if solo and self.solo_done("busy"):      # (sin tarjeta) ya se esperó en este paso: no se repite la espera entera
            raise core.con_motivo(core.Stuck(self._busy_msg(program, False)), "no_responde")
        self.say(st.get("why") or (f"«{program}» no responde" if program else "Un programa no responde") + ": espero a que vuelva.")
        start, clicked = time.time(), False
        while time.time() - start < BUSY_SECS:
            self.sleep(2)
            st = self.look(fresh=True)["state"]
            if st.get("kind") != "busy":
                return False
            wait = (st.get("detail") or {}).get("wait")
            if wait and not clicked and time.time() - start >= BUSY_CLICK:
                clicked = True
                m = self.machine()
                sent = getattr(m, "last_input", None)
                m.click(int(wait[0]), int(wait[1]))
                self.snap_keep(sent)      # (M85) «Esperar» no abre nada: lo que salga después sigue siendo de la última acción
                self.after_input(limit=2.0)
        # (desatasco) con «ask», antes de la tarjeta: un poco más de espera y otra mirada, nunca «Forzar la salida» (sin
        # tarjeta, esa espera ya es la de `wait_solo`, acotada)
        if not solo and self.desatascar_aqui("no_responde", lambda: self.look(fresh=True)["state"].get("kind") != "busy"):
            return False
        if solo:      # (sin tarjeta) un rato más (unos 2 min en total) y, si sigue, el paso falla y se deja para el final
            if self.wait_solo("busy", lambda: self.look(fresh=True)["state"].get("kind") != "busy", SOLO_BUSY_SECS):
                return False
            raise core.con_motivo(core.Stuck(self._busy_msg(program, clicked)), "no_responde")
        who = f"El programa «{program}» de la máquina" if program else "Un programa de la máquina"
        self.wait_student(f"{who} no responde. Espera a que vuelva o ciérralo tú; sigo sola en cuanto el aviso se vaya.",
                          lambda: self.look(fresh=True)["state"].get("kind") != "busy")
        return True

    @staticmethod
    def _busy_msg(program, clicked):
        """(sin alumno) La frase llana del paso fallado por un programa que no responde: qué se ve y qué se ha hecho."""
        who = f"El programa «{program}» de la máquina" if program else "Un programa de la máquina"
        did = " y he pulsado «Esperar» en el aviso" if clicked else ""
        return f"{who} no responde: he esperado {BUSY_SECS + SOLO_BUSY_SECS} s{did}, y el aviso sigue ahí."

    @property
    def by_ai(self):
        """True mientras se ejecuta una acción que propuso la IA (o una solución recordada, que también salió de ella)."""
        return self.__dict__.get("_by_ai", False)

    @by_ai.setter
    def by_ai(self, on):
        """Si esa acción mandó algo a la máquina, se apunta cuándo: el aviso de administrador sale 1-3 s DESPUÉS (cuando el
        paso ya se repite y `by_ai` vuelve a ser False) y, mientras la app no mande otra cosa, lo ha provocado la IA."""
        d = self.__dict__
        m = (d.get("vms") or {}).get(d.get("cur"))
        sent = getattr(m, "last_input", None) or 0
        if on and not d.get("_by_ai"):
            d["_ai_from"] = sent
            d["_ai_thread"] = threading.get_ident()      # (los avisos de ese hilo son internos: `note`, `ai_acting`)
        elif not on and d.get("_by_ai") and sent != d.get("_ai_from"):
            d.setdefault("_ai_sent", {})[d.get("cur")] = sent
        d["_by_ai"] = bool(on)

    def can_accept_uac(self, state):
        """¿Se puede aceptar solo el aviso de administrador de Windows? Solo si se cumple TODO: el ajuste está activado,
        es una máquina (nunca este ordenador), es el aviso de Sí/No con el punto del «Sí» calculado, lo ha provocado el
        guion (la app ha mandado algo a esa máquina hace menos de 90 s) y la última acción no la propuso la IA (ni ahora
        ni lo último que se mandó a la máquina: el aviso tarda en salir)."""
        m = self.vms.get(self.cur)
        sent = getattr(m, "last_input", None) or 0
        by_ai_last = sent <= self.__dict__.get("_ai_sent", {}).get(self.cur, -1)
        return bool(self.settings.get("uac_auto") and not self.on_pc() and m is not None and state.get("kind") == "uac_consent"
                    and state.get("yes") and time.time() - sent <= UAC_SECS and not self.by_ai and not by_ai_last
                    and not self.__dict__.get("_undoing"))      # (volviendo atrás no se acepta nada)

    def accept_uac(self, m, st):
        """Un clic en «Sí» y espera (hasta 6 s) a que el aviso desaparezca. Nunca un segundo clic: si sigue ahí, el alumno."""
        program = (st.get("detail") or {}).get("program") or "un programa"
        m.click(*st["yes"])
        self.after_input(limit=4.0)
        for k in range(6):      # unos 6 s en total
            if self.look(fresh=True)["state"]["kind"] != "uac_consent":
                self.note(f"He aceptado el aviso de administrador de Windows («{program}»).")
                return
            self.sleep(1)
        if not getattr(self, "hazlo_tu", True):      # (sin alumno) nunca un segundo clic: espera acotada y, si no, falla
            if not self.wait_solo("uac", lambda: self.look(fresh=True)["state"]["kind"] != "uac_consent", SOLO_UAC_SECS):
                raise core.con_motivo(core.Stuck("Windows sigue pidiendo permiso de administrador: he pulsado «Sí» una "
                                                 f"vez, he esperado {SOLO_UAC_SECS} s y el aviso sigue ahí."), "de_alumno")
            return
        self.wait_student("Windows sigue preguntando si permites el cambio y mi clic no ha servido: contesta tú en la máquina.",
                          lambda: self.look(fresh=True)["state"]["kind"] != "uac_consent")

    def after_input(self, box=None, limit=4.0):
        """Después de mandar algo (tecla, texto, clic): la pantalla va con RETRASO. Espera a que CAMBIE (hasta `limit`
        segundos, mirando cada 0,4 s; dentro de `box` si se da) y a que se quede quieta 0,6 s, y devuelve la captura.
        Si no cambia nada en `limit`, la devuelve igual. Con máquinas de mentira no espera. `box` solo tras teclear en la
        terminal (ahí lo tecleado siempre se ve): si no cambia nada, cuenta para `frozen`."""
        m = self.machine()
        base = (self._looks.get(self.cur) or {}).get("png")
        png = m.screenshot()
        if base is None or _thumb(png) is None:
            self.screen = png      # (la última captura: la foto de rectify la usa como «después» de la acción)
            return png
        start, moved, prev, still = time.time(), False, png, time.time()
        while True:
            now = time.time()
            if not moved and _moved(base, png, box):
                moved, still = True, now
            elif moved and _moved(prev, png, box):
                still = now
            elif moved and now - still >= 0.6:
                break
            if (not moved and now - start >= limit) or now - start >= 2 * limit:
                break
            prev = png
            self.sleep(0.4)
            png = m.screenshot()
        self._felt(base, png, box, moved)
        self.screen, self._last_shot = png, time.time()
        return png

    def _felt(self, base, png, box, moved):
        """La cuenta, en el paso de ahora, de lo tecleado en la terminal que no ha cambiado NADA en la pantalla (ni dentro
        ni fuera de `box`; el reloj y el cursor no cuentan) y de si algo sí la ha cambiado. Para `frozen`. Solo cuenta lo
        mandado con `box` (la terminal: lo tecleado ahí SIEMPRE se ve): un clic o una tecla de rescate sin efecto no prueban
        nada (hay rótulos y zonas que no reaccionan, y un Escape sin nada que cerrar no cambia nada)."""
        f = self.__dict__.get("_felt_at")
        if not f or (f["i"], f["vid"]) != (self.i, self.cur):
            f = self._felt_at = {"i": self.i, "vid": self.cur, "typed": 0, "live": False, "png": None}
        if moved or (box is not None and _moved(base, png)):
            f["live"] = True
        else:
            f["typed"] += box is not None
            f["png"] = png

    def frozen(self):
        """¿Parece colgada la máquina? En este paso, lo tecleado en la terminal no ha salido dos veces y nada de lo mandado
        (tampoco el clic para darle el teclado) ha cambiado la pantalla."""
        f = self.__dict__.get("_felt_at")
        return bool(f and not self.on_pc() and (f["i"], f["vid"]) == (self.i, self.cur) and f["typed"] >= 2 and not f["live"])

    def hung(self):
        """Lo tecleado en la terminal no sale y nada cambia la pantalla: la IA no puede arreglarlo y seguir con otros pasos
        solo suma fallos. Primero VirtualBox (`vbox_sin_perder`: reanudar la que está en pausa, encender la apagada) y el
        desatasco, que con permiso la reinicia una vez (`desatasco.arreglo_vbox`). Con «ask» en «Código», se le dice al alumno lo
        que se ha visto (sin afirmar más) y que, si de verdad no responde, la reinicie; se sigue sola cuando la pantalla
        cambie (con «Continuar», también). Con «auto» o «ia», y en el Asistente, nadie espera a nadie: la espera acotada
        (`wait_solo`) y, si no vuelve, el paso falla con una frase llana (`core.Stuck`) y se deja para el final."""
        self.snap_cut(student=True)      # tras reiniciarla no hay nada que deshacer
        m, f = self.vms.get(self.cur), self._felt_at
        name = getattr(m, "name", None) or self.vm_names.get(self.cur, self.cur)

        def back():
            try:
                return _moved(f["png"], m.screenshot())
            except Exception:  # noqa: BLE001  (mientras se reinicia, la captura puede fallar)
                return False
        # (desatasco) primero lo de VirtualBox que no pierde nada: en pausa se reanuda; apagada o guardada, se enciende
        fixed = self.vbox_sin_perder()
        ask = not self.automatico()
        if not fixed and not ask:      # (sin tarjeta) una espera acotada, por si vuelve sola
            fixed = self.wait_solo("hung", back, SOLO_HUNG_SECS)
        self.__dict__.pop("_sin_reiniciar", None)      # (lo de una vez anterior no vale para esta: lo dice la de ahora)
        if not fixed:      # lo último: reiniciarla desde VirtualBox, con el permiso del alumno (desatasco.arreglo_vbox)
            fixed = self.desatascar_aqui("colgada", back)
        if not fixed and not ask:
            # (sin tarjeta) no ha vuelto ni se ha podido reiniciar: el paso falla con lo que se ve (lo recoge el bucle)
            why = (" No la reinicio: no tengo tu permiso (se cambia en Ajustes)."
                   if self.__dict__.pop("_sin_reiniciar", None) == name else "")
            raise core.con_motivo(core.Stuck(f"La máquina «{name}» parece colgada: lo que tecleo en su terminal no sale y "
                                             f"nada de lo que le mando cambia su pantalla; he esperado {SOLO_HUNG_SECS} s "
                                             f"y sigue igual.{why}"), "colgada")
        if not fixed and ask:
            self.wait_student(f"Lo que tecleo en la terminal de «{name}» no sale y nada de lo que le mando cambia su pantalla: "
                              "parece colgada. Mírala: si de verdad no responde, reiníciala desde VirtualBox (Máquina → "
                              "Reiniciar) y sigo sola cuando vuelva. Si responde, pulsa «Continuar».", back)
        for d in (self.terms, self._looks, self._good):      # lo que se sabía de su pantalla y su terminal ya no vale
            d.pop(self.cur, None)
        self._felt_at, self.last_out = None, None

    def awake(self):
        """Pantalla de la VM; si está apagada o en negro, intenta despertarla."""
        m = self.machine()
        png = m.screenshot()
        if vmlib.is_blank(png):
            m.wake()
            self.sleep(1.5)
            png = m.screenshot()
            if vmlib.is_blank(png):
                if getattr(self, "_blank_at", None) != self.i:
                    self._blank_at = self.i      # (lo ve el alumno aunque lo haya descubierto una acción de la IA)
                    self.note("La pantalla de la VM está en negro o apagada.", interno=False)
        return png

    def floor(self):
        """Hasta dónde llega la parte útil de la pantalla. En Windows se quita la barra de tareas; en Linux no se quita
        nada: una terminal llena llega hasta abajo del todo y ahí está su último renglón."""
        m = self.machine()
        return m.size()[1] * (0.94 if getattr(m, "windows", False) else 1.0)

    def settle(self, limit=8, step=0.4):
        """Espera a que la pantalla de la VM deje de cambiar (la comanda ha acabado de escribir su salida)."""
        m, end = self.machine(), time.time() + limit
        prev, calm = m.screenshot(), 0
        if _thumb(prev) is None:      # no es una imagen (máquinas de mentira): no hay nada que esperar
            return prev
        while time.time() < end:
            self.sleep(step)
            cur = m.screenshot()
            calm = calm + 1 if vmlib.same_screen(prev, cur) else 0
            prev = cur
            if calm >= 2:
                break
        self.screen = prev
        return prev

    def vm_name_of(self, vid, label=""):
        """El nombre en VirtualBox de la máquina con ese id, sin cambiar la máquina en la que se está trabajando."""
        cur = self.cur
        try:
            self.cur = vid
            if label:
                self.vm_names.setdefault(vid, label)
            return self.machine().name
        finally:
            self.cur = cur

    # ---------------------------------------------------------------- pasos

    def step(self, st):
        fn = st["fn"]
        self.__dict__.get("_decididos", set()).discard(self.i)      # (lo decidido por la persona, de este intento)
        if self.i in getattr(self, "skip", ()) and st is self.steps[self.i]:      # la IA vio que lo que pedía este paso ya estaba hecho (ver ai_help)
            self.skip.discard(self.i)
            if fn in ORDERS:      # (C) su orden no se ha tecleado: no hay salida suya que comprobar detrás
                self.orden_previa = {"i": self.i, "cmd": str(st["a"][0] if st.get("a") else ""), "hecha": False,
                                     "saltada": True}
            return
        if fn in ("tecleja", "tecla", "escriu"):
            key = st["a"][0].strip().lower()
            self.keys_aim(fn, key)      # (steps_gui) si tocaba una ventana que no se abrió o delante está la terminal, no se teclea
            if self._dead:      # el programa donde había que teclear esto no llegó a abrirse: en la terminal sería otra cosa
                if self._dead != "(dicho)":
                    self.note(f"No he tecleado los pasos que iban dentro de «{self._dead}», porque no se abrió.")
                    self._dead = "(dicho)"
                return
            if (fn == "escriu" and self._ended) or (fn == "tecla" and self._ended == "pager" and key in ("q", "space", "espacio", "return", "enter")):
                self.say("No hace falta: la orden anterior ya había terminado sin preguntar nada.")
                return
        elif fn not in QUIET:
            self._dead = self._ended = None
        if fn == "tecleja":
            self._ended = None
        do = getattr(self, "do_" + fn, None)
        if do is None:
            raise NoRetry(f"El paso «{fn}» todavía no está disponible.")
        a = [self.subst(x) for x in st["a"]]
        if self.i in self.swap and self.i < len(self.steps) and st is self.steps[self.i]:
            a[0] = self.swap[self.i]      # el rescate vio que aquí ese botón se llama de otra manera
        self.win = self.subst(st.get("w") or "") or None
        opened = fn in WINDOW_ACTIONS and self.snap_begin(fn, a)      # la foto de antes, por si hay que volver atrás
        mark, prev = None, getattr(self, "orden_previa", None)
        if fn in ORDERS:      # (encargo «preguntas», C) la orden de la que dependen las comprobaciones de detrás
            mark = self.orden_previa = {"i": self.i, "cmd": str(a[0] if a else ""), "hecha": False}
        # (la respuesta del guion a la pregunta de esa orden: hasta que no sale bien, la orden no ha terminado)
        answer = fn in ANSWER_STEPS and prev is not None and prev.get("espera") and getattr(self, "_pending", None)
        try:
            do(a, st)
        except BaseException:
            if answer:
                prev.update(espera=False, tras=self.i)
            raise
        finally:
            self.win = None
            if opened:
                self.snap_end()      # (antes de la revisión: si la IA dice que no, ya hay con qué deshacer)
        waits = bool(getattr(self, "_pending", None))
        if mark is not None:      # (la orden ha terminado, o espera la respuesta que trae el guion detrás)
            mark["espera" if waits else "hecha"] = True
        elif answer and not waits:
            prev.update(espera=False, hecha=True)
        self.review_action(fn, a)

    def do_titol(self, a, st):
        self.ctx_part, self._fails_part = "", 0
        self.evidence = []      # lo comprobado en el apartado de antes no se recuadra en las capturas de este
        self.add("h", a[0].count(".") + 1, f"{a[0]} {a[1]}")

    def do_text(self, a, st):
        self.add("p", a[0])

    def add_context(self, text, st):
        """El primer `context` (o los que van antes de cualquier `titol`) es el objetivo de toda la práctica; los demás,
        del apartado en curso, hasta el siguiente `titol`."""
        k = next((n for n, s in enumerate(self.steps) if s is st), len(self.steps))
        if not any(s["fn"] == "titol" for s in self.steps[:k]):
            self.ctx_all = f"{self.ctx_all} {text}".strip()
        else:
            self.ctx_part = f"{self.ctx_part} {text}".strip()

    def do_context(self, a, st):
        self.add_context(a[0], st)

    def do_manual(self, a, st):
        self.ask("manual", a[0])

    def do_pregunta(self, a, st):
        self.vars[st["a"][0].strip()] = str(self.ask("pregunta", a[1], var=st["a"][0].strip()) or "").strip()

    def do_ip_de(self, a, st):
        var, label = st["a"][0].strip(), a[2] or self.vm_names.get(a[1], a[1])
        ip = vmlib.guest_ip(self.vm_name_of(a[1] or "vm", a[2]))
        if ip:
            self.say(f"La IP de {label} es {ip} (me la da VirtualBox).")
        else:
            ip, cmd = self.ip_by_terminal(a[1] or "vm")
            if ip:
                self.say(f"La IP de {label} es {ip} (la he leído en su terminal con «{cmd}»).")
            elif self.automatico():      # (sin tarjeta: buscarla no es cosa del alumno) el paso falla y se deja para el
                # final; lo que use luego esa variable falla también, sin preguntar por ella (`value`)
                self.__dict__.setdefault("_sin_ip", set()).add(var)
                self.fail_step(f"No he podido saber la IP de {label}: VirtualBox no la da y en su terminal no la he "
                               "leído.", "no_encuentro")
            else:      # lo último, con «ask»: preguntar
                ip = str(self.ask("pregunta", f"No he podido saber sola la IP de {label}. Míralo en esa máquina (ip a, "
                                              "ipconfig) y escríbela aquí.", var=var) or "").strip()
        self.__dict__.get("_sin_ip", set()).discard(var)
        self.vars[var] = ip

    def ip_by_terminal(self, vid):
        """Sin Guest Additions VirtualBox no sabe la IP: se va a esa máquina, se ejecuta en su terminal `hostname -I` (o
        `ipconfig` en Windows) sin captura ni revisión, se lee la IP y se vuelve a la máquina en la que se estaba, con lo
        que se sabía de su última orden intacto. Devuelve (ip, orden) o (None, orden) si no se ha podido."""
        keep = (self.cur, self.last_out, self.last_kind, self._dead, self._ended, getattr(self, "_pending", None))
        cmd = ""
        try:
            self.cur = vid
            self.machine()
            cmd = "ipconfig" if self.os_kind() == "windows" else "hostname -I"
            self.term_ready()
            _, sent, _ = self.type_command(cmd)
            self.machine().enter()
            out = self.after_command(cmd, "", None, sent, quiet=True) or {}
            nets = [st["a"][1] for st in self.steps if st["fn"] == "xarxa_nat" and len(st["a"]) > 1]
            return _pick_ip(out.get("rows") or [], nets), cmd
        except Stopped:
            raise
        except Exception:  # noqa: BLE001  (no hay terminal, no responde…: se pregunta)
            return None, cmd
        finally:
            self.cur, self.last_out, self.last_kind, self._dead, self._ended, self._pending = keep

    def do_xarxa_nat(self, a, st):
        try:
            self.say(vmlib.nat_network(a[0].strip(), a[1]))
        except vmlib.VMError as e:
            raise core.con_motivo(NoRetry(str(e)), "vbox") from None

    def do_connecta_xarxa(self, a, st):
        if self.on_pc():
            raise NoRetry("connecta_xarxa va después de un paso «vm»: conecta una máquina virtual, no este ordenador.")
        try:
            done = vmlib.attach_nat(self.machine().name, a[0].strip())
        except vmlib.VMError as e:
            raise core.con_motivo(NoRetry(str(e)), "vbox") from None
        (self.say if "ya estaba" in done else self.note)(done)
        if "ya estaba" not in done:
            end, ip = time.time() + 60, None      # se espera a que la red le dé dirección (si la máquina la pide)
            while time.time() < end and not ip:
                self.sleep(3)
                ip = vmlib.has_lease(self.machine().name, a[0].strip())
            if ip:
                self.say(f"La red «{a[0].strip()}» le ha dado la dirección {ip}.")
                self.sleep(6)      # y unos segundos para que el sistema termine de configurarla
            else:
                self.say("La máquina no ha pedido dirección en un minuto (normal si tiene una IP fija puesta). Sigo.")

    def do_connecta_pont(self, a, st):
        if self.on_pc():
            raise NoRetry("connecta_pont va después de un paso «vm»: conecta una máquina virtual, no este ordenador.")
        try:
            done = vmlib.attach_bridged(self.machine().name, (a[0] if a else "").strip() or 1)   # comprueba que sea del 1 al 8
        except vmlib.VMError as e:
            raise core.con_motivo(NoRetry(str(e)), "vbox") from None
        (self.say if "ya estaba" in done else self.note)(done)
        if "ya estaba" not in done:
            self.sleep(8)      # la máquina tarda unos segundos en pedir dirección a la red de verdad

    def do_vm(self, a, st):
        self.cur = a[0]
        self.last_point = None
        self.vm_names[a[0]] = a[1] or a[0]
        if a[2:3] and a[2]:
            self.vm_os[a[0]] = a[2]
        self.machine()

    def do_espera(self, a, st):
        try:
            secs = core.num(a[0], 1)
        except ValueError:
            secs = None
        if secs is None or not 0 <= secs <= 86400:      # («dos», «-3», «inf»: repetir no lo arregla, y una nan no acabaría)
            raise NoRetry(f"«{a[0]}» no es un número de segundos: no sé cuánto esperar. Pon un número, como 5.")
        self.sleep(secs)

    def line(self, st):
        return st["fn"] + "".join(f' "{x}"' for x in st["a"] if x)

    def key(self, i):
        return f"{self.doc.get('practica') or ''} | {i + 1} | {self.line(self.steps[i])}"      # con el número: el mismo texto en otro paso no vale

    # ---------------------------------------------------------------- el bucle

    def cond_ok(self, st):
        """¿Toca hacer un paso con condición `si_veu`, `si_no_veu` o `si_surt`? (`si_surt` tras una orden que no se ha
        hecho: no ha salido nada, aunque el texto estuviera en la pantalla de antes)"""
        c, text = st.get("c"), self.subst(st.get("ct", ""))
        if c == "veu":
            return bool(self.locate(text, 1, 1.5))
        if c == "noveu":
            return not self.locate(text, 1, 1.5)
        if c == "surt":
            return bool(self.last_out) and not self.orden_sin_hacer() and term.expected(self.last_out, text)
        return True

    def orden_sin_hacer(self):
        """(encargo «preguntas», C) Si lo último que miró la terminal es una orden que no se llegó a teclear o no terminó
        (falló, se aparcó, se quedó preguntando, se canceló), el paso de esa orden ({"i", "cmd"}); si no, None. Las
        comprobaciones que miran «la salida de la orden de antes» no se evalúan entonces contra la pantalla."""
        p = getattr(self, "orden_previa", None)
        if not p or p.get("hecha") or p.get("espera"):
            return None      # (hecha, o esperando la respuesta que trae el guion: su pregunta sí se puede mirar)
        if self.last_kind == "orden":
            return p
        # (tras la respuesta del guion que no salió bien: la orden sigue sin terminar, aunque el último paso fuera esa
        # respuesta; si detrás ha habido otra acción, lo que se mira ya es lo suyo)
        k = p.get("tras")
        if k is not None and k < self.i and all(self.steps[j]["fn"] in NOT_ACTIONS for j in range(k + 1, self.i)):
            return p
        return None

    def decidido(self, i, e):
        """(encargo «preguntas») ¿Lo que ha pasado en el paso `i` lo ha decidido la persona en su tarjeta (cancelar la orden,
        o contestar ella su pregunta)? Entonces ni se repite, ni la IA, ni otro camino, ni su plan B."""
        return bool(core.detalle_de(e).get("decidido")) or i in (self.__dict__.get("_decididos") or ())

    def rescue_order(self, i, e, tried):
        """Qué hacer con un paso que ha fallado, en este orden: una segunda mirada a los 2 s (la pantalla va con retraso),
        el plan B escrito si NO es un manual, desatascar según el motivo del fallo (`desatasco.py`, sin IA), lo que
        funcionó otra vez, el rescate, un reintento, la IA, otro camino escrito por la IA (`consulta.py`) y, por último, el
        plan B manual (en la segunda vuelta, un paso que se dejó para el final no repite lo recordado, el rescate ni la IA:
        ya los tuvo).
        Devuelve "retry", "hecho" (lo que pedía ya está hecho, o se ha hecho por otro camino), "planb", "fail" o "ask"."""
        # (el fallo de ahora, con su paso: lo mira el desatasco antes de «esto hazlo tú», recover.ai_last)
        self.__dict__["_err_now"], self.__dict__["_err_now_i"] = e, i
        end = self.block_end(i)
        nxt = self.steps[end + 1] if end + 1 < len(self.steps) else {}
        plan_b, manual_b = nxt.get("c") == "falla", nxt.get("c") == "falla" and nxt.get("fn") == "manual"
        hard = isinstance(e, (NoRetry, AppError))      # (un fallo de la propia app no lo arregla repetir ni la IA)
        # (integridad) el programa de la orden no existe: repetirla tal cual no cambia nada (y el aviso puede tardar)
        missing = bool(core.detalle_de(e).get("no_existe"))
        if self.left_off():
            return "fail"      # el alumno ya eligió seguir sin esta máquina: ni rescate ni otra pregunta
        det = core.detalle_de(e)
        # (encargo «preguntas») lo ha decidido la persona en su tarjeta, o es una comprobación cuya orden no se ha hecho
        # (C): ni repetirlo, ni la IA, ni otro camino lo arreglan; tampoco otra tarjeta (la persona ya sabe por qué)
        if self.decidido(i, e) or det.get("depende") is not None:
            return "fail"
        if (dict.get(self._looks.get(self.cur) or {}, "state") or {}).get("kind") == "busy":
            self.guard()      # (M82) un programa que no responde: primero se le espera; ni rescate ni IA sobre ese aviso
        if self.frozen() and "(colgada)" not in tried:
            tried.append("(colgada)")      # ni reintentos ni IA: no puede arreglarlo nadie más que el alumno
            self.hung()
            return "retry"
        if not hard and not missing and not isinstance(e, core.Misstep) and "(segunda mirada)" not in tried:
            tried.append("(segunda mirada)")
            self.say(f"{e} Vuelvo a mirar dentro de 2 s.", "warn")
            self.sleep(2)
            return "retry"
        if isinstance(e, core.Misstep) or "(segunda mirada)" in tried:      # ¿lo ha estropeado la acción anterior? (rectify.py)
            got = self.rect_rung(i, e, tried)
            if got:
                return got
        if plan_b and not manual_b:
            self.say(f"{e} Pruebo el plan B.", "warn")
            return "planb"
        # (rectify, J) el único sitio con el texto ya se pulsó y abrió algo que no tocaba: buscarlo de otras maneras o
        # repetirlo no sirve; directo a la IA (o a darlo por perdido)
        vetoed = isinstance(e, core.Vetoed)
        if not isinstance(e, AppError):      # mirar otra vez y aplicar la receta de su motivo (una vez por paso y motivo)
            got = self.desatascar(i, e, tried)
            if got:
                return got
        # (desatasco) en la segunda vuelta, lo que se dejó para el final ya tuvo su escalera entera: ni lo recordado, ni
        # otras maneras, ni la IA otra vez (ni una consulta más por él); sí la segunda mirada, el desatasco y un reintento
        again = self.ya_tuvo_escalera(i)
        ia = self.onfail == "ia" and not again
        if not hard:
            self.by_ai = True      # lo recordado salió de la IA otro día: el aviso de administrador que provoque no se acepta solo
            try:
                fixed = not vetoed and not again and self.remembered(i, tried)
            finally:
                self.by_ai = False
            if fixed:
                return "retry"
            if isinstance(e, vmlib.VMError) and not vetoed and not again and self.try_unstick(i, tried):
                return "retry"
            if "(reintento)" not in tried and "(rescate)" not in tried and not vetoed and not missing:      # si ya se ha buscado de todas las maneras, repetir no aporta
                tried.append("(reintento)")
                self.say(f"{e} Reintento.", "warn")
                self.sleep(3)
                return "retry"
            if ia and tried.count("(ia)") < recover.topes()[0]:      # (P1: tantas como consultas por paso)
                tried.append("(ia)")
                if self.ai_help(i, str(e), tried):
                    return self.after_ai(i)
            elif ia and self.ai_last(i, tried):      # (HR-15) sin más consultas: el «hazlo tú» aplazado
                return self.after_ai(i)
        self.rect_ai_left(i, tried)      # (M87) lo que dejó abierto la IA al intentarlo no se queda delante (rectify.py)
        # (consulta.py) el último recurso antes de dejarlo para el final o de su plan B manual: la IA escribe otro camino
        # para hacer lo mismo (con el manual de la máquina y los foros), pasa el cerrojo y se hace. Solo en «Código» con «ia»
        if not isinstance(e, AppError) and self.reescribir(i, e, tried):
            return "hecho"
        if manual_b:
            self.say(f"{e} Queda el plan B: lo haces tú.", "warn")
            return "planb"
        return "ask" if self.onfail == "ask" else "fail"

    def after_ai(self, i):
        """Lo que sigue cuando la IA ha hecho algo en el paso `i`: "hecho" si antes de la tarjeta de «esto hazlo tú» el
        paso ha quedado hecho (lo pedido ya se ve, o se ha hecho por otro camino: `recover.ai_last`); si no, "retry"."""
        return "hecho" if self.__dict__.pop("_hecho_ya", None) == i else "retry"

    def left_off(self):
        """¿El alumno eligió seguir sin la máquina del paso (no cabía en la memoria, o no la tiene)?"""
        return (not self.cur.startswith("pc:") and self.cur not in self.vms
                and self.cur in self.__dict__.get("_no_room", ()) and self._mstate.get(self.cur) in (NO_ROOM, NOT_HAVE))

    def give_up(self, i, e, png=None):
        """El paso se da por fallado y se sigue. Devuelve el paso por el que seguir. `png`: lo que se guarda como foto del
        fallo en vez de la pantalla de ahora (al rectificar, lo que abrió la acción: la pantalla ya está como antes).
        - Con «auto» o «ia», si no es cosa de la persona, el paso se deja para el final (`desatasco.aparcar`): lo que va
          detrás de él en su apartado y su máquina espera con él, y al acabar se le da la segunda vuelta.
        - FRENO: solo para lo que de verdad es de la persona (motivo «de_alumno») y en la pestaña «Código»: si fallan 3
          pasos de acción seguidos (o 6 en el mismo apartado), se para y se le pregunta qué hacer. En el Asistente nunca
          (no hay nadie delante a quien preguntar)."""
        msg = self.fail_msg(i, e)      # (HR-15) con lo que dijo la IA, si pidió al alumno algo que no se aceptó
        mot = desatasco.motivo(self, e)
        action = self.steps[i]["fn"] not in NOT_ACTIONS + ("neteja",) and not self.left_off()
        # (lo que se está rectificando ya ha tenido su segunda vez: vuelta atrás y repetición con su escalera entera)
        if action and not self.__dict__.get("_rect") and self.aparcar(i, e, msg, mot):
            self.say(f"{msg} Lo dejo para el final y sigo con lo que no depende de él.", "warn")
            self.keep_fail(i, png)
            return i + 1
        self.say(f"{msg} Sigo sin este paso.", "error")
        self.keep_fail(i, png)
        self.failed.append(self.no_hecho(i, msg, mot))
        if not action:
            return i + 1
        self._fails_row += 1
        self._fails_part += 1
        if self._fails_row < 3 and self._fails_part < 6:
            return i + 1
        many = f"{self._fails_row} pasos seguidos" if self._fails_row >= 3 else f"{self._fails_part} pasos en este apartado"
        self._fails_row = self._fails_part = 0
        if mot != desatasco.DE_ALUMNO or not getattr(self, "hazlo_tu", True):
            return i + 1      # (lo que no es de la persona no para la práctica: ni tarjeta ni espera)
        label = "este ordenador" if self.on_pc() else self.vm_names.get(self.cur, self.cur)
        choice = self.ask("error", f"Han fallado {many} en {label}. El último: {e} Hace falta que lo mires tú en la máquina. "
                                   f"«Reintentar» repite el paso {i + 1}; «Ya lo he hecho yo, seguir» lo cuenta como hecho "
                                   "por ti y sigue con el siguiente; «Parar» para la práctica.")
        if choice == "stop":
            raise Stopped()
        self.failed.pop()
        if choice == "retry":
            self.de_cero(i)      # (la escalera de cero: también el desatasco)
            return i
        self.done_steps.append(i)      # «Ya lo he hecho yo»: hecho por el alumno, no fallado
        self.say(f"Cuento el paso {i + 1} como hecho por ti.")
        self.save_progress()
        return i + 1

    def forget_old_fails(self):
        """Al repetir la práctica desde el principio, las capturas de los pasos que fallaron la vez anterior se quitan:
        en la carpeta solo quedan las de esta vez."""
        if self.start:
            return      # (retomando desde un paso, lo de antes sigue siendo de esta práctica)
        for f in self.outdir.glob("fallo-paso-*.png"):
            try:
                f.unlink()
            except OSError:
                pass

    def _main(self):
        try:
            self.forget_old_fails()
            with self.busy:
                for k in self.wanted_vars():
                    self.value(k)
                if self.verify:
                    if ai.ready():
                        self.verifier = Verifier(self)
                        self.say("Revisión con IA activada: irá diciendo si cada orden y cada captura han salido bien.")
                    else:
                        self.say("La revisión con IA está activada pero no hay ninguna IA lista (falta poner la clave en "
                                 "«Tus datos y teclado»). Sigo sin ella.", "warn")
                try:
                    self.prepare()
                except (Stopped, KeyboardInterrupt, vmlib.NoAPI):      # sin vboxapi no hay práctica posible
                    raise
                except Exception as e:  # noqa: BLE001  (cada máquina se vuelve a intentar al llegar a su paso)
                    self.say(f"No he podido preparar las máquinas: {e}", "error")
            self.pasos(self.start, len(self.steps))
            self.segunda_vuelta()      # (desatasco.py) UNA vez: lo que se dejó para el final
            self.cerrar_pendientes()
            self.i = len(self.steps) - 1
            if self.verifier:
                self.verifier.flush(25)      # los últimos pasos, antes de cerrar
                self.review_pause()
                if self.verifier.summary():
                    self.say(self.verifier.summary(), "warn" if self.verifier.fails else "ia")
            self.i = len(self.steps)
            self.result = self.write_docx()
            self.say("Documento creado: " + self.result, "ok")
            self.status = "done"
        except Stopped:
            self.say("Parado.", "warn")
            self.status = "stopped"
            self.cerrar_pendientes()      # (lo dejado para el final sin volver a él: no hecho, nunca hecho)
            self.partial_docx()
        except vmlib.NoAPI as e:      # no es un fallo de la aplicación: falta instalar algo, y el aviso ya dice qué
            self.say(str(e), "error")
            self.status = "error"
            self.cerrar_pendientes()
        except Exception as e:  # noqa: BLE001
            self.say(f"Algo ha fallado dentro de la aplicación ({type(e).__name__}: {e}). {CRASH}", "error")
            self.status = "error"
            self.cerrar_pendientes()
            self.partial_docx()
        finally:
            self.prompt = None
            if self.heart:
                self.heart.stop()
            if self.verifier:
                self.verifier.close()
            self.write_record()
            for m in self.vms.values():
                m.close()
            host.stop()      # deja de compartir la pantalla de este ordenador (y GNOME quita su indicador)

    def pasos(self, i, end, cuales=None):
        """El bucle de los pasos, de `i` hasta antes de `end`: cada paso con su escalera de rescate si falla. `cuales`: en
        la segunda vuelta, los únicos pasos que se hacen (los demás se saltan). En la primera pasada, lo que va detrás de
        un paso dejado para el final (mismo apartado y misma máquina) espera con él (`desatasco.detras_de_aparcado`)."""
        prev_failed, tried = False, []
        while i < end:
            with self.busy:
                self.i = i
                if self._stop:
                    raise Stopped()
                self.review_pause()      # si el revisor ha visto un fallo en un paso anterior, se cuenta antes de seguir
                st = self.steps[i]
                cond = st.get("c") or ""
                if cuales is not None and i not in cuales:      # (segunda vuelta) ni hecho otra vez ni de otra máquina
                    i += 1
                    continue
                behind = self.detras_de_fallado(i) if cuales is not None else None
                if behind is not None:      # (segunda vuelta) lo de detrás de uno que sigue sin salir no se hace a ciegas
                    self.sin_hacer_detras(i, behind)
                    prev_failed, i = False, i + 1
                    continue
                parked = self.detras_de_aparcado(i)
                if parked is not None:      # espera con el paso del que depende a la segunda vuelta
                    self.dejar_detras(i, parked)
                    prev_failed, i = False, i + 1
                    continue
                try:
                    # pasos con condición: plan B del anterior, o solo si se ve / no se ve / sale un texto
                    if cond == "falla" and not prev_failed:
                        i += 1
                        continue
                    if cond == "surt" and self.orden_sin_hacer():      # (C) sin la orden, no hay salida que mirar
                        self._sin_su_orden(f"si sale «{self.subst(st.get('ct', ''))[:60]}»")
                    if cond in ("veu", "noveu", "surt") and not self.cond_ok(st):
                        prev_failed, i = False, i + 1
                        continue
                    self.step(st)
                    held = self.rect_step_ok(i, tried)      # (el paso de una rectificación abierta: lo guarda ella)
                    fixes = [] if held else [t for t in tried if not t.startswith(("(", "reintenta", "clic_marca"))]
                    if fixes and "(memoria)" not in tried:
                        core.mem_save(self.key(i), fixes)
                        self.say("Guardo esta solución para la próxima vez.")
                    prev_failed, tried = False, []
                    if st["fn"] not in NOT_ACTIONS and not held:
                        self._fails_row = 0
                except Stopped:
                    raise
                except Exception as e:  # noqa: BLE001
                    if isinstance(e, OSError) and not isinstance(e, vmlib.VMError):
                        # un archivo que no se puede escribir (¿disco lleno?): repetir no lo arregla, ni la máquina tiene la culpa
                        e = NoRetry(f"No puedo guardar un archivo de la práctica en «{self.outdir}» (¿disco lleno o sin "
                                    f"permiso?): {e}")
                    elif isinstance(e, LookupError):
                        e = AppError(f"Algo ha fallado dentro de la aplicación ({type(e).__name__}: {e}). {CRASH}")
                    if isinstance(e, host.Unavailable) or (self.on_pc() and not isinstance(e, (vmlib.VMError, AppError))):
                        self.pc_lost()       # ya no se puede ver o manejar la pantalla de este ordenador
                    elif not isinstance(e, (vmlib.VMError, AppError)):
                        self.reconnect()     # fallo de conexión con VirtualBox: se vuelve a conectar al reintentar
                    try:
                        todo = self.rescue_order(i, e, tried)
                    except core.Stuck as stuck:      # (sin alumno) la espera acotada de la escalera no ha servido
                        todo, e = "fail", stuck      # (solo con `hazlo_tu` False): el paso falla con esa frase llana
                    if todo == "retry":
                        continue
                    if todo == "rewind":      # rectificar: se repite el paso de la acción con su escalera entera
                        (i, tried) = self.rect_rewind()
                        prev_failed = self.steps[i].get("c") == "falla"      # (un plan B repetido tiene que correr)
                        continue
                    self.set_kind(st)
                    if todo == "deps":      # la rectificación no ha salido: el paso de la acción y los que dependían de él
                        nxt = self.rect_deps(i)
                        prev_failed, tried, i = nxt > i or self.steps[nxt].get("c") == "falla", [], nxt
                        continue
                    if todo == "planb":
                        self._rect = None      # (un plan B cierra la rectificación abierta: lo ha previsto el autor)
                        prev_failed, tried, i = True, [], self.block_end(i) + 1      # (los renglones de un fitxer, fuera)
                        continue
                    if todo == "fail" and self._rect and i != self._rect["k"]:      # ha fallado lo que la comprobaba
                        nxt = self.rect_deps(i)      # (el FRENO cuenta UNA vez: el paso de la acción)
                        prev_failed, tried, i = nxt > i or self.steps[nxt].get("c") == "falla", [], nxt
                        continue
                    if todo == "fail":
                        nxt = self.give_up(i, e)
                        if self._rect and nxt > i:      # el paso de la acción no ha salido al repetirlo: ya contado
                            prev_failed, tried, i = True, [], self.rect_deps(i, counted=True)
                            continue
                        self._rect = None      # («Reintentar» en el FRENO: el paso empieza de cero)
                        # («Ya lo he hecho yo» en el FRENO: hecho por el alumno; su plan B no corre; tampoco si lo ha
                        # decidido la persona en su tarjeta: el plan B haría lo que acaba de rechazar)
                        dec, j = i not in self.done_steps and self.decidido(i, e), self.block_end(i) + 1
                        prev_failed = i not in self.done_steps and not dec
                        if dec and nxt > i and j < len(self.steps) and self.steps[j].get("c") == "falla":
                            self.note(f"No hago el plan B del paso {i + 1}: lo has decidido tú en su tarjeta.", i=i)
                        tried, i = [], (j if nxt > i else nxt)
                        continue
                    if todo == "hecho":      # (desatasco) lo que pedía el paso ya está hecho
                        prev_failed, tried = False, []
                    else:
                        self.say(str(e), "error")
                        choice = self.ask("error", str(e) + self.why_extra(i),
                                          escape=getattr(self, "_offer_escape", None) == i)
                        if choice == "escape":      # el alumno ve la pantalla y decide cerrar lo que tapa
                            self._offer_escape = None      # se ofrece una sola vez por paso
                            tried.append('tecla "Escape"')
                            try:
                                self.run_action('tecla "Escape"')
                            except vmlib.VMError:
                                pass
                            continue
                        if choice == "retry":      # «Reintentar»: la escalera entera otra vez, desde el principio
                            tried = []
                            self.de_cero(i)      # (también el desatasco de cada motivo)
                            continue
                        if choice == "stop":
                            raise Stopped()
                        prev_failed, tried = False, []      # lo probado en este paso no es del siguiente
                self.set_kind(st)
                p = getattr(self, "orden_previa", None)
                if p and p["i"] == i and not p.get("saltada") and not p.get("espera"):      # (por otro camino, «Ya lo he hecho yo»)
                    p["hecha"] = True
                self.done_steps.append(i)
                self.__dict__.pop("_err_now", None)      # (el fallo de antes ya no es de nadie: no lo usa otro paso)
                self.__dict__.pop("_hecho_ya", None)
                if cuales is not None:
                    self.fallo_resuelto(i)      # (ha salido en la segunda vuelta: fuera la foto del fallo)
                self.save_progress()
                i += 1

    def set_kind(self, st):
        """De qué tipo fue el último paso hecho: "orden" o "accion" (los de documento no lo cambian)."""
        if st["fn"] in ORDERS:
            self.last_kind = "orden"
        elif st["fn"] not in NOT_ACTIONS:
            self.last_kind = "accion"

    def keep_fail(self, i, png=None):
        """Guarda cómo estaba la pantalla de la máquina cuando un paso se dio por perdido (para poder ver qué pasó), o
        `png` si se da."""
        try:
            if self.on_pc() or self.cur not in self.vms:
                return      # la pantalla de este ordenador no se guarda (y una máquina caída no se vuelve a preparar aquí)
            self.outdir.mkdir(parents=True, exist_ok=True)
            (self.outdir / f"fallo-paso-{i + 1}.png").write_bytes(png or self.vms[self.cur].screenshot())
        except Exception:  # noqa: BLE001
            pass

    def write_record(self):
        """Deja en la carpeta de la práctica un registro de lo que ha pasado, paso a paso, con las contraseñas tachadas.
        Sirve para averiguar por qué algo ha fallado sin tener que copiar los avisos a mano."""
        try:
            rows = [f"Scripts ASIX · registro del {time.strftime('%d-%m-%Y %H:%M')} · estado: {STATUS_ES.get(self.status, self.status)} · "
                    f"si falla: {ONFAIL_ES.get(self.onfail, self.onfail)} · revisor: {'sí' if self.verifier else 'no'}", ""]
            last = None
            for e in self.log:
                if e["i"] != last and 0 <= e["i"] < len(self.steps):
                    last = e["i"]
                    rows.append(f"[{last + 1}] {self.line(self.steps[last])}")
                rows.append(f"      {KIND_ES.get(e['kind'], e['kind'])}: {e['msg']}")
            rows += ["", "PASOS FALLIDOS: " + (", ".join(str(f["i"] + 1) for f in self.failed) or "ninguno")]
            for f in sorted(self.failed, key=lambda f: f["i"]):      # (desatasco) cada uno con su porqué, en llano
                why = f.get("porque") or desatasco.en_llano(f.get("motivo"))
                rows.append(f"  · paso {f['i'] + 1}: {f['msg']}" + (f" (por qué: {why})" if why else "") +
                            (" · lo he vuelto a intentar al final" if f.get("otra_vez") else ""))
            fixed = self.corregidas()
            if fixed:      # (integridad) la orden estaba mal escrita: se tecleó corregida (lo que se tecleó de verdad)
                rows.append("PASOS CON LA ORDEN CORREGIDA: " + ", ".join(str(k + 1) for k in sorted(fixed)))
                rows += [f"  · paso {k + 1}: he tecleado «{fixed[k]}»" for k in sorted(fixed)]
            other = self.por_otro_camino()
            if other:      # (consulta.py) hechos con renglones que escribió la IA; la práctica del alumno no cambia
                rows.append("PASOS HECHOS POR OTRO CAMINO: " + ", ".join(str(k + 1) for k in sorted(other)))
                rows += [f"  · paso {k + 1}: " + " · ".join(other[k]) for k in sorted(other)]
            doubt = self.doubts()
            if doubt:      # (A1) dados por buenos solo porque lo dijo la IA
                rows.append("PASOS SIN COMPROBAR: " + ", ".join(str(d["i"] + 1) for d in doubt))
            bad = self.revisora_no()
            if bad:      # (tarea 4) cuentan como hechos, pero la IA revisora cree que no han salido
                marks = dict(self.verifier.marks) if self.verifier else {}
                rows.append("LA REVISORA CREE QUE NO HA SALIDO: " + ", ".join(str(k + 1) for k in bad))
                rows += [f"  · paso {k + 1}: {(marks.get(str(k)) or ['', ''])[1] or 'no dice por qué'}" for k in bad]
            self.outdir.mkdir(parents=True, exist_ok=True)
            (self.outdir / "registro.txt").write_text(ai.mask("\n".join(rows), self.secrets()), encoding="utf-8")
        except Exception:  # noqa: BLE001  (el registro es un extra)
            pass

    def partial_docx(self):
        """Si se para (o algo raro corta la práctica) con cosas ya hechas, el documento con lo que hay hasta ahí. Al
        retomar se vuelve a hacer entero."""
        if not self.entries:
            return
        try:
            self.result = self.write_docx()
            self.say(f"Documento a medias, hasta el paso {self.i}: {self.result}. Al retomar desde un paso se hace entero.", "warn")
        except Exception as e:  # noqa: BLE001  (el documento a medias es un extra)
            self.say(f"No he podido hacer el documento a medias: {e}", "error")

    def doc_language(self):
        """El idioma de los rótulos del Word ("ca", "es" o "en"), deducido de la prosa del documento: el título de la
        práctica y los títulos y párrafos de sus entradas. No cuentan las órdenes ni lo que sale por pantalla, ni los pies
        de las capturas (el párrafo que va justo antes de una imagen). En la duda, "ca"."""
        prose = [self.doc.get("titol") or ""]
        for n, e in enumerate(self.entries):
            if e[1] == "h":
                prose.append(e[3])
            elif e[1] == "p" and not (n + 1 < len(self.entries) and self.entries[n + 1][1] == "img"):
                prose.append(e[2])
        return core.idioma_de_prosa(prose)

    def write_docx(self):
        """El documento Word con `report.build`: portada y ficha con los datos de la cabecera del guion, y la plantilla
        propia del alumno si la ha elegido en los ajustes (si no se puede usar, el documento propio y un aviso)."""
        meta = {k: self.doc.get(k) or "" for k in ("titol", "practica", "modul", "ra", "professor", "curs")}
        meta.update(alumne=self.vars.get("ALUMNE", ""), data=datetime.date.today().strftime("%d/%m/%Y"))
        meta["idioma"] = self.doc_language()
        template = str(self.settings.get("plantilla") or "").strip() or None
        if template and not report.template_ok(template):
            self.note(f"No puedo usar la plantilla «{Path(template).name}» (no se abre como documento de Word): "
                      "he hecho el documento propio de la app.")
            template = None
        self.outdir.mkdir(parents=True, exist_ok=True)
        cognom = re.sub(r"[^A-Za-z0-9_-]", "", self.vars.get("COGNOM", "")) or "alumne"
        path = self.outdir / f"{self.doc.get('practica') or 'practica'}-{cognom}.docx"
        return report.build(meta, self.with_undone(meta["idioma"]), str(path), template=template)

    def with_undone(self, lang):
        """Las entradas del documento con un aviso en gris, en su sitio, por cada paso que no se ha podido hacer (con su
        porqué en llano): el documento no finge que está hecho. Y otro por cada paso hecho por otro camino (lo escribió la
        IA: su captura no es la de la práctica tal cual). `self.entries` no cambia."""
        out = [tuple(e) for e in self.entries]
        notes = [(f["i"], report.undone_text(lang, f["i"] + 1, f.get("porque") or desatasco.en_llano(f.get("motivo"))
                                             or f.get("msg") or "")) for f in self.failed]
        # (consulta.py) lo hecho por otro camino: la captura es de lo que escribió la IA, no de la práctica tal cual
        notes += [(k, report.other_way_text(lang, k + 1)) for k in self.por_otro_camino()]
        # (integridad) la orden estaba mal escrita y se tecleó corregida: la captura es de la orden corregida
        fixed = self.corregidas()
        notes += [(k, FIXED_TEXT.get(lang if lang in FIXED_TEXT else "ca").format(n=k + 1, cmd=fixed[k][:80]))
                  for k in sorted(fixed)]
        for i, text in sorted(notes, key=lambda x: x[0]):
            k = next((n for n, e in enumerate(out) if e[0] > i), len(out))
            out.insert(k, (i, "note", text))
        return out
