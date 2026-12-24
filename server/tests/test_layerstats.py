"""layerstats (BNGE_MAP_STATS, a fork diagnostic): each step's own time, repeats and failures counted, nothing with the
switch off, and one line of it all."""
import os
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import layerstats  # noqa: E402


class Clock:
    """Stands in for layerstats' time module: wall and this thread's CPU moved by hand."""

    def __init__(self):
        self.w = self.c = 100.0

    def perf_counter(self):
        return self.w

    def thread_time(self):
        return self.c

    def run(self, wall, cpu=0.0):
        self.w += wall
        self.c += cpu


class LayerStats(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        for n, v in (("ON", True), ("time", self.clock), ("_layers", {}), ("_seen", set()), ("_askers", {}), ("_unkept", {}),
                     ("_here", threading.local())):
            p = mock.patch.object(layerstats, n, v)
            p.start()
            self.addCleanup(p.stop)

    def steps(self, layer):
        return {s: (round(w, 6), round(c, 6)) for s, (w, c) in layerstats._layers[layer][7].items()}

    def test_off(self):
        with mock.patch.object(layerstats, "ON", False):
            self.assertIsNone(layerstats.begin("a", "roads"))
            self.assertIs(layerstats.span("read"), layerstats.span("fetch"))
            layerstats.asked("roads")
            layerstats.end(None)
        self.assertEqual((layerstats._layers, layerstats._askers), ({}, {}))
        self.assertIsNone(layerstats.line())

    def test_steps_are_their_own_time(self):
        r = layerstats.begin("a", "roads")
        self.clock.run(1, 0.5)
        with layerstats.span("build"):
            self.clock.run(2, 1)
            with layerstats.span("fetch"):
                self.clock.run(4)
            with layerstats.span("read"):
                self.clock.run(8, 0.25)
            self.clock.run(16)
        r.mark("load")
        self.clock.run(32, 32)
        r.nbytes = 10
        layerstats.end(r)
        self.assertEqual(self.steps("roads"), {"load": (1, 0.5), "build": (18, 1), "fetch": (4, 0), "read": (8, 0.25),
                                               "rest": (32, 32)})
        a = layerstats._layers["roads"]
        self.assertEqual(a[5], sum(w for w, _c in a[7].values()), "the steps add up to the whole")
        self.assertEqual(a[6], sum(c for _w, c in a[7].values()))

    def test_a_step_that_raises_is_counted_and_the_load_failed(self):
        r = layerstats.begin("a", "water")
        with self.assertRaises(ValueError):
            with layerstats.span("fetch"):
                self.clock.run(3)
                raise ValueError
        layerstats.end(r)
        self.assertEqual(layerstats._layers["water"][:4], [1, 0, 0, 1])
        self.assertEqual(self.steps("water")["fetch"], (3, 0))
        again = layerstats.begin("a", "water")
        again.nbytes = 1
        layerstats.end(again)
        self.assertEqual(layerstats._layers["water"][1], 0, "one that failed was not loaded: no repeat")

    def test_repeats_by_cell_and_layer(self):
        for cell, layer in (("a", "roads"), ("a", "roads"), ("b", "roads"), ("a", "water"), ("a", "roads")):
            r = layerstats.begin(cell, layer)
            r.nbytes = 5
            layerstats.end(r)
        self.assertEqual({n: a[:2] for n, a in layerstats._layers.items()}, {"roads": [4, 2], "water": [1, 0]})

    def test_a_load_inside_a_load(self):
        outer = layerstats.begin("a", "buildings")
        inner = layerstats.begin("b", "roads")
        with layerstats.span("read"):
            self.clock.run(1)
        layerstats.end(inner)
        with layerstats.span("read"):
            self.clock.run(2)
        layerstats.end(outer)
        self.assertEqual((self.steps("roads")["read"], self.steps("buildings")["read"]), ((1, 0), (2, 0)))
        self.assertIs(layerstats.span("read"), layerstats._nothing, "none under way on this thread")

    def test_the_line_and_who_asked(self):
        def fence_rows():
            infra_fn = lambda: layerstats.asked("roads")    # noqa: E731
            infra_fn()
        fence_rows()
        fence_rows()
        r = layerstats.begin("a", "roads")
        self.clock.run(1.5, 0.25)
        r.restored, r.nbytes = True, 3_000_000
        r.mark("restore")
        layerstats.end(r)
        text = layerstats.line()
        self.assertIn("roads 1 loads 0 repeats 1 restored 0 failed 3 MB 1.50/0.25 s (restore 1.50/0.25", text)
        self.assertIn("asked by test_layerstats.fence_rows 2", text)
        self.assertNotIn("not kept", text)
        for why in ("fault", "split", "split"):
            layerstats.unkept(why)
        self.assertTrue(layerstats.line().endswith("; roads not kept: split 2, fault 1"), layerstats.line())
        self.assertNotIn("\n", text)

    def test_forgotten_in_a_forked_child(self):
        layerstats.end(layerstats.begin("a", "roads"))
        with mock.patch.object(layerstats, "_lock", layerstats._lock):
            layerstats._forget()
        self.assertIsNone(layerstats.line())


if __name__ == "__main__":
    unittest.main()
