"""BNGE_PLAN_LEAVE (grading._leave): a map cell being planned for a place a teleport left is given up between two of its
roads or passes; the plan-ahead thread and the trees' jobs too. Off: nothing asks, nothing changes."""
import ast
import json
import os
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import blockworker  # noqa: E402
import grading  # noqa: E402
import pools  # noqa: E402
import revisit  # noqa: E402
import xproc  # noqa: E402


def leave_file(d, *aids):
    with open(os.path.join(d, blockworker.ABANDONED_FILE), "w") as f:
        json.dump(list(aids), f)


class LeaveTest(unittest.TestCase):
    def tearDown(self):
        xproc.set_cancel(None)
        xproc.set_leave(None)

    def test_off_nothing_is_asked(self):
        asked = []
        xproc.set_cancel(lambda: asked.append(1) or True)
        with mock.patch.object(grading, "PLAN_LEAVE", False):
            grading._leave()
        self.assertEqual(asked, [])

    def test_on_a_left_place_raises_and_is_never_kept(self):
        with mock.patch.object(grading, "PLAN_LEAVE", True):
            grading._leave()                            # (no check set: goes on)
            for put in (xproc.set_cancel, xproc.set_leave):
                put(lambda: False)
                grading._leave()
                put(lambda: True)
                with revisit.scope() as b:
                    with self.assertRaises(pools.Abandoned):
                        grading._leave()
                self.assertFalse(b.complete)
                put(None)

    def test_set_leave_reaches_planning_threads_but_no_other_wait_and_no_shielded_thread(self):
        xproc.set_leave(lambda: True)
        xproc.check_cancel()                            # (a wait or a stage of the job: goes on)
        seen = {}

        def other(shield):
            if shield:
                xproc.set_thread_cancel(lambda: False)
            seen[shield] = xproc.left()
        for shield in (False, True):
            t = threading.Thread(target=other, args=(shield,))
            t.start()
            t.join()
        self.assertEqual(seen, {False: True, True: False})

    def test_every_check_in_a_try_goes_up(self):
        """A handler round a _leave() that went on with its fallback would plan on without that pass."""
        with open(grading.__file__, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        found = 0
        for t in (n for n in ast.walk(tree) if isinstance(n, ast.Try)):
            if not any(isinstance(s, ast.Expr) and isinstance(s.value, ast.Call) and
                       getattr(s.value.func, "id", None) == "_leave" for s in t.body):
                continue
            found += 1
            for h in t.handlers:
                first = h.body[0]
                self.assertTrue(isinstance(first, ast.Expr) and getattr(first.value.func, "id", None) == "_caught",
                                f"grading.py:{h.lineno}")
        self.assertGreater(found, 15)

    def test_a_plan_given_up_midway_is_stored_nowhere_and_its_claim_let_go(self):
        log = []

        class Shared:
            def has(self, k):
                return False

            def claim(self, k):
                log.append("claim")
                return None, True

            def is_short(self, k):
                return False

            def store(self, k, *a, **kw):
                log.append("store")

            def release(self, k):
                log.append("release")

        class P(grading._Planner):
            def __init__(self):
                self.lock = threading.RLock()
                self.cells, self.failed, self.short, self.stage_short = {}, {}, set(), set()
                self.store, self.shared = types.SimpleNamespace(), Shared()
                self._dg_local = threading.local()

            def _cell_deck_patches(self, key):
                return ()

            def _stack_entry(self, key, dg):
                return None

            def _road_stage(self, key):
                xproc.set_cancel(lambda: True)          # (the teleport, while the roads are planned)
                return None, [], []

        p = P()
        with mock.patch.object(grading, "PLAN_LEAVE", True), self.assertRaises(pools.Abandoned):
            p._plan_cell((15, 1, 2))
        self.assertEqual(log, ["claim", "release"])
        self.assertEqual(p.cells, {})
        self.assertEqual(p._dg_local.stack, [])


class WarmTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.st = types.SimpleNamespace(cv=threading.Condition(), want=[("g", "a"), ("g", "b")], want_aid=1)
        for p in (mock.patch.object(blockworker, "_s", self.st), mock.patch.object(grading, "PLAN_LEAVE", True),
                  mock.patch.object(blockworker, "_OUT_DIR", [self.d.name]),
                  mock.patch.object(blockworker, "_WARM_AT", [(1, "a")])):
            p.start()
            self.addCleanup(p.stop)

    def test_left_only_when_its_place_is(self):
        self.assertFalse(blockworker._warm_left(), "no file")
        leave_file(self.d.name, 7)
        self.assertFalse(blockworker._warm_left(), "another place")
        self.assertEqual(len(blockworker._warm_wanted()), 2)

    def test_the_old_list_is_dropped(self):
        leave_file(self.d.name, 1)
        self.assertTrue(blockworker._warm_left())
        self.assertEqual(blockworker._warm_wanted(), [])

    def test_a_cell_the_new_place_wants_goes_on(self):
        leave_file(self.d.name, 1)
        self.st.want, self.st.want_aid = [("h", "a")], 2
        self.assertFalse(blockworker._warm_left())
        self.st.want = [("h", "c")]
        self.assertTrue(blockworker._warm_left())
        self.assertEqual(blockworker._warm_wanted(), [("h", "c")])

    def test_trees_job(self):
        leave_file(self.d.name, 1)

        def veg_geo(aid, *a):
            grading._leave()
            return aid
        with mock.patch.object(blockworker, "veg_geo", veg_geo):
            got = blockworker.veg_geo_many(1, 0.0, 0.0, 14, [(1, 2)], self.d.name, "v")
            self.assertIsInstance(got[0], pools.Abandoned)
            self.assertEqual(blockworker.veg_geo_many(2, 0.0, 0.0, 14, [(1, 2)], self.d.name, "v"), [2])
        self.assertFalse(xproc.left())


if __name__ == "__main__":
    unittest.main()
