"""pcb.rules — デザインルール定義 + プリセット.

公開API: RuleKind, DesignRule, default_rules, preset_standard, preset_fine,
        preset_high_voltage, PRESETS, apply_preset
依存:     core
不変条件: ルールは kind と数値(内部単位 nm)を持つ。スコープは "all"/"net:..."/
          "net_class:..."/"layer:..." を取る。DRC 本体(drc.py)が解釈する。
          プリセットは毎回新インスタンスを返す (共有ミュータブル回避)。
          apply_preset は scope=="all" のルールのみ置換し、個別 scope は維持。
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from ..core import to_internal

__all__ = [
    "RuleKind", "DesignRule", "default_rules",
    "preset_standard", "preset_fine", "preset_high_voltage",
    "PRESETS", "apply_preset",
]


class RuleKind(str, Enum):
    CLEARANCE = "clearance"          # 異ネット間の最小間隔
    WIDTH = "width"                  # 配線最小幅
    HOLE_SIZE = "hole_size"          # 最小ドリル径
    ANNULAR_RING = "annular_ring"    # 最小アニュラリング
    EDGE_CLEARANCE = "edge_clearance"  # 基板外形 (V カット縁) と銅箔の最小距離


@dataclass
class DesignRule:
    kind: RuleKind
    min: int = 0
    max: int = 0
    preferred: int = 0
    scope: str = "all"

    def __post_init__(self):
        if isinstance(self.kind, str):
            self.kind = RuleKind(self.kind)

    def to_dict(self) -> dict:
        return {"kind": self.kind.value, "min": self.min, "max": self.max,
                "preferred": self.preferred, "scope": self.scope}

    @classmethod
    def from_dict(cls, d: dict) -> "DesignRule":
        return cls(kind=d["kind"], min=d.get("min", 0), max=d.get("max", 0),
                   preferred=d.get("preferred", 0), scope=d.get("scope", "all"))


def _m(v, unit="mil") -> int:
    return to_internal(v, unit)


# --- プリセット ---------------------------------------------------------------
# それぞれ毎回新しい list[DesignRule] を返す (board.rules への代入で
# 共有ミュータブル状態にならないように)。

def preset_standard() -> list:
    """標準: 一般的な 2 層ボード (mil 系)。default_rules と同じ。

    EDGE_CLEARANCE は意図的に未指定 — DRC 既定 (12mil) に任せる
    (ルール未指定時のフォールバックを尊重し、append 順依存を避ける)。"""
    return [
        DesignRule(RuleKind.CLEARANCE, min=_m(10)),
        DesignRule(RuleKind.WIDTH, min=_m(8), preferred=_m(10), max=_m(50)),
        DesignRule(RuleKind.HOLE_SIZE, min=_m(12)),
        DesignRule(RuleKind.ANNULAR_RING, min=_m(5)),
    ]


def preset_fine() -> list:
    """細密: 6mil/6mil クラス、ピッチ細かい SMT 向け。"""
    return [
        DesignRule(RuleKind.CLEARANCE, min=_m(6)),
        DesignRule(RuleKind.WIDTH, min=_m(6), preferred=_m(8), max=_m(40)),
        DesignRule(RuleKind.HOLE_SIZE, min=_m(8)),
        DesignRule(RuleKind.ANNULAR_RING, min=_m(4)),
        DesignRule(RuleKind.EDGE_CLEARANCE, min=_m(15)),
    ]


def preset_high_voltage() -> list:
    """高耐圧: 20mil clearance、大きめ edge_clearance、太いトレース。"""
    return [
        DesignRule(RuleKind.CLEARANCE, min=_m(20)),
        DesignRule(RuleKind.WIDTH, min=_m(15), preferred=_m(20), max=_m(80)),
        DesignRule(RuleKind.HOLE_SIZE, min=_m(20)),
        DesignRule(RuleKind.ANNULAR_RING, min=_m(8)),
        DesignRule(RuleKind.EDGE_CLEARANCE, min=_m(40)),
    ]


# 名前 → プリセット関数。GUI ComboBox や CLI から参照する。
# 表示名は日本語の二要素タプル (id, label) ではなく、id→(label, fn) で持つ。
PRESETS: dict = {
    "standard":     ("標準",   preset_standard),
    "fine":         ("細密",   preset_fine),
    "high_voltage": ("高耐圧", preset_high_voltage),
}


def apply_preset(rules: list, preset_id: str) -> list:
    """既存 rules に preset を適用した新 list を返す。

    scope == "all" のルールだけを preset で置換し、net/net_class/layer に
    紐づく個別ルールは維持する (ユーザがネット個別に詰めた値を消さない)。
    """
    if preset_id not in PRESETS:
        raise ValueError(f"unknown preset: {preset_id}")
    _, fn = PRESETS[preset_id]
    preset = fn()
    # scope="all" 以外を残し、後ろに preset を連結
    keep = [r for r in rules if (r.scope or "all") != "all"]
    return keep + preset


def default_rules() -> list:
    """Board.rules のデフォルト値。preset_standard の別名 (後方互換)。"""
    return preset_standard()
