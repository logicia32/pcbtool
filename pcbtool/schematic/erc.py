"""schematic.erc — 電気ルールチェック（ルールは registry 自己登録）.

公開API: ERC_RULES, run_erc
依存:     core, schematic.sheet, schematic.netlist
不変条件: 各ルールは関数 (Schematic) -> list[str] で、@ERC_RULES.register("名前") で登録。
          run_erc は登録された全ルールを実行するだけ（ルール追加でこの関数は不変）。
"""
from __future__ import annotations

from ..core import Registry, from_internal
from .sheet import Schematic
from .netlist import build_netlist

__all__ = ["ERC_RULES", "run_erc"]

ERC_RULES = Registry("schematic.erc")


@ERC_RULES.register("duplicate_designator")
def _dup_designator(sch: Schematic) -> list[str]:
    seen: dict[str, int] = {}
    for c in sch.components:
        seen[c.designator] = seen.get(c.designator, 0) + 1
    return [f"designator 重複: {d} ({n}個)" for d, n in seen.items() if n > 1]


@ERC_RULES.register("duplicate_pin")
def _dup_pin(sch: Schematic) -> list[str]:
    out = []
    for c in sch.components:
        nums: dict[str, int] = {}
        for p in c.pins:
            nums[p.number] = nums.get(p.number, 0) + 1
        out += [f"{c.designator}: ピン番号重複 '{k}' ({n}個)"
                for k, n in nums.items() if n > 1]
    return out


@ERC_RULES.register("grid_alignment")
def _grid(sch: Schematic) -> list[str]:
    g = sch.grid
    if g <= 0:
        return []
    out = []
    for c in sch.components:
        for p in c.pins:
            wx, wy = c.pin_world(p)
            if wx % g or wy % g:
                out.append(f"{c.designator}.{p.number}: ピン端"
                           f"({from_internal(wx)},{from_internal(wy)}mil)がグリッド外")
    return out


@ERC_RULES.register("connectivity")
def _connectivity(sch: Schematic) -> list[str]:
    nl = build_netlist(sch)
    out = [f"未接続ピン: {d}.{p}" for d, p in nl.unconnected_pins]
    out += [f"ネット名衝突: {c} → '{name}' を採用" for name, c in nl.name_conflicts]
    for net in nl.nets:
        if len(net.nodes) == 1 and not net.name.startswith("N$"):
            out.append(f"ネット '{net.name}' はノードが1つだけ")
    return out


def run_erc(sch: Schematic) -> list[str]:
    """登録済みの全 ERC ルールを実行し、指摘を集約。"""
    issues: list[str] = []
    for _name, rule in ERC_RULES.items():
        issues += rule(sch)
    return issues
