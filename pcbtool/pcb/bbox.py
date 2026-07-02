"""pcb.bbox — フットプリント/部品の bounding box 計算 (純粋関数).

公開API: component_local_bbox, component_world_bbox, outline_bbox, BoxNm
依存:     core(transform), pcb.objects(各プリミティブ)
不変条件: 入力は ComponentInst / list[Point] 等の純粋データ。Qt も GUI も
          外部依存もなし。座標は内部単位 nm の整数。
          パッド (位置+サイズ) と silk (Track/Arc/Polygon/Text) の双方を考慮し、
          ComponentInst の at/rotation/side を適用して world 座標 bbox を返す
          (回転後の AABB)。
"""
from __future__ import annotations

from typing import Tuple

from ..core import transform
from .objects import Track, Arc, Text, Polygon

__all__ = ["BoxNm", "EMPTY_BBOX",
           "component_local_bbox", "component_world_bbox", "outline_bbox"]

# (min_x, min_y, max_x, max_y) in nm
BoxNm = Tuple[int, int, int, int]
EMPTY_BBOX: BoxNm = (0, 0, 0, 0)


def _bbox_of_xs_ys(xs: list, ys: list) -> BoxNm:
    if not xs:
        return EMPTY_BBOX
    return (int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys)))


def component_local_bbox(comp) -> BoxNm:
    """ComponentInst のローカル座標 bbox (pads + silk)。"""
    xs: list = []
    ys: list = []
    for pad in comp.pads:
        cx, cy = pad.at
        w, h = pad.size
        xs.extend([cx - w // 2, cx + w // 2])
        ys.extend([cy - h // 2, cy + h // 2])
    for s in getattr(comp, "silk", ()):
        if isinstance(s, Track):
            xs.extend([s.start[0], s.end[0]])
            ys.extend([s.start[1], s.end[1]])
        elif isinstance(s, Arc):
            cx, cy = s.center
            r = s.radius
            xs.extend([cx - r, cx + r])
            ys.extend([cy - r, cy + r])
        elif isinstance(s, Polygon):
            for p in s.outline:
                xs.append(p[0]); ys.append(p[1])
        elif isinstance(s, Text):
            # テキスト幅は font 依存なので近似: 位置のみで bbox を広げない
            xs.append(s.at[0]); ys.append(s.at[1])
    return _bbox_of_xs_ys(xs, ys)


def component_world_bbox(comp) -> BoxNm:
    """ComponentInst の world 座標 bbox (at/rotation/side 適用)。

    回転を AABB に投影する: ローカル bbox の 4 角を transform し、再度 min/max を取る。
    回転 45 度などは未サポート (autoroute と同様 0/90/180/270 のみ正確)。"""
    local = component_local_bbox(comp)
    if local == EMPTY_BBOX:
        return (comp.at[0], comp.at[1], comp.at[0], comp.at[1])
    corners = [
        (local[0], local[1]), (local[2], local[1]),
        (local[2], local[3]), (local[0], local[3]),
    ]
    mirror = (comp.side == "bottom")
    world = [transform(p, comp.at, comp.rotation, mirror) for p in corners]
    xs = [p[0] for p in world]
    ys = [p[1] for p in world]
    return _bbox_of_xs_ys(xs, ys)


def outline_bbox(outline) -> BoxNm:
    """list[Point] (基板外形) から AABB を取る。空なら EMPTY_BBOX。"""
    if not outline:
        return EMPTY_BBOX
    xs = [p[0] for p in outline]
    ys = [p[1] for p in outline]
    return _bbox_of_xs_ys(xs, ys)
