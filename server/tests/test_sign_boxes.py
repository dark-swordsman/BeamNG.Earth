"""BNGE_SIGN_BOXES: deck boxes and the slide test leave out only what the full tests would refuse."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import exitsigns
import test_exit_signs as base


def chunks_of(rng, n):
    out = []
    for i in range(n):
        k = int(rng.integers(1, 7))
        pts = np.c_[np.cumsum(rng.uniform(-30, 30, (k, 2)), 0) + rng.uniform(-200, 200, 2), np.zeros(k)]
        if k > 2 and i % 5 == 0:
            pts[1] = pts[0]                      # (a repeated vertex)
        c = {"deck": bool(i % 7), "n": pts, "w": float(rng.uniform(0, 20))}
        if i % 11 == 0:
            del c["w"]
        out.append(c)
    return out


class Boxes(unittest.TestCase):
    def test_on_deck(self):
        rng = np.random.default_rng(3)
        hits = 0
        for _ in range(40):
            chunks = chunks_of(rng, int(rng.integers(0, 30)))
            fast = exitsigns.Decks(chunks)
            self.assertEqual(len(fast), len(chunks))
            for q in rng.uniform(-260, 260, (60, 2)):
                r = float(rng.uniform(0, 6))
                a = exitsigns._on_deck(q, chunks, r)
                hits += a
                self.assertEqual(exitsigns._on_deck(q, fast, r), a)
        self.assertGreater(hits, 50)

    def test_on_deck_at_the_limit(self):
        chunks = [{"deck": True, "n": np.array([[0., 0., 0.], [100., 0., 0.]]), "w": 10.}]
        fast = exitsigns.Decks(chunks)
        for x, y in ((50., 7.), (107., 0.), (-7., 0.), (50., -7.)):       # exactly half the width + radius away
            for f in (1 - 1e-15, 1., 1 + 1e-15, 1 - 1e-9, 1 + 1e-9):
                q = np.array([x if x == 50. else x * f, y * f])
                self.assertEqual(exitsigns._on_deck(q, chunks, 2.), exitsigns._on_deck(q, fast, 2.))

    def test_places_the_same_signs_in_every_tile(self):
        rows, obj = base.fixture()
        flat = lambda lat, lon: np.zeros_like(np.asarray(lat, dtype=float))
        rng = np.random.default_rng(5)
        was, n = exitsigns.BOXES, 0
        try:
            whole = None
            for turn in range(60):
                if whole is None or turn % 3:
                    x, y = rng.uniform(-1800, 200), rng.uniform(-150, 100)
                    box = (x, y, x + 256., y + 256.)
                if turn == 0:
                    box = (-3000., -3000., 3000., 3000.)
                elif turn % 3 == 0:                  # an edge exactly through a sign, both ways
                    c = whole[turn % len(whole)]["centre"]
                    box = (c[0], c[1], c[0] + 256., c[1] + 256.) if turn % 2 else (c[0] - 256., c[1] - 256., c[0], c[1])
                chunks = chunks_of(rng, 12)
                for c in chunks:
                    c["n"][:, 0] = c["n"][:, 0] * 4 - 800.
                if turn == 0:
                    chunks = []
                got = []
                for on in (False, True):
                    exitsigns.BOXES = on
                    got.append(exitsigns.place(base.FRAME, [obj], rows, box, flat, chunks, link_ids={"ramp"}))
                if whole is None:
                    whole = got[0]
                n += len(got[0])
                self.assertEqual(repr(got[0]), repr(got[1]))
        finally:
            exitsigns.BOXES = was
        self.assertGreater(n, 15)


if __name__ == "__main__":
    unittest.main()
