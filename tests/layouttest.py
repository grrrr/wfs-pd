#!/usr/bin/env python3
"""Check that no boxes overlap in the top-level canvas of Pd patches.

    python3 tests/layouttest.py [files...]   (default: the generated patches: scalable/ examples/ build/*/;
                                              lib/ is maintained by hand -- check it by naming the files)

Box sizes are estimated with Pd's metrics for font size 12 (tools/pdpatch.py);
GUI objects (sliders, toggles, bangs, number boxes) use their stored sizes.
"""

from __future__ import annotations

import glob
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from pdpatch import CHAR_W, LINE_H, PAD_H, box_size, overlaps  # noqa: E402


def parse(path, canvases=None):
    """-> list of (x, y, w, h, label) for the boxes of the top-level canvas.

    With a dict `canvases`, the boxes of every subpatch are collected there too (key: subpatch name)."""
    with open(path) as f:
        data = f.read()
    recs = [r.strip() for r in data.replace("\\;", "\x00").split(";\n")]
    stack = [[]]  # boxes per open canvas
    names = ["(top)"]
    for r in recs:
        r = r.replace("\x00", "\\;").replace("\n", " ")
        if r.startswith("#N canvas"):
            if len(stack) > 0 and r.split()[-2:-1]:
                names.append(r.split()[-2])
            stack.append([])
            continue
        if not r.startswith("#X "):
            continue
        w = r.split()
        if w[1] == "restore":
            inner = stack.pop()
            nm = names.pop() if len(names) > 1 else "?"
            if canvases is not None:
                canvases[f"pd {nm}"] = inner
            stack[-1].append((int(w[2]), int(w[3]), 60, LINE_H + PAD_H, " ".join(w[4:])))
            continue
        boxes = stack[-1]
        if w[1] not in ("obj", "msg", "text", "floatatom", "symbolatom", "listbox"):
            continue
        x, y = int(w[2]), int(w[3])
        body = " ".join(w[4:])
        width = None
        if "," in body and body.rsplit(",", 1)[-1].strip().startswith("f ") and not body.endswith("\\,"):
            head, tail = body.rsplit(",", 1)
            try:
                width = int(tail.split()[1])
                body = head
            except (ValueError, IndexError):
                pass
        text = body.replace("\\,", ",").replace("\\;", ";").replace("\\$", "$").replace("\\\\", "\\")
        tok = text.split()
        if w[1] in ("floatatom", "symbolatom", "listbox"):
            bw, bh = (int(w[4]) or 5) * CHAR_W + 4, LINE_H + PAD_H
        else:
            bw, bh = box_size(w[1], text, width)
        boxes.append((x, y, bw, bh, text[:40]))
    # the file's own canvas is stack[1] (stack[0] is a dummy parent)
    return stack[1] if len(stack) > 1 else stack[0]


def check(path):
    subs = {}
    allc = {"": parse(path, subs)}
    allc.update(subs)
    ok = True
    for cname, b in allc.items():
        ov = overlaps([q[:4] for q in b])
        for i, j in ov[:10]:
            where = os.path.relpath(path, ROOT) + (f" [{cname}]" if cname else "")
            print(f"   overlap in {where}: [{b[i][4]}] at {b[i][:2]} / [{b[j][4]}] at {b[j][:2]}")
        ok &= not ov
    return ok


def main():
    files = sys.argv[1:] or sorted(
        glob.glob(os.path.join(ROOT, "scalable", "*.pd"))
        + glob.glob(os.path.join(ROOT, "examples", "*.pd"))
        + [f for f in glob.glob(os.path.join(ROOT, "build", "*", "*.pd")) if os.sep + "test" + os.sep not in f])
    bad = [f for f in files if not check(f)]
    print(f"{'PASS' if not bad else 'FAIL'} layout: {len(files) - len(bad)}/{len(files)} patches without overlapping boxes")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
