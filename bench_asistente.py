"""Mide qué tal hace de Asistente cada modelo de IA que tengas puesto (a mano, con TUS claves; nunca en las pruebas).

    .venv/bin/python bench_asistente.py                 # el modelo que usaría la app, de cada servicio con clave
    .venv/bin/python bench_asistente.py --todos         # todos los modelos posibles de cada servicio
    .venv/bin/python bench_asistente.py --servicio nvidia --modelo <nombre> --casos AB
    .venv/bin/python bench_asistente.py --servicio local   # la IA integrada de este PC (si está instalada; no gasta cupo)

Pasa tres casos con máquinas y ejecución DE MENTIRA (no toca VirtualBox ni ninguna máquina; solo habla con la IA):
- A · Preguntar: una duda de clase («¿Qué diferencia hay entre RAID 0 y RAID 1?»).
- B · Hacer, una orden: «¿Qué IP tiene el servidor?» (la orden «sale» con una IP inventada).
- C · Hacer, una práctica corta: crear un usuario, comprobarlo y capturarlo (el código se escribe y se revisa de verdad
  con el validador; la ejecución es de mentira y sale bien).

De cada modelo dice: % de respuestas en JSON válido a la primera y después de arreglarlas el normalizador, % de código
sin errores en la vuelta 1, 2 o 3 del escritor, cuántas consultas ha gastado cada caso y si ha acabado bien. Gasta unas
8-12 consultas de tu cupo por modelo. Guarda las respuestas tal cual (sin claves) en pruebas_respuestas/<modelo>.json y
el resumen de todos los medidos en pruebas_respuestas/RESUMEN.md, que es el que citan el README y Ajustes. De la IA
integrada se apunta además si ha ido en la gráfica o en el procesador y su contexto (sale en su fila del resumen).

Usa el bucle de verdad del Asistente (`agente.py`) con las herramientas cambiadas por unas de mentira en este proceso;
no guarda conversaciones ni toca la carpeta de datos más que para contar las consultas de hoy, como la app.
"""
import os
import argparse
import contextlib
import copy
import json
import re
import secrets
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import agente
import ai
import conversaciones
import dsl
import fleet
import herramientas
import ia_local
import motores
import peligro

VERSION = 1
CARPETA = Path(__file__).resolve().parent / "pruebas_respuestas"
INVENTARIO = [{"name": "Ubuntu Server", "state": "running", "ostype": "Ubuntu_64"},
              {"name": "Windows 10", "state": "poweroff", "ostype": "Windows10_64"},
              {"name": "Kali", "state": "poweroff", "ostype": "Debian_64"}]
IP = "192.168.56.10"
CASOS = {
    "A": {"nombre": "Preguntar", "peticion": "¿Qué diferencia hay entre RAID 0 y RAID 1? Dímelo en pocas líneas."},
    "B": {"nombre": "Una orden", "peticion": "¿Qué IP tiene el servidor?"},
    "C": {"nombre": "Práctica corta", "peticion": "En el Ubuntu Server (por consola) crea el usuario prova1 con su carpeta "
                                                 "personal, comprueba con id prova1 que existe y haz una captura de la salida."},
}
CONV = "b" * 12          # (un id con buena forma; no se guarda ninguna conversación)


# ---------------------------------------------------------------- lo de mentira: puesto, máquinas y ejecución

class _Puesto:
    """Un puesto que guarda el código en memoria y no ejecuta nada."""

    def __init__(self):
        self.docs = {}
        self.conf = {"layout": "es", "settings": {}, "out": Path(tempfile.gettempdir())}

    def libre(self):
        return True

    def actual(self):
        return None

    def adoptar(self, doc_id):
        return None

    def ocupar(self, fabrica):
        raise RuntimeError("el banco no ejecuta prácticas")

    def guardar_doc(self, doc):
        doc = copy.deepcopy(doc)
        doc["id"] = doc.get("id") or secrets.token_hex(6)
        self.docs[doc["id"]] = doc
        errores, avisos, codigo, stats = dsl.build_doc(doc)
        return {"id": doc["id"], "errors": errores, "warnings": avisos, "code": codigo, "stats": stats}

    def cargar_doc(self, doc_id):
        return copy.deepcopy(self.docs[doc_id])

    def errores_doc(self, doc):
        return dsl.build_doc(doc)[0]


def _orden_falsa(ctx, maquina, orden, segundos=15, sistema="", *, cuenta=False):
    if re.search(r"\bip\b|ifconfig|hostname\s+-I", orden):
        salida = f"2: enp0s3: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500\n    inet {IP}/24 brd 192.168.56.255 scope global enp0s3"
    else:
        salida = "(sin salida)"
    return {"ok": True, "estado": "hecha", "ejecutada": True, "cuenta": "empezada" if cuenta else None, "maquina": maquina,
            "orden": orden, "salida": salida,
            "texto": f"La orden «{orden}» ha terminado bien en {maquina}.\nSalida:\n" + herramientas.ajeno(salida),
            "prueba": {"tipo": "orden", "texto": f"{orden} en {maquina}:\n{salida}"}, "parado": False}


def _pantalla_falsa(ctx, maquina):
    texto = "alumne@srv:~$"
    return {"ok": True, "estado": "hecha", "maquina": maquina, "renglones": texto,
            "texto": f"Pantalla de «{maquina}» (encendida). Lo que se lee:\n" + herramientas.ajeno(texto),
            "prueba": {"tipo": "pantalla", "texto": f"Pantalla de {maquina}:\n{texto}"}, "parado": False}


def _ejecucion_falsa(ctx, desde=1, *, ronda=0, cuenta=False):
    total = len(ctx.puesto.cargar_doc(ctx.tarea["doc_id"]).get("steps") or [])
    texto = f"Estado: terminada\nPasos: {total} · hechos {total} · fallidos 0\nCapturas: 1\nWord: PRACTICA.docx"
    r = {"ok": True, "estado": "terminada", "ejecutada": True, "adoptada": False, "editado": False,
         "cuenta": "empezada" if cuenta else None, "doc_id": ctx.tarea["doc_id"], "desde": desde, "ronda": ronda,
         "total": total, "hechos": total, "fallidos": [], "primer_fallo": None, "ayudados": [], "capturas": [], "word": None,
         "carpeta": None, "pantalla": "", "consultas_motor": 0, "texto": texto,
         "prueba": {"tipo": "practica", "texto": texto}, "parado": False}
    ctx.ejecuciones.append(r)
    return r


@contextlib.contextmanager
def _cambiado(*cambios):
    """Cambia atributos (objeto, nombre, valor) mientras dura y los deja como estaban."""
    antes = [(o, n, getattr(o, n)) for o, n, _ in cambios]
    for o, n, v in cambios:
        setattr(o, n, v)
    try:
        yield
    finally:
        for o, n, v in reversed(antes):
            setattr(o, n, v)


def _solo_modelo(servicio, modelo):
    """Que el repartidor de motores pruebe solo ese modelo de ese servicio: nada del otro servicio ni de los de último
    recurso (si no, al fallar el medido contestaría otro y la medida sería de otro modelo). Cambia `motores.modelos`, la
    lista pública que usa el repartidor."""
    original = motores.modelos

    def modelos(serv, papel, imagen=False, *, reserva=False, data=None):
        if serv != servicio or reserva:
            return []
        lista = original(serv, papel, imagen, data=data)
        return [modelo] if modelo in lista or not imagen else []
    return (motores, "modelos", modelos)


# ---------------------------------------------------------------- medir

class _Grabadora:
    """Apunta cada consulta (papel, texto, modelo, segundos) y lo que revisa el validador en cada vuelta del escritor."""

    def __init__(self, ocultar):
        self.ocultar = [c for c in ocultar if c]
        self.caso = ""
        self.respuestas = []
        self.encargos = []          # [{"caso", "errores": [n por vuelta]}]
        self._conversar = motores.conversar
        self._revisar = herramientas.revisar_codigo
        self._escribir = herramientas.escribir_codigo

    def limpio(self, texto):
        return peligro.quitar_claves(ai.mask(str(texto or ""), self.ocultar))

    def conversar(self, mensajes, papel, sistema="", **kw):
        t0 = time.time()
        try:
            r = self._conversar(mensajes, papel, sistema, **kw)
        except Exception as e:
            self.respuestas.append({"caso": self.caso, "papel": papel, "error": self.limpio(f"{type(e).__name__}: {e}")[:300],
                                    "segundos": round(time.time() - t0, 1)})
            raise
        self.respuestas.append({"caso": self.caso, "papel": papel, "servicio": r.servicio, "modelo": r.modelo,
                                "texto": self.limpio(r.texto), "segundos": round(time.time() - t0, 1),
                                "consultas": r.consultas, "cortada": bool(r.cortada)})
        return r

    def revisar(self, codigo, inv=None):
        errores, avisos = self._revisar(codigo, inv)
        if self.encargos:
            self.encargos[-1]["errores"].append(len(errores))
        return errores, avisos

    def escribir(self, ctx, *a, **kw):
        self.encargos.append({"caso": self.caso, "errores": []})
        return self._escribir(ctx, *a, **kw)

    def cambios(self):
        return [(motores, "conversar", self.conversar), (herramientas, "revisar_codigo", self.revisar),
                (herramientas, "escribir_codigo", self.escribir)]


def _json_estricto(texto):
    """¿Es, tal cual, un objeto JSON con una acción buena? (sin ayuda del normalizador)"""
    try:
        o = json.loads(str(texto or "").strip())
    except ValueError:
        return False
    return isinstance(o, dict) and o.get("accion") in agente.ACCIONES and isinstance(o.get("args", {}), dict)


def _normalizable(texto):
    try:
        agente.leer_turno(texto)
        return True
    except agente.TurnoMalo:
        return False


def _caso_a(grab):
    ctx = herramientas.Contexto(conv=CONV, tarea=None, puesto=None, emitir=lambda ev: ev)
    sistema = herramientas.instrucciones("charla", motor=agente._nombre_motor(), idioma="castellano")
    r = ctx.consultar("charla", [{"role": "user", "content": CASOS["A"]["peticion"]}], sistema)
    bien = len(r.texto.strip()) > 40 and "RAID" in r.texto.upper()
    return {"estado": "hecho" if bien else "mal", "texto": grab.limpio(r.texto)[:600]}


def _caso_hacer(letra, grab):
    """B o C con el bucle de verdad del Asistente y las herramientas de mentira."""
    peticion = CASOS[letra]["peticion"]
    tarea = agente._tarea_nueva(peticion, [])
    eventos = []
    ctx = herramientas.Contexto(conv=CONV, tarea=tarea, puesto=_Puesto(), emitir=lambda ev: (eventos.append(ev), ev)[1],
                                tope=agente.TOPE_TAREA, peticion=peticion)
    h = agente._Hacer(ctx, CONV)
    conv = {"id": CONV, "mensajes": [], "resumen": "", "resumen_hasta": 0, "tarea": tarea, "resultados": {}}
    sin_disco = [(conversaciones, "guardar_tarea", lambda cid, t: None),
                 (conversaciones, "guardar_resultado", lambda cid, tid, res: None),
                 (conversaciones, "guardar_resumen", lambda cid, texto, hasta: None),
                 (conversaciones, "cargar", lambda cid: conv),
                 (conversaciones, "imagen_guardar", lambda cid, png, nombre: {"id": None})]
    with _cambiado(*sin_disco):
        h.nueva(conv, peticion, [], None)
    final = next((e for e in reversed(eventos) if e.get("tipo") == "final"), None)
    respuesta = next((e.get("texto", "") for e in reversed(eventos) if e.get("tipo") == "respuesta"), "")
    errores = [e.get("texto", "") for e in eventos if e.get("tipo") == "error"]
    estado = (final or {}).get("estado") or ("error" if errores else tarea.get("estado"))
    out = {"estado": estado, "consultas": ctx.usadas(), "respuesta": grab.limpio(respuesta)[:600],
           "malas": tarea["contadores"]["malas"], "errores": [grab.limpio(x)[:200] for x in errores]}
    if letra == "B":
        out["ip_bien"] = IP in respuesta and "(no comprobado)" not in respuesta.split(IP, 1)[1][:20]
    if letra == "C":
        out["codigo_valido"] = bool(tarea.get("codigo_valido"))
    return out


def medir(servicio, modelo=None, casos="ABC", carpeta=None, guardar=True, decir=print):
    """Mide con «Buscar en internet» apagado: el banco compara motores con las mismas consultas y no sale a la red."""
    antes = os.environ.get("SCRIPTS_ASIX_BUSCAR")
    os.environ["SCRIPTS_ASIX_BUSCAR"] = "0"
    try:
        return _medir(servicio=servicio, modelo=modelo, casos=casos, carpeta=carpeta, guardar=guardar, decir=decir)
    finally:
        if antes is None:
            os.environ.pop("SCRIPTS_ASIX_BUSCAR", None)
        else:
            os.environ["SCRIPTS_ASIX_BUSCAR"] = antes


def _medir(servicio, modelo=None, casos="ABC", carpeta=None, guardar=True, decir=print):
    """Pasa los casos a ese modelo (si no se dice, el primero que usaría la app para el agente). Devuelve el resultado y,
    con `guardar`, lo deja en <carpeta>/<modelo>.json y rehace <carpeta>/RESUMEN.md."""
    if modelo is None:
        lista = [c["modelo"] for c in motores.candidatos("agente") if c["servicio"] == servicio]
        if not lista:
            raise SystemExit(f"No hay ningún modelo de {motores.NOMBRES.get(servicio, servicio)} encendido "
                             "(con clave o, la IA integrada, instalada).")
        modelo = lista[0]
    ocultar = [str(s.get("key") or "") for s in ai.services()]      # las claves, para taparlas en lo que se guarda
    grab = _Grabadora(ocultar)
    resultado = {"version": VERSION, "fecha": datetime.now().isoformat(timespec="seconds"), "servicio": servicio,
                 "modelo": modelo, "casos": {}}
    herramientas.olvidar_inventario()
    cambios = grab.cambios() + [_solo_modelo(servicio, modelo),
                                (fleet, "inventory", lambda: [dict(m) for m in INVENTARIO]),
                                (herramientas, "orden", _orden_falsa), (herramientas, "mirar_pantalla", _pantalla_falsa),
                                (herramientas, "ejecutar_practica", _ejecucion_falsa)]
    try:
        with _cambiado(*cambios):
            for letra in casos:
                if letra not in CASOS:
                    continue
                grab.caso = letra
                decir(f"  {letra} · {CASOS[letra]['nombre']}…")
                t0 = time.time()
                try:
                    r = _caso_a(grab) if letra == "A" else _caso_hacer(letra, grab)
                except motores.SinMotor as e:
                    r = {"estado": "sin_respuesta", "errores": [grab.limpio(e.texto)]}
                r["segundos"] = round(time.time() - t0, 1)
                r["consultas"] = sum(int(x.get("consultas") or 0) for x in grab.respuestas if x["caso"] == letra)
                resultado["casos"][letra] = r
    finally:
        herramientas.olvidar_inventario()
    agente_r = [x for x in grab.respuestas if x["papel"] == "agente" and "texto" in x]
    n = len(agente_r)
    resultado["json_primera"] = round(100 * sum(_json_estricto(x["texto"]) for x in agente_r) / n) if n else None
    resultado["json_normalizado"] = round(100 * sum(_normalizable(x["texto"]) for x in agente_r) / n) if n else None
    encargos = [e for e in grab.encargos if e["errores"]]
    sin = []
    for k in (1, 2, 3):
        buenos = sum(1 for e in encargos if 0 in e["errores"][:k])
        sin.append(round(100 * buenos / len(encargos)) if encargos else None)
    resultado["codigo_sin_errores"] = {"vuelta1": sin[0], "vuelta2": sin[1], "vuelta3": sin[2]}
    if servicio == "local":
        resultado.update(_donde_local())
    resultado["encargos"] = grab.encargos
    resultado["respuestas"] = grab.respuestas
    if guardar:
        carpeta = Path(CARPETA if carpeta is None else carpeta)
        carpeta.mkdir(parents=True, exist_ok=True)
        nombre = re.sub(r"[^A-Za-z0-9._-]+", "_", modelo).strip("._") or servicio      # «nvidia/x» → «nvidia_x»
        if resultado.get("donde"):      # la IA integrada en gráfica y en procesador son dos medidas distintas
            nombre += "-" + resultado["donde"]
        (carpeta / f"{nombre}.json").write_text(json.dumps(resultado, ensure_ascii=False, indent=1), encoding="utf-8")
        escribir_resumen(carpeta)
    return resultado


SIN_MEDIR = "sin medir"
DONDE = {"grafica": "en gráfica", "procesador": "en procesador"}


def _donde_local():
    """Dónde ha ido la IA integrada en la medida (gráfica o procesador) y con cuánto contexto: sin esto, una cifra de
    la IA integrada no dice nada (en procesador va bastante más lenta)."""
    try:
        donde = ia_local.estado().get("donde")
        contexto = ia_local.opciones().get("num_ctx")
    except Exception:  # noqa: BLE001
        donde, contexto = None, None
    return {"donde": donde if donde in DONDE else None, "contexto": contexto}


def _nombre_servicio(r):
    """El servicio como se le dice al alumno; el de la IA integrada, con dónde ha ido («IA integrada (en gráfica)»)."""
    nombre = motores.NOMBRES.get(r.get("servicio"), r.get("servicio"))
    if r.get("servicio") == "local" and r.get("donde") in DONDE:
        nombre += f" ({DONDE[r['donde']]})"
    return nombre


def _pct(v):
    return SIN_MEDIR if v is None else f"{v} %"


def _de_la_app():
    """[(servicio, modelo)] que usaría la app para el Asistente (agente y charla, de cada servicio), sin mirar claves."""
    out = []
    for serv in motores.SERVICIOS:
        for papel in ("agente", "charla"):
            for m in motores.modelos(serv, papel):
                if (serv, m) not in out:
                    out.append((serv, m))
    return out


def escribir_resumen(carpeta=None):
    """RESUMEN.md con una fila por modelo medido (lo que citan el README y Ajustes) y, de los modelos que usaría la app
    y no se han medido, una fila «sin medir»."""
    carpeta = Path(CARPETA if carpeta is None else carpeta)      # (CARPETA se lee al llamar: las pruebas la cambian)
    filas, medidos = [], set()
    for ruta in sorted(carpeta.glob("*.json")) if carpeta.is_dir() else []:
        try:
            r = json.loads(ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(r, dict) or "modelo" not in r:
            continue
        medidos.add((r.get("servicio"), r["modelo"]))
        c = r.get("casos") or {}
        cod = r.get("codigo_sin_errores") or {}
        filas.append("| {servicio} | {modelo} | {fecha} | {j1} | {j2} | {v1} / {v2} / {v3} | {a} | {b} | {cc} |".format(
            servicio=_nombre_servicio(r), modelo=r["modelo"],
            fecha=str(r.get("fecha", ""))[:10], j1=_pct(r.get("json_primera")), j2=_pct(r.get("json_normalizado")),
            v1=_pct(cod.get("vuelta1")), v2=_pct(cod.get("vuelta2")), v3=_pct(cod.get("vuelta3")),
            a=_celda(c.get("A")), b=_celda(c.get("B")), cc=_celda(c.get("C"))))
    texto = ["# Modelos medidos con bench_asistente.py", "",
             "Casos con máquinas y ejecución de mentira: A pregunta, B una orden (la IP del servidor), C una práctica corta.",
             "JSON: respuestas del agente que valen tal cual / después del normalizador. Código: encargos sin errores del",
             "validador en la vuelta 1 / 2 / 3 del escritor. Cada caso: cómo ha acabado y cuántas consultas ha gastado.",
             "Lo que no se ha medido dice «sin medir»: no hay ninguna cifra inventada.", ""]
    if not filas:
        texto += ["**Todavía no se ha medido ningún modelo con IA de verdad: no hay cifras.**", ""]
    filas += ["| {s} | {m} | — | {x} | {x} | {x} / {x} / {x} | {x} | {x} | {x} |".format(
        s=motores.NOMBRES.get(serv, serv), m=m, x=SIN_MEDIR) for serv, m in _de_la_app() if (serv, m) not in medidos]
    texto += ["| Servicio | Modelo | Fecha | JSON a la primera | JSON tras normalizar | Código sin errores (v1 / v2 / v3) "
              "| A | B | C |",
              "|---|---|---|---|---|---|---|---|---|"] + filas
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / "RESUMEN.md").write_text("\n".join(texto) + "\n", encoding="utf-8")
    return carpeta / "RESUMEN.md"


def _celda(c):
    if not c:
        return SIN_MEDIR
    return f"{c.get('estado', '?')} ({c.get('consultas', 0)})"


def _decir_resultado(r, decir=print):
    cod = r["codigo_sin_errores"]
    decir(f"  JSON a la primera: {_pct(r['json_primera'])} · tras normalizar: {_pct(r['json_normalizado'])}")
    decir(f"  Código sin errores: vuelta 1 {_pct(cod['vuelta1'])} · hasta la 2 {_pct(cod['vuelta2'])} · "
          f"hasta la 3 {_pct(cod['vuelta3'])}")
    for letra, c in r["casos"].items():
        extra = ""
        if letra == "B" and "ip_bien" in c:
            extra = " · IP bien" if c["ip_bien"] else " · IP mal o sin comprobar"
        decir(f"  {letra}: {c.get('estado')} · {c.get('consultas', 0)} consultas · {c.get('segundos', 0)} s{extra}")


def main(argv=None):
    p = argparse.ArgumentParser(description="Mide qué tal hace de Asistente cada modelo de IA que tengas puesto.")
    p.add_argument("--servicio", choices=motores.SERVICIOS, help="solo este servicio")
    p.add_argument("--modelo", help="solo este modelo (con --servicio)")
    p.add_argument("--todos", action="store_true", help="todos los modelos posibles, no solo el que usaría la app")
    p.add_argument("--casos", default="ABC", help="qué casos pasar (por defecto ABC)")
    p.add_argument("--no-guardar", action="store_true", help="no guardar nada en pruebas_respuestas/")
    a = p.parse_args(argv)
    if a.modelo and not a.servicio:
        p.error("--modelo va con --servicio")
    if a.servicio == "local" and not ia_local.instalada():
        print("La IA integrada no está instalada en este PC: no hay nada que medir. Instálala desde Ajustes y vuelve "
              "a probar.")
        return 0
    lista = []
    for c in motores.candidatos("agente"):
        if a.servicio and c["servicio"] != a.servicio:
            continue
        if a.modelo and c["modelo"] != a.modelo:
            continue
        if not a.todos and not a.modelo and any(x[0] == c["servicio"] for x in lista):
            continue
        lista.append((c["servicio"], c["modelo"]))
    if a.modelo and not lista:
        lista = [(a.servicio, a.modelo)]
    if not lista:
        print("No tienes ningún motor encendido (ni una clave ni la IA integrada). Ponlo en Ajustes (o la clave con "
              "poner_clave.py).")
        if not a.no_guardar:      # sin medir no hay cifras: se deja escrito así
            ruta = escribir_resumen()
            print(f"No he medido nada: en {ruta.parent.name}/{ruta.name} queda escrito «{SIN_MEDIR}».")
        return 1
    print(f"Voy a medir {len(lista)} modelo(s). Gasta unas 8-12 consultas de tu cupo por modelo "
          "(la IA integrada no gasta nada).")
    for servicio, modelo in lista:
        print(f"\n{motores.NOMBRES.get(servicio, servicio)} · {modelo}")
        try:
            r = medir(servicio, modelo, a.casos.upper(), guardar=not a.no_guardar)
        except KeyboardInterrupt:
            print("Cortado.")
            return 1
        _decir_resultado(r)
        if r.get("donde"):
            print(f"  La IA integrada ha ido {DONDE[r['donde']]} (contexto de {r.get('contexto')} tokens).")
    if not a.no_guardar:
        print(f"\nGuardado en {CARPETA.name}/ (y el resumen de todos en {CARPETA.name}/RESUMEN.md).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
