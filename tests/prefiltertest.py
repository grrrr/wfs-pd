#!/usr/bin/env python3
"""wfs.prefilter~ against the reference model: impulse response -> frequency response,
compared with tools/wfsmodel.py (prefilter_sections / biquad_response).

    venv/bin/python tests/prefiltertest.py
"""

from __future__ import annotations

import math
import os
import subprocess
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wfsmodel as M  # noqa: E402
from pdpatch import Patch  # noqa: E402
from pdtest import PD, SR, read_wav_float, recorder  # noqa: E402

CASES = [(1, 100, 1500), (1, 60, 3000), (2, 100, 1500), (0, 100, 1500)]  # type flo fhi
N = 16384


def main():
    out = os.path.join(ROOT, "build", "test", "prefilter")
    os.makedirs(out, exist_ok=True)
    ok_all = True
    for typ, flo, fhi in CASES:
        p = Patch()
        lb = p.obj(0, 0, "loadbang")
        d = p.obj(0, 0, "del 10")  # after the prefilter's own loadbang (sample rate)
        p.connect(lb, 0, d, 0)
        m = p.msg(0, 0, f"; pft-g-pf {typ} {flo} {fhi}; pd dsp 1")
        p.connect(d, 0, m, 0)
        di = p.obj(0, 0, "del 50")
        p.connect(lb, 0, di, 0)
        one = p.msg(0, 0, "1")
        p.connect(di, 0, one, 0)
        sg = p.obj(0, 0, "sig~ 0")
        p.connect(one, 0, sg, 0)
        rz = p.obj(0, 0, "rzero~ 1")
        p.connect(sg, 0, rz, 0)
        pf = p.obj(0, 0, "wfs.prefilter~ pft")
        p.connect(rz, 0, pf, 0)
        st = p.msg(0, 0, "; rec-start bang")
        p.connect(di, 0, st, 0)
        tws = recorder(p, 1, f"{out}/ir.wav", N, "rec")
        p.connect(pf, 0, tws[0], 0)
        dq = p.obj(0, 0, f"del {50 + 1000 * N / SR + 50:g}")
        p.connect(lb, 0, dq, 0)
        q = p.msg(0, 0, "; rec-write bang; pd quit")
        p.connect(dq, 0, q, 0)
        patch = os.path.join(out, "pf.pd")
        p.save(patch)
        subprocess.run([PD, "-nogui", "-noaudio", "-batch", "-r", str(SR), "-path", os.path.join(ROOT, "lib"), patch],
                       check=True, capture_output=True, timeout=120)
        h = read_wav_float(f"{out}/ir.wav")[:, 0].astype(float)
        H = np.fft.rfft(h, N)
        f = np.fft.rfftfreq(N, 1 / SR)
        secs = M.prefilter_sections(typ, flo, fhi, SR)
        sel = (f >= 20) & (f <= 20000)
        model = np.array([abs(M.biquad_response(secs, fi, SR)) for fi in f[sel]])
        err = 20 * np.log10(np.abs(H[sel]) / model)
        worst = float(np.max(np.abs(err)))
        boost = 20 * math.log10(abs(M.biquad_response(secs, 10000, SR)))
        ok = worst < 0.01
        ok_all &= ok
        print(f"{'PASS' if ok else 'FAIL'} prefilter type {typ} flo {flo} fhi {fhi}: max |Pd - model| = {worst:.4f} dB "
              f"(model at 10 kHz: {boost:+.2f} dB)")
    sys.exit(0 if ok_all else 1)


if __name__ == "__main__":
    main()
