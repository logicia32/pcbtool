"""pcb.board — 基板ルート(Board).

公開API: Board
依存:     core, pcb.layers, pcb.objects, pcb.rules, pcb.netclass
不変条件: Board は top-level オブジェクトを flat list `objects` で保持（種別フィールドを増やさない）。
          レイヤスタック・デザインルール・基板外形(outline)・ネットクラス一覧を併せ持つ。
          ルール解決はスコープ特異性順 (net > net_class > layer > all) で最も specific
          なものを返す（rule(kind, net=..., layer=...) で context を渡す）。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..core import to_internal, ValidationError
from .layers import LayerStack
from .objects import ComponentInst
from .rules import default_rules
from .netclass import NetClass

__all__ = ["Board"]


# スコープ特異性: 大きいほど優先される
_SCOPE_PRIORITY = {"net": 4, "net_class": 3, "layer": 2, "all": 1}


@dataclass
class Board:
    name: str = "Board1"
    stack: LayerStack = field(default_factory=LayerStack.two_layer)
    objects: list = field(default_factory=list)       # list[Entity]
    rules: list = field(default_factory=default_rules)  # list[DesignRule]
    outline: list = field(default_factory=list)        # list[Point] 基板外形
    grid: int = field(default_factory=lambda: to_internal(25, "mil"))
    unit: str = "mil"
    net_classes: list = field(default_factory=list)    # list[NetClass]
    # Protel99SE 流: 表示グリッドはスナップとは独立 (Snap=配置, Visible=見え方のみ)
    # 値 0 = OFF。視認用に「細 (fine)」「粗 (coarse)」の 2 段を持つ。
    visible_grid_fine: int = 0                         # 細グリッド (薄い線)
    visible_grid_coarse: int = field(                  # 粗グリッド (やや濃い線)
        default_factory=lambda: to_internal(100, "mil"))
    grid_style: str = "lines"                          # "lines" or "dots"
    # 基板外形 (Board.outline) を描画する線幅 (nm)。
    # Protel の Mech/Keepout Track Width 相当。既定 10mil。
    outline_width: int = field(
        default_factory=lambda: to_internal(10, "mil"))

    # --- アクセサ -----------------------------------------------------------
    def of_kind(self, kind: str) -> list:
        return [o for o in self.objects if getattr(o, "KIND", None) == kind]

    @property
    def components(self) -> list:
        return self.of_kind("component")

    def component(self, designator: str):
        for c in self.components:
            if c.designator == designator:
                return c
        return None

    # --- NetClass ----------------------------------------------------------
    def net_class_of(self, net: str):
        """ネット名 → 所属 NetClass | None。最初に見つかったクラスを返す
        （Board は 1 ネット = 1 クラスを前提とする）。"""
        if not net:
            return None
        for c in self.net_classes:
            if c.contains(net):
                return c
        return None

    def net_class(self, name: str):
        for c in self.net_classes:
            if c.name == name:
                return c
        return None

    def add_net_class(self, nc: NetClass) -> NetClass:
        """NetClass を追加。

        - 名前重複は不可。
        - 同じネットが他クラスに属している場合も不可（1 net = 1 class 不変条件）。
          重複を許すと `net_class_of()` の戻り値がリスト順に依存して非決定的になる。
        """
        if self.net_class(nc.name):
            raise ValidationError(f"NetClass 名重複: {nc.name}")
        overlap = {n for n in nc.nets
                   if any(other.contains(n) for other in self.net_classes)}
        if overlap:
            raise ValidationError(
                f"NetClass '{nc.name}': 既に他クラスに属するネット: {sorted(overlap)}")
        self.net_classes.append(nc)
        return nc

    # --- ルール解決 ---------------------------------------------------------
    def rule(self, kind, *, net: str = "", layer: str = ""):
        """指定 context に最も specific なルールを返す。

        スコープ書式:
          "all"               全体
          "net:<NAME>"        指定ネット
          "net_class:<NAME>"  指定クラスに属するネット
          "layer:<NAME>"      指定層
        特異性: net > net_class > layer > all。同特異性は先勝ち（リスト順）。
        互換性: 引数を省略すれば "all" だけが効く（旧 API 同等）。"""
        k = getattr(kind, "value", kind)
        nc = self.net_class_of(net) if net else None
        best = None
        best_score = -1
        for r in self.rules:
            if r.kind.value != k:
                continue
            scope = r.scope or "all"
            if scope == "all":
                score = _SCOPE_PRIORITY["all"]
            elif scope.startswith("net:"):
                if scope[4:] != net:
                    continue
                score = _SCOPE_PRIORITY["net"]
            elif scope.startswith("net_class:"):
                if nc is None or scope[len("net_class:"):] != nc.name:
                    continue
                score = _SCOPE_PRIORITY["net_class"]
            elif scope.startswith("layer:"):
                if scope[len("layer:"):] != layer:
                    continue
                score = _SCOPE_PRIORITY["layer"]
            else:
                continue                       # 未知スコープは無視（前方互換性）
            if score > best_score:
                best, best_score = r, score
        return best

    def nets(self) -> set:
        out: set = set()
        for o in self.objects:
            net = getattr(o, "net", None)
            if net:
                out.add(net)
            for pad in getattr(o, "pads", []):
                if pad.net:
                    out.add(pad.net)
        return out

    # --- 編集 ---------------------------------------------------------------
    def add(self, obj):
        if isinstance(obj, ComponentInst) and self.component(obj.designator):
            raise ValidationError(f"designator 重複: {obj.designator}")
        self.objects.append(obj)
        return obj
