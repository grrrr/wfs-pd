#!/usr/bin/env python3
"""WFS setup generator (stdlib only, runs on a Raspberry Pi as well).

Turns a JSON description of the loudspeaker arrays into
  * <name>.wfs.txt   -- Pd message file, loaded at run time by the scalable system
  * <name>.conf.pd   -- the same as an hvcc-safe abstraction (msg box + loadbang)
  * <name>.svg       -- top view of the layout (positions, normals, weights, taper)
and, with `core`, a fixed-size patch for N sources (hvcc compatible):
  * <name>.voice~.pd -- one source with M taps (M signal outlets)
  * <name>.core~.pd  -- N voices + configuration, N signal inlets, M outlets
  * <name>.main.pd   -- adc~ -> core~ -> dac~ with @hv_param receivers

    python3 tools/wfsgen.py config  examples/setups/rect64.json
    python3 tools/wfsgen.py core    examples/setups/ring16.json --sources 4

See doc/setup-format.md for the JSON format.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pdpatch import Patch  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "lib")


# ------------------------------------------------------------------ vectors

def sub(a, b): return [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
def add(a, b): return [a[0] + b[0], a[1] + b[1], a[2] + b[2]]
def mul(a, s): return [a[0] * s, a[1] * s, a[2] * s]
def dot(a, b): return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
def norm(a): return math.sqrt(dot(a, a))
def dist(a, b): return norm(sub(a, b))


def unit(a, fallback=(0.0, 1.0, 0.0)):
    n = norm(a)
    return [a[0] / n, a[1] / n, a[2] / n] if n > 1e-12 else list(fallback)


def p3(v):
    v = list(v) + [0.0] * (3 - len(v))
    return [float(v[0]), float(v[1]), float(v[2])]


# ------------------------------------------------------------------ geometry

class Spk:
    def __init__(self, pos, normal=None, weight=None, gain_db=0.0, channel=None, array=0):
        self.pos = p3(pos)
        self.normal = p3(normal) if normal is not None else None
        self.weight = weight          # spacing weight (m in 2.5D, m^2 in 3D)
        self.taper = 1.0
        self.gain_db = gain_db
        self.channel = channel
        self.array = array


def _expand_array(a: dict, idx: int) -> tuple[list, bool, bool]:
    """-> (speakers, is_contour, closed)"""
    t = a.get("type", "points")
    g = float(a.get("gain", 0.0))
    if t == "line":
        s, e, n = p3(a["start"]), p3(a["end"]), int(a["n"])
        pts = [add(s, mul(sub(e, s), i / (n - 1))) if n > 1 else s for i in range(n)]
        return [Spk(p, gain_db=g, array=idx) for p in pts], True, False
    if t in ("polygon", "polyline"):
        cs = [p3(c) for c in a["corners"]]
        closed = t == "polygon" or a.get("closed", False)
        sp = float(a["spacing"])
        edges = list(zip(cs, cs[1:] + ([cs[0]] if closed else [])))
        pts = []
        for k, (c0, c1) in enumerate(edges):
            L = dist(c0, c1)
            n = max(1, round(L / sp))
            if closed or a.get("inset", True):
                # speakers centred on the edge, half a step from each corner
                pts += [add(c0, mul(sub(c1, c0), (i + 0.5) / n)) for i in range(n)]
            else:
                last = k == len(edges) - 1
                pts += [add(c0, mul(sub(c1, c0), i / n)) for i in range(n + (1 if last else 0))]
        return [Spk(p, gain_db=g, array=idx) for p in pts], True, closed
    if t == "circle":
        n, r = int(a["n"]), float(a["radius"])
        c = p3(a.get("center", [0, 0, 0]))
        a0 = math.radians(float(a.get("start_az", 0.0)))
        span = math.radians(float(a.get("span", 360.0)))
        closed = abs(span - 2 * math.pi) < 1e-9
        step = span / n if closed else span / max(n - 1, 1)
        pts = []
        for i in range(n):
            az = a0 + i * step
            pts.append(add(c, [-math.sin(az) * r, math.cos(az) * r, 0.0]))
        return [Spk(p, gain_db=g, array=idx) for p in pts], True, closed
    if t in ("module", "modules", "module_ring"):
        # array modules (bars of n equally spaced speakers), placed by centre and facing direction
        # (azimuth the speakers radiate to, deg; 0 = +y, ccw positive)
        n, sp = int(a["n"]), float(a["spacing"])
        if t == "module":
            places = [(p3(a["center"]), float(a["facing"]))]
        elif t == "modules":
            places = [(p3(m["center"]), float(m["facing"])) for m in a["placements"]]
        else:  # k modules on a regular polygon, facing the centre
            k, R = int(a["count"]), float(a["radius"])
            c = p3(a.get("center", [0, 0, 0]))
            a0 = float(a.get("start_az", 0.0))
            places = []
            for m in range(k):
                az = math.radians(a0 + 360.0 * m / k)
                places.append((add(c, [-math.sin(az) * R, math.cos(az) * R, 0.0]), math.degrees(az) + 180.0))
        # stacked rows, e.g. [{"z": 0, "shift": 0}, {"z": 0.1, "shift": 0.055}]: drivers of all rows are
        # interleaved along the bar, so in 2.5D they form one array with a fraction of the spacing
        rows = a.get("rows", [{"z": 0.0, "shift": 0.0}])
        groups = []
        for cen, facing in places:
            f = math.radians(facing)
            axis = [math.cos(f), math.sin(f), 0.0]  # perpendicular to facing, left-to-right seen from the front
            bar = []
            for row in rows:
                for i in range(n):
                    u = (i - (n - 1) / 2) * sp + float(row.get("shift", 0.0))
                    bar.append((u, add(add(cen, mul(axis, u)), [0.0, 0.0, float(row.get("z", 0.0))])))
            groups.append([Spk(q, gain_db=g, array=idx) for _, q in sorted(bar, key=lambda t: t[0])])
        return groups, True, False
    if t == "points":
        pos = a["positions"]
        nrm = a.get("normals")
        w = a.get("weights")
        spk = [Spk(p, nrm[i] if nrm else None, w[i] if w else None, g, array=idx) for i, p in enumerate(pos)]
        return spk, bool(a.get("contour", False)), bool(a.get("closed", False))
    if t == "sphere":  # quasi-uniform (Fibonacci) sphere / dome
        n, r = int(a["n"]), float(a["radius"])
        c = p3(a.get("center", [0, 0, 0]))
        zmin = float(a.get("min_el", -90.0))
        pts = []
        golden = math.pi * (3 - math.sqrt(5))
        zlo = math.sin(math.radians(zmin))
        for i in range(n):
            z = 1 - (i + 0.5) / n * (1 - zlo)
            rr = math.sqrt(max(1 - z * z, 0))
            pts.append(add(c, [rr * math.cos(golden * i) * r, rr * math.sin(golden * i) * r, z * r]))
        return [Spk(p, gain_db=g, array=idx) for p in pts], False, False
    raise ValueError(f"unknown array type {t!r}")


def _join_contours(contours: list, tol_factor: float) -> list:
    """Join open contours whose end points are adjacent (e.g. walls of a room)."""
    def spacing_at(c, end):
        if len(c["spk"]) < 2:
            return 0.0
        a, b = (c["spk"][-1], c["spk"][-2]) if end else (c["spk"][0], c["spk"][1])
        return dist(a.pos, b.pos)

    changed = True
    while changed:
        changed = False
        for i, a in enumerate(contours):
            if a["closed"] or not a["joinable"]:
                continue
            for j, b in enumerate(contours):
                if b["closed"] or not b["joinable"]:
                    continue
                tol = tol_factor * max(spacing_at(a, True), spacing_at(b, False), 1e-6)
                if i == j:
                    if len(a["spk"]) > 2 and dist(a["spk"][-1].pos, a["spk"][0].pos) <= tol:
                        a["closed"] = True
                        changed = True
                    continue
                for rev in (False, True):
                    bs = b["spk"][::-1] if rev else b["spk"]
                    tol = tol_factor * max(spacing_at(a, True), dist(bs[0].pos, bs[1].pos) if len(bs) > 1 else 0, 1e-6)
                    if dist(a["spk"][-1].pos, bs[0].pos) <= tol:
                        a["spk"] = a["spk"] + bs
                        contours.pop(j)
                        changed = True
                        break
                if changed:
                    break
            if changed:
                break
    return contours


def _split_gaps(c: dict, gap: float) -> list:
    s = c["spk"]
    if len(s) < 3:
        return [c]
    d = [dist(s[i].pos, s[i + 1].pos) for i in range(len(s) - 1)]
    if c["closed"]:
        d.append(dist(s[-1].pos, s[0].pos))
    med = statistics.median(d)
    cuts = [i for i, x in enumerate(d) if x > gap * med]
    if not cuts:
        return [c]
    if c["closed"]:
        k = cuts[0] + 1  # rotate so that the first gap is at the end
        s = s[k:] + s[:k]
        d = d[k:] + d[:k]
        cuts = [i for i, x in enumerate(d) if x > gap * med]
    out, start = [], 0
    for i in cuts:
        if i + 1 > start:
            out.append({"spk": s[start:i + 1], "closed": False, "joinable": False, "taper": c["taper"]})
        start = i + 1
    if start < len(s):
        out.append({"spk": s[start:], "closed": False, "joinable": False, "taper": c["taper"]})
    return out


def build_setup(spec: dict) -> dict:
    dim3 = str(spec.get("dim", "2.5D")).upper() in ("3D", "3")
    ref = p3(spec.get("ref", [0, 0, 0]))
    c = float(spec.get("c", 343.0))
    taper_def = float(spec.get("taper", 0.0))
    gap = float(spec.get("gap", 2.5))
    contours, clouds, spks = [], [], []
    ch = 1
    for k, a in enumerate(spec["arrays"]):
        s, is_contour, closed = _expand_array(a, k)
        groups = s if s and isinstance(s[0], list) else [s]  # modules: one contour per bar
        s = [sp for grp in groups for sp in grp]
        chans = a.get("channels")
        for i, sp in enumerate(s):
            if isinstance(chans, list):
                sp.channel = int(chans[i])
            elif chans is not None:
                sp.channel = int(chans) + i
            else:
                sp.channel = ch + i
        ch = max(sp.channel for sp in s) + 1
        spks += s
        if is_contour:
            for grp in groups:
                contours.append({"spk": grp, "closed": closed, "joinable": a.get("join", True) and not closed,
                                 "taper": float(a.get("taper", taper_def))})
        else:
            clouds.append(s)
    def proj(v):  # 2.5D: geometry in the horizontal plane
        return [v[0], v[1], 0.0] if not dim3 else v

    global dist
    dist3 = dist
    if not dim3:  # contour distances (spacing, weights, taper, joins, gaps) in the horizontal projection
        def dist(a, b):
            return dist3(proj(a), proj(b))
    contours = _join_contours(contours, float(spec.get("join_tolerance", 1.6)))
    contours = [part for cc in contours for part in _split_gaps(cc, gap)]

    spacings = []
    for cc in contours:
        s = cc["spk"]
        n = len(s)
        for i, sp in enumerate(s):
            prev = s[i - 1] if (i > 0 or cc["closed"]) else None
            nxt = s[(i + 1) % n] if (i < n - 1 or cc["closed"]) else None
            dp = dist(sp.pos, prev.pos) if prev else None
            dn = dist(sp.pos, nxt.pos) if nxt else None
            if dp is not None and dn is not None:
                ds = 0.5 * (dp + dn)
            else:
                ds = dp if dp is not None else (dn if dn is not None else 1.0)
            spacings.append(ds)
            if sp.weight is None:
                sp.weight = ds * (float(spec.get("cell_height", ds)) if dim3 else 1.0)
            if sp.normal is None:
                a = (prev or sp).pos
                b = (nxt or sp).pos
                tng = unit(proj(sub(b, a)), (1.0, 0.0, 0.0))
                v = proj(sub(ref, sp.pos))
                nn = sub(v, mul(tng, dot(v, tng)))
                if norm(nn) < 1e-9:  # reference on the array line: perpendicular in xy
                    nn = [-tng[1], tng[0], 0.0]
                sp.normal = unit(nn)
        # taper at open ends (half Hann over taper length, measured along the contour)
        L = cc["taper"]
        if L > 0 and not cc["closed"] and n > 1:
            arc = [0.0]
            for i in range(1, n):
                arc.append(arc[-1] + dist(s[i - 1].pos, s[i].pos))
            half0 = 0.5 * dist(s[0].pos, s[1].pos)
            half1 = 0.5 * dist(s[-1].pos, s[-2].pos)
            for i, sp in enumerate(s):
                e = min(arc[i] + half0, arc[-1] - arc[i] + half1)
                sp.taper = math.sin(0.5 * math.pi * min(e / L, 1.0)) ** 2
    for cl in clouds:
        for sp in cl:
            if sp.normal is None:
                sp.normal = unit(sub(ref, sp.pos))
            if sp.weight is None:
                d = sorted(dist(sp.pos, o.pos) for o in cl if o is not sp)[:4]
                h = statistics.mean(d) if d else 1.0
                spacings.append(h)
                sp.weight = h * h if dim3 else h
    med_sp = statistics.median(spacings) if spacings else 0.2

    # hull planes: inside = in front of every speaker
    planes = []
    for sp in spks:
        n = unit(proj(sp.normal)) if not dim3 else unit(sp.normal)
        d = dot(n, sp.pos)
        for q in planes:
            if dot(q[0], n) > math.cos(math.radians(1.0)) and abs(q[1] - d) < 0.01:
                break
        else:
            planes.append((n, d))
    maxhull = int(spec.get("max_hull", 64))
    if len(planes) > maxhull:
        stride = len(planes) / maxhull
        planes = [planes[int(i * stride)] for i in range(maxhull)]

    dist = dist3
    pf = spec.get("prefilter", {})
    pftype = pf.get("type", "auto")
    pftype = {"off": 0, "2.5D": 1, "3D": 2}.get(pftype, 2 if dim3 else 1)
    flo = float(pf.get("flo", 100.0))
    fhi = pf.get("fhi", "auto")
    fhi = c / (2 * med_sp) if fhi == "auto" else float(fhi)
    K = 1000.0 / c
    lat = spec.get("latency", "auto")
    if lat == "auto":
        dmax = max((dist(a.pos, b.pos) for a in spks for b in spks), default=0.0)
        rmax = max((dist(a.pos, ref) for a in spks), default=0.0)
        lat = math.ceil(K * max(dmax, 2 * rmax) + 1.0)
    rmin = spec.get("rmin", "auto")
    if rmin == "auto":
        rref = statistics.median(dist(sp.pos, ref) for sp in spks)
        rmin = round(min(2.0 * med_sp, 0.3 * rref), 4)
    else:
        rmin = float(rmin)
    maxdist = float(spec.get("max_source_distance", 100.0))
    return {
        "name": spec.get("name", "wfs"),
        "spk": spks, "contours": contours, "planes": planes,
        "c": c, "ref": ref, "dim": 1 if dim3 else 0, "d0": float(lat), "rmin": rmin,
        "pf": (pftype, flo, round(fhi, 1)), "hyst": float(spec.get("hysteresis", 0.2)),
        "fsoft": float(spec.get("focus_softness", 0.1)), "spacing": med_sp,
        "maxdelay": int(math.ceil(float(lat) + K * maxdist)),
    }


# ------------------------------------------------------------------ outputs

def fmt(x):
    return f"{x:.6g}"


def config_messages(S: dict) -> list[str]:
    m = [f"nspk {len(S['spk'])}", f"c {fmt(S['c'])}", "ref " + " ".join(fmt(v) for v in S["ref"]),
         f"dim {S['dim']}", f"d0 {fmt(S['d0'])}", f"rmin {fmt(S['rmin'])}",
         "pf " + " ".join(fmt(v) for v in S["pf"]), f"hyst {fmt(S['hyst'])}", f"fsoft {fmt(S['fsoft'])}"]
    for i, sp in enumerate(S["spk"]):
        w = sp.weight * sp.taper * 10 ** (sp.gain_db / 20)
        m.append(f"spk {i} " + " ".join(fmt(v) for v in sp.pos + sp.normal) + f" {fmt(w)}")
    for i, sp in enumerate(S["spk"]):
        m.append(f"out {i} {sp.channel}")
    m.append(f"nhull {len(S['planes'])}")
    for k, (n, d) in enumerate(S["planes"]):
        m.append(f"hull {k} " + " ".join(fmt(v) for v in n) + f" {fmt(d)}")
    m.append("done")
    return m


def write_txt(S, path):
    with open(path, "w") as f:
        # Pd [text] ends messages at ';' (not at newlines) -- comment lines need one too
        f.write(f"# WFS setup {S['name']} with {len(S['spk'])} speakers - generated by tools/wfsgen.py;\n")
        for line in config_messages(S):
            f.write(line + ";\n")


def write_conf_pd(S, path):
    p = Patch(500, 200)
    p.comment(10, 10, f"{S['name']}.conf <namespace>: {len(S['spk'])} speakers -- generated by tools/wfsgen.py")
    inl = p.obj(10, 40, "inlet")
    lb = p.obj(70, 40, "loadbang")
    msgs = [m for m in config_messages(S) if not m.startswith(("out ", "in "))]
    mb = p.msg(10, 80, ", ".join(msgs))
    s = p.obj(10, 150, "s $1-cfg")
    p.connect(inl, 0, mb, 0)
    p.connect(lb, 0, mb, 0)
    p.connect(mb, 0, s, 0)
    p.save(path)


def write_svg(S, path, scale=80):
    xs = [sp.pos[0] for sp in S["spk"]] + [S["ref"][0]]
    ys = [sp.pos[1] for sp in S["spk"]] + [S["ref"][1]]
    x0, x1, y0, y1 = min(xs) - 1, max(xs) + 1, min(ys) - 1, max(ys) + 1
    W, H = (x1 - x0) * scale, (y1 - y0) * scale

    def X(x): return (x - x0) * scale
    def Y(y): return (y1 - y) * scale
    wmax = max(sp.weight for sp in S["spk"])
    el = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.0f}" height="{H:.0f}" '
          f'font-family="sans-serif" font-size="9">',
          f'<rect width="100%" height="100%" fill="white"/>']
    for n, d in S["planes"]:  # hull lines (2D)
        t = [-n[1], n[0]]
        px, py = n[0] * d, n[1] * d
        L = 50
        el.append(f'<line x1="{X(px - t[0] * L):.1f}" y1="{Y(py - t[1] * L):.1f}" x2="{X(px + t[0] * L):.1f}" '
                  f'y2="{Y(py + t[1] * L):.1f}" stroke="#ddd" stroke-width="0.5"/>')
    for i, sp in enumerate(S["spk"]):
        x, y = X(sp.pos[0]), Y(sp.pos[1])
        r = 2 + 4 * sp.weight / wmax
        shade = int(255 * (1 - sp.taper))
        el.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="rgb({shade},{shade},255)" stroke="#225"/>')
        el.append(f'<line x1="{x:.1f}" y1="{y:.1f}" x2="{x + sp.normal[0] * 12:.1f}" y2="{y - sp.normal[1] * 12:.1f}" stroke="#c33"/>')
        el.append(f'<text x="{x + 5:.1f}" y="{y - 5:.1f}" fill="#666">{i}</text>')
    rx, ry = X(S["ref"][0]), Y(S["ref"][1])
    el.append(f'<path d="M{rx - 5},{ry} L{rx + 5},{ry} M{rx},{ry - 5} L{rx},{ry + 5}" stroke="black"/>')
    el.append(f'<text x="4" y="12">{S["name"]}: {len(S["spk"])} spk, {len(S["planes"])} hull planes, '
              f'latency {S["d0"]:g} ms, rmin {S["rmin"]:g} m, prefilter {S["pf"]} '
              f'(circle size = weight, fill = taper, red = normal)</text>')
    el.append("</svg>")
    with open(path, "w") as f:
        f.write("\n".join(el))


def write_core(S, outdir, nsrc, namespace="wfs"):
    name, M = S["name"], len(S["spk"])
    # voice: one source, M taps
    p = Patch(1200, 400)
    p.comment(10, 10, f"{name}.voice~ <namespace> <source-index> -- generated: 1 source x {M} taps")
    ain = p.obj(10, 40, "inlet~")
    cin = p.obj(80, 40, "inlet")
    src = p.obj(10, 80, f"wfs.src~ $1 $2 {S['maxdelay']}")
    p.connect(ain, 0, src, 0)
    p.connect(cin, 0, src, 1)
    # NB: Pd/hvcc order outlets by x position -> strictly increasing x
    for j in range(M):
        t = p.obj(10 + (j % 16) * 75, 130 + (j // 16) * 40, f"wfs.tap~ $1 {j} $2")
        o = p.obj(10 + 60 * j, 140 + (M // 16 + 1) * 40, "outlet~")
        p.connect(t, 0, o, 0)
    p.save(os.path.join(outdir, f"{name}.voice~.pd"))

    # core: N voices
    p = Patch(1200, 600)
    p.comment(10, 10, f"{name}.core~ <namespace> -- generated: {nsrc} sources x {M} speakers. control: <source> <message...>")
    ains = [p.obj(10 + 70 * i, 40, "inlet~") for i in range(nsrc)]
    cin = p.obj(10 + 70 * nsrc, 40, "inlet")
    rt = p.obj(10 + 70 * nsrc, 70, "route " + " ".join(str(i) for i in range(nsrc)))
    p.connect(cin, 0, rt, 0)
    p.obj(10, 300, f"wfs.config $1 {M} {max(len(S['planes']), 1)}")
    p.obj(200, 300, f"{name}.conf $1")
    outs = [p.obj(10 + 60 * j, 400, "outlet~") for j in range(M)]  # x order = outlet order
    for i in range(nsrc):
        v = p.obj(10 + 150 * i, 150, f"{name}.voice~ $1 {i}")
        p.connect(ains[i], 0, v, 0)
        p.connect(rt, i, v, 1)
        for j in range(M):
            p.connect(v, j, outs[j], 0)
    p.save(os.path.join(outdir, f"{name}.core~.pd"))

    # main: adc~ -> core~ -> dac~, with hvcc parameters
    p = Patch(1000, 600)
    rel = os.path.relpath(LIB, outdir)
    p.obj(10, 10, f"declare -path {rel}")
    p.comment(200, 10, f"{name}.main -- generated top level patch (Pd and hvcc: hvcc {name}.main.pd -p {rel})")
    adc = p.obj(10, 50, "adc~ " + " ".join(str(i + 1) for i in range(nsrc)))
    core = p.obj(10, 300, f"{name}.core~ {namespace}")
    dac = p.obj(10, 400, "dac~ " + " ".join(str(sp.channel) for sp in S["spk"]))
    for i in range(nsrc):
        p.connect(adc, i, core, i)
    for j in range(M):
        p.connect(core, j, dac, j)
    params = [("x", -20, 20, 0), ("y", -20, 20, 2), ("z", -10, 10, 0), ("gain", -60, 12, 0), ("type", 0, 3, 0)]
    for i in range(nsrc):
        for k, (pn, lo, hi, dflt) in enumerate(params):
            x = 200 + 90 * k
            y = 50 + 60 * i
            r = p.obj(x, y, f"r src{i}_{pn} @hv_param {lo} {hi} {dflt}")
            m = p.msg(x, y + 25, f"{i} {pn} $1")
            p.connect(r, 0, m, 0)
            p.connect(m, 0, core, nsrc)
    p.save(os.path.join(outdir, f"{name}.main.pd"))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["config", "core"])
    ap.add_argument("spec", help="setup description (JSON)")
    ap.add_argument("-o", "--outdir", help="output directory (default: build/<name>)")
    ap.add_argument("-n", "--sources", type=int, default=4, help="number of sources (core)")
    ap.add_argument("--namespace", default="wfs", help="namespace of all send/receive names (core main patch)")
    a = ap.parse_args(argv)
    with open(a.spec) as f:
        spec = json.load(f)
    S = build_setup(spec)
    out = a.outdir or os.path.join(ROOT, "build", S["name"])
    os.makedirs(out, exist_ok=True)
    write_txt(S, os.path.join(out, f"{S['name']}.wfs.txt"))
    write_conf_pd(S, os.path.join(out, f"{S['name']}.conf.pd"))
    write_svg(S, os.path.join(out, f"{S['name']}.svg"))
    if a.mode == "core":
        write_core(S, out, a.sources, a.namespace)
    print(f"{S['name']}: {len(S['spk'])} speakers, {len(S['contours'])} contours, {len(S['planes'])} hull planes, "
          f"spacing {S['spacing']:.3f} m, latency {S['d0']:g} ms, rmin {S['rmin']:g} m, "
          f"prefilter {S['pf']}, maxdelay {S['maxdelay']} ms -> {out}")


if __name__ == "__main__":
    main()
