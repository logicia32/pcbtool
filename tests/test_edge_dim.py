"""edge_dim: 辺の寸法計算 / 最寄り辺探索のテスト (Qt 非依存)."""
from __future__ import annotations

import unittest
from math import isclose

from pcbtool.gui.edge_dim import (
    nearest_edge, edge_endpoints, edge_length,
    set_edge_length, move_endpoint,
)


class TestEdgeEndpoints(unittest.TestCase):
    def test_returns_consecutive_vertices(self):
        v = [(0, 0), (100, 0), (100, 50), (0, 50)]
        self.assertEqual(edge_endpoints(v, 0), ((0, 0), (100, 0)))
        self.assertEqual(edge_endpoints(v, 1), ((100, 0), (100, 50)))
        # 最後の辺は closing edge (v[n-1] -> v[0])
        self.assertEqual(edge_endpoints(v, 3), ((0, 50), (0, 0)))

    def test_wraps_modulo(self):
        v = [(0, 0), (1, 0), (1, 1)]
        self.assertEqual(edge_endpoints(v, 3), edge_endpoints(v, 0))


class TestEdgeLength(unittest.TestCase):
    def test_horizontal(self):
        self.assertEqual(edge_length((0, 0), (10, 0)), 10)

    def test_diagonal(self):
        self.assertTrue(isclose(edge_length((0, 0), (3, 4)), 5))


class TestNearestEdge(unittest.TestCase):
    def setUp(self):
        # 100x50 の長方形
        self.v = [(0, 0), (100, 0), (100, 50), (0, 50)]

    def test_point_near_bottom_edge(self):
        i, d2 = nearest_edge(self.v, (50, 1))
        self.assertEqual(i, 0)
        self.assertAlmostEqual(d2, 1.0)

    def test_point_near_right_edge(self):
        i, d2 = nearest_edge(self.v, (99, 25))
        self.assertEqual(i, 1)
        self.assertAlmostEqual(d2, 1.0)

    def test_point_inside_returns_some_edge(self):
        i, d2 = nearest_edge(self.v, (50, 25))
        self.assertIn(i, range(4))
        # 中心は全エッジに 25 離れているので d2 = 625
        self.assertAlmostEqual(d2, 625.0)

    def test_empty(self):
        i, d2 = nearest_edge([], (0, 0))
        self.assertIsNone(i)
        self.assertEqual(d2, float("inf"))


class TestSetEdgeLength(unittest.TestCase):
    def test_extends_horizontal(self):
        a, b = set_edge_length((0, 0), (10, 0), 25)
        self.assertEqual(a, (0, 0))
        self.assertEqual(b, (25, 0))

    def test_shrinks_diagonal(self):
        a, b = set_edge_length((0, 0), (30, 40), 5)   # 元 50 → 5
        self.assertEqual(a, (0, 0))
        # 方向 (3/5, 4/5) で 5 進む → (3,4)
        self.assertEqual(b, (3, 4))

    def test_zero_or_negative_is_noop(self):
        a, b = set_edge_length((0, 0), (10, 0), 0)
        self.assertEqual((a, b), ((0, 0), (10, 0)))
        a, b = set_edge_length((0, 0), (10, 0), -5)
        self.assertEqual((a, b), ((0, 0), (10, 0)))

    def test_zero_current_is_noop(self):
        a, b = set_edge_length((5, 5), (5, 5), 10)   # 元エッジ 0
        self.assertEqual((a, b), ((5, 5), (5, 5)))


class TestMoveEndpoint(unittest.TestCase):
    def test_replaces_one_vertex_only(self):
        v = [(0, 0), (10, 0), (10, 10), (0, 10)]
        nv = move_endpoint(v, 2, (99, 88))
        self.assertEqual(nv, [(0, 0), (10, 0), (99, 88), (0, 10)])
        # 元リストは変わらない
        self.assertEqual(v[2], (10, 10))

    def test_out_of_range_raises(self):
        with self.assertRaises(IndexError):
            move_endpoint([(0, 0), (1, 1)], 5, (0, 0))


if __name__ == "__main__":
    unittest.main()
