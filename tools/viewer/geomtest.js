#!/usr/bin/env node
// Checks the JS port (wfsgeom.js) against the .wfs.txt files that tools/wfsgen.py writes; it runs
// wfsgen.py itself (into a temporary folder), the .wfs.txt are not in the repository:
//   node tools/viewer/geomtest.js [setups/*.json]     (python: $PY, default python3)
"use strict";
const fs = require("fs");
const os = require("os");
const path = require("path");
const { execFileSync } = require("child_process");
const G = require("./wfsgeom.js");

const wfsgen = path.join(__dirname, "..", "wfsgen.py");
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "wfsgeom-"));

const dir = path.join(__dirname, "..", "..", "setups");
const files = process.argv.length > 2 ? process.argv.slice(2)
  : fs.readdirSync(dir).filter((f) => f.endsWith(".json")).map((f) => path.join(dir, f));
// subwoofers with directivity, facing, explicit normals and a rear lobe towards ref (also in tests/setuptest.py)
if (process.argv.length <= 2) {
  const extra = path.join(tmp, "cov-subs.json");
  fs.writeFileSync(extra, JSON.stringify({"name": "cov-subs", "arrays": [
        {"type": "circle", "n": 24, "radius": 1.5},
        {"type": "points", "role": "sub", "directivity": "supercardioid", "facing": -45, "latency": 1.5, "gain": -2,
         "positions": [[2, 2, 0], [-2, 2, 0], [-2, -2, 0.3], [2, -2, 0]]},
        {"type": "points", "role": "sub", "directivity": 0.3, "positions": [[0, 2.5, 0], [0, -2.5, 0]],
         "normals": [[0, -1, 0], [0, -1, 0]]},
        {"type": "points", "role": "sub", "directivity": "cardioid", "positions": [[2.5, 0, 0]]}],
     "crossover": {"freq": 90}}));
  files.push(extra);
  // the hybrid: window mode, stacked rows (speakers at one angle), and a 3D setup (also in tests/setuptest.py)
  for (const [name, spec] of [["cov-hybrid", { name: "cov-hybrid", hybrid: { freq: 1800, radius: 0.3, mode: "window" }, arrays: [
    { type: "module_ring", count: 8, radius: 1.2, n: 8, spacing: 0.11, rows: [{ z: 0, shift: 0 }, { z: 0.1, shift: 0.055 }] }] }],
  ["cov-hybrid3d", { name: "cov-hybrid3d", dim: "3D", hybrid: true, arrays: [{ type: "sphere", n: 24, radius: 2.0, min_el: 0 }] }]]) {
    const f2 = path.join(tmp, `${name}.json`);
    fs.writeFileSync(f2, JSON.stringify(spec));
    files.push(f2);
  }
}
let fail = 0;
for (const f of files) {
  const S = G.buildSetup(JSON.parse(fs.readFileSync(f, "utf8")));
  execFileSync(process.env.PY || "python3", [wfsgen, "config", f, "-o", tmp], { stdio: ["ignore", "ignore", "inherit"] });
  const txt = path.join(tmp, `${S.name}.wfs.txt`);
  const want = fs.readFileSync(txt, "utf8").split(";\n").filter((l) => l && !l.startsWith("#"));
  const got = G.configMessages(S);
  const bad = [];
  for (let i = 0; i < Math.max(want.length, got.length); i++) {
    if (want[i] === got[i]) continue;
    // allow last-digit rounding differences
    const a = (want[i] || "").split(" "), b = (got[i] || "").split(" ");
    const close = a.length === b.length && a.every((x, k) => x === b[k] ||
      Math.abs(Number(x) - Number(b[k])) <= 2e-6 * Math.max(1, Math.abs(Number(x))));
    if (!close) bad.push(`  want: ${want[i]}\n  got:  ${got[i]}`);
  }
  console.log(`${bad.length ? "FAIL" : "ok  "} ${path.basename(f)} (${got.length} lines)`);
  if (bad.length) { fail++; console.log(bad.slice(0, 5).join("\n")); }
}
fs.rmSync(tmp, { recursive: true, force: true });
process.exit(fail ? 1 : 0);
