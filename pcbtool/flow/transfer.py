"""flow.transfer — 回路図 → 基板 の受け渡し（ネットリスト + フットプリント割付）.

公開API: transfer
依存:     core, schematic, pcb, library
不変条件: 回路図の各 Component に対しライブラリからフットプリントを引いて ComponentInst を生成し、
          ネットリストに基づき各パッドの net を設定して Board を構成する（初期配置は一列）。
          この層だけがドメインを跨ぐ（schematic と pcb は互いを知らない）。
"""
from __future__ import annotations

from ..core import to_internal
from ..schematic import Schematic, build_netlist
from ..pcb import Board
from ..library import Library

__all__ = ["transfer"]


def transfer(sch: Schematic, lib: Library, *, name: str = "Board1",
             spacing_mil: int = 500) -> Board:
    nl = build_netlist(sch)
    node_net: dict[tuple[str, str], str] = {}
    for net in nl.nets:
        for d, pin in net.nodes:
            node_net[(d, pin)] = net.name

    board = Board(name=name)
    x = to_internal(spacing_mil, "mil")
    step = to_internal(spacing_mil, "mil")
    for comp in sch.components:
        if not comp.footprint:
            raise ValueError(f"{comp.designator}: footprint 未指定")
        fp = lib.footprint(comp.footprint)
        inst = fp.instantiate(comp.designator, at=(x, step))
        for pad in inst.pads:
            pad.net = node_net.get((comp.designator, pad.name), "")
        board.add(inst)
        x += step
    return board
