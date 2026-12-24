"""Map layers let go with the cache (maprelease.py; fork experiments BNGE_MAP_RELEASE, BNGE_MAP_COUNT_MEMOS): a layer the
map data's cache dropped is freed once the job is over, by reference counts alone; what the memos answer is the same
before and after; the lane split of a neighbour's joints alone equals the split of its whole layer; a kept layer counts
with its memos."""
import gc
import os
import random
import sys
import threading
import unittest
import weakref
from collections import OrderedDict
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from test_roads import FRAME, features  # noqa: E402
import test_lane_context_memo as lcm  # noqa: E402
import test_roadnet_lanesplit as tl  # noqa: E402
import lanesections  # noqa: E402
import mapdata  # noqa: E402
import maprelease  # noqa: E402
import roadcorners  # noqa: E402
import roads  # noqa: E402


def crossing():
    return features([np.array([[-100.0, 0.0], [0.0, 0.0], [100.0, 0.0]]),
                     np.array([[0.0, -100.0], [0.0, 0.0], [0.0, 100.0]])], ["secondary"] * 2)


def make_md():
    md = mapdata.MapData.__new__(mapdata.MapData)
    md._mem, md._mem_bytes, md._mem_lock = OrderedDict(), 0, threading.Lock()
    return md


class Base(unittest.TestCase):
    def setUp(self):
        self.p = [mock.patch.object(maprelease, "RELEASE", True), mock.patch.object(maprelease, "COUNT", True),
                  mock.patch.object(maprelease, "MAIN_AGE_S", 1e9)]      # (a worker's: swept between jobs alone)
        for p in self.p:
            p.start()
        self.clear()

    def tearDown(self):
        for p in self.p:
            p.stop()
        self.clear()

    def clear(self):
        maprelease._dropped.clear()
        roads.clear_placements()
        roadcorners.clear_memory()


class Release(Base):
    def test_dropped_layer_is_freed_between_jobs(self):
        md, gone, kept = make_md(), crossing(), crossing()
        gc.collect()
        gc.disable()                    # (reference counts alone: the server's collector may not run for minutes)
        try:
            with mock.patch.object(mapdata, "MEM_MB", 1):
                md._remember(("a", "roads"), (gone, None, 600_000))
                pl = roads.placement_context([gone])
                corners = roadcorners.source([gone], frame=FRAME)
                pl_kept, corners_kept = roads.placement_context([kept]), roadcorners.source([kept], frame=FRAME)
                md._remember(("b", "roads"), (kept, None, 600_000))
            self.assertEqual(list(md._mem), [("b", "roads")], "the fixture: the first layer went out")
            self.assertIs(roads.placement_context([gone]), pl, "within the job the memo still answers")
            ref = weakref.ref(gone)
            n = len(corners[2])
            del gone, pl, corners
            self.assertIsNotNone(ref(), "the fixture: only the memos hold it")
            maprelease.between_jobs()
            self.assertIsNone(ref(), "the dropped layer is still held")
            self.assertEqual(maprelease.alive(), [])
        finally:
            gc.enable()
        self.assertGreater(n, 0)
        self.assertIs(roads.placement_context([kept]), pl_kept, "a kept layer's entries stay")
        self.assertIs(roadcorners.source([kept], frame=FRAME)[2], corners_kept[2])

    def test_made_again_the_same(self):
        f = crossing()
        a = roadcorners.source([f], frame=FRAME)
        maprelease.note([f])
        self.assertGreater(maprelease.sweep(), 0)
        b = roadcorners.source([f], frame=FRAME)
        self.assertIsNot(a[2], b[2])
        self.assertEqual(repr(a[2]), repr(b[2]))
        self.assertIs(maprelease.alive()[0], f, "a layer held elsewhere stays noted")

    def test_off_notes_nothing(self):
        with mock.patch.object(maprelease, "RELEASE", False):
            maprelease.note([crossing()])
        self.assertEqual(maprelease._dropped, {})


class LaneContext(Base):
    def test_split_of_joints_equals_split_of_layer(self):
        rng, split, moved = random.Random(7), 0, 0
        for k in range(300):
            f, other = tl.random_layer(rng), tl.random_layer(rng)
            if k % 2:                   # (a neighbour whose sections end at f's own mouths)
                other = f
            slim = mapdata._lane_joints(other)
            self.assertIsInstance(slim, mapdata._LaneJoints)
            self.assertEqual(list(slim.__dict__), ["_lane_section_joints"])

            def jobs(ctx):
                f.__dict__.pop("_lane_section_joints", None)
                return lanesections.fast._ef.lane_split_jobs(
                    *lanesections._cols(f), f, (lambda la, lo: ctx), lanesections._joint_specs,
                    lambda i, end: tl._structure_mouth(f, i, end))
            whole = jobs(other)
            self.assertEqual(repr(jobs(slim)), repr(whole), k)
            split += whole is not None
            moved += repr(jobs(None)) != repr(whole)
        self.assertGreater(split, 50)
        self.assertGreater(moved, 0, "the neighbour's joints decide some mouths")


class LaneContextKept(lcm.Patched):
    def test_memo_keeps_joints(self):
        joints = {(1, 2): [(1.0, 0.0, 2.0, 30.0, "motorway", 0)]}
        with mock.patch.object(maprelease, "RELEASE", True), \
                mock.patch.object(lanesections, "_joint_specs", lambda f: joints):
            self.run_decode(0)
            self.run_decode(0)
        self.assertEqual(self.script.reads, 1, "the second decode is served from the memo")
        (got,) = self.kept().values()
        self.assertIsInstance(got, mapdata._LaneJoints)
        self.assertIs(got.__dict__["_lane_section_joints"], joints)


class Count(Base):
    def test_layer_counts_with_its_memos(self):
        md, a, b = make_md(), crossing(), crossing()
        with mock.patch.object(mapdata, "MEM_MB", 1):
            md._remember(("a", "roads"), (a, None, 100_000))
            md._remember(("b", "roads"), (b, None, 100_000))
            md.recount(1.0)
            self.assertEqual(md._mem_bytes, 200_000, "never under the estimate")
            b.__dict__["_xy_in"] = {1: np.zeros(30_000)}
            md.recount(1.0)
            self.assertGreater(md._mem_bytes, 340_000)
            self.assertEqual(list(md._mem), [("a", "roads"), ("b", "roads")], "the order kept")
            n = maprelease.stats["recounts"]
            md.recount(1.0)
            self.assertEqual(maprelease.stats["recounts"], n, "unchanged layers are not measured again")
            b.__dict__["_xy_in"][2] = np.zeros(120_000)
            md.recount(1.0)
        self.assertEqual(list(md._mem), [("b", "roads")], "over the cap: the least recently used went")
        self.assertEqual(md._mem_bytes, md._mem[("b", "roads")][2])
        self.assertIs(maprelease.alive()[0], a)

    def test_lean_count_pays_back_and_measures_new_layers_first(self):
        md, a, b = make_md(), crossing(), crossing()
        clock, asked = [100.0], []

        def held(f):
            asked.append(f)
            clock[0] += 0.4                         # (a long measurement: past the time saved up)
            return 200_000
        with mock.patch.object(maprelease, "LEAN", True), mock.patch.object(maprelease, "held_bytes", held), \
                mock.patch.object(mapdata.time, "perf_counter", lambda: clock[0]):
            md._remember(("a", "roads"), (a, None, 100_000))
            md.recount(0.03)
            self.assertEqual(asked, [a])
            self.assertEqual(md._mem_bytes, 200_000)
            a.__dict__["_xy_in"] = {1: np.zeros(3)}     # (a changed since, and the most recently used)
            md._remember(("b", "roads"), (b, None, 100_000))
            md._mem.move_to_end(("a", "roads"))
            md.recount(0.03)
            clock[0] += 20.0
            md.recount(0.03)
            self.assertEqual(asked, [a], "0.15 s over: nothing until it is paid off")
            clock[0] += 20.0
            md.recount(0.03)
            self.assertEqual([f is b for f in asked], [False, True], "the one never measured before the changed one")
            clock[0] += 1000.0
            md.recount(0.03)
            self.assertIs(asked[-1], a, "the changed one in its turn")
            self.assertEqual(list(md._mem), [("b", "roads"), ("a", "roads")], "the order kept")
            self.assertEqual(md._mem_bytes, 400_000)

    def test_memcaps_cap_holds_layers_slim_places_and_memos(self):
        import memcaps
        md, a, b = make_md(), crossing(), crossing()
        md._slim_bytes = 150_000
        maprelease.register(md)
        with mock.patch.object(maprelease, "COUNT", None), mock.patch.object(mapdata, "MEM_MB", 1):
            self.assertFalse(maprelease.counting(), "no cap: the estimate alone, as before")
            with mock.patch.object(memcaps, "cap", lambda name: 400_000 if name == "mapdata" else None):
                self.assertTrue(maprelease.counting())
                md._remember(("a", "roads"), (a, None, 100_000))
                md._remember(("b", "roads"), (b, None, 100_000))
                self.assertEqual((len(md._mem), md.held()), (2, 350_000))
                b.__dict__["_xy_in"] = {1: np.zeros(20_000)}
                maprelease.between_jobs()
                self.assertEqual(list(md._mem), [("b", "roads")])
                self.assertLessEqual(md.held(), 400_000)

    def test_view_counts_its_buffer_once(self):
        f, big = crossing(), np.zeros(100_000)
        base = maprelease.held_bytes(f)
        f.__dict__["_x"] = [big[:10], big[5:]]
        f.__dict__["_other"] = crossing()       # (another layer: not followed)
        self.assertTrue(800_000 <= maprelease.held_bytes(f) - base < 802_000)


if __name__ == "__main__":
    unittest.main()
