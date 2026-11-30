// WFS setup geometry: JSON setup -> speakers, weights, normals, hull, global values.
// A port of build_setup() in tools/wfsgen.py (the reference; see doc/setup-format.md).
// tools/viewer/geomtest.js checks it against the .wfs.txt files that wfsgen.py writes (it runs wfsgen.py).
//
// Plain script, no dependencies: in a browser it defines the global `WFSGeom`, in node it is a module.
//   const S = WFSGeom.buildSetup(spec);   // spec = parsed JSON setup
//   WFSGeom.configMessages(S)             // the lines of <name>.wfs.txt (without the comment line)
//
// What buildSetup(spec) does (the same steps, in the same order, as build_setup() in wfsgen.py)
//   1. expandArray: every entry of spec.arrays becomes speakers (positions, optional normals / weights / gain), as
//      points, a line, circle, ring, grid, sphere, modules ... ; arrays that form a boundary are contours
//   2. output channels: numbered one after the other, or as the array's `channels` says
//   3. contours are joined (walls that meet) and split at gaps; the spacing weight of each speaker is the length
//      (2.5D) or the area (3D) it represents; the taper fades the ends of an open contour
//   4. normals (into the listening area), the hull planes of the listening area, the global values (c, ref, d0,
//      rmin, prefilter, hysteresis ...), the median spacing and the longest delay
//   configMessages(S) then lists them as the messages a Pd patch gets (what wfsgen.py writes to <name>.wfs.txt).
// A speaker of the result: {pos, normal, weight (spacing), taper, gainDb, channel, array, contour, w (= weight x
// taper x gain, what Pd gets), sub, dx ...}.
(function (root) {
  "use strict";

  // ---------------------------------------------------------------- vectors
  const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
  const add = (a, b) => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
  const mul = (a, s) => [a[0] * s, a[1] * s, a[2] * s];
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const norm = (a) => Math.sqrt(dot(a, a));
  const dist3 = (a, b) => norm(sub(a, b));
  function unit(a, fallback = [0, 1, 0]) {
    const n = norm(a);
    return n > 1e-12 ? [a[0] / n, a[1] / n, a[2] / n] : fallback.slice();
  }
  function p3(v) {
    v = Array.from(v);
    while (v.length < 3) v.push(0);
    return [Number(v[0]), Number(v[1]), Number(v[2])];
  }
  const rad = (d) => (d * Math.PI) / 180;
  const deg = (r) => (r * 180) / Math.PI;
  const get = (o, k, d) => (o[k] === undefined || o[k] === null ? d : o[k]);
  const mean = (a) => a.reduce((s, x) => s + x, 0) / a.length;
  function median(a) {
    const s = a.slice().sort((x, y) => x - y);
    const m = s.length >> 1;
    return s.length % 2 ? s[m] : 0.5 * (s[m - 1] + s[m]);
  }

  // first-order directivity patterns of the subwoofers (wfsgen.PATTERNS)
  const PATTERNS = { omni: 1, cardioid: 0.5, supercardioid: 0.37, hypercardioid: 0.25 };
  // the setup's "hybrid" key (hybrid_spec in wfsgen.py): any object (also {}) or true enables it
  function hybridSpec(h, fhi) {
    if (h == null || h === false) return null;
    if (h === true) h = {};
    const fr = get(h, "freq", "auto"), mode = get(h, "mode", "vbap");
    if (mode !== "window" && mode !== "vbap") throw new Error(`hybrid mode ${mode}: window or vbap`);
    return [fr === "auto" ? fhi : Number(fr), Number(get(h, "radius", 0.25)), mode === "vbap" ? 1 : 0];
  }
  const panB = (v) => { const b = Number(v); if (!(b >= 0 && b <= 1)) throw new Error(`crossover pan ${v}: must lie in 0..1`); return b; };

  // ---------------------------------------------------------------- geometry
  function Spk(pos, normal, weight, gainDb, array) {
    return {
      pos: p3(pos),
      normal: normal != null ? p3(normal) : null,
      weight: weight != null ? Number(weight) : null, // spacing weight (m in 2.5D, m^2 in 3D)
      taper: 1.0,
      gainDb: gainDb || 0,
      channel: null,
      array: array,
      sub: false, // subwoofer (an array with "role": "sub")
      trim: 0, // subwoofer delay trim [ms]
      latency: 0, // array speaker: measured latency [ms]
      dly: 0, // array speaker: delay offset [ms] = slowest latency - own
      dirA: 1, // subwoofer directivity a + (1 - a) cos(theta) (1: omni)
      facing: null, // subwoofer "facing" as a vector
      dcomp: 1, // subwoofer: 1 / directivity towards ref (in the weight)
    };
  }

  // One entry of spec.arrays -> [speakers or groups of speakers (modules: one group per bar), isContour, closed, grouped]
  function expandArray(a, idx) {
    const t = get(a, "type", "points");
    const g = Array.isArray(a.gain) ? 0 : Number(get(a, "gain", 0)); // a list (one per speaker) is applied after the expansion
    const mk = (p) => Spk(p, null, null, g, idx);
    if (t === "line") {
      const s = p3(a.start), e = p3(a.end), n = parseInt(a.n);
      const pts = [];
      for (let i = 0; i < n; i++) pts.push(n > 1 ? add(s, mul(sub(e, s), i / (n - 1))) : s);
      return [pts.map(mk), true, false];
    }
    if (t === "polygon" || t === "polyline") {
      const cs = a.corners.map(p3);
      const closed = t === "polygon" || !!get(a, "closed", false);
      const sp = Number(a.spacing);
      const edges = [];
      for (let k = 0; k < cs.length - 1; k++) edges.push([cs[k], cs[k + 1]]);
      if (closed) edges.push([cs[cs.length - 1], cs[0]]);
      const pts = [];
      edges.forEach(([c0, c1], k) => {
        const L = dist3(c0, c1);
        const n = Math.max(1, pyRound(L / sp));
        if (closed || get(a, "inset", true)) {
          for (let i = 0; i < n; i++) pts.push(add(c0, mul(sub(c1, c0), (i + 0.5) / n)));
        } else {
          const last = k === edges.length - 1;
          for (let i = 0; i < n + (last ? 1 : 0); i++) pts.push(add(c0, mul(sub(c1, c0), i / n)));
        }
      });
      return [pts.map(mk), true, closed];
    }
    if (t === "circle") {
      const n = parseInt(a.n), r = Number(a.radius);
      const c = p3(get(a, "center", [0, 0, 0]));
      const a0 = rad(Number(get(a, "start_az", 0)));
      const span = rad(Number(get(a, "span", 360)));
      const closed = Math.abs(span - 2 * Math.PI) < 1e-9;
      const step = closed ? span / n : span / Math.max(n - 1, 1);
      const pts = [];
      for (let i = 0; i < n; i++) {
        const az = a0 + i * step;
        pts.push(add(c, [-Math.sin(az) * r, Math.cos(az) * r, 0]));
      }
      return [pts.map(mk), true, closed];
    }
    if (t === "module" || t === "modules" || t === "module_ring") {
      // bars of n equally spaced speakers, placed by centre and facing (azimuth they radiate to; 0 = +y, ccw)
      const n = parseInt(a.n), sp = Number(a.spacing);
      let places;
      if (t === "module") places = [[p3(a.center), Number(a.facing)]];
      else if (t === "modules") places = a.placements.map((m) => [p3(m.center), Number(m.facing)]);
      else {
        const k = parseInt(a.count), R = Number(a.radius);
        const c = p3(get(a, "center", [0, 0, 0]));
        const a0 = Number(get(a, "start_az", 0));
        places = [];
        for (let m = 0; m < k; m++) {
          const az = rad(a0 + (360 * m) / k);
          places.push([add(c, [-Math.sin(az) * R, Math.cos(az) * R, 0]), deg(az) + 180]);
        }
      }
      const rows = get(a, "rows", [{ z: 0, shift: 0 }]);
      const groups = places.map(([cen, facing]) => {
        const f = rad(facing);
        const axis = [Math.cos(f), Math.sin(f), 0];
        const bar = [];
        for (const row of rows)
          for (let i = 0; i < n; i++) {
            const u = (i - (n - 1) / 2) * sp + Number(get(row, "shift", 0));
            bar.push([u, add(add(cen, mul(axis, u)), [0, 0, Number(get(row, "z", 0))])]);
          }
        bar.sort((p, q) => p[0] - q[0]); // stable, like Python's sorted()
        return bar.map(([, q]) => mk(q));
      });
      return [groups, true, false, true];
    }
    if (t === "points") {
      const nrm = a.normals, w = a.weights;
      const s = a.positions.map((p, i) => Spk(p, nrm ? nrm[i] : null, w ? w[i] : null, g, idx));
      return [s, !!get(a, "contour", false), !!get(a, "closed", false)];
    }
    if (t === "sphere") {
      // quasi-uniform (Fibonacci) sphere / dome
      const n = parseInt(a.n), r = Number(a.radius);
      const c = p3(get(a, "center", [0, 0, 0]));
      const zmin = Number(get(a, "min_el", -90));
      const golden = Math.PI * (3 - Math.sqrt(5));
      const zlo = Math.sin(rad(zmin));
      const pts = [];
      for (let i = 0; i < n; i++) {
        const z = 1 - ((i + 0.5) / n) * (1 - zlo);
        const rr = Math.sqrt(Math.max(1 - z * z, 0));
        pts.push(add(c, [rr * Math.cos(golden * i) * r, rr * Math.sin(golden * i) * r, z * r]));
      }
      return [pts.map(mk), false, false];
    }
    throw new Error(`unknown array type ${JSON.stringify(t)}`);
  }

  // Python round(): half to even
  function pyRound(x) {
    const r = Math.round(x);
    return Math.abs(x % 1) === 0.5 && r % 2 !== 0 ? r - 1 : r;
  }

  // Join open contours whose end points are adjacent (e.g. walls of a room).
  function joinContours(contours, tolFactor, dist) {
    const spacingAt = (c, end) => {
      if (c.spk.length < 2) return 0;
      const s = c.spk;
      return end ? dist(s[s.length - 1].pos, s[s.length - 2].pos) : dist(s[0].pos, s[1].pos);
    };
    let changed = true;
    while (changed) {
      changed = false;
      outer: for (let i = 0; i < contours.length; i++) {
        const a = contours[i];
        if (a.closed || !a.joinable) continue;
        for (let j = 0; j < contours.length; j++) {
          const b = contours[j];
          if (b.closed || !b.joinable) continue;
          let tol = tolFactor * Math.max(spacingAt(a, true), spacingAt(b, false), 1e-6);
          if (i === j) {
            if (a.spk.length > 2 && dist(a.spk[a.spk.length - 1].pos, a.spk[0].pos) <= tol) {
              a.closed = true;
              changed = true;
            }
            continue;
          }
          for (const rev of [false, true]) {
            const bs = rev ? b.spk.slice().reverse() : b.spk;
            tol = tolFactor * Math.max(spacingAt(a, true), bs.length > 1 ? dist(bs[0].pos, bs[1].pos) : 0, 1e-6);
            if (dist(a.spk[a.spk.length - 1].pos, bs[0].pos) <= tol) {
              a.spk = a.spk.concat(bs);
              contours.splice(j, 1);
              changed = true;
              break;
            }
          }
          if (changed) break outer;
        }
      }
    }
    return contours;
  }

  function splitGaps(c, gap, dist) {
    let s = c.spk;
    if (s.length < 3) return [c];
    let d = [];
    for (let i = 0; i < s.length - 1; i++) d.push(dist(s[i].pos, s[i + 1].pos));
    if (c.closed) d.push(dist(s[s.length - 1].pos, s[0].pos));
    const med = median(d);
    const cutsOf = (d) => d.map((x, i) => (x > gap * med ? i : -1)).filter((i) => i >= 0);
    let cuts = cutsOf(d);
    if (!cuts.length) return [c];
    if (c.closed) {
      const k = cuts[0] + 1; // rotate so that the first gap is at the end
      s = s.slice(k).concat(s.slice(0, k));
      d = d.slice(k).concat(d.slice(0, k));
      cuts = cutsOf(d);
    }
    const out = [];
    let start = 0;
    const part = (spk) => ({ spk, closed: false, joinable: false, taper: c.taper });
    for (const i of cuts) {
      if (i + 1 > start) out.push(part(s.slice(start, i + 1)));
      start = i + 1;
    }
    if (start < s.length) out.push(part(s.slice(start)));
    return out;
  }

  // The whole pipeline (see the overview at the top of the file): spec (parsed JSON) -> S = {name, spk, contours,
  // planes (hull), c, ref, dim, d0, rmin, pf, hyst, fsoft, spacing (median), maxdelay ...}.  Throws an Error with
  // a message for a setup that cannot be built (the viewer shows it in the tab).
  function buildSetup(spec) {
    const dim3 = ["3D", "3"].includes(String(get(spec, "dim", "2.5D")).toUpperCase());
    const ref = p3(get(spec, "ref", [0, 0, 0]));
    const c = Number(get(spec, "c", 343));
    const taperDef = Number(get(spec, "taper", 0));
    const gap = Number(get(spec, "gap", 2.5));
    let contours = [];
    const clouds = [], spks = [];
    let ch = 1;
    spec.arrays.forEach((a, k) => {
      const [s0, isContour, closed, grouped] = expandArray(a, k);
      const groups = grouped ? s0 : [s0]; // modules: one contour per bar
      const s = [].concat(...groups);
      const chans = a.channels;
      s.forEach((sp, i) => {
        if (Array.isArray(chans)) sp.channel = parseInt(chans[i]);
        else if (chans != null) sp.channel = parseInt(chans) + i;
        else sp.channel = ch + i;
      });
      ch = Math.max(...s.map((sp) => sp.channel)) + 1;
      spks.push(...s);
      if (a.delay != null) throw new Error(`array ${k}: "delay" was renamed "latency" (the speakers' own latency)`);
      if (Array.isArray(a.gain)) { // trim [dB] per speaker
        if (a.gain.length !== s.length) throw new Error(`array ${k}: gain has ${a.gain.length} values for ${s.length} speakers`);
        s.forEach((sp, i) => { sp.gainDb = Number(a.gain[i]); });
      }
      if (a.latency != null) {
        // measured latency [ms] of the array's speakers: a number, or one per speaker
        if (Array.isArray(a.latency) && a.latency.length !== s.length) throw new Error(`array ${k}: latency has ${a.latency.length} values for ${s.length} speakers`);
        s.forEach((sp, i) => { sp.latency = Number(Array.isArray(a.latency) ? a.latency[i] : a.latency); });
      }
      if (get(a, "role", "array") === "sub") {
        // subwoofers: not part of the WFS geometry (spacing, weights, normals, hull); they count for the latency
        const d = get(a, "directivity", "omni"), da = typeof d === "string" ? PATTERNS[d] : Number(d);
        if (!(da >= 0 && da <= 1)) throw new Error(`directivity ${d}: a must lie in 0..1`);
        const fc = a.facing != null ? rad(Number(a.facing)) : null;
        for (const sp of s) {
          sp.sub = true; sp.dirA = da;
          if (fc !== null) sp.facing = [-Math.sin(fc), Math.cos(fc), 0];
        }
      } else if (isContour) {
        for (const grp of groups)
          contours.push({
            spk: grp, closed, joinable: get(a, "join", true) && !closed,
            taper: Number(get(a, "taper", taperDef)),
          });
      } else clouds.push(s);
    });
    const proj = (v) => (dim3 ? v : [v[0], v[1], 0]); // 2.5D: geometry in the horizontal plane
    // contour distances (spacing, weights, taper, joins, gaps) in the horizontal projection
    const dist = dim3 ? dist3 : (a, b) => dist3(proj(a), proj(b));
    contours = joinContours(contours, Number(get(spec, "join_tolerance", 1.6)), dist);
    contours = [].concat(...contours.map((cc) => splitGaps(cc, gap, dist)));

    const spacings = [];
    contours.forEach((cc, ci) => {
      const s = cc.spk, n = s.length;
      s.forEach((sp, i) => {
        sp.contour = ci;
        const prev = i > 0 || cc.closed ? s[(i - 1 + n) % n] : null;
        const nxt = i < n - 1 || cc.closed ? s[(i + 1) % n] : null;
        const dp = prev ? dist(sp.pos, prev.pos) : null;
        const dn = nxt ? dist(sp.pos, nxt.pos) : null;
        let ds;
        if (dp !== null && dn !== null) ds = 0.5 * (dp + dn);
        else ds = dp !== null ? dp : dn !== null ? dn : 1.0;
        spacings.push(ds);
        if (sp.weight === null) sp.weight = ds * (dim3 ? Number(get(spec, "cell_height", ds)) : 1.0);
        if (sp.normal === null) {
          const pa = (prev || sp).pos, pb = (nxt || sp).pos;
          const tng = unit(proj(sub(pb, pa)), [1, 0, 0]);
          const v = proj(sub(ref, sp.pos));
          let nn = sub(v, mul(tng, dot(v, tng)));
          if (norm(nn) < 1e-9) nn = [-tng[1], tng[0], 0]; // reference on the array line
          sp.normal = unit(nn);
        }
      });
      // taper at open ends (half Hann over taper length, measured along the contour)
      const L = cc.taper;
      if (L > 0 && !cc.closed && n > 1) {
        const arc = [0];
        for (let i = 1; i < n; i++) arc.push(arc[i - 1] + dist(s[i - 1].pos, s[i].pos));
        const half0 = 0.5 * dist(s[0].pos, s[1].pos);
        const half1 = 0.5 * dist(s[n - 1].pos, s[n - 2].pos);
        s.forEach((sp, i) => {
          const e = Math.min(arc[i] + half0, arc[n - 1] - arc[i] + half1);
          sp.taper = Math.sin(0.5 * Math.PI * Math.min(e / L, 1)) ** 2;
        });
      }
    });
    const subs = spks.filter((sp) => sp.sub); // weight = the share of each sub; normal: to ref
    for (const sp of subs) { // normal: given, facing or to ref; dcomp = 1 / D towards ref (wfsgen.py)
      const tr = unit(sub(ref, sp.pos));
      sp.weight = 1 / subs.length;
      sp.normal = sp.normal !== null ? unit(sp.normal) : sp.facing || tr;
      const D = sp.dirA + (1 - sp.dirA) * dot(sp.normal, tr); // |D| >= 0.1, the sign kept (rear lobe)
      sp.dcomp = 1 / (D < 0 ? -Math.max(-D, 0.1) : Math.max(D, 0.1));
    }
    for (const cl of clouds)
      for (const sp of cl) {
        if (sp.normal === null) sp.normal = unit(sub(ref, sp.pos));
        if (sp.weight === null) {
          const d = cl.filter((o) => o !== sp).map((o) => dist(sp.pos, o.pos)).sort((x, y) => x - y).slice(0, 4);
          const h = d.length ? mean(d) : 1.0;
          spacings.push(h);
          sp.weight = dim3 ? h * h : h;
        }
      }
    const medSp = spacings.length ? median(spacings) : 0.2;

    // hull planes: inside = in front of every speaker
    let planes = [];
    for (const sp of spks) {
      if (sp.sub) continue;
      const nn = dim3 ? unit(sp.normal) : unit(proj(sp.normal));
      const d = dot(nn, sp.pos);
      if (!planes.some((q) => dot(q[0], nn) > Math.cos(rad(1)) && Math.abs(q[1] - d) < 0.01)) planes.push([nn, d]);
    }
    const maxhull = parseInt(get(spec, "max_hull", 64));
    if (planes.length > maxhull) {
      const stride = planes.length / maxhull;
      const p = [];
      for (let i = 0; i < maxhull; i++) p.push(planes[Math.floor(i * stride)]);
      planes = p;
    }

    const pf = get(spec, "prefilter", {});
    let pftype = get(pf, "type", "auto");
    pftype = { off: 0, "2.5D": 1, "3D": 2 }[pftype];
    if (pftype === undefined) pftype = dim3 ? 2 : 1;
    const flo = Number(get(pf, "flo", 100));
    let fhi = get(pf, "fhi", "auto");
    fhi = fhi === "auto" ? c / (2 * medSp) : Number(fhi);
    const K = 1000 / c;
    let lat = get(spec, "latency", "auto");
    if (lat === "auto") {
      let dmax = 0, rmax = 0;
      for (const a of spks) {
        rmax = Math.max(rmax, dist3(a.pos, ref));
        for (const b of spks) dmax = Math.max(dmax, dist3(a.pos, b.pos));
      }
      lat = Math.ceil(K * Math.max(dmax, 2 * rmax) + 1);
    }
    let rmin = get(spec, "rmin", "auto");
    if (rmin === "auto") {
      const rref = median(spks.filter((sp) => !sp.sub).map((sp) => dist3(sp.pos, ref)));
      rmin = Math.round(Math.min(2 * medSp, 0.3 * rref) * 1e4) / 1e4;
    } else rmin = Number(rmin);
    const maxdist = Number(get(spec, "max_source_distance", 100));
    // measured speaker latencies: every array speaker is delayed to the slowest one (dly >= 0, d0 unchanged)
    const lmax = Math.max(0, ...spks.map((sp) => sp.latency));
    for (const sp of spks) { sp.dly = lmax - sp.latency; if (sp.sub) { sp.trim = sp.dly; sp.dly = 0; } }
    const maxdly = Math.max(0, ...spks.map((sp) => Math.max(sp.dly, sp.sub ? sp.trim : 0)));
    for (const sp of spks) sp.w = sp.weight * sp.taper * 10 ** (sp.gainDb / 20) * sp.dcomp; // weight as sent to Pd
    return {
      name: get(spec, "name", "wfs"),
      spk: spks, contours, planes,
      c, ref, dim: dim3 ? 1 : 0, d0: Number(lat), rmin,
      pf: [pftype, flo, Math.round(fhi * 10) / 10], hyst: Number(get(spec, "hysteresis", 0.2)),
      fsoft: Number(get(spec, "focus_softness", 0.1)), spacing: medSp,
      maxdelay: Math.ceil(Number(lat) + K * maxdist + maxdly),
      xover: subs.length ? Number(get(get(spec, "crossover", {}), "freq", 120)) : 0, // sub crossover [Hz]
      subpan: subs.length ? panB(get(get(spec, "crossover", {}), "pan", 0)) : 0, // direction-dependent sub weights
      hybrid: hybridSpec(spec.hybrid, Math.round(fhi * 10) / 10), // [crossover Hz, radius m, mode 0 window / 1 vbap] or null
    };
  }

  // %.6g like Python
  function fmt(x) {
    if (x === 0) return "0";
    const e = Math.floor(Math.log10(Math.abs(Number(x.toPrecision(6)))));
    let s;
    if (e < -4 || e >= 6) {
      s = x.toExponential(5).replace(/\.?0+e/, "e");
      s = s.replace(/e([+-])(\d)$/, "e$10$2");
    } else {
      s = x.toFixed(Math.max(0, 5 - e));
      if (s.includes(".")) s = s.replace(/0+$/, "").replace(/\.$/, "");
    }
    return s === "-0" ? "0" : s;
  }

  function configMessages(S) {
    const m = [`nspk ${S.spk.length}`, `c ${fmt(S.c)}`, "ref " + S.ref.map(fmt).join(" "),
      `dim ${S.dim}`, `d0 ${fmt(S.d0)}`, `rmin ${fmt(S.rmin)}`,
      "pf " + S.pf.map(fmt).join(" "), `hyst ${fmt(S.hyst)}`, `fsoft ${fmt(S.fsoft)}`];
    if (S.xover) m.push(`xover ${fmt(S.xover)}` + (S.subpan ? ` ${fmt(S.subpan)}` : ""));
    S.spk.forEach((sp, i) => m.push(`spk ${i} ` + sp.pos.concat(sp.normal).map(fmt).join(" ") + ` ${fmt(sp.w)}`));
    S.spk.forEach((sp, i) => m.push(`out ${i} ${sp.channel}`));
    S.spk.forEach((sp, i) => { if (sp.sub) m.push(`sub ${i} ${fmt(sp.trim)}`); });
    S.spk.forEach((sp, i) => { if (!sp.sub && sp.dly) m.push(`dly ${i} ${fmt(sp.dly)}`); }); // latency compensation [ms]
    if (S.subpan) S.spk.forEach((sp) => { if (sp.sub) m.push("subdir " + unit(sub(sp.pos, S.ref)).map(fmt).join(" ")); });
    if (S.hybrid) { // the hybrid's defaults (and the capability for the engine), and (2.5D) the positions of all array speakers (the VBAP pair)
      m.push("hybridcfg " + S.hybrid.map(fmt).join(" "));
      if (!S.dim) S.spk.forEach((sp) => { if (!sp.sub) m.push(`vpos ${fmt(sp.pos[0])} ${fmt(sp.pos[1])}`); });
    }
    m.push(`nhull ${S.planes.length}`);
    S.planes.forEach(([n, d], k) => m.push(`hull ${k} ` + n.map(fmt).join(" ") + ` ${fmt(d)}`));
    m.push("done");
    return m;
  }

  const api = { buildSetup, configMessages, fmt };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.WFSGeom = api;
})(this);
