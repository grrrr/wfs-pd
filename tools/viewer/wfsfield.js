// WFS driving functions and a monochromatic sound-field simulation for the setup viewer.
// The model part is a port of source_params(), tap() and field() in tools/wfsmodel.py (the reference);
// tools/viewer/fieldtest.js checks it against that file. The renderer draws the field with WebGL2.
//
// Plain script, no dependencies: in a browser it defines the global `WFSField`, in node it is a module.
//   const src = WFSField.source({pos: [0, 4, 0], type: 0});      // wfsmodel.Source fields, camelCase
//   const p = WFSField.sourceParams(S, src);                      // S = WFSGeom.buildSetup(spec)
//   WFSField.tap(p, WFSField.speakers(S)[i])                      // [delay_ms, gain]
//   WFSField.field(S, p, [x, y, z], f, null, {mode: 1, a: 0.03})  // [re, im], without the prefilter; optional
//                                                                  // directivity of the speakers (see below)
//   const ss = {centre: [0, 0, 0], radius: 0.5, margin: 0.3};     // optional sweet-spot selection
//   WFSField.aliasingFrequency(S, p, [x, y, z], ss)               // Hz, ray model (wfsmodel.aliasing_frequency)
//
// Contents, in file order
//   directivity   the optional radiation patterns of the speakers (a viewer extra, not in wfsmodel.py)
//   slice         the plane of the field view (xy / xz / yz) and its position
//   model         source(), sourceParams() (per source), tap() (per speaker): delay and gain, as in wfsmodel.py
//   sweet spot    propagation(), sweetWindow(), gains(), activeMask(), aliasingFrequency(): which speakers play and
//                 where the field is aliased (ray model)
//   filters       prefilter / crossover biquads and the hybrid's bands, VBAP gains
//   field         coefficients() (what the GPU needs per speaker and source), field() / ideal() on the CPU,
//                 normalisation() / normalisationMulti() (the scale of the picture)
//   renderer      the WebGL2 shader and Renderer(canvas): set() uploads, draw() paints, probe() reads one point
// The CPU versions of the field are the reference for the shader: the readout under the pointer uses them, and
// tools/viewer/fieldtest.js compares them with wfsmodel.py.
//
// Conventions: positions in metres (x right, y front, z up); S is a setup from wfsgeom.js (S.spk[i].pos / .normal /
// .w / .sub ..., S.planes = the hull, S.c, S.ref, S.d0, S.dim); p is the list of a source's parameters
// (sourceParams); f is the frequency in Hz; complex numbers are [re, im].
(function (root) {
  "use strict";

  const TWO_PI = 2 * Math.PI;
  const DB_PER_DOUBLING = 20 * Math.log10(2);
  const TYPE_AUTO = 0, TYPE_POINT = 1, TYPE_FOCUS = 2, TYPE_PLANE = 3;
  const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const norm = (a) => Math.sqrt(dot(a, a));
  const unit = (a) => { const n = norm(a); return n > 1e-12 ? [a[0] / n, a[1] / n, a[2] / n] : [0, 1, 0]; };

  // ---------------------------------------------------------------- speaker directivity
  // NOT part of the reference model (tools/wfsmodel.py radiates with ideal monopoles, mode 0, the default):
  // an optional extra of the viewer to show how real drivers radiate. D(theta) is a function of the angle
  // theta between the speaker's normal and the direction to the listening point, ka = 2 pi f a / c.
  //   mode 1  piston of radius a in a baffle: 2 J1(ka sin theta) / (ka sin theta) in front; behind the
  //           speaker (theta > 90 deg) it is shadowed by 1 / (1 + ka^2) (continuous at 90 deg)
  //   mode 2  cardioid (1 + cos theta) / 2, independent of frequency
  const DIR_MONO = 0, DIR_PISTON = 1, DIR_CARDIOID = 2;
  // 2 J1(z) / z by the polynomial approximations of Abramowitz & Stegun 9.4.4 / 9.4.6 (error < 1e-7);
  // the same code is in the shader
  function j1x(z) {
    z = Math.abs(z);
    if (z <= 3) {
      const t = (z * z) / 9;
      return 1 + t * (-1.1249997 + t * (0.42187146 + t * (-0.07908578 + t * (0.00886638 + t * (-0.00063522 + t * 0.00002218)))));
    }
    const u = 3 / z;
    const f1 = 0.79788456 + u * (0.00000156 + u * (0.01659667 + u * (0.00017105 + u * (-0.00249511 + u * (0.00113653 - u * 0.00020033)))));
    const th = z - 2.35619449 + u * (0.12499612 + u * (0.0000565 + u * (-0.00637879 + u * (0.00074348 + u * (0.00079824 - u * 0.00029166)))));
    return (2 * f1 * Math.cos(th)) / (z * Math.sqrt(z));
  }
  function directivity(mode, ka, c) {
    if (mode === DIR_CARDIOID) return 0.5 * (1 + c);
    if (mode !== DIR_PISTON) return 1;
    let d = j1x(ka * Math.sqrt(Math.max(1 - c * c, 0)));
    if (c < 0) d *= 1 + (-c) * (1 / (1 + ka * ka) - 1);
    return d;
  }

  // the plane of the sound-field view: axes 0 = xy (z = offset), 1 = xz (y = offset), 2 = yz (x = offset);
  // a point is origin + u * U + v * V
  const SLICES = [{ name: "xy", u: 0, v: 1, n: 2 }, { name: "xz", u: 0, v: 2, n: 1 }, { name: "yz", u: 1, v: 2, n: 0 }];
  function slice(plane, offset) {
    const d = SLICES[plane], e = (k) => [0, 1, 2].map((i) => (i === k ? 1 : 0));
    return { origin: e(d.n).map((v) => v * offset), U: e(d.u), V: e(d.v), plane, offset };
  }

  // a source with the defaults of wfsmodel.Source; sigma is the auto type's state (hysteresis)
  function source(o = {}) {
    return Object.assign({ pos: [0, 2, 0], type: TYPE_AUTO, gainDb: 0, rolloffDb: -6.0206, maxamp: 1,
      focusdir: null, focuswidth: 180, on: 1, sigma: 1,
      dirpat: 1, dirfacing: [0, 1, 0] }, o); // dirpat a, dirfacing unit vector: wfsmodel.Source
  }

  // the speakers as the model sees them: unit normal, weight sent to Pd, distance to ref
  function speakers(S) {
    if (S._fieldSpk) return S._fieldSpk;
    return (S._fieldSpk = S.spk.map((sp) => ({ pos: sp.pos, n: unit(sp.normal), w: sp.w, r2: norm(sub(sp.pos, S.ref)), dx: sp.weight,
      sub: !!sp.sub, trim: sp.trim || 0, dly: sp.dly || 0, da: sp.dirA == null ? 1 : sp.dirA,
      pan: sp.sub ? S.subpan || 0 : 0, ref: S.ref,
      grp: sp.sub ? S.spk.filter((q) => q.sub).map((q) => { const v = sub(q.pos, S.ref), n = norm(v) || 1e-9; return [v[0] / n, v[1] / n, v[2] / n]; }) : [] })));
  }

  // signed distance of point p to the listening area (the convex hull of the setup): positive inside, the minimum
  // over the hull planes [n, d] (n . x >= d inside); -1e9 without a hull
  function hullDistance(S, p) {
    if (!S.planes.length) return -1e9;
    return Math.min(...S.planes.map(([n, d]) => dot(n, p) - d));
  }

  // the constant G of the driving function: 2 sqrt(2 pi k_lo) in 2.5D, 2 k_lo in 3D (k_lo at the prefilter's lower
  // corner flo); the prefilter supplies the rest of the frequency dependence (see the docstring of wfsmodel.py)
  function wfsConstant(S, flo = 100) {
    const klo = (TWO_PI * flo) / S.c;
    return S.dim ? 2 * klo : 2 * Math.sqrt(TWO_PI * klo);
  }

  // unit vector of `dirfacing az el` (degrees; az 0 = +y, positive towards -x), as wfsmodel.facing_vector
  function facingVector(az, el = 0) {
    const a = (az * Math.PI) / 180, e = (el * Math.PI) / 180;
    return [-Math.sin(a) * Math.cos(e), Math.cos(a) * Math.cos(e), Math.sin(e)];
  }

  // the 16-element list wfs.src~ sends to the voice (wfsmodel.source_params; flo = 100 Hz as in the tests):
  // 0..13 for the array, 14 A (the virtual source's amplitude at ref) and 15 T (its wave front at ref) for the subs
  function sourceParams(S, s) {
    const K = 1000 / S.c, level = 10 ** (s.gainDb / 20) * (s.on ? 1 : 0), C = wfsConstant(S);
    if (s.type === TYPE_PLANE) {
      const v = sub(S.ref, s.pos), n = Math.max(norm(v), 1e-6), u = [v[0] / n, v[1] / n, v[2] / n];
      return [0, u[0], u[1], u[2], C * level, 0, 0, 0, 0, S.fsoft, K, S.d0 - K * dot(u, S.ref), S.dim, S.rmin, level, S.d0];
    }
    if (s.type === TYPE_POINT) s.sigma = 1;
    else if (s.type === TYPE_FOCUS) s.sigma = -1;
    else {
      const hd = hullDistance(S, s.pos);
      if (hd > S.hyst) s.sigma = -1;
      else if (hd < 0) s.sigma = 1; // band on the inside only (see source_params in wfsmodel.py)
    }
    const R = norm(sub(s.pos, S.ref)), alpha = s.rolloffDb / DB_PER_DOUBLING, Rm = Math.max(s.maxamp, 0.01);
    const G = C * level * Math.max(R, 0.1) * (Math.max(R, Rm) / Rm) ** alpha;
    let F = s.focusdir;
    if (!F) {
      const v = sub(S.ref, s.pos), n = norm(v);
      F = n > 1e-3 ? [v[0] / n, v[1] / n, v[2] / n] : [0, 1, 0];
    }
    const FC = Math.cos(((Math.min(Math.max(s.focuswidth, 0), 360) * Math.PI) / 180) / 2);
    return [s.sigma, s.pos[0], s.pos[1], s.pos[2], G, F[0], F[1], F[2], FC, S.fsoft, K, S.d0, S.dim, S.rmin,
      G / (C * Math.max(R, 0.1)), S.d0 + K * R, s.dirpat, ...(s.dirfacing || [0, 1, 0])];
  }

  // direction-dependent weight of a sub for this source (wfsmodel.sub_weight, where the reasoning is)
  function subWeight(p, sp) {
    if (!(sp.pan > 0) || !sp.grp.length) return 1;
    let d, b;
    if (p[0] === 0) { d = [-p[1], -p[2], -p[3]]; b = sp.pan; }
    else {
      const v = [p[1] - sp.ref[0], p[2] - sp.ref[1], p[3] - sp.ref[2]], R = norm(v);
      d = R > 1e-9 ? [v[0] / R, v[1] / R, v[2] / R] : [0, 0, 0];
      b = sp.pan * Math.min(R / 0.5, 1);
    }
    const w = (u) => Math.max(0, 1 - b + b * (u[0] * d[0] + u[1] * d[1] + u[2] * d[2]));
    const tot = sp.grp.reduce((a, u) => a + w(u), 0);
    if (tot <= 1e-9) return 1;
    const r = sp.r2 || 1e-9;
    return (sp.grp.length * w([(sp.pos[0] - sp.ref[0]) / r, (sp.pos[1] - sp.ref[1]) / r, (sp.pos[2] - sp.ref[2]) / r])) / tot;
  }

  // [delay_ms, gain] of one tap (wfsmodel.tap, i.e. the [expr]s in [pd calc] of wfs.mcvoice~)
  function tap(p, sp) {
    // subwoofers (wfsmodel.sub_tap): every sub plays every source, so that it reaches ref with the wave front
    // (at T) and all subs together give the amplitude A there
    if (sp.sub) return [p[15] - p[10] * sp.r2 + sp.trim, p[14] * 4 * Math.PI * sp.r2 * sp.w * subWeight(p, sp)];
    const [sig, X, Y, Z, G, FX, FY, FZ, FC, FS, K, D0, dim, rmin] = p;
    const [x0, y0, z0] = sp.pos, [nx, ny, nz] = sp.n, w = sp.w, r2 = sp.r2;
    if (sig === 0) {
      const c = Math.max(X * nx + Y * ny + Z * nz, 0);
      return [D0 + K * (X * x0 + Y * y0 + Z * z0) + sp.dly, G * w * c * (dim ? 1 : Math.sqrt(r2))];
    }
    const r = Math.hypot(x0 - X, y0 - Y, z0 - Z);
    const pr = (x0 - X) * nx + (y0 - Y) * ny + (z0 - Z) * nz; // > 0: source behind the speaker
    const delay = sig * pr >= 0 ? D0 + K * sig * r : D0 + K * sig * (2 * Math.sqrt(Math.max(r * r - pr * pr, 0)) - r);
    const rc = Math.max(r, rmin);
    const ceff = Math.max(sig * pr, rmin * Math.max(1 - r / (3 * rmin), 0)) / rc;
    const phi = dim ? 1 / rc : Math.sqrt(r2 / (rc * Math.max(Math.abs(r2 + sig * rc), rmin)));
    let wf = 1;
    if (sig < 0) {
      const cf = ((X - x0) * FX + (Y - y0) * FY + (Z - z0) * FZ) / Math.max(r, 1e-6);
      wf = Math.min(Math.max((cf - FC) / FS, 0), 1);
    }
    // a directional source: a + (1 - a) cos of the angle between its facing and the way to the speaker (the sign
    // is kept: a rear lobe is out of phase); array speakers only, not plane waves (as in wfsmodel.tap)
    if (p.length > 16 && p[16] !== 1) wf *= p[16] + (1 - p[16]) * ((x0 - X) * p[17] + (y0 - Y) * p[18] + (z0 - Z) * p[19]) / Math.max(r, 1e-6);
    return [delay + sp.dly, G * w * ceff * phi * wf];
  }

  // ---------------------------------------------------------------- aliasing (ray model) and sweet spot
  // port of propagation(), sweet_window(), gains() and aliasing_frequency() in tools/wfsmodel.py; the
  // reasoning (ray model of Winter et al., the selection criterion, the taper, the limits) is written down
  // there and not repeated here.  In short: speaker x0 contributes aliasing to x above
  // c / (dx |<kS(x0) - kG(x - x0), t>|), the aliasing frequency at x is the minimum over the active speakers,
  // and the sweet spot keeps the speakers whose ray (x0, kS) passes the target area.
  // tools/viewer/fieldtest.js checks these functions against the python reference.
  const hunit = (v) => { const n = Math.hypot(v[0], v[1]); return n > 1e-12 ? [v[0] / n, v[1] / n, 0] : [0, 0, 0]; };
  // horizontal propagation direction of the virtual field at the speaker
  function propagation(p, sp) {
    const sig = p[0];
    if (sig === 0) return hunit([p[1], p[2], p[3]]);
    return hunit([sig * (sp.pos[0] - p[1]), sig * (sp.pos[1] - p[2]), 0]);
  }
  // selection gain: the larger of the ray term (1 if the speaker's ray passes within radius of the centre,
  // pointing towards it) and the near term (1 if the speaker is within radius of the virtual source, not for
  // plane waves: there the ray direction means nothing, see sweet_window in wfsmodel.py); each with a cosine
  // taper over the margin, else 0
  function sweetWindow(p, sp, ss) {
    if (!ss || !(ss.radius > 0) || sp.sub) return 1; // the subs are not selected
    const taper = (d) => { const e = (d - ss.radius) / Math.max(ss.margin, 1e-9); return e <= 0 ? 1 : e >= 1 ? 0 : Math.cos(0.5 * Math.PI * e) ** 2; };
    const k = propagation(p, sp), vx = ss.centre[0] - sp.pos[0], vy = ss.centre[1] - sp.pos[1];
    const ray = vx * k[0] + vy * k[1] > 0 ? taper(Math.abs(vx * k[1] - vy * k[0])) : 0;
    const near = p[0] !== 0 ? taper(Math.hypot(sp.pos[0] - p[1], sp.pos[1] - p[2])) : 0;
    return Math.max(ray, near);
  }
  // the gain of every speaker for source p (tap gain times the sweet-spot window): 0 = the speaker does not play
  function gains(S, p, ss) { return speakers(S).map((sp) => tap(p, sp)[1] * sweetWindow(p, sp, ss)); }
  // the speakers that count for aliasing: |gain| above gmin x the largest (why: see aliasing_frequency in
  // wfsmodel.py).  Computed once per source on the CPU, so the shader only reads a flag (dx = 0: inactive).
  function activeMask(S, p, ss, gmin = 1e-3) {
    const sp = speakers(S), g = gains(S, p, ss).map(Math.abs), gmax = Math.max(0, ...g.filter((a, i) => !sp[i].sub));
    return g.map((a, i) => !sp[i].sub && a !== 0 && a > gmin * gmax); // the subs play below the crossover only
  }
  // The frequency above which the field at x is aliased: the minimum over the active speakers of
  // c / (dx |<kS - kG, t>|), kS the horizontal propagation direction of the wanted field at the speaker, kG the
  // direction from the speaker to x, t the speaker's tangent, dx its spacing (wfsmodel.aliasing_frequency).  2.5D only (3D: NaN).
  function aliasingFrequency(S, p, x, ss, gmin = 1e-3) {
    if (S.dim) return NaN;
    const sp = speakers(S), act = activeMask(S, p, ss, gmin);
    let f = Infinity;
    sp.forEach((s, i) => {
      if (!act[i]) return;
      const k = propagation(p, s), kg = hunit([x[0] - s.pos[0], x[1] - s.pos[1], 0]), t = hunit([-s.n[1], s.n[0], 0]);
      const den = Math.abs((k[0] - kg[0]) * t[0] + (k[1] - kg[1]) * t[1]) * (s.dx || s.w);
      if (den > 1e-12) f = Math.min(f, S.c / den);
    });
    return f;
  }

  // ---------------------------------------------------------------- filters (wfsmodel.py)
  // the prefilter and the Linkwitz-Riley crossover as biquads [fb1, fb2, ff1, ff2, ff3] (Pd biquad~), and
  // their complex response at f
  function prefilterSections(pf, flo, fhi, sr) {
    const e = (f) => Math.exp((-TWO_PI * f) / sr), rho = (fhi / flo) ** (1 / 16), out = [];
    for (let b = 0; b < 4; b++) {
      let z1 = 0, p1 = 0, z2 = 0, p2 = 0;
      if (pf === 1) { z1 = e(flo * rho ** (4 * b)); p1 = e(flo * rho ** (4 * b + 1)); z2 = e(flo * rho ** (4 * b + 2)); p2 = e(flo * rho ** (4 * b + 3)); }
      else if (pf === 2 && b === 0) { z1 = e(flo); p1 = e(fhi); }
      const g = ((1 - p1) * (1 - p2)) / ((1 - z1) * (1 - z2));
      out.push([p1 + p2, -p1 * p2, g, -g * (z1 + z2), g * z1 * z2]);
    }
    return out;
  }
  // the 4th-order Linkwitz-Riley crossover at f as two identical second-order sections (low pass, or high pass if `high`)
  function crossoverSections(f, sr, high) {
    const w = (TWO_PI * f) / sr, cw = Math.cos(w), al = Math.sin(w) / Math.SQRT2, a0 = 1 + al;
    const b = high ? [(1 + cw) / 2, -(1 + cw), (1 + cw) / 2] : [(1 - cw) / 2, 1 - cw, (1 - cw) / 2];
    const sec = [(2 * cw) / a0, -(1 - al) / a0, b[0] / a0, b[1] / a0, b[2] / a0];
    return [sec, sec.slice()];
  }
  // complex response at f of cascaded biquads [fb1, fb2, ff1, ff2, ff3] (Pd's biquad~ convention)
  function biquadResponse(secs, f, sr) {
    const zr = Math.cos((TWO_PI * f) / sr), zi = -Math.sin((TWO_PI * f) / sr); // z^-1
    const z2r = zr * zr - zi * zi, z2i = 2 * zr * zi;
    let hr = 1, hi = 0;
    for (const [fb1, fb2, ff1, ff2, ff3] of secs) {
      const nr = ff1 + ff2 * zr + ff3 * z2r, ni = ff2 * zi + ff3 * z2i;
      const dr = 1 - fb1 * zr - fb2 * z2r, di = -fb1 * zi - fb2 * z2i, dd = dr * dr + di * di;
      const qr = (nr * dr + ni * di) / dd, qi = (ni * dr - nr * di) / dd;
      [hr, hi] = [hr * qr - hi * qi, hr * qi + hi * qr];
    }
    return [hr, hi];
  }
  // the filters per band at f: without subs none (the prefilter is the same factor everywhere and left out);
  // with subs (S.xover) the array gets prefilter x high pass and the subs the low pass, as in wfsmodel.field
  function bandFactors(S, f, sr = 48000) {
    if (!S.xover) return [[1, 0], [0, 0]];
    const pf = biquadResponse(prefilterSections(S.pf[0], S.pf[1], S.pf[2], sr), f, sr);
    const hp = biquadResponse(crossoverSections(S.xover, sr, true), f, sr);
    return [[pf[0] * hp[0] - pf[1] * hp[1], pf[0] * hp[1] + pf[1] * hp[0]], biquadResponse(crossoverSections(S.xover, sr, false), f, sr)];
  }

  // the hybrid (wfsmodel.Hybrid, local WFS in the high band; the reasoning is there): hy = {freq, centre, radius,
  // margin}, its area (centre, radius, margin) like a sweet spot.  LP, HP: the crossover's responses at f.
  function hybridBands(hy, f, sr = 48000) {
    return [biquadResponse(crossoverSections(hy.freq, sr, false), f, sr), biquadResponse(crossoverSections(hy.freq, sr, true), f, sr)];
  }
  // the VBAP high band (wfsmodel.vbap_gains, where the reasoning is): the gain c[i] of every speaker (0 but for the pair
  // or the nearest speaker), and b = the weight of the VBAP against the plain selection (0: the source is at ref)
  // centre: the listening point (the hybrid's, i.e. the sweet spot's; default ref), the reference of the angles, the fade, the distances
  function vbapGains(S, p, centre) {
    const sp = speakers(S), c = new Array(sp.length).fill(0), c0 = centre || S.ref;
    // the prefilter's nominal gain above its upper corner (wfsmodel.vbap_gains)
    const hpf = S.pf[1] > 0 ? ({ 1: Math.sqrt(S.pf[2] / S.pf[1]), 2: S.pf[2] / S.pf[1] }[S.pf[0]] || 1) : 1;
    let u, b;
    if (p[0] === 0) { u = [-p[1], -p[2]]; b = 1; } else { u = [p[1] - c0[0], p[2] - c0[1]]; b = Math.min(Math.hypot(u[0], u[1]) / 0.5, 1); }
    const un = Math.hypot(u[0], u[1]);
    if (un < 1e-9 || b <= 0) return { c, b: 0 };
    const ua = Math.atan2(u[1], u[0]), wrap = (a) => ((((a + Math.PI) % (2 * Math.PI)) + 2 * Math.PI) % (2 * Math.PI)) - Math.PI;
    const groups = new Map(); // speakers at the same angle (stacked rows) share a gain
    sp.forEach((q, i) => {
      if (q.sub || Math.hypot(q.pos[0] - c0[0], q.pos[1] - c0[1]) < 1e-6) return;
      const a = Math.round(Math.atan2(q.pos[1] - c0[1], q.pos[0] - c0[0]) * 1e6) / 1e6;
      if (!groups.has(a)) groups.set(a, []);
      groups.get(a).push(i);
    });
    if (!groups.size) return { c, b: 0 };
    let left = null, right = null;
    for (const a of groups.keys()) {
      const w = wrap(a - ua);
      if (w >= 0 && (left === null || w < wrap(left - ua))) left = a;
      if (w <= 0 && (right === null || -w < -wrap(right - ua))) right = a;
    }
    let gv;
    if (left === null || right === null || left === right || wrap(left - right) > 2.0) {
      let near = null;
      for (const a of groups.keys()) if (near === null || Math.abs(wrap(a - ua)) < Math.abs(wrap(near - ua))) near = a;
      gv = [[near, 1]];
    } else {
      const det = Math.cos(left) * Math.sin(right) - Math.cos(right) * Math.sin(left);
      let gl = (u[0] * Math.sin(right) - u[1] * Math.cos(right)) / det / un, gr = (Math.cos(left) * u[1] - Math.sin(left) * u[0]) / det / un;
      gl = Math.max(gl, 0); gr = Math.max(gr, 0);
      const nrm = Math.hypot(gl, gr) || 1;
      gv = [[left, gl / nrm], [right, gr / nrm]];
    }
    for (const [a, gn] of gv) {
      const idx = groups.get(a);
      for (const i of idx) c[i] = (p[14] * 4 * Math.PI * Math.hypot(sp[i].pos[0] - c0[0], sp[i].pos[1] - c0[1], sp[i].pos[2] - (c0[2] === undefined ? S.ref[2] : c0[2])) * gn) / Math.sqrt(idx.length) / hpf;
    }
    return { c, b };
  }
  // the selection that counts for the aliasing map at f: above the crossover the high band's (or the sweet
  // spot's, if that is smaller), below it the sweet spot's
  function aliasSpot(ss, hy, f) {
    if (!hy || hy.mode === "vbap" || !(hy.radius > 0) || f < hy.freq) return ss; // (VBAP: no ray-model aliasing, the map keeps the sweet spot's)
    return ss && ss.radius > 0 && ss.radius < hy.radius ? ss : hy;
  }
  // the selection gain of the array speakers in the band that counts at f (for marking the speakers that play)
  function bandWindow(p, sp, ss, hy, f) {
    const wl = sweetWindow(p, sp, ss);
    return hy && !sp.sub && f >= hy.freq ? Math.min(wl, sweetWindow(p, sp, hy)) : wl;
  }

  // per speaker: position and the complex amplitude H a exp(-j w (delay - d0)) / (4 pi), for frequency f
  // with the optional sweet-spot selection ss and hybrid hy (H: the band's filters, see bandFactors)
  function coefficients(S, p, f, Arr = Float32Array, ss = null, hy = null) {
    const sp = speakers(S), n = sp.length, out = new Arr(n * 16), act = activeMask(S, p, aliasSpot(ss, hy, f)), H = bandFactors(S, f);
    const hb = hy ? hybridBands(hy, f) : null, vb = hy && hy.mode === "vbap" && !S.dim ? vbapGains(S, p, hy.centre) : null;
    sp.forEach((s, i) => {
      const [d, a0] = tap(p, s), wl = sweetWindow(p, s, ss);
      let a = a0 * wl, hr = 0, hi = 0; // hybrid: a (LP w_lf + HP w_hf), complex
      if (hb && !s.sub) {
        if (vb) { // VBAP high band: b c + (1 - b) a w_lf (wfsmodel.field)
          const aHf = vb.b * vb.c[i] + (1 - vb.b) * a;
          hr = hb[0][0] * a + hb[1][0] * aHf; hi = hb[0][1] * a + hb[1][1] * aHf; a = 1;
        } else {
          const wh = Math.min(wl, sweetWindow(p, s, hy));
          hr = hb[0][0] * wl + hb[1][0] * wh; hi = hb[0][1] * wl + hb[1][1] * wh; a = a0;
        }
      }
      const ph = (-TWO_PI * f * (d - S.d0)) / 1000, A = a / (4 * Math.PI), k = propagation(p, s), h = H[s.sub ? 1 : 0];
      let cr = A * Math.cos(ph), ci = A * Math.sin(ph);
      if (hb && !s.sub) [cr, ci] = [cr * hr - ci * hi, cr * hi + ci * hr];
      out.set([s.pos[0], s.pos[1], s.pos[2], 0], 4 * i);
      out.set([cr * h[0] - ci * h[1], cr * h[1] + ci * h[0], 0, 0], 4 * (n + i));
      // w: 0 an array speaker (the viewer's optional directivity), 1 + a a sub with its own pattern a + (1 - a) cos
      out.set([s.n[0], s.n[1], s.n[2], s.sub ? 1 + s.da : 0], 4 * (2 * n + i));
      out.set([k[0], k[1], act[i] ? s.dx || s.w : 0, 0], 4 * (3 * n + i));
    });
    return out; // rows: positions, coefficients, normals, aliasing (kS, dx or 0 if inactive): the renderer's texture
  }

  // monochromatic pressure at x synthesised by monopole speakers (wfsmodel.field; without subs without the
  // prefilter, which is then the same complex factor everywhere)
  function field(S, p, x, f, coef, dir, ss, hy) {
    const k = (TWO_PI * f) / S.c, n = S.spk.length, dm = dir ? dir.mode : 0, ka = dir ? k * dir.a : 0;
    coef = coef || coefficients(S, p, f, Float64Array, ss, hy);
    let re = 0, im = 0;
    for (let i = 0; i < n; i++) {
      const ar = coef[4 * (n + i)], ai = coef[4 * (n + i) + 1];
      if (ar === 0 && ai === 0) continue;
      const dx = x[0] - coef[4 * i], dy = x[1] - coef[4 * i + 1], dz = x[2] - coef[4 * i + 2];
      const rr = Math.max(Math.hypot(dx, dy, dz), 1e-6);
      let D = 1;
      const q = 4 * (2 * n + i), sa = coef[q + 3] - 1, cs = (dx * coef[q] + dy * coef[q + 1] + dz * coef[q + 2]) / rr;
      if (sa >= 0) D = sa + (1 - sa) * cs; // a sub: its pattern (wfsmodel.field)
      else if (dm) D = directivity(dm, ka, cs);
      const c = (D * Math.cos(-k * rr)) / rr, s = (D * Math.sin(-k * rr)) / rr;
      re += ar * c - ai * s; im += ar * s + ai * c;
    }
    return [re, im];
  }

  // the wanted field: a monopole at the source (point, focused: diverging beyond the focus) or a plane wave
  function ideal(S, p, x, f) {
    const k = (TWO_PI * f) / S.c;
    if (p[0] === 0) { const ph = -k * (p[1] * x[0] + p[2] * x[1] + p[3] * x[2]); return [Math.cos(ph), Math.sin(ph)]; }
    const r = Math.max(Math.hypot(x[0] - p[1], x[1] - p[2], x[2] - p[3]), 1e-6);
    return [Math.cos(-k * r) / r, Math.sin(-k * r) / r];
  }

  const cdiv = (a, b) => { const d = b[0] * b[0] + b[1] * b[1] || 1e-30; return [(a[0] * b[0] + a[1] * b[1]) / d, (a[1] * b[0] - a[0] * b[1]) / d]; };

  // ---------------------------------------------------------------- WebGL2 renderer
  const VS = `#version 300 es
in vec2 aPos; out vec2 vUV;
void main() { vUV = aPos * 0.5 + 0.5; gl_Position = vec4(aPos, 0.0, 1.0); }`;
  const FS = `#version 300 es
precision highp float;
in vec2 vUV; out vec4 outColor;
#define MAXS 16
uniform sampler2D uSpk;      // row 0: positions, row 1: complex coefficients (source 0), row 2: normals, row 3: aliasing,
                             // rows 4 ...: the coefficients of the sources 1 ... (row 3 + s)
uniform int uN;
uniform vec4 uRect;          // u at left/right, v at bottom/top of the view
uniform int uCam;            // 1: the view is the orbit camera (see cam in set()): the pixels show the plane z = uOrg.z in perspective-free 3D
uniform vec4 uCamA;          // cos, sin of the azimuth, cos, sin of the elevation (orbitMap of the viewer)
uniform vec4 uFloor;         // the part of the plane that is drawn: x0, x1, y0, y1 (camera mode)
uniform vec3 uOrg, uU, uV;   // the slice: point = uOrg + u uU + v uV
uniform float uK;
uniform int uDir;            // 0 monopole, 1 piston, 2 cardioid (see directivity() in JS)
uniform float uA;            // piston radius [m]
uniform vec2 uNorm;          // field -> RMS 1 over the listening area, real at ref (see normalisation())
uniform int uS;              // the number of sources (1 .. MAXS)
uniform int uSum;            // 0: the sources add coherently (complex sum), 1: incoherently (power sum)
uniform vec2 uAlpha[MAXS];   // per source: wanted field -> least-squares fit to the normalised field over the area
uniform vec4 uIdealS[MAXS];  // per source: sigma, then source position (sigma != 0) or propagation direction
uniform vec2 uPhase;         // exp(j w t) for the animation
uniform int uMode;           // 0 pressure, 1 level, 2 error, 3 aliasing frequency
uniform float uC;            // speed of sound
uniform float uF;            // frequency (the line in the aliasing map)
uniform vec3 uMid;           // background colour (middle of the pressure scale)
vec2 cmul(vec2 a, vec2 b) { return vec2(a.x * b.x - a.y * b.y, a.x * b.y + a.y * b.x); }
float j1x(float z) {         // 2 J1(z) / z, Abramowitz & Stegun 9.4.4 / 9.4.6
  z = abs(z);
  if (z <= 3.0) {
    float t = z * z / 9.0;
    return 1.0 + t * (-1.1249997 + t * (0.42187146 + t * (-0.07908578 + t * (0.00886638 + t * (-0.00063522 + t * 0.00002218)))));
  }
  float u = 3.0 / z;
  float f1 = 0.79788456 + u * (0.00000156 + u * (0.01659667 + u * (0.00017105 + u * (-0.00249511 + u * (0.00113653 - u * 0.00020033)))));
  float th = z - 2.35619449 + u * (0.12499612 + u * (0.0000565 + u * (-0.00637879 + u * (0.00074348 + u * (0.00079824 - u * 0.00029166)))));
  return 2.0 * f1 * cos(th) / (z * sqrt(z));
}
float directivity(float ka, float c) {
  if (uDir == 2) return 0.5 * (1.0 + c);
  float d = j1x(ka * sqrt(max(1.0 - c * c, 0.0)));
  if (c < 0.0) d *= 1.0 + (-c) * (1.0 / (1.0 + ka * ka) - 1.0);
  return d;
}
vec3 seq(float t) {          // perceptual sequential map (viridis-like)
  t = clamp(t, 0.0, 1.0);
  const vec3 c0 = vec3(0.2777, 0.0054, 0.3341), c1 = vec3(0.1051, 1.4046, 1.3846), c2 = vec3(-0.3309, 0.2148, 0.0951),
    c3 = vec3(-4.6342, -5.7991, -19.3324), c4 = vec3(6.2283, 14.1799, 56.6906), c5 = vec3(4.7764, -13.7451, -65.353),
    c6 = vec3(-5.4355, 4.6459, 26.3124);
  return c0 + t * (c1 + t * (c2 + t * (c3 + t * (c4 + t * (c5 + t * c6)))));
}
void main() {
  vec3 x = uOrg + mix(uRect.x, uRect.y, vUV.x) * uU + mix(uRect.z, uRect.w, vUV.y) * uV;
  if (uCam == 1) {
    // screen (u, v) = (x cos a + y sin a, z cos e + (-x sin a + y cos a) sin e): solve for x, y on the plane z = uOrg.z
    float u = mix(uRect.x, uRect.y, vUV.x), v = mix(uRect.z, uRect.w, vUV.y);
    float yp = (v - uOrg.z * uCamA.z) / uCamA.w;
    x = vec3(u * uCamA.x - yp * uCamA.y, u * uCamA.y + yp * uCamA.x, uOrg.z);
    if (x.x < uFloor.x || x.x > uFloor.y || x.y < uFloor.z || x.y > uFloor.w) discard;
  }
  if (uMode == 3) {
    // aliasing frequency, the same formula as aliasingFrequency() (wfsmodel.aliasing_frequency): per pixel
    // the minimum of c / (dx |<kS - kG, t>|) over the active speakers; row 3 of the texture holds kS (xy)
    // and dx (0 = inactive).  Horizontal model: only x.xy is used, so it means something in the xy slice.
    // Colour: log scale 100 Hz (dark) .. 20 kHz (bright); white line: f_al = the chosen frequency, i.e.
    // the border of the aliased region at that frequency (fwidth keeps the line about 2 pixels wide); the
    // region itself is hatched.
    float fal = 1e9;
    for (int i = 0; i < uN; i++) {
      vec4 q = texelFetch(uSpk, ivec2(i, 3), 0);
      if (q.z <= 0.0) continue;
      vec2 s = texelFetch(uSpk, ivec2(i, 0), 0).xy, n = texelFetch(uSpk, ivec2(i, 2), 0).xy;
      vec2 d = x.xy - s;
      float l = length(d), ln = length(n);
      if (l < 1e-6 || ln < 1e-6) continue;
      vec2 t = vec2(-n.y, n.x) / ln;
      float den = abs(dot(q.xy - d / l, t)) * q.z;
      if (den > 1e-9) fal = min(fal, uC / den);
    }
    float lf = log(fal), w = max(fwidth(lf), 1e-4);
    vec3 col = seq(log(fal / 100.0) / log(200.0));
    // the aliased region (f_al < the chosen frequency): diagonal white hatching, 2 of every 8 pixels, in screen
    // space so it keeps its width when zooming
    if (fal < uF && mod(gl_FragCoord.x + gl_FragCoord.y, 8.0) < 2.0) col = mix(col, vec3(1.0), 0.55);
    if (abs(lf - log(uF)) < 1.2 * w) col = vec3(1.0);
    outColor = vec4(col, 1.0);
    return;
  }
  // the field of each source: the loop over the speakers is outside, so a speaker's position, directivity and
  // propagation are computed once for all sources
  vec2 ps[MAXS];
  for (int k = 0; k < MAXS; k++) ps[k] = vec2(0.0);
  for (int i = 0; i < uN; i++) {
    vec3 s = texelFetch(uSpk, ivec2(i, 0), 0).xyz;
    float r = max(distance(x, s), 1e-3);
    float ph = -uK * r;
    float D = 1.0;
    vec4 nq = texelFetch(uSpk, ivec2(i, 2), 0);
    if (nq.w > 0.5) D = (nq.w - 1.0) + (2.0 - nq.w) * dot(x - s, nq.xyz) / r;   // a sub: a + (1 - a) cos, a = w - 1
    else if (uDir != 0) D = directivity(uK * uA, dot(x - s, nq.xyz) / r);
    vec2 g = D * vec2(cos(ph), sin(ph)) / r;
    for (int k = 0; k < MAXS; k++) {
      if (k >= uS) break;
      ps[k] += cmul(texelFetch(uSpk, ivec2(i, k == 0 ? 1 : 3 + k), 0).xy, g);
    }
  }
  // sum over the sources of the normalised fields (pc: complex sum, pw: power sum) and of the errors against
  // the fitted wanted fields (ec, ew)
  vec2 pc = vec2(0.0), ec = vec2(0.0);
  float pw = 0.0, ew = 0.0;
  for (int k = 0; k < MAXS; k++) {
    if (k >= uS) break;
    vec2 pn = cmul(ps[k], uNorm);
    pc += pn;
    pw += dot(pn, pn);
    if (uMode == 2) {
      vec4 id = uIdealS[k];
      vec2 q;
      if (id.x == 0.0) { float ph = -uK * dot(id.yzw, x); q = vec2(cos(ph), sin(ph)); }
      else { float r = max(distance(x, id.yzw), 1e-3), ph = -uK * r; q = vec2(cos(ph), sin(ph)) / r; }
      vec2 es = pn - cmul(q, uAlpha[k]);
      ec += es;
      ew += dot(es, es);
    }
  }
  vec3 col;
  if (uMode == 0) {
    float v = clamp(dot(pc, uPhase) / 1.5, -1.0, 1.0);   // Re(p exp(jwt)), +-1.5 x the RMS over the area (coherent sum)
    vec3 pos = vec3(0.80, 0.16, 0.13), neg = vec3(0.13, 0.38, 0.80);
    col = mix(uMid, v > 0.0 ? pos : neg, pow(abs(v), 0.8));
  } else if (uMode == 1) {
    float amp = uSum == 1 ? sqrt(pw) : length(pc);
    float db = 20.0 * log(max(amp, 1e-6)) / log(10.0);   // -30 .. +10 dB re the RMS over the area
    col = seq((db + 30.0) / 40.0);
  } else {
    float amp = uSum == 1 ? sqrt(ew) : length(ec);
    float db = 20.0 * log(max(amp, 1e-6)) / log(10.0);   // -40 .. 0 dB
    col = seq((db + 40.0) / 40.0);
  }
  outColor = vec4(col, 1.0);
}`;

  // Normalisation of the shown field.  Normalising at the single point ref made the picture jump when the
  // source moves: ref may sit in an interference dip (above the aliasing frequency, or behind a focus), and the
  // 2.5D level falls off from the array, so the same |p(ref)| = 1 means a different level everywhere else
  // (modules8: the RMS over the listening area is 1.6 .. 7.4 dB above |p(ref)|, depending on the source).
  // Instead:
  // * the field is scaled so that its RMS over the listening area is 1 (points inside the hull, at the height
  //   of ref, on a grid of ~20 x 20; without a hull: ref alone), its phase so that it is real at ref (only
  //   matters for the still picture);
  // * the wanted field q is fitted to it over the same points: alpha = sum(p conj(q)) / sum(|q|^2), the
  //   least-squares complex factor, so the error |p - alpha q| does not depend on one point either.
  function areaPoints(S) {
    if (S._areaPts) return S._areaPts;
    const pts = [];
    if (S.planes.length) {
      const xs = S.spk.map((s) => s.pos[0]), ys = S.spk.map((s) => s.pos[1]);
      const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
      const st = Math.max(x1 - x0, y1 - y0, 0.1) / 20;
      for (let y = y0 + st / 2; y < y1; y += st)
        for (let x = x0 + st / 2; x < x1; x += st) {
          const q = [x, y, S.ref[2]];
          if (hullDistance(S, q) > 0) pts.push(q);
        }
    }
    if (!pts.length) pts.push(S.ref.slice());
    return (S._areaPts = pts);
  }
  // One source: the complex factor `norm` that scales the field to RMS 1 over the area and real at ref, and the
  // fitted factor `inorm` of the wanted field.  (normalisationMulti below is the same for several sources.)
  function normalisation(S, params, f, coef, dir) {
    const pts = areaPoints(S);
    let e = 0, pq = [0, 0], qq = 0;
    const P = pts.map((x) => field(S, params, x, f, coef, dir));
    P.forEach((v) => { e += v[0] * v[0] + v[1] * v[1]; });
    const rms = Math.sqrt(e / pts.length) || 1e-30;
    const pr = field(S, params, S.ref, f, coef, dir), ar = Math.hypot(pr[0], pr[1]);
    const norm = ar > 1e-30 ? [pr[0] / ar / rms, -pr[1] / ar / rms] : [1 / rms, 0]; // conj(phase) / rms
    pts.forEach((x, i) => {
      const p = cmulj(P[i], norm), q = ideal(S, params, x, f);
      pq = [pq[0] + p[0] * q[0] + p[1] * q[1], pq[1] + p[1] * q[0] - p[0] * q[1]]; // p conj(q)
      qq += q[0] * q[0] + q[1] * q[1];
    });
    return { norm, inorm: [pq[0] / (qq || 1e-30), pq[1] / (qq || 1e-30)] };
  }
  const cmulj = (a, b) => [a[0] * b[0] - a[1] * b[1], a[0] * b[1] + a[1] * b[0]];

  // The same for several sources (srcs: their parameter lists, coefs: their coefficients).  sum 0: coherent, the
  // sources add as complex pressures: one norm (as above, for the sum), one fitted factor for the sum of the wanted
  // fields.  sum 1: incoherent (independent signals), the powers add: a real norm (RMS of sqrt(sum |p_s|^2) over
  // the area is 1) and one fitted factor per source.  Returns {norm, alpha: per source}.
  function normalisationMulti(S, srcs, f, coefs, dir, sum) {
    const pts = areaPoints(S), N = srcs.length;
    const P = srcs.map((p, s) => pts.map((x) => field(S, p, x, f, coefs[s], dir)));
    const Q = srcs.map((p) => pts.map((x) => ideal(S, p, x, f)));
    const cadd = (a, b) => [a[0] + b[0], a[1] + b[1]];
    let norm;
    if (sum === 1) {
      let e = 0;
      P.forEach((Ps) => Ps.forEach((v) => { e += v[0] * v[0] + v[1] * v[1]; }));
      norm = [1 / (Math.sqrt(e / pts.length) || 1e-30), 0];
    } else {
      const tot = pts.map((_, i) => P.reduce((a, Ps) => cadd(a, Ps[i]), [0, 0]));
      let e = 0;
      tot.forEach((v) => { e += v[0] * v[0] + v[1] * v[1]; });
      const rms = Math.sqrt(e / pts.length) || 1e-30;
      const pr = srcs.reduce((a, p, s) => cadd(a, field(S, p, S.ref, f, coefs[s], dir)), [0, 0]), ar = Math.hypot(pr[0], pr[1]);
      norm = ar > 1e-30 ? [pr[0] / ar / rms, -pr[1] / ar / rms] : [1 / rms, 0]; // conj(phase) / rms
    }
    const fit = (Pn, Qn) => { // least-squares complex factor: sum(p conj(q)) / sum(|q|^2)
      let pq = [0, 0], qq = 0;
      Pn.forEach((p, i) => {
        const q = Qn[i];
        pq = [pq[0] + p[0] * q[0] + p[1] * q[1], pq[1] + p[1] * q[0] - p[0] * q[1]];
        qq += q[0] * q[0] + q[1] * q[1];
      });
      return [pq[0] / (qq || 1e-30), pq[1] / (qq || 1e-30)];
    };
    let alpha;
    if (sum === 1) alpha = P.map((Ps, s) => fit(Ps.map((v) => cmulj(v, norm)), Q[s]));
    else {
      const a = fit(pts.map((_, i) => cmulj(P.reduce((t, Ps) => cadd(t, Ps[i]), [0, 0]), norm)),
        pts.map((_, i) => Q.reduce((t, Qs) => cadd(t, Qs[i]), [0, 0])));
      alpha = srcs.map(() => a);
    }
    return { norm, alpha };
  }

  // The renderer of one canvas: one fragment shader that sums, for every pixel, the speakers' contributions (per
  // source) from the texture that set() fills, and colours the result (pressure / level / error / aliasing).
  // WebGL2 with float textures is required; the constructor throws if it is missing.
  function Renderer(canvas) {
    const gl = canvas.getContext("webgl2", { antialias: false, preserveDrawingBuffer: true });
    if (!gl) throw new Error("WebGL2 is not available");
    // compile one shader (the error log becomes the exception, so the viewer can show why there is no field)
    const sh = (type, src) => {
      const s = gl.createShader(type);
      gl.shaderSource(s, src); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
      return s;
    };
    const prog = gl.createProgram();
    gl.attachShader(prog, sh(gl.VERTEX_SHADER, VS)); gl.attachShader(prog, sh(gl.FRAGMENT_SHADER, FS));
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(prog));
    gl.useProgram(prog);
    const buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
    const loc = gl.getAttribLocation(prog, "aPos");
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
    const tex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, tex);
    for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, k, gl.NEAREST);
    const U = {};
    for (const n of ["uSpk", "uN", "uRect", "uCam", "uCamA", "uFloor", "uOrg", "uU", "uV", "uDir", "uA", "uK", "uNorm", "uS", "uSum", "uPhase", "uMode", "uMid", "uC", "uF"])
      U[n] = gl.getUniformLocation(prog, n);
    for (const n of ["uAlpha", "uIdealS"]) U[n] = gl.getUniformLocation(prog, n + "[0]");
    gl.uniform1i(U.uSpk, 0);
    let ctx = null;

    // o: {S, params, f, rect: [u0, u1, v0, v1], slice: slice(plane, offset), dir: {mode, a}, mode: 0..3,
    //     mid: [r, g, b], ss: sweet spot or null, hy: hybrid or null,
    //     srcs: the sources that sound (parameter lists, at most MAXS; default [params]), sum: 0 coherent / 1 incoherent}
    // The aliasing map (mode 3) and the pressure (mode 0: the instantaneous value only makes sense for a coherent
    // sum) are drawn that way whatever is asked for.
    const MAXS = 16;
    function set(o) {
      const S = o.S, n = S.spk.length;
      let srcs = (o.srcs && o.srcs.length ? o.srcs : [o.params]).slice(0, MAXS);
      if (o.mode === 3) srcs = srcs.slice(0, 1);
      const sum = o.mode === 0 ? 0 : o.sum || 0;
      const coefs = srcs.map((p) => coefficients(S, p, o.f, Float32Array, o.ss, o.hy)), coef = coefs[0];
      const data = new Float32Array(n * 4 * (3 + srcs.length));
      data.set(coef, 0);
      for (let k = 1; k < srcs.length; k++) data.set(coefs[k].subarray(4 * n, 8 * n), 16 * n + 4 * n * (k - 1)); // their coefficient rows
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA32F, n, 3 + srcs.length, 0, gl.RGBA, gl.FLOAT, data);
      const dir = o.dir || { mode: 0, a: 0 };
      const nm = normalisationMulti(S, srcs, o.f, coefs, dir, sum);
      ctx = Object.assign({}, o, { dir, coef, srcs, coefs, sum, ssA: aliasSpot(o.ss, o.hy, o.f), k: (TWO_PI * o.f) / S.c }, nm);
      gl.uniform1i(U.uS, srcs.length);
      gl.uniform1i(U.uSum, sum);
      const ia = new Float32Array(4 * MAXS), al = new Float32Array(2 * MAXS);
      srcs.forEach((p, k) => { ia.set(p.slice(0, 4), 4 * k); al.set(nm.alpha[k], 2 * k); });
      gl.uniform4fv(U.uIdealS, ia);
      gl.uniform2fv(U.uAlpha, al);
      gl.uniform1i(U.uN, n);
      gl.uniform4f(U.uRect, ...o.rect);
      // o.cam: {az, el [degrees], floor: [x0, x1, y0, y1]}: draw the plane of the slice seen by the orbit camera
      // (only the xy slice; orthographic, the same projection as the viewer's orbitMap)
      const cm = o.cam, ra = cm ? (cm.az * Math.PI) / 180 : 0, re = cm ? (cm.el * Math.PI) / 180 : 0;
      gl.uniform1i(U.uCam, cm ? 1 : 0);
      gl.uniform4f(U.uCamA, Math.cos(ra), Math.sin(ra), Math.cos(re), Math.sin(re));
      gl.uniform4f(U.uFloor, ...(cm ? cm.floor : [0, 0, 0, 0]));
      gl.uniform3f(U.uOrg, ...o.slice.origin);
      gl.uniform3f(U.uU, ...o.slice.U);
      gl.uniform3f(U.uV, ...o.slice.V);
      gl.uniform1i(U.uDir, dir.mode);
      gl.uniform1f(U.uA, dir.a);
      gl.uniform1f(U.uK, ctx.k);
      gl.uniform2f(U.uNorm, ...ctx.norm);
      gl.uniform1i(U.uMode, o.mode);
      gl.uniform3f(U.uMid, ...o.mid);
      gl.uniform1f(U.uC, S.c);
      gl.uniform1f(U.uF, o.f);
    }
    // phase: w t of the animation (pressure mode)
    function draw(phase = 0) {
      if (!ctx) return;
      gl.viewport(0, 0, canvas.width, canvas.height);
      gl.uniform2f(U.uPhase, Math.cos(phase), -Math.sin(phase));
      gl.clearColor(0, 0, 0, 0);
      gl.clear(gl.COLOR_BUFFER_BIT);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    }
    // level re the area RMS [dB] and error re the fitted wanted field [dB] at x (CPU, for the readout)
    function probe(x) {
      if (!ctx) return null;
      let pc = [0, 0], ec = [0, 0], pw = 0, ew = 0;
      ctx.srcs.forEach((p, s) => {
        const pn = cmulj(field(ctx.S, p, x, ctx.f, ctx.coefs[s], ctx.dir), ctx.norm), q = cmulj(ideal(ctx.S, p, x, ctx.f), ctx.alpha[s]);
        const es = [pn[0] - q[0], pn[1] - q[1]];
        pc = [pc[0] + pn[0], pc[1] + pn[1]]; ec = [ec[0] + es[0], ec[1] + es[1]];
        pw += pn[0] * pn[0] + pn[1] * pn[1]; ew += es[0] * es[0] + es[1] * es[1];
      });
      const db = (a) => 20 * Math.log10(Math.max(a, 1e-6));
      const inc = ctx.sum === 1;
      return { level: db(inc ? Math.sqrt(pw) : Math.hypot(...pc)), error: db(inc ? Math.sqrt(ew) : Math.hypot(...ec)),
        fal: aliasingFrequency(ctx.S, ctx.params, x, ctx.ssA) };
    }
    return { set, draw, probe };
  }

  // the sequential colour map of the level / error / aliasing views (the polynomial of seq() in the shader): t in 0..1 -> [r, g, b]
  function seqColor(t) {
    t = Math.min(Math.max(t, 0), 1);
    const c = [[0.2777, 0.0054, 0.3341], [0.1051, 1.4046, 1.3846], [-0.3309, 0.2148, 0.0951], [-4.6342, -5.7991, -19.3324],
      [6.2283, 14.1799, 56.6906], [4.7764, -13.7451, -65.353], [-5.4355, 4.6459, 26.3124]];
    return [0, 1, 2].map((k) => Math.min(Math.max(c[0][k] + t * (c[1][k] + t * (c[2][k] + t * (c[3][k] + t * (c[4][k] + t * (c[5][k] + t * c[6][k]))))), 0), 1));
  }

  const api = { facingVector, seqColor, TYPE_AUTO, TYPE_POINT, TYPE_FOCUS, TYPE_PLANE, DIR_MONO, DIR_PISTON, DIR_CARDIOID, SLICES, slice, j1x, directivity, source, speakers, sourceParams, tap, propagation, sweetWindow, gains, activeMask, aliasingFrequency, hybridBands, vbapGains, aliasSpot, bandWindow, prefilterSections, crossoverSections, biquadResponse, bandFactors, coefficients, field, ideal, areaPoints, normalisation, normalisationMulti, Renderer };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.WFSField = api;
})(this);
