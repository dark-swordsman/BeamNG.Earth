"""laneparts (BNGE_LANE_ARRAYS): the lane parts column as arrays gives every row as it was, or is not made; kept in a layer's
file and read back. genground's last block without its positions (BNGE_GRID_AGAIN): the same fields, bit for bit."""
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import genground  # noqa: E402
import geodesy  # noqa: E402
import laneparts  # noqa: E402
import mapdata  # noqa: E402
import railtags  # noqa: E402
import roadlayercache as rc  # noqa: E402
import roads  # noqa: E402
from test_roadlayercache import layer  # noqa: E402

TWO = {"lanes": "2", "highway": "secondary"}
ROWS = [None, [(0.0, 0.25, "12", TWO), (0.25, 0.5, "9007199254740993", {}), (0.5, 1.0, None, dict(TWO))], [],
        [(0.1 + 0.2, 1.0, "7", {"highway": "secondary", "lanes": "2"})], None, [(0.0, 1.0, "0", {"name": "Straße 東"})]]


def column(rows):
    return laneparts._column(rows)


@unittest.skipUnless(laneparts._Rows is not None, "the kernel has no LaneRows")
class PartsTest(unittest.TestCase):
    def test_every_row_as_it_was(self):
        p = laneparts.Parts.of(column(ROWS))
        self.assertEqual(p.tolist(), ROWS)
        self.assertEqual([p[i] for i in range(-6, 6)], ROWS + ROWS)
        self.assertEqual([[list(t[3].items()) for t in r] for r in p if r], [[list(t[3].items()) for t in r] for r in ROWS if r])
        self.assertEqual([type(x) for x in p[1][0]], [float, float, str, dict])
        self.assertIs(type(p[1][0]), tuple)
        self.assertEqual((len(p), p.shape, p.dtype, p.ndim), (6, (6,), np.dtype(object), 1))
        self.assertEqual(len(p.sets), 4)
        self.assertIs(p[1][0][3], p[1][2][3])
        with self.assertRaises(IndexError):
            p[6]
        with self.assertRaises(ValueError):
            p[0] = None

    def test_taken_and_whole_as_the_array(self):
        a = column(ROWS)
        p = laneparts.Parts.of(a)
        for k in (np.array([5, 1, 1]), np.array([], np.int64), slice(1, 4), np.arange(6) % 2 == 1):
            got = p[k]
            self.assertEqual((got.dtype, got.shape, got.tolist()), (a[k].dtype, a[k].shape, a[k].tolist()))
        self.assertEqual(np.asarray(p).tolist(), ROWS)
        self.assertEqual(laneparts.col(p).tolist(), ROWS)
        self.assertIs(laneparts.col(a), a)
        self.assertIsNone(laneparts.col(None))

    def test_another_shape_is_left(self):
        for bad in (5, "text", {}, ((0.0, 1.0, "1", {}),), [(0.0, 1.0, "1")], [[0.0, 1.0, "1", {}]], [(0, 1.0, "1", {})],
                    [(0.0, 1.0, "w1", {})], [(0.0, 1.0, "007", {})], [(0.0, 1.0, "", {})], [(0.0, 1.0, "1", None)],
                    [(0.0, 1.0, "1", {"a": 2})], [(0.0, 1.0, "1" * 19, {})], [(0.0, 1.0, "-1", {})]):
            self.assertIsNone(laneparts.Parts.of(column([None, bad])), bad)
        f = layer()                                 # (its way is "w1")
        was = f.attrs[railtags.LANE_PARTS]
        self.assertIs(laneparts.layer(f).attrs[railtags.LANE_PARTS], was)

    def test_damaged_arrays_refused(self):
        p = laneparts.Parts.of(column(ROWS))
        off, a, b, way, tag = p.held
        for held in ((off[:-1], a, b, way, tag), (off, a[1:], b, way, tag), (off, a, b, way, tag + 9), (off[::-1].copy(), a, b, way, tag),
                     (off[:0], a, b, way, tag)):
            with self.assertRaises(ValueError):
                laneparts.Parts(*held, p.sets)

    def test_the_kernels_read_the_same(self):
        got = []
        for on in (False, True):
            f = layer()
            f.attrs[railtags.LANE_PARTS] = column(ROWS[:3])
            if on:
                laneparts.layer(f)
                self.assertIsInstance(f.attrs[railtags.LANE_PARTS], laneparts.Parts)
            got.append((np.asarray(roads._lane_evidence(f)).tolist(), sorted(roads._placement_rows(f)),
                        [roads.lane_tag_parts(f, i) for i in (1, 2)]))
        self.assertEqual(got[0], got[1])

    def test_kept_and_read_back(self):
        for shared in (False, True):
            with tempfile.TemporaryDirectory() as t, mock.patch.object(mapdata, "SHARED_LAYERS", shared), \
                    mock.patch.object(mapdata, "MIRROR_SMALL", 0):
                f = layer()
                f.attrs[railtags.LANE_PARTS] = column(ROWS[:3])
                laneparts.layer(f)
                d = os.path.join(t, "5.dec")
                self.assertGreater(rc.store(d, "k", f, []), 0)
                g = rc.load(d, "k", lambda c: None)
                self.assertEqual(list(g.attrs), list(f.attrs))
                self.assertIsInstance(g.attrs[railtags.LANE_PARTS], laneparts.Parts)
                self.assertEqual(g.attrs[railtags.LANE_PARTS].tolist(), ROWS[:3])


class GridAgainTest(unittest.TestCase):
    def test_the_same_fields_along_a_drive(self):
        frame = geodesy.EnuFrame(41.9, -87.6, 180.0)

        def classes(lat, lon):
            return (np.floor(np.asarray(lat) * 3e4) + np.floor(np.asarray(lon) * 2e4)).astype(np.int64).astype(np.uint8) % 9, True
        surface = SimpleNamespace(classes=classes, _cached=lambda k, kept={}: kept.setdefault(str(k), object()))
        got = []
        for again in (False, True):
            genground._fields_last.clear()
            with mock.patch.object(genground, "GRID_AGAIN", again):
                got.append([genground.texel_fields(frame, x, y, 96.0, 96, surface)[0]
                            for x, y in ((0.0, 0.0), (32.0, 0.0), (32.5, -8.5), (0.5, 23.5), (500.0, 500.0))])
                self.assertEqual(sorted(genground._fields_last[0][5]), sorted(genground.FIELD_NAMES[4:] if again
                                                                              else genground.FIELD_NAMES))
        genground._fields_last.clear()
        for a, b in zip(*got):
            for n in genground.FIELD_NAMES:
                self.assertEqual((a[n].dtype, a[n].shape, a[n].tobytes()), (b[n].dtype, b[n].shape, b[n].tobytes()), n)

    @mock.patch.object(genground.fast, "FAST_GROUND", True)
    def test_the_same_fields_some_rows_at_a_time(self):
        """BNGE_GRID_STRIPS: strip_fields' land cover, kinds, canopy and shade()'s cells are the whole square's."""
        import mapcells
        ef = genground.fast._ef
        nz, span, half = 1 << mapcells.ZOOM, 2 * np.pi * genground.R_MERC, np.pi * genground.R_MERC
        # (the frame's origin near a corner of four data cells, so the squares read several)
        c = mapcells.cells_for_bbox(41.9, -87.6, 41.9, -87.6)[0]
        w, s, e, n = c.bounds()
        frame = geodesy.EnuFrame(n, e, 180.0)

        def classes(lat, lon):
            return (np.floor(np.asarray(lat) * 3e4) + np.floor(np.asarray(lon) * 2e4)).astype(np.int64).astype(np.uint8) % 60, True
        surface = SimpleNamespace(classes=classes, _cached=lambda k, kept={}: kept.setdefault(str(k), object()))
        mid = genground._grid_rect(frame, -1.0, 1.0, 1.0, 2, 2)
        rng = np.random.default_rng(5)
        ras = [SimpleNamespace(data=rng.integers(0, 256, (90, 70), np.uint8), x0=float(mid[2][0, 0]) + dx,
                               y0=float(mid[3][0, 0]) + dy, dx=1.7, dy=1.9, nodata=255)
               for dx, dy in ((-100.0, 90.0), (5.0, 60.0))] + [None]
        squares = [(-64.0, -64.0, 128.0, 128), (-32.0, -64.0, 128.0, 128), (-31.5, -72.5, 128.0, 128),
                   (0.5, -40.5, 128.0, 128), (900.0, 900.0, 128.0, 128), (-333.3, -210.7, 700.1, 128)]
        for rows in (16, 50, 128):
            genground._fields_last.clear()
            for x, y, size, px in squares:
                with self.subTest(rows=rows, x=x):
                    with mock.patch.object(genground, "_fields_last", []):
                        want, ok = genground.texel_fields(frame, x, y, size, px, surface)
                    with mock.patch.object(genground, "STRIP_ROWS", rows):
                        cls, base, canopy, ok2, got = genground.strip_fields(frame, x, y, size, px, surface, ras, True)
                    cells, number = ef.gg_cells(want["mx"], want["my"], half, span, nz)
                    self.assertEqual(ok, ok2)
                    for a, b in ((want["classes"], cls), (want["base"], base), (number, got[1]),
                                 (genground.canopy_grid(want["mx"], want["my"], ras), canopy)):
                        self.assertEqual((a.dtype, a.shape, a.tobytes()), (b.dtype, b.shape, b.tobytes()))
                    self.assertEqual(list(cells), list(got[0]))
                    self.assertEqual(genground._cells(want["lat"], want["lon"]),
                                     genground._edge_cells(frame, x, y + size, size / px, px))
        genground._fields_last.clear()


if __name__ == "__main__":
    unittest.main()
