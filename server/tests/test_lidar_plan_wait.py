"""BNGE_LIDAR_PLAN_WAIT (fork experiment, default off): the road plans wait for a cell's lidar before the run decides the
rule for it, and what the player sees first does not: a stand-in block asks no cell's lidar (so it decides nothing for
the run), and a block's full photo is handed to the block process once the prefetch has read the cells round it."""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import earthd  # noqa: E402
import l0roads  # noqa: E402
import mapcells  # noqa: E402
import revisit  # noqa: E402
import roads  # noqa: E402
import roadz  # noqa: E402
import surface  # noqa: E402
from test_c2a import Base, Prov, layer  # noqa: E402

CELL = mapcells.CellKey(14, 1, 2)
FAR = mapcells.CellKey(14, 9, 9)


class StandInAsksNoLidar(Base):
    """A stand-in block's flattened roads and road paint, over a layer with a deck end whose lidar is not read."""

    def build(self, wait_s):
        lay = layer()
        prov = Prov(gaps=None)
        ll = np.asarray(lay.lonlat, np.float64).reshape(-1, 2)
        cands = [(str(lay.ids[0]), np.array([ll[0], ll[0] + [1e-4, 0.0]]), 3.0)]
        roads.LIDAR_GAPS_ON = True              # (Base puts it back)
        lon0, lat0 = ll.min(0)
        lon1, lat1 = ll.max(0)
        la, lo = np.meshgrid(np.linspace(lat0, lat1, 32), np.linspace(lon0, lon1, 32), indexing="ij")
        frame = earthd.geodesy.EnuFrame(float(la.mean()), float(lo.mean()))
        real, self.placed = roads.placement_context, []
        with mock.patch.object(roadz, "PROVIDER", prov), mock.patch.object(roadz, "PLAN_WAIT_S", wait_s), \
                mock.patch.object(roads, "lidar_gap_candidates", lambda f: cands), \
                mock.patch.object(roads, "placement_context", lambda *a, **k: self.placed.append(1) or real(*a, **k)), \
                mock.patch.object(roads, "_lidar_cell", lambda cid: True), revisit.scope() as b:
            cor = l0roads.corridors(frame, [lay], None, la, lo)
            surface.paint_roads(np.full(la.shape, surface.GRASS, np.uint8), la, lo, [lay], 4.0, quick=True)
        self.assertIsNotNone(cor, "the fixture: roads in the block")
        return prov, lay, b

    def test_on_asks_nothing(self):
        prov, lay, b = self.build(30.0)
        self.assertEqual(prov.calls, 0, "a stand-in block asked for the lidar")
        self.assertEqual(self.placed, [], "the paint placed the roads: their joints ask for the lidar")
        st = lay.__dict__
        self.assertNotIn("_lidar_rule", st, "a stand-in block put the layer on the lidar rule")
        self.assertNotIn("_lidar_answers", st)
        self.assertFalse(roads._marked(st), "a stand-in block marked the shared layer short")
        self.assertEqual(b.lidar, 0)

    def test_off_asks_as_before(self):
        prov, lay, _ = self.build(0.0)
        self.assertGreater(prov.calls, 0)
        self.assertTrue(self.placed)
        self.assertTrue(lay.__dict__.get("_lidar_rule"), "the default: the stand-in's ask is the run's decision")


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = {roadz.PREFETCH_ENV: "1", roadz.SESSION_ENV: f"w{time.monotonic_ns()}"}
        for p in (mock.patch.dict(os.environ, self.env),
                  mock.patch.object(roadz, "sources_at", lambda la, lo, lidar=None: ["lidar"])):
            p.start()
            self.addCleanup(p.stop)

    def provider(self, lines):
        rz = roadz.RoadZ(self.tmp, object())
        rz.enabled = rz.lidar = True
        rz.lines = lines
        return rz


def there(k):
    return 0.0 if k == CELL else 50000.0


class AwaitPrefetch(Case):
    def test_waits_for_the_near_cells_being_read(self):
        done = []

        def lines(src, key):
            time.sleep(0.6)
            done.append(key)
            return roadz.Lines.build([], corrected=True)
        rz = self.provider(lines)
        rz.prefetch([CELL])
        took = rz.await_prefetch(there, 8000.0, time.monotonic() + 10.0)
        self.assertEqual(done, [CELL], "returned before the cell was read")
        self.assertLess(took, 5.0)

    def test_not_for_far_failed_or_no_cells(self):
        rz = self.provider(lambda src, key: None)
        end = time.monotonic() + 10.0
        self.assertLess(rz.await_prefetch(there, 8000.0, end), 0.3, "nothing asked for")
        st = rz._pf()
        with st["cv"]:
            st["queue"][FAR] = 0
            st["queue"][CELL], st["failed"][CELL] = 0, time.monotonic()     # (its next try is a minute away)
        self.assertLess(rz.await_prefetch(there, 8000.0, end), 0.3)

    def test_deadline_and_stop(self):
        rz = self.provider(lambda src, key: None)
        with rz._pf()["cv"]:
            rz._pf()["queue"][CELL] = 0         # (never read: no prefetch thread here)
        self.assertAlmostEqual(rz.await_prefetch(there, 8000.0, time.monotonic() + 0.5), 0.5, delta=0.3)
        self.assertEqual(rz.await_prefetch(there, 8000.0, time.monotonic() - 1.0) < 0.1, True, "past its deadline")
        self.assertLess(rz.await_prefetch(there, 8000.0, time.monotonic() + 10.0, lambda: True), 0.3, "left")

    def test_server_holds_a_place_once(self):
        """Server.await_lidar: off, no wait; on, at most PLAN_WAIT_S from the anchor's first photo on, in all."""
        calls = []
        prov = types.SimpleNamespace(await_prefetch=lambda where, reach, until, stop: calls.append(until) or 0.0)
        s = types.SimpleNamespace(abandoned=())
        a = types.SimpleNamespace(id=1, frame=None, teleported=True)
        moved = types.SimpleNamespace(id=2, frame=None, teleported=False)
        with mock.patch.object(roadz, "PROVIDER", prov):
            with mock.patch.object(roadz, "PLAN_WAIT_S", 0.0):
                earthd.Server.await_lidar(s, a, 0.0, 0.0, "x")
            self.assertEqual(calls, [])
            with mock.patch.object(roadz, "PLAN_WAIT_S", 30.0):
                earthd.Server.await_lidar(s, a, 0.0, 0.0, "x")
                time.sleep(0.05)
                earthd.Server.await_lidar(s, a, 0.0, 0.0, "x")
                earthd.Server.await_lidar(s, moved, 0.0, 0.0, "x")
        self.assertEqual(len(calls), 2, "a rebase while driving holds nothing")
        self.assertEqual(calls[0], calls[1], "one deadline a place, not one a photo")


class OneDecision(Case):
    """The planners' wait: a cell read in time gets its lidar's answer as the run's one decision, whoever asks."""
    GAPS = [("f1", (1.0, 2.0), (3.0, 4.0))]

    def lines(self, s):
        def read(src, key):
            time.sleep(s)
            ln = roadz.Lines.build([], corrected=True)
            ln.gaps = list(self.GAPS)
            return ln
        return read

    def test_read_in_time_or_the_rule_the_same_for_all(self):
        for wait, want in ((5.0, self.GAPS), (0.1, None)):
            with mock.patch.dict(os.environ, {roadz.SESSION_ENV: f"d{time.monotonic_ns()}"}), \
                    mock.patch.object(roadz, "PREFETCHED_WAIT_S", wait):
                first, l0 = self.provider(self.lines(0.6)), revisit.thread_lidar_faults()
                self.assertEqual(first.gap_answers([CELL])[CELL], want)
                self.assertEqual(revisit.thread_lidar_faults() > l0, want is None, "only the rule is a fault")
                # (another process's provider: the committed decision, though its own read would say otherwise)
                other = self.provider(lambda src, key: self.fail("read again after the decision"))
                self.assertEqual(other.gap_answers([CELL])[CELL], want)

    def test_processes_agree(self):
        """Two processes asking side by side for a cell one of which reads it in time and the other not: one answer."""
        code = ("import os, sys, time; sys.path.insert(0, sys.argv[1]); import roadz, mapcells\n"
                "roadz.sources_at = lambda la, lo, lidar=None: ['lidar']\n"
                "rz = roadz.RoadZ(sys.argv[2], object()); rz.enabled = rz.lidar = True\n"
                "def lines(src, key):\n"
                "    time.sleep(float(sys.argv[3])); ln = roadz.Lines.build([], corrected=True)\n"
                "    ln.gaps = [('f1', (1.0, 2.0), (3.0, 4.0))]; return ln\n"
                "rz.lines = lines\n"
                "print(rz.gap_answers([mapcells.CellKey(14, 1, 2)]))\n")
        env = {**os.environ, "BNGE_LIDAR_PLAN_WAIT": "1.5"}
        env.pop("BNGE_LIDAR_PREFETCH_WAIT", None)
        ps = [subprocess.Popen([sys.executable, "-c", code, os.path.join(HERE, ".."), self.tmp, s], env=env,
                               stdout=subprocess.PIPE, text=True) for s in ("0.2", "30")]
        out = [p.communicate(timeout=60)[0].strip() for p in ps]
        self.assertEqual([p.returncode for p in ps], [0, 0])
        self.assertTrue(out[0])
        self.assertEqual(out[0], out[1])


if __name__ == "__main__":
    unittest.main()
