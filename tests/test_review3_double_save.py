"""Stage 3 デザインレビューの回帰テスト.

`open_board_props` と `place_holes_at_corners` は以前、明示 `io.save` と
`_rebuild_scene_after_edit`(内部でも save) で **1 操作 2 回保存** していた。
QFileSystemWatcher が 2 イベントを出すと、1 回分しか抑止しない
`_suppress_reload` を擦り抜けて余計な `reload()` が走り得る (シーン再構築 +
選択喪失)。修正後は **1 操作 = io.save 1 回**、履歴は 1 件であることを固定する。
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pcbtool import pcb as P
from pcbtool.core import to_internal as m
from pcbtool.pcb import io


def _board_path():
    b = P.Board("DS", stack=P.LayerStack.two_layer())
    b.outline = [(0, 0), (m(60, "mm"), 0),
                 (m(60, "mm"), m(40, "mm")), (0, m(40, "mm"))]
    b.grid = m(1, "mm")
    td = tempfile.mkdtemp()
    path = Path(td) / "ds.pcb.json"
    io.save(b, str(path))
    return str(path)


class _FakeBoardPropsDialog:
    """exec() は常に Accepted、values() は与えた dict を返すダミーダイアログ."""

    Accepted = 1  # QDialog.Accepted は 1

    def __init__(self, values):
        self._values = values

    def __call__(self, board, parent=None, unit="mm"):
        return self

    def exec(self):
        return 1

    def values(self):
        return dict(self._values)


class TestSingleSave(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def _win(self):
        from pcbtool.gui.app import MainWindow
        return MainWindow(_board_path())

    def _history_rows(self, win):
        p = Path(win._history.path)
        if not p.exists():
            return []
        return [json.loads(ln) for ln in p.read_text().splitlines() if ln.strip()]

    def test_place_holes_at_corners_saves_once(self):
        win = self._win()
        with mock.patch("pcbtool.pcb.io.save", wraps=io.save) as msave:
            win.place_holes_at_corners()
            # 1 操作で io.save はちょうど 1 回 (以前は 2 回)
            self.assertEqual(msave.call_count, 1)
        rows = [r for r in self._history_rows(win) if r["op"] == "place_hole"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["count"], 4)
        self.assertEqual(rows[0]["where"], "corners")

    def test_board_props_saves_once(self):
        win = self._win()
        fake = _FakeBoardPropsDialog({
            "outline_width": m(0.2, "mm"),
            "visible_grid_fine": m(1, "mm"),
            "visible_grid_coarse": m(5, "mm"),
            "grid_style": "dots",
        })
        with mock.patch("pcbtool.gui.board_props.BoardPropsDialog", fake), \
                mock.patch("pcbtool.pcb.io.save", wraps=io.save) as msave:
            win.open_board_props()
            self.assertEqual(msave.call_count, 1)
        rows = [r for r in self._history_rows(win) if r["op"] == "board_props"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["grid_style"], "dots")

    def test_board_props_rejected_does_not_save_or_record(self):
        win = self._win()

        class _Rejected(_FakeBoardPropsDialog):
            def exec(self):
                return 0  # QDialog.Rejected

        with mock.patch("pcbtool.gui.board_props.BoardPropsDialog",
                        _Rejected({})), \
                mock.patch("pcbtool.pcb.io.save", wraps=io.save) as msave:
            win.open_board_props()
            self.assertEqual(msave.call_count, 0)
        self.assertEqual(
            [r for r in self._history_rows(win) if r["op"] == "board_props"], [])


if __name__ == "__main__":
    unittest.main()
