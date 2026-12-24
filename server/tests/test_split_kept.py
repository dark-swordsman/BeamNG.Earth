"""BNGE_ROADS_SPLIT_KEPT (a fork experiment): a roads layer whose lane sections were split out is kept on disk like any
other and given back as it was made; off, or when what it was made from is not whole, it is not kept."""
import os
import shutil
import sys
import tempfile
import threading
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from test_lanesections import FRAME, merged  # noqa: E402  (first: it puts the server on the path)
import lanesections  # noqa: E402
import layerstats  # noqa: E402
import mapcells  # noqa: E402
import mapdata  # noqa: E402
import roadlayercache as rc  # noqa: E402

KEY, NEAR = mapcells.CellKey(14, 100, 200), "14/101/200"
VERS = {"lane_tags": "L1", "osm_tags": "W1"}


def flat(v):
    """v as a value two layers can be compared by: types, dtypes, bytes, order."""
    if isinstance(v, np.ndarray):
        return str(v.dtype), v.shape, [flat(x) for x in v.tolist()] if v.dtype.hasobject else v.tobytes()
    if isinstance(v, dict):
        return "dict", [(flat(k), flat(x)) for k, x in v.items()]
    if isinstance(v, (list, tuple)):
        return type(v).__name__, [flat(x) for x in v]
    return type(v).__name__, repr(v)


def content(f):
    return flat({"fields": {k: getattr(f, k) for k in rc.FIELDS if k not in ("attrs", "rules")}, "attrs": f.attrs,
                 "rules": {k: {c: getattr(r, c) for c in ("feature", "value", "start", "end")}
                           for k, r in f.rules.items()},
                 "state": {k: f.__dict__[k] for k in rc.STATE if k in f.__dict__}})


class SplitKeptTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        f = merged()
        f.__dict__.update(_osm_built="W1", _lanes_built="L1", _rail_nodes=[(0.001, 0.0, {"railway": "level_crossing"})])
        self.f = lanesections.split(f, FRAME)
        self.assertIn(lanesections.PROFILE, self.f.attrs, "the fixture must be split")
        self.md = md = object.__new__(mapdata.MapData)
        md._lock = threading.Lock()
        md._dec_dir = lambda key, layer: os.path.join(self.dir, "5.dec")
        self.stamps = {NEAR: "cip b1 " + NEAR}
        md._dec_stamp = lambda layer, cell: self.stamps.get(cell)
        md._tags_read = lambda name, key: True
        md._mirror_note = lambda n: None

    def store(self, *osm, ctx=((NEAR, True),)):
        self.md._dec_store(KEY, "roads", "k1", self.f, list(ctx), VERS, *osm)
        self.assertTrue(rc.flush(10))
        return self.md._dec_load(KEY, "roads", "k1")

    def test_off_it_is_not_kept(self):
        with mock.patch.object(layerstats, "ON", True), mock.patch.object(layerstats, "_unkept", {}):
            self.assertIsNone(self.store())
            self.assertEqual(layerstats._unkept, {"split": 1})

    def test_it_comes_back_as_it_was_made(self):
        want = content(self.f)
        got = self.store("W1")
        self.assertIsNotNone(got, "not kept")
        self.assertEqual(content(got), want)
        self.assertNotIn("_osm_built", got.__dict__)        # (as a split made here: its readers see no difference)
        self.stamps[NEAR] = "cip b2 " + NEAR
        self.assertIsNone(self.md._dec_load(KEY, "roads", "k1"), "a neighbour it read changed: made again")

    def test_not_from_what_is_not_whole(self):
        self.assertIsNone(self.store("layercake"))          # (road tags of another build than the run's)
        self.assertIsNone(self.store(None))
        self.assertIsNone(self.store("W1", ctx=[(NEAR, False)]))        # (a neighbour not read whole)
        self.assertIsNone(self.store("W1", ctx=[("14/99/200", True)]))  # (its file gone)

    def test_the_layers_own_mark_counts_first(self):
        self.f.__dict__["_osm_built"] = "layercake"
        self.assertIsNone(self.store("W1"))


if __name__ == "__main__":
    unittest.main()
