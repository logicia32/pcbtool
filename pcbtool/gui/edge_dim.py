"""外形/Keep-out 編集での「辺の寸法ダイアログ」の数値ロジック.

Qt 非依存。テスト容易性のため計算と「クリック点からの最寄り辺探索」を
分けてある。GUI 側 (app.py / dialog) は値を受け取って表示・編集・確定する。

公開API:
    nearest_edge(verts, xy)  : (x,y) から最寄りの辺インデックス i と距離^2 を返す
    edge_endpoints(verts, i) : 辺 i の (P1, P2) を返す。i は 0..n-1
    edge_length(p1, p2)      : float
    set_edge_length(p1, p2, new_len)
        P1 を固定、P2 を方向ベクトルに沿って new_len 離した点へ更新
        ゼロ長や負値は (p1, p2) を変えない。Y+up の板座標前提。
    move_endpoint(verts, vi, new_xy) : 頂点 vi を new_xy に置換した新リスト
"""
from __future__ import annotations

from math import hypot

__all__ = [
    "nearest_edge", "edge_endpoints", "edge_length",
    "set_edge_length", "move_endpoint",
]


def edge_endpoints(verts, i: int):
    n = len(verts)
    if n < 2:
        raise ValueError("頂点数が 2 未満")
    a = verts[i % n]
    b = verts[(i + 1) % n]
    return (a[0], a[1]), (b[0], b[1])


def edge_length(p1, p2) -> float:
    return hypot(p2[0] - p1[0], p2[1] - p1[1])


def _seg_dist2(p, a, b) -> float:
    ax, ay = a; bx, by = b; px, py = p
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return (px - ax) ** 2 + (py - ay) ** 2
    t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    qx, qy = ax + t * dx, ay + t * dy
    return (px - qx) ** 2 + (py - qy) ** 2


def nearest_edge(verts, xy):
    """頂点列が成すポリゴンの辺の中で xy に最も近い辺を返す.

    返り値: (edge_index, distance_squared)。verts < 2 頂点なら (None, +inf)."""
    n = len(verts)
    if n < 2:
        return None, float("inf")
    best_i, best_d2 = 0, float("inf")
    for i in range(n):
        a = verts[i]
        b = verts[(i + 1) % n]
        d2 = _seg_dist2(xy, a, b)
        if d2 < best_d2:
            best_d2 = d2; best_i = i
    return best_i, best_d2


def set_edge_length(p1, p2, new_len: float):
    """P1 を固定して、P2 を方向ベクトル沿いに new_len 離れた点へ移動.

    現状のエッジ長が 0 の場合や new_len<=0 では (p1, p2) を返す (no-op)."""
    cur = edge_length(p1, p2)
    if cur <= 0 or new_len <= 0:
        return p1, p2
    sx = (p2[0] - p1[0]) / cur
    sy = (p2[1] - p1[1]) / cur
    nx = int(round(p1[0] + sx * new_len))
    ny = int(round(p1[1] + sy * new_len))
    return p1, (nx, ny)


def move_endpoint(verts, vi: int, new_xy):
    """頂点 vi を new_xy に置き換えた新リストを返す (元リストは変更しない)."""
    out = list(verts)
    n = len(out)
    if not (0 <= vi < n):
        raise IndexError(vi)
    out[vi] = (int(new_xy[0]), int(new_xy[1]))
    return out
