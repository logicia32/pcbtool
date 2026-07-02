"""core.geometry — 点・回転・ミラー・距離・バウンディングボックス.

公開API: Point, pt, add, sub, rotate, transform, manhattan, BBox
依存:     （なし。純粋な整数幾何）
不変条件: 座標は内部単位(nm)の整数 tuple (x, y)。回転角は 0/90/180/270 度に限定。
          浮動小数を持ち回さない（回転は整数で厳密に計算する）。
"""
from __future__ import annotations

from dataclasses import dataclass

__all__ = ["Point", "pt", "add", "sub", "rotate", "transform", "manhattan", "BBox"]

Point = tuple[int, int]


def pt(x, y) -> Point:
    return (int(round(x)), int(round(y)))


def add(a: Point, b: Point) -> Point:
    return (a[0] + b[0], a[1] + b[1])


def sub(a: Point, b: Point) -> Point:
    return (a[0] - b[0], a[1] - b[1])


def rotate(p: Point, deg: int) -> Point:
    """原点まわりに 0/90/180/270 度回転（整数厳密、CCW）。"""
    x, y = p
    deg %= 360
    if deg == 0:
        return (x, y)
    if deg == 90:
        return (-y, x)
    if deg == 180:
        return (-x, -y)
    if deg == 270:
        return (y, -x)
    raise ValueError(f"回転角は 0/90/180/270 のみ: {deg}")


def transform(p: Point, origin: Point, deg: int = 0, mirror: bool = False) -> Point:
    """ローカル座標 p を、原点 origin・回転 deg・X ミラーでワールド座標へ。"""
    x, y = p
    if mirror:
        x = -x
    rx, ry = rotate((x, y), deg)
    return (origin[0] + rx, origin[1] + ry)


def manhattan(a: Point, b: Point) -> int:
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


@dataclass
class BBox:
    """軸並行バウンディングボックス。"""
    min_x: int
    min_y: int
    max_x: int
    max_y: int

    @classmethod
    def of(cls, points) -> "BBox":
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        if not xs:
            return cls(0, 0, 0, 0)
        return cls(min(xs), min(ys), max(xs), max(ys))

    def expand(self, other: "BBox") -> "BBox":
        return BBox(min(self.min_x, other.min_x), min(self.min_y, other.min_y),
                    max(self.max_x, other.max_x), max(self.max_y, other.max_y))

    @property
    def width(self) -> int:
        return self.max_x - self.min_x

    @property
    def height(self) -> int:
        return self.max_y - self.min_y
