#!/usr/bin/env python3
"""The [untilloop] external against its abstraction lib/untilloop.pd.

    python3 untiltest.py     (PD=/path/to/pd, PDINCLUDE=dir of m_pd.h; in the Docker image: tests/docker/run.sh python3 ...)

Builds the external into a temporary folder, copies the abstraction there as untilloop-abs.pd (both load at once) and runs
one Pd batch (-nogui) with bang, float, the right inlet, N = 0 and N < 0 on both; the printed indices must be the expected
ones and the same."""
import glob, os, platform, shutil, subprocess, sys, tempfile

here = os.path.dirname(os.path.abspath(__file__))
EXT = os.path.join(here, "..")
LIB = os.path.join(here, "..", "..", "..", "lib")
PD = os.environ.get("PD") or (sorted(glob.glob("/Applications/Pd-0.5*.app/Contents/Resources/bin/pd")) or ["pd"])[-1]
# (message, expected indices); both objects are created as [untilloop 3]; "R n" goes to the right inlet
CASES = [("bang", [0, 1, 2]), ("5", [0, 1, 2, 3, 4]), ("bang", [0, 1, 2, 3, 4]), ("R 2", []), ("bang", [0, 1]),
         ("0", []), ("-2", []), ("R 4", []), ("bang", [0, 1, 2, 3])]


def include_dir():
    for d in (os.environ.get("PDINCLUDE"), os.path.join(os.path.dirname(PD), "..", "src"),
              os.path.join(os.path.dirname(PD), "..", "include", "pd"), "/usr/local/include/pd", "/usr/include/pd"):
        if d and os.path.exists(os.path.join(d, "m_pd.h")):
            return d
    sys.exit("m_pd.h not found (set PDINCLUDE)")


def build(tmp):
    if platform.system() == "Darwin":
        cmd = ["cc", "-O2", "-bundle", "-undefined", "dynamic_lookup", "-o", os.path.join(tmp, "untilloop.pd_darwin")]
    else:
        cmd = ["cc", "-O2", "-shared", "-fPIC", "-o", os.path.join(tmp, "untilloop.pd_linux")]
    subprocess.run(cmd + ["-I", include_dir(), os.path.join(EXT, "untilloop.c")], check=True)
    shutil.copy(os.path.join(LIB, "untilloop.pd"), os.path.join(tmp, "untilloop-abs.pd"))


def main():
    with tempfile.TemporaryDirectory() as tmp:
        build(tmp)
        parts = []
        for i, (c, _) in enumerate(CASES):
            parts.append(f"mark {i}")
            parts.append("toR " + c[2:] if c.startswith("R ") else f"toL {c}")
        msg = "\\; " + " \\; ".join(parts)
        lines = ["#N canvas 0 0 600 400 12;",
                 "#X obj 10 10 loadbang;",                                                  # 0
                 f"#X msg 10 40 {msg};",                                                    # 1
                 "#X obj 10 80 r toL;", "#X obj 100 80 r toR;", "#X obj 200 80 r mark;",    # 2 3 4
                 "#X obj 10 120 untilloop 3;", "#X obj 300 120 untilloop-abs 3;",           # 5 6
                 "#X obj 10 160 print EXT;", "#X obj 300 160 print ABS;",                   # 7 8
                 "#X msg 400 40 \\; pd quit;",                                              # 9
                 "#X obj 400 10 del 500;",                                                  # 10
                 "#X connect 0 0 1 0;", "#X connect 0 0 10 0;", "#X connect 10 0 9 0;",
                 "#X connect 2 0 5 0;", "#X connect 2 0 6 0;", "#X connect 3 0 5 1;", "#X connect 3 0 6 1;",
                 "#X connect 4 0 7 0;", "#X connect 4 0 8 0;", "#X connect 5 0 7 0;", "#X connect 6 0 8 0;"]
        pf = os.path.join(tmp, "t.pd")
        open(pf, "w").write("\n".join(lines) + "\n")
        r = subprocess.run([PD, "-nogui", "-noaudio", "-stderr", "-path", tmp, pf], capture_output=True, text=True, timeout=60)
        out = r.stdout + r.stderr
    got = {"EXT": [], "ABS": []}
    for ln in out.splitlines():
        for k in got:
            if ln.startswith(k + ": "):
                got[k].append(ln[len(k) + 2:].strip())
    want = []
    for i, (_, idx) in enumerate(CASES):
        want += [str(i)] + [str(j) for j in idx]
    ok = "couldn't create" not in out
    if not ok:
        print("FAIL: object not created:\n" + out)
    for k in got:
        if got[k] != want:
            ok = False
            print(f"FAIL {k}: got {got[k]}\n          want {want}")
    print("untiltest:", "ok" if ok else "FAILED", f"({len(want)} lines each)")
    sys.exit(0 if ok else 1)


main()
