"""pcb — 基板ドメイン（core にのみ依存）。

公開窓口。内部実装ファイルへ外部から直接 import しないこと。
"""
from .layers import LayerType, Layer, LayerStack
from .objects import (
    PCB_OBJECTS, PadShape, Pad, Track, Via, Arc, Fill, Polygon, Text, ComponentInst,
)
from .rules import (RuleKind, DesignRule, default_rules,
                    preset_standard, preset_fine, preset_high_voltage,
                    PRESETS, apply_preset)
from . import py_export
from .netclass import NetClass
from .board import Board
from .drc import DRC_RULES, DRCIssue, run_drc
from .routing import Ratsnest, net_terminals, ratsnest
from .component_silk import world_silk
from .bbox import (component_local_bbox, component_world_bbox, outline_bbox,
                    BoxNm, EMPTY_BBOX)
from .autoroute import RouteResult, FailedConnection, autoroute
from .pour import gnd_pour
from .fanout import fanout_pad
from . import io

__all__ = [
    "LayerType", "Layer", "LayerStack",
    "PCB_OBJECTS", "PadShape", "Pad", "Track", "Via", "Arc", "Fill",
    "Polygon", "Text", "ComponentInst",
    "RuleKind", "DesignRule", "default_rules",
    "preset_standard", "preset_fine", "preset_high_voltage",
    "PRESETS", "apply_preset",
    "NetClass", "Board", "py_export",
    "DRC_RULES", "DRCIssue", "run_drc",
    "Ratsnest", "net_terminals", "ratsnest", "world_silk",
    "RouteResult", "FailedConnection", "autoroute", "gnd_pour",
    "fanout_pad", "io",
]
