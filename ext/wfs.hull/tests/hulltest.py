#!/usr/bin/env python3
"""The [wfs.hull] external against its abstraction lib/wfs.hull.pd (tests/abtest.py): random planes and sources, also no plane."""
import os, random, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tests"))
import abtest as T


def main():
    rnd = random.Random(11)
    cs = []
    for k in range(60):
        n = 0 if k % 15 == 7 else rnd.choice([1, 2, 4, 6, 12])
        planes = []
        for _ in range(n):
            v = [rnd.uniform(-1, 1) for _ in range(3)]
            m = sum(x * x for x in v) ** 0.5 or 1.0
            planes.append([x / m for x in v] + [rnd.uniform(-2, 5)])
        cs.append((planes, [rnd.uniform(-8, 8) for _ in range(3)]))
    with T.keep_dir() as tmp:
        T.build(tmp, "wfs.hull")
        g = T.Gen()
        arr = {nm: g.obj(f"table {T.NS}_{nm} 16") for nm in ("hnx", "hny", "hnz", "hd")}
        rn = g.obj("r set_n")
        ext, ab = g.obj(f"wfs.hull {T.NS} 0"), g.obj(f"wfs.hull-abs {T.NS} 1")
        g.conn(rn, ext, 1); g.conn(rn, ab, 1)
        for i, c in enumerate("xyz"):
            r, a, b = g.obj(f"r set_s{c}"), g.obj(f"v {T.NS}_0_s{c}"), g.obj(f"v {T.NS}_1_s{c}")
            g.conn(r, a); g.conn(r, b)
        rb = g.obj("r go")
        g.conn(rb, ext); g.conn(rb, ab)
        rd, rm = g.obj("r dump"), g.obj("r mark")
        g.conn(rm, g.obj("print M"))
        for tag, s in (("E", 0), ("A", 1)):
            v = g.obj(f"v {T.NS}_{s}_shull")
            g.conn(rd, v); g.conn(v, g.obj(f"print {tag}_shull"))
        parts = []
        for i, (planes, p) in enumerate(cs):
            parts.append(f"mark {i}")
            for j, nm in enumerate(("hnx", "hny", "hnz", "hd")):
                parts.append(f"{T.NS}_{nm} 0 " + " ".join(f"{pl[j]:.9g}" for pl in planes) if planes else f"{T.NS}_{nm} 0 0")
            parts.append(f"set_n {len(planes)}")
            for c, val in zip("xyz", p):
                parts.append(f"set_s{c} {val:.9g}")
            parts += ["go bang", "dump bang"]
        pf = os.path.join(tmp, "t.pd")
        g.finish(parts, pf)
        got = T.parse(T.run(tmp, pf))
    bad = T.compare(got, len(cs), ["shull"])
    ok = not bad and len(got["E"]) == len(cs)
    print("hulltest:", "ok" if ok else f"FAILED ({bad} differences, {len(got['E'])}/{len(cs)} cases)")
    sys.exit(0 if ok else 1)


main()
