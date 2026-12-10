/* [wfs.srctap <ns> <src>]: the per-update source parameters of wfs.src~ ("tap values"), in C.
 *
 * The same as the abstraction lib/wfs.srctap.pd (which loads where no binary does): any message = bang; computes in this
 * order sigma, R, direction, gain, delay, focus, then outputs a bang (the caller, wfs.src~, tells wfs.calc that the values
 * are ready). Everything is read from and written to [v] values:
 *   reads   <ns>_<src>_stype shull sx sy sz sfw sfg sfgx sfgy sfgz smx sro  and  <ns>_hyst rx ry rz C d0 K
 *   writes  <ns>_<src>_ssig sR tx ty tz tg ta td0 tt tfx tfy tfz tfc
 * (see lib/wfs.srctap.pd and source_params in tools/wfsmodel.py for the meaning).
 *
 * Precision: everything is computed in t_float, as Pd stores its values: single precision (float and the f-functions - the
 * ESP32 has a single-precision FPU only, double would be emulated) in a normal Pd, double in a Pd compiled with PD_FLOATSIZE=64. */
#include "m_pd.h"
#include <math.h>
#include <stdio.h>

#if PD_FLOATSIZE == 64
#define F(fn) fn
#else
#define F(fn) fn##f
#endif
#define K(x) ((t_float)(x))

#define WT_EPS_DIST K(1e-6)       /* [m] floor of the divisor R when the source is at the reference point (unit vector, delay offset) */
#define WT_FOCUS_EPS K(0.001)     /* [m] a focused source this close to the reference point has no direction: (0, 1, 0) */
#define WT_SMX_MIN K(0.01)        /* [m] floor of the 'maximum amplitude radius' smx (the air rolloff starts there) */
#define WT_RO_DB K(6.0206)        /* [dB] 20 log10(2): the rolloff sro is given in dB per doubling of the distance */
#define WT_R_MIN K(0.1)           /* [m] floor of R in the gain G = C max(R, 0.1) A: no gain explosion near the reference point */
#define WT_DEG2HALFRAD K(0.008726646259971648)   /* pi / 360: half the focus width in radians from degrees */
#define WT_FW_MAX K(360)          /* [deg] the focus width is clamped to 0..360 */

static t_class *wfs_srctap_class;

enum { S_TYPE, S_HULL, S_SX, S_SY, S_SZ, S_FW, S_FG, S_FGX, S_FGY, S_FGZ, S_MX, S_RO, NS };            /* inputs of the source */
enum { O_SIG, O_R, O_TX, O_TY, O_TZ, O_TG, O_TA, O_TD0, O_TT, O_TFX, O_TFY, O_TFZ, O_TFC, NO };        /* outputs of the source */
enum { G_HYST, G_RX, G_RY, G_RZ, G_C, G_D0, G_K, NG };                                                  /* the globals */

typedef struct _wfs_srctap {
    t_object x_obj;
    t_outlet *x_out;
    t_float *x_s[NS], *x_o[NO], *x_g[NG];
    t_symbol *x_ss[NS], *x_os[NO], *x_gs[NG];
} t_wfs_srctap;

static void wfs_srctap_bang(t_wfs_srctap *x)
{
    const t_float sx = *x->x_s[S_SX], sy = *x->x_s[S_SY], sz = *x->x_s[S_SZ];
    const t_float rx = *x->x_g[G_RX], ry = *x->x_g[G_RY], rz = *x->x_g[G_RZ];
    const t_float hull = *x->x_s[S_HULL];
    t_float sig, R, rr;
    /* sigma: the type fixes it (1 front, 2 back, 3 none = focused); otherwise (auto) from the hull distance with the hysteresis */
    {
        const t_float type = *x->x_s[S_TYPE];   /* like [select 1 2 3]: exact values, anything else = auto */
        const t_float old = *x->x_o[O_SIG];
        if (type == 1) sig = 1;
        else if (type == 2) sig = -1;
        else if (type == 3) sig = 0;
        else if (hull > *x->x_g[G_HYST]) sig = -1;
        else if (hull < 0) sig = 1;
        else if (old == 0) sig = hull > 0 ? -1 : 1;
        else sig = old;
        *x->x_o[O_SIG] = sig;
    }
    /* R: the distance to the reference point */
    R = F(sqrt)((sx - rx) * (sx - rx) + (sy - ry) * (sy - ry) + (sz - rz) * (sz - rz));
    *x->x_o[O_R] = R;
    rr = R > WT_EPS_DIST ? R : WT_EPS_DIST;
    /* direction: the position, or (focused) the unit vector towards the reference point */
    if (sig == 0) { *x->x_o[O_TX] = (rx - sx) / rr; *x->x_o[O_TY] = (ry - sy) / rr; *x->x_o[O_TZ] = (rz - sz) / rr; }
    else { *x->x_o[O_TX] = sx; *x->x_o[O_TY] = sy; *x->x_o[O_TZ] = sz; }
    /* gain: G (speaker independent) and the rolloff A beyond the radius of the maximum amplitude */
    {
        const t_float C = *x->x_g[G_C];
        if (sig == 0) { *x->x_o[O_TA] = 1; *x->x_o[O_TG] = C; }
        else {
            const t_float m = *x->x_s[S_MX] > WT_SMX_MIN ? *x->x_s[S_MX] : WT_SMX_MIN;
            const t_float a = F(pow)((R > m ? R : m) / m, *x->x_s[S_RO] / WT_RO_DB);
            *x->x_o[O_TA] = a;
            *x->x_o[O_TG] = C * (R > WT_R_MIN ? R : WT_R_MIN) * a;
        }
    }
    /* delay: D0 (focused: moved along the direction to the reference point) and T = D0 + K R */
    {
        const t_float d0 = *x->x_g[G_D0], k = *x->x_g[G_K];
        if (sig == 0) {
            *x->x_o[O_TD0] = d0 - k * ((rx - sx) * rx + (ry - sy) * ry + (rz - sz) * rz) / rr;
            *x->x_o[O_TT] = d0;
        } else {
            *x->x_o[O_TD0] = d0;
            *x->x_o[O_TT] = d0 + k * R;
        }
    }
    /* focus: the direction (given, or the unit vector from the source to the reference point) and cos(width / 2) */
    {
        t_float w = *x->x_s[S_FW];
        w = w < 0 ? 0 : (w > WT_FW_MAX ? WT_FW_MAX : w);
        *x->x_o[O_TFC] = F(cos)(w * WT_DEG2HALFRAD);
        if (*x->x_s[S_FG] != 0) { *x->x_o[O_TFX] = *x->x_s[S_FGX]; *x->x_o[O_TFY] = *x->x_s[S_FGY]; *x->x_o[O_TFZ] = *x->x_s[S_FGZ]; }
        else if (R >= WT_FOCUS_EPS) { *x->x_o[O_TFX] = (rx - sx) / R; *x->x_o[O_TFY] = (ry - sy) / R; *x->x_o[O_TFZ] = (rz - sz) / R; }
        else { *x->x_o[O_TFX] = 0; *x->x_o[O_TFY] = 1; *x->x_o[O_TFZ] = 0; }
    }
    outlet_bang(x->x_out);
}

static void wfs_srctap_any(t_wfs_srctap *x, t_symbol *s, int argc, t_atom *argv)
{
    (void)s; (void)argc; (void)argv;
    wfs_srctap_bang(x);
}

static void *wfs_srctap_new(t_symbol *ns, t_floatarg src)
{
    t_wfs_srctap *x = (t_wfs_srctap *)pd_new(wfs_srctap_class);
    static const char *sn[NS] = { "stype", "shull", "sx", "sy", "sz", "sfw", "sfg", "sfgx", "sfgy", "sfgz", "smx", "sro" };
    static const char *on[NO] = { "ssig", "sR", "tx", "ty", "tz", "tg", "ta", "td0", "tt", "tfx", "tfy", "tfz", "tfc" };
    static const char *gn[NG] = { "hyst", "rx", "ry", "rz", "C", "d0", "K" };
    char nm[128];
    for (int i = 0; i < NS; i++) { snprintf(nm, sizeof nm, "%s_%d_%s", ns->s_name, (int)src, sn[i]); x->x_ss[i] = gensym(nm); x->x_s[i] = value_get(x->x_ss[i]); }
    for (int i = 0; i < NO; i++) { snprintf(nm, sizeof nm, "%s_%d_%s", ns->s_name, (int)src, on[i]); x->x_os[i] = gensym(nm); x->x_o[i] = value_get(x->x_os[i]); }
    for (int i = 0; i < NG; i++) { snprintf(nm, sizeof nm, "%s_%s", ns->s_name, gn[i]); x->x_gs[i] = gensym(nm); x->x_g[i] = value_get(x->x_gs[i]); }
    x->x_out = outlet_new(&x->x_obj, &s_bang);
    return x;
}

static void wfs_srctap_free(t_wfs_srctap *x)
{
    for (int i = 0; i < NS; i++) value_release(x->x_ss[i]);
    for (int i = 0; i < NO; i++) value_release(x->x_os[i]);
    for (int i = 0; i < NG; i++) value_release(x->x_gs[i]);
}

void wfs_srctap_setup(void)
{
    wfs_srctap_class = class_new(gensym("wfs.srctap"), (t_newmethod)wfs_srctap_new, (t_method)wfs_srctap_free,
                                 sizeof(t_wfs_srctap), CLASS_DEFAULT, A_SYMBOL, A_DEFFLOAT, 0);
    class_addbang(wfs_srctap_class, wfs_srctap_bang);
    class_addanything(wfs_srctap_class, wfs_srctap_any);
}

void setup_wfs0x2esrctap(void) { wfs_srctap_setup(); }
