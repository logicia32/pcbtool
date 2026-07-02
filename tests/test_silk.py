"""シルク (ComponentInst.silk) のデータ・描画・配置変換テスト."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from pcbtool.pcb import (Board, LayerStack, Track, Arc, Text, ComponentInst,
                          io as pcb_io)
from pcbtool.library import Footprint, Library, save as lib_save, load as lib_load
from pcbtool.core import to_internal as ti


def _qapp():
    """テスト全体で QApplication を 1 つだけ確保。"""
    return QApplication.instance() or QApplication(["test"])


class TestComponentSilkField(unittest.TestCase):
    def test_default_silk_empty(self):
        c = ComponentInst(designator="U1", footprint="X")
        self.assertEqual(c.silk, [])
        self.assertEqual(c.value, "")

    def test_silk_roundtrip(self):
        c = ComponentInst(designator="U1", footprint="X", value="LM324",
                          silk=[Track(start=(0, 0), end=(ti(1, "mm"), 0),
                                      width=ti(6, "mil"), layer="top_silk"),
                                Text(text="{REF}", at=(0, ti(2, "mm")),
                                     height=ti(40, "mil"), layer="top_silk")])
        d = c.to_dict()
        c2 = ComponentInst.from_dict(d)
        self.assertEqual(c2.value, "LM324")
        self.assertEqual(len(c2.silk), 2)
        self.assertEqual(c2.silk[0].KIND, "track")
        self.assertEqual(c2.silk[1].text, "{REF}")


class TestFootprintInstantiate(unittest.TestCase):
    def test_instantiate_copies_silk(self):
        fp = Footprint(name="X", silk=[
            Track(start=(0, 0), end=(ti(1, "mm"), 0), width=ti(6, "mil"),
                  layer="top_silk")])
        c = fp.instantiate("U1", at=(0, 0), value="V")
        self.assertEqual(c.value, "V")
        self.assertEqual(len(c.silk), 1)
        # 独立コピー: template の silk を編集してもインスタンスに波及しない
        fp.silk[0].width = 0
        self.assertNotEqual(c.silk[0].width, 0)


class TestSilkRender(unittest.TestCase):
    def setUp(self):
        _qapp()

    def _scene_for(self, comp):
        b = Board(name="t", stack=LayerStack.two_layer())
        b.add(comp)
        from pcbtool.gui.scene import build_scene
        return build_scene(b)

    def test_text_placeholders_substituted(self):
        c = ComponentInst(
            designator="MYREF", footprint="X", value="MYVAL",
            silk=[Text(text="{REF}/{VAL}", at=(0, 0),
                       height=ti(40, "mil"), layer="top_silk")])
        scene = self._scene_for(c)
        from PySide6.QtWidgets import QGraphicsSimpleTextItem
        texts = [it.text() for it in scene.items()
                 if isinstance(it, QGraphicsSimpleTextItem)]
        self.assertIn("MYREF/MYVAL", texts)

    def test_silk_layer_flips_on_bottom(self):
        # bottom 配置 → top_silk が bottom_silk に変換される
        c = ComponentInst(
            designator="U1", footprint="X", side="bottom",
            silk=[Track(start=(0, 0), end=(ti(1, "mm"), 0),
                        width=ti(6, "mil"), layer="top_silk")])
        scene = self._scene_for(c)
        # data(0)=layer に bottom_silk が現れるはず
        layers = {it.data(0) for it in scene.items() if it.data(0)}
        self.assertIn("bottom_silk", layers,
                      f"layers={layers} (top_silk → bottom_silk フリップ未動作)")

    def test_silk_track_translated_by_component_at(self):
        # ローカル (0,0)-(1mm,0) のトラックが、部品 at=(10mm,5mm) で
        # ワールド (10mm,5mm)-(11mm,5mm) になる
        c = ComponentInst(
            designator="U1", footprint="X", at=(ti(10, "mm"), ti(5, "mm")),
            silk=[Track(start=(0, 0), end=(ti(1, "mm"), 0),
                        width=ti(6, "mil"), layer="top_silk")])
        scene = self._scene_for(c)
        from PySide6.QtWidgets import QGraphicsLineItem
        # シルクとして追加された Track は data(3)='track'、layer='top_silk'
        silk_lines = [it for it in scene.items()
                      if isinstance(it, QGraphicsLineItem) and it.data(0) == "top_silk"]
        self.assertEqual(len(silk_lines), 1)
        ln = silk_lines[0].line()
        # シーン Y は反転されるので -5mm が期待値
        self.assertAlmostEqual(ln.x1(), ti(10, "mm"), delta=1)
        self.assertAlmostEqual(ln.y1(), -ti(5, "mm"), delta=1)
        self.assertAlmostEqual(ln.x2(), ti(11, "mm"), delta=1)
        self.assertAlmostEqual(ln.y2(), -ti(5, "mm"), delta=1)


class TestSilkAngleTransform(unittest.TestCase):
    """レビュー指摘の Arc/Text 角度処理を回帰防止としてカバー。"""
    def setUp(self):
        _qapp()

    def _scene_for(self, comp):
        b = Board(name="t", stack=LayerStack.two_layer())
        b.add(comp)
        from pcbtool.gui.scene import build_scene
        return build_scene(b)

    def test_full_circle_arc_sweep_preserved_after_rotation(self):
        # Pin1 ドット (start=0, end=360) が rotation 90/180/270 でも消えないこと
        from pcbtool.gui.scene import _silk_world
        for rot in (0, 90, 180, 270):
            c = ComponentInst(designator="U1", footprint="X", rotation=rot,
                              silk=[Arc(center=(0, 0), radius=ti(15, "mil"),
                                        start_angle=0, end_angle=360,
                                        width=ti(6, "mil"), layer="top_silk")])
            sw = _silk_world(c.silk[0], c)
            self.assertEqual(sw.end_angle - sw.start_angle, 360,
                             f"rot={rot}: sweep が崩れた "
                             f"(start={sw.start_angle}, end={sw.end_angle})")

    def test_arc_full_circle_renders_when_rotated(self):
        # 実描画でも (シーン上に Arc アイテムが現れる)
        c = ComponentInst(designator="U1", footprint="X", rotation=90,
                          silk=[Arc(center=(0, 0), radius=ti(15, "mil"),
                                    start_angle=0, end_angle=360,
                                    width=ti(6, "mil"), layer="top_silk")])
        scene = self._scene_for(c)
        # data(3)='arc' のアイテムが 1 個以上ある
        arcs = [it for it in scene.items() if it.data(3) == "arc"]
        self.assertGreaterEqual(len(arcs), 1, "回転で Arc が消えた")

    def test_bottom_text_rotation_composition(self):
        # local rot=0, comp rot=90, bottom → 期待 270
        from pcbtool.gui.scene import _silk_world
        c = ComponentInst(designator="U1", footprint="X", side="bottom",
                          rotation=90,
                          silk=[Text(text="X", at=(0, 0), height=ti(40, "mil"),
                                     layer="top_silk", rotation=0)])
        sw = _silk_world(c.silk[0], c)
        self.assertEqual(sw.rotation, 270,
                         f"bottom+rot90 の合成角が 270 でない: {sw.rotation}")

    def test_bottom_pad_layer_flipped(self):
        # bottom 配置の SMD pad は top→bottom に層フリップされる
        from pcbtool.pcb import Pad, PadShape
        c = ComponentInst(designator="U1", footprint="X", side="bottom",
                          pads=[Pad(name="1", at=(0, 0), size=(ti(1, "mm"),
                                                                ti(1, "mm")),
                                    shape=PadShape.RECT, layer="top")])
        scene = self._scene_for(c)
        pad_layers = {it.data(0) for it in scene.items() if it.data(3) == "pad"}
        self.assertEqual(pad_layers, {"bottom"},
                         f"bottom 配置で pad 層がフリップされていない: {pad_layers}")


class TestFootprintLibraryJSON(unittest.TestCase):
    def test_lib_save_load_preserves_silk(self):
        fp = Footprint(name="X", silk=[
            Track(start=(0, 0), end=(ti(2, "mm"), 0), width=ti(6, "mil"),
                  layer="top_silk"),
            Arc(center=(0, 0), radius=ti(15, "mil"), start_angle=0,
                end_angle=360, width=ti(6, "mil"), layer="top_silk"),
            Text(text="{REF}", at=(0, ti(1, "mm")), height=ti(40, "mil"),
                 layer="top_silk"),
        ])
        lib = Library(); lib.add_footprint(fp)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "lib.json"
            lib_save(lib, p)
            lib2 = lib_load(p)
        fp2 = lib2.footprint("X")
        self.assertEqual(len(fp2.silk), 3)
        kinds = sorted(s.KIND for s in fp2.silk)
        self.assertEqual(kinds, ["arc", "text", "track"])


if __name__ == "__main__":
    unittest.main()
