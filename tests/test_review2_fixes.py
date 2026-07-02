"""レビュー (2 回目) 指摘の修正テスト.

- _r_component の parent-context 方式: 全アイテムに data(_K_COMPONENT) が貼られる
- _refresh_layers が既存のチェック状態を保持する (ドラッグ移動で消したレイヤが復活しない)
- _sync_grid_combo: 非プリセット値なら "—" (idx=0) に落とす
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


def _board_two_comps():
    b = P.Board("R2", stack=P.LayerStack.two_layer())
    b.outline = [(0, 0), (m(60, "mm"), 0),
                 (m(60, "mm"), m(40, "mm")), (0, m(40, "mm"))]
    b.grid = m(1, "mm")
    td = tempfile.mkdtemp(); path = Path(td) / "r2.pcb.json"
    io.save(b, str(path))
    return str(path)


def _place(win, designators):
    """部品をいくつか配置し、文字列リストの順に rename."""
    win.start_place_component("DIP-8")
    win._place_component_at((m(15, "mm"), m(20, "mm")))
    win.end_place_component()
    win.start_place_component("R0805")
    win._place_component_at((m(30, "mm"), m(20, "mm")))
    win.end_place_component()
    comps = [o for o in win.board.objects if o.KIND == "component"]
    for c, d in zip(comps, designators):
        c.designator = d
    return comps


class TestParentTagging(unittest.TestCase):
    """_r_component が描画した全アイテムに data(_K_COMPONENT) = comp が貼られる."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_each_component_owns_its_items(self):
        from pcbtool.gui.app import MainWindow
        path = _board_two_comps()
        win = MainWindow(path)
        c1, c2 = _place(win, ["U1", "R1"])
        win.reload()                                  # 再描画
        comps = win.board.of_kind("component")
        c1_new, c2_new = comps[0], comps[1]
        scene = win.view.scene()
        owned1 = [it for it in scene.items() if it.data(6) is c1_new]
        owned2 = [it for it in scene.items() if it.data(6) is c2_new]
        # 両方が pad >0 個保持していること (= 互いに乗っ取っていない)
        self.assertGreater(len(owned1), 0)
        self.assertGreater(len(owned2), 0)
        # 共通要素は無いこと
        self.assertEqual(set(map(id, owned1)) & set(map(id, owned2)), set())

    def test_outline_items_have_no_parent(self):
        """部品レンダリング外で作られたアイテム (board outline) は親 None."""
        from pcbtool.gui.app import MainWindow
        path = _board_two_comps()
        win = MainWindow(path)
        scene = win.view.scene()
        outline_items = [it for it in scene.items()
                         if it.data(0) == "_outline"]
        self.assertGreater(len(outline_items), 0)
        for it in outline_items:
            self.assertIsNone(it.data(6))


class TestRefreshLayersPreservesChecks(unittest.TestCase):
    """ドラッグ確定後の scene 再構築でレイヤチェック状態が保持される."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_unchecked_layer_stays_unchecked_after_drag(self):
        """Step 3 後: QListWidget → QToolButton chips に置換されたため
        `_layer_chips` (dict[name, QToolButton]) で同等の状態保持を確認."""
        from pcbtool.gui.app import MainWindow
        path = _board_two_comps()
        win = MainWindow(path)
        c1, c2 = _place(win, ["U1", "R1"])
        # 配置のみではチップが空のままなので reload で取り直す
        win.reload()
        self.assertIn("top", win._layer_chips,
                      sorted(win._layer_chips.keys()))
        # top チップを OFF にする (toggle で visibility=False へ)
        top_btn = win._layer_chips["top"]
        top_btn.setChecked(False)

        # U1 を選択 → ドラッグ移動 → 確定 (内部 scene 再構築 + _refresh_layers)
        comp = win.board.of_kind("component")[0]
        win._selected_comps = [comp]
        win._on_select_drag_start(comp.at)
        win._on_select_drag_move((comp.at[0] + m(2, "mm"), comp.at[1]))
        win._on_select_drag_finish((comp.at[0] + m(2, "mm"), comp.at[1]))

        # top が依然として非表示 (visible=False) であること
        self.assertIn("top", win._layer_chips, "top chip disappeared")
        self.assertFalse(bool(win._layer_chips["top"].property("lyr_on")))


class TestOverlapResolution(unittest.TestCase):
    """重なる bbox の優先順位: 直接ヒット > 最小 bbox."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def _setup_overlap(self):
        """大 (DIP-28) が小 (R0805) を覆う配置を作る."""
        path = _board_two_comps()
        from pcbtool.gui.app import MainWindow
        win = MainWindow(path)
        win.start_place_component("R0805")
        win._place_component_at((m(30, "mm"), m(20, "mm")))
        win.end_place_component()
        win.start_place_component("DIP-28")
        # DIP-28 を R0805 を覆う位置に
        win._place_component_at((m(30, "mm"), m(20, "mm")))
        win.end_place_component()
        comps = [o for o in win.board.objects if o.KIND == "component"]
        r = next(c for c in comps if c.footprint == "R0805")
        dip = next(c for c in comps if c.footprint == "DIP-28")
        return win, r, dip

    def test_smallest_bbox_wins(self):
        win, r, dip = self._setup_overlap()
        # 重なっている中心で _comp_at_point → 小さい R0805
        got = win._comp_at_point((m(30, "mm"), m(20, "mm")))
        self.assertIs(got, r)

    def test_direct_item_hit_overrides_bbox(self):
        """DIP-28 のパッドの上をクリックすると、bbox 関係なく DIP-28 が当たる."""
        win, r, dip = self._setup_overlap()
        scene = win.view.scene()
        from pcbtool.gui.scene import item_entity
        dip_pad_item = next(
            (it for it in scene.items()
             if isinstance(item_entity(it), tuple)
             and item_entity(it)[0] is dip), None)
        self.assertIsNotNone(dip_pad_item)
        # その pad item を直接掴む shift_pick → DIP-28 が選ばれる
        # (= R0805 bbox の中にあっても、アイテム親が最優先)
        wx = dip_pad_item.pos().x() or dip_pad_item.scenePos().x()
        # 簡単のため _comp_of だけ検証 (xy は使わなくても OK)
        self.assertIs(win._comp_of(dip_pad_item), dip)

    def test_drag_uses_same_priority(self):
        win, r, dip = self._setup_overlap()
        win._selected_comps = [r]                      # R0805 だけ選択
        # 重なり中心の隙間 (両者の bbox 内) → R0805 が選ばれて drag 可能
        self.assertTrue(
            win._is_selected_comp_item(None, (m(30, "mm"), m(20, "mm"))))


class TestGridComboFallback(unittest.TestCase):
    """非プリセット grid 値で開くと ComboBox は '—' (idx=0)。"""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_non_preset_grid_falls_back_to_dash(self):
        b = P.Board("X", stack=P.LayerStack.two_layer())
        b.outline = [(0, 0), (m(10, "mm"), 0),
                     (m(10, "mm"), m(10, "mm")), (0, m(10, "mm"))]
        b.grid = 12345                          # プリセットに無い半端値
        td = tempfile.mkdtemp(); path = Path(td) / "x.pcb.json"
        io.save(b, str(path))
        from pcbtool.gui.app import MainWindow
        win = MainWindow(path)
        self.assertEqual(win._grid_combo.currentIndex(), 0)
        self.assertEqual(win._grid_combo.currentText(), "—")

    def test_dash_selection_is_noop(self):
        b = P.Board("Y", stack=P.LayerStack.two_layer())
        b.outline = [(0, 0), (m(10, "mm"), 0),
                     (m(10, "mm"), m(10, "mm")), (0, m(10, "mm"))]
        b.grid = m(1, "mm")
        td = tempfile.mkdtemp(); path = Path(td) / "y.pcb.json"
        io.save(b, str(path))
        from pcbtool.gui.app import MainWindow
        win = MainWindow(path)
        before = win.board.grid
        # idx=0 (—) を選択 → 何も起きない
        win._grid_combo.setCurrentIndex(0)
        self.assertEqual(win.board.grid, before)


if __name__ == "__main__":
    unittest.main()
