"""BNGE_BOARD_EDGES: a cell's boards test only the state line edges near it, and find the same boards."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import exitsigns
import roads
import travelboards

SPEC = roads.Spec(7.0, "paved", False, "primary", False, dir=0, lanes=2)


def both(fn):
    was, got = (travelboards.BOARD_EDGES, exitsigns.BOXES), []
    try:
        for on in (False, True):
            travelboards.BOARD_EDGES = exitsigns.BOXES = on
            got.append(fn())
    finally:
        travelboards.BOARD_EDGES, exitsigns.BOXES = was
    return got


def places():
    """Points on state lines (vertices and middles of outline edges), and inland ones."""
    lower, _upper, edges = travelboards._state_edges()
    rng = np.random.default_rng(1)
    out = [np.array([-87.63, 41.88]), np.array([-100.0, 31.5])]
    for _ in range(40):
        lo, hi = edges[int(rng.integers(len(edges)))]
        k = int(rng.integers(len(lo)))
        out += [lo[k].copy(), (lo[k] + hi[k]) / 2]
    return out


def paths(rng, c, n, reach):
    return [c + rng.uniform(-reach, reach, 2) + np.cumsum(rng.normal(0, reach / 8, (int(rng.integers(2, 9)), 2)), 0)
            for _ in range(n)]


class Same(unittest.TestCase):
    def test_which_paths_meet_a_state_line(self):
        rng = np.random.default_rng(2)
        met = missed = 0
        for c in places():
            for reach in (.001, .02, .3):
                ps = paths(rng, c, 12, reach)
                ps.append(np.array([c, c]))                     # (a box touching an edge at one point)
                ps.append(np.array([c, c + [.5, 0.]]))
                a, b = both(lambda: [bool(f(p)) for f in [travelboards.boundary_test(ps)] for p in ps])
                self.assertEqual(a, b)
                self.assertEqual(a, [travelboards.boundary_near(p) for p in ps])
                met += sum(a)
                missed += len(a) - sum(a)
        self.assertGreater(min(met, missed), 200)
        self.assertEqual(travelboards.boundary_test([]), travelboards.boundary_near)

    def test_the_boards(self):
        rng = np.random.default_rng(3)
        boards = 0
        for c in places():
            u = rng.normal(0, 1, 2)
            u /= np.hypot(*u)
            rows = []
            for i, off in enumerate(rng.uniform(-.004, .004, (4, 2))):
                line = c + off + u * np.linspace(-.02, .02, 9)[:, None]
                for j, part in enumerate((line[:5], line[4:])):
                    rows.append(dict(fid=f"r{i}.{j}", wid=10 * i + j, spec=SPEC, path=part))
            a, b = both(lambda: repr(travelboards.candidates(rows)))
            self.assertEqual(a, b)
            boards += a.count("welcome")
        self.assertGreater(boards, 5)

    def test_a_point_along_a_path(self):
        rng = np.random.default_rng(4)
        for p in paths(rng, np.array([-87., 41.]), 200, .02):
            ds = rng.uniform(-10, 5000, 5).tolist() + [0]
            a, b = both(lambda: [[np.asarray(v, np.float64).tobytes() for v in travelboards.at(q, d)]
                                 for q in (p, p[::-1], p) for d in ds])
            self.assertEqual(a, b)

    def test_the_pavements_near_a_point(self):
        rng = np.random.default_rng(5)
        some = 0
        for _ in range(100):
            rows = []
            for i in range(int(rng.integers(0, 30))):
                p = np.column_stack([rng.uniform(-300, 300, 2) + np.cumsum(rng.normal(0, 30, (4, 2)), 0), np.zeros(4)])
                rows.append((f"r{i}", SPEC, p, 7.0))
            q = rng.uniform(-300, 300, 3)
            a, b = both(lambda: exitsigns._near_rows(rows, q, 60.0))
            self.assertEqual((a.dtype, a.tolist()), (b.dtype, b.tolist()))
            some += len(a)
        self.assertGreater(some, 50)


if __name__ == "__main__":
    unittest.main()
