#!/usr/bin/env python3
"""[pd~] with 16 channels to the subprocess and 64 back, as our patch changes how it transfers data (tests/docker/pd-tilde-speed.patch):
the signals must come back exactly, and so must long lists with numbers and symbols. Also shows the load of both processes.

    venv/bin/python tests/pdtildetest.py [seconds]
"""

from __future__ import annotations

import os
import random
import re
import subprocess
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pdtest import PD, SR, read_wav_float  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# not 64 each way: in Linux, both pipes (64 kB) would be full with 5 blocks, and the two processes wait for each other forever
NIN, NOUT, FIFO = 16, 64, 5
LISTS = (1, 254, 255, 256, 257, 600)        # the subprocess reads 256 atoms at a time


class Patch:
    def __init__(self):
        self.boxes, self.cords = [], []

    def box(self, text, *src, kind="obj"):
        """src: (object, outlet) or (object, outlet, inlet)"""
        self.boxes.append(f"#X {kind} 0 0 {text};")
        self.cords += [(s[0], s[1], len(self.boxes) - 1, s[2] if len(s) > 2 else 0) for s in src]
        return len(self.boxes) - 1

    def msg(self, text, *src):
        return self.box(text, *src, kind="msg")

    def write(self, path):
        with open(path, "w") as f:
            f.write("\n".join(["#N canvas 0 0 600 400 12;", *self.boxes, *("#X connect %d %d %d %d;" % c for c in self.cords), ""]))


def main():
    secs = float(sys.argv[1]) if len(sys.argv) > 1 else 5.0
    out = os.path.join(ROOT, "build", "test", "pdtilde")
    os.makedirs(out, exist_ok=True)
    c = Patch()             # the subprocess: gives back what it gets
    a, b = (c.box(" ".join([f"{name}~", *(str(k + 1) for k in range(n))])) for name, n in (("adc", NIN), ("dac", NOUT)))
    c.cords += [(a, k % NIN, b, k) for k in range(NOUT)]
    c.box("stdout", (c.box("list trim", (c.box("list prepend back", (c.box("r there"), 0)), 0)), 0))
    r = c.box("t b b", (c.box("r load"), 0))
    cpu = c.box("cputime", (r, 1, 1), (r, 0))       # the time since the last question, then from the start again
    c.box("stdout", (c.msg("child \\$1", (cpu, 0)), 0))
    c.msg("\\; pd dsp 1", (c.box("loadbang"), 0))
    c.write(os.path.join(out, "child.pd"))

    p, rnd = Patch(), random.Random(3)
    lists = [[rnd.choice([round(rnd.uniform(-1e3, 1e3), 2), f"s{rnd.randrange(99)}_ä"]) for _ in range(n)] for n in LISTS]
    lb = p.box("loadbang")

    def at(ms):
        return p.box(f"del {ms}", (lb, 0)), 0

    sig = [p.box(f"*~ {k + 1}", (p.box("noise~"), 0)) for k in range(NIN)]
    pdt = p.box(f"pd~ -ninsig {NIN} -noutsig {NOUT} -fifo {FIFO}", *((s, 0, k) for k, s in enumerate(sig)))
    p.msg("\\; pd dsp 1", at(0))
    for ms, m in ((10, "pd~ start -nogui -noprefs child.pd"), *((300 + 10 * k, " ".join(["there", *map(str, v)])) for k, v in enumerate(lists)),
                  (1000, "load bang"), (1000 + 1000 * secs, "load bang")):
        p.cords.append((p.msg(m, at(ms)), 0, pdt, 0))
    b = p.box("t b b", at(1000))
    q = p.box("t b", at(1000 + 1000 * secs))
    cpu = p.box("cputime", (b, 0), (q, 0, 1))
    p.box("print parent", (cpu, 0))
    p.box("print says", (pdt, 0))
    ends, start = [0, 1, 31, 62, 63], at(500)
    names = []
    for k in ends:
        for nm, src in ((f"i{k}", (sig[k % NIN], 0)), (f"o{k}", (pdt, k + 1))):
            p.box(f"table {nm} 8192")
            p.box(f"tabwrite~ {nm}", src, start)
            names.append(nm)
    sf = p.box("soundfiler")
    p.cords.append((p.msg(f"write -wave -bytes 4 {out}/sig.wav {' '.join(names)}", at(1050 + 1000 * secs)), 0, sf, 0))
    p.msg("\\; pd quit", at(1100 + 1000 * secs))
    p.write(os.path.join(out, "parent.pd"))
    r = subprocess.run([PD, "-nogui", "-noprefs", "-nosound", "-batch", "-r", str(SR), "-open", os.path.join(out, "parent.pd")],
                       capture_output=True, text=True, timeout=120)
    says = r.stderr + r.stdout

    x = np.asarray(read_wav_float(os.path.join(out, "sig.wav")))
    x = x if x.shape[0] > x.shape[1] else x.T
    d = FIFO * 64
    sound = all(np.abs(x[:, 2 * k]).max() > 0.5 and np.array_equal(x[:-d, 2 * k], x[d:, 2 * k + 1]) for k in range(len(ends)))
    want = [" ".join("%g" % v if isinstance(v, float) else v for v in ls) for ls in lists]
    got = re.findall(r"^says: back (.*)$", says, re.M)
    load = [float(m) / secs / 10 for m in (*re.findall(r"^parent: (\S+)", says, re.M)[-1:], *re.findall(r"^says: child (\S+)", says, re.M)[-1:])]
    print(f"pdtildetest: {NIN} channels to the subprocess, {NOUT} back: signals {'exact' if sound else 'WRONG'}, lists {'exact' if got == want else 'WRONG'}, load [%]: "
          + ", ".join(f"{n} {v:.1f}" for n, v in zip(("parent", "subprocess"), load)))
    if not (sound and got == want):
        print(says[-3000:])
        sys.exit(1)


main()
