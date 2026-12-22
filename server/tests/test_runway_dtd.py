"""runwaygeom._dtd: BNGE_RUNWAY_DTD_BAND (fork experiment) makes the same bits as the full D2'D2 matmul."""
import os
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import runwaygeom  # noqa: E402


class DtdBand(unittest.TestCase):
    def both(self, n, ds):
        out = []
        for band in (False, True):
            with mock.patch.object(runwaygeom, "_DTD_BAND", band), mock.patch.object(runwaygeom, "_DTD_ON", False):
                out.append(runwaygeom._dtd(n, ds))
        return out

    def test_every_size_same_bits(self):
        rng = np.random.default_rng(20261222)
        for n in list(range(3, 140)) + list(range(140, 420, 7)) + [299, 300, 301, 302, 303]:
            for ds in (3.0, 15.0, float(rng.uniform(3.0, 15.0))):
                a, b = self.both(n, ds)
                self.assertEqual(a.shape, b.shape)
                np.testing.assert_array_equal(a, b, err_msg=f"n={n} ds={ds!r}")

    def test_the_smoothers_matrix_and_result_same_bytes(self):
        """(a zero's sign can't differ in eye + lam * dtd either)"""
        rng = np.random.default_rng(7)
        for n in (3, 4, 5, 9, 11, 150, 302):
            ds = float(rng.uniform(3.0, 15.0))
            r = rng.normal(0.0, 3.0, n)
            a, b = self.both(n, ds)
            for lam in (1e18, 1e9, 1.0):
                self.assertEqual((np.eye(n - 2) + lam * a).tobytes(), (np.eye(n - 2) + lam * b).tobytes())
                got = []
                for band in (False, True):
                    with mock.patch.object(runwaygeom, "_DTD_BAND", band), \
                            mock.patch.object(runwaygeom, "_DTD_ON", False):
                        got.append(runwaygeom._smooth(r, ds, lam).tobytes())
                self.assertEqual(got[0], got[1])


if __name__ == "__main__":
    unittest.main()
