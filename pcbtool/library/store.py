"""library.store — JSON 部品ライブラリの読込・検索・統合.

公開API: FORMAT, Library, load, save, builtin
依存:     core, library.symbol, library.footprint
不変条件: 1 ライブラリファイル = symbols[] + footprints[]。名前で検索する。
          複数ライブラリは merge() で統合（名前衝突は後勝ちで上書き、警告は呼び出し側）。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from ..core import FormatError, to_internal
from .symbol import Symbol
from .footprint import Footprint

__all__ = ["FORMAT", "Library", "load", "save", "builtin"]

FORMAT = "pcbtool.library"


@dataclass
class Library:
    symbols: dict = field(default_factory=dict)      # name -> Symbol
    footprints: dict = field(default_factory=dict)   # name -> Footprint

    def add_symbol(self, s: Symbol) -> Symbol:
        self.symbols[s.name] = s; return s

    def add_footprint(self, f: Footprint) -> Footprint:
        self.footprints[f.name] = f; return f

    def symbol(self, name: str) -> Symbol:
        if name not in self.symbols:
            raise FormatError(f"シンボル未登録: {name!r}")
        return self.symbols[name]

    def footprint(self, name: str) -> Footprint:
        if name not in self.footprints:
            raise FormatError(f"フットプリント未登録: {name!r}")
        return self.footprints[name]

    def merge(self, other: "Library") -> "Library":
        self.symbols.update(other.symbols)
        self.footprints.update(other.footprints)
        return self

    def to_dict(self) -> dict:
        return {"format": FORMAT,
                "symbols": [s.to_dict() for s in self.symbols.values()],
                "footprints": [f.to_dict() for f in self.footprints.values()]}


def from_dict(d: dict) -> Library:
    if d.get("format") != FORMAT:
        raise FormatError(f"未対応フォーマット: {d.get('format')!r}")
    lib = Library()
    for s in d.get("symbols", []):
        lib.add_symbol(Symbol.from_dict(s))
    for f in d.get("footprints", []):
        lib.add_footprint(Footprint.from_dict(f))
    return lib


def load(path) -> Library:
    return from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def save(lib: Library, path) -> None:
    Path(path).write_text(json.dumps(lib.to_dict(), indent=2, ensure_ascii=False),
                          encoding="utf-8")


def builtin() -> Library:
    """最小の組み込みライブラリ（抵抗・コンデンサ）。テンプレ/動作確認用。"""
    from ..schematic import Pin, PinType
    from ..pcb import Pad, PadShape
    m = lambda v: to_internal(v, "mil")
    lib = Library()

    # 2端子受動部品の回路図シンボル（横配置）
    def two_pin_symbol(name, fp):
        return Symbol(name=name, default_footprint=fp, pins=[
            Pin("1", "", PinType.PASSIVE, at=(0, 0), rotation=180, length=m(100)),
            Pin("2", "", PinType.PASSIVE, at=(m(300), 0), rotation=0, length=m(100)),
        ])
    lib.add_symbol(two_pin_symbol("RES", "AXIAL0.3"))
    lib.add_symbol(two_pin_symbol("CAP", "RAD0.1"))

    # AXIAL0.3 フットプリント（THT, 300mil ピッチ）
    def two_pad_fp(name, pitch):
        pad = lambda n, x: Pad(name=n, at=(x, 0), size=(m(60), m(60)),
                               shape=PadShape.ROUND, hole=m(32), layer="multi")
        return Footprint(name=name, pads=[pad("1", 0), pad("2", m(pitch))])
    lib.add_footprint(two_pad_fp("AXIAL0.3", 300))
    lib.add_footprint(two_pad_fp("RAD0.1", 100))
    return lib
