"""BNGE_BLOCK_PADS_PAINTED (surface.pad_digest_painted, blockcache._keys): a block keyed by the pads that paint it."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

import blockcache  # noqa: E402
import geodesy  # noqa: E402
import heightmap  # noqa: E402
import surface  # noqa: E402

FRAME = geodesy.EnuFrame(41.87, -87.63)
SIDE = 256


def ring(e, n, r=12.0):
    la, lo, _ = FRAME.enu_to_geodetic(np.array([e - r, e + r, e + r, e - r]), np.array([n - r, n - r, n + r, n + r]), np.zeros(4))
    return np.asarray(la), np.asarray(lo)


GAS = ("gas:1", [ring(40, 40)])
GAS2 = ("gas:2", [ring(48, 44)])                        # (over the first)
HARD = (surface.FRONTAGE_PAD_PREFIX + "a", [ring(-60, 10), ring(20, 60)])
GRASS = (surface.FRONTAGE_GRASS_PREFIX + "a", [ring(-50, 14)])
BESIDE = ("gas:9", [ring(128 + 60, 0)])                 # (within PAD_MARGIN_M of the block, not in it)


def surf(*items):
    s = surface.Surface.__new__(surface.Surface)
    import threading
    s._lock = threading.Lock()
    s._fuel_pads, s._frontage_pads, s.gas_pads, s.bus_pads, s.extra_pads = {}, {}, True, True, None
    s.add_fuel_pads(items)
    return s


def paint(s):
    xs = np.arange(SIDE) - SIDE / 2
    e, n = np.meshgrid(xs, xs)
    la, lo, _ = FRAME.enu_to_geodetic(e.ravel(), n.ravel(), np.zeros(e.size))
    rng = np.random.default_rng(3)
    idx = rng.choice([surface.DIRT, surface.LAWN, surface.ASPHALT, surface.FOREST], (SIDE, SIDE)).astype(np.uint8)
    return s.paint_ground_pads(idx, np.asarray(la).reshape(e.shape), np.asarray(lo).reshape(e.shape)).tobytes()


def digest(s):
    return s.pad_digest_painted(FRAME, -SIDE / 2, -SIDE / 2, SIDE)


class PaintedPadsTest(unittest.TestCase):
    ALL = [GAS, GAS2, HARD, GRASS]

    def test_same_paint_same_digest(self):
        """Another order, other ids, a ring twice, a pad beside the block: the same samples and the same digest."""
        a = surf(*self.ALL)
        for name, b in (("order", surf(*self.ALL[::-1])), ("beside", surf(*self.ALL, BESIDE)),
                        ("ids", surf(("x", GAS[1]), ("y", GAS2[1]), HARD, GRASS)),
                        ("twice", surf(*self.ALL, ("gas:3", GAS[1])))):
            with self.subTest(name):
                self.assertEqual(paint(a), paint(b))
                self.assertEqual(digest(a), digest(b))

    def test_other_paint_other_digest(self):
        a = surf(*self.ALL)
        moved = (HARD[0], [ring(-60, 10), ring(20, 61)])
        as_grass = (GRASS[0], HARD[1])
        for name, b in (("none", surf()), ("one less", surf(*self.ALL[1:])), ("moved", surf(GAS, GAS2, moved, GRASS)),
                        ("material", surf(GAS, GAS2, as_grass)),
                        ("at the edge", surf(*self.ALL, ("gas:8", [ring(128 + 8, 0)])))):
            with self.subTest(name):
                self.assertNotEqual(paint(a), paint(b))
                self.assertNotEqual(digest(a), digest(b))

    def test_switched_off_pads_do_not_count(self):
        a = surf(GAS)
        a.gas_pads = a.bus_pads = False
        self.assertEqual((paint(a), digest(a)), (paint(surf()), digest(surf())))

    def key(self, s):
        import roadsurf
        with mock.patch.object(roadsurf, "area_tags", lambda *b: ()):
            return blockcache.begin("/nonexistent", FRAME, 16, 0.0, 0.0, heightmap.SIZE, 1 / 512, ("t",), None, s,
                                    heightmap.ChunkCache()).block_key

    def test_block_key(self):
        far = ("gas:9", [ring(heightmap.SIZE * heightmap.SQUARE / 2 + 100, 0)])
        clean = {k: v for k, v in os.environ.items() if not k.startswith("BNGE_")}
        with mock.patch.dict(os.environ, clean, clear=True):
            off = self.key(surf(*self.ALL))
            self.assertNotEqual(off, self.key(surf(*self.ALL[::-1])), "off: the order is in the key, as before")
            os.environ[blockcache.PADS_PAINTED] = "1"
            on = self.key(surf(*self.ALL))
            self.assertNotEqual(on, off)
            self.assertEqual(on, self.key(surf(*self.ALL[::-1], far)))
            self.assertNotEqual(on, self.key(surf(*self.ALL[1:])))


if __name__ == "__main__":
    unittest.main()
