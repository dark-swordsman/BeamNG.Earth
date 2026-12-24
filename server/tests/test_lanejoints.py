"""BNGE_LANE_JOINTS, BNGE_ROADS_ONCE and BNGE_LANE_ROWS (fork experiments): a cell's lane joints come back from the run's
folder as they were made and only under their key; a roads layer not kept yet is made by one process, also when that
process dies or keeps nothing; the lane geometry's rows are the same made from the lane-tagged motorways alone."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lanejoints  # noqa: E402
import lanesections  # noqa: E402
import mapdata  # noqa: E402
import osmtags  # noqa: E402
import roadlayercache as rc  # noqa: E402
import xproc  # noqa: E402
import test_lane_context_memo as lcm  # noqa: E402
from test_roadlayercache import layer  # noqa: E402

JOINTS = {(5.1, 47.123456): [((0.6, -0.8), 1.75, True, "motorway", ("left", None)), ((1.0, 0.0), 0.1 + 0.2, False, "", ())],
          (-0.0, 1e-300): []}


class Files(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.p = lanejoints.path(self.dir, "14/1/2")

    def test_back_as_made_under_its_key_alone(self):
        self.assertTrue(lanejoints.put(self.p, "k", JOINTS))
        got = lanejoints.get(self.p, "k")
        self.assertEqual(repr(got), repr(JOINTS))
        self.assertIsNone(lanejoints.get(self.p, "k2"))
        self.assertTrue(lanejoints.put(self.p, "k", {}))
        self.assertEqual(lanejoints.get(self.p, "k"), {})

    def test_damaged_or_unwritable_is_none(self):
        lanejoints.put(self.p, "k", JOINTS)
        with open(self.p, "r+b") as fh:
            fh.truncate(40)
        self.assertIsNone(lanejoints.get(self.p, "k"))
        self.assertFalse(lanejoints.put(self.p, "k", {(1.0, 2.0): object()}))
        self.assertFalse(lanejoints.put(os.path.join(self.dir, "no", "x.json"), "k", JOINTS))
        self.assertEqual([n for n in os.listdir(self.dir) if n.endswith(".tmp")], [])

    def test_every_input_is_in_the_key(self):
        base = ["code", "stamp", "lanes", "osm", ["roads", True, True]]
        keys = {lanejoints.key(*base)}
        for i in range(5):
            other = list(base)
            other[i] = "changed"
            keys.add(lanejoints.key(*other))
        self.assertEqual(len(keys), 6)


class Neighbours(unittest.TestCase):
    """Two MapData (two processes) over one cache folder, mapdata's own _lane_sections."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.stamp = "10 20"
        self.seen = []
        self.made = 0

        def split(f, frame, context):
            self.seen.append(repr(lanesections._joint_specs(context(0, 0))))
            return f

        def specs(f):
            got = f.__dict__.get("_lane_section_joints")
            if got is None:
                self.made += 1
                got = f.__dict__["_lane_section_joints"] = JOINTS
            return got
        for p in (mock.patch.object(mapdata, "LANE_JOINTS", True), mock.patch.object(lanesections, "split", split),
                  mock.patch.object(lanesections, "_joint_specs", specs),
                  mock.patch.object(mapdata.mapcells, "cell_of", lambda la, lo: lcm.owner_of(0)),
                  mock.patch.object(mapdata.mapgeom.Features, "from_arrays",
                                    staticmethod(lambda layer, ar, src: lcm.Stub(3, src))),
                  mock.patch.dict(os.environ, {xproc.RUN_ENV: "testrun"})):
            p.start()
            self.addCleanup(p.stop)

    def md(self, read=True):
        s = lcm.Script()
        md = lcm.make_md(s)
        md.cache_dir = self.dir
        md._dec_stamp = lambda layer, cell: self.stamp
        md._tags_read = lambda name, key: read

        def lanes(owner, layer, f, built):
            md.lane_tags.join(f, owner)
            f.__dict__["_lanes_built"] = built
        md._lanes = lanes
        return md, s

    def test_the_second_process_reads_no_neighbour(self):
        a, sa = self.md()
        b, sb = self.md(read=False)
        ca = lcm.decode(a, sa)
        cb = lcm.decode(b, sb)
        self.assertEqual((sa.reads, sb.reads), (1, 0))
        self.assertEqual(ca[:2], cb[:2])
        self.assertEqual(self.seen[0], self.seen[1])
        # (kept on disk though this process read no lane tags of the neighbour: they were read by the one that left them)
        self.assertIn((str(lcm.owner_of(0)), "roads", "lt1", "osm1"), b.__dict__["_joints_had"])

    def test_a_changed_input_is_not_served(self):
        a, sa = self.md()
        lcm.decode(a, sa)
        for change in ("stamp", "osm", "lanes", "code"):
            b, sb = self.md()
            with mock.patch.object(mapdata.revisit, "code_key", (lambda: "other") if change == "code"
                                   else mapdata.revisit.code_key):
                if change == "stamp":
                    self.stamp = "11 20"
                elif change == "osm":
                    b.osm_tags_build = lambda: "osm2"
                elif change == "lanes":
                    b.lane_tags.version = lambda: "lt2"
                lcm.decode(b, sb)
            self.assertEqual(sb.reads, 1, change)
            self.stamp = "10 20"
            lcm.decode(*self.md())          # (the first key's file there again)

    def test_a_short_reading_leaves_nothing(self):
        for mode in lcm.Script.MODES:
            a, sa = self.md()
            if mode in ("short_mark", "fallback_mark"):
                continue
            lcm.decode(a, sa, mode)
            b, sb = self.md()
            with mock.patch.object(b, "_joints_put", lambda *a: None):
                lcm.decode(b, sb)
            self.assertEqual(sb.reads, 1, mode)
        a, sa = self.md(read=False)         # (its lane tag shard passed over)
        lcm.decode(a, sa)
        b, sb = self.md()
        lcm.decode(b, sb)
        self.assertEqual(sb.reads, 1)

    def test_a_file_changed_while_read_leaves_nothing(self):
        a, sa = self.md()
        sa.hold = lambda: setattr(self, "stamp", "99 99")
        lcm.decode(a, sa)
        self.assertEqual(os.listdir(lanejoints.folder(self.dir)), [])


CHILD = r"""
import sys, os, time
sys.path[:0] = [sys.argv[1], sys.argv[1] + "/tests"]
import mapdata, roadlayercache as rc, mapcells
from test_roadlayercache import layer
d, mode = sys.argv[2:4]
md = mapdata.MapData.__new__(mapdata.MapData)
md.path = lambda key, layer: os.path.join(d, "5.npz")
md._dec_dir = lambda key, layer: os.path.join(d, "5.dec")
md._dec_stamp = lambda layer, cell: None
key = mapcells.CellKey(14, 1, 2)
f, lock = md._dec_claim(key, "roads", "k", "demand")
if f is None:
    print("made" if lock else "alone", flush=True)
    if mode == "die":
        os._exit(1)
    time.sleep(0.5)
    if mode == "keep":
        rc.store_later(os.path.join(d, "5.dec"), "k", layer(), [])
    if lock:
        md._dec_release(key, "roads", "k", lock)
    rc.flush(10)
    time.sleep(0.1)
else:
    print("read", len(f), flush=True)
"""


class Once(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)

    def children(self, modes):
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
        ps = [subprocess.Popen([sys.executable, "-c", CHILD, root, self.dir, m], stdout=subprocess.PIPE, text=True)
              for m in modes]
        out = [p.communicate(timeout=60)[0].split() for p in ps]
        self.assertEqual([n for n in os.listdir(self.dir) if n.endswith(".lock")], [])
        return out

    def test_one_makes_the_others_read(self):
        got = self.children(["keep"] * 3)
        self.assertEqual(sorted(g[0] for g in got), ["made", "read", "read"])

    def test_a_dead_maker_and_one_that_keeps_nothing(self):
        # (each that finds the maker gone, or nothing kept, makes the layer itself; nobody is left waiting)
        t0 = time.monotonic()
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
        subprocess.run([sys.executable, "-c", CHILD, root, self.dir, "die"], stdout=subprocess.DEVNULL, timeout=60)
        self.assertEqual(len([n for n in os.listdir(self.dir) if n.endswith(".lock")]), 1)
        got = self.children(["none"])
        self.assertEqual(got, [["made"]])
        got = self.children(["none", "none"])
        self.assertLessEqual({g[0] for g in got}, {"made", "alone"})
        self.assertLess(time.monotonic() - t0, 50)

    def test_the_lock_is_held_until_the_file_is_there(self):
        d, gate, order = os.path.join(self.dir, "5.dec"), threading.Event(), []
        real = rc._write

        def write(*a):
            gate.wait(10)
            got = real(*a)
            order.append("written")
            return got
        with mock.patch.object(rc, "_write", write):
            rc.store_later(d, "k", layer(), [])
            self.assertFalse(rc.after(d, "k", lambda: order.append("released")))
            self.assertTrue(rc.after(d, "other", lambda: order.append("at once")))
            gate.set()
            self.assertTrue(rc.flush(10))
            for _ in range(100):
                if len(order) == 3:
                    break
                time.sleep(0.02)
        self.assertEqual(order, ["at once", "written", "released"])
        self.assertTrue(rc.after(d, "k", lambda: None))

    def test_a_failed_write_still_releases(self):
        d, done = os.path.join(self.dir, "6.dec"), threading.Event()
        gate = threading.Event()

        def write(*a):
            gate.wait(10)
            raise RuntimeError("disk")
        with mock.patch.object(rc, "_write", write):
            rc.store_later(d, "k", layer(), [])
            rc.after(d, "k", done.set)
            gate.set()
            self.assertTrue(done.wait(10))

    def test_handed_over(self):
        lock = os.path.join(self.dir, "x.lock")
        self.assertTrue(xproc.take(lock))
        self.assertFalse(xproc.holds_none())
        xproc.hand_over(lock)
        self.assertTrue(xproc.holds_none())
        t = threading.Thread(target=xproc.release, args=(lock,))
        t.start()
        t.join()
        self.assertFalse(os.path.exists(lock))


class Rows(unittest.TestCase):
    def table(self, rng, n):
        t = {"id": np.arange(n, dtype=np.int64) + 7, "frn": rng.permutation(n).astype(np.int64),
             "race": np.zeros(n, bool), "bus": np.zeros(n, bool)}
        for c in osmtags.COLUMNS:
            if c in osmtags.TEXT_COLUMNS:
                ok = rng.random(n) < 0.5
                enc = [b"motorway" if o else b"" for o in ok]
                t[c + "_ok"] = ok
                t[c + "_off"] = np.concatenate([[0], np.cumsum([len(b) for b in enc])]).astype(np.int32)
                t[c] = np.frombuffer(b"".join(enc), np.uint8)
            else:
                v = rng.integers(1, 6, n).astype(np.float64)
                v[rng.random(n) < 0.4] = np.nan
                t[c] = v.astype(np.float32 if c in osmtags.EXACT32 else np.float64)
        x, y = rng.random(n) * 0.02, rng.random(n) * 0.02
        t["bx0"], t["by0"] = x.astype(np.float32), y.astype(np.float32)
        t["bx1"], t["by1"] = (x + 0.002).astype(np.float32), (y + 0.002).astype(np.float32)
        t["geom"] = {int(f): np.array([[f, 1.0]]) for f in t["frn"] if f % 5}
        return t

    def test_same_ways(self):
        rng = np.random.default_rng(3)
        for n in (0, 1, 60, 400):
            t = self.table(rng, n)
            for need in (None, [(0.004, 0.004, 0.0045, 0.0045), (0.01, 0.01, 0.0101, 0.0101)], []):
                got = []
                for on in (False, True):
                    with mock.patch.object(osmtags, "LANE_ROWS", on):
                        g = osmtags.geometry_from_tile(t, (0.0, 0.0, 0.015, 0.015), need)
                    got.append([(k, v.tolist()) for k, v in g.items()])
                self.assertEqual(got[0], got[1])
        self.assertTrue(json.dumps(got[0]) == "[]")


if __name__ == "__main__":
    unittest.main()
