"""demstore (fork experiment BNGE_SHARED_DEM): decoded elevation tiles mapped from one file by every process are the
private copies' values, bit for bit; nothing writes into them; a damaged, foreign or missing file and a full disk fall
back to the private copy; the store is bounded."""
import gc
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dem as demmod  # noqa: E402
import demstore  # noqa: E402
import memcaps  # noqa: E402
from test_dem import TerrariumFetcher  # noqa: E402

FOREVER = float("inf")
CHILD = """
import sys, hashlib
sys.path.insert(0, sys.argv[1])
import demstore
a = demstore.load(sys.argv[2], sys.argv[3], float("inf"))
print(None if a is None else hashlib.sha256(a.tobytes()).hexdigest(), a is not None and a.flags.writeable)
"""


def tile(seed=0):
    a = np.random.default_rng(seed).normal(200, 50, (512, 512)).astype(np.float32)
    a[0, :4] = [np.nan, -0.0, np.inf, np.nextafter(np.float32(1), np.float32(2))]
    return a


class Store(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(gc.collect)
        self.dir = os.path.join(tmp.name, "shared")
        for name, value in (("_checked", {}), ("_written", [None]), ("_off_until", [0.0]), ("MIN_FREE_MB", 0.0)):
            p = mock.patch.object(demstore, name, value)
            p.start()
            self.addCleanup(p.stop)

    def path(self, ident="t"):
        return os.path.join(self.dir, demstore._name(ident))

    def put(self, ident="t", seed=0, made=None):
        return demstore.publish(self.dir, ident, tile(seed), time.time() if made is None else made)

    def test_the_same_bits_read_only_and_free_of_the_cap(self):
        a = self.put()
        self.assertEqual(a.tobytes(), tile().tobytes())
        self.assertEqual((a.dtype, a.shape, a.flags.c_contiguous, a.flags.aligned), (np.float32, (512, 512), True, True))
        self.assertFalse(a.flags.writeable)
        with self.assertRaises(ValueError):
            a[0, 0] = 1.0
        self.assertEqual(memcaps.held_bytes({"t": a, "row": a[3:9]}), 0)
        self.assertEqual(memcaps.held_bytes(tile()), 1 << 20)
        self.assertEqual(os.listdir(self.dir), [os.path.basename(self.path())], "no temporary file left")

    def test_another_process_maps_it(self):
        import hashlib
        self.put()
        out = subprocess.run([sys.executable, "-c", CHILD, os.path.dirname(demstore.__file__), self.dir, "t"],
                             capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual(out, [hashlib.sha256(tile().tobytes()).hexdigest(), "False"])

    def test_the_first_published_file_stays(self):
        self.put()
        ino = os.stat(self.path()).st_ino
        self.put()
        self.assertEqual(os.stat(self.path()).st_ino, ino)

    def test_damaged_files(self):
        def cut(fh):
            fh.truncate(1000)

        def empty(fh):
            fh.truncate(0)

        def flip(fh):
            fh.seek(70000)
            fh.write(b"\x55\xaa")

        def zeros(fh):          # (a crash before the blocks were written)
            fh.write(b"\0" * demstore.SIZE)
        for hurt in (cut, empty, flip, zeros):
            with self.subTest(hurt.__name__):
                self.put()
                demstore._checked.clear()       # (another process, or this one's next start)
                with open(self.path(), "r+b") as fh:
                    hurt(fh)
                self.assertIsNone(demstore.load(self.dir, "t", FOREVER))
                self.assertFalse(os.path.exists(self.path()))
                self.assertEqual(self.put().tobytes(), tile().tobytes(), "and made again")

    def test_another_tiles_file_is_not_taken(self):
        self.put("a")
        os.rename(self.path("a"), self.path("b"))
        self.assertIsNone(demstore.load(self.dir, "b", FOREVER))

    def test_too_old_by_when_it_was_made_not_by_its_last_use(self):
        self.put(made=time.time() - 100)
        self.assertIsNone(demstore.load(self.dir, "t", 50))
        self.assertIsNotNone(demstore.load(self.dir, "t", 500))

    def test_a_full_disk(self):
        with mock.patch.object(demstore.os, "link", side_effect=OSError(28, "No space left")), \
                mock.patch.object(demstore.os, "replace", side_effect=OSError(28, "No space left")):
            self.assertIsNone(self.put())
        self.assertEqual(os.listdir(self.dir), [])
        self.assertIsNone(self.put(), "not tried again at once")
        demstore._off_until[0] = 0.0
        demstore._written[0] = None
        with mock.patch.object(demstore, "MIN_FREE_MB", 1e12):
            self.assertIsNone(self.put("u"), "or no room to spare")
        demstore._off_until[0] = 0.0
        self.assertIsNotNone(self.put())

    def test_no_links_here(self):
        with mock.patch.object(demstore.os, "link", side_effect=PermissionError(1, "not supported")):
            self.assertEqual(self.put().tobytes(), tile().tobytes())

    def test_bounded_the_least_recently_read_first_and_a_mapped_one_lives_on(self):
        held = self.put("0")
        for i in range(1, 6):
            self.put(str(i), i)
        now = time.time()
        for i in range(6):
            os.utime(self.path(str(i)), (now - 1000 + i, now - 1000 + i))
        demstore.load(self.dir, "1", FOREVER)       # (read: its time is now)
        with mock.patch.object(demstore, "STORE_MB", 4.0):
            demstore.prune(self.dir)
        left = [i for i in range(6) if os.path.exists(self.path(str(i)))]
        self.assertEqual(left, [1, 4, 5])
        self.assertEqual(held.tobytes(), tile().tobytes())


@mock.patch.object(demmod, "ENDPOINT_RELEASE", demmod.MT_RELEASE)
@unittest.skipUnless(demmod.MIRROR_ZSTD, "the packed mirror")
class InDem(unittest.TestCase):
    """The same tiles and samples with the switch on and off."""

    def setUp(self):
        for name, value in (("_checked", {}), ("_written", [None]), ("_off_until", [0.0]), ("MIN_FREE_MB", 0.0)):
            p = mock.patch.object(demstore, name, value)
            p.start()
            self.addCleanup(p.stop)

    def run_all(self, d, on, **fetcher):
        """(tile bytes, sample bytes, block maxima, stats) of a maker, then of a second Dem on the same folder."""
        out = []
        lat, lon = np.meshgrid(np.linspace(47.60, 47.62, 40), np.linspace(9.60, 9.63, 40))
        with mock.patch.object(demstore, "ON", on):
            for _ in range(2):
                dem = demmod.Dem(d, fetcher=TerrariumFetcher(**fetcher))
                keys = [(15, 17257 + i, 11474) for i in range(3)] + [(12, 2157, 1434)]
                tiles = dem.tiles(keys)
                out.append(([tiles[k].tobytes() for k in keys], dem.sample(lat, lon, 15).tobytes(),
                            dem.sample(lat, lon, 13).tobytes(), dem.block_max(15, 17257, 11474, 32).tobytes()))
                kept = dict(dem._lru)
                stats = dem.stats_snapshot()
        return out, kept, stats

    def test_the_same_with_and_without(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            off, _kept, _s = self.run_all(a, False)
            self.assertFalse(os.path.exists(os.path.join(a, demstore.SUBDIR)))
            on, kept, stats = self.run_all(b, True)
            self.assertEqual(on, off)
            self.assertEqual(on[0], on[1])
            self.assertGreater(stats["dem:shared"], 0)
            self.assertTrue(all(not t.flags.writeable for t in kept.values()), "all mapped")
            self.assertEqual(memcaps.held_bytes(kept), 0)
            # (the packed mirror of a run without the switch: read once, then mapped)
            warm, kept, stats = self.run_all(a, True)
            self.assertEqual(warm, off)
            self.assertEqual(memcaps.held_bytes(kept), 0)
            del kept
            gc.collect()

    def test_a_stand_in_is_never_shared(self):
        with tempfile.TemporaryDirectory() as d:
            _out, kept, _s = self.run_all(d, True, mapterhorn_fails=True)
            self.assertFalse(os.path.exists(os.path.join(d, demstore.SUBDIR)))
            self.assertGreater(memcaps.held_bytes(kept), 0)

    def test_the_name_holds_what_decides_the_tile(self):
        with tempfile.TemporaryDirectory() as d:
            dem = demmod.Dem(d, fetcher=TerrariumFetcher())
            seen = {dem._shared_at(dem._mirror_path((15, 1, 2)))[1]}
            seen.add(dem._shared_at(dem._mirror_path((15, 2, 1)))[1])
            for name in ("DECODED_VERSION", "MIRROR_GEN"):
                with mock.patch.object(demmod, name, 99):
                    seen.add(dem._shared_at(dem._mirror_path((15, 1, 2)))[1])
            dem.ground_filter = False
            seen.add(dem._shared_at(dem._mirror_path((15, 1, 2)))[1])
            dem.cdn_release = None if dem.cdn_release is not None else "x"
            seen.add(dem._shared_at(dem._mirror_path((15, 1, 2)))[1])
            self.assertEqual(len(seen), 6)


if __name__ == "__main__":
    unittest.main()
