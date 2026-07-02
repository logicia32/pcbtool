"""dsl — 「テキストで回路 → 完成した PCB」を一気通貫で書ける Pythonic DSL.

公開API: Circuit, PartHandle, PinHandle, BuildResult, std_library

設計:
  ユーザはピン座標も配線経路も書かない。**部品 + ネット**を Python で宣言するだけで
  ライブラリ参照 → 自動配置 → オートルート → DRC → JSON 保存までを 1 メソッドで実行する
  (Circuit-as-Code)。Zenn 記事「Python で回路を書く」の問題意識への直接の回答。

不変条件:
  - Pure Python + 内部 nm 整数（外部 CAD への依存なし）。
  - DSL 自体は GUI/Qt 非依存。Circuit を build() するまで何も I/O しない。
  - net 名は明示文字列。同じネットに複数の `net()` 宣言があれば union（重複呼び出し可）。
  - 不明 fp / 不明 designator / ピン未存在は ValidationError を即時に投げる
    （無音失敗を作らない: 後段デバッグが地獄になる）。

使い方:
    from pcbtool import dsl
    c = dsl.Circuit("amp")
    u1 = c.add("U1", fp="DIP-14", value="LM324")
    r1 = c.add("R1", fp="R0805", value="10k")
    c.net("VCC", u1[4], j1[1])
    c.net("GND", u1[11], c1[2])
    c.net_class("POWER", "VCC", "GND", width="20mil")
    result = c.build(autoroute=True, save_to="amp.pcb.json")
    print(f"配線 {result.routed}/{result.routed+result.remaining}  DRC {len(result.drc_issues)}")
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .core import ValidationError, parse_length
from .pcb import (Board, LayerStack, autoroute, run_drc, NetClass,
                   DesignRule, RuleKind, io as pcb_io, default_rules, gnd_pour)
from .library import Library
from .flow.layout import apply_layout, snap_to_edge, validate_placement

__all__ = ["Circuit", "PartHandle", "PinHandle", "BuildResult", "std_library"]


# --------------------------------------------------------------------------
# ライブラリ取得ヘルパ
# --------------------------------------------------------------------------

_STD_LIB_CACHE = None


def std_library() -> Library:
    """examples/footprints.lib.json (47 種) を読み込み返す。

    最初の 1 回でロードしてキャッシュ。Library インスタンスは追加 add_footprint() で
    呼び出し側が拡張してよい（コピーされる）。"""
    from copy import deepcopy
    from .library import load as lib_load
    global _STD_LIB_CACHE
    if _STD_LIB_CACHE is None:
        path = Path(__file__).resolve().parent.parent / "examples" / "footprints.lib.json"
        if not path.exists():
            raise FileNotFoundError(
                f"標準ライブラリが見つかりません: {path}\n"
                f"`python tools/make_footprints.py` で生成してください")
        _STD_LIB_CACHE = lib_load(path)
    # ユーザが手元で改変しても元に戻れるよう deep copy で返す
    return deepcopy(_STD_LIB_CACHE)


# --------------------------------------------------------------------------
# DSL ハンドル: 部品とピンを参照する軽量オブジェクト
# --------------------------------------------------------------------------

@dataclass
class PinHandle:
    """ある部品の 1 ピンを表す軽量ハンドル。`u1[3]` または `u1["NC"]` で取れる。"""
    designator: str
    pin_name: str

    def __repr__(self) -> str:
        return f"{self.designator}.{self.pin_name}"


@dataclass
class PartHandle:
    """Circuit に追加された 1 部品。ピンへは添字でアクセス: `u1[1]` or `u1['1']`。

    配置の指定方法は 3 通り (上から優先):
      1. `at_mm=(x, y)` — 絶対座標で固定
      2. `edge="left"/"right"/"top"/"bottom"` — 基板の指定辺へ自動スナップ
         (along_mm でその辺に沿った位置を指定可)
      3. 何も指定しなければ build の auto layout に任せる

    ChipModel が紐付いている場合は属性アクセスで論理ピン名を参照可:
        u1 = c.add_chip("U1", FT232RL)
        u1.VCC          # PinHandle (単一パッド)
        u1.GND          # PinGroup (複数パッド → c.net で自動展開)
    """
    designator: str
    fp: str                     # フットプリント名
    value: str = ""
    rotation: int = 0
    side: str = "top"           # top / bottom
    at_mm: Optional[tuple] = None       # (x_mm, y_mm) — 明示位置
    edge: Optional[str] = None          # "left"/"right"/"top"/"bottom"
    edge_offset_mm: float = 2.0         # 辺からの内側マージン
    along_mm: Optional[float] = None    # 辺に沿った位置 (mm)。None なら 中央
    # near 配置: PinHandle / PartHandle / (x_mm, y_mm) のいずれかを指す。
    # offset_mm でアンカー位置からの相対オフセット。build 中に座標解決される。
    near: Optional[object] = None
    near_offset_mm: tuple = (0.0, 0.0)
    model: Optional[object] = None      # ChipModel (論理ピン名解決用、optional)

    def __getitem__(self, pin):
        # 論理ピン名 (str) で model に登録があれば優先解決。
        # 数値/不明文字列は従来通り単一 PinHandle を返す。
        if isinstance(pin, str) and self.model is not None \
                and getattr(self.model, "has", lambda _: False)(pin):
            from .chips import PinGroup
            pads = self.model.pad_names(pin)
            if len(pads) == 1:
                return PinHandle(self.designator, str(pads[0]))
            return PinGroup(PinHandle(self.designator, str(p)) for p in pads)
        return PinHandle(self.designator, str(pin))

    def __getattr__(self, name: str):
        # dataclass フィールド以外の属性アクセスは ChipModel ピンに解決を試みる。
        # 内部フィールド・dunder・既知の dataclass フィールド名は除外。
        if name.startswith("_") or name in {
                "designator", "fp", "value", "rotation", "side", "at_mm",
                "edge", "edge_offset_mm", "along_mm", "model"}:
            raise AttributeError(name)
        # object.__getattribute__ で安全に model を取得 (再帰防止)
        try:
            model = object.__getattribute__(self, "model")
        except AttributeError:
            raise AttributeError(name)
        if model is None or not getattr(model, "has", lambda _: False)(name):
            raise AttributeError(
                f"{self.designator}: 論理ピン {name!r} は ChipModel に未定義 "
                f"(候補: {getattr(model, 'logical_names', lambda: [])() if model else []})")
        return self[name]

    def __repr__(self) -> str:
        v = f" {self.value}" if self.value else ""
        return f"<Part {self.designator}/{self.fp}{v}>"


# --------------------------------------------------------------------------
# BuildResult: build() の戻り値
# --------------------------------------------------------------------------

@dataclass
class BuildResult:
    """build() の集計結果。

    routed:    autoroute が **実際に commit した track/via のペア数**。
               gnd_pour_layer 指定時は autoroute 前に pour が敷かれており、
               pour 経由で auto-union される GND 端子は ratsnest 段階で消える
               ので routed に含まれない (= 物理導通は確立しているのに routed
               カウントには現れない)。「実 routing 数」を見たいときに使う。
    remaining: gnd_pour 再生成後の最終 ratsnest 長 (= 真の未配線ペア数)。
               pour 経由の連結を反映するので、`routed + remaining` は
               初期 ratsnest 総数と一致しないことがある。連結カバレッジの
               判定は `remaining == 0` を見る。
    failed:    autoroute が no_path/no_progress で諦めた接続のリスト。
               pour 経由で繋がる場合があるため failed != remaining。
    """
    board: Board
    routed: int = 0
    remaining: int = 0
    failed: list = field(default_factory=list)
    drc_issues: list = field(default_factory=list)
    placement_issues: list = field(default_factory=list)  # 基板外/重なり
    saved_to: Optional[str] = None
    rendered_to: Optional[str] = None       # PNG レンダ先 (render_to 指定時)

    def __repr__(self) -> str:
        return (f"<BuildResult routed={self.routed}/+残{self.remaining} "
                f"DRC={len(self.drc_issues)} "
                f"placement={len(self.placement_issues)} "
                f"saved={self.saved_to!r}>")


# --------------------------------------------------------------------------
# Circuit: 主役
# --------------------------------------------------------------------------

class Circuit:
    """テキストで回路を宣言するコンテナ。

    フロー:
      add(): 部品追加 → PartHandle
      net(): ネットにピンを追加（複数回呼び出すと union される）
      net_class(): クラス + ルール（線幅 / クリアランス）
      build(): ライブラリから生成 → 自動配置 → オートルート → DRC → 保存
    """

    def __init__(self, name: str = "Circuit1"):
        self.name = name
        self._parts: dict[str, PartHandle] = {}      # designator -> PartHandle
        # net: name -> set of (designator, pin_str)。set でユニーク化
        self._nets: dict[str, set] = {}
        # netclass: name -> {"nets": set, "rules": {RuleKind: dict}}
        self._classes: dict[str, dict] = {}
        # keepout: list of (outline_mm: list[(x,y)], layer: str)
        # layer は "all" / "top" / "bottom" のいずれか (build で正規化)
        self._keepouts: list = []

    # ---- 部品 ------------------------------------------------------------
    def add(self, designator: str, fp: str, *,
            value: str = "", rotation: int = 0, side: str = "top",
            at_mm: Optional[tuple] = None,
            edge: Optional[str] = None,
            edge_offset_mm: float = 2.0,
            along_mm: Optional[float] = None,
            near: Optional[object] = None,
            near_offset_mm: tuple = (0.0, 0.0)) -> PartHandle:
        """部品を 1 つ追加。同じ designator を 2 度追加すると ValidationError。

        配置: 以下のいずれか (優先順位順)。
          1. at_mm=(x, y) で絶対座標固定。
          2. edge="left"/"right"/"top"/"bottom" で基板辺へ自動スナップ。
             edge_offset_mm が辺からの内側マージン。along_mm でその辺に沿った位置。
          3. 何も指定しないと build() の auto layout (grid 等) に任せる。
        """
        if designator in self._parts:
            raise ValidationError(f"designator 重複: {designator}")
        if side not in ("top", "bottom"):
            raise ValidationError(f"side は top/bottom のみ: {side!r}")
        if rotation % 90 != 0:
            raise ValidationError(f"rotation は 0/90/180/270 のみ: {rotation}")
        if at_mm is not None and (not isinstance(at_mm, (tuple, list))
                                   or len(at_mm) != 2):
            raise ValidationError(f"at_mm は (x, y) タプル: 受領 {at_mm!r}")
        if edge is not None and edge not in ("left", "right", "top", "bottom"):
            raise ValidationError(
                f"edge は left/right/top/bottom: {edge!r}")
        if at_mm is not None and edge is not None:
            raise ValidationError(
                f"{designator}: at_mm と edge は同時指定不可")
        # near は at_mm / edge と排他
        if near is not None and (at_mm is not None or edge is not None):
            raise ValidationError(
                f"{designator}: near は at_mm / edge と同時指定不可")
        if near is not None and not isinstance(
                near, (PinHandle, PartHandle, tuple, list)):
            raise ValidationError(
                f"{designator}: near は PinHandle/PartHandle/(x_mm,y_mm) "
                f"のいずれか: 受領 {type(near).__name__}")
        h = PartHandle(designator=designator, fp=fp, value=value,
                       rotation=rotation % 360, side=side,
                       at_mm=tuple(at_mm) if at_mm is not None else None,
                       edge=edge, edge_offset_mm=edge_offset_mm,
                       along_mm=along_mm,
                       near=near, near_offset_mm=tuple(near_offset_mm))
        self._parts[designator] = h
        return h

    def add_chip(self, designator: str, model, **kwargs) -> PartHandle:
        """ChipModel を引数に取る add のラッパ。

        model.footprint を fp に、model.name を value に自動セット。
        以後 `u1.VCC` / `u1.GND` のように論理ピン名で参照できる。

        例:
            from pcbtool.chips import FT232RL
            u1 = c.add_chip("U1", FT232RL, at_mm=(38, 28))
            c.net("VBUS", u1.VCC, u1.VCCIO)
            c.net("GND",  u1.GND, u1.AGND, u1.TEST)
        """
        from .chips import ChipModel
        if not isinstance(model, ChipModel):
            raise ValidationError(
                f"add_chip: model は ChipModel である必要があります: 受領 {type(model)}")
        # 衝突回避: 呼び出し側で fp/value を明示指定した場合はそれを尊重
        kwargs.setdefault("value", model.name)
        h = self.add(designator, fp=model.footprint, **kwargs)
        h.model = model
        return h

    # ---- ネット ----------------------------------------------------------
    def net(self, name: str, *pins) -> "Circuit":
        """指定ネットにピンを追加。

        受理できる引数:
          - PinHandle             例: `u1[3]` / `u1["VCC"]` / `u1.VCC`
          - PinGroup              例: `u1.GND` が 3 パッド → 全てネットに追加
          - (designator, pin)     旧 API (タプル)
        """
        from .chips import PinGroup
        if not name:
            raise ValidationError("net 名は空にできません")
        bucket = self._nets.setdefault(name, set())

        def _push(p):
            if isinstance(p, PinHandle):
                bucket.add((p.designator, p.pin_name))
            elif isinstance(p, PinGroup):
                for sub in p:
                    _push(sub)
            elif isinstance(p, (tuple, list)) and len(p) == 2 \
                    and not isinstance(p, PinGroup):
                bucket.add((str(p[0]), str(p[1])))
            else:
                raise ValidationError(
                    f"net 引数は PinHandle/PinGroup/タプル: 受領 {p!r}")
        for p in pins:
            _push(p)
        return self

    def keepout_rect(self, p1_mm: tuple, p2_mm: tuple, *,
                      layer: str = "all") -> "Circuit":
        """軸並行矩形の keep-out 領域を宣言.

        layer: "all" (全銅箔層) / "top" / "bottom"。
        Build 時に Polygon (layer="keepout" / "top_keepout" / "bottom_keepout") として
        board に注入される。
        """
        if layer not in ("all", "top", "bottom"):
            raise ValidationError(f"keepout layer は all/top/bottom: {layer!r}")
        x1, y1 = p1_mm; x2, y2 = p2_mm
        outline = [(min(x1, x2), min(y1, y2)),
                   (max(x1, x2), min(y1, y2)),
                   (max(x1, x2), max(y1, y2)),
                   (min(x1, x2), max(y1, y2))]
        self._keepouts.append((outline, layer))
        return self

    def keepout(self, outline_mm: list, *, layer: str = "all") -> "Circuit":
        """任意ポリゴンの keep-out 領域を宣言. 各点は (x_mm, y_mm)."""
        if layer not in ("all", "top", "bottom"):
            raise ValidationError(f"keepout layer は all/top/bottom: {layer!r}")
        if len(outline_mm) < 3:
            raise ValidationError("keepout outline は 3 点以上必要")
        self._keepouts.append((list(outline_mm), layer))
        return self

    def net_class(self, name: str, *nets: str,
                  width: Optional[str] = None,
                  clearance: Optional[str] = None,
                  description: str = "") -> "Circuit":
        """ネットクラスを宣言し、対応するスコープ付き DesignRule を追加する。

        width/clearance は文字列 ('20mil' / '0.3mm' 等)。省略すれば既定 (all) を使う。"""
        if name in self._classes:
            raise ValidationError(f"NetClass 名重複: {name}")
        klass = {"nets": set(nets), "description": description, "rules": {}}
        if width is not None:
            klass["rules"][RuleKind.WIDTH] = {"min": parse_length(width),
                                              "preferred": parse_length(width)}
        if clearance is not None:
            klass["rules"][RuleKind.CLEARANCE] = {"min": parse_length(clearance)}
        self._classes[name] = klass
        return self

    # ---- 事前検査 (build 前に AI/人が読む診断) ------------------------
    def lint(self, library: Optional[Library] = None) -> list:
        """build を呼ぶ前に明白な問題を全部洗い出すお手軽検査。

        戻り値: list[str] (空なら問題なし)。Build 中に投げられる ValidationError と
        重なる項目もあるが、こちらは「まとめて」報告するので AI が一度に修正できる。
        報告する内容:
          - 不明なフットプリント (library に未登録)
          - 重複 designator (DSL レベルでは弾かれるが、再確認)
          - 同じピンが複数ネットに割当 / 同一ネット内に重複ピン
          - 接続が 1 ピンしかないネット (孤立)
          - 部品があるのに 1 つもネットに繋がっていない (未接続部品)
          - 配置指定が無い部品 (auto layout 任せになる) — 情報レベル
          - near 配置の循環/未定義 anchor (build 時に例外になる前に検出)
        """
        lib = library if library is not None else std_library()
        warnings: list = []

        # 1. フットプリント存在
        unknown = sorted({p.fp for p in self._parts.values()
                          if p.fp not in lib.footprints})
        for fp in unknown:
            warnings.append(f"[fp] 未登録のフットプリント: {fp!r}")

        # 2. ピン整合 (各 designator に対し fp のパッド名集合と net 指定の集合)
        pin_to_net: dict[tuple, str] = {}
        for net_name, pins in self._nets.items():
            for d, p in pins:
                prev = pin_to_net.get((d, p))
                if prev and prev != net_name:
                    warnings.append(
                        f"[net] ピン {d}.{p} が 2 ネットに重複指定: "
                        f"'{prev}' と '{net_name}'")
                pin_to_net[(d, p)] = net_name

        # 3. ネット引数の妥当性 (1 ピンだけ = 孤立ネット)
        for net_name, pins in self._nets.items():
            if len(pins) < 2:
                warnings.append(
                    f"[net] '{net_name}' は {len(pins)} ピンのみ (≥2 必要)")

        # 4. ピン名がフットプリントに存在するか
        for (d, p), n in pin_to_net.items():
            part = self._parts.get(d)
            if part is None:
                warnings.append(f"[net] 未定義の designator: {d!r} (net '{n}')")
                continue
            fp = lib.footprints.get(part.fp)
            if fp is None:
                continue
            pad_names = {pad.name for pad in fp.pads}
            if p not in pad_names:
                warnings.append(
                    f"[net] {d}({part.fp}) にピン {p!r} は存在しない "
                    f"(候補: {sorted(pad_names)[:6]}...)")

        # 5. 未接続部品 (どのネットにも属さない pad ばかり)
        used_designators = {d for d, _ in pin_to_net}
        for d in sorted(self._parts.keys()):
            if d not in used_designators:
                warnings.append(f"[unused] {d} はどのネットにも接続されていない")

        # 6. 配置指定が無い部品 (情報レベル)
        for d, part in self._parts.items():
            if part.at_mm is None and part.edge is None and part.near is None:
                warnings.append(
                    f"[layout] {d} は配置未指定 (auto layout で配置される)")

        # 7. near 配置の anchor 妥当性
        for d, part in self._parts.items():
            if part.near is None:
                continue
            anchor = part.near
            if isinstance(anchor, (PinHandle, PartHandle)):
                if anchor.designator not in self._parts:
                    warnings.append(
                        f"[near] {d} の anchor 部品 {anchor.designator} "
                        f"が未定義")
            elif not (isinstance(anchor, (tuple, list)) and len(anchor) == 2):
                warnings.append(f"[near] {d} の anchor 型が不正: {type(anchor)}")

        return warnings

    # ---- ビルド ----------------------------------------------------------
    def build(self, *,
              library: Optional[Library] = None,
              stack: Optional[LayerStack] = None,
              layout: str = "grid",
              layout_kwargs: Optional[dict] = None,
              autoroute_board: bool = True,
              autoroute_kwargs: Optional[dict] = None,
              gnd_pour_layer: Optional[str] = None,
              gnd_pour_net: str = "GND",
              drc: bool = True,
              save_to: Optional[str] = None,
              render_to: Optional[str] = None,
              outline_mm: tuple = (80.0, 60.0)) -> BuildResult:
        """部品をライブラリから取り出して配置し、ネットを反映して PCB を完成させる。

        layout: "grid" | "row" | （flow.layout で登録した任意の名前）
        autoroute_board: True で迷路法配線まで実行
        gnd_pour_layer: "bottom" 等を指定すると配線後に GND ベタを敷く。None で無し
        gnd_pour_net: ベタが接続するネット名 (既定 "GND")
        drc: True で run_drc を実行し結果を返す
        save_to: 指定パスに pcb.json を保存
        render_to: 指定パスに PNG レイアウト画像を保存 (目視確認するため)
        outline_mm: 矩形外形 (W, H) を mm で。"""
        lib = library if library is not None else std_library()
        layout_kwargs = layout_kwargs or {}

        # 1. ライブラリの存在検証 (まとめてレポートできるよう先にチェック)
        unknown = sorted({p.fp for p in self._parts.values()
                          if p.fp not in lib.footprints})
        if unknown:
            raise ValidationError(
                f"ライブラリに存在しないフットプリント: {unknown}\n"
                f"  利用可能: {sorted(lib.footprints.keys())[:8]}... ({len(lib.footprints)} 種)")

        # 2. ネットの参照ピンが部品/フットプリントに実在するか検証
        self._validate_pins(lib)

        # 3. Board 構築
        board = Board(name=self.name,
                      stack=stack if stack is not None else LayerStack.two_layer())
        from .core import to_internal as ti
        W = ti(outline_mm[0], "mm"); H = ti(outline_mm[1], "mm")
        board.outline = [(0, 0), (W, 0), (W, H), (0, H), (0, 0)]

        # 4. ピン → ネット名の逆引きを作る
        pin_to_net: dict[tuple[str, str], str] = {}
        for net_name, pins in self._nets.items():
            for d, p in pins:
                # 同じピンに 2 つの異なるネットが指定されていれば衝突
                prev = pin_to_net.get((d, p))
                if prev and prev != net_name:
                    raise ValidationError(
                        f"ピン {d}.{p} が 2 ネットに重複指定: '{prev}' と '{net_name}'")
                pin_to_net[(d, p)] = net_name

        # 5. 部品を instantiate して board に追加。
        #    at_mm 指定がある部品は明示座標、edge 指定は仮置きしておき後でスナップ。
        #    near 指定は anchor 解決後に配置。どちらもなければ auto layout の対象。
        auto_targets: list = []
        edge_targets: list = []                  # (inst, part) for edge スナップ
        near_targets: list = []                  # (inst, part) for near 解決
        for part in self._parts.values():
            fp = lib.footprint(part.fp)
            if part.at_mm is not None:
                at = (ti(part.at_mm[0], "mm"), ti(part.at_mm[1], "mm"))
            else:
                at = (0, 0)
            inst = fp.instantiate(part.designator, at=at,
                                  rotation=part.rotation, side=part.side,
                                  value=part.value)
            for pad in inst.pads:
                pad.net = pin_to_net.get((part.designator, pad.name), "")
            board.add(inst)
            if part.at_mm is not None:
                continue
            if part.edge is not None:
                edge_targets.append((inst, part))
            elif part.near is not None:
                near_targets.append((inst, part))
            else:
                auto_targets.append(inst)

        # 6. レイアウト: edge スナップ → near 解決 → auto layout の順で適用。
        for inst, part in edge_targets:
            snap_to_edge(inst, board.outline, part.edge,
                         offset_mm=part.edge_offset_mm,
                         along_mm=part.along_mm)

        # 6.5 near 解決: anchor 座標を引いて inst.at をセットする。
        # 依存関係を順に解決するため、解けないものは pending に残して再試行。
        def _resolve_anchor(anchor):
            """anchor の絶対座標を nm で返す。未解決なら None。"""
            if isinstance(anchor, (tuple, list)) and len(anchor) == 2:
                return (ti(anchor[0], "mm"), ti(anchor[1], "mm"))
            if isinstance(anchor, PartHandle):
                ai = board.component(anchor.designator)
                return ai.at if ai is not None else None
            if isinstance(anchor, PinHandle):
                ai = board.component(anchor.designator)
                if ai is None:
                    return None
                for pad in ai.pads:
                    if pad.name == anchor.pin_name:
                        return ai.pad_world(pad)
                return None
            return None

        # 依存解決: near_targets を anchor が解けるまで繰り返し配置する。
        # 「at が既知」の inst を anchor 候補とするため、placed という set を保持
        placed = set()
        # 既に at_mm/edge で配置済みのものは placed
        for part in self._parts.values():
            if part.at_mm is not None or part.edge is not None:
                placed.add(part.designator)

        pending = list(near_targets)
        max_iter = len(pending) + 1
        for _ in range(max_iter):
            if not pending:
                break
            new_pending = []
            for inst, part in pending:
                anchor = part.near
                # anchor が部品参照の場合、その部品が placed か確認
                if isinstance(anchor, (PinHandle, PartHandle)):
                    if anchor.designator not in placed:
                        new_pending.append((inst, part)); continue
                coords = _resolve_anchor(anchor)
                if coords is None:
                    new_pending.append((inst, part)); continue
                dx, dy = part.near_offset_mm
                inst.at = (coords[0] + ti(dx, "mm"),
                           coords[1] + ti(dy, "mm"))
                placed.add(part.designator)
            if len(new_pending) == len(pending):
                # 進捗無し: 循環参照 or anchor 不在
                bad = [p.designator for _, p in new_pending]
                raise ValidationError(
                    f"place_near 解決失敗 (循環参照 or anchor 未定義): {bad}")
            pending = new_pending

        if auto_targets:
            apply_layout(auto_targets, layout, **layout_kwargs)

        # 7. NetClass + スコープ付きルールを board に
        for cname, cdef in self._classes.items():
            board.add_net_class(NetClass(name=cname, nets=set(cdef["nets"]),
                                         description=cdef["description"]))
            for kind, vals in cdef["rules"].items():
                board.rules.append(DesignRule(
                    kind=kind, min=vals.get("min", 0),
                    preferred=vals.get("preferred", 0),
                    scope=f"net_class:{cname}"))

        # 7.5 keep-out 領域: Polygon に変換して board に注入。
        # autoroute はこれを obstacle として認識するので autoroute_board より前に追加。
        from .pcb import Polygon
        layer_map = {"all": "keepout", "top": "top_keepout",
                     "bottom": "bottom_keepout"}
        for outline_mm, k_layer in self._keepouts:
            outline_nm = [(ti(x, "mm"), ti(y, "mm")) for x, y in outline_mm]
            board.add(Polygon(outline=outline_nm,
                               layer=layer_map[k_layer], net=""))

        # 8. 配置検証 (はみ出し / 重なり)
        result = BuildResult(board=board,
                             placement_issues=validate_placement(board))
        # 8.0. GND ベタの先行生成: autoroute が pour 内セルを代替 goal として
        # 使えるようにする。この時点では pad 周りの穴のみ (まだ track/via が
        # 無い)。autoroute はベタを obstacle とは見ない (ratsnest の pour-rep
        # union を介して GND 端子を pour に直結させる用途)。
        if gnd_pour_layer is not None:
            gnd_pour(board, layer=gnd_pour_layer, net=gnd_pour_net)
        if autoroute_board:
            r = autoroute(board, **(autoroute_kwargs or {}))
            result.routed = r.routed
            result.remaining = r.remaining
            result.failed = list(r.failed)

        # 8.5. GND ベタ再生成: 配線後の track/via も anti-pad の対象に取り込む。
        # DRC pour_clearance はここで pour 内の他ネット導体を違反として検出する
        # ので、再生成しないと意図しない短絡が残る。
        if gnd_pour_layer is not None:
            gnd_pour(board, layer=gnd_pour_layer, net=gnd_pour_net)
            # ratsnest はベタ経由の接続を認識するので remaining を再計算する
            from .pcb.routing import ratsnest as _ratsnest
            result.remaining = len(_ratsnest(board))

        # 9. DRC (任意)
        if drc:
            result.drc_issues = run_drc(board)

        # 10. 保存
        if save_to:
            p = Path(save_to)
            p.parent.mkdir(parents=True, exist_ok=True)
            pcb_io.save(board, p)
            result.saved_to = str(p)

        # 11. PNG レンダ (任意)
        if render_to:
            from .render import render as _render
            _render(board, render_to, failed=result.failed,
                    drc_issues=result.drc_issues)
            result.rendered_to = render_to

        return result

    # ---- 検証 ------------------------------------------------------------
    def _validate_pins(self, lib: Library) -> None:
        """ネット宣言中のピンが、実際のフットプリントに存在することを確認。"""
        # designator -> 利用可能ピン名集合
        pins_of: dict[str, set] = {}
        for part in self._parts.values():
            fp = lib.footprint(part.fp)
            pins_of[part.designator] = {pad.name for pad in fp.pads}

        problems: list[str] = []
        for net_name, pins in self._nets.items():
            for (d, p) in pins:
                if d not in self._parts:
                    problems.append(
                        f"net '{net_name}' が未追加の部品を参照: {d}")
                    continue
                if p not in pins_of[d]:
                    problems.append(
                        f"net '{net_name}': {d}.{p} は存在しないピン "
                        f"(候補: {sorted(pins_of[d])[:6]}...)")
        if problems:
            raise ValidationError("\n  - ".join(["ネット検証で問題:"] + problems))

    # ---- 統計（デバッグ用） ----------------------------------------------
    def summary(self) -> str:
        return (f"Circuit '{self.name}': "
                f"parts={len(self._parts)} nets={len(self._nets)} "
                f"classes={len(self._classes)}")

    def __repr__(self) -> str:
        return f"<{self.summary()}>"
