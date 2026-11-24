# WFS in Pure Data

A Wave Field Synthesis renderer for Pd (desktops, Raspberry Pi, embedded via libpd). Setups are loaded at
run time and the engine rebuilds itself: `wfs.mcsystem~` (multichannel signals), or `wfs.pdsystem~` (the
same engine on several cores, for large arrays). Pd ≥ 0.56 with the patches of `tests/docker/build_pd.sh`.
The engine runs its delays and gains in `[tapmatrix~]`; it comes as the git submodule `ext/tapmatrix`
(`git clone --recurse-submodules`, or `git submodule update --init`). Build or install the external for
3–20× less CPU (`make -C ext/tapmatrix PDINCLUDEDIR=…`); otherwise its abstraction fallback with the same
interface is used.

The feature set covers point, focused and plane-wave sources, and the target is WFSCollider parity (see
[doc/architecture.md](doc/architecture.md)). The driving functions are the physical 2.5D/3D ones with
**per-speaker spacing weights**. Irregular, gapped, piecewise-linear (module) and stacked layouts, as well
as 3D surfaces, are handled by the same code.

## Quick start

Open `examples/demo_scalable.pd` (it loads `setups/ring16.wfs.txt`; change the `load` message to
switch setups). With [pdlua](https://github.com/ben-wes/pd-lua) installed, the systems load the JSON setups
directly (`load setups/modules8.json`); without it, convert them first:

```bash
python3 tools/wfsgen.py config examples/setups/modules8.json -o examples/setups
```

To look at a setup, open `tools/viewer/index.html` in a browser (works from `file://`, no server) and
pick or drop one or more JSON setups: top view, front/side/3D views for setups with height, hover info
per speaker (position, weights, taper, output channel). With WebGL2 it also simulates the sound field
of one source (pressure, level or error against the wanted field; drag the source, pick type and frequency).

```
[wfs.mcsystem~ wfs 4 16 400]  <- namespace nsrc nspk maxdelay-ms (nspk adapts to the loaded setup)
[load setups/x.wfs.txt(       <- relative to your patch (or setups/x.json, with pdlua)
[src 0 pos 1 3 0(  [src 0 type 3(  [src 1 on 0(   ...  see doc/protocol.md
[wfs.in~ wfs 0]       audio into source 0          [wfs.mcadc~ wfs 4 0 0]  audio inputs 1..4 -> sources 0..3
[wfs.mcmon~ wfs]      all speaker signals (mc)     [wfs.mcdac~ wfs 0]      all speakers -> audio outputs 1..M
[wfs.pdsystem~ wfs 32 256 400 4]  <- the same on 4 sub-processes (speakers split; + 8 blocks latency)
```

The engines have no `adc~`/`dac~`: audio goes in and out through the namespace's buses, and
`wfs.mcadc~`/`wfs.mcdac~` connect them to the sound card with a channel offset (and the setup's `out`
mapping).

## Layout

| path | content |
| --- | --- |
| `lib/` | per-source abstractions: `wfs.config` (configuration store), `wfs.src~` (source state, prefilter, air damping), `wfs.prefilter~` + `wfs.pfsection` |
| `scalable/` | engine: `wfs.mcsystem~`, `wfs.mcvoice~`; multi-core: `wfs.pdsystem~`, `wfs.pdsub.pd`; I/O: `wfs.in~`, `wfs.mcin~`, `wfs.mcadc~`, `wfs.mcmon~`, `wfs.mcdac~`; setups: `wfs.setup` (pdlua, JSON), `wfs.readsetup` |
| `ext/tapmatrix` | submodule: the `tapmatrix~` external (sources) and its abstraction fallback |
| `tools/wfsgen.py` | setup generator (JSON → `.wfs.txt`), the reference for `wfs.setup`; stdlib only |
| `tools/viewer/` | setup viewer for the browser (`index.html`); `wfsgeom.js` is a JS port of the generator's geometry, checked by `geomtest.js`; `wfsfield.js` ports the driving functions of `wfsmodel.py` (sound-field view), checked by `fieldtest.js` |
| `tools/wfsmodel.py` | reference model of the math (stdlib only) |
| `tools/pdpatch.py`, `tools/pdedit.py` | patch writer for the tests; small structural editor for the hand-made patches |
| `examples/setups/` | ring, room (4 joined walls), irregular with gap and wing, 8×8 module octagon, stacked half-shifted modules, 3D dome |
| `tests/` | Pd batch tests vs. the model (all source types), engine rebuild test (also multi-core, `spkrange`), moving-source click test, I/O mapping test, JSON loader test, benchmarks |
| `doc/` | [architecture](doc/architecture.md), [protocol](doc/protocol.md), [setup format](doc/setup-format.md), [CPU and memory estimator](doc/performance.md) |

The patches in `lib/`, `scalable/` and `examples/demo_scalable.pd` are maintained by hand. They are
structurally static: all setup-dependent data arrives at run time, and the engines rebuild their DSP by
dynamic patching. The messages that build `[pd $0-dsp]` refer to object numbers inside the created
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

```bash
PDVER=0.57-0 tests/docker/run.sh python3 tests/scalabletest.py modules8
```

The image builds Pd from source once (`tests/docker/build_pd.sh`): by default 0.56-5 with two patches
from grrrr/pure-data, the fix for an uninitialised multichannel `catch~` buffer and the single-precision
4-point interpolation (`fix/float_interpolation`), see doc/architecture.md. `PDVER` selects another
release, `PDPATCH=fix` (`catch~` fix only) or `none` the patch set.

CPU and memory over source and speaker counts: `tests/bench_scaling.py`, fitted by
`tools/bench_fit.py`; results and an estimator in [doc/performance.md](doc/performance.md).

This needs Pd ≥ 0.56 (a stock release is fine), pdlua for the JSON tests, and numpy. The environment
variables `PY` and `PD` override the defaults. For every source type and setup, each tap's delay and gain
matches `tools/wfsmodel.py` to about 1e-5.

### GitLab CI

`.gitlab-ci.yml` runs on `debian:trixie-slim` (Pd 0.56-5 + patches and pdlua, built from source with
`tests/docker/build_pd.sh` and `build_pdlua.sh`) with these jobs:

* `generated-files`: the example setups must match the generator and the viewer's JS port of it
  (`node tools/viewer/geomtest.js`), the viewer's driving functions must match `tools/wfsmodel.py`
  (`node tools/viewer/fieldtest.js`); overlapping boxes in the patches are reported.
* `pd-tests`: model (all source types), prefilter, engine rebuild (single and multi-core), JSON loader,
  I/O mapping and moving-source tests.

The submodule `ext/tapmatrix` is checked out by the CI (`GIT_SUBMODULE_STRATEGY: normal`); if that project
is private, allow this project's CI job token in its settings.
