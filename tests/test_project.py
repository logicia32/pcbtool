"""複数シート(プロジェクト)と階層シートシンボルのテスト。"""
import unittest

from pcbtool.core import to_internal as m
from pcbtool import schematic as S


def sheet_with_pin(net_at_pin):
    """R1 を置き、pin1 端に PowerPort(net) を付けたシート。"""
    s = S.Schematic()
    s.add(S.Component("R1", "RES", at=(m(1000), m(3000)), pins=[
        S.Pin("1", "A", at=(0, 0), rotation=180, length=m(100)),     # 端 (900,3000)
        S.Pin("2", "B", at=(m(200), 0), rotation=0, length=m(100))]))
    s.add(S.PowerPort(net_at_pin, at=(m(900), m(3000))))
    return s


class TestProject(unittest.TestCase):
    def test_global_merge_across_sheets(self):
        a = sheet_with_pin("VCC"); b = sheet_with_pin("VCC")
        pnl = S.combined_netlist({"A": a, "B": b})
        vcc = [n for n in pnl.nets if n.name == "VCC"][0]
        self.assertEqual(set(vcc.sheets), {"A", "B"})
        self.assertEqual(set(vcc.nodes), {"A:R1.1", "B:R1.1"})

    def test_local_nets_not_merged(self):
        a = sheet_with_pin("VCC"); b = sheet_with_pin("VCC")
        pnl = S.combined_netlist({"A": a, "B": b})
        # R1.2 は無名 → 各シートでローカル（N$）、シート名で区別され結合されない
        locals_ = [n for n in pnl.nets if "/" in n.name]
        self.assertEqual(len(locals_), 2)


class TestSheetSymbol(unittest.TestCase):
    def test_entry_named_terminal_connects(self):
        s = S.Schematic()
        ss = S.SheetSymbol(name="SUB", sheet="sub.schem.json", at=(0, 0),
                           size=(m(300), m(300)),
                           entries=[{"name": "CLK", "side": "left"}])
        s.add(ss)
        ep = ss.entry_point(0)
        # entry 端から伸ばした配線の先に部品ピンを置く → CLK ネットに R1.1 が乗る
        s.add(S.Wire([ep, (ep[0] + m(200), ep[1])]))
        s.add(S.Component("R1", "RES", at=(ep[0] + m(200), ep[1]), pins=[
            S.Pin("1", "A", at=(0, 0), rotation=0, length=0)]))
        nl = S.build_netlist(s).named()
        self.assertIn("CLK", nl)
        self.assertIn(("R1", "1"), nl["CLK"].nodes)

    def test_roundtrip(self):
        ss = S.SheetSymbol(name="X", sheet="x.schem.json", at=(m(10), m(20)),
                           entries=[{"name": "A", "side": "left"}])
        d = ss.to_dict()
        ss2 = S.OBJECTS.get("sheet_symbol").from_dict(d)
        self.assertEqual(ss2.name, "X")
        self.assertEqual(ss2.entries[0]["name"], "A")


if __name__ == "__main__":
    unittest.main()
