"""A decoded map layer's text columns without their padding (fork experiment, off by default: BNGE_TEXT_CODES=1).

numpy keeps text 4 bytes a letter, every row as wide as the longest: 28 MB of six downtown roads layers' 45 were text, 2.9 MB of it
said once. Text is tagcolumn.Column for every text column of a layer (ids, attributes, rules' values): each distinct text
once, in the texts' own order (numpy's: by code point), and a code of 1, 2 or 4 bytes a row. So the codes sort, compare and
search as the texts do, and ==, != with a text, np.isin with texts, searchsorted (a text) and astype(str) answer from them; anything
else gets the array, made for it and counted, as tagcolumn's does.

layer(f) changes a finished Features in place. parts / joined: a Text as plain arrays, for a file mapped by every process
(roadlayercache, with BNGE_SHARED_LAYERS)."""
import os

import numpy as np

import fast
import tagcolumn

_Rows = getattr(fast._ef, "TextRows", None)        # (textrows.rs: a kernel without it has no such columns)
ON = os.environ.get("BNGE_TEXT_CODES", "0") == "1" and _Rows is not None
MIN_BYTES = 4096            # (a smaller array stays one)
_PARTS = ("~c", "~o", "~t")


class Text(*(() if _Rows is None else (_Rows,)), tagcolumn.AsArray):
    """A read-only (n,) unicode array's values: Text(codes, offsets, texts in UTF-8, dtype)."""

    __slots__ = ("dtype", "held", "__weakref__")
    __hash__ = None

    def __init__(self, codes, off, text, dtype):
        self.dtype, self.held = np.dtype(dtype), (codes, off, text)

    @classmethod
    def of(cls, a):
        """The Text of unicode array a (or a tag Column), or None where it has none."""
        if isinstance(a, tagcolumn.Column):
            a = a._whole()
        if not isinstance(a, np.ndarray) or a.ndim != 1 or a.dtype.kind != "U" or not a.dtype.isnative or not a.dtype.itemsize:
            return None
        got = fast._ef.text_codes(np.ascontiguousarray(a).view(np.uint32).reshape(len(a), a.dtype.itemsize // 4))
        return None if got is None else cls(*got, a.dtype)

    # --- rows
    def _take(self, k):
        rows = np.arange(len(self))[k]          # (numpy's own indexing: its errors, shapes and order)
        if not isinstance(rows, np.ndarray):
            return self[int(rows)]
        w = self.dtype.itemsize // 4
        return self.ucs4(w, np.ascontiguousarray(rows.ravel(), np.int64)).view(self.dtype).reshape(rows.shape)

    def _whole(self):
        return self.ucs4(self.dtype.itemsize // 4, None).view(self.dtype)

    def __setitem__(self, k, v):
        raise ValueError("assignment destination is read-only")

    def __iter__(self):
        return map(np.str_, self.tolist())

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
    def flags(self):
        return tagcolumn._READ_ONLY.flags

    @property
    def _codes(self):
        return self.held[0]

    def _find(self, v):
        """(the code text v has, or where it would go; is it there)."""
        return self.find(str(v).rstrip("\0").encode("utf-8", "surrogatepass"))         # (numpy compares without trailing NULs)

    @property
    def nbytes(self):
        """The bytes held (the caches' accounts), not the array's."""
        return sum(v.nbytes for v in self.held)

    def __repr__(self):
        return f"<text column: {len(self)} rows, {len(self.held[1]) - 1} texts, {self.nbytes} bytes>"

    # --- answers from the codes
    def _is(self, v):
        c, there = self._find(v)
        return self._codes == c if there else np.zeros(len(self), bool)

    def __eq__(self, o):
        return self._is(o) if isinstance(o, str) else self.full() == o

    def __ne__(self, o):
        return ~self._is(o) if isinstance(o, str) else self.full() != o

    def words(self):
        """Its distinct texts, in order."""
        return self.words_list()

    def keys(self):
        """(n, 1) uint32: equal, ordered and empty (0) as the texts are, for a kernel that only compares UCS-4 rows."""
        first = 0 if len(self.held[1]) > 1 and self.held[1][1] == 0 else 1       # ("" sorts first)
        return (self._codes.astype(np.uint32) + np.uint32(first)).reshape(-1, 1)

    def isin(self, texts):
        """np.isin(array, texts) of a sequence of texts."""
        got = [c for c, there in map(self._find, texts) if there]
        return np.isin(self._codes, np.array(got, self._codes.dtype)) if got else np.zeros(len(self), bool)

    def searchsorted(self, v, side="left", sorter=None):
        if not isinstance(v, str) or sorter is not None or side not in ("left", "right"):
            return self.full().searchsorted(v, side, sorter)
        c, there = self._find(v)
        if c > np.iinfo(self._codes.dtype).max:         # (past the last of 256 texts in a byte)
            return np.int64(len(self))
        return self._codes.searchsorted(self._codes.dtype.type(c), side if there else "left")

    def astype(self, dtype, *a, **k):
        """Itself for str (read only, where the array gives a copy to write to); else the array's."""
        if not a and not k and np.dtype(dtype) == np.dtype(str):
            return self
        return self.full().astype(dtype, *a, **k)

    def copy(self, order="C"):
        return self.full()

    def __array_function__(self, func, types, args, kwargs):
        if func is np.isin and len(args) == 2 and not kwargs and args[0] is self:
            t = args[1]
            t = t.ravel().tolist() if isinstance(t, np.ndarray) and t.dtype.kind == "U" else t
            if isinstance(t, (list, tuple)) and all(isinstance(v, str) for v in t):
                return self.isin(t)
        if func is np.searchsorted and args and args[0] is self:
            return self.searchsorted(*args[1:], **kwargs)
        return func(*_whole(args), **_whole(kwargs))


def _whole(v):
    """v with the arrays of the Texts in it."""
    if isinstance(v, Text):
        return v.full()
    if type(v) in (list, tuple):
        return type(v)(_whole(x) for x in v)
    if type(v) is dict:
        return {k: _whole(x) for k, x in v.items()}
    return v


def code(a):
    """Text column a as a Text where that is under half its size, else a itself."""
    if isinstance(a, Text) or not (isinstance(a, tagcolumn.Column) or isinstance(a, np.ndarray) and a.dtype.kind == "U"):
        return a
    if isinstance(a, np.ndarray) and a.nbytes < MIN_BYTES:
        return a
    t = Text.of(a)
    return a if t is None or isinstance(a, np.ndarray) and t.nbytes * 2 > a.nbytes else t


def layer(f):
    """Features f, its text columns coded, in place."""
    f.ids = code(f.ids)
    for k, v in f.attrs.items():
        f.attrs[k] = code(v)
    for r in f.rules.values():
        r.value = code(r.value)
    return f


EMPTY = os.environ.get("BNGE_EMPTY_COLUMNS", "0") == "1"      # (a fork experiment: empty)


def empty(n):
    """A column of n None as one None read n times (8 bytes, not 8 a row; read only)."""
    return np.broadcast_to(np.full(1, None, object), (n,))


def thin(f):
    """Features f, its object columns that hold None alone as empty() ones, in place: most of the ~50 tag columns joined
    to a road cell say nothing about any of its roads."""
    for k, v in f.attrs.items():
        if type(v) is np.ndarray and v.dtype == object and v.ndim == 1 and len(v) > 1 and v.strides[0] \
                and v[0] is None and v[-1] is None and not any(x is not None for x in v.tolist()):
            f.attrs[k] = empty(len(v))
    return f


def lean(arrays):
    """A layer's {name: array} with its text columns coded, or arrays itself where none is. The others that are views
    of the buffer the texts lay in are copied out, or it would live on (tagcolumn.lean)."""
    out, roots = type(arrays)(), set()
    if hasattr(arrays, "__dict__"):
        out.__dict__.update(arrays.__dict__)
    for k, v in arrays.items():
        out[k] = code(v) if getattr(v, "ndim", 0) == 1 and k != "provenance" else v
        if out[k] is not v and isinstance(v, np.ndarray):
            roots.add(id(tagcolumn._root(v)))
    if not roots:
        return arrays
    for k, v in out.items():
        if isinstance(v, np.ndarray) and tagcolumn._root(v) is not v and id(tagcolumn._root(v)) in roots:
            w = v.flags.writeable
            out[k] = v = v.copy()
            v.setflags(write=w)
    return out


def col(a):
    """np.asarray(a), a Text as it is."""
    return a if isinstance(a, Text) else np.asarray(a)


def text(a):
    """np.asarray(a).astype(str), a Text as it is."""
    return a if isinstance(a, Text) else np.asarray(a).astype(str)


def parts(arrays):
    """({name: array} with each Text as three arrays, {name: its dtype})."""
    out, coded = {}, {}
    for k, v in arrays.items():
        if isinstance(v, Text):
            coded[k] = v.dtype.str
            out.update((k + p, x) for p, x in zip(_PARTS, v.held))
        else:
            out[k] = v
    return out, coded


def joined(arrays, coded):
    """parts' arrays back, the Texts over the arrays given."""
    if not coded:
        return arrays
    out = {k: v for k, v in arrays.items() if k[-2:] not in _PARTS or k[:-2] not in coded}
    for k, dt in coded.items():
        out[k] = Text(*(arrays[k + p] for p in _PARTS), dt)        # (checked there: ValueError where damaged)
    return out
