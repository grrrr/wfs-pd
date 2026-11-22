#!/usr/bin/env python3
"""Dynamic behaviour: a sine source moves through the array (normal -> focused
-> normal), updated every 10 ms.  Checks that the output stays finite, that the
normal/focused switches are dips (no hard discontinuities) and reports the
largest sample-to-sample step relative to the sine's own maximum step.

    venv/bin/python tests/dyntest.py [setup] [mc|pd]   (default: ring16; mc = through wfs.mcsystem~,
                                         pd = wfs.pdsystem~ on 2 processes, moving source 2 of 3 = group 1)
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wfsgen  # noqa: E402
from pdpatch import Patch  # noqa: E402
from pdtest import PD, SR, read_wav_float, recorder  # noqa: E402

F = 200.0  # Hz
DUR = 3.0  # s of movement


def main():
    setup = sys.argv[1] if len(sys.argv) > 1 else "ring16"
    pdm = "pd" in sys.argv[2:]
    mc = "mc" in sys.argv[2:] or pdm
    tag = " pd" if pdm else " mc" if mc else ""
    act = 2 if pdm else 0
    # control: wfs.pdsystem~ only takes "src <i> ..." on its inlet ([r dyn-sys]); the others listen to <ns>-<i>-ctl
    ctl = f"dyn-sys src {act}" if pdm else "wfs-0-ctl"
    with open(os.path.join(ROOT, "examples", "setups", f"{setup}.json")) as f:
        S = wfsgen.build_setup(json.load(f))
    out = os.path.join(ROOT, "build", "test", f"dyn{tag.strip() and '-' + tag.strip()}-{setup}")
    os.makedirs(out, exist_ok=True)
    wfsgen.write_conf_pd(S, os.path.join(out, f"{S['name']}.conf.pd"))
    nspk = min(len(S["spk"]), 32)
    # trajectory: from 2 m outside the array through the centre to 2 m outside the other side
    rmax = max(math.hypot(sp.pos[0], sp.pos[1]) for sp in S["spk"])
    steps = int(DUR * 100)
    lines = [f"{10 * k} {ctl} pos {0.13:.3f} {(rmax + 2) * (1 - 2 * k / (steps - 1)):.4f} 0"
             for k in range(steps)]
    with open(os.path.join(out, "traj.txt"), "w") as f:
        f.write("".join(ln + ";\n" for ln in lines))
    p = Patch()
    lb = p.obj(10, 40, "loadbang")
    osc = p.obj(300, 40, f"osc~ {F:g}")
    if mc:
        wfsgen.write_txt(S, os.path.join(out, "setup.wfs.txt"))
        if pdm:
            sysm = p.obj(10, 10, f"wfs.pdsystem~ wfs 3 {len(S['spk'])} {S['maxdelay']}")
            rs = p.obj(150, 0, "r dyn-sys")
            p.connect(rs, 0, sysm, 0)
            off = p.msg(150, 20, "src 0 on 0, src 1 on 0")
            p.connect(lb, 0, off, 0)
            p.connect(off, 0, sysm, 0)
        else:
            sysm = p.obj(10, 10, f"wfs.mcsystem~ wfs 1 {len(S['spk'])} {S['maxdelay']}")
        ld = p.msg(10, 20, "load setup.wfs.txt")
        p.connect(lb, 0, ld, 0)
        p.connect(ld, 0, sysm, 0)
        w = p.obj(300, 70, f"wfs.in~ wfs {act}")
        p.connect(osc, 0, w, 0)
        mon = p.obj(10, 150, "wfs.mcmon~ wfs")
        sn = p.obj(10, 170, f"snake~ out {len(S['spk'])}")
        p.connect(mon, 0, sn, 0)
    else:
        p.obj(10, 10, f"wfs.config wfs {len(S['spk'])} {max(len(S['planes']), 1)}")
        p.obj(200, 10, f"{S['name']}.conf wfs")
        src = p.obj(300, 70, f"wfs.src~ wfs 0 {S['maxdelay']}")
        p.connect(osc, 0, src, 0)
    d1 = p.obj(10, 50, "del 1")
    p.connect(lb, 0, d1, 0)
    st = p.msg(10, 70, f"; pd dsp 1; rec-start bang; {ctl} ramp 10")
    p.connect(d1, 0, st, 0)
    # qlist plays the trajectory (lines: <delta-ms> <receiver> <message>)
    ql = p.obj(500, 100, "qlist")
    dl = p.obj(500, 40, "del 200")
    p.connect(lb, 0, dl, 0)
    m = p.msg(500, 70, f"read {out}/traj.txt, tempo 1, bang")
    p.connect(dl, 0, m, 0)
    p.connect(m, 0, ql, 0)
    tws = recorder(p, nspk, f"{out}/dyn.wav", (DUR + 0.45) * SR, "rec")
    for j in range(nspk):
        if mc:
            p.connect(sn, j, tws[j], 0)
        else:
            t = p.obj(10 + 75 * (j % 14), 200 + 40 * (j // 14), f"wfs.tap~ wfs {j} 0")
            p.connect(t, 0, tws[j], 0)
    dq = p.obj(700, 40, f"del {200 + DUR * 1000 + 300:g}")
    p.connect(lb, 0, dq, 0)
    q = p.msg(700, 70, "; rec-write bang; pd quit")
    p.connect(dq, 0, q, 0)
    patch = os.path.join(out, "dyn.pd")
    p.save(patch)
    scal = os.environ.get("WFS_SCALABLE") or os.path.join(ROOT, "scalable")
    subprocess.run([PD, "-nogui", "-noaudio", "-batch", "-r", str(SR), "-stderr", "-path",
                    os.path.join(ROOT, "lib"), "-path", scal, "-path", out, patch],
                   capture_output=True, text=True, timeout=300)
    x = read_wav_float(os.path.join(out, "dyn.wav")).astype(float)[int(0.15 * SR):]  # skip osc~ onset
    finite = bool(np.all(np.isfinite(x)))
    amp = np.abs(x).max(axis=0)
    # a sine of amplitude a has max |step| = a * 2 pi F / SR; delays ramp at most ~maxdoppler
    dx = np.abs(np.diff(x, axis=0))
    rel = (dx / (np.maximum(amp, 1e-9) * 2 * math.pi * F / SR)).max(axis=0)
    worst = float(rel[amp > 1e-3 * amp.max()].max())
    ok = finite and worst < 3.0
    print(f"{'PASS' if ok else 'FAIL'} dynamic{tag} {setup}: finite={finite}, peak gain {amp.max():.2f}, "
          f"max step / sine step = {worst:.2f} (< 3 = no clicks beyond Doppler/fades)")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
