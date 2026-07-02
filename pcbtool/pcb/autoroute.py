"""pcb.autoroute — グリッド迷路法(Dijkstra)による簡易オートルート.

公開API: RouteResult, autoroute
依存:     core, pcb.board, pcb.objects, pcb.rules, pcb.routing
不変条件: ラッツネスト1本ずつを、複合スコアの優先度順にグリッド最短路で配線する。
          各配線はグリッド上の Dijkstra で他ネットの銅箔(パッド/トラック)を
          クリアランス込みで回避し、層変更はビアで行う。配線済み銅箔は次以降の
          障害物になる（逐次・リップアップ無し＝簡易版）。
          トラック端点は端子座標に厳密一致させ、ラッツネストの接続判定が成立するようにする。

順序戦略 (priority):
  - "composite" (既定): (太線ネット先, 高ファンアウト先, 短い順) の複合キー。
    POWER 系クラスを先に配ってコリドーを確保することで、後続の信号線が
    狭い隙間に追い込まれにくくなる。実測 (FTDI デモ) で配線成功率が改善する。
  - "length": 旧挙動 (短い順)。互換のため残置。

進捗通知: 任意の on_event(kind, payload) を渡すと途中経過を逐次通知する（ライブ可視化用、
          None なら従来どおり）。kind/payload は
            "connect_start"(net,a,b) / "track"(Track) / "via"(Via)
            "track_removed"(Track) / "via_removed"(Via)   (rip-up 時)
            "connect_done"(net,a,b) / "connect_fail"(net,a,b)。
          on_event は GUI スレッド外から呼ばれ得る（本モジュールは Qt 非依存）。
"""
from __future__ import annotations

import heapq
from dataclasses import dataclass, field

from ..core import to_internal
from .board import Board
from .objects import Track, Via
from .rules import RuleKind
from .routing import ratsnest, _via_layers, net_terminals_with_layers

__all__ = ["RouteResult", "FailedConnection", "autoroute"]

_CELL_CAP = 200_000          # グリッドセル数の上限（暴走防止）


@dataclass
class FailedConnection:
    """配線失敗 1 件の構造化レポート (次手を判断するための情報).

    a/b は座標タプル (nm)。a_name/b_name は "U1.7" のような人間可読 ID
    (端点がパッドなら designator.pad_name、ビアなら "via@(x,y)"、それ以外は空)。
    reason: 失敗種別。
      "no_path"        — Dijkstra が goal に到達できなかった (一般的な詰まり)
      "pad_pinch"      — start/goal pad の周囲が他ネット pad で囲まれて escape
                          自由度ほぼゼロ。AI は via fanout を提案する強いシグナル
                          (Phase A v0.17)
      "endpoint_blocked" — 端点セルが全て障害物で塞がっていた
      "no_progress"    — 配線したが ratsnest に同接続が残った (端点未連結)
    blocker_hint: 経路に最も近接していた他ネット導体の説明 (簡易ヒント)。
      実装簡略化: 最終探索フロンティアからは取れないので、後で必要なら拡張。
    a_mm/b_mm: 同座標を mm 表現 (小数 3 桁) で。読みやすい補助。
    """
    net: str
    a: tuple
    b: tuple
    a_name: str = ""
    b_name: str = ""
    reason: str = "no_path"
    blocker_hint: str = ""

    @property
    def a_mm(self) -> tuple:
        return (round(self.a[0] / 1e6, 3), round(self.a[1] / 1e6, 3))

    @property
    def b_mm(self) -> tuple:
        return (round(self.b[0] / 1e6, 3), round(self.b[1] / 1e6, 3))

    def __str__(self) -> str:
        an = self.a_name or f"@{self.a_mm}mm"
        bn = self.b_name or f"@{self.b_mm}mm"
        return f"[{self.net}] {an} ↔ {bn}: {self.reason}"

    # 旧 API (tuple) との互換: index アクセスで net/a/b を返す
    def __iter__(self):
        return iter((self.net, self.a, self.b))

    def __getitem__(self, i):
        return (self.net, self.a, self.b)[i]


@dataclass
class RouteResult:
    routed: int = 0
    failed: list = field(default_factory=list)     # list[FailedConnection]
    remaining: int = 0
    note: str = ""


def _mil(v):
    return to_internal(v, "mil")


def _copper_layers(board: Board) -> list:
    # 簡易 autoroute は 2 層 (top+bottom) を想定しているが、`[:2]` は
    # 4 層スタックで ["top","inner1"] を返してしまい、bottom 端子が探索対象から
    # 落ちて KeyError になる。最外 2 層 (top + bottom) を採用する。
    names = [l.name for l in board.stack.copper]
    if len(names) >= 2:
        return [names[0], names[-1]]
    return names or ["top"]


def _pad_layers(inst, pad, copper):
    cu = set(copper)
    if pad.layer == "multi":
        return cu
    if inst.side == "bottom":
        flip = {"top": "bottom", "bottom": "top"}
        layers = {flip.get(pad.layer, pad.layer)}
    else:
        layers = {pad.layer}
    usable = layers & cu
    if not usable:
        from ..core import ValidationError
        raise ValidationError(
            f"autoroute: 部品 {getattr(inst, 'designator', '?')} の端子が層 "
            f"{sorted(layers)} を要求しますが、配線対象の銅箔層は {copper} です"
            f"（例: 単層基板に裏面部品を置いた）。層構成を見直してください。")
    return usable


def autoroute(board: Board, *, width=None, clearance=None, grid=None,
              via_diameter=None, via_hole=None, on_event=None,
              priority: str = "composite",
              ripup: bool = False,
              ripup_rounds: int = 3,
              ripup_max_blockers: int = 3,
              hints: dict | None = None,
              auto_fanout: bool = False,
              fanout_passes: int = 2,
              fanout_distance_mm: float = 0.5) -> RouteResult:
    """簡易オートルート（Dijkstra）。クラス別の width/clearance に対応する。

    - `width=None, clearance=None` の既定で動かすと、各ネットの所属クラスに応じた
      ルール (`board.rule(WIDTH, net=...)` 等) を使う。
    - グリッドや障害物のマージンは「保守的に全ルールの最大値」を採用する
      （配線確実性優先で多少スカスカでも安全側）。実際の Track の width は
      ネットごとに解決した値を入れる。
    - 明示引数 (width/clearance) を渡すと全ネットでそれが優先される（旧動作）。

    hints (Phase A v0.17): AI/人間からのヒント辞書。autoroute 前に前処理を適用する。
      "via_fanout": list of pad refs。SMD パッドに via fanout を打って autoroute
        が via 経由で他層に逃げられるようにする。Pad ref の形式:
          - "U1.7" (designator.pad_name)
          - {"pad": "U1.7", "direction": "S", "distance_mm": 0.5}
        失敗時は ValidationError を呼び出し側に投げる (静かに無視しない)。
    """
    # ------------------------------------------------------------------
    # Lever 1: 自動 via fanout（外側パス）。
    # pad_pinch（SMD パッドが囲まれて escape 不能）で失敗した接続の両端パッドへ
    # fanout_pad を自動適用し、反対層へ逃がしてから再ルートする。コア routing は
    # 無改変で、auto_fanout=False の再帰呼び出しで本体を回す（測定・回帰の容易さ優先）。
    # 各パスで「前パスの配線を撤去 → stub を足して再ルート」。盤面と result の整合を保つ。
    # ------------------------------------------------------------------
    if auto_fanout:
        from .fanout import fanout_pad
        from ..core import ValidationError as _VErr
        core_kw = dict(
            width=width, clearance=clearance, grid=grid,
            via_diameter=via_diameter, via_hole=via_hole, on_event=on_event,
            priority=priority, ripup=ripup, ripup_rounds=ripup_rounds,
            ripup_max_blockers=ripup_max_blockers, hints=hints,
        )
        base = list(board.objects)                  # 原盤（配線なし）
        result = autoroute(board, auto_fanout=False, **core_kw)
        routed_state = list(board.objects)          # result に対応する配線済み盤面
        fanned: set = set()                         # 二度打ち防止
        for _pass in range(max(0, fanout_passes)):
            pinched = [f for f in result.failed if f.reason == "pad_pinch"]
            if not pinched:
                break
            targets = []                            # 失敗接続の両端 SMD パッド
            for f in pinched:
                for nm in (f.a_name, f.b_name):
                    if nm and "." in nm:
                        des, pn = nm.rsplit(".", 1)
                        if (des, pn) not in fanned:
                            targets.append((des, pn))
            if not targets:
                break
            board.objects[:] = list(base)           # 配線を撤去（stub は base に保持）
            applied = 0
            for des, pn in targets:
                try:
                    fanout_pad(board, des, pn, distance_mm=fanout_distance_mm)
                    applied += 1
                except _VErr:
                    pass                            # THT/multi・行き場なし
                fanned.add((des, pn))               # 成否問わず再試行しない
            if not applied:
                board.objects[:] = routed_state     # 整合復元して終了
                break
            base = list(board.objects)              # stub を含む新基底
            result = autoroute(board, auto_fanout=False, **core_kw)
            routed_state = list(board.objects)
        return result

    explicit_width = width
    explicit_clearance = clearance
    if priority not in ("composite", "length"):
        from ..core import ValidationError
        raise ValidationError(
            f"autoroute: priority は 'composite' か 'length'。受領: {priority!r}")
    # ヒント前処理: via_fanout
    if hints:
        from .fanout import fanout_pad
        for item in hints.get("via_fanout", []) or []:
            if isinstance(item, str):
                if "." not in item:
                    from ..core import ValidationError
                    raise ValidationError(
                        f"autoroute hints via_fanout: "
                        f"expect 'designator.pad', got {item!r}")
                des, pn = item.split(".", 1)
                fanout_pad(board, des, pn)
            elif isinstance(item, dict):
                pad_ref = item.get("pad", "")
                if "." not in pad_ref:
                    from ..core import ValidationError
                    raise ValidationError(
                        f"autoroute hints via_fanout: "
                        f"expect 'designator.pad', got {pad_ref!r}")
                des, pn = pad_ref.split(".", 1)
                kw = {k: v for k, v in item.items() if k != "pad"}
                fanout_pad(board, des, pn, **kw)
            else:
                from ..core import ValidationError
                raise ValidationError(
                    f"autoroute hints via_fanout: "
                    f"unsupported entry type {type(item).__name__}")
    if grid is None:
        grid = _mil(25)
    if via_diameter is None:
        via_diameter = _mil(28)
    if via_hole is None:
        via_hole = _mil(16)
    if grid <= 0:
        from ..core import ValidationError
        raise ValidationError("autoroute: grid は正の整数である必要があります")
    copper = _copper_layers(board)

    def resolve_width(net: str) -> int:
        if explicit_width is not None:
            return explicit_width
        r = board.rule(RuleKind.WIDTH, net=net)
        return (r.preferred or r.min if r else 0) or _mil(10)

    def resolve_clearance(net: str) -> int:
        if explicit_clearance is not None:
            return explicit_clearance
        r = board.rule(RuleKind.CLEARANCE, net=net)
        return (r.min if r else 0) or _mil(10)

    # bbox/障害物マージンは「実在ネット毎に解決した値の最大」を採用する。
    # これにより、未知スコープの将来ルール (例 future:x) や、Board に存在しない
    # net_class を対象にした孤立ルールが余白計算に混ざらない（Board.rule() の
    # スコープ解決ポリシーと一貫させる）。
    candidate_nets = list(board.nets()) + [""]    # "" = 無ネットの track 用フォールバック
    width = explicit_width if explicit_width is not None else \
        max((resolve_width(n) for n in candidate_nets), default=_mil(10))
    clearance = explicit_clearance if explicit_clearance is not None else \
        max((resolve_clearance(n) for n in candidate_nets), default=_mil(10))
    if width <= 0 or clearance < 0:
        from ..core import ValidationError
        raise ValidationError("autoroute: width は正、clearance は非負である必要があります")

    # on_event の例外は配線全体を止めない（呼び出し側のGUI不具合で配線が
    # 中断するのを避ける）。失敗は note に1度だけ記録する。
    _evt_err = [None]

    def emit(kind, payload):
        if on_event is None:
            return
        try:
            on_event(kind, payload)
        except Exception as e:                # noqa: BLE001 - 任意の呼び出し側
            if _evt_err[0] is None:
                _evt_err[0] = repr(e)

    # グリッド範囲（全オブジェクト点の bbox + 余白）＋ 端子座標→実在層 の対応
    # 同時に座標→"designator.pin_name" の逆引きを作る (構造化失敗診断用)
    pts = []
    term_layers: dict = {}
    coord_name: dict = {}            # world coord -> "U1.7" など人間可読 ID
    for inst in board.components:
        for pad in inst.pads:
            w = inst.pad_world(pad)
            pts.append(w)
            if pad.net:
                term_layers.setdefault(w, set()).update(_pad_layers(inst, pad, copper))
            # 同座標複数 (積層) は先勝ち。読むのは代表ピン1つで十分
            coord_name.setdefault(w, f"{inst.designator}.{pad.name}")
    for v in board.of_kind("via"):
        if v.net:
            # 既存ビアの接続層は (from_layer, to_layer) で決まるので
            # 全銅箔層を一律に与えると blind/buried via が他層から導通済み扱い
            # になる。`_via_layers` (module-top で import 済み) は 2 層基板で
            # `set(copper)` を返すので互換。
            term_layers.setdefault(v.at, set()).update(_via_layers(v, copper))
            pts.append(v.at)                     # ビアも bbox 計算に含める
        coord_name.setdefault(v.at, f"via@({v.at[0] / 1e6:.2f},{v.at[1] / 1e6:.2f})mm")
    for t in board.of_kind("track"):
        pts += [t.start, t.end]
    if len(pts) < 2:
        return RouteResult(note="配線対象の端子が不足")
    margin = clearance + width
    minx = min(p[0] for p in pts) - grid * 4
    miny = min(p[1] for p in pts) - grid * 4
    maxx = max(p[0] for p in pts) + grid * 4
    maxy = max(p[1] for p in pts) + grid * 4
    while ((maxx - minx) // grid + 1) * ((maxy - miny) // grid + 1) > _CELL_CAP:
        grid *= 2
    nx = (maxx - minx) // grid + 1
    ny = (maxy - miny) // grid + 1

    def cell(p):
        return (int(round((p[0] - minx) / grid)), int(round((p[1] - miny) / grid)))

    def world(i, j):
        return (minx + i * grid, miny + j * grid)

    # ビアを「置いてはならない」セル集合: パッドの中心セル (どのネットでも)
    # と、既存ビアの位置。
    # これがないと SMD パッドの真上にドリル穴 (ビア) が打たれて実機不良になる。
    # 端点 (la/lb) に到達するために層変更が必要な場合は、パッドの「直近」セルで
    # via を打ち、track を 1 セル進めて到達する、という経路が選ばれる。
    no_via_cells: set = set()
    for inst in board.components:
        for pad in inst.pads:
            no_via_cells.add(cell(inst.pad_world(pad)))
    for v in board.of_kind("via"):
        no_via_cells.add(cell(v.at))

    inflate = clearance + width // 2

    # 外形外セルの hard block: autoroute は board.outline 内に配線する。
    # 外形外に grid セルが伸びていると、誤って外側に track を引いて
    # edge_clearance DRC 違反になる (実害は無いが Gerber で外形を超える)。
    #
    # 実装: 各セルの中心 + 4 corner (合計 5 点) で _point_in_ring を試し、
    # 1 つでも内側なら allow。ray-casting の境界非対称 (例: y=top 内側 /
    # y=bottom 外側) を multi-sampling で回避し、bbox 近似ではなく実 outline
    # 形状を使うので L 字/凹形/切り欠き付き outline でも cutout 内部のセル
    # (全 5 点 outline 外) は確実に block される。
    #
    # edge_clearance (DRC 既定 0.3mm) ぶんの内側余白は autoroute では強制せず
    # DRC に委ねる: 余白を強制すると密集配置で配線不能になりやすく実用性が
    # 落ちる。autoroute の責務は「outline 外に伸びない」までとする。
    outline_blocked: set = set()
    if board.outline and len(board.outline) >= 3:
        from .routing import _point_in_ring as _pir_outline
        half = grid // 2
        sample_offsets = (
            (0, 0), (-half, -half), (half, -half),
            (-half, half), (half, half))
        for i in range(nx):
            for j in range(ny):
                px = minx + i * grid
                py = miny + j * grid
                if not any(_pir_outline((px + dx, py + dy), board.outline)
                           for dx, dy in sample_offsets):
                    outline_blocked.add((i, j))

    # Pour 到達セル: net -> layer -> set((i,j))。同ネット pour ポリゴン内側の
    # セル集合。Dijkstra が pad-pinched で相手端子に届かないときの
    # 代替 goal として使う (例: SSOP GND pad → bottom GND pour)。
    # ratsnest が track endpoint inside pour を pour rep に union する
    # 仕様 (routing.ratsnest) と組合せて、次ラウンドで MST が再評価される。
    #
    # 同一 net に複数の pour 島がある場合 (例: アナログ/デジタル GND 分離) は
    # pour_polys で polygon id 単位に管理する。
    # pour_connected を polygon id 単位の DSU マーカとし、別島の同ネット端子
    # 間エッジを誤って "両側 pour 連結なので skip" 扱いしないようにする。
    from .routing import _point_in_polygon as _pip
    pour_polys: dict = {}                 # net -> list of (poly_id, layer, set((i,j)))
    pour_cells: dict = {}                 # net -> layer -> union of all polys (Dijkstra goal check の高速版)
    for poly in board.of_kind("polygon"):
        if not (poly.net and poly.outline
                and getattr(poly, "closed", True)):
            continue
        if poly.layer not in copper:
            continue
        xs = [p[0] for p in poly.outline]
        ys = [p[1] for p in poly.outline]
        i0 = max(0, int((min(xs) - minx) // grid))
        j0 = max(0, int((min(ys) - miny) // grid))
        i1 = min(nx - 1, int((max(xs) - minx) // grid))
        j1 = min(ny - 1, int((max(ys) - miny) // grid))
        pcells_this: set = set()
        for i in range(i0, i1 + 1):
            for j in range(j0, j1 + 1):
                px = minx + i * grid
                py = miny + j * grid
                if _pip((px, py), poly.outline, poly.holes):
                    pcells_this.add((i, j))
        if pcells_this:
            pour_polys.setdefault(poly.net, []).append(
                (id(poly), poly.layer, pcells_this))
            pour_cells.setdefault(poly.net, {}).setdefault(
                poly.layer, set()).update(pcells_this)

    def obstacle_cells(cur_net, *, track_owners=False,
                       rippable_ids=None) -> tuple:
        """層 -> ブロックされたセル集合 (cur_net 以外の銅箔).

        track_owners=True で (blocked, soft_owners) を返す:
            blocked: 通行不可 (パッド/ビア/keepout、および rippable_ids に
              入っていない Track/Via)。
            soft_owners: dict[layer][cell] -> list[Track | Via]。
              rip-up 時に「高コストで通れるが通ったら rip-up 候補」となるセル。
              1 セルに複数 owner が乗りうるので list (id-dedup) で保持。
              Track と Via が同一セルに混在し得る (v0.16 で via も rippable)。
        rippable_ids:
            None: 互換動作。track_owners=True なら他ネット Track/Via は全て soft。
            set: 指定 id の Track/Via のみ soft、それ以外は hard (例: autoroute が
                敷いた obj だけ rip-up 候補とし、手動/preload は hard block で保護)。
        track_owners=False (既定) は従来通り blocked (パッド+トラック+ビア一括) のみ返す。
        """
        blocked = {l: set(outline_blocked) for l in copper}
        soft_owners: dict = {l: {} for l in copper}

        def mark_box(layer, cx, cy, hx, hy, *, owner=None):
            # セル番号は 0..nx-1 / 0..ny-1（探索側 `< nx`, `< ny` と整合）。
            if layer not in blocked:
                return
            i0 = max(0, int((cx - hx - minx) // grid))
            j0 = max(0, int((cy - hy - miny) // grid))
            i1 = min(nx - 1, int((cx + hx - minx) // grid))
            j1 = min(ny - 1, int((cy + hy - miny) // grid))
            for i in range(i0, i1 + 1):
                for j in range(j0, j1 + 1):
                    if owner is not None and track_owners:
                        # Soft cell: 既に hard blocked なら soft 化しない (pad 優先).
                        # 1 セルに複数 Track/Via が重なる場合は全 owner を保持
                        # (id-dedup)。先勝ち上書きは違反 owner の取り逃しを生む。
                        if (i, j) not in blocked[layer]:
                            lst = soft_owners[layer].setdefault((i, j), [])
                            if not any(o is owner for o in lst):
                                lst.append(owner)
                    else:
                        blocked[layer].add((i, j))
                        # 万一 soft に入っていたら除去 (pad/keepout が track を覆う)
                        soft_owners[layer].pop((i, j), None)

        # Pads は hard block (rip-up 不可)
        for inst in board.components:
            for pad in inst.pads:
                if pad.net == cur_net:
                    continue
                cx, cy = inst.pad_world(pad)
                hx, hy = pad.size[0] // 2 + inflate, pad.size[1] // 2 + inflate
                for L in _pad_layers(inst, pad, copper):
                    mark_box(L, cx, cy, hx, hy)
        # Vias は他ネットなら基本 hard block (Track が通ると短絡)。
        # ただし soft_mode で rippable_ids に id(via) が含まれていれば、
        # 「コストを払って通れる」soft owner として扱う (rip-up の選択肢拡大)。
        for v in board.of_kind("via"):
            if v.net == cur_net:
                continue
            r = v.diameter // 2 + inflate
            soft_via = track_owners and (
                rippable_ids is None or id(v) in rippable_ids)
            for L in _via_layers(v, copper):
                mark_box(L, v.at[0], v.at[1], r, r,
                         owner=v if soft_via else None)
        # Keep-out 領域 (hard block, ネット問わず) も pad と同列に扱う。
        # layer="keepout"=全銅箔層、"top_keepout"=top のみ、"bottom_keepout"=bottom のみ。
        # Polygon の点内包判定 (_point_in_ring, ray-casting) で
        # 非矩形 (L 字/凹形) も正確に扱う。
        from .routing import _point_in_ring
        for poly in board.of_kind("polygon"):
            if poly.layer == "keepout":
                target_layers = list(copper)
            elif poly.layer == "top_keepout" and "top" in copper:
                target_layers = ["top"]
            elif poly.layer == "bottom_keepout" and "bottom" in copper:
                target_layers = ["bottom"]
            else:
                continue
            if len(poly.outline) < 3:
                continue
            if not getattr(poly, "closed", True):
                continue                        # 開いた折れ線 = 装飾扱い
            xs = [p[0] for p in poly.outline]
            ys = [p[1] for p in poly.outline]
            # bbox 内のセルだけ走査 (全マップを舐めない)。境界余白に inflate を
            # 加えて、polygon に「接する」セルまで含める。
            i0 = max(0, int((min(xs) - inflate - minx) // grid))
            j0 = max(0, int((min(ys) - inflate - miny) // grid))
            i1 = min(nx - 1, int((max(xs) + inflate - minx) // grid))
            j1 = min(ny - 1, int((max(ys) + inflate - miny) // grid))
            for i in range(i0, i1 + 1):
                for j in range(j0, j1 + 1):
                    # セル中心を world 座標に
                    px = minx + i * grid
                    py = miny + j * grid
                    if _point_in_ring((px, py), poly.outline):
                        for L in target_layers:
                            blocked[L].add((i, j))
                            soft_owners[L].pop((i, j), None)
        # Tracks: track_owners=False なら全て hard。
        # track_owners=True なら soft 化するが、rippable_ids が指定されている
        # 場合は「autoroute が敷いた Track だけ」soft、その他 (手動/preload) は
        # hard とする (rip-up 不能な Track を soft 化すると素通しできてしまうので).
        for t in board.of_kind("track"):
            if t.net == cur_net or t.layer not in blocked:
                continue
            hw = t.width // 2 + inflate
            cx, cy = (t.start[0] + t.end[0]) // 2, (t.start[1] + t.end[1]) // 2
            hx = abs(t.end[0] - t.start[0]) // 2 + hw
            hy = abs(t.end[1] - t.start[1]) // 2 + hw
            soft_track = track_owners and (
                rippable_ids is None or id(t) in rippable_ids)
            mark_box(t.layer, cx, cy, hx, hy,
                     owner=t if soft_track else None)
        if track_owners:
            return blocked, soft_owners
        return blocked

    SOFT_PENALTY = 50            # rip-up モードでの soft セル通過コスト (grid 倍)

    def route_one(net, a, b, la, lb, *, soft_mode: bool = False,
                  excluded_pour_ids: set | None = None):
        """成功なら (objects, violations, used_pour, reached_pour_id) を返す。失敗なら理由文字列。

        soft_mode=False (既定): 他ネット銅箔は hard block。Track は board に直接
          add される (従来通り)。
        soft_mode=True (rip-up 用): 他ネット Track は高コストで通過可。
          violations は通過した soft セルの owner Track/Via 集合。pad は常に hard。

        la/lb = 端点 a/b が実在する銅箔層集合。
        excluded_pour_ids: src が既に DSU 連結している pour 島の id 集合。
          Dijkstra goal で reached_pour_id がこの集合に属する場合は無効化し、
          別 pour 島か b への到達まで探索を続ける。multi-pour 同ネットで a が P1
          に居て b が P2 に居るケースで、a が trivially P1 を goal にして
          0-progress 成功する Crit-A バグを防ぐ。
        """
        if excluded_pour_ids is None:
            excluded_pour_ids = set()
        if soft_mode:
            # rip-up は「autoroute が敷いた Track」のみ対象。手動/preload Track
            # (track_owner に id 未登録) は hard block にして保護する。
            rippable_ids = set(obj_owner.keys())
            blocked, soft_owners = obstacle_cells(
                net, track_owners=True, rippable_ids=rippable_ids)
        else:
            blocked = obstacle_cells(net)
            soft_owners = None
        sa, sb = cell(a), cell(b)
        for L in la:                     # 端点セルは自層で必ず通れるように
            blocked[L].discard(sa)
            if soft_owners is not None:
                soft_owners[L].pop(sa, None)
        for L in lb:
            blocked[L].discard(sb)
            if soft_owners is not None:
                soft_owners[L].pop(sb, None)
        # 同ネット pour 内セルも代替 goal 候補。net のキーが無ければ空 dict。
        net_pour_cells = pour_cells.get(net, {})
        net_pour_polys = pour_polys.get(net, ())
        via_cost = grid * 10
        soft_step = grid * SOFT_PENALTY
        # 斜め 1 ステップ = √2 * grid。整数近似 (誤差 < 0.01%)。
        diag_step = (grid * 1414) // 1000
        start = [(0, sa[0], sa[1], L) for L in la]
        dist = {}
        pq = []
        for c, i, j, L in start:
            dist[(i, j, L)] = 0
            heapq.heappush(pq, (0, i, j, L))
        prev = {}
        goal = None
        used_pour = False
        reached_pour_id = None              # 到達した pour 島の polygon id
        while pq:
            d, i, j, L = heapq.heappop(pq)
            if d > dist.get((i, j, L), 1 << 62):
                continue
            if (i, j) == sb and L in lb:
                goal = (i, j, L); break
            # 代替 goal: 同ネット pour 内のセルに pour 層で到達したら成立。
            # ratsnest 側で track endpoint が pour 内なら DSU 結合される
            # ので、次ラウンドで残接続が再評価され、別端子が同 pour に繋がる。
            # どの pour 島に到達したかを id(poly) で記録 (multi-pour 区別用)。
            # excluded_pour_ids に属する pour は無効化 (src が既に居る島を
            # trivially goal にすると 0-progress 成功になるため)。
            if L in net_pour_cells and (i, j) in net_pour_cells[L]:
                cand_pid = None
                for pid, pl, pcells in net_pour_polys:
                    if pid in excluded_pour_ids:
                        continue
                    if pl == L and (i, j) in pcells:
                        cand_pid = pid; break
                if cand_pid is not None:
                    reached_pour_id = cand_pid
                    goal = (i, j, L); used_pour = True; break
            # 同層 4 軸近傍
            for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                ni, nj = i + di, j + dj
                if not (0 <= ni < nx and 0 <= nj < ny):
                    continue
                if (ni, nj) in blocked[L]:
                    continue
                # soft セルは高コストで通過可能
                extra = soft_step if (soft_owners is not None
                                       and (ni, nj) in soft_owners[L]) else 0
                nd = d + grid + extra
                if nd < dist.get((ni, nj, L), 1 << 62):
                    dist[(ni, nj, L)] = nd; prev[(ni, nj, L)] = (i, j, L)
                    heapq.heappush(pq, (nd, ni, nj, L))
            # 同層 4 斜近傍 (45°)。コーナーセル (i+di,j) と (i,j+dj) が両方
            # passable のときだけ許可: 障害物の角を物理的に切り取らないため
            # (clearance 違反になる)。soft セルは「軽くかすめる」だけなので
            # コーナー hard block でなければ通す。
            for di, dj in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
                ni, nj = i + di, j + dj
                if not (0 <= ni < nx and 0 <= nj < ny):
                    continue
                if (ni, nj) in blocked[L]:
                    continue
                if (i + di, j) in blocked[L] or (i, j + dj) in blocked[L]:
                    continue
                # 目的セル + コーナー2セルを通過する unique owner 数で
                # penalty を決める (cell-count 加算だと
                # 1 つの太い rippable track が 3 セル占有時に 3 倍計上され、
                # rip-up の blocker 数 (=ペア数) と semantics がずれる)。
                if soft_owners is not None:
                    soft_ids = set()
                    for c in ((ni, nj), (i + di, j), (i, j + dj)):
                        for o in soft_owners[L].get(c, ()):
                            soft_ids.add(id(o))
                    extra = soft_step * len(soft_ids)
                else:
                    extra = 0
                nd = d + diag_step + extra
                if nd < dist.get((ni, nj, L), 1 << 62):
                    dist[(ni, nj, L)] = nd; prev[(ni, nj, L)] = (i, j, L)
                    heapq.heappush(pq, (nd, ni, nj, L))
            # 層変更（ビア）。ただしパッド上は禁止 (SMD パッドの穴開け不良を防ぐ)。
            if (i, j) in no_via_cells:
                continue
            for L2 in copper:
                if L2 == L or (i, j) in blocked[L2]:
                    continue
                extra = soft_step if (soft_owners is not None
                                       and (i, j) in soft_owners[L2]) else 0
                nd = d + via_cost + extra
                if nd < dist.get((i, j, L2), 1 << 62):
                    dist[(i, j, L2)] = nd; prev[(i, j, L2)] = (i, j, L)
                    heapq.heappush(pq, (nd, i, j, L2))
        if goal is None:
            # Phase A: failure reason 細分化。pad_pinch (start/goal pad 周囲が
            # 他ネット pad で囲まれて escape 自由度ほぼゼロ) は AI が
            # via fanout で救済を提案するシグナル。
            def _free_neighbors(c, layers):
                ci, cj = c
                free = 0
                for L_ in layers:
                    for di in (-1, 0, 1):
                        for dj in (-1, 0, 1):
                            if di == 0 and dj == 0:
                                continue
                            ni, nj = ci + di, cj + dj
                            if 0 <= ni < nx and 0 <= nj < ny:
                                if (ni, nj) not in blocked[L_]:
                                    free += 1
                return free

            sa_free = _free_neighbors(sa, la)
            sb_free = _free_neighbors(sb, lb)
            # 1 層 SMD パッド: 8 近傍中 6+ が塞がれていたら pinch とみなす。
            # 多層 THT は両層合計 16 近傍中 12+ で pinch (実際はほぼ起こらない)。
            threshold_a = 2 * len(la)
            threshold_b = 2 * len(lb)
            if sa_free <= threshold_a or sb_free <= threshold_b:
                return "pad_pinch"
            return "no_path"
        # 経路復元
        path = [goal]
        while path[-1] in prev:
            path.append(prev[path[-1]])
        path.reverse()
        # ジオメトリ化（端点は厳密座標に）
        nodes = [(world(i, j), L) for (i, j, L) in path]
        nodes[0] = (a, nodes[0][1])
        # pour 到達時は終点は pour 内のセル座標 (b に強制しない: b は別場所のパッド)。
        if not used_pour:
            nodes[-1] = (b, nodes[-1][1])
        # 層ごとのランに分割し、層変更点にビアを置く
        runs, vias = [], []
        cur_layer = nodes[0][1]
        pts = [nodes[0][0]]
        for k in range(1, len(nodes)):
            w, L = nodes[k]
            pw, pL = nodes[k - 1]
            if L != pL:                  # 同一セルで層変更 → ビア
                runs.append((pL, pts))
                vias.append((pw, pL, L))
                pts = [pw]
                cur_layer = L
            else:
                pts.append(w)
        runs.append((cur_layer, pts))

        def simplify(ps):
            ps = [p for i, p in enumerate(ps) if i == 0 or p != ps[i - 1]]
            if len(ps) <= 2:
                return ps
            out = [ps[0]]
            for i in range(1, len(ps) - 1):
                ax, ay = ps[i][0] - out[-1][0], ps[i][1] - out[-1][1]
                bx, by = ps[i + 1][0] - ps[i][0], ps[i + 1][1] - ps[i][1]
                if ax * by - ay * bx != 0:    # 非共線（コーナー）
                    out.append(ps[i])
            out.append(ps[-1])
            return out

        def chamfer_corners(ps, max_cut, layer):
            """直角コーナー (軸並行 → 軸並行) に 45度斜め線を挿入する.

            コーナー点 p1 の前後セグメントから cut 長を取って斜辺へ置換。
            cut は max_cut と各セグメント長の 1/3 の最小値（過度に切らない）。
            隣接コーナーが近接すると重なる可能性があるため、2点を順に置換する。

            斜辺 a→b が通る可能性のあるセル (外側コーナー
            (pi - sign(vx1), pj + sign(vy2)) など) は Dijkstra path 上に無く
            validated でない。`blocked[layer]` に該当セルが含まれる場合は
            chamfer を skip して元の 90 度コーナーを残す。layer が無効なら
            検証 skip (互換)。"""
            if len(ps) <= 2 or max_cut < 1:
                return ps
            layer_blocked = blocked.get(layer) if isinstance(blocked, dict) else None
            out = [ps[0]]
            for i in range(1, len(ps) - 1):
                p0, p1, p2 = ps[i - 1], ps[i], ps[i + 1]
                vx1, vy1 = p1[0] - p0[0], p1[1] - p0[1]
                vx2, vy2 = p2[0] - p1[0], p2[1] - p1[1]
                ortho1 = (vx1 == 0) ^ (vy1 == 0)        # 1 軸だけ非ゼロ
                ortho2 = (vx2 == 0) ^ (vy2 == 0)
                # 90度コーナー: 入射が x のみで出射が y のみ、またはその逆
                corner = ortho1 and ortho2 and (
                    (vx1 != 0 and vy2 != 0) or (vy1 != 0 and vx2 != 0))
                if not corner:
                    out.append(p1)
                    continue
                L1 = abs(vx1) + abs(vy1)
                L2 = abs(vx2) + abs(vy2)
                cut = min(max_cut, L1 // 3, L2 // 3)
                if cut < 1:
                    out.append(p1)
                    continue
                ux1 = (vx1 // L1) if vx1 else 0
                uy1 = (vy1 // L1) if vy1 else 0
                ux2 = (vx2 // L2) if vx2 else 0
                uy2 = (vy2 // L2) if vy2 else 0
                a = (p1[0] - ux1 * cut, p1[1] - uy1 * cut)
                b = (p1[0] + ux2 * cut, p1[1] + uy2 * cut)
                # 斜辺 a→b の bbox を覆うセル全てが allowed か検証
                # (blocked = hard obstacles。soft セルは越えても rip-up で扱う)。
                if layer_blocked:
                    ai, aj = cell(a)
                    bi, bj = cell(b)
                    i0, i1 = (ai, bi) if ai <= bi else (bi, ai)
                    j0, j1 = (aj, bj) if aj <= bj else (bj, aj)
                    intrudes = any(
                        (ii, jj) in layer_blocked
                        for ii in range(i0, i1 + 1)
                        for jj in range(j0, j1 + 1))
                    if intrudes:
                        out.append(p1)              # 安全側: chamfer 放棄
                        continue
                out.append(a)
                out.append(b)
            out.append(ps[-1])
            return out

        # 45度コーナー化: コーナーから切り取る最大長 (グリッド 2 つ分程度)
        chamfer_cut = max(grid * 2, 1_000_000)         # 既定 ≥1mm

        # 実際の Track 幅はネットごとに解決した値を使う（クラス別線幅対応）。
        track_width = resolve_width(net)
        # オブジェクトは作るだけで board へは add しない (caller が commit する)。
        # soft_mode/通常モードの両方でこの方針 (ownership 記録のため)。
        new_objects: list = []
        for layer, pl in runs:
            sp = simplify(pl)
            sp = chamfer_corners(sp, chamfer_cut, layer)  # 90度→45度コーナー化
            for i in range(len(sp) - 1):
                new_objects.append(Track(start=sp[i], end=sp[i + 1],
                                         width=track_width,
                                         layer=layer, net=net))
        for vp, l1, l2 in vias:
            new_objects.append(Via(at=vp, diameter=via_diameter, hole=via_hole,
                                    from_layer=l1, to_layer=l2, net=net))

        # 違反 (rip-up 候補): 経路が通った soft セルの owner Track/Via 集合。
        # Track/Via は dataclass のため hashable でないので id() で dedup したリストで返す。
        # 1 セルに複数 owner が重なるケースで取り逃さないよう list を展開して全て集める。
        #
        # 斜めステップは target セルだけでなく 2 つの corner
        # セル (i+di, j) と (i, j+dj) も物理的に通過する。これらの owner も
        # violations に積まないと、rip-up が見逃した blocker を新 track が
        # そのまま跨ぐ (短絡の原因)。同層内 |Δi|=|Δj|=1 ステップを検出して
        # corner cells も走査する。via (層変更) ステップは対象外。
        violations: list = []
        if soft_owners is not None:
            seen_ids = set()

            def _gather(layer, cell_ij):
                cell_tracks = soft_owners[layer].get(cell_ij)
                if not cell_tracks:
                    return
                for tk in cell_tracks:
                    if id(tk) not in seen_ids:
                        seen_ids.add(id(tk))
                        violations.append(tk)

            prev_node = None
            for node in path:
                pi, pj, pL = node
                _gather(pL, (pi, pj))
                if prev_node is not None:
                    qi, qj, qL = prev_node
                    if qL == pL:
                        di = pi - qi
                        dj = pj - qj
                        if abs(di) == 1 and abs(dj) == 1:
                            _gather(pL, (qi + di, qj))   # 横 corner
                            _gather(pL, (qi, qj + dj))   # 縦 corner
                prev_node = node

        return (new_objects, violations, used_pour, reached_pour_id)

    # 順序戦略: composite は (太線ネット先, 高ファンアウト先, 混雑領域先, 短い順)。
    # 太線ネット (POWER 等) は障害物半径が大きく、後回しにすると詰む確率が
    # 高いので最優先で通す。ファンアウトが大きいネットも同様に、空いている
    # うちに骨格を作っておく方がトータルで成功率が高い (FTDI 実測で確認)。
    # 混雑領域 (他ネット pad 密度が高い) は迂回路が乏しいので先に通す。
    # 同一ネット内では短い辺を先に処理し、MST を漸進的に完成させる。
    default_width = resolve_width("")
    net_width_cache: dict = {n: resolve_width(n) for n in board.nets()}
    net_fanout: dict = {}
    for inst in board.components:
        for pad in inst.pads:
            if pad.net:
                net_fanout[pad.net] = net_fanout.get(pad.net, 0) + 1
    for v in board.of_kind("via"):
        if v.net:
            net_fanout[v.net] = net_fanout.get(v.net, 0) + 1

    # 混雑予測用に (pad_world, net) を全部集めておく。via もネット占有として
    # 数える (実機では既存配線も混雑要因)。
    all_pads_xy: list = []
    for inst in board.components:
        for pad in inst.pads:
            all_pads_xy.append((inst.pad_world(pad), pad.net or ""))
    for v in board.of_kind("via"):
        all_pads_xy.append((v.at, v.net or ""))

    _DENSITY_MARGIN = _mil(50)            # bbox 外側の余白 (短いペアでも近傍を拾う)

    # density は all_pads_xy が変わらないので (net, frozenset(a,b)) 単位で
    # キャッシュ可能。composite_key は greedy/rip-up の各反復で呼ばれるので、
    # キャッシュなしだと O(reps × |rn| × |pads|) になる。
    #
    # (設計上 skip): all_pads_xy は autoroute 開始時の
    # snapshot で rip-up 後の新規 via を反映しない。density は **ルーティング
    # 順序の heuristic** であり、実 routing 判定は obstacle_cells が現在の
    # board state を毎回再評価するので correctness 影響は無い。
    # 動的更新は後続改善余地として保留。
    _density_cache: dict = {}

    def density_score(net: str, a: tuple, b: tuple) -> int:
        ck = (net, frozenset((a, b)))
        cached = _density_cache.get(ck)
        if cached is not None:
            return cached
        xmin = min(a[0], b[0]) - _DENSITY_MARGIN
        xmax = max(a[0], b[0]) + _DENSITY_MARGIN
        ymin = min(a[1], b[1]) - _DENSITY_MARGIN
        ymax = max(a[1], b[1]) + _DENSITY_MARGIN
        cnt = 0
        for (px, py), pn in all_pads_xy:
            if pn == net:
                continue
            if xmin <= px <= xmax and ymin <= py <= ymax:
                cnt += 1
        _density_cache[ck] = cnt
        return cnt

    def composite_key(r):
        w = net_width_cache.get(r.net, default_width)
        # 太線ほど先 (降順) → -w を昇順ソート
        # ファンアウト多いネットほど先 (降順) → -fanout を昇順ソート
        # 混雑領域ほど先 (降順) → -density を昇順ソート
        # 同点なら短い順: 隣接端子間の短辺で漸進的に MST を結合する方が、
        # 長辺で大ジャンプするよりリスクが低い (短辺が積み重なれば長辺は MST 上不要になる)
        # 最後に決定論的 tiebreaker
        d = density_score(r.net, r.a, r.b)
        return (-w, -net_fanout.get(r.net, 2), -d, r.length, r.net, r.a, r.b)

    sort_key = composite_key if priority == "composite" else (lambda r: r.length)

    # ownership: 各 Track/Via が「どの (net, a, b) ペアで生成されたか」を覚える。
    # rip-up 時に blocker Track/Via の所属ペアを特定し、再キューに戻すために必要。
    # Via も rippable 対象に含めることで、他ネット via に囲まれた領域でも
    # rip-up が via 経由迂回の選択肢を取れる。
    obj_owner: dict = {}          # id(Track|Via) -> (net, a_coord, b_coord)
    pair_objects: dict = {}       # (net, a, b) -> list of created Track/Via
    # rip-up でルートが消えたら、それが追加した
    # pour_connected エントリも retract しないと _swap_for_pour が誤判定する。
    # pair → そのルートが pour_connected に登録した (coord, pour_id) のリスト。
    pair_pour_marks: dict = {}    # pair -> list[(coord, pour_id)]

    def commit(objects, pair):
        for obj in objects:
            board.add(obj)
            if isinstance(obj, (Track, Via)):
                obj_owner[id(obj)] = pair
            pair_objects.setdefault(pair, []).append(obj)
            emit("track" if isinstance(obj, Track) else "via", obj)

    def remove_pair_tracks(pair) -> list:
        """ペアの全 Track/Via を board から外し ownership を消す。剥がした objects を返す.

        rip-up rollback で「剥がした古い経路を戻す」必要があるため
        objects 列を返り値として返す。

        実装: list.remove() はループ内で O(N) なので、対象 id を set にして
        1 回 board.objects を書き換えれば O(N) で済む (rip-up が大量に
        Track を剥がすケースで効く)。
        """
        objs = pair_objects.pop(pair, [])
        # Stage 2 fix: pour_connected の retract は objs の有無に依らず必要
        # (まれに pair_objects 空でも pour_connected だけ更新済みのケース対策)。
        for coord, pour_id in pair_pour_marks.pop(pair, ()):
            ids = pour_connected.get(coord)
            if ids:
                ids.discard(pour_id)
                if not ids:
                    pour_connected.pop(coord, None)
        if not objs:
            return []
        remove_ids = {id(o) for o in objs}
        board.objects[:] = [o for o in board.objects
                             if id(o) not in remove_ids]
        for o in objs:
            obj_owner.pop(id(o), None)
            # 観測者 (GUI 等) が board state と同期できるよう削除を通知
            # (追加だけ emit して削除を emit しないと
            # 重複描画やゴースト要素が残る)。
            emit("track_removed" if isinstance(o, Track) else "via_removed", o)
        return objs

    def make_failed(r, reason):
        return FailedConnection(
            net=r.net, a=r.a, b=r.b,
            a_name=coord_name.get(r.a, ""),
            b_name=coord_name.get(r.b, ""),
            reason=reason)

    result = RouteResult()
    failed_keys = set()
    failed_records: dict = {}     # key -> Ratsnest (rip-up 時に la/lb を引くため)

    # failed_key は net 名を含めるべき。座標ペアが同じでも別ネットなら
    # 別案件として扱わないと、ある net で失敗した座標ペアが他 net の再試行を
    # 巻き込んで打ち切られる (共通バス座標で発生し得る).
    def _key(rn_):
        return (rn_.net, frozenset((rn_.a, rn_.b)))

    # Pour 連結済み端子の追跡 (polygon id 単位)。pour 層上 + pour 内部にある端子は
    # 出発時点で済 (どの島に属するかを id(polygon) で記録)。
    # used_pour 成功のたびに src + 到達した pour 島 id を追加。次回 MST が同じ端子を
    # 再選択しても swap で b 側を routing し、無限ループにならない。
    # 両側が **同じ pour 島** に居る場合のみ redundant 扱いで skip
    # (別島の同ネット pour 間エッジを誤って skip しない)。
    #
    # seed 判定は exact 座標で _point_in_polygon。pour_polys の
    # cells set は cell-center sampling なので grid 境界端子で ratsnest と
    # 食い違うことがある。ratsnest (routing.py) は exact terminal coord で
    # 判定するので、ここでも合わせる。
    pour_connected: dict = {}             # coord -> set[id(poly)]
    _net_polys_by_net: dict = {}
    for poly in board.of_kind("polygon"):
        if not (poly.net and poly.outline
                and getattr(poly, "closed", True)):
            continue
        if poly.layer not in copper:
            continue
        _net_polys_by_net.setdefault(poly.net, []).append(poly)
    for n_, pos_layers in net_terminals_with_layers(board).items():
        for poly in _net_polys_by_net.get(n_, ()):
            for pos, layers in pos_layers.items():
                if poly.layer in layers and _pip(
                        pos, poly.outline, poly.holes):
                    pour_connected.setdefault(pos, set()).add(id(poly))

    def _share_pour(a, b) -> bool:
        return bool(pour_connected.get(a, set())
                    & pour_connected.get(b, set()))

    def _swap_for_pour(r):
        """pour 連結状態に応じて (src, dst, excluded_pour_ids) を返す。

        greedy / rip-up soft / re-greedy 3 phase で
        同じ swap ロジックを使うため抽出。両端同 pour 島ならば (None, None, None)
        を返して呼び出し側に skip を伝える。

        excluded_pour_ids は src が既に居る pour 島の id 集合 (Crit-A 対応:
        Dijkstra goal がそこを trivially 採用するのを抑止)。
        """
        a_pc = bool(pour_connected.get(r.a))
        b_pc = bool(pour_connected.get(r.b))
        if a_pc and b_pc and _share_pour(r.a, r.b):
            return None, None, None
        if a_pc and not b_pc:
            src, dst = r.b, r.a
        else:
            src, dst = r.a, r.b
        excluded = set(pour_connected.get(src, set()))
        return src, dst, excluded

    while True:
        rn = [r for r in ratsnest(board) if _key(r) not in failed_keys]
        if not rn:
            break
        rn.sort(key=sort_key)
        r = rn[0]
        key = _key(r)
        src, dst, excluded = _swap_for_pour(r)
        if src is None:
            # 両端が同じ pour 島に居る → 既に物理的に導通 (MST 余剰エッジ)。skip。
            failed_keys.add(key)
            continue
        la = term_layers.get(src) or set(copper)
        lb = term_layers.get(dst) or set(copper)
        emit("connect_start", (r.net, src, dst))
        ret = route_one(r.net, src, dst, la, lb,
                        excluded_pour_ids=excluded)
        if isinstance(ret, str):
            reason = ret
        else:
            objects, _violations, _used_pour, _reached_pid = ret
            commit(objects, (r.net, src, dst))
            reason = None
            # 進捗保証: 通常モードは _key 一致で no_progress 検出。
            # pour 成功は src を pour 連結セットに追加 (到達 polygon id 付き)。
            # 次回 MST が同じ端子を再選択しても swap で b 側を routing し、
            # 無限ループにならない。excluded_pour_ids により _used_pour=True
            # なら _reached_pid は必ず非 None (dead else 削除)。
            if _used_pour:
                pour_connected.setdefault(src, set()).add(_reached_pid)
                pair_pour_marks.setdefault(
                    (r.net, src, dst), []).append((src, _reached_pid))
            elif any(_key(x) == key for x in ratsnest(board)):
                remove_pair_tracks((r.net, src, dst))
                reason = "no_progress"
        if reason is None:
            result.routed += 1
            emit("connect_done", (r.net, src, dst))
        else:
            failed_keys.add(key)
            failed_records[key] = r
            result.failed.append(make_failed(r, reason))
            emit("connect_fail", (r.net, src, dst))
    # ----------------------------------------------------------------------
    # Rip-up & Retry フェーズ (ripup=True のみ)
    # ----------------------------------------------------------------------
    # 戦略:
    #   1. 失敗した接続 fp について soft Dijkstra を試す (他ネット Track を高コスト
    #      で通過可)。
    #   2. 経路が見つかり、通過した soft セルの owner Track/Via 集合 violations が
    #      ripup_max_blockers 以下なら:
    #      - violations の Track を所属ペア単位で rip up
    #      - 新経路を commit
    #      - rip-up されたペアを「未配線」に戻し、次ラウンドの greedy に回す
    #   3. ripup_rounds 回まで繰り返し、進捗が止まったら終了。
    # 同じペアが過度に rip-up されないよう ripup_history で発振を抑止。
    if ripup and result.failed:
        ripup_history: dict = {}    # pair -> rip-up された回数 (累積)
        MAX_RIPUP_PER_PAIR = 3

        def _fc_key(fc):
            return (fc.net, frozenset((fc.a, fc.b)))

        for _round in range(ripup_rounds):
            still_failed: list = []
            progressed = False
            queued_pairs: list = []   # 今ラウンドで rip-up され再キュー予定のペア

            for fc in result.failed:
                key = _fc_key(fc)
                r = failed_records.get(key)
                if r is None:
                    still_failed.append(fc); continue
                # 同じ pour swap ロジックを適用。
                src, dst, excluded = _swap_for_pour(r)
                if src is None:
                    # 既に共通 pour 連結済み → rip-up 不要、failed リストから除去。
                    failed_keys.add(key)
                    progressed = True
                    continue
                la = term_layers.get(src) or set(copper)
                lb = term_layers.get(dst) or set(copper)
                ret = route_one(r.net, src, dst, la, lb, soft_mode=True,
                                excluded_pour_ids=excluded)
                if isinstance(ret, str):
                    still_failed.append(fc); continue
                objects, violations, fp_used_pour, fp_reached_pid = ret
                # 違反 Track の所属ペアを集計
                ripup_pairs = set()
                for tk in violations:
                    pair = obj_owner.get(id(tk))
                    if pair:
                        ripup_pairs.add(pair)
                # 制限: rip-up 対象ペアが多すぎる / 同じペアを限度超で rip-up しない
                if len(ripup_pairs) > ripup_max_blockers:
                    still_failed.append(fc); continue
                if any(ripup_history.get(p, 0) >= MAX_RIPUP_PER_PAIR
                        for p in ripup_pairs):
                    still_failed.append(fc); continue
                # Rip up: 剥がしたオブジェクトと pour_marks の両方を覚えておき、
                # 巻き戻し時に復元できるようにする (pour_marks
                # 未復元だと pour_connected が rollback 後にステイル化する).
                removed_snapshot: dict = {}
                removed_marks_snapshot: dict = {}
                for pair in ripup_pairs:
                    removed_marks_snapshot[pair] = list(
                        pair_pour_marks.get(pair, ()))
                    removed_snapshot[pair] = remove_pair_tracks(pair)
                    ripup_history[pair] = ripup_history.get(pair, 0) + 1
                    result.routed -= 1
                # Commit 新経路 (src/dst 方向で記録)
                fp_pair = (r.net, src, dst)
                commit(objects, fp_pair)
                # 進捗チェック: 自分が ratsnest から消えたか
                # (pour 到達経路は物理的進捗確実なのでスキップ)。
                no_progress = (
                    not fp_used_pour
                    and any(_key(x) == key for x in ratsnest(board))
                )
                if no_progress:
                    # まだ繋がってない → 巻き戻し: 新経路を外し、剥がした古い track を復元
                    remove_pair_tracks(fp_pair)
                    for pair, objs in removed_snapshot.items():
                        if objs:
                            commit(objs, pair)
                            result.routed += 1
                            ripup_history[pair] -= 1
                            # pour_marks も復元 (pour_connected との整合維持)
                            for coord, pour_id in removed_marks_snapshot.get(
                                    pair, ()):
                                pour_connected.setdefault(
                                    coord, set()).add(pour_id)
                                pair_pour_marks.setdefault(
                                    pair, []).append((coord, pour_id))
                    still_failed.append(fc)
                    continue
                # rip-up 成功: 失敗だった接続が今回成功 → routed +=1
                result.routed += 1
                progressed = True
                emit("connect_done", (r.net, src, dst))
                failed_keys.discard(key)
                queued_pairs += list(ripup_pairs)
                # pour 連結セット更新 (rip-up phase でも greedy と同期させる)。
                # excluded_pour_ids 経由で fp_reached_pid は必ず非 None。
                if fp_used_pour:
                    pour_connected.setdefault(src, set()).add(fp_reached_pid)
                    pair_pour_marks.setdefault(
                        fp_pair, []).append((src, fp_reached_pid))

            # 今ラウンドで rip-up された旧ペアは「次の greedy で再挑戦」候補
            for pair in queued_pairs:
                failed_keys.discard((pair[0], frozenset((pair[1], pair[2]))))

            # 再 greedy: still_failed と queued_pairs を含めて未配線が残っていれば走らせる
            while True:
                rn = [r for r in ratsnest(board) if _key(r) not in failed_keys]
                if not rn:
                    break
                rn.sort(key=sort_key)
                r = rn[0]
                key = _key(r)
                # greedy と同じ pour swap ロジック適用。
                src, dst, excluded = _swap_for_pour(r)
                if src is None:
                    failed_keys.add(key)
                    progressed = True
                    continue
                la = term_layers.get(src) or set(copper)
                lb = term_layers.get(dst) or set(copper)
                ret = route_one(r.net, src, dst, la, lb,
                                excluded_pour_ids=excluded)
                if isinstance(ret, str):
                    failed_keys.add(key)
                    failed_records[key] = r
                    still_failed.append(make_failed(r, ret))
                    continue
                objects, _, used_pour, reached_pid = ret
                commit(objects, (r.net, src, dst))
                no_progress = (
                    not used_pour
                    and any(_key(x) == key for x in ratsnest(board))
                )
                if no_progress:
                    remove_pair_tracks((r.net, src, dst))
                    failed_keys.add(key)
                    failed_records[key] = r
                    still_failed.append(make_failed(r, "no_progress"))
                else:
                    result.routed += 1
                    progressed = True
                    emit("connect_done", (r.net, src, dst))
                    if used_pour:
                        pour_connected.setdefault(src, set()).add(reached_pid)
                        pair_pour_marks.setdefault(
                            (r.net, src, dst), []).append((src, reached_pid))

            # still_failed を次ラウンドの failed に
            # ただし dedupe: 同じ (net, key) は 1 度だけ
            seen = set()
            dedup = []
            for fc in still_failed:
                k = _fc_key(fc)
                if k in seen:
                    continue
                seen.add(k)
                dedup.append(fc)
            result.failed = dedup
            if not progressed:
                break

    # remaining = 真の未配線数（最終ラッツネスト件数）。failed は今回失敗扱いに
    # した接続のリストで意味が違う（失敗してもMSTの別経路で繋がる場合がある）。
    result.remaining = len(ratsnest(board))
    if _evt_err[0] is not None:
        result.note = (result.note + " " if result.note else "") + \
                      f"on_event 例外を抑止: {_evt_err[0]}"
    return result
