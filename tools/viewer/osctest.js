#!/usr/bin/env node
// Checks tools/viewer/osc.js: known byte vectors from the OSC 1.0 spec, round trips, bundles.
//   node tools/viewer/osctest.js
"use strict";
const O = require("./osc.js");

const hex = (b) => Buffer.from(b).toString("hex");
const bad = [];
const eq = (name, a, b) => { if (JSON.stringify(a) !== JSON.stringify(b)) bad.push(`${name}: ${JSON.stringify(a)} vs ${JSON.stringify(b)}`); };

// the spec's example: "/oscillator/4/frequency" with the float 440.0
eq("spec vector", hex(O.encode("/oscillator/4/frequency", [440])),
  "2f6f7363696c6c61746f722f342f6672657175656e637900" + "2c660000" + "43dc0000");
// padding of an address that is a multiple of 4 minus 1, and strings
eq("padding", hex(O.encode("/abc", [])), "2f61626300000000" + "2c000000");
eq("round trip", O.decode(O.encode("/wfs/src/3/pos", [1, 3.5, -2, { i: 7 }, "hi", true, false])),
  [{ address: "/wfs/src/3/pos", args: [1, 3.5, -2, 7, "hi", true, false] }]);
// a bundle (time tag 1, two messages) as Pd's [oscformat] / SuperCollider would send it
const m1 = O.encode("/a", [1]), m2 = O.encode("/b", [{ i: 2 }]);
const bundle = Buffer.concat([Buffer.from("#bundle\0"), Buffer.from("0000000000000001", "hex"),
  Buffer.from([0, 0, 0, m1.length]), m1, Buffer.from([0, 0, 0, m2.length]), m2]);
eq("bundle", O.decode(new Uint8Array(bundle)), [{ address: "/a", args: [1] }, { address: "/b", args: [2] }]);
// garbage must throw, not hang
for (const g of [[0x2f, 0x61], [0x2f, 0x61, 0, 0, 0x2c, 0x78, 0, 0]]) {
  let threw = false;
  try { O.decode(new Uint8Array(g)); } catch (e) { threw = true; }
  if (!threw) bad.push("garbage accepted: " + g);
}
console.log(`${bad.length ? "FAIL" : "ok  "} osc`);
if (bad.length) console.log("  " + bad.join("\n  "));
process.exit(bad.length ? 1 : 0);
