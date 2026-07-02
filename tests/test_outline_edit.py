"""基板外形編集モード (Phase 1) のテスト。

Qt 非依存の状態遷移は test_polygon_editor.py でカバー済み。ここでは MainWindow
の入退室/確定/取消が Board.outline と io.save に正しく連動することを
offscreen で確認する。"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pcbtool import pcb as P
from pcbtool.core import to_internal as m
from pcbtool.pcb import io


def _make_board_file(outline=None):
    b = P.Board("B", stack=P.LayerStack.two_layer())
    b.outline = outline or [(0, 0), (m(2000), 0),
                            (m(2000), m(1500)), (0, m(1500))]
    # 旧テストは 100k/200k などの細かい座標を直書きしていたので、
    # 編集スナップが 0.1mm 単位 (旧固定値) になるようにしておく。
    # 現実装は board.grid を見るので、明示的に小さい値を設定する。
    b.grid = 1
    td = tempfile.mkdtemp()
    path = Path(td) / "test.pcb.json"
    io.save(b, str(path))
    return str(path)


class TestOutlineEditMode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def _open(self, path):
        from pcbtool.gui.app import MainWindow
        return MainWindow(path)

    def test_enter_draws_handles_and_exit_clears(self):
        path = _make_board_file()
        win = self._open(path)
        win.toggle_outline_edit()
        scene = win.view.scene()
        handles = [it for it in scene.items() if it.data(0) == "_edit_handle"]
        # 4 頂点 + 各辺中点に "+" (2本) → 12 アイテム以上 (鎖線も含む)
        self.assertGreaterEqual(len(handles), 4)
        self.assertIsNotNone(win._poly_editor)
        self.assertTrue(win.view._edit_mode)

        win.cancel_outline_edit()
        self.assertIsNone(win._poly_editor)
        self.assertFalse(win.view._edit_mode)
        self.assertEqual(
            [it for it in scene.items() if it.data(0) == "_edit_handle"], [])

    def test_drag_vertex_and_commit_writes_outline(self):
        original = [(0, 0), (m(2000), 0),
                    (m(2000), m(1500)), (0, m(1500))]
        path = _make_board_file(original)
        win = self._open(path)
        win.toggle_outline_edit()
        # 頂点 0 を (100000, 200000) にドラッグ
        win._on_edit_press((0, 0))
        win._on_edit_move((100_000, 200_000))
        win._on_edit_release((100_000, 200_000))
        win.commit_outline_edit()
        # Board と保存ファイル両方が更新されている
        self.assertEqual(win.board.outline[0], (100_000, 200_000))
        b2 = io.load(path)
        self.assertEqual(b2.outline[0], (100_000, 200_000))
        # 残りの頂点は不変
        self.assertEqual(win.board.outline[1:], original[1:])

    def test_cancel_does_not_write(self):
        original = [(0, 0), (m(2000), 0),
                    (m(2000), m(1500)), (0, m(1500))]
        path = _make_board_file(original)
        win = self._open(path)
        win.toggle_outline_edit()
        win._on_edit_press((0, 0))
        win._on_edit_move((9_999_999, 9_999_999))
        win._on_edit_release((9_999_999, 9_999_999))
        win.cancel_outline_edit()
        # Board の outline は元のまま
        self.assertEqual(win.board.outline, original)
        # ファイルも同じ
        b2 = io.load(path)
        self.assertEqual(b2.outline, original)

    def test_insert_via_edge_midpoint(self):
        # 辺 0 (上辺) の中点付近をクリックして頂点を増やす
        original = [(0, 0), (m(2000), 0),
                    (m(2000), m(1500)), (0, m(1500))]
        path = _make_board_file(original)
        win = self._open(path)
        win.toggle_outline_edit()
        n_before = len(win._poly_editor.vertices)
        # 辺 0 の中点 (1000000, 0) 直近をクリック
        win._on_edit_press((m(1000), 0))
        win._on_edit_release((m(1000), 0))
        n_after = len(win._poly_editor.vertices)
        self.assertEqual(n_after, n_before + 1)
        win.commit_outline_edit()
        self.assertEqual(len(win.board.outline), n_before + 1)

    def test_reload_cancels_outline_edit(self):
        path = _make_board_file()
        win = self._open(path)
        win.toggle_outline_edit()
        self.assertIsNotNone(win._poly_editor)
        win.reload()
        self.assertIsNone(win._poly_editor)
        self.assertFalse(win.view._edit_mode)

    def test_autoroute_blocked_during_outline_edit(self):
        path = _make_board_file()
        win = self._open(path)
        win.toggle_outline_edit()
        # autoroute は呼んでも何もしない (statusBar に「外形編集中は…不可」)
        before = win.board.outline[:]
        win.do_autoroute()
        # 編集モードは抜けていない、Board は変わっていない
        self.assertIsNotNone(win._poly_editor)
        self.assertEqual(win.board.outline, before)


if __name__ == "__main__":
    unittest.main()
