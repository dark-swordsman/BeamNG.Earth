"""BNGE_ID_ROWS (fork experiment, off): which rows of a road layer have an id, from its coded id column (textcodes) and one
row number a road, instead of two dictionaries of every id kept on each layer (~140 bytes a road, in every process).

    of(f)       the layer's index, kept on it; None: off, or its ids are not coded (the callers make their dictionary)
    .get(id)    the last row with it, or the default (as {id: row} says); .rows(id): every row with it, in order"""
import os

import numpy as np

import textcodes

ON = os.environ.get("BNGE_ID_ROWS", "0") == "1"


class IdRows:
    __slots__ = ("ids", "order", "ends")

    def __init__(self, ids):
        codes = ids.held[0]
        self.ids, self.order = ids, np.argsort(codes, kind="stable").astype(np.int32)
        n = np.bincount(codes, minlength=len(ids.held[1]) - 1)
        self.ends = None if (n == 1).all() else np.cumsum(n).astype(np.int32)       # (None: each id once)

    def _span(self, fid):
        c, there = self.ids._find(fid)
        if not there:
            return 0, 0
        return (c, c + 1) if self.ends is None else (int(self.ends[c - 1]) if c else 0, int(self.ends[c]))

    def get(self, fid, default=None):
        a, b = self._span(fid)
        return int(self.order[b - 1]) if b > a else default

    def rows(self, fid):
        a, b = self._span(fid)
        return self.order[a:b].tolist()


def of(f):
    if not ON or not isinstance(f.ids, textcodes.Text):
        return None
    got = f.__dict__.get("_id_index")
    if got is None or got.ids is not f.ids:
        got = f.__dict__["_id_index"] = IdRows(f.ids)
    return got
