"""cli.commands.lib_cmds — 部品ライブラリのコマンド.

公開: lib-build / lib-show
依存: library, cli.framework
"""
from __future__ import annotations

import json
from pathlib import Path

from ...core import format_length as fl
from ... import library as lib_mod
from ..framework import command


@command("lib-build", "部品スペック(JSON)からライブラリを生成")
def lib_build(a):
    specs = json.loads(Path(a.spec).read_text(encoding="utf-8"))
    if isinstance(specs, dict):
        specs = [specs]
    lib = lib_mod.load(a.out) if (a.append and Path(a.out).exists()) else lib_mod.Library()
    for spec in specs:
        sym, fp = lib_mod.build_part(spec)
        lib.add_symbol(sym); lib.add_footprint(fp)
        print(f"生成: {sym.name} (pins={len(sym.pins)}, pads={len(fp.pads)})")
    lib_mod.save(lib, a.out)
    print(f"ライブラリ保存 -> {a.out}")
lib_build.configure = lambda p: (
    p.add_argument("spec", help="part spec JSON（単体 or 配列）"),
    p.add_argument("--out", required=True, help="出力ライブラリ JSON"),
    p.add_argument("--append", action="store_true", help="既存ライブラリに追記"))


@command("lib-show", "ライブラリの内容を表示")
def lib_show(a):
    lib = lib_mod.load(a.file)
    print(f"シンボル: {len(lib.symbols)}  フットプリント: {len(lib.footprints)}")
    for s in lib.symbols.values():
        print(f"\n[Symbol] {s.name}  (fp={s.default_footprint})")
        for p in s.pins:
            print(f"  pin {p.number:>3} {p.name:<8} {p.type.value:<8} "
                  f"@({fl(p.at[0])},{fl(p.at[1])}) rot={p.rotation}")
    for f in lib.footprints.values():
        print(f"\n[Footprint] {f.name}  ({f.description})")
        for pad in f.pads:
            kind = "SMD" if pad.is_smd else f"THT h={fl(pad.hole)}"
            print(f"  pad {pad.name:>3} @({fl(pad.at[0])},{fl(pad.at[1])}) "
                  f"{pad.shape.value} {kind}")
lib_show.configure = lambda p: p.add_argument("file")
