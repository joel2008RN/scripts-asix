"""pc_vigilante: el freno del Asistente cuando trabaja en EL ORDENADOR del alumno (la acción «ordenador» ampliada).

Tres cosas, sin estado global (una instancia de `VigilantePC` por tarea) y sin tocar nunca el ordenador:

  1. `VigilantePC`: detecta bucles y lleva los topes del perfil PC. Lo que detecta:
       - la misma operación con los mismos datos, otra vez, sin que el programa haya cambiado nada desde la última vez
         (lo que espera un cambio, o lo que falló, se puede repetir una vez: si sale igual, ya no);
       - ir y volver (rehacer un cambio después de otro cambio distinto: mover a c2, mover a c1, mover a c2…);
       - acciones y lotes seguidos que no traen nada nuevo;
       - volver a pedir lo que la persona ha dicho que NO;
     y los topes: 10 consultas al modelo por tarea (8 con la IA integrada), 30 operaciones por tarea y lotes de 6
     (4 con la IA integrada). Cuando corta devuelve un `Corte` (frase llana para la persona y observación corta para el
     modelo, con qué probar distinto); nunca lanza una excepción.
  2. Atajos sin modelo: `atajo(texto)` y `contestar(texto, ctx)` contestan las preguntas de siempre sobre el equipo
     (memoria, disco, IP, internet, procesos…) con `pc_sistema.entender()` + `pc_sistema.hacer()`, sin gastar ni una
     consulta. Todo lo demás: None («no es un atajo»), y lo decide el modelo.
  3. Presupuesto de lo que ve el modelo: `recortar(obs, …)` deja una observación en su tope (1.200 letras; 700 con la
     IA integrada) sin partir las marcas de dato ni las referencias (c3, a12, e14, d2), y dice cómo pedir el resto.

Y `guia(local, catalogo, …)`: el texto de instrucciones/pc.md (o pc-local.md) con sus huecos puestos.

Uso (lo que hace la acción «ordenador» de una tarea; ver «enchufe» en el informe de esta pieza):

    vig = VigilantePC(local=ctx.local, idioma=ctx.idioma)       # al empezar la tarea del perfil PC
    corte = vig.consulta()                                      # antes de CADA consulta al modelo
    ops = operaciones(args_de_la_accion)                        # [("archivos.listar", {...}), …]
    corte = vig.antes(ops)                                      # None = adelante; si no, no se hace nada
    ...  por cada operación hecha:   vig.despues(op, args, resultado)
    ...  si la persona dice «No»:    vig.negada(op, args)
    corte = vig.fin_accion()                                    # al acabar la acción (una operación o el lote)

    Corte.que: "rechazar" (no se hace esta acción; la tarea sigue) · "frenar" (no se hace, y la siguiente respuesta
    solo puede ser preguntar o terminar) · "acabar" (se cierra la tarea con lo hecho).

Solo biblioteca estándar y `pc_base` (textos e idiomas). No lanza programas ni lee archivos del alumno.
"""
import hashlib
import json
import os
import re
import threading
import unicodedata
from dataclasses import dataclass

import pc_base as B

# ================================================================ topes del perfil PC (nube, IA integrada)

TOPES = {
    "consultas": (10, 8),     # consultas al modelo por tarea
    "ops": (30, 30),          # operaciones que hace el programa por tarea (cada una de un lote cuenta 1)
    "lote": (6, 4),           # operaciones en un mismo lote «ops»
    "sin_novedad": (3, 2),    # acciones seguidas sin nada nuevo: luego solo preguntar o terminar
    "lotes_sin_avance": (2, 2),   # lotes seguidos que no consiguen nada
    "rechazos": (3, 3),       # rechazos del vigilante en la tarea: al llegar, se acaba
    "rechazos_datos": (4, 3),  # acciones seguidas que solo traen rechazos (datos mal puestos): luego preguntar o terminar
    "fotos": (4, 0),          # (vista) fotos de una ventana para la IA que ve, por tarea; ninguna con la IA integrada
}

# Lo que solo MIRA (no cambia lo que se lee después). Por el verbo de la operación, o por su dominio.
LECTURAS = frozenset(("listar", "buscar", "info", "leer", "formatos", "abiertas", "esperar", "ver_ajustes", "lo_hecho",
                      "mirar"))
DOMINIOS_LECTURA = frozenset(("sistema",))
ESPERAS = frozenset(("esperar",))           # esperar a que algo cambie: se puede repetir mientras el resultado cambie
VAIVEN = 4                                  # ir y volver: se mira en las 4 últimas operaciones
# Lo que tiene sentido repetir tal cual porque cada vez mueve algo (una tecla, volver una página atrás): ni «repetida»,
# ni «ir y volver», ni «dos veces en el lote»… hasta SEGUIDAS_MAX seguidas iguales.
ACUMULAN = frozenset(("ventanas.tecla", "ventanas.secuencia", "navegador.volver"))
SEGUIDAS_MAX = 8
# Lo que se puede repetir UNA vez tal cual (la misma orden otra vez: a veces sale distinto); si sale igual, ya no.
REPITE_UNA = frozenset(("orden.orden",))
# Sobre qué actúa una operación (para «lo mismo a lo que dijo No»): el primero de estos datos que traiga. El destino
# («a», «en») y la ventana no cuentan: mover OTRO archivo a la misma carpeta no es lo mismo.
CLAVES_OBJETIVO = ("refs", "ref", "elemento", "ruta", "rutas", "url", "id", "nombre", "orden", "clave", "programa")
CLAVES_SIN_ORDEN = ("refs",)

# Las marcas de dato que puede llevar una observación: la fija de pc_base («⟦·⟧») o la de cada consulta («⟦k7f2⟧»).
_MARCA = re.compile(r"⟦[^⟦⟧\n]{0,8}⟧")
_REF = re.compile(r"(?<![\w-])[cavepwd][1-9][0-9]{0,5}(?![\w-])")
_OP_LIMPIA = re.compile(r"^[a-zñ_]{1,20}(?:\.[a-zñ_]{1,24})?$")

QUE = ("rechazar", "frenar", "acabar")

# ================================================================ textos para la persona (es, ca, en)

TEXTOS = {
    "repetida": ("No repito lo mismo: ya está hecho y no ha cambiado nada.",
                 "No repeteixo el mateix: ja està fet i no ha canviat res.",
                 "I won't repeat it: it's already done and nothing has changed."),
    "ida_vuelta": ("Estaba yendo y volviendo sin avanzar: corto ese camino.",
                   "Anava i tornava sense avançar: tallo aquest camí.",
                   "I was going back and forth: I'm stopping that."),
    "ida_vuelta_misma": ("Estaba haciendo y deshaciendo lo mismo: corto ese camino.",
                         "Estava fent i desfent el mateix: tallo aquest camí.",
                         "I was doing and undoing the same thing: I'm stopping that."),
    "negada": ("Me has dicho que no a eso: no te lo vuelvo a pedir.",
               "M'has dit que no a això: no t'ho torno a demanar.",
               "You said no to that: I won't ask again."),
    "duplicada": ("Iba a hacer lo mismo dos veces seguidas: no lo hago.",
                  "Anava a fer el mateix dues vegades seguides: no ho faig.",
                  "I was about to do the same thing twice: I won't."),
    "lote_grande": ("Eran demasiadas cosas de golpe: las haré por partes.",
                    "Eren massa coses de cop: les faré per parts.",
                    "That was too much at once: I'll do it in parts."),
    "lote_vacio": ("No había nada que hacer en esa tanda.", "No hi havia res a fer en aquesta tanda.",
                   "There was nothing to do in that batch."),
    "quedan": ("Me quedan pocas operaciones para esta tarea: haré solo lo justo.",
               "Em queden poques operacions per a aquesta tasca: faré només el just.",
               "I have few operations left for this task: I'll do just what's needed."),
    "sin_novedad": ("Llevo varias vueltas sin avanzar: paro para preguntarte o para acabar.",
                    "Porto unes quantes voltes sense avançar: paro per preguntar-te o per acabar.",
                    "I've gone round a few times without progress: I'll stop to ask you or finish."),
    "lotes": ("Mis últimas tandas no han conseguido nada: paro para preguntarte o para acabar.",
              "Les meves darreres tandes no han aconseguit res: paro per preguntar-te o per acabar.",
              "My last batches achieved nothing: I'll stop to ask you or finish."),
    # (RONDA 2, F.4: encaja con el rechazo de siempre, «Así no se podía: no he tocado nada.»)
    "rechazos_datos": ("Así no se podía varias veces seguidas: paro para preguntarte o para acabar.",
                       "Així no es podia diverses vegades seguides: paro per preguntar-te o per acabar.",
                       "That couldn't be done that way several times in a row: I'll stop to ask you or finish."),
    "insiste": ("Seguía sin avanzar: paro aquí y te cuento lo hecho.",
                "Continuava sense avançar: paro aquí i t'explico el que he fet.",
                "Still no progress: I'm stopping here and telling you what was done."),
    "rechazos": ("Me estaba repitiendo: paro aquí y te cuento lo hecho.",
                 "M'estava repetint: paro aquí i t'explico el que he fet.",
                 "I was repeating myself: I'm stopping here and telling you what was done."),
    "tope_consultas": ("He llegado al tope de pasos de esta tarea: paro aquí y te cuento lo hecho.",
                       "He arribat al límit de passos d'aquesta tasca: paro aquí i t'explico el que he fet.",
                       "I've reached the step limit for this task: I'm stopping and telling you what was done."),
    "tope_ops": ("He llegado al tope de operaciones de esta tarea: paro aquí y te cuento lo hecho.",
                 "He arribat al límit d'operacions d'aquesta tasca: paro aquí i t'explico el que he fet.",
                 "I've reached the operation limit for this task: I'm stopping and telling you what was done."),
    "fotos": ("Ya he mirado bastantes veces en esta tarea: no hago más fotos.",
              "Ja he mirat prou vegades en aquesta tasca: no faig més fotos.",
              "I've already looked enough times in this task: no more photos."),
}

# Lo que lee el modelo (siempre en castellano, como el resto de lo que le dice el programa). Nunca lleva los datos que
# escribió el modelo (podrían traer una ruta, una clave o un texto leído): como mucho, el nombre de la operación.
OBS = {
    "repetida": "Ya has hecho «{op}» con los mismos datos y no ha cambiado nada desde entonces: saldría lo mismo. "
                "Usa lo que ya te dio aquel RESULTADO, prueba otra operación, pregunta a la persona o termina.",
    "ida_vuelta": "Estás yendo y volviendo entre «{op}» y «{otra}» sin avanzar. No sigas por ahí: piensa otro camino, "
                  "pregunta a la persona o termina diciendo lo que pasa.",
    "ida_vuelta_misma": "Estás haciendo y deshaciendo «{op}» (con datos que se anulan) sin avanzar. No sigas por ahí: "
                        "piensa otro camino, pregunta a la persona o termina diciendo lo que pasa.",
    "negada": "La persona ya ha dicho que NO a «{op}» sobre eso. No lo pidas otra vez: haz otra parte de la tarea, "
              "pregunta qué prefiere o termina diciéndolo.",
    "duplicada": "El lote lleva «{op}» dos veces con los mismos datos (n.º {i} y {j}). Quita la repetida.",
    "lote_grande": "En «ops» van como mucho {n} operaciones y has mandado {m}. Manda las {n} primeras, o usa una "
                   "operación que haga varias cosas de una vez (por ejemplo, «refs» con varios números).",
    "lote_vacio": "«ops» está vacío: manda al menos una operación, o usa preguntar o terminar.",
    "quedan": "Solo quedan {quedan} operaciones para esta tarea y has pedido {m}. Pide como mucho {quedan}: lo justo "
              "para acabar.",
    "sin_novedad": "Llevas {n} acciones seguidas sin nada nuevo. Ahora SOLO puedes «preguntar» a la persona (con 2 a 4 "
                   "opciones) o «terminar» diciendo lo hecho y lo que falta.",
    "lotes": "Tus {n} últimos lotes «ops» no han conseguido nada. Ahora SOLO puedes «preguntar» a la persona o "
             "«terminar» diciendo lo hecho y lo que falta.",
    "rechazos_datos": "Llevas {n} acciones seguidas que solo traen rechazos. Ahora SOLO puedes «preguntar» a la persona "
                      "o «terminar» diciendo lo hecho y lo que falta. (Para el número de un archivo, antes "
                      "archivos.buscar o archivos.listar.)",
    "insiste": "Ya te dije que solo podías preguntar o terminar. La tarea se cierra con lo hecho.",
    "rechazos": "Llevas {n} acciones rechazadas por repetir o insistir. La tarea se cierra con lo hecho.",
    "tope_consultas": "Se ha acabado el tope de {n} consultas de esta tarea en el ordenador. Termina ya con lo hecho.",
    "tope_ops": "Se ha acabado el tope de {n} operaciones de esta tarea en el ordenador. Termina ya con lo hecho.",
    "fotos": "Ya has mirado {n} veces en esta tarea: lee la ventana o pregunta a la persona.",
}
PREFIJO_OBS = {"rechazar": "vigilante (rechazado) · ", "frenar": "vigilante (para) · ", "acabar": "vigilante (fin) · "}


@dataclass(frozen=True)
class Corte:
    """Lo que devuelve el vigilante cuando no deja seguir. `motivo`: una clave de TEXTOS; `que`: «rechazar», «frenar» o
    «acabar»; `texto`: para la persona, en su idioma; `obs`: para el modelo, corta (≤ 300 letras), qué probar distinto."""
    motivo: str
    que: str
    texto: str
    obs: str

    def como_resultado(self):
        """El mismo corte con la forma de siempre de las piezas (pc_base.resultado): estado «no_puedo», nada hecho."""
        return B.resultado("no_puedo", self.texto, self.obs)


def _op_vista(op):
    """El nombre de la operación para la observación, solo si es un nombre limpio («archivos.mover»); si no, genérico."""
    s = str(op or "").strip().lower()
    return s if _OP_LIMPIA.match(s) else "esa operación"


def _corte(motivo, que, idioma, **datos):
    texto = B.t(motivo, idioma, tabla=TEXTOS)
    obs = PREFIJO_OBS[que] + OBS[motivo].format(**datos)
    return Corte(motivo, que, texto, B._plano(obs, 300))


# ================================================================ firmas: qué operación y con qué datos

def _canon(v, clave=""):
    """Los datos en una forma comparable: sin vacíos, textos sin mayúsculas ni espacios de más, números como números,
    «refs» sin orden ni repetidos, textos largos por su huella."""
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, (int, float)):
        return int(v) if isinstance(v, float) and v == v and v not in (float("inf"), float("-inf")) and v == int(v) else v
    if isinstance(v, str):
        s = re.sub(r"\s+", " ", unicodedata.normalize("NFC", v)).strip().casefold()
        if re.fullmatch(r"[+-]?[0-9]{1,15}", s):
            return int(s)
        if len(s) > 200:
            return "#" + hashlib.sha256(s.encode("utf-8", "replace")).hexdigest()[:16]
        return s
    if isinstance(v, (list, tuple, set, frozenset)):
        xs = [_canon(x) for x in v]
        xs = [x for x in xs if x not in (None, "", [], {})]
        if clave in CLAVES_SIN_ORDEN or isinstance(v, (set, frozenset)):
            xs = sorted({json.dumps(x, ensure_ascii=False, sort_keys=True, default=str): x for x in xs}.items())
            xs = [x for _, x in xs]
        return xs
    if isinstance(v, dict):
        out = {}
        for k, x in v.items():
            k2 = str(k).strip().casefold()
            c = _canon(x, k2)
            if c not in (None, "", [], {}):
                out[k2] = c
        return out
    return str(v)[:200]


def firma(op, args=None):
    """La huella de una operación con sus datos: dos peticiones que harían lo mismo dan la misma firma."""
    datos = _canon(dict(args) if isinstance(args, dict) else {})
    datos.pop("op", None)
    s = str(op or "").strip().casefold() + "|" + json.dumps(datos, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(s.encode("utf-8", "replace")).hexdigest()[:24]


def objetivos(args):
    """Sobre qué actúa la operación (el primero de CLAVES_OBJETIVO que traiga), como un conjunto: para «lo mismo a lo
    que la persona dijo No». Vacío si no se sabe."""
    a = _canon(dict(args) if isinstance(args, dict) else {})
    for k in CLAVES_OBJETIVO:
        v = a.get(k)
        xs = {str(x) for x in (v if isinstance(v, list) else [v]) if isinstance(x, (str, int)) and str(x)}
        if xs:
            return xs
    return set()


def _accion(n):
    return {"n": n, "novedad": False, "res": 0, "rech": 0}


def _nombre(op):
    return str(op or "").strip().casefold()


def _verbo(op):
    s = str(op or "").strip().casefold()
    return s.rsplit(".", 1)[-1], (s.split(".", 1)[0] if "." in s else "")


def es_lectura(op):
    """¿La operación solo mira? (por su verbo o su dominio; lo que no se sabe, se cuenta como que cambia algo)."""
    verbo, dominio = _verbo(op)
    return verbo in LECTURAS or dominio in DOMINIOS_LECTURA


def clave_resultado(resultado):
    """La huella de un resultado (estado + observación, sin la marca de dato de cada consulta)."""
    r = resultado if isinstance(resultado, dict) else {}
    obs = _MARCA.sub("⟦⟧", str(r.get("obs") or ""))
    s = str(r.get("estado") or "") + "|" + re.sub(r"\s+", " ", obs).strip()
    return hashlib.sha256(s.encode("utf-8", "replace")).hexdigest()[:24]


def operaciones(args):
    """Las operaciones de una acción «ordenador» tal como la escribió el modelo (ya normalizada por quien llama):
    {"op": …, …} → [(op, datos)]; {"ops": [{"op": …, …}, …]} → una por elemento. Lo que no sea un objeto con «op»
    entra como («», {}) y lo rechaza la validación de quien llama."""
    a = args if isinstance(args, dict) else {}
    lista = a.get("ops") if isinstance(a.get("ops"), list) else ([a] if "op" in a else [])
    out = []
    for x in lista:
        if isinstance(x, dict):
            out.append((str(x.get("op") or ""), {k: v for k, v in x.items() if k != "op"}))
        else:
            out.append(("", {}))
    return out


# ================================================================ el vigilante de una tarea

class VigilantePC:
    """Una instancia por tarea del perfil PC. Nunca lanza: las comprobaciones devuelven None (adelante) o un Corte.
    Un «acabar» se queda puesto: después, todo devuelve el mismo Corte."""

    def __init__(self, local=False, idioma="es", **topes):
        self.local = bool(local)
        self.idioma = idioma if idioma in B.IDIOMAS else "es"
        i = 1 if self.local else 0
        self.topes = {k: int(topes.get(k, v[i])) for k, v in TOPES.items()}
        self._cerrojo = threading.RLock()
        self._consultas = 0
        self._fotos = 0             # (vista) fotos de una ventana mandadas a la IA que ve
        self._ops = 0
        self._epoca = 0             # cuántas veces ha cambiado algo (lo que se lee antes y después puede ser distinto)
        self._hechas = []           # [(firma, op, cambia, clave_resultado)] en orden
        self._ultima = {}           # firma -> {"epoca", "clave", "estado", "iguales", "op"}
        self._vistos = set()        # claves de resultados ok ya vistos
        self._negadas = []          # [(firma, op, objetivos)]
        self._por_firma = {}        # firma -> veces que el vigilante la ha rechazado
        self._rechazos = 0
        self._sin_novedad = 0
        self._lotes_sin = 0
        self._rech_seguidas = 0     # acciones seguidas que solo han traído rechazos (no_puedo: no se ha hecho nada)
        self._accion = None         # la acción en curso: {"n", "novedad", "res", "rech"}
        self._frenado = False
        self._final = None

    # ------------------------------------------------------------ lo que se le enseña a quien llama

    def cuentas(self):
        """Para la línea de ESTADO y las pruebas: lo usado y lo que queda."""
        with self._cerrojo:
            return {"consultas": self._consultas, "quedan_consultas": max(0, self.topes["consultas"] - self._consultas),
                    "ops": self._ops, "quedan_ops": max(0, self.topes["ops"] - self._ops), "lote": self.topes["lote"],
                    "rechazos": self._rechazos, "sin_novedad": self._sin_novedad, "frenado": self._frenado,
                    "rechazos_datos": self._rech_seguidas, "fotos": self._fotos,
                    "acabado": self._final is not None}

    @property
    def frenado(self):
        """¿La siguiente respuesta del modelo solo puede ser preguntar o terminar?"""
        return self._frenado

    # ------------------------------------------------------------ cortes

    def _acabar(self, motivo, **datos):
        """Se cierra la tarea. (Todas las entradas miran antes `_final`: un «acabar» se queda puesto.)"""
        self._final = _corte(motivo, "acabar", self.idioma, **datos)
        return self._final

    def _rechazar(self, motivo, f=None, **datos):
        """Un rechazo del vigilante. El segundo de la misma firma, o el que llega al tope de la tarea, acaba."""
        self._rechazos += 1
        if f is not None:
            self._por_firma[f] = self._por_firma.get(f, 0) + 1
            if self._por_firma[f] >= 2:
                return self._acabar("rechazos", n=self._rechazos)
        if self._rechazos >= self.topes["rechazos"]:
            return self._acabar("rechazos", n=self._rechazos)
        return _corte(motivo, "rechazar", self.idioma, **datos)

    def _frenar(self, motivo, **datos):
        self._frenado = True
        return _corte(motivo, "frenar", self.idioma, **datos)

    # ------------------------------------------------------------ antes de cada consulta al modelo

    def consulta(self):
        """Llamar ANTES de cada consulta al modelo de esta tarea. None = se puede consultar; Corte «acabar» al pasar el
        tope (10; 8 con la IA integrada)."""
        try:
            with self._cerrojo:
                if self._final is not None:
                    return self._final
                if self._consultas >= self.topes["consultas"]:
                    return self._acabar("tope_consultas", n=self.topes["consultas"])
                self._consultas += 1
                return None
        except Exception:  # noqa: BLE001  (el vigilante nunca rompe la tarea: si falla, se acaba limpio)
            return _corte("tope_consultas", "acabar", self.idioma, n=self.topes["consultas"])

    def foto(self):
        """(vista) Llamar ANTES de mandar una foto de una ventana a la IA que ve (ya hecha la foto). None = se puede
        mandar; un Corte = no se manda (quien llama la tira). Cuenta como una consulta más (mismo tope que `consulta`) y
        como una foto: como mucho TOPES["fotos"] por tarea (4; ninguna con la IA integrada)."""
        try:
            with self._cerrojo:
                if self._final is not None:
                    return self._final
                if self._fotos >= self.topes["fotos"]:
                    return self._rechazar("fotos", n=self.topes["fotos"])
                if self._consultas >= self.topes["consultas"]:
                    return self._acabar("tope_consultas", n=self.topes["consultas"])
                self._consultas += 1
                self._fotos += 1
                return None
        except Exception:  # noqa: BLE001  (si el vigilante falla, la foto no sale: es lo seguro)
            return _corte("fotos", "rechazar", self.idioma, n=self.topes.get("fotos", 0))

    # ------------------------------------------------------------ antes de hacer una acción (una operación o un lote)

    def antes(self, ops):
        """Llamar ANTES de hacer nada de una acción «ordenador». `ops`: [(op, datos)] (ver `operaciones`). None =
        adelante (y la acción queda abierta hasta `fin_accion`); un Corte = no se hace nada de la acción."""
        try:
            with self._cerrojo:
                return self._antes(ops)
        except Exception:  # noqa: BLE001
            return _corte("rechazos", "acabar", self.idioma, n=self._rechazos)

    def _antes(self, ops):
        if self._final is not None:
            return self._final
        if self._accion is not None:            # (quien llama no cerró la anterior: se cierra aquí, y si frena, se dice)
            c = self._cerrar_accion()
            if c is not None:
                return c
        if self._frenado:
            return self._acabar("insiste")
        ops = [(str(x[0] or ""), dict(x[1]) if isinstance(x[1], dict) else {})
               if isinstance(x, (tuple, list)) and len(x) == 2 else ("", {})
               for x in (ops if isinstance(ops, (list, tuple)) else [])]
        if not ops:
            return self._rechazar("lote_vacio")
        if len(ops) > self.topes["lote"]:
            return self._rechazar("lote_grande", n=self.topes["lote"], m=len(ops))
        if self._ops >= self.topes["ops"]:
            return self._acabar("tope_ops", n=self.topes["ops"])
        if self._ops + len(ops) > self.topes["ops"]:
            return self._rechazar("quedan", quedan=self.topes["ops"] - self._ops, m=len(ops))
        epoca = self._epoca
        secuencia = [(f, cambia, clave) for f, _o, cambia, clave in self._hechas]
        en_lote = {}
        for i, (op, args) in enumerate(ops, 1):
            f = firma(op, args)
            if self._es_negada(f, op, args):
                return self._rechazar("negada", f, op=_op_vista(op))
            if f in en_lote and _verbo(op)[0] not in ESPERAS and _nombre(op) not in ACUMULAN:
                return self._rechazar("duplicada", f, op=_op_vista(op), i=en_lote[f], j=i)
            if self._repetida(f, op, epoca):
                return self._rechazar("repetida", f, op=_op_vista(op))
            otra = self._ida_vuelta(secuencia, f, op)
            if otra is not None:
                if _op_vista(otra) == _op_vista(op):
                    return self._rechazar("ida_vuelta_misma", f, op=_op_vista(op))
                return self._rechazar("ida_vuelta", f, op=_op_vista(op), otra=_op_vista(otra))
            cambia = not es_lectura(op)
            en_lote.setdefault(f, i)
            secuencia.append((f, cambia, None))
            if cambia:
                epoca += 1
        self._accion = _accion(len(ops))
        return None

    def _es_negada(self, f, op, args):
        obj = objetivos(args)
        op_ = str(op or "").strip().casefold()
        return any(f == nf or (op_ == nop and obj and obj & nobj) for nf, nop, nobj in self._negadas)

    def _repetida(self, f, op, epoca):
        """¿Ya se hizo esto mismo y nada ha cambiado desde entonces? Lo que espera un cambio, o lo que falló, se puede
        repetir UNA vez; si sale igual, ya no."""
        u = self._ultima.get(f)
        if u is None or u.get("incompleto"):
            return False                    # (lo que el modelo no vio entero se puede volver a pedir)
        if _nombre(op) in ACUMULAN:         # (una tecla, volver atrás: repetirla mueve algo; con tope de seguidas)
            ultimas = [x[0] for x in self._hechas[-SEGUIDAS_MAX:]]
            return len(ultimas) >= SEGUIDAS_MAX and all(x == f for x in ultimas)
        if u["epoca"] != epoca:
            return False
        verbo, _ = _verbo(op)
        if (verbo in ESPERAS or u["estado"] == "fallo" or _nombre(op) in REPITE_UNA) and u["iguales"] == 0:
            return False
        return True

    def _ida_vuelta(self, secuencia, f, op):
        """La otra operación del vaivén, o None. Ir y volver: esta operación (que cambia algo) ya se hizo hace poco (en
        las 4 últimas), y después otra distinta que también cambió algo: volver a hacerla es deshacer lo de en medio
        (mover a c2, mover a c1, mover a c2…)."""
        if es_lectura(op) or _nombre(op) in ACUMULAN:
            return None
        ultimas = secuencia[-VAIVEN:]
        for k in range(len(ultimas) - 1, -1, -1):
            fk, ck, _ = ultimas[k]
            if fk == f:
                otras = [x for x in ultimas[k + 1:] if x[1] and x[0] != f]
                return (self._op_de(otras[-1][0]) or "otra") if (ck and otras) else None
        return None

    def _op_de(self, f):
        u = self._ultima.get(f)
        return u["op"] if u else ""

    # ------------------------------------------------------------ después de cada operación hecha

    def despues(self, op, args, resultado, cambia=None):
        """Llamar tras CADA operación hecha (también las de un lote), con su resultado de siempre (el dict de las
        piezas). `cambia`: si quien llama sabe si ha cambiado algo; si no, se deduce (estado «hecho» y no es de mirar).
        No devuelve nada: los cortes salen en `antes` y `fin_accion`."""
        try:
            with self._cerrojo:
                self._despues(op, args, resultado, cambia)
        except Exception:  # noqa: BLE001
            pass

    def _despues(self, op, args, resultado, cambia):
        r = resultado if isinstance(resultado, dict) else {}
        estado = str(r.get("estado") or "fallo")
        if estado == "necesita_permiso":           # (aún no se ha hecho: cuenta el resultado de después de la tarjeta)
            return
        f = firma(op, args)
        clave = clave_resultado(r)
        if cambia is None:
            cambia = estado == "hecho" and not es_lectura(op)
        cambia = bool(cambia) and estado == "hecho"
        rechazo = estado == "no_puedo"          # (no se ha hecho nada: no gasta operación; cuenta como rechazo)
        if not rechazo:
            self._ops += 1
        antes = self._ultima.get(f)
        iguales = (antes["iguales"] + 1) if (antes and antes["clave"] == clave) else 0
        nuevo = estado in ("hecho", "ya_estaba") and clave not in self._vistos
        if estado in ("hecho", "ya_estaba"):
            self._vistos.add(clave)
        # El programa ha cambiado algo: lo de antes se puede volver a mirar o hacer (puede salir distinto). Esta misma
        # operación queda en el estado nuevo: repetirla tal cual ya no cambia nada. (Leer otra cosa no cambia nada.)
        if cambia:
            self._epoca += 1
        self._hechas.append((f, str(op or ""), cambia, clave))
        del self._hechas[:-50]
        self._ultima[f] = {"epoca": self._epoca, "clave": clave, "estado": estado, "iguales": iguales,
                           "op": _op_vista(op)}
        if self._accion is None:                        # (una operación sin `antes`: cuenta como su propia acción)
            self._accion = _accion(1)
        self._accion["res"] += 1
        if rechazo:
            self._accion["rech"] += 1
        if cambia or nuevo:
            self._accion["novedad"] = True

    def rechazada(self, op=""):
        """Quien llama ha rechazado la acción ANTES de hacer nada (datos mal puestos: una operación que no existe, un
        argumento de más, una ruta…). Cuenta como una acción que solo trae rechazos; después, `fin_accion`."""
        try:
            with self._cerrojo:
                if self._accion is None:
                    self._accion = _accion(1)
                self._accion["res"] += 1
                self._accion["rech"] += 1
        except Exception:  # noqa: BLE001
            pass

    def incompleta(self, op, args):
        """El modelo no ha visto entero el resultado de esta operación (no cabía en la observación): se le deja
        volver a pedirla tal cual una vez, sin que cuente como «repetida»."""
        try:
            with self._cerrojo:
                u = self._ultima.get(firma(op, args))
                if u is not None:
                    u["incompleto"] = True
        except Exception:  # noqa: BLE001
            pass

    def negada(self, op, args):
        """La persona ha dicho «No» en la tarjeta de esta operación: no se le vuelve a pedir (ni lo mismo, ni la misma
        operación sobre las mismas cosas)."""
        try:
            with self._cerrojo:
                self._negadas.append((firma(op, args), str(op or "").strip().casefold(), objetivos(args)))
                if self._accion is None:
                    self._accion = _accion(1)
        except Exception:  # noqa: BLE001
            pass

    def persona_contesta(self):
        """La persona ha contestado una pregunta del Asistente: hay algo nuevo. Se quita el freno («solo preguntar o
        terminar») y se vuelve a contar desde cero lo que va sin novedad. Lo negado sigue negado."""
        with self._cerrojo:
            self._frenado = False
            self._sin_novedad = 0
            self._lotes_sin = 0
            self._rech_seguidas = 0
            self._epoca += 1

    # ------------------------------------------------------------ al acabar la acción

    def fin_accion(self):
        """Llamar al acabar la acción (la operación o el lote entero). None, o un Corte «frenar» si ya van demasiadas
        acciones (o lotes) seguidas sin nada nuevo."""
        try:
            with self._cerrojo:
                if self._final is not None:
                    return self._final
                return self._cerrar_accion()
        except Exception:  # noqa: BLE001
            return None

    def _cerrar_accion(self):
        a, self._accion = self._accion, None
        if a is None:
            return None
        if a["novedad"]:
            self._sin_novedad = 0
            self._lotes_sin = 0
            self._rech_seguidas = 0
            return None
        if a["res"] and a["rech"] == a["res"]:
            # (solo rechazos: el modelo ha puesto mal los datos y el motivo le dice cómo; no es «sin novedad», pero
            # tampoco puede seguir probando a ciegas)
            self._rech_seguidas += 1
            if self._rech_seguidas >= self.topes["rechazos_datos"]:
                return self._frenar("rechazos_datos", n=self._rech_seguidas)
            return None
        self._sin_novedad += 1
        if a["n"] > 1:
            self._lotes_sin += 1
            if self._lotes_sin >= self.topes["lotes_sin_avance"]:
                return self._frenar("lotes", n=self._lotes_sin)
        if self._sin_novedad >= self.topes["sin_novedad"]:
            return self._frenar("sin_novedad", n=self._sin_novedad)
        return None


# ================================================================ atajos sin modelo (preguntas de siempre del equipo)

_SALUDO = re.compile(r"^(?:hola|buenas(?: tardes| noches)?|buenos d[ií]as|bon dia|bona tarda|bona nit|hey|hi|hello|ei|"
                     r"oye|escucha)\b[\s,.!¡]*")
_CORTESIA = re.compile(r"\b(?:por favor|porfa|si us plau|sisplau|please|plis)\b[\s,.]*")
_O_NO = re.compile(r"[\s,]+(?:o|or) (?:no|not)\s*(\?*)$")
# Lo que dice que NO es este ordenador (una máquina virtual, otro equipo de la red, uno cualquiera).
_OTRO_EQUIPO = re.compile(
    r"\b(?:m[aàá]quinas?|machines?|virtual\w*|vms?|mv|vbox|virtualbox|servidor(?:es)?|servers?|clientes?|clients?|"
    r"router|switch|packet|tracer|kali|windows|guest|invitad[oa]s?|convidad[ae]s?|"
    r"un ordenador|una m[aàá]quina|un ordinador|a computer|un pc|otro|otra|altre|altra|another|other|"
    r"compañer\w*|company\w*|amig\w*|friend\w*|profe\w*|teacher|m[oó]vil|m[oò]bil|phone|tel[eéè]fono|tablet|"
    # (de otra persona: «el portátil de mi hermano», «en casa de mi madre»)
    r"herman[oa]s?|germ[àa]n?a?s?|brother|sister|madre|padre|mam[aá]|pap[aá]|mare|pare|mother|father|mum|mom|dad|"
    r"abuel[oa]s?|avi|àvia|grand\w*|t[ií][oa]s?|oncle|tieta|uncle|aunt|prim[oa]s?|cousin|novi[oa]|parella|"
    r"pareja|partner|vecin[oa]s?|ve[ïi]n[as]?|neighbou?r|jef[ea]|cap|boss|cliente|casa de|ca la|ca l'|"
    r"de (?:mi|tu|su|la|el) (?:\w+ )?de)\b")
# Lo que pide otra cosa que un dato del equipo: hacer, cambiar, explicar, aconsejar, ayudar, o dos cosas a la vez.
_OTRA_COSA = re.compile(
    r"\b(?:crea\w*|escrib\w*|escriu\w*|write|redact\w*|documento|document|word|pdf|informe|report|pr[aáà]ctica\w*|captura\w*|haz(?:me)? (?:un|una)|fes(?:-me)? (?:un|una)|make (?:a|an)|"
    r"explica\w*|explain|qu[eé] (?:es|son)\b(?! mis?\b)|qu[eé] significa|qu[eè] (?:és|són|vol dir)\b"
    r"(?! (?:la meva|el meu|les meves|els meus)\b)|what (?:is|are)\b(?! my\b)|what's (?:a|an|the)\b|what does|"
    r"para qu[eé]|per a qu[eè]|per qu[eè]|por qu[eé]|porque|why|"
    r"c[oó]mo\b(?! (?:va|van|est[aá]n?|anda)\b)|com (?:es|puc|faig|ho|la|el|s'|veig|miro)|"
    r"how\b(?! (?:much|many|is|are)\b)|diferencia\w*|difer[eè]ncia\w*|difference|compar\w*|"
    r"instal[ae]\b|instalar|instal·la\w*|install\b|desinstal\w*|uninstall|borra\w*|esborra\w*|elimina\w*|delete|remove|"
    r"mata\w*|kill|cierra\w*|tanca\w*|close|libera\w*|allibera\w*|free up|limpia\w*|neteja\w*|clean|"
    r"aumenta\w*|amplia\w*|augmenta\w*|cambia\w*|canvia\w*|change|configura\w*|arregla\w*|repara\w*|fix|optimiza\w*|"
    r"ordena\w*|mueve\w*|mou\b|move|abre\w*|obre\w*|apaga\w*|reinicia\w*|restart|reboot|activa\w*|desactiva\w*|"
    r"enable|disable|sube|baja\w*|descarga\w*|download|actualiza\w*|update|upgrade|"
    r"suficiente|bastante|prou|enough|recomiend\w*|recomana\w*|recommend|deber[ií]a|hauria|should|conviene|mejor|"
    r"mill[oó]r|better|necesit\w*|necessit\w*|needs?|requier\w*|requisit\w*|requires?|puedo|puc|can i|"
    r"ayuda\w*|ajuda\w*|help|qu[eé] hago|qu[eè] faig|"
    r"no (?:me )?(?:va|funciona|carga|conecta)|falla\w*|error|problema\w*|lento|lenta|lent|slow|"
    r"siempre|sempre|always|cada|every|antes|abans|before|ayer|ahir|yesterday|historial|history|"
    r"y|and|o|or|ou|tambi[eé]n|també|also|adem[aá]s|a m[eé]s)\b"
    r"|(?<!\bdo )(?<!\bam )(?<!\bcan )(?<!\bdid )(?<!\bhave )(?<!\bwhat )(?<!\bwhere )\bi\b(?! (?:have|am|use)\b)")
_NEGACION = re.compile(r"\b(?:no|ni|sin|sense|not|don't|doesn't|isn't|aren't|never|nunca|mai)\b")
# Lo que dice que la pregunta es sobre ESTE ordenador: «mi», «tengo», «me queda», «hay libre»…, o «mira/dime…».
_YO = re.compile(r"\b(?:mi|mis|tengo|me|tinc|em|meu|meva|meus|meves|my|i|i've|i'm|este|esta|aquest|aquesta|this|"
                 r"aqu[ií]|here|ahora|ara|now|hay|hi ha|queda\w*|libre\w*|lliure\w*|free|disponible\w*|available|"
                 r"uso|usando|using|en marcha|funcionando|corriendo|running)\b")
_MIRA = re.compile(r"\b(?:mira\w*|comprueba\w*|comprova\w*|dime|d[ií]melo|digues|dig[ae]u|ens[eé]ñame|mu[eé]strame|"
                   r"ensenya'?m|mostra'?m|consulta\w*|check|show|tell me)\b")
# «¿cuánta memoria gasta <programa>?»: no es la memoria del equipo (lo sabría «procesos», pero de UN programa no).
_DE_UN_PROGRAMA = re.compile(r"\b(?:gasta|gastan|consume|consumen|consumeix|consumeixen|ocupa|ocupan|uses|takes|eats?)\b")
_IMPLICITAS = frozenset(("internet", "ping", "procesos", "puertos", "programas"))
CON_NUMEROS = frozenset(("ping", "programas"))
MAX_ATAJO = 120             # letras de la pregunta, como mucho
MAX_PALABRAS = 14


def _plegar(texto):
    s = unicodedata.normalize("NFC", str(texto or "")).strip().lower()
    s = s.replace("’", "'").replace("´", "'")
    s = _SALUDO.sub("", s)
    s = _CORTESIA.sub("", s)
    s = re.sub(r"\s+", " ", s).strip(" ,")
    return _O_NO.sub(r"\1", s)


def atajo(texto, maquinas=()):
    """(op, datos) para una pregunta de siempre sobre ESTE ordenador («¿cuánta memoria tengo?», «¿qué IP tengo?»,
    «¿hay internet?», «haz ping a 9.9.9.9», «¿qué procesos gastan más?»), o None: NO ES UN ATAJO, y lo decide el
    modelo. `op` va con su dominio («sistema.memoria»). Es estricto a propósito (un atajo de más se come una petición):
    una sola frase corta y una sola pregunta, sin pedir que se haga, cambie o explique nada, sin negaciones ni
    consejos, sin nombrar otro equipo ni ninguna máquina virtual (ni las de `maquinas`, sus nombres), y que diga que es
    sobre este ordenador («mi», «tengo», «me queda», «mira»…) salvo internet, ping, procesos, puertos y programas."""
    try:
        import pc_sistema
        bruto = str(texto or "").strip()
        s = _plegar(bruto)
        if not s or len(s) > MAX_ATAJO or len(s.split()) > MAX_PALABRAS or re.search(r"[\x00-\x1f\x7f]", bruto):
            return None
        if len([p for p in re.split(r"[.!?;:]+(?=\s|$)", s.replace("¿", " ").replace("¡", " ")) if p.strip()]) > 1:
            return None                     # (más de una frase: puede pedir otra cosa detrás)
        if _OTRO_EQUIPO.search(s) or _OTRA_COSA.search(s) or _NEGACION.search(s):
            return None
        for nombre in maquinas or ():
            n = _plegar(nombre)
            # (el nombre entero, o una palabra suya de 4 letras o más: «Ubuntu» de «Ubuntu Server»)
            for trozo in [n] + [w for w in re.split(r"[\s_]+", n) if len(w) >= 4]:
                if len(trozo) >= 2 and re.search(r"(?<![\w-])" + re.escape(trozo) + r"(?![\w-])", s):
                    return None
        visto = pc_sistema.entender(s)
        if not visto:
            return None
        op, datos = visto
        if op not in pc_sistema.OPS:
            return None
        if op not in CON_NUMEROS and re.search(r"[0-9]", s):
            return None
        if op not in _IMPLICITAS and not (_YO.search(s) or _MIRA.search(s)):
            return None
        if op in ("memoria", "discos", "equipo", "red") and _DE_UN_PROGRAMA.search(s):
            return None
        datos, motivo = pc_sistema.validar(op, datos)
        if motivo:
            return None
        if op == "programas" and not _nombre_de_programa(datos.get("nombre"), s):
            return None                     # («qué tengo instalado de python» → «de»: no es un nombre)
        if op == "ping" and not _destino_de_ping(datos.get("destino")):
            return None                     # («ping a la máquina…» → «la»: no es un destino)
        return "sistema." + op, datos
    except B.PruebaTocaOrdenador:
        raise
    except Exception:  # noqa: BLE001  (si algo no cuadra, no es un atajo: lo decide el modelo)
        return None


_PALABRAS_SUELTAS = frozenset((
    "de", "del", "la", "el", "lo", "los", "las", "un", "una", "en", "a", "al", "y", "o", "que", "qué", "algo", "alguno",
    "alguna", "nada", "mi", "mis", "tu", "su", "este", "esta", "eso", "d'", "els", "les", "per", "amb", "res", "of", "the",
    "an", "any", "some", "my", "this", "that", "it", "programa", "programas", "app", "apps", "aplicación", "aplicaciones",
    "aplicacio", "aplicacions", "program", "programs", "instalado", "instalada", "instalados", "instal·lat", "installed"))


def _nombre_de_programa(nombre, texto):
    """¿Es de verdad el nombre de un programa (y no una palabra suelta que se ha colado)? Sin nombre también vale (la
    lista entera)."""
    if nombre in (None, ""):
        return True
    n = str(nombre).strip().lower()
    return len(n) >= 2 and n not in _PALABRAS_SUELTAS and bool(re.fullmatch(r"[a-z0-9][a-z0-9.+_-]{1,40}", n))


def _destino_de_ping(destino):
    """¿Parece un destino de verdad? Una IP, «localhost» o un nombre con punto (ejemplo.org)."""
    d = str(destino or "").strip().lower()
    if d == "localhost" or B.ip_de_host(d):
        return True
    return bool(re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}", d))


def contestar(texto, ctx, maquinas=()):
    """Contesta una pregunta de siempre sin gastar ni una consulta: None si NO ES UN ATAJO; si lo es, hace la consulta
    del sistema (nivel 0: solo mira) y devuelve {"op", "args", "ok", "estado", "texto" (para la persona, en su idioma),
    "obs" (para el modelo, ya recortada), "resultado" (el de pc_sistema), "consultas": 0}."""
    visto = atajo(texto, maquinas)
    if visto is None:
        return None
    import pc_sistema
    op, datos = visto
    r = pc_sistema.hacer(op.split(".", 1)[1], datos, ctx)
    return {"op": op, "args": dict(datos), "ok": bool(r.get("ok")), "estado": r.get("estado"), "texto": r.get("texto", ""),
            "obs": recortar(r.get("obs", ""), local=getattr(ctx, "local", False)), "resultado": r, "consultas": 0}


# ================================================================ presupuesto de lo que ve el modelo

SEGUIR = "pide el resto por partes («desde» o «pagina»), o filtra"


def tope_de(local=False):
    """Las letras que puede tener una observación: 1.200 (700 con la IA integrada)."""
    return B.TOPE_OBS_LOCAL if local else B.TOPE_OBS


def _tramos_prohibidos(s):
    """Dónde no se puede cortar: dentro de una marca de dato o de una referencia."""
    return [(m.start(), m.end()) for m in _MARCA.finditer(s)] + [(m.start(), m.end()) for m in _REF.finditer(s)]


def _punto_de_corte(s, n):
    """El mejor sitio para cortar `s` a como mucho `n` letras: un salto de línea cerca del final, si no un espacio, y
    nunca dentro de una marca ni de una referencia."""
    if len(s) <= n:
        return len(s)
    n = max(0, n)
    malos = _tramos_prohibidos(s[:n + 20])     # (una marca o una referencia que cruce el corte cabe en 20 letras)

    def bueno(p):
        return not any(a < p < b for a, b in malos)

    for sep, desde in (("\n", int(n * 0.6)), (" ", int(n * 0.5))):
        p = s.rfind(sep, 0, n + 1)
        while p >= desde and p > 0:
            if bueno(p):
                return p
            p = s.rfind(sep, 0, p)
    p = n
    while p > 0 and not bueno(p):
        p -= 1
    return p


def _cerrar_marcas(s):
    """Si queda una marca de dato abierta, se cierra con la misma."""
    ms = _MARCA.findall(s)
    return s + ms[-1] if len(ms) % 2 else s


def recortar(obs, tope=None, local=False, seguir=""):
    """La observación `obs` dentro de su tope (1.200 letras; 700 con `local`; o `tope`). Se guardan, por este orden: la
    primera línea (que se entiende sola), las notas del programa del final (COMPROBADO, SIGUE…, fuera de las marcas), un
    aviso de lo que falta y cómo pedirlo (`seguir`, o uno general) y todo lo que quepa de los datos. Nunca parte una
    marca de dato ni una referencia (c3, a12, e14, d2), y una marca abierta se cierra. Sin pasarse: lo que sale nunca
    tiene más de `tope` letras."""
    s = "" if obs is None else str(obs)
    tope = int(tope or tope_de(local))
    if len(s) <= tope:
        return s
    nl = s.find("\n")
    cabeza, resto = (s, "") if nl < 0 else (s[:nl], s[nl + 1:])
    if len(cabeza) > min(200, tope):
        cabeza = _cerrar_marcas(cabeza[:_punto_de_corte(cabeza, min(200, tope) - 9)]) + " …"
    marcas = list(_MARCA.finditer(resto))
    pie = ""
    cuerpo = resto
    if marcas and len(marcas) % 2 == 0:
        fin = marcas[-1].end()
        pie, cuerpo = resto[fin:].strip("\n"), resto[:fin]
    elif not marcas:                        # (sin datos marcados: las notas son las líneas finales que lo parecen)
        lineas = resto.split("\n")
        k = len(lineas)
        while k > 0 and re.match(r"^(?:COMPROBADO|SIN COMPROBAR|SIGUE|CAMBIOS)\b", lineas[k - 1]):
            k -= 1
        pie, cuerpo = "\n".join(lineas[k:]), "\n".join(lineas[:k])
    pie = "\n".join(B._plano(x, 200) for x in pie.split("\n") if x.strip())
    seguir = B._plano(seguir, 160) if seguir else SEGUIR

    def montar(c, falta, con_pie=True):
        partes = [cabeza]
        if c:
            partes.append(c)
        if falta > 0:
            partes.append(f"(recortado: faltan {falta} letras; {seguir})")
        if con_pie and pie:
            partes.append(pie)
        return "\n".join(partes)

    for con_pie in (True, False):
        fijo = len(montar("", 10 ** 6, con_pie))
        sitio = tope - fijo - 1 - 8          # (un salto, y sitio para cerrar una marca)
        if sitio >= 0:
            p = _punto_de_corte(cuerpo, sitio)
            c = _cerrar_marcas(cuerpo[:p].rstrip(" "))
            falta = len(cuerpo) - p
            texto = montar(c, falta, con_pie)
            if len(texto) <= tope:
                return texto
    return _cerrar_marcas(cabeza[:_punto_de_corte(cabeza, max(1, tope - 8))])     # (ni las notas caben: solo el principio)


# ================================================================ la guía para el modelo

_INSTRUCCIONES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "instrucciones")


def guia(local=False, catalogo="", **campos):
    """El texto de instrucciones/pc.md (pc-local.md con la IA integrada) con sus huecos puestos: {catalogo} (las
    operaciones de los dominios de la tarea, una por línea), {motor}, {idioma}, {lote} (6; 4) y lo que venga en
    `campos`. Igual que herramientas.instrucciones (str.replace: la guía lleva JSON con llaves)."""
    nombre = "pc-local.md" if local else "pc.md"
    with open(os.path.join(_INSTRUCCIONES, nombre), encoding="utf-8") as f:
        texto = f.read()
    valores = {"lote": TOPES["lote"][1 if local else 0], "motor": "", "idioma": "castellano",
               "catalogo": catalogo or "(el programa te dirá las operaciones en el primer mensaje)", **campos}
    for k, v in valores.items():
        texto = texto.replace("{" + k + "}", str(v))
    return texto
