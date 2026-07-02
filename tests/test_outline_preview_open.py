"""Protel99SE 流ラバーバンド (closed=False + cursor) のプレビュー描画テスト."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pcbtool import pcb as P
from pcbtool.core import to_internal as m
from pcbtool.pcb import io


def _make_board():
    b = P.Board("OP", stack=P.LayerStack.two_layer())
    b.outline = [(0, 0), (m(60, "mm"), 0),
                 (m(60, "mm"), m(40, "mm")), (0, m(40, "mm"))]
    b.grid = 1
    td = tempfile.mkdtemp(); path = Path(td) / "op.pcb.json"
    io.save(b, str(path))
    return str(path)


class TestPreviewClosed(unittest.TestCase):
    """closed=True (既存外形編集): n 頂点なら n 本の辺 (= 閉じる辺含む)."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_closed_polygon_draws_all_n_edges(self):
        from pcbtool.gui.scene import (build_scene, clear_outline_edit_handles,
                                       set_outline_edit_preview)
        b = P.Board("X")
        scene = build_scene(b)
        verts = [(0, 0), (10, 0), (10, 10), (0, 10)]
        set_outline_edit_preview(scene, verts, closed=True)
        edges = [it for it in scene.items() if it.data(3) == "_edit_edge"]
        self.assertEqual(len(edges), 4)

    def test_open_polygon_skips_closing_edge(self):
        from pcbtool.gui.scene import (build_scene, set_outline_edit_preview)
        b = P.Board("X")
        scene = build_scene(b)
        verts = [(0, 0), (10, 0), (10, 10), (0, 10)]
        set_outline_edit_preview(scene, verts, closed=False)
        edges = [it for it in scene.items() if it.data(3) == "_edit_edge"]
        # 閉じる辺 (v[3]→v[0]) を描かない → 3 本
        self.assertEqual(len(edges), 3)

    def test_open_polygon_with_cursor_draws_rubberband(self):
        from pcbtool.gui.scene import (build_scene, set_outline_edit_preview)
        b = P.Board("X")
        scene = build_scene(b)
        verts = [(0, 0), (10, 0), (10, 10)]
        set_outline_edit_preview(scene, verts, closed=False, cursor=(20, 20))
        edges = [it for it in scene.items() if it.data(3) == "_edit_edge"]
        rubber = [it for it in scene.items() if it.data(3) == "_edit_rubber"]
        self.assertEqual(len(edges), 2)     # v0→v1, v1→v2
        self.assertEqual(len(rubber), 1)    # v2→cursor


class TestKeepoutNewUsesOpenPreview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_keepout_new_does_not_draw_closing_edge(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_make_board())
        win.toggle_keepout_create()
        # 3 点打つ → closed=False なので 2 本だけ確定辺 + 1 本 rubber (cursor)
        for p in [(m(5, "mm"), m(5, "mm")),
                  (m(10, "mm"), m(5, "mm")),
                  (m(10, "mm"), m(10, "mm"))]:
            win._on_edit_press(p); win._on_edit_release(p)
        # カーソル位置を 1 つ与えて refresh
        win._cursor_nm = (m(15, "mm"), m(15, "mm"))
        win._refresh_edit_handles()
        scene = win.view.scene()
        edges = [it for it in scene.items() if it.data(3) == "_edit_edge"]
        rubber = [it for it in scene.items() if it.data(3) == "_edit_rubber"]
        # v0→v1, v1→v2 の 2 本 (closed なら 3 本になる)
        self.assertEqual(len(edges), 2)
        # rubber は v2 → cursor
        self.assertEqual(len(rubber), 1)
        win.on_escape()

    def test_outline_edit_keeps_closed_preview(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_make_board())
        win.toggle_outline_edit()
        win._refresh_edit_handles()
        scene = win.view.scene()
        edges = [it for it in scene.items() if it.data(3) == "_edit_edge"]
        # 4 頂点の外形 → 閉じた多角形なので 4 辺
        self.assertEqual(len(edges), 4)
        win.on_escape()


if __name__ == "__main__":
    unittest.main()
