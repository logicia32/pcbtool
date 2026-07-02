"""schematic.sheet — 回路図ルート(Schematic) と Sheet メタデータ.

公開API: Sheet, Schematic
依存:     core, schematic.objects
不変条件: Schematic は top-level オブジェクトを単一の flat list `objects` で保持する。
          種別ごとのフィールドを増やさない（新プリミティブでもこの容器は不変）。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..core import to_internal, ValidationError
from .objects import Component, Junction

__all__ = ["Sheet", "Schematic"]


@dataclass
class Sheet:
    name: str = "Sheet1"
    size: str = "A4"
    width: int = field(default_factory=lambda: to_internal(11000, "mil"))
    height: int = field(default_factory=lambda: to_internal(8500, "mil"))


@dataclass
class Schematic:
    sheet: Sheet = field(default_factory=Sheet)
    objects: list = field(default_factory=list)   # list[Entity]（top-level のみ）
    grid: int = field(default_factory=lambda: to_internal(100, "mil"))
    unit: str = "mil"

    # --- アクセサ -----------------------------------------------------------
    def of_kind(self, kind: str) -> list:
        return [o for o in self.objects if getattr(o, "KIND", None) == kind]

    @property
    def components(self) -> list:
        return self.of_kind("component")

    def component(self, designator: str):
        for c in self.components:
            if c.designator == designator:
                return c
        return None

    # --- 編集 ---------------------------------------------------------------
    def add(self, obj):
        if isinstance(obj, Component) and self.component(obj.designator):
            raise ValidationError(f"designator 重複: {obj.designator}")
        self.objects.append(obj)
        return obj

    def add_junction(self, at) -> Junction:
        return self.add(Junction(at=at))
