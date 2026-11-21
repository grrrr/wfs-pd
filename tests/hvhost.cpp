// Minimal offline host for hvcc-compiled WFS cores (used by tests/hvtest.py).
//   hvhost <out.f32> <seconds> <impulse-time-s> [param=value ...]
// Feeds a unit impulse into input 0, writes all outputs (+ the input as last
// channel) as interleaved float32. Env HV_POOL_KB: message pool size in kB (default 10).
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>
#include "Heavy_wfs.h"
#include "HvHeavy.h"

int main(int argc, char **argv) {
  if (argc < 4) { fprintf(stderr, "usage: %s out.f32 seconds impulse-time [param=value ...]\n", argv[0]); return 1; }
  const double sr = 48000.0;
  const int block = 64;
  // message pool (kB): large setups queue many configuration messages at load (env HV_POOL_KB, default 10)
  const char *pool = getenv("HV_POOL_KB");
  HeavyContextInterface *ctx = hv_wfs_new_with_options(sr, pool ? atoi(pool) : 10, 2, 2);
  const int nin = hv_getNumInputChannels(ctx), nout = hv_getNumOutputChannels(ctx);
  const long nframes = (long)(atof(argv[2]) * sr), timp = (long)(atof(argv[3]) * sr);
  std::vector<float> in((size_t)nin * block), out((size_t)nout * block), inter, src;
  for (int a = 4; a < argc; ++a)  // optional input signal: in=<mono float32 file> (to all inputs)
    if (!strncmp(argv[a], "in=", 3)) {
      FILE *fi = fopen(argv[a] + 3, "rb");
      float v;
      while (fi && fread(&v, sizeof(float), 1, fi) == 1) src.push_back(v);
      if (fi) fclose(fi);
    }
  FILE *f = fopen(argv[1], "wb");
  bool sent = false;
  for (long t = 0; t < nframes; t += block) {
    if (!sent && t >= (long)(0.01 * sr)) {  // parameters after the initial loadbangs
      for (int a = 4; a < argc; ++a) {
        if (!strncmp(argv[a], "in=", 3)) continue;
        std::string s(argv[a]);
        size_t eq = s.find('=');
        hv_sendFloatToReceiver(ctx, hv_stringToHash(s.substr(0, eq).c_str()), (float)atof(s.substr(eq + 1).c_str()));
      }
      sent = true;
    }
    std::fill(in.begin(), in.end(), 0.f);
    if (timp >= t && timp < t + block && nin > 0) in[timp - t] = 1.f;  // channel 0
    for (int c = 0; c < nin && !src.empty(); ++c)
      for (int i = 0; i < block; ++i) in[(size_t)c * block + i] += (t + i) < (long)src.size() ? src[t + i] : 0.f;
    hv_processInline(ctx, in.data(), out.data(), block);
    inter.assign((size_t)(nout + 1) * block, 0.f);
    for (int i = 0; i < block; ++i) {
      for (int c = 0; c < nout; ++c) inter[i * (nout + 1) + c] = out[(size_t)c * block + i];
      inter[i * (nout + 1) + nout] = nin > 0 ? in[i] : 0.f;
    }
    fwrite(inter.data(), sizeof(float), inter.size(), f);
  }
  fclose(f);
  printf("%d %d\n", nin, nout);
  fprintf(stderr, "context bytes %d\n", hv_getSize(ctx));
  hv_delete(ctx);
  return 0;
}
