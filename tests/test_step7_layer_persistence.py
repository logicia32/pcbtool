"""Step 7: レイヤチップ可視性の永続化テスト.

シーン再構築で _layer_chips の prev が引き継ぐのは既存層のみ.
一旦 scene_layers() から消えた層は prev からも消えるため OFF 状態が失われる.
Step 7 で導入する _layer_visibility (永続辞書) は層が消えても状態を保持し、
後で層が再登場したときに OFF を復元する.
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


def _board_with_top_track():
    b = P.Board("S7", stack=P.LayerStack.two_layer())
    b.outline = [(0, 0), (m(60, "mm"), 0),
                 (m(60, "mm"), m(40, "mm")), (0, m(40, "mm"))]
    b.grid = m(1, "mm")
    b.add(P.Track(layer="top", net="OUT", width=m(8, "mil"),
                  start=(m(5, "mm"), m(5, "mm")),
                  end=(m(15, "mm"), m(5, "mm"))))
    td = tempfile.mkdtemp(); path = Path(td) / "s7.pcb.json"
    io.save(b, str(path))
    return str(path)


def _strip_top(path):
    b = io.load(path)
    b.objects = [o for o in b.objects
                 if not (hasattr(o, "layer") and o.layer == "top")]
    io.save(b, path)


def _add_top_track(path):
    b = io.load(path)
    b.add(P.Track(layer="top", net="X", width=m(8, "mil"),
                  start=(m(20, "mm"), m(5, "mm")),
                  end=(m(30, "mm"), m(5, "mm"))))
    io.save(b, path)


class TestLayerVisibilityPersistsReload(unittest.TestCase):
    """既存のシナリオ: reload しても OFF 状態が引き継がれる (回帰防止)."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_top_off_survives_reload(self):
        from pcbtool.gui.app import MainWindow
        path = _board_with_top_track()
        win = MainWindow(path)
        self.assertIn("top", win._layer_chips)
        win._layer_chips["top"].setChecked(False)
        self.assertFalse(bool(win._layer_chips["top"].property("lyr_on")))
        win.reload()
        self.assertIn("top", win._layer_chips)
        self.assertFalse(bool(win._layer_chips["top"].property("lyr_on")))


class TestLayerVisibilityPersistsThroughDisappear(unittest.TestCase):
    """Step 7 の新シナリオ: 層が一旦 scene から消えても OFF 状態を保持."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_top_off_reappears_off_after_disappear(self):
        from pcbtool.gui.app import MainWindow
        path = _board_with_top_track()
        win = MainWindow(path)
        win._layer_chips["top"].setChecked(False)

        _strip_top(path)
        win.reload()
        # top 層は完全に消えるのでチップも無い
        self.assertNotIn("top", win._layer_chips)
        # ただし永続辞書には残っている
        self.assertEqual(win._layer_visibility.get("top"), False)

        _add_top_track(path)
        win.reload()
        # チップ再登場 → 永続辞書から OFF を復元
        self.assertIn("top", win._layer_chips)
        self.assertFalse(bool(win._layer_chips["top"].property("lyr_on")),
                         "top should reappear OFF (persistent state lost)")

    def test_user_toggle_updates_persistent_dict(self):
        """ユーザのチップ toggle が _layer_visibility に反映される."""
        from pcbtool.gui.app import MainWindow
        path = _board_with_top_track()
        win = MainWindow(path)
        # 初期 ON → 辞書に記録は不要 (default)
        # OFF にする
        win._layer_chips["top"].setChecked(False)
        self.assertEqual(win._layer_visibility.get("top"), False)
        # 再度 ON
        win._layer_chips["top"].setChecked(True)
        self.assertEqual(win._layer_visibility.get("top"), True)


class TestNewLayerUsesDefault(unittest.TestCase):
    """ユーザが触ったことのない層は永続辞書に無いのでデフォルトに従う."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def test_brand_new_layer_default_visibility(self):
        from pcbtool.gui.app import MainWindow
        path = _board_with_top_track()
        win = MainWindow(path)
        self.assertNotIn("top", win._layer_visibility)
        # top のデフォルトは ON
        self.assertTrue(bool(win._layer_chips["top"].property("lyr_on")))


if __name__ == "__main__":
    unittest.main()
