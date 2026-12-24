"""keywhy.py (BNGE_KEY_WHY): the reason named for a terrain block's or a cell's plans' miss, and nothing logged, noted
or keyed with it off."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

import blockcache  # noqa: E402
import keywhy  # noqa: E402
import plancache  # noqa: E402
import revisit  # noqa: E402
from tests import test_block_key_stable as T  # noqa: E402


class KeyWhyBlockTest(T.StableKeyTest):
    """(StableKeyTest again with the diagnostic on: the same keys and hits; and:)"""

    def setUp(self):
        super().setUp()
        p = mock.patch.object(keywhy, "ON", True)
        p.start()
        self.addCleanup(p.stop)

    def lines(self, fn):
        with self.assertLogs("earthd.keywhy", "INFO") as cm:
            fn()
        return [r.getMessage() for r in cm.records]

    def test_reasons(self):
        self.start()
        self.assertEqual(self.lines(lambda: self.build("a")), ["keywhy block 0,0: MISS first time"])
        self.start()
        self.assertEqual(self.lines(lambda: self.build("b")), ["keywhy block 0,0: HIT"])
        self.start(dict(T.BUILDS, rail="r2"))
        got = self.lines(lambda: self.build("c", fault=True))
        self.assertRegex(got[0], r"^keywhy block 0,0: MISS changed: env\.pages\.rail \('\w+' -> '\w+'\)$")
        got = self.lines(lambda: self.build("d"))
        self.assertRegex(got[0], "MISS same key, last build not kept: something it read failed")
        blocks = os.path.join(self.cache, "blocks")
        T.shutil.rmtree(blocks)
        self.assertIn("MISS same key, kept before: its files are gone", self.lines(lambda: self.build("e"))[0])

    def test_names_the_per_start_values(self):
        """What it is for: with the stable key off, a restart's miss names the two values."""
        del os.environ[blockcache.KEY_STABLE]
        self.start()
        self.build("a")
        self.start()
        got = self.lines(lambda: self.build("b"))[0]
        self.assertIn("env.BNGE_GPU_OWNER (", got)
        self.assertIn("env.BNGE_PAGES_SESSION (", got)
        self.assertNotIn(os.environ["BNGE_PAGES_SESSION"], got)


class KeyWhyPlanTest(unittest.TestCase):
    CELL = (14, 4203, 6088)

    def cache(self, root, run, versions):
        pc = plancache.PlanCache(os.path.join(root, "plans", run), "w1s1", versions=versions)
        pc.persist = (root, (plancache.FRAMES, pc.signature, versions))
        return pc

    def plan(self, pc, whole=True):
        got, _mine = pc.claim(self.CELL)
        if got is None:
            self.assertTrue(pc.store(self.CELL, [], [], [], [], persist=whole))
        pc.release(self.CELL)
        return got

    def test_plans(self):
        import tempfile
        with tempfile.TemporaryDirectory() as root, mock.patch.object(keywhy, "ON", True), \
                self.assertLogs("earthd.keywhy", "INFO") as cm:
            self.assertIsNone(self.plan(self.cache(root, "1", {"lanes": "a"}), whole=False))
            self.assertIsNone(self.plan(self.cache(root, "2", {"lanes": "a"})))
            self.assertIsNotNone(self.plan(self.cache(root, "3", {"lanes": "a"})))
            self.assertIsNone(self.plan(self.cache(root, "4", {"lanes": "b"})))
        got = [r.getMessage().removeprefix("keywhy plan 14/4203/6088: ") for r in cm.records]
        self.assertEqual(got, ["MISS first time",
                               "MISS same key, last build not kept: made short of something it read, or its versions changed",
                               "HIT", "MISS changed: versions.lanes ('a' -> 'b')"])

    def test_off(self):
        import tempfile
        with tempfile.TemporaryDirectory() as root, mock.patch.object(keywhy, "ON", False), \
                self.assertNoLogs("earthd.keywhy"):
            self.plan(self.cache(root, "1", {"lanes": "a"}))
            self.assertFalse(os.path.exists(os.path.join(root, "keywhy")))


if __name__ == "__main__":
    unittest.main()
