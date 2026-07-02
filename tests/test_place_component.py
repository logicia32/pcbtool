"""部品配置 (Phase 4) のテスト。

builtin ライブラリ + examples の自動マージから 1 つ選んで配置し、ComponentInst
が Board に追加され、回転・面切替が反映されることを確認する。"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pcbtool import pcb as P
from pcbtool.core import to_internal as m
from pcbtool.pcb import io, ComponentInst


def _make_board_file():
    b = P.Board("B", stack=P.LayerStack.two_layer())
    b.outline = [(0, 0), (m(2000), 0),
                 (m(2000), m(1500)), (0, m(1500))]
    td = tempfile.mkdtemp()
    path = Path(td) / "test.pcb.json"
    io.save(b, str(path))
    return str(path)


class TestPlaceComponent(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def _open(self, path):
        from pcbtool.gui.app import MainWindow
        return MainWindow(path)

    def test_library_loaded(self):
        path = _make_board_file()
        win = self._open(path)
        # builtin の AXIAL0.3 / RAD0.1 は最低限存在する
        self.assertIn("AXIAL0.3", win._library.footprints)
        self.assertIn("RAD0.1", win._library.footprints)

    def test_start_and_end_mode(self):
        path = _make_board_file()
        win = self._open(path)
        self.assertIsNone(win._comp_template)
        win.start_place_component("AXIAL0.3")
        self.assertEqual(win._comp_template, "AXIAL0.3")
        win.end_place_component()
        self.assertIsNone(win._comp_template)

    def test_unknown_footprint_rejected(self):
        path = _make_board_file()
        win = self._open(path)
        win.start_place_component("NO_SUCH_FP")
        self.assertIsNone(win._comp_template)

    def test_click_places_component(self):
        path = _make_board_file()
        win = self._open(path)
        win.start_place_component("AXIAL0.3")
        win._on_pick(None, (m(500), m(500)))
        comps = [o for o in win.board.objects if isinstance(o, ComponentInst)]
        self.assertEqual(len(comps), 1)
        self.assertEqual(comps[0].footprint, "AXIAL0.3")
        self.assertEqual(comps[0].at, (m(500), m(500)))
        self.assertEqual(comps[0].rotation, 0)
        self.assertEqual(comps[0].side, "top")
        # designator が U1 (連番) で振られる
        self.assertEqual(comps[0].designator, "U1")

    def test_designator_increments(self):
        path = _make_board_file()
        win = self._open(path)
        win.start_place_component("AXIAL0.3")
        win._on_pick(None, (m(500), m(500)))
        win._on_pick(None, (m(900), m(500)))
        win._on_pick(None, (m(1300), m(500)))
        comps = [o for o in win.board.objects if isinstance(o, ComponentInst)]
        self.assertEqual([c.designator for c in comps], ["U1", "U2", "U3"])

    def test_designator_skips_existing(self):
        path = _make_board_file()
        win = self._open(path)
        # 既に U1 が居る状態を作る (フットプリント生成で先に追加)
        fp = win._library.footprints["AXIAL0.3"]
        win.board.add(fp.instantiate("U1", at=(0, 0)))
        win.board.add(fp.instantiate("U3", at=(0, 0)))  # U2 は空
        win.start_place_component("AXIAL0.3")
        win._on_pick(None, (m(500), m(500)))
        comps = [o for o in win.board.objects if isinstance(o, ComponentInst)]
        # 新規追加分の designator は U2 (空いている最小)
        new_designators = [c.designator for c in comps if c.at == (m(500), m(500))]
        self.assertEqual(new_designators, ["U2"])

    def test_rotation_and_flip_reflect_on_next_click(self):
        path = _make_board_file()
        win = self._open(path)
        win.start_place_component("RAD0.1")
        # 配置前に R を 2 回 → 180°, F で bottom
        win.rotate_place_template(90)
        win.rotate_place_template(90)
        win.flip_place_template()
        win._on_pick(None, (m(800), m(800)))
        c = [o for o in win.board.objects
             if isinstance(o, ComponentInst)][0]
        self.assertEqual(c.rotation, 180)
        self.assertEqual(c.side, "bottom")

    def test_blocks_during_outline_edit(self):
        path = _make_board_file()
        win = self._open(path)
        win.toggle_outline_edit()
        win.toggle_place_component()
        # 外形編集中は配置モードに入らない
        self.assertIsNone(win._comp_template)

    def test_escape_ends_mode(self):
        path = _make_board_file()
        win = self._open(path)
        win.start_place_component("AXIAL0.3")
        win.on_escape()
        self.assertIsNone(win._comp_template)

    def test_click_outside_mode_does_not_add_component(self):
        path = _make_board_file()
        win = self._open(path)
        win._on_pick(None, (m(500), m(500)))
        comps = [o for o in win.board.objects if isinstance(o, ComponentInst)]
        self.assertEqual(comps, [])


if __name__ == "__main__":
    unittest.main()
