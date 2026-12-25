"""BNGE_PHOTO_LEAN and BNGE_VEG_LEAN (fork experiments): photos and the trees' push table held small, the same values."""
import os
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import fast  # noqa: E402
import photolean  # noqa: E402
import surface  # noqa: E402

EF = fast._ef


class LawnTest(unittest.TestCase):
    def test_the_same_terrain_and_masks(self):
        rng = np.random.default_rng(1)
        n = 64
        names = [f"m{i}.png" for i in range(len(surface.MATERIALS))]
        for px in (64, 100, 256):
            rgb = rng.integers(0, 256, (px, px, 3), np.uint8)
            rgb[: px // 2] = rng.integers(150, 200, (px // 2, px, 1), np.uint8) + rng.integers(0, 45, (px // 2, px, 3), np.uint8)
            idx = rng.choice([surface.LAWN, surface.SNOW, surface.DIRT, surface.LOOSE], (n, n)).astype(np.uint8)
            out = []
            for photo in (rgb, photolean.LawnPixels(rgb, n)):
                with tempfile.TemporaryDirectory() as d:
                    surface.write_ter(d, "a.ter", np.zeros((n, n), np.uint16), idx)
                    k = surface.photo_lawns(d, "a.ter", names, photo)
                    out.append((k, {f: open(os.path.join(d, f), "rb").read() for f in sorted(os.listdir(d))}))
            self.assertGreater(out[0][0], 0)
            self.assertEqual(out[0], out[1])

    def test_another_terrain_size_is_refused(self):
        with self.assertRaises(ValueError):
            photolean.LawnPixels(np.zeros((64, 64, 3), np.uint8), 32).at(64)

    def test_the_photo_is_let_go(self):
        rgb = np.zeros((64, 64, 3), np.uint8)
        self.assertIsNone(photolean.LawnPixels(rgb, 32).rgb.base)

    def test_handed_on(self):
        rgb = np.zeros((64, 64, 3), np.uint8)
        with mock.patch.object(photolean, "ON", True):
            self.assertIsInstance(photolean.lawn([rgb], 32)[0], photolean.LawnPixels)
            self.assertEqual(photolean.lawn([], 32), [])
        with mock.patch.object(photolean, "ON", False):
            self.assertIs(photolean.lawn([rgb], 32)[0], rgb)


class CanopyTest(unittest.TestCase):
    def test_whole_again(self):
        rng = np.random.default_rng(2)
        rgb = rng.integers(0, 256, (90, 90, 3), np.uint8)
        for share in (0.0, 0.2, 1.0):
            can = np.where(rng.random((90, 90, 1)) < share, 255 - rgb, rgb)
            np.testing.assert_array_equal(photolean.CanopyDiff(rgb, can).whole(rgb), can)

    def test_the_same_stand_in(self):
        rng = np.random.default_rng(3)
        n, size = 64, 128.0
        plain, lean = [], []
        for k, (aid, cx, cy) in enumerate(((1, 0.0, 0.0), (1, 96.0, -32.0), (2, 0.0, 0.0), (1, 128.0, 0.0), (1, 900.0, 0.0))):
            rgb = rng.integers(0, 256, (n, n, 3), np.uint8)
            can = None if k == 1 else np.where(rng.random((n, n, 1)) < 0.3, 255 - rgb, rgb)
            plain.append((aid, cx, cy, rgb, can))
            with mock.patch.object(photolean, "ON", True):
                lean.append((aid, cx, cy, rgb, photolean.canopy(rgb, can)))
        fill = rng.integers(0, 256, (n, n, 3), np.uint8)
        for cx, cy in ((0.0, 0.0), (32.0, 0.0), (64.0, 64.0), (500.0, 0.0)):
            with mock.patch.object(photolean, "ON", True):
                b = photolean.recent(lean, 1, cx, cy, size)
            got = [EF.BlockPhotoOverlap(r, 1, cx, cy, n, n / size) for r in (plain, b)]
            self.assertEqual(got[0].share, got[1].share)
            for u, v in zip(*(g.paste(fill) for g in got)):
                self.assertEqual(u is None, v is None)
                if u is not None:
                    np.testing.assert_array_equal(u, v)


class CanopyHeldTest(unittest.TestCase):
    def test_the_same_canopy_copy(self):
        """BNGE_COVER_LEAN (fastk COVER, 512): block_base_photo's canopy copy follows the paint as with whole copies."""
        rng = np.random.default_rng(5)
        for n, px in ((64, 64), (61, 122), (64, 40)):
            rgb = rng.integers(0, 256, (n, n, 3), np.uint8)
            for share in (0.0, 0.3, 1.0):
                can = np.where(rng.random((n, n, 1)) < share, 255 - rgb, rgb)
                got = []
                for bits in (0, 512):
                    r = np.random.default_rng(6)

                    def painter(in_place):
                        def f(a):
                            if not in_place:
                                a = a.copy()
                            m = r.random(a.shape[:2]) < 0.2
                            a[m] = r.integers(0, 256, 3)
                            return a
                        return f
                    was = EF.set_fast_kernels(bits)
                    try:
                        got.append([EF.block_base_photo(rgb.copy(), c, px, painter(False), painter(True))
                                    for c in (can.copy(), None)])
                    finally:
                        EF.set_fast_kernels(was)
                for (a, ac), (b, bc) in zip(*got):
                    np.testing.assert_array_equal(a, b)
                    self.assertEqual(ac is None, bc is None)
                    if ac is not None:
                        np.testing.assert_array_equal(ac, bc)


class RockRowsTest(unittest.TestCase):
    def test_the_same_rock(self):
        """BNGE_COVER_LEAN: the cliffs' heights three rows at a time, with and without the faster form's spans."""
        rng = np.random.default_rng(8)
        some = 0
        for case in range(60):
            px, n = int(rng.integers(2, 90)), int(rng.integers(2, 12))
            rgb = rng.integers(0, 256, (px, px, 3), np.uint8)
            u = rng.uniform(0, 1, (n, n)) * (0.0, 20.0, 60.0, 200.0)[case % 4] * (rng.random((n, n)) < (0.2, 1.0)[case % 2])
            if case % 7 == 6:
                u[rng.integers(0, n), rng.integers(0, n)] = np.nan
            size = 256.0
            area = (0.0, 0.0, size, 0.0, 0.0, size / (n - 1), 46.6, 7.9)
            for quick in (0, 4):
                got = []
                for bits in (quick, quick | 512):
                    was = EF.set_fast_kernels(bits)
                    try:
                        got.append(EF.rock(rgb, u, area))
                    finally:
                        EF.set_fast_kernels(was)
                self.assertEqual(got[0] is None, got[1] is None)
                if got[0] is not None:
                    some += 1
                    np.testing.assert_array_equal(got[0], got[1])
        self.assertGreater(some, 30)


@unittest.skipUnless(hasattr(EF, "RoadPush"), "an older kernel")
class PushTilesTest(unittest.TestCase):
    def test_the_same_moves(self):
        rng = np.random.default_rng(4)
        for case in range(80):
            h, w = (int(v) for v in rng.integers(1, 90, 2))
            whole = np.zeros((3, h, w), np.float32)
            whole[2] = np.inf
            tiles = EF.RoadPush(h, w)
            m0 = rng.random((h, w)) < 0.05
            m1 = m0.copy()
            for _ in range(3):              # (a cell's and its neighbours' roads, one after another)
                k = int(rng.integers(0, 15))
                segs = rng.uniform(-15, 100, (k, 4))
                if case % 2:                # (ties: distances of exactly the half width, or equal to two roads)
                    segs = np.round(segs * 2) / 2
                hws = np.round(rng.uniform(0, 9, k) * 2) / 2
                EF.road_corridors(m0, whole, segs, hws)
                EF.road_corridors_tiles(m1, tiles, segs, hws)
            np.testing.assert_array_equal(m0, m1)
            r, c = (v.ravel() for v in np.indices((h, w)))
            x, y = tiles.at(r, c)
            self.assertEqual(x.tobytes(), whole[0].tobytes())
            self.assertEqual(y.tobytes(), whole[1].tobytes())

    def test_off_the_grid(self):
        t = EF.RoadPush(10, 20)
        self.assertEqual(t.shape, (10, 20))
        for r, c in ((10, 0), (0, 20), (-1, 0)):
            with self.assertRaises(IndexError):
                t.at(np.array([r]), np.array([c]))
        with self.assertRaises(ValueError):
            EF.road_corridors_tiles(np.zeros((9, 20), bool), t, np.zeros((0, 4)), np.zeros(0))


if __name__ == "__main__":
    unittest.main()
