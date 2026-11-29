// Minimal OSC 1.0 for the viewer link (doc/viewer-link.md): encode messages, decode messages and bundles.
// Types: f (float32), i (int32), s (string), T, F, N; other types are rejected on decode.
//
// Plain script, no dependencies: in a browser it defines the global `WFSOsc`, in node it is a module.
//   const bytes = WFSOsc.encode("/wfs/src/3/pos", [1, 3, 0]);   // Uint8Array; numbers are floats, use {i: 5} for an int
//   WFSOsc.decode(bytes)                                         // -> [{address, args}, ...] (bundles are flattened)
(function (root) {
  "use strict";

  const pad4 = (n) => (n + 3) & ~3;
  const enc = new TextEncoder(), dec = new TextDecoder();

  function pstr(s) { // OSC string: UTF-8, NUL-terminated, padded to 4 bytes
    const b = enc.encode(s), out = new Uint8Array(pad4(b.length + 1));
    out.set(b);
    return out;
  }

  function encode(address, args = []) {
    const parts = [pstr(address)];
    let tags = ",";
    const data = [];
    for (const a of args) {
      if (typeof a === "string") { tags += "s"; data.push(pstr(a)); }
      else if (a === true) tags += "T";
      else if (a === false) tags += "F";
      else if (a === null) tags += "N";
      else {
        const b = new Uint8Array(4), v = new DataView(b.buffer);
        if (typeof a === "object") { tags += "i"; v.setInt32(0, a.i | 0); }
        else { tags += "f"; v.setFloat32(0, a); }
        data.push(b);
      }
    }
    parts.push(pstr(tags), ...data);
    const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
    let o = 0;
    for (const p of parts) { out.set(p, o); o += p.length; }
    return out;
  }

  function readStr(b, o) {
    let e = o;
    while (e < b.length && b[e] !== 0) e++;
    if (e >= b.length) throw new Error("OSC: unterminated string");
    return [dec.decode(b.subarray(o, e)), pad4(e + 1)];
  }

  function decodeMessage(b, o, end) {
    let address, tags;
    [address, o] = readStr(b, o);
    if (o >= end) return { address, args: [] }; // very old senders omit the type tags
    [tags, o] = readStr(b, o);
    if (tags[0] !== ",") throw new Error("OSC: bad type tags");
    const v = new DataView(b.buffer, b.byteOffset, b.byteLength), args = [];
    for (const t of tags.slice(1)) {
      if (t === "f") { args.push(v.getFloat32(o)); o += 4; }
      else if (t === "i") { args.push(v.getInt32(o)); o += 4; }
      else if (t === "s") { let s; [s, o] = readStr(b, o); args.push(s); }
      else if (t === "T") args.push(true);
      else if (t === "F") args.push(false);
      else if (t === "N") args.push(null);
      else throw new Error("OSC: unsupported type " + t);
    }
    return { address, args };
  }

  function decode(b, o = 0, end = b.length, out = []) {
    if (!(b instanceof Uint8Array)) b = new Uint8Array(b);
    if (b[o] === 0x23) { // "#bundle": time tag, then size-prefixed elements
      const v = new DataView(b.buffer, b.byteOffset, b.byteLength);
      o += 16;
      while (o + 4 <= end) {
        const n = v.getInt32(o);
        o += 4;
        if (n < 0 || o + n > end) throw new Error("OSC: bad bundle element");
        decode(b, o, o + n, out);
        o += n;
      }
    } else out.push(decodeMessage(b, o, end));
    return out;
  }

  const api = { encode, decode };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.WFSOsc = api;
})(this);
