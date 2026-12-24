"""BNGE_COVER_BOXES=1 (a fork experiment, default off): which points lie over the covered tunnels / the UNGRADED roads
of a query's cells (grading._Planner._over_tunnels, _on_kept), asked only of the lines whose box the points reach.

earthfast.over_tunnel takes one line and every point, and sorts the points by east before it looks at a segment. A
query's cells hold every tunnel of downtown Chicago's lower streets (127 lines a call), nearly all nowhere near the
points asked: 14.1 of the 22.6 s the water plans of a drive there took. Here each line's box (its half width round it)
is kept, a line whose box misses the points' is left out, and the others are given the points in their box alone. The
kernel's own test of a point takes only points in a segment's box, so the mask is the same."""
import os
import threading

import numpy as np

ON = os.environ.get("BNGE_COVER_BOXES", "0") == "1"
KEPT = 4096                     # lines' boxes kept a process

_boxes = {}                     # id(xy) -> (xy, x0, y0, x1, y1), or None in the box's place: not all finite
_lock = threading.Lock()


def _box(xy):
    got = _boxes.get(id(xy))
    if got is not None and got[0] is xy:
        return got[1]
    p = np.asarray(xy, np.float64)[:, :2]
    box = None
    if len(p) and np.isfinite(p).all():
        (x0, y0), (x1, y1) = p.min(0).tolist(), p.max(0).tolist()
        box = (x0, y0, x1, y1)
    with _lock:
        if len(_boxes) >= KEPT:
            _boxes.clear()
        _boxes[id(xy)] = (xy, box)
    return box


def over(zones, e, n, keep_in):
    """The mask (len(e),) of the points (e, n: contiguous float64) over a line of zones [(xy (k, 2+), half width)],
    keep_in inside its ends, or None: none (earthfast.over_tunnel of every line)."""
    import fast
    mask = np.zeros(len(e), bool)
    if not len(e):
        return None
    fin = np.isfinite(e) & np.isfinite(n)
    if not fin.any():
        return None
    whole = bool(fin.all())
    ef, nf = (e, n) if whole else (e[fin], n[fin])
    ex0, ex1, ny0, ny1 = float(ef.min()), float(ef.max()), float(nf.min()), float(nf.max())
    for xy, hw in zones:
        hw = float(hw)
        line = np.ascontiguousarray(xy[:, :2], np.float64)
        box = _box(xy)
        if box is None:
            fast._ef.over_tunnel(mask, e, n, line, hw, keep_in)
            continue
        x0, y0, x1, y1 = box[0] - hw, box[1] - hw, box[2] + hw, box[3] + hw
        if x0 > ex1 or x1 < ex0 or y0 > ny1 or y1 < ny0:
            continue
        if x0 <= ex0 and x1 >= ex1 and y0 <= ny0 and y1 >= ny1:
            fast._ef.over_tunnel(mask, e, n, line, hw, keep_in)
            continue
        idx = np.flatnonzero((e >= x0) & (e <= x1) & (n >= y0) & (n <= y1) & ~mask)
        if len(idx):
            sub = np.zeros(len(idx), bool)
            fast._ef.over_tunnel(sub, e[idx], n[idx], line, hw, keep_in)
            mask[idx[sub]] = True
    return mask if mask.any() else None
