"""DSL (回路をテキスト → PCB) のエンドツーエンドテスト."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from pcbtool import dsl
from pcbtool.core import ValidationError


class TestCircuitBasics(unittest.TestCase):
    def test_add_part_returns_handle(self):
        c = dsl.Circuit("t")
        u1 = c.add("U1", fp="DIP-14", value="LM324")
        self.assertEqual(u1.designator, "U1")
        self.assertEqual(u1.fp, "DIP-14")
        self.assertEqual(u1.value, "LM324")

    def test_pin_handle_indexing(self):
        c = dsl.Circuit("t")
        u1 = c.add("U1", fp="DIP-14")
        # 数値も文字列も同じ
        self.assertEqual(u1[3].pin_name, "3")
        self.assertEqual(u1["3"].pin_name, "3")
        self.assertEqual(u1[3].designator, "U1")

    def test_duplicate_designator_rejected(self):
        c = dsl.Circuit("t")
        c.add("U1", fp="DIP-14")
        with self.assertRaises(ValidationError):
            c.add("U1", fp="DIP-8")

    def test_invalid_rotation_rejected(self):
        c = dsl.Circuit("t")
        with self.assertRaises(ValidationError):
            c.add("U1", fp="DIP-14", rotation=45)

    def test_net_union(self):
        c = dsl.Circuit("t")
        u1 = c.add("U1", fp="DIP-14")
        u2 = c.add("U2", fp="DIP-14")
        c.net("VCC", u1[1])
        c.net("VCC", u2[1])                  # 2 度目: union される
        self.assertEqual(c._nets["VCC"], {("U1", "1"), ("U2", "1")})

    def test_pin_to_two_nets_conflict(self):
        # 同じピンを別ネットに → build で衝突報告
        c = dsl.Circuit("t")
        u1 = c.add("U1", fp="DIP-14")
        c.net("VCC", u1[1])
        c.net("GND", u1[1])
        with self.assertRaises(ValidationError):
            c.build(autoroute_board=False, drc=False)


class TestCircuitBuild(unittest.TestCase):
    def test_minimal_two_resistors(self):
        # 2 抵抗の最小回路: VIN - R1 - MID - R2 - GND
        c = dsl.Circuit("rdiv")
        r1 = c.add("R1", fp="R0805", value="10k")
        r2 = c.add("R2", fp="R0805", value="10k")
        c.net("VIN", r1[1])
        c.net("MID", r1[2], r2[1])
        c.net("GND", r2[2])
        res = c.build(autoroute_board=False, drc=False)
        self.assertEqual(len(res.board.components), 2)
        # ネット名がパッドに乗っていること
        r1_inst = res.board.component("R1")
        r2_inst = res.board.component("R2")
        nets_r1 = {p.name: p.net for p in r1_inst.pads}
        self.assertEqual(nets_r1, {"1": "VIN", "2": "MID"})
        nets_r2 = {p.name: p.net for p in r2_inst.pads}
        self.assertEqual(nets_r2, {"1": "MID", "2": "GND"})

    def test_unknown_fp_rejected(self):
        c = dsl.Circuit("t")
        c.add("U1", fp="NOT_REAL_FP_NAME")
        with self.assertRaises(ValidationError) as cm:
            c.build(autoroute_board=False, drc=False)
        self.assertIn("NOT_REAL_FP_NAME", str(cm.exception))

    def test_unknown_pin_rejected(self):
        c = dsl.Circuit("t")
        u1 = c.add("U1", fp="DIP-14")
        c.net("VCC", u1[999])                 # 存在しないピン番号
        with self.assertRaises(ValidationError) as cm:
            c.build(autoroute_board=False, drc=False)
        self.assertIn("999", str(cm.exception))

    def test_end_to_end_with_autoroute_and_save(self):
        c = dsl.Circuit("amp")
        u1 = c.add("U1", fp="DIP-14", value="LM324")
        r1 = c.add("R1", fp="R0805", value="10k")
        r2 = c.add("R2", fp="R0805", value="22k")
        c1 = c.add("C1", fp="C0603", value="100nF")
        j1 = c.add("J1", fp="HDR1x4", value="IO")
        c.net("VCC", u1[4], j1[1])
        c.net("GND", u1[11], c1[2], j1[4])
        c.net("VIN", j1[2], r1[1])
        c.net("VOUT", u1[1], r2[1], j1[3])
        c.net("FB", r1[2], r2[2], u1[2])
        c.net("REF", u1[3], c1[1])

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "amp.pcb.json"
            res = c.build(autoroute_board=True, drc=True,
                          save_to=str(path),
                          outline_mm=(100, 60))

        self.assertEqual(res.saved_to, str(path))
        # 5 部品配置、何本かは配線できる
        self.assertEqual(len(res.board.components), 5)
        # 全部の配線は出来ないかもしれないが、いくつかは routed のはず
        self.assertGreaterEqual(res.routed, 1)


class TestNetClass(unittest.TestCase):
    def test_netclass_creates_rule(self):
        c = dsl.Circuit("nc")
        u1 = c.add("U1", fp="DIP-14")
        c.net("VCC", u1[1])
        c.net("GND", u1[14])
        c.net_class("POWER", "VCC", "GND", width="20mil", clearance="10mil")
        res = c.build(autoroute_board=False, drc=False)
        # board に NetClass が反映
        self.assertEqual(len(res.board.net_classes), 1)
        self.assertEqual(res.board.net_class("POWER").nets, {"VCC", "GND"})
        # POWER スコープのルールが追加されている
        from pcbtool.pcb import RuleKind
        r = res.board.rule(RuleKind.WIDTH, net="VCC")
        self.assertGreaterEqual(r.min, 254000)        # 10mil 以上 (POWER 20mil 期待)


class TestStdLibrary(unittest.TestCase):
    def test_std_library_has_many_footprints(self):
        lib = dsl.std_library()
        # 拡充後は >= 40 種
        self.assertGreater(len(lib.footprints), 40)
        # 代表的なものが含まれている
        for must in ["DIP-14", "QFP-44", "R0805", "BGA-64", "HDR1x4"]:
            self.assertIn(must, lib.footprints, f"{must} がライブラリに無い")


if __name__ == "__main__":
    unittest.main()
