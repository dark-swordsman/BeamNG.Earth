"""BNGE_KERNEL_LEAN (fastk LEAN, 1024): the season's grade and the points' heights with smaller working arrays, the same
bytes as without."""
import os
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fast  # noqa: E402
import grading  # noqa: E402
import season  # noqa: E402
from test_grade_binned import random_plans  # noqa: E402

EF = fast._ef
LEAN = 1024


class KernelLeanTest(unittest.TestCase):
    def both(self, make):
        """make() without and with the lean forms, the other bits as they were."""
        before = EF.set_fast_kernels(0)
        try:
            EF.set_fast_kernels(before & ~LEAN)
            plain = make()
            EF.set_fast_kernels(before | LEAN)
            return plain, make()
        finally:
            EF.set_fast_kernels(before)

    def test_the_season(self):
        rng = np.random.default_rng(3)
        changed = 0
        for h, w in ((700, 700), (1024, 1024), (701, 903), (1100, 513), (64, 64)):
            rgb = rng.integers(0, 256, (h, w, 3), np.uint8)
            rgb[: h // 2] = np.clip(np.array([60, 95, 50]) + rng.integers(-25, 25, (h // 2, w, 3)), 0, 255)
            rgb[:9, :9] = 0
            rgb[-9:, -9:] = 255
            e, n = np.meshgrid(np.linspace(-900, 1100, 17), np.linspace(700, -1300, 17))
            for amounts in ({"fall": 1.0, "winter": 0.0, "spring": 0.0}, {"fall": 0.3, "winter": 0.8, "spring": 0.0},
                            {"fall": 0.0, "winter": 0.0, "spring": 0.7}):
                params = season.grade_params(amounts)
                for half in (params[-1], 2):                # (2: the half-size way at every size)
                    with self.subTest(size=(h, w), amounts=amounts, half=half):
                        a, b = self.both(lambda: EF.season_img(rgb, e.astype(np.float32), n.astype(np.float32),
                                                               season._PAL32, (*params[:-1], half)))
                        self.assertEqual(a is None, b is None)
                        if a is not None:
                            self.assertEqual((a.shape, a.tobytes()), (b.shape, b.tobytes()))
                            changed += int((a != rgb).any())
        self.assertGreater(changed, 10)

    def test_the_heights(self):
        for seed in range(4):
            rng = np.random.default_rng(seed)
            box = (-300.0, -200.0, 400.0, 500.0)
            pack = grading.PlanPack(random_plans(rng, 40, box))
            g = np.arange(-320.0, 420.0, 2.5)
            e, n = np.meshgrid(g, g)
            for x, y in ((e.ravel(), n.ravel()), (rng.uniform(-900, 900, 500), rng.uniform(-900, 900, 500))):
                base = 100.0 + rng.normal(0, 2, x.size)
                a, b = self.both(lambda: np.asarray(grading.grade_points(x, y, base, pack)))
                self.assertEqual(a.tobytes(), b.tobytes())
                self.assertTrue((a != base).any())


if __name__ == "__main__":
    unittest.main()
