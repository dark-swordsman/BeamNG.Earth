"""A road layer's lane parts column (railtags.LANE_PARTS) as arrays (fork experiment, off by default: BNGE_LANE_ARRAYS=1).

A road of several ways keeps each way's stretch and lane tags: a list of (start, end, way, tags). As objects that was 38 MB
in a road tile process in Chicago, ~250 bytes a stretch, 131,420 of its 134,621 tag dicts empty ones. Parts holds the numbers
as arrays and each different tag set once, and gives a row as it was (a list made for who asks; its dicts shared, not to
be changed, as the shard's were). In a layer's file (roadlayercache) the arrays are mapped with the layer's others."""
import os

import numpy as np

import fast
import railtags
import tagcolumn

_Rows = getattr(fast._ef, "LaneRows", None)         # (lanerows.rs: a kernel without it has no such column)
ON = os.environ.get("BNGE_LANE_ARRAYS", "0") == "1" and _Rows is not None
_PARTS = ("~r", "~a", "~b", "~w", "~g")


class Parts(*(() if _Rows is None else (_Rows,)), tagcolumn.AsArray):
    """A read-only (n,) object column's values: Parts(rows, starts, ends, ways, tag sets' numbers, tag sets)."""

    __slots__ = ("held", "sets", "__weakref__")
    __hash__ = None
    dtype = np.dtype(object)
    itemsize = dtype.itemsize

    def __init__(self, *got):
        self.held, self.sets = got[:5], got[5]

    @classmethod
    def of(cls, a):
        """The Parts of object column a, or None where it has none (a row of another shape: lane_rows_pack)."""
        if not isinstance(a, np.ndarray) or a.ndim != 1 or a.dtype != object:
            return None
        got = fast._ef.lane_rows_pack(a.tolist())
        return None if got is None else cls(*got)

    def _take(self, k):
        rows = np.arange(len(self))[k]          # (numpy's own indexing: its errors, shapes and order)
        if not isinstance(rows, np.ndarray):
            return self[int(rows)]
        return _column([self[i] for i in rows.ravel().tolist()]).reshape(rows.shape)

    def _whole(self):
        return _column(self.tolist())

    def __setitem__(self, k, v):
        raise ValueError("assignment destination is read-only")

    def __iter__(self):
        return iter(self.tolist())

    @property
    def shape(self):
        return (len(self),)

    @property
    def size(self):
        return len(self)

    @property
    def flags(self):
        return tagcolumn._READ_ONLY.flags

    @property
    def nbytes(self):
        """The bytes held (the caches' accounts), not the array's."""
        return sum(v.nbytes for v in self.held)

    def __repr__(self):
        return f"<lane parts: {len(self)} rows, {len(self.held[1])} parts, {len(self.sets)} tag sets, {self.nbytes} bytes>"


def _column(rows):
    out = np.empty(len(rows), object)
    for i, v in enumerate(rows):                # (not out[:] = rows: numpy would look inside the lists)
        out[i] = v
    return out


def layer(f):
    """Features f, its lane parts as Parts where they can be, in place."""
    got = Parts.of(f.attrs.get(railtags.LANE_PARTS))
    if got is not None:
        f.attrs[railtags.LANE_PARTS] = got
    return f


def col(v):
    """The column v as the kernels read it: a Parts' objects, made for the call."""
    return v.full() if isinstance(v, Parts) else v


def parts(name, v):
    """({name: array} of a Parts v, its tag sets), for a file."""
    return {name + p: x for p, x in zip(_PARTS, v.held)}, v.sets


def joined(arrays, sets):
    """arrays with parts' ones as Parts again; sets {name: its tag sets}."""
    if not sets:
        return arrays
    out = {k: v for k, v in arrays.items() if k[-2:] not in _PARTS or k[:-2] not in sets}
    for k, s in sets.items():
        out[k] = Parts(*(arrays[k + p] for p in _PARTS), s)         # (checked there: ValueError where damaged)
    return out
