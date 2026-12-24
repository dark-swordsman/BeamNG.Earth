"""BNGE_TUNNEL_SPOT (a fork experiment): a teleport's tunnel floor question solves the tunnels whose mapped line comes
near the spot alone, and its answer is the one of every tunnel in the box."""
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import earthd  # noqa: E402
import geodesy  # noqa: E402
import roadmesh  # noqa: E402
import roads  # noqa: E402
import tunnelspot  # noqa: E402
from test_roads import LAT, LON, features  # noqa: E402

ROADS = [("plain", [(-50.0, 0.0), (50.0, 0.0)]),
         ("over", [(-200.0, 3.0), (200.0, 3.0)]),
         # (its box holds the spot, its line passes ~140 m off: the case that cost a chain and its ends' plans)
         ("diagonal", [(-300.0, 100.0), (100.0, -300.0)]),
         ("far", [(500.0, 500.0), (900.0, 500.0)])]
ROADS.sort()                # (a layer's ids ascend)


def layer():
    return features([ln for _i, ln in ROADS], ["residential"] * len(ROADS), ids=[i for i, _ln in ROADS],
                    flags=[(k, "is_tunnel") for k, (i, _ln) in enumerate(ROADS) if i != "plain"])


class Features(unittest.TestCase):
    def setUp(self):
        self.frame = geodesy.EnuFrame(LAT, LON, 0.0)
        self.feats = layer()

    def test_the_tunnels_whose_line_is_near(self):
        self.assertEqual(tunnelspot.features([self.feats, None], self.frame, 0.0, 0.0), {"over"})
        self.assertEqual(tunnelspot.features([self.feats], self.frame, -100.0, -100.0), {"diagonal"})
        self.assertEqual(tunnelspot.features([self.feats], self.frame, 0.0, 300.0), set())

    def test_the_margin_is_past_the_tube_and_what_a_solve_moves(self):
        spec = roads.tunnel_specs(self.feats)[self.feats.index("over")]
        reach = spec.width / 2 + roadmesh.TUNNEL_SHOULDER + tunnelspot.MARGIN_M
        self.assertGreater(tunnelspot.MARGIN_M, roads.PORTAL_EXTEND_MAX_M)
        self.assertEqual(tunnelspot.features([self.feats], self.frame, 0.0, 3.0 + reach - 0.5), {"over"})
        self.assertEqual(tunnelspot.features([self.feats], self.frame, 0.0, 3.0 + reach + 0.5), set())

    def test_a_line_that_cannot_be_measured_is_near(self):
        self.feats.lonlat = np.array(self.feats.lonlat)
        i = self.feats.index("far")
        self.feats.parts(i)[0][0][0] = np.nan
        self.assertIn("far", tunnelspot.features([self.feats], self.frame, 0.0, 300.0))


class Floor(unittest.TestCase):
    """earthd.Server.tunnel_floor over a chain view that solves what it is asked."""

    def ask(self, on, e, n):
        feats = layer()
        frame = geodesy.EnuFrame(LAT, LON, 0.0)
        asked = []

        class View:
            def parts(self, cells, box, features=None):
                out = []
                for i, fid in enumerate(feats.ids):
                    spec = roads.tunnel_specs(feats)[i]
                    if spec is None or (features is not None and str(fid) not in features):
                        continue
                    asked.append(str(fid))
                    ll = np.asarray(feats.parts(i)[0][0])
                    x, y, _ = frame.geodetic_to_enu(ll[:, 1], ll[:, 0], np.zeros(len(ll)))
                    out.append((str(fid), spec, np.stack([x, y], 1), np.array([5.0, 7.0]), 0.0))
                return out
        s = SimpleNamespace(
            mapdata=SimpleNamespace(cell=lambda key, layers, kind: SimpleNamespace(layers={"roads": feats})),
            grader_for=mock.Mock(return_value=None), tunnels_of=mock.Mock())
        anchor = SimpleNamespace(id=1, frame=frame, tunnels=View())
        with mock.patch.object(tunnelspot, "ON", on):
            return earthd.Server.tunnel_floor(s, anchor, e, n), sorted(set(asked)), s.tunnels_of.called

    def test_the_same_floor_from_fewer_chains(self):
        for e, n in ((0.0, 3.0), (30.0, 5.0), (-100.0, -100.0), (0.0, 60.0), (0.0, 300.0), (190.0, 3.0)):
            old, _all, _made = self.ask(False, e, n)
            new, asked, _made = self.ask(True, e, n)
            self.assertEqual(old, new, (e, n))
            self.assertLess(len(asked), 3)
        self.assertIsNotNone(self.ask(True, 0.0, 3.0)[0])

    def test_none_near_makes_no_profiles(self):
        self.assertEqual(self.ask(True, 0.0, 300.0), (None, [], False))
        self.assertTrue(self.ask(False, 0.0, 300.0)[2])


if __name__ == "__main__":
    unittest.main()
