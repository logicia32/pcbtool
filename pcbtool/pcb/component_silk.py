"""pcb.component_silk — ComponentInst.silk のローカル → ワールド座標展開.

公開API: world_silk
依存:     core (transform), pcb.objects (Track/Arc/Text/Polygon)
不変条件: 純粋関数。Qt にも GUI 描画にも依存しない。
          配置面 (side="bottom") の場合は X 反転 + シルク層フリップ。
          Text の `{REF}` `{VAL}` は comp.designator / comp.value で置換。
          回転は元の Arc/Text の方向角に対して「ローカル角 → 180-θ (mirror時) → +comp.rotation」
          の順で合成する（GUI scene と同じ規約）。
"""
from __future__ import annotations

from ..core import transform
from .objects import Track, Arc, Text, Polygon

__all__ = ["world_silk"]


_SILK_FLIP = {
    "top_silk": "bottom_silk",
    "bottom_silk": "top_silk",
    "top": "bottom",
    "bottom": "top",
}


def _flip_layer(local_layer: str, side: str) -> str:
    if side != "bottom":
        return local_layer
    return _SILK_FLIP.get(local_layer, local_layer)


def world_silk(comp) -> list:
    """ComponentInst.silk を ワールド座標へ展開した list を返す。

    各要素は新しい Track/Arc/Text/Polygon インスタンス（元シルクは不変）。
    Text の placeholder ({REF}/{VAL}) は comp の designator/value で置換済み。
    対応外の種別 (例: 未来の Fill) はスキップする。"""
    mirror = (comp.side == "bottom")

    def w(p):
        return transform(p, comp.at, comp.rotation, mirror)

    out = []
    for s in getattr(comp, "silk", ()):
        layer = _flip_layer(getattr(s, "layer", "top_silk"), comp.side)

        if isinstance(s, Track):
            out.append(Track(start=w(s.start), end=w(s.end),
                             width=s.width, layer=layer, net=""))
        elif isinstance(s, Arc):
            sa, ea = s.start_angle, s.end_angle
            if mirror:
                sa, ea = 180 - ea, 180 - sa     # 方向反転 + 180-θ swap
            # modulo しない: (ea - sa) を sweep として保つ (full circle 対応)
            out.append(Arc(center=w(s.center), radius=s.radius,
                           start_angle=sa + comp.rotation,
                           end_angle=ea + comp.rotation,
                           width=s.width, layer=layer))
        elif isinstance(s, Text):
            text = (s.text or "")\
                .replace("{REF}", comp.designator or "")\
                .replace("{VAL}", comp.value or "")
            rot = s.rotation
            if mirror:
                rot = 180 - rot
            rot = (rot + comp.rotation) % 360
            out.append(Text(text=text, at=w(s.at), height=s.height,
                            layer=layer, rotation=rot))
        elif isinstance(s, Polygon):
            out.append(Polygon(outline=[w(p) for p in s.outline],
                               layer=layer, net=""))
        # それ以外は無視
    return out
