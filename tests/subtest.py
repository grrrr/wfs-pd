#!/usr/bin/env python3
"""Subwoofers in tools/wfsmodel.py and tools/wfsgen.py (stdlib only, no Pd).

* the Linkwitz-Riley crossover: low + high pass = allpass, both -6 dB at the crossover frequency
* the generator: subs are not part of the WFS geometry (hull, spacing, rmin as without them), they get the
  next channels, the "xover" and "sub" messages
* at ref every sub arrives with the WFS wave front (delay + r_s / c = T) and the subs together give the
  virtual source's amplitude A there
* at ref the two bands add up: the level with subs and crossover stays within a few dB of plain WFS from
  40 to 400 Hz, without a notch at the crossover, for point, focused and plane sources
"""

from __future__ import annotations

import cmath
import json
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import wfsgen  # noqa: E402
import wfsmodel as M  # noqa: E402

ok = True


def check(cond, msg):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + msg)


def db(v):
    return 20 * math.log10(max(abs(v), 1e-12))


# crossover
SR, FX = 48000.0, 120.0
lp, hp = M.crossover_sections(FX, SR, False), M.crossover_sections(FX, SR, True)
worst = max(abs(abs(M.biquad_response(lp, f, SR) + M.biquad_response(hp, f, SR)) - 1)
            for f in [10 * 1.05 ** k for k in range(120)])
check(worst < 1e-9, f"LR4: |LP + HP| = 1 (allpass), worst deviation {worst:.1e}")
check(abs(db(M.biquad_response(lp, FX, SR)) + 6.02) < 0.01 and abs(db(M.biquad_response(hp, FX, SR)) + 6.02) < 0.01,
      "LR4: both bands -6 dB at the crossover frequency")
check(db(M.biquad_response(lp, 8 * FX, SR)) < -70 and db(M.biquad_response(hp, FX / 8, SR)) < -70,
      "LR4: 24 dB/octave (below -70 dB three octaves away)")

# generator
spec = json.load(open(os.path.join(ROOT, "setups", "modules8sub.json")))
S = wfsgen.build_setup(spec)
plain = wfsgen.build_setup(dict(spec, arrays=spec["arrays"][:1]))
subs = [i for i, sp in enumerate(S["spk"]) if sp.sub]
check(len(subs) == 4 and [S["spk"][i].channel for i in subs] == [65, 66, 67, 68],
      f"generator: 4 subs on channels {[S['spk'][i].channel for i in subs]}")
check(S["planes"] == plain["planes"] and S["spacing"] == plain["spacing"] and S["rmin"] == plain["rmin"]
      and S["pf"] == plain["pf"], "generator: hull, spacing, rmin and prefilter as without the subs")
msgs = wfsgen.config_messages(S)
check("xover 120 0.5" in msgs and all(f"sub {i} 0" in msgs for i in subs) and S["d0"] >= 1000 / S["c"] * 2 * 1.3 * math.sqrt(2),
      f"generator: xover and sub messages, latency {S['d0']:g} ms covers the subs")
check(not any(m.startswith(("xover", "sub ")) for m in wfsgen.config_messages(plain)),
      "generator: no xover / sub messages without subs")

# alignment and level at ref
g, spks = M.from_setup(S)
g0, spks0 = M.from_setup(plain)
SOURCES = [("point 4 m", M.TYPE_POINT, (0.3, 4.0, 0.0)), ("point 2 m, side", M.TYPE_POINT, (-2.0, 0.5, 0.0)),
           ("focused", M.TYPE_FOCUS, (0.3, 0.5, 0.0)), ("plane", M.TYPE_PLANE, (2.0, 3.0, 0.0))]
for name, typ, pos in SOURCES:
    p = M.source_params(g, M.Source(pos=pos, type=typ))
    K, A, T = p[10], p[14], p[15]
    arr = [M.tap(p, sp)[0] + K * sp.r2 for sp in spks if sp.sub]
    amp = sum(M.tap(p, sp)[1] / (4 * math.pi * sp.r2) for sp in spks if sp.sub)
    check(max(abs(t - T) for t in arr) < 1e-9 and abs(amp / A - 1) < 1e-9,
          f"{name}: subs arrive at ref at T = {T:.2f} ms with amplitude A = {A:.3f}")
    # the subs alone at ref, far below the crossover: A, in phase with the wave front at T
    ps = sum(M.tap(p, sp)[1] * cmath.exp(-1j * 2 * math.pi * 20 * (M.tap(p, sp)[0] - g.d0) / 1000)
             * cmath.exp(-1j * 2 * math.pi * 20 / g.c * sp.r2) / (4 * math.pi * sp.r2) for sp in spks if sp.sub)
    want = A * cmath.exp(-1j * 2 * math.pi * 20 * (T - g.d0) / 1000)
    check(abs(ps - want) < 1e-9 * A, f"{name}: the subs' field at ref = A exp(-j w (T - d0))")
    p0 = M.source_params(g0, M.Source(pos=pos, type=typ))
    dev = [db(M.field(g, spks, p, g.ref, f)) - db(M.field(g0, spks0, p0, g0.ref, f))
           for f in (40, 60, 80, 100, 120, 150, 200, 300, 400)]
    check(max(abs(d) for d in dev) < 3.0,
          f"{name}: level at ref with subs re plain WFS, 40..400 Hz: " + " ".join(f"{d:+.1f}" for d in dev) + " dB")

# directional subs: still A at ref (the generator compensates the pattern), less behind them
def subs_only(spec_arr):
    sp = json.loads(json.dumps(spec))
    sp["arrays"][1].update(spec_arr)
    S2 = wfsgen.build_setup(sp)
    g2, k2 = M.from_setup(S2)
    return S2, g2, k2


p = None
for name, extra in (("cardioid facing ref", {"directivity": "cardioid"}),
                    ("supercardioid facing +x+y (one sub's rear lobe to ref)", {"directivity": "supercardioid", "facing": -45}),
                    ("a = 0.3, explicit normals", {"directivity": 0.3, "normals": [[0, -1, 0]] * 4})):
    S2, g2, k2 = subs_only(extra)
    p = M.source_params(g2, M.Source(pos=(0.3, 4.0, 0.0)))
    A, T = p[14], p[15]
    subs2 = [sp for sp in k2 if sp.sub]
    ps = M.field(g2, subs2, p, g2.ref, 20.0)
    want = A * cmath.exp(-1j * 2 * math.pi * 20 * (T - g2.d0) / 1000) * M.biquad_response(
        M.crossover_sections(g2.xover, 48000.0, False), 20.0, 48000.0)
    check(abs(ps - want) < 1e-6 * A, f"{name}: the subs still give A at ref ({abs(ps):.4f} vs {abs(want):.4f})")
S1, g1, k1 = subs_only({"directivity": "omni"})
S2, g2, k2 = subs_only({"directivity": "cardioid"})
p1, p2 = M.source_params(g1, M.Source(pos=(0.3, 4.0, 0.0))), M.source_params(g2, M.Source(pos=(0.3, 4.0, 0.0)))


def level(g_, k_, p_, r, f, n):
    """mean square level [dB] of the subs' field on a circle of radius r around ref"""
    v = [abs(M.field(g_, [sp for sp in k_ if sp.sub], p_, (r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n), 0.0), f)) ** 2
         for i in range(n)]
    return 10 * math.log10(sum(v) / n)


dout = [level(g2, k2, p2, 2.6, f, 72) - level(g1, k1, p1, 2.6, f, 72) for f in (40, 60, 90)]
din = [level(g2, k2, p2, 0.6, f, 36) - level(g1, k1, p1, 0.6, f, 36) for f in (40, 60, 90)]
check(max(dout) < -3 and max(abs(v) for v in din) < 0.5,
      "cardioid subs re omni at 40/60/90 Hz: outside (r 2.6 m) " + " ".join(f"{v:+.1f}" for v in dout)
      + " dB, inside (r 0.6 m) " + " ".join(f"{v:+.1f}" for v in din) + " dB")
# direction-dependent weights (pan 0.5 in modules8sub): louder on the source's side, the sum at ref still A,
# equal for a source at ref, all equal with pan 0
subs = [sp for sp in spks if sp.sub]   # at (1.3, 1.3), (-1.3, 1.3), (-1.3, -1.3), (1.3, -1.3)
wf = [M.sub_weight(M.source_params(g, M.Source(pos=(0.0, 4.0, 0.0))), sp) for sp in subs]
wc = [M.sub_weight(M.source_params(g, M.Source(pos=(0.0, 0.0, 0.0))), sp) for sp in subs]
wp = [M.sub_weight(M.source_params(g, M.Source(pos=(-3.0, 0.0, 0.0), type=M.TYPE_PLANE)), sp) for sp in subs]
check(abs(sum(wf) - 4) < 1e-9 and min(wf[:2]) > 1.6 and max(wf[2:]) < 0.3 and all(abs(v - 1) < 1e-9 for v in wc)
      and min(wp[1:3]) > 1.6 and max(wp[0], wp[3]) < 0.3,
      "pan 0.5: source in front " + " ".join(f"{20 * math.log10(v):+.1f}" for v in wf)
      + " dB re equal, at ref all equal, plane wave from the left " + " ".join(f"{20 * math.log10(v):+.1f}" for v in wp))
S0, g0, k0 = subs_only({})
spec_np = json.loads(json.dumps(spec)); spec_np["crossover"] = {"freq": 120}
g3, k3 = M.from_setup(wfsgen.build_setup(spec_np))
check(all(M.sub_weight(M.source_params(g3, M.Source(pos=(0.0, 4.0, 0.0))), sp) == 1 for sp in k3 if sp.sub)
      and not any(m.startswith("xover 120 ") for m in wfsgen.config_messages(wfsgen.build_setup(spec_np))),
      "pan 0 (default): all subs equal, 'xover <Hz>' without a pan value")
try:
    subs_only({"directivity": 1.5})
    check(False, "directivity outside 0..1 is refused")
except ValueError:
    check(True, "directivity outside 0..1 is refused")

sys.exit(0 if ok else 1)
