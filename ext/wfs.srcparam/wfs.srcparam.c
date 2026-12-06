/* [wfs.srcparam]: the per-update source parameters of wfs.src~, in C instead of ~25 [expr] objects.
 *
 * Inlet: the state list of wfs.src~, selector first: <1|2> + 30 floats (the state pack of wfs.src~).  Stateless.
 *   selector 1  the sigma update (the pack's cold inlet 29): outlet 3 = sigma (ws_sigma)
 *   selector 2  the full update: outlet 2 = air-damping cutoff [Hz], outlet 1 = tc list (ramp, jump threshold,
 *               xfade), outlet 0 = tap list (16 floats), in this order (right to left)
 * Other selectors and short lists are ignored.  The math is wfs_srcparam_core.h = tools/wfsmodel.py
 * (source_params, damp_cutoff) in float; the vanilla fallback is the abstraction lib/wfs.srcparam.pd. */
#include "m_pd.h"
#include "wfs_srcparam_core.h"

static t_class *wfs_srcparam_class;

typedef struct { t_object x_obj; t_outlet *x_tap, *x_tc, *x_cut, *x_sig; } t_wfs_srcparam;

static void wfs_srcparam_list(t_wfs_srcparam *x, t_symbol *s, int argc, t_atom *argv)
{
    float st[WS_N];
    t_atom out[16];
    int i;
    (void)s;
    if (argc < 1 + WS_N) return;
    for (i = 0; i < WS_N; i++) st[i] = atom_getfloat(argv + 1 + i);
    const int sel = (int)atom_getfloat(argv);
    if (sel == 1) {
        outlet_float(x->x_sig, ws_sigma(st));
    } else if (sel == 2) {
        float tap[16], tc[3];
        ws_tap(st, tap);
        ws_tc(st, tc);
        outlet_float(x->x_cut, ws_cutoff(st));
        for (i = 0; i < 3; i++) SETFLOAT(out + i, tc[i]);
        outlet_list(x->x_tc, &s_list, 3, out);
        for (i = 0; i < 16; i++) SETFLOAT(out + i, tap[i]);
        outlet_list(x->x_tap, &s_list, 16, out);
    }
}

static void *wfs_srcparam_new(void)
{
    t_wfs_srcparam *x = (t_wfs_srcparam *)pd_new(wfs_srcparam_class);
    x->x_tap = outlet_new(&x->x_obj, &s_list);
    x->x_tc = outlet_new(&x->x_obj, &s_list);
    x->x_cut = outlet_new(&x->x_obj, &s_float);
    x->x_sig = outlet_new(&x->x_obj, &s_float);
    return x;
}

void wfs_srcparam_setup(void)
{
    wfs_srcparam_class = class_new(gensym("wfs.srcparam"), (t_newmethod)wfs_srcparam_new, 0,
                                   sizeof(t_wfs_srcparam), 0, 0);
    class_addlist(wfs_srcparam_class, wfs_srcparam_list);
}

/* Pd loads a dotted name through this symbol */
void setup_wfs0x2esrcparam(void) { wfs_srcparam_setup(); }
