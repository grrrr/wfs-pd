#!/usr/bin/env python3
"""WFS benchmark on a pdesp board (libpd on ESP32-P4, see http://<board>.local/api.html).

    python3 tests/bench_esp32.py pack                 write the project to build/esp32bench/wfsbench/
    python3 tests/bench_esp32.py upload <host>        upload it (flash writes: short audio dropouts!)
    python3 tests/bench_esp32.py run <host> [cfg...]  open each config, read the settled DSP load and RAM
    python3 tests/bench_esp32.py clean <host>         delete the project from the board

Configs: c<N>x<M> = static core (wfsgen core: N sources x M speakers, the hvcc-compatible patch),
m<N>x<M> = wfs.mcsystem~ (needs Pd >= 0.56 in libpd), empty = baseline.
Each patch feeds noise~ into the sources and spreads them around the array at 4 m.

The board's owner patch is replaced while this runs: note it first and reopen it afterwards
(no API reports the open patch). One HTTP request at a time, at most one per second.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import wfsgen  # noqa: E402
from pdpatch import Patch  # noqa: E402

OUT = os.path.join(ROOT, "build", "esp32bench")
PROJ = "wfsbench"
# small first; run() stops an engine at the first config above STOP_LOAD (the board guards at 95 %)
CFGS = [(1, 8), (2, 8), (4, 8), (2, 16), (8, 8), (4, 16), (2, 32), (4, 32), (8, 16)]
STOP_LOAD = 0.8
MAXDEL = 50  # ms: d0 13 ms + 4 m array + sources up to ~10 m (keeps the delay lines small)


def setup(M):
    S = wfsgen.build_setup({"name": f"bs{M}", "c": 343, "dim": "2.5D",
                            "arrays": [{"type": "circle", "n": M, "radius": 2.0}]})
    S["maxdelay"] = MAXDEL
    return S


def pos(i, N):
    a = math.radians(i * 360 / N)
    return -4 * math.sin(a), 4 * math.cos(a)


def bench_main(path, N, body):
    p = Patch()
    p.obj(10, 10, "declare -path ../lib -path ../scalable")
    lb = p.obj(10, 40, "loadbang")
    d = p.obj(10, 70, "del 100")
    p.connect(lb, 0, d, 0)
    body(p, d)
    p.save(path)


def pack():
    dst = os.path.join(OUT, PROJ)
    shutil.rmtree(dst, ignore_errors=True)
    shutil.copytree(os.path.join(ROOT, "lib"), os.path.join(dst, "lib"))
    shutil.copytree(os.path.join(ROOT, "scalable"), os.path.join(dst, "scalable"))
    os.makedirs(os.path.join(dst, "empty"))
    bench_main(os.path.join(dst, "empty", "main.pd"), 0, lambda p, d: None)
    for N, M in CFGS:
        S = setup(M)
        if True:
            # static core
            cd = os.path.join(dst, f"c{N}x{M}")
            os.makedirs(cd)
            wfsgen.write_conf_pd(S, os.path.join(cd, f"{S['name']}.conf.pd"))
            wfsgen.write_core(S, cd, N)
            os.remove(os.path.join(cd, f"{S['name']}.main.pd"))  # (adc~/dac~ mapping: not used here)

            def core(p, d, N=N, S=S):
                c = p.obj(10, 200, f"{S['name']}.core~ wfs")
                nz = p.obj(10, 130, "noise~")
                for i in range(N):
                    p.connect(nz, 0, c, i)
                m = p.msg(300, 100, ", ".join(f"{i} pos {x:.3f} {y:.3f} 0" for i, (x, y) in
                                              ((i, pos(i, N)) for i in range(N))))
                p.connect(d, 0, m, 0)
                p.connect(m, 0, c, N)
            bench_main(os.path.join(cd, "main.pd"), N, core)
            # multichannel engine
            md = os.path.join(dst, f"m{N}x{M}")
            os.makedirs(md)
            wfsgen.write_txt(S, os.path.join(md, "setup.wfs.txt"))

            def mc(p, d, N=N, M=M):
                s = p.obj(10, 200, f"wfs.mcsystem~ wfs {N} {M} {MAXDEL}")
                ld = p.msg(10, 100, "load setup.wfs.txt")
                p.connect(d, 0, ld, 0)
                p.connect(ld, 0, s, 0)
                d2 = p.obj(300, 100, "del 200")
                p.connect(d, 0, d2, 0)
                m = p.msg(300, 130, ", ".join(f"src {i} pos {x:.3f} {y:.3f} 0" for i, (x, y) in
                                              ((i, pos(i, N)) for i in range(N))))
                p.connect(d2, 0, m, 0)
                p.connect(m, 0, s, 0)
                nz = p.obj(600, 100, "noise~")
                for i in range(N):
                    p.connect(nz, 0, p.obj(600 + 90 * i, 150, f"wfs.in~ wfs {i}"), 0)
            bench_main(os.path.join(md, "main.pd"), N, mc)
    n = sum(len(f) for _, _, f in os.walk(dst))
    print(f"{dst}: {n} files")


def curl(*args):
    time.sleep(1.0)  # at most one request per second
    r = subprocess.run(["curl", "-s", "-m", "60"] + list(args), capture_output=True, text=True)
    return r.stdout


def upload(host):
    dst = os.path.join(OUT, PROJ)
    for d, _, files in os.walk(dst):
        for f in files:
            rel = os.path.relpath(os.path.join(d, f), OUT)
            out = curl("-T", os.path.join(d, f), "-w", "%{http_code}", f"http://{host}/api/patches/{rel}")
            print(rel, out.strip()[-3:])


def status(host):
    return json.loads(curl(f"http://{host}/api/status"))


def run(host, cfgs):
    cfgs = cfgs or ["empty"] + [f"{k}{N}x{M}" for k in "cm" for N, M in CFGS]
    res = {}
    stopped = set()
    for c in cfgs:
        if c[0] in stopped:
            continue
        code = curl("-X", "POST", "-o", "/dev/null", "-w", "%{http_code}", f"http://{host}/api/open?file={PROJ}/{c}/main.pd")
        if code.strip() != "200":
            print(f"{c}: open -> {code.strip()}")
            res[c] = {"open": code.strip()}
            continue
        time.sleep(8)  # load is smoothed: let it settle
        loads, s = [], None
        for _ in range(5):
            s = status(host)
            loads.append(s["load"])
        res[c] = {"load": sum(loads) / len(loads), "ram_kb": s["ram_kb"], "ram_min_kb": s["ram_min_kb"],
                  "guard": s["guard"], "cpu": s["cpu"]}
        print(f"{c:8s} load {res[c]['load'] * 100:6.1f} %   internal RAM free {s['ram_kb']} KB   guard {s['guard']['trips']} trips")
        if s["guard"]["active"]:
            print("   overload guard tripped (DSP off)")
        if c != "empty" and (s["guard"]["active"] or res[c]["load"] > STOP_LOAD):
            stopped.add(c[0])  # larger configs of this engine would only trip the guard
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, "results.json")
    old = json.load(open(path)) if os.path.exists(path) else {}
    old.update(res)
    with open(path, "w") as f:
        json.dump(old, f, indent=1)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "pack"
    if cmd == "pack":
        pack()
    elif cmd == "upload":
        upload(sys.argv[2])
    elif cmd == "run":
        run(sys.argv[2], sys.argv[3:])
    elif cmd == "clean":
        print(curl("-X", "DELETE", "-w", "%{http_code}", f"http://{sys.argv[2]}/api/patches/{PROJ}/"))
