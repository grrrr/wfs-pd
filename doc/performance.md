# CPU and memory: measurements and an estimator

How CPU load and memory grow with the number of sources N and speakers M (N × M taps), for the
engines and platforms we target. Measured with `tests/bench_scaling.py` and fitted with
`tools/bench_fit.py`; the ESP32-P4 board run uses `tests/bench_esp32.py`.

> **Status.** Most tables below were measured before `tapmatrix~`, with the old multichannel engine
> (`sig~` lists, shared `line~`, `delread4~`), and include two variants removed in 2026-11: the classic
> engine (`wfs.system~`, one tap abstraction per source and speaker) and the hvcc-compiled static core.
> They are kept for comparison; their scripts (`tests/bench_engines.py`, `tests/hvhost.cpp`, `wfsgen core`)
> are in the git history. The current engine is measured in [The tap matrix](#the-tap-matrix-tapmatrix);
> with the external it is 3–20× cheaper than the "Pd mc" columns.

## Method

* Setup: M speakers on a circle (r = 2 m), 2.5D, prefilter on; N sources spread around it at 4 m,
  fed with white noise. maxdelay 305 ms (the generator's default for sources up to ~100 m).
* **Static** sources stay put. **Moving** sources rotate and receive a position update every 20 ms
  (f_upd = 50 Hz) for every source.
* Pd runs offline (`-batch`, 48 kHz, block 64). CPU = user + sys time per second of audio, after
  subtracting an empty Pd. Memory = peak RSS above an empty Pd.
* Pd 0.56-2 in Docker (Debian trixie, gcc 14 `-O2`) with two patches from grrrr/pure-data: the
  `catch~` buffer fix and `fix/float_interpolation` ("056opt"; today's default image,
  `PDPATCH=opt`). "056fix" is the same build without the float fix (`PDPATCH=fix`). Re-measured with
  0.56-5 and 0.57-0 (same patches): identical within ±1 %.
* hvcc (removed): the generated static core (`wfsgen core`), compiled with `c++ -O3` and run by
  `tests/hvhost.cpp`. *PyPI* is hvcc 0.17.3 with linear delay interpolation. *Fork* is
  `wfs/hvcc-fixes`, with the SIMD fixes and Pd's 4-point interpolation. NEON is on in both.
* Mac: Apple M1 Pro, one performance core (Docker's Linux VM, arm64).
* RPi4 factor: `tests/bench_engines.py modules8 16` (1024 taps, static; script removed) on a Pi 4 at 1.5 GHz (Debian 12,
  gcc 12, Pd 0.57 master + `catch~` fix, release flags) vs. the same source on the M1 in Docker:
  `wfs.mcsystem~` 34.9 vs. 4.1 ns per tap (`-O2`), 33.4 vs. 3.8 (`-O3`); `wfs.system~` 42.9 vs. 6.4.

## Measured (M1 Pro, % of one core at 48 kHz)

| N × M | taps | Pd mc | Pd mc, moving | Pd classic | Pd classic, moving | Pd mc without float fix | hvcc PyPI (linear) | hvcc fork (4-point) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 4 × 8 | 32 | 1.0 | 1.6 | 1.1 | 1.7 | 1.1 | 0.6 | 1.2 |
| 4 × 16 | 64 | 1.5 | 2.3 | 1.5 | 2.7 | 1.7 | 1.1 | 2.0 |
| 4 × 32 | 128 | 2.8 | 4.3 | 2.7 | 5.9 | 2.9 | 2.2 | 3.7 |
| 8 × 8 | 64 | 2.0 | 3.2 | 2.1 | 3.6 | 2.1 | 1.2 | 2.3 |
| 8 × 16 | 128 | 3.0 | 4.8 | 3.0 | 6.6 | 3.3 | 2.2 | 3.8 |
| 8 × 32 | 256 | 5.0 | 8.2 | 5.1 | 14.6 | 5.5 | 4.4 | 7.8 |
| 16 × 8 | 128 | 4.1 | 6.9 | 4.1 | 8.6 | 4.3 | 2.4 | 4.2 |
| 16 × 16 | 256 | 6.0 | 10.6 | 6.2 | 18.7 | 6.6 | 4.6 | – |
| 16 × 32 | 512 | 9.9 | 16.7 | 10.5 | 41.0 | – | – | – |

hvcc was not built for 16 × 16 (fork) and 16 × 32. The generated C++ for 16 × 32 did not finish
compiling with `-O3` within 30 minutes.

Memory (above an empty Pd, about 10 MB):

| N × M | Pd mc | Pd classic | hvcc code (text + data) | hvcc context | hvcc message pool needed |
| --- | --- | --- | --- | --- | --- |
| 4 × 8 | < 0.1 MB | 2.5 MB | 0.9 MB | 19 KB | 2 KB |
| 4 × 32 | < 0.1 MB | 17.5 MB | 2.9 MB | 32 KB | 8 KB |
| 8 × 16 | 3.7 MB | 22 MB | 3.1 MB | 41 KB | 8 KB |
| 8 × 32 | 3.8 MB | 43 MB | 5.8 MB | 57 KB | 16 KB |
| 16 × 8 | 13.9 MB | 31 MB | 3.5 MB | 61 KB | 8 KB |
| 16 × 32 | 14.2 MB | 92 MB | – | – | – |

The hvcc context is `hv_getSize()` minus the message pool. The delay lines come on top of it
(see below).

## Estimator

CPU, as a fraction of one core:

```
load = k_platform · [ fs · N · (s + t · M)  +  f_upd · N · (u_s + u_t · M) ]
```

* fs: sample rate. f_upd: position updates per second and source (0 for static sources).
* s: per source and sample (input, prefilter, delay write, voice). t: per tap and sample (delay
  read, gain ramp, sum).
* u_s, u_t: control cost of one position update, per source and per tap.
* k_platform: 1 for the M1 Pro, see below for the others.

Fitted on the M1 Pro:

| engine | s [ns] | t [ns] | u_s [µs] | u_t [µs] | fit error |
| --- | --- | --- | --- | --- | --- |
| Pd mc (`wfs.mcsystem~`), 056opt | 28 | 3.2 | 17 | 2.1 | ≤ 11 % |
| Pd mc, without float fix | 26 | 3.7 | 15 | 2.1 | ≤ 10 % |
| Pd classic (`wfs.system~`), 056opt | 26 | 3.5 | n/a, superlinear (see below) | | ≤ 4 % static |
| hvcc PyPI (linear interpolation) | 4 | 3.5 | – | – | ≤ 6 % |
| hvcc fork (4-point interpolation) | 7 | 6.1 | – | – | ≤ 12 % |

Example: 8 sources × 32 speakers, Pd mc, moving at 50 Hz:
48000 · 8 · (28 + 3.2 · 32) ns + 50 · 8 · (17 + 2.1 · 32) µs = 4.9 % + 3.4 % = 8.3 % (measured 8.2 %).

Memory:

```
delay lines   = N · maxdelay · fs · 4 bytes          (305 ms: 59 KB per source; 50 ms: 9.6 KB)
Pd mc         ≈ 10 MB (Pd) + N · ~0.9 MB             (RSS grows in steps; delay lines included)
Pd classic    ≈ 10 MB (Pd) + N · M · ~0.18 MB        (one tap abstraction with its exprs per tap)
hvcc RAM      ≈ 5 KB + N · 2.5 KB + N · M · 125 B + message pool (≈ 64 B · N · M) + delay lines
hvcc code     ≈ N · M · 22 KB                         (statically unrolled: every tap is its own code)
```

## Platforms

Pd runs its DSP on one core. A budget of about 70 % of that core leaves room for audio I/O and
jitter.

| platform | k_platform | budget (one core) | notes |
| --- | --- | --- | --- |
| Mac, M1 Pro | 1 | 70 % | measured |
| CM5 (Cortex-A76, 2.4 GHz, Debian 13, gcc 14) | ≈ 2.7, measured | 70 % | see below for 32 outputs |
| i.MX6ULL (1 × Cortex-A7, 792 MHz, armhf, Debian 10) | ≈ 40–60, measured (taps ≈ 58, per source ≈ 24) | 70 % | see below |
| Raspberry Pi 4 (Cortex-A72, 1.5 GHz, 64-bit OS) | ≈ 8.5, measured (mc engine; classic ≈ 7); see below for 32 outputs | 70 % | 1.8 GHz boards ≈ 7; `delread4~` alone is 9× slower than on the M1 (24 vs. 2.6 ns) |
| ESP32-P4 (2 × RISC-V 360 MHz, single-precision FPU, libpd) | ≈ 50–70 with the float fix, *estimate* (6–8 × the Pi: ¼ of the clock, in-order) | ≈ 60 % (the firmware itself uses ~20 % of the audio core) | `double` is emulated in software: without the float fix `delread4~` becomes several times more expensive |

What this gives, with Pd mc and static sources:

| platform | 4 × 8 | 4 × 16 | 8 × 8 | 8 × 16 | 4 × 32 | 8 × 32 | 16 × 16 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| M1 Pro | 1.0 % | 1.5 % | 2.0 % | 3.0 % | 2.8 % | 5.0 % | 6.0 % |
| RPi4 (k = 8.5) | 9 % | 13 % | 17 % | 26 % | 24 % | 43 % | 51 % |
| ESP32-P4 (k = 60) | 60 % | 90 % ✗ | ✗ | ✗ | ✗ | ✗ | ✗ |

On the RPi4 about 400 taps fit with static sources (16 × 16 = 51 %, 16 × 32 = 84 % ✗), and about
250 taps with sources moving at 50 Hz (8 × 32 moving ≈ 70 %).

On the ESP32-P4 the limit is around 4 × 8 (≈ 32 taps) with Pd, less with moving sources. More needs
a native loop engine, possibly fixed-point with PIE SIMD (roadmap item 12).

On the ESP32-P4, memory is a limit too. The internal RAM is 87 KB free on the test board, and
Pd's signal vectors (256 B per signal and channel) move to PSRAM beyond the firmware's 48 KB
reserve, which slows the DSP. The mc engine has several M-channel signals per source, so N · M ·
~1.5 KB has to fit: about 30–50 taps in internal RAM, the same order as the CPU limit. Delay lines live in PSRAM; use a
small maxdelay (50 ms: 9.6 KB per source).

The ESP32-P4 row is an estimate. `tests/bench_esp32.py` measures it on a pdesp board.

## 32 outputs: how many sources fit

Measured with `tests/bench_scaling.py mixed` (32 speakers; `wfs.mcsystem~` and `wfs.system~`; 20 s per
run, best of 2). Mode **toggle** is the standard scenario: every 2 s the even and the odd sources swap
between moving (position update every 20 ms) and static, so half of the sources move at any time and the
switching happens on the fly. **static**: no source moves. Pd builds on the Pis (from the Pd session,
`~/pd-bench/opt`): 0.57 master + `catch~` fix, `-O3` with the release flags; *float* adds
`fix/float_interpolation` (ac0d12fc7); *2pass* is a two-stage `delread4~` loop (index pass, then a
vectorisable interpolation pass) on top of it. M1: Pd 0.56-2 in Docker, `056opt` (= float).

% of one core, multichannel engine:

| sources × 32 | Pi 4 base, toggle | Pi 4 float, toggle | Pi 4 2pass, toggle | Pi 4 float, static | CM5 base, toggle | CM5 float, toggle | CM5 2pass, toggle | CM5 float, static | M1 float, toggle |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 4 | 26 | 23 | 21 | 17 | 10 | 9 | 7 | 7 | 3.3 |
| 8 | 53 | 46 | 42 | 34 | 20 | 17 | 14 | 14 | 6.5 |
| 12 | 80 | 69 | 62 | 50 | 30 | 26 | 21 | 21 | – |
| 16 | 107 | 91 | 83 | 68 | 40 | 35 | 29 | 28 | 13.2 |
| 24 | – | – | – | – | 62 | 55 | 44 | 42 | 19.8 |
| 32 | – | – | – | – | 84 | 72 | 59 | 56 | 26.7 |

The classic engine costs the same when static, but 20–55 % more with toggle (Pi 4 float, 12 × 32:
88 % vs. 69 %; CM5 float, 32 × 32: 112 % vs. 72 %).

**Maximum number of sources with 32 outputs** at 70 % of one core (multichannel engine, interpolated):

| platform | toggle (standard) | static |
| --- | --- | --- |
| Pi 4, base build | 10 | 13 |
| Pi 4, float fix | 12 | 16 |
| Pi 4, 2pass | 13 | 19 |
| CM5, base build | 27 | 33 |
| CM5, float fix | 31 | 40 |
| CM5, 2pass | 37 | 55 |
| M1 Pro, float fix | ≈ 80 | ≈ 110 |
| i.MX6ULL (Cortex-A7, armhf), float fix | 1–2 | 2 |

* A CM4 has the Pi 4's SoC (BCM2711, 1.5 GHz): use the Pi 4 rows.
* Switching sources between moving and static on the fly costs nothing extra: toggle equals half
  moving within 1 %.
* These are offline numbers without audio I/O; with ALSA/JACK and 32 channels, leave the 30 % margin.
  Pd's DSP runs on one core. Splitting the speakers over several Pd processes (each with all sources)
  uses the other cores, roughly ×3 on four cores.

## armhf: i.MX6ULL (one Cortex-A7 at 792 MHz)

Embedfire i.MX6ULL board, Debian 10, 512 MB RAM; Pd 0.56-5 + both patches built natively for armhf
(`-O3 -mcpu=cortex-a7 -mfpu=neon-vfpv4`, in an emulated `linux/arm/v7` Docker container).
`tests/bench_board.py` (patches generated on the host, run with bash's `time` on the board), 10 s per run,
best of 2, % of the core:

| sources × speakers | mc static | mc toggle | classic static | classic toggle |
| --- | --- | --- | --- | --- |
| 1 × 8 | 10 | 13 | 9 | 12 |
| 2 × 8 | 18 | 23 | 16 | 21 |
| 4 × 8 | 32 | 43 | 29 | 41 |
| 1 × 16 | 17 | 22 | 16 | 22 |
| 2 × 16 | 30 | 39 | 29 | 39 |
| 4 × 16 | 56 | 74 ✗ | 54 | 75 ✗ |
| 1 × 32 | 31 | 40 | 31 | 42 |
| 2 × 32 | 57 | 72 ✗ | 55 | 75 ✗ |
| 4 × 32 | 107 ✗ | 138 ✗ | 108 ✗ | 147 ✗ |

* Fit (mc, static): ≈ 185 ns per tap and sample (M1: 3.2 ns, ≈ 58 ×) and ≈ 0.67 µs per source and sample
  (M1: 28 ns, ≈ 24 ×). Position updates (toggle) cost ≈ 30 % on top.
* Within a 70 % budget: 8 speakers ≈ 6 sources (toggle) / 9 (static); 16 speakers ≈ 3 / 5;
  32 speakers ≈ 1–2 / 2. The classic engine is as fast as the multichannel one here (no SIMD gain on
  this core); it is slightly cheaper with static sources.
* The board rebooted once during an uninterrupted run at 100 % CPU (batch mode; the SoC stayed at
  ≈ 50 °C in the second run with 20 s pauses, which completed). For real-time use on this board, check
  the power supply under sustained load.

## The tap matrix (`tapmatrix~`)

Since 2026-11-23 the mc engine runs its taps in one `[tapmatrix~]` (external) or in the abstraction
fallback `ext/tapmatrix/tapmatrix~.pd` (see [architecture.md](architecture.md)). Measured with
`tests/bench_scaling.py` in one pass (M1 Pro, Docker, Pd 0.56-5 + patches, 16 sources; `WFS_SCALABLE`
(now `WFS_LIB`) points the benchmark at another copy of the abstractions for the old engine). "toggle" = all sources move,
"static" = no updates. % of one core:

| engine | 16 × 32 toggle | 16 × 32 static | 16 × 256 toggle | 16 × 256 static |
| --- | --- | --- | --- | --- |
| old mc engine (`sig~` lists, shared `line~`, `delread4~`) | 26.7 | 23.0 | 190.9 | 166.4 |
| `tapmatrix~` fallback (abstraction) | 20.7 | 14.2 | 182.1 | 100.6 |
| `tapmatrix~` external | 7.0 | 2.9 | 33.8 | 4.7 |

* The absolute numbers of this pass are higher than in the tables above (state of the Docker VM); only
  the rows of this table compare with each other.
* With the external, static taps cost almost nothing (16 × 256: 4.7 %); the toggle load is the control
  side (the per-speaker expr loop in `wfs.mcvoice~`) plus the ramping taps. 16 × 256 with moving sources
  fits on one M1 core, without `wfs.pdsystem~`.
* The fallback is a little faster than the old engine; static taps gain most, because idle `line~`s
  cost less than the old `sig~`-list arithmetic.
* The multi-core table below was measured with the old engine.

## Production size: 16 / 32 sources × 256 speakers, several cores

`wfs.pdsystem~` splits the speakers over K `[pd~]` sub-processes (see
[architecture.md](architecture.md#several-cores-wfspdsystem)). Measured with `tests/bench_scaling.py mixed`
(`BENCH_M=256`, `BENCH_ENGINES=wfs.pdsystem~`, `BENCH_EXTRA=<K>`), M1 Pro in Docker (8 cores), Pd 0.56-5 +
patches, toggle mode. The busiest process decides whether it runs in real time (each process on its own
core); "all" is the CPU of all processes together.

| | 16 × 256: busiest | all | 32 × 256: busiest | all |
| --- | --- | --- | --- | --- |
| `wfs.mcsystem~` (one process) | 94 % | 94 % | 189 % ✗ | 189 % |
| `wfs.pdsystem~`, 2 processes | 59 % | 139 % | 110 % ✗ | 243 % |
| 4 processes | 41 % | 188 % | 75 % | 329 % |
| 6 processes | 30 % | 204 % | 53 % | 350 % |

* Every sub-process costs a fixed share (a Pd instance with N inputs, C outputs and the per-source work);
  the parent moves all M channels. The total grows by about 50–85 %, the busiest process shrinks with K.
* Splitting by sources was measured too and is worse at this size (16 × 256, 4 processes: busiest 74 %,
  all 239 %): K × 256 channels cross the pipes and are summed.
* With the factors above: a Pi 4 or CM4 (≈ 8.5 × the M1) cannot run 16 × 256 even on 4 processes
  (≈ 350 % per core); a CM5 (≈ 2.7 ×) would need ≈ 110 % per core on 4 processes, so not either. 16 × 256
  needs a desktop-class CPU with 4+ cores; 32 × 256 about 6 cores of an M1-class machine. Beyond that the
  same split works across machines: each machine runs `wfs.mcsystem~` with its own `spkrange`.
* Latency: + fifo + 3 blocks (default 8 blocks = 10.7 ms at 48 kHz, block 64).

## Findings

* **Per-tap cost dominates.** s ≈ 8–9 taps' worth, so the load is nearly proportional to N · M plus
  one tap's worth per source and sample. Doubling sources or speakers doubles the load.
* **Moving sources** cost about 2.1 µs per tap and update in Pd mc, which is +65 % at 50 Hz. Lowering
  f_upd (e.g. a self-stopping 50 → 20 Hz with an adaptive ramp) cuts this directly.
* **The classic engine with moving sources grows superlinearly** (16 × 32: 41 % vs. 17 % for mc).
  Each tap recomputes its exprs per update (one reason it was removed).
* **Float fix** (`fix/float_interpolation`): 5–15 % less per tap in the full engine (−22 % for the
  bare `delread4~`). On the ESP32-P4, where `double` is emulated, it should matter much more.
* The next three findings are why the hvcc core was removed. **hvcc is not faster than Pd here.** PyPI hvcc is 1.1–1.7× faster than Pd mc, but only because its
  delay interpolation is linear. With 4-point interpolation (fork) it is 0–55 % *slower* than Pd: the
  4-point read is scalar per sample. A vectorised reader (constant fractional part within runs) would
  help both.
* **hvcc code grows with N · M** (22 KB per tap; 8 × 32 = 5.8 MB) and so does the compile time
  (16 × 32 did not compile in 30 minutes). On a microcontroller this code runs from flash through a
  small instruction cache. For more than a few dozen taps a loop-based engine (one tap routine for
  all taps) is the better design.
* **hvcc message pool:** every tap schedules a timer for its dip-and-jump. When all sources jump at
  once (initial positioning, a scene change), N · M timers are pending, about 64 B each. With the
  default 10 KB pool, 16 × 32 aborts. Embedded hosts need `hv_<name>_new_with_options()` with a
  pool of at least 64 B · N · M, or the dip timer moves from the tap to the source (one per source).
