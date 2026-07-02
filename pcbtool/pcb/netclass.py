"""pcb.netclass — ネットをグループ化する NetClass.

公開API: NetClass
依存:     なし（core にも依存しない純粋データ）
不変条件: NetClass はネット名の集合。1 つのネットが複数クラスに属することは
          想定しない（Board 側の正規化責任）。クラス名はユニークかつ識別子。
          ルールから "net_class:NAME" でスコープ指定するときに参照される。
"""
from __future__ import annotations

from dataclasses import dataclass, field

__all__ = ["NetClass"]


@dataclass
class NetClass:
    name: str = ""
    nets: set = field(default_factory=set)
    description: str = ""

    def __post_init__(self):
        # JSON から読むと list で入る。集合に正規化する。
        if not isinstance(self.nets, set):
            self.nets = set(self.nets or ())

    def contains(self, net: str) -> bool:
        return bool(net) and net in self.nets

    def to_dict(self) -> dict:
        return {"name": self.name,
                "nets": sorted(self.nets),
                "description": self.description}

    @classmethod
    def from_dict(cls, d: dict) -> "NetClass":
        return cls(name=d.get("name", ""),
                   nets=set(d.get("nets", [])),
                   description=d.get("description", ""))
