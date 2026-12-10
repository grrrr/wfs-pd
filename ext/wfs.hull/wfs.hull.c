/* [wfs.hull <ns> <src>]: the hull distance of one source, in C.
 *
 * The same as the abstraction lib/wfs.hull.pd (which loads where no binary does).
 *   left inlet   bang: the distance of the source to the listening area's hull = the minimum over all planes i of
 *                n_i . x - d_i (> 0 inside), written to the value <ns>_<src>_shull; no plane (n = 0): -1e9
 *   right inlet  float: n, the number of planes (kept; <ns>_g_nhull sends it)
 * Reads the arrays <ns>_hnx hny hnz hd (the plane normals and offsets) and the values <ns>_<src>_sx sy sz.
 *
 * Precision: t_float like Pd's own values (single precision in a normal Pd, double in a Pd compiled with PD_FLOATSIZE=64). */
#include "m_pd.h"
#include <stdio.h>

#define K(x) ((t_float)(x))
#define WH_NONE K(1e9)       /* 'no plane yet': the start of the minimum (any real distance is below) */
#define WH_NOHULL K(-1e9)    /* no plane at all (n = 0): the abstraction's -1e9 */

static t_class *wfs_hull_class;

typedef struct _wfs_hull {
    t_object x_obj;
    t_float x_n;
    t_symbol *x_hs[4], *x_ss[4];
    t_float *x_s[3], *x_out;
} t_wfs_hull;

static int getarray(t_symbol *s, int n, t_word **w)
{
    t_garray *a = (t_garray *)pd_findbyclass(s, garray_class);
    int sz;
    return a && garray_getfloatwords(a, &sz, w) && sz >= n;
}

static void wfs_hull_bang(t_wfs_hull *x)
{
    const int n = x->x_n > 0 ? (int)x->x_n : 0;
    t_float m = WH_NONE;
    if (n == 0) { *x->x_out = WH_NOHULL; return; }
    {
        t_word *w[4];
        for (int i = 0; i < 4; i++)
            if (!getarray(x->x_hs[i], n, &w[i])) { pd_error(x, "wfs.hull: array %s missing or too short", x->x_hs[i]->s_name); return; }
        const t_float sx = *x->x_s[0], sy = *x->x_s[1], sz = *x->x_s[2];
        for (int i = 0; i < n; i++) {
            const t_float d = w[0][i].w_float * sx + w[1][i].w_float * sy + w[2][i].w_float * sz - w[3][i].w_float;
            if (d < m) m = d;
        }
    }
    *x->x_out = m;
}

static void *wfs_hull_new(t_symbol *ns, t_floatarg src)
{
    t_wfs_hull *x = (t_wfs_hull *)pd_new(wfs_hull_class);
    static const char *hn[4] = { "hnx", "hny", "hnz", "hd" };
    static const char *sn[3] = { "sx", "sy", "sz" };
    char nm[128];
    for (int i = 0; i < 4; i++) { snprintf(nm, sizeof nm, "%s_%s", ns->s_name, hn[i]); x->x_hs[i] = gensym(nm); }
    for (int i = 0; i < 3; i++) { snprintf(nm, sizeof nm, "%s_%d_%s", ns->s_name, (int)src, sn[i]); x->x_ss[i] = gensym(nm); x->x_s[i] = value_get(x->x_ss[i]); }
    snprintf(nm, sizeof nm, "%s_%d_shull", ns->s_name, (int)src);
    x->x_ss[3] = gensym(nm);
    x->x_out = value_get(x->x_ss[3]);
    x->x_n = 0;
    floatinlet_new(&x->x_obj, &x->x_n);
    return x;
}

static void wfs_hull_free(t_wfs_hull *x)
{
    for (int i = 0; i < 4; i++) value_release(x->x_ss[i]);
}

void wfs_hull_setup(void)
{
    wfs_hull_class = class_new(gensym("wfs.hull"), (t_newmethod)wfs_hull_new, (t_method)wfs_hull_free,
                               sizeof(t_wfs_hull), CLASS_DEFAULT, A_SYMBOL, A_DEFFLOAT, 0);
    class_addbang(wfs_hull_class, wfs_hull_bang);
}

void setup_wfs0x2ehull(void) { wfs_hull_setup(); }
