"""BNGE_LEFT_REGIONS: a place left behind leaves a process's memory, and what it held is made again the same."""
import os
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import geotiles
import grading
import leftregions
import roads
from test_geotiles import FRAME, flat_elev, overpass
from test_roads import LAT, LON


class Clock:
    def __init__(self):
        self.t = 1000.0

    def monotonic(self):
        return self.t


class LeftRegions(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        for p in (mock.patch.object(leftregions, "N", 2), mock.patch.object(leftregions, "time", self.clock)):
            p.start()
            self.addCleanup(p.stop)

    def later(self, s):
        self.clock.t += s

    def test_apart_round_the_globe(self):
        self.assertEqual(leftregions.apart((0, 5), (1023, 5), 10), 1)
        self.assertEqual(leftregions.apart((3, 5), (5, 9), 10), 4)

    def test_only_far_and_idle_regions_go(self):
        st = grading.PlanStore(None, flat_elev)
        far, near, here = (100, 100), (198, 200), (200, 200)
        st.planner(far), st.planner(near)
        self.later(30)
        st.planner(here)
        self.assertIn(far, st.planners, "asked for 30 s ago")
        self.later(61)
        kept = st.planner(here)
        self.assertEqual(sorted(st.planners), [near, here], "the near one stays however long unasked")
        self.assertIs(st.planner(here), kept)
        self.assertNotIn(far, st.left.at)

    def test_used_by_both_places_stays(self):
        st = grading.PlanStore(None, flat_elev)
        a, b = (100, 100), (200, 200)
        pa, pb = st.planner(a), st.planner(b)
        for _ in range(20):
            self.later(20)
            self.assertIs(st.planner(a), pa)
            self.assertIs(st.planner(b), pb)

    def test_off_keeps_all(self):
        with mock.patch.object(leftregions, "N", 0):
            st = grading.PlanStore(None, flat_elev)
            for x in range(0, 600, 100):
                self.later(100)
                st.planner((x, 0))
            self.assertEqual(len(st.planners), 6)
            self.assertIsNone(st.left)

    def test_deck_solved_again_the_same(self):
        f = overpass()
        cs = roads.ChainStore(roads.BridgeProfiles, lambda key: f, flat_elev)
        view = roads.ChainView(cs, FRAME)
        first = view.parts([f], (-100, -100, 100, 100))[0]
        home = cs.store_at(LAT, LON)
        self.later(100)
        cs.store((home.region[0] + 8, home.region[1]))
        self.assertIn(home.region, cs.stores, "8 chain regions are 2 planning regions: near")
        self.later(100)
        cs.store((home.region[0] + 9, home.region[1]))
        self.assertNotIn(home.region, cs.stores)
        again = view.parts([f], (-100, -100, 100, 100))[0]
        self.assertIsNot(cs.store_at(LAT, LON), home)
        for a, b in zip(first[2:4], again[2:4]):
            self.assertEqual(np.asarray(a).tobytes(), np.asarray(b).tobytes())


if __name__ == "__main__":
    unittest.main()
