"""BNGE_POINT_CELLS (pointcells): the cells, region and decks many points lie near are numpy's; BNGE_HALVES_KEPT."""
import os
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import geotiles  # noqa: E402
import groundlines  # noqa: E402
import mapcells  # noqa: E402
import pointcells  # noqa: E402


@unittest.skipUnless(pointcells.HAVE, "the module has no bnge_near_cells")
class PointCellsTest(unittest.TestCase):
    def _points(self, rng, z):
        """Points spread over a few cells, some within bits of a cell's edges."""
        la0, lo0 = float(rng.uniform(-80, 80)), float(rng.choice([rng.uniform(-180, 180), 179.999, -179.999]))
        w = 360.0 / (1 << z) * float(rng.choice([0.01, 0.8, 3.0]))
        la, lo = la0 + rng.uniform(-w, w, 60), lo0 + rng.uniform(-w, w, 60)
        cells = [mapcells.cell_of(float(a), float(((o + 180) % 360) - 180), z) for a, o in zip(la[:6], lo[:6])]
        for i, c in enumerate(cells):
            w_, s, e, n = c.bounds()
            edge = (s, n)[i % 2]
            la[10 + i] = np.nextafter(edge, edge + float(rng.choice([-1, 0, 1])))
            lo[20 + i] = np.nextafter((w_, e)[i % 2], 1e9 * float(rng.choice([-1, 1])))
        return la, lo

    def test_near_cells(self):
        rng = np.random.default_rng(1)
        for i in range(600):
            z = int(rng.choice([10, 14, 15, 16, 22]))
            la, lo = self._points(rng, z)
            pad = float(rng.choice([0.0, 1e-4, 0.004])) if z < 20 else 1e-4
            with mock.patch.object(pointcells, "ON", False):
                want = mapcells.cells_near_points(la, lo, pad, pad * 1.3, z)
            with mock.patch.object(pointcells, "ON", True):
                got = mapcells.cells_near_points(la, lo, pad, pad * 1.3, z)
            self.assertEqual(got, want, (i, z))
            self.assertEqual([type(v) for c in got for v in c], [type(v) for c in want for v in c])

    def test_one_tile(self):
        rng = np.random.default_rng(2)
        ones = 0
        for i in range(800):
            z = int(rng.choice([8, 10, 14]))
            la, lo = self._points(rng, z)
            if i % 2:
                la, lo = la[:1].repeat(9) + rng.uniform(0, 1e-3, 9), lo[:1].repeat(9)
            x, y = geotiles.tile_of(la, lo, z)
            want = (int(x[0]), int(y[0])) if (x == x[0]).all() and (y == y[0]).all() else None
            got = pointcells.one_tile(la, lo, z)
            ones += got is not None
            self.assertEqual(got, want, (i, z))
        self.assertGreater(ones, 100)
        self.assertIsNone(pointcells.one_tile(np.zeros(0), np.zeros(0), 10))

    def test_boxes_near(self):
        rng = np.random.default_rng(3)
        for i in range(600):
            c = rng.uniform(-500, 500, (30, 2))
            boxes = np.concatenate([c, c + rng.uniform(0, 80, (30, 2))], axis=1)
            r, k = 90.0, int(rng.choice([1, 2, 40]))
            e, n = rng.uniform(-500, 500, (2, k))
            e[0] = boxes[3, 2] + r                          # (just at a box's reach)
            hit = np.flatnonzero((boxes[:, 2] >= e.min() - r) & (boxes[:, 3] >= n.min() - r) & (boxes[:, 0] <= e.max() + r)
                                 & (boxes[:, 1] <= n.max() + r))
            if len(hit) and len(e) > 1:
                b = boxes[hit]
                hit = hit[((e[None, :] >= b[:, :1] - r) & (e[None, :] <= b[:, 2:3] + r) & (n[None, :] >= b[:, 1:2] - r)
                           & (n[None, :] <= b[:, 3:4] + r)).any(axis=1)]
            self.assertEqual(pointcells.boxes_near(boxes, e, n, r), hit.tolist())
        self.assertEqual(pointcells.boxes_near(np.zeros((0, 4)), np.zeros(1), np.zeros(1), 5.0), [])

    def test_halves_kept(self):
        rng = np.random.default_rng(4)
        ground = {(f"r{i}", "g"): [rng.uniform(0, 100, (int(rng.integers(1, 6)), 2)) for _ in range(2)] for i in range(40)}
        halves = {k: float(i) for i, k in enumerate(ground) if i % 5}
        with mock.patch.object(groundlines, "HALVES_KEPT", True):
            for two in (True, False, True):
                kept = groundlines.halved(ground, halves, two)
                with mock.patch.object(groundlines, "HALVES_KEPT", False):
                    want = groundlines.halved(ground, halves, two)
                self.assertTrue(all(np.array_equal(a, b) for a, b in zip(kept, want, strict=True)))
            self.assertIs(groundlines.halved(ground, halves, True)[0], groundlines.halved(ground, halves, True)[0])
            halves[("r7", "g")] = 99.0                      # (a cell read since: another copy's width)
            self.assertIn(99.0, groundlines.halved(ground, halves, True)[2])
        groundlines.drop()


if __name__ == "__main__":
    unittest.main()
