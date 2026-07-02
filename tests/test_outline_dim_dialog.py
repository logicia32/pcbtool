"""外形編集中の左ダブルクリック → 寸法ダイアログ統合のテスト.

ダイアログ自体は EdgeDimDialog (Qt) なので、ダイアログを開く API は呼ばずに
内部の _on_edit_double_click が辺を特定 → 頂点リストを更新できることを、
ダイアログを開かず直接エミュレートして検証する。
"""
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


def _make_board():
    b = P.Board("E", stack=P.LayerStack.two_layer())
    b.outline = [(0, 0), (m(60, "mm"), 0),
                 (m(60, "mm"), m(40, "mm")), (0, m(40, "mm"))]
    b.grid = m(1, "mm")
    td = tempfile.mkdtemp(); path = Path(td) / "e.pcb.json"
    io.save(b, str(path))
    return str(path)


class TestBackgroundGrid(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_view_receives_visible_grid_on_open(self):
        """Snap (board.grid) は view に送らない。表示用の fine/coarse のみ."""
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_make_board())
        # _make_board は visible_grid_fine/coarse を既定 (fine=0, coarse=100mil) のまま
        self.assertEqual(win.view._grid_fine_nm, 0)
        self.assertGreater(win.view._grid_coarse_nm, 0)

    def test_set_visible_grid_propagates(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_make_board())
        win.set_visible_grid(m(0.5, "mm"), m(5, "mm"))
        self.assertEqual(win.view._grid_fine_nm, m(0.5, "mm"))
        self.assertEqual(win.view._grid_coarse_nm, m(5, "mm"))

    def test_zero_disables_grid(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_make_board())
        win.set_visible_grid(0, 0)
        self.assertEqual(win.view._grid_fine_nm, 0)
        self.assertEqual(win.view._grid_coarse_nm, 0)

    def test_set_grid_does_not_touch_visible(self):
        """Snap グリッド変更で表示グリッドは変わらない (独立)."""
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_make_board())
        before = (win.view._grid_fine_nm, win.view._grid_coarse_nm)
        win.set_grid(m(0.5, "mm"))
        self.assertEqual(
            (win.view._grid_fine_nm, win.view._grid_coarse_nm), before)


class TestEditSnapFollowsBoardGrid(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_outline_edit_uses_board_grid(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_make_board())
        win.toggle_outline_edit()
        self.assertEqual(win._poly_editor.grid_nm, m(1, "mm"))
        win.on_escape()

    def test_grid_combo_changes_active_editor_snap(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_make_board())
        win.toggle_outline_edit()
        win.set_grid(m(0.1, "mm"))
        self.assertEqual(win._poly_editor.grid_nm, m(0.1, "mm"))
        win.on_escape()


class TestDoubleClickDimensionDialog(unittest.TestCase):
    """外形編集中、辺の近くで _on_edit_double_click を呼ぶと頂点が更新される."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def _open_in_edit(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_make_board())
        win.toggle_outline_edit()
        return win

    def _patch_dialog(self, new_p1, new_p2, accepted=True):
        """EdgeDimDialog を本物の代わりに固定値を返すスタブにする."""
        class FakeDialog:
            def __init__(self, *a, **kw): pass
            def exec(self_inner):
                from PySide6.QtWidgets import QDialog
                return QDialog.Accepted if accepted else QDialog.Rejected
            def values(self_inner):
                return new_p1, new_p2
        return patch("pcbtool.gui.edge_dim_dialog.EdgeDimDialog", FakeDialog)

    def test_double_click_updates_edge_endpoints(self):
        win = self._open_in_edit()
        # 外形の左辺 (v[3]=(0,40mm) → v[0]=(0,0)) 付近をダブルクリック
        verts_before = list(win._poly_editor.vertices)
        with self._patch_dialog((0, m(40, "mm")), (0, m(50, "mm"))):
            # クリック地点: 左辺の中央近傍
            win._on_edit_double_click((m(0.5, "mm"), m(20, "mm")))
        verts_after = list(win._poly_editor.vertices)
        # 何かが変わったこと (左辺は v[3]→v[0] = index 3)
        self.assertNotEqual(verts_before, verts_after)
        # 上下端点が指定値に更新されている
        self.assertIn((0, m(40, "mm")), verts_after)
        self.assertIn((0, m(50, "mm")), verts_after)
        win.on_escape()

    def test_double_click_rejection_keeps_outline(self):
        win = self._open_in_edit()
        v0 = list(win._poly_editor.vertices)
        with self._patch_dialog((9, 9), (9, 9), accepted=False):
            win._on_edit_double_click((m(0.5, "mm"), m(20, "mm")))
        self.assertEqual(list(win._poly_editor.vertices), v0)
        win.on_escape()

    def test_double_click_far_from_any_edge_noop(self):
        win = self._open_in_edit()
        v0 = list(win._poly_editor.vertices)
        # 基板の遠く外 (どの辺からも 2mm 以上)
        with self._patch_dialog((1, 1), (2, 2)):
            win._on_edit_double_click((m(500, "mm"), m(500, "mm")))
        self.assertEqual(list(win._poly_editor.vertices), v0)
        win.on_escape()

    def test_double_click_in_non_edit_mode_noop(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_make_board())
        # 編集モードに入っていない
        self.assertIsNone(win._poly_editor)
        with self._patch_dialog((0, 0), (0, 0)):
            win._on_edit_double_click((m(0.5, "mm"), m(20, "mm")))
        # クラッシュしないこと、状態が変わらないこと
        self.assertIsNone(win._poly_editor)


if __name__ == "__main__":
    unittest.main()
