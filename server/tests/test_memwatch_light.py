"""BNGE_MEMWATCH_LIGHT (a fork experiment): a process's memory followed between whole readings of it."""
import os
import sys
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import memwatch  # noqa: E402
import perfstats  # noqa: E402


class Followed(unittest.TestCase):
    def setUp(self):
        memwatch._followed.clear()
        self.addCleanup(memwatch._followed.clear)
        self.now, self.status, self.whole, self.reads = 100.0, (500.0, 80.0, 0.0), (540.0, 0.0), 0
        for name, fn in (("_status_mb", lambda pid: self.status), ("time", mock.Mock(monotonic=lambda: self.now))):
            p = mock.patch.object(memwatch, name, fn)
            p.start()
            self.addCleanup(p.stop)

        def read(pid):
            self.reads += 1
            return self.whole
        p = mock.patch.object(perfstats, "_pss_parts", read)
        p.start()
        self.addCleanup(p.stop)

    def test_moves_with_the_private_and_swapped_pages(self):
        self.assertEqual(memwatch._pss_followed(1), (540.0, 0.0))
        self.now, self.status = 105.0, (600.0, 85.0, 30.0)
        self.assertEqual(memwatch._pss_followed(1), (640.0, 30.0))
        self.status = (440.0, 80.0, 0.0)
        self.assertEqual(memwatch._pss_followed(1), (480.0, 0.0))
        self.assertEqual(self.reads, 1)

    def test_read_whole_again(self):
        first = self.now, self.status
        for now, status in ((130.0, (500.0, 80.0, 0.0)), (105.0, (756.0, 80.0, 0.0)), (105.0, (244.0, 80.0, 0.0)),
                            (105.0, (500.0, 144.0, 0.0))):
            memwatch._followed.clear()
            self.now, self.status = first
            memwatch._pss_followed(1)
            n, self.whole = self.reads, (self.whole[0] + 1, 0.0)
            self.now, self.status = now, status
            self.assertEqual(memwatch._pss_followed(1), self.whole)
            self.assertEqual(self.reads, n + 1)

    def test_a_process_gone_or_unreadable(self):
        memwatch._pss_followed(1)
        self.status, self.whole = None, None
        self.assertIsNone(memwatch._pss_followed(1))
        self.assertNotIn(1, memwatch._followed)
        self.status, self.whole = (1.0, 1.0, 0.0), (2.0, 0.0)
        memwatch._pss_followed(1)
        with mock.patch.object(memwatch, "process_mb", lambda pid: 1.0):
            memwatch.measure()
        self.assertNotIn(1, memwatch._followed)


@unittest.skipUnless(sys.platform.startswith("linux"), "/proc")
class Real(unittest.TestCase):
    def test_follows_this_process(self):
        memwatch._followed.clear()
        self.addCleanup(memwatch._followed.clear)
        memwatch._pss_followed(os.getpid())
        a = np.ones(12_000_000)         # (96 MB touched)
        with mock.patch.object(perfstats, "_pss_parts", side_effect=AssertionError("read whole")):
            got = memwatch._pss_followed(os.getpid())
        whole = perfstats._pss_parts(os.getpid())
        self.assertLess(abs(sum(got) - sum(whole)), 12.0)
        del a


if __name__ == "__main__":
    unittest.main()
