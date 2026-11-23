#!/usr/bin/env python3
"""CPU time and memory over a grid of source and speaker counts, for all engines:
wfs.mcsystem~ (multichannel), wfs.system~ (classic), and the hvcc-compiled core (native C++).

    venv/bin/python tests/bench_scaling.py gen        hvcc: generate C code (needs hvcc, runs on the host)
    tests/docker/run.sh python3 tests/bench_scaling.py run [seconds]          (PDPATCH=fix: without the float fix)
    tests/docker/run.sh python3 tests/bench_scaling.py mixed [seconds]   (standard: toggle;
                                       env BENCH_M, BENCH_N, BENCH_ENGINES, BENCH_MODES, PD_TAG; needs only python3 + Pd)

Speakers sit on a circle (r = 2 m); sources are spread around it at 4 m (static) or rotate once
per 10 s, updated every 20 ms (moving). Reports CPU seconds per second of audio (user + sys, after
subtracting an empty run) and peak RSS above the empty run; results go to build/test/bench-scaling/results.json.
"""

from __future__ import annotations

import glob
import json
import os
import resource
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wfsgen  # noqa: E402
from pdpatch import Patch  # noqa: E402

SR = 48000
NSRC = (4, 8, 16)
NSPK = (8, 16, 32)
OUT = os.path.join(ROOT, "build", "test", "bench-scaling")
HVCC = os.environ.get("HVCC") or os.path.join(ROOT, "venv", "bin", "hvcc")


def setup(M):
    return wfsgen.build_setup({"name": f"bs{M}", "c": 343, "dim": "2.5D",
                               "arrays": [{"type": "circle", "n": M, "radius": 2.0}]})


def measure(cmd):
    """-> (cpu seconds, peak rss in kB) of a child process (run via a fresh python so that
    RUSAGE_CHILDREN only sees this one)."""
    code = ("import resource,subprocess,sys,time;t=time.time();subprocess.run(sys.argv[1:],check=True,capture_output=True);"
            "w=time.time()-t;r=resource.getrusage(resource.RUSAGE_CHILDREN);print(r.ru_utime+r.ru_stime,r.ru_maxrss,w)")
    r = subprocess.run([sys.executable, "-c", code] + cmd, check=True, capture_output=True, text=True)
    t, m, w = r.stdout.split()
    measure.wall = float(w)  # wall-clock time of the last run (multi-process engines: the elapsed time counts)
    return float(t), int(m)


def measure_procs(cmd):
    """Linux: -> {pid: cpu seconds} of the process and all its descendants (polled from /proc until it
    exits; [pd~] sub-processes are separate processes, each on its own core)."""
    import time
    tck = os.sysconf("SC_CLK_TCK")
    pr = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    seen = {}

    def scan():
        kids = {pr.pid}
        stats = {}
        for d in os.listdir("/proc"):
            if d.isdigit():
                try:
                    with open(f"/proc/{d}/stat") as f:
                        w = f.read().rsplit(")", 1)[1].split()
                    stats[int(d)] = (int(w[1]), (int(w[11]) + int(w[12])) / tck)  # ppid, utime+stime
                except OSError:
                    pass
        grow = True
        while grow:
            grow = False
            for pid, (pp, _) in stats.items():
                if pp in kids and pid not in kids:
                    kids.add(pid)
                    grow = True
        for pid in kids:
            if pid in stats:
                seen[pid] = max(seen.get(pid, 0), stats[pid][1])
    while pr.poll() is None:
        scan()
        time.sleep(0.05)
    return seen


def pd_patch(engine, S, N, T, moving, cfg, path):
    p = Patch()
    lb = p.obj(0, 0, "loadbang")
    q = p.obj(0, 0, f"del {T * 1000:g}")
    p.connect(lb, 0, q, 0)
    p.connect(q, 0, p.msg(0, 0, "; pd quit"), 0)
    if not engine:
        p.connect(lb, 0, p.msg(0, 0, "; pd dsp 1"), 0)
        p.save(path)
        return
    extra = os.environ.get("BENCH_EXTRA", "") if engine == "wfs.pdsystem~" else ""  # e.g. "4" processes
    sysm = p.obj(0, 0, f"{engine} wfs {N} {len(S['spk'])} {S['maxdelay']} {extra}".strip())
    ld = p.msg(0, 0, f"load {cfg}")
    p.connect(lb, 0, ld, 0)
    p.connect(ld, 0, sysm, 0)
    d1 = p.obj(0, 0, "del 1")
    p.connect(lb, 0, d1, 0)
    pos = ", ".join(f"src {i} aed {i * 360 / N:g} 0 4" for i in range(N))
    mp = p.msg(0, 0, pos + ", ; pd dsp 1")
    p.connect(d1, 0, mp, 0)
    p.connect(mp, 0, sysm, 0)
    # moving: False/0 = static, True = all, k = the first k sources move,
    # "toggle" = every 2 s the even and the odd sources swap between moving and static
    k = N if moving is True else (moving if isinstance(moving, int) else N)
    if moving:  # every 20 ms a moving source steps by 0.72 degrees (one turn per 10 s)
        mt = p.obj(0, 0, "metro 20")
        p.connect(d1, 0, mt, 0)
        f = p.obj(0, 0, "f")
        pl = p.obj(0, 0, "+ 0.72")
        p.connect(mt, 0, f, 0)
        p.connect(f, 0, pl, 0)
        p.connect(pl, 0, f, 1)
        if moving == "toggle":
            tm = p.obj(0, 0, "metro 2000")
            p.connect(d1, 0, tm, 0)
            tf = p.obj(0, 0, "f")
            tn = p.obj(0, 0, "== 0")
            p.connect(tm, 0, tf, 0)
            p.connect(tf, 0, tn, 0)
            p.connect(tn, 0, tf, 1)
            inv = p.obj(0, 0, "== 0")
            p.connect(tn, 0, inv, 0)
        for i in range(k):
            off = p.obj(0, 0, f"+ {i * 360 / N:g}")
            p.connect(f, 0, off, 0)
            m = p.msg(0, 0, f"src {i} aed $1 0 4")
            if moving == "toggle":
                sp = p.obj(0, 0, "spigot")
                p.connect(off, 0, sp, 0)
                p.connect(tn if i % 2 == 0 else inv, 0, sp, 1)
                p.connect(sp, 0, m, 0)
            else:
                p.connect(off, 0, m, 0)
            p.connect(m, 0, sysm, 0)
    nz = p.obj(0, 0, "noise~")
    for i in range(N):
        p.connect(nz, 0, p.obj(0, 0, f"wfs.in~ wfs {i}"), 0)
    p.save(path)


def run_pd(path, PD):
    return measure([PD, "-nogui", "-noaudio", "-batch", "-r", str(SR), "-path", os.path.join(ROOT, "lib"),
                    "-path", os.environ.get("WFS_SCALABLE") or os.path.join(ROOT, "scalable"), path])


TAG = os.environ.get("HV_TAG", "")  # e.g. "fork": a second hvcc version side by side


def hv_dir(N, M):
    return os.path.join(OUT, f"hv{TAG}-{N}x{M}")


def hv_measure(N, M, T, noise):
    """-> [cpu s per s, peak rss kB of a short run (no input file), code size in bytes] or None."""
    hv = hv_dir(N, M)
    srcs = glob.glob(os.path.join(hv, "hv", "c", "*.c")) + glob.glob(os.path.join(hv, "hv", "c", "*.cpp"))
    if not srcs:
        return None
    exe = os.path.join(hv, "hvhost")
    deps = srcs + [os.path.join(ROOT, "tests", "hvhost.cpp")]
    if not os.path.exists(exe) or os.path.getmtime(exe) < max(map(os.path.getmtime, deps)):  # (16 x 32: ~30 min)
        subprocess.run(["c++", "-O3", "-std=c++14", "-w", "-I", os.path.join(hv, "hv", "c"), "-o", exe,
                        os.path.join(ROOT, "tests", "hvhost.cpp")] + srcs, check=True)
    par = [f"src{i}_{k}={v}" for i in range(N) for k, v in zip("xy", wfsgen_pos(i, N))]
    e2 = measure([exe, "/dev/null", "0.1", "1"] + par)  # startup + harness
    ctx = subprocess.run([exe, "/dev/null", "0.1", "1"] + par, check=True, capture_output=True, text=True).stderr
    ctxb = int(ctx.split("context bytes")[1].split()[0])
    pool = 1  # smallest message pool (kB) that survives the initial positioning
    while subprocess.run([exe, "/dev/null", "0.1", "1"] + par, capture_output=True,
                         env=dict(os.environ, HV_POOL_KB=str(pool))).returncode:
        pool *= 2
    t = min(measure([exe, "/dev/null", str(T), "1", f"in={noise}"] + par)[0] for _ in range(2))
    sz = subprocess.run(["size", exe], check=True, capture_output=True, text=True).stdout.split("\n")[1].split()
    return [(t - e2[0]) / T, e2[1], int(sz[0]) + int(sz[1]), ctxb, pool]  # rss kB, text+data, context, pool kB


def hvrun(T):
    """measure only the hvcc build (HV_TAG) and merge it into results.json"""
    res = load_results()
    only = os.environ.get("BENCH_CFG", "").split()
    noise = os.path.join(OUT, "noise.f32")
    for row in res["rows"]:
        if only and f"{row['nsrc']}x{row['nspk']}" not in only:
            continue
        v = hv_measure(row["nsrc"], row["nspk"], T, noise)
        if v:
            row[f"hvcc{' ' + TAG if TAG else ''}"] = v
            save_results(res)
            print(f"{row['nsrc']:3d} x {row['nspk']:3d}: hvcc{TAG} {v[0] * 100:6.2f} %  {v[1] / 1024:6.1f} MB  code {v[2] / 1024:.0f} kB")


def gen():
    for M in NSPK:
        S = setup(M)
        for N in NSRC:
            out = hv_dir(N, M)
            os.makedirs(out, exist_ok=True)
            wfsgen.write_conf_pd(S, os.path.join(out, f"{S['name']}.conf.pd"))
            wfsgen.write_core(S, out, N)
            subprocess.run([HVCC, f"{S['name']}.main.pd", "-o", "hv", "-n", "wfs", "-p", os.path.join(ROOT, "lib"), "."],
                           cwd=out, check=True, capture_output=True)
            print(f"hvcc {N} x {M}: ok")


def load_results():
    path = os.path.join(OUT, "results.json")
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return {"rows": []}


def save_results(res):
    with open(os.path.join(OUT, "results.json"), "w") as f:
        json.dump(res, f, indent=1)


def get_row(res, N, M, S):
    for r in res["rows"]:
        if (r["nsrc"], r["nspk"]) == (N, M):
            return r
    r = {"nsrc": N, "nspk": M, "maxdelay": S["maxdelay"]}
    res["rows"].append(r)
    return r


def run(T):
    """Pd engines; keys get the suffix PD_TAG (e.g. 0.56-5); BENCH_CFG="4x8 16x32" restricts the grid.
    Results are merged into results.json."""
    PD = os.environ.get("PD", "pd")
    tag = os.environ.get("PD_TAG", "")
    only = os.environ.get("BENCH_CFG", "").split()
    os.makedirs(OUT, exist_ok=True)
    empty = os.path.join(OUT, "empty.pd")
    pd_patch(None, None, 0, T, False, None, empty)
    e_t, e_m = min(run_pd(empty, PD) for _ in range(2))
    noise = os.path.join(OUT, "noise.f32")
    import numpy as np
    (0.1 * np.random.default_rng(1).standard_normal(int(T * SR))).astype("<f4").tofile(noise)
    res = load_results()
    res["seconds"] = T
    res[f"empty_pd {tag}".strip()] = [e_t, e_m]
    print(f"{PD} {tag}, {T:g} s per run; empty Pd: {e_t:.2f} s, {e_m} kB")
    for M in NSPK:
        S = setup(M)
        cfg = os.path.join(OUT, f"bs{M}.wfs.txt")
        wfsgen.write_txt(S, cfg)
        for N in NSRC:
            if only and f"{N}x{M}" not in only:
                continue
            row = get_row(res, N, M, S)
            for eng in ("wfs.mcsystem~", "wfs.system~"):
                for moving in (False, True):
                    pth = os.path.join(OUT, f"b-{eng.split('.')[1].rstrip('~')}-{N}x{M}{'m' if moving else ''}.pd")
                    pd_patch(eng, S, N, T, moving, cfg, pth)
                    t, m = min(run_pd(pth, PD) for _ in range(2))
                    row[f"{eng}{' moving' if moving else ''} {tag}".strip()] = [(t - e_t) / T, m - e_m]
            save_results(res)
            print(f"{N:3d} x {M:3d}: " + "  ".join(f"{k} {v[0] * 100:6.2f} %" for k, v in row.items()
                                                   if isinstance(v, list) and k.endswith(tag)), flush=True)


def mixed(T):
    """M speakers (BENCH_M, default 32), N sources (BENCH_N, default "4 8 12 16 24 32"), the engines in
    BENCH_ENGINES (default wfs.mcsystem~), the source modes in BENCH_MODES (default "toggle", the standard
    scenario: every 2 s the even and the odd sources swap between moving and static, so half of them move;
    also "static", "half" = the first N/2 move, "moving" = all move).
    Results -> results-mixed.json (merged; keys "<engine> <mode> <PD_TAG>")."""
    PD = os.environ.get("PD", "pd")
    tag = os.environ.get("PD_TAG", "")
    M = int(os.environ.get("BENCH_M", "32"))
    Ns = [int(n) for n in os.environ.get("BENCH_N", "4 8 12 16 24 32").split()]
    engines = os.environ.get("BENCH_ENGINES", "wfs.mcsystem~").split()
    allmodes = {"static": False, "half": None, "moving": True, "toggle": "toggle"}
    modes = os.environ.get("BENCH_MODES", "toggle").split()  # the standard scenario; "toggle static half moving" for all
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, "results-mixed.json")
    res = json.load(open(path)) if os.path.exists(path) else {"rows": []}
    empty = os.path.join(OUT, "empty.pd")
    pd_patch(None, None, 0, T, False, None, empty)
    e_t, e_m = min(run_pd(empty, PD) for _ in range(2))
    e_w = measure.wall
    S = setup(M)
    cfg = os.path.join(OUT, f"bs{M}.wfs.txt")
    wfsgen.write_txt(S, cfg)
    print(f"{PD} {tag}, {M} speakers, {T:g} s per run; empty Pd: {e_t:.2f} s", flush=True)
    for N in Ns:
        row = get_row(res, N, M, S)
        for eng in engines:
            for mode in modes:
                mv = N // 2 if mode == "half" else allmodes[mode]
                pth = os.path.join(OUT, f"x-{eng.split('.')[1].rstrip('~')}-{N}x{M}-{mode}.pd")
                pd_patch(eng, S, N, T, mv, cfg, pth)
                runs = []
                for _ in range(2):
                    t, m = run_pd(pth, PD)
                    runs.append((t, m, measure.wall))
                t, m, w = min(runs)
                # [cpu (all processes) per second, rss, wall-clock per second, busiest process per second]
                if os.path.isdir("/proc") and eng == "wfs.pdsystem~":
                    per = measure_procs([PD, "-nogui", "-noaudio", "-batch", "-r", str(SR), "-path", os.path.join(ROOT, "lib"),
                                         "-path", os.path.join(ROOT, "scalable"), pth])
                    t = sum(per.values()) + e_t
                    busiest = max(per.values()) / T
                else:
                    busiest = (t - e_t) / T
                row[f"{eng} {mode} {tag}".strip()] = [(t - e_t) / T, m - e_m, (w - e_w) / T, busiest]
            with open(path, "w") as f:
                json.dump(res, f, indent=1)
            print(f"{N:3d} x {M}: {eng} " + "  ".join(
                f"{md} cpu {row[f'{eng} {md} {tag}'.strip()][0] * 100:5.1f} % wall {row[f'{eng} {md} {tag}'.strip()][2] * 100:5.1f} % "
                f"busiest process {row[f'{eng} {md} {tag}'.strip()][3] * 100:5.1f} %"
                for md in modes), flush=True)


def wfsgen_pos(i, N):
    import math
    a = math.radians(i * 360 / N)
    return (-4 * math.sin(a), 4 * math.cos(a))


if __name__ == "__main__":
    if sys.argv[1:2] == ["gen"]:
        gen()
    elif sys.argv[1:2] == ["mixed"]:
        mixed(float(sys.argv[2]) if len(sys.argv) > 2 else 30.0)
    elif sys.argv[1:2] == ["hvrun"]:
        hvrun(float(sys.argv[2]) if len(sys.argv) > 2 else 30.0)
    else:
        run(float(sys.argv[2]) if len(sys.argv) > 2 else 30.0)
