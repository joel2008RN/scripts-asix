"use strict";
// Personajes de la pestaña Asistente: «el maquinista» (un robot pequeño con cara de terminal), las caras de las máquinas
// de la tira de Trabajo, las «cosillas» que flotan en la bienvenida y el confeti del final «hecho».
// Todo es decorativo (aria-hidden y sin foco): lo que pasa ya lo dice el texto de al lado. Cada dibujo es un <svg> hecho
// aquí con createElementNS (nada de HTML desde texto, nada de atributos style). Las poses y los movimientos son clases CSS
// (personajes.css): `bot--ESTADO` en el robot y `cara--ESTADO` en las máquinas. El único requestAnimationFrame es el de
// las pupilas que siguen al puntero en la bienvenida, y solo cuando el puntero se mueve.
const Personaje = (() => {
  const SVG = "http://www.w3.org/2000/svg";       // el espacio de nombres del SVG (no es una dirección que se pida)
  const ESTADOS = ["reposo", "saluda", "piensa", "teclea", "busca", "mira", "espera", "nomira", "hecho", "amedias",
    "parado", "duerme"];
  const CARAS = ["duerme", "despereza", "despierta", "atenta", "candado"];

  // h("rect", {x: 1, class: "a"}, hijo, hijo…): un elemento SVG con sus atributos
  function h(tag, attrs, ...hijos) {
    const e = document.createElementNS(SVG, tag);
    for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, String(v));
    for (const c of hijos) if (c) e.append(c);
    return e;
  }
  function lienzo(caja, tamano, cls) {
    return h("svg", { viewBox: caja, width: tamano, height: tamano, class: cls, "aria-hidden": "true", focusable: "false" });
  }

  // ---------------------------------------------------------------- el maquinista (viewBox 0 0 64 64)
  // Orden de dibujo: cuello y cuerpo, teclado, cabeza (antena, orejas, monitor, pantalla y caras), brazos y accesorios.
  // Los brazos giran por el hombro; cada estado enseña su cara y sus accesorios con opacity.
  function dibujo() {
    const brazo = (lado) => {
      const i = lado === "i";
      return h("g", { class: "b-brazo b-brazo-" + lado },
        h("path", { class: "b-linea b-gordo", d: i ? "M21.6 45.6 L15.4 51.8" : "M42.4 45.6 L48.6 51.8" }),
        h("circle", { class: "b-mano", cx: i ? 15 : 49, cy: 52.2, r: 2.3 }));
    };
    const ojos = h("g", { class: "b-cara b-ojos" },
      h("rect", { class: "b-ojo b-ojo-i", x: 23, y: 21.5, width: 5, height: 7.5, rx: 2.5 }),
      h("rect", { class: "b-ojo b-ojo-d", x: 36, y: 21.5, width: 5, height: 7.5, rx: 2.5 }));
    const curva = (cls, d1, d2) => h("g", { class: "b-cara " + cls },
      h("path", { class: "b-trazo-ojo", d: d1 }), h("path", { class: "b-trazo-ojo", d: d2 }));
    const cabeza = h("g", { class: "b-cabeza" },
      h("path", { class: "b-linea", d: "M32 12.5 V7.6" }),
      h("circle", { class: "b-antena", cx: 32, cy: 5.4, r: 2.7 }),
      h("rect", { class: "b-oreja", x: 9.6, y: 22, width: 3.4, height: 9, rx: 1.7 }),
      h("rect", { class: "b-oreja", x: 51, y: 22, width: 3.4, height: 9, rx: 1.7 }),
      h("rect", { class: "b-casco", x: 12, y: 12, width: 40, height: 29, rx: 9 }),
      h("rect", { class: "b-pantalla", x: 17, y: 17, width: 30, height: 19, rx: 5.5 }),
      h("path", { class: "b-brillo", d: "M20.5 20.6 Q21 19.6 22.4 19.6 H26" }),
      h("g", { class: "b-mirada" },
        ojos,
        curva("b-ojos-feliz", "M22.6 26.6 Q25.5 21.6 28.4 26.6", "M35.6 26.6 Q38.5 21.6 41.4 26.6"),
        curva("b-ojos-cerrados", "M22.6 25.4 Q25.5 28.8 28.4 25.4", "M35.6 25.4 Q38.5 28.8 41.4 25.4"),
        curva("b-ojos-raya", "M22.8 25.8 H28.2", "M35.8 25.8 H41.2"),
        h("g", { class: "b-cara b-ojos-punto" },
          h("circle", { class: "b-ojo", cx: 25.5, cy: 25, r: 2.3 }), h("circle", { class: "b-ojo", cx: 38.5, cy: 25, r: 2.3 })),
        h("g", { class: "b-cara b-ojos-grandes" },
          h("circle", { class: "b-aro", cx: 25.5, cy: 25.3, r: 4.4 }), h("circle", { class: "b-aro", cx: 38.5, cy: 25.3, r: 4.4 }),
          h("g", { class: "b-pupilas" },
            h("circle", { class: "b-ojo", cx: 25.5, cy: 25.3, r: 2 }), h("circle", { class: "b-ojo", cx: 38.5, cy: 25.3, r: 2 })))),
      h("path", { class: "b-cara b-boca b-trazo-ojo", d: "M29 31.4 Q32 34 35 31.4" }),
      h("path", { class: "b-cara b-boca-grande", d: "M27.6 30.4 H36.4 Q36.4 34.9 32 34.9 Q27.6 34.9 27.6 30.4 Z" }),
      h("circle", { class: "b-cara b-boca-o", cx: 32, cy: 32.4, r: 1.7 }),
      h("path", { class: "b-cara b-boca-raya b-trazo-ojo", d: "M29.6 32.4 H34.4" }),
      h("path", { class: "b-cara b-boca-onda b-trazo-ojo", d: "M27.6 32.8 Q29.1 31.2 30.6 32.8 T33.6 32.8 T36.6 32.8" }),
      h("rect", { class: "b-cara b-cursor", x: 30, y: 30.6, width: 4, height: 3.4, rx: 0.7 }));
    const cuerpo = h("g", { class: "b-cuerpo" },
      h("rect", { class: "b-pie", x: 23.4, y: 55, width: 7.2, height: 5, rx: 2.4 }),
      h("rect", { class: "b-pie", x: 33.4, y: 55, width: 7.2, height: 5, rx: 2.4 }),
      h("rect", { class: "b-cuello", x: 28.5, y: 39.5, width: 7, height: 4, rx: 1 }),
      h("rect", { class: "b-casco", x: 21, y: 42.5, width: 22, height: 13.5, rx: 5.5 }),
      h("circle", { class: "b-pecho", cx: 32, cy: 49.2, r: 2.4 }));
    const teclado = h("g", { class: "b-extra b-teclado" },
      h("rect", { class: "b-casco b-fino", x: 11, y: 52.6, width: 42, height: 7.4, rx: 2.6 }),
      h("path", { class: "b-teclas", d: "M16 56.3 H48" }));
    const gota = h("path", { class: "b-extra b-gota",
      d: "M10.6 8.8 C12.6 11.6 13.4 13 13.4 14.4 A2.8 2.8 0 0 1 7.8 14.4 C7.8 13 8.6 11.6 10.6 8.8 Z" });
    const engranaje = h("g", { class: "b-extra b-engranaje" },
      h("circle", { class: "b-dientes", cx: 54.5, cy: 7.5, r: 4.3 }),
      h("circle", { class: "b-eje", cx: 54.5, cy: 7.5, r: 2.4 }));
    const zzz = h("g", { class: "b-extra b-zzz" },
      h("path", { class: "b-z b-z1", d: "M44.6 10.2 H47.6 L44.6 13.2 H47.6" }),
      h("path", { class: "b-z b-z2", d: "M50 5.4 H53.8 L50 9.2 H53.8" }),
      h("path", { class: "b-z b-z3", d: "M55.6 0.8 H60 L55.6 5.2 H60" }));
    const lupa = h("g", { class: "b-extra b-lupa" },
      h("path", { class: "b-mango", d: "M43.9 30.9 L50.6 41.4" }),
      h("circle", { class: "b-lente", cx: 38.5, cy: 25.3, r: 7.2 }));
    const llave = h("g", { class: "b-extra b-llave" },
      h("path", { class: "b-metal", d: "M53.8 35.6 L58.6 28.2 M57 30.7 L59.4 32.2 M58.3 28.8 L60.4 30.1" }),
      h("circle", { class: "b-metal", cx: 52.2, cy: 38.2, r: 3 }));
    const inglesa = h("g", { class: "b-extra b-inglesa" },
      h("path", { class: "b-acero b-gordo", d: "M49.6 50.6 L55.6 43" }),
      h("path", { class: "b-acero", d: "M60.4 38.2 A3.3 3.3 0 1 1 57.8 36.3" }));
    // «no miro»: los dos brazos suben y las manos tapan los ojos (la app nunca ve ni escribe contraseñas)
    const manos = h("g", { class: "b-extra b-manos" },
      h("path", { class: "b-linea b-gordo", d: "M21.6 45.6 Q13.4 38.4 21.4 30.4" }),
      h("path", { class: "b-linea b-gordo", d: "M42.4 45.6 Q50.6 38.4 42.6 30.4" }),
      h("g", { class: "b-tapa-i" },
        h("rect", { class: "b-palma", x: 19.4, y: 20, width: 12.4, height: 10.6, rx: 5 }),
        h("path", { class: "b-dedos", d: "M23.6 20.6 V23.4 M27.6 20.6 V23.4" })),
      h("g", { class: "b-tapa-d" },
        h("rect", { class: "b-palma", x: 32.2, y: 20, width: 12.4, height: 10.6, rx: 5 }),
        h("path", { class: "b-dedos", d: "M36.4 20.6 V23.4 M40.4 20.6 V23.4" })));
    // brazos levantados con la mano abierta, junto a la cabeza: uno para saludar y los dos para celebrar
    const alzado = (cls, i) => h("g", { class: "b-extra " + cls },
      h("path", { class: "b-linea b-gordo", d: i ? "M21.6 45.6 Q10.6 44.6 7.4 32.6" : "M42.4 45.6 Q53.4 44.6 56.6 32.6" }),
      h("rect", { class: "b-palma", x: i ? 2.6 : 52.4, y: 21.4, width: 9, height: 10.4, rx: 4.3 }),
      h("path", { class: "b-dedos", d: i ? "M5.6 22 V24.6 M8.6 22 V24.6" : "M55.4 22 V24.6 M58.4 22 V24.6" }));
    return h("g", { class: "b-salto" }, h("g", { class: "b-flota" },
      cuerpo, teclado, cabeza, brazo("i"), brazo("d"), gota, engranaje, zzz, lupa, llave, inglesa, manos,
      alzado("b-alza-i", true), alzado("b-alza-d", false)));
  }

  function poner(svg, estado) {
    if (!svg) return;
    const e = ESTADOS.includes(estado) ? estado : "reposo";
    for (const x of ESTADOS) svg.classList.toggle("bot--" + x, x === e);
    svg.dataset.estado = e;
  }

  // el brinco con vuelta al hacer clic (600 ms): una clase que se quita sola
  function brinco(svg) {
    svg.classList.remove("bot--brinco");
    void svg.getBoundingClientRect();          // para que la animación vuelva a empezar si se pulsa seguido
    svg.classList.add("bot--brinco");
    clearTimeout(svg._brinco);
    svg._brinco = setTimeout(() => svg.classList.remove("bot--brinco"), 650);
  }

  function crear(tamano, estado) {
    const svg = lienzo("0 0 64 64", tamano || 44, "bot");
    if ((tamano || 44) <= 26) svg.classList.add("bot--mini");
    svg.append(dibujo());
    poner(svg, estado);
    svg.addEventListener("click", () => brinco(svg));
    return svg;
  }

  // ---------------------------------------------------------------- pupilas que siguen al puntero (bienvenida)
  // Mueve la mirada del robot hacia el puntero, como mucho 2 px (en unidades del dibujo). `activo()` dice si se ve la
  // bienvenida: si no, no se hace nada. Un solo rAF pendiente a la vez, y solo cuando el puntero se mueve.
  function seguirPuntero(svg, activo) {
    const mirada = svg.querySelector(".b-mirada");
    const calma = matchMedia("(prefers-reduced-motion: reduce)");      // con «reducir movimiento», la mirada se queda quieta
    let x = 0, y = 0, pendiente = false;
    const mover = () => {
      pendiente = false;
      if (calma.matches || !activo() || !svg.isConnected || !svg.classList.contains("bot--reposo")) {
        if (mirada.style.transform) mirada.style.transform = "";
        return;
      }
      const r = svg.getBoundingClientRect();
      if (!r.width) return;
      const cx = r.left + r.width * 0.5, cy = r.top + r.height * 0.4;
      const dx = x - cx, dy = y - cy, d = Math.hypot(dx, dy) || 1;
      const k = Math.min(1, d / 260) * 2;
      mirada.style.transform = `translate(${(dx / d * k).toFixed(2)}px, ${(dy / d * k).toFixed(2)}px)`;
    };
    document.addEventListener("pointermove", (e) => {
      x = e.clientX; y = e.clientY;
      if (!pendiente && !calma.matches && activo()) { pendiente = true; requestAnimationFrame(mover); }
    }, { passive: true });
  }

  // ---------------------------------------------------------------- las máquinas (viewBox 0 0 24 24)
  // Un monitor pequeño con cara: dormida con «z», desperezándose, despierta, atenta con un cursor o con un candadito
  function maquina(estado, tamano) {
    const svg = lienzo("0 0 24 24", tamano || 20, "cara");
    svg.append(
      h("path", { class: "m-pie", d: "M12 16.8 V19.6 M8.2 20.6 H15.8" }),
      h("rect", { class: "m-casco", x: 2.4, y: 3, width: 19.2, height: 13.8, rx: 3.2 }),
      h("rect", { class: "m-pantalla", x: 4.7, y: 5.3, width: 14.6, height: 9.2, rx: 1.8 }),
      h("g", { class: "m-ojos" },
        h("rect", { class: "m-ojo", x: 8.1, y: 7.6, width: 2.3, height: 3.6, rx: 1.15 }),
        h("rect", { class: "m-ojo", x: 13.6, y: 7.6, width: 2.3, height: 3.6, rx: 1.15 })),
      h("path", { class: "m-dormidos", d: "M7.8 9.8 Q9.25 11.2 10.7 9.8 M13.3 9.8 Q14.75 11.2 16.2 9.8" }),
      h("rect", { class: "m-cursor", x: 11, y: 11.9, width: 2, height: 1.4, rx: 0.3 }),
      h("path", { class: "m-z", d: "M17.4 0.9 H20.2 L17.4 3.7 H20.2" }),
      h("g", { class: "m-candado" },
        h("path", { class: "m-arco", d: "M16.6 17.4 V16 A2 2 0 0 1 20.6 16 V17.4" }),
        h("rect", { class: "m-cuerpo", x: 15.4, y: 17.2, width: 6.4, height: 5, rx: 1.2 })));
    ponerMaquina(svg, estado);
    return svg;
  }
  function ponerMaquina(svg, estado) {
    const e = CARAS.includes(estado) ? estado : "despierta";
    for (const x of CARAS) svg.classList.toggle("cara--" + x, x === e);
  }
  // la cara según el estado que da hoy el servidor para cada máquina (engine.py, _mstate). `trabaja`: es la máquina en
  // la que se está haciendo la práctica ahora mismo
  function caraMaquina(estado, trabaja) {
    const st = String(estado || "");
    if (/inicies sesión|tu contraseña/.test(st)) return "candado";
    if (st === "lista") return trabaja ? "atenta" : "despierta";
    if (/^(no |apagada)/.test(st)) return "duerme";
    return "despereza";        // buscándola, encendiéndola, arrancando…
  }

  // qué pose va con una fila de herramienta en marcha, por lo que dice (los textos de herramientas.py y agente.py)
  function estadoHerramienta(texto) {
    const t = String(texto || "");
    if (/mirando la pantalla|para ver su pantalla|mirant la pantalla/i.test(t)) return "mira";
    if (/buscando|cercant|miro la ayuda|repasando|pensando qué hay que consultar/i.test(t)) return "busca";
    return "teclea";
  }

  // ---------------------------------------------------------------- cosillas de la bienvenida (viewBox 0 0 24 24)
  const COSILLAS = [
    [["circle", { class: "cs-dientes", cx: 12, cy: 12, r: 6.4 }], ["circle", { cx: 12, cy: 12, r: 2.6 }]],
    [["path", { d: "M9 4.5 Q6 4.5 6 7.5 V10 Q6 12 4 12 Q6 12 6 14 V16.5 Q6 19.5 9 19.5" }],
      ["path", { d: "M15 4.5 Q18 4.5 18 7.5 V10 Q18 12 20 12 Q18 12 18 14 V16.5 Q18 19.5 15 19.5" }]],
    [["rect", { x: 2.5, y: 4.5, width: 19, height: 15, rx: 3 }], ["path", { d: "M6.5 9.5 L9.5 12 L6.5 14.5 M11.5 15 H16" }]],
    [["rect", { x: 6.5, y: 6.5, width: 11, height: 11, rx: 2 }], ["rect", { x: 9.5, y: 9.5, width: 5, height: 5, rx: 0.8 }],
      ["path", { d: "M9.5 6.5 V3.5 M14.5 6.5 V3.5 M9.5 17.5 V20.5 M14.5 17.5 V20.5 M6.5 9.5 H3.5 M6.5 14.5 H3.5 M17.5 9.5 H20.5 M17.5 14.5 H20.5" }]],
    [["path", { d: "M7 18.5 H17.5 A4 4 0 0 0 17.5 10.5 A5.5 5.5 0 0 0 7 9.5 A4.5 4.5 0 0 0 7 18.5 Z" }]],
    [["path", { d: "M8 11 V7.5 A4 4 0 0 1 15.6 5.6" }], ["rect", { x: 5, y: 11, width: 14, height: 9.5, rx: 2.2 }],
      ["path", { d: "M12 14.6 V16.8" }]],
  ];
  function cosillas() {
    const caja = document.createElement("div");
    caja.className = "a-cosillas";
    caja.setAttribute("aria-hidden", "true");
    COSILLAS.forEach((partes, i) => {
      const svg = lienzo("0 0 24 24", 30, "cosilla cs-" + (i + 1));
      for (const [tag, attrs] of partes) svg.append(h(tag, attrs));
      caja.append(svg);
    });
    return caja;
  }

  // ---------------------------------------------------------------- confeti (una vez, 1,6 s, y se quita)
  function confeti(donde) {
    if (!donde || matchMedia("(prefers-reduced-motion: reduce)").matches) return null;
    const caja = document.createElement("div");
    caja.className = "a-confeti";
    caja.setAttribute("aria-hidden", "true");
    for (let i = 0; i < 16; i++) caja.append(document.createElement("i"));
    donde.append(caja);
    setTimeout(() => caja.remove(), 1700);
    return caja;
  }

  // con la página oculta, todo quieto (las animaciones se pausan con una clase en <html>)
  const oculta = () => document.documentElement.classList.toggle("sa-oculta", document.hidden);
  document.addEventListener("visibilitychange", oculta);
  oculta();

  return { ESTADOS, CARAS, crear, poner, brinco, seguirPuntero, maquina, ponerMaquina, caraMaquina, estadoHerramienta,
    cosillas, confeti };
})();
