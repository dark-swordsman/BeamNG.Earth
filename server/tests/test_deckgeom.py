"""BNGE_DECK_GEOM: the chain's pair tests by boxes and the kept tagged outlines give the loops' results."""
import json
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bridgetypes as bt
import deckgeom
import geodesy
import roads

FRAME = geodesy.EnuFrame(41.8, -87.6)


class Spec:
    def __init__(self, width, link):
        self.width, self.link = width, link


def both(fn):
    was, got = deckgeom.ON, []
    try:
        for on in (False, True):
            deckgeom.ON = on
            got.append(fn())
    finally:
        deckgeom.ON = was
    return got


def flat(v):
    if isinstance(v, np.ndarray):
        return v.dtype.str, v.shape, v.tobytes()
    if isinstance(v, (list, tuple)):
        return [flat(x) for x in v]
    if isinstance(v, dict):
        return [(k, flat(x)) for k, x in v.items()]
    return repr(v)


def network(rng, n):
    """n deck parts, many from another's end or from beside one: forks, joints within and just past the limits."""
    lines, specs = [], []
    for i in range(n):
        k = int(rng.integers(2, 30))
        a = rng.uniform(0, 6.28) + np.cumsum(rng.normal(0, .06, k))
        p = np.cumsum(np.c_[np.cos(a), np.sin(a)] * 4, 0)
        if lines and rng.random() < 0.8:
            q = lines[int(rng.integers(0, len(lines)))]
            m = int(rng.integers(0, len(q)))
            at = q[m] + rng.choice([0, 0.3, 0.75, 1.0, 5.0, 6.0]) * np.array([1.0, 0.0])
            if m + 1 < len(q) and rng.random() < 0.6:       # beside it for a way
                t = q[m + 1] - q[m]
                t = t / np.hypot(*t)
                ph = np.linspace(0, .25, k)
                p = np.cumsum(np.c_[t[0] * np.cos(ph) - t[1] * np.sin(ph), t[0] * np.sin(ph) + t[1] * np.cos(ph)] * 4, 0)
            p = p - p[0] + at
        else:
            p = p + rng.uniform(-300, 300, 2)
        lines.append(p[::-1].copy() if rng.random() < .3 else p)
        specs.append(Spec(float(rng.choice([4.0, 6.0, 10.0, 14.0])), bool(rng.random() < .5)))
    return lines, specs


class Layer:
    def __init__(self, rng, n, first, ids=True):
        self.kind, tags, sub, name, self._parts = [], [], [], [], []
        for i in range(n):
            e, m = rng.uniform(-200, 200, 2)
            w, h = rng.uniform(20, 300, 2)
            la, lo, _ = FRAME.enu_to_geodetic(np.array([e, e + w, e + w, e, e]), np.array([m, m, m + h, m + h, m]),
                                              np.zeros(5))
            t = {}
            if rng.random() < .7:
                t["bridge:structure"] = str(rng.choice(["arch", "truss", "beam", "suspension"]))
            if rng.random() < .5:
                t["colour"] = str(rng.choice(["red", "#336699", "green"]))
            tags.append(json.dumps(t) if rng.random() < .9 else '{"colour": bridge:structure')
            sub.append(str(rng.choice(["bridge", "bridge", "pier"])))
            name.append(str(rng.choice(["", "", "A Bridge"])))
            self.kind.append(int(rng.choice([3, 3, 3, 2])))
            ring = np.c_[lo, la]
            self._parts.append([[ring]] + ([[ring[:3]], [ring + 0.001]] if rng.random() < .3 else []))
        self.kind = np.array(self.kind, np.uint8)
        if ids:
            self.ids = np.array([f"f{(first + i) // 2}" for i in range(n)], object)     # (repeated ids)
        self.attrs = {"tags": np.array(tags, object), "subtype": np.array(sub, object), "name": np.array(name, object)}

    def __len__(self):
        return len(self.kind)

    def parts(self, i):
        return self._parts[i]


class Same(unittest.TestCase):
    def test_tie_and_end_step(self):
        rng = np.random.default_rng(8)
        moved = steps = 0
        for turn in range(60):
            lines, specs = network(rng, int(rng.integers(1, 40)))
            zs = [rng.uniform(5, 6) + np.cumsum(rng.normal(0, .03, len(p))) for p in lines]
            if turn % 7 == 0:
                zs[0][0] = np.nan
            if turn % 5 == 0 and len(lines) > 3:            # a part of one point
                lines[2], zs[2] = lines[2][:1], zs[2][:1]
            measured = [bool(v) for v in rng.integers(0, 2, len(lines))] if turn % 2 else None
            a, b = both(lambda: roads._tie_beside(lines, zs, specs, measured))
            self.assertEqual(flat(a), flat(b))
            moved += sum(bool((x != z)[np.isfinite(z)].any()) for x, z in zip(a, zs))
            a, b = both(lambda: roads._end_step(lines, zs))
            self.assertEqual(repr(a), repr(b))
            steps += a > 0
        self.assertGreater(moved, 20)
        self.assertGreater(steps, 30)

    def test_ends_exactly_at_the_limit(self):
        for d in (0.75, np.nextafter(0.75, 0), np.nextafter(0.75, 1), 0.45, 0.6):
            for x, y in ((d, 0.0), (0.0, -d), (0.45, 0.6), (-0.6, 0.45)):
                lines = [np.array([[0.0, 0.0], [9.0, 0.0]]), np.array([[x, y], [x, y - 30.0]])]
                zs = [np.array([0.0, 5.0]), np.array([0.0, 2.0])]
                a, b = both(lambda: roads._end_step(lines, zs))
                self.assertEqual(repr(a), repr(b))

    def test_tagged_outlines(self):
        rng = np.random.default_rng(9)
        found = [0, 0]
        for turn in range(60):
            layers = [Layer(rng, int(rng.integers(0, 9)), 4 * i, ids=bool(turn % 5)) for i in range(3)] + [None]
            for _ in range(3):              # (more chains on the same layers: the kept rows)
                parts = []
                for _p in range(int(rng.integers(1, 5))):
                    a = rng.uniform(0, 6.28)
                    xy = rng.uniform(-300, 300, 2) + np.arange(int(rng.integers(1, 60)))[:, None] * 4 * \
                        np.array([np.cos(a), np.sin(a)])
                    parts.append((xy, np.zeros(len(xy)), 8.0))
                a, b = both(lambda: bt._osm_outlines(FRAME, parts, layers))
                self.assertEqual(flat(a), flat(b))
                found[0] += len(a)
                for key in ("colour", "bridge:structure"):
                    a, b = both(lambda: bt._osm_tagged(FRAME, parts, layers, key, True))
                    self.assertEqual(flat(a), flat(b))
                    found[1] += a is not None
        self.assertTrue(all(v > 15 for v in found), found)

    def test_another_frame_gets_its_own_rings(self):
        layer = Layer(np.random.default_rng(1), 8, 0)
        parts = [(np.c_[np.arange(-300.0, 300.0, 4.0), np.zeros(150)], np.zeros(150), 8.0)]
        for fr in (FRAME, geodesy.EnuFrame(41.8005, -87.6005), FRAME):
            a, b = both(lambda: bt._osm_outlines(fr, parts, [layer]))
            self.assertEqual(flat(a), flat(b))

    def test_clear_of_roads(self):
        rng = np.random.default_rng(10)
        got = []
        for _ in range(300):
            foot = rng.uniform(-3, 3, (9, 2))
            lines = [np.cumsum(rng.uniform(-9, 9, (int(rng.integers(1, 6)), 2)), 0) + rng.uniform(-40, 40, 2)
                     for _ in range(6)]
            a, b = both(lambda: bt._clear_of_roads(foot, lines, 4.0))
            self.assertEqual(a, b)
            got.append(a)
        self.assertTrue(any(got) and not all(got))
        for d in (4.0, np.nextafter(4.0, 0), np.nextafter(4.0, 9)):
            a, b = both(lambda: bt._clear_of_roads(np.zeros((1, 2)), [np.array([[d, -9.0], [d, 9.0]])], 4.0))
            self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
