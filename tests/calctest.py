#!/usr/bin/env python3
"""The Pd abstractions wfs.calc (-> wfs.spkcalc) against tools/wfsmodel.py.

    python3 tests/calctest.py [n_cases] [seed]          (PD=/path/to/pd; default: macOS app / system Pd)

Random setups and sources (stereo, line, ring, quad, irregular; subwoofers, sweet spot, hybrid, directivity).  For every
distinct speaker count one Pd batch run (-nogui) holds [wfs.calc] next to the tables, [v]s and texts of a namespace 'e';
a qlist feeds every case (tables, state, dir, bang).  Per case three updates are sent: the first one always jumps (output 1),
the second with a current row close to the target ramps (2), the third with a row far off jumps (1).  The arrays dT gT gS gH
after the first update are compared with the model (rel. 5e-4, scaled by the nominal gain)."""
import glob, math, os, random, subprocess, sys, tempfile

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, "..", "tools"))
import wfsmodel as M  # noqa: E402

LIB = os.path.join(here, "..", "lib")
TOL = 5e-4
PD = os.environ.get("PD") or (sorted(glob.glob("/Applications/Pd-0.5*.app/Contents/Resources/bin/pd")) or ["pd"])[-1]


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
    for v in "sweet_x sweet_y sweet_r sweet_m hyb_r hyb_act subpan hyb_m refx refy refz hpf budget hassub".split():
        r = add(f"#X obj 10 {at()} r e_set_{v};")
        vv = add(f"#X obj 150 {y[0]} v e_{v};")
        conns.append((r, 0, vv, 0))
    for name in ("vpos", "subdirs"):
        r = add(f"#X obj 10 {at()} r e_{name}_cmd;")
        d = add(f"#X obj 150 {y[0]} text define e_{name};")
        conns.append((r, 0, d, 0))
    arg = f"e {n} a"
    inl = add(f"#X obj 400 20 r e_in;")
    ab = add(f"#X obj 600 60 wfs.calc {arg} 0;")
    conns += [(inl, 0, ab, 0)]
    pre = add("#X obj 400 40 r e_pre;")             # wfs.mcvoice~ runs [wfs.vbap] before [wfs.calc] on every update
    vb = add("#X obj 400 60 wfs.vbap e 0;")
    conns += [(pre, 0, vb, 0)]
    res = add("#X obj 400 300 text define res;")
    rin = add("#X obj 400 270 r res-in;")
    ti = add("#X obj 400 285 text insert res 1e+06;")
    conns += [(rin, 0, ti, 0)]
    # wfs.calc has two outlets: 0 = jump (dip-and-jump), 1 = row (ramp); the test records the mode 1 / 2
    lp = add("#X obj 400 100 list prepend ma;")
    s = add("#X obj 400 120 s res-in;")
    conns.append((lp, 0, s, 0))
    for outlet, mode in ((0, 1), (1, 2)):
        mm = add(f"#X msg 400 90 {mode};")
        conns += [(ab, outlet, mm, 0), (mm, 0, lp, 0)]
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
    bsz = int(os.environ.get("BLOCKSIZE", "0"))       # the audio block size, read by [wfs.calc] from [v e_blocksize] (0 = 64)
    bm = add(f"#X msg 10 690 {bsz};")
    bv = add("#X obj 60 690 v e_blocksize;")
    conns += [(lb, 0, bm, 0), (bm, 0, bv, 0)]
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


def wait(n):
    """Message to the Pd scheduler: wait for the chunked loop (no time budget in the test: one speaker per half block, with the
    next tick at the earliest; the block size is BLOCKSIZE, default 64 at 48 kHz) - ms"""
    bsz = int(os.environ.get("BLOCKSIZE", "0")) or 64
    return "%d;" % (40 + 3 * n * bsz / 48.0 / 2)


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
    for v, x in cfg_vals(g, spks, ss, hy, pan).items():
        L.append(line("e_set_" + v.replace("-", "_"), f(x)))
    L.append(line("e_set_hassub", 1 if any(s.sub for s in spks) else 0))   # wfs.config: any subwoofer in the setup?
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
    L.append(wait(len(spks)))                   # the abstraction's speaker loop is chunked (4 per tick): wait for it
    L.append(line("e_dump", "bang"))
    # update 2: the same source, a row close to the target: ramp
    L += set_state(p)
    L += [line("e_pre", "bang"), line("e_in", "bang")]
    L.append(wait(len(spks)))                   # the abstraction's speaker loop is chunked (4 per tick): wait for it
    # update 3: the row far off: jump
    L.append(line("a_dC", 0, *[f(d + 5.0) for d in D]))
    L += set_state(p)
    L += [line("e_pre", "bang"), line("e_in", "bang")]
    L.append(wait(len(spks)))                   # the abstraction's speaker loop is chunked (4 per tick): wait for it
    L.append(line("res-in", "list", "case", k))
    return L


def model_d(c):
    return model_cache(c)[0]


_mc = {}


def model_cache(c):
    key = c["case"]
    if key not in _mc:
        _mc[key] = model(c)
    return _mc[key]


def build_ext(tmp):
    """compile ext/wfs.spkcalc, wfs.hull and wfs.srctap into tmp: Pd loads a binary before an abstraction of the same name"""
    import platform
    inc = next((d for d in (os.environ.get("PDINCLUDE"), os.path.join(os.path.dirname(PD), "..", "src"),
                            os.path.join(os.path.dirname(PD), "..", "include", "pd"), "/usr/local/include/pd", "/usr/include/pd")
                if d and os.path.exists(os.path.join(d, "m_pd.h"))), None) or sys.exit("m_pd.h not found (set PDINCLUDE)")
    for name in ("wfs.spkcalc", "wfs.hull", "wfs.srctap"):
        if platform.system() == "Darwin":
            cmd = ["cc", "-O2", "-bundle", "-undefined", "dynamic_lookup", "-o", os.path.join(tmp, name + ".pd_darwin")]
        else:
            cmd = ["cc", "-O2", "-shared", "-fPIC", "-o", os.path.join(tmp, name + ".pd_linux")]
        subprocess.run(cmd + ["-Wall", "-Wextra", "-I", inc, os.path.join(here, "..", "ext", name, name + ".c"), "-lm"], check=True)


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
    if os.environ.get("SPKCALC_EXT"):          # the C external [wfs.spkcalc] in front of the abstraction (ext/wfs.spkcalc/tests)
        build_ext(tmp)
    groups = {}
    for c in gen(ncase, seed):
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
                errs, deg = rel_errors(c, got[tag])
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
