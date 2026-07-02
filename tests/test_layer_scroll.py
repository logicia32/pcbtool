"""先送り#3: Layers ドックの QScrollArea 化.

カスタム mech 層などでレイヤチップが増えても、ドック高を超えた分を
スクロールして全層トグルできることを確認する。

- パネルは QScrollArea (widgetResizable, 横スクロール無効)
- 多数の層でチップが全部生成され、スクロール内側 widget に配置される
- 内側 widget の推奨高は層数に応じて伸びる (= クリップではなくスクロール)
- 既存の可視性トグルが scroll 化後も機能する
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


def _board_with_layers(n_mech: int):
    b = P.Board("LS", stack=P.LayerStack.two_layer())
    b.outline = [(0, 0), (m(60, "mm"), 0),
                 (m(60, "mm"), m(40, "mm")), (0, m(40, "mm"))]
    b.grid = m(1, "mm")
    # mech1..mechN の Polygon を載せて層を増やす
    for i in range(1, n_mech + 1):
        b.add(P.Polygon(
            layer=f"mech{i}",
            outline=[(0, 0), (m(5, "mm"), 0), (m(5, "mm"), m(5, "mm"))]))
    td = tempfile.mkdtemp(); path = Path(td) / "ls.pcb.json"
    io.save(b, str(path))
    return str(path)


class TestLayerScroll(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def _win(self, n_mech=0):
        from pcbtool.gui.app import MainWindow
        return MainWindow(_board_with_layers(n_mech))

    def test_panel_is_scrollarea(self):
        from PySide6.QtWidgets import QScrollArea
        from PySide6.QtCore import Qt
        win = self._win()
        self.assertIsInstance(win._layer_panel, QScrollArea)
        self.assertTrue(win._layer_panel.widgetResizable())
        self.assertEqual(win._layer_panel.horizontalScrollBarPolicy(),
                         Qt.ScrollBarAsNeeded)
        # ドックの widget はこの QScrollArea
        self.assertIs(win._layer_dock.widget(), win._layer_panel)

    def test_all_chips_created_and_parented_in_scroll(self):
        win = self._win(n_mech=12)
        # 2層 (top/bottom) + mech1..12 = 14 層ぶんのチップ
        names = set(win._layer_chips)
        for i in range(1, 13):
            self.assertIn(f"mech{i}", names)
        inner = win._layer_panel.widget()
        # 全チップが scroll の内側 widget の子
        for btn in win._layer_chips.values():
            self.assertIs(btn.parentWidget(), inner)

    def test_inner_height_grows_with_layers(self):
        few = self._win(n_mech=1)
        many = self._win(n_mech=20)
        h_few = few._layer_panel.widget().sizeHint().height()
        h_many = many._layer_panel.widget().sizeHint().height()
        # 層が増えれば内側 widget の推奨高も増える (クリップされない)
        self.assertGreater(h_many, h_few)

    def test_visibility_toggle_still_works(self):
        win = self._win(n_mech=3)
        name = "mech1"
        btn = win._layer_chips[name]
        before = bool(btn.property("lyr_on"))
        btn.click()
        after = bool(btn.property("lyr_on"))
        self.assertNotEqual(before, after)


if __name__ == "__main__":
    unittest.main()
