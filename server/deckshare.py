"""BNGE_DECK_SHARE=1 (fork experiment, off): a cell's corrected decks (grading._Planner._cell_deck_patches: the bridges
the elevation holds, found under the mapped decks) made by one process of the run, read by the others.

Every process that plans a cell, or grades a tunnel's portal in one, made them itself: the decks of the cells round it read
from the map, their ground sampled. They are pure in the map and the elevation, in the planner's frame, as the road stages
are that the processes share already (plancache.stage_*): the same folder (the run's, of the plans' settings and the map
data's versions), the frame in the file's name. Only ones made complete are kept; what a file does not give is made here.
A file is all the decks looked at, with those that need no correction, so what the planner remembers per deck is as if it
had made them."""
import hashlib
import logging
import os
import struct
import threading

import chainshare
import xproc

log = logging.getLogger("earthd.deckshare")
ON = os.environ.get("BNGE_DECK_SHARE", "").strip().lower() in ("1", "on", "true", "yes")
FORMAT = 1
WAIT_S = 20.0           # s a thread holding no claim waits for the process making them ...
HELD_WAIT_S = 3.0       # ... and one that holds one (a cell's plans)
stats = {"taken": 0, "made": 0, "kept": 0}
_lock = threading.Lock()


def _count(k):
    with _lock:
        stats[k] += 1


def path(g, key):
    """Cell key's file for planner g, or None outside a server run."""
    root = getattr(getattr(g, "shared", None), "dir", None)
    if not root:
        return None
    f = hashlib.sha256(struct.pack("<dd", float(g.frame.lat0), float(g.frame.lon0))).hexdigest()[:10]
    return os.path.join(root, f"decks{FORMAT}", f"{int(key[0])}_{int(key[1])}_{int(key[2])}.{f}")


def _load(p):
    try:
        with open(p, "rb") as f:
            got = chainshare.loads(f.read())
    except OSError:
        return None
    except (ValueError, KeyError, TypeError, struct.error) as e:
        log.debug("%s: %s", p, e)
        return None
    return got if isinstance(got, dict) else None


def _store(p, got):
    tmp = f"{p}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        b = chainshare.dumps(got)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(tmp, "wb") as f:
            f.write(b)
        os.replace(tmp, p)
    except (OSError, chainshare.Unshared) as e:     # (the others make them)
        log.debug("%s not kept: %s: %s", p, type(e).__name__, e)
        return
    _count("kept")


def cell(g, key, make):
    """make(key) ({deck key: (line, half width, rows) or None}, or None when it failed), or what another process of the
    run made of it, put among the planner's own (_dg_memo)."""
    import revisit
    p = path(g, key)
    if p is None:
        return make(key)
    got, held = xproc.once(p + ".lock", lambda: _load(p), WAIT_S if xproc.holds_none() else HELD_WAIT_S)
    if got is not None:
        g._deck_patches_take(got)
        _count("taken")
        return got
    try:
        with revisit.scope() as b:
            got = make(key)
        _count("made")
        if got is not None and revisit.saveable(b):
            _store(p, got)
        return got
    finally:
        if held:
            xproc.release(p + ".lock")
