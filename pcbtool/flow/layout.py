"""flow.layout — 部品リストを盤に自動配置するレイアウト関数群 + 配置検証.

公開API: LAYOUTS, layout_register, grid_layout, row_layout, apply_layout,
         snap_to_edge, validate_placement
依存:     core (to_internal), pcb (ComponentInst の at を編集, bbox 計算)
不変条件: 入力は配置済み ComponentInst のリスト（または Footprint+designator）。
          配置関数は ComponentInst.at を書き換えるだけで、他のフィールド (rotation/side/pads)
          には触らない（個別の編集と独立に保つ）。
          単位は内部 nm 整数。
          新レイアウト追加 = @layout_register("name") で関数を足すだけ。
"""
from __future__ import annotations

import math

from ..core import to_internal, Registry
from ..pcb import component_world_bbox, component_local_bbox, outline_bbox

__all__ = ["LAYOUTS", "layout_register", "grid_layout", "row_layout",
           "apply_layout", "snap_to_edge", "validate_placement"]

LAYOUTS = Registry("flow.layouts")


def layout_register(name: str):
    def deco(fn):
        LAYOUTS.register(name, fn)
        return fn
    return deco


def _mm(v: float) -> int:
    return to_internal(v, "mm")


# ---------------------------------------------------------------------------

@layout_register("grid")
def grid_layout(components, *, spacing_mm: float = 10.0,
                origin_mm: tuple = (10.0, 10.0)) -> None:
    """N x N に近いグリッドに配置。配置済みでも origin から再配置する。

    spacing_mm: グリッドピッチ
    origin_mm:  左上の (x, y) (mm)
    """
    if not components:
        return
    n = len(components)
    cols = max(1, int(math.ceil(math.sqrt(n))))
    ox, oy = _mm(origin_mm[0]), _mm(origin_mm[1])
    step = _mm(spacing_mm)
    for i, comp in enumerate(components):
        col = i % cols
        row = i // cols
        comp.at = (ox + col * step, oy + row * step)


@layout_register("row")
def row_layout(components, *, spacing_mm: float = 10.0,
               origin_mm: tuple = (10.0, 10.0)) -> None:
    """1列横並び。test/眺め用。"""
    if not components:
        return
    ox, oy = _mm(origin_mm[0]), _mm(origin_mm[1])
    step = _mm(spacing_mm)
    for i, comp in enumerate(components):
        comp.at = (ox + i * step, oy)


def apply_layout(components, name: str = "grid", **kwargs) -> None:
    """名前で配置関数を選んで適用する。未登録名は ValueError。"""
    fn = LAYOUTS.get(name)
    if fn is None:
        raise ValueError(f"未知のレイアウト: {name!r}")
    fn(components, **kwargs)


# --------------------------------------------------------------------------
# エッジスナップ: 部品 (典型的にはコネクタ) を基板の指定辺に寄せる。
# --------------------------------------------------------------------------

def snap_to_edge(comp, board_outline, edge: str, *,
                 offset_mm: float = 2.0,
                 along_mm: float | None = None) -> None:
    """comp を基板の指定辺へスナップ配置 (at を書き換える)。

    edge:        "left"/"right"/"top"/"bottom"
    offset_mm:   辺からの内側マージン (mm)。bbox の端から内側へこの距離。
    along_mm:    辺に沿った位置 (mm)。None なら現在の at の対応軸を維持
                 (例: edge="left" → along=Y、None なら comp.at[1] を維持)。

    bbox 内の comp.at の相対位置を考慮して at を計算するので、回転や非対称な
    フットプリント (D-Sub の D 字シルク等) でも端面が綺麗に揃う。"""
    if edge not in ("left", "right", "top", "bottom"):
        raise ValueError(f"edge は left/right/top/bottom: {edge!r}")
    bbox = outline_bbox(board_outline)
    if bbox == (0, 0, 0, 0):
        raise ValueError("基板外形 (board.outline) が未設定")

    # comp のローカル bbox を回転反映ワールド bbox に。at をいったん (0,0) にし
    # てから計算し、辺合わせの差分で at を逆算する。
    original_at = comp.at
    comp.at = (0, 0)
    rel = component_world_bbox(comp)         # at=(0,0) のときの bbox
    comp.at = original_at                    # 復元 (まだ動かさない)

    rel_w = rel[2] - rel[0]
    rel_h = rel[3] - rel[1]
    margin = to_internal(offset_mm, "mm")

    if edge == "left":
        new_x = bbox[0] + margin - rel[0]    # comp の左端を board の左端 + margin に
        new_y = comp.at[1] if along_mm is None else to_internal(along_mm, "mm")
    elif edge == "right":
        new_x = bbox[2] - margin - rel[2]    # comp の右端を board の右端 - margin に
        new_y = comp.at[1] if along_mm is None else to_internal(along_mm, "mm")
    elif edge == "bottom":
        new_x = comp.at[0] if along_mm is None else to_internal(along_mm, "mm")
        new_y = bbox[1] + margin - rel[1]
    else:  # top
        new_x = comp.at[0] if along_mm is None else to_internal(along_mm, "mm")
        new_y = bbox[3] - margin - rel[3]

    comp.at = (int(new_x), int(new_y))


# --------------------------------------------------------------------------
# 配置検証: 基板外はみ出し / 部品同士の重なりを検出して理由付きで返す。
# --------------------------------------------------------------------------

def validate_placement(board) -> list:
    """配置の問題を文字列リストで返す (空なら OK)。

    検出:
      - 部品 bbox が基板外形 bbox からはみ出し
      - 部品同士の bbox 矩形が重なる (パッド/シルクが衝突する近傍に居る)
    どちらも AABB レベルの粗い判定。詳細な DRC は別 (pcb/drc.py)。"""
    issues: list = []
    board_bbox = outline_bbox(board.outline) if board.outline else None

    comps = list(board.components)
    bboxes = []
    for c in comps:
        bb = component_world_bbox(c)
        bboxes.append((c.designator, bb))
        if board_bbox and bb != (0, 0, 0, 0):
            if (bb[0] < board_bbox[0] or bb[1] < board_bbox[1] or
                    bb[2] > board_bbox[2] or bb[3] > board_bbox[3]):
                # どれくらいはみ出しているか
                overflow = max(
                    board_bbox[0] - bb[0], 0,
                    board_bbox[1] - bb[1], 0,
                    bb[2] - board_bbox[2], 0,
                    bb[3] - board_bbox[3], 0,
                )
                issues.append(
                    f"基板外はみ出し: {c.designator} "
                    f"(超過 {overflow / 1e6:.2f}mm)")

    # 重なり検出 (O(N^2) だが N が小さい想定)
    for i in range(len(bboxes)):
        d1, b1 = bboxes[i]
        for j in range(i + 1, len(bboxes)):
            d2, b2 = bboxes[j]
            if (b1[0] < b2[2] and b2[0] < b1[2] and
                    b1[1] < b2[3] and b2[1] < b1[3]):
                issues.append(f"部品重なり: {d1} ↔ {d2}")
    return issues
