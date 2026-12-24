"""BNGE_L0_OWN_CELLS (surface.own_cells): a stand-in block reads copies of the roads layers that cannot reach a neighbour
cell, and leaves nothing on the layers themselves."""
import os
import sys
import threading
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import mapgeom  # noqa: E402
import surface  # noqa: E402


def layer():
    ll = np.array([[0.0, 0.0], [0.001, 0.001]])
    f = mapgeom.Features("roads", np.array(["a"]), np.array([mapgeom.LINE], np.uint8), np.array([0, 1]), np.array([0, 1]),
                         np.array([0, 2]), ll, attrs={"class": np.array(["primary"])}, rules={"level": {}})
    f.__dict__["_bnge_neighbours"] = lambda want=None: self_fail()
    f.__dict__["_bnge_cell"] = ("14/1/1", "roads")
    f.__dict__["_parts_by_level"] = {(0, "ground"): "the graded block's"}
    return f


def self_fail():
    raise AssertionError("a neighbour was asked for")


class OwnCells(unittest.TestCase):
    def surface(self, f):
        s = surface.Surface.__new__(surface.Surface)
        s._roads = lambda lat, lon: ([f, None], False)
        return s

    def test_copies_inside_only(self):
        f = layer()
        s = self.surface(f)
        with mock.patch.object(surface, "OWN_CELLS", True):
            self.assertIs(s.roads(0, 0)[0][0], f)
            with surface.own_cells():
                (g, none), complete = s.roads(0, 0)
                self.assertIsNone(none)
                self.assertFalse(complete)
                self.assertIsNot(g, f)
                self.assertIs(s.roads(0, 0)[0][0], g, "one copy a layer")
                self.assertIs(g.lonlat, f.lonlat, "the arrays shared")
                self.assertFalse([k for k in g.__dict__ if k.startswith("_")], "no way to a neighbour, a cell or a store")
                g.__dict__["_road_specs"] = "short"
                g.attrs["new"] = 1
                got = []
                t = threading.Thread(target=lambda: got.append(s.roads(0, 0)[0][0]))
                t.start()
                t.join()
                self.assertIs(got[0], f, "another thread's reads as before")
            self.assertIs(s.roads(0, 0)[0][0], f)
        self.assertNotIn("_road_specs", f.__dict__)
        self.assertNotIn("new", f.attrs)

    def test_ends_after_a_failure_and_off(self):
        f = layer()
        s = self.surface(f)
        with mock.patch.object(surface, "OWN_CELLS", True):
            with self.assertRaises(ValueError):
                with surface.own_cells():
                    raise ValueError
            self.assertIs(s.roads(0, 0)[0][0], f)
            with surface.own_cells(False):
                self.assertIs(s.roads(0, 0)[0][0], f, "a graded block")
        with mock.patch.object(surface, "OWN_CELLS", False), surface.own_cells():
            self.assertIs(s.roads(0, 0)[0][0], f, "off")


if __name__ == "__main__":
    unittest.main()
