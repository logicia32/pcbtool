"""cli.commands.flow_cmds — 回路図→基板の受け渡しコマンド.

公開: transfer
依存: schematic.io, pcb.io, library, flow
"""
from __future__ import annotations

from ...schematic import io as sch_io
from ...pcb import io as pcb_io
from ... import library as lib_mod
from ...flow import transfer
from ..framework import command


@command("transfer", "回路図とライブラリから基板スケルトンを生成")
def cmd_transfer(a):
    sch = sch_io.load(a.schematic)
    lib = lib_mod.load(a.lib) if a.lib else lib_mod.builtin()
    board = transfer(sch, lib, name=a.name, spacing_mil=a.spacing)
    pcb_io.save(board, a.out)
    print(f"基板生成: {a.out}  部品{len(board.components)}個  "
          f"ネット{len(board.nets())}本")
cmd_transfer.configure = lambda p: (
    p.add_argument("schematic"),
    p.add_argument("out"),
    p.add_argument("--name", default="Board1"),
    p.add_argument("--spacing", type=int, default=500, help="初期配置ピッチ(mil)"),
    p.add_argument("--lib", help="ライブラリ JSON（省略時は組み込み）"))
