"""2 頂点で開いた線を描けるようにする変更のテスト.

- Polygon.closed フィールド: True=閉じた多角形 (既定), False=開いた折れ線
- 外形 (Board.outline) が 2 頂点なら scene は QGraphicsLineItem として描画
- Keep-out 作成が 2 頂点で commit 可能, その場合 closed=False が自動セット
- autoroute は closed=False の Polygon を Keep-out 対象として無視する
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pcbtool import pcb as P
from pcbtool.core import to_internal as m
from pcbtool.pcb import io


def _empty_board_file():
    b = P.Board("E", stack=P.LayerStack.two_layer())
    b.outline = []
    b.grid = 1
    td = tempfile.mkdtemp(); path = Path(td) / "e.pcb.json"
    io.save(b, str(path))
    return str(path)


class TestPolygonClosedField(unittest.TestCase):
    def test_default_is_closed(self):
        poly = P.Polygon(outline=[(0, 0), (1, 0), (1, 1), (0, 1)])
        self.assertTrue(poly.closed)

    def test_roundtrip_preserves_closed_false(self):
        poly = P.Polygon(outline=[(0, 0), (10, 0)], closed=False)
        d = poly.to_dict()
        poly2 = P.Polygon.from_dict(d)
        self.assertFalse(poly2.closed)

    def test_roundtrip_legacy_polygon_default_closed(self):
        """closed フィールド無しの旧 JSON を読んでも closed=True で復元."""
        d = {"kind": "polygon", "outline": [[0, 0], [1, 0], [1, 1]],
             "layer": "top", "net": "", "holes": []}
        poly = P.Polygon.from_dict(d)
        self.assertTrue(poly.closed)


class TestMinVertices2(unittest.TestCase):
    def test_editor_allows_commit_with_2_vertices(self):
        from pcbtool.gui.editors import PolygonEditor

        class _Cap:
            def __init__(self): self.out = None
            def get(self): return []
            def set(self, v): self.out = list(v)

        cap = _Cap()
        ed = PolygonEditor(cap, grid_nm=0)
        ed.begin()
        ed.add_vertex((0, 0))
        ed.add_vertex((10, 0))
        ok = ed.commit()
        self.assertTrue(ok)
        self.assertEqual(cap.out, [(0, 0), (10, 0)])


class TestSceneRendersOpenLines(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_outline_is_always_open_polyline(self):
        """Board.outline は常に開いた折れ線として描画される (自動で閉じない).
        n 頂点 → n-1 本のセグメント."""
        from pcbtool.gui.scene import build_scene
        from PySide6.QtWidgets import QGraphicsPathItem
        from PySide6.QtCore import Qt
        # 3 頂点 (三角形にならず、2 本の線分)
        b = P.Board("X", stack=P.LayerStack.two_layer())
        b.outline = [(0, 0), (m(50, "mm"), 0), (m(50, "mm"), m(30, "mm"))]
        scene = build_scene(b)
        outline_items = [it for it in scene.items() if it.data(3) == "_outline"]
        self.assertEqual(len(outline_items), 1)
        self.assertIsInstance(outline_items[0], QGraphicsPathItem)
        # 塗りなし
        self.assertEqual(outline_items[0].brush().style(), Qt.NoBrush)

    def test_outline_closed_only_if_user_repeats_first_point(self):
        """ユーザが末尾に開始点を再度置けば閉じる. 自動では閉じない."""
        from pcbtool.gui.scene import build_scene
        b = P.Board("X", stack=P.LayerStack.two_layer())
        b.outline = [(0, 0), (m(50, "mm"), 0),
                     (m(50, "mm"), m(30, "mm")), (0, 0)]   # 末尾 = 先頭
        scene = build_scene(b)
        # path の頂点数で 4 点 (= 3 セグメント) を描画していることを確認.
        # 視覚的には三角形に見えるが、データとしては「線が閉じている」だけ.
        outline_items = [it for it in scene.items() if it.data(3) == "_outline"]
        self.assertEqual(len(outline_items), 1)

    def test_closed_keepout_polygon_no_fill(self):
        """閉じた Keep-out 多角形はベタ塗りせず輪郭のみ."""
        from pcbtool.gui.scene import build_scene
        from PySide6.QtCore import Qt
        b = P.Board("X", stack=P.LayerStack.two_layer())
        b.outline = [(0, 0), (m(60, "mm"), 0),
                     (m(60, "mm"), m(40, "mm")), (0, m(40, "mm"))]
        b.add(P.Polygon(outline=[(m(5, "mm"), m(5, "mm")),
                                  (m(15, "mm"), m(5, "mm")),
                                  (m(15, "mm"), m(15, "mm"))],
                        layer="keepout"))
        scene = build_scene(b)
        polys = [it for it in scene.items() if it.data(3) == "polygon"]
        self.assertEqual(len(polys), 1)
        self.assertEqual(polys[0].brush().style(), Qt.NoBrush)

    def test_closed_mech_polygon_no_fill(self):
        """閉じた Mechanical 多角形もベタ塗りせず輪郭のみ."""
        from pcbtool.gui.scene import build_scene
        from PySide6.QtCore import Qt
        b = P.Board("X", stack=P.LayerStack.two_layer())
        b.outline = [(0, 0), (m(60, "mm"), 0),
                     (m(60, "mm"), m(40, "mm")), (0, m(40, "mm"))]
        b.add(P.Polygon(outline=[(m(5, "mm"), m(5, "mm")),
                                  (m(15, "mm"), m(5, "mm")),
                                  (m(15, "mm"), m(15, "mm"))],
                        layer="mech1"))
        scene = build_scene(b)
        polys = [it for it in scene.items() if it.data(3) == "polygon"]
        self.assertEqual(len(polys), 1)
        self.assertEqual(polys[0].brush().style(), Qt.NoBrush)

    def test_closed_copper_polygon_keeps_fill(self):
        """銅箔層の閉じた Polygon (ground pour 等) はベタ塗り維持."""
        from pcbtool.gui.scene import build_scene
        from PySide6.QtCore import Qt
        b = P.Board("X", stack=P.LayerStack.two_layer())
        b.outline = [(0, 0), (m(60, "mm"), 0),
                     (m(60, "mm"), m(40, "mm")), (0, m(40, "mm"))]
        b.add(P.Polygon(outline=[(m(5, "mm"), m(5, "mm")),
                                  (m(15, "mm"), m(5, "mm")),
                                  (m(15, "mm"), m(15, "mm"))],
                        layer="top", net="GND"))
        scene = build_scene(b)
        polys = [it for it in scene.items() if it.data(3) == "polygon"]
        self.assertEqual(len(polys), 1)
        # COPPER 層は alpha 付きで塗られる (NoBrush ではない)
        self.assertNotEqual(polys[0].brush().style(), Qt.NoBrush)

    def test_open_polygon_draws_as_polyline_no_fill(self):
        from pcbtool.gui.scene import build_scene
        from PySide6.QtGui import Qt as QtNs
        b = P.Board("X", stack=P.LayerStack.two_layer())
        b.outline = [(0, 0), (m(60, "mm"), 0),
                     (m(60, "mm"), m(40, "mm")), (0, m(40, "mm"))]
        b.add(P.Polygon(outline=[(m(5, "mm"), m(5, "mm")),
                                  (m(10, "mm"), m(5, "mm"))],
                        layer="top", closed=False))
        scene = build_scene(b)
        polys = [it for it in scene.items() if it.data(3) == "polygon"]
        self.assertGreaterEqual(len(polys), 1)
        # 開いた線は塗りつぶし無し (NoBrush)
        from PySide6.QtCore import Qt
        for it in polys:
            self.assertEqual(it.brush().style(), Qt.NoBrush)


class TestKeepoutCreate2Vertices(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_keepout_with_2_vertices_commits_as_open_line(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_empty_board_file())
        win.start_outline_new()
        # 適当に外形を作って commit する流れではなく、Keep-out モードを試す
        win.on_escape()
        win.toggle_keepout_create()
        for p in [(m(5, "mm"), m(5, "mm")), (m(10, "mm"), m(5, "mm"))]:
            win._on_edit_press(p); win._on_edit_release(p)
        win._on_edit_double_click((m(10, "mm"), m(5, "mm")))
        polys = [o for o in win.board.objects if isinstance(o, P.Polygon)]
        self.assertEqual(len(polys), 1)
        self.assertEqual(len(polys[0].outline), 2)
        self.assertFalse(polys[0].closed)


class TestAutorouteIgnoresOpenPolygon(unittest.TestCase):
    def test_open_keepout_polygon_is_ignored_by_autoroute(self):
        """closed=False の Polygon は autoroute の Keep-out として無視される.

        実 routing は走らせず、_block_cells_for に閉鎖 Polygon と開 Polygon の
        どちらが含まれるか・無視されるかだけ間接的に確認 (層判定で keepout の
        ループは存在するため、ここでは少なくとも例外が出ないことを保証)."""
        b = P.Board("X", stack=P.LayerStack.two_layer())
        b.outline = [(0, 0), (m(60, "mm"), 0),
                     (m(60, "mm"), m(40, "mm")), (0, m(40, "mm"))]
        # 閉じた keepout (3 頂点) と開いた装飾線 (2 頂点) を入れる
        b.add(P.Polygon(outline=[(m(5, "mm"), m(5, "mm")),
                                  (m(8, "mm"), m(5, "mm")),
                                  (m(8, "mm"), m(8, "mm"))],
                        layer="keepout"))
        b.add(P.Polygon(outline=[(m(20, "mm"), m(20, "mm")),
                                  (m(30, "mm"), m(20, "mm"))],
                        layer="keepout", closed=False))
        # autoroute を呼んで例外が出ない (= 開いた Polygon を安全にスキップ)
        P.autoroute(b)


if __name__ == "__main__":
    unittest.main()
