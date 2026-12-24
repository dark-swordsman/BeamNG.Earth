"""BNGE_SKIN_STATE_HOLD (a fork experiment, off by default): a road tile whose skin is short of its road state alone is
due again when that state changes, at once, and not before; short of anything else, inside a swap or once dropped, the
usual retries. Synthetic results into GeoTracker._built on a controlled clock (test_short_climb408's)."""
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import earthd  # noqa: E402
import roads  # noqa: E402
import test_short_climb408 as sc  # noqa: E402

SNOW = {"q": 2, "rs": [1, 2], "banks": [2]}


class State:
    def __init__(self):
        self.parts = (None, None, False)

    def skin_parts(self, gx, gy):
        return self.parts


class Hold(sc.Base):
    def setUp(self):
        super().setUp()
        self.state = State()
        self.conn = sc.Conn()
        self.conn.s = SimpleNamespace(roadstate=self.state)
        p = mock.patch.object(roads, "STATE_HOLD", True)
        p.start()
        self.addCleanup(p.stop)

    def short(self, tr, waits=True, **kw):
        res = sc.result(skin_short=True, **kw)
        if waits:
            res["road_state"] = (None, None, False)
        self.deliver(tr, res, conn=self.conn, on=False)
        return tr.retry[self.key]

    def look(self, tr, s):
        """s seconds of poses, one every 0.25 s: when the tile was first due, or None."""
        for _ in range(int(s * 4)):
            self.clock.t += 0.25
            tr._state_hold(self.conn, self.clock.t) if tr.__dict__.get("state_wait") else None
            if tr.retry.get(self.key, 0.0) <= self.clock.t:
                return self.clock.t
        return None

    def test_held_while_the_state_is_the_same_then_due_at_once(self):
        tr = sc.tracker()
        self.short(tr)
        self.assertIsNone(self.look(tr, 600))
        self.assertIn(self.key, tr.sent)
        for parts in ((None, None, True), (SNOW, None, False)):
            t = self.clock.t
            self.state.parts = parts
            self.assertLessEqual(self.look(tr, 10) - t, roads.STATE_LOOK_S + 0.25)
            self.assertEqual(tr.state_wait, {})
            self.state.parts = (None, None, False)
            self.short(tr)
            self.assertIsNone(self.look(tr, 60))

    def test_short_of_more_keeps_its_retries(self):
        for kw in ({"waits": False}, {"content_short": True}, {"exact_short": True}):
            tr = sc.tracker()
            due = self.short(tr, **kw)
            self.assertFalse(tr.state_wait)
            self.assertAlmostEqual(self.look(tr, 60), due, delta=0.25)

    def test_a_swap_a_drop_a_new_deadline(self):
        tr = sc.tracker()
        self.short(tr)
        self.look(tr, 60)
        tr.swap = "t"
        self.assertIsNotNone(self.look(tr, 10))         # (rebuilt inside a swap as ever)
        tr = sc.tracker()
        self.short(tr)
        tr._drop_tile(self.conn, 1, self.key)
        self.assertIsNotNone(self.look(tr, 1))
        self.assertFalse(tr.state_wait)
        tr = sc.tracker()
        self.short(tr)
        tr.retry[self.key] = self.clock.t + 7           # (a failure's cooldown)
        self.assertAlmostEqual(self.look(tr, 20), tr.retry[self.key], delta=0.25)

    def test_a_whole_skin_ends_it(self):
        tr = sc.tracker()
        self.short(tr)
        self.deliver(tr, sc.result(content=False), content=False, conn=self.conn, on=False)
        self.assertFalse(tr.state_wait)
        self.assertIn(self.key, tr.skins)

    def test_off_is_as_before(self):
        with mock.patch.object(roads, "STATE_HOLD", False):
            tr = sc.tracker()
            due = self.short(tr)
            self.assertNotIn("state_wait", tr.__dict__)
            self.assertAlmostEqual(self.look(tr, 10), due, delta=0.25)

    def test_what_the_server_says_it_was_made_with(self):
        # (wear_arg's snow and display_snow are skin_parts' part and shown: the hold compares the two)
        for parts in ((None, None, False), (SNOW, None, False), (SNOW, SNOW, False)):
            self.state.parts = parts
            s = SimpleNamespace(roadstate=self.state, imagery=None, road_wear="full")
            with mock.patch.object(earthd.Server, "wear_tier", lambda s: 2):
                w = earthd.Server.wear_arg(s, (1, 2), local_skin=True, delivery=True)
            self.assertIs(w["road_state_complete"], False)
            self.assertEqual((w.get("snow"), w.get("display_snow"), False), parts)


if __name__ == "__main__":
    unittest.main()
