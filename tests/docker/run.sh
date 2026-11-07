#!/bin/sh
# Run a command in the test container with only the project folder mounted:
#   tests/docker/run.sh python3 tests/pdtest.py ring16          (Pd 0.55 from Debian)
#   PDVER=056 tests/docker/run.sh python3 tests/pdtest.py      (Pd 0.56-2 built from source)
set -e
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
if [ "$PDVER" = 056 ]; then IMG=wfs-pd056-test; DF=Dockerfile.pd056; else IMG=wfs-pd-test; DF=Dockerfile; fi
docker image inspect $IMG >/dev/null 2>&1 || docker build -q -t $IMG -f "$ROOT/tests/docker/$DF" "$ROOT/tests/docker" >/dev/null
exec docker run --rm -v "$ROOT":/repo -w /repo $IMG "$@"
