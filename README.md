# WFS in Pure Data

A Wave Field Synthesis renderer for Pd with two variants:

* **Core**: fixed source and speaker counts, vanilla objects only, compiles with **hvcc** (embedded,
  plugins, web). Generated as an explicit N × M patch.
* **Scalable**: for desktops and Raspberry Pi; setups are loaded at run time and the engine rebuilds
  itself. `wfs.mcsystem~` (multichannel signals, the default), `wfs.system~` (classic) or
  `wfs.pdsystem~` (the multichannel engine on several cores, for large arrays). Pd ≥ 0.56 with the patches
  of `tests/docker/build_pd.sh`. The multichannel engine runs its delays and gains in `[tapmatrix~]`;
  it comes as the git submodule `ext/tapmatrix` (`git clone --recurse-submodules`, or
  `git submodule update --init`). Build or install the external for 3–20× less CPU
  (`make -C ext/tapmatrix PDINCLUDEDIR=…`); otherwise its abstraction fallback with the same interface is used.

Both share the abstractions in `lib/`. The feature set covers point, focused and plane-wave sources, and
the target is WFSCollider parity (see [doc/architecture.md](doc/architecture.md)). The driving functions
are the physical 2.5D/3D ones with **per-speaker spacing weights**. Irregular, gapped, piecewise-linear
(module) and stacked layouts, as well as 3D surfaces, are handled by the same code.

## Quick start (scalable)

Open `examples/demo_scalable.pd` (it loads `setups/ring16.wfs.txt`; change the `load` message to
switch setups). With [pdlua](https://github.com/ben-wes/pd-lua) installed, the systems load the JSON setups
directly (`load setups/modules8.json`); without it, convert them first:

```bash
python3 tools/wfsgen.py config examples/setups/modules8.json -o examples/setups
```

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

## Quick start (core / hvcc)

```bash
python3 tools/wfsgen.py core examples/setups/ring16.json --sources 4
```

```bash
cd build/ring16 && ../../venv/bin/hvcc ring16.main.pd -o hv -n wfs -p ../../lib .
```

`ring16.main.pd` also runs in Pd. All send/receive names live in a namespace (first argument of every
abstraction; `--namespace`, default `wfs`), so several systems can run in one Pd instance. It maps `adc~ 1..N` to the sources and the speakers to `dac~` at the
configured channels, and exposes `src<i>_x|y|z|gain|type` as hvcc parameters.

## Layout

| path | content |
| --- | --- |
| `lib/` | shared hvcc-safe abstractions: `wfs.config`, `wfs.src~`, `wfs.tap~`, `wfs.prefilter~` + `wfs.pfsection`, `wfs.dread~` |
| `scalable/` | multichannel: `wfs.mcsystem~`, `wfs.mcvoice~`, `wfs.mcsig~`, `wfs.mcdelread4~`; multi-core: `wfs.pdsystem~`, `wfs.pdsub.pd`; classic: `wfs.system~`, `wfs.voice~`, `wfs.tapo~`, `wfs.out~`, `wfs.mon~`; I/O: `wfs.in~`, `wfs.mcin~`, `wfs.mcadc~`, `wfs.mcmon~`, `wfs.mcdac~`; setups: `wfs.setup` (pdlua, JSON), `wfs.readsetup` |
| `ext/tapmatrix` | submodule: the `tapmatrix~` external (sources) and its abstraction fallback |
| `tools/wfsgen.py` | setup generator (JSON → config, SVG; `core` → N × M patches); stdlib only |
| `tools/wfsmodel.py` | reference model of the math (stdlib only) |
| `tools/build_lib.py` | the generator `lib/`, `scalable/` and the demo came from (documentation; writes to `build/generated/`) |
| `tools/pdedit.py` | small structural editor for the hand-made patches (delete/add boxes, renumber connections) |
| `examples/setups/` | ring, room (4 joined walls), irregular with gap and wing, 8×8 module octagon, stacked half-shifted modules, 3D dome |
| `tests/` | Pd batch tests vs. the model, scalable rebuild test (also multi-core, `spkrange`), moving-source click test, I/O mapping test, hvcc native build test |
| `doc/` | [architecture](doc/architecture.md), [protocol](doc/protocol.md), [setup format](doc/setup-format.md), [CPU and memory estimator](doc/performance.md) |

The patches in `lib/`, `scalable/` and `examples/demo_scalable.pd` are maintained by hand. They are
structurally static: all setup-dependent data arrives at run time, and the scalable engines rebuild their
DSP by dynamic patching. `tools/build_lib.py` is the generator they came from; it now writes only into
`build/generated/` for comparison. In the multichannel patches, the messages that build `[pd $0-dsp]`
refer to object numbers inside the created subpatch: the outer layout is free, the created structure
must stay consistent with them. Only the per-setup patches of `tools/wfsgen.py core` are generated
(`tests/layouttest.py` checks them for overlapping boxes).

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
PDVER=0.57-0 tests/docker/run.sh python3 tests/scalabletest.py modules8 mc
```

The image builds Pd from source once (`tests/docker/build_pd.sh`): by default 0.56-5 with two patches
from grrrr/pure-data, the fix for an uninitialised multichannel `catch~` buffer and the single-precision
4-point interpolation (`fix/float_interpolation`), see doc/architecture.md. `PDVER` selects another
release, `PDPATCH=fix` (`catch~` fix only) or `none` the patch set.

CPU and memory over source and speaker counts: `tests/bench_scaling.py`, fitted by
`tools/bench_fit.py`; results and an estimator in [doc/performance.md](doc/performance.md).

This needs Pd ≥ 0.56 (with the `catch~` fix for the multichannel engine) and numpy; the hvcc part also needs hvcc and a C++ compiler. The environment
variables `PY`, `PD` and `HVCC` override the defaults. For every source type and setup, each tap's delay
and gain in Pd (and in the hvcc build) matches `tools/wfsmodel.py` to about 1e-5.
`tests/pd_vs_hvcc.py` compares native Pd and the hvcc build (results in
[doc/architecture.md](doc/architecture.md#native-pd-vs-hvcc)).

### GitLab CI

`.gitlab-ci.yml` runs on `debian:trixie-slim` (Pd 0.56-5 + patches built from source with
`tests/docker/build_pd.sh`, hvcc from PyPI) with these jobs:

* `generated-files`: the example configs must match the generator; generated cores must not have
  overlapping boxes (the hand-made patches are only reported).
* `pd-tests`: model, prefilter, scalable (multichannel and classic) and moving-source tests.
* `hvcc-tests`: compile with hvcc, build and run natively, compare with the model.
* `pd-vs-hvcc` (manual): the comparison report as an artifact.

Set the CI variable `HVCC_SPEC` to install your own hvcc fork instead of PyPI's.
