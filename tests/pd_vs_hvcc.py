#!/usr/bin/env python3
"""Native Pd vs hvcc-compiled core: sample-level differences and CPU time.

The same generated core (prefilter on) gets identical input in both: an impulse
on source 0 at 0.3 s and white noise on all sources from 0.5 s.  Reports per-speaker
SNR of hvcc against Pd, where the error lives (spectrum, fractional delay), and the
time needed to render a long signal in Pd (32 bit) vs. the native hvcc build.

    venv/bin/python tests/pd_vs_hvcc.py [setup] [nsrc]     (default: ring16 2)
"""

from __future__ import annotations

import glob
import json
import os
import subprocess
import sys
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wfsgen  # noqa: E402
from pdpatch import Patch  # noqa: E402
from pdtest import PD, SR, model, read_wav_float, recorder  # noqa: E402

HVCC = os.environ.get("HVCC") or os.path.join(ROOT, "venv", "bin", "hvcc")
PARAMS = dict(src0_x=0.5, src0_y=4, src0_z=0, src0_type=0)
SRCKW = dict(pos=(0.5, 4, 0))
DUR, T_IMP, T_NOISE = 1.2, 0.3, 0.5


def pd_harness(S, nsrc, out, sig, wav, dur, record=True):
    M = len(S["spk"])
    p = Patch(1200, 700)
    p.obj(10, 10, f"declare -path {os.path.join(ROOT, 'lib')} -path {out}")
    core = p.obj(10, 300, f"{S['name']}.core~ wfs")
    lb = p.obj(10, 40, "loadbang")
    arr = p.obj(400, 40, f"table sigin {int(dur * SR)}")
    rd = p.msg(10, 70, f"read -raw 0 1 4 l {sig} sigin")
    sf = p.obj(10, 100, "soundfiler")
    p.connect(lb, 0, rd, 0)
    p.connect(rd, 0, sf, 0)
    tp = p.obj(10, 200, "tabplay~ sigin")
    st = p.msg(10, 130, "; pd dsp 1; rec-start bang")
    p.connect(lb, 0, st, 0)
    bng = p.msg(200, 130, "bang")
    p.connect(lb, 0, bng, 0)
    p.connect(bng, 0, tp, 0)
    di = p.obj(200, 160, f"del {T_IMP * 1000:g}")
    p.connect(lb, 0, di, 0)
    one = p.msg(200, 190, "1")
    p.connect(di, 0, one, 0)
    sg = p.obj(200, 220, "sig~ 0")
    p.connect(one, 0, sg, 0)
    rz = p.obj(200, 250, "rzero~ 1")
    p.connect(sg, 0, rz, 0)
    for i in range(nsrc):
        p.connect(tp, 0, core, i)
    p.connect(rz, 0, core, 0)
    d10 = p.obj(500, 160, "del 10")
    p.connect(lb, 0, d10, 0)
    pm = p.msg(500, 190, ", ".join(f"0 {k.split('_')[1]} {v:g}" for k, v in PARAMS.items()))
    p.connect(d10, 0, pm, 0)
    p.connect(pm, 0, core, nsrc)
    K = min(M, 63)  # writesf~ has at most 64 channels: first K speakers + input
    if record:  # (not for the timing run)
        tws = recorder(p, K + 1, wav, dur * SR, "rec")
        for j in range(K):
            p.connect(core, j, tws[j], 0)
        p.connect(rz, 0, tws[K], 0)
        p.connect(tp, 0, tws[K], 0)
    dq = p.obj(700, 40, f"del {dur * 1000:g}")
    p.connect(lb, 0, dq, 0)
    q = p.msg(700, 70, "; rec-write bang; pd quit")
    p.connect(dq, 0, q, 0)
    path = os.path.join(out, "pdh.pd")
    p.save(path)
    return path


def main():
    setup = sys.argv[1] if len(sys.argv) > 1 else "ring16"
    nsrc = int(sys.argv[2]) if len(sys.argv) > 2 else 2
    with open(os.path.join(ROOT, "examples", "setups", f"{setup}.json")) as f:
        spec = json.load(f)
    spec["name"] = f"{setup}_cmp"
    S = wfsgen.build_setup(spec)
    M = len(S["spk"])
    out = os.path.join(ROOT, "build", "test", f"cmp-{setup}-{nsrc}")
    os.makedirs(out, exist_ok=True)
    wfsgen.write_conf_pd(S, os.path.join(out, f"{S['name']}.conf.pd"))
    wfsgen.write_core(S, out, nsrc)
    # identical input: white noise from T_NOISE (the impulse is added by each harness)
    rng = np.random.default_rng(1)
    sig = np.zeros(int(DUR * SR), dtype="<f4")
    sig[int(T_NOISE * SR):] = 0.1 * rng.standard_normal(len(sig) - int(T_NOISE * SR))
    sigf = os.path.join(out, "sig.f32")
    sig.tofile(sigf)

    # ---- hvcc build
    t = time.time()
    subprocess.run([HVCC, f"{S['name']}.main.pd", "-o", "hv", "-n", "wfs", "-p", os.path.join(ROOT, "lib"), "."],
                   cwd=out, check=True, capture_output=True)
    t_hvcc = time.time() - t
    srcs = glob.glob(os.path.join(out, "hv", "c", "*.c")) + glob.glob(os.path.join(out, "hv", "c", "*.cpp"))
    exe = os.path.join(out, "hvhost")
    t = time.time()
    subprocess.run(["c++", "-O3", "-std=c++14", "-w", "-I", os.path.join(out, "hv", "c"), "-o", exe,
                    os.path.join(ROOT, "tests", "hvhost.cpp")] + srcs, check=True)
    t_cc = time.time() - t
    raw = os.path.join(out, "hv.f32")
    subprocess.run([exe, raw, str(DUR), str(T_IMP), f"in={sigf}"] + [f"{k}={v}" for k, v in PARAMS.items()],
                   check=True, capture_output=True)
    hv = np.fromfile(raw, dtype="<f4").reshape(-1, M + 1).astype(float)

    # ---- Pd
    wav = os.path.join(out, "pd.wav")
    patch = pd_harness(S, nsrc, out, sigf, wav, DUR)
    subprocess.run([PD, "-nogui", "-noaudio", "-batch", "-r", str(SR), "-stderr", "-path", os.path.join(ROOT, "lib"),
                    "-path", out, patch], check=True, capture_output=True)
    pd = read_wav_float(wav).astype(float)
    n = min(len(pd), len(hv))
    K = pd.shape[1] - 1
    pd, hv = pd[:n], np.concatenate([hv[:n, :K], hv[:n, M:]], axis=1)
    M = K  # compare the recorded speakers
    print(f"setup {setup}: {len(S['spk'])} speakers ({M} compared), {nsrc} sources, prefilter {S['pf']}")
    print(f"input identical: max|diff| = {np.abs(pd[:, M] - hv[:, M]).max():.1e}")

    _, exp = model(S, SRCKW)
    exp = exp[:M]
    ni = slice(int((T_NOISE + 0.1) * SR), n)  # noise part (after the ramps settled)
    ii = slice(int(T_IMP * SR) - 64, int(T_NOISE * SR) - 64)  # impulse part
    rows = []
    for j in range(M):
        e = pd[ni, j] - hv[ni, j]
        pw = (pd[ni, j] ** 2).sum()
        snr = 10 * np.log10(pw / max((e ** 2).sum(), 1e-30)) if pw > 1e-12 else float("nan")
        frac = (exp[j][0] * SR / 1000) % 1.0
        rows.append((j, exp[j][1], frac, snr, np.abs(pd[ii, j] - hv[ii, j]).max(), np.abs(pd[ii, j]).max()))
    print(" spk   gain  frac.delay  SNR(noise)  impulse max|pd-hv| / max|pd|")
    for j, g, fr, snr, de, pk in rows:
        if g > 1e-6:
            print(f" {j:3d} {g:7.3f}    {fr:5.2f}     {snr:6.1f} dB   {de:.2e} / {pk:.2e}")
    act = [r for r in rows if r[1] > 1e-6]
    near = [r[3] for r in act if min(r[2], 1 - r[2]) < 0.05]
    mid = [r[3] for r in act if abs(r[2] - 0.5) < 0.2]
    print(f"SNR at near-integer delays: {np.mean(near) if near else float('nan'):.1f} dB, "
          f"at fractional ~0.5: {np.mean(mid) if mid else float('nan'):.1f} dB "
          f"(-> the difference is the delay interpolation: Pd 4-point vs hvcc linear)")
    # spectrum of the error vs. signal (summed over speakers)
    win = np.hanning(4096)

    def spec(x):
        segs = [x[k:k + 4096] * win for k in range(0, len(x) - 4096, 2048)]
        return np.mean([np.abs(np.fft.rfft(s)) ** 2 for s in segs], axis=0)
    es = sum(spec(pd[ni, j] - hv[ni, j]) for j in range(M))
    ss = sum(spec(pd[ni, j]) for j in range(M))
    fr = np.fft.rfftfreq(4096, 1 / SR)
    print("error relative to signal by band:", ", ".join(
        f"{lo / 1000:g}-{hi / 1000:g} kHz {10 * np.log10(es[(fr >= lo) & (fr < hi)].sum() / ss[(fr >= lo) & (fr < hi)].sum()):.0f} dB"
        for lo, hi in [(50, 500), (500, 2000), (2000, 8000), (8000, 20000)]))

    # ---- CPU time: render 30 s
    long_s = 30.0
    t = time.time()
    subprocess.run([exe, os.path.join(out, "long.f32"), str(long_s), "1"] + [f"{k}={v}" for k, v in PARAMS.items()],
                   check=True, capture_output=True)
    t_hv = time.time() - t
    ppath = pd_harness(S, nsrc, out, sigf, os.path.join(out, "long.wav"), long_s, record=False)
    res = {}
    for label, binary in [("Pd (float32)", PD)]:
        t = time.time()
        subprocess.run([binary, "-nogui", "-noaudio", "-batch", "-r", str(SR), "-path", os.path.join(ROOT, "lib"),
                        "-path", out, ppath], check=True, capture_output=True)
        res[label] = time.time() - t
    print(f"render {long_s:g} s ({nsrc} src x {len(S['spk'])} spk = {nsrc * len(S['spk'])} taps):")
    print(f"   hvcc native (-O3): {t_hv:6.2f} s  = {long_s / t_hv:6.1f} x real time   "
          f"(hvcc {t_hvcc:.0f} s + c++ {t_cc:.0f} s to build)")
    for k, v in res.items():
        print(f"   {k:17s}: {v:6.2f} s  = {long_s / v:6.1f} x real time")


if __name__ == "__main__":
    main()
