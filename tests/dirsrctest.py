#!/usr/bin/env python3
"""Directional virtual sources (`dirpat`, `dirfacing`): setups/modules8.json, prefilter off.  The factor
D = a + (1 - a) cos(theta) (theta: the source's facing direction against source -> speaker) multiplies every array
speaker's weight (point and focused sources; plane waves have none).  Every speaker's response through Pd is compared
with tools/wfsmodel.py; the omni model must be clearly worse for the real patterns (the check has teeth).

    venv/bin/python tests/dirsrctest.py          (PD=/path/to/pd)
"""

from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wfsgen  # noqa: E402
import wfsmodel as M  # noqa: E402
from subpdtest import compare, run  # noqa: E402

P = (0.3, 4.0, 0.0)
CASES = [
    ("cardioid facing the array", ["pos 0.3 4 0", "dirpat cardioid", "dirfacing 180"],
     dict(pos=P, dirpat=0.5, dirfacing=M.facing_vector(180))),
    ("cardioid facing away", ["pos 0.3 4 0", "dirpat cardioid", "dirfacing 0"],
     dict(pos=P, dirpat=0.5, dirfacing=M.facing_vector(0))),
    ("figure 8 sideways", ["pos 0.3 4 0", "dirpat figure8", "dirfacing 90"],
     dict(pos=P, dirpat=0.0, dirfacing=M.facing_vector(90))),
    ("hypercardioid, number, elevated", ["pos 0.3 4 0", "dirpat 0.25", "dirfacing 150 20"],
     dict(pos=P, dirpat=0.25, dirfacing=M.facing_vector(150, 20))),
    ("focused cardioid", ["type 2", "pos 0.3 0.5 0", "dirpat cardioid", "dirfacing 45"],
     dict(pos=(0.3, 0.5, 0.0), type=M.TYPE_FOCUS, dirpat=0.5, dirfacing=M.facing_vector(45))),
    ("plane wave: no pattern", ["type 3", "pos 2 3 0", "dirpat figure8", "dirfacing 0"],
     dict(pos=(2.0, 3.0, 0.0), type=M.TYPE_PLANE)),
    ("omni by default", ["pos 0.3 4 0", "dirfacing 90"], dict(pos=P)),
]


def main():
    spec = json.load(open(os.path.join(ROOT, "setups", "modules8.json")))
    spec["prefilter"] = {"type": "off"}
    S = wfsgen.build_setup(spec)
    ok = True
    for name, msgs, kw in CASES:
        ref, x, errs = run(S, msgs, f"dir-{CASES.index((name, msgs, kw))}")
        (worst, _, j), _, _ = compare(S, ref, x, kw)
        flat = {k: v for k, v in kw.items() if not k.startswith("dir")}
        (bad, _, _), _, _ = compare(S, ref, x, flat)
        teeth = "omni" in name or "plane" in name or bad > 10 * worst
        good = worst < 1e-2 and teeth and not errs
        ok &= good
        print(f"{'PASS' if good else 'FAIL'} {name}: worst deviation {worst:.1e} (speaker {j}); omni model {bad:.1e}")
        for e in errs[:6]:
            print("   pd output:", e)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
