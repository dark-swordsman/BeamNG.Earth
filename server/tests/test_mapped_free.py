"""BNGE_MAP_MAPPED_FREE (a fork experiment): a kept layer's views of its mirror file count 0, only those, and the layers
kept that way have a bound of their own."""
import json
import mmap
import os
import sys
import tempfile
import threading
import unittest
from collections import OrderedDict
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import mapdata  # noqa: E402
import mapgeom  # noqa: E402
import maprelease  # noqa: E402

META = json.dumps(dict(crs="EPSG:3857", x0=0.0, y0=0.0, dx=1.0, dy=1.0, nodata=255, files=[]))


class MappedFree(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        p = mock.patch.object(mapdata, "MAPPED_FREE", True)
        p.start()
        self.addCleanup(p.stop)

    def mapped(self, arrays, name="pack.bin"):
        """arrays written as a mirror's pack and opened as the mirror opens it."""
        path = os.path.join(self.dir, name)
        header, _size = mapdata._pack(path, arrays)
        return mapdata._unpack(path, json.loads(json.dumps(header)))

    def raster(self, side=512, name="pack.bin"):
        got = self.mapped({"data": np.arange(side * side, dtype=np.uint32).astype(np.uint8).reshape(side, side),
                           "meta": np.array(META)}, name)
        return got, mapdata._raster_from(got)

    def test_a_raster_of_the_mirror(self):
        arrays, r = self.raster()
        self.assertFalse(r.data.flags.writeable)
        self.assertEqual(mapdata._mapped_nbytes(arrays, r), 512 * 512)
        self.assertLess(maprelease.held_bytes(r), 8192, "and none of it is the process's own")

    def test_arrays_in_memory_count(self):
        arrays, r = self.raster(side=128)       # (under MIRROR_SMALL: read, not mapped)
        self.assertTrue(r.data.flags.writeable)
        self.assertEqual(mapdata._mapped_nbytes(arrays, r), 0)

    def test_memory_that_no_file_backs_counts(self):
        mm = mmap.mmap(-1, 1 << 18)             # (the same type, but the process's own memory)
        arrays = {"data": np.frombuffer(mm, np.uint8).reshape(512, 512), "meta": np.array(META)}
        r = mapdata._raster_from(arrays)
        self.assertEqual(mapdata._mapped_nbytes(arrays, r), 0)
        del arrays, r
        mm.close()

    def test_only_what_the_layer_still_holds(self):
        n = 20_000
        arrays = self.mapped({"ids": np.arange(n).astype("<U8"), "kind": np.ones(n, np.int64),
                              "lonlat": np.zeros((n, 2)), "attr.class": np.full(n, "track", "<U12"),
                              "attr.width": np.zeros(n), "rule.a.feature": np.zeros(n, np.int64),
                              "rule.a.value": np.zeros(n), "rule.a.start": np.zeros(n), "rule.a.end": np.zeros(n)})
        f = mapgeom.Features.from_arrays("water", arrays, "")
        whole = sum(a.nbytes for a in arrays.values())
        self.assertEqual(mapdata._mapped_nbytes(arrays, f), whole)
        f.attrs["class"] = f.attrs["class"].copy()
        f.lonlat = np.array(f.lonlat)
        self.assertEqual(mapdata._mapped_nbytes(arrays, f),
                         whole - arrays["attr.class"].nbytes - arrays["lonlat"].nbytes)

    def test_the_mapped_layers_have_their_own_bound(self):
        md = mapdata.MapData.__new__(mapdata.MapData)
        md._mem, md._mem_bytes, md._mem_lock = OrderedDict(), 0, threading.Lock()

        def keep(i, mapped):
            arrays, r = self.raster(name=f"{i}.bin")
            if mapped:
                r.__dict__["_bnge_mapped"] = mapdata._mapped_nbytes(arrays, r)
            md._remember((str(i), "canopy"), (r, None, 1000))
        with mock.patch.object(mapdata, "MAPPED_LAYERS", 3):
            for i in range(6):
                keep(i, mapped=i != 1)
                if i == 3:
                    with md._mem_lock:
                        md._mem.move_to_end(("0", "canopy"))    # (read again)
        self.assertEqual([k[0] for k in md._mem], ["1", "0", "4", "5"], "the least recently used mapped ones went")
        self.assertEqual(md._mem_bytes, 4000)
        with mock.patch.object(mapdata, "MAPPED_MB", 0.3):      # (one is 0.26 MB)
            keep(6, mapped=True)
        self.assertEqual([k[0] for k in md._mem], ["1", "6"])
        self.assertEqual(md._mem_bytes, 2000)
        self.assertEqual(set(md._mem_mapped), {("6", "canopy")})

    def test_a_cell_read_through_the_cache(self):
        arrays, _r = self.raster()
        arrays["provenance"] = np.array("{}")
        key, counted = mapdata.mapcells.CellKey(14, 100, 200), {}
        for on in (True, False):
            with mock.patch.object(mapdata, "MAPPED_FREE", on):
                md = mapdata.MapData(os.path.join(self.dir, str(on)), fetcher=mock.Mock())
                with mock.patch.object(md, "layer_arrays", return_value=(arrays, True)), \
                        mock.patch.object(md, "versions", return_value={}):
                    r = md.cell(key, ("canopy",)).layers["canopy"]
                self.assertIs(r.data, arrays["data"])
                counted[on] = md._mem_bytes
                self.assertEqual(len(md.__dict__.get("_mem_mapped", ())), int(on))
        self.assertGreater(counted[False], 1.5 * 512 * 512)
        self.assertLess(counted[True], 4096)

    def test_a_file_gone_while_mapped(self):
        _arrays, r = self.raster()
        want = np.array(r.data)
        try:
            os.unlink(os.path.join(self.dir, "pack.bin"))
        except OSError:
            self.skipTest("this system keeps a mapped file")
        np.testing.assert_array_equal(r.data, want)


if __name__ == "__main__":
    unittest.main()
