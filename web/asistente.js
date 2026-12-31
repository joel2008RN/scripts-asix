// El Asistente: la pestaña de conversación de Scripts ASIX (chat, modo «Hacer», panel Trabajo y Ajustes).
// Va entero dentro de una función que se llama sola: app.js ya usa muchos nombres globales (TOKEN, $, el, api, run…)
// y aquí no se declara ninguno. Todo se pinta con createElement/textContent: lo que llega del motor de IA, de una
// máquina o de un adjunto es texto y nunca HTML. Formatos y textos: CONTRATOS §D, §H y §V.
(() => {
  "use strict";
  const TOKEN = document.querySelector('meta[name="token"]').content;
  const $ = (id) => document.getElementById(id);
  const raiz = document.documentElement;

  // ------------------------------------------------------------------ tema (lo antes posible, para que no parpadee)

  function aplicarTema(tema) {
    if (tema === "claro" || tema === "oscuro") raiz.dataset.tema = tema;
    else delete raiz.dataset.tema;
  }
  const guardado = (k, def) => { try { return localStorage.getItem(k) || def; } catch (e) { return def; } };
  const guardar = (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* sin almacenamiento: no pasa nada */ } };
  aplicarTema(guardado("sa-tema", "auto"));

  // ------------------------------------------------------------------ ayudantes

  function nodo(tag, cls, texto) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (texto !== undefined && texto !== null) e.textContent = texto;
    return e;
  }
  function boton(texto, cls, alPulsar, titulo) {
    const b = nodo("button", cls || "", texto);
    b.type = "button";
    if (titulo) b.title = titulo;
    if (alPulsar) b.addEventListener("click", alPulsar);
    return b;
  }
  const dormir = (ms) => new Promise((r) => setTimeout(r, ms));
  const miles = (n) => String(Math.round(Number(n) || 0)).replace(/\B(?=(\d{3})+(?!\d))/g, ".");      // 1500 → «1.500»
  const decimal = (n) => (Number(n) || 0).toFixed(1).replace(".", ",");
  const plural = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`;
  const recorta = (t, n) => (t && t.length > n ? t.slice(0, n - 1) + "…" : t || "");
  const NOMBRE = { nvidia: "NVIDIA", gemini: "Gemini", local: "IA integrada" };
  const NOMBRE_LARGO = { nvidia: "NVIDIA (Nemotron)", gemini: "Google (Gemini)", local: "la IA integrada" };

  // >>> IA integrada: qué se ve en cada estado
  // Funciones puras (ni página ni red): reciben el estado de /api/asistente/ia_local (`il`), el servicio «local» de
  // /api/asistente/estado (`serv`) y lo que pasa en la página (`ui`: pidiendo, probando, armado, aviso) y dicen qué textos y
  // botones van. Así la tarjeta de Ajustes y la del primer uso salen de la misma pieza y no pueden decir cosas distintas;
  // tests_web_asistente las prueba solas con node. Los textos de cada fase los manda el servidor: aquí no se inventan.
  const FRASE_LOCAL = "Una IA que vive en tu PC: sin clave, sin cuenta y sin que nada salga de él.";
  // honradez (contrato §11): es un modelo pequeño. Va en la tarjeta mientras se puede instalar o está instalada
  const HONRADEZ_LOCAL = "Es más sencilla que las de clave: revisa lo que escribe.";
  const PROBANDO_LOCAL = "Probando… la primera vez puede tardar un par de minutos";
  const FINALES_LOCAL = ["nada", "lista", "error"];
  const DONDE_LOCAL = { grafica: "en la gráfica", procesador: "en el procesador" };
  // ¿sigue la instalación (o el quitar)? Solo «nada», «lista» y «error» paran el sondeo: una fase que la página no conozca
  // cuenta como «en marcha» (mejor preguntar de más que dejar la barra quieta)
  const enCursoLocal = (il) => !!(il && il.fase && !FINALES_LOCAL.includes(il.fase));
  // ¿se le puede ofrecer la IA integrada a este PC? (ya instalada, instalándose o con un plan apto)
  const puedeLocal = (il) => !!(il && il.fase) && (!!il.instalada || enCursoLocal(il) || (il.plan || {}).apto === true);
  // megas → «5,6» (GB de 1.000 MB, como los cuenta ia_local.py); nadie escribe un tamaño a mano en la página
  const gbLocal = (mb) => (Math.round((Number(mb) || 0) / 100) / 10).toFixed(1).replace(".", ",");
  // lo que dice «Probar» al acabar
  const resultadoProbarLocal = (r) => (r && r.ok ? `✓ Funciona · ${Math.max(1, Math.round(Number(r.segundos) || 0))} s`
    : "⚠ " + ((r && r.por_que) || "No contesta."));
  // la insignia de cada respuesta la pone el servidor; si la de la IA integrada llegara con el nombre interno del modelo,
  // dice «IA integrada» igual
  function etiquetaMotor(motor, servicio) {
    const m = String(motor || "");
    if (/^IA integrada/.test(m)) return m;
    return servicio === "local" || /nemotron-3\.5-bolt/i.test(m) ? "IA integrada · Nemotron 3.5 Bolt" : m;
  }
  function vistaLocal(il, serv, ui) {
    const s = serv || {};
    const u = ui || {};
    const plan = (il && il.plan) || {};
    const v = { caso: "", estado: "", tono: "", frase: false, equipo: "", texto: "", textoMal: false, nota: "", barra: null,
      instalar: null, cancelar: null, usar: null, probar: null, quitar: null, sondear: false, anuncio: "" };
    if (!il || !il.fase) return v;          // servidor sin IA integrada: la tarjeta no se pinta
    const apta = plan.apto === true;
    const ocupa = `Ocupará unos ${gbLocal(plan.ocupa_mb)} GB en el disco.`;
    if (enCursoLocal(il)) {
      const fase = il.fase;
      v.caso = fase === "quitando" ? "quitando" : "instalando";
      v.estado = fase === "quitando" ? "Quitando…" : fase === "cancelando" ? "Cancelando…" : "Instalando…";
      v.texto = il.texto || "";
      const total = Number(il.total_mb) || 0;          // sin total (preparando, arrancando): barra sin porcentaje
      v.barra = total > 0 ? { valor: Math.min(Math.max(Number(il.hecho_mb) || 0, 0), total), max: total } : { valor: null, max: 0 };
      if (fase !== "quitando" && fase !== "cancelando") v.cancelar = { activo: !u.pidiendo };
      v.sondear = true;
    } else if (il.instalada) {
      v.caso = "instalada";
      v.estado = `Instalada · ${il.modelo || "Nemotron 3.5 Bolt"} · ${DONDE_LOCAL[il.donde] || DONDE_LOCAL.procesador}`;
      v.tono = s.usar && s.listo ? "bien" : s.usar && s.por_que ? "mal" : "";
      if (il.fase === "error" && il.error) { v.texto = il.error; v.textoMal = true; }
      else if (s.usar && !s.listo && s.por_que) v.texto = s.por_que;
      v.nota = HONRADEZ_LOCAL;
      v.usar = { marcado: !!s.usar, activo: !u.pidiendo };
      v.probar = { texto: "Probar", activo: !u.probando && !u.pidiendo };
      v.quitar = { texto: u.armado ? "¿Seguro? Pulsa otra vez" : `Quitar (libera ${gbLocal(il.ocupa_mb)} GB)`, armado: !!u.armado,
        activo: !u.pidiendo && !u.probando };
    } else if (il.fase === "error") {
      v.caso = "error";
      v.estado = "Sin instalar";
      v.tono = "mal";
      v.frase = true;
      v.texto = il.error || il.texto || "No se ha podido instalar.";
      v.textoMal = true;
      v.instalar = !apta && u.primerUso ? null : { texto: "Instalar", activo: apta && !u.pidiendo };
      if (apta) v.nota = ocupa + " " + HONRADEZ_LOCAL;
    } else {
      const medias = !!il.texto;          // «Instalación a medias: pulsa Instalar para seguir.»
      v.caso = !apta ? "no_apta" : medias ? "a_medias" : "sin_instalar";
      v.estado = !apta ? "No se puede en este PC" : medias ? "A medias" : "Sin instalar";
      v.tono = apta ? "" : "mal";
      v.frase = true;
      v.equipo = apta ? plan.aviso || "" : plan.motivo || "";
      v.texto = il.texto || "";
      // (en el primer uso, un PC que no la admite no ve un botón que no se puede pulsar; en Ajustes sí, desactivado)
      v.instalar = !apta && u.primerUso ? null
        : { texto: medias ? "Seguir instalando" : `Instalar (baja ${gbLocal(plan.baja_mb)} GB)`, activo: apta && !u.pidiendo };
      if (apta) v.nota = ocupa + " " + HONRADEZ_LOCAL;
    }
    // la frase de un fallo al pedir (409: «frase llana») se enseña tal cual mientras la fase siga siendo la misma
    if (u.aviso && u.aviso.texto && u.aviso.fase === il.fase) { v.texto = u.aviso.texto; v.textoMal = true; }
    // lo que oye quien usa un lector de pantalla: el progreso cambia cada segundo («1.500 de 3.900 MB») y no se anuncia;
    // solo se dice la fase (sin los megas) y los fallos
    v.anuncio = v.textoMal ? v.texto : enCursoLocal(il) ? String(il.texto || "").replace(/:\s*[\d.,]+ de [\d.,]+ MB\s*$/, "") : "";
    return v;
  }
  // <<< IA integrada

  const SIN_APP = "La aplicación no contesta. Prueba otra vez en un momento.";
  async function pedir(ruta, cuerpo) {
    const opt = { headers: { "X-Token": TOKEN } };
    if (cuerpo !== undefined) {
      opt.method = "POST";
      opt.body = JSON.stringify(cuerpo);
      opt.headers["Content-Type"] = "application/json";
    }
    let r;
    try { r = await fetch(ruta, opt); }
    catch (err) {          // la app no contesta (cerrada o parada): el navegador dice «Failed to fetch», en inglés y sin sentido
      const e = new Error(SIN_APP);
      e.sinApp = true;
      throw e;
    }
    if (r.status === 403) { location.reload(); throw new Error("Recargando…"); }
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { const e = new Error(d.error || "Algo ha fallado."); e.status = r.status; throw e; }
    return d;
  }

  // las imágenes del servidor piden el testigo en la cabecera: se bajan con fetch y se enseñan como blob
  const blobs = new Map();
  function imagen(ruta, alt, cls) {
    const img = nodo("img", cls || "");
    img.alt = alt || "";
    img.decoding = "async";
    const ya = blobs.get(ruta);
    if (ya) { img.src = ya; return img; }
    fetch(ruta, { headers: { "X-Token": TOKEN } })
      .then((r) => (r.ok ? r.blob() : Promise.reject(new Error(String(r.status)))))
      .then((b) => { const u = URL.createObjectURL(b); blobs.set(ruta, u); img.src = u; })
      .catch(() => { img.classList.add("rota"); img.alt = "No se ha podido cargar la imagen."; });
    return img;
  }
  const rutaAdjunto = (id) => `/api/asistente/adjunto?conv=${encodeURIComponent(S.conv || "")}&id=${encodeURIComponent(id)}`;

  async function copiar(texto, b, normal) {
    try { await navigator.clipboard.writeText(texto); }
    catch (e) {      // sin permiso del portapapeles (algunas ventanas): el camino viejo
      const t = nodo("textarea");
      t.value = texto;
      document.body.append(t);
      t.select();
      document.execCommand("copy");
      t.remove();
    }
    if (b) {
      b.textContent = "Copiado ✓";
      b.classList.add("copiado");          // (solo para el aspecto: asistente.css lo hace brillar un momento)
      setTimeout(() => { b.textContent = normal; b.classList.remove("copiado"); }, 1500);
    }
  }

  // ------------------------------------------------------------------ estado de la página

  const S = {
    conv: null,            // conversación abierta (null = una nueva que aún no existe en el disco)
    titulo: "",
    modo: guardado("sa-modo", "preguntar") === "hacer" ? "hacer" : "preguntar",
    ocupada: false,        // hay un turno en marcha en esta conversación
    seq: 0,                // último evento visto (se reanuda desde aquí si se corta la conexión)
    vista: 0,              // cambia al abrir otra conversación: lo que llegue tarde de la anterior se tira
    nodos: new Map(),      // id de evento → {ev, el}
    textos: new Map(),     // id de respuesta → texto que va saliendo
    adjuntos: [],          // los del cuadro, antes de enviar
    estado: null,          // GET /api/asistente/estado
    plan: null, practica: null, codigo: null, final: null,
    cuentaSola: null,      // conversación con una cuenta atrás que va sola (para pararla si abre el código en Código)
    ultimoAlumno: null,
    run: null,             // la última respuesta de /api/run mientras trabajamos
    pidEnviado: null,
    auto: { cambiado: false, anulado: false },
    trabajoPlegado: matchMedia("(max-width: 1099px)").matches,
    enviando: false,       // entre pulsar Enviar y que el servidor lo acepte (no se envía dos veces)
    ultimaTarea: null,     // la tarea guardada de la conversación (la última): solo esa se puede reintentar (A4)
    esperando: null,       // {objetivo} si la tarea espera una respuesta o un cambio del alumno (tira «Sigues con:», A5)
    objetivos: new Map(),  // tarea → su objetivo, apuntado la primera vez que se sabe (para la tira «Sigues con:»)
    finEn: 0,              // cuándo acabó el último turno visto (performance.now()): un estado pedido antes ya no vale
    pcUsando: false,       // la franja «El Asistente está usando tu ordenador · Parar» está encendida (desde pcDesde)
    pcDesde: 0,
    pcIdioma: "es",        // el de la última tarjeta del ordenador (lo dicen sus botones): franja y panel van en ese
    pcLista: [],           // el panel «En tu ordenador»: lo hecho en la última tarea de esta conversación (/pc/diario)
  };
  // la IA integrada: lo que pasa en la página mientras llega el servidor (botones que no se pulsan dos veces, «Quitar» en
  // dos clics, la frase de un fallo al pedir) y la tarjeta del primer uso, si está pintada
  // (ilVisto / servVisto: lo último que se supo de la IA integrada y de su servicio «local»; RONDA 2, H.2)
  const L = { pidiendo: false, probando: false, armado: null, aviso: null, avisoT: null, ilVisto: null, servVisto: null };
  let piezasPrimerUso = null;
  // solo para el aspecto: el último estado visto de cada paso del plan y de los apartados (lo usa recien())
  const vistos = new Map();

  // ------------------------------------------------------------------ pestañas y teclado

  function pestana(cual) {
    const asis = cual !== "codigo";
    $("tab-asistente").hidden = !asis;
    $("tab-codigo").hidden = asis;
    $("t-asistente").setAttribute("aria-selected", String(asis));
    $("t-codigo").setAttribute("aria-selected", String(!asis));
    guardar("sa-pestana", asis ? "asistente" : "codigo");
    if (asis) setTimeout(() => { if (!document.querySelector("dialog[open]")) $("a-texto").focus(); }, 0);
  }
  $("t-asistente").addEventListener("click", () => pestana("asistente"));
  $("t-codigo").addEventListener("click", () => pestana("codigo"));

  // llevar una práctica a la pestaña Código (la abre app.js)
  function abrirEnCodigo(docId) {
    // si la cuenta atrás iba sola, que espere a «Empezar»: el alumno quiere mirar el código antes
    if (S.cuentaSola && S.cuentaSola === S.conv) {
      pedir("/api/asistente/cuenta", { conv: S.conv, accion: "esperar" }).catch(() => {});
      S.cuentaSola = null;
    }
    pestana("codigo");
    if (typeof openDoc === "function" && docId) openDoc(docId).catch(() => {});      // eslint-disable-line no-undef
    if (typeof refreshList === "function") refreshList().catch(() => {});           // eslint-disable-line no-undef
  }

  document.addEventListener("keydown", (e) => {
    if (e.altKey && !e.ctrlKey && !e.metaKey && (e.key === "1" || e.key === "2")) {
      e.preventDefault();
      pestana(e.key === "1" ? "asistente" : "codigo");
      return;
    }
    if (e.key === "Escape" && !document.querySelector("dialog[open]") && !$("tab-asistente").hidden) {
      if (document.activeElement && document.activeElement.classList.contains("a-renombrar")) return;
      if (S.ocupada) { e.preventDefault(); parar(); }
      else if ($("tab-asistente").classList.contains("cajon-abierto")) $("tab-asistente").classList.remove("cajon-abierto");
    }
  });

  // ------------------------------------------------------------------ barra de arriba y estado de los motores

  let ultimoEstado = 0;
  async function leerEstado() {
    const yo = ++ultimoEstado;
    const pedido = performance.now();
    let nuevo = null;
    try { nuevo = await pedir("/api/asistente/estado"); } catch (e) { nuevo = null; }
    // si mientras tanto se ha pedido otro, manda ese: una respuesta que llega tarde no pisa lo que se sabe ya
    if (yo !== ultimoEstado) return S.estado;
    S.estado = nuevo;
    pintarEstado();
    // la conversación abierta trabaja (desde otra pestaña o ventana) y esta no lo sabía: se pone a escuchar con su Parar.
    // Una respuesta pedida antes del último fin de turno ya no vale (contaría como «trabajando» lo que ya acabó)
    const e = S.estado;
    if (e && e.ocupado && e.ocupado.conv && e.ocupado.conv === S.conv && pedido > S.finEn) engancharse();
    // la franja del ordenador, al recargar a mitad de tarea (ocupado.pc) o si se ha quedado encendida sin turno: vale
    // cualquier conversación (es el ordenador el que se está usando, y «Parar» para el turno que sea)
    if (e && e.ocupado && e.ocupado.pc === true && pedido > S.finEn) ponerFranjaPC(true);
    else if (S.pcUsando && e && e.ocupado && !e.ocupado.conv && pedido > S.pcDesde) ponerFranjaPC(false);
    return S.estado;
  }

  // la conversación abierta está trabajando sin que esta página lo haya pedido: botón Parar y sus eventos
  function engancharse() {
    if (!S.conv || S.ocupada || S.enviando) return;
    S.ocupada = true;
    S.esperando = null;
    botones();
    companero("piensa");
    escuchar();
    vigilar();
  }

  // al volver a esta pestaña (o cada rato, si se ve), lo que haya pasado en la conversación mientras tanto: puede que se
  // haya hablado en ella desde otra pestaña. Los eventos se piden desde el último visto (S.seq)
  function ponerseAlDia() {
    if (!S.conv || S.ocupada || S.enviando || document.visibilityState === "hidden") return;
    if (S.estado) escuchar();         // (si la app no contestó la última vez, primero el estado: una petición, no dos)
    leerEstado();
  }
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") ponerseAlDia(); });

  // ¿tiene clave alguno de los servicios de la nube? (la IA integrada no lleva clave: no cuenta)
  const hayClaveNube = (e) => ["gemini", "nvidia"].some((s) => e && e.servicios && e.servicios[s] && e.servicios[s].puesta);
  // el motor principal que de verdad vale. El servidor puede recordar como principal uno que ya no se puede usar: la IA
  // integrada, si se quitó, o una clave de la nube que se quitó cuando ahora solo contesta la IA integrada (que no lleva
  // clave). Entonces el principal es el que contesta ahora (o, sin ninguno, el primero que tenga algo puesto); ni la
  // pastilla dice «de reserva» ni Ajustes enseña como principal uno que no tiene nada
  function preferidoReal(e) {
    const sv = (e && e.servicios) || {};
    const guardado = e && e.preferido;
    const usable = (s) => !!(sv[s] && sv[s].puesta);
    if (!guardado) return "nvidia";
    if (usable(guardado) || (guardado !== "local" && e.en_uso !== "local")) return guardado;
    return e.en_uso || ["nvidia", "gemini", "local"].find(usable) || guardado;
  }

  function pintarEstado() {
    const e = S.estado;
    const chip = $("motorchip");
    const nombre = chip.querySelector(".nombre");
    chip.classList.remove("ok", "reserva", "sin");
    if (!e) {
      nombre.textContent = "Sin conexión";
      chip.classList.add("sin");
      $("usochip").textContent = "";
      return;
    }
    if (e.hay_motor && e.en_uso) {
      const principal = preferidoReal(e);
      nombre.textContent = NOMBRE[e.en_uso] || e.en_uso;
      chip.classList.add(e.en_uso === principal ? "ok" : "reserva");
      chip.title = e.en_uso === principal ? `Contesta ${NOMBRE_LARGO[e.en_uso]}. Pulsa para abrir Ajustes.`
        : `El motor principal no está disponible: contesta ${NOMBRE_LARGO[e.en_uso]}, el de reserva.`;
    } else {
      nombre.textContent = "Sin motor";
      chip.classList.add("sin");
      const motivos = Object.values(e.servicios || {}).map((s) => s.por_que).filter(Boolean);
      chip.title = motivos.length ? "Ahora no contesta ningún motor: " + motivos.join("; ") : "No hay ningún motor de IA puesto.";
    }
    // el contador de consultas es del cupo de las claves: sin ninguna clave (solo la IA integrada) no se mueve nunca
    const uso = hayClaveNube(e) ? e.uso || {} : {};
    $("usochip").textContent = uso.tope ? `${miles(uso.hoy)} / ${miles(uso.tope)} hoy` : "";
    $("aj-uso").textContent = !hayClaveNube(e) ? "Aquí se cuentan las consultas de las claves gratuitas. La IA integrada no gasta ninguna." :
      `Uso de hoy: ${miles(uso.hoy)} de ${miles(uso.tope || 1500)} consultas (compartido con el motor de prácticas). ` +
      "Cada tarea dice al final cuántas ha gastado.";
    const roto = archivoRoto(e);
    pintarSinClaves(!!roto || !Object.values(e.servicios || {}).some((s) => s.puesta), roto);
    pintarLocales();
    if ($("ajustes").open) rellenarAjustes(false);
    pintarLista();
  }
  $("motorchip").addEventListener("click", () => abrirAjustes());
  $("btn-ajustes").addEventListener("click", () => abrirAjustes());

  // el archivo de claves está mal escrito (MOT-11): a quien tiene sus claves en un archivo estropeado no se le dice «no
  // tienes ninguna clave» ni se le pide otra (guardarla fallaría igual): se le dice lo que pasa. Lo marca `roto` en el
  // estado (acuerdo A↔D1); si no viene, se ve igual: ningún servicio con clave y los dos con el mismo motivo, que no es
  // «Sin clave.». Devuelve el texto del motivo, o "" si el archivo está bien
  const SIN_CLAVE = /^sin clave\.?$/i;
  function archivoRoto(e) {
    if (!e) return "";
    const servs = Object.values(e.servicios || {});
    const motivos = servs.map((s) => String((s && s.por_que) || "").trim());
    if (e.roto) return motivos.find((m) => m && !SIN_CLAVE.test(m)) || "No puedo leer el archivo de claves.";
    const raro = servs.length && !servs.some((s) => s && s.puesta) && !!motivos[0] && !SIN_CLAVE.test(motivos[0]) &&
      motivos.every((m) => m === motivos[0]);
    return raro ? motivos[0] : "";
  }

  // ------------------------------------------------------------------ sin claves: cómo sacar una gratis

  function pintarSinClaves(ver, roto) {
    const box = $("a-sinclaves");
    if (!ver) { box.hidden = true; box.replaceChildren(); delete box.dataset.tipo; piezasPrimerUso = null; actualizarVacio(); return; }
    // con un servidor que trae la IA integrada, la primera tarjeta es la suya (sin clave)
    const conLocal = !roto && !!(S.estado && S.estado.ia_local && S.estado.ia_local.fase);
    // y solo se ofrece (titular, texto y botón) si este PC la admite: en uno que no, la tarjeta dice por qué y nada más
    const ofreceLocal = conLocal && puedeLocal(S.estado.ia_local);
    const tipo = roto ? "roto" : !conLocal ? "guia" : ofreceLocal ? "guia-local" : "guia-local-no";
    // ya está: no se borra lo que el alumno esté pegando (sí si cambia de «sin claves» a «archivo estropeado» o al revés)
    if (!box.hidden && box.childElementCount && box.dataset.tipo === tipo && (!roto || box.dataset.motivo === roto)) return;
    box.hidden = false;
    box.dataset.tipo = tipo;
    piezasPrimerUso = null;
    if (roto) { pintarArchivoRoto(box, roto); return; }
    delete box.dataset.motivo;
    box.replaceChildren(
      nodo("h2", "", ofreceLocal ? "Para hablar conmigo necesitas un motor de IA" : "Para hablar conmigo necesitas una clave gratuita"),
      nodo("p", "a-sub", ofreceLocal ? "Instala la IA integrada, sin clave, o pon una clave gratuita de Google (Gemini) o de NVIDIA (Nemotron). "
        + "Las claves son gratis y sin tarjeta." : "Sirve la de Google (Gemini), la de NVIDIA (Nemotron) o las dos. Son gratis y sin tarjeta."));
    const cols = nodo("div", "a-sk-cols");
    if (conLocal) {
      piezasPrimerUso = tarjetaLocalPrimerUso();
      cols.append(piezasPrimerUso.raiz);
    }
    const pasos = {
      gemini: ["Abrir la página de Google", "Entra con tu cuenta de Google y crea una clave nueva.", "Cópiala y pégala aquí:"],
      nvidia: ["Abrir la página de NVIDIA", "Entra o crea una cuenta gratis y pide una clave para la API.",
        "Cópiala y pégala aquí:"],
    };
    for (const serv of ["gemini", "nvidia"]) {
      const col = nodo("section", "a-sk-serv");
      col.append(nodo("h3", "", NOMBRE_LARGO[serv]));
      const ol = nodo("ol", "a-sk-pasos");
      const li1 = nodo("li");
      li1.append(boton(pasos[serv][0], "a-enlace-boton", () => pedir("/api/asistente/abrir", { sitio: serv }).catch(() => {})));
      const li3 = nodo("li", "", pasos[serv][2]);
      const fila = nodo("div", "a-sk-fila");
      const inp = nodo("input");
      inp.type = "password";
      inp.autocomplete = "off";
      inp.spellcheck = false;
      inp.placeholder = serv === "nvidia" ? "nvapi-…" : "AIza…";
      inp.setAttribute("aria-label", "Clave de " + NOMBRE_LARGO[serv]);
      const res = nodo("div", "a-sk-res");
      res.setAttribute("role", "status");
      const probar = boton("Probar (gasta 1 consulta)", "", async () => {
        probar.disabled = true;
        res.textContent = "Probando…";
        res.className = "a-sk-res";
        try {
          const r = await pedir("/api/asistente/probar", { servicio: serv });
          res.textContent = r.ok ? `✓ Contesta en ${decimal(r.segundos)} s (${r.modelo})` : "⚠ " + (r.por_que || "No contesta.");
          res.classList.add(r.ok ? "bien" : "mal");
        } catch (e) { res.textContent = "⚠ " + e.message; res.classList.add("mal"); }
        probar.disabled = false;
      });
      probar.hidden = true;
      const guardarB = boton("Guardar clave", "primary", async () => {
        const clave = inp.value.trim();
        if (!clave) { inp.focus(); return; }
        guardarB.disabled = true;
        try {
          const r = await pedir("/api/asistente/claves", { servicio: serv, clave });
          if (!r.ok) {      // el servidor no la ha guardado: se enseña su aviso en rojo y se deja el campo como está
            res.textContent = "⚠ " + (r.aviso || "La clave no vale.");
            res.className = "a-sk-res mal";
            guardarB.disabled = false;
            return;
          }
          inp.value = "";
          const fin = r.estado && r.estado.servicios && r.estado.servicios[serv] ? r.estado.servicios[serv].final : "";
          res.textContent = `✓ Clave guardada${fin ? " (" + fin + ")" : ""}` + (r.aviso ? ". " + r.aviso : "");
          res.className = "a-sk-res bien";
          probar.hidden = false;
          if (r.estado) { S.estado = { ...(S.estado || {}), ...r.estado }; }
        } catch (e) { res.textContent = "⚠ " + e.message; res.className = "a-sk-res mal"; }
        guardarB.disabled = false;
      });
      inp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); guardarB.click(); } });
      fila.append(inp, guardarB);
      li3.append(fila);
      ol.append(li1, nodo("li", "", pasos[serv][1]), li3);
      const acciones = nodo("div", "a-sk-acciones");
      acciones.append(probar);
      col.append(ol, acciones, res);
      cols.append(col);
    }
    const listo = boton("Ya está: empezar a hablar", "a-sk-listo", async () => {
      const e = await leerEstado();
      if (e && !Object.values(e.servicios || {}).some((s) => s.puesta)) listo.textContent = "Aún no hay ninguna clave guardada";
    });
    box.append(cols, nodo("p", "a-sk-pie", ofreceLocal
      ? "La clave se guarda solo en este PC. Con la IA integrada, nada sale de él. Con una clave, lo que escribas se enviará a Google o a NVIDIA."
      : "La clave se guarda solo en este PC. Lo que escribas se enviará a Google o a NVIDIA con tu clave."), listo);
    if (piezasPrimerUso) pintarLocales();
    actualizarVacio();
  }

  // el archivo de claves no se puede leer: lo que dice el servidor y un botón para volver a mirar cuando se haya arreglado
  // (si se borra, sale la guía para poner las claves otra vez)
  function pintarArchivoRoto(box, motivo) {
    box.dataset.motivo = motivo;
    const res = nodo("div", "a-sk-res");
    res.setAttribute("role", "status");
    const mirar = boton("Volver a mirar", "a-sk-listo", async () => {
      mirar.disabled = true;
      const e = await leerEstado();
      mirar.disabled = false;
      if (archivoRoto(e)) { res.textContent = "⚠ Sigue igual: el archivo de claves aún no se puede leer."; res.className = "a-sk-res mal"; }
    });
    box.replaceChildren(nodo("h2", "", "No puedo leer tus claves"), nodo("p", "a-sub a-sk-roto", motivo), mirar, res);
    actualizarVacio();
  }

  // ------------------------------------------------------------------ lista de conversaciones

  let listaConvs;          // undefined hasta la primera respuesta: así no parpadea «Aún no hay conversaciones»
  async function refrescarLista() {
    try { listaConvs = await pedir("/api/asistente/conversaciones"); }
    catch (e) { listaConvs = null; }
    pintarLista();
  }

  function fechaCorta(iso) {
    const d = new Date(iso);
    if (isNaN(d)) return "";
    const hoy = new Date();
    const hh = String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
    if (d.toDateString() === hoy.toDateString()) return "hoy, " + hh;
    const ayer = new Date(hoy); ayer.setDate(hoy.getDate() - 1);
    if (d.toDateString() === ayer.toDateString()) return "ayer, " + hh;
    const MES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];
    return `${d.getDate()} ${MES[d.getMonth()]}` + (d.getFullYear() !== hoy.getFullYear() ? " " + d.getFullYear() : "");
  }

  function pintarLista() {
    const box = $("a-lista");
    if (box.querySelector(".a-renombrar")) return;       // no se repinta mientras el alumno escribe un nombre
    box.replaceChildren();
    if (listaConvs === undefined) return;
    if (listaConvs === null) { box.append(nodo("div", "a-lista-vacia", "No he podido leer las conversaciones.")); return; }
    const trabaja = S.estado && S.estado.ocupado ? S.estado.ocupado.conv : null;
    // una conversación sin ningún mensaje no se enseña: se crea al adjuntar un archivo, y si el alumno no llega a enviar
    // nada quedaba en la lista como «Conversación nueva» vacía (una más por cada intento)
    const convs = listaConvs.filter((c) => c.n !== 0 || c.id === trabaja);
    if (!convs.length) {
      const v = nodo("div", "a-lista-vacia", "Aún no hay conversaciones. Lo que hables aquí se guarda solo en este PC.");
      v.prepend(dormido);
      box.append(v);
      return;
    }
    for (const c of convs) {
      const item = nodo("div", "a-conv" + (c.id === S.conv ? " on" : ""));
      const abrir = boton("", "a-conv-abrir", () => { abrirConv(c.id); $("tab-asistente").classList.remove("cajon-abierto"); });
      const t = nodo("span", "a-conv-t", c.titulo || "Sin título");
      const f = nodo("span", "a-conv-f", (trabaja === c.id ? "trabajando · " : "") + fechaCorta(c.actualizada));
      if (trabaja === c.id) item.classList.add("trabaja");
      abrir.append(t, f);
      if (c.id === S.conv) abrir.setAttribute("aria-current", "true");
      const ren = boton("✎", "a-conv-accion", () => renombrar(item, c), "Cambiar el nombre");
      ren.setAttribute("aria-label", "Cambiar el nombre de «" + (c.titulo || "") + "»");
      const del = boton("✕", "a-conv-accion", () => borrarConv(c), "Borrar");
      del.setAttribute("aria-label", "Borrar «" + (c.titulo || "") + "»");
      item.append(abrir, ren, del);
      box.append(item);
    }
  }

  function renombrar(item, c) {
    const inp = nodo("input", "a-renombrar");
    inp.value = c.titulo || "";
    inp.maxLength = 80;
    inp.setAttribute("aria-label", "Nombre de la conversación");
    item.replaceChildren(inp);
    inp.focus();
    inp.select();
    let hecho = false;
    const acabar = async (guardarlo) => {
      if (hecho) return;
      hecho = true;
      const nuevo = inp.value.trim();
      if (guardarlo && nuevo && nuevo !== c.titulo) {
        try { await pedir("/api/asistente/renombrar", { id: c.id,
          titulo: nuevo }); c.titulo = nuevo; if (c.id === S.conv) ponerTitulo(nuevo); }
        catch (e) { avisoLocal(e.message, "error"); }
      }
      inp.remove();
      pintarLista();
    };
    inp.addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); acabar(true); }
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); acabar(false); }
    });
    inp.addEventListener("blur", () => acabar(true));
  }

  // un diálogo propio (sin confirm() del navegador) para lo que no se puede deshacer
  function preguntarSiNo(titulo, texto, si, no) {
    return new Promise((resolver) => {
      const d = nodo("dialog", "a-dialogo");
      d.append(nodo("h2", "", titulo), nodo("p", "", texto));
      const fila = nodo("div", "a-dialogo-botones");
      const bNo = boton(no || "Cancelar", "", () => d.close("no"));
      const bSi = boton(si, "peligro", () => d.close("si"));
      fila.append(bNo, bSi);
      d.append(fila);
      d.addEventListener("close", () => { resolver(d.returnValue === "si"); d.remove(); });
      $("tab-asistente").append(d);
      d.showModal();
      bNo.focus();
    });
  }

  async function borrarConv(c) {
    if (!(await preguntarSiNo("¿Borrar esta conversación?", "No se puede deshacer.", "Borrar"))) return;
    try {
      await pedir("/api/asistente/borrar", { id: c.id });
      if (c.id === S.conv) vistaNueva();
      refrescarLista();
    } catch (e) { avisoLocal(e.message, "error"); }
  }

  $("a-nueva").addEventListener("click",
    () => { vistaNueva(); $("tab-asistente").classList.remove("cajon-abierto"); $("a-texto").focus(); });
  document.querySelector("#a-chat .a-cajon").addEventListener("click", () => $("tab-asistente").classList.toggle("cajon-abierto"));
  $("a-convs").addEventListener("click",
    (e) => { if (e.target === $("a-convs")) $("tab-asistente").classList.remove("cajon-abierto"); });

  function ponerTitulo(t) {
    S.titulo = t || "";
    document.querySelector("#a-chat .a-titulo").textContent = S.titulo;
  }

  // ------------------------------------------------------------------ abrir una conversación

  function limpiarVista() {
    S.vista++;
    dejarDeEscuchar();
    S.nodos.clear();
    S.textos.clear();
    S.plan = S.practica = S.codigo = S.final = S.ultimoAlumno = null;
    S.run = null;
    S.ocupada = false;
    S.seq = 0;
    S.ultimaTarea = S.esperando = null;
    S.objetivos.clear();
    vistos.clear();
    S.pcLista = [];
    S.pcIdioma = "es";             // (el idioma de la franja y del panel no se arrastra de otra conversación)
    diarioPC.n++;                  // (un diario de la conversación de antes que llegue tarde ya no se pinta)
    $("a-pc-lista").replaceChildren();
    $("a-pc-res").textContent = "";
    pintarSigues();
    hilo().replaceChildren();
    quitarPensando();
    pintarTrabajo();
    // la tarjeta del motor se quita (su copia del chat ya se ha ido con el hilo): si sigue en pie, el próximo sondeo de
    // /api/run la vuelve a pintar entera, con la pose que toca
    pintarTarjetaMotor(null);
    companero("reposo");
  }
  const hilo = () => document.querySelector("#a-mensajes .a-hilo");

  function vistaNueva() {
    limpiarVista();
    S.conv = null;
    guardar("sa-conv", "");
    ponerTitulo("");
    botones();
    actualizarVacio();
    pintarLista();
  }

  async function abrirConv(id) {
    const vista = ++S.vista;
    let r;
    try { r = await pedir(`/api/asistente/conversacion?id=${encodeURIComponent(id)}`); }
    catch (e) {
      if (vista !== S.vista) return;
      if (e.status === 404 || e.status === 400) { vistaNueva(); return; }
      avisoLocal("No he podido abrir la conversación: " + e.message, "error");
      return;
    }
    if (vista !== S.vista) return;
    limpiarVista();
    S.conv = id;
    guardar("sa-conv", id);
    const conv = r.conv || {};
    ponerTitulo(conv.titulo || "");
    for (const ev of conv.mensajes || []) pintarEvento(ev, false);
    S.seq = Math.max(S.seq, Number(r.seq) || 0);
    const tarea = conv.tarea && typeof conv.tarea === "object" ? conv.tarea : null;
    if (tarea && tarea.id && tarea.id !== S.ultimaTarea) { S.ultimaTarea = tarea.id; marcarReintentos(); }
    S.esperando = tarea && ESPERA.has(tarea.estado) ? { objetivo: objetivoDe(tarea.id, tarea.objetivo || tarea.peticion),
      tarea: tarea.id, estado: tarea.estado } : null;
    if (r.parcial && r.parcial.id) {
      S.textos.set(r.parcial.id, r.parcial.texto || "");
      pintarRespuestaViva(r.parcial.id);
    }
    S.ocupada = !!r.ocupada;
    botones();
    actualizarVacio();
    pintarLista();
    irAlFinal(true);
    if (S.ocupada) escuchar();
    vigilar();
    pedirDiarioPC();
  }

  // ------------------------------------------------------------------ eventos (NDJSON por fetch, con reanudación)

  let escucha = { vista: -1, ctrl: null };
  function dejarDeEscuchar() {
    if (escucha.ctrl) escucha.ctrl.abort();
    escucha = { vista: -1, ctrl: null };
  }
  async function escuchar() {
    if (escucha.vista === S.vista) return;          // ya hay un bucle para esta conversación
    dejarDeEscuchar();
    const vista = S.vista, conv = S.conv;
    const ctrl = new AbortController();
    escucha = { vista, ctrl };
    let vacias = 0, cortes = 0, primerCorte = 0;
    try {
      while (vista === S.vista && conv) {
        let n = 0, fin = false;
        try {
          const r = await fetch(`/api/asistente/eventos?conv=${encodeURIComponent(conv)}&desde=${S.seq}`,
            { headers: { "X-Token": TOKEN }, signal: ctrl.signal });
          if (r.status === 403) { location.reload(); return; }
          if (!r.ok || !r.body) { const e = new Error("eventos " + r.status); e.status = r.status; throw e; }
          const lector = r.body.getReader();
          const dec = new TextDecoder();
          let buf = "";
          for (;;) {
            const { value, done } = await lector.read();
            if (vista !== S.vista) { lector.cancel().catch(() => {}); return; }
            if (done) break;
            buf += dec.decode(value, { stream: true });
            let k;
            while ((k = buf.indexOf("\n")) >= 0) {
              const linea = buf.slice(0, k).trim();
              buf = buf.slice(k + 1);
              if (!linea) continue;
              let ev;
              try { ev = JSON.parse(linea); } catch (e) { continue; }
              n++;
              if (ev.tipo === "fin_turno") fin = true;
              recibir(ev);
            }
          }
        } catch (e) {
          if (vista !== S.vista) return;
          // la conversación ya no existe (✕ desde otra pestaña, o la app la quitó al arrancar porque estaba vacía): no se
          // insiste ni una vez más
          if (e.status === 404) { conversacionPerdida(vista, conv); return; }
          // solo se estaba poniendo al día (no trabaja): se deja; lo intentará la próxima vez (al volver a la pestaña o
          // a los 20 s), sin bucle
          if (!S.ocupada) return;
          // trabajando y se ha cortado: se vuelve a pedir desde el último seq, cada vez más espaciado (1,5 s → 10 s); si
          // la app no contesta en un buen rato (se ha cerrado), se deja de esperar. Si vuelve, el estado de cada 20 s
          // engancha otra vez esta pestaña a su turno
          cortes++;
          if (!primerCorte) primerCorte = Date.now();
          if (Date.now() - primerCorte > SIN_APP_MS) { appPerdida(); return; }
          await dormir(Math.min(10000, 1500 * 2 ** (cortes - 1)));
          continue;
        }
        cortes = 0;
        primerCorte = 0;
        if (vista !== S.vista) return;
        if (fin && !S.ocupada) return;
        if (!n) {       // nada nuevo: ¿sigue trabajando?
          if (!S.ocupada) return;           // solo se estaba poniendo al día (ponerseAlDia): ya está
          vacias++;
          const c = await pedir(`/api/asistente/conversacion?id=${encodeURIComponent(conv)}`)
            .catch((e) => (e && e.status === 404 ? "perdida" : null));
          if (vista !== S.vista) return;
          if (c === "perdida") { conversacionPerdida(vista, conv); return; }
          if (c && !c.ocupada) { if (S.ocupada) { S.ocupada = false; botones(); } return; }
          await dormir(Math.min(3000, 400 * vacias));
        } else vacias = 0;
      }
    } finally {
      if (escucha.ctrl === ctrl) escucha = { vista: -1, ctrl: null };
    }
  }

  // la conversación abierta ya no existe en el disco (404): se confirma con una sola petición y, si es así, se pasa a una
  // conversación nueva y se dice por qué (lo que haya escrito el alumno en el cuadro se queda). Lo adjuntado iba dentro
  // de ella: hay que volver a adjuntarlo
  async function conversacionPerdida(vista, conv) {
    const sigue = await pedir(`/api/asistente/conversacion?id=${encodeURIComponent(conv)}`)
      .then(() => true, (e) => (e && (e.status === 404 || e.status === 400) ? false : null));
    if (vista !== S.vista || S.conv !== conv) return;
    if (sigue !== false) { if (S.ocupada) { S.ocupada = false; botones(); } return; }      // (existe, o no se sabe: sin bucle)
    const adjuntos = S.adjuntos.length > 0;
    vistaNueva();
    S.adjuntos = [];
    pintarAdjuntos();
    refrescarLista();
    avisoEnvio("La conversación que tenías abierta ya no existe: se ha borrado (quizá desde otra ventana)." +
      (adjuntos ? " Vuelve a adjuntar los archivos." : ""), "info");
  }

  // trabajando, la app no contesta desde hace un buen rato (se ha cerrado): se deja de esperar y se dice
  const SIN_APP_MS = 60000;
  function appPerdida() {
    if (!S.ocupada) return;
    S.ocupada = false;
    ponerFranjaPC(false);
    botones();
    avisoEnvio("No consigo hablar con la app: puede que se haya cerrado. Si sigue abierta, recarga la página.", "error");
  }

  function recibir(ev) {
    if (typeof ev.seq === "number") {
      if (ev.seq <= S.seq && ev.tipo !== "recargar") return;       // ya visto
      S.seq = ev.seq;
    }
    if (ev.conv && S.conv && ev.conv !== S.conv) return;
    pintarEvento(ev, true);
  }

  // ------------------------------------------------------------------ personajes (solo para el aspecto: personajes.js)
  // El maquinista grande de la bienvenida (saluda al salir y al pasarle el ratón; su mirada sigue al puntero), el
  // compañero junto al cuadro de escribir (con su pose dice qué hace la conversación abierta: piensa, teclea, busca,
  // espera, no mira mientras escribes tu contraseña, celebra…; tras 2 minutos sin nada, se duerme) y el dormido de la
  // lista vacía. Cada uno se crea una sola vez; todo es aria-hidden y sin foco: lo que pasa ya lo dice el texto.
  const hola = Personaje.crear(112, "saluda");
  const dormido = Personaje.crear(48, "duerme");
  const comp = Personaje.crear(44, "reposo");
  let holaReloj = null, compBase = "reposo", compReloj = null, compAntesTarjeta = null;
  function saludar() {
    Personaje.poner(hola, "saluda");
    clearTimeout(holaReloj);
    holaReloj = setTimeout(() => Personaje.poner(hola, "reposo"), 2000);
  }
  function companero(pose, luego) {
    compBase = pose;
    Personaje.poner(comp, pose);
    clearTimeout(compReloj);
    if (luego) compReloj = setTimeout(() => companero("reposo"), luego);
    else if (pose === "reposo") compReloj = setTimeout(() => companero("duerme"), 120000);
  }
  // al acabar el turno: la pose del final se queda un rato y luego vuelve a reposo
  function companeroFin() {
    if (["hecho", "amedias", "parado"].includes(compBase)) companero(compBase, 6000); else companero("reposo");
  }
  const poseFinal = (estado) => estado === "hecho" ? "hecho" : ["parado", "tope"].includes(estado) ? "parado" : "amedias";
  // la pose del compañero que va con un evento en directo (null: se queda como está)
  function poseDe(ev) {
    switch (ev.tipo) {
      case "herramienta": return (ev.estado || "en_marcha") === "en_marcha" ? Personaje.estadoHerramienta(ev.texto)
        : S.ocupada ? "piensa" : "reposo";
      case "confirmar": return (ev.estado || "esperando") === "esperando" ? "espera" : "piensa";
      case "cuenta": return (ev.estado || "contando") === "contando" ? "espera" : "piensa";
      case "pregunta": return ev.estado === "esperando_respuesta" ? "espera" : null;
      case "final": return poseFinal(ev.estado || "hecho");
      case "error": return "parado";
      case "respuesta": return ["hecho", "amedias", "parado"].includes(compBase) ? null : "reposo";
      default: return null;
    }
  }
  // la tarjeta del motor pide iniciar sesión o la contraseña (lo escribe el alumno: el personaje se tapa los ojos)
  const esSesion = (p) => p.kind === "espera" && ((p.machines || []).some((x) => /inicies sesión|tu contraseña/.test(x.estado || ""))
    || /inicia(r)? sesión|contraseña/i.test(p.text || ""));
  function botTarjeta(m, pose) {
    m.classList.add("con-bot");
    const b = Personaje.crear(40, pose);
    b.classList.add("a-tc-bot");
    return b;
  }
  (() => {
    document.querySelector("#a-vacio .a-bot-hola").append(hola);
    $("a-vacio").prepend(Personaje.cosillas());
    document.querySelector("#a-composer .a-companero").append(comp);
    hola.addEventListener("mouseenter", () => { clearTimeout(holaReloj); Personaje.poner(hola, "saluda"); });
    hola.addEventListener("mouseleave", () => { clearTimeout(holaReloj); holaReloj = setTimeout(() => Personaje.poner(hola, "reposo"), 300); });
    comp.addEventListener("mouseenter", () => { if (compBase === "reposo" || compBase === "duerme") Personaje.poner(comp, "saluda"); });
    comp.addEventListener("mouseleave", () => Personaje.poner(comp, compBase));
    $("a-texto").addEventListener("input", () => { if (compBase === "reposo" || compBase === "duerme") companero("reposo"); });
    Personaje.seguirPuntero(hola, () => !$("a-vacio").hidden && !$("tab-asistente").hidden);
    saludar();
  })();

  // ------------------------------------------------------------------ pintar eventos

  let pensando = null, pensandoReloj = null;
  function ponerPensando(texto) {
    quitarPensando();
    pensando = nodo("div", "a-pensando");
    pensando.setAttribute("role", "status");
    const t = nodo("span", "", texto || "Pensando…");
    pensando.append(Personaje.crear(22, "piensa"), t);
    companero("piensa");
    hilo().append(pensando);
    pensandoReloj = setTimeout(() => { t.textContent = "Pensando… (los motores gratuitos a veces tardan)"; }, 8000);
    irAlFinal();
  }
  function quitarPensando() {
    clearTimeout(pensandoReloj);
    if (pensando) pensando.remove();
    pensando = null;
  }

  // dónde va un evento: si ya hay uno con su id, lo sustituye en su sitio; si no, al final (antes de «Pensando…»)
  function colocar(ev, el, vivo) {
    const viejo = ev.id ? S.nodos.get(ev.id) : null;
    const cerca = estaCerca();
    if (viejo && viejo.el.isConnected) viejo.el.replaceWith(el);
    else {
      if (vivo) el.classList.add("a-entra");
      if (pensando) hilo().insertBefore(el, pensando); else hilo().append(el);
    }
    if (ev.id) S.nodos.set(ev.id, { ev, el });
    if (cerca) irAlFinal(); else if (vivo) $("a-irfinal").hidden = false;
  }

  const QUEDA_PENSANDO = new Set(["aviso", "motor", "espera", "alumno"]);

  function pintarEvento(ev, vivo) {
    if (!vivo && typeof ev.seq === "number") S.seq = Math.max(S.seq, ev.seq);
    switch (ev.tipo) {
      case "pensando": if (vivo) ponerPensando(ev.texto); return;
      case "trozo": quitarPensando(); trozo(ev); if (vivo && compBase === "piensa") companero("reposo"); return;
      case "fin_turno": quitarPensando(); finTurno(ev); companeroFin(); return;
      case "recargar": if (S.conv) abrirConv(S.conv); return;
      case "pc": if (vivo) eventoPC(ev); return;          // (la franja; sin id y no se guarda)
      default: break;
    }
    const pintor = PINTORES[ev.tipo];
    if (!pintor) return;
    if (vivo && !QUEDA_PENSANDO.has(ev.tipo)) quitarPensando();
    // la tarea más reciente de la conversación es la única que el servidor sabe reintentar (A4)
    const otraTarea = !!ev.tarea && ev.tarea !== S.ultimaTarea;
    if (otraTarea) S.ultimaTarea = ev.tarea;
    const el = pintor(ev, vivo);
    if (el) colocar(ev, el, vivo);
    if (vivo) { const pose = poseDe(ev); if (pose) companero(pose); }
    if (otraTarea) marcarReintentos();
    actualizarVacio();
  }

  function actualizarVacio() {
    const hayMensajes = hilo().childElementCount > 0;
    const antes = $("a-vacio").hidden;
    $("a-vacio").hidden = hayMensajes || !$("a-sinclaves").hidden;
    $("a-chat").classList.toggle("con-bienvenida", !$("a-vacio").hidden);
    if (antes && !$("a-vacio").hidden) saludar();
  }

  // -- alumno
  function pintaAlumno(ev) {
    S.ultimoAlumno = ev;
    const m = nodo("div", "a-msg a-alumno");
    if (ev.modo === "hacer") m.append(nodo("span", "a-etiqueta-modo", "Hacer"));
    const burbuja = nodo("div", "a-burbuja", ev.texto || "");
    m.append(burbuja);
    if ((ev.adjuntos || []).length) {
      const fila = nodo("div", "a-adj-fila");
      for (const a of ev.adjuntos) {
        const chip = nodo("span", "a-adj-chip enviado");
        if (a.clase === "imagen") chip.append(imagen(rutaAdjunto(a.id), a.nombre, "a-adj-mini"));
        chip.append(nodo("span", "a-adj-nombre", a.nombre || "adjunto"));
        fila.append(chip);
      }
      m.append(fila);
    }
    return m;
  }

  // -- respuestas (poco a poco y finales)
  function nodoRespuesta(id) {
    const m = nodo("div", "a-msg a-resp");
    m.dataset.id = id;
    const cuerpo = nodo("div", "a-md");
    const pie = nodo("div", "a-pie");
    m.append(cuerpo, pie);
    return m;
  }

  let costePintar = 0;        // lo que tardó el último repintado de una respuesta que va saliendo (ms)
  function pintarRespuestaViva(id) {
    const t0 = performance.now();
    let r = S.nodos.get(id);
    if (!r || !r.el.isConnected) {
      const el = nodoRespuesta(id);
      el.setAttribute("aria-busy", "true");
      el.classList.add("saliendo");
      colocar({ id }, el, true);
      r = S.nodos.get(id);
    }
    const cerca = estaCerca();
    r.el.querySelector(".a-md").replaceChildren(pintarMd(S.textos.get(id) || ""));
    if (cerca) irAlFinal();
    costePintar = performance.now() - t0;
  }

  const pendientes = new Set();
  let relojPintar = null;
  function trozo(ev) {
    if (!ev.id) return;
    const prev = S.nodos.get(ev.id);
    if (prev && prev.ev && prev.ev.tipo === "respuesta") return;        // la final ya ha llegado
    S.textos.set(ev.id, (S.textos.get(ev.id) || "") + (ev.texto || ""));
    if (!prev) pintarRespuestaViva(ev.id);
    pendientes.add(ev.id);
    // se repinta como mucho cada 50 ms (el texto sale fluido) y, si repintar una respuesta muy larga tarda, más espaciado:
    // la página nunca pasa más de una quinta parte del tiempo repintando
    if (!relojPintar) {
      relojPintar = setTimeout(() => {
        relojPintar = null;
        for (const id of pendientes) pintarRespuestaViva(id);
        pendientes.clear();
      }, Math.max(50, Math.min(2000, costePintar * 4)));
    }
  }

  function pintaRespuesta(ev) {
    pendientes.delete(ev.id);
    S.textos.delete(ev.id);
    const m = nodoRespuesta(ev.id);
    if (String(ev.id || "").startsWith("resumen-")) m.classList.add("a-resumen");
    m.querySelector(".a-md").append(pintarMd(ev.texto || ""));
    const pie = m.querySelector(".a-pie");
    if (ev.cortada) pie.append(nodo("span", "a-cortada", "La respuesta se ha cortado."));
    if (ev.motor) pie.append(nodo("span", "a-motor", etiquetaMotor(ev.motor, ev.servicio)));
    // lo copiado lleva lo mismo que se ve: sin los caracteres invisibles o de dirección que quitan los bloques de código
    const cp = boton("Copiar respuesta", "a-mini", () => copiar(MD.sinInvisibles(ev.texto || ""), cp, "Copiar respuesta"));   // eslint-disable-line no-undef
    pie.append(cp);
    if (ev.chip_hacer) {
      const pregunta = S.ultimoAlumno ? S.ultimoAlumno.texto : "";
      const chip = nodo("div", "a-chip-hacer");
      // con otra tarea esperando al alumno, un mensaje en «Hacer» sería la respuesta a ESA tarea (A5): no se manda, se dice
      chip.append(nodo("span", "", "¿Lo hago en tu máquina?"),
        boton("Hacer", "a-chip-boton", () => {
          if (!pregunta || S.ocupada) return;
          if (S.esperando) { avisoEnvio(TEXTO_OTRA_ESPERA, "info"); return; }
          ponerModo("hacer");
          enviar(pregunta, "hacer");
        }));
      m.append(chip);
    }
    return m;
  }

  // -- avisos
  const ICONO = { info: "i", ok: "✓", warn: "!", error: "✕" };
  function pintaAviso(ev) {
    const nivel = ev.nivel || "info";
    const m = nodo("div", "a-aviso n-" + nivel);
    m.setAttribute("role", "status");
    m.append(nodo("span", "a-aviso-ico", ICONO[nivel] || "i"), nodo("span", "", ev.texto || ""));
    return m;
  }
  function pintaMotor(ev) {
    const m = nodo("div", "a-aviso n-info a-cambio");
    m.setAttribute("role", "status");
    m.append(nodo("span", "a-aviso-ico", "⇄"), nodo("span", "", ev.texto || ""));
    return m;
  }
  function pintaEspera(ev) {
    const m = nodo("div", "a-aviso n-warn a-espera" + (ev.estado === "hecha" ? " hecha" : ""));
    m.setAttribute("role", "status");
    m.append(nodo("span", "a-aviso-ico", "…"), nodo("span", "", ev.texto || ""));
    if (ev.estado !== "hecha" && ev.segundos) {
      const barra = nodo("span", "a-espera-barra");
      const dentro = nodo("span");
      const pasados = Math.max(0, (Date.now() - Date.parse(ev.t || "")) / 1000) || 0;
      dentro.style.animationDuration = Math.max(1, ev.segundos - pasados) + "s";
      barra.append(dentro);
      m.append(barra);
    }
    return m;
  }
  const hayClave = () => !!(S.estado && Object.values(S.estado.servicios || {}).some((s) => s.puesta));
  function pintaError(ev, vivo) {
    const m = nodo("div", "a-error");
    m.setAttribute("role", "alert");
    m.append(nodo("span", "a-aviso-ico", "!"), nodo("span", "a-error-t", ev.texto || "Algo ha fallado."));
    if (ev.reintentable && (S.ultimoAlumno || ev.reenviar)) {
      const ult = S.ultimoAlumno || {};
      // con `reenviar` (el error de una tarea) se repite la petición de la tarea, no la respuesta a su pregunta
      const mismo = !ev.reenviar || ev.reenviar === ult.texto;
      m.append(boton("Volver a intentarlo", "", () => {
        if (S.ocupada) return;
        if (mismo) enviar(ult.texto || "", ult.modo || S.modo, (ult.adjuntos || []).map((a) => a.id));
        else enviar(ev.reenviar, "hacer", ev.reenviar_adjuntos || []);
      }));
    }
    // el texto de estos errores manda a Ajustes (poner una clave, instalar la IA integrada o encenderla): el botón, a ellos.
    // «Ajustes» y no «Poner una clave»: lo que se ofrece son dos salidas, no una
    if (ev.sin_claves || /\bAjustes\b/.test(ev.texto || "")) m.append(boton("Abrir Ajustes", "", () => abrirAjustes()));
    if (ev.sin_claves) {
      // la guía para sacar una clave sale solo si el error llega ahora y de verdad no hay ninguna puesta: al pintar el
      // historial (o si ya se ha puesto una), basta el botón. Si no se sabe aún, lo dirá el estado
      if (vivo) { if (S.estado && !hayClave()) pintarSinClaves(true, archivoRoto(S.estado)); else leerEstado(); }
    }
    return m;
  }

  // -- pregunta del Asistente (una, con opciones)
  function pintaPregunta(ev) {
    const m = nodo("div", "a-tarjeta-chat a-pregunta");
    m.setAttribute("role", "group");
    m.append(nodo("div", "a-tc-titulo", ev.pregunta || ""));
    const fila = nodo("div", "a-tc-botones");
    const contestada = ev.contestada !== null && ev.contestada !== undefined;
    // la respuesta es de la tarea: va SIEMPRE en «Hacer», esté como esté el cuadro. En «Preguntar» el servidor la tomaría
    // por una pregunta suelta y la tarea seguiría esperando (A5). Si no llega a salir (otro turno en marcha, el aviso de
    // contraseña o de clave, un fallo), los botones vuelven a funcionar: la pregunta sigue sin contestar
    const responder = async (t, inp) => {
      if (!t || S.ocupada || S.enviando) return;
      const controles = [...m.querySelectorAll("button, input")];
      controles.forEach((b) => { b.disabled = true; });
      const quitarClave = inp ? (clave) => { inp.value = inp.value.split(clave).join("").replace(/[ \t]{2,}/g, " ").trim(); } : null;
      const ido = await enviar(t, "hacer", undefined, false, quitarClave);
      if (!ido && m.isConnected) controles.forEach((b) => { b.disabled = false; });
    };
    for (const o of ev.opciones || []) {
      const b = boton(o, contestada && ev.contestada === o ? "elegida" : "", () => responder(o));
      b.disabled = contestada;
      fila.append(b);
    }
    m.append(fila);
    if (contestada) {
      if (!(ev.opciones || []).includes(ev.contestada)) m.append(nodo("div", "a-tc-sub", "Respuesta: " + ev.contestada));
    } else {
      const otra = boton("Otra respuesta", "a-mini", () => {
        otra.remove();
        const f = nodo("div", "a-tc-otra");
        const inp = nodo("input");
        inp.placeholder = "Escribe tu respuesta";
        inp.setAttribute("aria-label", "Otra respuesta");
        const ok = boton("Enviar", "primary", () => responder(inp.value.trim(), inp));
        inp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); ok.click(); } });
        f.append(inp, ok);
        m.append(f);
        inp.focus();
      });
      fila.append(otra);
    }
    return m;
  }

  // -- plan
  const SIMBOLO = { pendiente: "○", en_marcha: "◐", hecho: "✓", fallo: "✕", ok: "✓", duda: "?" };
  // solo para el aspecto: un paso que estaba en marcha y acaba de pasar a «hecho» (según `vistos`) lleva data-recien y
  // asistente.css dibuja su marca una vez; al repintar sin cambios ya no la lleva (ni al abrir una conversación)
  function recien(clave, estado) {
    if (!clave) return false;
    const antes = vistos.get(clave);
    vistos.set(clave, estado);
    return antes === "en_marcha" && (estado === "hecho" || estado === "ok");
  }
  function listaPlan(pasos, clave) {
    const ol = nodo("ol", "a-pasos");
    (pasos || []).forEach((p, i) => {
      const li = nodo("li", "e-" + (p.estado || "pendiente"));
      if (recien(clave && clave + "|" + i, p.estado || "pendiente")) li.dataset.recien = "";
      li.append(nodo("span", "a-sym", SIMBOLO[p.estado] || "○"), nodo("span", "a-paso-t", p.texto || ""));
      ol.append(li);
    });
    return ol;
  }
  function pintaPlan(ev) {
    S.plan = ev;
    const m = nodo("div", "a-tarjeta-chat a-plan-chat");
    const cab = nodo("div", "a-tc-cab");
    cab.append(nodo("span", "a-tc-rotulo", "Plan"), nodo("span", "a-tc-titulo", ev.objetivo || ""));
    m.append(cab, listaPlan(ev.pasos, "chat|" + (ev.tarea || ev.id || "")));
    pintarTrabajo();
    return m;
  }

  // -- cuenta atrás antes de tocar las máquinas
  function pintaCuenta(ev) {
    const m = nodo("div", "a-tarjeta-chat a-cuenta");
    m.setAttribute("role", "status");
    const estado = ev.estado || "contando";
    S.cuentaSola = estado === "contando" && ev.modo !== "clic" ? ev.conv || S.conv : null;
    if (estado !== "contando") {
      const txt = { empezada: "▸ Empezado.", parada: "■ Parado antes de empezar.",
        cambiar: "Dime qué quieres cambiar y lo rehago." }[estado] || "";
      m.classList.add("cerrada");
      m.append(nodo("div", "a-tc-sub", txt));
      if (estado === "cambiar") { $("a-texto").placeholder = "¿Qué quieres cambiar antes de empezar?"; }
      return m;
    }
    const titulo = nodo("div", "a-tc-titulo");
    m.append(titulo, botTarjeta(m, "espera"));
    const sub = [];
    if (ev.modo === "clic") {
      titulo.textContent = "Listo para empezar";
      sub.push({ modelo_rapido: "Lo ha escrito un motor pequeño: revísalo y pulsa Empezar.",
        editado: "Has abierto el código en la pestaña Código: pulsa Empezar cuando lo tengas listo.",
        ia_integrada: "La ha escrito la IA integrada: échale un vistazo antes de empezar.",
        ajuste: "Pulsa Empezar cuando quieras." }[ev.por_que_clic] || "Pulsa Empezar cuando quieras.");
    } else {
      // la cuenta la lleva el servidor; aquí solo se enseña, contando desde la hora del evento
      const fin = (Date.parse(ev.t || "") || Date.now()) + (Number(ev.segundos) || 5) * 1000;
      let puesta = false;
      const tic = () => {
        if (m.isConnected) puesta = true;
        else if (puesta) return;          // la tarjeta ya se ha sustituido por otra
        const quedan = Math.ceil((fin - Date.now()) / 1000);
        titulo.textContent = quedan > 0 ? `Empiezo en ${quedan}…` : "Empezando…";
        if (quedan > 0) setTimeout(tic, 250);
      };
      tic();
      // solo para el aspecto: una raya que se vacía en los segundos que quedan (la duración va en la raya de dentro)
      const quedan = (fin - Date.now()) / 1000;
      if (quedan > 0.3) {
        const raya = nodo("span", "a-cuenta-barra");
        raya.setAttribute("aria-hidden", "true");
        const dentro = nodo("span");
        dentro.style.animationDuration = quedan.toFixed(2) + "s";
        raya.append(dentro);
        m.append(raya);
      }
      if (ev.solo_lectura) sub.push("Solo voy a mirar: no cambio nada en la máquina.");
    }
    if (ev.pc) sub.push("Esta práctica usa Packet Tracer en este PC.");
    sub.forEach((t) => m.append(nodo("div", "a-tc-sub", t)));
    const fila = nodo("div", "a-tc-botones");
    const accion = (a) => async (e) => {
      fila.querySelectorAll("button").forEach((b) => { b.disabled = true; });
      try { await pedir("/api/asistente/cuenta", { conv: S.conv, accion: a }); }
      catch (err) { fila.querySelectorAll("button").forEach((b) => { b.disabled = false; }); avisoLocal(err.message, "error"); return; }
      // «Cambiar»: lo siguiente que escriba es el cambio, y eso solo le llega a la tarea en «Hacer» (en «Preguntar» sería
      // una pregunta suelta y la tarea seguiría esperando, A5)
      if (a === "cambiar") { ponerModo("hacer"); $("a-texto").placeholder = "¿Qué quieres cambiar antes de empezar?"; $("a-texto").focus(); }
      e.stopPropagation();
    };
    fila.append(boton(ev.modo === "clic" ? "Empezar" : "Empezar ya", "primary", accion("empezar")),
      boton("Parar", "", accion("parar")), boton("Cambiar", "", accion("cambiar")));
    m.append(fila);
    return m;
  }

  // -- permiso para algo arriesgado
  // (la tarjeta de VirtualBox, `ev.vbox`: en el idioma del alumno, `ev.idioma`; cada cambio dicho en llano y debajo, en
  // pequeño, la orden de VBoxManage que se mandará; la roja, `ev.rojo`, es la de lo que pierde datos y dice qué se pierde)
  const TEXTOS_VBOX = {
    es: { titulo: "¿Lo hago?", si: "Sí, hazlo", si_rojo: "Sí, hazlo igualmente", no: "No", pierde: "Se pierde: ",
          hecho: "✓ Has dado permiso.", no_dado: "✕ No has dado permiso: no he cambiado nada.",
          sin_respuesta: "⏱ No has contestado a tiempo: no he cambiado nada.",
          parada: "■ Parado antes de contestar: no he cambiado nada.", orden: "Orden de VirtualBox" },
    ca: { titulo: "Ho faig?", si: "Sí, fes-ho", si_rojo: "Sí, fes-ho igualment", no: "No", pierde: "Es perd: ",
          hecho: "✓ Has donat permís.", no_dado: "✕ No has donat permís: no he canviat res.",
          sin_respuesta: "⏱ No has contestat a temps: no he canviat res.",
          parada: "■ Aturat abans de contestar: no he canviat res.", orden: "Ordre de VirtualBox" },
    en: { titulo: "Shall I?", si: "Yes, do it", si_rojo: "Yes, do it anyway", no: "No", pierde: "You lose: ",
          hecho: "✓ You gave permission.", no_dado: "✕ You did not give permission: I changed nothing.",
          sin_respuesta: "⏱ You did not answer in time: I changed nothing.",
          parada: "■ Stopped before you answered: I changed nothing.", orden: "VirtualBox command" },
  };
  function pintaConfirmar(ev) {
    // (la tarjeta del ordenador de la persona trae `pc`, un objeto; la de Packet Tracer de la cuenta atrás es otra cosa)
    const pcTarjeta = tarjetaPCde(ev);
    if (pcTarjeta) return pintaTarjetaPC(ev, pcTarjeta);
    const vb = ev.vbox ? (TEXTOS_VBOX[ev.idioma] || TEXTOS_VBOX.es) : null;
    const m = nodo("div", "a-tarjeta-chat a-confirmar" + (vb ? " a-vbox" + (ev.rojo ? " a-vbox-rojo" : "") : ""));
    m.setAttribute("role", "alertdialog");
    m.append(nodo("div", "a-tc-titulo", ev.texto || (vb ? vb.titulo : "¿Lo hago?")));
    if ((ev.ordenes || []).length) {
      const ul = nodo("ul", "a-ordenes");
      for (const o of ev.ordenes) {
        const li = nodo("li");
        if (vb) {
          li.append(nodo("span", "a-vbox-frase", o.orden || ""));
          if (o.pierde) li.append(nodo("span", "a-vbox-pierde", vb.pierde + o.pierde));
          if (o.detalle) {
            const c = nodo("code", "a-vbox-orden", o.detalle);
            c.title = vb.orden;
            li.append(c);
          }
        } else {
          if (o.paso) li.append(nodo("span", "a-paso-n", "Paso " + o.paso));      // (una orden suelta no tiene paso)
          li.append(nodo("code", "", o.orden || ""), nodo("span", "a-motivo", o.motivo || ""));
        }
        ul.append(li);
      }
      m.append(ul);
    }
    const estado = ev.estado || "esperando";
    if (estado !== "esperando") {
      m.classList.add("cerrada");
      // sin contestar o con «Parar» no es un «No» (acuerdo del cierre, P4)
      const dicho = vb ? ({ si: vb.hecho, sin_respuesta: vb.sin_respuesta, parada: vb.parada }[estado] || vb.no_dado)
        : ({ si: "✓ Has dado permiso.", sin_respuesta: "⏱ No has contestado a tiempo: no lo he hecho.",
          parada: "■ Parado antes de contestar: no lo he hecho." }[estado] || "✕ No has dado permiso: busco otra forma.");
      m.append(nodo("div", "a-tc-sub", dicho));
      return m;
    }
    m.append(botTarjeta(m, "espera"));
    const fila = nodo("div", "a-tc-botones");
    const resp = (si) => async () => {
      fila.querySelectorAll("button").forEach((b) => { b.disabled = true; });
      try { await pedir("/api/asistente/confirmar", { conv: S.conv, si }); }
      catch (e) { fila.querySelectorAll("button").forEach((b) => { b.disabled = false; }); avisoLocal(e.message, "error"); }
    };
    if (vb) fila.append(boton(ev.rojo ? vb.si_rojo : vb.si, ev.rojo ? "peligro" : "primary", resp(true)), boton(vb.no, "", resp(false)));
    else fila.append(boton("Sí, hazlo", "peligro", resp(true)), boton("No", "", resp(false)));
    m.append(fila);
    return m;
  }

  // -- el Asistente en el ordenador de la persona (CONTRATO-PC2 §3.5, §4 y §6)
  // Las tarjetas (carpeta, aplicación, tanda, roja), la franja «está usando tu ordenador · Parar» y el panel «En tu
  // ordenador» con Deshacer. Los textos de la tarjeta (título, líneas, aviso, etiquetas de los botones) vienen del
  // servidor ya en el idioma de la persona y llevan nombres de archivo y direcciones: siempre con textContent y sin
  // cortar. Aquí solo van los textos de la página (estados cerrados, franja, panel), en los tres idiomas.
  const TEXTOS_PC = {
    es: { si: "✓ Hecho: sí", siempre: "✓ Hecho: siempre", no: "✕ Has dicho que no: no lo he hecho.",
          sin_respuesta: "⏱ No has contestado a tiempo: no lo he hecho.", parada: "■ Parado antes de contestar: no lo he hecho.",
          rotulo: { carpeta: "Carpeta", aplicacion: "Programa", tanda: "Cambios", roja: "Atención", vista: "Foto" },
          franja: "El Asistente está usando tu ordenador", parar: "Parar", panel: "En tu ordenador", deshacer: "Deshacer",
          deshecho: "Deshecho", deshaciendo: "Deshaciendo…", fila: "Deshacer: " },
    ca: { si: "✓ Fet: sí", siempre: "✓ Fet: sempre", no: "✕ Has dit que no: no ho he fet.",
          sin_respuesta: "⏱ No has contestat a temps: no ho he fet.", parada: "■ Aturat abans de contestar: no ho he fet.",
          rotulo: { carpeta: "Carpeta", aplicacion: "Programa", tanda: "Canvis", roja: "Atenció", vista: "Foto" },
          franja: "L'Assistent està fent servir el teu ordinador", parar: "Atura", panel: "Al teu ordinador", deshacer: "Desfés",
          deshecho: "Desfet", deshaciendo: "Desfent…", fila: "Desfés: " },
    en: { si: "✓ Done: yes", siempre: "✓ Done: always", no: "✕ You said no: I did not do it.",
          sin_respuesta: "⏱ You did not answer in time: I did not do it.", parada: "■ Stopped before you answered: I did not do it.",
          rotulo: { carpeta: "Folder", aplicacion: "App", tanda: "Changes", roja: "Careful", vista: "Photo" },
          franja: "The Assistant is using your computer", parar: "Stop", panel: "On your computer", deshacer: "Undo",
          deshecho: "Undone", deshaciendo: "Undoing…", fila: "Undo: " },
  };
  const CLASE_PC = { carpeta: "carpeta", "aplicación": "aplicacion", aplicacion: "aplicacion", tanda: "tanda", roja: "roja",
    vista: "vista" };
  const RESPUESTAS_PC = ["vez", "siempre", "no"];
  const CERRADAS_PC = ["si", "siempre", "no", "sin_respuesta", "parada"];
  // las etiquetas de los botones que pone el servidor dicen en qué idioma va la tarjeta (si el evento no lo dice)
  const ETIQUETAS_IDIOMA = { "Només aquesta vegada": "ca", "Sí, fes-ho": "ca", "Sempre": "ca", "Just this time": "en",
    "Yes, do it": "en", "Always": "en" };
  const esObjeto = (x) => !!x && typeof x === "object" && !Array.isArray(x);
  function idiomaPC(ev, pc) {
    const dicho = (ev && ev.idioma) || (pc && pc.idioma);
    if (TEXTOS_PC[dicho]) return dicho;
    for (const t of Object.values(esObjeto(pc && pc.etiquetas) ? pc.etiquetas : {})) if (ETIQUETAS_IDIOMA[t]) return ETIQUETAS_IDIOMA[t];
    return "es";
  }
  // la tarjeta de un evento «confirmar» del ordenador: la suya, o (si el evento que la cierra no la repite) la del mismo id
  function tarjetaPCde(ev) {
    if (esObjeto(ev.pc)) return ev.pc;
    const antes = ev.id ? S.nodos.get(ev.id) : null;
    return antes && antes.ev && antes.ev !== ev && esObjeto(antes.ev.pc) && (ev.estado || "esperando") !== "esperando" ? antes.ev.pc : null;
  }
  function pintaTarjetaPC(ev, pc) {
    const idioma = idiomaPC(ev, pc);
    const tx = TEXTOS_PC[idioma];
    S.pcIdioma = idioma;
    const clase = CLASE_PC[pc.clase] || "";
    const m = nodo("div", "a-tarjeta-chat a-confirmar a-tc-pc" + (clase ? " a-tc-pc-" + clase : ""));
    m.setAttribute("role", "alertdialog");
    const cab = nodo("div", "a-tc-cab");
    if (clase) cab.append(nodo("span", "a-tc-rotulo", tx.rotulo[clase]));
    const titulo = nodo("div", "a-tc-titulo", String(pc.titulo || ev.texto || ""));
    cab.append(titulo);
    m.append(cab);
    if (ev.id) {          // lo que lee un lector de pantalla al llegar: el título y, de descripción, las líneas
      titulo.id = "pc-t-" + ev.id;
      m.setAttribute("aria-labelledby", titulo.id);
    }
    const lineas = (Array.isArray(pc.cuerpo) ? pc.cuerpo : []).filter((l) => typeof l === "string" && l);
    if (lineas.length) {
      const ul = nodo("ul", "a-pc-cuerpo");
      for (const l of lineas) ul.append(nodo("li", "", l));
      if (ev.id) { ul.id = "pc-c-" + ev.id; m.setAttribute("aria-describedby", ul.id); }
      m.append(ul);
    }
    if (typeof pc.aviso === "string" && pc.aviso) m.append(nodo("div", "a-pc-aviso", pc.aviso));
    const estado = ev.estado || "esperando";
    if (estado !== "esperando") {
      m.classList.add("cerrada");
      m.removeAttribute("role");
      m.append(nodo("div", "a-tc-sub", tx[CERRADAS_PC.includes(estado) ? estado : "no"]));
      return m;
    }
    m.append(botTarjeta(m, "espera"));
    const fila = nodo("div", "a-tc-botones");
    const etiquetas = esObjeto(pc.etiquetas) ? pc.etiquetas : {};
    // exactamente los botones que vienen, en su orden y con su texto; uno sin texto no se pinta (no se inventa nada). La
    // roja no se recuerda nunca: aunque llegara «siempre», no se ofrece
    const botonesPC = [...new Set(Array.isArray(pc.botones) ? pc.botones : [])]
      .filter((b) => RESPUESTAS_PC.includes(b) && typeof etiquetas[b] === "string" && etiquetas[b])
      .filter((b) => !(clase === "roja" && b === "siempre"));
    const sigueAbierta = () => m.isConnected && ev.id && S.nodos.get(ev.id) && S.nodos.get(ev.id).el === m;
    const responder = (b, el) => async () => {
      if (!ev.id || fila.dataset.enviada) return;
      fila.dataset.enviada = "1";
      fila.querySelectorAll("button").forEach((x) => { x.disabled = true; });
      el.classList.add("elegida");
      try { await pedir("/api/asistente/confirmar", { conv: S.conv, id: ev.id, respuesta: b }); }
      catch (e) {
        // si la tarjeta sigue esperando, se puede volver a contestar; si ya se cerró (tarde, Parar), se queda cerrada
        if (sigueAbierta()) {
          delete fila.dataset.enviada;
          el.classList.remove("elegida");
          fila.querySelectorAll("button").forEach((x) => { x.disabled = false; });
        }
        avisoLocal(e.message, "error");
      }
    };
    for (const b of botonesPC) {
      const cls = b === "vez" ? (clase === "roja" ? "peligro" : "primary") : "";
      const el = boton(etiquetas[b], cls);
      el.dataset.respuesta = b;
      el.addEventListener("click", responder(b, el));
      fila.append(el);
    }
    m.append(fila);
    return m;
  }

  // la franja: se enciende con el evento «pc» «usando» (o con ocupado.pc al recargar) y se apaga con «libre», con el fin
  // del turno y con el final de la tarea
  function ponerFranjaPC(usando) {
    const f = $("top-pc");
    const tx = TEXTOS_PC[S.pcIdioma] || TEXTOS_PC.es;
    $("top-pc-texto").textContent = tx.franja;
    $("top-pc-parar").textContent = tx.parar;
    if (usando && !S.pcUsando) S.pcDesde = performance.now();
    S.pcUsando = !!usando;
    f.hidden = !usando;
  }
  $("top-pc-parar").addEventListener("click", async () => {
    const b = $("top-pc-parar");
    b.disabled = true;
    await parar();
    setTimeout(() => { b.disabled = false; }, 800);
  });
  function eventoPC(ev) {
    if (TEXTOS_PC[ev.idioma]) S.pcIdioma = ev.idioma;
    if (ev.estado === "usando") ponerFranjaPC(true);
    else if (ev.estado === "libre") { ponerFranjaPC(false); pedirDiarioPC(); }
  }

  // el panel «En tu ordenador»: lo hecho en la última tarea de esta conversación, con su botón Deshacer
  let diarioPC = { n: 0, enCurso: false, otra: false };
  async function pedirDiarioPC() {
    if (!S.conv) { pintarPanelPC([]); return; }
    if (diarioPC.enCurso) { diarioPC.otra = true; return; }          // (una a la vez: al acabar, otra si hacía falta)
    diarioPC.enCurso = true;
    const yo = ++diarioPC.n, vista = S.vista, conv = S.conv;
    try {
      const r = await pedir("/api/asistente/pc/diario", { conv });
      if (yo === diarioPC.n && vista === S.vista && conv === S.conv) pintarPanelPC(r && Array.isArray(r.lista) ? r.lista : []);
    } catch (e) {
      if (yo === diarioPC.n && vista === S.vista) pintarPanelPC([]);      // (sin la ruta o sin app: sin panel)
    } finally {
      diarioPC.enCurso = false;
      if (diarioPC.otra) { diarioPC.otra = false; pedirDiarioPC(); }
    }
  }
  function pintarPanelPC(lista) {
    S.pcLista = (Array.isArray(lista) ? lista : []).filter(esObjeto);
    const caja = $("a-pc");
    const tx = TEXTOS_PC[S.pcIdioma] || TEXTOS_PC.es;
    $("a-pc-rotulo").textContent = tx.panel;
    const ul = $("a-pc-lista");
    ul.replaceChildren();
    for (const f of S.pcLista) {
      const li = nodo("li", "a-pc-fila" + (f.deshecho ? " deshecho" : ""));
      li.append(nodo("span", "a-pc-texto", String(f.texto || "")), nodo("span", "a-pc-cuando", recorta(String(f.cuando || ""), 16)));
      if (f.vista === true) li.classList.add("vista");          // («He mirado la ventana de X»: mirar no se deshace)
      else if (f.deshecho) li.append(nodo("span", "a-pc-deshecho", tx.deshecho));
      else {
        const b = boton(tx.deshacer, "a-mini");
        b.disabled = f.se_puede !== true;
        b.setAttribute("aria-label", tx.fila + String(f.texto || ""));
        b.addEventListener("click", () => deshacerPC(f, b));
        li.append(b);
        // (I.2) por qué todavía no se puede («Deshaz antes: «…».»): a la vista, no solo en el botón apagado
        if (f.se_puede !== true && typeof f.motivo === "string" && f.motivo) {
          b.title = f.motivo;
          li.append(nodo("span", "a-pc-motivo", recorta(f.motivo, 300)));
        }
      }
      ul.append(li);
    }
    caja.hidden = !S.pcLista.length;
    if (!S.pcLista.length) $("a-pc-res").textContent = "";
    pintarTrabajo();
  }
  async function deshacerPC(f, b) {
    if (!S.conv || !f || !f.id) return;
    const tx = TEXTOS_PC[S.pcIdioma] || TEXTOS_PC.es;
    const res = $("a-pc-res");
    b.disabled = true;
    b.textContent = tx.deshaciendo;
    const vista = S.vista;
    try {
      const r = await pedir("/api/asistente/pc/deshacer", { conv: S.conv, id: f.id });
      if (vista !== S.vista) return;
      diarioPC.n++;                     // (lo que trae Deshacer manda: un diario pedido antes ya no lo pisa)
      res.className = "a-pc-res" + (r.estado === "hecho" ? " bien" : r.estado ? " mal" : "");
      res.textContent = String(r.texto || "");
      pintarPanelPC(Array.isArray(r.lista) ? r.lista : S.pcLista);
    } catch (e) {
      if (vista !== S.vista) return;
      b.disabled = false;
      b.textContent = tx.deshacer;
      res.className = "a-pc-res mal";
      res.textContent = e.message;
    }
  }

  // -- herramientas, salidas y pantallas
  function pintaHerramienta(ev, vivo) {
    const estado = ev.estado || "en_marcha";
    if (vivo && S.pcUsando && (estado === "ok" || estado === "fallo")) pedirDiarioPC();      // (lo hecho en el ordenador, al día)
    const m = nodo("div", "a-herr e-" + estado);
    m.append(nodo("span", "a-sym", SIMBOLO[estado] || "◐"), nodo("span", "a-herr-t", String(ev.texto || "").replace(/^▸\s*/, "")));
    if (estado === "en_marcha") {
      m.setAttribute("aria-busy", "true");
      const mini = Personaje.crear(22, Personaje.estadoHerramienta(ev.texto));
      if (!S.ocupada) mini.classList.add("bot--quieto");      // (una tarea cortada: sus filas ya no se mueven)
      m.prepend(mini);
    }
    return m;
  }
  function pintaSalida(ev) {
    const d = nodo("details", "a-salida" + (ev.ok === false ? " mal" : ""));
    d.open = true;
    const s = nodo("summary");
    s.append(nodo("span", "", "Salida de "), nodo("code", "", ev.orden || "la orden"),
      nodo("span", "", ev.maquina ? " en " + ev.maquina : ""));
    if (ev.ok === false) s.append(nodo("span", "a-salida-mal", " · con errores"));
    d.append(s, nodo("pre", "", ev.texto || "(no ha escrito nada)"));
    if (ev.img) d.append(imagen(rutaAdjunto(ev.img), "Pantalla de la máquina al acabar la orden", "a-salida-img"));
    return d;
  }
  function pintaPantalla(ev) {
    const m = nodo("figure", "a-pantalla-chat");
    if (ev.img) {
      const img = imagen(rutaAdjunto(ev.img), "Pantalla de " + (ev.maquina || "la máquina"), "a-captura");
      img.addEventListener("click", () => m.classList.toggle("grande"));
      img.title = "Pulsa para verla más grande";
      m.append(img);
    }
    const cap = nodo("figcaption", "", "Pantalla de " + (ev.maquina || "la máquina"));
    m.append(cap);
    if (ev.texto) {
      const d = nodo("details", "a-leido");
      d.append(nodo("summary", "", "Lo que leo en la pantalla"), nodo("pre", "", ev.texto));
      m.append(d);
    }
    return m;
  }

  // -- código de práctica escrito por el Asistente
  function pintaCodigo(ev) {
    S.codigo = ev;
    const m = nodo("div", "a-tarjeta-chat a-codigo-card");
    const errores = ev.errores || [], avisos = ev.avisos || [];
    const cab = nodo("div", "a-tc-cab");
    cab.append(nodo("span", "a-tc-rotulo", "Código"), nodo("span", "a-tc-titulo mono", ev.titulo || "Práctica"));
    const meta = [plural(ev.pasos || 0, "paso", "pasos"), plural(ev.capturas || 0, "captura", "capturas")];
    if (ev.apartados) meta.push(plural(ev.apartados, "apartado", "apartados"));
    meta.push(errores.length ? plural(errores.length, "error", "errores") : "sin errores");
    if ((ev.version || 1) > 1) meta.push("versión " + ev.version);
    m.append(cab, nodo("div", "a-tc-sub" + (errores.length ? " mal" : ""), meta.join(" · ")));
    if (ev.modelo_rapido) m.append(nodo("div", "a-nota-warn", "Lo ha escrito un motor pequeño: revísalo y pulsa Empezar."));
    if (errores.length) {
      const ul = nodo("ul", "a-errores");
      errores.slice(0, 8).forEach((x) => ul.append(nodo("li", "", typeof x === "string" ? x : x.msg || JSON.stringify(x))));
      m.append(ul);
    }
    if (avisos.length) {
      const d = nodo("details", "a-avisos");
      d.append(nodo("summary", "", plural(avisos.length, "aviso del validador", "avisos del validador")));
      const ul = nodo("ul");
      avisos.slice(0, 20).forEach((x) => ul.append(nodo("li", "", typeof x === "string" ? x : x.msg || "")));
      d.append(ul);
      m.append(d);
    }
    const pre = nodo("pre", "a-codigo-pre", ev.codigo || "");
    pre.hidden = true;
    const fila = nodo("div", "a-tc-botones");
    const ver = boton("Ver código", "",
      () => { pre.hidden = !pre.hidden; ver.textContent = pre.hidden ? "Ver código" : "Ocultar código"; });
    fila.append(ver);
    if (ev.doc_id) fila.append(boton("Abrir en la pestaña Código", "", () => abrirEnCodigo(ev.doc_id)));
    m.append(fila, pre);
    return m;
  }

  // -- práctica en marcha
  function pintaPractica(ev) {
    S.practica = ev;
    const m = nodo("div", "a-tarjeta-chat a-practica-chat" + (ev.estado === "terminada" ? " cerrada" : ""));
    const desde = ev.desde > 1 ? ` · desde el paso ${ev.desde}` : "";
    if (ev.estado === "terminada") {
      m.append(nodo("div", "a-tc-sub", "Ejecución terminada" + (ev.ronda ? ` (ronda ${ev.ronda} de 2)` : "") + desde + "."));
    } else {
      const cab = nodo("div", "a-tc-cab");
      cab.append(nodo("span", "a-sym gira", "◐"), nodo("span", "a-tc-titulo",
        ev.ronda ? `Lo intento por otro camino (ronda ${ev.ronda} de 2)` : "Ejecutando la práctica en tus máquinas"));
      m.append(cab, nodo("div", "a-tc-sub a-practica-progreso", plural(ev.total || 0, "paso", "pasos") + desde));
      const ver = boton("Ver el trabajo", "a-mini a-solo-estrecho", () => { S.trabajoPlegado = false; pintarTrabajo(); });
      m.append(ver);
    }
    pintarTrabajo();
    vigilar();
    return m;
  }

  // -- final de la tarea
  const CABECERA_FINAL = { hecho: ["✓", "Hecho"], a_medias: ["◐", "A medias"], no_se_pudo: ["✕", "No se ha podido"],
    parado: ["■", "Parado"], tope: ["■", "Tope alcanzado"] };
  function listaPasos(nums) {
    if (nums.length === 1) return "el paso " + nums[0];
    return "los pasos " + nums.slice(0, -1).join(", ") + " y " + nums[nums.length - 1];
  }
  // la cabecera dice lo que pasó: Parar o decir «No» no es un fallo (A2, A3) y lo dado por bueno solo por la IA no es
  // un «Hecho» limpio (A1)
  function tituloFinal(ev, estado) {
    if (estado === "con_dudas") {
      const n = (ev.dudosos || []).length;
      return `◐ Hecho, con ${n ? plural(n, "paso", "pasos") : "pasos"} sin comprobar`;
    }
    if (estado === "parado") {
      if (ev.negado) return "■ No lo he hecho (dijiste que no)";
      // la tarjeta de permiso se quedó sin contestar: no es un «No» (acuerdo del cierre, P4)
      if (ev.sin_respuesta) return "■ No lo he hecho (no contestaste a tiempo)";
      const de = ev.parado_en && ev.total ? ` de ${ev.total}` : "";
      if (ev.cortado) return ev.parado_en ? `■ Se cortó en el paso ${ev.parado_en}${de}` : "■ Se cortó a medias";
      return ev.parado_en ? `■ Parado por ti en el paso ${ev.parado_en}${de}` : "■ Parado";
    }
    const [sym, nombre] = CABECERA_FINAL[estado] || ["•", estado];
    let titulo = `${sym} ${nombre}`;
    if (ev.total) titulo += ` · ${ev.hechos || 0} de ${plural(ev.total, "paso", "pasos")}`;
    if (ev.capturas && estado !== "tope") titulo += " · " + plural(ev.capturas, "captura", "capturas");
    return titulo;
  }
  // los botones que vuelven a ejecutar algo solo valen en la última tarea de la conversación (A4)
  const SOLO_ULTIMA = "Solo se puede con la última tarea";
  function marcarReintentos(raiz) {
    for (const b of (raiz || hilo()).querySelectorAll("button[data-reintenta]")) {
      const vieja = b.dataset.reintenta !== S.ultimaTarea;
      b.disabled = vieja;
      b.title = vieja ? SOLO_ULTIMA : "";
    }
  }
  function pintaFinal(ev, vivo) {
    S.final = ev;
    if (vivo) { ponerFranjaPC(false); pedirDiarioPC(); }
    const estado = ev.estado || "hecho";
    const m = nodo("div", "a-final f-" + estado + " con-bot");
    m.setAttribute("role", "status");
    m.append(nodo("div", "a-final-titulo", tituloFinal(ev, estado)));
    const bot = Personaje.crear(56, poseFinal(estado));
    bot.classList.add("a-final-bot");
    if (!vivo) bot.classList.add("bot--quieto");         // los finales de antes, quietos
    m.append(bot);
    if (vivo && estado === "hecho") Personaje.confeti(m);
    if (estado === "tope") m.append(nodo("div", "a-final-sub", "He usado las consultas de esta tarea sin acabarla."));
    const dudosos = estado === "parado" ? [] : (ev.dudosos || []).filter((d) => d && d.paso);
    if (estado !== "parado") {      // un Parar o un «No» no tienen fallos que contar
      for (const f of ev.fallos || []) {
        const dep = (f.dependientes || []).length ? " · y por eso tampoco " + listaPasos(f.dependientes) : "";
        const fallo = nodo("div", "a-final-fallo", (f.texto || `No ha salido: ${f.titulo || "paso " + f.paso}`) + dep);
        // (por qué no ha salido, en llano, y si se volvió a intentar al final: lo dice el desatasco del motor)
        const porque = [f.porque ? "Por qué: " + f.porque + "." : "",
          f.otra_vez ? "Lo he vuelto a intentar al final y tampoco ha salido." : ""].filter(Boolean).join(" ");
        if (porque) fallo.append(nodo("div", "a-final-porque", porque));
        m.append(fallo);
      }
    }
    for (const d of dudosos) {
      const t = String(d.texto || "no lo he podido comprobar.");
      // («Paso N:» solo si el texto no dice ya el paso: «He cambiado lo que esperaba ver en el paso 3…» no lo repite)
      const dicePaso = /^Paso \d+:/.test(t) || new RegExp("\\bpaso " + Number(d.paso) + "\\b", "i").test(t);
      m.append(nodo("div", "a-final-duda", dicePaso ? t : `Paso ${d.paso}: ${t}`));
    }
    for (const p of ev.positivas || []) m.append(nodo("div", "a-final-bien", p));
    if (ev.miniaturas && S.conv && ev.tarea) {
      const g = nodo("div", "a-miniaturas");
      for (let n = 0; n < Math.min(4, ev.miniaturas); n++) {
        const ruta = `/api/asistente/captura?conv=${encodeURIComponent(S.conv)}&tarea=${encodeURIComponent(ev.tarea)}&n=${n}`;
        const img = imagen(ruta, `Captura ${n + 1}`, "a-mini-captura");
        img.addEventListener("click", () => img.classList.toggle("grande"));
        g.append(img);
      }
      m.append(g);
    }
    const fila = nodo("div", "a-tc-botones");
    const abrir = (que) => async () => {
      try { await pedir("/api/asistente/abrir_resultado", { conv: S.conv, tarea: ev.tarea, que }); }
      catch (e) { avisoLocal(e.message, "error"); }
    };
    if (ev.word) fila.append(boton("Abrir el Word", "primary", abrir("word"), ev.word));
    if (ev.carpeta) fila.append(boton("Abrir carpeta", "", abrir("carpeta")));
    const reintentar = (desde) => async () => {
      if (S.ocupada || !ev.tarea || ev.tarea !== S.ultimaTarea) return;
      try {
        await pedir("/api/asistente/reintentar", { conv: S.conv, desde, tarea: ev.tarea });
        S.esperando = null;
        S.ocupada = true;
        botones();
        escuchar();
        vigilar();
      } catch (e) {
        if (e.status === 404 && S.conv) conversacionPerdida(S.vista, S.conv);
        else avisoLocal(e.message, "error");
      }
    };
    const otraVez = (texto, desde) => {
      const b = boton(texto, "", reintentar(desde));
      b.dataset.reintenta = ev.tarea || "";
      fila.append(b);
    };
    // solo lo que ofrece el agente, en todos los estados («con_dudas» igual que «A medias»): él sabe si se puede seguir
    // desde un paso (`reintentar_desde`, ya en el primer dudoso), si hay que repetirla entera (el inicio ha cambiado) o
    // si no se puede ninguna de las dos (código no válido). La página no se inventa un botón que el servidor rechazaría
    const ofrecido = Number(ev.reintentar_desde);
    const desde = Number.isInteger(ofrecido) && ofrecido >= 1 ? ofrecido : null;
    if (ev.negado) { /* dijo que no: no hay nada que repetir */ }
    else if (desde) otraVez(estado === "parado" ? `Seguir desde el paso ${desde}` : `Reintentar desde el paso ${desde}`, desde);
    else if (ev.repetir_entera) otraVez("Repetir la práctica entera", 1);
    if (fila.childElementCount) m.append(fila);
    const c = ev.consultas || {};
    const total = (Number(c.asistente) || 0) + (Number(c.motor) || 0);
    const cons = nodo("div", "a-final-consultas", "Consultas de esta tarea: " + total);
    cons.title = `${c.asistente || 0} del Asistente y ${c.motor || 0} del motor de prácticas`;
    const detalles = estado === "parado" ? [] : (ev.fallos || []).filter((f) => f.detalle);
    if (detalles.length || ev.word) {
      const d = nodo("details", "a-detalles");
      d.append(nodo("summary", "", "Ver detalles"));
      // un fallo que junta varios pasos de un apartado (AGE-12, `pasos`) ya trae cada uno con su «Paso N:» delante
      detalles.forEach((f) => d.append(nodo("div", "a-detalle",
        /^Pasos? \d+/.test(String(f.detalle)) ? String(f.detalle) : `Paso ${f.paso}: ${f.detalle}`)));
      if (ev.word) d.append(nodo("div", "a-detalle", "Documento: " + ev.word));
      d.append(nodo("div", "a-detalle", cons.title));
      m.append(d);
    }
    m.append(cons);
    marcarReintentos(fila);
    pintarTrabajo();
    return m;
  }

  const PINTORES = { alumno: pintaAlumno, respuesta: pintaRespuesta, aviso: pintaAviso, motor: pintaMotor, espera: pintaEspera,
    error: pintaError, pregunta: pintaPregunta, plan: pintaPlan, cuenta: pintaCuenta, confirmar: pintaConfirmar,
    herramienta: pintaHerramienta, salida: pintaSalida, pantalla: pintaPantalla, codigo: pintaCodigo, practica: pintaPractica,
    final: pintaFinal };

  // -- una tarea que espera al alumno (una pregunta sin contestar o «Cambiar»): «Sigues con: … · Olvidar esta tarea» (A5)
  const ESPERA = new Set(["esperando_respuesta", "esperando_cambio"]);
  // el objetivo se apunta la primera vez que se sabe: una pregunta suelta («Preguntar») mientras la tarea espera no lo cambia
  function objetivoDe(tarea, otro) {
    if (S.plan && S.plan.tarea === tarea && S.plan.objetivo) S.objetivos.set(tarea, S.plan.objetivo);
    if (tarea && S.objetivos.has(tarea)) return S.objetivos.get(tarea);
    const o = recorta(String(otro || "").replace(/\s+/g, " ").trim(), 90);
    if (tarea && o) S.objetivos.set(tarea, o);
    return o;
  }
  function pintarSigues() {
    ponerAyudaCuadro();
    const caja = document.querySelector("#a-composer .a-sigues");
    if (!S.esperando || S.ocupada) { caja.hidden = true; caja.replaceChildren(); return; }
    caja.replaceChildren(nodo("span", "a-sigues-t", "Sigues con: " + (S.esperando.objetivo || "la tarea de antes")),
      nodo("span", "a-sigues-sep", " · "), boton("Olvidar esta tarea", "a-mini", olvidarTarea));
    caja.hidden = false;
  }
  // lo que dice el cuadro vacío cuando no hay turno en marcha: con una tarea esperando, lo que de verdad pasará con lo que
  // se escriba. En «Hacer» le llega a la tarea; en «Preguntar» es una pregunta suelta y la tarea sigue esperando (A5)
  const AYUDA_CUADRO = "Escribe tu pregunta o lo que quieres que haga…";
  function ponerAyudaCuadro() {
    if (S.ocupada) return;          // (mientras trabaja manda quien lo puso: enviar, «Cambiar»…; el fin del turno lo rehace)
    const t = $("a-texto");
    const espera = S.esperando ? S.esperando.estado : "";
    const hacer = S.modo === "hacer";
    if (espera === "esperando_cambio") {
      t.placeholder = hacer ? "¿Qué quieres cambiar antes de empezar?" : "Escribe tu pregunta. Para decir qué cambiar, pasa a «Hacer».";
    } else if (espera === "esperando_respuesta") {
      t.placeholder = hacer ? "Contesta a la pregunta o escribe otra cosa…"
        : "Escribe tu pregunta. Para contestar a la tarea, pulsa una opción o pasa a «Hacer».";
    } else t.placeholder = AYUDA_CUADRO;
  }
  // la pregunta de la tarea que espera respuesta (la última sin contestar), o null
  function preguntaPendiente() {
    if (!S.esperando || S.esperando.estado !== "esperando_respuesta") return null;
    let ultima = null;
    for (const { ev } of S.nodos.values()) {
      if (ev && ev.tipo === "pregunta" && ev.tarea === S.esperando.tarea && (ev.contestada === null || ev.contestada === undefined)) ultima = ev;
    }
    return ultima;
  }
  // ¿lo escrito es, tal cual, una de las opciones de esa pregunta? (sin contar mayúsculas, acentos, espacios ni signos)
  const comparable = (s) => String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase()
    .replace(/[\s.,;:¡!¿?"'«»()]+/g, " ").trim();
  // (D1) un texto con signos de pregunta («¿eth0?») es una pregunta, no la respuesta a la tarea (como en pareceTarea)
  function esOpcionPendiente(t) {
    if (/[?¿]/.test(String(t || ""))) return false;
    const p = preguntaPendiente();
    const c = comparable(t);
    return !!p && !!c && (p.opciones || []).some((o) => comparable(o) === c);
  }
  const TEXTO_OTRA_ESPERA = "Tienes una tarea esperando tu respuesta. Contéstala, o pulsa «Olvidar esta tarea» y vuelve a pulsar «Hacer».";
  async function olvidarTarea() {
    if (S.ocupada || S.enviando || !S.conv) return;
    S.enviando = true;
    try {
      await pedir("/api/asistente/enviar", { conv: S.conv, texto: "", modo: "olvidar", adjuntos: [] });
    } catch (e) { avisoEnvio(e.message, "error"); return; }
    finally { S.enviando = false; }
    S.esperando = null;
    $("a-texto").placeholder = AYUDA_CUADRO;
    S.ocupada = true;
    botones();
    escuchar();
    vigilar();
  }

  function finTurno(ev) {
    S.ocupada = false;
    S.finEn = performance.now();
    ponerFranjaPC(false);          // (aunque no llegue «libre»: el turno ya no usa el ordenador)
    pedirDiarioPC();
    S.esperando = ESPERA.has(ev.estado_tarea) ? { objetivo: objetivoDe(S.ultimaTarea, S.ultimoAlumno && S.ultimoAlumno.texto),
      tarea: S.ultimaTarea, estado: ev.estado_tarea } : null;
    botones();          // (la tira «Sigues con:» y lo que dice el cuadro vacío, según la tarea y el modo)
    // «Ya estoy con otra tarea…» deja de ser verdad cuando acaba ese turno
    if (document.querySelector("#a-composer .a-aviso-envio").dataset.ocupado) ocultarAvisoEnvio();
    // lo que el alumno haya escrito mientras tanto se mira otra vez: puede que ahora sea la respuesta a la pregunta que
    // acaba de llegar (y en «Preguntar» no le llegaría a la tarea)
    if ($("a-texto").value.trim()) revisarModoAuto();
    refrescarLista();
    leerEstado();
    vigilar();
  }

  // avisos que da la propia página (no vienen del servidor ni se guardan)
  function avisoLocal(texto, nivel) {
    const el = pintaAviso({ texto, nivel: nivel || "info" });
    el.classList.add("local");
    colocar({}, el, true);
    actualizarVacio();
  }

  // ------------------------------------------------------------------ Markdown → DOM (el árbol lo da md.js)

  function enLinea(nodos, padre) {
    for (const n of nodos || []) {
      if (n.t === "txt") padre.append(document.createTextNode(n.v));
      else if (n.t === "code") padre.append(nodo("code", "", n.v));
      else if (n.t === "b") { const b = nodo("strong"); enLinea(n.hijos, b); padre.append(b); }
      else if (n.t === "i") { const i = nodo("em"); enLinea(n.hijos, i); padre.append(i); }
      else if (n.t === "enlace") {       // las direcciones se enseñan, no se pulsan
        const t = n.texto && n.texto !== n.url ? `${n.texto} (${n.url})` : n.url || n.texto || "";
        padre.append(nodo("span", "a-enlace", t));
      }
    }
    return padre;
  }

  function bloque(b) {
    switch (b.t) {
      case "h": return enLinea(b.hijos, nodo("h" + Math.min(6, (b.nivel || 1) + 2)));
      case "p": return enLinea(b.hijos, nodo("p"));
      case "lista": {
        const l = nodo(b.orden ? "ol" : "ul");
        for (const it of b.items || []) {
          const li = enLinea(it.hijos, nodo("li"));
          if (it.sub) li.append(bloque(it.sub));
          l.append(li);
        }
        return l;
      }
      case "cita": { const q = nodo("blockquote"); (b.bloques || []).forEach((x) => q.append(bloque(x))); return q; }
      case "codigo": {
        const caja = nodo("div", "a-codigo");
        const cab = nodo("div", "a-codigo-cab");
        const cp = boton("Copiar", "a-copiar", () => copiar(b.texto, cp, "Copiar"));
        cab.append(nodo("span", "", b.lenguaje || "código"), cp);
        const pre = nodo("pre");
        pre.append(nodo("code", "", b.texto));
        caja.append(cab, pre);
        if (b.invisibles) caja.append(nodo("div", "a-codigo-aviso", "Este código traía caracteres invisibles; los he quitado."));
        if (b.descarga_y_ejecuta) {
          caja.append(nodo("div", "a-codigo-aviso",
            "Ojo: esto descarga y ejecuta un programa. Úsalo solo dentro de una máquina virtual."));
        }
        return caja;
      }
      case "tabla": {
        const caja = nodo("div", "a-tabla");
        const t = nodo("table");
        const th = nodo("tr");
        (b.cabecera || []).forEach((c) => th.append(enLinea(c, nodo("th"))));
        const thead = nodo("thead");
        thead.append(th);
        const tbody = nodo("tbody");
        for (const f of b.filas || []) {
          const tr = nodo("tr");
          f.forEach((c) => tr.append(enLinea(c, nodo("td"))));
          tbody.append(tr);
        }
        t.append(thead, tbody);
        caja.append(t);
        return caja;
      }
      case "raya": return nodo("hr");
      default: return nodo("p", "a-plano", b.texto || "");
    }
  }

  // la línea «He consultado: Sitio («Título»), Otro («…»).» que pone el programa al final, con cada fuente en una ficha.
  // Solo si es texto llano y se entiende entera; si no, se pinta como un párrafo más. El texto no cambia: las comas y el
  // punto siguen dentro (fuera de la vista), así que se lee y se copia igual
  const RE_CONSULTADO = /^(He consultado|He consultat|I looked up): (.+?)\.?$/;
  function fichasConsultado(b) {
    if (!b || b.t !== "p" || !(b.hijos || []).length || b.hijos.some((n) => n.t !== "txt")) return null;
    const t = b.hijos.map((n) => n.v).join("");
    const m = RE_CONSULTADO.exec(t.trim());
    if (!m) return null;
    const fuentes = m[2].match(/[^,«»]+?\(«[^»]*»\)/g) || [];
    if (!fuentes.length || fuentes.map((f) => f.trim()).join(", ") !== m[2]) return null;
    const p = nodo("p", "a-consultado");
    p.append(nodo("span", "a-cons-rotulo", m[1] + ":"), document.createTextNode(" "));
    fuentes.forEach((f, i) => {
      if (i) p.append(nodo("span", "a-cons-sep", ", "));
      const ficha = nodo("span", "a-fuente");
      const k = f.indexOf(" («");
      ficha.append(nodo("b", "", f.slice(0, k).trim()), document.createTextNode(" "), nodo("span", "", f.slice(k + 1).trim()));
      p.append(ficha);
    });
    if (t.trim().endsWith(".")) p.append(nodo("span", "a-cons-sep", "."));
    return p;
  }

  function pintarMd(texto) {
    const frag = document.createDocumentFragment();
    let arbol;
    try { arbol = MD.parseMd(texto); }        // eslint-disable-line no-undef
    catch (e) { arbol = [{ t: "plano", texto }]; }
    arbol.forEach((b, i) => frag.append((i === arbol.length - 1 && fichasConsultado(b)) || bloque(b)));
    return frag;
  }

  // ------------------------------------------------------------------ desplazamiento

  const zona = $("a-mensajes");
  const estaCerca = () => zona.scrollHeight - zona.scrollTop - zona.clientHeight < 140;
  function irAlFinal(siempre) {
    requestAnimationFrame(() => {
      zona.scrollTop = zona.scrollHeight;
      $("a-irfinal").hidden = true;
    });
    if (siempre) zona.scrollTop = zona.scrollHeight;
  }
  zona.addEventListener("scroll", () => { if (estaCerca()) $("a-irfinal").hidden = true; }, { passive: true });
  $("a-irfinal").addEventListener("click", () => { zona.scrollTo({ top: zona.scrollHeight,
    behavior: "smooth" }); $("a-irfinal").hidden = true; });

  // ------------------------------------------------------------------ cuadro de escribir: modo, adjuntos y envío

  const AYUDA_MODO = { preguntar: "Solo contesto; no toco las máquinas.",
    hacer: "Puedo usar tus máquinas virtuales. Te enseño el plan antes de empezar." };
  function ponerModo(m) {
    S.modo = m === "hacer" ? "hacer" : "preguntar";
    guardar("sa-modo", S.modo);
    $("a-modo-preguntar").setAttribute("aria-checked", String(S.modo === "preguntar"));
    $("a-modo-hacer").setAttribute("aria-checked", String(S.modo === "hacer"));
    document.querySelector("#a-composer .a-modo-ayuda").textContent = AYUDA_MODO[S.modo];
    $("a-composer").classList.toggle("modo-hacer", S.modo === "hacer");
    ponerAyudaCuadro();
  }
  $("a-modo-preguntar").addEventListener("click", () => { S.auto = { cambiado: false,
    anulado: true }; ocultarAvisoEnvio(); ponerModo("preguntar"); });
  $("a-modo-hacer").addEventListener("click", () => { S.auto = { cambiado: false,
    anulado: true }; ocultarAvisoEnvio(); ponerModo("hacer"); });

  // «Hacer» solo si el texto EMPIEZA por una orden y no es una pregunta (DISENO §1)
  const IMPERATIVO = /^\s*(haz|hazme|ejecuta|executa|mira|comprueba|comprova|crea|instala|configura|fes|obre|abre|captura)\b/i;
  const pareceTarea = (t) => IMPERATIVO.test(t) && !t.includes("?") && !t.trim().startsWith("¿");

  // …o si es, tal cual, una de las opciones de la pregunta que espera respuesta: en «Preguntar» la tarea no la recibiría (A5)
  function revisarModoAuto() {
    const t = $("a-texto").value;
    if (S.auto.anulado) return;
    const porque = pareceTarea(t) ? "tarea" : esOpcionPendiente(t) ? "respuesta" : "";
    if (!S.auto.cambiado && S.modo === "preguntar" && porque) {
      S.auto.cambiado = true;
      ponerModo("hacer");
      const caja = avisoEnvio(porque === "tarea" ? "He cambiado a «Hacer» porque parece una tarea"
        : "He cambiado a «Hacer» porque parece tu respuesta a la pregunta", "info");
      caja.append(boton("Deshacer", "a-mini", () => { S.auto = { cambiado: false,
        anulado: true }; ponerModo("preguntar"); ocultarAvisoEnvio(); $("a-texto").focus(); }));
    } else if (S.auto.cambiado && !porque) {
      S.auto.cambiado = false;
      ponerModo("preguntar");
      ocultarAvisoEnvio();
    }
  }

  function avisoEnvio(texto, nivel) {
    const caja = document.querySelector("#a-composer .a-aviso-envio");
    caja.replaceChildren(nodo("span", "a-ae-t", texto));
    caja.className = "a-aviso-envio n-" + (nivel || "info");
    delete caja.dataset.ocupado;
    caja.hidden = false;
    return caja;
  }
  function ocultarAvisoEnvio() {
    const caja = document.querySelector("#a-composer .a-aviso-envio");
    caja.hidden = true;
    caja.replaceChildren();
  }

  const texto = $("a-texto");
  function ajustarAlto() {
    texto.style.height = "auto";
    texto.style.height = Math.min(texto.scrollHeight, 220) + "px";
  }
  texto.addEventListener("input", () => { ajustarAlto(); revisarModoAuto(); });
  texto.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      if (!S.ocupada) enviar();
    }
  });
  $("a-composer").addEventListener("submit", (e) => { e.preventDefault(); if (!S.ocupada) enviar(); });
  $("a-parar").addEventListener("click", () => parar());

  function botones() {
    $("a-enviar").hidden = S.ocupada;
    $("a-parar").hidden = !S.ocupada;
    $("a-composer").classList.toggle("ocupado", S.ocupada);
    // si el turno se da por acabado sin fin_turno (ya no trabaja, la conversación no se sabe o la app no contesta), el
    // compañero deja de pensar o teclear
    if (!S.ocupada && ["piensa", "teclea", "busca", "mira"].includes(compBase)) companero("reposo");
    pintarSigues();
  }

  async function parar() {
    $("a-parar").disabled = true;
    try { await pedir("/api/asistente/parar", {}); } catch (e) { /* si no contesta, el turno acabará igual */ }
    setTimeout(() => { $("a-parar").disabled = false; }, 800);
  }

  // -- claves de API: expresiones de CONTRATOS §P (las mismas que peligro.py). Las contraseñas las mira el servidor (A7)
  const RE_CLAVES = [["gemini", /AIza[0-9A-Za-z_\-]{30,}/g], ["nvidia", /nvapi-[A-Za-z0-9_\-]{20,}/g], ["otra",
    /sk-[A-Za-z0-9_\-]{20,}/g]];

  function clavesEn(t) {
    const out = [];
    for (const [serv, re] of RE_CLAVES) for (const m of t.matchAll(re)) out.push([serv, m[0]]);
    return out;
  }

  // ¿lleva una contraseña? Lo decide peligro.py en el servidor (una sola regla para todo). Devuelve el texto con la
  // contraseña quitada, o null si no lleva ninguna o si la revisión falla o tarda (se envía tal cual: el servidor las
  // quita igualmente antes de guardar y de mandar nada al motor)
  const ESPERA_REVISION = 2500;
  async function contrasenaQuitada(t) {
    const ctrl = new AbortController();
    const reloj = setTimeout(() => ctrl.abort(), ESPERA_REVISION);
    try {
      const r = await fetch("/api/asistente/mira_texto", { method: "POST", signal: ctrl.signal,
        headers: { "X-Token": TOKEN, "Content-Type": "application/json" }, body: JSON.stringify({ texto: t }) });
      if (!r.ok) return null;
      const d = await r.json();
      return d && d.contrasena === true && typeof d.limpio === "string" && d.limpio.trim() ? d.limpio : null;
    } catch (e) { return null; }
    finally { clearTimeout(reloj); }
  }

  function avisoContrasena(enviarLimpio) {
    const caja = avisoEnvio("Parece que vas a enviar una contraseña. No hace falta: cuando la máquina la pida, la escribes tú allí.", "warn");
    caja.append(boton("Cancelar", "a-mini", () => { ocultarAvisoEnvio(); texto.focus(); }),
      boton("Enviar sin la contraseña", "a-mini primary", () => { ocultarAvisoEnvio(); enviarLimpio(); }));
  }

  // antes de enviar: ninguna clave de API por el chat. `quitarDe(clave)`: quita la clave de donde se escribió, si no fue en
  // el cuadro (la «Otra respuesta» de una pregunta)
  function revisarClaves(t, quitarDe) {
    const claves = clavesEn(t);
    if (claves.length) {
      const [serv, clave] = claves[0];
      const caja = avisoEnvio(serv === "otra" ? "Eso parece una clave. Las claves no se envían por el chat."
        : `Eso parece una clave de ${NOMBRE_LARGO[serv]}. ¿La guardo en Ajustes?`, "warn");
      const quitar = quitarDe ? () => quitarDe(clave)
        : () => { texto.value = texto.value.split(clave).join("").replace(/[ \t]{2,}/g, " ").trim(); ajustarAlto(); };
      if (serv !== "otra") {
        caja.append(boton("Guardarla como clave", "a-mini primary", async () => {
          try {
            const r = await pedir("/api/asistente/claves", { servicio: serv, clave });
            if (!r.ok) { avisoEnvio("No he podido guardarla: " + (r.aviso || "la clave no vale."), "error"); return; }
            quitar();
            const fin = r.estado && r.estado.servicios && r.estado.servicios[serv] ? r.estado.servicios[serv].final : "";
            avisoEnvio(`✓ Clave guardada${fin ? " (" + fin + ")" : ""}. La he quitado del mensaje.` + (r.aviso ? " " + r.aviso : ""), "ok");
            leerEstado();
          } catch (e) { avisoEnvio("No he podido guardarla: " + e.message, "error"); }
        }));
      }
      caja.append(boton("Quitarla del mensaje", "a-mini", () => { quitar(); ocultarAvisoEnvio(); texto.focus(); }));
      return false;
    }
    return true;
  }

  async function crearConv() {
    const r = await pedir("/api/asistente/nueva", {});
    S.conv = r.id;
    guardar("sa-conv", r.id);
    return r.id;
  }

  // envía lo del cuadro, o (desde un botón) un texto ya hecho. `limpio`: ya ha pasado la revisión de contraseñas
  // («Enviar sin la contraseña»): se envía tal cual, sin volver a preguntar ni a avisar. `quitarClave`: ver revisarClaves.
  // Devuelve true si el servidor lo ha aceptado (si no, nada ha salido: un aviso lo dice o espera al alumno)
  async function enviar(textoFijo, modoFijo, adjuntosFijos, limpio, quitarClave) {
    if (S.ocupada || S.enviando) return false;
    const delCuadro = textoFijo === undefined;
    let t = delCuadro ? texto.value.trim() : String(textoFijo);
    let modo = modoFijo || S.modo;
    if (delCuadro && S.adjuntos.some((a) => a.estado === "subiendo")) { avisoEnvio("Espera a que acaben de subir los adjuntos.",
      "info"); return false; }
    const adj = adjuntosFijos || (delCuadro ? S.adjuntos.filter((a) => a.estado === "listo").map((a) => a.id) : []);
    if (!t && !adj.length) { texto.focus(); return false; }
    if (!t && S.adjuntos.some((a) => a.estado === "listo" && a.clase === "texto")) { t = "Haz esta práctica."; modo = "hacer"; ponerModo("hacer"); }
    if (!t) t = "Mira la imagen.";
    if (!revisarClaves(t, delCuadro ? null : quitarClave)) return false;
    S.enviando = true;
    $("a-enviar").disabled = true;
    try {
      if (!limpio) {
        const sinContrasena = await contrasenaQuitada(t);
        if (sinContrasena !== null) {
          avisoContrasena(() => {
            if (delCuadro) { texto.value = sinContrasena; ajustarAlto(); enviar(undefined, modo, undefined, true); }
            else enviar(sinContrasena, modo, adj, true, quitarClave);
          });
          return false;
        }
      }
      if (!S.conv) await crearConv();
      await pedir("/api/asistente/enviar", { conv: S.conv, texto: t, modo, adjuntos: adj });
    } catch (e) {
      const caja = avisoEnvio(e.message, "error");
      // 409: ya hay un turno en marcha. Si es el de esta conversación (abierta también en otra pestaña), que salgan su
      // Parar y lo que va diciendo, que es lo que pide el aviso
      if (e.status === 409) { caja.dataset.ocupado = "1"; setTimeout(leerEstado, 0); }
      // 404: la conversación ya no existe (borrada en otra pestaña): se pasa a una nueva y el texto sigue en el cuadro
      else if (e.status === 404 && S.conv) conversacionPerdida(S.vista, S.conv);
      return false;
    } finally {
      S.enviando = false;
      $("a-enviar").disabled = false;
    }
    S.esperando = null;         // el mensaje sigue la tarea que esperaba (o empieza otra): el fin del turno dirá
    if (delCuadro) {
      texto.value = "";
      ajustarAlto();
      S.adjuntos = [];
      pintarAdjuntos();
    }
    ocultarAvisoEnvio();
    S.auto = { cambiado: false, anulado: false };
    texto.placeholder = AYUDA_CUADRO;
    S.ocupada = true;
    botones();
    actualizarVacio();
    escuchar();
    vigilar();
    if (!listaConvs || !listaConvs.some((c) => c.id === S.conv && c.n)) setTimeout(refrescarLista, 400);
    return true;
  }

  // -- adjuntos
  const MAX_ADJUNTO = 15 * 1024 * 1024;
  let numAdj = 0;
  function base64(archivo) {
    return new Promise((ok, mal) => {
      const r = new FileReader();
      r.onload = () => ok(String(r.result).split(",")[1] || "");
      r.onerror = () => mal(new Error("El archivo está vacío o no se puede leer."));
      r.readAsDataURL(archivo);
    });
  }
  async function adjuntar(archivos) {
    for (const f of archivos) {
      const a = { tmp: ++numAdj, nombre: f.name || "imagen-pegada.png", estado: "subiendo" };
      S.adjuntos.push(a);
      pintarAdjuntos();
      try {
        if (f.size > MAX_ADJUNTO) throw new Error("Demasiado grande.");
        if (!f.size) throw new Error("El archivo está vacío o no se puede leer.");
        if (!S.conv) await crearConv();
        const datos = await base64(f);
        const r = await pedir("/api/asistente/adjunto", { conv: S.conv, nombre: a.nombre, datos });
        Object.assign(a, r, { estado: "listo" });
      } catch (e) {
        a.estado = "error";
        a.error = e.message;
      }
      pintarAdjuntos();
    }
  }
  function pintarAdjuntos() {
    const box = $("a-adjuntos");
    box.replaceChildren();
    for (const a of S.adjuntos) {
      const chip = nodo("div", "a-adj-chip " + a.estado);
      let t = a.nombre;
      if (a.estado === "subiendo") t += " · subiendo…";
      else if (a.estado === "error") t += ": " + a.error;
      else t += a.clase === "imagen" ? " · imagen" : ` · ${miles(a.chars)} letras`;
      chip.append(nodo("span", "a-adj-nombre", t));
      const x = boton("✕", "a-adj-quitar", () => { S.adjuntos = S.adjuntos.filter((b) => b !== a); pintarAdjuntos(); }, "Quitar");
      x.setAttribute("aria-label", "Quitar " + a.nombre);
      chip.append(x);
      box.append(chip);
      if (a.estado === "listo" && a.aviso) box.append(nodo("div", "a-adj-aviso", a.aviso));
    }
    box.hidden = !S.adjuntos.length;
  }
  $("a-adjuntar").addEventListener("click", () => $("a-archivo").click());
  $("a-archivo").addEventListener("change", () => { adjuntar([...$("a-archivo").files]); $("a-archivo").value = ""; });
  const chat = $("a-chat");
  chat.addEventListener("dragover",
    (e) => { if (e.dataTransfer && [...e.dataTransfer.types].includes("Files")) { e.preventDefault(); chat.classList.add("soltar"); } });
  chat.addEventListener("dragleave",
    (e) => { if (e.target === chat || !chat.contains(e.relatedTarget)) chat.classList.remove("soltar"); });
  chat.addEventListener("drop", (e) => {
    chat.classList.remove("soltar");
    if (!e.dataTransfer || !e.dataTransfer.files.length) return;
    e.preventDefault();
    adjuntar([...e.dataTransfer.files]);
  });
  texto.addEventListener("paste", (e) => {
    const imgs = [...((e.clipboardData && e.clipboardData.files) || [])].filter((f) => /^image\/(png|jpeg)$/.test(f.type));
    if (!imgs.length) return;
    e.preventDefault();
    e.stopPropagation();
    adjuntar(imgs.map((f, i) => (f.name && f.name !== "image.png" ? f : new File([f],
      `imagen-pegada${i ? "-" + (i + 1) : ""}.png`, { type: f.type }))));
  });

  // -- ejemplos de la pantalla vacía
  const EJEMPLOS = [
    { texto: "¿Qué diferencia hay entre RAID 0 y RAID 1?", modo: "preguntar" },
    { texto: "¿Qué IP tiene el servidor?", modo: "hacer" },
    { texto: "Mira qué hay ahora en la pantalla de Windows", modo: "hacer" },
    { texto: "Haz la práctica de este enunciado: ", modo: "hacer", adjuntar: true },
    { texto: "Abre Chrome y busca las noticias de hoy", modo: "hacer" },
    { texto: "Enciende el servidor y dime cuánto disco le queda", modo: "hacer" },
  ];
  const caja = document.querySelector("#a-vacio .a-ejemplos");
  for (const ej of EJEMPLOS) {
    const b = boton("", "a-ejemplo", () => {
      S.auto = { cambiado: false, anulado: true };
      ocultarAvisoEnvio();
      ponerModo(ej.modo);
      texto.value = ej.texto;
      ajustarAlto();
      texto.focus();
      texto.setSelectionRange(texto.value.length, texto.value.length);
      if (ej.adjuntar) $("a-archivo").click();
    });
    b.append(nodo("span", "a-ejemplo-modo m-" + ej.modo, ej.modo === "hacer" ? "Hacer" : "Preguntar"), nodo("span",
      "a-ejemplo-t", ej.texto.replace(/: $/, "…")));
    caja.append(b);
  }

  // ------------------------------------------------------------------ panel Trabajo

  function pintarTrabajo() {
    const panel = $("a-trabajo");
    const hay = !!(S.plan || S.practica || S.pcLista.length);
    $("a-pc").hidden = !S.pcLista.length;
    const tab = $("tab-asistente");
    panel.hidden = !hay;
    tab.classList.toggle("con-trabajo", hay && !S.trabajoPlegado);
    tab.classList.toggle("trabajo-plegado", hay && S.trabajoPlegado);
    document.querySelector("#a-chat .a-vertrabajo").hidden = !(hay && S.trabajoPlegado);
    const pleg = panel.querySelector(".a-plegar");
    pleg.textContent = S.trabajoPlegado ? "Ver" : "Ocultar";
    pleg.setAttribute("aria-expanded", String(!S.trabajoPlegado));
    if (!hay) return;
    // plan
    const plan = $("a-plan");
    plan.replaceChildren();
    if (S.plan) {
      plan.append(nodo("div", "a-rotulo", "Plan"), nodo("div", "a-plan-obj", S.plan.objetivo || ""),
        listaPlan(S.plan.pasos, "trabajo|" + (S.plan.tarea || S.plan.id || "")));
    }
    pintarRun();
  }
  panelCab();
  function panelCab() {
    document.querySelector("#a-trabajo .a-plegar").addEventListener("click",
      () => { S.trabajoPlegado = !S.trabajoPlegado; pintarTrabajo(); });
    document.querySelector("#a-chat .a-vertrabajo").addEventListener("click", () => { S.trabajoPlegado = false; pintarTrabajo(); });
  }

  // del 0 de /api/run al 1 de las rutas del Asistente (CONTRATOS §0)
  const nuestro = (r) => !!(r && r.status && r.status !== "idle" && S.practica && r.doc === S.practica.doc_id);
  const enMarcha = (r) => !!(r && (r.status === "running" || r.status === "waiting"));

  let claveRun = "";
  function pintarRun() {
    const r = S.run;
    const p = S.practica;
    const mio = nuestro(r);
    const vale = mio || (S.ocupada && enMarcha(r));
    // «Paso N de M · apartado»
    const ahora = $("a-ahora");
    let textoAhora = "";
    if (p && mio && enMarcha(r)) {
      const n = (r.i || 0) + 1;
      const ap = (p.apartados || []).find((a) => n >= a.desde && n <= a.hasta);
      textoAhora = `Paso ${n} de ${p.total || "?"}` + (ap ? " · " + ap.titulo : "");
    } else if (vale && enMarcha(r)) textoAhora = r.vm ? `Trabajando en «${r.vm}»…` : "Trabajando…";
    const ultimo = vale && enMarcha(r) ? [...(r.log || [])].reverse().find((l) => l.kind !== "ia") : null;
    ahora.replaceChildren();
    if (textoAhora) {
      ahora.append(nodo("div", "a-ahora-t", textoAhora));
      if (ultimo) ahora.append(nodo("div", "a-ahora-sub", recorta(ultimo.msg, 120)));
    }
    // plegado, el botón de la cabecera del chat dice por dónde va
    document.querySelector("#a-chat .a-vertrabajo").textContent = textoAhora ? "Trabajo · " + textoAhora : "Trabajo";
    // apartados
    const box = $("a-apartados");
    if (!p || !(p.apartados || []).length) { box.hidden = true; box.replaceChildren(); }
    else {
      const clave = JSON.stringify([p.id, p.seq, p.desde, p.estado, mio && r ? [r.status, r.i, r.done, r.failed,
        (r.log || []).length] : null,
        S.final ? [S.final.id, S.final.seq, S.final.estado] : null, S.codigo ? [S.codigo.doc_id, S.codigo.version] : null]);
      if (clave !== claveRun) { claveRun = clave; pintarApartados(box, p, mio ? r : null); }
      box.hidden = false;
    }
    // máquinas (solo se repintan si han cambiado: así el piloto de la que arranca late seguido)
    const maq = $("a-maquinas");
    const lista = vale && r.machines ? r.machines : [];
    maq.hidden = !lista.length;
    const enEsa = vale && r.status === "running" ? r.vm : null;      // la máquina en la que se trabaja ahora (su cara, atenta)
    const claveMaq = JSON.stringify([lista, enEsa]);
    if (claveMaq !== maq.dataset.clave) {
      maq.dataset.clave = claveMaq;
      maq.replaceChildren();
      if (lista.length) {
        maq.append(nodo("div", "a-rotulo", "Máquinas"));
        const fila = nodo("div", "a-chips");
        lista.forEach((m) => fila.append(chipMaquina(m, !!enEsa && m.name === enEsa)));
        maq.append(fila);
      }
    }
    pintarAvance(p, mio ? r : null);
    pintarTarjetaMotor(vale && enMarcha(r) ? r : null);
    $("a-pantalla").hidden = !(vale && enMarcha(r)) || !$("a-pantalla").querySelector("img").src;
  }

  // solo para el aspecto: la barra fina bajo la cabecera de Trabajo. Cuenta los pasos hechos de la práctica (como
  // Apartados) o, sin práctica, los del plan. El texto («Paso 6 de 8», los ✓) ya lo dice: la barra no añade nada nuevo
  function pintarAvance(p, r) {
    const barra = document.querySelector("#a-trabajo .a-avance");
    if (!barra) return;
    let hechos = 0, total = 0;
    if (p && (r || finalDePractica(p))) {
      const est = estadoPasos(p, r, finalDePractica(p));
      total = est.length;
      hechos = est.filter((e) => e === "hecho" || e === "duda").length;
    } else if (S.plan && (S.plan.pasos || []).length) {
      total = S.plan.pasos.length;
      hechos = S.plan.pasos.filter((x) => x.estado === "hecho" || x.estado === "ok").length;
    }
    const parte = total ? Math.min(1, hechos / total) : 0;
    barra.firstElementChild.style.transform = `scaleX(${parte})`;
    if (parte >= 1) barra.dataset.lleno = ""; else delete barra.dataset.lleno;
  }

  // el Final de la práctica que se ve, si ha llegado después de su última ejecución: entonces manda él (PAG-3)
  function finalDePractica(p) {
    const f = S.final;
    if (!f || f.tarea !== p.tarea) return null;
    const sf = Number(f.seq) || 0, sp = Number(p.seq) || 0;
    return sf > sp || (!sf && !sp && p.estado === "terminada") ? f : null;
  }

  // estado de cada paso (índice de 0): «hecho», «fallo», «duda» (dado por bueno solo por la IA), «en_marcha» o «pendiente».
  // Lo de antes de «desde» ya salió en una vuelta anterior (el motor no lo vuelve a apuntar en run.done); con Final,
  // lo que diga el Final.
  function estadoPasos(p, r, fin) {
    const total = Math.max(Number(p.total) || 0, ...(p.apartados || []).map((a) => Number(a.hasta) || 0));
    const est = new Array(total).fill("pendiente");
    const marca = (i, e) => { if (Number.isInteger(i) && i >= 0 && i < total) est[i] = e; };
    for (let i = 0; i < Math.min(total, (Number(p.desde) || 1) - 1); i++) est[i] = "hecho";
    for (const i of (r && r.done) || []) marca(i, "hecho");
    for (const f of (r && r.failed) || []) marca(f.i, "fallo");
    if (!fin) {
      if (r && enMarcha(r) && est[r.i] !== "fallo") marca(r.i, "en_marcha");
      return est;
    }
    if (fin.estado === "parado") {
      if (fin.parado_en) for (let i = 0; i < total; i++) est[i] = i < fin.parado_en - 1 ? "hecho" : "pendiente";
      return est;                                   // parar no es fallar: ni ✕ ni ◐
    }
    if (fin.estado === "hecho" || fin.estado === "con_dudas") est.fill("hecho");
    for (const f of fin.fallos || []) {
      // un fallo que junta varios pasos de un apartado (AGE-12) los trae todos en `pasos`: ninguno salió (P4)
      const suyos = [f.paso, ...(Array.isArray(f.pasos) ? f.pasos : []), ...(f.dependientes || [])];
      suyos.forEach((paso) => marca(Number(paso) - 1, "fallo"));
    }
    for (const d of fin.dudosos || []) if (d && est[d.paso - 1] !== "fallo") marca(Number(d.paso) - 1, "duda");
    // sin /api/run (conversación vieja), los que el Final cuenta como hechos. Un paso sin comprobar también va en `hechos`
    // (el motor lo pasó): si no se contara, otro paso que nunca se hizo saldría como hecho
    let n = est.filter((e) => e === "hecho" || e === "duda").length;
    for (let i = 0; i < total && n < (Number(fin.hechos) || 0); i++) if (est[i] === "pendiente") { est[i] = "hecho"; n++; }
    return est;
  }

  // el texto llano de cada paso (índice de 0) para Apartados: el que traiga el evento `practica` (`pasos`) o, si no, las
  // líneas del código del evento `codigo` de esa práctica, contadas como las cuenta el programa al leerlo (sin cabeceras,
  // comentarios ni «final»). Si no cuadran con los pasos de la práctica, nada: mejor sin texto que con el de otro paso.
  // Los dos vienen del servidor ya pasados por codigo_para_ver: el valor de un `escriu` que no es una orden ya llega
  // como «••••» y el de uno que es una orden se deja a la vista a propósito, para que el alumno vea lo que se teclea
  // (SEG-2). Aquí no se vuelve a tachar `escriu`: el mismo paso saldría distinto en Apartados y en la tarjeta de código.
  // Solo la contraseña de `sessio`, que el servidor tacha siempre, se tacha otra vez por si acaso (no cambia nada).
  const CABECERA = /^(PRACTICA|TITOL|MODUL|RA|PROFESSOR|CURS)=/;
  const MARCA_COS = "# ===================== COS DE LA PRÀCTICA =====================";
  const TACHAR = new RegExp(String.raw`^(\s*(?:si_falla\s+|si_(?:veu|no_veu|surt)\s+"(?:[^"\\]|\\.)*"\s+)?` +
    String.raw`(?:dins\s+"(?:[^"\\]|\\.)*"\s+)?sessio\s+(?:"(?:[^"\\]|\\.)*"|'[^']*'|\S+)\s+)("(?:[^"\\]|\\.)*"|'[^']*')`);
  const tacharPaso = (t) => String(t || "").trim().replace(TACHAR, (m, antes) => antes + '"••••"');
  function textosPasos(p) {
    const total = Number(p.total) || 0;
    if (Array.isArray(p.pasos) && p.pasos.length) {
      return p.pasos.map((x) => tacharPaso(typeof x === "string" ? x : (x && x.texto) || ""));
    }
    const c = S.codigo;
    if (!c || !c.codigo || !total || (c.doc_id && p.doc_id && c.doc_id !== p.doc_id)) return [];
    let cuerpo = String(c.codigo);
    const k = cuerpo.indexOf(MARCA_COS);
    if (k >= 0) cuerpo = cuerpo.slice(k + MARCA_COS.length);
    const out = [];
    for (const crudo of cuerpo.split(/\r?\n/)) {
      const l = crudo.trim();
      if (!l || l.startsWith("#") || l.startsWith("```") || l === "final" || CABECERA.test(l)) continue;
      if (/^pregunta\s+["']?(ALUMNE|COGNOM|INICIALS|USUARI)["']?(\s|$)/.test(l)) continue;    // los datos del alumno no son pasos
      out.push(tacharPaso(l));
    }
    return out.length === total ? out : [];
  }

  const abiertos = new Set();
  let apartadoActual = -1;
  function pintarApartados(box, p, r) {
    box.replaceChildren(nodo("div", "a-rotulo", "Apartados"));
    const fin = finalDePractica(p);
    const est = estadoPasos(p, r, fin);
    const contar = !!(r || fin);
    const logPorPaso = new Map();
    for (const l of (r && r.log) || []) if (l.kind !== "ia" && typeof l.i === "number") logPorPaso.set(l.i, l);
    const textos = textosPasos(p);
    const ol = nodo("ol", "a-apartados-lista");
    (p.apartados || []).forEach((ap, k) => {
      const idx = [];
      for (let n = ap.desde; n <= ap.hasta; n++) idx.push(n - 1);
      const de = idx.map((i) => est[i] || "pendiente");
      const estAp = de.includes("fallo") ? "fallo" : de.includes("en_marcha") ? "en_marcha" : de.includes("duda") ? "duda"
        : de.length && de.every((e) => e === "hecho") ? "hecho" : "pendiente";
      const li = nodo("li", "e-" + estAp);
      if (recien(`ap|${p.id || p.tarea}|${k}`, estAp)) li.dataset.recien = "";
      const d = nodo("details");
      if (estAp === "en_marcha" && apartadoActual !== k) { apartadoActual = k; abiertos.add(k); }
      d.open = abiertos.has(k);
      d.addEventListener("toggle", () => { if (d.open) abiertos.add(k); else abiertos.delete(k); });
      const s = nodo("summary");
      const cuenta = de.filter((e) => e === "hecho").length;
      s.append(nodo("span", "a-sym" + (estAp === "en_marcha" ? " gira" : ""), SIMBOLO[estAp]), nodo("span", "a-ap-t",
        ap.titulo || "Apartado " + (k + 1)),
        nodo("span", "a-ap-n", contar ? `${cuenta}/${idx.length}` : `${ap.desde}–${ap.hasta}`));
      d.append(s);
      // cada paso con lo último que dijo el registro o, si no, su texto; un paso sin nada que decir no se lista suelto
      // (ya lo cuenta el apartado)
      const pasos = nodo("ol", "a-ap-pasos");
      for (const i of idx) {
        const pe = est[i] || "pendiente";
        const l = logPorPaso.get(i);
        const t = l && l.msg ? l.msg : textos[i] || "";
        if (!t) continue;
        const pli = nodo("li", "e-" + pe);
        if (pe === "en_marcha") pli.classList.add("actual");
        if (recien(`paso|${p.id || p.tarea}|${i}`, pe)) pli.dataset.recien = "";
        const pt = nodo("span", "a-ap-pt", recorta(t, 90));
        pt.title = t;
        pli.append(nodo("span", "a-sym", SIMBOLO[pe]), nodo("span", "a-ap-pn", String(i + 1)), pt);
        pasos.append(pli);
      }
      if (pasos.childElementCount) d.append(pasos);
      li.append(d);
      ol.append(li);
    });
    box.append(ol);
    const act = box.querySelector("li.actual");
    if (act) act.scrollIntoView({ block: "nearest" });
  }

  function chipMaquina(m, trabaja) {
    const st = m.estado || "";
    const tono = st === "lista" ? ["ok", "✓"] : /inicies sesión|tu contraseña/.test(st) ? ["tu",
      "!"] : /^(no |apagada)/.test(st) ? ["mal", "✕"] : ["espera", "…"];
    const e = nodo("span", "a-chip con-cara " + tono[0]);
    e.append(Personaje.maquina(Personaje.caraMaquina(st, trabaja)), nodo("span", "a-sym", tono[1]), nodo("b", "", m.name || ""),
      nodo("span", "", st ? " · " + st : ""));
    return e;
  }

  // -- «Te toca a ti»: la tarjeta del motor de prácticas (sale en Trabajo y en el chat)
  let claveTarjeta = "", tarjetaChat = null;
  function pintarTarjetaMotor(r) {
    const p = r && r.status === "waiting" ? r.prompt : null;
    const clave = p ? JSON.stringify(p) + r.pid : "";
    if (clave === claveTarjeta) return;
    claveTarjeta = clave;
    const caja = $("a-tarjeta");
    caja.replaceChildren();
    caja.hidden = !p;
    if (tarjetaChat) { tarjetaChat.remove(); tarjetaChat = null; }
    // (al irse la tarjeta, el compañero vuelve a lo de antes, salvo que otro evento ya le haya cambiado la pose)
    if (!p) {
      if (compAntesTarjeta && (compBase === "nomira" || compBase === "espera")) companero(compAntesTarjeta);
      compAntesTarjeta = null;
      return;
    }
    if (!compAntesTarjeta) compAntesTarjeta = compBase;
    companero(esSesion(p) ? "nomira" : "espera");
    caja.append(tarjeta(p, r.pid));
    tarjetaChat = tarjeta(p, r.pid);
    tarjetaChat.classList.add("en-chat");
    const cerca = estaCerca();
    if (pensando) hilo().insertBefore(tarjetaChat, pensando); else hilo().append(tarjetaChat);
    if (cerca) irAlFinal();
  }

  function responderMotor(valor, pid) {
    if (pid == null || pid === S.pidEnviado) return;
    S.pidEnviado = pid;
    const bs = [...document.querySelectorAll(".a-totoca button, .a-totoca input")];
    bs.forEach((b) => { b.disabled = true; });
    pedir("/api/run/answer", { value: valor,
      pid }).catch(() => { S.pidEnviado = null; bs.forEach((b) => { b.disabled = false; }); });
  }

  function tarjeta(p, pid) {
    const m = nodo("div", "a-totoca" + (p.kind === "error" ? " error" : ""));
    m.setAttribute("role", "alert");
    m.append(nodo("div", "a-totoca-rotulo", "Te toca a ti"), botTarjeta(m, esSesion(p) ? "nomira" : "espera"));
    m.append(nodo("div", "a-totoca-t", p.text || ""));
    const fila = nodo("div", "a-tc-botones");
    const b = (txt, valor, cls) => fila.append(boton(txt, cls || "", () => responderMotor(valor, pid)));
    if (p.kind === "espera") {
      if (p.cmd) {
        m.append(nodo("pre", "a-totoca-cmd", p.cmd));
        const c = boton("Copiar la orden", "a-mini", () => copiar(p.cmd, c, "Copiar la orden"));
        fila.append(c);
      }
      if ((p.machines || []).length) { const ch = nodo("div",
        "a-chips"); p.machines.forEach((x) => ch.append(chipMaquina(x))); m.append(ch); }
      if (!/sigo sola/i.test(p.text || "")) m.append(nodo("div", "a-tc-sub", "Sigo sola en cuanto acabes."));
      b("Continuar", true, "a-mini");
    } else if (p.kind === "manual") {
      b("Hecho, continuar", true, "primary");
    } else if (p.kind === "pregunta") {
      const inp = nodo("input");
      inp.setAttribute("aria-label", "Tu respuesta");
      inp.addEventListener("keydown", (e) => { if (e.key === "Enter" && inp.value.trim()) responderMotor(inp.value.trim(), pid); });
      m.append(inp);
      fila.append(boton("Aceptar", "primary", () => { if (inp.value.trim()) responderMotor(inp.value.trim(), pid); }));
    } else if (p.kind === "vm") {
      (p.options || []).forEach((o) => b(o, o));
    } else if (p.kind === "error") {
      m.append(nodo("div", "a-tc-sub", "Puedes arreglarlo tú en la máquina y seguir."));
      b("Reintentar", "retry", "primary");
      if (p.escape) b("Pulsar Escape y reintentar", "escape");
      b("Ya lo he hecho yo, seguir", "skip");
      b("Parar", "stop");
    } else {          // captura, icona…: se contestan en la pestaña Código, que tiene la imagen grande
      m.append(nodo("div", "a-tc-sub", "Esto se contesta en la pestaña Código."));
      fila.append(boton("Ir a Código", "primary", () => abrirEnCodigo(S.practica ? S.practica.doc_id : null)));
    }
    m.append(fila);
    return m;
  }

  // -- sondeo de /api/run y de la pantalla mientras trabajamos
  let vigilando = false, pantallaUrl = null, ultimaPantalla = 0;
  async function vigilar() {
    if (vigilando) return;
    vigilando = true;
    try {
      // al menos una vuelta (para ver cómo quedó la práctica de una conversación que se abre); luego, mientras
      // trabaje esta conversación o siga en marcha su práctica
      let fallos = 0;
      for (let vuelta = 0; ; vuelta++) {
        if (vuelta && !S.ocupada && !(nuestro(S.run) && enMarcha(S.run))) break;
        try { S.run = await pedir("/api/run"); fallos = 0; }
        catch (e) {
          // no contesta: se vuelve a pedir cada vez más espaciado (hasta 5 s) y, si sigue sin contestar (la app se ha
          // cerrado), lo que se sabía se queda (los pasos hechos siguen hechos) pero ya no se da por «en marcha»: así el
          // bucle acaba en cuanto esta conversación no trabaje
          fallos++;
          if (fallos >= 8 && S.run && enMarcha(S.run)) S.run = { ...S.run, status: "sin_respuesta" };
        }
        pintarRun();
        const visible = !$("tab-asistente").hidden;
        if (visible && enMarcha(S.run) && (nuestro(S.run) || S.ocupada) && Date.now() - ultimaPantalla > 1150) {
          ultimaPantalla = Date.now();
          traerPantalla();
        }
        await dormir(fallos ? Math.min(5000, 600 * 2 ** fallos) : 600);
      }
      pintarRun();
    } finally { vigilando = false; }
  }
  async function traerPantalla() {
    try {
      const r = await fetch("/api/screen", { headers: { "X-Token": TOKEN } });
      if (!r.ok) return;
      const u = URL.createObjectURL(await r.blob());
      const img = $("a-pantalla").querySelector("img");
      img.src = u;
      // y en el chat, bajo lo que está en marcha (la orden suelta o la práctica): se ve aunque Trabajo esté plegado
      const marcha = [...hilo().querySelectorAll(".a-herr.e-en_marcha, .a-practica-chat:not(.cerrada)")].pop();
      document.querySelectorAll("#a-mensajes .a-vivo").forEach((x) => { if (!marcha || !marcha.contains(x)) x.remove(); });
      if (marcha) {
        let vivo = marcha.querySelector(".a-vivo");
        if (!vivo) {
          const cerca = estaCerca();
          vivo = nodo("img", "a-vivo");
          vivo.alt = "Pantalla de la máquina ahora";
          marcha.append(vivo);
          if (cerca) irAlFinal();          // su hueco ya tiene alto fijo: se baja una vez y no salta más
        }
        vivo.src = u;
      }
      if (pantallaUrl) URL.revokeObjectURL(pantallaUrl);
      pantallaUrl = u;
      $("a-pantalla").hidden = false;
    } catch (e) { /* se reintenta */ }
  }

  // ------------------------------------------------------------------ Ajustes

  const SERVICIOS = ["nvidia", "gemini"];
  function abrirAjustes() {
    rellenarAjustes(true);
    const d = $("ajustes");
    if (!d.open) d.showModal();
    leerEstado();
    pedirFotosPC();
  }
  $("aj-cerrar").addEventListener("click", () => $("ajustes").close());

  // (vista) las ventanas que la IA puede ver siempre en foto (con qué motor), cada una con «Quitar». Quitar se puede
  // siempre, también con el interruptor del ordenador apagado. Todo con textContent.
  function pintarFotosPC(fotos) {
    const lista = (Array.isArray(fotos) ? fotos : []).filter(esObjeto);
    const ul = $("aj-fotos-lista");
    ul.replaceChildren();
    for (const f of lista) {
      const li = nodo("li", "aj-foto");
      li.append(nodo("span", "aj-foto-texto", `${String(f.vista || f.clave || "")} · hacia ${String(f.nombre_motor || f.motor || "")}`
        + (f.desde ? ` · desde ${String(f.desde)}` : "")));
      const b = boton("Quitar", "aj-quitar");
      b.addEventListener("click", async () => {
        b.disabled = true;
        try {
          const r = await pedir("/api/asistente/pc/quitar_permiso", { tipo: "foto", clave: String(f.clave || ""), motor: String(f.motor || "") });
          pintarFotosPC(r && Array.isArray(r.fotos) ? r.fotos : []);
        } catch (e) { b.disabled = false; }
      });
      li.append(b);
      ul.append(li);
    }
    $("aj-fotos").hidden = !lista.length;
  }
  async function pedirFotosPC() {
    try {
      const r = await pedir("/api/asistente/pc/permisos", {});
      pintarFotosPC(r && Array.isArray(r.fotos) ? r.fotos : []);
    } catch (e) { pintarFotosPC([]); }
  }
  $("ajustes").addEventListener("click", (e) => { if (e.target === $("ajustes")) $("ajustes").close(); });     // clic fuera

  function rellenarAjustes(todo) {
    const e = S.estado;
    const roto = archivoRoto(e);          // (con el archivo de claves estropeado no es «Sin clave»: MOT-11)
    for (const serv of SERVICIOS) {
      const s = e && e.servicios ? e.servicios[serv] || {} : {};
      const est = $(`aj-${serv}-estado`);
      est.className = "aj-estado " + (s.puesta ? (s.listo ? "bien" : "mal") : roto ? "mal" : "");
      est.textContent = !e ? "" : s.puesta ? `Clave puesta (${s.final || "…"})` + (s.listo ? " · lista" : s.por_que ? " · " + s.por_que : "")
        : roto || "Sin clave";
      const usar = $(`aj-${serv}-usar`);
      usar.checked = !!s.usar;
      usar.disabled = !s.puesta;
      $(`aj-${serv}-probar`).disabled = !s.puesta;
      $(`aj-${serv}-quitar`).hidden = !s.puesta;
    }
    const b = e && e.buscador ? e.buscador : {};      // la clave opcional del buscador de la web
    const eb = $("aj-buscador-estado");
    eb.className = "aj-estado " + (b.puesta ? (b.no_vale ? "mal" : "bien") : "");
    eb.textContent = !e ? "" : b.puesta ? `Clave puesta (${b.final || "…"})` + (b.no_vale ? " · " + (b.por_que || "no vale") : "")
      : "Sin clave (es opcional)";
    $("aj-buscador-quitar").hidden = !b.puesta;
    if (e && (todo || document.activeElement !== $("aj-preferido"))) $("aj-preferido").value = preferidoReal(e);
    const aj = e && e.ajustes ? e.ajustes : { arranque: "cuenta", segundos: 5 };
    if (todo) {
      $("aj-arranque").value = aj.arranque === "clic" ? "clic" : "cuenta";
      $("aj-segundos").value = aj.segundos || 5;
      $("aj-buscar").checked = aj.buscar !== false;
      $("aj-ordenador").checked = aj.ordenador === true;          // (apagado si no lo dice: CONTRATO-PC2 §5.1)
      $("aj-tema").value = guardado("sa-tema", "auto");
    }
    $("aj-segundos").disabled = $("aj-arranque").value === "clic";
  }

  const resultado = (serv) => document.querySelector(`#ajustes [data-servicio="${serv}"] .aj-res`);
  function ponerRes(serv, t, tono) { const r = resultado(serv); r.textContent = t; r.className = "aj-res " + (tono || ""); }
  // (un /estado que se pidió antes y llega después ya no pisa este: ultimoEstado avanza y leerEstado lo descarta)
  function nuevoEstado(r) { if (r && r.estado) { ultimoEstado++; S.estado = { ...(S.estado || {}),
    ...r.estado }; pintarEstado(); rellenarAjustes(false); } }

  for (const serv of SERVICIOS) {
    const inp = $(`aj-${serv}-clave`);
    $(`aj-${serv}-guardar`).addEventListener("click", async () => {
      const clave = inp.value.trim();
      if (!clave) { inp.focus(); return; }
      try {
        const r = await pedir("/api/asistente/claves", { servicio: serv, clave });
        if (!r.ok) { ponerRes(serv, "⚠ " + (r.aviso || "La clave no vale."), "mal"); return; }
        inp.value = "";
        const fin = r.estado && r.estado.servicios && r.estado.servicios[serv] ? r.estado.servicios[serv].final : "";
        ponerRes(serv, `✓ Clave guardada${fin ? " (" + fin + ")" : ""}` + (r.aviso ? ". " + r.aviso : ""), "bien");
        nuevoEstado(r);
      } catch (e) { ponerRes(serv, "⚠ " + e.message, "mal"); }
    });
    inp.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); $(`aj-${serv}-guardar`).click(); } });
    $(`aj-${serv}-probar`).addEventListener("click", async () => {
      const b = $(`aj-${serv}-probar`);
      b.disabled = true;
      ponerRes(serv, "Probando…");
      try {
        const r = await pedir("/api/asistente/probar", { servicio: serv });
        ponerRes(serv, r.ok ? `✓ Contesta en ${decimal(r.segundos)} s (${r.modelo})` : "⚠ " + (r.por_que || "No contesta."),
          r.ok ? "bien" : "mal");
      } catch (e) { ponerRes(serv, "⚠ " + e.message, "mal"); }
      b.disabled = false;
      leerEstado();
    });
    $(`aj-${serv}-usar`).addEventListener("change", async () => {
      try { nuevoEstado(await pedir("/api/asistente/claves", { servicio: serv, usar: $(`aj-${serv}-usar`).checked })); }
      catch (e) { ponerRes(serv, "⚠ " + e.message, "mal"); }
    });
    let armado = null;
    $(`aj-${serv}-quitar`).addEventListener("click", async () => {
      const b = $(`aj-${serv}-quitar`);
      if (!armado) {       // quitar una clave pide dos clics: luego hay que volver a sacarla de la página del servicio
        b.textContent = "¿Seguro? Pulsa otra vez";
        b.classList.add("armado");
        armado = setTimeout(() => { armado = null; b.textContent = "Quitar la clave"; b.classList.remove("armado"); }, 4000);
        return;
      }
      clearTimeout(armado);
      armado = null;
      b.textContent = "Quitar la clave";
      b.classList.remove("armado");
      try { nuevoEstado(await pedir("/api/asistente/claves", { servicio: serv, quitar: true })); ponerRes(serv,
        "Clave quitada de este PC."); }
      catch (e) { ponerRes(serv, "⚠ " + e.message, "mal"); }
    });
  }
  // la clave opcional del buscador: se pone o se quita (no es un motor: no se enciende ni se prueba)
  const clavBus = $("aj-buscador-clave");
  $("aj-buscador-guardar").addEventListener("click", async () => {
    const clave = clavBus.value.trim();
    if (!clave) { clavBus.focus(); return; }
    try {
      const r = await pedir("/api/asistente/claves", { servicio: "buscador", clave });
      if (!r.ok) { ponerRes("buscador", "⚠ " + (r.aviso || "La clave no vale."), "mal"); return; }
      clavBus.value = "";
      const fin = r.estado && r.estado.buscador ? r.estado.buscador.final : "";
      ponerRes("buscador", `✓ Clave guardada${fin ? " (" + fin + ")" : ""}` + (r.aviso ? ". " + r.aviso : ""), "bien");
      nuevoEstado(r);
    } catch (e) { ponerRes("buscador", "⚠ " + e.message, "mal"); }
  });
  clavBus.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); $("aj-buscador-guardar").click(); } });
  let armadoBus = null;
  $("aj-buscador-quitar").addEventListener("click", async () => {
    const b = $("aj-buscador-quitar");
    if (!armadoBus) {       // como las otras claves: dos clics, porque luego hay que volver a sacarla de su página
      b.textContent = "¿Seguro? Pulsa otra vez";
      b.classList.add("armado");
      armadoBus = setTimeout(() => { armadoBus = null; b.textContent = "Quitar la clave"; b.classList.remove("armado"); }, 4000);
      return;
    }
    clearTimeout(armadoBus);
    armadoBus = null;
    b.textContent = "Quitar la clave";
    b.classList.remove("armado");
    try { nuevoEstado(await pedir("/api/asistente/claves", { servicio: "buscador", quitar: true })); ponerRes("buscador",
      "Clave quitada de este PC."); }
    catch (e) { ponerRes("buscador", "⚠ " + e.message, "mal"); }
  });
  document.querySelectorAll("#ajustes .aj-sitio").forEach((b) => b.addEventListener("click", () => pedir("/api/asistente/abrir",
    { sitio: b.dataset.sitio }).catch(() => {})));
  $("aj-preferido").addEventListener("change", async () => {
    try { await pedir("/api/asistente/ajustes",
      { preferido: $("aj-preferido").value }); leerEstado(); } catch (e) { /* se queda como estaba */ }
  });
  async function guardarArranque() {
    const seg = Math.max(3, Math.min(15, Math.round(Number($("aj-segundos").value) || 5)));
    $("aj-segundos").value = seg;
    $("aj-segundos").disabled = $("aj-arranque").value === "clic";
    try { await pedir("/api/asistente/ajustes", { arranque: $("aj-arranque").value,
      segundos: seg }); } catch (e) { /* se queda como estaba */ }
  }
  $("aj-arranque").addEventListener("change", guardarArranque);
  $("aj-segundos").addEventListener("change", guardarArranque);
  $("aj-buscar").addEventListener("change", async () => {
    try { await pedir("/api/asistente/ajustes", { buscar: $("aj-buscar").checked }); } catch (e) { $("aj-buscar").checked = !$("aj-buscar").checked; }
  });
  // el interruptor del ordenador: lo que se ve es lo que ha guardado el servidor (si no lo guarda, vuelve atrás)
  $("aj-ordenador").addEventListener("change", async () => {
    const c = $("aj-ordenador");
    const quiero = c.checked;
    try {
      const r = await pedir("/api/asistente/ajustes", { ordenador: quiero });
      c.checked = r && r.ajustes && typeof r.ajustes.ordenador === "boolean" ? r.ajustes.ordenador : !quiero;
      if (S.estado && r && r.ajustes) S.estado.ajustes = r.ajustes;
    } catch (e) { c.checked = !quiero; }
  });
  $("aj-tema").addEventListener("change", () => { guardar("sa-tema", $("aj-tema").value); aplicarTema($("aj-tema").value); });

  // ------------------------------------------------------------------ IA integrada (Ajustes y primer uso)
  // Dos tarjetas (la de Ajustes, fija en index.html, y la del primer uso, que se crea al pintar la guía) con las mismas
  // piezas: las pinta pintarLocal() a partir de vistaLocal() y las mueven los mismos oyentes. Un solo sondeo para las dos.

  const RUTAS_LOCAL = { instalar: "/api/asistente/ia_local/instalar", cancelar: "/api/asistente/ia_local/cancelar",
    quitar: "/api/asistente/ia_local/quitar" };
  const secLocal = document.querySelector('#ajustes .aj-servicio[data-servicio="local"]');
  const PIEZAS_AJ = { raiz: secLocal, claseEstado: "aj-estado", estado: $("aj-local-estado"), frase: secLocal.querySelector(".aj-local-frase"),
    equipo: $("aj-local-equipo"), barra: $("aj-local-barra"), texto: $("aj-local-texto"), anuncio: $("aj-local-anuncio"), nota: secLocal.querySelector(".aj-local-nota"),
    instalar: $("aj-local-instalar"), cancelar: $("aj-local-cancelar"), usar: $("aj-local-usar"),
    usarFila: secLocal.querySelector(".aj-local-usar"), probar: $("aj-local-probar"), quitar: $("aj-local-quitar"),
    res: secLocal.querySelector(".aj-res") };

  // la tarjeta del primer uso: las mismas piezas (sin ids, para no repetir los de Ajustes) y sin lo de «ya instalada»
  function tarjetaLocalPrimerUso() {
    const raiz = nodo("section", "a-sk-serv a-sk-local");
    raiz.setAttribute("aria-label", "IA integrada");
    const cab = nodo("div", "a-sk-local-cab");
    const estado = nodo("span", "a-sk-estado");
    cab.append(nodo("h3", "", "Sin clave: IA integrada en este PC"), estado);
    const barra = nodo("progress", "a-sk-local-barra");
    barra.max = 100;
    barra.setAttribute("aria-label", "Progreso de la instalación de la IA integrada");
    const texto = nodo("p", "a-sk-local-texto");
    texto.setAttribute("aria-live", "off");          // (cambia cada segundo: lo que se anuncia es `anuncio`, solo al cambiar de fase)
    const anuncio = nodo("span", "sr-solo");
    anuncio.setAttribute("role", "status");
    anuncio.setAttribute("aria-live", "polite");
    const instalar = boton("Instalar", "primary");
    const cancelar = boton("Cancelar", "");
    const acciones = nodo("div", "a-sk-acciones");
    acciones.append(instalar, cancelar);
    const p = { raiz, claseEstado: "a-sk-estado", estado, frase: nodo("p", "a-sk-local-frase", FRASE_LOCAL),
      equipo: nodo("p", "a-sk-local-equipo"), barra, texto, anuncio, nota: nodo("p", "a-sk-local-nota"), instalar, cancelar,
      usar: null, usarFila: null, probar: null, quitar: null, res: null };
    raiz.append(cab, p.frase, p.equipo, barra, texto, anuncio, acciones, p.nota);
    conectarLocal(p);
    return p;
  }

  function ponerTexto(el, t) { el.textContent = t || ""; el.hidden = !t; }
  function ponerBoton(b, d) {
    if (!b) return;
    b.hidden = !d;
    if (!d) return;
    if (d.texto !== undefined) b.textContent = d.texto;
    b.disabled = !d.activo;
  }

  // la zona que lee el lector de pantalla: dice la fase al cambiar (no los megas) y que ya está lista al acabar
  function anunciarLocal(p, v) {
    let a = v.anuncio;
    if (v.caso === "instalada" && p.casoAntes === "instalando") a = "La IA integrada está instalada y lista.";
    p.casoAntes = v.caso;
    if (!p.anuncio) return;
    if (!a) { p.anuncio.textContent = ""; p.anunciado = ""; return; }
    if (a !== p.anunciado) { p.anuncio.textContent = a; p.anunciado = a; }
  }

  // pinta una tarjeta con lo que dice vistaLocal(); si el botón que tenía el foco desaparece (Instalar → Cancelar), el foco
  // pasa al botón que queda, para que con el teclado no se pierda
  function pintarLocal(p, v) {
    if (!p) return;
    const foco = p.raiz.contains(document.activeElement) ? document.activeElement : null;
    p.raiz.hidden = !v.caso;
    if (!v.caso) return;
    p.estado.textContent = v.estado;
    p.estado.className = p.claseEstado + (v.tono ? " " + v.tono : "");
    p.frase.hidden = !v.frase;
    ponerTexto(p.equipo, v.equipo);
    p.texto.textContent = v.texto;
    p.texto.classList.toggle("mal", v.textoMal);
    anunciarLocal(p, v);
    ponerTexto(p.nota, v.nota);
    p.barra.hidden = !v.barra;
    if (v.barra && v.barra.max > 0) {
      p.barra.max = v.barra.max;
      p.barra.value = v.barra.valor;
      p.barra.setAttribute("aria-valuetext", `${miles(v.barra.valor)} de ${miles(v.barra.max)} MB`);
    } else if (v.barra) {
      p.barra.removeAttribute("value");          // sin total: barra sin porcentaje (solo esperar)
      p.barra.removeAttribute("aria-valuetext");
    }
    ponerBoton(p.instalar, v.instalar);
    ponerBoton(p.cancelar, v.cancelar);
    if (p.usar) {
      p.usarFila.hidden = !v.usar;
      if (v.usar) { p.usar.checked = v.usar.marcado; p.usar.disabled = !v.usar.activo; }
    }
    ponerBoton(p.probar, v.probar);
    ponerBoton(p.quitar, v.quitar);
    if (p.quitar) p.quitar.classList.toggle("armado", !!(v.quitar && v.quitar.armado));
    // (si ahora no queda ningún botón, como al cancelar, se da el foco al primero que vuelva a salir)
    const perdido = !!foco && (foco.hidden || foco.disabled || !foco.isConnected || (foco === p.usar && p.usarFila.hidden));
    const activo = document.activeElement;
    const suelto = !activo || activo === document.body || activo.tagName === "DIALOG";
    if (perdido || (p.focoPendiente && suelto)) {
      const otro = [p.cancelar, p.instalar, p.probar, p.usar].find((b) => b && !b.hidden && !b.disabled &&
        (b !== p.usar || !p.usarFila.hidden));
      if (otro) otro.focus();
      p.focoPendiente = !otro;
    }
  }

  // repinta las dos tarjetas y la opción del selector con el último estado conocido; si la instalación sigue, sondea
  // (RONDA 2, H.2) Lo último que se sabe de la IA integrada: el del estado y, si UNA consulta del estado ha fallado
  // (S.estado null: la app no ha contestado esa vez), el último que llegó. Así la tarjeta no desaparece, con lo que
  // acaba de pasar al pulsar un botón, justo cuando la persona la está mirando
  function ilConocido() {
    const e = S.estado;
    if (e) {
      L.ilVisto = e.ia_local || null;
      L.servVisto = e.servicios ? e.servicios.local || null : null;
    }
    return { il: L.ilVisto, serv: L.servVisto };
  }

  function pintarLocales() {
    const { il, serv } = ilConocido();
    if (L.aviso && il && il.fase !== L.aviso.fase) quitarAviso();          // otra fase: lo que decía ya no vale
    const ui = { pidiendo: L.pidiendo, probando: L.probando, armado: !!L.armado, aviso: L.aviso };
    const v = vistaLocal(il, serv, ui);
    pintarLocal(PIEZAS_AJ, v);
    if (piezasPrimerUso && piezasPrimerUso.raiz.isConnected) pintarLocal(piezasPrimerUso, vistaLocal(il, serv, { ...ui, primerUso: true }));
    const op = document.querySelector('#aj-preferido option[value="local"]');
    if (op) op.disabled = !(il && il.instalada);
    if (v.sondear) sondearLocal();
  }

  // el sondeo de /api/asistente/ia_local: cada segundo mientras la fase no sea «nada», «lista» ni «error». Nunca dos a la
  // vez (el temporizador sigue puesto mientras se espera la respuesta). Arranca solo al pintar un estado a medio instalar:
  // así sobrevive a recargar la página y a cerrar y abrir Ajustes
  let sondeoLocal = null;
  function sondearLocal() {
    if (sondeoLocal) return;
    sondeoLocal = setTimeout(async () => {
      let il = null;
      try { il = await pedir("/api/asistente/ia_local"); } catch (e) { il = null; }
      if (il && il.fase) { sondeoLocal = null; ponerLocal(il); return; }
      // la app no contesta: se vuelve a mirar dentro de un rato (pintarLocales decide si aún hace falta)
      sondeoLocal = setTimeout(() => { sondeoLocal = null; pintarLocales(); }, 3000);
    }, 1000);
  }

  // un estado nuevo de la IA integrada (del sondeo o de un botón)
  function ponerLocal(il) {
    if (!S.estado) return;
    const antes = S.estado.ia_local;
    S.estado = { ...S.estado, ia_local: il };
    pintarLocales();
    if (enCursoLocal(antes) && !enCursoLocal(il)) terminoLocal(il);
  }

  // se ha acabado de instalar (o de quitar): cambian también el motor en uso, el selector y la pantalla de primer uso.
  // Si se ha instalado y no hay ningún otro motor, se enciende sola (para eso se pulsó Instalar) y se puede escribir ya
  async function terminoLocal(il) {
    const primerUso = !$("a-sinclaves").hidden;
    const e = await leerEstado();
    const local = e && e.servicios ? e.servicios.local : null;
    if (il.instalada && e && !e.hay_motor && local && local.puesta && !local.usar) {
      try { nuevoEstado(await pedir("/api/asistente/claves", { servicio: "local", usar: true })); }
      catch (err) { /* se queda como estaba: el interruptor sigue en Ajustes */ }
    }
    if (primerUso && $("a-sinclaves").hidden && !document.querySelector("dialog[open]")) $("a-texto").focus();
  }

  // la frase de un fallo al pedir se ve unos segundos y luego se va: lo que dice («la tarea está trabajando») deja de ser
  // verdad y, con la fase igual, no habría nada que la quitara nunca. Se quita también al pulsar otro botón y al cambiar
  // de fase
  const AVISO_LOCAL_MS = 8000;
  function quitarAviso() { clearTimeout(L.avisoT); L.avisoT = null; L.aviso = null; }
  function ponerAviso(texto) {
    quitarAviso();
    L.aviso = { fase: (ilConocido().il || {}).fase, texto };
    L.avisoT = setTimeout(() => { quitarAviso(); pintarLocales(); }, AVISO_LOCAL_MS);
  }

  async function accionLocal(que) {
    if (L.pidiendo) return;
    L.pidiendo = true;
    quitarAviso();
    if (que === "quitar" && PIEZAS_AJ.res) ponerResLocal(PIEZAS_AJ, "", "");
    pintarLocales();
    let r = null;
    try { r = await pedir(RUTAS_LOCAL[que], {}); }
    catch (e) { ponerAviso(e.message); }
    L.pidiendo = false;
    if (r && r.estado && r.estado.fase) ponerLocal(r.estado);
    else pintarLocales();
  }

  function ponerResLocal(p, t, tono) { if (p.res) { p.res.textContent = t; p.res.className = "aj-res" + (tono ? " " + tono : ""); } }

  async function probarLocal(p) {
    if (L.probando || L.pidiendo) return;
    L.probando = true;
    pintarLocales();
    ponerResLocal(p, PROBANDO_LOCAL, "");
    let t = "";
    let tono = "mal";
    try {
      const r = await pedir("/api/asistente/probar", { servicio: "local" });
      t = resultadoProbarLocal(r);
      tono = r.ok ? "bien" : "mal";
    } catch (e) { t = "⚠ " + e.message; }
    L.probando = false;
    ponerResLocal(p, t, tono);
    pintarLocales();
    leerEstado();
  }

  async function usarLocal(p) {
    p.usar.disabled = true;          // (hasta que conteste: no se cambia dos veces)
    try { nuevoEstado(await pedir("/api/asistente/claves", { servicio: "local", usar: p.usar.checked })); }
    catch (e) { p.usar.checked = !p.usar.checked; ponerResLocal(p, "⚠ " + e.message, "mal"); }
    pintarLocales();
  }

  // «Quitar» pide dos clics: luego habría que volver a bajarlo todo
  function quitarLocal() {
    if (L.pidiendo) return;
    if (!L.armado) {
      L.armado = setTimeout(() => { L.armado = null; pintarLocales(); }, 4000);
      pintarLocales();
      return;
    }
    clearTimeout(L.armado);
    L.armado = null;
    accionLocal("quitar");
  }

  function conectarLocal(p) {
    p.instalar.addEventListener("click", () => accionLocal("instalar"));
    p.cancelar.addEventListener("click", () => accionLocal("cancelar"));
    if (p.usar) p.usar.addEventListener("change", () => usarLocal(p));
    if (p.probar) p.probar.addEventListener("click", () => probarLocal(p));
    if (p.quitar) p.quitar.addEventListener("click", quitarLocal);
  }
  conectarLocal(PIEZAS_AJ);

  // ------------------------------------------------------------------ cerrar la ventana

  window.addEventListener("beforeunload", (e) => {
    if (S.ocupada) { e.preventDefault(); e.returnValue = ""; }
  });
  window.addEventListener("pagehide", () => {
    try { fetch("/api/adios", { method: "POST", keepalive: true, headers: { "X-Token": TOKEN },
      body: "{}" }); } catch (e) { /* da igual */ }
  });

  // ------------------------------------------------------------------ arranque

  ponerModo(S.modo);
  botones();
  pestana(guardado("sa-pestana", "asistente"));
  ajustarAlto();
  (async () => {
    const e = await leerEstado();
    await refrescarLista();
    const trabajando = e && e.ocupado ? e.ocupado.conv : null;
    const ultima = trabajando || guardado("sa-conv", "");
    if (ultima && /^[a-f0-9]{12}$/.test(ultima)) await abrirConv(ultima);
    else vistaNueva();
  })();
  setInterval(() => { if (S.conv && !S.ocupada && document.visibilityState !== "hidden") ponerseAlDia(); else leerEstado(); }, 20000);
})();
