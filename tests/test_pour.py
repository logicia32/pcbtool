"""GND ベタ (gnd_pour) のテスト。"""
import unittest

from pcbtool.core import to_internal as m
from pcbtool import pcb as P


def _board_with_outline(w_mil=2000, h_mil=2000) -> P.Board:
    b = P.Board("B", stack=P.LayerStack.two_layer())
    b.outline = [(0, 0), (m(w_mil), 0), (m(w_mil), m(h_mil)), (0, m(h_mil))]
    return b


def _pad_part(des, x, y, net, hole=True, plated=True, side="top"):
    # 慣行: フットプリントのパッドは layer="top" 固定で定義し、配置側 side で
    # 物理層を切り替える。_pad_effective_layers が side="bottom" のとき top↔bottom を
    # フリップして「物理層」を返すので、bottom 実装の SMD は side="bottom" のみ指定。
    p = P.Pad("1", at=(0, 0), size=(m(50), m(50)),
              hole=m(28) if hole else 0,
              layer="multi" if hole else "top",
              net=net, plated=plated)
    return P.ComponentInst(des, "FP", at=(m(x), m(y)), pads=[p], side=side)


class TestPolygonHoles(unittest.TestCase):
    def test_default_no_holes(self):
        p = P.Polygon(outline=[(0, 0), (100, 0), (100, 100), (0, 100)])
        self.assertEqual(p.holes, [])

    def test_holes_round_trip(self):
        p = P.Polygon(outline=[(0, 0), (1000, 0), (1000, 1000), (0, 1000)],
                      holes=[[(100, 100), (200, 100), (200, 200), (100, 200)]])
        d = p.to_dict()
        self.assertEqual(len(d["holes"]), 1)
        self.assertEqual(len(d["holes"][0]), 4)
        p2 = P.Polygon.from_dict(d)
        self.assertEqual(p2.holes, p.holes)

    def test_translate_moves_holes(self):
        p = P.Polygon(outline=[(0, 0), (1000, 0), (1000, 1000), (0, 1000)],
                      holes=[[(100, 100), (200, 100), (200, 200), (100, 200)]])
        p.translate(50, 70)
        self.assertEqual(p.holes[0][0], (150, 170))


class TestGndPour(unittest.TestCase):
    def test_pour_added_to_board(self):
        b = _board_with_outline()
        poly = P.gnd_pour(b, layer="bottom", net="GND")
        polys = b.of_kind("polygon")
        self.assertEqual(len(polys), 1)
        self.assertIs(polys[0], poly)
        self.assertEqual(poly.layer, "bottom")
        self.assertEqual(poly.net, "GND")
        self.assertGreaterEqual(len(poly.outline), 3)

    def test_pour_requires_outline(self):
        from pcbtool.core import ValidationError
        b = P.Board("B", stack=P.LayerStack.two_layer())   # outline 未設定
        with self.assertRaises(ValidationError):
            P.gnd_pour(b)

    def test_same_net_pad_not_punched(self):
        # GND パッド (multi 層 = bottom にも在る) はベタに接続するため抜かない
        b = _board_with_outline()
        b.add(_pad_part("U1", 500, 500, "GND", hole=True))
        poly = P.gnd_pour(b, layer="bottom", net="GND")
        self.assertEqual(poly.holes, [])

    def test_other_net_pad_punched(self):
        # 別ネットのパッドは抜く
        b = _board_with_outline()
        b.add(_pad_part("U1", 500, 500, "SIG", hole=True))
        poly = P.gnd_pour(b, layer="bottom", net="GND")
        self.assertEqual(len(poly.holes), 1)

    def test_npth_punched_even_if_same_net(self):
        # NPTH (plated=False = 機構穴) はネット問わず必ず抜く (絶縁固定)
        b = _board_with_outline()
        b.add(_pad_part("H1", 500, 500, "GND", hole=True, plated=False))
        poly = P.gnd_pour(b, layer="bottom", net="GND")
        self.assertEqual(len(poly.holes), 1)

    def test_other_net_track_on_layer_punched(self):
        b = _board_with_outline()
        b.add(P.Track(start=(m(200), m(500)), end=(m(800), m(500)),
                      width=m(10), layer="bottom", net="SIG"))
        poly = P.gnd_pour(b, layer="bottom", net="GND")
        self.assertEqual(len(poly.holes), 1)

    def test_top_track_not_punched_when_pour_on_bottom(self):
        b = _board_with_outline()
        b.add(P.Track(start=(m(200), m(500)), end=(m(800), m(500)),
                      width=m(10), layer="top", net="SIG"))
        poly = P.gnd_pour(b, layer="bottom", net="GND")
        self.assertEqual(poly.holes, [])

    def test_via_other_net_punched(self):
        b = _board_with_outline()
        b.add(P.Via(at=(m(500), m(500)), diameter=m(28), hole=m(16),
                    from_layer="top", to_layer="bottom", net="SIG"))
        poly = P.gnd_pour(b, layer="bottom", net="GND")
        self.assertEqual(len(poly.holes), 1)

    def test_idempotent(self):
        b = _board_with_outline()
        b.add(_pad_part("U1", 500, 500, "SIG"))
        P.gnd_pour(b, layer="bottom", net="GND")
        P.gnd_pour(b, layer="bottom", net="GND")
        polys = b.of_kind("polygon")
        self.assertEqual(len(polys), 1)    # 重複しない

    def test_explicit_clearance(self):
        b = _board_with_outline()
        b.add(_pad_part("U1", 500, 500, "SIG", hole=False))
        poly = P.gnd_pour(b, layer="top", net="GND", clearance=m(30))
        # パッド 50mil 四角 + clearance 30mil 両側 → hole の半幅 = 25+30 = 55mil
        hole = poly.holes[0]
        xs = [p[0] for p in hole]; ys = [p[1] for p in hole]
        self.assertEqual(max(xs) - min(xs), 2 * m(55))
        self.assertEqual(max(ys) - min(ys), 2 * m(55))


class TestPourGerber(unittest.TestCase):
    def test_lpc_emitted_for_holes(self):
        from pcbtool.mfg.gerber import layer_gerber
        b = _board_with_outline()
        b.add(_pad_part("U1", 500, 500, "SIG", hole=False))
        P.gnd_pour(b, layer="top", net="GND")
        gbr = layer_gerber(b, "top")
        # outline 領域 + hole 抜き → LPC が含まれる
        self.assertIn("%LPC*%", gbr)
        self.assertIn("%LPD*%", gbr)
        self.assertGreaterEqual(gbr.count("G36*"), 2)    # outline + 少なくとも 1 hole

    def test_no_lpc_without_holes(self):
        from pcbtool.mfg.gerber import layer_gerber
        b = _board_with_outline()
        P.gnd_pour(b, layer="top", net="GND")            # 抜き無し
        gbr = layer_gerber(b, "top")
        self.assertNotIn("%LPC*%", gbr)

    def test_region_emitted_before_flashes(self):
        """LPC で抜く領域は他ネットの pad/track より前に出力される必要がある.

        Why: Gerber RS-274X の clear polarity (LPC) は重なる既存画像も消すため、
        pad/track を先に描画してから LPC で抜くと、anti-pad が pad 自体を削る。
        """
        from pcbtool.mfg.gerber import layer_gerber
        b = _board_with_outline()
        b.add(_pad_part("U1", 500, 500, "SIG", hole=False))
        P.gnd_pour(b, layer="top", net="GND")
        gbr = layer_gerber(b, "top")
        lpd_after_clear = gbr.find("%LPD*%")
        first_d03 = gbr.find("D03*")
        first_d01_track = -1
        for line in gbr.splitlines():
            if "D01*" in line and "D02*" not in line:
                # D02*->D01* の D01 (描画終了) は region/draw 両方使うが、
                # ここでは region G36 ブロック外の draw を探す
                pass
        self.assertGreater(lpd_after_clear, 0, "LPD が出ていない (LPC 抜きが無い?)")
        self.assertGreater(first_d03, lpd_after_clear,
                           f"pad の D03 が LPD より前に出ている (LPC が pad を削る): "
                           f"LPD@{lpd_after_clear}, D03@{first_d03}")


class TestPourRatsnest(unittest.TestCase):
    """同ネットの Polygon が ratsnest 計算で端子を結合する."""

    def test_pour_connects_same_net_terminals(self):
        b = _board_with_outline()
        b.add(_pad_part("U1", 500, 500, "GND"))
        b.add(_pad_part("U2", 1500, 1500, "GND"))
        # 配線無しならラッツネスト 1
        self.assertEqual(len(P.ratsnest(b)), 1)
        # ベタを敷けば 0 (両端子がベタ内に取り込まれる)
        P.gnd_pour(b, layer="bottom", net="GND")
        self.assertEqual(len(P.ratsnest(b)), 0)

    def test_pour_does_not_connect_other_net(self):
        b = _board_with_outline()
        b.add(_pad_part("U1", 500, 500, "SIG"))
        b.add(_pad_part("U2", 1500, 1500, "SIG"))
        P.gnd_pour(b, layer="bottom", net="GND")
        # SIG は別ネットなので未配線のまま
        self.assertEqual(len(P.ratsnest(b)), 1)

    def test_top_smd_not_connected_by_bottom_pour(self):
        """Top SMD パッドは bottom pour にビアなしで導通しない (層チェック)."""
        b = _board_with_outline()
        # SMD パッド (hole=0, layer="top") を 2 つ。bottom pour に乗せても繋がらない
        b.add(_pad_part("U1", 500, 500, "GND", hole=False, side="top"))
        b.add(_pad_part("U2", 1500, 1500, "GND", hole=False, side="top"))
        P.gnd_pour(b, layer="bottom", net="GND")
        # 両端子は top のみ。bottom pour と層が一致しない → ratsnest は残る
        self.assertEqual(len(P.ratsnest(b)), 1,
                         "top SMD が bottom pour で誤接続されている")

    def test_bottom_smd_connected_by_bottom_pour(self):
        """Bottom 面の SMD パッドは bottom pour と導通する."""
        b = _board_with_outline()
        b.add(_pad_part("U1", 500, 500, "GND", hole=False, side="bottom"))
        b.add(_pad_part("U2", 1500, 1500, "GND", hole=False, side="bottom"))
        P.gnd_pour(b, layer="bottom", net="GND")
        self.assertEqual(len(P.ratsnest(b)), 0)

    def test_top_smd_connected_via_via(self):
        """Top SMD でも、bottom pour 内側にビアがあれば導通する."""
        b = _board_with_outline()
        b.add(_pad_part("U1", 500, 500, "GND", hole=False, side="top"))
        b.add(_pad_part("U2", 1500, 1500, "GND", hole=False, side="top"))
        # U1 の真上にビア (top↔bottom 貫通) → top パッドと bottom pour を繋ぐ
        b.add(P.Via(at=(m(500), m(500)), diameter=m(28), hole=m(16),
                    from_layer="top", to_layer="bottom", net="GND"))
        # U2 にもビアを置いて両者を bottom 経由で結合
        b.add(P.Via(at=(m(1500), m(1500)), diameter=m(28), hole=m(16),
                    from_layer="top", to_layer="bottom", net="GND"))
        P.gnd_pour(b, layer="bottom", net="GND")
        # U1/U2 は top のみだが、同座標のビアが bottom に在り pour と導通
        # net_terminals_with_layers は同座標で union するので、両 pad は
        # 「top ∪ bottom」の層集合を持ち、bottom pour と結合できる
        self.assertEqual(len(P.ratsnest(b)), 0)

    def test_pour_outside_terminal_not_connected_x(self):
        # ベタの外側に在る端子はベタに繋がらない
        b = P.Board("B", stack=P.LayerStack.two_layer())
        b.outline = [(0, 0), (m(1000), 0), (m(1000), m(1000)), (0, m(1000))]
        # 端子 2 つ。1 つはベタ outline 外 (5000mil)
        b.add(_pad_part("U1", 500, 500, "GND"))
        b.add(_pad_part("U2", 5000, 5000, "GND"))
        # ベタの outline を 1000x1000 に固定 (board.outline 使用)
        P.gnd_pour(b, layer="bottom", net="GND")
        # U2 はベタ外 → まだ未配線
        self.assertEqual(len(P.ratsnest(b)), 1)


class TestPourDrc(unittest.TestCase):
    """ベタと他ネット導体の clearance を DRC が検出する."""

    def _board_with_clearance(self, clearance_mil=10):
        b = _board_with_outline()
        b.rules.append(P.DesignRule(kind=P.RuleKind.CLEARANCE,
                                     min=m(clearance_mil), scope="all"))
        return b

    def test_clean_pour_passes(self):
        # 生成直後の pour は自身が clearance を確保しているので違反 0
        b = self._board_with_clearance()
        b.add(_pad_part("U1", 500, 500, "SIG"))
        P.gnd_pour(b, layer="bottom", net="GND")
        issues = [i for i in P.run_drc(b) if i.kind == "pour_clearance"]
        self.assertEqual(issues, [])

    def test_track_too_close_to_pour_edge(self):
        # pour 後に手で track を追加して、pour 外輪に近すぎる場合に違反検出
        b = self._board_with_clearance(clearance_mil=20)
        P.gnd_pour(b, layer="bottom", net="GND")
        # pour 外輪 (y=0) のすぐ脇 (y=5mil) に bottom track を引く → 違反
        b.add(P.Track(start=(m(100), m(5)), end=(m(900), m(5)),
                      width=m(10), layer="bottom", net="SIG"))
        issues = [i for i in P.run_drc(b) if i.kind == "pour_clearance"]
        self.assertGreater(len(issues), 0,
                           f"pour 外輪近接の track が検出されない: {P.run_drc(b)}")

    def test_track_far_from_pour_edge_passes(self):
        # 十分離れていれば違反無し
        b = self._board_with_clearance(clearance_mil=10)
        P.gnd_pour(b, layer="bottom", net="GND")
        b.add(P.Track(start=(m(500), m(500)), end=(m(900), m(500)),
                      width=m(10), layer="bottom", net="SIG"))
        # この track は pour 内部なので「ベタ侵入」違反になる
        issues = [i for i in P.run_drc(b) if i.kind == "pour_clearance"]
        self.assertGreater(len(issues), 0)
        self.assertIn("ベタ侵入", issues[0].message)

    def test_other_layer_not_checked(self):
        # top track は bottom pour と clearance 検査しない
        b = self._board_with_clearance()
        P.gnd_pour(b, layer="bottom", net="GND")
        b.add(P.Track(start=(m(100), m(5)), end=(m(900), m(5)),
                      width=m(10), layer="top", net="SIG"))
        issues = [i for i in P.run_drc(b) if i.kind == "pour_clearance"]
        self.assertEqual(issues, [])

    def test_same_net_track_no_violation(self):
        # 同ネット (GND) の track は pour と接触しても違反にしない (むしろ導通)
        b = self._board_with_clearance()
        P.gnd_pour(b, layer="bottom", net="GND")
        b.add(P.Track(start=(m(500), m(500)), end=(m(900), m(500)),
                      width=m(10), layer="bottom", net="GND"))
        issues = [i for i in P.run_drc(b) if i.kind == "pour_clearance"]
        self.assertEqual(issues, [])


class TestPourDsl(unittest.TestCase):
    def test_build_with_gnd_pour_layer(self):
        from pcbtool import dsl
        c = dsl.Circuit("T")
        u1 = c.add("U1", fp="C0603", at_mm=(20.0, 20.0))
        u2 = c.add("U2", fp="C0603", at_mm=(40.0, 20.0))
        c.net("GND", u1[1], u2[1])
        c.net("SIG", u1[2], u2[2])
        result = c.build(autoroute_board=True, drc=False,
                         outline_mm=(60.0, 40.0),
                         gnd_pour_layer="bottom")
        polys = result.board.of_kind("polygon")
        self.assertEqual(len(polys), 1)
        self.assertEqual(polys[0].net, "GND")
        self.assertEqual(polys[0].layer, "bottom")


if __name__ == "__main__":
    unittest.main()
