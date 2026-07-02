"""外形を一から作成するモード (Protel99SE Place>Track 風) のテスト."""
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
    b.outline = []                       # 外形なしで開始
    b.grid = 1
    td = tempfile.mkdtemp(); path = Path(td) / "e.pcb.json"
    io.save(b, str(path))
    return str(path)


def _with_outline_file():
    b = P.Board("E", stack=P.LayerStack.two_layer())
    b.outline = [(0, 0), (m(60, "mm"), 0),
                 (m(60, "mm"), m(40, "mm")), (0, m(40, "mm"))]
    b.grid = 1
    td = tempfile.mkdtemp(); path = Path(td) / "e.pcb.json"
    io.save(b, str(path))
    return str(path)


class TestOutlineNewAdapter(unittest.TestCase):
    def test_new_adapter_starts_empty_even_when_board_has_outline(self):
        from pcbtool.gui.editors import NewOutlineAdapter
        b = P.Board()
        b.outline = [(1, 2), (3, 4), (5, 6)]
        a = NewOutlineAdapter(b)
        self.assertEqual(a.get(), [])

    def test_commit_writes_to_board(self):
        from pcbtool.gui.editors import NewOutlineAdapter
        b = P.Board()
        a = NewOutlineAdapter(b)
        a.set([(10, 20), (30, 40), (50, 60)])
        self.assertEqual(b.outline, [(10, 20), (30, 40), (50, 60)])


class TestEmptyBoardAutoEntersNewMode(unittest.TestCase):
    """外形が空の状態で O キー → 新規作成モードへ自動遷移."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_O_on_empty_board_enters_outline_new(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_empty_board_file())
        win.toggle_outline_edit()
        self.assertEqual(win._edit_kind, "outline_new")
        win.on_escape()

    def test_O_on_existing_board_enters_outline_edit(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_with_outline_file())
        win.toggle_outline_edit()
        self.assertEqual(win._edit_kind, "outline")
        win.on_escape()

    def test_shift_O_always_enters_new_mode(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_with_outline_file())
        win.start_outline_new()
        self.assertEqual(win._edit_kind, "outline_new")
        win.on_escape()


class TestOutlineNewFlow(unittest.TestCase):
    """Protel 風: クリック → 頂点追加、Enter → 確定、Esc → 取消."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_clicks_add_vertices_in_order(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_empty_board_file())
        win.start_outline_new()
        for p in [(0, 0), (m(30, "mm"), 0),
                  (m(30, "mm"), m(20, "mm")), (0, m(20, "mm"))]:
            win._on_edit_press(p); win._on_edit_release(p)
        self.assertEqual(len(win._poly_editor.vertices), 4)
        win.on_escape()

    def test_commit_writes_board_outline(self):
        from pcbtool.gui.app import MainWindow
        path = _empty_board_file()
        win = MainWindow(path)
        win.start_outline_new()
        verts = [(0, 0), (m(30, "mm"), 0),
                 (m(30, "mm"), m(20, "mm")), (0, m(20, "mm"))]
        for p in verts:
            win._on_edit_press(p); win._on_edit_release(p)
        win._on_enter()
        self.assertEqual(win.board.outline, verts)
        # ファイルにも保存される
        b2 = io.load(path)
        self.assertEqual(b2.outline, verts)

    def test_cancel_keeps_existing_outline(self):
        """既存外形のある board で Shift+O → Esc しても元の外形が残る."""
        from pcbtool.gui.app import MainWindow
        path = _with_outline_file()
        win = MainWindow(path)
        original = list(win.board.outline)
        win.start_outline_new()
        # 適当に頂点を打つ
        for p in [(m(5, "mm"), m(5, "mm")),
                  (m(10, "mm"), m(5, "mm"))]:
            win._on_edit_press(p); win._on_edit_release(p)
        win.on_escape()
        # 元の外形が温存
        self.assertEqual(win.board.outline, original)

    def test_double_click_commits_outline_new(self):
        """outline_new 中の左ダブルクリックで確定 (Enter と等価)."""
        from pcbtool.gui.app import MainWindow
        path = _empty_board_file()
        win = MainWindow(path)
        win.start_outline_new()
        verts = [(0, 0), (m(30, "mm"), 0),
                 (m(30, "mm"), m(20, "mm")), (0, m(20, "mm"))]
        for p in verts:
            win._on_edit_press(p); win._on_edit_release(p)
        win._on_edit_double_click((0, m(20, "mm")))
        self.assertEqual(win.board.outline, verts)
        self.assertIsNone(win._poly_editor)        # 編集モード終了

    def test_double_click_commits_keepout_new(self):
        from pcbtool.gui.app import MainWindow
        from pcbtool.pcb.objects import Polygon
        path = _empty_board_file()
        win = MainWindow(path)
        win.toggle_keepout_create()
        for p in [(m(5, "mm"), m(5, "mm")),
                  (m(10, "mm"), m(5, "mm")),
                  (m(10, "mm"), m(10, "mm"))]:
            win._on_edit_press(p); win._on_edit_release(p)
        win._on_edit_double_click((m(10, "mm"), m(10, "mm")))
        polys = [o for o in win.board.objects if isinstance(o, Polygon)]
        self.assertEqual(len(polys), 1)
        self.assertIsNone(win._poly_editor)

    def test_two_vertices_commits_as_open_line(self):
        """MIN_VERTICES=2: 2 頂点で外形 commit が成立 (開いた線として扱う)."""
        from pcbtool.gui.app import MainWindow
        path = _empty_board_file()
        win = MainWindow(path)
        win.start_outline_new()
        verts = [(0, 0), (m(10, "mm"), 0)]
        for p in verts:
            win._on_edit_press(p); win._on_edit_release(p)
        win._on_enter()
        self.assertEqual(win.board.outline, verts)

    def test_one_vertex_discarded(self):
        from pcbtool.gui.app import MainWindow
        path = _empty_board_file()
        win = MainWindow(path)
        win.start_outline_new()
        win._on_edit_press((0, 0)); win._on_edit_release((0, 0))
        win._on_enter()
        self.assertEqual(win.board.outline, [])

    def test_preview_is_open_polygon_during_new(self):
        """outline_new は閉じる辺を描かない (keepout_new 同様)."""
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_empty_board_file())
        win.start_outline_new()
        for p in [(0, 0), (m(30, "mm"), 0),
                  (m(30, "mm"), m(20, "mm"))]:
            win._on_edit_press(p); win._on_edit_release(p)
        win._cursor_nm = (m(40, "mm"), m(40, "mm"))
        win._refresh_edit_handles()
        scene = win.view.scene()
        edges = [it for it in scene.items() if it.data(3) == "_edit_edge"]
        rubber = [it for it in scene.items() if it.data(3) == "_edit_rubber"]
        # 3 頂点 closed=False なら 2 辺 + 1 ラバー
        self.assertEqual(len(edges), 2)
        self.assertEqual(len(rubber), 1)
        win.on_escape()


if __name__ == "__main__":
    unittest.main()
