"""tagcolumn.Column (fork experiment BNGE_LAZY_TAGS): a map layer's tags column as its distinct texts. Every reader of
the column gets from it what it gets from numpy's array: the same functions run on both forms over random and edge rows,
the array's own operations, and layers through each store; the bytes it reports are those it holds."""
import contextlib
import copy
import io
import json
import os
import pickle
import random
import sys
import tempfile
import unittest
from collections import OrderedDict
from types import SimpleNamespace
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import areaprops  # noqa: E402
import bnwt  # noqa: E402
import bridgetypes  # noqa: E402
import buildings  # noqa: E402
import busstations  # noqa: E402
import cip  # noqa: E402
import development  # noqa: E402
import drivefeat  # noqa: E402
import fast  # noqa: E402
import fences  # noqa: E402
import genground  # noqa: E402
import geodesy  # noqa: E402
import golf  # noqa: E402
import guardrails  # noqa: E402
import industry  # noqa: E402
import mapcells  # noqa: E402
import mapdata  # noqa: E402
import mapgeom as mg  # noqa: E402
import mappedpoles  # noqa: E402
import natural  # noqa: E402
import picnic  # noqa: E402
import powerlines  # noqa: E402
import riverlines  # noqa: E402
import roads  # noqa: E402
import roadsigns  # noqa: E402
import seacarve  # noqa: E402
import secrossings  # noqa: E402
import shelters  # noqa: E402
import streetfront  # noqa: E402
import tagcolumn  # noqa: E402
import textcodes  # noqa: E402
import travelboards  # noqa: E402
import worldprops  # noqa: E402

KEY = mapcells.CellKey(14, 4705, 6244)
LAT, LON = KEY.center()
FRAME = geodesy.EnuFrame(LAT, LON, 0.0)
EDGE = ["", "{}", "None", "null", "nan", "not json {", "[1, 2]", '"text"', '{"golf":"pin"}', '{"a":"x\\u0000y"}',
        "a\x00b", " ", '{"name":"Straße 東京 \U0001F6E3"}', '{"tunnel":"yes"}', '{"location":"underground"}',
        '{"two_sided":"yes"}', '{"power":"plant","plant:source":"coal"}', '{"bridge:support":"pylon"}',
        '{"bridge:structure":"arch","colour":"red"}', '{"building:colour":"lightblue"}', '{"parking":"multi-storey"}',
        '{"man_made":"silo","height":"30 m"}', '{"crossing":"zebra","crossing:markings":"yes"}',
        '{"highway":"stop","direction":"forward"}', '{"location":"underground","power":"line"}',
        '{"water":"tidal","tidal":"yes"}', '{"leisure":"park","swimming_pool":"yes"}', '{"level":"1","layer":1}',
        '{"tourism":"camp_site"}', '{"generator:method":"solar"}', '{"landuse":"residential"}', '{"shop":"mall"}', '{"advertising":"billboard"}', '{"width": 3.5, "nested": {"b": [1, null]}}',
        json.dumps({"note": "ü" * 900})]
CLASSES = ["power_line", "parking", "bridge_support", "bridge", "storage_tank", "silo", "water_tower", "crossing",
           "stop", "give_way", "traffic_signals", "plant", "pin", "hole", "guard_rail", "fence", "billboard", "pier",
           "bench", "toilets", "information", "viewpoint", "park", "power_tower", "power_pole", "street_lamp", ""]


def texts(rng, n):
    out = EDGE + [json.dumps({rng.choice(["golf", "height", "colour", "é", "power"]):
                              "".join(rng.choice("ab 7ßж☃") for _ in range(rng.randrange(20)))})
                  for _ in range(max(0, n - len(EDGE)))]
    return [out[i] if i % 3 else rng.choice(EDGE) for i in rng.sample(range(n), n)]


# (features their readers must find, whatever the seed: large polygons round the middle)
SITES = [("bridge", "bridge", '{"bridge:structure":"arch","colour":"%s"}'),
         ("parking", "transportation", '{"parking":"multi-storey"}'),
         ("plant", "power", '{"power":"plant","plant:source":"coal %s"}'),
         ("silo", "power", '{"man_made":"silo","height":"%s m"}'),
         ("", "", '{"landuse":"residential"}')]


def layer(rng, n=900, name="infrastructure"):
    """Features of points, lines and polygons round the cell's middle, every tag text with several classes."""
    ids = mg.text_column(["%08x-0000-4000-8000-%012x" % (i, i) for i in range(n)])
    geoms = []
    for _ in range(n):
        x, y = LON + rng.uniform(-.002, .002), LAT + rng.uniform(-.002, .002)
        kind, d = rng.choice([mg.POINT, mg.LINE, mg.POLYGON]), rng.uniform(1e-4, 6e-4)
        ring = [[x, y]] if kind == mg.POINT else [[x, y], [x + d, y], [x + d, y + d]]
        if kind == mg.POLYGON:
            ring = [[x, y], [x + d / 2, y], [x + d, y], [x + d, y + d / 2], [x + d, y + d], [x + d / 2, y + d],
                    [x, y + d], [x, y + d / 2], [x, y]]
        geoms.append((kind, [[np.array(ring)]]))
    cls = [rng.choice(CLASSES) for _ in range(n)]
    sub = [rng.choice(["transportation", "bridge", "ocean", "water", "recreation", "power"]) for _ in range(n)]
    tags = texts(rng, n)
    for i, (c, u, t) in enumerate(SITES):
        d = rng.uniform(.002, .003)
        geoms[i] = (mg.POLYGON, [[np.array([[LON + a * d, LAT + b * d] for a, b in (
            (-1, -1), (0, -1), (1, -1), (1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1))])]])
        cls[i], sub[i], tags[i] = c, u, t.replace("%s", str(rng.randrange(10, 99)))
    f = mg.build(name, ids, geoms)
    f.own = np.ones(n, bool)
    f.attrs.update({
        "class": mg.text_column(cls),
        "subtype": mg.text_column(sub),
        "height": np.array([rng.choice([np.nan, 5., 80.]) for _ in range(n)]),
        "name": mg.text_column([rng.choice(["", "Pine Park", "東京"]) for _ in range(n)]),
        "tags": mg.text_column(tags)})
    return f.localize(FRAME)


def lazy(f):
    """f with its tags as a Column (its own memos)."""
    out = copy.copy(f)
    out.__dict__ = {k: v for k, v in f.__dict__.items() if not k.startswith("_")}
    out.attrs = dict(f.attrs, tags=tagcolumn.Column.of(f.attrs["tags"]))
    return out


def plain(v):
    """v comparable: arrays by dtype, shape and bytes; layers by their ids; types kept."""
    if isinstance(v, np.ndarray) and not v.dtype.hasobject:
        return (v.dtype.str, v.shape, v.tobytes())
    if isinstance(v, mg.Features):
        return ("layer", v.ids.tobytes())
    if isinstance(v, dict):
        return [(plain(k), plain(x)) for k, x in v.items()]
    if isinstance(v, (list, tuple)) or hasattr(v, "__next__"):
        return [plain(x) for x in v]
    return (type(v).__name__, repr(v))


def outcome(fn, *a):
    try:
        return plain(fn(*a))
    except Exception as e:      # noqa: BLE001 (its class is the point)
        return ("raised", type(e).__name__)


@contextlib.contextmanager
def reads():
    """How many rows were read, one at a time or by a loop."""
    n = [0]
    get, it = tagcolumn.Column.__getitem__, tagcolumn.Column.__iter__

    def getitem(self, k):
        n[0] += 1
        return get(self, k)

    def iterate(self):
        n[0] += len(self)
        return it(self)
    with mock.patch.object(tagcolumn.Column, "__getitem__", getitem), \
            mock.patch.object(tagcolumn.Column, "__iter__", iterate):
        yield n


class Array(unittest.TestCase):
    """The array's own operations."""

    def setUp(self):
        self.a = mg.text_column(texts(random.Random(5), 300))
        self.a.setflags(write=False)
        self.c = tagcolumn.Column.of(self.a)

    def test_rows(self):
        a, c = self.a, self.c
        self.assertEqual((len(c), c.shape, c.ndim, c.size, c.dtype, c.itemsize),
                         (len(a), a.shape, a.ndim, a.size, a.dtype, a.itemsize))
        for i in [*range(-300, 300), np.int64(7), np.int32(-1), np.uint8(3)]:
            self.assertEqual((c[i], type(c[i])), (a[i], type(a[i])))
        self.assertEqual([(type(v), v) for v in c], [(type(v), v) for v in a])
        self.assertEqual([(type(v), v) for v in c.tolist()], [(type(v), v) for v in a.tolist()])
        mask = np.arange(300) % 3 == 0
        for k in (slice(3, 40, 7), slice(None, None, -1), mask, np.array([5, 5, -2]), [1, 2], np.array([[1, 2], [3, 4]]),
                  slice(0, 0), None, ..., True, np.zeros(0, int), (4,)):
            self.assertEqual(plain(c[k]), plain(a[k]), k)
        for k in (300, -301, 1.5, "x", (1, 2), np.ones(4, bool)):
            with self.assertRaises(IndexError):
                a[k]
            with self.assertRaises(IndexError):
                c[k]
        for x in (a, c):
            with self.assertRaises(ValueError):
                x[0] = "y"

    def test_whole_array_and_its_count(self):
        a, c = self.a, self.c
        tagcolumn.stats.clear()
        for fn in (np.asarray, np.array, lambda x: np.asarray(x, dtype=str), lambda x: np.asarray(x, object),
                   lambda x: x.astype(str), lambda x: x.astype(object), lambda x: x == EDGE[8], lambda x: x != "",
                   lambda x: x < "b", lambda x: np.isin(x, EDGE[:4]), np.unique, lambda x: np.char.lower(np.asarray(x)),
                   lambda x: np.concatenate([x, x]), lambda x: np.r_[x, x[:2]], lambda x: EDGE[8] in x, fast.ucs4,
                   lambda x: np.ascontiguousarray(x), lambda x: x.reshape(2, -1), copy.copy, copy.deepcopy,
                   lambda x: pickle.loads(pickle.dumps(x)), lambda x: x.tobytes(), bool, hash, lambda x: x.nothing):
            self.assertEqual(outcome(fn, c), outcome(fn, a))
        self.assertIs(type(pickle.loads(pickle.dumps(c))), np.ndarray)
        self.assertEqual((np.asarray(c).flags.writeable, np.array(c).flags.writeable), (False, True))
        self.assertGreater(sum(n for n, _b in tagcolumn.stats.values()), 20)
        self.assertTrue(any(k.endswith("test_whole_array_and_its_count") or "<lambda>" in k for k in tagcolumn.stats))
        n = dict(tagcolumn.stats)
        c[3], c[:9], c.tolist(), list(c), len(c), c.flags.writeable, c.nbytes
        self.assertEqual(tagcolumn.stats, n, "rows make no whole array")

    def test_bytes_held(self):
        self.assertEqual(self.c.nbytes, self.c._codes.nbytes + self.c._off.nbytes + len(self.c._text))
        self.assertLess(self.c.nbytes * 20, self.a.nbytes)

    def test_not_a_column(self):
        for a in (np.zeros(3), np.zeros((2, 2), "<U3"), np.array(["a"], object), np.array(["ab"], ">U2"),
                  np.array([0x110000, 0], np.uint32).view("<U2"), None):
            self.assertIsNone(tagcolumn.Column.of(a))
        e = tagcolumn.Column.of(np.zeros(0, "<U7"))
        self.assertEqual((plain(np.asarray(e)), list(e)), (plain(np.zeros(0, "<U7")), []))
        s = np.array(["\ud800", "ok"])
        self.assertEqual(tagcolumn.Column.of(s).tolist(), s.tolist())


class Readers(unittest.TestCase):
    """Every reader of a map layer's tags, on both forms."""

    @classmethod
    def setUpClass(cls):
        cls.pairs = []
        for seed in (1, 2):
            f = layer(random.Random(seed))
            cls.pairs.append((f, lazy(f)))

    def both(self, name, fn, rows=False):
        """fn(layer[, row]) gives the same on both forms, read the lazy one, and made no whole array of it."""
        seen, results = 0, set()
        for f, g in self.pairs:
            tagcolumn.stats.clear()
            for x in (f, g):            # (no reader's memo left for the next: picnic's and shelters' is one)
                for k in [k for k in x.__dict__ if k.startswith("_")]:
                    del x.__dict__[k]
            for i in (range(len(f)) if rows else [None]):
                a = () if i is None else (i,)
                want = outcome(fn, f, *a)
                with reads() as n:
                    got = outcome(fn, g, *a)
                self.assertEqual(got, want, (name, i, f.attrs["tags"][i or 0]))
                self.assertFalse(isinstance(want, tuple) and want[0] == "raised", (name, want))
                seen += n[0]
                results.add(repr(want))
            self.assertEqual(tagcolumn.stats, {}, name)
        self.assertGreater(seen, 0, f"{name} read no tags: the fixture misses it")
        self.assertGreater(len(results), 1, f"{name}: one answer for every input")

    def test_by_row(self):
        for name, fn in (("areaprops._tags", areaprops._tags), ("areaprops._maybe", areaprops._maybe),
                         ("areaprops._is_water", areaprops._is_water), ("fences._tags", fences._tags),
                         ("genground._tags", genground._tags), ("golf._tags", golf._tags),
                         ("guardrails._osm_tags", guardrails._osm_tags),
                         ("guardrails._deck_level_hint", guardrails._deck_level_hint),
                         ("guardrails._is_two_sided", guardrails._is_two_sided), ("picnic._tags", picnic._tags),
                         ("riverlines.underground", riverlines.underground), ("shelters._tags", shelters._tags),
                         ("streetfront.tags_of", streetfront.tags_of), ("worldprops._tags_of", worldprops._tags_of),
                         ("travelboards.recreation_area", travelboards.recreation_area),
                         ("bus_tags (native)", fast._ef.bus_tags)):
            with self.subTest(name):
                self.both(name, fn, rows=True)

    def test_by_layer(self):
        md = lambda f: SimpleNamespace(cell=lambda key, layers=(), kind="": SimpleNamespace(     # noqa: E731
            layers={"infrastructure": f, "land_use": f}))
        deck = [(np.array([[-150., -150.], [0., 0.], [150., 150.]]), None, None)]
        wanted = {c: (lambda t: "a" in t) for c in CLASSES if c}
        flat = lambda *p: np.zeros(np.shape(p[0]) if len(p) > 1 else len(np.atleast_2d(p[0])))   # noqa: E731
        big = lambda fn: lambda f: fn(FRAME, [f], -128., -128.)  # noqa: E731
        tx, ty = 0, 0

        def tile_lines(f):
            props, wires = [], []
            return powerlines._tile_lines(FRAME, tx, ty, md(f), flat, props, wires, None), props, wires
        for name, fn in (
                ("golf._candidates", golf._candidates),
                ("natural.tags", lambda f: natural.tags(f, range(len(f)))),
                ("seacarve._sea_rows", seacarve.SeaCarver._sea_rows),
                ("bridgetypes.pylon_sites", lambda f: bridgetypes.pylon_sites(FRAME, [f], flat)),
                ("bridgetypes._osm_tagged", lambda f: bridgetypes._osm_tagged(FRAME, deck, [f], "colour", True)),
                ("bridgetypes._osm_outlines", lambda f: bridgetypes._osm_outlines(FRAME, deck, [f])),
                ("drivefeat.infra_points", lambda f: drivefeat.infra_points(md(f), [KEY], FRAME, CLASSES)),
                ("roadsigns.points", lambda f: roadsigns.points(FRAME, [f], wanted)),
                ("roadsigns.pois", lambda f: roadsigns.pois(FRAME, [f])),
                ("secrossings.nodes", lambda f: secrossings.nodes(FRAME, [f])),
                ("mappedpoles._records", lambda f: list(mappedpoles._records([f]))),
                ("buildings.garage_rings", big(buildings.garage_rings)),
                ("buildings.support_rings", big(buildings.support_rings)),
                ("buildings.tank_rings", big(buildings.tank_rings)),
                ("worldprops._board_rows", worldprops._board_rows),
                ("industry.power_plant_sound_rows",
                 lambda f: industry.power_plant_sound_rows(FRAME, tx, ty, md(f), flat)),
                ("powerlines._tile_lines", tile_lines)):
            with self.subTest(name):
                self.both(name, fn)

    def test_whole_column_readers(self):
        """development's label kernel takes the column whole (once a layer: its memo)."""
        got = []
        for f, g in self.pairs:
            tagcolumn.stats.clear()
            f.__dict__.pop("_development_bits", None), g.__dict__.pop("_development_bits", None)
            want = development._bits(f, "land_use")
            for _ in range(3):
                self.assertEqual(plain(development._bits(g, "land_use")), plain(want))
            self.assertEqual([n for n, _b in tagcolumn.stats.values()], [1], tagcolumn.stats)
            self.assertTrue(want.any(), "the fixture: a polygon labelled by its tags")

    def test_item_memo_by_identity(self):
        f = lazy(self.pairs[0][0])
        m = busstations._item_memo(f)
        self.assertIs(busstations._item_memo(f), m)
        f.attrs["tags"] = tagcolumn.Column.of(self.pairs[0][0].attrs["tags"])
        self.assertIsNot(busstations._item_memo(f), m)


class Stores(unittest.TestCase):
    """Layers through each store and copy: the bytes the array's layer gives."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.f = layer(random.Random(3))
        self.g = lazy(self.f)

    def same(self, a, b):
        a, b = (x.to_arrays("") if isinstance(x, mg.Features) else x for x in (a, b))
        self.assertEqual(list(a), list(b))
        self.assertEqual([plain(np.asarray(v)) for v in a.values()], [plain(np.asarray(v)) for v in b.values()])

    def test_layer_file_mirror_and_digest(self):
        fa, ga = self.f.to_arrays(""), self.g.to_arrays("")
        self.assertEqual(mapdata.digest_arrays(ga), mapdata.digest_arrays(fa))
        files = []
        for k, arrays in (("f", fa), ("g", ga)):
            p = os.path.join(self.tmp.name, k)
            mapdata._savez_deflated(p + ".npz", arrays, 1)
            with np.load(p + ".npz", allow_pickle=False) as z:
                self.same({n: z[n] for n in z.files}, fa)
            header, _size = mapdata._pack(p + ".bin", arrays)
            files.append((json.dumps(header), open(p + ".bin", "rb").read()))
            back = mapdata._unpack(p + ".bin", json.loads(json.dumps(header)))
            self.same(back, fa)
            self.assertIs(tagcolumn.lean(back), back, "a mapped file's column stays: no memory of ours")
            del back
        self.assertEqual(files[0], files[1])

    def test_archives_and_pickle(self):
        fa, ga = self.f.to_arrays(""), self.g.to_arrays("")
        cells = [cip.encode_cell(KEY, {"m:infrastructure": a}) for a in (fa, ga)]
        self.assertEqual(cells[0], cells[1])
        self.assertEqual(repr(bnwt._col(self.g.attrs["tags"])), repr(bnwt._col(self.f.attrs["tags"])))
        self.same(pickle.loads(pickle.dumps(self.g)), self.f)
        buf = io.BytesIO()
        np.savez(buf, **ga)
        self.same(dict(np.load(io.BytesIO(buf.getvalue()))), fa)

    def test_take_concat_from_arrays(self):
        keep = np.arange(len(self.f)) % 3 > 0
        self.same(mg.take(self.g, keep), mg.take(self.f, keep))
        b = layer(random.Random(4), 40)
        b.ids = mg.text_column(["z%06d" % i for i in range(40)])
        self.same(mg.concat(self.g, lazy(b)), mg.concat(self.f, b))
        del b.attrs["tags"]
        self.same(mg.concat(self.g, b), mg.concat(self.f, b))
        self.same(*(mg.Features.from_arrays("infrastructure", x.to_arrays(""), "") for x in (self.g, self.f)))

    def test_lean_frees_the_section_and_counts_what_is_held(self):
        cell = cip.encode_cell(KEY, {"m:infrastructure": self.f.to_arrays("")})
        wide = cip.decode_cell(KEY, cell)["m:infrastructure"]
        got = tagcolumn.lean(wide)
        self.assertIsInstance(got["attr.tags"], tagcolumn.Column)
        self.same(got, wide)
        self.assertEqual([k for k in got if k != "attr.tags" and
                          (got[k].flags.writeable, got[k].dtype, got[k].shape) !=
                          (wide[k].flags.writeable, wide[k].dtype, wide[k].shape)], [])
        roots = {id(tagcolumn._root(v)) for v in wide.values() if v.size}
        self.assertFalse([k for k, v in got.items() if k != "attr.tags" and v.size and id(tagcolumn._root(v)) in roots],
                         "a view of the section keeps all of it")
        held = sum(v.nbytes for v in got.values())
        self.assertLess(held * 3, sum(v.nbytes for v in wide.values()))
        self.assertEqual(mapdata._nbytes(got), int(held * 1.5) + 1024)
        import maprelease
        n = maprelease.held_bytes(SimpleNamespace(tags=got["attr.tags"]))
        self.assertTrue(got["attr.tags"].nbytes <= n < got["attr.tags"].nbytes + 2000)
        s = tagcolumn.lean(mapdata.StandIn(wide))
        self.assertIsInstance(s, mapdata.StandIn)
        small = {"attr.tags": np.array(["a"]), "x": np.zeros(2)}
        self.assertIs(tagcolumn.lean(small), small)

    def test_reader_keeps_and_counts_the_lean_section(self):
        cell = cip.encode_cell(KEY, {"m:infrastructure": self.f.to_arrays("")})
        sizes = []
        for on in (False, True):
            r = cip.Reader(self.tmp.name, None, "r", base="http://x", build="b")
            with mock.patch.object(tagcolumn, "ON", on), mock.patch.object(textcodes, "ON", False), \
                    mock.patch.object(r, "_cell_bytes", lambda k, kind: cell):
                got = r.one(KEY, "m:infrastructure")
                self.same(got, self.f)
                self.assertIs(r.one(KEY, "m:infrastructure"), got)
            self.assertIsInstance(got["attr.tags"], tagcolumn.Column if on else np.ndarray)
            self.assertEqual(r._dec_bytes, sum(v.nbytes for v in got.values()))
            sizes.append(r._dec_bytes)
        self.assertLess(sizes[1] * 3, sizes[0])


if __name__ == "__main__":
    unittest.main()
