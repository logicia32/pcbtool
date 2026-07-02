"""製造出力（Gerber / NCドリル / Pick&Place / BOM）のテスト。"""
import unittest

from pcbtool.core import to_internal as m
from pcbtool import pcb as P
from pcbtool import schematic as S
from pcbtool import mfg


def board_with_part() -> P.Board:
    b = P.Board("B")
    b.add(P.ComponentInst("R1", "AXIAL0.3", at=(m(500), m(500)), pads=[
        P.Pad("1", at=(0, 0), size=(m(60), m(60)), hole=m(32), layer="multi", net="A"),
        P.Pad("2", at=(m(300), 0), size=(m(60), m(60)), hole=m(32), layer="multi", net="B"),
    ]))
    b.add(P.Track(start=(0, 0), end=(m(500), 0), width=m(12), layer="top", net="A"))
    b.add(P.Via(at=(m(500), 0), diameter=m(28), hole=m(16), net="A"))
    return b


class TestGerber(unittest.TestCase):
    def test_header_and_primitives(self):
        g = mfg.layer_gerber(board_with_part(), "top")
        self.assertIn("%FSLAX46Y46*%", g)
        self.assertIn("%MOMM*%", g)
        self.assertIn("%ADD10", g)        # 何らかのアパーチャ定義
        self.assertIn("D03*", g)          # フラッシュ(パッド/ビア)
        self.assertIn("D01*", g)          # 描画(トラック)
        self.assertTrue(g.strip().endswith("M02*"))

    def test_coord_is_nm(self):
        # 4.6mm 形式 → 座標値は nm 整数そのまま（500mil=12700000nm が現れる）
        g = mfg.layer_gerber(board_with_part(), "top")
        self.assertIn(str(m(500)), g)

    def test_export_writes_layers(self, ):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            files = mfg.export_gerber(board_with_part(), d)
            self.assertTrue(any(Path(f).name == "top.gbr" for f in files))


class TestDrill(unittest.TestCase):
    def test_excellon(self):
        x = mfg.excellon(board_with_part())
        self.assertIn("M48", x)
        self.assertIn("METRIC", x)
        self.assertIn("M30", x)
        self.assertIn("T01", x)
        # 16mil hole = 0.406mm, 32mil = 0.813mm の2ツール
        self.assertIn("C0.406", x)
        self.assertIn("C0.813", x)


class TestPickPlace(unittest.TestCase):
    def test_csv(self):
        csv = mfg.pick_and_place(board_with_part())
        lines = csv.strip().splitlines()
        self.assertTrue(lines[0].startswith("Designator,"))
        self.assertIn("R1,AXIAL0.3,12.7000,12.7000,0,top", lines[1])


class TestBOM(unittest.TestCase):
    def test_grouping(self):
        s = S.Schematic()
        s.add(S.Component("R1", "RES", comment="10k", footprint="AXIAL0.3"))
        s.add(S.Component("R2", "RES", comment="10k", footprint="AXIAL0.3"))
        s.add(S.Component("C1", "CAP", comment="100nF", footprint="RAD0.1"))
        rows = mfg.bom_rows(s)
        self.assertEqual(len(rows), 2)                # 10k×2 と 100nF×1
        by_comment = {r[0]: r for r in rows}
        self.assertEqual(by_comment["10k"][3], "R1, R2")
        self.assertEqual(by_comment["10k"][4], "2")


if __name__ == "__main__":
    unittest.main()
