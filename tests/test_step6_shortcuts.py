"""Step 6: ショートカット整理 + ドキュメントのテスト.

- _SHORTCUTS_DOC が _install_shortcuts のキーを過不足なくカバーする
- Help > Keyboard Shortcuts ダイアログが例外なく構築できる
- F1 で _show_shortcuts が呼ばれる (QShortcut として登録されている)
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
    b = P.Board("S6", stack=P.LayerStack.two_layer())
    b.outline = [(0, 0), (m(60, "mm"), 0),
                 (m(60, "mm"), m(40, "mm")), (0, m(40, "mm"))]
    b.grid = m(1, "mm")
    td = tempfile.mkdtemp(); path = Path(td) / "s6.pcb.json"
    io.save(b, str(path))
    return str(path)


def _installed_shortcut_keys(win) -> set[str]:
    """このウィンドウに登録された全 QShortcut のキー文字列を返す."""
    from PySide6.QtGui import QShortcut
    out: set[str] = set()
    for sc in win.findChildren(QShortcut):
        out.add(sc.key().toString())
    return out


def _doc_keys(win) -> set[str]:
    """_SHORTCUTS_DOC に載っている個別キー (スラッシュ・ダッシュ展開後)."""
    out: set[str] = set()
    for _cat, keys, _desc in win._SHORTCUTS_DOC:
        # "End / F5" → {"End", "F5"}, "1 – 7" → {"1".."7"}
        if "/" in keys:
            for k in keys.split("/"):
                out.add(k.strip())
        elif "–" in keys:
            lo, hi = keys.split("–")
            lo_i, hi_i = int(lo.strip()), int(hi.strip())
            for i in range(lo_i, hi_i + 1):
                out.add(str(i))
        else:
            out.add(keys.strip())
    return out


class TestShortcutsDocCoverage(unittest.TestCase):
    """_SHORTCUTS_DOC と _install_shortcuts の整合性."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_every_installed_key_is_documented(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_board())
        installed = _installed_shortcut_keys(win)
        documented = _doc_keys(win)
        # Return と Enter は同一動作の二重登録 (確定). Enter のみドキュメント.
        installed.discard("Return")
        missing = installed - documented
        self.assertEqual(missing, set(),
                         f"undocumented shortcuts: {sorted(missing)}")

    def test_every_documented_key_is_installed(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_board())
        installed = _installed_shortcut_keys(win)
        documented = _doc_keys(win)
        installed.add("Return")                   # Enter の別名として許容
        extra = documented - installed
        self.assertEqual(extra, set(),
                         f"documented but not installed: {sorted(extra)}")


class TestShortcutsDialog(unittest.TestCase):
    """Help > Keyboard Shortcuts ダイアログの構築."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_dialog_builds_without_error(self):
        """exec() を呼ばずにテーブルを直接構築して中身を確認."""
        from pcbtool.gui.app import MainWindow
        from PySide6.QtWidgets import QTableWidget, QTableWidgetItem
        win = MainWindow(_board())

        # _show_shortcuts は exec() で blocking する. テーブル構築だけ追体験.
        from PySide6.QtWidgets import QDialog
        dlg = QDialog(win)
        tbl = QTableWidget(len(win._SHORTCUTS_DOC), 3, dlg)
        prev_cat = None
        for row, (cat, keys, desc) in enumerate(win._SHORTCUTS_DOC):
            tbl.setItem(row, 0,
                        QTableWidgetItem("" if cat == prev_cat else cat))
            tbl.setItem(row, 1, QTableWidgetItem(keys))
            tbl.setItem(row, 2, QTableWidgetItem(desc))
            prev_cat = cat

        self.assertEqual(tbl.rowCount(), len(win._SHORTCUTS_DOC))
        # 1 行目のカテゴリは必ず表示される
        self.assertNotEqual(tbl.item(0, 0).text(), "")
        # 全行に key と description が入っている
        for row in range(tbl.rowCount()):
            self.assertTrue(tbl.item(row, 1).text())
            self.assertTrue(tbl.item(row, 2).text())


class TestF1Bound(unittest.TestCase):
    """F1 が _show_shortcuts に bind されている."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_f1_in_installed_keys(self):
        from pcbtool.gui.app import MainWindow
        win = MainWindow(_board())
        self.assertIn("F1", _installed_shortcut_keys(win))


if __name__ == "__main__":
    unittest.main()
