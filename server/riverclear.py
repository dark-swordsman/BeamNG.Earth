"""BNGE_RIVER_CLEAR=1 (a fork experiment, default off): riverlines.RoadClearance (how far the rivers' points lie from the
nearest road's edge) made from arrays, each map cell's road segments kept.

The water plan (earthd.Connection.sea_tiles) made it anew whenever a cell of the ~3.5 km round the player came to hand,
which on a cold drive is most plans: every road of every cell read, one coordinate call a road and a Python loop over
each segment and the grid squares it touches (0.7 s of the server's main process for downtown Chicago's cells). Here a
cell's segments are made once for an anchor, its points in one call, and the grid is one sorted array; a distance is
the least over the same segments by the same sums, so it is the same number."""
import math
import os

import numpy as np

import dnp
import revisit
import riverlines

ON = os.environ.get("BNGE_RIVER_CLEAR", "0") == "1"
KEPT_CELLS = 96                 # cells' segments kept past the ones the last plan used


def cell_segs(frame, f):
    """(m, 5) segments (x0, y0, x1, y1, half width) of one cell's on-ground roads, in RoadClearance.from_features' order."""
    import roads as roadsmod
    none = np.zeros((0, 5), np.float64)
    if f is None or len(f) == 0 or f.attrs.get("class") is None:
        return none
    classes = f.attrs["class"]
    lls, halves = [], []
    for i in range(len(f)):
        hw = riverlines.ROAD_HALF_M.get(str(classes[i]))
        if hw is None:
            continue
        for part in roadsmod.ground_parts(f, i):
            ll = np.asarray(part, np.float64)
            if len(ll) >= 2:
                lls.append(ll)
                halves.append(hw)
    if not lls:
        return none
    ll = np.concatenate(lls)
    e, n, _ = frame.geodetic_to_enu(ll[:, 1], ll[:, 0], np.zeros(len(ll)))
    e, n = np.asarray(e, np.float64), np.asarray(n, np.float64)
    ends = np.cumsum([len(v) for v in lls])
    a = np.ones(len(ll), bool)
    a[ends - 1] = False                     # (a part's last point starts no segment)
    a = np.flatnonzero(a)
    half = np.repeat(np.asarray(halves, np.float64), [len(v) - 1 for v in lls])
    return np.stack([e[a], n[a], e[a + 1], n[a + 1], half], 1)


class Clearance:
    """riverlines.RoadClearance of segments (m, 5): the same distances."""

    def __init__(self, segs):
        self.segs = np.asarray(segs, np.float64).reshape(-1, 5)
        g = riverlines.CLEAR_GRID_M
        x0, y0, x1, y1, hw = self.segs.T
        gx0 = np.floor((np.minimum(x0, x1) - hw) / g).astype(np.int64)
        gx1 = np.floor((np.maximum(x0, x1) + hw) / g).astype(np.int64)
        gy0 = np.floor((np.minimum(y0, y1) - hw) / g).astype(np.int64)
        gy1 = np.floor((np.maximum(y0, y1) + hw) / g).astype(np.int64)
        nx, ny = gx1 - gx0 + 1, gy1 - gy0 + 1
        count = nx * ny
        who = np.repeat(np.arange(len(self.segs)), count)
        at = np.arange(len(who)) - np.repeat(np.cumsum(count) - count, count)      # (0 .. count - 1 of each segment)
        gx, gy = gx0[who] + at // ny[who], gy0[who] + at % ny[who]
        order = np.lexsort((who, gy, gx))
        gx, gy, self.who = gx[order], gy[order], who[order]
        first = np.flatnonzero(np.r_[True, (gx[1:] != gx[:-1]) | (gy[1:] != gy[:-1])]) if len(gx) else np.zeros(0, int)
        last = np.r_[first[1:], len(gx)]
        self.at = {(int(x), int(y)): (int(a), int(b)) for x, y, a, b in zip(gx[first], gy[first], first, last)}

    def __call__(self, pts, search_m=60.0):
        """The distance (m) from each point (n, 2) to the nearest road edge within search_m (else inf)."""
        pts = np.asarray(pts, np.float64).reshape(-1, 2)
        out = np.full(len(pts), np.inf)
        g = riverlines.CLEAR_GRID_M
        r = int(math.ceil(search_m / g))
        near = {}                       # (the points of one grid square ask the same segments)
        for k, (px, py) in enumerate(pts.tolist()):
            near.setdefault((int(math.floor(px / g)), int(math.floor(py / g))), []).append(k)
        for (gx, gy), ks in near.items():
            runs = [self.at.get((gx + dx, gy + dy)) for dx in range(-r, r + 1) for dy in range(-r, r + 1)]
            runs = [self.who[a:b] for a, b in filter(None, runs)]
            if not runs:
                continue
            ax, ay, bx, by, hw = self.segs[np.unique(np.concatenate(runs))].T
            vx, vy = bx - ax, by - ay
            L2 = np.maximum(vx * vx + vy * vy, 1e-9)
            px, py = pts[ks, 0][:, None], pts[ks, 1][:, None]
            t = np.clip(((px - ax) * vx + (py - ay) * vy) / L2, 0.0, 1.0)
            d = dnp.hypot(ax + t * vx - px, ay + t * vy - py) - hw
            out[ks] = np.maximum(0.0, d.min(1))
        return out


class Cells:
    """The segments of the cells round a connection's player, kept for one anchor's frame."""

    def __init__(self, aid):
        self.aid = aid
        self.segs = {}

    def clearance(self, frame, keys, read):
        """The Clearance of the cells keys, their roads read(key) only where their segments are not kept. A cell read
        short (a fault, a stand-in layer, an answer that holds a while) is used and read again next time."""
        got = []
        for key in keys:
            s = self.segs.pop(key, None)
            if s is None:
                with revisit.scope(local=True) as rd:
                    f = read(key)
                    s = cell_segs(frame, f)
                if rd.inputs_complete and not (f is not None and f.__dict__.get("_bnge_fallback")):
                    self.segs[key] = s
            else:
                self.segs[key] = s      # (the most recently used last)
            got.append(s)
        while len(self.segs) > max(KEPT_CELLS, len(keys)):
            del self.segs[next(iter(self.segs))]
        return Clearance(np.concatenate(got) if got else np.zeros((0, 5)))
