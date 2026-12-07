# Message protocol

All numbers are floats. Coordinates are in metres: **x = right, y = front, z = up**. Azimuth is in degrees, with
0 = front (+y) and positive values counter-clockwise seen from above (towards −x). Elevation is in degrees,
positive up.

## Source control

You can send to `[s <ns>_<i>_ctl]` (`wfs.mcsystem~`; `<ns>` = namespace, see below) or as `src <i> <message>`
to `wfs.mcsystem~` or `wfs.pdsystem~` (the only way for `wfs.pdsystem~`, whose sources live in
sub-processes).

| message | meaning | default |
| --- | --- | --- |
| `pos x y z` | position | 0 2 0 |
| `xy x y` | x/y only | |
| `x v`, `y v`, `z v` | a single coordinate | |
| `aed az el dist` | position in spherical coordinates (relative to the origin) | |
| `type t` | 0 = auto (normal or focused, from the listening-area hull), 1 = normal point, 2 = focused, 3 = plane wave (arriving from the direction of `pos`) | 0 |
| `gain dB` | level | 0 |
| `rolloff dB` | distance law in dB per doubling of distance (natural: −6.02) | −6.02 |
| `maxamp m` | radius around the reference point without distance attenuation (WFSCollider *maxAmpRadius*) | 1 |
| `damp a` | air damping: one-pole low-pass at 100 kHz / (R·a³) (WFSCollider *furseDistanceFilter*); 0 = off | 0 |
| `ramp ms` | smoothing time for delays and gains | 20 |
| `doppler 0/1` | 1: delay changes are ramped (Doppler); 0: every change is a dip-and-jump (WFSCollider *static*) | 1 |
| `maxdoppler r` | largest delay slope (ms/ms) that is still ramped; larger jumps use dip-and-jump | 0.5 |
| `xfade ms` | crossfade time for jumps and normal↔focused switches (dip time with `xfademode 0` or without the compiled `tapmatrix~`) | 10 |
| `focusdir az [el]` | fixed radiation direction of a focused source | |
| `focusauto` | focused source radiates towards the reference point | (on) |
| `dirpat a` / `dirpat name` | directional source: every array speaker's weight is multiplied by D = a + (1 − a) cos θ, θ = angle between the source's facing and the direction source → speaker (the sign is kept: the rear lobe is out of phase). a: 1 omni, 0.5 cardioid, 0.37 supercardioid, 0.25 hypercardioid, 0 figure-8 (names: `omni cardioid supercardioid hypercardioid figure8 dipole`). Frequency independent; not for plane waves or subs; check focused sources by ear (they have `focusdir` already) | omni |
| `dirfacing az [el]` | the direction the source faces (az 0 = +y, positive counter-clockwise) | 0 |
| `focuswidth deg` | full opening angle of the secondary sources used for a focused source | 180 |
| `on 0/1` | mute; `on 0` also switches the voice's DSP off | 1 |
| `update` | recompute | |

## System messages

To the inlet of `[wfs~]` (or of `wfs.mcsystem~` / `wfs.pdsystem~` directly):

| message | meaning |
| --- | --- |
| `load <file>` | read a setup (`.wfs.txt`, or `.json` with pdlua: see [setup-format.md](setup-format.md); relative to the patch that contains `[wfs~]`, or the system); rebuilds if `nspk` changed |
| `loadabs <path>` | the same with an absolute path |
| `reload` | read the last setup again |
| `spkrange <first> <count>` | use only the speakers first … first+count−1 of the setups (numbered from 0 in the engine); for splitting a large array over processes or machines (`wfs.mcsystem~`; default: all) |
| `xfademode 0/1` | 1: jumps and normal↔focused switches are true crossfades (old and new tap sound together for `xfade` ms, no dip) instead of dip-and-jump; sent to `tapmatrix~` (`xfademode`). Reset to 1 on an engine rebuild; the compiled external and the abstraction fallback both support it | 1 |
| `ratelimit <ms>` | minimum interval between two position/state updates of one source (default 100, 0 = no limit). Applies per source inside `wfs.src~` and only to the position messages (`pos`, `xy`, `aed`, `x`, `y`, `z`), which trigger the full recalculation: the first one goes through at once; further ones within the interval are collapsed to the latest and processed when it ends. All other messages (`type`, `gain`, `rolloff`, `focus`, ...) recalculate only their own stage and are not limited. Bounds the control-rate DSP work (e.g. on the ESP32) to 1000/ms full recalculations per second per source. |
| `ratestagger a` | 0…1: how far the first update interval of each source is shifted against the others (golden-ratio phase × `ratelimit` × a), so the limited updates of several sources do not coincide. 0 = off (default; measured: staggering gave no measurable gain on the ESP32). Applies to the interval armed by the next `update` (`build`/load). |
| `stagger K` | staggered source updates: 0 = off (default, every update runs at once); K > 0: position and state changes only set a flag of the source, a scheduler visits K sources per 2 ms tick round-robin and runs the flagged ones, and the voices hand their new rows to `tapmatrix~` together at the end of the tick (see [architecture.md](architecture.md), value groups and update phases) |
| `build <nsrc> <nspk> <maxdelay>` | rebuild the engine |
| `src <i> <message>` | to source i (see above) |
| `sweet <cx> <cy> <r> [margin]` | sweet-spot area for the speaker selection (roadmap item 8 in [architecture.md](architecture.md)): a horizontal disc, centre and radius in m, margin = width of the cos² taper beyond `r` (default 0.3 m). Only sets the area |
| `hybrid <Hz> <r> [mode]` | the hybrid (roadmap item 14 in [architecture.md](architecture.md)): crossover [Hz], radius of the high band's area [m] (centre and margin: the `sweet` area; until a `sweet` message the setup's `ref` and 0.3 m) and mode (0 window, 1 VBAP: the pair is found around the centre). Only for setups with a `hybrid` key |
| `hybrid on 0/1` | switch the hybrid on or off (default off): above the crossover only the selected speakers play (the low band is untouched); off: plain WFS. All sources are recomputed |
| `sweet on 0/1` | switch the selection off/on (default off), keeping the area: for A/B comparisons. On: a speaker stays active if its ray (from the speaker along the virtual wave's horizontal propagation direction) passes the disc, or if it lies within `r` of the source (point and focused sources: the speakers next to a source at the array keep playing it); the others get gain 0 (tapmatrix~ skips them). All sources are recomputed; their gains ramp to the new selection |

## Audio in and out

The engines contain no `adc~`/`dac~`. Audio comes in through named buses and goes out as one multichannel
signal:

| abstraction | function |
| --- | --- |
| `[wfs.in~ <ns> <i>]` | mono signal → source i |
| `[wfs.mcin~ <ns> <n> [first]]` | n-channel signal → sources first … first+n−1 |
| `[wfs.mcadc~ <ns> <n> [offset] [first]]` | audio inputs offset+1 … offset+n → sources first … first+n−1 (outlet: the n channels) |
| `[wfs.mcmon~ <ns>]` | all M speaker signals as one multichannel signal |
| `[wfs.mcdac~ <ns> [offset]]` | all speakers to the audio outputs: speaker j → channel offset + ch_j, ch_j from the setup's `out j ch`, default j+1 |


## Configuration (`[s <ns>_cfg]`)

These come from `load <file>`: `[wfs.setup]` (pdlua) computes them from a JSON setup, or
`tools/wfsgen.py` writes them into a `.wfs.txt` file. Order matters:
`ref` must come before `spk`, and `done` comes last.

| message | meaning |
| --- | --- |
| `nspk N` | number of speakers (rebuilds the engine if it changed) |
| `c m/s` | speed of sound |
| `ref x y z` | reference (listening) point |
| `dim 0/1` | 0 = 2.5D, 1 = 3D driving functions |
| `d0 ms` | global latency (pre-delay); must cover focused sources and plane waves (≥ array diameter / c) |
| `rmin m` | near-field clamp |
| `pf type flo fhi` | prefilter: 0 off, 1 = 2.5D (+3 dB/oct), 2 = 3D (+6 dB/oct) between flo and fhi (≈ aliasing frequency) |
| `hyst m` | hysteresis of the automatic normal/focused switch: focused once the source is more than `m` inside the listening area, normal as soon as it is outside; default 0 (a band > 0 leaves an inward-moving source nearly silent for `m` metres) |
| `fsoft c` | softness of the focus window (in cosine units) |
| `spk i x y z nx ny nz w` | speaker i: position, normal (into the listening area), weight = spacing (2.5D: m, 3D: m²) × taper × trim gain |
| `out i ch` | output channel of speaker i (used by `wfs.mcdac~`) |
| `xover f [pan]` | subwoofer crossover [Hz] (Linkwitz-Riley 4th order) and the direction-dependent sub weighting b (0..1, default 0); only in setups with subwoofers. Takes effect at `done`; a configuration without it has no subwoofers (crossover off) |
| `sub i ms` | speaker i is a subwoofer, with a delay [ms] (aligning its latency to the slowest speaker); its `spk` weight is its share (1 / number of subs) × trim gain. Takes effect at `done` (`<ns>_ssub`, `<ns>_strim`); every sub plays every source below the crossover, aligned at ref |
| `dly i ms` | array speaker i gets an extra delay [ms]: the setup's measured latencies, aligned to the slowest speaker (for subs the same value is in `sub`). Staged in `<ns>_strim_new`, applied at `done` (`<ns>_strim`); speakers without a line get 0 |
| `hybridcfg f r m` | the setup's `hybrid` defaults (frequency, radius, mode, applied only while no `hybrid f r m` message set values) and the capability: the engine builds the matrix for the high band (takes effect at `done`) |
| `vpos x y` | (hybrid, 2.5D) the horizontal position of an array speaker, one line per array speaker in order, not tied to an index (`spkrange` keeps them all): the VBAP pair is found among all of them → `[text <ns>_vpos]` (cleared by `hybridcfg`) |
| `subdir ux uy uz` | (with pan > 0) the unit direction ref → sub of every sub, in order, not tied to a speaker index: `spkrange` keeps all of them, so the weights are normalised over all subs also in a sub-process. Takes effect at `done` (`[text <ns>_subdirs]`) |
| `nhull K`, `hull k nx ny nz d` | convex listening area: inside ⇔ n·x − d ≥ 0 for all k |
| `done` | load the speaker data and recompute all sources |
| `sweet …` | as the system message `sweet` (it is passed on to here); kept in `[v <ns>_sweet_x/y/r/r0/m/on]` |

## Internal names

All names live in a **namespace** `<ns>`, the first argument of every abstraction (for abstractions
created by `[clone]` the second, after the instance number): `[wfs.mcsystem~ roomA 4 64 400]` uses
`roomA_cfg`, `roomA_0_ctl`, and so on. Systems with different namespaces run side by side in one Pd
instance. The examples use `wfs`.

| name | content |
| --- | --- |
| tables `<ns>_sx sy sz snx sny snz sw sr` | speaker positions, normals, weights, and distances to `ref` |
| tables `<ns>_hnx hny hnz hd` | hull planes |
| `<ns>_g_<param>` | global parameters, forwarded by `wfs.config` |
| `<ns>_<i>_tap` | source → voice: `sigma X Y Z G FX FY FZ FC FS K D0 dim rmin A T`, geometry only: `G = C·max(R, 0.1)` (plane: `C`) and `A = 1`; the level (gain, rolloff, maxamp, on) is not in it, `wfs.src~` applies it to the signal |
| `<ns>_<i>_dir` | source → voice: `b fx fy fz` (b = 1 − a, the facing vector); zeros = omni |
| `[v <ns>_<i>_tramp tthr txfade]` | source → voice and `wfs.calc`: ramp [ms], jump threshold [ms], crossfade [ms] (values, read where used) |

| `<ns>_spk_load`, `<ns>_update` | broadcasts after a configuration |
| `<ns>_built` | sent after every (re)build of the engine |
| `<ns>_in_<i>` | source input (throw~/catch~) |
| `<ns>_tm` | voices → `tapmatrix~` (`row`, `jump`, `get` with the voice's arrays) |
| `<ns>_mcout` | speaker sum (throw~/catch~ with M channels) |
| `<ns>_spk` | all speakers (send~ with M channels), read by `wfs.mcmon~` and `wfs.mcdac~` |
| `<ns>_g_out` | `out i ch` pairs from the setup (for `wfs.mcdac~`) |
| `wfssub …`, `<$0>-to-<k>`, `<$0>-all` | `wfs.pdsystem~`: messages to its sub-processes |
