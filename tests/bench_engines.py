#!/usr/bin/env python3
"""CPU time of the scalable engines: wfs.system~ (one tap abstraction per speaker and
source) vs. wfs.mcsystem~ (multichannel voices with a shared ramp).

    tests/docker/run.sh python3 tests/bench_engines.py [setup] [nsrc] [seconds]
    PDVER=0.57-0 tests/docker/run.sh python3 tests/bench_engines.py ...      (another Pd release)

Reports ns per tap and sample after subtracting an empty Pd run.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wfsgen  # noqa: E402
from pdpatch import Patch  # noqa: E402
from pdtest import PD, SR  # noqa: E402


def patch(engine, S, nsrc, T, cfg, path):
    p = Patch()
    lb = p.obj(0, 0, "loadbang")
    q = p.obj(0, 0, f"del {T * 1000:g}")
    p.connect(lb, 0, q, 0)
    qm = p.msg(0, 0, "; pd quit")
    p.connect(q, 0, qm, 0)
    if engine:
        sysm = p.obj(0, 0, f"{engine} wfs {nsrc} {len(S['spk'])} {S['maxdelay']}")
        ld = p.msg(0, 0, f"load {cfg}")
        p.connect(lb, 0, ld, 0)
        p.connect(ld, 0, sysm, 0)
        pos = ", ".join(f"src {i} aed {i * 360 / nsrc:g} 0 4" for i in range(nsrc))
        mp = p.msg(0, 0, pos + ", ; pd dsp 1")
        d1 = p.obj(0, 0, "del 1")
        p.connect(lb, 0, d1, 0)
        p.connect(d1, 0, mp, 0)
        p.connect(mp, 0, sysm, 0)
        nz = p.obj(0, 0, "noise~")
        for i in range(nsrc):
            w = p.obj(0, 0, f"wfs.in~ wfs {i}")
            p.connect(nz, 0, w, 0)
    else:
        m = p.msg(0, 0, "; pd dsp 1")
        p.connect(lb, 0, m, 0)
    p.save(path)


def run(path):
    t = time.time()
    extra = [a for d in filter(None, os.environ.get("WFS_PATH", "").split(":")) for a in ("-path", d)]
    subprocess.run([PD, "-nogui", "-noaudio", "-batch", "-r", str(SR)] + extra + ["-path", os.path.join(ROOT, "lib"),
                    "-path", os.environ.get("WFS_SCALABLE") or os.path.join(ROOT, "scalable"), path], check=True, capture_output=True)
    return time.time() - t


def main():
    setup = sys.argv[1] if len(sys.argv) > 1 else "modules8"
    nsrc = int(sys.argv[2]) if len(sys.argv) > 2 else 4
    T = float(sys.argv[3]) if len(sys.argv) > 3 else 20.0
    with open(os.path.join(ROOT, "examples", "setups", f"{setup}.json")) as f:
        S = wfsgen.build_setup(json.load(f))
    out = os.path.join(ROOT, "build", "test", "bench-engines")
    os.makedirs(out, exist_ok=True)
    cfg = os.path.join(out, "setup.wfs.txt")
    wfsgen.write_txt(S, cfg)
    taps = nsrc * len(S["spk"])
    patch(None, S, nsrc, T, cfg, os.path.join(out, "empty.pd"))
    t0 = min(run(os.path.join(out, "empty.pd")) for _ in range(2))
    print(f"{PD}: {setup}, {nsrc} sources x {len(S['spk'])} speakers = {taps} taps, {T:g} s (empty run {t0:.2f} s)")
    res = {}
    for eng in ("wfs.system~", "wfs.mcsystem~"):
        pth = os.path.join(out, f"bench-{eng.split('.')[1].rstrip('~')}.pd")  # (not named like the abstraction)
        patch(eng, S, nsrc, T, cfg, pth)
        t = min(run(pth) for _ in range(2))
        res[eng] = (t - t0) / (taps * T * SR) * 1e9
        print(f"   {eng:14s} {t:6.2f} s   {res[eng]:5.2f} ns / tap / sample   ({T / max(t - t0, 1e-9):5.1f} x real time)")
    print(f"   multichannel / classic = {res['wfs.mcsystem~'] / res['wfs.system~']:.2f}")


if __name__ == "__main__":
    main()
