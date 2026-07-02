"""取り付け穴 (Phase 3) のテスト。

Pad(hole>0, layer="multi", net="", plated=False) を NPTH として扱う。"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pcbtool import pcb as P
from pcbtool.core import to_internal as m
from pcbtool.pcb import io, Pad


def _make_board_file(outline=None):
    b = P.Board("B", stack=P.LayerStack.two_layer())
    b.outline = outline or [(0, 0), (m(2000), 0),
                            (m(2000), m(1500)), (0, m(1500))]
    td = tempfile.mkdtemp()
    path = Path(td) / "test.pcb.json"
    io.save(b, str(path))
    return str(path)


def _all_pads(board) -> list:
    """トップレベル Pad のみ (ComponentInst.pads は除く)。"""
    return [o for o in board.objects if isinstance(o, Pad)]


class TestMountingHoleSingle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def _open(self, path):
        from pcbtool.gui.app import MainWindow
        return MainWindow(path)

    def test_toggle_enters_and_exits(self):
        path = _make_board_file()
        win = self._open(path)
        self.assertFalse(win._hole_place_mode)
        win.toggle_place_hole()
        self.assertTrue(win._hole_place_mode)
        win.toggle_place_hole()
        self.assertFalse(win._hole_place_mode)

    def test_click_adds_npth_pad(self):
        path = _make_board_file()
        win = self._open(path)
        win.toggle_place_hole()
        # 1 クリック → 1 つの Pad が追加される
        win._on_pick(None, (m(500), m(500)))
        pads = _all_pads(win.board)
        self.assertEqual(len(pads), 1)
        h = pads[0]
        self.assertEqual(h.at, (m(500), m(500)))
        self.assertEqual(h.layer, "multi")
        self.assertEqual(h.net, "")
        self.assertGreater(h.hole, 0)
        self.assertFalse(h.plated, "取り付け穴は NPTH (plated=False) のはず")
        # ファイルにも反映
        b2 = io.load(path)
        self.assertEqual(len(_all_pads(b2)), 1)

    def test_two_clicks_add_two_holes(self):
        path = _make_board_file()
        win = self._open(path)
        win.toggle_place_hole()
        win._on_pick(None, (m(500), m(500)))
        win._on_pick(None, (m(1500), m(1000)))
        self.assertEqual(len(_all_pads(win.board)), 2)

    def test_click_without_mode_does_not_add(self):
        path = _make_board_file()
        win = self._open(path)
        # モード外でクリックしても Pad は増えない (Inspector 動作のみ)
        win._on_pick(None, (m(500), m(500)))
        self.assertEqual(_all_pads(win.board), [])

    def test_blocked_during_outline_edit(self):
        path = _make_board_file()
        win = self._open(path)
        win.toggle_outline_edit()
        win.toggle_place_hole()
        # 外形編集中は穴配置モードに入らない
        self.assertFalse(win._hole_place_mode)


class TestMountingHoleCorners(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def _open(self, path):
        from pcbtool.gui.app import MainWindow
        return MainWindow(path)

    def test_corners_places_four(self):
        path = _make_board_file()
        win = self._open(path)
        win.place_holes_at_corners()
        pads = _all_pads(win.board)
        self.assertEqual(len(pads), 4)
        # 4 つとも NPTH
        for p in pads:
            self.assertFalse(p.plated)
            self.assertEqual(p.layer, "multi")
            self.assertGreater(p.hole, 0)
        # 4 つの at が異なる (重複していない)
        ats = {p.at for p in pads}
        self.assertEqual(len(ats), 4)

    def test_corners_inside_bbox(self):
        path = _make_board_file()
        win = self._open(path)
        win.place_holes_at_corners()
        margin = win._hole_corner_margin_nm
        bbox = (0, 0, m(2000), m(1500))
        xs = [p.at[0] for p in _all_pads(win.board)]
        ys = [p.at[1] for p in _all_pads(win.board)]
        # 内側に margin だけ入っていること
        self.assertEqual(min(xs), bbox[0] + margin)
        self.assertEqual(max(xs), bbox[2] - margin)
        self.assertEqual(min(ys), bbox[1] + margin)
        self.assertEqual(max(ys), bbox[3] - margin)

    def test_corners_refuses_when_no_outline(self):
        # 外形が無い盤
        b = P.Board("Empty", stack=P.LayerStack.two_layer())
        b.outline = []
        td = tempfile.mkdtemp()
        path = str(Path(td) / "empty.pcb.json")
        io.save(b, path)
        win = self._open(path)
        win.place_holes_at_corners()
        self.assertEqual(_all_pads(win.board), [])

    def test_corners_refuses_when_too_small(self):
        # margin の 2 倍より小さい盤
        small = [(0, 0), (m(5), 0), (m(5), m(5)), (0, m(5))]
        path = _make_board_file(small)
        win = self._open(path)
        win.place_holes_at_corners()
        self.assertEqual(_all_pads(win.board), [])


if __name__ == "__main__":
    unittest.main()
