"""textcodes.Text (fork experiment BNGE_TEXT_CODES): every text column of a map layer as its distinct texts in order and a
code a row. It runs tagcolumn's own tests on Text (the same readers over layers with every text column coded), and
what Text answers from its codes against numpy's array."""
import copy
import json
import os
import random
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cip  # noqa: E402
import mapdata  # noqa: E402
import mapgeom as mg  # noqa: E402
import roadlayercache  # noqa: E402
import tagcolumn  # noqa: E402
import textcodes  # noqa: E402
import test_tagcolumn as base  # noqa: E402

plain, outcome = base.plain, base.outcome


def setUpModule():
    if textcodes._Rows is None:
        raise unittest.SkipTest("the kernel in use has no TextRows (textrows.rs)")


def coded(f):
    """f with every text column a Text, whatever its size (its own memos)."""
    out = copy.copy(f)
    out.__dict__ = {k: v for k, v in f.__dict__.items() if not k.startswith("_")}
    of = lambda v: textcodes.Text.of(v) if v.dtype.kind == "U" else v  # noqa: E731
    out.ids, out.attrs = of(f.ids), {k: of(v) for k, v in f.attrs.items()}
    out.rules = {k: mg.RuleTable(r.feature, of(r.value), r.start, r.end) for k, r in f.rules.items()}
    return out


class Rows(unittest.TestCase):
    def setUp(self):
        rng = random.Random(9)
        self.pairs = []
        for vals in (base.texts(rng, 400), base.CLASSES * 9, ["%08x-é" % rng.randrange(9000) for _ in range(4000)],
                     ["x%03d" % (i % 256) for i in range(600)], ["%06d" % i for i in range(70000)], [""] * 5,
                     ["\ud800", "ok", "\uffff", "\U00010000", "\ue000"]):
            a = np.array(vals)
            a.setflags(write=False)
            self.pairs.append((a, textcodes.Text.of(a)))

    def test_rows_and_whole(self):
        for a, c in self.pairs:
            self.assertEqual(plain(np.asarray(c)), plain(a))
            self.assertEqual(c.tolist(), a.tolist())
            for i in (0, -1, len(a) // 2, np.uint8(3), np.int64(1)):
                self.assertEqual((c[i], type(c[i])), (a[i], type(a[i])))
            for k in (slice(1, 9, 2), np.arange(len(a)) % 7 == 0, np.array([3, 3, -1]), [0, 2]):
                self.assertEqual(plain(c[k]), plain(a[k]))
            self.assertRaises(IndexError, lambda: c[len(a)])

    def test_order_and_compare_from_codes(self):
        rng = random.Random(3)
        for a, c in self.pairs:
            self.assertEqual(plain(np.argsort(c._codes, kind="stable")), plain(np.argsort(a, kind="stable")))
            asked = [str(a[rng.randrange(len(a))]) for _ in range(12)] + \
                ["", "nothing", "zzzz", "\0", str(a[0]) + "\0", str(a[0]) + "x", "\U0010ffff"]
            asked += [np.str_(v) for v in asked]
            tagcolumn.stats.clear()
            got = [(plain(c == v), plain(c != v), plain(np.isin(c, [v, "stop"])), plain(np.isin(c, (v,)))) for v in asked]
            self.assertEqual(tagcolumn.stats, {}, "no whole array")
            self.assertEqual(got, [(plain(a == v), plain(a != v), plain(np.isin(a, [v, "stop"])), plain(np.isin(a, (v,))))
                                   for v in asked])
            for x in (["a", 1], np.array(["stop", ""]), [], {"stop"}):
                self.assertEqual(plain(np.isin(c, x)), plain(np.isin(a, x)))
            self.assertEqual(plain(np.isin(c, ["stop"], invert=True)), plain(np.isin(a, ["stop"], invert=True)))

    def test_search(self):
        rng = random.Random(4)
        for a, _c in self.pairs:
            s = np.sort(a)
            c = textcodes.Text.of(s)
            for v in [str(s[rng.randrange(len(s))]) for _ in range(20)] + ["", "nothing", "\U0010ffff", "x1", "zz"]:
                for side in ("left", "right"):
                    self.assertEqual(int(np.searchsorted(c, v, side)), int(np.searchsorted(s, v, side)), (v, side))
                    self.assertEqual(int(c.searchsorted(v, side=side)), int(s.searchsorted(v, side=side)))
            self.assertEqual(plain(np.searchsorted(c, s[:5])), plain(np.searchsorted(s, s[:5])))

    def test_numpy_functions_get_the_array(self):
        for a, c in self.pairs:
            for fn in (np.unique, lambda x: np.unique(x, return_index=True), lambda x: np.concatenate([x, x]),
                       lambda x: np.r_[x, x[:2]], lambda x: np.where(np.arange(len(x)) % 2 == 0, x, "q"),
                       lambda x: np.char.strip(x), lambda x: np.argsort(x), lambda x: x.astype(object),
                       lambda x: x.astype(str), lambda x: x.astype("<U3"), lambda x: x == x[::-1], lambda x: x[::-1] == x,
                       lambda x: x < "b", lambda x: x == 3, lambda x: "stop" in x, copy.copy, copy.deepcopy, lambda x: x.copy(),
                       lambda x: np.array(x, object), lambda x: x.nothing, hash):
                got = outcome(lambda: np.asarray(fn(c)) if isinstance(fn(c), textcodes.Text) else fn(c))
                self.assertEqual(got, outcome(fn, a))

    def test_keys(self):
        for a, c in self.pairs:
            k = c.keys()
            self.assertEqual((k.shape, k.dtype), ((len(a), 1), np.dtype(np.uint32)))
            self.assertEqual(plain(k[:, 0] == 0), plain(a == ""))
            self.assertEqual(plain(np.unique(k, return_inverse=True)[1].ravel()), plain(np.unique(a, return_inverse=True)[1].ravel()))

    def test_not_worth_it(self):
        ids = np.array(["%040x" % i for i in range(2000)])
        self.assertIsInstance(textcodes.code(ids), textcodes.Text)
        short = np.array(["%04d" % i for i in range(3000)])
        self.assertIs(textcodes.code(short), short)
        few = np.array(["a", "b"])
        self.assertIs(textcodes.code(few), few)
        n = np.zeros(4)
        self.assertIs(textcodes.code(n), n)


class ReadersOfAll(base.Readers):
    """tagcolumn's readers, every text column coded; they may ask for a whole column besides the tags."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.pairs = [(f, coded(f)) for f, _g in cls.pairs]

    def both(self, name, fn, rows=False):
        for f, g in self.pairs:
            for x in (f, g):
                for k in [k for k in x.__dict__ if k.startswith("_")]:
                    del x.__dict__[k]
            for i in (range(len(f)) if rows else [None]):
                a = () if i is None else (i,)
                self.assertEqual(outcome(fn, g, *a), outcome(fn, f, *a), (name, i))

    test_item_memo_by_identity = None

    def test_whole_column_readers(self):
        import development
        for f, g in self.pairs:
            f.__dict__.pop("_development_bits", None), g.__dict__.pop("_development_bits", None)
            self.assertEqual(plain(development._bits(g, "land_use")), plain(development._bits(f, "land_use")))


class StoresOfAll(base.Stores):
    def setUp(self):
        super().setUp()
        self.g = coded(self.f)

    test_reader_keeps_and_counts_the_lean_section = None

    def test_lean_frees_the_section_and_counts_what_is_held(self):
        wide = cip.decode_cell(base.KEY, cip.encode_cell(base.KEY, {"m:infrastructure": self.f.to_arrays("")}))["m:infrastructure"]
        got = textcodes.lean(wide)
        self.assertGreater(sum(isinstance(v, textcodes.Text) for v in got.values()), 3)
        self.same(got, wide)
        roots = {id(tagcolumn._root(v)) for v in wide.values() if v.size}
        self.assertFalse([k for k, v in got.items() if isinstance(v, np.ndarray) and v.size and id(tagcolumn._root(v)) in roots])
        small = {"a": np.array(["a"]), "x": np.zeros(2)}
        self.assertIs(textcodes.lean(small), small)
        self.assertIsInstance(textcodes.lean(mapdata.StandIn(wide)), mapdata.StandIn)

    def roads(self):
        f = base.layer(random.Random(8), 700, "roads")
        n = len(f)
        rows = np.arange(0, n, 2)
        f.rules["connectors"] = mg.RuleTable(rows.astype(np.int32), mg.text_column(["%036x" % (i // 3) for i in rows]),
                                             np.zeros(len(rows), np.float32), np.ones(len(rows), np.float32))
        f.rules["speed"] = mg.RuleTable(rows.astype(np.int32), rows.astype(np.float32), np.zeros(len(rows), np.float32),
                                        np.ones(len(rows), np.float32))
        f.attrs["joined"] = np.array([None, "x", 3] * (n // 3) + [None] * (n % 3), object)
        return f

    def test_roads_file(self):
        """The same layer back from the shared (mapped) and the packed file, coded and not."""
        f = self.roads()
        for shared in (False, True):
            for on in (False, True):
                with self.subTest(shared=shared, on=on), mock.patch.object(mapdata, "SHARED_LAYERS", shared), \
                        mock.patch.object(textcodes, "ON", on):
                    g = textcodes.layer(copy.deepcopy(f)) if on else f
                    d = os.path.join(self.tmp.name, f"{shared}{on}.dec")
                    want = roadlayercache.key("c", 1, 2, 3, 4, 5)
                    self.assertGreater(roadlayercache.store(d, want, g, []), 0)
                    got = roadlayercache.load(d, want, lambda c: None)
                    self.same({k: v for k, v in got.to_arrays("").items() if k != "attr.joined"},
                              {k: v for k, v in f.to_arrays("").items() if k != "attr.joined"})
                    self.assertEqual(got.attrs["joined"].tolist(), f.attrs["joined"].tolist())
                    self.assertIsInstance(got.rules["connectors"].value, textcodes.Text if on else np.ndarray)
                    if shared:
                        own, mapped = mapdata._shared_nbytes(got)
                        self.assertLess(own, 40000)
                        sizes = self.__dict__.setdefault("sizes", {})
                        sizes[on] = mapped
        self.assertLess(self.sizes[True] * 3, self.sizes[False])

    def test_keys_differ(self):
        got = set()
        for shared in (False, True):
            for on in (False, True):
                with mock.patch.object(mapdata, "SHARED_LAYERS", shared), mock.patch.object(textcodes, "ON", on):
                    got.add(roadlayercache.key("c", 1, 2, 3, 4, 5))
        self.assertEqual(len(got), 4)

    def test_damaged(self):
        a, c = textcodes.parts({"x": textcodes.Text.of(np.array(["aa", "b"] * 9))})
        a = json.loads(json.dumps({k: v.tolist() for k, v in a.items()}))
        a = {k: np.array(v, np.uint8 if k != "x~o" else np.uint32) for k, v in a.items()}
        self.assertEqual(textcodes.joined(a, c)["x"].tolist(), ["aa", "b"] * 9)
        for k, v in (("x~c", np.array([0, 9], np.uint8)), ("x~o", np.array([0, 2, 9], np.uint32))):
            with self.assertRaises(ValueError):
                textcodes.joined(dict(a, **{k: v}), c)


del base.Readers, base.Stores, base.Array         # (run by test_tagcolumn itself)

if __name__ == "__main__":
    unittest.main()
