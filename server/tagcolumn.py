"""A layer's OpenStreetMap tags column (Overture's source_tags JSON) without its padding (fork experiment, off by
default: BNGE_LAZY_TAGS=1).

numpy keeps text as wide as the longest value: one bridge's 907 characters made a downtown cell's infrastructure tags
~23 MB for ~0.3 MB of text, in every process that had the cell. Column keeps each distinct text once (UTF-8) and a code
per row, and gives a row as the array does (np.str_, made when it is read). A caller that wants the array itself
(numpy's functions, a copy, a pickle, any array method) gets one, made for it and not kept; each such making is counted
by its caller (stats) and logged at the 1st, 10th, 100th ..., as it costs what the array did.

Values, dtype, order and errors are the array's; only what is held differs."""
import logging
import os
import sys

import numpy as np

ON = os.environ.get("BNGE_LAZY_TAGS", "0") == "1"
NAME = "attr.tags"
MIN_BYTES = 16384           # an array smaller than this stays one

log = logging.getLogger("earthd.tagcolumn")
stats = {}                  # who asked for a whole array -> [times, bytes]
_READ_ONLY = np.zeros(0, "<U1")
_READ_ONLY.setflags(write=False)


def _as_is(a):
    return a


class AsArray:
    """What stands for a unicode array: whatever its class does not answer itself, the array made for it does (its _whole,
    dtype)."""

    __slots__ = ()
    ndim = 1
    __hash__ = None         # (as an array)

    # --- the array, made for who asks
    def full(self):
        """The (n,) array itself, new and writable; counted."""
        out = self._whole()
        f = sys._getframe(1)
        while f.f_back is not None and f.f_globals.get("__name__") == __name__:
            f = f.f_back
        who = f"{f.f_globals.get('__name__')}.{f.f_code.co_name}"
        got = stats.setdefault(who, [0, 0])
        got[0] += 1
        got[1] += out.nbytes
        if got[0] in (1, 10, 100, 1000, 10000, 100000):
            log.info("whole tags array made for %s: %d times, %.1f MB", who, got[0], got[1] / 1e6)
        return out

    def __array__(self, dtype=None, copy=None):
        if copy is False:
            raise ValueError("Unable to avoid copy while creating an array as requested.")
        out = self.full()
        if dtype is not None and np.dtype(dtype) != out.dtype:
            out = out.astype(dtype)
        if not copy:
            out.setflags(write=False)       # (as the array it stands for; np.array's own copy is writable)
        return out

    def __getattr__(self, name):            # (what is not above: the array's)
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self.full(), name)

    def __copy__(self):
        return self.full()

    def __deepcopy__(self, memo):
        return self.full()

    def __reduce_ex__(self, protocol):
        return _as_is, (self.full(),)

    def __bool__(self):
        return bool(self.full())

    def __contains__(self, v):
        return v in self.full()

    def __eq__(self, o):
        return self.full() == o

    def __ne__(self, o):
        return self.full() != o

    def __lt__(self, o):
        return self.full() < o

    def __le__(self, o):
        return self.full() <= o

    def __gt__(self, o):
        return self.full() > o

    def __ge__(self, o):
        return self.full() >= o


class Column(AsArray):
    """A read-only (n,) unicode array's values (of)."""

    __slots__ = ("dtype", "_codes", "_off", "_text", "__weakref__")

    @classmethod
    def of(cls, a):
        """The Column of unicode array a, or None where it has none (its shape or byte order, no valid text)."""
        if not isinstance(a, np.ndarray) or a.ndim != 1 or a.dtype.kind != "U" or not a.dtype.isnative:
            return None
        at = {}
        try:
            codes = np.array([at.setdefault(v, len(at)) for v in a.tolist()], np.int32)
            words = [w.encode("utf-8", "surrogatepass") for w in at]
        except (ValueError, SystemError):   # (code points past Unicode's: the array raises at its reader, as before)
            return None
        out = cls()
        out.dtype, out._codes, out._text = a.dtype, codes, b"".join(words)
        out._off = np.cumsum([0] + [len(w) for w in words], dtype=np.int64)
        return out

    # --- a row
    def _row(self, i):
        c = self._codes[i]
        return self._text[self._off[c]:self._off[c + 1]].decode("utf-8", "surrogatepass")

    def __len__(self):
        return len(self._codes)

    def __getitem__(self, k):
        if type(k) is int or isinstance(k, np.integer):
            return np.str_(self._row(k))
        rows = np.arange(len(self))[k]          # (numpy's own indexing: its errors, shapes and order)
        if not isinstance(rows, np.ndarray):
            return np.str_(self._row(rows))
        return np.array([self._row(i) for i in rows.ravel().tolist()], self.dtype).reshape(rows.shape)

    def __setitem__(self, k, v):
        raise ValueError("assignment destination is read-only")

    def _whole(self):
        return np.array(self._words() or [""], self.dtype)[self._codes]

    def _words(self):
        return [self._text[a:b].decode("utf-8", "surrogatepass")
                for a, b in zip(self._off[:-1].tolist(), self._off[1:].tolist())]

    def tolist(self):
        words = self._words()
        return [words[c] for c in self._codes.tolist()]

    def __iter__(self):
        return map(np.str_, self.tolist())

    # --- what it is
    @property
    def shape(self):
        return (len(self),)

    @property
    def size(self):
        return len(self)

    @property
    def itemsize(self):
        return self.dtype.itemsize

    @property
    def nbytes(self):
        """The bytes held (the caches' accounts), not the array's."""
        return self._codes.nbytes + self._off.nbytes + len(self._text)

    @property
    def flags(self):
        return _READ_ONLY.flags

    def __repr__(self):
        return f"<tag column: {len(self)} rows, {len(self._off) - 1} texts, {self.nbytes} bytes>"


def _root(a):
    while isinstance(a, np.ndarray) and a.base is not None:
        a = a.base
    return a.obj if isinstance(a, memoryview) else a


def lean(arrays):
    """A layer's {name: array} with its tags as a Column, or arrays itself: no tags, a small column, one of a mapped
    file (its pages are the system's). The other arrays that are views of the buffer the tags lie in (a cell section
    decoded into one: cip.decode_cell) are copied out, or it would live on."""
    a = arrays.get(NAME)
    if not isinstance(a, np.ndarray) or a.nbytes < MIN_BYTES:
        return arrays
    root = _root(a)
    if type(root).__name__ == "mmap":
        return arrays
    col = Column.of(a)
    if col is None or col.nbytes * 2 > a.nbytes:
        return arrays
    out = type(arrays)()
    if hasattr(arrays, "__dict__"):         # (mapdata.StandIn's marks)
        out.__dict__.update(arrays.__dict__)
    for k, v in arrays.items():
        if k == NAME:
            v = col
        elif isinstance(v, np.ndarray) and v is not root and _root(v) is root:
            w = v.flags.writeable
            v = v.copy()
            v.setflags(write=w)
        out[k] = v
    return out
