"""stationreach (BNGE_STATION_REACH): stations_near gives the same stations, bit for bit, with the far groups left out.
Random towns of close railway and bus stations, tile boxes slid over them, distances put on the layouts' own limits."""
import json
import os
import pickle
import sys
import types
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import busstations as bs  # noqa: E402
import geodesy  # noqa: E402
import mapcells  # noqa: E402
import mapgeom  # noqa: E402
import railstations as rs  # noqa: E402
import stationreach as sr  # noqa: E402

LAT, LON = 47.37, 8.54
HOME = geodesy.EnuFrame(LAT, LON)


class Town:
    """A stand-in map data: features (layer, kind, points in HOME, attrs) by the cells they touch."""

    def __init__(self, rng, limits=False):
        self.rows, self.reads, self.memo = [], [], {}
        hubs = rng.uniform(-1500, 1500, (int(rng.integers(3, 9)), 2))
        if limits:                      # stations exactly on the link distances from one another
            hubs = np.vstack([hubs[:2], hubs[0] + [450.0, 0.0], hubs[0] + [0.0, 449.9999], hubs[1] + [120.0, 0.0],
                              hubs[1] + [0.0, 470.0], hubs[1] + [0.0, 600.0]])
        for k, h in enumerate(hubs):
            self.point("infrastructure", h, "railway_station" if k % 3 else "railway_halt", f"rs{k}")
            t = rng.uniform(0, np.pi)
            d = np.array([np.cos(t), np.sin(t)])
            n = np.array([-d[1], d[0]])
            for j in range(int(rng.integers(0, 3))):
                o = h + n * (6.0 * j + rng.uniform(0, 30))
                self.line("roads", [o - d * 700, o, o + d * 700], "standard_gauge", f"t{k}_{j}", subtype="rail")
                self.line("infrastructure", [o + n * 2.2 - d * rng.uniform(20, 300), o + n * 2.2 + d * 90], "platform",
                          f"p{k}_{j}", tags={"railway": "platform", "train": "yes",
                                             **({"width": str(rng.choice([3, 9, 40]))} if j else {})})
            b = h + rng.uniform(-400, 400, 2)
            self.poly(b, rng.uniform(8, 60, 2), rng.choice(["train_station", "roof", "transportation", "house"]), f"b{k}")
            q = h + rng.uniform(-200, 200, 2)
            self.point("infrastructure", q, "bus_station", f"bs{k}", name="Bus Station")
            if k % 2:
                self.poly(q + 10, [35.0, 30.0], "bus_station", f"by{k}", layer="infrastructure")
            for j in range(4):
                self.line("infrastructure", [q + [6 * j, 0], q + [6 * j, 22]], "platform", f"bp{k}_{j}",
                          tags={"highway": "platform", "bus": "yes"})
                self.point("infrastructure", q + [6 * j, 5], "bus_stop", f"stop{k}_{j}", tags={"bus": "yes"})
            self.poly(q + [0, 60], rng.uniform(15, 80, 2), rng.choice(["transportation", "office"]), f"hall{k}")

    def point(self, layer, p, cls, fid, **kw):
        self.rows.append((layer, 1, np.array([p]), cls, fid, kw))

    def line(self, layer, p, cls, fid, **kw):
        self.rows.append((layer, 2, np.array(p, np.float64), cls, fid, kw))

    def poly(self, c, size, cls, fid, layer="buildings"):
        w = np.array([[-1, -1], [1, -1], [1, 1], [-1, 1], [-1, -1]]) * np.asarray(size) / 2
        self.rows.append((layer, 3, np.asarray(c) + w, cls, fid, {}))

    def cell(self, key, layers=(), kind="demand"):
        return types.SimpleNamespace(key=key, layers={n: self.layer(key, n) for n in layers})

    def layer(self, key, name):
        got = self.memo.get((str(key), name))
        if got is not None:
            return got
        rows = []
        for r in self.rows:
            if r[0] == name:
                la, lo, _ = HOME.enu_to_geodetic(r[2][:, 0], r[2][:, 1], np.zeros(len(r[2])))
                if key in mapcells.cells_near_points(la, lo, 0.0, 0.0):
                    rows.append((r, np.column_stack([lo, la])))
        n = len(rows)
        off = np.r_[0, np.cumsum([len(x) for _, x in rows])].astype(np.int64)
        f = mapgeom.Features(name, np.array([r[4] for r, _ in rows], dtype=str), np.array([r[1] for r, _ in rows], np.uint8),
                             np.arange(n + 1), np.arange(n + 1), off,
                             np.concatenate([x for _, x in rows]) if n else np.zeros((0, 2)),
                             attrs={"class": np.array([r[3] for r, _ in rows], dtype=object),
                                    "subtype": np.array([r[5].get("subtype", "") for r, _ in rows], dtype=object),
                                    "name": np.array([r[5].get("name", "") for r, _ in rows], dtype=object),
                                    "tags": np.array([json.dumps(r[5].get("tags", {})) for r, _ in rows], dtype=object)})
        self.memo[(str(key), name)] = f
        return f


def plain(o):
    if isinstance(o, np.ndarray):
        return o.shape, str(o.dtype), o.tobytes() if o.dtype != object else o.tolist()
    if isinstance(o, (set, frozenset)):
        return sorted(map(str, o))
    if isinstance(o, dict):
        return {str(k): plain(v) for k, v in o.items() if not str(k).startswith("_")}
    if isinstance(o, (list, tuple)):
        return [plain(v) for v in o]
    if hasattr(o, "__dict__"):
        return plain(o.__dict__)
    if hasattr(o, "__slots__"):
        return [plain(getattr(o, k, None)) for k in o.__slots__]
    return o


class StationReach(unittest.TestCase):
    def setUp(self):
        self.on = sr.ON

    def tearDown(self):
        sr.ON = self.on

    def run_both(self, town, frame, boxes):
        res, laid = {}, {}
        for on in (False, True):
            sr.ON = on
            laid[on] = 0
            res[on] = []
            for mod, name in ((rs, "stations"), (bs, "find")):
                mod._memo.clear()
                orig = getattr(mod, name)

                def count(*a, _o=orig, **k):
                    laid[on] += 1
                    return _o(*a, **k)
                setattr(mod, name, count)
                try:
                    res[on].append([pickle.dumps(plain(mod.stations_near(town, frame, b))) for b in boxes])
                finally:
                    setattr(mod, name, orig)
        self.assertEqual(res[False], res[True])
        return laid, sum(len(pickle.loads(x)) for m in res[True] for x in m)

    def boxes(self, rng, town, frame, n):
        out = []
        for _ in range(n):
            x, y = rng.uniform(-2500, 2300, 2)
            out.append((x, y, x + 256.0, y + 256.0))
        # ... and boxes with a side on a station's own reach
        for mod, reach in ((rs, rs.TILE_REACH_M), (bs, bs.REACH_M)):
            sr.ON = False
            for st in mod.stations_near(town, frame, (-3000.0, -3000.0, 3000.0, 3000.0))[:3]:
                r = np.vstack([p.ring for p in st.platforms]) if mod is rs else np.asarray(st.region)
                x = float(max(r[:, 0].max(), st.hub[0] if mod is rs else -1e9)) + reach
                y = float(st.hub[1]) - 128.0
                out += [(x + e, y, x + e + 256.0, y + 256.0) for e in (-1e-6, 0.0, 1e-6)]
        return out

    def test_same_stations(self):
        saved, found = [0, 0], 0
        for seed in range(12):
            rng = np.random.default_rng(seed)
            town = Town(rng, limits=seed % 3 == 0)
            la, lo, _ = HOME.enu_to_geodetic(*rng.uniform(-4000, 4000, 2), 0.0)
            frame = geodesy.EnuFrame(float(la), float(lo)) if seed % 2 else HOME
            with self.subTest(seed=seed):
                laid, n = self.run_both(town, frame, self.boxes(rng, town, frame, 10))
                saved = [saved[0] + laid[False], saved[1] + laid[True]]
                found += n
        self.assertGreater(found, 50)
        self.assertLess(saved[1], saved[0])

    def test_unreadable_cells_go_the_old_way(self):
        rng = np.random.default_rng(1)
        town = Town(rng)
        cell = town.cell

        def broken(key, layers=(), kind="demand"):
            if "buildings" in layers:
                raise OSError("offline")
            return cell(key, layers, kind)
        town.cell = broken
        self.run_both(town, HOME, [(0.0, 0.0, 256.0, 256.0)])

    def test_a_group_read_short_is_not_kept(self):
        import revisit
        town = Town(np.random.default_rng(3))
        group = ((LON, LAT),)

        def short(frame, centre, radius):
            revisit.fault()
            return []
        got = sr.reach_of("rail", town, group, short, sr.rail_reach, 470.0)
        self.assertTrue(got.never)
        got = sr.reach_of("rail", town, group, lambda *a: [], sr.rail_reach, 470.0)
        self.assertFalse(got.never)


if __name__ == "__main__":
    unittest.main()
