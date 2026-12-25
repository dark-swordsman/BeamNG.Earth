"""grading._PlanSets: the merged plan sets held to a byte cap give the same sets as without one."""
import os
import sys
import threading
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import grading  # noqa: E402
import memcaps  # noqa: E402


def _plan(x, y, n=60, half=4.0, rid=1, rank=3):
    xy = np.stack([x + np.arange(n) * 5.0, np.full(n, float(y))], axis=1)
    p = grading.Plan(xy, 10.0 + 0.01 * np.arange(n) + 0.001 * y, half)
    p.rid, p.rank = rid, rank
    return p


def _planner(cells=6):
    """A planner with planned cells and nothing else; each cell's first road goes on into the next cell's (a weld)."""
    g = grading._Planner.__new__(grading._Planner)
    g.lock = threading.Lock()
    g.cells = {k: [(f"r{i}", _plan(k * 295.0, 40.0 * i, rid=i)) for i in range(5)] for k in range(cells)}
    g._cell_plans = g.cells.__getitem__
    g._short_read = lambda keys: None
    return g


def _bits(got):
    return ([(p.xy.tobytes(), p.z.tobytes(), p.half, p.abut) for p in got[0]],
            {k: v.tobytes() if isinstance(v, np.ndarray) else v for k, v in got[1].__dict__.items()
             if k != "_batter_window"})


class PlanSetsBoundTest(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(grading, "_SETS", grading._PlanSets())
        self.sets = p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(grading, "LEAN_SETS", False)      # (the sets' plans and arrays read here; test_lean_sets)
        p.start()
        self.addCleanup(p.stop)

    def _cap(self, mb):
        return mock.patch.object(memcaps, "cap", lambda name: None if mb is None else int(mb * 2 ** 20))

    def test_off_is_the_count(self):
        g = _planner(cells=20)
        with self._cap(None):
            for k in range(20):
                g._plan_set([k], False)
        self.assertEqual(len(g._plan_sets), grading.PLAN_SETS_MAX)
        self.assertFalse(self.sets.order)

    def test_same_sets_when_let_go(self):
        asks = [[0], [0, 1], [1, 2, 3], [0], [4, 5], [0, 1], [1, 2, 3], [2], [0]]
        g, h = _planner(), _planner()
        with self._cap(None):
            want = [_bits(g._plan_set(a, False)) for a in asks]
        with self._cap(0.0001):
            got = [_bits(h._plan_set(a, False)) for a in asks]
            self.assertEqual(len(h._plan_sets), 1, "the last one alone")
        self.assertEqual(got, want)

    def test_oldest_use_goes_first_across_planners(self):
        g, h = _planner(), _planner()
        with self._cap(1000):
            a = g._plan_set([0], False)
            h._plan_set([1], False)
            self.assertIs(g._plan_set([0], False), a)       # (used again: h's is now the oldest)
        one = grading._pack_bytes(a[1])
        with self._cap(2.5 * one / 2 ** 20):
            g._plan_set([2], False)
        self.assertEqual((len(g._plan_sets), len(h._plan_sets)), (2, 0))

    def test_size_counts_the_window_and_new_plans(self):
        g = _planner()
        plans, pack = g._plan_set([0, 1], False)
        n = grading._pack_bytes(pack)
        self.assertEqual(n, sum(v.nbytes for v in pack.__dict__.values() if isinstance(v, np.ndarray)))
        pack._batter_window = ((0, 0, 1, 1), np.zeros(1000))
        self.assertEqual(grading._pack_bytes(pack), n + 8000)
        q = _plan(0, 0)
        self.assertGreater(grading._new_plan_bytes([q], [_plan(0, 0)]), q.xy.nbytes + q.z.nbytes)
        self.assertEqual(grading._new_plan_bytes([q], [q]), 8)

    def test_a_planner_let_go_is_forgotten(self):
        g, h = _planner(), _planner()
        with self._cap(1000):
            g._plan_set([0], False)
            g._cell_plans = None        # (its cycle)
            del g
            import gc
            gc.collect()
            h._plan_set([1], False)
        self.assertEqual(len(self.sets.order), 1)

    def test_shed(self):
        g = _planner()
        g._plan_set([0], False)
        store = mock.Mock(lock=threading.Lock(), planners={(0, 0): g})
        with mock.patch.object(grading, "_ACTIVE_STORE", store):
            self.assertGreater(self.sets.held(), 0)
            self.assertEqual(grading.clear_plan_sets(), 1)
            self.assertEqual(self.sets.held(), 0)


if __name__ == "__main__":
    unittest.main()
