#!/usr/bin/env python3
"""Generate the scalable layer (scalable/) and the demo patch (examples/).

lib/ is maintained by hand (its patches are structurally static); the build_* functions for lib/
below are no longer called and only document how the exprs relate to tools/wfsmodel.py.

The formulas are kept in sync with tools/wfsmodel.py (the reference model).
Only Pd vanilla objects that heavy (hvcc) supports are used:
no [list], [clone], [vline~], [value], [text], dynamic patching.

    python3 tools/build_lib.py            # writes lib/*.pd
"""

from __future__ import annotations

import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))
from pdpatch import Patch  # noqa: E402

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib")

SPK_TABLES = ["sx", "sy", "sz", "snx", "sny", "snz", "sw", "sr"]
HULL_TABLES = ["hnx", "hny", "hnz", "hd"]


def E(template: str, names: list[str]) -> str:
    """Replace {name} by $fN according to the position of name in names (1-based)."""
    idx = {n: i + 1 for i, n in enumerate(names) if n}

    def rep(m):
        return f"$f{idx[m.group(1)]}"
    return "expr " + re.sub(r"\{(\w+)\}", rep, template)


def fan(p: Patch, src: int, exprs: list[str], dest: int, x: int, y: int, dest_offset: int = 0):
    """src (a list) -> [t a a ...] -> expr_k -> dest inlet k+dest_offset.

    Trigger fires right to left, so the expr for inlet 0 (hot) fires last.
    """
    n = len(exprs)
    t = p.obj(x, y, "t " + " ".join(["a"] * n))
    p.connect(src, 0, t, 0)
    for k, ex in enumerate(exprs):
        e = p.obj(x + 10, y + 40 + 25 * k, ex)
        p.connect(t, k, e, 0)
        p.connect(e, 0, dest, k + dest_offset)
    return t


# --------------------------------------------------------------------------
# wfs.config  -- receives the configuration on [r wfs-cfg], fills the tables,
#                forwards globals to [s <ns>-g-*].
#   $1 = namespace, $2 = max. number of speakers, $3 = max. number of hull planes
# --------------------------------------------------------------------------

def build_config():
    p = Patch(1000, 700)
    p.comment(20, 10, "wfs.config <namespace> <max-speakers> <max-hull-planes> -- WFS configuration store (hvcc-safe)")
    p.comment(20, 30, "send configuration messages to [s <namespace>-cfg] -- see doc/protocol.md")
    for k, t in enumerate(SPK_TABLES):
        p.obj(20 + 110 * k, 60, f"table $1-{t} $2")
    for k, t in enumerate(HULL_TABLES):
        p.obj(20 + 110 * k, 85, f"table $1-{t} $3")

    r = p.obj(20, 130, "r $1-cfg")
    simple = ["ref", "c", "d0", "dim", "rmin", "pf", "hyst", "fsoft", "nhull", "nspk", "out", "in"]
    sel = simple + ["spk", "hull", "done"]
    O = {n: i for i, n in enumerate(sel)}
    rt = p.obj(20, 160, "route " + " ".join(sel))
    p.connect(r, 0, rt, 0)
    for k, name in enumerate(simple):
        s = p.obj(20 + 85 * k, 200, f"s $1-g-{name}")
        p.connect(rt, k, s, 0)

    # ref is also needed locally for the speaker -> ref distance
    refu = p.obj(20, 240, "unpack f f f")
    p.connect(rt, 0, refu, 0)

    # spk i x y z nx ny nz w
    names = ["i", "x", "y", "z", "nx", "ny", "nz", "w", "rx", "ry", "rz"]
    nl = "max(sqrt({nx}*{nx}+{ny}*{ny}+{nz}*{nz}), 1e-09)"
    vals = [E("{x}", names), E("{y}", names), E("{z}", names),
            E("{nx}/" + nl, names), E("{ny}/" + nl, names), E("{nz}/" + nl, names),
            E("{w}", names),
            E("sqrt(({x}-{rx})*({x}-{rx})+({y}-{ry})*({y}-{ry})+({z}-{rz})*({z}-{rz}))", names)]
    tspk = p.obj(20, 300, "t a a")
    p.connect(rt, O["spk"], tspk, 0)
    idx = p.obj(300, 330, "expr $f1")
    p.connect(tspk, 1, idx, 0)
    tidx = p.obj(300, 360, "t " + " ".join(["f"] * len(SPK_TABLES)))
    p.connect(idx, 0, tidx, 0)
    tv = p.obj(20, 330, "t " + " ".join(["a"] * len(vals)))
    p.connect(tspk, 0, tv, 0)
    for k, (ex, tb) in enumerate(zip(vals, SPK_TABLES)):
        e = p.obj(20, 400 + 25 * k, ex)
        p.connect(tv, k, e, 0)
        if "$f9" in ex:
            for j in range(3):
                p.connect(refu, j, e, 8 + j)
        w = p.obj(560, 400 + 25 * k, f"tabwrite $1-{tb}")
        p.connect(e, 0, w, 0)
        p.connect(tidx, k, w, 1)

    # hull k nx ny nz d
    th = p.obj(700, 300, "t a a")
    p.connect(rt, O["hull"], th, 0)
    hidx = p.obj(850, 330, "expr $f1")
    p.connect(th, 1, hidx, 0)
    thidx = p.obj(850, 360, "t f f f f")
    p.connect(hidx, 0, thidx, 0)
    hn = ["k", "nx", "ny", "nz", "d"]
    hl = "max(sqrt({nx}*{nx}+{ny}*{ny}+{nz}*{nz}), 1e-09)"
    hvals = [E("{nx}/" + hl, hn), E("{ny}/" + hl, hn), E("{nz}/" + hl, hn), E("{d}/" + hl, hn)]
    thv = p.obj(700, 330, "t a a a a")
    p.connect(th, 0, thv, 0)
    for k, (ex, tb) in enumerate(zip(hvals, HULL_TABLES)):
        e = p.obj(700, 620 + 25 * k, ex)
        p.connect(thv, k, e, 0)
        w = p.obj(900, 620 + 25 * k, f"tabwrite $1-{tb}")
        p.connect(e, 0, w, 0)
        p.connect(thidx, k, w, 1)

    # done: load speaker data into taps, then recompute all sources
    td = p.obj(700, 240, "t b b")
    p.connect(rt, O["done"], td, 0)
    sl = p.obj(760, 270, "s $1-spk-load")
    p.connect(td, 1, sl, 0)
    su = p.obj(700, 270, "s $1-update")
    p.connect(td, 0, su, 0)
    p.save(os.path.join(LIB, "wfs.config.pd"))


# --------------------------------------------------------------------------
# wfs.prefilter~ -- WFS pre-equalisation, 4 biquads.
#   [r <ns>-g-pf] "type flo fhi": 0 off, 1 = 2.5D (+3 dB/oct), 2 = 3D (+6 dB/oct)
#   normalised to 0 dB below flo.
# --------------------------------------------------------------------------

def build_prefilter():
    from wfsmodel import PF_PAIRS
    p = Patch(1100, 700)
    p.comment(20, 10, "wfs.prefilter~ -- WFS pre-equalisation (sqrt(jk) for 2.5D, jk for 3D), 0 dB below flo")
    inl = p.obj(20, 40, "inlet~")
    prev = inl
    bqs = []
    for b in range(PF_PAIRS // 2):
        bq = p.obj(20, 400 + 30 * b, "biquad~ 0 0 1 0 0")
        p.connect(prev, 0, bq, 0)
        prev = bq
        bqs.append(bq)
    out = p.obj(20, 400 + 30 * len(bqs), "outlet~")
    p.connect(prev, 0, out, 0)

    # parameter store: [pack f f f f f] = sel type flo fhi sr
    pk = p.obj(150, 200, "pack 0 0 100 1000 0")
    r = p.obj(150, 60, "r $1-g-pf")
    tr = p.obj(150, 90, "t b a")
    p.connect(r, 0, tr, 0)
    up = p.obj(200, 120, "unpack f f f")
    p.connect(tr, 1, up, 0)
    for j in range(3):
        p.connect(up, j, pk, 1 + j)
    lb = p.obj(400, 60, "loadbang")
    sr = p.obj(400, 90, "samplerate~")
    tsr = p.obj(400, 120, "t b f")
    p.connect(lb, 0, sr, 0)
    p.connect(tr, 0, sr, 0)  # also query the sample rate whenever parameters arrive
    p.connect(sr, 0, tsr, 0)
    p.connect(tsr, 1, pk, 4)
    go = p.msg(150, 160, "0")
    p.connect(tsr, 0, go, 0)
    p.connect(go, 0, pk, 0)
    sel = p.obj(150, 230, "route 0")
    p.connect(pk, 0, sel, 0)
    names = ["type", "flo", "fhi", "sr"]
    TP = 6.283185307179586

    def e(f):
        return f"exp(-{TP}*({f})/max({{sr}}, 1))"
    rho = f"pow(max({{fhi}}, 1)/max({{flo}}, 1), 1/{2 * PF_PAIRS})"
    for b, bq in enumerate(bqs):
        # z1 p1 z2 p2 for the three filter types
        f25 = [f"max({{flo}}, 1)*pow({rho}, {4 * b + k})" for k in range(4)]
        if b == 0:
            f3 = ["max({flo}, 1)", "max({fhi}, 1)"]
            z1 = f"if({{type}}==1, {e(f25[0])}, if({{type}}==2, {e(f3[0])}, 0))"
            p1 = f"if({{type}}==1, {e(f25[1])}, if({{type}}==2, {e(f3[1])}, 0))"
        else:
            z1 = f"if({{type}}==1, {e(f25[0])}, 0)"
            p1 = f"if({{type}}==1, {e(f25[1])}, 0)"
        z2 = f"if({{type}}==1, {e(f25[2])}, 0)"
        p2 = f"if({{type}}==1, {e(f25[3])}, 0)"
        g = f"(1-({p1}))*(1-({p2}))/((1-({z1}))*(1-({z2})))"
        coefs = [f"({p1})+({p2})", f"-({p1})*({p2})", g,
                 f"-({g})*(({z1})+({z2}))", f"({g})*({z1})*({z2})"]
        pk5 = p.obj(150 + 190 * b, 560, "pack f f f f f")
        p.connect(pk5, 0, bq, 0)
        fan(p, sel, [E(c, names) for c in coefs], pk5, 150 + 190 * b, 280)
    p.save(os.path.join(LIB, "wfs.prefilter~.pd"))


# --------------------------------------------------------------------------
# wfs.src~ <index> <maxdelay-ms> -- one virtual source
# --------------------------------------------------------------------------

# source state, = inlet index of the state [pack] (inlet 0 = selector)
SRC_STATE = [
    ("x", 0), ("y", 2), ("z", 0), ("type", 0), ("gain", 0), ("rolloff", -6.0206),
    ("maxamp", 1), ("damp", 0), ("ramp", 20), ("doppler", 1), ("maxdop", 0.5),
    ("xfade", 10), ("fdirmode", 0), ("fx", 0), ("fy", 1), ("fz", 0), ("fwidth", 180),
    ("on", 1), ("refx", 0), ("refy", 0), ("refz", 0), ("c", 343), ("d0", 30),
    ("dim", 0), ("rmin", 0.1), ("flo", 100), ("hyst", 0.2), ("fsoft", 0.1),
    ("sigma", 1), ("hd", -1e9),
]
SN = [n for n, _ in SRC_STATE]
SI = {n: i + 1 for i, n in enumerate(SN)}  # pack inlet


def build_src():
    p = Patch(1500, 1000)
    p.comment(20, 10, "wfs.src~ <namespace> <index> <maxdelay-ms> -- WFS virtual source: prefilter, air damping, delay line, tap parameters")
    p.comment(20, 30, "control: inlet or [s <namespace>-<index>-ctl] -- see doc/protocol.md")

    # ---- DSP
    ain = p.obj(20, 60, "inlet~")
    pf = p.obj(20, 90, "wfs.prefilter~ $1")
    lop = p.obj(20, 120, "lop~ 1e+06")
    dw = p.obj(20, 150, "delwrite~ $1-$2-d $3")
    p.chain(ain, pf, lop, dw)

    # ---- state pack
    pk = p.obj(20, 520, "pack 0 " + " ".join(f"{v:g}" for _, v in SRC_STATE))

    def setter(src, name, outlet=0):
        p.connect(src, outlet, pk, SI[name])

    # ---- control input
    cin = p.obj(200, 60, "inlet")
    crcv = p.obj(260, 60, "r $1-$2-ctl")
    cmds = ["pos", "xy", "aed", "x", "y", "z", "type", "gain", "rolloff", "maxamp", "damp",
            "ramp", "doppler", "maxdoppler", "xfade", "focusdir", "focuswidth", "on", "update",
            "focusauto"]
    rt = p.obj(200, 100, "route " + " ".join(cmds))
    p.connect(cin, 0, rt, 0)
    p.connect(crcv, 0, rt, 0)
    compute = p.obj(200, 460, "t b b b")  # right: hull, middle: sigma, left: output

    # hull loop needs the position too; keep it in the hull expr's cold inlets
    hexpr = p.obj(1100, 360, "expr $f1*$f5+$f2*$f6+$f3*$f7-$f4")

    def pos_setter(src, outlet, axis):
        setter(src, axis, outlet)
        p.connect(src, outlet, hexpr, 4 + "xyz".index(axis))

    def then_compute(src, x, y):
        t = p.obj(x, y, "t b a")
        p.connect(src, 0, t, 0)
        p.connect(t, 0, compute, 0)
        return t

    # pos x y z
    t = then_compute(rt, 200, 140)
    u = p.obj(200, 170, "unpack f f f")
    p.connect(t, 1, u, 0)
    for j, a in enumerate("xyz"):
        pos_setter(u, j, a)
    # xy x y
    t = p.obj(290, 140, "t b a")
    p.connect(rt, 1, t, 0)
    p.connect(t, 0, compute, 0)
    u = p.obj(290, 170, "unpack f f")
    p.connect(t, 1, u, 0)
    pos_setter(u, 0, "x")
    pos_setter(u, 1, "y")
    # aed az el dist  (relative to the origin)
    t = p.obj(370, 140, "t b a")
    p.connect(rt, 2, t, 0)
    p.connect(t, 0, compute, 0)
    an = ["az", "el", "d"]
    ta = p.obj(370, 170, "t a a a")
    p.connect(t, 1, ta, 0)
    D = 0.017453292519943295
    for j, (ex, ax) in enumerate([(f"-sin({{az}}*{D})*cos({{el}}*{D})*{{d}}", "x"),
                                  (f"cos({{az}}*{D})*cos({{el}}*{D})*{{d}}", "y"),
                                  (f"sin({{el}}*{D})*{{d}}", "z")]):
        e = p.obj(370 + 10 * j, 200 + 25 * j, E(ex, an))
        p.connect(ta, 2 - j, e, 0)
        pos_setter(e, 0, ax)
    # x / y / z single coordinates
    for j, ax in enumerate("xyz"):
        t = p.obj(560 + 50 * j, 140, "t b f")
        p.connect(rt, 3 + j, t, 0)
        p.connect(t, 0, compute, 0)
        pos_setter(t, 1, ax)
    # scalar parameters
    scal = [("type", 6), ("gain", 7), ("rolloff", 8), ("maxamp", 9), ("damp", 10),
            ("ramp", 11), ("doppler", 12), ("maxdop", 13), ("xfade", 14),
            ("fwidth", 16), ("on", 17)]
    for j, (name, outlet) in enumerate(scal):
        t = p.obj(720 + 60 * (j % 6), 140 + 30 * (j // 6), "t b f")
        p.connect(rt, outlet, t, 0)
        p.connect(t, 0, compute, 0)
        setter(t, name, 1)
    # focusdir az [el]: fixed radiation direction / focusauto: towards the reference point
    tf = p.obj(720, 220, "t b b a")
    p.connect(rt, 15, tf, 0)
    p.connect(tf, 0, compute, 0)
    m1 = p.msg(780, 250, "1")
    p.connect(tf, 1, m1, 0)
    setter(m1, "fdirmode")
    fa = p.obj(720, 280, "t b b")
    p.connect(rt, 19, fa, 0)
    p.connect(fa, 0, compute, 0)
    m0 = p.msg(720, 310, "0")
    p.connect(fa, 1, m0, 0)
    setter(m0, "fdirmode")
    fn = ["az", "el"]
    tfv = p.obj(900, 310, "t a a a")
    p.connect(tf, 2, tfv, 0)
    for j, (ex, ax) in enumerate([(f"-sin({{az}}*{D})*cos({{el}}*{D})", "fx"),
                                  (f"cos({{az}}*{D})*cos({{el}}*{D})", "fy"),
                                  (f"sin({{el}}*{D})", "fz")]):
        e = p.obj(900, 340 + 25 * j, E(ex, fn))
        p.connect(tfv, 2 - j, e, 0)
        setter(e, ax)
    # update
    p.connect(rt, 18, compute, 0)

    # ---- globals
    gy = 420
    gref = p.obj(560, gy, "r $1-g-ref")
    gu = p.obj(560, gy + 25, "unpack f f f")
    p.connect(gref, 0, gu, 0)
    for j, a in enumerate(["refx", "refy", "refz"]):
        setter(gu, a, j)
    for j, name in enumerate(["c", "d0", "dim", "rmin", "hyst", "fsoft"]):
        g = p.obj(660 + 70 * j, gy, f"r $1-g-{name}")
        setter(g, name)
    gpf = p.obj(1100, gy, "r $1-g-pf")
    gpu = p.obj(1100, gy + 25, "unpack f f f")
    p.connect(gpf, 0, gpu, 0)
    setter(gpu, "flo", 1)
    gup = p.obj(1200, gy, "r $1-update")
    p.connect(gup, 0, compute, 0)

    # ---- hull loop: signed distance to the convex listening region (min over planes)
    hx = 1100
    nh = p.obj(hx, 200, "f")
    rnh = p.obj(hx + 60, 170, "r $1-g-nhull")
    p.connect(rnh, 0, nh, 1)
    th = p.obj(hx, 140, "t b b b")
    p.connect(compute, 2, th, 0)
    ini_min = p.msg(hx + 120, 170, "1e+09")
    ini_acc = p.msg(hx + 190, 170, "-1e+09")
    ini_cnt = p.msg(hx + 260, 170, "0")
    p.connect(th, 2, ini_min, 0)
    p.connect(th, 2, ini_acc, 0)
    p.connect(th, 2, ini_cnt, 0)
    p.connect(th, 1, nh, 0)
    mo = p.obj(hx, 230, "moses 1")
    p.connect(nh, 0, mo, 0)
    un = p.obj(hx + 60, 260, "until")
    p.connect(mo, 1, un, 0)
    cnt = p.obj(hx + 60, 290, "f")
    inc = p.obj(hx + 100, 290, "+ 1")
    p.connect(un, 0, cnt, 0)
    p.connect(cnt, 0, inc, 0)
    p.connect(inc, 0, cnt, 1)
    p.connect(ini_cnt, 0, cnt, 1)
    tc = p.obj(hx + 60, 320, "t f f f f")
    p.connect(cnt, 0, tc, 0)
    for j, tb in enumerate(HULL_TABLES):
        tr = p.obj(hx + 60 + 85 * j, 340, f"tabread $1-{tb}")
        p.connect(tc, j, tr, 0)
        p.connect(tr, 0, hexpr, j)
    mn = p.obj(hx, 390, "min")
    p.connect(hexpr, 0, mn, 0)
    tmn = p.obj(hx, 410, "t f f")  # running minimum (no direct self-connection: hvcc)
    p.connect(mn, 0, tmn, 0)
    p.connect(tmn, 1, mn, 1)
    p.connect(ini_min, 0, mn, 1)
    acc = p.obj(hx, 440, "f")
    p.connect(tmn, 0, acc, 1)
    p.connect(ini_acc, 0, acc, 1)
    p.connect(th, 0, acc, 0)
    setter(acc, "hd")

    # ---- pass 1: sigma (normal +1 / focused -1 / plane 0) with hysteresis
    s1 = p.msg(260, 490, "1")
    s2 = p.msg(200, 490, "2")
    p.connect(compute, 1, s1, 0)
    p.connect(compute, 0, s2, 0)
    p.connect(s1, 0, pk, 0)
    p.connect(s2, 0, pk, 0)
    rsel = p.obj(20, 560, "route 1 2")
    p.connect(pk, 0, rsel, 0)
    sig = p.obj(20, 600, E("if({type}==3, 0, if({type}==1, 1, if({type}==2, -1, "
                            "if({hd}>{hyst}, -1, if({hd}<-{hyst}, 1, if({sigma}==0, if({hd}>0, -1, 1), {sigma}))))))", SN))
    p.connect(rsel, 0, sig, 0)
    setter(sig, "sigma")

    # ---- pass 2: outputs
    R = "sqrt(({x}-{refx})*({x}-{refx})+({y}-{refy})*({y}-{refy})+({z}-{refz})*({z}-{refz}))"
    TP = 6.283185307179586
    klo = f"({TP}*{{flo}}/{{c}})"
    C = f"if({{dim}}, 2*{klo}, 2*sqrt({TP}*{klo}))"
    level = "pow(10, {gain}/20)*{on}"
    Rm = "max({maxamp}, 0.01)"
    dist = f"max({R}, 0.1)*pow(max({R}, {Rm})/{Rm}, {{rolloff}}/6.0206)"
    G = f"{C}*{level}*if({{sigma}}==0, 1, {dist})"
    ux = f"({{refx}}-{{x}})/max({R}, 1e-06)"
    uy = f"({{refy}}-{{y}})/max({R}, 1e-06)"
    uz = f"({{refz}}-{{z}})/max({R}, 1e-06)"
    tap_exprs = [
        "{sigma}",
        f"if({{sigma}}==0, {ux}, {{x}})",
        f"if({{sigma}}==0, {uy}, {{y}})",
        f"if({{sigma}}==0, {uz}, {{z}})",
        G,
        f"if({{fdirmode}}, {{fx}}, if({R}>0.001, ({{refx}}-{{x}})/max({R}, 0.001), 0))",
        f"if({{fdirmode}}, {{fy}}, if({R}>0.001, ({{refy}}-{{y}})/max({R}, 0.001), 1))",
        f"if({{fdirmode}}, {{fz}}, if({R}>0.001, ({{refz}}-{{z}})/max({R}, 0.001), 0))",
        "cos(min(max({fwidth}, 0), 360)*0.008726646259971648)",
        "max({fsoft}, 0.001)",
        "1000/{c}",
        f"if({{sigma}}==0, {{d0}}-1000/{{c}}*(({ux})*{{refx}}+({uy})*{{refy}}+({uz})*{{refz}}), {{d0}})",
        "{dim}",
        "max({rmin}, 0.001)",
    ]
    tp = p.obj(20, 1000, "pack " + " ".join(["f"] * len(tap_exprs)))
    stap = p.obj(20, 1030, "s $1-$2-tap")
    p.connect(tp, 0, stap, 0)
    tout = p.obj(20, 640, "t a a a")  # right: damping, middle: tc, left: tap list
    p.connect(rsel, 1, tout, 0)
    fan(p, tout, [E(x, SN) for x in tap_exprs], tp, 20, 680)
    # tc: ramp, jump threshold, xfade
    tcp = p.obj(400, 760, "pack f f f")
    stc = p.obj(400, 790, "s $1-$2-tc")
    p.connect(tcp, 0, stc, 0)
    tcx = ["{ramp}", "if({doppler}, {ramp}*{maxdop}, 0)", "max({xfade}, 1)"]
    ttc = p.obj(400, 660, "t a")
    p.connect(tout, 1, ttc, 0)
    fan(p, ttc, [E(x, SN) for x in tcx], tcp, 400, 680)
    # air damping (furse distance filter, as WFSCollider)
    dmp = p.obj(700, 680, E(f"if({{sigma}}==0, 1e+06, if({{damp}}<=0, 1e+06, 100000/(max({R}, 0.001)*{{damp}}*{{damp}}*{{damp}})))", SN))
    p.connect(tout, 2, dmp, 0)
    p.connect(dmp, 0, lop, 1)
    p.save(os.path.join(LIB, "wfs.src~.pd"))


# --------------------------------------------------------------------------
# wfs.tap~ <speaker> <source> -- one secondary source driven by one source
# --------------------------------------------------------------------------

TAP_IN = ["sig", "X", "Y", "Z", "G", "FX", "FY", "FZ", "FC", "FS", "K", "D0", "dim", "rmin",
          "x0", "y0", "z0", "nx", "ny", "nz", "w", "r2", "r", "pr", "wf"]


def tap_exprs() -> dict:
    """The driving-function exprs of one tap (single source for wfs.tap~ and wfs.mcvoice~)."""
    T = TAP_IN
    rc = "max({r}, {rmin})"
    return {
        "R": E("sqrt(({x0}-{X})*({x0}-{X})+({y0}-{Y})*({y0}-{Y})+({z0}-{Z})*({z0}-{Z}))", T),
        "P": E("({x0}-{X})*{nx}+({y0}-{Y})*{ny}+({z0}-{Z})*{nz}", T),
        "W": E("if({sig}<0, min(max(((({X}-{x0})*{FX}+({Y}-{y0})*{FY}+({Z}-{z0})*{FZ})/max({r}, 1e-06)-{FC})/{FS}, 0), 1), 1)", T),
        "D": E("max(if({sig}==0, {D0}+{K}*({X}*{x0}+{Y}*{y0}+{Z}*{z0}), "
               "if({sig}*{pr}>=0, {D0}+{K}*{sig}*{r}, {D0}+{K}*{sig}*(2*sqrt(max({r}*{r}-{pr}*{pr}, 0))-{r}))), 0)", T),
        "G": E("{G}*{w}*if({sig}==0, max({X}*{nx}+{Y}*{ny}+{Z}*{nz}, 0)*if({dim}, 1, sqrt({r2})), "
               f"max({{sig}}*{{pr}}, {{rmin}}*max(1-{{r}}/(3*{{rmin}}), 0))/{rc}"
               f"*if({{dim}}, 1/{rc}, sqrt({{r2}}/({rc}*max(abs({{r2}}+{{sig}}*{rc}), {{rmin}}))))*{{wf}})", T),
    }


# which speaker table feeds which tap variable
SPK_TARGETS = {"sx": ["x0"], "sy": ["y0"], "sz": ["z0"], "snx": ["nx"], "sny": ["ny"], "snz": ["nz"],
               "sw": ["w"], "sr": ["r2"]}
EXPR_USES = {"R": ["x0", "y0", "z0"], "P": ["x0", "y0", "z0", "nx", "ny", "nz"], "W": ["x0", "y0", "z0"],
             "D": ["x0", "y0", "z0"], "G": ["nx", "ny", "nz", "w", "r2"]}


def build_tap():
    p = Patch(1300, 900)
    p.comment(20, 10, "wfs.tap~ <namespace> <speaker> <source> -- delay + gain of one source on one speaker (hvcc-safe)")
    T = TAP_IN
    X = tap_exprs()
    exR, exP, exW, exD, exG = X["R"], X["P"], X["W"], X["D"], X["G"]
    exS = "expr $f1"

    r = p.obj(20, 40, "r $1-$3-tap")
    t = p.obj(20, 70, "t a a a a a a")
    p.connect(r, 0, t, 0)
    eS = p.obj(20, 260, exS)       # sigma            (outlet 0 fires last)
    eG = p.obj(20, 300, exG)       # gain -> hot path
    eD = p.obj(20, 220, exD)
    eW = p.obj(20, 180, exW)
    eP = p.obj(20, 140, exP)
    eR = p.obj(20, 110, exR)
    # firing order (right to left): R, P, W, D, S, G
    for k, e in enumerate([eG, eS, eD, eW, eP, eR]):
        p.connect(t, k, e, 0)
    ix = {n: i for i, n in enumerate(T)}  # inlet index
    for dst in (eW, eD, eG):
        p.connect(eR, 0, dst, ix["r"])
    for dst in (eD, eG):
        p.connect(eP, 0, dst, ix["pr"])
    p.connect(eW, 0, eG, ix["wf"])

    # speaker data
    rl = p.obj(700, 40, "r $1-spk-load")
    fi = p.obj(700, 70, "f $2")
    p.connect(rl, 0, fi, 0)
    ts = p.obj(700, 100, "t f f f f f f f f")
    p.connect(fi, 0, ts, 0)
    targets = {
        "sx": [(eR, "x0"), (eP, "x0"), (eW, "x0"), (eD, "x0")],
        "sy": [(eR, "y0"), (eP, "y0"), (eW, "y0"), (eD, "y0")],
        "sz": [(eR, "z0"), (eP, "z0"), (eW, "z0"), (eD, "z0")],
        "snx": [(eP, "nx"), (eG, "nx")],
        "sny": [(eP, "ny"), (eG, "ny")],
        "snz": [(eP, "nz"), (eG, "nz")],
        "sw": [(eG, "w")],
        "sr": [(eG, "r2")],
    }
    for k, tb in enumerate(SPK_TABLES):
        tr = p.obj(700 + 70 * k, 130 + 25 * (k % 2), f"tabread $1-{tb}")
        p.connect(ts, k, tr, 0)
        for dst, name in targets[tb]:
            p.connect(tr, 0, dst, ix[name])

    # ---- update logic: ramp, or dip-and-jump for large/mode changes
    # cold stores
    # decision: $f1 trigger, $f2 sig, $f3 sigprev, $f4 d, $f5 dprev, $f6 jt, $f7 dipping
    ej = p.obj(20, 420, "expr if($f7, 0, if(abs($f2-$f3)>0.5, 1, if(abs($f4-$f5)>$f6, 1, 2)))")
    p.connect(eS, 0, ej, 1)
    p.connect(eD, 0, ej, 3)
    fsig = p.obj(200, 420, "f")
    p.connect(eS, 0, fsig, 1)
    tg = p.obj(20, 350, "t b b f")
    p.connect(eG, 0, tg, 0)
    p.connect(tg, 1, ej, 0)
    # after decision: sigprev <- sig, dprev <- d
    tpost = p.obj(200, 380, "t b b")
    p.connect(tg, 0, tpost, 0)
    p.connect(tpost, 0, fsig, 0)
    p.connect(fsig, 0, ej, 2)
    fdp = p.obj(260, 420, "f")
    p.connect(eD, 0, fdp, 1)
    p.connect(tpost, 1, fdp, 0)
    p.connect(fdp, 0, ej, 4)

    sel = p.obj(20, 460, "sel 1 2")
    p.connect(ej, 0, sel, 0)
    # tc: ramp jt xf
    rtc = p.obj(700, 300, "r $1-$3-tc")
    utc = p.obj(700, 330, "unpack f f f")
    p.connect(rtc, 0, utc, 0)
    p.connect(utc, 1, ej, 5)

    lineD = p.obj(20, 700, "line~")
    lineG = p.obj(200, 700, "line~")
    pRD = p.obj(20, 640, "pack f 20")     # delay ramp
    pRG = p.obj(200, 640, "pack f 20")    # gain ramp
    pXG = p.obj(330, 640, "pack f 10")    # gain dip
    p.connect(utc, 0, pRD, 1)
    p.connect(utc, 0, pRG, 1)
    p.connect(utc, 2, pXG, 1)
    p.connect(pRD, 0, lineD, 0)
    p.connect(pRG, 0, lineG, 0)
    p.connect(pXG, 0, lineG, 0)
    # 2 = ramp
    tr2 = p.obj(100, 500, "t b b")
    p.connect(sel, 1, tr2, 0)
    bD = p.obj(20, 600, "f")
    bG = p.obj(200, 600, "f")
    p.connect(eD, 0, bD, 1)
    p.connect(tg, 2, bG, 1)
    p.connect(tr2, 1, bD, 0)
    p.connect(tr2, 0, bG, 0)
    p.connect(bD, 0, pRD, 0)
    p.connect(bG, 0, pRG, 0)
    # 1 = start dip: dipping = 1, gain -> 0 in xf, then jump
    one = p.msg(20, 500, "1")
    zero = p.msg(60, 540, "0")
    tr1 = p.obj(20, 530, "t b b")
    p.connect(sel, 0, tr1, 0)
    p.connect(tr1, 1, one, 0)
    p.connect(one, 0, ej, 6)
    p.connect(tr1, 0, zero, 0)
    p.connect(zero, 0, pXG, 0)
    fx = p.obj(500, 500, "f 10")
    p.connect(utc, 2, fx, 1)
    p.connect(tr1, 0, fx, 0)
    dl = p.obj(500, 530, "del")
    p.connect(fx, 0, dl, 0)
    # end of dip: delay jumps, gain fades in, dipping = 0
    te = p.obj(500, 560, "t b b b")
    p.connect(dl, 0, te, 0)
    jD = p.obj(560, 600, "f")
    jG = p.obj(500, 600, "f")
    p.connect(eD, 0, jD, 1)
    p.connect(tg, 2, jG, 1)
    p.connect(te, 2, jD, 0)
    p.connect(jD, 0, lineD, 0)
    p.connect(te, 1, jG, 0)
    p.connect(jG, 0, pXG, 0)
    z2 = p.msg(620, 600, "0")
    p.connect(te, 0, z2, 0)
    p.connect(z2, 0, ej, 6)

    # ---- signal path
    rd = p.obj(20, 740, "wfs.dread~ $1 $3")
    p.connect(lineD, 0, rd, 0)
    mul = p.obj(20, 780, "*~")
    p.connect(rd, 0, mul, 0)
    p.connect(lineG, 0, mul, 1)
    out = p.obj(20, 820, "outlet~")
    p.connect(mul, 0, out, 0)
    # initial state of sigprev: impossible value -> first update jumps
    lb = p.obj(400, 300, "loadbang")
    rb = p.obj(480, 300, "r $1-built")  # loadbang does not reach dynamically created clones
    m99 = p.msg(400, 330, "99")
    p.connect(lb, 0, m99, 0)
    p.connect(rb, 0, m99, 0)
    p.connect(m99, 0, ej, 2)
    p.save(os.path.join(LIB, "wfs.tap~.pd"))


def build_dread():
    """The delay-line reader, isolated so the interpolation scheme can be swapped in one place."""
    p = Patch(500, 200)
    p.comment(20, 10, "wfs.dread~ <namespace> <source> -- read the source delay line (ms in, signal out)")
    p.comment(20, 30, "Pd: 4-point cubic, hvcc: linear interpolation")
    i = p.obj(20, 60, "inlet~")
    d = p.obj(20, 90, "delread4~ $1-$2-d")
    o = p.obj(20, 120, "outlet~")
    p.chain(i, d, o)
    p.save(os.path.join(LIB, "wfs.dread~.pd"))


def main():
    # lib/ is maintained by hand since 2026-11-21 (structurally static patches); the lib builders
    # above are kept only as documentation of how the exprs were derived from tools/wfsmodel.py.
    build_scalable()
    build_mc_shims()
    build_mc()
    _build_system(mc=True)
    build_examples()
    print("wrote scalable/ and examples/")



# ==========================================================================
# scalable layer (vanilla Pd >= 0.51; NOT hvcc): clone + dynamic patching
# ==========================================================================

SCALABLE = os.path.join(os.path.dirname(LIB), "scalable")


def build_scalable():
    os.makedirs(SCALABLE, exist_ok=True)

    # wfs.tapo~ <spk> <src>: one tap, summed into the speaker bus
    p = Patch(400, 150)
    p.comment(10, 10, "wfs.tapo~ <speaker> <namespace> <source> (clone instance) -- tap into speaker bus <namespace>-out-<speaker>")
    t = p.obj(10, 40, "wfs.tap~ $2 $1 $3")
    th = p.obj(10, 70, "throw~ $2-out-$1")
    p.connect(t, 0, th, 0)
    p.save(os.path.join(SCALABLE, "wfs.tapo~.pd"))

    # wfs.voice~ <src> <nspk> <maxdelay>: source + nspk taps; switched off with "on 0"
    p = Patch(700, 400)
    p.comment(10, 10, "wfs.voice~ <source> <namespace> <nspk> <maxdelay-ms> (clone instance) -- source with all its taps. audio from [throw~ <namespace>-in-<source>]")
    c = p.obj(10, 40, "catch~ $2-in-$1")
    src = p.obj(10, 150, "wfs.src~ $2 $1 $4")
    p.connect(c, 0, src, 0)
    p.obj(10, 200, "clone wfs.tapo~ $3 $2 $1")
    inl = p.obj(250, 40, "inlet")
    rc = p.obj(320, 40, "r $2-$1-ctl")
    ro = p.obj(250, 70, "route on")
    p.connect(inl, 0, ro, 0)
    p.connect(ro, 1, src, 1)
    # on/off: switch DSP on before fading in, off after fading out
    rr = p.obj(400, 70, "route on")
    p.connect(rc, 0, rr, 0)
    to = p.obj(250, 100, "t f f")
    p.connect(ro, 0, to, 0)
    p.connect(rr, 0, to, 0)
    sel = p.obj(250, 130, "sel 0")
    p.connect(to, 0, sel, 0)
    m1 = p.msg(330, 160, "1")
    p.connect(sel, 1, m1, 0)
    ms = p.obj(450, 130, "list prepend on")
    p.connect(to, 1, ms, 0)
    lt = p.obj(450, 160, "list trim")
    p.connect(ms, 0, lt, 0)
    p.connect(lt, 0, src, 1)
    dl = p.obj(250, 190, "del 100")
    p.connect(sel, 0, dl, 0)
    sw = p.obj(250, 260, "switch~")
    m0 = p.msg(250, 230, "0")
    p.connect(dl, 0, m0, 0)
    p.connect(m0, 0, sw, 0)
    p.connect(m1, 0, sw, 0)
    stop = p.msg(400, 190, "stop")
    p.connect(m1, 0, stop, 0)
    p.connect(stop, 0, dl, 0)
    lb = p.obj(400, 230, "loadbang")
    p.connect(lb, 0, m1, 0)
    rb = p.obj(480, 230, "r $2-built")
    p.connect(rb, 0, m1, 0)
    p.save(os.path.join(SCALABLE, "wfs.voice~.pd"))

    # wfs.out~ <spk>: speaker bus -> dac~ channel (config "out <spk> <channel>", default spk+1)
    p = Patch(500, 250)
    p.comment(10, 10, "wfs.out~ <speaker> <namespace> (clone instance) -- speaker bus to dac~ (channel from config 'out' \\, default speaker+1)")
    c = p.obj(10, 40, "catch~ $2-out-$1")
    d = p.obj(10, 160, "dac~")
    p.connect(c, 0, d, 0)
    mon = p.obj(10, 200, "s~ $2-spk-$1")  # monitor tap (meters, recording, tests)
    p.connect(c, 0, mon, 0)
    lb = p.obj(150, 40, "loadbang")
    f = p.obj(150, 70, "f $1")
    a1 = p.obj(150, 95, "+ 1")
    st = p.msg(150, 125, "set $1")
    p.chain(lb, f, a1, st)
    rb = p.obj(220, 40, "r $2-built")
    p.connect(rb, 0, f, 0)
    p.connect(st, 0, d, 0)
    ro = p.obj(260, 70, "r $2-g-out")
    rt = p.obj(260, 95, "route $1")
    p.connect(ro, 0, rt, 0)
    p.connect(rt, 0, st, 0)
    p.save(os.path.join(SCALABLE, "wfs.out~.pd"))

    # wfs.in~ <src>: audio into a source
    p = Patch(300, 120)
    p.comment(10, 10, "wfs.in~ <namespace> <source> -- audio input of a source")
    i = p.obj(10, 40, "inlet~")
    t = p.obj(10, 70, "throw~ $1-in-$2")
    p.connect(i, 0, t, 0)
    rb = p.obj(120, 40, "r $1-built")
    sy = p.obj(120, 55, "symbol $1-in-$2")
    st = p.msg(120, 70, "set $1")
    p.connect(rb, 0, sy, 0)
    p.connect(sy, 0, st, 0)
    p.connect(st, 0, t, 0)
    p.save(os.path.join(SCALABLE, "wfs.in~.pd"))

    # wfs.mon~ <spk>: monitor a speaker signal (re-binds after every rebuild)
    p = Patch(300, 120)
    p.comment(10, 10, "wfs.mon~ <namespace> <speaker> -- speaker signal (for meters / recording)")
    r = p.obj(10, 70, "r~ $1-spk-$2")
    o = p.obj(10, 100, "outlet~")
    p.connect(r, 0, o, 0)
    rb = p.obj(120, 10, "r $1-built")
    sy = p.obj(120, 25, "symbol $1-spk-$2")
    st = p.msg(120, 40, "set $1")
    p.connect(rb, 0, sy, 0)
    p.connect(sy, 0, st, 0)
    p.connect(st, 0, r, 0)
    p.save(os.path.join(SCALABLE, "wfs.mon~.pd"))

    _build_system(mc=False)



# ==========================================================================
# multichannel scalable layer (vanilla Pd >= 0.54; NOT hvcc)
#   one voice = fixed number of objects, all taps in multichannel signals;
#   delays/gains of all taps share one ramp:  v = A + D * r(t),  D = target - A
# ==========================================================================

def _voice_onoff(p, src):
    """inlet / [r <ns>-<i>-ctl] -> src; "on 0" fades out, then switches the voice's DSP off."""
    inl = p.obj(0, 0, "inlet")
    rc = p.obj(0, 0, "r $2-$1-ctl")
    ro = p.obj(0, 0, "route on")
    p.connect(inl, 0, ro, 0)
    p.connect(ro, 1, src, 1)
    rr = p.obj(0, 0, "route on")
    p.connect(rc, 0, rr, 0)
    to = p.obj(0, 0, "t f f")
    p.connect(ro, 0, to, 0)
    p.connect(rr, 0, to, 0)
    sel = p.obj(0, 0, "sel 0")
    p.connect(to, 0, sel, 0)
    m1 = p.msg(0, 0, "1")
    p.connect(sel, 1, m1, 0)
    ms = p.obj(0, 0, "list prepend on")
    p.connect(to, 1, ms, 0)
    lt = p.obj(0, 0, "list trim")
    p.connect(ms, 0, lt, 0)
    p.connect(lt, 0, src, 1)
    dl = p.obj(0, 0, "del 100")
    p.connect(sel, 0, dl, 0)
    m0 = p.msg(0, 0, "0")
    p.connect(dl, 0, m0, 0)
    sw = p.obj(0, 0, "switch~")
    p.connect(m0, 0, sw, 0)
    p.connect(m1, 0, sw, 0)
    stop = p.msg(0, 0, "stop")
    p.connect(m1, 0, stop, 0)
    p.connect(stop, 0, dl, 0)
    lb = p.obj(0, 0, "loadbang")
    p.connect(lb, 0, m1, 0)
    rb = p.obj(0, 0, "r $2-built")
    p.connect(rb, 0, m1, 0)
    return rb


def _loop(p, count: str = "$2"):
    """Returns (entry, counter): a bang on entry resets the counter, then outputs 0..count-1."""
    entry = p.obj(0, 0, "t b b")
    z = p.msg(0, 0, "0")
    n = p.obj(0, 0, f"f {count}")
    p.connect(entry, 1, z, 0)
    p.connect(entry, 0, n, 0)
    un = p.obj(0, 0, "until")
    p.connect(n, 0, un, 0)
    cnt = p.obj(0, 0, "f")
    inc = p.obj(0, 0, "+ 1")
    p.connect(un, 0, cnt, 0)
    p.connect(cnt, 0, inc, 0)
    p.connect(inc, 0, cnt, 1)
    p.connect(z, 0, cnt, 1)
    return entry, cnt


def build_mc(compat: bool = False, outdir: str = SCALABLE):
    os.makedirs(outdir, exist_ok=True)
    X = tap_exprs()
    ix = {n: i for i, n in enumerate(TAP_IN)}

    # ---------------------------------------------------------- wfs.mcvoice~
    p = Patch(1200, 900)
    p.comment(0, 0, "wfs.mcvoice~ <source> <namespace> <nspk> <maxdelay-ms> (clone instance) -- source with all taps as multichannel signals "
                    "(Pd >= 0.54). taps share one ramp: v = A + D * r. audio from [throw~ <namespace>-in-<source>]")
    for a in ("dA", "dD", "gA", "gD", "dT", "gT", "zero"):
        p.obj(0, 0, f"array define $0-{a} $3")
    # DSP: built at run time in [pd $0-dsp] (direct connections, no extra copies):
    #   delay = dA + dD * r,  gain = (gA + gD * r) * fade,  out = delread4~(delay) * gain -> throw~ <ns>-mcout
    c = p.obj(0, 0, "catch~ $2-in-$1")
    src = p.obj(0, 0, "wfs.src~ $2 $1 $4")
    p.connect(c, 0, src, 0)
    tr = {a: p.obj(0, 0, f"s $0-{a}l") for a in ("dA", "dD", "gA", "gD")}
    push = p.obj(0, 0, "t b b b b")  # array contents -> signals
    for k, a in enumerate(("dA", "dD", "gA", "gD")):
        ga = p.obj(0, 0, f"array get $0-{a}")
        p.connect(push, k, ga, 0)
        p.connect(ga, 0, tr[a], 0)
    ramp = p.obj(0, 0, "s $0-ramp")
    fade = p.obj(0, 0, "s $0-fade")
    blb = p.obj(0, 0, "loadbang")
    brb = p.obj(0, 0, "r $2-built")  # (dynamically created clones get no loadbang)
    bt = p.obj(0, 0, "t b b b b b b b b b b")  # right to left
    p.connect(blb, 0, bt, 0)
    p.connect(brb, 0, bt, 0)
    dsnd = p.obj(0, 0, "s pd-$0-dsp")
    p.obj(0, 0, "pd $0-dsp")
    clr = p.msg(0, 0, "clear")
    p.connect(bt, 9, clr, 0)
    p.connect(clr, 0, dsnd, 0)
    NAMES = "list append $0-dAl $0-dDl $0-gAl $0-gDl $0-ramp $0-fade $0-snap $0-rnow $2-$1-d $3 $0 $2"

    def nmsg(outlet, text):  # names -> message ($1..$12) -> [pd $0-dsp]
        n_ = p.obj(0, 0, NAMES)
        m_ = p.msg(0, 0, text)
        p.connect(bt, outlet, n_, 0)
        p.connect(n_, 0, m_, 0)
        p.connect(m_, 0, dsnd, 0)
    # objects 0..7: [r name] -> [sig~ with M channels], for dA, dD, gA, gD
    for k in range(4):
        nmsg(8 - 2 * k, f"obj 10 {10 + 60 * k} r ${k + 1}")
        if compat:
            nmsg(7 - 2 * k, f"obj 10 {40 + 60 * k} wfs.mcsig~ $12 $10 $11")
        else:
            gz = p.obj(0, 0, "array get $0-zero")  # M zeros as creation arguments
            p.connect(bt, 7 - 2 * k, gz, 0)
            lp = p.obj(0, 0, f"list prepend obj 10 {40 + 60 * k} sig~")
            p.connect(gz, 0, lp, 0)
            lt = p.obj(0, 0, "list trim")
            p.connect(lp, 0, lt, 0)
            p.connect(lt, 0, dsnd, 0)
    # objects 8..22 and the connections
    rest = p.msg(0, 0,
        "obj 200 10 r $5, obj 200 40 line~, obj 300 10 r $6, obj 300 40 line~, "            # 8 9 10 11
        "obj 10 260 *~, obj 10 290 +~, "                                                      # 12 13
        + ("obj 10 320 wfs.mcdelread4~ $12 $9 $10 $11, " if compat else "obj 10 320 delread4~ $9, ")  # 14
        + "obj 150 260 *~, obj 150 290 +~, obj 150 320 *~, obj 10 350 *~, "                   # 15 16 17 18
        "obj 10 380 throw~ $12-mcout, obj 400 10 r $7, obj 400 40 snapshot~, obj 400 70 s $8, "  # 19 20 21 22
        "connect 0 0 1 0, connect 2 0 3 0, connect 4 0 5 0, connect 6 0 7 0, connect 8 0 9 0, connect 10 0 11 0, "
        "connect 3 0 12 0, connect 9 0 12 1, connect 1 0 13 0, connect 12 0 13 1, connect 13 0 14 0, "
        "connect 7 0 15 0, connect 9 0 15 1, connect 5 0 16 0, connect 15 0 16 1, connect 16 0 17 0, "
        "connect 11 0 17 1, connect 14 0 18 0, connect 17 0 18 1, connect 18 0 19 0, "
        "connect 20 0 21 0, connect 9 0 21 0, connect 21 0 22 0"
        + ("; $11-init bang" if compat else ""))  # (compat helpers get no loadbang: init them)
    nr = p.obj(0, 0, NAMES)
    p.connect(bt, 0, nr, 0)
    p.connect(nr, 0, rest, 0)
    p.connect(rest, 0, dsnd, 0)
    rb = _voice_onoff(p, src)

    # ---- control: per source update, loop over all speakers
    snap = p.obj(0, 0, "r $0-rnow")  # current ramp position r (snapshot~ in [pd $0-dsp])
    ssnap = p.obj(0, 0, "s $0-snap")
    rtc = p.obj(0, 0, "r $2-$1-tc")
    utc = p.obj(0, 0, "unpack f f f")  # ramp, jump threshold, xfade
    p.connect(rtc, 0, utc, 0)
    rtap = p.obj(0, 0, "r $2-$1-tap")
    tmain = p.obj(0, 0, "t b b b a b")  # right to left: pre, params, open, loop, decide
    p.connect(rtap, 0, tmain, 0)
    e = {k: p.obj(0, 0, X[k]) for k in ("R", "P", "W", "D", "G")}
    for k in e:  # parameter list -> $f1..$f14 of all exprs
        p.connect(tmain, 3, e[k], 0)
    for dst in ("W", "D", "G"):
        p.connect(e["R"], 0, e[dst], ix["r"])
    for dst in ("D", "G"):
        p.connect(e["P"], 0, e[dst], ix["pr"])
    p.connect(e["W"], 0, e["G"], ix["wf"])
    gate = p.obj(0, 0, "spigot")
    p.connect(e["G"], 0, gate, 0)
    sig = p.obj(0, 0, "expr $f1")
    p.connect(tmain, 3, sig, 0)
    # pre: snapshot r, clear jump flag, close gate
    zero_f = p.msg(0, 0, "0")
    p.connect(tmain, 4, ssnap, 0)
    p.connect(tmain, 4, zero_f, 0)
    flag = p.obj(0, 0, "f")
    p.connect(zero_f, 0, flag, 1)
    p.connect(zero_f, 0, gate, 1)
    one_g = p.msg(0, 0, "1")
    p.connect(tmain, 2, one_g, 0)
    p.connect(one_g, 0, gate, 1)
    # pass 1: targets of all taps, jump detection
    l1, j1 = _loop(p, "$3")
    p.connect(tmain, 1, l1, 0)
    tj = p.obj(0, 0, "t b b b b b f f f f f f f f f")
    p.connect(j1, 0, tj, 0)
    for k, tb in enumerate(SPK_TABLES):
        rdt = p.obj(0, 0, f"tabread $2-{tb}")
        p.connect(tj, 13 - k, rdt, 0)
        for var in SPK_TARGETS[tb]:
            for ek, uses in EXPR_USES.items():
                if var in uses:
                    p.connect(rdt, 0, e[ek], ix[var])
    jcur = p.obj(0, 0, "f")
    p.connect(tj, 5, jcur, 1)
    for k, ek in enumerate(("R", "P", "W", "D", "G")):
        p.connect(tj, 4 - k, e[ek], 0)
    dnew = p.obj(0, 0, "f")
    p.connect(e["D"], 0, dnew, 1)
    # jump test: |dnew - (dA + dD r)| > jt
    ej = p.obj(0, 0, "expr abs($f3-($f1+$f2*$f4)) > $f5")
    p.connect(e["D"], 0, ej, 2)
    p.connect(snap, 0, ej, 3)
    p.connect(utc, 1, ej, 4)
    tg = p.obj(0, 0, "t b b b f")
    p.connect(gate, 0, tg, 0)
    gst = p.obj(0, 0, "f")
    p.connect(tg, 3, gst, 1)
    p.connect(tg, 2, jcur, 0)
    tji = p.obj(0, 0, "t f f f f")
    p.connect(jcur, 0, tji, 0)
    wdT = p.obj(0, 0, "tabwrite $0-dT")
    wgT = p.obj(0, 0, "tabwrite $0-gT")
    p.connect(tji, 3, wgT, 1)
    p.connect(tji, 2, wdT, 1)
    rdD = p.obj(0, 0, "tabread $0-dD")
    rdA = p.obj(0, 0, "tabread $0-dA")
    p.connect(tji, 1, rdD, 0)
    p.connect(tji, 0, rdA, 0)
    p.connect(rdD, 0, ej, 1)
    p.connect(rdA, 0, ej, 0)
    s1 = p.obj(0, 0, "sel 1")
    p.connect(ej, 0, s1, 0)
    m1f = p.msg(0, 0, "1")
    p.connect(s1, 0, m1f, 0)
    p.connect(m1f, 0, flag, 1)
    p.connect(tg, 1, dnew, 0)
    p.connect(dnew, 0, wdT, 0)
    p.connect(tg, 0, gst, 0)
    p.connect(gst, 0, wgT, 0)
    # decide: 0 = dipping (targets updated), 1 = start dip, 2 = ramp
    # $f1 trigger, $f2 flag, $f3 sigma, $f4 sigprev, $f5 dipping
    dec = p.obj(0, 0, "expr if($f5, 0, if($f2, 1, if(abs($f3-$f4)>0.5, 1, 2)))")
    tdec = p.obj(0, 0, "t b b b")
    p.connect(tmain, 0, tdec, 0)
    p.connect(tdec, 2, flag, 0)
    p.connect(flag, 0, dec, 1)
    p.connect(sig, 0, dec, 2)
    p.connect(tdec, 1, dec, 0)
    sigprev = p.obj(0, 0, "f")
    p.connect(sig, 0, sigprev, 1)
    p.connect(tdec, 0, sigprev, 0)
    p.connect(sigprev, 0, dec, 3)
    lb99 = p.obj(0, 0, "loadbang")
    m99 = p.msg(0, 0, "99")
    p.connect(lb99, 0, m99, 0)
    p.connect(rb, 0, m99, 0)
    p.connect(m99, 0, dec, 3)
    sel = p.obj(0, 0, "sel 1 2")
    p.connect(dec, 0, sel, 0)
    # 2: ramp -- pass 2: A <- A + D r, D <- target - A; then restart the shared ramp
    tr2 = p.obj(0, 0, "t b b b")  # right to left: update arrays, push to signals, restart ramp
    p.connect(sel, 1, tr2, 0)
    l2, j2 = _loop(p, "$3")
    p.connect(tr2, 2, l2, 0)
    p.connect(tr2, 1, push, 0)
    t2 = p.obj(0, 0, "t f f f f f f f f f f")
    p.connect(j2, 0, t2, 0)
    for base, (A, D, T) in enumerate((("dA", "dD", "dT"), ("gA", "gD", "gT"))):
        o = 5 * (1 - base)  # outlets 5..9 for delays, 0..4 for gains
        wA = p.obj(0, 0, f"tabwrite $0-{A}")
        wD = p.obj(0, 0, f"tabwrite $0-{D}")
        p.connect(t2, o + 4, wA, 1)
        p.connect(t2, o + 3, wD, 1)
        e2 = p.obj(0, 0, "expr $f2-$f1")  # target - current
        rT = p.obj(0, 0, f"tabread $0-{T}")
        p.connect(t2, o + 2, rT, 0)
        p.connect(rT, 0, e2, 1)
        e1 = p.obj(0, 0, "expr $f1+$f2*$f3")  # current = A + D r
        p.connect(snap, 0, e1, 2)
        rD = p.obj(0, 0, f"tabread $0-{D}")
        rA = p.obj(0, 0, f"tabread $0-{A}")
        p.connect(t2, o + 1, rD, 0)
        p.connect(rD, 0, e1, 1)
        p.connect(t2, o + 0, rA, 0)
        p.connect(rA, 0, e1, 0)
        te = p.obj(0, 0, "t f f")
        p.connect(e1, 0, te, 0)
        p.connect(te, 1, wA, 0)
        p.connect(te, 0, e2, 0)
        p.connect(e2, 0, wD, 0)
    framp = p.obj(0, 0, "f 20")
    p.connect(utc, 0, framp, 1)
    p.connect(tr2, 0, framp, 0)
    mr = p.msg(0, 0, "0, 1 $1")
    p.connect(framp, 0, mr, 0)
    p.connect(mr, 0, ramp, 0)
    # 1: dip -- fade out, then jump to the targets and fade in
    tr1 = p.obj(0, 0, "t b b")
    p.connect(sel, 0, tr1, 0)
    m1d = p.msg(0, 0, "1")
    p.connect(tr1, 1, m1d, 0)
    p.connect(m1d, 0, dec, 4)
    fx = p.obj(0, 0, "f 10")
    p.connect(utc, 2, fx, 1)
    p.connect(tr1, 0, fx, 0)
    tfx = p.obj(0, 0, "t f f")
    p.connect(fx, 0, tfx, 0)
    mf0 = p.msg(0, 0, "0 $1")
    p.connect(tfx, 1, mf0, 0)
    p.connect(mf0, 0, fade, 0)
    dl = p.obj(0, 0, "del")
    p.connect(tfx, 0, dl, 0)
    te = p.obj(0, 0, "t b b b b")
    p.connect(dl, 0, te, 0)
    for k, (srcarr, dst) in enumerate((("dT", "dA"), ("zero", "dD"), ("gT", "gA"), ("zero", "gD"))):
        ga = p.obj(0, 0, f"array get $0-{srcarr}")
        sa = p.obj(0, 0, f"array set $0-{dst}")
        p.connect(te, 3, ga, 0)
        p.connect(ga, 0, sa, 0)
    p.connect(te, 2, push, 0)
    fx2 = p.obj(0, 0, "f 10")
    p.connect(utc, 2, fx2, 1)
    p.connect(te, 1, fx2, 0)
    mf1 = p.msg(0, 0, "1 $1")
    p.connect(fx2, 0, mf1, 0)
    p.connect(mf1, 0, fade, 0)
    m0d = p.msg(0, 0, "0")
    p.connect(te, 0, m0d, 0)
    p.connect(m0d, 0, dec, 4)
    p.save(os.path.join(outdir, "wfs.mcvoice~.pd"))
    if compat:
        return

    # ---------------------------------------------------------- wfs.mcmon~
    p = Patch(400, 150)
    p.comment(0, 0, "wfs.mcmon~ <namespace> -- all speaker signals of wfs.mcsystem~ as one multichannel signal")
    rb = p.obj(0, 0, "r $1-built")  # re-bind after every rebuild (receive~ 'set' only works with DSP off)
    sy = p.obj(0, 0, "symbol $1-spk")
    st = p.msg(0, 0, "set $1")
    p.connect(rb, 0, sy, 0)
    p.connect(sy, 0, st, 0)
    r = p.obj(0, 0, "receive~ $1-spk")
    p.connect(st, 0, r, 0)
    o = p.obj(0, 0, "outlet~")
    p.connect(r, 0, o, 0)
    p.save(os.path.join(SCALABLE, "wfs.mcmon~.pd"))


def _build_system(mc: bool):
    """wfs.system~ (classic, Pd >= 0.51) / wfs.mcsystem~ (multichannel, Pd >= 0.54).

    Args: <namespace> <nsrc> <nspk> <maxdelay-ms>.  The engine subpatch [pd $0-engine] is rebuilt by
    dynamic patching on 'build' and when a loaded setup has a different speaker count.
    """
    name = "wfs.mcsystem~" if mc else "wfs.system~"
    p = Patch(1100, 700)
    p.comment(0, 0, f"{name} <namespace> <nsrc> <nspk> <maxdelay-ms> -- scalable WFS engine "
                    + ("(multichannel signals, Pd >= 0.54)" if mc else "(vanilla Pd >= 0.51)"))
    p.comment(0, 0, "messages: load <file.wfs.txt>, reload, build <nsrc> <nspk> <maxdelay>, src <i> <message...>")
    p.obj(0, 0, "wfs.config $1 1 64")
    inl = p.obj(0, 0, "inlet")
    rt = p.obj(0, 0, "route src build load reload")
    p.connect(inl, 0, rt, 0)
    sc = p.obj(0, 0, "s $0-ctl")
    p.connect(rt, 0, sc, 0)
    # current size (nsrc nspk maxdel)
    cur = p.obj(0, 0, "pack f f f")
    lb = p.obj(0, 0, "loadbang")
    args = p.obj(0, 0, "list $2 $3 $4")
    p.connect(lb, 0, args, 0)
    tb = p.obj(0, 0, "t a a")
    p.connect(args, 0, tb, 0)
    p.connect(rt, 1, tb, 0)
    up = p.obj(0, 0, "unpack f f f")
    p.connect(tb, 1, up, 0)
    p.connect(up, 1, cur, 1)
    p.connect(up, 2, cur, 2)
    p.connect(up, 0, cur, 0)
    # build: right to left: engine, resize tables, <ns>-built, send config
    tbd = p.obj(0, 0, "t b b a a")
    p.connect(cur, 0, tbd, 0)
    eng = p.obj(0, 0, "s pd-$0-engine")
    p.obj(0, 0, "pd $0-engine")

    def emsg(src, text, outlet=0, ns=False):
        """src -> message -> engine; with ns, the namespace is appended to the list first."""
        m = p.msg(0, 0, text)
        if ns:
            la = p.obj(0, 0, "list append $1")
            p.connect(src, outlet, la, 0)
            p.connect(la, 0, m, 0)
        else:
            p.connect(src, outlet, m, 0)
        p.connect(m, 0, eng, 0)
        return m

    tdo = p.obj(0, 0, "t a a a a a a a" if mc else "t a a a a")
    p.connect(tbd, 3, tdo, 0)
    k = len(p.items[tdo]["text"].split()) - 2  # rightmost outlet fires first
    emsg(tdo, "clear", k)
    tby = p.obj(0, 0, "t b")
    p.connect(tdo, k - 1, tby, 0)
    sy = p.obj(0, 0, "symbol $0-ctl")
    p.connect(tby, 0, sy, 0)
    emsg(sy, "obj 10 10 r $1")                                    # object 0
    if not mc:
        emsg(tdo, "obj 10 50 clone wfs.voice~ $1 $4 $2 $3, connect 0 0 1 0", k - 2, ns=True)   # 1
        un = p.obj(0, 0, "unpack f f f")
        p.connect(tdo, k - 3, un, 0)
        emsg(un, "obj 10 90 clone wfs.out~ $1 $2", 1, ns=True)                 # 2
    else:
        # 1: voices
        emsg(tdo, "obj 10 40 clone wfs.mcvoice~ $1 $4 $2 $3, connect 0 0 1 0", k - 2, ns=True)
        # 2, 3, 4: speaker bus, monitor, split
        un2 = p.obj(0, 0, "unpack f f f")
        p.connect(tdo, k - 3, un2, 0)
        emsg(un2, "obj 10 70 catch~ $2-mcout $1, obj 10 100 send~ $2-spk $1, connect 2 0 3 0, "
                  "obj 10 130 snake~ out $1, connect 2 0 4 0", 1, ns=True)
        # 5: dac~ with the default channels 1..M (config 'out' sets them later), 6: its receiver
        un3 = p.obj(0, 0, "unpack f f f")
        p.connect(tdo, k - 4, un3, 0)
        tO = p.obj(0, 0, "t f f f")
        p.connect(un3, 1, tO, 0)
        so = p.obj(0, 0, "array size $0-out")
        p.obj(0, 0, "array define $0-out")
        p.connect(tO, 2, so, 0)
        lO, jO = _loop(p, "")
        p.items[lO + 2]["text"] = "f"
        p.connect(tO, 1, lO + 2, 1)
        p.connect(tO, 0, lO, 0)
        tOj = p.obj(0, 0, "t f f")
        p.connect(jO, 0, tOj, 0)
        a1 = p.obj(0, 0, "+ 1")
        p.connect(tOj, 0, a1, 0)
        wO = p.obj(0, 0, "tabwrite $0-out")
        p.connect(tOj, 1, wO, 1)
        p.connect(a1, 0, wO, 0)
        gO = p.obj(0, 0, "array get $0-out")
        tbO = p.obj(0, 0, "t b")
        p.connect(tdo, k - 5, tbO, 0)
        p.connect(tbO, 0, gO, 0)
        lpO = p.obj(0, 0, "list prepend obj 10 160 dac~")
        p.connect(gO, 0, lpO, 0)
        ltO = p.obj(0, 0, "list trim")
        p.connect(lpO, 0, ltO, 0)
        p.connect(ltO, 0, eng, 0)
        un4 = p.obj(0, 0, "unpack f f f")
        p.connect(tdo, k - 6, un4, 0)
        lC, jC = _loop(p, "")
        p.items[lC + 2]["text"] = "f"
        tC = p.obj(0, 0, "t b f")
        p.connect(un4, 1, tC, 0)
        p.connect(tC, 1, lC + 2, 1)
        p.connect(tC, 0, lC, 0)
        emsg(jC, "connect 4 $1 5 $1")
        sd = p.obj(0, 0, "symbol $0-dac")
        p.connect(tC, 0, sd, 0)
        emsg(sd, "obj 10 190 r $1, connect 6 0 5 0")
        # config 'out <spk> <channel>' -> channel list -> dac~ (after 'done')
        rgo = p.obj(0, 0, "r $1-g-out")
        tgo = p.obj(0, 0, "t a a")  # index first, then the value
        p.connect(rgo, 0, tgo, 0)
        ugi = p.obj(0, 0, "unpack f f")
        p.connect(tgo, 1, ugi, 0)
        p.connect(ugi, 0, wO, 1)
        ugv = p.obj(0, 0, "unpack f f")
        p.connect(tgo, 0, ugv, 0)
        p.connect(ugv, 1, wO, 0)
        rdn = p.obj(0, 0, "r $1-spk-load")
        gO2 = p.obj(0, 0, "array get $0-out")
        p.connect(rdn, 0, gO2, 0)
        lps = p.obj(0, 0, "list prepend set")
        p.connect(gO2, 0, lps, 0)
        lts = p.obj(0, 0, "list trim")
        p.connect(lps, 0, lts, 0)
        sdac = p.obj(0, 0, "s $0-dac")
        p.connect(lts, 0, sdac, 0)
    # resize the speaker tables
    rs = p.obj(0, 0, "unpack f f f")
    p.connect(tbd, 2, rs, 0)
    rsm = p.msg(0, 0, "; " + "; ".join(f"$2-{t} resize $1" for t in SPK_TABLES))
    rsl = p.obj(0, 0, "list append $1")  # (nspk, namespace)
    p.connect(rs, 1, rsl, 0)
    p.connect(rsl, 0, rsm, 0)
    built = p.obj(0, 0, "s $1-built")
    p.connect(tbd, 1, built, 0)
    # config text
    txt = p.obj(0, 0, "text define $0-cfg")
    ld = p.obj(0, 0, "t b b a")
    p.connect(rt, 2, ld, 0)
    dm = p.obj(0, 0, "list prepend dir 1")  # file names relative to the patch containing the system
    p.connect(ld, 2, dm, 0)
    dmt = p.obj(0, 0, "list trim")
    p.connect(dm, 0, dmt, 0)
    pdc = p.obj(0, 0, "pdcontrol")
    p.connect(dmt, 0, pdc, 0)
    rd = p.obj(0, 0, "list prepend read")
    p.connect(pdc, 0, rd, 0)
    rdt = p.obj(0, 0, "list trim")
    p.connect(rd, 0, rdt, 0)
    p.connect(rdt, 0, txt, 0)
    # scan for nspk, rebuild if it differs
    lS, jS = _loop(p, "")
    p.items[lS + 2]["text"] = "text size $0-cfg"
    p.connect(ld, 1, lS, 0)
    tg = p.obj(0, 0, "text get $0-cfg")
    p.connect(jS, 0, tg, 0)
    tgt = p.obj(0, 0, "list trim")
    p.connect(tg, 0, tgt, 0)
    rn = p.obj(0, 0, "route nspk")
    p.connect(tgt, 0, rn, 0)
    chg = p.obj(0, 0, "expr if($f1!=$f2, $f1, -1)")
    p.connect(rn, 0, chg, 0)
    p.connect(up, 1, chg, 1)
    mo = p.obj(0, 0, "moses 0")
    p.connect(chg, 0, mo, 0)
    p.connect(mo, 1, cur, 1)
    p.connect(mo, 1, chg, 1)
    bcur = p.obj(0, 0, "t b")
    p.connect(mo, 1, bcur, 0)
    p.connect(bcur, 0, cur, 0)  # rebuild with the new nspk
    # send the configuration: on (re)load and after every build
    lQ, jQ = _loop(p, "")
    p.items[lQ + 2]["text"] = "text size $0-cfg"
    p.connect(ld, 0, lQ, 0)
    p.connect(rt, 3, lQ, 0)
    p.connect(tbd, 0, lQ, 0)
    tg2 = p.obj(0, 0, "text get $0-cfg")
    p.connect(jQ, 0, tg2, 0)
    lt2 = p.obj(0, 0, "list trim")
    p.connect(tg2, 0, lt2, 0)
    rnsp = p.obj(0, 0, "route nspk")  # nspk itself is not forwarded during a send
    p.connect(lt2, 0, rnsp, 0)
    scf = p.obj(0, 0, "s $1-cfg")
    p.connect(rnsp, 1, scf, 0)
    p.save(os.path.join(SCALABLE, f"{name}.pd"))


def _mcsig(compat: bool) -> Patch:
    p = Patch(600, 300)
    p.comment(0, 0, "wfs.mcsig~ <namespace> <n> [init] -- list of n numbers -> n-channel signal ([sig~] with n channels, "
                    + ("Pd 0.55 fallback: unpack + n x sig~ + snake~ in)" if compat else "Pd >= 0.56)"))
    i = p.obj(0, 0, "inlet")
    s_in = p.obj(0, 0, "s $0-in")
    p.connect(i, 0, s_in, 0)
    p.obj(0, 0, "array define $0-z $2")
    c = p.obj(0, 0, "catch~ $0-o $2")
    o = p.obj(0, 0, "outlet~")
    p.connect(c, 0, o, 0)
    lb = p.obj(0, 0, "loadbang")
    rb = p.obj(0, 0, "r $1-built")  # (dynamically created abstractions get no loadbang)
    ri = p.obj(0, 0, "r $3-init")    # explicit init from the creator (see wfs.mcvoice~)
    t = p.obj(0, 0, "t b b b b b")   # right to left: clear, r, sig~/unpack, rest, channels
    p.connect(lb, 0, t, 0)
    p.connect(rb, 0, t, 0)
    p.connect(ri, 0, t, 0)
    snd = p.obj(0, 0, "s pd-$0-sub")
    p.obj(0, 0, "pd $0-sub")
    clr = p.msg(0, 0, "clear")
    p.connect(t, 4, clr, 0)
    p.connect(clr, 0, snd, 0)
    sy = p.obj(0, 0, "symbol $0-in")
    p.connect(t, 3, sy, 0)
    m0 = p.msg(0, 0, "obj 10 10 r $1")                       # object 0
    p.connect(sy, 0, m0, 0)
    p.connect(m0, 0, snd, 0)
    gz = p.obj(0, 0, "array get $0-z")                       # n zeros as creation arguments
    p.connect(t, 2, gz, 0)
    lp = p.obj(0, 0, "list prepend obj 10 40 " + ("unpack" if compat else "sig~"))  # object 1
    p.connect(gz, 0, lp, 0)
    lt = p.obj(0, 0, "list trim")
    p.connect(lp, 0, lt, 0)
    p.connect(lt, 0, snd, 0)
    so = p.obj(0, 0, "list append $0-o $2")
    p.connect(t, 1, so, 0)
    if compat:  # 2 snake~ in, 3 throw~; per channel 4+k sig~
        m2 = p.msg(0, 0, "obj 10 70 snake~ in $2, obj 10 100 throw~ $1, connect 0 0 1 0, connect 2 0 3 0")
        p.connect(so, 0, m2, 0)
        p.connect(m2, 0, snd, 0)
        lpk, j = _loop(p, "$2")
        p.connect(t, 0, lpk, 0)
        tk = p.obj(0, 0, "t f f")
        p.connect(j, 0, tk, 0)
        a4 = p.obj(0, 0, "+ 4")
        p.connect(tk, 1, a4, 0)
        pk = p.obj(0, 0, "pack f f")
        p.connect(a4, 0, pk, 1)
        p.connect(tk, 0, pk, 0)
        mk = p.msg(0, 0, "obj 10 130 sig~, connect 1 $1 $2 0, connect $2 0 2 $1")
        p.connect(pk, 0, mk, 0)
        p.connect(mk, 0, snd, 0)
    else:  # 2 throw~
        m2 = p.msg(0, 0, "obj 10 70 throw~ $1, connect 0 0 1 0, connect 1 0 2 0")
        p.connect(so, 0, m2, 0)
        p.connect(m2, 0, snd, 0)
    return p


def _mcdelread4(compat: bool) -> Patch:
    p = Patch(600, 300)
    p.comment(0, 0, "wfs.mcdelread4~ <namespace> <delay-name> <n> [init] -- [delread4~] with an n-channel delay signal "
                    + ("(Pd 0.55 fallback: n x delread4~ in a subpatch)" if compat else "(Pd >= 0.56: native)"))
    i = p.obj(0, 0, "inlet~")
    o = p.obj(0, 0, "outlet~")
    if not compat:
        d = p.obj(0, 0, "delread4~ $2")
        p.chain(i, d, o)
        return p
    si = p.obj(0, 0, "send~ $0-i $3")
    p.connect(i, 0, si, 0)
    c = p.obj(0, 0, "catch~ $0-o $3")
    p.connect(c, 0, o, 0)
    lb = p.obj(0, 0, "loadbang")
    rb = p.obj(0, 0, "r $1-built")
    ri = p.obj(0, 0, "r $4-init")  # explicit init from the creator (see wfs.mcvoice~)
    t = p.obj(0, 0, "t b b b b")
    p.connect(lb, 0, t, 0)
    p.connect(rb, 0, t, 0)
    p.connect(ri, 0, t, 0)
    snd = p.obj(0, 0, "s pd-$0-sub")
    p.obj(0, 0, "pd $0-sub")
    clr = p.msg(0, 0, "clear")
    p.connect(t, 3, clr, 0)
    p.connect(clr, 0, snd, 0)
    fx = p.obj(0, 0, "list append $0-i $3 $0-o")
    p.connect(t, 2, fx, 0)
    mf = p.msg(0, 0, "obj 10 10 receive~ $1, obj 10 40 snake~ out $2, obj 10 70 snake~ in $2, "
                     "obj 10 100 throw~ $3, connect 0 0 1 0, connect 2 0 3 0")
    p.connect(fx, 0, mf, 0)
    p.connect(mf, 0, snd, 0)
    pk = p.obj(0, 0, "pack f f s")
    sa = p.obj(0, 0, "symbol $2")
    p.connect(t, 1, sa, 0)
    p.connect(sa, 0, pk, 2)
    lpk, j = _loop(p, "$3")
    p.connect(t, 0, lpk, 0)
    tk = p.obj(0, 0, "t f f")
    p.connect(j, 0, tk, 0)
    a4 = p.obj(0, 0, "+ 4")
    p.connect(tk, 1, a4, 0)
    p.connect(a4, 0, pk, 1)
    p.connect(tk, 0, pk, 0)
    mk = p.msg(0, 0, "obj 10 130 delread4~ $3, connect 1 $1 $2 0, connect $2 0 2 $1")
    p.connect(pk, 0, mk, 0)
    p.connect(mk, 0, snd, 0)
    return p


def build_mc_shims():
    """Multichannel helpers in scalable/ (target: Pd >= 0.56)."""
    _mcsig(False).save(os.path.join(SCALABLE, "wfs.mcsig~.pd"))
    _mcdelread4(False).save(os.path.join(SCALABLE, "wfs.mcdelread4~.pd"))


def build_compat055(outdir: str):
    """Copy of scalable/ for Pd 0.55 (CI functionality checks only): fallback multichannel helpers."""
    import shutil
    if os.path.isdir(outdir):
        shutil.rmtree(outdir)
    shutil.copytree(SCALABLE, outdir)
    _mcsig(True).save(os.path.join(outdir, "wfs.mcsig~.pd"))
    _mcdelread4(True).save(os.path.join(outdir, "wfs.mcdelread4~.pd"))
    build_mc(compat=True, outdir=outdir)

# ==========================================================================
# examples
# ==========================================================================

def build_examples():
    ex = os.path.join(os.path.dirname(LIB), "examples")
    p = Patch(820, 560)
    p.comment(0, 0, "WFS demo (scalable multichannel engine, Pd >= 0.56): 4 sources, setup loaded at run time")
    p.obj(0, 0, "declare -path ../lib -path ../scalable")
    sysm = p.obj(0, 0, "wfs.mcsystem~ wfs 4 16 400")
    lb = p.obj(0, 0, "loadbang")
    ld = p.msg(0, 0, "load setups/ring16.wfs.txt")
    p.comment(0, 0, "<- also try rect64 / modules8 / irregular / stacked / dome3d")
    p.connect(lb, 0, ld, 0)
    p.connect(ld, 0, sysm, 0)
    p.msg(0, 0, "; pd dsp 1")
    p.msg(0, 0, "; pd dsp 0")
    # source 0: noise pulses, positioned with two sliders
    nz = p.obj(0, 0, "noise~")
    p.comment(0, 0, "source 0: noise pulses")
    ph = p.obj(0, 0, "phasor~ 3")
    cl = p.obj(0, 0, "expr~ $v1 < 0.15")
    mul = p.obj(0, 0, "*~")
    p.connect(nz, 0, mul, 0)
    p.connect(ph, 0, cl, 0)
    p.connect(cl, 0, mul, 1)
    g = p.obj(0, 0, "*~ 0.2")
    p.connect(mul, 0, g, 0)
    w0 = p.obj(0, 0, "wfs.in~ wfs 0")
    p.connect(g, 0, w0, 0)
    hx = p.obj(0, 0, "hsl 160 15 -4 4 0 0 empty empty x -12 8 0 10 #fcfcfc #000000 #000000 0 1")
    hy = p.obj(0, 0, "hsl 160 15 -4 4 0 0 empty empty y -12 8 0 10 #fcfcfc #000000 #000000 12000 1")
    ty = p.obj(0, 0, "t b f")
    pk = p.obj(0, 0, "pack f f")
    p.connect(hx, 0, pk, 0)
    p.connect(hy, 0, ty, 0)
    p.connect(ty, 1, pk, 1)
    p.connect(ty, 0, pk, 0)
    m = p.msg(0, 0, "src 0 xy $1 $2")
    p.comment(0, 0, "<- position of source 0")
    p.connect(pk, 0, m, 0)
    p.connect(m, 0, sysm, 0)
    for t, label in [("src 0 type 0", "auto (normal/focused)"), ("src 0 type 3", "plane wave"),
                     ("src 0 damp 1", "air damping on"), ("src 0 doppler 0", "no Doppler (dip + jump)")]:
        mm = p.msg(0, 0, t)
        p.comment(0, 0, label)
        p.connect(mm, 0, sysm, 0)
    # source 1: sine circling at 2.5 m
    o = p.obj(0, 0, "osc~ 330")
    p.comment(0, 0, "source 1: 330 Hz sine")
    g1 = p.obj(0, 0, "*~ 0.1")
    w1 = p.obj(0, 0, "wfs.in~ wfs 1")
    p.connect(o, 0, g1, 0)
    p.connect(g1, 0, w1, 0)
    tg = p.obj(0, 0, "tgl 15 0 empty empty circle 17 7 0 10 #fcfcfc #000000 #000000 0 1")
    met = p.obj(0, 0, "metro 20")
    p.connect(tg, 0, met, 0)
    f = p.obj(0, 0, "f")
    inc = p.obj(0, 0, "+ 1")
    p.connect(met, 0, f, 0)
    p.connect(f, 0, inc, 0)
    p.connect(inc, 0, f, 1)
    az = p.msg(0, 0, "src 1 aed $1 0 2.5")
    p.comment(0, 0, "<- source 1 circles at 2.5 m")
    p.connect(f, 0, az, 0)
    p.connect(az, 0, sysm, 0)
    off = p.msg(0, 0, "src 2 on 0, src 3 on 0")
    p.comment(0, 0, "unused sources off (no CPU)")
    p.connect(lb, 0, off, 0)
    p.connect(off, 0, sysm, 0)
    p.save(os.path.join(ex, "demo_scalable.pd"))


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--compat055":
        build_compat055(sys.argv[2])
    else:
        main()
