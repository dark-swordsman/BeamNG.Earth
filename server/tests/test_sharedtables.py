"""The runway table mapped from one file (sharedtables.py, airports.SharedAirportDB; fork experiment BNGE_SHARED_TABLES):
every query gives what the workers' own copy gives, in the same order; any damage takes the old path."""
import os
import random
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "tests"))

import airportfixtures as af  # noqa: E402
import airportgrade  # noqa: E402
import airports  # noqa: E402
import blockworker  # noqa: E402
import mapcells  # noqa: E402
import navgraph  # noqa: E402
import sharedtables  # noqa: E402


def big_world(n=400, seed=5):
    """The fixtures' world and n more fields: clusters that group, both hemispheres, 180 degrees, the poles, names that
    are not ASCII, missing values."""
    rng = random.Random(seed)
    aps, rws = [], []
    spots = [(45.0, 7.0), (-33.9, 151.2), (64.1, -21.9), (0.01, 179.99), (0.01, -179.99), (89.2, 30.0), (-88.9, 10.0),
             (41.98, -87.9)]
    surfaces = ["ASP", "CONC-G", "GRS", "GVL", "TURF", "", "Asphalt", "WATER", "ASPH-P"]
    for i in range(n):
        la0, lo0 = rng.choice(spots)
        la = max(-89.9, min(89.9, la0 + rng.uniform(-0.15, 0.15)))
        lo = (lo0 + rng.uniform(-0.2, 0.2) + 180.0) % 360.0 - 180.0
        ap = af.airport(1000 + i, f"F{i:04d}", la, lo, rng.choice([None, 0, 330, -12]), country=rng.choice(["US", "FR", "NA"]),
                        type=rng.choice(["small_airport", "medium_airport", "closed"]),
                        name=rng.choice([None, 'Zürich "Nord"', "成田, 空港", "O'Hare\\"]))
        aps.append(ap)
        for j in range(rng.choice([1, 1, 2, 3])):
            rws.append(af.runway(10 * i + j + 5000, ap, la + j * 0.004, lo, rng.uniform(0, 360), rng.uniform(300, 4000),
                                 surface=rng.choice(surfaces), closed=rng.choice([0, 0, 0, 1]),
                                 ends=rng.choice([("le", "he"), ("le", "he"), ("he",), ()]),
                                 le_elev_ft=rng.choice([None, 0, 100]), width_ft=rng.choice([None, "", "0", "60"]),
                                 le_disp_ft=rng.choice([None, 300])))
    a, r, _ = af.world()
    more_a, more_r = af.to_csv(aps, af.AIRPORT_COLS), af.to_csv(rws, af.RUNWAY_COLS)
    return a + more_a.split(b"\n", 1)[1], r + more_r.split(b"\n", 1)[1]


class PlaneDem:
    def sample(self, lat, lon, zoom=None):
        return af.plane(gx=0.01, gy=0.004, bumps=2.0)(lat, lon)

    def zoom_for(self, *a, **k):
        return 15


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name


class SameAnswersTest(Base):
    @classmethod
    def setUpClass(cls):
        cls.full = airports.AirportDB.from_csv(*big_world())

    def setUp(self):
        super().setUp()
        # (each its own objects: a lean copy shares the arrays, not the memos)
        self.own = self.full.lean()
        self.path, self.sha = airports.write_shared(self.dir, self.own)
        self.shared = airports.read_shared(self.path, self.sha)

    def same(self, a, b):
        self.assertEqual(repr(a), repr(b))          # (repr: order, types, signed zeros and NaN too)

    def modes(self):
        for q in airports.QUALITIES:
            for closed in (False, True):
                yield q, closed

    def test_rows_and_state(self):
        self.assertGreater(len(self.own.runways), 400)
        self.assertEqual(len(self.shared.runways), len(self.own.runways))
        self.same(list(self.shared.runways), list(self.own.runways))
        self.assertEqual({r.quality for r in self.own.runways}, set(airports.QUALITIES))
        for name in airports._SHARED_ARRAYS:
            a, b = getattr(self.own, name), getattr(self.shared, name)
            self.assertEqual((a.dtype, a.shape, a.tobytes()), (b.dtype, b.shape, b.tobytes()), name)
        self.same(self.own._half_max, self.shared._half_max)
        self.assertEqual(self.own.snapshot, self.shared.snapshot)
        self.same(self.own.summary(), self.shared.summary())
        # nothing the lean copy has is missing
        self.assertEqual(set(vars(self.own)), set(vars(self.shared)))
        for name in ("airports", "helipads", "_by_airport"):
            self.assertEqual(getattr(self.own, name), getattr(self.shared, name), name)

    def test_the_list(self):
        rows, own = self.shared.runways, self.own.runways
        self.assertIs(rows[3], rows[np.int64(3)])
        self.same(rows[-1], own[-1])
        self.same(rows[2:9:3], own[2:9:3])
        self.assertTrue(rows)
        for bad in (len(own), -len(own) - 1):
            with self.assertRaises(IndexError):
                rows[bad]

    def points(self):
        rng = random.Random(9)
        for r in rng.sample(list(self.own.runways), 60):
            yield r.le.lat + rng.uniform(-0.03, 0.03), r.le.lon + rng.uniform(-0.03, 0.03)
        yield from ((0.0, 180.0), (0.0, -180.0), (89.95, 0.0), (-89.95, 0.0), (20.0, 20.0))

    def test_near(self):
        found = 0
        for la, lo in self.points():
            for q, closed in self.modes():
                for r in (500.0, 20000.0):
                    want = self.own.near(la, lo, r, q, closed)
                    found += len(want)
                    self.same(self.shared.near(la, lo, r, q, closed), want)
            self.same(self.shared.helipads_near(la, lo, 5000.0), self.own.helipads_near(la, lo, 5000.0))
        self.assertGreater(found, 500)

    def test_cells_and_groups(self):
        found = grouped = 0
        for la, lo in self.points():
            if abs(la) > mapcells.MAX_LAT:
                continue
            key = mapcells.cell_of(la, lo)
            for q, closed in self.modes():
                for m in (None, 0.0, airports.SMOOTH_FIND_M):
                    want = self.own.in_cell(key, m, q, closed)
                    found += len(want)
                    self.same(self.shared.in_cell(key, m, q, closed), want)
                want = self.own.groups_in_cell(key, q, closed)
                self.same(self.shared.groups_in_cell(key, q, closed), want)
                for g in want:
                    grouped += len(g) > 1
                    self.same(self.shared.influence_box(g), self.own.influence_box(g))
        self.assertGreater(found, 100)
        self.assertGreater(grouped, 10)

    def test_boxes(self):
        found = 0
        for la, lo in self.points():
            for q, closed in self.modes():
                for d in (0.01, 1.0):
                    box = (max(-90.0, la - d), lo - d, min(90.0, la + d), lo + d)
                    want = self.own.groups_in_box(*box, q, closed)
                    found += len(want)
                    self.same(self.shared.groups_in_box(*box, q, closed), want)
        self.assertGreater(found, 100)

    def test_per_runway(self):
        for a, b in zip(self.own.runways, self.shared.runways):
            for q, closed in self.modes():
                self.same(self.shared.group(b, q, closed), self.own.group(a, q, closed))
                self.assertEqual(self.shared.capped(b, q, closed), self.own.capped(a, q, closed))
            self.assertEqual(self.shared.count_near(b, 9000.0), self.own.count_near(a, 9000.0))
        self.assertIsNone(self.shared.airport("KTST"))
        self.assertEqual(self.shared.runways_of("KTST"), self.own.runways_of("KTST"))

    def test_nearest_runway(self):
        for la, lo in self.points():
            for fn in (navgraph.country_near, navgraph.region_near):
                self.assertEqual(fn(self.shared, la, lo), fn(self.own, la, lo))

    def test_graded_ground_and_tags(self):
        a, b = airportgrade.AirportGrader(self.own, PlaneDem()), airportgrade.AirportGrader(self.shared, PlaneDem())
        k = np.linspace(-0.02, 0.02, 40)
        la, lo = (v.ravel() for v in np.meshgrid(45.0 + k, 7.0 + k))
        z = PlaneDem().sample(la, lo)
        want = a.apply(la, lo, z)
        self.assertFalse(np.array_equal(want, z), "the runways change this ground")
        self.assertEqual(b.apply(la, lo, z).tobytes(), want.tobytes())
        self.assertEqual(airportgrade.area_tags(b, la, lo), airportgrade.area_tags(a, la, lo))

    def test_no_runways(self):
        ap = af.airport(4, "HELI", 45.0, 7.02, type="heliport")
        db = airports.AirportDB.from_csv(af.to_csv([ap], af.AIRPORT_COLS),
                                         af.to_csv([af.helipad(401, ap, 45.0, 7.02)], af.RUNWAY_COLS)).lean()
        got = airports.read_shared(*airports.write_shared(self.dir, db))
        self.assertEqual((len(got.runways), got.near(45.0, 7.0, 1e5)), (0, []))
        self.assertFalse(got.runways)


class FallbackTest(Base):
    def setUp(self):
        super().setUp()
        self.db = af.db().lean()
        self.run = airports.write_run(self.dir, self.db)
        self.addCleanup(airports.release_run, self.run[0])
        self.mapped = airports.write_shared(self.dir, self.db)

    def load(self, arg):
        return blockworker.load_airports(self.dir, PlaneDem(), arg).db

    def test_a_worker_maps_it(self):
        with mock.patch.object(airports, "read_run", side_effect=AssertionError("no private copy")):
            self.assertIsInstance(self.load(self.run + self.mapped), airports.SharedAirportDB)

    def test_without_the_switch_the_old_path(self):
        with mock.patch.object(airports, "read_shared", side_effect=AssertionError("the switch is off")):
            self.assertIs(type(self.load(self.run)), airports.AirportDB)

    def test_any_damage_takes_the_old_path(self):
        path, sha = self.mapped
        body = Path(path).read_bytes()
        flipped = bytearray(body)
        flipped[-100] ^= 1
        for name, bad in (("cut", body[:-64]), ("empty", b""), ("a bit", bytes(flipped)), ("longer", body + b"x")):
            with self.subTest(name):
                Path(path).write_bytes(bad)
                with self.assertLogs("earthd.blockworker", "WARNING"):
                    db = self.load(self.run + (path, sha))
                self.assertIs(type(db), airports.AirportDB)
                self.assertEqual([r.id for r in db.runways], [r.id for r in self.db.runways])
        os.remove(path)
        with self.assertLogs("earthd.blockworker", "WARNING"):
            self.assertIs(type(self.load(self.run + (path, sha))), airports.AirportDB)

    def test_a_whole_file_of_something_else(self):
        import hashlib
        cases = {"no table": b"y" * 500}
        for name, kind, fmt, arrays in (("kind", "other", airports.SHARED_FORMAT, {}),
                                        ("format", airports.SHARED_KIND, airports.SHARED_FORMAT + 1, {}),
                                        ("arrays", airports.SHARED_KIND, airports.SHARED_FORMAT, {})):
            cases[name] = sharedtables.pack(kind, fmt, "v", {"stats": {}, "snapshot": "v", "half_max": 0.0}, arrays)
        for name, body in cases.items():
            with self.subTest(name):
                p = os.path.join(self.dir, "x.tbl")
                Path(p).write_bytes(body)
                with self.assertRaises(ValueError):
                    airports.read_shared(p, hashlib.sha256(body).hexdigest())

    def test_the_main_process_maps_its_runways(self):
        a, r, _ = af.world()

        class Store:
            def __init__(self, *_):
                pass

            def load(self, max_age=None):
                return airports.AirportDB.from_csv(a, r)
        db = Store().load()
        with mock.patch.object(airports, "Store", Store), mock.patch.object(airports, "start_refresh"):
            with mock.patch.object(airports, "SHARED_TABLES", True), mock.patch.object(airports, "MAIN_MAPPED", True):
                mapped, run = airports.load_for_run(self.dir, None)
            self.addCleanup(airports.release_run, run[0])
        self.assertIsInstance(mapped.runways, airports._MappedRunways)
        self.assertEqual(list(mapped.runways), list(db.runways))
        self.assertEqual((mapped.airports, mapped.helipads, mapped._by_airport),
                         (db.airports, db.helipads, db._by_airport))
        for rw in db.runways[:20]:
            self.assertEqual(mapped.near(rw.le.lat, rw.le.lon, 5000.0), db.near(rw.le.lat, rw.le.lon, 5000.0))
            self.assertEqual(mapped.runways_of(rw.airport_ident), db.runways_of(rw.airport_ident))

    def test_load_for_run(self):
        a, r, _ = af.world()

        class Store:
            def __init__(self, *_):
                pass

            def load(self, max_age=None):
                return airports.AirportDB.from_csv(a, r)
        with mock.patch.object(airports, "Store", Store), mock.patch.object(airports, "start_refresh"):
            for on in (False, True):
                with mock.patch.object(airports, "SHARED_TABLES", on):
                    db, run = airports.load_for_run(self.dir, None)
                self.addCleanup(airports.release_run, run[0])
                self.assertIs(type(db), airports.AirportDB)
                self.assertEqual(len(run), 4 if on else 2)
                self.assertIs(type(self.load(run)), airports.SharedAirportDB if on else airports.AirportDB)
            with mock.patch.object(airports, "SHARED_TABLES", True), \
                    mock.patch.object(airports, "write_shared", side_effect=OSError("disk full")), \
                    self.assertLogs("earthd.airports", "WARNING"):
                db, run = airports.load_for_run(self.dir, None)
            self.addCleanup(airports.release_run, run[0])
            self.assertEqual(len(run), 2, "no mapped file: the run has its airports all the same")

    def test_a_row_that_would_change_is_refused(self):
        import dataclasses
        rows = list(self.db.runways)
        rows[0] = dataclasses.replace(rows[0], length_m=np.float32(12.5))
        self.db.runways = rows
        with self.assertRaises((TypeError, ValueError)):
            airports.write_shared(self.dir, self.db)


class FileTest(Base):
    def pub(self, body, version="v1"):
        return sharedtables.publish(self.dir, "t", 1, version, body)

    @staticmethod
    def body(k=0):
        return sharedtables.pack("t", 1, "v1", {"k": k}, {"a": np.arange(7.0) + k, "b": np.zeros((0, 2)),
                                                         "c": np.arange(6, dtype=np.int8).reshape(2, 3)})

    def test_round_trip_read_only(self):
        meta, arrays = sharedtables.load(*self.pub(self.body()), "t", 1, "v1")
        self.assertEqual(meta, {"k": 0})
        np.testing.assert_array_equal(arrays["a"], np.arange(7.0))
        self.assertEqual((arrays["b"].shape, arrays["c"].tolist()), ((0, 2), [[0, 1, 2], [3, 4, 5]]))
        for a in arrays.values():
            self.assertFalse(a.flags.writeable)

    def test_published_once(self):
        path, sha = self.pub(self.body())
        before = os.stat(path)
        with mock.patch.object(os, "replace", side_effect=AssertionError("written again")):
            self.assertEqual(self.pub(self.body()), (path, sha))
        self.assertEqual(os.stat(path).st_ino, before.st_ino)
        self.assertEqual(os.listdir(self.dir), [os.path.basename(path)])

    def test_other_content_is_another_file(self):
        paths = {self.pub(self.body(0))[0], self.pub(self.body(1))[0], self.pub(self.body(0), "v2")[0]}
        self.assertEqual(len(paths), 3)

    def test_damaged_file_replaced(self):
        path, sha = self.pub(self.body())
        Path(path).write_bytes(b"cut")
        self.assertEqual(self.pub(self.body()), (path, sha))
        sharedtables.load(path, sha, "t", 1)

    def test_replace_refused(self):
        """Windows: the name is mapped by another process, so the rename onto it fails."""
        path, sha = self.pub(self.body())
        real = os.replace

        def refuse(a, b):
            if b == path:
                raise PermissionError(13, "in use")
            real(a, b)
        Path(path).write_bytes(b"cut")
        with mock.patch.object(os, "replace", refuse):
            other, sha2 = self.pub(self.body())
        self.assertEqual(sha2, sha)
        self.assertNotEqual(other, path)
        sharedtables.load(other, sha, "t", 1)
        self.assertFalse([n for n in os.listdir(self.dir) if n.endswith(".tmp")])

        def theirs(a, b):       # (another server's same file came first)
            Path(path).write_bytes(self.body())
            raise PermissionError(13, "in use")
        Path(path).write_bytes(b"cut")
        with mock.patch.object(os, "replace", theirs):
            self.assertEqual(self.pub(self.body()), (path, sha))
        self.assertFalse([n for n in os.listdir(self.dir) if n.endswith(".tmp")])

    def test_sweep(self):
        used, sha = self.pub(self.body(0))
        old = self.pub(self.body(1))[0]
        tmp = old + "." + "0" * 16 + ".tmp"
        other = os.path.join(self.dir, "mine.txt")
        for p in (tmp, other):
            Path(p).write_bytes(b"")
        past = time.time() - sharedtables.KEEP_S - 60
        for p in (used, old, tmp, other):
            os.utime(p, (past, past))
        sharedtables.load(used, sha, "t", 1)            # (a use: kept from now)
        self.assertEqual(sharedtables.sweep(self.dir), 2)
        self.assertEqual(sorted(os.listdir(self.dir)), sorted([os.path.basename(used), "mine.txt"]))
        os.utime(used, (past, past))
        with mock.patch.object(os, "remove", side_effect=PermissionError(13, "in use")):    # (Windows, mapped)
            self.assertEqual(sharedtables.sweep(self.dir), 0)
        self.assertTrue(os.path.exists(used))
        self.assertEqual(sharedtables.sweep(os.path.join(self.dir, "none")), 0)

    def test_mapped_by_another_process(self):
        """Another process keeps its rows while this one removes or replaces the file (Windows: may be refused)."""
        path, sha = self.pub(self.body())
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import sharedtables as s\n"
                "a = s.load(sys.argv[2], sys.argv[3], 't', 1)[1]['a']\n"
                "print('up', flush=True); sys.stdin.readline(); print(a.tolist(), flush=True)")
        p = subprocess.Popen([sys.executable, "-c", code, str(HERE), path, sha], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.wait)
        self.addCleanup(p.stdout.close)
        self.assertEqual(p.stdout.readline().strip(), "up")
        past = time.time() - sharedtables.KEEP_S - 60
        os.utime(path, (past, past))
        sharedtables.sweep(self.dir)
        again, _ = self.pub(self.body())
        sharedtables.load(again, sha, "t", 1)
        p.stdin.write("\n")
        p.stdin.close()
        self.assertEqual(p.stdout.readline().strip(), str(np.arange(7.0).tolist()))


if __name__ == "__main__":
    unittest.main()
