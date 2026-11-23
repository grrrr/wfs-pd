"""Minimal writer for Pd patch files (stdlib only), with automatic layout.

Object texts are given in "Pd notation" ($1, commas, semicolons as typed in a
box); escaping for the file format is done here.

Layout (default ``layout="auto"``): the given coordinates are ignored and the
patch is laid out in layers along the connections, so that boxes never overlap:

* inlets in the top row, outlets in the bottom row, each in creation order with
  strictly increasing x (Pd orders an abstraction's inlets/outlets by x);
* everything else in layers (longest path from the sources, feedback ignored),
  ordered by the position of the predecessors, wrapped at ``max_width``;
* comments created before the first object are a header; any other comment is
  placed to the right of the object created just before it;
* long texts get an explicit box width (``, f N``) and wrap to several lines.

``layout="manual"`` keeps the given coordinates.  ``box_size`` / ``overlaps``
are also used by tests/layouttest.py to check patches.
"""

from __future__ import annotations

import math
import re

# Pd font metrics for font size 12 (s_main.c: sys_fontspec) and box margins
CHAR_W, LINE_H = 7, 16
PAD_W, PAD_H = 4, 5
WRAP = 60          # Pd's default wrap width in characters
MAX_BOX = 72       # widest box we create [characters]
IO_W = 14          # minimum horizontal space per inlet/outlet [px]
GAP_X, GAP_Y = 18, 24


def _esc(text: str) -> str:
    # expr variables ($f1, $i2, $s3, $v4) are written unescaped: Pd reads both forms, and
    # hvcc (<= 0.15) does not unescape them inside [expr]
    out = re.sub(r"\$(?![fisv]\d)", r"\\$", text.replace("\\", "\\\\"))
    out = out.replace(",", " \\, ").replace(";", " \\; ")
    return " ".join(out.split())


def display_text(text: str) -> str:
    """Text as Pd shows it in the box (approximately)."""
    t = " ".join(text.replace(",", ", ").replace(";", "; ").split())
    return t.replace(" ,", ",").replace(" ;", ";")


def n_io(kind: str, text: str) -> int:
    """Estimated max(number of inlets, number of outlets) of a box."""
    if kind != "obj":
        return 1
    w = text.split()
    if not w:
        return 1
    name, args = w[0], w[1:]
    if name in ("expr", "expr~"):
        v = [int(m) for m in re.findall(r"\$[fisv](\d+)", text)]
        return max(v) if v else 1
    if name in ("pack", "t", "trigger", "unpack", "route", "sel", "select"):
        return len(args) + 1
    if name in ("writesf~", "dac~", "adc~"):
        return max(int(args[0]) if (name == "writesf~" and args) else len(args), 1)
    return 2


GUI = ("hsl", "vsl", "tgl", "bng", "nbx")


def gui_size(text: str) -> tuple[int, int] | None:
    """Size of an IEM GUI object from its creation arguments (None if not a GUI)."""
    tok = text.split()
    if not tok or tok[0] not in GUI or len(tok) < 2:
        return None
    if tok[0] in ("hsl", "vsl"):
        return int(tok[1]) + (10 if tok[0] == "hsl" else 0), int(tok[2])
    if tok[0] == "nbx":
        return int(tok[1]) * CHAR_W + 16, int(tok[2])
    return int(tok[1]), int(tok[1])


def box_width_chars(kind: str, text: str) -> int | None:
    """Explicit box width for long texts / many inlets (None = Pd's automatic width)."""
    if kind == "obj" and gui_size(text):
        return None
    t = display_text(text)
    io_chars = math.ceil(n_io(kind, text) * IO_W / CHAR_W)
    if len(t) <= WRAP and io_chars <= len(t):
        return None
    if kind == "text":
        return min(len(t), MAX_BOX) if len(t) > WRAP else None
    return max(min(len(t), MAX_BOX), io_chars)


def box_size(kind: str, text: str, width_chars: int | None = None) -> tuple[int, int]:
    if kind == "obj" and gui_size(text):
        return gui_size(text)
    t = display_text(text) or " "
    wc = width_chars or min(len(t), WRAP)
    lines = 0
    for para in [t]:
        # word wrap like Pd's rtext (break at spaces, else hard)
        cur = 0
        for word in para.split(" "):
            while len(word) > wc:
                if cur:
                    lines += 1
                lines += 1
                word = word[wc:]
                cur = 0
            if cur and cur + 1 + len(word) > wc:
                lines += 1
                cur = 0
            cur = cur + (1 if cur else 0) + len(word)
        lines += 1 if cur else 0
    w = max(wc if width_chars else min(len(t), wc), 3) * CHAR_W + PAD_W
    if kind == "obj":
        w = max(w, n_io(kind, text) * IO_W)
    return w, max(lines, 1) * LINE_H + PAD_H


def overlaps(boxes: list[tuple], margin: int = 2) -> list[tuple[int, int]]:
    """boxes: (x, y, w, h); returns index pairs of overlapping boxes."""
    out = []
    order = sorted(range(len(boxes)), key=lambda i: boxes[i][0])
    for a_i, i in enumerate(order):
        xi, yi, wi, hi = boxes[i]
        for j in order[a_i + 1:]:
            xj, yj, wj, hj = boxes[j]
            if xj >= xi + wi + margin:
                break
            if yj < yi + hi + margin and yi < yj + hj + margin:
                out.append((min(i, j), max(i, j)))
    return out


class Patch:
    def __init__(self, w: int = 900, h: int = 600, font: int = 12, layout: str = "auto", max_width: int = 1500):
        self.w, self.h, self.font = w, h, font
        self.layout, self.max_width = layout, max_width
        self.items: list[dict] = []
        self._conns: list[tuple] = []
        self._declares: list[str] = []

    @property
    def n(self) -> int:
        return len(self.items)

    # -- elements ---------------------------------------------------------
    def _add(self, kind: str, x: int, y: int, text: str) -> int:
        self.items.append({"kind": kind, "x": int(x), "y": int(y), "text": text})
        return len(self.items) - 1

    def obj(self, x, y, text):
        if text.split()[0] == "declare":
            # Pd applies search paths from the "#X declare" header line, not from the object
            self._declares.append(_esc(" ".join(text.split()[1:])))
        return self._add("obj", x, y, text)

    def msg(self, x, y, text):
        return self._add("msg", x, y, text)

    def comment(self, x, y, text):
        return self._add("text", x, y, text)

    def subpatch(self, x, y, name: str) -> "Patch":
        """a [pd name] box with contents: returns its Patch (laid out on its own); the box's inlets and
        outlets are the inlet/outlet objects inside, ordered by x"""
        child = Patch(500, 300, self.font, self.layout, self.max_width)
        i = self._add("obj", x, y, f"pd {name}")
        self.items[i]["sub"] = child
        return child

    def last(self) -> int:
        """index of the last added box (e.g. the [pd name] box of subpatch())"""
        return len(self.items) - 1

    def connect(self, a: int, outlet: int, b: int, inlet: int):
        self._conns.append((a, outlet, b, inlet))

    # -- helpers ----------------------------------------------------------
    def chain(self, *objs):
        for a, b in zip(objs, objs[1:]):
            self.connect(a, 0, b, 0)

    # -- layout -------------------------------------------------------------
    def _sizes(self):
        for it in self.items:
            it["wc"] = box_width_chars(it["kind"], it["text"])
            it["w"], it["h"] = box_size(it["kind"], it["text"], it["wc"])
            if "sub" in it:  # room for its inlets/outlets
                c = it["sub"]
                io = max(sum(1 for t in c.items if t["kind"] == "obj" and t["text"].split()[0] in ("inlet", "inlet~")),
                         sum(1 for t in c.items if t["kind"] == "obj" and t["text"].split()[0] in ("outlet", "outlet~")))
                it["w"] = max(it["w"], io * 2 * IO_W)

    def _nio(self, i) -> int:
        it = self.items[i]
        if "sub" in it:
            c = it["sub"]
            return max(1, sum(1 for t in c.items if t["kind"] == "obj" and t["text"].split()[0] in ("inlet", "inlet~")),
                       sum(1 for t in c.items if t["kind"] == "obj" and t["text"].split()[0] in ("outlet", "outlet~")))
        return n_io(it["kind"], it["text"])

    def _auto_layout(self):
        items = self.items
        n = len(items)
        first_obj = next((i for i, it in enumerate(items) if it["kind"] != "text"), n)
        header = [i for i in range(first_obj) if items[i]["kind"] == "text"]
        anchored = {}  # comment -> anchor object
        for i in range(first_obj, n):
            if items[i]["kind"] == "text":
                a = i - 1
                while a >= 0 and items[a]["kind"] == "text":
                    a -= 1
                anchored.setdefault(a, []).append(i)
        nodes = [i for i in range(n) if items[i]["kind"] != "text"]
        succ = {i: [] for i in nodes}
        pred = {i: [] for i in nodes}
        for a, o, b, k in self._conns:
            if a in succ and b in succ and a != b:
                succ[a].append((b, o, k))
                pred[b].append((a, o, k))
        nout = {i: max([o for _, o, _ in succ[i]] + [0]) + 1 for i in nodes}

        def is_in(i):
            return items[i]["kind"] == "obj" and items[i]["text"].split()[0] in ("inlet", "inlet~")

        def is_out(i):
            return items[i]["kind"] == "obj" and items[i]["text"].split()[0] in ("outlet", "outlet~")

        # acyclic orientation: DFS in creation order, back edges are feedback
        state, order, back = {}, [], set()

        def dfs(u):
            stack = [(u, iter(succ[u]))]
            state[u] = 1
            while stack:
                v, it = stack[-1]
                for w_, o, k in it:
                    if state.get(w_) == 1:
                        back.add((v, w_))
                    elif w_ not in state:
                        state[w_] = 1
                        stack.append((w_, iter(succ[w_])))
                        break
                else:
                    state[v] = 2
                    order.append(v)
                    stack.pop()
        for u in sorted(nodes, key=lambda i: (bool(pred[i]), i)):
            if u not in state:
                dfs(u)
        topo = order[::-1]
        # inlets alone in the top row; connected roots start below them
        base = 1 if any(is_in(i) for i in nodes) else 0
        layer = {i: 0 if (is_in(i) or not (pred[i] or succ[i])) else base for i in nodes}
        for u in topo:
            for w_, _, _ in succ[u]:
                if (u, w_) not in back and not is_in(w_):
                    layer[w_] = max(layer[w_], layer[u] + 1)
        maxl = max(layer.values(), default=0)
        for i in nodes:  # outlets at the bottom
            if is_out(i):
                layer[i] = maxl + 1
        layers: dict[int, list] = {}
        for i in nodes:
            layers.setdefault(layer[i], []).append(i)

        def eff_w(i):  # box plus anchored comments
            w = items[i]["w"]
            for c in anchored.get(i, []):
                w += 10 + items[c]["w"]
            return w

        def eff_h(i):
            return max([items[i]["h"]] + [items[c]["h"] for c in anchored.get(i, [])])

        pos = {}

        def io_x(i, k, x0=None):  # x of inlet/outlet k of box i (Pd spreads them over the width)
            nio = self._nio(i)
            x = pos[i][0] if x0 is None else x0
            return x + (items[i]["w"] - IO_W) * k / max(nio - 1, 1)

        def want(i):  # x that puts the box's inlet right below the outlet it comes from (cords straight down)
            ps = [(a, o, k) for a, o, k in pred[i] if a in pos and (a, i) not in back]
            if not ps:
                return None
            return sum(io_x(a, o) - io_x(i, k, 0) for a, o, k in ps) / len(ps)

        def place(key_fn, aligned=False):
            y = 10 + sum(items[c]["h"] + 6 for c in header)
            for L in sorted(layers):
                row = layers[L]
                fixed = [i for i in row if is_in(i) or is_out(i)]
                rest = sorted((i for i in row if i not in fixed), key=key_fn)
                fixed.sort()
                seq = fixed + rest
                x, rowh = 10, 0
                if aligned and not fixed:
                    # each box where its cord runs straight down, pushed right only where boxes would collide
                    wx = {i: want(i) for i in seq}
                    seq = sorted(seq, key=lambda i: (wx[i] if wx[i] is not None else 1e9, i))
                    for i in seq:
                        xi = max(x, wx[i]) if wx[i] is not None else x
                        pos[i] = (int(round(xi)), y)
                        x = pos[i][0] + eff_w(i) + GAP_X
                        rowh = max(rowh, eff_h(i))
                    y += rowh + GAP_Y
                    continue
                for i in seq:
                    w = eff_w(i)
                    if x > 10 and x + w > self.max_width and i not in fixed:
                        y += rowh + GAP_Y
                        x, rowh = 10, 0
                    pos[i] = (x, y)
                    x += w + GAP_X
                    rowh = max(rowh, eff_h(i))
                y += rowh + GAP_Y

        def bary_pred(i):
            ps = [(a, o) for a, o, _ in pred[i] if a in pos and (a, i) not in back]
            if not ps:
                ss = [(b, k) for b, _, k in succ[i] if b in pos]
                if ss:
                    return sum(pos[b][0] for b, _ in ss) / len(ss), i
                return 1e9, i
            return sum(pos[a][0] + items[a]["w"] * (o + 0.5) / nout[a] for a, o in ps) / len(ps), i

        place(lambda i: (0, i))
        for _ in range(3):
            place(bary_pred)
        for _ in range(2):
            place(bary_pred, aligned=True)
        for i, (x, y) in pos.items():
            items[i]["x"], items[i]["y"] = x, y
            cx = x + items[i]["w"] + 10
            for c in anchored.get(i, []):
                items[c]["x"], items[c]["y"] = cx, y
                cx += items[c]["w"] + 10
        y = 10
        for c in header:
            items[c]["x"], items[c]["y"] = 10, y
            y += items[c]["h"] + 6
        for i in range(n):  # comments without anchor (should not happen)
            if items[i]["kind"] == "text" and i not in header and not any(i in v for v in anchored.values()):
                items[i]["x"], items[i]["y"] = 10, y

    def boxes(self):
        return [(it["x"], it["y"], it["w"], it["h"]) for it in self.items]

    def render(self) -> str:
        self._sizes()
        if self.layout == "auto":
            self._auto_layout()
        w = max([self.w] + [it["x"] + it["w"] + 20 for it in self.items])
        h = max([self.h] + [it["y"] + it["h"] + 20 for it in self.items])
        head = f"#N canvas 50 50 {min(w, 1800)} {min(h, 1000)} {self.font};"
        if self._declares:
            head += "\n#X declare " + " ".join(self._declares) + ";"
        lines = [head]
        for it in self.items:
            if "sub" in it:
                body = it["sub"].render().rstrip("\n").split("\n")
                name = it["text"].split(None, 1)[1]
                lines.append(" ".join(body[0].rstrip(";").split()[:6]) + f" {_esc(name)} 0;")
                lines += body[1:]
                lines.append(f"#X restore {it['x']} {it['y']} pd {_esc(name)};")
                continue
            t = _esc(it["text"])
            if it["wc"]:
                t = f"{t}, f {it['wc']}" if t else f", f {it['wc']}"
            lines.append(f"#X {it['kind']} {it['x']} {it['y']} {t};" if t else f"#X {it['kind']} {it['x']} {it['y']};")
        lines += [f"#X connect {a} {o} {b} {i};" for a, o, b, i in self._conns]
        return "\n".join(lines) + "\n"

    def save(self, path: str):
        with open(path, "w") as f:
            f.write(self.render())
