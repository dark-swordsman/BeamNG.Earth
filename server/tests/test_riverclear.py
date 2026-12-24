"""BNGE_RIVER_CLEAR (a fork experiment): the rivers' distances to the nearest road's edge are RoadClearance's exactly;
a cell's segments are kept only from a whole reading, for one anchor, and bounded."""
import os
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import geodesy  # noqa: E402
import revisit  # noqa: E402
import riverclear  # noqa: E402
import riverlines  # noqa: E402
from test_roads import LAT, LON, features  # noqa: E402

FRAME = geodesy.EnuFrame(LAT, LON, 0.0)
CLASSES = ["motorway", "primary", "residential", "service", "footway", "tertiary"]


def town(seed, n=80):
    rng = np.random.default_rng(seed)
    lines = [np.cumsum(np.r_[rng.uniform(-900, 900, (1, 2)), rng.normal(0, 70, (rng.integers(1, 7), 2))], 0).tolist()
             for _ in range(n)]
    return features([[tuple(p) for p in ln] for ln in lines], [CLASSES[k] for k in rng.integers(0, len(CLASSES), n)],
                    flags=[(int(k), "is_bridge", 0.2, 0.6) for k in range(0, n, 9)])


class Same(unittest.TestCase):
    def test_segments_and_distances(self):
        rng = np.random.default_rng(7)
        for seed in range(12):
            cells = [town(seed * 3 + k) for k in range(3)] + [None, features([], [])]
            old = riverlines.RoadClearance.from_features(FRAME, cells)
            new = riverclear.Clearance(np.concatenate([riverclear.cell_segs(FRAME, f) for f in cells]))
            np.testing.assert_array_equal(old.segs, new.segs)
            self.assertEqual({k: v for k, v in old.grid.items()},
                             {k: new.who[a:b].tolist() for k, (a, b) in new.at.items()})
            pts = np.r_[rng.uniform(-1400, 1400, (300, 2)), new.segs[:40, :2], np.round(new.segs[:40, 2:4] / 64) * 64]
            for search in (60.0, 10.0, 130.0):
                a, b = old(pts, search), new(pts, search)
                self.assertEqual(a.tobytes(), b.tobytes())
            self.assertTrue(np.isfinite(a).any() and np.isinf(old(pts, 1.0)).any())

    def test_no_roads(self):
        c = riverclear.Cells(1).clearance(FRAME, (), lambda key: self.fail("nothing to read"))
        self.assertTrue(np.isinf(c(np.zeros((3, 2)))).all())
        self.assertEqual(c(np.zeros((0, 2))).shape, (0,))


class Kept(unittest.TestCase):
    def test_each_cell_read_once(self):
        layers = {k: town(k) for k in range(5)}
        reads = []

        def read(k):
            reads.append(k)
            return layers[k]
        cells = riverclear.Cells(1)
        for keys in ((0, 1), (0, 1, 2), (1, 2, 3, 4), (0, 4)):
            got = cells.clearance(FRAME, keys, read)
            old = riverlines.RoadClearance.from_features(FRAME, [layers[k] for k in keys])
            np.testing.assert_array_equal(old.segs, got.segs)
        self.assertEqual(sorted(reads), [0, 1, 2, 3, 4])

    def test_a_short_reading_is_used_and_not_kept(self):
        cells = riverclear.Cells(1)
        full, part = town(1), town(1, 40)

        def short(k):
            revisit.fault(here=True)
            return part
        self.assertEqual(len(cells.clearance(FRAME, (0,), short).segs), len(riverclear.cell_segs(FRAME, part)))
        stand_in = town(1, 40)
        stand_in.__dict__["_bnge_fallback"] = 1.0
        cells.clearance(FRAME, (0,), lambda k: stand_in)
        self.assertEqual(cells.segs, {})
        got = cells.clearance(FRAME, (0,), lambda k: full)
        np.testing.assert_array_equal(got.segs, riverclear.cell_segs(FRAME, full))
        cells.clearance(FRAME, (0,), lambda k: self.fail("kept"))

    def test_bounded(self):
        cells, f = riverclear.Cells(1), town(2, 5)
        with mock.patch.object(riverclear, "KEPT_CELLS", 6):
            for k in range(20):
                cells.clearance(FRAME, (k, k + 1), lambda key: f)
            self.assertLessEqual(len(cells.segs), 6)
            self.assertIn(20, cells.segs)


if __name__ == "__main__":
    unittest.main()
