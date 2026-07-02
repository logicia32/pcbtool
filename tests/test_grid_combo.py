"""グリッド変更コンボ (ツールバー) のテスト."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pcbtool import pcb as P
from pcbtool.core import to_internal as m
from pcbtool.pcb import io


def _board_file(grid_nm: int = 635_000):
    b = P.Board("G", stack=P.LayerStack.two_layer())
    b.outline = [(0, 0), (m(2000), 0),
                 (m(2000), m(1500)), (0, m(1500))]
    b.grid = grid_nm
    td = tempfile.mkdtemp(); path = Path(td) / "g.pcb.json"
    io.save(b, str(path))
    return str(path)


class TestGridCombo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_combo_syncs_with_board_grid_on_open(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_board_file(grid_nm=m(0.1, "mm")))
        self.assertEqual(win._grid_combo.currentText(), "0.1 mm")

    def test_select_combo_updates_board_grid(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_board_file())
        # 「1 mm」を選択
        idx = next(i for i in range(win._grid_combo.count())
                   if win._grid_combo.itemText(i) == "1 mm")
        win._grid_combo.setCurrentIndex(idx)
        self.assertEqual(win.board.grid, m(1, "mm"))

    def test_set_grid_api_saves(self):
        path = _board_file()
        from pcbtool.gui.app import MainWindow
        win = MainWindow(path)
        win.set_grid(m(0.5, "mm"))
        # 再読込してファイル側にも反映されていること
        b = io.load(path)
        self.assertEqual(b.grid, m(0.5, "mm"))

    def test_grid_used_by_move_snap(self):
        """グリッド変更がドラッグ移動のスナップ単位に反映される."""
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_board_file(grid_nm=m(1, "mm")))
        # まず DIP-8 を 1 つ置く
        win.start_place_component("DIP-8")
        win._place_component_at((m(10, "mm"), m(10, "mm")))
        win.end_place_component()
        comp = [o for o in win.board.objects if o.KIND == "component"][0]
        win._selected_comps = [comp]
        # グリッド = 0.1mm に変更
        win.set_grid(m(0.1, "mm"))
        # 0.34mm 動かす → 0.3mm に丸まる (1mm のままなら 0mm に潰される)
        win._on_select_drag_start(comp.at)
        target = (comp.at[0] + m(0.34, "mm"), comp.at[1])
        win._on_select_drag_move(target)
        self.assertEqual(win._drag_offset, (m(0.3, "mm"), 0))


if __name__ == "__main__":
    unittest.main()
