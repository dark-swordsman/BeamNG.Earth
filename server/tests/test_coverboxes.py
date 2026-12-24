"""BNGE_COVER_BOXES (a fork experiment): the points over the covered tunnels / UNGRADED roads found by the lines' boxes
first are earthfast.over_tunnel's of every line, exactly."""
import os
import sys
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import coverboxes  # noqa: E402
import grading  # noqa: E402


def planner(zones):
    return SimpleNamespace(lock=threading.Lock(), covers={"a": zones[::2], "b": zones[1::2]},
                           keeps={"a": zones[::2], "b": zones[1::2]})


def both(zones, e, n, keys=("a", "b")):
    out = []
    for on in (False, True):
        with mock.patch.object(coverboxes, "ON", on):
            p = planner(zones)
            out.append((grading._Planner._over_tunnels(p, e, n, keys), grading._Planner._on_kept(p, e, n, keys)))
    return out


class Same(unittest.TestCase):
    def check(self, zones, e, n):
        (a, b), (c, d) = both(zones, e, n)
        for x, y in ((a, c), (b, d)):
            self.assertEqual(x is None, y is None)
            if x is not None:
                self.assertEqual(x.dtype, y.dtype)
                np.testing.assert_array_equal(x, y)
        return 0 if a is None else int(a.sum())

    def test_random_lines_and_points(self):
        rng = np.random.default_rng(3)
        hit = 0
        for trial in range(120):
            zones = []
            for _ in range(rng.integers(0, 30)):
                k = rng.integers(2, 12)
                xy = np.cumsum(rng.normal(0, 60, (k, 2)), 0) + rng.uniform(-900, 900, 2)
                zones.append((np.c_[xy, np.zeros(k)] if trial % 3 else xy, float(rng.uniform(1, 25))))
            m = int(rng.integers(1, 4000))
            e, n = rng.uniform(-400, 400, m), rng.uniform(-400, 400, m)
            if trial % 4 == 0:
                e[rng.integers(0, m, 3)] = np.nan
                n[rng.integers(0, m, 3)] = np.inf
            hit += self.check(zones, e, n) > 0
        self.assertGreater(hit, 40)

    def test_points_on_the_box_edges(self):
        # a straight tube: its box's edge is the half width itself, where the kernel takes d == hw
        z = [(np.array([[0.0, 0.0], [100.0, 0.0]]), 5.0), (np.array([[0.1, 0.3], [0.1, 77.7]]), 4.3)]
        e = np.array([50.0, 50.0, 50.0, 0.0, 100.0, np.nextafter(50, 60), 4.3 + 0.1, 0.1 - 4.3])
        n = np.array([5.0, -5.0, np.nextafter(5.0, 6.0), 0.0, 0.0, 5.0, 40.0, 40.0])
        self.check(z, e, n)
        for i in range(len(e)):
            self.check(z, e[i:i + 1], n[i:i + 1])

    def test_odd_input(self):
        z = [(np.array([[0.0, 0.0], [100.0, 0.0]]), 5.0), (np.array([[0.0, 0.0], [np.nan, 1.0], [50.0, 0.0], [90.0, 0.0]]), 5.0),
             (np.array([[3.0, 0.0]]), 5.0)]
        self.check(z, np.array([50.0, 60.0]), np.array([1.0, 90.0]))
        self.check(z, np.full(3, np.nan), np.zeros(3))
        self.check(z, np.zeros(0), np.zeros(0))
        self.check([], np.zeros(4), np.zeros(4))
        # (strided points, as a grid's column)
        g = np.random.default_rng(1).uniform(0, 100, (50, 2))
        self.check(z, g[:, 0], g[:, 1])

    def test_a_new_line_at_an_old_address(self):
        coverboxes._boxes.clear()
        xy = np.array([[0.0, 0.0], [100.0, 0.0]])
        self.assertEqual(coverboxes._box(xy), (0.0, 0.0, 100.0, 0.0))
        coverboxes._boxes[id(xy)] = (np.zeros((2, 2)), (900.0, 900.0, 901.0, 901.0))
        self.assertEqual(coverboxes._box(xy), (0.0, 0.0, 100.0, 0.0))

    def test_what_is_kept_is_bounded(self):
        with mock.patch.object(coverboxes, "KEPT", 5):
            keep = [np.zeros((2, 2)) + i for i in range(40)]
            for xy in keep:
                coverboxes._box(xy)
            self.assertLessEqual(len(coverboxes._boxes), 5)


if __name__ == "__main__":
    unittest.main()
