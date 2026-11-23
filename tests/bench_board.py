#!/usr/bin/env python3
"""CPU benchmark for small boards without Python (e.g. armhf): the patches are generated here,
the board only needs Pd and a POSIX shell.

    python3 tests/bench_board.py pack DIR [seconds]    patches + lib/ + scalable/ + run.sh into DIR
    (copy DIR to the board, run  sh run.sh /path/to/pd  there -> results.txt)
    python3 tests/bench_board.py table results.txt     % of one core per configuration

Grid (env): BENCH_N (default "1 2 4"), BENCH_M ("8 16 32"), BENCH_MODES ("static toggle"),
BENCH_ENGINES ("wfs.mcsystem~"). Modes as in tests/bench_scaling.py.
"""

from __future__ import annotations

import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wfsgen  # noqa: E402
from bench_scaling import pd_patch, setup  # noqa: E402

RUN = """#!/bin/sh
# sh run.sh <pd binary> -> results.txt: name user sys (seconds), 2 runs each
PD=${1:-pd}
cd "$(dirname "$0")"
: > results.txt
for p in $(cat list.txt); do
  for r in 1 2; do
    /usr/bin/env time -f "$p %U %S %e" "$PD" -nogui -noaudio -batch -r 48000 -path lib -path scalable "$p" \\
      2>> results.txt >/dev/null || echo "$p failed" >> results.txt
  done
  tail -1 results.txt
done
"""

RUN_NOTIME = """#!/bin/bash
# bash run.sh <pd binary> -> results.txt: name user sys real (seconds), 2 runs each (bash's time)
PD=${1:-pd}
cd "$(dirname "$0")"
: > results.txt
TIMEFORMAT='%U %S %R'
for p in $(cat list.txt); do
  for r in 1 2; do
    t=$( { time "$PD" -nogui -noaudio -batch -r 48000 -path lib -path scalable "$p" >/dev/null 2>&1; } 2>&1 )
    echo "$p $t" >> results.txt
  done
  tail -1 results.txt
done
"""


def pack(out, T):
    Ns = [int(v) for v in os.environ.get("BENCH_N", "1 2 4").split()]
    Ms = [int(v) for v in os.environ.get("BENCH_M", "8 16 32").split()]
    modes = os.environ.get("BENCH_MODES", "static toggle").split()
    engines = os.environ.get("BENCH_ENGINES", "wfs.mcsystem~").split()
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    shutil.copytree(os.path.join(ROOT, "lib"), os.path.join(out, "lib"))
    shutil.copytree(os.path.join(ROOT, "scalable"), os.path.join(out, "scalable"))
    tm = os.path.join(out, "ext", "tapmatrix")  # the tapmatrix~ fallback (declared by wfs.mcsystem~)
    os.makedirs(tm)
    for f in os.listdir(os.path.join(ROOT, "ext", "tapmatrix")):
        if f.endswith(".pd") and "-help" not in f:
            shutil.copy(os.path.join(ROOT, "ext", "tapmatrix", f), tm)
    names = []
    pd_patch(None, None, 0, T, False, None, os.path.join(out, "empty.pd"))
    names.append("empty.pd")
    mv = {"static": False, "moving": True, "toggle": "toggle"}
    for M in Ms:
        S = setup(M)
        wfsgen.write_txt(S, os.path.join(out, f"bs{M}.wfs.txt"))
        for N in Ns:
            for eng in engines:
                for mode in modes:
                    m = N // 2 if mode == "half" else mv[mode]
                    nm = f"{eng.split('.')[1].rstrip('~')}-{N}x{M}-{mode}.pd"
                    pd_patch(eng, S, N, T, m, f"bs{M}.wfs.txt", os.path.join(out, nm))
                    names.append(nm)
    with open(os.path.join(out, "list.txt"), "w") as f:
        f.write("\n".join(names) + "\n")
    with open(os.path.join(out, "run.sh"), "w") as f:
        f.write(RUN_NOTIME)
    with open(os.path.join(out, "seconds"), "w") as f:
        f.write(f"{T:g}\n")
    print(f"{out}: {len(names)} patches, {T:g} s each")


def table(path):
    T = float(open(os.path.join(os.path.dirname(path), "seconds")).read()) if os.path.exists(
        os.path.join(os.path.dirname(path), "seconds")) else 10.0
    best = {}
    for ln in open(path):
        w = ln.split()
        if len(w) >= 3 and w[1] != "failed":
            cpu = float(w[1]) + float(w[2])
            best[w[0]] = min(best.get(w[0], 1e9), cpu)
    e = best.pop("empty.pd", 0.0)
    for k in sorted(best, key=lambda s: (s.split("-")[1], s)):
        print(f"{k:32s} {(best[k] - e) / T * 100:6.1f} %")


if __name__ == "__main__":
    if sys.argv[1] == "pack":
        pack(sys.argv[2], float(sys.argv[3]) if len(sys.argv) > 3 else 10.0)
    else:
        table(sys.argv[2])
