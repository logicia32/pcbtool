"""core.units — 単位の正規化と変換.

公開API: to_internal, from_internal, parse_length, format_length, INTERNAL_PER_MIL
依存:     core.errors
不変条件: 内部単位は整数の「ナノメートル(nm)」。全ドメインはこの整数で座標を持つ。
          表示・入出力時のみ mil/mm に変換する。1 mil = 25400 nm, 1 mm = 1_000_000 nm。
"""
from __future__ import annotations

import re

from .errors import FormatError

__all__ = [
    "INTERNAL_PER_MIL", "INTERNAL_PER_MM",
    "to_internal", "from_internal", "parse_length", "format_length",
]

INTERNAL_PER_MIL = 25_400        # 1 mil = 25.4 µm = 25400 nm
INTERNAL_PER_MM = 1_000_000      # 1 mm = 1e6 nm

_FACTORS = {
    "nm": 1,
    "mil": INTERNAL_PER_MIL,
    "mm": INTERNAL_PER_MM,
    "inch": INTERNAL_PER_MIL * 1000,
    "in": INTERNAL_PER_MIL * 1000,
}

_NUM = re.compile(r"^\s*([-+]?\d*\.?\d+)\s*([a-zA-Z]*)\s*$")


def to_internal(value: float, unit: str = "mil") -> int:
    """指定単位の数値を内部単位(nm 整数)へ。"""
    if unit not in _FACTORS:
        raise FormatError(f"未知の単位: {unit!r}")
    return int(round(value * _FACTORS[unit]))


def from_internal(value: int, unit: str = "mil") -> float:
    """内部単位(nm)を指定単位の数値へ。"""
    if unit not in _FACTORS:
        raise FormatError(f"未知の単位: {unit!r}")
    return value / _FACTORS[unit]


def parse_length(text: str, default_unit: str = "mil") -> int:
    """'10mil' '0.5mm' '100' などを内部単位へ。単位省略時は default_unit。"""
    m = _NUM.match(str(text))
    if not m:
        raise FormatError(f"長さとして解釈できません: {text!r}")
    num, unit = m.group(1), (m.group(2) or default_unit).lower()
    return to_internal(float(num), unit)


def format_length(value: int, unit: str = "mil") -> str:
    """内部単位を '123mil' 形式の文字列へ（表示用）。"""
    v = from_internal(value, unit)
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return f"{s}{unit}"
