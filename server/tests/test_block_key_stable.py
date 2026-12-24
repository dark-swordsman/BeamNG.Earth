"""BNGE_BLOCK_KEY_STABLE (blockcache.py): the terrain blocks' key without the two values new at every server start.
The same inputs in two starts give the same key and a whole block back; another build of a dataset, one decided during
a build, or a session folder that cannot say what it holds do not; off, every key is as before."""
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

import blockcache  # noqa: E402
import fast  # noqa: E402
import geodesy  # noqa: E402
import heightmap  # noqa: E402
import pagesdata  # noqa: E402
from tests.test_blockcache import _Built, _files  # noqa: E402

BUILDS = {"rail": "r1", "signs": "s1", "regional": "g1", "fra": None}


def _body(built):
    return None if built is None else '{"built": "%s"}' % built


@unittest.skipUnless(getattr(fast._ef, "VERSION", 0) >= blockcache.NATIVE, "earthfast 269")
class StableKeyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bnge_stable_")
        self.cache = os.path.join(self.tmp, "cache")
        os.makedirs(self.cache)
        self.frame = geodesy.EnuFrame(39.28, -76.59)
        self.q = 1 / 512
        clean = {k: v for k, v in os.environ.items() if not k.startswith("BNGE_")}
        self.env = mock.patch.dict(os.environ, dict(clean, BNGE_BLOCK_KEY_STABLE="1"), clear=True)
        self.env.start()
        self.starts = 0

    def tearDown(self):
        self.env.stop()
        pagesdata.session_reset()
        pagesdata._OWNER[:] = []
        shutil.rmtree(self.tmp, ignore_errors=True)

    def start(self, builds=BUILDS):
        """A server start: another pid, another session folder, each dataset decided."""
        self.starts += 1
        pagesdata.session_reset()
        os.environ["BNGE_GPU_OWNER"] = str(1000 + self.starts)
        d = pagesdata.start_session(self.cache)
        for name, built in builds.items():
            self.decide(name, built)
        return d

    def decide(self, name, built):
        pagesdata.session_put(self.cache, f"{name}|https://data.test/{name}", _body(built))

    def build(self, name, cx=0.0, **kw):
        d = os.path.join(self.tmp, name)
        os.makedirs(d, exist_ok=True)
        return _Built(self, self.cache, heightmap.ChunkCache(), cx, 0.0, d, **kw), d

    def begin(self):
        return blockcache.begin(self.cache, self.frame, 16, 0.0, 0.0, heightmap.SIZE, self.q, ("test",), None, None,
                                heightmap.ChunkCache())

    def test_same_inputs_two_starts(self):
        self.start()
        a, da = self.build("a", holes=True)
        self.assertIsNone(a.hit)
        self.assertTrue(a.kept)
        self.start()
        b, db = self.build("b", holes=True)
        self.assertEqual((a.bc.block_key, a.bc.chunk_keys, a.bc._latest_path()),
                         (b.bc.block_key, b.bc.chunk_keys, b.bc._latest_path()))
        self.assertIsNotNone(b.hit)
        self.assertEqual(b.calls, 0)
        self.assertEqual(_files(da, a.info, 0, 0), _files(db, b.info, 0, 0))

    def test_off_is_as_before(self):
        """Off, a start's blocks are its own (what the switch is for), and never those of the switch on."""
        self.start()
        on = self.begin()
        del os.environ[blockcache.KEY_STABLE]
        off1 = self.begin()
        self.assertEqual(blockcache.env_key(), tuple(sorted(
            (k, os.environ[k]) for k in ("BNGE_GPU_OWNER", "BNGE_PAGES_SESSION"))))
        self.start()
        off2 = self.begin()
        keys = [b.block_key for b in (on, off1, off2)]
        notes = [b._latest_path() for b in (on, off1, off2)]
        self.assertEqual(len(set(keys)), 3)
        self.assertEqual(len(set(notes)), 3)

    def test_another_build_is_another_key(self):
        """Each dataset's other build, or none, or one more dataset: another key; the place's note stays."""
        self.start()
        a = self.begin()
        for other in (dict(BUILDS, rail="r2"), dict(BUILDS, signs=None), dict(BUILDS, fra="f1"),
                      dict(BUILDS, somethingnew="n1")):
            with self.subTest(other=other):
                self.start(other)
                b = self.begin()
                self.assertNotEqual(a.block_key, b.block_key)
                self.assertFalse(set(a.chunk_keys.values()) & set(b.chunk_keys.values()))
                self.assertEqual(a._latest_path(), b._latest_path())

    def test_unread_datasets_leave_the_key(self):
        """The datasets no block reads, decided late in one run and early in the next."""
        self.start()
        a = self.begin()
        for name in list(blockcache.PAGES_UNREAD) + ["lod2", "lod2-ch", "nycmassing/3"]:
            self.decide(name, "x1")
        self.assertEqual(a.block_key, self.begin().block_key)
        self.decide("lod2x", "x1")
        self.assertNotEqual(a.block_key, self.begin().block_key)

    def test_decided_during_a_build_is_not_kept(self):
        self.start()
        real = heightmap.generate

        def late(*a, **k):
            self.decide("somethingnew", "n1")
            return real(*a, **k)
        with mock.patch.object(heightmap, "generate", late):
            a, _ = self.build("a")
        self.assertFalse(a.kept)
        self.assertIsNone(self.build("b")[0].hit)

    def test_verify(self):
        """BNGE_BLOCK_VERIFY: the kept block is built again; the same is said to be, another ground is not."""
        self.start()
        self.build("a", holes=True)
        with mock.patch.object(blockcache, "VERIFY", True), self.assertLogs("earthd.blockcache", "INFO") as cm:
            self.start()
            b, _ = self.build("b", holes=True)
            self.assertIsNone(b.hit)
            self.assertGreater(b.calls, 0)
            self.build("c", cx=128.0)       # (7/8 of its chunks kept)
            import tests.test_blockcache as B
            real = B.elev
            with mock.patch.object(B, "elev", lambda la, lo: real(la, lo) + 1e-6):
                self.build("d")
        got = [r.getMessage() for r in cm.records if "blockverify" in r.getMessage()]
        self.assertEqual(got[:2], ["blockverify 0,0: identical (whole block kept, 64 of 64 chunks built were kept)",
                                   "blockverify 128,0: identical (chunks alone, 56 of 64 chunks built were kept)"])
        self.assertRegex(got[2], r"^blockverify 0,0: DIFFERENT: chunk .* up to 1\.?0*\d*e-06 m")

    def test_a_folder_that_cannot_say_keys_by_its_path(self):
        d = self.start()
        raw = (("pages", d),)
        self.assertNotIn(raw[0], blockcache.env_key())
        path = pagesdata._entry(d, "rail|https://data.test/rail")
        os.remove(path)             # (a decision this process alone knows)
        self.assertIn(raw[0], blockcache.env_key())
        with open(path, "w") as f:
            f.write("{")            # (one being written)
        pagesdata._BUILDS.clear()
        self.assertIn(raw[0], blockcache.env_key())
        shutil.rmtree(d)
        self.assertIn(raw[0], blockcache.env_key())
        self.start()
        with mock.patch.dict(os.environ, {"BNE_REGIONAL_DIR": self.tmp}):
            self.assertIn(("pages", os.environ["BNGE_PAGES_SESSION"]), blockcache.env_key())


class UnreadDatasetsTest(unittest.TestCase):
    """What PAGES_UNREAD rests on: a new reader of one of those modules fails here until someone has looked whether a
    terrain block reaches it."""
    READERS = {"winterpacks": {"earthd", "nbiskew", "powerplants", "snowcover"},
               "powerplants": {"buildings", "earthd", "mapdata"},
               "snowpack": {"roadstate", "snowfield", "snow"},
               "roadstate": {"earthd", "snow", "snowfield", "snowroad"},
               "lod2roofs": {"mapdata"},
               "nycmassing": {"buildings", "nycshards"},
               "nyctanks": {"blockworker", "nycshards"},
               "nbiskew": {"mapdata", "roadshape"}}

    def test_readers(self):
        got = {m: set() for m in self.READERS}
        for p in HERE.glob("*.py"):
            text = p.read_text(encoding="utf-8")
            for m in got:
                if p.stem != m and re.search(rf"^[ \t]*(?:from {m} import|import (?:[\w, ]+, *)?{m}\b)", text, re.M):
                    got[m].add(p.stem)
        self.assertEqual({m: sorted(v - self.READERS[m]) for m, v in got.items() if v - self.READERS[m]}, {})

    def test_gpu_kernels_are_the_textures(self):
        """BNGE_GPU_OWNER is left out as long as the GPU does textures and photo seams only."""
        kinds = set()
        for p in HERE.glob("*.py"):
            kinds |= set(re.findall(r"gpu_now\(\"(\w+)\"", p.read_text(encoding="utf-8")))
        self.assertEqual(kinds, {"bc7", "seam"})
        src = HERE.parent / "native" / "earthfast" / "src"
        users = {p.name for p in src.glob("*.rs") if "gpu::get()" in p.read_text(encoding="utf-8")}
        self.assertEqual(users, {"fartex.rs", "lib.rs"})


if __name__ == "__main__":
    unittest.main()
