/* [wfs.vbap <ns> <src>]: the VBAP pair of the hybrid's high band for one source, in C.
 *
 * The same as the abstraction lib/wfs.vbap.pd (which loads where no binary does): any message = bang. Reads the [v] values
 * <ns>_<src>_ssig tx ty ta and <ns>_hyb_act hyb_m dim sweet_x sweet_y hpf and the text <ns>_vpos (one line "x y" per array
 * speaker; a leading symbol is skipped), writes <ns>_<src>_vbon vb vaL vaR vkl vkr vKc (see the abstraction and vbap_gains in tools/wfsmodel.py).
 *
 * Precision: everything is computed in t_float, as Pd stores its values: single precision (float and the f-functions
 * sinf, atan2f, fmodf, sqrtf - the ESP32 has a single-precision FPU only, double would be emulated) in a normal Pd,
 * double (and sin, atan2, ...) in a Pd compiled with PD_FLOATSIZE=64 (pd64). The angle tolerance below is chosen for both. */
#include "m_pd.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

#if PD_FLOATSIZE == 64
#define F(fn) fn
#else
#define F(fn) fn##f
#endif
#define K(x) ((t_float)(x))

#define WV_PI K(3.14159265358979323846)
#define WV_2PI (K(2) * WV_PI)
#define WV_4PI (K(4) * WV_PI)    /* surface of the unit sphere: vKc = A 4 pi / hpf, the calibration of the pair's gain (sub_tap) */
#define WV_ANGLE_TOL K(5e-6)     /* [rad] two speaker angles are 'the same' (stacked rows) or one is nearer than the other: float
                                    atan2f / wrap errors stay below ~2e-7, so 5e-6 separates stacked rows from neighbours */
#define WV_REL_MAX K(3.2)        /* [rad] a bracketing speaker is at most this far (a bit over pi; the pi of exactly opposite
                                    directions plus the tolerance) from the source direction */
#define WV_BIG K(1e8)            /* 'no candidate yet': the angle distances start at 1e9 (the Pd patch), anything above 1e8 counts as none */
#define WV_PAIR_MAX K(2)         /* [rad] a pair spans at most this angle (about 115 deg): wider gaps (open arrays) fall back to the nearest speaker */
#define WV_NEAR_R K(0.5)         /* [m] the VBAP fades in over this distance of the source from the centre (b = min(R / 0.5, 1)) */
#define WV_EPS_CENTRE2 K(1e-12)  /* [m2] a speaker closer than 1 um to the centre has no angle */
#define WV_EPS_NORM K(1e-9)      /* floor of divisors (|pair gains|, hpf) */
#define WV_NOANGLE K(1000)       /* vaR without a pair: matches no speaker angle */

static t_class *wfs_vbap_class;

enum { G_ACT, G_M, G_DIM, G_SX, G_SY, G_HPF, NG };
enum { S_SIG, S_TX, S_TY, S_TA, NS };
enum { O_ON, O_B, O_AL, O_AR, O_KL, O_KR, O_KC, NO };

typedef struct _wfs_vbap {
    t_object x_obj;
    t_symbol *x_vpos;
    t_float *x_g[NG], *x_s[NS], *x_o[NO];
    t_symbol *x_gs[NG], *x_ss[NS], *x_os[NO];
} t_wfs_vbap;

static t_float wrap(t_float a)   /* (a + pi) mod 2pi - pi, like the expr of the abstraction */
{
    return F(fmod)(F(fmod)(a + WV_PI, WV_2PI) + WV_2PI, WV_2PI) - WV_PI;
}

static void wfs_vbap_bang(t_wfs_vbap *x)
{
    const t_float sx = *x->x_g[G_SX], sy = *x->x_g[G_SY];
    const int active = *x->x_g[G_ACT] != 0 && *x->x_g[G_M] == 1 && *x->x_g[G_DIM] == 0;
    t_float b, ua, bl = K(1e9), br = K(1e9), aL = 0, aR = 0, nL = 0, nR = 0;
    *x->x_o[O_ON] = active;
    if (!active) return;
    {
        const t_float tx = *x->x_s[S_TX], ty = *x->x_s[S_TY], hpf = *x->x_g[G_HPF];
        if (*x->x_s[S_SIG] == 0) { b = 1; ua = F(atan2)(-ty, -tx); }          /* plane wave: the direction it comes from */
        else {
            b = F(sqrt)((tx - sx) * (tx - sx) + (ty - sy) * (ty - sy)) / WV_NEAR_R;
            if (b > 1) b = 1;
            ua = F(atan2)(ty - sy, tx - sx);
        }
        *x->x_o[O_KC] = *x->x_s[S_TA] * WV_4PI / (hpf > WV_EPS_NORM ? hpf : WV_EPS_NORM);
    }
    *x->x_o[O_B] = b;
    {   /* the speakers: the best counter-clockwise (bl) and clockwise (br) candidate and the speakers at their angles */
        t_binbuf *bb = text_getbufbyname(x->x_vpos);
        if (bb) {
            const int na = binbuf_getnatom(bb);
            t_atom *av = binbuf_getvec(bb);
            t_float px = 0;
            int have = 0;
            for (int i = 0; i < na; i++) {
                if (av[i].a_type != A_FLOAT) continue;     /* a selector in front of x y */
                if (!have) { px = av[i].a_w.w_float; have = 1; continue; }
                have = 0;
                const t_float py = av[i].a_w.w_float;
                if ((px - sx) * (px - sx) + (py - sy) * (py - sy) < WV_EPS_CENTRE2) continue;   /* in the centre: no angle */
                const t_float a = F(atan2)(py - sy, px - sx), d = wrap(a - ua);
                if (d >= 0 && d <= WV_REL_MAX && d < bl - WV_ANGLE_TOL) { bl = d; aL = a; nL = 1; }
                else if (d >= 0 && d <= WV_REL_MAX && d <= bl + WV_ANGLE_TOL) nL += 1;
                if (d <= 0 && d >= -WV_REL_MAX && -d < br - WV_ANGLE_TOL) { br = -d; aR = a; nR = 1; }
                else if (d <= 0 && d >= -WV_REL_MAX && -d <= br + WV_ANGLE_TOL) nR += 1;
            }
        }
    }
    {
        const t_float dd = wrap(aL - aR);
        const int okL = bl < WV_BIG, okR = br < WV_BIG;
        const int pair = okL && okR && F(fabs)(dd) > WV_ANGLE_TOL && dd <= WV_PAIR_MAX;
        const int left = pair || (okL && (!okR || bl <= br));    /* no pair: the nearer one plays alone */
        t_float gl = 0, gr = 0, nrm = 1;
        if (pair) {
            const t_float den = F(sin)(aR - aL);
            gl = F(sin)(aR - ua) / den; gl = gl > 0 ? gl : 0;      /* VBAP gains of the pair for direction ua */
            gr = F(sin)(ua - aL) / den; gr = gr > 0 ? gr : 0;
            nrm = F(sqrt)(gl * gl + gr * gr);
            if (nrm < WV_EPS_NORM) nrm = WV_EPS_NORM;
        }
        const t_float nl = left ? nL : nR, nr = pair ? nR : 1;
        *x->x_o[O_AL] = left ? aL : aR;
        *x->x_o[O_AR] = pair ? aR : WV_NOANGLE;
        /* energy-normalised, / sqrt(speakers at that angle); alone: gain 1 (0 without any speaker) */
        *x->x_o[O_KL] = (pair ? gl / nrm : (okL || okR)) / F(sqrt)(nl > 1 ? nl : 1);
        *x->x_o[O_KR] = (pair ? gr / nrm : 0) / F(sqrt)(nr > 1 ? nr : 1);
    }
}

static void wfs_vbap_any(t_wfs_vbap *x, t_symbol *s, int argc, t_atom *argv)
{
    (void)s; (void)argc; (void)argv;
    wfs_vbap_bang(x);
}

static void *wfs_vbap_new(t_symbol *ns, t_floatarg src)
{
    t_wfs_vbap *x = (t_wfs_vbap *)pd_new(wfs_vbap_class);
    static const char *gn[NG] = { "hyb_act", "hyb_m", "dim", "sweet_x", "sweet_y", "hpf" };
    static const char *sn[NS] = { "ssig", "tx", "ty", "ta" };
    static const char *on[NO] = { "vbon", "vb", "vaL", "vaR", "vkl", "vkr", "vKc" };
    char nm[128];
    snprintf(nm, sizeof nm, "%s_vpos", ns->s_name);
    x->x_vpos = gensym(nm);
    for (int i = 0; i < NG; i++) { snprintf(nm, sizeof nm, "%s_%s", ns->s_name, gn[i]); x->x_gs[i] = gensym(nm); x->x_g[i] = value_get(x->x_gs[i]); }
    for (int i = 0; i < NS; i++) { snprintf(nm, sizeof nm, "%s_%d_%s", ns->s_name, (int)src, sn[i]); x->x_ss[i] = gensym(nm); x->x_s[i] = value_get(x->x_ss[i]); }
    for (int i = 0; i < NO; i++) { snprintf(nm, sizeof nm, "%s_%d_%s", ns->s_name, (int)src, on[i]); x->x_os[i] = gensym(nm); x->x_o[i] = value_get(x->x_os[i]); }
    return x;
}

static void wfs_vbap_free(t_wfs_vbap *x)
{
    for (int i = 0; i < NG; i++) value_release(x->x_gs[i]);
    for (int i = 0; i < NS; i++) value_release(x->x_ss[i]);
    for (int i = 0; i < NO; i++) value_release(x->x_os[i]);
}

void wfs_vbap_setup(void)
{
    wfs_vbap_class = class_new(gensym("wfs.vbap"), (t_newmethod)wfs_vbap_new, (t_method)wfs_vbap_free,
                               sizeof(t_wfs_vbap), CLASS_DEFAULT, A_SYMBOL, A_DEFFLOAT, 0);
    class_addbang(wfs_vbap_class, wfs_vbap_bang);
    class_addanything(wfs_vbap_class, wfs_vbap_any);
}

void setup_wfs0x2evbap(void) { wfs_vbap_setup(); }
