"""memcaps' caps at the caches themselves: what they keep shrinks, what they answer stays; the held pools' admission;
the trim after a job."""
import mmap
import os
import sys
import tempfile
import threading
import unittest
from collections import OrderedDict
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import budget  # noqa: E402
import dem  # noqa: E402
import heightmap  # noqa: E402
import imagery  # noqa: E402
import memcaps  # noqa: E402
import pools  # noqa: E402
import seacarve  # noqa: E402

MB = 2 ** 20


def cap(**caps):
    return mock.patch.object(memcaps, "cap", lambda name: caps.get(name))


class CacheCapsTest(unittest.TestCase):
    def test_held_bytes(self):
        a = np.zeros(1000)
        self.assertEqual(memcaps.held_bytes([a, a[:10], (a,)], {"b": a}), 8000, "one array, its views")
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a.npy")
            np.save(p, a)
            m = np.asarray(np.load(p, mmap_mode="r"))
            self.assertIsInstance(m.base.base, mmap.mmap)
            self.assertEqual(memcaps.held_bytes(m, m[5:]), 0, "a mapped file's pages are not this process's")
            del m

    def _dem(self, n):
        d = dem.Dem.__new__(dem.Dem)
        d._lock, d._lru, d._lru_short, d.mem_tiles = threading.Lock(), OrderedDict(), {}, 256
        for i in range(n):
            with d._lock:
                d._lru_put((14, i, 0), np.zeros((512, 512), np.float32), None)
        return d

    def test_dem(self):
        self.assertEqual(len(self._dem(40)._lru), 40)
        with cap(dem=20 * MB), mock.patch.object(dem, "MIRROR_ZSTD", True):
            d = self._dem(40)
            self.assertEqual(list(d._lru)[0], (14, 20, 0), "the oldest gone")
            self.assertEqual(d.held_memory(), 20 * MB)
        with cap(dem=1), mock.patch.object(dem, "MIRROR_ZSTD", True):
            self.assertEqual(len(self._dem(40)._lru), 16)
        with cap(dem=1), mock.patch.object(dem, "MIRROR_ZSTD", False):
            self.assertEqual(len(self._dem(40)._lru), 40, "mapped tiles are not private")

    def _sea(self, whole=lambda x: True):
        with mock.patch.object(seacarve.SeaCarver, "_load",
                               lambda s, x, y: ((np.zeros(MB, np.uint8),) * 3, whole(x), False)):
            s = seacarve.SeaCarver(None)
            for x in range(10):
                s.raster(x, 5)
        return s

    def test_sea(self):
        self.assertEqual(len(self._sea()._mem), 10)
        with cap(sea=3 * MB):
            self.assertEqual([k[0] for k in self._sea()._mem], [7, 8, 9])
            s = self._sea(whole=lambda x: x > 2)
            self.assertEqual([k[0] for k in s._mem], [0, 1, 2, 9], "one without its sea floor stays")
            s.clear_memory()
            self.assertEqual([k[0] for k in s._mem], [0, 1, 2])

    def _chunks(self, n):
        c = heightmap.ChunkCache()
        z = np.zeros((heightmap.CHUNK, heightmap.CHUNK))
        for i in range(n):
            c.put((i, 0), z + i, (z.copy(), z.copy()))
        c.mark_dirty([(i, 0) for i in range(n)])
        return c

    def test_chunks(self):
        with mock.patch.object(heightmap, "_CACHES", type(heightmap._CACHES)()):
            c = self._chunks(100)
            self.assertEqual((len(c.chunks), len(c.geo)), (100, 100))
            del c
            with cap(chunks=120 * heightmap.CHUNK_BYTES):
                c = self._chunks(100)
                self.assertEqual((len(c.chunks), len(c.geo)), (100, 10), "the coordinates first")
                self.assertTrue(c.any_dirty([(0, 0)]))
            del c
            with cap(chunks=1):
                c = self._chunks(heightmap.CHUNKS_LEAST + 5)
                self.assertEqual((len(c.chunks), len(c.geo)), (heightmap.CHUNKS_LEAST, 0))

    def test_photos(self):
        im = imagery.Imagery.__new__(imagery.Imagery)
        im._lock, im._fin, im._fin_bytes, im.mem_finished = threading.RLock(), OrderedDict(), 0, 160_000_000
        f = mock.Mock(nbytes=lambda: 1_000_000)
        with mock.patch.object(imagery, "_ALL", [im, object()]):
            self.assertEqual(im._kept(512, 0.4), 512)
            with cap(photo=40 * MB):
                for i in range(20):
                    im._fin_put(i, f)
                self.assertEqual(len(im._fin), 7, "35 % of half the cap")
                self.assertEqual(im._kept(512, 0.4), int(0.4 * 20 * MB / 196608))
                self.assertEqual(im._kept(20, 0.4), 20)


class AdmitTest(unittest.TestCase):
    def test_held_pool(self):
        with mock.patch.object(memcaps, "ADMIT", True), mock.patch.object(memcaps, "_started", []), \
                mock.patch.object(budget, "ROOM_MB", 100.0), mock.patch.object(budget, "OVER_LIMIT", False):
            p = pools.RespawningPool.__new__(pools.RespawningPool)
            p.name, p.over_limit_gate, p._state, p._handed, p._handed_n = "far tile", True, pools.RUNNING, {}, 0
            self.assertTrue(p._open(0.0), "one always runs")
            p._hand(0.0)
            self.assertFalse(p._open(1.0))
            budget.ROOM_MB = 700.0
            self.assertTrue(p._open(1.0))
            p._hand(1.0)
            self.assertFalse(p._open(2.0), "two jobs' room taken since the last look")
            budget.ROOM_MB = 100.0
            self.assertTrue(p._open(1.0 + pools.GATE_SLOT_S), "a job that hangs holds nothing back")
            p._state = pools.DRAINING
            self.assertTrue(p._open(2.0))


class TrimTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform.startswith("linux"), "glibc")
    def test_after_job(self):
        self.assertFalse(budget.trim_after_job(), "off")
        with mock.patch.object(budget, "TRIM_JOB_S", 60.0), mock.patch.object(budget, "_last_trim", -1e9):
            self.assertTrue(budget.trim_after_job())
            self.assertFalse(budget.trim_after_job(), "not again so soon")


if __name__ == "__main__":
    unittest.main()
