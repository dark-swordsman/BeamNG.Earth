"""BNGE_PIN_HOLD_DAYS (pagesdata): a pinned weekly build kept in use longer before a newer one is asked for."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]

CODE = """
import json, sys, time
sys.path[:0] = [{here!r}]
import pagesdata, nycshards, regionaldata, railtags
from tests.test_pagesdata import Site, pin
cache, age = sys.argv[1], float(sys.argv[2]) * 86400
pin(cache, "osmtags", "old", age)
site = Site(); site.answer = json.dumps(dict(built="new", files=dict())).encode()
m = pagesdata.Manifest(cache, site, "osmtags")
got = m.build()
time.sleep(0.3)
print(json.dumps(dict(built=got, asked=len(site.calls), ttl=[x.MANIFEST_TTL_S for x in (pagesdata, nycshards, regionaldata, railtags)],
    pinned=json.load(open(cache + "/pagesdata/osmtags/manifest.json"))["built"], backoff=pagesdata.RETRY_MAX_S)))
"""


def run(hold, age):
    import json
    env = {k: v for k, v in os.environ.items() if not k.startswith("BNGE_")}
    if hold is not None:
        env["BNGE_PIN_HOLD_DAYS"] = hold
    with tempfile.TemporaryDirectory() as cache:
        out = subprocess.run([sys.executable, "-c", CODE.format(here=str(HERE)), cache, str(age)], env=env, cwd=HERE,
                             capture_output=True, text=True, timeout=60)
    if out.returncode:
        raise AssertionError(out.stderr[-2000:])
    return json.loads(out.stdout.splitlines()[-1])


class PinHoldTest(unittest.TestCase):
    def test_unset_is_a_day(self):
        got = run(None, 5)
        self.assertEqual(got["ttl"], [86400] * 4)
        self.assertEqual((got["built"], got["asked"], got["pinned"]), ("old", 1, "new"))

    def test_held(self):
        got = run("30", 5)
        self.assertEqual(got["ttl"], [30 * 86400] * 4)
        self.assertEqual((got["built"], got["asked"], got["pinned"]), ("old", 0, "old"))
        self.assertEqual(got["backoff"], 86400)

    def test_past_the_hold(self):
        got = run("3", 5)
        self.assertEqual((got["built"], got["asked"], got["pinned"]), ("old", 1, "new"), "this run keeps the old one")

    def test_nonsense_is_unset(self):
        for v in ("soon", "nan", "-4", "0.2"):
            with self.subTest(v):
                self.assertEqual(run(v, 5)["ttl"], [86400] * 4)


if __name__ == "__main__":
    unittest.main()
