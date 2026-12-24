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


GRADE = """
import hashlib, sys
import numpy as np
sys.path.insert(0, "tests")
import grading
from test_grade_binned import random_plans
h, graded = hashlib.sha1(), 0
for seed in range(12):
    rng = np.random.default_rng(seed)
    pack = grading.PlanPack(random_plans(rng, 60, (0, 0, 900, 900)))
    for n in [1] * 150 + [2, 7, 30, 400]:
        x, y = rng.uniform(-60, 960, n), rng.uniform(-60, 960, n)
        if n == 1 and rng.random() < .3:
            x = np.repeat(pack.box[int(rng.integers(len(pack.box))), 0], 1)        # (on a plan's box)
        z = 100 + rng.normal(0, 3, n)
        got = grading.grade_points(x, y, z, pack, grading.ROAD_LIFT)
        graded += int((got != z).sum())
        h.update(np.asarray(got, np.float64).tobytes())
print(h.hexdigest(), "graded" if graded > 300 else graded)
"""


def portals_distance(xy, p):
    """portals._through's distance of p from the line xy."""
    import dnp
    a, d = xy[:-1], xy[1:] - xy[:-1]
    t = np.clip(((p - a) * d).sum(1) / np.maximum((d * d).sum(1), 1e-12), 0.0, 1.0)
    return float(dnp.hypot(*(a + t[:, None] * d - p).T).min())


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

    def test_arcs(self):
        import roadmarkings
        rng = np.random.default_rng(7)
        for turn in range(300):
            xy = np.cumsum(rng.normal(0, 9, (int(rng.integers(1, 40)), 2 + turn % 2)), 0)
            if len(xy) > 3:
                xy[2] = xy[1]
            if turn % 7 == 0:
                xy = np.asfortranarray(xy)
            if turn % 11 == 0:
                xy = xy.astype(np.float32)
            for fn in (nativemaths.arcs, roadmarkings.arc):
                a, b = both(lambda: fn(xy))
                self.assertEqual((a.dtype, bits(a)), (b.dtype, bits(b)))

    def test_deck_beside(self):
        rng = np.random.default_rng(8)
        n = 0
        for turn in range(200):
            lines = []
            for _ in range(int(rng.integers(0, 12))):
                a, k = rng.uniform(0, 6.28), int(rng.integers(0, 30))
                lines.append(rng.uniform(-60, 60, 2) + np.arange(k)[:, None] * 4 * np.array([np.cos(a), np.sin(a)]))
            if lines and turn % 3 == 0 and len(lines[0]):
                lines.append(np.c_[lines[0] + [0, 16.0], np.zeros(len(lines[0]))])      # (sampled lengths of whole steps)
            widths = [float(w) for w in rng.uniform(3, 15, len(lines))]
            a, b = both(lambda: roads._deck_beside(lines, widths))
            self.assertEqual(a, b)
            n += len(a)
        self.assertGreater(n, 100)

    def test_over_tunnels(self):
        import fast
        rng = np.random.default_rng(9)
        hits = 0
        for turn in range(200):
            m = int(rng.integers(1, 400))
            e, n = rng.uniform(-90, 90, m), rng.uniform(-90, 90, m)
            if turn % 3 == 0:
                e, n = np.round(e), np.round(n)
            if turn % 10 == 0:
                e[0] = np.nan
            zones = []
            for _ in range(int(rng.integers(0, 9))):
                k = int(rng.integers(0, 12))
                xy = np.cumsum(rng.uniform(-25, 25, (k, 2)), 0) + rng.uniform(-140, 140, 2)
                zones.append((np.round(xy) if turn % 3 == 0 else xy, float(rng.integers(2, 12))))
            keep = float(rng.choice([0.0, 12.0]))
            a, b = np.zeros(m, bool), np.zeros(m, bool)
            for xy, hw in zones:
                fast._ef.over_tunnel(a, e, n, np.ascontiguousarray(xy), hw, keep)
            nativemaths.over_tunnels(b, e, n, zones, keep)
            self.assertEqual(a.tobytes(), b.tobytes())
            hits += int(a.sum())
        self.assertGreater(hits, 1000)

    def lines(self, rng, n, cols):
        """A wandering line with repeated points, straight runs and a loop back now and then."""
        xy = np.cumsum(rng.normal(0, 3, (n, cols)), axis=0)
        kind = rng.integers(5)
        if kind == 0:
            xy = np.round(xy)
        elif kind == 1 and n > 3:
            xy[n // 2] = xy[n // 2 - 1]
            xy[-1] = xy[0]
        elif kind == 2:
            xy[:, 1] = xy[:, 0] * 2
        elif kind == 3:
            xy[:] = xy[0]
        return xy

    def test_simplify(self):
        import navgraph
        rng = np.random.default_rng(8)
        cut = 0
        for turn in range(2500):
            n, cols = int(rng.choice([1, 2, 3, 4, 9, 40, 200])), int(rng.choice([2, 3, 4]))
            p = self.lines(rng, n, cols)
            if turn % 40 == 0:
                p[int(rng.integers(n)), int(rng.integers(cols))] = np.nan
            if turn % 7 == 0:
                p = np.asfortranarray(p)
            tol, ztol = float(rng.choice([0.0, 0.05, 0.25, 1.0, 5.0])), [None, 0.05, 0.3][turn % 3]
            a, b = both(lambda: roads.simplify(p, tol, ztol))
            self.assertEqual(bits(a), bits(b), turn)
            cut += len(a) < n
            a, b = both(lambda: navgraph._rdp(p[:, :2], tol))
            self.assertEqual((a.dtype, a.tolist()), (b.dtype, b.tolist()), turn)
        self.assertGreater(cut, 300)

    def test_nearest_line(self):
        import exitsigns
        rng = np.random.default_rng(9)
        for turn in range(1500):
            rows = [(f"r{j}", None, self.lines(rng, int(rng.integers(1, 30)), int(rng.choice([2, 3]))), 0.0)
                    for j in range(int(rng.integers(0, 4)))]
            if rows and turn % 9 == 0:
                rows.append(("same", None, rows[0][2].copy(), 0.0))         # (a tie: the first stays)
            q = rng.normal(0, 10, 2) if turn % 4 or not rows else rows[0][2][0, :2].copy()
            a, b = both(lambda: exitsigns._nearest(q, rows))
            self.assertEqual(a is None, b is None)
            if a is None:
                continue
            self.assertIs(a[3], b[3])
            self.assertEqual((a[1], a[4]), (b[1], b[4]), turn)
            for i in (0, 5, 6, 7):
                self.assertEqual(bits(a[i]), bits(b[i]), (turn, i))

    def test_stations_read_along_a_line(self):
        import rampmerges
        rng = np.random.default_rng(10)
        for turn in range(1000):
            p = self.lines(rng, int(rng.integers(1, 40)), int(rng.choice([3, 4])))
            at = np.sort(rng.uniform(-5, 80, int(rng.integers(0, 50)))) if turn % 5 else float(rng.uniform(-5, 50))
            a, b = both(lambda: rampmerges.sample(p, at))
            self.assertEqual(bits(a), bits(b), turn)
            s = np.sort(rng.uniform(0, 60, len(p)))
            a, b = both(lambda: rampmerges._at_edge((s, p), np.atleast_1d(at)))
            self.assertEqual(bits(a), bits(b), turn)

    def test_centroid(self):
        import busstations
        import fast
        rng = np.random.default_rng(13)
        means = 0
        for turn in range(3000):
            n = int(rng.choice([1, 2, 3, 4, 5, 9, 40, 300]))
            p = self.lines(rng, n, 2)
            if turn % 6 == 0:
                p = np.concatenate([p, p[:1]])
            if turn % 50 == 0:
                p = p * -0.0
            if turn % 77 == 0:
                p[0, 0] = np.nan
            a, b = busstations.centroid(p), fast._ef.bnge_centroid(p)
            self.assertEqual(bits(a), bits(b), (turn, p[:4]))
            means += fast._ef.ring_centroid(p) is None
        self.assertGreater(means, 300)

    def test_lengths_and_boxes(self):
        rng = np.random.default_rng(21)
        lines = []
        for turn in range(1500):
            p = self.lines(rng, int(rng.choice([1, 2, 3, 7, 8, 9, 10, 40, 129, 130, 400])), 2 + turn % 2)
            if turn % 40 == 0:
                p = p * -0.0
            if turn % 55 == 0:
                p[int(rng.integers(len(p))), int(rng.integers(2))] = np.nan
            if turn % 9 == 0:
                p = p[::-1]
            lines.append(p)
            a, b = both(lambda: nativemaths.path_len(p))
            self.assertEqual(bits(a), bits(b), (turn, len(p)))
        for some in (lines, lines[:1], []):
            a, b = both(lambda: nativemaths.line_boxes(some))
            self.assertEqual((a.shape, bits(a + 0.0)), (b.shape, bits(b + 0.0)))
        a, b = both(lambda: nativemaths.path_len(np.array([[0, 0], [3, 4]])))       # (not float64: numpy's)
        self.assertEqual((a, b), (5.0, 5.0))

    def test_spans_joined_end_to_end(self):
        import dnp
        rng, near = np.random.default_rng(23), 0.75
        hits = 0
        for turn in range(60):
            n = int(rng.integers(1, 60))
            ue = rng.uniform(0, 40, (n, 2, 2))
            for k in range(1, n):
                if rng.random() < .4:       # (ends at a joint, exactly near m off it, a hair either side)
                    off = float(rng.choice([0.0, near, np.nextafter(near, 0), np.nextafter(near, 1), 0.53]))
                    ue[k, int(rng.integers(2))] = ue[int(rng.integers(k)), int(rng.integers(2))] + \
                        (off, 0.0 if rng.random() < .5 else off)
            stub = rng.random(n) < .25
            if turn % 10 == 0:
                ue[0, 0, 0] = np.nan
            want = []
            for i in range(n):              # (_lower_underpasses' own)
                d = dnp.hypot(ue[:, :, None, 0] - ue[i, None, None, :, 0], ue[:, :, None, 1] - ue[i, None, None, :, 1])
                d[i] = np.inf
                if not stub[i]:
                    d[stub] = np.inf
                want.append(bool((d < near).any()))
            self.assertEqual(nativemaths.ends_joined(ue, stub, near), want)
            hits += sum(want)
        self.assertGreater(hits, 300)

    def test_a_platform_cut_in_bands(self):
        import railstationmesh
        rng = np.random.default_rng(25)
        for turn in range(400):
            n = int(rng.integers(3, 30))
            t = np.sort(rng.uniform(0, 2 * np.pi, n))
            ring = np.stack([np.cos(t) * rng.uniform(4, 90), np.sin(t) * rng.uniform(2, 9)], 1)
            if turn % 3 == 0:
                ring = np.round(ring)       # (corners on the cuts)
            u = np.array([1.0, 0.0]) if turn % 2 else np.array([0.6, 0.8])
            for c in (0.0, 2.0, float(ring[0] @ u), 1e4, -1e4):
                for ge in (True, False):
                    a, b = both(lambda: railstationmesh._clip_half(ring, u, c, ge))
                    self.assertEqual((a.shape, bits(a)), (b.shape, bits(b)), (turn, c, ge))
            a, b = both(lambda: railstationmesh.bands(ring))
            self.assertEqual([bits(x) for x in a], [bits(x) for x in b])

    def test_grading_few_points_of_many_plans(self):
        """The heights of the points alone, in tens and all at once under many roads: with the switch read (once a
        process) on and off."""
        import subprocess
        got = [subprocess.run([sys.executable, "-W", "ignore", "-c", GRADE], cwd=os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), env={**os.environ, "BNGE_NATIVE_MATHS": on}, capture_output=True, text=True,
            check=True).stdout for on in ("", "1")]
        self.assertEqual(got[0], got[1])
        self.assertIn("graded", got[0])

    def test_ramps_held_at_the_deck_beside_them(self):
        """roads._tie_beside: ramps along, off and across a deck, ends on it and a step off it, a height missing."""
        from types import SimpleNamespace
        rng, held = np.random.default_rng(3), 0
        for turn in range(400):
            lines, zs, specs = [], [], []
            for _ in range(int(rng.integers(1, 7))):
                m = int(rng.integers(2, 60))
                x = np.linspace(rng.choice([0, 0, 50, 200]), rng.choice([200, 400, 400.]), m)
                y = rng.choice([0, 2., 4, 6]) + rng.choice([0, 0, .02, .05, -.03]) * (x - x[0])
                if rng.random() < .2:
                    x = np.round(x / 10) * 10           # (points on one another: segments of no length, ties)
                if rng.random() < .3:
                    x, y = x[::-1].copy(), y[::-1].copy()
                z = 10 + rng.choice([0, 1, 3., 8]) + .01 * x + rng.normal(0, .05, m)
                if rng.random() < .03:
                    z[int(rng.integers(m))] = np.nan
                lines.append(np.c_[x, y])
                zs.append(z)
                specs.append(SimpleNamespace(width=float(rng.choice([4, 7, 11., 14])), link=bool(rng.random() < .5)))
            measured = [bool(rng.random() < .3) for _ in lines] if rng.random() < .5 else None
            a, b = both(lambda: roads._tie_beside(lines, zs, specs, measured))
            self.assertEqual([bits(z) for z in a], [bits(z) for z in b], turn)
            held += [bits(z) for z in a] != [bits(z) for z in zs]
        self.assertGreater(held, 100)

    def test_a_mouths_own_roads(self):
        import portals
        rng, some = np.random.default_rng(21), 0
        for turn in range(300):
            lines = [(k, 4.0, np.round(self.lines(rng, int(rng.integers(2, 25)), 2), int(rng.integers(0, 4))))
                     for k in range(int(rng.integers(0, 9)))]
            p = np.round(rng.normal(0, 20, 2), 1)
            reach = float(rng.choice([1.0, 5.0, 20.0]))
            if lines and turn % 3 == 0:         # (a line just at reach)
                reach = portals_distance(lines[0][2], p)
            a, b = both(lambda: portals._through(lines, p, reach))
            self.assertEqual(a, b, turn)
            some += bool(a)
        self.assertGreater(some, 30)

    def test_sign_roads_near_a_tile(self):
        """speedsigns' and dirsigns' road arrays: roads in, out of and exactly on the box and its margin."""
        import dirsigns
        import speedsigns
        rng = np.random.default_rng(22)
        for turn in range(150):
            rows = {}
            for k in range(int(rng.integers(0, 12))):
                n = int(rng.integers(2, 9))
                pts = rng.normal(0, 400, 2) + np.cumsum(rng.normal(0, 40, (n, 2)), axis=0)
                if k % 4 == 0:                  # (its largest x on the margin's edge)
                    pts[:, 0] += -100.0 - speedsigns.MARGIN_M - pts[:, 0].max()
                if k == 5:
                    pts[0, 0] = np.nan
                rows[str(k)] = (pts / 1e5, pts, (1.0, 0.0, 2.0, 0.0, 3.0), [(0.0, "a"), (1.0, f"c{k}")], [(0.5, 30.0)],
                                [(0.1, 0.2)], (0, "primary"))
            box = (-100.0, -100.0, 100.0, 100.0)
            for make in (lambda: speedsigns._arrays(iter(rows.values()), box),
                         lambda: dirsigns._arrays(rows, box, speedsigns.MARGIN_M, None, {})):
                a, b = both(make)
                self.assertEqual(a is None, b is None)
                for x, y in zip(a or (), b or ()):
                    self.assertEqual((x.dtype, x.shape, x.tobytes()), (y.dtype, y.shape, y.tobytes()), turn)

    def test_station_distances(self):
        import gasstations
        rng = np.random.default_rng(11)
        for turn in range(400):
            ln = self.lines(rng, int(rng.integers(2, 30)), 2)
            pts = rng.normal(0, 20, (int(rng.integers(0, 12)), 2))
            a, b = both(lambda: gasstations._seg_dist(pts, ln[:-1], ln[1:]))
            self.assertEqual(bits(a), bits(b), turn)

    def test_crossings_with_their_ground_line(self):
        rng = np.random.default_rng(12)
        some = 0
        for turn in range(300):
            deck = [self.lines(rng, int(rng.integers(2, 12)), 2) for _ in range(int(rng.integers(0, 3)))]
            ground = [self.lines(rng, int(rng.integers(1, 30)), 2) for _ in range(int(rng.integers(0, 9)))]
            want = [c + (g,) for c, g in zip(roads._crossings(deck, ground), roads.fast_crossing_ground(deck, ground))]
            got = both(lambda: roads._crossings_ground(deck, ground))[1]
            self.assertEqual([(c[0], c[1], c[2].tobytes(), c[3]) for c in want],
                             [(c[0], c[1], c[2].tobytes(), c[3]) for c in got])
            some += bool(got)
        self.assertGreater(some, 50)


if __name__ == "__main__":
    unittest.main()
