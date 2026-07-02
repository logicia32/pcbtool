"""シンボリック DSL (ChipModel) と PinGroup のテスト。"""
import unittest

from pcbtool import dsl
from pcbtool.chips import (ChipModel, PinGroup,
                            FT232RL, LM324, NE555, ATMEGA328P)


class TestChipModel(unittest.TestCase):
    def test_single_pad_returns_str(self):
        self.assertEqual(NE555.pad_names("VCC"), ["8"])
        self.assertEqual(NE555.pad_names("OUT"), ["3"])

    def test_multi_pad_returns_list(self):
        self.assertEqual(FT232RL.pad_names("GND"), ["7", "18", "21"])

    def test_int_normalized_to_str(self):
        # 定義は int でも内部は str (DIP のピン番号など)
        self.assertIsInstance(NE555.pins["VCC"], str)
        self.assertEqual(NE555.pins["VCC"], "8")

    def test_has(self):
        self.assertTrue(FT232RL.has("VCC"))
        self.assertTrue(FT232RL.has("USBDP"))
        self.assertFalse(FT232RL.has("NOTAPIN"))

    def test_invalid_pin_value_rejected(self):
        with self.assertRaises(TypeError):
            ChipModel(name="X", footprint="Y", pins={"VCC": 3.14})

    def test_frozen(self):
        with self.assertRaises(Exception):    # FrozenInstanceError
            FT232RL.name = "X"

    def test_alias_pins(self):
        # ATmega328P は MOSI=PB3 のように 1 パッドが複数の論理名を持つ
        self.assertEqual(ATMEGA328P.pad_names("MOSI"),
                         ATMEGA328P.pad_names("PB3"))


class TestPartHandleAttr(unittest.TestCase):
    def test_logical_name_returns_pinhandle(self):
        c = dsl.Circuit("T")
        u1 = c.add_chip("U1", NE555, at_mm=(10, 10))
        ph = u1.VCC
        self.assertEqual(ph.designator, "U1")
        self.assertEqual(ph.pin_name, "8")

    def test_logical_name_multi_returns_pingroup(self):
        c = dsl.Circuit("T")
        u1 = c.add_chip("U1", FT232RL, at_mm=(10, 10))
        g = u1.GND
        self.assertIsInstance(g, PinGroup)
        self.assertEqual(len(g), 3)
        self.assertEqual(sorted(p.pin_name for p in g), ["18", "21", "7"])

    def test_subscript_logical_name(self):
        # u1["VCC"] も使える (キーが論理名の場合)
        c = dsl.Circuit("T")
        u1 = c.add_chip("U1", NE555, at_mm=(10, 10))
        self.assertEqual(u1["VCC"].pin_name, "8")

    def test_subscript_numeric_still_works(self):
        # 数値添字は ChipModel に依らず素のピン名として動く
        c = dsl.Circuit("T")
        u1 = c.add_chip("U1", NE555, at_mm=(10, 10))
        self.assertEqual(u1[3].pin_name, "3")

    def test_unknown_pin_raises(self):
        c = dsl.Circuit("T")
        u1 = c.add_chip("U1", NE555, at_mm=(10, 10))
        with self.assertRaises(AttributeError):
            u1.NONEXISTENT

    def test_part_without_chip_model(self):
        # 旧 API (fp= 指定) で追加した part は属性アクセス不可
        c = dsl.Circuit("T")
        u1 = c.add("U1", fp="C0603", at_mm=(10, 10))
        self.assertIsNone(u1.model)
        with self.assertRaises(AttributeError):
            u1.VCC


class TestNetIntegration(unittest.TestCase):
    def test_net_expands_pingroup(self):
        c = dsl.Circuit("T")
        u1 = c.add_chip("U1", FT232RL, at_mm=(10, 10))
        c.net("GND", u1.GND)        # 3 パッド入る
        self.assertEqual(sorted(c._nets["GND"]),
                         [("U1", "18"), ("U1", "21"), ("U1", "7")])

    def test_net_mixes_pinhandle_and_pingroup(self):
        c = dsl.Circuit("T")
        u1 = c.add_chip("U1", FT232RL, at_mm=(10, 10))
        u2 = c.add_chip("U2", LM324, at_mm=(40, 10))
        c.net("GND", u1.GND, u2.GND, ("J1", "5"))
        nets = sorted(c._nets["GND"])
        self.assertIn(("U1", "7"), nets)
        self.assertIn(("U2", "11"), nets)
        self.assertIn(("J1", "5"), nets)

    def test_add_chip_rejects_non_chipmodel(self):
        from pcbtool.core import ValidationError
        c = dsl.Circuit("T")
        with self.assertRaises(ValidationError):
            c.add_chip("U1", "not a model")

    def test_add_chip_sets_fp_and_value(self):
        c = dsl.Circuit("T")
        u1 = c.add_chip("U1", FT232RL)
        self.assertEqual(u1.fp, "SSOP-28")
        self.assertEqual(u1.value, "FT232RL")
        self.assertIs(u1.model, FT232RL)


class TestFtdiViaSymbolic(unittest.TestCase):
    """FTDI 風の小回路をシンボリック DSL で組んで全ネット解決を確認."""

    def test_build_runs(self):
        c = dsl.Circuit("FT")
        u1 = c.add_chip("U1", FT232RL, at_mm=(20, 15))
        cap = c.add("C1", fp="C0603", at_mm=(30, 15))
        c.net("VBUS", u1.VCC, u1.VCCIO, cap[1])
        c.net("GND", u1.GND, u1.AGND, u1.TEST, cap[2])
        # ピン総数: u1.VCC(1) + u1.VCCIO(1) + cap[1] = 3 (VBUS)
        # u1.GND(3) + u1.AGND(1) + u1.TEST(1) + cap[2] = 6 (GND)
        self.assertEqual(len(c._nets["VBUS"]), 3)
        self.assertEqual(len(c._nets["GND"]), 6)
        # build まで通る (autoroute は省略)
        result = c.build(autoroute_board=False, drc=False,
                          outline_mm=(40.0, 30.0))
        self.assertEqual(len(result.placement_issues), 0)


class TestPlaceNear(unittest.TestCase):
    def test_near_pinhandle(self):
        c = dsl.Circuit("T")
        u1 = c.add_chip("U1", NE555, at_mm=(20, 30))
        c1 = c.add("C1", fp="C0603", near=u1.VCC, near_offset_mm=(0, 4))
        r = c.build(autoroute_board=False, drc=False, outline_mm=(50, 50))
        # U1.VCC のワールド座標 + (0, 4mm) に C1 が来る
        c1_inst = r.board.component("C1")
        u1_inst = r.board.component("U1")
        vcc_pad = next(p for p in u1_inst.pads if p.name == "8")
        vcc_world = u1_inst.pad_world(vcc_pad)
        self.assertAlmostEqual(c1_inst.at[0], vcc_world[0], delta=10)
        self.assertAlmostEqual(c1_inst.at[1], vcc_world[1] + 4_000_000,
                                delta=10)

    def test_near_parthandle(self):
        c = dsl.Circuit("T")
        u1 = c.add_chip("U1", NE555, at_mm=(20, 30))
        c1 = c.add("C1", fp="C0603", near=u1, near_offset_mm=(5, 0))
        r = c.build(autoroute_board=False, drc=False, outline_mm=(50, 50))
        c1_inst = r.board.component("C1")
        self.assertEqual(c1_inst.at, (25_000_000, 30_000_000))

    def test_near_coord_tuple(self):
        c = dsl.Circuit("T")
        c.add("U1", fp="C0603", near=(10.0, 20.0), near_offset_mm=(2, 0))
        r = c.build(autoroute_board=False, drc=False, outline_mm=(50, 50))
        self.assertEqual(r.board.component("U1").at,
                          (12_000_000, 20_000_000))

    def test_chained_near(self):
        c = dsl.Circuit("T")
        u1 = c.add_chip("U1", NE555, at_mm=(20, 20))
        c1 = c.add("C1", fp="C0603", near=u1.VCC, near_offset_mm=(0, 5))
        c2 = c.add("C2", fp="C0603", near=c1, near_offset_mm=(3, 0))
        r = c.build(autoroute_board=False, drc=False, outline_mm=(50, 50))
        c1_inst = r.board.component("C1")
        c2_inst = r.board.component("C2")
        self.assertEqual(c2_inst.at[0], c1_inst.at[0] + 3_000_000)
        self.assertEqual(c2_inst.at[1], c1_inst.at[1])

    def test_near_with_at_mm_rejected(self):
        from pcbtool.core import ValidationError
        c = dsl.Circuit("T")
        u1 = c.add_chip("U1", NE555, at_mm=(0, 0))
        with self.assertRaises(ValidationError):
            c.add("C1", fp="C0603", at_mm=(10, 10), near=u1)

    def test_near_unresolvable_anchor(self):
        from pcbtool.core import ValidationError
        c = dsl.Circuit("T")
        # 部品 U2 が存在しないのに anchor として参照
        ph = dsl.PartHandle(designator="U_GHOST", fp="C0603")
        c.add("C1", fp="C0603", near=ph)
        with self.assertRaises(ValidationError):
            c.build(autoroute_board=False, drc=False, outline_mm=(50, 50))


class TestCircuitLint(unittest.TestCase):
    def test_lint_clean_circuit(self):
        c = dsl.Circuit("T")
        u1 = c.add_chip("U1", NE555, at_mm=(10, 10))
        c.add("C1", fp="C0603", at_mm=(20, 10))
        c.net("VCC", u1.VCC, ("C1", "1"))
        c.net("GND", u1.GND, ("C1", "2"))
        warnings = c.lint()
        # 未接続ピンや 1 ピンネット等は無し (NE555 はピン使い切ってないがそれは情報レベル)
        self.assertFalse(any("[fp]" in w or "[net]" in w for w in warnings))

    def test_lint_detects_unknown_fp(self):
        c = dsl.Circuit("T")
        c.add("U1", fp="NotExist", at_mm=(0, 0))
        warnings = c.lint()
        self.assertTrue(any("NotExist" in w for w in warnings))

    def test_lint_detects_lonely_net(self):
        c = dsl.Circuit("T")
        u1 = c.add_chip("U1", NE555, at_mm=(0, 0))
        c.net("ONLY_VCC", u1.VCC)
        warnings = c.lint()
        self.assertTrue(any("ONLY_VCC" in w and "1 ピン" in w
                            for w in warnings))

    def test_lint_detects_missing_pin(self):
        c = dsl.Circuit("T")
        c.add("C1", fp="C0603", at_mm=(0, 0))
        c.add("C2", fp="C0603", at_mm=(10, 0))
        c.net("X", ("C1", "99"), ("C2", "1"))   # C0603 に pin 99 は無い
        warnings = c.lint()
        self.assertTrue(any("99" in w for w in warnings))

    def test_lint_unused_part(self):
        c = dsl.Circuit("T")
        c.add("FLOAT", fp="C0603", at_mm=(0, 0))
        warnings = c.lint()
        self.assertTrue(any("FLOAT" in w and "[unused]" in w
                            for w in warnings))


if __name__ == "__main__":
    unittest.main()
