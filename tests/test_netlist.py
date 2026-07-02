"""回路図ドメイン（モデル/ネットリスト/ERC/IO）のテスト。"""
import tempfile
import unittest
from pathlib import Path

from pcbtool.core import to_internal as m
from pcbtool import schematic as S


def divider() -> S.Schematic:
    s = S.Schematic()
    s.add(S.Component("R1", "RES", comment="10k", at=(m(1000), m(3000)), pins=[
        S.Pin("1", "A", S.PinType.PASSIVE, at=(0, 0), rotation=180, length=m(100)),
        S.Pin("2", "B", S.PinType.PASSIVE, at=(m(200), 0), rotation=0, length=m(100)),
    ]))
    s.add(S.Component("R2", "RES", comment="10k", at=(m(2000), m(3000)), pins=[
        S.Pin("1", "A", S.PinType.PASSIVE, at=(0, 0), rotation=180, length=m(100)),
        S.Pin("2", "B", S.PinType.PASSIVE, at=(m(200), 0), rotation=0, length=m(100)),
    ]))
    s.add(S.Wire([(m(1300), m(3000)), (m(1900), m(3000))]))
    s.add(S.PowerPort("VCC", at=(m(900), m(3000))))
    s.add(S.PowerPort("GND", at=(m(2300), m(3000))))
    s.add(S.NetLabel("OUT", at=(m(1300), m(3000))))
    return s


class TestGeometry(unittest.TestCase):
    def test_pin_world(self):
        s = divider(); r1 = s.component("R1")
        self.assertEqual(r1.pin_world(r1.pins[0]), (m(900), m(3000)))
        self.assertEqual(r1.pin_world(r1.pins[1]), (m(1300), m(3000)))

    def test_rotation(self):
        c = S.Component("U1", at=(0, 0), rotation=90,
                        pins=[S.Pin("1", at=(m(100), 0), rotation=0, length=m(100))])
        self.assertEqual(c.pin_world(c.pins[0]), (0, m(200)))


class TestNetlist(unittest.TestCase):
    def test_basic(self):
        n = S.build_netlist(divider()).named()
        self.assertEqual(n["OUT"].nodes, [("R1", "2"), ("R2", "1")])
        self.assertEqual(n["VCC"].nodes, [("R1", "1")])
        self.assertEqual(n["GND"].nodes, [("R2", "2")])

    def test_nc_excluded(self):
        s = S.Schematic()
        s.add(S.Component("U1", at=(0, 0),
                          pins=[S.Pin("1", type=S.PinType.NC, at=(0, 0))]))
        self.assertEqual(S.build_netlist(s).nets, [])

    def test_bus_name(self):
        s = S.Schematic()
        s.add(S.Component("U1", at=(0, 0), pins=[
            S.Pin("1", at=(0, 0), rotation=0, length=m(100))]))
        s.add(S.Bus("DATA", [(m(100), 0), (m(500), 0)]))
        n = S.build_netlist(s).named()
        self.assertIn("DATA", n)

    def test_conflict(self):
        s = divider()
        s.add(S.NetLabel("BUS", at=(m(1900), m(3000))))
        self.assertTrue(S.build_netlist(s).name_conflicts)


class TestERC(unittest.TestCase):
    def test_dup_designator(self):
        s = S.Schematic()
        s.objects.append(S.Component("R1", at=(0, 0)))
        s.objects.append(S.Component("R1", at=(m(100), 0)))
        self.assertTrue(any("重複" in i for i in S.run_erc(s)))


class TestIO(unittest.TestCase):
    def test_roundtrip(self):
        s = divider()
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.schem.json"
            S.io.save(s, p); s2 = S.io.load(p)
        a = {n.name: n.nodes for n in S.build_netlist(s).nets}
        b = {n.name: n.nodes for n in S.build_netlist(s2).nets}
        self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
