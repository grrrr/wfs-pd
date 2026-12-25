#!/bin/sh
# Run the complete test suite (Pd >= 0.56 with the patches of tests/docker/build_pd.sh, pdlua, numpy).
# Environment: PY (python with numpy), PD (pd binary).
set -e
cd "$(dirname "$0")/.."
PY=${PY:-venv/bin/python}
$PY tests/aliasingtest.py
$PY tests/subtest.py
$PY tests/hybridtest.py
$PY tests/pdtildetest.py  # [pd~] with our patch: exact signals and lists
$PY tests/pdtest.py
$PY tests/prefiltertest.py
$PY tests/subpdtest.py
$PY tests/damptest.py
WFS_STAGGER=2 $PY tests/damptest.py  # staggered: damping follows the tap update (not the message)
$PY tests/proftest.py 4 1 3  # staggered scheduler serves all sources (multi-source) + stage profile
$PY tests/latencytest.py
$PY tests/dirsrctest.py
# the rampx events (xfademode 1) run with the compiled tapmatrix~ or the abstraction fallback
$PY tests/timetest.py
$PY tests/hybpdtest.py
$PY tests/scalabletest.py modules8sub; $PY tests/scalabletest.py modules8sub pd; $PY tests/scalabletest.py modules8sub wfs pd
WFS_SPKRANGE="60 6" $PY tests/scalabletest.py modules8sub; WFS_PD_PROCS=3 $PY tests/scalabletest.py modules8sub pd
WFS_JSON=1 $PY tests/scalabletest.py modules8sub; WFS_SWEET="0.1 0.3 0.4 0.3" $PY tests/scalabletest.py modules8sub pd
$PY tests/dyntest.py modules8sub; $PY tests/dyntest.py modules8sub pd
WFS_HYBRID="1500 0.25 1" $PY tests/scalabletest.py modules8sub; WFS_HYBRID="1500 0.25 0" $PY tests/scalabletest.py modules8sub
WFS_HYBRID="1500 0.25 1" $PY tests/scalabletest.py modules8sub pd; WFS_HYBRID="1500 0.25 0" $PY tests/scalabletest.py modules8sub pd
WFS_HYBRID="1500 0.25 1" WFS_SPKRANGE="60 6" $PY tests/scalabletest.py modules8sub; WFS_HYBRID="1500 0.25 1" WFS_PD_PROCS=3 $PY tests/scalabletest.py modules8sub pd
WFS_HYBRID="1500 0.25 1" WFS_SWEET="0.1 0.3 0.4 0.3" $PY tests/scalabletest.py modules8sub wfs pd
WFS_HYBRID="1500 0.25 1" WFS_SWEET="0.1 0.3 0.4 0.3" WFS_SWEET_EARLY=1 $PY tests/scalabletest.py modules8sub pd
WFS_HYBRID="1500 0.25 1" $PY tests/dyntest.py modules8sub; WFS_HYBRID="1500 0.25 1" $PY tests/dyntest.py modules8sub pd
for s in irregular modules8 dome3d; do $PY tests/scalabletest.py $s; $PY tests/scalabletest.py $s pd; done
WFS_SPKRANGE="6 20" $PY tests/scalabletest.py modules8
WFS_PD_PROCS=3 WFS_TEST_SRC=2 $PY tests/scalabletest.py modules8 pd
$PY tests/scalabletest.py modules8 wfs; $PY tests/scalabletest.py modules8 wfs pd
WFS_SWEET="0.1 0.3 0.4 0.3" $PY tests/scalabletest.py modules8 pd; WFS_SWEET="0.1 0.3 0.4 0.3" $PY tests/scalabletest.py modules8 wfs
WFS_SWEET="0.1 0.3 0.4 0.3" WFS_SWEET_EARLY=1 $PY tests/scalabletest.py modules8; WFS_SWEET="0.1 0.3 0.4 0.3" WFS_SWEET_EARLY=1 $PY tests/scalabletest.py modules8 pd
$PY tests/iotest.py
$PY tests/setuptest.py
for s in ring16 modules8 dome3d; do WFS_JSON=1 $PY tests/scalabletest.py $s; done
for s in ring16 irregular modules8 dome3d; do $PY tests/dyntest.py $s; $PY tests/dyntest.py $s pd; done
