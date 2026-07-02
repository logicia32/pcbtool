"""pcb.io — 正準 JSON (*.pcb.json) の読み書き.

公開API: FORMAT, VERSION, to_dict, from_dict, save, load
依存:     core, pcb.objects(PCB_OBJECTS), pcb.layers, pcb.board, pcb.rules
不変条件: top-level オブジェクトは kind で PCB_OBJECTS から復元。
          新プリミティブが登録済みなら本ファイルは変更不要。
"""
from __future__ import annotations

import json
from pathlib import Path

from ..core import FormatError
from .objects import PCB_OBJECTS
from .layers import LayerStack
from .board import Board
from .rules import DesignRule
from .netclass import NetClass

__all__ = ["FORMAT", "VERSION", "to_dict", "from_dict", "save", "load"]

FORMAT = "pcbtool.pcb"
VERSION = 1


def to_dict(board: Board) -> dict:
    return {
        "format": FORMAT, "version": VERSION,
        "name": board.name, "unit": board.unit, "grid": board.grid,
        "visible_grid_fine": board.visible_grid_fine,
        "visible_grid_coarse": board.visible_grid_coarse,
        "grid_style": board.grid_style,
        "outline_width": board.outline_width,
        "stack": board.stack.to_dict(),
        "rules": [r.to_dict() for r in board.rules],
        "net_classes": [c.to_dict() for c in board.net_classes],
        "outline": [list(p) for p in board.outline],
        "objects": [o.to_dict() for o in board.objects],
    }


def _coerce_int(value, default: int) -> int:
    """JSON 由来の値を int に安全変換。None/壊れた値は default にフォールバック."""
    try:
        if value is None or isinstance(value, bool):
            return int(default)
        return int(value)
    except (TypeError, ValueError):
        return int(default)


def _migrate_stack(d_stack: dict | None) -> LayerStack:
    """旧 .pcb.json の stack に Phase 10 で追加された mech1/2/3 が無ければ補う.

    保存済み copper 層は保持し、technical 系のみ補完する."""
    if not d_stack:
        return LayerStack.two_layer()
    stack = LayerStack.from_dict(d_stack)
    existing_names = {l.name for l in stack.layers}
    from .layers import LayerType, Layer
    for name in ("mech1", "mech2", "mech3"):
        if name not in existing_names:
            stack.layers.append(Layer(name, LayerType.MECHANICAL))
    return stack


def from_dict(d: dict) -> Board:
    # JSON ルートが dict 以外 (null/list/str/数値) のとき、
    # d.get() で AttributeError を出す代わりに公開 IO らしく FormatError に正規化。
    if not isinstance(d, dict):
        raise FormatError(f"PCB JSON ルートは object である必要があります: {type(d).__name__}")
    if d.get("format") != FORMAT:
        raise FormatError(f"未対応フォーマット: {d.get('format')!r}")
    _defaults = Board()
    grid_style = d.get("grid_style", _defaults.grid_style)
    if grid_style not in ("lines", "dots"):
        grid_style = _defaults.grid_style
    # optional list フィールド (rules/outline/net_classes/objects) が
    # 明示的に null だと `for ... in None` で TypeError。`or []` で空リスト化.
    board = Board(
        name=d.get("name", "Board1"), unit=d.get("unit", "mil"),
        grid=_coerce_int(d.get("grid"), _defaults.grid),
        visible_grid_fine=_coerce_int(
            d.get("visible_grid_fine"), _defaults.visible_grid_fine),
        visible_grid_coarse=_coerce_int(
            d.get("visible_grid_coarse"), _defaults.visible_grid_coarse),
        grid_style=grid_style,
        outline_width=_coerce_int(
            d.get("outline_width"), _defaults.outline_width),
        stack=_migrate_stack(d.get("stack")),
        rules=[DesignRule.from_dict(r) for r in (d.get("rules") or [])],
        outline=[tuple(p) for p in (d.get("outline") or [])],
    )
    # net_classes は add_net_class() 経由で投入し、整合性検証
    # (1 net = 1 class) を JSON 読込時にも適用する。省略可（旧フォーマット互換）。
    for cd in (d.get("net_classes") or []):
        board.add_net_class(NetClass.from_dict(cd))
    for od in (d.get("objects") or []):
        kind = od.get("kind") if isinstance(od, dict) else None
        klass = PCB_OBJECTS.get(kind) if kind else None
        if klass is None:
            # 未知 kind / 欠落 kind で KeyError/AttributeError ではなく
            # 公開 IO らしく FormatError に正規化 (呼び出し側が json 由来のエラーを
            # 一様にハンドリングできる)。
            raise FormatError(f"未知 PCB object kind: {kind!r}")
        board.objects.append(klass.from_dict(od))
    return board


def save(board: Board, path) -> None:
    Path(path).write_text(json.dumps(to_dict(board), indent=2, ensure_ascii=False),
                          encoding="utf-8")


def load(path) -> Board:
    return from_dict(json.loads(Path(path).read_text(encoding="utf-8")))
