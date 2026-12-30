"""testkit_navegador: un navegador DE MENTIRA que habla el mismo protocolo que el de verdad (mensajes JSON con un byte
nulo detrás, por dos tuberías que «el navegador» ve como sus números 3 y 4), para probar pc_navegador sin lanzar nada.

    import testkit  # noqa: F401
    import testkit_pc
    import testkit_navegador as N
    import pc_navegador as P

    falso = N.NavegadorFalso({"https://ejemplo.org/": N.PaginaFalsa("https://ejemplo.org/", "Inicio", "Hola",
                                                                       [N.el("enlace", "Otra", href="https://ejemplo.org/b")])})
    # en lugar de pc_base.ARRANCADOR (pc_base.arrancar le pasa las tuberías en fds={3: …, 4: …})
    mock.patch.object(pc_base, "ARRANCADOR", falso)

No ejecuta JavaScript: reconoce cada función fija de pc_navegador por su marca («/*asix:leer*/», «/*asix:accion*/»,
«/*asix:hay*/», «/*asix:estado*/») y contesta lo que haría la página de mentira. Apunta todo lo que recibe en `recibido`
(método, parámetros, sesión), lo que el filtro del programa ha dejado o parado en `decisiones` y lo tecleado en
`tecleado`. La red de mentira, `red_falsa(respuestas)`, es la `_Red` de verdad de pc_navegador con el salto y la
búsqueda de nombres cambiados por dobles (así se prueban de verdad sus reglas sin red).
"""
import json
import os
import threading
import time

_TAGS = {"enlace": "a", "boton": "button", "campo": "input", "lista": "select", "casilla": "input", "opcion": "input",
         "archivo": "input"}


def el(clase, nombre, **kw):
    """Un elemento como lo devuelve la lectura de pc_navegador (JS_LEER). `valor` se guarda aparte si es un campo
    secreto: la lectura no lo da, como la página de verdad."""
    tag = kw.pop("tag", _TAGS.get(clase, "button"))
    tipo = kw.pop("tipo", {"boton": "submit", "casilla": "checkbox", "opcion": "radio", "archivo": "file",
                           "campo": "text"}.get(clase, ""))
    d = {"clase": clase, "tag": tag, "tipo": tipo, "nombre": nombre, "id": kw.pop("id", ""), "name": kw.pop("name", ""),
         "ac": kw.pop("ac", ""), "ph": kw.pop("ph", ""), "dis": kw.pop("dis", False), "form": kw.pop("form", -1),
         "editable": False}
    if clase == "enlace":
        d["href"] = kw.pop("href", "")
    if clase == "campo":
        d["valor"] = kw.pop("valor", "")
        d["max"] = kw.pop("max", 0)
    if clase in ("casilla", "opcion"):
        d["marcada"] = kw.pop("marcada", False)
    if clase == "lista":
        d["opciones"] = kw.pop("opciones", [])
        d["n_opciones"] = len(d["opciones"])
        d["elegida"] = d["opciones"][0] if d["opciones"] else ""
    d.update(kw)
    return d


def firma(d):
    return f"{d['tag'].upper()}|{d['tipo']}|{d['nombre']}|{d.get('href', '')}"


class PaginaFalsa:
    """Una página de mentira. `peticiones`: lo que pide al cargarse (imágenes, guiones…), que pasa por el filtro del
    programa. `al_pulsar`: {n: ("ir", url) | ("texto", nuevo) | función(navegador)}. `al_enviar`: {formulario: url}.
    `campos`: {formulario: [campos como los da JS_ACCION «formulario»]}. `ventanas`: direcciones que intenta abrir en
    otra ventana al cargarse. `aviso`: un «¿Seguro?» que saca al cargarse. `aparece`: (segundos, texto) que sale después."""

    def __init__(self, url, titulo="", texto="", els=(), peticiones=(), al_pulsar=None, al_enviar=None, campos=None,
                 ventanas=(), aviso="", aparece=None, marcos=0):
        self.url, self.titulo, self.texto = url, titulo, texto
        self.els = [dict(e) for e in els]
        self.peticiones = list(peticiones)
        self.al_pulsar = dict(al_pulsar or {})
        self.al_enviar = dict(al_enviar or {})
        self.campos = dict(campos or {})
        self.ventanas = list(ventanas)
        self.aviso = aviso
        self.aparece = aparece
        self.marcos = marcos
        self.cargada = 0.0


class ProcesoNav:
    """Como pc_base.Arrancado, para el navegador de mentira."""

    def __init__(self, navegador):
        self.nav, self.pid, self.codigo = navegador, 0, None
        self._fin = threading.Event()

    def vivo(self):
        return not self._fin.is_set()

    def esperar(self, segundos):
        self._fin.wait(max(0.0, float(segundos)))
        return self.codigo

    def parar(self, segundos=2.0):
        self.nav.apagar()
        self.codigo = -15
        self._fin.set()
        return True

    def acabado(self, codigo=0):
        self.codigo = codigo
        self._fin.set()


class NavegadorFalso:
    """En lugar de pc_base.ARRANCADOR: arranca (de mentira) un navegador que contesta por las tuberías que le pasan.
    `mudo=True`: no contesta nunca (para probar los topes de tiempo)."""

    VACIOS = {"Page.enable", "Fetch.enable", "Target.setAutoAttach", "Target.setDiscoverTargets", "Browser.setDownloadBehavior",
              "Runtime.runIfWaitingForDebugger"}

    def __init__(self, paginas=None, mudo=False, version="Chrome/150.0 (de mentira)"):
        self.paginas = paginas if paginas is not None else {}     # (el mismo diccionario: se pueden añadir luego)
        self.mudo, self.version = mudo, version
        self.llamadas = []            # cada arranque: {"args", "env", "fds"}
        self.recibido = []            # (método, parámetros, sesión)
        self.decisiones = []          # (url, "deja" | "para")
        self.tecleado = []
        self.pulsados = []            # (url de la página, nombre del elemento)
        self.enviados = []            # (url de la página, formulario)
        self.cerradas = []            # pestañas que el programa ha cerrado
        self.dialogos = []            # respuestas a los avisos de la página
        self.actual = None
        self.historial = []
        self.mundos = {}              # contexto -> generación de la página
        self.vistas = {}              # contexto -> (token, firmas)
        self.generacion = 0
        self.foco = None
        self.cargando = False
        self.proceso = None
        self._n = 0
        self._esperas = {}
        self._cerrojo = threading.Lock()
        self._r = self._w = -1

    # ---- el arranque
    def __call__(self, args, env, fds):
        self.llamadas.append({"args": [os.path.basename(args[0])] + list(args[1:]), "env": dict(env), "fds": dict(fds)})
        self._r, self._w = os.dup(fds[3]), os.dup(fds[4])     # (quien arranca cierra los suyos al volver)
        self.proceso = ProcesoNav(self)
        threading.Thread(target=self._servir, daemon=True).start()
        return self.proceso

    def apagar(self):
        with self._cerrojo:
            for fd in (self._w,):
                if fd >= 0:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
            self._w = -1

    # ---- el protocolo
    def _servir(self):
        buf = b""
        try:
            while True:
                d = os.read(self._r, 65536)
                if not d:
                    break
                buf += d
                while b"\0" in buf:
                    trozo, buf = buf.split(b"\0", 1)
                    self._atender(json.loads(trozo))
        except OSError:
            pass
        finally:
            try:
                os.close(self._r)
            except OSError:
                pass
            self.apagar()
            if self.proceso is not None:
                self.proceso.acabado(0)

    def enviar(self, m):
        datos = json.dumps(m).encode() + b"\0"
        with self._cerrojo:
            if self._w < 0:
                return
            try:
                os.write(self._w, datos)
            except OSError:
                pass

    def aviso(self, metodo, params, sesion="S1"):
        m = {"method": metodo, "params": params}
        if sesion:
            m["sessionId"] = sesion
        self.enviar(m)

    def _atender(self, m):
        metodo, p, ses, i = m.get("method"), m.get("params") or {}, m.get("sessionId"), m.get("id")
        self.recibido.append((metodo, p, ses))
        if self.mudo:
            return
        if metodo in ("Fetch.continueRequest", "Fetch.failRequest"):
            e = self._esperas.get(p.get("requestId"))
            if e:
                e[1] = "deja" if metodo == "Fetch.continueRequest" else "para"
                e[0].set()
            return
        if metodo == "Page.handleJavaScriptDialog":
            self.dialogos.append(p.get("accept"))
            return
        if metodo == "Page.navigate":
            threading.Thread(target=self._navegar, args=(i, p.get("url")), daemon=True).start()
            return
        try:
            r = self._contestar(metodo, p, ses)
        except _Error as e:
            self.enviar({"id": i, "error": {"code": e.codigo, "message": e.mensaje}})
            return
        self.enviar({"id": i, "result": r})
        if metodo == "Browser.close":
            self.apagar()

    def _pedir(self, url, sesion="S1"):
        """Lo que hace el navegador antes de pedir algo: preguntar al programa (Fetch.requestPaused) y esperar."""
        with self._cerrojo:
            self._n += 1
            rid = f"r{self._n}"
        caja = [threading.Event(), None]
        self._esperas[rid] = caja
        self.aviso("Fetch.requestPaused", {"requestId": rid, "request": {"url": url, "method": "GET"}}, sesion)
        caja[0].wait(3)
        self.decisiones.append((url, caja[1] or "sin respuesta"))
        return caja[1] == "deja"

    def _navegar(self, i, url):
        if not self._pedir(url):
            self.enviar({"id": i, "result": {"frameId": "F1", "errorText": "net::ERR_BLOCKED_BY_CLIENT"}})
            return
        pagina = self.paginas.get(url)
        if pagina is None:
            self.enviar({"id": i, "result": {"frameId": "F1", "errorText": "net::ERR_NAME_NOT_RESOLVED"}})
            return
        self._poner(pagina)
        for sub in pagina.peticiones:
            self._pedir(sub)
        for v in pagina.ventanas:
            self.aviso("Target.targetCreated", {"targetInfo": {"targetId": "T9", "type": "page", "url": v,
                                                               "openerId": "T1"}}, None)
        if pagina.aviso:
            self.aviso("Page.javascriptDialogOpening", {"message": pagina.aviso, "type": "confirm"})
        self.enviar({"id": i, "result": {"frameId": "F1", "loaderId": f"L{self.generacion}"}})

    def _poner(self, pagina, historia=True):
        self.cargando = False
        self.actual = pagina
        pagina.cargada = time.monotonic()
        self.generacion += 1
        self.foco = None
        if historia:
            self.historial.append(pagina)

    def _contestar(self, metodo, p, ses):
        if metodo in self.VACIOS:
            return {}
        if metodo == "Browser.getVersion":
            return {"product": self.version, "protocolVersion": "1.3"}
        if metodo == "Target.getTargets":
            return {"targetInfos": [{"targetId": "T1", "type": "page", "url": "about:blank"}]}
        if metodo == "Target.attachToTarget":
            return {"sessionId": "S1"}
        if metodo == "Target.closeTarget":
            self.cerradas.append(p.get("targetId"))
            return {"success": True}
        if metodo == "Browser.close":
            return {}
        if ses != "S1":
            raise _Error(-32601, f"'{metodo}' wasn't found")
        if metodo == "Page.getFrameTree":
            return {"frameTree": {"frame": {"id": "F1", "url": self.actual.url if self.actual else "about:blank"}}}
        if metodo == "Page.createIsolatedWorld":
            with self._cerrojo:
                self._n += 1
                c = 100 + self._n
            self.mundos[c] = self.generacion
            return {"executionContextId": c}
        if metodo == "Page.getNavigationHistory":
            return {"currentIndex": len(self.historial) - 1,
                    "entries": [{"id": k, "url": x.url, "title": x.titulo} for k, x in enumerate(self.historial)]}
        if metodo == "Page.navigateToHistoryEntry":
            k = p.get("entryId")
            self._poner(self.historial[k], historia=False)
            del self.historial[k + 1:]
            return {}
        if metodo == "Runtime.evaluate":
            if "asix:estado" not in p.get("expression", ""):
                raise _Error(-32000, "expresión desconocida para el navegador de mentira")
            a = self.actual
            return {"result": {"type": "object", "value": {"url": a.url if a else "about:blank",
                                                           "listo": "loading" if self.cargando else "complete",
                                                           "titulo": a.titulo if a else ""}}}
        if metodo == "Input.insertText":
            if self.foco is None:
                return {}
            d = self.actual.els[self.foco]
            d["_valor"] = d.get("_valor", d.get("valor", "")) + p.get("text", "")
            if d.get("tipo") != "password":
                d["valor"] = d["_valor"]
            self.tecleado.append((d["nombre"], p.get("text", "")))
            return {}
        if metodo == "Runtime.callFunctionOn":
            c = p.get("executionContextId")
            if c not in self.mundos or self.mundos[c] != self.generacion:
                raise _Error(-32000, "Cannot find context with specified id")
            codigo = p.get("functionDeclaration", "")
            args = ((p.get("arguments") or [{}])[0] or {}).get("value") or {}
            return {"result": {"type": "object", "value": self._js(c, codigo, args)}}
        raise _Error(-32601, f"'{metodo}' wasn't found")

    def _js(self, c, codigo, o):
        a = self.actual
        if codigo.startswith("/*asix:leer*/"):
            els = []
            for d in a.els[:o.get("tope", 300)]:
                x = {k: v for k, v in d.items() if not k.startswith("_")}
                if x.get("tipo") == "password":
                    x.pop("valor", None)
                x["firma"] = firma(d)
                els.append(x)
            self.vistas[c] = (o.get("token"), [x["firma"] for x in els])
            texto = a.texto
            if a.aparece and time.monotonic() - a.cargada >= a.aparece[0]:
                texto += "\n" + a.aparece[1]
            return {"url": a.url, "titulo": a.titulo, "texto": texto[:o.get("texto", 200000)], "total": len(texto),
                    "els": els, "forms": [], "marcos": a.marcos, "cortado": len(els) >= o.get("tope", 300)}
        if codigo.startswith("/*asix:hay*/"):
            texto = a.texto
            if a.aparece and time.monotonic() - a.cargada >= a.aparece[0]:
                texto += "\n" + a.aparece[1]
            return {"hay": o.get("texto", "").lower() in texto.lower(), "listo": "complete"}
        if not codigo.startswith("/*asix:accion*/"):
            return {"ok": False, "motivo": "código desconocido"}
        token, firmas = self.vistas.get(c, (None, []))
        if token != o.get("token"):
            return {"ok": False, "motivo": "vista"}
        n = o.get("n")
        if not isinstance(n, int) or n >= len(a.els) or n >= len(firmas) or firma(a.els[n]) != firmas[n]:
            return {"ok": False, "motivo": "cambiado"}
        d, que = a.els[n], o.get("que")
        if que == "foco":
            self.foco = n
            if o.get("vaciar"):
                d["valor"] = d["_valor"] = ""
            return {"ok": True}
        if que == "valor":
            return {"ok": False, "motivo": "secreto"} if d.get("tipo") == "password" else {"ok": True, "valor": d.get("valor", "")}
        if que == "marcada":
            return {"ok": True, "marcada": bool(d.get("marcada"))}
        if que == "pulsar":
            self.pulsados.append((a.url, d["nombre"]))
            if d["clase"] in ("casilla", "opcion"):
                d["marcada"] = not d.get("marcada")
            accion = a.al_pulsar.get(n)
            if accion:
                self._luego(accion)
            return {"ok": True}
        if que == "elegir":
            ops = d.get("opciones") or []
            q = str(o.get("opcion", "")).lower()
            x = next((op for op in ops if op.lower() == q), None) or next((op for op in ops if q in op.lower()), None)
            if x is None:
                return {"ok": False, "motivo": "opcion", "opciones": ops[:15]}
            d["elegida"] = x
            return {"ok": True, "elegida": x}
        if que == "formulario":
            if d.get("form", -1) < 0:
                return {"ok": False, "motivo": "sin_form"}
            return {"ok": True, "campos": a.campos.get(d["form"], []), "accion": a.url, "metodo": "post"}
        if que == "enviar":
            if d.get("form", -1) < 0:
                return {"ok": False, "motivo": "sin_form"}
            self.enviados.append((a.url, d["form"]))
            if d["form"] in a.al_enviar:
                self._luego(("ir", a.al_enviar[d["form"]]))
            return {"ok": True}
        return {"ok": False, "motivo": "que"}

    def _luego(self, accion):
        """Lo que pasa tras pulsar: si navega, en otro hilo (como el navegador de verdad, que contesta antes de cargar),
        y mientras tanto la página dice que está cargando."""
        if not callable(accion) and accion[0] == "ir":
            self.cargando = True
            threading.Thread(target=self._hacer_ir, args=(accion,), daemon=True).start()
        else:
            self._hacer(accion)

    def _hacer_ir(self, accion):
        time.sleep(0.05)
        self._hacer(accion)
        self.cargando = False

    def _hacer(self, accion):
        if callable(accion):
            accion(self)
        elif accion[0] == "ir":
            destino = self.paginas.get(accion[1])
            if destino is not None and self._pedir(accion[1]):
                self._poner(destino)
        elif accion[0] == "texto":
            self.actual.texto = accion[1]

    # ---- para las pruebas
    def metodos(self):
        return [x[0] for x in self.recibido]

    def codigos(self):
        """Todo el código que el programa ha mandado ejecutar en la página (funciones y expresiones)."""
        out = set()
        for metodo, p, _ in self.recibido:
            if metodo == "Runtime.callFunctionOn":
                out.add(p.get("functionDeclaration"))
            elif metodo == "Runtime.evaluate":
                out.add(p.get("expression"))
        return out


class _Error(Exception):
    def __init__(self, codigo, mensaje):
        super().__init__(mensaje)
        self.codigo, self.mensaje = codigo, mensaje


class SaltoFalso:
    """El salto de red de mentira para pc_navegador._Red: {url: {"codigo", "tipo", "cuerpo", "nombre", "ubicacion",
    "largo"}}. Lo no apuntado no se encuentra. Apunta cada dirección pedida en `pedidas`."""

    def __init__(self, respuestas=None):
        self.respuestas = dict(respuestas or {})
        self.pedidas = []

    def __call__(self, url, segundos):
        self.pedidas.append(url)
        r = self.respuestas.get(url)
        if r is None:
            return {"codigo": 0, "motivo": "no se encuentra el sitio"}
        cuerpo = r.get("cuerpo", b"")
        if isinstance(cuerpo, str):
            cuerpo = cuerpo.encode("utf-8")
        trozos = [cuerpo[i:i + 65536] for i in range(0, len(cuerpo), 65536)]
        return {"codigo": r.get("codigo", 200), "tipo": r.get("tipo", "text/html; charset=utf-8"),
                "ubicacion": r.get("ubicacion", ""), "largo": str(r.get("largo", len(cuerpo))), "nombre": r.get("nombre", ""),
                "leer": lambda n: trozos.pop(0) if trozos else b"", "cerrar": lambda: None}


def red_falsa(respuestas=None, ips=None):
    """La _Red de verdad de pc_navegador con el salto y los nombres de mentira: (red, salto). `ips`: {nombre: {ip…}}
    (lo no apuntado sale como una IP pública cualquiera; no se usa)."""
    import pc_navegador
    salto = SaltoFalso(respuestas)
    tabla = dict(ips or {})
    return pc_navegador._Red(salto=salto, ips=lambda host: tabla.get(host, {"93.184.216.34"})), salto
