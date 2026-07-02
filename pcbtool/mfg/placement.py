"""mfg.placement — Board から実装機用 Pick & Place データ(CSV)を生成.

公開API: pick_and_place, export_pick_and_place
依存:     core, pcb
不変条件: 各部品の中心座標(mm)・回転・実装面を出力。座標は ComponentInst.at（部品原点）。
"""
from __future__ import annotations

import csv
import io
from pathlib import Path

from ..pcb import Board

__all__ = ["pick_and_place", "export_pick_and_place"]

HEADER = ["Designator", "Footprint", "Mid X (mm)", "Mid Y (mm)",
          "Rotation", "Side"]


def _rows(board: Board):
    for inst in sorted(board.components, key=lambda c: c.designator):
        x, y = inst.at
        yield [inst.designator, inst.footprint,
               f"{x / 1e6:.4f}", f"{y / 1e6:.4f}",
               f"{inst.rotation}", inst.side]


def pick_and_place(board: Board) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(HEADER)
    w.writerows(_rows(board))
    return buf.getvalue()


def export_pick_and_place(board: Board, path) -> str:
    Path(path).write_text(pick_and_place(board), encoding="utf-8")
    return str(path)
