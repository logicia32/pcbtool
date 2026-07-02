"""Step 5: Side サブトグル + F flip のテスト.

- _on_side_click が COMPONENT/KEEPOUT モードで状態を切替える
- _sync_mode_tabs がサブトグルの可視性 + active 状態を更新する
- F (flip_place_template) が配置中は _comp_side を、配置外+選択中は
  対象部品の side を反転する
- 選択は flip 後も保持される (drag_finish と同じパターン)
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


def _board():
    b = P.Board("S5", stack=P.LayerStack.two_layer())
    b.outline = [(0, 0), (m(60, "mm"), 0),
                 (m(60, "mm"), m(40, "mm")), (0, m(40, "mm"))]
    b.grid = m(1, "mm")
    td = tempfile.mkdtemp(); path = Path(td) / "s5.pcb.json"
    io.save(b, str(path))
    return str(path)


class TestSideSubToggleVisibility(unittest.TestCase):
    """SELECT/OUTLINE 等では T/B 非表示、COMPONENT/KEEPOUT で表示."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_hidden_in_select_mode(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_board())
        # 初期は SELECT
        self.assertEqual(win._current_mode(), "SELECT")
        for b in win._side_buttons.values():
            self.assertFalse(b.isVisible())

    def test_visible_in_component_mode(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_board())
        win.show()                                  # 可視性チェックには show が必要
        win.start_place_component("DIP-8")
        win._sync_mode_tabs()
        self.assertEqual(win._current_mode(), "COMPONENT")
        self.assertTrue(win._side_buttons["top"].isVisible())
        self.assertTrue(win._side_buttons["bottom"].isVisible())

    def test_visible_in_keepout_mode(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_board())
        win.show()
        win.toggle_keepout_create()
        win._sync_mode_tabs()
        self.assertEqual(win._current_mode(), "KEEPOUT")
        self.assertTrue(win._side_buttons["top"].isVisible())
        self.assertTrue(win._side_buttons["bottom"].isVisible())


class TestSideSubToggleState(unittest.TestCase):
    """active 状態が _comp_side / _edit_layer に追随."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_component_top_active(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_board())
        win.start_place_component("DIP-8")
        win._sync_mode_tabs()
        self.assertTrue(bool(win._side_buttons["top"].property("active")))
        self.assertFalse(bool(win._side_buttons["bottom"].property("active")))

    def test_on_side_click_component(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_board())
        win.start_place_component("DIP-8")
        win._on_side_click("bottom")
        self.assertEqual(win._comp_side, "bottom")
        self.assertTrue(bool(win._side_buttons["bottom"].property("active")))
        self.assertFalse(bool(win._side_buttons["top"].property("active")))
        win._on_side_click("top")
        self.assertEqual(win._comp_side, "top")
        self.assertTrue(bool(win._side_buttons["top"].property("active")))

    def test_on_side_click_keepout(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_board())
        win.toggle_keepout_create()
        # 初期 _edit_layer は "keepout" (両方 inactive)
        win._sync_mode_tabs()
        self.assertFalse(bool(win._side_buttons["top"].property("active")))
        self.assertFalse(bool(win._side_buttons["bottom"].property("active")))
        win._on_side_click("top")
        self.assertEqual(win._edit_layer, "top_keepout")
        self.assertTrue(bool(win._side_buttons["top"].property("active")))
        # 編集中の Polygon の層も追従
        self.assertEqual(win._edit_target.layer, "top_keepout")
        win._on_side_click("bottom")
        self.assertEqual(win._edit_layer, "bottom_keepout")
        self.assertEqual(win._edit_target.layer, "bottom_keepout")

    def test_on_side_click_select_is_noop(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_board())
        before = win._comp_side
        win._on_side_click("bottom")                # SELECT 中
        self.assertEqual(win._comp_side, before)    # 変化なし


class TestFlipPlaceTemplate(unittest.TestCase):
    """配置中の F は _comp_side を反転."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_flip_during_placement(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_board())
        win.start_place_component("DIP-8")
        self.assertEqual(win._comp_side, "top")
        win.flip_place_template()
        self.assertEqual(win._comp_side, "bottom")
        win.flip_place_template()
        self.assertEqual(win._comp_side, "top")


class TestFlipSelectedComponents(unittest.TestCase):
    """配置外 + 選択中 → 選択部品を flip."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def _place_two(self, win):
        win.start_place_component("DIP-8")
        win._place_component_at((m(15, "mm"), m(20, "mm")))
        win.end_place_component()
        win.start_place_component("R0805")
        win._place_component_at((m(30, "mm"), m(20, "mm")))
        win.end_place_component()
        return [o for o in win.board.objects if o.KIND == "component"]

    def test_flip_selected_one(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_board())
        c1, c2 = self._place_two(win)
        self.assertEqual(c1.side, "top")
        win._selected_comps = [c1]
        win.flip_place_template()                   # 配置外 → _flip_selected
        self.assertEqual(c1.side, "bottom")
        self.assertEqual(c2.side, "top")            # 非選択は不変
        # 選択は保持
        self.assertEqual(win._selected_comps, [c1])

    def test_flip_selected_multiple(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_board())
        c1, c2 = self._place_two(win)
        win._selected_comps = [c1, c2]
        win.flip_place_template()
        self.assertEqual(c1.side, "bottom")
        self.assertEqual(c2.side, "bottom")

    def test_flip_no_selection_is_noop(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_board())
        c1, c2 = self._place_two(win)
        win._selected_comps = []
        before = (c1.side, c2.side)
        win.flip_place_template()
        self.assertEqual((c1.side, c2.side), before)

    def test_flip_persists_to_disk(self):
        """save 経由でディスクに反映: reload 後も bottom のまま."""
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_board())
        c1, _c2 = self._place_two(win)
        win._selected_comps = [c1]
        win.flip_place_template()
        # path から再読込
        board2 = io.load(win.path)
        comps = [o for o in board2.objects if o.KIND == "component"]
        self.assertEqual(comps[0].side, "bottom")


if __name__ == "__main__":
    unittest.main()
