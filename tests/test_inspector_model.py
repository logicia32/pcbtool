"""Inspector の Entity↔Field 変換ロジックの単体テスト（Qt 非依存）."""
from __future__ import annotations

import unittest

from pcbtool.pcb import (
    Track, Via, ComponentInst, Pad, PadShape, Board, LayerStack,
)
from pcbtool.core import to_internal as ti
from pcbtool.gui.inspect_model import (
    describe_entity, apply_fields,
)


def _board():
    b = Board(name="t", stack=LayerStack.two_layer())
    b.add(Track(start=(0, 0), end=(ti(10, "mm"), 0),
                width=ti(10, "mil"), layer="top", net="N_A"))
    return b


class TestDescribeEntity(unittest.TestCase):
    def test_none(self):
        title, fields = describe_entity(None)
        self.assertEqual(title, "No selection")
        self.assertEqual(fields, [])

    def test_track(self):
        b = _board()
        t = b.of_kind("track")[0]
        title, fields = describe_entity(t, board=b)
        self.assertIn("Track", title)
        names = [f.name for f in fields]
        self.assertEqual(names, ["width", "layer", "net", "net_class", "start", "end"])
        # net の選択肢に既存ネット + 空 が含まれる
        net_field = next(f for f in fields if f.name == "net")
        self.assertIn("", net_field.choices)
        self.assertIn("N_A", net_field.choices)
        # 層は銅箔層のみ
        layer_field = next(f for f in fields if f.name == "layer")
        self.assertEqual(set(layer_field.choices), {"top", "bottom"})
        # readonly が start/end/net_class に付いている
        self.assertEqual(next(f for f in fields if f.name == "start").kind, "readonly")
        self.assertEqual(next(f for f in fields if f.name == "net_class").kind, "readonly")

    def test_track_with_net_class(self):
        from pcbtool.pcb import NetClass
        b = _board()
        b.add_net_class(NetClass(name="POWER", nets={"N_A"}))
        t = b.of_kind("track")[0]
        _title, fields = describe_entity(t, board=b)
        nc = next(f for f in fields if f.name == "net_class")
        self.assertEqual(nc.value, "POWER")

    def test_via(self):
        v = Via(at=(0, 0), diameter=ti(28, "mil"), hole=ti(16, "mil"),
                from_layer="top", to_layer="bottom", net="GND")
        b = Board(name="t", stack=LayerStack.two_layer()); b.add(v)
        title, fields = describe_entity(v, board=b)
        self.assertIn("Via", title)
        names = {f.name for f in fields}
        self.assertEqual(
            names,
            {"diameter", "hole", "from_layer", "to_layer", "net", "net_class", "x", "y"})

    def test_component(self):
        c = ComponentInst(designator="U1", footprint="QFP-44", at=(ti(10, "mm"), 0),
                          rotation=90, side="top")
        title, fields = describe_entity(c)
        self.assertIn("U1", title)
        rot = next(f for f in fields if f.name == "rotation")
        self.assertEqual(rot.choices, ("0", "90", "180", "270"))

    def test_pad_tuple(self):
        c = ComponentInst(designator="U1", footprint="QFP-44")
        p = Pad(name="1", at=(0, 0), size=(100, 100), net="N_A", layer="top")
        title, fields = describe_entity((c, p))
        self.assertIn("U1.1", title)
        # ネットのみ編集可
        self.assertEqual([f.name for f in fields if f.kind != "readonly"], ["net"])


class TestApplyFields(unittest.TestCase):
    def test_track_change_width(self):
        b = _board()
        t = b.of_kind("track")[0]
        r = apply_fields(t, {"width": "15mil"})
        self.assertTrue(r.ok)
        self.assertEqual(r.changed, 1)
        self.assertEqual(t.width, ti(15, "mil"))

    def test_track_no_change(self):
        b = _board()
        t = b.of_kind("track")[0]
        r = apply_fields(t, {"width": "10mil"})
        self.assertTrue(r.ok)
        self.assertEqual(r.changed, 0)

    def test_track_invalid_width(self):
        b = _board()
        t = b.of_kind("track")[0]
        r = apply_fields(t, {"width": "not a length"})
        self.assertFalse(r.ok)
        self.assertIn("Value", r.message)
        # 値は変わっていないこと
        self.assertEqual(t.width, ti(10, "mil"))

    def test_track_layer_and_net(self):
        b = _board()
        t = b.of_kind("track")[0]
        r = apply_fields(t, {"layer": "bottom", "net": "N_B"})
        self.assertTrue(r.ok)
        self.assertEqual(r.changed, 2)
        self.assertEqual(t.layer, "bottom")
        self.assertEqual(t.net, "N_B")

    def test_via_dimensions(self):
        v = Via(at=(0, 0), diameter=ti(28, "mil"), hole=ti(16, "mil"),
                from_layer="top", to_layer="bottom", net="")
        r = apply_fields(v, {"diameter": "30mil", "hole": "0.5mm", "net": "GND"})
        self.assertTrue(r.ok)
        self.assertEqual(r.changed, 3)
        self.assertEqual(v.diameter, ti(30, "mil"))
        self.assertEqual(v.hole, ti(0.5, "mm"))
        self.assertEqual(v.net, "GND")

    def test_component_position_and_rotation(self):
        c = ComponentInst(designator="U1", footprint="QFP", at=(0, 0),
                          rotation=0, side="top")
        r = apply_fields(c, {"x": "1000000", "y": "2000000", "rotation": "90"})
        self.assertTrue(r.ok)
        self.assertEqual(c.at, (1000000, 2000000))
        self.assertEqual(c.rotation, 90)

    def test_component_invalid_rotation(self):
        c = ComponentInst(designator="U1", footprint="QFP")
        r = apply_fields(c, {"rotation": "45"})
        self.assertFalse(r.ok)
        self.assertEqual(c.rotation, 0)

    def test_pad_only_net_editable(self):
        c = ComponentInst(designator="U1", footprint="QFP")
        p = Pad(name="1", at=(0, 0), size=(100, 100), net="", layer="top")
        # net は変わる
        r = apply_fields((c, p), {"net": "GND"})
        self.assertTrue(r.ok)
        self.assertEqual(p.net, "GND")
        # layer は無視（パッドは FP 由来）
        r2 = apply_fields((c, p), {"layer": "bottom"})
        self.assertTrue(r2.ok)
        self.assertEqual(r2.changed, 0)
        self.assertEqual(p.layer, "top")

    def test_unknown_entity(self):
        r = apply_fields("hello", {"foo": "bar"})
        self.assertFalse(r.ok)
        self.assertIn("Unsupported", r.message)

    def test_via_failure_does_not_apply_partial(self):
        # diameter は正常、hole が不正 → entity に部分書き込みされていないこと
        v = Via(at=(0, 0), diameter=ti(28, "mil"), hole=ti(16, "mil"),
                from_layer="top", to_layer="bottom", net="OLD")
        snap = (v.diameter, v.hole, v.net)
        r = apply_fields(v, {"diameter": "30mil", "hole": "not a length", "net": "GND"})
        self.assertFalse(r.ok)
        # diameter も net も書き換わっていないこと（atomic）
        self.assertEqual((v.diameter, v.hole, v.net), snap)

    def test_component_invalid_side_does_not_apply_partial(self):
        c = ComponentInst(designator="U1", footprint="QFP", at=(0, 0),
                          rotation=0, side="top")
        r = apply_fields(c, {"x": "100000", "side": "ufo"})
        self.assertFalse(r.ok)
        self.assertEqual(c.at, (0, 0))               # x も書き換わっていない
        self.assertEqual(c.side, "top")


if __name__ == "__main__":
    unittest.main()
