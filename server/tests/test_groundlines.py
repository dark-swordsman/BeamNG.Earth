"""BNGE_TUNNEL_LINES: the packed ground roads give the lines, crossings and covers the dict's loops give."""
import os
import sys
import types
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import groundlines
import roads


def town(rng, n):
    """{(fid, "g"): [lines]} of n roads: short lines, an empty key, lines of 0 and 1 points, a list of lists."""
    out = {}
    for i in rng.permutation(n).tolist():
        lines = []
        for _ in range(int(rng.integers(0, 4))):
            k = int(rng.integers(0, 6))
            ln = np.cumsum(rng.uniform(-25, 25, (k, 2)), 0) + rng.uniform(-150, 150, 2)
            lines.append(ln if i % 9 else ln.tolist())
        out[(f"w{i}", "g")] = lines
    return out


def both(fn):
    got = []
    was = groundlines.ON
    try:
        for on in (False, True):
            groundlines.ON = on
            groundlines.drop()
            got.append(fn())
    finally:
        groundlines.ON = was
        groundlines.drop()
    return got


def flat(v):
    if isinstance(v, np.ndarray):
        return v.dtype.str, v.shape, v.tobytes()
    if isinstance(v, (list, tuple)):
        return [flat(x) for x in v]
    if isinstance(v, dict):
        return [(k, flat(x)) for k, x in v.items()]
    return repr(v)


class Lines(unittest.TestCase):
    def same(self, fn):
        a, b = both(fn)
        self.assertEqual(flat(a), flat(b))
        return a

    def test_the_readers(self):
        rng = np.random.default_rng(2)
        n = [0, 0, 0, 0]
        for turn in range(120):
            ground = town(rng, int(rng.integers(0, 60)))
            xy = np.cumsum(rng.uniform(0, 12, (int(rng.integers(2, 25)), 2)), 0) - 80
            if turn % 4 == 0 and ground:        # an end exactly on the box's limit, and a road through a sample
                r = roads.CHAIN_END_M
                ground[("edge", "g")] = [np.array([xy.max(0) + r, xy.max(0) + 50]), np.array([xy[1], xy[1] + 30])]
            s = np.r_[0.0, np.cumsum(np.hypot(*np.diff(xy, axis=0).T))]
            n[0] += len(self.same(lambda: roads._ground_lines_near(xy, ground)))
            hw = {k: float(rng.uniform(1, 9)) for k in ground if rng.random() < 0.8}
            me = types.SimpleNamespace(_hw=hw, _ground=lambda p: 5 + p[:, 0] * 0.01 + p[:, 1] * 0.003)
            kinds = rng.integers(0, 3, len(xy))
            cover = rng.uniform(-1, 9, len(xy)) if turn % 2 else None
            T = roads.TunnelProfiles
            got = self.same(lambda: T._cover_roads(me, xy, s, kinds, ground, cover))
            n[1] += int((got != kinds).any())
            n[2] += self.same(lambda: T._bore_crossings(me, xy, s, ground)) is not None
            floor = np.zeros(len(xy))
            self.same(lambda: T._bore_fit(me, xy, s, floor, ground))
            mouths = (bool(turn % 3), bool(turn % 5))
            caps, _ = self.same(lambda: T._road_caps(me, xy, floor, 5.0, [6.0, 6.0], mouths, 8.0, ground))
            n[3] += caps is not None
        self.assertTrue(all(v > 5 for v in n), n)

    def test_touching_keeps_every_line_within_reach(self):
        rng = np.random.default_rng(4)
        for _ in range(60):
            ground = town(rng, 50)
            pts = rng.uniform(-170, 170, (int(rng.integers(1, 12)), 2))
            got = [(k, ln.tobytes()) for k, lns in groundlines.touching(ground, pts, 3.0) for ln in lns]
            every = [(k, np.asarray(ln, float).reshape(-1, 2)) for k, lns in ground.items() for ln in lns]
            want = [(k, ln.tobytes()) for k, ln in every if len(ln) >= 2 and
                    roads._seg_dist(pts, ln[:-1], ln[1:]).min() <= 3.0]
            self.assertEqual([x for x in got if x in set(want)], want)

    def test_a_ground_that_changed_is_packed_again(self):
        rng = np.random.default_rng(6)
        ground = town(rng, 20)
        a = groundlines.pack(ground)
        self.assertIs(groundlines.pack(dict(ground)), a)            # the same lists: the same pack
        k = next(k for k, v in ground.items() if v)
        ground[k] = [np.array(ln, float) + 1000.0 for ln in ground[k]]      # the same keys, other lines
        b = groundlines.pack(ground)
        self.assertIsNot(b, a)
        self.assertGreater(b.pts.max(), 900.0)
        ground[("new", "g")] = [np.zeros((2, 2))]
        self.assertEqual(len(groundlines.pack(ground).lines), len(b.lines) + 1)
        self.assertLessEqual(len(groundlines._tls.kept), groundlines.KEPT)
        groundlines.drop()


if __name__ == "__main__":
    unittest.main()
