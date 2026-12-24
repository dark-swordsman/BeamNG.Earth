"""BNGE_CHUNK_CELLS=1 (fork experiment, off by default): a terrain chunk's heights graded by the map cells round that chunk
alone, so a chunk is the same ground whichever block built it.

The block cache and the anchors' chunk memory reuse a chunk in every block over it (heightmap.ChunkCache, blockcache), which
is right only if a chunk's heights are its own. They were not: a block grades the samples it lacks in one call, and
grading takes the road plans of every map cell round those samples (_Planner._keys, _plan_set). The merge of a plan set
(earthfast planset.rs) counts pieces of road that lead straight into each other as one road, through any number of pieces,
and a road is blended with itself otherwise than with another. With one more cell in the set two carriageways can become
one road hundreds of metres from that cell (Ida B. Wells Drive, Chicago: they join in the next cell; heights up to 4.4 cm
apart 250-650 m from it). So a chunk built with its western neighbours alone and one built with a strip reaching the next
cell differed, and the first one built was kept.

On, the samples are graded in groups of chunks with the same cells: a group's call asks for exactly each chunk's own
cells. A block inside one set of cells is graded in one call as before. (The step between two sets' chunks where such a
road crosses is not new: it stood wherever two blocks met; now it is at the same chunk edge in every run.)"""
import os

import numpy as np

ON = os.environ.get("BNGE_CHUNK_CELLS", "").strip().lower() in ("1", "on", "true", "yes")


def wanted(chunks, cx, cy, size):
    """Is a block's height call to be graded by apply (its samples whole chunks that are kept and shared)?"""
    import heightmap
    return ON and chunks is not None and heightmap.block_chunks(cx, cy, size) is not None


def _samples(shape, side):
    """[index array] of each chunk's samples in a raveled height call: the whole grid (n, n), or the missing chunks one
    after another (earthfast block_chunk_grid). None: neither."""
    n = int(np.prod(shape))
    if len(shape) == 2 and shape[0] == shape[1] and shape[0] % side == 0:
        k = np.arange(n).reshape(shape)
        return [k[y:y + side, x:x + side].ravel() for y in range(0, shape[0], side) for x in range(0, shape[1], side)]
    if len(shape) == 1 and n and n % (side * side) == 0:
        return list(np.arange(n).reshape(-1, side * side))
    return None


def groups(lat, lon, side, cells_fn):
    """[index array] of the raveled samples: the chunks with the same own cells (cells_fn(lat, lon): the map cells a call
    with those points is graded by) together, when the call for all of them asks for those very cells; else each alone.
    None: not whole chunks."""
    idx = _samples(np.shape(lat), side)
    if idx is None:
        return None
    la, lo = np.ravel(lat), np.ravel(lon)
    by = {}
    for ix in idx:
        by.setdefault(cells_fn(la[ix], lo[ix]), []).append(ix)
    out = []
    for own, ixs in by.items():
        whole = np.concatenate(ixs)
        if len(ixs) == 1 or cells_fn(la[whole], lo[whole]) == own:
            out.append(whole)
        else:
            out.extend(ixs)
    return out


def _cells(lat, lon):
    """The cells grading.Grader.apply grades the points by: each planning region's own (Grader.planners_of)."""
    import geotiles
    import grading
    rx, ry = (np.atleast_1d(v) for v in geotiles.region_of(lat, lon))
    if (rx == rx[0]).all() and (ry == ry[0]).all():
        return ((int(rx[0]), int(ry[0]), tuple(grading._Planner._keys(lat, lon))),)
    out = []
    for a, b in np.unique(np.stack([rx, ry], axis=1), axis=0).tolist():
        m = (rx == a) & (ry == b)
        out.append((int(a), int(b), tuple(grading._Planner._keys(lat[m], lon[m]))))
    return tuple(out)


def apply(g, lat, lon, base, lift):
    """g.apply(lat, lon, base, lift) of a block's height call, each chunk graded by its own cells."""
    import heightmap
    got = groups(lat, lon, heightmap.CHUNK, _cells)
    if got is None or len(got) == 1:
        return g.apply(lat, lon, base, lift)
    la, lo, b = np.ravel(lat), np.ravel(lon), np.asarray(base, np.float64).ravel()
    out = np.empty(b.shape, np.float64)
    for ix in got:
        out[ix] = g.apply(la[ix], lo[ix], b[ix], lift)
    return out.reshape(np.shape(base))
