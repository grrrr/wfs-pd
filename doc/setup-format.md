# Setup description (JSON)

A setup is read either by `tools/wfsgen.py` (writes `.wfs.txt`) or, in Pd, directly:
`load setup.json` on `wfs.mcsystem~` or `wfs.pdsystem~` uses `[wfs.setup]`,
a pdlua object (Pd ≥ 0.56: [github.com/ben-wes/pd-lua](https://github.com/ben-wes/pd-lua), also on deken)
with a port of the generator's geometry. Both give the same configuration (`tests/setuptest.py`); the
`.wfs.txt` files round to 6 digits, `[wfs.setup]` sends full precision. Without pdlua only `.wfs.txt`
setups load.

```json
{
  "name": "modules8",
  "c": 343,
  "ref": [0, 0, 0],
  "dim": "2.5D",
  "taper": 0.4,
  "arrays": [ { "type": "module_ring", "count": 8, "radius": 1.2, "n": 8, "spacing": 0.11 } ]
}
```

## Global keys

| key | default | meaning |
| --- | --- | --- |
| `name` | `wfs` | base name of the generated files |
| `c` | 343 | speed of sound [m/s] |
| `ref` | [0,0,0] | reference/listening point (2.5D amplitude reference, auto normals, focus direction) |
| `dim` | `2.5D` | `2.5D` (horizontal arrays, geometry projected to the xy plane) or `3D` (area weights, 3D normals) |
| `taper` | 0 | taper length [m] at *open* contour ends (half Hann); closed contours and joined corners aren't tapered |
| `gap` | 2.5 | a neighbour distance > gap × median spacing splits a contour (e.g. a door); the pieces are tapered |
| `join_tolerance` | 1.6 | contours whose end points are closer than this × spacing are joined (walls, modules) |
| `cell_height` | spacing | 3D only: height used to turn the spacing of a contour into an area weight |
| `latency` | `auto` | global pre-delay [ms]; auto = max(speaker distance, 2 × radius) / c + 1 ms |
| `rmin` | `auto` | near-field clamp [m]; auto = min(2 × spacing, 0.3 × median speaker distance to ref) |
| `prefilter` | `{"type": "auto", "flo": 100, "fhi": "auto"}` | `type`: `auto`, `off`, `2.5D`, `3D`; fhi auto = c / (2 × median spacing) |
| `hysteresis` | 0 | normal/focused switching hysteresis [m], on the inside of the array. Keep it 0: inside the band a source is still a point source in front of the speakers and nearly silent |
| `focus_softness` | 0.1 | focus window softness |
| `max_hull` | 64 | cap on the number of hull planes (subsampled beyond) |
| `max_source_distance` | 100 | sizes the delay lines: maxdelay = latency + distance / c |
| `crossover` | `{"freq": 120, "pan": 0}` | subwoofers only: `freq` = crossover [Hz], Linkwitz-Riley 4th order; `pan` = direction-dependent sub weights b, 0..1 (0: all subs equal) |

## Array types

Each array can also take `gain` (dB trim: one number for the array, or a list with one value per speaker, the length must match), `channels` (first channel, or a list), `taper` (overrides the global
value) and `join` (false: never join it to other contours).

**Measured latencies**: `latency` (ms) of an array, sub arrays included, is the latency inherent to its
loudspeakers/channels (amplifier, DSP, driver), not a delay to add: as one number for the whole array or as a list with one value per speaker (the length
must match). The generator aligns all speakers to the slowest one: every other speaker gets the difference
as an extra delay (`dly <index> <ms>`, for a sub it is the trim of its `sub` line), so the wave fronts stay right and the global pre-delay `d0` is
unchanged; `maxdelay` grows by the largest offset. Only differences matter. (The former sub key `delay` is gone, it
is an error: use `latency`.)

**Subwoofers**: an array with `"role": "sub"` (usually `"type": "points"` with `positions`) holds the
subwoofers. They are not part of the WFS geometry: not in the spacing, weights, normals, hull or `rmin`, but in
the latency. Every sub plays every source below the crossover, delayed so that it reaches `ref` together with
the WFS wave front, with a gain such that all subs together give the virtual source's level there
(`sub_tap` in `tools/wfsmodel.py`, where the reasoning is written down). `gain` (dB) trims a sub's level,
`directivity` makes the
subs directional: a first-order pattern a + (1 − a) cos θ around their normal, given as a (0..1) or by name
(`omni` 1, `cardioid` 0.5, `supercardioid` 0.37, `hypercardioid` 0.25); the normal is `normals` (points), else
`facing` (azimuth in degrees, as for modules), else towards `ref`. The generator divides each sub's weight by
its pattern towards `ref` (|D| ≥ 0.1, the sign kept for a rear lobe), so the level at `ref` stays right; the
model and the viewer radiate the subs with the pattern (frequency-independent: real cardioid subs keep it only
over a band). Pd needs nothing for it: the compensation is in the weight. With `crossover.pan` = b > 0 the subs
are weighted per source towards its direction seen from `ref`: v = max(0, 1 − b + b cos φ), normalised so that
their sum at `ref` stays the source's level (`sub_weight` in `tools/wfsmodel.py`; b = 0.5 with four corner
subs: +4.6 dB for the pair on the source's side, −10.7 dB for the other one). It fades out for sources within
0.5 m of `ref`. The array gets the
crossover's high pass (in addition to the prefilter), the subs its low pass. The configuration has the extra
lines `xover <Hz>` and `sub <index> <delay>` (from the latencies); a sub's `spk` weight is its share (1 / number of subs) times
its trim gain. Example: `setups/modules8sub.json`. In Pd every source has a crossover (`wfs.xover~`), and the
engine gets a second `tapmatrix~` for the low band only for setups with subwoofers.

| type | keys | notes |
| --- | --- | --- |
| `line` | `n`, `start`, `end` | equidistant, end points included |
| `polygon` / `polyline` | `corners`, `spacing`, `closed`, `inset` | speakers centred on the edges, half a step from the corners |
| `circle` | `n`, `radius`, `center`, `start_az`, `span` | closed if span = 360 |
| `module` | `n`, `spacing`, `center`, `facing`, `rows` | one bar; `facing` = azimuth the drivers radiate to |
| `modules` | `n`, `spacing`, `placements: [{center, facing}]`, `rows` | several bars; adjacent bars are joined into one contour |
| `module_ring` | `count`, `radius`, `n`, `spacing`, `center`, `start_az`, `rows` | bars on a regular polygon (radius = apothem), facing the centre |
| `points` | `positions`, `normals`, `weights`, `contour`, `closed` | arbitrary layout; `contour: true` = ordered along a line (weights from neighbour distances), otherwise a point cloud |
| `sphere` | `n`, `radius`, `center`, `min_el` | quasi-uniform (Fibonacci) sphere or dome, point cloud |

`rows` stacks shifted copies of a bar, e.g. `[{"z": 0, "shift": 0}, {"z": 0.1, "shift": 0.055}]` for two rows
of 11 cm modules shifted by half a spacing. The drivers of all rows are interleaved along the bar. In 2.5D,
distances are measured in the horizontal projection, so the stack acts as one array with half the spacing:
half the weight per driver and twice the aliasing frequency.

## Weights, normals, hull

* **Contours** (ordered speakers): weight = mean distance to the two neighbours; an open end gets the
  distance to its single neighbour. Normal = perpendicular to the local tangent, oriented towards `ref`.
* **Point clouds**: normal = towards `ref`; weight = d² (3D) or d (2.5D), with d = mean distance to the 4
  nearest neighbours. Explicit `normals`/`weights` override.
* **Hull**: one plane per distinct speaker plane (n·x ≥ n·x0). The listening area is the region in front of
  every speaker; for non-convex layouts this is their convex intersection.

`tools/viewer/index.html` shows a setup in the browser: open it (from `file://` as well) and pick or drop
the JSON file. It computes the geometry with `tools/viewer/wfsgeom.js`, a port of the generator
(`node tools/viewer/geomtest.js` checks it against the `.wfs.txt` files). Circle size = weight, fill = taper,
colour = array, red = normal, shaded area = listening area (hull); hover a speaker for its values. Arrays
may carry a `name` or `label`, which the viewer shows. The sound-field view (WebGL2) shows the monochromatic
field of one source in a plane (xy, xz or yz, by default through `ref`), with the driving functions of `tools/wfsmodel.py`
(ported in `tools/viewer/wfsfield.js`, checked by `node tools/viewer/fieldtest.js`). The speakers radiate as ideal monopoles in the model; the viewer adds a directivity around each speaker's normal (default cardioid for array speakers, subs carry their own pattern, omni unless set; piston or monopole selectable), an extra of the viewer and not part of `wfsmodel.py`. Virtual sources can be directional too (`dirpat`, `dirfacing`, see [protocol.md](protocol.md)); `wfsfield.js` takes `dirpat` / `dirfacing` in `source()`.
A colour bar at the bottom right of the field view shows the scale and the unit of the chosen mode (pressure in multiples of the
RMS over the listening area, level and error in dB, aliasing in Hz on a log scale).
The mode "aliasing" maps the spatial aliasing frequency of the ray model in `wfsmodel.py` (2.5D; white line:
the chosen frequency), and "sweet spot" applies the speaker selection for a disc (radius, taper margin;
drag the centre with "drag: sweet spot") to every mode, so the error view shows what it costs elsewhere.
`python3 tools/aliasing.py <setup.json> --src X Y --sweet CX CY R` prints the same as numbers.
"hybrid" (plain WFS below a crossover, above it only the speakers selected for a small area around the sweet spot's
centre, orange circle) or a VBAP pair in the source's direction can be switched on, with its crossover (default: the
aliasing frequency) and radius; at the chosen frequency the field and error views and the speaker marks show the band that
counts there.
`--hybrid FH R` of `tools/aliasing.py` prints the high band's aliasing frequency.

**Hybrid in a setup**: `"hybrid": {"freq": "auto", "radius": 0.25, "mode": "vbap"}` (any object, also `{}`, or `true`) tells the
engine that the setup can run the hybrid: it gets a second `tapmatrix~` for the high band (two rows per source, together with
the subwoofers' low band). The values are the defaults of the runtime message `hybrid <Hz> <radius> <mode 0|1>` (`freq` "auto" =
the prefilter's upper corner c / 2dx; `mode` "window" or "vbap"); the hybrid itself starts off: `hybrid on 1` switches it on.
Without the key the engine has no such matrix and ignores `hybrid on`. The configuration gets the lines `hybridcfg <Hz> <radius>
<mode>` and (2.5D) the horizontal positions of all array speakers (`vpos <x> <y>`). The VBAP mode finds its speaker pair at runtime from the speakers' angles around the sweet spot's centre
(the listening point, `ref` by default), so moving the sweet spot moves the phantom source's reference with it.

## Start positions of the virtual sources

Optional `"sources": [[x, y, z], ...]` (at most 8). Without, `wfs.setup` places 8 sources along x, spread over twice the width of the speakers
(at least 2 m), centred on the speakers, 0.5 m behind the array (on a line through the centre when the speakers enclose the area), at the height of `ref`.
After a `.json` setup is loaded (pdlua only), they go to `[r wfs-defsrc]` as `src <i> pos x y z`; where that receiver is wired to the system, the sources move there.
