#!/usr/bin/env python3
"""The hybrid in Pd (roadmap item 14): an impulse through wfs.mcsystem~ with setups/modules8sub.json (with the
subwoofers and the hybrid, prefilter off), every speaker's response compared in the frequency domain with
tools/wfsmodel.py:

* array speakers: a exp(-j w d) HP_sub(f) (LP_h(f) w_lf + HP_h(f) w_hf) from 200 Hz to 5 kHz - the hybrid's crossover,
  the array's gain with the plain selection in the low band and the window / VBAP pair in the high band
* subwoofers:     g LP_sub(f) exp(-j w d), 20 to 100 Hz, as without the hybrid
* the hybrid off (the default, or 'hybrid on 0'): plain WFS

    venv/bin/python tests/hybpdtest.py          (PD=/path/to/pd)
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

FH, RH = 1500.0, 0.25
# name, messages ("!" = a system message), model source, hybrid state (mode, on)
CASES = [
    ("window point", ["!sweet 0 0 0.5 0.3", f"!hybrid {FH:g} {RH:g} 0", "!hybrid on 1", "pos 0.3 4 0"], dict(pos=(0.3, 4.0, 0.0)), ("window", True)),
    ("window plane", ["!sweet 0 0 0.5 0.3", f"!hybrid {FH:g} {RH:g} 0", "!hybrid on 1", "type 3", "pos 2 3 0"],
     dict(pos=(2.0, 3.0, 0.0), type=M.TYPE_PLANE), ("window", True)),
    ("window focused", ["!sweet 0 0 0.5 0.3", f"!hybrid {FH:g} {RH:g} 0", "!hybrid on 1", "type 2", "pos 0.3 0.5 0"],
     dict(pos=(0.3, 0.5, 0.0), type=M.TYPE_FOCUS), ("window", True)),
    ("hybrid off", ["!sweet 0 0 0.5 0.3", f"!hybrid {FH:g} {RH:g} 0", "pos 0.3 4 0"], dict(pos=(0.3, 4.0, 0.0)), ("window", False)),
    ("on, then off", ["!sweet 0 0 0.5 0.3", f"!hybrid {FH:g} {RH:g} 0", "!hybrid on 1", "!hybrid on 0", "pos 0.3 4 0"],
     dict(pos=(0.3, 4.0, 0.0)), ("window", False)),
]
BANDS = {False: (200.0, 5000.0), True: (20.0, 100.0)}  # (the 4-point interpolation of tapmatrix~ loses level above ~6 kHz)  # array, sub


def compare(S, ref, x, srckw, mode, on):
    g, spks = M.from_setup(S)
    p = M.source_params(g, M.Source(**srckw))
    hy = M.Hybrid(FH, M.SweetSpot((0.0, 0.0, 0.0), RH, 0.3), mode)
    taps = [M.tap(p, sp) for sp in spks]
    gmax = {b: max([abs(t[1]) for t, sp in zip(taps, spks) if sp.sub == b] or [1e-12]) for b in (False, True)}
    R = np.fft.rfft(ref)
    f = np.fft.rfftfreq(len(ref), 1 / SR)
    Y = np.fft.rfft(x, axis=0) / R[:, None]
    lp_s, hp_s = M.crossover_sections(g.xover, SR, False), M.crossover_sections(g.xover, SR, True)
    LPs = np.array([M.biquad_response(lp_s, v, SR) if v > 0 else 0j for v in f])
    HPs = np.array([M.biquad_response(hp_s, v, SR) if v > 0 else 0j for v in f])
    LPh = np.array([M.hybrid_bands(hy, v)[0] if v > 0 else 0j for v in f])
    HPh = np.array([M.hybrid_bands(hy, v)[1] if v > 0 else 0j for v in f])
    vb, vbb = M.vbap_gains(g, p, spks) if mode == "vbap" and not g.dim else (None, 0.0)
    best = None
    for blocks in range(0, 24):
        lat = blocks * 64 / SR * 1000
        worst, where = 0.0, None
        for j, ((d, a), sp) in enumerate(zip(taps, spks)):
            lo, hi = BANDS[sp.sub]
            k = (f >= lo) & (f <= hi)
            if sp.sub:
                H = LPs[k] * a
            elif not on:
                H = HPs[k] * a
            else:
                wl = M.sweet_window(p, sp, None)
                ah = vbb * vb[j] + (1.0 - vbb) * a * wl if vb is not None else a * min(wl, M.sweet_window(p, sp, hy.spot))
                H = HPs[k] * (LPh[k] * a * wl + HPh[k] * ah)
            want = H * np.exp(-2j * np.pi * f[k] * (d + lat) / 1000)
            e = float(np.max(np.abs(Y[k, j] - want))) / gmax[sp.sub]
            if e > worst:
                worst, where = e, j
        if best is None or worst < best[0]:
            best = (worst, blocks, where)
    return best, spks


def main():
    spec = json.load(open(os.path.join(ROOT, "setups", "modules8sub.json")))
    spec["prefilter"] = {"type": "off"}
    spec["hybrid"] = {"freq": FH, "radius": RH, "mode": "window"}
    S = wfsgen.build_setup(spec)
    ok = True
    for name, msgs, srckw, (mode, on) in CASES:
        ref, x, errs = run(S, msgs, "hy-" + name.replace(" ", "-").replace(",", ""))
        (worst, blocks, j), spks = compare(S, ref, x, srckw, mode, on)
        good = worst < 1e-2 and not errs
        ok &= good
        print(f"{'PASS' if good else 'FAIL'} {name}: worst deviation {worst:.1e} of the band's largest gain "
              f"(speaker {j}{', a sub' if spks[j].sub else ''}), latency {blocks} blocks")
        if errs:
            print("   pd output:", *errs[:8], sep="\n     ")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
