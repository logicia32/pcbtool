"""gui.inspect_model — Inspector の「Entity ↔ フォーム」変換（Qt 非依存）.

公開API: InspectField, describe_entity, apply_fields
依存:     core(parse_length/format_length), pcb(objects)
不変条件: GUI ライブラリ非依存。フォームは順序付きの InspectField のリストとして
          表現し、UI 層が QLineEdit/QComboBox に対応付ける。
          パッドは ComponentInst 配下の単なる読取り対象。位置・サイズ・形状は
          フットプリント由来なので個別編集はサポートせず、ネットのみ編集可。
"""
from __future__ import annotations

from dataclasses import dataclass

from ..core import format_length, parse_length, FormatError
from ..pcb import Track, Via, ComponentInst, Pad

__all__ = ["InspectField", "describe_entity", "apply_fields"]


@dataclass
class InspectField:
    """Inspector の 1 入力欄。UI 層が QLineEdit / QComboBox / readonly QLabel に振り分ける。"""
    name: str          # キー (英小文字)
    label: str         # 表示ラベル (日本語)
    value: str         # 現在値（編集可能なものは文字列形）
    kind: str = "text"     # "text" / "choice" / "readonly"
    choices: tuple = ()    # kind="choice" のときの選択肢


def _length(v: int) -> str:
    return format_length(v, "mil")


def describe_entity(entity, *, board=None) -> tuple:
    """entity → (見出し, [InspectField, ...]) の組を返す。

    対応:
      Track       : width / layer / net / net_class(読取)
      Via         : diameter / hole / from_layer / to_layer / net / net_class(読取) / x / y(読取)
      ComponentInst: designator / footprint / x / y / rotation / side
      Pad(タプル) : 親部品 + ピン情報の表示。net のみ編集可。net_class は読取表示。
      None        : ヘッダのみ ("選択なし")
    """
    if entity is None:
        return ("No selection", [])

    copper = [l.name for l in (board.stack.layers if board else [])
              if getattr(l.type, "value", "") == "copper"] if board else []
    nets = sorted(board.nets()) if board else []

    def _net_class_of(net: str) -> str:
        if board is None or not net:
            return ""
        c = board.net_class_of(net)
        return c.name if c else ""

    if isinstance(entity, Track):
        title = f"Track — net={entity.net or '?'}"
        fields = [
            InspectField("width", "Width", _length(entity.width)),
            InspectField("layer", "Layer", entity.layer, kind="choice",
                         choices=tuple(copper) if copper else (entity.layer,)),
            InspectField("net",   "Net", entity.net or "", kind="choice",
                         choices=("",) + tuple(nets)),
            InspectField("net_class", "Class", _net_class_of(entity.net) or "(none)",
                         kind="readonly"),
            InspectField("start", "Start", f"{entity.start[0]},{entity.start[1]}",
                         kind="readonly"),
            InspectField("end",   "End", f"{entity.end[0]},{entity.end[1]}",
                         kind="readonly"),
        ]
        return (title, fields)

    if isinstance(entity, Via):
        title = f"Via — net={entity.net or '?'}"
        layer_choices = tuple(copper) if copper else (entity.from_layer, entity.to_layer)
        return (title, [
            InspectField("diameter", "Diameter", _length(entity.diameter)),
            InspectField("hole",     "Hole", _length(entity.hole)),
            InspectField("from_layer", "From layer", entity.from_layer,
                         kind="choice", choices=layer_choices),
            InspectField("to_layer",   "To layer", entity.to_layer,
                         kind="choice", choices=layer_choices),
            InspectField("net",       "Net", entity.net or "", kind="choice",
                         choices=("",) + tuple(nets)),
            InspectField("net_class", "Class", _net_class_of(entity.net) or "(none)",
                         kind="readonly"),
            InspectField("x", "X", str(entity.at[0]), kind="readonly"),
            InspectField("y", "Y", str(entity.at[1]), kind="readonly"),
        ])

    if isinstance(entity, ComponentInst):
        title = f"Component — {entity.designator}"
        return (title, [
            InspectField("designator", "Designator", entity.designator),
            InspectField("footprint",  "Footprint", entity.footprint, kind="readonly"),
            InspectField("x", "X (nm)", str(entity.at[0])),
            InspectField("y", "Y (nm)", str(entity.at[1])),
            InspectField("rotation", "Rotation (°)", str(entity.rotation),
                         kind="choice", choices=("0", "90", "180", "270")),
            InspectField("side", "Side", entity.side,
                         kind="choice", choices=("top", "bottom")),
        ])

    if isinstance(entity, tuple) and len(entity) == 2 \
            and isinstance(entity[0], ComponentInst) and isinstance(entity[1], Pad):
        comp, pad = entity
        title = f"Pad — {comp.designator}.{pad.name}"
        return (title, [
            InspectField("desc",  "Pin", f"{comp.designator}.{pad.name}",
                         kind="readonly"),
            InspectField("layer", "Layer", pad.layer, kind="readonly"),
            InspectField("shape", "Shape", pad.shape.value, kind="readonly"),
            InspectField("size",  "Size", f"{_length(pad.size[0])} x {_length(pad.size[1])}",
                         kind="readonly"),
            InspectField("hole",  "Hole", _length(pad.hole), kind="readonly"),
            InspectField("net",   "Net", pad.net or "", kind="choice",
                         choices=("",) + tuple(nets)),
            InspectField("net_class", "Class", _net_class_of(pad.net) or "(none)",
                         kind="readonly"),
        ])

    return (f"Other ({type(entity).__name__})", [])


# ----------------------------- 適用（編集→反映） ---------------------------

class _DirtyResult:
    """apply_fields が UI へ返す結果。"""
    __slots__ = ("ok", "changed", "message")

    def __init__(self, ok: bool, changed: int = 0, message: str = ""):
        self.ok = ok
        self.changed = changed
        self.message = message

    def __bool__(self):
        return self.ok


def _parse_int(s: str) -> int:
    return int(round(float(s)))


def apply_fields(entity, values: dict) -> _DirtyResult:
    """values (dict[name, str]) を entity に反映。変更数 + 成否を返す。

    二段階適用: まず全フィールドを parse/validate してパッチ辞書に集め、すべて
    成功した場合だけ実体へ反映する。途中で失敗した場合は entity を一切変更しない
    （部分書き込みによる「保存はされないが値だけ汚れている」状態を防ぐ）。
    型変換エラーは _DirtyResult(ok=False, message=...) で返す。
    Pad は (component, pad) タプルで net のみ書き換える。"""
    try:
        if isinstance(entity, Track):
            patch = {}
            if "width" in values:
                patch["width"] = parse_length(values["width"])
            if "layer" in values:
                patch["layer"] = values["layer"]
            if "net" in values:
                patch["net"] = values["net"]
            return _commit(entity, patch)

        if isinstance(entity, Via):
            patch = {}
            if "diameter" in values:
                patch["diameter"] = parse_length(values["diameter"])
            if "hole" in values:
                patch["hole"] = parse_length(values["hole"])
            if "from_layer" in values:
                patch["from_layer"] = values["from_layer"]
            if "to_layer" in values:
                patch["to_layer"] = values["to_layer"]
            if "net" in values:
                patch["net"] = values["net"]
            return _commit(entity, patch)

        if isinstance(entity, ComponentInst):
            patch = {}
            if "designator" in values:
                patch["designator"] = values["designator"]
            new_at = list(entity.at)
            if "x" in values:
                new_at[0] = _parse_int(values["x"])
            if "y" in values:
                new_at[1] = _parse_int(values["y"])
            if "x" in values or "y" in values:
                patch["at"] = tuple(new_at)
            if "rotation" in values:
                r = int(values["rotation"]) % 360
                if r not in (0, 90, 180, 270):
                    return _DirtyResult(False, message=f"rotation must be 0/90/180/270: {r}")
                patch["rotation"] = r
            if "side" in values:
                if values["side"] not in ("top", "bottom"):
                    return _DirtyResult(
                        False, message=f"side must be top/bottom: {values['side']!r}")
                patch["side"] = values["side"]
            return _commit(entity, patch)

        if isinstance(entity, tuple) and len(entity) == 2 \
                and isinstance(entity[0], ComponentInst) and isinstance(entity[1], Pad):
            _comp, pad = entity
            patch = {}
            if "net" in values:
                patch["net"] = values["net"]
            return _commit(pad, patch)

        return _DirtyResult(False, message=f"Unsupported selection: {type(entity).__name__}")

    except FormatError as e:
        return _DirtyResult(False, message=f"Value parse failure: {e}")
    except ValueError as e:
        return _DirtyResult(False, message=f"Numeric conversion failure: {e}")


def _commit(entity, patch: dict) -> _DirtyResult:
    """patch の (attr, new_value) のうち、現値と異なるものを atomic に反映。

    すべて事前に parse/validate されたあとに呼ぶこと（ここで失敗してはいけない）。"""
    changed = 0
    for k, v in patch.items():
        if getattr(entity, k) != v:
            setattr(entity, k, v)
            changed += 1
    return _DirtyResult(True, changed=changed,
                        message=(f"{changed} field(s) updated" if changed else "no changes"))
