"""bbox 計算 + エッジスナップ + 配置検証のテスト."""
from __future__ import annotations

import unittest

from pcbtool import dsl
from pcbtool.pcb import (Board, LayerStack, ComponentInst, Pad, PadShape,
                          component_local_bbox, component_world_bbox, outline_bbox)
from pcbtool.flow.layout import snap_to_edge, validate_placement
from pcbtool.core import to_internal as ti


class TestBboxBasics(unittest.TestCase):
    def test_outline_bbox(self):
        o = [(0, 0), (ti(50, "mm"), 0), (ti(50, "mm"), ti(30, "mm")),
             (0, ti(30, "mm"))]
        bb = outline_bbox(o)
        self.assertEqual(bb, (0, 0, ti(50, "mm"), ti(30, "mm")))

    def test_empty_component(self):
        c = ComponentInst(designator="X", footprint="F")
        self.assertEqual(component_local_bbox(c), (0, 0, 0, 0))

    def test_single_pad_local(self):
        c = ComponentInst(designator="X", footprint="F",
                          pads=[Pad(name="1", at=(0, 0),
                                    size=(ti(2, "mm"), ti(1, "mm")),
                                    shape=PadShape.RECT)])
        bb = component_local_bbox(c)
        self.assertEqual(bb, (-ti(1, "mm"), -ti(0.5, "mm"),
                              ti(1, "mm"), ti(0.5, "mm")))

    def test_world_bbox_translation(self):
        c = ComponentInst(designator="X", footprint="F",
                          at=(ti(10, "mm"), ti(20, "mm")),
                          pads=[Pad(name="1", at=(0, 0),
                                    size=(ti(2, "mm"), ti(2, "mm")),
                                    shape=PadShape.RECT)])
        bb = component_world_bbox(c)
        self.assertEqual(bb, (ti(9, "mm"), ti(19, "mm"),
                              ti(11, "mm"), ti(21, "mm")))

    def test_world_bbox_rotation_90(self):
        c = ComponentInst(designator="X", footprint="F", rotation=90,
                          pads=[Pad(name="1", at=(0, 0),
                                    size=(ti(2, "mm"), ti(4, "mm")),
                                    shape=PadShape.RECT)])
        bb = component_world_bbox(c)
        self.assertEqual(bb[2] - bb[0], ti(4, "mm"))
        self.assertEqual(bb[3] - bb[1], ti(2, "mm"))


class TestSnapToEdge(unittest.TestCase):
    def _board(self, w_mm=80, h_mm=50):
        b = Board(name="t", stack=LayerStack.two_layer())
        b.outline = [(0, 0), (ti(w_mm, "mm"), 0),
                     (ti(w_mm, "mm"), ti(h_mm, "mm")), (0, ti(h_mm, "mm"))]
        return b

    def _comp(self, w_mm=4, h_mm=2):
        return ComponentInst(designator="X", footprint="F",
                             pads=[Pad(name="1", at=(0, 0),
                                       size=(ti(w_mm, "mm"), ti(h_mm, "mm")),
                                       shape=PadShape.RECT)])

    def test_snap_left_places_pad_inside(self):
        b = self._board()
        c = self._comp(w_mm=4)
        snap_to_edge(c, b.outline, "left", offset_mm=2)
        bb = component_world_bbox(c)
        self.assertEqual(bb[0], ti(2, "mm"))
        self.assertEqual(bb[2], ti(6, "mm"))

    def test_snap_right_places_pad_inside(self):
        b = self._board()
        c = self._comp(w_mm=4)
        snap_to_edge(c, b.outline, "right", offset_mm=2)
        bb = component_world_bbox(c)
        self.assertEqual(bb[2], ti(78, "mm"))

    def test_snap_with_along(self):
        b = self._board()
        c = self._comp()
        snap_to_edge(c, b.outline, "left", offset_mm=2, along_mm=25)
        self.assertEqual(c.at[1], ti(25, "mm"))


class TestDsubInsideBoard(unittest.TestCase):
    """DSUB-9 の D 字シルクが基板内に収まる (元バグの回帰防止)."""
    def test_dsub_right_edge_snap_fits(self):
        c = dsl.Circuit("dsub_t")
        c.add("J1", fp="DSUB-9", edge="right", edge_offset_mm=2, along_mm=25)
        res = c.build(autoroute_board=False, drc=False, outline_mm=(80, 50))
        # DSUB の D 字含めて基板内に収まる
        self.assertEqual(res.placement_issues, [],
                         f"DSUB が基板外にはみ出した: {res.placement_issues}")


class TestPlacementValidation(unittest.TestCase):
    def test_outside_board_detected(self):
        c = dsl.Circuit("oob")
        c.add("U1", fp="DIP-14", at_mm=(60, 15))   # 板外
        res = c.build(autoroute_board=False, drc=False, outline_mm=(50, 30))
        self.assertTrue(any("はみ出し" in m for m in res.placement_issues))

    def test_overlap_detected(self):
        c = dsl.Circuit("ov")
        c.add("U1", fp="SOIC-16", at_mm=(20, 15))
        c.add("U2", fp="SOIC-16", at_mm=(20, 15))
        res = c.build(autoroute_board=False, drc=False, outline_mm=(50, 30))
        self.assertTrue(any("重なり" in m for m in res.placement_issues))


if __name__ == "__main__":
    unittest.main()
