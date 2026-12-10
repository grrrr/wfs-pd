#!/usr/bin/env node
// Checks the JS port of the driving functions (wfsfield.js) against tools/wfsmodel.py:
// taps of point, focused, plane and auto sources, and the synthesised field at a few points; the sweet-spot
// window, the aliasing frequency (ray model) with and without the sweet spot, and the field with it; with
// subwoofers (setups/modules8sub.json) the sub taps and the field with crossover and prefilter per band.
//   node tools/viewer/fieldtest.js [setups/*.json]     (python: $PY, default python3)
"use strict";
const fs = require("fs");
const path = require("path");
const { execFileSync } = require("child_process");
const G = require("./wfsgeom.js");
const F = require("./wfsfield.js");

const root = path.join(__dirname, "..", "..");
const dir = path.join(root, "setups");
const files = process.argv.length > 2 ? process.argv.slice(2)
  : fs.readdirSync(dir).filter((f) => f.endsWith(".json")).map((f) => path.join(dir, f));
const SOURCES = [
  { pos: [0.3, 5, 0], type: 1 }, { pos: [0.4, 0.8, 0], type: 2, focuswidth: 120 },
  { pos: [-3, 2, 0.5], type: 3 }, { pos: [-0.5, 1.2, 0], type: 0 }, { pos: [6, -1, 1], type: 0, gainDb: -3 },
];
const POINTS = [[0, 0, 0], [0.5, 1, 0], [-1, -0.5, 0.2]];
const FREQ = [200, 900, 80]; // 80 Hz: below the crossover of the sub setups
const SWEET = { centre: [0.1, -0.2, 0], radius: 0.4, margin: 0.3 };
const HYB = { freq: 1500, centre: [0.1, -0.2, 0], radius: 0.25, margin: 0.3 }; // the hybrid's area; at HFREQ (crossover 1500 Hz)
const HFREQ = [900, 2500, 6000];

// the reference values, from wfsmodel.py (pf = 0: the field without the prefilter)
const py = `
import json, sys
sys.path.insert(0, ${JSON.stringify(path.join(root, "tools"))})
import wfsgen, wfsmodel as M
req = json.load(sys.stdin)
out = []
for f in req["files"]:
    S = wfsgen.build_setup(json.load(open(f)))
    # without subs the viewer leaves the prefilter out (one factor for all); with subs it filters per band
    g, spks = M.from_setup(S, **({} if S["xover"] else dict(pf=0, flo=100.0)))
    ss = M.SweetSpot(tuple(req["sweet"]["centre"]), req["sweet"]["radius"], req["sweet"]["margin"])
    res = []
    for s in req["sources"]:
        src = M.Source(pos=tuple(s["pos"]), type=s["type"], gain_db=s.get("gainDb", 0.0), focuswidth=s.get("focuswidth", 180.0))
        p = M.source_params(g, src)
        fld = [[[v.real, v.imag] for v in (M.field(g, spks, p, x, fr) for x in req["points"])]
               for fr in req["freq"]]
        al = [[M.aliasing_frequency(g, spks, p, x, q) for x in req["points"]] for q in (None, ss)]
        fss = [[v.real, v.imag] for v in (M.field(g, spks, p, x, req["freq"][0], ss=ss) for x in req["points"])]
        # the hybrid with the setup's own prefilter (the VBAP gains are divided by it); the viewer leaves the prefilter
        # out unless there are subs, so without subs it is divided out here
        gp, spp = M.from_setup(S)
        def noh(fr):
            return 1.0 if S["xover"] else M.biquad_response(M.prefilter_sections(gp.pf, gp.flo, gp.fhi, 48000.0), fr, 48000.0)
        sp_ = M.SweetSpot(tuple(req["hy"]["centre"]), req["hy"]["radius"], req["hy"]["margin"])
        def hyb(mode, q=None):
            h = M.Hybrid(req["hy"]["freq"], sp_, mode)
            return [[[(v / noh(fr)).real, (v / noh(fr)).imag] for v in (M.field(gp, spp, p, x, fr, ss=q, hy=h) for x in req["points"])] for fr in req["hfreq"]]
        fhy, fhs, fhv, fhvs = hyb("window"), hyb("window", ss), hyb("vbap"), hyb("vbap", ss)
        res.append({"params": p, "taps": [M.tap(p, sp) for sp in spks], "field": fld,
                    "win": [M.sweet_window(p, sp, ss) for sp in spks],
                    "alias": [[v if v != float("inf") else 1e300 for v in r] for r in al] if not g.dim else None,
                    "fss": fss, "fhy": fhy, "fhs": fhs, "fhv": fhv, "fhvs": fhvs})
    out.append(res)
json.dump(out, sys.stdout)
`;
const ref = JSON.parse(execFileSync(process.env.PY || "python3", ["-c", py],
  { input: JSON.stringify({ files, sources: SOURCES, points: POINTS, freq: FREQ, sweet: SWEET, hy: HYB, hfreq: HFREQ }), maxBuffer: 1 << 28 }).toString());

const rel = (a, b, scale) => Math.abs(a - b) / Math.max(scale, 1e-12);
let fail = 0;
files.forEach((f, fi) => {
  const S = G.buildSetup(JSON.parse(fs.readFileSync(f, "utf8")));
  const sp = F.speakers(S), bad = [];
  SOURCES.forEach((so, k) => {
    const R = ref[fi][k], p = F.sourceParams(S, F.source(JSON.parse(JSON.stringify(so))));
    p.forEach((v, j) => { if (rel(v, R.params[j], Math.max(1, Math.abs(R.params[j]))) > 1e-9) bad.push(`src ${k} param ${j}: ${v} vs ${R.params[j]}`); });
    const gmax = Math.max(...R.taps.map((t) => Math.abs(t[1])), 1e-12);
    sp.forEach((s, i) => {
      const [d, g] = F.tap(p, s), [dr, gr] = R.taps[i];
      if (Math.abs(d - dr) > 1e-9 || rel(g, gr, gmax) > 1e-9) bad.push(`src ${k} spk ${i}: ${d} ${g} vs ${dr} ${gr}`);
    });
    // sweet spot and aliasing (python's inf comes as 1e300; NaN in 3D is skipped there: alias = null)
    sp.forEach((s, i) => {
      const w = F.sweetWindow(p, s, SWEET);
      if (Math.abs(w - R.win[i]) > 1e-9) bad.push(`src ${k} spk ${i}: sweet window ${w} vs ${R.win[i]}`);
    });
    if (R.alias) [null, SWEET].forEach((q, m) => POINTS.forEach((x, j) => {
      const a = F.aliasingFrequency(S, p, x, q), b = R.alias[m][j];
      if (!(b >= 1e299 ? a === Infinity : rel(a, b, b) < 1e-9)) bad.push(`src ${k} aliasing ${m ? "sweet" : "all"} at ${x}: ${a} vs ${b}`);
    }));
    {
      const pm = Math.max(...R.fss.map((v) => Math.hypot(...v)), 1e-12);
      POINTS.forEach((x, j) => {
        const v = F.field(S, p, x, FREQ[0], null, null, SWEET), w = R.fss[j];
        if (Math.hypot(v[0] - w[0], v[1] - w[1]) / pm > 1e-6) bad.push(`src ${k} sweet field at ${x}: ${v} vs ${w}`);
      });
    }
    // the hybrid (and with a sweet spot): the viewer's field with LP / HP weights against wfsmodel.field
    // (the VBAP mode too, at HFREQ; 3D setups fall back to the window)
    HFREQ.forEach((fr, m) => [["fhy", null, null], ["fhs", SWEET, null], ["fhv", null, "vbap"], ["fhvs", SWEET, "vbap"]].forEach(([key, q, mode]) => {
      const pm = Math.max(...R[key][m].map((v) => Math.hypot(...v)), 1e-12);
      POINTS.forEach((x, j) => {
        const v = F.field(S, p, x, fr, null, null, q, mode ? Object.assign({ mode }, HYB) : HYB), w = R[key][m][j];
        if (Math.hypot(v[0] - w[0], v[1] - w[1]) / pm > 1e-6) bad.push(`src ${k} hybrid ${key} field ${fr} Hz at ${x}: ${v} vs ${w}`);
      });
    }));
    FREQ.forEach((fr, m) => {
      const pm = Math.max(...R.field[m].map((v) => Math.hypot(...v)), 1e-12);
      POINTS.forEach((x, j) => {
        const v = F.field(S, p, x, fr), w = R.field[m][j];
        if (Math.hypot(v[0] - w[0], v[1] - w[1]) / pm > 1e-6) bad.push(`src ${k} field ${fr} Hz at ${x}: ${v} vs ${w}`);
      });
    });
  });
  // the viewer's normalisation: RMS 1 over the listening area, real at ref; the fitted wanted field leaves a
  // residual no larger than the field itself (alpha = 0 would give exactly that)
  SOURCES.forEach((so, k) => {
    const p = F.sourceParams(S, F.source(JSON.parse(JSON.stringify(so)))), fr = FREQ[0];
    const coef = F.coefficients(S, p, fr, Float64Array, null), dir = { mode: 0, a: 0 };
    const { norm, inorm } = F.normalisation(S, p, fr, coef, dir), pts = F.areaPoints(S);
    const mul = (a, b) => [a[0] * b[0] - a[1] * b[1], a[0] * b[1] + a[1] * b[0]];
    let e = 0, r = 0;
    pts.forEach((x) => {
      const v = mul(F.field(S, p, x, fr, coef, dir), norm), q = mul(F.ideal(S, p, x, fr), inorm);
      e += v[0] ** 2 + v[1] ** 2; r += (v[0] - q[0]) ** 2 + (v[1] - q[1]) ** 2;
    });
    const pr = mul(F.field(S, p, S.ref, fr, coef, dir), norm);
    if (e === 0) return; // no speaker plays for this source (silent field): nothing to normalise
    if (Math.abs(Math.sqrt(e / pts.length) - 1) > 1e-9) bad.push(`src ${k}: area RMS ${Math.sqrt(e / pts.length)}`);
    if (pts.length > 1 && Math.abs(pr[1]) > 1e-9 * Math.hypot(...pr)) bad.push(`src ${k}: not real at ref: ${pr}`);
    if (r > e * (1 + 1e-9)) bad.push(`src ${k}: fitted error ${r} above the field ${e}`);
  });
  // several sources (the viewer's "sources" menu): one source is the old normalisation; coherent sum: RMS 1 of the
  // summed field, real at ref; incoherent: a real norm with RMS 1 of sqrt(sum |p_s|^2); each case has fitted factors
  {
    const mk = (so) => F.sourceParams(S, F.source(JSON.parse(JSON.stringify(so)))), fr = FREQ[0], dir = { mode: 0, a: 0 };
    const mul = (a, b) => [a[0] * b[0] - a[1] * b[1], a[0] * b[1] + a[1] * b[0]];
    const srcs = [mk(SOURCES[0]), mk(SOURCES[1]), mk(SOURCES[3])];
    const coefs = srcs.map((p) => F.coefficients(S, p, fr, Float64Array, null)), pts = F.areaPoints(S);
    const one = F.normalisation(S, srcs[0], fr, coefs[0], dir), multi1 = F.normalisationMulti(S, [srcs[0]], fr, [coefs[0]], dir, 0);
    const d = Math.hypot(one.norm[0] - multi1.norm[0], one.norm[1] - multi1.norm[1], one.inorm[0] - multi1.alpha[0][0], one.inorm[1] - multi1.alpha[0][1]);
    if (d > 1e-12) bad.push(`one source through normalisationMulti differs by ${d}`);
    for (const sum of [0, 1]) {
      const nm = F.normalisationMulti(S, srcs, fr, coefs, dir, sum);
      let e = 0;
      pts.forEach((x) => {
        const v = srcs.map((p, k) => mul(F.field(S, p, x, fr, coefs[k], dir), nm.norm));
        e += sum ? v.reduce((t, c) => t + c[0] * c[0] + c[1] * c[1], 0)
          : Math.pow(v.reduce((t, c) => t + c[0], 0), 2) + Math.pow(v.reduce((t, c) => t + c[1], 0), 2);
      });
      if (Math.abs(Math.sqrt(e / pts.length) - 1) > 1e-9) bad.push(`sum ${sum}: area RMS ${Math.sqrt(e / pts.length)}`);
      if (sum && nm.norm[1] !== 0) bad.push("incoherent norm is not real");
      if (!sum) {
        const pr = mul(srcs.reduce((t, p, k) => { const v = F.field(S, p, S.ref, fr, coefs[k], dir); return [t[0] + v[0], t[1] + v[1]]; }, [0, 0]), nm.norm);
        if (pts.length > 1 && Math.abs(pr[1]) > 1e-9 * Math.hypot(...pr)) bad.push(`coherent sum not real at ref: ${pr}`);
      }
    }
  }
  console.log(`${bad.length ? "FAIL" : "ok  "} ${path.basename(f)} (${SOURCES.length} sources, ${sp.length} speakers)`);
  if (bad.length) { fail++; console.log("  " + bad.slice(0, 5).join("\n  ")); }
});
// the filters: prefilter and crossover responses against wfsmodel.py
{
  const fr = [30, 120, 700, 3000];
  const want = JSON.parse(execFileSync(process.env.PY || "python3", ["-c", `
import json, sys
sys.path.insert(0, ${JSON.stringify(path.join(root, "tools"))})
import wfsmodel as M
out = []
for f in ${JSON.stringify(fr)}:
    r = [M.biquad_response(M.prefilter_sections(1, 100.0, 1559.1, 48000.0), f, 48000.0),
         M.biquad_response(M.crossover_sections(120.0, 48000.0, False), f, 48000.0),
         M.biquad_response(M.crossover_sections(120.0, 48000.0, True), f, 48000.0)]
    out.append([[v.real, v.imag] for v in r])
json.dump(out, sys.stdout)`]).toString());
  const bad = [];
  fr.forEach((f, k) => {
    const got = [F.biquadResponse(F.prefilterSections(1, 100, 1559.1, 48000), f, 48000),
      F.biquadResponse(F.crossoverSections(120, 48000, false), f, 48000), F.biquadResponse(F.crossoverSections(120, 48000, true), f, 48000)];
    got.forEach((v, j) => { if (Math.hypot(v[0] - want[k][j][0], v[1] - want[k][j][1]) > 1e-9) bad.push(`filter ${j} at ${f} Hz: ${v} vs ${want[k][j]}`); });
  });
  console.log(`${bad.length ? "FAIL" : "ok  "} prefilter and crossover`);
  if (bad.length) { fail++; console.log("  " + bad.join("\n  ")); }
}
// directivity (a viewer extra, not in wfsmodel.py): 2 J1(z) / z against its power series, and the field of
// the first setup against a direct sum with the series
{
  const J1 = (x) => { let t = x / 2, sum = 0; for (let m = 0; m < 60; m++) { sum += t; t *= -(x * x) / 4 / ((m + 1) * (m + 2)); } return sum; };
  let worst = 0; // (the power series loses precision for large z)
  for (let z = 0.001; z < 15; z += 0.0371) worst = Math.max(worst, Math.abs(F.j1x(z) - (2 * J1(z)) / z));
  const bad = [];
  if (worst > 2e-7) bad.push(`2 J1(z)/z: error ${worst}`);
  const D = F.directivity;
  if (Math.abs(D(1, 1.7, 1) - 1) > 1e-12 || Math.abs(D(2, 0, -1)) > 1e-12 || Math.abs(D(2, 0, 1) - 1) > 1e-12 || D(0, 3, -1) !== 1)
    bad.push("directivity on axis / behind");
  if (Math.abs(D(1, 2, 1e-9) - D(1, 2, -1e-9)) > 1e-6) bad.push("piston not continuous at 90 degrees");
  const S = G.buildSetup(JSON.parse(fs.readFileSync(files[0], "utf8"))), sp = F.speakers(S);
  const p = F.sourceParams(S, F.source({ pos: [0.3, 4, 0], type: 1 })), x = [0.4, 0.7, 0.1], fr = 700, a = 0.035;
  const k = (2 * Math.PI * fr) / S.c;
  let re = 0, im = 0;
  sp.forEach((s) => {
    const [d, g] = F.tap(p, s), ph = (-2 * Math.PI * fr * (d - S.d0)) / 1000;
    const dv = [x[0] - s.pos[0], x[1] - s.pos[1], x[2] - s.pos[2]], r = Math.hypot(...dv);
    const c = (dv[0] * s.n[0] + dv[1] * s.n[1] + dv[2] * s.n[2]) / r, ka = k * a;
    const dd = (2 * J1(ka * Math.sqrt(1 - c * c))) / (ka * Math.sqrt(1 - c * c)) * (c < 0 ? 1 + (-c) * (1 / (1 + ka * ka) - 1) : 1);
    const A = (g * dd) / (4 * Math.PI * r);
    re += A * Math.cos(ph - k * r); im += A * Math.sin(ph - k * r);
  });
  const got = F.field(S, p, x, fr, null, { mode: 1, a });
  if (Math.hypot(got[0] - re, got[1] - im) > 1e-6 * Math.max(Math.hypot(re, im), 1e-12)) bad.push(`piston field: ${got} vs ${re},${im}`);
  console.log(`${bad.length ? "FAIL" : "ok  "} directivity`);
  if (bad.length) { fail++; console.log("  " + bad.join("\n  ")); }
}
// the orbit camera: the shader's inverse (u, v) -> (x, y) on the plane z = z0 is that of the viewer's orbitMap
{
  const az = -30 * Math.PI / 180, el = 35 * Math.PI / 180, z0 = 0.4, p = [1.3, -0.7, z0];
  const u = p[0] * Math.cos(az) + p[1] * Math.sin(az), y = -p[0] * Math.sin(az) + p[1] * Math.cos(az), v = p[2] * Math.cos(el) + y * Math.sin(el);
  const yp = (v - z0 * Math.cos(el)) / Math.sin(el), x = [u * Math.cos(az) - yp * Math.sin(az), u * Math.sin(az) + yp * Math.cos(az)];
  const ok = Math.hypot(x[0] - p[0], x[1] - p[1]) < 1e-12;
  console.log(`${ok ? "ok  " : "FAIL"} camera ray onto the floor plane`);
  if (!ok) fail++;
}
process.exit(fail ? 1 : 0);
