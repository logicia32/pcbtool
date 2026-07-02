"""先送り#1: Log パネルの severity 判定 + WARN/ERROR 自動展開.

- _log_severity が status 文字列を info/warn/error に分類する
- info メッセージでは折りたたみのまま (auto-expand しない)
- warn/error メッセージで Log が自動展開され、行が着色される
- DRC 違反行 (issue 付き) は橙のまま & 自動展開する
- 一度展開したら info が来ても折りたたみに戻らない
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


def _board():
    b = P.Board("S8", stack=P.LayerStack.two_layer())
    b.outline = [(0, 0), (m(60, "mm"), 0),
                 (m(60, "mm"), m(40, "mm")), (0, m(40, "mm"))]
    b.grid = m(1, "mm")
    td = tempfile.mkdtemp(); path = Path(td) / "s8.pcb.json"
    io.save(b, str(path))
    return str(path)


class TestLogSeverity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def _win(self):
        from pcbtool.gui.app import MainWindow
        return MainWindow(_board())

    def test_classify(self):
        w = self._win()
        self.assertEqual(w._log_severity("Load failed: boom"), "error")
        self.assertEqual(w._log_severity("Unknown preset: foo"), "error")
        self.assertEqual(w._log_severity("Invalid value"), "error")
        self.assertEqual(w._log_severity("New Outline: discarded (fewer)"), "warn")
        self.assertEqual(w._log_severity("Delete: target not found"), "warn")
        self.assertEqual(w._log_severity("Applied rule preset: Standard"), "info")
        self.assertEqual(w._log_severity("Snap grid: 1000000 nm"), "info")
        # 無害な「何も起きなかった」系は info (auto-expand スパム回避)
        self.assertEqual(w._log_severity("Edit Outline: no changes"), "info")
        self.assertEqual(w._log_severity("No movement"), "info")

    def test_info_does_not_expand(self):
        w = self._win()
        self.assertFalse(w._log_expanded)
        w._log_append("Applied rule preset: Standard")
        self.assertFalse(w._log_expanded)

    def test_error_auto_expands(self):
        w = self._win()
        self.assertFalse(w._log_expanded)
        w._log_append("Load failed: bad file")
        self.assertTrue(w._log_expanded)
        # 行が ERROR 色で着色される
        item = w._log_list.item(w._log_list.count() - 1)
        self.assertEqual(item.foreground().color().name().lower(),
                         w._LOG_ERROR_COLOR.lower())

    def test_warn_auto_expands(self):
        w = self._win()
        w._log_append("New Outline: discarded (fewer than 2 vertices)")
        self.assertTrue(w._log_expanded)
        item = w._log_list.item(w._log_list.count() - 1)
        self.assertEqual(item.foreground().color().name().lower(),
                         w._LOG_WARN_COLOR.lower())

    def test_status_message_routes_through_severity(self):
        w = self._win()
        w.statusBar().showMessage("Load failed: via messageChanged")
        self.assertTrue(w._log_expanded)

    def test_drc_issue_row_stays_orange_and_expands(self):
        w = self._win()

        class _Issue:
            kind = "clearance"; layer = "top"
            message = "too close"; where = (1, 2)

        w._log_append("[clearance] top — too close", issue=_Issue())
        self.assertTrue(w._log_expanded)
        item = w._log_list.item(w._log_list.count() - 1)
        self.assertEqual(item.foreground().color().name().lower(),
                         w._LOG_DRC_COLOR.lower())
        # payload が残りクリックジャンプ可能
        from PySide6.QtCore import Qt
        self.assertIsNotNone(item.data(Qt.UserRole))

    def test_info_after_expand_does_not_collapse(self):
        w = self._win()
        w._log_append("Load failed: x")
        self.assertTrue(w._log_expanded)
        w._log_append("Snap grid: 1000000 nm")
        self.assertTrue(w._log_expanded)   # 展開維持

    def _fresh(self):
        """起動時 status 行を消してログを空にした window を返す."""
        w = self._win()
        w._log_list.clear()
        w._log_last_item = None
        w._log_last_msg = None
        return w

    def test_consecutive_duplicates_collapse(self):
        w = self._fresh()
        w._log_append("Selection cleared")
        w._log_append("Selection cleared")
        w._log_append("Selection cleared")
        # 3 回呼んでも 1 行、(×3) が付く
        self.assertEqual(w._log_list.count(), 1)
        self.assertIn("(×3)", w._log_list.item(0).text())

    def test_different_message_breaks_run(self):
        w = self._fresh()
        w._log_append("Selection cleared")
        w._log_append("Selection cleared")
        w._log_append("No movement")
        w._log_append("Selection cleared")   # run がリセットされ別行
        self.assertEqual(w._log_list.count(), 3)
        self.assertIn("(×2)", w._log_list.item(0).text())
        self.assertNotIn("(×", w._log_list.item(2).text())

    def test_drc_issue_rows_not_collapsed(self):
        w = self._fresh()

        class _Issue:
            kind = "clearance"; layer = "top"
            message = "too close"; where = (1, 2)

        # 同一文言でも issue 行は各行独立 (payload が個別)
        w._log_append("[clearance] top — too close", issue=_Issue())
        w._log_append("[clearance] top — too close", issue=_Issue())
        self.assertEqual(w._log_list.count(), 2)

    def test_duplicate_error_still_expands(self):
        w = self._fresh()
        w._log_append("Load failed: a")
        self.assertTrue(w._log_expanded)
        w._set_log_expanded(False)
        # 重複 error が来たら畳み込みでも再展開する
        w._log_append("Load failed: a")
        self.assertTrue(w._log_expanded)
        self.assertIn("(×2)", w._log_list.item(0).text())

    def test_collapse_survives_external_clear(self):
        # ログ全消去で末尾 item の C++ が死んでも、次の同一メッセージで
        # クラッシュせず新規行になる (dedup 状態リセット)
        w = self._fresh()
        w._log_append("Selection cleared")
        w._log_list.clear()                 # 状態はリセットせず item だけ破棄
        w._log_append("Selection cleared")  # 以前は RuntimeError の恐れ
        self.assertEqual(w._log_list.count(), 1)
        self.assertNotIn("(×", w._log_list.item(0).text())

    def _texts(self, w):
        return [w._log_list.item(i).text()
                for i in range(w._log_list.count())]

    def test_eviction_preserves_error_over_info_flood(self):
        w = self._fresh()
        w._LOG_MAX_ROWS = 5
        w._log_append("Load failed: keep me")     # 最古に error
        for i in range(20):                        # 大量の distinct info で溢れさせる
            w._log_append(f"Selected: U{i}")
        self.assertLessEqual(w._log_list.count(), 5)
        # error 行は info の洪水に押し出されず生き残る
        self.assertTrue(any("Load failed: keep me" in t for t in self._texts(w)))

    def test_eviction_fallback_drops_oldest_when_all_errors(self):
        w = self._fresh()
        w._LOG_MAX_ROWS = 3
        for i in range(6):
            w._log_append(f"Load failed: e{i}")    # 全部 error
        self.assertEqual(w._log_list.count(), 3)
        texts = self._texts(w)
        # 最古の error は落ち、最新は残る
        self.assertFalse(any("e0" in t for t in texts))
        self.assertTrue(any("e5" in t for t in texts))

    def test_toggle_still_works(self):
        w = self._win()
        self.assertFalse(w._log_expanded)
        w._toggle_log_expand()
        self.assertTrue(w._log_expanded)
        w._toggle_log_expand()
        self.assertFalse(w._log_expanded)


if __name__ == "__main__":
    unittest.main()
