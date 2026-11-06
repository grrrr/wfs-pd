#!/usr/bin/env python3
"""Check that no boxes overlap in the top-level canvas of Pd patches.

    python3 tests/layouttest.py [files...]   (default: lib/ scalable/ examples/ and generated cores)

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


def parse(path):
    """-> list of (x, y, w, h, label) for the boxes of the top-level canvas."""
    with open(path) as f:
        data = f.read()
    recs = [r.strip() for r in data.replace("\\;", "\x00").split(";\n")]
    boxes, depth = [], 0
    for r in recs:
        r = r.replace("\x00", "\\;").replace("\n", " ")
        if r.startswith("#N canvas"):
            depth += 1
            continue
        if not r.startswith("#X "):
            continue
        w = r.split()
        if w[1] == "restore":
            depth -= 1
            if depth == 1:
                boxes.append((int(w[2]), int(w[3]), 60, LINE_H + PAD_H, " ".join(w[4:])))
            continue
        if depth != 1 or w[1] not in ("obj", "msg", "text", "floatatom", "symbolatom", "listbox"):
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
    return boxes


def check(path):
    b = parse(path)
    ov = overlaps([q[:4] for q in b])
    for i, j in ov[:10]:
        print(f"   overlap in {os.path.relpath(path, ROOT)}: [{b[i][4]}] at {b[i][:2]} / [{b[j][4]}] at {b[j][:2]}")
    return not ov


def main():
    files = sys.argv[1:] or sorted(
        glob.glob(os.path.join(ROOT, "lib", "*.pd")) + glob.glob(os.path.join(ROOT, "scalable", "*.pd"))
        + glob.glob(os.path.join(ROOT, "examples", "*.pd"))
        + [f for f in glob.glob(os.path.join(ROOT, "build", "*", "*.pd")) if os.sep + "test" + os.sep not in f])
    bad = [f for f in files if not check(f)]
    print(f"{'PASS' if not bad else 'FAIL'} layout: {len(files) - len(bad)}/{len(files)} patches without overlapping boxes")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
