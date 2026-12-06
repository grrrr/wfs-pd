/* wfs.calc core: delay and gain of every speaker for one source state, float, no Pd dependency.
 *
 * RELATION TO THE WFS MODEL (tools/wfsmodel.py, the reference of all tests; tests/test_core.py compares this code
 * with it on random setups, rel. ~1e-4):
 *   state list s[]      = wfsmodel.source_params(g, src): sigma X Y Z G FX FY FZ FC FS K D0 dim rmin A T
 *                         (K = 1000/c [ms/m], D0 = d0, FC = cos(focuswidth/2), FS = fsoft, A, T for the subs)
 *   speaker tables      = Speaker: x y z (sx sy sz), nx ny nz, w, r2 (distance to ref), sub, dly (strim)
 *   array tap           = wfsmodel.tap(p, sp, dirv)        delay d, gain aw  (plane / point sigma=+1 / focused sigma=-1,
 *                         the 'wrong half space' delay, ceff floor, phi, focus window wf, directivity dr)
 *   sweet-spot window   = wfsmodel.sweet_window(p, sp, ss)  (wc_window: max of the ray term and the near term)
 *   sub tap             = wfsmodel.sub_tap / sub_weight      delay T - K r2 + trim, gain A 4 pi r2 w f  (pan weight f)
 *   hybrid high band gH = wfsmodel.field(): window mode aw*min(1, wh/wl); VBAP mode b*c + (1-b)*aw with c from
 *                         wfsmodel.vbap_gains (the pair selection is done by wfs.vbap, the result arrives as cfg.vb)
 * It is the same math as [pd calc] / [pd sweet] / [pd sub] / [pd pan] / [pd hsweet] / [pd hy] in wfs.mcvoice~.pd,
 * computed for all speakers in one pass with the per-source terms hoisted out of the speaker loop and the work
 * skipped for speakers whose gain is 0 anyway.  Each block below names the model function it mirrors; when the
 * model changes, change both and run tests/test_core.py.
 */
#ifndef WFSCALC_CORE_H
#define WFSCALC_CORE_H

#include <math.h>

#ifdef M_PI
#define WC_PI ((float)M_PI)
#else
#define WC_PI 3.14159265358979323846f
#endif
#define WC_4PI (4.f * WC_PI)   /* surface of the unit sphere: the sub gain A 4 pi r2 w (sub_tap) */

/* Thresholds and floors; they are the constants of the expr/Pd patch this replaces (wfsmodel.py uses the same). */
#define WC_EPS_DIST   1e-6f    /* [m] floor of a source-speaker distance used as a divisor (direction cosines):
                                  far below any real distance, only keeps a source exactly on a speaker finite */
#define WC_EPS_NORM   1e-9f    /* floor of divisors that are lengths or squares (margin, |ref->source|, sub distance):
                                  catches 0 without changing any value above ~1 nm */
#define WC_EPS_RAY    1e-12f   /* floor of the length |k| of the sweet-spot ray direction (about 1 m for a point source,
                                  unit for a plane wave): only a source exactly above a speaker gets near it */
#define WC_EPS_CENTRE2 1e-12f  /* [m2] a speaker closer than 1 um to the VBAP centre has no angle (the Pd patch's 1e-12)  */
#define WC_NEAR_R     0.5f     /* [m] around ref within which the sub pan / VBAP direction fades in (min(R/0.5, 1)) */
#define WC_FLOOR_R    3.f      /* the on-array cosine floor reaches 0 at r = 3 rmin (ceff, as in tap()) */
#define WC_ANGLE_TOL  5e-6f    /* [rad] two speaker angles are 'the same' VBAP angle: wfs.vbap rounds them to 1e-6 and
                                  float atan2f/wrap errors stay below ~2e-7, so 5e-6 separates stacked rows from neighbours */
#define WC_AUDIBLE    1e-4f    /* gain (linear, -80 dB) below which a tap counts as silent for the jump test: a delay
                                  jump of a silent tap before and after is inaudible and needs no crossfade */
#define WC_BIG        1e8f     /* 'no candidate yet' of the VBAP search (the Pd patch starts the angle distances at 1e9) */
#define WC_PAIR_MAX   2.f      /* [rad] a VBAP pair spans at most this angle (about 115 deg): wider gaps (open arrays)
                                  have no bracket, the nearest speaker plays alone (wfsmodel.vbap_gains: wrap(left-right) > 2.0) */
#define WC_SIG_JUMP   0.5f     /* |sigma - sigma_old| above this: the source switched between normal and focused
                                  (sigma = +1/-1): the delays differ completely, so jump instead of ramp */

/* state list: sigma X Y Z G FX FY FZ FC FS K D0 dim rmin A T */
enum { WC_SIG, WC_X, WC_Y, WC_Z, WC_G, WC_FX, WC_FY, WC_FZ, WC_FC, WC_FS, WC_K, WC_D0, WC_DIM, WC_RMIN, WC_A, WC_T,
       WC_NSTATE };
/* VBAP list (wfs.vbap in the Pd version; computed by wc_vbap): vbon b aL aR kl kr Kc cx cy cz */
enum { WC_VON, WC_VB, WC_VAL, WC_VAR, WC_VKL, WC_VKR, WC_VKC, WC_VCX, WC_VCY, WC_VCZ, WC_NVBAP };

typedef struct {                 /* the speaker tables (<ns>-sx ...), n entries each */
    int n;
    const float *sx, *sy, *sz, *nx, *ny, *nz, *w, *r2, *sub, *trim;
} wc_tab;

typedef struct {                 /* settings, set by wfs.config ([v] values) and wfs.vbap */
    float sw_x, sw_y, sw_r, sw_m;   /* sweet spot: centre, radius (0: off), margin */
    float hy_r;                     /* hybrid window radius (0: off or no window mode) */
    int hyb_on;                     /* hybrid on (flag; the [v] float is converted once when loaded) */
    float subpan;                   /* sub direction weighting b */
    float ref[3];                   /* reference point (for pan) */
    int ngrp;                       /* number of subs' directions (ref -> sub), 3 floats each in grp */
    const float *grp;
    float dir[4];                   /* b = 1 - a, fx, fy, fz */
    int hyb_vbap;                   /* hybrid mode: 1 = VBAP pair, 0 = window */
    float refz, hpf;                /* [v refz] z of the reference, [v hpf] the prefilter's nominal gain above its corner */
    int nvpos;                      /* the horizontal positions of all array speakers (<ns>-vpos), x y each in vpos */
    const float *vpos;
    float thr;                      /* jump threshold [ms] */
} wc_cfg;

typedef struct {                 /* outputs (n entries each; gs, gh may be NULL) and the old row (dc, gc, may be NULL) */
    float *dt, *gt, *gs, *gh;
    const float *dc, *gc;
} wc_io;

static inline float wc_clamp01(float e) { return e < 0.f ? 0.f : e > 1.f ? 1.f : e; }

/* sweet-spot window of the speaker at (x0 y0): the state's sigma X Y, centre (cx cy), radius r, margin m */
static inline float wc_window(float sig, float X, float Y, float cx, float cy, float r, float m, float x0, float y0)
{
    if (r <= 0.f) return 1.f;
    m = m > WC_EPS_NORM ? m : WC_EPS_NORM;
    float kx, ky, ray = 0.f, nr = 0.f;
    if (sig == 0.f) { kx = X; ky = Y; } else { kx = sig * (x0 - X); ky = sig * (y0 - Y); }
    float vx = cx - x0, vy = cy - y0;
    if (vx * kx + vy * ky > 0.f) {
        float kn = sqrtf(kx * kx + ky * ky);
        if (kn < WC_EPS_RAY) kn = WC_EPS_RAY;
        float e = wc_clamp01((fabsf(vx * ky - vy * kx) / kn - r) / m);
        ray = e <= 0.f ? 1.f : e >= 1.f ? 0.f : 0.5f + 0.5f * cosf(WC_PI * e);
    }
    if (sig != 0.f && ray < 1.f) {
        float dx = x0 - X, dy = y0 - Y;
        float e = wc_clamp01((sqrtf(dx * dx + dy * dy) - r) / m);
        nr = e <= 0.f ? 1.f : e >= 1.f ? 0.f : 0.5f + 0.5f * cosf(WC_PI * e);
    }
    return ray > nr ? ray : nr;
}

static inline float wc_wrap(float a)  /* (a + pi) mod 2pi - pi, like the expr */
{
    return fmodf(fmodf(a + WC_PI, 2.f * WC_PI) + 2.f * WC_PI, 2.f * WC_PI) - WC_PI;
}

/* VBAP pair of the hybrid's high band: wfsmodel.vbap_gains (Pd: wfs.vbap).  v = vbon b aL aR kl kr Kc cx cy cz.
 * Active only for hybrid on, mode 1 (VBAP) and 2.5D.  The listening point is the sweet spot's centre.  The speaker
 * angles around it come from the 'vpos' lines (all array speakers, also those of other processes); the nearest
 * counter-clockwise (aL) and clockwise (aR) angle bracket the source direction ua, speakers at the same angle (stacked
 * rows; within WC_ANGLE_TOL) are counted (nL, nR) and share the gain: kl = gl / sqrt(nL).  Order of the candidates
 * (rel = wrap(angle - ua)): rel >= 0 counter-clockwise, rel <= 0 clockwise; a speaker exactly in the direction is both. */
static inline void wc_vbap(const float *s, const wc_cfg *c, float *v)
{
    for (int i = 0; i < WC_NVBAP; i++) v[i] = 0.f;
    if (!c->hyb_on || !c->hyb_vbap || s[WC_DIM] != 0.f) return;
    const float cx = c->sw_x, cy = c->sw_y;
    float ux, uy, b;
    if (s[WC_SIG] == 0.f) { ux = -s[WC_X]; uy = -s[WC_Y]; b = 1.f; }          /* plane wave: the direction it comes from */
    else {
        ux = s[WC_X] - cx; uy = s[WC_Y] - cy;
        b = sqrtf(ux * ux + uy * uy) / WC_NEAR_R;                              /* fades in over 0.5 m from the centre */
        if (b > 1.f) b = 1.f;
    }
    const float ua = atan2f(uy, ux);
    float bl = 1e9f, br = 1e9f, aL = 0.f, aR = 0.f, nL = 0.f, nR = 0.f;
    for (int i = 0; i < c->nvpos; i++) {
        float dx = c->vpos[2 * i] - cx, dy = c->vpos[2 * i + 1] - cy;
        if (dx * dx + dy * dy < WC_EPS_CENTRE2) continue;    /* a speaker in the centre has no angle */
        float a = atan2f(dy, dx), rel = wc_wrap(a - ua);
        if (rel >= 0.f) {
            if (rel < bl - WC_ANGLE_TOL) { bl = rel; aL = a; nL = 1.f; }
            else if (rel <= bl + WC_ANGLE_TOL) nL += 1.f;
        }
        if (rel <= 0.f) {
            if (-rel < br - WC_ANGLE_TOL) { br = -rel; aR = a; nR = 1.f; }
            else if (-rel <= br + WC_ANGLE_TOL) nR += 1.f;
        }
    }
    const int okL = bl < WC_BIG, okR = br < WC_BIG;
    float d = wc_wrap(aL - aR);
    const int pair = okL && okR && fabsf(d) > WC_ANGLE_TOL && d <= WC_PAIR_MAX;
    const int left = okL && (!okR || bl <= br);                                  /* no pair: the nearer one plays alone */
    float oL, oR, kl, kr;
    if (pair) {
        float den = sinf(aR - aL);
        float gl = sinf(aR - ua) / den, gr = sinf(ua - aL) / den;               /* VBAP gains of the pair for direction ua */
        gl = gl > 0.f ? gl : 0.f; gr = gr > 0.f ? gr : 0.f;
        float nrm = sqrtf(gl * gl + gr * gr);
        if (nrm < WC_EPS_NORM) nrm = WC_EPS_NORM;
        oL = aL; oR = aR;
        kl = gl / nrm / sqrtf(nL > 1.f ? nL : 1.f);                             /* energy-normalised, / sqrt(speakers there) */
        kr = gr / nrm / sqrtf(nR > 1.f ? nR : 1.f);
    } else {
        float n = left ? nL : nR;
        oL = left ? aL : aR; oR = 1000.f;                                        /* 1000: matches no angle */
        kl = (okL || okR) ? 1.f / sqrtf(n > 1.f ? n : 1.f) : 0.f; kr = 0.f;
    }
    float hp = c->hpf > WC_EPS_NORM ? c->hpf : WC_EPS_NORM;
    v[WC_VON] = 1.f; v[WC_VB] = b; v[WC_VAL] = oL; v[WC_VAR] = oR; v[WC_VKL] = kl; v[WC_VKR] = kr;
    v[WC_VKC] = s[WC_A] * WC_4PI / hp; v[WC_VCX] = cx; v[WC_VCY] = cy; v[WC_VCZ] = c->refz;
}

/* compute all speakers.  Returns 1 if some delay moved by more than thr while audible (the jump flag). */
static inline int wc_compute(const float *s, const wc_cfg *c, const wc_tab *t, wc_io *o)
{
    const float sig = s[WC_SIG], X = s[WC_X], Y = s[WC_Y], Z = s[WC_Z], G = s[WC_G];
    const float FX = s[WC_FX], FY = s[WC_FY], FZ = s[WC_FZ], FC = s[WC_FC], FS = s[WC_FS];
    const float K = s[WC_K], D0 = s[WC_D0], rmin = s[WC_RMIN], A = s[WC_A], T = s[WC_T];
    const int dim = s[WC_DIM] != 0.f, plane = sig == 0.f;
    const float db = c->dir[0], dfx = c->dir[1], dfy = c->dir[2], dfz = c->dir[3];
    const int sweet = c->sw_r > 0.f, hyb = c->hyb_on;
    float vbl[WC_NVBAP];
    wc_vbap(s, c, vbl);
    const int vbon = vbl[WC_VON] != 0.f;
    const int hywin = !vbon && c->hy_r > 0.f;
    const float vb = vbl[WC_VB];
    int jump = 0;

    /* sub weights = wfsmodel.sub_weight (pd pan): the source direction seen from ref, once per source */
    float pdx = 0.f, pdy = 0.f, pdz = 0.f, pb = 0.f, ptot = 0.f;
    int pan = 0;
    if (c->subpan > 0.f && c->ngrp > 0) {
        if (plane) { pdx = -X; pdy = -Y; pdz = -Z; pb = c->subpan; }
        else {
            float vx = X - c->ref[0], vy = Y - c->ref[1], vz = Z - c->ref[2];
            float R = sqrtf(vx * vx + vy * vy + vz * vz), n = R > WC_EPS_NORM ? R : WC_EPS_NORM;
            pdx = vx / n; pdy = vy / n; pdz = vz / n;
            pb = c->subpan * (R / WC_NEAR_R < 1.f ? R / WC_NEAR_R : 1.f);
        }
        for (int j = 0; j < c->ngrp; j++) {
            float v = 1.f - pb + pb * (c->grp[3 * j] * pdx + c->grp[3 * j + 1] * pdy + c->grp[3 * j + 2] * pdz);
            ptot += v > 0.f ? v : 0.f;
        }
        pan = ptot > WC_EPS_NORM;
    }

    for (int k = 0; k < t->n; k++) {
        const float x0 = t->sx[k], y0 = t->sy[k], z0 = t->sz[k];
        float d, aw = 0.f, gs = 0.f, gh = 0.f;
        if (t->sub[k] != 0.f) {                        /* subwoofer = wfsmodel.sub_tap: T - K r2 + trim, gain to the sub row */
            const float r2 = t->r2[k];
            float f = 1.f;
            if (pan) {
                float v = 1.f - pb + pb * (((x0 - c->ref[0]) * pdx + (y0 - c->ref[1]) * pdy + (z0 - c->ref[2]) * pdz)
                                           / (r2 > WC_EPS_NORM ? r2 : WC_EPS_NORM));
                f = (v > 0.f ? v : 0.f) * (float)c->ngrp / ptot;
            }
            d = T - K * r2 + t->trim[k];
            gs = A * WC_4PI * r2 * t->w[k] * f;
        } else {
            const float dx = x0 - X, dy = y0 - Y, dz = z0 - Z;
            const float nx = t->nx[k], ny = t->ny[k], nz = t->nz[k], r2 = t->r2[k];
            float wl = 1.f;                            /* the sweet-spot window, once computed */
            if (plane) {                              /* wfsmodel.tap, sig == 0: X Y Z = propagation direction */
                d = D0 + K * (X * x0 + Y * y0 + Z * z0);
                float cs = X * nx + Y * ny + Z * nz;
                if (cs > 0.f) {
                    if (sweet) wl = wc_window(0.f, X, Y, c->sw_x, c->sw_y, c->sw_r, c->sw_m, x0, y0);
                    aw = wl * G * t->w[k] * cs * (dim ? 1.f : sqrtf(r2));
                }
            } else {
                /* wfsmodel.tap, point / focused: r, pr and the delay in either half space */
                const float r = sqrtf(dx * dx + dy * dy + dz * dz);
                const float pr = dx * nx + dy * ny + dz * nz;   /* > 0: source behind the speaker */
                if (sig * pr >= 0.f) d = D0 + K * sig * r;
                else {   /* continued into the other half space; |d x n|^2 = r^2 - pr^2 without the cancellation */
                    float cx = dy * nz - dz * ny, cy = dz * nx - dx * nz, cz = dx * ny - dy * nx;
                    d = D0 + K * sig * (2.f * sqrtf(cx * cx + cy * cy + cz * cz) - r);
                }
                const float rc = r > rmin ? r : rmin;   /* rc, ceff (with the floor), phi, wf, dr: as in wfsmodel.tap */
                float ce = sig * pr, fl = rmin * (1.f - r / (WC_FLOOR_R * rmin));
                if (fl < 0.f) fl = 0.f;
                if (fl > ce) ce = fl;
                if (ce != 0.f) {                       /* gain 0 otherwise: skip the rest */
                    float wf = 1.f;
                    const float rr = r > WC_EPS_DIST ? r : WC_EPS_DIST;
                    if (sig < 0.f)
                        wf = wc_clamp01((((X - x0) * FX + (Y - y0) * FY + (Z - z0) * FZ) / rr - FC) / FS);
                    if (wf != 0.f) {
                        if (sweet) wl = wc_window(sig, X, Y, c->sw_x, c->sw_y, c->sw_r, c->sw_m, x0, y0);
                        if (wl != 0.f) {
                            float phi;
                            if (dim) phi = 1.f / rc;
                            else {
                                float den = fabsf(r2 + sig * rc);
                                if (den < rmin) den = rmin;
                                phi = sqrtf(r2 / (rc * den));
                            }
                            float dr = 1.f - db + db * (dx * dfx + dy * dfy + dz * dfz) / rr;   /* directivity */
                            aw = wl * G * t->w[k] * (ce / rc) * phi * wf * dr;
                        }
                    }
                }
            }
            if (d < 0.f) d = 0.f;
            d += t->trim[k];                           /* the 'dly' of the setup */
            if (hyb) {                                 /* the hybrid's high band (pd hy) = the band split in wfsmodel.field */
                if (vbon) {
                    float hx = x0 - vbl[WC_VCX], hy = y0 - vbl[WC_VCY], hz = z0 - vbl[WC_VCZ];
                    float ang = atan2f(hy, hx), kk = 0.f;
                    if (fabsf(wc_wrap(ang - vbl[WC_VAL])) < WC_ANGLE_TOL) kk = vbl[WC_VKL];
                    else if (fabsf(wc_wrap(ang - vbl[WC_VAR])) < WC_ANGLE_TOL) kk = vbl[WC_VKR];
                    float cv = kk != 0.f ? kk * sqrtf(hx * hx + hy * hy + hz * hz) * vbl[WC_VKC] : 0.f;
                    gh = vb * cv + (1.f - vb) * aw;
                } else if (aw != 0.f) {
                    float wh = hywin ? wc_window(sig, X, Y, c->sw_x, c->sw_y, c->hy_r, c->sw_m, x0, y0) : 1.f;
                    float q = wh / (wl > WC_EPS_NORM ? wl : WC_EPS_NORM);
                    gh = aw * (q < 1.f ? q : 1.f);
                }
            }
        }
        const float dc = o->dc ? o->dc[k] : 0.f, gc = o->gc ? o->gc[k] : 0.f;
        /* no model counterpart: the jump decision of the voice (dip-and-jump / crossfade vs ramp, see timetest.py) */
        if (fabsf(d - dc) > c->thr && (fabsf(gc) > WC_AUDIBLE || fabsf(aw) > WC_AUDIBLE)) jump = 1;
        o->dt[k] = d;
        o->gt[k] = aw;
        if (o->gs) o->gs[k] = gs;
        if (o->gh) o->gh[k] = gh;
    }
    return jump;
}

#endif
