#!/bin/sh
# Build and install Pd from source (into /usr/local), used by tests/docker/Dockerfile and .gitlab-ci.yml.
#   tests/docker/build_pd.sh [version] [opt|fix|none]
# version: a pure-data release tag (default 0.56-5)
# opt (default): + catch~ buffer fix + expr names like $0_x or $0_tab[$f1] + single-precision 4-point
# interpolation (grrrr/pure-data) + faster pd~ (pd-tilde-speed.patch, beside this script); fix: without the last two;
# none: the plain release.
# PD_AUDIO=1: with ALSA (audio + MIDI) and JACK (needs libasound2-dev, libjack-jackd2-dev); default: no audio backends (tests).
# Needs: curl, patch, build-essential, autoconf, automake, libtool, gettext.
set -e
VER=${1:-0.56-5}
HERE=$(cd "$(dirname "$0")" && pwd)
LOCAL=
CATCH_FIX=https://github.com/grrrr/pure-data/commit/816c18b8191b17d0c9299479ac61ada840695b21.patch
EXPR_FIX=https://github.com/grrrr/pure-data/commit/37de6ca2a9b42d96d9dc315792f887472d9587dd.patch
FLOAT_FIX=https://github.com/grrrr/pure-data/commit/ac0d12fc7b7cb78cf8a8502aa10f3bfb24871387.patch
case "${2:-opt}" in
  opt)  PATCHES="$CATCH_FIX $EXPR_FIX $FLOAT_FIX"; LOCAL="$HERE/pd-tilde-speed.patch" ;;
  fix)  PATCHES="$CATCH_FIX $EXPR_FIX" ;;
  none) PATCHES="" ;;
  *)    echo "patch set: opt, fix or none" >&2; exit 1 ;;
esac
SRC=$(mktemp -d)
curl -sfL "https://github.com/pure-data/pure-data/archive/refs/tags/$VER.tar.gz" | tar xz -C "$SRC" --strip-components=1
cd "$SRC"
for u in $PATCHES; do curl -sfL "$u" | patch -s -p1; done
if [ -n "$LOCAL" ]; then patch -s -p1 < "$LOCAL"; fi
./autogen.sh >/dev/null
if [ -n "$PD_AUDIO" ]; then AUDIO="--enable-alsa --enable-jack"; else AUDIO="--disable-alsa --disable-jack"; fi
./configure -q $AUDIO --disable-portaudio --disable-portmidi --without-local-portaudio >/dev/null
make -j"$(nproc)" >/dev/null 2>&1
make install >/dev/null
cd / && rm -rf "$SRC"
echo "Pd $VER (patches: ${2:-opt}) installed in /usr/local"
