"""What a cell's road facts took from the cells round it, kept small (a fork experiment, off by default).

BNGE_NEAR_KEPT=1: three answers about a cell's roads need the decoded roads layers of the cells round it, and are kept
only on the layer object they were made for (gradesep.neighbours_hook holds the neighbours by weak reference). When the
map data drops and reloads that layer, up to eight neighbours are decoded again for the same answers. With this on, the
answers are kept in this process by the cell's id (mapdata's _bnge_cell: cell, layer and every version, the release and the
tag builds among them), so a reloaded layer takes them and reads no neighbour:
  - the level ranges its features take from their home cells' copies (roads.home_ranges, on this copy's extent);
  - the lane counts its solve and its roads' home cells' solves gave (roads._lane_flow_local, _lane_flow_home);
  - the minor classes that are mostly unpaved round it (roads.regional_unpaved).
Kept only when made whole: no fault, no stand-in, no short or expiring input. Ranges made on the lidar rule are kept with
that said, where the run's own facts file keeps them too, and say it again to every reader.

At most KEPT_MB, least recently used out, counted against the map data's cap (mapdata._over). What is made is the same."""
import os
import threading
from collections import OrderedDict

ON = os.environ.get("BNGE_NEAR_KEPT", "0") == "1"
KEPT_MB = 8

_lock = threading.Lock()
_kept = OrderedDict()       # (cell id, what, ...) -> [value, bytes]
_bytes = 0
stats = {"hits": 0, "puts": 0, "out": 0}


def key(feats, what, *more):
    """The key of an answer about layer feats, or None: off, a stand-in (its rows are not the cell's), no cell id."""
    if not ON:
        return None
    st = feats.__dict__
    cid = st.get("_bnge_cell")
    return None if cid is None or "_bnge_fallback" in st else (cid, what, len(feats)) + more


def get(k):
    with _lock:
        e = _kept.get(k)
        if e is None:
            return None
        _kept.move_to_end(k)
        stats["hits"] += 1
        return e[0]


def put(k, value, size):
    """value kept under k as size bytes (again, larger, when it grew)."""
    global _bytes
    with _lock:
        old = _kept.pop(k, None)
        if old is not None:
            _bytes -= old[1]
        size = int(size) + 300 + len(str(k[0]))         # (the key and the entry; the cell id is a shared string mostly)
        _kept[k] = [value, size]
        _bytes += size
        stats["puts"] += 1
        while _bytes > KEPT_MB * 1e6 and len(_kept) > 1:
            _, (_v, n) = _kept.popitem(last=False)
            _bytes -= n
            stats["out"] += 1


def held():
    return _bytes


def clear():
    global _bytes
    with _lock:
        _kept.clear()
        _bytes = 0


def forget(cid):
    """The answers about cell id cid dropped (roadlanes.invalidate: its layer was given other tags)."""
    global _bytes
    with _lock:
        for k in [k for k in _kept if k[0] == cid]:
            _bytes -= _kept.pop(k)[1]


def whole(feats, what, more, make, pack, unpack):
    """make(), an answer about layer feats read from its neighbours, or the kept one; kept when made with no fault of any
    kind. pack(answer) -> (value, bytes); unpack(value) -> an answer of its own."""
    k = key(feats, what, *more)
    if k is None:
        return make()
    got = get(k)
    if got is not None:
        return unpack(got)
    import revisit
    f0, l0 = revisit.thread_faults(), revisit.thread_lidar_faults()
    with revisit.scope(local=True) as rd:       # (the pool threads' faults, and an answer that expires)
        got = make()
    if (revisit.thread_faults() == f0 and revisit.thread_lidar_faults() == l0 and not rd.n and not rd.lidar
            and rd.until is None):
        put(k, *pack(got))
    return got


def pack_lists(lists):
    """Lists that are mostly None, as (length, {place: value}) each."""
    kept = tuple((len(x), {i: v for i, v in enumerate(x) if v is not None}) for x in lists)
    return kept, sum(200 + 100 * len(d) for _n, d in kept)


def unpack_lists(kept):
    out = []
    for n, d in kept:
        x = [None] * n
        for i, v in d.items():
            x[i] = v
        out.append(x)
    return tuple(out)


OWN, EMPTY, ROW = 1, 2, 3


class HomeRanges:
    """A cell's features' level ranges from their home cells' copies: state per feature (0 not known, OWN: its home cell
    has no copy of it, the layer's own ranges stand; EMPTY; ROW: rows[i]), the home cells whose ranges stand on the lidar
    rule, and the home cells done."""
    __slots__ = ("state", "rows", "rule", "cells_done")

    def __init__(self, n):
        self.state, self.rows, self.rule, self.cells_done = bytearray(n), {}, set(), set()

    def size(self):
        return len(self.state) + 400 + sum(150 + 110 * len(r) for r in self.rows.values()) \
            + 80 * (len(self.rule) + len(self.cells_done))
