"""library.build — 部品スペック(ピン表+パッケージ)から Symbol/Footprint を生成.

公開API: PACKAGES, symbol_from_pins, build_part
依存:     core, schematic(Pin/PinType), pcb(Pad/PadShape), library(Symbol/Footprint)
不変条件: データシート起点のワークフロー用。ピン表とパッケージ寸法を与えれば
          回路図シンボル（ピン自動レイアウト）と PCB フットプリント（パッケージ生成器）を作る。
          パッケージ生成器は @PACKAGES.register で拡張（新パッケージ＝関数追加のみ）。

part spec (JSON) の形:
{
  "name": "NE555", "footprint": "DIP8",
  "package": {"type": "dip", "pins": 8, "pitch": 100, "row": 300, "pad": 60, "hole": 32},
  "pins": [{"number":"1","name":"GND","type":"power","side":"left"}, ...]
}
"""
from __future__ import annotations

from ..core import Registry, to_internal
from ..schematic import Pin, PinType
from ..pcb import Pad, PadShape
from .symbol import Symbol
from .footprint import Footprint

__all__ = ["PACKAGES", "symbol_from_pins", "build_part"]

PACKAGES = Registry("library.packages")


def _mil(v) -> int:
    return to_internal(float(v), "mil")


# ---- 回路図シンボル: ピン自動レイアウト ------------------------------------

def symbol_from_pins(name: str, pins: list, default_footprint: str = "",
                     pitch_mil: int = 100, lead_mil: int = 200,
                     width_mil: int = 600) -> Symbol:
    """ピン表から長方形シンボルを自動生成。

    pins: [{"number","name","type","side"?}]。side 省略時は前半=左/後半=右。
    左ピンは左辺で外向き(rotation=180)、右ピンは右辺で外向き(rotation=0)。
    """
    n = len(pins)
    sided = []
    for i, p in enumerate(pins):
        side = p.get("side") or ("left" if i < (n + 1) // 2 else "right")
        sided.append((side, p))
    left = [p for s, p in sided if s == "left"]
    right = [p for s, p in sided if s == "right"]
    pitch = _mil(pitch_mil); lead = _mil(lead_mil); W = _mil(width_mil)
    rows = max(len(left), len(right), 1)
    top = (rows - 1) * pitch          # 上端 y（上から下へ並べる）

    out: list = []
    for idx, p in enumerate(left):
        y = top - idx * pitch
        out.append(Pin(number=str(p["number"]), name=p.get("name", ""),
                       type=PinType(p.get("type", "passive")),
                       at=(0, y), rotation=180, length=lead))
    for idx, p in enumerate(right):
        y = top - idx * pitch
        out.append(Pin(number=str(p["number"]), name=p.get("name", ""),
                       type=PinType(p.get("type", "passive")),
                       at=(W, y), rotation=0, length=lead))
    return Symbol(name=name, default_footprint=default_footprint, pins=out)


# ---- フットプリント: パッケージ生成器（レジストリ拡張） --------------------

def _pad(num, x, y, pad_mil, hole_mil, rect=False, smd=False):
    sz = _mil(pad_mil)
    return Pad(name=str(num), at=(x, y), size=(sz, sz),
               shape=PadShape.RECT if rect else PadShape.ROUND,
               hole=0 if smd else _mil(hole_mil),
               layer="top" if smd else "multi")


@PACKAGES.register("dip")
def _dip(name: str, pkg: dict) -> Footprint:
    """2列スルーホール DIP。pin1 左上→左列を下へ→右列を下から上へ。"""
    n = int(pkg["pins"]); per = n // 2
    pitch = _mil(pkg.get("pitch", 100)); row = _mil(pkg.get("row", 300))
    padmil = pkg.get("pad", 60); hole = pkg.get("hole", 32)
    pads = []
    for i in range(per):                      # 左列(x=0) 上→下
        pads.append(_pad(i + 1, 0, -i * pitch, padmil, hole, rect=(i == 0)))
    for i in range(per):                      # 右列(x=row) 下→上
        pads.append(_pad(per + i + 1, row, -(per - 1 - i) * pitch, padmil, hole))
    return Footprint(name=name, description=f"DIP-{n}", pads=pads)


@PACKAGES.register("sip")
def _sip(name: str, pkg: dict) -> Footprint:
    """1列スルーホール SIP/ヘッダ(1列)。"""
    n = int(pkg["pins"]); pitch = _mil(pkg.get("pitch", 100))
    padmil = pkg.get("pad", 60); hole = pkg.get("hole", 32)
    pads = [_pad(i + 1, i * pitch, 0, padmil, hole, rect=(i == 0)) for i in range(n)]
    return Footprint(name=name, description=f"SIP-{n}", pads=pads)


@PACKAGES.register("header")
def _header(name: str, pkg: dict) -> Footprint:
    """2.54mm 等の多列ピンヘッダ。rows 列。"""
    n = int(pkg["pins"]); rows = int(pkg.get("rows", 2))
    pitch = _mil(pkg.get("pitch", 100)); rowsp = _mil(pkg.get("row", 100))
    padmil = pkg.get("pad", 60); hole = pkg.get("hole", 32)
    per = n // rows
    pads = []
    num = 1
    for c in range(per):
        for r in range(rows):
            pads.append(_pad(num, c * pitch, -r * rowsp, padmil, hole,
                             rect=(num == 1)))
            num += 1
    return Footprint(name=name, description=f"HDR-{n}", pads=pads)


@PACKAGES.register("soic")
def _soic(name: str, pkg: dict) -> Footprint:
    """SMD SOIC。pitch 既定 50mil、パッドは矩形。"""
    n = int(pkg["pins"]); per = n // 2
    pitch = _mil(pkg.get("pitch", 50)); row = _mil(pkg.get("row", 240))
    padw = pkg.get("pad", 30)
    pads = []
    top = (per - 1) * pitch // 2
    for i in range(per):                      # 左列
        y = top - i * pitch
        pads.append(Pad(name=str(i + 1), at=(0, y),
                        size=(_mil(padw), _mil(20)), shape=PadShape.RECT,
                        hole=0, layer="top"))
    for i in range(per):                      # 右列(下→上)
        y = top - (per - 1 - i) * pitch
        pads.append(Pad(name=str(per + i + 1), at=(row, y),
                        size=(_mil(padw), _mil(20)), shape=PadShape.RECT,
                        hole=0, layer="top"))
    return Footprint(name=name, description=f"SOIC-{n}", pads=pads)


# ---- 統合 -----------------------------------------------------------------

def build_part(spec: dict) -> tuple:
    """part spec → (Symbol, Footprint)。"""
    name = spec["name"]
    fp_name = spec.get("footprint") or name
    symbol = symbol_from_pins(name, spec.get("pins", []), default_footprint=fp_name)
    pkg = spec.get("package")
    if not pkg:
        raise ValueError(f"{name}: package 未指定")
    gen = PACKAGES.get(pkg["type"])
    footprint = gen(fp_name, pkg)
    return symbol, footprint
