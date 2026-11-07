#!/usr/bin/env python3
"""Pd DSP cost per object and sample, mono objects vs. one multichannel object.

Renders T seconds in Pd batch mode with K instances of an object (or one
multichannel object with K channels) and reports ns per channel and sample,
after subtracting an empty patch.

    venv/bin/python tests/bench_objects.py [K] [seconds]     (default 1024 20)
"""

from __future__ import annotations

import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pdpatch import Patch  # noqa: E402
from pdtest import PD, SR  # noqa: E402


def patch(kind, K, T, path):
    p = Patch(layout="manual")
    lb = p.obj(10, 10, "loadbang")
    m = p.msg(10, 40, "; pd dsp 1")
    p.connect(lb, 0, m, 0)
    dq = p.obj(200, 10, f"del {T * 1000:g}")
    p.connect(lb, 0, dq, 0)
    q = p.msg(200, 40, "; pd quit")
    p.connect(dq, 0, q, 0)
    src = p.obj(10, 80, "noise~")
    if kind != "empty":
        dw = p.obj(10, 110, "delwrite~ bdel 1000")
        p.connect(src, 0, dw, 0)
    dly = p.obj(150, 80, "osc~ 0.1")       # slowly varying delay: 10 +- 5 ms
    dms = p.obj(150, 110, "*~ 5")
    p.connect(dly, 0, dms, 0)
    dd = p.obj(150, 140, "+~ 10")
    p.connect(dms, 0, dd, 0)
    vals = " ".join(f"{10 + (k % 50) * 0.1:g}" for k in range(K))
    if kind == "times":
        for k in range(K):
            o = p.obj(10 + (k % 20) * 50, 200 + (k // 20) * 30, "*~ 0.5")
            p.connect(src, 0, o, 0)
    elif kind == "line":
        r = p.obj(400, 80, "metro 50")
        p.connect(lb, 0, r, 0)
        for k in range(K):
            mm = p.msg(10 + (k % 20) * 50, 200 + (k // 20) * 60, f"{k % 7} 50")
            o = p.obj(10 + (k % 20) * 50, 230 + (k // 20) * 60, "line~")
            p.connect(r, 0, mm, 0)
            p.connect(mm, 0, o, 0)
    elif kind == "delread4":
        for k in range(K):
            o = p.obj(10 + (k % 20) * 50, 200 + (k // 20) * 30, "delread4~ bdel")
            p.connect(dd, 0, o, 0)
    elif kind == "mc-delread4":
        s = p.obj(10, 200, f"sig~ {vals}")
        a = p.obj(10, 230, "+~")
        p.connect(s, 0, a, 0)
        p.connect(dms, 0, a, 1)  # one varying channel added to all (wraps)
        o = p.obj(10, 260, "delread4~ bdel")
        p.connect(a, 0, o, 0)
    elif kind == "mc-tap":  # delays + gains as mc signals, sum into an mc bus
        s = p.obj(10, 200, f"sig~ {vals}")
        a = p.obj(10, 230, "+~")
        p.connect(s, 0, a, 0)
        p.connect(dms, 0, a, 1)
        o = p.obj(10, 260, "delread4~ bdel")
        p.connect(a, 0, o, 0)
        g = p.obj(300, 200, f"sig~ {vals}")
        mul = p.obj(10, 290, "*~")
        p.connect(o, 0, mul, 0)
        p.connect(g, 0, mul, 1)
        th = p.obj(10, 320, "throw~ bbus")
        p.connect(mul, 0, th, 0)
        p.obj(10, 350, f"catch~ bbus {K}")
    elif kind == "mono-tap":  # today's tap: line~ (delay), line~ (gain), delread4~, *~, throw~
        r = p.obj(400, 80, "metro 50")
        p.connect(lb, 0, r, 0)
        for k in range(K):
            x, y = 10 + (k % 10) * 100, 200 + (k // 10) * 150
            md = p.msg(x, y, f"{10 + (k % 50) * 0.1 + (k % 3) * 0.01:g} 50")
            mg = p.msg(x + 50, y, f"{(k % 7) * 0.1:g} 50")
            ld = p.obj(x, y + 30, "line~")
            lg = p.obj(x + 50, y + 30, "line~")
            rd = p.obj(x, y + 60, "delread4~ bdel")
            mu = p.obj(x, y + 90, "*~")
            th = p.obj(x, y + 120, f"throw~ bbus{k % 64}")
            for a_, b_ in ((r, md), (r, mg), (md, ld), (mg, lg), (ld, rd), (rd, mu)):
                p.connect(a_, 0, b_, 0)
            p.connect(lg, 0, mu, 1)
            p.connect(mu, 0, th, 0)
        for j in range(64):
            p.obj(10 + j * 80, 100, f"catch~ bbus{j}")
    elif kind == "mc-tap-ramp":  # all taps of a source share one ramp: v = A + (B - A) * r
        r = p.obj(400, 80, "metro 50")
        p.connect(lb, 0, r, 0)
        m01 = p.msg(400, 110, "0, 1 50")
        p.connect(r, 0, m01, 0)
        ramp = p.obj(400, 140, "line~")
        p.connect(m01, 0, ramp, 0)
        for j, base in enumerate((0, 300)):  # delay and gain
            A = p.obj(10 + base, 200, f"sig~ {vals}")
            D = p.obj(10 + base, 230, f"sig~ {vals}")
            mu = p.obj(10 + base, 260, "*~")
            ad = p.obj(10 + base, 290, "+~")
            p.connect(D, 0, mu, 0)
            p.connect(ramp, 0, mu, 1)
            p.connect(mu, 0, ad, 1)
            p.connect(A, 0, ad, 0)
            if j == 0:
                dl = ad
            else:
                gn = ad
        o = p.obj(10, 330, "delread4~ bdel")
        p.connect(dl, 0, o, 0)
        mul = p.obj(10, 360, "*~")
        p.connect(o, 0, mul, 0)
        p.connect(gn, 0, mul, 1)
        th = p.obj(10, 390, "throw~ bbus")
        p.connect(mul, 0, th, 0)
        p.obj(10, 420, f"catch~ bbus {K}")
    path_ = path
    p.save(path_)
    return path_


def run(path):
    t = time.time()
    subprocess.run([PD, "-nogui", "-noaudio", "-batch", "-r", str(SR), path], check=True, capture_output=True)
    return time.time() - t


def main():
    K = int(sys.argv[1]) if len(sys.argv) > 1 else 1024
    T = float(sys.argv[2]) if len(sys.argv) > 2 else 20.0
    out = os.path.join(ROOT, "build", "test", "bench")
    os.makedirs(out, exist_ok=True)
    t0 = min(run(patch("empty", K, T, os.path.join(out, "empty.pd"))) for _ in range(2))
    print(f"{PD}\nK = {K}, {T:g} s at {SR} Hz (empty patch: {t0:.2f} s)")
    print(f"{'object(s)':34s} {'time':>7s}  {'ns / channel / sample':>22s}")
    for kind, label in [("times", f"{K} x [*~ 0.5]"), ("line", f"{K} x [line~] (ramping)"),
                        ("delread4", f"{K} x [delread4~]"), ("mc-delread4", f"1 x [delread4~], {K} channels"),
                        ("mc-tap", f"mc tap: delread4~ *~ throw~ ({K} ch)"),
                        ("mono-tap", f"{K} x tap as today (2 line~ ...)"),
                        ("mc-tap-ramp", f"mc tap, shared ramp ({K} ch)")]:
        t = min(run(patch(kind, K, T, os.path.join(out, f"{kind}.pd"))) for _ in range(2))
        ns = (t - t0) / (K * T * SR) * 1e9
        print(f"{label:34s} {t:6.2f}s  {ns:22.2f}")


if __name__ == "__main__":
    main()
