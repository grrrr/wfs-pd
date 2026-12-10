#!/usr/bin/env python3
"""Test of [wfs.viewerlink] (the Pd side of the viewer link, doc/viewer-link.md): a fake bridge (UDP sockets)
talks OSC to a patch containing it.  Pd -> bridge: 'src' messages and the setup path become OSC messages, and
/wfs/hello is answered with the state of every source (read from the [v <ns>_<i>_sx ...] variables of wfs.src~);
bridge -> Pd: /wfs/src/<i>/<message> comes out as 'src <i> <message>', grab / release as 'held <i> 1/0'.

    venv/bin/python tests/viewerlinktest.py

Pd runs without -batch: in batch mode it does not poll its sockets.
"""

from __future__ import annotations

import os
import socket
import struct
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pdpatch import Patch  # noqa: E402
from pdtest import PD  # noqa: E402

TO_BRIDGE, FROM_BRIDGE = 28085, 28086
NSRC = 3


def pad(b: bytes) -> bytes:
    return b + b"\0" * (4 - len(b) % 4)


def encode(addr: str, args=()) -> bytes:
    out = pad(addr.encode()) + pad(("," + "f" * len(args)).encode())
    return out + b"".join(struct.pack(">f", a) for a in args)


def decode(b: bytes):
    def cs(o):
        e = b.index(b"\0", o)
        return b[o:e].decode(), (e + 4) & ~3
    addr, o = cs(0)
    tags, o = cs(o)
    args = []
    for c in tags[1:]:
        if c == "f":
            args.append(round(struct.unpack(">f", b[o:o + 4])[0], 4))
            o += 4
        elif c == "s":
            s, o = cs(o)
            args.append(s)
    return addr, args


def main() -> int:
    p = Patch()
    vl = p.obj(0, 0, f"wfs.viewerlink wfs {NSRC} {TO_BRIDGE} {FROM_BRIDGE}")
    p.connect(vl, 0, p.obj(0, 0, "print out"), 0)
    p.connect(vl, 1, p.obj(0, 0, "print held"), 0)
    p.connect(vl, 2, p.obj(0, 0, "print load"), 0)
    lb = p.obj(0, 0, "loadbang")
    # the state variables of wfs.src~: source 0 at (-1 4 0) type 0 on; source 1 at (1.5 2.5 0.5) type 3 off; 2 at the origin
    state = {0: (-1, 4, 0, 0, 1), 1: (1.5, 2.5, 0.5, 3, 0), 2: (0, 0, 0, 1, 1)}
    sv = "; " + "; ".join(f"wfs_{i}_{k} {v}" for i, vals in state.items() for k, v in zip(("sx", "sy", "sz", "stype", "son"), vals))
    p.connect(lb, 0, p.msg(0, 0, sv), 0)
    for i in state:
        for k in ("sx", "sy", "sz", "stype", "son"):
            p.obj(0, 0, f"v wfs_{i}_{k}")
    d = p.obj(0, 0, "del 300")
    p.connect(lb, 0, d, 0)
    m = p.msg(0, 0, "setup setups/ring16.json, src 0 pos 1 2 3, src 2 on 0")
    p.connect(d, 0, m, 0)
    p.connect(m, 0, vl, 0)
    q = p.obj(0, 0, "del 7000")
    p.connect(lb, 0, q, 0)
    p.connect(q, 0, p.msg(0, 0, "; pd quit"), 0)
    out = os.path.join(ROOT, "build", "test", "viewerlink")
    os.makedirs(out, exist_ok=True)
    patch = os.path.join(out, "viewerlink.pd")
    p.save(patch)

    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.bind(("127.0.0.1", TO_BRIDGE))
    rx.settimeout(0.1)
    tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    got = []

    def drain(sec):
        t = time.time()
        while time.time() - t < sec:
            try:
                got.append(decode(rx.recvfrom(65535)[0]))
            except socket.timeout:
                pass

    proc = subprocess.Popen([PD, "-nogui", "-noaudio", "-stderr", "-path", os.path.join(ROOT, "lib"), patch],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    drain(2.0)
    for msg in (encode("/wfs/hello"), encode("/wfs/src/1/grab"), encode("/wfs/src/1/pos", (7, 8, 9)),
                encode("/wfs/src/1/type", (2,)), encode("/wfs/src/1/update"), encode("/wfs/src/12/pos", (1, 2, 3)),
                encode("/wfs/src/1/release")):
        tx.sendto(msg, ("127.0.0.1", FROM_BRIDGE))
        drain(0.15)
    tx.sendto(pad(b"/wfs/load") + pad(b",s") + pad(b"/tmp/x.json"), ("127.0.0.1", FROM_BRIDGE))
    drain(1.0)
    pd_out = [ln.strip() for ln in proc.communicate(timeout=30)[0].splitlines() if ln.strip()]

    want_osc = [("/wfs/setup", ["setups/ring16.json"]), ("/wfs/src/0/pos", [1, 2, 3]), ("/wfs/src/2/on", [0]),
                ("/wfs/setup", ["setups/ring16.json"])]
    for i, (x, y, z, t, on) in state.items():  # the answer to hello
        want_osc += [(f"/wfs/src/{i}/on", [on]), (f"/wfs/src/{i}/type", [t]), (f"/wfs/src/{i}/pos", [x, y, z])]
    want_pd = ["held: held 1 1", "out: src 1 pos 7 8 9", "out: src 1 type 2", "out: src 1 update",
               "out: src 12 pos 1 2 3", "held: held 1 0", "load: /tmp/x.json"]
    errors = [ln for ln in pd_out if ln.startswith("error") or "couldn't create" in ln]
    ok = got == want_osc and [ln for ln in pd_out if ln.startswith(("out:", "held:", "load:"))] == want_pd and not errors
    print(f"{'PASS' if ok else 'FAIL'} viewerlink: {len(got)} OSC messages from Pd, {len(want_pd)} messages out of the patch")
    if not ok:
        print("  OSC from Pd:", *got, sep="\n    ")
        print("  expected:", *want_osc, sep="\n    ")
        print("  Pd output:", *pd_out, sep="\n    ")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
