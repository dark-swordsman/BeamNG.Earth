"""BNGE_NATIVE_MATHS: the bnge_* kernels against the numpy loops they stand in for, bit for bit."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bridgetypes
import furniture
import nativemaths
import roads


def both(fn):
    was, got = nativemaths.ON, []
    try:
        for on in (False, True):
            nativemaths.ON = on
            got.append(fn())
    finally:
        nativemaths.ON = was
    return got


def bits(v):
    v = np.asarray(v, np.float64)
    return v.shape, v.tobytes()


@unittest.skipUnless(nativemaths.HAVE, "this earthfast has no bnge_* kernels (tools/build_native.py)")
class Same(unittest.TestCase):
    def test_curve_try(self):
        rng = np.random.default_rng(1)
        loops = 0
        for turn in range(1500):
            n = int(rng.choice([2, 3, 4, 8, 9, 40, 130, 300, 900]))
            L = float(rng.uniform(2, 4 * n))
            s = np.linspace(0.0, L, n)
            want = np.cumsum(rng.normal(0, .3, n)) + 10 * np.exp(-((s - L / 2) / max(L / 6, 1)) ** 2)
            z0, zL = float(want[0] + rng.normal(0, 1)), float(want[-1] + rng.normal(0, 1))
            cap = np.full(n, np.inf) if turn % 3 else want + rng.uniform(0, 4, n)
            K = float(rng.choice([4000.0, 900.0, 200.0, 13.4, 1.0]))
            args = (s, want, cap, z0, zL, float(rng.normal(0, .05)), float(rng.normal(0, .05)), L / max(n - 1, 1), L, K,
                    int(rng.choice([1, 2, 20])))
            before = [a.tobytes() for a in args[:3]]
            a, b = both(lambda: roads._curve_try(*args))
            self.assertEqual(bits(a), bits(b), turn)
            self.assertEqual(before, [x.tobytes() for x in args[:3]])
            loops += args[-1] > 1
        self.assertGreater(loops, 500)

    def test_a_height_missing_answers_as_before(self):
        s = np.linspace(0, 40.0, 21)
        want = np.zeros(21)
        want[7] = np.nan
        for on in (False, True):
            was, nativemaths.ON = nativemaths.ON, on
            try:
                with self.assertRaises(ValueError):
                    roads._curve_try(s, want, np.full(21, np.inf), 0.0, 0.0, 0.0, 0.0, 2.0, 40.0, 900.0, 20)
            finally:
                nativemaths.ON = was

    def test_curve_profile(self):
        rng = np.random.default_rng(5)
        for turn in range(150):
            n = int(rng.integers(3, 200))
            s = np.linspace(0, n * 2.0, n)
            g = np.cumsum(rng.normal(0, .2, n))
            req = g + rng.uniform(0, 7) * (np.abs(s - s[-1] * rng.random()) < 12)
            crest = float(rng.uniform(100, 9000)) if turn % 2 else None
            a, b = both(lambda: roads.curve_profile(s, g, req, float(g[0]), float(g[-1]), .01, -.02, crest_r=crest))
            self.assertEqual(bits(a), bits(b))

    def test_distances(self):
        rng = np.random.default_rng(2)
        for turn in range(400):
            p = rng.uniform(-50, 50, (int(rng.integers(0, 6)), 2))
            m = int(rng.integers(0, 12))
            a, b = rng.uniform(-50, 50, (m, 2)), rng.uniform(-50, 50, (m, 2))
            if m > 2:
                b[1] = a[1]                             # (a segment of no length)
                if len(p):
                    p[0] = a[2]                         # (on a vertex)
                if turn % 9 == 0:
                    a[0, 0] = np.nan
            x, y = both(lambda: roads._seg_dist(p, a, b))
            self.assertEqual(bits(x), bits(y))
            line = np.asarray(np.r_[a, b], order="F" if turn % 2 else "C")
            if len(line) >= 2 and len(p):
                x, y = both(lambda: bridgetypes._seg_dist(p[0], line))
                self.assertEqual(bits(x), bits(y))
                x, y = both(lambda: furniture._seg_dist_min(p[0], line[::-1]))
                self.assertEqual(bits(x), bits(y))

    def test_crossings(self):
        rng = np.random.default_rng(3)
        n = 0
        for turn in range(300):
            def lines(k, cols):
                out = []
                for _ in range(k):
                    ln = np.cumsum(rng.uniform(-20, 20, (int(rng.integers(0, 9)), cols)), 0) + rng.uniform(-60, 60, cols)
                    out.append(np.round(ln) if turn % 3 == 0 else ln)       # (whole metres: exact touches, shared ends)
                return out
            parts, ground = lines(int(rng.integers(0, 4)), 3 if turn % 2 else 2), lines(int(rng.integers(0, 25)), 2)
            if ground and turn % 5 == 0:
                ground[0] = np.asfortranarray(ground[0])
                parts.append(ground[-1].copy())                             # (a part along a ground line)
            for fn in (roads._crossings_by, roads._crossings, roads.fast_crossing_ground):
                a, b = both(lambda: fn(parts, ground))
                self.assertEqual(repr(a), repr(b))
                flat = [r for r in a if isinstance(r, tuple)]
                n += len(flat)
                self.assertEqual([r[2].tobytes() for r in flat], [r[2].tobytes() for r in b if isinstance(r, tuple)])
        self.assertGreater(n, 200)


if __name__ == "__main__":
    unittest.main()
