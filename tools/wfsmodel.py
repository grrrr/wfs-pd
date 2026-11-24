"""Reference model of the WFS driving functions used by the Pd abstractions.

This module is the *canonical* description of the math.  The [expr] objects in
lib/wfs.src~.pd and in [pd calc] of scalable/wfs.mcvoice~.pd implement exactly the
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
    hyst: float = 0.2         # normal/focused switching hysteresis [m]
    fsoft: float = 0.1        # focus window softness (cosine units)
    hull: list = field(default_factory=list)  # [(nx, ny, nz, d)], inside: n.x - d >= 0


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
    """The 14-element list wfs.src~ sends to the voice ([s <ns>-<i>-tap])."""
    K = 1000.0 / g.c
    level = (10.0 ** (s.gain_db / 20.0)) * (1 if s.on else 0)
    C = wfs_constant(g)
    if s.type == TYPE_PLANE:
        # plane wave arriving from the direction of the source position (as in WFSCollider)
        v = _sub(g.ref, s.pos)
        n = max(_norm(v), 1e-6)
        u = (v[0] / n, v[1] / n, v[2] / n)
        return [0, u[0], u[1], u[2], C * level, 0, 0, 0, 0, g.fsoft,
                K, g.d0 - K * _dot(u, g.ref), g.dim, g.rmin]
    # point / focused
    if s.type == TYPE_POINT:
        s.sigma = 1
    elif s.type == TYPE_FOCUS:
        s.sigma = -1
    else:
        hd = hull_distance(g, s.pos)
        if hd > g.hyst:
            s.sigma = -1
        elif hd < -g.hyst:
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
            K, g.d0, g.dim, g.rmin]


def tap(p: list, sp: Speaker) -> tuple:
    """(delay_ms, gain) for one tap, mirroring the [expr]s in [pd calc] of wfs.mcvoice~."""
    sig, X, Y, Z, G, FX, FY, FZ, FC, FS, K, D0, dim, rmin = p
    x0, y0, z0, nx, ny, nz, w, r2 = sp.x, sp.y, sp.z, sp.nx, sp.ny, sp.nz, sp.w, sp.r2
    if sig == 0:  # plane wave: X,Y,Z = propagation direction
        delay = D0 + K * (X * x0 + Y * y0 + Z * z0)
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
    return delay, G * w * ceff * phi * wf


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


# ---------------------------------------------------------------- simulation

def field(g: Globals, spks: list, params: list, x, f: float, sr: float = 48000.0) -> complex:
    """Monochromatic sound pressure at x synthesised by monopole speakers."""
    k = TWO_PI * f / g.c
    H = biquad_response(prefilter_sections(g.pf, g.flo, g.fhi, sr), f, sr)
    p = 0j
    for sp in spks:
        d, a = tap(params, sp)
        if a == 0.0:
            continue
        rr = _norm(_sub(x, (sp.x, sp.y, sp.z)))
        p += a * cmath.exp(-1j * TWO_PI * f * (d - g.d0) / 1000.0) * cmath.exp(-1j * k * rr) / (4 * math.pi * rr)
    return p * H
