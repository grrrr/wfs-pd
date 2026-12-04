#!/usr/bin/env python3
"""WFS setup generator (stdlib only, runs on a Raspberry Pi as well).

Turns a JSON description of the loudspeaker arrays into
  * <name>.wfs.txt   -- Pd message file, loaded at run time by [wfs~] (load <file>)
(tools/viewer/index.html shows the layout in a browser)

    python3 tools/wfsgen.py config setups/*.json     (writes setups/<name>.wfs.txt)

See doc/setup-format.md for the JSON format.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import statistics

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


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
        self.sub = False              # subwoofer (an array with "role": "sub")
        self.trim = 0.0               # subwoofer delay trim [ms]
        self.latency = 0.0            # array speaker: measured latency of its own chain [ms] ("latency" of its array)
        self.dly = 0.0                # array speaker: delay offset [ms] = slowest latency - own (aligns all speakers)
        self.dir_a = 1.0              # subwoofer directivity a + (1 - a) cos(theta) around the normal (1: omni)
        self.facing = None            # subwoofer: "facing" azimuth as a vector (else the normal / towards ref)
        self.dcomp = 1.0              # subwoofer: 1 / directivity towards ref (folded into the weight)


# first-order directivity patterns D = a + (1 - a) cos(theta) of the subwoofers ("directivity": name or a)
PATTERNS = {"omni": 1.0, "cardioid": 0.5, "supercardioid": 0.37, "hypercardioid": 0.25}


def hybrid_spec(h, fhi: float):
    """The setup's "hybrid" key: {"freq": "auto" (the prefilter's upper corner) or Hz, "radius": 0.25,
    "mode": "vbap" or "window"}; any dict (also {}) enables it."""
    if h is None or h is False:
        return None
    h = {} if h is True else h
    fr = h.get("freq", "auto")
    mode = h.get("mode", "vbap")
    if mode not in ("window", "vbap"):
        raise ValueError(f"hybrid mode {mode}: window or vbap")
    return (fhi if fr == "auto" else float(fr), float(h.get("radius", 0.25)), 1 if mode == "vbap" else 0)


def pan_b(v) -> float:
    b = float(v)
    if not 0.0 <= b <= 1.0:
        raise ValueError(f"crossover pan {v}: must lie in 0..1")
    return b


def directivity_a(v) -> float:
    a = PATTERNS[v] if isinstance(v, str) else float(v)
    if not 0.0 <= a <= 1.0:
        raise ValueError(f"directivity {v}: a must lie in 0..1")
    return a


def _expand_array(a: dict, idx: int) -> tuple[list, bool, bool]:
    """-> (speakers, is_contour, closed)"""
    t = a.get("type", "points")
    g = a.get("gain", 0.0)
    g = 0.0 if isinstance(g, list) else float(g)  # a list (one per speaker) is applied after the expansion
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
        if "delay" in a:
            raise ValueError(f"array {k}: \"delay\" was renamed \"latency\" (the speakers' own latency)")
        if isinstance(a.get("gain"), list):  # trim [dB] per speaker (measured sensitivities)
            if len(a["gain"]) != len(s):
                raise ValueError(f"array {k}: gain has {len(a['gain'])} values for {len(s)} speakers")
            for i, sp in enumerate(s):
                sp.gain_db = float(a["gain"][i])
        if a.get("latency") is not None:
            lt = a["latency"]  # measured latency [ms] of the array's speakers (subs too): a number, or one per speaker
            if isinstance(lt, list) and len(lt) != len(s):
                raise ValueError(f"array {k}: latency has {len(lt)} values for {len(s)} speakers")
            for i, sp in enumerate(s):
                sp.latency = float(lt[i] if isinstance(lt, list) else lt)
        if a.get("role", "array") == "sub":
            # subwoofers: not part of the WFS geometry (spacing, weights, normals, hull), see sub_tap in
            # wfsmodel.py; they count for the latency
            fc = a.get("facing")
            for sp in s:
                sp.sub = True
                sp.dir_a = directivity_a(a.get("directivity", "omni"))
                if fc is not None:
                    f = math.radians(float(fc))
                    sp.facing = [-math.sin(f), math.cos(f), 0.0]
            continue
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
    subs = [sp for sp in spks if sp.sub]
    for sp in subs:
        # weight = the share of each sub (times its trim gain in config_messages); normal = where it radiates to:
        # explicit normals, else "facing", else towards ref.  A directional sub (dir_a < 1) is compensated for its
        # pattern towards ref (dcomp = 1 / D, |D| at least 0.1: at most +20 dB), so the subs still give A at ref (sub_tap in
        # wfsmodel.py); the factor goes into the weight that Pd gets, Pd itself needs nothing new.  D < 0 (the
        # rear lobe of a super- or hypercardioid towards ref) keeps its sign: the compensation inverts the polarity.
        tr = unit(sub(ref, sp.pos))
        sp.weight = 1.0 / len(subs)
        sp.normal = unit(sp.normal) if sp.normal is not None else sp.facing or tr
        D = sp.dir_a + (1.0 - sp.dir_a) * dot(sp.normal, tr)
        sp.dcomp = 1.0 / math.copysign(max(abs(D), 0.1), D)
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
        if sp.sub:
            continue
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
        rref = statistics.median(dist(sp.pos, ref) for sp in spks if not sp.sub)
        rmin = round(min(2.0 * med_sp, 0.3 * rref), 4)
    else:
        rmin = float(rmin)
    maxdist = float(spec.get("max_source_distance", 100.0))
    # measured speaker latencies: every speaker is delayed to the slowest one (dly >= 0, d0 is unchanged); a
    # sub gets it as its delay trim
    lmax = max((sp.latency for sp in spks), default=0.0)
    for sp in spks:
        sp.dly = lmax - sp.latency
        if sp.sub:
            sp.trim, sp.dly = sp.dly, 0.0
    maxdly = max([sp.dly for sp in spks] + [sp.trim for sp in spks if sp.sub], default=0.0)
    return {
        "name": spec.get("name", "wfs"),
        "spk": spks, "contours": contours, "planes": planes,
        "c": c, "ref": ref, "dim": 1 if dim3 else 0, "d0": float(lat), "rmin": rmin,
        "pf": (pftype, flo, round(fhi, 1)), "hyst": float(spec.get("hysteresis", 0.0)),
        "fsoft": float(spec.get("focus_softness", 0.1)), "spacing": med_sp,
        "maxdelay": int(math.ceil(float(lat) + K * maxdist + maxdly)),
        # sub crossover [Hz]: Linkwitz-Riley 4th order (wfsmodel.crossover_sections); 0 without subs
        "xover": float(spec.get("crossover", {}).get("freq", 120.0)) if subs else 0.0,
        # direction-dependent sub weights b (wfsmodel.sub_weight), 0..1
        "subpan": pan_b(spec.get("crossover", {}).get("pan", 0.0)) if subs else 0.0,
        # the hybrid (local WFS or a VBAP pair in the high band, wfsmodel.Hybrid): None, or (crossover [Hz], radius [m],
        # mode 0 window / 1 vbap).  Its presence gives the engine the matrix for the high band; the values are defaults
        "hybrid": hybrid_spec(spec.get("hybrid"), round(fhi, 1)),
    }


# ------------------------------------------------------------------ outputs

def fmt(x):
    return f"{x:.6g}"


def config_messages(S: dict) -> list[str]:
    m = [f"nspk {len(S['spk'])}", f"c {fmt(S['c'])}", "ref " + " ".join(fmt(v) for v in S["ref"]),
         f"dim {S['dim']}", f"d0 {fmt(S['d0'])}", f"rmin {fmt(S['rmin'])}",
         "pf " + " ".join(fmt(v) for v in S["pf"]), f"hyst {fmt(S['hyst'])}", f"fsoft {fmt(S['fsoft'])}"]
    if S["xover"]:
        m.append(f"xover {fmt(S['xover'])}" + (f" {fmt(S['subpan'])}" if S["subpan"] else ""))
    for i, sp in enumerate(S["spk"]):
        w = sp.weight * sp.taper * 10 ** (sp.gain_db / 20) * sp.dcomp
        m.append(f"spk {i} " + " ".join(fmt(v) for v in sp.pos + sp.normal) + f" {fmt(w)}")
    for i, sp in enumerate(S["spk"]):
        m.append(f"out {i} {sp.channel}")
    for i, sp in enumerate(S["spk"]):  # subwoofers: index and delay trim [ms]
        if sp.sub:
            m.append(f"sub {i} {fmt(sp.trim)}")
    for i, sp in enumerate(S["spk"]):  # array speakers: latency compensation [ms] (only where nonzero)
        if not sp.sub and sp.dly:
            m.append(f"dly {i} {fmt(sp.dly)}")
    # ... and the unit direction ref -> sub of every sub, not tied to an index (spkrange keeps them all): the
    # normalisation of the direction-dependent weights sums over all subs (wfsmodel.sub_weight)
    if S["subpan"]:
        for sp in S["spk"]:
            if sp.sub:
                m.append("subdir " + " ".join(fmt(v) for v in unit(sub(sp.pos, S["ref"]))))
    if S["hybrid"]:  # the hybrid's defaults (and the capability: the engine builds the matrix for the high band)
        m.append("hybridcfg " + " ".join(fmt(v) for v in S["hybrid"]))
        if not S["dim"]:  # the horizontal positions of all array speakers, not tied to an index (spkrange keeps them all):
            for sp in S["spk"]:  # the VBAP finds its pair among all of them, also in a process that plays a part of the array
                if not sp.sub:
                    m.append(f"vpos {fmt(sp.pos[0])} {fmt(sp.pos[1])}")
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


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["config"])
    ap.add_argument("spec", nargs="+", help="setup descriptions (JSON)")
    ap.add_argument("-o", "--outdir", help="output directory (default: next to each JSON file)")
    a = ap.parse_args(argv)
    for spec_path in a.spec:
        with open(spec_path) as f:
            spec = json.load(f)
        S = build_setup(spec)
        out = a.outdir or os.path.dirname(os.path.abspath(spec_path))
        os.makedirs(out, exist_ok=True)
        write_txt(S, os.path.join(out, f"{S['name']}.wfs.txt"))
        print(f"{S['name']}: {len(S['spk'])} speakers, {len(S['contours'])} contours, {len(S['planes'])} hull planes, "
              f"spacing {S['spacing']:.3f} m, latency {S['d0']:g} ms, rmin {S['rmin']:g} m, "
              f"prefilter {S['pf']}, maxdelay {S['maxdelay']} ms -> {out}")

if __name__ == "__main__":
    main()
