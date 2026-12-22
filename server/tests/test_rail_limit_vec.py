"""Fork experiment BNGE_RAIL_LIMIT_VEC (railways.limit_segs / limit_near_segs): the height limits' segments measured in
one call give limit_near's answer exactly, at random points, on the 4 m boundary, at zero-length segments and with
one-point lines left out."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import railways  # noqa: E402
import roads  # noqa: E402


def _limits(rng, n):
    out = []
    for _ in range(n):
        k = int(rng.integers(1, 7))
        xy = np.cumsum(rng.normal(0.0, 15.0, (k, 2)), axis=0) + rng.uniform(-300, 300, 2)
        if k >= 3 and rng.random() < 0.3:
            xy[1] = xy[0]                   # (a zero-length segment)
        out.append((xy, float(rng.uniform(2.5, 4.5))))
    return out


class LimitVecTest(unittest.TestCase):
    def test_random_same_answer(self):
        rng = np.random.default_rng(7)
        for trial in range(300):
            limits = _limits(rng, int(rng.integers(0, 40)))
            segs = railways.limit_segs(limits)
            for _ in range(20):
                pt = rng.uniform(-350, 350, 2)
                self.assertEqual(railways.limit_near_segs(segs, pt), railways.limit_near(limits, pt), (trial, pt))

    def test_boundary_and_near_ties(self):
        """Points at exactly LIMIT_NEAR_M and a hair either side of it from a segment: the same answer both ways, and
        the minimum distance itself bit-identical (the per-segment formula is elementwise)."""
        xy = np.array([[0.0, 0.0], [10.0, 0.0], [10.0, 10.0]])
        other = np.array([[100.0, 100.0], [120.0, 100.0]])
        limits = [(other, 3.0), (xy, 4.0), (np.array([[5.0, 5.0]]), 3.0)]
        segs = railways.limit_segs(limits)
        d = railways.LIMIT_NEAR_M
        for off in (d, np.nextafter(d, 0.0), np.nextafter(d, 10.0), d + 1e-9, d - 1e-9):
            for pt in ((5.0, off), (5.0, -off), (10.0 + off, 5.0), (-off, 0.0)):
                pt = np.array(pt)
                self.assertEqual(railways.limit_near_segs(segs, pt), railways.limit_near(limits, pt), (off, pt))
                p = pt[None, :]
                per_line = min(float(roads._seg_dist(p, x[:-1], x[1:]).min()) for x, _h in limits if len(x) >= 2)
                self.assertEqual(float(roads._seg_dist(p, segs[0], segs[1]).min()), per_line)

    def test_none(self):
        self.assertIsNone(railways.limit_segs([]))
        self.assertIsNone(railways.limit_segs([(np.array([[1.0, 2.0]]), 3.0)]))
        self.assertFalse(railways.limit_near_segs(None, (0.0, 0.0)))
        self.assertFalse(railways.limit_near([], (0.0, 0.0)))


if __name__ == "__main__":
    unittest.main()
