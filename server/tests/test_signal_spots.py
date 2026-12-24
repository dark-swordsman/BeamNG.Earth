"""BNGE_SIGNAL_SPOTS: the junction signals' decks, clearance and ground asked less often, the same answers."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import furniture
import roads


def spec(width, cls="motorway", **kw):
    return roads.Spec(width, "paved", True, cls, True, dir=1, lanes=2)._replace(**kw)


def line(rng, k, reach=900.0, step=60.0):
    xy = rng.uniform(-reach, reach, 2) + np.cumsum(rng.normal(0, step, (k, 2)), 0)
    return np.column_stack([xy, 8 + np.cumsum(rng.normal(0, .4, k))])


def on(value, fn):
    was = furniture.SPOTS_ON
    furniture.SPOTS_ON = value
    try:
        return fn()
    finally:
        furniture.SPOTS_ON = was


def one(d):
    pts, half, depth = d
    return pts.tobytes(), np.shape(half), np.asarray(half).tobytes(), depth


class Same(unittest.TestCase):
    def test_the_decks_the_signals_look_at(self):
        """Every clearance _deck_chunks gives and no other: parts of one id twice, sidewalks, tapers, shifts, short and
        long parts, across the box's edge, outside it and touching its corner."""
        rng = np.random.default_rng(4)
        some = 0
        for turn in range(60):
            decks = []
            for i in range(int(rng.integers(0, 9))):
                p = line(rng, int(rng.choice([2, 3, 8, 30])), step=float(rng.choice([4., 25., 80.])))
                decks.append((f"d{i // 2 if turn % 3 else i}",
                              spec(float(rng.choice([7.3, 11.0, 14.6])),
                                   str(rng.choice(["motorway", "primary", "footway"]))), p, -87.6))
            if decks and turn % 5 == 0:
                p = np.array([[-500., 0., 9.], [500., 0., 9.]])         # (its ends on the box's edges)
                decks.append(("edge", spec(9.0), p, -87.6))
            depths = {fid: float(rng.uniform(.5, 3)) for fid, *_ in decks if rng.random() < .7}
            walks = {fid: (1.8, (1, -1) if rng.random() < .5 else (1,)) for fid, *_ in decks if rng.random() < .3}

            def shift(fid, pts):
                return np.linspace(0, 1.8, len(pts)) if fid == "d1" else None

            def width(fid, pts):
                return np.linspace(7.3, 11, len(pts)) if fid == "d2" else None
            box = (-500., -500., 500., 500.)
            a = [roads._deck_clearance(ch) for ch in roads._deck_chunks(decks, box, depths=depths, walks=walks,
                                                                        shift_of=shift, width_of=width) if ch.get("deck")]
            b = roads.deck_clearances(decks, box, depths, walks, shift, width)
            self.assertEqual({one(d) for d in a}, {one(d) for d in b}, turn)
            some += len(b)
        self.assertGreater(some, 100)

    def test_the_clearance(self):
        """The same segments, in the same order, clipped or not; no line, short lines, widths per segment."""
        rng = np.random.default_rng(5)
        for turn in range(80):
            lines = []
            for _ in range(int(rng.integers(0, 12))):
                p = line(rng, int(rng.integers(1, 9)), 200., 40.)
                p = p[:, :2] if rng.random() < .3 else p
                h = 4.0 if rng.random() < .5 or len(p) < 2 else rng.uniform(2, 9, len(p) - 1)
                lines.append((h, p))
            decks = [(line(rng, 4, 200., 40.), 5.0, 2.0), (line(rng, 3, 200., 40.), 5.0)][:turn % 3]
            bounds = None if turn % 2 else (-100., -100., 100., 100.)
            a, b = (on(v, lambda: furniture.RoadClearance(lines, decks, bounds=bounds)) for v in (False, True))
            for k in ("a", "b", "half", "bottom"):
                x, y = getattr(a, k), getattr(b, k)
                self.assertEqual((x.dtype, x.shape, x.tobytes()), (y.dtype, y.shape, y.tobytes()), (turn, k))
            self.assertEqual(a.max_half, b.max_half)
            for _ in range(20):
                row = [furniture.G_SIGNAL, *rng.uniform(-150, 150, 2), float(rng.uniform(0, 12)), 40.0, 1.0, 9.4, 0.0]
                self.assertEqual(a.clear(row), b.clear(row))

    def test_the_ground_is_asked_once_for_the_spot(self):
        c, u, right = np.array([0., 0.]), np.array([1., 0.]), np.array([0., -1.])
        lines = [(4.0, np.array([[0., 0., 0.], [100., 0., 0.]])), (4.0, np.array([[13., -40., 0.], [13., 40., 0.]]))]
        for value in (False, True):
            asked = []

            def ground(x, y):
                asked.append((x, y))
                return .01 * x

            def spot():
                g = furniture._asked_once(ground)
                q = furniture.signal_spot(c, u, right, 4.0, 4.0, lines, ground=g)
                return q, g(*q)
            q, z = on(value, spot)
            self.assertEqual(z, .01 * q[0])
            self.assertEqual(asked[-1], tuple(q))
            self.assertEqual(asked.count(tuple(q)), 1 if value else 2)


if __name__ == "__main__":
    unittest.main()
