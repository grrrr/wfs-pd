# WFS in Pure Data

A Wave Field Synthesis renderer for Pd (desktops, Raspberry Pi, embedded via libpd). The object is
`[wfs~]` (this folder, help: `wfs~-help.pd`). Setups are loaded at run time and the engine rebuilds itself:
`wfs.mcsystem~` (multichannel signals), or with a `processes` argument `wfs.pdsystem~` (the same engine on
several cores, for large arrays). Pd ≥ 0.56 with the patches of `tests/docker/build_pd.sh`.
The engine runs its delays and gains in `[tapmatrix~]`; it comes as the git submodule `ext/tapmatrix`
(`git clone --recurse-submodules`, or `git submodule update --init`). Build or install the external for
3–20× less CPU (`make -C ext/tapmatrix PDINCLUDEDIR=…`); otherwise its abstraction fallback with the same
interface is used.

The feature set covers point, focused and plane-wave sources, and the target is WFSCollider parity (see
[doc/architecture.md](doc/architecture.md)). The driving functions are the physical 2.5D/3D ones with
**per-speaker spacing weights**. Irregular, gapped, piecewise-linear (module) and stacked layouts, as well
as 3D surfaces, are handled by the same code.

## Quick start

Add this folder to Pd's search path (or `[declare -path <this folder>]`) and open `wfs~-help.pd`: it
loads `setups/ring16.json`; change the `load` message to switch setups. JSON setups need
[pdlua](https://github.com/ben-wes/pd-lua); without it, generate the `.wfs.txt` files (not in the
repository) and load those:

```bash
python3 tools/wfsgen.py config setups/*.json
```

To look at a setup, open `tools/viewer/index.html` in a browser (works from `file://`, no server) and
pick or drop one or more JSON setups: one 3D view (drag to rotate and tilt, wheel to zoom), hover info
per speaker (position, weights, taper, output channel). With WebGL2 it also simulates the sound field
of one source (pressure, level or error against the wanted field; drag the source, pick type and frequency,
show one source or all that are on (incoherent or coherent sum), the field lies on the floor plane at the height of ref (switch it off with "sound field"), and optionally a speaker directivity: piston or cardioid
instead of the model's ideal monopoles).

```
[wfs~ wfs 4 16 400]           <- namespace nsrc nspk maxdelay-ms (nspk adapts to the loaded setup)
[load setups/x.json(          <- relative to your patch (or setups/x.wfs.txt, without pdlua)
[src 0 pos 1 3 0(  [src 0 type 3(  [src 1 on 0(   ...  see doc/protocol.md
[wfs.in~ wfs 0]       audio into source 0          [wfs.mcadc~ wfs 4 0 0]  audio inputs 1..4 -> sources 0..3
[wfs.mcmon~ wfs]      all speaker signals (mc)     [wfs.mcdac~ wfs 0]      all speakers -> audio outputs 1..M
[wfs~ wfs 32 256 400 4]       <- the same on 4 sub-processes (wfs.pdsystem~: speakers split; + 8 blocks latency)
```

The engines have no `adc~`/`dac~`: audio goes in and out through the namespace's buses, and
`wfs.mcadc~`/`wfs.mcdac~` connect them to the sound card with a channel offset (and the setup's `out`
mapping).

## Docker

An image (`linux/amd64`, `linux/arm64`) with Pd, the engine, ALSA/JACK audio, MIDI, OSC and the web control
can be built from this repository; see [docker/README.md](docker/README.md) for the options.

```bash
git submodule update --init --recursive
docker build -f docker/Dockerfile -t wfs .
docker run --rm --device /dev/snd -p 8080:8080 -p 9000:9000/udp wfs
```

`--device /dev/snd` needs a Linux host. On macOS and Windows a container cannot reach the sound card: start it with
`-e WFS_AUDIO=none` to use only the viewer, the web control and OSC.

The web control (viewer linked to the running system) is then at <http://localhost:8080/?link>; it is only
reachable when the port is published with `-p`.

## Layout

| path | content |
| --- | --- |
| `wfs~.pd`, `wfs~-help.pd` | the object: creates `wfs.mcsystem~` (processes 0, default) or `wfs.pdsystem~` (processes > 0); its help patch |
| `lib/` | engine: `wfs.mcsystem~`, `wfs.mcvoice~`, `wfs.calc` (speaker loop and jump decision), `wfs.spkcalc` (delay and gain of one speaker); multi-core: `wfs.pdsystem~`, `wfs.pdsub.pd`; per source: `wfs.config` (configuration store), `wfs.src~` (source state, crossover, prefilter, air damping), `wfs.xover~` (subwoofer crossover), `wfs.prefilter~` + `wfs.pfsection`; I/O: `wfs.in~`, `wfs.mcin~`, `wfs.mcadc~`, `wfs.mcmon~`, `wfs.mcdac~`; setups: `wfs.setup` (pdlua, JSON), `wfs.readsetup` |
| `ext/tapmatrix` | submodule: the `tapmatrix~` external (sources) and its abstraction fallback |
| `ext/wfs.spkcalc` | the `wfs.spkcalc` external (C, delay and gain of one speaker) shadowing the abstraction `lib/wfs.spkcalc.pd`; test: `tests/calctest.py` with the external |
| `ext/wfs.vbap` | the `wfs.vbap` external (C, VBAP pair of the hybrid) shadowing the abstraction `lib/wfs.vbap.pd`; test: external = abstraction |
| `ext/wfs.hull` | the `wfs.hull` external (C, distance to the hull of a source) shadowing `lib/wfs.hull.pd`; test: external = abstraction |
| `ext/wfs.srctap` | the `wfs.srctap` external (C, per-source tap values) shadowing `lib/wfs.srctap.pd`; test: external = abstraction |
| `ext/untilloop` | the `untilloop` external (C counting loop, 0..N-1 per iteration) shadowing the abstraction `lib/untilloop.pd`; test: external = abstraction |
| `tools/wfsgen.py` | setup generator (JSON → `.wfs.txt`), the reference for `wfs.setup`; stdlib only |
| `tools/viewer/` | setup viewer for the browser (`index.html`); `wfsgeom.js` is a JS port of the generator's geometry, checked by `geomtest.js`; `wfsfield.js` ports the driving functions of `wfsmodel.py` (sound-field view), checked by `fieldtest.js`; `bridge.py`, `osc.js`, `link.js`: link to a running Pd patch over OSC ([doc/viewer-link.md](doc/viewer-link.md)) |
| `tools/wfsmodel.py` | reference model of the math (stdlib only), also the spatial-aliasing ray model and the sweet-spot selection (roadmap item 8) |
| `tools/aliasing.py` | aliasing frequency of a setup at ref, in the listening area and in a sweet spot, with and without the sweet-spot selection, and the number of active taps |
| `tools/pdpatch.py`, `tools/pdedit.py` | patch writer for the tests; small structural editor for the hand-made patches |
| `setups/` | JSON setups (the `.wfs.txt` are generated, not in git): ring, room (4 joined walls), irregular with gap and wing, 8×8 module octagon, stacked half-shifted modules, 3D dome |
| `tests/` | `aliasingtest.py`: the aliasing model and the sweet-spot window (no Pd); `subtest.py`: subwoofers - crossover, alignment and level at ref (no Pd); `hybridtest.py`: the hybrid, local WFS in the high band (no Pd); `subpdtest.py`: the subwoofers in Pd against the model; `damptest.py`: air damping against the model; `timetest.py`: time course of moving sources (ramps, dips, hysteresis); Pd batch tests vs. the model (all source types), engine rebuild test (also multi-core, `spkrange`), moving-source click test, I/O mapping test, JSON loader test, benchmarks |
| `doc/` | [architecture](doc/architecture.md), [protocol](doc/protocol.md), [setup format](doc/setup-format.md), [viewer link](doc/viewer-link.md), [CPU and memory estimator](doc/performance.md) |

The patches `wfs~.pd`, `wfs~-help.pd` and those in `lib/` are maintained by hand. They are
structurally static: all setup-dependent data arrives at run time, and the engines rebuild their DSP by
dynamic patching. The messages that build `[pd $0_dsp]` refer to object numbers inside the created
subpatch: the outer layout is free, the created structure must stay consistent with them.

The earlier prototype patches (`main_*.pd`, `wfs_*.pd`, …) are kept locally in `prototype/`; they are not
part of the repository.

## Tests

```bash
tests/run_all.sh
```

To keep everything inside the project folder, the tests can run in Docker; only the project folder is
mounted:

```bash
tests/docker/run.sh python3 tests/pdtest.py
```

The whole suite in Docker:

```bash
tests/docker/run.sh sh -c 'PY=python3 PD=/usr/local/bin/pd sh tests/run_all.sh'
```

```bash
PDVER=0.57-0 tests/docker/run.sh python3 tests/scalabletest.py modules8
```

The image builds Pd from source once (`tests/docker/build_pd.sh`): by default 0.56-5 with three patches
from grrrr/pure-data, the fix for an uninitialised multichannel `catch~` buffer, `expr` names like `$0_x`
and the single-precision 4-point interpolation (`fix/float_interpolation`), and with a faster `[pd~]`
(`tests/docker/pd-tilde-speed.patch`), see doc/architecture.md. `PDVER` selects another release, `PDPATCH=fix`
(without the last two) or `none` the patch set. An image that exists is used as it is: after a change of the
patches, remove it (`docker image rm wfs-pd-0.56-5-opt`).

CPU and memory over source and speaker counts: `tests/bench_scaling.py`, fitted by
`tools/bench_fit.py`; results and an estimator in [doc/performance.md](doc/performance.md).

This needs Pd ≥ 0.56 (a stock release is fine), pdlua for the JSON tests, and numpy. The environment
variables `PY` and `PD` override the defaults. For every source type and setup, each tap's delay and gain
matches `tools/wfsmodel.py` to about 1e-5.

### GitLab CI

`.gitlab-ci.yml` runs on `debian:trixie-slim` (Pd 0.56-5 + patches and pdlua, built from source with
`tests/docker/build_pd.sh` and `build_pdlua.sh`) with these jobs:

* `generated-files`: every setup must generate its `.wfs.txt`, the setups must match the viewer's JS port of the generator
  (`node tools/viewer/geomtest.js`), the viewer's driving functions must match `tools/wfsmodel.py`
  (`node tools/viewer/fieldtest.js`, also the aliasing model and the sweet spot), the aliasing model must
  reproduce the classic criterion (`tests/aliasingtest.py`), the subwoofer model must align and sum at ref
  (`tests/subtest.py`), the hybrid must beat plain WFS above the aliasing frequency without touching the low band
  (`tests/hybridtest.py`); overlapping boxes in the patches are reported.
* `pd-tests`: `[pd~]` with our patch (`tests/pdtildetest.py`), model (all source types), prefilter, subwoofers,
  engine rebuild (single and multi-core), JSON loader, I/O mapping and moving-source tests.

The submodule `ext/tapmatrix` is checked out by the CI (`GIT_SUBMODULE_STRATEGY: normal`); if that project
is private, allow this project's CI job token in its settings.


## License

GNU General Public License 3, see [LICENSE.txt](LICENSE.txt).

