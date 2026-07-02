"""部品の複数選択 (Shift+左クリック) とドラッグ移動のテスト.

Protel99SE 流儀: Shift+左クリックで黄色 (選択) トグル、左ドラッグで選択中部品を
まとめて board.grid 単位で移動。Esc で選択解除。"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pcbtool import pcb as P
from pcbtool.core import to_internal as m
from pcbtool.pcb import io


def _make_board_with_two_comps():
    """U1 (DIP-8) と R1 (R0805) が置かれた基板を一時ファイルに作る."""
    b = P.Board("S", stack=P.LayerStack.two_layer())
    b.outline = [(0, 0), (m(60, "mm"), 0),
                 (m(60, "mm"), m(40, "mm")), (0, m(40, "mm"))]
    b.grid = m(1, "mm")  # 1mm スナップにしておく (テストの分かりやすさのため)
    td = tempfile.mkdtemp(); path = Path(td) / "s.pcb.json"
    io.save(b, str(path))
    return str(path)


def _open(path):
    """MainWindow を開いて、U1 / R1 を配置して返す."""
    from pcbtool.gui.app import MainWindow
    win = MainWindow(path)
    # 部品配置モードを使って 2 部品を置く
    win.start_place_component("DIP-8")
    win._place_component_at((m(20, "mm"), m(20, "mm")))
    win.end_place_component()
    win.start_place_component("R0805")
    win._place_component_at((m(30, "mm"), m(20, "mm")))
    win.end_place_component()
    comps = [o for o in win.board.objects if o.KIND == "component"]
    assert len(comps) == 2, comps
    return win, comps[0], comps[1]


class TestShiftPickSelectsComponent(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_shift_pick_toggles_selection(self):
        path = _make_board_with_two_comps()
        win, u1, r1 = _open(path)
        # 当たり判定は bbox なので it は None でも OK (xy だけで判定)
        win._on_shift_pick(None, u1.at)
        self.assertIn(u1, win._selected_comps)
        win._on_shift_pick(None, u1.at)
        self.assertNotIn(u1, win._selected_comps)

    def test_shift_pick_inside_bbox_but_not_on_pad(self):
        """部品の bbox 内 (パッドでない隙間) でも選択できる."""
        path = _make_board_with_two_comps()
        win, u1, r1 = _open(path)
        # u1 (DIP-8) の at は (20mm, 20mm)。中心点はパッドの隙間 (DIP-8 はピンが
        # 左右に並ぶので中央は空白)。
        x0, y0, x1, y1 = win._comp_bbox(u1)
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        win._on_shift_pick(None, (cx, cy))
        self.assertIn(u1, win._selected_comps)

    def test_shift_pick_outside_bbox_noop(self):
        path = _make_board_with_two_comps()
        win, u1, r1 = _open(path)
        # 基板原点付近 → どの部品の bbox にも入らない
        win._on_shift_pick(None, (0, 0))
        self.assertEqual(win._selected_comps, [])

    def test_shift_pick_multi_select(self):
        path = _make_board_with_two_comps()
        win, u1, r1 = _open(path)
        # bbox 中央で順に shift+click
        for target in (u1, r1):
            x0, y0, x1, y1 = win._comp_bbox(target)
            win._on_shift_pick(None, ((x0 + x1) // 2, (y0 + y1) // 2))
        self.assertEqual(len(win._selected_comps), 2)
        self.assertIs(win._selected_comps[0], u1)
        self.assertIs(win._selected_comps[1], r1)

    def test_escape_clears_selection(self):
        path = _make_board_with_two_comps()
        win, u1, r1 = _open(path)
        win._selected_comps = [u1, r1]
        win._refresh_selection_visuals()
        win.on_escape()
        self.assertEqual(win._selected_comps, [])


class TestSelectionTint(unittest.TestCase):
    """選択した部品を構成する pad/silk アイテム自体が黄色に塗り替わる
    (旧版の "黄色矩形枠" ではない)."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def _items_of(self, scene, comp):
        # _K_COMPONENT = 6 (scene.py 内の定数だが Qt の data(6) で読める)
        return [it for it in scene.items() if it.data(6) is comp]

    def _tinted(self, items):
        """黄色 (ffcc00) で塗られているアイテム数."""
        from PySide6.QtGui import QColor
        Y = QColor("#ffcc00")
        n = 0
        for it in items:
            ok = False
            if hasattr(it, "pen"):
                try:
                    if it.pen().color() == Y: ok = True
                except Exception: pass
            if not ok and hasattr(it, "brush"):
                try:
                    if it.brush().color() == Y: ok = True
                except Exception: pass
            if ok: n += 1
        return n

    def test_component_items_tinted_yellow_when_selected(self):
        path = _make_board_with_two_comps()
        win, u1, r1 = _open(path)
        scene = win.view.scene()
        u1_items = self._items_of(scene, u1)
        self.assertGreater(len(u1_items), 0)
        win._selected_comps = [u1]
        win._refresh_selection_visuals()
        # u1 のアイテムの大半が黄色に
        self.assertGreater(self._tinted(u1_items), 0)
        # r1 は塗られていない
        r1_items = self._items_of(scene, r1)
        self.assertEqual(self._tinted(r1_items), 0)

    def test_clear_restores_original_colors(self):
        path = _make_board_with_two_comps()
        win, u1, r1 = _open(path)
        scene = win.view.scene()
        u1_items = self._items_of(scene, u1)
        before_pens = [(it.pen().color().name() if hasattr(it, "pen") else None)
                       for it in u1_items]
        win._selected_comps = [u1]
        win._refresh_selection_visuals()
        win.clear_selection()
        after_pens = [(it.pen().color().name() if hasattr(it, "pen") else None)
                      for it in u1_items]
        self.assertEqual(before_pens, after_pens)

    def test_offset_translates_items(self):
        path = _make_board_with_two_comps()
        win, u1, r1 = _open(path)
        scene = win.view.scene()
        u1_items = self._items_of(scene, u1)
        # 1つ pad を選んで位置を覚える
        pad_item = next(it for it in u1_items if it.data(3) == "pad")
        pos_before = (pad_item.pos().x(), pad_item.pos().y())
        win._selected_comps = [u1]
        win._drag_offset = (m(2, "mm"), m(1, "mm"))    # 板座標
        win._refresh_selection_visuals()
        # Y は反転して scene 座標になる
        pos_after = (pad_item.pos().x(), pad_item.pos().y())
        self.assertEqual(pos_after[0] - pos_before[0], float(m(2, "mm")))
        self.assertEqual(pos_after[1] - pos_before[1], -float(m(1, "mm")))


class TestDragMoveSelectedComponents(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_drag_moves_selected_by_snapped_delta(self):
        path = _make_board_with_two_comps()
        win, u1, r1 = _open(path)
        win._selected_comps = [u1, r1]
        u1_at0, r1_at0 = u1.at, r1.at

        # ドラッグ開始点 = u1 中心
        win._on_select_drag_start(u1.at)
        # +3.4mm / +2.7mm 動かす → board.grid (1mm) に丸まって +3mm / +3mm
        target = (u1.at[0] + m(3.4, "mm"), u1.at[1] + m(2.7, "mm"))
        win._on_select_drag_move(target)
        expected = (m(3, "mm"), m(3, "mm"))
        self.assertEqual(win._drag_offset, expected)
        # 確定前は at は変わらない
        self.assertEqual(u1.at, u1_at0)
        self.assertEqual(r1.at, r1_at0)
        # 確定 → at が dx, dy だけ変わる
        win._on_select_drag_finish(target)
        comps = [o for o in win.board.objects if o.KIND == "component"]
        # board は save→ファイル経由ではない (suppress_reload で同 board オブジェクト)
        new_u1 = next(c for c in comps if c.designator == u1.designator)
        new_r1 = next(c for c in comps if c.designator == r1.designator)
        self.assertEqual(new_u1.at,
                         (u1_at0[0] + expected[0], u1_at0[1] + expected[1]))
        self.assertEqual(new_r1.at,
                         (r1_at0[0] + expected[0], r1_at0[1] + expected[1]))

    def test_drag_with_zero_delta_does_not_save(self):
        path = _make_board_with_two_comps()
        win, u1, r1 = _open(path)
        win._selected_comps = [u1]
        at0 = u1.at
        win._on_select_drag_start(u1.at)
        win._on_select_drag_move(u1.at)               # 動かない
        win._on_select_drag_finish(u1.at)
        self.assertEqual(u1.at, at0)

    def test_is_selected_comp_item_gates_drag(self):
        """View からのコールバック: 選択中部品の bbox 内の位置だけ True."""
        path = _make_board_with_two_comps()
        win, u1, r1 = _open(path)
        u1_inside = u1.at
        r1_inside = r1.at
        outside = (0, 0)
        # 選択なし → 全部 False
        self.assertFalse(win._is_selected_comp_item(None, u1_inside))
        # u1 のみ選択
        win._selected_comps = [u1]
        self.assertTrue(win._is_selected_comp_item(None, u1_inside))
        self.assertFalse(win._is_selected_comp_item(None, r1_inside))
        self.assertFalse(win._is_selected_comp_item(None, outside))
        # xy=None は旧シグネチャ呼び出し: False
        self.assertFalse(win._is_selected_comp_item(None, None))

    def test_drag_blocked_during_outline_edit(self):
        path = _make_board_with_two_comps()
        win, u1, r1 = _open(path)
        win._selected_comps = [u1]
        win.toggle_outline_edit()
        self.assertFalse(win._is_selected_comp_item(None, u1.at))
        win.on_escape()


class TestSnapping(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_snap_to_grid_rounds_to_nearest(self):
        path = _make_board_with_two_comps()
        win, *_ = _open(path)
        # 1mm = 1_000_000 nm
        win.board.grid = 1_000_000
        self.assertEqual(win._snap_to_grid(1_400_000, 600_000),
                         (1_000_000, 1_000_000))
        self.assertEqual(win._snap_to_grid(-2_500_000, 0),
                         (-2_000_000, 0))  # banker's rounding on .5

    def test_zero_grid_treated_as_one(self):
        path = _make_board_with_two_comps()
        win, *_ = _open(path)
        win.board.grid = 0
        self.assertEqual(win._snap_to_grid(123, 456), (123, 456))


if __name__ == "__main__":
    unittest.main()
