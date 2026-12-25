"""BNGE_POINT_CELLS=1 (fork experiment, off): which map cells, which planning region and which bridge decks a call's points
lie near, answered in Rust in one pass (native/earthfast/src/pointcells.rs); the same answers.

A cell's cuttings are looked for at hundreds of thousands of ground points, and a block paints a million: numpy made ten
arrays of them to find the one or two cells they lie in, and a flag for every point and deck pair.
The kernels are found by name; without them the switch does nothing."""
import os

import numpy as np

import fast

_WANTED = os.environ.get("BNGE_POINT_CELLS", "").strip().lower() in ("1", "on", "true", "yes")
_NAMES = ("bnge_near_cells", "bnge_one_tile", "bnge_boxes_near")
HAVE = not isinstance(fast._ef, getattr(fast, "_Missing", ())) and all(hasattr(fast._ef, n) for n in _NAMES)
ON = _WANTED and HAVE


def _c(a):
    return np.ascontiguousarray(a, np.float64)


def near_cells(lat, lon, pad_lat, pad_lon, z):
    """mapcells.cells_near_points' (y, x), sorted, or None (numpy's to answer)."""
    return fast._ef.bnge_near_cells(_c(lat), _c(lon), float(pad_lat), float(pad_lon), int(z))


def one_tile(lat, lon, z):
    """The tile (x, y) of geotiles.tile_of when all the points (1-D) lie in one, else None."""
    return fast._ef.bnge_one_tile(_c(lat), _c(lon), int(z))


def boxes_near(boxes, e, n, r):
    """The indices of the boxes (n, 4) that come within r of any of the points."""
    return fast._ef.bnge_boxes_near(_c(boxes).reshape(-1, 4), _c(e), _c(n), float(r))
