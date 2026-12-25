"""The main process's CPU switches (fork experiments, off by default): the same results with each of them on and off."""
import glob
import os
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import genground                    # noqa: E402
import geocode                      # noqa: E402
import geodesy                      # noqa: E402
import imagery                      # noqa: E402
import snowfield                    # noqa: E402
import test_imagery                 # noqa: E402
import vegetation as veg            # noqa: E402


def roads(rng, n, lat, lon, spread=0.004):
    """A roads layer of n random lines round (lat, lon): some of one point or none, some in two parts."""
    classes = ["residential", "motorway", "footway", "raceway", "track", "service"]
    pts, rings, parts = [], [0], [0]
    for i in range(n):
        for _ in range(2 if i % 17 == 0 else 1):
            m = int(rng.integers(0, 6)) if i % 11 == 0 else int(rng.integers(2, 9))
            at = np.array([lon, lat]) + rng.uniform(-spread, spread, 2)
            pts.append(at + np.cumsum(rng.uniform(-0.0004, 0.0004, (m, 2)), axis=0))
            rings.append(rings[-1] + m)
        parts.append(len(rings) - 1)
    return types.SimpleNamespace(
        kind=np.where(np.arange(n) % 13 == 0, 1, 2), ids=np.array([f"r{i}" for i in range(n)]),
        attrs={"class": np.array([classes[i % 6] for i in range(n)], object),
               "name": np.array([None if i % 5 == 0 else f"Street {i}" for i in range(n)], object)},
        part_off=np.array(parts), ring_off=np.arange(len(rings)), coord_off=np.array(rings), lonlat=np.concatenate(pts))


class StreetBoxesTest(unittest.TestCase):
    def test_the_same_street(self):
        rng = np.random.default_rng(3)
        lat, lon = 41.88, -87.63
        f = [roads(rng, 400, lat, lon), roads(rng, 300, lat, lon + 0.003)]
        routes = {f"r{i}": f"us:i|{i}|0.0|1.0" for i in range(0, 400, 3)}
        found = 0
        for la, lo in np.stack([rng.uniform(lat - 0.005, lat + 0.005, 150),
                                rng.uniform(lon - 0.005, lon + 0.008, 150)], 1):
            for r in (None, routes):
                with mock.patch.object(geocode, "STREET_BOXES", False):
                    want = geocode.nearest_street(f, la, lo, routes=r)
                with mock.patch.object(geocode, "STREET_BOXES", True):
                    self.assertEqual(geocode.nearest_street(f, la, lo, routes=r), want)
                found += bool(want)
        self.assertGreater(found, 50)


class HalvesTest(unittest.TestCase):
    def segs(self, f, on, **k):
        chm = types.SimpleNamespace(x0=-9755200.0, y0=5143400.0, dx=1.0, dy=1.0)
        with mock.patch.object(veg, "HALVES", on):
            return veg._road_segs(f, (1200, 1200), chm, **k)

    def same(self, a, b):
        self.assertEqual(a is None, b is None)
        if a is not None:
            for x, y in zip(a, b):
                self.assertTrue(np.array_equal(np.asarray(x), np.asarray(y)))

    def test_the_same_segments(self):
        lon, lat = veg._to4326(np.array([-9754600.0]), np.array([5142800.0]))
        f = roads(np.random.default_rng(5), 200, float(lat[0]), float(lon[0]))

        class Spec:
            def __init__(self, w, walk):
                self.width, self.walk, self.cls, self.name = w, walk, "residential", ""
        with mock.patch("roads.has_sidewalks", lambda s: s.walk > 1.0):
            for made in range(2):               # (specs made again: other objects, other widths)
                sp = [None if i % 7 == 0 else Spec(3.0 + (i * (made + 1)) % 19, (i % 4) * 0.8) for i in range(200)]
                for k in ({}, {"specs": lambda _f: sp}, {"specs": lambda _f: sp, "walks": True},
                          {"specs": lambda _f: sp, "margins": {"track": 0.5, "motorway": 9.0}}, {"clear": 0.0}):
                    want = self.segs(f, False, **k)
                    self.assertIsNotNone(want)
                    self.same(self.segs(f, True, **k), want)
                    self.same(self.segs(f, True, **k), want)
        f.attrs["class"][:] = "footway"
        f.__dict__.pop("_veg_halves")
        self.assertIsNone(self.segs(f, False))
        self.assertIsNone(self.segs(f, True))
        self.assertIsNone(self.segs(None, True))


class SnowGroundTest(unittest.TestCase):
    CELLS = [(299, 200, False), (300, 201, False), (299, 201, True), (1439, 120, False), (0, 120, True)]

    class Dem:
        calls = 0

        def sample(self, la, lo, _zoom):
            self.calls += 1
            la, lo = np.broadcast_arrays(np.asarray(la, float), np.asarray(lo, float))
            z = 900.0 + 800.0 * np.sin(la * 31.0) * np.cos(lo * 27.0)
            return np.where(z < 250.0, 0.0, z).astype(np.float32)

    def make(self, folder, on):
        with mock.patch.object(snowfield, "SNOW_GROUND", on):
            f = snowfield.SnowField(self.Dem(), None, None, folder)
            out = []
            for ci, cj, far in self.CELLS:
                c = snowfield._Cell((ci, cj), (0, 0))
                c.far = far
                out.append((f._ground(c), None if far else f._gibs_ground(c)))
            return out, f

    def same(self, a, b):
        for x, y in zip(a, b):
            for g, h in zip(x, y):
                self.assertEqual(g is None, h is None)
                for p, q in zip(g or (), h or ()):
                    self.assertTrue(np.array_equal(p, q))
                    self.assertEqual(getattr(p, "dtype", int), getattr(q, "dtype", int))

    def test_the_same_ground_fresh_kept_and_damaged(self):
        with tempfile.TemporaryDirectory() as d:
            want, f = self.make(d + "/a", False)
            got, g = self.make(d + "/b", True)
            self.same(got, want)
            self.assertEqual((f.dem.calls, g.dem.calls), (8, 5), "a near cell's elevations sampled once")
            kept, g = self.make(d + "/b", True)
            self.same(kept, want)
            self.assertEqual(g.dem.calls, 0)
            files = sorted(glob.glob(d + "/b/ground/*/*" + snowfield.GROUND_EXT))
            self.assertEqual(len(files), 8)
            for n, p in enumerate(files):       # cut short, a bit turned, empty
                b = open(p, "rb").read()
                b = b[:-3] if n % 3 == 0 else b[:200] + bytes([b[200] ^ 1]) + b[201:] if n % 3 == 1 else b""
                with open(p, "wb") as h:
                    h.write(b)
            again, g = self.make(d + "/b", True)
            self.same(again, want)
            self.assertGreater(g.dem.calls, 0)
            old, g = self.make(d + "/a", True)  # (the zips of a run without the switch are read)
            self.same(old, want)
            self.assertEqual(g.dem.calls, 0)


class ShadeGridTest(unittest.TestCase):
    def test_shade_reads_the_grid_inputs_made(self):
        """The metres kept for shade() are texel_fields' own, taken only for the same square, and dropped after it."""
        frame = geodesy.EnuFrame(41.88, -87.63)
        want = genground.texel_fields(frame, 0.5, 0.5, 64, 64, None)[0]
        seen = []
        real = genground.texel_fields

        def fields(*a):
            seen.append(a[1:5])
            return real(*a)

        def cells(mx, my, *_a):
            seen.append((mx, my))
            return [], np.zeros(mx.shape, np.uint8)

        class Kernels:
            gg_cells = staticmethod(cells)

            def __getattr__(self, name):
                return getattr(kernels, name)
        kernels, ef = genground.fast._ef, Kernels()
        rgb = np.zeros((64, 64, 3), np.uint8)

        def shade(x0):
            seen.clear()
            with mock.patch.object(genground, "texel_fields", fields), mock.patch.object(genground.fast, "_ef", ef), \
                    mock.patch.object(genground, "GRID_STRIPS", False), \
                    mock.patch.object(genground.fast, "FAST_GROUND", True):
                genground.shade(rgb, frame, x0, 0.5, 64, 64, None, None, None, None, None, None, None, [], 0, 0)
            return list(seen)
        self.addCleanup(setattr, genground._grid_tl, "got", None)
        with mock.patch.object(genground, "SHADE_GRID", True):
            genground._grid_tl.got = (frame, 0.5, 0.5, 64, 64, want["mx"], want["my"])
            got = shade(0.5)
            self.assertEqual(len(got), 1, "not made again")
            self.assertIs(got[0][0], want["mx"])
            self.assertEqual(len(shade(1.5)), 2, "another square: its own")
        with mock.patch.object(genground, "SHADE_GRID", False):
            got = shade(0.5)
            self.assertEqual(len(got), 2)
            self.assertTrue(np.array_equal(got[1][0], want["mx"]) and np.array_equal(got[1][1], want["my"]))


class PhotoFetchRawTest(test_imagery.ImageryCase):
    """The look-ahead brings the tiles to the disk without decoding them: the same requests, the same photo after."""

    @staticmethod
    def serve(name, z, x, y):
        if name == "usgs":
            return 404, b""
        if name == "s2other" and (x + y) % 3 == 0:      # (blank: the next source fills it)
            return 200, test_imagery.png(np.full((256, 256, 3), 200, np.uint8))
        rng = np.random.default_rng([z, x, y, len(name)])
        return 200, test_imagery.png(rng.integers(0, 255, (256, 256, 3), np.uint8))

    def look_ahead(self, on):
        with mock.patch.object(imagery, "FETCH_RAW", on):
            im = test_imagery.FakeNet(tempfile.mkdtemp(dir=self.tmp.name), self.serve, tone=0.0)
            f = geodesy.EnuFrame(test_imagery.LAT0, test_imagery.LON0)
            for _ in range(4):              # (each round asks for what the one before found missing or blank)
                im.prefetch(f, 0.0, 0.0, 2048.0, 128)
                end = time.monotonic() + 30.0
                while im._inflight and time.monotonic() < end:
                    time.sleep(0.005)
            ahead = sorted(set(im.requests))
            decoded = sum(1 for v in im._lru.values() if v is not None)
            rgb, used = im.render(f, 0.0, 0.0, 2048.0, 128)
            return ahead, decoded, rgb, used, sorted(set(im.requests)), im, f

    def test_the_same_requests_and_photo(self):
        a0, d0, rgb0, used0, all0, _im, _f = self.look_ahead(False)
        a1, d1, rgb1, used1, all1, im, f = self.look_ahead(True)
        self.assertEqual(a1, a0)
        self.assertEqual(all1, all0)
        self.assertTrue(np.array_equal(rgb1, rgb0))
        self.assertEqual(used1, used0)
        self.assertLess(d1, d0, "only what may be blank decoded ahead")

    def test_a_tile_gone_from_the_disk_is_asked_again(self):
        *_rest, im, f = self.look_ahead(True)
        key = min(im._raw, key=lambda k: (k[0].name, k[1:]))
        im._lru.pop(key, None)              # (the render's)
        self.assertIs(im._missing(0, key), False)
        os.remove(im._paths(*key)[0])
        self.assertIsNone(im._missing(0, key))
        self.assertNotIn(key, im._raw)

    def test_a_subclass_loads_its_own_tiles(self):
        """_load is the point subclasses override: their tiles never come from the network behind its back."""
        class Own(test_imagery.FakeNet):
            def _load(self, key):
                return imagery.as_tile(np.random.default_rng(key[1:]).integers(0, 255, (256, 256, 3), np.uint8))
        with mock.patch.object(imagery, "FETCH_RAW", True):
            im = Own(self.tmp.name, self.serve, chain=("eox2016",), tone=0.0)
            im.prefetch(geodesy.EnuFrame(test_imagery.LAT0, test_imagery.LON0), 0.0, 0.0, 2048.0, 128)
            im.pool.shutdown(wait=True)
        self.assertEqual(im.requests, [])
        self.assertTrue(im._lru and not im._raw)

    def test_a_render_waiting_on_a_look_ahead_gets_the_tile(self):
        go = threading.Event()

        def slow(*a):
            go.wait(20.0)
            return self.serve(*a)
        with mock.patch.object(imagery, "FETCH_RAW", True):
            im = test_imagery.FakeNet(self.tmp.name, slow, chain=("eox2016",), tone=0.0)
            f = geodesy.EnuFrame(test_imagery.LAT0, test_imagery.LON0)
            im.prefetch(f, 0.0, 0.0, 2048.0, 128)
            keys = list(im._inflight)
            self.assertTrue(keys)
            threading.Timer(0.2, go.set).start()
            got = im.tiles(keys)
            self.assertTrue(all(isinstance(got[k], imagery.Tile) for k in keys))


if __name__ == "__main__":
    unittest.main()
