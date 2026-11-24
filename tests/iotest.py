#!/usr/bin/env python3
"""wfs.mcdac~ and wfs.mcadc~: channel offsets and the setup's 'out' mapping.

A sub-process ([pd~], used here as the sound card) runs
  * a fake speaker bus io-spk with 8 channels of the values 1..8 -> [wfs.mcdac~ io 2]
    (offset 2; speakers 0 and 1 remapped by 'out 0 9' / 'out 1 10' -> channels 11, 12),
  * [wfs.mcadc~ io 3 1 2]: audio inputs 2..4 -> sources 2..4 (read back from catch~ io-in-<i>).
The parent feeds 10, 20, 30, 40 into the inputs 1..4 and reads the 12 outputs.

The steps are driven by the sub-process, not by fixed delays (it may need longer to start than a
delay allows, e.g. on a busy CI runner): it sends "ready" once its patch is loaded; then the parent
sends "go" (the setup's out mapping), measures 200 ms later and quits after another 100 ms. A
watchdog quits after 10 s (logical time) if "ready" never comes.

    tests/docker/run.sh python3 tests/iotest.py
"""

from __future__ import annotations

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pdpatch import Patch  # noqa: E402
from pdtest import PD, SR  # noqa: E402

NOUT = 12


def sub_patch(path):
    p = Patch()
    p.obj(0, 0, f"declare -path {os.path.join(ROOT, 'lib')}")
    p.obj(0, 0, "wfs.config io 8 1")
    sg = p.obj(0, 0, "sig~ 1 2 3 4 5 6 7 8")
    sd = p.obj(0, 0, "send~ io-spk 8")
    p.connect(sg, 0, sd, 0)
    p.obj(0, 0, "wfs.mcdac~ io 2")
    p.obj(0, 0, "wfs.mcadc~ io 3 1 2")
    r = p.obj(0, 0, "r go")
    m = p.msg(0, 0, "; io-built bang; io-g-out 0 9; io-g-out 1 10; io-spk-load bang")
    p.connect(r, 0, m, 0)
    rr = p.obj(0, 0, "r report")
    so = p.obj(0, 0, "stdout")
    # loaded (the abstractions' loadbangs come before this one): tell the parent
    lb = p.obj(0, 0, "loadbang")
    rd = p.msg(0, 0, "ready")
    p.connect(lb, 0, rd, 0)
    p.connect(rd, 0, so, 0)
    for i in (2, 3, 4):  # (one line per value: no fan-out order to rely on)
        c = p.obj(0, 0, f"catch~ io-in-{i}")
        s = p.obj(0, 0, "snapshot~")
        p.connect(c, 0, s, 0)
        p.connect(rr, 0, s, 0)
        lp = p.obj(0, 0, f"list prepend adc {i}")
        p.connect(s, 0, lp, 0)
        p.connect(lp, 0, so, 0)
    p.save(path)


def parent_patch(path, sub):
    p = Patch()
    lb = p.obj(0, 0, "loadbang")
    pdt = p.obj(0, 0, f"pd~ -ninsig 4 -noutsig {NOUT} -fifo 5")
    st = p.msg(0, 0, f"pd~ start -nogui {sub}, pd dsp 1")
    p.connect(lb, 0, st, 0)
    p.connect(st, 0, pdt, 0)
    dsp = p.msg(0, 0, "; pd dsp 1")
    p.connect(lb, 0, dsp, 0)
    for k, v in enumerate((10, 20, 30, 40)):
        s = p.obj(0, 0, f"sig~ {v}")
        p.connect(s, 0, pdt, k)
    # the sub-process says "ready" (outlet 0 of pd~): go, measure, quit
    rt = p.obj(0, 0, "route ready")
    p.connect(pdt, 0, rt, 0)
    go = p.msg(0, 0, "go bang")
    p.connect(rt, 0, go, 0)
    p.connect(go, 0, pdt, 0)
    d2 = p.obj(0, 0, "del 200")
    p.connect(rt, 0, d2, 0)
    rep = p.msg(0, 0, "report bang")
    p.connect(d2, 0, rep, 0)
    p.connect(rep, 0, pdt, 0)
    d3 = p.obj(0, 0, "del 300")
    p.connect(rt, 0, d3, 0)
    q = p.msg(0, 0, "; pd quit")
    p.connect(d3, 0, q, 0)
    wd = p.obj(0, 0, "del 10000")   # watchdog: no "ready"
    p.connect(lb, 0, wd, 0)
    wq = p.msg(0, 0, "; pd quit")
    p.connect(wd, 0, wq, 0)
    pr = p.obj(0, 0, "print SUB")
    p.connect(rt, 1, pr, 0)
    pd = p.obj(0, 0, "print DAC")
    for j in range(NOUT):
        s = p.obj(0, 0, "snapshot~")
        p.connect(pdt, j + 1, s, 0)
        p.connect(d2, 0, s, 0)
        lp = p.obj(0, 0, f"list prepend {j + 1}")
        p.connect(s, 0, lp, 0)
        p.connect(lp, 0, pd, 0)
    p.save(path)


def main():
    out = os.path.join(ROOT, "build", "test", "io")
    os.makedirs(out, exist_ok=True)
    sub = os.path.join(out, "sub.pd")
    sub_patch(sub)
    par = os.path.join(out, "parent.pd")
    parent_patch(par, sub)
    cmdline = [PD, "-nogui", "-noaudio", "-batch", "-r", str(SR), "-stderr", par]
    print(cmdline, file=sys.stderr)
    r = subprocess.run(cmdline,
                       capture_output=True, text=True, timeout=60)
    txt = r.stdout + r.stderr
    dacd, adcd = {}, {}
    for ln in txt.splitlines():
        w = ln.split()
        if ln.startswith("DAC:"):
            dacd[int(w[1])] = float(w[2])
        if ln.startswith("SUB:") and "adc" in w:
            adcd[int(w[-2])] = float(w[-1])
    dac = [dacd.get(j + 1) for j in range(NOUT)]
    adc = [adcd.get(i) for i in (2, 3, 4)]
    want_dac = [0, 0, 0, 0, 3, 4, 5, 6, 7, 8, 1, 2]  # speakers 2..7 -> 2+3..2+8, speaker 0 -> 11, 1 -> 12
    want_adc = [20, 30, 40]                          # inputs 2..4 -> sources 2..4
    ok_d, ok_a = dac == want_dac, adc == want_adc
    print(f"{'PASS' if ok_d else 'FAIL'} wfs.mcdac~ (offset 2, out map): outputs 1..{NOUT} = {dac} (want {want_dac})")
    print(f"{'PASS' if ok_a else 'FAIL'} wfs.mcadc~ (inputs 2..4 -> sources 2..4) = {adc} (want {want_adc})")
    if not (ok_d and ok_a):
        print("\n".join("   pd: " + ln for ln in txt.splitlines() if "priority" not in ln)[:3000])
    sys.exit(0 if ok_d and ok_a else 1)


if __name__ == "__main__":
    main()
