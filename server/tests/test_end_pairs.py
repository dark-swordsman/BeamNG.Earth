"""BNGE_END_PAIRS: a bridge's lifts made once for both its ends. BNGE_LIMIT_BOXES: a crossing asks the height limits near
it alone. The same lifts and limits as without either."""
import os
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import grading
import roads
from test_approaches import FRAME, FakeMD, features, flat_elev


def overpass():
    """A 86 m overpass over a two-way motorway, its approaches and the cross streets at their ends."""
    a, b = (43 - 35) / 86, (43 + 35) / 86
    return features([[(-43, 0), (43, 0)], [(-400, 0), (-43, 0)], [(43, 0), (400, 0)],
                     [(-12, -500), (-12, 500)], [(12, 500), (12, -500)],
                     [(43, -300), (43, 300)], [(-43, -300), (-43, 300)]],
                    ["secondary", "secondary", "secondary", "motorway", "motorway", "tertiary", "tertiary"],
                    flags=[(0, "is_bridge", a, b)], ids=["deck", "west", "east", "fwn", "fws", "xe", "xw"])


def planner(elev=flat_elev):
    g = grading.Grader(FRAME, FakeMD(overpass()), elev)
    la, lo, _ = FRAME.enu_to_geodetic(np.array([-35.0, 35.0]), np.array([0.0, 0.0]), 0.0)
    pl = g.store.planners_of(la[:1], lo[:1])[0][0]
    return g, pl, np.stack([np.asarray(v) for v in pl.frame.geodetic_to_enu(la, lo, 0.0)[:2]], 1)


def shape(r):
    """A lift's answer as plain values, its lines as lists."""
    if isinstance(r, (tuple, list)):
        return [shape(v) for v in r]
    return r.tolist() if isinstance(r, np.ndarray) else r


class EndPairsTest(unittest.TestCase):
    def test_both_ends_get_the_lift_they_got_alone(self):
        def cut(la, lo):
            e = np.asarray(FRAME.geodetic_to_enu(np.asarray(la, float), np.asarray(lo, float), 0.0)[0])
            return flat_elev(la, lo) + np.where(e > 0, 1.25, 0.0)      # (one end higher: two different lifts)
        for elev in (flat_elev, cut):
            for order in ((0, 1), (1, 0)):
                got, calls = [], []
                for on in (False, True):
                    with mock.patch.object(grading, "END_PAIRS_ON", on), \
                            mock.patch.object(roads, "LIMIT_BOXES_ON", on), \
                            mock.patch.object(grading, "bridge_lifts", side_effect=grading.bridge_lifts) as made:
                        _g, pl, ends = planner(elev)
                        got.append([shape(pl._end_lift_raw(ends[i])) for i in order])
                        calls.append(made.call_count)
                self.assertEqual(got[0], got[1])
                self.assertTrue(all(r is not None for r in got[0]), "the case: both ends are raised")
                self.assertLess(calls[1], calls[0], "the other end's lifts were kept")

    def test_a_kept_lift_made_short_says_so_again(self):
        import revisit
        _g, pl, _ends = planner()

        def short():
            revisit.fault(here=True)
            return ["lift"]
        with revisit.scope() as first:
            self.assertEqual(pl._pair_lifts(("k",), short), ["lift"])
        with revisit.scope() as again:
            self.assertEqual(pl._pair_lifts(("k",), lambda: self.fail("made twice")), ["lift"])
        with revisit.scope() as other:
            pl._pair_lifts(("other",), lambda: [])
        self.assertTrue(first.n and again.n)
        self.assertFalse(other.n)

    def test_an_error_is_not_kept(self):
        _g, pl, _ends = planner()

        def bad():
            raise OSError("no cell")
        with self.assertRaises(OSError):
            pl._pair_lifts(("k",), bad)
        self.assertEqual(pl._pair_lifts(("k",), lambda: [1]), [1])


class LimitBoxesTest(unittest.TestCase):
    def test_the_same_limit_at_every_point(self):
        rng = np.random.default_rng(5)
        limits = [(np.cumsum(rng.normal(0, 30, (int(rng.integers(1, 7)), 2)), 0) + rng.uniform(-300, 300, 2),
                   float(rng.choice([1.5, 3.0, 3.0, 4.2, 9.0]))) for _ in range(300)]
        limits += [(np.array([[0.0, 0.0], [10.0, 0.0]]), 3.5), (np.zeros((0, 2)), 2.5),
                   (np.array([[20.0, 5.0], [20.0, 5.0]]), 2.75)]
        near = roads.LIMIT_NEAR_M
        pts = [*rng.uniform(-350, 350, (400, 2)), (5.0, near), (5.0, np.nextafter(near, 9)), (5.0, -near),
               (10.0 + near, 0.0), (-near, 0.0), (-np.nextafter(near, 9), 0.0), (20.0, 5.0 + near), (5e4, 5e4)]
        boxed, hits = roads.Limits(limits), 0
        for p in pts:
            want = roads.limit_at(limits, p)
            self.assertEqual(want, roads.limit_at(boxed, p))
            self.assertEqual(roads.road_sign_at(limits, p), roads.road_sign_at(boxed, p))
            hits += want is not None
        self.assertGreater(hits, 50)
        self.assertLess(hits, len(pts) - 50)
        # (a box round several points: every limit any of them needs, in order)
        some = np.array(pts[:40])
        kept = boxed.near(*some.min(0), *some.max(0))
        for p in some:
            self.assertEqual(roads.limit_at(limits, p), roads.limit_at(kept, p))
        self.assertIsNone(roads.limit_at(roads.Limits(), (0.0, 0.0)))


if __name__ == "__main__":
    unittest.main()
