"""NetClass + スコープ評価 + クラス別 DRC/Autoroute の単体テスト."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from pcbtool.pcb import (
    Board, LayerStack, Track, Via, NetClass, DesignRule, RuleKind,
    autoroute, run_drc, io as pcb_io,
)
from pcbtool.core import to_internal as ti


class TestNetClass(unittest.TestCase):
    def test_contains(self):
        c = NetClass(name="POWER", nets={"VCC", "VDD"})
        self.assertTrue(c.contains("VCC"))
        self.assertFalse(c.contains("SIG"))
        self.assertFalse(c.contains(""))

    def test_round_trip(self):
        c = NetClass(name="P", nets={"a", "b"}, description="d")
        d = c.to_dict()
        c2 = NetClass.from_dict(d)
        self.assertEqual(c2.name, "P")
        self.assertEqual(c2.nets, {"a", "b"})
        self.assertEqual(c2.description, "d")

    def test_board_lookup(self):
        b = Board(name="t")
        b.add_net_class(NetClass(name="POWER", nets={"VCC", "GND"}))
        b.add_net_class(NetClass(name="SIG", nets={"D0", "D1"}))
        self.assertEqual(b.net_class_of("VCC").name, "POWER")
        self.assertEqual(b.net_class_of("D0").name, "SIG")
        self.assertIsNone(b.net_class_of("UNKNOWN"))
        self.assertIsNone(b.net_class_of(""))

    def test_duplicate_name_rejected(self):
        from pcbtool.core import ValidationError
        b = Board(name="t")
        b.add_net_class(NetClass(name="POWER"))
        with self.assertRaises(ValidationError):
            b.add_net_class(NetClass(name="POWER"))

    def test_overlapping_nets_rejected(self):
        # 1 net = 1 class の不変条件: 既存クラスに属するネットを別クラスへ
        # 追加しようとすると拒否される（DRC 解決の決定性確保）
        from pcbtool.core import ValidationError
        b = Board(name="t")
        b.add_net_class(NetClass(name="POWER", nets={"VCC", "GND"}))
        with self.assertRaises(ValidationError):
            b.add_net_class(NetClass(name="ANALOG", nets={"VCC", "AGND"}))
        # 失敗したクラスは追加されていない
        self.assertEqual(len(b.net_classes), 1)

    def test_json_load_validates_overlap(self):
        # JSON で重複ネットを含む net_classes を読もうとしても弾く
        from pcbtool.core import ValidationError
        d = pcb_io.to_dict(Board(name="t"))
        d["net_classes"] = [
            {"name": "A", "nets": ["VCC"], "description": ""},
            {"name": "B", "nets": ["VCC"], "description": ""},   # 重複
        ]
        with self.assertRaises(ValidationError):
            pcb_io.from_dict(d)


class TestRuleScope(unittest.TestCase):
    def test_all_only_default(self):
        b = Board(name="t")
        # default_rules には WIDTH "all" が入っている
        r = b.rule(RuleKind.WIDTH)
        self.assertIsNotNone(r)
        self.assertEqual(r.scope, "all")

    def test_specificity_order_net_beats_class(self):
        b = Board(name="t")
        b.add_net_class(NetClass(name="POWER", nets={"VCC"}))
        # 重ね合わせ: all=10mil, net_class=20mil, net=30mil
        b.rules = [
            DesignRule(RuleKind.WIDTH, min=ti(10, "mil"), scope="all"),
            DesignRule(RuleKind.WIDTH, min=ti(20, "mil"), scope="net_class:POWER"),
            DesignRule(RuleKind.WIDTH, min=ti(30, "mil"), scope="net:VCC"),
        ]
        # VCC (POWER メンバ) → net 個別が勝つ
        self.assertEqual(b.rule(RuleKind.WIDTH, net="VCC").min, ti(30, "mil"))
        # POWER の他ネット (GND) → net_class が当たる（rule に scope の指定なし）
        b.net_class("POWER").nets.add("GND")
        self.assertEqual(b.rule(RuleKind.WIDTH, net="GND").min, ti(20, "mil"))
        # 任意の SIG ネット → all
        self.assertEqual(b.rule(RuleKind.WIDTH, net="SIG").min, ti(10, "mil"))

    def test_layer_scope(self):
        b = Board(name="t")
        b.rules = [
            DesignRule(RuleKind.WIDTH, min=ti(10, "mil"), scope="all"),
            DesignRule(RuleKind.WIDTH, min=ti(15, "mil"), scope="layer:top"),
        ]
        self.assertEqual(b.rule(RuleKind.WIDTH, layer="top").min, ti(15, "mil"))
        self.assertEqual(b.rule(RuleKind.WIDTH, layer="bottom").min, ti(10, "mil"))

    def test_unknown_scope_ignored(self):
        b = Board(name="t")
        b.rules = [
            DesignRule(RuleKind.WIDTH, min=ti(10, "mil"), scope="all"),
            DesignRule(RuleKind.WIDTH, min=ti(99, "mil"), scope="future:something"),
        ]
        # 未知スコープは無視 → all のみが効く
        self.assertEqual(b.rule(RuleKind.WIDTH).min, ti(10, "mil"))


class TestDRCWithNetClass(unittest.TestCase):
    def _board_with_pow_class(self):
        b = Board(name="t", stack=LayerStack.two_layer())
        b.add_net_class(NetClass(name="POWER", nets={"VCC"}))
        b.rules = [
            DesignRule(RuleKind.WIDTH, min=ti(10, "mil"), scope="all"),
            DesignRule(RuleKind.WIDTH, min=ti(25, "mil"), scope="net_class:POWER"),
            DesignRule(RuleKind.CLEARANCE, min=ti(10, "mil"), scope="all"),
        ]
        return b

    def test_power_net_width_check_uses_class_rule(self):
        b = self._board_with_pow_class()
        # 15mil 幅の VCC は POWER 25mil min を満たさない → 違反
        b.add(Track(start=(0, 0), end=(ti(10, "mm"), 0),
                    width=ti(15, "mil"), layer="top", net="VCC"))
        # 15mil 幅の SIG は all=10mil の min を満たす → 違反なし
        b.add(Track(start=(0, ti(1, "mm")), end=(ti(10, "mm"), ti(1, "mm")),
                    width=ti(15, "mil"), layer="top", net="SIG"))
        issues = run_drc(b)
        widths = [i for i in issues if i.kind == "min_width"]
        self.assertEqual(len(widths), 1, f"got: {[str(x) for x in widths]}")
        self.assertIn("net_class:POWER", widths[0].message)


class TestAutorouteWithNetClass(unittest.TestCase):
    def test_power_net_gets_wider_track(self):
        b = Board(name="t", stack=LayerStack.two_layer())
        b.add_net_class(NetClass(name="POWER", nets={"VCC"}))
        b.rules = [
            DesignRule(RuleKind.WIDTH, min=ti(8, "mil"),
                       preferred=ti(10, "mil"), scope="all"),
            DesignRule(RuleKind.WIDTH, min=ti(20, "mil"),
                       preferred=ti(30, "mil"), scope="net_class:POWER"),
            DesignRule(RuleKind.CLEARANCE, min=ti(10, "mil"), scope="all"),
        ]
        # 2 つのネット: VCC (POWER) と SIG (普通) を 2 ペアの "端子" として置く
        # 単純化のため pad を持たず Track 既存ネットだけで autoroute の幅を見る
        # 端子は座標として登録するため、netごとに 2 つの Via をダミー端点として置く
        b.add(Via(at=(0, 0), diameter=ti(28, "mil"), hole=ti(16, "mil"),
                  from_layer="top", to_layer="bottom", net="VCC"))
        b.add(Via(at=(ti(20, "mm"), 0), diameter=ti(28, "mil"), hole=ti(16, "mil"),
                  from_layer="top", to_layer="bottom", net="VCC"))
        b.add(Via(at=(0, ti(10, "mm")), diameter=ti(28, "mil"), hole=ti(16, "mil"),
                  from_layer="top", to_layer="bottom", net="SIG"))
        b.add(Via(at=(ti(20, "mm"), ti(10, "mm")), diameter=ti(28, "mil"),
                  hole=ti(16, "mil"), from_layer="top", to_layer="bottom",
                  net="SIG"))
        autoroute(b)
        tracks = b.of_kind("track")
        widths_vcc = {t.width for t in tracks if t.net == "VCC"}
        widths_sig = {t.width for t in tracks if t.net == "SIG"}
        # VCC は POWER 既定 30mil、SIG は all 既定 10mil
        self.assertIn(ti(30, "mil"), widths_vcc, f"VCC tracks: {widths_vcc}")
        self.assertIn(ti(10, "mil"), widths_sig, f"SIG tracks: {widths_sig}")


class TestJSONRoundTrip(unittest.TestCase):
    def test_netclass_persisted(self):
        b = Board(name="t")
        b.add_net_class(NetClass(name="POWER", nets={"VCC", "GND"},
                                 description="power rails"))
        b.rules.append(
            DesignRule(RuleKind.WIDTH, min=ti(20, "mil"), scope="net_class:POWER"))
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "t.pcb.json"
            pcb_io.save(b, p)
            b2 = pcb_io.load(p)
        self.assertEqual(len(b2.net_classes), 1)
        self.assertEqual(b2.net_class("POWER").nets, {"VCC", "GND"})
        self.assertEqual(b2.net_class("POWER").description, "power rails")
        # スコープ付きルールも保持
        r = b2.rule(RuleKind.WIDTH, net="VCC")
        self.assertEqual(r.min, ti(20, "mil"))

    def test_old_json_without_netclasses(self):
        # 旧フォーマット互換: net_classes フィールドが無くても読める
        b = Board(name="t")
        d = pcb_io.to_dict(b)
        d.pop("net_classes")
        b2 = pcb_io.from_dict(d)
        self.assertEqual(b2.net_classes, [])


if __name__ == "__main__":
    unittest.main()
