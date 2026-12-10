#!/bin/bash
# Container entry point: audio/MIDI/OSC/web control for the WFS system (docker/README.md).
# All settings are environment variables (defaults in brackets):
#   WFS_SETUP      setup: a name in /opt/wfs/setups (ring16) or a path to a .json/.wfs.txt, e.g. a mounted /setups/x.json
#   WFS_NSRC [8]   number of sources (audio inputs 1..N feed the sources 0..N-1)
#   WFS_MAXDELAY [400] ms        WFS_SR [48000]        WFS_AUDIOBUF [20] ms
#   WFS_VERBOSE [0]: 1 shows Pd's realloc messages
#   WFS_AUDIO      alsa | jack | none (auto: alsa if /dev/snd exists, else none)
#   WFS_ALSADEV    ALSA device, e.g. hw:1 (default: the first card)
#   WFS_INCH, WFS_OUTCH   audio channels (default: nsrc; highest output channel of the setup)
#   WFS_MIDI       alsa | none (auto: alsa if /dev/snd/seq exists);  WFS_MIDI_RANGE [10] m: CC 20-22 span -R..R
#   WFS_OSC_PORT [9000] UDP in         WFS_BRIDGE_PORT [9001] UDP Pd -> web bridge (internal)
#   WFS_WEB [1]    web control (viewer + WebSocket bridge)      WFS_WEB_PORT [8080]
#   WFS_PD_ARGS    extra Pd flags,  WFS_SEND  extra Pd messages ("; wfs src 0 pos 1 2 0")
# Any other command is run as given: docker run wfs sh
set -e
if [ $# -gt 0 ]; then exec "$@"; fi
W=/opt/wfs
SETUP=${WFS_SETUP:-ring16}
case "$SETUP" in
  */*|*.json|*.txt) FILE=$SETUP ;;
  *) FILE=$W/setups/$SETUP.json ;;
esac
[ -f "$FILE" ] || { echo "wfs: setup not found: $FILE" >&2; exit 1; }
NSRC=${WFS_NSRC:-8}
RUN=$(mktemp -d)

# speaker count and highest output channel -> number of audio output channels
case "$FILE" in
  *.json) python3 $W/tools/wfsgen.py config "$FILE" -o "$RUN" >/dev/null; TXT=$RUN/$(basename "$FILE" .json).wfs.txt ;;
  *) TXT=$FILE ;;
esac
OUTCH=${WFS_OUTCH:-$(awk '$1=="nspk"{n=$2+0} $1=="out"{c=$3+0; if(c>m)m=c} END{print (m>n?m:n)}' "$TXT")}
INCH=${WFS_INCH:-$NSRC}

# audio and MIDI back ends
AUDIO=${WFS_AUDIO:-auto}
[ "$AUDIO" = auto ] && { [ -d /dev/snd ] && AUDIO=alsa || AUDIO=none; }
case "$AUDIO" in
  alsa) A="-alsa -inchannels $INCH -outchannels $OUTCH -r ${WFS_SR:-48000} -audiobuf ${WFS_AUDIOBUF:-20}"
        [ -n "$WFS_ALSADEV" ] && A="$A -alsaadd $WFS_ALSADEV" ;;
  jack) A="-jack -inchannels $INCH -outchannels $OUTCH" ;;
  none) A="-nosound -r ${WFS_SR:-48000}" ;;
  *) echo "wfs: WFS_AUDIO is alsa, jack or none" >&2; exit 1 ;;
esac
MIDI=${WFS_MIDI:-auto}
[ "$MIDI" = auto ] && { [ -e /dev/snd/seq ] && MIDI=alsa || MIDI=none; }
[ "$MIDI" = alsa ] && M="-alsamidi -midiindev 1" || M="-nomidi"

OSC=${WFS_OSC_PORT:-9000}; BR=${WFS_BRIDGE_PORT:-9001}; R=${WFS_MIDI_RANGE:-10}
# one-object patch: the abstraction with the settings as arguments
printf '#N canvas 0 0 500 100 12;\n#X obj 10 10 wfs.docker %s %s %s %s %s -%s %s;\n' \
  "$FILE" "$NSRC" "${WFS_MAXDELAY:-400}" "$OSC" "$BR" "$R" "$R" > $RUN/main.pd

if [ "${WFS_WEB:-1}" != 0 ]; then
  python3 $W/tools/viewer/bridge.py --host 0.0.0.0 --port "${WFS_WEB_PORT:-8080}" --listen "$BR" --pd "127.0.0.1:$OSC" --upload-dir "$RUN/setups" &
fi

echo "wfs: setup $FILE, $NSRC sources, $OUTCH outputs, audio $AUDIO, midi $MIDI, osc udp/$OSC, web ${WFS_WEB_PORT:-8080}"
# Pd prints "realloc called with N bytes" (stdout) on every engine rebuild; hidden unless WFS_VERBOSE=1.
# Pd runs as a child so that SIGTERM (docker stop) can be passed on: as PID 1 it would be ignored.
# shellcheck disable=SC2086
if [ "${WFS_VERBOSE:-0}" = 1 ]; then F=cat; else F="grep --line-buffered -v realloc"; fi
pd -stderr -nogui $A $M \
  -path $W/docker:$W/lib:$W:$W/externals/tapmatrix~:$W/externals/untilloop:$W/externals/wfs.vbap:$W/externals/wfs.spkcalc:$W/externals/wfs.hull:$W/externals/wfs.srctap -lib pdlua \
  $WFS_PD_ARGS -open $RUN/main.pd ${WFS_SEND:+-send "$WFS_SEND"} > >($F) 2> >($F >&2) &
PD=$!
trap 'kill $PD 2>/dev/null' TERM INT
wait $PD
trap - TERM INT
wait $PD
