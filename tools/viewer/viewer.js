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
  let orbit = { az: -30, el: 35 };
  // layout: share of the left column of the views (dragged with the splitter), legend open or folded, side
  // panel (info and legend) shown;
  // kept in localStorage, so they survive a reload
  const ui = Object.assign({ lw: 0.5, legend: true, side: true }, JSON.parse(localStorage.getItem("wfsviewer.ui") || "{}"));
  // (writes the layout settings)
  const saveUi = () => localStorage.setItem("wfsviewer.ui", JSON.stringify(ui));
  // sound field: shared settings, and one canvas + WebGL renderer reused across renders
  const fld = { type: WFSField.TYPE_AUTO, f: 500, mode: 0, anim: false, plane: 0, dir: WFSField.DIR_CARDIOID, a: 0.03, srcs: 0, canvas: null, gl: null, err: null, view: null,
    // sweet-spot selection (roadmap item 8, tools/wfsmodel.py sweet_window): on/off, radius and taper margin [m],
    // what a drag in the field view moves (0 source, 1 sweet-spot centre); the centre is kept per setup (f.sweet)
    sweet: false, sr: 0.5, sm: 0.3, drag: 0,
    // hybrid (roadmap item 14, wfsmodel.Hybrid): local WFS in the high band: on/off, crossover [Hz] (0: the aliasing
    // frequency of the setup, the prefilter's upper corner) and the high band's radius [m]; the centre and the margin
    // are the sweet spot's
    hy: false, hf: 0, hr: 0.25, hm: 0, // hm: the high band's mode, 0 window (local WFS), 1 VBAP pair
    // zoom of the field view around the middle of the setup (1 = the array with a quarter of its size around it)
    zoom: 1, pan: [0, 0] };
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
        hooks.setup && hooks.setup(spec, f.name);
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
  // The one view: the setup in 3D (orbit camera) with the sound field drawn on the floor plane (the "sound field"
  // box of the header switches the field rendering off: speakers, sources and hull remain).
  function viewDefs(S) {
    return [{ id: "field", title: "drag the background to rotate (shift: pan), wheel to zoom, double-click: floor plan; drag a source on the floor plane",
      field: true, orbit: true, map: orbitMap }];
  }
  // The camera's projection (orthographic): rotate by the azimuth around z, then tilt by the elevation.  Returns [u, v, depth]:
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
    // no text selection in the view (WebKit selects SVG labels in spite of user-select: none)
    if (!views.dataset.nosel) {
      views.dataset.nosel = "1";
      views.addEventListener("selectstart", (e) => { if (!(e.target.closest ? e.target : e.target.parentElement).closest("input")) e.preventDefault(); });
      views.addEventListener("mousedown", (e) => {
        if (e.target.closest("input, select")) return;
        getSelection().removeAllRanges();
        if (e.target.closest("svg, canvas")) e.preventDefault(); // the default action of the mouse down starts a selection (Firefox)
      });
      views.addEventListener("dblclick", () => getSelection().removeAllRanges());
    }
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
    views.className = "single";
    // create all boxes first, so that they have their final size when drawn
    const boxes = defs.map((v) => {
      const box = document.createElement("div");
      box.className = "view orbit field";
      box.dataset.id = v.id;
      const h = document.createElement("h2");
      h.textContent = "?"; // the help is a flyover
      h.title = v.title;
      box.appendChild(h);
      views.appendChild(box);
      return box;
    });
    defs.forEach((v, k) => { drawView(boxes[k], v, f); boxes[k].appendChild(boxes[k].querySelector("h2")); });
  }

  // Draw the view (see viewDefs) of setup f into its box.  Steps: scale to the box (a sphere around the speakers, ref
  // and sources, so rotating does not rescale; zoom and pan), the floor (grid and the area the field is drawn on), the
  // hull, the reference point, the speakers (with normals, labels and the hover), then the field canvas, the
  // sources and the controls.
  function drawView(box, v, f) {
    const S = f.S;
    const W = box.clientWidth, H = box.clientHeight;
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}` }, box);
    box.insertBefore(svg, box.firstChild); // under the controls and the readout, which a redraw keeps
    ensureSources(f);
    const pts = S.spk.map((s) => s.pos).concat([S.ref], f.sources.filter(Boolean).map((q) => q.pos));
    const c = [0, 1, 2].map((k) => 0.5 * (Math.min(...pts.map((p) => p[k])) + Math.max(...pts.map((p) => p[k]))));
    const r = Math.max(...pts.map((p) => Math.hypot(p[0] - c[0], p[1] - c[1], p[2] - c[2]))) || 1;
    const m0 = orbitMap(c);
    const pad = 36, sc = Math.min((W - 2 * pad) / Math.max(2 * r, 0.5), (H - 2 * pad - 14) / Math.max(2 * r, 0.5)) * fld.zoom;
    const cu = m0[0] - fld.pan[0], cv = m0[1] - fld.pan[1]; // pan: the content follows the pointer
    // the floor patch the field is drawn on: the extent of the speakers and sources, plus a quarter around it
    const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
    const ext = 0.25 * Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys), 1);
    const floor = [Math.min(...xs) - ext, Math.max(...xs) + ext, Math.min(...ys) - ext, Math.max(...ys) + ext];
    const z0 = S.ref[2]; // the field lies on the floor plane at the height of ref
    box._m = { W, H, sc, cu, cv, floor };
    // view coordinates (u right, v up, in metres) -> pixels, and a 3D point -> [x, y, depth] in pixels
    const X = (u) => W / 2 + (u - cu) * sc, Y = (vv) => H / 2 + 7 - (vv - cv) * sc;
    const P = (p) => { const m = orbitMap(p); return [X(m[0]), Y(m[1]), m[2]]; };
    fieldCanvas(box, svg, f, box._m);

    // the floor: a grid at the height of the field plane (step so that the lines are at least ~40 px apart), the axes
    const ga = el("g", {}, svg);
    const step = [0.1, 0.25, 0.5, 1, 2, 5, 10, 20, 50].find((s) => s * sc >= 40) || 100;
    const line = (a, b, cls, parent) => {
      const p = P(a), q = P(b);
      return el("line", { x1: p[0], y1: p[1], x2: q[0], y2: q[1], class: cls }, parent);
    };
    for (let g = Math.ceil(floor[0] / step) * step; g <= floor[1]; g += step) {
      line([g, floor[2], z0], [g, floor[3], z0], Math.abs(g) < 1e-9 ? "axisl" : "grid", ga);
      const q = P([g, floor[2], z0]);
      txt(`${+g.toFixed(2)}`, q[0] + 2, q[1] + 12, "axis", ga);
    }
    for (let g = Math.ceil(floor[2] / step) * step; g <= floor[3]; g += step) {
      line([floor[0], g, z0], [floor[1], g, z0], Math.abs(g) < 1e-9 ? "axisl" : "grid", ga);
      const q = P([floor[0], g, z0]);
      txt(`${+g.toFixed(2)}`, q[0] - 4, q[1] + 4, "axis", ga, "end");
    }
    const o = P([0, 0, 0]);
    [["x", [1, 0, 0]], ["y", [0, 1, 0]], ["z", [0, 0, 1]]].forEach(([n, a]) => {
      const q = P(a);
      el("line", { x1: o[0], y1: o[1], x2: q[0], y2: q[1], class: "axisl" }, ga);
      txt(n, q[0] + 3, q[1] - 3, "axis", ga);
    });
    const poly3 = (list, cls, parent) => el("path", { d: "M" + list.map((p) => P(p).slice(0, 2).map((t) => t.toFixed(1)).join(",")).join("L") + "Z", class: cls }, parent);
    poly3([[floor[0], floor[2], z0], [floor[1], floor[2], z0], [floor[1], floor[3], z0], [floor[0], floor[3], z0]], "grid floor", ga).setAttribute("fill", "none");

    // hull: listening area in the plane z = ref z and the hull lines (2.5D)
    if ($("hull").checked) {
      const zr = S.ref[2];
      const hp = S.planes.filter(([n]) => Math.hypot(n[0], n[1]) > 1e-6).map(([n, d]) => [[n[0], n[1]], d - n[2] * zr]);
      const poly = halfPlanePolygon(hp, 1e3);
      if (poly.length > 2 && Math.max(...poly.map((p) => Math.abs(p[0]) + Math.abs(p[1]))) < 999)
        poly3(poly.map((p) => [p[0], p[1], zr]), "area", ga).setAttribute("fill", fld.on ? "none" : "");
      if (S.dim === 0)
        for (const [n, d] of S.planes) {
          const t = [-n[1], n[0]], px = n[0] * d, py = n[1] * d, L = 50;
          line([px - t[0] * L, py - t[1] * L, zr], [px + t[0] * L, py + t[1] * L, zr], "hull", ga);
        }
    }

    // reference point
    const rp = P(S.ref);
    el("path", { d: `M${rp[0] - 6},${rp[1]}h12M${rp[0]},${rp[1] - 6}v12`, class: "ref" }, svg);

    // speakers (far ones first)
    const wmax = Math.max(...S.spk.filter((s) => !s.sub).map((s) => s.weight), 1e-9);
    const rmax = Math.max(3, Math.min(7, 0.6 * S.spacing * sc)); // circles of dense arrays stay apart
    const proj = S.spk.map((s) => P(s.pos));
    const order = S.spk.map((s, i) => i).sort((a, b) => proj[a][2] - proj[b][2]);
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
      const cc = el("circle", {
        cx: x.toFixed(1), cy: y.toFixed(1), r: (s.sub ? rmax + 4 : 1.5 + (rmax - 1.5) * s.weight / wmax).toFixed(1),
        fill: col, "fill-opacity": (s.sub ? 0.35 : 0.1 + 0.9 * s.taper).toFixed(2), stroke: col,
        class: "spk" + (s.sub ? " sub" : "") + (i === hover ? " hi" : hoverArray >= 0 && s.array !== hoverArray ? " dim" : ""),
        "data-i": i,
      }, gs);
      cc.addEventListener("mouseenter", (e) => setHover(i, e));
      cc.addEventListener("mousemove", moveTip);
      cc.addEventListener("mouseleave", () => setHover(-1));
      if (showLabels && (i % lstep === 0 || i === hover)) txt(`${s.channel}`, x + 5, y - 5, "", gs); // the output channel as the setup gives it
    }

    fieldOverlay(box, svg, f, P);
    cameraControls(box);
  }

  // The sources of a setup by number (a live link fills them, see link.js); at least one, the shown one is f.src.
  function ensureSources(f) {
    if (!f.sources) f.sources = [];
    if (!f.sources.some(Boolean)) f.sources[0] = defaultSource(f.S);
    if (!f.sources[f.sel]) f.sel = f.sources.findIndex(Boolean);
    f.src = f.sources[f.sel];
    if (!f.selset) f.selset = new Set();
    if (!f.slice) f.slice = { plane: 0, off: f.S.ref[2] };
  }

  // The 3D point under pixel (px, py) of the box on the horizontal plane at height z (inverse of orbitMap).
  function unproject(box, px, py, z) {
    const m = box._m, a = (orbit.az * Math.PI) / 180, e = (orbit.el * Math.PI) / 180;
    const u = m.cu + (px - m.W / 2) / m.sc, v = m.cv + (m.H / 2 + 7 - py) / m.sc;
    const yp = (v - z * Math.cos(e)) / Math.sin(e);
    return [u * Math.cos(a) - yp * Math.sin(a), u * Math.sin(a) + yp * Math.cos(a), z];
  }

  // The standard view is the floor plan (seen from above, x to the right, y up); "3d" is the oblique view. No pan, zoom 1.
  function resetView(box, view) {
    orbit = view === "3d" ? { az: -30, el: 35 } : { az: 0, el: 90 };
    fld.pan = [0, 0];
    setZoom(1, box.querySelector(".fieldctl"));
  }

  // Rotate (drag the background), pan (shift-drag, or the right / middle button), reset (double-click the background);
  // the wheel zoom is the field controls'.  The handlers sit on the box, which a redraw keeps (with the pointer capture).
  function cameraControls(box) {
    if (box.dataset.cam) return;
    box.dataset.cam = "1";
    let drag = null, raf = 0;
    const redraw = () => { if (!raf) raf = requestAnimationFrame(() => { raf = 0; redrawView("field"); }); };
    box.addEventListener("contextmenu", (e) => e.preventDefault());
    box.addEventListener("pointerdown", (e) => {
      if (e.wfsHandled || !e.target.closest("svg") || !box._m) return;
      drag = { x: e.clientX, y: e.clientY, az: orbit.az, el: orbit.el, pan: fld.pan.slice(), move: e.shiftKey || e.button !== 0 };
      box.setPointerCapture(e.pointerId);
      e.preventDefault();
    });
    box.addEventListener("pointermove", (e) => {
      if (!drag) return;
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      if (drag.move) fld.pan = [drag.pan[0] + dx / box._m.sc, drag.pan[1] - dy / box._m.sc];
      else { orbit.az = drag.az - dx * 0.5; orbit.el = Math.max(8, Math.min(90, drag.el + dy * 0.5)); }
      redraw();
    });
    const end = () => { drag = null; };
    box.addEventListener("pointerup", end);
    box.addEventListener("pointercancel", end);
    box.addEventListener("dblclick", (e) => { if (e.target.closest("svg") && !e.wfsHandled) resetView(box); });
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

  // the canvas behind the svg of the view (only when the field is shown), sized to the box; m: mapping of drawView
  function fieldCanvas(box, svg, f, m) {
    if (f.freq === undefined) // first view of a setup: start below the aliasing frequency
      f.freq = Math.max(50, Math.min(1000, Math.round(0.6 * f.S.c / (2 * f.S.spacing) / 10) * 10));
    fld.f = f.freq;
    if (!fld.canvas && !fld.err) {
      fld.canvas = document.createElement("canvas");
      try { fld.gl = WFSField.Renderer(fld.canvas); } catch (e) { fld.err = String(e.message || e); }
    }
    fld.view = { box, svg, f, m };
    fld.on = $("field").checked && !fld.err; // the field rendering (the checkbox of the header) and WebGL2
    if (!fld.on) return;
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
    if (!V || !V.box.isConnected) return;
    colorbar(V);
    const { f, m } = V, S = f.S;
    // the rectangle of the box in the camera's (u, v) plane (inverse of X/Y in drawView)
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
    if (fld.on) {
      fld.canvas.style.visibility = silent ? "hidden" : "";
      fld.gl.set({ S, params, f: fld.f, rect, slice: WFSField.slice(0, S.ref[2]), dir: { mode: fld.dir, a: fld.a },
        cam: { az: orbit.az, el: orbit.el, floor: m.floor }, mode: fld.mode, mid: cssColor("--bg"), ss, hy, srcs, sum: incoherent ? 1 : 0 });
      fld.gl.draw(fld.phase || 0);
    }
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
    V.info.textContent = `${several}source ${f.src.pos.map((v) => fx(v, 2)).join(", ")} m: ${sig} · ${al}` + (V.probe ? " · " + V.probe : "") + (fld.err ? " · no sound field: " + fld.err : "") + (silent && fld.on ? " · no field: the source is off" : "");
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
    if (!fld.view || !fld.view.box.isConnected || !fld.on || !fld.anim || fld.mode !== 0) return;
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

  // source marker, controls, readout and dragging of the view.  P: 3D point -> [x, y, depth] in pixels (drawView).
  function fieldOverlay(box, svg, f, P) {
    const V = fld.view, m = V.m, S = f.S;
    // the 3D point under the pointer on the horizontal plane at height z (the floor of the field, or a source's height)
    const world = (e, z) => {
      const r = svg.getBoundingClientRect();
      return unproject(box, e.clientX - r.left, e.clientY - r.top, z === undefined ? S.ref[2] : z);
    };
    if (!f.sweet) f.sweet = S.ref.slice(); // the sweet spot starts at ref
    const mk = el("g", {}, svg);
    // a horizontal circle (radius r [m] around c) as a closed path: an ellipse in the projection
    const disc = (c, r, cls) => {
      const pts = Array.from({ length: 72 }, (_, k) => P([c[0] + r * Math.cos(k * Math.PI / 36), c[1] + r * Math.sin(k * Math.PI / 36), c[2]]));
      return el("path", { d: "M" + pts.map((q) => `${q[0].toFixed(1)},${q[1].toFixed(1)}`).join("L") + "Z", class: cls }, mk);
    };
    const place = () => {
      mk.textContent = "";
      // the sweet spot: radius (solid) and radius + margin (dashed, where the taper ends)
      if (fld.sweet) {
        const hot = fld.hotSweet ? " hot" : "";
        disc(f.sweet, fld.sr, "sweet" + hot);
        disc(f.sweet, fld.sr + fld.sm, "sweet margin" + hot);
      }
      // the hybrid's high-band area, the same centre
      if (fld.hy && fld.hm === 0) { disc(f.sweet, fld.hr, "sweet hf"); disc(f.sweet, fld.hr + fld.sm, "sweet hf margin"); }
      // the sources: the one the field shows is filled, selected ones have a ring; numbers when there are several;
      // a source above or below the floor has a stem down to it
      const rp = P(S.ref), several = f.sources.filter(Boolean).length > 1;
      f.sources.forEach((q, i) => {
        if (!q) return;
        const [x, y] = P(q.pos);
        if (Math.abs(q.pos[2] - S.ref[2]) > 1e-3) {
          const g = P([q.pos[0], q.pos[1], S.ref[2]]);
          el("path", { d: `M${g[0]},${g[1]}L${x},${y}`, class: "srcdir" }, mk);
        }
        if (q.type === WFSField.TYPE_PLANE) { // direction of travel: towards ref
          const dx = rp[0] - x, dy = rp[1] - y, l = Math.hypot(dx, dy) || 1;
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
        const [sx, sy] = P(q.pos), dd = (sx - px) ** 2 + (sy - py) ** 2;
        if (dd < bd) { bd = dd; best = i; }
      });
      return best;
    };
    place();
    // the controls and the readout are made once per view box; a redraw of the view alone (camera, zoom) keeps them,
    // so a slider being dragged stays alive.  Their handlers reach the current drawing through box.ov.
    box.ov = { place };
    if (box.querySelector(".fieldctl")) {
      V.info = box.querySelector(".fieldinfo");
      V.cb = box.querySelector(".cbar"); // (the bar is redrawn by fieldUpdate)
    } else fieldControls(box, f);
    box.querySelector(".cbar").style.display = fld.on ? "" : "none";
    fieldPointer(box, svg, f, world, pick);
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
  function fieldControls(box, f) {
    const S = f.S, V = fld.view, place = () => box.ov.place();
    const ctl = document.createElement("div");
    ctl.className = "fieldctl";
    const opt = (list, cur) => list.map((n, k) => `<option value="${k}"${k === cur ? " selected" : ""}>${n}</option>`).join("");
    fld.type = f.src.type; // the type is the selected source's
    // the bar holds what is used all the time; the rest is in menus (<details>) that open below it
    const menu = (name, tip, body) => `<details class="menu" title="${tip}"><summary>${name}</summary><div class="pop">${body}</div></details>`;
    ctl.innerHTML = `<b class="srcid" title="the controls act on this source (click a source in the view to choose)">source ${f.sel}</b>` +
      `<label title="source on / off (off = muted, its DSP stops in Pd)"><input data-k="on" type="checkbox"${f.src.on === 0 ? "" : " checked"}> on</label>` +
      `<input data-k="f" type="range" min="0" max="1000" title="frequency" value="${Math.round(1000 * Math.log(fld.f / 50) / Math.log(100))}">` +
      `<span class="fval">${Math.round(fld.f)} Hz</span>` +
      `<select data-k="mode" title="what is shown">${opt(["pressure", "level", "error", "aliasing"], fld.mode)}</select>` +
      `<label title="animate the pressure"><input data-k="anim" type="checkbox"${fld.anim ? " checked" : ""}> anim</label>` +
      menu("source ▾", "type, height and which sources sound",
        `<div class="row">type <select data-k="type" title="source type">${opt(["auto", "point", "focused", "plane"], fld.type)}</select></div>` +
        `<div class="row">z <input data-k="sz" type="number" step="0.1" value="${fx(f.src.pos[2], 2)}" style="width:4.5em" title="height of the shown source [m] (the field lies on the floor plane at the height of ref)"> m</div>` +
        `<div class="row">field of <select data-k="srcs" title="the field of the shown source, or of all sources that are on: incoherent = independent signals ` +
        `(the powers add; level, error), coherent = one signal (the pressures add, with interference)">${opt(["selected", "all, incoherent", "all, coherent"], fld.srcs)}</select></div>`) +
      menu("speakers ▾", "radiation of the speakers (a viewer extra, not in tools/wfsmodel.py)",
        `<div class="row"><select data-k="dir">${opt(["monopole", "piston", "cardioid"], fld.dir)}</select></div>` +
        `<div class="row"><input data-k="a" type="range" min="5" max="100" title="piston radius" value="${Math.round(fld.a * 1000)}"><span class="aval">r ${Math.round(fld.a * 1000)} mm</span></div>`) +
      menu("sweet spot ▾", "sweet-spot selection: only the speakers whose ray passes the area (roadmap item 8)",
        `<div class="row"><label><input data-k="sweet" type="checkbox"${fld.sweet ? " checked" : ""}> sweet spot</label></div>` +
        `<div class="row"><input data-k="sr" type="range" min="5" max="300" title="sweet-spot radius" value="${Math.round(fld.sr * 100)}"><span class="srval">r ${fx(fld.sr, 2)} m</span></div>` +
        `<div class="row"><input data-k="sm" type="range" min="0" max="100" title="taper margin outside the radius" value="${Math.round(fld.sm * 100)}"><span class="smval">margin ${fx(fld.sm, 2)} m</span></div>`) +
      menu("hybrid ▾", "hybrid: plain WFS below the crossover, above it only the speakers whose ray passes a small area (roadmap item 14)",
        `<div class="row"><label><input data-k="hy" type="checkbox"${fld.hy ? " checked" : ""}> hybrid</label> ` +
        `<select data-k="hm" title="the high band: local WFS (the speakers whose ray passes a small area) or a VBAP pair in the source's direction">${opt(["window", "VBAP"], fld.hm)}</select></div>` +
        `<div class="row"><input data-k="hf" type="range" min="0" max="1000" title="crossover frequency (default: the aliasing frequency c / 2dx)" ` +
        `value="${Math.round(1000 * Math.log(hybridFreq(f) / 200) / Math.log(50))}"><span class="hfval">≥ ${Math.round(hybridFreq(f))} Hz</span></div>` +
        `<div class="row"><input data-k="hr" type="range" min="5" max="300" title="radius of the high band's area" value="${Math.round(fld.hr * 100)}"><span class="hrval">r ${fx(fld.hr, 2)} m</span></div>`) +
      menu("view ▾", "zoom (also: mouse wheel)",
        `<div class="row"><input data-k="zoom" type="range" min="-200" max="200" title="zoom (also: mouse wheel; double-click the label: 1×)" ` +
        `value="${Math.round(100 * Math.log2(fld.zoom))}"><span class="zval" title="double-click: 1×">zoom ${zoomLabel()}</span></div>` +
        `<div class="row"><button data-k="reset" type="button" title="floor plan: seen from above, no pan, zoom 1 (also: double-click the background)">reset (plan)</button> ` +
          `<button data-k="oblique" type="button" title="oblique 3D view, no pan, zoom 1">3D</button></div>`);
    box.appendChild(ctl);
    ctl.addEventListener("input", (e) => {
      const k = e.target.dataset.k;
      if (k === "f") { fld.f = f.freq = 50 * 100 ** (e.target.value / 1000); ctl.querySelector(".fval").textContent = `${Math.round(fld.f)} Hz`; }
      else if (k === "anim") fld.anim = e.target.checked;
      else if (k === "on") { setOn(f.sel, e.target.checked); return; }
      else if (k === "sz") {
        const z = parseFloat(e.target.value);
        if (!isFinite(z)) return;
        const q = f.src.pos.slice(); q[2] = z; f.src.pos = q;
        hooks.grab && hooks.grab(f, [f.sel]); hooks.pos && hooks.pos(f, [f.sel]); hooks.release && hooks.release(f, [f.sel]);
        place(); redrawView("field"); return;
      }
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
    ctl.querySelector('[data-k="reset"]').addEventListener("click", () => resetView(box));
    ctl.querySelector('[data-k="oblique"]').addEventListener("click", () => resetView(box, "3d"));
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
  function fieldPointer(box, svg, f, world, pick) {
    const V = fld.view, place = () => box.ov.place();
    let drag = false, grabbed = null; // grabbed: {ids, x0 (pointer), main, org: starting positions, hit}
    // the sweet spot is grabbed inside its circle (radius + margin; the hybrid's area, the same centre)
    let soff = [0, 0];
    const sweetHit = (x) => {
      if (!f.sweet) return false;
      const r = Math.max(fld.sweet ? fld.sr : 0, fld.hy && fld.hm === 0 ? fld.hr : 0) + fld.sm;
      return (fld.sweet || fld.hy) && Math.hypot(x[0] - f.sweet[0], x[1] - f.sweet[1]) <= r;
    };
    // select a source: the field shows it, the type menu follows
    const choose = (i) => {
      f.sel = i; f.src = f.sources[i]; fld.type = f.src.type;
      const zi = box.querySelector('[data-k="sz"]');
      if (zi) zi.value = fx(f.src.pos[2], 2);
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
      const du = x[0] - g.x0[0], dv = x[1] - g.x0[1];
      g.ids.forEach((i) => { const q = f.sources[i].pos.slice(); q[0] = g.org[i][0] + du; q[1] = g.org[i][1] + dv; f.sources[i].pos = q; });
      hooks.pos && hooks.pos(f, g.ids);
      place();
    };
    svg.addEventListener("pointerdown", (e) => {
      if (e.button !== 0 || e.shiftKey && pick(e) < 0) return; // the other buttons and shift-drag on the background: the camera
      const hit = pick(e);
      const x = world(e, hit >= 0 ? f.sources[hit].pos[2] : f.sweet[2]); // on the plane of what is grabbed
      if (hit < 0 && sweetHit(x)) {
        e.wfsHandled = true; drag = true; grabbed = null; soff = [f.sweet[0] - x[0], f.sweet[1] - x[1]];
        svg.setPointerCapture(e.pointerId); fieldUpdate(); return;
      }
      if (hit >= 0 && e.shiftKey) { e.wfsHandled = true; // shift-click: add to / remove from the selection (moved together)
        if (f.selset.has(hit)) f.selset.delete(hit); else { f.selset.add(f.selset.size ? hit : f.sel); f.selset.add(hit); }
        place();
        return;
      }
      if (hit < 0) return; // sources have to be grabbed directly (no jumping); the background rotates the camera
      e.wfsHandled = true;
      const main = hit;
      if (!f.selset.has(hit)) f.selset = new Set([hit]);
      const ids = f.selset.size > 1 && f.selset.has(main) ? [...f.selset] : [main];
      if (hit >= 0) choose(hit);
      grabbed = { ids, main, hit: hit >= 0, x0: x, z: f.sources[hit].pos[2], org: {} };
      ids.forEach((i) => { grabbed.org[i] = f.sources[i].pos.slice(); });
      drag = true; svg.setPointerCapture(e.pointerId);
      hooks.grab && hooks.grab(f, ids);
      dragTo(x); fieldUpdate();
    });
    svg.addEventListener("pointermove", (e) => {
      const x = world(e, drag ? (grabbed ? grabbed.z : f.sweet[2]) : undefined);
      if (!drag) { // highlight what a click would grab: a source marker, or the sweet spot 
        const h = pick(e);
        const hs = h < 0 && sweetHit(world(e, f.sweet[2]));
        if (h !== fld.hot || hs !== !!fld.hotSweet) { fld.hot = h; fld.hotSweet = hs; place(); }
        svg.style.cursor = h >= 0 || hs ? "grab" : "";
      }
      if (drag) { dragTo(x); fieldUpdateSoon(160); return; } // while dragging: marker at once, field ~6 times a second, no probe
      const q = fld.on && x[0] >= V.m.floor[0] && x[0] <= V.m.floor[1] && x[1] >= V.m.floor[2] && x[1] <= V.m.floor[3] ? fld.gl.probe(x) : null;
      V.probe = q && `at x ${fx(x[0], 2)}, y ${fx(x[1], 2)}: ${q.level.toFixed(1)} dB, error ${q.error.toFixed(1)} dB` +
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
      sec("view:", "3D: drag the background to rotate and tilt, shift-drag (or right button) to pan, wheel to zoom, " +
        "double-click the background for the floor plan (view menu: reset, 3D); \"sound field\" switches the field on the floor off.");
    if ($("field").checked)
      h += sec("sound field:", "monochromatic field of one source, synthesised by monopoles with the driving " +
        "functions of tools/wfsmodel.py (port: wfsfield.js), in the horizontal plane through ref.") +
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
