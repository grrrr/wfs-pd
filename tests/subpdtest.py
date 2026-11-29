#!/usr/bin/env python3
"""Subwoofers in Pd: an impulse through wfs.mcsystem~ with setups/modules8sub.json (prefilter off), every
speaker's response compared in the frequency domain with tools/wfsmodel.py:

* array speakers: g * HP(f) * exp(-j w d) from 300 Hz to 3 kHz (HP: the crossover's high pass)
* subwoofers:     g * LP(f) * exp(-j w d) from 20 to 100 Hz (LP: its low pass; d, g from sub_tap)

with the engine's latency (whole blocks) taken from the best fit.  Also: modules8 without subwoofers still
gives plain WFS, flat down to 30 Hz (no crossover).

    venv/bin/python tests/subpdtest.py          (PD=/path/to/pd)
"""

from __future__ import annotations

import cmath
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
from pdtest import PD, SR, T_IMP, build_patch, read_wav_float  # noqa: E402

CASES = [
    ("point 4 m", ["pos 0.3 4 0"], dict(pos=(0.3, 4.0, 0.0))),
    ("point at the side", ["pos -2 0.5 0"], dict(pos=(-2.0, 0.5, 0.0))),
    ("focused", ["type 2", "pos 0.3 0.5 0"], dict(pos=(0.3, 0.5, 0.0), type=M.TYPE_FOCUS)),
    ("plane", ["type 3", "pos 2 3 0"], dict(pos=(2.0, 3.0, 0.0), type=M.TYPE_PLANE)),
]
BANDS = {False: (300.0, 3000.0), True: (20.0, 100.0)}  # array, sub


def run(S, msgs, name, second=None):
    """second: a setup written to setupB.wfs.txt (for a "!load setupB.wfs.txt" in msgs)."""
    out = os.path.join(ROOT, "build", "test", f"sub-{name}")
    os.makedirs(out, exist_ok=True)
    wfsgen.write_txt(S, os.path.join(out, "setup.wfs.txt"))
    if second:
        wfsgen.write_txt(second, os.path.join(out, "setupB.wfs.txt"))
    wav = os.path.join(out, "out")
    for old in glob.glob(wav + ".*.wav"):
        os.remove(old)
    patch = os.path.join(out, "case.pd")
    build_patch(S, msgs, patch, wav)
    r = subprocess.run([PD, "-nogui", "-noaudio", "-batch", "-r", str(SR), "-stderr", "-path",
                        os.path.join(ROOT, "lib"), patch], capture_output=True, text=True, timeout=120)
    errs = [ln for ln in (r.stdout + r.stderr).splitlines()
            if ln.strip() and not any(k in ln for k in ("declare", "realloc called", "biggest amplitude",
                                                        "pd-watchdog", "pdlua", "lua version", "priority"))]
    parts = [read_wav_float(f"{wav}.{c}.wav") for c in range((len(S["spk"]) + 31) // 32)]
    n = min(len(q) for q in parts)
    return parts[0][:n, -1], np.concatenate([q[:n, :-1] for q in parts], axis=1), errs


def compare(S, ref, x, srckw, first=0, ss=None):
    """Worst relative deviation over the speakers first .. first + x.shape[1] - 1 in their bands, at the best
    whole-block latency (ss: an optional sweet spot)."""
    g, spks = M.from_setup(S)
    spks = spks[first:first + x.shape[1]]
    src = M.Source(**srckw)
    p = M.source_params(g, src)
    dirv = None if src.dirpat == 1.0 else (src.dirpat, *src.dirfacing)  # a directional source (array speakers only)
    taps = [(d, a * M.sweet_window(p, sp, ss)) for (d, a), sp in ((M.tap(p, sp, dirv), sp) for sp in spks)]
    gmax = {b: max([abs(t[1]) for t, sp in zip(taps, spks) if sp.sub == b] or [1e-12]) for b in (False, True)}
    R = np.fft.rfft(ref)
    f = np.fft.rfftfreq(len(ref), 1 / SR)
    Y = np.fft.rfft(x, axis=0) / R[:, None]
    lp, hp = M.crossover_sections(g.xover, SR, False), M.crossover_sections(g.xover, SR, True)
    H = {b: np.array([M.biquad_response(lp if b else hp, v, SR) if v > 0 else 0j for v in f]) for b in (False, True)}
    best = None
    for blocks in range(0, 24):  # wfs.pdsystem~ adds 8 blocks
        lat = blocks * 64 / SR * 1000
        worst, where = 0.0, None
        for j, ((d, a), sp) in enumerate(zip(taps, spks)):
            lo, hi = BANDS[sp.sub]
            k = (f >= lo) & (f <= hi)
            want = a * H[sp.sub][k] * np.exp(-2j * np.pi * f[k] * (d + lat) / 1000)
            e = float(np.max(np.abs(Y[k, j] - want))) / gmax[sp.sub]
            if e > worst:
                worst, where = e, j
        if best is None or worst < best[0]:
            best = (worst, blocks, where)
    return best, taps, spks


def main():
    spec = json.load(open(os.path.join(ROOT, "setups", "modules8sub.json")))
    spec["prefilter"] = {"type": "off"}
    S = wfsgen.build_setup(spec)
    ok = True
    for name, msgs, srckw in CASES:
        ref, x, errs = run(S, msgs, name.replace(" ", "-"))
        (worst, blocks, j), taps, spks = compare(S, ref, x, srckw)
        sub_level = max(float(np.max(np.abs(x[:, i]))) for i, sp in enumerate(spks) if sp.sub)
        good = worst < 1e-2 and not errs and sub_level > 0
        ok &= good
        print(f"{'PASS' if good else 'FAIL'} {name}: worst deviation {worst:.1e} of the band's largest gain "
              f"(speaker {j}{', a sub' if spks[j].sub else ''}), latency {blocks} blocks, sub peak {sub_level:.3f}")
        if errs:
            print("   pd output:", *errs[:8], sep="\n     ")
    # without subs: the plain modules8 (no xover / sub lines) must give plain WFS, no low band
    spec0 = json.load(open(os.path.join(ROOT, "setups", "modules8.json")))
    spec0["prefilter"] = {"type": "off"}
    S0 = wfsgen.build_setup(spec0)
    ref, x, errs = run(S0, ["pos 0.3 4 0"], "nosub")
    g, spks = M.from_setup(S0)
    p = M.source_params(g, M.Source(pos=(0.3, 4.0, 0.0)))
    R = np.fft.rfft(ref)
    f = np.fft.rfftfreq(len(ref), 1 / SR)
    Y = np.fft.rfft(x, axis=0) / R[:, None]
    k = (f >= 30) & (f <= 3000)
    taps = [M.tap(p, sp) for sp in spks]
    gm = max(abs(a) for _, a in taps)
    worst = min(max(float(np.max(np.abs(Y[k, j] - a * np.exp(-2j * np.pi * f[k] * (d + b * 64 / SR * 1000) / 1000)))) / gm
                    for j, (d, a) in enumerate(taps)) for b in range(6))
    good = worst < 1e-2 and not errs
    ok &= good
    print(f"{'PASS' if good else 'FAIL'} without subwoofers: plain WFS, flat from 30 Hz (worst {worst:.1e})")
    # with subwoofers first, then the same speakers without (the subs as array speakers): the same number of
    # speakers, but the engine must be rebuilt without the low band, the sub tables cleared, the crossover off
    specB = json.loads(json.dumps(spec))
    del specB["arrays"][1]["role"]
    SB = wfsgen.build_setup(specB)
    ref, x, errs = run(S, ["!load setupB.wfs.txt", "pos 0.3 4 0"], "sub-then-none", second=SB)
    (worst, blocks, j), _, _ = compare(SB, ref, x, dict(pos=(0.3, 4.0, 0.0)))
    good = worst < 1e-2 and not errs and not SB["xover"] and len(SB["spk"]) == len(S["spk"])
    ok &= good
    print(f"{'PASS' if good else 'FAIL'} subwoofers, then the same speakers without: rebuilt as plain WFS "
          f"(worst {worst:.1e}, speaker {j})")
    if errs:
        print("   pd output:", *errs[:8], sep="\n     ")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
