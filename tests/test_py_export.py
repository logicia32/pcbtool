"""Python 書き出し (Phase 7) のテスト.

- to_python: 出力スクリプトを exec → Board が再構築でき、主要属性が一致
- 各 entity 種別 (Track/Via/Pad/Polygon/Text/Arc/Fill/ComponentInst) のラウンドトリップ
- ルールプリセット検出
- GUI 統合: export_python / export_png ファイル生成
"""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pcbtool import pcb as P
from pcbtool.core import to_internal as m
from pcbtool.pcb import io, py_export


def _eval_script(src: str):
    """生成 Python を exec して board を取り出す."""
    g: dict = {}
    exec(compile(src, "<generated>", "exec"), g)
    return g["board"]


class TestPyExportRoundtrip(unittest.TestCase):
    def test_minimal_board(self):
        b = P.Board("Min", stack=P.LayerStack.two_layer())
        b.outline = [(0, 0), (m(1000), 0),
                     (m(1000), m(800)), (0, m(800))]
        src = py_export.to_python(b)
        b2 = _eval_script(src)
        self.assertEqual(b2.name, "Min")
        self.assertEqual(b2.outline, b.outline)
        self.assertEqual(len(b2.stack.copper), 2)

    def test_track_roundtrip(self):
        b = P.Board("T")
        b.add(P.Track(start=(m(0), m(0)), end=(m(500), m(0)),
                      width=m(10), layer="top", net="N1"))
        b2 = _eval_script(py_export.to_python(b))
        tracks = b2.of_kind("track")
        self.assertEqual(len(tracks), 1)
        self.assertEqual(tracks[0].start, (m(0), m(0)))
        self.assertEqual(tracks[0].end, (m(500), m(0)))
        self.assertEqual(tracks[0].width, m(10))
        self.assertEqual(tracks[0].net, "N1")

    def test_via_roundtrip(self):
        b = P.Board("V")
        b.add(P.Via(at=(m(100), m(100)), diameter=m(20), hole=m(8),
                    from_layer="top", to_layer="bottom", net="GND"))
        b2 = _eval_script(py_export.to_python(b))
        vias = b2.of_kind("via")
        self.assertEqual(len(vias), 1)
        self.assertEqual(vias[0].diameter, m(20))
        self.assertEqual(vias[0].net, "GND")

    def test_pad_npth_roundtrip(self):
        b = P.Board("P")
        b.add(P.Pad(name="", at=(m(50), m(50)),
                    size=(m(200), m(200)), shape=P.PadShape.ROUND,
                    hole=m(125), layer="multi", net="", plated=False))
        b2 = _eval_script(py_export.to_python(b))
        pads = b2.of_kind("pad")
        self.assertEqual(len(pads), 1)
        self.assertEqual(pads[0].hole, m(125))
        self.assertFalse(pads[0].plated)

    def test_polygon_with_holes_roundtrip(self):
        b = P.Board("PG")
        b.add(P.Polygon(
            outline=[(0, 0), (m(500), 0), (m(500), m(500)), (0, m(500))],
            layer="top", net="GND",
            holes=[[(m(100), m(100)), (m(200), m(100)),
                    (m(200), m(200)), (m(100), m(200))]]))
        b2 = _eval_script(py_export.to_python(b))
        polys = b2.of_kind("polygon")
        self.assertEqual(len(polys), 1)
        self.assertEqual(polys[0].net, "GND")
        self.assertEqual(len(polys[0].holes), 1)
        self.assertEqual(len(polys[0].holes[0]), 4)

    def test_text_roundtrip(self):
        b = P.Board("X")
        b.add(P.Text(text="LOGO", at=(m(10), m(10)),
                     height=m(40), layer="top_silk", rotation=90))
        b2 = _eval_script(py_export.to_python(b))
        texts = b2.of_kind("text")
        self.assertEqual(texts[0].text, "LOGO")
        self.assertEqual(texts[0].rotation, 90)

    def test_arc_and_fill_roundtrip(self):
        b = P.Board("AF")
        b.add(P.Arc(center=(m(100), m(100)), radius=m(50),
                    start_angle=0, end_angle=180,
                    width=m(5), layer="top_silk"))
        b.add(P.Fill(p1=(0, 0), p2=(m(50), m(50)),
                     layer="top", net="N"))
        b2 = _eval_script(py_export.to_python(b))
        self.assertEqual(len(b2.of_kind("arc")), 1)
        self.assertEqual(len(b2.of_kind("fill")), 1)

    def test_component_inst_roundtrip(self):
        from pcbtool import library
        fp = library.builtin().footprints["AXIAL0.3"]
        comp = fp.instantiate("U1", at=(m(500), m(500)),
                              rotation=90, side="bottom")
        b = P.Board("C")
        b.add(comp)
        b2 = _eval_script(py_export.to_python(b))
        comps = b2.of_kind("component")
        self.assertEqual(len(comps), 1)
        self.assertEqual(comps[0].designator, "U1")
        self.assertEqual(comps[0].rotation, 90)
        self.assertEqual(comps[0].side, "bottom")
        # 元と同じ pad 数を維持
        self.assertEqual(len(comps[0].pads), len(comp.pads))


class TestPyExportRules(unittest.TestCase):
    def test_detects_standard_preset(self):
        b = P.Board("S")
        # default は standard preset と同じ
        src = py_export.to_python(b)
        self.assertIn("apply_preset", src)
        self.assertIn("'standard'", src)

    def test_detects_fine_preset(self):
        b = P.Board("F")
        b.rules = P.apply_preset(b.rules, "fine")
        src = py_export.to_python(b)
        self.assertIn("'fine'", src)
        b2 = _eval_script(src)
        # CLEARANCE が fine 値 (6mil) になっているはず
        clr = [r for r in b2.rules
               if r.kind == P.RuleKind.CLEARANCE
               and (r.scope or "all") == "all"][0]
        self.assertEqual(clr.min, m(6, "mil"))

    def test_preserves_per_net_rule(self):
        b = P.Board("N")
        b.rules.append(P.DesignRule(
            kind=P.RuleKind.CLEARANCE, min=m(30), scope="net:HV"))
        src = py_export.to_python(b)
        b2 = _eval_script(src)
        hv = [r for r in b2.rules if r.scope == "net:HV"]
        self.assertEqual(len(hv), 1)
        self.assertEqual(hv[0].min, m(30))

    def test_custom_rules_not_matching_preset(self):
        b = P.Board("X")
        # standard とは違う独自 rule にする
        b.rules = [P.DesignRule(kind=P.RuleKind.CLEARANCE, min=m(7))]
        src = py_export.to_python(b)
        # apply_preset で表現できないので個別 list を書く
        self.assertNotIn("apply_preset", src)
        b2 = _eval_script(src)
        self.assertEqual(len(b2.rules), 1)


class TestPyExportSaveFile(unittest.TestCase):
    def test_save_python_writes_file(self):
        b = P.Board("W")
        b.outline = [(0, 0), (m(100), 0), (m(100), m(100)), (0, m(100))]
        td = tempfile.mkdtemp()
        out = Path(td) / "out.py"
        path = py_export.save_python(b, str(out))
        self.assertTrue(Path(path).exists())
        src = Path(path).read_text(encoding="utf-8")
        self.assertIn("from pcbtool import pcb as P", src)


def _make_board_file():
    b = P.Board("E", stack=P.LayerStack.two_layer())
    b.outline = [(0, 0), (m(2000), 0),
                 (m(2000), m(1500)), (0, m(1500))]
    b.add(P.Track(start=(m(100), m(100)), end=(m(500), m(100)),
                  width=m(10), layer="top", net="N1"))
    td = tempfile.mkdtemp(); path = Path(td) / "e.pcb.json"
    io.save(b, str(path))
    return str(path), td


class TestExportGUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls._app = QApplication.instance() or QApplication(["test"])

    def _open(self, path):
        from pcbtool.gui.app import MainWindow
        return MainWindow(path)

    def test_export_python_via_method(self):
        path, td = _make_board_file()
        win = self._open(path)
        out = str(Path(td) / "out.py")
        saved = win.export_python(dest=out)
        self.assertEqual(saved, out)
        self.assertTrue(Path(saved).exists())
        src = Path(saved).read_text(encoding="utf-8")
        self.assertIn("from pcbtool import pcb as P", src)
        # 再 exec で同名の Board が得られる
        b2 = _eval_script(src)
        self.assertEqual(b2.name, "E")
        self.assertEqual(len(b2.of_kind("track")), 1)

    def test_export_png_via_method(self):
        path, td = _make_board_file()
        win = self._open(path)
        out = str(Path(td) / "out.png")
        saved = win.export_png(dest=out)
        self.assertEqual(saved, out)
        self.assertTrue(Path(saved).exists())
        # 0 バイトでないこと
        self.assertGreater(Path(saved).stat().st_size, 100)

    def test_export_rejected_during_outline_edit(self):
        path, td = _make_board_file()
        win = self._open(path)
        win.toggle_outline_edit()
        out = str(Path(td) / "blocked.py")
        ret = win.export_python(dest=out)
        self.assertIsNone(ret)
        self.assertFalse(Path(out).exists())
        win.on_escape()


if __name__ == "__main__":
    unittest.main()
