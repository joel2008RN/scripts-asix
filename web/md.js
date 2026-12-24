"use strict";
// Markdown propio del Asistente. No toca el DOM: convierte el texto en un árbol de datos y asistente.js lo pinta con
// createElement/textContent. Así ningún trozo de la respuesta de un motor puede convertirse en HTML (un «<img onerror>»
// se queda en texto), y las mismas funciones se prueban con node desde tests_web_asistente.py.
// Árbol (CONTRATOS §D): bloques h, p, lista, cita, codigo, tabla, raya, plano; en línea txt, code, b, i, enlace.
const MD = (() => {
  const MAX = 200000;          // más largo que esto: texto plano (un motor desbocado no cuelga la página)
  // caracteres que no se ven y pueden esconder otra orden dentro de un bloque de código
  const INVISIBLES = /[​-‏‪-‮⁠-⁤⁦-⁩﻿]/g;
  const DESCARGA = /\b(?:curl|wget)\b[^\n|]*\|\s*(?:sudo\s+)?(?:ba)?sh\b/i;

  function limpiarCodigo(texto) {
    const s = String(texto == null ? "" : texto);
    const quitados = s.match(INVISIBLES);
    const limpio = quitados ? s.replace(INVISIBLES, "") : s;
    return { texto: limpio, invisibles: quitados ? quitados.length : 0, descarga_y_ejecuta: DESCARGA.test(limpio) };
  }

  // ---------------------------------------------------------------- en línea

  const ESCAPABLES = "\\`*_[]()#+-.!|>~{}";
  const esLetra = (c) => !!c && /[\p{L}\p{N}]/u.test(c);

  function juntar(nodos) {          // dos textos seguidos van en un solo nodo
    const out = [];
    for (const n of nodos) {
      const prev = out[out.length - 1];
      if (n.t === "txt" && prev && prev.t === "txt") prev.v += n.v;
      else if (n.t !== "txt" || n.v) out.push(n);
    }
    return out;
  }

  function textoPlano(nodos) {
    return nodos.map((n) => (n.t === "txt" || n.t === "code" ? n.v : n.t === "enlace" ? n.texto : textoPlano(n.hijos || []))).join("");
  }

  // el cierre de cada corchete o paréntesis (contando los que se abren dentro), sacado de UNA pasada con una pila: buscar
  // el cierre desde cada «[» por separado tardaba el cuadrado de la longitud con muchos «[» sin cerrar. La barra «\»
  // se salta el carácter siguiente, igual que antes.
  function pares(s, abre, cierra) {
    const par = new Int32Array(s.length).fill(-1);
    const pila = [];
    for (let j = 0; j < s.length; j++) {
      if (s[j] === "\\") { j++; continue; }
      if (s[j] === abre) pila.push(j);
      else if (s[j] === cierra && pila.length) par[pila.pop()] = j;
    }
    return par;
  }

  function enLinea(s, prof) {
    prof = prof || 0;
    if (prof > 8) return [{ t: "txt", v: s }];       // anidados absurdos: texto y basta
    const out = [];
    let buf = "";
    const suelta = () => { if (buf) out.push({ t: "txt", v: buf }); buf = ""; };
    // se calculan la primera vez que hacen falta (la mayoría de párrafos no tienen enlaces)
    let corchetes = null, parentesis = null;
    const cierre = (desde, abre) => {
      if (abre === "[") return (corchetes || (corchetes = pares(s, "[", "]")))[desde];
      return (parentesis || (parentesis = pares(s, "(", ")")))[desde];
    };
    // el primer cierre válido de «*», «**», «_» o «__» desde una posición. Que un cierre valga depende solo de dónde
    // está, así que lo ya buscado se aprovecha: con miles de «*a» sin cerrar no se recorre el párrafo entero cada vez
    const buscado = {};          // marca → [desde, j]: el primer cierre válido en «desde» o después es j (-1: no hay)
    const cierreMarca = (marca, desde) => {
      const c = marca[0], ancho = marca.length, doble = ancho === 2;
      const ya = buscado[marca];
      if (ya && desde >= ya[0] && (ya[1] === -1 || desde <= ya[1])) return ya[1];
      let j = s.indexOf(marca, desde);
      while (j !== -1) {
        const okCierre = !/\s/.test(s[j - 1]) && (doble || s[j + 1] !== c) && !(c === "_" && esLetra(s[j + ancho]));
        if (okCierre) break;
        j = s.indexOf(marca, j + 1);
      }
      buscado[marca] = [desde, j];
      return j;
    };
    let i = 0;
    while (i < s.length) {
      const c = s[i];
      if (c === "\\" && i + 1 < s.length && ESCAPABLES.includes(s[i + 1])) { buf += s[i + 1]; i += 2; continue; }
      if (c === "`") {
        let n = 1;
        while (s[i + n] === "`") n++;
        const marca = "`".repeat(n);
        let j = s.indexOf(marca, i + n);
        while (j !== -1 && s[j + n] === "`") j = s.indexOf(marca, j + n + 1);       // el cierre tiene que tener el mismo largo
        if (j === -1) { buf += marca; i += n; continue; }
        let v = s.slice(i + n, j).replace(/\n/g, " ");
        if (v.length > 2 && v[0] === " " && v[v.length - 1] === " ") v = v.slice(1, -1);
        // sin caracteres invisibles ni de dirección, como en los bloques de código: lo que se ve es lo que se copia
        suelta(); out.push({ t: "code", v: limpiarCodigo(v).texto }); i = j + n; continue;
      }
      if (c === "*" || c === "_") {
        const doble = s[i + 1] === c;
        const ancho = doble ? 2 : 1;
        const antes = s[i - 1];
        const dentro = s[i + ancho];
        // «_» dentro de una palabra (nombre_de_archivo) no es cursiva
        // y «2*3*4» tampoco: un asterisco suelto entre letras o números se queda como está
        const puedeAbrir = dentro && !/\s/.test(dentro) && dentro !== c && !(c === "_" && esLetra(antes)) &&
          !(!doble && esLetra(antes) && esLetra(dentro));
        if (puedeAbrir) {
          const j = cierreMarca(c.repeat(ancho), i + ancho + 1);
          if (j !== -1) {
            suelta();
            out.push({ t: doble ? "b" : "i", hijos: enLinea(s.slice(i + ancho, j), prof + 1) });
            i = j + ancho; continue;
          }
        }
        buf += c.repeat(ancho); i += ancho; continue;
      }
      if (c === "[" || (c === "!" && s[i + 1] === "[")) {
        const ini = c === "!" ? i + 1 : i;
        const fin = cierre(ini, "[");
        if (fin !== -1 && s[fin + 1] === "(") {
          const finUrl = cierre(fin + 1, "(");
          if (finUrl !== -1) {
            const texto = textoPlano(enLinea(s.slice(ini + 1, fin), prof + 1)).trim();
            const url = s.slice(fin + 2, finUrl).trim().replace(/\s+["'].*["']$/, "");      // sin el «título» opcional
            suelta(); out.push({ t: "enlace", texto: texto || url, url }); i = finUrl + 1; continue;
          }
        }
        buf += c; i++; continue;
      }
      if (c === "<") {      // <direccion-web> (con http o https) es una dirección; cualquier otra etiqueta se queda como texto tal cual
        const m = /^<((?:https?|ftp):\/\/[^\s<>]+)>/i.exec(s.slice(i));
        if (m) { suelta(); out.push({ t: "enlace", texto: m[1], url: m[1] }); i += m[0].length; continue; }
      }
      buf += c; i++;
    }
    suelta();
    return juntar(out);
  }

  // ---------------------------------------------------------------- bloques

  const RE = {
    valla: /^ {0,3}(`{3,}|~{3,})\s*([^\s`]*)[^`]*$/,
    titulo: /^ {0,3}(#{1,6})(?:\s+(.*?))?\s*#*\s*$/,
    raya: /^ {0,3}([-*_])(?:\s*\1){2,}\s*$/,
    cita: /^ {0,3}> ?(.*)$/,
    item: /^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/,
    sepTabla: /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/,
  };

  function celdas(linea) {
    let s = linea.trim();
    if (s.startsWith("|")) s = s.slice(1);
    if (s.endsWith("|") && !s.endsWith("\\|")) s = s.slice(0, -1);
    const out = [];
    let buf = "", enCodigo = false;      // un «|» dentro de `código` no parte la celda
    for (let i = 0; i < s.length; i++) {
      if (s[i] === "\\" && s[i + 1] === "|") { buf += enCodigo ? "\\|" : "|"; i++; continue; }
      if (s[i] === "`") enCodigo = !enCodigo;
      if (s[i] === "|" && !enCodigo) { out.push(buf.trim()); buf = ""; continue; }
      buf += s[i];
    }
    out.push(buf.trim());
    return out;
  }

  const empiezaBloque = (l) => RE.valla.test(l) || RE.titulo.test(l) || RE.raya.test(l) || RE.cita.test(l) || RE.item.test(l);
  const anchoSangria = (s) => s.replace(/\t/g, "    ").length;

  function lista(lineas, i) {
    const m0 = RE.item.exec(lineas[i]);
    const base = anchoSangria(m0[1]);
    const orden = /\d/.test(m0[2]);
    const res = { t: "lista", orden, items: [] };
    let actual = null, sub = null, subBase = 0;
    const cierraSub = () => { if (sub && actual) actual.sub = sub; sub = null; };
    while (i < lineas.length) {
      const l = lineas[i];
      if (!l.trim()) {      // una línea en blanco solo sigue la lista si lo siguiente es otro punto
        let k = i + 1;
        while (k < lineas.length && !lineas[k].trim()) k++;
        const m = k < lineas.length && RE.item.exec(lineas[k]);
        if (m && anchoSangria(m[1]) >= base && /\d/.test(m[2]) === orden) { i = k; continue; }
        if (m && anchoSangria(m[1]) > base) { i = k; continue; }
        break;
      }
      const m = RE.item.exec(l);
      if (m && anchoSangria(m[1]) > base + 1 && actual) {           // punto anidado (un solo nivel: los más hondos van aquí)
        if (!sub) { sub = { t: "lista", orden: /\d/.test(m[2]), items: [] }; subBase = anchoSangria(m[1]); }
        sub.items.push({ hijos: m[3], sub: null });
        i++; continue;
      }
      if (m && anchoSangria(m[1]) <= base + 1) {
        if (/\d/.test(m[2]) !== orden) break;                       // cambia de tipo: es otra lista
        cierraSub();
        actual = { hijos: m[3], sub: null };
        res.items.push(actual);
        i++; continue;
      }
      if (RE.valla.test(l) || RE.titulo.test(l) || RE.cita.test(l) || (RE.raya.test(l) && anchoSangria(/^\s*/.exec(l)[0]) <= base)) break;
      // línea que sigue al punto anterior
      const destino = sub && anchoSangria(/^\s*/.exec(l)[0]) >= subBase ? sub.items[sub.items.length - 1] : actual;
      destino.hijos += "\n" + l.trim();
      i++;
    }
    cierraSub();
    const pasa = (it) => ({ hijos: enLinea(it.hijos), sub: it.sub ? { t: "lista", orden: it.sub.orden, items: it.sub.items.map(pasa) } : null });
    res.items = res.items.map(pasa);
    return [res, i];
  }

  function bloques(lineas, prof) {
    const out = [];
    let i = 0;
    while (i < lineas.length) {
      const l = lineas[i];
      if (!l.trim()) { i++; continue; }
      let m = RE.valla.exec(l);
      if (m) {
        const marca = m[1];
        const cuerpo = [];
        i++;
        while (i < lineas.length) {
          const fin = /^ {0,3}(`{3,}|~{3,})\s*$/.exec(lineas[i]);
          if (fin && fin[1][0] === marca[0] && fin[1].length >= marca.length) { i++; break; }
          cuerpo.push(lineas[i]);
          i++;
        }
        while (cuerpo.length && !cuerpo[cuerpo.length - 1].trim()) cuerpo.pop();      // sin cerrar: hasta el final, sin líneas vacías
        const limpio = limpiarCodigo(cuerpo.join("\n"));
        out.push({ t: "codigo", lenguaje: m[2] || "", texto: limpio.texto, invisibles: limpio.invisibles,
          descarga_y_ejecuta: limpio.descarga_y_ejecuta });
        continue;
      }
      m = RE.titulo.exec(l);
      if (m) { out.push({ t: "h", nivel: Math.min(m[1].length, 4), hijos: enLinea(m[2] || "") }); i++; continue; }
      if (RE.raya.test(l)) { out.push({ t: "raya" }); i++; continue; }
      if (RE.cita.test(l) && prof < 6) {
        const dentro = [];
        while (i < lineas.length && lineas[i].trim()) {
          const c = RE.cita.exec(lineas[i]);
          if (!c && empiezaBloque(lineas[i])) break;
          dentro.push(c ? c[1] : lineas[i]);
          i++;
        }
        out.push({ t: "cita", bloques: bloques(dentro, prof + 1) });
        continue;
      }
      if (RE.item.test(l)) { const [lst, j] = lista(lineas, i); out.push(lst); i = j; continue; }
      if (l.includes("|") && i + 1 < lineas.length && RE.sepTabla.test(lineas[i + 1]) && lineas[i + 1].includes("-")) {
        const cab = celdas(l);
        const filas = [];
        i += 2;
        while (i < lineas.length && lineas[i].trim() && lineas[i].includes("|")) {
          const fila = celdas(lineas[i]);
          while (fila.length < cab.length) fila.push("");
          filas.push(fila.slice(0, Math.max(cab.length, 1)).map((x) => enLinea(x)));
          i++;
        }
        out.push({ t: "tabla", cabecera: cab.map((x) => enLinea(x)), filas });
        continue;
      }
      const parrafo = [];
      while (i < lineas.length && lineas[i].trim() && (parrafo.length === 0 || !empiezaBloque(lineas[i]))) {
        if (parrafo.length && lineas[i].includes("|") && i + 1 < lineas.length && RE.sepTabla.test(lineas[i + 1])) break;
        parrafo.push(lineas[i].trim());
        i++;
      }
      out.push({ t: "p", hijos: enLinea(parrafo.join("\n")) });
    }
    return out;
  }

  function parseMd(texto) {
    const s = String(texto == null ? "" : texto).replace(/\r\n?/g, "\n");
    if (s.length > MAX) return [{ t: "plano", texto: s }];
    return bloques(s.split("\n"), 0);
  }

  // el texto entero sin esos caracteres (para «Copiar respuesta»: copia lo mismo que se ve)
  const sinInvisibles = (texto) => String(texto == null ? "" : texto).replace(INVISIBLES, "");

  return { parseMd, limpiarCodigo, sinInvisibles };
})();

if (typeof module !== "undefined" && module.exports) module.exports = MD;
