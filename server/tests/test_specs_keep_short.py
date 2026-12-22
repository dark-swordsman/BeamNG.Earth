"""Fork experiment BNGE_SPECS_KEEP_SHORT (roads._road_specs_kept): road specs made on a layer whose every fault was the
replay of a value already kept on that same layer are kept on the layer's side table and handed back with the fault
replayed. Same specs as making them again, the same faults seen by the reader, and a making with any other fault is
not kept."""
import os
import sys
import time
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import geodesy  # noqa: E402
import mapgeom  # noqa: E402
import revisit  # noqa: E402
import roads  # noqa: E402

FRAME = geodesy.EnuFrame(41.8675, -87.6278, 0.0)


def _layer(marked=True):
    """A small street grid (residential, a primary, a oneway, a service road), its layer marked short when marked."""
    lines = [[(0.0, 0.0), (200.0, 0.0)], [(200.0, 0.0), (400.0, 0.0)], [(200.0, 0.0), (200.0, 200.0)],
             [(0.0, 100.0), (400.0, 100.0)], [(100.0, -50.0), (100.0, 150.0)]]
    coords, n = [], len(lines)
    for ln in lines:
        e, nn = np.array(ln).T
        lat, lon, _ = FRAME.enu_to_geodetic(e, nn, 0.0)
        coords += list(zip(np.asarray(lon), np.asarray(lat)))
    attrs = {"class": np.array(["residential", "residential", "primary", "secondary", "service"]),
             "subtype": np.array(["road"] * n),
             "osm_oneway": np.array([None, None, None, "yes", None], object)}
    f = mapgeom.Features(layer="roads", ids=np.array([f"w{i}" for i in range(n)]),
                         kind=np.full(n, mapgeom.LINE, np.uint8), part_off=np.arange(n + 1, dtype=np.int64),
                         ring_off=np.arange(n + 1, dtype=np.int64), coord_off=np.arange(n + 1, dtype=np.int64) * 2,
                         lonlat=np.array(coords, np.float64), attrs=attrs, rules={})
    if marked:
        f.__dict__["_bnge_short"] = [time.monotonic()]
    return f


def _town(la, lo):
    return np.ones(np.shape(la), bool)


def _faults(fn):
    """(value, here faults, lidar faults) of fn() in this thread."""
    f0, l0 = revisit.thread_faults(), revisit.thread_lidar_faults()
    v = fn()
    return v, revisit.thread_faults() - f0, revisit.thread_lidar_faults() - l0


class KeepShortTest(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(roads._FACTS_MEM, clear=True)
        p.start()
        self.addCleanup(p.stop)

    def _made(self):
        return roads._MADE["specs"]

    def test_off_makes_again_on_keeps_same_specs(self):
        for urban in (None, _town):
            with self.subTest(urban=urban is not None):
                with mock.patch.object(roads, "SPECS_KEEP_SHORT", False):
                    f = _layer()
                    off1, h1, _ = _faults(lambda: roads.road_specs(f, urban))
                    m0 = self._made()
                    off2, h2, _ = _faults(lambda: roads.road_specs(f, urban))
                    self.assertEqual(self._made(), m0 + 1, "off: made again on a marked layer (today's behaviour)")
                    self.assertGreater(h1, 0, "a marked layer's specs fault their reader")
                    self.assertGreater(h2, 0)
                self.assertEqual(off1, off2)
                with mock.patch.object(roads, "SPECS_KEEP_SHORT", True):
                    g = _layer()
                    on1, g1, gl1 = _faults(lambda: roads.road_specs(g, urban))
                    m0 = self._made()
                    for _ in range(3):
                        on2, g2, gl2 = _faults(lambda: roads.road_specs(g, urban))
                        self.assertEqual(self._made(), m0, "on: handed back, not made again")
                        self.assertEqual(on2, on1)
                        self.assertGreater(g2, 0, "the fault replayed to every reader")
                        self.assertEqual(gl2, gl1)
                self.assertEqual(on1, off1, "the same specs, field for field")
                self.assertEqual([None if s is None else tuple(s) for s in on1],
                                 [None if s is None else tuple(s) for s in off1])

    def test_measured_widths_kept_too(self):
        table = {"w0": (9.0, 2.0), "w2": (14.0, 3.0)}

        def widths(fid, lonlat):            # (roadwidth's widths(id, lonlat) -> (carriageway m, sidewalk m) or None)
            return table.get(str(fid))
        with mock.patch.object(roads, "SPECS_KEEP_SHORT", False):
            want = roads.road_specs(_layer(), _town, widths)
        with mock.patch.object(roads, "SPECS_KEEP_SHORT", True):
            g = _layer()
            a = roads.road_specs(g, _town, widths)
            m0 = self._made()
            b, h, _ = _faults(lambda: roads.road_specs(g, _town, widths))
            self.assertEqual(self._made(), m0)
            self.assertGreater(h, 0)
        self.assertEqual(a, want)
        self.assertEqual(b, want)

    def test_a_fault_of_anything_else_is_not_kept(self):
        """A making that read something short elsewhere (a fault not replayed from the layer's own values) is made
        again next time, as today."""
        real = roads._road_specs

        def faulting(*a, **kw):
            revisit.fault(here=True)        # (a download not there yet, say)
            return real(*a, **kw)
        with mock.patch.object(roads, "SPECS_KEEP_SHORT", True), mock.patch.object(roads, "_road_specs", faulting):
            g = _layer()
            roads.road_specs(g)
            m0 = self._made()
            roads.road_specs(g)
            self.assertEqual(self._made(), m0 + 1)
            self.assertNotIn("_specs_short", g.__dict__)

    def test_a_ttl_answer_is_not_kept(self):
        real = roads._road_specs

        def ttl(*a, **kw):
            revisit.expires(time.time() + 60.0)  # (a remembered miss read in the making)
            return real(*a, **kw)
        with mock.patch.object(roads, "SPECS_KEEP_SHORT", True), mock.patch.object(roads, "_road_specs", ttl):
            g = _layer()
            roads.road_specs(g)
            m0 = self._made()
            roads.road_specs(g)
            self.assertEqual(self._made(), m0 + 1)

    def test_clean_layer_unchanged(self):
        """An unmarked layer's specs are kept by the memo as before, nothing on the side table."""
        with mock.patch.object(roads, "SPECS_KEEP_SHORT", True):
            g = _layer(marked=False)
            a, h, _ = _faults(lambda: roads.road_specs(g))
            m0 = self._made()
            b, h2, _ = _faults(lambda: roads.road_specs(g))
            self.assertEqual(self._made(), m0)
            self.assertEqual((h, h2), (0, 0))
            self.assertNotIn("_specs_short", g.__dict__)
        with mock.patch.object(roads, "SPECS_KEEP_SHORT", False):
            self.assertEqual(roads.road_specs(_layer(marked=False)), a)

    def test_other_layer_replays_not_counted(self):
        """A replay of another layer's kept value (a neighbour) is not this layer's: not kept."""
        other = _layer()
        roads._short_put(other.__dict__, "_x", 1, "ordinary")
        real = roads._road_specs

        def neighbour(feats, *a, **kw):
            roads._short_get(other.__dict__, "_x")
            return real(feats, *a, **kw)
        with mock.patch.object(roads, "SPECS_KEEP_SHORT", True), mock.patch.object(roads, "_road_specs", neighbour):
            g = _layer()
            roads.road_specs(g)
            m0 = self._made()
            roads.road_specs(g)
            self.assertEqual(self._made(), m0 + 1)


if __name__ == "__main__":
    unittest.main()
