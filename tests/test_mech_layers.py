"""Mechanical Layer (mech1/2/3) 追加のテスト.

- LayerStack の two_layer / multilayer に 3 つの MECHANICAL が含まれる
- 配色が mech1/2/3 で異なる
- M キー (start_mech_create) で mech_new モードに入り、ダブルクリック確定で
  Polygon(layer="mech?") が追加される
- Shift+M (cycle_mech_layer) で mech1→mech2→mech3 が巡回
- autoroute は mech 層 Polygon を Keep-out として扱わない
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


def _board_file():
    b = P.Board("MM", stack=P.LayerStack.two_layer())
    b.outline = [(0, 0), (m(60, "mm"), 0),
                 (m(60, "mm"), m(40, "mm")), (0, m(40, "mm"))]
    b.grid = 1
    td = tempfile.mkdtemp(); path = Path(td) / "mm.pcb.json"
    io.save(b, str(path))
    return str(path)


class TestLayerStackHasMech(unittest.TestCase):
    def test_two_layer_contains_three_mech_layers(self):
        st = P.LayerStack.two_layer()
        mech = [l for l in st.layers if l.type == P.LayerType.MECHANICAL]
        self.assertEqual(len(mech), 3)
        names = sorted(l.name for l in mech)
        self.assertEqual(names, ["mech1", "mech2", "mech3"])

    def test_multilayer_keeps_three_mech(self):
        st = P.LayerStack.multilayer(4)
        mech = [l for l in st.layers if l.type == P.LayerType.MECHANICAL]
        self.assertEqual(len(mech), 3)


class TestMechColors(unittest.TestCase):
    def test_mech_layers_have_distinct_colors(self):
        from pcbtool.gui.colors import layer_color
        c1 = layer_color("mech1"); c2 = layer_color("mech2"); c3 = layer_color("mech3")
        self.assertNotEqual(c1.name(), c2.name())
        self.assertNotEqual(c2.name(), c3.name())
        self.assertNotEqual(c1.name(), c3.name())


class TestMechDrawingFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_start_mech_create_enters_mode(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_board_file())
        win.start_mech_create()
        self.assertEqual(win._edit_kind, "mech_new")
        self.assertEqual(win._edit_target.layer, "mech1")
        win.on_escape()

    def test_double_click_commits_open_mech_line(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_board_file())
        win.start_mech_create()
        for p in [(m(10, "mm"), m(10, "mm")),
                  (m(30, "mm"), m(10, "mm"))]:
            win._on_edit_press(p); win._on_edit_release(p)
        win._on_edit_double_click((m(30, "mm"), m(10, "mm")))
        polys = [o for o in win.board.objects
                 if isinstance(o, P.Polygon) and o.layer.startswith("mech")]
        self.assertEqual(len(polys), 1)
        self.assertFalse(polys[0].closed)
        self.assertEqual(polys[0].layer, "mech1")

    def test_mech_commit_never_auto_closes(self):
        """Protel 流儀: 自動で閉じない。N 頂点 → 開いた折れ線 (closed=False)."""
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_board_file())
        win.start_mech_create()
        for p in [(0, 0), (m(20, "mm"), 0),
                  (m(20, "mm"), m(15, "mm")), (0, m(15, "mm"))]:
            win._on_edit_press(p); win._on_edit_release(p)
        win._on_edit_double_click((0, m(15, "mm")))
        polys = [o for o in win.board.objects
                 if isinstance(o, P.Polygon) and o.layer.startswith("mech")]
        self.assertEqual(len(polys), 1)
        self.assertFalse(polys[0].closed)
        self.assertEqual(len(polys[0].outline), 4)

    def test_cycle_mech_layer(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_board_file())
        self.assertEqual(win._mech_layer, "mech1")
        win.cycle_mech_layer(); self.assertEqual(win._mech_layer, "mech2")
        win.cycle_mech_layer(); self.assertEqual(win._mech_layer, "mech3")
        win.cycle_mech_layer(); self.assertEqual(win._mech_layer, "mech1")

    def test_cycle_during_active_mech_create_updates_target(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_board_file())
        win.start_mech_create()
        self.assertEqual(win._edit_target.layer, "mech1")
        win.cycle_mech_layer()
        self.assertEqual(win._edit_target.layer, "mech2")
        win.on_escape()


class TestAutorouteIgnoresMech(unittest.TestCase):
    def test_mech_polygon_not_treated_as_keepout(self):
        """mech1 上の Polygon は keepout layer ではないので autoroute に無視される."""
        b = P.Board("X", stack=P.LayerStack.two_layer())
        b.outline = [(0, 0), (m(60, "mm"), 0),
                     (m(60, "mm"), m(40, "mm")), (0, m(40, "mm"))]
        # 板の真ん中に mech1 上の大きな多角形を置く: 配線はこれを無視できる
        b.add(P.Polygon(outline=[(m(5, "mm"), m(5, "mm")),
                                  (m(55, "mm"), m(5, "mm")),
                                  (m(55, "mm"), m(35, "mm")),
                                  (m(5, "mm"), m(35, "mm"))],
                        layer="mech1"))
        # 例外なく autoroute が走る
        P.autoroute(b)


if __name__ == "__main__":
    unittest.main()
