"""BNGE_NATIVE_MATHS=1 (fork experiment, off): small numpy loops of the bridge / tunnel chains and the cell plans in
Rust (native/earthfast/src/chainmaths.rs), bit for bit.

Each is one line or one point at a time, tens of thousands of calls of 10-300 us, nearly all of it numpy's call overhead.
The kernels are not in the module this repository ships: they are found by name, and without them the switch does nothing
(python tools/build_native.py makes a module that has them)."""
import os

import numpy as np

import dnp
import fast

WANTED = os.environ.get("BNGE_NATIVE_MATHS", "").strip().lower() in ("1", "on", "true", "yes")
NAMES = ("bnge_curve_try", "bnge_seg_dist", "bnge_point_line", "bnge_crossings", "bnge_over_tunnels",
         "bnge_deck_beside", "bnge_arc", "bnge_simplify", "bnge_rdp", "bnge_nearest_seg", "bnge_interp_rows", "bnge_centroid",
         "bnge_path_len", "bnge_line_boxes", "bnge_ends_joined", "bnge_clip_half")
HAVE = all(callable(getattr(fast._ef, n, None)) for n in NAMES) and not isinstance(fast._ef, getattr(fast, "_Missing", ()))
ON = WANTED and HAVE
if WANTED and not HAVE:
    import logging
    logging.getLogger("earthd.nativemaths").warning("BNGE_NATIVE_MATHS: this earthfast has no bnge_* kernels: numpy's")

_C = np.ascontiguousarray


def curve_try(s, want, cap, z0, zL, g0, gL, step, L, K, iters, limits):
    """roads._curve_try, or None (numpy's to answer)."""
    n = np.shape(s)
    if np.ndim(want) != 1 or np.shape(want) != n or np.shape(cap) != n:
        return None
    return fast._ef.bnge_curve_try(_C(s, np.float64), _C(want, np.float64), _C(cap, np.float64), float(z0), float(zL),
                                   float(g0), float(gL), float(step), float(L), float(K), int(iters), limits)


def seg_dist(p, a, b):
    """roads._seg_dist."""
    f = np.float64
    return fast._ef.bnge_seg_dist(np.asarray(p, f), np.asarray(a, f), np.asarray(b, f))


def point_line(q, line, eps):
    """The least distance from q (2,) to the polyline line (k >= 2, >= 2 columns)."""
    return fast._ef.bnge_point_line(float(q[0]), float(q[1]), np.asarray(line, np.float64), eps)


def f64_2d(a, cols=2):
    """Is a an (n >= 1, >= cols) float64 array (what the row kernels take)?"""
    return type(a) is np.ndarray and a.dtype == np.float64 and a.ndim == 2 and a.shape[1] >= cols and len(a) > 0


def simplify(pts, tol, ztol):
    """roads.simplify's kept rows (mask)."""
    return fast._ef.bnge_simplify(pts, float(tol), None if ztol is None else float(ztol))


def rdp(p, tol):
    """navgraph._rdp."""
    return fast._ef.bnge_rdp(p, float(tol))


def nearest_seg(q, line):
    """(segment, distance, t, nearest (2,)) of exitsigns._nearest's one line."""
    k, d, t, x, y = fast._ef.bnge_nearest_seg(float(q[0]), float(q[1]), line)
    return k, d, t, np.array([x, y])


def interp_rows(at, xp, pts, cols=3):
    """np.column_stack([dnp.interp(at, xp, pts[:, d]) for d in range(cols)]) (at 1-D)."""
    return fast._ef.bnge_interp_rows(np.asarray(at, np.float64), xp, pts, cols)


def arcs(xy):
    """np.r_[0, cumsum of the lengths of polyline xy's segments] (dnp.hypot's)."""
    if ON:
        a = np.asarray(xy)
        if a.ndim == 2 and a.dtype == np.float64 and a.shape[1] in (2, 3):
            return fast._ef.bnge_arc(a, True)
    return np.r_[0.0, np.cumsum(dnp.hypot(*np.diff(xy, axis=0).T))]


def arc(points):
    """roadmarkings.arc: the same over the first two columns, by dnp.norm."""
    a = np.asarray(points)
    if ON and a.ndim == 2 and a.dtype == np.float64 and a.shape[1] >= 2:
        return fast._ef.bnge_arc(a, False)
    return np.r_[0., np.cumsum(dnp.norm(np.diff(points[:, :2], axis=0), axis=1))]


def over_tunnels(mask, e, n, zones, keep_in):
    """fast over_tunnel for every (line, half width) of zones, into mask."""
    fast._ef.bnge_over_tunnels(mask, _C(e, np.float64), _C(n, np.float64),
                               [(np.asarray(xy, np.float64), float(hw)) for xy, hw in zones], float(keep_in))


def deck_beside(lines, widths, step, touch):
    """roads._deck_beside."""
    got = fast._ef.bnge_deck_beside([np.asarray(ln, np.float64) for ln in lines], np.asarray(widths, np.float64),
                                    float(step), float(touch))
    return [(int(a), int(b)) for a, b in got]


def path_len(xy):
    """float(dnp.hypot(*np.diff(xy[:, :2], axis=0).T).sum()): a polyline's length."""
    if ON and f64_2d(xy):
        return fast._ef.bnge_path_len(xy)
    return float(dnp.hypot(*np.diff(np.asarray(xy)[:, :2], axis=0).T).sum())


def far_rows(lines, box, margin):
    """Per line (each (k >= 1, >= 2)): is it wholly outside box (x0, y0, x1, y1) and margin round it? As the signs' road
    arrays test it, a line's largest and least x, then y; None while the switch is off or a line is of another form (the
    caller's own test)."""
    if not ON or not lines or not all(map(f64_2d, lines)):
        return None
    b = fast._ef.bnge_line_boxes(lines)
    return ((b[:, 2] < box[0] - margin) | (b[:, 0] > box[2] + margin)
            | (b[:, 3] < box[1] - margin) | (b[:, 1] > box[3] + margin)).tolist()


def line_boxes(lines):
    """(n, 4): each line's min x, min y, max x, max y."""
    if ON and all(map(f64_2d, lines)):
        return fast._ef.bnge_line_boxes(list(lines))
    f = np.float64
    return np.array([(*np.asarray(ln, f)[:, :2].min(0), *np.asarray(ln, f)[:, :2].max(0)) for ln in lines],
                    f).reshape(-1, 4)


def ends_joined(ends, skip, near):
    """Per span of ends (n, 2 ends, 2): does another span (one skipped for a skipped one alone) end within near m of one
    of its ends."""
    return fast._ef.bnge_ends_joined(_C(ends, np.float64).reshape(-1, 4), [bool(s) for s in skip], float(near))


def clip_half(poly, v):
    """railstationmesh._clip_half's part of poly (k, 2) where v is 0 or more."""
    return fast._ef.bnge_clip_half(poly, v)
