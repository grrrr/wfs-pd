#!/bin/sh
# Run a command in the test container with only the project folder mounted:
#   tests/docker/run.sh python3 tests/pdtest.py ring16
# Pd is built from source once per variant (tests/docker/build_pd.sh):
#   PDVER   release tag (default 0.56-5), e.g. 0.57-0
#   PDPATCH opt (default): catch~ buffer fix + expr names like $0_x + single-precision 4-point interpolation; fix; none
set -e
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PDVER=${PDVER:-0.56-5}
PDPATCH=${PDPATCH:-opt}
IMG=wfs-pd-$PDVER-$PDPATCH
docker image inspect $IMG >/dev/null 2>&1 || docker build -q --build-arg "PD_VERSION=$PDVER" --build-arg "PD_PATCHES=$PDPATCH" \
  -t $IMG -f "$ROOT/tests/docker/Dockerfile" "$ROOT/tests/docker" >/dev/null
exec docker run --rm -v "$ROOT":/repo -w /repo $IMG "$@"
