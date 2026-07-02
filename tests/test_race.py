"""race 基盤の最小回帰テスト（登録・計測・順位表・エラー処理）。"""
import unittest

from pcbtool.pcb import race
import pcbtool.pcb.strategies          # noqa: F401 — drop-in 登録
from pcbtool import dsl


def _tiny_board():
    """2部品・1ネットの小さな未配線盤を返す。"""
    import os, tempfile
    from pcbtool.pcb import io
    c = dsl.Circuit("tiny")
    u1 = c.add("U1", fp="SOIC-8", value="x", at_mm=(10, 10))
    u2 = c.add("U2", fp="SOIC-8", value="x", at_mm=(25, 10))
    c.net("N0", u1[1], u2[1])
    fd, p = tempfile.mkstemp(suffix=".pcb.json"); os.close(fd)
    c.build(autoroute_board=False, drc=False, outline_mm=(40, 30), save_to=p)
    b = io.load(p); os.unlink(p)
    return b


class TestRace(unittest.TestCase):
    def test_builtin_strategies_registered(self):
        for name in ("greedy", "ripup", "ripup_fanout"):
            self.assertIn(name, race.ROUTERS)

    def test_measure_routes_and_scores(self):
        b = _tiny_board()
        e = race.measure("greedy", b)
        self.assertEqual(e.name, "greedy")
        self.assertEqual(e.total, 1)          # 1 ネット = 1 結線
        self.assertEqual(e.routed, 1)         # 近接2パッドは通る
        self.assertEqual(e.pct, 100.0)
        self.assertEqual(e.error, "")
        self.assertGreaterEqual(e.seconds, 0.0)

    def test_measure_does_not_mutate_input(self):
        b = _tiny_board()
        before = len(b.of_kind("track"))
        race.measure("greedy", b)
        self.assertEqual(len(b.of_kind("track")), before)   # deepcopy 上で実行

    def test_error_strategy_is_captured_not_raised(self):
        b = _tiny_board()
        e = race.measure("tsp_order", b)      # 未実装 → NotImplementedError
        self.assertIn("NotImplementedError", e.error)
        self.assertEqual(e.routed, 0)

    def test_leaderboard_sinks_errors_to_bottom(self):
        b = _tiny_board()
        entries = race.race(b, ["tsp_order", "greedy"])
        txt = race.format_leaderboard(entries, sort="quality")
        # greedy(成功) が tsp_order(エラー) より上の行に来る
        self.assertLess(txt.index("greedy"), txt.index("tsp_order"))


if __name__ == "__main__":
    unittest.main()
