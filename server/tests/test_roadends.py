"""BNGE_ROAD_ENDS (roads._end_index / _end_nodes from earthfast.RoadEnds): the dicts' answers for every row and point."""
import os
import random
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import fast  # noqa: E402
import mapgeom as mg  # noqa: E402
import roads  # noqa: E402


def layer(rng, n, lon=-87.6, lat=41.88):
    # (points on a coarse grid, so many ends meet; some within a float's error of a half of the sixth place)
    def pt():
        p = [round(lon + rng.randrange(12) * 1e-4, 6), round(lat + rng.randrange(12) * 1e-4, 6)]
        return [v + rng.choice([0, 5e-7, -5e-7, 4.9999999e-7, 5.0000001e-7, 1e-9]) for v in p]
    geoms = []
    for _ in range(n):
        k = rng.choice([1, 2, 2, 3, 5])
        ln = np.array([pt() for _ in range(k)])
        if k > 2 and rng.random() < .2:
            ln[-1] = ln[0]
        geoms.append((mg.LINE if k > 1 else mg.POINT, [[ln]]))
    return mg.build("roads", mg.text_column(["%06d" % i for i in range(n)]), geoms)


@unittest.skipUnless(hasattr(fast._ef, "RoadEnds"), "the kernel in use has no RoadEnds (roadends.rs)")
class RoadEndsTest(unittest.TestCase):
    def both(self, f, name):
        out = []
        for on in (False, True):
            f.__dict__.pop(name, None)
            with mock.patch.object(roads, "ROAD_ENDS", on):
                out.append(getattr(roads, name)(f))
            f.__dict__.pop(name)
        self.assertIsInstance(out[0][0], dict)
        self.assertNotIsInstance(out[1][0], dict)
        return out

    def layers(self):
        rng = random.Random(7)
        for lon, lat in ((-87.6, 41.88), (0.0, 0.0), (179.9995, -0.0004), (139.7, 35.6)):
            yield layer(rng, 900, lon, lat)

    def test_end_index(self):
        for f in self.layers():
            (index, keys), (t, u) = self.both(f, "_end_index")
            self.assertEqual([u[i] for i in range(len(f))], keys)
            self.assertEqual({k: t.get(k) for k in index}, index)
            self.assertIsNone(t.get((1, 2)))
            self.assertRaises(IndexError, lambda: u[len(f)])

    def test_end_nodes(self):
        for f in self.layers():
            (nodes, ends), (t, of) = self.both(f, "_end_nodes")
            for i in range(len(f)):
                for e in (0, 1):
                    k, m = ends.get((i, e)), of.get((i, e))
                    self.assertEqual(k is None, m is None)
                    if k is not None:
                        self.assertEqual(m, (round(k[0] * 1e6), round(k[1] * 1e6)))
                        self.assertEqual(t.get(m, ()), nodes[k])
            self.assertEqual(t.get((1, 2), ()), ())

    def test_out_of_range_takes_the_dicts(self):
        f = layer(random.Random(1), 5)
        f.lonlat = f.lonlat.copy()
        f.lonlat[:] = 1e9
        with mock.patch.object(roads, "ROAD_ENDS", True):
            self.assertIsInstance(roads._end_index(f)[0], dict)

    def test_size(self):
        f = layer(random.Random(2), 4000)
        t = self.both(f, "_end_index")[1][0]
        self.assertLess(sys.getsizeof(t), 4000 * 32 + 200)


if __name__ == "__main__":
    unittest.main()
