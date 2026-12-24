"""BNGE_TAG_ROWS=1 (fork experiment, off): which rows of a map cell's layer are fences, barriers, bus shelters or public
roads, found once per layer.

A road tile asked every infrastructure row of its cells for its kind, reading each row's tags from JSON again; the cells
serve every tile round them and the answer needs neither the tile nor its frame. Rows only: the tiles still test boxes,
ids and order as they did."""
import os

import numpy as np

ON = os.environ.get("BNGE_TAG_ROWS", "").strip().lower() in ("1", "on", "true", "yes")


NEAR_ON = os.environ.get("BNGE_PROPS_NEAR", "").strip().lower() in ("1", "on", "true", "yes")
NEAR_M = 2.0


def near(feats, frame, box):
    """BNGE_PROPS_NEAR: which of the layer's features (mask) have their box within NEAR_M of box (x0, y0, x1, y1) in
    frame, or None (switch off, or no map cell's layer): a tile's props are laid out from these, not from every feature
    of its cells."""
    if not NEAR_ON or not hasattr(feats, "boxes"):
        return None
    b = feats.boxes(frame)
    return ((b[:, 0] <= box[2] + NEAR_M) & (b[:, 2] >= box[0] - NEAR_M) & (b[:, 1] <= box[3] + NEAR_M)
            & (b[:, 3] >= box[1] - NEAR_M))


def rows(feats, name, columns, test):
    """Ascending rows i of the layer feats for which test(feats, i), as a list. columns: the attributes the test reads
    (kept while they, the kinds and the parts are the same objects: a column replaced by a join asks again). Shared: not
    to be changed."""
    memo = getattr(feats, "__dict__", None)
    if memo is None:
        return [i for i in range(len(feats)) if test(feats, i)]
    sig = tuple(feats.attrs.get(c) for c in columns) + (feats.kind, getattr(feats, "part_off", None))
    kept = memo.setdefault("_tag_rows", {})
    got = kept.get(name)
    if got is None or len(got[0]) != len(sig) or any(a is not b for a, b in zip(got[0], sig)):
        got = kept[name] = (sig, [i for i in range(len(feats)) if test(feats, i)])
    return got[1]


def picked(feats, name, columns, test):
    """rows() while the switch is on, else every row (the caller's own tests follow either way)."""
    return rows(feats, name, columns, test) if ON else range(len(feats))


def may_say(val, word):
    """Could the JSON object text val hold word (lower case ASCII) as a key or a value, whatever its case? Not a text:
    yes (the caller reads it). An escape can spell anything."""
    if not isinstance(val, str):
        return True
    return word in val.lower() or "\\" in val


def array(feats, name, columns, test):
    """rows() as an int64 array, kept with them."""
    got = rows(feats, name, columns, test)
    memo = getattr(feats, "__dict__", None)
    if memo is None:
        return np.asarray(got, np.int64)
    kept = memo.setdefault("_tag_arrays", {})
    hit = kept.get(name)
    if hit is None or hit[0] is not got:
        hit = kept[name] = (got, np.asarray(got, np.int64))
    return hit[1]
