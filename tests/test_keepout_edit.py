"""Keep-out 新規作成モード (Phase 2) のテスト。"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pcbtool import pcb as P
from pcbtool.core import to_internal as m
from pcbtool.pcb import io, Polygon


def _make_board_file():
    b = P.Board("B", stack=P.LayerStack.two_layer())
    b.outline = [(0, 0), (m(2000), 0),
                 (m(2000), m(1500)), (0, m(1500))]
    # 編集スナップ単位は board.grid を見るので、テストで使う小さな座標を
    # そのまま保持できるよう 1nm 粒度にしておく。
    b.grid = 1
    td = tempfile.mkdtemp()
    path = Path(td) / "test.pcb.json"
    io.save(b, str(path))
    return str(path)


class TestKeepoutCreate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def _open(self, path):
        from pcbtool.gui.app import MainWindow
        return MainWindow(path)

    def test_enter_creates_keepout_with_clicked_vertices(self):
        path = _make_board_file()
        win = self._open(path)
        win.toggle_keepout_create()
        self.assertIsNotNone(win._poly_editor)
        self.assertEqual(win._edit_kind, "keepout_new")
        # 4 点クリック
        for p in [(m(500), m(500)), (m(800), m(500)),
                  (m(800), m(800)), (m(500), m(800))]:
            win._on_edit_press(p)
            win._on_edit_release(p)
        self.assertEqual(len(win._poly_editor.vertices), 4)
        win.commit_keepout_create()
        # Board に Polygon(layer=keepout) が追加されている
        polys = [o for o in win.board.objects if isinstance(o, Polygon)]
        keepouts = [p for p in polys if p.layer.startswith("keepout")
                    or "keepout" in p.layer]
        self.assertEqual(len(keepouts), 1)
        self.assertEqual(len(keepouts[0].outline), 4)
        # ファイルにも保存されている
        b2 = io.load(path)
        polys2 = [o for o in b2.objects if isinstance(o, Polygon)]
        self.assertEqual(len(polys2), 1)

    def test_two_vertices_commits_open_line(self):
        """MIN_VERTICES=2 に下げたので、2 点 → 開いた線として確定される."""
        path = _make_board_file()
        win = self._open(path)
        win.toggle_keepout_create()
        win._on_edit_press((m(500), m(500)))
        win._on_edit_release((m(500), m(500)))
        win._on_edit_press((m(700), m(500)))
        win._on_edit_release((m(700), m(500)))
        win.commit_keepout_create()
        polys = [o for o in win.board.objects if isinstance(o, Polygon)]
        self.assertEqual(len(polys), 1)
        self.assertEqual(len(polys[0].outline), 2)
        self.assertFalse(polys[0].closed)

    def test_one_vertex_discards(self):
        path = _make_board_file()
        win = self._open(path)
        win.toggle_keepout_create()
        win._on_edit_press((m(500), m(500)))
        win._on_edit_release((m(500), m(500)))
        win.commit_keepout_create()
        polys = [o for o in win.board.objects if isinstance(o, Polygon)]
        self.assertEqual(polys, [])

    def test_cancel_does_not_add(self):
        path = _make_board_file()
        win = self._open(path)
        win.toggle_keepout_create()
        for p in [(m(500), m(500)), (m(800), m(500)),
                  (m(800), m(800))]:
            win._on_edit_press(p)
            win._on_edit_release(p)
        win.cancel_keepout_create()
        polys = [o for o in win.board.objects if isinstance(o, Polygon)]
        self.assertEqual(polys, [])

    def test_layer_cycle(self):
        path = _make_board_file()
        win = self._open(path)
        self.assertEqual(win._edit_layer, "keepout")
        win.cycle_keepout_layer()
        self.assertEqual(win._edit_layer, "top_keepout")
        win.cycle_keepout_layer()
        self.assertEqual(win._edit_layer, "bottom_keepout")
        win.cycle_keepout_layer()
        self.assertEqual(win._edit_layer, "keepout")

    def test_layer_cycle_during_create_updates_target(self):
        path = _make_board_file()
        win = self._open(path)
        win.toggle_keepout_create()
        # 3 頂点打つ
        for p in [(m(500), m(500)), (m(800), m(500)), (m(800), m(800))]:
            win._on_edit_press(p)
            win._on_edit_release(p)
        # 編集中に層を切替 → 確定後の Polygon の layer が反映
        win.cycle_keepout_layer()
        self.assertEqual(win._edit_target.layer, "top_keepout")
        win.commit_keepout_create()
        polys = [o for o in win.board.objects if isinstance(o, Polygon)]
        self.assertEqual(polys[0].layer, "top_keepout")

    def test_drag_existing_vertex(self):
        path = _make_board_file()
        win = self._open(path)
        win.toggle_keepout_create()
        # 4 点打つ
        for p in [(m(500), m(500)), (m(800), m(500)),
                  (m(800), m(800)), (m(500), m(800))]:
            win._on_edit_press(p)
            win._on_edit_release(p)
        # 頂点 0 を別位置へドラッグ
        v0 = win._poly_editor.vertices[0]
        win._on_edit_press(v0)
        new_xy = (m(400), m(400))
        win._on_edit_move(new_xy)
        win._on_edit_release(new_xy)
        win.commit_keepout_create()
        polys = [o for o in win.board.objects if isinstance(o, Polygon)]
        # 編集スナップは board.grid (= 1nm) に従う → そのまま入る
        self.assertEqual(polys[0].outline[0], new_xy)

    def test_keepout_create_blocks_autoroute(self):
        path = _make_board_file()
        win = self._open(path)
        win.toggle_keepout_create()
        before = list(win.board.objects)
        win.do_autoroute()
        # 編集モード継続、Board 変化なし
        self.assertIsNotNone(win._poly_editor)
        self.assertEqual(list(win.board.objects), before)


if __name__ == "__main__":
    unittest.main()
