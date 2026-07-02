"""PolygonEditor 共通基盤 (Phase 0) のテスト。Qt 非依存ロジックのみ検証。"""
from __future__ import annotations

import unittest

from pcbtool.gui.editors import (
    PolygonEditor,
    OutlineAdapter,
    PolygonAdapter,
    snap_to_grid,
    hit_test_vertex,
    hit_test_edge,
)


# --- ジオメトリ補助 ---------------------------------------------------------

class TestSnap(unittest.TestCase):
    def test_snap_to_zero_grid_is_passthrough(self):
        self.assertEqual(snap_to_grid((123, -456), 0), (123, -456))

    def test_snap_rounds_to_nearest(self):
        # grid=100: 149→100, 150→200, 51→100, 49→0
        self.assertEqual(snap_to_grid((149, 150), 100), (100, 200))
        self.assertEqual(snap_to_grid((51, 49), 100), (100, 0))

    def test_snap_handles_negative(self):
        # round-half-away-from-zero ではなく round-half-up (符号にかかわらず +∞ 方向)。
        # -50 は半分なので 0 (上向き)。
        self.assertEqual(snap_to_grid((-149, -150), 100), (-100, -100))
        self.assertEqual(snap_to_grid((-49, -51), 100), (0, -100))


class TestHitTestVertex(unittest.TestCase):
    def test_returns_none_when_outside_radius(self):
        verts = [(0, 0), (1000, 0), (1000, 1000)]
        self.assertIsNone(hit_test_vertex(verts, (500, 500), 100))

    def test_returns_nearest_index(self):
        verts = [(0, 0), (1000, 0), (0, 1000)]
        # (10, 0) は頂点0に最も近い
        self.assertEqual(hit_test_vertex(verts, (10, 0), 100), 0)

    def test_returns_lower_index_on_tie(self):
        verts = [(0, 0), (10, 0)]
        # pt=(5,0) は両方から自乗距離 25 で同距離 → index 0 を返す
        self.assertEqual(hit_test_vertex(verts, (5, 0), 100), 0)

    def test_radius_zero_returns_none(self):
        self.assertIsNone(hit_test_vertex([(0, 0)], (0, 0), 0))


class TestHitTestEdge(unittest.TestCase):
    def test_hit_on_middle_of_edge(self):
        verts = [(0, 0), (1000, 0), (1000, 1000), (0, 1000)]
        # (500, 5) は辺 0 (vertex0→vertex1) の真上で距離 5
        h = hit_test_edge(verts, (500, 5), 100)
        self.assertIsNotNone(h)
        edge_i, proj = h
        self.assertEqual(edge_i, 0)
        self.assertEqual(proj, (500, 0))

    def test_closing_edge_included(self):
        verts = [(0, 0), (1000, 0), (1000, 1000), (0, 1000)]
        # 最終辺 (vertex3→vertex0) の中点 (0, 500) 近辺
        h = hit_test_edge(verts, (5, 500), 100)
        self.assertIsNotNone(h)
        edge_i, proj = h
        self.assertEqual(edge_i, 3)
        self.assertEqual(proj, (0, 500))

    def test_miss(self):
        verts = [(0, 0), (1000, 0), (1000, 1000), (0, 1000)]
        # 真ん中 (500, 500) はどの辺からも遠い
        self.assertIsNone(hit_test_edge(verts, (500, 500), 100))


# --- Adapter ---------------------------------------------------------------

class _FakeBoard:
    def __init__(self, outline=None):
        self.outline = list(outline or [])


class _FakePoly:
    def __init__(self, outline=None):
        self.outline = list(outline or [])


class TestAdapters(unittest.TestCase):
    def test_outline_get_set(self):
        b = _FakeBoard([(0, 0), (10, 0), (10, 10)])
        ad = OutlineAdapter(b)
        self.assertEqual(ad.get(), [(0, 0), (10, 0), (10, 10)])
        ad.set([(0, 0), (20, 0), (0, 20)])
        self.assertEqual(b.outline, [(0, 0), (20, 0), (0, 20)])

    def test_polygon_get_set(self):
        p = _FakePoly([(0, 0), (5, 0), (0, 5)])
        ad = PolygonAdapter(p)
        ad.set([(1, 1), (9, 1), (1, 9)])
        self.assertEqual(p.outline, [(1, 1), (9, 1), (1, 9)])


# --- PolygonEditor の状態遷移 ----------------------------------------------

class TestEditorLifecycle(unittest.TestCase):
    def _editor(self, vertices, **kw):
        return PolygonEditor(OutlineAdapter(_FakeBoard(vertices)), **kw)

    def test_begin_loads_from_adapter(self):
        e = self._editor([(0, 0), (10, 0), (10, 10)])
        self.assertFalse(e.is_active)
        e.begin()
        self.assertTrue(e.is_active)
        self.assertEqual(e.vertices, [(0, 0), (10, 0), (10, 10)])
        self.assertFalse(e.dirty)

    def test_cancel_does_not_write(self):
        b = _FakeBoard([(0, 0), (10, 0), (10, 10)])
        e = PolygonEditor(OutlineAdapter(b))
        e.begin()
        e.move_vertex(0, (1, 1))
        self.assertTrue(e.dirty)
        e.cancel()
        # 元データは触られていない
        self.assertEqual(b.outline, [(0, 0), (10, 0), (10, 10)])
        self.assertFalse(e.is_active)

    def test_commit_writes_only_when_dirty(self):
        b = _FakeBoard([(0, 0), (10, 0), (10, 10)])
        e = PolygonEditor(OutlineAdapter(b))
        e.begin()
        wrote = e.commit()
        self.assertFalse(wrote, "編集していないのに書き出した")
        # 編集ありの場合
        e.begin()
        e.move_vertex(0, (5, 5))
        self.assertTrue(e.commit())
        self.assertEqual(b.outline, [(5, 5), (10, 0), (10, 10)])

    def test_commit_refuses_below_min_vertices(self):
        b = _FakeBoard([(0, 0), (10, 0), (10, 10)])
        e = PolygonEditor(OutlineAdapter(b))
        e.begin()
        # MIN=2 (開いた線も許可) なので 3→2 はOK、2→1 は拒否
        self.assertTrue(e.delete_vertex(0))         # 3→2
        self.assertFalse(e.delete_vertex(0))        # 2→1 拒否
        # コミットは 2 頂点で成功する (開いた線として)
        self.assertTrue(e.commit())
        self.assertEqual(b.outline, [(10, 0), (10, 10)])

    def test_min_vertices_blocks_two_to_one(self):
        b = _FakeBoard([(0, 0), (10, 0)])
        e = PolygonEditor(OutlineAdapter(b))
        e.begin()
        self.assertFalse(e.delete_vertex(0))        # 2→1 は許可されない
        # 元データは触られていない
        self.assertEqual(b.outline, [(0, 0), (10, 0)])


class TestEditorOps(unittest.TestCase):
    def _editor(self, vertices, **kw):
        e = PolygonEditor(OutlineAdapter(_FakeBoard(vertices)), **kw)
        e.begin()
        return e

    def test_insert_vertex_between(self):
        e = self._editor([(0, 0), (1000, 0), (1000, 1000), (0, 1000)])
        # 辺 0 (v0→v1) の中点に挿入
        idx = e.insert_vertex(0, (500, 0))
        self.assertEqual(idx, 1)
        self.assertEqual(e.vertices,
                         [(0, 0), (500, 0), (1000, 0), (1000, 1000), (0, 1000)])

    def test_insert_vertex_on_closing_edge(self):
        e = self._editor([(0, 0), (1000, 0), (1000, 1000), (0, 1000)])
        # 最終辺 (v3→v0) の中点に挿入 → 末尾に追加される
        idx = e.insert_vertex(3, (0, 500))
        self.assertEqual(idx, 4)
        self.assertEqual(e.vertices[-1], (0, 500))

    def test_delete_with_index_out_of_range(self):
        e = self._editor([(0, 0), (10, 0), (10, 10)])
        with self.assertRaises(IndexError):
            e.delete_vertex(99)

    def test_drag_changes_vertex(self):
        e = self._editor([(0, 0), (1000, 0), (1000, 1000), (0, 1000)])
        e.start_drag(0)
        self.assertTrue(e.is_dragging)
        e.update_drag((10, 10))
        self.assertEqual(e.vertices[0], (10, 10))
        e.commit_drag()
        self.assertFalse(e.is_dragging)
        self.assertTrue(e.dirty)

    def test_cancel_drag_restores_original(self):
        e = self._editor([(0, 0), (1000, 0), (1000, 1000), (0, 1000)])
        e.start_drag(0)
        e.update_drag((999, 999))
        e.cancel_drag()
        self.assertEqual(e.vertices[0], (0, 0))
        self.assertFalse(e.is_dragging)

    def test_grid_snap_applied_in_drag(self):
        e = PolygonEditor(OutlineAdapter(
            _FakeBoard([(0, 0), (1000, 0), (1000, 1000), (0, 1000)])),
            grid_nm=100)
        e.begin()
        e.start_drag(0)
        e.update_drag((149, 251))
        # 149→100, 251→300
        self.assertEqual(e.vertices[0], (100, 300))
        e.commit_drag()

    def test_grid_snap_applied_in_add(self):
        e = PolygonEditor(OutlineAdapter(_FakeBoard([])), grid_nm=50)
        e.begin()
        i0 = e.add_vertex((24, 25))     # 0, 50
        i1 = e.add_vertex((124, 75))    # 100, 100 (25 はちょうど半分→50, 75→100)
        # snap_to_grid の挙動を直接確認
        self.assertEqual(e.vertices, [snap_to_grid((24, 25), 50),
                                       snap_to_grid((124, 75), 50)])
        self.assertEqual(i0, 0)
        self.assertEqual(i1, 1)

    def test_add_vertex_skips_duplicate_at_tail(self):
        e = self._editor([])
        e.add_vertex((10, 10))
        e.add_vertex((10, 10))
        self.assertEqual(e.vertices, [(10, 10)])

    def test_hit_test_via_editor(self):
        e = self._editor([(0, 0), (1000, 0), (1000, 1000), (0, 1000)])
        self.assertEqual(e.hit_test_vertex((5, 5), 100), 0)
        h = e.hit_test_edge((500, 5), 100)
        self.assertIsNotNone(h)
        self.assertEqual(h[0], 0)


# --- 統合シナリオ -----------------------------------------------------------

class TestIntegration(unittest.TestCase):
    def test_full_session_with_outline(self):
        """ユーザが頂点をドラッグ→挿入→削除→コミットの典型シナリオ。"""
        b = _FakeBoard([(0, 0), (1000, 0), (1000, 1000), (0, 1000)])
        e = PolygonEditor(OutlineAdapter(b), grid_nm=10)
        e.begin()
        # 辺 0 の中点に新頂点を挿入
        i = e.insert_vertex(0, (500, 5))
        self.assertEqual(e.vertices[i], (500, 10))  # snap 適用
        # 頂点 0 をドラッグで動かす
        e.start_drag(0)
        e.update_drag((-12, -8))
        e.commit_drag()
        self.assertEqual(e.vertices[0], (-10, -10))
        # 最後の頂点を消す (4 → 3 はギリギリだが残り 4 ある)
        self.assertTrue(e.delete_vertex(len(e.vertices) - 1))
        # コミットで Board.outline に反映
        self.assertTrue(e.commit())
        self.assertEqual(b.outline[0], (-10, -10))
        self.assertGreaterEqual(len(b.outline), 3)

    def test_polygon_adapter_session(self):
        p = _FakePoly([(0, 0), (100, 0), (100, 100), (0, 100)])
        e = PolygonEditor(PolygonAdapter(p))
        e.begin()
        e.move_vertex(2, (200, 200))
        e.commit()
        self.assertEqual(p.outline[2], (200, 200))


if __name__ == "__main__":
    unittest.main()
