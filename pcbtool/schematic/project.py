"""schematic.project — 複数シートを束ねたプロジェクトのネットリスト.

公開API: ProjectNet, combined_netlist
依存:     core, schematic.netlist, schematic.sheet
不変条件: 各シートのネットを算出し、**グローバル名（NetLabel/PowerPort/Port/SheetSymbol entry）が
          一致するネットをシート跨ぎで結合**する（フラット結線）。自動採番ネット(N$xxxx)はローカル扱い。
          ノードは "シート名:Designator.pin" で表す。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .sheet import Schematic
from .netlist import build_netlist

__all__ = ["ProjectNet", "combined_netlist"]


@dataclass
class ProjectNet:
    name: str
    nodes: list = field(default_factory=list)   # ["sheet:desig.pin", ...]
    sheets: list = field(default_factory=list)  # 関与シート名


@dataclass
class ProjectNetlist:
    nets: list
    issues: list
    sheets: list


def combined_netlist(sheets: dict) -> ProjectNetlist:
    """sheets: {シート名: Schematic} → 結合ネットリスト。"""
    globals_: dict[str, ProjectNet] = {}
    locals_: list[ProjectNet] = []

    for sname, sch in sheets.items():
        for net in build_netlist(sch).nets:
            nodes = [f"{sname}:{d}.{p}" for d, p in net.nodes]
            if net.name.startswith("N$"):                      # ローカル（結合しない）
                locals_.append(ProjectNet(name=f"{sname}/{net.name}",
                                          nodes=nodes, sheets=[sname]))
            else:                                              # グローバル名で結合
                g = globals_.setdefault(net.name, ProjectNet(name=net.name))
                g.nodes += nodes
                if sname not in g.sheets:
                    g.sheets.append(sname)

    nets = sorted(globals_.values(), key=lambda n: n.name) + \
        sorted(locals_, key=lambda n: n.name)

    issues = []
    for g in globals_.values():
        if len(g.nodes) <= 1:
            issues.append(f"グローバルネット '{g.name}' のノードが{len(g.nodes)}個"
                          f"（接続先不足の可能性）")
    return ProjectNetlist(nets=nets, issues=issues, sheets=list(sheets))
