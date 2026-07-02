"""schematic.netlist — 幾何配置 → 電気ネット導出.

公開API: Net, NetlistResult, build_netlist
依存:     core, schematic.objects, schematic.sheet
不変条件: 接続規則 ——
  - 1 本の Wire / Bus の全頂点は同一ネット（1 本の導体）。
  - 同一座標の端子（ピン端 / 導体頂点 / NetLabel / PowerPort / Port / Junction）は接続。
  - 名前は NetLabel/PowerPort/Port を最優先、無ければ Bus 名、無ければ自動採番 (N$xxxx)。
  - 同一ネットに複数の明示名 → 衝突として報告。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .sheet import Schematic

__all__ = ["Net", "NetlistResult", "build_netlist"]


@dataclass
class Net:
    name: str
    nodes: list = field(default_factory=list)   # list[(designator, pin_number)]


@dataclass
class NetlistResult:
    nets: list
    unconnected_pins: list
    name_conflicts: list

    def named(self) -> dict:
        return {n.name: n for n in self.nets}


class _UF:
    def __init__(self, n): self.p = list(range(n))
    def find(self, x):
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]; x = self.p[x]
        return x
    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb: self.p[ra] = rb


def build_netlist(sch: Schematic) -> NetlistResult:
    terminals: list[dict] = []
    conductor_groups: list[list[int]] = []   # 各導体(Wire/Bus)の端子indexまとめ

    def add_term(pt, kind, **kw):
        terminals.append({"pt": pt, "kind": kind, **kw})
        return len(terminals) - 1

    for c in sch.components:
        for pin in c.pins:
            if pin.type.value == "nc":
                continue
            add_term(c.pin_world(pin), "pin", designator=c.designator, pin=pin.number)
    for w in sch.of_kind("wire"):
        conductor_groups.append([add_term(p, "wire") for p in w.points])
    for b in sch.of_kind("bus"):
        conductor_groups.append([add_term(p, "bus", busname=b.name) for p in b.points])
    for l in sch.of_kind("net_label"):
        add_term(l.at, "name", name=l.text, priority=2)
    for p in sch.of_kind("power_port"):
        add_term(p.at, "name", name=p.net, priority=2)
    for p in sch.of_kind("port"):
        add_term(p.at, "name", name=p.name, priority=2)
    for ss in sch.of_kind("sheet_symbol"):       # 階層シートの各 entry は名前付き端子
        for i, e in enumerate(ss.entries):
            add_term(ss.entry_point(i), "name", name=e.get("name", ""), priority=2)
    for j in sch.of_kind("junction"):
        add_term(j.at, "junction")

    uf = _UF(len(terminals))
    for g in conductor_groups:
        for k in range(1, len(g)):
            uf.union(g[0], g[k])
    by_pt: dict = {}
    for i, t in enumerate(terminals):
        by_pt.setdefault(t["pt"], []).append(i)
    for ids in by_pt.values():
        for k in range(1, len(ids)):
            uf.union(ids[0], ids[k])

    groups: dict = {}
    for i in range(len(terminals)):
        groups.setdefault(uf.find(i), []).append(i)

    nets, conflicts, unconnected, auto = [], [], [], 0
    for members in groups.values():
        pins = sorted((terminals[i]["designator"], terminals[i]["pin"])
                      for i in members if terminals[i]["kind"] == "pin")
        explicit = sorted({terminals[i]["name"] for i in members
                           if terminals[i]["kind"] == "name"})
        busnames = sorted({terminals[i]["busname"] for i in members
                           if terminals[i]["kind"] == "bus" and terminals[i]["busname"]})
        if not pins and not explicit:
            continue
        if explicit:
            name = explicit[0]
            if len(explicit) > 1:
                conflicts.append((name, explicit))
        elif busnames:
            name = busnames[0]
        else:
            auto += 1
            name = f"N${auto:04d}"
        if len(pins) == 1 and not explicit:
            unconnected.append(pins[0])
        nets.append(Net(name=name, nodes=pins))

    nets.sort(key=lambda n: n.name)
    return NetlistResult(nets=nets, unconnected_pins=sorted(unconnected),
                         name_conflicts=conflicts)
