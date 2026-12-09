#!/usr/bin/env python3
"""The [wfs.vbap] external against its abstraction lib/wfs.vbap.pd (and tools/wfsmodel.vbap_gains is the reference of both).

    python3 vbaptest.py     (PD=/path/to/pd, PDINCLUDE=dir of m_pd.h; in the Docker image: tests/docker/run.sh python3 ...)

Builds the external into a temporary folder, copies the abstraction there as wfs.vbap-abs.pd and runs one Pd batch with
random setups (ring / open arrays, stacked rows, sources inside / outside / plane waves, off-centre sweet spots, inactive
hybrid): the values vbon vb vaL vaR vkl vkr vKc of source 0 (external) and 1 (abstraction) must agree."""
import glob, math, os, platform, random, shutil, subprocess, sys, tempfile

here = os.path.dirname(os.path.abspath(__file__))
EXT = os.path.join(here, "..")
LIB = os.path.join(here, "..", "..", "..", "lib")
PD = os.environ.get("PD") or (sorted(glob.glob("/Applications/Pd-0.5*.app/Contents/Resources/bin/pd")) or ["pd"])[-1]
NS = "t"
GLOB = ["hyb_act", "hyb_m", "dim", "sweet_x", "sweet_y", "hpf"]
SRC = ["ssig", "tx", "ty", "ta"]
OUT = ["vbon", "vb", "vaL", "vaR", "vkl", "vkr", "vKc"]


def include_dir():
    for d in (os.environ.get("PDINCLUDE"), os.path.join(os.path.dirname(PD), "..", "src"),
              os.path.join(os.path.dirname(PD), "..", "include", "pd"), "/usr/local/include/pd", "/usr/include/pd"):
        if d and os.path.exists(os.path.join(d, "m_pd.h")):
            return d
    sys.exit("m_pd.h not found (set PDINCLUDE)")


def build(tmp):
    if platform.system() == "Darwin":
        cmd = ["cc", "-O2", "-bundle", "-undefined", "dynamic_lookup", "-o", os.path.join(tmp, "wfs.vbap.pd_darwin")]
    else:
        cmd = ["cc", "-O2", "-shared", "-fPIC", "-o", os.path.join(tmp, "wfs.vbap.pd_linux")]
    subprocess.run(cmd + ["-I", include_dir(), os.path.join(EXT, "wfs.vbap.c"), "-lm"], check=True)
    shutil.copy(os.path.join(LIB, "wfs.vbap.pd"), os.path.join(tmp, "wfs.vbap-abs.pd"))


def cases(rnd):
    out = []
    for k in range(80):
        kind = k % 8
        n = rnd.choice([4, 8, 16, 32])
        r = rnd.uniform(1.5, 5.0)
        if kind in (0, 1, 2, 3):     # a ring (kind 1, 3: open arc; kind 2: stacked rows)
            span = 2 * math.pi if kind in (0, 2) else rnd.uniform(1.0, 4.0)
            a0 = rnd.uniform(-3, 3)
            pts = [(r * math.cos(a0 + span * i / n), r * math.sin(a0 + span * i / n)) for i in range(n)]
            if kind == 2:
                pts += [(0.5 * x, 0.5 * y) for x, y in pts[:n // 2]] + [(1.5 * x, 1.5 * y) for x, y in pts[:n // 3]]
        elif kind == 4:              # a line
            pts = [(-r + 2 * r * i / (n - 1), -r) for i in range(n)]
        elif kind == 5:              # a speaker at the centre / sweet spot among others
            pts = [(r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n)) for i in range(n)] + [(0.0, 0.0)]
        else:                        # random
            pts = [(rnd.uniform(-r, r), rnd.uniform(-r, r)) for _ in range(n)]
        sw = (0.0, 0.0) if k % 3 else (rnd.uniform(-1, 1), rnd.uniform(-1, 1))
        plane = k % 5 == 0
        ssig = 0 if plane else rnd.choice([1, 1, 1, -1])
        tx, ty = rnd.uniform(-8, 8), rnd.uniform(-8, 8)
        if k % 7 == 3:
            tx, ty = sw[0] + 0.2, sw[1] - 0.1          # inside the 0.5 m fade
        if k % 11 == 5:                                # exactly on a speaker's direction
            tx, ty = 3 * pts[0][0], 3 * pts[0][1]
        out.append(dict(pts=pts, glob=[0 if k % 13 == 12 else 1, 1 if k % 17 else 2, 0, sw[0], sw[1], rnd.uniform(1, 4)],
                        src=[ssig, tx, ty, rnd.uniform(0.2, 2)]))
    return out


def main():
    rnd = random.Random(7)
    cs = cases(rnd)
    import contextlib
    keep = os.environ.get("VBDIR")
    if keep: os.makedirs(keep, exist_ok=True)
    with (contextlib.nullcontext(keep) if keep else tempfile.TemporaryDirectory()) as tmp:
        build(tmp)
        for i, c in enumerate(cs):
            open(os.path.join(tmp, f"vpos{i}.txt"), "w").write("".join(f"{x:.9g} {y:.9g};\n" for x, y in c["pts"]))
        # settable values (r set_<name> -> v) and the dump of the outputs of both objects
        lines = ["#N canvas 0 0 800 600 12;"]
        objs = []

        def obj(txt):
            lines.append(f"#X obj 10 {10 + 20 * len(objs)} {txt};")
            objs.append(txt)
            return len(objs) - 1
        conns = []
        for n in GLOB:
            a, b = obj(f"r set_{n}"), obj(f"v {NS}_{n}")
            conns.append((a, b))
        for s in (0, 1):
            for n in SRC:
                a, b = obj(f"r set_{n}"), obj(f"v {NS}_{s}_{n}")
                conns.append((a, b))
        obj(f"text define {NS}_vpos")
        tdef = len(objs) - 1
        rl = obj("r loadvpos")
        lt = obj("list trim")
        conns += [(rl, lt), (lt, tdef)]
        ext, absr = obj(f"wfs.vbap {NS} 0"), obj(f"wfs.vbap-abs {NS} 1")
        rb0 = obj("r go")
        rb = obj("t b")
        conns += [(rb0, rb), (rb, ext), (rb, absr)]
        rd0 = obj("r dump")
        rd = obj("t b")
        conns.append((rd0, rd))
        rm = obj("r mark")
        pm = obj("print M")
        conns.append((rm, pm))
        for tag, s in (("E", 0), ("A", 1)):
            for n in OUT:
                v = obj(f"v {NS}_{s}_{n}")
                p = obj(f"print {tag}_{n}")
                conns += [(rd, v), (v, p)]
        parts = []
        for i, c in enumerate(cs):
            parts.append(f"mark {i}")
            parts.append(f"loadvpos read -c {os.path.join(tmp, f'vpos{i}.txt')}")
            for n, val in zip(GLOB, c["glob"]):
                parts.append(f"set_{n} {val:.9g}")
            for n, val in zip(SRC, c["src"]):
                parts.append(f"set_{n} {val:.9g}")
            parts += ["go bang", "dump bang"]
        start = len(objs)
        lines.append("#X msg 400 10 \\; " + " \\; ".join(parts) + ";")
        lines.append("#X obj 400 400 loadbang;")
        lines.append("#X obj 400 430 del 800;")
        lines.append("#X msg 400 460 \\; pd quit;")
        for a, b in conns:
            lines.append(f"#X connect {a} 0 {b} 0;")
        # msg = object index len(objs), loadbang +1, del +2, quit +3
        lines.append(f"#X connect {start + 1} 0 {start} 0;")
        lines.append(f"#X connect {start + 1} 0 {start + 2} 0;")
        lines.append(f"#X connect {start + 2} 0 {start + 3} 0;")
        pf = os.path.join(tmp, "t.pd")
        open(pf, "w").write("\n".join(lines) + "\n")
        if os.environ.get("VBKEEP"): shutil.copy(pf, os.environ["VBKEEP"])
        r = subprocess.run([PD, "-nogui", "-noaudio", "-stderr", "-path", tmp, "-path", LIB, pf], capture_output=True, text=True, timeout=120)
        out = r.stdout + r.stderr
    if os.environ.get("VBDEBUG"): print("\n".join(l for l in out.splitlines() if not l.startswith("M:"))[:3000])
    if "couldn't create" in out:
        print("FAIL: object not created:\n" + out)
        sys.exit(1)
    got = {"E": [], "A": []}
    cur = -1
    for ln in out.splitlines():
        if ln.startswith("M: "):
            cur = int(float(ln[3:]))
            for k in got:
                got[k].append({})
        elif ln[:2] in ("E_", "A_") and cur >= 0:
            name, val = ln.split(": ")
            got[name[0]][cur][name[2:]] = float(val)
    bad = 0
    for i in range(len(cs)):
        e, a = got["E"][i], got["A"][i]
        # the other values are stale (unused) while vbon = 0
        keys = OUT[:1] if a.get("vbon", 0) == 0 else OUT
        for n in keys:
            if abs(e.get(n, math.nan) - a.get(n, math.nan)) > 1e-4 * max(1.0, abs(a.get(n, 0))):
                bad += 1
                print(f"case {i} {n}: ext {e.get(n)} abs {a.get(n)}")
    act = [a for a in got["A"] if a.get("vbon") == 1]
    print(f"{len(act)}/{len(cs)} cases active, {sum(1 for a in act if a['vkr'] > 0)} with a pair, {sum(1 for a in act if a['vb'] == 1)} with vb = 1")
    print("vbaptest:", "ok" if not bad and len(got["E"]) == len(cs) else f"FAILED ({bad} differences, {len(got['E'])}/{len(cs)} cases)")
    sys.exit(0 if not bad and len(got["E"]) == len(cs) else 1)


main()
