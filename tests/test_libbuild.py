"""ライブラリ生成エンジン（part spec → Symbol/Footprint）のテスト。"""
import json
import unittest
from pathlib import Path

from pcbtool.core import to_internal as m
from pcbtool import library as L


NE555 = {
    "name": "NE555", "footprint": "DIP8",
    "package": {"type": "dip", "pins": 8, "pitch": 100, "row": 300,
                "pad": 60, "hole": 32},
    "pins": [{"number": str(i), "name": f"P{i}",
              "type": "passive", "side": "left" if i <= 4 else "right"}
             for i in range(1, 9)],
}


class TestSymbolLayout(unittest.TestCase):
    def test_pins_split_sides(self):
        s = L.symbol_from_pins("X", NE555["pins"])
        left = [p for p in s.pins if p.rotation == 180]
        right = [p for p in s.pins if p.rotation == 0]
        self.assertEqual(len(left), 4)
        self.assertEqual(len(right), 4)

    def test_auto_side_default(self):
        pins = [{"number": str(i), "name": "", "type": "io"} for i in range(1, 5)]
        s = L.symbol_from_pins("X", pins)        # side 未指定 → 前半左/後半右
        self.assertEqual(sum(p.rotation == 180 for p in s.pins), 2)


class TestPackages(unittest.TestCase):
    def test_registry_has_generators(self):
        for k in ("dip", "sip", "soic", "header"):
            self.assertIn(k, L.PACKAGES)

    def test_dip_pads(self):
        _sym, fp = L.build_part(NE555)
        self.assertEqual(len(fp.pads), 8)
        self.assertTrue(fp.pads[0].shape.value == "rect")     # pin1 は矩形
        self.assertTrue(all(p.hole > 0 for p in fp.pads))     # THT
        # pin1 左上 (0,0), pin8 右上 (row,0)
        self.assertEqual(fp.pads[0].at, (0, 0))
        self.assertEqual(fp.pads[7].at, (m(300), 0))

    def test_soic_is_smd(self):
        _s, fp = L.build_part({"name": "U", "footprint": "SO8",
                               "package": {"type": "soic", "pins": 8},
                               "pins": []})
        self.assertTrue(all(p.is_smd for p in fp.pads))


class TestBuildAndUse(unittest.TestCase):
    def test_build_part_counts(self):
        sym, fp = L.build_part(NE555)
        self.assertEqual(len(sym.pins), 8)
        self.assertEqual(sym.default_footprint, "DIP8")
        self.assertEqual(len(fp.pads), 8)

    def test_roundtrip_library(self):
        import tempfile
        sym, fp = L.build_part(NE555)
        lib = L.Library(); lib.add_symbol(sym); lib.add_footprint(fp)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.lib.json"
            L.save(lib, p); lib2 = L.load(p)
        self.assertIn("NE555", lib2.symbols)
        self.assertEqual(len(lib2.footprint("DIP8").pads), 8)

    def test_example_spec_file(self):
        spec = json.loads(Path("examples/ne555.part.json").read_text(encoding="utf-8"))
        sym, fp = L.build_part(spec)
        names = [p.name for p in sym.pins]
        self.assertIn("VCC", names)
        self.assertIn("GND", names)


if __name__ == "__main__":
    unittest.main()
