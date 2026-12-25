"""BNGE_PLAN_PATIENT: the server's own process waits for a worker's road plans instead of making them itself."""
import concurrent.futures
import os
import sys
import threading
import time
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import earthd
import pools

KEY = (14, 14551, 6452)


class PlansFrom(unittest.TestCase):
    def test_the_workers_answer(self):
        fut = concurrent.futures.Future()
        threading.Timer(0.05, fut.set_result, (True,)).start()
        self.assertTrue(earthd.plans_from(fut, lambda: False, limit=5, look=0.02))
        fut = concurrent.futures.Future()
        fut.set_result(False)
        self.assertFalse(earthd.plans_from(fut, lambda: True), "it could not: made here, as before")

    def test_made_by_another_process(self):
        fut = concurrent.futures.Future()       # (queued behind a long job)
        t0 = time.monotonic()
        self.assertTrue(earthd.plans_from(fut, lambda: time.monotonic() - t0 > 0.05, limit=5, look=0.02))
        self.assertTrue(fut.cancelled(), "the queued job is not needed any more")

    def test_a_left_place_and_the_limit(self):
        fut = concurrent.futures.Future()
        fut.set_exception(pools.Abandoned())
        with self.assertRaises(pools.Abandoned):
            earthd.plans_from(fut, lambda: False)
        with self.assertRaises(concurrent.futures.TimeoutError):
            earthd.plans_from(concurrent.futures.Future(), lambda: False, limit=0.06, look=0.02)


class PlanElsewhere(unittest.TestCase):
    def server(self, fut, has):
        a, b = types.SimpleNamespace(submit=lambda *_: fut), types.SimpleNamespace(submit=lambda *_: fut)
        return types.SimpleNamespace(block_pools=[(a, None), (b, None)], _plan_anchor=(1, 35.66, 139.7), out_dir="",
                                     plan_store=types.SimpleNamespace(shared=types.SimpleNamespace(has=has)))

    def test_on_and_off(self):
        asked = []
        s = self.server(concurrent.futures.Future(), lambda k: asked.append(k) or True)
        with (mock.patch.object(earthd, "PLAN_LOOK_S", 0.01), mock.patch.object(earthd, "PLAN_ELSEWHERE_S", 0.05),
              mock.patch.object(earthd.gradingmod, "PLAN_LEAVE", False)):
            with mock.patch.object(earthd, "PLAN_PATIENT", False), self.assertRaises(concurrent.futures.TimeoutError):
                earthd.Server.plan_elsewhere(s, KEY)
            self.assertEqual(asked, [])
            with mock.patch.object(earthd, "PLAN_PATIENT", True):
                self.assertTrue(earthd.Server.plan_elsewhere(s, KEY))
            self.assertEqual(asked, [KEY])


if __name__ == "__main__":
    unittest.main()
