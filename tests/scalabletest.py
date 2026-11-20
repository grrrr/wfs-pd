#!/usr/bin/env python3
"""Test of the scalable layer: wfs.system~ is created with the wrong size, loads a
.wfs.txt (which must trigger a rebuild), plays two sources (one switched off)
and the speaker buses are compared with the reference model.

    venv/bin/python tests/scalabletest.py [setup] [mc]   (default: irregular; mc = wfs.mcsystem~)
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wfsgen  # noqa: E402
from pdpatch import Patch  # noqa: E402
from pdtest import PD, SR, model, read_wav_float, recorder  # noqa: E402


def main():
    setup = sys.argv[1] if len(sys.argv) > 1 else "irregular"
    mc = "mc" in sys.argv[2:]
    with open(os.path.join(ROOT, "examples", "setups", f"{setup}.json")) as f:
        spec = json.load(f)
    spec["prefilter"] = {"type": "off"}
    S = wfsgen.build_setup(spec)
    out = os.path.join(ROOT, "build", "test", f"scalable{'-mc' if mc else ''}-{setup}")
    os.makedirs(out, exist_ok=True)
    cfg = os.path.join(out, "setup.wfs.txt")
    wfsgen.write_txt(S, cfg)
    nspk = len(S["spk"])
    pos0 = (0.3, 5.0, 0.0)
    p = Patch()
    engine = "wfs.mcsystem~" if mc else "wfs.system~"
    sysm = p.obj(10, 100, f"{engine} sa 3 4 400")  # system under test; wrong nspk on purpose
    lb = p.obj(10, 10, "loadbang")
    m = p.msg(10, 40, "load setup.wfs.txt")  # relative to this patch
    p.connect(lb, 0, m, 0)
    p.connect(m, 0, sysm, 0)
    # a second, independent system in the same Pd instance (other setup, other source) -- it must not
    # disturb the first one: all names are in the namespaces "sa" / "sb".
    # WFS_SINGLE_SYSTEM=1 leaves it out (needed for the Pd 0.55 multichannel fallbacks, see doc/architecture.md)
    with open(os.path.join(ROOT, "examples", "setups", "ring16.json")) as f:
        wfsgen.write_txt(wfsgen.build_setup(json.load(f)), os.path.join(out, "setupB.wfs.txt"))
    sysb = p.obj(400, 100, f"{engine} sb 2 8 400" if not os.environ.get("WFS_SINGLE_SYSTEM") else "f")
    mb = p.msg(400, 40, "load setupB.wfs.txt, src 0 pos -2 3 0, src 1 on 0")
    p.connect(lb, 0, mb, 0)
    p.connect(mb, 0, sysb, 0)
    nzb = p.obj(400, 320, "noise~")
    wb = p.obj(400, 350, "wfs.in~ sb 0")
    p.connect(nzb, 0, wb, 0)
    d = p.obj(300, 10, "del 5")
    p.connect(lb, 0, d, 0)
    m2 = p.msg(300, 40, "src 0 pos %g %g %g, src 1 pos -0.5 1.5 0, src 1 on 0, src 2 on 0" % pos0)
    p.connect(d, 0, m2, 0)
    p.connect(m2, 0, sysm, 0)
    chunks = [list(range(a, min(a + 32, nspk))) for a in range(0, nspk, 32)]
    m3 = p.msg(500, 40, "; pd dsp 1; rec-start bang")
    p.connect(d, 0, m3, 0)
    di = p.obj(10, 200, "del 300")
    p.connect(lb, 0, di, 0)
    one = p.msg(10, 230, "1")
    p.connect(di, 0, one, 0)
    sg = p.obj(10, 260, "sig~ 0")
    p.connect(one, 0, sg, 0)
    rz = p.obj(10, 290, "rzero~ 1")
    p.connect(sg, 0, rz, 0)
    for i in range(2):  # source 1 gets audio too but is switched off
        w = p.obj(10 + 100 * i, 320, f"wfs.in~ sa {i}")
        p.connect(rz, 0, w, 0)
    if mc:
        mon = p.obj(10, 380, "wfs.mcmon~ sa")
        sn = p.obj(10, 400, f"snake~ out {nspk}")
        p.connect(mon, 0, sn, 0)
    for c, ch in enumerate(chunks):
        tws = recorder(p, len(ch) + 1, f"{out}/o{c}.wav", 0.7 * SR, f"rec{c}", x=10 + 1000 * c)
        p.connect(rz, 0, tws[-1], 0)
        for k, j in enumerate(ch):
            if mc:
                p.connect(sn, j, tws[k], 0)
            else:
                r = p.obj(10 + 75 * (j % 14), 400 + 30 * (j // 14), f"wfs.mon~ sa {j}")
                p.connect(r, 0, tws[k], 0)
    dq = p.obj(300, 200, "del 700")
    p.connect(lb, 0, dq, 0)
    q = p.msg(300, 230, "; rec-write bang; pd quit")
    p.connect(dq, 0, q, 0)
    patch = os.path.join(out, "scal.pd")
    p.save(patch)
    r = subprocess.run([PD, "-nogui", "-noaudio", "-batch", "-r", str(SR), "-stderr",
                        "-path", os.path.join(ROOT, "lib"), "-path", os.environ.get("WFS_SCALABLE") or os.path.join(ROOT, "scalable"), patch],
                       capture_output=True, text=True, timeout=120)
    msgs = [ln for ln in (r.stdout + r.stderr).splitlines() if ln.strip() and "realloc" not in ln]
    parts = [read_wav_float(f"{out}/o{c}.wav") for c in range(len(chunks))]
    n = min(len(q) for q in parts)
    ref = parts[0][:n, -1]
    x = np.concatenate([q[:n, :-1] for q in parts], axis=1).astype(float)
    t0 = int(np.argmax(np.abs(ref)))
    _, exp = model(S, dict(pos=pos0))
    gmax = max(abs(g) for _, g in exp)
    offs, wg = [], 0.0
    for j, (de, ge) in enumerate(exp):
        y = x[:, j]
        k = int(np.argmax(np.abs(y)))
        lo, hi = max(k - 6, 0), k + 7
        gm = y[lo:hi].sum()
        wg = max(wg, abs(gm - ge) / gmax)
        if abs(ge) / gmax > 1e-3:
            offs.append(((np.arange(lo, hi) * y[lo:hi]).sum() / gm - t0) / SR * 1000 - de)
    offs = np.array(offs)
    blk = 64 / SR * 1000
    ok = (x.shape[1] == nspk and wg < 2e-3 and np.ptp(offs) < 0.05
          and abs(offs.mean() / blk - round(offs.mean() / blk)) < 0.05 and np.all(np.isfinite(x)))
    print(f"{'PASS' if ok else 'FAIL'} scalable{' mc' if mc else ''} {setup}: {x.shape[1]} speakers after rebuild, max|dgain|={wg:.1e} (rel), "
          f"delay offset {offs.mean():.3f} ms (= {offs.mean() / blk:.2f} blocks, spread {np.ptp(offs):.4f} ms)")
    for ln in msgs[:15]:
        print("   pd:", ln)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
