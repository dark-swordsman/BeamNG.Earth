"""BNGE_SHARED_LAYERS (a fork experiment): a finished roads layer read back as views of one mapped file is the private
copy's, bit for bit; its readers write into none of it and answer the same; a damaged file is no layer; its pages count
nothing in the cache, and such layers have a bound of their own."""
import gc
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from collections import OrderedDict
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gradesep  # noqa: E402
import mapdata  # noqa: E402
import mapgeom  # noqa: E402
import maprelease  # noqa: E402
import revisit  # noqa: E402
import roadlayercache as rc  # noqa: E402
import roads  # noqa: E402
from test_nearkept import Md, answers, town, typed  # noqa: E402
from test_roadlayercache import layer as small_layer  # noqa: E402
from test_split_kept import content  # noqa: E402

CHILD = """
import sys
sys.path[:0] = sys.argv[1:3]
import roadlayercache as rc
from test_split_kept import content
f = rc.load(sys.argv[3], "k1", lambda cell: "1 2")
import hashlib
print(hashlib.sha256(repr(content(f)).encode()).hexdigest(), f.lonlat.flags.writeable)
"""


def big_layer(n=9000):
    """small_layer's kinds of columns over n roads: its larger arrays are over MIRROR_SMALL."""
    rng = np.random.default_rng(3)
    f = small_layer()
    step = np.arange(n + 1, dtype=np.int64)
    g = mapgeom.Features("roads", np.array([f"id{i:06d}" for i in range(n)]), np.ones(n, np.uint8), step, step.copy(),
                         step * 2, rng.normal(size=(2 * n, 2)), en=rng.normal(size=(2 * n, 2)), own=rng.random(n) < 0.5)
    g.attrs["class"] = np.array(["primary", "", "service"])[np.arange(n) % 3]
    tags = np.full(n, None, object)
    tags[::7] = "1435"
    g.attrs["osm_gauge"] = tags
    g.attrs["width"] = np.where(rng.random(n) < 0.3, np.nan, rng.random(n))
    g.rules["surface"] = mapgeom.RuleTable(np.arange(n, dtype=np.int32), np.full(n, "gravel"), np.zeros(n, np.float32),
                                           np.ones(n, np.float32))
    for k in ("_rails_built", "_rail_nodes", "_road_revision"):
        g.__dict__[k] = f.__dict__[k]
    return g


class SharedLayers(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(gc.collect)
        self.d = os.path.join(tmp.name, "5.dec")
        p = mock.patch.object(mapdata, "SHARED_LAYERS", True)
        p.start()
        self.addCleanup(p.stop)

    def back(self, f, d=None):
        d = d or self.d
        self.assertGreater(rc.store(d, "k1", f, [("14/1/2", "1 2")]), 0)
        return self.load(d)

    def load(self, d=None):
        return rc.load(d or self.d, "k1", lambda cell: "1 2")

    def test_the_private_copys_bits(self):
        for make in (small_layer, big_layer):
            with self.subTest(make.__name__):
                f, d = make(), self.d.replace("5.dec", f"{1 + len(make.__name__)}.dec")
                shared = self.back(f, d)
                self.assertEqual(sorted(os.listdir(d)), ["ok", rc.RAW])
                with mock.patch.object(mapdata, "SHARED_LAYERS", False):
                    private = self.back(f, d.replace(".dec", "0.dec"))
                self.assertEqual(sorted(os.listdir(d.replace(".dec", "0.dec"))), ["ok", rc.BLOB])
                self.assertEqual(content(shared), content(private))
                self.assertEqual(content(shared), content(f))

    def test_the_large_arrays_are_mapped_read_only(self):
        f = self.back(big_layer())
        for v in (f.ids, f.lonlat, f.en, f.coord_off, f.attrs["class"], f.attrs["width"], f.rules["surface"].value):
            self.assertTrue(mapdata._of_file(v))
            with self.assertRaises(ValueError):
                v[0] = v[1]
        self.assertFalse(f.own.flags.writeable, "the small ones too")
        self.assertTrue(self.back(small_layer(), self.d.replace("5.dec", "6.dec")).own.flags.writeable, "a small file is copied")
        own, mapped = mapdata._shared_nbytes(f)
        self.assertGreater(mapped, 1_000_000)
        self.assertLess(own, 120_000)               # (the tags' column)
        self.assertLess(maprelease.held_bytes(f), 400_000)

    def test_another_process(self):
        import hashlib
        want = hashlib.sha256(repr(content(self.back(big_layer()))).encode()).hexdigest()
        here = os.path.dirname(os.path.abspath(__file__))
        out = subprocess.run([sys.executable, "-c", CHILD, os.path.dirname(rc.__file__), here, self.d],
                             capture_output=True, text=True, check=True,
                             env=dict(os.environ, BNGE_SHARED_LAYERS="1")).stdout.split()
        self.assertEqual(out, [want, "False"])

    def test_a_damaged_file_is_no_layer_and_is_written_again(self):
        path = os.path.join(self.d, rc.RAW)
        for name, at, size in (("cut", None, 100_000), ("empty", None, 0), ("flipped", 200_000, None)):
            with self.subTest(name):
                want = content(self.back(big_layer()))
                gc.collect()
                rc._checked.clear()
                with open(path, "r+b") as fh:
                    if size is None:
                        fh.seek(at)
                        b = fh.read(1)
                        fh.seek(at)
                        fh.write(bytes([b[0] ^ 1]))
                    else:
                        fh.truncate(size)
                self.assertIsNone(self.load())
                self.assertEqual(content(self.back(big_layer())), want)

    def test_a_full_disk(self):
        with mock.patch.object(mapdata._MirrorTmp, "open", side_effect=OSError(28, "No space left")):
            self.assertEqual(rc.store(self.d, "k1", big_layer(), []), 0)
        self.assertIsNone(self.load())
        self.assertFalse(os.path.exists(self.d))

    def test_each_way_reads_only_its_own(self):
        a = rc.key("c", "s", "r", "l", [1], "o")
        self.back(small_layer())
        self.assertTrue(rc.has(self.d, "k1"))
        with mock.patch.object(mapdata, "SHARED_LAYERS", False):
            self.assertNotEqual(rc.key("c", "s", "r", "l", [1], "o"), a)
            self.assertFalse(rc.has(self.d, "k1"))

    def test_the_layers_readers_answer_the_same_and_write_into_none_of_it(self):
        class Kept(Md):
            """... each layer through the shared file, every array of it mapped (MIRROR_SMALL 0)."""

            def cell(me, key, layers=(), kind="demand"):
                got = super().cell(key, layers, kind)
                f = got.layers["roads"]
                g = self.back(f, self.d.replace("5.dec", str(key).replace("/", "") + ".dec"))
                for k in ("_bnge_cell",):
                    g.__dict__[k] = f.__dict__[k]
                g.__dict__.update(_bnge_gradesep=gradesep.hook(me, key), _bnge_neighbours=gradesep.neighbours_hook(me, key))
                self.assertFalse(len(g) and g.lonlat.flags.writeable)
                got.layers["roads"] = g
                return got

        def run(md):
            roads.clear_facts_memory()
            with mock.patch.object(revisit, "CACHE_DIR", tempfile.mkdtemp()), \
                    mock.patch.object(roads, "LIDAR_GAPS_ON", False):
                return {k: typed(v) for k, v in answers(md.roads()).items()}
        self.addCleanup(roads.clear_facts_memory)
        with mock.patch.object(mapdata, "MIRROR_SMALL", 0):
            for seed in range(3):
                with self.subTest(seed=seed):
                    t = town(seed)
                    want = run(Md(t))
                    self.assertIn("'bridge'", want["one"])
                    self.assertEqual(run(Kept(t)), want)

    def test_their_own_bound(self):
        md = mapdata.MapData.__new__(mapdata.MapData)
        md._mem, md._mem_bytes, md._mem_lock = OrderedDict(), 0, threading.Lock()
        self.back(big_layer())
        with mock.patch.object(mapdata, "SHARED_LAYERS_N", 3):
            for i in range(6):
                f = self.load()
                own, f.__dict__["_bnge_mapped"] = mapdata._shared_nbytes(f)
                md._remember((str(i), "roads"), (f, None, own))
        self.assertEqual([k[0] for k in md._mem], ["3", "4", "5"])
        self.assertEqual(md._mem_bytes, 3 * own)


if __name__ == "__main__":
    unittest.main()
