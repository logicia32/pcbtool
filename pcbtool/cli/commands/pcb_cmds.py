"""cli.commands.pcb_cmds — 基板コマンド.

公開: pcb-new / pcb-info / pcb-drc
依存: pcb, cli.framework
"""
from __future__ import annotations

import sys

from ...core import format_length
from ...pcb import Board, LayerStack, run_drc, io
from ..framework import command


@command("pcb-new", "新規基板を作成")
def pcb_new(a):
    stack = (LayerStack.multilayer(a.layers) if a.layers > 2
             else LayerStack.two_layer())
    io.save(Board(name=a.name, stack=stack), a.file)
    print(f"作成: {a.file} (基板 '{a.name}', 銅箔{a.layers}層)")
pcb_new.configure = lambda p: (
    p.add_argument("file"), p.add_argument("--name", default="Board1"),
    p.add_argument("--layers", type=int, default=2))


@command("pcb-info", "概要表示")
def pcb_info(a):
    b = io.load(a.file)
    print(f"基板: {b.name}  銅箔層: {[l.name for l in b.stack.copper]}")
    kinds: dict[str, int] = {}
    for o in b.objects:
        kinds[o.KIND] = kinds.get(o.KIND, 0) + 1
    print("オブジェクト: " + (", ".join(f"{k}={v}" for k, v in sorted(kinds.items()))
                              or "なし"))
    print(f"ネット: {sorted(b.nets())}")
    print("ルール: " + ", ".join(f"{r.kind.value}≥{format_length(r.min)}"
                                  for r in b.rules if r.min))
pcb_info.configure = lambda p: p.add_argument("file")


@command("pcb-drc", "デザインルールチェック")
def pcb_drc(a):
    issues = run_drc(io.load(a.file))
    if not issues:
        print("OK: DRC 違反なし"); return
    print(f"{len(issues)} 件の違反:")
    for i in issues:
        print(f"  - {i}")
    sys.exit(1)
pcb_drc.configure = lambda p: p.add_argument("file")
