"""BNGE_CHUNK_CELLS (chunkcells.py): a terrain chunk graded by its own map cells is the same whichever block asks."""
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

import blockcache  # noqa: E402
import chunkcells  # noqa: E402
import geodesy  # noqa: E402
import grading  # noqa: E402
import heightmap  # noqa: E402

SIDE = heightmap.CHUNK
FRAME = geodesy.EnuFrame(41.87, -87.63)      # (a map cell's east edge 252.6 m east of it, its south edge 48.8 m south)


class CellGrader:
    """A Grader whose heights depend on the cells asked for, as a merged plan set's do."""

    def __init__(self):
        self.calls = []

    def apply(self, lat, lon, base, lift=0.0):
        keys = tuple(sorted(str(k) for k in grading._Planner._keys(np.ravel(lat), np.ravel(lon))))
        self.calls.append((keys, np.size(lat)))
        return np.asarray(base, np.float64) + lift + len(keys) + np.asarray(lat, np.float64) * 1e-3


def samples(chunks):
    """The latitudes and longitudes of the chunks [(kx, ky)], one after another, as a block asks for its missing ones."""
    s = heightmap.SQUARE
    e = np.concatenate([np.tile((kx * SIDE + np.arange(SIDE)) * s, SIDE) for kx, _ in chunks])
    n = np.concatenate([np.repeat((ky * SIDE + np.arange(SIDE)) * s, SIDE) for _, ky in chunks])
    la, lo, _ = FRAME.enu_to_geodetic(e, n, np.zeros(e.size))
    return np.asarray(la), np.asarray(lo)


class ChunkCellsTest(unittest.TestCase):
    # what the two blocks of the verify run of 2026-12-24 lacked: 128,128's western strip, 128,384's northern half
    A = [(kx, ky) for ky in range(2, 5) for kx in range(-3, 0)]
    B = [(kx, ky) for ky in range(3, 7) for kx in range(-3, 5)]

    def chunk(self, apply, asked, which):
        la, lo = samples(asked)
        return apply(la, lo).reshape(-1, SIDE * SIDE)[asked.index(which)]

    def test_a_chunk_is_its_own_whichever_block_asks(self):
        g = CellGrader()
        both = sorted(set(self.A) & set(self.B))
        self.assertEqual(len(both), 6)

        def on(la, lo):
            return chunkcells.apply(g, la, lo, np.zeros(la.size), 0.02)

        def off(la, lo):
            return g.apply(la, lo, np.zeros(la.size), 0.02)
        for k in both:
            with self.subTest(chunk=k):
                alone = self.chunk(off, [k], k)
                self.assertEqual(self.chunk(on, self.A, k).tobytes(), alone.tobytes())
                self.assertEqual(self.chunk(on, self.B, k).tobytes(), alone.tobytes())
        self.assertNotEqual(self.chunk(off, self.A, (-1, 4)).tobytes(), self.chunk(off, self.B, (-1, 4)).tobytes(),
                            "graded in one call, the chunk is the asking block's (what the switch is for)")

    def test_grid_and_list_calls_agree(self):
        """A whole block's square grid and its chunks one after another: the same heights."""
        ks = [(kx, ky) for ky in range(-2, 2) for kx in range(0, 4)]
        la, lo = samples(ks)
        g = CellGrader()
        flat = chunkcells.apply(g, la, lo, np.zeros(la.size), 0.0)

        def grid(v):
            return v.reshape(4, 4, SIDE, SIDE).swapaxes(1, 2).reshape(4 * SIDE, 4 * SIDE)
        got = chunkcells.apply(g, grid(la), grid(lo), np.zeros((4 * SIDE, 4 * SIDE)), 0.0)
        self.assertEqual(got.tobytes(), grid(flat).tobytes())
        self.assertGreater(len({c[0] for c in g.calls}), 1, "more than one set of cells in it")

    def test_one_set_of_cells_is_one_call(self):
        g = CellGrader()
        la, lo = samples(self.A)
        chunkcells.apply(g, la, lo, np.zeros(la.size), 0.0)
        self.assertEqual([n for _k, n in g.calls], [la.size])

    def test_groups_asking_for_more_are_split(self):
        """Chunks whose union asks for another set than each alone: one by one."""
        la, lo = samples([(0, 0), (1, 0)])
        got = chunkcells.groups(la, lo, SIDE, lambda a, o: ("alone",) if len(a) == SIDE * SIDE else ("more",))
        self.assertEqual([len(ix) for ix in got], [SIDE * SIDE] * 2)

    def test_across_a_planning_region(self):
        """A chunk with samples of two regions: each region's points by their own cells, as Grader.apply."""
        import geotiles
        la = np.linspace(41.0, 41.01, SIDE * SIDE)
        rx = np.where(np.arange(la.size) % 2 == 0, 5, 6)
        with mock.patch.object(geotiles, "region_of", lambda a, o: (rx[:len(a)], np.full(len(a), 7))):
            got = chunkcells._cells(la, np.full(la.size, -87.6))
        self.assertEqual([c[:2] for c in got], [(5, 7), (6, 7)])

    def test_not_whole_chunks(self):
        g = CellGrader()
        la, lo = samples([(0, 0)])
        out = chunkcells.apply(g, la[:77], lo[:77], np.zeros(77), 0.0)
        self.assertEqual((out.shape, len(g.calls)), ((77,), 1))

    def test_only_for_shared_chunks_and_when_on(self):
        self.assertFalse(chunkcells.ON)
        self.assertFalse(chunkcells.wanted(object(), 0.0, 0.0, heightmap.SIZE))
        with mock.patch.object(chunkcells, "ON", True):
            self.assertTrue(chunkcells.wanted(object(), 0.0, 0.0, heightmap.SIZE))
            self.assertFalse(chunkcells.wanted(None, 0.0, 0.0, heightmap.SIZE))
            self.assertFalse(chunkcells.wanted(object(), 3.0, 0.0, heightmap.SIZE))

    def test_the_switch_is_in_the_key(self):
        with mock.patch.dict("os.environ", {"BNGE_CHUNK_CELLS": "1"}):
            self.assertIn(("BNGE_CHUNK_CELLS", "1"), blockcache.env_key())


if __name__ == "__main__":
    unittest.main()
