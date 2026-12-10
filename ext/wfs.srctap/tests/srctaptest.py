#!/usr/bin/env python3
"""The [wfs.srctap] external against its abstraction lib/wfs.srctap.pd (tests/abtest.py): random sources (all types, focused and
not, given / default focus direction, at the reference point, auto sigma with every hysteresis case and memory)."""
import os, random, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tests"))
import abtest as T

SRC = ["stype", "shull", "sx", "sy", "sz", "sfw", "sfg", "sfgx", "sfgy", "sfgz", "smx", "sro", "ssig"]   # ssig: the memory of the auto mode
GLOB = ["hyst", "rx", "ry", "rz", "C", "d0", "K"]
OUT = ["ssig", "sR", "tx", "ty", "tz", "tg", "ta", "td0", "tt", "tfx", "tfy", "tfz", "tfc"]


def main():
    rnd = random.Random(5)
    cs = []
    for k in range(150):
        ref = [rnd.uniform(-1, 1) for _ in range(3)]
        pos = [rnd.uniform(-8, 8) for _ in range(3)]
        if k % 10 == 3:
            pos = list(ref)                                   # at the reference point
        if k % 10 == 4:
            pos = [ref[0] + 0.0005, ref[1], ref[2]]           # inside the 1 mm focus floor
        gv = [rnd.uniform(-1, 1) for _ in range(3)]
        m = sum(x * x for x in gv) ** 0.5 or 1.0
        src = [rnd.choice([0, 1, 2, 3, 0]), rnd.choice([-1.5, -0.1, 0.0, 0.1, 0.19, 0.2, 0.3, 2.0, rnd.uniform(-3, 3)]), *pos,
               rnd.choice([0, 30, 90, 180, 360, 400, -20, rnd.uniform(0, 360)]), rnd.choice([0, 1]), *(x / m for x in gv),
               rnd.choice([0.0, 0.005, 0.3, 1.0, 2.5]), rnd.choice([0.0, 6.0206, 12.0, -3.0, rnd.uniform(0, 20)]), rnd.choice([-1, 0, 1])]
        gl = [0.2, *ref, rnd.uniform(0.01, 0.2), rnd.choice([0.0, 30.0, 13.0]), 1000 / rnd.choice([343.0, 340.0])]
        cs.append((src, gl))
    with T.keep_dir() as tmp:
        T.build(tmp, "wfs.srctap")
        g = T.Gen()
        for n in GLOB:
            g.conn(g.obj(f"r set_{n}"), g.obj(f"v {T.NS}_{n}"))
        for s in (0, 1):
            for n in SRC:
                g.conn(g.obj(f"r set_{n}"), g.obj(f"v {T.NS}_{s}_{n}"))
        ext, ab = g.obj(f"wfs.srctap {T.NS} 0"), g.obj(f"wfs.srctap-abs {T.NS} 1")
        rb = g.obj("r go")
        g.conn(rb, ext); g.conn(rb, ab)
        rd, rm = g.obj("r dump"), g.obj("r mark")
        g.conn(rm, g.obj("print M"))
        for tag, s in (("E", 0), ("A", 1)):
            for n in OUT:
                v = g.obj(f"v {T.NS}_{s}_{n}")
                g.conn(rd, v); g.conn(v, g.obj(f"print {tag}_{n}"))
        parts = []
        for i, (src, gl) in enumerate(cs):
            parts.append(f"mark {i}")
            parts += [f"set_{n} {v:.9g}" for n, v in zip(GLOB, gl)]
            parts += [f"set_{n} {v:.9g}" for n, v in zip(SRC, src)]
            parts += ["go bang", "dump bang"]
        pf = os.path.join(tmp, "t.pd")
        g.finish(parts, pf)
        got = T.parse(T.run(tmp, pf))
    bad = T.compare(got, len(cs), OUT)
    ok = not bad and len(got["E"]) == len(cs)
    print("srctaptest:", "ok" if ok else f"FAILED ({bad} differences, {len(got['E'])}/{len(cs)} cases)")
    sys.exit(0 if ok else 1)


main()
