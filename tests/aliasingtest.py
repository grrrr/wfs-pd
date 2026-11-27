#!/usr/bin/env python3
"""The aliasing ray model and the sweet-spot selection of tools/wfsmodel.py (stdlib only, no Pd).

* a long straight array and a plane wave: the classic criterion c / (dx (1 + |sin theta|))
* the sweet-spot window: full gain on the ray through the centre, 0 beyond radius + margin and for rays
  that point away from the centre, continuous in between
* modules8: the selection keeps fewer taps and does not lower the aliasing frequency inside the area
"""

from __future__ import annotations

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


# classic criterion
g = M.Globals(c=343.0)
dx = 0.1
line = [M.Speaker(i * dx, 0, 0, 0, 1, 0, dx, 1.0, dx) for i in range(-3000, 3001)]
for th in (0.0, 30.0, 60.0):
    u = (math.sin(math.radians(th)), math.cos(math.radians(th)), 0.0)
    p = [0, *u, 1.0, 0, 0, 0, 0, 0.1, 1000 / 343, 30.0, 0, 0.1]
    f = M.aliasing_frequency(g, line, p, (0.0, 2.0, 0.0))
    want = 343 / (dx * (1 + abs(u[0])))
    check(abs(f / want - 1) < 1e-3, f"line array, plane wave at {th:.0f} deg: {f:.0f} Hz (classic {want:.0f} Hz)")

# the window
ss = M.SweetSpot((0.0, 2.0, 0.0), 0.5, 0.3)
p = [0, 0.0, 1.0, 0.0, 1.0, 0, 0, 0, 0, 0.1, 1000 / 343, 30.0, 0, 0.1]  # plane wave along +y
w = [M.sweet_window(p, M.Speaker(x, 0, 0, 0, 1, 0, 0.1, 1.0), ss) for x in (0.0, 0.5, 0.65, 0.8, 1.0)]
check(w[0] == 1 and w[1] == 1 and 0 < w[2] < 1 and w[3] == 0 and w[4] == 0,
      "window: 1 inside the radius, taper over the margin, 0 beyond: " + " ".join(f"{v:.2f}" for v in w))
back = M.sweet_window(p, M.Speaker(0, 3, 0, 0, -1, 0, 0.1, 1.0), ss)
check(back == 0, "window: 0 for a ray pointing away from the centre")
xs = [0.5 + 0.3 * i / 200 for i in range(201)]
ws = [M.sweet_window(p, M.Speaker(x, 0, 0, 0, 1, 0, 0.1, 1.0), ss) for x in xs]
check(max(abs(a - b) for a, b in zip(ws, ws[1:])) < 0.02, "window: continuous")

# near term: a speaker next to a point source stays even if its ray misses the area; not for plane waves
pn = [1, 0.0, 1.0, 0.0, 1.0, 0, 0, 0, 0, 0.1, 1000 / 343, 30.0, 0, 0.1]   # point source at (0, 1)
side = M.Speaker(0.3, 1.0, 0, 0, -1, 0, 0.1, 1.0)                     # ray along x, far from the centre
check(M.sweet_window(pn, side, M.SweetSpot((0.0, -2.0, 0.0), 0.5, 0.3)) == 1,
      "window: a speaker within the radius of the source is kept (near term)")
check(M.sweet_window(p, M.Speaker(0.0, 3, 0, 0, -1, 0, 0.1, 1.0), M.SweetSpot((0.0, 2.0, 0.0), 0.5, 0.3)) == 0,
      "window: no near term for a plane wave")

# modules8
S, g, spks = aliasing.model(json.load(open(os.path.join(ROOT, "setups", "modules8.json"))))
for typ, pos in ((M.TYPE_POINT, (0.0, 4.0, 0.0)), (M.TYPE_PLANE, (0.0, 4.0, 0.0)), (M.TYPE_FOCUS, (0.2, 0.5, 0.0))):
    p = M.source_params(g, M.Source(pos=pos, type=typ))
    ss = M.SweetSpot((0.0, -0.2, 0.0), 0.4, 0.3)
    n_all = sum(1 for v in M.gains(p, spks) if v)
    n_ss = sum(1 for v in M.gains(p, spks, ss) if v)
    pts = [(ss.centre[0] + r * math.cos(a), ss.centre[1] + r * math.sin(a), 0.0)
           for r in (0.0, 0.2, 0.4) for a in [k * math.pi / 4 for k in range(8)]]
    fa = min(M.aliasing_frequency(g, spks, p, x) for x in pts)
    fs = min(M.aliasing_frequency(g, spks, p, x, ss) for x in pts)
    check(0 < n_ss < n_all and fs >= fa,
          f"modules8 type {typ}: {n_ss} of {n_all} taps, aliasing in the area {fa:.0f} -> {fs:.0f} Hz")

# a source moving through the array (auto type, as in the viewer): never silent with the selection
ss = M.SweetSpot((0.0, 0.0, 0.0), 0.5, 0.3)
quiet = [y / 100 for y in range(200, 60, -2)
         if not any(M.gains(M.source_params(g, M.Source(pos=(0.39, y / 100, 0.0))), spks, ss))]
check(not quiet, "modules8: a source crossing the array keeps playing with the selection"
      + (f" (silent at y = {quiet})" if quiet else ""))

sys.exit(0 if ok else 1)
