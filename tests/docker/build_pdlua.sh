#!/bin/sh
# Build and install pdlua (Lua objects for Pd: wfs.setup reads JSON setups) into Pd's extra folder.
#   tests/docker/build_pdlua.sh [commit]   (needs git, make, a C compiler, Pd's headers in /usr/local/include/pd)
# The fork github.com/ben-wes/pd-lua is the Pd 0.56 compatible one (glist_getrtext, open_via_path);
# agraef/pd-lua 0.12.23 does not build against Pd 0.56.
set -e
REV=${1:-b73ed1ad}
SRC=$(mktemp -d)
git clone -q --recurse-submodules https://github.com/ben-wes/pd-lua "$SRC"
cd "$SRC"
git -c advice.detachedHead=false checkout -q "$REV"
git submodule -q update --init
make -s PDINCLUDEDIR=/usr/local/include/pd >/dev/null 2>&1
make -s install PDLIBDIR=/usr/local/lib/pd/extra >/dev/null 2>&1
cd / && rm -rf "$SRC"
echo "pdlua (ben-wes/pd-lua $REV) installed in /usr/local/lib/pd/extra/pdlua"
