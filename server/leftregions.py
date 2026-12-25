"""BNGE_LEFT_REGIONS (fork experiment, 0: off): a process's memory of places it has left goes. The plan store keeps the
last 6 planning regions and each chain store the last 12, wherever they are: after a few teleports a worker held four
cities' plans at once (measured on an eight-city tour: the notes of one city 5-40 MB a table, eight tables). With the
switch at N, a region more than N planning regions (~30 km each) from the one just asked for, and not asked for in
IDLE_S, is let go. What it held is read back from disk or made again, the same, as when the count above drops it."""
import os
import time

try:
    N = max(0, int(os.environ.get("BNGE_LEFT_REGIONS") or 0))
except ValueError:
    N = 0
IDLE_S = 60.0       # s a far region stays unasked before it goes (a late job of the place just left still uses it)
EVERY_S = 5.0       # s between two looks


def apart(a, b, z):
    """Tiles between a and b (x, y) at zoom z, the longer way of the two axes, round the globe in x."""
    n = 1 << z
    dx = abs(a[0] - b[0]) % n
    return max(min(dx, n - dx), abs(a[1] - b[1]))


class Left:
    """The regions of one store (an ordered dict, region -> what is kept) at tile zoom z. Its lock is the store's."""

    def __init__(self, z, plan_z):
        self.z, self.far = z, N << (z - plan_z)
        self.at = {}            # region -> when it was last asked for
        self.looked = 0.0

    def asked(self, region, kept, now=None):
        """region was asked for just now: the far ones long unasked leave kept. -> how many."""
        if not self.far:
            return 0
        now = time.monotonic() if now is None else now
        self.at[region] = now
        if now - self.looked < EVERY_S:
            return 0
        self.looked = now
        gone = [r for r in kept if r != region and now - self.at.get(r, 0.0) > IDLE_S
                and apart(r, region, self.z) > self.far]
        for r in gone:
            del kept[r]
        for r in [r for r in self.at if r not in kept and r != region]:
            del self.at[r]
        return len(gone)
