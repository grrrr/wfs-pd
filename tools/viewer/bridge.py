#!/usr/bin/env python3
"""Bridge between a Pd patch (OSC over UDP) and the browser viewer (WebSocket); see doc/viewer-link.md.

    python3 tools/viewer/bridge.py [--port 8080] [--listen 9001] [--pd 127.0.0.1:9000] [--host 127.0.0.1]

Pd sends OSC to UDP port --listen and receives on --pd. The viewer connects to ws://host:port/ (the bridge also
serves the viewer's files on http://host:port/, so the page can be opened from there). Every UDP packet from Pd
goes to all viewers as one binary frame, every binary frame from a viewer goes to Pd as one UDP packet. The only
message the bridge reads itself is /wfs/setup <path>: it loads that JSON file and sends it to the viewers as a
text frame {"type": "setup", "name": ..., "spec": ...} (also to every viewer that connects later).

Stdlib only; the WebSocket side is plain RFC 6455 (binary and text frames, ping, close).
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import mimetypes
import os
import re
import struct
import sys
from urllib.parse import urlparse

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
HERE = os.path.dirname(os.path.abspath(__file__))
MAX_FRAME = 1 << 20


# ---------------------------------------------------------------- OSC (just enough to find /wfs/setup)

def _cstr(b: bytes, o: int) -> tuple[str, int]:
    e = b.index(b"\0", o)
    return b[o:e].decode("utf-8", "replace"), (e + 4) & ~3


def osc_messages(b: bytes):
    """Yield (address, [string args]) of a message or bundle; malformed data yields nothing."""
    try:
        if b[:8] == b"#bundle\0":
            o = 16
            while o + 4 <= len(b):
                n = struct.unpack(">i", b[o:o + 4])[0]
                yield from osc_messages(b[o + 4:o + 4 + n])
                o += 4 + n
        else:
            addr, o = _cstr(b, 0)
            tags, o = _cstr(b, o) if o < len(b) else (",", o)
            out = []
            for t in tags[1:]:
                if t == "s":
                    s, o = _cstr(b, o)
                    out.append(s)
                elif t in "fi":
                    o += 4
                elif t not in "TFN":
                    break
            yield addr, out
    except (ValueError, struct.error):
        return


# ---------------------------------------------------------------- WebSocket frames

def frame(opcode: int, payload: bytes) -> bytes:
    n = len(payload)
    head = bytes([0x80 | opcode])
    if n < 126:
        head += bytes([n])
    elif n < 1 << 16:
        head += bytes([126]) + struct.pack(">H", n)
    else:
        head += bytes([127]) + struct.pack(">Q", n)
    return head + payload


async def read_frame(r: asyncio.StreamReader) -> tuple[int, bool, bytes]:
    b0, b1 = await r.readexactly(2)
    n = b1 & 0x7F
    if n == 126:
        n = struct.unpack(">H", await r.readexactly(2))[0]
    elif n == 127:
        n = struct.unpack(">Q", await r.readexactly(8))[0]
    if n > MAX_FRAME:
        raise ValueError("frame too large")
    mask = await r.readexactly(4) if b1 & 0x80 else b""
    data = await r.readexactly(n)
    if mask:
        data = bytes(c ^ mask[i & 3] for i, c in enumerate(data))
    return b0 & 0x0F, bool(b0 & 0x80), data


# ---------------------------------------------------------------- the bridge

class Bridge:
    def __init__(self, pd_addr: tuple[str, int], origins: set[str], base: str, upload: str | None = None):
        self.pd = pd_addr
        self.upload = upload  # directory for setups sent by viewers (None: viewers may not load setups)
        self.origins = origins
        self.base = base
        self.clients: set[asyncio.StreamWriter] = set()
        self.setup: bytes | None = None  # the text frame of the last setup
        self.udp: asyncio.DatagramTransport | None = None

    # UDP from Pd
    def datagram_received(self, data: bytes, addr) -> None:
        for address, args in osc_messages(data):
            if address == "/wfs/setup" and args:
                self.load_setup(args[0])
        self.broadcast(frame(0x2, data))

    def load_setup(self, path: str) -> None:
        p = path if os.path.isabs(path) else os.path.join(self.base, path)
        try:
            with open(p, encoding="utf-8") as f:
                spec = json.load(f)
        except (OSError, ValueError) as e:
            print(f"setup {path}: {e}", file=sys.stderr)
            return
        name = os.path.basename(path)
        self.setup = frame(0x1, json.dumps({"type": "setup", "name": name, "spec": spec}).encode())
        print(f"setup {name}: {len(self.clients)} viewer(s)", flush=True)
        self.broadcast(self.setup)

    def viewer_setup(self, text: bytes) -> None:
        """A viewer sent a setup ({"type": "load", "name", "spec"}): write it to the upload directory and tell Pd
        its path (/wfs/load <path>); Pd loads it and answers with /wfs/setup, which shows it to all viewers."""
        if not self.upload or not self.udp:
            return
        try:
            m = json.loads(text)
            spec = m["spec"]
            if m.get("type") != "load" or not isinstance(spec, dict):
                return
            name = re.sub(r"[^A-Za-z0-9._-]", "_", os.path.basename(str(m.get("name") or "setup.json")))
            if not name.endswith(".json"):
                name += ".json"
            os.makedirs(self.upload, exist_ok=True)
            path = os.path.abspath(os.path.join(self.upload, name))
            with open(path, "w", encoding="utf-8") as f:
                json.dump(spec, f, indent=1)
        except (ValueError, KeyError, OSError) as e:
            print(f"viewer setup: {e}", file=sys.stderr)
            return
        print(f"viewer setup {name} -> Pd", flush=True)
        p = path.encode() + b"\0"
        p += b"\0" * (-len(p) % 4)
        self.udp.sendto(b"/wfs/load\0\0\0" + b",s\0\0" + p, self.pd)

    def broadcast(self, data: bytes) -> None:
        for w in list(self.clients):
            if w.is_closing():
                self.clients.discard(w)
            else:
                w.write(data)

    def origin_ok(self, origin: str | None, host: str | None) -> bool:
        if origin is None or origin == "null":  # not a browser, or a page opened from file://
            return True
        o = urlparse(origin).hostname or ""
        return o in ("localhost", "127.0.0.1", "::1") or (host or "").split(":")[0] == o or origin in self.origins

    # HTTP and WebSocket on one port
    async def handle(self, r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        try:
            line = (await r.readline()).decode("latin1").split()
            hdr = {}
            while True:
                h = (await r.readline()).decode("latin1").strip()
                if not h:
                    break
                k, _, v = h.partition(":")
                hdr[k.strip().lower()] = v.strip()
            if len(line) < 2 or line[0] != "GET":
                return await self.reply(w, 405, b"method not allowed")
            if hdr.get("upgrade", "").lower() == "websocket":
                if not self.origin_ok(hdr.get("origin"), hdr.get("host")):
                    return await self.reply(w, 403, b"origin not allowed")
                await self.websocket(r, w, hdr)
            else:
                await self.static(w, line[1])
        except (asyncio.IncompleteReadError, ConnectionError, ValueError):
            pass
        finally:
            self.clients.discard(w)
            w.close()

    async def reply(self, w, code: int, body: bytes, ctype: str = "text/plain") -> None:
        w.write(f"HTTP/1.1 {code} X\r\nContent-Type: {ctype}\r\nContent-Length: {len(body)}\r\n"
                f"Connection: close\r\n\r\n".encode() + body)
        await w.drain()

    async def static(self, w, target: str) -> None:
        rel = urlparse(target).path.lstrip("/") or "index.html"
        p = os.path.realpath(os.path.join(HERE, rel))
        if not p.startswith(HERE + os.sep) or not os.path.isfile(p):
            return await self.reply(w, 404, b"not found")
        with open(p, "rb") as f:
            await self.reply(w, 200, f.read(), mimetypes.guess_type(p)[0] or "application/octet-stream")

    async def websocket(self, r, w, hdr) -> None:
        key = hdr.get("sec-websocket-key")
        if not key:
            return await self.reply(w, 400, b"bad request")
        acc = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
        w.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                 f"Sec-WebSocket-Accept: {acc}\r\n\r\n").encode())
        self.clients.add(w)
        if self.setup:
            w.write(self.setup)
        await w.drain()
        msg = b""
        while True:
            op, fin, data = await read_frame(r)
            if op == 0x8:  # close
                w.write(frame(0x8, data[:2]))
                return
            if op == 0x9:  # ping
                w.write(frame(0xA, data))
            elif op in (0x1, 0x2, 0x0):
                msg += data
                if len(msg) > MAX_FRAME:
                    raise ValueError("message too large")
                if fin:
                    if op == 0x1:  # text: a setup from the viewer
                        self.viewer_setup(msg)
                    elif self.udp:  # binary: an OSC packet for Pd
                        self.udp.sendto(msg, self.pd)
                    msg = b""


class UdpProtocol(asyncio.DatagramProtocol):
    def __init__(self, bridge: Bridge):
        self.bridge = bridge

    def connection_made(self, transport):
        self.bridge.udp = transport

    def datagram_received(self, data, addr):
        self.bridge.datagram_received(data, addr)


async def main_async(a) -> None:
    host, _, port = a.pd.rpartition(":")
    b = Bridge((host or "127.0.0.1", int(port)), set(a.allow_origin or []), os.getcwd(), a.upload_dir)
    loop = asyncio.get_running_loop()
    await loop.create_datagram_endpoint(lambda: UdpProtocol(b), local_addr=(a.host, a.listen))
    server = await asyncio.start_server(b.handle, a.host, a.port)
    print(f"viewer: http://{a.host}:{a.port}/?link   websocket: ws://{a.host}:{a.port}/   "
          f"OSC in: udp {a.host}:{a.listen}   OSC out: udp {b.pd[0]}:{b.pd[1]}", flush=True)
    if a.setup:
        b.load_setup(a.setup)
    async with server:
        await server.serve_forever()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--host", default="127.0.0.1", help="address to listen on (default: localhost only)")
    ap.add_argument("--port", type=int, default=8080, help="HTTP and WebSocket port")
    ap.add_argument("--listen", type=int, default=9001, help="UDP port for OSC from Pd")
    ap.add_argument("--pd", default="127.0.0.1:9000", help="UDP address of Pd for OSC to Pd")
    ap.add_argument("--setup", help="setup JSON to show to viewers at start")
    ap.add_argument("--upload-dir", help="directory for setups that viewers send (loaded in Pd with /wfs/load); without it viewers cannot load setups into Pd")
    ap.add_argument("--allow-origin", action="append", help="web origin that may connect besides localhost")
    try:
        asyncio.run(main_async(ap.parse_args()))
    except KeyboardInterrupt:
        pass
    except OSError as e:  # a port in use
        sys.exit(f"bridge: {e} (other ports: --port, --listen)")


if __name__ == "__main__":
    main()
