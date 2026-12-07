"""Reference model of the WFS driving functions used by the Pd abstractions.

This module is the *canonical* description of the math.  The [expr] objects in
lib/wfs.src~.pd and in [pd calc] of lib/wfs.mcvoice~.pd implement exactly the
same formulas; the test suite (tests/) renders impulses through Pd and compares
against this file.

Pure python (stdlib only) so it runs anywhere, including on a Raspberry Pi.

Conventions
-----------
* Cartesian coordinates in metres: x = right, y = front, z = up.
* Azimuth in degrees, 0 = front (+y), positive = counter-clockwise seen from
  above (towards the left, -x).  Elevation in degrees, positive = up.
* Speaker normals point *into* the listening area.
* Delays in milliseconds, gains linear.

Driving function (unified 2.5D / 3D), per source s and secondary source x0:

    delay = D0 + K * sigma * r                                   (point, focused)
    delay = D0' + K * <u, x0>                                     (plane wave)
    gain  = G * w * cos_eff * Phi * W_focus

with K = 1000/c [ms/m], r = |x0 - xs|, w = spacing weight (length in 2.5D,
area in 3D) times taper, sigma = +1 (normal) / -1 (focused) / 0 (plane), and

    2.5D:  Phi = sqrt(r2 / (r * |r2 + sigma*r|))   (point/focused)
           Phi = sqrt(r2)                          (plane)
    3D:    Phi = 1/r                               (point/focused)
           Phi = 1                                 (plane)

r2 = |x0 - xref| (distance of the speaker to the reference point).

Subwoofers (speakers with sub = True, see sub_tap() and the block comment before it) are not secondary
sources of the WFS integral: every sub plays every source, low-passed by a Linkwitz-Riley crossover whose
high-pass feeds the array, with a delay and gain that make the subs arrive at xref together with the WFS
wave front and with the virtual source's amplitude there.
The constant G contains 2*sqrt(2*pi*k_lo) (2.5D) or 2*k_lo (3D), the
source level and the distance law; the prefilter supplies the remaining
sqrt(f/f_lo) (2.5D) or f/f_lo (3D) frequency dependence.
"""

from __future__ import annotations

import cmath
import math
from dataclasses import dataclass, field

TWO_PI = 2.0 * math.pi
DB_PER_DOUBLING = 20.0 * math.log10(2.0)  # 6.0206 dB

# source types (wfs.src~ "type" message)
TYPE_AUTO, TYPE_POINT, TYPE_FOCUS, TYPE_PLANE = 0, 1, 2, 3


@dataclass
class Globals:
    c: float = 343.0          # speed of sound [m/s]
    ref: tuple = (0.0, 0.0, 0.0)  # reference (listening) point
    dim: int = 0              # 0 = 2.5D, 1 = 3D
    d0: float = 30.0          # global latency [ms]; must cover focused/plane pre-delays
    rmin: float = 0.1         # near-field clamp [m]
    pf: int = 1               # prefilter type 0 off, 1 = 2.5D (3dB/oct), 2 = 3D (6dB/oct)
    flo: float = 100.0        # prefilter lower corner [Hz]
    fhi: float = 1200.0       # prefilter upper corner (~ aliasing frequency) [Hz]
    hyst: float = 0.0         # normal/focused switching hysteresis [m]
    fsoft: float = 0.1        # focus window softness (cosine units)
    hull: list = field(default_factory=list)  # [(nx, ny, nz, d)], inside: n.x - d >= 0
    xover: float = 0.0        # sub crossover [Hz] (Linkwitz-Riley 4th order); 0 = no subs, no crossover


@dataclass
class Speaker:
    x: float
    y: float
    z: float
    nx: float
    ny: float
    nz: float
    w: float      # spacing weight * taper * trim gain
    r2: float = 0.0
    dx: float = 0.0   # spacing [m] for the aliasing model (0: take w, which is the spacing times taper and trim)
    sub: bool = False  # subwoofer (w = trim gain / number of subs, r2 = distance to ref)
    trim: float = 0.0  # subwoofer delay trim [ms] (added to the computed delay)
    da: float = 1.0    # subwoofer directivity: a + (1 - a) cos(theta) around the normal (1 omni, 0.5 cardioid)
    pan: float = 0.0   # subwoofers: direction-dependent weighting b (0 = all equal), see sub_weight()
    ref: tuple = (0.0, 0.0, 0.0)  # subwoofers: the reference point (for the source direction)
    grp: tuple = ()    # subwoofers: the unit directions ref -> sub of all subs (for the normalisation)
    dly: float = 0.0   # array speakers: latency compensation [ms] (the setup's `dly`), added to the delay


@dataclass
class SweetSpot:
    """Restricted target area for sweet-spot-limited speaker selection (local WFS, roadmap item 8).

    A disc in the horizontal plane; see sweet_window() and the block comment before it."""
    centre: tuple = (0.0, 0.0, 0.0)
    radius: float = 0.5       # [m]
    margin: float = 0.3       # width of the cosine taper outside the radius [m]


@dataclass
class Hybrid:
    """High-frequency branch of the hybrid (local WFS above the aliasing frequency, roadmap item 14).

    Below freq every array speaker plays as plain WFS (or with the sweet spot, if on); above it only the
    speakers selected by spot, a sweet-spot window with a small radius.  See hybrid_bands() and the block
    comment before it."""
    freq: float = 1500.0      # crossover frequency [Hz] (Linkwitz-Riley 4th order); about the aliasing frequency
    spot: SweetSpot = field(default_factory=lambda: SweetSpot(radius=0.25))   # the high band's area ("window")
    mode: str = "window"      # high band: "window" (local WFS: the speakers whose ray passes spot) or "vbap"
                              # (a VBAP pair in the source's direction seen from ref, with the WFS delays)


@dataclass
class Source:
    pos: tuple = (0.0, 2.0, 0.0)
    type: int = TYPE_AUTO
    gain_db: float = 0.0
    rolloff_db: float = -6.0206   # dB per doubling of distance (natural = -6)
    maxamp: float = 1.0           # radius around ref without distance attenuation [m]
    damp: float = 0.0             # air damping amount (0 = off)
    ramp: float = 20.0            # parameter smoothing [ms]
    doppler: int = 1              # 1: ramp delays (Doppler), 0: jump (dip-crossfade)
    maxdoppler: float = 0.5       # max |d delay / d t| ramped before switching to a jump
    xfade: float = 10.0           # dip time used for jumps [ms]
    focusdir: tuple | None = None  # None = towards ref, else unit vector
    focuswidth: float = 180.0     # full opening angle of focused source [deg]
    on: int = 1
    sigma: int = 1                # internal state (hysteresis)
    dirpat: float = 1.0           # directivity a of D = a + (1 - a) cos theta: 1 omni, .5 cardioid, .25 hypercardioid, 0 figure 8
    dirfacing: tuple = (0.0, 1.0, 0.0)  # unit vector the source faces (message dirfacing az el: 0 = +y, counter-clockwise)


def facing_vector(az: float, el: float = 0.0) -> tuple:
    """Unit vector of `dirfacing az el` (degrees; az 0 = +y, positive towards -x)."""
    a, e = math.radians(az), math.radians(el)
    return (-math.sin(a) * math.cos(e), math.cos(a) * math.cos(e), math.sin(e))


def from_setup(S: dict, **overrides) -> tuple:
    """(Globals, speakers) for a setup as tools/wfsgen.build_setup returns it (S["spk"]: objects with pos,
    normal, weight, taper, gain_db, sub, trim).  overrides: Globals fields to replace (e.g. pf=0)."""
    pft, flo, fhi = S["pf"]
    kw = dict(c=S["c"], ref=tuple(S["ref"]), dim=S["dim"], d0=S["d0"], rmin=S["rmin"], pf=pft, flo=flo, fhi=fhi,
              hyst=S["hyst"], fsoft=S["fsoft"], hull=[(n[0], n[1], n[2], d) for n, d in S["planes"]],
              xover=S.get("xover", 0.0))
    kw.update(overrides)
    ref = kw["ref"]
    grp = tuple(tuple(v / (_norm(_sub(sp.pos, ref)) or 1e-9) for v in _sub(sp.pos, ref))
                for sp in S["spk"] if getattr(sp, "sub", False))
    spks = []
    for sp in S["spk"]:
        n = _norm(sp.normal) or 1.0
        spks.append(Speaker(*sp.pos, *(v / n for v in sp.normal),
                            sp.weight * sp.taper * 10 ** (sp.gain_db / 20) * getattr(sp, "dcomp", 1.0),
                            _norm(_sub(sp.pos, kw["ref"])), sp.weight, getattr(sp, "sub", False),
                            getattr(sp, "trim", 0.0), getattr(sp, "dir_a", 1.0),
                            S.get("subpan", 0.0) if getattr(sp, "sub", False) else 0.0, tuple(ref),
                            grp if getattr(sp, "sub", False) else (), getattr(sp, "dly", 0.0)))
    return Globals(**kw), spks


def vec_from_aed(az: float, el: float, dist: float = 1.0) -> tuple:
    a, e = math.radians(az), math.radians(el)
    return (-math.sin(a) * math.cos(e) * dist, math.cos(a) * math.cos(e) * dist, math.sin(e) * dist)


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _norm(a):
    return math.sqrt(_dot(a, a))


def hull_distance(g: Globals, p) -> float:
    """Signed distance to the convex listening region (positive = inside)."""
    if not g.hull:
        return -1e9
    return min(nx * p[0] + ny * p[1] + nz * p[2] - d for nx, ny, nz, d in g.hull)


def wfs_constant(g: Globals) -> float:
    k_lo = TWO_PI * g.flo / g.c
    return 2.0 * k_lo if g.dim else 2.0 * math.sqrt(TWO_PI * k_lo)


def source_params(g: Globals, s: Source) -> list:
    """The 16 tap values of a source (wfs.srctap writes them as [v <ns>_<i>_ssig tx ty tz tg tfx tfy tfz tfc td0 ta tt]
    and bangs [s <ns>_<i>_tap]; K dim rmin fsoft are the global [v <ns>_K dim rmin fsoft]; wfs.calc reads them).

    Elements 0..13 drive the array; 14 and 15 the subwoofers: A, the virtual source's amplitude at ref
    (what the WFS field there approximates: level times the distance law, / R for point and focused
    sources), and T, the time [ms] at which its wave front passes ref (d0 + K R; plane waves: d0)."""
    K = 1000.0 / g.c
    level = (10.0 ** (s.gain_db / 20.0)) * (1 if s.on else 0)
    C = wfs_constant(g)
    if s.type == TYPE_PLANE:
        # plane wave arriving from the direction of the source position (as in WFSCollider)
        v = _sub(g.ref, s.pos)
        n = max(_norm(v), 1e-6)
        u = (v[0] / n, v[1] / n, v[2] / n)
        return [0, u[0], u[1], u[2], C * level, 0, 0, 0, 0, g.fsoft,
                K, g.d0 - K * _dot(u, g.ref), g.dim, g.rmin, level, g.d0]
    # point / focused
    if s.type == TYPE_POINT:
        s.sigma = 1
    elif s.type == TYPE_FOCUS:
        s.sigma = -1
    else:
        # auto: focused once the source is more than hyst inside the listening area, normal as soon as it
        # is outside (hull distance < 0), else unchanged.  Default hyst 0: switch at the array.  A band lies on the inside only: a
        # focused source behind the array has no speaker in front of it and falls silent, while a normal
        # source a little inside still plays on the speakers behind it.  (A band of +-hyst around the array
        # left a source that moves outwards silent for hyst metres.)
        hd = hull_distance(g, s.pos)
        if hd > g.hyst:
            s.sigma = -1
        elif hd < 0:
            s.sigma = 1
    R = _norm(_sub(s.pos, g.ref))
    alpha = s.rolloff_db / DB_PER_DOUBLING
    Rm = max(s.maxamp, 0.01)
    G = C * level * max(R, 0.1) * (max(R, Rm) / Rm) ** alpha
    if s.focusdir is None:
        v = _sub(g.ref, s.pos)
        n = _norm(v)
        F = (v[0] / n, v[1] / n, v[2] / n) if n > 1e-3 else (0.0, 1.0, 0.0)
    else:
        F = s.focusdir
    FC = math.cos(math.radians(min(max(s.focuswidth, 0.0), 360.0)) / 2.0)
    return [s.sigma, s.pos[0], s.pos[1], s.pos[2], G, F[0], F[1], F[2], FC, g.fsoft,
            K, g.d0, g.dim, g.rmin, G / (C * max(R, 0.1)), g.d0 + K * R]


# ---------------------------------------------------------------- air damping

def damp_cutoff(g: Globals, s: Source) -> float:
    """Cutoff [Hz] of the source's air damping, a one-pole low pass ([pd damping-cutoff] in wfs.src~, WFSCollider
    furseDistanceFilter): 100000 / (R damp^3), R = distance to ref; 1e6 (off) for plane waves and damp <= 0.
    The state is the one source_params() settles (sigma 0 = plane wave)."""
    if s.type == TYPE_PLANE or s.damp <= 0:
        return 1e6
    return 100000.0 / (max(_norm(_sub(s.pos, g.ref)), 0.001) * s.damp ** 3)


def damp_response(fc: float, f: float, sr: float = 48000.0) -> complex:
    """Frequency response of [lop~ fc]: y[n] = a x[n] + (1 - a) y[n-1], a = 2 pi fc / sr limited to 0..1."""
    a = min(max(TWO_PI * fc / sr, 0.0), 1.0)
    return a / (1.0 - (1.0 - a) * cmath.exp(-1j * TWO_PI * f / sr))


# ---------------------------------------------------------------- subwoofers
#
# Why not a second WFS array: real rigs have one to four subs.  The WFS selection (only speakers that the
# virtual wave leaves) would often keep none of them - one sub in front, the source behind: no bass - and
# with spacings of metres even the "aliasing-free" band of such an array is below the crossover.  Below
# about 150 Hz direction is hardly heard anyway; what matters is that the bass arrives in time and at the
# right level, so that the two bands add up to the source.
#
# The choices:
# * Crossover per source: Linkwitz-Riley 4th order at xover (two Butterworth biquads per band).  LP + HP
#   is an allpass, so the bands add without a notch or bump - where they arrive at the same time.  The
#   high-pass goes through the WFS prefilter to the array, the low-pass (no prefilter: the subs are not
#   driven by the WFS integral, whose sqrt(k) the prefilter compensates) to the subs.
# * Every sub plays every source (no selection), with
#       delay = T - K r_s + trim,      gain = A * 4 pi r_s * w
#   where r_s = |x_s - xref| (sp.r2), T and A from source_params (the WFS wave front passes xref at T with
#   amplitude ~ A) and w = trim gain / number of subs.  So each sub's sound reaches xref at T, and the subs
#   together give A there (monopoles 1/(4 pi r), the convention of field()).  The alignment is exact at
#   xref only; elsewhere the arrival times of array and subs drift apart by the path differences, as in
#   any bass management.  The level and the delay follow the source (distance law, Doppler).
# * Directional subs (Speaker.da < 1, "directivity" in the setup): a first-order pattern
#   D = a + (1 - a) cos(theta) around the sub's normal (a = 1 omni, 0.5 cardioid, 0.37 supercardioid, 0.25
#   hypercardioid), the same at all frequencies (real cardioid subs keep it only over a band).  The generator
#   divides each sub's weight by D towards xref (wfsgen: dcomp, at most +20 dB), so the formula above still
#   gives A at xref; field() radiates the subs with D.  Facing the listening area, they send less to the walls
#   behind them: fewer reflections and room modes from there.
# * Limit: the 2.5D WFS level at xref is within about +-2 dB of A (modules8, 60..600 Hz), so the
#   crossover region can show that much ripple at xref.

# Direction-dependent weights ("crossover": {"pan": b}, b in 0..1, default 0 = all subs equal).  With equal
# weights a source on the left plays as loud on the right subs as on the left ones; below the crossover
# that is hardly heard, but the band reaches up to ~200 Hz, where some direction is.  So, per source, a
# weight v_s = max(0, (1 - b') + b' cos(phi_s)) per sub, phi_s = the angle between the source and the sub as
# seen from xref (plane waves: the direction they come from), normalised to N v_s / sum(v): the subs stay
# aligned at xref and their sum there stays A.  b' = b min(R / 0.5 m, 1) fades the weighting out for a
# source near xref (R = its distance), where the direction is undefined.  b = 1: the subs on the far side
# are off (cos < 0); b = 0.5: e.g. -15 dB for the rear pair of four corner subs and a source in front.
# All weights 0 (the source behind all subs with b = 1): all equal.  The cost: unequal levels - a sub near
# the source's direction works harder.

def sub_weight(p: list, sp: Speaker) -> float:
    """Direction-dependent weight of a sub for this source: N v_s / sum(v), 1 with pan = 0 (see above)."""
    if sp.pan <= 0.0 or not sp.grp:
        return 1.0
    if p[0] == 0:                                          # plane wave: X Y Z = propagation direction
        d, b = (-p[1], -p[2], -p[3]), sp.pan
    else:
        v = (p[1] - sp.ref[0], p[2] - sp.ref[1], p[3] - sp.ref[2])
        R = _norm(v)
        d = (v[0] / R, v[1] / R, v[2] / R) if R > 1e-9 else (0.0, 0.0, 0.0)
        b = sp.pan * min(R / 0.5, 1.0)

    def w(u):
        return max(0.0, 1.0 - b + b * (u[0] * d[0] + u[1] * d[1] + u[2] * d[2]))
    tot = sum(w(u) for u in sp.grp)
    if tot <= 1e-9:
        return 1.0
    r = sp.r2 or 1e-9
    return len(sp.grp) * w(((sp.x - sp.ref[0]) / r, (sp.y - sp.ref[1]) / r, (sp.z - sp.ref[2]) / r)) / tot


def sub_tap(p: list, sp: Speaker) -> tuple:
    """(delay_ms, gain) of a subwoofer: see the block comments above."""
    K, A, T = p[10], p[14], p[15]
    return T - K * sp.r2 + sp.trim, A * 4.0 * math.pi * sp.r2 * sp.w * sub_weight(p, sp)


def crossover_sections(f: float, sr: float, high: bool) -> list:
    """Linkwitz-Riley 4th order low or high pass: two identical Butterworth biquads (bilinear transform
    with prewarping), Pd biquad~ convention [fb1, fb2, ff1, ff2, ff3]."""
    w = TWO_PI * f / sr
    cw, al = math.cos(w), math.sin(w) / math.sqrt(2.0)   # Q = 1/sqrt(2)
    a0 = 1.0 + al
    b = [(1.0 + cw) / 2.0, -(1.0 + cw), (1.0 + cw) / 2.0] if high else [(1.0 - cw) / 2.0, 1.0 - cw, (1.0 - cw) / 2.0]
    sec = [2.0 * cw / a0, -(1.0 - al) / a0, b[0] / a0, b[1] / a0, b[2] / a0]
    return [sec, list(sec)]


def tap(p: list, sp: Speaker, dirv: tuple | None = None) -> tuple:
    """(delay_ms, gain) for one tap, mirroring the [expr]s in [pd calc] of wfs.mcvoice~.  dirv = (a, fx, fy, fz): the
    source's directivity a + (1 - a) cos theta around its facing direction (theta: facing vs source -> speaker); not
    for plane waves or subs."""
    if sp.sub:
        return sub_tap(p, sp)
    sig, X, Y, Z, G, FX, FY, FZ, FC, FS, K, D0, dim, rmin = p[:14]
    x0, y0, z0, nx, ny, nz, w, r2 = sp.x, sp.y, sp.z, sp.nx, sp.ny, sp.nz, sp.w, sp.r2
    if sig == 0:  # plane wave: X,Y,Z = propagation direction
        delay = D0 + K * (X * x0 + Y * y0 + Z * z0) + sp.dly
        c = max(X * nx + Y * ny + Z * nz, 0.0)
        gain = G * w * c * (1.0 if dim else math.sqrt(r2))
        return delay, gain
    r = math.sqrt((x0 - X) ** 2 + (y0 - Y) ** 2 + (z0 - Z) ** 2)
    pr = (x0 - X) * nx + (y0 - Y) * ny + (z0 - Z) * nz  # >0: source behind speaker
    # delay, continued into the "wrong" half space (WFSCollider-style overlap
    # area) so that it stays continuous when a source crosses the array
    if sig * pr >= 0:
        delay = D0 + K * sig * r
    else:
        delay = D0 + K * sig * (2.0 * math.sqrt(max(r * r - pr * pr, 0.0)) - r)
    rc = max(r, rmin)
    # effective cosine: the floor keeps sources on/near the array audible
    ceff = max(sig * pr, rmin * max(1.0 - r / (3.0 * rmin), 0.0)) / rc
    if dim:
        phi = 1.0 / rc
    else:
        phi = math.sqrt(r2 / (rc * max(abs(r2 + sig * rc), rmin)))
    wf = 1.0
    if sig < 0:
        cf = ((X - x0) * FX + (Y - y0) * FY + (Z - z0) * FZ) / max(r, 1e-6)
        wf = min(max((cf - FC) / FS, 0.0), 1.0)
    if dirv is not None:
        a, fx, fy, fz = dirv
        wf *= a + (1.0 - a) * ((x0 - X) * fx + (y0 - Y) * fy + (z0 - Z) * fz) / max(r, 1e-6)
    return delay + sp.dly, G * w * ceff * phi * wf


# ---------------------------------------------------------------- prefilter

PF_PAIRS = 8  # pole/zero pairs for the 3 dB/oct approximation (4 biquads)


def prefilter_sections(pf: int, flo: float, fhi: float, sr: float) -> list:
    """List of 4 biquads [fb1, fb2, ff1, ff2, ff3] (Pd biquad~ convention)."""
    def e(f):
        return math.exp(-TWO_PI * f / sr)
    out = []
    rho = (fhi / flo) ** (1.0 / (2 * PF_PAIRS))
    for b in range(PF_PAIRS // 2):
        if pf == 1:
            z1, p1 = e(flo * rho ** (4 * b)), e(flo * rho ** (4 * b + 1))
            z2, p2 = e(flo * rho ** (4 * b + 2)), e(flo * rho ** (4 * b + 3))
        elif pf == 2 and b == 0:
            z1, p1, z2, p2 = e(flo), e(fhi), 0.0, 0.0
        else:
            z1 = p1 = z2 = p2 = 0.0
        g = (1 - p1) * (1 - p2) / ((1 - z1) * (1 - z2))
        out.append([p1 + p2, -p1 * p2, g, -g * (z1 + z2), g * z1 * z2])
    return out


def biquad_response(secs: list, f: float, sr: float) -> complex:
    zi = cmath.exp(-1j * TWO_PI * f / sr)
    h = 1.0 + 0j
    for fb1, fb2, ff1, ff2, ff3 in secs:
        h *= (ff1 + ff2 * zi + ff3 * zi * zi) / (1 - fb1 * zi - fb2 * zi * zi)
    return h


# ---------------------------------------------------------------- aliasing (ray model) and sweet spot
#
# Purpose: a number for "up to which frequency is the field at x free of spatial aliasing", per listening
# position, so that the speaker selection for a restricted area (roadmap item 8 in doc/architecture.md,
# "local WFS") can be judged and its parameters chosen before anything is built in Pd.
#
# Source: the geometric (ray) model of
#   F. Winter, J. Ahrens, S. Spors, "A geometric model for spatial aliasing in wave field synthesis",
#   DAGA 2018, Eqs. (18)-(22);
#   F. Winter, F. Schultz, G. Firtha, S. Spors, "A geometric model for prediction of spatial aliasing in
#   2.5D sound field synthesis", IEEE/ACM TASLP 27(6), 2019 (the same for arbitrary convex arrays).
#
# The reasoning, step by step:
# 1. Stationary phase.  At high frequencies the WFS integral over the array is dominated by one speaker
#    per listening point x: the "stationary" speaker x0 whose ray (start x0, direction kS(x0) = the
#    propagation direction of the virtual field at x0) passes through x.  All the others cancel.
# 2. Sampling.  Discrete speakers at spacing dx = the continuous driving function times a Dirac comb.
#    Its Fourier series adds copies of the driving function with an extra phase slope 2 pi nu / dx along
#    the array (nu = +-1, +-2, ...).  Copy nu of speaker x0 is again a ray, but in a tilted direction:
#    its tangential component is <kS, t> + nu c / (dx f).  That ray only exists (is a propagating wave)
#    while this component stays within [-1, 1]: below that frequency x0 radiates no aliasing at all.
# 3. Aliasing at a point.  The copy nu = +-1 of x0 reaches x exactly when its tangential component
#    equals that of kG (the unit vector from x0 to x), i.e. at
#        f(x0, x) = c / (dx * |<kS(x0) - kG(x - x0), t>|)          (DAGA 2018, Eq. 22; higher nu: higher f)
#    where t is the array's tangent at x0.  Intuitively: the speakers whose own ray (kS) points close to
#    x (kS ~ kG) only alias at high frequencies; speakers whose ray misses x by a wide angle alias early.
# 4. The aliasing frequency at x is the minimum of f(x0, x) over all *active* speakers (gain != 0):
#    the first speaker that sends an aliased wave front to x decides.
# 5. Consequence for the selection: removing the speakers whose ray misses the target area removes the
#    small values of step 4, so the minimum - the aliasing frequency in the area - rises.  Removing them
#    costs nothing at high frequencies (step 1: they do not contribute to the area there).
#
# Choices made here (and why):
# * 2.5D only: the model is derived for horizontal propagation; all vectors are projected onto the
#   horizontal plane (also kS of a source above or below the array).  3D (dim 1) returns nan.
# * dx per speaker: the speaker's spacing weight (wfsgen: half the distance to both neighbours), so larger
#   gaps (module corners) lower the frequency locally.  Not the median spacing.
# * t from the speaker normal (rotated by 90 deg): the sign does not matter (|...|), and the normal is
#   what the setup defines anyway; for a curved array it is the local tangent, as in TASLP 2019.
# * "Active" = |gain| > gmin * the largest gain (gmin = 1e-3, -60 dB): exact zeros (the WFS secondary-
#   source selection, the focus window, the sweet-spot window) are excluded, and so are speakers that are
#   nearly off at the edge of a taper.  The model knows no amplitudes, so a speaker at -20 dB counts fully;
#   the result is conservative (the true onset of audible aliasing can be somewhat higher).
# * Limits: a high-frequency approximation.  It says nothing about low-frequency errors (truncation /
#   diffraction at the end of the selection, the size of the Fresnel zone), which the field simulation
#   (field(), the viewer's error view) shows.  The border between aliased and clean is gradual in reality.
#
# The sweet-spot window follows from steps 1 and 5: keep a speaker if its ray passes through the target
# area.  The area is a disc (centre, radius) in the horizontal plane; the test is the distance of the
# centre from the ray (the half-line from x0 along kS).  Outside radius the gain fades with a cos^2 taper
# over margin (the same shape as the taper at open array ends in wfsgen) instead of switching off, because
# a hard edge is a truncated array: diffraction from the last speakers, clicks when a source or the area
# moves.  The margin must also cover the Fresnel zone around the stationary speaker, which widens at low
# frequencies (roughly sqrt(lambda * distance)); a too small margin costs low-frequency accuracy.
# Speakers whose ray points away from the centre (behind the speaker as seen along kS) get 0.
#
# Near the virtual source the ray test alone fails, and a source would go silent while it crosses the array
# (modules8, source moving through the array at x = 0.39 m, r 0.5 m: no speaker left between y = 1.0 and
# 1.2 m, the array line at 1.2 m).  Why: the rays from a source at the array through its neighbours run
# along the array and miss the area; inside the array (a point source kept by the auto-type hysteresis)
# they point outwards.  Yet what we hear is the source - the speakers next to it play it, and a speaker
# radiates into all directions, not only along its ray.  The ray direction is a high-frequency, far-from-
# the-source idea; it loses its meaning where the speaker is about as close to the source as to its
# neighbours.  Hence a second term: a speaker closer to the virtual source (horizontally) than the radius
# is kept, with the same cos^2 taper over the margin, and the window is the larger of the two terms.
# Same tolerance as the ray test: whatever direction the sound of such a speaker takes, it misses the
# source position by less than the radius.  Plane waves have no position and keep the ray test alone.
# With the WFS selection (tap gain 0 for speakers facing away from the source) this leaves the few
# speakers around the source, so a source passing through the array stays audible and moves smoothly.
# In Pd this would be one more factor in the gain expr of [pd calc] in wfs.mcvoice~ (roadmap item 8);
# the CPU saving comes from tapmatrix~ skipping static taps with gain 0.

def _hunit(v):
    """Horizontal unit vector (z dropped); (0, 0, 0) for a vertical or zero vector."""
    n = math.hypot(v[0], v[1])
    return (v[0] / n, v[1] / n, 0.0) if n > 1e-12 else (0.0, 0.0, 0.0)


def propagation(p: list, sp: Speaker) -> tuple:
    """kS: horizontal unit propagation direction of the virtual field at the speaker.

    Plane wave (sigma 0): the wave's direction, the same everywhere.  Point source (sigma +1): away from
    the source, x0 - xs.  Focused source (sigma -1): the field converges towards the focus, so towards it,
    xs - x0.  Both are sigma * (x0 - xs)."""
    sig, X, Y, Z = p[0], p[1], p[2], p[3]
    if sig == 0:
        return _hunit((X, Y, Z))
    return _hunit((sig * (sp.x - X), sig * (sp.y - Y), 0.0))


def sweet_window(p: list, sp: Speaker, ss: SweetSpot | None) -> float:
    """Selection gain of a speaker for the sweet spot ss (see the block comment above).

    The larger of two terms, each 1 within radius and a cos^2 taper over the margin: the ray term (the
    distance of the centre from the speaker's ray; 0 for rays that point away from the centre) and the
    near term (the horizontal distance of the speaker from the virtual source; not for plane waves).
    None or radius <= 0: no selection (1)."""
    if ss is None or ss.radius <= 0 or sp.sub:            # the subs are not selected
        return 1.0

    def taper(d):                                          # 1 up to the radius, cos^2 over the margin, 0 beyond
        e = (d - ss.radius) / max(ss.margin, 1e-9)
        return 1.0 if e <= 0 else 0.0 if e >= 1 else math.cos(0.5 * math.pi * e) ** 2

    k = propagation(p, sp)
    vx, vy = ss.centre[0] - sp.x, ss.centre[1] - sp.y     # speaker -> centre
    t = vx * k[0] + vy * k[1]                              # position of the centre along the ray
    # distance of the centre from the ray (2D cross product); 0 if the centre lies behind the ray's start
    ray = taper(abs(vx * k[1] - vy * k[0])) if t > 0 else 0.0
    near = taper(math.hypot(sp.x - p[1], sp.y - p[2])) if p[0] != 0 else 0.0
    return max(ray, near)


def gains(p: list, spks: list, ss: SweetSpot | None = None) -> list:
    """Tap gains with the optional sweet-spot selection (what Pd would send to tapmatrix~)."""
    return [tap(p, sp)[1] * sweet_window(p, sp, ss) for sp in spks]


def aliasing_frequency(g: Globals, spks: list, p: list, x, ss: SweetSpot | None = None,
                       gmin: float = 1e-3) -> float:
    """Spatial aliasing frequency [Hz] at x: step 4 of the block comment above.

    The minimum of c / (dx |<kS - kG, t>|) over the speakers whose |gain| is above gmin x the largest
    (with the sweet-spot selection ss if given).  inf if no speaker limits it (kS = kG for all active
    ones), nan in 3D."""
    if g.dim:
        return math.nan
    gs = [abs(v) for v in gains(p, spks, ss)]
    gmax = max((a for a, sp in zip(gs, spks) if not sp.sub), default=0.0)
    f = math.inf
    for sp, a in zip(spks, gs):
        if a <= gmin * gmax or a == 0.0 or sp.sub:         # the subs play below the crossover only
            continue
        k = propagation(p, sp)                             # the speaker's own ray
        kg = _hunit((x[0] - sp.x, x[1] - sp.y, 0.0))       # the direction from the speaker to x
        t = _hunit((-sp.ny, sp.nx, 0.0))                   # the array's tangent (normal rotated by 90 deg)
        den = abs((k[0] - kg[0]) * t[0] + (k[1] - kg[1]) * t[1]) * (sp.dx or sp.w)
        if den > 1e-12:
            f = min(f, g.c / den)
    return f


# ---------------------------------------------------------------- simulation

# ---------------------------------------------------------------- hybrid: local WFS at high frequencies
#
# Why: above the aliasing frequency (modules8: about 1.5-2 kHz, c / 2dx) plain WFS of the whole array is no
# longer a good synthesis of the wave front: every speaker adds an aliased wave front, the field at a point is
# a sum of many contributions with erratic phases - coloration and an unsharp image.  The ray model (see
# aliasing_frequency) says which speakers matter at a listening position x: for the area around the sweet spot
# only those whose own ray passes it; the others only add aliasing.  The sweet-spot selection (sweet_window)
# does exactly that, but applied to the whole band it costs the low frequencies (truncation and Fresnel zone:
# a few speakers cannot synthesise a long wavelength; modules8, r 0.25 m, 500 Hz: error -13 dB instead of
# -19 dB).  The hybrid applies the selection to the high band only: low band = every speaker as usual,
# high band = the selected few.  It is the idea of OPSI (Wittek, IRT: WFS below, a phantom source from a
# few speakers above), but with the timing of WFS: the selected speakers keep their own WFS delays, so the high
# band arrives with the low band, and for point and focused sources it also works at small distances.
#
# How: a Linkwitz-Riley 4th-order crossover at freq splits every source; both bands go to the same speakers
# with the same delays, the low band with the gain of the normal (or sweet-spot) selection, the high band with
# the gain times the window of a small area (Hybrid.spot).  Since both bands have the same delay and position,
# a speaker's complex gain at f is simply
#     a (LP(f) w_lf + HP(f) w_hf),     w_hf = min(w_lf, window of Hybrid.spot)
# (hybrid_bands() gives LP and HP).  With w_hf = w_lf this is a (x allpass) = the plain field: LP + HP is an
# allpass, so no notch or bump at the crossover; a common allpass phase on all array speakers is harmless,
# but it shifts the array against subwoofers by its group delay 2 sqrt(2) / (2 pi freq), 0.3 ms at 1.5 kHz:
# a phase of 11 degrees at 100 Hz, a level error of 0.04 dB where the array and the subs meet - not compensated.
#
# What it brings (tests/hybridtest.py, modules8, disc r 0.5 m, LS-fitted error to the wanted field,
# point source 4 m, crossover 1.5 kHz, high-band radius 0.25 m):
#     frequency        0.5 kHz    1.5 kHz    3 kHz    4 kHz    6 kHz    8 kHz
#     full WFS         -19.1 dB   -10.6 dB   -1.7 dB  +0.6 dB  +4.1 dB  +5.7 dB
#     hybrid           -19.1 dB   -11.9 dB   -10.5 dB -9.3 dB  -2.4 dB  +0.4 dB
# and the coloration (std of the level over the area) 3-4.5 kHz: 5.2 -> 3.0 dB, 4.5-7 kHz: 5.6 -> 4.2 dB.
# Choices:
# * crossover about the aliasing frequency (the prefilter's upper corner fhi): 1.5 kHz is better than 2.5 kHz,
#   because the plain WFS has already degraded by then;
# * radius 0.25 m: 0.12 m (2-3 speakers) is worse (a few speakers radiate a beam; the area is too small for the
#   Fresnel zone), 0.5 m helps less; with the margin (0.3 m) of the sweet spot;
# * the area's centre is the sweet spot's (one centre for both bands); w_hf <= w_lf, so the hybrid never adds
#   speakers to the selection.
# Level: the window lowers the high band's level (RMS over a disc of r 0.5 m, modules8, point source 4 m, against plain WFS):
#     frequency   1.5 kHz   2 kHz    3 kHz    4 kHz    6 kHz    8 kHz
#     window      -0.8 dB   -1.7 dB  -2.3 dB  -4.2 dB  -5.5 dB  -4.5 dB
# (the VBAP pair stays within -0.1 .. +2.4 dB).  The cause is the window's size, not the prefilter's corner: 0.25 m is
# smaller than the first Fresnel zone (about 0.35 m at 3 kHz), which cuts energy off.  A corner following the high
# band's aliasing frequency would not change that, and a gain correction would be empirical (+2 .. +4 dB), so it is
# left as it is; VBAP, the default mode of the setups, does not need it.
# Limits: above about 6-7 kHz the window alone brings little (the error stays at 0 dB, the coloration
# 5.8 -> 5.3 dB): even a few speakers interfere there.  The waveform error is not the right measure at these
# frequencies anyway (4 cm wavelength); coloration and level are.
#
# VBAP as the high band (Hybrid.mode = "vbap", see vbap_gains): instead of the window, two speakers - the pair
# that brackets the source's direction seen from ref - play the high band, with vector-base amplitude panning
# gains (energy-normalised) but with their WFS delays, so the high band still arrives with the low band.  Two
# speakers give a phantom source in the right direction and almost no interference (no stationary-phase sum of
# many aliased contributions): the coloration over the disc (tests/hybridtest.py; modules8, point source 4 m,
# crossover 1.5 kHz; std of the level in dB):
#     high band         1.5-2.5 kHz   3-4.5 kHz   4.5-7 kHz   7-11 kHz
#     plain WFS            3.0           5.2         5.6         5.8
#     window (0.25 m)      2.3           3.0         4.2         5.3
#     VBAP pair            1.5           2.7         3.3         3.4
# (a window up to 5 kHz and VBAP above, in two high bands, was worse than either alone: 2.6 / 4.3 / 5.1 / 3.5 -
# the two speaker sets are not coherent where they cross over).  Choices:
# * the pair is found in the horizontal plane from the angles of the speakers around the listening point (2.5D),
#   which is the centre of Hybrid.spot (the sweet spot's: ref by default) - the same point that centres the window,
#   so moving the sweet spot moves the phantom source's reference with it; in 3D setups the mode falls back to the
#   window.  Several speakers at one angle (stacked rows) share the gain;
# * gain c_i = A 4 pi r_i g_i / |H| (A: the virtual source's amplitude at ref, r_i: the speaker's distance from the centre,
#   g_i: the energy-normalised VBAP gain, |H|: the prefilter's gain above its upper corner, sqrt(fhi / flo)), the calibration of the
#   subwoofers (sub_tap) plus the prefilter: the prefilter's sqrt(f) rise compensates the stationary-phase sum
#   of the many speakers of WFS, which two speakers do not have (without the division the pair would be 12 dB
#   too loud above the corner in modules8: |H| = 3.95).  The power at ref then matches the plain WFS within
#   a few dB, so the two bands meet at the crossover without a level step;
# * the weight b = min(R / 0.5 m, 1) fades the VBAP out for a source nearer than 0.5 m to the centre (R: its horizontal
#   distance), where its direction is undefined; the high band then returns to the plain WFS selection:
#   a_hf = b c_i + (1 - b) a w_lf.  Plane waves: b = 1, the direction they come from;
# * if no pair brackets the direction (a gap of more than 2 rad in an open array, or a single speaker exactly in
#   the direction) the nearest speaker plays alone;
# * like any VBAP it is exact for a listener at the centre: elsewhere the image shifts towards the nearer speaker.

def vbap_gains(g: Globals, params: list, spks: list, centre=None) -> tuple:
    """(c, b): the VBAP high band's gain c[i] of every speaker (0 but for the pair or the nearest speaker) and
    the weight b of the VBAP against the plain selection (1: only VBAP; 0: the source is at the centre).  centre:
    the listening point (default: ref), the reference of the angles, the fade and the distances.  The text above
    gives the reasoning."""
    c0 = g.ref if centre is None else centre
    c = [0.0] * len(spks)
    # the prefilter's nominal gain above its upper corner (flat there): sqrt(fhi / flo) for 2.5D, fhi / flo for 3D,
    # 1 if off - the pair is not a stationary-phase sum (a closed form, so that Pd and the ports need no filter math)
    hpf = {1: math.sqrt(g.fhi / g.flo), 2: g.fhi / g.flo}.get(g.pf, 1.0) if g.flo > 0 else 1.0
    if params[0] == 0:                                     # plane wave: the direction it comes from
        u, b = (-params[1], -params[2]), 1.0
    else:
        u = (params[1] - c0[0], params[2] - c0[1])
        b = min(math.hypot(*u) / 0.5, 1.0)
    un = math.hypot(*u)
    if un < 1e-9 or b <= 0.0:
        return c, 0.0
    ua = math.atan2(u[1], u[0])

    def wrap(a):
        return (a + math.pi) % (2 * math.pi) - math.pi
    groups: dict = {}                                      # speakers at the same angle (stacked rows) share a gain
    for i, sp in enumerate(spks):
        if sp.sub or math.hypot(sp.x - c0[0], sp.y - c0[1]) < 1e-6:
            continue
        a = round(math.atan2(sp.y - c0[1], sp.x - c0[0]), 6)
        groups.setdefault(a, []).append(i)
    if not groups:
        return c, 0.0
    left = min((a for a in groups if wrap(a - ua) >= 0), key=lambda a: wrap(a - ua), default=None)    # counter-clockwise
    right = min((a for a in groups if wrap(a - ua) <= 0), key=lambda a: -wrap(a - ua), default=None)  # clockwise
    if left is None or right is None or left == right or wrap(left - right) > 2.0:
        near = min(groups, key=lambda a: abs(wrap(a - ua)))   # no pair: the nearest speaker alone
        gv = {near: 1.0}
    else:
        det = math.cos(left) * math.sin(right) - math.cos(right) * math.sin(left)
        gl = (u[0] * math.sin(right) - u[1] * math.cos(right)) / det / un
        gr = (math.cos(left) * u[1] - math.sin(left) * u[0]) / det / un
        gl, gr = max(gl, 0.0), max(gr, 0.0)
        nrm = math.hypot(gl, gr) or 1.0
        gv = {left: gl / nrm, right: gr / nrm}
    for a, gn in gv.items():
        idx = groups[a]
        for i in idx:
            d = math.dist((spks[i].x, spks[i].y, spks[i].z), (c0[0], c0[1], c0[2] if len(c0) > 2 else g.ref[2]))
            c[i] = params[14] * 4.0 * math.pi * d * gn / math.sqrt(len(idx)) / hpf
    return c, b


def hybrid_bands(hy: Hybrid, f: float, sr: float = 48000.0) -> tuple:
    """(LP, HP): the complex responses of the hybrid's Linkwitz-Riley crossover at f."""
    return (biquad_response(crossover_sections(hy.freq, sr, False), f, sr),
            biquad_response(crossover_sections(hy.freq, sr, True), f, sr))


def field(g: Globals, spks: list, params: list, x, f: float, sr: float = 48000.0,
          ss: SweetSpot | None = None, hy: Hybrid | None = None) -> complex:
    """Monochromatic sound pressure at x synthesised by monopole speakers (optional sweet-spot selection).

    With a crossover (g.xover > 0) the array gets the prefilter and the high pass, the subs the low pass.
    hy: the hybrid (local WFS in the high band), see the block comment above."""
    k = TWO_PI * f / g.c
    H = biquad_response(prefilter_sections(g.pf, g.flo, g.fhi, sr), f, sr)
    Hs = 0j
    if g.xover > 0:
        H *= biquad_response(crossover_sections(g.xover, sr, True), f, sr)
        Hs = biquad_response(crossover_sections(g.xover, sr, False), f, sr)
    p = 0j
    lp = hp = 0j
    vb, vbb = None, 0.0
    if hy is not None:
        lp, hp = hybrid_bands(hy, f, sr)
        if hy.mode == "vbap" and not g.dim:
            vb, vbb = vbap_gains(g, params, spks, hy.spot.centre)
    for i, sp in enumerate(spks):
        d, a = tap(params, sp)
        wl = sweet_window(params, sp, ss)
        if hy is None or sp.sub:                  # (the subs play the low band only: no hybrid)
            a *= wl
        elif vb is not None:                      # VBAP high band: b c + (1 - b) a w_lf (see vbap_gains)
            a = lp * a * wl + hp * (vbb * vb[i] + (1.0 - vbb) * a * wl)
        else:
            a *= lp * wl + hp * min(wl, sweet_window(params, sp, hy.spot))
        if a == 0.0:
            continue
        rr = _norm(_sub(x, (sp.x, sp.y, sp.z)))
        if sp.sub and sp.da < 1.0:   # directional sub (see the subwoofer comment above)
            a *= sp.da + (1.0 - sp.da) * ((x[0] - sp.x) * sp.nx + (x[1] - sp.y) * sp.ny + (x[2] - sp.z) * sp.nz) / max(rr, 1e-9)
        p += (Hs if sp.sub else H) * a * cmath.exp(-1j * TWO_PI * f * (d - g.d0) / 1000.0) \
            * cmath.exp(-1j * k * rr) / (4 * math.pi * rr)
    return p
