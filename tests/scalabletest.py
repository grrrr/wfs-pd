#!/usr/bin/env python3
"""Test of the engine: wfs.mcsystem~ is created with the wrong size, loads a
.wfs.txt (which must trigger a rebuild), plays two sources (one switched off)
and the speaker buses are compared with the reference model.

    venv/bin/python tests/scalabletest.py [setup] [pd] [wfs]   (default: irregular, wfs.mcsystem~;
                                                         pd = wfs.pdsystem~ on 2 processes;
                                                         wfs = the same through [wfs~])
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
import wfsmodel as M  # noqa: E402
from pdpatch import Patch  # noqa: E402
from pdtest import PD, SR, model, read_wav_float, recorder  # noqa: E402


def main():
    setup = sys.argv[1] if len(sys.argv) > 1 else "irregular"
    pdm = "pd" in sys.argv[2:]
    top = "wfs" in sys.argv[2:]     # through [wfs~] (processes 0 -> wfs.mcsystem~, > 0 -> wfs.pdsystem~)
    tag = (" wfs~" if top else "") + (" pd" if pdm else " mc")
    with open(os.path.join(ROOT, "setups", f"{setup}.json")) as f:
        spec = json.load(f)
    spec["prefilter"] = {"type": "off"}
    S = wfsgen.build_setup(spec)
    out = os.path.join(ROOT, "build", "test", f"scalable-{tag.strip().replace(' ', '-').replace('~', '')}-{setup}")
    os.makedirs(out, exist_ok=True)
    cfg = os.path.join(out, "setup.wfs.txt")
    wfsgen.write_txt(S, cfg)
    # WFS_JSON=1: load the JSON setup itself ([wfs.setup], pdlua) instead of the .wfs.txt
    use_json = bool(os.environ.get("WFS_JSON"))
    with open(os.path.join(out, "setup.json"), "w") as f:
        json.dump(spec, f)
    nspk = len(S["spk"])
    # WFS_SPKRANGE="first count" (both engines): only these speakers of the setup (message spkrange)
    rng = [int(v) for v in os.environ.get("WFS_SPKRANGE", "").split()]
    sp0, nspk = (rng[0], min(rng[1], nspk - rng[0])) if rng else (0, nspk)
    pos0 = (0.3, 5.0, 0.0)
    # WFS_SWEET="cx cy r margin": the sweet-spot selection on (system messages; with wfs.pdsystem~ they must reach
    # every sub-process).  WFS_SWEET_EARLY=1: sent before the load, which rebuilds the engine (wfs.pdsystem~
    # starts new sub-processes and must send them the stored state again)
    sweet = [float(v) for v in os.environ.get("WFS_SWEET", "").split()]
    pre = [f"sweet {' '.join('%g' % v for v in sweet)}", "sweet on 1"] if sweet else []
    early = bool(os.environ.get("WFS_SWEET_EARLY"))
    # WFS_HYBRID="freq radius mode": the hybrid on (mode 0 window / 1 vbap); sent like the sweet spot (early: before the load)
    hyb = [float(v) for v in os.environ.get("WFS_HYBRID", "").split()]
    if hyb:
        pre += [f"hybrid {hyb[0]:g} {hyb[1]:g} {int(hyb[2])}", "hybrid on 1"]
    p = Patch()
    engine = "wfs~" if top else "wfs.pdsystem~" if pdm else "wfs.mcsystem~"
    procs = f" {os.environ['WFS_PD_PROCS']}" if pdm and os.environ.get("WFS_PD_PROCS") else ""  # processes
    if top and pdm and not procs:
        procs = " 2"                # [wfs~] needs the processes argument to take wfs.pdsystem~
    sysm = p.obj(10, 100, f"{engine} sa 3 4 400{procs}")  # system under test; wrong nspk on purpose
    lb = p.obj(10, 10, "loadbang")
    m = p.msg(10, 40, "".join(x + ", " for x in pre if early) + (f"spkrange {sp0} {nspk}, " if rng else "")
              + ("load setup.json" if use_json else "load setup.wfs.txt"))  # relative to this patch
    p.connect(lb, 0, m, 0)
    p.connect(m, 0, sysm, 0)
    # a second, independent system in the same Pd instance (other setup, other source) -- it must not
    # disturb the first one: all names are in the namespaces "sa" / "sb".
    # WFS_SINGLE_SYSTEM=1 leaves it out (the catch~ buffer bug of Pd, which this used to expose, is worked around in wfs.mcsystem~)
    with open(os.path.join(ROOT, "setups", "ring16.json")) as f:
        wfsgen.write_txt(wfsgen.build_setup(json.load(f)), os.path.join(out, "setupB.wfs.txt"))
    sysb = p.obj(400, 100, f"{engine} sb 2 8 400{procs if top else ''}" if not os.environ.get("WFS_SINGLE_SYSTEM") else "f")
    mb = p.msg(400, 40, "load setupB.wfs.txt, src 0 pos -2 3 0, src 1 on 0")
    p.connect(lb, 0, mb, 0)
    p.connect(mb, 0, sysb, 0)
    nzb = p.obj(400, 320, "noise~")
    wb = p.obj(400, 350, "wfs.in~ sb 0")
    p.connect(nzb, 0, wb, 0)
    d = p.obj(300, 10, "del 5")
    p.connect(lb, 0, d, 0)
    # the source under test (WFS_TEST_SRC, default 0; with wfs.pdsystem~ on 2 processes 0/1 run in group 0,
    # 2 in group 1); the other two get audio too but are switched off
    act = int(os.environ.get("WFS_TEST_SRC", "0"))
    m2 = p.msg(300, 40, ", ".join((pre if not early else []) + [f"src {act} pos %g %g %g" % pos0]
                                  + [f"src {i} pos -0.5 1.5 0, src {i} on 0" for i in range(3) if i != act]))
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
    for i in range(3):
        w = p.obj(10 + 100 * i, 320, f"wfs.in~ sa {i}")
        p.connect(rz, 0, w, 0)
    mon = p.obj(10, 380, "wfs.mcmon~ sa")
    sn = p.obj(10, 400, f"snake~ out {nspk}")
    p.connect(mon, 0, sn, 0)
    for c, ch in enumerate(chunks):
        tws = recorder(p, len(ch) + 1, f"{out}/o{c}.wav", 0.7 * SR, f"rec{c}", x=10 + 1000 * c)
        p.connect(rz, 0, tws[-1], 0)
        for k, j in enumerate(ch):
            p.connect(sn, j, tws[k], 0)
    dq = p.obj(300, 200, "del 700")
    p.connect(lb, 0, dq, 0)
    q = p.msg(300, 230, "; rec-write bang; pd quit")
    p.connect(dq, 0, q, 0)
    patch = os.path.join(out, "scal.pd")
    p.save(patch)
    r = subprocess.run([PD, "-nogui", "-noaudio", "-batch", "-r", str(SR), "-stderr",
                        "-path", ROOT, "-path", os.environ.get("WFS_LIB") or os.path.join(ROOT, "lib"), patch],
                       capture_output=True, text=True, timeout=120)
    msgs = [ln for ln in (r.stdout + r.stderr).splitlines() if ln.strip() and "realloc" not in ln]
    parts = [read_wav_float(f"{out}/o{c}.wav") for c in range(len(chunks))]
    n = min(len(q) for q in parts)
    ref = parts[0][:n, -1]
    x = np.concatenate([q[:n, :-1] for q in parts], axis=1).astype(float)
    t0 = int(np.argmax(np.abs(ref)))
    _, exp = model(S, dict(pos=pos0, sweet=tuple(sweet)) if sweet else dict(pos=pos0))
    exp = exp[sp0:sp0 + nspk]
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
    if hyb:
        # the hybrid: the taps are band-filtered and weighted per band: compare in the frequency domain (tests/hybpdtest.py)
        from hybpdtest import compare as hcompare
        ss = M.SweetSpot((sweet[0], sweet[1], 0.0), sweet[2], sweet[3]) if sweet else None
        (worst, blocks, j), _ = hcompare(S, ref, x, dict(pos=pos0), "vbap" if int(hyb[2]) else "window", True,
                                         (sweet[0], sweet[1], 0.0) if sweet else (0.0, 0.0, 0.0), sp0, hyb[0], hyb[1], ss)
        ok = x.shape[1] == nspk and worst < 1e-2 and np.all(np.isfinite(x))
        wg, offs = worst, np.array([blocks * blk])
    elif S["xover"]:
        # with subwoofers the taps are band-filtered (crossover): compare in the frequency domain instead
        from subpdtest import compare
        ss = M.SweetSpot((sweet[0], sweet[1], 0.0), sweet[2], sweet[3]) if sweet else None
        (worst, blocks, j), _, _ = compare(S, ref, x, dict(pos=pos0), sp0, ss)
        ok = x.shape[1] == nspk and worst < 1e-2 and np.all(np.isfinite(x))
        wg, offs = worst, np.array([blocks * blk])
    print(f"{'PASS' if ok else 'FAIL'} scalable{tag}{' json' if use_json else ''}{(' sweet early' if early else ' sweet') if sweet else ''} {setup}: {x.shape[1]} speakers after rebuild, max|dgain|={wg:.1e} (rel), "
          f"delay offset {offs.mean():.3f} ms (= {offs.mean() / blk:.2f} blocks, spread {np.ptp(offs):.4f} ms)")
    for ln in msgs[:15]:
        print("   pd:", ln)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
