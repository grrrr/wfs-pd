#!/usr/bin/env python3
"""Numeric test of wfs_srcparam_core.h against tools/wfsmodel.py (source_params, damp_cutoff, hull_distance).

    python3 test_core.py [n_cases] [seed]
Random globals and sources; the state list is what wfs.src~'s pack holds (see the header comment of the core).
The 16-element tap list is compared element by element (rel. 2e-4) except the focus direction FX FY FZ FC of a
plane wave: the model leaves it 0, the patch (the abstraction, hence the C) computes it, but nothing reads it."""
import ctypes as C, math, os, random, subprocess, sys, tempfile

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, "..", "..", "..", "tools"))
import wfsmodel as M  # noqa: E402

so = os.path.join(tempfile.mkdtemp(), "core.so")
subprocess.check_call(["cc", "-O2", "-shared", "-fPIC", "-o", so, os.path.join(here, "core_so.c"), "-lm"])
lib = C.CDLL(so)
FP = C.POINTER(C.c_float)
lib.wspy_sigma.argtypes = lib.wspy_cutoff.argtypes = [FP]
lib.wspy_sigma.restype = lib.wspy_cutoff.restype = C.c_float
lib.wspy_tap.argtypes = lib.wspy_tc.argtypes = [FP, FP]


def state(g, s, sigma, hd):
    """The 30 floats of wfs.src~'s state list."""
    fd = s.focusdir
    return [s.pos[0], s.pos[1], s.pos[2], s.type, s.gain_db, s.rolloff_db, s.maxamp, s.damp, s.ramp, s.doppler,
            s.maxdoppler, s.xfade, 1 if fd is not None else 0, *(fd if fd is not None else (0, 0, 0)), s.focuswidth,
            s.on, *g.ref, g.c, g.d0, g.dim, g.rmin, g.flo, g.hyst, g.fsoft, sigma, hd]


def close(a, b, tol=2e-4):
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))


def rnd_unit(rng):
    v = [rng.gauss(0, 1) for _ in range(3)]
    n = math.sqrt(sum(a * a for a in v))
    return tuple(a / n for a in v)


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 3000
    rng = random.Random(int(sys.argv[2]) if len(sys.argv) > 2 else 1)
    bad = 0
    for i in range(n):
        hull = [(0, 1, 0, -rng.uniform(1, 4)), (0, -1, 0, -rng.uniform(1, 4)), (1, 0, 0, -rng.uniform(1, 4)), (-1, 0, 0, -rng.uniform(1, 4))]
        g = M.Globals(c=343.0, ref=(rng.uniform(-1, 1), rng.uniform(-1, 1), rng.choice([0, 0, 1.2])), dim=rng.randint(0, 1),
                      d0=rng.uniform(5, 60), rmin=rng.uniform(0.002, 0.5), flo=rng.uniform(50, 200), hyst=rng.choice([0, 0.3]),
                      fsoft=rng.choice([0.002, 0.1, 0.4]), hull=hull)
        s = M.Source(pos=(rng.uniform(-8, 8), rng.uniform(-8, 8), rng.choice([0, rng.uniform(-2, 2)])),
                     type=rng.choice([0, 0, 1, 2, 3]), gain_db=rng.uniform(-30, 12), rolloff_db=rng.uniform(-12, 0),
                     maxamp=rng.choice([0, 1, 3]), damp=rng.choice([0, 0.5, 1, 2]), ramp=rng.uniform(5, 100),
                     doppler=rng.randint(0, 1), maxdoppler=rng.uniform(0.1, 1), xfade=rng.choice([0.2, 10, 30]),
                     focusdir=rng.choice([None, rnd_unit(rng)]), focuswidth=rng.choice([-10, 90, 180, 360, 400]),
                     on=rng.randint(0, 1))
        if rng.random() < 0.05:
            s.pos = g.ref                                   # on the reference point
        sig0 = rng.choice([-1, 0, 1]) if s.type == 0 else 1
        hd = M.hull_distance(g, s.pos)
        if s.type == 0 and sig0 == 0 and 0 <= hd <= g.hyst:
            sig0 = 1      # auto coming from a plane wave: the patch decides by the sign of hd (the model keeps 0)
        st = (C.c_float * 30)(*state(g, s, sig0, hd))
        # model
        s.sigma = sig0
        tap = M.source_params(g, s)
        cut = M.damp_cutoff(g, s)
        csig = lib.wspy_sigma(st)
        st2 = (C.c_float * 30)(*state(g, s, csig, hd))        # after the sigma update, as in wfs.src~
        ctap = (C.c_float * 16)()
        lib.wspy_tap(st2, ctap)
        ccut = lib.wspy_cutoff(st2)
        ctc = (C.c_float * 3)()
        lib.wspy_tc(st2, ctc)
        msgs = []
        if csig != tap[0] and not (s.type == 3 and csig == 0):
            msgs.append(f"sigma {csig} vs {tap[0]}")
        if not close(ccut, cut, 1e-4):
            msgs.append(f"cutoff {ccut} vs {cut}")
        for k in range(16):
            if s.type == 3 and k in (5, 6, 7, 8):
                continue
            if not close(ctap[k], tap[k]):
                msgs.append(f"tap[{k}] {ctap[k]} vs {tap[k]}")
        tc = [s.ramp, s.ramp * s.maxdoppler if s.doppler else 0.0, max(s.xfade, 1.0)]
        for k in range(3):
            if not close(ctc[k], tc[k]):
                msgs.append(f"tc[{k}] {ctc[k]} vs {tc[k]}")
        if msgs:
            bad += 1
            if bad <= 8:
                print("case", i, "type", s.type, "; ".join(msgs))
    print(f"wfs.srcparam core: {n - bad}/{n} cases match the model")
    sys.exit(1 if bad else 0)


main()
