"""Los pasos de Packet Tracer: manejar una ventana de este ordenador (no una máquina virtual)."""
import io
import ipaddress
import re

import cv2
import numpy as np
from PIL import Image

import core
import gui
import host
import ocr
import vm as vmlib

MAIN = "Cisco Packet Tracer"      # la ventana principal: ahí están los iconos de los aparatos
# Las pestañas de la ventana de un aparato, en el orden en que salen, y cómo las suele leer el lector («CLI» sale CLT, CL!…)
TABS = {"Physical": "Physical", "Config": "Config", "Desktop": "Desktop", "CLI": "CLI|CLT|CL!|CL",
        "Programming": "Programming", "Attributes": "Attributes"}
# Lo que se ve cuando esa pestaña está abierta (de las demás no hay nada seguro que mirar)
PROOF = {"CLI": "IOS Command Line Interface|Command Line Interface",
         "Desktop": "Command Prompt|Prompt|IP Configuration|Configuration|Web Browser|Terminal|Command Line 1.0"}
CMD_OPEN = "Cisco Packet Tracer PC Command Line 1.0|Packet Tracer PC Command Line"
STARTED = "Press RETURN to get started!"
LAUNCH_WAIT = 90      # segundos que se espera a que salga la ventana de un Packet Tracer recién abierto
# (sin alumno) con `hazlo_tu` False (el Asistente), cuánto se espera, sin tarjeta, a que la ventana de Packet Tracer quede
# lista (una que tarda en abrirse o en dibujarse) antes de dar el paso por fallado: lo mismo que a uno recién abierto
SOLO_PC_SECS = LAUNCH_WAIT


def size_of(png):
    return Image.open(io.BytesIO(png)).size


def console_box(png):
    """El rectángulo de la zona de texto de la consola que hay abierta en una ventana de aparato (la pestaña CLI: un
    recuadro negro de 1 px; el Command Prompt de un PC: un fondo negro), o None si no se ve ninguna. Se busca por los
    píxeles porque el recuadro de la consola es lo único largo y oscuro bajo las pestañas (la barra de título también,
    pero va de lado a lado de la ventana y el recuadro no)."""
    g = np.array(Image.open(io.BytesIO(png)).convert("L"))
    h, w = g.shape
    dark = (g < 110).astype(np.uint8)
    lines = cv2.morphologyEx(dark, cv2.MORPH_OPEN, np.ones((1, max(20, int(0.5 * w))), np.uint8))
    ys = np.nonzero(lines.any(axis=1))[0]
    if not len(ys):
        return None
    # El lado de arriba es la primera raya que empieza y acaba donde la de abajo: así no hace falta suponer a qué altura
    # cae (en Packet Tracer 9 el recuadro queda pegado a las pestañas, más arriba que en el 8) y una barra de título
    # oscura, que va de lado a lado de la ventana, no se toma por él.
    low = np.nonzero(lines[ys[-1]])[0]
    for y in ys:
        xs = np.nonzero(lines[y])[0]
        if abs(int(xs[0]) - int(low[0])) <= 3 and abs(int(xs[-1]) - int(low[-1])) <= 3:
            break
    if ys[-1] - y < 0.25 * h:
        return None
    return (int(xs[0]) + 2, int(y) + 2, int(xs[-1]) - 1, int(ys[-1]) - 1)


def icon_point(png, hit):
    """El centro del icono que hay encima de un rótulo: la mayor mancha gruesa de la franja de encima. Se quitan con una
    apertura los trazos finos (el texto del modelo que a veces hay sobre el nombre, y los cables que salen del icono,
    que si no lo estirarían). El tamaño de los iconos cambia con el zoom de Packet Tracer y el del texto no, así que no
    se puede contar «tantos píxeles más arriba». Si no se ve ninguno, el punto que da `gui.near`."""
    g = np.array(Image.open(io.BytesIO(png)).convert("L")).astype(np.int16)
    cx, top = int(hit["x"]), int(hit["top"])
    x0, x1, y0 = max(0, cx - 60), min(g.shape[1], cx + 60), max(0, top - 120)
    region = g[y0:top, x0:x1]
    if region.shape[0] < 8:
        return gui.near(hit, "sobre")
    ink = (np.abs(region - np.median(region)) > 25).astype(np.uint8)
    n, _lab, stats, cent = cv2.connectedComponentsWithStats(cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)))
    if n < 2:
        return gui.near(hit, "sobre")
    k = max(range(1, n), key=lambda k: stats[k, 4])
    return float(x0 + cent[k][0]), float(y0 + cent[k][1])


def label(items, text, zone=None):
    """El rótulo de un icono. Los de dos palabras («Command Prompt», «IP Configuration») van muchas veces en dos
    renglones: entonces se devuelve el primero (si solo se lee el segundo, se sube un renglón)."""
    hit = ocr.find(items, text, zone=zone)
    words = text.split()
    if hit or len(words) < 2:
        return hit
    last = ocr.find(items, words[-1], zone=zone)
    for first in ocr.find_all(items, words[0], zone=zone):
        wide = 1.5 * (first["right"] - first["left"])
        if last and 0 < last["y"] - first["y"] < 2.5 * first["h"] and abs(last["x"] - first["x"]) < wide:
            return first
    if last:
        up = 1.3 * last["h"]
        return {**last, "y": last["y"] - up, "top": last["top"] - up, "bottom": last["bottom"] - up}
    return None


def tab_point(items, tab, zone):
    """Donde hacer clic para una pestaña que el lector no ha leído: entre las dos vecinas que sí (las pestañas van
    siempre en el mismo orden). None si no hay una a cada lado."""
    names = list(TABS)
    found = {n: ocr.find(items, TABS[n], zone=zone) for n in names if n != tab}
    left = [found[n] for n in names[:names.index(tab)] if found[n]]
    right = [found[n] for n in names[names.index(tab) + 1:] if found[n]]
    if not left or not right:
        return None
    return (left[-1]["right"] + right[0]["left"]) / 2, left[-1]["y"]


def cisco_back(text, expected):
    """¿Es `text`, el último renglón leído de una consola Cisco, el indicador que se espera (`expected`, el de
    `term.cisco_next`)? La letra de la consola es fina y el lector falla sobre todo en lo último: «Router#» sale
    «Routert», «Router4» o «Router», y «Router(config)#», «Router(confia)4». Se acepta el signo mal leído o
    ausente, pero «>» y «#» son modos distintos y no se confunden. No distingue «(config)» de «(config-if)»: eso lo dicen los errores."""
    t, e = text.strip(), expected.strip()
    sign = e[-1:] if e[-1:] in ("#", ">") else ""
    if sign and t[-1:] in ("#", ">") and t[-1] != sign:
        return False
    stem = e[:-1] if sign else e
    for cand in (t, t[:-1]):      # el signo bien leído o ausente, o con una letra de más detrás
        cand = cand.rstrip("#>")
        if cand and (ocr.same(cand, stem) or ("(" in stem and "(" in cand and ocr.similar(cand, stem) >= 0.8)):
            return True
    return False


def names_near(items, zone):
    """Los textos cortos de una zona, para decir qué aparatos se ven cuando no está el que se busca."""
    seen = []
    for it in items:
        t = it["text"].strip()
        if 1 < len(t) <= 12 and re.match(r"[A-Za-z][\w-]*$", t) and t not in seen \
                and zone[0] <= it["x"] <= zone[2] and zone[1] <= it["y"] <= zone[3]:
            seen.append(t)
    return seen[:8]


class PcSteps:
    """La parte del ejecutor que maneja ventanas de Packet Tracer de este ordenador. Se mezcla en `engine.Run`."""

    def pc_permit(self):
        """Se pide permiso al alumno una vez (se recuerda en la memoria)."""
        if not getattr(self, "_pc_ok", False):
            self.ask("manual", "Esta práctica va a manejar con el ratón y el teclado la ventana de Packet Tracer de ESTE "
                               "ordenador (solo esa ventana). Mientras trabaja, no toques el ratón ni el teclado. "
                               "Si Packet Tracer no está abierto, lo abre ella. "
                               "Activa «No molestar» si no quieres que un aviso de mensaje salga en una captura. "
                               "Pulsa «Hecho, continuar» para permitirlo.")
            self._pc_ok = True

    def pc_launch(self):
        """Si no hay NINGUNA ventana de Packet Tracer, lo abre (una sola vez por práctica) y espera a que salga la suya.
        Se llama después del permiso del alumno. Lo único que se lanza es el ejecutable de Packet Tracer (`host.launch_pt`:
        sin órdenes de shell ni argumentos). Recién abierto puede pedir iniciar sesión y no tiene ninguna red cargada: eso es
        del alumno, y se le dice en una tarjeta. Con una ventana ya abierta, o si no se puede mirar, no hace nada."""
        if getattr(self, "_pt_launched", False) or not host.can_launch() or host.windows():
            return
        try:
            host.launch_pt()
        except vmlib.VMError as e:
            raise core.con_motivo(core.NoRetry(f"{e} Ábrelo tú con tu práctica y vuelve a empezar este apartado."), "no_encuentro") from e
        self._pt_launched = True
        self.say("Packet Tracer no estaba abierto: lo abro.")
        for n in range(LAUNCH_WAIT):
            if host.windows():
                break
            self.sleep(1.0)
        else:
            raise core.con_motivo(core.NoRetry(f"He abierto Packet Tracer y en {LAUNCH_WAIT} segundos no ha salido ninguna ventana. Ábrelo "
                               "tú con tu práctica y vuelve a empezar este apartado."), "no_encuentro")
        self.ask("manual", "He abierto Packet Tracer. Si te pide iniciar sesión, entra con tu cuenta; abre en él la red de "
                           "la práctica y pulsa «Hecho, continuar».")

    def open_pc(self, title):
        """Una ventana de Packet Tracer de este ordenador (si Packet Tracer no está abierto, lo abre: ver `pc_launch`)."""
        self.pc_permit()
        self.pc_launch()
        for attempt in range(4):
            try:
                w = host.Window(title)
                break
            except host.Unavailable as e:      # no es cosa de esta ventana: aquí no se puede ver o manejar la pantalla
                host.stop()
                raise core.con_motivo(core.NoRetry(f"{e} Haz tú este apartado en Packet Tracer."), "no_encuentro") from e
            except vmlib.VMError as e:
                if attempt == 3:
                    raise core.con_motivo(core.NoRetry(f"{e} Haz tú este apartado en Packet Tracer."), "no_encuentro") from e
                try:      # con dos iguales (dos prácticas abiertas) la ventana SÍ está: lo que hay que decir es que sobra una
                    many = len(host.matches(title, host.windows(title)))
                except host.Unavailable:
                    many = 0
                what = (f"Hay {many} ventanas de Packet Tracer llamadas «{title}»: cierra las que sobren y deja a la vista "
                        "la de tu práctica. Sigo sola en cuanto quede una" if many > 1
                        else "Packet Tracer no está abierto o no lo veo. Ábrelo con tu práctica, déjalo a la vista. Sigo "
                             "sola en cuanto lo vea" if title == MAIN
                        else f"{e} Ábrela (en Packet Tracer, haz clic en ese aparato), déjala a la vista. Sigo sola en "
                             "cuanto la vea")
                if self.automatico():      # (sin tarjeta: «auto», «ia» o el Asistente) espera acotada y, si no, el paso falla
                    if not self.wait_solo(f"pc {title}", lambda: self.pc_window_ready(title), SOLO_PC_SECS):
                        raise core.con_motivo(core.Stuck(f"No encuentro lista la ventana «{title}» de Packet Tracer en este ordenador: "
                                         f"he esperado {SOLO_PC_SECS} s y sigue igual"
                                         + (f" (hay {many} con ese nombre)." if many > 1 else ".")), "no_encuentro")
                    continue
                self.wait_student(f"{what}.", check=lambda: self.pc_window_ready(title))
        self.say(f"Manejo la ventana «{title}» de este ordenador.")
        return w

    @staticmethod
    def pc_window_ready(title):
        """True cuando ya hay UNA ventana con ese nombre (o cuando no se puede mirar: que lo diga `open_pc`, no esperar)."""
        try:
            return host.pick(title, host.windows(title)) is not None
        except host.Unavailable:
            return True

    def pc_lost(self):
        """Se ha cortado el permiso para ver y manejar la pantalla de este ordenador (el alumno ha dejado de
        compartirla, o se ha bloqueado): se suelta todo y, si se sigue, se le vuelve a pedir permiso."""
        for k in [k for k in self.vms if k.startswith("pc:")]:
            self.vms.pop(k)
        host.stop()
        self._pc_ok = False

    # ---------------------------------------------------------------- mirar la ventana

    def pc_read(self, png, zone, union=False):
        """(textos, rectángulo) de una parte de la ventana: `zone` es una fracción (x0, y0, x1, y1) en 0..1 o, con solo
        dos números, los píxeles que se quitan por arriba y por abajo (y 60 por la derecha, donde van las
        herramientas). La letra de Packet Tracer es fina: `union` suma una segunda lectura a la primera."""
        w, h = size_of(png)
        box = ((0, zone[0], w - 60, max(zone[0] + 1, h - zone[1])) if len(zone) == 2
               else (int(zone[0] * w), int(zone[1] * h), int(zone[2] * w), int(zone[3] * h)))
        return (ocr.read_union(png, zone=box) if union else ocr.read(png, zone=box)), box

    def pc_look(self, zone, union=False):
        """(captura, textos, rectángulo) de la ventana de ahora, mirando de nuevo."""
        png = self.look(fresh=True)["png"]
        return (png, *self.pc_read(png, zone, union))

    # ---------------------------------------------------------------- abrir la ventana de un aparato

    def pc_wait_window(self, dev, tries=20):
        """Espera (hasta unos 8 s) a que exista la ventana de ese aparato: se mira la lista de ventanas, no la pantalla."""
        for n in range(tries):
            if host.matches(dev, host.windows(dev)):
                return True
            if n < tries - 1:
                self.sleep(0.4)
        return False

    def pc_open_device(self, dev):
        """Abre la ventana de un aparato con un clic en su icono, en la ventana principal. El rótulo (el nombre) está
        DEBAJO del icono. Un clic que no ha abierto nada no se repite sin esperar y sin volver a buscar el rótulo."""
        self.cur = "pc:" + MAIN
        m = self.machine()
        names = dev if "-" not in dev else f"{dev}|{dev.replace('-', '.')}|{dev.replace('-', ' ')}"      # «PC-F» sale «PC.F»
        done, seen = [], []
        for attempt in range(3):
            if attempt and host.matches(dev, host.windows(dev)):      # tardó en salir y ya está
                return
            for union in (False, True):      # el área de trabajo (sin los menús ni el panel de abajo) y, si no, toda la ventana
                for rest in ((80, 200), (80, 0)):
                    png, items, zone = self.pc_look(rest, union)
                    seen = names_near(items, zone)
                    hits = [h for h in ocr.find_all(items, names, zone=zone)
                            if all(abs(h["x"] - x) > 30 or abs(h["y"] - y) > 30 for x, y in done)]
                    if hits:
                        break
                if hits:
                    break
            if not hits:
                break
            x, y = icon_point(png, hits[0])
            if not done:
                m.key("Escape")      # por si había otra herramienta elegida (borrar…): Esc vuelve a «Seleccionar»
            m.click(x, y)
            done.append((hits[0]["x"], hits[0]["y"]))
            if self.pc_wait_window(dev):
                return
        if done:
            raise core.con_motivo(vmlib.VMError(f"He hecho clic en el icono de «{dev}» y no se ha abierto su ventana."), "no_encuentro")
        if seen:
            raise core.con_motivo(core.NoRetry(f"No veo el aparato «{dev}» en la ventana principal de Packet Tracer. Los nombres que veo "
                               f"son: {', '.join(seen)}. Revisa el nombre en el guion (o que esté a la vista en el área de "
                               "trabajo)."), "no_encuentro")
        raise core.con_motivo(core.NoRetry(f"No veo el aparato «{dev}» en la ventana principal de Packet Tracer: el área de trabajo "
                           "está vacía o no se lee. Déjala a la vista, sin ventanas de aparato encima del icono."), "no_encuentro")

    def pc_window(self, dev):
        """Deja delante y lista la ventana de ese aparato (si no está abierta, la abre desde la principal)."""
        self.pc_permit()
        found = len(host.matches(dev, host.windows(dev)))
        if found > 1:
            raise core.con_motivo(core.NoRetry(f"Hay {found} ventanas de Packet Tracer llamadas «{dev}»: cierra las que sobren y vuelve a "
                               "empezar."), "tapado")
        if not found:
            self.pc_open_device(dev)
        self.cur = "pc:" + dev
        return self.machine()

    # ---------------------------------------------------------------- pestaña y utilidad

    def pc_shown(self, tab):
        """¿Está abierta esa pestaña? Solo se puede asegurar con la CLI (su título y su recuadro) y con Desktop."""
        if tab not in PROOF:
            return True
        png, items, zone = self.pc_look((0, 0, 1, 0.45))
        if ocr.find(items, PROOF[tab], zone=zone) or (tab == "CLI" and console_box(png)):
            return True
        return tab == "Desktop" and self.pc_cmd_open(items)

    def pc_tab(self, tab, dev):
        m = self.machine()
        for attempt in range(2):
            png, items, zone = self.pc_look((0, 0, 1, 0.16), union=attempt > 0)
            hit = ocr.find(items, TABS[tab], zone=zone)
            point = (hit["x"], hit["y"]) if hit else tab_point(items, tab, zone)
            if point:
                m.click(*point)
                self.after_input(limit=3.0)
                if self.pc_shown(tab):
                    return
        raise core.con_motivo(vmlib.VMError(f"No consigo abrir la pestaña «{tab}» de «{dev}»: no la veo o no se abre."), "no_encuentro")

    def pc_cmd_open(self, items):
        """¿Hay un Command Prompt abierto dentro de la pestaña Desktop? (se ve su cabecera o un «C:\\>»)"""
        return bool(ocr.find(items, CMD_OPEN)) or any(re.match(r"\s*[Cc]:\\", it["text"]) for it in items)

    def pc_util(self, util, dev):
        """En la pestaña Desktop, abre una utilidad por su rótulo (el icono está encima)."""
        m = self.machine()
        below = (0, 0.10, 1, 1)
        png, items, zone = self.pc_look(below)
        if util == "Command Prompt" and self.pc_cmd_open(items):
            return      # ya estaba abierto
        hit = label(items, util, zone)
        if not hit:
            png, items, zone = self.pc_look(below, union=True)
            hit = label(items, util, zone)
        if not hit:
            raise core.con_motivo(vmlib.VMError(f"No veo la utilidad «{util}» en la pestaña Desktop de «{dev}»."), "no_encuentro")
        m.click(*gui.near(hit, "sobre"))
        after = self.after_input(limit=4.0)
        items, _zone = self.pc_read(after, below)
        if util == "Command Prompt":
            if not self.pc_cmd_open(items):
                raise core.con_motivo(vmlib.VMError(f"No se ha abierto el Command Prompt de «{dev}»."), "no_encuentro")
        elif not gui.effect(png, after)["changed"] and not ocr.find(items, "Terminal Configuration|IP Configuration"):
            raise core.con_motivo(vmlib.VMError(f"No se ha abierto «{util}» en «{dev}»."), "no_encuentro")
        if util == "Terminal":
            ok = ocr.find(items, "OK")      # el aviso «Terminal Configuration» se acepta tal cual: es el de siempre
            if ok:
                m.click(ok["x"], ok["y"])
                self.after_input(limit=3.0)

    def pc_box(self, png=None):
        """La zona de texto de la consola que hay abierta en la ventana de ahora (o None). Se calcula de nuevo cada vez,
        porque Packet Tracer cambia el tamaño de las ventanas; queda también en `self.ts()["box"]`."""
        box = console_box(png or self.look()["png"])
        if box:
            self.ts()["box"] = box
        return box

    def pc_rows(self, png=None, n=8):
        """Los últimos `n` renglones de la consola de ahora: [{"text", "x", "y", "h"}]. La letra de Packet Tracer es fina y
        gris: leída renglón a renglón sale rota, leída la zona entera al doble de tamaño sale bien (salvo el último signo
        del indicador: ver `cisco_back`)."""
        png = png or self.look()["png"]
        box = self.pc_box(png)
        return ocr.rows(ocr.read(png, zone=box, scale=2))[-n:] if box else []

    def pc_focus(self, console):
        """Deja el teclado dentro de la consola: clic en su zona de texto, y la zona queda en `self.ts()["box"]` para que
        las órdenes lean solo ahí. `console` dice qué hay dentro: "cisco" (la CLI) o "windows" (Command Prompt)."""
        m = self.machine()
        png = self.look(fresh=True)["png"]
        box = self.pc_box(png)
        if box is None:
            raise core.con_motivo(vmlib.VMError(f"No veo la zona de texto de la consola de «{self.cur[3:]}»."), "no_encuentro")
        m.click((box[0] + box[2]) // 2, (box[1] + box[3]) // 2)
        m.kind = console
        self.ts().update(photo=None, open=True, prompt="", cisco=None)
        if console == "cisco":
            rows = self.pc_rows(png, 1)
            if rows and ocr.similar(rows[-1]["text"], STARTED) > 0.8:      # un router recién encendido pide un Intro
                m.enter()
                self.after_input(box, limit=3.0)

    # ---------------------------------------------------------------- pasos

    def do_pc(self, a, st):
        self.cur = "pc:" + a[0]
        self.last_point = None
        self.machine()

    def do_pc_obre(self, a, st):
        dev, tab, util = a[0].strip(), a[1].strip(), (a[2] if len(a) > 2 else "").strip()
        tab = next((t for t in TABS if t.casefold() == tab.casefold()), None)
        if tab is None:
            raise core.NoRetry(f"No conozco la pestaña «{a[1]}». Las de Packet Tracer son: {', '.join(TABS)}.")
        if util and tab != "Desktop":
            raise core.NoRetry("La utilidad (Command Prompt, IP Configuration, Terminal) solo se abre en la pestaña Desktop.")
        self.last_point = None
        self.pc_window(dev)
        self.pc_tab(tab, dev)
        if util:
            self.pc_util(util, dev)
        if tab == "CLI" or util in ("Command Prompt", "Terminal"):
            self.pc_focus("windows" if util == "Command Prompt" else "cisco")
        self.say(f"«{dev}»: {tab}{' › ' + util if util else ''} abierto.")

    def pc_out(self, cmd):
        """Lo que ha salido de esa orden: lo de la última orden ejecutada, o si no está, lo que se lee en la consola."""
        out = self.last_out
        if out and out.get("cmd", "").strip() == cmd and out.get("text"):
            return out["text"]
        rows = [r["text"] for r in self.pc_rows(self.look(fresh=True)["png"], 99)]
        # solo lo de después del último «ipconfig» sin datos: más arriba queda escrita la orden que puso la IP, y
        # sus números no prueban nada
        echo = [n for n, t in enumerate(rows) if re.search(r"ipconfig\s*$", t, re.I)]
        return "\n".join(rows[echo[-1] + 1:]) if echo else ""

    def do_pc_ip(self, a, st):
        pc, ip, mask, gate = a[0].strip(), a[1].strip(), a[2].strip(), (a[3] if len(a) > 3 else "").strip()
        try:
            net = ipaddress.IPv4Interface(f"{ip}/{ipaddress.IPv4Network('0.0.0.0/' + mask).prefixlen}").network
            if gate and ipaddress.IPv4Address(gate) not in net:
                self.note(f"La puerta {gate} no está en la misma red que {ip} ({net}): el PC «{pc}» no podrá salir por ella.")
        except ValueError:
            raise core.NoRetry(f"«{ip}» con la máscara «{mask}»" + (f" y la puerta «{gate}»" if gate else "")
                               + " no es una configuración válida: revisa los números del guion.") from None
        self.do_pc_obre([pc, "Desktop", "Command Prompt"], st)
        want = [ip, mask] + ([gate] if gate else [])
        self.do_executa([" ".join(["ipconfig"] + want), "3"], st)
        self.do_executa(["ipconfig", "3"], st)
        for turn in range(2):
            got = ocr.values(self.pc_out("ipconfig"), "ip")
            missing = [v for v in want if v not in got]
            if not missing:
                self.say(f"«{pc}» tiene la IP {ip}, la máscara {mask}" + (f" y la puerta {gate}." if gate else "."))
                return
            if not turn:
                self.sleep(1.5)      # la pantalla va con retraso: se vuelve a leer una vez
                self.last_out = None
        raise core.con_motivo(vmlib.VMError(f"«{pc}» no ha quedado con {', '.join(missing)}: en su Command Prompt leo "
                            f"{', '.join(got) or 'otra cosa'}."), "orden_fallida")
