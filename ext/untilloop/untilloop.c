/* [untilloop N]: a counting loop in C, the optional replacement of the abstraction lib/untilloop.pd (same interface).
 *
 *   left inlet   bang: N iterations; float: N iterations too, and N is kept (like [f] in the abstraction)
 *   right inlet  float: sets N (kept; no output)
 *   outlet       the iteration index 0 .. N-1, once per iteration (float, synchronous - the loop runs inside the message)
 * The abstraction is [f N] -> [t a b] -> [until] with a counter; a negative or fractional N counts as its integer part,
 * at least 0.  Pd tries a binary before an abstraction of the same name, so wherever this one loads it shadows
 * lib/untilloop.pd; elsewhere (no binary built, vanilla Pd) the abstraction runs. */
#include "m_pd.h"

static t_class *untilloop_class;

typedef struct _untilloop {
    t_object x_obj;
    t_outlet *x_out;
    t_float x_n;
} t_untilloop;

static void untilloop_run(t_untilloop *x)
{
    int n = x->x_n > 0 ? (int)x->x_n : 0, i;
    for (i = 0; i < n; i++)
        outlet_float(x->x_out, (t_float)i);
}

static void untilloop_float(t_untilloop *x, t_floatarg f)
{
    x->x_n = f;
    untilloop_run(x);
}

static void *untilloop_new(t_floatarg n)
{
    t_untilloop *x = (t_untilloop *)pd_new(untilloop_class);
    x->x_n = n;
    floatinlet_new(&x->x_obj, &x->x_n);
    x->x_out = outlet_new(&x->x_obj, &s_float);
    return x;
}

void untilloop_setup(void)
{
    untilloop_class = class_new(gensym("untilloop"), (t_newmethod)untilloop_new, 0,
                                sizeof(t_untilloop), 0, A_DEFFLOAT, 0);
    class_addbang(untilloop_class, untilloop_run);
    class_addfloat(untilloop_class, untilloop_float);
}
