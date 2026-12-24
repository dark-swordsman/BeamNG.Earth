"""BNGE_PLACES_BUS (a fork experiment): the bus stations' layout from the few places rows it can use is the layout from
the whole places layer."""
import os
import sys
import threading
import unittest
from collections import OrderedDict

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import busstations as bs
import mapcells
import mapdata
import mapgeom as mg
from test_gasstations import FRAME, feats

SEEDS = (((0.0, 0.0), "Central Bus Station"), ((400.0, 0.0), "East Bus Station"))
PLACES = [("p0", (10.0, 5.0), {"taxonomy": "bus_station", "name": "Central", "height": 3.0}),
          ("p1", (12.0, 5.0), {"taxonomy": "cafe", "name": "Cafe"}),
          ("p2", (420.0, 5.0), {"taxonomy": " bus_station ", "name": "East"}),        # (attr() strips)
          ("p3", (15.0, 5.0), {"taxonomy": "Bus_Station", "name": "case"}),           # (and does not lower)
          ("p4", (16.0, 5.0), {"taxonomy": "", "basic_category": "bus_station"}),
          ("p5", (5000.0, 5.0), {"taxonomy": "bus_station", "name": "far"}),
          ("p6", (18.0, 5.0), {"taxonomy": "museum", "name": "first of its id"}),
          ("p6", (20.0, 5.0), {"taxonomy": "bus_station", "name": "second of its id"})]


def layers(text):
    f = feats("places", PLACES, mg.POINT)
    if text:            # (fixed-width text, as the cell archive's)
        f.attrs = {k: v if k == "height" else np.array([str(x) for x in v]) for k, v in f.attrs.items()}
    f.__dict__["_development_pois"] = np.zeros(0, np.int64)
    infra = feats("infrastructure", [(f"i{i}", xy, {"class": "bus_station", "subtype": "transit", "name": n})
                                     for i, (xy, n) in enumerate(SEEDS)], mg.POINT)
    box = np.array([(-30, -20), (30, -20), (30, 20), (-30, 20), (-30, -20)], float) + (0.0, 45.0)
    blds = feats("buildings", [("b0", box, {"class": "transportation", "subtype": "transportation"})], mg.POLYGON)
    return {"places": f, "infrastructure": infra, "buildings": blds, "roads": None, "land_use": None}


def map_data(got):
    md = object.__new__(mapdata.MapData)
    md._mem, md._mem_lock = OrderedDict(), threading.Lock()
    md._slim, md._slim_bytes = OrderedDict(), 0
    md._slim_locks = [threading.Lock() for _ in range(16)]
    md.asked = []
    md._decoded_layer = lambda key, layer, *_a, **_k: ((got[layer], {}, 0), True, 0.0)

    def cells(keys, names, kind="demand"):
        md.asked.append(tuple(names))
        return [mapdata.CellData(k, None, None, None, {}, {n: got[n] for n in names}) for k in keys]
    md.cells = cells
    return md


def plain(v):
    if isinstance(v, np.ndarray):
        return v.shape, str(v.dtype), v.tobytes()
    if isinstance(v, dict):
        return {k: plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [plain(x) for x in v]
    if isinstance(v, (set, frozenset)):
        return sorted(map(str, v))
    return v


class PlacesBusTest(unittest.TestCase):
    def setUp(self):
        self.was = mapdata.PLACES_BUS

    def tearDown(self):
        mapdata.PLACES_BUS = self.was
        bs._memo.clear()

    def stations(self, on, got, xy):
        mapdata.PLACES_BUS = on
        bs._memo.clear()
        la, lo, _ = FRAME.enu_to_geodetic(np.array([xy[0]]), np.array([xy[1]]), np.zeros(1))
        # one cell whatever the group's square touches: the fake has the same layers in each
        md = map_data(got)
        out = bs._group_stations(md, FRAME, ((float(lo[0]), float(la[0])),))
        return [plain(vars(st)) if hasattr(st, "__dict__") else plain({k: getattr(st, k) for k in st.__slots__})
                for st in out], md

    def test_the_same_stations(self):
        for text in (False, True):
            for xy, _n in SEEDS:
                with self.subTest(text=text, xy=xy):
                    want, whole = self.stations(False, layers(text), xy)
                    got, md = self.stations(True, layers(text), xy)
                    self.assertTrue(want, "the fixture has no station: the test compares nothing")
                    self.assertTrue(any("place" in str(s["evidence"]) for s in want), "no place counted")
                    self.assertEqual(got, want)
                    self.assertIn("places", whole.asked[0])
                    self.assertNotIn("places", md.asked[0])

    def test_the_rows_kept(self):
        for text in (False, True):
            cut = mapdata.bus_places_of(layers(text)["places"])
            self.assertEqual(list(cut.ids), ["p0", "p2", "p5", "p6", "p6"])
            self.assertEqual([str(v) for v in cut.attrs["name"]],
                             ["Central", "East", "far", "first of its id", "second of its id"])
        self.assertIsNone(mapdata.bus_places_of(None))
        none = feats("places", [("p", (0.0, 0.0), {"name": "x"})], mg.POINT)
        self.assertEqual(len(mapdata.bus_places_of(none)), 0)

    def test_one_decode_and_counted(self):
        mapdata.PLACES_BUS = True
        md, n = map_data(layers(True)), []
        real = md._decoded_layer
        md._decoded_layer = lambda *a, **k: (n.append(1), real(*a, **k))[1]
        key = mapcells.cell_of(40.44, -80.0)
        cut = md.places_bus(key)
        md.places_slim(key)
        self.assertIs(md.places_bus(key), cut)
        self.assertEqual(len(n), 1)
        self.assertGreater(md._slim_bytes, cut.lonlat.nbytes + sum(v.nbytes for v in cut.attrs.values()))

    def test_a_layer_kept_whole_by_the_slim(self):
        mapdata.PLACES_BUS = True
        got = layers(True)
        f = got["places"]
        f.__dict__["_ev_candidates"], f.__dict__["_fuel_candidates"] = [], [(0, None, 1.0, "", "", "", "")]
        f.coord_off = np.zeros_like(f.coord_off)        # (rows without a point: slim_places gives the layer itself)
        md = map_data(got)
        key = mapcells.cell_of(40.44, -80.0)
        self.assertIs(md.places_slim(key), f)
        self.assertEqual(list(md.places_bus(key).ids), ["p0", "p2", "p5", "p6", "p6"])


if __name__ == "__main__":
    unittest.main()
