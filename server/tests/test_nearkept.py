"""BNGE_NEAR_KEPT (a fork experiment): what a cell's roads take from the cells round it, kept small in the process, is
what a new reading of the neighbours gives; a reloaded layer reads none; other versions, a stand-in and a short or
faulted making never serve or leave an answer."""
import os
import random
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gradesep  # noqa: E402
import layerstats  # noqa: E402
import mapcells  # noqa: E402
import mapdata  # noqa: E402
import nearkept  # noqa: E402
import revisit  # noqa: E402
import roads  # noqa: E402
from test_roads import LAT, LON, M_LON, features, rules  # noqa: E402

KEY = mapcells.cell_of(LAT, LON)
M_LAT = 110540.0


def box(key):
    a, b, c, d = key.bounds()
    return (a - LON) * M_LON, (b - LAT) * M_LAT, (c - LON) * M_LON, (d - LAT) * M_LAT


def town(seed, n=260):
    """Roads over the 5 x 5 cells round KEY: long ones across cells, one-way chains, ramps, bridges, gravel lanes."""
    rng = random.Random(seed)
    x0, y0, x1, y1 = box(KEY)
    w, h = x1 - x0, y1 - y0
    out = []
    for i in range(n):
        x, y = rng.uniform(x0 - 2 * w, x1 + 2 * w), rng.uniform(y0 - 2 * h, y1 + 2 * h)
        step, across = rng.uniform(200, 900), rng.random() < 0.5
        k = rng.randint(2, 4)
        line = [(x + j * step * (1 if across else 0.1), y + j * step * (0.1 if across else 1)) for j in range(k)]
        cls = rng.choice(["motorway", "primary", "residential", "service", "unclassified", "secondary"])
        a = rng.uniform(0.1, 0.6)
        out.append(dict(id=f"r{i:04d}", line=line, cls=cls, oneway=1.0 if cls == "motorway" or rng.random() < 0.3 else None,
                        surface=rng.choice([None, "gravel", "paved"]) if cls in roads.REGIONAL_CLASSES else None,
                        bridge=(a, a + rng.uniform(0.05, 0.3)) if rng.random() < 0.5 else None))
        if rng.random() < 0.6:          # (going on from its end, so counts flow along)
            ex, ey = line[-1]
            out.append(dict(out[-1], id=f"r{i:04d}b", line=[(ex, ey), (ex + step, ey + 0.1 * step)], bridge=None))
    for i in range(n // 2):             # (two counted one-way roads into a chain with no count, over cell edges)
        x, y = rng.uniform(x0 - w, x1 + w), rng.uniform(y0 - h, y1 + h)
        s, cls = rng.uniform(300, 900), rng.choice(["motorway", "trunk", "primary"])
        one = dict(cls=cls, oneway=1.0, surface=None, bridge=None)
        out += [dict(one, id=f"m{i:04d}a", line=[(x - s, y + 30), (x, y)], lanes=2.0),
                dict(one, id=f"m{i:04d}b", line=[(x - s, y - 30), (x, y)], lanes=float(rng.randint(1, 3)))]
        out += [dict(one, id=f"m{i:04d}{'cde'[j]}", line=[(x + j * s, y), (x + (j + 1) * s, y)]) for j in range(3)]
    return out


class Md:
    """MapData.cell() with a memory of no layer at all: each ask decodes the cell again (evicted between uses)."""

    def __init__(self, town_, versions="v1", standin=()):
        self.town, self.versions, self.standin, self.asked = town_, versions, set(standin), []

    def cell(self, key, layers=(), kind="demand"):
        self.asked.append(str(key))
        x0, y0, x1, y1 = box(key)
        rs = [r for r in self.town if min(p[0] for p in r["line"]) <= x1 and max(p[0] for p in r["line"]) >= x0
              and min(p[1] for p in r["line"]) <= y1 and max(p[1] for p in r["line"]) >= y0]
        f = features([r["line"] for r in rs], [r["cls"] for r in rs], ids=[r["id"] for r in rs],
                     surfaces=[(i, r["surface"]) for i, r in enumerate(rs) if r["surface"]],
                     flags=[(i, "is_bridge", *r["bridge"]) for i, r in enumerate(rs) if r["bridge"]])
        f.attrs["osm_lanes"] = np.array([r.get("lanes") or np.nan for r in rs])
        f.rules["oneway"] = rules([(i, r["oneway"]) for i, r in enumerate(rs) if r["oneway"]], "float")
        f.__dict__.update(_bnge_cell=(str(key), "roads", self.versions), _bnge_gradesep=gradesep.hook(self, key),
                          _bnge_neighbours=gradesep.neighbours_hook(self, key))
        if str(key) in self.standin:
            f.__dict__["_bnge_fallback"] = 1e18
        return SimpleNamespace(layers={"roads": f})

    def roads(self, key=KEY):
        return self.cell(key).layers["roads"]


def answers(f):
    """Everything the three answers feed, by both of the ranges' readers."""
    n = range(len(f))
    lists = roads._level_lists(f, list(n))
    return dict(one=[roads.level_ranges(f, i) for i in n], many=[list(lists[i]) for i in n], flow=roads.lane_flow(f),
                local=roads._lane_flow_local(f), over=roads._lane_overrides(f), regional=roads.regional_unpaved(f),
                bridges=repr(roads.bridge_specs(f)), specs=repr(roads.road_specs(f)))


def typed(v):
    return repr(sorted(v)) if isinstance(v, (set, frozenset)) else repr(v)


class NearKeptTest(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.object(revisit, "CACHE_DIR", tempfile.mkdtemp()), mock.patch.object(roads, "LIDAR_GAPS_ON", False),
                  mock.patch.object(nearkept, "ON", True), mock.patch.object(nearkept, "KEPT_MB", nearkept.KEPT_MB)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(roads.clear_facts_memory)
        roads.clear_facts_memory()

    def forget_all_else(self):
        """The cell facts dropped, in memory and on disk: only nearkept is left (a layer on the lidar rule has none)."""
        with roads._FACTS_LOCK:
            roads._FACTS_MEM.clear()
        revisit.CACHE_DIR = tempfile.mkdtemp()

    def fresh(self, town_, **k):
        """The answers with the switch off, from nothing."""
        self.forget_all_else()
        with mock.patch.object(nearkept, "ON", False):
            got = {k_: typed(v) for k_, v in answers(Md(town_, **k).roads()).items()}
        self.forget_all_else()
        return got

    def test_the_same_answers_and_no_neighbour_read_again(self):
        for seed in range(4):
            with self.subTest(seed=seed):
                t = town(seed)
                want = self.fresh(t)
                self.assertIn("'bridge'", want["one"], "the fixture has no bridge")
                self.assertRegex(want["flow"], r"\d", "the fixture has no lane count found")
                md = Md(t)
                first = answers(md.roads())
                self.assertEqual({k: typed(v) for k, v in first.items()}, want)
                self.forget_all_else()          # (the layer and its neighbours evicted: Md keeps none)
                again = md.roads()
                md.asked.clear()
                near, homes = set(gradesep.neighbours_hook(md, KEY).names), roads._home_cells(again)
                self.assertTrue(near & set(homes), "the fixture has no road at home in a neighbour")
                for i, h in enumerate(homes):
                    if h in near:
                        roads.level_ranges(again, i)
                got = dict(flow=roads._lane_flow_local(again), regional=roads.regional_unpaved(again))
                self.assertEqual(md.asked, [])
                self.assertEqual(typed(got["flow"]), want["local"])
                self.assertEqual(typed(got["regional"]), want["regional"])
                self.assertEqual({k: typed(v) for k, v in answers(again).items()}, want)
                roads.clear_facts_memory()

    def test_reads_saved(self):
        t = town(1)

        def reads(on):
            roads.clear_facts_memory()
            md = Md(t)
            with mock.patch.object(nearkept, "ON", on):
                answers(md.roads())
                self.forget_all_else()
                f = md.roads()
                md.asked.clear()
                roads.lane_flow(f)
                roads.regional_unpaved(f)
                near = set(gradesep.neighbours_hook(md, KEY).names)
                for i, h in enumerate(roads._home_cells(f)):
                    if h in near:
                        roads.level_ranges(f, i)
            return len(md.asked)
        self.assertGreater(reads(False), 8)
        self.assertEqual(reads(True), 0)

    def test_other_versions_are_not_served(self):
        t = town(2)
        answers(Md(t).roads())
        self.forget_all_else()
        other = [dict(r, bridge=(0.3, 0.4), oneway=None if r["cls"] != "motorway" else 1.0,
                      surface="gravel" if r["surface"] else None) for r in t]     # (another release or tag build)
        want = self.fresh(other, versions="v2")
        got = answers(Md(other, versions="v2").roads())
        self.assertEqual({k: typed(v) for k, v in got.items()}, want)
        self.assertNotEqual(want["one"], self.fresh(t)["one"], "the fixture: the change changes nothing")

    def test_a_neighbour_of_other_versions_leaves_nothing(self):
        t = town(2)
        md = Md(t)
        f = md.roads()
        md.versions = "v2"
        near = gradesep.neighbours_hook(md, KEY).names
        for i, h in enumerate(roads._home_cells(f)):
            if h in near:
                roads.level_ranges(f, i)
        self.assertFalse([k for k in nearkept._kept if k[1] == "home"])

    def test_a_stand_in_neighbour_leaves_nothing(self):
        t = town(3)
        near = gradesep.neighbours_hook(None, KEY).names
        f = Md(t, standin=near).roads()
        with revisit.scope() as b:
            answers(f)
        self.assertGreater(b.n, 0, "the fixture: a stand-in read faults")
        self.assertFalse([k for k in nearkept._kept if k[0][0] == str(KEY)])
        self.forget_all_else()
        got = answers(Md(t).roads())
        self.assertEqual({k: typed(v) for k, v in got.items()}, self.fresh(t))

    def test_a_stand_in_layer_takes_nothing(self):
        t = town(3)
        answers(Md(t).roads())
        f = Md(t, standin=[str(KEY)]).roads()
        self.assertIsNone(nearkept.key(f, "flow"))

    def test_ranges_on_the_lidar_rule_say_so_each_time(self):
        t = town(1)
        near = gradesep.neighbours_hook(None, KEY).names
        decked = {r["id"] for r in t if r["bridge"]}

        def run(md):
            f = md.roads()
            i = next(i for i, h in enumerate(roads._home_cells(f)) if h in near and f.ids[i] in decked)
            l0 = revisit.thread_lidar_faults()
            return roads.level_ranges(f, i), revisit.thread_lidar_faults() - l0, i

        class Ruled(Md):                # (its neighbours' ranges made on the rule for want of the lidar)
            def cell(self, key, layers=(), kind="demand"):
                got = super().cell(key, layers, kind)
                if str(key) != str(KEY):
                    got.layers["roads"].__dict__["_lidar_rule"] = True
                return got
        with mock.patch.dict(os.environ, {"BNGE_PLAN_RUN": "t"}), mock.patch("deckseat.active", lambda: False):
            with mock.patch.object(nearkept, "ON", False):
                off = run(Ruled(t))
            self.assertGreater(off[1], 0, "the fixture: ranges on the rule say so")
            self.assertTrue(off[0], "the fixture: a road with a bridge")
            self.forget_all_else()
            md = Ruled(t)
            rngs, faults, _i = run(md)
            self.assertEqual((rngs, faults), off[:2])
            self.assertFalse([k for k in nearkept._kept if k[1] == "home"])     # (that copy made them: its own)
            self.assertEqual(run(md)[0], rngs)              # (the next loads them from the run's: kept)
            self.assertTrue([k for k in nearkept._kept if k[1] == "home"])
            md.asked.clear()
            again, faults, i = run(md)
            self.assertEqual((again, faults, md.asked), (rngs, 1, [str(KEY)]))
            f = md.roads()
            l0 = revisit.thread_lidar_faults()
            self.assertEqual(list(roads._level_lists(f, [i])[i]), rngs)
            self.assertEqual(revisit.thread_lidar_faults() - l0, 1)
            with mock.patch("deckseat.active", lambda: True):       # (a seated terrain asks for the lidar again)
                md.asked.clear()
                run(md)
                self.assertGreater(len(md.asked), 1)
        roads.clear_facts_memory()
        run(Ruled(t))                   # (no run: nothing keeps ranges on the rule)
        self.assertFalse([k for k in nearkept._kept if k[1] == "home"])

    def test_bound_and_cap(self):
        nearkept.KEPT_MB = 0.01
        for i in range(200):
            nearkept.put((("c%d" % i, "roads", ""), "x"), i, 400)
        self.assertLessEqual(nearkept.held(), 1e4)
        self.assertIsNone(nearkept.get((("c0", "roads", ""), "x")))
        self.assertEqual(nearkept.get((("c199", "roads", ""), "x")), 199)
        self.assertEqual(nearkept.held(), sum(e[1] for e in nearkept._kept.values()))
        md = object.__new__(mapdata.MapData)
        md._mem_bytes, md._slim_bytes = 1000, 50
        self.assertEqual(md.held(), 1050 + nearkept.held())
        nearkept.forget(("c199", "roads", ""))
        self.assertIsNone(nearkept.get((("c199", "roads", ""), "x")))
        roads.clear_facts_memory()
        self.assertEqual(nearkept.held(), 0)

    def test_the_counters_name_who_wants_the_cells(self):
        md, seen = Md(town(0)), []
        cell = md.cell

        def asked(key, **k):
            if str(key) != str(KEY):
                layerstats.asked("roads")
            return cell(key, **k)
        md.cell = asked
        with mock.patch.object(layerstats, "ON", True), mock.patch.object(layerstats, "_askers", {}):
            f = md.roads()
            roads.regional_unpaved(f)
            roads._lane_flow_local(f)
            seen = {w for _l, w in layerstats._askers}
        self.assertIn("roads._regional_unpaved_made", seen)
        self.assertFalse([w for w in seen if w.startswith("gradesep.")], seen)


if __name__ == "__main__":
    unittest.main()
