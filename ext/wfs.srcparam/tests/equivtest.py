#!/usr/bin/env python3
"""[wfs.srcparam] (the C external) against its abstraction lib/wfs.srcparam.pd, in Pd.

    python3 equivtest.py [n_cases] [seed]          (PD=/path/to/pd, PDINCLUDE=dir of m_pd.h)

Random state lists (selector 1 and 2 each) go to both objects (the abstraction is copied to wfs.srcparam-abs.pd so both
load at once); every outlet is logged, and external and abstraction must agree (rel. 2e-4: float against Pd's double expr)
in the number of outputs, their order and values.  Together with test_core.py (core = tools/wfsmodel.py) C = abstraction = model."""
import glob, os, random, shutil, subprocess, sys, tempfile

here = os.path.dirname(os.path.abspath(__file__))
EXT = os.path.join(here, "..")
LIB = os.path.join(here, "..", "..", "..", "lib")
PD = os.environ.get("PD") or (sorted(glob.glob("/Applications/Pd-0.5*.app/Contents/Resources/bin/pd")) or ["pd"])[-1]
TOL = 2e-4


def include_dir():
    for d in (os.environ.get("PDINCLUDE"), os.path.join(os.path.dirname(PD), "..", "src"),
              os.path.join(os.path.dirname(PD), "..", "include", "pd"), "/usr/local/include/pd", "/usr/include/pd"):
        if d and os.path.exists(os.path.join(d, "m_pd.h")):
            return d
    sys.exit("m_pd.h not found (set PDINCLUDE)")


def build(dirn):
    shutil.copy(os.path.join(LIB, "wfs.srcparam.pd"), os.path.join(dirn, "wfs.srcparam-abs.pd"))
    ext = "pd_darwin" if sys.platform == "darwin" else "pd_linux"
    flags = ["-undefined", "dynamic_lookup"] if sys.platform == "darwin" else ["-lm"]
    subprocess.check_call(["cc", "-O2", "-shared", "-fPIC", "-I" + include_dir(), "-I" + EXT, os.path.join(EXT, "wfs.srcparam.c"),
                           "-o", os.path.join(dirn, "wfs.srcparam." + ext)] + flags)


def rnd_state(rng):
    u = rng.uniform
    fd = rng.random() < 0.3
    ref = (u(-1, 1), u(-1, 1), rng.choice([0, 1.2]))
    pos = ref if rng.random() < 0.05 else (u(-8, 8), u(-8, 8), rng.choice([0, u(-2, 2)]))
    return [*pos, rng.choice([0, 0, 1, 2, 3]), u(-30, 12), u(-12, 0), rng.choice([0, 1, 3]), rng.choice([0, 0.5, 1, 2]),
            u(5, 100), rng.randint(0, 1), u(0.1, 1), rng.choice([0.2, 10, 30]), int(fd), u(-1, 1), u(-1, 1), u(-1, 1),
            rng.choice([-10, 90, 180, 360, 400]), rng.randint(0, 1), *ref, 343.0, u(5, 60), rng.randint(0, 1), u(0, 0.5), u(50, 200),
            rng.choice([0, 0.3]), rng.choice([0, 0.1, 0.4]), rng.choice([-1, 0, 1]), u(-6, 6)]


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 300
    rng = random.Random(int(sys.argv[2]) if len(sys.argv) > 2 else 1)
    tmp = tempfile.mkdtemp()
    build(tmp)
    lines = []
    for _ in range(n):
        st = " ".join(repr(float(v)) for v in rnd_state(rng))
        lines += [f"in 1 {st};", f"in 2 {st};"]
    open(os.path.join(tmp, "cases.txt"), "w").write("\n".join(lines) + "\n")
    rf = os.path.join(tmp, "res.txt")
    p = ["#N canvas 0 0 600 400 10;", "#X obj 10 10 qlist;", "#X obj 10 40 r in;", "#X obj 10 70 t a a;",
         "#X obj 10 100 wfs.srcparam;", "#X obj 200 100 wfs.srcparam-abs;", "#X obj 10 130 textfile;", "#X obj 10 160 del 500;",
         "#X obj 10 190 loadbang;", "#X msg 10 220 read cases.txt cr;", "#X msg 10 250 write res.txt cr;", "#X obj 200 250 del 1000;",
         "#X msg 10 280 bang;", "#X obj 300 250 del 1500;", "#X msg 300 280 \\; pd quit;"]
    # index: 0 qlist 1 r in 2 t a a 3 ext 4 abs 5 textfile 6 del 7 loadbang 8 read msg 9 write msg 10 del 11 bang msg
    conns = [(1, 0, 2, 0), (2, 0, 3, 0), (2, 1, 4, 0), (7, 0, 8, 0), (8, 0, 0, 0), (7, 0, 11, 0), (11, 0, 0, 0), (0, 1, 10, 0), (10, 0, 9, 0), (9, 0, 5, 0), (0, 1, 12, 0), (12, 0, 13, 0)]
    # tag every outlet: ext e0..e3, abs a0..a3 -> [list prepend add TAG] -> [list trim] -> textfile
    k = len(p) - 1
    objs = list(p[1:])
    cl = [(a, b, c, d) for a, b, c, d in conns]
    for who, src in (("e", 3), ("a", 4)):
        for o in range(4):
            objs.append(f"#X obj {10 + 150 * o + (0 if who == 'e' else 600)} 330 list prepend add {who}{o};")
            objs.append(f"#X obj {10 + 150 * o + (0 if who == 'e' else 600)} 360 list trim;")
            i = len(objs) - 1
            cl += [(src, o, i - 1, 0), (i - 1, 0, i, 0), (i, 0, 5, 0)]
    text = [p[0]] + objs + [f"#X connect {a} {b} {c} {d};" for a, b, c, d in cl]
    pf = os.path.join(tmp, "t.pd")
    open(pf, "w").write("\n".join(text) + "\n")
    r = subprocess.run([PD, "-nogui", "-noaudio", "-stderr", "-path", tmp, "-path", LIB, pf], capture_output=True, text=True, timeout=300, cwd=tmp)
    if not os.path.exists(rf):
        sys.exit("no result file\n" + r.stdout[-1500:] + r.stderr[-2000:])
    rows = {"e": [], "a": []}
    for ln in open(rf).read().split("\n"):
        t = ln.strip().rstrip(";").split()
        if t and t[0][0] in "ea" and t[0][1:].isdigit():
            rows[t[0][0]].append((t[0], [float(v) for v in t[1:]]))
    bad = 0
    if len(rows["e"]) != len(rows["a"]) or not rows["e"]:
        sys.exit(f"output counts differ: external {len(rows['e'])}, abstraction {len(rows['a'])}\n" + r.stderr[-1500:])
    for i, ((te, ve), (ta, va)) in enumerate(zip(rows["e"], rows["a"])):
        ok = te[1:] == ta[1:] and len(ve) == len(va) and all(abs(x - y) <= TOL * max(1.0, abs(x), abs(y)) for x, y in zip(ve, va))
        if not ok:
            bad += 1
            if bad <= 8:
                print("mismatch", i, te, ve, ta, va)
    print(f"wfs.srcparam external vs abstraction: {len(rows['e']) - bad}/{len(rows['e'])} outputs agree ({n} cases)")
    if "error" in r.stderr.lower():
        print(r.stderr[-1500:])
    sys.exit(1 if bad else 0)


main()
