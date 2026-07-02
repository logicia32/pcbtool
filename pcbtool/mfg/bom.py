"""mfg.bom — Schematic から部品表(BOM)を生成.

公開API: bom_rows, bom_csv, bom_text
依存:     core, schematic
不変条件: (Comment/値, Footprint, LibRef) が同じ部品をまとめ、designator を列挙し数量を数える。
"""
from __future__ import annotations

import csv
import io

from ..schematic import Schematic

__all__ = ["bom_rows", "bom_csv", "bom_text"]

HEADER = ["Comment", "Footprint", "LibRef", "Designators", "Qty"]


def bom_rows(sch: Schematic) -> list[list[str]]:
    groups: dict[tuple, list[str]] = {}
    for c in sch.components:
        key = (c.comment, c.footprint, c.libref)
        groups.setdefault(key, []).append(c.designator)
    rows = []
    for (comment, fp, libref), desigs in groups.items():
        desigs = sorted(desigs)
        rows.append([comment, fp, libref, ", ".join(desigs), str(len(desigs))])
    rows.sort(key=lambda r: (r[2], r[0]))
    return rows


def bom_csv(sch: Schematic) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(HEADER)
    w.writerows(bom_rows(sch))
    return buf.getvalue()


def bom_text(sch: Schematic) -> str:
    rows = bom_rows(sch)
    widths = [max(len(h), *(len(r[i]) for r in rows)) if rows else len(h)
              for i, h in enumerate(HEADER)]
    fmt = "  ".join(f"{{:<{w}}}" for w in widths)
    lines = [fmt.format(*HEADER), fmt.format(*("-" * w for w in widths))]
    lines += [fmt.format(*r) for r in rows]
    return "\n".join(lines) + "\n"
