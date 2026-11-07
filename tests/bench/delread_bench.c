/* Micro-benchmark of Pd's delread4~ inner loop (d_delay.c, sigvd_perform) and
   variants, for many taps reading one delay line, block size 64.

     cc -O3 -ffast-math -funroll-loops -o delread_bench delread_bench.c && ./delread_bench

   V0  Pd 0.56 loop as is ("(1.-frac)" promotes part of the math to double)
   V1  V0 with 1.f
   V2  V1 restructured for the vectoriser: guard zone instead of wrap test, restrict
   V3  delay constant within the block: fixed coefficients, consecutive reads (lower bound)
*/
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define N 64          /* block size */
#define NSAMPS 65536  /* delay buffer */
#define XTRA 4
#define TAPS 1024
#define BLOCKS 7500   /* 10 s at 48 kHz */

typedef float t_sample;

static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + 1e-9 * t.tv_nsec; }

/* V0 / V1: Pd's loop (wp = write position, vp = buffer start incl. XTRA) */
static void v0(const t_sample *in, t_sample *out, t_sample *vp, int phase, t_sample sr)
{
    t_sample limit = NSAMPS - N, fn = N - 1, *wp = vp + phase, *bp;
    int n = N;
    while (n--) {
        t_sample delsamps = sr * (*in++), frac, a, b, c, d, cminusb;
        int idelsamps;
        if (!(delsamps >= 1.00001f)) delsamps = 1.00001f;
        if (delsamps > limit) delsamps = limit;
        delsamps += fn; fn = fn - 1.0f;
        idelsamps = delsamps; frac = delsamps - (t_sample)idelsamps;
        bp = wp - idelsamps;
        if (bp < vp + XTRA) bp += NSAMPS;
        d = bp[-3]; c = bp[-2]; b = bp[-1]; a = bp[0];
        cminusb = c - b;
        *out++ = b + frac * (cminusb - 0.1666667f * (1. - frac) * ((d - a - 3.0f * cminusb) * frac + (d + 2.0f * a - 3.0f * b)));
    }
}

static void v1(const t_sample *in, t_sample *out, t_sample *vp, int phase, t_sample sr)
{
    t_sample limit = NSAMPS - N, fn = N - 1, *wp = vp + phase, *bp;
    int n = N;
    while (n--) {
        t_sample delsamps = sr * (*in++), frac, a, b, c, d, cminusb;
        int idelsamps;
        if (!(delsamps >= 1.00001f)) delsamps = 1.00001f;
        if (delsamps > limit) delsamps = limit;
        delsamps += fn; fn = fn - 1.0f;
        idelsamps = delsamps; frac = delsamps - (t_sample)idelsamps;
        bp = wp - idelsamps;
        if (bp < vp + XTRA) bp += NSAMPS;
        d = bp[-3]; c = bp[-2]; b = bp[-1]; a = bp[0];
        cminusb = c - b;
        *out++ = b + frac * (cminusb - 0.1666667f * (1.f - frac) * ((d - a - 3.0f * cminusb) * frac + (d + 2.0f * a - 3.0f * b)));
    }
}

/* V2: buffer is unwrapped into a linear region (guard copy of the last block) so no wrap test;
   positions are computed as floats, reads are gathers */
static void v2(const t_sample *restrict in, t_sample *restrict out, const t_sample *restrict lin, t_sample sr)
{
    for (int i = 0; i < N; i++) {
        t_sample pos = (t_sample)(i + NSAMPS) - fminf(fmaxf(sr * in[i], 1.00001f), (t_sample)(NSAMPS - N));
        int ip = (int)pos;
        t_sample frac = pos - (t_sample)ip;
        t_sample a = lin[ip + 1], b = lin[ip], c = lin[ip - 1], d = lin[ip - 2];
        t_sample cminusb = c - b;
        frac = 1.f - frac;  /* same convention as Pd: frac measured backwards */
        out[i] = b + frac * (cminusb - 0.1666667f * (1.f - frac) * ((d - a - 3.0f * cminusb) * frac + (d + 2.0f * a - 3.0f * b)));
    }
}

/* V3: one delay per block -> 4 fixed coefficients, consecutive reads (vectorises) */
static void v3(t_sample *restrict out, const t_sample *restrict src, t_sample frac)
{
    t_sample k0 = -frac * (1.f - frac) * (2.f - frac) / 6.f, k1 = (1.f + frac) * (1.f - frac) * (2.f - frac) / 2.f;
    t_sample k2 = (1.f + frac) * frac * (2.f - frac) / 2.f, k3 = -(1.f + frac) * frac * (1.f - frac) / 6.f;
    for (int i = 0; i < N; i++)
        out[i] = k0 * src[i - 1] + k1 * src[i] + k2 * src[i + 1] + k3 * src[i + 2];
}

int main(void)
{
    t_sample *buf = calloc(NSAMPS + XTRA + 2 * N, sizeof(t_sample));
    t_sample *lin = calloc(2 * NSAMPS + 4 * N, sizeof(t_sample));
    t_sample in[TAPS][N], out[N];
    double sink = 0, t, ns;
    const t_sample sr = 48.f;  /* samples per ms */
    for (int i = 0; i < NSAMPS + XTRA; i++) buf[i] = (t_sample)rand() / RAND_MAX - 0.5f;
    for (int i = 0; i < 2 * NSAMPS + 4 * N; i++) lin[i] = (t_sample)rand() / RAND_MAX - 0.5f;
    for (int k = 0; k < TAPS; k++)  /* slowly ramping delays, 5..55 ms */
        for (int i = 0; i < N; i++) in[k][i] = 5.f + 50.f * k / TAPS + 0.001f * i;
    const char *names[] = {"V0 Pd 0.56", "V1 1.f fix", "V2 vectoriser-friendly", "V3 block-constant delay"};
    printf("%d taps, block %d, %d blocks\n", TAPS, N, BLOCKS);
    for (int v = 0; v < 4; v++) {
        t = now();
        for (int blk = 0; blk < BLOCKS; blk++) {
            int phase = XTRA + (blk * N) % (NSAMPS - N);
            for (int k = 0; k < TAPS; k++) {
                switch (v) {
                case 0: v0(in[k], out, buf, phase, sr); break;
                case 1: v1(in[k], out, buf, phase, sr); break;
                case 2: v2(in[k], out, lin + N + (blk * N) % NSAMPS, sr); break;
                default: v3(out, lin + N + 2 + (blk * N) % NSAMPS + (k % 2000), 0.37f); break;
                }
                sink += out[k & (N - 1)];
            }
        }
        ns = (now() - t) / ((double)TAPS * N * BLOCKS) * 1e9;
        printf("%-26s %6.3f ns / tap / sample\n", names[v], ns);
    }
    printf("(checksum %g)\n", sink);
    return 0;
}
