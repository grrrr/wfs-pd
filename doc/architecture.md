# Architecture

## Layers

```
            tools/wfsgen.py  (JSON setup -> weights, normals, taper, hull, latency, prefilter)
                 |                                   |
        <name>.conf.pd (msg box)            <name>.wfs.txt (run-time file)
                 |                                   |
  CORE (hvcc-safe, fixed N x M)            SCALABLE (vanilla Pd, rpi / desktop)
  <name>.main.pd -> <name>.core~           wfs.system~ <nsrc> <nspk> <maxdel>
     N x <name>.voice~ (generated)            [clone wfs.voice~]  + dynamic re-patching
         wfs.src~ + M x wfs.tap~                  wfs.src~ + [clone wfs.tapo~] (tap + throw~)
                                              [clone wfs.out~] (catch~ -> dac~, s~ monitor)
                 \                                  /
                  shared library lib/ (hvcc-safe vanilla only)
                  wfs.config  wfs.src~  wfs.tap~  wfs.prefilter~  wfs.dread~
```

* **lib/** contains only objects heavy supports: no `[list]`, `[clone]`, `[vline~]`, `[value]`, `[text]`,
  `[switch~]` or dynamic patching. Both variants use these abstractions unchanged.
* **Core**: `wfsgen.py core` writes an explicit N × M patch with `adc~` inputs, `dac~` outputs at the
  configured channels, and `@hv_param` receivers `src<i>_x|y|z|gain|type`. It is tested in Pd and
  compiled with hvcc (C++ build run natively against the reference model).
* **Scalable**: `wfs.system~` builds `[clone]`s by dynamic patching and rebuilds when a loaded setup
  has a different speaker count. A voice switched off with `on 0` stops its DSP (`[switch~]`).
  Loadbang doesn't reach dynamically created clones, so the engine broadcasts `wfs-built` after every
  build: voices switch on, outputs set their `dac~` channel, and `wfs.in~`/`wfs.mon~` re-bind.

### Per source (`wfs.src~`)

```
inlet~ -> wfs.prefilter~ -> lop~ (air damping) -> delwrite~ wfs-<i>-d <maxdelay>
control -> state [pack] (30 values) -> pass 1: hull distance, normal/focused decision (hysteresis)
                                    -> pass 2: one list per update  [s wfs-<i>-tap]
```

All source-level math (distance law, focus direction, plane-wave direction, normalisation constant)
happens once per update in `[expr]`s fed by the state list. The taps receive a single 14-element list.

### Per source × speaker (`wfs.tap~`)

The speaker geometry sits in the cold inlets of six `[expr]`s, loaded from tables on `wfs-spk-load`. Each
source update runs these exprs (r, ⟨x0−xs, n0⟩, focus window, delay, sigma, gain), then:

* small changes: `line~` ramps of delay and gain over `ramp` ms (Doppler);
* large jumps (|Δdelay| > ramp·maxdoppler, `doppler 0`, or a normal↔focused switch): **dip-and-jump**.
  The gain fades to 0 over `xfade`, the delay jumps, and the gain fades in. Updates arriving during a dip
  only update the targets. (Implemented with `[del]` and `line~`, because hvcc has no `vline~`.)
* the signal path is `wfs.dread~` (delay-line reader: Pd `delread4~` = 4-point; hvcc = linear) → `*~`.

The reader is isolated in `wfs.dread~` so that a better interpolation scheme can replace it in one place.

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
  normal/focused switch happens with hysteresis away from the array.
* **Focused sources**: the active speakers lie behind the source, as seen along the focus direction F
  (default: towards xref). The window is clip((⟨xs − x0, F⟩/r − cos(width/2)) / fsoft, 0, 1).

## Native Pd vs. hvcc

Measured with `tests/pd_vs_hvcc.py` (generated core with the prefilter on, identical input: an impulse plus
white noise; Pd 0.56 float32 vs. the hvcc 0.15 build with `-O3`; Apple Silicon):

| | ring16, 2 sources (32 taps) | modules8, 4 sources (256 taps) |
| --- | --- | --- |
| error relative to signal, 50–500 Hz | −75 dB | −75 dB |
| 0.5–2 kHz / 2–8 kHz / 8–20 kHz | −51 / −28 / −18 dB | −50 / −28 / −17 dB |
| SNR per speaker: near-integer delay / fractional ≈ 0.5 | 38 / 16 dB | 32 / 17 dB |
| render speed (× real time) hvcc / Pd | 90 / 61 | 18 / 14 |
| hvcc + c++ build time | 5 s + 8 s | 42 s + 46 s |

* The control math, prefilter and gains agree to about 1e-6 (see also `tests/hvtest.py`). The only
  audible difference is the **delay interpolation**: Pd's `delread4~` is 4-point, hvcc's is linear. The
  error rises with frequency and depends on the fractional delay, so it is a different HF comb per
  speaker. A better fractional delay in `wfs.dread~` (roadmap item 1) matters most for the hvcc builds.
* CPU: hvcc is only about 1.25–1.5× faster than Pd. Per-tap cost is similar; the gain from hvcc is the
  targets it reaches, not speed. For the Pi, the scalable variant with switched-off voices matters more.
* Pd32 is the target (as is hvcc's float32); Pd64 gives no relevant benefit here.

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
| interpolation N / L / C | Pd 4-point, hvcc linear (`wfs.dread~`) | ◐ selectable/better schemes planned |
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

1. Better fractional delay (e.g. windowed-sinc / Thiran allpass / oversampled Lagrange) in `wfs.dread~`.
2. Optional dual-reader tap for true normal↔focused and static crossfades (desktop).
3. Subwoofer management (crossover in `wfs.src~` or per output, sub sends). The 4FE32 modules are
   LF-limited.
4. Per-segment automatic pausing in the scalable variant (skip taps with zero gain).
5. Elevation for 2.5D multi-row setups (vertical panning between rows), alongside the full 3D mode.
6. OSC front end and a GUI (positions, meters via `wfs.mon~`).
7. Multi-machine split: each machine renders a subset of the speakers from the same source stream.
8. **Sweet-spot-limited secondary-source selection** (local WFS / local sound field synthesis): use only
   the speakers whose contribution reaches a restricted target area. Inside that area the effective
   spatial aliasing frequency rises. This fits the existing structure as an extra per-tap window in the
   gain expr (target centre and radius as globals or per source), next to the focus window. The prefilter's
   upper corner would then follow the reduced effective spacing.
9. **VBAP** as an alternative panner on the same speaker configuration. The generator precomputes the
   triangulation (pairs in 2D, triplets in 3D) and its inverse matrices into tables. The source finds the
   active triangle with an hvcc-safe loop, as with the hull test. The taps receive gains only (plus optional
   distance-compensation delays).
10. **Ambisonics** (encoder per source, decoder per speaker): the generator computes the decoder (e.g. AllRAD
   or EPAD for irregular layouts) into a table, so a tap becomes one row of the decoding matrix. hvcc-safe
   up to a fixed order.
   Per-source panner selection (WFS / VBAP / Ambisonics) would share sources, configuration and output
   buses.
