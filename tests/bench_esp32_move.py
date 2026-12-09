#!/usr/bin/env python3
"""Board benchmark with MOVING sources: immediate updates (stagger 0) against the staggered scheduler (stagger K).

    python3 tests/bench_esp32_move.py pack                write the configs into build/esp32bench/wfsbench/ (next to bench_esp32.py's)
    python3 tests/bench_esp32_move.py upload <host>
    python3 tests/bench_esp32_move.py run <host> [rounds]
Configs v<N>x<M>s<K>: N sources on a circle of 4 m, each position message every 50 ms (the per-source ratelimit
of 100 ms applies), M speakers, stagger K (0 = off).  Same board rules as bench_esp32.py (see there).
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bench_esp32 as B  # noqa: E402
import wfsgen  # noqa: E402

CONF = [(8, 16, 0), (8, 16, 1), (4, 32, 0), (4, 32, 1)]


def pack():
    B.pack()
    dst = os.path.join(B.OUT, B.PROJ)
    for N, M, K in CONF:
        md = os.path.join(dst, f"v{N}x{M}s{K}")
        os.makedirs(md, exist_ok=True)
        wfsgen.write_txt(B.setup(M), os.path.join(md, "setup.wfs.txt"))

        def body(p, d, N=N, M=M, K=K):
            s = p.obj(10, 200, f"wfs.mcsystem~ wfs {N} {M} {B.MAXDEL}")
            ld = p.msg(10, 100, "load setup.wfs.txt")
            p.connect(d, 0, ld, 0)
            p.connect(ld, 0, s, 0)
            d2 = p.obj(300, 100, "del 300")
            p.connect(d, 0, d2, 0)
            sg = p.msg(300, 130, f"stagger {K}")
            p.connect(d2, 0, sg, 0)
            p.connect(sg, 0, s, 0)
            nz = p.obj(600, 100, "noise~")
            for i in range(N):
                p.connect(nz, 0, p.obj(600 + 90 * i, 150, f"wfs.in~ wfs {i}"), 0)
            d3 = p.obj(300, 170, "del 500")
            p.connect(d, 0, d3, 0)
            mt = p.obj(300, 200, "metro 50")
            p.connect(d3, 0, mt, 0)
            f = p.obj(300, 230, "f")
            pl = p.obj(340, 230, "+ 1")
            p.connect(mt, 0, f, 0)
            p.connect(f, 0, pl, 0)
            p.connect(pl, 0, f, 1)
            for i in range(N):
                e = p.obj(300, 270, f"expr 4*sin($f1*0.0314+{i}*6.2832/{N}) ; 4*cos($f1*0.0314+{i}*6.2832/{N})")
                pk = p.obj(300, 300, "pack f f 0")
                lp = p.obj(300, 330, f"list prepend src {i} pos")
                lt = p.obj(300, 360, "list trim")
                p.connect(f, 0, e, 0)
                p.connect(e, 0, pk, 0)
                p.connect(e, 1, pk, 1)
                p.connect(pk, 0, lp, 0)
                p.connect(lp, 0, lt, 0)
                p.connect(lt, 0, s, 0)
        B.bench_main(os.path.join(md, "main.pd"), N, body)
    print("ok")


def run(host, rounds):
    res = {}
    for r in range(rounds):
        for N, M, K in CONF:
            c = f"v{N}x{M}s{K}"
            code = B.curl("-X", "POST", "-o", "/dev/null", "-w", "%{http_code}", f"http://{host}/api/open?file={B.PROJ}/{c}/main.pd")
            if code.strip() != "200":
                print(c, "open", code)
                continue
            B.time.sleep(10)
            loads, s = [], None
            for _ in range(8):
                s = B.status(host)
                loads.append(s["load"])
            res.setdefault(c, []).append(loads)
            print(f"round {r} {c:10s} load {100 * sum(loads) / len(loads):5.1f} % (min {100 * min(loads):.1f} max {100 * max(loads):.1f})  guard trips {s['guard']['trips']}", flush=True)
    json.dump(res, open(os.path.join(B.OUT, "results_move.json"), "w"), indent=1)


def peak(host, rounds, secs=20):
    """Block peaks (firmware with /api/status pd_peak): per config clear the counters, run secs, read the peak
    of Pd's time per 1.333 ms cycle (5 s windows: the highest window seen) and the cycles over 2 ms / 8 ms."""
    res = {}
    for r in range(rounds):
        for N, M, K in CONF:
            c = f"v{N}x{M}s{K}"
            code = B.curl("-X", "POST", "-o", "/dev/null", "-w", "%{http_code}", f"http://{host}/api/open?file={B.PROJ}/{c}/main.pd")
            if code.strip() != "200":
                print(c, "open", code)
                continue
            B.time.sleep(8)
            B.curl("-X", "POST", "-o", "/dev/null", f"http://{host}/api/status/clear")
            B.time.sleep(1)
            pk, loads, t0 = [], [], B.time.time()
            while B.time.time() - t0 < secs:
                s = B.status(host)
                pk.append(s["pd_peak"]["us"])
                loads.append(s["load"])
                B.time.sleep(1.1)
            s = B.status(host)
            q = s["pd_peak"]
            res.setdefault(c, []).append(dict(peak_us=max(pk), over2ms=q["over2ms"], over8ms=q["over8ms"], load=sum(loads) / len(loads)))
            print(f"round {r} {c:10s} load {100 * sum(loads) / len(loads):5.1f} %  peak {max(pk)} us (budget 1333)  >2ms {q['over2ms']}  >8ms {q['over8ms']}  guard trips {s['guard']['trips']}", flush=True)
    json.dump(res, open(os.path.join(B.OUT, "results_peak.json"), "w"), indent=1)


ONE = [(M, mv) for M in (16, 32, 64) for mv in (0, 1)]  # one source, M speakers, moving once per second (1) or still (0)


def pack1():
    """Cost of ONE source update: one source, one position message per second (mv=1) against a still source (mv=0).
    The peak difference of Pd's cycle time is the cost of a single wfs.calc + hold run.  Run `pack` first (it
    wipes the directory), then `pack1`."""
    dst = os.path.join(B.OUT, B.PROJ)
    for M, mv in ONE:
        md = os.path.join(dst, f"o{M}m{mv}")
        os.makedirs(md, exist_ok=True)
        wfsgen.write_txt(B.setup(M), os.path.join(md, "setup.wfs.txt"))

        def body(p, d, M=M, mv=mv):
            s = p.obj(10, 200, f"wfs.mcsystem~ wfs 1 {M} {B.MAXDEL}")
            ld = p.msg(10, 100, "load setup.wfs.txt")
            p.connect(d, 0, ld, 0)
            p.connect(ld, 0, s, 0)
            d2 = p.obj(300, 100, "del 300")
            p.connect(d, 0, d2, 0)
            sg = p.msg(300, 130, "stagger 0")
            p.connect(d2, 0, sg, 0)
            p.connect(sg, 0, s, 0)
            nz = p.obj(600, 100, "noise~")
            p.connect(nz, 0, p.obj(600, 150, "wfs.in~ wfs 0"), 0)
            if mv:
                d3 = p.obj(300, 170, "del 500")
                p.connect(d, 0, d3, 0)
                mt = p.obj(300, 200, "metro 1000")
                p.connect(d3, 0, mt, 0)
                f = p.obj(300, 230, "f")
                pl = p.obj(340, 230, "+ 1")
                p.connect(mt, 0, f, 0)
                p.connect(f, 0, pl, 0)
                p.connect(pl, 0, f, 1)
                e = p.obj(300, 270, "expr 4*sin($f1*0.5) ; 4*cos($f1*0.5)")
                pk = p.obj(300, 300, "pack f f 0")
                lp = p.obj(300, 330, "list prepend src 0 pos")
                lt = p.obj(300, 360, "list trim")
                p.connect(f, 0, e, 0)
                p.connect(e, 0, pk, 0)
                p.connect(e, 1, pk, 1)
                p.connect(pk, 0, lp, 0)
                p.connect(lp, 0, lt, 0)
                p.connect(lt, 0, s, 0)
        B.bench_main(os.path.join(md, "main.pd"), 1, body)
    print("ok")


def peak1(host, rounds, secs=20):
    res = {}
    for r in range(rounds):
        for M, mv in ONE:
            c = f"o{M}m{mv}"
            code = B.curl("-X", "POST", "-o", "/dev/null", "-w", "%{http_code}", f"http://{host}/api/open?file={B.PROJ}/{c}/main.pd")
            if code.strip() != "200":
                print(c, "open", code)
                continue
            B.time.sleep(8)
            B.curl("-X", "POST", "-o", "/dev/null", f"http://{host}/api/status/clear")
            B.time.sleep(1)
            pk, loads, t0 = [], [], B.time.time()
            while B.time.time() - t0 < secs:
                s = B.status(host)
                pk.append(s["pd_peak"]["us"])
                loads.append(s["load"])
                B.time.sleep(1.1)
            q = B.status(host)["pd_peak"]
            res.setdefault(c, []).append(dict(peak_us=max(pk), median_peak=sorted(pk)[len(pk) // 2], over2ms=q["over2ms"], load=sum(loads) / len(loads)))
            print(f"round {r} {c:8s} load {100 * sum(loads) / len(loads):5.1f} %  peak max {max(pk)} med {sorted(pk)[len(pk) // 2]} us  >2ms {q['over2ms']}", flush=True)
    json.dump(res, open(os.path.join(B.OUT, "results_peak1.json"), "w"), indent=1)


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "pack":
        pack()
    elif cmd == "upload":
        B.upload(sys.argv[2])
    elif cmd == "pack1":
        pack1()
    elif cmd == "peak1":
        peak1(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 2)
    elif cmd == "peak":
        peak(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 2)
    elif cmd == "run":
        run(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 2)
