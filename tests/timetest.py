#!/usr/bin/env python3
"""Time course of a moving source against the model (roadmap item 11): a DC input through wfs.mcsystem~, so
every speaker's output is its gain over time.  A sequence of position messages (one every 400 ms), each with
the model's expectation:

* ramp  : the gains go linearly from the old to the new values in `ramp` ms, no dip (small delay change)
* dip   : the gains fade to 0 and up to the new values in 2 * xfade ms (jumps, doppler 0, normal <-> focused)
* rampx : with `xfademode 1` (the default; the two readers of tapmatrix~) a jump is a crossfade over xfade ms, linear, no dip
* the auto type's switch at the array (default `hyst` 0): a source inside the listening area is focused at once
  (no silent band), deeper it stays focused (ramp); on its way back it stays focused until it is outside

and the gains after the transition equal the model's (`source_params`, `tap`) with its sigma state.

    venv/bin/python tests/timetest.py          (PD=/path/to/pd)
"""

from __future__ import annotations

import glob
import os
import subprocess
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import json  # noqa: E402

import wfsgen  # noqa: E402
import wfsmodel as M  # noqa: E402
from pdpatch import Patch  # noqa: E402
from pdtest import PD, SR, read_wav_float, recorder  # noqa: E402

T0, DT = 0.3, 0.4  # s: first event, spacing


def find_hd(g, x, lo, hi, target):
    """y in [lo, hi] (hull distance decreasing with y) where the hull distance is `target`."""
    for _ in range(60):
        mid = (lo + hi) / 2
        if M.hull_distance(g, (x, mid, 0.0)) > target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def main():
    spec = json.load(open(os.path.join(ROOT, "setups", "ring16.json")))
    spec["prefilter"] = {"type": "off"}
    S = wfsgen.build_setup(spec)
    g, spks = M.from_setup(S)
    x0 = 0.13
    ya = find_hd(g, x0, 0.0, 3.0, 0.1)   # 0.1 m inside
    yb = find_hd(g, x0, 0.0, 3.0, 0.3)                      # 0.3 m inside
    yo = find_hd(g, x0, 0.0, 3.0, -0.3)                     # 0.3 m outside
    # (messages, new position, expected kind, label)
    ev = [
        (["pos 1.5 3.5 0"], "ramp", "small move"),
        (["doppler 0", "pos 0.3 3 0"], "rampx", "default (xfademode 1): jump = crossfade"),
        (["!xfademode 0", "pos 0.3 4 0"], "dip", "xfademode 0: dip-and-jump"),
        (["xfade 20", "doppler 0", "pos 1.5 3.5 0"], "dip40", "xfade 20"),
        (["doppler 1", "xfade 10", "pos 0.3 9 0"], "dip", "large jump (delay change > ramp * maxdoppler)"),
        (["ramp 40", "pos 0.3 4 0"], "ramp40", "ramp 40"),
        (["ramp 20", f"pos {x0} {yo + 0.0} 0"], "ramp?", "to just outside"),
        (["pos %g %g 0" % (x0, ya)], "dip", "0.1 m inside: focused at once (no silent band)"),
        (["pos %g %g 0" % (x0, yb)], "ramp", "deeper inside: stays focused"),
        (["pos %g %g 0" % (x0, ya)], "ramp", "back to 0.1 m: still focused"),
        (["pos %g %g 0" % (x0, yo)], "dip", "outside: normal again"),
        # xfademode 1: tapmatrix~'s two readers: a jump is a crossfade over xfade ms, without a dip
        (["!xfademode 1", "doppler 0", "pos 0.3 3 0"], "rampx", "xfademode 1: first jump (two xfades in one block)"),
        (["pos 0.3 4 0"], "rampx", "xfademode 1: doppler 0 jump = crossfade"),
        (["pos %g %g 0" % (x0, yb)], "rampx", "xfademode 1: 0.3 m inside: focused, crossfade"),
        (["!xfademode 0", "pos 0.3 4 0"], "dip", "xfademode 0: dip-and-jump again"),
    ]
    # the abstraction fallback of tapmatrix~ has no second reader: the crossfades need the compiled external
    if not glob.glob(os.path.join(ROOT, "ext", "tapmatrix", "tapmatrix~.pd_*")) and \
            not glob.glob(os.path.join(ROOT, "ext", "tapmatrix", "tapmatrix~.*.so")):
        print("SKIP rampx (xfademode 1): no compiled tapmatrix~ external in ext/tapmatrix")
        ev = [e for e in ev if e[1] != "rampx" and not any("xfademode 1" in m for m in e[0])]
    out = os.path.join(ROOT, "build", "test", "time")
    os.makedirs(out, exist_ok=True)
    wfsgen.write_txt(S, os.path.join(out, "setup.wfs.txt"))
    nspk = len(S["spk"])
    dur = T0 + DT * len(ev) + 0.2
    p = Patch(1200, 800)
    sysm = p.obj(10, 40, f"wfs.mcsystem~ wfs 1 {nspk} {S['maxdelay']}")
    lb = p.obj(10, 10, "loadbang")
    ld = p.msg(100, 10, "load setup.wfs.txt")
    p.connect(lb, 0, ld, 0)
    p.connect(ld, 0, sysm, 0)
    d = p.obj(300, 10, "del 5")
    p.connect(lb, 0, d, 0)
    init = p.msg(300, 40, "src 0 pos 0.3 4 0")
    p.connect(d, 0, init, 0)
    p.connect(init, 0, sysm, 0)
    st = p.msg(500, 40, "; pd dsp 1; rec-start bang")
    p.connect(d, 0, st, 0)
    one = p.msg(300, 140, "1")
    p.connect(lb, 0, one, 0)
    sig = p.obj(300, 170, "sig~ 0")
    p.connect(one, 0, sig, 0)
    src = p.obj(300, 240, "wfs.in~ wfs 0")
    p.connect(sig, 0, src, 0)
    mon = p.obj(10, 240, "wfs.mcmon~ wfs")
    sn = p.obj(10, 270, f"snake~ out {nspk}")
    p.connect(mon, 0, sn, 0)
    tws = recorder(p, nspk, os.path.join(out, "out.wav"), dur * SR, "rec0")
    for k in range(nspk):
        p.connect(sn, k, tws[k], 0)
    for k, (msgs, _, _) in enumerate(ev):
        dk = p.obj(600, 60 + 40 * k, f"del {1000 * (T0 + DT * k):g}")
        p.connect(lb, 0, dk, 0)
        m = p.msg(760, 60 + 40 * k, ", ".join(f"src 0 {x}" if x[0] != "!" else x[1:] for x in msgs))
        p.connect(dk, 0, m, 0)
        p.connect(m, 0, sysm, 0)
    dq = p.obj(10, 600, f"del {1000 * dur + 100:g}")
    p.connect(lb, 0, dq, 0)
    q = p.msg(10, 630, "; rec-write bang; pd quit")
    p.connect(dq, 0, q, 0)
    patch = os.path.join(out, "case.pd")
    p.save(patch)
    wav = os.path.join(out, "out.wav")
    if os.path.exists(wav):
        os.remove(wav)
    r = subprocess.run([PD, "-nogui", "-noaudio", "-batch", "-r", str(SR), "-stderr", "-path",
                        os.path.join(ROOT, "lib"), patch], capture_output=True, text=True, timeout=180)
    errs = [ln for ln in (r.stdout + r.stderr).splitlines()
            if ln.strip() and not any(k in ln for k in ("declare", "realloc called", "biggest amplitude",
                                                        "pd-watchdog", "pdlua", "lua version", "priority"))]
    x = read_wav_float(wav)

    # model: the gains after each event (one Source with its state)
    s = M.Source(pos=(0.3, 4.0, 0.0))
    state = dict(ramp=20.0, xfade=10.0, doppler=1)

    def gains():
        pr = M.source_params(g, s)
        return np.array([M.tap(pr, sp) for sp in spks]), pr[0]

    prev, _ = gains()
    ok = not errs
    for e in errs[:6]:
        print("pd output:", e)
    print(f"hull distance: 0.1 m inside y={ya:.3f}, 0.3 m inside y={yb:.3f}, 0.3 m outside y={yo:.3f}")
    for k, (msgs, kind, label) in enumerate(ev):
        for m in msgs:
            if m[0] == "!":
                continue
            a = m.split()
            if a[0] == "pos":
                s.pos = (float(a[1]), float(a[2]), float(a[3]))
            elif a[0] in state:
                state[a[0]] = float(a[1])
        new, sigma = gains()
        gp, gn = prev[:, 1], new[:, 1]
        gmax = max(np.max(np.abs(gp)), np.max(np.abs(gn)))
        t = T0 + DT * k
        i0, i1 = int((t - 0.02) * SR), int((t + 0.30) * SR)
        sel = [j for j in range(nspk) if max(abs(gp[j]), abs(gn[j])) > 0.3 * gmax]
        if kind.startswith("ramp"):
            sel = [j for j in sel if abs(gp[j] - gn[j]) > 0.08 * gmax]
        both = [j for j in range(nspk) if min(abs(gp[j]), abs(gn[j])) > 0.3 * gmax]
        durs, mins, devs, fin = [], [], [], 0.0
        for j in sel:
            env = x[i0:i1, j].astype(float)
            if kind.startswith("dip") and both:
                if j not in both:
                    continue
                low = np.nonzero(np.abs(env) < 0.5 * min(abs(gp[j]), abs(gn[j])))[0]   # half depth: width = xfade
                durs.append((low[-1] - low[0] + 1) / SR * 1000 if len(low) else 0.0)
                mins.append(float(np.min(np.abs(env))) / gmax)
                fin = max(fin, float(np.max(np.abs(x[int((t + 0.25) * SR):int((t + 0.30) * SR), j] - gn[j]))) / gmax)
                continue
            th = 0.05 * abs(gn[j] - gp[j]) if kind.startswith("ramp") else 0.03 * gmax   # ramp: relative to its own step
            moved = np.nonzero(np.abs(env - gp[j]) > th)[0]
            if len(moved) == 0:
                durs.append(0.0)
                continue
            a_ = moved[0]
            left = np.nonzero(np.abs(env - gn[j]) > th)[0]
            b_ = left[-1] + 1 if len(left) else a_
            durs.append((b_ - a_) / SR * 1000 / (0.9 if kind.startswith("ramp") else 1.0))
            seg = env[a_:b_ + 1]
            mins.append(float(np.min(np.abs(seg))) / gmax if kind.startswith("dip") else
                        float(np.min(np.minimum(seg - min(gp[j], gn[j]), 0.0))) / gmax)
            if kind.startswith("ramp") and b_ - a_ > 8:   # linear: against the line between the two 3 % points
                ln = np.linspace(env[a_], env[min(b_, len(env) - 1)], b_ - a_ + 1)
                devs.append(float(np.max(np.abs(seg - ln))) / gmax)
            fin = max(fin, float(np.max(np.abs(x[int((t + 0.25) * SR):int((t + 0.30) * SR), j] - gn[j]))) / gmax)
        dmin, dmax = (min(durs), max(durs)) if durs else (0, 0)
        fx = {"ramp": state["ramp"], "ramp40": state["ramp"], "ramp?": state["ramp"], "rampx": state["xfade"],
              "dip": 2 * state["xfade"], "dip40": 2 * state["xfade"]}[kind]
        if kind.startswith("dip") and both:
            fx /= 2          # half-depth width of the dip = xfade
        tol = max(4.0, 0.3 * fx)   # a dip's half-depth width falls short of xfade when the gains before and after differ
        good = bool(sel) and abs(dmin - fx) < tol and abs(dmax - fx) < tol and fin < 2e-3
        if kind.startswith("dip"):
            good &= bool(mins) and max(mins) < 0.05
            exp_dip = True
        else:
            good &= not mins or min(mins) > -0.03
            good &= not devs or max(devs) < 0.05
        if kind == "ramp?":
            good = fin < 2e-3
        ok &= good
        print(f"{'PASS' if good else 'FAIL'} {label}: {kind}, {len(sel)} speakers, transition {dmin:.1f}..{dmax:.1f} ms "
              f"(expected {fx:g}), final dev {fin:.1e}, sigma {sigma:+d}"
              + (f", min {max(mins):.3f} of max gain" if kind.startswith("dip") and mins else "")
              + (f", linearity {max(devs):.3f}" if devs else "") + (f", undershoot {min(mins):.3f}" if mins and not kind.startswith("dip") else ""))
        prev = new
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
