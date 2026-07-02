"""基板ドメイン（layers/objects/DRC/IO）と library / flow のテスト。"""
import tempfile
import unittest
from pathlib import Path

from pcbtool.core import to_internal as m
from pcbtool import pcb as P
from pcbtool import library as L
from pcbtool import schematic as S
from pcbtool.flow import transfer


class TestLayers(unittest.TestCase):
    def test_two_layer(self):
        self.assertEqual([l.name for l in P.LayerStack.two_layer().copper],
                         ["top", "bottom"])

    def test_multilayer(self):
        st = P.LayerStack.multilayer(4)
        self.assertEqual([l.name for l in st.copper],
                         ["top", "inner1", "inner2", "bottom"])

    def test_odd_rejected(self):
        with self.assertRaises(ValueError):
            P.LayerStack.multilayer(3)


class TestDRC(unittest.TestCase):
    def _board(self):
        b = P.Board("B")
        b.add(P.Track(start=(0, 0), end=(m(500), 0), width=m(5), layer="top", net="A"))
        b.add(P.Track(start=(0, m(5)), end=(m(500), m(5)), width=m(5),
                      layer="top", net="B"))
        return b

    def test_min_width(self):
        issues = P.run_drc(self._board())
        self.assertTrue(any("配線幅不足" in i for i in issues))

    def test_clearance(self):
        issues = P.run_drc(self._board())
        self.assertTrue(any("クリアランス" in i for i in issues))

    def test_clean_board(self):
        b = P.Board("B")
        b.add(P.Track(start=(0, 0), end=(m(500), 0), width=m(10), layer="top", net="A"))
        self.assertEqual(P.run_drc(b), [])


class TestPcbIO(unittest.TestCase):
    def test_roundtrip(self):
        b = P.Board("B", stack=P.LayerStack.multilayer(4))
        b.add(P.Via(at=(m(100), m(100)), diameter=m(28), hole=m(15)))
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.pcb.json"
            P.io.save(b, p); b2 = P.io.load(p)
        self.assertEqual(len(b2.objects), 1)
        self.assertEqual([l.name for l in b2.stack.copper],
                         ["top", "inner1", "inner2", "bottom"])


class TestLibrary(unittest.TestCase):
    def test_builtin_instantiate(self):
        lib = L.builtin()
        comp = lib.symbol("RES").instantiate("R1", at=(0, 0))
        self.assertEqual(comp.footprint, "AXIAL0.3")
        self.assertEqual(len(comp.pins), 2)
        fp = lib.footprint("AXIAL0.3").instantiate("R1")
        self.assertEqual(len(fp.pads), 2)

    def test_roundtrip(self):
        lib = L.builtin()
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.lib.json"
            L.save(lib, p); lib2 = L.load(p)
        self.assertEqual(set(lib2.symbols), set(lib.symbols))


class TestFlow(unittest.TestCase):
    def test_transfer_assigns_nets(self):
        lib = L.builtin()
        s = S.Schematic()
        r1 = lib.symbol("RES").instantiate("R1", at=(0, 0))
        s.add(r1)
        # R1.1 にネット名を付与
        s.add(S.PowerPort("VCC", at=r1.pin_world(r1.pins[0])))
        board = transfer(s, lib)
        inst = board.component("R1")
        self.assertEqual(inst.footprint, "AXIAL0.3")
        nets = {pad.name: pad.net for pad in inst.pads}
        self.assertEqual(nets["1"], "VCC")


if __name__ == "__main__":
    unittest.main()
