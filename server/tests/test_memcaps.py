"""memcaps: the caps add up to the limit, are off by default, and count what they are asked to."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import memcaps  # noqa: E402

COMPACT = {"main": 1, "block": 1, "road": 2, "far": 1}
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
        for r, row in memcaps.SHARES.items():
            self.assertEqual(sum(row.values()), 100, r)
            self.assertEqual(set(row), set(memcaps.CACHES))
            self.assertIn(r, memcaps.WORK_MB)
            self.assertIn(r, memcaps.WEIGHT)

    def test_plan_fits(self):
        for layout, limit in ((COMPACT, 8192), (LARGE, 16384)):
            got, total = memcaps.plan(limit, layout)
            self.assertLessEqual(total, limit)
            held = sum(n * sum(got[r].values()) for r, n in layout.items()) / 2 ** 20
            self.assertGreater(held, 0.3 * limit)

    def test_too_many_processes_said(self):
        got, total = memcaps.plan(4096, LARGE)
        self.assertGreater(total, 4096)
        self.assertEqual(got["road"]["mapdata"], memcaps.FLOOR_MB["mapdata"] * 2 ** 20)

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
