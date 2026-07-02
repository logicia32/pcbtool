"""cli.commands.mfg_cmds — 製造出力コマンド.

公開: gerber / drill / pickplace / bom
依存: schematic.io, pcb.io, mfg, cli.framework
"""
from __future__ import annotations

from pathlib import Path

from ...pcb import io as pcb_io
from ...schematic import io as sch_io
from ... import mfg
from ..framework import command


@command("gerber", "基板から Gerber(RS-274X) を層ごとに出力")
def gerber(a):
    board = pcb_io.load(a.file)
    files = mfg.export_gerber(board, a.outdir, prefix=a.prefix)
    if not files:
        print("出力対象（銅箔/シルクの実データ）がありません"); return
    print(f"Gerber 出力 ({len(files)} 層) -> {a.outdir}/")
    for f in files:
        print(f"  {Path(f).name}")
gerber.configure = lambda p: (
    p.add_argument("file"),
    p.add_argument("--outdir", default="gerber"),
    p.add_argument("--prefix", default=""))


@command("drill", "基板から Excellon NC ドリルを出力")
def drill(a):
    board = pcb_io.load(a.file)
    out = mfg.export_drill(board, a.out)
    print(f"NC ドリル出力 -> {out}")
drill.configure = lambda p: (
    p.add_argument("file"), p.add_argument("--out", default="drill.drl"))


@command("pickplace", "基板から Pick&Place(CSV) を出力")
def pickplace(a):
    board = pcb_io.load(a.file)
    out = mfg.export_pick_and_place(board, a.out)
    print(f"Pick&Place 出力 -> {out} ({len(board.components)}部品)")
pickplace.configure = lambda p: (
    p.add_argument("file"), p.add_argument("--out", default="pick_place.csv"))


@command("bom", "回路図から部品表(BOM) を出力")
def bom(a):
    sch = sch_io.load(a.file)
    if a.out:
        Path(a.out).write_text(mfg.bom_csv(sch), encoding="utf-8")
        print(f"BOM(CSV) 出力 -> {a.out}")
    else:
        print(mfg.bom_text(sch), end="")
bom.configure = lambda p: (
    p.add_argument("file"),
    p.add_argument("--out", help="CSV 出力先（省略時は表形式で標準出力）"))
