"""gui.editors.polygon — 多角形編集の純粋ロジック.

公開API: PolygonEditor, OutlineAdapter, PolygonAdapter,
         snap_to_grid, hit_test_vertex, hit_test_edge
依存:     なし (pcb は adapter 経由でのみ触る。Qt 非依存)
不変条件:
  - 座標は内部単位 (nm) の整数 tuple `(x, y)`。
  - 頂点列は開いた表現で持ち、最後の頂点と最初の頂点が暗黙に閉じる
    (Board.outline / Polygon.outline と同じ規約)。
  - "編集中の頂点列" は adapter から独立して PolygonEditor が抱える。
    commit() で adapter.set() を呼ぶまで元データは変えない (取消可能)。
  - 多角形は最低 3 頂点。delete_vertex は 3 未満になる削除を拒否する。
  - hit_test の半径は nm 単位 (描画側でビュースケールから決める)。

使い方の要点:
  ed = PolygonEditor(OutlineAdapter(board), grid_nm=100_000)
  ed.begin()                     # adapter から頂点列を読む
  i = ed.hit_test_vertex(xy, r)  # クリック点で頂点ヒット
  if i is not None:
      ed.start_drag(i)
      ed.update_drag(new_xy)     # マウス移動
      ed.commit_drag()
  ed.commit()                    # adapter.set() → 元データを書き戻す
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional, Tuple

__all__ = [
    "PolygonEditor",
    "OutlineAdapter",
    "PolygonAdapter",
    "snap_to_grid",
    "hit_test_vertex",
    "hit_test_edge",
]

Point = Tuple[int, int]


# ============================== ジオメトリ補助 ==============================

def snap_to_grid(pt: Point, grid_nm: int) -> Point:
    """整数 nm 座標をグリッドに丸める。grid_nm<=0 ならそのまま。"""
    if grid_nm is None or grid_nm <= 0:
        return (int(pt[0]), int(pt[1]))
    g = int(grid_nm)
    x = int(pt[0])
    y = int(pt[1])
    # round-half-away-from-zero。負方向でも対称になるよう // ではなく divmod 経由。
    def r(v: int) -> int:
        q, m = divmod(v, g)
        return (q + (1 if m * 2 >= g else 0)) * g
    return (r(x), r(y))


def hit_test_vertex(vertices: list, pt: Point, radius_nm: int) -> Optional[int]:
    """pt から radius_nm 以内にある最寄りの頂点 index を返す (なければ None)。

    距離はマンハッタンではなくユークリッド (の自乗) で比較。同距離が複数あれ
    ば若い index を返す (描画優先順位と一致させ予測可能にする)。"""
    if not vertices or radius_nm <= 0:
        return None
    r2 = int(radius_nm) * int(radius_nm)
    best_i: Optional[int] = None
    best_d2 = r2 + 1
    px, py = pt
    for i, (x, y) in enumerate(vertices):
        dx = x - px
        dy = y - py
        d2 = dx * dx + dy * dy
        if d2 <= r2 and d2 < best_d2:
            best_d2 = d2
            best_i = i
    return best_i


def _proj_on_seg(a: Point, b: Point, p: Point) -> Tuple[Point, int]:
    """線分 a-b 上に点 p を射影した点 (整数 nm) と、射影点までの自乗距離。

    a==b のときは a を返す。"""
    ax, ay = a; bx, by = b; px, py = p
    dx, dy = bx - ax, by - ay
    denom = dx * dx + dy * dy
    if denom == 0:
        ddx, ddy = px - ax, py - ay
        return (ax, ay), ddx * ddx + ddy * ddy
    t_num = (px - ax) * dx + (py - ay) * dy
    if t_num <= 0:
        qx, qy = ax, ay
    elif t_num >= denom:
        qx, qy = bx, by
    else:
        qx = ax + (t_num * dx) // denom
        qy = ay + (t_num * dy) // denom
    ddx, ddy = px - qx, py - qy
    return (int(qx), int(qy)), int(ddx * ddx + ddy * ddy)


def hit_test_edge(vertices: list, pt: Point, radius_nm: int
                  ) -> Optional[Tuple[int, Point]]:
    """pt から radius_nm 以内にある最寄りの辺 (i→i+1) を返す。

    返り値は (辺の始点 index, 射影点)。閉ループ最終辺 (len-1 → 0) も含む。
    なければ None。"""
    n = len(vertices)
    if n < 2 or radius_nm <= 0:
        return None
    r2 = int(radius_nm) * int(radius_nm)
    best: Optional[Tuple[int, Point]] = None
    best_d2 = r2 + 1
    for i in range(n):
        a = vertices[i]
        b = vertices[(i + 1) % n]
        q, d2 = _proj_on_seg(a, b, pt)
        if d2 <= r2 and d2 < best_d2:
            best_d2 = d2
            best = (i, q)
    return best


# =============================== Adapter ==================================
# adapter は「頂点列の出し入れ」だけを担い、Board / Polygon entity を直接
# 触らせない。これにより PolygonEditor は pcb モジュールに依存せず unittest
# できる。

class OutlineAdapter:
    """Board.outline を編集対象として見せる adapter。"""

    def __init__(self, board):
        self.board = board

    def get(self) -> list:
        return [(int(x), int(y)) for x, y in (self.board.outline or [])]

    def set(self, vertices: Iterable[Point]) -> None:
        self.board.outline = [(int(x), int(y)) for x, y in vertices]


class NewOutlineAdapter:
    """新規外形 (空) を組み立てる adapter。

    既存の board.outline には触らず、commit (= editor.set()) 時にだけ書き戻す。
    キャンセル時は board.outline がそのまま残るので、誤って既存外形を失わない。"""

    def __init__(self, board):
        self.board = board

    def get(self) -> list:
        return []                              # 必ず空から開始

    def set(self, vertices: Iterable[Point]) -> None:
        self.board.outline = [(int(x), int(y)) for x, y in vertices]


class PolygonAdapter:
    """Polygon entity (Keepout やベタ含む) を編集対象として見せる adapter。

    holes は本ローダでは触らず外輪 (outline) のみを対象にする。"""

    def __init__(self, polygon):
        self.polygon = polygon

    def get(self) -> list:
        return [(int(x), int(y)) for x, y in (self.polygon.outline or [])]

    def set(self, vertices: Iterable[Point]) -> None:
        self.polygon.outline = [(int(x), int(y)) for x, y in vertices]


# ============================== PolygonEditor =============================

@dataclass
class _DragState:
    vertex_index: int
    original: Point


class PolygonEditor:
    """多角形 (頂点列) の対話的編集。Qt 非依存。

    状態:
      - active: begin/cancel/commit で開閉
      - vertices: 編集中の頂点列 (commit 前は adapter に書き戻さない)
      - drag: 現在ドラッグ中の頂点情報 (なければ None)
    """

    MIN_VERTICES = 2          # 2 点で開いた線 (polyline) も commit 可能

    def __init__(self, adapter, *, grid_nm: int = 0):
        self.adapter = adapter
        self.grid_nm = int(grid_nm)
        self._vertices: list = []
        self._active: bool = False
        self._drag: Optional[_DragState] = None
        self._dirty: bool = False

    # --- 基本状態 ----------------------------------------------------------
    @property
    def vertices(self) -> list:
        return list(self._vertices)

    @property
    def is_active(self) -> bool:
        return self._active

    @property
    def is_dragging(self) -> bool:
        return self._drag is not None

    @property
    def dirty(self) -> bool:
        return self._dirty

    def begin(self) -> None:
        """adapter から現在の頂点列を読み込んで編集を開始。"""
        self._vertices = [(int(x), int(y)) for x, y in self.adapter.get()]
        self._active = True
        self._drag = None
        self._dirty = False

    def cancel(self) -> None:
        """編集を破棄して adapter には書き戻さない。"""
        self._vertices = []
        self._active = False
        self._drag = None
        self._dirty = False

    def commit(self) -> bool:
        """編集を確定して adapter.set() を呼ぶ。dirty が立っていれば書き戻す。

        返り値: 実際に adapter.set() を呼んだか。"""
        if not self._active:
            return False
        wrote = False
        if self._dirty:
            if len(self._vertices) >= self.MIN_VERTICES:
                self.adapter.set(self._vertices)
                wrote = True
        self._active = False
        self._drag = None
        self._vertices = []
        self._dirty = False
        return wrote

    # --- 頂点編集 ----------------------------------------------------------
    def add_vertex(self, pt: Point) -> int:
        """末尾に頂点を追加。新規多角形を組み立てる用途。"""
        p = snap_to_grid(pt, self.grid_nm)
        # 直前と同じ点なら無視
        if self._vertices and self._vertices[-1] == p:
            return len(self._vertices) - 1
        self._vertices.append(p)
        self._dirty = True
        return len(self._vertices) - 1

    def insert_vertex(self, edge_index: int, pt: Point) -> int:
        """辺 (edge_index → edge_index+1) の中間に頂点を挿入し、新 index を返す。

        edge_index は閉ループの「始点 index」。len(v)-1 は最終辺 (v[-1]→v[0])。"""
        n = len(self._vertices)
        if n < 2:
            return self.add_vertex(pt)
        if not (0 <= edge_index < n):
            raise IndexError(f"edge_index out of range: {edge_index}")
        p = snap_to_grid(pt, self.grid_nm)
        new_index = edge_index + 1
        self._vertices.insert(new_index, p)
        self._dirty = True
        return new_index

    def delete_vertex(self, index: int) -> bool:
        """index の頂点を削除。残り 3 頂点未満になる場合は拒否し False を返す。"""
        n = len(self._vertices)
        if not (0 <= index < n):
            raise IndexError(f"index out of range: {index}")
        if n - 1 < self.MIN_VERTICES:
            return False
        del self._vertices[index]
        self._dirty = True
        # ドラッグ中なら整合性のため取り消す
        if self._drag and self._drag.vertex_index >= len(self._vertices):
            self._drag = None
        return True

    def move_vertex(self, index: int, pt: Point) -> None:
        """ドラッグ無しでの直接移動 (Inspector やキーボード操作向け)。"""
        n = len(self._vertices)
        if not (0 <= index < n):
            raise IndexError(f"index out of range: {index}")
        p = snap_to_grid(pt, self.grid_nm)
        if self._vertices[index] != p:
            self._vertices[index] = p
            self._dirty = True

    # --- ドラッグ ----------------------------------------------------------
    def start_drag(self, index: int) -> None:
        n = len(self._vertices)
        if not (0 <= index < n):
            raise IndexError(f"index out of range: {index}")
        self._drag = _DragState(vertex_index=index,
                                original=self._vertices[index])

    def update_drag(self, pt: Point) -> None:
        if self._drag is None:
            return
        p = snap_to_grid(pt, self.grid_nm)
        i = self._drag.vertex_index
        if self._vertices[i] != p:
            self._vertices[i] = p
            self._dirty = True

    def commit_drag(self) -> None:
        self._drag = None

    def cancel_drag(self) -> None:
        """ドラッグを破棄。開始時の位置に戻す。"""
        if self._drag is None:
            return
        i = self._drag.vertex_index
        if self._vertices[i] != self._drag.original:
            self._vertices[i] = self._drag.original
            # 戻したので dirty は他の編集次第。ここでは下げない (安全側)。
        self._drag = None

    # --- ヒットテスト (薄いラッパ) -----------------------------------------
    def hit_test_vertex(self, pt: Point, radius_nm: int) -> Optional[int]:
        return hit_test_vertex(self._vertices, pt, radius_nm)

    def hit_test_edge(self, pt: Point, radius_nm: int):
        return hit_test_edge(self._vertices, pt, radius_nm)
