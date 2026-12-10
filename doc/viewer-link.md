# Viewer link

The connection between a running Pd patch and the browser viewer (`tools/viewer/`): the viewer shows the setup
and the live source positions, and can move sources. The bridge (`tools/viewer/bridge.py`) and the viewer's side
(`link.js`, `osc.js`) and the Pd side (`[wfs.viewerlink]`, below) are implemented. `tools/viewer/demo_pd.js`
stands in for a patch. The WebSocket side is kept
tiny on purpose, so that the bridge can be a Python script on a normal OS or any other WebSocket server on an
embedded system.

```
Pd  --OSC over UDP-->  bridge  --WebSocket-->  viewer (browser, static page)
Pd  <--OSC over UDP--  bridge  <--WebSocket--
```

* Pd side: vanilla `[oscformat]` / `[oscparse]` with `[netsend -u -b]` / `[netreceive -u -b]`.
* A browser can't speak UDP, hence the bridge. It is a relay and knows only one message (the setup, below).
* The bridge listens on `localhost` unless told otherwise (no authentication).

## WebSocket side (the part to reimplement)

Plain WebSocket (RFC 6455) on `ws://<host>:<port>/`, any sub-protocol. Two frame types, nothing else:

| frame | direction | content |
| --- | --- | --- |
| binary | both | exactly one OSC packet (message or bundle), unchanged: what Pd sent or should receive over UDP |
| text | bridge → viewer | one JSON object, only `{"type": "setup", "name": "<file name>", "spec": <the setup JSON>}` |

The bridge forwards binary frames from the viewer to Pd and UDP packets from Pd to all viewers. It sends the
`setup` text frame when a viewer connects (if it knows a setup) and whenever Pd announces a new one. A bridge
without file access may never send it; the viewer then keeps its own, manually loaded setup.

## OSC namespace

Arguments are 32-bit floats (`f`) unless noted; coordinates in metres as in [protocol.md](protocol.md).
A source message of protocol.md becomes an OSC message with the source number in the address:
`src 3 pos 1 3 0` is `/wfs/src/3/pos 1.0 3.0 0.0`; `type`, `on`, `gain`, `xy`, `aed`, ... likewise.

| address | arguments | direction | meaning |
| --- | --- | --- | --- |
| `/wfs/src/<i>/<message>` | as in protocol.md | both | set a source property (Pd → viewer: the patch moved it; viewer → Pd: the user did) |
| `/wfs/src/<i>/grab` | none | viewer → Pd | the user holds source `i`; the patch should pause its own automation of it |
| `/wfs/src/<i>/release` | none | viewer → Pd | the user let go; the patch may resume |
| `/wfs/setup` | path (`s`) | Pd → bridge | a setup JSON was loaded; the bridge reads the file and sends the `setup` frame |
| `/wfs/load` | path (`s`) | bridge → Pd | the user loaded a setup in the viewer: the bridge wrote it to its `--upload-dir` and Pd should load it (`[wfs.viewerlink]`'s third outlet); Pd then answers with `/wfs/setup` |
| `/wfs/hello` | none | viewer → Pd | the viewer connected; the patch answers with the state of every source (`pos`, `type`, `on`) |

The viewer sends a setup the user loads (file picker or drop) while connected as a text frame
`{"type": "load", "name": "<file name>", "spec": <the setup JSON>}`. A bridge started with `--upload-dir <dir>`
writes it there and tells Pd with `/wfs/load`; without the option such frames are ignored. The Docker image
enables it. Only whole setups travel this way, editing speakers in the viewer is not supported.

## Rules

* The patch is the authority. While a source is grabbed the viewer sends its positions (at most ~30 per second,
  as the user drags) and ignores incoming ones for that source; after `release` it follows the patch again.
* Neither side sends back a value it just received (no echo loops).
* Pd → viewer position updates are limited to ~30 per second per source, bundled if possible.
* UDP datagrams are small: nothing large goes through OSC, which is why the setup is passed by path.

## Trying it

```
python3 tools/viewer/bridge.py                      # --port 8080 (viewer + WebSocket), --listen 9001 (OSC from Pd), --pd 127.0.0.1:9000
node tools/viewer/demo_pd.js setups/modules8.json   # moves three sources, as a patch would
```

Open `http://127.0.0.1:8080/?link` (the bridge serves the viewer; `?link` connects at once). A page opened from
`file://` works too: type the WebSocket address into the field in the header and press *connect*. The setup
path is relative to the directory the bridge was started in.

In the sound-field view all sources are drawn with their numbers (the one the field shows is filled). Click a
marker to select it, shift-click to select several; dragging a selected marker moves the whole selection. The
field shows the selected source only, unless the *sources* menu of the field view is set to *all, incoherent*
(independent signals: the powers add; level, error) or *all, coherent* (one signal: the pressures add, with
interference; the only reading of the pressure view, which is therefore always coherent). Only sources that
are on count. Tests: `node tools/viewer/osctest.js` (OSC encoding), `node tools/viewer/bridgetest.js`
(bridge, UDP and WebSocket).

## The Pd side: `[wfs.viewerlink <ns> <nsrc> [port to the bridge] [port from the bridge]]`

An abstraction (`lib/wfs.viewerlink.pd`, with the helper `wfs.viewerlink-src.pd`); `<ns>` is the namespace of the
system, `<nsrc>` the number of sources; the ports default to 9001 (Pd sends to the bridge) and 9000 (Pd listens),
the bridge's defaults. Vanilla objects only (`netsend -u -b`, `netreceive -u -b`, `oscformat`, `oscparse`, `clone`).

| | |
| --- | --- |
| left inlet | `src <i> <message...>`: what you send to the system, shown in the viewer (as `/wfs/src/<i>/<message>`); `setup <file.json>`: the setup, a path the bridge can read (relative to the bridge's directory); `connect <host> <port>`: the bridge's address |
| left outlet | `src <i> <message...>` from the viewer: connect it to the system (`[wfs~]`, `wfs.mcsystem~`) |
| middle outlet | `held <i> 1` on grab, `held <i> 0` on release: pause your own automation of source `i` while it is 1 |
| right outlet | the path of a setup the user loaded in the viewer (`/wfs/load`): connect it to your setup loading (`loadabs`) |

On `/wfs/hello` it sends the setup path again and the state of every source `0 … <nsrc>-1`, which it reads from
the variables `[v <ns>_<i>_sx]`, `sy`, `sz`, `stype`, `son` that `wfs.src~` keeps (the helper reads them: they have to
be set there). Notes: the address parts come out of `[oscparse]` as symbols, the abstraction turns the source number
back into a number (up to 3 digits); Pd has to run without `-batch` (in batch mode it does not poll its sockets).
Test: `venv/bin/python tests/viewerlinktest.py` (a fake bridge on UDP sockets).
