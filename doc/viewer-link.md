# Viewer link (planned)

Design of the connection between a running Pd patch and the browser viewer (`tools/viewer/`): the viewer shows
the setup and live source positions, and can move sources. **Not implemented yet.** The WebSocket side is kept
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
| `/wfs/hello` | none | viewer → Pd | the viewer connected; the patch answers with the state of every source (`pos`, `type`, `on`) |

## Rules

* The patch is the authority. While a source is grabbed the viewer sends its positions (at most ~30 per second,
  as the user drags) and ignores incoming ones for that source; after `release` it follows the patch again.
* Neither side sends back a value it just received (no echo loops).
* Pd → viewer position updates are limited to ~30 per second per source, bundled if possible.
* UDP datagrams are small: nothing large goes through OSC, which is why the setup is passed by path.
