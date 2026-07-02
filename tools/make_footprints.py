#!/usr/bin/env python3
"""make_footprints — 標準フットプリント一式 + 配線デモ基板を生成する.

公開API: build_library, build_demo, main
依存:     pcbtool.core(to_internal), pcbtool.pcb(Pad/PadShape/Track/Arc/Text/Board/...)
          pcbtool.library(Footprint/Library/save)
不変条件: 寸法・座標はすべて内部単位(ナノメートル)の整数。座標計算は整数除算(//)で行い
          浮動小数点誤差を持ち込まない。回転は 0/90/180/270 のみを使用し、向きが異なる
          パッド配置はサイズを入れ替えるのではなく `rot=90` で表現する（向きの意味を保つ）。
          SMD は top 層、THT は multi 層。
          シルクは top_silk 層に部品ローカル座標で配置。テキストの `{REF}` `{VAL}` は
          配置時に designator / value に置換される（scene 側で処理）。

シルクの構成（標準）:
  - 部品外形 = Track 4 本の矩形
  - Pin 1 マーカー = Arc（小円）または角の chamfer
  - REF テキスト = "{REF}" の Text、外形の上 (Y+) 側
  - VAL テキスト = "{VAL}" の Text、外形の下 (Y-) 側

出力:
  examples/footprints.lib.json   DIP/SOIC/QFP/BGA/QFN/SO/SOT/MSOP/TSSOP/passives/headers
  examples/demo_board.pcb.json   配置済み + ネット結線（ライブ配線観察用）
"""
from __future__ import annotations

from pathlib import Path

from pcbtool.core import to_internal
from pcbtool.pcb import (Pad, PadShape, Track, Arc, Text, Board, LayerStack,
                          io as pcb_io)
from pcbtool.library import Footprint, Library, save as lib_save

__all__ = ["build_library", "build_demo", "main"]

ROOT = Path(__file__).resolve().parent.parent

# シルクの線幅・テキスト高（一括変更しやすいよう定数化）
SILK_W = to_internal(6, "mil")          # 約 0.15mm
SILK_TEXT_H = to_internal(40, "mil")    # 約 1mm
PIN1_R = to_internal(15, "mil")         # Pin1 ドット半径 ~0.4mm


def MM(v: float) -> int:
    """mm → 内部単位nm（整数）。"""
    return to_internal(v, "mm")


def MIL(v: float) -> int:
    """mil → 内部単位nm（整数）。"""
    return to_internal(v, "mil")


# ----------------------------- ヘルパ -------------------------------------
def _pad(name, x: int, y: int, w: int, h: int, *,
         shape: PadShape = PadShape.ROUND, hole: int = 0,
         layer: str = "top", rot: int = 0) -> Pad:
    """1パッドを構築（座標・寸法は nm の整数）。"""
    return Pad(name=str(name), at=(int(x), int(y)), size=(int(w), int(h)),
               shape=shape, hole=hole, layer=layer, rotation=rot)


# ----------------------------- シルクヘルパ ------------------------------
def silk_rect(w: int, h: int, *, cx: int = 0, cy: int = 0) -> list:
    """中心 (cx,cy) 寸法 (w,h) の矩形シルク（Track 4 本）。"""
    x0, y0 = cx - w // 2, cy - h // 2
    x1, y1 = cx + w // 2, cy + h // 2
    return [
        Track(start=(x0, y0), end=(x1, y0), width=SILK_W, layer="top_silk"),
        Track(start=(x1, y0), end=(x1, y1), width=SILK_W, layer="top_silk"),
        Track(start=(x1, y1), end=(x0, y1), width=SILK_W, layer="top_silk"),
        Track(start=(x0, y1), end=(x0, y0), width=SILK_W, layer="top_silk"),
    ]


def silk_pin1_dot(x: int, y: int, r: int = PIN1_R) -> Arc:
    """Pin 1 識別のための小円ドット（実線円弧）。"""
    return Arc(center=(x, y), radius=r, start_angle=0.0, end_angle=360.0,
               width=SILK_W, layer="top_silk")


def silk_chamfer_corner(w: int, h: int, cut: int) -> list:
    """矩形左上の角を斜めに切るシルク（Pin 1 を chamfer で示す代替）。"""
    x0, y0 = -w // 2, -h // 2
    x1, y1 = w // 2, h // 2
    # 左上を斜めに: (x0, y1-cut)→(x0+cut, y1)
    return [
        Track(start=(x0, y0), end=(x1, y0), width=SILK_W, layer="top_silk"),
        Track(start=(x1, y0), end=(x1, y1), width=SILK_W, layer="top_silk"),
        Track(start=(x1, y1), end=(x0 + cut, y1), width=SILK_W, layer="top_silk"),
        Track(start=(x0 + cut, y1), end=(x0, y1 - cut), width=SILK_W, layer="top_silk"),
        Track(start=(x0, y1 - cut), end=(x0, y0), width=SILK_W, layer="top_silk"),
    ]


def silk_ref(top_y: int) -> Text:
    """部品上部に Designator (REF) を置く。"""
    return Text(text="{REF}", at=(0, top_y + SILK_TEXT_H),
                height=SILK_TEXT_H, layer="top_silk")


def silk_value(bottom_y: int) -> Text:
    """部品下部に Value/型番 (VAL) を置く。"""
    return Text(text="{VAL}", at=(0, bottom_y - SILK_TEXT_H),
                height=SILK_TEXT_H, layer="top_silk")


def standard_silk(outline_w: int, outline_h: int, *,
                  pin1_pos=None, pin1_dot: bool = True) -> list:
    """標準シルクセット: 矩形外形 + Pin1 ドット + REF/VAL テキスト。

    pin1_pos: (x, y) を指定すると Pin1 ドットをその位置に置く。
              None なら矩形左上の少し外側に置く。pin1_dot=False で省略。"""
    out = silk_rect(outline_w, outline_h)
    if pin1_dot:
        if pin1_pos is None:
            margin = SILK_W * 3
            pin1_pos = (-outline_w // 2 - margin, outline_h // 2 + margin)
        out.append(silk_pin1_dot(*pin1_pos))
    out.append(silk_ref(outline_h // 2))
    out.append(silk_value(-outline_h // 2))
    return out


# ----------------------------- 生成関数: THT 系 ----------------------------
def dip(pins: int, row_mil: int = 300, name: str | None = None) -> Footprint:
    """2列 THT (ピッチ100mil)。pin1=角ランドで方向表示 + シルク。"""
    per = pins // 2
    pitch = MIL(100)
    row = MIL(row_mil)
    pd = MIL(60)
    hole = MIL(32)
    y0 = (per - 1) * pitch // 2
    pads: list = []
    for k in range(per):                           # 左列: 上→下 (pin 1..per)
        n = k + 1
        shape = PadShape.RECT if n == 1 else PadShape.ROUND
        pads.append(_pad(n, -row // 2, y0 - k * pitch, pd, pd,
                         shape=shape, hole=hole, layer="multi"))
    for k in range(per):                           # 右列: 下→上
        pads.append(_pad(per + k + 1, row // 2, -y0 + k * pitch, pd, pd,
                         hole=hole, layer="multi"))
    # シルク: パッド外側のやや余裕ある矩形
    silk_w = row + MIL(80)
    silk_h = (per - 1) * pitch + MIL(150)
    silk = standard_silk(silk_w, silk_h,
                         pin1_pos=(-row // 2 - MIL(50), y0 + MIL(30)))
    return Footprint(name or f"DIP-{pins}", f"DIP {pins}pin {row_mil}mil THT",
                     pads, silk)


def axial(span_mil: int = 300, name: str = "AXIAL0.3") -> Footprint:
    pd = MIL(64)
    hole = MIL(32)
    s = MIL(span_mil)
    pads = [_pad(1, -s // 2, 0, pd, pd, hole=hole, layer="multi"),
            _pad(2,  s // 2, 0, pd, pd, hole=hole, layer="multi")]
    # シルク: 2 つの円 (端子) + 中央の楕円体本体
    body_w = s - MIL(100)
    body_h = MIL(120)
    silk = silk_rect(body_w, body_h)
    silk += [
        Track(start=(-s // 2 + pd // 2, 0), end=(-body_w // 2, 0),
              width=SILK_W, layer="top_silk"),
        Track(start=(body_w // 2, 0), end=(s // 2 - pd // 2, 0),
              width=SILK_W, layer="top_silk"),
        silk_ref(body_h // 2),
        silk_value(-body_h // 2),
    ]
    return Footprint(name, f"軸形2端子 {span_mil}mil", pads, silk)


def header(n: int, name: str | None = None) -> Footprint:
    pitch = MIL(100)
    pd = MIL(64)
    hole = MIL(35)
    x0 = (n - 1) * pitch // 2
    pads: list = []
    for i in range(n):
        shape = PadShape.RECT if i == 0 else PadShape.ROUND
        pads.append(_pad(i + 1, -x0 + i * pitch, 0, pd, pd,
                         shape=shape, hole=hole, layer="multi"))
    silk_w = n * pitch + MIL(20)
    silk_h = MIL(120)
    silk = standard_silk(silk_w, silk_h,
                         pin1_pos=(-x0 - MIL(50), silk_h // 2 + MIL(30)))
    return Footprint(name or f"HDR1x{n}", f"ピンヘッダ 1x{n} 100mil", pads, silk)


def to220(name: str = "TO-220-3") -> Footprint:
    """3 端子 TO-220 縦置き、ピッチ 100mil、ヒートシンク タブを矩形シルクで示す。"""
    pitch = MIL(100)
    pd = MIL(80); hole = MIL(36)
    pads = [_pad(1, -pitch, 0, pd, pd, hole=hole, layer="multi"),
            _pad(2,      0, 0, pd, pd, hole=hole, layer="multi"),
            _pad(3,  pitch, 0, pd, pd, hole=hole, layer="multi")]
    # シルク: 本体 (~10x6mm) + リード
    body_w = MM(10)
    body_h = MM(6)
    silk = silk_rect(body_w, body_h, cx=0, cy=body_h // 2 + MIL(80))
    silk += [
        silk_ref(body_h + MIL(120)),
        silk_value(-MIL(60)),
        silk_pin1_dot(-pitch - MIL(60), MIL(60), r=MIL(10)),
    ]
    return Footprint(name, "TO-220 (3pin)", pads, silk)


def to252(name: str = "TO-252") -> Footprint:
    """DPAK (SMD TO-252)。ドレイン大パッド + 2 端子。"""
    p_w, p_h = MM(0.7), MM(1.4)
    drain_w, drain_h = MM(6.0), MM(6.0)
    pitch = MM(2.3)
    pads = [
        _pad(1, -pitch, -MM(2.5), p_w, p_h, shape=PadShape.RECT),
        _pad(2,      0,  MM(2.5), drain_w, drain_h, shape=PadShape.RECT),  # 中央=タブ
        _pad(3,  pitch, -MM(2.5), p_w, p_h, shape=PadShape.RECT),
    ]
    silk = standard_silk(MM(7), MM(7))
    return Footprint(name, "TO-252 (DPAK)", pads, silk)


# ----------------------------- SMD 4 辺系 (QFP/QFN) -----------------------
def qfp(pins: int, pitch_mm: float = 0.8, span_mm: float = 12.0,
        name: str | None = None) -> Footprint:
    """4辺 SMD。長辺は常に外向きに固定し、上下辺は rot=90 で向きを表現する。"""
    per = pins // 4
    pitch = MM(pitch_mm)
    span = MM(span_mm)
    pl = MM(max(0.9, pitch_mm * 1.8))              # 長辺(外向き)
    pw = MM(max(0.25, pitch_mm * 0.55))            # 短辺(ピッチ方向)
    off = (per - 1) * pitch // 2
    pads: list = []
    n = 1
    for k in range(per):                           # 左辺
        pads.append(_pad(n, -span // 2, off - k * pitch, pl, pw,
                         shape=PadShape.RECT, rot=0)); n += 1
    for k in range(per):                           # 下辺
        pads.append(_pad(n, -off + k * pitch, -span // 2, pl, pw,
                         shape=PadShape.RECT, rot=90)); n += 1
    for k in range(per):                           # 右辺
        pads.append(_pad(n, span // 2, -off + k * pitch, pl, pw,
                         shape=PadShape.RECT, rot=0)); n += 1
    for k in range(per):                           # 上辺
        pads.append(_pad(n, off - k * pitch, span // 2, pl, pw,
                         shape=PadShape.RECT, rot=90)); n += 1
    # シルク: パッドの内側に矩形（本体）+ Pin1 ドット
    body = span - MM(1.5)
    silk = silk_rect(body, body)
    pin1_x = -span // 2 + MM(0.3)
    pin1_y = off + MM(0.6)
    silk += [silk_pin1_dot(pin1_x, pin1_y),
             silk_ref(span // 2 + MIL(40)),
             silk_value(-span // 2 - MIL(40))]
    return Footprint(name or f"QFP-{pins}",
                     f"QFP {pins}pin {pitch_mm}mm/{span_mm}mm", pads, silk)


def qfn(pins: int, pitch_mm: float = 0.5, size_mm: float = 5.0,
        name: str | None = None) -> Footprint:
    """QFN: パッドが本体エッジ近くにある。4辺均等。中央放熱パッドは省略。"""
    per = pins // 4
    pitch = MM(pitch_mm)
    size = MM(size_mm)
    pl = MM(max(0.35, pitch_mm * 0.7))
    pw = MM(max(0.20, pitch_mm * 0.45))
    inset = MM(0.25)                            # エッジから内側
    off = (per - 1) * pitch // 2
    edge = size // 2 - inset
    pads: list = []
    n = 1
    for k in range(per):
        pads.append(_pad(n, -edge, off - k * pitch, pl, pw,
                         shape=PadShape.RECT)); n += 1
    for k in range(per):
        pads.append(_pad(n, -off + k * pitch, -edge, pl, pw,
                         shape=PadShape.RECT, rot=90)); n += 1
    for k in range(per):
        pads.append(_pad(n, edge, -off + k * pitch, pl, pw,
                         shape=PadShape.RECT)); n += 1
    for k in range(per):
        pads.append(_pad(n, off - k * pitch, edge, pl, pw,
                         shape=PadShape.RECT, rot=90)); n += 1
    silk = silk_rect(size, size)
    silk += [silk_pin1_dot(-size // 2 - MM(0.3), size // 2 + MM(0.3), r=MM(0.2)),
             silk_ref(size // 2 + MIL(60)),
             silk_value(-size // 2 - MIL(60))]
    return Footprint(name or f"QFN-{pins}",
                     f"QFN {pins}pin {pitch_mm}mm/{size_mm}mm", pads, silk)


# ----------------------------- SMD 2 辺系 (SOIC/SO/TSSOP/MSOP) ------------
def soic_like(pins: int, *, pitch_mm: float, span_mm: float, pl_mm: float,
              pw_mm: float, name: str, body_mm: float | None = None,
              desc: str = "") -> Footprint:
    """2 辺 (左右) SMD 共通ジェネレータ。pl=長辺(外向き), pw=短辺(ピッチ方向)。"""
    per = pins // 2
    pitch = MM(pitch_mm)
    span = MM(span_mm)
    pl = MM(pl_mm); pw = MM(pw_mm)
    y0 = (per - 1) * pitch // 2
    pads: list = []
    for k in range(per):                           # 左列
        pads.append(_pad(k + 1, -span // 2, y0 - k * pitch, pl, pw,
                         shape=PadShape.RECT))
    for k in range(per):                           # 右列
        pads.append(_pad(per + k + 1, span // 2, -y0 + k * pitch, pl, pw,
                         shape=PadShape.RECT))
    body_w = MM(body_mm if body_mm else max(pitch_mm * 2.5, 2.0))
    body_h = (per - 1) * pitch + MM(max(0.8, pitch_mm * 1.2))
    silk = silk_rect(body_w, body_h)
    silk += [silk_pin1_dot(-body_w // 2 - MM(0.3), y0 + MM(0.3), r=MM(0.2)),
             silk_ref(body_h // 2 + MIL(40)),
             silk_value(-body_h // 2 - MIL(40))]
    return Footprint(name, desc or name, pads, silk)


def soic(pins: int, pitch_mm: float = 1.27, span_mm: float = 5.2,
         name: str | None = None) -> Footprint:
    return soic_like(pins, pitch_mm=pitch_mm, span_mm=span_mm,
                     pl_mm=1.55, pw_mm=0.6,
                     name=name or f"SOIC-{pins}",
                     body_mm=3.9,
                     desc=f"SOIC {pins}pin {pitch_mm}mm")


def tssop(pins: int, pitch_mm: float = 0.65, span_mm: float = 6.4,
          name: str | None = None) -> Footprint:
    return soic_like(pins, pitch_mm=pitch_mm, span_mm=span_mm,
                     pl_mm=1.2, pw_mm=0.4,
                     name=name or f"TSSOP-{pins}",
                     body_mm=4.4,
                     desc=f"TSSOP {pins}pin {pitch_mm}mm")


def msop(pins: int = 8, pitch_mm: float = 0.65, span_mm: float = 4.9,
         name: str | None = None) -> Footprint:
    return soic_like(pins, pitch_mm=pitch_mm, span_mm=span_mm,
                     pl_mm=1.05, pw_mm=0.4,
                     name=name or f"MSOP-{pins}",
                     body_mm=3.0,
                     desc=f"MSOP {pins}pin {pitch_mm}mm")


# ----------------------------- BGA ----------------------------------------
def bga(rows: int, cols: int, pitch_mm: float = 0.8, ball_mm: float = 0.4,
        name: str | None = None) -> Footprint:
    """格子配列 SMD（ボール=丸パッド）。名前は A1.. (JEDEC流: I,O,Q,S,X,Z除外)。"""
    pitch = MM(pitch_mm)
    ball = MM(ball_mm)
    letters = "ABCDEFGHJKLMNPRTUVWY"
    x0 = (cols - 1) * pitch // 2
    y0 = (rows - 1) * pitch // 2
    pads: list = []
    for r in range(rows):
        for c in range(cols):
            pads.append(_pad(f"{letters[r]}{c + 1}",
                             -x0 + c * pitch, y0 - r * pitch, ball, ball,
                             shape=PadShape.ROUND, layer="top"))
    # シルク: 本体 (ボール格子 + 余白)
    body_w = cols * pitch + MM(0.6)
    body_h = rows * pitch + MM(0.6)
    silk = silk_rect(body_w, body_h)
    silk += [silk_pin1_dot(-body_w // 2 - MM(0.3), body_h // 2 + MM(0.3), r=MM(0.2)),
             silk_ref(body_h // 2 + MIL(50)),
             silk_value(-body_h // 2 - MIL(50))]
    return Footprint(name or f"BGA-{rows * cols}",
                     f"BGA {rows}x{cols} {pitch_mm}mm", pads, silk)


# ----------------------------- 受動 (R/C) ---------------------------------
def chip(name: str, *, gap_mm: float, pw_mm: float, ph_mm: float,
         body_w_mm: float, body_h_mm: float, desc: str) -> Footprint:
    """2 端子チップ。gap=パッド中心間距離、body= 部品本体（シルク矩形）寸法。"""
    g = MM(gap_mm); w = MM(pw_mm); h = MM(ph_mm)
    pads = [_pad(1, -g // 2, 0, w, h, shape=PadShape.RECT),
            _pad(2,  g // 2, 0, w, h, shape=PadShape.RECT)]
    # シルクは細めの矩形（パッド端と被らないよう本体寸法そのまま）
    silk = silk_rect(MM(body_w_mm), MM(body_h_mm))
    silk += [silk_ref(MM(body_h_mm) // 2 + MIL(40)),
             silk_value(-MM(body_h_mm) // 2 - MIL(40))]
    return Footprint(name, desc, pads, silk)


def chip_r0402() -> Footprint:
    return chip("R0402", gap_mm=0.9, pw_mm=0.5, ph_mm=0.6,
                body_w_mm=1.0, body_h_mm=0.5, desc="チップ 0402")


def chip_r0603() -> Footprint:
    return chip("R0603", gap_mm=1.4, pw_mm=0.8, ph_mm=0.9,
                body_w_mm=1.6, body_h_mm=0.8, desc="チップ 0603")


def chip_r0805() -> Footprint:
    return chip("R0805", gap_mm=1.9, pw_mm=1.0, ph_mm=1.3,
                body_w_mm=2.0, body_h_mm=1.25, desc="チップ 0805")


def chip_r1206() -> Footprint:
    return chip("R1206", gap_mm=2.5, pw_mm=1.0, ph_mm=1.7,
                body_w_mm=3.2, body_h_mm=1.6, desc="チップ 1206")


def chip_r1210() -> Footprint:
    return chip("R1210", gap_mm=2.5, pw_mm=1.0, ph_mm=2.7,
                body_w_mm=3.2, body_h_mm=2.5, desc="チップ 1210")


def chip_r2010() -> Footprint:
    return chip("R2010", gap_mm=4.0, pw_mm=1.4, ph_mm=2.7,
                body_w_mm=5.0, body_h_mm=2.5, desc="チップ 2010")


def chip_r2512() -> Footprint:
    return chip("R2512", gap_mm=5.0, pw_mm=1.4, ph_mm=3.4,
                body_w_mm=6.3, body_h_mm=3.2, desc="チップ 2512")


def chip_c0603() -> Footprint:
    return chip("C0603", gap_mm=1.5, pw_mm=0.8, ph_mm=0.9,
                body_w_mm=1.6, body_h_mm=0.8, desc="セラコン 0603")


# ----------------------------- SOT / TO-XX --------------------------------
def sot23() -> Footprint:
    p = MM(0.95); x = MM(1.1); w = MM(0.6); h = MM(0.9)
    pads = [_pad(1, -x, -p, w, h, shape=PadShape.RECT),
            _pad(2, -x,  p, w, h, shape=PadShape.RECT),
            _pad(3,  x,  0, w, h, shape=PadShape.RECT)]
    silk = silk_rect(MM(2.9), MM(1.6))
    silk += [silk_ref(MIL(50) + MM(0.8)), silk_value(-MIL(50) - MM(0.8))]
    return Footprint("SOT-23", "SOT-23 3pin", pads, silk)


def sot89() -> Footprint:
    """SOT-89: 4 端子 (1 つは中央放熱タブ)。"""
    w = MM(0.6); h = MM(1.7)
    pads = [_pad(1, -MM(1.5), -MM(0.9), w, h, shape=PadShape.RECT),
            _pad(2,        0, -MM(0.9), w, h, shape=PadShape.RECT),
            _pad(3,  MM(1.5), -MM(0.9), w, h, shape=PadShape.RECT),
            _pad(4,        0,  MM(0.9), MM(1.8), MM(1.2), shape=PadShape.RECT)]
    silk = silk_rect(MM(4.5), MM(2.5))
    silk += [silk_ref(MM(1.7)), silk_value(-MM(1.7))]
    return Footprint("SOT-89", "SOT-89 4pin", pads, silk)


def ssop(pins: int, pitch_mm: float = 0.65, span_mm: float = 7.8,
         body_w_mm: float = 5.3, name: str | None = None) -> Footprint:
    """SSOP (狭ピッチ SOIC)。FT232RL は SSOP-28 (0.65mm pitch)。"""
    return soic_like(pins, pitch_mm=pitch_mm, span_mm=span_mm,
                     pl_mm=1.5, pw_mm=0.42,
                     name=name or f"SSOP-{pins}",
                     body_mm=body_w_mm,
                     desc=f"SSOP {pins}pin {pitch_mm}mm")


def dsub9(name: str = "DSUB-9", female: bool = True) -> Footprint:
    """DE-9 (D-SUB 9) スルーホール直立タイプ.

    2 列 (上 5 + 下 4)。コラム間ピッチ 2.84mm、行ピッチ 2.77mm の業界標準。
    両側に金具固定用の穴 (3.2mm) 2 個。シルクは D 字型外形。"""
    # ピンの座標 (mm)。標準的な DE-9F (メス) コネクタ寸法
    col = 2.84            # 隣ピンとの X 間隔
    row = 2.77            # 上下行間 Y 間隔
    pd = MIL(60); hole = MIL(40)
    # 上段 5 ピン: 1,2,3,4,5 (左から)
    # 下段 4 ピン: 6,7,8,9 (左から、上段の間)
    pads: list = []
    for i in range(5):
        x = MM(-col * 2 + col * i)
        y = MM(row / 2)
        pads.append(_pad(i + 1, x, y, pd, pd, hole=hole, layer="multi",
                         shape=PadShape.RECT if i == 0 else PadShape.ROUND))
    for i in range(4):
        x = MM(-col * 1.5 + col * i)
        y = MM(-row / 2)
        pads.append(_pad(6 + i, x, y, pd, pd, hole=hole, layer="multi"))
    # 金具固定穴 (機構穴 = NPTH。電気接続しない)
    fix_x = MM(12.5)            # ピン中心から外側 12.5mm 程度
    fix_hole = MM(3.2)          # M3 用
    fix_pad = MM(4.5)
    p_m1 = _pad("M1", -fix_x, 0, fix_pad, fix_pad, hole=fix_hole, layer="multi")
    p_m1.plated = False
    p_m2 = _pad("M2",  fix_x, 0, fix_pad, fix_pad, hole=fix_hole, layer="multi")
    p_m2.plated = False
    pads.append(p_m1)
    pads.append(p_m2)
    # シルク: D 字型 (右が丸い)
    silk_w = MM(30); silk_h = MM(8)
    silk: list = silk_rect(silk_w, silk_h)
    # D 形の "曲がった" 側を弧で示す (右端より少し内側に配置)
    silk.append(Arc(center=(MM(13), 0),                 # 矩形右端 (=15) より 2mm 内側
                    radius=MM(3), start_angle=-90, end_angle=90,
                    width=SILK_W, layer="top_silk"))
    silk += [silk_ref(silk_h // 2 + MIL(40)),
             silk_value(-silk_h // 2 - MIL(40))]
    desc = "DSUB-9 メス(THT)" if female else "DSUB-9 オス(THT)"
    return Footprint(name, desc, pads, silk)


def usb_mini_b(name: str = "USB-Mini-B") -> Footprint:
    """USB Mini-B SMD コネクタ簡略版。5 信号 + 4 シェル固定パッド."""
    # 5 信号ピン (右側、SMD、0.8mm pitch)
    sig_w = MM(0.4); sig_h = MM(2.0); sig_pitch = MM(0.8)
    pads: list = []
    for i in range(5):
        # ピン 1 が一番下、5 が一番上 (Mini-B の典型配置)
        y = MM(-sig_pitch * 2 / 1000) + i * sig_pitch     # 中央揃え
        y = (i - 2) * sig_pitch
        pads.append(_pad(i + 1, MM(3.2), y, sig_w, sig_h,
                         shape=PadShape.RECT))
    # シェル固定用 (THT、4 角)
    sx = MM(2.5); sy = MM(2.5)
    shell_pad = MM(1.5); shell_hole = MM(0.9)
    pads.append(_pad("S1", -sx, -sy, shell_pad, shell_pad,
                     hole=shell_hole, layer="multi"))
    pads.append(_pad("S2",  sx, -sy, shell_pad, shell_pad,
                     hole=shell_hole, layer="multi"))
    pads.append(_pad("S3", -sx,  sy, shell_pad, shell_pad,
                     hole=shell_hole, layer="multi"))
    pads.append(_pad("S4",  sx,  sy, shell_pad, shell_pad,
                     hole=shell_hole, layer="multi"))
    silk = silk_rect(MM(7), MM(6))
    silk += [silk_ref(MM(3.5)), silk_value(-MM(3.5))]
    return Footprint(name, "USB Mini-B (SMD 簡略版)", pads, silk)


def led_0805() -> Footprint:
    """LED 0805。極性表示シルク + カソード側マーカー付き."""
    g = MM(1.9); w = MM(1.0); h = MM(1.3)
    pads = [_pad(1, -g // 2, 0, w, h, shape=PadShape.RECT),    # アノード
            _pad(2,  g // 2, 0, w, h, shape=PadShape.RECT)]    # カソード
    # シルク矩形 + カソード側に "−" マーク (短い縦線)
    silk = silk_rect(MM(2.0), MM(1.25))
    silk.append(Track(start=(MM(0.6), MM(-0.5)), end=(MM(0.6), MM(0.5)),
                      width=SILK_W, layer="top_silk"))
    silk += [silk_ref(MM(0.9)), silk_value(-MM(0.9))]
    return Footprint("LED-0805", "LED 0805 (極性マーカー付き)", pads, silk)


def mount_hole(diameter_mm: float = 3.2, name: str | None = None) -> Footprint:
    """機構穴 (M3 取付用)。NPTH (メッキなしスルーホール)。電気接続なし。"""
    hole = MM(diameter_mm)
    annular = MM(diameter_mm + 1.0)        # 穴 + 余白
    p = _pad("1", 0, 0, annular, annular, hole=hole, layer="multi")
    p.plated = False
    pads = [p]
    silk: list = []
    # 穴のまわりに +字マーカー
    r = annular // 2 + MIL(20)
    silk += [
        Track(start=(-r, 0), end=(r, 0), width=SILK_W, layer="top_silk"),
        Track(start=(0, -r), end=(0, r), width=SILK_W, layer="top_silk"),
    ]
    return Footprint(name or f"MOUNT-M{int(diameter_mm)}",
                     f"取付穴 φ{diameter_mm}mm", pads, silk)


def sot223() -> Footprint:
    p = MM(2.3); x = MM(3.1)
    pads = [_pad(1, -p, -MM(2.5), MM(1.0), MM(2.0), shape=PadShape.RECT),
            _pad(2,  0, -MM(2.5), MM(1.0), MM(2.0), shape=PadShape.RECT),
            _pad(3,  p, -MM(2.5), MM(1.0), MM(2.0), shape=PadShape.RECT),
            _pad(4,  0,  MM(2.5), MM(3.6), MM(2.0), shape=PadShape.RECT)]
    silk = silk_rect(MM(7), MM(4.5))
    silk += [silk_ref(MM(3)), silk_value(-MM(3))]
    return Footprint("SOT-223", "SOT-223 4pin", pads, silk)


# ----------------------------- 組み立て ---------------------------------
def build_library() -> Library:
    lib = Library()
    fps = [
        # THT
        dip(8), dip(14), dip(16), dip(20, row_mil=300), dip(28, row_mil=600),
        dip(40, row_mil=600),
        axial(300), axial(400, "AXIAL0.4"),
        header(2), header(4), header(8), header(10),
        to220(),
        # SMD 4-side
        qfp(32, 0.8, 9.0), qfp(40, 0.8, 10.0), qfp(44, 0.8, 12.0),
        qfp(64, 0.5, 12.0), qfp(80, 0.5, 14.0), qfp(100, 0.5, 16.0),
        qfn(16, 0.5, 4.0), qfn(32, 0.5, 5.0), qfn(48, 0.5, 7.0),
        # SMD 2-side
        soic(8), soic(14), soic(16),
        ssop(20, 0.65, 7.8, 5.3), ssop(28, 0.65, 7.8, 5.6),     # FT232RL = SSOP-28
        tssop(16, 0.65, 6.4), tssop(20, 0.65, 6.4), tssop(28, 0.65, 9.7),
        msop(8, 0.65, 4.9), msop(10, 0.5, 4.9),
        # BGA
        bga(4, 4, 0.8, 0.4),
        bga(5, 5, 0.8, 0.4, name="BGA-25"),
        bga(7, 7, 0.8, 0.4, name="BGA-49"),
        bga(8, 8, 0.8, 0.4),                       # BGA-64
        bga(10, 10, 0.8, 0.4, name="BGA-100"),
        # 受動
        chip_r0402(), chip_r0603(), chip_r0805(), chip_r1206(), chip_r1210(),
        chip_r2010(), chip_r2512(), chip_c0603(),
        # SOT/DPAK
        sot23(), sot89(), sot223(), to252(),
        # LED と機構部品
        led_0805(), mount_hole(3.2), mount_hole(2.7, "MOUNT-M2.5"),
        # コネクタ (実機向け)
        dsub9(), usb_mini_b(),
    ]
    for fp in fps:
        lib.add_footprint(fp)
    return lib


def build_demo(lib: Library) -> Board:
    """いくつか配置し、部品間にネットを張ってラッツネストを作る。"""
    board = Board(name="Footprint Demo", stack=LayerStack.two_layer())
    W = MM(60); H = MM(40)
    board.outline = [(0, 0), (W, 0), (W, H), (0, H), (0, 0)]

    def place(fp_name: str, desig: str, x_mm: float, y_mm: float,
              rot: int = 0, value: str = ""):
        inst = lib.footprint(fp_name).instantiate(
            desig, at=(MM(x_mm), MM(y_mm)), rotation=rot, value=value)
        board.add(inst)
        return inst

    u1 = place("QFP-44", "U1", 30, 22, value="PIC16F84")
    u2 = place("SOIC-16", "U2", 11, 30, value="74HC595")
    u3 = place("DIP-14", "U3", 11, 12, value="LM324")
    u4 = place("BGA-16", "U4", 50, 30, value="FPGA")
    r1 = place("R0805", "R1", 46, 14, value="10k")
    r2 = place("R0805", "R2", 50, 14, value="10k")
    c1 = place("C0603", "C1", 42, 14, value="100nF")
    j1 = place("HDR1x4", "J1", 30, 4, value="ICSP")

    def net(inst, pad_name, netname: str) -> None:
        for p in inst.pads:
            if p.name == str(pad_name):
                p.net = netname
                return

    wires = [
        (u3, 1, "N_A"), (u2, 1, "N_A"),
        (u3, 7, "N_B"), (u1, 1, "N_B"),
        (u2, 8, "N_C"), (u1, 12, "N_C"),
        (u1, 23, "N_D"), (u4, "A1", "N_D"),
        (u1, 34, "N_E"), (r1, 1, "N_E"),
        (r1, 2, "N_F"), (r2, 1, "N_F"),
        (r2, 2, "N_G"), (u4, "D4", "N_G"),
        (c1, 1, "N_H"), (u1, 6, "N_H"),
        (c1, 2, "GND"), (u3, 14, "GND"), (j1, 4, "GND"),
        (j1, 1, "N_A"), (j1, 2, "N_B"), (j1, 3, "N_E"),
    ]
    for inst, pad, nm in wires:
        net(inst, pad, nm)
    return board


def main() -> None:
    lib = build_library()
    lib_path = ROOT / "examples" / "footprints.lib.json"
    lib_save(lib, lib_path)
    board = build_demo(lib)
    board_path = ROOT / "examples" / "demo_board.pcb.json"
    pcb_io.save(board, board_path)
    print(f"フットプリント {len(lib.footprints)} 種 -> {lib_path.relative_to(ROOT)}")
    print("  " + ", ".join(lib.footprints))
    print(f"デモ基板 ({len(board.components)} 部品) -> {board_path.relative_to(ROOT)}")
    nets = sorted(board.nets())
    print(f"  ネット {len(nets)}: {', '.join(nets)}")


if __name__ == "__main__":
    main()
