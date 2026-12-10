"""Common part of the external-against-abstraction tests (ext/*/tests/*test.py): build one external into a temporary folder
next to a copy of its abstraction (lib/<name>.pd as <name>-abs.pd), write a Pd batch patch with the external (source 0) and the
abstraction (source 1) side by side, run it and compare the dumped values.

    python3 ext/<name>/tests/<name>test.py     (PD=/path/to/pd, PDINCLUDE=dir of m_pd.h; Docker: tests/docker/run.sh python3 ...)"""
import glob, os, platform, shutil, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "lib")
PD = os.environ.get("PD") or (sorted(glob.glob("/Applications/Pd-0.5*.app/Contents/Resources/bin/pd")) or ["pd"])[-1]
NS = "t"


def include_dir():
    for d in (os.environ.get("PDINCLUDE"), os.path.join(os.path.dirname(PD), "..", "src"),
              os.path.join(os.path.dirname(PD), "..", "include", "pd"), "/usr/local/include/pd", "/usr/include/pd"):
        if d and os.path.exists(os.path.join(d, "m_pd.h")):
            return d
    sys.exit("m_pd.h not found (set PDINCLUDE)")


def build(tmp, name):
    if platform.system() == "Darwin":
        cmd = ["cc", "-O2", "-Wall", "-Wextra", "-bundle", "-undefined", "dynamic_lookup", "-o", os.path.join(tmp, name + ".pd_darwin")]
    else:
        cmd = ["cc", "-O2", "-Wall", "-Wextra", "-shared", "-fPIC", "-o", os.path.join(tmp, name + ".pd_linux")]
    subprocess.run(cmd + ["-I", include_dir(), os.path.join(ROOT, "ext", name, name + ".c"), "-lm"], check=True)
    shutil.copy(os.path.join(LIB, name + ".pd"), os.path.join(tmp, name + "-abs.pd"))


class Gen:
    """a flat Pd patch: obj() returns the index, conn() connects outlet 0 -> inlet n"""
    def __init__(self):
        self.lines, self.n, self.conns = ["#N canvas 0 0 800 600 12;"], 0, []

    def obj(self, txt):
        self.lines.append(f"#X obj 10 {10 + 20 * self.n} {txt};")
        self.n += 1
        return self.n - 1

    def conn(self, a, b, inlet=0, outlet=0):
        self.conns.append((a, outlet, b, inlet))

    def finish(self, parts, pf):
        start = self.n
        self.lines.append(r"#X msg 400 10 \; " + r" \; ".join(parts) + ";")
        self.lines += ["#X obj 400 400 loadbang;", "#X obj 400 430 del 800;", r"#X msg 400 460 \; pd quit;"]
        for a, o, b, i in self.conns:
            self.lines.append(f"#X connect {a} {o} {b} {i};")
        self.lines += [f"#X connect {start + 1} 0 {start} 0;", f"#X connect {start + 1} 0 {start + 2} 0;", f"#X connect {start + 2} 0 {start + 3} 0;"]
        open(pf, "w").write("\n".join(self.lines) + "\n")


def run(tmp, pf):
    r = subprocess.run([PD, "-nogui", "-noaudio", "-stderr", "-path", tmp, "-path", LIB, pf], capture_output=True, text=True, timeout=120)
    out = r.stdout + r.stderr
    if os.environ.get("ABDEBUG"):
        print("\n".join(l for l in out.splitlines() if not l.startswith("M:"))[:3000])
    if "couldn't create" in out:
        print("FAIL: object not created:\n" + out)
        sys.exit(1)
    return out


def parse(out):
    """'M: i' marks a case, 'E_name: v' / 'A_name: v' the external's / the abstraction's values -> {'E': [dict], 'A': [dict]}"""
    got, cur = {"E": [], "A": []}, -1
    for ln in out.splitlines():
        if ln.startswith("M: "):
            cur = int(float(ln[3:]))
            for k in got:
                got[k].append({})
        elif ln[:2] in ("E_", "A_") and cur >= 0:
            name, val = ln.split(": ")
            got[name[0]][cur][name[2:]] = float(val)
    return got


def compare(got, ncases, names, tol=1e-4):
    bad = 0
    for i in range(ncases):
        e, a = got["E"][i], got["A"][i]
        for n in names:
            if abs(e.get(n, float("nan")) - a.get(n, float("nan"))) > tol * max(1.0, abs(a.get(n, 0))):
                bad += 1
                print(f"case {i} {n}: ext {e.get(n)} abs {a.get(n)}")
    return bad


def keep_dir():
    import contextlib
    keep = os.environ.get("ABDIR")
    if keep:
        os.makedirs(keep, exist_ok=True)
    return contextlib.nullcontext(keep) if keep else tempfile.TemporaryDirectory()
