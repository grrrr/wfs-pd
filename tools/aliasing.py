#!/usr/bin/env python3
"""Spatial aliasing frequency of a setup (ray model in tools/wfsmodel.py), with and without a sweet spot.

    python3 tools/aliasing.py setups/modules8.json [--src X Y [Z]] [--type auto|point|focus|plane]
                              [--sweet CX CY R] [--margin M] [--grid STEP] [--csv FILE]

Prints the aliasing frequency at ref, its minimum and median over the sweet-spot area and over the
listening area (hull), all speakers against the selection, and the number of active speakers
(= taps that cost CPU). 2.5D setups only. --csv writes the map (x, y, f_all, f_sweet) of the hull grid.

The model and the reasoning behind it are documented in tools/wfsmodel.py (aliasing_frequency, sweet_window);
the viewer (tools/viewer, mode "aliasing", "sweet spot") shows the same as a map.  How to read the output:
* "all speakers" is plain WFS (only its usual secondary-source selection).  The minimum over the listening
  area is close to the array (aliasing is worst near the speakers), the median says more about the room.
* "selection" is the aliasing frequency inside the sweet-spot disc with only the selected speakers.  The
  minimum is reached at the edge of the disc; it falls with the radius, because a larger disc needs a wider
  fan of speakers whose rays miss each other point by larger angles.
* "active" counts taps with gain != 0, which is what tapmatrix~ computes (it skips static taps with gain 0).
  The margin adds taps (the taper) without raising the frequency inside the disc; it is there for the low
  frequencies and smooth movement, which this ray model does not see.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wfsgen  # noqa: E402
import wfsmodel as M  # noqa: E402

TYPES = {"auto": M.TYPE_AUTO, "point": M.TYPE_POINT, "focus": M.TYPE_FOCUS, "plane": M.TYPE_PLANE}


def model(spec: dict):
    """Globals and speakers of the model for a JSON setup (as in tools/viewer/fieldtest.js)."""
    S = wfsgen.build_setup(spec)
    g = M.Globals(c=S["c"], ref=tuple(S["ref"]), dim=S["dim"], d0=S["d0"], rmin=S["rmin"], hyst=S["hyst"],
                  fsoft=S["fsoft"], hull=[(n[0], n[1], n[2], d) for n, d in S["planes"]])
    spks = [M.Speaker(*sp.pos, *wfsgen.unit(sp.normal), sp.weight * sp.taper * 10 ** (sp.gain_db / 20),
                      wfsgen.dist(sp.pos, S["ref"]), sp.weight) for sp in S["spk"]]
    return S, g, spks


def grid(g: M.Globals, spks: list, step: float):
    """Points of the listening area (inside the hull) at the height of ref, at least 2 cm inside, so that no
    point lies on a speaker (there kG is undefined)."""
    xs = [s.x for s in spks]
    ys = [s.y for s in spks]
    out = []
    y = min(ys)
    while y <= max(ys):
        x = min(xs)
        while x <= max(xs):
            q = (x, y, g.ref[2])
            if M.hull_distance(g, q) > 0.02:
                out.append(q)
            x += step
        y += step
    return out


def stats(v):
    """(min, median) of the finite values; inf where no speaker limits the frequency."""
    v = [f for f in v if math.isfinite(f)]
    return (min(v), statistics.median(v)) if v else (math.inf, math.inf)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("setup")
    ap.add_argument("--src", type=float, nargs="+", help="source position (default: 3 m in front of ref)")
    ap.add_argument("--type", choices=TYPES, default="auto")
    ap.add_argument("--sweet", type=float, nargs=3, metavar=("CX", "CY", "R"), help="sweet spot centre and radius")
    ap.add_argument("--margin", type=float, default=0.3, help="taper width outside the radius [m]")
    ap.add_argument("--grid", type=float, default=0.05, help="grid step [m]")
    ap.add_argument("--gmin", type=float, default=1e-3, help="active: gain above gmin x the largest")
    ap.add_argument("--csv")
    a = ap.parse_args(argv)
    S, g, spks = model(json.load(open(a.setup)))
    if g.dim:
        sys.exit("aliasing.py: 2.5D setups only")
    pos = tuple(a.src) + (g.ref[2],) * (3 - len(a.src)) if a.src else (g.ref[0], g.ref[1] + 3.0, g.ref[2])
    p = M.source_params(g, M.Source(pos=pos, type=TYPES[a.type]))
    ss = M.SweetSpot((a.sweet[0], a.sweet[1], g.ref[2]), a.sweet[2], a.margin) if a.sweet else None
    kind = {0: "plane wave", 1: "point", -1: "focused"}[p[0]]
    n_all = sum(1 for v in M.gains(p, spks) if v != 0)
    print(f"{os.path.basename(a.setup)}: {len(spks)} speakers, median spacing {S['spacing']:.3f} m "
          f"(c / 2dx = {g.c / (2 * S['spacing']):.0f} Hz); source {pos} ({kind}), {n_all} active")
    pts = grid(g, spks, a.grid)
    f_all = [M.aliasing_frequency(g, spks, p, x, None, a.gmin) for x in pts]
    print(f"  all speakers: at ref {M.aliasing_frequency(g, spks, p, g.ref, None, a.gmin):.0f} Hz, "
          "listening area min %.0f / median %.0f Hz" % stats(f_all))
    f_ss = None
    if ss:
        gs = M.gains(p, spks, ss)
        n_ss = sum(1 for v in gs if v != 0)
        n_full = sum(1 for sp in spks if M.sweet_window(p, sp, ss) == 1 and M.tap(p, sp)[1] != 0)
        inside = [x for x in pts if math.hypot(x[0] - ss.centre[0], x[1] - ss.centre[1]) <= ss.radius]
        fa = [M.aliasing_frequency(g, spks, p, x, None, a.gmin) for x in inside]
        fs = [M.aliasing_frequency(g, spks, p, x, ss, a.gmin) for x in inside]
        print(f"  sweet spot centre {ss.centre[:2]} r {ss.radius} m, margin {ss.margin} m: {n_ss} active "
              f"({n_full} at full gain), {100 * n_ss / max(n_all, 1):.0f} % of the taps")
        print("    inside the area, all speakers: min %.0f / median %.0f Hz" % stats(fa))
        print("    inside the area, selection:    min %.0f / median %.0f Hz" % stats(fs))
        f_ss = [M.aliasing_frequency(g, spks, p, x, ss, a.gmin) for x in pts]
    if a.csv:
        with open(a.csv, "w") as fh:
            fh.write("x,y,f_all,f_sweet\n")
            for i, x in enumerate(pts):
                fh.write(f"{x[0]:.3f},{x[1]:.3f},{f_all[i]:.1f},{f_ss[i] if f_ss else f_all[i]:.1f}\n")


if __name__ == "__main__":
    main()
