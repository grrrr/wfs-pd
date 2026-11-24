#!/usr/bin/env node
// Checks the JS port of the driving functions (wfsfield.js) against tools/wfsmodel.py:
// taps of point, focused, plane and auto sources, and the synthesised field at a few points.
//   node tools/viewer/fieldtest.js [examples/setups/*.json]     (python: $PY, default python3)
"use strict";
const fs = require("fs");
const path = require("path");
const { execFileSync } = require("child_process");
const G = require("./wfsgeom.js");
const F = require("./wfsfield.js");

const root = path.join(__dirname, "..", "..");
const dir = path.join(root, "examples", "setups");
const files = process.argv.length > 2 ? process.argv.slice(2)
  : fs.readdirSync(dir).filter((f) => f.endsWith(".json")).map((f) => path.join(dir, f));
const SOURCES = [
  { pos: [0.3, 5, 0], type: 1 }, { pos: [0.4, 0.8, 0], type: 2, focuswidth: 120 },
  { pos: [-3, 2, 0.5], type: 3 }, { pos: [-0.5, 1.2, 0], type: 0 }, { pos: [6, -1, 1], type: 0, gainDb: -3 },
];
const POINTS = [[0, 0, 0], [0.5, 1, 0], [-1, -0.5, 0.2]];
const FREQ = [200, 900];

// the reference values, from wfsmodel.py (pf = 0: the field without the prefilter)
const py = `
import json, sys
sys.path.insert(0, ${JSON.stringify(path.join(root, "tools"))})
import wfsgen, wfsmodel as M
req = json.load(sys.stdin)
out = []
for f in req["files"]:
    S = wfsgen.build_setup(json.load(open(f)))
    g = M.Globals(c=S["c"], ref=tuple(S["ref"]), dim=S["dim"], d0=S["d0"], rmin=S["rmin"], pf=0,
                  flo=100.0, hyst=S["hyst"], fsoft=S["fsoft"], hull=[(n[0], n[1], n[2], d) for n, d in S["planes"]])
    spks = [M.Speaker(*sp.pos, *wfsgen.unit(sp.normal), sp.weight * sp.taper * 10 ** (sp.gain_db / 20),
                      wfsgen.dist(sp.pos, S["ref"])) for sp in S["spk"]]
    res = []
    for s in req["sources"]:
        src = M.Source(pos=tuple(s["pos"]), type=s["type"], gain_db=s.get("gainDb", 0.0), focuswidth=s.get("focuswidth", 180.0))
        p = M.source_params(g, src)
        fld = [[[v.real, v.imag] for v in (M.field(g, spks, p, x, fr) for x in req["points"])]
               for fr in req["freq"]]
        res.append({"params": p, "taps": [M.tap(p, sp) for sp in spks], "field": fld})
    out.append(res)
json.dump(out, sys.stdout)
`;
const ref = JSON.parse(execFileSync(process.env.PY || "python3", ["-c", py],
  { input: JSON.stringify({ files, sources: SOURCES, points: POINTS, freq: FREQ }), maxBuffer: 1 << 28 }).toString());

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
    FREQ.forEach((fr, m) => {
      const pm = Math.max(...R.field[m].map((v) => Math.hypot(...v)), 1e-12);
      POINTS.forEach((x, j) => {
        const v = F.field(S, p, x, fr), w = R.field[m][j];
        if (Math.hypot(v[0] - w[0], v[1] - w[1]) / pm > 1e-6) bad.push(`src ${k} field ${fr} Hz at ${x}: ${v} vs ${w}`);
      });
    });
  });
  console.log(`${bad.length ? "FAIL" : "ok  "} ${path.basename(f)} (${SOURCES.length} sources, ${sp.length} speakers)`);
  if (bad.length) { fail++; console.log("  " + bad.slice(0, 5).join("\n  ")); }
});
process.exit(fail ? 1 : 0);
