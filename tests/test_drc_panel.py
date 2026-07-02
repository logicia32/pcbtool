"""DRC パネル (Phase 6) のテスト.

- DRCPanel 単体: set_issues / clear / issue_selected シグナル
- MainWindow 統合: do_drc → パネルへ反映 / クリックで centerOn / reload でクリア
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
from pcbtool.pcb.drc import DRCIssue


class TestDRCPanelUnit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def _panel(self):
        from pcbtool.gui.drc_panel import DRCPanel
        return DRCPanel()

    def test_initial_empty(self):
        p = self._panel()
        self.assertEqual(p.issue_count(), 0)
        self.assertIn("not run", p._summary.text())

    def test_set_issues_populates(self):
        p = self._panel()
        p.set_issues([
            DRCIssue(kind="min_width", message="幅 不足",
                     where=(m(100), m(50)), layer="top"),
            DRCIssue(kind="clearance", message="間隔 不足",
                     where=(m(200), m(80)), layer="top"),
        ])
        self.assertEqual(p.issue_count(), 2)
        self.assertEqual(p._list.count(), 2)
        self.assertIn("2 violations", p._summary.text())
        # 1 行目に kind と message が含まれる
        text0 = p._list.item(0).text()
        self.assertIn("min_width", text0)
        self.assertIn("幅 不足", text0)

    def test_set_issues_empty_shows_pass(self):
        p = self._panel()
        p.set_issues([])
        self.assertIn("no violations", p._summary.text())
        self.assertEqual(p._list.count(), 0)

    def test_clear(self):
        p = self._panel()
        p.set_issues([DRCIssue(kind="k", message="m",
                               where=(0, 0), layer="top")])
        p.clear()
        self.assertEqual(p.issue_count(), 0)
        self.assertEqual(p._list.count(), 0)

    def test_issue_selected_emitted_on_select(self):
        p = self._panel()
        iss = DRCIssue(kind="min_width", message="x", where=(m(10), m(20)),
                       layer="top")
        p.set_issues([iss])
        captured = []
        p.issue_selected.connect(captured.append)
        p.select_index(0)
        self.assertTrue(captured)
        self.assertIs(captured[-1], iss)

    def test_where_none_issue_still_displayed(self):
        p = self._panel()
        p.set_issues([DRCIssue(kind="general", message="全体的な何か",
                               where=None, layer=None)])
        self.assertEqual(p.issue_count(), 1)
        # italic 表示
        item = p._list.item(0)
        self.assertTrue(item.font().italic())


def _make_board_with_violation():
    """min_width 違反が起きるボードを作る。

    WIDTH min=8mil の標準ルールに対し、track width=2mil を入れて確実に違反させる。"""
    b = P.Board("V", stack=P.LayerStack.two_layer())
    b.outline = [(0, 0), (m(2000), 0),
                 (m(2000), m(1500)), (0, m(1500))]
    # 細い track を 2 本: 両方 min_width 違反
    b.add(P.Track(start=(m(100), m(100)), end=(m(500), m(100)),
                  width=m(2), layer="top", net="N1"))
    b.add(P.Track(start=(m(100), m(500)), end=(m(500), m(500)),
                  width=m(2), layer="top", net="N2"))
    td = tempfile.mkdtemp()
    path = Path(td) / "v.pcb.json"
    io.save(b, str(path))
    return str(path)


class TestDRCPanelIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def _open(self, path):
        from pcbtool.gui.app import MainWindow
        return MainWindow(path)

    def test_main_window_has_drc_dock_at_bottom(self):
        win = self._open(_make_board_with_violation())
        from PySide6.QtCore import Qt
        self.assertEqual(win.dockWidgetArea(win._drc_dock),
                         Qt.BottomDockWidgetArea)

    def test_do_drc_populates_panel(self):
        win = self._open(_make_board_with_violation())
        win.do_drc()
        # 違反が複数件入っているはず (min_width が 2 本分)
        self.assertGreaterEqual(win._drc_panel.issue_count(), 2)

    def test_do_drc_no_violation_panel_shows_pass(self):
        # クリーンなボードを作る (track なし)
        b = P.Board("Clean", stack=P.LayerStack.two_layer())
        b.outline = [(0, 0), (m(1000), 0),
                     (m(1000), m(1000)), (0, m(1000))]
        td = tempfile.mkdtemp(); path = Path(td) / "c.pcb.json"
        io.save(b, str(path))
        win = self._open(str(path))
        win.do_drc()
        self.assertEqual(win._drc_panel.issue_count(), 0)
        self.assertIn("no violations", win._drc_panel._summary.text())

    def test_click_issue_centers_view(self):
        win = self._open(_make_board_with_violation())
        win.resize(800, 600)  # viewport に意味を持たせる
        win.do_drc()
        # 先頭の where を取り、その座標を centerOn する
        first = win._drc_panel._issues[0]
        if first.where is None:
            self.skipTest("先頭 issue に where がない")
        win._on_drc_issue_selected(first)
        # viewport 中心が where の Y 反転位置近辺になっていることを確認
        from PySide6.QtCore import QPoint
        center_scene = win.view.mapToScene(
            QPoint(win.view.viewport().width() // 2,
                   win.view.viewport().height() // 2))
        # 多少の誤差を許容 (Qt の centerOn は丸めあり)
        self.assertAlmostEqual(center_scene.x(), float(first.where[0]),
                               delta=1_000_000)
        self.assertAlmostEqual(center_scene.y(), float(-first.where[1]),
                               delta=1_000_000)

    def test_reload_clears_panel(self):
        path = _make_board_with_violation()
        win = self._open(path)
        win.do_drc()
        self.assertGreater(win._drc_panel.issue_count(), 0)
        win.reload()
        self.assertEqual(win._drc_panel.issue_count(), 0)

    def test_where_none_issue_does_not_crash_centerOn(self):
        win = self._open(_make_board_with_violation())
        # where=None の Issue を直接渡す → 何も起こらず例外も出ない
        iss = DRCIssue(kind="general", message="x", where=None, layer=None)
        win._on_drc_issue_selected(iss)  # 例外が出なければ OK

    def test_panel_rerun_signal_triggers_do_drc(self):
        win = self._open(_make_board_with_violation())
        # 直接ボタンを押した時と同じシグナル発火
        win._drc_panel.clear()
        self.assertEqual(win._drc_panel.issue_count(), 0)
        win._drc_panel.rerun_requested.emit()
        # do_drc が走り、違反が入る
        self.assertGreater(win._drc_panel.issue_count(), 0)


if __name__ == "__main__":
    unittest.main()
