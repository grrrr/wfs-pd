#!/usr/bin/env python3
"""Numeric test of wfs_calc_core.h against tools/wfsmodel.py (tap, sweet_window, sub_tap, vbap_gains, hybrid).

    python3 test_core.py [n_cases] [seed]
Builds core_so.c with the C compiler (cc), feeds random setups and sources, compares delay and gain of every speaker."""
import ctypes as C, math, os, random, subprocess, sys, tempfile

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, "..", "..", "..", "tools"))
import wfsmodel as M  # noqa: E402

so = os.path.join(tempfile.mkdtemp(), "core.so")
subprocess.check_call(["cc", "-O2", "-shared", "-fPIC", "-o", so, os.path.join(here, "core_so.c")])
lib = C.CDLL(so)
FP = C.POINTER(C.c_float)


class Tab(C.Structure):
    _fields_ = [("n", C.c_int)] + [(k, FP) for k in "sx sy sz nx ny nz w r2 sub trim".split()]


class Cfg(C.Structure):
    _fields_ = [("sw_x", C.c_float), ("sw_y", C.c_float), ("sw_r", C.c_float), ("sw_m", C.c_float),
                ("hy_r", C.c_float), ("hyb_on", C.c_int), ("subpan", C.c_float), ("ref", C.c_float * 3),
                ("ngrp", C.c_int), ("grp", FP), ("dir", C.c_float * 4), ("hyb_vbap", C.c_int), ("refz", C.c_float), ("hpf", C.c_float),
                ("nvpos", C.c_int), ("vpos", FP), ("thr", C.c_float)]


class IO(C.Structure):
    _fields_ = [(k, FP) for k in "dt gt gs gh dc gc".split()]


lib.wcpy_compute.argtypes = [FP, C.POINTER(Cfg), C.POINTER(Tab), C.POINTER(IO)]
lib.wcpy_compute.restype = C.c_int


def arr(v):
    return (C.c_float * max(len(v), 1))(*v)


def rnd_vec(rng):
    v = [rng.gauss(0, 1) for _ in range(3)]
    n = math.sqrt(sum(a * a for a in v))
    return tuple(a / n for a in v)


def make_setup(rng):
    kind = rng.choice(["stereo", "line", "ring", "quad", "irregular"])
    pts = []
    if kind == "stereo":
        pts = [((-1.0, 0, 0), (0, -1, 0)), ((1.0, 0, 0), (0, -1, 0))]
    elif kind == "line":
        pts = [((-4 + 0.11 * i, 3.0, 0), (0, -1, 0)) for i in range(32)]
    elif kind == "ring":
        for i in range(16):
            a = 2 * math.pi * i / 16
            pts.append(((3 * math.cos(a), 3 * math.sin(a), 0), (-math.cos(a), -math.sin(a), 0)))
    elif kind == "quad":
        pts = [((3, 0, 0), (-1, 0, 0)), ((-3, 0, 0), (1, 0, 0)), ((0, 3, 0), (0, -1, 0)), ((0, -3, 0), (0, 1, 0))]
    else:
        for i in range(rng.randint(3, 24)):
            n = rnd_vec(rng)
            pts.append(((rng.uniform(-4, 4), rng.uniform(-4, 4), rng.uniform(-1, 1)), n))
    g = M.Globals(ref=(rng.uniform(-.3, .3), rng.uniform(-.3, .3), 0.0), dim=rng.choice([0, 0, 1]),
                  d0=rng.choice([30.0, 50.0]), rmin=rng.choice([0.1, 0.05, 0.2]), fsoft=0.1)
    spks = []
    for (p, n) in pts:
        d = math.dist(p, g.ref)
        sp = M.Speaker(p[0], p[1], p[2], n[0], n[1], n[2], rng.uniform(.2, 1.0), d, dly=rng.choice([0.0, 0.0, rng.uniform(0, 3)]))
        spks.append(sp)
    for sp in rng.sample(spks, rng.choice([0, 0, min(len(spks) - 1, 3)] if len(spks) > 1 else [0])):
        sp.sub = True
        sp.trim, sp.dly = sp.dly, 0.0
    subs = [sp for sp in spks if sp.sub]
    pan = rng.choice([0.0, 0.0, rng.uniform(0.1, 1.0)])
    grp = []
    for sp in subs:
        d = math.dist((sp.x, sp.y, sp.z), g.ref) or 1e-9
        grp.append(((sp.x - g.ref[0]) / d, (sp.y - g.ref[1]) / d, (sp.z - g.ref[2]) / d))
    for sp in subs:
        sp.pan, sp.ref, sp.grp = pan, g.ref, tuple(grp)
    return g, spks, pan, grp


def cfg_vals(g, spks, ss, hy, pan):
    """The system values of the setup under the names of the [v <ns>_...] of wfs.config (what the core and the patch read)."""
    window = bool(hy and hy.mode == "window")
    sx, sy = (hy.spot.centre[0], hy.spot.centre[1]) if window else ((ss.centre[0], ss.centre[1]) if ss else (0.0, 0.0))
    return {"sweet_x": sx, "sweet_y": sy, "sweet_r": ss.radius if ss else 0.0, "sweet_m": ss.margin if ss else 0.3,
            "hyb_r": hy.spot.radius if window else 0.0, "hyb_act": 1.0 if hy else 0.0, "subpan": pan,
            "hyb_m": 1.0 if (hy and hy.mode == "vbap") else 0.0, "refz": g.ref[2],
            "hpf": {1: math.sqrt(g.fhi / g.flo), 2: g.fhi / g.flo}.get(g.pf, 1.0) if g.flo > 0 else 1.0}


def run(g, spks, p, ss, hy, pan, grp, dirv, vb, dc=None, gc=None, thr=2.0):
    n = len(spks)
    tabs = {k: arr([getattr(s, a) for s in spks]) for k, a in
            [("sx", "x"), ("sy", "y"), ("sz", "z"), ("nx", "nx"), ("ny", "ny"), ("nz", "nz"), ("w", "w"), ("r2", "r2")]}
    sub = arr([1.0 if s.sub else 0.0 for s in spks])
    trim = arr([s.trim if s.sub else s.dly for s in spks])
    t = Tab(n, tabs["sx"], tabs["sy"], tabs["sz"], tabs["nx"], tabs["ny"], tabs["nz"], tabs["w"], tabs["r2"], sub, trim)
    c = Cfg()
    cv = cfg_vals(g, spks, ss, hy, pan)
    c.sw_x, c.sw_y, c.sw_r, c.sw_m, c.hy_r = cv["sweet_x"], cv["sweet_y"], cv["sweet_r"], cv["sweet_m"], cv["hyb_r"]
    c.hyb_on, c.subpan = int(cv["hyb_act"] != 0), cv["subpan"]
    for i in range(3):
        c.ref[i] = g.ref[i]
    gv = arr([x for u in grp for x in u])
    c.ngrp, c.grp = len(grp), C.cast(gv, FP)
    for i in range(4):
        c.dir[i] = dirv[i]
    c.hyb_vbap, c.refz, c.hpf = int(cv["hyb_m"] == 1), cv["refz"], cv["hpf"]
    vp = arr([v for s_ in spks if not s_.sub for v in (s_.x, s_.y)])
    c.nvpos, c.vpos = sum(1 for s_ in spks if not s_.sub), C.cast(vp, FP)
    c.thr = thr
    out = [arr([0.0] * n) for _ in range(4)]
    dca, gca = arr(dc or [0.0] * n), arr(gc or [0.0] * n)
    io = IO(out[0], out[1], out[2], out[3], dca, gca)
    st = arr(p)
    vbl = (C.c_float * 10)()
    lib.wcpy_vbap(arr(p), C.byref(c), vbl)
    run.vbl = list(vbl)
    j = lib.wcpy_compute(st, C.byref(c), C.byref(t), C.byref(io))
    return j, [list(o)[:n] for o in out]


def vbap_list(g, params, spks, centre):
    cvec, b = M.vbap_gains(g, params, spks, centre)
    hpf = {1: math.sqrt(g.fhi / g.flo), 2: g.fhi / g.flo}.get(g.pf, 1.0)
    Kc = params[14] * 4 * math.pi / hpf
    ang = {}
    for i, sp in enumerate(spks):
        if cvec[i] != 0.0:
            d = math.dist((sp.x, sp.y, sp.z), (centre[0], centre[1], g.ref[2]))
            ang[round(math.atan2(sp.y - centre[1], sp.x - centre[0]), 6)] = cvec[i] / (Kc * d)
    # counts per group: kk = gn/sqrt(n) is what cvec/(Kc d) already is
    keys = sorted(ang)
    if not keys:
        return [1, b, 0, 0, 0, 0, Kc, centre[0], centre[1], g.ref[2]], cvec, b
    aL = keys[0]; aR = keys[-1]
    return [1, b, aL, aR, ang[aL], ang[aR], Kc, centre[0], centre[1], g.ref[2]], cvec, b


def bracket_is_opposite(params, spks, c0):
    """True if the speakers that bracket the source direction (as vbap_gains finds them) are opposite (span pi)."""
    wrap = lambda a: (a + math.pi) % (2 * math.pi) - math.pi
    u = (-params[1], -params[2]) if params[0] == 0 else (params[1] - c0[0], params[2] - c0[1])
    ua = math.atan2(u[1], u[0])
    angs = [round(math.atan2(sp.y - c0[1], sp.x - c0[0]), 6) for sp in spks if not sp.sub and math.hypot(sp.x - c0[0], sp.y - c0[1]) > 1e-6]
    left = min((a for a in angs if wrap(a - ua) >= 0), key=lambda a: wrap(a - ua), default=None)
    right = min((a for a in angs if wrap(a - ua) <= 0), key=lambda a: -wrap(a - ua), default=None)
    return left is not None and right is not None and abs(abs(wrap(left - right)) - math.pi) < 1e-4


def gen(ncase, seed):
    """Random setups and sources: yields one dict per case (the model inputs of tools/wfsmodel.py)."""
    rng = random.Random(seed)
    for case in range(ncase):
        g, spks, pan, grp = make_setup(rng)
        s = M.Source(pos=(rng.uniform(-5, 5), rng.uniform(-4, 6), rng.uniform(-.5, .5)),
                     type=rng.choice([M.TYPE_AUTO, M.TYPE_POINT, M.TYPE_FOCUS, M.TYPE_PLANE]),
                     gain_db=rng.uniform(-12, 6), rolloff_db=rng.choice([-6.0206, -3, -9]),
                     maxamp=rng.choice([1.0, 0.5, 2.0]), focuswidth=rng.choice([180.0, 90.0, 120.0, 360.0]),
                     sigma=rng.choice([1, -1]), focusdir=rng.choice([None, rnd_vec(rng)]))
        if rng.random() < 0.2:
            s.pos = (s.pos[0], g.ref[1] + 0.0, s.pos[2])   # on the array's centre line / near ref
        p = M.source_params(g, s)
        ss = M.SweetSpot(centre=(rng.uniform(-.5, .5), rng.uniform(-.5, .5), 0.0), radius=rng.choice([0.2, 0.5, 1.0]),
                         margin=rng.choice([0.3, 0.5])) if rng.random() < 0.4 else None
        hy = None
        if rng.random() < 0.4:
            mode = rng.choice(["window", "vbap"])
            hsp = M.SweetSpot(centre=(ss.centre if ss else (0.0, 0.0, 0.0)), radius=rng.choice([0.1, 0.25]),
                              margin=(ss.margin if ss else 0.3))
            hy = M.Hybrid(spot=hsp, mode=mode)
            if mode == "vbap" and g.dim:
                hy.mode = "window"
        dirv = (1.0, 0, 0, 0) if rng.random() < 0.6 else None
        if dirv is None:
            a = rng.choice([0.5, 0.25, 0.0]); f = rnd_vec(rng)
            dirv = (a, f[0], f[1], f[2])
        dcore = (1.0 - dirv[0], dirv[1], dirv[2], dirv[3])
        cvec = None; vbb = 0.0
        if hy and hy.mode == "vbap":
            cvec, vbb = M.vbap_gains(g, p, spks, hy.spot.centre)
        # the core takes the sweet spot window (sw_*) and the hybrid's window radius (hy_r) with ONE centre; the
        # model allows two centres: for the window mode use the same centre
        if hy and hy.mode == "window" and ss:
            ss.centre = hy.spot.centre
        # the window-mode hybrid needs the sweet window and hy window to share centre and margin
        if hy and hy.mode == "window":
            hy.spot.margin = ss.margin if ss else 0.3
        yield dict(case=case, g=g, spks=spks, pan=pan, grp=grp, s=s, p=p, ss=ss, hy=hy, dirv=dirv, dcore=dcore, cvec=cvec, vbb=vbb)


def model(c):
    """The model's delay d, gain g, sub gain gs and hybrid gain gh of every speaker (lists); gh is None where the VBAP pair
    is degenerate (opposite speakers: span pi, sin(span) = 0, the gains are rounding noise in the model as in the patch:
    wrap(left - right) = -pi passes the '<= 2' check - not compared)."""
    g, spks, p, ss, hy, dirv = c["g"], c["spks"], c["p"], c["ss"], c["hy"], c["dirv"]
    degenerate = bool(hy and hy.mode == "vbap" and bracket_is_opposite(p, spks, hy.spot.centre))
    D, G, GS, GH = [], [], [], []
    for sp in spks:
        if sp.sub:
            dm, gm = M.sub_tap(p, sp); gsm = gm; gm = 0.0; ghm = 0.0
        else:
            dm, gm = M.tap(p, sp, dirv if p[0] != 0 else None)
            dm -= sp.dly; dm = max(dm, 0.0) + sp.dly          # the old patch clamps array delays at 0 before the dly is added
            wl = M.sweet_window(p, sp, ss if ss else None)
            gm *= wl; gsm = 0.0
            if hy is None:
                ghm = 0.0
            elif hy.mode == "vbap" and degenerate:
                ghm = None
            elif hy.mode == "vbap":
                ghm = c["vbb"] * c["cvec"][len(D)] + (1.0 - c["vbb"]) * gm
            else:
                ghm = gm * min(1.0, M.sweet_window(p, sp, hy.spot) / max(wl, 1e-9)) if gm != 0 else 0.0
        D.append(dm); G.append(gm); GS.append(gsm); GH.append(ghm)
    return D, G, GS, GH, degenerate


def rel_errors(c, got, want_gh_from=None):
    """Relative errors of got = (d, g, gs, gh) lists against the model for every speaker -> dict key -> worst, list of bad."""
    D, G, GS, GH, deg = model(c)
    spks, p = c["spks"], c["p"]
    # float noise at the edge of the focus window (cf - FC cancels): scale errors by the nominal gain G w
    gscale = abs(p[4]) * max(sp.w for sp in spks) * max(1.0, max(math.sqrt(sp.r2) for sp in spks))
    out = []
    for k in range(len(spks)):
        ghm = GH[k] if GH[k] is not None else got[3][k]
        out.append((("d", abs(got[0][k] - D[k]) / max(abs(D[k]), 1.0)),
                    ("g", abs(got[1][k] - G[k]) / max(abs(G[k]), 1e-3 * gscale + 1e-9)),
                    ("gs", abs(got[2][k] - GS[k]) / max(abs(GS[k]), 1e-6)),
                    ("gh", abs(got[3][k] - ghm) / max(abs(ghm), 1e-3 * gscale + 1e-9))))
    return out, deg


def main():
    ncase = int(sys.argv[1]) if len(sys.argv) > 1 else 400
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    worst = {"d": 0.0, "g": 0.0, "gs": 0.0, "gh": 0.0}
    bad = ndeg = 0
    cnt = dict(g=0, gs=0, gh=0, sub=0, pan=0, n=0)
    for c in gen(ncase, seed):
        g, spks, p, ss, hy = c["g"], c["spks"], c["p"], c["ss"], c["hy"]
        jflag, o = run(g, spks, p, ss, hy, c["pan"], c["grp"], c["dcore"], None)
        errs, deg = rel_errors(c, o)
        ndeg += deg
        D, G, GS, GH, _ = model(c)
        for k, sp in enumerate(spks):
            cnt["g"] += G[k] != 0; cnt["gs"] += GS[k] != 0; cnt["gh"] += (GH[k] or 0) != 0
            cnt["sub"] += sp.sub; cnt["pan"] += (sp.sub and c["pan"] > 0); cnt["n"] += 1
            for key, e in errs[k]:
                worst[key] = max(worst[key], e)
                if e > 5e-4:
                    bad += 1
                    if bad < 12:
                        print(f"case {c['case']} k {k} {key}: err {e:.2e} core d {o[0][k]:.6f} g {o[1][k]:.6g} gs {o[2][k]:.6g} gh {o[3][k]:.6g} | "
                              f"model d {D[k]:.6f} g {G[k]:.6g} gs {GS[k]:.6g} gh {GH[k]} type {c['s'].type} sig {p[0]} sub {sp.sub} hy {hy.mode if hy else None} dim {g.dim}")
    print("worst relative errors:", {k: f"{v:.2e}" for k, v in worst.items()}, "bad:", bad)
    print(cnt, "degenerate vbap pairs skipped:", ndeg)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
