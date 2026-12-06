/* Core of [wfs.srcparam]: the per-update source parameters of wfs.src~ in float, host-testable without Pd.
 *
 * Input is the state list of wfs.src~ (30 floats, indices 0..29 = $f1..$f30 of the abstraction's expr):
 *   0-2 x y z   3 type (0 auto, 1 point, 2 focused, 3 plane)   4 gain [dB]   5 rolloff [dB/doubling]   6 maxamp [m]
 *   7 damp   8 ramp [ms]   9 doppler   10 maxdoppler   11 xfade [ms]   12 focusdir given   13-15 focus direction
 *   16 focuswidth [deg]   17 on   18-20 ref   21 c [m/s]   22 d0 [ms]   23 dim   24 rmin   25 flo [Hz]   26 hysteresis
 *   27 fsoft   28 sigma (the last)   29 hull distance of the source (> 0 inside the listening area)
 * The functions are tools/wfsmodel.py in float: ws_sigma = the auto/point/focused rule of source_params(), ws_cutoff =
 * damp_cutoff(), ws_tap = source_params() (the 16-element tap list: sigma X Y Z G FX FY FZ FC FS K D0 dim rmin A T;
 * for plane waves X Y Z is the propagation direction u = (ref - x)/R), ws_tc = the three time parameters of tapmatrix~. */
#ifndef WFS_SRCPARAM_CORE_H
#define WFS_SRCPARAM_CORE_H
#include <math.h>

#define WS_N 30
#define WS_TWO_PI 6.283185307179586f
#define WS_DB_PER_DOUBLING 6.0206f   /* the model's 20 log10(2): rolloff [dB/doubling] -> exponent */
#define WS_DEG2RAD_HALF 0.008726646259971648f   /* pi/360: cos(width/2) */
#define WS_EPS_U 1e-6f     /* floor of R for the plane-wave direction u (the model's max(|v|, 1e-6)) */
#define WS_EPS_R 1e-3f     /* floor of R for the damping cutoff and the focus direction (the model's 1e-3) */
#define WS_EPS_G 0.1f      /* floor of R in the distance law of the gain G: max(R, 0.1) */
#define WS_OFF 1e6f        /* cutoff = off */

static inline float ws_fmaxf(float a, float b) { return a > b ? a : b; }

static inline float ws_dist(const float *s) /* R = |x - ref| */
{
    const float dx = s[0] - s[18], dy = s[1] - s[19], dz = s[2] - s[20];
    return sqrtf(dx * dx + dy * dy + dz * dz);
}

/* sigma: +1 normal point source, -1 focused, 0 plane (source_params(): the type, else the hysteresis band) */
static inline float ws_sigma(const float *s)
{
    const int type = (int)s[3];
    if (type == 3) return 0.f;
    if (type == 1) return 1.f;
    if (type == 2) return -1.f;
    if (s[29] > s[26]) return -1.f;       /* more than hyst inside: focused */
    if (s[29] < 0.f) return 1.f;          /* outside: normal */
    if (s[28] == 0.f) return s[29] > 0.f ? -1.f : 1.f;   /* from a plane wave: by the sign */
    return s[28];                          /* else unchanged */
}

/* damp_cutoff(): one-pole low-pass cutoff [Hz] of the air damping = 100000 / (R damp^3) */
static inline float ws_cutoff(const float *s)
{
    if (s[28] == 0.f || s[7] <= 0.f) return WS_OFF;
    return 100000.f / (ws_fmaxf(ws_dist(s), WS_EPS_R) * s[7] * s[7] * s[7]);
}

/* tc: ramp, jump threshold (ramp * maxdoppler with Doppler on, else 0: every change jumps), xfade (>= 1) */
static inline void ws_tc(const float *s, float *o)
{
    o[0] = s[8];
    o[1] = s[9] != 0.f ? s[8] * s[10] : 0.f;
    o[2] = ws_fmaxf(s[11], 1.f);
}

/* source_params(): the 16-element tap list.  s[28] must be the sigma that ws_sigma() settled. */
static inline void ws_tap(const float *s, float *o)
{
    const float sig = s[28], R = ws_dist(s), C_k = WS_TWO_PI * s[25] / s[21];
    const float C = s[23] != 0.f ? 2.f * C_k : 2.f * sqrtf(WS_TWO_PI * C_k);   /* wfs_constant(): 2.5D / 3D */
    const float level = powf(10.f, s[4] / 20.f) * s[17];
    const float Rm = ws_fmaxf(s[6], 0.01f);
    const float law = sig == 0.f ? 1.f : powf(ws_fmaxf(R, Rm) / Rm, s[5] / WS_DB_PER_DOUBLING);   /* beyond maxamp: rolloff */
    const float K = 1000.f / s[21];
    o[0] = sig;
    if (sig == 0.f) {                       /* plane wave: u = (ref - x)/R, the direction it comes from */
        const float n = ws_fmaxf(R, WS_EPS_U), ux = (s[18] - s[0]) / n, uy = (s[19] - s[1]) / n, uz = (s[20] - s[2]) / n;
        o[1] = ux; o[2] = uy; o[3] = uz;
        o[11] = s[22] - K * (ux * s[18] + uy * s[19] + uz * s[20]);   /* the wave front passes ref at d0 */
    } else {
        o[1] = s[0]; o[2] = s[1]; o[3] = s[2];
        o[11] = s[22];
    }
    o[4] = C * level * (sig == 0.f ? 1.f : ws_fmaxf(R, WS_EPS_G) * law);   /* G = C level max(R, 0.1) (...)^alpha */
    if (s[12] != 0.f) { o[5] = s[13]; o[6] = s[14]; o[7] = s[15]; }          /* the given focus direction */
    else if (R > WS_EPS_R) {                                                   /* towards ref */
        const float n = ws_fmaxf(R, WS_EPS_R);
        o[5] = (s[18] - s[0]) / n; o[6] = (s[19] - s[1]) / n; o[7] = (s[20] - s[2]) / n;
    } else { o[5] = 0.f; o[6] = 1.f; o[7] = 0.f; }                              /* source on ref: (0 1 0) */
    {
        const float w = s[16] < 0.f ? 0.f : s[16] > 360.f ? 360.f : s[16];
        o[8] = cosf(w * WS_DEG2RAD_HALF);                                       /* FC = cos(width/2) */
    }
    o[9] = ws_fmaxf(s[27], 0.001f);
    o[10] = K;
    o[12] = s[23];
    o[13] = ws_fmaxf(s[24], 0.001f);
    o[14] = sig == 0.f ? level : level * law;   /* A: amplitude at ref (sub_tap) */
    o[15] = s[22] + (sig == 0.f ? 0.f : K * R);  /* T: time of the wave front at ref */
}

#endif
