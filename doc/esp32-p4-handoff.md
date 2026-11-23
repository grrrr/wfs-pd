# Handoff: WFS (Pd) on the ESP32-P4 pdesp board

> **Partly outdated (2026-11-23).** The static core (`c<N>x<M>`), `wfs.tap~` and `wfs.dread~` are removed;
> `tests/bench_esp32.py` now packs only `wfs.mcsystem~` configs (plus the `tapmatrix~` fallback). The
> native loop engine suggested below exists as the q15/PIE engine of `tapmatrix~`. The firmware findings
> (internal RAM, crash on load) still apply.


Status 2026-11-21. Board: `esp32-pond-flax.local` (Waveshare P4-NANO rev1, ESP32-P4 v1.x, 360 MHz,
32 MB PSRAM, libpd via pdesp firmware "version 1"). WFS repo: this repository (commit 9d61451 and later).

## Goal

Measure CPU load and memory of the WFS engine on the P4 for small configurations (1–8 sources ×
8–32 speakers) and calibrate the P4 factor in [performance.md](performance.md) (currently an estimate:
k ≈ 50–70 × M1 Pro, limit ≈ 32 taps).

## What exists

* `tests/bench_esp32.py`: `pack` writes `build/esp32bench/wfsbench/` (configs `c<N>x<M>` = static
  core, `m<N>x<M>` = `wfs.mcsystem~`, `empty`; maxdelay 50 ms), `upload <host>`, `run <host> [cfg…]`
  (opens each, waits 8 s, averages `load` from `/api/status`, stops an engine above 80 %),
  `clean <host>`.
* Probe patches (on the board under `wfsbench/probe/`, locally in `build/esp32bench/wfsbench/probe/`):
  single abstractions (`cfg`, `pfs`, `pf`, `dread`, `src`, `tap`) and reference patches (`plus10`,
  `expr1`, `expr10`, `long` = a 1000-atom list).
* Helper scripts (scratchpad, not in the repo): a stdlib WebSocket reader for `/ws` and a probe
  script (open, log, compare uptime from `cycles / 750` to detect reboots).

## Findings

| patch | result | internal RAM free before → after |
| --- | --- | --- |
| `empty` (declare only) | ok, DSP load 15.6 % (firmware + AES67) | 97 KB |
| `c1x8` (1 source × 8 speakers, static core) | **board reboots** ~2 s after `/api/open`, twice; no Pd message before | – |
| `wfs.config wfs 8 1` | ok, first time; later rejected "too big" | 97 → 65 KB |
| `wfs.pfsection 0` (one biquad section, ~6 exprs) | ok | 97 → 71 KB |
| `wfs.prefilter~` (4 sections) | rejected: "patch too big: not enough internal RAM" | |
| `delwrite~` + `wfs.dread~` | ok, load 25 % | 82 KB |
| `wfs.tap~` (one tap) | rejected: not enough internal RAM | |
| `wfs.src~` | rejected: not enough internal RAM | |
| 10 × `[+ i]` | ok | ≈ 59 KB (no change worth noting) |
| 1 × `expr` | ok | ≈ 61 KB |
| 10 × `expr` | ok | ≈ 51 KB → **≈ 1 KB internal RAM per expr** |
| 1000-atom message → `[list length]` | ok, no crash (long lists are not the problem) | |

1. **Pd object memory goes to internal RAM**, although the firmware docs say Pd's heap is in PSRAM
   (`CONFIG_SPIRAM_USE_MALLOC`). Probably ESP-IDF's `CONFIG_SPIRAM_MALLOC_ALWAYSINTERNAL` (default
   16 KB): allocations below the threshold are served from internal RAM, and Pd's allocations are
   almost all small. *Not verified* — check the sdkconfig.
2. **Internal RAM is not fully returned when a patch is closed**: free internal RAM fell from 97 to
   ~60 KB over ~12 open/close cycles (leak or fragmentation). `wfs.config` fit the first time and was
   rejected later.
3. **A patch that exhausts internal RAM during loading crashes the board** instead of being rejected
   with "patch too big". The check apparently runs after loading; a `malloc` failure (or a stack/DMA
   allocation) during load is fatal.
4. Pd's messages from the crash are not visible on `/ws` (the board dies first). The serial console
   would show the panic, but opening it resets the board (CH34x).

## Suggested next steps

Firmware (pdesp):

* Check `CONFIG_SPIRAM_MALLOC_ALWAYSINTERNAL` and `CONFIG_SPIRAM_MALLOC_RESERVE_INTERNAL`; route Pd's
  `getbytes`/`resizebytes` to PSRAM (e.g. `heap_caps_malloc(MALLOC_CAP_SPIRAM)`), keeping only DSP
  signal vectors internal (already handled by `pd_esp_dsp_*`).
* Guard the loader: check free internal RAM during object creation (or install a `malloc` failure
  hook) and abort the load cleanly.
* Look for the internal RAM that is not freed after `/sys/close` / opening another patch.
* Get the panic backtrace of `c1x8` once (serial monitor, accepting the reset).

WFS side (this repo), once patches load:

* `python3 tests/bench_esp32.py pack && … upload <host> && … run <host>`; results go to
  `build/esp32bench/results.json`; put them into doc/performance.md (platform table, k_platform).
* The libpd version in the firmware matters: without the float-interpolation fix
  (grrrr/pure-data `fix/float_interpolation`), `delread4~` uses emulated `double` on the P4.
* If Pd remains too heavy (≈ 1 KB RAM and ~10 µs control time per expr, 7 exprs per tap), the P4 needs
  a native loop engine (roadmap item 12: fixed-point with PIE SIMD).

## Board state left behind

* Project `wfsbench/` (including `probe/`) is still on the board: `python3 tests/bench_esp32.py clean
  esp32-pond-flax.local` removes it (a flash write: short dropouts).
* The last opened patch is `wfsbench/probe/long.pd`. The owner's previous patch is unknown (no API
  reports it); a reboot loads the boot patch.
* Routing, AES67 subscriptions and NVS were not touched; no firmware was flashed.

## Board rules (from http://esp32-pond-flax.local/api.html)

One HTTP request at a time, at most one per second; never reflash the storage partition; ask before
flashing firmware or changing routing; flash writes (uploads) cause short audio dropouts.
