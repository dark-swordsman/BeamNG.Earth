"""BNGE_LEAN_SETS (grading.LeanPack): a merged plan set held small in Rust gives the arrays and the heights PlanPack's
gives, bit for bit; the sets let go when the kept ones are over their size."""
import os
import sys
import threading
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import fast  # noqa: E402
import grading  # noqa: E402
import memcaps  # noqa: E402

HAS = hasattr(fast._ef, "BngeLeanPack")


def _plans(rng, n):
    """n random roads round the origin, crossing and joining, with every per-road thing a plan can carry."""
    out = []
    for r in range(n):
        k = int(rng.integers(2, 25))
        a = rng.uniform(0, 2 * np.pi) + np.cumsum(rng.normal(0, 0.12, k))
        step = rng.uniform(3.0, 12.0, k)
        xy = rng.uniform(-150, 150, 2) + np.stack([np.cumsum(np.cos(a) * step), np.cumsum(np.sin(a) * step)], 1)
        if out and rng.random() < 0.4:      # (goes on from another road's end: a weld, or its mouth trimmed)
            xy = xy - xy[0] + out[int(rng.integers(len(out)))].xy[-1]
        cut = None
        if rng.random() < 0.3:
            cut = np.full((k - 1, 6), np.nan)
            on = rng.random(k - 1) < 0.5
            cut[on, :3] = np.stack([rng.uniform(4, 8, on.sum()), rng.uniform(12, 20, on.sum()), rng.uniform(8, 14, on.sum())], 1)
        p = grading.Plan(xy, rng.uniform(8, 14) + np.cumsum(rng.normal(0, 0.2, k)), rng.uniform(2, 9),
                         abut=tuple(rng.random(2) < 0.2), cut=cut, road_half=rng.uniform(2, 9))
        p.rid, p.rank = int(rng.integers(-1, 12)), int(rng.integers(-1, 6))
        p.steep, p.open_tunnel = bool(rng.random() < 0.2), bool(rng.random() < 0.1)
        if rng.random() < 0.2:
            p.max_wall = float(rng.uniform(1, 6))
        if rng.random() < 0.4:
            p.bank = rng.normal(0, 0.03, k)
        if rng.random() < 0.3:
            p.widen = np.maximum(rng.normal(0, 1.0, k), 0.0)
        out.append(p)
    return out


def _same(a, b):
    a, b = np.ascontiguousarray(a), np.ascontiguousarray(b)
    return a.dtype == b.dtype and a.shape == b.shape and a.tobytes() == b.tobytes()


@unittest.skipUnless(HAS, "the module has no BngeLeanPack")
class LeanSetsTest(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.object(grading, "LEAN_SETS", True), mock.patch.object(grading, "BATTER_ON", False),
                  mock.patch.object(grading, "GRADE_BINNED_ON", True)):
            p.start()
            self.addCleanup(p.stop)
        self.assertTrue(grading.lean_sets())

    def _pair(self, plans):
        keep = [(p.xy.tobytes(), p.z.tobytes()) for p in plans]
        lean = grading.merge_plan_set(plans, lean=True)
        self.assertEqual([(p.xy.tobytes(), p.z.tobytes()) for p in plans], keep, "the cells' plans were changed")
        return lean, grading.merge_plan_set(list(plans))

    def test_random_sets(self):
        welded = 0
        for seed in range(60):
            rng = np.random.default_rng(seed)
            plans = _plans(rng, int(rng.integers(1, 30)))
            lean, pack = self._pair(plans)
            self.assertEqual(lean.n, pack.n)
            self.assertEqual(lean.max_h, float(np.max(pack.h, initial=0.0)))
            boxes = [(-1e9, -1e9, 1e9, 1e9), (5e3, 5e3, 6e3, 6e3)]
            boxes += [tuple(np.sort(rng.uniform(-250, 250, (2, 2)), axis=0).reshape(-1)) for _ in range(6)]
            for b in boxes:
                a, w = lean.near(*b), pack.near(*b)
                self.assertEqual(a is None, w is None, (seed, b))
                if a is not None:
                    self.assertTrue(all(_same(x, y) for x, y in zip(a, w, strict=True)), (seed, b))
            for k in (1, 7, 900):
                pts = rng.uniform(-260, 260, (k, 2))
                pts[: k // 3] = np.concatenate([p.xy for p in plans])[rng.integers(0, sum(len(p.xy) for p in plans), k // 3)]
                if k > 7:
                    pts[-3] = np.nan
                base = rng.uniform(5, 20, k)
                for lift in (0.0, 0.05):
                    self.assertTrue(_same(grading.grade_points(pts[:, 0], pts[:, 1], base, lean, lift),
                                          grading.grade_points(pts[:, 0], pts[:, 1], base, pack, lift)), (seed, k, lift))
            welded += sum(p.z.tobytes() != q.z.tobytes() for p, q in zip(plans, self._merged(plans), strict=True)
                          if p.z.shape == q.z.shape)
        self.assertGreater(welded, 0, "no set had a weld")

    @staticmethod
    def _merged(plans):
        got = list(plans)
        grading.merge_plan_set(got)
        return got

    def test_empty(self):
        base = np.array([1.0, 2.0])
        for plans in ([], ):
            lean, pack = self._pair(plans)
            self.assertIsNone(lean.near(-1e9, -1e9, 1e9, 1e9))
            self.assertTrue(_same(grading.grade_points(base, base, base, lean), grading.grade_points(base, base, base, pack)))

    def test_smaller(self):
        lean, pack = self._pair(_plans(np.random.default_rng(1), 200))
        self.assertLess(3 * grading._pack_bytes(lean), grading._pack_bytes(pack))

    def test_planner(self):
        """_plan_set under a small cap, and with the switch off: the same heights; the plans asked for themselves."""
        def planner():
            g = grading._Planner.__new__(grading._Planner)
            g.lock = threading.Lock()
            g.cells = {k: list(zip((f"r{k}.{i}" for i in range(9)), _plans(np.random.default_rng(k), 9))) for k in range(5)}
            g._cell_plans = g.cells.__getitem__
            g._short_read = lambda keys: None
            return g
        asks = [[0], [0, 1], [1, 2, 3], [0], [3, 4], [0, 1], [1, 2, 3], [0]]
        rng = np.random.default_rng(3)
        x, y = rng.uniform(-260, 260, (2, 700))
        base = rng.uniform(5, 20, 700)
        with mock.patch.object(grading, "_SETS", grading._PlanSets()), \
                mock.patch.object(memcaps, "cap", lambda name: 20000):
            g = planner()
            got = [grading.grade_points(x, y, base, g._plan_set(a, False)[1]) for a in asks]
            self.assertIsInstance(g._plan_set([0], False)[1], grading.LeanPack)
            self.assertLess(len(g._plan_sets), 4)
            full = g._plan_set([0, 1], False, full=True)
            self.assertIsInstance(full[1], grading.PlanPack)
        with mock.patch.object(grading, "LEAN_SETS", False):
            h = planner()
            want = [grading.grade_points(x, y, base, h._plan_set(a, False)[1]) for a in asks]
            self.assertTrue(all(_same(p.z, q.z) for p, q in zip(full[0], h._plan_set([0, 1], False)[0], strict=True)))
        self.assertTrue(all(_same(a, b) for a, b in zip(got, want, strict=True)))


if __name__ == "__main__":
    unittest.main()
