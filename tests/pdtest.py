#!/usr/bin/env python3
"""Render impulses through wfs.mcsystem~ (Pd batch mode) and compare every tap's
delay and gain with the reference model tools/wfsmodel.py, for all source types.

    venv/bin/python tests/pdtest.py            # all cases
    venv/bin/python tests/pdtest.py ring16     # cases of one setup

Needs numpy and a Pd >= 0.56 binary (set PD=/path/to/pd, default: macOS app).
"""

from __future__ import annotations

import glob
import json
import os
import struct
import subprocess
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import wfsgen  # noqa: E402
import wfsmodel as M  # noqa: E402
from pdpatch import Patch  # noqa: E402

PD = os.environ.get("PD") or (sorted(glob.glob("/Applications/Pd-0.5*.app/Contents/Resources/bin/pd")) or ["pd"])[-1]
SR = 48000
NS = "pdt"  # namespace (deliberately not the default "wfs")
T_IMP = 0.3  # s

# setup, case name, source messages, model source
CASES = [
    ("ring16", "point-outside", ["type 0", "pos 0.5 4 0"], dict(pos=(0.5, 4, 0))),
    ("ring16", "focused-inside", ["type 0", "pos 0.4 0.3 0"], dict(pos=(0.4, 0.3, 0))),
    ("ring16", "plane", ["type 3", "pos 3 3 0"], dict(pos=(3, 3, 0), type=3)),
    ("ring16", "focused-dir", ["type 2", "pos 0 0.5 0", "focusdir 45 0", "focuswidth 120"],
     dict(pos=(0, 0.5, 0), type=2, focusdir=M.vec_from_aed(45, 0), focuswidth=120)),
    ("irregular", "point-behind", ["pos 0.3 5 0"], dict(pos=(0.3, 5, 0))),
    ("irregular", "focused", ["pos -0.5 1.5 0"], dict(pos=(-0.5, 1.5, 0))),
    ("stacked", "point-near", ["pos 0.2 2.8 0"], dict(pos=(0.2, 2.8, 0))),
    ("modules8", "point", ["aed 30 0 3"], dict(pos=M.vec_from_aed(30, 0, 3))),
    ("dome3d", "point-3d", ["pos 1 3 2"], dict(pos=(1, 3, 2))),
    ("dome3d", "focused-3d", ["pos 0.3 0.2 0.5"], dict(pos=(0.3, 0.2, 0.5))),
    ("dome3d", "plane-3d", ["type 3", "aed -60 30 5"], dict(pos=M.vec_from_aed(-60, 30, 5), type=3)),
    # sweet-spot selection (roadmap item 8): "!" = a system message (not to the source); the model gets
    # sweet=(cx, cy, r, margin) when the selection is on.  "sweet on 0" after "sweet on 1" must give plain WFS
    # (A/B), and the area must survive switching off and on.
    ("modules8", "sweet-point", ["!sweet 0.1 -0.2 0.4 0.3", "!sweet on 1", "pos 0.3 4 0"],
     dict(pos=(0.3, 4, 0), sweet=(0.1, -0.2, 0.4, 0.3))),
    ("modules8", "sweet-plane", ["!sweet -0.3 0.2 0.25", "!sweet on 1", "type 3", "aed 40 0 4"],
     dict(pos=M.vec_from_aed(40, 0, 4), type=3, sweet=(-0.3, 0.2, 0.25, 0.3))),
    ("ring16", "sweet-focused", ["!sweet 0 -0.5 0.3 0.5", "!sweet on 1", "pos 0.2 0.4 0"],
     dict(pos=(0.2, 0.4, 0), sweet=(0, -0.5, 0.3, 0.5))),
    # auto type, a source moving from inside to just outside the array: normal as soon as it is outside (the
    # hysteresis band lies inside only; with a band around the array it stayed focused and silent)
    ("modules8", "auto-out", ["pos 0.39 0.5 0", "pos 0.39 1.3 0"], dict(pos=(0.39, 1.3, 0))),
    # a source at / just inside the array: the near term of the window keeps the speakers next to it (the ray
    # test alone left none, the source fell silent while crossing the array)
    ("modules8", "sweet-near", ["!sweet 0 0 0.5 0.3", "!sweet on 1", "pos 0.39 1.22 0"],
     dict(pos=(0.39, 1.22, 0), sweet=(0, 0, 0.5, 0.3))),
    ("modules8", "sweet-inside", ["!sweet 0 0 0.5 0.3", "!sweet on 1", "type 1", "pos 0.39 1.1 0"],
     dict(pos=(0.39, 1.1, 0), type=1, sweet=(0, 0, 0.5, 0.3))),
    ("modules8", "sweet-off", ["!sweet 0.1 -0.2 0.4 0.3", "!sweet on 1", "!sweet on 0", "pos 0.3 4 0"],
     dict(pos=(0.3, 4, 0))),
    ("modules8", "sweet-off-on", ["!sweet on 1", "!sweet 0.1 -0.2 0.4 0.3", "!sweet on 0", "!sweet on 1", "pos 0.3 4 0"],
     dict(pos=(0.3, 4, 0), sweet=(0.1, -0.2, 0.4, 0.3))),
]


def read_wav_float(path):
    with open(path, "rb") as f:
        data = f.read()
    pos, fmt, raw = 12, None, None
    while pos + 8 <= len(data):
        cid, size = data[pos:pos + 4], struct.unpack("<I", data[pos + 4:pos + 8])[0]
        body = data[pos + 8:pos + 8 + size]
        if cid == b"fmt ":
            fmt = struct.unpack("<HHIIHH", body[:16])
        elif cid == b"data":
            # Pd (seen in 0.55) leaves the size at 0 if it quits right after "stop": take the rest of the file
            raw = body if 0 < size <= len(data) - pos - 8 else data[pos + 8:]
            break
        pos += 8 + size + (size & 1)
    nch, bits = fmt[1], fmt[5]
    assert bits == 32, bits
    nfr = len(raw) // (4 * nch)
    return np.frombuffer(raw[:nfr * 4 * nch], dtype="<f4").reshape(-1, nch)


def recorder(p, nch, path, frames, name, start="rec-start", write="rec-write", x=10, y=650):
    """Record nch signals into tables and save them with [soundfiler] (synchronous).

    [writesf~] is not reliable in batch mode: Pd (seen in 0.55) loses buffered data when
    quitting right after "stop".  Returns the [tabwrite~] objects (inlet 0 = signal);
    send a bang to `start` to start and to `write` to save the file.
    """
    arrs = [f"{name}-{k}" for k in range(nch)]
    tws = []
    rs = p.obj(x, y, f"r {start}")
    for k, a in enumerate(arrs):
        p.obj(x + 90 * (k % 10), y + 30 + 20 * (k // 10) + 100, f"table {a} {int(frames)}")
        tw = p.obj(x + 90 * (k % 10), y + 30 + 20 * (k // 10), f"tabwrite~ {a}")
        p.connect(rs, 0, tw, 0)
        tws.append(tw)
    rw = p.obj(x + 300, y, f"r {write}")
    wm = p.msg(x + 300, y + 400, f"write -bytes 4 {path} " + " ".join(arrs))
    sf = p.obj(x + 300, y + 430, "soundfiler")
    p.connect(rw, 0, wm, 0)
    p.connect(wm, 0, sf, 0)
    return tws


def build_patch(S, msgs, path, wav):
    """[wfs.mcsystem~] with one source loads the setup; the speaker bus is recorded via [wfs.mcmon~]."""
    nspk = len(S["spk"])
    p = Patch(1200, 800)
    sysm = p.obj(10, 40, f"wfs.mcsystem~ {NS} 1 {nspk} {S['maxdelay']}")
    lb = p.obj(10, 10, "loadbang")
    ld = p.msg(100, 10, "load setup.wfs.txt")  # relative to this patch
    p.connect(lb, 0, ld, 0)
    p.connect(ld, 0, sysm, 0)
    if os.environ.get("WFS_STAGGER"):   # staggered scheduler (K sources per 2 ms tick) with the synchronous apply
        sg = p.msg(100, 25, f"stagger {os.environ['WFS_STAGGER']}")
        p.connect(lb, 0, sg, 0)
        p.connect(sg, 0, sysm, 0)
    d = p.obj(300, 10, "del 5")
    p.connect(lb, 0, d, 0)
    m = p.msg(300, 40, ", ".join(x[1:] if x.startswith("!") else f"src 0 {x}" for x in msgs))
    p.connect(d, 0, m, 0)
    p.connect(m, 0, sysm, 0)
    st = p.msg(500, 40, "; pd dsp 1; rec-start bang")
    p.connect(d, 0, st, 0)
    di = p.obj(300, 110, f"del {T_IMP * 1000:g}")
    p.connect(lb, 0, di, 0)
    one = p.msg(300, 140, "1")
    p.connect(di, 0, one, 0)
    sig = p.obj(300, 170, "sig~ 0")
    p.connect(one, 0, sig, 0)
    rz = p.obj(300, 200, "rzero~ 1")
    p.connect(sig, 0, rz, 0)
    src = p.obj(300, 240, f"wfs.in~ {NS} 0")
    p.connect(rz, 0, src, 0)
    mon = p.obj(10, 240, f"wfs.mcmon~ {NS}")
    sn = p.obj(10, 270, f"snake~ out {nspk}")
    p.connect(mon, 0, sn, 0)
    chunks = [list(range(a, min(a + 32, nspk))) for a in range(0, nspk, 32)]
    for c, ch in enumerate(chunks):
        tws = recorder(p, len(ch) + 1, f"{wav}.{c}.wav", (T_IMP + 0.45) * SR, f"rec{c}", x=10 + 1000 * c)
        p.connect(rz, 0, tws[-1], 0)
        for k, j in enumerate(ch):
            p.connect(sn, j, tws[k], 0)
    dq = p.obj(600, 110, f"del {T_IMP * 1000 + 400:g}")
    p.connect(lb, 0, dq, 0)
    q = p.msg(600, 140, "; rec-write bang; pd quit")
    p.connect(dq, 0, q, 0)
    p.save(path)


def model(S, srckw):
    g = M.Globals(c=S["c"], ref=tuple(S["ref"]), dim=S["dim"], d0=S["d0"], rmin=S["rmin"], pf=0,
                  flo=100.0, fhi=1000.0, hyst=S["hyst"], fsoft=S["fsoft"],
                  hull=[(n[0], n[1], n[2], d) for n, d in S["planes"]])
    spks = []
    for sp in S["spk"]:
        w = sp.weight * sp.taper * 10 ** (sp.gain_db / 20)
        n = wfsgen.unit(sp.normal)
        spks.append(M.Speaker(*sp.pos, *n, w, wfsgen.dist(sp.pos, S["ref"])))
    srckw = dict(srckw)
    sw = srckw.pop("sweet", None)  # (cx, cy, r, margin): the sweet-spot selection is on
    ss = M.SweetSpot((sw[0], sw[1], 0.0), sw[2], sw[3]) if sw else None
    s = M.Source(**srckw)
    params = M.source_params(g, s)
    return params, [(M.tap(params, sp)[0], M.tap(params, sp)[1] * M.sweet_window(params, sp, ss)) for sp in spks]


def run_case(setup, name, msgs, srckw, outdir):
    with open(os.path.join(ROOT, "setups", f"{setup}.json")) as f:
        spec = json.load(f)
    spec["prefilter"] = {"type": "off"}  # the model's delay/gain only (prefilter: tests/prefiltertest.py)
    S = wfsgen.build_setup(spec)
    cdir = os.path.join(outdir, f"{setup}-{name}")
    os.makedirs(cdir, exist_ok=True)
    wfsgen.write_txt(S, os.path.join(cdir, "setup.wfs.txt"))
    patch = os.path.join(cdir, "case.pd")
    wav = os.path.join(cdir, "out")
    for old in glob.glob(wav + ".*.wav"):
        os.remove(old)
    build_patch(S, msgs, patch, wav)
    r = subprocess.run([PD, "-nogui", "-noaudio", "-batch", "-r", str(SR), "-stderr",
                        "-path", os.path.join(ROOT, "lib"), patch],
                       capture_output=True, text=True, timeout=120)
    errs = [ln for ln in (r.stdout + r.stderr).splitlines()
            if ln.strip() and not any(k in ln for k in ("declare", "realloc called", "biggest amplitude", "pd-watchdog", "pdlua", "lua version"))]
    parts = [read_wav_float(f"{wav}.{c}.wav") for c in range((len(S["spk"]) + 31) // 32)]
    ref = parts[0][:, -1]
    nmin = min(len(q) for q in parts)
    x = np.concatenate([q[:nmin, :-1] for q in parts], axis=1)
    t0 = int(np.argmax(np.abs(ref)))
    params, exp = model(S, srckw)
    gmax = max(max(abs(g) for _, g in exp), 1e-12)
    meas = []
    for j, (de, ge) in enumerate(exp):
        y = x[:, j].astype(float)
        k = int(np.argmax(np.abs(y))) if np.max(np.abs(y)) > 0 else t0
        lo, hi = max(k - 6, 0), k + 7
        seg = y[lo:hi]
        gm = seg.sum()
        dm = ((np.arange(lo, hi) * seg).sum() / gm - t0) / SR * 1000 if abs(gm) > 1e-9 else float("nan")
        meas.append((dm, gm))
    # the engine adds a whole number of blocks of latency: take it from the loudest taps
    blk = 64 / SR * 1000
    # (finite only: a tap that should play but is silent has no delay; the gain check below reports it)
    offs = [dm - de for (de, ge), (dm, _) in zip(exp, meas) if abs(ge) / gmax > 1e-3 and np.isfinite(dm)]
    lat = round(float(np.median(offs)) / blk) * blk if offs else 0.0
    worst_d, worst_g, rows = 0.0, 0.0, []
    for j, ((de, ge), (dm, gm)) in enumerate(zip(exp, meas)):
        eg = abs(gm - ge) / gmax
        ed = abs(dm - lat - de) if abs(ge) / gmax > 1e-3 else 0.0
        worst_g, worst_d = max(worst_g, eg), max(worst_d, ed)
        rows.append((j, de, dm - lat, ge, gm))
    ok = worst_g < 2e-3 and worst_d < 0.05 and np.all(np.isfinite(x))
    print(f"{'PASS' if ok else 'FAIL'} {setup:10s} {name:15s} sigma={params[0]:+d} max|dgain|={worst_g:.1e} (rel) "
          f"max|ddelay|={worst_d:.4f} ms (latency {lat / blk:.0f} blocks)")
    if not ok:
        for j, de, dm, ge, gm in rows:
            print(f"   spk {j:3d}: delay model {de:8.3f} pd {dm:8.3f} | gain model {ge:9.5f} pd {gm:9.5f}")
    if errs:
        print("   pd output:", *errs[:10], sep="\n     ")
    return ok


def main():
    outdir = os.path.join(ROOT, "build", "test")
    os.makedirs(outdir, exist_ok=True)
    sel = sys.argv[1:]
    res = [run_case(*c, outdir) for c in CASES if not sel or c[0] in sel or f"{c[0]}/{c[1]}" in sel]
    print(f"{sum(res)}/{len(res)} passed")
    sys.exit(0 if all(res) else 1)


if __name__ == "__main__":
    main()
