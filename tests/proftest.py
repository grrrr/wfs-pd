#!/usr/bin/env python3
"""Stage profile of the stagger scheduler in Pd (Docker): where does the time go, per tick and per block.

    tests/docker/run.sh python3 tests/proftest.py [secs] [K ...]     (default: 10 s, K = 0 1 2)

Works on a COPY of lib (build/prof/lib) in which [realtime] brackets are added:
  srctap   wfs.srctap alone (the tap values of one source)
  chain    from srctap's outlet to its return = wfs.calc + wfs.hold in every voice
  sch      one source slot of the scheduler (hull loop + srctap + chain, one call stack; K > 0 only)
  tick     one scheduler tick (wfs.sched: metro 2 -> loop -> apply; K > 0 only)
  apply    the synchronous apply at the end of a tick (the held rows go out)
  null     an empty bracket = the overhead of one measurement
Events go into a table (nothing is printed inside the brackets) and are written at the end.
Absolute times are x86 in Docker; the distribution (clumps, shares) is what counts.
Also a regression test: exit 1 if the scheduler does not serve all sources equally (an untilloop index once
made it serve only sources 0..K-1).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import wfsgen  # noqa: E402
from pdedit import PdFile  # noqa: E402
from pdpatch import Patch  # noqa: E402

PD = os.environ.get("PD", "pd")
OUT = os.path.join(ROOT, "build", "prof")
N, M, MAXDEL = 8, 16, 50
CAP = 100000  # events
FAIL = []
KIND = {"srctap": 1, "chain": 2, "sch": 3, "tick": 4, "apply": 5, "null": 6, "hull": 9}


# EXTPATH (environment): folders with built externals ([wfs.vbap], [wfs.spkcalc] ...), copied next to the abstractions they shadow
# VARIANT (environment): the operating mode of the calc chain - base (plain WFS), sweet (sweet-spot selection),
# hyb_win / hyb_vbap (hybrid, window or VBAP pair), subs / subs_pan (2 subwoofers, without / with direction-dependent
# weighting), all (sweet + hybrid vbap + subs).  The speaker count M includes the subs.
VARIANT = os.environ.get("VARIANT", "base")
EXTRA = {"base": [], "sweet": ["sweet 0 0 1 0.3", "sweet on 1"], "hyb_win": ["hybrid on 1"], "hyb_vbap": ["hybrid on 1"],
         "subs": [], "subs_pan": [], "all": ["sweet 0 0 1 0.3", "sweet on 1", "hybrid on 1"]}


def setup(M):
    subs = VARIANT in ("subs", "subs_pan", "all")
    spec = {"name": f"pf{M}", "c": 343, "dim": "2.5D",
            "arrays": [{"type": "circle", "n": M - (2 if subs else 0), "radius": 2.0}]}
    if subs:
        spec["arrays"].append({"type": "points", "role": "sub", "positions": [[2.5, 0, 0], [-2.5, 0, 0]]})
        spec["crossover"] = {"freq": 90, "pan": 0.5 if VARIANT in ("subs_pan", "all") else 0.0}
    if VARIANT in ("hyb_win", "hyb_vbap", "all"):
        spec["hybrid"] = {"freq": 1800, "radius": 0.5, "mode": "window" if VARIANT == "hyb_win" else "vbap"}
    S = wfsgen.build_setup(spec)
    S["maxdelay"] = MAXDEL
    return S


def bracket_log(p, rt, kind, idx):
    """realtime elapsed -> [list prepend kind idx] -> [s wfs_prof]; returns nothing, wires rt outlet 0"""
    lp = p.obj(0, 0, f"list prepend {KIND[kind]} {idx}")
    s = p.obj(0, 0, "s wfs_prof")
    p.connect(rt, 0, lp, 0)
    p.connect(lp, 0, s, 0)


def make_lib():
    shutil.rmtree(OUT, ignore_errors=True)
    lib = os.path.join(OUT, "lib")
    shutil.copytree(os.path.join(ROOT, "lib"), lib)
    for d in os.environ.get("EXTPATH", "").split(":"):   # binaries next to the abstractions they shadow (the patch's declare -path comes first)
        for f in (os.listdir(d) if d and os.path.isdir(d) else []):
            if f.endswith((".pd_linux", ".pd_darwin", ".l_arm64", ".d_arm64")):
                shutil.copy(os.path.join(d, f), lib)
    # ---- srctap wrapper [wfs.srctapprof] (used by wfs.src~ instead of [wfs.srctap]; the external or the abstraction inside): srctap and chain
    # ---- hull wrapper [wfs.hullprof]: the hull distance of one source
    sp = os.path.join(lib, "wfs.src~.pd")
    src = open(sp).read()
    assert src.count("wfs.srctap \\$1 \\$2;") == 1 and src.count("wfs.hull \\$1 \\$2;") == 1
    open(sp, "w").write(src.replace("wfs.srctap \\$1 \\$2;", "wfs.srctapprof \\$1 \\$2;").replace("wfs.hull \\$1 \\$2;", "wfs.hullprof \\$1 \\$2;"))
    h = Patch()
    hb = h.obj(0, 0, "inlet")
    hn = h.obj(0, 0, "inlet")
    ht = h.obj(0, 0, "t b b b")               # right to left: start, the hull, elapsed
    hh = h.obj(0, 0, "wfs.hull $1 $2")
    hr = h.obj(0, 0, "realtime")
    h.connect(hb, 0, ht, 0)
    h.connect(hn, 0, hh, 1)
    h.connect(ht, 2, hr, 0)
    h.connect(ht, 1, hh, 0)
    h.connect(ht, 0, hr, 1)
    bracket_log(h, hr, "hull", "$2")
    h.save(os.path.join(lib, "wfs.hullprof.pd"))
    w = Patch()
    i0 = w.obj(0, 0, "inlet")
    o0 = w.obj(0, 0, "outlet")
    tp = w.obj(0, 0, "wfs.srctap $1 $2")
    ra, rb = w.obj(0, 0, "realtime"), w.obj(0, 0, "realtime")
    tb = w.obj(0, 0, "t b b")                 # right: start A, left: the tap bang
    w.connect(i0, 0, tb, 0)
    w.connect(tb, 1, ra, 0)
    w.connect(tb, 0, tp, 0)
    t2 = w.obj(0, 0, "t b b b b")             # right to left: elapsed A, start B, the outlet (chain), elapsed B
    w.connect(tp, 0, t2, 0)
    w.connect(t2, 3, ra, 1)
    w.connect(t2, 2, rb, 0)
    w.connect(t2, 1, o0, 0)
    w.connect(t2, 0, rb, 1)
    la = w.obj(0, 0, "list prepend 1 $2")
    lb = w.obj(0, 0, "list prepend 2 $2")
    s = w.obj(0, 0, "s wfs_prof")
    w.connect(ra, 0, la, 0)
    w.connect(rb, 0, lb, 0)
    w.connect(la, 0, s, 0)
    w.connect(lb, 0, s, 0)
    w.save(os.path.join(lib, "wfs.srctapprof.pd"))
    # ---- apply wrapper
    a = Patch()
    ai = a.obj(0, 0, "inlet")
    at = a.obj(0, 0, "t b b b")
    ra = a.obj(0, 0, "realtime")
    sa = a.obj(0, 0, "s $1_apply")
    a.connect(ai, 0, at, 0)
    a.connect(at, 2, ra, 0)
    a.connect(at, 1, sa, 0)
    a.connect(at, 0, ra, 1)
    bracket_log(a, ra, "apply", 0)
    a.save(os.path.join(lib, "wfs.profapply.pd"))
    # ---- scheduler: tick and slot brackets
    f = PdFile(os.path.join(lib, "wfs.sched.pd"))
    c = f.top
    assert c.text(5).endswith("s \\$1_apply") and c.text(3).endswith("metro 2") and c.text(13).endswith("s, f 4")
    c.set(5, "obj 10 329 wfs.profapply \\$1")
    # tick: metro -> t b b b -> (start | box 4 | elapsed)
    c.disconnect(3, 0, 4, 0)
    tt = c.add("obj 300 239 t b b b")
    rt = c.add("obj 400 239 realtime")
    lg = c.add("obj 300 280 list prepend 4 0")
    sg = c.add("obj 300 300 s wfs_prof")
    c.connect(3, 0, tt, 0)
    c.connect(tt, 2, rt, 0)
    c.connect(tt, 1, 4, 0)
    c.connect(tt, 0, rt, 1)
    c.connect(rt, 0, lg, 0)
    c.connect(lg, 0, sg, 0)
    # slot: box 11 left outlet -> box 13 (s): bracket the bang
    c.disconnect(11, 0, 13, 0)
    ts = c.add("obj 300 450 t b b b")
    rs = c.add("obj 400 450 realtime")
    ls = c.add("obj 300 490 list prepend 3 0")
    ss = c.add("obj 300 510 s wfs_prof")
    c.connect(11, 0, ts, 0)
    c.connect(ts, 2, rs, 0)
    c.connect(ts, 1, 13, 0)
    c.connect(ts, 0, rs, 1)
    c.connect(rs, 0, ls, 0)
    c.connect(ls, 0, ss, 0)
    f.save()
    return lib


def make_main(K, secs):
    os.makedirs(OUT, exist_ok=True)
    wfsgen.write_txt(setup(M), os.path.join(OUT, "setup.wfs.txt"))
    out = os.path.join(OUT, f"events_k{K}.txt")
    if os.path.exists(out):
        os.remove(out)
    p = Patch()
    p.obj(0, 0, "declare -path lib")
    lb = p.obj(0, 0, "loadbang")
    d = p.obj(0, 0, "del 100")
    p.connect(lb, 0, d, 0)
    s = p.obj(0, 0, f"wfs.mcsystem~ wfs {N} {M} {MAXDEL}")
    ld = p.msg(0, 0, "load setup.wfs.txt")
    p.connect(d, 0, ld, 0)
    p.connect(ld, 0, s, 0)
    for k, m in enumerate(EXTRA[VARIANT]):   # the variant's mode messages, after the setup and before the sources move
        dm = p.obj(0, 0, "del 600")
        p.connect(d, 0, dm, 0)
        mm = p.msg(0, 0, m)
        p.connect(dm, 0, mm, 0)
        p.connect(mm, 0, s, 0)
    dc = p.obj(0, 0, "del 2500")            # report the mode values the variant should have set (checked in run())
    p.connect(d, 0, dc, 0)
    for nm in ("sweet_on", "hyb_act", "hyb_r", "xover", "subpan"):
        vv = p.obj(0, 0, f"v wfs_{nm}")
        pr = p.obj(0, 0, f"print MODE_{nm}")
        p.connect(dc, 0, vv, 0)
        p.connect(vv, 0, pr, 0)
    dsp = p.msg(0, 0, "; pd dsp 1")
    p.connect(d, 0, dsp, 0)
    d2 = p.obj(0, 0, "del 300")
    p.connect(d, 0, d2, 0)
    sg = p.msg(0, 0, f"stagger {K}")
    p.connect(d2, 0, sg, 0)
    p.connect(sg, 0, s, 0)
    nz = p.obj(0, 0, "noise~")
    for i in range(N):
        p.connect(nz, 0, p.obj(0, 0, f"wfs.in~ wfs {i}"), 0)
    d3 = p.obj(0, 0, "del 1000")           # moving sources start after the setup is loaded
    p.connect(d, 0, d3, 0)
    mt = p.obj(0, 0, "metro 50")
    p.connect(d3, 0, mt, 0)
    fo = p.obj(0, 0, "f")
    pl = p.obj(0, 0, "+ 1")
    p.connect(mt, 0, fo, 0)
    p.connect(fo, 0, pl, 0)
    p.connect(pl, 0, fo, 1)
    for i in range(N):
        e = p.obj(0, 0, f"expr 4*sin($f1*0.0314+{i}*6.2832/{N}) ; 4*cos($f1*0.0314+{i}*6.2832/{N})")
        pk = p.obj(0, 0, "pack f f 0")
        lp = p.obj(0, 0, f"list prepend src {i} pos")
        lt = p.obj(0, 0, "list trim")
        p.connect(fo, 0, e, 0)
        p.connect(e, 0, pk, 0)
        p.connect(e, 1, pk, 1)
        p.connect(pk, 0, lp, 0)
        p.connect(lp, 0, lt, 0)
        p.connect(lt, 0, s, 0)
    # collector: [t ms kind idx dur] in a table, 4 floats per event
    p.obj(0, 0, f"table prof {CAP * 4}")
    r = p.obj(0, 0, "r wfs_prof")
    tt = p.obj(0, 0, "t a b b")                # right to left: the time stamp, the onset, the list
    p.connect(r, 0, tt, 0)
    tm = p.obj(0, 0, "timer")
    lpp = p.obj(0, 0, "list prepend")
    ar = p.obj(0, 0, "array set prof")
    cnt = p.obj(0, 0, "f")
    inc = p.obj(0, 0, "+ 4")
    p.connect(tt, 2, tm, 1)                    # elapsed logical ms since the timer start
    p.connect(tm, 0, lpp, 1)
    p.connect(tt, 1, cnt, 0)
    p.connect(cnt, 0, ar, 1)
    p.connect(cnt, 0, inc, 0)
    p.connect(inc, 0, cnt, 1)
    p.connect(tt, 0, lpp, 0)
    p.connect(lpp, 0, ar, 0)
    p.connect(lb, 0, tm, 0)                    # timer start
    # null bracket (overhead of one measurement), every 20 ms
    dn = p.obj(0, 0, "del 1500")
    p.connect(d, 0, dn, 0)
    mn = p.obj(0, 0, "metro 20")
    p.connect(dn, 0, mn, 0)
    tn = p.obj(0, 0, "t b b")
    rn = p.obj(0, 0, "realtime")
    p.connect(mn, 0, tn, 0)
    p.connect(tn, 1, rn, 0)
    p.connect(tn, 0, rn, 1)
    bracket_log(p, rn, "null", 0)
    # end
    de = p.obj(0, 0, f"del {int(secs * 1000)}")
    p.connect(d, 0, de, 0)
    q = p.msg(0, 0, f"; prof write {out} ; pd quit")
    p.connect(de, 0, q, 0)
    path = os.path.join(OUT, f"main_k{K}.pd")
    p.save(path)
    return path, out


def run(K, secs):
    path, out = make_main(K, secs)
    r = subprocess.run([PD, "-nogui", "-noaudio", "-stderr", "-path", os.path.join(ROOT, "ext", "tapmatrix")]
                       + sum((["-path", d] for d in os.environ.get("EXTPATH", "").split(":") if d), []) + [path],
                       capture_output=True, text=True, timeout=secs * 3 + 60, cwd=OUT)
    errs = [ln for ln in (r.stdout + r.stderr).splitlines()
            if ln.strip() and not any(k in ln for k in ("MODE_", "declare", "realloc called", "biggest amplitude", "pd-watchdog", "pdlua", "lua version"))]
    for ln in (r.stdout + r.stderr).splitlines():
        if "MODE_" in ln:
            print(" ", ln.strip())
    for ln in errs[:10]:
        print("  pd:", ln)
    return out


def load(path):
    vals = [float(x) for x in open(path).read().split()]
    ev = [tuple(vals[i:i + 4]) for i in range(0, len(vals) - 3, 4)]
    return [e for e in ev if e[1] > 0]  # (t ms, kind, idx, dur ms)


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(int(q * len(xs)), len(xs) - 1)] if xs else 0.0


def report(K, ev):
    names = {v: k for k, v in KIND.items()}
    print(f"\n=== stagger {K}: {len(ev)} events ===")
    print(f"{'stage':8s} {'n':>7s} {'mean us':>9s} {'p50':>8s} {'p99':>8s} {'max':>8s} {'sum ms/s':>9s}")
    t_end = max(e[0] for e in ev) - min(e[0] for e in ev) or 1.0
    for k in sorted(names):
        d = [e[3] * 1000 for e in ev if e[1] == k]
        if d:
            print(f"{names[k]:8s} {len(d):7d} {sum(d) / len(d):9.1f} {pct(d, .5):8.1f} {pct(d, .99):8.1f} {max(d):8.1f} {sum(d) / 1000 / (t_end / 1000):9.2f}")
    per = {}
    for t, k, i, d in ev:
        if k == 1:
            per[int(i)] = per.get(int(i), 0) + 1
    ok = len(per) == N and max(per.values()) - min(per.values()) <= 2
    print(f"srctap updates per source: {sorted(per.items())}" + ("" if ok else "   <-- NOT ALL SOURCES SERVED EQUALLY"))
    FAIL.append(not ok)
    # per block (1.333 ms of logical time) and per scheduler tick: the work that falls into the same logical
    # instant = srctap + chain of all the sources handled there (the outermost stage counts once)
    blk = 64 / 48.0
    base = "sch" if K else "chain"
    top = {}
    for t, k, i, d in ev:
        if (K and k in (3, 5)) or (not K and k in (1, 2)):
            top.setdefault(int(t // blk), []).append(d * 1000)
    allb = [sum(v) for v in top.values()]
    tot_blocks = int(t_end // blk) or 1
    allb += [0.0] * (tot_blocks - len(allb))
    print(f"per block ({blk:.3f} ms, {tot_blocks} blocks, work of the control stages only): "
          f"mean {sum(allb) / len(allb):.1f} us, p50 {pct(allb, .5):.1f}, p99 {pct(allb, .99):.1f}, max {max(allb):.1f}; "
          f"blocks with work: {len(top)} ({100 * len(top) / tot_blocks:.0f} %)")
    hist = {}
    for v in allb:
        b = 0 if v == 0 else (1 if v < 50 else 2 if v < 100 else 3 if v < 200 else 4 if v < 400 else 5)
        hist[b] = hist.get(b, 0) + 1
    lab = ["0", "<50", "<100", "<200", "<400", ">=400"]
    print("  block histogram (us): " + "  ".join(f"{lab[b]}: {hist.get(b, 0)}" for b in range(6)))
    return allb


if __name__ == "__main__":
    secs = float(sys.argv[1]) if len(sys.argv) > 1 else 10
    Ks = [int(k) for k in sys.argv[2:]] or [0, 1, 2]
    make_lib()
    for K in Ks:
        out = run(K, secs)
        ev = load(out) if os.path.exists(out) else []
        if not ev:
            print(f"K={K}: no events")
            continue
        report(K, ev)
    sys.exit(1 if any(FAIL) else 0)
