#!/usr/bin/env node
// Checks the JS port (wfsgeom.js) against the .wfs.txt files that tools/wfsgen.py writes:
//   node tools/viewer/geomtest.js [examples/setups/*.json]
"use strict";
const fs = require("fs");
const path = require("path");
const G = require("./wfsgeom.js");

const dir = path.join(__dirname, "..", "..", "examples", "setups");
const files = process.argv.length > 2 ? process.argv.slice(2)
  : fs.readdirSync(dir).filter((f) => f.endsWith(".json")).map((f) => path.join(dir, f));
let fail = 0;
for (const f of files) {
  const S = G.buildSetup(JSON.parse(fs.readFileSync(f, "utf8")));
  const txt = path.join(path.dirname(f), `${S.name}.wfs.txt`);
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
process.exit(fail ? 1 : 0);
