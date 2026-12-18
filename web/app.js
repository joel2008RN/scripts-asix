"use strict";
const TOKEN = document.querySelector('meta[name="token"]').content;
const $ = (id) => document.getElementById(id);
const XY = [["X %", "n"], ["Y %", "n"]];
const SEG = ["seg", "n", "1"];
const TXT = [["Texto que se ve en la pantalla de la VM", "l"], ["cuál", "n"]];
// tipo de paso → [nombre, campos]; campo = [texto de ayuda, tamaño, ejemplo]
const DEF = {
  titol: ["Título", [["Nº", "s", "1.a"], ["Título tal como sale en el enunciado", "l"]]],
  text: ["Texto", [["Párrafo sin captura (respuesta teórica)", "t"]]],
  manual: ["Acción manual", [["Qué tiene que hacer la persona", "l"]]],
  pregunta: ["Pregunta", [["VARIABLE", "v", "IP_KALI"], ["Qué dato hay que escribir", "l"]]],
  ip_de: ["IP de una máquina", [["VARIABLE", "v", "IP_META"], ["id", "s", "meta"], ["Nombre visible", "l", "Metasploitable 2"]]],
  xarxa_nat: ["Crear red NAT en VirtualBox", [["Nombre", "l", "ISO1"], ["Dirección de red", "l", "22.22.22.0/24"]]],
  connecta_xarxa: ["Conectar esta VM a una red NAT", [["Nombre de la red", "l", "ISO1"]]],
  vm: ["Cambiar de VM", [["id", "s", "kali"], ["Nombre visible", "l", "Kali Linux"]]],
  pc: ["Ventana de este PC", [["Título de la ventana de Packet Tracer: R1, PC0, Cisco Packet Tracer…", "l"]]],
  executa: ["Comanda", [["Comanda que se escribe en la VM (con Enter)", "l"], ["seg", "n", "2"]]],
  escriu: ["Respuesta", [["Texto + Enter (contraseña, s/n…)", "l"]]],
  tecleja: ["Escribir sin Enter", [["Texto que se escribe en la VM", "l"]]],
  tecla: ["Tecla", [["ctrl+c, Return, Tab, super, alt+F4…", "l"]]],
  clic_text: ["Clic en texto", TXT],
  doble_clic_text: ["Doble clic en texto", TXT],
  clic_dret_text: ["Clic dcho. en texto", TXT],
  obre: ["Abrir programa", [["Nombre o comanda: lusrmgr.msc, cmd, Terminal, Configuración…", "l"]]],
  omple: ["Rellenar campo", [["Etiqueta que hay a la izquierda del campo", "l"], ["Texto que se escribe", "l"]]],
  marca: ["Marcar casilla", [["Texto que hay al lado de la casilla", "l"]]],
  desmarca: ["Desmarcar casilla", [["Texto que hay al lado de la casilla", "l"]]],
  roda: ["Rueda del ratón", [["avall o amunt", "s", "avall"], ["pasos", "n", "3"]]],
  clic_icona: ["Clic en icono", [["Nombre del icono tal como lo llama el sistema: Papelera, Configuración, Cerrar…", "l"], ["zona (opcional)", "z", "dalt dreta"]]],
  doble_clic_icona: ["Doble clic en icono", [["Nombre del icono tal como lo llama el sistema: Papelera, Configuración, Cerrar…", "l"], ["zona (opcional)", "z", "dalt dreta"]]],
  clic_dret_icona: ["Clic dcho. en icono", [["Nombre del icono tal como lo llama el sistema: Papelera, Configuración, Cerrar…", "l"], ["zona (opcional)", "z", "dalt dreta"]]],
  espera_text: ["Esperar texto", [["Texto que tiene que aparecer en la VM", "l"], ["seg máx", "n", "60"]]],
  clic: ["Clic en punto", [...XY, SEG]],
  doble_clic: ["Doble clic", [...XY, SEG]],
  clic_dret: ["Clic derecho", [...XY, SEG]],
  mou: ["Mover ratón", XY],
  espera: ["Esperar", [["Segundos", "n", "5"]]],
  captura_vm: ["Captura de la VM", [["Qué se ve", "m"], ["Texto explicativo del documento", "t"]]],
  captura: ["Captura manual", [["Qué tiene que salir en pantalla", "m"], ["Texto explicativo del documento", "t"]]],
};
const MOUSE = ["clic", "doble_clic", "clic_dret", "mou"];
const BASEVARS = ["ALUMNE", "COGNOM", "INICIALS", "USUARI"];

let doc = blank();
let sel = -1;          // paso seleccionado
let last = null;       // última respuesta del servidor al guardar
let run = { status: "idle" };
let editing = false;   // false = solo ejecutor (pasos de solo lectura)
let seq = 0, timer = null, promptKey = "", screenUrl = null, vmsOn = [];

function blank() { return { id: null, practica: "", titol: "", steps: [] }; }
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
  await api("/api/settings", { student, layout: $("s_layout").value, onfail: $("s_onfail").value, verify: $("s_verify").checked });
  await refreshList(true);
  $("s_save").textContent = "Guardado ✓";
  setTimeout(() => { $("s_save").textContent = "Guardar datos"; }, 1500);
};

// ---------------------------------------------------------------- práctica y pasos

function load(d) {
  doc = d; sel = -1; last = null;
  $("practica").value = doc.practica || "";
  $("titol").value = doc.titol || "";
  renderSteps();
  refreshList();
  return build();
}

async function openDoc(id) { load(await api("/api/doc?id=" + id)); }

function renderVars() {
  const names = [...BASEVARS, ...doc.steps.filter((s) => (s.fn === "pregunta" || s.fn === "ip_de") && s.a[0]).map((s) => s.a[0])];
  $("varlist").replaceChildren(...[...new Set(names)].map((n) => el("code", "", "$" + n)));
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
    ta.placeholder = 'PRACTICA="ISO-A2.3"\nTITOL="..."\n\nmanual "..."\nexecuta "..."\nclic_text "..."\n...\nfinal';
    const go = el("button", "primary", "Preparar práctica");
    go.onclick = () => { if (ta.value.trim()) importText(ta.value); };
    e.append(el("h1", "", "Pega el código de la práctica"),
      el("p", "", "El que te da Claude con la skill «codi-practica-asix». Después pulsa Ejecutar y la aplicación hace la práctica en la máquina virtual."),
      ta, go);
    box.append(e);
  }
  doc.steps.forEach((st, i) => {
    const [name, fields] = DEF[st.fn];
    const row = el("div", "step k-" + st.fn + (i === sel ? " sel" : "") + (st.c === "falla" ? " planb" : ""));
    row.dataset.i = i;
    row.onclick = () => select(i);
    const tag = el("span", "tag", name);
    tag.title = st.fn;
    row.append(tag);
    const ins = el("div", "ins");
    if (editing && i > 0 && st.fn !== "titol" && st.fn !== "text") {
      const c = el("select", "cond");
      [["", "siempre"], ["falla", "si falla el anterior"], ["veu", "si se ve el texto…"]].forEach(([v, t]) => { const o = el("option", "", t); o.value = v; c.append(o); });
      c.value = st.c || "";
      c.onchange = () => { st.c = c.value; if (!st.c) delete st.c; changed(); };
      ins.append(c);
      if (st.c === "veu") {
        const t = el("input", "f-m");
        t.placeholder = "Texto que tiene que verse en la VM";
        t.value = st.ct || "";
        t.oninput = () => { st.ct = t.value; schedule(); };
        ins.append(t);
      }
    } else if (st.c) {
      ins.append(el("span", "condtag", st.c === "falla" ? "↳ plan B, si falla el anterior:" : `↳ solo si se ve «${st.ct || ""}»:`));
    }
    fields.forEach(([ph, size, ex], k) => {
      const inp = el(size === "t" ? "textarea" : "input", "f-" + size);
      if (size === "t") inp.rows = 2;
      inp.placeholder = ex && size !== "n" && size !== "s" && size !== "v" ? `${ph} (p. ej. ${ex})` : ph;
      inp.title = ph;
      inp.value = st.a[k] || "";
      inp.readOnly = !editing;
      inp.oninput = () => { st.a[k] = inp.value; if ((st.fn === "pregunta" || st.fn === "ip_de") && k === 0) renderVars(); schedule(); };
      inp.onfocus = () => select(i);
      ins.append(inp);
    });
    if (MOUSE.includes(st.fn)) {
      const b = el("button", "", "Elegir en la pantalla");
      b.onclick = () => pickPoint(i);
      ins.append(b);
    }
    row.append(ins);
    const tools = el("div", "tools");
    const tool = (txt, title, fn) => { const b = el("button", "", txt); b.title = title; b.onclick = (e) => { e.stopPropagation(); fn(); }; tools.append(b); };
    tool("↑", "Subir", () => move(i, -1));
    tool("↓", "Bajar", () => move(i, 1));
    tool("⧉", "Duplicar", () => { doc.steps.splice(i + 1, 0, { ...st, a: [...st.a] }); sel = i + 1; changed(sel); });
    tool("✕", "Borrar", () => { doc.steps.splice(i, 1); sel = Math.min(sel, doc.steps.length - 1); changed(); });
    row.append(tools, el("div", "err"), el("div", "aimark"));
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
  $("practica").readOnly = $("titol").readOnly = !on;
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
  const n = DEF[fn][1].length;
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

function markRun() {
  const mine = run.doc === doc.id;
  $("steps").querySelectorAll(".step").forEach((r) => {
    const i = Number(r.dataset.i);
    r.classList.toggle("cur", mine && busy() && run.i === i);
    r.classList.toggle("ok", mine && (run.done || []).includes(i));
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

const answer = (value) => api("/api/run/answer", { value });

function renderPrompt() {
  const p = busy() ? run.prompt : null;
  const key = JSON.stringify(p) + run.status + (run.result || "");
  if (key === promptKey) return;
  promptKey = key;
  $("screen").classList.toggle("pick", !!p && p.kind === "icona");
  const mark = $("guess");          // dónde cree el modelo local que está el icono
  mark.hidden = !(p && p.kind === "icona" && p.guess);
  if (!mark.hidden) { mark.style.left = p.guess.x * 100 + "%"; mark.style.top = p.guess.y * 100 + "%"; }
  const box = $("prompt");
  box.replaceChildren();
  box.className = "";
  box.hidden = false;
  const btns = el("div", "btns");
  const btn = (txt, value, cls) => { const b = el("button", cls || "", txt); b.onclick = () => answer(value); btns.append(b); return b; };
  if (!p) {
    if (run.status === "done" && run.doc === doc.id) {
      const f = run.failed || [];
      box.append(el("div", "q", f.length ? `✅ Práctica terminada, con ${f.length} paso(s) que no han salido` : "✅ Práctica terminada"), el("div", "sub", run.result));
      f.forEach((x) => box.append(el("div", "sub", `Paso ${x.i + 1}: ${x.msg}`)));
      if (f.length) box.append(el("div", "sub", "Revisa esos pasos en la VM y las capturas del documento."));
      const notes = run.notes || [];
      if (run.ai_summary) box.append(el("div", "sub aisum", run.ai_summary));
      if (notes.length) box.append(el("div", "sub", `Avisos para repasar (${notes.length}):`));
      notes.slice(0, 12).forEach((x) => box.append(el("div", "sub", `· Paso ${x.i + 1}: ${x.msg}`)));
      const b = el("button", "primary", "Abrir la carpeta del documento");
      b.onclick = () => api("/api/folder", {});
      btns.append(b); box.append(btns);
    } else if (run.status === "running") {
      box.append(el("div", "q", "Trabajando en la VM…"));
    } else box.hidden = true;
    return;
  }
  if (p.kind === "manual") {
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

function renderLog() {
  const box = $("log");
  box.replaceChildren(...(run.log || []).slice(-40).map((l) => el("div", l.kind, `${l.i + 1}. ${l.msg}`)));
}

async function pollRun() {
  try {
    const was = run.status;
    run = await api("/api/run");
    renderPrompt(); renderLog(); markRun();
    if (was !== run.status) { renderButtons(); refreshList(); }
  } catch (e) { /* se reintenta */ }
  setTimeout(pollRun, busy() ? 600 : 2000);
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
    renderButtons(); renderPrompt();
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

$("practica").oninput = schedule;
$("titol").oninput = schedule;
$("new").onclick = () => { setMode(false); load(blank()); };
$("edit").onclick = () => setMode(!editing);
$("palette").onclick = (e) => {
  const fn = e.target.dataset && e.target.dataset.add;
  if (fn) changed(add(fn));
};
$("combo").onclick = () => {
  add("executa", ["clear", "1"]);
  const at = add("executa", ["", "2"]);
  add("captura_vm");
  sel = at + 1;
  changed(at);
};
$("paste").onclick = () => { $("pastetext").value = ""; $("pastedlg").showModal(); };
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
setMode(false);
renderHead();
refreshList(true);
pollRun();
pollScreen();


function renderIa(list) {
  const box = $("s_ia");
  box.textContent = "";
  if ($("s_onfail").value !== "ia" && !$("s_verify").checked) return;
  if (!list) { box.append(el("div", "sub", "Pulsa «Guardar datos» para comprobar qué IA hay disponible.")); }
  else if (!list.length) box.append(el("div", "sub", "No hay ninguna IA activada."));
  else list.forEach((x) => box.append(el("div", "sub", (x.ok ? "✅ " : "⚠ ") + x.name + (x.ok ? (x.vision ? " (ve imágenes)" : " (solo texto)") : ": " + x.why))));
  if ($("s_verify").checked) {
    box.append(el("div", "sub hint", "Para revisar se envía a esa IA lo que se lee en la pantalla de la máquina de prácticas, las órdenes del guion y la imagen de cada captura de la máquina (las de este ordenador, como Packet Tracer, no: de esas solo el texto). Las contraseñas que la práctica contesta con «escriu» se tachan antes de enviar; una que vaya dentro de una orden (por ejemplo, al crear un usuario) sí se envía. La clave de Gemini es gratis en aistudio.google.com/apikey; con la versión gratuita, Google puede usar ese texto para mejorar sus productos."));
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
