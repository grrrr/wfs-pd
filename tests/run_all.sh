#!/bin/sh
# Run the complete test suite (Pd >= 0.56 with the patches of tests/docker/build_pd.sh, numpy,
# hvcc + c++ for the hvcc part).
# Environment: PY (python with numpy), PD (pd binary), HVCC (hvcc executable).
set -e
cd "$(dirname "$0")/.."
PY=${PY:-venv/bin/python}
$PY tools/wfsgen.py core examples/setups/ring16.json --sources 4 >/dev/null
$PY tests/layouttest.py
$PY tests/pdtest.py
$PY tests/prefiltertest.py
for s in irregular modules8 dome3d; do $PY tests/scalabletest.py $s mc; $PY tests/scalabletest.py $s; $PY tests/scalabletest.py $s pd; done
WFS_SPKRANGE="6 20" $PY tests/scalabletest.py modules8 mc
WFS_PD_PROCS=3 WFS_TEST_SRC=2 $PY tests/scalabletest.py modules8 pd
$PY tests/iotest.py
$PY tests/setuptest.py
for s in ring16 modules8 dome3d; do WFS_JSON=1 $PY tests/scalabletest.py $s mc; done
for s in ring16 irregular modules8 dome3d; do $PY tests/dyntest.py $s mc; $PY tests/dyntest.py $s; $PY tests/dyntest.py $s pd; done
for s in ring16 irregular dome3d; do $PY tests/hvtest.py $s 2>&1 | grep -E "PASS|FAIL|rror"; done
