"""BNE_RAILWAYS=off: the roads layer without its rail lines (mapdata.without_rails)."""
import os
import subprocess
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
import mapdata  # noqa: E402
from test_levelways import node  # noqa: E402
from test_roads import FRAME, features  # noqa: E402


def layer(rail=True):
    lines = [[(0.0, 0.0), (0.0, 80.0)], [(-100.0, 40.0), (100.0, 40.0)], [(0.0, 80.0), (60.0, 80.0)]]
    kinds = ["road", "rail", "road"] if rail else ["road"] * 3
    f = features(lines, ["residential", "standard_gauge" if rail else "service", "primary"], subtypes=kinds)
    return f.localize(FRAME)


class RailwaysOffTest(unittest.TestCase):
    def test_the_lines_and_crossings_go_and_the_roads_stay_as_they_were(self):
        f = layer()
        f.__dict__["_rail_nodes"] = [node(0.0, 40.0)]
        f.__dict__["_osm_built"], f.__dict__["_lanes_built"] = "b1", "b2"
        g = mapdata.without_rails(f)
        self.assertEqual(list(g.attrs["class"]), ["residential", "primary"])
        self.assertEqual(g.__dict__["_rail_nodes"], [])
        self.assertEqual((g.__dict__["_osm_built"], g.__dict__["_lanes_built"]), ("b1", "b2"))
        for i, j in ((0, 0), (1, 2)):
            for a in ("en", "lonlat"):
                v, w = np.asarray(getattr(g, a)), np.asarray(getattr(f, a))
                p, q = int(g.part_off[i]), int(f.part_off[j])
                c, d = int(g.coord_off[g.ring_off[p]]), int(f.coord_off[f.ring_off[q]])
                np.testing.assert_array_equal(v[c:c + 2], w[d:d + 2])
        self.assertEqual(len(f), 3, "the source as it was")

    def test_a_layer_without_rails_is_the_same_object(self):
        f = layer(rail=False)
        self.assertIs(mapdata.without_rails(f), f)

    def test_the_switch_is_in_the_keys_and_takes_the_stations_too(self):
        code = "import mapdata, railstations, revisit; print(mapdata.RAILWAYS, railstations.ON, revisit.code_key())"
        got = []
        for v in (None, "off"):
            env = {k: x for k, x in os.environ.items() if k != "BNE_RAILWAYS"}
            if v:
                env["BNE_RAILWAYS"] = v
            got.append(subprocess.run([sys.executable, "-c", code], cwd=os.path.join(HERE, ".."), env=env, check=True,
                                      capture_output=True, text=True).stdout.split())
        self.assertEqual([g[:2] for g in got], [["True", "True"], ["False", "False"]])
        self.assertNotEqual(got[0][2], got[1][2])


if __name__ == "__main__":
    unittest.main()
