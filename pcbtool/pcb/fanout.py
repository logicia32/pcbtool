"""pcb.fanout — SMD パッドの via fanout (ヒント API)。

公開API: fanout_pad

SMD パッドが他ネットパッドに囲まれて Dijkstra autoroute で escape できない
ケースの救済。パッド近傍に via を打ち、短い同層 track で接続する。
via は新たな terminal として ratsnest に認識され、autoroute は via 経由で
反対側層を伝って他端子へ繋ぐ。

Phase A (2026-06-02): autoroute(..., hints={"via_fanout": [...]}) から呼ばれる
基盤。AI が失敗レポートを読んで「これに fanout を付けよ」と提案するワークフロー
の最初の一歩。
"""
from __future__ import annotations

from typing import Optional

from ..core import to_internal as _ti, ValidationError
from .board import Board
from .objects import Track, Via
from .rules import RuleKind

__all__ = ["fanout_pad"]

_DIRECTIONS = {
    "E":  (1, 0),
    "W":  (-1, 0),
    "N":  (0, 1),
    "S":  (0, -1),
    "NE": (1, 1),
    "NW": (-1, 1),
    "SE": (1, -1),
    "SW": (-1, -1),
}
_AUTO_TRY = ("E", "S", "W", "N", "NE", "SE", "SW", "NW")


def _find_pad(board: Board, designator: str, pad_name: str):
    for inst in board.components:
        if inst.designator != designator:
            continue
        for pad in inst.pads:
            if pad.name == pad_name:
                return inst, pad
    raise ValidationError(
        f"fanout_pad: pad not found: {designator}.{pad_name}")


def _is_via_position_clear(board: Board, pos, via_dia: int,
                            own_net: str) -> bool:
    """via at pos が他ネット pad/via と重ならないかの簡易 bbox 判定."""
    via_r = via_dia // 2
    margin = _ti(10, "mil")
    px, py = pos
    for inst in board.components:
        for pad in inst.pads:
            if pad.net == own_net:
                continue
            cx, cy = inst.pad_world(pad)
            hx = pad.size[0] // 2 + via_r + margin
            hy = pad.size[1] // 2 + via_r + margin
            if abs(cx - px) < hx and abs(cy - py) < hy:
                return False
    for v in board.of_kind("via"):
        if v.net == own_net:
            continue
        d_sq = (v.at[0] - px) ** 2 + (v.at[1] - py) ** 2
        min_d = via_r + v.diameter // 2 + margin
        if d_sq < min_d * min_d:
            return False
    return True


def fanout_pad(board: Board, designator: str, pad_name: str, *,
               distance_mm: float = 0.4,
               direction: Optional[str] = None,
               layer_to: str = "bottom",
               via_diameter: Optional[int] = None,
               via_hole: Optional[int] = None) -> Via:
    """SMD パッド近傍に via を打って short track で接続。

    designator/pad_name: 対象パッドの参照 (例 "U1", "7")。
    distance_mm: パッド中心から via 中心までの距離 (mm)。既定 0.4mm。
    direction: "N/S/E/W/NE/NW/SE/SW" または None で自動 (8 方位を順に試す)。
    layer_to: via の到達層 (既定 "bottom")。
    via_diameter / via_hole: 既定は 28mil / 16mil (autoroute と同じ)。

    返り値: 追加した Via。失敗時は ValidationError。
    """
    inst, pad = _find_pad(board, designator, pad_name)
    if not pad.net:
        raise ValidationError(
            f"fanout_pad: pad {designator}.{pad_name} has no net")
    if pad.layer == "multi":
        raise ValidationError(
            f"fanout_pad: pad {designator}.{pad_name} is multi-layer (THT) "
            "— fanout unnecessary")
    if via_diameter is None:
        via_diameter = _ti(28, "mil")
    if via_hole is None:
        via_hole = _ti(16, "mil")
    if distance_mm <= 0:
        raise ValidationError(
            f"fanout_pad: distance_mm must be positive: {distance_mm}")

    pad_world = inst.pad_world(pad)
    pad_layer = pad.layer
    if inst.side == "bottom":
        flip = {"top": "bottom", "bottom": "top"}
        pad_layer = flip.get(pad_layer, pad_layer)

    d_int = _ti(distance_mm, "mm")

    if direction is not None:
        if direction not in _DIRECTIONS:
            raise ValidationError(
                f"fanout_pad: unknown direction: {direction!r}. "
                f"Use one of {list(_DIRECTIONS)}")
        dirs = [direction]
    else:
        dirs = list(_AUTO_TRY)

    via_at = None
    used_dir = None
    for d_name in dirs:
        dx, dy = _DIRECTIONS[d_name]
        cand = (pad_world[0] + dx * d_int, pad_world[1] + dy * d_int)
        if _is_via_position_clear(board, cand, via_diameter, pad.net):
            via_at = cand
            used_dir = d_name
            break

    if via_at is None:
        raise ValidationError(
            f"fanout_pad: no clear direction found for {designator}.{pad_name} "
            f"(tried {dirs})")

    via = Via(
        at=via_at,
        diameter=via_diameter,
        hole=via_hole,
        from_layer=pad_layer,
        to_layer=layer_to,
        net=pad.net,
    )
    board.add(via)
    # track 幅: ネットクラスの WIDTH ルールを優先。無ければ via 半径 / 8mil の大きい方。
    # POWER 等の太線ネットで min_width 違反にならないように。
    rule = board.rule(RuleKind.WIDTH, net=pad.net)
    rule_w = 0
    if rule is not None:
        rule_w = rule.preferred or rule.min or 0
    track_width = max(rule_w, via_diameter // 2, _ti(8, "mil"))
    track = Track(
        start=pad_world,
        end=via_at,
        width=track_width,
        layer=pad_layer,
        net=pad.net,
    )
    board.add(track)
    return via
