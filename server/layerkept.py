"""Tables remembered on a map layer only while it is one of the layers read last (fork experiments, off): a table that
is cheap to make again (a conversion, a copy in another shape) stayed on every layer as long as the map kept it, and a
process keeps a hundred and more. The table is the same whenever it is asked for: made again after it was dropped.

BNGE_LAYER_KEPT=n: the last n layers keep each of these: the points' Earth-centred positions (mapgeom.xy_in) and the road
ids as UCS-4 rows (roads._lane_flow_ids). 0 (off): every layer keeps them."""
import os
import threading
import weakref
from collections import OrderedDict

try:
    N = max(0, int(os.environ.get("BNGE_LAYER_KEPT") or 0))
except ValueError:
    N = 0
_kept = {}                  # table's name -> {id(layer): weakref to it}, the least recently read first
_lock = threading.Lock()


def read(f, name):
    """Layer f's table `name` was read or made now: dropped from the layers that read theirs longest ago, past N."""
    if not N:
        return
    old = []
    with _lock:
        rows = _kept.setdefault(name, OrderedDict())
        rows.pop(id(f), None)
        rows[id(f)] = weakref.ref(f)
        while len(rows) > N:
            old.append(rows.popitem(last=False)[1]())
    for g in old:
        if g is not None and g is not f:
            g.__dict__.pop(name, None)      # (a reader in the middle of it keeps its own hold)
