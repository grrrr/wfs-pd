#!/usr/bin/env python3
"""Measured speaker latencies (array key `latency`): setups/modules8.json with one latency per speaker (a spread
of a few ms), prefilter off.  The generator turns them into `dly i ms` lines (every speaker is delayed to the
slowest one); the engine adds them to the speaker's delay.  Every speaker's response is compared with
tools/wfsmodel.py (which carries the same offset) at the best whole-block latency; a model without the offsets
must be clearly worse, and `maxdelay` must have grown.

    venv/bin/python tests/latencytest.py          (PD=/path/to/pd)
"""

from __future__ import annotations

import copy
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wfsgen  # noqa: E402
from subpdtest import compare, run  # noqa: E402

CASES = [
    ("point 4 m", ["pos 0.3 4 0"], dict(pos=(0.3, 4.0, 0.0))),
    ("plane", ["type 3", "pos 2 3 0"], dict(pos=(2.0, 3.0, 0.0), type=3)),
]


def main():
    spec = json.load(open(os.path.join(ROOT, "setups", "modules8.json")))
    spec["prefilter"] = {"type": "off"}
    plain = wfsgen.build_setup(spec)
    spec["arrays"][0]["latency"] = [round(0.37 * (i * 7 % 11) + (i % 3) * 0.05, 3) for i in range(64)]
    S = wfsgen.build_setup(spec)
    ndly = sum(1 for m in wfsgen.config_messages(S) if m.startswith("dly "))
    ok = ndly > 50 and S["maxdelay"] > plain["maxdelay"] and not any(m.startswith("dly ") for m in wfsgen.config_messages(plain))
    print(f"{'PASS' if ok else 'FAIL'} generator: {ndly} dly lines, maxdelay {plain['maxdelay']} -> {S['maxdelay']}")
    # the same without the offsets in the model must be worse: the check has teeth
    S0 = copy.copy(S)
    S0["spk"] = copy.deepcopy(S["spk"])
    for sp in S0["spk"]:
        sp.dly = 0.0
    for name, msgs, kw in CASES:
        ref, x, errs = run(S, msgs, "lat-" + name.replace(" ", "-"))
        (worst, blocks, j), _, _ = compare(S, ref, x, kw)
        (bad, _, _), _, _ = compare(S0, ref, x, kw)
        good = worst < 1e-2 and bad > 10 * worst and not errs
        ok &= good
        print(f"{'PASS' if good else 'FAIL'} {name}: worst deviation {worst:.1e} (speaker {j}); without the offsets {bad:.1e}")
        for e in errs[:6]:
            print("   pd output:", e)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
