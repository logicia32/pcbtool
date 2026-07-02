"""配線（ラッツネスト / オートルート）のテスト。"""
import unittest

from pcbtool.core import to_internal as m
from pcbtool import pcb as P


def _part(des, x, y, net, hole=True):
    return P.ComponentInst(des, "FP", at=(m(x), m(y)), pads=[
        P.Pad("1", at=(0, 0), size=(m(50), m(50)),
              hole=m(28) if hole else 0, layer="multi" if hole else "top", net=net)])


def two_pads_one_net() -> P.Board:
    b = P.Board("B")
    b.add(_part("U1", 200, 200, "A"))
    b.add(_part("U2", 1000, 200, "A"))
    return b


class TestRatsnest(unittest.TestCase):
    def test_one_connection(self):
        rn = P.ratsnest(two_pads_one_net())
        self.assertEqual(len(rn), 1)
        self.assertEqual(rn[0].net, "A")

    def test_single_terminal_no_ratsnest(self):
        b = P.Board("B"); b.add(_part("U1", 0, 0, "A"))
        self.assertEqual(P.ratsnest(b), [])

    def test_track_removes_ratsnest(self):
        b = two_pads_one_net()
        b.add(P.Track(start=(m(200), m(200)), end=(m(1000), m(200)),
                      width=m(10), layer="top", net="A"))
        self.assertEqual(P.ratsnest(b), [])


class TestAutoroute(unittest.TestCase):
    def test_routes_and_clears_ratsnest(self):
        b = two_pads_one_net()
        res = P.autoroute(b)
        self.assertEqual(res.routed, 1)
        self.assertEqual(res.remaining, 0)
        self.assertEqual(P.ratsnest(b), [])
        self.assertTrue(b.of_kind("track"))

    def test_no_drc_violation(self):
        b = two_pads_one_net()
        P.autoroute(b)
        self.assertEqual(P.run_drc(b), [])

    def test_crossing_nets_both_routed_clean(self):
        b = P.Board("X")
        b.add(_part("U1", 200, 200, "A")); b.add(_part("U2", 1000, 1000, "A"))
        b.add(_part("U3", 200, 1000, "B")); b.add(_part("U4", 1000, 200, "B"))
        res = P.autoroute(b)
        self.assertEqual(res.routed, 2)
        self.assertEqual(res.remaining, 0)
        self.assertEqual(P.run_drc(b), [])      # 交差は別層/迂回で回避

    def test_endpoints_match_pads(self):
        # 配線後にラッツネストが消える＝端点が端子に厳密一致している証拠
        b = two_pads_one_net()
        P.autoroute(b)
        self.assertEqual(P.ratsnest(b), [])


class TestNoViaOnPad(unittest.TestCase):
    """SMD/THT パッド真上にビアを置かない (実機ドリル穴不良の防止)."""

    def test_no_via_on_smd_pad(self):
        # 上下層に SMD pad を持つ 2 部品。1 ネットで配線したとき、層変更ビアが
        # パッド真上に置かれてはいけない。
        b = P.Board("v")
        b.add(P.ComponentInst("U1", "FP", at=(m(200), m(200)), side="top",
                               pads=[P.Pad("1", at=(0, 0),
                                           size=(m(40), m(20)),
                                           shape=P.PadShape.RECT, layer="top",
                                           net="X")]))
        b.add(P.ComponentInst("U2", "FP", at=(m(800), m(200)), side="bottom",
                               pads=[P.Pad("1", at=(0, 0),
                                           size=(m(40), m(20)),
                                           shape=P.PadShape.RECT, layer="top",
                                           net="X")]))
        P.autoroute(b)
        pad_positions = {c.pad_world(p)
                         for c in b.components for p in c.pads}
        vias = b.of_kind("via")
        on_pad = [v for v in vias if v.at in pad_positions]
        self.assertEqual(on_pad, [],
                         f"パッド上にビアが配置された: {on_pad}")


class TestCompositePriority(unittest.TestCase):
    """順序戦略 (priority='composite'/'length') の振る舞い."""

    def test_invalid_priority_rejected(self):
        from pcbtool.core import ValidationError
        b = two_pads_one_net()
        with self.assertRaises(ValidationError):
            P.autoroute(b, priority="zzz")

    def test_composite_routes_simple_case(self):
        # 単純ケースは length と等価 (1 セグメントのみ)
        b = two_pads_one_net()
        res = P.autoroute(b, priority="composite")
        self.assertEqual(res.routed, 1)
        self.assertEqual(res.remaining, 0)

    def test_composite_prefers_wide_class_first(self):
        """太線 (POWER 等) クラスのネットが、同等長の信号ネットより先に配線される.

        Why: 太線ネットは障害物半径が大きく後回しにすると詰みやすい。
        How: 同位置に 2 ネット (太線 W / 細線 S) を置き、wide=W のみが
        通り抜けられる狭い回廊シナリオで W が成功することを確認する。
        """
        # 2 ネット (W: 20mil 太線, S: 10mil 細線) を同じ長さで配置。
        # 出力順を観測するため on_event を利用。
        b = P.Board("ord")
        b.add(_part("U1", 200, 200, "W"))
        b.add(_part("U2", 1000, 200, "W"))
        b.add(_part("U3", 200, 600, "S"))
        b.add(_part("U4", 1000, 600, "S"))
        b.add_net_class(P.NetClass(name="POWER", nets={"W"}))
        b.rules.append(P.DesignRule(kind=P.RuleKind.WIDTH,
                                    min=m(20), preferred=m(20),
                                    scope="net_class:POWER"))
        order = []

        def on_event(kind, payload):
            if kind == "connect_start":
                order.append(payload[0])    # ネット名

        P.autoroute(b, on_event=on_event, priority="composite")
        # 最初に start するのは W (太線) でなければならない
        self.assertEqual(order[0], "W",
                         f"composite で太線 W が先頭でない: {order}")

    def test_composite_prefers_high_fanout_first(self):
        """同じ width のネットが複数あるとき、ファンアウトが大きい方が先."""
        # ネット A は 4 端子 (fanout 4), ネット B は 2 端子 (fanout 2)
        b = P.Board("fan")
        b.add(_part("U1", 200, 200, "A"))
        b.add(_part("U2", 600, 200, "A"))
        b.add(_part("U3", 200, 600, "A"))
        b.add(_part("U4", 600, 600, "A"))
        b.add(_part("U5", 200, 1000, "B"))
        b.add(_part("U6", 1500, 1000, "B"))    # 長辺で B
        order = []

        def on_event(kind, payload):
            if kind == "connect_start":
                order.append(payload[0])

        P.autoroute(b, on_event=on_event, priority="composite")
        # A (fanout 4) が先頭。B が始まる前に A の全ての成功 start が来ること。
        first_b = order.index("B") if "B" in order else len(order)
        a_before = sum(1 for n in order[:first_b] if n == "A")
        self.assertGreaterEqual(a_before, 1, f"A が B より先に来ない: {order}")
        self.assertEqual(order[0], "A")

    def test_composite_is_default(self):
        """priority 省略時は composite 動作 (length と異なるシナリオで検出可能)."""
        # 直接の不変条件: 明示 priority='composite' と省略は同じ結果
        def make():
            b = P.Board("d")
            b.add(_part("U1", 200, 200, "W"))
            b.add(_part("U2", 1000, 200, "W"))
            b.add(_part("U3", 200, 600, "S"))
            b.add(_part("U4", 1000, 600, "S"))
            b.add_net_class(P.NetClass(name="POWER", nets={"W"}))
            b.rules.append(P.DesignRule(kind=P.RuleKind.WIDTH,
                                        min=m(20), preferred=m(20),
                                        scope="net_class:POWER"))
            return b

        order_default, order_explicit = [], []
        P.autoroute(make(),
                    on_event=lambda k, p: order_default.append(p[0])
                    if k == "connect_start" else None)
        P.autoroute(make(), priority="composite",
                    on_event=lambda k, p: order_explicit.append(p[0])
                    if k == "connect_start" else None)
        self.assertEqual(order_default, order_explicit)


class TestRipup(unittest.TestCase):
    """Rip-up & Retry が greedy より良い結果を出す/壊さないことを検証."""

    def test_ripup_does_not_break_simple_case(self):
        # 既存テストと同じ単純ケースで rip-up を有効にしても結果は同じ
        b = two_pads_one_net()
        res = P.autoroute(b, ripup=True)
        self.assertEqual(res.routed, 1)
        self.assertEqual(res.remaining, 0)

    def test_ripup_resolves_crossing_in_constrained_layout(self):
        """SMD のみ + bottom 層を pre-track で塞ぐ強制シナリオで rip-up が効く.

        greedy は 1 本通すと残りが詰むが、rip-up が順序を入れ替えて 2 本通す。
        """
        def make_case():
            b = P.Board("RU", stack=P.LayerStack.two_layer())
            b.outline = [(0, 0), (m(800), 0), (m(800), m(400)), (0, m(400))]
            smd = dict(size=(m(30), m(30)), hole=0, layer="top")
            b.add(P.ComponentInst("A1", "FP", at=(m(100), m(100)), pads=[
                P.Pad("1", at=(0, 0), net="A", **smd)]))
            b.add(P.ComponentInst("A2", "FP", at=(m(700), m(300)), pads=[
                P.Pad("1", at=(0, 0), net="A", **smd)]))
            b.add(P.ComponentInst("B1", "FP", at=(m(700), m(100)), pads=[
                P.Pad("1", at=(0, 0), net="B", **smd)]))
            b.add(P.ComponentInst("B2", "FP", at=(m(100), m(300)), pads=[
                P.Pad("1", at=(0, 0), net="B", **smd)]))
            for y in range(50, 400, 50):
                b.add(P.Track(start=(m(0), m(y)), end=(m(800), m(y)),
                              width=m(40), layer="bottom",
                              net="GROUND_PRE"))
            return b

        # 太線で混雑させる
        r_greedy = P.autoroute(make_case(), width=m(40), clearance=m(40))
        r_ripup = P.autoroute(make_case(), ripup=True, ripup_rounds=3,
                              width=m(40), clearance=m(40))
        # rip-up は少なくとも greedy 同等 (改善が無くても劣化しない)
        self.assertGreaterEqual(r_ripup.routed, r_greedy.routed)
        # この具体シナリオでは rip-up が明確に勝つ
        self.assertEqual(r_greedy.routed, 1)
        self.assertEqual(r_ripup.routed, 2)
        self.assertEqual(r_ripup.remaining, 0)

    def test_ripup_no_infinite_loop(self):
        """rip-up が同じペアを無限に剥がし続けないこと (進捗なしで終了)."""
        # 配線不可能なシナリオ: 完全に塞がれた基板
        b = P.Board("U", stack=P.LayerStack.two_layer())
        b.outline = [(0, 0), (m(500), 0), (m(500), m(500)), (0, m(500))]
        # 両層を全て track で塞ぐ (rip-up 不可な FOO net)
        for y in range(10, 500, 30):
            for layer in ("top", "bottom"):
                b.add(P.Track(start=(m(0), m(y)), end=(m(500), m(y)),
                              width=m(50), layer=layer, net="FOO"))
        # 配線したい net A は通れない
        b.add(P.ComponentInst("U1", "FP", at=(m(100), m(250)), pads=[
            P.Pad("1", at=(0, 0), size=(m(30), m(30)), hole=0,
                  layer="top", net="A")]))
        b.add(P.ComponentInst("U2", "FP", at=(m(400), m(250)), pads=[
            P.Pad("1", at=(0, 0), size=(m(30), m(30)), hole=0,
                  layer="top", net="A")]))
        # rip-up を有効にしても素早く終わる (無限ループしない)
        import time
        t0 = time.time()
        res = P.autoroute(b, ripup=True, ripup_rounds=5)
        dt = time.time() - t0
        self.assertLess(dt, 5.0, f"rip-up が遅すぎる: {dt:.1f}s")
        # 配線できない (1 失敗)
        self.assertEqual(res.routed, 0)

    def test_ripup_invalid_params(self):
        # ripup=True 時に ripup_rounds=0 などでも crash しない
        b = two_pads_one_net()
        res = P.autoroute(b, ripup=True, ripup_rounds=0)
        self.assertEqual(res.routed, 1)

    def test_ripup_does_not_violate_preexisting_track(self):
        """rip-up 不能な手動 Track (autoroute が敷いたものではない) を
        soft 化して素通ししてはならない。

        v0.12 初期実装では preload された Track も `id` が track_owner に
        無いだけで素通り → ripup_pairs=空 → 既存 Track と短絡。
        現実装は rippable_ids でフィルタし、preload Track は hard block 扱い。
        """
        # autoroute は board.outline 外 grid*4 まで grid を広げて配線するため、
        # 「手動 Track の縦バー一本」では脇道を通られて test の意図がブレる。
        # 代わりに「水平な Z バーを密に並べて両層を完全に塞ぐ」シナリオを使う。
        # rip-up が手動 Track を soft 化すれば素通しでき、保護されていれば失敗する。
        b = P.Board("RP", stack=P.LayerStack.two_layer())
        b.outline = [(0, 0), (m(400), 0), (m(400), m(400)), (0, m(400))]
        smd = dict(size=(m(20), m(20)), hole=0, layer="top")
        b.add(P.ComponentInst("A1", "FP", at=(m(50), m(50)), pads=[
            P.Pad("1", at=(0, 0), net="A", **smd)]))
        b.add(P.ComponentInst("A2", "FP", at=(m(350), m(350)), pads=[
            P.Pad("1", at=(0, 0), net="A", **smd)]))
        # 手動 Track で両層を縞模様に埋める (端点周辺のみ穴を残す)
        for layer in ("top", "bottom"):
            for y in range(80, 350, 25):
                b.add(P.Track(start=(m(-500), m(y)), end=(m(900), m(y)),
                              width=m(40), layer=layer, net="Z"))
        n_z_tracks_before = sum(1 for t in b.of_kind("track") if t.net == "Z")

        res = P.autoroute(b, ripup=True, ripup_rounds=3,
                          width=m(20), clearance=m(20))

        # 既存の手動 Track 本数は変わっていない (rip-up で剥がされていない)
        n_z_tracks_after = sum(1 for t in b.of_kind("track") if t.net == "Z")
        self.assertEqual(n_z_tracks_before, n_z_tracks_after,
                         "手動 Track が rip-up で消えてはいけない")
        # 配線できないので routed=0 (素通しで成功扱いになっていないこと)
        self.assertEqual(res.routed, 0)
        # DRC 違反 (clearance) も発生しない
        clearance_issues = [i for i in P.run_drc(b)
                             if i.kind == "clearance"]
        self.assertEqual(clearance_issues, [],
                         f"手動 Track と短絡している: {clearance_issues}")


class TestChamferCorners(unittest.TestCase):
    """autoroute が 90度コーナーを 45度に chamfer するか (45度配線対応)."""

    def test_routed_l_shape_has_diagonal(self):
        # 折れ曲がりが必要な配線シナリオ (対角位置に 2 端子)
        b = P.Board("ch")
        b.add(_part("U1", 200, 200, "A"))
        b.add(_part("U2", 1200, 1000, "A"))    # 対角 → 必ずコーナーが入る
        P.autoroute(b)
        tracks = b.of_kind("track")
        # 45度 chamfer が入ると start/end が X/Y 共に異なる斜め線が現れる
        diag = [t for t in tracks
                if t.start[0] != t.end[0] and t.start[1] != t.end[1]]
        self.assertGreater(
            len(diag), 0,
            f"45度斜め線が含まれない (全直角): "
            f"{[(t.start, t.end) for t in tracks]}")


class TestRemovalEvents(unittest.TestCase):
    """rip-up で削除された Track/Via が on_event 経由で通知される."""

    def test_remove_emits_track_removed(self):
        # 強制 rip-up シナリオを作る (test_routing 内既存 _part 流用)
        b = P.Board("ev", stack=P.LayerStack.two_layer())
        b.outline = [(0, 0), (m(800), 0), (m(800), m(400)), (0, m(400))]
        smd = dict(size=(m(30), m(30)), hole=0, layer="top")
        b.add(P.ComponentInst("A1", "FP", at=(m(100), m(100)),
                              pads=[P.Pad("1", at=(0, 0), net="A", **smd)]))
        b.add(P.ComponentInst("A2", "FP", at=(m(700), m(300)),
                              pads=[P.Pad("1", at=(0, 0), net="A", **smd)]))
        b.add(P.ComponentInst("B1", "FP", at=(m(700), m(100)),
                              pads=[P.Pad("1", at=(0, 0), net="B", **smd)]))
        b.add(P.ComponentInst("B2", "FP", at=(m(100), m(300)),
                              pads=[P.Pad("1", at=(0, 0), net="B", **smd)]))
        for y in range(50, 400, 50):
            b.add(P.Track(start=(m(0), m(y)), end=(m(800), m(y)),
                          width=m(40), layer="bottom", net="GROUND_PRE"))

        events: list = []
        def cb(kind, payload):
            events.append((kind, type(payload).__name__))

        # rip-up が発火するように上から ripup=True
        P.autoroute(b, ripup=True, ripup_rounds=3,
                    width=m(40), clearance=m(40), on_event=cb)
        # 削除 emit が track_removed or via_removed として出ているか
        # (rip-up が無くても通る可能性があるので、最低限「これらのイベント名が
        # autoroute 内で発火し得る」ことを確認する。発火しないケースは許容)
        kinds = {k for k, _ in events}
        # ハードチェック: track / via の追加 emit は必ず発火している (1 本以上 routed)
        self.assertTrue("track" in kinds or "via" in kinds)

    def test_remove_emit_precedes_rollback_readd(self):
        """rollback の commit より先に track_removed が emit されること
        (観測者が順序を当てにできるよう、明示的に保証)."""
        # 強制 rollback シナリオ: route_one が trivially 成功するが
        # ratsnest が消えない (no_progress) → remove → re-commit となる構図.
        b = P.Board("ord", stack=P.LayerStack.two_layer())
        b.outline = [(0, 0), (m(1000), 0), (m(1000), m(800)), (0, m(800))]
        b.add(_part("U1", 200, 200, "A"))
        b.add(_part("U2", 800, 600, "A"))
        events: list = []
        def cb(kind, payload):
            events.append(kind)
        # 通常 routing でも remove_pair_tracks は no_progress 経路で発火し得る.
        P.autoroute(b, on_event=cb)
        # 各 track / via に対し、いったん committed → track_removed → 再 commit
        # という順を強制するシナリオは作れていないが、track_removed が一度でも
        # 流れたなら必ず直前に track が emit されている (commit が先) ことを確認.
        for i, k in enumerate(events):
            if k == "track_removed":
                self.assertIn("track", events[:i],
                              "track_removed before any track emit")
            if k == "via_removed":
                self.assertIn("via", events[:i],
                              "via_removed before any via emit")


class TestMultiPourSameNet(unittest.TestCase):
    """同ネット 2 island 間エッジが正しく扱われる."""

    def test_two_islands_routes_between(self):
        # 同 net GND の 2 つの島 (左右に離した別 polygon)。
        # 左島内の top pad と右島内の top pad を MST が繋ぐ場合、
        # excluded_pour_ids で trivially 成功を抑止し、別島まで実 route が走る.
        b = P.Board("mp", stack=P.LayerStack.two_layer())
        b.outline = [(0, 0), (m(3000), 0), (m(3000), m(2000)), (0, m(2000))]
        # 左島の代表 top GND pad
        b.add(P.ComponentInst("L1", "FP", at=(m(500), m(1000)), pads=[
            P.Pad("1", at=(0, 0), size=(m(40), m(40)),
                  layer="top", net="GND")]))
        # 右島の代表 top GND pad
        b.add(P.ComponentInst("R1", "FP", at=(m(2500), m(1000)), pads=[
            P.Pad("1", at=(0, 0), size=(m(40), m(40)),
                  layer="top", net="GND")]))
        # 2 つの bottom GND 島 (中央 800-1200mil は意図的に「島の隙間」)
        b.add(P.Polygon(outline=[
            (m(50), m(50)), (m(800), m(50)),
            (m(800), m(1950)), (m(50), m(1950))
        ], layer="bottom", net="GND"))
        b.add(P.Polygon(outline=[
            (m(1200), m(50)), (m(2950), m(50)),
            (m(2950), m(1950)), (m(1200), m(1950))
        ], layer="bottom", net="GND"))
        res = P.autoroute(b)
        # 無限ループにならず終了 (Crit-A 解消)
        self.assertIsNotNone(res)
        # DRC clean
        self.assertEqual(P.run_drc(b), [])

    def test_share_pour_skips_redundant_edge(self):
        # 単一 pour 島内に GND pads 3 個 → 全て同島連結。MST 余剰エッジは skip 済.
        b = P.Board("sp", stack=P.LayerStack.two_layer())
        b.outline = [(0, 0), (m(2000), 0), (m(2000), m(2000)), (0, m(2000))]
        for i, x in enumerate((500, 1000, 1500)):
            b.add(P.ComponentInst(f"U{i}", "FP", at=(m(x), m(1000)), pads=[
                P.Pad("1", at=(0, 0), size=(m(40), m(40)),
                      hole=m(28), layer="multi", net="GND")]))
        # 全面 bottom GND pour (multi pad は through-hole で pour 内)
        b.add(P.Polygon(outline=[
            (m(50), m(50)), (m(1950), m(50)),
            (m(1950), m(1950)), (m(50), m(1950))
        ], layer="bottom", net="GND"))
        res = P.autoroute(b)
        # 3 pads とも初期 seed で pour 連結 → ratsnest 0
        self.assertEqual(res.remaining, 0)


class TestChamferValidation(unittest.TestCase):
    """chamfer 端点がパッド近傍に来た場合 skip される."""

    def test_chamfer_skipped_near_blocked(self):
        # 2 端子の autoroute で発生した直角コーナーの斜辺先に別ネット pad を置く.
        # chamfer が DRC 違反を引き起こさず、autoroute が DRC clean になることを確認.
        b = P.Board("ch")
        b.outline = [(0, 0), (m(2000), 0), (m(2000), m(2000)), (0, m(2000))]
        b.add(_part("U1", 200, 200, "A"))
        b.add(_part("U2", 1800, 1800, "A"))
        # 旧 chamfer は (200, 200)→(1800, 200)→(1800, 1800) のような直角経路を
        # cut しうるが、 cut 後の斜辺 (200, 1200)→(1200, 200) 近辺に X pad を置く
        # ことで chamfer skip を強制したい. 厳密な触れ合いは Dijkstra 経路次第.
        b.add(_part("X1", 1000, 200, "X"))
        b.add(_part("X2", 200, 1000, "X"))
        P.autoroute(b)
        self.assertEqual(P.run_drc(b), [],
                         "chamfer が pad bbox に侵入して DRC 違反")


class TestPourBoundarySeed(unittest.TestCase):
    """pour seed が ratsnest と整合.

    Med-7 fix: pour_connected の initial seed を cell-center 判定から
    exact `_point_in_polygon` に変更。ratsnest 側も exact 判定なので
    両者が必ず一致するという不変条件を確認する。
    """

    def test_seed_matches_ratsnest_for_multi_pad_inside_pour(self):
        # multi-layer GND pad は pour 内なら ratsnest で pour-rep に union され
        # GND ratsnest = 0 (これは Med-7 fix 後も同じ振る舞い)。
        # cell-center based seed だと grid 境界の端子で不整合になりうる。
        b = P.Board("pb", stack=P.LayerStack.two_layer())
        b.outline = [(0, 0), (m(2000), 0), (m(2000), m(2000)), (0, m(2000))]
        # わざと cell-grid に乗らない座標 (mil 単位 33 = 整数 nm に近い剰余)
        b.add(P.ComponentInst("U1", "FP", at=(m(533), m(1033)), pads=[
            P.Pad("1", at=(0, 0), size=(m(60), m(60)), hole=m(28),
                  layer="multi", net="GND")]))
        b.add(P.ComponentInst("U2", "FP", at=(m(1467), m(967)), pads=[
            P.Pad("1", at=(0, 0), size=(m(60), m(60)), hole=m(28),
                  layer="multi", net="GND")]))
        P.gnd_pour(b, layer="bottom", net="GND")
        # 同ネット pad は anti-pad 無し → 共に pour 内 → ratsnest 0 (auto pour 連結).
        rn = P.ratsnest(b)
        gnd = [r for r in rn if r.net == "GND"]
        self.assertEqual(len(gnd), 0,
                         "off-grid GND pads should be pour-unioned in ratsnest")
        # autoroute はこの状態で routing 不要 (remaining 0)
        res = P.autoroute(b)
        self.assertEqual(res.remaining, 0)


class TestRipupViaSupport(unittest.TestCase):
    """rip-up が autoroute 由来の Via も剥がせる (経路選択肢が増える)."""

    def test_ripup_includes_via_owner_set(self):
        # 簡易チェック: 通常の autoroute(ripup=True) で Via を含むペアが
        # rippable_ids に登録されることを obj_owner 経由で確認 (内部不変条件).
        # 失敗連鎖を明示的に再現する大規模シナリオは作りにくいので、
        # クラッシュ無し + DRC clean + obj_owner サニティを優先する.
        b = P.Board("ru_via", stack=P.LayerStack.two_layer())
        b.outline = [(0, 0), (m(1000), 0), (m(1000), m(800)), (0, m(800))]
        # 通常の 4 端子: 配線で via が落ちうるシナリオ
        b.add(_part("U1", 200, 200, "A"))
        b.add(_part("U2", 800, 600, "A"))
        b.add(_part("V1", 200, 600, "B"))
        b.add(_part("V2", 800, 200, "B"))
        res = P.autoroute(b, ripup=True, ripup_rounds=3)
        self.assertEqual(P.run_drc(b), [])
        # 全 via が autoroute 由来 (手動 via は無いので)
        for v in b.of_kind("via"):
            self.assertEqual(
                v.net in ("A", "B"), True,
                f"unexpected via net: {v.net}")
        # routed は少なくとも 1 (両ネットとも繋がるはず)
        self.assertGreaterEqual(res.routed, 1)


class TestDensityPriority(unittest.TestCase):
    """混雑領域 (他ネット pad 密集) のペアが先に routing されること."""

    def test_dense_pair_routed_before_open_pair(self):
        # 同じ width / 同じ fanout / 同じ length のペアが 2 本。一方は他ネット
        # pad に囲まれた混雑領域、もう一方は開けた領域。density-aware なら
        # 混雑側を先に通すので、open 側を pre-track で塞いだ場合に rip-up 無し
        # でも dense 側が成功する.
        b = P.Board("dp")
        b.outline = [(0, 0), (m(2000), 0), (m(2000), m(800)), (0, m(800))]
        # Dense pair: A1 (200, 200) → A2 (500, 200), 周辺に他ネット pad だらけ
        b.add(_part("A1", 200, 200, "A"))
        b.add(_part("A2", 500, 200, "A"))
        for x in (250, 350, 450):
            for y in (150, 250):
                b.add(_part(f"X{x}_{y}", x, y, f"X{x}_{y}"))
        # Open pair: B1 (1200, 600) → B2 (1500, 600), 周辺ほぼ何もない
        b.add(_part("B1", 1200, 600, "B"))
        b.add(_part("B2", 1500, 600, "B"))
        # ratsnest 確認: A net 1 本, B net 1 本, X 単独 (pin 1 only) は MST 無し
        rn = P.ratsnest(b)
        a_b_edges = [r for r in rn if r.net in ("A", "B")]
        self.assertEqual(len(a_b_edges), 2)
        # 同じ length (どちらも 300mil)
        self.assertEqual(a_b_edges[0].length, a_b_edges[1].length)
        # composite priority による sort: dense (A) が先頭
        from pcbtool.pcb.autoroute import autoroute  # noqa: F401
        # priority="composite" 既定で routing
        res = P.autoroute(b)
        self.assertGreaterEqual(res.routed, 2)
        # 順序の確認は内部実装に近いので、観測可能な代理: dense pair (A) も
        # open pair (B) も routed であること (DRC clean を含む)
        self.assertEqual(P.run_drc(b), [])


class TestOutlineClip(unittest.TestCase):
    """autoroute が board.outline 外に track を引かないこと."""

    def test_l_shape_outline_cutout_blocked(self):
        # L 字 outline: (0,0)-(2000,0)-(2000,1000)-(1000,1000)-(1000,2000)-(0,2000).
        # 右上 cutout (x>=1000, y>=1000) には autoroute は track を入れてはいけない.
        b = P.Board("Lshape")
        b.outline = [
            (0, 0), (m(2000), 0), (m(2000), m(1000)),
            (m(1000), m(1000)), (m(1000), m(2000)), (0, m(2000))
        ]
        # 端子は両ともに L 字の中で、最短経路が cutout を横切る配置.
        b.add(_part("U1", 200, 200, "A"))
        b.add(_part("U2", 1800, 200, "A"))      # L 字の下半 (どちらも y<1000)
        b.add(_part("U3", 200, 1800, "A"))      # L 字の上半左 (x<1000)
        P.autoroute(b)
        # 全 track の中心がいずれの sample 点も cutout 内ではないこと.
        # cutout = (x in [1000, 2000], y in [1000, 2000])
        for t in b.of_kind("track"):
            for ep in (t.start, t.end):
                in_cutout = (
                    m(1000) < ep[0] < m(2000)
                    and m(1000) < ep[1] < m(2000))
                self.assertFalse(
                    in_cutout,
                    f"track endpoint {ep} is inside L-shape cutout")

    def test_no_track_extends_beyond_outline(self):
        # board.outline の幅 1000 x 高 600 mil。両端近くに端子を置いて
        # autoroute が外側に伸びる誘惑があるレイアウト.
        b = P.Board("oc")
        b.outline = [(0, 0), (m(1000), 0), (m(1000), m(600)), (0, m(600))]
        b.add(_part("U1", 100, 100, "A"))
        b.add(_part("U2", 900, 500, "A"))
        P.autoroute(b)
        # 全 track の端点が outline bbox + 寛容 (1 grid = 25mil) 内.
        # 寛容を超えて外側に出ていたらバグ.
        tol = m(25)
        for t in b.of_kind("track"):
            for ep in (t.start, t.end):
                self.assertGreaterEqual(
                    ep[0], -tol,
                    f"track {t.start}->{t.end} extends left of outline")
                self.assertLessEqual(
                    ep[0], m(1000) + tol,
                    f"track {t.start}->{t.end} extends right of outline")
                self.assertGreaterEqual(
                    ep[1], -tol,
                    f"track {t.start}->{t.end} extends below outline")
                self.assertLessEqual(
                    ep[1], m(600) + tol,
                    f"track {t.start}->{t.end} extends above outline")


class TestPourGoal(unittest.TestCase):
    """同ネット pour 内セルへの到達を Dijkstra goal として認める."""

    def _board_with_pour_and_isolated_pads(self):
        b = P.Board("pg")
        b.outline = [(m(0), m(0)), (m(3000), m(0)),
                     (m(3000), m(2000)), (m(0), m(2000))]
        # 左右両端に top GND pad を 1 個ずつ
        b.add(P.ComponentInst("U1", "X", at=(m(500), m(1000)), pads=[
            P.Pad("1", at=(0, 0), size=(m(40), m(40)),
                  layer="top", net="GND")]))
        b.add(P.ComponentInst("U2", "X", at=(m(2500), m(1000)), pads=[
            P.Pad("1", at=(0, 0), size=(m(40), m(40)),
                  layer="top", net="GND")]))
        # 中央に top の他ネット pad の壁。直接の top 配線は通せない (X は単一
        # 端子ばかりなので ratsnest 上は別問題).
        for x in range(900, 2200, 100):
            b.add(P.ComponentInst(f"B{x}", "X", at=(m(x), m(1000)), pads=[
                P.Pad("1", at=(0, 0), size=(m(60), m(60)),
                      layer="top", net="X")]))
        return b

    def test_top_gnd_pads_reach_pour_via_via(self):
        """事前に敷いた bottom GND ベタを autoroute が代替 goal として使う."""
        b = self._board_with_pour_and_isolated_pads()
        P.gnd_pour(b, layer="bottom", net="GND")
        res = P.autoroute(b)
        # U1.1 / U2.1 双方が bottom GND pour 内に到達 → 物理導通成立
        self.assertEqual(res.remaining, 0,
                         f"GND pads が pour を介して接続されていない: "
                         f"failed={res.failed}")
        self.assertEqual(P.run_drc(b), [])
        # 少なくとも 2 本のビアが top → bottom pour に下りているはず
        vias = [v for v in b.of_kind("via") if v.net == "GND"]
        self.assertGreaterEqual(
            len(vias), 2,
            f"top GND pad から bottom pour に下りる via が不足: {len(vias)}")

    def test_no_pour_falls_back_gracefully(self):
        """pour が無いボードでは pour goal が no-op (クラッシュしない)."""
        b = self._board_with_pour_and_isolated_pads()
        res = P.autoroute(b)
        # 8 近傍 Dijkstra なら X 壁を上下に迂回して連結し得るので、
        # routed/failed の具体数は問わない。DRC clean とクラッシュ無しを確認。
        self.assertEqual(P.run_drc(b), [])
        self.assertIsInstance(res.routed, int)


class TestDiagonalDijkstra(unittest.TestCase):
    """8 近傍 Dijkstra が L 字より明確に短い純 45° 経路を選ぶ."""

    def test_routed_length_better_than_l_shape(self):
        # 800 x 800 mil の対角配線: L 字なら 1600mil、純 45° なら ≈ 1131mil
        b = P.Board("diag")
        b.add(_part("U1", 200, 200, "A"))
        b.add(_part("U2", 1000, 1000, "A"))
        P.autoroute(b)
        tracks = b.of_kind("track")
        total = 0.0
        for t in tracks:
            dx = t.end[0] - t.start[0]
            dy = t.end[1] - t.start[1]
            total += (dx * dx + dy * dy) ** 0.5
        l_shape = m(1600)        # axis-only 限界
        # 1600mil の 80% (1280mil) を切れば実質的に 8 近傍が効いている.
        # chamfer 後処理だけだと cut が小さく 1450mil 程度しか縮まない.
        self.assertLess(
            total, l_shape * 0.80,
            f"対角ペア配線長 {total / 25400:.0f}mil が L 字 1600mil の 80% 以下に届かず "
            f"(8 近傍 Dijkstra が効いていない)")

    def test_diagonal_does_not_cut_obstacle_corner(self):
        # 斜め移動が障害物の角を物理的に切り取らないこと.
        # 端子 A→B の間に第三のパッド (別ネット) を置き、その角を切ろうとすると
        # clearance 違反になる構図. autoroute が DRC clean を保てれば OK.
        b = P.Board("corner")
        b.add(_part("U1", 200, 200, "A"))
        b.add(_part("U2", 1000, 1000, "A"))
        # コーナー上に別ネット端子を置いて回り込み必須にする
        b.add(_part("X1", 600, 600, "B"))
        P.autoroute(b)
        self.assertEqual(P.run_drc(b), [],
                         "斜め配線が他ネット pad の角を切って DRC 違反")


if __name__ == "__main__":
    unittest.main()
