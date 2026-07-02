"""mfg.gerber — Board からレイヤ毎の Gerber (RS-274X) を生成.

公開API: layer_gerber, write_layer_gerber, export_gerber
依存:     core, pcb
不変条件: 単位は mm・座標形式 %FSLAX46Y46*% を採用。内部単位は nm で、
          4.6mm 形式の最小単位は 1e-6 mm = 1 nm なので、座標値はそのまま nm 整数を書ける（無損失）。
          パッド/ビアはフラッシュ(D03)、トラックは描画(D01/D02)、ベタ(Fill/Polygon)は領域(G36/G37)。
          Polygon が holes を持つ場合、%LPC*% (clear polarity) で抜き領域を出力後 %LPD*% に戻す。
制限:     文字(Text)は未出力。八角形パッドは丸で近似。回転矩形は 90/270 のみ寸法入替で対応。

メモリ方針: 出力は file-like (`write_layer_gerber`) に直接 stream し、文字列の
          中間 list を持たない。後方互換のため `layer_gerber()` は内部で
          StringIO に書いて文字列を返すラッパとして残す。大型基板で 10 層 ×
          数千行の Gerber を生成しても peak メモリが膨らまない。
"""
from __future__ import annotations

from dataclasses import dataclass

from ..pcb import Board, PadShape, Track as _Track, Arc as _Arc
from ..pcb import world_silk

__all__ = ["layer_gerber", "write_layer_gerber", "export_gerber"]


def _mm(nm: int) -> str:
    return f"{nm / 1e6:.6f}"


def _coord(nm: int) -> int:
    return int(round(nm))           # 4.6mm 形式: 1 sub-unit = 1 nm


@dataclass(frozen=True)
class _Ap:
    kind: str         # 'C' | 'R'
    a: int            # 直径 or 幅
    b: int = 0        # 高さ(R のみ)

    def define(self, code: int) -> str:
        if self.kind == "C":
            return f"%ADD{code}C,{_mm(self.a)}*%"
        return f"%ADD{code}R,{_mm(self.a)}X{_mm(self.b)}*%"


class _ApTable:
    def __init__(self):
        self._codes: dict[_Ap, int] = {}
        self._next = 10

    def code(self, ap: _Ap) -> int:
        if ap not in self._codes:
            self._codes[ap] = self._next
            self._next += 1
        return self._codes[ap]

    def defs(self) -> list[str]:
        return [ap.define(c) for ap, c in self._codes.items()]


def _pad_aperture(pad, eff_rot: int) -> _Ap:
    w, h = pad.size
    if eff_rot in (90, 270):
        w, h = h, w
    if pad.shape == PadShape.RECT:
        # RS-274X 標準 "R" aperture は回転指定不可。0/90/180/270 以外
        # の矩形パッドは正しく出ない。発注事故防止のため明示 fail (将来は G36/G37
        # polygon emit で対応)。
        if eff_rot not in (0, 90, 180, 270):
            from ..core import ValidationError
            raise ValidationError(
                f"非直交回転 ({eff_rot}°) の矩形 pad は未対応 "
                f"(RS-274X 標準 R aperture は回転指定不可、G36 polygon 出力が必要)")
        return _Ap("R", w, h)
    return _Ap("C", w)              # ROUND / OCT(近似)


def _is_copper(board: Board, layer: str) -> bool:
    l = board.stack.layer(layer)
    return bool(l) and l.type.value == "copper"


def _eff_pad_layer(inst, pad) -> str:
    """配置面を考慮したパッドの実レイヤ。"""
    if pad.layer == "multi":
        return "multi"
    if inst.side == "bottom":
        return {"top": "bottom", "bottom": "top"}.get(pad.layer, pad.layer)
    return pad.layer


_MASK_BLOAT_NM = 50_000        # ソルダーレジスト開口の片側余裕 (=50µm が業界標準)
_PASTE_INSET_NM = 0            # メタルマスク (1:1 のまま。微減もあるが既定 0)
_ARC_STEP_DEG = 5.0            # シルク円弧の折れ線近似ステップ (5度ごと)


def _arc_segments(arc) -> list:
    """Arc を折れ線近似してセグメント列を返す。Gerber 単純線分のみで描画するため。"""
    import math
    cx, cy = arc.center
    r = arc.radius
    sa = arc.start_angle
    ea = arc.end_angle
    sweep = ea - sa
    if sweep == 0:
        return []
    n = max(2, int(abs(sweep) / _ARC_STEP_DEG) + 1)
    pts = []
    for i in range(n + 1):
        ang = math.radians(sa + sweep * i / n)
        x = int(cx + r * math.cos(ang))
        y = int(cy + r * math.sin(ang))
        pts.append((x, y))
    return [(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]


def _is_mask(layer: str) -> str:
    """layer がレジスト層なら対応する銅箔側 ("top"/"bottom") を返す、それ以外は ""。"""
    if layer == "top_mask":
        return "top"
    if layer == "bottom_mask":
        return "bottom"
    return ""


def _is_paste(layer: str) -> str:
    if layer == "top_paste":
        return "top"
    if layer == "bottom_paste":
        return "bottom"
    return ""


def _collect_layer(board: Board, layer: str):
    """Board をスキャンして (apt, flashes, draws, regions) を返す.

    flashes/draws/regions は軽量タプル列で、文字列化は呼び出し側で stream する。
    元コードの「list[str] を build → join」の中間文字列バッファを廃したいので、
    収集と書き出しを分離している。
    """
    apt = _ApTable()
    flashes: list = []
    draws: list = []
    regions: list = []                # [(outline, holes)]
    copper = _is_copper(board, layer)
    mask_side = _is_mask(layer)
    paste_side = _is_paste(layer)

    if copper or layer.endswith("_silk"):
        for t in board.of_kind("track"):
            if t.layer == layer and t.width > 0:
                draws.append((_Ap("C", t.width), t.start, t.end))
        if layer.endswith("_silk"):
            for comp in board.components:
                for s in world_silk(comp):
                    if getattr(s, "layer", "") != layer:
                        continue
                    if isinstance(s, _Track) and s.width > 0:
                        draws.append((_Ap("C", s.width), s.start, s.end))
                    elif isinstance(s, _Arc) and s.width > 0:
                        for a, b in _arc_segments(s):
                            draws.append((_Ap("C", s.width), a, b))
    for f in board.of_kind("fill"):
        # p1/p2 の x または y が一致すると幅 0 の退化矩形になり、
        # 空 G36/G37 が出力されて write_layer_gerber が True を返してしまう
        # (空の製造ファイルが残る)。退化 Fill は無視する。
        if (f.layer == layer
                and f.p1[0] != f.p2[0] and f.p1[1] != f.p2[1]):
            (x1, y1), (x2, y2) = f.p1, f.p2
            regions.append(([(x1, y1), (x2, y1), (x2, y2), (x1, y2)], []))
    for poly in board.of_kind("polygon"):
        # `closed=False` は開いた折れ線 (Mechanical / 装飾用) を
        # 意味するので、G36/G37 の塗りつぶし領域として出力してはいけない。
        if (poly.layer == layer and getattr(poly, "closed", True)
                and len(poly.outline) >= 3):
            holes = [list(h) for h in getattr(poly, "holes", []) if len(h) >= 3]
            regions.append((list(poly.outline), holes))
    if copper:
        for v in board.of_kind("via"):
            if v.diameter > 0:
                flashes.append((_Ap("C", v.diameter), v.at))
    for inst in board.components:
        for pad in inst.pads:
            el = _eff_pad_layer(inst, pad)
            on = False
            extra = 0
            if copper:
                on = (el == "multi" or el == layer)
            elif mask_side:
                on = (el == "multi" or el == mask_side)
                extra = _MASK_BLOAT_NM
            elif paste_side:
                on = (el == paste_side and pad.hole == 0)
                extra = -_PASTE_INSET_NM
            elif el == layer:
                on = True
            # 矩形パッドは size[0] のみ検査では size=(W, 0) が通り
            # `%ADDR,...X0.000000*%` の不正アパーチャを生成する。両次元を検査する。
            if not on or pad.size[0] <= 0 or pad.size[1] <= 0:
                continue
            eff_rot = (inst.rotation + pad.rotation) % 360
            ap = _pad_aperture(pad, eff_rot)
            if extra:
                if ap.kind == "C":
                    ap = _Ap("C", max(1, ap.a + 2 * extra))
                else:
                    ap = _Ap("R", max(1, ap.a + 2 * extra),
                             max(1, ap.b + 2 * extra))
            flashes.append((ap, inst.pad_world(pad)))

    for ap, _ in flashes:
        apt.code(ap)
    for ap, _, _ in draws:
        apt.code(ap)
    return apt, flashes, draws, regions


def write_layer_gerber(board: Board, layer: str, out) -> bool:
    """指定層の Gerber を file-like `out` に直接 write し、データ行があったら True を返す.

    Why streaming: 大型 PCB で全層を `list[str]` に溜めて join すると peak メモリが
      ~2x になる。本関数は 1 行ずつ write するので peak ≒ 収集タプル分のみ。
    Return: D01/D02/D03/G36 等の実描画があれば True。空フッタのみなら False
      (export_gerber/export_fab は False の層をディスクから削除して捨てる)。
    """
    apt, flashes, draws, regions = _collect_layer(board, layer)

    out.write("G04 pcbtool Gerber RS-274X*\n")
    out.write(f"G04 Layer: {layer}*\n")
    out.write("%FSLAX46Y46*%\n%MOMM*%\n")
    for line in apt.defs():
        out.write(line + "\n")

    # 出力順は **領域 → フラッシュ/描画** の順 (LPC の挙動回避; 詳細は旧コメント参照)。
    def _write_ring(ring):
        out.write("G36*\n")
        x0, y0 = ring[0]
        out.write(f"X{_coord(x0)}Y{_coord(y0)}D02*\n")
        for x, y in ring[1:]:
            out.write(f"X{_coord(x)}Y{_coord(y)}D01*\n")
        out.write(f"X{_coord(x0)}Y{_coord(y0)}D01*\n")
        out.write("G37*\n")

    for outline, holes in regions:
        _write_ring(outline)
        if holes:
            out.write("%LPC*%\n")
            for h in holes:
                _write_ring(h)
            out.write("%LPD*%\n")

    cur = None
    for ap, (x, y) in flashes:
        c = apt.code(ap)
        if c != cur:
            out.write(f"D{c}*\n"); cur = c
        out.write(f"X{_coord(x)}Y{_coord(y)}D03*\n")
    for ap, (x1, y1), (x2, y2) in draws:
        c = apt.code(ap)
        if c != cur:
            out.write(f"D{c}*\n"); cur = c
        out.write(f"X{_coord(x1)}Y{_coord(y1)}D02*\n")
        out.write(f"X{_coord(x2)}Y{_coord(y2)}D01*\n")
    out.write("M02*\n")
    return bool(flashes or draws or regions)


def layer_gerber(board: Board, layer: str) -> str:
    """後方互換: 1 層分の Gerber を str で返す (StringIO 経由)。

    大量データを生成する場合は `write_layer_gerber` で直接ファイルに stream する方が
    peak メモリが半分以下で済む。"""
    import io
    sio = io.StringIO()
    write_layer_gerber(board, layer, sio)
    return sio.getvalue()


def export_gerber(board: Board, outdir, *, prefix: str = "") -> list[str]:
    """有効な銅箔/シルク層ごとに .gbr を書き出し、生成パスを返す.

    各層は `write_layer_gerber` でファイルへ stream する。実描画が無かった層は
    生成したファイルを削除する (旧来の "D03*"/"D01*" 文字列検索より厳密)。
    """
    from pathlib import Path
    d = Path(outdir); d.mkdir(parents=True, exist_ok=True)
    written = []
    targets = [l for l in board.stack.layers
               if l.enabled and l.type.value in ("copper", "silk")]
    for l in targets:
        p = d / f"{prefix}{l.name}.gbr"
        with p.open("w", encoding="utf-8") as fp:
            has = write_layer_gerber(board, l.name, fp)
        if has:
            written.append(str(p))
        else:
            p.unlink()
    return written
