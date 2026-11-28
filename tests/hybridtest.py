#!/usr/bin/env python3
"""The hybrid (local WFS in the high band) of tools/wfsmodel.py: stdlib only, no Pd.

* a window that keeps every speaker gives the plain field times the crossover's allpass (LP + HP)
* far below the crossover it is the plain field, far above it the windowed field
* the subwoofers are not touched by it
* the claim behind it (modules8, point source 4 m, disc r 0.5 m, crossover 1.5 kHz, high-band radius 0.25 m):
  from 3 to 4 kHz the error to the wanted field is at least 6 dB smaller than with plain WFS, at 500 Hz it is
  the same - where a sweet spot over the whole band costs at least 3 dB there
"""

from __future__ import annotations

import cmath
import json
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import aliasing  # noqa: E402
import wfsmodel as M  # noqa: E402

ok = True


def check(cond, msg):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + msg)


S, g, spks = aliasing.model(json.load(open(os.path.join(ROOT, "setups", "modules8.json"))))
p = M.source_params(g, M.Source(pos=(0.3, 4.0, 0.0)))
pts = [(0.3, 0.2, 0.0), (-0.4, 0.1, 0.0), (0.0, -0.5, 0.0), (0.2, 0.4, 0.0)]
FH = 1500.0


def rel(a, b):
    return abs(a - b) / max(abs(b), 1e-12)


# a window that keeps everything: the plain field x the allpass
hy = M.Hybrid(FH, M.SweetSpot((0.0, 0.0, 0.0), 100.0, 0.3))
worst = 0.0
for f in (200.0, 1500.0, 4000.0):
    lp, hp = M.hybrid_bands(hy, f)
    worst = max(worst, max(rel(M.field(g, spks, p, x, f, hy=hy), (lp + hp) * M.field(g, spks, p, x, f)) for x in pts))
check(worst < 1e-9, f"hybrid with a window that keeps all speakers = plain field x allpass (worst {worst:.1e})")
lp, hp = M.hybrid_bands(hy, FH)
check(abs(abs(lp + hp) - 1) < 1e-9 and abs(abs(lp) - 0.5) < 1e-3 and abs(abs(hp) - 0.5) < 1e-3,
      "crossover: |LP + HP| = 1, both -6 dB at the crossover frequency")

# far below / above the crossover
hy = M.Hybrid(FH, M.SweetSpot((0.0, 0.0, 0.0), 0.25, 0.3))
f = 150.0
lp, hp = M.hybrid_bands(hy, f)
e = max(rel(M.field(g, spks, p, x, f, hy=hy), (lp + hp) * M.field(g, spks, p, x, f)) for x in pts)
check(e < 2e-3, f"{f:.0f} Hz, far below {FH:.0f} Hz: the plain field (deviation {e:.1e})")
f = 12000.0
lp, hp = M.hybrid_bands(hy, f)
e = max(rel(M.field(g, spks, p, x, f, hy=hy), (lp + hp) * M.field(g, spks, p, x, f, ss=hy.spot)) for x in pts)
check(e < 5e-2, f"{f:.0f} Hz, far above: the field of the selected speakers (deviation {e:.1e})")
# the high band never adds speakers to a sweet spot that is smaller: min of the two windows
small = M.SweetSpot((0.0, 0.0, 0.0), 0.1, 0.3)
big = M.Hybrid(FH, M.SweetSpot((0.0, 0.0, 0.0), 0.5, 0.3))
lp, hp = M.hybrid_bands(big, f)
e = max(rel(M.field(g, spks, p, x, f, ss=small, hy=big), (lp + hp) * M.field(g, spks, p, x, f, ss=small)) for x in pts)
check(e < 5e-2, f"{f:.0f} Hz with a smaller sweet spot: its selection stays (deviation {e:.1e})")

# the subwoofers are not touched
S2, g2, k2 = aliasing.model(json.load(open(os.path.join(ROOT, "setups", "modules8sub.json"))))
g2, k2 = M.from_setup(S2)
p2 = M.source_params(g2, M.Source(pos=(0.3, 4.0, 0.0)))
subs = [sp for sp in k2 if sp.sub]
same = all(M.field(g2, subs, p2, x, 60.0, hy=hy) == M.field(g2, subs, p2, x, 60.0) for x in pts)
check(same, "subwoofers: the same field with and without the hybrid")


# the claim: error to the wanted field over the disc, LS-fitted per frequency
area = [(0.05 * i, 0.05 * j, 0.0) for i in range(-10, 11) for j in range(-10, 11) if math.hypot(0.05 * i, 0.05 * j) <= 0.5]


def ideal(x, f):
    r = max(math.dist(x, p[1:4]), 1e-6)
    return cmath.exp(-2j * math.pi * f / g.c * r) / r


def error_db(f, **kw):
    P = [M.field(g, spks, p, x, f, **kw) for x in area]
    Q = [ideal(x, f) for x in area]
    a = sum(u * q.conjugate() for u, q in zip(P, Q)) / sum(abs(q) ** 2 for q in Q)
    return 10 * math.log10(max(sum(abs(u - a * q) ** 2 for u, q in zip(P, Q)) / sum(abs(a * q) ** 2 for q in Q), 1e-12))


hy = M.Hybrid(FH, M.SweetSpot((0.0, 0.0, 0.0), 0.25, 0.3))
sw = M.SweetSpot((0.0, 0.0, 0.0), 0.25, 0.3)
rows = {f: (error_db(f), error_db(f, hy=hy), error_db(f, ss=sw)) for f in (500.0, 3000.0, 4000.0)}
check(all(rows[f][0] - rows[f][1] >= 6.0 for f in (3000.0, 4000.0)),
      "error at 3 / 4 kHz, full WFS -> hybrid: "
      + ", ".join(f"{rows[f][0]:+.1f} -> {rows[f][1]:+.1f} dB" for f in (3000.0, 4000.0)))
check(abs(rows[500.0][0] - rows[500.0][1]) < 0.05 and rows[500.0][2] - rows[500.0][0] >= 3.0,
      f"error at 500 Hz: full WFS {rows[500.0][0]:+.1f}, hybrid {rows[500.0][1]:+.1f}, "
      f"sweet spot over the whole band {rows[500.0][2]:+.1f} dB")

# ---------------------------------------------------------------- VBAP mode of the high band
vh = M.Hybrid(FH, M.SweetSpot((0.0, 0.0, 0.0), 0.25, 0.3), "vbap")
c, b = M.vbap_gains(g, p, spks)
pair = [i for i, v in enumerate(c) if v]
ang = [math.atan2(spks[i].y, spks[i].x) for i in pair]
ua = math.atan2(p[2], p[1])
hpf = math.sqrt(g.fhi / g.flo)
gains_n = [c[i] * hpf / (p[14] * 4 * math.pi * spks[i].r2) for i in pair]
check(len(pair) == 2 and b == 1.0 and min(ang) <= ua <= max(ang) and abs(sum(v * v for v in gains_n) - 1) < 1e-9,
      f"VBAP: speakers {pair} bracket the source's direction, energy-normalised gains {gains_n[0]:.3f} {gains_n[1]:.3f}")
pc = M.source_params(g, M.Source(pos=(0.0, 4.0, 0.0)))
cc, _ = M.vbap_gains(g, pc, spks)
gs = [cc[i] * hpf / (pc[14] * 4 * math.pi * spks[i].r2) for i in range(len(cc)) if cc[i]]
check(len(gs) == 2 and abs(gs[0] - gs[1]) < 1e-4, "VBAP: a source straight ahead of two speakers gives both the same gain")
pl = M.source_params(g, M.Source(pos=(2.0, 3.0, 0.0), type=M.TYPE_PLANE))
cl, bl = M.vbap_gains(g, pl, spks)
ia = [i for i, v in enumerate(cl) if v]
check(bl == 1.0 and len(ia) == 2 and all(spks[i].x > 0 and spks[i].y > 0 for i in ia),
      f"VBAP: a plane wave from (2, 3) uses the speakers {ia} on that side")
pn = M.source_params(g, M.Source(pos=(0.05, 0.1, 0.0), type=M.TYPE_POINT))
cn, bn = M.vbap_gains(g, pn, spks)
check(abs(bn - math.hypot(0.05, 0.1) / 0.5) < 1e-9, f"VBAP: a source {math.hypot(0.05, 0.1):.2f} m from ref fades the pan out (b = {bn:.2f})")
cz, bz = M.vbap_gains(g, M.source_params(g, M.Source(pos=(0.0, 0.0, 0.0), type=M.TYPE_POINT)), spks)
check(bz == 0.0 and not any(cz), "VBAP: a source at ref: no pan (the plain selection)")

# the reference of the VBAP is the listening centre (the sweet spot's), not ref: with the centre at x = 0.165 m, which is the
# x of a speaker of the top module, a source straight above the centre is exactly in that speaker's direction
cen = (0.165, 0.0, 0.0)
pcn = M.source_params(g, M.Source(pos=(0.165, 4.0, 0.0)))
cr, br = M.vbap_gains(g, pcn, spks)            # seen from ref: a pair of speakers
cc2, bc = M.vbap_gains(g, pcn, spks, cen)      # seen from the centre: that one speaker
big = max(range(len(cc2)), key=lambda i: cc2[i])
dist = math.hypot(spks[big].x - cen[0], spks[big].y - cen[1])
rest = max(v for i, v in enumerate(cc2) if i != big)       # (the angles are rounded to 6 digits: the neighbour gets ~1e-7)
check(len([v for v in cr if v]) == 2 and abs(spks[big].x - 0.165) < 1e-9 and bc == 1.0
      and rest < 1e-4 * cc2[big] and abs(cc2[big] * hpf / (pcn[14] * 4 * math.pi * dist) - 1) < 1e-4,
      f"VBAP from the sweet-spot centre: source above the centre -> speaker {big} alone (from ref: a pair), "
      "gain calibrated with the distance to the centre")
fc = M.source_params(g, M.Source(pos=(0.15, 0.1, 0.0), type=M.TYPE_POINT))
check(M.vbap_gains(g, fc, spks)[1] < 0.5 and M.vbap_gains(g, fc, spks, (0.15, 0.1, 0.0))[1] == 0.0,
      "VBAP fade: a source at the centre has no pan (the plain selection), measured from the centre, not from ref")

# far below the crossover: the plain field; the level at ref of the high band (VBAP) against plain WFS, 5-8 kHz
f = 150.0
lp, hp = M.hybrid_bands(vh, f)
e = max(rel(M.field(g, spks, p, x, f, hy=vh), (lp + hp) * M.field(g, spks, p, x, f)) for x in pts)
check(e < 2e-3, f"VBAP: {f:.0f} Hz, far below the crossover: the plain field (deviation {e:.1e})")
area_c = [(0.1 * i, 0.1 * j, 0.0) for i in range(-5, 6) for j in range(-5, 6) if math.hypot(0.1 * i, 0.1 * j) <= 0.5]
ff_list = [5000.0 * 1.04 ** k for k in range(12)]
# mean power over the disc and 5-8 kHz (the plain WFS has deep interference dips at single points, ref included)
pw = lambda kw: sum(abs(M.field(g, spks, p, x, ff, **kw)) ** 2 for x in area_c for ff in ff_list)
mean_db = 10 * math.log10(pw(dict(hy=vh)) / pw({}))
check(abs(mean_db) < 4.0, f"VBAP: mean power over the disc, 5-8 kHz, against plain WFS: {mean_db:+.1f} dB (calibrated like the subs, / prefilter)")

# the claim: the coloration (std of the level over the disc) above the crossover
coarse = [(0.1 * i, 0.1 * j, 0.0) for i in range(-5, 6) for j in range(-5, 6) if math.hypot(0.1 * i, 0.1 * j) <= 0.5]


def coloration(lo, hi, **kw):
    vals = []
    for k in range(6):
        ff = lo * (hi / lo) ** (k / 5)
        P = [abs(M.field(g, spks, p, x, ff, **kw)) for x in coarse]
        Q = [abs(ideal(x, ff)) for x in coarse]
        G = math.sqrt(sum(a * a for a in P) / sum(q * q for q in Q))
        vals += [20 * math.log10(max(a, 1e-9) / (G * q)) for a, q in zip(P, Q)]
    m = sum(vals) / len(vals)
    return math.sqrt(sum((v - m) ** 2 for v in vals) / len(vals))


wy = M.Hybrid(FH, M.SweetSpot((0.0, 0.0, 0.0), 0.25, 0.3))
res = {band: (coloration(*band), coloration(*band, hy=wy), coloration(*band, hy=vh)) for band in ((3000.0, 4500.0), (7000.0, 11000.0))}
check(all(res[b][2] < res[b][0] - 1.5 for b in res) and res[(7000.0, 11000.0)][2] < res[(7000.0, 11000.0)][1] - 1.0,
      "coloration [dB] plain WFS / window / VBAP: 3-4.5 kHz " + " / ".join(f"{v:.1f}" for v in res[(3000.0, 4500.0)])
      + ", 7-11 kHz " + " / ".join(f"{v:.1f}" for v in res[(7000.0, 11000.0)]))

sys.exit(0 if ok else 1)
