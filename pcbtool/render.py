"""pcbtool.render — Board → PNG ヘッドレスレンダラ (画像で目視確認するための入口).

公開API: render
依存:     pcb (Board), 外部: PIL (Pillow)
不変条件: Qt / GUI 非依存。スクリプトや CI からも呼べる。
描画方針:
  - 2 層基板を 1 枚の上面ビューで表現 (KiCad の "2D view" 相当)。
  - Bottom 銅箔と Top 銅箔は半透明で重ねる (重なりが見えるように)。
  - Pour Polygon は holes を背景色で再塗り (PIL は polygon-with-holes 直接非対応のため)。
  - Drill 穴は最後に黒で打って実機の見え方に寄せる。
  - 未配線 (ratsnest / FailedConnection) は cyan の破線、DRC 違反は赤の十字。
  - 部品 designator はシルク色で重ねる。Y 軸は下=正 (PCB 慣習) を上向きへ反転して描く。

色は GUI と揃えるが、Qt 依存を避けるため RGB タプルで再宣言。

使い方:
    from pcbtool.render import render
    render(board, "out.png", size_px=900, show_ratsnest=True, show_drc=True,
           show_failed=True, failed=result.failed, drc_issues=result.drc_issues)
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw, ImageFont

from .pcb import Board

__all__ = ["render"]

# --- 色 (RGBA) ---------------------------------------------------------------
BG          = (16, 19, 26, 255)
BOARD_FILL  = (26, 29, 36, 255)
OUTLINE     = (217, 210, 74, 255)
HOLE        = (5, 7, 11, 255)
RATSNEST    = (47, 214, 214, 200)
FAILED      = (255, 70, 100, 230)
DRC_MARK    = (255, 60, 60, 255)
SILK_LIGHT  = (232, 232, 232, 220)
SILK_DARK   = (154, 160, 170, 200)
NPTH        = (200, 80, 80, 200)
KEEPOUT     = (220, 80, 80, 100)         # 赤系半透明 (禁止領域)
KEEPOUT_BORDER = (240, 100, 100, 255)

# 層名 → RGBA (alpha で透過)
LAYER_COLOR = {
    "top":          (210, 74, 74, 180),
    "bottom":       (74, 127, 210, 180),
    "top_silk":     SILK_LIGHT,
    "bottom_silk":  SILK_DARK,
    "multi":        (217, 163, 0, 220),       # THT パッド
}


def _layer_rgba(name: str) -> tuple:
    return LAYER_COLOR.get(name, (160, 160, 160, 180))


# --- bbox 計算 ---------------------------------------------------------------
def _board_bbox(board: Board) -> tuple:
    """nm 単位で (xmin, ymin, xmax, ymax)。outline 優先、無ければ全パッドから。"""
    xs, ys = [], []
    if board.outline and len(board.outline) >= 3:
        for x, y in board.outline:
            xs.append(x); ys.append(y)
    for inst in board.components:
        for pad in inst.pads:
            cx, cy = inst.pad_world(pad)
            hx, hy = pad.size[0] // 2, pad.size[1] // 2
            xs += [cx - hx, cx + hx]; ys += [cy - hy, cy + hy]
    for t in board.of_kind("track"):
        xs += [t.start[0], t.end[0]]; ys += [t.start[1], t.end[1]]
    if not xs:
        return (0, 0, 80_000_000, 60_000_000)
    return (min(xs), min(ys), max(xs), max(ys))


def _pad_layers(inst, pad, copper: list) -> set:
    if pad.layer == "multi":
        return set(copper)
    if inst.side == "bottom":
        return {{"top": "bottom", "bottom": "top"}.get(pad.layer, pad.layer)}
    return {pad.layer}


# --- メイン ------------------------------------------------------------------
def render(board: Board, path,
           *, size_px: int = 900,
           padding_mm: float = 3.0,
           show_ratsnest: bool = True,
           show_drc: bool = True,
           show_failed: bool = True,
           show_designators: bool = True,
           failed: Optional[list] = None,
           drc_issues: Optional[list] = None,
           highlight_net: Optional[str] = None) -> str:
    """Board を 1 枚の PNG に書き出す。`path` は str | Path。返り値は保存先 str。

    failed/drc_issues を渡すと未配線・違反マーカーを重ねる。省略時は
    board からの ratsnest を描画 (未配線がある場合)。

    highlight_net="VCC" 等を指定すると、そのネットの銅箔/パッドだけを通常色で、
    それ以外をグレーアウトして表示する (特定ネットの取り回しを目視
    確認するため)。
    """
    p = Path(path); p.parent.mkdir(parents=True, exist_ok=True)

    minx, miny, maxx, maxy = _board_bbox(board)
    bb_w = maxx - minx; bb_h = maxy - miny
    if bb_w <= 0 or bb_h <= 0:
        bb_w = max(bb_w, 1); bb_h = max(bb_h, 1)

    pad_nm = int(padding_mm * 1_000_000)
    scale = (size_px - 2 * pad_nm * size_px // (max(bb_w, bb_h) + 2 * pad_nm)) \
        / max(bb_w, bb_h)

    canvas_w = int(bb_w * scale + 2 * pad_nm * scale + 2)
    canvas_h = int(bb_h * scale + 2 * pad_nm * scale + 2)

    img = Image.new("RGBA", (canvas_w, canvas_h), BG)
    d = ImageDraw.Draw(img, mode="RGBA")

    # highlight_net 指定時のカラー解決
    DIM_RGBA = (90, 90, 100, 90)        # 非対象ネットの薄色
    HIGHLIGHT_RGBA = (255, 230, 80, 240)   # 対象ネットの強調色 (黄)

    def net_color(layer_name: str, net: str) -> tuple:
        """layer 標準色 (highlight_net OFF) or highlight 解決色を返す."""
        if highlight_net is None:
            return _layer_rgba(layer_name)
        if net == highlight_net:
            return HIGHLIGHT_RGBA
        return DIM_RGBA

    def nm2px(p):
        x = (p[0] - minx + pad_nm) * scale
        y = canvas_h - (p[1] - miny + pad_nm) * scale     # Y 反転
        return (x, y)

    def nm_len(v):
        return v * scale

    # --- 0. 基板外形 (黄) ------------------------------------------------
    if board.outline and len(board.outline) >= 3:
        pts = [nm2px(p) for p in board.outline]
        d.polygon(pts, fill=BOARD_FILL, outline=OUTLINE)
        # outline 線を太めに
        for i in range(len(pts) - 1):
            d.line([pts[i], pts[i + 1]], fill=OUTLINE, width=2)

    # --- 0.5 Keep-out 領域 (赤系オーバーレイ) ----------------------------
    # 銅箔層より下に敷く (上に track/pad が来る方が見やすい)
    # 多角形マスク経由でハッチ描画 → 矩形外にはみ出さない
    for poly in board.of_kind("polygon"):
        if poly.layer not in ("keepout", "top_keepout", "bottom_keepout"):
            continue
        if len(poly.outline) < 3:
            continue
        pts = [nm2px(p) for p in poly.outline]
        # 1) 半透明赤で塗りつぶし
        d.polygon(pts, fill=KEEPOUT, outline=KEEPOUT_BORDER)
        # 2) ハッチング: polygon を mask としたオーバーレイで描画 (外にはみ出さない)
        mask = Image.new("L", img.size, 0)
        ImageDraw.Draw(mask).polygon(pts, fill=255)
        hatch = Image.new("RGBA", img.size, (0, 0, 0, 0))
        hd = ImageDraw.Draw(hatch)
        xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
        x0, x1 = min(xs), max(xs); y0, y1 = min(ys), max(ys)
        step = max(8, int((x1 - x0) // 6))
        for off in range(int(x0 - (y1 - y0)), int(x1) + 1, step):
            hd.line([(off, y0), (off + (y1 - y0), y1)],
                    fill=KEEPOUT_BORDER, width=1)
        img.paste(hatch, (0, 0), mask)
        d = ImageDraw.Draw(img, mode="RGBA")     # paste 後に再取得

    # --- 1. ベタ Polygon (holes を背景色で再塗り) ------------------------
    # 描画順: bottom → top。各層内では polygon → track → pad の順 (pad が最前面)
    copper = [l.name for l in board.stack.copper] or ["top", "bottom"]
    for layer in copper:
        for poly in board.of_kind("polygon"):
            if poly.layer != layer or len(poly.outline) < 3:
                continue
            # highlight_net 指定時はベタもネット名で色決定 (GND/VCC ベタが
            # dim/強調されないと AI が「どこに繋がっているか」を読みづらい)
            col = net_color(layer, getattr(poly, "net", "") or "")
            d.polygon([nm2px(p) for p in poly.outline], fill=col)
            for h in (getattr(poly, "holes", None) or ()):
                if len(h) >= 3:
                    d.polygon([nm2px(p) for p in h], fill=BOARD_FILL)
        # Track on this layer
        for t in board.of_kind("track"):
            if t.layer != layer or t.width <= 0:
                continue
            col = net_color(layer, t.net)
            w = max(1, int(nm_len(t.width)))
            d.line([nm2px(t.start), nm2px(t.end)], fill=col, width=w)

    # --- 2. パッド (multi=金、SMD=層色)、Via、機構穴 ---------------------
    for inst in board.components:
        for pad in inst.pads:
            cx, cy = inst.pad_world(pad)
            hx, hy = pad.size[0] // 2, pad.size[1] // 2
            x0, y0 = nm2px((cx - hx, cy + hy))    # nm→px で Y 反転済
            x1, y1 = nm2px((cx + hx, cy - hy))
            pad_layers = _pad_layers(inst, pad, copper)
            # 物理パッド (銅箔)
            if pad.plated:
                if pad.layer == "multi":
                    base = LAYER_COLOR["multi"]
                else:
                    layer_name = (list(pad_layers) or ["top"])[0]
                    base = _layer_rgba(layer_name)
                # highlight_net 指定時はネット名で色決定
                if highlight_net is not None:
                    col = HIGHLIGHT_RGBA if pad.net == highlight_net else DIM_RGBA
                else:
                    col = base
            else:
                col = NPTH
            if pad.shape.value == "rect":
                d.rectangle([x0, y0, x1, y1], fill=col)
            else:
                # 円/八角: 楕円で近似
                d.ellipse([x0, y0, x1, y1], fill=col)
            # ドリル穴
            if pad.hole > 0:
                hr = pad.hole // 2
                hx0, hy0 = nm2px((cx - hr, cy + hr))
                hx1, hy1 = nm2px((cx + hr, cy - hr))
                d.ellipse([hx0, hy0, hx1, hy1], fill=HOLE)
    for v in board.of_kind("via"):
        if v.diameter <= 0:
            continue
        r = v.diameter // 2
        x0, y0 = nm2px((v.at[0] - r, v.at[1] + r))
        x1, y1 = nm2px((v.at[0] + r, v.at[1] - r))
        if highlight_net is not None:
            via_col = HIGHLIGHT_RGBA if v.net == highlight_net else DIM_RGBA
        else:
            via_col = LAYER_COLOR["multi"]
        d.ellipse([x0, y0, x1, y1], fill=via_col)
        if v.hole > 0:
            hr = v.hole // 2
            hx0, hy0 = nm2px((v.at[0] - hr, v.at[1] + hr))
            hx1, hy1 = nm2px((v.at[0] + hr, v.at[1] - hr))
            d.ellipse([hx0, hy0, hx1, hy1], fill=HOLE)

    # --- 3. シルク (Track 各 layer_silk) -----------------------------------
    from .pcb import world_silk
    silk_layers = [l.name for l in board.stack.layers if l.type.value == "silk"]
    for layer in silk_layers:
        col = _layer_rgba(layer)
        for t in board.of_kind("track"):
            if t.layer != layer or t.width <= 0:
                continue
            w = max(1, int(nm_len(t.width)))
            d.line([nm2px(t.start), nm2px(t.end)], fill=col, width=w)
        for inst in board.components:
            for s in world_silk(inst):
                if getattr(s, "layer", "") != layer:
                    continue
                if hasattr(s, "start") and hasattr(s, "end") and s.width > 0:
                    w = max(1, int(nm_len(s.width)))
                    d.line([nm2px(s.start), nm2px(s.end)], fill=col, width=w)

    # --- 4. 部品 designator ---------------------------------------------
    if show_designators:
        try:
            font = ImageFont.load_default()
        except Exception:                       # noqa: BLE001
            font = None
        for inst in board.components:
            x, y = nm2px(inst.at)
            d.text((x + 4, y - 12), inst.designator, fill=SILK_LIGHT, font=font)

    # --- 5. 未配線 / 失敗 (cyan 破線 + 赤線) -----------------------------
    if show_failed and failed:
        for fc in failed:
            a = fc.a if hasattr(fc, "a") else fc[1]
            b = fc.b if hasattr(fc, "b") else fc[2]
            _dashed_line(d, nm2px(a), nm2px(b), FAILED, width=2, dash=6)
    if show_ratsnest:
        from .pcb import ratsnest as _rats
        for r in _rats(board):
            _dashed_line(d, nm2px(r.a), nm2px(r.b), RATSNEST, width=1, dash=4)

    # --- 6. DRC 違反マーカー (赤い十字) ---------------------------------
    if show_drc and drc_issues:
        for iss in drc_issues:
            where = getattr(iss, "where", None)
            if where is None:
                continue
            wx, wy = nm2px(where)
            s = 6
            d.line([(wx - s, wy - s), (wx + s, wy + s)], fill=DRC_MARK, width=2)
            d.line([(wx - s, wy + s), (wx + s, wy - s)], fill=DRC_MARK, width=2)

    img.convert("RGB").save(str(p), "PNG")
    return str(p)


def _dashed_line(d: ImageDraw.ImageDraw, a, b, color, *, width: int = 1,
                 dash: int = 4):
    """PIL に dashed line 直接 API が無いので自前で。"""
    import math
    x1, y1 = a; x2, y2 = b
    L = math.hypot(x2 - x1, y2 - y1)
    if L < 1:
        return
    ux, uy = (x2 - x1) / L, (y2 - y1) / L
    n = int(L / dash)
    for i in range(0, n, 2):
        sx = x1 + ux * dash * i
        sy = y1 + uy * dash * i
        ex = x1 + ux * dash * min(i + 1, n)
        ey = y1 + uy * dash * min(i + 1, n)
        d.line([(sx, sy), (ex, ey)], fill=color, width=width)
