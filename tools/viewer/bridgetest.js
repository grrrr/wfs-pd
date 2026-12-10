#!/usr/bin/env node
// End-to-end test of tools/viewer/bridge.py: OSC over UDP <-> WebSocket, setup push, origin check, static files.
//   node tools/viewer/bridgetest.js        (python: $PY, default python3; node >= 22 has the WebSocket client, node 20.10+ needs --experimental-websocket)
"use strict";
const { spawn } = require("child_process");
const dgram = require("dgram");
const net = require("net");
const path = require("path");
const O = require("./osc.js");

const root = path.join(__dirname, "..", "..");
const base = 20000 + Math.floor(Math.random() * 20000);
const [HTTP, LISTEN, PDPORT] = [base, base + 1, base + 2];
const upDir = require("fs").mkdtempSync(path.join(require("os").tmpdir(), "wfsbridge-"));
const bad = [];
const check = (name, ok, info = "") => { if (!ok) bad.push(name + (info ? ": " + info : "")); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (f, what, ms = 3000) => {
  for (let t = 0; t < ms; t += 20) { const v = f(); if (v) return v; await sleep(20); }
  bad.push("timeout waiting for " + what);
  return null;
};

function rawHttp(request) { // one request on a plain socket, the whole response as text
  return new Promise((resolve) => {
    const s = net.connect(HTTP, "127.0.0.1", () => s.write(request));
    let out = "";
    s.on("data", (d) => { out += d; });
    s.on("close", () => resolve(out));
    setTimeout(() => s.destroy(), 1000);
  });
}

if (typeof WebSocket === "undefined") { console.log("FAIL bridge: no WebSocket client (node 20: node --experimental-websocket)"); process.exit(1); }

function client() { // a viewer: collects the frames it gets
  const c = { texts: [], bins: [] };
  c.ws = new WebSocket(`ws://127.0.0.1:${HTTP}/`);
  c.ws.binaryType = "arraybuffer";
  c.ws.onmessage = (e) => (typeof e.data === "string" ? c.texts.push(JSON.parse(e.data)) : c.bins.push(new Uint8Array(e.data)));
  c.open = new Promise((r) => { c.ws.onopen = r; });
  return c;
}

setTimeout(() => { console.log("FAIL bridge: test timed out"); process.exit(1); }, 20000).unref();
(async () => {
  const bridge = spawn(process.env.PY || "python3", [path.join(__dirname, "bridge.py"), "--port", String(HTTP), "--listen", String(LISTEN),
    "--pd", `127.0.0.1:${PDPORT}`, "--upload-dir", upDir], { cwd: root });
  let log = "";
  bridge.stdout.on("data", (d) => { log += d; });
  bridge.stderr.on("data", (d) => { log += d; });
  const pd = dgram.createSocket("udp4"), fromViewer = [];
  pd.on("message", (m) => fromViewer.push(new Uint8Array(m)));
  pd.bind(PDPORT, "127.0.0.1");
  const toBridge = dgram.createSocket("udp4");
  const send = (bytes) => toBridge.send(bytes, LISTEN, "127.0.0.1");
  try {
    await until(() => log.includes("viewer:"), "bridge start");
    const a = client();
    await a.open;
    // Pd -> viewer: an OSC packet arrives unchanged
    const pos = O.encode("/wfs/src/0/pos", [1, 2, 3]);
    send(pos);
    await until(() => a.bins.length, "OSC frame");
    check("udp -> ws", a.bins[0] && Buffer.compare(Buffer.from(a.bins[0]), Buffer.from(pos)) === 0);
    // setup by path: a text frame with the JSON, to the connected and to a later viewer
    send(O.encode("/wfs/setup", ["setups/ring16.json"]));
    await until(() => a.texts.length, "setup frame");
    const t = a.texts[0] || {};
    check("setup frame", t.type === "setup" && t.name === "ring16.json" && t.spec && Array.isArray(t.spec.arrays), JSON.stringify(t).slice(0, 80));
    const b = client();
    await b.open;
    await until(() => b.texts.length, "setup for a late viewer");
    check("late viewer gets the setup", b.texts[0] && b.texts[0].name === "ring16.json");
    // a bad path is reported, not fatal
    send(O.encode("/wfs/setup", ["setups/nothere.json"]));
    await sleep(150);
    check("bad setup path logged", log.includes("nothere.json"));
    // viewer -> Pd
    const grab = O.encode("/wfs/src/2/grab", []);
    b.ws.send(grab);
    await until(() => fromViewer.length, "UDP at Pd");
    check("ws -> udp", fromViewer[0] && Buffer.compare(Buffer.from(fromViewer[0]), Buffer.from(grab)) === 0);
    // viewer -> Pd: a setup sent as a text frame is written to the upload directory, Pd gets its path
    fromViewer.length = 0;
    b.ws.send(JSON.stringify({ type: "load", name: "../my setup", spec: { arrays: [] } }));
    await until(() => fromViewer.length, "UDP /wfs/load");
    const ld = fromViewer[0] ? O.decode(fromViewer[0]) : [];
    const lp = ld[0] && ld[0].args[0];
    check("setup -> /wfs/load", ld[0] && ld[0].address === "/wfs/load" && lp === path.join(upDir, "my_setup.json"), JSON.stringify(ld));
    check("setup file written", lp && require("fs").existsSync(lp) && JSON.parse(require("fs").readFileSync(lp)).arrays.length === 0);
    // origin check and static files
    const key = "dGhlIHNhbXBsZSBub25jZQ==";
    const up = (origin) => `GET / HTTP/1.1\r\nHost: 127.0.0.1:${HTTP}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n` +
      `Sec-WebSocket-Key: ${key}\r\nSec-WebSocket-Version: 13\r\n${origin ? "Origin: " + origin + "\r\n" : ""}\r\n`;
    check("foreign origin refused", (await rawHttp(up("http://evil.example"))).startsWith("HTTP/1.1 403"));
    check("file:// origin accepted", (await rawHttp(up("null"))).startsWith("HTTP/1.1 101"));
    const idx = await rawHttp(`GET / HTTP/1.1\r\nHost: x\r\n\r\n`);
    check("serves the viewer", idx.startsWith("HTTP/1.1 200") && idx.includes("WFS setup viewer"));
    check("no path escape", (await rawHttp(`GET /../../README.md HTTP/1.1\r\nHost: x\r\n\r\n`)).startsWith("HTTP/1.1 404"));
    a.ws.close(); b.ws.close();
  } finally {
    bridge.kill();
    pd.close(); toBridge.close();
  }
  console.log(`${bad.length ? "FAIL" : "ok  "} bridge`);
  if (bad.length) console.log("  " + bad.join("\n  ") + "\n  bridge log:\n" + log);
  process.exit(bad.length ? 1 : 0);
})();
