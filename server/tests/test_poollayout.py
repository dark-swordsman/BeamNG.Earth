"""poollayout: the processes by the memory limit or by hand; an option written on the command line is kept."""
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import budget  # noqa: E402
import earthargs  # noqa: E402
import earthd  # noqa: E402
import memcaps  # noqa: E402
import poollayout  # noqa: E402

FULL = {"main": 1, "block": 2, "photo": 0, "far": 3, "road": 3, "farbld": 1, "late": 1}


def mode(m):
    return mock.patch.object(poollayout, "MODE", m)


class PoolLayoutTest(unittest.TestCase):
    def test_fit(self):
        for limit, want in ((8192, {**FULL, "road": 2, "far": 1, "farbld": 0}), (10240, {**FULL, "far": 2}),
                            (18432, FULL)):
            got = poollayout.fit(limit, FULL)
            self.assertEqual(got, want, limit)
            self.assertLessEqual(memcaps.need_mb(limit, got, poollayout.FIT_HEADROOM), limit)
            self.assertLessEqual(memcaps.plan(limit, got)[1], limit, "the division fits too, with its own headroom")

    def test_a_16_thread_pc(self):
        own = {"main": 1, "block": 3, "photo": 1, "far": 3, "road": 4, "farbld": 1, "late": 2}
        for limit, want in ((8192, (2, 0, 1, 2, 0, 1)), (10240, (2, 0, 2, 3, 0, 1)), (12288, (2, 0, 3, 4, 1, 1))):
            got = poollayout.fit(limit, own)
            self.assertEqual(tuple(got[k] for k in ("block", "photo", "far", "road", "farbld", "late")), want, limit)
            self.assertLessEqual(memcaps.plan(limit, got)[1], limit)

    def test_the_building_process_kept(self):
        for limit, want in ((8192, {**FULL, "road": 2, "far": 1}),
                            (6144, {**FULL, "block": 1, "road": 1, "far": 1, "farbld": 0}), (18432, FULL)):
            got = poollayout.choose(limit, FULL, mode="fit-bld")
            self.assertEqual(got, want, limit)
        self.assertEqual(poollayout.choose(8192, FULL, {"road"}, "fit-bld")["road"], 3)

    def test_the_first_fit_by_its_name(self):
        self.assertEqual(poollayout.choose(8192, FULL, mode="fit-roads"), {**FULL, "block": 1, "far": 1, "farbld": 0})

    def test_fit_keeps_what_was_asked_for(self):
        got = poollayout.fit(8192, FULL, {"far"})
        self.assertEqual(got["far"], 3)
        self.assertLess(got["road"] + got["block"], 5)

    def test_late_work_stays(self):
        self.assertEqual(poollayout.fit(3000, {**FULL, "late": 2})["late"], 1)

    def test_by_hand(self):
        self.assertEqual(poollayout.choose(8192, FULL, mode="block=1,road=2,farbld=0"),
                         {**FULL, "block": 1, "road": 2, "farbld": 0})
        with self.assertLogs(poollayout.log, "WARNING"):
            self.assertEqual(poollayout.by_hand("block=0,roads=2,far=x"), {"block": 1})
        self.assertEqual(poollayout.choose(8192, FULL, {"road"}, "road=1")["road"], 3, "the option wins")
        self.assertEqual(poollayout.choose(8192, {"main": 1}, mode="farbld=1"), {"main": 1}, "off stays off")

    def test_given(self):
        ap = earthargs.build_parser(earthargs.LIGHT, "/nowhere")
        args = ap.parse_args(["--workers", "3"])
        self.assertEqual((args.workers, args.road_processes), (3, 2))
        for m, want in (("", (False, False)), ("asis", (True, False))):
            with mode(m):
                self.assertEqual(tuple(poollayout.kept(args, n) for n in ("workers", "road_processes")), want)

    def profile(self, argv, m):
        args = earthargs.build_parser(earthargs.LIGHT, "/nowhere").parse_args(argv)
        with mode(m), mock.patch.object(budget, "road_processes", return_value=4), \
                mock.patch.object(budget, "total_gb", return_value=34.4), \
                mock.patch.object(budget, "desktop_sizes", return_value=(0, 0, 0, 0, 16, 18)), \
                mock.patch.object(earthd.os, "cpu_count", return_value=16), \
                mock.patch.dict(os.environ, {"BNGE_SERVER_CORES": ""}):
            earthd.machine_profile(args, False)
        return args.road_processes, args.workers, args.far_max

    def test_machine_profile(self):
        given = ["--road-processes", "2", "--workers", "1"]
        self.assertEqual(self.profile(given, ""), (4, 1, 10), "as before")
        self.assertEqual(self.profile(given, "asis"), (2, 1, 1))
        self.assertEqual(self.profile([], "asis"), (4, 3, 10), "nothing written: the machine's")

    def test_apply(self):
        args = SimpleNamespace(road_processes=3, workers=3, far_max=10)
        with mode("fit"):
            self.assertEqual(poollayout.apply(args, 18432, FULL), FULL)
            self.assertEqual((args.road_processes, args.workers, args.far_max), (3, 3, 10))
            poollayout.apply(args, 8192, FULL)
            self.assertEqual((args.road_processes, args.workers, args.far_max), (2, 1, 1))


if __name__ == "__main__":
    unittest.main()
