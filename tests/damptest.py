#!/usr/bin/env python3
"""Air damping (`damp`) against the model (roadmap item 11): an impulse through wfs.mcsystem~ twice, with and
without `damp`.  The ratio of the two spectra of every active speaker is the damping's response, independent of
the fractional delay and the gain: it must equal the one-pole low pass of tools/wfsmodel.py (damp_cutoff,
damp_response) from 200 Hz to 12 kHz.  Plane waves must not be damped.

    venv/bin/python tests/damptest.py          (PD=/path/to/pd)
"""

from __future__ import annotations

import json
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wfsgen  # noqa: E402
import wfsmodel as M  # noqa: E402
from pdtest import SR  # noqa: E402
from subpdtest import run  # noqa: E402

# name, messages, model source
CASES = [
    ("point 4 m, damp 1.5", ["pos 0.3 4 0", "damp 1.5"], dict(pos=(0.3, 4.0, 0.0), damp=1.5)),
    ("point 2 m, damp 2", ["pos -0.5 2 0", "damp 2"], dict(pos=(-0.5, 2.0, 0.0), damp=2.0)),
    ("focused, damp 1.5", ["type 2", "pos 0.3 0.5 0", "damp 1.5"], dict(pos=(0.3, 0.5, 0.0), type=M.TYPE_FOCUS, damp=1.5)),
    ("plane, damp 2 (off)", ["type 3", "pos 2 3 0", "damp 2"], dict(pos=(2.0, 3.0, 0.0), type=M.TYPE_PLANE, damp=2.0)),
]


def main():
    spec = json.load(open(os.path.join(ROOT, "setups", "modules8.json")))
    spec["prefilter"] = {"type": "off"}
    S = wfsgen.build_setup(spec)
    g, spks = M.from_setup(S)
    ok = True
    for name, msgs, kw in CASES:
        base = [m for m in msgs if not m.startswith("damp")]
        ref0, x0, e0 = run(S, base, "damp-off")
        ref1, x1, e1 = run(S, msgs, "damp-on")
        n = min(len(x0), len(x1))
        f = np.fft.rfftfreq(n, 1 / SR)
        k = (f >= 200) & (f <= 12000)
        fc = M.damp_cutoff(g, M.Source(**kw))
        want = np.array([M.damp_response(fc, v, SR) for v in f[k]])
        X0, X1 = np.fft.rfft(x0[:n], axis=0)[k], np.fft.rfft(x1[:n], axis=0)[k]
        p = M.source_params(g, M.Source(**kw))
        taps = [M.tap(p, sp) for sp in spks]
        gmax = max(abs(a) for _, a in taps)
        worst, where, used = 0.0, None, 0
        for j, (_, a) in enumerate(taps):
            if abs(a) < 0.1 * gmax:      # loud speakers only: the ratio of two tiny spectra is noise
                continue
            used += 1
            r = X1[:, j] / X0[:, j]
            e = float(np.max(np.abs(r - want)))
            if e > worst:
                worst, where = e, j
        good = worst < 2e-2 and used > 0 and not e0 and not e1
        ok &= good
        print(f"{'PASS' if good else 'FAIL'} {name}: cutoff {fc:.0f} Hz, worst |ratio - model| {worst:.1e} "
              f"(speaker {where}, {used} speakers)")
        for e in (e0 + e1)[:6]:
            print("   pd output:", e)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
