"""core.entity — 永続オブジェクトの基底と汎用シリアライズ.

公開API: Entity, encode, decode_point
依存:     core.geometry
不変条件: 永続化される全オブジェクトは Entity を継承し、クラス変数 KIND を持つ。
          to_dict は dataclass フィールドから汎用生成（追加プリミティブでも書き直し不要）。
          from_dict は各クラスが定義する（ネスト復元の明示性のため）。
"""
from __future__ import annotations

from dataclasses import fields, is_dataclass
from enum import Enum
from typing import ClassVar

from .geometry import Point, rotate as _rotate

__all__ = ["Entity", "encode", "decode_point"]


def encode(value):
    """任意のモデル値を JSON 化可能な形へ（汎用・型情報不要）。"""
    if isinstance(value, Entity):
        return value.to_dict()
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, tuple):
        return list(value)
    if isinstance(value, list):
        return [encode(v) for v in value]
    if isinstance(value, dict):
        return {k: encode(v) for k, v in value.items()}
    return value


def decode_point(v) -> Point:
    return (int(v[0]), int(v[1]))


class Entity:
    """全永続オブジェクトの基底。dataclass と併用する。

    幾何編集(translate/rotate)は宣言的: 各サブクラスが「点」「点列」フィールド名を
    GEOM_POINTS / GEOM_POINT_LISTS で宣言する。寸法(size 等)は宣言しないので変換されない。
    rotation フィールドを持つ場合、rotate で回転角も加算する（部品のその場回転）。
    """
    KIND: ClassVar[str] = ""
    GEOM_POINTS: ClassVar[tuple] = ()        # 平行移動/回転する点フィールド名
    GEOM_POINT_LISTS: ClassVar[tuple] = ()   # 同・点列フィールド名

    def translate(self, dx: int, dy: int) -> None:
        for n in self.GEOM_POINTS:
            x, y = getattr(self, n)
            setattr(self, n, (x + dx, y + dy))
        for n in self.GEOM_POINT_LISTS:
            setattr(self, n, [(x + dx, y + dy) for x, y in getattr(self, n)])

    def rotate(self, deg: int, center: Point = (0, 0)) -> None:
        cx, cy = center

        def r(p):
            rx, ry = _rotate((p[0] - cx, p[1] - cy), deg)
            return (rx + cx, ry + cy)
        for n in self.GEOM_POINTS:
            setattr(self, n, r(getattr(self, n)))
        for n in self.GEOM_POINT_LISTS:
            setattr(self, n, [r(p) for p in getattr(self, n)])
        if hasattr(self, "rotation"):
            self.rotation = (int(getattr(self, "rotation")) + deg) % 360

    def to_dict(self) -> dict:
        if not is_dataclass(self):
            raise TypeError(f"{type(self).__name__} は dataclass である必要があります")
        d: dict = {"kind": self.KIND}
        for f in fields(self):
            d[f.name] = encode(getattr(self, f.name))
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Entity":
        raise NotImplementedError(f"{cls.__name__}.from_dict 未実装")
