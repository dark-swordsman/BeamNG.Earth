"""The fork's memory switches on a map layer change where its tables and arrays lie, never what they say: tables kept on the
layers read last alone (layerkept, BNGE_LAYER_KEPT), a written road layer reading its own file (roadlayercache._adopt,
BNGE_LAYER_ADOPT), columns of None alone as one value (textcodes.thin, BNGE_EMPTY_COLUMNS)."""
import gc
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import geodesy  # noqa: E402
import layerkept  # noqa: E402
import mapdata  # noqa: E402
import mapgeom  # noqa: E402
import roadlayercache as rc  # noqa: E402
import roads  # noqa: E402
import textcodes  # noqa: E402
from test_roadlayercache import layer  # noqa: E402


def columns(f):
    return {k: (v.dtype, v.shape, np.asarray(v).tobytes()) for k, v in rc._columns(f)
            if v is not None and not v.dtype.hasobject}


class LayerKeptTest(unittest.TestCase):
    def setUp(self):
        layerkept._kept.clear()

    def test_the_layers_read_last_keep_theirs(self):
        fs = [layer() for _ in range(4)]
        with mock.patch.object(layerkept, "N", 2):
            want = [roads._lane_flow_ids(f).tobytes() for f in fs]
            self.assertEqual(["_lane_flow_ids" in f.__dict__ for f in fs], [False, False, True, True])
            roads._lane_flow_ids(fs[2])             # (read again: the last now)
            self.assertEqual([roads._lane_flow_ids(fs[0]).tobytes()], want[:1])
            self.assertEqual(["_lane_flow_ids" in f.__dict__ for f in fs], [True, False, True, False])
            self.assertEqual([roads._lane_flow_ids(f).tobytes() for f in fs], want)

    def test_off_every_layer_keeps_them(self):
        fs = [layer() for _ in range(4)]
        with mock.patch.object(layerkept, "N", 0):
            for f in fs:
                roads._lane_flow_ids(f)
        self.assertTrue(all("_lane_flow_ids" in f.__dict__ for f in fs))
        self.assertFalse(layerkept._kept)

    def test_a_layer_let_go_is_not_held(self):
        with mock.patch.object(layerkept, "N", 1):
            f = layer()
            layerkept.read(f, "_ecef")
            ref = layerkept._kept["_ecef"][id(f)]
            del f
            gc.collect()
            self.assertIsNone(ref())
            layerkept.read(layer(), "_ecef")        # (its dead entry goes, no error)

    def test_positions_the_same_in_every_frame(self):
        frames = [geodesy.EnuFrame(la, 1.0, 0.0) for la in (1.0, 1.1, 1.2, 1.3)]
        got = []
        for n in (0, 1):
            fs = [layer() for _ in range(3)]
            with mock.patch.object(layerkept, "N", n):
                got.append([f.xy_in(fr).tobytes() for fr in frames for f in fs])
        self.assertEqual(got[0], got[1])


class AdoptTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.d = os.path.join(self.dir, "5.dec")
        for p in (mock.patch.object(mapdata, "SHARED_LAYERS", True), mock.patch.object(mapdata, "MIRROR_SMALL", 0),
                  mock.patch.object(rc, "ADOPT", True)):
            p.start()
            self.addCleanup(p.stop)

    def kept(self, f, change=None):
        own = dict(rc._columns(f))
        with rc._cv:                                # (the writer waits: the change comes before its write)
            rc.store_later(self.d, "k", f, [])
            if change:
                change(f)
        self.assertTrue(rc.flush(10))
        return own

    def test_the_same_layer_read_only_from_the_file(self):
        f, want = layer(), columns(layer())
        own = self.kept(f)
        self.assertEqual(columns(f), want)
        self.assertEqual(f.attrs["osm_gauge"].tolist(), [None, "1435", None])
        for k, v in rc._columns(f):
            if v is not None and not v.dtype.hasobject:
                self.assertIsNot(v, own[k], k)
                self.assertFalse(v.flags.writeable, k)

    def test_with_its_text_coded(self):
        if not hasattr(textcodes.fast._ef, "TextRows"):
            self.skipTest("the kernel has no TextRows")
        with mock.patch.object(textcodes, "ON", True):
            f, want = layer(), layer()
            f.ids, f.attrs["class"] = textcodes.Text.of(f.ids), textcodes.Text.of(f.attrs["class"])
            own = self.kept(f)
            self.assertIsInstance(f.ids, textcodes.Text)
            self.assertIsNot(f.ids, own["f.ids"])
            self.assertEqual(f.ids.tolist(), want.ids.tolist())
            self.assertEqual(f.attrs["class"].tolist(), want.attrs["class"].tolist())

    def test_an_array_replaced_meanwhile_stays(self):
        new = np.array(["x", "y", "z"])

        def change(f):
            f.attrs["class"] = new
        f = layer()
        self.kept(f, change)
        self.assertIs(f.attrs["class"], new)
        self.assertFalse(f.lonlat.flags.writeable)

    def test_not_written_its_own_stay(self):
        f = layer()
        with mock.patch.object(rc, "_write", return_value=0):
            own = self.kept(f)
        self.assertTrue(all(v is own[k] for k, v in rc._columns(f)))

    def test_off_its_own_stay(self):
        f = layer()
        with mock.patch.object(rc, "ADOPT", False):
            own = self.kept(f)
        self.assertTrue(all(v is own[k] for k, v in rc._columns(f)))


class EmptyColumnsTest(unittest.TestCase):
    def test_none_alone_as_one_value(self):
        f = layer()
        f.attrs["osm_hov"] = np.full(3, None, object)
        f.attrs["osm_mid"] = np.array([None, 5, None], object)
        textcodes.thin(f)
        self.assertEqual(f.attrs["osm_hov"].strides, (0,))
        self.assertEqual(f.attrs["osm_hov"].tolist(), [None] * 3)
        self.assertEqual(f.attrs["osm_hov"][np.array([0, 2])].tolist(), [None] * 2)
        self.assertEqual(f.attrs["osm_mid"].tolist(), [None, 5, None])
        self.assertNotEqual(f.attrs["osm_mid"].strides, (0,))
        self.assertNotEqual(f.attrs["osm_gauge"].strides, (0,))

    def test_kept_and_read_back(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(textcodes, "EMPTY", True):
            f = layer()
            f.attrs["osm_hov"] = np.full(3, None, object)
            textcodes.thin(f)
            self.assertGreater(rc.store(os.path.join(t, "5.dec"), "k", f, []), 0)
            g = rc.load(os.path.join(t, "5.dec"), "k", lambda c: None)
            self.assertEqual(g.attrs["osm_hov"].tolist(), [None] * 3)
            self.assertEqual(g.attrs["osm_hov"].strides, (0,))
            self.assertEqual(g.attrs["osm_gauge"].tolist(), [None, "1435", None])


if __name__ == "__main__":
    unittest.main()
