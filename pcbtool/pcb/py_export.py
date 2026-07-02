"""pcb.py_export — Board を Python スクリプトへ one-way export.

公開API: to_python, save_python
依存:     pcb.board, pcb.objects, pcb.rules, pcb.netclass
不変条件: 出力スクリプトは `from pcbtool import pcb as P` で動く。Board.add() で
          1 オブジェクトずつ追加し、再実行で同等の Board を得られる (best-effort)。
          .pcb.json 正規保存と違い、ID や順序保持以上の完全性は保証しない。
          数値は nm 内部単位そのまま (`# nm` コメント付き)。

非対応 / 制限:
  - ComponentInst の pads/silk は Footprint.instantiate を経ない手書き構築になる
    (フットプリントカタログ非依存。再現性最優先)
  - 部品の value/designator は記録する
  - rules は preset 一致を検出して `apply_preset` で表現を試みる (一致しない場合は
    DesignRule(...) を個別に書く)
"""
from __future__ import annotations

from typing import Iterable, List

from .board import Board
from .objects import (Pad, Track, Via, Arc, Fill, Polygon, Text,
                      ComponentInst, PadShape)
from .rules import DesignRule, RuleKind, PRESETS
from .netclass import NetClass

__all__ = ["to_python", "save_python"]


# ----------------------------- ヘルパ ----------------------------------------

def _r(s: str) -> str:
    """Python 文字列リテラル化."""
    return repr(s)


def _pt(p) -> str:
    return f"({int(p[0])}, {int(p[1])})"


def _pts(pts) -> str:
    return "[" + ", ".join(_pt(p) for p in pts) + "]"


def _stack_expr(stack) -> str:
    """LayerStack を表現。標準形 (two_layer / multilayer) と一致すれば短い表現、
    それ以外 (カスタム層名・順序・厚みなど) は from_dict で完全再現する."""
    from .layers import LayerStack
    n = len(stack.copper)
    short = None
    if n == 2:
        short = LayerStack.two_layer()
    elif n >= 2 and n % 2 == 0:
        short = LayerStack.multilayer(n)
    if short is not None and stack.to_dict() == short.to_dict():
        return ("P.LayerStack.two_layer()" if n == 2
                else f"P.LayerStack.multilayer({n})")
    # 完全保存: from_dict 経由
    return f"P.LayerStack.from_dict({stack.to_dict()!r})"


def _rules_match(rs1: list, rs2: list) -> bool:
    """2 つの rules リストが同等か (順序非依存・kind/min/max/preferred/scope 一致)."""
    key = lambda r: (r.kind.value, r.min, r.max, r.preferred, r.scope or "all")
    return sorted(map(key, rs1)) == sorted(map(key, rs2))


def _detect_preset(rules: list) -> str | None:
    """rules が PRESETS のいずれかと一致すれば preset id を返す.

    一致判定は scope=='all' のものだけで比較 (個別 scope 規則は preset 外)."""
    all_scoped = [r for r in rules if (r.scope or "all") == "all"]
    for pid, (_label, fn) in PRESETS.items():
        if _rules_match(all_scoped, fn()):
            return pid
    return None


def _emit_rule(r: DesignRule) -> str:
    parts = [f"kind=P.RuleKind.{r.kind.name}"]
    for k in ("min", "max", "preferred"):
        v = getattr(r, k)
        if v:
            parts.append(f"{k}={int(v)}")
    if (r.scope or "all") != "all":
        parts.append(f"scope={_r(r.scope)}")
    return "P.DesignRule(" + ", ".join(parts) + ")"


# ----------------------------- 各 entity ------------------------------------

def _emit_track(t: Track) -> str:
    return (f"P.Track(start={_pt(t.start)}, end={_pt(t.end)}, "
            f"width={int(t.width)}, layer={_r(t.layer)}, net={_r(t.net)})")


def _emit_via(v: Via) -> str:
    return (f"P.Via(at={_pt(v.at)}, diameter={int(v.diameter)}, "
            f"hole={int(v.hole)}, from_layer={_r(v.from_layer)}, "
            f"to_layer={_r(v.to_layer)}, net={_r(v.net)})")


def _emit_arc(a: Arc) -> str:
    return (f"P.Arc(center={_pt(a.center)}, radius={int(a.radius)}, "
            f"start_angle={float(a.start_angle)}, "
            f"end_angle={float(a.end_angle)}, "
            f"width={int(a.width)}, layer={_r(a.layer)})")


def _emit_fill(f: Fill) -> str:
    return (f"P.Fill(p1={_pt(f.p1)}, p2={_pt(f.p2)}, "
            f"layer={_r(f.layer)}, net={_r(f.net)})")


def _emit_text(t: Text) -> str:
    return (f"P.Text(text={_r(t.text)}, at={_pt(t.at)}, "
            f"height={int(t.height)}, layer={_r(t.layer)}, "
            f"rotation={int(t.rotation)})")


def _emit_polygon(p: Polygon) -> str:
    parts = [f"outline={_pts(p.outline)}",
             f"layer={_r(p.layer)}", f"net={_r(p.net)}"]
    if p.holes:
        holes_str = "[" + ", ".join(_pts(h) for h in p.holes) + "]"
        parts.append(f"holes={holes_str}")
    if not getattr(p, "closed", True):
        parts.append("closed=False")
    return "P.Polygon(" + ", ".join(parts) + ")"


def _emit_pad(p: Pad) -> str:
    parts = [f"name={_r(p.name)}", f"at={_pt(p.at)}",
             f"size={_pt(p.size)}",
             f"shape=P.PadShape.{p.shape.name}"]
    if p.hole:
        parts.append(f"hole={int(p.hole)}")
    if p.layer != "multi":
        parts.append(f"layer={_r(p.layer)}")
    if p.rotation:
        parts.append(f"rotation={int(p.rotation)}")
    if p.net:
        parts.append(f"net={_r(p.net)}")
    if not p.plated:
        parts.append("plated=False")
    return "P.Pad(" + ", ".join(parts) + ")"


def _emit_silk_item(s):
    """対応している silk なら Python 式 (str)、未対応なら None を返す.

    None は呼び出し側で skip + コメント化される (再 exec 時に board に
    None が混入するのを防ぐため)."""
    if isinstance(s, Track):  return _emit_track(s)
    if isinstance(s, Arc):    return _emit_arc(s)
    if isinstance(s, Text):   return _emit_text(s)
    if isinstance(s, Fill):   return _emit_fill(s)
    if isinstance(s, Polygon): return _emit_polygon(s)
    return None


def _emit_component(c: ComponentInst, indent: str = "    ") -> str:
    """ComponentInst は pads/silk を含むので複数行で書く."""
    pads_str = "[\n" + "".join(
        f"{indent}    {_emit_pad(p)},\n" for p in c.pads) + f"{indent}]"
    if c.silk:
        silk_lines = []
        for s in c.silk:
            expr = _emit_silk_item(s)
            if expr is None:
                silk_lines.append(
                    f"{indent}    # 未対応 silk: {type(s).__name__} (skip)\n")
            else:
                silk_lines.append(f"{indent}    {expr},\n")
        silk_str = "[\n" + "".join(silk_lines) + f"{indent}]"
    else:
        silk_str = "[]"
    parts = [
        f"designator={_r(c.designator)}",
        f"footprint={_r(c.footprint)}",
        f"at={_pt(c.at)}",
        f"rotation={int(c.rotation)}",
        f"side={_r(c.side)}",
        f"pads={pads_str}",
        f"silk={silk_str}",
    ]
    if c.value:
        parts.append(f"value={_r(c.value)}")
    return "P.ComponentInst(\n" + "".join(
        f"{indent}    {p},\n" for p in parts) + f"{indent})"


def _emit_object(obj):
    """エンティティ 1 つを Python 式 (str) に変換。未対応なら None."""
    if isinstance(obj, Track):    return _emit_track(obj)
    if isinstance(obj, Via):      return _emit_via(obj)
    if isinstance(obj, Arc):      return _emit_arc(obj)
    if isinstance(obj, Fill):     return _emit_fill(obj)
    if isinstance(obj, Text):     return _emit_text(obj)
    if isinstance(obj, Pad):      return _emit_pad(obj)
    if isinstance(obj, Polygon):  return _emit_polygon(obj)
    if isinstance(obj, ComponentInst):
        return _emit_component(obj)
    return None


# ----------------------------- メイン ----------------------------------------

def to_python(board: Board, *, source_path: str | None = None) -> str:
    """Board を Python ソースコードに直す.

    生成スクリプトを実行すると、`board` という名前で同等の Board が得られる
    (`exec(src, globals)` で `globals["board"]` に入る)。"""
    lines: list[str] = []
    lines.append('"""Auto-generated PCB script.\n')
    lines.append("one-way / best-effort export. 正式保存は .pcb.json を使用。")
    lines.append('再実行すると `board` という名前で Board が構築される。"""')
    if source_path:
        # docstring 内に直挿入すると """ 等の特殊文字で壊れるため、
        # docstring の外 (コメント行) に repr() で安全に出す
        lines.append(f"# Source: {source_path!r}")
    lines.append("from __future__ import annotations")
    lines.append("from pcbtool import pcb as P")
    lines.append("")
    lines.append(f"board = P.Board({_r(board.name)}, "
                 f"stack={_stack_expr(board.stack)})")
    if board.unit != "mil":
        lines.append(f"board.unit = {_r(board.unit)}")
    if board.grid:
        lines.append(f"board.grid = {int(board.grid)}  # nm")
    # outline
    if board.outline:
        lines.append(f"board.outline = {_pts(board.outline)}  # nm")
    # net classes
    for nc in board.net_classes:
        nets_str = "[" + ", ".join(_r(n) for n in nc.nets) + "]"
        lines.append(f"board.net_classes.append("
                     f"P.NetClass(name={_r(nc.name)}, nets={nets_str}))")
    # rules: preset で表せるか試す
    pid = _detect_preset(board.rules)
    extra_rules = [r for r in board.rules
                   if (r.scope or "all") != "all"]
    if pid is not None:
        # preset で all を表現 + 個別 scope のルールを追加
        lines.append(f"# rules: プリセット {_r(pid)} 検出")
        lines.append(
            f"board.rules = P.apply_preset([], {_r(pid)})")
        for r in extra_rules:
            lines.append(f"board.rules.append({_emit_rule(r)})")
    else:
        # 完全に個別出力
        lines.append("board.rules = [")
        for r in board.rules:
            lines.append(f"    {_emit_rule(r)},")
        lines.append("]")
    # objects
    if board.objects:
        lines.append("")
        lines.append("# objects")
        for obj in board.objects:
            expr = _emit_object(obj)
            if expr is None:
                lines.append(f"# 未対応 object: {type(obj).__name__} (skip)")
            else:
                lines.append(f"board.add({expr})")
    return "\n".join(lines) + "\n"


def save_python(board: Board, path) -> str:
    """to_python の結果をファイルに保存. 返り値は保存先 str."""
    from pathlib import Path
    p = Path(path); p.parent.mkdir(parents=True, exist_ok=True)
    src = to_python(board, source_path=None)
    p.write_text(src, encoding="utf-8")
    return str(p)
