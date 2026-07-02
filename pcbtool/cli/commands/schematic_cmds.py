"""cli.commands.schematic_cmds — 回路図コマンド.

公開: sch-new / sch-add / sch-wire / sch-label / sch-power / sch-info / sch-netlist / sch-erc
依存: schematic, library, cli.framework
"""
from __future__ import annotations

import json
import sys

from pathlib import Path

from ...core import format_length
from ...schematic import (
    Schematic, Sheet, Wire, NetLabel, PowerPort, build_netlist, run_erc,
    combined_netlist, io,
)
from ... import library as lib_mod
from .. import history
from ..framework import command, mil_xy


@command("sch-new", "新規回路図を作成")
def sch_new(a):
    io.save(Schematic(sheet=Sheet(name=a.name)), a.file)
    print(f"作成: {a.file} (シート '{a.name}')")
sch_new.configure = lambda p: (
    p.add_argument("file"), p.add_argument("--name", default="Sheet1"))


@command("sch-add", "ライブラリのシンボルから部品を配置")
def sch_add(a):
    history.record(a.file)
    lib = lib_mod.load(a.lib) if a.lib else lib_mod.builtin()
    sch = io.load(a.file)
    comp = lib.symbol(a.symbol).instantiate(
        a.designator, at=mil_xy(a.at), rotation=a.rotation, comment=a.comment)
    sch.add(comp)
    io.save(sch, a.file)
    print(f"部品配置: {comp.designator} ({comp.libref}) fp={comp.footprint} "
          f"pins={len(comp.pins)}")
sch_add.configure = lambda p: (
    p.add_argument("file"),
    p.add_argument("--designator", required=True),
    p.add_argument("--symbol", required=True),
    p.add_argument("--at", default="0,0"),
    p.add_argument("--rotation", type=int, default=0),
    p.add_argument("--comment", default=""),
    p.add_argument("--lib", help="ライブラリ JSON（省略時は組み込み）"))


@command("sch-wire", "配線を追加")
def sch_wire(a):
    history.record(a.file)
    sch = io.load(a.file)
    sch.add(Wire([mil_xy(p) for p in a.points]))
    io.save(sch, a.file)
    print(f"配線追加: {len(a.points)}頂点")
sch_wire.configure = lambda p: (
    p.add_argument("file"), p.add_argument("--points", nargs="+", required=True))


@command("sch-label", "ネットラベルを追加")
def sch_label(a):
    history.record(a.file)
    sch = io.load(a.file)
    sch.add(NetLabel(text=a.text, at=mil_xy(a.at)))
    io.save(sch, a.file)
    print(f"ラベル追加: {a.text} @ {a.at}")
sch_label.configure = lambda p: (
    p.add_argument("file"), p.add_argument("--text", required=True),
    p.add_argument("--at", required=True))


@command("sch-power", "電源/GND ポートを追加")
def sch_power(a):
    history.record(a.file)
    sch = io.load(a.file)
    sch.add(PowerPort(net=a.net, style=a.style, at=mil_xy(a.at)))
    io.save(sch, a.file)
    print(f"電源追加: {a.net} @ {a.at}")
sch_power.configure = lambda p: (
    p.add_argument("file"), p.add_argument("--net", required=True),
    p.add_argument("--style", default="bar"), p.add_argument("--at", required=True))


@command("sch-info", "概要表示")
def sch_info(a):
    sch = io.load(a.file)
    print(f"シート: {sch.sheet.name} [{sch.sheet.size}] "
          f"grid={format_length(sch.grid)}")
    kinds: dict[str, int] = {}
    for o in sch.objects:
        kinds[o.KIND] = kinds.get(o.KIND, 0) + 1
    print("オブジェクト: " + ", ".join(f"{k}={v}" for k, v in sorted(kinds.items())))
    for c in sch.components:
        x, y = c.at
        print(f"  {c.designator:6} {c.libref:12} {c.comment:8} "
              f"fp={c.footprint:10} @({format_length(x)},{format_length(y)}) "
              f"pins={len(c.pins)}")
sch_info.configure = lambda p: p.add_argument("file")


@command("sch-netlist", "ネットリスト生成")
def sch_netlist(a):
    sch = io.load(a.file)
    nl = build_netlist(sch)
    if a.format == "json":
        print(json.dumps({n.name: ["%s.%s" % nd for nd in n.nodes]
                          for n in nl.nets}, indent=2, ensure_ascii=False))
    else:
        for n in nl.nets:
            print(f"({n.name}")
            for d, pin in n.nodes:
                print(f"  {d}-{pin}")
            print(")")
    if nl.unconnected_pins:
        print(f"# 未接続ピン: {len(nl.unconnected_pins)}", file=sys.stderr)
sch_netlist.configure = lambda p: (
    p.add_argument("file"),
    p.add_argument("--format", choices=["protel", "json"], default="protel"))


@command("proj-netlist", "ディレクトリ内の全シートを束ねたプロジェクトネットリスト")
def proj_netlist(a):
    sheets = {}
    for p in sorted(Path(a.dir).glob("*.schem.json")):
        sheets[p.stem.replace(".schem", "")] = io.load(p)
    if not sheets:
        print("回路図シート(*.schem.json)が見つかりません"); return
    pnl = combined_netlist(sheets)
    print(f"シート: {', '.join(pnl.sheets)}")
    for n in pnl.nets:
        print(f"({n.name}  [{','.join(n.sheets)}]")
        for nd in n.nodes:
            print(f"  {nd}")
        print(")")
    for i in pnl.issues:
        print(f"# {i}")
proj_netlist.configure = lambda p: p.add_argument("dir")


@command("sch-erc", "電気ルールチェック")
def sch_erc(a):
    issues = run_erc(io.load(a.file))
    if not issues:
        print("OK: 問題なし"); return
    print(f"{len(issues)} 件:")
    for i in issues:
        print(f"  - {i}")
    sys.exit(1)
sch_erc.configure = lambda p: p.add_argument("file")
