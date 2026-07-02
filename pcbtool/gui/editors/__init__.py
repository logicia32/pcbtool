"""gui.editors — 機能ごとの対話的編集ロジック (Qt 非依存コア).

公開API: PolygonEditor, OutlineAdapter, PolygonAdapter, snap_to_grid
依存:     ..pcb (adapter のみ), 外部: なし
不変条件: ここに置くのは「状態 + 純粋関数」だけ。Qt 描画/イベント変換は
          gui.app / gui.scene 側で行う。これによりロジックを unittest 単体で
          回せ、回帰検出を容易にする。
"""
from .polygon import (
    PolygonEditor,
    OutlineAdapter,
    NewOutlineAdapter,
    PolygonAdapter,
    snap_to_grid,
    hit_test_vertex,
    hit_test_edge,
)

__all__ = [
    "PolygonEditor",
    "OutlineAdapter",
    "NewOutlineAdapter",
    "PolygonAdapter",
    "snap_to_grid",
    "hit_test_vertex",
    "hit_test_edge",
]
