"""Tables remembered on a map layer only while it is one of the layers read last (fork experiments, off): a table that
is cheap to make again (a conversion, a copy in another shape) stayed on every layer as long as the map kept it, and a
process keeps a hundred and more. The table is the same whenever it is asked for: made again after it was dropped.

BNGE_LAYER_KEPT=n: the last n layers keep each of these: the points' Earth-centred positions (mapgeom.xy_in) and the road
ids as UCS-4 rows (roads._lane_flow_ids). 0 (off): every layer keeps them.
BNGE_LAYER_KEPT_AT=table:n,...: the same with a number of its own for the bigger tables a job reads on many layers:
_xy_in (the points in metres, mapgeom.xy_in), _gs_layer and _gs_frame_pab (a crossing's lines, gradesep), and any
table of roads._layer_memo (_level_layer, _lane_flow_rows, _spec_inputs: ~0.1-0.25 MB a layer each), _speed_rows
(speedsigns), _sign_rows (signroads), _lc_tags (picnic, shelters, areaprops), _wp_memo (worldprops), _rail_index and
_rail_underpass_index (railways) and genground's _gg_... tables. Tables not named stay on every layer."""
import os
import threading
import weakref
from collections import OrderedDict

try:
    N = max(0, int(os.environ.get("BNGE_LAYER_KEPT") or 0))
except ValueError:
    N = 0
AT = {}
for _part in (os.environ.get("BNGE_LAYER_KEPT_AT") or "").split(","):
    _name, _, _n = _part.strip().partition(":")
    if _n.isdigit() and int(_n) > 0:
        AT[_name] = int(_n)
_kept = {}                  # table's name -> {id(layer): weakref to it}, the least recently read first
_lock = threading.Lock()


def read(f, name):
    """Layer f's table `name` was read or made now: dropped from the layers that read theirs longest ago, past N."""
    if N:
        _keep(f, name, N)


def at(f, name):
    """read, for a table with a number of its own (AT)."""
    n = AT.get(name)
    if n:
        _keep(f, name, n)


def _keep(f, name, n):
    old = []
    with _lock:
        rows = _kept.setdefault(name, OrderedDict())
        rows.pop(id(f), None)
        rows[id(f)] = weakref.ref(f)
        while len(rows) > n:
            old.append(rows.popitem(last=False)[1]())
    for g in old:
        if g is not None and g is not f:
            g.__dict__.pop(name, None)      # (a reader in the middle of it keeps its own hold)
