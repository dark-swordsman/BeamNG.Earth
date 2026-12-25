"""A map cell's speed sign rows (speedsigns._cell_rows) in a few arrays (fork experiment, off by default: BNGE_SPEED_ROWS=1).

As tuples a row is ~700 bytes, ~150 of them numbers: 19 MB of twenty downtown cells in a road tile process. Rows holds the
numbers of all of a cell's rows end to end and gives a row when it is read: {feature id: row} as the dictionary it stands
for, in its order. A row's lines are views of the cell's; its tuple is made for who unpacks it (the few near a tile)."""
import collections.abc
import os

import numpy as np

ON = os.environ.get("BNGE_SPEED_ROWS", "0") == "1"


class _Row(collections.abc.Sequence):
    """One row: (lon/lat line, xy line, meta, connectors, limits, off the ground, zone and class)."""
    __slots__ = ("_of", "_i")

    def __init__(self, of, i):
        self._of, self._i = of, i

    def __len__(self):
        return 7

    def __getitem__(self, k):
        if k == 1:              # (the line in the tile's frame: what tells whether the row is near at all)
            of, i = self._of, self._i
            return of.xy[of.off[i]:of.off[i + 1]]
        return self._of.row(self._i)[k]

    def __iter__(self):
        return iter(self._of.row(self._i))


def _off(rows, k):
    return np.cumsum([0] + [len(r[k]) for r in rows], dtype=np.int64).tolist()


def _pairs(rows, k):
    return np.array([p for r in rows for p in r[k]], np.float64).reshape(-1, 2)


class Rows(collections.abc.Mapping):
    __slots__ = ("ids", "ll", "xy", "off", "meta", "con_at", "con_id", "con_off", "lim", "lim_off", "skip", "skip_off",
                 "zone", "_at")

    def __init__(self, got):
        rows = list(got.values())
        self.ids, self._at = list(got), None
        self.ll, self.xy = (np.concatenate([r[k] for r in rows]) if rows else np.zeros((0, 2)) for k in (0, 1))
        self.off = _off(rows, 0)
        self.meta = np.array([r[2] for r in rows], np.float64).reshape(-1, 5)
        self.con_at = np.array([a for r in rows for a, _ in r[3]], np.float64)
        self.con_id = [c for r in rows for _, c in r[3]]
        self.con_off = _off(rows, 3)
        self.lim, self.lim_off = _pairs(rows, 4), _off(rows, 4)
        self.skip, self.skip_off = _pairs(rows, 5), _off(rows, 5)
        one = {}
        self.zone = [one.setdefault(r[6], r[6]) for r in rows]

    def row(self, i):
        """The row as _cell_rows_made made it (its numbers all floats)."""
        a, b = self.off[i], self.off[i + 1]
        c, d = self.con_off[i], self.con_off[i + 1]
        return (self.ll[a:b], self.xy[a:b], tuple(self.meta[i].tolist()),
                list(zip(self.con_at[c:d].tolist(), self.con_id[c:d])),
                [tuple(p) for p in self.lim[self.lim_off[i]:self.lim_off[i + 1]].tolist()],
                [tuple(p) for p in self.skip[self.skip_off[i]:self.skip_off[i + 1]].tolist()], self.zone[i])

    def __len__(self):
        return len(self.ids)

    def __iter__(self):
        return iter(self.ids)

    def items(self):
        return [(k, _Row(self, i)) for i, k in enumerate(self.ids)]

    def values(self):
        return [_Row(self, i) for i in range(len(self.ids))]

    def __getitem__(self, fid):
        if self._at is None:
            self._at = {k: i for i, k in enumerate(self.ids)}
        return _Row(self, self._at[fid])


def pack(got):
    """The rows got ({feature id: row}) as Rows, or got itself: off, or a row of another form."""
    if not ON:
        return got
    if any(len(r) != 7 or len(r[2]) != 5 or not (r[0].dtype == r[1].dtype == np.float64)
           or r[0].shape != r[1].shape or r[0].ndim != 2 for r in got.values()):
        return got
    return Rows(got)
