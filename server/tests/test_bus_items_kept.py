"""BNGE_BUS_ITEMS_KEPT (busstations._keep_rows): the rows station layouts read, kept for the last layers only."""
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
import busstations as bs  # noqa: E402
from test_roads import FRAME, features  # noqa: E402


def layer(k):
    return features([[(10.0 * k, 0.0), (10.0 * k, 40.0)], [(0.0, 5.0 * k), (30.0, 5.0 * k)]], ["footway", "service"]).localize(FRAME)


def rows(fs):
    return repr(bs.items_to_json(bs.items_from_layers(FRAME, {"roads": fs})))


class Kept(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.object(bs, "ITEMS_KEPT", 2), mock.patch.object(bs, "_kept_rows", bs.OrderedDict())):
            p.start()
            self.addCleanup(p.stop)

    def test_the_same_rows_and_only_the_last_layers_hold_them(self):
        fs = [layer(k) for k in range(5)]
        with mock.patch.object(bs, "ITEMS_KEPT", 0):
            want = rows([layer(k) for k in range(5)])
        self.assertEqual(rows(fs), want)
        self.assertEqual(["_bs_items" in f.__dict__ for f in fs], [False] * 3 + [True] * 2)
        self.assertEqual(rows(fs), want, "made again")

    def test_a_layer_read_again_stays(self):
        fs = [layer(k) for k in range(3)]
        rows(fs[:2])
        rows(fs[:1])
        rows(fs[2:])
        self.assertEqual(["_bs_items" in f.__dict__ for f in fs], [True, False, True])

    def test_a_layer_gone_from_memory_is_no_trouble(self):
        rows([layer(1)])
        rows([layer(2), layer(3)])
        self.assertEqual(len(bs._kept_rows), 2)


if __name__ == "__main__":
    unittest.main()
