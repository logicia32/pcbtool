"""library.footprint — 再利用可能な PCB フットプリント定義.

公開API: Footprint
依存:     core, pcb(Pad/ComponentInst/PCB_OBJECTS)
不変条件: Footprint はパッド + シルクのテンプレート。instantiate() で配置済み pcb.ComponentInst
          を生成する（テンプレートのパッドとシルクはディープコピーされて共有しない）。
          シルクは部品ローカル座標。配置時に ComponentInst の at/rotation/side が適用される。
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field

from ..pcb import Pad, ComponentInst, PCB_OBJECTS

__all__ = ["Footprint"]


@dataclass
class Footprint:
    name: str
    description: str = ""
    pads: list = field(default_factory=list)   # list[Pad]（テンプレート）
    silk: list = field(default_factory=list)   # list[Entity]（Track/Arc/Text 等、ローカル座標）

    def instantiate(self, designator: str, at=(0, 0), rotation: int = 0,
                    side: str = "top", value: str = "") -> ComponentInst:
        return ComponentInst(
            designator=designator, footprint=self.name,
            at=at, rotation=rotation, side=side, value=value,
            pads=[Pad(name=p.name, at=p.at, size=p.size, shape=p.shape,
                      hole=p.hole, layer=p.layer, rotation=p.rotation,
                      net=p.net, plated=p.plated)
                  for p in self.pads],
            silk=[deepcopy(s) for s in self.silk],
        )

    def to_dict(self) -> dict:
        return {"name": self.name, "description": self.description,
                "pads": [p.to_dict() for p in self.pads],
                "silk": [s.to_dict() for s in self.silk]}

    @classmethod
    def from_dict(cls, d: dict) -> "Footprint":
        silk_objs = []
        for sd in d.get("silk", []):
            klass = PCB_OBJECTS.get(sd.get("kind", ""))
            if klass:
                silk_objs.append(klass.from_dict(sd))
        return cls(name=d["name"], description=d.get("description", ""),
                   pads=[Pad.from_dict(p) for p in d.get("pads", [])],
                   silk=silk_objs)
