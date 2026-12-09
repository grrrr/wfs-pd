# WFS Docker image

One image for `linux/amd64` and `linux/arm64` (Raspberry Pi 4/5, Apple silicon, servers): Pd 0.56 (with the patches
of `tests/docker/build_pd.sh`) with ALSA, JACK and ALSA-MIDI, pdlua, the compiled `tapmatrix~`
external, the engine (`wfs~`), the setups, and a web control (the viewer with its WebSocket bridge).

```bash
docker build -f docker/Dockerfile -t wfs .          # from the repository root, submodules checked out
# or the CI image:  docker pull $CI_REGISTRY_IMAGE:latest
```

## Run

```bash
docker run --rm --device /dev/snd -p 8080:8080 -p 9000:9000/udp \
    -e WFS_SETUP=ring16 -e WFS_NSRC=8 wfs
```

Open `http://localhost:8080/?link` (needs `-p 8080:8080`; the container's own port is not reachable from the host otherwise): the viewer shows the setup and the live source positions and moves sources.
Without sound hardware (`WFS_AUDIO=none`) the engine runs without audio I/O, e.g. for control tests.

| interface | how |
| --- | --- |
| **audio** | ALSA: `--device /dev/snd` (`WFS_ALSADEV=hw:1` picks a card). JACK: `-e WFS_AUDIO=jack -v /dev/shm:/dev/shm` with the host's server (same user, `JACK_PROMISCUOUS_SERVER`). Inputs 1…`WFS_NSRC` feed the sources 0…, all speakers go to the outputs (the setup's `out` mapping); the channel counts follow the setup (`WFS_INCH`, `WFS_OUTCH`) |
| **MIDI** | ALSA sequencer (`--device /dev/snd`; `WFS_MIDI=none` switches it off). Channel c = source c−1. CC 20/21/22 = x/y/z over ±`WFS_MIDI_RANGE` m (default 10), CC 23 = gain −60…0 dB, note on/off = source on/off |
| **OSC** | UDP port 9000 (`WFS_OSC_PORT`): `/wfs/src/<i>/<message> args` as in [doc/viewer-link.md](../doc/viewer-link.md) and [doc/protocol.md](../doc/protocol.md), e.g. `/wfs/src/0/pos 1.0 3.0 0.0` |
| **web control** | HTTP and WebSocket on port 8080 (`WFS_WEB_PORT`, `WFS_WEB=0` switches it off): the viewer (`tools/viewer`) linked to the running system. No authentication: publish the port only in a trusted network |

## Settings

Environment variables (defaults in brackets):

| variable | meaning |
| --- | --- |
| `WFS_SETUP` [ring16] | a name of `setups/` in the image, or the path of a mounted setup (`-v $PWD/my:/setups -e WFS_SETUP=/setups/hall.json`), JSON or `.wfs.txt` |
| `WFS_NSRC` [8] | number of sources |
| `WFS_MAXDELAY` [400] | maximum delay in ms |
| `WFS_AUDIO` [auto] | `alsa` (if `/dev/snd` is there), `jack`, `none` |
| `WFS_SR` [48000], `WFS_AUDIOBUF` [20] | sample rate, ALSA buffer in ms |
| `WFS_INCH`, `WFS_OUTCH` | audio channels; default: `WFS_NSRC`, and the highest output channel of the setup |
| `WFS_MIDI` [auto], `WFS_MIDI_RANGE` [10] | `alsa` or `none`; span of the position controllers in m |
| `WFS_OSC_PORT` [9000], `WFS_WEB_PORT` [8080], `WFS_WEB` [1] | ports, web control on or off |
| `WFS_VERBOSE` [0] | 1 shows Pd's `realloc called …` messages (hidden by default) |
| `WFS_PD_ARGS`, `WFS_SEND` | extra Pd flags; extra Pd messages at start, e.g. `"; pd dsp 1"` |

Any other command replaces the system: `docker run --rm -it wfs sh`.

## Notes

* The system is `wfs~` as in the help patch (`wfs~-help.pd`); the container patch is `docker/wfs.docker.pd`
  (setup, audio in/out, OSC and viewer link, MIDI mapping in `docker/wfs.midictl.pd`). Messages not covered by
  OSC (`sweet`, `hybrid`, `ratelimit`, …, see the protocol) can be sent as OSC to `/wfs/...` only where the viewer
  link knows them; for the rest use `WFS_SEND`, or mount an own patch and run `pd` yourself.
* Real-time audio in a container needs the host's ALSA device and enough scheduling priority
  (`--cap-add=SYS_NICE --ulimit rtprio=95` allows Pd's real-time scheduling).
* CI: `.gitlab-ci.yml` builds and pushes the multi-arch image (`$CI_REGISTRY_IMAGE`, tags `latest`, the branch,
  the version tag).
