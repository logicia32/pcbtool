"""Board の新フィールド (visible_grid_fine/coarse, grid_style, outline_width) と
基板プロパティダイアログの統合テスト."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pcbtool import pcb as P
from pcbtool.core import to_internal as m
from pcbtool.pcb import io


def _board_file():
    b = P.Board("BP", stack=P.LayerStack.two_layer())
    b.outline = [(0, 0), (m(60, "mm"), 0),
                 (m(60, "mm"), m(40, "mm")), (0, m(40, "mm"))]
    b.grid = m(1, "mm")
    td = tempfile.mkdtemp(); path = Path(td) / "bp.pcb.json"
    io.save(b, str(path))
    return str(path)


class TestBoardNewFields(unittest.TestCase):
    def test_defaults(self):
        b = P.Board()
        # outline_width: 10mil 既定
        self.assertEqual(b.outline_width, m(10, "mil"))
        # visible_grid_fine: 既定 OFF (0)
        self.assertEqual(b.visible_grid_fine, 0)
        # visible_grid_coarse: 100mil 既定
        self.assertEqual(b.visible_grid_coarse, m(100, "mil"))
        self.assertEqual(b.grid_style, "lines")

    def test_roundtrip_to_dict(self):
        b = P.Board()
        b.outline_width = m(15, "mil")
        b.visible_grid_fine = m(0.1, "mm")
        b.visible_grid_coarse = m(1, "mm")
        b.grid_style = "dots"
        b2 = io.from_dict(io.to_dict(b))
        self.assertEqual(b2.outline_width, m(15, "mil"))
        self.assertEqual(b2.visible_grid_fine, m(0.1, "mm"))
        self.assertEqual(b2.visible_grid_coarse, m(1, "mm"))
        self.assertEqual(b2.grid_style, "dots")

    def test_legacy_json_without_new_fields(self):
        """既存 JSON に新フィールドが無くても defaults で読める."""
        d = {
            "format": io.FORMAT, "version": io.VERSION,
            "name": "X", "unit": "mil", "grid": m(25, "mil"),
            "stack": P.LayerStack.two_layer().to_dict(),
            "outline": [], "rules": [], "net_classes": [], "objects": [],
        }
        b = io.from_dict(d)
        self.assertEqual(b.outline_width, P.Board().outline_width)
        self.assertEqual(b.visible_grid_coarse, P.Board().visible_grid_coarse)


class TestMainWindowVisibleGrid(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_set_visible_grid_updates_board_and_view(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_board_file())
        win.set_visible_grid(m(0.5, "mm"), m(5, "mm"), "dots")
        self.assertEqual(win.board.visible_grid_fine, m(0.5, "mm"))
        self.assertEqual(win.board.visible_grid_coarse, m(5, "mm"))
        self.assertEqual(win.board.grid_style, "dots")
        self.assertEqual(win.view._grid_fine_nm, m(0.5, "mm"))
        self.assertEqual(win.view._grid_coarse_nm, m(5, "mm"))
        self.assertEqual(win.view._grid_style, "dots")

    def test_vis_grid_combo_persists_in_file(self):
        from pcbtool.gui.app import MainWindow
        path = _board_file()
        win = MainWindow(path)
        win.set_visible_grid(m(0.1, "mm"), m(1, "mm"))
        b2 = io.load(path)
        self.assertEqual(b2.visible_grid_fine, m(0.1, "mm"))
        self.assertEqual(b2.visible_grid_coarse, m(1, "mm"))


class TestBoardPropsDialog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_open_props_applies_changes(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_board_file())
        # ダイアログを直接モック: OK で固定値を返す
        fake_values = {
            "outline_width": m(20, "mil"),
            "visible_grid_fine": m(0.5, "mm"),
            "visible_grid_coarse": m(5, "mm"),
            "grid_style": "dots",
        }
        class Fake:
            def __init__(self, *a, **kw): pass
            def exec(self):
                from PySide6.QtWidgets import QDialog
                return QDialog.Accepted
            def values(self): return dict(fake_values)
        with patch("pcbtool.gui.board_props.BoardPropsDialog", Fake):
            win.open_board_props()
        self.assertEqual(win.board.outline_width, m(20, "mil"))
        self.assertEqual(win.board.visible_grid_fine, m(0.5, "mm"))
        self.assertEqual(win.board.grid_style, "dots")
        self.assertEqual(win.view._grid_fine_nm, m(0.5, "mm"))

    def test_open_props_cancel_keeps_state(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_board_file())
        before = (win.board.outline_width,
                  win.board.visible_grid_fine,
                  win.board.visible_grid_coarse)
        class FakeReject:
            def __init__(self, *a, **kw): pass
            def exec(self):
                from PySide6.QtWidgets import QDialog
                return QDialog.Rejected
            def values(self): return {}
        with patch("pcbtool.gui.board_props.BoardPropsDialog", FakeReject):
            win.open_board_props()
        after = (win.board.outline_width,
                 win.board.visible_grid_fine,
                 win.board.visible_grid_coarse)
        self.assertEqual(before, after)


class TestSceneOutlineWidth(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_outline_pen_uses_board_width(self):
        from pcbtool.gui.scene import build_scene
        b = P.Board("X", stack=P.LayerStack.two_layer())
        b.outline = [(0, 0), (m(60, "mm"), 0),
                     (m(60, "mm"), m(40, "mm")), (0, m(40, "mm"))]
        b.outline_width = m(15, "mil")
        scene = build_scene(b)
        outlines = [it for it in scene.items() if it.data(0) == "_outline"]
        self.assertEqual(len(outlines), 1)
        pen = outlines[0].pen()
        # cosmetic (0 幅) ではなく、指定幅で描画されている
        self.assertFalse(pen.isCosmetic())
        self.assertEqual(int(pen.widthF()), int(m(15, "mil")))


if __name__ == "__main__":
    unittest.main()
