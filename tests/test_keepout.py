"""Keep-out 層 (禁止領域) のテスト。"""
import unittest

from pcbtool.core import to_internal as m
from pcbtool import pcb as P


def _make_board():
    b = P.Board("KO", stack=P.LayerStack.two_layer())
    b.outline = [(0, 0), (m(2000), 0), (m(2000), m(1000)), (0, m(1000))]
    return b


class TestKeepoutLayers(unittest.TestCase):
    def test_layers_present(self):
        st = P.LayerStack.two_layer()
        names = [l.name for l in st.layers]
        self.assertIn("keepout", names)
        self.assertIn("top_keepout", names)
        self.assertIn("bottom_keepout", names)

    def test_layer_types(self):
        st = P.LayerStack.two_layer()
        for n in ("keepout", "top_keepout", "bottom_keepout"):
            self.assertEqual(st.layer(n).type, P.LayerType.KEEPOUT)


class TestKeepoutAutoroute(unittest.TestCase):
    """keepout polygon が autoroute の障害物として機能する."""

    def test_all_layer_keepout_blocks_routing(self):
        # 2 端子の間に矩形 keepout を置くと autoroute が通れず失敗する
        b = _make_board()
        b.add(P.ComponentInst("U1", "FP", at=(m(200), m(500)), pads=[
            P.Pad("1", at=(0, 0), size=(m(40), m(40)), hole=m(20),
                  layer="multi", net="A")]))
        b.add(P.ComponentInst("U2", "FP", at=(m(1800), m(500)), pads=[
            P.Pad("1", at=(0, 0), size=(m(40), m(40)), hole=m(20),
                  layer="multi", net="A")]))
        # 中央に縦長 keepout (両層)
        b.add(P.Polygon(
            outline=[(m(900), 0), (m(1100), 0),
                     (m(1100), m(1000)), (m(900), m(1000))],
            layer="keepout"))
        res = P.autoroute(b)
        self.assertEqual(res.routed, 0)
        self.assertEqual(res.remaining, 1)

    def test_top_only_keepout_allows_bottom_via(self):
        # top_keepout のみ → autoroute は bottom 経由で配線できる
        b = _make_board()
        b.add(P.ComponentInst("U1", "FP", at=(m(200), m(500)), pads=[
            P.Pad("1", at=(0, 0), size=(m(40), m(40)), hole=m(20),
                  layer="multi", net="A")]))
        b.add(P.ComponentInst("U2", "FP", at=(m(1800), m(500)), pads=[
            P.Pad("1", at=(0, 0), size=(m(40), m(40)), hole=m(20),
                  layer="multi", net="A")]))
        b.add(P.Polygon(
            outline=[(m(900), 0), (m(1100), 0),
                     (m(1100), m(1000)), (m(900), m(1000))],
            layer="top_keepout"))
        res = P.autoroute(b)
        # multi 層パッドなので bottom 経由で繋げる
        self.assertEqual(res.routed, 1)
        self.assertEqual(res.remaining, 0)

    def test_keepout_outside_routing_path_does_not_block(self):
        # keepout が端子間の経路から離れていれば影響なし
        b = _make_board()
        b.add(P.ComponentInst("U1", "FP", at=(m(200), m(500)), pads=[
            P.Pad("1", at=(0, 0), size=(m(40), m(40)), hole=m(20),
                  layer="multi", net="A")]))
        b.add(P.ComponentInst("U2", "FP", at=(m(800), m(500)), pads=[
            P.Pad("1", at=(0, 0), size=(m(40), m(40)), hole=m(20),
                  layer="multi", net="A")]))
        # 全く違う場所に keepout
        b.add(P.Polygon(
            outline=[(m(1500), m(800)), (m(1700), m(800)),
                     (m(1700), m(950)), (m(1500), m(950))],
            layer="keepout"))
        res = P.autoroute(b)
        self.assertEqual(res.routed, 1)


class TestKeepoutDrc(unittest.TestCase):
    """DRC が keep-out 違反を検出する."""

    def test_pad_in_keepout(self):
        b = _make_board()
        b.add(P.ComponentInst("U1", "FP", at=(m(500), m(500)), pads=[
            P.Pad("1", at=(0, 0), size=(m(40), m(40)), hole=m(20),
                  layer="multi", net="A")]))
        b.add(P.Polygon(
            outline=[(m(400), m(400)), (m(600), m(400)),
                     (m(600), m(600)), (m(400), m(600))],
            layer="keepout"))
        issues = [i for i in P.run_drc(b) if i.kind == "keepout"]
        self.assertGreater(len(issues), 0)

    def test_track_in_keepout(self):
        b = _make_board()
        b.add(P.Track(start=(m(500), m(500)), end=(m(700), m(500)),
                      width=m(10), layer="top", net="A"))
        b.add(P.Polygon(
            outline=[(m(400), m(400)), (m(600), m(400)),
                     (m(600), m(600)), (m(400), m(600))],
            layer="top_keepout"))
        issues = [i for i in P.run_drc(b) if i.kind == "keepout"]
        self.assertGreater(len(issues), 0)

    def test_track_on_other_layer_not_violated(self):
        # top_keepout は top track のみ検出
        b = _make_board()
        b.add(P.Track(start=(m(500), m(500)), end=(m(700), m(500)),
                      width=m(10), layer="bottom", net="A"))
        b.add(P.Polygon(
            outline=[(m(400), m(400)), (m(600), m(400)),
                     (m(600), m(600)), (m(400), m(600))],
            layer="top_keepout"))
        issues = [i for i in P.run_drc(b) if i.kind == "keepout"]
        self.assertEqual(issues, [])

    def test_no_keepout_no_violation(self):
        b = _make_board()
        b.add(P.Track(start=(m(500), m(500)), end=(m(700), m(500)),
                      width=m(10), layer="top", net="A"))
        issues = [i for i in P.run_drc(b) if i.kind == "keepout"]
        self.assertEqual(issues, [])


class TestKeepoutDsl(unittest.TestCase):
    def test_keepout_rect_creates_polygon(self):
        from pcbtool import dsl
        c = dsl.Circuit("T")
        c.add("U1", fp="C0603", at_mm=(20.0, 20.0))
        c.keepout_rect((10.0, 10.0), (15.0, 30.0), layer="all")
        result = c.build(autoroute_board=False, drc=False,
                          outline_mm=(50.0, 40.0))
        polys = [p for p in result.board.of_kind("polygon")
                 if p.layer in ("keepout", "top_keepout", "bottom_keepout")]
        self.assertEqual(len(polys), 1)
        self.assertEqual(polys[0].layer, "keepout")

    def test_keepout_top_layer(self):
        from pcbtool import dsl
        c = dsl.Circuit("T")
        c.add("U1", fp="C0603", at_mm=(20.0, 20.0))
        c.keepout_rect((10.0, 10.0), (15.0, 30.0), layer="top")
        result = c.build(autoroute_board=False, drc=False,
                          outline_mm=(50.0, 40.0))
        polys = result.board.of_kind("polygon")
        self.assertEqual(polys[0].layer, "top_keepout")

    def test_keepout_blocks_route_via_dsl(self):
        from pcbtool import dsl
        c = dsl.Circuit("T")
        c.add("U1", fp="C0603", at_mm=(10.0, 20.0))
        c.add("U2", fp="C0603", at_mm=(40.0, 20.0))
        c.net("A", ("U1", "1"), ("U2", "1"))
        # 中央に縦長 keepout
        c.keepout_rect((23.0, 0), (27.0, 40.0), layer="all")
        result = c.build(autoroute_board=True, drc=False,
                          outline_mm=(50.0, 40.0))
        # 縦長 keep-out で配線できない
        self.assertEqual(result.routed, 0)

    def test_invalid_layer_rejected(self):
        from pcbtool import dsl
        from pcbtool.core import ValidationError
        c = dsl.Circuit("T")
        with self.assertRaises(ValidationError):
            c.keepout_rect((0, 0), (1, 1), layer="middle")


class TestKeepoutPolygon(unittest.TestCase):
    """v0.15: 多角形 (非矩形) の keep-out 判定が正しく動くか."""

    def test_l_shape_keepout_does_not_overblock(self):
        """L 字 keep-out の凹部 (本来は OK な領域) を誤判定しないこと."""
        b = _make_board()
        # L 字 polygon (左下を欠く):
        #   (200,200)→(800,200)→(800,800)→(500,800)→(500,500)→(200,500)→(200,200)
        b.add(P.Polygon(
            outline=[(m(200), m(200)), (m(800), m(200)), (m(800), m(800)),
                     (m(500), m(800)), (m(500), m(500)), (m(200), m(500))],
            layer="keepout"))
        # L 字の "欠けた左上" 領域 (x∈[200,500], y∈[500,800]) は本来 OK
        b.add(P.Track(start=(m(300), m(700)), end=(m(400), m(700)),
                      width=m(10), layer="top", net="A"))
        issues = [i for i in P.run_drc(b) if i.kind == "keepout"]
        self.assertEqual(issues, [],
                         "L 字 keep-out の凹部 (空き) が誤検出された")

    def test_l_shape_keepout_inside_arm(self):
        """L 字の腕の中に track があれば検出されること."""
        b = _make_board()
        b.add(P.Polygon(
            outline=[(m(200), m(200)), (m(800), m(200)), (m(800), m(800)),
                     (m(500), m(800)), (m(500), m(500)), (m(200), m(500))],
            layer="keepout"))
        # L 字の縦腕 (x∈[500,800], y∈[200,800]) の中
        b.add(P.Track(start=(m(600), m(400)), end=(m(700), m(400)),
                      width=m(10), layer="top", net="A"))
        issues = [i for i in P.run_drc(b) if i.kind == "keepout"]
        self.assertGreater(len(issues), 0)

    def test_track_traverses_keepout_both_endpoints_outside(self):
        """両端が keep-out の外でも、中央を貫通する track は検出されること."""
        b = _make_board()
        b.add(P.Polygon(
            outline=[(m(400), m(400)), (m(600), m(400)),
                     (m(600), m(600)), (m(400), m(600))],
            layer="top_keepout"))
        # 両端が keep-out の外 (x=300 と x=700) で内部を貫通
        b.add(P.Track(start=(m(300), m(500)), end=(m(700), m(500)),
                      width=m(10), layer="top", net="A"))
        issues = [i for i in P.run_drc(b) if i.kind == "keepout"]
        self.assertGreater(len(issues), 0,
                           "keep-out を貫通する track が見逃された")


class TestEdgeClearanceDrc(unittest.TestCase):
    def test_track_too_close_to_edge(self):
        b = _make_board()
        # outline は (0,0)-(2000,1000)mil。y=0 のすぐ近く (y=5mil) に track
        b.add(P.Track(start=(m(500), m(5)), end=(m(1500), m(5)),
                      width=m(10), layer="top", net="A"))
        issues = [i for i in P.run_drc(b) if i.kind == "edge_clearance"]
        self.assertGreater(len(issues), 0,
                           f"基板外形に近い track が検出されない")

    def test_track_far_from_edge_ok(self):
        b = _make_board()
        b.add(P.Track(start=(m(500), m(500)), end=(m(1500), m(500)),
                      width=m(10), layer="top", net="A"))
        issues = [i for i in P.run_drc(b) if i.kind == "edge_clearance"]
        self.assertEqual(issues, [])

    def test_no_outline_no_check(self):
        # outline 未設定なら edge_clearance は何も検査しない
        b = P.Board("X", stack=P.LayerStack.two_layer())
        b.add(P.Track(start=(m(0), m(0)), end=(m(100), m(0)),
                      width=m(10), layer="top", net="A"))
        issues = [i for i in P.run_drc(b) if i.kind == "edge_clearance"]
        self.assertEqual(issues, [])

    def test_custom_threshold_via_rule(self):
        """kind=RuleKind.EDGE_CLEARANCE の DesignRule で閾値上書き可能."""
        b = _make_board()
        # 40mil 離れた track (端点 y=40mil, halfwidth=5mil → 距離 35mil)
        b.add(P.Track(start=(m(500), m(40)), end=(m(1500), m(40)),
                      width=m(10), layer="top", net="A"))
        # 既定 (12mil) では合格
        issues = [i for i in P.run_drc(b) if i.kind == "edge_clearance"]
        self.assertEqual(issues, [])
        # 閾値 50mil に上書き → 35mil < 50mil で違反になる
        b.rules.append(P.DesignRule(kind=P.RuleKind.EDGE_CLEARANCE, min=m(50)))
        issues = [i for i in P.run_drc(b) if i.kind == "edge_clearance"]
        self.assertGreater(len(issues), 0,
                           "50mil 閾値で 35mil の track が違反にならない")

    def test_rule_kind_edge_clearance_constructible(self):
        """DesignRule(kind="edge_clearance") 文字列指定でも __post_init__ が通る."""
        r = P.DesignRule(kind="edge_clearance", min=m(20))
        self.assertEqual(r.kind, P.RuleKind.EDGE_CLEARANCE)
        self.assertEqual(r.min, m(20))


if __name__ == "__main__":
    unittest.main()
