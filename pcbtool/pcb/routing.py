"""pcb.routing — ネット端子の収集と未配線接続(ラッツネスト)の算出.

公開API: Ratsnest, net_terminals, ratsnest
依存:     core, pcb.board, pcb.objects
不変条件: 端子 = 各部品パッドのワールド座標とビア座標（ネット名付き）。
          既存トラックで接続済みの端子は同一グループ扱い。同ネットの Polygon (GND ベタ等)
          内側にある端子も同一グループとして結合する（ratsnest からは外れる）。
          各ネットで最小全域木(MST)を作り、まだ銅箔で繋がっていない辺をラッツネスト
          （引くべき接続）として返す。
"""
from __future__ import annotations

from dataclasses import dataclass

from .board import Board

__all__ = ["Ratsnest", "net_terminals", "ratsnest"]


@dataclass
class Ratsnest:
    net: str
    a: tuple          # 端子A 座標(nm)
    b: tuple          # 端子B 座標(nm)
    length: int       # マンハッタン長(nm)


class _DSU:
    def __init__(self):
        self.p: dict = {}
    def add(self, k):
        self.p.setdefault(k, k)
    def find(self, x):
        self.add(x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]; x = self.p[x]
        return x
    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[ra] = rb


def _copper_layer_names(board: Board) -> list:
    return [l.name for l in board.stack.copper] or ["top", "bottom"]


def _pad_effective_layers(inst, pad, copper: list) -> set:
    """パッドの所在銅箔層集合 (側面反転を反映)。multi は全銅箔層、SMD は単一層。"""
    if pad.layer == "multi":
        return set(copper)
    if inst.side == "bottom":
        flip = {"top": "bottom", "bottom": "top"}
        return {flip.get(pad.layer, pad.layer)}
    return {pad.layer}


def _via_layers(v, copper: list) -> set:
    """ビアの導通層 (from..to 間の銅箔層)。"""
    if v.from_layer not in copper or v.to_layer not in copper:
        return set(copper)            # 未知層名は安全側で全層扱い
    i, j = copper.index(v.from_layer), copper.index(v.to_layer)
    lo, hi = (i, j) if i <= j else (j, i)
    return set(copper[lo:hi + 1])


def net_terminals(board: Board) -> dict:
    """net名 -> [端子座標, ...]。

    端子座標のみの旧 API (後方互換)。層情報も欲しい場合は
    `net_terminals_with_layers()` を使う。
    """
    out: dict = {}
    for inst in board.components:
        for pad in inst.pads:
            if pad.net:
                out.setdefault(pad.net, []).append(inst.pad_world(pad))
    for v in board.of_kind("via"):
        if v.net:
            out.setdefault(v.net, []).append(v.at)
    return out


def net_terminals_with_layers(board: Board) -> dict:
    """net名 -> dict{(座標) -> set(銅箔層名)}。

    同一座標に複数端子 (重なり/積層) があれば層集合を union する。
    Polygon (ベタ) や Track のクリアランス判定で「この端子はどの層に在るか」を
    厳密に問うときに使う。
    """
    copper = _copper_layer_names(board)
    out: dict = {}
    for inst in board.components:
        for pad in inst.pads:
            if not pad.net:
                continue
            pos = inst.pad_world(pad)
            layers = _pad_effective_layers(inst, pad, copper)
            out.setdefault(pad.net, {}).setdefault(pos, set()).update(layers)
    for v in board.of_kind("via"):
        if not v.net:
            continue
        out.setdefault(v.net, {}).setdefault(v.at, set()).update(
            _via_layers(v, copper))
    return out


def _manh(a, b) -> int:
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def _point_in_ring(p, ring) -> bool:
    """ray-casting: 点 p が閉ループ ring (頂点列, 自動で閉じる) の内部か."""
    x, y = p
    inside = False
    n = len(ring)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = ring[i]; xj, yj = ring[j]
        # 水平レイの交差判定 (境界は内側扱い: pour 上の端子を取りこぼさないため)
        if ((yi > y) != (yj > y)) and \
           (x < (xj - xi) * (y - yi) / ((yj - yi) or 1) + xi):
            inside = not inside
        j = i
    return inside


def _point_in_polygon(p, outline, holes) -> bool:
    if not _point_in_ring(p, outline):
        return False
    for h in holes or ():
        if _point_in_ring(p, h):
            return False
    return True


def ratsnest(board: Board) -> list:
    """全ネットの未配線接続を算出。"""
    tracks_by_net: dict = {}
    for t in board.of_kind("track"):
        if t.net:
            tracks_by_net.setdefault(t.net, []).append(t)
    # 同ネットの Polygon (ベタ) を集める。SMD パッドは層一致が必要なので層を保持.
    # closed=False の開いた線 (Mech / 装飾) は接続性を持たないので除外.
    polys_by_net: dict = {}
    for poly in board.of_kind("polygon"):
        if (poly.net and poly.outline
                and getattr(poly, "closed", True)):
            polys_by_net.setdefault(poly.net, []).append(poly)

    out: list = []
    terms_with_layers = net_terminals_with_layers(board)
    for net, pos_to_layers in terms_with_layers.items():
        # 重複座標を除いた端子集合 (層は別途参照)
        uniq = sorted(pos_to_layers.keys())
        if len(uniq) < 2:
            continue
        dsu = _DSU()
        for p in uniq:
            dsu.add(p)
        # 既存トラックで接続済みの端子を結合（端点の座標一致で連結）
        for t in tracks_by_net.get(net, []):
            dsu.union(t.start, t.end)
        # 同ネットの Polygon (ベタ) 内に在り、かつ pour 層と端子の所在層が
        # 一致する端子だけを結合する。
        # Why: top SMD パッドが bottom GND pour の真上にあってもビアなしでは
        #   電気的に導通しない。座標のみで結合すると実機未接続のまま
        #   ratsnest が消える誤検出を起こす。
        for poly in polys_by_net.get(net, ()):
            rep = ("__pour__", poly.layer, id(poly))
            dsu.add(rep)
            for p in uniq:
                if poly.layer not in pos_to_layers[p]:
                    continue                # 層が無いので pour と導通しない
                if _point_in_polygon(p, poly.outline, poly.holes):
                    dsu.union(p, rep)
            # Track 端点が同ネット pour 内に在れば DSU で結合 (autoroute が
            # 「pour 到達」を goal として配線したケースのため). dsu.union(start,end)
            # 経由で track 全体・接続部品も pour rep に繋がる. layer は厳格に
            # 一致を要求 (異層 track が偶然 pour bbox に入っても物理的に導通しない).
            for t in tracks_by_net.get(net, ()):
                if t.layer != poly.layer:
                    continue
                for ep in (t.start, t.end):
                    if _point_in_polygon(ep, poly.outline, poly.holes):
                        dsu.add(ep)
                        dsu.union(ep, rep)
                        break        # start/end は既に互いに union 済み
        # Kruskal: 端子間の全辺を距離順に、異グループを繋ぐ辺をラッツネストに
        edges = []
        for i in range(len(uniq)):
            for j in range(i + 1, len(uniq)):
                edges.append((_manh(uniq[i], uniq[j]), uniq[i], uniq[j]))
        edges.sort()
        for d, a, b in edges:
            if dsu.find(a) != dsu.find(b):
                out.append(Ratsnest(net=net, a=a, b=b, length=d))
                dsu.union(a, b)
    return out
