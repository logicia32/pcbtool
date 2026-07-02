"""ルールプリセット (Phase 5) のテスト.

- rules.py: preset_standard/fine/high_voltage が新インスタンスを返すこと
- apply_preset: scope=="all" のルールだけ置換し、個別 scope は維持すること
- GUI: ComboBox → apply_preset → 保存 まで通ること、編集モード中は拒否されること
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
from pcbtool.pcb.rules import (
    RuleKind, DesignRule,
    preset_standard, preset_fine, preset_high_voltage,
    PRESETS, apply_preset, default_rules,
)


def _by_kind(rules, kind):
    for r in rules:
        if r.kind == kind and (r.scope or "all") == "all":
            return r
    return None


class TestPresets(unittest.TestCase):
    def test_standard_values(self):
        rs = preset_standard()
        clr = _by_kind(rs, RuleKind.CLEARANCE)
        wid = _by_kind(rs, RuleKind.WIDTH)
        self.assertEqual(clr.min, m(10, "mil"))
        self.assertEqual(wid.min, m(8, "mil"))
        self.assertEqual(wid.preferred, m(10, "mil"))

    def test_fine_is_tighter_than_standard(self):
        s = preset_standard(); f = preset_fine()
        self.assertLess(_by_kind(f, RuleKind.CLEARANCE).min,
                        _by_kind(s, RuleKind.CLEARANCE).min)
        self.assertLess(_by_kind(f, RuleKind.WIDTH).min,
                        _by_kind(s, RuleKind.WIDTH).min)

    def test_high_voltage_is_looser_than_standard(self):
        s = preset_standard(); h = preset_high_voltage()
        self.assertGreater(_by_kind(h, RuleKind.CLEARANCE).min,
                           _by_kind(s, RuleKind.CLEARANCE).min)
        # standard は EDGE_CLEARANCE を持たない (DRC 既定に任せる)
        # ので存在比較ではなく、high_voltage が明示値を持つことだけ確認
        self.assertIsNotNone(_by_kind(h, RuleKind.EDGE_CLEARANCE))
        self.assertIsNone(_by_kind(s, RuleKind.EDGE_CLEARANCE))

    def test_preset_returns_fresh_instances(self):
        # 共有ミュータブル回避: 呼ぶ度に違う list
        a = preset_standard(); b = preset_standard()
        self.assertIsNot(a, b)
        self.assertIsNot(a[0], b[0])

    def test_default_rules_is_standard(self):
        self.assertEqual([(r.kind, r.min) for r in default_rules()],
                         [(r.kind, r.min) for r in preset_standard()])

    def test_presets_dict_keys(self):
        self.assertEqual(set(PRESETS.keys()),
                         {"standard", "fine", "high_voltage"})
        for _label, fn in PRESETS.values():
            self.assertTrue(callable(fn))


class TestApplyPreset(unittest.TestCase):
    def test_replaces_all_scoped_rules(self):
        before = preset_standard()
        after = apply_preset(before, "fine")
        # CLEARANCE は fine 値 (6mil) に置換されている
        self.assertEqual(_by_kind(after, RuleKind.CLEARANCE).min,
                         m(6, "mil"))

    def test_preserves_per_net_rules(self):
        rules = preset_standard()
        # ネット個別の厳しい clearance を追加
        rules.append(DesignRule(RuleKind.CLEARANCE, min=m(30, "mil"),
                                scope="net:HV"))
        after = apply_preset(rules, "fine")
        per_net = [r for r in after
                   if r.scope == "net:HV" and r.kind == RuleKind.CLEARANCE]
        self.assertEqual(len(per_net), 1)
        self.assertEqual(per_net[0].min, m(30, "mil"))
        # all スコープ側は fine に置き換わっている
        self.assertEqual(_by_kind(after, RuleKind.CLEARANCE).min,
                         m(6, "mil"))

    def test_unknown_preset_raises(self):
        with self.assertRaises(ValueError):
            apply_preset([], "no_such_preset")

    def test_apply_preset_does_not_mutate_input(self):
        before = preset_standard()
        before_clr = _by_kind(before, RuleKind.CLEARANCE).min
        apply_preset(before, "high_voltage")
        # 元のリストは変わらない
        self.assertEqual(_by_kind(before, RuleKind.CLEARANCE).min, before_clr)


def _make_board_file():
    b = P.Board("B", stack=P.LayerStack.two_layer())
    b.outline = [(0, 0), (m(2000), 0),
                 (m(2000), m(1500)), (0, m(1500))]
    td = tempfile.mkdtemp()
    path = Path(td) / "test.pcb.json"
    io.save(b, str(path))
    return str(path)


class TestPresetGUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def _open(self, path):
        from pcbtool.gui.app import MainWindow
        return MainWindow(path)

    def test_combo_has_presets(self):
        win = self._open(_make_board_file())
        ids = [win._preset_combo.itemData(i)
               for i in range(win._preset_combo.count())]
        self.assertIn("standard", ids)
        self.assertIn("fine", ids)
        self.assertIn("high_voltage", ids)
        # 先頭は無選択用
        self.assertIsNone(ids[0])

    def test_apply_preset_updates_rules_and_saves(self):
        path = _make_board_file()
        win = self._open(path)
        win.apply_preset("fine")
        # in-memory も更新されている
        clr = _by_kind(win.board.rules, RuleKind.CLEARANCE)
        self.assertEqual(clr.min, m(6, "mil"))
        # ファイルに保存されている
        reloaded = io.load(path)
        clr2 = _by_kind(reloaded.rules, RuleKind.CLEARANCE)
        self.assertEqual(clr2.min, m(6, "mil"))

    def test_apply_preset_rejects_unknown(self):
        win = self._open(_make_board_file())
        before = list(win.board.rules)
        win.apply_preset("no_such")
        # ルール変わらず
        self.assertEqual(len(win.board.rules), len(before))

    def test_apply_preset_blocked_during_edit(self):
        win = self._open(_make_board_file())
        win.toggle_outline_edit()
        before_clr = _by_kind(win.board.rules, RuleKind.CLEARANCE).min
        win.apply_preset("high_voltage")
        # 外形編集中なので変更されないはず
        self.assertEqual(_by_kind(win.board.rules, RuleKind.CLEARANCE).min,
                         before_clr)
        win.on_escape()

    def test_combo_selection_triggers_apply_and_resets(self):
        win = self._open(_make_board_file())
        # standard を選ぶ
        for i in range(win._preset_combo.count()):
            if win._preset_combo.itemData(i) == "high_voltage":
                win._preset_combo.setCurrentIndex(i)
                break
        clr = _by_kind(win.board.rules, RuleKind.CLEARANCE)
        self.assertEqual(clr.min, m(20, "mil"))
        # 適用後に先頭 (無選択) に戻る
        self.assertEqual(win._preset_combo.currentIndex(), 0)


if __name__ == "__main__":
    unittest.main()
