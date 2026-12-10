/* [wfs.spkcalc <ns> <nspk> <prefix> <src>]: delay and gain of ONE speaker for the current state of one source, in C.
 *
 * The same as the abstraction lib/wfs.spkcalc.pd (which loads where no binary does); the model is tap(), sweet_window(),
 * sub_tap(), sub_weight() and field() in tools/wfsmodel.py - each block below names the function it mirrors; when the
 * model changes, change both and run tests/calctest.py (the abstraction) and ext/wfs.spkcalc/tests/spkcalctest.py (this).
 *
 *   right inlet   bang: a new source state - reads the [v] values and the sub directions once (everything that does not
 *                 depend on the speaker: sub pan weights, the angles of the window, ...)
 *   left inlet    float k: speaker k = 0 .. nspk-1: computes it, writes dT[k] gT[k] gS[k] gH[k] (the arrays <prefix>_dT ...)
 *                 and outputs 1 if its delay moved by more than the jump threshold from the current row (dC[k], gC[k]) while
 *                 audible, else 0 (the parent decides jump or ramp from the OR of all speakers)
 *
 * Reads (by name, the [v] pointers are taken once at creation; the arrays and the text per bang):
 *   per source  <ns>_<src>_ssig tx ty tz tg tfx tfy tfz tfc td0 ta tt tthr dirb dirx diry dirz, and the VBAP pair of
 *               wfs.vbap: vbon vb vaL vaR vkl vkr vKc
 *   global      <ns>_fsoft K dim rmin sweet_x sweet_y sweet_r sweet_m hyb_act hyb_r subpan refx refy refz
 *   arrays      <ns>_sx sy sz snx sny snz sw sr ssub strim (the Speaker fields of the model), <prefix>_dC gC (the row now)
 *   text        <ns>_subdirs (one line "dx dy dz" per sub: the direction ref -> sub)
 *
 * Precision: everything is computed in t_float, as Pd stores its values: single precision (float and the f-functions
 * sinf, sqrtf, ... - the ESP32 has a single-precision FPU only, double would be emulated) in a normal Pd, double in a
 * Pd compiled with PD_FLOATSIZE=64 (pd64). The thresholds below are chosen for both. */
#include "m_pd.h"
#include <math.h>
#include <stdio.h>
#include <string.h>

#if PD_FLOATSIZE == 64
#define F(fn) fn
#else
#define F(fn) fn##f
#endif
#define K(x) ((t_float)(x))

#define WC_PI K(3.14159265358979323846)
#define WC_4PI (K(4) * WC_PI)    /* surface of the unit sphere: the sub gain A 4 pi r2 w (sub_tap) */

/* Thresholds and floors: the constants of the expr patch this replaces (wfsmodel.py uses the same). */
#define WC_EPS_DIST   K(1e-6)    /* [m] floor of a source-speaker distance used as a divisor (direction cosines): far below any
                                    real distance, only keeps a source exactly on a speaker finite */
#define WC_EPS_NORM   K(1e-9)    /* floor of divisors that are lengths or squares (margin, |ref->source|, sub distance): catches 0
                                    without changing any value above ~1 nm */
#define WC_EPS_RAY    K(1e-12)   /* floor of the length |k| of the sweet-spot ray direction (about 1 m for a point source, unit for a
                                    plane wave): only a source exactly above a speaker gets near it */
#define WC_NEAR_R     K(0.5)     /* [m] around ref within which the sub pan fades in (min(R / 0.5, 1)) */
#define WC_FLOOR_R    K(3)       /* the on-array cosine floor reaches 0 at r = 3 rmin (ceff, as in tap()) */
#define WC_ANGLE_TOL  K(5e-6)    /* [rad] a speaker's angle is 'the' angle of the VBAP pair (wfs.vbap rounds the angles to 1e-6 and
                                    atan2 / wrap errors stay below ~2e-7) */
#define WC_AUDIBLE    K(1e-4)    /* gain (linear, -80 dB) below which a tap counts as silent for the jump test: a delay jump of a
                                    silent tap before and after is inaudible and needs no crossfade */
#define WC_MAXTAB     10

static t_class *wfs_spkcalc_class;

enum { S_SIG, S_X, S_Y, S_Z, S_G, S_FX, S_FY, S_FZ, S_FC, S_D0, S_A, S_T, S_THR, S_DB, S_DFX, S_DFY, S_DFZ,
       S_VON, S_VB, S_VAL, S_VAR, S_VKL, S_VKR, S_VKC, NS };                       /* per source, <ns>_<src>_<name> */
enum { G_FS, G_K, G_DIM, G_RMIN, G_SWX, G_SWY, G_SWR, G_SWM, G_HACT, G_HYR, G_SUBPAN, G_REFX, G_REFY, G_REFZ, NG };   /* global */
enum { T_SX, T_SY, T_SZ, T_NX, T_NY, T_NZ, T_W, T_R2, T_SUB, T_TRIM, NT };         /* the arrays <ns>_<name> */
enum { P_DC, P_GC, P_DT, P_GT, P_GS, P_GH, NP };                                   /* the arrays <prefix>_<name> */

static const char *sname[NS] = { "ssig", "tx", "ty", "tz", "tg", "tfx", "tfy", "tfz", "tfc", "td0", "ta", "tt", "tthr",
                                 "dirb", "dirx", "diry", "dirz", "vbon", "vb", "vaL", "vaR", "vkl", "vkr", "vKc" };
static const char *gname[NG] = { "fsoft", "K", "dim", "rmin", "sweet_x", "sweet_y", "sweet_r", "sweet_m", "hyb_act", "hyb_r",
                                 "subpan", "refx", "refy", "refz" };
static const char *tname[NT] = { "sx", "sy", "sz", "snx", "sny", "snz", "sw", "sr", "ssub", "strim" };
static const char *pname[NP] = { "dC", "gC", "dT", "gT", "gS", "gH" };

typedef struct _wfs_spkcalc {
    t_object x_obj;
    t_outlet *x_out;
    int x_n;
    t_symbol *x_subdirs;
    t_symbol *x_ss[NS], *x_gs[NG], *x_ts[NT], *x_ps[NP];
    t_float *x_sv[NS], *x_gv[NG];
    t_word *x_tw[NT], *x_pw[NP];             /* the arrays of the current update (NULL: missing or too short) */
    /* the state of the current update (the values above, clamped as the patch does) */
    t_float x_sig, x_X, x_Y, x_Z, x_Gn, x_FX, x_FY, x_FZ, x_FC, x_FS, x_Kc, x_D0, x_rmin, x_A, x_T, x_thr;
    t_float x_db, x_dfx, x_dfy, x_dfz, x_swx, x_swy, x_swr, x_swm, x_hyr, x_ref[3];
    int x_dim, x_plane, x_sweet, x_hyb, x_vbon, x_hywin;
    t_float x_vb, x_vaL, x_vaR, x_vkl, x_vkr, x_vKc;
    /* the sub pan weights of the source (sub_weight): the direction ref -> source, its fade b', the sum of the weights */
    int x_pan, x_ngrp;
    t_float x_pdx, x_pdy, x_pdz, x_pb, x_ptot;
    t_float *x_grp;                          /* ngrp x 3, grown as needed */
    int x_grpcap;
    int x_ready;                             /* 1: an update was received and every array was found */
} t_wfs_spkcalc;

static t_float clamp01(t_float e) { return e < 0 ? 0 : e > 1 ? 1 : e; }

static t_float wrap(t_float a)   /* (a + pi) mod 2pi - pi, like the expr of the abstraction */
{
    return F(fmod)(F(fmod)(a + WC_PI, K(2) * WC_PI) + K(2) * WC_PI, K(2) * WC_PI) - WC_PI;
}

/* sweet-spot window of the speaker at (x0 y0) = wfsmodel.sweet_window: the source's sigma X Y, centre (cx cy), radius r, margin m;
 * the maximum of the ray term (the wave front's ray through the speaker passes the centre within r + m) and the near term (a
 * source close to the centre) */
static t_float window(t_float sig, t_float X, t_float Y, t_float cx, t_float cy, t_float r, t_float m, t_float x0, t_float y0)
{
    if (r <= 0) return 1;
    m = m > WC_EPS_NORM ? m : WC_EPS_NORM;
    t_float kx, ky, ray = 0, nr = 0;
    if (sig == 0) { kx = X; ky = Y; } else { kx = sig * (x0 - X); ky = sig * (y0 - Y); }
    const t_float vx = cx - x0, vy = cy - y0;
    if (vx * kx + vy * ky > 0) {
        t_float kn = F(sqrt)(kx * kx + ky * ky);
        if (kn < WC_EPS_RAY) kn = WC_EPS_RAY;
        const t_float e = clamp01((F(fabs)(vx * ky - vy * kx) / kn - r) / m);
        ray = e <= 0 ? 1 : e >= 1 ? 0 : K(0.5) + K(0.5) * F(cos)(WC_PI * e);
    }
    if (sig != 0 && ray < 1) {
        const t_float dx = x0 - X, dy = y0 - Y;
        const t_float e = clamp01((F(sqrt)(dx * dx + dy * dy) - r) / m);
        nr = e <= 0 ? 1 : e >= 1 ? 0 : K(0.5) + K(0.5) * F(cos)(WC_PI * e);
    }
    return ray > nr ? ray : nr;
}

static int getarray(t_symbol *s, int n, t_word **w)
{
    t_garray *a = (t_garray *)pd_findbyclass(s, garray_class);
    int sz;
    return a && garray_getfloatwords(a, &sz, w) && sz >= n;
}

/* a new source state: read the values and prepare what does not depend on the speaker */
static void wfs_spkcalc_upd(t_wfs_spkcalc *x)
{
    const int n = x->x_n;
    x->x_ready = 0;
    for (int i = 0; i < NT; i++)
        if (!getarray(x->x_ts[i], n, &x->x_tw[i])) { pd_error(x, "wfs.spkcalc: array %s missing or too short", x->x_ts[i]->s_name); return; }
    for (int i = 0; i < NP; i++)
        if (!getarray(x->x_ps[i], n, &x->x_pw[i])) { pd_error(x, "wfs.spkcalc: array %s missing or too short", x->x_ps[i]->s_name); return; }
#define SV(i) (*x->x_sv[i])
#define GV(i) (*x->x_gv[i])
    x->x_sig = SV(S_SIG); x->x_X = SV(S_X); x->x_Y = SV(S_Y); x->x_Z = SV(S_Z); x->x_Gn = SV(S_G);
    x->x_FX = SV(S_FX); x->x_FY = SV(S_FY); x->x_FZ = SV(S_FZ); x->x_FC = SV(S_FC);
    x->x_D0 = SV(S_D0); x->x_A = SV(S_A); x->x_T = SV(S_T); x->x_thr = SV(S_THR);
    x->x_db = SV(S_DB); x->x_dfx = SV(S_DFX); x->x_dfy = SV(S_DFY); x->x_dfz = SV(S_DFZ);
    x->x_FS = GV(G_FS) > K(0.001) ? GV(G_FS) : K(0.001);          /* fsoft and rmin: at least 0.001 */
    x->x_rmin = GV(G_RMIN) > K(0.001) ? GV(G_RMIN) : K(0.001);
    x->x_Kc = GV(G_K); x->x_dim = GV(G_DIM) != 0;
    x->x_swx = GV(G_SWX); x->x_swy = GV(G_SWY); x->x_swr = GV(G_SWR); x->x_swm = GV(G_SWM); x->x_hyr = GV(G_HYR);
    x->x_ref[0] = GV(G_REFX); x->x_ref[1] = GV(G_REFY); x->x_ref[2] = GV(G_REFZ);
    x->x_plane = x->x_sig == 0;
    x->x_sweet = x->x_swr > 0;
    x->x_hyb = GV(G_HACT) != 0;
    x->x_vbon = SV(S_VON) != 0;
    x->x_hywin = !x->x_vbon && x->x_hyr > 0;
    x->x_vb = SV(S_VB); x->x_vaL = SV(S_VAL); x->x_vaR = SV(S_VAR); x->x_vkl = SV(S_VKL); x->x_vkr = SV(S_VKR); x->x_vKc = SV(S_VKC);

    /* sub weights = wfsmodel.sub_weight (pd pan): the source direction seen from ref, once per source */
    x->x_pan = 0; x->x_ngrp = 0;
    if (GV(G_SUBPAN) > 0) {
        t_binbuf *bb = text_getbufbyname(x->x_subdirs);
        if (bb) {
            const int na = binbuf_getnatom(bb);
            t_atom *av = binbuf_getvec(bb);
            if (na > x->x_grpcap) {
                x->x_grp = (t_float *)resizebytes(x->x_grp, (size_t)x->x_grpcap * sizeof(t_float), (size_t)na * sizeof(t_float));
                x->x_grpcap = na;
            }
            int m = 0;
            for (int i = 0; i < na; i++) if (av[i].a_type == A_FLOAT) x->x_grp[m++] = av[i].a_w.w_float;
            x->x_ngrp = m / 3;
        }
        if (x->x_ngrp > 0) {
            if (x->x_plane) { x->x_pdx = -x->x_X; x->x_pdy = -x->x_Y; x->x_pdz = -x->x_Z; x->x_pb = GV(G_SUBPAN); }
            else {
                const t_float vx = x->x_X - x->x_ref[0], vy = x->x_Y - x->x_ref[1], vz = x->x_Z - x->x_ref[2];
                const t_float R = F(sqrt)(vx * vx + vy * vy + vz * vz), nn = R > WC_EPS_NORM ? R : WC_EPS_NORM;
                x->x_pdx = vx / nn; x->x_pdy = vy / nn; x->x_pdz = vz / nn;
                x->x_pb = GV(G_SUBPAN) * (R / WC_NEAR_R < 1 ? R / WC_NEAR_R : 1);
            }
            x->x_ptot = 0;
            for (int j = 0; j < x->x_ngrp; j++) {
                const t_float v = 1 - x->x_pb + x->x_pb * (x->x_grp[3 * j] * x->x_pdx + x->x_grp[3 * j + 1] * x->x_pdy + x->x_grp[3 * j + 2] * x->x_pdz);
                x->x_ptot += v > 0 ? v : 0;
            }
            x->x_pan = x->x_ptot > WC_EPS_NORM;
        }
    }
#undef SV
#undef GV
    x->x_ready = 1;
}

/* speaker k: delay d, array gain aw (gT), sub gain gs (gS), hybrid high band gain gh (gH) */
static void wfs_spkcalc_float(t_wfs_spkcalc *x, t_floatarg kf)
{
    const int k = (int)kf;
    if (!x->x_ready || k < 0 || k >= x->x_n) return;
#define T(i) (x->x_tw[i][k].w_float)
    const t_float sig = x->x_sig, X = x->x_X, Y = x->x_Y, Z = x->x_Z;
    const t_float x0 = T(T_SX), y0 = T(T_SY), z0 = T(T_SZ), r2 = T(T_R2), trim = T(T_TRIM);
    t_float d, aw = 0, gs = 0, gh = 0;
    if (T(T_SUB) != 0) {                                /* subwoofer = wfsmodel.sub_tap: T - K r2 + trim, gain to the sub row */
        t_float f = 1;
        if (x->x_pan) {
            const t_float v = 1 - x->x_pb + x->x_pb * (((x0 - x->x_ref[0]) * x->x_pdx + (y0 - x->x_ref[1]) * x->x_pdy +
                                                          (z0 - x->x_ref[2]) * x->x_pdz) / (r2 > WC_EPS_NORM ? r2 : WC_EPS_NORM));
            f = (v > 0 ? v : 0) * (t_float)x->x_ngrp / x->x_ptot;
        }
        d = x->x_T - x->x_Kc * r2 + trim;
        gs = x->x_A * WC_4PI * r2 * T(T_W) * f;
    } else {
        const t_float dx = x0 - X, dy = y0 - Y, dz = z0 - Z;
        const t_float nx = T(T_NX), ny = T(T_NY), nz = T(T_NZ), w = T(T_W);
        const t_float Kc = x->x_Kc, rmin = x->x_rmin;
        t_float wl = 1;                                 /* the sweet-spot window, once computed */
        if (x->x_plane) {                               /* wfsmodel.tap, sig == 0: X Y Z = propagation direction */
            d = x->x_D0 + Kc * (X * x0 + Y * y0 + Z * z0);
            const t_float cs = X * nx + Y * ny + Z * nz;
            if (cs > 0) {
                if (x->x_sweet) wl = window(0, X, Y, x->x_swx, x->x_swy, x->x_swr, x->x_swm, x0, y0);
                aw = wl * x->x_Gn * w * cs * (x->x_dim ? 1 : F(sqrt)(r2));
            }
        } else {
            /* wfsmodel.tap, point / focused: r, pr and the delay in either half space */
            const t_float r = F(sqrt)(dx * dx + dy * dy + dz * dz);
            const t_float pr = dx * nx + dy * ny + dz * nz;   /* > 0: source behind the speaker */
            if (sig * pr >= 0) d = x->x_D0 + Kc * sig * r;
            else {   /* continued into the other half space; |d x n|^2 = r^2 - pr^2 without the cancellation */
                const t_float cx = dy * nz - dz * ny, cy = dz * nx - dx * nz, cz = dx * ny - dy * nx;
                d = x->x_D0 + Kc * sig * (2 * F(sqrt)(cx * cx + cy * cy + cz * cz) - r);
            }
            const t_float rc = r > rmin ? r : rmin;     /* rc, ceff (with the floor), phi, wf, dr: as in wfsmodel.tap */
            t_float ce = sig * pr, fl = rmin * (1 - r / (WC_FLOOR_R * rmin));
            if (fl < 0) fl = 0;
            if (fl > ce) ce = fl;
            if (ce != 0) {                              /* gain 0 otherwise: skip the rest */
                t_float wf = 1;
                const t_float rr = r > WC_EPS_DIST ? r : WC_EPS_DIST;
                if (sig < 0) wf = clamp01((((X - x0) * x->x_FX + (Y - y0) * x->x_FY + (Z - z0) * x->x_FZ) / rr - x->x_FC) / x->x_FS);
                if (wf != 0) {
                    if (x->x_sweet) wl = window(sig, X, Y, x->x_swx, x->x_swy, x->x_swr, x->x_swm, x0, y0);
                    if (wl != 0) {
                        t_float phi;
                        if (x->x_dim) phi = 1 / rc;
                        else {
                            t_float den = F(fabs)(r2 + sig * rc);
                            if (den < rmin) den = rmin;
                            phi = F(sqrt)(r2 / (rc * den));
                        }
                        const t_float dr = 1 - x->x_db + x->x_db * (dx * x->x_dfx + dy * x->x_dfy + dz * x->x_dfz) / rr;   /* directivity */
                        aw = wl * x->x_Gn * w * (ce / rc) * phi * wf * dr;
                    }
                }
            }
        }
        if (d < 0) d = 0;
        d += trim;                                      /* the 'dly' of the setup */
        if (x->x_hyb) {                                 /* the hybrid's high band (pd hy) = the band split in wfsmodel.field */
            if (x->x_vbon) {                            /* VBAP pair (wfs.vbap): the speakers at the pair's angles play */
                const t_float hx = x0 - x->x_swx, hy = y0 - x->x_swy, hz = z0 - x->x_ref[2];
                const t_float ang = F(atan2)(hy, hx);
                t_float kk = 0;
                if (F(fabs)(wrap(ang - x->x_vaL)) < WC_ANGLE_TOL) kk = x->x_vkl;
                else if (F(fabs)(wrap(ang - x->x_vaR)) < WC_ANGLE_TOL) kk = x->x_vkr;
                const t_float cv = kk != 0 ? kk * F(sqrt)(hx * hx + hy * hy + hz * hz) * x->x_vKc : 0;
                gh = x->x_vb * cv + (1 - x->x_vb) * aw;
            } else if (aw != 0) {                       /* window mode: aw min(1, wh / wl) */
                const t_float wh = x->x_hywin ? window(sig, X, Y, x->x_swx, x->x_swy, x->x_hyr, x->x_swm, x0, y0) : 1;
                const t_float q = wh / (wl > WC_EPS_NORM ? wl : WC_EPS_NORM);
                gh = aw * (q < 1 ? q : 1);
            }
        }
    }
#undef T
    /* no model counterpart: the jump decision of the voice (dip-and-jump / crossfade vs ramp, see timetest.py) */
    const t_float dc = x->x_pw[P_DC][k].w_float, gc = x->x_pw[P_GC][k].w_float;
    const int jump = F(fabs)(d - dc) > x->x_thr && (F(fabs)(gc) > WC_AUDIBLE || F(fabs)(aw) > WC_AUDIBLE);
    x->x_pw[P_DT][k].w_float = d;
    x->x_pw[P_GT][k].w_float = aw;
    x->x_pw[P_GS][k].w_float = gs;
    x->x_pw[P_GH][k].w_float = gh;
    outlet_float(x->x_out, jump);
}

static void *wfs_spkcalc_new(t_symbol *s, int argc, t_atom *argv)
{
    (void)s;
    if (argc < 4) { pd_error(NULL, "wfs.spkcalc <ns> <nspk> <prefix> <src>"); return NULL; }
    t_wfs_spkcalc *x = (t_wfs_spkcalc *)pd_new(wfs_spkcalc_class);
    char ns[64], pre[64], nm[160];
    atom_string(argv + 0, ns, sizeof ns);
    atom_string(argv + 2, pre, sizeof pre);               /* the prefix is usually a number ($0 of the caller) */
    x->x_n = (int)atom_getfloat(argv + 1);
    const int src = (int)atom_getfloat(argv + 3);
    snprintf(nm, sizeof nm, "%s_subdirs", ns); x->x_subdirs = gensym(nm);
    for (int i = 0; i < NS; i++) { snprintf(nm, sizeof nm, "%s_%d_%s", ns, src, sname[i]); x->x_ss[i] = gensym(nm); x->x_sv[i] = value_get(x->x_ss[i]); }
    for (int i = 0; i < NG; i++) { snprintf(nm, sizeof nm, "%s_%s", ns, gname[i]); x->x_gs[i] = gensym(nm); x->x_gv[i] = value_get(x->x_gs[i]); }
    for (int i = 0; i < NT; i++) { snprintf(nm, sizeof nm, "%s_%s", ns, tname[i]); x->x_ts[i] = gensym(nm); }
    for (int i = 0; i < NP; i++) { snprintf(nm, sizeof nm, "%s_%s", pre, pname[i]); x->x_ps[i] = gensym(nm); }
    x->x_grp = NULL; x->x_grpcap = 0; x->x_ready = 0;
    inlet_new(&x->x_obj, &x->x_obj.ob_pd, &s_bang, gensym("upd"));
    x->x_out = outlet_new(&x->x_obj, &s_float);
    return x;
}

static void wfs_spkcalc_free(t_wfs_spkcalc *x)
{
    for (int i = 0; i < NS; i++) value_release(x->x_ss[i]);
    for (int i = 0; i < NG; i++) value_release(x->x_gs[i]);
    if (x->x_grp) freebytes(x->x_grp, (size_t)x->x_grpcap * sizeof(t_float));
}

void wfs_spkcalc_setup(void)
{
    wfs_spkcalc_class = class_new(gensym("wfs.spkcalc"), (t_newmethod)wfs_spkcalc_new, (t_method)wfs_spkcalc_free,
                                  sizeof(t_wfs_spkcalc), CLASS_DEFAULT, A_GIMME, 0);
    class_addfloat(wfs_spkcalc_class, wfs_spkcalc_float);
    class_addmethod(wfs_spkcalc_class, (t_method)wfs_spkcalc_upd, gensym("upd"), A_NULL);
}

void setup_wfs0x2espkcalc(void) { wfs_spkcalc_setup(); }
