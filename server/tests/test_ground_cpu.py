"""The ground side's CPU switches (docs/research/server-cpu-02-ground.md): the same bytes with each on and off."""
import os
import sys
import tempfile
import unittest
import unittest.mock

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bc7  # noqa: E402
import buildings  # noqa: E402
import fast  # noqa: E402
import genground  # noqa: E402
import geodesy  # noqa: E402
import heightmap  # noqa: E402
import mapgeom  # noqa: E402
import maprasters  # noqa: E402
import markings  # noqa: E402
import paintlist  # noqa: E402
import railprofile  # noqa: E402
import railways  # noqa: E402
import revisit  # noqa: E402
import roads  # noqa: E402
import surface  # noqa: E402
from test_roads import FRAME, features  # noqa: E402

BRIDGE = np.array([[-10.0, 0.0], [0.0, 0.0], [10.0, 0.0]])
ROAD = np.array([[0.0, -40.0], [0.0, 0.0], [0.0, 40.0]])


class Ground:
    """An elevation of planes and steps that counts its reads and can be short of a sheet."""
    def __init__(self, f):
        self.f, self.reads, self.short = f, 0, False

    def __call__(self, la, lo):
        self.reads += 1
        if self.short:
            revisit.fault(lidar=True)
        x, y, _ = FRAME.geodetic_to_enu(np.asarray(la, np.float64), np.asarray(lo, np.float64), 0.0)
        return self.f(np.round(np.asarray(x), 3), np.round(np.asarray(y), 3))


class BridgeMemoTest(unittest.TestCase):
    def setUp(self):
        railways._LB_MEMO.clear()
        self.fkey = railways._frame_id(FRAME)

    def ask(self, elev, bridge=BRIDGE, road=ROAD, pt=(0.0, 0.0)):
        pt = np.array(pt)
        with unittest.mock.patch.object(railways, "RAW_ELEV", elev), revisit.scope() as a:
            old = railways.level_bridge(FRAME, bridge, road, float(np.clip(railways._seg_arc(road, pt), 0.0, 1e9)))
            n = a.n, a.lidar
        with unittest.mock.patch.object(railways, "RAW_ELEV", elev), revisit.scope() as b:
            new = railways._level_bridge_kept(FRAME, self.fkey, bridge, road, pt)
        self.assertIs(type(new), bool)
        self.assertEqual((old, n), (new, (b.n, b.lidar)))
        return new

    def test_same_answer_on_edges_and_ties(self):
        rng = np.random.default_rng(3)
        fs = [lambda x, y: 0 * x, lambda x, y: np.where(np.abs(x) > 5, 1.5, 0.0),      # (exactly the limit: a tie)
              lambda x, y: np.where(np.abs(x) > 5, np.nextafter(1.5, 0), 0.0), lambda x, y: np.where(y > 0, 3.0, 0.0),
              lambda x, y: np.where(np.abs(x) > 5, np.nan, 0.0), lambda x, y: 0.3 * y + 0.1 * x]
        said = set()
        for f in fs:
            e = Ground(f)
            for _ in range(2):      # (made, then kept)
                said.add(self.ask(e))
                self.ask(e, road=ROAD[::-1])
                self.ask(e, bridge=BRIDGE + rng.normal(0, 3, 2))
                self.ask(e, pt=(0.0, -40.0))
                self.ask(e, bridge=np.repeat(BRIDGE[:1], 2, 0))
        self.assertEqual(said, {True, False})

    def test_a_changed_input_is_asked_again(self):
        e = Ground(lambda x, y: 0 * x)
        self.assertTrue(self.ask(e))
        n = e.reads
        self.assertTrue(self.ask(e))
        self.assertEqual(e.reads, n + 1, "the second answer is kept (only the old way read)")
        road = ROAD.copy()
        road[1, 0] = np.nextafter(0.0, 1.0)
        for kw in ({"road": road}, {"bridge": BRIDGE[::-1]}, {"pt": (0.0, 1.0)}):
            n = e.reads
            self.ask(e, **kw)
            self.assertEqual(e.reads, n + 2, str(kw))
        high = Ground(lambda x, y: np.where(np.abs(x) > 5, 9.0, 0.0))       # (another elevation)
        self.assertFalse(self.ask(high))

    def test_a_short_or_failed_read_is_not_kept(self):
        e = Ground(lambda x, y: 0 * x)
        e.short = True
        self.ask(e)
        self.assertFalse(railways._LB_MEMO)
        e.short = False
        e.f = lambda x, y: np.where(np.abs(x) > 5, 9.0, 0.0)
        self.assertFalse(self.ask(e), "the sheet arrived: its answer, not the short one's")
        railways._LB_MEMO.clear()

        def broken(la, lo):
            raise OSError("no tile")
        self.assertFalse(self.ask(broken))
        self.assertFalse(self.ask(Ground(lambda x, y: np.full_like(x, np.nan))))
        self.assertFalse(railways._LB_MEMO)

    def test_the_memo_is_bounded(self):
        e = Ground(lambda x, y: 0 * x)
        with unittest.mock.patch.object(railways, "RAIL_BRIDGE_MEMO_MAX", 3):
            for k in range(8):
                self.ask(e, bridge=BRIDGE + k * 0.01)
            self.assertLessEqual(len(railways._LB_MEMO), 3)


class ShortWindowTest(unittest.TestCase):
    """BNGE_RAIL_SHORT_JOB: a window read short is made once per build, never served to the next one."""
    def setUp(self):
        railprofile._NODES.clear()
        self.f = features([[(-300.0, 100.0), (586.0, 100.0)]], ["standard_gauge"], subtypes=["rail"])
        self.made, self.short, self.z = 0, True, 5.0
        real = railprofile._make_node

        def make(*a):
            self.made += 1
            return real(*a)
        for obj, name, v in ((railways, "cells_near", lambda *a: [0]), (railprofile, "_make_node", make),
                             (revisit, "HOLD", True)):
            p = unittest.mock.patch.object(obj, name, v)
            p.start()
            self.addCleanup(p.stop)

    def ground(self, xy):
        if self.short:
            revisit.fault(lidar=True)
        return np.full(len(xy), self.z)

    def node(self):
        return railprofile._node(FRAME, "t", lambda k: self.f, self.ground, 0, 0)

    def test_once_per_build_and_the_build_stays_short(self):
        with revisit.scope() as b:
            first = self.node()
            n = b.lidar
            with revisit.scope() as inner:
                self.assertIs(self.node(), first)
            self.assertEqual(self.made, 1)
            self.assertFalse(inner.complete, "whoever takes it is told")
            self.assertEqual(inner.lidar, n)
            self.assertEqual(b.lidar, 2 * n)
        self.assertFalse(railprofile._NODES)

    def test_the_next_build_reads_anew(self):
        with revisit.scope():
            old = self.node()
        self.short, self.z = False, 7.0
        with revisit.scope() as b:
            new = self.node()
        self.assertTrue(b.complete)
        self.assertIsNot(new, old)
        self.assertEqual(self.made, 2)
        self.assertTrue(railprofile._NODES)

    def test_changed_layers_or_time_make_it_again(self):
        with revisit.scope():
            self.node()
            self.f.__dict__["_lidar_rule"] = True       # (the layer's own state)
            self.node()
            self.assertEqual(self.made, 2)
            self.f._road_revision = 3
            self.node()
            self.assertEqual(self.made, 3)
            self.f = features([[(-300.0, 100.0), (586.0, 100.0)]], ["standard_gauge"], subtypes=["rail"])
            self.node()
            self.assertEqual(self.made, 4)
            self.node()
            self.assertEqual(self.made, 4)
            t = revisit.time.monotonic() + revisit.HOLD_S + 1.0
            with unittest.mock.patch.object(revisit.time, "monotonic", lambda: t):
                self.node()
            self.assertEqual(self.made, 5)

    def test_off_or_without_a_build_nothing_is_held(self):
        self.node()
        self.node()
        self.assertEqual(self.made, 2)
        with unittest.mock.patch.object(revisit, "HOLD", False), revisit.scope():
            self.node()
            self.node()
        self.assertEqual(self.made, 4)


class ZonesNearTest(unittest.TestCase):
    """BNGE_COVER_BOXES (coverboxes.over): the mask of every point against every zone, and of each zone's near points alone, are one."""

    def both(self, e, n, zones, keep_in):
        import fast
        import coverboxes
        e, n = np.asarray(e, np.float64), np.asarray(n, np.float64)
        old, new = np.zeros(len(e), bool), np.zeros(len(e), bool)
        for xy, hw in zones:
            fast._ef.over_tunnel(old, e, n, np.ascontiguousarray(xy[:, :2], np.float64), float(hw), keep_in)
        got = coverboxes.over(zones, e, n, keep_in)
        if got is not None:
            new = got
        np.testing.assert_array_equal(old, new)
        return int(old.sum())

    def test_same_mask(self):
        rng = np.random.default_rng(11)
        hits = 0
        for k in range(60):
            zones = [(np.cumsum(np.r_[rng.uniform(-900, 900, (1, 3)), rng.normal(0, 30, (rng.integers(1, 40), 3))], 0),
                      rng.choice([3.0, 6.25, 8.6])) for _ in range(rng.integers(1, 12))]
            g = np.arange(-600.0, 600.0, 12.0)
            e, n = (v.ravel() for v in np.meshgrid(g, g))
            hits += self.both(e, n, zones, (0.0, 3.0)[k % 2])
        self.assertGreater(hits, 1000)

    def test_edges_ties_and_no_numbers(self):
        line = np.array([[0.0, 0.0, 1.0], [100.0, 0.0, 1.0], [100.0, 50.0, 1.0]])
        hw = 5.0
        e = np.r_[-5.0, 0.0, 50.0, 50.0, 50.0, 95.0, 105.0, np.nextafter(105.0, 200), 100.0, np.nan, 50.0, np.inf, 50.0]
        n = np.r_[0.0, 0.0, 5.0, np.nextafter(5.0, 9), -5.0, 25.0, 25.0, 25.0, 50.0, 0.0, np.nan, 0.0, -np.inf]
        for keep in (0.0, 3.0):
            self.assertGreater(self.both(e, n, [(line, hw), (line[::-1], hw), (line[:1], hw)], keep), 3)
            self.both(e + 1000.0, n, [(line, hw)], keep)            # (none near)
        self.both(np.zeros(0), np.zeros(0), [(line, hw)], 0.0)
        self.both([np.nan], [1.0], [(line, hw)], 0.0)
        bad = line.copy()
        bad[1, 0] = np.nan
        self.both(e, n, [(bad, hw)], 0.0)


class LayerMemoTest(unittest.TestCase):
    """BNGE_GROUND_LAYER_MEMO: polygons() and lines() the same arrays from what each layer keeps."""

    def layers(self, rng, n=40):
        """Three cells' land use, water, infrastructure and roads: features shared by the cells (the first copy wins,
        in the square or not), many parts, holes, short rings, equal areas and ids that sort oddly."""
        import json
        import mapgeom
        out = []
        for c in range(3):
            row = []
            for layer in ("land_use", "water", "infrastructure", "roads"):
                ids, geoms, tags, cls = [], [], [], []
                for k in range(n):
                    fid = f"{layer[:2]}{int(rng.integers(0, 60))}"
                    at = rng.uniform(-300, 700, 2)
                    ring = at + np.array([[0, 0], [40, 0], [40, 40], [0, 40], [0, 0]]) * rng.choice([1.0, 1.0, 6.0])
                    if rng.random() < 0.3:
                        ring = ring + rng.normal(0, 8, ring.shape)
                    if layer == "roads" or (layer != "land_use" and k % 2):
                        geoms.append((mapgeom.LINE, [[ring[:int(rng.integers(2, 6))]]]))
                    else:
                        parts = [[ring, ring[::-1] * 0.5 + at * 0.5]] if k % 3 else [[ring], [ring + 90.0]]
                        geoms.append((mapgeom.POLYGON, parts))
                    ids.append(fid)
                    cls.append(str(rng.choice({"land_use": ["pitch", "park", "cemetery", "farmland", "none", "plaza"],
                                               "water": ["river", "stream", "lake", "swimming_pool"],
                                               "infrastructure": ["pier", "hedge", "parking", "x"],
                                               "roads": ["footway", "track", "service", "path", "motorway"]}[layer])))
                    tags.append(json.dumps({"sport": "tennis", "surface": "gravel", "width": "3 m"}) if k % 4 == 0
                                else "")
                la = [(kind, [[np.c_[r] / 111320.0 for r in part] for part in ps]) for kind, ps in geoms]
                f = mapgeom.build(layer, np.array(ids), la)
                f.attrs.update({"class": np.array(cls, object), "tags": np.array(tags, object),
                                "osm_surface": np.array(["gravel"] * n, object)})
                row.append(f)
            out.append(row)
        return out

    def test_same_arrays(self):
        import geodesy
        import genground
        frames = [geodesy.EnuFrame(0.0, 0.0), geodesy.EnuFrame(0.001, 0.001), geodesy.EnuFrame(0.002, 0.0)]
        rng = np.random.default_rng(5)
        some = [0, 0]
        for trial in range(4):
            cells = self.layers(rng)
            polys = [(name, row[k], None) for row in cells for k, name in ((0, "land_use"), (1, "water"),
                                                                             (2, "infrastructure"))]
            for frame in frames + frames[:1]:       # (a third frame lets the first one's go)
                for x0, y0, size, px in ((0.0, 0.0, 256.0, 128), (-200.0, 100.0, 512.0, 100), (9000.0, 0.0, 64.0, 64),
                                         (0.0, 0.0, 256.0, 128)):
                    roads_, water, infra = ([row[k] for row in cells] + [None] for k in (3, 1, 2))
                    got = []
                    for on in (False, True):
                        with unittest.mock.patch.object(genground, "LAYER_MEMO", on):
                            got.append((*genground.polygons(frame, x0, y0, size, px, polys),
                                        *genground.lines(frame, x0, y0, size, px, roads_, water, infra)))
                    for a, b in zip(*got):
                        self.assertEqual((a.dtype, a.shape), (b.dtype, b.shape))
                        self.assertEqual(a.tobytes(), b.tobytes())
                    some[0] += len(got[0][1])
                    some[1] += len(got[0][5])
        self.assertGreater(min(some), 200)

    def test_another_layer_is_another_answer(self):
        import geodesy
        import genground
        frame = geodesy.EnuFrame(0.0, 0.0)
        with unittest.mock.patch.object(genground, "LAYER_MEMO", True):
            seen = {genground.polygons(frame, 0.0, 0.0, 400.0, 100,
                                       [("land_use", self.layers(np.random.default_rng(k))[0][0], None)])[0].tobytes()
                    for k in range(3)}
        self.assertEqual(len(seen), 3)


EF = fast._ef


def both(f, bits):
    """f() with the kernels' plain forms, then with their faster ones (bits)."""
    before = EF.set_fast_kernels(0)
    try:
        a = f()
        EF.set_fast_kernels(bits)
        return a, f()
    finally:
        EF.set_fast_kernels(before)


def blobs(rng, n, values, cell):
    """(n, n) of values in blocks of ragged edges, some texels alone."""
    r, c = np.mgrid[0:n, 0:n]
    j = rng.integers(-2, 3, (2, n, n))
    g = rng.choice(values, (n // cell + 3, n // cell + 3))
    out = g[(r + j[0]).clip(0) // cell, (c + j[1]).clip(0) // cell]
    return np.where(rng.random((n, n)) < 0.01, rng.choice(values, (n, n)), out)


@unittest.skipUnless(hasattr(EF, "set_fast_kernels"), "a kernel module without the faster forms (fastk.rs)")
class FastKernelTest(unittest.TestCase):
    def same(self, f, bits):
        a, b = both(f, bits)
        for x, y in zip(a, b):
            if x is None:
                self.assertIsNone(y)
                continue
            self.assertEqual((x.shape, x.dtype, x.tobytes()), (y.shape, y.dtype, y.tobytes()))

    def test_generated_ground(self):
        rng = np.random.default_rng(5)
        for case in range(14):
            n = int(rng.choice([1, 7, 40, 97, 130]))
            kind = blobs(rng, n, np.arange(29), int(rng.choice([5, 16, 40]))).astype(np.uint8)
            region = kind.astype(np.uint32) + 64 * blobs(rng, n, np.arange(4), 30).astype(np.uint32)
            region |= np.where(blobs(rng, n, np.arange(6), 9) == 0, 0x40000000, 0).astype(np.uint32)
            region |= np.where(blobs(rng, n, np.arange(9), 9) == 0, genground.LOST, 0).astype(np.uint32)
            s2 = blobs(rng, n, np.arange(256), 11)[..., None] // np.array([1, 2, 3]) + rng.integers(0, 60, (n, n, 3))
            s2 = s2.clip(0, 255).astype(np.uint8)
            canopy = blobs(rng, n, np.array([0, 2, 5, 9, 30, 255]), 12).astype(np.uint8)
            poly = blobs(rng, n, np.arange(4), 25).astype(np.uint32)
            a = rng.random(3) * 7
            dirs, ph = np.stack([np.cos(a), np.sin(a)], 1), rng.random(3)
            t = float(rng.choice([1.0, 2.0, 0.7]))
            ox, oy = (rng.integers(-3000, 3000, 2) + rng.choice([0, 0.5])).tolist()
            gr, gc = rng.integers(-5000, 5000, 2).tolist()
            floor = rng.integers(0, 256, (n, n)).astype(np.uint8)
            for mode, gaps in ((0, False), (1, False), (2, False), (2, True)):
                for bits in (1, 512, 513):      # (512: BNGE_COVER_LEAN, the canopy version's own texels alone kept)
                    with self.subTest(case=case, mode=mode, gaps=gaps, bits=bits):
                        self.same(lambda: EF.gen_ground_pair(s2, kind, region, canopy, poly, dirs, ph, ox, oy, t, gr,
                                                             gc, floor if mode == 2 else None, mode, gaps), bits)
            self.same(lambda: (EF.gen_ground(s2, kind, region, canopy, poly, dirs, ph, ox, oy, t, gr, gc, None, 0),), 1)

    def test_road_corridors(self):
        rng = np.random.default_rng(6)
        for case in range(60):
            h, w = rng.integers(1, 90, 2)
            k = int(rng.integers(0, 40))
            segs = rng.uniform(-15, 100, (k, 4))
            if case % 2:                # (whole and half pixels: distances of exactly the half width)
                segs = np.round(segs * 2) / 2
            if k > 3:
                segs[0, 2:] = segs[0, :2]       # (a segment of no length)
            hws = np.round(rng.uniform(0, 9, k) * 2) / 2
            mask = rng.random((h, w)) < 0.1
            push = np.full((3, h, w), np.inf, np.float32) if case % 3 == 0 else None

            def run():
                m, p = mask.copy(), None if push is None else push.copy()
                EF.road_corridors(m, p, segs, hws)
                return m, p
            with self.subTest(case=case):
                self.same(run, 2)

    def test_disc_max(self):
        rng = np.random.default_rng(7)
        for case in range(60):
            a = rng.integers(0, 6, rng.integers(1, 40, 2)).astype(np.float32) * 1.5 - (case % 3)
            if case % 5 == 0:
                a[rng.random(a.shape) < 0.1] = np.nan
            if case % 5 == 1:
                a[rng.random(a.shape) < 0.1] = -0.0
            if case % 5 == 2:
                a[rng.random(a.shape) < 0.1] = -np.inf
            for r in range(0, 11):
                with self.subTest(case=case, r=r):
                    self.same(lambda: (EF.disc_max(a, r),), 2)


    def test_photo_kernels(self):
        rng = np.random.default_rng(11)
        for case in range(16):
            n = int(rng.choice([2, 33, 64, 150]))
            rgb = rng.integers(0, 256, (n, n, 3)).astype(np.uint8)
            u = np.cumsum(rng.normal(0, [0.01, 1, 6, 40][case % 4], (17, 17)), 0)
            if case % 5 == 0:
                u[3:] += 60.0           # (one cliff across a flat)
            area = (10.5, -20.0, 160.0, 10.5, -20.0, 10.0, 41.0, -87.0)
            mask = blobs(rng, n, np.arange(4), 9) < [0, 1, 3, 4][case // 4]
            with self.subTest(case=case):
                self.same(lambda: (EF.rock(rgb, u, area),), 4)
                self.same(lambda: (EF.fill_photo(rgb, mask, 2.5),), 4)
                for px in (2 * n, n + 7, n // 2 + 1, 3 * n):
                    self.same(lambda: (EF.photo_resize(rgb, px),), 4)

    def test_road_ghosts(self):
        rng = np.random.default_rng(16)
        for case in range(12):
            n, k = 90, int(rng.integers(1, 12))
            segs = rng.uniform(-10, 100, (k, 4))
            if case % 2:
                segs = np.round(segs)
            segs[0, 2:] = segs[0, :2]
            img = np.where(rng.random((n, n, 1)) < 0.5, 90, rng.integers(80, 160, (n, n, 3))).astype(np.uint8)
            args = (img, segs, rng.uniform(0, 5, k), rng.uniform(0, 8, k), rng.integers(0, 4, k), 4, 25.0)
            with self.subTest(case=case):
                self.same(lambda: EF.photo_ghosts(*args), 4)

    def test_tone_paint(self):
        """The square's roads in the photo's tone (paintpar.rs), with kinds over one another, gaps and an empty side."""
        rng = np.random.default_rng(12)
        lines = [np.cumsum(rng.normal(0, 25, (6, 2)), 0) + rng.uniform(-60, 60, 2) for _ in range(14)]
        roads = [features([[tuple(p) for p in ln.tolist()] for ln in lines],
                          rng.choice(["residential", "primary", "track", "service"], 14).tolist())]
        for px in (64, 200, 401):
            for base in (rng.integers(60, 200, (px, px, 3)), np.full((px, px, 3), 120), np.full((px, px, 3), 255)):
                rgb = base.astype(np.uint8)
                with self.subTest(px=px):
                    self.same(lambda: (paintlist.paint(rgb, FRAME, -100.0, -100.0, 200.0, roads, []),), 4)
        self.assertFalse((paintlist.paint(rgb, FRAME, -100.0, -100.0, 200.0, roads, []) == rgb).all())

    def test_lookups(self):
        """gg_regions, gg_grid, the lawns, the land cover's warp, the canopy and the data cells against numpy's."""
        rng = np.random.default_rng(13)
        o, r = np.asarray(FRAME.origin, np.float64), np.asarray(FRAME.rot, np.float64)
        for x0, top, t, h, w in ((-300.0, 200.0, 1.0, 90, 130), (-4000.0, 5000.0, 60.0, 100, 80), (0.5, 0.0, 2.0, 1, 1)):
            self.same(lambda: EF.gg_grid(o, r, x0, top, t, h, w), 1)
            lat, lon, mx, my = EF.gg_grid(o, r, x0, top, t, h, w)
            self.same(lambda: EF.landcover_warp(lat.ravel(), lon.ravel(), surface.WARP_OCTAVES), 1)
            self.same(lambda: (EF.landcover_lawns(lat.ravel(), lon.ravel(), (surface.LAWN_PATCH_M,
                               surface.LAWN_SHARE_DRY, surface.LAWN_SHARE_HUMID)),), 1)
            rasters = [None]
            for q in range(3):
                d = rng.integers(0, 256, (50, 70)).astype(np.uint8)
                a, b = mx.ravel()[rng.integers(mx.size)], my.ravel()[rng.integers(my.size)]     # (an edge on a texel)
                rasters.append(maprasters.Raster(d, "EPSG:3857", a, b, 1.194, 1.3 + q * 40, [None, 0, 255][q]))
            got = []
            for on in (False, True):
                with unittest.mock.patch.object(fast, "FAST_GROUND", on, create=True):
                    got.append(genground.canopy_grid(mx, my, rasters))
            np.testing.assert_array_equal(*got)
            self.assertEqual(got[0].dtype, got[1].dtype)
            half, span = np.pi * genground.R_MERC, 2 * np.pi * genground.R_MERC
            for nz in (1, 1 << 14, 1 << 16):
                tx = np.clip(np.floor((mx + half) / span * nz), 0, nz - 1).astype(np.int64)
                ty = np.clip(np.floor((half - my) / span * nz), 0, nz - 1).astype(np.int64)
                codes, at = np.unique(tx * nz + ty, return_inverse=True)
                got = EF.gg_cells(mx, my, half, span, nz)
                if got is None:
                    self.assertGreater((np.ptp(tx) + 1) * (np.ptp(ty) + 1), 256)
                    continue
                self.assertEqual(got[0], codes.tolist())
                np.testing.assert_array_equal(got[1], at.reshape(mx.shape))
        n = 80
        for case in range(6):
            args = [blobs(rng, n, np.arange(31), 12).astype(np.uint8), blobs(rng, n, np.arange(4), 20).astype(np.uint32),
                    rng.integers(0, 29, 3).astype(np.uint8), blobs(rng, n, np.arange(9), 6).clip(0, 3).astype(np.uint32),
                    rng.integers(0, 29, 3).astype(np.uint8),
                    blobs(rng, n, np.array([0, 1, 3, 9, 255]), 8).astype(np.uint8),
                    blobs(rng, n, np.array([0, 0, 0, 1, 2, 4, 6]), 9).astype(np.uint8), 1.0,
                    None if case % 2 else blobs(rng, n, np.array([0, 90]), 7).astype(np.uint8)]
            for skirt in (False, True):
                self.same(lambda: EF.gg_regions(*args, skirt), 1)


@unittest.skipUnless(hasattr(EF, "png_grey16"), "a kernel module without the quick PNG encoder (fastpng.rs)")
class FastPngTest(unittest.TestCase):
    def test_same_pixels(self):
        rng = np.random.default_rng(8)
        slope = np.add.outer(np.arange(300), np.arange(257)) * 200
        for q in (np.zeros((1, 1)), np.full((5, 9), 65535), slope, rng.integers(0, 65536, (64, 33))):
            q = (q % 65536).astype(np.uint16)
            for on in (False, True):
                with tempfile.TemporaryDirectory() as d, unittest.mock.patch.object(fast, "FAST_PNG", on):
                    got = heightmap.write_png(os.path.join(d, "a.png"), q.astype(np.float64) / 64, 1 / 64)
                    with Image.open(os.path.join(d, "a.png")) as im:
                        self.assertEqual(im.mode, "I;16")
                        np.testing.assert_array_equal(np.array(im), got[3][::-1])

    def test_same_masks(self):
        rng = np.random.default_rng(9)
        for idx in (np.full((8, 8), 3, np.uint8), rng.integers(0, len(surface.MATERIALS), (70, 50)).astype(np.uint8),
                    np.full((4, 4), 255, np.uint8)):
            files = []
            for on in (False, True):
                with tempfile.TemporaryDirectory() as d, unittest.mock.patch.object(fast, "FAST_PNG", on):
                    names = surface.write_masks(idx, d, "b", south_first=True)
                    self.assertEqual(sorted(os.listdir(d)), sorted(names))
                    pics = []
                    for n in names:
                        with Image.open(os.path.join(d, n)) as im:
                            pics.append((n, im.mode, np.array(im).tobytes(), im.size))
                    files.append(pics)
            self.assertEqual(files[0], files[1])


class FadedTextureTest(unittest.TestCase):
    def test_same_file(self):
        rng = np.random.default_rng(14)
        for n in (1, 2, 16, 128):
            for t in (0.1, 0.5, 0.7, 1.5, 4.0):
                img = rng.integers(0, 256, (n, n, 4)).astype(np.uint8)
                can = rng.integers(0, 256, (n, n, 3)).astype(np.uint8)
                got = []
                for on in (False, True):
                    with unittest.mock.patch.object(fast, "FAST_PHOTO", on), \
                            unittest.mock.patch.object(bc7, "_encode_gpu", lambda chain: None):
                        got.append(bc7.dds(img, (can, t)))
                self.assertEqual(got[0], got[1], (n, t))


class FarSquaresSharedTest(unittest.TestCase):
    """The far-tile processes' shared ground squares (BNGE_FAR_SQ_ONCE): a tile cut from them is the one cut from this
    process's own, each square rendered once for all of them, and never handed on past what it was made from."""
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir, self.made, self.pend, self.stamp, self.short = d.name, [], set(), "a", False
        self.now = 1000.0
        for p in (unittest.mock.patch.object(genground, "FAR_ONCE", True),
                  unittest.mock.patch.object(genground, "ON", True),
                  unittest.mock.patch.object(genground, "_far_sq", {}),
                  unittest.mock.patch.object(genground, "render", self.render),
                  unittest.mock.patch.object(genground, "_any_ready", lambda im, m: bool(m) and im.ready)):
            p.start()
            self.addCleanup(p.stop)

    class Im:
        ready = False

    def render(self, imagery, frame, x0, y0, size, n, md, surface, widths, pend, veg, dem, relight, canopy_out):
        self.made.append((x0, y0))
        rng = np.random.default_rng([int(abs(x0)), int(abs(y0)), x0 < 0, y0 < 0, ord(self.stamp)])
        pend.update(self.pend)
        if self.short:
            revisit.fault()
        if self.stamp != "c":
            canopy_out.append(rng.integers(0, 256, (n, n, 3), np.uint8))
        return rng.integers(0, 256, (n, n, 3), np.uint8), {"s2": 7, "eox": np.int64(3)}

    def tile(self, store=True, forget=True, x0=-60.0, y0=900.0):
        """One process's tile: (pixels, used, canopy, pending, whether it is whole)."""
        if forget:
            genground._far_sq.clear()       # (another process)
        genground.clear_fade()
        pend = set()
        stamp = self.stamp
        with revisit.scope() as b:
            rgb, used = genground.render_far(self.im, FRAME, x0, y0, 512.0, 256, None, None, None, pend, True, 0,
                                             (self.dir, lambda what: revisit.key("farsq", what[:4], self.stamp)) if store else None)
        self.assertEqual(stamp, self.stamp)
        fade = genground._fade_tl.last
        return (np.asarray(rgb).tobytes(), used, None if fade is None else np.asarray(fade[1]).tobytes(),
                frozenset(pend), b.complete)

    im = Im()

    def test_same_tile_and_one_render_a_square(self):
        for self.stamp in ("a", "c"):       # (with a canopy version and without)
            for x0, y0 in ((-60.0, 900.0), (0.0, 0.0), (-512.0, -1024.0)):
                own = self.tile(store=False, x0=x0, y0=y0)
                n = len(self.made)
                first = self.tile(x0=x0, y0=y0)
                again = self.tile(x0=x0, y0=y0)
                self.assertEqual(own, first)
                self.assertEqual(own, again)
                made = self.made[n:]
                self.assertEqual(len(made), len(set(made)))
        self.assertTrue(own[-1])

    def test_other_inputs_are_another_square(self):
        a = self.tile()
        self.stamp = "b"
        n = len(self.made)
        self.assertNotEqual(a[0], self.tile()[0])
        self.assertGreater(len(self.made), n)
        self.assertEqual(self.tile(), self.tile(store=False))

    def test_inputs_that_change_while_it_is_made_are_not_shared(self):
        im = self.im
        real, self.flips = self.render, ["a", "b"] * 8

        def moving(*a, **k):
            out = real(*a, **k)
            self.stamp = "b"
            return out
        with unittest.mock.patch.object(genground, "render", moving):
            genground._far_square(im, FRAME, 0, 0, 2.0, None, None, None, True, 1.0,
                                  (self.dir, lambda what: revisit.key("farsq", what[:4], self.stamp)))
        self.assertEqual([], [f for f in os.listdir(os.path.join(self.dir, genground.FAR_ONCE_DIR)) if ".json" in f])

    def test_short_squares(self):
        for self.short, self.pend in ((True, set()), (False, {(np.int64(3), 4), ("ds", 1, 2)})):
            genground._far_sq.clear()
            self.stamp = "s" if self.short else "p"
            own = self.tile(store=False)
            self.assertFalse(own[-1])
            first = self.tile()
            n = len(self.made)
            again = self.tile()
            self.assertEqual((own, own), (first, again))    # (its pending regions and its fault told again)
            self.assertEqual(n, len(self.made))
            t = genground._now()
            with unittest.mock.patch.object(genground.time, "time", lambda t=genground.time.time(): t + 61.0):
                self.tile()                                 # (past FAR_RETRY_S: rendered again)
            self.assertGreater(len(self.made), n)
            self.assertLess(genground._now() - t, 30.0)
        n = len(self.made)
        with unittest.mock.patch.object(self.Im, "ready", True):
            self.tile()                                     # (a region it waited for is ready)
        self.assertGreater(len(self.made), n)

    def test_a_damaged_file_is_rendered_again(self):
        own = self.tile()
        d = os.path.join(self.dir, genground.FAR_ONCE_DIR)
        for part, damage in ((".rgb", b"short"), (".json", b"{"), (".json", b"[]"), (".json", b"")):
            for f in os.listdir(d):
                if f.endswith(part):
                    os.remove(os.path.join(d, f))           # (not cut in place: this process maps it)
                    with open(os.path.join(d, f), "wb") as fh:
                        fh.write(damage)
            n = len(self.made)
            self.assertEqual(own, self.tile())
            self.assertGreater(len(self.made), n)

    def test_processes_asking_at_once_render_it_once(self):
        import threading
        import time
        real, out = self.render, []

        def slow(*a, **k):
            time.sleep(0.3)
            return real(*a, **k)
        store = (self.dir, lambda what: revisit.key("farsq", what[:4], self.stamp))

        def one():
            out.append(genground._far_shared(store, (0, 0, 2.0, 1.0, None), self.im,
                                             lambda: genground._far_made(self.im, FRAME, 0, 0, 2.0, None, None, None, True, 1.0)))
        with unittest.mock.patch.object(genground, "render", slow):
            ts = [threading.Thread(target=one) for _ in range(4)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
        self.assertEqual(1, len(self.made))
        self.assertEqual(1, len({np.asarray(g[2]).tobytes() for g in out}))

    def test_old_files_go(self):
        self.tile()
        d = os.path.join(self.dir, genground.FAR_ONCE_DIR)
        old = set(os.listdir(d))
        for f in old:
            os.utime(os.path.join(d, f), (1.0, 1.0))
        self.stamp = "b"
        self.tile()
        self.assertFalse(old & set(os.listdir(d)))


class GoresNearTest(unittest.TestCase):
    """The painted gores with BNGE_GORES_NEAR and without."""
    def world(self, rng, n, m):
        """n main carriageways and m ramps: ends on them, at the join's very reach, beside, far off, some odd."""
        out = []
        for i in range(n):
            at, way = rng.uniform(-1500, 1500, 2), rng.uniform(-1, 1, 2)
            s = np.cumsum(np.r_[0.0, rng.uniform(1, 80, int(rng.integers(1, 30)))])
            line = np.c_[at + s[:, None] * way / np.hypot(*way) + np.cumsum(rng.normal(0, 0.4, (len(s), 2)), 0),
                         rng.uniform(0, 3) * np.ones(len(s))]
            if i % 9 == 4:
                line = np.repeat(line, 2, 0)            # (doubled points: segments of no length)
            if i % 23 == 5:
                line[len(line) // 2, 0] = np.nan
            out.append((f"m{i}", roads.Spec(float(rng.choice([7.0, 11.0, 14.6])), "paved", False,
                                            ("motorway", "trunk")[i % 2], i % 7 != 3, 2.5, int(rng.choice([-1, 1]))), line, 0.0))
        for i in range(m):
            _f, sp, line, _l = out[int(rng.integers(0, n))]
            k = int(rng.integers(0, len(line)))
            off = float(rng.choice([0.0, 0.0, 1.0, sp.width / 2 + 1.5, sp.width / 2 + 1.6, 40.0]))
            a = rng.uniform(0, 2 * np.pi)
            j = max(1, min(k, len(line) - 1))
            t = line[j, :2] - line[j - 1, :2]
            t = t / max(float(np.hypot(*t)), 1e-9)
            s = np.arange(0.0, float(rng.uniform(5, 420)), float(rng.choice([0.7, 10.0, 25.0])))
            side = np.array([-t[1], t[0]]) * rng.choice([-1, 1])
            p = line[k, :2] + off * np.array([np.cos(a), np.sin(a)]) + s[:, None] * t + (s / 11)[:, None] * side
            p = np.nan_to_num(np.c_[p, np.full(len(p), line[k, 2])])     # (a ramp's own coordinates are finite)
            fid = f"m{i}" if i % 11 == 0 else f"r{i}"   # (its own id among the carriageways')
            out.append((fid, roads.Spec(6.0, "paved", False, "motorway", True, 2.5, int(rng.choice([-1, 1])), link=True),
                        p if i % 3 else p[::-1].copy(), 0.0))
        return [out[i] for i in rng.permutation(len(out))]

    def test_same_gores(self):
        kinds = {}
        for seed in range(40):
            rng = np.random.default_rng(seed)
            w = self.world(rng, 25, 40)
            with np.errstate(invalid="ignore"), unittest.mock.patch.object(markings, "GORES_NEAR", False):
                want = markings.gores(w)
            with np.errstate(invalid="ignore"), unittest.mock.patch.object(markings, "GORES_NEAR", True):
                got = markings.gores(w)
            flat = lambda g: [(k, np.asarray(hw).tobytes(), a.dtype, a.shape, a.tobytes()) for k, hw, a in g]  # noqa: E731
            self.assertEqual(flat(want), flat(got))
            for k, *_ in want:
                kinds[k] = kinds.get(k, 0) + 1
        self.assertGreater(min(kinds.get(k, 0) for k in ("channel", "fill", "stripe")), 20)

    def test_two_equal_carriageways_the_first_wins(self):
        m = roads.Spec(11.0, "paved", False, "motorway", True, 2.5, 1)
        r = roads.Spec(6.0, "paved", False, "motorway", True, 2.5, 1, link=True)
        x = np.arange(0.0, 300.0, 10.0)
        w = [("a", m, np.array([[-50.0, 0, 0], [400, 0, 0]]), 0.0), ("b", m, np.array([[-50.0, 0, 0], [400, 0, 0]]), 0.0),
             ("r", r, np.c_[x, -x / 10, 0 * x], 0.0)]
        out = []
        for on in (False, True):
            with unittest.mock.patch.object(markings, "GORES_NEAR", on):
                out.append([(k, a.tobytes()) for k, _hw, a in markings.gores(w)])
        self.assertTrue(out[0])
        self.assertEqual(*out)


class PhotoAbroadTest(unittest.TestCase):
    """Which tiles a country's photo service is asked for (BNGE_PHOTO_ABROAD_SKIP), with borders of straight lines:
    Canada north of 45, the US from 30 to 45, sea south of that."""
    def setUp(self):
        import countrybounds
        import imagery
        import imagery_regional
        self.im, self.reg, self.known, self.asked = imagery, imagery_regional, True, 0

        class Borders:
            def codes_at(_self, points):
                self.asked += 1
                return [None if not self.known or la < 30.0 else "CA" if la >= 45.0 else "US" for la, _lo in points]
        for p in (unittest.mock.patch.object(imagery_regional, "ABROAD_SKIP", True),
                  unittest.mock.patch.object(imagery_regional, "_abroad_cells", {}),
                  unittest.mock.patch.object(countrybounds, "bundled", Borders)):
            p.start()
            self.addCleanup(p.stop)

    def tile(self, lat, lon, z=17):
        import math
        n = 2 ** z
        return z, int((lon + 180) / 360 * n), int((0.5 - math.asinh(math.tan(math.radians(lat))) / (2 * math.pi)) * n)

    def asks(self, name, lat, lon, z=17):
        z, x, y = self.tile(lat, lon, z)
        got = self.im.in_bounds(self.im.SOURCES[name], z, x, y)
        self.assertEqual(got, self.im.range_in_bounds(self.im.SOURCES[name], z, x, x, y, y))
        return got

    def test_far_inside_another_country_only(self):
        self.assertFalse(self.asks("ontario", 41.87, -87.63))
        self.assertFalse(self.asks("ontario", 44.6, -80.0))
        self.assertTrue(self.asks("ontario", 44.85, -80.0))         # (near the border)
        self.assertTrue(self.asks("ontario", 46.0, -80.0))
        self.assertFalse(self.asks("ontario", 60.0, -80.0))         # (past its own box still)
        self.assertTrue(self.asks("ohio", 40.0, -82.0))             # (a state's: its box alone)
        self.assertTrue(self.asks("naip", 41.87, -87.63))
        self.assertTrue(self.asks("ontario", 41.87, -87.63, z=5))   # (a coarse tile, over both)

    def test_asked_where_nothing_is_known_until_it_is(self):
        self.known = False
        self.assertTrue(self.asks("ontario", 41.87, -87.63))
        self.assertTrue(self.asks("japan", 25.0, 140.0))
        self.known = True
        self.assertFalse(self.asks("ontario", 41.87, -87.63))
        self.assertTrue(self.asks("japan", 25.0, 140.0))            # (only sea)
        n = self.asked
        self.assertFalse(self.asks("ontario", 41.87, -87.63))
        self.assertEqual(n, self.asked)                             # (kept)

    def test_off_and_every_service_has_its_country(self):
        with unittest.mock.patch.object(self.reg, "ABROAD_SKIP", False):
            self.assertTrue(self.asks("ontario", 41.87, -87.63))
        self.assertLessEqual(set(self.reg.COUNTRY) - {"bcortho"}, set(self.reg.REGIONAL))
        us = [n for n in self.reg.REGIONAL if n not in self.reg.COUNTRY]
        for n in us:        # (the rest are US states: their boxes lie in the lower 48)
            s, w, n_, e = self.reg.REGIONAL[n][2]
            self.assertTrue(24 < s < n_ < 50 and -125 < w < e < -66, n)


class LotsAtOnceTest(unittest.TestCase):
    """The parking lots' and buildings' rings with BNGE_LOTS_AT_ONCE and without, a layer asked twice."""
    def layer(self, rng, n, **attrs):
        """n polygons (some with a hole, some without a ring at all, ids that repeat) round FRAME's middle."""
        ll, part, ring, coord = [], [0], [0], [0]
        for i in range(n):
            c = rng.uniform(-150, 150, 2)
            for _ in range(int(rng.integers(0, 3)) if i % 7 == 0 else 1):       # (parts)
                for r in (12.0, 3.0)[: 1 + i % 2]:                              # (rings)
                    a = np.linspace(0, 2 * np.pi, int(rng.integers(3, 9)))
                    la, lo, _ = FRAME.enu_to_geodetic(c[0] + r * np.cos(a), c[1] + r * np.sin(a), 0.0)
                    ll.extend(zip(np.asarray(lo).tolist(), np.asarray(la).tolist()))
                    coord.append(len(ll))
                ring.append(len(coord) - 1)
            part.append(len(ring) - 1)
        return mapgeom.Features(layer="x", ids=np.array([f"b{i // 2 * 2 if i % 5 else i}" for i in range(n)]),
                                kind=np.full(n, 3, np.uint8), part_off=np.array(part, np.int64),
                                ring_off=np.array(ring, np.int64), coord_off=np.array(coord, np.int64),
                                lonlat=np.array(ll, np.float64), attrs={k: np.array(v) for k, v in attrs.items()},
                                rules={})

    def test_same_masks(self):
        rng = np.random.default_rng(15)
        for n in (1, 6, 40):
            f = self.layer(rng, n, **{"class": (["parking", "parking", "playground"] * n)[:n],
                                          "surface": (["", "asphalt", "gravel", "dirt"] * n)[:n]})
            for x0, y0, size, px in ((-100.0, -100.0, 200.0, 128), (0.0, 0.0, 50.0, 64), (5000.0, 0.0, 50.0, 64),
                                     (-100.0, -100.0, 200.0, 128)):
                got = []
                for on in (False, True):
                    with unittest.mock.patch.object(surface, "LOTS_AT_ONCE", on), \
                            unittest.mock.patch.object(buildings, "PHOTO_RINGS_KEPT", on):
                        got.append((surface.lots_mask(FRAME, x0, y0, size, px, [f, None, f]),
                                    surface.lot_pads([f]), buildings._photo_candidates(f, FRAME, x0, y0, size)))
                (m0, p0, c0), (m1, p1, c1) = got
                self.assertEqual(m0 is None, m1 is None)
                if m0 is not None:
                    np.testing.assert_array_equal(m0, m1)
                self.assertEqual([(a.tobytes(), b.tobytes()) for a, b in p0], [(a.tobytes(), b.tobytes()) for a, b in p1])
                for a, b in zip(c0, c1):
                    np.testing.assert_array_equal(a, b)
        other = geodesy.EnuFrame(FRAME.lat0 + 0.01, FRAME.lon0)       # (another frame: not the first one's boxes)
        with unittest.mock.patch.object(buildings, "PHOTO_RINGS_KEPT", True):
            kept = buildings._photo_candidates(f, other, -100.0, -1200.0, 200.0)
        with unittest.mock.patch.object(buildings, "PHOTO_RINGS_KEPT", False):
            for a, b in zip(kept, buildings._photo_candidates(f, other, -100.0, -1200.0, 200.0)):
                np.testing.assert_array_equal(a, b)
        self.assertTrue(len(kept[0]))


if __name__ == "__main__":
    unittest.main()
