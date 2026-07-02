"""基本編集（Entity変換 / 履歴Undo / 形式判別ロード）のテスト。"""
import tempfile
import unittest
from pathlib import Path

from pcbtool.core import to_internal as m
from pcbtool import schematic as S
from pcbtool import pcb as P
from pcbtool.cli import history
from pcbtool.cli.docio import load_doc


class TestTransforms(unittest.TestCase):
    def test_component_move(self):
        c = S.Component("R1", at=(m(100), m(100)))
        c.translate(m(50), m(-20))
        self.assertEqual(c.at, (m(150), m(80)))

    def test_component_rotate_in_place(self):
        c = S.Component("R1", at=(m(100), m(100)), rotation=0)
        c.rotate(90, center=c.at)
        self.assertEqual(c.at, (m(100), m(100)))     # 自身の原点で回転→位置不変
        self.assertEqual(c.rotation, 90)

    def test_wire_translate(self):
        w = S.Wire([(0, 0), (m(100), 0)])
        w.translate(0, m(10))
        self.assertEqual(w.points, [(0, m(10)), (m(100), m(10))])

    def test_pad_size_not_transformed(self):
        pad = P.Pad("1", at=(m(10), m(10)), size=(m(60), m(60)))
        pad.translate(m(5), m(5))
        self.assertEqual(pad.at, (m(15), m(15)))
        self.assertEqual(pad.size, (m(60), m(60)))   # 寸法は不変

    def test_track_rotate(self):
        t = P.Track(start=(m(10), 0), end=(m(20), 0))
        t.rotate(90)                                  # 原点まわり
        self.assertEqual(t.start, (0, m(10)))
        self.assertEqual(t.end, (0, m(20)))


class TestHistory(unittest.TestCase):
    def test_record_and_undo(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.schem.json"
            s = S.Schematic(); s.add(S.Component("R1", at=(0, 0)))
            S.io.save(s, p)
            history.record(p)                         # スナップショット
            s.add(S.Component("R2", at=(m(100), 0))); S.io.save(s, p)
            self.assertEqual(len(S.io.load(p).components), 2)
            self.assertTrue(history.undo(p))          # 巻き戻し
            self.assertEqual(len(S.io.load(p).components), 1)

    def test_undo_empty(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.schem.json"
            S.io.save(S.Schematic(), p)
            self.assertFalse(history.undo(p))


class TestDocIO(unittest.TestCase):
    def test_detect_formats(self):
        with tempfile.TemporaryDirectory() as d:
            sp = Path(d) / "a.schem.json"; bp = Path(d) / "b.pcb.json"
            S.io.save(S.Schematic(), sp); P.io.save(P.Board(), bp)
            self.assertEqual(load_doc(sp).kind, "schematic")
            self.assertEqual(load_doc(bp).kind, "pcb")


if __name__ == "__main__":
    unittest.main()
