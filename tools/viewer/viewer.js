// WFS setup viewer: JSON setups -> top view, front/side/3D views, hover info, simulated sound field.
// Needs wfsgeom.js and wfsfield.js (the sound field needs WebGL2); link.js (optional) connects it to Pd.
// API for other pages or scripts: WFSViewer.load(spec, filename) shows a parsed JSON setup.
//
// How the page works
//   data      files[]: one entry per setup {name, spec (the JSON), S (WFSGeom.buildSetup(spec): speakers, hull,
//             globals), error}; cur is the shown one.  A setup in the field view also carries its sources
//             (f.sources, f.sel, f.selset), the frequency (f.freq), the slice (f.slice) and the sweet spot (f.sweet).
//   drawing   render() builds one box per view (top, 3D, front, side or the sound field) and drawView() draws each
//             into an SVG; the sound-field view has a WebGL canvas (wfsfield.js) behind its SVG, and the SVG holds
//             the speakers, the sources and the pointer handling.  Nothing is drawn incrementally except the 3D
//             rotation (redrawView), the field's zoom and the sources moved by a Pd patch (refreshSources).
//   state     ui (layout, kept in localStorage), orbit (the 3D camera), hover / hoverArray (what the pointer is on)
//             and fld (the settings of the field view: they are shared by all setups).
//   sections  loading - svg helpers - views - sound field - hover - side panel - wiring (event handlers, API).
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const NS = "http://www.w3.org/2000/svg";
  // one colour per array (the arrays of a setup are numbered in the order of the JSON), wrapped around
  const COLORS = ["#2a6fdb", "#e07b00", "#2a9d55", "#b03fb5", "#c8332f", "#0f9fb0", "#8a6d1f", "#6b6bd6"];
  // number -> text with n decimals (and no "-0.000" for tiny negative values)
  const fx = (v, n = 3) => (Math.abs(v) < 5e-12 ? 0 : v).toFixed(n);
  // HTML-escape text from the JSON (names, comments) before it goes into innerHTML
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  const files = []; // {name, spec, S, error}
  let cur = -1, hover = -1, hoverArray = -1;
  let orbit = { az: -30, el: 25 };
  // layout: share of the left column of the views (dragged with the splitter), legend open or folded, side
  // panel (info and legend) shown;
  // kept in localStorage, so they survive a reload
  const ui = Object.assign({ lw: 0.5, legend: true, side: true }, JSON.parse(localStorage.getItem("wfsviewer.ui") || "{}"));
  // (writes the layout settings)
  const saveUi = () => localStorage.setItem("wfsviewer.ui", JSON.stringify(ui));
  // sound field: shared settings, and one canvas + WebGL renderer reused across renders
  const fld = { type: WFSField.TYPE_AUTO, f: 500, mode: 0, anim: true, plane: 0, dir: WFSField.DIR_CARDIOID, a: 0.03, srcs: 0, canvas: null, gl: null, err: null, view: null,
    // sweet-spot selection (roadmap item 8, tools/wfsmodel.py sweet_window): on/off, radius and taper margin [m],
    // what a drag in the field view moves (0 source, 1 sweet-spot centre); the centre is kept per setup (f.sweet)
    sweet: false, sr: 0.5, sm: 0.3, drag: 0,
    // hybrid (roadmap item 14, wfsmodel.Hybrid): local WFS in the high band: on/off, crossover [Hz] (0: the aliasing
    // frequency of the setup, the prefilter's upper corner) and the high band's radius [m]; the centre and the margin
    // are the sweet spot's
    hy: false, hf: 0, hr: 0.25, hm: 0, // hm: the high band's mode, 0 window (local WFS), 1 VBAP pair
    // zoom of the field view around the middle of the setup (1 = the array with a quarter of its size around it)
    zoom: 1 };
  // the sweet spot of setup f as wfsfield.js wants it, or null when off
  const sweetSpot = (f) => (fld.sweet && f.sweet ? { centre: f.sweet, radius: fld.sr, margin: fld.sm } : null);
  // the hybrid of setup f as wfsfield.js wants it ({freq, centre, radius, margin}), or null when off
  const hybridFreq = (f) => fld.hf || Math.max(200, f.S.pf[2]);
  const hybridSpec = (f) => (fld.hy && f.sweet ? { freq: hybridFreq(f), centre: f.sweet, radius: fld.hr, margin: fld.sm, mode: fld.hm ? "vbap" : "window" } : null);

  // ---------------------------------------------------------------- loading
  function load(spec, filename) {
    let entry;
    try {
      entry = { name: filename || spec.name || "setup", spec, S: WFSGeom.buildSetup(spec) };
    } catch (e) {
      entry = { name: filename || "setup", spec, error: String(e && e.message || e) };
    }
    const k = files.findIndex((f) => f.name === entry.name);
    if (k >= 0) files[k] = entry; else files.push(entry);
    select(k >= 0 ? k : files.length - 1);
    return entry;
  }

  // Read dropped / picked File objects, parse them as JSON and show each (a file that is not valid JSON gets a tab
  // that shows the error instead).
  function loadFiles(list) {
    for (const f of list) {
      f.text().then((t) => {
        let spec;
        try { spec = JSON.parse(t); } catch (e) {
          files.push({ name: f.name, error: "not valid JSON: " + e.message });
          select(files.length - 1);
          return;
        }
        load(spec, f.name);
      });
    }
  }

  // Show setup number k: forget the hover state and the tooltip of the previous one, redraw tabs and views.
  function select(k) {
    cur = k; hover = -1; hoverArray = -1;
    $("tip").hidden = true;
    renderTabs(); render();
  }

  // One button per loaded setup in the header; the shown one is marked.
  function renderTabs() {
    const nav = $("tabs");
    nav.textContent = "";
    files.forEach((f, k) => {
      const b = document.createElement("button");
      b.textContent = f.name;
      if (k === cur) b.className = "on";
      b.onclick = () => select(k);
      nav.appendChild(b);
    });
  }

  // ---------------------------------------------------------------- svg helpers
  // create an SVG element with attributes and append it to parent
  function el(tag, attrs, parent) {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  }
  // an SVG <text> (anchor: "start" | "middle" | "end")
  function txt(s, x, y, cls, parent, anchor) {
    const t = el("text", { x, y, class: cls || "", "text-anchor": anchor || "start" }, parent);
    t.textContent = s;
    return t;
  }

  // convex polygon of {p : a·p >= b} for half-planes [a(2), b], clipped from a large box
  function halfPlanePolygon(hp, big) {
    let poly = [[-big, -big], [big, -big], [big, big], [-big, big]];
    for (const [a, b] of hp) {
      const out = [];
      for (let i = 0; i < poly.length; i++) {
        const p = poly[i], q = poly[(i + 1) % poly.length];
        const fp = a[0] * p[0] + a[1] * p[1] - b, fq = a[0] * q[0] + a[1] * q[1] - b;
        if (fp >= 0) out.push(p);
        if ((fp >= 0) !== (fq >= 0)) {
          const t = fp / (fp - fq);
          out.push([p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])]);
        }
      }
      poly = out;
      if (!poly.length) break;
    }
    return poly;
  }

  // ---------------------------------------------------------------- views
  // A view maps 3D points to 2D (u right, v up); "orbit" also returns a depth for sorting.
  function viewDefs(S) {
    const zs = S.spk.map((s) => s.pos[2]);
    const hasZ = Math.max(...zs) - Math.min(...zs) > 1e-6 || S.dim === 1;
    // either the sound field (it shows the speakers too) or the map: top view, and the 3D views for setups
    // with height
    if ($("field").checked) {
      const d = WFSField.SLICES[fld.plane];
      return [{ id: "field", title: `sound field, ${d.name} plane (drag a source; drag the background to pan, wheel to zoom)`, field: true,
        map: (p) => [p[d.u], p[d.v]], ax: ["xyz"[d.u], "xyz"[d.v]] }];
    }
    const v = [{ id: "top", title: "top view (x → , y ↑)", map: (p) => [p[0], p[1]], ax: ["x", "y"] }];
    if (hasZ) {
      v.push({ id: "orbit", title: "3D (drag to rotate)", orbit: true, map: orbitMap });
      v.push({ id: "front", title: "front view (x → , z ↑)", map: (p) => [p[0], p[2]], ax: ["x", "z"] });
      v.push({ id: "side", title: "side view (y → , z ↑)", map: (p) => [p[1], p[2]], ax: ["y", "z"] });
    }
    return v;
  }
  // The 3D view's projection: rotate by the azimuth around z, then tilt by the elevation.  Returns [u, v, depth]:
  // u right, v up on the screen, depth for painting the far speakers first.
  function orbitMap(p) {
    const a = (orbit.az * Math.PI) / 180, e = (orbit.el * Math.PI) / 180;
    const x = p[0] * Math.cos(a) + p[1] * Math.sin(a);
    const y = -p[0] * Math.sin(a) + p[1] * Math.cos(a);
    return [x, p[2] * Math.cos(e) + y * Math.sin(e), -y * Math.cos(e) + p[2] * Math.sin(e)];
  }

  // Draw everything for the shown setup: the side panel, then one box per view (in a two-column grid; the field
  // view is tall when there are more than two) and each view's SVG.  Called after every change of the setup or the
  // options in the header.
  function render() {
    const views = $("views");
    views.textContent = "";
    fld.view = null;
    const f = files[cur];
    renderSide(f);
    if (!f || f.error) {
      const d = document.createElement("div");
      d.id = "empty";
      d.innerHTML = f ? `<p class="err">${esc(f.name)}: ${esc(f.error)}</p>` : $("empty-tpl").innerHTML;
      views.className = "single";
      views.appendChild(d);
      return;
    }
    const defs = viewDefs(f.S);
    views.className = defs.length === 1 ? "single" : "";
    views.style.gridTemplateColumns = defs.length === 1 ? "" : `minmax(0, ${ui.lw}fr) minmax(0, ${1 - ui.lw}fr)`;
    // create all boxes first, so that they have their final size when drawn
    const boxes = defs.map((v) => {
      const box = document.createElement("div");
      box.className = "view" + (v.orbit ? " orbit" : "") + (v.field ? " field" + (defs.length > 2 ? " tall" : "") : "");
      box.dataset.id = v.id;
      const h = document.createElement("h2");
      h.textContent = v.title;
      box.appendChild(h);
      views.appendChild(box);
      return box;
    });
    defs.forEach((v, k) => { drawView(boxes[k], v, f); boxes[k].appendChild(boxes[k].querySelector("h2")); });
    if (defs.length > 1) splitter(views);
  }

  // the handle between the two columns: drag to resize the left column (top view), double-click: back to half.
  // While dragging only the grid changes (the svgs scale), the views are redrawn at the end.
  function splitter(views) {
    const h = document.createElement("div");
    h.className = "split";
    h.title = "drag to resize the views, double-click: equal halves";
    h.style.left = `calc(${100 * ui.lw}% - 3px)`;
    views.appendChild(h);
    let on = false;
    h.addEventListener("pointerdown", (e) => { on = true; h.setPointerCapture(e.pointerId); e.preventDefault(); });
    h.addEventListener("pointermove", (e) => {
      if (!on) return;
      const r = views.getBoundingClientRect();
      ui.lw = Math.max(0.1, Math.min(0.85, (e.clientX - r.left) / r.width));
      views.style.gridTemplateColumns = `minmax(0, ${ui.lw}fr) minmax(0, ${1 - ui.lw}fr)`;
      h.style.left = `calc(${100 * ui.lw}% - 3px)`;
    });
    const end = () => { if (on) { on = false; saveUi(); render(); } };
    h.addEventListener("pointerup", end);
    h.addEventListener("pointercancel", end);
    h.addEventListener("dblclick", () => { ui.lw = 0.5; saveUi(); render(); });
  }

  // Draw one view v (see viewDefs: map = how 3D points become 2D) of setup f into its box.  Steps: scale to the
  // box (bounds of speakers and ref, plus the sources in the field view; the field view also has the zoom), the
  // grid or the 3D floor, the hull, the reference point, the speakers (with normals, labels and the hover),
  // then the field view's canvas / sources / controls, or the 3D view's drag-to-rotate.
  function drawView(box, v, f) {
    const S = f.S, spec = f.spec;
    const W = box.clientWidth, H = box.clientHeight;
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}` }, box);
    box.insertBefore(svg, box.firstChild); // under the controls and the readout, which a redraw keeps
    // bounds: speakers and ref (orbit: a sphere around them, so rotating doesn't rescale)
    const pts = S.spk.map((s) => s.pos).concat([S.ref]);
    if (v.field && f.sources) f.sources.forEach((q) => { if (q) pts.push(q.pos); }); // (the field view also shows the sources)
    let u0, u1, v0, v1;
    if (v.orbit) {
      const c = [0, 1, 2].map((k) => 0.5 * (Math.min(...pts.map((p) => p[k])) + Math.max(...pts.map((p) => p[k]))));
      const r = Math.max(...pts.map((p) => Math.hypot(p[0] - c[0], p[1] - c[1], p[2] - c[2]))) || 1;
      const m = v.map(c);
      [u0, u1, v0, v1] = [m[0] - r, m[0] + r, m[1] - r, m[1] + r];
    } else {
      const m = pts.map(v.map);
      [u0, u1] = [Math.min(...m.map((p) => p[0])), Math.max(...m.map((p) => p[0]))];
      [v0, v1] = [Math.min(...m.map((p) => p[1])), Math.max(...m.map((p) => p[1]))];
      { // room around the array for the sources
        const e = 0.25 * Math.max(u1 - u0, v1 - v0, 1);
        [u0, u1, v0, v1] = [u0 - e, u1 + e, v0 - e, v1 + e];
      }
    }
    const pad = 36, mU = Math.max(u1 - u0, 0.5), mV = Math.max(v1 - v0, 0.5);
    const vs = viewState(v), zm = v.orbit ? 1 : v.field ? fld.zoom : vs.zoom;
    const sc = Math.min((W - 2 * pad) / mU, (H - 2 * pad - 14) / mV) * zm;
    const cu0 = 0.5 * (u0 + u1), cv0 = 0.5 * (v0 + v1);
    const cu = cu0 - (v.orbit ? 0 : vs.pan[0]), cv = cv0 - (v.orbit ? 0 : vs.pan[1]); // pan: the content follows the pointer
    box._m = { W, H, sc, cu, cv, cu0, cv0 };
    // view coordinates (u right, v up, in metres) -> pixels, and a 3D point -> [x, y, depth] in pixels
    const X = (u) => W / 2 + (u - cu) * sc, Y = (vv) => H / 2 + 7 - (vv - cv) * sc;
    const P = (p) => { const m = v.map(p); return [X(m[0]), Y(m[1]), m[2] || 0]; };
    if (v.field) fieldCanvas(box, svg, f, { W, H, sc, cu, cv });

    // grid (1 m, or 0.5 m for small setups) and axes
    const ga = el("g", {}, svg);
    if (!v.orbit) {
      const step = mU < 3 && mV < 3 ? 0.5 : 1;
      const uA = cu - W / 2 / sc, uB = cu + W / 2 / sc, vA = cv - H / 2 / sc, vB = cv + H / 2 / sc;
      for (let g = Math.ceil(uA / step) * step; g <= uB; g += step) {
        el("line", { x1: X(g), y1: 0, x2: X(g), y2: H, class: Math.abs(g) < 1e-9 ? "axisl" : "grid" }, ga);
        txt(`${+g.toFixed(2)}`, X(g) + 2, H - 4, "axis", ga);
      }
      for (let g = Math.ceil(vA / step) * step; g <= vB; g += step) {
        el("line", { x1: 0, y1: Y(g), x2: W, y2: Y(g), class: Math.abs(g) < 1e-9 ? "axisl" : "grid" }, ga);
        txt(`${+g.toFixed(2)}`, 4, Y(g) - 2, "axis", ga);
      }
      txt(`${v.ax[0]} [m]`, W - 6, H - 4, "axis", ga, "end");
      txt(`${v.ax[1]} [m]`, 4, 30, "axis", ga);
    } else {
      // floor circle grid at z = 0 and the axes
      const r = Math.ceil(Math.max(mU, mV) / 2);
      for (let k = 1; k <= r; k++) {
        const d = [];
        for (let i = 0; i <= 64; i++) {
          const a = (i / 64) * 2 * Math.PI;
          const q = P([k * Math.cos(a), k * Math.sin(a), 0]);
          d.push((i ? "L" : "M") + q[0].toFixed(1) + "," + q[1].toFixed(1));
        }
        el("path", { d: d.join(""), class: "grid", fill: "none" }, ga);
      }
      const o = P([0, 0, 0]);
      [["x", [1, 0, 0]], ["y", [0, 1, 0]], ["z", [0, 0, 1]]].forEach(([n, a]) => {
        const q = P(a);
        el("line", { x1: o[0], y1: o[1], x2: q[0], y2: q[1], class: "axisl" }, ga);
        txt(n, q[0] + 3, q[1] - 3, "axis", ga);
      });
    }

    // hull: listening area in the plane z = ref z (top view) and the hull lines (2.5D)
    if ($("hull").checked && v.id === "top") {
      const z0 = S.ref[2];
      const hp = S.planes.filter(([n]) => Math.hypot(n[0], n[1]) > 1e-6).map(([n, d]) => [[n[0], n[1]], d - n[2] * z0]);
      const poly = halfPlanePolygon(hp, 1e3);
      if (poly.length > 2 && Math.max(...poly.map((p) => Math.abs(p[0]) + Math.abs(p[1]))) < 999)
        el("path", { d: "M" + poly.map((p) => `${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`).join("L") + "Z", class: "area" }, ga);
      if (S.dim === 0)
        for (const [n, d] of S.planes) {
          const t = [-n[1], n[0]], px = n[0] * d, py = n[1] * d, L = 50;
          el("line", { x1: X(px - t[0] * L), y1: Y(py - t[1] * L), x2: X(px + t[0] * L), y2: Y(py + t[1] * L), class: "hull" }, ga);
        }
    }

    // reference point
    const r = P(S.ref);
    el("path", { d: `M${r[0] - 6},${r[1]}h12M${r[0]},${r[1] - 6}v12`, class: "ref" }, svg);

    // speakers (orbit: far ones first)
    const wmax = Math.max(...S.spk.filter((s) => !s.sub).map((s) => s.weight), 1e-9);
    const rmax = Math.max(3, Math.min(7, 0.6 * S.spacing * sc)); // circles of dense arrays stay apart
    const order = S.spk.map((s, i) => i);
    const proj = S.spk.map((s) => P(s.pos));
    if (v.orbit) order.sort((a, b) => proj[a][2] - proj[b][2]);
    const showLabels = $("labels").checked;
    // thin out labels so they stay ~14 px apart
    const lstep = Math.max(1, Math.ceil(14 / Math.max(S.spacing * sc, 1e-3)));
    const gs = el("g", {}, svg);
    for (const i of order) {
      const s = S.spk[i], [x, y] = proj[i];
      const n = P([s.pos[0] + s.normal[0], s.pos[1] + s.normal[1], s.pos[2] + s.normal[2]]);
      // subwoofers: the normal only for directional ones (omni radiate around)
      const nl = s.sub && !(s.dirA < 1) ? 0 : Math.hypot(n[0] - x, n[1] - y);
      if (nl > 1e-6) {
        const k = Math.min(14, nl) / nl;
        el("line", { x1: x, y1: y, x2: x + (n[0] - x) * k, y2: y + (n[1] - y) * k, class: "nrm" }, gs);
      }
      const col = COLORS[s.array % COLORS.length];
      // subwoofers: a large ring (their weight is a share, not a spacing)
      const c = el("circle", {
        cx: x.toFixed(1), cy: y.toFixed(1), r: (s.sub ? rmax + 4 : 1.5 + (rmax - 1.5) * s.weight / wmax).toFixed(1),
        fill: col, "fill-opacity": (s.sub ? 0.35 : 0.1 + 0.9 * s.taper).toFixed(2), stroke: col,
        class: "spk" + (s.sub ? " sub" : "") + (i === hover ? " hi" : hoverArray >= 0 && s.array !== hoverArray ? " dim" : ""),
        "data-i": i,
      }, gs);
      c.addEventListener("mouseenter", (e) => setHover(i, e));
      c.addEventListener("mousemove", moveTip);
      c.addEventListener("mouseleave", () => setHover(-1));
      if (showLabels && (i % lstep === 0 || i === hover)) txt(`${s.channel}`, x + 5, y - 5, "", gs); // the output channel as the setup gives it
    }

    if (v.field) fieldOverlay(box, svg, f, X, Y, v);
    else if (f.sources) { // the map shows the sources too (numbered when there are several; the selected one filled)
      const gq = el("g", {}, svg), several = f.sources.filter(Boolean).length > 1;
      f.sources.forEach((q, i) => {
        if (!q) return;
        const [x, y] = P(q.pos);
        el("circle", { cx: x.toFixed(1), cy: y.toFixed(1), r: 6, class: "src" + (i === f.sel ? " main" : "") + (q.on === 0 ? " muted" : ""), style: "cursor:default" }, gq);
        if (several) txt(`${i}`, x + 9, y + 4, "srcn", gq);
      });
    }
    if (!v.orbit && !v.field) panZoom(box, v.id);
    // rotating redraws the svg, so the handlers sit on the box, which stays (and keeps the pointer capture)
    if (v.orbit && !box.dataset.drag) {
      box.dataset.drag = "1";
      let drag = null;
      box.addEventListener("pointerdown", (e) => {
        drag = [e.clientX, e.clientY, orbit.az, orbit.el];
        box.setPointerCapture(e.pointerId);
        e.preventDefault();
      });
      box.addEventListener("pointermove", (e) => {
        if (!drag) return;
        orbit.az = drag[2] - (e.clientX - drag[0]) * 0.5;
        orbit.el = Math.max(-90, Math.min(90, drag[3] + (e.clientY - drag[1]) * 0.5));
        redrawView("orbit");
      });
      const end = () => { drag = null; };
      box.addEventListener("pointerup", end);
      box.addEventListener("pointercancel", end);
    }
  }

  // pan (in metres) and zoom of a flat view; the sound field's zoom is fld.zoom
  const vstate = {};
  function viewState(v) { return vstate[v.id] || (vstate[v.id] = { pan: [0, 0], zoom: 1 }); }

  // Pan by dragging the background and zoom with the wheel (about the pointer) in a flat view; handlers sit on the
  // box (which a redraw keeps, with the pointer capture).  field: the sound field's own zoom state, redraw by setZoom.
  function panZoom(box, id, field) {
    if (box.dataset.pz) return;
    box.dataset.pz = "1";
    const st = () => vstate[id] || (vstate[id] = { pan: [0, 0], zoom: 1 });
    let drag = null, raf = 0;
    const redraw = () => { if (!raf) raf = requestAnimationFrame(() => { raf = 0; redrawView(id); }); };
    box.addEventListener("pointerdown", (e) => {
      if (e.button !== 0 || e.wfsHandled || !e.target.closest("svg") || !box._m) return;
      drag = { x: e.clientX, y: e.clientY, p: st().pan.slice() };
      box.setPointerCapture(e.pointerId);
    });
    box.addEventListener("pointermove", (e) => {
      if (!drag || !box._m) return;
      const m = box._m, z = st();
      z.pan = [drag.p[0] + (e.clientX - drag.x) / m.sc, drag.p[1] - (e.clientY - drag.y) / m.sc];
      redraw();
    });
    const end = () => { drag = null; };
    box.addEventListener("pointerup", end);
    box.addEventListener("pointercancel", end);
    box.addEventListener("dblclick", (e) => { // background: view reset
      if (e.target.closest("svg") && !e.wfsHandled) { st().pan = [0, 0]; if (field) field(1); else st().zoom = 1; redraw(); }
    });
    if (!field) box.addEventListener("wheel", (e) => {
      e.preventDefault();
      const m = box._m, z = st();
      if (!m) return;
      const k = Math.exp(-0.0015 * e.deltaY), nz = Math.max(0.25, Math.min(16, z.zoom * k)), kk = nz / z.zoom;
      const r = box.getBoundingClientRect(), px = e.clientX - r.left - m.W / 2, py = e.clientY - r.top - m.H / 2 - 7;
      const un = (m.cu + px / m.sc) - px / (m.sc * kk), vn = (m.cv - py / m.sc) + py / (m.sc * kk); // point under the pointer stays
      z.pan = [z.pan[0] + m.cu - un, z.pan[1] + m.cv - vn];
      z.zoom = nz;
      redraw();
    }, { passive: false });
  }

  // Draw view id again in its box (the 3D view while it is rotated), keeping the box and its controls.
  function redrawView(id) {
    const f = files[cur];
    const box = document.querySelector(`.view[data-id="${id}"]`);
    if (!f || !box) return;
    const v = viewDefs(f.S).find((d) => d.id === id);
    box.querySelector("svg").remove();
    drawView(box, v, f);
    box.appendChild(box.querySelector("h2"));
  }

  // ---------------------------------------------------------------- sound field
  function defaultSource(S) {
    const xs = S.spk.map((s) => s.pos[0]), ys = S.spk.map((s) => s.pos[1]);
    const ext = Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys), 1);
    // behind the front (largest y) of the array, a bit off the centre line
    return WFSField.source({ pos: [S.ref[0] + 0.1 * ext, Math.max(...ys) + 0.2 * ext, S.ref[2]] });
  }

  // A CSS colour variable (--bg ...) as [r, g, b] in 0..1, for the shader (background = the middle of the pressure scale).
  function cssColor(name) {
    const c = document.createElement("canvas").getContext("2d");
    c.fillStyle = getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "#fff";
    const h = c.fillStyle; // #rrggbb
    return [1, 3, 5].map((k) => parseInt(h.slice(k, k + 2), 16) / 255);
  }

  // the canvas behind the svg of the field view, sized to the box; m: mapping of drawView
  function fieldCanvas(box, svg, f, m) {
    // f.sources: the sources by number (a live link fills them, see link.js), f.sel the one the field shows
    if (!f.sources) f.sources = [];
    if (!f.sources.some(Boolean)) f.sources[0] = defaultSource(f.S);
    if (!f.sources[f.sel]) f.sel = f.sources.findIndex(Boolean);
    f.src = f.sources[f.sel];
    if (!f.selset) f.selset = new Set();
    if (f.freq === undefined) // first view of a setup: start below the aliasing frequency
      f.freq = Math.max(50, Math.min(1000, Math.round(0.6 * f.S.c / (2 * f.S.spacing) / 10) * 10));
    fld.f = f.freq;
    if (!f.slice || f.slice.plane !== fld.plane) f.slice = { plane: fld.plane, off: f.S.ref[WFSField.SLICES[fld.plane].n] };
    if (!fld.canvas && !fld.err) {
      fld.canvas = document.createElement("canvas");
      try { fld.gl = WFSField.Renderer(fld.canvas); } catch (e) { fld.err = String(e.message || e); }
    }
    fld.view = { box, svg, f, m };
    if (fld.err) {
      const d = document.createElement("div");
      d.className = "fieldinfo";
      d.textContent = "no sound field: " + fld.err;
      box.appendChild(d);
      return;
    }
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    fld.canvas.width = Math.round(m.W * dpr);
    fld.canvas.height = Math.round(m.H * dpr);
    box.insertBefore(fld.canvas, svg);
  }

  // The colour bar of the field view: what the colours mean, with the scale and its unit.  The colours are those of the
  // shader in wfsfield.js (pressure: red / blue around the background, level / error / aliasing: the sequential map).
  const MINUS = "\u2212";
  const CBARS = [
    { title: "pressure (× RMS)", min: -1.5, max: 1.5, ticks: [-1.5, -0.75, 0, 0.75, 1.5], t: (v) => (v + 1.5) / 3,
      label: (v) => (v < 0 ? MINUS : v > 0 ? "+" : "") + Math.abs(v).toString(), note: "real part of p, re the RMS over the listening area" },
    { title: "level (dB re RMS)", min: -30, max: 10, ticks: [-30, -20, -10, 0, 10], t: (v) => (v + 30) / 40,
      label: (v) => (v < 0 ? MINUS : v > 0 ? "+" : "") + Math.abs(v), note: "" },
    { title: "error (dB re wanted field)", min: -40, max: 0, ticks: [-40, -30, -20, -10, 0], t: (v) => (v + 40) / 40,
      label: (v) => (v < 0 ? MINUS : "") + Math.abs(v), note: "difference to the fitted wanted field" },
    { title: "aliasing frequency (Hz, log)", min: 100, max: 20000, ticks: [100, 200, 500, 1000, 2000, 5000, 10000, 20000],
      t: (v) => Math.log(v / 100) / Math.log(200), label: (v) => (v >= 1000 ? `${v / 1000}k` : `${v}`),
      note: "hatched: aliased at the chosen frequency" },
  ];
  // Draw the colour bar of the current mode (canvas with the colours of the shader, ticks and unit); only when the
  // mode or the colour theme changed.
  function colorbar(V) {
    if (!V.cb) return;
    const bg = getComputedStyle(document.documentElement).getPropertyValue("--bg"), key = fld.mode + bg;
    if (V.cbKey === key) return; // only when the mode or the colour theme changed
    V.cbKey = key;
    const cb = CBARS[fld.mode], W = 220, H = 12, dpr = Math.min(window.devicePixelRatio || 1, 2);
    const cv = document.createElement("canvas");
    cv.width = W * dpr; cv.height = H * dpr; cv.style.width = `${W}px`; cv.style.height = `${H}px`;
    const g = cv.getContext("2d"), img = g.createImageData(cv.width, cv.height);
    const mid = cssColor("--bg"), pos = [0.80, 0.16, 0.13], neg = [0.13, 0.38, 0.80];
    for (let x = 0; x < cv.width; x++) {
      const t = (x + 0.5) / cv.width;
      let rgb;
      if (fld.mode === 0) { // as the shader: mix(background, red or blue, |v|^0.8), v = value / 1.5
        const v = Math.max(-1, Math.min(1, -1 + 2 * t)), k = Math.abs(v) ** 0.8, tgt = v > 0 ? pos : neg;
        rgb = [0, 1, 2].map((i) => mid[i] + (tgt[i] - mid[i]) * k);
      } else rgb = WFSField.seqColor(t);
      for (let y = 0; y < cv.height; y++) img.data.set([...rgb.map((c) => Math.round(c * 255)), 255], 4 * (y * cv.width + x));
    }
    g.putImageData(img, 0, 0);
    const ticks = cb.ticks.map((v) => `<span style="left:${(100 * cb.t(v)).toFixed(1)}%">${cb.label(v)}</span>`).join("");
    V.cb.innerHTML = `<div class="cbtitle">${cb.title}</div>`;
    V.cb.appendChild(cv);
    V.cb.insertAdjacentHTML("beforeend", `<div class="cbticks" style="width:${W}px">${ticks}</div>` +
      (cb.note ? `<div class="cbnote">${cb.note}</div>` : ""));
  }

  // Everything that follows from the current source(s), frequency, slice and options: the parameters of the sources
  // (wfsfield.sourceParams), the renderer (fld.gl.set + draw) and the readout under the view (what the aliasing
  // frequency is, how many taps play, sources summed).  Called on every change, also while a source is dragged.
  function fieldUpdate() {
    const V = fld.view;
    if (!V || fld.err || !V.box.isConnected) return;
    colorbar(V);
    const { f, m } = V, S = f.S;
    // world rectangle of the box (inverse of X/Y in drawView)
    const rect = [m.cu - m.W / 2 / m.sc, m.cu + m.W / 2 / m.sc, m.cv + (7 - m.H / 2) / m.sc, m.cv + (m.H / 2 + 7) / m.sc];
    // (the params of a muted source are made all the same: its field is hidden below)
    const on = f.src.on; f.src.on = 1;
    const params = WFSField.sourceParams(S, f.src), ss = sweetSpot(f), hy = hybridSpec(f);
    f.src.on = on;
    // the sources that sound: only the shown one, or all that are on ("sources" menu; the aliasing map always
    // belongs to the shown source).  Incoherent = independent signals, the powers add; coherent = one signal,
    // the pressures add (the only reading of the instantaneous pressure, so that mode is coherent whatever the menu says)
    let srcs = null;
    if (fld.srcs && fld.mode !== 3) {
      const on = f.sources.filter((q) => q && q.on !== 0);
      if (on.length) srcs = on.map((q) => WFSField.sourceParams(S, q));
    }
    const incoherent = fld.srcs === 1 && fld.mode !== 0;
    // nothing sounds (the shown source is off; with "all" sources: none is on): no field, the map only
    const silent = fld.srcs && fld.mode !== 3 ? !f.sources.some((q) => q && q.on !== 0) : on === 0;
    fld.canvas.style.visibility = silent ? "hidden" : "";
    fld.gl.set({ S, params, f: fld.f, rect, slice: WFSField.slice(fld.plane, f.slice.off), dir: { mode: fld.dir, a: fld.a },
      mode: fld.mode, mid: cssColor("--bg"), ss, hy, srcs, sum: incoherent ? 1 : 0 });
    fld.gl.draw(fld.phase || 0);
    markActive(V.svg, S, params, ss, hy);
    const sig = params[0] === 0 ? "plane wave" : params[0] < 0 ? "focused" : "point (behind the array)";
    // the aliasing frequency at ref from the ray model (2.5D); 3D: only the rule of thumb c / (2 spacing)
    const hz = (v) => (isFinite(v) ? `${Math.round(v)} Hz` : "–");
    let al = S.dim ? `aliasing ≳ ${hz(S.c / (2 * S.spacing))} (c / 2dx)` : `aliasing at ref ${hz(WFSField.aliasingFrequency(S, params, S.ref, null))}`;
    if (ss && !S.dim) {
      // taps that cost CPU: tapmatrix~ skips static taps with gain 0
      const n = (q) => WFSField.gains(S, params, q).filter((g) => g !== 0).length;
      al += `, with sweet spot ${hz(WFSField.aliasingFrequency(S, params, S.ref, ss))} · taps ${n(ss)} of ${n(null)}`;
    }
    if (hy && !S.dim && hy.mode === "vbap") {
      const vb = WFSField.vbapGains(S, params, hy.centre), pair = vb.c.map((v, i) => (v ? i : -1)).filter((i) => i >= 0);
      al += `, hybrid ≥ ${Math.round(hy.freq)} Hz: VBAP ${vb.b > 0 ? `speakers ${pair.join(", ")}` + (vb.b < 1 ? ` (pan ${fx(vb.b, 2)})` : "") : "off (source at ref)"}`;
    } else if (hy && !S.dim) {
      const n = (q) => WFSField.gains(S, params, q).filter((g) => g !== 0).length;
      al += `, hybrid ≥ ${Math.round(hy.freq)} Hz: ${hz(WFSField.aliasingFrequency(S, params, S.ref, hy))} · taps ${n(hy)} of ${n(null)}`;
    }
    const several = srcs && srcs.length > 1 ? `${srcs.length} sources, ${incoherent ? "incoherent" : "coherent"} · ` : "";
    V.info.textContent = `${several}source ${f.src.pos.map((v) => fx(v, 2)).join(", ")} m: ${sig} · ${al}` + (V.probe ? " · " + V.probe : "");
  }

  // the speakers that play for this source, in the field view: gain 0 (the usual WFS selection, or outside
  // the sweet spot) -> class "off" (faint outline); in the sweet spot's taper the fill shows the window, so a
  // half-filled circle plays at about half its gain.  Only the field view; the top view keeps the taper fill.
  // (with the hybrid: the band that counts at the chosen frequency - above the crossover the high band's selection)
  function markActive(svg, S, params, ss, hy) {
    const sp = WFSField.speakers(S);
    // VBAP high band at a frequency above the crossover: the pair's gains (the larger one = 1), blended with the
    // plain selection by b (wfsmodel.field)
    const vb = hy && hy.mode === "vbap" && !S.dim && fld.f >= hy.freq ? WFSField.vbapGains(S, params, hy.centre) : null;
    const vmax = vb ? Math.max(...vb.c, 1e-12) : 1;
    svg.querySelectorAll("circle.spk").forEach((c) => {
      const i = +c.dataset.i, s = S.spk[i];
      const wl = ss ? WFSField.sweetWindow(params, sp[i], ss) : 1;
      const g = WFSField.tap(params, sp[i])[1];
      const w = vb && !s.sub ? vb.b * (vb.c[i] / vmax) + (1 - vb.b) * wl : WFSField.bandWindow(params, sp[i], ss, hy, fld.f);
      const on = g !== 0 && w > 0;
      c.classList.toggle("off", !on);
      c.setAttribute("fill-opacity", (on ? (0.1 + 0.9 * s.taper) * (0.15 + 0.85 * w) : 0).toFixed(2));
    });
  }

  // requestAnimationFrame loop of the animated pressure view: only the phase changes, the field itself is not recomputed.
  function fieldAnimate(t) {
    fld.raf = 0;
    if (!fld.view || !fld.view.box.isConnected || fld.err || !fld.anim || fld.mode !== 0) return;
    fld.phase = (t / 1000) * 2 * Math.PI * 0.5; // half a cycle per second, whatever the frequency
    fld.gl.draw(fld.phase);
    fld.raf = requestAnimationFrame(fieldAnimate);
  }
  // Throttled fieldUpdate for pointer moves: at most one redraw per `ms` (the last state always follows), so that
  // dragging a source does not keep the GPU / CPU busy (on a machine that is also the audio host this showed up as
  // dropouts).  A redraw at the end of a drag is made directly.
  let fuTimer = 0, fuLast = 0;
  function fieldUpdateSoon(ms) {
    if (fuTimer) return;
    fuTimer = setTimeout(() => { fuTimer = 0; fuLast = performance.now(); fieldUpdate(); }, Math.max(0, fuLast + ms - performance.now()));
  }
  // Update the field and (re)start the animation if it is on.
  function fieldStart() {
    fieldUpdate();
    if (!fld.raf && fld.anim && fld.mode === 0) fld.raf = requestAnimationFrame(fieldAnimate);
  }

  const zoomLabel = () => `${fld.zoom.toFixed(2)}×`;

  // source marker, controls, readout and dragging of the field view
  function fieldOverlay(box, svg, f, X, Y, v) {
    if (fld.err) return;
    const V = fld.view, m = V.m, S = f.S, d = WFSField.SLICES[fld.plane];
    // the 3D point under the pointer (in the slice), and the source's position with the dragged axes replaced
    const world = (e) => {
      const r = svg.getBoundingClientRect(), sl = WFSField.slice(fld.plane, f.slice.off);
      const u = m.cu + (e.clientX - r.left - m.W / 2) / m.sc, w = m.cv + (m.H / 2 + 7 - (e.clientY - r.top)) / m.sc;
      return [0, 1, 2].map((k) => sl.origin[k] + u * sl.U[k] + w * sl.V[k]);
    };
    if (!f.sweet) f.sweet = S.ref.slice(); // the sweet spot starts at ref
    const mk = el("g", {}, svg);
    const place = () => {
      mk.textContent = "";
      // the sweet spot: radius (solid) and radius + margin (dashed, where the taper ends); a horizontal disc,
      // so it is drawn in the xy plane only
      if (fld.sweet && fld.plane === 0) {
        const [cx, cy] = v.map(f.sweet), x0 = X(cx), y0 = Y(cy);
        const hot = fld.hotSweet ? " hot" : "";
        el("circle", { cx: x0, cy: y0, r: fld.sr * m.sc, class: "sweet" + hot }, mk);
        el("circle", { cx: x0, cy: y0, r: (fld.sr + fld.sm) * m.sc, class: "sweet margin" + hot }, mk);
      }
      // the hybrid's high-band area, the same centre
      if (fld.hy && fld.hm === 0 && fld.plane === 0) {
        const [cx, cy] = v.map(f.sweet), x0 = X(cx), y0 = Y(cy);
        el("circle", { cx: x0, cy: y0, r: fld.hr * m.sc, class: "sweet hf" }, mk);
        el("circle", { cx: x0, cy: y0, r: (fld.hr + fld.sm) * m.sc, class: "sweet hf margin" }, mk);
      }
      // the sources: the one the field shows is filled, selected ones have a ring; numbers when there are several
      const [rx, ry] = v.map(S.ref), several = f.sources.filter(Boolean).length > 1;
      f.sources.forEach((q, i) => {
        if (!q) return;
        const [sx, sy] = v.map(q.pos), [x, y] = [X(sx), Y(sy)];
        if (q.type === WFSField.TYPE_PLANE) { // direction of travel: towards ref
          const dx = X(rx) - x, dy = Y(ry) - y, l = Math.hypot(dx, dy) || 1;
          el("path", { d: `M${x},${y}l${(dx / l) * 30},${(dy / l) * 30}`, class: "srcdir" }, mk);
        }
        el("circle", { cx: x, cy: y, r: 6, class: "src" + (i === f.sel ? " main" : "") + (f.selset.has(i) ? " picked" : "") + (i === fld.hot ? " hot" : "") +
          (q.on === 0 ? " muted" : "") }, mk);
        if (several) txt(`${i}`, x + 9, y + 4, "srcn", mk);
      });
    };
    // the source marker nearest to the pointer (within 14 px), or -1
    const pick = (e) => {
      const r = svg.getBoundingClientRect(), px = e.clientX - r.left, py = e.clientY - r.top;
      let best = -1, bd = 14 * 14;
      f.sources.forEach((q, i) => {
        if (!q) return;
        const [sx, sy] = v.map(q.pos), dd = (X(sx) - px) ** 2 + (Y(sy) - py) ** 2;
        if (dd < bd) { bd = dd; best = i; }
      });
      return best;
    };
    place();
    // the controls and the readout are made once per view box; a redraw of the view alone (zoom) keeps them,
    // so a slider being dragged stays alive.  Their handlers reach the current drawing through box.ov.
    box.ov = { place };
    if (box.querySelector(".fieldctl")) {
      V.info = box.querySelector(".fieldinfo");
      V.cb = box.querySelector(".cbar"); // (the bar is redrawn by fieldUpdate)
    } else fieldControls(box, f, d);
    fieldPointer(box, svg, f, d, world, pick);
    panZoom(box, "field", (z) => setZoom(z, box.querySelector(".fieldctl")));
    fieldStart();
  }

  // zoom: redraw only the field view (the slider keeps working while dragged); the wheel batches its steps
  // into one redraw per animation frame
  function setZoom(z, ctl) {
    fld.zoom = Math.max(0.25, Math.min(4, z));
    ctl.querySelector(".zval").textContent = `zoom ${zoomLabel()}`;
    const r = ctl.querySelector('[data-k="zoom"]'), v = Math.round(100 * Math.log2(fld.zoom));
    if (+r.value !== v) r.value = v;
    if (!fld.zraf) fld.zraf = requestAnimationFrame(() => { fld.zraf = 0; redrawView("field"); });
  }

  // The control bar on top of the field view (source type, frequency, what is shown, slice, speaker directivity,
  // sweet spot, hybrid, zoom) and its handler.  Made once per view box; the handler changes the settings in fld (or
  // the setup's own: frequency, slice) and updates the view with the cheapest redraw that applies.
  function fieldControls(box, f, d) {
    const S = f.S, V = fld.view, place = () => box.ov.place();
    const ctl = document.createElement("div");
    ctl.className = "fieldctl";
    const opt = (list, cur) => list.map((n, k) => `<option value="${k}"${k === cur ? " selected" : ""}>${n}</option>`).join("");
    // range of the slice offset: the extent of the speakers (and ref) along the axis normal to the plane
    const nz = S.spk.map((q) => q.pos[d.n]).concat([S.ref[d.n]]);
    const pad = Math.max(0.5, 0.25 * (Math.max(...nz) - Math.min(...nz)));
    const offLabel = () => `${"xyz"[d.n]} = ${fx(f.slice.off, 2)} m`;
    fld.type = f.src.type; // the type is the selected source's
    ctl.innerHTML = `<b class="srcid" title="the controls below act on this source (click a source in the map to choose)">source ${f.sel}</b>` +
      `<select data-k="type" title="source type">${opt(["auto", "point", "focused", "plane"], fld.type)}</select>` +
      `<label title="source on / off (off = muted, its DSP stops in Pd)"><input data-k="on" type="checkbox"${f.src.on === 0 ? "" : " checked"}> on</label>` +
      `<input data-k="f" type="range" min="0" max="1000" title="frequency" value="${Math.round(1000 * Math.log(fld.f / 50) / Math.log(100))}">` +
      `<span class="fval">${Math.round(fld.f)} Hz</span>` +
      `<select data-k="mode" title="what is shown">${opt(["pressure", "level", "error", "aliasing"], fld.mode)}</select>` +
      `<label title="animate the pressure"><input data-k="anim" type="checkbox"${fld.anim ? " checked" : ""}> anim</label>` +
      `<select data-k="srcs" title="the field of the shown source, or of all sources that are on: incoherent = independent signals ` +
      `(the powers add; level, error), coherent = one signal (the pressures add, with interference)">` +
      `${opt(["selected", "all, incoherent", "all, coherent"], fld.srcs)}</select>` +
      `<span class="brk"></span>` +
      `<select data-k="plane" title="plane of the slice">${opt(WFSField.SLICES.map((q) => q.name), fld.plane)}</select>` +
      `<input data-k="off" type="range" min="${(Math.min(...nz) - pad).toFixed(2)}" max="${(Math.max(...nz) + pad).toFixed(2)}" step="0.01" ` +
      `title="position of the plane" value="${f.slice.off}"><span class="oval">${offLabel()}</span>` +
      `<select data-k="dir" title="radiation of the speakers (a viewer extra, not in tools/wfsmodel.py)">` +
      `${opt(["monopole", "piston", "cardioid"], fld.dir)}</select>` +
      `<input data-k="a" type="range" min="5" max="100" title="piston radius" value="${Math.round(fld.a * 1000)}">` +
      `<span class="aval">r ${Math.round(fld.a * 1000)} mm</span>` +
      `<span class="brk"></span>` +
      `<label title="sweet-spot selection: only the speakers whose ray passes the area (roadmap item 8)">` +
      `<input data-k="sweet" type="checkbox"${fld.sweet ? " checked" : ""}> sweet spot</label>` +
      `<input data-k="sr" type="range" min="5" max="300" title="sweet-spot radius" value="${Math.round(fld.sr * 100)}">` +
      `<span class="srval">r ${fx(fld.sr, 2)} m</span>` +
      `<input data-k="sm" type="range" min="0" max="100" title="taper margin outside the radius" value="${Math.round(fld.sm * 100)}">` +
      `<span class="smval">margin ${fx(fld.sm, 2)} m</span>` +
      `<span class="brk"></span>` +
      `<label title="hybrid: plain WFS below the crossover, above it only the speakers whose ray passes a small area (roadmap item 14)">` +
      `<input data-k="hy" type="checkbox"${fld.hy ? " checked" : ""}> hybrid</label>` +
      `<select data-k="hm" title="the high band: local WFS (the speakers whose ray passes a small area) or a VBAP pair in the source's direction">` +
      `${opt(["window", "VBAP"], fld.hm)}</select>` +
      `<input data-k="hf" type="range" min="0" max="1000" title="crossover frequency (default: the aliasing frequency c / 2dx)" ` +
      `value="${Math.round(1000 * Math.log(hybridFreq(f) / 200) / Math.log(50))}"><span class="hfval">≥ ${Math.round(hybridFreq(f))} Hz</span>` +
      `<input data-k="hr" type="range" min="5" max="300" title="radius of the high band's area" value="${Math.round(fld.hr * 100)}">` +
      `<span class="hrval">r ${fx(fld.hr, 2)} m</span>` +
      `<input data-k="zoom" type="range" min="-200" max="200" title="zoom (also: mouse wheel; double-click the label: 1×)" ` +
      `value="${Math.round(100 * Math.log2(fld.zoom))}"><span class="zval" title="double-click: 1×">zoom ${zoomLabel()}</span>`;
    box.appendChild(ctl);
    ctl.addEventListener("input", (e) => {
      const k = e.target.dataset.k;
      if (k === "f") { fld.f = f.freq = 50 * 100 ** (e.target.value / 1000); ctl.querySelector(".fval").textContent = `${Math.round(fld.f)} Hz`; }
      else if (k === "anim") fld.anim = e.target.checked;
      else if (k === "on") { setOn(f.sel, e.target.checked); return; }
      else if (k === "plane") { fld.plane = +e.target.value; render(); return; } // other axes: redraw the view
      else if (k === "off") { f.slice.off = +e.target.value; ctl.querySelector(".oval").textContent = offLabel(); }
      else if (k === "a") { fld.a = e.target.value / 1000; ctl.querySelector(".aval").textContent = `r ${e.target.value} mm`; }
      else if (k === "sweet") { fld.sweet = e.target.checked; place(); }
      else if (k === "sr") { fld.sr = e.target.value / 100; ctl.querySelector(".srval").textContent = `r ${fx(fld.sr, 2)} m`; place(); }
      else if (k === "zoom") { setZoom(2 ** (e.target.value / 100), ctl); return; }
      else if (k === "sm") { fld.sm = e.target.value / 100; ctl.querySelector(".smval").textContent = `margin ${fx(fld.sm, 2)} m`; place(); }
      else if (k === "hy") { fld.hy = e.target.checked; place(); }
      else if (k === "hf") { fld.hf = 200 * 50 ** (e.target.value / 1000); ctl.querySelector(".hfval").textContent = `≥ ${Math.round(fld.hf)} Hz`; }
      else if (k === "hm") { fld.hm = +e.target.value; place(); }
      else if (k === "hr") { fld.hr = e.target.value / 100; ctl.querySelector(".hrval").textContent = `r ${fx(fld.hr, 2)} m`; place(); }
      else { fld[k] = +e.target.value; if (k === "type") { f.src.type = fld.type; hooks.prop && hooks.prop(f, f.sel, "type", fld.type); place(); } }
      enable();
      fieldStart();
    });
    ctl.querySelector(".zval").addEventListener("dblclick", () => setZoom(1, ctl));
    box.addEventListener("wheel", (e) => { e.preventDefault(); setZoom(fld.zoom * Math.exp(-0.0015 * e.deltaY), ctl); }, { passive: false });
    const enable = () => {
      ctl.querySelector('[data-k="a"]').disabled = fld.dir !== WFSField.DIR_PISTON;
      ctl.querySelector('[data-k="sr"]').disabled = !fld.sweet;
      for (const q of ["sm"]) ctl.querySelector(`[data-k="${q}"]`).disabled = !(fld.sweet || fld.hy);
      for (const q of ["hf", "hm"]) ctl.querySelector(`[data-k="${q}"]`).disabled = !fld.hy;
      ctl.querySelector('[data-k="hr"]').disabled = !fld.hy || fld.hm === 1;
    };
    enable();
    V.info = document.createElement("div");
    V.info.className = "fieldinfo";
    box.appendChild(V.info);
    V.cb = document.createElement("div");
    V.cb.className = "cbar";
    box.appendChild(V.cb);
  }

  // dragging the source / the sweet spot, and the readout under the pointer: bound to each new svg
  function fieldPointer(box, svg, f, d, world, pick) {
    const V = fld.view, place = () => box.ov.place();
    let drag = false, grabbed = null; // grabbed: {ids, x0 (pointer), main, org: starting positions, hit}
    // the sweet spot (xy plane) is grabbed inside its circle (radius + margin; the hybrid's area, the same centre)
    let soff = [0, 0];
    const sweetHit = (x) => {
      if (fld.plane !== 0 || !f.sweet) return false;
      const r = Math.max(fld.sweet ? fld.sr : 0, fld.hy && fld.hm === 0 ? fld.hr : 0) + fld.sm;
      return (fld.sweet || fld.hy) && Math.hypot(x[0] - f.sweet[0], x[1] - f.sweet[1]) <= r;
    };
    // select a source: the field shows it, the type menu follows
    const choose = (i) => {
      f.sel = i; f.src = f.sources[i]; fld.type = f.src.type;
      const sid = box.querySelector(".srcid");
      if (sid) sid.textContent = `source ${i}`;
      const t = box.querySelector('[data-k="type"]');
      if (t) t.value = fld.type;
      const o = box.querySelector('[data-k="on"]');
      if (o) o.checked = f.src.on !== 0;
    };
    // a drag moves the picked sources (all selected ones if the pointer is on one of them; else the shown one,
    // to the pointer) or (sweet spot on, xy plane, grabbed inside its circle) the sweet-spot centre
    const dragTo = (x) => {
      if (!grabbed) { f.sweet = [x[0] + soff[0], x[1] + soff[1], f.sweet[2]]; place(); return; }
      const g = grabbed, o = g.org[g.main];
      const to = g.hit ? [o[d.u] + x[d.u] - g.x0[d.u], o[d.v] + x[d.v] - g.x0[d.v]] : [x[d.u], x[d.v]];
      const du = to[0] - o[d.u], dv = to[1] - o[d.v];
      g.ids.forEach((i) => { const q = f.sources[i].pos.slice(); q[d.u] = g.org[i][d.u] + du; q[d.v] = g.org[i][d.v] + dv; f.sources[i].pos = q; });
      hooks.pos && hooks.pos(f, g.ids);
      place();
    };
    svg.addEventListener("pointerdown", (e) => {
      const x = world(e);
      const hit = pick(e);
      if (hit < 0 && sweetHit(x)) {
        e.wfsHandled = true; drag = true; grabbed = null; soff = [f.sweet[0] - x[0], f.sweet[1] - x[1]];
        svg.setPointerCapture(e.pointerId); fieldUpdate(); return;
      }
      if (hit >= 0 && e.shiftKey) { e.wfsHandled = true; // shift-click: add to / remove from the selection (moved together)
        if (f.selset.has(hit)) f.selset.delete(hit); else { f.selset.add(f.selset.size ? hit : f.sel); f.selset.add(hit); }
        place();
        return;
      }
      if (hit < 0) return; // sources have to be grabbed directly (no jumping); the background pans
      e.wfsHandled = true;
      const main = hit;
      if (!f.selset.has(hit)) f.selset = new Set([hit]);
      const ids = f.selset.size > 1 && f.selset.has(main) ? [...f.selset] : [main];
      if (hit >= 0) choose(hit);
      grabbed = { ids, main, hit: hit >= 0, x0: x, org: {} };
      ids.forEach((i) => { grabbed.org[i] = f.sources[i].pos.slice(); });
      drag = true; svg.setPointerCapture(e.pointerId);
      hooks.grab && hooks.grab(f, ids);
      dragTo(x); fieldUpdate();
    });
    svg.addEventListener("pointermove", (e) => {
      const x = world(e);
      if (!drag) { // highlight what a click would grab: a source marker, or the sweet spot 
        const h = pick(e);
        const hs = h < 0 && sweetHit(x);
        if (h !== fld.hot || hs !== !!fld.hotSweet) { fld.hot = h; fld.hotSweet = hs; place(); }
        svg.style.cursor = h >= 0 || hs ? "grab" : "";
      }
      if (drag) { dragTo(x); fieldUpdateSoon(160); return; } // while dragging: marker at once, field ~6 times a second, no probe
      const q = fld.gl.probe(x);
      V.probe = q && `at ${"xyz"[d.u]} ${fx(x[d.u], 2)}, ${"xyz"[d.v]} ${fx(x[d.v], 2)}: ${q.level.toFixed(1)} dB, error ${q.error.toFixed(1)} dB` +
        (isFinite(q.fal) ? `, aliasing ${Math.round(q.fal)} Hz` : "");
      fieldUpdateSoon(60);
    });
    const end = () => {
      if (drag && grabbed && hooks.release) hooks.release(f, grabbed.ids);
      const was = drag;
      drag = false; grabbed = null;
      if (was) { clearTimeout(fuTimer); fuTimer = 0; fieldUpdate(); } // final state, drawn once
    };
    svg.addEventListener("dblclick", (e) => { // double-click on a source marker: on / off
      const i = pick(e);
      if (i >= 0) { e.wfsHandled = true; choose(i); setOn(i, f.sources[i].on === 0); }
    });
    svg.addEventListener("pointerup", end);
    svg.addEventListener("pointercancel", end);
    svg.addEventListener("pointerleave", () => { V.probe = null; if (fld.hot >= 0 || fld.hotSweet) { fld.hot = -1; fld.hotSweet = false; place(); } });
  }

  // ---------------------------------------------------------------- hover
  function setHover(i, e) {
    hover = i;
    document.querySelectorAll("circle.spk").forEach((c) => c.classList.toggle("hi", +c.dataset.i === i));
    const tip = $("tip");
    if (i < 0) { tip.hidden = true; return; }
    const f = files[cur], s = f.S.spk[i], a = f.spec.arrays[s.array];
    const dref = Math.hypot(...s.pos.map((v, k) => v - f.S.ref[k]));
    const rows = [
      ["array", `${s.array}: ${arrayName(a, s.array)}`],
      ["position", s.pos.map((v) => fx(v)).join(", ") + " m"],
      ["normal", s.normal.map((v) => fx(v)).join(", ")],
      ["spacing w", fx(s.weight, 4) + (f.S.dim ? " m²" : " m")],
      ["taper", fx(s.taper, 3)],
      ["gain", `${fx(s.gainDb, 1)} dB`],
      ["weight", `${fx(s.w, 4)} (sent to Pd)`],
      ["output", `channel ${s.channel}`],
      ["to ref", `${fx(dref)} m`],
    ];
    if (s.contour !== undefined) rows.splice(1, 0, ["contour", String(s.contour)]);
    if (s.sub) rows.splice(2, 5, ["role", `subwoofer, below ${f.S.xover} Hz (all sources, aligned at ref)`],
      ["share", `${fx(s.weight, 3)} of the level at ref`], ["gain", `${fx(s.gainDb, 1)} dB`],
      ["delay trim", `${fx(s.trim, 3)} ms`],
      ["directivity", s.dirA < 1 ? `${fx(s.dirA, 2)} + ${fx(1 - s.dirA, 2)} cos θ, ${fx(20 * Math.log10(s.dcomp), 1)} dB towards ref`
        : "omni"]);
    if (fld.view && f.src) {
      const [d, g] = WFSField.tap(WFSField.sourceParams(f.S, f.src), WFSField.speakers(f.S)[i]);
      rows.push(["source tap", g ? `${fx(d - f.S.d0, 3)} ms re d0, gain ${fx(g, 4)}` : "off"]);
    }
    tip.innerHTML = `<b>speaker ${i}</b><table>` + rows.map(([k, v]) => `<tr><td>${k}</td><td>${esc(v)}</td></tr>`).join("") + "</table>";
    tip.hidden = false;
    if (e) moveTip(e);
  }
  // The tooltip follows the pointer and stays inside the window.
  function moveTip(e) {
    const tip = $("tip");
    const x = e.clientX + 14, y = e.clientY + 14;
    tip.style.left = Math.min(x, innerWidth - tip.offsetWidth - 8) + "px";
    tip.style.top = Math.min(y, innerHeight - tip.offsetHeight - 8) + "px";
  }
  // Highlight the speakers of array k (hovering its row in the side panel); -1: none.
  function setHoverArray(k) {
    hoverArray = k;
    const f = files[cur];
    document.querySelectorAll("circle.spk").forEach((c) =>
      c.classList.toggle("dim", k >= 0 && f.S.spk[+c.dataset.i].array !== k));
  }

  // ---------------------------------------------------------------- side panel
  function arrayName(a, k) {
    const label = a.name || a.label;
    return label ? `${label} (${a.type || "points"})` : a.type || "points";
  }

  // The side panel: the setup's globals as a table, the comment, the arrays (hover a row to highlight it) and the
  // legend (a folded <details>); the legend depends on what the field view shows.
  function renderSide(f) {
    const side = $("side");
    if (!f || f.error) { side.innerHTML = '<p class="legend">no setup loaded</p>'; return; }
    const S = f.S, spec = f.spec;
    const g = [
      ["speakers", S.spk.length],
      ["dim", S.dim ? "3D" : "2.5D"],
      ["c", `${S.c} m/s`],
      ["ref", S.ref.map((v) => +v.toFixed(4)).join(", ")],
      ["latency d0", `${S.d0} ms`],
      ["rmin", `${S.rmin} m`],
      ["prefilter", `${["off", "2.5D", "3D"][S.pf[0]]}, ${S.pf[1]}–${S.pf[2]} Hz`],
      ...(S.xover ? [["subwoofers", `${S.spk.filter((s) => s.sub).length}, crossover ${S.xover} Hz (LR4)`]] : []),
      ["hysteresis", `${S.hyst} m`],
      ["focus softness", S.fsoft],
      ["hull planes", S.planes.length],
      ["contours", S.contours.length],
      ["median spacing", `${fx(S.spacing, 4)} m`],
      ["max delay", `${S.maxdelay} ms`],
    ];
    let h = `<h3>${esc(S.name)}</h3>`;
    if (spec.comment) h += `<p>${esc(spec.comment)}</p>`;
    h += "<table>" + g.map(([k, v]) => `<tr><td>${k}</td><td>${esc(v)}</td></tr>`).join("") + "</table>";
    h += "<h3>arrays</h3><table>";
    spec.arrays.forEach((a, k) => {
      const sp = S.spk.filter((s) => s.array === k);
      const ch = sp.map((s) => s.channel);
      const chs = ch.length ? `ch ${Math.min(...ch)}–${Math.max(...ch)}` : "";
      h += `<tr class="arr" data-k="${k}"><td><span class="sw" style="background:${COLORS[k % COLORS.length]}"></span>${k}</td>` +
        `<td>${esc(arrayName(a, k))}${a.role === "sub" ? " — subwoofers" : ""}: ${sp.length} spk, ${chs}${a.gain ? `, ${a.gain} dB` : ""}</td></tr>`;
    });
    h += "</table>";
    // the legend in short sections (one paragraph each, a bold lead word), so it reads more easily
    const sec = (head, text) => `<p class="legend"><b>${head}</b> ${text}</p>`;
    h += `<details id="legend"${ui.legend ? " open" : ""}><summary><h3>legend</h3></summary>` +
      sec("speakers:", "circle size = spacing weight, fill = taper (faint = tapered), colour = array, red = normal.") +
      sec("geometry:", "+ = reference point, shaded area = listening area (hull) at the height of ref, " +
        "dashed = hull lines (2.5D).") +
      sec("hover:", "a speaker for details, an array row to highlight it.") +
      sec("views:", "\"sound field\" shows the simulated field (with the speakers); off: the map (top view, " +
        "and front, side and 3D views for setups with height).");
    if ($("field").checked)
      h += sec("sound field:", "monochromatic field of one source, synthesised by monopoles with the driving " +
        "functions of tools/wfsmodel.py (port: wfsfield.js), in a plane (xy, xz, yz) at an adjustable position, " +
        "by default through ref.") +
        sec("directivity:", "the speakers radiate as ideal monopoles like in the model; \"piston\" and " +
        "\"cardioid\" add a directivity around each speaker's normal (a viewer extra: piston of the given radius " +
        "in a baffle, which narrows with frequency, or a frequency-independent cardioid).") +
        sec("colour bar:", "bottom right of the field view: the scale of what the colours mean, with its unit - pressure in " +
        "multiples of the RMS (linear, red / blue), level in dB re the RMS, error in dB re the fitted wanted field, " +
        "aliasing in Hz (log scale).") +
        sec("normalised:", "to an RMS of 1 over the listening area (inside the hull, at the height of ref), " +
        "so moving the source does not change the overall level of the picture.") +
        sec("pressure:", "real part, ±1.5 × that RMS (red/blue).") +
        sec("level:", "dB re that RMS (−30…+10).") +
        sec("error:", "dB of the difference to the wanted field, scaled to fit the synthesised field best " +
        "over the listening area (least squares; −40…0; focused sources: wanted only beyond the focus).") +
        sec("aliasing:", "the spatial aliasing frequency of the ray model in tools/wfsmodel.py (2.5D, " +
        "horizontal; Winter et al., DAGA 2018 / TASLP 2019): per point the lowest frequency at which an active " +
        "speaker contributes an aliased wave front there, 100 Hz…20 kHz. White line = the chosen frequency; " +
        "the hatched side (towards the array) is aliased at that frequency.") +
        sec("sweet spot:", "speaker selection for a restricted area (roadmap item 8): only the speakers whose " +
        "ray (the virtual wave's direction at the speaker) passes within the radius stay, with a cosine taper " +
        "over the margin (dashed circle); speakers within the radius of the source stay as well, so a source " +
        "at or inside the array keeps playing. It acts on every mode, so the error view shows what the selection " +
        "costs outside the area and at low frequencies.") +
        (S.xover ? sec("subwoofers:", `large rings. Every sub plays every source below the crossover (${S.xover} Hz, ` +
          "Linkwitz-Riley 4th order), delayed so that it reaches ref with the wave front and with the virtual " +
          "source's level there (tools/wfsmodel.py, sub_tap); the array gets the prefilter and the high pass. " +
          "Directional subs (red line = where they face) radiate with their pattern a + (1 − a) cos θ, compensated " +
          "towards ref. " + (S.subpan ? `Weighted towards the source's direction (pan ${S.subpan}). ` : "") +
          "Below about 150 Hz the field shows how the two bands add up away from ref.")
          : sec("prefilter:", "left out (the same factor everywhere).")) +
        sec("selection:", "in the sound-field view only the speakers that play for this source are filled " +
        "(faint outline: gain 0, i.e. outside WFS's secondary-source selection or outside the sweet spot); " +
        "in the sweet spot's taper the fill shows the window.") +
        sec("hybrid:", "local WFS in the high band (tools/wfsmodel.py, Hybrid): below the crossover (default: the " +
        "aliasing frequency c / 2dx) every speaker plays as usual, above it only the speakers whose ray passes a " +
        "small area (orange circle: radius, dashed: margin), around the sweet spot's centre. LP + HP of a " +
        "Linkwitz-Riley crossover add up to an allpass, so there is no notch at the crossover; the low band keeps the " +
        "full array's accuracy, the high band the higher aliasing frequency of the few selected speakers (at the " +
        "chosen frequency the speaker marks show the band that counts there). Mode \"window\": it brings most " +
        "between the crossover and about 6 kHz; above that even a few speakers interfere. Mode \"VBAP\": two speakers " +
        "- the pair that brackets the source's direction seen from ref - play the high band with panning gains but " +
        "with their WFS delays; the lowest coloration above the crossover, exact for a listener at ref (the aliasing map " +
        "keeps the sweet spot's selection then). 2.5D only; 3D setups use the window.");
    h += "</details>";
    h += `<p class="legend">file: ${esc(f.name)}</p>`;
    side.innerHTML = h;
    $("legend").addEventListener("toggle", (e) => { ui.legend = e.target.open; saveUi(); });
    side.querySelectorAll(".arr").forEach((r) => {
      r.addEventListener("mouseenter", () => setHoverArray(+r.dataset.k));
      r.addEventListener("mouseleave", () => setHoverArray(-1));
    });
  }

  // ---------------------------------------------------------------- wiring
  const tpl = document.createElement("template");
  tpl.id = "empty-tpl";
  tpl.innerHTML = $("empty").innerHTML;
  document.body.appendChild(tpl);

  $("file").addEventListener("change", (e) => { loadFiles(e.target.files); e.target.value = ""; });
  ["labels", "hull", "field"].forEach((id) => $(id).addEventListener("change", render));
  // the side panel (setup info and legend): hidden gives the views the whole width
  $("info").checked = ui.side;
  $("side").hidden = !ui.side;
  $("info").addEventListener("change", (e) => { ui.side = e.target.checked; $("side").hidden = !ui.side; saveUi(); render(); });
  let dragDepth = 0;
  addEventListener("dragenter", (e) => { e.preventDefault(); dragDepth++; $("drop").hidden = false; });
  addEventListener("dragleave", () => { if (--dragDepth <= 0) { dragDepth = 0; $("drop").hidden = true; } });
  addEventListener("dragover", (e) => e.preventDefault());
  addEventListener("drop", (e) => {
    e.preventDefault(); dragDepth = 0; $("drop").hidden = true;
    loadFiles([...e.dataTransfer.files].filter((f) => /\.json$/i.test(f.name) || f.type === "application/json"));
  });
  let rt;
  addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(render, 100); });
  render();

  // for link.js (the connection to a Pd patch): the shown setup, a redraw of the sources and the field after they
  // changed (coalesced to one per frame), and hooks the field view calls when the user moves or changes a source
  const hooks = {};
  let rr = 0;
  // A source of setup f moved or changed behind the view's back (a Pd patch): redraw the markers and the field, at
  // most once per frame.  Does nothing when f is not the shown setup or the field view is not shown.
  // switch a source on or off (checkbox, double-click on the marker); goes to Pd through the prop hook
  function setOn(i, on) {
    const V = fld.view, f = V && V.f, q = f && f.sources[i];
    if (!q) return;
    q.on = on ? 1 : 0;
    hooks.prop && hooks.prop(f, i, "on", q.on);
    refreshSources(f);
  }

  function refreshSources(f) {
    if (rr) return;
    rr = requestAnimationFrame(() => {
      rr = 0;
      const V = fld.view;
      if (V && V.f === f && V.box.isConnected && V.box.ov) {
        if (!f.sources[f.sel]) f.sel = f.sources.findIndex(Boolean);
        f.src = f.sources[f.sel];
        if (!f.src) return;
        const sid = V.box.querySelector(".srcid");
        if (sid) sid.textContent = `source ${f.sel}`;
        const t = V.box.querySelector('[data-k="type"]'); // the type menu shows the selected source's type
        if (t && fld.type !== f.src.type) { fld.type = f.src.type; t.value = fld.type; }
        const o = V.box.querySelector('[data-k="on"]'); // the on box too
        if (o) o.checked = f.src.on !== 0;
        V.box.ov.place(); fieldUpdate();
      }
    });
  }

  window.WFSViewer = { load, current: () => files[cur], refresh: refreshSources, render, hooks };
})();
