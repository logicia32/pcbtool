"""先送り#2: 軽量操作履歴 (history.jsonl) のテスト.

OpHistory は Qt 非依存なので大半は GUI なしで検証できる。最後に GUI 統合
テスト 1 本で「実際の操作 → history.jsonl に追記される」ことを確認する。
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from pcbtool.gui.op_history import OpHistory, history_path_for


class _FixedClock:
    """決定論的な時計 (呼ぶ度に 1 秒進む)."""

    def __init__(self):
        self._t = datetime(2026, 5, 30, 12, 0, 0)

    def __call__(self):
        t = self._t
        self._t = t + timedelta(seconds=1)
        return t


class TestHistoryPath(unittest.TestCase):
    def test_pcb_json(self):
        self.assertTrue(
            history_path_for("/x/divider.pcb.json").endswith("/divider.history.jsonl"))

    def test_schem_json(self):
        self.assertTrue(
            history_path_for("/x/foo.schem.json").endswith("/foo.history.jsonl"))

    def test_plain_json(self):
        self.assertTrue(
            history_path_for("/x/bar.json").endswith("/bar.history.jsonl"))

    def test_dotted_base_preserved(self):
        # base 名にドットがあっても board 拡張子だけを剥がす
        self.assertTrue(
            history_path_for("/x/my.board.pcb.json").endswith("/my.board.history.jsonl"))


class TestOpHistoryRecord(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.board = str(Path(self.td) / "b.pcb.json")

    def _lines(self, h):
        with open(h.path, encoding="utf-8") as f:
            return [json.loads(ln) for ln in f if ln.strip()]

    def test_append_creates_file_with_jsonl(self):
        h = OpHistory(self.board, clock=_FixedClock())
        self.assertTrue(h.record("place_component", designator="U1"))
        self.assertTrue(h.record("move", dx=100, dy=0))
        rows = self._lines(h)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["op"], "place_component")
        self.assertEqual(rows[0]["designator"], "U1")
        self.assertEqual(rows[1]["op"], "move")
        self.assertEqual(rows[1]["dx"], 100)
        # ts は ISO8601 秒精度
        self.assertEqual(rows[0]["ts"], "2026-05-30T12:00:00")
        self.assertEqual(rows[1]["ts"], "2026-05-30T12:00:01")

    def test_disabled_is_noop(self):
        h = OpHistory(self.board, clock=_FixedClock(), enabled=False)
        self.assertFalse(h.record("place_component", designator="U1"))
        self.assertFalse(Path(h.path).exists())

    def test_unicode_preserved(self):
        h = OpHistory(self.board, clock=_FixedClock())
        h.record("note", text="抵抗を配置")
        self.assertIn("抵抗", Path(h.path).read_text(encoding="utf-8"))

    def test_rotation_caps_size_and_keeps_one_backup(self):
        # 小さな上限で多数 record → 本体は上限付近に保たれ、.1 退避が生まれる
        h = OpHistory(self.board, clock=_FixedClock(), max_bytes=300)
        for i in range(200):
            h.record("move", dx=i, dy=i)
        backup = Path(h.path + ".1")
        self.assertTrue(backup.exists())                 # 1 世代退避された
        self.assertLessEqual(Path(h.path).stat().st_size, 300 + 200)  # 本体は上限付近
        # 本体・退避とも壊れていない (全行が valid JSON)
        for p in (Path(h.path), backup):
            for ln in p.read_text(encoding="utf-8").splitlines():
                if ln.strip():
                    json.loads(ln)

    def test_rotation_disabled(self):
        h = OpHistory(self.board, clock=_FixedClock(), max_bytes=None)
        for i in range(100):
            h.record("move", dx=i, dy=i)
        self.assertFalse(Path(h.path + ".1").exists())   # 退避は起きない
        self.assertEqual(len(self._lines(h)), 100)

    def test_non_serializable_field_is_swallowed(self):
        # JSON 化できないフィールドが来ても例外を投げず False を返す
        h = OpHistory(self.board, clock=_FixedClock())
        self.assertFalse(h.record("weird", obj=object()))
        # 後続の正常 record は問題なく書ける (ファイルが壊れていない)
        self.assertTrue(h.record("move", dx=1, dy=2))
        self.assertEqual(len(self._lines(h)), 1)

    def test_oswrite_failure_is_swallowed(self):
        # 書き込めないパス (ディレクトリを history パスに見せかける) でも例外を投げない
        bad_dir = Path(self.td) / "x.history.jsonl"
        bad_dir.mkdir()
        h = OpHistory(str(Path(self.td) / "x.pcb.json"), clock=_FixedClock())
        self.assertFalse(h.record("move", dx=1, dy=1))


class TestGuiIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def _board_path(self):
        from pcbtool import pcb as P
        from pcbtool.core import to_internal as m
        from pcbtool.pcb import io
        b = P.Board("H", stack=P.LayerStack.two_layer())
        b.outline = [(0, 0), (m(60, "mm"), 0),
                     (m(60, "mm"), m(40, "mm")), (0, m(40, "mm"))]
        b.grid = m(1, "mm")
        td = tempfile.mkdtemp(); path = Path(td) / "h.pcb.json"
        io.save(b, str(path))
        return str(path)

    def test_place_component_records_history(self):
        from pcbtool.gui.app import MainWindow
        path = self._board_path()
        win = MainWindow(path)
        # 適当なフットプリントを 1 つ選んで配置
        name = sorted(win._library.footprints)[0]
        win.start_place_component(name)
        win._place_component_at((10_000_000, 10_000_000))
        hpath = Path(win._history.path)
        self.assertTrue(hpath.exists())
        rows = [json.loads(ln) for ln in hpath.read_text().splitlines() if ln.strip()]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["op"], "place_component")
        self.assertEqual(rows[0]["footprint"], name)
        self.assertIn("designator", rows[0])

    def test_settings_ops_recorded(self):
        from pcbtool.gui.app import MainWindow
        from pcbtool.core import to_internal as m
        win = MainWindow(self._board_path())
        win.set_grid(m(1, "mm"))
        win.set_visible_grid(m(1, "mm"), m(5, "mm"), style="dots")
        rows = [json.loads(ln) for ln in
                Path(win._history.path).read_text().splitlines() if ln.strip()]
        ops = [r["op"] for r in rows]
        self.assertIn("set_grid", ops)
        self.assertIn("set_visible_grid", ops)
        grid_row = next(r for r in rows if r["op"] == "set_grid")
        self.assertEqual(grid_row["grid_nm"], m(1, "mm"))


if __name__ == "__main__":
    unittest.main()
