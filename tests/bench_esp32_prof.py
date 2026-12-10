#!/usr/bin/env python3
"""Stage profile ON THE BOARD (libpd on ESP32-P4): the proftest brackets ([realtime] around srctap, chain, scheduler slot,
tick, apply) plus the per-speaker [wfs.spkcalc] call (kind 7) and its per-update prep (kind 8).  The statistics are
accumulated in Pd ([wfs.profacc]) and printed once; they are read from the board's WebSocket /ws.

    python3 tests/bench_esp32_prof.py pack [secs]     build/esp32bench/wfsprof/
    python3 tests/bench_esp32_prof.py upload <host>
    python3 tests/bench_esp32_prof.py run <host> [cfg ...]     cfg = v<N>x<M>s<K> (default v8x16s0 v8x16s1 v4x32s0)
Plain WFS only (no sweet spot, hybrid, VBAP, subs).  Board rules as in bench_esp32.py (1 request/s, owner patch replaced).
"""
from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, here)
import bench_esp32 as B  # noqa: E402
import proftest as P  # noqa: E402
from pdpatch import Patch  # noqa: E402

PROJ = "wfsprof"
SECS = 20
WARM = 3
NAMES = {1: "srctap", 2: "chain", 3: "sch", 4: "tick", 5: "apply", 6: "null", 7: "spkcalc", 8: "spkupd", 9: "hull"}


def acc_abs(lib):
    a = Patch()
    i0, i1 = a.obj(0, 0, "inlet"), a.obj(0, 0, "inlet")
    t = a.obj(0, 0, "t b f f")
    cn, c1, cs = a.obj(0, 0, "f"), a.obj(0, 0, "+ 1"), a.obj(0, 0, "f")
    sm, st, sf = a.obj(0, 0, "+"), a.obj(0, 0, "t f f"), a.obj(0, 0, "f")
    mx, mt, mf = a.obj(0, 0, "max"), a.obj(0, 0, "t f f"), a.obj(0, 0, "f")
    rp = a.obj(0, 0, "t b b b")
    pk = a.obj(0, 0, "pack f f f")
    lp = a.obj(0, 0, "list prepend PROF $1")
    pr = a.obj(0, 0, "print")
    for s, so, d, di in [(i0, 0, t, 0), (t, 0, cn, 0), (cn, 0, c1, 0), (c1, 0, cn, 1), (c1, 0, cs, 1), (t, 1, sm, 0), (sm, 0, st, 0),
                         (st, 1, sm, 1), (st, 0, sf, 1), (t, 2, mx, 0), (mx, 0, mt, 0), (mt, 1, mx, 1), (mt, 0, mf, 1),
                         (i1, 0, rp, 0), (rp, 2, mf, 0), (rp, 1, sf, 0), (rp, 0, cs, 0), (mf, 0, pk, 2), (sf, 0, pk, 1),
                         (cs, 0, pk, 0), (pk, 0, lp, 0), (lp, 0, pr, 0)]:
        a.connect(s, so, d, di)
    a.save(os.path.join(lib, "wfs.profacc.pd"))


def spk_abs(lib):
    """[wfs.profspk ns nspk prefix src]: [wfs.spkcalc] with the elapsed time of the call (k -> kind 7, bang -> kind 8)"""
    w = Patch()
    i0, i1, o0 = w.obj(0, 0, "inlet"), w.obj(0, 0, "inlet"), w.obj(0, 0, "outlet")
    sp = w.obj(0, 0, "wfs.spkcalc $1 $2 $3 $4")
    fl = w.obj(0, 0, "f")                      # the jump flag, passed on after the stop
    w.connect(sp, 0, fl, 1)
    for inl, kind, tr in ((i0, 7, "t b b f b"), (i1, 8, "t b b b b")):
        t = w.obj(0, 0, tr)
        ra = w.obj(0, 0, "realtime")
        lp = w.obj(0, 0, f"list prepend {kind} 0")
        s = w.obj(0, 0, "s wfs_prof")
        w.connect(inl, 0, t, 0)
        w.connect(t, 3, ra, 0)                  # start
        w.connect(t, 2, sp, 0 if kind == 7 else 1)   # the call (k, or the bang)
        w.connect(t, 1, ra, 1)                  # stop
        w.connect(ra, 0, lp, 0)
        w.connect(lp, 0, s, 0)
        if kind == 7:
            w.connect(t, 0, fl, 0)              # emit the flag
    w.connect(fl, 0, o0, 0)
    w.save(os.path.join(lib, "wfs.profspk.pd"))


def main_patch(path, N, M, K):
    p = Patch()
    p.obj(0, 0, "declare -path ../lib")
    lb = p.obj(0, 0, "loadbang")
    d = p.obj(0, 0, "del 100")
    p.connect(lb, 0, d, 0)
    s = p.obj(0, 0, f"wfs.mcsystem~ wfs {N} {M} {P.MAXDEL}")
    ld = p.msg(0, 0, "load setup.wfs.txt")
    p.connect(d, 0, ld, 0)
    p.connect(ld, 0, s, 0)
    d2 = p.obj(0, 0, "del 300")
    p.connect(d, 0, d2, 0)
    sg = p.msg(0, 0, f"stagger {K}")
    p.connect(d2, 0, sg, 0)
    p.connect(sg, 0, s, 0)
    nz = p.obj(0, 0, "noise~")
    for i in range(N):
        p.connect(nz, 0, p.obj(0, 0, f"wfs.in~ wfs {i}"), 0)
    d3 = p.obj(0, 0, "del 1000")
    p.connect(d, 0, d3, 0)
    mt = p.obj(0, 0, "metro 50")
    p.connect(d3, 0, mt, 0)
    fo, pl = p.obj(0, 0, "f"), p.obj(0, 0, "+ 1")
    p.connect(mt, 0, fo, 0)
    p.connect(fo, 0, pl, 0)
    p.connect(pl, 0, fo, 1)
    for i in range(N):
        e = p.obj(0, 0, f"expr 4*sin($f1*0.0314+{i}*6.2832/{N}) ; 4*cos($f1*0.0314+{i}*6.2832/{N})")
        pk = p.obj(0, 0, "pack f f 0")
        lp = p.obj(0, 0, f"list prepend src {i} pos")
        lt = p.obj(0, 0, "list trim")
        p.connect(fo, 0, e, 0)
        p.connect(e, 0, pk, 0)
        p.connect(e, 1, pk, 1)
        p.connect(pk, 0, lp, 0)
        p.connect(lp, 0, lt, 0)
        p.connect(lt, 0, s, 0)
    # statistics: gate opens after the warm-up, report at the end
    r = p.obj(0, 0, "r wfs_prof")
    gate = p.obj(0, 0, "spigot")
    rt = p.obj(0, 0, "route " + " ".join(str(k) for k in NAMES))
    p.connect(r, 0, gate, 0)
    p.connect(gate, 0, rt, 0)
    rep = p.obj(0, 0, "r wfs_profrep")
    for n, k in enumerate(NAMES):
        un = p.obj(0, 0, "unpack f f")
        ac = p.obj(0, 0, f"wfs.profacc {k}")
        p.connect(rt, n, un, 0)
        p.connect(un, 1, ac, 0)
        p.connect(rep, 0, ac, 1)
    dg = p.obj(0, 0, f"del {int((P.WARM if hasattr(P, 'WARM') else WARM) * 1000)}")
    og = p.msg(0, 0, "1")
    p.connect(d, 0, dg, 0)
    p.connect(dg, 0, og, 0)
    p.connect(og, 0, gate, 1)
    # null bracket (overhead of one measurement), every 20 ms
    dn = p.obj(0, 0, "del 1500")
    p.connect(d, 0, dn, 0)
    mn = p.obj(0, 0, "metro 20")
    p.connect(dn, 0, mn, 0)
    tn, rn = p.obj(0, 0, "t b b"), p.obj(0, 0, "realtime")
    p.connect(mn, 0, tn, 0)
    p.connect(tn, 1, rn, 0)
    p.connect(tn, 0, rn, 1)
    P.bracket_log(p, rn, "null", 0)
    de = p.obj(0, 0, f"del {int((WARM + SECS) * 1000)}")
    p.connect(d, 0, de, 0)
    q = p.msg(0, 0, "; wfs_profrep bang ; wfs_profdone 1")
    p.connect(de, 0, q, 0)
    pd_ = p.obj(0, 0, "r wfs_profdone")
    pp = p.obj(0, 0, "print PROFDONE")
    p.connect(pd_, 0, pp, 0)
    p.save(path)


def pack(secs=None):
    global SECS
    SECS = float(secs) if secs else SECS
    lib = P.make_lib()
    # the spkcalc call is bracketed in wfs.calc
    f = os.path.join(lib, "wfs.calc.pd")
    t = open(f).read()
    t2 = t.replace("wfs.spkcalc \\$1 \\$2 \\$3 \\$4", "wfs.profspk \\$1 \\$2 \\$3 \\$4", 1)
    assert t2 != t
    open(f, "w").write(t2)
    acc_abs(lib)
    spk_abs(lib)
    dst = os.path.join(B.OUT, PROJ)
    shutil.rmtree(dst, ignore_errors=True)
    os.makedirs(dst)
    shutil.copytree(lib, os.path.join(dst, "lib"))
    for fn in os.listdir(os.path.join(dst, "lib")):   # binaries of the host are of no use here
        if fn.endswith((".pd_linux", ".pd_darwin")):
            os.remove(os.path.join(dst, "lib", fn))
    tm = os.path.join(dst, "ext", "tapmatrix")
    os.makedirs(tm)
    for fn in os.listdir(os.path.join(P.ROOT, "ext", "tapmatrix")):
        if fn.endswith(".pd") and "-help" not in fn:
            shutil.copy(os.path.join(P.ROOT, "ext", "tapmatrix", fn), tm)
    for N, M, K in [(8, 16, 0), (8, 16, 1), (4, 32, 0), (4, 32, 1), (8, 32, 0)]:
        md = os.path.join(dst, f"v{N}x{M}s{K}")
        os.makedirs(md)
        P.wfsgen.write_txt(B.setup(M), os.path.join(md, "setup.wfs.txt"))
        main_patch(os.path.join(md, "main.pd"), N, M, K)
    print("ok", SECS, "s")


def upload(host):
    B.PROJ = PROJ
    B.upload(host)


def ws_listen(host, secs, out):
    s = socket.create_connection((host, 80), timeout=5)
    import base64
    key = base64.b64encode(os.urandom(16)).decode()
    s.sendall(f"GET /ws HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode())
    buf = b""
    s.settimeout(1)
    import struct

    def rd(n):
        nonlocal buf
        while len(buf) < n:
            buf += s.recv(4096)
        r, buf = buf[:n], buf[n:]
        return r
    while b"\r\n\r\n" not in buf:
        buf += s.recv(4096)
    buf = buf.split(b"\r\n\r\n", 1)[1]
    t0 = time.time()
    while time.time() - t0 < secs:
        try:
            h = rd(2)
            ln = h[1] & 0x7f
            if ln == 126:
                ln = struct.unpack(">H", rd(2))[0]
            elif ln == 127:
                ln = struct.unpack(">Q", rd(8))[0]
            p = rd(ln)
            if h[0] & 0xf == 1:
                out.append(p.decode(errors="replace"))
        except socket.timeout:
            pass
        except OSError:
            break
    s.close()


def run(host, cfgs):
    cfgs = cfgs or ["v8x16s0", "v8x16s1", "v4x32s0"]
    res = {}
    for c in cfgs:
        out = []
        th = threading.Thread(target=ws_listen, args=(host, SECS + WARM + 14, out))
        th.start()
        time.sleep(1)
        code = B.curl("-X", "POST", "-o", "/dev/null", "-w", "%{http_code}", f"http://{host}/api/open?file={PROJ}/{c}/main.pd")
        if code.strip() != "200":
            print(c, "open", code)
            th.join()
            continue
        time.sleep(SECS + WARM + 3)
        st = B.status(host)
        th.join()
        lines = [ln for ln in out if "PROF" in ln]
        data = {}
        for ln in lines:
            m = re.search(r"PROF (\d+) ([\d.e+-]+) ([\d.e+-]+) ([\d.e+-]+)", ln)
            if m:
                data[int(m.group(1))] = tuple(float(x) for x in m.groups()[1:])
        print(f"\n=== {c}: DSP load {st['load'] * 100:.1f} %, {SECS:.0f} s window ===")
        print(f"{'stage':8s} {'n':>8s} {'mean us':>9s} {'max us':>9s} {'ms/s':>8s} {'% of 1 s':>9s}")
        for k, nm in NAMES.items():
            if k in data:
                n, sm, mx = data[k]
                print(f"{nm:8s} {n:8.0f} {sm / max(n, 1) * 1000:9.1f} {mx * 1000:9.1f} {sm / SECS:8.2f} {sm / SECS / 10:9.2f}")
        res[c] = {"load": st["load"], "stats": data}
    import json
    p = os.path.join(B.OUT, "profresults.json")
    json.dump(res, open(p, "w"), indent=1)


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "pack":
        pack(sys.argv[2] if len(sys.argv) > 2 else None)
    elif cmd == "upload":
        upload(sys.argv[2])
    elif cmd == "run":
        run(sys.argv[2], sys.argv[3:])
