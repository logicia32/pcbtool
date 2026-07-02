"""schematic — 回路図ドメイン（core にのみ依存）。

公開窓口。内部実装ファイルへ外部から直接 import しないこと。
"""
from .objects import (
    OBJECTS, PinType, PortType, Pin, Component, Wire, Bus,
    NetLabel, PowerPort, Port, Junction, SheetSymbol,
)
from .sheet import Sheet, Schematic
from .netlist import Net, NetlistResult, build_netlist
from .erc import ERC_RULES, run_erc
from .project import combined_netlist, ProjectNet
from . import io

__all__ = [
    "OBJECTS", "PinType", "PortType", "Pin", "Component", "Wire", "Bus",
    "NetLabel", "PowerPort", "Port", "Junction", "SheetSymbol",
    "Sheet", "Schematic", "Net", "NetlistResult", "build_netlist",
    "ERC_RULES", "run_erc", "combined_netlist", "ProjectNet", "io",
]
