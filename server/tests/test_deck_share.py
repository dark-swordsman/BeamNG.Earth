"""BNGE_DECK_SHARE (deckshare): a cell's corrected decks made by one process of the run, read by the others."""
import collections
import os
import sys
import tempfile
import threading
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import deckshare  # noqa: E402
import grading  # noqa: E402
import mapcells  # noqa: E402
import revisit  # noqa: E402

KEY = mapcells.CellKey(14, 4200, 6100)
Frame = collections.namedtuple("Frame", "lat0 lon0")
Shared = collections.namedtuple("Shared", "dir")


def planner(root, lat=41.0):
    g = grading._Planner.__new__(grading._Planner)
    g.lock, g.frame, g.shared, g.made = threading.Lock(), Frame(lat, -87.0), Shared(root), 0
    return g


def decks():
    rng = np.random.default_rng(5)
    return {(12.5, -3.0, 4): (rng.normal(size=(7, 2)), 5.25, rng.normal(size=(9, 6))), (1.0, 2.0, 2): None,
            (-7.5, 0.0, 3): (rng.normal(size=(2, 2)), np.float64(3.5), np.full((2, 6), np.nan))}


class DeckShareTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        p = mock.patch.object(deckshare, "ON", True)
        p.start()
        self.addCleanup(p.stop)

    def _ask(self, g, make=None):
        def made(key):
            g.made += 1
            return (make or decks)()
        g._cell_decks_made = made
        return g._cell_deck_patches(KEY)

    @staticmethod
    def _bits(got):
        return [(k, a.tobytes(), type(h), h, r.tobytes(), a.dtype, r.shape) for k, a, h, r in got]

    def test_the_second_process_reads_the_first(self):
        a, b, c = planner(self.root), planner(self.root), planner(self.root, 41.5)
        first, second = self._ask(a), self._ask(b)
        self.assertEqual(self._bits(first), self._bits(second))
        self.assertEqual(len(first), 2)
        self.assertEqual((a.made, b.made), (1, 0))
        self.assertEqual(list(b._dg_memo), list(decks()), "every deck looked at is known, those without a correction too")
        self.assertIsNone(b._dg_memo[(1.0, 2.0, 2)])
        self._ask(c)
        self.assertEqual(c.made, 1, "another frame's decks are its own")
        with mock.patch.object(deckshare, "ON", False):
            self.assertEqual(self._bits(self._ask(planner(self.root))), self._bits(first))

    def test_short_or_failed_is_not_kept(self):
        def short():
            revisit.fault(here=True)
            return decks()
        a, b, c = planner(self.root), planner(self.root), planner(self.root)
        with revisit.scope() as s:
            self._ask(a, short)
        self.assertFalse(s.complete, "the reader is short of it too")
        self.assertEqual(self._ask(b, lambda: None), [])
        self._ask(c)
        self.assertEqual((a.made, b.made, c.made), (1, 1, 1))

    def test_a_damaged_file_is_made_again(self):
        self._ask(planner(self.root))
        p = deckshare.path(planner(self.root), KEY)
        with open(p, "r+b") as f:
            f.seek(60)
            f.write(b"xxxx")
        g = planner(self.root)
        self.assertEqual(len(self._ask(g)), 2)
        self.assertEqual(g.made, 1)

    def test_no_run_no_file(self):
        g = planner(None)
        self.assertEqual(len(self._ask(g)), 2)
        self.assertEqual(os.listdir(self.root), [])


if __name__ == "__main__":
    unittest.main()
