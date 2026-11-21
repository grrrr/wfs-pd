#!/bin/sh
# Run a command in the test container with only the project folder mounted:
#   tests/docker/run.sh python3 tests/pdtest.py ring16          (Pd 0.55 from Debian)
#   PDVER=056 tests/docker/run.sh python3 tests/pdtest.py      (Pd 0.56-2 built from source)
set -e
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
#   PDVER=056fix ...                                           (0.56-2 + catch~ buffer fix, grrrr/pure-data)
#   PDVER=056opt ...                                           (056fix + float 4-point interpolation in delread4~/tabread4~)
CATCH_FIX=https://github.com/grrrr/pure-data/commit/816c18b8191b17d0c9299479ac61ada840695b21.patch
FLOAT_FIX=https://github.com/grrrr/pure-data/commit/ac0d12fc7b7cb78cf8a8502aa10f3bfb24871387.patch
PATCHES=""
case "$PDVER" in
  056)    IMG=wfs-pd056-test; DF=Dockerfile.pd056 ;;
  056fix) IMG=wfs-pd056fix-test; DF=Dockerfile.pd056; PATCHES="$CATCH_FIX" ;;
  056opt) IMG=wfs-pd056opt-test; DF=Dockerfile.pd056; PATCHES="$CATCH_FIX $FLOAT_FIX" ;;
  *)      IMG=wfs-pd-test; DF=Dockerfile ;;
esac
docker image inspect $IMG >/dev/null 2>&1 || docker build -q --build-arg "PD_PATCH=$PATCHES" -t $IMG -f "$ROOT/tests/docker/$DF" "$ROOT/tests/docker" >/dev/null
exec docker run --rm -v "$ROOT":/repo -w /repo $IMG "$@"
