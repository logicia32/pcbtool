"""pcb.layers — レイヤとレイヤスタック.

公開API: LayerType, Layer, LayerStack
依存:     core
不変条件: レイヤは name(一意) で参照する。銅箔層は copper、その他は技術層。
          Protel 解析を手本にした層種別を持つ（互換ではない）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

__all__ = ["LayerType", "Layer", "LayerStack"]


class LayerType(str, Enum):
    COPPER = "copper"
    SILK = "silk"
    MASK = "mask"          # ソルダーレジスト
    PASTE = "paste"        # メタルマスク
    KEEPOUT = "keepout"
    MULTI = "multi"        # 全銅箔層を貫く（THT パッド用）
    MECHANICAL = "mechanical"
    DRILL = "drill"


@dataclass
class Layer:
    name: str
    type: LayerType
    copper_thickness: int = 35_000      # nm（既定 35µm ≒ 1oz）
    enabled: bool = True

    def __post_init__(self):
        if isinstance(self.type, str):
            self.type = LayerType(self.type)


@dataclass
class LayerStack:
    layers: list = field(default_factory=list)

    @classmethod
    def two_layer(cls) -> "LayerStack":
        T = LayerType
        return cls(layers=[
            Layer("top", T.COPPER), Layer("bottom", T.COPPER),
            Layer("top_silk", T.SILK), Layer("bottom_silk", T.SILK),
            Layer("top_mask", T.MASK), Layer("bottom_mask", T.MASK),
            Layer("top_paste", T.PASTE), Layer("bottom_paste", T.PASTE),
            # keepout: 全銅箔層共通の禁止領域
            # top_keepout/bottom_keepout: 該当層のみの禁止領域
            Layer("keepout", T.KEEPOUT),
            Layer("top_keepout", T.KEEPOUT),
            Layer("bottom_keepout", T.KEEPOUT),
            # Mechanical Layers (Protel99SE 風: 製造指示専用、配線判定に絡まない).
            # 例: mech1=外形補助、mech2=V カット、mech3=その他
            Layer("mech1", T.MECHANICAL),
            Layer("mech2", T.MECHANICAL),
            Layer("mech3", T.MECHANICAL),
            Layer("multi", T.MULTI),
        ])

    @classmethod
    def multilayer(cls, copper_count: int) -> "LayerStack":
        if copper_count < 2 or copper_count % 2:
            raise ValueError("copper_count は 2 以上の偶数")
        st = cls.two_layer()
        inner = [Layer(f"inner{i}", LayerType.COPPER)
                 for i in range(1, copper_count - 1)]
        # top の直後に内層を挿入
        st.layers[1:1] = inner
        return st

    def of_type(self, t: LayerType) -> list:
        return [l for l in self.layers if l.type == t]

    @property
    def copper(self) -> list:
        return self.of_type(LayerType.COPPER)

    def layer(self, name: str):
        for l in self.layers:
            if l.name == name:
                return l
        return None

    def to_dict(self) -> dict:
        return {"layers": [{"name": l.name, "type": l.type.value,
                            "copper_thickness": l.copper_thickness,
                            "enabled": l.enabled} for l in self.layers]}

    @classmethod
    def from_dict(cls, d: dict) -> "LayerStack":
        return cls(layers=[Layer(**l) for l in d.get("layers", [])])
