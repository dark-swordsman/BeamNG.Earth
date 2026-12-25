"""The fork's memory switches on a map layer change where its tables and arrays lie, never what they say: tables kept on the
layers read last alone (layerkept, BNGE_LAYER_KEPT), a written road layer reading its own file (roadlayercache._adopt,
BNGE_LAYER_ADOPT), columns of None alone as one value (textcodes.thin, BNGE_EMPTY_COLUMNS)."""
import gc
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import geodesy  # noqa: E402
import layerkept  # noqa: E402
import mapdata  # noqa: E402
import mapgeom  # noqa: E402
import roadlayercache as rc  # noqa: E402
import roads  # noqa: E402
import textcodes  # noqa: E402
from test_roadlayercache import layer  # noqa: E402


def columns(f):
    return {k: (v.dtype, v.shape, np.asarray(v).tobytes()) for k, v in rc._columns(f)
            if v is not None and not v.dtype.hasobject}


class LayerKeptTest(unittest.TestCase):
    def setUp(self):
        layerkept._kept.clear()

    def test_the_layers_read_last_keep_theirs(self):
        fs = [layer() for _ in range(4)]
        with mock.patch.object(layerkept, "N", 2):
            want = [roads._lane_flow_ids(f).tobytes() for f in fs]
            self.assertEqual(["_lane_flow_ids" in f.__dict__ for f in fs], [False, False, True, True])
            roads._lane_flow_ids(fs[2])             # (read again: the last now)
            self.assertEqual([roads._lane_flow_ids(fs[0]).tobytes()], want[:1])
            self.assertEqual(["_lane_flow_ids" in f.__dict__ for f in fs], [True, False, True, False])
            self.assertEqual([roads._lane_flow_ids(f).tobytes() for f in fs], want)

    def test_off_every_layer_keeps_them(self):
        fs = [layer() for _ in range(4)]
        with mock.patch.object(layerkept, "N", 0):
            for f in fs:
                roads._lane_flow_ids(f)
        self.assertTrue(all("_lane_flow_ids" in f.__dict__ for f in fs))
        self.assertFalse(layerkept._kept)

    def test_a_layer_let_go_is_not_held(self):
        with mock.patch.object(layerkept, "N", 1):
            f = layer()
            layerkept.read(f, "_ecef")
            ref = layerkept._kept["_ecef"][id(f)]
            del f
            gc.collect()
            self.assertIsNone(ref())
            layerkept.read(layer(), "_ecef")        # (its dead entry goes, no error)

    def test_positions_the_same_in_every_frame(self):
        frames = [geodesy.EnuFrame(la, 1.0, 0.0) for la in (1.0, 1.1, 1.2, 1.3)]
        got = []
        for n in (0, 1):
            fs = [layer() for _ in range(3)]
            with mock.patch.object(layerkept, "N", n):
                got.append([f.xy_in(fr).tobytes() for fr in frames for f in fs])
        self.assertEqual(got[0], got[1])


class AdoptTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.d = os.path.join(self.dir, "5.dec")
        for p in (mock.patch.object(mapdata, "SHARED_LAYERS", True), mock.patch.object(mapdata, "MIRROR_SMALL", 0),
                  mock.patch.object(rc, "ADOPT", True)):
            p.start()
            self.addCleanup(p.stop)

    def kept(self, f, change=None):
        own = dict(rc._columns(f))
        with rc._cv:                                # (the writer waits: the change comes before its write)
            rc.store_later(self.d, "k", f, [])
            if change:
                change(f)
        self.assertTrue(rc.flush(10))
        return own

    def test_the_same_layer_read_only_from_the_file(self):
        f, want = layer(), columns(layer())
        own = self.kept(f)
        self.assertEqual(columns(f), want)
        self.assertEqual(f.attrs["osm_gauge"].tolist(), [None, "1435", None])
        for k, v in rc._columns(f):
            if v is not None and not v.dtype.hasobject:
                self.assertIsNot(v, own[k], k)
                self.assertFalse(v.flags.writeable, k)

    def test_with_its_text_coded(self):
        if not hasattr(textcodes.fast._ef, "TextRows"):
            self.skipTest("the kernel has no TextRows")
        with mock.patch.object(textcodes, "ON", True):
            f, want = layer(), layer()
            f.ids, f.attrs["class"] = textcodes.Text.of(f.ids), textcodes.Text.of(f.attrs["class"])
            own = self.kept(f)
            self.assertIsInstance(f.ids, textcodes.Text)
            self.assertIsNot(f.ids, own["f.ids"])
            self.assertEqual(f.ids.tolist(), want.ids.tolist())
            self.assertEqual(f.attrs["class"].tolist(), want.attrs["class"].tolist())

    def test_an_array_replaced_meanwhile_stays(self):
        new = np.array(["x", "y", "z"])

        def change(f):
            f.attrs["class"] = new
        f = layer()
        self.kept(f, change)
        self.assertIs(f.attrs["class"], new)
        self.assertFalse(f.lonlat.flags.writeable)

    def test_not_written_its_own_stay(self):
        f = layer()
        with mock.patch.object(rc, "_write", return_value=0):
            own = self.kept(f)
        self.assertTrue(all(v is own[k] for k, v in rc._columns(f)))

    def test_off_its_own_stay(self):
        f = layer()
        with mock.patch.object(rc, "ADOPT", False):
            own = self.kept(f)
        self.assertTrue(all(v is own[k] for k, v in rc._columns(f)))


class EmptyColumnsTest(unittest.TestCase):
    def test_none_alone_as_one_value(self):
        f = layer()
        f.attrs["osm_hov"] = np.full(3, None, object)
        f.attrs["osm_mid"] = np.array([None, 5, None], object)
        textcodes.thin(f)
        self.assertEqual(f.attrs["osm_hov"].strides, (0,))
        self.assertEqual(f.attrs["osm_hov"].tolist(), [None] * 3)
        self.assertEqual(f.attrs["osm_hov"][np.array([0, 2])].tolist(), [None] * 2)
        self.assertEqual(f.attrs["osm_mid"].tolist(), [None, 5, None])
        self.assertNotEqual(f.attrs["osm_mid"].strides, (0,))
        self.assertNotEqual(f.attrs["osm_gauge"].strides, (0,))

    def test_kept_and_read_back(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(textcodes, "EMPTY", True):
            f = layer()
            f.attrs["osm_hov"] = np.full(3, None, object)
            textcodes.thin(f)
            self.assertGreater(rc.store(os.path.join(t, "5.dec"), "k", f, []), 0)
            g = rc.load(os.path.join(t, "5.dec"), "k", lambda c: None)
            self.assertEqual(g.attrs["osm_hov"].tolist(), [None] * 3)
            self.assertEqual(g.attrs["osm_hov"].strides, (0,))
            self.assertEqual(g.attrs["osm_gauge"].tolist(), [None, "1435", None])



class SmallIndexesTest(unittest.TestCase):
    """BNGE_RULE_ROWS, BNGE_TAG_GROUPS: the same answers from smaller indexes."""

    def test_the_rows_of_a_rule_table(self):
        import pickle
        rng = np.random.default_rng(3)
        for f in (np.zeros(0, np.int32), np.array([4], np.int32), np.sort(rng.integers(0, 40, 200)).astype(np.int32),
                  rng.integers(0, 40, 200).astype(np.int32)):     # (none, one, in order, not in order)
            def table():
                n = len(f)
                return mapgeom.RuleTable(f, np.zeros(n), np.zeros(n, np.float32), np.ones(n, np.float32))
            with mock.patch.object(mapgeom, "RULE_ROWS", False):
                old = table()
                want = [old.rows(i) for i in range(-2, 45)]
            with mock.patch.object(mapgeom, "RULE_ROWS", True):
                new = table()
                got = [new.rows(i) for i in range(-2, 45)]
                again = [pickle.loads(pickle.dumps(new)).rows(np.int64(i)) for i in range(-2, 45)]
            self.assertIsInstance(new._rows, mapgeom._RowsOf)
            for a, b, c in zip(want, got, again):
                self.assertEqual((a.dtype, a.tolist()), (b.dtype, b.tolist()))
                self.assertEqual(a.tolist(), c.tolist())

    def test_a_tag_files_row_groups(self):
        import leangroups
        import osmtags
        import picnicsource
        rng = np.random.default_rng(5)
        groups, first = {}, 0
        for rg in rng.permutation(60).tolist():
            x, y = rng.uniform(-10, 10, 2).tolist()
            groups[rg] = {"first": first, "n": 7 + rg, "cols": {"highway": [(first, first + 9)], "id": [(1, 2), (3, 4)]},
                          "bbox": {"xmin": (str(x), str(x)), "xmax": (str(x + 1), str(x + 1)), "ymin": (y, y), "ymax": (y, y + 1)}}
            first += 7 + rg
        groups[3]["bbox"] = {}                              # (no statistics: it may be anywhere)
        groups[4]["bbox"]["xmin"] = (None, None)
        lean = leangroups.Groups(groups)
        self.assertEqual(dict(lean), groups)
        self.assertEqual((list(lean), len(lean), 99 in lean, 5 in lean), (list(groups), 60, False, True))
        for of in (osmtags.OsmTags._candidates, picnicsource._candidates):
            for _ in range(50):
                x, y, w = rng.uniform(-11, 11), rng.uniform(-11, 11), rng.uniform(0, 3)
                self.assertEqual(of(lean, (x, y, x + w, y + w)), of(groups, (x, y, x + w, y + w)))


    @unittest.skipUnless(textcodes._Rows, "needs the fork's kernel")
    def test_id_rows(self):
        import idrows
        ids = np.array([f"id{k % 700:05d}é" for k in range(900)])
        once = np.array([f"w{k * 7919 % 1000}" for k in range(1000)])
        for a in (ids, once, ids[:0]):
            t = textcodes.Text.of(a)
            f, g = (mapgeom.Features.__new__(mapgeom.Features) for _ in range(2))
            f.ids, g.ids = t, a
            with mock.patch.object(idrows, "ON", True):
                pos, copies = roads._id_pos(f), roads.copies_of([f])
                self.assertIsInstance(pos, idrows.IdRows)
                self.assertNotIn("_id_pos", f.__dict__)
                want, theirs = roads._id_pos(g), roads.copies_of([g])
                self.assertIsInstance(want, dict)       # (its ids are not coded)
                for fid in [*a.tolist()[:800], "", "nope", "zz", "w"]:
                    self.assertEqual(pos.get(fid), want.get(fid))
                    self.assertEqual([i for _f, i in copies.get(fid) or ()], [i for _f, i in theirs.get(fid) or ()])

    def test_chains_joined_along_x(self):
        import grading
        rng = np.random.default_rng(4)
        for n, wide in ((2, 1.0), (60, 6.0), (400, 60.0), (400, 4000.0)):
            nodes = np.round(rng.uniform(0, wide, (n, 2)), 1)
            parts = []
            for k in range(n):
                a, b = nodes[k], nodes[(k + 1) % n] + rng.choice([0.0, 0.0, 0.3, 0.75, 0.74], 2)
                parts.append((np.stack([a, (a + b) / 2, b]), bool(rng.integers(8) == 0), False))
            got = []
            for on in (False, True):
                with mock.patch.object(grading, "END_PAIRS_SORTED", on):
                    got.append([(ln.tobytes(), f, r) for ln, f, r in grading._merge_span_chains(parts)])
            self.assertEqual(got[0], got[1])

    def test_range_rows(self):
        def ranges(on):
            f = layer()
            f.rules["flags"] = mapgeom.RuleTable(np.array([0, 2], np.int32), np.array(["is_bridge", "is_tunnel"]),
                                                 np.array([0.25, 0.0], np.float32), np.array([0.5, 1.0], np.float32))
            with mock.patch.object(roads, "RANGE_ROWS", on):
                got = [(roads.tag_level_ranges(f, i), roads.raw_level_ranges(f, i), roads.level_ranges(f, i)) for i in range(3)]
                got.append(roads._loaded_rows([[[0.0, 0.5, "bridge"]], [], [[0.5, 1.0, "tunnel"]]], 3))
            return got, f
        (want, _), (got, f) = ranges(False), ranges(True)
        self.assertEqual(got, want)
        self.assertTrue(any(r for row in got[:3] for r in row))
        self.assertIs(f.__dict__["_tag_ranges"][1], roads._NO_RANGES)
        self.assertEqual(roads._NO_RANGES, [])

    def test_rows_in_lists(self):
        def rows(on):
            roads._FACTS_MEM.clear()
            f = layer()
            f.rules["flags"] = mapgeom.RuleTable(np.array([0, 2], np.int32), np.array(["is_bridge", "is_tunnel"]),
                                                 np.array([0.25, 0.0], np.float32), np.array([0.5, 1.0], np.float32))
            with mock.patch.object(roads, "ROWS_LISTS", on):
                got = [(roads.raw_level_ranges(f, i), roads.level_ranges(f, i)) for i in range(3)]
                got += [roads._level_memo(f, [0, 1, 2]), roads._raw_all(f), roads.rule_level_ranges_near(f)]
            return got, f.__dict__["_rows"]
        (want, old), (got, new) = rows(False), rows(True)
        self.assertEqual(got, want)
        self.assertIs(type(new.lvl), roads._FullRows)
        self.assertIs(type(old.lvl), dict)
        for a, b in ((old.raw, new.raw), (old.lvl, new.lvl)):
            self.assertEqual(dict(b), a)
            self.assertEqual((list(b), len(b), dict(b.items()), list(b.values())),
                             (sorted(a), len(a), a, [a[i] for i in sorted(a)]))
            self.assertEqual(([i in b for i in (0, 2, 3, -1)], b.get(1), b.get(3), b.get(3, 5), b.setdefault(1, "x")),
                             ([True, True, False, False], a[1], None, 5, a[1]))
        with mock.patch.object(roads, "ROWS_LISTS", True):
            got = roads._loaded_rows([[[0.0, 0.5, "bridge"]], [], [[0.5, 1.0, "tunnel"]]], 3)
        self.assertEqual(dict(got), {0: [(0.0, 0.5, "bridge")], 1: [], 2: [(0.5, 1.0, "tunnel")]})

    def test_speed_rows_in_arrays(self):
        import dirsigns
        import roadsigns
        import speedrows
        import speedsigns
        rng = np.random.default_rng(7)
        for turn in range(60):
            rows = {}
            for k in rng.permutation(int(rng.integers(0, 15))).tolist():
                pts = rng.normal(0, 400, 2) + np.cumsum(rng.normal(0, 40, (int(rng.integers(2, 9)), 2)), axis=0)
                rows[f"r{k}"] = (pts / 1e5, pts, (3.5, int(rng.integers(-1, 2)), 2, 1.0, 0.0),
                                 [(float(a), f"c{a % 4}") for a in range(k % 4)], [(0.5, 30.0), (0.7, 50)][:k % 3],
                                 [(0.1, 0.2)] * (k % 2), (0, "primary"))
            with mock.patch.object(speedrows, "ON", False):
                self.assertIs(speedrows.pack(rows), rows)
            with mock.patch.object(speedrows, "ON", True):
                got = speedrows.pack(rows)
                odd = {"a": (np.zeros((2, 2)), np.zeros((2, 2)), (1.0, 2.0), [], [], [], (0, "x"))}
                self.assertIs(speedrows.pack(odd), odd)
            self.assertIs(type(got), speedrows.Rows)
            self.assertEqual((list(got), len(got), "r99" in got, got.get("r99")), (list(rows), len(rows), False, None))
            for (fa, a), (fb, b), c in zip(rows.items(), got.items(), got.values()):
                for r in (b, c, got[fa], tuple(b)):
                    self.assertEqual((fa, len(r), tuple(r[2:7])), (fb, 7, a[2:]))
                    for k in (0, 1):
                        self.assertEqual((r[k].dtype, r[k].shape, r[k].tobytes()), (a[k].dtype, a[k].shape, a[k].tobytes()))
            box = (-100.0, -100.0, 100.0, 100.0)
            ring = {"r1": -1}
            for make in (lambda rs: speedsigns._arrays(list(rs.values()), box),
                         lambda rs: dirsigns._arrays(rs, box, speedsigns.MARGIN_M, None, {}),
                         lambda rs: roadsigns.arrays(roadsigns.with_flags(rs, {"r2"}, ring), box)):
                a, b = make(rows), make(got)
                self.assertEqual(a is None, b is None)
                for x, y in zip(a or (), b or ()):
                    self.assertEqual((x.dtype, x.shape, x.tobytes()), (y.dtype, y.shape, y.tobytes()), turn)

    def test_shared_texts(self):
        import sharetext
        a, b = "".join(["pav", "ed road"]), "".join(["paved", " road"])
        with mock.patch.object(sharetext, "ON", True):
            self.assertIs(sharetext.one(a), sharetext.one(b))
            odd = [np.str_("x"), None, 3, 2.5, a]
            self.assertEqual([(type(v), v) for v in sharetext.row(odd)], [(type(v), v) for v in odd])
            self.assertEqual(sharetext.tags({a: b, "k": "v"}), {a: b, "k": "v"})
        with mock.patch.object(sharetext, "ON", False):
            self.assertIs(sharetext.one(a), a)
            self.assertIs(sharetext.row(odd), odd)

    def test_a_station_row_kept_slim(self):
        import busstations
        if not hasattr(busstations._native, "bus_item_cell_lean"):
            self.skipTest("the kernel has no bus_item_cell_lean")
        f = layer()
        lat, lon = f.lonlat[:, 1].mean(), f.lonlat[:, 0].mean()
        frame = geodesy.EnuFrame(lat, lon, 0.0)
        box = (lon - 1, lat - 1, lon + 1, lat + 1)

        def rows(lean, times=2):
            memo = {}
            for _ in range(times):                          # (the second time from the remembered rows)
                out = []
                (busstations._native.bus_item_cell_lean if lean else busstations._native.bus_item_cell)(
                    f, frame, "roads", memo, (0.0, 0.0), 1e7, box, set(), out)
            return memo, [{k: v.tolist() if isinstance(v, np.ndarray) else v for k, v in it.items()} for it in out], \
                [list(it) for it in out]
        old, want, order = rows(False)
        new, got, order2 = rows(True)
        self.assertTrue(want)
        self.assertEqual((got, order2), (want, order))
        self.assertTrue(all(len(v) == 3 for k, v in new.items() if k != "names" and v is not None))


if __name__ == "__main__":
    unittest.main()
