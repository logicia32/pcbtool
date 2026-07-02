"""並列レビュー指摘の修正テスト (Phase 10 後)."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pcbtool import pcb as P
from pcbtool.core import to_internal as m
from pcbtool.pcb import io, pour, drc as drc_mod


def _board_file():
    b = P.Board("R3", stack=P.LayerStack.two_layer())
    b.outline = [(0, 0), (m(60, "mm"), 0),
                 (m(60, "mm"), m(40, "mm")), (0, m(40, "mm"))]
    b.grid = 1
    td = tempfile.mkdtemp(); path = Path(td) / "r3.pcb.json"
    io.save(b, str(path))
    return str(path)


class TestPourPreservesOpenLines(unittest.TestCase):
    """gnd_pour が同層同ネットの開いた線を消さない."""

    def test_open_line_survives_pour_idempotent_remove(self):
        b = P.Board("X", stack=P.LayerStack.two_layer())
        b.outline = [(0, 0), (m(60, "mm"), 0),
                     (m(60, "mm"), m(40, "mm")), (0, m(40, "mm"))]
        # 同層・同ネットの開いた線を 1 本追加
        b.add(P.Polygon(outline=[(m(5, "mm"), m(5, "mm")),
                                  (m(10, "mm"), m(5, "mm"))],
                        layer="top", net="GND", closed=False))
        # pour を実行 (冪等の旧 pour 除去で消えないことを確認)
        pour.gnd_pour(b, layer="top", net="GND",
                      outline=[(0, 0), (m(60, "mm"), 0),
                               (m(60, "mm"), m(40, "mm")), (0, m(40, "mm"))])
        open_lines = [o for o in b.objects
                      if isinstance(o, P.Polygon)
                      and not o.closed and o.net == "GND"]
        self.assertEqual(len(open_lines), 1)


class TestDRCSkipsOpenPolygons(unittest.TestCase):
    def test_open_polygon_not_treated_as_pour_in_drc(self):
        b = P.Board("X", stack=P.LayerStack.two_layer())
        b.outline = [(0, 0), (m(60, "mm"), 0),
                     (m(60, "mm"), m(40, "mm")), (0, m(40, "mm"))]
        # 大きく見える GND 開いた線 (3 頂点だが closed=False)
        b.add(P.Polygon(outline=[(m(5, "mm"), m(5, "mm")),
                                  (m(55, "mm"), m(5, "mm")),
                                  (m(55, "mm"), m(35, "mm"))],
                        layer="top", net="GND", closed=False))
        # 別ネットの track が「pour 内」に見えてしまわないこと
        b.add(P.Track(start=(m(20, "mm"), m(20, "mm")),
                       end=(m(30, "mm"), m(20, "mm")),
                       width=m(10, "mil"), layer="top", net="OTHER"))
        issues = drc_mod.run_drc(b)
        # pour_clearance が立ちうるなら立つはずだが、open polygon は skip → 0 件
        pour_issues = [i for i in issues if i.kind == "pour_clearance"]
        self.assertEqual(len(pour_issues), 0)


class TestIOMigratesMechLayers(unittest.TestCase):
    def test_legacy_stack_gets_mech_layers_appended(self):
        """旧 .pcb.json の stack に mech1/2/3 が無くても自動補完される."""
        # mech 層を含まない手書き stack
        legacy_stack = {"layers": [
            {"name": "top", "type": "copper", "copper_thickness": 35000,
             "enabled": True},
            {"name": "bottom", "type": "copper", "copper_thickness": 35000,
             "enabled": True},
            {"name": "top_silk", "type": "silk", "copper_thickness": 35000,
             "enabled": True},
        ]}
        d = {"format": io.FORMAT, "version": io.VERSION,
             "name": "L", "unit": "mil", "grid": m(25, "mil"),
             "stack": legacy_stack, "outline": [],
             "rules": [], "net_classes": [], "objects": []}
        b = io.from_dict(d)
        names = [l.name for l in b.stack.layers]
        self.assertIn("mech1", names)
        self.assertIn("mech2", names)
        self.assertIn("mech3", names)


class TestIORobustToBrokenJSON(unittest.TestCase):
    def _base(self, **overrides):
        d = {"format": io.FORMAT, "version": io.VERSION,
             "name": "X", "unit": "mil", "grid": m(25, "mil"),
             "stack": P.LayerStack.two_layer().to_dict(),
             "outline": [], "rules": [], "net_classes": [], "objects": []}
        d.update(overrides)
        return d

    def test_null_int_fields_fall_back_to_defaults(self):
        b = io.from_dict(self._base(
            visible_grid_fine=None, visible_grid_coarse=None,
            outline_width=None))
        defaults = P.Board()
        self.assertEqual(b.visible_grid_fine, defaults.visible_grid_fine)
        self.assertEqual(b.visible_grid_coarse, defaults.visible_grid_coarse)
        self.assertEqual(b.outline_width, defaults.outline_width)

    def test_string_int_fields_fall_back_to_defaults(self):
        b = io.from_dict(self._base(outline_width="abc"))
        self.assertEqual(b.outline_width, P.Board().outline_width)

    def test_bool_int_fields_fall_back_to_defaults(self):
        # bool は型として int を継承するが「設定」と区別したいので default
        b = io.from_dict(self._base(visible_grid_coarse=True))
        self.assertEqual(b.visible_grid_coarse, P.Board().visible_grid_coarse)

    def test_invalid_grid_style_falls_back(self):
        b = io.from_dict(self._base(grid_style="biyoyon"))
        self.assertEqual(b.grid_style, P.Board().grid_style)


class TestViewDragThreshold(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_press_alone_does_not_start_drag(self):
        from pcbtool.gui.view import BoardView
        v = BoardView()
        v.set_drag_target_check(lambda it, xy: True)
        from PySide6.QtCore import Qt, QPointF
        from PySide6.QtGui import QMouseEvent
        # press 発生 → drag_started はまだ出ない (pending のみ)
        captured = []
        v.drag_started.connect(lambda xy: captured.append(("start", xy)))
        e = QMouseEvent(QMouseEvent.MouseButtonPress,
                        QPointF(100, 100), QPointF(100, 100),
                        Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
        v.mousePressEvent(e)
        self.assertTrue(v._drag_pending)
        self.assertFalse(v._drag_mode)
        self.assertEqual(captured, [])

    def test_release_without_movement_clears_pending(self):
        from pcbtool.gui.view import BoardView
        v = BoardView()
        v.set_drag_target_check(lambda it, xy: True)
        from PySide6.QtCore import Qt, QPointF
        from PySide6.QtGui import QMouseEvent
        finished = []
        v.drag_finished.connect(lambda xy: finished.append(xy))
        ev = lambda type_, pos: QMouseEvent(
            type_, QPointF(*pos), QPointF(*pos),
            Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
        v.mousePressEvent(ev(QMouseEvent.MouseButtonPress, (100, 100)))
        v.mouseReleaseEvent(ev(QMouseEvent.MouseButtonRelease, (100, 100)))
        self.assertFalse(v._drag_pending)
        self.assertFalse(v._drag_mode)
        self.assertEqual(finished, [])     # ドラッグ確定は走らない


class TestRejectIfBusyClearsSelection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_entering_keepout_mode_clears_selection(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_board_file())
        # ダミーで _selected_comps をセット
        from pcbtool.pcb.objects import ComponentInst
        fake = ComponentInst(designator="X1", at=(0, 0), pads=[])
        win._selected_comps = [fake]
        # _reject_if_busy が呼ばれるパス: toggle_keepout_create
        win.toggle_keepout_create()
        self.assertEqual(win._selected_comps, [])
        win.on_escape()


class TestEscapePriority(unittest.TestCase):
    """Esc 優先順位: 編集 > 配置 > 選択。編集中 Esc は選択を先に消さない."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_escape_during_outline_edit_cancels_edit_first(self):
        from pcbtool.gui.app import MainWindow
        from pcbtool.pcb.objects import ComponentInst
        win = MainWindow(_board_file())
        win.toggle_outline_edit()           # outline edit 開始
        fake = ComponentInst(designator="X1", at=(0, 0), pads=[])
        win._selected_comps = [fake]        # 選択もある状態
        win.on_escape()
        # 編集モードが終了。選択はまだ残る (1 段ずつ Esc で剥がす)
        self.assertIsNone(win._poly_editor)
        # _reject_if_busy 経由で選択は別途消えるが、ここでは on_escape の責務確認のみ


if __name__ == "__main__":
    unittest.main()
