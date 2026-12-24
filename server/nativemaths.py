"""BNGE_NATIVE_MATHS=1 (fork experiment, off): small numpy loops of the bridge / tunnel chains and the cell plans in
Rust (native/earthfast/src/chainmaths.rs), bit for bit.

Each is one line or one point at a time, tens of thousands of calls of 10-300 us, nearly all of it numpy's call overhead.
The kernels are not in the module this repository ships: they are found by name, and without them the switch does nothing
(python tools/build_native.py makes a module that has them)."""
import os

import numpy as np

import fast

WANTED = os.environ.get("BNGE_NATIVE_MATHS", "").strip().lower() in ("1", "on", "true", "yes")
NAMES = ("bnge_curve_try", "bnge_seg_dist", "bnge_point_line", "bnge_crossings")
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
