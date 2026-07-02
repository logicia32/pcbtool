"""pcb.drc — デザインルールチェック（ルールは registry 自己登録）.

公開API: DRC_RULES, DRCIssue, run_drc
依存:     core, pcb.board, pcb.rules
不変条件: 各チェックは関数 (Board) -> list[DRCIssue]、@DRC_RULES.register("名前") で登録。
          run_drc は登録済み全チェックを実行するだけ（追加でこの関数は不変）。
          DRCIssue.__str__ は従来の日本語メッセージを返すので、list[str] を期待していた
          旧コード（CLI/Web/tests/status bar の f-string）は無変更で動作する。
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional, Tuple

from ..core import Registry, format_length
from .board import Board
from .rules import RuleKind

__all__ = ["DRC_RULES", "DRCIssue", "run_drc"]

DRC_RULES = Registry("pcb.drc")


@dataclass
class DRCIssue:
    """1件のDRC違反。GUIは where/layer でマーカーを描画する。

    旧 list[str] API 互換のため __str__ が日本語の説明文を返す（f-string/print/
    比較 == "..." まで透過に動く）。kind は集計用のID（"min_width"等）。"""
    kind: str
    message: str
    where: Optional[Tuple[int, int]] = None    # 内部単位(nm)。None なら全体的な違反
    layer: Optional[str] = None

    def __str__(self) -> str:
        return self.message

    def __eq__(self, other) -> bool:
        # 旧テスト互換: assertEqual(run_drc(b), [])／文字列リスト比較が成り立つように
        if isinstance(other, DRCIssue):
            return (self.kind, self.message, self.where, self.layer) == \
                   (other.kind, other.message, other.where, other.layer)
        if isinstance(other, str):
            return self.message == other
        return NotImplemented

    def __hash__(self):
        return hash((self.kind, self.message, self.where, self.layer))

    def __contains__(self, item) -> bool:
        # 旧コード `"foo" in issue` 互換（メッセージ部分文字列検索）
        return str(item) in self.message


def _segs_strictly_cross(a1, a2, b1, b2) -> bool:
    """2 線分が真に X 状交差するか (端点接触・共線は除く)."""
    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    d1 = cross(b1, b2, a1)
    d2 = cross(b1, b2, a2)
    d3 = cross(a1, a2, b1)
    d4 = cross(a1, a2, b2)
    return (((d1 > 0 and d2 < 0) or (d1 < 0 and d2 > 0))
            and ((d3 > 0 and d4 < 0) or (d3 < 0 and d4 > 0)))


def _seg_dist_with_closest(a1, a2, b1, b2):
    """2 線分の最短距離と、その近接点の中点(int,int)を返す。"""
    # 端点→線分の 4 距離だけでは、X 字に内部交差する 2 線分について
    # 最短距離 0 を返せない (両端点とも相手線分から離れているため)。
    # → 真の交差を先に判定して 0 を返す。
    if _segs_strictly_cross(a1, a2, b1, b2):
        cx = int((a1[0] + a2[0] + b1[0] + b2[0]) // 4)
        cy = int((a1[1] + a2[1] + b1[1] + b2[1]) // 4)
        return 0.0, (cx, cy)

    def pt_seg(p, s1, s2):
        px, py = p; x1, y1 = s1; x2, y2 = s2
        dx, dy = x2 - x1, y2 - y1
        if dx == 0 and dy == 0:
            return math.hypot(px - x1, py - y1), (x1, y1)
        t = max(0, min(1, ((px - x1) * dx + (py - y1) * dy) / (dx * dx + dy * dy)))
        qx, qy = x1 + t * dx, y1 + t * dy
        return math.hypot(px - qx, py - qy), (qx, qy)
    candidates = [
        (*pt_seg(a1, b1, b2), a1),
        (*pt_seg(a2, b1, b2), a2),
        (*pt_seg(b1, a1, a2), b1),
        (*pt_seg(b2, a1, a2), b2),
    ]
    d, q, p = min(candidates, key=lambda x: x[0])
    cx = int((p[0] + q[0]) // 2)
    cy = int((p[1] + q[1]) // 2)
    return d, (cx, cy)


@DRC_RULES.register("min_width")
def _min_width(board: Board) -> list:
    """各トラックに対し、そのネット/層の context で最特異な WIDTH ルールを引いて比較。

    ネットクラスごとに違う線幅最小値を持つ盤に対応するため、ルール解決を
    トラック単位で行う（同じ kind=WIDTH のルールが複数あっても、最も specific
    なものが選ばれる）。"""
    out = []
    for t in board.of_kind("track"):
        rule = board.rule(RuleKind.WIDTH, net=t.net, layer=t.layer)
        if not rule or not rule.min:
            continue
        if t.width < rule.min:
            mid = (int((t.start[0] + t.end[0]) // 2),
                   int((t.start[1] + t.end[1]) // 2))
            scope_note = f" [{rule.scope}]" if rule.scope and rule.scope != "all" else ""
            out.append(DRCIssue(
                kind="min_width",
                message=(f"配線幅不足 {t.layer} {format_length(t.width)} "
                         f"< 最小 {format_length(rule.min)}{scope_note}"),
                where=mid, layer=t.layer))
    return out


_BUCKET_SIZE_NM = 5_000_000          # 5mm bucket; 一般的 PCB ライン間距離より十分大きく
                                     # かつグリッド数 (W/5mm × H/5mm) が爆発しない


def _track_bbox_expanded(t, req: int) -> tuple:
    hw = t.width // 2 + req
    xs = (t.start[0], t.end[0]); ys = (t.start[1], t.end[1])
    return (min(xs) - hw, min(ys) - hw, max(xs) + hw, max(ys) + hw)


@DRC_RULES.register("clearance")
def _clearance(board: Board) -> list:
    """クリアランスは「2 オブジェクト間の所要間隔」なので、両者のうち
    より大きい値を要求する側を採用する（厳しい側に合わせる）。

    現状は track-track 間のみを検査する。track-pad / track-via / pad-pad などの
    対は未実装（将来拡張）。pad は静的（フットプリント由来）で配置時点で
    DRC 違反が出にくいこと、計算量が四次元的に増えること、を理由に後送り。

    最適化: 旧実装は O(N²) で全ペア比較していた (521 tracks で 13万ペア=1.3s,
    数千 tracks で分単位)。現実装は (layer, grid bucket) で Track をビン分けし、
    各 Track と「自身が触れる bucket に居る他 Track だけ」を比較する。
    違反候補は (gap+req) bbox が重なる Track のみなので、空間的に離れた組合せ
    は探索しない。バケット数は数百〜数千で、bucket あたり Track 数は 10 前後。
    結果は元の O(N²) と完全に等価 (同じ DRCIssue 集合; 違反を取りこぼさない)。
    """
    tracks = board.of_kind("track")
    if len(tracks) < 2:
        return []

    # 各 Track の clearance 要求値を事前計算 (ルール参照は重いので 1 回だけ)。
    reqs: list = []
    max_req = 0
    for t in tracks:
        r = board.rule(RuleKind.CLEARANCE, net=t.net, layer=t.layer)
        v = r.min if r else 0
        reqs.append(v)
        if v > max_req:
            max_req = v
    if max_req <= 0:
        return []

    # bucket 化: (layer, bx, by) -> [track index]。
    # bbox はその Track が最も厳しい要求 (自身 req と他 Track の max_req のうち大)
    # で膨らませる必要がある — 取りこぼし防止のため一律 max_req で膨らませる。
    buckets: dict = {}

    def cells_of(t, req):
        x0, y0, x1, y1 = _track_bbox_expanded(t, req)
        bx0 = x0 // _BUCKET_SIZE_NM; by0 = y0 // _BUCKET_SIZE_NM
        bx1 = x1 // _BUCKET_SIZE_NM; by1 = y1 // _BUCKET_SIZE_NM
        return [(bx, by) for bx in range(bx0, bx1 + 1)
                          for by in range(by0, by1 + 1)]

    for i, t in enumerate(tracks):
        for cell in cells_of(t, max_req):
            buckets.setdefault((t.layer, cell), []).append(i)

    out = []
    seen: set = set()           # 同ペアを 2 度比較しないための (i, j) (i<j)
    for i, a in enumerate(tracks):
        for cell in cells_of(a, max_req):
            for j in buckets.get((a.layer, cell), ()):
                if j <= i:
                    continue
                key = (i, j)
                if key in seen:
                    continue
                seen.add(key)
                b = tracks[j]
                if a.net and a.net == b.net:
                    continue
                req = reqs[i] if reqs[i] >= reqs[j] else reqs[j]
                if req <= 0:
                    continue
                d, mid = _seg_dist_with_closest(a.start, a.end, b.start, b.end)
                gap = d - (a.width + b.width) / 2
                if gap < req:
                    out.append(DRCIssue(
                        kind="clearance",
                        message=(f"クリアランス違反 {a.layer}: net'{a.net or '?'}'-"
                                 f"'{b.net or '?'}' 間 {format_length(int(gap))} "
                                 f"< {format_length(req)}"),
                        where=mid, layer=a.layer))
    return out


def _poly_edge_segments(poly) -> list:
    """Polygon の全エッジ (outline + holes) を線分列で返す。"""
    segs = []
    rings = [poly.outline] + list(getattr(poly, "holes", None) or ())
    for ring in rings:
        n = len(ring)
        if n < 3:
            continue
        for i in range(n):
            segs.append((ring[i], ring[(i + 1) % n]))
    return segs


def _point_inside_pour_conductor(p, poly) -> bool:
    """点 p が pour の銅箔部分 (outline 内 ∧ 全 holes 外) に在るか."""
    from .routing import _point_in_ring
    if not _point_in_ring(p, poly.outline):
        return False
    for h in getattr(poly, "holes", None) or ():
        if _point_in_ring(p, h):
            return False
    return True


def _pad_effective_layers_for_drc(inst, pad, copper=None) -> set:
    """pad の実層集合 (multi/側面反転対応)。pour 層との一致判定用.

    旧版は {"top","bottom"} ハードコードで 4 層以上の stack に追従
    しなかった。copper (board.stack.copper の名前列) を渡せば多層も正しく扱う。
    後方互換: copper=None なら従来通り 2 層基板を仮定。
    """
    if pad.layer == "multi":
        return set(copper) if copper else {"top", "bottom"}
    if inst.side == "bottom":
        return {{"top": "bottom", "bottom": "top"}.get(pad.layer, pad.layer)}
    return {pad.layer}


@DRC_RULES.register("pour_clearance")
def _pour_clearance(board: Board) -> list:
    """同層・異ネットの Polygon (ベタ) と他導体 (pad/track/via) の侵入検査.

    Why: gnd_pour() は生成時に他ネット導体周りをアンチパッドで抜くが、その後
      (a) pour を再生成せず手で Track を追加した、(b) Polygon を JSON で直接書いた、
      といった場合に他ネット導体が pour の銅箔部分に侵入していると DRC が見逃す。
      本ルールはその穴を埋める。
    実装: 「導体の代表点 (pad 中心 / via 中心 / track 両端点) が pour の銅箔部分
      (outline 内 ∧ 全 holes 外) に在る」ことを違反と判定する単純化版。
      理由: holes が重なり合うと多角形エッジ間距離による厳密検査が誤検出する
      (隣接 anti-pad の内側エッジが「境界」扱いされて隣の導体に近接判定される)
      ため、まず最も重要な「侵入」のみを確実に検出する。
    限界: 「アンチパッドが clearance 不足で生成された」「track が anti-pad ぎりぎり
      を通る」のような近接違反は本ルールでは捉えない。pour 生成側の clearance
      パラメータの正しさ前提。track-track DRC (`clearance` ルール) は別途有効。
    """
    from .routing import _copper_layer_names, _via_layers
    copper = _copper_layer_names(board)

    out = []
    polygons = list(board.of_kind("polygon"))
    if not polygons:
        return out

    def report(poly, kind_label, other_net, where):
        out.append(DRCIssue(
            kind="pour_clearance",
            message=(f"ベタ侵入 {poly.layer} pour net'{poly.net}' "
                     f"内に {kind_label} net'{other_net or '?'}' が在る"),
            where=where, layer=poly.layer))

    for poly in polygons:
        if not poly.net or len(poly.outline) < 3:
            continue
        if not getattr(poly, "closed", True):
            continue                       # 開いた線は領域を持たないので skip
        for inst in board.components:
            for pad in inst.pads:
                pad_layers = _pad_effective_layers_for_drc(
                    inst, pad, [l.name for l in board.stack.copper])
                if poly.layer not in pad_layers or pad.net == poly.net:
                    continue
                cx, cy = inst.pad_world(pad)
                if _point_inside_pour_conductor((cx, cy), poly):
                    report(poly, f"{inst.designator}.{pad.name}", pad.net,
                           (cx, cy))
        for t in board.of_kind("track"):
            if t.layer != poly.layer or t.net == poly.net or t.width <= 0:
                continue
            mid = ((t.start[0] + t.end[0]) // 2, (t.start[1] + t.end[1]) // 2)
            if _point_inside_pour_conductor(t.start, poly) or \
               _point_inside_pour_conductor(t.end, poly) or \
               _point_inside_pour_conductor(mid, poly):
                report(poly, "track", t.net, mid)
        for v in board.of_kind("via"):
            if v.net == poly.net or v.diameter <= 0:
                continue
            if poly.layer not in _via_layers(v, copper):
                continue
            if _point_inside_pour_conductor(v.at, poly):
                report(poly, "via", v.net, v.at)
    return out


def _keepout_layers_for_poly(poly_layer: str, copper: list) -> list:
    """keepout polygon の layer 名から、対象となる銅箔層名を返す。"""
    if poly_layer == "keepout":
        return list(copper)
    if poly_layer == "top_keepout" and "top" in copper:
        return ["top"]
    if poly_layer == "bottom_keepout" and "bottom" in copper:
        return ["bottom"]
    return []


_DEFAULT_EDGE_CLEARANCE_NM = 300_000          # 0.3mm = 約 12mil (一般的 PCB の標準)


@DRC_RULES.register("edge_clearance")
def _edge_clearance(board: Board) -> list:
    """銅箔 (pad/track/via) と board.outline の距離が edge_clearance 未満なら違反.

    Why: 基板外形 (V カット/ルーター加工) ぎりぎりに銅箔があると、製造工程で
    銅箔が剥がれる/エッジ短絡が発生する。一般的 PCB は 0.3mm (≈12mil) を目安。
    Rule "edge_clearance" (RuleKind は無いので "all" スコープの DesignRule
    として WIDTH/CLEARANCE ではなく専用の数値で扱う簡易実装。
    既定値 0.3mm。board.rules に kind="edge_clearance" の DesignRule を入れれば上書き可。
    """
    if not board.outline or len(board.outline) < 3:
        return []
    # outline を閉ループ線分に分解
    pts = list(board.outline)
    if pts[0] != pts[-1]:
        pts.append(pts[0])
    segs = [(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
    # 閾値 (kind=RuleKind.EDGE_CLEARANCE の DesignRule があれば優先、無ければ既定)
    # `and r.min` で 0 が falsy 扱いになり、ユーザが「明示的に
    # edge_clearance=0」と無効化したくても既定値 0.3mm が残っていた。
    # ルール存在チェックだけにし、min=0 はそのまま採用 (= 違反なし扱い)。
    req = _DEFAULT_EDGE_CLEARANCE_NM
    for r in board.rules:
        if r.kind == RuleKind.EDGE_CLEARANCE:
            req = r.min
            break
    out = []

    def dist_point_to_outline(p) -> int:
        best = 1 << 62
        for s1, s2 in segs:
            d, _ = _seg_dist_with_closest(p, p, s1, s2)
            if d < best:
                best = int(d)
        return best

    def report(layer, kind_label, where, gap):
        out.append(DRCIssue(
            kind="edge_clearance",
            message=(f"基板外形クリアランス違反 {layer or '?'}: "
                     f"{kind_label} {format_length(gap)} < "
                     f"{format_length(req)}"),
            where=where, layer=layer))

    # Pad: 中心から outline までの距離 - (max(half-size)) を比較
    for inst in board.components:
        for pad in inst.pads:
            cx, cy = inst.pad_world(pad)
            half = max(pad.size) // 2 if pad.size else 0
            d = dist_point_to_outline((cx, cy)) - half
            if d < req:
                report(pad.layer, f"pad {inst.designator}.{pad.name}",
                       (cx, cy), d)
    # Track: 端点 + 中点に加え、線分 vs outline 線分の最短距離も評価。
    # これにより凹形 outline や切り欠き付近を「両端が遠いが中央が近い」線分も
    # 拾える。
    for t in board.of_kind("track"):
        if t.width <= 0:
            continue
        hw = t.width // 2
        mid = ((t.start[0] + t.end[0]) // 2,
               (t.start[1] + t.end[1]) // 2)
        best = 1 << 62
        # 端点+中点の点 vs outline
        for ep in (t.start, t.end, mid):
            best = min(best, dist_point_to_outline(ep) - hw)
        # 線分 vs outline 線分の最短距離
        for s1, s2 in segs:
            d, _ = _seg_dist_with_closest(t.start, t.end, s1, s2)
            if d - hw < best:
                best = d - hw
        if best < req:
            report(t.layer, "track", mid, int(best))
    # Via
    for v in board.of_kind("via"):
        if v.diameter <= 0:
            continue
        d = dist_point_to_outline(v.at) - v.diameter // 2
        if d < req:
            report(None, "via", v.at, d)
    return out


@DRC_RULES.register("keepout")
def _keepout(board: Board) -> list:
    """Keep-out 領域内に track/pad/via の銅箔が在ったら違反。

    Why: 機構部品の下、放熱領域、アンテナ近傍など「銅箔禁止」エリアに配線が
    入っていると組立/性能上の問題になる。autoroute は keepout を obstacle 化
    して回避するが、手動配線や JSON 直書きでは入る恐れがあるので DRC でも検査。

    実装: 多角形の正確な点内包判定 (_point_in_ring) + 線分対多角形交差で、
    L 字/凹形の keep-out や、両端が外で内部を貫通する Track も正しく検出する。
    """
    from .routing import _copper_layer_names, _via_layers, _point_in_ring
    copper = _copper_layer_names(board)
    out = []
    # keepout polygon を層毎に集める (bbox は早期スクリーニング用)
    zones: dict = {l: [] for l in copper}    # layer -> [(bbox, polygon), ...]
    for poly in board.of_kind("polygon"):
        layers = _keepout_layers_for_poly(poly.layer, copper)
        if not layers or len(poly.outline) < 3:
            continue
        xs = [p[0] for p in poly.outline]; ys = [p[1] for p in poly.outline]
        bbox = (min(xs), min(ys), max(xs), max(ys))
        for L in layers:
            zones[L].append((bbox, poly))
    if not any(zones.values()):
        return out

    def in_bbox(p, bbox):
        return bbox[0] <= p[0] <= bbox[2] and bbox[1] <= p[1] <= bbox[3]

    def point_in_poly(p, bbox, poly):
        if not in_bbox(p, bbox):       # bbox スクリーニング (高速)
            return False
        return _point_in_ring(p, poly.outline)

    def seg_seg_intersect(p1, p2, p3, p4):
        """2 線分 [p1-p2] と [p3-p4] が真に交差するか (端点接触含む)."""
        def cross(o, a, b):
            return (a[0]-o[0])*(b[1]-o[1]) - (a[1]-o[1])*(b[0]-o[0])
        d1 = cross(p3, p4, p1)
        d2 = cross(p3, p4, p2)
        d3 = cross(p1, p2, p3)
        d4 = cross(p1, p2, p4)
        if ((d1 > 0 and d2 < 0) or (d1 < 0 and d2 > 0)) and \
           ((d3 > 0 and d4 < 0) or (d3 < 0 and d4 > 0)):
            return True
        # 共線/端点接触は False (凹形の頂点接触で過検出しないため)
        return False

    def seg_intersects_polygon(s, e, bbox, poly):
        """線分 [s-e] が polygon 内部に侵入するか.

        判定: (1) どちらかの端点が内部、または (2) outline のどれかと真に交差。
        bbox に全く触れていなければ即 False (高速)。
        """
        # bbox 簡易棄却: 線分 bbox と poly bbox が重ならない場合
        sx0, sx1 = (s[0], e[0]) if s[0] <= e[0] else (e[0], s[0])
        sy0, sy1 = (s[1], e[1]) if s[1] <= e[1] else (e[1], s[1])
        if sx1 < bbox[0] or sx0 > bbox[2] or sy1 < bbox[1] or sy0 > bbox[3]:
            return False
        if point_in_poly(s, bbox, poly) or point_in_poly(e, bbox, poly):
            return True
        ring = poly.outline
        n = len(ring)
        for i in range(n):
            p3 = ring[i]; p4 = ring[(i + 1) % n]
            if seg_seg_intersect(s, e, p3, p4):
                return True
        return False

    def report(layer, kind_label, where):
        out.append(DRCIssue(
            kind="keepout",
            message=f"Keep-out 違反 {layer}: {kind_label} が禁止領域内",
            where=where, layer=layer))

    # Pad
    for inst in board.components:
        for pad in inst.pads:
            from .pour import _pad_world_bbox
            try:
                bb = _pad_world_bbox(inst, pad)
                pad_layers_set = set()
                if pad.layer == "multi":
                    pad_layers_set = set(copper)
                elif inst.side == "bottom":
                    pad_layers_set = {{"top": "bottom", "bottom": "top"}.get(
                        pad.layer, pad.layer)}
                else:
                    pad_layers_set = {pad.layer}
            except Exception:                          # noqa: BLE001
                continue
            cx = (bb[0] + bb[2]) // 2; cy = (bb[1] + bb[3]) // 2
            # Pad は中心点と bbox 4 隅のいずれかが polygon 内なら違反
            corners = [(cx, cy), (bb[0], bb[1]), (bb[2], bb[1]),
                       (bb[0], bb[3]), (bb[2], bb[3])]
            for L in pad_layers_set:
                hit = False
                for bbox, poly in zones.get(L, ()):
                    if any(point_in_poly(c, bbox, poly) for c in corners):
                        report(L, f"pad {inst.designator}.{pad.name}", (cx, cy))
                        hit = True
                        break
                if hit:
                    break
    # Track: 線分対多角形 (両端中だけでなく貫通も検出)
    for t in board.of_kind("track"):
        if t.layer not in zones or not zones[t.layer]:
            continue
        for bbox, poly in zones[t.layer]:
            if seg_intersects_polygon(t.start, t.end, bbox, poly):
                mid = ((t.start[0] + t.end[0]) // 2,
                       (t.start[1] + t.end[1]) // 2)
                report(t.layer, "track", mid)
                break
    # Via (multi 層想定)
    for v in board.of_kind("via"):
        for L in _via_layers(v, copper):
            hit = False
            for bbox, poly in zones.get(L, ()):
                if point_in_poly(v.at, bbox, poly):
                    report(L, "via", v.at)
                    hit = True
                    break
            if hit:
                break
    return out


@DRC_RULES.register("hole_size")
def _hole(board: Board) -> list:
    out = []
    for v in board.of_kind("via"):
        rule = board.rule(RuleKind.HOLE_SIZE, net=v.net)
        if not rule or not rule.min:
            continue
        if 0 < v.hole < rule.min:
            out.append(DRCIssue(
                kind="hole_size",
                message=(f"ドリル径不足 via@{v.at} {format_length(v.hole)} "
                         f"< {format_length(rule.min)}"),
                where=tuple(v.at)))
    for c in board.components:
        for p in c.pads:
            rule = board.rule(RuleKind.HOLE_SIZE, net=p.net, layer=p.layer)
            if not rule or not rule.min:
                continue
            if 0 < p.hole < rule.min:
                out.append(DRCIssue(
                    kind="hole_size",
                    message=(f"ドリル径不足 {c.designator}.{p.name} "
                             f"{format_length(p.hole)} < {format_length(rule.min)}"),
                    where=tuple(c.pad_world(p)), layer=p.layer))
    return out


def run_drc(board: Board) -> list:
    """全DRCチェックを実行し DRCIssue のリストを返す。

    返り値の各要素は __str__/__eq__(str) で旧 str API と互換。"""
    issues: list = []
    for _name, check in DRC_RULES.items():
        issues += check(board)
    return issues
