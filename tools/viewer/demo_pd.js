#!/usr/bin/env node
// Stands in for a Pd patch to try the viewer link without Pd (doc/viewer-link.md): announces a setup, answers
// /wfs/hello with the sources' positions, moves the sources on circles and stops moving one the viewer has grabbed.
//   python3 tools/viewer/bridge.py   (other terminal, defaults)   then   node tools/viewer/demo_pd.js [setups/modules8.json] [nsrc]
//   open http://127.0.0.1:8080/?link
"use strict";
const dgram = require("dgram");
const O = require("./osc.js");

const [setup = "setups/modules8.json", n = "3"] = process.argv.slice(2);
const [TO_BRIDGE, FROM_BRIDGE] = [9001, 9000]; // the bridge's defaults
const tx = dgram.createSocket("udp4"), rx = dgram.createSocket("udp4");
const send = (address, args) => tx.send(O.encode(address, args), TO_BRIDGE, "127.0.0.1");
const pos = (i, t) => [-2 + 2 * i + Math.sin(t + i), 4 + 0.5 * Math.cos(t + i), 0];
const held = new Set();
let t = 0;

rx.on("message", (m) => {
  let msg;
  try { msg = O.decode(new Uint8Array(m))[0]; } catch (e) { return; }
  const r = /^\/wfs\/src\/(\d+)\/(\w+)$/.exec(msg.address);
  if (msg.address === "/wfs/hello") {
    send("/wfs/setup", [setup]);
    for (let i = 0; i < +n; i++) { send(`/wfs/src/${i}/pos`, pos(i, t)); send(`/wfs/src/${i}/type`, [0]); }
  } else if (r && r[2] === "grab") held.add(+r[1]);
  else if (r && r[2] === "release") held.delete(+r[1]);
  else if (r) console.log(msg.address, msg.args.map((v) => (typeof v === "number" ? v.toFixed(2) : v)).join(" "));
});
rx.bind(FROM_BRIDGE, "127.0.0.1");
send("/wfs/setup", [setup]);
setInterval(() => {
  t += 0.05;
  for (let i = 0; i < +n; i++) if (!held.has(i)) send(`/wfs/src/${i}/pos`, pos(i, t));
}, 33);
console.log(`demo Pd: ${n} sources in ${setup}; Ctrl-C to stop`);
