"""BNGE_CHAIN_SHARE: a chain solved by one process of a run is taken by the others, the very chain they would solve."""
import os
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import chainshare
import plancache
import revisit
import roads
import roadshape
import xproc
from test_geotiles import overpass
from test_roads import LAT, LON, M_LON, features


def hill(la, lo):
    e = (np.asarray(lo) - LON) * M_LON
    return 10.0 + np.maximum(0.0, 40.0 - np.abs(e) * 0.4)


def tunnel(width_class="residential", x1=100, x0=-300, ground_class=None):
    return features([[(-100, 0), (0, 0)], [(0, 0), (x1, 0)], [(x0, 0), (-100, 0)]],
                    [width_class] * 2 + [ground_class or width_class],
                    flags=[(0, "is_tunnel"), (1, "is_tunnel")], ids=["ta", "tb", "road"])


def crossing(x1=300):
    """The overpass and a second deck joined to nothing: two chains."""
    return features([[(-60, 0), (60, 0)], [(-300, 0), (-60, 0)], [(60, 0), (x1, 0)], [(0, -300), (0, 300)]],
                    ["secondary"] * 3 + ["primary"], flags=[(0, "is_bridge")], ids=["deck", "west", "east", "under"])


class MD:
    def __init__(self, v="r1"):
        self.v = v

    def versions(self):
        return {"map": self.v}


CASES = ((roads.BridgeProfiles, crossing, lambda la, lo: 20.0 + 0.01 * (np.asarray(lo) - LON) * M_LON, "bridge"),
         (roads.BridgeProfiles, overpass, lambda la, lo: np.full(np.shape(la), 12.5), "bridge"),
         (roads.TunnelProfiles, tunnel, hill, "tunnel"),
         (roads.TunnelProfiles, tunnel, lambda la, lo: np.full(np.shape(la), 10.0), "tunnel"))


class ChainShareTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in ([mock.patch.object(roadshape, n, False) for n in
                   ("DECKS", "SHEET", "SKEW", "PROFILE", "PROFILE_BUILT", "SURFACE_PROFILE")]
                  + [mock.patch.dict(os.environ, {plancache.RUN_ENV: "t1"}), mock.patch.object(revisit, "CACHE_DIR", tmp.name),
                     mock.patch.object(chainshare, "ON", True), mock.patch.object(chainshare, "CHECK", False),
                     mock.patch.object(chainshare, "_versions", [None, -1e9, None])]):
            p.start()
            self.addCleanup(p.stop)
        self.solved = 0

    def process(self, cls, f, elev, kind, share=("g",), md=None, setup=None):
        """A new process's store after it built every part of f: (what it holds, how many chains it solved)."""
        solves = []

        def solve(st, comp, pool, ground, **k):
            solves.append(tuple(comp))
            return cls._solve(st, comp, pool, ground, **k)
        sub = type(cls.__name__, (cls,), {"_solve": solve})
        cs = roads.ChainStore(sub, lambda key: f, elev, setup)
        cs.share = None if share is None else (share, md or MD())
        st = cs.store_at(LAT, LON)
        todo = [((str(f.ids[i]), j), f, i) for i in range(len(f)) for j, _r in
                roads._keyed(cls.keys_of, cls.parts_of, f, i) if cls.specs_of(f)[i] is not None]
        self.assertTrue(todo)
        with revisit.scope() as b:
            parts = roads.BridgeProfiles.parts_todo(st, todo)
        held = {n: getattr(st, n, None) for n in ("piers", "trusses", "depth", "sections", "heights", "ups", "caps",
                                                 "mouths", "open", "_drowned", "_subsea", "_boxed", "approaches", "_pins")}
        got = chainshare.dumps([[(p[0], *p[2:]) for p in parts], held, st.short if hasattr(st, "short") else {}])
        return got, [repr(p[1]) for p in parts], solves, b

    def test_the_next_process_holds_the_chain_it_would_have_solved(self):
        for n, (cls, make, elev, kind) in enumerate(CASES):
            with self.subTest(case=n), mock.patch.dict(os.environ, {plancache.RUN_ENV: f"case{n}"}):
                with mock.patch.object(chainshare, "ON", False):
                    alone = self.process(cls, make(), elev, kind)
                first = self.process(cls, make(), elev, kind)
                second = self.process(cls, make(), elev, kind)
                self.assertTrue(alone[2])
                self.assertEqual(alone[:2], first[:2])
                self.assertEqual(alone[:2], second[:2])
                self.assertEqual((len(first[2]), len(second[2])), (len(alone[2]), 0))

    def test_what_changed_is_solved_again(self):
        cls, make, elev, kind = CASES[2]
        self.process(cls, make(), elev, kind)
        wet = mock.Mock(side_effect=lambda la, lo: np.zeros(np.shape(la)))
        for name, args in (("a wider road", dict(f=tunnel("primary"))), ("a longer line", dict(f=tunnel(x1=101))),
                           ("a longer ground road", dict(f=tunnel(x0=-301))),
                           ("a wider ground road", dict(f=tunnel(ground_class="primary"))),
                           ("another ground", dict(share=("h",))), ("another map release", dict(md=MD("r2"))),
                           ("water known", dict(setup=lambda t: setattr(t, "wet", wet))),
                           ("a ground no other process has", dict(share=None))):
            with self.subTest(name):
                chainshare._versions[:] = [None, -1e9, None]
                f = args.pop("f", make())
                with mock.patch.object(chainshare, "ON", False):
                    alone = self.process(cls, f, elev, kind, **args)
                got = self.process(cls, f, elev, kind, **args)
                self.assertTrue(got[2], "solved, not taken")
                self.assertEqual(got[:2], alone[:2])

    def test_another_run_reads_nothing_of_this_one(self):
        cls, make, elev, kind = CASES[0]
        self.process(cls, make(), elev, kind)
        with mock.patch.dict(os.environ, {plancache.RUN_ENV: "t2"}):
            self.assertTrue(self.process(cls, make(), elev, kind)[2])
        with mock.patch.dict(os.environ):
            del os.environ[plancache.RUN_ENV]
            self.assertIsNone(chainshare.folder(MD()))
            self.assertTrue(self.process(cls, make(), elev, kind)[2])

    def test_a_short_solve_is_no_other_process_s(self):
        for lidar in (False, True):
            cls, make, elev, kind = CASES[2]

            def short(la, lo):
                revisit.fault(lidar=True) if lidar else revisit.fault()
                return elev(la, lo)
            with mock.patch.dict(os.environ, {plancache.RUN_ENV: f"s{lidar}"}):
                self.assertFalse(self.process(cls, make(), short, kind)[3].complete)
                again = self.process(cls, make(), elev, kind)
                self.assertTrue(again[2] and again[3].complete)

    def test_a_damaged_file_is_solved_again(self):
        cls, make, elev, kind = CASES[0]
        first = self.process(cls, make(), elev, kind)
        files = [os.path.join(d, f) for d, _s, fs in os.walk(revisit.CACHE_DIR) for f in fs if f.endswith(".chain")]
        self.assertEqual(len(files), len(first[2]))
        for cut in (lambda b: b[:-3], lambda b: b[:60] + bytes([b[60] ^ 1]) + b[61:], lambda b: b""):
            for p in files:
                with open(p, "rb") as fh:
                    b = fh.read()
                with open(p, "wb") as fh:
                    fh.write(cut(b))
            got = self.process(cls, make(), elev, kind)
            self.assertEqual((got[:2], len(got[2])), (first[:2], len(first[2])))
        self.assertFalse([1 for d, _s, fs in os.walk(revisit.CACHE_DIR) for f in fs if f.endswith((".tmp", ".lock"))])

    def test_a_holder_that_never_ends_is_not_waited_for_long(self):
        cls, make, elev, kind = CASES[0]
        with mock.patch.object(xproc, "once", return_value=(None, False)) as once:     # (its wait ran out)
            got = self.process(cls, make(), elev, kind)
        self.assertTrue(got[2])
        self.assertEqual({c.args[2] for c in once.call_args_list}, {chainshare.WAIT_S})
        with mock.patch.object(xproc, "once", return_value=(None, False)) as once, \
                mock.patch.object(xproc, "holds_none", return_value=False):
            self.process(cls, make(), elev, kind, share=("h",))
        self.assertEqual({c.args[2] for c in once.call_args_list}, {chainshare.HELD_WAIT_S})

    def test_an_error_in_the_solve_lets_the_claim_go(self):
        cls, make, _elev, kind = CASES[2]
        with mock.patch.object(roads.TunnelProfiles, "_solve", side_effect=ValueError("x")):
            try:
                self.process(cls, make(), hill, kind)
            except ValueError:
                pass
        self.assertTrue(xproc.holds_none())
        self.assertTrue(self.process(cls, make(), hill, kind)[2])

    def test_check_says_a_difference(self):
        cls, make, elev, kind = CASES[2]
        self.process(cls, make(), elev, kind)
        with mock.patch.object(chainshare, "CHECK", True):
            n = chainshare.stats["differ"]
            self.assertTrue(self.process(cls, make(), elev, kind)[2], "solved all the same")
            self.assertEqual(chainshare.stats["differ"], n)
            with self.assertLogs("earthd.chainshare", "WARNING"):
                self.process(cls, make(), lambda la, lo: hill(la, lo) + 1.0, kind)


class FormTest(unittest.TestCase):
    def test_values_come_back_as_they_were(self):
        vals = [None, True, 1, 10 ** 30, -0.0, float("nan"), float("inf"), 0.1, "é", np.float64(0.3), np.bool_(True),
                np.int64(5), (), [], {}, set(), (1, [2.5, ("a", 0)], {("f", 1): np.arange(6.).reshape(2, 3), 3: None}),
                {"a", "b"}, frozenset({("x", 0)}), np.zeros((0, 2)), np.array([[1, 2]], np.int32), np.array([-0.0, np.nan]),
                np.asfortranarray(np.arange(6.).reshape(2, 3)), np.arange(8.)[::2], np.array(3.5)]
        got = chainshare.loads(chainshare.dumps(vals))
        self.assertEqual([type(a) for a in got], [type(a) for a in vals])
        for a, b in zip(got, vals):
            if isinstance(b, np.ndarray):
                self.assertEqual((a.dtype, a.shape, a.tobytes()), (b.dtype, b.shape, b.tobytes()))
                self.assertTrue(a.flags.writeable)
            else:
                self.assertEqual(repr(a) if not isinstance(b, (set, frozenset)) else a,
                                 repr(b) if not isinstance(b, (set, frozenset)) else b)
        for bad in (object(), np.array([None]), [lambda: 0], np.zeros(2).view(roads._ShapedLine)):
            with self.assertRaises(chainshare.Unshared):
                chainshare.dumps(bad)

    def test_the_key_tells_values_apart(self):
        import hashlib

        def h(v):
            d = hashlib.sha256()
            chainshare._feed(d, v)
            return d.digest()
        vals = [1, 1.0, "1", True, None, [1], (1, 2), [[1], 2], [1, [2]], ["ab", "c"], ["a", "bc"], 0.0, -0.0,
                np.zeros(2), np.zeros((2, 1)), np.zeros(2, np.float32), {1: 2}, {2: 1}, [np.zeros(1), np.zeros(1)]]
        self.assertEqual(len({h(v) for v in vals}), len(vals))
        with self.assertRaises(chainshare.Unshared):
            h(object())


class GroundTest(unittest.TestCase):
    def test_which_ground_is_shared(self):
        """blockworker._chain_share: tiles and terrain blocks alike for the tunnels, a block's not for the bridges (its
        store's come from tiles only), the zoom and the plans told apart, nothing for any other ground or store."""
        import blockworker
        from types import SimpleNamespace as NS
        md, ps, g = object(), NS(), object()
        ps.md = md
        tile, bare = NS(tag=("tile", 16, id(g))), NS(tag=("tile", 16, id(None)))
        block, other = NS(share=("block", 16, True)), NS(tag=("tile", 15, id(g)))

        def of(name, elev):
            return blockworker._chain_share(name, elev, ps)
        self.assertEqual(of("tunnels", tile), (("tunnels", 16, True), md))
        self.assertEqual(of("tunnels", block), of("tunnels", tile))
        self.assertEqual(len({of("tunnels", e)[0] for e in (tile, bare, other)} | {of("bridges", tile)[0]}), 4)
        for name, elev in (("bridges", block), ("nav_bridges", tile), ("tunnels", None), ("tunnels", lambda la, lo: 0.),
                           ("bridges", NS(tag="nav"))):
            self.assertIsNone(of(name, elev))


if __name__ == "__main__":
    unittest.main()
