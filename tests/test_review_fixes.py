"""Phase 5-7 のレビュー指摘修正のテスト.

レビューで指摘された以下のケースを検証:
- 配置モード排他 (穴と部品の同時 ON 不可)
- DRC は編集中拒否
- reload 時の配置モード解除
- py_export の source_path に \"\"\" が含まれても壊れない
- py_export の LayerStack 非標準形を完全保存
- py_export の pcb 名前空間 (preset_standard 等) 公開
- DRC パネルのシグナル単一発火
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pcbtool import pcb as P
from pcbtool.core import to_internal as m
from pcbtool.pcb import io, py_export


def _make_board_file():
    b = P.Board("R", stack=P.LayerStack.two_layer())
    b.outline = [(0, 0), (m(2000), 0),
                 (m(2000), m(1500)), (0, m(1500))]
    td = tempfile.mkdtemp(); path = Path(td) / "r.pcb.json"
    io.save(b, str(path))
    return str(path)


class TestPlacementModeExclusion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def _open(self):
        from pcbtool.gui.app import MainWindow
        return MainWindow(_make_board_file())

    def test_cant_start_component_while_hole_mode_on(self):
        win = self._open()
        win.toggle_place_hole()
        self.assertTrue(win._hole_place_mode)
        win.start_place_component("AXIAL0.3")
        self.assertIsNone(win._comp_template)

    def test_cant_toggle_hole_while_component_mode_on(self):
        win = self._open()
        win.start_place_component("AXIAL0.3")
        self.assertEqual(win._comp_template, "AXIAL0.3")
        win.toggle_place_hole()
        # 排他されて穴モードに入らない
        self.assertFalse(win._hole_place_mode)

    def test_apply_preset_rejected_during_placement(self):
        win = self._open()
        win.toggle_place_hole()
        from pcbtool.pcb.rules import RuleKind
        before_clr = next(r.min for r in win.board.rules
                          if r.kind == RuleKind.CLEARANCE
                          and (r.scope or "all") == "all")
        win.apply_preset("fine")
        # 配置モード中は適用されない
        after_clr = next(r.min for r in win.board.rules
                         if r.kind == RuleKind.CLEARANCE
                         and (r.scope or "all") == "all")
        self.assertEqual(before_clr, after_clr)


class TestDRCBlocking(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_do_drc_blocked_during_outline_edit(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_make_board_file())
        win.toggle_outline_edit()
        win._drc_panel.clear()
        win.do_drc()
        # 編集中は run_drc が走らず、パネルにも結果が入らない
        self.assertEqual(win._drc_panel.issue_count(), 0)
        self.assertIn("not run", win._drc_panel._summary.text())
        win.on_escape()


class TestReloadClearsTransientModes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_reload_clears_hole_mode(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_make_board_file())
        win.toggle_place_hole()
        self.assertTrue(win._hole_place_mode)
        win.reload()
        self.assertFalse(win._hole_place_mode)

    def test_reload_clears_component_mode(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_make_board_file())
        win.start_place_component("AXIAL0.3")
        self.assertIsNotNone(win._comp_template)
        win.reload()
        self.assertIsNone(win._comp_template)


class TestPyExportRobustness(unittest.TestCase):
    def test_source_path_with_triple_quote_does_not_break(self):
        # docstring に直挿入されると壊れる文字列を渡す
        b = P.Board("Q")
        src = py_export.to_python(b, source_path='evil"""path')
        # 生成 Python が compile 可能であること
        compile(src, "<test>", "exec")
        # exec も通る
        g: dict = {}
        exec(src, g)
        self.assertEqual(g["board"].name, "Q")

    def test_layer_stack_multilayer_short_form(self):
        b = P.Board("4", stack=P.LayerStack.multilayer(4))
        src = py_export.to_python(b)
        self.assertIn("multilayer(4)", src)
        g: dict = {}; exec(src, g)
        self.assertEqual(len(g["board"].stack.copper), 4)

    def test_unsupported_object_skipped_with_comment(self):
        class Weird:
            KIND = "weird"
        b = P.Board("U")
        b.objects.append(Weird())
        src = py_export.to_python(b)
        # board.add(None) にはならず、コメントになる
        self.assertNotIn("board.add(None)", src)
        self.assertIn("# 未対応", src)
        # それでも exec できる
        g: dict = {}; exec(src, g)
        # Weird は再構築されない (skip)
        self.assertEqual(g["board"].of_kind("weird"), [])


class TestPcbNamespaceExposesPresets(unittest.TestCase):
    def test_preset_funcs_in_pcb_namespace(self):
        # 後方互換用に名前空間トップに居ること
        self.assertTrue(hasattr(P, "preset_standard"))
        self.assertTrue(hasattr(P, "preset_fine"))
        self.assertTrue(hasattr(P, "preset_high_voltage"))
        self.assertTrue(callable(P.preset_standard))


class TestDRCPanelSignalSingleFire(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_double_click_fires_once(self):
        """itemDoubleClicked と itemActivated の二重接続を外したので、
        ダブルクリック相当 (itemActivated) で 1 回だけ発火する."""
        from pcbtool.gui.drc_panel import DRCPanel
        from pcbtool.pcb.drc import DRCIssue
        p = DRCPanel()
        p.set_issues([DRCIssue(kind="k", message="x",
                               where=(0, 0), layer="top")])
        captured = []
        p.issue_selected.connect(captured.append)
        # itemActivated を直接発火 (Enter キーやダブルクリック相当)
        p._list.itemActivated.emit(p._list.item(0))
        # currentItemChanged (矢印キー) 経由は別経路でも発火しないこと
        # → 直前の操作で currentItem は変わっていないので増えない
        self.assertEqual(len(captured), 1)


if __name__ == "__main__":
    unittest.main()
