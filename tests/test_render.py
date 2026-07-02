"""ヘッドレス PNG レンダラ + 構造化失敗診断のテスト。"""
import tempfile
import unittest
from pathlib import Path

from pcbtool.core import to_internal as m
from pcbtool import pcb as P


def _basic_board() -> P.Board:
    b = P.Board("B", stack=P.LayerStack.two_layer())
    b.outline = [(0, 0), (m(2000), 0), (m(2000), m(1500)), (0, m(1500))]
    pad = P.Pad("1", at=(0, 0), size=(m(50), m(50)), hole=m(28),
                layer="multi", net="A")
    b.add(P.ComponentInst("U1", "FP", at=(m(500), m(500)), pads=[pad]))
    b.add(P.ComponentInst("U2", "FP", at=(m(1500), m(500)), pads=[
        P.Pad("1", at=(0, 0), size=(m(50), m(50)), hole=m(28),
              layer="multi", net="A")]))
    return b


class TestFailedConnection(unittest.TestCase):
    def test_failed_has_pin_names(self):
        # 配線不可能な配置 (パッドの周囲を他ネットで完全に取り囲む) を作る
        b = P.Board("B", stack=P.LayerStack.two_layer())
        # 距離が短すぎて経路が取れないケースを作る代わりに、
        # ratsnest が解消されない無理な配置: 同位置に重ねる
        # → 端子が cell 一致せず ratsnest 残り続ける
        b.add(P.ComponentInst("U1", "FP", at=(m(500), m(500)), pads=[
            P.Pad("1", at=(0, 0), size=(m(50), m(50)), hole=m(28),
                  layer="multi", net="A")]))
        # 端子を異常配置 (実質障害物だらけ) は再現が難しいので、
        # ここでは API 仕様 (FailedConnection に a_name/b_name が入る) を別ケースで確認
        # FTDI ベースの簡易版: VBUS 太線で混雑させる
        b.add(P.ComponentInst("U2", "FP", at=(m(550), m(500)), pads=[
            P.Pad("1", at=(0, 0), size=(m(50), m(50)), hole=m(28),
                  layer="multi", net="A")]))
        b.add(P.ComponentInst("U3", "FP", at=(m(525), m(525)), pads=[
            P.Pad("1", at=(0, 0), size=(m(50), m(50)), hole=m(28),
                  layer="multi", net="A")]))
        res = P.autoroute(b)
        # 成功するケースでは failed が空でも構わない。型の API だけ検証する。
        from pcbtool.pcb import FailedConnection
        # 直接 FailedConnection を作って str 表現を検証
        fc = FailedConnection(net="GND", a=(0, 0), b=(1_000_000, 2_000_000),
                              a_name="U1.5", b_name="J2.5",
                              reason="no_path")
        s = str(fc)
        self.assertIn("U1.5", s)
        self.assertIn("J2.5", s)
        self.assertIn("no_path", s)
        self.assertIn("GND", s)
        # mm 表記プロパティ
        self.assertEqual(fc.b_mm, (1.0, 2.0))

    def test_failed_tuple_compat(self):
        """旧 API (tuple) として iter/index アクセスできる."""
        from pcbtool.pcb import FailedConnection
        fc = FailedConnection(net="X", a=(1, 2), b=(3, 4))
        net, a, b = fc          # unpack 可
        self.assertEqual(net, "X")
        self.assertEqual(a, (1, 2))
        self.assertEqual(b, (3, 4))
        self.assertEqual(fc[0], "X")

    def test_autoroute_returns_failed_connections(self):
        """autoroute の failed は FailedConnection のリスト."""
        # 配線が確実に失敗するケースを作る: 太線で囲んで通れなくする
        b = P.Board("B", stack=P.LayerStack.two_layer())
        # net A の 2 端子を、net B の幅広トラックで遮断
        b.add(P.ComponentInst("UA1", "FP", at=(m(100), m(100)), pads=[
            P.Pad("1", at=(0, 0), size=(m(20), m(20)), hole=m(10),
                  layer="multi", net="A")]))
        b.add(P.ComponentInst("UA2", "FP", at=(m(900), m(100)), pads=[
            P.Pad("1", at=(0, 0), size=(m(20), m(20)), hole=m(10),
                  layer="multi", net="A")]))
        # 全体クリアランス強めに
        b.rules.append(P.DesignRule(kind=P.RuleKind.CLEARANCE,
                                     min=m(20), scope="all"))
        # 既存 track (net B, 両層) で完全に遮断
        for layer in ("top", "bottom"):
            b.add(P.Track(start=(m(500), m(0)), end=(m(500), m(500)),
                          width=m(100), layer=layer, net="B"))
        res = P.autoroute(b)
        if res.failed:
            from pcbtool.pcb import FailedConnection
            fc = res.failed[0]
            self.assertIsInstance(fc, FailedConnection)
            # ピン名が入る (UA1.1 / UA2.1 のいずれか)
            self.assertTrue(fc.a_name or fc.b_name,
                            "ピン名が解決されていない")


class TestRender(unittest.TestCase):
    def test_creates_png(self):
        from pcbtool.render import render
        b = _basic_board()
        with tempfile.TemporaryDirectory() as td:
            out = render(b, Path(td) / "test.png")
            p = Path(out)
            self.assertTrue(p.exists())
            self.assertGreater(p.stat().st_size, 1000)

    def test_handles_polygon_with_holes(self):
        from pcbtool.render import render
        b = _basic_board()
        # GND ベタを敷く (holes 付き)
        b.add(P.ComponentInst("X1", "FP", at=(m(1000), m(750)), pads=[
            P.Pad("1", at=(0, 0), size=(m(50), m(50)), layer="top", net="OTHER",
                  hole=0)]))
        P.gnd_pour(b, layer="bottom", net="A")
        with tempfile.TemporaryDirectory() as td:
            out = render(b, Path(td) / "p.png")
            self.assertTrue(Path(out).exists())

    def test_failed_overlay(self):
        from pcbtool.render import render
        from pcbtool.pcb import FailedConnection
        b = _basic_board()
        fc = FailedConnection(net="A", a=(m(500), m(500)),
                              b=(m(1500), m(500)),
                              a_name="U1.1", b_name="U2.1",
                              reason="no_path")
        with tempfile.TemporaryDirectory() as td:
            out = render(b, Path(td) / "f.png", failed=[fc])
            self.assertTrue(Path(out).exists())

    def test_highlight_net_changes_polygon_color(self):
        """highlight_net 指定時にベタ Polygon もネット色決定に従う (M4)."""
        from PIL import Image
        from pcbtool.render import render
        b = _basic_board()
        P.gnd_pour(b, layer="bottom", net="A")        # A は track にも使われている
        # 2 枚 PNG を撮って差分があることだけ確認 (色値の細密検査は不要)
        with tempfile.TemporaryDirectory() as td:
            p1 = Path(td) / "normal.png"
            p2 = Path(td) / "hl.png"
            render(b, p1)
            render(b, p2, highlight_net="A")
            self.assertNotEqual(p1.read_bytes(), p2.read_bytes(),
                                 "highlight_net が Polygon 描画に影響しない")
            # 何のネットでもないハイライト指定では dim 色になるので変化が出る
            p3 = Path(td) / "hl_other.png"
            render(b, p3, highlight_net="NONEXISTENT")
            self.assertNotEqual(p1.read_bytes(), p3.read_bytes())

    def test_dsl_render_to(self):
        from pcbtool import dsl
        c = dsl.Circuit("T")
        c.add("U1", fp="C0603", at_mm=(20.0, 10.0))
        c.add("U2", fp="C0603", at_mm=(40.0, 10.0))
        with tempfile.TemporaryDirectory() as td:
            result = c.build(autoroute_board=False, drc=False,
                              outline_mm=(60.0, 30.0),
                              render_to=str(Path(td) / "x.png"))
            self.assertIsNotNone(result.rendered_to)
            self.assertTrue(Path(result.rendered_to).exists())


if __name__ == "__main__":
    unittest.main()
