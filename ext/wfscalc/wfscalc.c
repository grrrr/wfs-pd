/* [wfscalc <ns> <nspk> <dC> <gC> <dT> <gT> <gS> <gH>]: delay and gain of all speakers for one source, in C.
 *
 * Replaces the speaker loop of the former wfs.mcvoice~ (pd calc, sweet, hsweet, sub, pan, hy), now used in wfs.mcvoice~.pd.
 * Messages (all to the one inlet):
 *   list ...      the source state (sigma X Y Z G FX FY FZ FC FS K D0 dim rmin A T; fewer elements set the first ones)
 *   bang          compute all speakers, write dT gT gS gH, output 1 (jump: the row is set at once) or 2 (ramp)
 *   dir b fx fy fz   directivity (b = 1 - a)
 *   thresh ms     jump threshold
 *   reset         forget the last sigma (the next update jumps)
 * Reads (by name, per bang): the tables <ns>-sx sy sz snx sny snz sw sr ssub strim, [v <ns>-sweet-x sweet-y sweet-r sweet-m
 * hyb-r hyb-act hyb-m subpan refz hpf], [text define <ns>-subdirs <ns>-vpos], the message <ns>-g-ref (3 floats), dC and gC (the current row).
 * The math is in wfscalc_core.h (host-testable without Pd) and mirrors tools/wfsmodel.py (tap, sweet_window, sub_tap,
 * the hybrid in field()); the list input is wfsmodel.source_params(), the tables are the Speaker fields.  See the
 * header comment there for the element-by-element correspondence. */
#include "m_pd.h"
#include "wfscalc_core.h"
#include <stdlib.h>
#include <string.h>
#include <stdio.h>

#define WC_MAXGRP 64

static t_class *wfscalc_class, *wfscalc_ref_class;

struct _wfscalc;
typedef struct { t_pd pd; struct _wfscalc *owner; } t_wfscalc_ref;

typedef struct _wfscalc {
    t_object x_obj;
    t_outlet *x_out;
    int x_n;
    t_symbol *x_ns, *x_dC, *x_gC, *x_dT, *x_gT, *x_gS, *x_gH, *x_refsym, *x_dirsym;
    float x_state[WC_NSTATE];
    float x_sigold;
    wc_cfg x_cfg;
    t_float *x_v[10];                      /* sweet-x sweet-y sweet-r sweet-m hyb-r hyb-act subpan hyb-m refz hpf */
    t_symbol *x_vs[10];
    t_symbol *x_ts[10];                    /* the table names, interned once */
    t_symbol *x_subdirs, *x_vpos;
    float *x_vp;                           /* the vpos positions (x y each), grown as needed */
    int x_vpcap;
    float *x_buf;                          /* 10 tables + dc gc + 4 outputs, n each */
    float x_grp[3 * WC_MAXGRP];
    t_wfscalc_ref *x_ref;
} t_wfscalc;

static const char *tabname[10] = { "sx", "sy", "sz", "snx", "sny", "snz", "sw", "sr", "ssub", "strim" };
static const char *valname[10] = { "sweet-x", "sweet-y", "sweet-r", "sweet-m", "hyb-r", "hyb-act", "subpan", "hyb-m", "refz", "hpf" };

static int wc_getarray(t_symbol *s, int n, t_word **w)
{
    t_garray *a = (t_garray *)pd_findbyclass(s, garray_class);
    int sz;
    if (!a || !garray_getfloatwords(a, &sz, w) || sz < n) return 0;
    return 1;
}

static void wfscalc_bang(t_wfscalc *x)
{
    const int n = x->x_n;
    float *tb[10], *dc = x->x_buf + 10 * n, *gc = dc + n, *o = gc + n;
    t_word *w;
    for (int i = 0; i < 10; i++) {
        tb[i] = x->x_buf + i * n;
        if (!wc_getarray(x->x_ts[i], n, &w)) { pd_error(x, "wfscalc: table %s missing or too short", x->x_ts[i]->s_name); return; }
        for (int k = 0; k < n; k++) tb[i][k] = w[k].w_float;
    }
    if (wc_getarray(x->x_dC, n, &w)) for (int k = 0; k < n; k++) dc[k] = w[k].w_float; else memset(dc, 0, n * sizeof(float));
    if (wc_getarray(x->x_gC, n, &w)) for (int k = 0; k < n; k++) gc[k] = w[k].w_float; else memset(gc, 0, n * sizeof(float));

    wc_cfg *c = &x->x_cfg;
    c->sw_x = *x->x_v[0]; c->sw_y = *x->x_v[1]; c->sw_r = *x->x_v[2]; c->sw_m = *x->x_v[3];
    c->hy_r = *x->x_v[4]; c->hyb_on = *x->x_v[5] != 0.f; c->subpan = *x->x_v[6];
    c->hyb_vbap = *x->x_v[7] == 1.f; c->refz = *x->x_v[8]; c->hpf = *x->x_v[9];
    c->nvpos = 0;
    if (c->hyb_on && c->hyb_vbap) {                /* VBAP: the speaker positions of the array */
        t_binbuf *bb = text_getbufbyname(x->x_vpos);
        if (bb) {
            int na = binbuf_getnatom(bb), m = 0;
            t_atom *av = binbuf_getvec(bb);
            if (na > x->x_vpcap) { x->x_vpcap = na; x->x_vp = (float *)realloc(x->x_vp, (size_t)na * sizeof(float)); }
            for (int i = 0; i < na; i++) if (av[i].a_type == A_FLOAT) x->x_vp[m++] = av[i].a_w.w_float;
            c->nvpos = m / 2;          /* 'vpos x y' lines: the selector is a symbol atom, skipped */
        }
        c->vpos = x->x_vp;
    }
    c->ngrp = 0;
    if (c->subpan > 0.f) {
        t_binbuf *bb = text_getbufbyname(x->x_subdirs);
        if (bb) {
            int na = binbuf_getnatom(bb), m = 0;
            t_atom *av = binbuf_getvec(bb);
            for (int i = 0; i < na && m < 3 * WC_MAXGRP; i++)
                if (av[i].a_type == A_FLOAT) x->x_grp[m++] = av[i].a_w.w_float;
            c->ngrp = m / 3;
        }
        c->grp = x->x_grp;
    }

    wc_tab t = { n, tb[0], tb[1], tb[2], tb[3], tb[4], tb[5], tb[6], tb[7], tb[8], tb[9] };
    wc_io io = { o, o + n, o + 2 * n, o + 3 * n, dc, gc };
    int jump = wc_compute(x->x_state, c, &t, &io);

    t_symbol *dst[4] = { x->x_dT, x->x_gT, x->x_gS, x->x_gH };
    for (int j = 0; j < 4; j++)
        if (wc_getarray(dst[j], n, &w)) for (int k = 0; k < n; k++) w[k].w_float = o[j * n + k];
    float sg = x->x_state[WC_SIG];
    int mode = (jump || fabsf(sg - x->x_sigold) > WC_SIG_JUMP) ? 1 : 2;
    x->x_sigold = sg;
    outlet_float(x->x_out, mode);
}

static void wfscalc_list(t_wfscalc *x, t_symbol *s, int argc, t_atom *argv)
{
    (void)s;
    if (argc > WC_NSTATE) argc = WC_NSTATE;
    for (int i = 0; i < argc; i++) x->x_state[i] = atom_getfloat(argv + i);
}

static void wfscalc_float(t_wfscalc *x, t_floatarg f) { x->x_state[0] = f; }

static void wfscalc_dir(t_wfscalc *x, t_symbol *s, int argc, t_atom *argv)
{
    (void)s;
    for (int i = 0; i < 4 && i < argc; i++) x->x_cfg.dir[i] = atom_getfloat(argv + i);
}

static void wfscalc_thresh(t_wfscalc *x, t_floatarg f) { x->x_cfg.thr = f; }
static void wfscalc_reset(t_wfscalc *x) { x->x_sigold = 99.f; }

static void wfscalc_ref_list(t_wfscalc_ref *r, t_symbol *s, int argc, t_atom *argv)
{
    (void)s;
    for (int i = 0; i < 3 && i < argc; i++) r->owner->x_cfg.ref[i] = atom_getfloat(argv + i);
}

static void *wfscalc_new(t_symbol *s, int argc, t_atom *argv)
{
    (void)s;
    if (argc < 8) { pd_error(0, "wfscalc: arguments <ns> <nspk> <dC> <gC> <dT> <gT> <gS> <gH>"); return 0; }
    t_wfscalc *x = (t_wfscalc *)pd_new(wfscalc_class);
    x->x_ns = atom_getsymbol(argv);
    x->x_n = (int)atom_getfloat(argv + 1);
    if (x->x_n < 1) x->x_n = 1;
    x->x_dC = atom_getsymbol(argv + 2); x->x_gC = atom_getsymbol(argv + 3);
    x->x_dT = atom_getsymbol(argv + 4); x->x_gT = atom_getsymbol(argv + 5);
    x->x_gS = atom_getsymbol(argv + 6); x->x_gH = atom_getsymbol(argv + 7);
    x->x_buf = (float *)calloc((size_t)x->x_n * 16, sizeof(float));
    memset(x->x_state, 0, sizeof x->x_state);
    memset(&x->x_cfg, 0, sizeof x->x_cfg);
    x->x_cfg.dir[0] = 0.f;
    x->x_cfg.thr = 2.f;
    x->x_sigold = 99.f;
    for (int i = 0; i < 10; i++) {
        char nm[64];
        snprintf(nm, sizeof nm, "%s-%s", x->x_ns->s_name, valname[i]);
        x->x_vs[i] = gensym(nm);
        x->x_v[i] = value_get(x->x_vs[i]);
    }
    for (int i = 0; i < 10; i++) {
        char nm[64];
        snprintf(nm, sizeof nm, "%s-%s", x->x_ns->s_name, tabname[i]);
        x->x_ts[i] = gensym(nm);
    }
    { char nm[64]; snprintf(nm, sizeof nm, "%s-subdirs", x->x_ns->s_name); x->x_subdirs = gensym(nm); }
    { char nm[64]; snprintf(nm, sizeof nm, "%s-vpos", x->x_ns->s_name); x->x_vpos = gensym(nm); }
    x->x_vp = 0; x->x_vpcap = 0;
    x->x_ref = (t_wfscalc_ref *)pd_new(wfscalc_ref_class);
    x->x_ref->owner = x;
    { char nm[64]; snprintf(nm, sizeof nm, "%s-g-ref", x->x_ns->s_name); x->x_refsym = gensym(nm); }
    pd_bind(&x->x_ref->pd, x->x_refsym);
    x->x_out = outlet_new(&x->x_obj, &s_float);
    return x;
}

static void wfscalc_free(t_wfscalc *x)
{
    for (int i = 0; i < 10; i++) value_release(x->x_vs[i]);
    pd_unbind(&x->x_ref->pd, x->x_refsym);
    pd_free(&x->x_ref->pd);
    free(x->x_buf);
    free(x->x_vp);
}

void wfscalc_setup(void)
{
    wfscalc_class = class_new(gensym("wfscalc"), (t_newmethod)wfscalc_new, (t_method)wfscalc_free,
                              sizeof(t_wfscalc), CLASS_DEFAULT, A_GIMME, 0);
    class_addbang(wfscalc_class, wfscalc_bang);
    class_addlist(wfscalc_class, wfscalc_list);
    class_addfloat(wfscalc_class, wfscalc_float);
    class_addmethod(wfscalc_class, (t_method)wfscalc_dir, gensym("dir"), A_GIMME, 0);
    class_addmethod(wfscalc_class, (t_method)wfscalc_thresh, gensym("thresh"), A_FLOAT, 0);
    class_addmethod(wfscalc_class, (t_method)wfscalc_reset, gensym("reset"), 0);
    wfscalc_ref_class = class_new(gensym("wfscalc-ref"), 0, 0, sizeof(t_wfscalc_ref), CLASS_PD, 0);
    class_addlist(wfscalc_ref_class, wfscalc_ref_list);
}
