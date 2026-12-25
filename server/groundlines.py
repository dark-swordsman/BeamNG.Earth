"""BNGE_TUNNEL_LINES=1 (fork experiment, off): a tunnel chain's ground roads packed once per chain.

roads.TunnelProfiles goes through all the ground roads of the cells round a chain (4,000 lines in a city) again for every
tunnel part and section: ends near it, roads over it, roads on from its nodes. Here they are packed once (Pack: points,
where each line begins, boxes), and only the lines whose box can matter are looked at. The same lines, in the same order,
reach the same tests: the same floors.

A pack is found again by the very lists it was made of (their ids, the lists held), so a ground that gained a cell's roads
gets a new one."""
import os
import threading

import numpy as np

ON = os.environ.get("BNGE_TUNNEL_LINES", "").strip().lower() in ("1", "on", "true", "yes")
EPS = 1e-3              # m: room on the box tests (far above the rounding of the distances)
# BNGE_HALVES_KEPT=1 (fork experiment, off): halved's arrays kept with the pack while the half widths stay as they were
# (every part of a chain asks for them, and gathering a city's 4,000 lines again was over half of that step's time). With
# BNGE_TUNNEL_LINES; gone with the pack, at the chain's end.
HALVES_KEPT = os.environ.get("BNGE_HALVES_KEPT", "").strip().lower() in ("1", "on", "true", "yes")
KEPT = 2                # packs kept a thread (a chain's ground, and its copy with the nodes' cells: _chain_pins)

_tls = threading.local()


class Pack:
    """ground ({(fid, "g"): [lines]}) as arrays: lines (all, (k, 2) float64, in the dict's order), key (each line's key's
    index in keys), pts, starts, lens, and per line of at least 2 points its box (lo, hi; the others': empty)."""

    def __init__(self, ground, vals):
        self.vals, self.ids = vals, [id(v) for v in vals]       # (vals held: the ids stay theirs)
        self.keys = list(ground)
        self.lines = [np.asarray(ln, np.float64).reshape(-1, 2) for v in vals for ln in v]
        self.key = np.repeat(np.arange(len(vals)), [len(v) for v in vals]) if vals else np.zeros(0, np.int64)
        self.lens = np.array([len(ln) for ln in self.lines], np.int64)
        self.starts = np.r_[0, np.cumsum(self.lens)].astype(np.int64)
        self.pts = np.concatenate(self.lines) if self.lines else np.zeros((0, 2))
        n = len(self.lines)
        self.lo, self.hi = np.full((n, 2), np.inf), np.full((n, 2), -np.inf)
        self.two = np.flatnonzero(self.lens >= 2)
        full = np.flatnonzero(self.lens > 0)
        if len(full):
            at = self.starts[full]
            self.lo[full], self.hi[full] = np.minimum.reduceat(self.pts, at), np.maximum.reduceat(self.pts, at)
        self._ends = None
        self.halves = {}        # two -> (the keys' half widths, halved's answer) (BNGE_HALVES_KEPT)

    def ends(self):
        """(line indices, their ends (n, 2, 2)) of the "g" keys' lines of 2 points and more, in the sorted keys' order."""
        if self._ends is None:
            order = sorted((k, i) for i, k in enumerate(self.keys))
            at = np.concatenate([[0], np.cumsum([len(v) for v in self.vals])]).astype(np.int64)
            idx = [j for k, i in order if k[1] == "g" for j in range(at[i], at[i + 1])]
            idx = np.array(idx, np.int64)
            idx = idx[self.lens[idx] >= 2]
            e = np.stack([self.pts[self.starts[idx]], self.pts[self.starts[idx + 1] - 1]], axis=1) if len(idx) else \
                np.zeros((0, 2, 2))
            self._ends = idx, e
        return self._ends

    def boxed(self, lo, hi):
        """The indices of the lines (of 2 points and more) whose box meets lo .. hi, in order (a NaN box: kept)."""
        i = self.two
        return i[~((self.hi[i] < lo) | (self.lo[i] > hi)).any(axis=1)]

    def touching(self, pts, r):
        """The indices of the lines (2 points and more) whose box comes within r of any of the points pts, in order."""
        i = self.boxed(pts.min(axis=0) - r, pts.max(axis=0) + r)
        lo, hi = self.lo[i][:, None], self.hi[i][:, None]
        return i[(~((hi + r < pts) | (lo - r > pts)).any(axis=2)).any(axis=1)]


def pack(ground):
    ground = ground or {}
    vals = list(ground.values())
    ids = list(map(id, vals))
    kept = _tls.__dict__.setdefault("kept", [])
    for k, p in enumerate(kept):
        if p.ids == ids:
            if k:
                kept.insert(0, kept.pop(k))
            return p
    p = Pack(ground, vals)
    kept.insert(0, p)
    del kept[KEPT:]
    return p


def drop():
    """Forget this thread's packs (a chain solved)."""
    _tls.__dict__.pop("kept", None)


def ground_lines_near(xy, ground, room):
    """roads._ground_lines_near."""
    p = pack(ground)
    idx, ends = p.ends()
    if not len(idx):
        return []
    lo, hi = xy.min(axis=0) - room, xy.max(axis=0) + room
    return [p.lines[i] for i in idx[((ends >= lo) & (ends <= hi)).all(axis=2).any(axis=1)]]


def touching(ground, pts, r):
    """[(key, [line])] of the lines of ground coming within r of any of the points, in ground's order (and maybe a few
    more; the lines under 2 points not)."""
    p = pack(ground)
    if not len(p.two) or not len(pts):
        return []
    return [(p.keys[p.key[i]], [p.lines[i]]) for i in p.touching(np.asarray(pts, np.float64), r + EPS)]


def over(xy, ground, g_only=False):
    """The lines of ground whose box meets xy's (no other crosses it: the crossing kernel's own first test), in order."""
    p = pack(ground)
    if not len(p.two) or not len(xy):
        return []
    xy = np.asarray(xy, np.float64)[:, :2]
    got = p.boxed(xy.min(axis=0), xy.max(axis=0))
    return [p.lines[i] for i in got if not g_only or (len(p.keys[p.key[i]]) == 2 and p.keys[p.key[i]][1] == "g")]


def halved(ground, halves, two):
    """(points, starts, half widths) of ground's lines whose key has one in halves ({key: half width}), in order (two: of
    2 points and more only): what the kernels take."""
    p = pack(ground)
    hw = [halves.get(k) for k in p.keys]
    if HALVES_KEPT:
        got = p.halves.get(two)
        if got is None or got[0] != hw:
            got = p.halves[two] = (hw, _halved(p, hw, two))
        return got[1]
    return _halved(p, hw, two)


def _halved(p, hw, two):
    keep = np.array([h is not None for h in hw], bool)[p.key] if len(p.key) else np.zeros(0, bool)
    if two:
        keep &= p.lens >= 2
    h = np.array([np.nan if v is None else v for v in hw], np.float64)[p.key[keep]] if len(p.key) else np.zeros(0)
    if keep.all():
        return p.pts, p.starts, h
    lens = p.lens[keep]
    return p.pts[np.repeat(keep, p.lens)], np.r_[0, np.cumsum(lens)].astype(np.int64), h
