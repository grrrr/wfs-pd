"""Minimal writer for Pd patch files (stdlib only).

Object texts are given in "Pd notation" ($1, commas, semicolons as typed in a
box); escaping for the file format is done here.
"""

from __future__ import annotations

import re


def _esc(text: str) -> str:
    # expr variables ($f1, $i2, $s3, $v4) are written unescaped: Pd reads both forms, and
    # hvcc (<= 0.15) does not unescape them inside [expr]
    out = re.sub(r"\$(?![fisv]\d)", r"\\$", text.replace("\\", "\\\\"))
    out = out.replace(",", " \\, ").replace(";", " \\; ")
    return " ".join(out.split())


class Patch:
    def __init__(self, w: int = 900, h: int = 600, font: int = 12):
        self.w, self.h, self.font = w, h, font
        self.lines: list[str] = []
        self.n = 0
        self._conns: list[tuple] = []
        self._declares: list[str] = []

    # -- elements ---------------------------------------------------------
    def _add(self, kind: str, x: int, y: int, text: str) -> int:
        self.lines.append(f"#X {kind} {int(x)} {int(y)} {_esc(text)};" if text else f"#X {kind} {int(x)} {int(y)};")
        self.n += 1
        return self.n - 1

    def obj(self, x, y, text):
        if text.split()[0] == "declare":
            # Pd applies search paths from the "#X declare" header line, not from the object
            self._declares.append(_esc(" ".join(text.split()[1:])))
        return self._add("obj", x, y, text)

    def msg(self, x, y, text):
        return self._add("msg", x, y, text)

    def comment(self, x, y, text):
        # comments are not counted as connectable objects by Pd?  They are: every
        # #X obj/msg/text/floatatom line gets an index.
        return self._add("text", x, y, text)

    def connect(self, a: int, outlet: int, b: int, inlet: int):
        self._conns.append((a, outlet, b, inlet))

    # -- helpers ----------------------------------------------------------
    def chain(self, *objs):
        for a, b in zip(objs, objs[1:]):
            self.connect(a, 0, b, 0)

    def render(self) -> str:
        head = f"#N canvas 50 50 {self.w} {self.h} {self.font};"
        if self._declares:
            head += "\n#X declare " + " ".join(self._declares) + ";"
        conns = [f"#X connect {a} {o} {b} {i};" for a, o, b, i in self._conns]
        return "\n".join([head] + self.lines + conns) + "\n"

    def save(self, path: str):
        with open(path, "w") as f:
            f.write(self.render())
