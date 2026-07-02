"""library.symbol — 再利用可能な回路図シンボル定義.

公開API: Symbol
依存:     core, schematic(Component/Pin)
不変条件: Symbol はピン配置のテンプレート。instantiate() で配置済み schematic.Component を生成する
          （テンプレートのピンはコピーされ、共有されない）。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..schematic import Component, Pin

__all__ = ["Symbol"]


@dataclass
class Symbol:
    name: str                          # ライブラリ参照名（libref）
    description: str = ""
    default_footprint: str = ""
    pins: list = field(default_factory=list)   # list[Pin]（テンプレート）

    def instantiate(self, designator: str, at=(0, 0), rotation: int = 0,
                    comment: str = "", footprint: str = "") -> Component:
        return Component(
            designator=designator, libref=self.name,
            comment=comment, footprint=footprint or self.default_footprint,
            at=at, rotation=rotation,
            pins=[Pin(number=p.number, name=p.name, type=p.type,
                      at=p.at, length=p.length, rotation=p.rotation)
                  for p in self.pins],
        )

    def to_dict(self) -> dict:
        return {"name": self.name, "description": self.description,
                "default_footprint": self.default_footprint,
                "pins": [p.to_dict() for p in self.pins]}

    @classmethod
    def from_dict(cls, d: dict) -> "Symbol":
        return cls(name=d["name"], description=d.get("description", ""),
                   default_footprint=d.get("default_footprint", ""),
                   pins=[Pin.from_dict(p) for p in d.get("pins", [])])
