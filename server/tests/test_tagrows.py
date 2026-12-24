"""BNGE_TAG_ROWS: the rows kept per layer give the props the loops over every row gave, and follow a changed column."""
import json
import os
import sys
import unittest
import unittest.mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import fences
import gasstations
import geodesy
import guardrails
import mapcells
import mapgeom
import shelters
import tagrows
import worldprops

FRAME = geodesy.EnuFrame(39.28, -76.59, 0.0)
CLASSES = ["fence", "wall", "noise_barrier", "guard_rail", "jersey_barrier", "bridge", "bus_stop", "", "gate", "Fence "]
TAGS = [None, "", "nan", "null", "[1]", "{bad", '{"barrier": "fence", "fence_type": "chain_link"}',
        '{"barrier": "Guard_Rail"}', '{"barrier": "guard_rail", "material": "concrete"}', '{"wall": "noise_barrier"}',
        '{"amenity": "shelter", "shelter_type": "public_transport"}', '{"highway": "bus_stop", "shelter": "no"}',
        '{"highway": "bus_stop"}', '{"Advertising": "BillBoard"}', '{"\\u0061dvertising": "billboard"}',
        '{"advertising": "column"}', '{"advertising ": " billboard "}', '{"name": "advertising"}']


def layer(rng, n, name="infrastructure", classes=CLASSES, tags=TAGS):
    kind, part, ring, coord, pts = [], [0], [0], [0], []
    for _ in range(n):
        k = int(rng.choice([mapgeom.POINT, mapgeom.LINE, mapgeom.POLYGON]))
        at = rng.uniform(-60, 160, 2)
        if k == mapgeom.POINT:
            xy = at[None]
        elif k == mapgeom.LINE:
            xy = at + np.cumsum(rng.normal(0, 12, (int(rng.integers(2, 6)), 2)), axis=0)
        else:
            xy = at + np.array([[0, 0], [9, 0], [9, 7], [0, 7], [0, 0.0]])
        kind.append(k)
        pts.append(xy)
        coord.append(coord[-1] + len(xy))
        ring.append(ring[-1] + 1)
        part.append(part[-1] + 1)
    xy = np.concatenate(pts)
    la, lo, _ = FRAME.enu_to_geodetic(xy[:, 0], xy[:, 1], np.zeros(len(xy)))
    ids = np.array([f"f{int(rng.integers(n))}" for _ in range(n)])         # (some ids twice: the first one drawn)
    return mapgeom.Features(
        layer=name, ids=ids, kind=np.array(kind, np.uint8), part_off=np.arange(n + 1, dtype=np.int64),
        ring_off=np.arange(n + 1, dtype=np.int64), coord_off=np.array(coord, np.int64), lonlat=np.column_stack((lo, la)),
        attrs={"class": np.array([classes[int(rng.integers(len(classes)))] for _ in range(n)]),
               "subtype": np.array([str(rng.choice(["barrier", "x"])) for _ in range(n)]),
               "tags": np.array([tags[int(rng.integers(len(tags)))] for _ in range(n)], object)})


def both(fn):
    was, got = tagrows.ON, []
    try:
        for on in (False, True, True):          # (made, then kept)
            tagrows.ON = on
            got.append(fn())
    finally:
        tagrows.ON = was
    return got


def both_near(fn):
    was, got = tagrows.NEAR_ON, []
    try:
        for on in (False, True):
            tagrows.NEAR_ON = on
            got.append(fn())
    finally:
        tagrows.NEAR_ON = was
    return got


class Map:
    """A map of three cells' layers, some ids in two of them."""

    def __init__(self, seed):
        self.seed, self.kept = seed, {}

    def cell(self, key, layers=(), kind=None):
        n = (key.x + 2 * key.y) % 3
        out = {}
        for name in layers:
            k = (name, n)
            if k not in self.kept:
                rng = np.random.default_rng((self.seed, n, len(name)))
                f = layer(rng, 70, name, WORLD.get(name, CLASSES), LAMPS + TAGS)
                f.attrs["src_record"] = np.array([f"n{int(rng.integers(1, 500))}@1" for _ in range(70)])
                if name in ("land_use", "buildings"):      # (yards and barns of a size to be drawn)
                    c = f.lonlat[f.coord_off[:-1]]
                    f.lonlat[:] = np.repeat(c, np.diff(f.coord_off), 0) + (
                        f.lonlat - np.repeat(c, np.diff(f.coord_off), 0)) * (float(rng.uniform(2, 7)) if name == "land_use" else 1.4)
                self.kept[k] = f
            out[name] = self.kept[k]
        return type("Cell", (), {"layers": out})()


WORLD = {"infrastructure": ["street_lamp", "communication_tower", "water_tower", "bench", "bollard", "waste_basket",
                            "picnic_table", ""],
         "land_use": ["industrial", "port", "park", "commercial", "depot"], "buildings": ["barn", "house", "farm"],
         "roads": ["residential", "primary", "footway"]}
LAMPS = ['{"highway": "street_lamp"}', '{"highway": "residential", "layer": "1"}', '{"leisure": "picnic_table"}',
         '{"leisure": "park"}', '{"amenity": "bbq"}']


def elev(la, lo):
    return np.full(np.shape(la), 5.0)


class Same(unittest.TestCase):
    def same(self, name, make, least):
        some = 0
        for seed in range(40):
            f = layer(np.random.default_rng(seed), 60)
            for box in ((0., 0., 100., 100.), (-100., -50., 0., 60.)):
                a, b, c = both(lambda: make(f, box))
                self.assertEqual(repr(a), repr(b), (name, seed))
                self.assertEqual(repr(a), repr(c), (name, seed))
                some += len(a)
        self.assertGreater(some, least, name)

    def test_fences(self):
        self.same("fences", lambda f, box: fences.rows(FRAME, lambda k: f, box, elev), 50)

    def test_guardrails(self):
        self.same("guardrails", lambda f, box: guardrails._mapped_forest_rows(FRAME, lambda k: f, box, elev), 50)

    def test_kinds(self):
        for seed in range(30):
            f = layer(np.random.default_rng(seed), 80)
            every = range(len(f))
            self.assertEqual(tagrows.rows(f, "s", ("class", "tags"), shelters.is_shelter),
                             [i for i in every if shelters.is_shelter(f, i)])
            kept = set(tagrows.rows(f, "b", ("class", "subtype", "tags"), guardrails._barrier_row))
            self.assertEqual(kept, {i for i in every if f.kind[i] == mapgeom.LINE and guardrails._barrier_kind(f, i)})
            kept = set(tagrows.rows(f, "f", ("class", "tags"), fences._fence_row))
            for i in every:
                if f.kind[i] != mapgeom.POINT and fences.kind_of(f, i):
                    self.assertIn(i, kept)

    def test_billboards(self):
        some = 0
        for seed in range(40):
            a, b, _ = both(lambda: worldprops._board_rows(layer(np.random.default_rng(seed), 80)))
            self.assertEqual(a, b)
            some += len(a)
        self.assertGreater(some, 50)        # (the escaped and the upper case spellings too)

    def test_drive_lines(self):
        some = 0
        for seed in range(30):
            rng = np.random.default_rng(seed)
            cells = [layer(rng, 50, "roads", ["residential", "primary", "service", "footway", "motorway"], [None])
                     for _ in range(3)] + [None]
            for _ in range(6):
                x, y, r = *rng.uniform(-50, 150, 2), float(rng.choice([5., 30., 90.]))
                a, b, _c = both(lambda: gasstations.drive_lines(FRAME, cells, x, y, r))
                self.assertEqual([(ln.tobytes(), h) for ln, h in a], [(ln.tobytes(), h) for ln, h in b])
                some += len(a)
        self.assertGreater(some, 50)

    def test_props_from_the_near_features_only(self):
        import areaprops
        import picnic
        groups, tables, points = {}, 0, 0
        x0, y0, x1, y1 = box = (0., 0., 100., 100.)
        import roads
        keys = [mapcells.CellKey(14, x, 0) for x in range(3)]
        with unittest.mock.patch.object(roads, "tile_bbox", lambda tx, ty: box), \
                unittest.mock.patch.object(roads, "cells_of_tile", lambda *a, **k: keys), \
                unittest.mock.patch.object(mapcells, "cells_for_points", lambda *a, **k: keys):
            for seed in range(60):
                def world():
                    lamps = []
                    return worldprops.tile_props(FRAME, 0, 0, Map(seed), elev, lamps), lamps
                a, b = both_near(world)
                self.assertEqual(repr(a), repr(b), seed)
                for r in a[0][0] + a[1]:
                    groups[r[0]] = groups.get(r[0], 0) + 1

                def meals():
                    m = Map(seed)
                    return picnic.rows(FRAME, lambda k: m.cell(k, ("infrastructure",)).layers["infrastructure"],
                                       lambda k: m.cell(k, ("land_use",)).layers["land_use"], box, elev)
                a, b = both_near(meals)
                self.assertEqual(repr(a), repr(b), seed)
                tables += len(a)
                a, b = both_near(lambda: areaprops._street_points(FRAME, Map(seed), keys, box))
                self.assertEqual(repr(a), repr(b), seed)
                points += len(a)
        self.assertGreater(min(tables, points), 20)
        self.assertGreaterEqual(set(groups), {"billboard", "container", "barn", "celltower"}, groups)

    def test_places(self):
        import areaprops
        for seed in range(30):
            f = layer(np.random.default_rng(seed), 80, "land_use", ["parking", "caravan_site", "ferry_terminal", "park", ""],
                      TAGS + ['{"tourism": "camp_site"}', '{"amenity": "Ferry_Terminal"}'])
            self.assertEqual(tagrows.rows(f, "places", ("class", "tags"), areaprops._place_row),
                             [i for i in range(80) if f.kind[i] == mapgeom.POLYGON and areaprops._maybe(f, i)])

    def test_a_replaced_column_is_read_again(self):
        f = layer(np.random.default_rng(3), 60)
        old = tagrows.rows(f, "s", ("class", "tags"), shelters.is_shelter)
        f.attrs["class"] = np.array(["bus_stop"] * 60)
        f.attrs["tags"] = np.array(["{}"] * 60, object)
        f.__dict__.pop("_lc_tags", None)                # (shelters' own memo of the read tags)
        new = tagrows.rows(f, "s", ("class", "tags"), shelters.is_shelter)
        self.assertEqual(new, list(range(60)))
        self.assertNotEqual(old, new)


if __name__ == "__main__":
    unittest.main()
