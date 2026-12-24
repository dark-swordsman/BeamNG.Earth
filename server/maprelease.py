"""The decoded map layers let go when the map data's cache lets them go (fork experiments, both off by default).

A drive's snapshot had ~1.6 GB of roads layers that no map cache held any more, kept alive by memos beside it, and the
memos hung on the kept layers (~1 GB) are not what mapdata.MEM_MB's estimate counts.

BNGE_MAP_RELEASE=1:
  - mapdata._lane_sections keeps a neighbour cell's joints (all the split reads of it) and not its whole layer;
  - the memos keyed by a layer's identity (roads' placements, roadcorners' entries) drop, between two jobs, the entries
    of layers the cache has dropped. The cell's next decode is a new object, so those entries could not be found again
    by a later job; one that still could (a caller that kept the old layer itself) is made again, the same.
BNGE_MAP_COUNT_MEMOS=1:
  - between two jobs a kept layer counts as what it and its memos hold when that is more than the estimate, so MEM_MB
    bounds both. Fewer layers are kept at the same MEM_MB: more decodes. On by itself where memcaps gives the map data
    a cap (the server's total is held only by what is counted); BNGE_MAP_COUNT_MEMOS=0: never.

Neither changes what is made, only what is kept."""
import gc
import os
import sys
import threading
import time
import weakref

import memcaps

RELEASE = os.environ.get("BNGE_MAP_RELEASE", "0") == "1"
COUNT = {"1": True, "0": False}.get(os.environ.get("BNGE_MAP_COUNT_MEMOS", ""))      # None: with a cap
MAIN_AGE_S = 30.0       # the server's own process has no jobs to sweep between: a layer dropped this long ago
COUNT_S = 0.03          # recount's time between two jobs (at least one layer; the rest at the next)
# BNGE_MAP_COUNT_LEAN=1 (a fork experiment): recount gets at most this share of the time that passed, one long measurement
# paid off by the jobs after it, and the layers never measured come first. Without it one drive's workers spent ~50 of
# ~1,190 CPU-s here: a layer's memos grow in nearly every job, and each time all it holds is walked again.
LEAN = os.environ.get("BNGE_MAP_COUNT_LEAN", "0") == "1"
LEAN_SHARE = 0.005
LEAN_SAVED_S = 0.25     # s of unused time kept at most
HOLDERS = ("roads", "roadcorners")      # modules with release_layers({id: layer}) -> entries dropped

_lock = threading.Lock()
_dropped = {}           # id(layer) -> (weakref, when the cache dropped it)
_maps = weakref.WeakSet()
stats = {"noted": 0, "entries": 0, "recounts": 0}


def register(md):
    """A map data whose kept layers recount measures."""
    _maps.add(md)


def counting():
    """Whether kept layers count with their memos in this process."""
    return memcaps.cap("mapdata") is not None if COUNT is None else COUNT


def note(layers):
    """layers: dropped by the map data's cache just now (called with none of its locks held)."""
    if not RELEASE:
        return
    now = time.monotonic()
    with _lock:
        for f in layers:
            if hasattr(f, "__dict__"):          # (not None nor a missing layer's marker)
                _dropped[id(f)] = (weakref.ref(f), now)
                stats["noted"] += 1
    import multiprocessing
    if layers and multiprocessing.parent_process() is None:
        sweep(MAIN_AGE_S)


def sweep(older_s=0.0):
    """The memos' entries of the layers dropped at least older_s ago let go. A layer something else still holds stays
    noted: a job's thread may put it in a memo yet."""
    if not _dropped:
        return 0
    now, layers = time.monotonic(), {}
    with _lock:
        for i, (ref, t) in list(_dropped.items()):
            f = ref()
            if f is None:
                del _dropped[i]
            elif now - t >= older_s:
                layers[i] = f
    n = 0
    if layers:
        for name in HOLDERS:
            m = sys.modules.get(name)
            if m is not None:
                n += m.release_layers(layers)
    stats["entries"] += n
    return n


def alive():
    """The dropped layers something still holds (diagnostics, tests)."""
    with _lock:
        return [f for f in (ref() for ref, _t in _dropped.values()) if f is not None]


def between_jobs():
    """pools._call, after a job (its job lock held: no other job of this process runs)."""
    if counting():
        for md in list(_maps):
            md.recount(COUNT_S)
    if RELEASE:
        sweep()


# --- what a layer holds ---------------------------------------------------------------------------------------------

def signature(f):
    """Changes when a memo is added to layer f or grows (its own length; not a memo inside a memo)."""
    return tuple((k, id(v), len(v) if hasattr(v, "__len__") else 0) for k, v in list(f.__dict__.items()))


def _stops():
    import types
    import mapgeom
    return (type, types.ModuleType, types.FunctionType, types.BuiltinFunctionType, types.MethodType, types.FrameType,
            weakref.ref, mapgeom.Features)


def held_bytes(f):
    """The bytes layer f keeps alive: its arrays, columns and memos, each buffer once and a view as its whole buffer;
    another layer, a function or a module it names is not followed, a mapped file's pages are not counted."""
    import numpy as np
    stops, seen, total = _stops(), {id(f), id(f.__dict__)}, sys.getsizeof(f.__dict__)
    todo = list(f.__dict__.values())
    while todo:
        o = todo.pop()
        if isinstance(o, np.ndarray):
            while isinstance(o.base, np.ndarray):
                o = o.base
        if id(o) in seen or isinstance(o, stops):
            continue
        seen.add(id(o))
        if isinstance(o, np.ndarray):
            if o.base is None:
                total += o.nbytes + 112
            else:
                b = o.base
                b = b.obj if isinstance(b, memoryview) else b
                if isinstance(b, (bytes, bytearray)) and id(b) not in seen:
                    seen.add(id(b))
                    total += len(b)
            if o.dtype.hasobject:
                todo.extend(o.ravel().tolist())
            continue
        total += sys.getsizeof(o)
        if not isinstance(o, (str, bytes, int, float)):
            todo.extend(gc.get_referents(o))
    return total
