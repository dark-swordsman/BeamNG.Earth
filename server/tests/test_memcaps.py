"""memcaps: the caps add up to the limit, are off by default, and count what they are asked to."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import memcaps  # noqa: E402

COMPACT = {"main": 1, "block": 1, "road": 2, "far": 1}
SMALL = {"main": 1, "block": 1, "road": 3, "far": 1, "late": 1}
LARGE = {"main": 1, "block": 2, "road": 3, "far": 3, "farbld": 1, "late": 1}


class MemCapsTest(unittest.TestCase):
    def setUp(self):
        for n, v in (("_caps", None), ("ON", False), ("role", "main"), ("ADMIT", False)):
            p = mock.patch.object(memcaps, n, v)
            p.start()
            self.addCleanup(p.stop)

    def test_off(self):
        self.assertTrue(all(memcaps.cap(c) is None for c in memcaps.CACHES))

    def test_tables(self):
        for r in memcaps.WORK_MB:
            self.assertEqual({"mapdata", *memcaps.SMALL_MB[r]}, set(memcaps.CACHES), r)
            self.assertIn(r, memcaps.MAP_VALUE)
            self.assertIn(r, memcaps.MAP_GOOD_MB)

    def test_plan_fits(self):
        for layout, limit in ((SMALL, 8192), (LARGE, 10240), (LARGE, 16384)):
            got, total = memcaps.plan(limit, layout)
            self.assertLessEqual(total, limit)
            for r, caps in got.items():
                self.assertGreaterEqual(caps["mapdata"], memcaps.MAP_FLOOR_MB[r] * 2 ** 20)
                self.assertLessEqual(caps["mapdata"], memcaps.MAP_WANT_MB * 2 ** 20)
                for c, mb in memcaps.SMALL_MB[r].items():
                    self.assertGreaterEqual(caps[c], mb * 2 ** 20)
                    self.assertEqual(caps[c] > 0, mb > 0)

    def test_the_room_goes_to_the_map_layers_first(self):
        got, total = memcaps.plan(8192, SMALL)
        self.assertGreater(total, 8192 - 5, "all of it used")
        self.assertGreater(got["block"]["mapdata"], got["road"]["mapdata"])
        self.assertGreater(got["road"]["mapdata"], got["main"]["mapdata"])
        self.assertEqual(got["road"]["dem"], 32 * 2 ** 20)
        got, _ = memcaps.plan(20480, LARGE)
        self.assertEqual({c["mapdata"] for c in got.values()}, {memcaps.MAP_WANT_MB * 2 ** 20})
        self.assertEqual(got["road"]["dem"], 64 * 2 ** 20)

    def test_too_many_processes_said(self):
        got, total = memcaps.plan(8192, LARGE)
        self.assertGreater(total, 8192)
        self.assertEqual(got["road"]["mapdata"], memcaps.MAP_FLOOR_MB["road"] * 2 ** 20)
        self.assertEqual(got["block"]["mapdata"], memcaps.MAP_FLOOR_MB["block"] * 2 ** 20)

    def test_publish_then_worker(self):
        import budget
        with mock.patch.object(memcaps, "ON", True), mock.patch.dict(os.environ), \
                mock.patch.object(budget, "LIMIT_MB", 8192.0):
            memcaps.publish(COMPACT, 8192.0)
            want = memcaps.plan(8192.0, COMPACT)[0]
            self.assertEqual(memcaps.cap("photo"), want["main"]["photo"])
            memcaps.set_role("road tile")
            self.assertEqual(memcaps.cap("plans"), want["road"]["plans"])
            self.assertIsNone(memcaps.cap("photo"))

    def test_by_hand(self):
        with mock.patch.dict(os.environ, {"BNGE_MEM_CAP_MB": "plans=48, dem=x,nope=3,sea=0"}):
            self.assertEqual((memcaps.cap("plans"), memcaps.cap("dem"), memcaps.cap("sea")), (48 * 2 ** 20, None, None))

    def test_by_hand_for_one_kind(self):
        with mock.patch.dict(os.environ, {"BNGE_MEM_CAP_MB": "mapdata=100,block.mapdata=192,nope.dem=3,road.x=1"}):
            self.assertEqual(memcaps.cap("mapdata"), 100 * 2 ** 20)
            memcaps.set_role("block")
            self.assertEqual((memcaps.cap("mapdata"), memcaps.cap("dem")), (192 * 2 ** 20, None))
            hand = memcaps._overrides()
        self.assertEqual(set(hand), {"mapdata", "block.mapdata"})
        got, total = memcaps.plan(8192, SMALL, {"block.mapdata": 250 * 2 ** 20})
        self.assertEqual(got["block"]["mapdata"], 250 * 2 ** 20)
        self.assertGreater(got["road"]["mapdata"], memcaps.plan(8192, SMALL)[0]["road"]["mapdata"], "the rest shared")
        self.assertLessEqual(total, 8192)

    def test_admit(self):
        with mock.patch.object(memcaps, "ADMIT", True), mock.patch.object(memcaps, "_started", []):
            self.assertTrue(memcaps.admit("far tile", 0.0, None))
            self.assertTrue(memcaps.admit("far tile", 0.0, 500.0))
            memcaps.admitted("far tile", 0.0)
            self.assertFalse(memcaps.admit("far tile", 1.0, 500.0), "the first job's room is taken")
            self.assertTrue(memcaps.admit("far tile", 1.0 + memcaps.ADMIT_FRESH_S, 500.0))

    def test_log_line(self):
        class C:
            def held(self):
                return 3 * 2 ** 20
        c = C()
        with mock.patch.object(memcaps, "LOG_S", 1.0), mock.patch.object(memcaps, "_sizes", {}), \
                mock.patch.object(memcaps, "_hits", {}), mock.patch.object(memcaps, "_misses", {}):
            memcaps.track("sea", c.held)
            memcaps.hit("sea", 4)
            memcaps.miss("sea")
            self.assertIn("sea 3/- MB, 4 hits 1 misses", memcaps.line())
            del c
            self.assertIn("sea 0/", memcaps.line())


if __name__ == "__main__":
    unittest.main()
