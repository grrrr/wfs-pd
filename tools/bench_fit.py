#!/usr/bin/env python3
"""Fit the cost model to build/test/bench-scaling/results.json (tests/bench_scaling.py).

    CPU [fraction of one core] = fs * N * (s + t * M)                    N sources, M speakers
    moving sources add          f_upd * N * (us + ut * M)                 f_upd = position updates per second

s, t are in ns per sample (per source, per tap); us, ut in us per update. The benchmark moves the
sources at f_upd = 50 Hz.

    python3 tools/bench_fit.py [results.json]
"""

from __future__ import annotations

import json
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SR = 48000
F_UPD = 50.0


def fit(rows, key):
    rr = [r for r in rows if key in r]
    A = np.array([[r["nsrc"], r["nsrc"] * r["nspk"]] for r in rr], float)
    y = np.array([r[key][0] for r in rr])
    coef, *_ = np.linalg.lstsq(A, y, rcond=None)
    err = np.max(np.abs(A @ coef - y) / y)
    return coef / SR * 1e9, err, rr  # ns per sample


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "build", "test", "bench-scaling", "results.json")
    with open(path) as f:
        rows = json.load(f)["rows"]
    keys = sorted({k for r in rows for k in r if isinstance(r[k], list)})
    fits = {}
    print("CPU = fs * N * (s + t * M)")
    for k in keys:
        (s, t), err, rr = fit(rows, k)
        fits[k] = (s, t)
        print(f"   {k:30s} s {s:6.1f} ns  t {t:5.2f} ns   max rel. error {err * 100:3.0f} %  ({len(rr)} configs)")
    print(f"moving: extra = f_upd * N * (us + ut * M), from the 50 Hz runs")
    for k in keys:
        if " moving" in k:
            ks = k.replace(" moving", "")
            if ks in fits:
                (sm, tm), (ss, ts) = fits[k], fits[ks]
                us, ut = (sm - ss) * 1e-9 * SR / F_UPD * 1e6, (tm - ts) * 1e-9 * SR / F_UPD * 1e6
                print(f"   {ks:30s} us {us:6.1f} us  ut {ut:5.2f} us per update")
    print("memory (MB above an empty Pd; hvcc: rss, code, context, minimal pool kB)")
    for k in keys:
        if "moving" in k:
            continue
        print(f"   {k:30s} " + "  ".join(
            f"{r['nsrc']}x{r['nspk']}:" + (f"{r[k][1] / 1024:.1f}" if len(r[k]) == 2 else
                                           f"{r[k][2] / 1e6:.1f}/{r[k][3] / 1e3:.0f}k/{r[k][4]}")
            for r in rows if k in r))


if __name__ == "__main__":
    main()
