# Message protocol

All numbers are floats. Coordinates are in metres: **x = right, y = front, z = up**. Azimuth is in degrees, with
0 = front (+y) and positive values counter-clockwise seen from above (towards −x). Elevation is in degrees,
positive up.

## Source control

You can send to a source's control inlet, to `[s <ns>-<i>-ctl]` (core and single-process variants; `<ns>` = namespace,
see below), as `src <i> <message>` to `wfs.mcsystem~`, `wfs.system~` or `wfs.pdsystem~` (scalable variant; the only way for
`wfs.pdsystem~`, whose sources live in sub-processes), or as `<i> <message>` to a generated `<name>.core~` (core variant).

| message | meaning | default |
| --- | --- | --- |
| `pos x y z` | position | 0 2 0 |
| `xy x y` | x/y only | |
| `x v`, `y v`, `z v` | a single coordinate (used by hvcc parameters) | |
| `aed az el dist` | position in spherical coordinates (relative to the origin) | |
| `type t` | 0 = auto (normal or focused, from the listening-area hull), 1 = normal point, 2 = focused, 3 = plane wave (arriving from the direction of `pos`) | 0 |
| `gain dB` | level | 0 |
| `rolloff dB` | distance law in dB per doubling of distance (natural: −6.02) | −6.02 |
| `maxamp m` | radius around the reference point without distance attenuation (WFSCollider *maxAmpRadius*) | 1 |
| `damp a` | air damping: one-pole low-pass at 100 kHz / (R·a³) (WFSCollider *furseDistanceFilter*); 0 = off | 0 |
| `ramp ms` | smoothing time for delays and gains | 20 |
| `doppler 0/1` | 1: delay changes are ramped (Doppler); 0: every change is a dip-and-jump (WFSCollider *static*) | 1 |
| `maxdoppler r` | largest delay slope (ms/ms) that is still ramped; larger jumps use dip-and-jump | 0.5 |
| `xfade ms` | dip time for jumps and normal↔focused switches | 10 |
| `focusdir az [el]` | fixed radiation direction of a focused source | |
| `focusauto` | focused source radiates towards the reference point | (on) |
| `focuswidth deg` | full opening angle of the secondary sources used for a focused source | 180 |
| `on 0/1` | mute; in the scalable variant `on 0` also switches the voice's DSP off | 1 |
| `update` | recompute | |

## System messages (scalable variant)

To the inlet of `wfs.mcsystem~`, `wfs.system~` or `wfs.pdsystem~`:

| message | meaning |
| --- | --- |
| `load <file>` | read a setup (`.wfs.txt`, or `.json` with pdlua: see [setup-format.md](setup-format.md); relative to the patch that contains the system); rebuilds if `nspk` changed |
| `loadabs <path>` | the same with an absolute path (`wfs.mcsystem~`) |
| `reload` | read the last setup again |
| `spkrange <first> <count>` | use only the speakers first … first+count−1 of the setups (numbered from 0 in the engine); for splitting a large array over processes or machines (`wfs.mcsystem~`; default: all) |
| `build <nsrc> <nspk> <maxdelay>` | rebuild the engine |
| `src <i> <message>` | to source i (see above) |

## Audio in and out (scalable variant)

The engines contain no `adc~`/`dac~`. Audio comes in through named buses and goes out as one multichannel
signal:

| abstraction | function |
| --- | --- |
| `[wfs.in~ <ns> <i>]` | mono signal → source i |
| `[wfs.mcin~ <ns> <n> [first]]` | n-channel signal → sources first … first+n−1 |
| `[wfs.mcadc~ <ns> <n> [offset] [first]]` | audio inputs offset+1 … offset+n → sources first … first+n−1 (outlet: the n channels) |
| `[wfs.mcmon~ <ns>]` | all M speaker signals as one multichannel signal |
| `[wfs.mcdac~ <ns> [offset]]` | all speakers to the audio outputs: speaker j → channel offset + ch_j, ch_j from the setup's `out j ch`, default j+1 |
| `[wfs.mon~ <ns> <j>]` | one speaker signal (classic engine) |

## Configuration (`[s <ns>-cfg]`)

These are written by `tools/wfsgen.py`, either into a `.wfs.txt` file (loaded at run time with
`load <file>` on `wfs.system~`) or into a `<name>.conf` abstraction (core variant, hvcc). Order matters:
`ref` must come before `spk`, and `done` comes last.

| message | meaning |
| --- | --- |
| `nspk N` | number of speakers (scalable variant: rebuilds the engine if it changed) |
| `c m/s` | speed of sound |
| `ref x y z` | reference (listening) point |
| `dim 0/1` | 0 = 2.5D, 1 = 3D driving functions |
| `d0 ms` | global latency (pre-delay); must cover focused sources and plane waves (≥ array diameter / c) |
| `rmin m` | near-field clamp |
| `pf type flo fhi` | prefilter: 0 off, 1 = 2.5D (+3 dB/oct), 2 = 3D (+6 dB/oct) between flo and fhi (≈ aliasing frequency) |
| `hyst m` | hysteresis of the automatic normal/focused switch |
| `fsoft c` | softness of the focus window (in cosine units) |
| `spk i x y z nx ny nz w` | speaker i: position, normal (into the listening area), weight = spacing (2.5D: m, 3D: m²) × taper × trim gain |
| `out i ch` | output channel of speaker i (used by `wfs.mcdac~`; the core bakes channels into `dac~`) |
| `nhull K`, `hull k nx ny nz d` | convex listening area: inside ⇔ n·x − d ≥ 0 for all k |
| `done` | load the speaker data into all taps and recompute all sources |

## Internal names

All names live in a **namespace** `<ns>`, the first argument of every abstraction (for abstractions
created by `[clone]` the second, after the instance number): `[wfs.mcsystem~ roomA 4 64 400]` uses
`roomA-cfg`, `roomA-0-ctl`, and so on. Systems with different namespaces run side by side in one Pd
instance. The examples and generated patches use `wfs`.

| name | content |
| --- | --- |
| tables `<ns>-sx sy sz snx sny snz sw sr` | speaker positions, normals, weights, and distances to `ref` |
| tables `<ns>-hnx hny hnz hd` | hull planes |
| `<ns>-g-<param>` | global parameters, forwarded by `wfs.config` |
| `<ns>-<i>-tap` | source → taps: `sigma X Y Z G FX FY FZ FC FS K D0 dim rmin` |
| `<ns>-<i>-tc` | source → taps: `ramp jumpthreshold xfade` |
| `<ns>-<i>-d` | delay line of source i |
| `<ns>-spk-load`, `<ns>-update` | broadcasts after a configuration |
| `<ns>-built` | scalable variant: sent after every (re)build of the engine |
| `<ns>-in-<i>` | source input (throw~/catch~), all scalable engines |
| `<ns>-out-<j>`, `<ns>-spk-<j>` | classic engine: speaker sum (throw~/catch~), monitor of one speaker (s~) |
| `<ns>-tm` | multichannel engine: voices → `tapmatrix~` (`row`, `jump`, `get` with the voice's arrays) |
| `<ns>-mcout` | multichannel engine: speaker sum (throw~/catch~ with M channels) |
| `<ns>-spk` | all scalable engines: all speakers (send~ with M channels), read by `wfs.mcmon~` and `wfs.mcdac~` |
| `<ns>-g-out` | `out i ch` pairs from the setup (for `wfs.mcdac~`) |
| `wfssub …`, `<$0>-to-<k>`, `<$0>-all` | `wfs.pdsystem~`: messages to its sub-processes |
