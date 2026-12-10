// The viewer's link to a running Pd patch through tools/viewer/bridge.py (doc/viewer-link.md): the setup and the
// sources' positions come in, grab / pos / release go out when the user moves sources. Needs osc.js, wfsfield.js and
// viewer.js (WFSViewer.load / current / refresh / hooks).
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const V = window.WFSViewer;
  const PER_SECOND = 30; // outgoing position updates per source
  const link = { ws: null, url: "", want: false, entry: null, sources: [], grabbed: new Set(), pending: new Set(), timer: 0, retry: 0 };

  function status(text, cls) {
    $("linkstat").textContent = text;
    $("linkstat").className = cls || "";
    $("linkbtn").textContent = link.want ? "disconnect" : "connect";
  }

  // ---------------------------------------------------------------- incoming
  const aed = (az, el, d) => {
    const a = (az * Math.PI) / 180, e = (el * Math.PI) / 180;
    return [-Math.sin(a) * Math.cos(e) * d, Math.cos(a) * Math.cos(e) * d, Math.sin(e) * d];
  };

  // a setup frame (or the first source message when the user loaded a setup by hand): the entry the sources belong to
  function attach(f) {
    if (!f || f.error) return;
    link.entry = f;
    f.live = true;
    // (load() has drawn the setup with a default source already: keep it as source 0 until Pd tells otherwise)
    if (!link.sources.some(Boolean) && f.sources) link.sources[0] = f.sources.find(Boolean);
    f.sources = link.sources;
    f.sel = Math.max(0, link.sources.findIndex(Boolean));
    f.src = link.sources[f.sel];
    V.refresh(f);
  }

  function setSource(i, what, a) {
    if (link.grabbed.has(i)) return; // the user holds it
    if (!link.sources[i]) { link.sources[i] = WFSField.source({ pos: [0, 2, 0], type: 0 }); link.created = true; }
    const q = link.sources[i];
    const p = q.pos.slice();
    if (what === "pos" && a.length >= 3) q.pos = [a[0], a[1], a[2]];
    else if (what === "xy" && a.length >= 2) q.pos = [a[0], a[1], p[2]];
    else if (what === "x" || what === "y" || what === "z") { p["xyz".indexOf(what)] = a[0]; q.pos = p; }
    else if (what === "aed" && a.length >= 3) q.pos = aed(a[0], a[1], a[2]);
    else if (what === "type") q.type = Math.round(a[0]);
    else if (what === "on") q.on = a[0] ? 1 : 0;
    else if (what === "gain") q.gainDb = a[0];
    else return;
  }

  function onOsc(m) {
    const r = /^\/wfs\/src\/(\d+)\/(\w+)$/.exec(m.address);
    if (!r || !m.args.every((v) => typeof v === "number")) return;
    setSource(+r[1], r[2], m.args);
    if (!link.entry) attach(V.current());
    if (!link.entry) return;
    if (link.created) { // a new source: draw the views again (the field view's bounds include the sources)
      link.created = false;
      clearTimeout(link.redraw);
      link.redraw = setTimeout(() => { if (V.current() === link.entry) V.render(); }, 60);
    } else V.refresh(link.entry);
  }

  // ---------------------------------------------------------------- connection
  function send(address, args) {
    if (link.ws && link.ws.readyState === 1) link.ws.send(WFSOsc.encode(address, args));
  }

  function connect(url) {
    link.url = url;
    link.want = true;
    clearTimeout(link.retry);
    if (link.ws) link.ws.close();
    let ws;
    try { ws = new WebSocket(url); } catch (e) { status("bad URL", "err"); link.want = false; return; }
    link.ws = ws;
    ws.binaryType = "arraybuffer";
    status("connecting…");
    ws.onopen = () => { status("connected", "ok"); send("/wfs/hello"); };
    ws.onmessage = (e) => {
      if (typeof e.data === "string") {
        let m;
        try { m = JSON.parse(e.data); } catch (err) { return; }
        if (m.type === "setup" && m.spec) attach(V.load(m.spec, m.name));
        return;
      }
      try { WFSOsc.decode(new Uint8Array(e.data)).forEach(onOsc); } catch (err) { /* not OSC: ignore */ }
    };
    ws.onclose = () => {
      if (link.ws !== ws) return;
      link.ws = null;
      link.grabbed.clear();
      if (link.want) { status("reconnecting…", "err"); link.retry = setTimeout(() => connect(link.url), 2000); }
      else status("disconnected");
    };
  }

  function disconnect() {
    link.want = false;
    clearTimeout(link.retry);
    if (link.ws) link.ws.close(); else status("disconnected");
  }

  // ---------------------------------------------------------------- outgoing (hooks of the field view)
  // While connected, what the user does to the sources of the shown setup goes to Pd, whether or not Pd has
  // announced a setup or sources yet (the source numbers are Pd's).
  const mine = () => link.ws && link.ws.readyState === 1;
  function flush() {
    link.timer = 0;
    const f = link.pendingIn;
    for (const i of link.pending) {
      const q = f && f.sources[i];
      if (q) send(`/wfs/src/${i}/pos`, q.pos);
    }
    link.pending.clear();
  }
  V.hooks.grab = (f, ids) => { if (mine(f)) ids.forEach((i) => { link.grabbed.add(i); send(`/wfs/src/${i}/grab`); }); };
  V.hooks.pos = (f, ids) => {
    if (!mine(f)) return;
    ids.forEach((i) => link.pending.add(i));
    link.pendingIn = f;
    if (!link.timer) link.timer = setTimeout(flush, 1000 / PER_SECOND);
  };
  V.hooks.release = (f, ids) => {
    if (!mine(f)) return;
    clearTimeout(link.timer);
    flush(); // the final position first
    ids.forEach((i) => { link.grabbed.delete(i); send(`/wfs/src/${i}/release`); });
  };
  // a setup the user loads (file or drop) while connected goes to Pd as a whole; Pd's answer (/wfs/setup) shows it again
  V.hooks.setup = (spec, name) => { if (mine()) link.ws.send(JSON.stringify({ type: "load", name, spec })); };
  V.hooks.prop = (f, i, what, value) => { if (mine(f)) send(`/wfs/src/${i}/${what}`, [value]); };

  // ---------------------------------------------------------------- the header
  const own = new URLSearchParams(location.search);
  const dflt = location.protocol.startsWith("http") ? `ws://${location.host}/` : "ws://localhost:8080/";
  $("linkurl").value = own.get("link") || localStorage.getItem("wfsviewer.link") || dflt;
  $("linkbtn").addEventListener("click", () => {
    if (link.want) disconnect();
    else { localStorage.setItem("wfsviewer.link", $("linkurl").value); connect($("linkurl").value); }
  });
  $("linkurl").addEventListener("keydown", (e) => { if (e.key === "Enter") $("linkbtn").click(); });
  status("not connected");
  if (own.has("link")) connect($("linkurl").value); // http://host:port/?link opens the link at once
})();
