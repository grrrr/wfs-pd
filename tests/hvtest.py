#!/usr/bin/env python3
"""Compile a generated core with hvcc, run it natively (tests/hvhost.cpp) and
compare every speaker's delay and gain with the reference model.

    venv/bin/python tests/hvtest.py [setup]      (default: ring16)

Needs hvcc (venv) and a C++ compiler.  The prefilter is switched off for the
test so that the impulse responses stay compact.
"""

from __future__ import annotations

import glob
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
from pdtest import model  # noqa: E402

SR = 48000
HVCC = os.environ.get("HVCC") or os.path.join(ROOT, "venv", "bin", "hvcc")
CASES = [
    ("point-outside", dict(src0_x=0.5, src0_y=4, src0_z=0, src0_type=0), dict(pos=(0.5, 4, 0))),
    ("focused-inside", dict(src0_x=0.4, src0_y=0.3, src0_z=0, src0_type=0), dict(pos=(0.4, 0.3, 0))),
    ("plane", dict(src0_x=3, src0_y=3, src0_z=0, src0_type=3), dict(pos=(3, 3, 0), type=3)),
    ("gain-6dB", dict(src0_x=-1, src0_y=-3, src0_z=0.5, src0_gain=-6), dict(pos=(-1, -3, 0.5), gain_db=-6)),
]


def main():
    setup = sys.argv[1] if len(sys.argv) > 1 else "ring16"
    with open(os.path.join(ROOT, "examples", "setups", f"{setup}.json")) as f:
        spec = json.load(f)
    spec["prefilter"] = {"type": "off"}
    spec["name"] = f"{setup}_hvtest"
    S = wfsgen.build_setup(spec)
    out = os.path.join(ROOT, "build", "test", f"hv-{setup}")
    os.makedirs(out, exist_ok=True)
    wfsgen.write_conf_pd(S, os.path.join(out, f"{S['name']}.conf.pd"))
    wfsgen.write_core(S, out, 2)
    hv = os.path.join(out, "hv")
    subprocess.run([HVCC, f"{S['name']}.main.pd", "-o", "hv", "-n", "wfs", "-p", os.path.join(ROOT, "lib"), "."],
                   cwd=out, check=True)
    srcs = glob.glob(os.path.join(hv, "c", "*.c")) + glob.glob(os.path.join(hv, "c", "*.cpp"))
    exe = os.path.join(out, "hvhost")
    subprocess.run(["c++", "-O2", "-std=c++14", "-w", "-I", os.path.join(hv, "c"), "-o", exe,
                    os.path.join(ROOT, "tests", "hvhost.cpp")] + srcs, check=True)
    allok = True
    for name, params, srckw in CASES:
        raw = os.path.join(out, f"{name}.f32")
        r = subprocess.run([exe, raw, "0.6", "0.3"] + [f"{k}={v}" for k, v in params.items()],
                           capture_output=True, text=True, check=True)
        nin, nout = map(int, r.stdout.split())
        x = np.fromfile(raw, dtype="<f4").reshape(-1, nout + 1).astype(float)
        t0 = int(np.argmax(np.abs(x[:, -1])))
        ps, exp = model(S, srckw)
        gmax = max(max(abs(g) for _, g in exp), 1e-12)
        wg = wd = 0.0
        for j, (de, ge) in enumerate(exp):
            y = x[:, j]
            k = int(np.argmax(np.abs(y)))
            lo, hi = max(k - 6, 0), k + 7
            gm = y[lo:hi].sum()
            wg = max(wg, abs(gm - ge) / gmax)
            if abs(ge) / gmax > 1e-3:
                dm = ((np.arange(lo, hi) * y[lo:hi]).sum() / gm - t0) / SR * 1000
                wd = max(wd, abs(dm - de))
        ok = wg < 2e-3 and wd < 0.05 and np.all(np.isfinite(x))
        allok &= ok
        print(f"{'PASS' if ok else 'FAIL'} hvcc {setup:10s} {name:15s} sigma={ps[0]:+d} "
              f"max|dgain|={wg:.1e} (rel) max|ddelay|={wd:.4f} ms")
    sys.exit(0 if allok else 1)


if __name__ == "__main__":
    main()
