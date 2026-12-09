#!/usr/bin/env python3
"""Equivalence of the abstraction wfs.calc.pd against tools/wfsmodel.py (the C external is not tested here for now: it still
takes the state as a list, the abstraction reads the [v] values <ns>_<src>_ssig ... (see pd state)).

    python3 equivtest.py [n_cases] [seed]          (PD=/path/to/pd, PDINCLUDE=dir of m_pd.h; default: macOS app / system Pd)

The random setups and sources are those of test_core.py.  For every distinct speaker count one Pd batch run (-nogui) holds
the external and the abstraction (copied to wfs.calc-abs.pd, so both load at once) next to the tables, [v]s and texts of
a namespace 'e'; a qlist feeds every case (tables, state, dir, bang).  Per case three updates are sent: the first one
always jumps (output 1), the second with a current row close to the target ramps (2), the third with a row far off
jumps (1) - the outputs of the external and the abstraction must be the same.  The arrays dT gT gS gH after the first
update of both are compared with the model (rel. 5e-4, the scaling of test_core.py) and the two with each other."""
import glob, math, os, random, shutil, subprocess, sys, tempfile

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, here)
import test_core as T  # noqa: E402

M = T.M
EXT = os.path.join(here, "..")
LIB = os.path.join(here, "..", "..", "..", "lib")
TOL = 5e-4
PD = os.environ.get("PD") or (sorted(glob.glob("/Applications/Pd-0.5*.app/Contents/Resources/bin/pd")) or ["pd"])[-1]


def include_dir():
    cands = [os.environ.get("PDINCLUDE"), os.path.join(os.path.dirname(PD), "..", "src"),
             os.path.join(os.path.dirname(PD), "..", "include", "pd"), "/usr/local/include/pd", "/usr/include/pd"]
    for d in cands:
        if d and os.path.exists(os.path.join(d, "m_pd.h")):
            return d
    sys.exit("m_pd.h not found (set PDINCLUDE)")


def build(dirn):
    """The external and the abstraction under another name, in one folder."""
    shutil.copy(os.path.join(EXT, "..", "..", "lib", "wfs.calc.pd"), os.path.join(dirn, "wfs.calc-abs.pd"))
    # NOTE: the C external still takes the state as a list; it is not built here until it reads the [v] values too


def f(x):
    return repr(float(x))


def make_patch(n):
    """Written with explicit indices: objects first, then the connections."""
    objs, conns = [], []

    def add(s):
        objs.append(s)
        return len(objs) - 1
    y = [10]

    def at():
        y[0] += 25
        return y[0]
    for t in "sx sy sz snx sny snz sw sr ssub strim".split():
        add(f"#X obj 10 {at()} array define e_{t} 64;")
    for tag in "a":
        for t in "dC gC dT gT gS gH".split():
            add(f"#X obj 10 {at()} array define {tag}_{t} 64;")
    for nm in STATE_VALUES + DIR_VALUES:         # the source state, read by [wfs.calc] from [v e_0_ssig] ...
        r = add(f"#X obj 10 {at()} r set-{nm};")
        vv = add(f"#X obj 150 {y[0]} v {nm};")
        conns.append((r, 0, vv, 0))
    for v in "sweet_x sweet_y sweet_r sweet_m hyb_r hyb_act subpan hyb_m refx refy refz hpf budget".split():
        r = add(f"#X obj 10 {at()} r e_set_{v};")
        vv = add(f"#X obj 150 {y[0]} v e_{v};")
        conns.append((r, 0, vv, 0))
    for name in ("vpos", "subdirs"):
        r = add(f"#X obj 10 {at()} r e_{name}_cmd;")
        d = add(f"#X obj 150 {y[0]} text define e_{name};")
        conns.append((r, 0, d, 0))
    arg = f"e {n} a"
    inl = add(f"#X obj 400 20 r e_in;")
    ab = add(f"#X obj 600 60 wfs.calc-abs {arg} 0;")
    conns += [(inl, 0, ab, 0)]
    pre = add("#X obj 400 40 r e_pre;")             # wfs.mcvoice~ runs [wfs.vbap] before [wfs.calc] on every update
    vb = add("#X obj 400 60 wfs.vbap e 0;")
    conns += [(pre, 0, vb, 0)]
    res = add("#X obj 400 300 text define res;")
    rin = add("#X obj 400 270 r res-in;")
    ti = add("#X obj 400 285 text insert res 1e+06;")
    conns += [(rin, 0, ti, 0)]
    for tag, inst in (("ma", ab),):
        lp = add(f"#X obj 400 100 list prepend {tag};")
        s = add(f"#X obj 400 120 s res-in;")
        conns += [(inst, 0, lp, 0), (lp, 0, s, 0)]
    dump = add("#X obj 800 20 r e_dump;")
    tr = add("#X obj 800 50 t " + " ".join(["b"] * 4) + ";")
    conns.append((dump, 0, tr, 0))
    for i, (tag, t) in enumerate((tag, t) for tag in "a" for t in "dT gT gS gH".split()):
        g_ = add(f"#X obj 800 {80 + 40 * i} array get {tag}_{t} 0 {n};")
        lp = add(f"#X obj 800 {100 + 40 * i} list prepend {tag}-{t};")
        s = add("#X obj 800 {} s res-in;".format(120 + 40 * i))
        conns += [(tr, i, g_, 0), (g_, 0, lp, 0), (lp, 0, s, 0)]
    wr = add("#X obj 400 330 r res-write;")
    m = add("#X msg 400 350 write -c RESFILE;")
    conns += [(wr, 0, m, 0), (m, 0, res, 0)]
    q = add("#X obj 10 700 qlist;")
    lb = add("#X obj 10 650 loadbang;")
    tm = add("#X msg 10 680 2;")            # [v e_0_tthr]: the source's jump threshold [ms], read by [wfs.calc]
    tv = add("#X obj 60 680 v e_0_tthr;")
    conns += [(lb, 0, tm, 0), (tm, 0, tv, 0)]
    m2 = add("#X msg 10 670 read CASEFILE \\, rewind \\, bang;")
    conns += [(lb, 0, m2, 0), (m2, 0, q, 0)]
    return "#N canvas 0 0 1100 800 12;\n" + "\n".join(objs) + "\n" + "\n".join("#X connect %d %d %d %d;" % c for c in conns) + "\n"


STATE_VALUES = ["e_0_" + n for n in "ssig tx ty tz tg tfx tfy tfz tfc".split()] + ["e_fsoft", "e_K", "e_0_td0", "e_dim",
                                                                                       "e_rmin", "e_0_ta", "e_0_tt"]


DIR_VALUES = ["e_0_dir" + n for n in "bxyz"]   # directivity: wfs.src~ writes these values directly


def set_state(p):
    """sigma X Y Z G FX FY FZ FC FS K D0 dim rmin A T -> the [v] values (wfs.srctap and wfs.config write them)"""
    return [line("set-" + nm, f(v)) for nm, v in zip(STATE_VALUES, p)]


def line(*a):
    return " ".join(str(x) for x in a) + ";"


def case_lines(c, k, tmp):
    """The qlist lines of one case, and the model's expectations."""
    g, spks, p, ss, hy, pan, grp = c["g"], c["spks"], c["p"], c["ss"], c["hy"], c["pan"], c["grp"]
    n = len(spks)
    L = []
    tabs = {"sx": "x", "sy": "y", "sz": "z", "snx": "nx", "sny": "ny", "snz": "nz", "sw": "w", "sr": "r2"}
    for t, a in tabs.items():
        L.append(line("e_" + t, 0, *[f(getattr(s, a)) for s in spks]))
    L.append(line("e_ssub", 0, *[1 if s.sub else 0 for s in spks]))
    L.append(line("e_strim", 0, *[f(s.trim if s.sub else s.dly) for s in spks]))
    for v, x in T.cfg_vals(g, spks, ss, hy, pan).items():
        L.append(line("e_set_" + v.replace("-", "_"), f(x)))
    L += [line("e_set_ref" + n, f(v)) for n, v in zip("xyz", g.ref)]
    vf, sf = os.path.join(tmp, f"vpos{k}.txt"), os.path.join(tmp, f"subdirs{k}.txt")
    with open(vf, "w") as fh:
        fh.write("".join(f"{f(s.x)} {f(s.y)}\n" for s in spks if not s.sub))
    with open(sf, "w") as fh:
        fh.write("".join(f"{f(u[0])} {f(u[1])} {f(u[2])}\n" for u in grp))
    L.append(line("e_vpos_cmd", "read", "-c", vf))
    L.append(line("e_subdirs_cmd", "read", "-c", sf))
    dv = c["dcore"]
    D = model_d(c)
    L += [line("set-" + nm, f(v)) for nm, v in zip(DIR_VALUES, dv)]
    L.append(line("e_in", "thresh", 2.0))
    L.append(line("e_in", "reset"))
    L.append(line("a_gC", 0, *[1.0] * n))
    # update 1: always a jump (sigma_old = 99)
    L.append(line("a_dC", 0, *[f(d + 0.05) for d in D]))
    L += set_state(p)
    L += [line("e_pre", "bang"), line("e_in", "bang")]
    L.append("40;")                   # the abstraction's speaker loop is chunked (4 per tick): wait for it
    L.append(line("e_dump", "bang"))
    # update 2: the same source, a row close to the target: ramp
    L += set_state(p)
    L += [line("e_pre", "bang"), line("e_in", "bang")]
    L.append("40;")                   # the abstraction's speaker loop is chunked (4 per tick): wait for it
    # update 3: the row far off: jump
    L.append(line("a_dC", 0, *[f(d + 5.0) for d in D]))
    L += set_state(p)
    L += [line("e_pre", "bang"), line("e_in", "bang")]
    L.append("40;")                   # the abstraction's speaker loop is chunked (4 per tick): wait for it
    L.append(line("res-in", "list", "case", k))
    return L


def model_d(c):
    return model_cache(c)[0]


_mc = {}


def model_cache(c):
    key = c["case"]
    if key not in _mc:
        _mc[key] = T.model(c)
    return _mc[key]


def run_group(n, cases, tmp):
    d = os.path.join(tmp, f"n{n}")
    os.makedirs(d)
    lines = [";"]                     # qlist: the first atom after a semicolon is a receiver
    for k, c in cases:
        lines += case_lines(c, k, d)
    lines.append("pd quit;")
    cf, rf, pf = (os.path.join(d, x) for x in ("cases.txt", "res.txt", "t.pd"))
    open(cf, "w").write("\n".join(lines) + "\n")
    open(pf, "w").write(make_patch(n).replace("RESFILE", rf).replace("CASEFILE", cf))
    # 'res-write' before quit: the write is the last line before the quit
    lines.insert(len(lines) - 1, "res-write bang;")
    open(cf, "w").write("\n".join(lines) + "\n")
    r = subprocess.run([PD, "-nogui", "-noaudio", "-stderr", "-path", tmp, "-path", LIB, pf], capture_output=True, text=True, timeout=300)
    if not os.path.exists(rf):
        sys.exit("Pd wrote no result for n = %d\n%s" % (n, "\n".join(l for l in (r.stdout + r.stderr).splitlines() if "realloc" not in l)[-3000:]))
    errs = [x for x in (r.stdout + r.stderr).splitlines() if "error" in x.lower() or "couldn't create" in x.lower()]
    if errs:
        sys.exit("Pd errors for n = %d:\n%s" % (n, "\n".join(errs[:10])))
    return [ln.split() for ln in open(rf).read().splitlines() if ln.split()]


def main():
    ncase = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    tmp = tempfile.mkdtemp()
    build(tmp)
    groups = {}
    for c in T.gen(ncase, seed):
        groups.setdefault(len(c["spks"]), []).append((c["case"], c))
    bad = 0
    worst = {"abs": 0.0}
    for n, cases in sorted(groups.items()):
        rows = run_group(n, cases, tmp)
        # rows per case, in order: x-dT x-gT x-gS x-gH a-dT .. a-gH (the dump), then mx/ma lines (3 each, interleaved in
        # their order of arrival), and the case marker is not stored as a row (it is consumed above) - so regroup by name
        per = {}
        for a in rows:
            per.setdefault(a[0], []).append([float(v) for v in a[1:]])
        for i, (k, c) in enumerate(cases):
            got = {}
            for tag in "a":
                got[tag] = tuple(per[f"{tag}-{t}"][i][:n] for t in ("dT", "gT", "gS", "gH"))
            modes = {tag: [int(m[0]) for m in per[tag][3 * i:3 * i + 3]] for tag in ("ma",)}
            if modes["ma"] != [1, 2, 1]:
                bad += 1
                print(f"case {k} n {n}: modes abstraction {modes['ma']} (expected 1 2 1)")
            for tag, nm in (("a", "abs"),):
                errs, deg = T.rel_errors(c, got[tag])
                for k_, es in enumerate(errs):
                    for key, e in es:
                        worst[nm] = max(worst[nm], e)
                        if e > TOL:
                            bad += 1
                            if bad < 15:
                                print(f"case {k} n {n} speaker {k_} {key}: {nm} err {e:.2e} model-ish got {got[tag][('d','g','gs','gh').index(key)][k_]:.6g}")
    print("worst relative errors:", {k: f"{v:.2e}" for k, v in worst.items()}, "bad:", bad)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
