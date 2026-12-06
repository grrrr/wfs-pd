/* the core of [wfs.srcparam] as a shared library for test_core.py (ctypes) */
#include "../wfs_srcparam_core.h"
float wspy_sigma(const float *s) { return ws_sigma(s); }
float wspy_cutoff(const float *s) { return ws_cutoff(s); }
void wspy_tap(const float *s, float *o) { ws_tap(s, o); }
void wspy_tc(const float *s, float *o) { ws_tc(s, o); }
