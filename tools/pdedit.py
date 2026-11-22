#!/usr/bin/env python3
"""Small structural editor for hand-made Pd patches: delete or change boxes, add boxes and
connections, keep everything else (positions, comments, record text) exactly as it is.

    from pdedit import PdFile
    f = PdFile("scalable/wfs.mcsystem~.pd")
    c = f.canvas("generate")          # a subpatch by name (path "a/b" for nested ones), f.top for the file
    c.delete(6, 7, 8)                 # boxes by index; connections are renumbered, dangling ones dropped
    c.set(21, "obj 120 40 t a a b b") # replace a box record (without "#X " and ";")
    i = c.add("obj 10 10 f")          # append a box -> its index
    c.connect(i, 0, 3, 1); c.disconnect(21, 0, 12, 0)
    f.save()
"""

from __future__ import annotations

import re

NOT_BOX = ("#A", "#X declare", "#X coords", "#X f ")  # records that are no objects (not counted by "connect")


def _is_box(it) -> bool:
    return isinstance(it, tuple) or not it.startswith(NOT_BOX)


class Canvas:
    def __init__(self, header: str):
        self.header = header          # "#N canvas ..." record
        self.items: list = []         # box records (str) or (Canvas, restore record)
        self.conns: list[tuple[int, int, int, int]] = []
        self.extra: list = []         # records that belong to a box (e.g. "#A ...") stay after it: kept in items

    @property
    def name(self) -> str:
        w = self.header.split()
        return w[-2] if len(w) > 6 else ""

    def boxes(self) -> list:
        return [it for it in self.items if _is_box(it)]

    def _box_positions(self) -> list[int]:
        return [k for k, it in enumerate(self.items) if _is_box(it)]

    def text(self, i: int) -> str:
        it = self.boxes()[i]
        return it[1] if isinstance(it, tuple) else it

    def find(self, pattern: str) -> list[int]:
        """indices of boxes whose record matches the regular expression"""
        return [i for i, it in enumerate(self.boxes())
                if re.search(pattern, it[1] if isinstance(it, tuple) else it)]

    def set(self, i: int, record: str):
        pos = self._box_positions()[i]
        assert isinstance(self.items[pos], str), "use the subcanvas object to change a subpatch"
        self.items[pos] = "#X " + record

    def add(self, record: str) -> int:
        self.items.append("#X " + record)
        return len(self.boxes()) - 1

    def connect(self, a: int, o: int, b: int, i: int):
        self.conns.append((a, o, b, i))

    def disconnect(self, a: int, o: int, b: int, i: int):
        self.conns.remove((a, o, b, i))

    def delete(self, *idx: int):
        dead = set(idx)
        pos = self._box_positions()
        keep_items = []
        k = 0
        for n, it in enumerate(self.items):
            if n in pos:
                bi = pos.index(n)
                if bi in dead:
                    k = 1  # drop the records that belong to this box ("#A" data, "#X f" width) too
                    continue
                k = 0
                keep_items.append(it)
            elif not (k and isinstance(it, str) and it.startswith(("#A", "#X f "))):
                keep_items.append(it)
        self.items = keep_items
        old = [i for i in range(len(pos)) if i not in dead]
        new = {o: n for n, o in enumerate(old)}
        self.conns = [(new[a], o, new[b], i) for a, o, b, i in self.conns if a in new and b in new]

    def canvas(self, path: str) -> "Canvas":
        head, _, rest = path.partition("/")
        hits = [it[0] for it in self.items if isinstance(it, tuple) and it[0].name == head]
        assert len(hits) == 1, f"subpatch '{head}': {len(hits)} matches"
        return hits[0].canvas(rest) if rest else hits[0]

    def subcanvases(self) -> list["Canvas"]:
        return [it[0] for it in self.items if isinstance(it, tuple)]

    def dump(self) -> list[str]:
        out = [self.header]
        for it in self.items:
            if isinstance(it, tuple):
                out.extend(it[0].dump())
                out.append(it[1])
            else:
                out.append(it)
        out.extend(f"#X connect {a} {o} {b} {i}" for a, o, b, i in self.conns)
        return out


class PdFile:
    def __init__(self, path: str):
        self.path = path
        with open(path) as f:
            data = f.read()
        recs = [r for r in re.split(r"(?<!\\);\n", data) if r.strip()]
        stack: list[Canvas] = []
        self.top = None
        for r in recs:
            if r.startswith("#N canvas"):
                c = Canvas(r)
                stack.append(c)
                continue
            if r.startswith("#X restore"):
                c = stack.pop()
                stack[-1].items.append((c, r))
                continue
            m = re.match(r"#X connect (\d+) (\d+) (\d+) (\d+)$", r.strip())
            if m:
                stack[-1].conns.append(tuple(int(x) for x in m.groups()))
                continue
            stack[-1].items.append(r)
        assert len(stack) == 1, "unbalanced canvases"
        self.top = stack[0]

    def canvas(self, path: str) -> Canvas:
        return self.top.canvas(path)

    def save(self, path: str | None = None):
        with open(path or self.path, "w") as f:
            f.write("".join(r + ";\n" for r in self.top.dump()))
