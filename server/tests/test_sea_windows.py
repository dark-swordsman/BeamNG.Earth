"""BNGE_SEA_WINDOWS and BNGE_SEA_ONCE (fork experiments, off by default): a cell's water raster made in windows round its
lakes and rivers is the whole raster's bit for bit; a cell is built once for all processes, its steps before the sea's
floor shared, a dead builder or a damaged file only costs the build again."""
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import seacarve  # noqa: E402
import xproc  # noqa: E402

N = seacarve.CELL_PX + 2 * seacarve.PAD_PX


def bits(r):
    return None if r is None else [np.asarray(a).tobytes() for a in r[:3]] + [r[3] if len(r) > 3 else None]


class Rows:
    """Polygons in the raster's pixels by what they are: a Features for _build_cell (its rows and rasters)."""

    def __init__(self, polys):
        self.polys = polys          # [(kind, id, ring in pixels of the middle cell's raster)]
        self.ids = np.array([p[1] for p in polys])
        self.attrs = {"subtype": np.array([{"sea": "ocean", "river": "river"}.get(p[0], "lake") for p in polys])}
        self.kind = np.full(len(polys), 3)

    def parts(self, i):
        x, y = np.asarray(self.polys[i][2], np.float64).T
        n = 256.0 * (1 << seacarve.PX_ZOOM)
        lat, lon = seacarve._lonlat(np.array(x + OX), np.array(y + OY))
        assert n
        return [[np.stack([lon, lat], 1)]]


X, Y = 4203, 6090
OX, OY = X * seacarve.CELL_PX - seacarve.PAD_PX, Y * seacarve.CELL_PX - seacarve.PAD_PX


class Dem:
    """Flat water at levels by place, rough ground, some samples above the water (islands)."""

    def __init__(self, seed, sea):
        self.a, self.sea = np.random.default_rng(seed).random(4), sea

    def sample(self, lat, lon, zoom):
        mx, my = seacarve._merc(np.asarray(lat), np.asarray(lon))
        i, j = np.floor(mx - OX), np.floor(my - OY)
        base = np.floor(i / 300) + np.floor(j / 260) * (0.0 if self.sea else 1.0) + (0.0 if self.sea else 170.0)
        return base + np.where((i // 9 + j // 7) % 23 == 0, 2.5, 0.0) * (self.a[0] > 0.3)


def ring(rng, big=False):
    cx, cy = rng.uniform(-40, N + 40, 2)
    r = rng.uniform(100, 500) if big else rng.uniform(4, 60)
    a = np.sort(rng.uniform(0, 2 * np.pi, rng.integers(5, 12)))
    p = np.stack([cx + r * np.cos(a) * rng.uniform(0.6, 1), cy + r * np.sin(a)], 1)
    return np.r_[p, p[:1]]


def carver(seed, d=None, sea=True):
    rng = np.random.default_rng(seed)
    polys = [("lake", f"l{k}", ring(rng, k == 0)) for k in range(rng.integers(1, 14))]
    polys += [("lake", "l1", ring(rng))]                    # (one lake of two polygons)
    if seed % 2:
        polys += [("river", f"r{k}", ring(rng, True)) for k in range(2)]
    if sea and seed % 3 == 0:
        polys += [("sea", "s", ring(rng, True))]
    rows = Rows(polys)
    sc = seacarve.SeaCarver(mock.Mock(release="t"), d, dem=Dem(seed, sea and seed % 3 == 0))
    sc._water = lambda k: rows if k[1:] == (X, Y) else None
    sc._waters = lambda ks: [None] * len(ks)
    sc._carve_lines = lambda *a: None
    through = np.zeros((N, N), bool)
    through[:, 500:503] = seed % 4 == 1
    sc._river_line_px = lambda *a: through
    sc._bathy = lambda ox, oy, n: np.full((n, n), -9.0, np.float32)
    return sc


class Windows(unittest.TestCase):
    def test_the_same_raster(self):
        seen = [0, 0]
        for seed in range(12):
            for bathy in (False, True):
                got = []
                for on in (False, True):
                    with mock.patch.object(seacarve, "WINDOWS", on):
                        got.append(bits(carver(seed)._build(X, Y, bathy)[0]))
                self.assertEqual(got[0], got[1], (seed, bathy))
                seen[got[0] is not None] += 1
        self.assertGreater(seen[1], 15)

    def test_the_depth_bands(self):
        band = np.random.default_rng(1).uniform(0, 40, (N, N)).astype(np.float32)
        band[:300] = np.nan
        with mock.patch.object(seacarve.natural, "BATHY", True), \
                mock.patch.object(seacarve.SeaCarver, "_bands", lambda *a: band):
            for seed in (0, 1, 5):
                got = []
                for on in (False, True):
                    with mock.patch.object(seacarve, "WINDOWS", on):
                        got.append(bits(carver(seed)._build(X, Y)[0]))
                self.assertEqual(got[0], got[1])

    def test_levels_onto_the_shore(self):
        rng = np.random.default_rng(4)
        for p in (0.0, 0.002, 0.3, 1.0):
            a = np.where(rng.random((90, 130)) < p, rng.integers(-20, 20, (90, 130)) / 10, np.nan).astype(np.float32)
            q = np.pad(a, 1, constant_values=np.nan)
            nb = np.stack([q[:-2, 1:-1], q[2:, 1:-1], q[1:-1, :-2], q[1:-1, 2:]])
            fill = np.max(np.where(np.isfinite(nb), nb, -np.inf), axis=0)
            want = np.where(np.isnan(a) & np.isfinite(fill), fill, a).astype(np.float32)
            np.testing.assert_array_equal(seacarve._pad_level(a), want)
            self.assertEqual(seacarve._pad_level(a).dtype, np.float32)


CHILD = r"""
import os, sys
sys.path[:0] = [sys.argv[1], sys.argv[1] + "/tests"]
import seacarve, test_sea_windows as t, time
sc = t.carver(int(sys.argv[3]), sys.argv[2])
real, n = sc._build_cell, [0]
def build(*a):
    n[0] += 1
    time.sleep(0.4)
    if sys.argv[4] == "die":
        os._exit(3)
    return real(*a)
sc._build_cell = build
if sys.argv[4] == "nobathy":
    sc._bathy = lambda *a: None
import hashlib
r = sc._load(t.X, t.Y, sys.argv[4] != "land")[0]
print(n[0], "none" if r is None else hashlib.sha256(b"".join(seacarve.np.asarray(a).tobytes() for a in r[:3])).hexdigest())
"""


class Once(unittest.TestCase):
    SEA, INLAND = 3, 2              # (carver seeds: with the sea in it, lakes alone)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = dict(os.environ, BNGE_SEA_ONCE="1")
        self.env[xproc.RUN_ENV] = "testrun"
        for p in (mock.patch.object(seacarve, "ONCE", True), mock.patch.dict(os.environ, {xproc.RUN_ENV: "testrun"})):
            p.start()
            self.addCleanup(p.stop)

    def run_all(self, seed, modes):
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
        ps = [subprocess.Popen([sys.executable, "-c", CHILD, root, os.path.join(self.tmp.name, str(seed)), str(seed), m], env=self.env,
                               stdout=subprocess.PIPE, text=True) for m in modes]
        return [p.communicate(timeout=90)[0].split() for p in ps]

    def alone(self, seed, with_bathy):
        with mock.patch.object(seacarve, "ONCE", False), tempfile.TemporaryDirectory() as d:
            return bits(carver(seed, d)._load(X, Y, with_bathy)[0])

    def test_one_builds_for_all(self):
        for seed in (self.INLAND, self.SEA):
            got = self.run_all(seed, ["whole", "whole", "land"])
            self.assertEqual(sum(int(g[0]) for g in got), 1, seed)
            self.assertEqual(got[0][1], got[1][1])
        self.assertNotEqual(got[0][1], "none")

    def test_the_shared_steps_give_the_same_rasters(self):
        for with_bathy in (False, True):
            a, b = carver(self.SEA, self.tmp.name), carver(self.SEA, self.tmp.name)
            r, whole, _ = a._load(X, Y, False)
            self.assertFalse(whole)
            b._build_cell = None                    # (never asked: the land steps are read)
            self.assertEqual(bits(b._load(X, Y, False)[0]), bits(r))
            self.assertEqual(bits(r), self.alone(self.SEA, False))
            self.assertEqual(bits(b._load(X, Y, with_bathy)[0]), self.alone(self.SEA, with_bathy))
        self.assertEqual(bits(a._load(X, Y, True)[0]), self.alone(self.SEA, True))

    def test_a_dead_builder(self):
        for seed in (self.INLAND, self.SEA):
            self.run_all(seed, ["die"])
            got = self.run_all(seed, ["whole", "whole"])
            self.assertEqual(sum(int(g[0]) for g in got), 1)

    def test_a_damaged_file_and_a_short_build(self):
        a = carver(self.SEA, self.tmp.name)
        a._load(X, Y, False)
        path = a._land_path(a._path(X, Y))
        with open(path, "r+b") as fh:
            fh.truncate(100)
        self.assertIsNone(seacarve._read_land(path))
        b = carver(self.SEA, self.tmp.name)
        self.assertEqual(bits(b._load(X, Y, False)[0]), self.alone(self.SEA, False))
        os.remove(path)
        c = carver(self.SEA, self.tmp.name)         # (its heights read short: nothing left for the others)
        real = c._build_cell

        def short(*args):
            seacarve.revisit.fault(here=True)
            return real(*args)
        c._build_cell = short
        with seacarve.revisit.scope():
            got = c._load(X, Y, True)
        self.assertEqual((got[1], got[2]), (False, True))
        self.assertFalse(os.path.exists(path))
        self.assertEqual(bits(got[0]), self.alone(self.SEA, True))

    def test_threads(self):
        sc = carver(self.SEA, self.tmp.name)
        out = []
        ts = [threading.Thread(target=lambda f: out.append(bits((sc.raster if f else sc.land_raster)(X, Y)
                                                                if f else sc.land_raster(X, Y)[0])), args=(k % 2,))
              for k in range(6)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(60)
        self.assertEqual(len(out), 6)


if __name__ == "__main__":
    unittest.main()
