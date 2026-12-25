# Architecture

## Layers

```
  setup.json ──> [wfs.setup] (pdlua, in Pd)        tools/wfsgen.py (reference; offline: .wfs.txt)
                       \                                /
                        configuration messages (doc/protocol.md)
                                     |
  wfs.mcsystem~ <ns> <nsrc> <nspk> <maxdel>     (wfs.pdsystem~: K copies in [pd~], speakers split)
     wfs.config                       configuration store (speakers, hull, globals)
     [clone wfs.mcvoice~]             per source: wfs.src~ (state, prefilter, air damping) + [pd calc]
     [tapmatrix~ N M maxdel ramp]     all delays, gains and sums (external or abstraction fallback)
     -> send~ <ns>_spk                M-channel speaker bus -> wfs.mcdac~ / wfs.mcmon~
```

* **`wfs~`** (top folder) is the object to use: at load it creates `wfs.mcsystem~` (argument `processes`
  0 or missing) or `wfs.pdsystem~` (processes > 0) by dynamic patching, forwards its inlet to it and
  sends it a loadbang. A relative `load` path is made absolute against the patch that contains
  `[wfs~]` (`loadabs`). **lib/** holds all the abstractions: the engines, the per-source parts
  (`wfs.config`, `wfs.src~`, `wfs.prefilter~`, `wfs.pfsection`), I/O and setup loading.
* The engine (`wfs.mcsystem~`, Pd ≥ 0.56): one `[clone]` of `wfs.mcvoice~` per source for the control
  part and one `[tapmatrix~]` for all delays, gains and sums, with a fixed number of objects independent of
  the speaker count (see below). Speaker outputs go to one multichannel bus. The engine builds its
  `[clone]` by dynamic patching and rebuilds when a loaded setup has a different speaker count. A voice
  switched off with `on 0` stops its DSP (`[switch~]`). Loadbang doesn't reach dynamically created clones,
  so the engine broadcasts `wfs_built` after every build: voices switch on, and the I/O objects re-bind.
* Until 2026-11 there were also a fixed-size core for hvcc (generated N × M patches) and a classic engine
  with one tap abstraction per source and speaker (`wfs.system~`, for Pd < 0.56). Both were removed:
  hvcc was not faster than Pd (see [performance.md](performance.md#findings)), its code grows with N · M,
  and embedded targets and plugins are covered by libpd; the classic engine is superseded by
  `tapmatrix~` and its fallback.

### Multichannel voice (`wfs.mcvoice~`) and the tap matrix (`tapmatrix~`)

The DSP of the multichannel engine is one **`[tapmatrix~ N M maxdelay ramp]`** in `wfs.mcsystem~`: N
delay lines (one per source), N × M taps (delay + gain, 4-point interpolation as `delread4~`), M summed
outputs. The source signals come as one N-channel signal from the voices (`wfs.mcvoice~` passes the
prefiltered, air-damped signal of `wfs.src~` to its `outlet~`; `[clone -do]` stacks them), the outputs go
to `throw~ <ns>_mcout`.

The voice does only the control part. On every source update, a loop over the speakers (`[pd calc]`, the
formulas of `tap()` in `tools/wfsmodel.py`) evaluates the delay and gain of every speaker, stores the targets in the arrays `$0_dT`/`$0_gT` and sends one message to
`<ns>_tm`:

* `row <src> <ramp> <delay-array> <gain-array>`: all M taps of the source ramp linearly to the targets
  (Doppler);
* `jump <src> <xfade> <delay-array> <gain-array>`: large jumps or a normal↔focused switch. The whole
  source fades out over `xfade`, the delays jump, and the gains fade in to the targets (WFSCollider
  crossfades whole panners too). Updates arriving during a jump only replace the pending targets.
* `get <src> <delay-array> <gain-array>`: reads back the current (ramping) values, used by the jump test.

`tapmatrix~` is an external (repository `tapmatrix`, the git submodule `ext/tapmatrix`; NEON paths, an
optional q15 engine, float or double). The repository also holds its abstraction fallback
`tapmatrix~.pd` with the same arguments and messages (`tapmatrix.in~` = delay lines, `tapmatrix.out~` =
one output, `tapmatrix.tap~` = one tap with `line~` ramps and the dip-and-jump). It matches the external
within float rounding, with identical latency (tapmatrix' `tests/msgtest.py` runs on both).
`wfs.mcsystem~` declares `-stdlib tapmatrix~ -path ../ext/tapmatrix`: an installed binary first, then the
submodule's folder, where a binary built there wins over the abstraction (Pd tries binaries before
abstractions within one folder, but goes folder by folder). The external is 3–20× faster (see
[performance.md](performance.md)); the tests and the CI use the fallback.

The target is **Pd 0.56** (multichannel `sig~` arguments, multichannel `delread4~` and `tabread~`), with
three patches from grrrr/pure-data: the `catch~` buffer fix below, `expr-dollar0-names` (`expr` accepts names
like `$0_x` and `$0_tab[$f1]`, [pure-data/pure-data#3078](https://github.com/pure-data/pure-data/pull/3078); not
used by the patches yet) and `fix/float_interpolation` (single-precision 4-point interpolation, see
[performance.md](performance.md)). The tests and the CI build 0.56-5 with all three (`tests/docker/build_pd.sh`),
and with the faster `[pd~]` below. Pd 0.55 is no longer supported. Pd 0.57-0 behaves the
same in all tests and benchmarks (±1 %); it adds objects that would simplify `lib/` (`[clone]`
resizing at run time, `[snake~ sum/pick/split]`, `[receive]` with a variable name, `[list foreach]`,
`[siginfo~]`), but none of them is needed.

**Pd bug in multichannel `catch~`** (up to at least 0.56-2): `catch~` allocates its initial buffer for
one channel only, but `sigcatch_fixbuf()` grows it with `resizebytes()` as if it held all channels, so
part of the buffer stays uninitialised. The first block after a `catch~` with more than one channel is
created can therefore carry garbage (values around 1e13) in channel 0. In the multichannel engine this
happens after every (re)build, on the speaker bus; how much depends on the memory layout (in the tests:
with two systems side by side, and always in `wfs.pdsystem~`). Fix: grrrr/pure-data, branch
`fix/catch-uninit-buffer` (commit `816c18b`,
[pure-data/pure-data#3062](https://github.com/pure-data/pure-data/pull/3062)); it is not in 0.57-0 yet.
Mono `catch~` is not affected.

`wfs.mcsystem~` works around it, so a stock Pd is fine: `[pd generate]` creates `catch~ <ns>_mcout` and
`send~ <ns>_spk` without the cord between them, and `[pd catchfix]` connects them after two DSP blocks
(`[bang~]`), when `catch~` has output and cleared its first buffer. The speaker bus is silent for these
two blocks after a rebuild. The CI still builds Pd with the fix (`tests/docker/build_pd.sh`) and passes
without it as well (`PDPATCH=none`).

**Faster `[pd~]`** (`tests/docker/pd-tilde-speed.patch`, patch set `opt`): passing signals between the processes took a lock
for almost every piece of a sample, and the sub-process reallocated its buffer for each number. The patch leaves out the locks (each
stream belongs to one thread) and stores 256 numbers at a time. The format of the data is the same. Load of the parent / the sub-process
with 16 channels to it and 64 back, in percent of one core (`tests/pdtildetest.py`):

| | original | with the patch |
| --- | --- | --- |
| M1 Pro, macOS, Pd 0.57-0 | 17 / 18 | 2.7 / 2.2 |
| x86_64, Linux in Docker, Pd 0.56-5 | 6.8 / 7.4 | 4.4 / 4.3 |

The results for `wfs.pdsystem~` in [performance.md](performance.md) were measured without it. It is not in stock Pd, which works as well,
only slower.

**`[pd~]` with many channels both ways hangs in Linux**, with and without the patch: with 64 channels each way and `-fifo 5`, the
pipes in both directions (64 kB each) are full, and the two processes wait for each other. A channel takes 320 bytes for each block, so
with `-fifo 5` one of the directions should stay below about 40 channels (calculated; 16 and 64 work). In `wfs.pdsystem~` these are the
sources, or the speakers of one process.

### Audio in and out

The scalable engines contain no `adc~`/`dac~`. Sources are fed through `throw~ <ns>_in_<i>` (`wfs.in~`,
`wfs.mcin~`), and the engine sends the M speaker signals as one multichannel signal `send~ <ns>_spk`. `wfs.mcadc~ <ns> <n> [offset] [first]` and
`wfs.mcdac~ <ns> [offset]` connect these buses to the sound card; `wfs.mcdac~` applies the setup's
`out j ch` mapping plus the offset (it rebuilds its `dac~` after every engine build and setup load). The
same engine can therefore run inside a `[pd~]` sub-process, on another machine behind a network bridge,
or with several systems on one sound card.

### Several cores (`wfs.pdsystem~`)

Pd's DSP runs on one core. `wfs.pdsystem~` runs K copies of `wfs.mcsystem~` in `[pd~]` sub-processes
(`wfs.pdsub.pd`) and **splits the speakers**: group k gets all N sources and the speakers
kC … kC+C−1 (C = ⌈M/K⌉) through `spkrange`, and returns C channels. The parent holds a `wfs.mcsystem~` with
0 sources for the configuration and the output bus; it concatenates the groups' outputs to the M-channel
signal (no summing), fans each source input out to all groups and forwards `src …` messages to all of
them. It costs fifo + 3 blocks of latency (default fifo 5: 8 blocks).

Why speakers and not sources: splitting by sources returns all M channels from every group, so K × M
channels cross the pipes and are summed in the parent; splitting by speakers duplicates only the
per-source work (prefilter, delay write, position logic, ≈ 9 taps' worth per source) and moves M channels
in total. With 256 speakers the per-source work is ≈ 3 % of a source's taps. Measured on the M1 (Docker,
16 sources × 256 speakers, toggle mode, busiest process / all processes): one engine 93 % / 93 %; split
by sources over 2 processes 63 % / 163 %, over 4 processes 74 % / 239 %. Speaker-split numbers are in
[performance.md](performance.md).

### Per source (`wfs.src~`)

```
inlet~ -> wfs.xover~ -> high: wfs.prefilter~ -> lop~ (air damping) -> outlet~ (-> tapmatrix~ input i)
                     -> low (subwoofers; off without them) -> right outlet~ (-> the second tapmatrix~)
control -> per-value cells, one stage per dependency (a message runs only the stages it touches):
           position / type -> geometry (wfs.srctap: hull distance, normal/focused decision, then the tap
                              values as [v <ns>_<i>_ssig tx ty tz tg tfx tfy tfz tfc td0 ta tt] and a bang
                              [s <ns>_<i>_tap]; wfs.calc reads the values), R, level, damping
           gain rolloff maxamp on -> level only:  [line~] -> [*~] right after inlet~ (ramp = line~ time)
           damp -> damping only:  cutoff -> [lop~]
           ramp doppler maxdoppler xfade -> time constants only  [v <ns>_<i>_tramp tthr txfade]
           focusdir focuswidth focusauto -> geometry only when focused (sigma < 0)
```

Everything after `inlet~` (crossover, prefilter, damping, all outputs) is linear, so the source's level
`S = 10^(gain/20)·on·distance law` multiplies the signal; the tap values carry the geometry only
(`G = C·max(R, 0.1)`, `A = 1`). The voice does not receive a list when the geometry changes: it gets a bang
(`<ns>_<i>_tap`) and `wfs.calc` reads the tap values (see the value groups below).

### Value groups and update phases (partly built)

Parameters are `[v]` values and tables read where they are used (in `[expr]` and in `wfs.calc`), not lists that travel
from object to object. Values that belong together form a **group**; whoever changes a group sets its **group flag**
(a value, 1 = changed), and the downstream stage that depends on the group recomputes and clears the flag.

| group | values (`<i>` = source) | writer | flag | stage that reads it |
|---|---|---|---|---|
| position / type | `<ns>_<i>_sx sy sz stype shull` | `wfs.src~` (control) | `dpos` | geometry: hull distance, sigma, tap values |
| focus | `<ns>_<i>_sfg sfgx sfgy sfgz sfw` | `wfs.src~` | `dfoc` | geometry (only while focused) |
| level | `<ns>_<i>_sro smx son` | `wfs.src~` | `dlev` | level and the gain tap |
| tap values | `<ns>_<i>_ssig tx ty tz tg tfx tfy tfz tfc td0 ta tt` | `wfs.srctap` | `dtap` | `wfs.calc` (all speakers) |
| time constants | `<ns>_<i>_tramp tthr txfade` | `wfs.src~` (`pd tc`) | none (read where used) | voice (`row` / `jump`), `wfs.calc` (`tthr`) |
| hull | tables `<ns>_hnx hny hnz hd`, `<ns>_g_nhull` | `wfs.config` | `dhull` | hull distance of every source |
| setup constants | `<ns>_c d0 dim rmin hyst fsoft rx ry rz pf K C` | `wfs.config` | `dcfg` | all sources: everything that depends on them is dirty |
| sweet spot / hybrid | `<ns>_sweet_*`, `hyb_*`, `hpf`, `subpan`, `hassub` (1 if the setup has subs: otherwise `wfs.calc` skips the sub part) | `wfs.config` | `dsw` | `wfs.calc` (window, VBAP, subs) |

**Built so far** (switch: `stagger K` to the system, value `<ns>_g_stagger`, default 0 = off, everything immediate as
before): one flag, `<ns>_<i>_sdirty`, for the whole tap update of a source; the scheduler `wfs.sched` and the hold stage
`wfs.hold` in front of `tapmatrix~`. `dpos` is built (`spdirty`); `dfoc` is not needed (a focus change only needs the tap update = `sdirty`). The other flags of the table are not separate yet. The two lists below describe
what runs with `stagger K > 0`:

1. **Write.** The control message sets its values and the flag (`wfs.src~`: the bang that would run `wfs.srctap` and
   send `<ns>_<i>_tap` only sets `<ns>_<i>_sdirty`). A position message also sets `<ns>_<i>_spdirty` (`dpos`): the hull
   loop runs in the slot, just before `wfs.srctap`. Only position messages need the hull loop (focus, rolloff, type
   do not change the hull distance). Several messages for
   one source before the next phase merge: the flag is set once, the stage runs once.
2. **Compute, staggered.** `wfs.sched` (a `[metro 2]`, value `<ns>_g_nsrc` = number of sources) walks round-robin
   over the sources and bangs `<ns>_<i>_sch` for K of them per tick; a source with its flag set clears it and runs
   `wfs.srctap`, then the voice (`wfs.calc`), which produces the row or jump. K is the load limit: with N sources an
   update takes up to N/K ticks longer.
3. **Apply, synchronously.** The voice's last stage `wfs.hold` keeps the latest row and the latest jump (a jump wins:
   it already carries the newest values); at the end of every tick the scheduler bangs `<ns>_apply` and all holds send
   their message to `tapmatrix~` (`<ns>_tm`, `<ns>_tms`) in one go. The `get` of the current row (`dC gC`) is not held.

Points to settle: the gain of the staggering has to be measured on the board (how big the clumps of the immediate
scheme really are). Flags for the other groups (setup constants mark all sources dirty) are not built.

### Per source × speaker (`[pd calc]` in `wfs.mcvoice~`)

The speaker geometry comes from the configuration tables. Each source update evaluates, per speaker, r,
⟨x0−xs, n0⟩, the focus window, delay, sigma and gain, and then decides for the whole source:

* small changes: `row`, `tapmatrix~` ramps delays and gains over `ramp` ms (Doppler);
* large jumps (|Δdelay| > ramp·maxdoppler, `doppler 0`, or a normal↔focused switch): `jump`,
  **dip-and-jump**: the gains fade to 0 over `xfade`, the delays jump, and the gains fade in. Updates
  arriving during a dip only update the targets.
* the signal path is `tapmatrix~`: 4-point interpolation as `delread4~`, × gain, summed per speaker.

### Prefilter (`wfs.prefilter~`)

Four `biquad~` sections in series. `[wfs.pfsection b]` computes the coefficients of section b: corner
frequencies, z-plane positions by matched z, then g and the five coefficients, normalised to 0 dB at DC.
`tests/prefiltertest.py` checks the response against `wfsmodel.prefilter_sections()` (±0.01 dB).
Until 2026-11-21 the 2.5D prefilter did nothing: the exponent `(4b+k)/16` was an
integer division in `expr`, so all corners collapsed onto flo. Use `16.0` in such exprs.



## Driving functions

These are implemented identically in `tools/wfsmodel.py` (the reference) and the exprs. Here σ = +1
(normal), −1 (focused), 0 (plane); r = |x0 − xs|; p = ⟨x0 − xs, n0⟩; r2 = |x0 − xref|; K = 1000/c.

| | delay [ms] | gain |
| --- | --- | --- |
| point / focused | D0 + K σ r  (for σp ≥ 0) | G · w · max(σp, floor)/r_c · Φ · W_focus |
| plane | D0 + K ⟨u, x0 − xref⟩ | G · w · max(⟨u, n0⟩, 0) · Φ_pw |

* 2.5D: Φ = √(r2 / (r_c |r2 + σ r_c|)) (Verheijen/Start, referenced to xref), Φ_pw = √r2;
  prefilter √(jk) (+3 dB/oct, 8 pole/zero pairs, ±0.8 dB).
* 3D: Φ = 1/r_c, Φ_pw = 1; prefilter jk (+6 dB/oct); weights are areas.
* G = 2√(2π k_lo) (2.5D) or 2 k_lo (3D), times the level and the distance law
  max(R, 0.1) · (max(R, R_m)/R_m)^(rolloff/6.02). The prefilter is 0 dB below `flo`, so the synthesised
  field at xref has amplitude 1/R for the natural law (checked by field simulation: within ~1 dB).
* **Irregular spacing** enters only through the per-speaker weight w (contour length or area), which is
  what makes the integral discretisation correct for non-uniform, piecewise-linear and 3D layouts.
* **Near field**: r_c = max(r, rmin), and the floor rmin·max(1 − r/(3 rmin), 0) on the cosine keeps a source
  on or near the array audible on the nearest speakers (≈ ±2.5 dB level error with rmin ≈ 2 × spacing).
* **Overlap area**: in the "wrong" half space the delay is continued as σ(2l − r), where l is the lateral
  distance (the WFSCollider trick). Delays stay continuous while a source crosses the array, and the
  normal/focused switch sits at the array (hull distance 0, default `hysteresis` 0): a normal source
  just inside is a point source in front of the speakers and a focused source just outside has none in
  front of it, both nearly silent, so any hysteresis band leaves a source moving through it silent
  (inwards for a band on the inside, outwards for one around the array). Both formulations are about
  equally loud at the array, the remaining delay step is covered by the dip or crossfade.
* **Focused sources**: the active speakers lie behind the source, as seen along the focus direction F
  (default: towards xref). The window is clip((⟨xs − x0, F⟩/r − cos(width/2)) / fsoft, 0, 1).

## Pd DSP performance: SIMD, multichannel signals (the case for `tapmatrix~`)

Scaling over source and speaker counts, platforms and an estimator: [performance.md](performance.md).

These measurements led to `tapmatrix~`; "the classic tap" is the removed one-abstraction-per-tap engine.
Measured with `tests/bench_objects.py` (Pd 0.56 on Apple Silicon, 1024 instances or channels, block 64) and
`tests/bench/delread_bench.c`. Disassembly was checked for the shipped macOS binary and for Debian
trixie's arm64 build.

| | ns / channel / sample |
| --- | --- |
| `[*~ 0.5]` | 0.08 |
| `[line~]` (ramping) | 0.65 |
| `[delread4~]` | 2.40 |
| one `[delread4~]` with 1024 channels | 2.71 |
| **classic tap** (2 × `line~`, `delread4~`, `*~`, `throw~`) | **5.00** |
| **multichannel tap, shared ramp** (delays/gains = A + (B−A)·r, one `line~` per source) | **3.57** |

* **Per-object overhead is negligible** in Pd. 1024 separate `*~` cost 0.08 ns per sample, so
  multichannel signals don't speed things up by themselves. They help where they replace per-tap
  objects that do real work, here the two `line~` per tap: all taps of a source are updated together, so
  one ramp r(t) can be shared, with start values A and deltas B−A from `sig~` lists.
* **SIMD:** the arithmetic perform routines (`times_perf8`, `plus_perf8`, …; used for block sizes that are
  multiples of 8) are NEON-vectorised both in the macOS and in Debian's build. `throw~`/`catch~` too.
  **`delread4~` (`sigvd_perform`) is scalar**: its reads depend on the delay signal per sample (clang:
  "cannot identify array bounds"), and NEON has no gather. `line~` is scalar as well.
* **Pd bug:** in `d_delay.c` the term `(1.-frac)` is a double literal and promotes part of the 4-point
  interpolation to double (5 conversions per sample). With `1.f` the loop is **22 % faster**
  (2.36 → 1.83 ns). Worth an upstream fix.
* **Headroom:** with a delay that is constant within the block (fixed interpolation coefficients,
  consecutive reads), the same interpolation vectorises: **0.25 ns** (≈ 9×). WFS delays change slowly
  (linear ramps; integer index jumps at most a few times per block), so a dedicated multichannel reader
  can work on runs of consecutive reads, with SIMD-computed coefficients per sample. A realistic estimate
  is 4–6× faster than `delread4~`; that would be a small external or engine.
* **Engines** (Pd 0.56 in Docker on Apple Silicon, modules8 = 64 speakers, static sources, before
  `tapmatrix~`): 4 sources: classic 5.4, multichannel 4.7 ns per tap and sample; 8 sources: 6.2 vs 4.9.
  With moving sources the classic `line~` ramp all the time, and the advantage grows towards the 1.5×
  of the object benchmark.
* For 32 sources × 256 speakers (8192 taps, 393 M tap-samples/s): classic ≈ 2.0 cores, multichannel with
  shared ramps ≈ 1.4, with the `1.f` fix ≈ 1.2, with a SIMD reader object ≈ 0.65 (the other multichannel
  objects still cost ≈ 1.2 ns per tap). A fused native engine (read, gain and sum in one loop) would get to
  an estimated 0.2–0.3. That engine is now `tapmatrix~` (measured in [performance.md](performance.md)).
  Pd's DSP is single-threaded, so beyond one core only a split over processes or
  machines helps.

## WFSCollider feature map

| WFSCollider | here | status |
| --- | --- | --- |
| point sources, normal and focused, automatic switch (`uni`) | `type 0` with hull test + hysteresis + dip | ✅ |
| forced normal / focused | `type 1` / `type 2` (with overlap-area delays) | ✅ |
| plane waves (direction from point) | `type 3` | ✅ |
| dynamic (Doppler) / static sources | `doppler 1/0`, `maxdoppler` | ✅ (static uses dip-and-jump, not a 2-tap crossfade) |
| dbRollOff, maxAmpRadius (pre-pan) | `rolloff`, `maxamp` | ✅ |
| furseDistanceFilter | `damp` | ✅ |
| focusWidth, focus fades | `focuswidth`, `fsoft`, `focusdir` | ✅ (window per speaker, any geometry) |
| array tapering | static taper at open contour ends (`taper`, gaps) | ✅ |
| corner handling between arrays | contour joining, hull from all speakers | ✅ (no per-array crossfade needed) |
| latencyComp / preDelay | global `d0` (always compensated) | ✅ (no "latencyComp 0" mode yet) |
| interpolation N / L / C | 4-point as `delread4~` (`tapmatrix~`) | ◐ selectable/better schemes planned |
| speaker conf: arrays by n/dist/angle/offset/spWidth | `line`, `polygon`, `circle`, `module*`, `points` | ✅ plus irregular, stacked rows and 3D |
| array gain, output offset | per-array `gain`, `channels` | ✅ |
| dual crossfade (separate normal+focused panners) | single tap + dip | ◐ planned as optional 2-reader tap |
| pausing arrays/voices that don't sound | `on 0` → `switch~` per voice | ◐ automatic pausing per segment planned |
| subwoofers (subFreq, sub outputs) | — | ❌ planned (crossover + sub buses) |
| multi-server (split speakers over machines) | — | ❌ planned (speaker subsets via config, net sync) |
| paths / trajectories (WFSPath, UScore) | — | ❌ out of scope for the engine; use qlist/OSC |
| binaural/stereo preview (decoders) | — | ❌ planned |
| OSC control | — | ❌ planned (scalable layer) |

## Roadmap / open points

1. Better fractional delay (e.g. windowed-sinc / Thiran allpass / oversampled Lagrange) in `tapmatrix~`.
2. ~~Optional dual-reader tap for true normal↔focused and static crossfades (desktop).~~ Done: `tapmatrix~` message `xfademode 1` (a `jump` then fades the old tap out at its old delay while the new one fades in, no dip); `xfademode 0/1` on `wfs.mcsystem~` / `wfs.pdsystem~`; `wfs.mcsystem~` sets 1 after every build, so crossfade is the default there. The abstraction fallback has it too (a second `delread4~` per cell); tested by `ext/tapmatrix/tests/msgtest.py` (external and, with `TM_PATH`, abstraction), `ext/tapmatrix/tests/pdmatchtest.py` (external against abstraction) and the `rampx` events of `tests/timetest.py`.
3. **Subwoofers.** The 4FE32 modules are LF-limited.
   - *Design* (`sub_tap` in `tools/wfsmodel.py`): not a second WFS array - with one to four subs the WFS
     selection would often keep none (one sub in front, the source behind) and the aliasing-free band of
     metre spacings lies below any crossover. Instead a Linkwitz-Riley 4th-order crossover per source (LP + HP
     = allpass): the high pass goes through the prefilter to the array, the low pass to every sub, with
     delay `T − r_s / c + trim` and gain `A · 4π r_s · share`, where T and A are the time and amplitude of the
     virtual wave front at ref (two more elements of the source's parameter list). So every sub arrives at
     ref with the wave front and the subs together give the source's level there; elsewhere the bands drift
     apart by the path differences, as in any bass management.
   - *Step 1, done*: setup format (`"role": "sub"`, `crossover`, `delay`), generator and its ports (pdlua,
     viewer), model with crossover (`crossover_sections`), viewer (subs drawn as rings, the field with both
     bands and their filters). `tests/subtest.py`: the crossover sums to an allpass, the subs arrive at ref at T
     with amplitude A, and at ref the level with subs stays within 2.3 dB of plain WFS from 40 to 400 Hz
     (modules8sub; the deviation is the 2.5D WFS level at ref against A, no notch at the crossover).
   - *Directional subs*: `directivity` (first-order pattern a + (1 − a) cos θ, e.g. cardioid) and `facing`. The
     generator divides each sub's weight by the pattern towards ref, so Pd is unchanged; the model and the
     viewer radiate with it. modules8sub (cardioid, facing ref) at 40/60/90 Hz: 4–9 dB less outside the array
     (r 2.6 m), the same inside (`tests/subtest.py`).
   - *Direction-dependent weights* (`crossover.pan` = b): per source v_s = max(0, 1 − b + b cos φ_s), φ_s the
     angle between source and sub seen from ref, normalised to N v_s / Σv, so the sum at ref stays A; faded out
     within 0.5 m of ref. In Pd: `[pd pan]` in `[pd sub]` of `wfs.mcvoice~` (the source direction once per
     update, Σv over `[text <ns>_subdirs]`, which holds all subs also when `spkrange` / `wfs.pdsystem~` give a
     process only some of them; per speaker the factor for its own position). Tested with b = 0.5
     (modules8sub) in `subpdtest.py`, also with a range holding two of the four subs.
   - *Step 2, done*: Pd. `wfs.xover~` (in `wfs.src~`, before the prefilter) splits every source; `wfs.src~`
     gets a second `outlet~` (the low band) and its tap list two more elements (A, T). `wfs.config` stages
     `xover` and `sub` and takes them over at `done` (`<ns>_ssub`, `<ns>_strim`, `[v <ns>_xover]`), so a
     configuration without them has no subs. In `[pd calc]` of `wfs.mcvoice~`, `[pd sub]` replaces delay and
     gain of the subs (gain into `$0_gS`, 0 in the array row); `[pd subrow]` sends the same `row`/`jump` with
     `$0_gS` to `<ns>_tms`. `wfs.mcsystem~` creates a **second `tapmatrix~`** for the low bands (the voices'
     right outlets, rows from `<ns>_tms`, summed into the same bus) only when the setup has `xover`: the
     rebuild check after a load compares the number of speakers and the presence of subs. Setups without subs
     cost nothing extra. The subs stay speakers in the same index space (outputs, `spkrange` with the `sub`
     lines, the split of `wfs.pdsystem~`). Tests: `tests/subpdtest.py` (every speaker against the model in its
     band, within 5e-4 of the band's largest gain; switching to a setup without subs), `scalabletest.py
     modules8sub` (rebuild, `wfs.pdsystem~`, `spkrange`, JSON, sweet spot), `dyntest.py modules8sub`.
4. Per-segment automatic pausing in the scalable variant (skip taps with zero gain).
5. Elevation for 2.5D multi-row setups (vertical panning between rows), alongside the full 3D mode.
6. OSC front end and a GUI (positions, meters via `wfs.mcmon~`), a browser view of the setups.
7. Multi-machine split: each machine renders a subset of the speakers from the same source stream.
8. **Sweet-spot-limited secondary-source selection** (local WFS): use only the speakers that serve a
   restricted target area (centre `c`, radius `r`, as globals or per source). It raises the aliasing
   frequency there and can **save CPU** (measured below).
   - *Why it works* (Winter, Ahrens, Spors, DAGA 2018; Winter, Schultz, Firtha, Spors, IEEE/ACM TASLP 27(6),
     2019): in the ray model the field at a point x comes from the stationary speaker x0, whose ray
     (start x0, direction k̂S(x0) = the virtual field's propagation direction there) passes through x. The
     aliasing frequency at x is `f_al(x) = min over the active x0 of c / (Δx · |k̂S,t(x0) − k̂G,t(x − x0)|)`,
     where t is the tangential component (along the array) and k̂G is the unit vector from x0 to x. The
     speakers whose ray direction differs much from their direction to the listener give the low
     values. Dropping them leaves only small differences, so `f_al` rises in the area.
   - *Criterion*: a speaker is active if its ray passes the area, i.e. the distance from `c` to the ray
     (x0, k̂S) is at most `r + margin` and the ray points towards `c`. For a point source k̂S = (x0 − xs)/|x0 − xs|;
     for a focused source it points away from the focus, as in the existing normal/focus selection. In the
     gain expr this is one more window per tap, next to the focus window.
   - *Edge*: a cosine taper over the margin (a few speakers). Truncation diffraction otherwise. The margin
     also covers the Fresnel zone, which grows at low frequencies, so a too small area costs LF accuracy.
   - *Near the source*: the ray test alone silences a source that crosses the array (modules8, r 0.5 m:
     no speaker left while the source is between 1.0 and 1.2 m from the centre, the array at 1.2 m). Its
     rays through the neighbouring speakers run along the array, or point outwards once it is inside. But
     the speakers next to a source play it into all directions; the ray direction means nothing there.
     So a speaker closer to the virtual source than `r` (horizontally, the same taper over the margin)
     is kept as well; the window is the larger of the two terms. Plane waves keep the ray test alone.
   - *Computed* (`tools/aliasing.py`, `setups/modules8.json`: 64 drivers at 11 cm, octagon with 1.2 m
     apothem; centre at ref, margin 0.3 m; min / median of `f_al` inside the disc):

     | source | r | all speakers | selection | taps (of 64) |
     | --- | --- | --- | --- | --- |
     | plane wave from the front | 0.5 m | 1.7 / 2.2 kHz | 2.6 / 3.6 kHz | 14 instead of 26 |
     | plane wave from the front | 0.25 m | 2.0 / 2.3 kHz | 4.3 / 5.7 kHz | 8 instead of 26 |
     | point 4 m in front | 0.5 m | 1.5 / 2.0 kHz | 2.2 / 2.9 kHz | 10 instead of 24 |

     The gain falls with the radius (a larger disc needs a wider fan of speakers). An earlier estimate
     (≈ 6 kHz for r = 0.5 m) was too optimistic: it ignored that the rays of the selected speakers miss
     the edge of the disc. The ray model sees no low-frequency errors; the viewer's error view (with
     "sweet spot") shows those. Tools: `tools/aliasing.py`, viewer mode "aliasing", model in
     `tools/wfsmodel.py` (`aliasing_frequency`, `sweet_window`).
   - *Status*: implemented. Model `tools/wfsmodel.py` (`sweet_window`), map and numbers in step 1 above.
     Pd: the system message `sweet <cx> <cy> <r> [margin]` / `sweet on 0/1` (A/B, default off) →
     `wfs.config` keeps it in `[v <ns>_sweet_*]` → `[pd sweet]` in `[pd calc]` of `wfs.mcvoice~` multiplies
     the window into every tap's gain; `wfs.pdsystem~` forwards it to its sub-processes and sends it again
     after a rebuild. Tested against the model (`tests/pdtest.py` `sweet_*`, `scalabletest.py` with
     `WFS_SWEET`). Open: the prefilter corner, per-source areas.
   - *CPU, measured* (2026-11-27, Docker on aarch64, `tapmatrix~` external with NEON, `wfs.mcsystem~`,
     modules8 with 64 speakers, 16 point sources around at 4 m, centre at ref, margin 0.3 m):

     | sources | off | r = 0.5 m | r = 0.25 m |
     | --- | --- | --- | --- |
     | static | 3.5 % of a core | 3.1 % | 3.0 % |
     | moving (update every 20 ms) | 19.8 % | 21.5 % | 21.5 % |

     Static sources save about 10 %: the taps are only part of the cost (prefilters, voices, the bus),
     and plain WFS already silences more than half of them. Moving sources save nothing yet:
     `tapmatrix~` skips only *static* taps with gain 0, a tap whose delay ramps runs the moving kernel
     even when both its gains are 0. To do in `tapmatrix~`: a moving tap with gain 0 at both ends of the
     ramp only advances its delay. Done since (`ext/tapmatrix` at df37581: moving taps that are silent over the
     block skip the kernel); not re-measured here yet. The extra cost when moving is presumably the window [expr] per tap and
     update in `[pd calc]` (not measured separately).
   - *Consequences*: the prefilter's upper corner should follow the raised `f_al`. The speakers left out
     get gain 0, and `tapmatrix~` skips static taps with gain 0 (moving ones: see *CPU, measured* above). The
     selection must change smoothly when a source or the area moves (the taper does it).
   - *Further*: local WFS with virtual secondary sources (focused sources densely around the area; Spors,
     Ahrens, AES 40th Conf. 2010) or by spatial band-limitation in the circular-harmonics domain (Hahn,
     Winter, Spors, AES 141st Conv. 2016; time domain: Winter, Hahn, Spors, EUSIPCO 2017). This goes much
     further (TASLP 2019: 2.9–17.3 × the aliasing frequency of WFS in their scenario), but needs a
     second rendering stage and saves no CPU.
9. **VBAP** as an alternative panner on the same speaker configuration. The generator precomputes the
   triangulation (pairs in 2D, triplets in 3D) and its inverse matrices into tables. The source finds the active triangle with a loop, as with the hull test. The taps receive gains only (plus optional
   distance-compensation delays).
10. **Ambisonics** (encoder per source, decoder per speaker): the generator computes the decoder (e.g. AllRAD
   or EPAD for irregular layouts) into a table, so a tap becomes one row of the decoding matrix.
   Per-source panner selection (WFS / VBAP / Ambisonics) would share sources, configuration and output
   buses.
11. **Signal-level conformance with the reference model.** The tests compare per-speaker delay and gain
   derived from impulse responses; there is no signal comparison yet. Planned: `wfsmodel.py` renders the full output (prefilter biquads, 4-point
   fractional delay with Pd's formula, gains, later also ramps and dips), and the tests compare
   sample by sample with Pd (float precision for static sources). Covered against the model:
   the prefilter (`tests/prefiltertest.py`), air damping (`tests/damptest.py`: the spectral ratio with and without `damp`
   equals the one-pole low pass of `damp_response`) and the time course of moving sources (`tests/timetest.py`: a DC input makes
   the speaker output equal the gain over time; ramp length, linearity, dip width and depth, dip-and-jump versus ramp
   decision and the normal/focused hysteresis against the model). `tests/dyntest.py` only checks for discontinuities.
12. **ESP32 (S3/P4).** The audio part exists: `tapmatrix~` has a q15 engine with PIE kernels (int16 delay
   lines in internal SRAM, Q15 gains and interpolation, wide accumulators); the control part runs in Pd
   (libpd, pdesp firmware). Open: the natural deployment, **one node per 8-driver module** rendering only
   its own speakers for all sources (16 sources → 128 taps, outputs via I2S/TDM), with the source signals
   distributed over the network and the nodes kept synchronous (network audio, PTP). This is a
   finer-grained form of item 7.
13. **WFS reverberation with image sources.** Reflections from boundaries given by the architecture
   (walls, floor, ceiling as planes with absorption, e.g. a `room` section in the JSON setup): every
   image source of a source is one more WFS source (point source behind the wall, mirrored position,
   delay and level from the path length, a filter for the absorption), rendered by the same engine.
   First order (6 images for a shoebox) to begin with; higher orders with a visibility test (the
   reflection point must lie on the finite wall). Moving sources move their images; a dip-and-jump
   when an image appears or disappears. Late reverberation as a few decorrelated plane waves. CPU:
   each image source costs as much as a source (M taps), so this is where item 8 helps most.
   - *Frequency-dependent absorption*: each boundary carries absorption coefficients per octave band (63 Hz ... 8 kHz,
     e.g. `"absorption": [0.1, 0.1, 0.15, 0.2, 0.3, 0.4]` or a named material), turned into the reflection filter of
     its image sources: the pressure reflection factor sqrt(1 - alpha) per band, realised as a short minimum-phase
     filter (a few biquads or a shelving pair) per image; for order n the product of the walls' filters. Air absorption
     is already there (`damp`) and can be added per path length.
   - *Diffuse scattering*: a scattering coefficient s per band and boundary splits the reflected energy into a specular
     part (1 - s) and a diffuse part s. The specular part stays an image source. Options for the diffuse part: (a) leave
     it to the late reverberation (a decorrelated tail whose onset and density follow from the room, fed with the
     scattered energy); (b) a few diffuse early reflections as decorrelated sources distributed over the wall (a feedback
     delay network or velvet-noise taps on the wall's image direction); (c) radiosity / ray-traced energy
     histogram offline, turned into a per-band decay and an early-reflection list. Recommendation: (a) with the energy
     bookkeeping of (c) for the tail's per-band decay; (b) only if the early scatter is audible.
14. **Hybrid: local WFS in the high band** (the idea of OPSI, Wittek / IRT, with the timing of WFS). Above the
   aliasing frequency plain WFS of the whole array gives coloration and an unsharp image, and the sweet-spot
   selection (item 8) over the whole band costs the low frequencies. So the selection applies to the high band
   only: a Linkwitz-Riley 4th-order crossover splits every source (about at the aliasing frequency, the
   prefilter's upper corner); below it every speaker plays as usual, above it only the speakers whose ray
   passes a small area (radius ≈ 0.25 m around the sweet spot's centre), with their own WFS delays and gains,
   so the high band arrives with the low band. LP + HP is an allpass: no notch at the crossover.
   - *Computed* (`tests/hybridtest.py`, `tools/wfsmodel.py` `Hybrid`; modules8, point source 4 m, disc of r = 0.5 m,
     crossover 1.5 kHz, high-band radius 0.25 m; error to the wanted field, least-squares fitted per frequency):

     | frequency | 0.5 kHz | 1.5 kHz | 3 kHz | 4 kHz | 6 kHz | 8 kHz |
     | --- | --- | --- | --- | --- | --- | --- |
     | plain WFS | −19.1 dB | −10.6 dB | −1.7 dB | +0.6 dB | +4.1 dB | +5.7 dB |
     | hybrid | −19.1 dB | −11.9 dB | −10.5 dB | −9.3 dB | −2.4 dB | +0.4 dB |
     | sweet spot, whole band | −13.4 dB | −9.0 dB | −10.2 dB | −9.2 dB | −2.4 dB | +0.4 dB |

     The coloration (standard deviation of the level over the disc) falls from 5.2 to 3.0 dB at 3–4.5 kHz and from
     5.6 to 4.2 dB at 4.5–7 kHz, little above (5.8 → 5.3 dB at 7–11 kHz). The crossover at 1.5 kHz is better than
     at 2.5 kHz; a radius of 0.12 m (2–3 speakers) is worse than 0.25 m, 0.5 m helps less. The aliasing frequency
     inside the disc rises from 1.8 / 2.0 kHz (min / median, 25 active speakers) to 4.1 / 5.7 kHz with 7 speakers
     (`tools/aliasing.py --hybrid 1500 0.25`). Above 6–7 kHz even a few speakers interfere: that needs one or two
     speakers per ray, a panner (item 9) as a further band.
   - *VBAP as the high band* (`Hybrid.mode = "vbap"`): instead of the window, two speakers - the pair that brackets
     the source's direction seen from ref - play the high band with VBAP gains (energy-normalised) and their WFS
     delays, so it still arrives with the low band. Over the same disc (standard deviation of the level, dB):

     | high band | 1.5–2.5 kHz | 3–4.5 kHz | 4.5–7 kHz | 7–11 kHz |
     | --- | --- | --- | --- | --- |
     | plain WFS | 3.0 | 5.2 | 5.6 | 5.8 |
     | window (r = 0.25 m) | 2.3 | 3.0 | 4.2 | 5.3 |
     | VBAP pair | 1.5 | 2.7 | 3.3 | 3.4 |

     The VBAP pair is better in every band, above 7 kHz clearly. A window up to 5 kHz with VBAP above was worse than
     either alone (the two speaker sets are not coherent where they cross). Calibration: the gain of a speaker is
     A · 4π r · g / |H|, the subwoofers' formula divided by the prefilter's gain above its corner, sqrt(fhi / flo) (the sqrt(f)
     rise compensates the stationary-phase sum of WFS, which two speakers lack; without it the pair would be 12 dB too
     loud); the mean power over the disc at 5–8 kHz is then +0.4 dB against plain WFS. A source nearer than 0.5 m to
     ref fades the pan out (the plain selection returns); plane waves use the direction they come from; an open
     array without a bracketing pair uses the nearest speaker; stacked rows at one angle share the gain. 2.5D only (the
     pair is found in the horizontal plane; 3D setups use the window). Like any VBAP it is exact at ref: elsewhere the
     image shifts towards the nearer speaker (not measured here: the coloration says nothing about direction).
   - *Status*: model (`wfsmodel.Hybrid`, `vbap_gains`, `field(..., hy=)`), viewer (checkbox "hybrid", mode window / VBAP,
     crossover and radius; the field, error and level views and the speaker marks show the band that counts at the
     chosen frequency, the aliasing map that of the window), `tools/aliasing.py --hybrid` (window), tests. The hybrid
     is a runtime setting, not part of the setup file.
   - *Pd, window mode, done*: `wfs.hybrid~` (in `wfs.src~`, after the air damping) splits the array band at the hybrid frequency
     (LP: the array's band as before, HP: a third `outlet~`, silent while the hybrid is off); the voice's second `outlet~` has two
     channels (`snake~`: the subwoofers' low band, the high band), so the second `tapmatrix~` (now 2N inputs, built for a
     `sub` or `hybridcfg` setup) has two rows per source: `2i` (subs, `$0_gS`) and `2i + 1` (the high band, `$0_gH`), both with
     the delays of the array row. `[pd hsweet]` in `[pd calc]` is a second sweet-spot window with the hybrid's radius,
     `[pd hy]` writes `gH[k]` = the array gain times min(1, wh / wl) (0 off, 0 for subs). `wfs.config` keeps the state (`[pd hybrid]`:
     `hybrid <Hz> <r> <mode>`, `hybrid on 0/1`, the capability from `hybridcfg` taking effect at `done`). `tests/hybpdtest.py`: every speaker
     against the model in the window mode (within 3.4e-3 of the band's largest gain; point, plane, focused; off; on and off).
   - *Pd, VBAP mode, done*: the abstraction `wfs.vbap` (one per voice, in `[pd calc]`) finds the pair once per source update:
     a loop over all array speakers (`[text <ns>_vpos]`, the `vpos <x> <y>` lines of the setup - not tied to an index, so `spkrange` and
     the sub-processes of `wfs.pdsystem~` find the same pair as the single engine) around the centre ([v <ns>_sweet_x/y]; the
     setup's `ref` is the default centre and the default margin 0.3 m until a `sweet` message sets them) keeps the best
     counter-clockwise and clockwise candidate and counts the speakers at their angles (stacked rows); `[pd hy]` turns that
     into the speaker's gain: `b kl d Kc` at the angle aL, `b kr d Kc` at aR (d: its distance from the centre, Kc = A 4π / hpf,
     hpf = `[v <ns>_hpf]`), plus `(1 − b)` times the plain gain. Tests: `tests/hybpdtest.py` (VBAP point, plane, focused, near the
     centre, centre moved, centre = ref), `scalabletest.py` with `WFS_HYBRID="freq radius mode"` (single engine, `wfs.pdsystem~`
     on 2 and 3 processes, `wfs~`, `spkrange`, with and without a sweet spot, early messages), `dyntest.py` with a moving source
     (no clicks).
   - *State*: `hybrid <Hz> <r> <mode>` (the user's values) and `hybrid on 0/1`; the setup's `hybridcfg` values apply only while the
     user set none (`[v <ns>_hyb_set]`), and `wfs.pdsystem~` forwards to its sub-processes only what the user set (`sweet_set`, `hyb_set`),
     so the setups' defaults are not frozen by a resend. The crossover's group delay (0.3 ms at 1.5 kHz) is not compensated for
     the subs: 0.04 dB at 100 Hz. Possible refinement: in window mode the prefilter's upper corner could follow the high band's
     higher aliasing frequency.
15. **Preview mode** (planned): audition a piece without the speaker system, as a separate renderer behind the same source
    protocol (`src <i> pos …`), so a piece plays unchanged on the WFS engine, in a preview or on a discrete layout.
    - *Binaural (HRTF) with a probe*, first: a listener (position and head orientation) that can be moved around the
      listening area. Per source and speaker the driving function already gives delay and gain (`wfsmodel.py`,
      `wfsfield.js`); the preview adds the direction speaker → head and convolves each speaker signal with the HRTF for that
      direction (SOFA data; check the licence before bundling a set), summed over all speakers. At 256 speakers that is 256
      short convolutions per source (`partconv~` in Pd, a worker in the viewer). The probe can also show the local error and
      aliasing frequency at the listener. First step: the viewer, where the model exists.
    - *Discrete multichannel* layouts (5.1, 7.1.4, ...): a speaker table plus a panner (VBAP, item 9; the hybrid's VBAP
      already finds the pair around a point, triplets extend it).
    - *Ambisonics* (item 10): encode per source, decode to a layout or binaurally (rotatable with the probe's head
      orientation); the decoder is a setup-dependent matrix, kept in its own abstraction.
16. **Compensating the loudspeakers' frequency-dependent directivity** (planned): real drivers lose high frequencies off axis
    (duller at the side). For a virtual source, the wave leaves speaker i along its ray, at the angle φ_i to the speaker's
    normal (normal and focused sources, plane waves: from the geometry). With a directivity model D(f, φ) the loss can be
    pre-compensated per speaker and source, within limits.
    - *Model*: a piston from the driver radius (4FE32: about 3 cm), D = 2 J1(ka sin φ) / (ka sin φ), later measured
      curves per angle and band in the setup file (as `directivity` for subs).
    - *Pd*: no filter per source × speaker (M × N): a two-band shelf through the existing second `tapmatrix~` (the hybrid's
      high-band row per source): low band gain gL, high band gain gH = 1 / D_high(φ), capped (about +6 to +9 dB, driver load,
      noise); split at 2-4 kHz. Computed per source update next to `[pd hy]`. Combined with the hybrid it needs a third row or
      a merged weight.
    - *Limits*: right only along the ray, so a compromise for the sweet spot and its surroundings (the angle changes quickly
      for near and focused sources); the boost also hits what is already aliased.
    - *Order*: first in `wfsmodel.py` and the viewer (field and error maps show the effect; the viewer already radiates
      speakers as cardioid or piston), then Pd.
