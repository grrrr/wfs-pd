#!/usr/bin/env python3
"""[wfs.setup] (pdlua) against tools/wfsgen.py: for every example setup the same configuration messages.

    tests/docker/run.sh python3 tests/setuptest.py        (needs Pd with pdlua)

wfsgen.py writes 6 significant digits (%.6g), wfs.setup sends full precision (Pd: float32), Pd's [print]
shows 6 digits: the lines are compared as numbers with a relative tolerance of 1e-5.
"""

from __future__ import annotations

import glob
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wfsgen  # noqa: E402
from pdtest import PD  # noqa: E402


def lua_messages(path, out):
    p = os.path.join(out, "setup.pd")
    with open(p, "w") as f:
        f.write("#N canvas 0 0 400 300 12;\n"
                "#X obj 10 10 loadbang;\n"
                f"#X msg 10 40 load {path};\n"
                "#X obj 10 70 wfs.setup;\n"
                "#X obj 10 100 print CFG;\n"
                "#X connect 0 0 1 0;\n#X connect 1 0 2 0;\n#X connect 2 0 3 0;\n")
    r = subprocess.run([PD, "-nogui", "-noaudio", "-batch", "-stderr", "-lib", "pdlua",
                        "-path", os.path.join(ROOT, "lib"), "-send", "pd quit", p],
                       capture_output=True, text=True, timeout=60)
    lines = [ln[len("CFG: "):] for ln in (r.stdout + r.stderr).splitlines() if ln.startswith("CFG: ")]
    errs = [ln for ln in (r.stdout + r.stderr).splitlines() if "error" in ln and "sys_trytoopenone" not in ln]
    return lines, errs


def same(a, b):
    wa, wb = a.split(), b.split()
    if len(wa) != len(wb) or wa[0] != wb[0]:
        return False
    for x, y in zip(wa[1:], wb[1:]):
        fx, fy = float(x), float(y)
        if abs(fx - fy) > 1e-5 * max(abs(fx), abs(fy), 1e-3):
            return False
    return True


# setups that reach the branches the examples don't: line, single module, placed modules, points as a
# contour and as a cloud, explicit channels, taper, inset false, fixed latency / rmin / prefilter, join off;
# subwoofers with directivity, facing, explicit normals, a rear lobe towards ref (negative D), trims
EXTRA = {
    # the hybrid: window mode, explicit frequency, stacked rows, and a 3D setup
    "cov-hybrid": {"name": "cov-hybrid", "hybrid": {"freq": 1800, "radius": 0.3, "mode": "window"}, "arrays": [
        {"type": "module_ring", "count": 8, "radius": 1.2, "n": 8, "spacing": 0.11,
         "rows": [{"z": 0, "shift": 0}, {"z": 0.1, "shift": 0.055}]}]},
    "cov-hybrid3d": {"name": "cov-hybrid3d", "dim": "3D", "hybrid": True, "arrays": [
        {"type": "sphere", "n": 24, "radius": 2.0, "min_el": 0}]},
    "cov-subs": {"name": "cov-subs", "arrays": [
        {"type": "circle", "n": 24, "radius": 1.5},
        {"type": "points", "role": "sub", "directivity": "supercardioid", "facing": -45, "latency": 1.5, "gain": -2,
         "positions": [[2, 2, 0], [-2, 2, 0], [-2, -2, 0.3], [2, -2, 0]]},
        {"type": "points", "role": "sub", "directivity": 0.3, "positions": [[0, 2.5, 0], [0, -2.5, 0]],
         "normals": [[0, -1, 0], [0, -1, 0]]},
        {"type": "points", "role": "sub", "directivity": "cardioid", "positions": [[2.5, 0, 0]]}],
     "crossover": {"freq": 90}},
    # measured latencies: a scalar for one array, a list (one per speaker) for another, none for the third
    "cov-latency": {"name": "cov-latency", "arrays": [
        {"type": "line", "start": [-2, 2], "end": [2, 2], "n": 8, "latency": 1.5},
        {"type": "line", "start": [2, 1.9], "end": [2, -2], "n": 6, "latency": [0.2, 0.9, 0.4, 2.2, 0.0, 1.1]},
        {"type": "circle", "n": 6, "radius": 3, "span": 120, "start_az": 120}]},
    "cov-gains": {"name": "cov-gains", "arrays": [
        {"type": "line", "start": [-2, 2], "end": [2, 2], "n": 6, "gain": [0, -1.5, 0.5, 0, 2, -3]},
        {"type": "points", "role": "sub", "positions": [[2, 2, 0], [-2, 2, 0]], "gain": [-2, 1]},
        {"type": "circle", "n": 4, "radius": 3, "span": 90, "gain": -1}]},
    "cov-lines": {"name": "cov-lines", "taper": 0.3, "arrays": [
        {"type": "line", "start": [-2, 2], "end": [2, 2], "n": 12, "channels": 5},
        {"type": "line", "start": [2, 1.9], "end": [2, -2], "n": 10, "gain": -3},
        {"type": "polyline", "corners": [[-2, -2], [-2, 0], [-1, 1.5]], "spacing": 0.25, "inset": False,
         "channels": [40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55]}]},
    "cov-modules": {"name": "cov-modules", "dim": "2.5D", "rmin": 0.4, "latency": 30,
                    "prefilter": {"type": "3D", "flo": 80, "fhi": 1200}, "arrays": [
        {"type": "module", "center": [0, 3], "facing": 180, "n": 8, "spacing": 0.11, "join": False},
        {"type": "modules", "n": 8, "spacing": 0.11,
         "placements": [{"center": [-1.5, 2], "facing": 225}, {"center": [1.5, 2], "facing": 135}]}]},
    "cov-points": {"name": "cov-points", "dim": "3D", "cell_height": 0.5, "prefilter": {"type": "off"}, "arrays": [
        {"type": "points", "contour": True, "positions": [[-1, 2, 0], [0, 2.2, 0], [1, 2, 0], [2, 1.5, 0]]},
        {"type": "points", "positions": [[0, 0, 2], [1, 0, 2.2], [0, 1, 2.1], [-1, -0.5, 1.9], [0.5, -1, 2]],
         "weights": [0.5, None, 0.4, None, 0.6]},
        {"type": "circle", "n": 10, "radius": 2.5, "span": 180, "start_az": -90}]},
}


def main():
    out = os.path.join(ROOT, "build", "test", "setup")
    os.makedirs(out, exist_ok=True)
    allok = True
    extra = []
    for name, spec in EXTRA.items():
        extra.append(os.path.join(out, f"{name}.json"))
        with open(extra[-1], "w") as f:
            json.dump(spec, f)
    for js in sorted(glob.glob(os.path.join(ROOT, "setups", "*.json"))) + extra:
        with open(js) as f:
            want = wfsgen.config_messages(wfsgen.build_setup(json.load(f)))
        got, errs = lua_messages(js, out)
        bad = [k for k, (a, b) in enumerate(zip(want, got)) if not same(a, b)]
        ok = len(got) == len(want) and not bad and not errs
        allok &= ok
        name = os.path.basename(js)
        print(f"{'PASS' if ok else 'FAIL'} wfs.setup {name}: {len(got)}/{len(want)} messages"
              + (f", first difference at {bad[0]}: lua '{got[bad[0]]}' / python '{want[bad[0]]}'" if bad else "")
              + (f", {errs[:2]}" if errs else ""))
    sys.exit(0 if allok else 1)


if __name__ == "__main__":
    main()
