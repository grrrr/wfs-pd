/* the core of [wfs.calc] as a shared library for test_core.py (ctypes) */
#include "../wfs_calc_core.h"
int wcpy_compute(const float *state, const wc_cfg *c, const wc_tab *t, wc_io *o) { return wc_compute(state, c, t, o); }
void wcpy_vbap(const float *state, const wc_cfg *c, float *v) { wc_vbap(state, c, v); }
