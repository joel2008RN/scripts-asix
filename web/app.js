"use strict";
const TOKEN = document.querySelector('meta[name="token"]').content;
const $ = (id) => document.getElementById(id);
let SPEC = null;       // la tabla del lenguaje: la da el servidor (/api/spec), aquí no hay ninguna copia
const BASEVARS = ["ALUMNE", "COGNOM", "INICIALS", "USUARI"];
const HEAD = ["modul", "ra", "professor", "curs"];   // el resto de la cabecera (además de «practica» y «titol»)
// ejemplos que se ven en el campo vacío (paso:número de argumento)
const EX = { "titol:0": "1.a", "vm:0": "kali", "vm:1": "Kali Linux", "pregunta:0": "IP_KALI", "ip_de:0": "IP_META", "ip_de:1": "meta",
  "ip_de:2": "Metasploitable 2", "xarxa_nat:0": "ISO1", "xarxa_nat:1": "22.22.22.0/24", "connecta_xarxa:0": "ISO1",
  "llegeix:0": "IP_VM", "clic_icona:1": "dalt dreta", "tecla:0": "ctrl+c, Return, Tab, alt+F4…" };
// lo que se ve en las listas, con la palabra del código y su significado
const OPT = { avall: "avall (hacia abajo)", amunt: "amunt (hacia arriba)", sobre: "sobre (encima del texto)", sota: "sota (debajo)",
  esquerra: "esquerra (a la izquierda)", dreta: "dreta (a la derecha)", dins: "dins (dentro del campo)", afegeix: "afegeix (añadir al final)",
  finestra: "finestra (la ventana de delante)", terminal: "terminal", tot: "tot (la pantalla entera)", admin: "admin (como administrador)",
  "powershell admin": "powershell admin" };
const TEXTAREA = ["text", "context", "captura_vm", "captura"];      // pasos cuyo argumento «text» es un párrafo

let doc = blank();
let sel = -1;          // paso seleccionado
let last = null;       // última respuesta del servidor al guardar
let run = { status: "idle" };
let editing = false;   // false = solo ejecutor (pasos de solo lectura)
let seq = 0, timer = null, promptKey = "", screenUrl = null, vmsOn = [], iaUso = null, adopted = false, palGroup = "ordres";

function blank() { return { id: null, practica: "", titol: "", modul: "", ra: "", professor: "", curs: "", steps: [] }; }
const info = (fn) => SPEC.spec[fn] || { nombre: fn, args: [], ajuda: "", grup: "altres" };      // un paso que ya no existe no rompe la lista
const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);
const busy = () => run.status === "running" || run.status === "waiting";

async function api(path, body) {
  const opt = { headers: { "X-Token": TOKEN } };
  if (body !== undefined) { opt.method = "POST"; opt.body = JSON.stringify(body); }
  const r = await fetch(path, opt);
  if (r.status === 403) { location.reload(); throw new Error("Recargando…"); }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || "Algo ha fallado.");
  return d;
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

// ---------------------------------------------------------------- lista lateral y datos

async function refreshList(fillSettings) {
  const s = await api("/api/state");
  vmsOn = s.vms;
  iaUso = s.ia_uso;
  const list = $("list");
  list.replaceChildren();
  if (!s.docs.length) list.append(el("div", "f", "Aún no hay ninguna."));
  for (const d of s.docs) {
    const item = el("div", "item" + (doc.id === d.id ? " on" : ""));
    const open = el("button", "open");
    open.append(el("span", "t", d.titol || d.practica || "Sin título"), el("span", "f", d.practica || ""));
    open.onclick = () => openDoc(d.id);
    const del = el("button", "del", "✕");
    del.title = "Quitar de la lista";
    del.onclick = async () => {
      if (!confirm("¿Quitar esta práctica de la lista?")) return;
      await api("/api/delete", { id: d.id });
      if (doc.id === d.id) load(blank()); else refreshList();
    };
    item.append(open, del);
    list.append(item);
  }
  if (fillSettings) {
    for (const k of BASEVARS) $("s_" + k).value = s.student[k] || "";
    $("s_layout").value = s.layout;
    $("s_onfail").value = s.onfail;
    $("s_verify").checked = !!s.verify;
    $("s_uac").checked = s.uac_auto !== false;
    $("s_latido").checked = s.latido !== false;
    $("s_reiniciar").value = s.reiniciar || "preguntar";
    $("s_plantilla").value = s.plantilla || "";
    tplNote(s.plantilla_ok);
    renderIa(s.ia);
    if (!s.student.ALUMNE) $("settings").open = true;
  }
  const box = $("envbox");
  box.replaceChildren();
  box.append(el("div", s.vms.length ? "note good" : "note",
    s.vms.length ? "VM encendida: " + s.vms.join(", ") : "No hay ninguna máquina virtual encendida en VirtualBox."));
  if (s.eye) box.append(el("div", "note good", "Modelo local para encontrar iconos: instalado (se enciende solo cuando hace falta)."));
}

$("s_save").onclick = async () => {
  const student = {};
  for (const k of BASEVARS) student[k] = $("s_" + k).value;
  const r = await api("/api/settings", { student, layout: $("s_layout").value, onfail: $("s_onfail").value, verify: $("s_verify").checked,
    uac_auto: $("s_uac").checked, latido: $("s_latido").checked, reiniciar: $("s_reiniciar").value,
    plantilla: $("s_plantilla").value.trim() });
  await refreshList(true);
  tplNote(r.plantilla_ok);
  $("s_save").textContent = "Guardado ✓";
  setTimeout(() => { $("s_save").textContent = "Guardar datos"; }, 1500);
};

function tplNote(ok) {
  $("s_tplnote").textContent = ok === false ? "No puedo abrir ese archivo como plantilla: el documento saldrá con el formato de la aplicación." : "";
}

$("s_pick").onclick = async () => {
  try {
    const r = await api("/api/pickfile", {});
    if (r.path) { $("s_plantilla").value = r.path; $("s_tplnote").textContent = "Pulsa «Guardar datos» para usarla."; }
    else if (r.why) $("s_tplnote").textContent = r.why;
  } catch (e) { $("s_tplnote").textContent = e.message; }
};

// ---------------------------------------------------------------- práctica y pasos

function load(d) {
  doc = { ...blank(), ...d }; sel = -1; last = null;
  for (const st of doc.steps) {      // cada paso lleva todos sus argumentos, aunque estén vacíos
    st.a = Array.isArray(st.a) ? st.a : [];
    while (st.a.length < info(st.fn).args.length) st.a.push("");
  }
  $("practica").value = doc.practica || "";
  $("titol").value = doc.titol || "";
  for (const k of HEAD) $(k).value = doc[k] || "";
  renderSteps();
  refreshList();
  return build();
}

async function openDoc(id) { load(await api("/api/doc?id=" + id)); }

const definesVar = (st) => { const a = info(st.fn).args[0]; return !!a && a.tipus === "var"; };

function renderVars() {
  const names = [...BASEVARS, ...SPEC.vars_app, ...doc.steps.filter((s) => definesVar(s) && s.a[0]).map((s) => s.a[0].trim())];
  $("varlist").replaceChildren(...[...new Set(names)].map((n) => el("code", "", "$" + n)));
}

// un campo del paso: su nombre arriba y, debajo, lo que se escribe o se elige
function field(st, i, k, a) {
  const label = el("label", "fld");
  const text = a.etiqueta ? cap(a.etiqueta) : a.nom;
  const nice = SPEC.raton.includes(st.fn) && ["x", "y"].includes(a.nom) ? `${a.nom.toUpperCase()} (0 a 100 %)` : text;
  label.append(el("small", "", nice + (a.opcional ? " (opcional)" : "")));
  const set = (v) => { st.a[k] = v; if (k === 0 && definesVar(st)) renderVars(); schedule(); };
  let inp;
  const open = a.tipus === "tria" && a.opcions.some((o) => o.endsWith("…"));
  if (a.tipus === "tria" && !open) {      // lista cerrada: si el código trae un valor que no está (un alias de la versión 1), se conserva
    inp = el("select");
    const cur = st.a[k] || "";
    const opts = [["", a.opcional ? "(sin indicar)" : "Elige…"], ...a.opcions.map((o) => [o, OPT[o] || o])];
    if (cur && !a.opcions.includes(cur)) opts.push([cur, cur]);
    for (const [v, t] of opts) { const o = el("option", "", t); o.value = v; inp.append(o); }
    inp.value = cur;
    inp.disabled = !editing;
    inp.onchange = () => set(inp.value);
    label.classList.add("f-m");
  } else {
    inp = el(TEXTAREA.includes(st.fn) && a.nom === "text" ? "textarea" : "input");
    const kind = inp.tagName === "TEXTAREA" ? "t" : a.tipus === "num" ? "n" : a.tipus === "id" ? "s" : a.tipus === "var" ? "v" : open ? "m" : "l";
    label.classList.add("f-" + kind);
    if (kind === "t") inp.rows = 2;
    if (kind === "n") inp.inputMode = "decimal";
    if ((SPEC.orden.includes(st.fn) || ["linia", "escriu", "tecleja"].includes(st.fn)) && k === 0) inp.classList.add("mono");
    inp.placeholder = EX[st.fn + ":" + k] || "";
    inp.value = st.a[k] || "";
    inp.readOnly = !editing;
    if (open) {
      const dl = el("datalist");
      dl.id = `dl-${i}-${k}`;
      a.opcions.forEach((o) => { const d = el("option"); d.value = o.slice(0, -1); dl.append(d); });
      inp.setAttribute("list", dl.id);
      label.append(dl);
    }
    inp.oninput = () => set(inp.value);
  }
  inp.title = a.etiqueta || a.nom;
  inp.onfocus = () => select(i);
  label.append(inp);
  return label;
}

// la condición del paso (siempre, si falla…, si se ve…) y la ventana donde buscar
function condRow(st, i) {
  const spec = info(st.fn), row = el("div", "condrow");
  const free = !SPEC.sin_condicion.includes(st.fn);
  if (editing && free) {
    const c = el("select", "cond");
    c.setAttribute("aria-label", `Condición del paso ${i + 1}`);
    const opts = [["", "siempre"]];
    for (const [k, v] of Object.entries(SPEC.condiciones)) {
      if (k === "falla" && i === 0 && st.c !== "falla") continue;      // el primer paso no tiene «anterior»
      opts.push([k, v.nombre + (k === "falla" ? "" : " el texto…")]);
    }
    for (const [v, t] of opts) { const o = el("option", "", t); o.value = v; c.append(o); }
    c.value = st.c || "";
    c.onchange = () => { st.c = c.value; if (!st.c) { delete st.c; delete st.ct; } else if (st.c === "falla") delete st.ct; changed(); };
    row.append(c);
    if (st.c && st.c !== "falla") {
      const t = el("input", "f-m");
      t.setAttribute("aria-label", "Texto de la condición");
      t.placeholder = st.c === "surt" ? "Texto que tiene que salir en la última orden" : "Texto que se ve en la pantalla de la VM";
      t.value = st.ct || "";
      t.oninput = () => { st.ct = t.value; schedule(); };
      t.onfocus = () => select(i);
      row.append(t);
    }
  } else if (st.c) {
    const name = st.c === "falla" ? "↳ plan B, si falla el anterior:" : `↳ solo ${SPEC.condiciones[st.c] ? SPEC.condiciones[st.c].nombre : st.c} «${st.ct || ""}»:`;
    row.append(el("span", "condtag", name));
  }
  if (SPEC.dins.includes(st.fn) && (editing || st.w)) {      // `dins`: buscar solo dentro de la ventana con ese título
    const w = el("label", "fld f-m");
    w.append(el("small", "", "Solo dentro de la ventana (opcional)"));
    const t = el("input");
    t.placeholder = "Título de la ventana";
    t.value = st.w || "";
    t.readOnly = !editing;
    t.oninput = () => { st.w = t.value; if (!st.w) delete st.w; schedule(); };
    t.onfocus = () => select(i);
    w.append(t);
    row.append(w);
  }
  return row.children.length ? row : null;
}

function renderSteps(focus) {
  const box = $("steps");
  box.replaceChildren();
  if (!doc.steps.length && editing) {
    box.append(el("div", "empty", "Añade pasos con los botones de abajo. El ejecutor los hará en este orden."));
  }
  if (!doc.steps.length && !editing) {
    const e = el("div", "pastebox");
    const ta = el("textarea");
    ta.rows = 12;
    ta.placeholder = 'PRACTICA="ISO-A2.3"\nTITOL="..."\n\ncontext "..."\nexecuta "..."\nclic_text "..."\n...\nfinal';
    const go = el("button", "primary", "Preparar práctica");
    go.onclick = () => { if (ta.value.trim()) importText(ta.value); };
    e.append(el("h1", "", "Pega el código de la práctica"),
      el("p", "", "El que escribe el Asistente (pestaña «Asistente») o el de la skill «codi-practica-asix». Después pulsa Ejecutar y la aplicación hace la práctica en la máquina virtual."),
      ta, go);
    box.append(e);
  }
  doc.steps.forEach((st, i) => {
    const spec = info(st.fn);
    const row = el("div", "step k-" + st.fn + " g-" + spec.grup + (i === sel ? " sel" : "") + (st.c === "falla" ? " planb" : ""));
    row.dataset.i = i;
    row.onclick = () => select(i);
    const tag = el("span", "tag", spec.nombre);
    tag.title = st.fn;
    row.append(tag);
    const ins = el("div", "ins");
    const cond = condRow(st, i);
    if (cond) ins.append(cond);
    spec.args.forEach((a, k) => ins.append(field(st, i, k, a)));
    if (editing && SPEC.raton.includes(st.fn)) {
      const b = el("button", "", "Elegir en la pantalla");
      b.onclick = () => pickPoint(i);
      ins.append(b);
    }
    row.append(ins);
    const tools = el("div", "tools");
    const tool = (txt, title, fn) => {
      const b = el("button", "", txt);
      b.title = title;
      b.setAttribute("aria-label", `${title} el paso ${i + 1}`);
      b.onclick = (e) => { e.stopPropagation(); fn(); };
      tools.append(b);
    };
    tool("↑", "Subir", () => move(i, -1));
    tool("↓", "Bajar", () => move(i, 1));
    tool("⧉", "Duplicar", () => { doc.steps.splice(i + 1, 0, { ...st, a: [...st.a] }); sel = i + 1; changed(sel); });
    tool("✕", "Borrar", () => { doc.steps.splice(i, 1); sel = Math.min(sel, doc.steps.length - 1); changed(); });
    row.append(tools, el("div", "help", spec.ajuda), el("div", "err"), el("div", "aimark"));
    box.append(row);
  });
  renderVars();
  if (focus !== undefined) {
    const r = box.children[focus];
    if (r) { r.scrollIntoView({ block: "nearest" }); const f = r.querySelector("input,textarea"); if (f) f.focus(); }
  }
  markProblems();
  markRun();
}

function setMode(on) {
  editing = on;
  document.body.classList.toggle("view", !on);
  $("edit").textContent = on ? "Terminar edición" : "Editar pasos";
  for (const k of ["practica", "titol", ...HEAD]) $(k).readOnly = !on;
  renderSteps();
}

function select(i) {
  sel = i;
  for (const r of $("steps").querySelectorAll(".step")) r.classList.toggle("sel", Number(r.dataset.i) === i);
  renderButtons();
}

function move(i, d) {
  const j = i + d;
  if (j < 0 || j >= doc.steps.length) return;
  [doc.steps[i], doc.steps[j]] = [doc.steps[j], doc.steps[i]];
  sel = j; changed(j);
}

function add(fn, args) {
  const n = info(fn).args.length;
  const st = { fn, a: Array.from({ length: n }, (_, k) => (args && args[k]) || "") };
  const at = sel >= 0 && sel < doc.steps.length ? sel + 1 : doc.steps.length;
  doc.steps.splice(at, 0, st);
  sel = at;
  return at;
}

function changed(focus) { renderSteps(focus); schedule(); }
function schedule() { clearTimeout(timer); timer = setTimeout(build, 350); }

async function build() {
  clearTimeout(timer);
  doc.practica = $("practica").value; doc.titol = $("titol").value;
  for (const k of HEAD) doc[k] = $(k).value;
  if (!doc.id && !doc.practica && !doc.titol && !doc.steps.length) { last = null; renderHead(); return; }
  const mine = ++seq;
  const r = await api("/api/save", { doc });
  if (mine !== seq) return;
  const fresh = !doc.id;
  doc.id = r.id; last = r;
  renderHead(); markProblems();
  if (fresh) refreshList();
}

function markProblems() {
  const rows = $("steps").querySelectorAll(".step");
  rows.forEach((r) => { r.classList.remove("bad", "warn"); r.querySelector(".err").textContent = ""; });
  if (!last) return;
  const put = (list, cls) => list.forEach((p) => {
    const r = rows[p.step];
    if (!r) return;
    r.classList.add(cls);
    const e = r.querySelector(".err");
    e.textContent = (e.textContent ? e.textContent + " " : "") + p.msg;
  });
  if (editing) put(last.warnings, "warn");
  put(last.errors, "bad");
}

function renderHead() {
  $("fname").textContent = doc.titol || doc.practica || "Sin práctica";
  const prob = $("problems");
  prob.replaceChildren();
  $("code").textContent = last ? last.code : "";
  if (!last) { $("fmeta").textContent = "Pega el código para empezar."; renderButtons(); return; }
  const s = last.stats;
  $("fmeta").textContent = `${doc.steps.length} pasos · ${s.auto + s.manual} capturas · ${s.preguntes.length} preguntas`;
  const general = last.errors.filter((e) => e.step < 0);
  const inSteps = new Set(last.errors.filter((e) => e.step >= 0).map((e) => e.step)).size;
  general.forEach((e) => prob.append(el("div", "p bad", e.msg)));
  if (inSteps) prob.append(el("div", "p bad", `${inSteps} paso(s) con errores: están marcados en rojo. Pulsa «Editar pasos» para corregirlos.`));
  renderButtons();
}

// ---------------------------------------------------------------- ejecución

function renderButtons() {
  const ready = !!(last && !last.errors.length && doc.steps.length);
  $("run").hidden = busy();
  $("stop").hidden = !busy();
  $("run").disabled = !ready;
  $("runfrom").hidden = busy() || !ready || sel < 1;
  if (sel >= 1) $("runfrom").textContent = `▶ Desde el paso ${sel + 1}`;
  $("edit").disabled = busy();
}

// ¿el Run de ahora es de la práctica abierta? Las mini-prácticas del Asistente (una orden suelta) no tienen id: sin esto,
// con Código vacío (doc.id también sin id) se pintaban como si fueran suyas, con su tarjeta final y su Word ya borrado
function ownRun() { return !!run.doc && run.doc === doc.id; }

function markRun() {
  const mine = ownRun();
  $("steps").querySelectorAll(".step").forEach((r) => {
    const i = Number(r.dataset.i);
    r.classList.toggle("cur", mine && busy() && run.i === i);
    r.classList.toggle("ok", mine && (run.done || []).includes(i));
    r.classList.toggle("parked", mine && (run.pendientes || []).some((p) => p.i === i));      // (lo dejado para el final)
    const v = mine && run.ai ? run.ai[i] : null;      // lo que ha dicho la IA de este paso
    const m = r.querySelector(".aimark");
    m.className = "aimark" + (v ? " v-" + v[0].toLowerCase() : "");
    m.textContent = !v ? "" : v[0] === "OK" ? "IA ✓ bien" : (v[0] === "FALLO" ? "IA ✗ " : "IA ? ") + (v[1] || (v[0] === "FALLO" ? "no ha salido bien" : "no lo tiene claro"));
  });
  if (mine && busy()) {
    const cur = $("steps").querySelector(".step.cur");
    if (cur) cur.scrollIntoView({ block: "nearest" });
  }
}

// cada tarjeta se contesta una sola vez, y no en el primer medio segundo después de salir: así el segundo clic de un
// doble clic no contesta también la pregunta siguiente (el servidor, además, descarta la respuesta a una tarjeta que ya no está)
let sentPid = null, shownPid = null, cardAt = 0;
const answer = (value) => {
  const pid = run.pid;
  if (pid == null || pid === sentPid || Date.now() - cardAt < 500) return;
  sentPid = pid;
  const bs = [...$("prompt").querySelectorAll("button")];
  bs.forEach((b) => { b.disabled = true; });
  return api("/api/run/answer", { value, pid }).catch(() => { sentPid = null; bs.forEach((b) => { b.disabled = false; }); });
};

// ---------------------------------------------------------------- tarjeta final (P3: solo lo que el alumno tiene que mirar)

// el título del apartado del paso i (contando desde 0): el último «titol» que hay antes de él en el documento
function sectionOf(i) {
  for (let k = Math.min(i, doc.steps.length - 1); k >= 0; k--) {
    const s = doc.steps[k];
    if (s && s.fn === "titol") return String(s.a[1] || s.a[0] || "").trim();
  }
  return "";
}

// el paso (desde 0) del que dependía uno que no se ha hecho: «por» del motor o, si no viene, lo que dice su mensaje
function rootOf(x) {
  if (Number.isInteger(x.por)) return x.por;
  const m = /^dependía del paso (\d+)/.exec(String(x.msg || ""));
  return m ? Number(m[1]) - 1 : null;
}

// [5, 6] → «los pasos 6 y 7»; [5] → «el paso 6» (llegan contando desde 0)
function stepsText(list) {
  const n = list.map((k) => k + 1);
  return n.length === 1 ? `el paso ${n[0]}` : `los pasos ${n.slice(0, -1).join(", ")} y ${n[n.length - 1]}`;
}

// una línea por fallo de verdad, con los que no se hicieron por su culpa al lado (el número de la cabecera cuenta solo los
// que fallaron por sí mismos); los pasos que se dieron por buenos solo porque lo dijo la IA («sin comprobar»: la cabecera
// ya no es verde); los avisos sin repetir (mismo paso y mismo texto) y sin lo que ya dice el fallo de su paso; en
// positivo, los pasos que salieron con ayuda de la IA; y lo interno del registro, plegado en «Ver detalles»
// (desatasco) lo que se ha dejado para el final, en una línea («Lo dejo para el final: pasos 3, 4»), o la segunda vuelta
// mientras se hace; "" si no hay nada
function parkedText(run) {
  const p = run.pendientes || [];
  if (!p.length) return "";
  const nums = p.map((x) => x.i + 1).sort((a, b) => a - b);
  const list = nums.length === 1 ? `al paso ${nums[0]}, que había` : `a los pasos ${nums.join(", ")}, que había`;
  if (run.vuelta >= 2) return `Segunda vuelta: vuelvo ${list} dejado para el final.`;
  return `Lo dejo para el final: ${nums.length === 1 ? "paso" : "pasos"} ${nums.join(", ")}. Sigo con lo que no depende `
    + "de ellos y, al acabar, les doy otra vuelta.";
}

function finalCard(box, run) {
  const NOTES_MAX = 12;
  const pasos = (n) => (n === 1 ? "1 paso" : `${n} pasos`);
  // ¿el aviso dice lo mismo que el fallo (o la duda) de su paso? Entonces sobra: ese paso ya sale arriba con su frase
  const repeats = (a, b) => !!a && !!b && (a === b || a.includes(b) || b.includes(a));
  // lo que dice la propia IA de un paso («IA (…): …», «La IA cree que…»): en un paso fallado o sin comprobar, sobra
  const fromAi = (m) => /^(La )?IA\b/.test(m);
  const f = run.failed || [];
  const bad = new Set(f.map((x) => x.i));
  const deps = new Map();
  const roots = [];
  for (const x of f) {
    const r = rootOf(x);
    if (r !== null && r !== x.i && bad.has(r)) {
      if (!deps.has(r)) deps.set(r, []);
      deps.get(r).push(x.i);
    } else roots.push(x);
  }
  const dud = (run.dudosos || []).filter((x) => !bad.has(x.i));
  const doubtful = new Set(dud.map((x) => x.i));
  // (A1) con pasos sin comprobar la cabecera no es verde: «◐ Terminada, con N pasos sin comprobar»
  const fails = `${roots.length} paso(s) que no han salido`;
  const head = !dud.length ? (roots.length ? `✅ Práctica terminada, con ${fails}` : "✅ Práctica terminada")
    : `◐ Terminada, con ${roots.length ? `${fails} y ` : ""}${pasos(dud.length)} sin comprobar`;
  box.append(el("div", "q", head), el("div", "sub", run.result));
  // (desatasco) si se ha dado la segunda vuelta, se dice; y cada paso no hecho, con su porqué en llano
  if (run.vuelta >= 3) box.append(el("div", "sub", "He dado una segunda vuelta a lo que había dejado para el final."));
  for (const x of roots) {
    const title = sectionOf(x.i);
    const also = deps.has(x.i) ? `, y por eso tampoco ${stepsText(deps.get(x.i))}` : "";
    const why = x.porque ? ` (por qué: ${x.porque})` : "";
    const again = x.otra_vez ? "; lo he vuelto a intentar al final" : "";
    box.append(el("div", "sub", `Paso ${x.i + 1}${title ? ` (${title})` : ""}: ${x.msg}${why}${also}${again}`));
  }
  for (const x of dud) box.append(el("div", "sub", `Paso ${x.i + 1}: ${x.msg}`));
  if (f.length || dud.length) box.append(el("div", "sub", "Revisa esos pasos en la VM y las capturas del documento."));
  const helped = (run.ayudados || []).filter((k) => !bad.has(k) && !doubtful.has(k)).length;
  if (helped) box.append(el("div", "sub", helped === 1 ? "1 paso ha necesitado ayuda de la IA y ha salido bien"
    : `${helped} pasos han necesitado ayuda de la IA y han salido bien`));
  if (run.ai_summary) box.append(el("div", "sub aisum", run.ai_summary));
  const failMsg = new Map(f.map((x) => [x.i, String(x.msg || "")]));
  const doubtMsg = new Map(dud.map((x) => [x.i, String(x.msg || "")]));
  const seen = new Set();
  const notes = (run.notes || []).filter((x) => {
    const m = String(x.msg || ""), key = `${x.i}\u0000${m}`;
    if (seen.has(key)) return false;
    seen.add(key);
    if (bad.has(x.i) && (fromAi(m) || repeats(m, failMsg.get(x.i)))) return false;
    return !(doubtful.has(x.i) && (fromAi(m) || repeats(m, doubtMsg.get(x.i))));
  });
  if (notes.length) box.append(el("div", "sub", `Avisos para repasar (${notes.length}):`));
  notes.slice(0, NOTES_MAX).forEach((x) => box.append(el("div", "sub", `· Paso ${x.i + 1}: ${x.msg}`)));
  if (notes.length > NOTES_MAX) box.append(el("div", "sub", `…y ${notes.length - NOTES_MAX} más`));
  const inside = run.internos || (run.log || []).filter((x) => x.kind === "ia");
  if (inside.length) {
    const det = el("details", "detalles");
    det.append(el("summary", "", "Ver detalles"));
    inside.slice(-80).forEach((x) => det.append(el("div", "", `Paso ${x.i + 1}: ${x.msg}`)));
    box.append(det);
  }
}

function renderPrompt() {
  const p = busy() ? run.prompt : null;
  const key = JSON.stringify(p) + run.pid + run.status + (run.result || "") + (run.doc || "");
  if (key === promptKey) return;
  promptKey = key;
  if (p && run.pid !== shownPid) { shownPid = run.pid; cardAt = Date.now(); }
  document.title = p ? "Te toca a ti · Scripts ASIX" : "Scripts ASIX";      // si la ventana está detrás, la pestaña avisa
  $("screen").classList.toggle("pick", !!p && p.kind === "icona");
  const mark = $("guess");          // dónde cree el modelo local que está el icono
  mark.hidden = !(p && p.kind === "icona" && p.guess);
  if (!mark.hidden) { mark.style.left = p.guess.x * 100 + "%"; mark.style.top = p.guess.y * 100 + "%"; }
  const box = $("prompt");
  const hadFocus = box.contains(document.activeElement);      // la tarjeta se repinta al cambiar un estado: que el teclado no se pierda
  box.replaceChildren();
  box.className = "";
  box.hidden = false;
  const btns = el("div", "btns");
  const btn = (txt, value, cls) => { const b = el("button", cls || "", txt); b.onclick = () => answer(value); btns.append(b); return b; };
  if (!p) {
    if (run.status === "done" && ownRun()) {
      finalCard(box, run);
      const b = el("button", "primary", "Abrir la carpeta del documento");
      b.onclick = () => api("/api/folder", {});
      btns.append(b); box.append(btns);
    } else if (run.status === "stopped" && ownRun()) {
      box.append(el("div", "q", "⏹ Práctica parada"),
        el("div", "sub", "Para seguir, elige un paso en la lista y pulsa «Desde el paso…», o empieza de nuevo con «Ejecutar»."));
    } else if (run.status === "error" && ownRun()) {
      const e = [...(run.log || [])].reverse().find((x) => x.kind === "error");
      box.classList.add("error");
      box.append(el("div", "q", "⚠ La práctica se ha parado por un error"), el("div", "sub", e ? e.msg : ""),
        el("div", "sub", "Mira la pantalla de la máquina, arréglalo si hace falta y vuelve a empezar desde el paso que toque."));
    } else box.hidden = true;     // mientras trabaja, lo que hace se ve en la franja de «Ahora»
    return;
  }
  if (p.kind === "espera") {
    // la app espera MIRANDO y sigue sola: una tarjeta grande pero baja, que no tapa la imagen de la máquina
    box.classList.add("espera");
    box.append(el("div", "q big", "👉 " + p.text));
    if (p.cmd) {      // la orden exacta del guion (la tarjeta de «esto hazlo tú»), para copiarla
      box.append(el("pre", "sub", p.cmd));
      const c = el("button", "small", "Copiar la orden");
      c.onclick = () => navigator.clipboard.writeText(p.cmd);
      btns.append(c);
    }
    if ((p.machines || []).length) box.append(chips(p.machines));
    if (!/sigo sola/i.test(p.text)) box.append(el("div", "sub", "Sigo sola en cuanto acabes."));
    const b = el("button", "small", "Continuar");
    b.title = "Solo si ya lo has hecho y la aplicación no se ha dado cuenta";
    b.onclick = () => answer(true);
    btns.append(b);
  } else if (p.kind === "manual") {
    box.append(el("div", "q", "👉 " + p.text));
    btn("Hecho, continuar", true, "primary");
  } else if (p.kind === "pregunta") {
    box.append(el("div", "q", "✍ " + p.text));
    const inp = el("input");
    inp.onkeydown = (e) => { if (e.key === "Enter" && inp.value.trim()) answer(inp.value); };
    box.append(inp);
    const b = el("button", "primary", "Aceptar");
    b.onclick = () => { if (inp.value.trim()) answer(inp.value); };
    btns.append(b);
    setTimeout(() => inp.focus(), 0);
  } else if (p.kind === "vm") {
    box.append(el("div", "q", "🖥 " + p.text));
    p.options.forEach((o) => btn(o, o));
  } else if (p.kind === "captura") {
    box.append(el("div", "q", "📸 Prepara la pantalla: " + p.text),
      el("div", "sub", "Cuando la VM muestre lo que toca, pulsa el botón. Si la captura es de otra ventana (por ejemplo VirtualBox), haz la captura con el portátil y pégala aquí con Ctrl+V."));
    btn("Capturar la VM ahora", { mode: "vm" }, "primary");
  } else if (p.kind === "icona") {
    box.append(el("div", "q", "🎯 " + p.text));
    if ((p.labels || []).length) box.append(el("div", "sub", "Nombres que sí he podido leer: " + p.labels.join(" · ")));
    if (p.guess) btn("Sí, es ese", { x: p.guess.x, y: p.guess.y }, "primary");
    btn("No está en la pantalla", "no");
    setTimeout(() => box.scrollIntoView({ block: "start", behavior: "smooth" }), 50);   // que se vean la pregunta y la VM
  } else if (p.kind === "error") {
    box.classList.add("error");
    box.append(el("div", "q", "⚠ " + p.text), el("div", "sub", "Puedes arreglarlo tú en la VM y seguir."));
    btn("Reintentar", "retry", "primary");
    if (p.escape) btn("Pulsar Escape y reintentar", "escape");
    btn("Ya lo he hecho yo, seguir", "skip");
    btn("Parar", "stop");
  }
  box.append(btns);
  if (hadFocus) { const f = box.querySelector("button, input"); if (f) f.focus(); }
}

// ---------------------------------------------------------------- qué hace ahora, máquinas y uso de la IA

const NOW_LIMIT = 90;
const clip = (t) => (t.length > NOW_LIMIT ? t.slice(0, NOW_LIMIT) + "…" : t);

// una máquina de la práctica con su estado: el símbolo y el texto dicen lo mismo que el color
function chip(m) {
  const state = m.estado || "";
  const tone = state === "lista" ? ["ok", "✓"] : /inicies sesión|tu contraseña/.test(state) ? ["you", "👉"] : /^(no |apagada)/.test(state) ? ["bad", "⚠"] : ["wait", "…"];
  const e = el("span", "chip " + tone[0]);
  e.append(el("span", "sym", tone[1]), el("b", "", m.name), el("span", "", state ? " · " + state : ""));
  return e;
}

function chips(list) {
  const box = el("div", "chips");
  list.forEach((m) => box.append(chip(m)));
  return box;
}

function renderNow() {
  const box = $("now");
  box.hidden = !busy();
  if (!busy()) return;
  const mine = ownRun(), st = mine ? doc.steps[run.i] : null;
  const n = mine ? doc.steps.length : 0;
  const head = (n ? `Paso ${run.i + 1} de ${n}` : "Trabajando") + (run.vm ? ` · en «${run.vm}»` : "");
  const what = st ? info(st.fn).nombre + (st.a[0] ? `: ${clip(st.a[0])}` : "") : "";
  const lastLog = (run.log || []).slice(-1)[0];
  const parked = mine ? parkedText(run) : "";      // (desatasco) lo dejado para el final, o la segunda vuelta
  box.replaceChildren(el("div", "q", head), ...(what ? [el("div", "sub", what)] : []),
    ...(parked ? [el("div", "sub parked", parked)] : []),
    ...(lastLog && run.status === "running" ? [el("div", "sub soft", clip(lastLog.msg))] : []));
}

function renderFleet() {
  const box = $("fleet");
  const list = run.machines || [], ia = run.ia && run.ia.hoy !== undefined ? run.ia : iaUso;
  const useIa = ia && (ia.hoy > 0 || busy());
  box.hidden = !list.length && !useIa;
  if (box.hidden) return;
  box.replaceChildren();
  if (list.length) box.append(chips(list));
  if (useIa) {
    const full = ia.tope && ia.hoy >= ia.tope * 0.8;
    box.append(el("div", "ia" + (full ? " bad" : ""), `IA hoy: ${ia.hoy}${ia.tope ? " de " + ia.tope : ""} llamadas` + (full ? " (casi sin cupo)" : "")));
  }
}

// cuando el programa no encuentra un icono, el alumno lo señala con un clic sobre la imagen de la VM
$("screen").addEventListener("click", (e) => {
  if (!(busy() && run.prompt && run.prompt.kind === "icona")) return;
  const r = $("screen").getBoundingClientRect();
  answer({ x: (e.clientX - r.left) / r.width, y: (e.clientY - r.top) / r.height });
});

document.addEventListener("paste", async (e) => {
  if (!(busy() && run.prompt && run.prompt.kind === "captura")) return;
  const f = [...e.clipboardData.files].find((x) => x.type.startsWith("image/"));
  if (!f) return;
  e.preventDefault();
  const r = new FileReader();
  r.onload = () => answer({ image: r.result.split(",")[1] });
  r.readAsDataURL(f);
});

// las mini-prácticas del Asistente (una orden suelta, mirar la pantalla) no tienen id: su registro no es de Código
function renderLog() {
  const box = $("log");
  box.replaceChildren(...(run.doc ? run.log || [] : []).slice(-40).map((l) => el("div", l.kind, `${l.i + 1}. ${l.msg}`)));
}

// si la app se ha cerrado, /api/run falla siempre: se espacia (600 ms × 2^fallos, hasta 5 s) y a los 8 fallos seguidos la
// práctica deja de darse por «en marcha» (así pollScreen también espacia); al volver a contestar, todo como antes
let runFails = 0;
async function pollRun() {
  try {
    const was = run.status;
    run = await api("/api/run");
    runFails = 0;
    renderPrompt(); renderNow(); renderFleet(); renderLog(); markRun();
    if (!adopted && busy() && run.doc && !doc.id) { adopted = true; await openDoc(run.doc).catch(() => {}); }      // ventana reabierta con una práctica en marcha
    if (was !== run.status) { renderButtons(); refreshList(); }
  } catch (e) {
    runFails++;
    if (runFails >= 8 && busy()) { run = { ...run, status: "sin_respuesta" }; renderButtons(); }
  }
  setTimeout(pollRun, runFails ? Math.min(5000, 600 * 2 ** runFails) : busy() ? 600 : 2000);
}

async function pollScreen() {
  try {
    if (busy() || vmsOn.length) {
      const r = await fetch("/api/screen", { headers: { "X-Token": TOKEN } });
      if (r.ok) {
        const url = URL.createObjectURL(await r.blob());
        $("screen").src = url;
        if (screenUrl) URL.revokeObjectURL(screenUrl);
        screenUrl = url;
      }
    } else $("screen").removeAttribute("src");
  } catch (e) { /* se reintenta */ }
  setTimeout(pollScreen, busy() ? 1200 : 3000);
}

async function start(from) {
  try {
    await build();
    await api("/api/run/start", { id: doc.id, from });
    if (editing) setMode(false);
    showCode(false);
    run = { status: "running", doc: doc.id, i: from, done: [], log: [] };
    renderButtons(); renderPrompt(); renderNow(); renderFleet();
  } catch (e) { alert(e.message); }
}

function showCode(on) {
  $("codeview").hidden = !on;
  $("runview").hidden = on;
  $("showcode").textContent = on ? "Ver ejecución" : "Ver código";
}

// ---------------------------------------------------------------- elegir punto en la pantalla

let pickUrl = null, pickXY = null, pickStep = -1;

function setPickImage(file) {
  if (!file) return;
  if (pickUrl) URL.revokeObjectURL(pickUrl);
  pickUrl = URL.createObjectURL(file);
  $("pickimg").src = pickUrl;
  setPick(null);
}

function setPick(xy) {
  pickXY = xy;
  $("pickok").disabled = !xy;
  $("pickdot").hidden = !xy;
  $("pickpos").textContent = xy ? `X ${xy[0]} % · Y ${xy[1]} %` : "";
  if (xy) { $("pickdot").style.left = xy[0] + "%"; $("pickdot").style.top = xy[1] + "%"; }
}

async function pickFromVm() {
  const r = await fetch("/api/screen", { headers: { "X-Token": TOKEN } });
  if (!r.ok) return alert("No hay ninguna máquina virtual encendida.");
  setPickImage(await r.blob());
}

function pickPoint(i) {
  pickStep = i;
  setPick(null);
  $("pickdlg").showModal();
  if (!pickUrl && vmsOn.length) pickFromVm();
}

$("pickvm").onclick = pickFromVm;
$("pickfile").onchange = (e) => setPickImage(e.target.files[0]);
$("pickimg").onclick = (e) => {
  const r = e.target.getBoundingClientRect();
  const pct = (v, t) => (Math.min(100, Math.max(0, (v / t) * 100))).toFixed(1);
  setPick([pct(e.clientX - r.left, r.width), pct(e.clientY - r.top, r.height)]);
};
$("pickdlg").onclose = () => {
  if ($("pickdlg").returnValue !== "ok" || !pickXY || !doc.steps[pickStep]) return;
  doc.steps[pickStep].a[0] = pickXY[0];
  doc.steps[pickStep].a[1] = pickXY[1];
  changed();
};

// ---------------------------------------------------------------- eventos

async function importText(text) {
  try {
    const r = await api("/api/import", { text });
    if (!r.doc.steps.length) return alert("No he encontrado ningún paso en ese texto.");
    if (r.problems.length) alert("Estas líneas no se han podido leer y se han dejado fuera:\n\n" + r.problems.slice(0, 12).join("\n"));
    await load({ id: null, ...r.doc });
  } catch (err) { alert(err.message); }
}

for (const k of ["practica", "titol", ...HEAD]) $(k).oninput = schedule;
$("new").onclick = () => { setMode(false); load(blank()); };
$("edit").onclick = () => setMode(!editing);
function combo() {
  add("executa", ["clear", "1"]);
  const at = add("executa", ["", "2"]);
  add("captura_vm");
  sel = at + 1;
  changed(at);
}

// la lista de pasos que se pueden añadir sale de la tabla del lenguaje, por grupos; el último grupo son atajos
function buildPalette() {
  const pal = $("palette");
  pal.replaceChildren();
  const tabs = el("div", "ptabs");
  const btns = el("div", "pbtns");
  const help = el("div", "phelp", "Elige un tipo de paso. Pasa por un botón (ratón o teclado) para ver qué hace.");
  help.id = "phelp";
  const tell = (t) => () => { help.textContent = t; };
  const button = (txt, tip, fn) => {
    const b = el("button", "", txt);
    b.title = tip;
    b.onclick = fn;
    b.onmouseenter = b.onfocus = tell(tip);
    return b;
  };
  const show = (g) => {
    palGroup = g;
    tabs.querySelectorAll("button").forEach((t) => { t.setAttribute("aria-pressed", String(t.dataset.g === g)); });
    btns.replaceChildren();
    if (g === "atajos") {
      btns.append(button("Comanda + captura", "Una comanda, otra para limpiar la pantalla y su captura.", combo),
        button("Pegar varias comandas", "Pega una lista de comandas: cada línea será un paso «Comanda».", () => { $("pastetext").value = ""; $("pastedlg").showModal(); }));
      return;
    }
    for (const [fn, st] of Object.entries(SPEC.spec)) {
      if (st.grup !== g || SPEC.ocultos.includes(fn)) continue;
      const b = button(st.nombre, st.ajuda, () => changed(add(fn)));
      if (st.nou) b.classList.add("new");
      btns.append(b);
    }
  };
  for (const g of [...SPEC.grupos, { id: "atajos", titulo: "Atajos" }]) {
    const t = el("button", "ptab", g.titulo);
    t.dataset.g = g.id;
    t.onclick = () => show(g.id);
    tabs.append(t);
  }
  pal.append(tabs, btns, help);
  show(palGroup);
}

$("pastedlg").onclose = () => {
  if ($("pastedlg").returnValue !== "ok") return;
  const lines = $("pastetext").value.split("\n").map((l) => l.trim()).filter(Boolean);
  lines.forEach((l) => add("executa", [l, ""]));
  if (lines.length) changed(sel);
};
$("import").onclick = () => $("importfile").click();
$("importfile").onchange = async (e) => {
  const f = e.target.files[0];
  e.target.value = "";
  if (f) importText(await f.text());
};
$("run").onclick = () => start(0);
$("runfrom").onclick = () => start(sel);
$("stop").onclick = () => api("/api/run/stop", {});
$("showcode").onclick = () => showCode($("codeview").hidden);
$("copy").onclick = async () => {
  if (!last) return;
  await navigator.clipboard.writeText(last.code);
  $("copy").textContent = "Copiado";
  setTimeout(() => { $("copy").textContent = "Copiar código"; }, 1500);
};
$("folder").onclick = () => api("/api/folder", {}).catch((e) => alert(e.message));

setInterval(() => api("/api/ping").catch(() => {}), 20000);

(async () => {
  try { SPEC = await api("/api/spec"); } catch (e) {      // (en su pestaña: el Asistente sigue funcionando sin la lista)
    ($("tab-codigo") || document.body).textContent = "No se ha podido cargar la lista de pasos: " + e.message; return;
  }
  buildPalette();
  setMode(false);
  renderHead();
  refreshList(true);
  pollRun();
  pollScreen();
})();


function renderIa(list) {
  const box = $("s_ia");
  box.textContent = "";
  if ($("s_onfail").value !== "ia" && !$("s_verify").checked) return;
  if (!list) { box.append(el("div", "sub", "Pulsa «Guardar datos» para comprobar qué IA hay disponible.")); }
  else if (!list.length) box.append(el("div", "sub", "No hay ninguna IA activada."));
  else list.forEach((x) => box.append(el("div", "sub", (x.ok ? "✅ " : "⚠ ") + x.name + (x.ok ? (x.vision ? " (ve imágenes)" : " (solo texto)") : ": " + x.why))));
  if ($("s_verify").checked) {
    box.append(el("div", "sub hint", "Para revisar se envía a esa IA lo que se lee en la pantalla de la máquina de prácticas, las órdenes del guion y la imagen de cada captura de la máquina (las de este ordenador, como Packet Tracer, no: de esas solo el texto). Las contraseñas que la práctica contesta con «escriu» se tachan antes de enviar; las de las órdenes más comunes (net user, chpasswd, passwd, -p…) también, pero no todas las formas: en las prácticas usa contraseñas de práctica, no las tuyas. La clave de Gemini es gratis en aistudio.google.com/apikey; con la versión gratuita, Google puede usar ese texto para mejorar sus productos."));
  }
  const b = el("button", "wide", "Abrir el archivo de claves");
  b.type = "button";
  b.onclick = () => api("/api/iaconf", {});
  const t = el("button", "wide", "Probar la IA");
  t.type = "button";
  const out = el("div", "iatest");
  t.onclick = async () => {
    t.disabled = true; t.textContent = "Probando… (puede tardar un poco)";
    out.replaceChildren();
    try {
      const r = await api("/api/iatest", {});
      if (!r.ia.length) out.append(el("div", "sub", "No hay ninguna IA activada en el archivo de claves."));
      r.ia.forEach((x) => out.append(el("div", "sub " + (x.ok ? "good" : "bad"), x.ok
        ? `✅ ${x.name}: contesta y acierta (${x.secs} s${x.model ? ", " + x.model : ""})`
        : `⚠ ${x.name}: ${x.why}`)));
    } catch (e) { out.append(el("div", "sub bad", "No se ha podido probar: " + e.message)); }
    t.disabled = false; t.textContent = "Probar la IA";
  };
  box.append(b, t, out);
}
$("s_onfail").addEventListener("change", () => renderIa(null));
$("s_verify").addEventListener("change", () => renderIa(null));
